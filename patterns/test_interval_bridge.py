"""The W10 bridges against the older engines on their fixtures (docs/interval-bridges.md, plan fixed before running).

Per scope: the status equals the older engine's, the binding behind it is one of the older engine's bindings with that
status, and a `possible` witness completes to a source timeline satisfying the older engine's own compiled query. The
one declared difference, DD1, is taken if and only if the test's own box test (rebuilt from the source JSON, with one
proper edge per event) finds a source constraint the tightened box does not imply. Any other difference is a finding.

`bounded_intervals.selected_classes` is memoized by event kind for the run (it is a pure function of the kind and is
parsed per call by the older extended engine); nothing else is patched outside the mutants.
"""
from collections import Counter
from copy import deepcopy
from dataclasses import replace
from functools import lru_cache
from itertools import product
import json
import random
import re
import subprocess
import sys
import time
import unittest
from unittest import mock

import jsonschema

from . import bounded_cohort as cohort
from . import bounded_intervals as bt
from . import bounded_reference as reference
from . import exact_intervals as ei
from . import extended_interval_query as extended
from . import interval_bridge as bridge
from .temporal_stn import Edge, Network, ZERO
from .test_bounded_intervals import fixture

INF, SPC = (str(bt.KINDS[k]) for k in ('infusion', 'specimen_collection'))
PROCESS, INTERVAL = str(ei.S.Process), str(bt.BT.IntervalProcess)
FOLD = [('CERTAIN', 'CERTAIN_MATCH'), ('POSSIBLE', 'POSSIBLE_MATCH'), ('INCOMPARABLE', 'INCOMPARABLE')]
DOC = ei.ROOT / 'docs/interval-bridges.md'
_patcher = None


def setUpModule():
    global _patcher
    original = bt.selected_classes
    cached = lru_cache(maxsize=None)(lambda kind: frozenset(original({'event_kind': kind})))
    _patcher = mock.patch.object(bt, 'selected_classes', lambda event: set(cached(event['event_kind'])))
    _patcher.start()


def tearDownModule():
    _patcher.stop()


# ---------------------------------------------------------------- builders

def q(profile, slots, constraints, qid='w10'):
    return {'profile': profile, 'id': qid, 'slots': [{'id': s, 'class_iri': c} for s, c in slots],
            'constraints': [dict(c, id=c.get('id', 'c%d' % i)) for i, c in enumerate(constraints)]}


def pair(profile, c):
    """Slots a (Infusion) and b (SpecimenCollection), one constraint."""
    return q(profile, [('a', INF), ('b', SPC)], [c])


def combine(sources):
    """Several single-patient sources as one snapshot source: patient, clock and every id namespaced by position."""
    out = {'profile': bt.PROFILE_ID, 'dataset_id': 'w10', 'snapshot_id': 'batch', 'clocks': [], 'variables': [],
           'events': [], 'constraints': []}
    for i, src in enumerate(sources):
        p = 'n%d_' % i
        out['clocks'] += [dict(c, clock_id=p + c['clock_id'],
                               scope=c['scope'] if c['scope'] == 'global' else c['scope'] + '_%d' % i)
                          for c in src['clocks']]
        out['variables'] += [dict(v, id=p + v['id'], clock_id=p + v['clock_id'], patient_id=v['patient_id'] + '_%d' % i)
                             for v in src['variables']]
        out['events'] += [dict(e, id=p + e['id'], record_id=p + e['record_id'], patient_id=e['patient_id'] + '_%d' % i,
                               start_var=p + e['start_var'], end_var=p + e['end_var']) for e in src['events']]
        out['constraints'] += [dict(c, id=p + c['id'], left_var=p + c['left_var'], right_var=p + c['right_var'])
                               for c in src['constraints']]
    return out


def add_clock(source, clock_id, event_ids):
    source['clocks'].append(dict(source['clocks'][0], clock_id=clock_id))
    moved = {v for e in source['events'] if e['id'] in event_ids for v in (e['start_var'], e['end_var'])}
    for v in source['variables']:
        if v['id'] in moved:
            v['clock_id'] = clock_id
    return source


def constraint(cid, left, right, upper):
    return {'id': cid, 'left_var': left, 'right_var': right, 'upper_us': upper, 'source_key': 'test:' + cid}


# ---------------------------------------------------------------- the independent side

def scope_edges(source, scope):
    """The scope's source network rebuilt from the JSON: bounds, source constraints, one proper edge per event."""
    names = [v['id'] for v in source['variables'] if (v['patient_id'], v['episode_id']) == scope]
    edges = [e for v in source['variables'] if v['id'] in names
             for e in (Edge('lo:' + v['id'], ZERO, v['id'], -v['lower_us']), Edge('hi:' + v['id'], v['id'], ZERO, v['upper_us']))]
    sources = [Edge('source:' + c['id'], c['left_var'], c['right_var'], c['upper_us'])
               for c in source['constraints'] if c['left_var'] in names]
    edges += sources + [Edge('proper:' + e['id'], e['start_var'], e['end_var'], -1)
                        for e in source['events'] if (e['patient_id'], e['episode_id']) == scope]
    return names, edges, sources


def dd1_condition(source, scope):
    names, edges, sources = scope_edges(source, scope)
    net = Network(names, edges)
    lo = {v: -net.bound(ZERO, v)[0] for v in names}
    hi = {v: net.bound(v, ZERO)[0] for v in names}
    return any(hi[e.left] - lo[e.right] > e.upper for e in sources)


def old_answer(snapshot, query):
    if query['profile'] == bt.QUERY_PROFILE:
        result = cohort.execute(snapshot, query)
    else:
        result = extended.execute(snapshot, query)
    scopes = {}
    for t in result['trajectories']:
        statuses = {b['status'] for b in t['bindings']}
        status = next((out for inside, out in FOLD if inside in statuses), 'NO_RECORDED_MATCH')
        if 'status' in t:
            assert status == t['status'], (status, t['status'])
        scopes[(t['patient_id'], t['episode_id'])] = (status, t['bindings'])
    return result, scopes


def compare(source, snapshot, query, mine, theirs):
    """The problems (strings) of a bridged answer against the older engine's, and the DD1 conditions met."""
    result, old = theirs
    problems, conditions = [], 0
    keys = {(s['patient_id'], s['episode_id']) for s in mine['scopes']}
    if keys != set(old):
        problems.append('scopes differ: %s vs %s' % (sorted(keys), sorted(old)))
    compile_edges = cohort.query_edges if query['profile'] == bt.QUERY_PROFILE else extended.compile_edges
    for s in mine['scopes']:
        key = (s['patient_id'], s['episode_id'])
        if key not in old:
            continue
        status, bindings = old[key]
        if dd1_condition(source, key):
            conditions += 1
            if (s['status'], s.get('code')) != ('refused', bridge.NON_BOX):
                problems.append('%s: DD1 condition holds, bridge %s' % (key, s['status']))
            continue
        if s['status'] != status:
            problems.append('%s: bridge %s %s, old %s' % (key, s['status'], s.get('code', ''), status))
            continue
        if status == 'NO_RECORDED_MATCH':
            continue
        want = {'CERTAIN_MATCH': 'CERTAIN', 'POSSIBLE_MATCH': 'POSSIBLE', 'INCOMPARABLE': 'INCOMPARABLE'}[status]
        theirs_with = [{k: v['event_id'] for k, v in b['slots'].items()} for b in bindings if b['status'] == want]
        if s.get('binding') not in theirs_with:
            problems.append('%s: binding %s not an old %s binding' % (key, s.get('binding'), want))
            continue
        if status == 'POSSIBLE_MATCH':
            names, edges, _ = scope_edges(source, key)
            events = {slot: snapshot.events[eid] for slot, eid in s['binding'].items()}
            compiled, _ = compile_edges(events, query['constraints'], snapshot.variables)
            pins = [e for slot, value in s['witness'].items()
                    for e in (Edge('pin+' + slot, events[slot]['start_var'], ZERO, value),
                              Edge('pin-' + slot, ZERO, events[slot]['start_var'], -value))]
            if not Network(names, edges + compiled + pins).feasible:
                problems.append('%s: witness %s does not complete' % (key, s['witness']))
    undecided = set(mine['undecided_patient_ids'])
    for name in ('certain_patient_ids', 'possible_patient_ids'):
        a, b = set(mine[name]), set(result[name])
        if a - undecided != b - undecided or not (a & undecided) <= b:
            problems.append('%s: bridge %s, old %s' % (name, sorted(a), sorted(b)))
    return problems, conditions


def check(source, query):
    snapshot = bt.prepare(source)
    mine = bridge.run(snapshot, query)
    return compare(source, snapshot, query, mine, old_answer(snapshot, query)), mine


# ---------------------------------------------------------------- the corpus (fixed in advance)

def example(name):
    d = ei.ROOT / 'examples' / name
    return json.loads((d / 'source.json').read_text()), json.loads((d / 'query.json').read_text())


EXT = [{'operator': op, 'left': 'a', 'right': 'b'} for op in extended.ALLEN]
EXT += [{'operator': 'gap', 'left': 'a', 'right': 'b', 'min_gap_us': lo, 'max_gap_us': lo + 2} for lo in (-1, 0, 2)]
EXT += [{'operator': 'minimum_overlap', 'left': 'a', 'right': 'b', 'minimum_us': d} for d in (1, 2, 3)]
EXT += [{'operator': 'duration', 'slot': 'a', 'minimum_us': lo, 'maximum_us': hi} for lo, hi in ((1, 2), (2, 3))]
BND = [{'operator': op, 'left': 'a', 'right': 'b'} for op in ('before', 'meets', 'overlaps')]
BND += [{'operator': 'gap', 'left': 'a', 'right': 'b', 'min_gap_us': lo, 'max_gap_us': hi} for lo, hi in ((0, 2), (2, 3))]


def c3():
    """The named scenarios, rebuilt here: this copy is the corpus."""
    out = []
    src, query = example('bounded-interval')
    out.append(('four_independent_outcomes', src, query))
    gap = deepcopy(query); gap['constraints'][0].update(operator='gap', min_gap_us=2, max_gap_us=2)
    out.append(('shared_anchor_proves_gap', src, gap))
    loose = deepcopy(src); loose['constraints'] = []
    out.append(('shared_anchor_uncorrelated', loose, gap))
    two = fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (1, 2), (3, 3))])
    for op in ('before', 'meets'):
        out.append(('individually_possible_' + op, two, pair(bt.QUERY_PROFILE, {'operator': op, 'left': 'a', 'right': 'b'})))
    out.append(('individually_possible_atoms_jointly_impossible', two, q(bt.QUERY_PROFILE, [('a', INF), ('b', SPC)], [
        {'operator': 'meets', 'left': 'a', 'right': 'b'}, {'id': 'also_before', 'operator': 'before', 'left': 'a', 'right': 'b'}])))
    fw = fixture([('a1', 'infusion', (0, 0), (1, 1)), ('a2', 'infusion', (1, 1), (2, 2)),
                  ('b', 'specimen_collection', (1, 2), (2, 3))],
                 [constraint('duration-upper', 'be', 'bs', 1), constraint('duration-lower', 'bs', 'be', -1)])
    out.append(('fixed_witness_quantifier_order', fw, pair(bt.QUERY_PROFILE, {'operator': 'meets', 'left': 'a', 'right': 'b'})))
    fw_box = deepcopy(fw); fw_box['constraints'] = []
    out.append(('fixed_witness_without_constraints', fw_box, pair(bt.QUERY_PROFILE, {'operator': 'meets', 'left': 'a', 'right': 'b'})))
    three = fixture([(n, 'infusion', (0, 3), (1, 4)) for n in 'abc'])
    out.append(('three_pairwise_possible_edges_form_impossible_cycle', three, q(bt.QUERY_PROFILE, [(n, INF) for n in 'abc'], [
        {'operator': 'before', 'left': x, 'right': y} for x, y in (('a', 'b'), ('b', 'c'), ('c', 'a'))])))
    for x, y in (('a', 'b'), ('b', 'c')):
        out.append(('pairwise_possible_' + x + y, three, q(bt.QUERY_PROFILE, [(n, INF) for n in 'abc'], [
            {'operator': 'before', 'left': x, 'right': y}])))
    out.append(('unconstrained_required_distinct_slots_with_subclass_selection',
                fixture([(n, 'infusion', (0, 1), (2, 3)) for n in 'abc']),
                q(bt.QUERY_PROFILE, [('a', PROCESS), ('b', PROCESS)], [])))
    ep = fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (3, 3), (4, 4))])
    ep['events'][1]['episode_id'] = 'other'
    for v in ep['variables'][2:]:
        v['episode_id'] = 'other'
    out.append(('no_cross_episode_binding', ep, query))
    dom = deepcopy(src)
    dom['events'].append({**dom['events'][-2], 'id': 'P4extra', 'record_id': 'R-P4extra'})
    dq = deepcopy(query)
    dq['slots'].append({'id': 'c', 'class_iri': INF})
    dq['constraints'].append({'id': 'impossible', 'left': 'a', 'right': 'c', 'operator': 'before'})
    out.append(('known_impossibility_dominates_incomparability', dom, dq))
    sh = fixture([('a', 'infusion', (0, 1), (2, 3)), ('b', 'specimen_collection', (2, 3), (4, 5))])
    sh['events'][1]['start_var'] = 'ae'
    out.append(('shared_variable_preserves_identity', sh, pair(bt.QUERY_PROFILE, {'operator': 'meets', 'left': 'a', 'right': 'b'})))
    for origin in (-2**63, 2**63 - 5):
        big = fixture([('a', 'infusion', (origin, origin), (origin + 1, origin + 1)),
                       ('b', 'specimen_collection', (origin + 2, origin + 2), (origin + 3, origin + 3))])
        out.append(('large_exact_integer_bounds_%d' % origin, big, query))
    unc = fixture([('a', 'infusion', (0, 1), (2, 4)), ('b', 'specimen_collection', (1, 3), (3, 5))])
    for i, c in enumerate(EXT):
        out.append(('uncertainty_against_enumerated_worlds_%d' % i, unc, pair(extended.PROFILE, c)))
    cm = fixture([('a1', 'infusion', (0, 0), (1, 1)), ('a2', 'infusion', (1, 1), (2, 2)),
                  ('b', 'specimen_collection', (1, 2), (3, 3))])
    out.append(('clock_mismatch_and_fixed_witness_meets', cm, pair(extended.PROFILE, {'operator': 'meets', 'left': 'a', 'right': 'b'})))
    out.append(('clock_mismatch_and_fixed_witness_during', add_clock(deepcopy(cm), 'd', {'b'}),
                pair(extended.PROFILE, {'operator': 'during', 'left': 'a', 'right': 'b'})))
    # New cases.
    b3 = fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (3, 3), (4, 4)),
                  ('x', 'infusion', (0, 2), (1, 3)), ('y', 'specimen_collection', (3, 5), (4, 6))],
                 [constraint('anchor', 'ys', 'xs', 3), constraint('anchor-lower', 'xs', 'ys', -3)])
    for e in b3['events'][2:]:
        e['episode_id'] = 'F'
    for v in b3['variables'][4:]:
        v['episode_id'] = 'F'
    out.append(('B3_two_episodes_one_non_box', b3, query))
    mc = add_clock(fixture([('a1', 'infusion', (0, 0), (1, 1)), ('b1', 'specimen_collection', (2, 2), (3, 3)),
                            ('b2', 'specimen_collection', (0, 0), (1, 1))]), 'd', {'b2'})
    out.append(('multi_clock_certain_beside_cross_clock', mc, query))
    mc2 = add_clock(fixture([('a1', 'infusion', (0, 0), (1, 1)), ('b1', 'specimen_collection', (0, 0), (1, 1)),
                             ('b2', 'specimen_collection', (2, 2), (3, 3))]), 'd', {'b2'})
    out.append(('multi_clock_none_beside_cross_clock', mc2, query))
    xo = add_clock(fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (0, 0), (5, 5))]), 'd', {'b'})
    mo = {'operator': 'minimum_overlap', 'left': 'a', 'right': 'b', 'minimum_us': 2}
    out.append(('cross_clock_minimum_overlap', xo, pair(extended.PROFILE, mo)))
    out.append(('cross_clock_minimum_overlap_with_duration', xo, q(extended.PROFILE, [('a', INF), ('b', SPC)], [
        mo, {'id': 'd', 'operator': 'duration', 'slot': 'a', 'minimum_us': 1, 'maximum_us': 1}])))
    out.append(('same_clock_minimum_overlap_contradicts_duration', fixture([
        ('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (0, 0), (5, 5))]),
        q(extended.PROFILE, [('a', INF), ('b', SPC)], [mo, {'id': 'd', 'operator': 'duration', 'slot': 'a',
                                                             'minimum_us': 1, 'maximum_us': 1}])))
    out.append(('distinct_one_infusion', fixture([('x', 'infusion', (0, 0), (1, 1))]),
                q(bt.QUERY_PROFILE, [('a', INF), ('b', INTERVAL)], [])))
    out.append(('distinct_two_infusions', fixture([('x', 'infusion', (0, 0), (1, 1)), ('z', 'infusion', (0, 1), (2, 3))]),
                q(bt.QUERY_PROFILE, [('a', INF), ('b', INTERVAL)], [])))
    out.append(('distinct_equals_needs_two', fixture([('x', 'infusion', (0, 0), (2, 2)), ('z', 'infusion', (0, 1), (2, 3))]),
                q(extended.PROFILE, [('a', INF), ('b', INF)], [{'operator': 'equals', 'left': 'a', 'right': 'b'}])))
    rb2 = fixture([('x', 'infusion', (0, 10), (0, 10)), ('y', 'specimen_collection', (0, 10), (11, 12))],
                  [constraint('xs-ys', 'xs', 'ys', 9)])
    out.append(('proper_tightened_constraint_box_answered', rb2, q(bt.QUERY_PROFILE, [('a', INF), ('b', SPC)], [
        {'operator': 'before', 'left': 'a', 'right': 'b'}])))
    for case in ('strict', 'inverse', 'overlap_durations', 'overlap_cross', 'distinct'):
        out.append(('mutant_case_' + case, *NegativeControlTests.case(case)))
    seg = add_clock(fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (2, 2), (3, 3)),
                             ('s', 'infusion', (5, 5), (6, 6))]), 'd', {'s'})
    out.append(('untagged_event_on_unassigned_clock', seg, query))
    return out


def c4():
    rng = random.Random(0)
    singles = [fixture([('a', 'infusion', (s, s), (e, e)), ('b', 'specimen_collection', (u, u), (v, v))])
               for s, e, u, v in product(range(5), repeat=4) if s < e and u < v]
    uncertain = []
    for seed in range(2001, 2061):
        rng = random.Random(seed)
        events = []
        for name, kind in (('a', 'infusion'), ('b', 'specimen_collection')):
            s0 = rng.randrange(4)
            e0 = s0 + rng.randrange(3)
            e1 = max(e0, s0 + 1) + rng.randrange(3)
            events.append((name, kind, (s0, s0 + rng.randrange(3)), (e0, e1)))
        uncertain.append(fixture(events))
    batch = combine(singles + uncertain)
    return [('C4_%s_%d' % (profile, i), batch, pair(profile, c))
            for profile, cs in ((extended.PROFILE, EXT), (bt.QUERY_PROFILE, BND)) for i, c in enumerate(cs)]


def c5_case(seed):
    """One seeded random scope and query, built from a feasible world so that the source is consistent."""
    rng = random.Random(seed)
    kinds = ['infusion', 'specimen_collection', 'infusion', 'specimen_collection'][:rng.choice((3, 4))]
    world, events = {}, []
    for i, kind in enumerate(kinds):
        s = rng.randrange(5)
        world['e%ds' % i], world['e%de' % i] = s, s + 1 + rng.randrange(3)
    shared = len(kinds) > 1 and rng.random() < 0.6
    if shared:
        width = world['e1e'] - world['e1s']
        world['e1s'] = world['e0e']
        world['e1e'] = world['e1s'] + width
    for i, kind in enumerate(kinds):
        r = lambda v: (world[v] - rng.randrange(2), world[v] + rng.randrange(2))
        events.append(('e%d' % i, kind, r('e%ds' % i), r('e%de' % i)))
    src = fixture(events)
    if shared:
        src['variables'] = [v for v in src['variables'] if v['id'] != 'e1s']
        src['events'][1]['start_var'] = 'e0e'
    if rng.random() < 0.4:
        movable = [e['id'] for e in src['events'] if not (shared and e['id'] in ('e0', 'e1'))]
        if movable:
            add_clock(src, 'd', {rng.choice(movable)})
    if rng.random() < 0.3:
        clock = {v['id']: v['clock_id'] for v in src['variables']}
        names = sorted(clock)
        x, y = rng.sample(names, 2)
        if clock[x] == clock[y]:
            src['constraints'].append(constraint('k', x, y, world[x] - world[y] + rng.randrange(2)))
    classes = [INF, SPC, INTERVAL]
    slots = [(n, rng.choice(classes)) for n in 'abc']
    bounded = rng.random() < 0.5
    cs = []
    for i in range(rng.randrange(1, 4)):
        x, y = rng.sample('abc', 2)
        if bounded:
            op = rng.choice(['before', 'meets', 'overlaps', 'gap'])
            c = {'operator': op, 'left': x, 'right': y}
            if op == 'gap':
                c.update(min_gap_us=rng.randrange(2), max_gap_us=2 + rng.randrange(2))
        else:
            op = rng.choice(list(extended.ALLEN) + ['gap', 'minimum_overlap', 'duration'])
            c = {'operator': op, 'left': x, 'right': y}
            if op == 'gap':
                lo = rng.randrange(-2, 2)
                c.update(min_gap_us=lo, max_gap_us=lo + rng.randrange(3))
            elif op == 'minimum_overlap':
                c['minimum_us'] = 1 + rng.randrange(2)
            elif op == 'duration':
                c = {'operator': 'duration', 'slot': x, 'minimum_us': 1 + rng.randrange(2)}
                c['maximum_us'] = c['minimum_us'] + rng.randrange(2)
        cs.append(dict(c, id='k%d' % i))
    return src, q(bt.QUERY_PROFILE if bounded else extended.PROFILE, slots, cs, 'seed%d' % seed)


def reference_status(src, query):
    """The bounded profile's scope status by finite worlds, for one single-clock scope (bounded operators only)."""
    scope = ('P', 'E')
    worlds = reference.worlds(src, scope)
    events = {e['id']: e for e in src['events']}
    types = {k: bt.selected_classes({'event_kind': k}) for k in bt.KINDS}
    cands = [[e for e in sorted(events) if s['class_iri'] in types[events[e]['event_kind']]] for s in query['slots']]
    best = 'NO_RECORDED_MATCH'
    for choice in product(*cands):
        if len(set(choice)) < len(choice):
            continue
        binding = {s['id']: events[e] for s, e in zip(query['slots'], choice)}
        status = reference.classify(src, binding, query['constraints'], worlds)
        status = {'CERTAIN': 'CERTAIN_MATCH', 'POSSIBLE': 'POSSIBLE_MATCH'}.get(status, 'NO_RECORDED_MATCH')
        if bridge.RANK[status] > bridge.RANK[best]:
            best = status
    return best


def corpus():
    out = [('C1_' + n, *example(d)) for n, d in (('bounded_example', 'bounded-interval'),)]
    out += [('C2_extended_example', *example('extended-interval-query'))]
    out += [('C3_' + n, s, qq) for n, s, qq in c3()]
    out += c4()
    out += [('C5_seed%d' % seed, *c5_case(seed)) for seed in range(1001, 1201)]
    return out


@lru_cache(maxsize=None)
def results():
    start = time.monotonic()
    rows = []
    for name, src, query in corpus():
        (problems, conditions), mine = check(src, query)
        rows.append((name, src, query, problems, conditions, mine))
    return rows, time.monotonic() - start


def counts(rows):
    statuses = Counter()
    for *_, mine in rows:
        statuses.update(s['status'] if s['status'] != 'refused' else 'DD1' if s.get('code') == bridge.NON_BOX
                        else 'refused:' + s['code'] for s in mine['scopes'])
    return statuses


# ---------------------------------------------------------------- tests

class MappingTests(unittest.TestCase):
    def test_every_relation_translates_to_its_conjunction(self):
        rows = {
            'before': [('a', 'end', 'b', 'start', 1, None)], 'meets': [('a', 'end', 'b', 'start', 0, 0)],
            'overlaps': [('a', 'start', 'b', 'start', 1, None), ('b', 'start', 'a', 'end', 1, None), ('a', 'end', 'b', 'end', 1, None)],
            'starts': [('a', 'start', 'b', 'start', 0, 0), ('a', 'end', 'b', 'end', 1, None)],
            'during': [('b', 'start', 'a', 'start', 1, None), ('a', 'end', 'b', 'end', 1, None)],
            'finishes': [('b', 'start', 'a', 'start', 1, None), ('a', 'end', 'b', 'end', 0, 0)],
            'equals': [('a', 'start', 'b', 'start', 0, 0), ('a', 'end', 'b', 'end', 0, 0)]}
        swap = {'a': 'b', 'b': 'a'}
        for op, want in rows.items():
            self.assertEqual(bridge.parts({'operator': op, 'left': 'a', 'right': 'b'}), [('rel',) + r for r in want])
        for inv, fwd in bridge.INVERSE.items():
            self.assertEqual(bridge.parts({'operator': inv, 'left': 'a', 'right': 'b'}),
                             [('rel', swap[f], fp, swap[t], tp, lo, hi) for f, fp, t, tp, lo, hi in rows[fwd]])

    def test_metric_predicates_and_the_query_shape(self):
        query = q(extended.PROFILE, [('a', INF), ('START', SPC)], [
            {'operator': 'gap', 'left': 'a', 'right': 'START', 'min_gap_us': -2, 'max_gap_us': 3},
            {'operator': 'minimum_overlap', 'left': 'a', 'right': 'START', 'minimum_us': 2},
            {'operator': 'duration', 'slot': 'a', 'minimum_us': 1, 'maximum_us': 5}])
        out = bridge.translate(query)
        self.assertEqual(out['steps'], [
            {'id': 'a', 'concept': 'slot:a', 'occurrence': 'any', 'duration': {'min': 2, 'max': 5}},
            {'id': 'slot:START', 'concept': 'slot:START', 'occurrence': 'any', 'duration': {'min': 2}}])
        self.assertEqual([(r['id'], r['from'], r['from_point'], r['to'], r['to_point'], r.get('min'), r.get('max'))
                          for r in out['relations']],
                         [('c0.0', 'a', 'end', 'slot:START', 'start', -2, 3),
                          ('c1.0', 'a', 'start', 'slot:START', 'end', 2, None),
                          ('c1.1', 'slot:START', 'start', 'a', 'end', 2, None)])
        self.assertEqual((out['profile'], out['scope'], out['budget'], out['search_budget']),
                         ('trajectory-graph-1.0', 'any', 0, bridge.SEARCH_BUDGET))
        self.assertIsNone(bridge.translate(q(extended.PROFILE, [('a', INF), ('b', SPC)], [
            {'operator': 'minimum_overlap', 'left': 'a', 'right': 'b', 'minimum_us': 3},
            {'operator': 'duration', 'slot': 'a', 'minimum_us': 1, 'maximum_us': 2}])))
        self.assertEqual(bridge.translate(q(extended.PROFILE, [('a', INF), ('b', SPC)], [
            {'operator': 'minimum_overlap', 'left': 'a', 'right': 'b', 'minimum_us': 3},
            {'id': 'd', 'operator': 'duration', 'slot': 'a', 'minimum_us': 1, 'maximum_us': 2}]), kept=['d'])['steps'][0]['duration'],
            {'min': 1, 'max': 2})

    def test_untagged_events_carry_the_placeholder(self):
        seen = []
        original = bridge._api.match_events
        def spy(query, patients):
            seen.extend(e['concepts'] for p in patients for e in p['events'])
            return original(query, patients)
        name, src, query = next(c for c in c3() if c[0] == 'untagged_event_on_unassigned_clock')
        with mock.patch.object(bridge._api, 'match_events', spy):
            bridge.run(bt.prepare(src), query)
        self.assertIn([bridge.UNTAGGED], seen)
        self.assertTrue(all(c for c in seen))
        # an event whose last tag a branch removed is sent the same way
        patient = bridge._patient(('P', 'E'), [{'id': 'x', 'start_var': 'xs', 'end_var': 'xe'}],
                                  {'xs': (0, 0), 'xe': (1, 1)}, {'x': set()})
        self.assertEqual(patient['events'][0]['concepts'], [bridge.UNTAGGED])


class RefusalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source, cls.query = example('bounded-interval')
        cls.snapshot = bt.prepare(cls.source)

    def code(self, fn, *args):
        try:
            fn(*args)
        except ei.ContractError as error:
            return str(error)
        except jsonschema.ValidationError:
            return 'UNCODED_SCHEMA_ERROR'
        return None

    def same(self, query, snapshot=None, expected=None):
        snapshot = snapshot or self.snapshot
        mine = self.code(bridge.run, snapshot, query)
        old = self.code(cohort.execute if query.get('profile') == bt.QUERY_PROFILE else extended.execute, snapshot, query)
        if expected:
            self.assertEqual(mine, expected)
        return mine, old

    def test_query_refusals_are_the_old_engines_codes(self):
        cases = []
        b = deepcopy(self.query); b['slots'].append(dict(b['slots'][0])); cases.append((b, 'DUPLICATE_SLOT'))
        b = deepcopy(self.query); b['constraints'][0]['right'] = 'zz'; cases.append((b, 'INVALID_SLOT_REFERENCE'))
        b = deepcopy(self.query); b['constraints'][0].update(operator='gap', min_gap_us=3, max_gap_us=1)
        cases.append((b, 'INVALID_GAP_BOUNDS'))
        b = deepcopy(self.query); b['constraints'].append(dict(b['constraints'][0])); cases.append((b, 'DUPLICATE_IDENTIFIER:id'))
        b = deepcopy(self.query); b['constraints'][0]['operator'] = 'during'; cases.append((b, 'INVALID_QUERY_SCHEMA'))
        for query, code in cases:
            mine, old = self.same(query, expected=code)
            self.assertEqual(mine, old, query)
        e = pair(extended.PROFILE, {'operator': 'during', 'left': 'a', 'right': 'b'})
        for mutate, code in ((lambda x: x['constraints'].append(dict(x['constraints'][0])), 'DUPLICATE_CONSTRAINT'),
                             (lambda x: x['slots'][0].update(class_iri='urn:unknown'), 'UNSUPPORTED_SELECTOR'),
                             (lambda x: x['constraints'].__setitem__(0, {'id': 'c', 'operator': 'duration', 'slot': 'a',
                                                                         'minimum_us': 3, 'maximum_us': 2}), 'REVERSED_BOUNDS')):
            bad = deepcopy(e); mutate(bad)
            mine, old = self.same(bad, expected=code)
            self.assertEqual(mine, old)
        bad = deepcopy(e); bad['constraints'][0]['minimum_us'] = 1   # the one renamed refusal
        self.assertEqual(self.code(bridge.run, self.snapshot, bad), 'INVALID_QUERY_SCHEMA')
        with self.assertRaises(Exception) as caught:
            extended.execute(self.snapshot, bad)
        self.assertNotIsInstance(caught.exception, ei.ContractError)
        self.assertEqual(self.code(bridge.run, self.snapshot, {'profile': 'interval-cohort-1.0'}),
                         'UNSUPPORTED_SOURCE_QUERY_PROFILE')

    def test_each_profile_keeps_its_check_order(self):
        other = replace(self.snapshot, source=dict(self.snapshot.source, profile='patient-local-1.0'))
        b = deepcopy(self.query); b['slots'].append(dict(b['slots'][0]))
        self.assertEqual(self.same(b, other), ('UNSUPPORTED_SNAPSHOT_PROFILE', 'UNSUPPORTED_SNAPSHOT_PROFILE'))
        e = pair(extended.PROFILE, {'operator': 'during', 'left': 'a', 'right': 'b'}); e['slots'].append(dict(e['slots'][0]))
        self.assertEqual(self.same(e, other), ('DUPLICATE_SLOT', 'DUPLICATE_SLOT'))
        self.assertEqual(self.same(pair(extended.PROFILE, {'operator': 'during', 'left': 'a', 'right': 'b'}), other),
                         ('UNSUPPORTED_SNAPSHOT_PROFILE', 'UNSUPPORTED_SNAPSHOT_PROFILE'))

    def test_scope_refusals_and_undecided(self):
        src = fixture([('x', 'infusion', (0, 0), (1, 1)), ('z', 'infusion', (0, 1), (2, 3))])
        query = q(bt.QUERY_PROFILE, [('a', INF), ('b', INTERVAL)], [])
        snap = bt.prepare(src)
        with mock.patch.object(bridge, 'DISTINCT_EVENTS_BRANCH_LIMIT', 1):
            self.assertEqual(bridge.run(snap, query)['scopes'][0]['code'], 'DISTINCT_EVENTS_BRANCH_LIMIT')
        with mock.patch.object(bridge, 'CLOCK_ASSIGNMENT_LIMIT', 1):
            two = bt.prepare(add_clock(deepcopy(src), 'd', {'z'}))
            out = bridge.run(two, query)
            self.assertEqual((out['scopes'][0]['status'], out['scopes'][0]['code']), ('refused', 'CLOCK_ASSIGNMENT_LIMIT'))
            self.assertEqual(out['undecided_patient_ids'], ['P'])
        def refuse(query, patients):
            raise ValueError('EMPTY_SHARED_VARIABLE: injected')
        with mock.patch.object(bridge._api, 'match_events', refuse):
            s = bridge.run(snap, query)['scopes'][0]
            self.assertEqual((s['status'], s['code']), ('refused', 'EMPTY_SHARED_VARIABLE'))
        def stopped(query, patients):
            return {'results': [{'patient_id': patients[0]['patient_id'], 'status': 'possible', 'complete': False,
                                 'binding': {'a': 'x', 'b': 'z'}, 'witness': {}}]}
        with mock.patch.object(bridge._api, 'match_events', stopped):
            s = bridge.run(snap, query)['scopes'][0]
            self.assertEqual((s['status'], s['code']), ('unresolved', 'EXACT_SEARCH_STOPPED'))
        def budget(query, patients):
            return {'results': [{'patient_id': patients[0]['patient_id'], 'status': 'unresolved',
                                 'reason': 'SEARCH_BUDGET_EXHAUSTED'}]}
        with mock.patch.object(bridge._api, 'match_events', budget):
            self.assertEqual(bridge.run(snap, query)['scopes'][0]['code'], 'SEARCH_BUDGET_EXHAUSTED')

    def test_inconsistent_source_and_cli(self):
        source = deepcopy(self.source)
        source['constraints'].append(constraint('contradiction', 'P1ae', 'P1as', 0))
        with self.assertRaises(bt.InconsistentSource):
            bt.prepare(source)
        run = subprocess.run([sys.executable, '-m', 'patterns.interval_bridge', '--source', 'examples/bounded-interval/source.json',
                              '--query', 'examples/bounded-interval/query.json'], cwd=ei.ROOT, capture_output=True,
                             text=True, check=True)
        out = json.loads(run.stdout)
        self.assertEqual(out['statuses'], {'P1/E1': 'refused', 'P2/E1': 'POSSIBLE_MATCH', 'P3/E1': 'NO_RECORDED_MATCH',
                                           'P4/E1': 'INCOMPARABLE'})
        self.assertEqual(out['certificates'], 'not_produced')


class DifferentialTests(unittest.TestCase):
    def test_no_difference_outside_dd1(self):
        rows, _ = results()
        problems = [(name, p) for name, *_, ps, _, _ in rows for p in ps]
        self.assertEqual(problems, [])

    def test_dd1_is_taken_iff_its_condition_holds(self):
        rows, _ = results()
        taken = sum(m['summary']['dd1'] for *_, m in rows)
        held = sum(c for *_, c, _ in rows)
        self.assertEqual(taken, held)
        self.assertGreater(held, 0)

    def test_the_committed_examples(self):
        rows, _ = results()
        by = {name: mine for name, _, _, _, _, mine in rows}
        self.assertEqual(by['C1_bounded_example']['statuses'],
                         {'P1/E1': 'refused', 'P2/E1': 'POSSIBLE_MATCH', 'P3/E1': 'NO_RECORDED_MATCH', 'P4/E1': 'INCOMPARABLE'})
        src, query = example('bounded-interval')   # verification/bounded-interval-run/ is a git-ignored CLI output
        old = cohort.execute(bt.prepare(src), query)
        self.assertEqual({t['patient_id']: t['status'] for t in old['trajectories']},
                         {'P1': 'CERTAIN_MATCH', 'P2': 'POSSIBLE_MATCH', 'P3': 'NO_RECORDED_MATCH', 'P4': 'INCOMPARABLE'})
        self.assertEqual(by['C2_extended_example']['statuses'], {'P/E': 'CERTAIN_MATCH'})
        self.assertEqual(by['C3_B3_two_episodes_one_non_box']['statuses'], {'P/E': 'CERTAIN_MATCH', 'P/F': 'refused'})
        self.assertEqual(by['C3_proper_tightened_constraint_box_answered']['summary']['dd1'], 0)

    def test_zero_undecided_and_caps_never_hit(self):
        rows, _ = results()
        bad = [(name, s['status'], s.get('code')) for name, *_, mine in rows for s in mine['scopes']
               if s['status'] == 'unresolved' or (s['status'] == 'refused' and s.get('code') != bridge.NON_BOX)]
        self.assertEqual(bad, [])
        self.assertLessEqual(max(m['summary']['max_calls_per_run'] for *_, m in rows), bridge.DISTINCT_EVENTS_BRANCH_LIMIT)

    def test_c5_bounded_single_clock_cases_agree_with_finite_worlds(self):
        checked = 0
        for seed in range(1001, 1201):
            src, query = c5_case(seed)
            if query['profile'] != bt.QUERY_PROFILE or len({v['clock_id'] for v in src['variables']}) > 1 \
                    or dd1_condition(src, ('P', 'E')):
                continue
            mine = bridge.run(bt.prepare(src), query)
            self.assertEqual(mine['statuses']['P/E'], reference_status(src, query), seed)
            checked += 1
        self.assertGreater(checked, 20)

    def test_counts_line_in_the_doc(self):
        rows, seconds = results()
        c = counts(rows)
        line = 'cases %d, scopes %d: %s; DD1 conditions %d; engine calls %d; largest run %d calls' % (
            len(rows), sum(c.values()), ', '.join('%s %d' % kv for kv in sorted(c.items())),
            sum(cond for *_, cond, _ in rows), sum(m['summary']['engine_calls'] for *_, m in rows),
            max(m['summary']['max_calls_per_run'] for *_, m in rows))
        doc = re.search(r'<!-- bridge-counts:start -->\n(.*)\n<!-- bridge-counts:end -->', DOC.read_text())
        self.assertIsNotNone(doc, 'docs/interval-bridges.md has no bridge-counts block')
        self.assertEqual(doc.group(1), line)


# ---------------------------------------------------------------- negative controls

def _parts_strict_zero(c):
    return [p[:5] + (0, p[6]) if p[0] == 'rel' and p[5] == 1 else p for p in ORIGINAL_PARTS(c)]


def _parts_no_swap(c):
    if c['operator'] in bridge.INVERSE:
        return ORIGINAL_PARTS(dict(c, operator=bridge.INVERSE[c['operator']]))
    return ORIGINAL_PARTS(c)


def _parts_no_overlap_durations(c):
    return [p for p in ORIGINAL_PARTS(c) if not (c['operator'] == 'minimum_overlap' and p[0] == 'dur')]


def _parts_no_cross_pair(c):
    return [p for p in ORIGINAL_PARTS(c)
            if not (c['operator'] == 'minimum_overlap' and p[:5] == ('rel', c['right'], 'start', c['left'], 'end'))]


def _scope_one_grid(query, scope, events, network, variables, types, stats):
    flat = {k: dict(v, clock_id='one') for k, v in variables.items()}
    return ORIGINAL_SCOPE(query, scope, events, network, flat, types, stats)


ORIGINAL_PARTS, ORIGINAL_SCOPE = bridge.parts, bridge._scope


class NegativeControlTests(unittest.TestCase):
    MUTANTS = {
        'strict_min_zero': ('parts', _parts_strict_zero, 'strict', 'NO_RECORDED_MATCH'),
        'inverses_not_swapped': ('parts', _parts_no_swap, 'inverse', 'NO_RECORDED_MATCH'),
        'overlap_durations_dropped': ('parts', _parts_no_overlap_durations, 'overlap_durations', 'NO_RECORDED_MATCH'),
        'overlap_cross_pair_dropped': ('parts', _parts_no_cross_pair, 'overlap_cross', 'NO_RECORDED_MATCH'),
        'no_clock_tagging': ('_scope', _scope_one_grid, 'p4', 'INCOMPARABLE'),
        'distinctness_disabled': ('_reused', lambda binding: None, 'distinct', 'NO_RECORDED_MATCH'),
        'non_box_check_disabled': ('non_box', lambda network, bounds: [], 'p1', 'CERTAIN_MATCH'),
    }

    @staticmethod
    def case(name):
        bsrc, bquery = example('bounded-interval')
        one = lambda pid: dict(bsrc, clocks=bsrc['clocks'],
                               variables=[v for v in bsrc['variables'] if v['patient_id'] == pid],
                               events=[e for e in bsrc['events'] if e['patient_id'] == pid],
                               constraints=[c for c in bsrc['constraints'] if c['left_var'].startswith(pid)])
        mo = lambda a, b: (fixture([('a', 'infusion', (a[0], a[0]), (a[1], a[1])), ('b', 'specimen_collection', (b[0], b[0]), (b[1], b[1]))]),
                           pair(extended.PROFILE, {'operator': 'minimum_overlap', 'left': 'a', 'right': 'b', 'minimum_us': 2}))
        return {
            'strict': (fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (1, 1), (2, 2))]),
                       pair(extended.PROFILE, {'operator': 'before', 'left': 'a', 'right': 'b'})),
            'inverse': (fixture([('a', 'infusion', (0, 0), (1, 1)), ('b', 'specimen_collection', (2, 2), (3, 3))]),
                        pair(extended.PROFILE, {'operator': 'after', 'left': 'a', 'right': 'b'})),
            'overlap_durations': mo((1, 2), (0, 5)),
            'overlap_cross': mo((0, 4), (3, 8)),
            'p4': (one('P4'), bquery),
            'distinct': (fixture([('x', 'infusion', (0, 0), (1, 1))]), q(bt.QUERY_PROFILE, [('a', INF), ('b', INTERVAL)], [])),
            'p1': (one('P1'), bquery),
        }[name]

    def test_each_mutant_is_caught_by_its_named_case(self):
        for mutant, (attr, fn, case, old_status) in self.MUTANTS.items():
            src, query = self.case(case)
            with self.subTest(mutant=mutant):
                snap = bt.prepare(src)
                _, old = old_answer(snap, query)
                self.assertEqual([s for s, _ in old.values()], [old_status])
                self.assertEqual(check(src, query)[0][0], [])
                with mock.patch.object(bridge, attr, fn):
                    self.assertNotEqual(check(src, query)[0][0], [], mutant)

    def test_each_mutant_is_caught_by_the_named_corpus(self):
        named = [(n, s, qq) for n, s, qq in corpus() if not n.startswith(('C4_', 'C5_'))]
        for mutant, (attr, fn, _, _) in self.MUTANTS.items():
            with self.subTest(mutant=mutant), mock.patch.object(bridge, attr, fn):
                caught = sum(bool(check(s, qq)[0][0]) for _, s, qq in named)
                self.assertGreater(caught, 0, mutant)


if __name__ == '__main__':
    unittest.main()
