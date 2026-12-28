"""Bridges from the bounded-interval and extended-interval query profiles into the query surface (roadmap W10).

    from patterns import bounded_intervals, interval_bridge
    snapshot = bounded_intervals.prepare(source)          # a `bounded-interval-1.0` source
    answer = interval_bridge.run(snapshot, query)         # `bounded-interval-query-1.0` or `extended-interval-query-1.0`

A query of either older profile is translated into a `trajectory-graph-1.0` query, the served request's `query` key
(docs/query-surface.md), and answered by the surface engine through the public facade (`api.match_events`), on the
bounded profile's own grid: integer microseconds from each clock's origin. Each bounded scope (patient, episode) is one
engine patient. The answer comes back in the source profile's vocabulary (CERTAIN_MATCH, POSSIBLE_MATCH, INCOMPARABLE,
NO_RECORDED_MATCH), or as `refused` / `unresolved` with a stable code. docs/interval-bridges.md gives the mapping, the
refusals and the one declared difference (DD1: a scope whose source constraints the tightened box does not imply is
refused, SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE), and `patterns/test_interval_bridge.py` checks the bridge against the
older engines on their fixtures.

Two parts are the bridge's own, because the surface does not offer them:
- distinct events across slots: the engine may bind one event to two steps, so a reused binding is split into two
  branches (the event removed from one slot or the other) until each leaf is `none` or a binding of distinct events;
- clock comparability: each slot is given one clock in turn, a constraint between slots on different clocks is dropped
  with all of its parts (as `extended_interval_query.compile_edges` skips it), and a binding found with something dropped
  is INCOMPARABLE, as the older engines report it.

This module imports modules only, never a name (the by-name scanners in tools/ see nothing), and no report binds it.
"""
import argparse
from collections import Counter
import hashlib
from itertools import product
import json
from pathlib import Path

import jsonschema

from . import api as _api
from . import bounded_intervals as _bt
from . import exact_intervals as _ei
from . import extended_interval_query as _eq
from . import temporal_stn as _stn

PROFILE = 'interval-bridge-1.0'
BOUNDED = _bt.QUERY_PROFILE
EXTENDED = _eq.PROFILE
UNTAGGED = 'bridge:untagged'   # the one concept of an event no step can bind in a run; no step names it
SLOT_PREFIX = 'slot:'
CLOCK_ASSIGNMENT_LIMIT = 256
DISTINCT_EVENTS_BRANCH_LIMIT = 64   # engine calls in one clock-assignment run
SEARCH_BUDGET = 40_000              # the engine's default, stated
RANK = {'NO_RECORDED_MATCH': 0, 'INCOMPARABLE': 1, 'POSSIBLE_MATCH': 2, 'CERTAIN_MATCH': 3}
NON_BOX = 'SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE'
INVERSE = {'after': 'before', 'met_by': 'meets', 'overlapped_by': 'overlaps', 'started_by': 'starts',
           'contains': 'during', 'finished_by': 'finishes'}
FILES = ('patterns/interval_bridge.py', 'patterns/api.py', 'patterns/trajectory_graph.py', 'patterns/trajectory_times.py',
         'patterns/temporal_stn.py', 'patterns/bounded_intervals.py', 'patterns/extended_interval_query.py')
_ANCHORS = ('START', 'END')


def require(condition, code):
    _ei.require(condition, code)


# ---------------------------------------------------------------- the query

def validate(snapshot, query):
    """Each older profile's own checks, in its own order (bounded: snapshot, then query; extended: query, then snapshot).
    The one renamed refusal: extended's schema failure, a bare jsonschema error, is INVALID_QUERY_SCHEMA."""
    profile = query.get('profile') if isinstance(query, dict) else None
    require(profile in (BOUNDED, EXTENDED), 'UNSUPPORTED_SOURCE_QUERY_PROFILE')
    if profile == BOUNDED:
        require(snapshot.source['profile'] == _bt.PROFILE_ID, 'UNSUPPORTED_SNAPSHOT_PROFILE')
        _bt.validate(query, query=True)
    else:
        try:
            _eq.validate(query)
        except jsonschema.ValidationError as error:
            raise _ei.ContractError('INVALID_QUERY_SCHEMA') from error
        require(snapshot.source['profile'] == _bt.PROFILE_ID, 'UNSUPPORTED_SNAPSHOT_PROFILE')
    return profile


def parts(c):
    """A constraint's parts: ('rel', from, from_point, to, to_point, min, max) and ('dur', slot, min, max), in slot ids.
    Every row is the conjunction `extended_interval_query.compile_edges` writes, strictness being `min` 1."""
    op = c['operator']
    if op == 'duration':
        return [('dur', c['slot'], c['minimum_us'], c['maximum_us'])]
    a, b = c['left'], c['right']
    if op in INVERSE:
        op, a, b = INVERSE[op], b, a
    S, E = 'start', 'end'
    if op == 'gap':
        return [('rel', a, E, b, S, c['min_gap_us'], c['max_gap_us'])]
    if op == 'minimum_overlap':
        d = c['minimum_us']
        return [('rel', a, S, b, E, d, None), ('rel', b, S, a, E, d, None), ('dur', a, d, None), ('dur', b, d, None)]
    table = {
        'before': [(a, E, b, S, 1, None)],
        'meets': [(a, E, b, S, 0, 0)],
        'overlaps': [(a, S, b, S, 1, None), (b, S, a, E, 1, None), (a, E, b, E, 1, None)],
        'starts': [(a, S, b, S, 0, 0), (a, E, b, E, 1, None)],
        'during': [(b, S, a, S, 1, None), (a, E, b, E, 1, None)],
        'finishes': [(b, S, a, S, 1, None), (a, E, b, E, 0, 0)],
        'equals': [(a, S, b, S, 0, 0), (a, E, b, E, 0, 0)]}
    return [('rel',) + row for row in table[op]]


def step_id(slot):
    """A slot's step id: the slot id, unless it is an engine anchor name."""
    return SLOT_PREFIX + slot if slot in _ANCHORS else slot


def translate(query, kept=None):
    """The surface query (`trajectory-graph-1.0`) for a validated query of either profile, over the constraints whose ids
    are in `kept` (all by default). None when the kept duration bounds of some step are contradictory: then every binding
    is impossible in the older engines, since a duration is always comparable."""
    kept = {c['id'] for c in query['constraints']} if kept is None else set(kept)
    durations = {s['id']: [None, None] for s in query['slots']}
    relations = []
    for c in query['constraints']:
        if c['id'] not in kept:
            continue
        for k, part in enumerate(parts(c)):
            if part[0] == 'dur':
                _, slot, lo, hi = part
                d = durations[slot]
                d[0] = lo if d[0] is None else max(d[0], lo)
                if hi is not None:
                    d[1] = hi if d[1] is None else min(d[1], hi)
                continue
            _, f, fp, t, tp, lo, hi = part
            r = {'id': f'{c["id"]}.{k}', 'kind': 'after', 'from': step_id(f), 'from_point': fp,
                 'to': step_id(t), 'to_point': tp}
            if lo is not None:
                r['min'] = lo
            if hi is not None:
                r['max'] = hi
            relations.append(r)
    steps = []
    for s in query['slots']:
        step = {'id': step_id(s['id']), 'concept': SLOT_PREFIX + s['id'], 'occurrence': 'any'}
        lo, hi = durations[s['id']]
        if lo is not None and hi is not None and lo > hi:
            return None
        if lo is not None or hi is not None:
            step['duration'] = {k: v for k, v in (('min', lo), ('max', hi)) if v is not None}
        steps.append(step)
    return {'profile': _api.engine_profile(), 'scope': 'any', 'steps': steps, 'relations': relations, 'budget': 0,
            'search_budget': SEARCH_BUDGET}


# ---------------------------------------------------------------- the source

def tightened(network):
    """Each variable's minimal bounds in its scope's source network (bounds, source and proper edges)."""
    return {v: (-network.bound(_stn.ZERO, v)[0], network.bound(v, _stn.ZERO)[0])
            for v in network.names if v != _stn.ZERO}


def non_box(network, bounds):
    """The scope's source edges the tightened box does not imply (max(left) - min(right) > upper)."""
    return sorted(e.id for e in network.edges
                  if e.id.startswith('source:') and bounds[e.left][1] - bounds[e.right][0] > e.upper)


def _patient(scope, events, bounds, tags):
    out = []
    for e in events:
        s, f = e['start_var'], e['end_var']
        out.append({'id': e['id'], 'concepts': sorted(tags.get(e['id'], ())) or [UNTAGGED],
                    'start': list(bounds[s]), 'end': list(bounds[f]), 'start_var': s, 'end_var': f, 'proper': True})
    names = {v for e in events for v in (e['start_var'], e['end_var'])}
    return {'patient_id': scope[0] + '/' + scope[1],
            'window': {'start': min(bounds[v][0] for v in names), 'end': max(bounds[v][1] for v in names)},
            'events': out}


# ---------------------------------------------------------------- one run: a clock per slot, distinct events

class _Stop(Exception):
    def __init__(self, status, code):
        self.status, self.code = status, code


def _reused(binding):
    """The first event (by id) a binding gives to two slots, as (event, slot, slot), or None."""
    by_event = {}
    for slot in sorted(binding):
        by_event.setdefault(binding[slot], []).append(slot)
    for eid, slots in sorted(by_event.items()):
        if len(slots) > 1:
            return eid, slots[0], slots[1]
    return None


def _branch(query, scope, events, bounds, candidates, dropped, steps, stats):
    """One clock assignment: the engine's answer with distinct events, by branching on a reused event.
    Returns (status, binding, witness, undecided code or None). Raises _Stop for a refusal or the branch cap."""
    seen, stack, calls = set(), [frozenset()], 0
    best, undecided = None, None
    slot_of = {step: slot for slot, step in steps.items()}
    while stack:
        removed = stack.pop()
        if removed in seen:
            continue
        seen.add(removed)
        calls += 1
        if calls > DISTINCT_EVENTS_BRANCH_LIMIT:
            raise _Stop('unresolved', 'DISTINCT_EVENTS_BRANCH_LIMIT')
        tags = {}
        for slot, eids in candidates.items():
            for eid in eids:
                if (eid, slot) not in removed:
                    tags.setdefault(eid, set()).add(SLOT_PREFIX + slot)
        try:
            result = _api.match_events(query, [_patient(scope, events, bounds, tags)])['results'][0]
        except ValueError as error:
            code = _api.refusal_code(error)
            if code is None:
                raise
            raise _Stop('refused', code) from error
        stats['engine_calls'] += 1
        status = result['status']
        if status == 'none':
            continue
        if status not in ('exact', 'possible'):
            undecided = undecided or result.get('reason', 'ENGINE_' + status.upper())
            continue
        binding = {slot_of[step]: eid for step, eid in result['binding'].items()}
        reused = _reused(binding)
        if reused is not None:
            eid, a, b = reused
            stack.extend([removed | {(eid, b)}, removed | {(eid, a)}])
            continue
        witness = {slot_of[step]: v for step, v in result.get('witness', {}).items()}
        if dropped:
            leaf = 'INCOMPARABLE'
        elif status == 'exact':
            leaf = 'CERTAIN_MATCH'
        elif result.get('complete') is False:
            undecided = undecided or 'EXACT_SEARCH_STOPPED'
            continue
        else:
            leaf = 'POSSIBLE_MATCH'
        if best is None or RANK[leaf] > RANK[best[0]]:
            best = (leaf, binding, witness)
        if leaf == 'CERTAIN_MATCH':
            break
    stats['max_calls_per_run'] = max(stats['max_calls_per_run'], calls)
    if best is None:
        return 'NO_RECORDED_MATCH', None, None, undecided
    return best[0], best[1], best[2], undecided


def _scope(query, scope, events, network, variables, types, stats):
    bounds = tightened(network)
    lost = non_box(network, bounds)
    head = {'patient_id': scope[0], 'episode_id': scope[1]}
    if lost:
        stats['dd1'] += 1
        return {**head, 'status': 'refused', 'code': NON_BOX, 'non_box_constraints': lost, 'runs': []}
    slots = [s['id'] for s in query['slots']]
    steps = {s: step_id(s) for s in slots}
    clock = {e['id']: variables[e['start_var']]['clock_id'] for e in events}
    candidates = {s['id']: [e['id'] for e in events if s['class_iri'] in types[e['event_kind']]] for s in query['slots']}
    if any(not c for c in candidates.values()):
        return {**head, 'status': 'NO_RECORDED_MATCH', 'runs': []}
    clocks = {s: sorted({clock[e] for e in candidates[s]}) for s in slots}
    total = 1
    for s in slots:
        total *= len(clocks[s])
    if total > CLOCK_ASSIGNMENT_LIMIT:
        return {**head, 'status': 'refused', 'code': 'CLOCK_ASSIGNMENT_LIMIT', 'runs': []}
    best, undecided, runs = None, None, []
    for choice in product(*(clocks[s] for s in slots)):
        assignment = dict(zip(slots, choice))
        kept = [c['id'] for c in query['constraints']
                if c['operator'] == 'duration' or assignment[c['left']] == assignment[c['right']]]
        dropped = sorted({c['id'] for c in query['constraints']} - set(kept))
        run = {'assignment': assignment, 'dropped': dropped}
        runs.append(run)
        stats['runs'] += 1
        surface = translate(query, kept)
        if surface is None:
            run.update(status='NO_RECORDED_MATCH', note='CONTRADICTORY_DURATION')
            best = best or run
            continue
        mine = {s: [e for e in candidates[s] if clock[e] == assignment[s]] for s in slots}
        try:
            status, binding, witness, code = _branch(surface, scope, events, bounds, mine, bool(dropped), steps, stats)
        except _Stop as stop:
            return {**head, 'status': stop.status, 'code': stop.code, 'runs': runs}
        run.update(status=status, binding=binding, witness=witness)
        if code is not None:
            run['undecided'] = code
            undecided = undecided or code
        if best is None or RANK[status] > RANK[best['status']]:
            best = run
        if status == 'CERTAIN_MATCH':
            break
    if best['status'] != 'CERTAIN_MATCH' and undecided is not None:
        return {**head, 'status': 'unresolved', 'code': undecided, 'runs': runs}
    out = {**head, 'status': best['status'], 'runs': runs}
    if best.get('binding') is not None:
        out['binding'] = best['binding']
        if best.get('witness'):
            out['witness'] = best['witness']
    return out


# ---------------------------------------------------------------- the entry point

def run(snapshot, query):
    """The bridged answer to `query` (either older profile) over `snapshot` (a `bounded_intervals.Snapshot`)."""
    source_profile = validate(snapshot, query)
    types = {kind: _bt.selected_classes({'event_kind': kind}) for kind in _bt.KINDS}
    groups = {}
    for event in snapshot.events.values():
        groups.setdefault(_bt.scope(event), []).append(event)
    stats = {'dd1': 0, 'runs': 0, 'engine_calls': 0, 'max_calls_per_run': 0}
    scopes = [_scope(query, scope, sorted(events, key=lambda e: e['id']), snapshot.networks[scope], snapshot.variables,
                     types, stats)
              for scope, events in sorted(groups.items())]
    by_patient = {}
    for s in scopes:
        by_patient.setdefault(s['patient_id'], []).append(s['status'])
    certain = sorted(p for p, st in by_patient.items() if 'CERTAIN_MATCH' in st)
    possible = sorted(p for p, st in by_patient.items() if {'CERTAIN_MATCH', 'POSSIBLE_MATCH'} & set(st))
    undecided = sorted(p for p, st in by_patient.items() if p not in certain and {'refused', 'unresolved'} & set(st))
    context = {'profile': PROFILE, 'source_profile': source_profile, 'source_context_id': snapshot.context_id,
               'query': query, 'engine_profile': _api.engine_profile(), 'api_version': _api.API_VERSION,
               'grid': 'integer microseconds from each clock origin',
               'artifacts': {p: hashlib.sha256((_ei.ROOT / p).read_bytes()).hexdigest() for p in FILES}}
    return {'profile': PROFILE, 'source_profile': source_profile, 'query_id': query['id'],
            'surface_query': translate(query), 'context_id': _ei.digest(_ei.canonical(context)), 'context': context,
            'certainty_semantics': 'exists_named_binding_forall_feasible_source_timelines',
            'certificates': 'not_produced', 'scopes': scopes,
            'statuses': {s['patient_id'] + '/' + s['episode_id']: s['status'] for s in scopes},
            'certain_patient_ids': certain, 'possible_patient_ids': possible, 'undecided_patient_ids': undecided,
            'summary': {'scopes': len(scopes), 'statuses': dict(sorted(Counter(s['status'] for s in scopes).items())),
                        **stats}}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    parser.add_argument('--source', type=Path, required=True)
    parser.add_argument('--query', type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        result = run(_bt.prepare(json.loads(args.source.read_text())), json.loads(args.query.read_text()))
    except _bt.InconsistentSource as error:
        parser.exit(2, json.dumps(error.details) + '\n')
    except (_ei.ContractError, OSError, json.JSONDecodeError) as error:
        parser.exit(2, json.dumps({'status': 'INVALID_INPUT', 'reason': str(error)}) + '\n')
    print(json.dumps(result, indent=2))
    return 0


if __name__ == '__main__':
    main()
