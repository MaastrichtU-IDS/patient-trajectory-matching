#!/usr/bin/env python3
"""W6: "no X recorded between A and B", measured. The rule tool of plan section 5 (commit 9), and the reruns of section 3.

    reference     S1: the engine against the exhaustive reference, seven draw families, 15% at small search budgets, every
                  `possible` witness checked against every relation (absences included)
    served        S2: the served answer against the engine over the reduction (records of X by the evaluator's own SQL), each
                  part of a partial answer included, every served `possible` witness checked by the reference
    exclusions    S3: excluded records of X and the `absence_unobserved` flag, by the evaluator's own SQL (plan 2.4's table)
    worlds        S4: every world: small engine cases of families O, R, L, W, V and E (`trajectory_graph_worlds.check`), and D61's
                  anchored harness (index blocks, derived steps, partial claims) reading start-point absences (N4)
    metamorphic   S5: (i) an absence of a concept no patient carries, (ii) never better than the twin, (iii) widening X never
                  improves, (iv) an absence an `after` forces empty
    derived       S6: Option F: an absence beside a rise, a gene step, a count or an Nth step, never better than the same request on
                  the base route (the derived step removed, the absence's endpoints and records of X untouched)
    unresolved    U1, U2 alone (development, defects); the ruled U1 and U2 are in the census report
    stress        U3: record-dense patients, engine, per cell against its Clopper-Pearson bar (90%-exhausted cells disclosed)
    unchanged     B1: every request without an absence against the merge base (W5's end-point census included)
    census        C1: the W6 census through the page's translator, the refusals, the Q25 cells; C2's suites; U1, U2
    speed         L1, L2: ABBA by process against the merge base; each W6 request against 190 ms and k_g x its twin, per class;
                  M1's in-process digests
    scope         G1: `d61_measure.scope_w6_of`
    defects       every planted miss, each paired: its rule unplanted and planted on the same reduced input, in one run, each
                  pair caught by at least 30 failing items (plan 5 "Common")
    floors        the floors table (plan 5 "Floors and fallbacks"): each rule's floors, read from development reports
    regenerate    B2: the reruns of groups A, C-H, W (W4's seven by W4's tool) and V (W5's nine by W5's tool), under W6's VOLATILE
    dev_run       the development VOLATILE diff's runs (plan 4), never under verification/
    volatile_diff every leaf that differs between two runs of a producer, classed by W6's table

Independence (plan 10, the brief): the rules are built from the plan, not from the engine's code. The evaluators never call the
code they check: S2's and S3's loaders read the snapshot with their own SQL (W4's `Snapshot`) and the request as sent (never the
store's loaders, `load_concepts`, `apply_absence_exclusions` or the flag); the evaluator reads which relations are absences
(`absences_of`), which steps are end-read (`ended_of`) and each period's hull itself; S1's reference is
`trajectory_graph_reference`; S4's truth is `trajectory_graph_worlds` and D61's anchored harness (`d61_measure`, N4's branch).
The code under test is loaded by name at run time (`importlib`), never imported by statement here. W4's and W5's tools are imported
for their helpers (neither imports code under test by statement).

Planted misses: the engine's switches named by the prototype (`prototype.diff`) and the plan; the others patched from here, each on
a seam the plan names (the store's view of the engine, the served answer, `index_simplify`, `store_partial`); a plant whose seam or
switch is missing refuses to run ("bind the plant"), never passes by silence.

Data. Development: the page cohort, seeds 4601 and 5201-5203, the labels `w6-dev` and `w6-stress-dev`. Ruled (the coordinator's job,
never the implementer's): seeds 8101-8130, extended in order through 8160 while a floor is unmet, and the labels `w6-rule`,
`w6-defects-rule` and `w6-stress-rule`; refused without `--ruled`, and only `--ruled` writes under `verification/`. The spent ruled
blocks of D61, the reserve, W4 and W5, and their ruled labels, are refused in every mode.
"""
from __future__ import annotations

import argparse
import contextlib
from collections import Counter, defaultdict
import copy
import hashlib
import importlib
import json
import math
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import w4_measure as w4  # noqa: E402  (W4's helpers; it imports no code under test by statement)
import w5_measure as w5  # noqa: E402  (W5's helpers; likewise)

MINUTE = 60_000_000
DAY_MINUTES = 1440
NAMES = ('reference', 'served', 'exclusions', 'worlds', 'metamorphic', 'derived', 'stress', 'unchanged', 'census', 'speed',
         'defects', 'regeneration')       # the 12 reports (`d61_measure.W6_REPORTS`); U1 and U2 are in the census report
REPORTS = {k: f'verification/w6-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w6-{k}-1.0' for k in (*NAMES, 'unresolved', 'floors')}   # `unresolved` and `floors` write only to --output
RULED_SEEDS = tuple(range(8101, 8131))
RULED_EXTENSION = tuple(range(8131, 8161))
RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL = 'w6-rule', 'w6-defects-rule', 'w6-stress-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL)
DEV_LABEL, DEV_STRESS_LABEL = 'w6-dev', 'w6-stress-dev'
DEV_COHORTS = 'page,4601,5201-5203'
NODE_DEFAULT = w4.NODE_DEFAULT
HOSTED_SEARCH_BUDGET = 1000
HOSTED_ABSENCES = 2              # plan 2.1: at most 2 absences hosted (TOO_MANY_ABSENCES); local 8
LOCAL_ABSENCES = 8
L2_BAR_MS = 190                  # W5's owner bar (the hosted 2 s bar scaled to the Mac, w5/owner-scope.md:74): L2 (a), absolute
L1_BAR = 1.05
LOAD_MAX = 3.0
SPEED_REFUSED = 3
DECIDED = ('exact', 'possible', 'relaxed', 'none')
RANK = {'exact': 3, 'possible': 2, 'relaxed': 1, 'none': 0}     # S5 (ii), (iii), S6: exact > possible > relaxed > none
WINDOW_RULES = w4.WINDOW_RULES
ANCHORS = ('START', 'END')
RESERVED_PREFIXES = ('any-of:', 'with-end:')         # W4's and W5's reserved prefixes, refused in an absence's concept (plan 2.1)
EXCLUSION_RULE_V2, EXCLUSION_RULE_V3 = 'excluded_records_scope_v2', 'excluded_records_scope_v3'
ABSENCE_REASON = 'ABSENCE_EXCLUDED_RECORDS'
ABSENCE_NOTE = 'EXCLUDED_RECORDS_MAY_BREAK_ABSENCE'
SCHEMA_VERSION = '1.3.0'


def _spent():
    """The ruled blocks and labels of earlier increments, refused in every mode (plan 6): D61's, the reserve, W4's and W5's; read
    from their own tools so that no number or label of theirs is written here (the reserve is W5's own constant)."""
    import d61_measure as d61
    blocks = [(d61.RULED_SEEDS[0], d61.RULED_SEEDS[-1]), (7801, 7860), (w4.RULED_SEEDS[0], w4.RULED_EXTENSION[-1]),
              (w5.RULED_SEEDS[0], w5.RULED_EXTENSION[-1])]
    return blocks, tuple(d61.RULED_LABELS) + tuple(w4.RULED_LABELS) + tuple(w5.RULED_LABELS)


# --- seeds, labels, outputs: the ruled ones only with --ruled -----------------------------------------------------------------

def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def is_spent_seed(seed):
    return isinstance(seed, int) and any(a <= seed <= b for a, b in _spent()[0])


cohorts_of = w4.cohorts_of


def check_cohorts(cohorts, ruled=False):
    """The cohorts a run may name: W6's ruled seeds (8101-8160) only with --ruled; a spent block (D61's, the reserve, W4's, W5's)
    never; --ruled takes the page and W6's ruled seeds only."""
    spent = [c for c in cohorts if is_spent_seed(c)]
    if spent:
        raise SystemExit(f'seeds {spent} belong to a spent ruled block of an earlier increment; W6 never runs them')
    if not ruled and any(is_ruled_seed(c) for c in cohorts):
        raise SystemExit('seeds 8101-8160 are W6\'s ruled seeds; they run only with --ruled')
    if ruled:
        other = [c for c in cohorts if c != 'page' and not is_ruled_seed(c)]
        if other:
            raise SystemExit(f'--ruled takes the page and seeds 8101-8160 only, not {other}')
    return cohorts


def check_extension(extension, ruled=False):
    out = check_cohorts(extension, ruled)
    if ruled and any(c not in RULED_EXTENSION for c in out):
        raise SystemExit(f'--ruled extends through 8131-8160 only, not {[c for c in out if c not in RULED_EXTENSION]}')
    return out


def check_label(label, ruled=False, allowed=None):
    """A ruled label needs --ruled, and --ruled takes only the ruled labels the command may take (`allowed`); an earlier
    increment's ruled label, or any other label ending `-rule`, is refused in every mode."""
    if label in _spent()[1]:
        raise SystemExit(f'{label} is an earlier increment\'s ruled label; W6 never draws from it')
    if label.endswith('-rule') and label not in RULED_LABELS:
        raise SystemExit(f'{label} ends in -rule but is not one of W6\'s ruled labels; refused')
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    if ruled and label not in (allowed or RULED_LABELS):
        raise SystemExit(f'--ruled takes the label {" or ".join(allowed or RULED_LABELS)}, not {label}')
    return label


def output_for(args, name):
    """Only the ruled run writes under `verification/` (its own report's path); otherwise --output, outside `verification/`."""
    out = getattr(args, 'output', None)
    ruled = getattr(args, 'ruled', False)
    if out:
        inside = Path(out).resolve().is_relative_to((ROOT / 'verification').resolve())
        if inside and not ruled:
            raise SystemExit(f'{name}: writing under verification/ needs --ruled')
        if inside and (name not in REPORTS or Path(out).resolve() != (ROOT / REPORTS[name]).resolve()):
            raise SystemExit(f'{name}: under verification/ a ruled run writes {REPORTS.get(name)} only')
        return out
    if ruled and name in REPORTS:
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS.get(name)})')


write = w4.write

# Every repository file W6's rule reports depend on: the code under test, the served path and the page code the requests come from,
# the request writers, the references and harnesses, W4's and W5's tools (imported for their helpers) and this tool. A test holds
# that every repository module a small run loads is listed.
W6_FILES = (
    'tools/w6_measure.py', 'tools/w5_measure.py', 'tools/w4_measure.py', 'tools/d61_measure.py', 'tools/d52_measure.py',
    'tools/e3d_measure.py', 'tools/e0_measure.py',
    'demos/mockups/w6_requests.cjs', 'demos/mockups/absence_sweep.js', 'demos/mockups/test_relation_kinds.cjs',
    'demos/mockups/w5_requests.cjs', 'demos/mockups/w5_rule_requests.cjs', 'demos/mockups/endpoint_sweep.js',
    'demos/mockups/w4_requests.cjs', 'demos/mockups/alternatives_sweep.js', 'demos/mockups/option_sweep.js',
    'demos/mockups/e3d_requests.cjs', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
    'demos/mockups/shared/core.js', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py',
    'demos/mockups/store_parity.py', 'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py',
    'demos/mockups/index_anchor_reference.py', 'demos/mockups/server.py', 'demos/mockups/match_worker.py',
    'demos/mockups/synthetic/generate.py',
    'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
    'patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/execution_store.py', 'patterns/store_conditions.py',
    'patterns/store_conditions_relative.py', 'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py',
    'patterns/store_conditions_counts.py', 'patterns/store_partial.py', 'patterns/series_values.py', 'patterns/api.py',
    'patterns/_resources.py', 'patterns/__init__.py', 'patterns/synthetic_ingest.py', 'patterns/test_trajectory_graph.py',
    'patterns/test_gene_steps.py',
    'schemas/served-request.schema.json', 'schemas/execution-store-manifest.schema.json')

# Per report, the paths a rerun does not reproduce (timings, and the merge base's name): outside `result_sha256`.
RESULT_EXCLUDE = {'speed': ('/l1', '/l2', '/loads_1min', '/processes'), 'unchanged': ('/base',),
                  'regeneration': ('/base', '/reports/*/seconds'), 'stress': ('/cells/*/ms_per_patient',),
                  'defects': ('/table/*/*/seconds', '/unplanted/*/seconds')}


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in W6_FILES if (ROOT / f).is_file()}


def result_digest(report, name):
    import d61_measure as d61
    body = d61.drop_paths({k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256', 'seconds')},
                          RESULT_EXCLUDE.get(name, ()))
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def bind(report, name):
    report['artifacts'] = artifacts()
    report['result_sha256'] = result_digest(report, name)
    return report


def finish(args, name, report, started):
    """Records the profile, the plant, the run's seconds and the exit code's inputs, binds the report and writes it."""
    report['profile'] = PROFILES[name]
    if name in CORRECTIONS_BY_RULE:
        report['plan_corrections'] = {k: PLAN_CORRECTIONS[k] for k in CORRECTIONS_BY_RULE[name]}
    report['plant'] = getattr(args, 'plant', None)
    report['seconds'] = round(time.perf_counter() - started)
    report['failure_total'] = report.get('failure_total', 0)
    report['met'] = not report['failure_total'] and not report.get('floors_short')
    if not getattr(args, '_nowrite', False):       # `defects` runs the rules for their failures only
        write(output_for(args, name), bind(report, name))
    return report


def floors_of(tally, bars):
    floors = {f: {'got': tally.get(f, 0), 'bar': bar} for f, bar in bars.items()}
    return floors, [f for f, v in floors.items() if v['got'] < v['bar']]


# --- the code under test, by name -------------------------------------------------------------------------------------------

def code(name):
    """A module of the code under test, loaded by name at run time (the evaluator never imports it by statement)."""
    return importlib.import_module(name)


def tg():
    return code('patterns.trajectory_graph')


def es():
    return code('patterns.execution_store')


def sc():
    return code('patterns.store_conditions')


def node_of(args):
    return getattr(args, 'node', None) or os.environ.get('NODE') or NODE_DEFAULT


flat = w4.flat


def engine_has_absences():
    """Whether the code under test reads absences at all (the plan's gate predicate exists): before the engine commit the tool's
    rules have nothing to measure, and the tests that need the engine skip on it."""
    try:
        return callable(getattr(tg(), 'absences', None))
    except Exception:
        return False


# --- the evaluator's own reading of W6's request form (plan 0, 2.1, 2.2): never `trajectory_graph.absences` -----------------------

def absences_of(query):
    """The absent relations of a request (assumption 8's predicate, as the evaluator reads it): `kind: absent`."""
    return [r for r in query.get('relations', ()) if r.get('kind') == 'absent']


def has_absence(query):
    return bool(absences_of(query))


def twin(query):
    """The request with every absence removed (the "twin": S5, U2, L2's yardstick, the "absence changes the result" floors)."""
    q = copy.deepcopy(query)
    q['relations'] = [r for r in q.get('relations', []) if r.get('kind') != 'absent']
    return q


def spec_twin(spec):
    return {**spec, 'query': twin(spec['query'])}


def ended_of(query):
    """The steps whose end the request reads (plan 2.1: "an `end` point makes the step end-read", `ended_steps` reads every
    relation's points): named by a point "end" on an `after` or an `absent` relation, or carrying a duration. A `during` makes no
    step end-read; an explicit "start" reads no end."""
    out = {s['id'] for s in query.get('steps', ()) if 'duration' in s}
    for r in query.get('relations', ()):
        if r.get('kind') not in ('after', 'absent'):
            continue
        for side in ('from', 'to'):
            if r.get(side + '_point') == 'end' and r[side] not in ANCHORS:
                out.add(r[side])
    return out


def absence_concepts(r):
    """An absence's concepts: its string, or its W4 list."""
    return list(r['concept']) if isinstance(r['concept'], list) else [r['concept']]


def end_point_on_absence(query):
    return any('end' in (r.get('from_point'), r.get('to_point')) for r in absences_of(query))


def anchor_endpoint(query):
    return any(r['from'] in ANCHORS or r['to'] in ANCHORS for r in absences_of(query))


def ordered_endpoint(query):
    """Whether a `first` or `last` step is an absence's endpoint (U2's and L2's class)."""
    occ = {s['id']: s.get('occurrence', 'any') for s in query.get('steps', ())}
    return any(occ.get(r[side]) in ('first', 'last') for r in absences_of(query) for side in ('from', 'to'))


def alternatives_on_x(query):
    return any(isinstance(r['concept'], list) for r in absences_of(query))


def forced_empty(query, r):
    """Whether an `after` of the request forces the absence `r` empty in every world where the request holds (plan 2.3, S5 iv): an
    `after` from r's `to` side to its `from` side, with the same points and a min of at least 0."""
    def point(x, side):
        return x.get(side + '_point', 'start') if x[side] not in ANCHORS else None
    for o in query.get('relations', ()):
        if o.get('kind') == 'after' and o.get('min') is not None and o['min'] >= 0 and o['from'] == r['to'] and o['to'] == r['from'] \
                and point(o, 'from') == point(r, 'to') and point(o, 'to') == point(r, 'from'):
            return True
    return False


def conditioned_steps(spec):
    """The steps with a condition entry (value, Nth, count, rise, gene: Option F's "conditioned"), or a gene concept."""
    query, conditions = spec['query'], spec.get('conditions') or {}
    out = set((conditions.get('steps') or {}))
    out |= {s['id'] for s in query.get('steps', ()) if any(type(c) is str and c.startswith('gene:') for c in flat(s['concept']))}
    return out


TWIN_HEADER_EXCLUDED = ('exclusion_rule', 'context_id', 'elapsed_ms', 'partial_ms')


def strip_volatile(answer):
    """S5 (i), (iv): a served answer as compared with its twin's. Excluded by name (plan v3, N2): each result's
    `absence_unobserved` (the owner's flag), and the header's `exclusion_rule` (v3 for a request with an absence, v2 for its twin;
    the served answer carries it inside `context_id`, the digest of the match context, which also digests the query, so
    `context_id` goes with it); and the wall times. Every other field (each result's status, binding, method, witness, note,
    complete, ...; the counts; the profiles; an index block's record) is compared."""
    out = {k: v for k, v in answer.items() if k not in TWIN_HEADER_EXCLUDED}
    out['results'] = [{k: v for k, v in r.items() if k != 'absence_unobserved'} for r in answer.get('results', [])]
    return out


# --- planted misses (plan 5 "Common": each paired; at least 30 failing items per pair) -----------------------------------------

# name: (what it breaks, the rules that run it, the rules that must catch it). A name planted under two rules (no_couple, ...) is
# one plant counted once per pair.
PLANTS = {
    # S1: the engine's switches (prototype.diff) and six built at STOP 1
    'no_couple': ('an ordered step whose family holds a record of X is not coupled (engine `_ABSENT_COUPLES`)',
                  ('reference', 'worlds'), ('reference', 'worlds')),
    'absence_end_not_read': ('an absence\'s end point does not make its step end-read (engine `_ABSENCE_END_READ`, B1)',
                             ('reference',), ('reference',)),
    'staircase_ignores_record_links': ('a record of X counts as independent although its component links it (engine '
                                       '`_STAIRCASE_COMPONENTS`, B2)', ('reference', 'worlds'), ('reference', 'worlds')),
    'stopped_absence_as_none': ('the absence search\'s stop read as "no world", its budget never charged back (engine '
                                '`_STOPPED_AS_NONE`)', ('reference', 'worlds'), ('reference', 'worlds')),
    'witness_ignores_absence': ('the `possible` witness taken from a network that ignores the absences (engine '
                                '`_WITNESS_FROM_ABSENCE`)', ('reference', 'served'), ('reference', 'served')),
    'engine_split_ungated': ('D35\'s split taken although a split step\'s family holds a record of X (engine `_ABSENCE_SPLIT_GATE`)',
                             ('reference',), ('reference',)),
    'vacuous_absence_kept': ('an absence an `after` forces empty is kept (engine `_DROP_VACUOUS`)', ('reference', 'metamorphic'),
                             ('reference', 'metamorphic')),
    'first_own_kept': ('the absence of a plain `first` step\'s own concept from START to it is kept (engine `_DROP_FIRST_OWN`)',
                       ('reference',), ('reference',)),
    'first_own_drop_unguarded': ('the first-own drop taken under W5\'s with-end restriction too (engine `_FIRST_OWN_GUARD`)',
                                 ('reference',), ('reference',)),
    'closed_period': ('the period read closed: a record at an endpoint\'s own time counts (engine)', ('reference',), ('reference',)),
    'starts_only': ('a record counts only if it starts inside the period; one running through it is missed (engine)',
                    ('reference',), ('reference',)),
    'empty_period_violates': ('an empty period (f at or after t) is read as violated (engine)', ('reference',), ('reference',)),
    'endpoint_records_exempt': ('the endpoints\' own records of X never count (engine)', ('reference',), ('reference',)),
    'possible_per_record': ('`possible` taken when each record alone can lie outside, not all at once (engine)', ('reference',),
                            ('reference',)),
    'absence_read_as_during': ('an absence between two steps compiled as a `during` (engine)', ('reference',), ('reference',)),
    'unary_boxes_overprune': ('the unary boxes (w6-core STOP 2, `_UNARY_BOXES`) cut a candidate some world keeps (engine)',
                              ('reference',), ('reference',)),
    'absence_pairs_overprune': ('the U1 pair pass (w6-core 58b3728, `_absence_pairs`) keeps an endpoint candidate only with a partner '
                                'the absence holds with for certain (engine)', ('reference',), ('reference',)),
    # w6-core's 0289f4e (S1 case 10708) and b96ceaf (S4, patient 3-028): the coordinator's pairings
    'shared_record_placed_twice': ('a record of X two absences\' periods can hold is placed independently in each (engine '
                                   '`_SHARED_LINKED`)', ('reference',), ('reference',)),
    'derived_absence_uncoupled': ('a derived step (Nth or count) counting records of an absence\'s X is not coupled (store '
                                  '`_ABSENT_COUPLES_DERIVED`); a unit-test plant only (UNIT_ONLY): runnable under S4, caught by '
                                  'none', ('worlds',), ()),
    # w6-core's ec4b2f6 (L2's exact savings): paired with S1 (the coordinator)
    'certain_filter_overprune': ('`_absence_certain`\'s domain tests are each one unit too eager (engine)', ('reference',),
                                 ('reference',)),
    'certain_closed_strict': ('`_absence_certain`\'s closed form asks one unit more of a record to be inside (engine)',
                              ('reference',), ('reference',)),
    'pairs_refute_overeager': ('`_absence_pairs`\' refutation by domains is one unit too eager (engine)', ('reference',),
                               ('reference',)),
    # S2
    'x_not_loaded': ('the store gives the engine no record of X (only the steps\' records)', ('served', 'census'),
                     ('served', 'census')),
    'x_window_filtered': ('the store gives the engine only the records of X that start inside the patient\'s window', ('served',),
                          ('served',)),
    'x_mentions_kept_coded': ('under coded only, mentions of X are kept as records of X', ('served', 'worlds'), ('served', 'worlds')),
    'x_mentions_dropped_stated': ('under stated findings, mentions of X are dropped', ('served',), ('served',)),
    'prune_reads_absence': ('`_prune` reads an absence as a step: a patient with no record of X is pruned', ('served',), ('served',)),
    'simplify_drops_absence': ('index_simplify drops an absent relation', ('served', 'worlds', 'census'),
                               ('served', 'worlds', 'census')),
    # S2 cannot catch it (the plant makes the part stricter, and a stricter part's binding satisfies the evaluator's looser
    # sub-request); S4 does (STOP 6 rule review, finding 3; the coordinator's ruling): paired with S4 only
    'partial_keeps_absence': ('store_partial.restrict keeps an absence whose endpoint the part dropped (moved to the anchor)',
                              ('worlds',), ('worlds',)),
    # S3
    'exclusions_ignored_for_absence': ('the excluded-records rule for absences never applied', ('exclusions',), ('exclusions',)),
    'exclusions_by_window': ('the excluded-records rule for absences tests the window, not the period hull', ('exclusions',),
                             ('exclusions',)),
    'exclusion_reason_overwritten': ('a budget or order reason replaced by ABSENCE_EXCLUDED_RECORDS', ('exclusions',), ('exclusions',)),
    'absence_match_as_unverified': ('the withdrawn match written to `unverified_match`, not `absence_match`', ('exclusions',),
                                    ('exclusions',)),
    'flag_never': ('`absence_unobserved` never set', ('exclusions',), ('exclusions',)),
    'flag_by_window': ('the flag tests coverage against the window, not the period hull', ('exclusions',), ('exclusions',)),
    'flag_by_step_sources': ('the flag reads the sources of the steps\' concepts, not of X', ('exclusions',), ('exclusions',)),
    # coordinator's ruling on S3 (w6-core commit 4): an excluded record of a concept that can carry an end is open-ended
    'excluded_course_start_only': ('an excluded record of a concept that can carry an end read by its start range only, not as '
                                   'open-ended', ('exclusions',), ('exclusions',)),
    # S4
    'c3_with_absence': ('index_simplify\'s c3 fires although an absence names the hidden step', ('worlds',), ('worlds',)),
    # S5
    'dead_absence_kept': ('an absence whose X has no record in the patient is kept (engine `_DROP_DEAD`)', ('metamorphic',),
                         ('metamorphic',)),
    'dead_drop_bypassed_coupled': ('the store\'s coupled path skips the per-patient drop (execution_store `_LIVE_PREPARED`)',
                                   ('metamorphic',), ('metamorphic',)),
    'x_concept_exact_only': ('an absence reads records coded X exactly, not X\'s descendants', ('metamorphic',), ('metamorphic',)),
    # paired with S1 (coordinator's ruling on item 9): S5 (ii) cannot catch it, its twin being the most permissive request
    'absence_ignored_in_relaxed_sets': ('every relaxation set is tried without the absences', ('reference',), ('reference',)),
    # S6
    'derived_x_not_loaded': ('Option F\'s derived routes give the engine no record of X', ('derived',), ('derived',)),
    'counts_rerun_drops_absence': ('the counts post-pass re-runs the request without its absences', ('derived',), ('derived',)),
    # U1, U2, U3
    'search_budget_one': ('every request with an absence runs at search budget 1 (served)', ('unresolved', 'census'),
                          ('unresolved',)),
    'order_certain_never': ('every decided result with a first or last absence endpoint is made order-uncertain (served)',
                            ('unresolved', 'census'), ('unresolved',)),
    'search_budget_tenth': ('every request with an absence gets a tenth of its search budget (engine)', ('stress',), ('stress',)),
    # B1
    'absence_gate_always': ('the gate predicate true for every request (the absence branch taken, v3 reported)', ('unchanged',),
                            ('unchanged',)),
    'exclusion_v3_always': ('`exclusion_rule` v3 on every answer', ('unchanged',), ('unchanged',)),
    'context_key_always': ('the match context gains an absence slot on every answer', ('unchanged',), ('unchanged',)),
    # C1, C2
    'page_absence_as_presence': ('the page\'s matcher reads an absence as a presence', ('census',), ('census',)),
    'index_rewrite_drops_offset': ('the page\'s index rewrite drops an absence\'s offset to the anchor', ('census',), ('census',)),
    'page_absence_end_not_read': ('the page\'s matcher ignores an absence\'s end point (B1 mirrored)', ('census',), ('census',)),
    'page_staircase_ignores_record_links': ('the page\'s matcher ignores record links (B2 mirrored)', ('census',), ('census',)),
    # L2
    'absence_path_slowed': ('a request with an absence runs its match three times (store_conditions.match)', ('speed',), ('speed',)),
}

# The (plant, rule) pairs of plan 5 D's table: 57, excluded_course_start_only under S3, unary_boxes_overprune and
# absence_pairs_overprune (w6-core's U1 pair pass, 58b3728) under S1, partial_keeps_absence under S4 only, not S2, and
# certain_filter_overprune, certain_closed_strict and pairs_refute_overeager (w6-core's ec4b2f6) under S1,
# shared_record_placed_twice (0289f4e) under S1 (the coordinator's rulings): 63. derived_absence_uncoupled (b96ceaf) is a unit-test
# plant only (UNIT_ONLY, the coordinator's ruling on item 9): S4 cannot reach it at scale, w6-core's hand pair covers it.
UNIT_ONLY = ('derived_absence_uncoupled',)
PAIRS = {
    'reference': ('no_couple', 'absence_end_not_read', 'staircase_ignores_record_links', 'stopped_absence_as_none',
                  'witness_ignores_absence', 'engine_split_ungated', 'vacuous_absence_kept', 'first_own_kept',
                  'first_own_drop_unguarded', 'closed_period', 'starts_only', 'empty_period_violates', 'endpoint_records_exempt',
                  'possible_per_record', 'absence_read_as_during', 'absence_ignored_in_relaxed_sets', 'unary_boxes_overprune',
                  'absence_pairs_overprune', 'certain_filter_overprune', 'certain_closed_strict', 'pairs_refute_overeager',
                  'shared_record_placed_twice'),
    'served': ('x_not_loaded', 'x_window_filtered', 'x_mentions_kept_coded', 'x_mentions_dropped_stated', 'prune_reads_absence',
               'simplify_drops_absence', 'witness_ignores_absence'),
    'exclusions': ('exclusions_ignored_for_absence', 'exclusions_by_window', 'exclusion_reason_overwritten',
                   'absence_match_as_unverified', 'flag_never', 'flag_by_window', 'flag_by_step_sources', 'excluded_course_start_only'),
    'worlds': ('no_couple', 'c3_with_absence', 'partial_keeps_absence', 'stopped_absence_as_none', 'x_mentions_kept_coded',
               'staircase_ignores_record_links', 'simplify_drops_absence'),
    'metamorphic': ('dead_absence_kept', 'dead_drop_bypassed_coupled', 'x_concept_exact_only', 'vacuous_absence_kept'),
    'derived': ('derived_x_not_loaded', 'counts_rerun_drops_absence'),
    'unresolved': ('search_budget_one', 'order_certain_never'),
    'stress': ('search_budget_tenth',),
    'unchanged': ('absence_gate_always', 'exclusion_v3_always', 'context_key_always'),
    'census': ('simplify_drops_absence', 'x_not_loaded', 'page_absence_as_presence', 'index_rewrite_drops_offset',
               'page_absence_end_not_read', 'page_staircase_ignores_record_links'),
    'speed': ('absence_path_slowed',),
}

# The engine's switches, as the prototype names them: (module, attribute, planted value).
SWITCHES = {
    'no_couple': ('patterns.trajectory_graph', '_ABSENT_COUPLES', False),
    'absence_end_not_read': ('patterns.trajectory_graph', '_ABSENCE_END_READ', False),
    'staircase_ignores_record_links': ('patterns.trajectory_graph', '_STAIRCASE_COMPONENTS', False),
    'stopped_absence_as_none': ('patterns.trajectory_graph', '_STOPPED_AS_NONE', True),
    'witness_ignores_absence': ('patterns.trajectory_graph', '_WITNESS_FROM_ABSENCE', False),
    'engine_split_ungated': ('patterns.trajectory_graph', '_ABSENCE_SPLIT_GATE', False),
    'vacuous_absence_kept': ('patterns.trajectory_graph', '_DROP_VACUOUS', False),
    'first_own_kept': ('patterns.trajectory_graph', '_DROP_FIRST_OWN', False),
    'first_own_drop_unguarded': ('patterns.trajectory_graph', '_FIRST_OWN_GUARD', False),
    'dead_absence_kept': ('patterns.trajectory_graph', '_DROP_DEAD', False),
    'dead_drop_bypassed_coupled': ('patterns.execution_store', '_LIVE_PREPARED', False),
    'shared_record_placed_twice': ('patterns.trajectory_graph', '_SHARED_LINKED', False),
}

# Plants with no switch and no seam outside the module that owns the behaviour: bound by the repository's defect convention (the
# module lists the name in `DEFECTS` and reads `_DEFECT`), looked up in these modules in order.
BY_DEFECT = {
    'closed_period': ('patterns.trajectory_graph',),
    'starts_only': ('patterns.trajectory_graph',),
    'empty_period_violates': ('patterns.trajectory_graph',),
    'endpoint_records_exempt': ('patterns.trajectory_graph',),
    'possible_per_record': ('patterns.trajectory_graph',),
    'absence_read_as_during': ('patterns.trajectory_graph',),
    'unary_boxes_overprune': ('patterns.trajectory_graph',),
    'absence_pairs_overprune': ('patterns.trajectory_graph',),
    'certain_filter_overprune': ('patterns.trajectory_graph',),
    'certain_closed_strict': ('patterns.trajectory_graph',),
    'pairs_refute_overeager': ('patterns.trajectory_graph',),
    'x_mentions_kept_coded': ('patterns.execution_store', 'patterns.store_conditions_coded'),
    'x_mentions_dropped_stated': ('patterns.execution_store',),
    'exclusions_by_window': ('patterns.execution_store',),
    'flag_by_window': ('patterns.execution_store', 'patterns.store_conditions_coded'),
    'flag_by_step_sources': ('patterns.execution_store', 'patterns.store_conditions_coded'),
    'excluded_course_start_only': ('patterns.execution_store',),
    'c3_with_absence': ('index_simplify',),
    'derived_absence_uncoupled': ('patterns.execution_store',),      # w6-core's 61cd577: a store defect (a unit-test plant only)
    'x_concept_exact_only': ('patterns.execution_store',),           # a store loading fault (w6-core, commit 4)
    'counts_rerun_drops_absence': ('patterns.store_conditions_counts',),
}
# The attribute a module reads its planted defect from, where it is not `_DEFECT` (store_conditions_counts: D43's `_D43_DEFECT`).
DEFECT_ATTR = {'counts_rerun_drops_absence': '_D43_DEFECT'}

# Plants whose switch or DEFECTS entry the engine names later (w6-core, STOP 3): they refuse to run ("no binding written") until
# bound in SWITCHES or BY_DEFECT.
PENDING_BINDINGS = ()

# The page's plants: `census` runs the page's node tests with a preload that rewrites the page's source (W5's method). Written
# at the rebase onto the page commit (90feec9): each entry is a list of (file suffix, text, replacement) swaps; an empty entry
# refuses to run, and a swap whose text the page no longer holds crashes the plant (never a catch).
#   page_absence_as_presence: a binding stands only when some record of X can lie inside, never exact (an absence with no
#     record is kept, so it fails);
#   index_rewrite_drops_offset: `analyse`'s and the translator's INDEX_WINDOW_ABSENCE_UNSUPPORTED removed (plan 2.6 B3), so an
#     anchor absence under an index window goes to `indexRewrite`, which shifts only `from`, `min` and `max`;
#   page_absence_end_not_read: an absence's end point read as the step's start in `absenceDecision`, and dropped from both
#     end-read sets (`endRead`, `storeEndRead`), B1 mirrored;
#   page_staircase_ignores_record_links: every live record put in the staircase, none branched on (B2 mirrored).
PAGE_SWAPS = {
    'page_absence_as_presence': [
        ('trajectory/app.js',
         '        if (!d.feasible && !d.exact) return;\n        exact = exact && d.exact;',
         '        if (d.exact) return;\n        exact = false;'),
        ('trajectory/app.js',
         '.map(({e, k}) => ({e, k, recs: candidates(view, absenceItem(e), new Set(), win)})).filter(a => a.recs.length);',
         '.map(({e, k}) => ({e, k, recs: candidates(view, absenceItem(e), new Set(), win)}));'),
    ],
    'index_rewrite_drops_offset': [
        ('trajectory/app.js',
         '      if ((isAnchor(e.from) || isAnchor(e.to)) && eventPlaced(def.window))',
         '      if (false && (isAnchor(e.from) || isAnchor(e.to)) && eventPlaced(def.window))'),
        ('trajectory/store_request.js',
         "    if (storeAbsences(def).some(({e}) => e.from in ANCHORS || e.to in ANCHORS)) throw new StoreRefusal('INDEX_WINDOW_ABSENCE_UNSUPPORTED');\n",
         ''),
    ],
    'page_absence_end_not_read': [
        ('trajectory/app.js',
         "    const end = (id, point) => 1 + (isAnchor(id) ? at[id] : at[comp.term[id][point === 'end' ? 'f' : 's']]);",
         "    const end = (id, point) => 1 + (isAnchor(id) ? at[id] : at[comp.term[id]['s']]);"),
        ('trajectory/app.js',
         "  ...def.edges.filter(isAbsent).flatMap(e => [edgePoint(e, 'from') === 'end' && !isAnchor(e.from) ? e.from : null, edgePoint(e, 'to') === 'end' && !isAnchor(e.to) ? e.to : null]),\n",
         ''),
        ('trajectory/store_request.js',
         "  ...def.edges.filter(e => e.rel === 'absent')\n    .flatMap(e => [e.fromPoint === 'end' && !(e.from in ANCHORS) ? e.from : null, e.toPoint === 'end' && !(e.to in ANCHORS) ? e.to : null]),\n",
         ''),
    ],
    'page_staircase_ignores_record_links': [
        ('trajectory/app.js',
         '    const independent = live.filter(r => !bound.has(r.key) && listed.get(r.key) === 1).sort((x, y) => lo(x.f) - lo(y.f));\n    const linked = live.filter(r => !(!bound.has(r.key) && listed.get(r.key) === 1));',
         '    const independent = live.slice().sort((x, y) => lo(x.f) - lo(y.f));\n    const linked = [];'),
    ],
}
# C2 (plan 5): a page plant changes at least this many census requests (a definition under one evidence setting: its `analyse`
# errors, its translated request or the page's own answer for some patient), the coordinator's ruling on item 9; one short is
# named in `floors_short`, its C2 catch still required.
PAGE_CHANGED_FLOOR = 30
# The page plants the floor does not hold (the coordinator, after item 9's page work): unit-like, caught by C2 alone, disclosed.
PAGE_CHANGED_EXEMPT = {
    'page_staircase_ignores_record_links': 'no census request changes on the development cohorts (0 of 5, and 0 of 4,320 extra '
                                           'two-absence and crossing-anchor shapes tried): a change needs a record of X shared by '
                                           'two absences whose start range spans both periods. Unit-like: caught by C2\'s '
                                           'test_absence_page.cjs alone',
}

# The store modules that hold their own reference to the engine (`tg`): the store's view of it, for the plants of what the store
# gives the engine (x_not_loaded, x_window_filtered).
STORE_ENGINE_HOLDERS = ('patterns.execution_store', 'patterns.store_conditions_coded', 'patterns.store_conditions_relative',
                        'patterns.store_conditions_gene', 'patterns.store_conditions_counts')


class _Truthy(list):
    """An empty list that is true: `absence_gate_always`'s gate predicate (every branch on it taken, nothing iterated)."""
    def __bool__(self):
        return True


def _x_of(query):
    """The concepts of every absence of a (compiled) request, as the store passes them to the engine."""
    return {c for r in absences_of(query or {}) for c in absence_concepts(r)}


class _StoreEngineView:
    """The engine as the store sees it, with the records the store gives it rewritten by `view(query, patient)` (the plants of the
    store's loading); every other attribute is the engine's own."""
    def __init__(self, real, view):
        self._real, self._view = real, view

    def __getattr__(self, name):
        return getattr(self._real, name)

    def match_prepared(self, pq, patient, *a, **k):
        return self._real.match_prepared(pq, self._view(getattr(pq, 'query', None) or {}, patient), *a, **k)


def _without_x(query, patient, keep=lambda e: False):
    """The patient with the concepts of X taken off every event `keep` does not spare (an event left with no concept dropped)."""
    xs = _x_of(query)
    if not xs:
        return patient
    events = []
    for e in patient.get('events', ()):
        if keep(e) or not xs & set(e['concepts']):
            events.append(e)
            continue
        rest = [c for c in e['concepts'] if c not in xs]
        if rest:
            events.append({**e, 'concepts': rest})
    return {**patient, 'events': events}


def _inside_window(e, window):
    lo, hi = ((window.get('start'), window.get('end')) if isinstance(window, dict) else tuple(window or (None, None))[:2])
    s = e.get('start') or (None, None)
    return (lo is None or (s[0] is not None and s[0] >= lo)) and (hi is None or (s[1] is not None and s[1] <= hi))


def _restored(r):
    """S3's `exclusions_ignored_for_absence`: a result as it was before the absence rule (plan 2.4's table read backwards)."""
    def clean(note):
        parts = [p for p in (note or '').split('; ') if p and p != ABSENCE_NOTE]
        return '; '.join(parts) or None
    if 'excluded_absences' not in r:
        return r
    out = {k: v for k, v in r.items() if k != 'excluded_absences'}
    if out.get('reason') == ABSENCE_REASON and 'absence_match' in out:
        m = out.pop('absence_match')
        out.pop('reason', None)
        out['status'] = m.get('certainty', 'possible')
        out.update({k: v for k, v in m.items() if k != 'certainty'})
    elif out.get('reason') == ABSENCE_REASON and 'relaxed_match' in out:
        m = out.pop('relaxed_match')
        out.pop('reason', None)
        out['status'] = 'relaxed'
        out.update(m)
    for key in ('relaxed_match', 'unverified_match'):
        if isinstance(out.get(key), dict) and 'note' in out[key]:
            out[key] = {**out[key], 'note': clean(out[key]['note'])}
            if out[key]['note'] is None:
                del out[key]['note']
    if 'note' in out:
        out['note'] = clean(out['note'])
        if out['note'] is None:
            del out['note']
    return out


def _served_rewrite(SC, patch, rewrite, header=None):
    """Patches `store_conditions.match` (the served path's entry) so that each result of the answer passes through
    `rewrite(query, result)`, and the answer through `header(query, answer)`."""
    real = SC.match

    def match(store, query, *a, **k):
        out = real(store, query, *a, **k)
        results = out.get('results')
        if isinstance(results, list):
            out = {**out, 'results': [rewrite(query, r) for r in results]}
        elif isinstance(results, dict):
            out = {**out, 'results': {i: rewrite(query, r) for i, r in results.items()}}
        return header(query, out) if header else out
    patch(SC, 'match', match)


@contextlib.contextmanager
def planted(name):
    """The planted miss `name` in force (None: nothing planted). Each patches module attributes of the code under test, read at
    call time by every caller, and restores them after. A plant whose switch, defect name or seam is missing refuses to run."""
    if name is None:
        yield
        return
    if name not in PLANTS:
        raise SystemExit(f'unknown plant {name}; one of {", ".join(PLANTS)}')
    from unittest import mock
    patches = []

    def patch(target, attr, new, create=False):
        patches.append(mock.patch.object(target, attr, new, create=create))

    def unbound(what):
        raise SystemExit(f'{name}: {what}; bind the plant')

    if name in SWITCHES:
        module_name, attr, value = SWITCHES[name]
        module = code(module_name)
        if not hasattr(module, attr):
            unbound(f'{module_name} has no switch {attr}')
        patch(module, attr, value)
    elif name in BY_DEFECT:
        module = next((code(m) for m in BY_DEFECT[name] if name in getattr(code(m), 'DEFECTS', ())), None)
        if module is None:
            unbound(f'none of {", ".join(BY_DEFECT[name])} lists it in DEFECTS')
        attr = DEFECT_ATTR.get(name, '_DEFECT')
        if not hasattr(module, attr):
            unbound(f'{module.__name__} has no {attr}')
        patch(module, attr, name)
    elif name in PAGE_SWAPS:
        if not PAGE_SWAPS[name]:
            unbound('the page\'s swaps are not written yet (PAGE_SWAPS)')
        # applied by `census` through the node preload (page_preload)
    elif name in ('x_not_loaded', 'x_window_filtered'):
        TG = tg()
        view = (_without_x if name == 'x_not_loaded'
                else lambda q, p: _without_x(q, p, keep=lambda e: _inside_window(e, p.get('window'))))
        for module_name in STORE_ENGINE_HOLDERS:
            module = code(module_name)
            if hasattr(module, 'tg'):
                patch(module, 'tg', _StoreEngineView(TG, view))
    elif name == 'derived_x_not_loaded':
        for module_name in ('patterns.execution_store', 'patterns.store_conditions_relative', 'patterns.store_conditions_gene'):
            module = code(module_name)
            if not hasattr(module, 'derive_patient'):
                continue
            real = module.derive_patient

            def derive(request, pid, window, events, mentions, *a, real=real, **k):
                xs = _x_of(getattr(request, 'query', None) or {})
                if xs:
                    events = [{**e, 'concepts': [c for c in e['concepts'] if c not in xs]} for e in events]
                    events = [e for e in events if e['concepts']]
                return real(request, pid, window, events, mentions, *a, **k)
            patch(module, 'derive_patient', derive)
    elif name == 'prune_reads_absence':
        ES = es()
        real = ES._prune_plan

        def prune_plan(pq, ends=None):
            xs = sorted(_x_of(getattr(pq, 'query', None) or {}))
            out = real(pq, ends)
            if not xs:
                return out
            return [(list(steps) + [(xs[0], (), ())], pairs, gaps) for steps, pairs, gaps in out]
        patch(ES, '_prune_plan', prune_plan)
    elif name == 'simplify_drops_absence':
        simp = code('index_simplify')
        real = simp.simplify

        def simplify(*a, **k):
            out = real(*a, **k)
            q = out.get('query') if isinstance(out, dict) else None
            if q is not None:
                out = {**out, 'query': twin(q)}
            return out
        patch(simp, 'simplify', simplify)
    elif name == 'partial_keeps_absence':
        sp_ = code('patterns.store_partial')
        real = sp_.restrict

        def restrict(query, conditions, keep, fixed, *a, **k):
            sub, cond = real(query, conditions, keep, fixed, *a, **k)
            kept = set(keep) | set(fixed)
            have = {r['id'] for r in sub.get('relations', [])}
            extra = []
            for r in absences_of(query):
                if r['id'] in have:
                    continue
                f = r['from'] if r['from'] in kept or r['from'] in ANCHORS else 'START'
                t = r['to'] if r['to'] in kept or r['to'] in ANCHORS else 'END'
                if f in ANCHORS and t in ANCHORS:
                    continue
                moved = {k2: v for k2, v in r.items() if k2 not in ('from', 'to', 'from_point', 'to_point')}
                moved.update({'from': f, 'to': t})
                for side, end in (('from', f), ('to', t)):
                    if end == r[side] and side + '_point' in r:
                        moved[side + '_point'] = r[side + '_point']
                extra.append(moved)
            return ({**sub, 'relations': list(sub.get('relations', [])) + extra} if extra else sub), cond
        patch(sp_, 'restrict', restrict)
    elif name == 'absence_ignored_in_relaxed_sets':
        TG = tg()
        real = TG.PreparedQuery
        if not hasattr(real, 'plan'):
            unbound('trajectory_graph.PreparedQuery has no `plan`')

        class Prepared(real):
            def plan(self, chosen=(), *a, **k):
                p = super().plan(chosen, *a, **k)
                if chosen and getattr(p, 'absences', None):
                    p = copy.copy(p)
                    p.absences = type(p.absences)()
                return p
        patch(TG, 'PreparedQuery', Prepared)
    elif name in ('exclusions_ignored_for_absence', 'exclusion_reason_overwritten', 'absence_match_as_unverified', 'flag_never'):
        def rewrite(query, r):
            if name == 'exclusions_ignored_for_absence':
                return _restored(r)
            if name == 'exclusion_reason_overwritten':
                return {**r, 'reason': ABSENCE_REASON} if r.get('excluded_absences') and r.get('status') == 'unresolved' else r
            if name == 'absence_match_as_unverified':
                if 'absence_match' not in r:
                    return r
                out = {k: v for k, v in r.items() if k != 'absence_match'}
                out['unverified_match'] = r['absence_match']
                return out
            return {k: v for k, v in r.items() if k != 'absence_unobserved'}
        _served_rewrite(sc(), patch, rewrite)
    elif name == 'exclusion_v3_always':
        ES = es()
        for module_name in ('patterns.execution_store',):
            patch(code(module_name), 'EXCLUSION_RULE', EXCLUSION_RULE_V3)
        if hasattr(ES, 'EXCLUSION_RULE_V2'):
            patch(ES, 'EXCLUSION_RULE_V2', EXCLUSION_RULE_V3)
    elif name == 'absence_gate_always':
        TG = tg()
        if not hasattr(TG, 'absences'):
            unbound('trajectory_graph has no gate predicate `absences`')
        real = TG.absences
        patch(TG, 'absences', lambda query, *a, **k: real(query, *a, **k) or _Truthy())
    elif name == 'context_key_always':
        ES = es()
        real = ES.match_context

        def context(*a, **k):
            ctx, _ = real(*a, **k)
            ctx = {**ctx, 'absences': ctx.get('absences', [])}
            return ctx, ES._digest(ctx)
        patch(ES, 'match_context', context)
    elif name in ('search_budget_one', 'search_budget_tenth'):
        TG = tg()
        real = TG.PreparedQuery

        class Prepared(real):
            def __init__(self, query, *a, **k):
                if has_absence(query):
                    budget = query.get('search_budget', 40_000)
                    clone = type(query)(query) if isinstance(query, dict) else dict(query)
                    clone['search_budget'] = 1 if name == 'search_budget_one' else max(1, budget // 10)
                    query = clone
                super().__init__(query, *a, **k)
        patch(TG, 'PreparedQuery', Prepared)
    elif name == 'order_certain_never':
        TG = tg()
        real = TG.match_prepared

        def match_prepared(pq, patient, *a, **k):
            out = real(pq, patient, *a, **k)
            query = getattr(pq, 'query', None) or {}
            if out.get('status') in ('exact', 'possible', 'relaxed') and ordered_endpoint(query):
                return {'patient_id': out['patient_id'], 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN'}
            return out
        patch(TG, 'match_prepared', match_prepared)
    elif name == 'absence_path_slowed':
        SC = sc()
        real_match = SC.match

        def slowed(store, query, *rest, **kw):
            if has_absence(query):
                for _ in range(2):
                    real_match(store, query, *rest, **kw)
            return real_match(store, query, *rest, **kw)
        patch(SC, 'match', slowed)
    else:
        unbound('no binding written')
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()


def plant_of(args, rule):
    """The plant a run puts in force, refused when the rule is not one that runs it (a plant is a test of its rule)."""
    name = getattr(args, 'plant', None)
    if name is not None and name not in PLANTS:
        raise SystemExit(f'unknown plant {name}; one of {", ".join(PLANTS)}')
    if name is not None and rule not in PLANTS[name][1] and not getattr(args, 'any_rule', False):
        raise SystemExit(f'{name} is run under {", ".join(PLANTS[name][1])}, not {rule} (pass --any-rule to run it anyway)')
    return name


# --- S1 (`reference`) and B3: the engine and the facade against the exhaustive reference -------------------------------------

S1_FLOORS = {'cases': 30000, 'the absence changes the reference\'s result': 8000, 'family O': 2000, 'family L': 2000,
             'family E': 2000, 'family R': 2000, 'family W': 1800, 'family V': 1500, 'an end point on an absence': 2000,
             'two absences': 1500, 'alternatives on X': 500, 'relaxed': 500, 'durations': 300, 'small budget': 2000,
             'B3: prefix probes that must be refused': 30}
S1_FAMILIES = (('O', 0.18), ('R', 0.27), ('L', 0.37), ('W', 0.44), ('V', 0.59), ('E', 0.68), ('S', 0.72), ('G', 1.0))
# cumulative shares: V 15% (raised from 9% at w6-core's STOP 1: vacuous_absence_kept was caught 21 times per 6,000 at 9%, 36 at
# 15%), S 4% (w6-core's 0289f4e: shared_record_placed_twice, about once per 15,000 random draws), G 28%
SMALL_SHARE = 0.15
S1_PAIR_AIM = 1.0         # of family G's draws with 3 or more steps: aimed at the U1 pair pass (`family_g`)
SMALL_SHARE_W = 0.8       # S1's family W (w6-core's STOP 2: the unary-box cut leaves stopped_absence_as_none 22 per 6,000 at 15%, 43 at 80%)
PREFIX_EVERY = 25         # B3: every 25th case is also asked with a public reserved prefix in an absence's concept
DEV_SEED_BASE = 0         # development labels never name a ruled seed number (plan 6)


def case_rng(label, rule, k, extended=False):
    """Plan 5 "How S1's and S4's cases map to seeds": case k of rule R of a ruled label is drawn from
    `random.Random(f'{label}-{R}-{8101 + k % 30}-{k // 30}')`, extended as k % 60 over 8101-8160; a development label draws the
    same form over 0-29 (never a ruled seed's number)."""
    n = 60 if extended else 30
    base = RULED_SEEDS[0] if label in RULED_LABELS else DEV_SEED_BASE
    return random.Random(f'{label}-{rule}-{base + k % n}-{k // n}')


def _T():
    return code('patterns.test_trajectory_graph')


def family_o(rng):
    """O: the reviewer's minimal family: an absence of an ordered step's own concept from START to it (`first`) or from it to END
    (`last`), over overlapping records of that concept; scopes drawn; 60% of `first` cases with a duration or an end read on A
    (v3, N5), so W5's restriction narrows A's family."""
    T = _T()
    which = rng.choice(['first', 'last'])
    c = 'x'
    steps = [{'id': 'A', 'concept': c, 'occurrence': which}]
    rel = []
    if rng.random() < 0.5:
        steps.append({'id': 'B', 'concept': 'y', 'occurrence': 'any'})
        rel.append({'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0} if which == 'first' else
                   {'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': 0})
    a, b = ('START', 'A') if which == 'first' else ('A', 'END')
    rel.append({'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': c})
    q = T.query(steps, rel, scope=rng.choice(['any', 'any', 'from_start', 'within', 'after']), relaxations=[], budget=0,
                search_budget=10 ** 7)
    if which == 'first' and rng.random() < 0.6:
        if rng.random() < 0.5:
            steps[0]['duration'] = {'min': rng.choice([0, 1, 3])}
        else:
            rel.append({'id': 'e', 'kind': 'absent', 'from': 'A', 'from_point': 'end', 'to': 'END', 'concept': 'y'})
    ev = []
    r0 = rng.randint(5, 50)
    for i in range(rng.randint(2, 4)):
        lo = r0 + rng.randint(-3, 3)
        w = rng.choice([0, 2, 5])
        e = T.event(f'u{i}', c, (lo, lo + w), None, 'any')
        if rng.random() < 0.3:
            e['end'] = [lo + w + 1, lo + w + rng.choice([2, 8])]
        ev.append(e)
    for i in range(rng.randint(0, 2)):
        s = rng.randint(10, 70)
        ev.append(T.event(f'y{i}', 'y', (s, s + rng.choice([0, 3])), None, 'any'))
    return T.query(steps, rel, **{k: v for k, v in q.items() if k not in ('profile', 'steps', 'relations')}), T.patient(ev, (10, 70))


def family_r(rng):
    """R (B1): an uncertain `first`/`last` step over courses, an absence reading its end."""
    T = _T()
    which = rng.choice(['first', 'last'])
    steps = [{'id': 'A', 'concept': 'x', 'occurrence': which}]
    a, b = ('A', 'END') if rng.random() < 0.5 else ('START', 'A')
    r = {'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'y'}
    r[('from' if a == 'A' else 'to') + '_point'] = 'end'
    q = T.query(steps, [r], scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    ev = []
    r0 = rng.randint(15, 40)
    for i in range(rng.randint(2, 3)):
        lo = r0 + rng.randint(-2, 2)
        w = rng.choice([2, 4])
        e = T.event(f'u{i}', 'x', (lo, lo + w), None, 'any')
        end = lo + w + rng.randint(1, 15)
        e['end'] = [end, end + rng.choice([0, 5, 10])]
        ev.append(e)
    for i in range(rng.randint(1, 3)):
        s = rng.randint(10, 69)
        ev.append(T.event(f'y{i}', 'y', (s, s + rng.choice([0, 2])), None, 'any'))
    return q, T.patient(ev, (10, 70))


def family_l(rng):
    """L (B2): two records of X joined end-to-start (one shared variable) between two steps; sometimes a third record of X linked
    to a step's record."""
    T = _T()
    a0 = rng.randint(5, 25)
    b0 = a0 + rng.randint(3, 20)
    wa, wb = rng.choice([0, 0, 4]), rng.choice([0, 0, 4])
    steps = [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}]
    rel = [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}] if rng.random() < 0.7 else []
    rel.append({'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'})
    q = T.query(steps, rel, scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    s1 = rng.randint(0, a0)
    top = b0 + wb + rng.randint(0, 15)
    x1 = T.event('x1', 'x', (s1, s1), None, 'any')
    x1['end'] = [min(s1 + rng.randint(0, 5), top), top]      # never lo > hi (development, w6-dev-alt5: INVALID_EVENT_END)
    x1['end_var'] = 'u'
    x2 = T.event('x2', 'x', (s1, top), None, 'any')
    x2['start_var'] = 'u'
    x2['end'] = [rng.randint(a0, b0 + wb + 5), top + 5 + rng.randint(0, 5)]
    ev = [T.event('a1', 'a', (a0, a0 + wa), None, 'any'), T.event('b1', 'b', (b0, b0 + wb), None, 'any'), x1, x2]
    if rng.random() < 0.3:
        x3 = T.event('x3', 'x', (a0, a0 + wa), None, 'any')
        x3['start_var'] = ev[0].get('start_var', 'a1.s')
        ev.append(x3)
    return q, T.patient(ev, (0, top + 10))


def family_s(rng):
    """S (w6-core's 0289f4e, S1 case 10708): two absences of z over overlapping periods, (A, C) and (B, D) for steps
    A < B < C < D, and a record of z whose start range reaches from at or before B to at or after C: each absence alone can
    place it outside its own period (at or after C, or at or before B), but no one placement serves both unless the range
    leaves (A, D) or the steps' ranges allow it. Sometimes the record's range is widened past D or A (then a world holds), a
    second record is added, or a step's time is uncertain."""
    T = _T()
    a0 = rng.randint(5, 25)
    b0 = a0 + rng.randint(2, 8)
    c0 = b0 + rng.randint(1, 6)
    d0 = c0 + rng.randint(2, 8)
    ws = [rng.choice([0, 0, 0, 2]) for _ in range(4)]
    steps = [{'id': s, 'concept': s.lower()} for s in 'ABCD']
    rel = [{'id': f'r{i}', 'kind': 'after', 'from': x, 'to': y, 'min': 0} for i, (x, y) in enumerate(('AB', 'BC', 'CD'))
           if rng.random() < 0.8]
    rel += [{'id': 'no1', 'kind': 'absent', 'from': 'A', 'to': 'C', 'concept': 'z'},
            {'id': 'no2', 'kind': 'absent', 'from': 'B', 'to': 'D', 'concept': rng.choice(['z', 'z', 'z', ['z', 'y']])}]
    q = T.query(steps, rel, scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    lo = b0 - rng.randint(0, max(0, b0 - a0 - 1))
    hi = c0 + rng.randint(0, max(0, d0 - c0 - 1))
    if rng.random() < 0.2:
        hi = d0 + rng.randint(0, 4)                      # a world places it at or after D
    elif rng.random() < 0.1:
        lo = a0 - rng.randint(0, 3)                      # ... or at or before A
    ev = [T.event(s.lower() + '1', s.lower(), (t, t + w), None, 'any') for s, t, w in zip('ABCD', (a0, b0, c0, d0), ws)]
    ev.append(T.event('zs1', 'z', (lo, hi), None, 'any'))
    if rng.random() < 0.3:
        t = rng.randint(a0, d0)
        ev.append(T.event('zs2', 'z', (t, t + rng.choice([0, 0, 3])), None, 'any'))
    return q, T.patient(ev, (0, d0 + 20))


def family_w(rng):
    """W (the witness): an uncertain step and a record of X inside its range; `possible` only on one side."""
    T = _T()
    lo, w = rng.randint(10, 30), rng.randint(6, 20)
    xs = lo + rng.randint(1, w - 1)
    a, b = ('A', 'END') if rng.random() < 0.5 else ('START', 'A')
    q = T.query([{'id': 'A', 'concept': 'a'}], [{'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'x'}], scope='any',
                relaxations=[], budget=0, search_budget=10 ** 7)
    ev = [T.event('a1', 'a', (lo, lo + w), None, 'any'), T.event('x1', 'x', (xs, xs + rng.choice([0, 0, 2])), None, 'any')]
    return q, T.patient(ev, (0, 80))


def family_v(rng):
    """V (S5 iv): `first`/`last` steps over uncertain records, an `after` A -> B (min >= 0) and an absence B -> A."""
    T = _T()
    which = rng.choice(['first', 'last'])
    steps = [{'id': 'A', 'concept': 'x', 'occurrence': which}, {'id': 'B', 'concept': 'y'}]
    rel = [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': rng.choice([0, 0, 1])},
           {'id': 'no', 'kind': 'absent', 'from': 'B', 'to': 'A', 'concept': rng.choice(['x', 'y', 'z'])}]
    q = T.query(steps, rel, scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    r0 = rng.randint(15, 40)
    ev = []
    for i in range(rng.randint(2, 3)):
        lo = r0 + rng.randint(-3, 3)
        ev.append(T.event(f'u{i}', 'x', (lo, lo + rng.choice([0, 3, 5])), None, 'any'))
    for i in range(rng.randint(1, 2)):
        s = r0 + rng.randint(-5, 10)
        ev.append(T.event(f'b{i}', 'y', (s, s + rng.choice([0, 2])), None, 'any'))
    if rng.random() < 0.5:
        s = r0 + rng.randint(-5, 5)
        ev.append(T.event('z0', 'z', (s, s), None, 'any'))
    return q, T.patient(ev, (10, 70))


def family_g(rng, q, p, steps_only=False):
    """G (and E with `steps_only`: both endpoints steps, in either order): `random_case`'s case plus 1-2 absences between random
    steps and anchors, concepts x, y, a third concept z read only by absences, or the list [x, z]; points "end" 25% on each step
    side; 1-3 records of z, 30% with an end (some open); a duration on an endpoint step 20%."""
    q, p = copy.deepcopy(q), copy.deepcopy(p)
    names = [s['id'] for s in q['steps']]
    if not steps_only and len(names) >= 3 and rng.random() < S1_PAIR_AIM:
        # aimed at the U1 pair pass (STOP 6 rule review, finding 7): an absence between two steps, and a third step made the
        # scarcest (a concept w of 1-2 records), so the search orders it before both endpoints, where the pass runs
        a, b, c = rng.sample(names, 3)
        st = next(x for x in q['steps'] if x['id'] == c)
        st['concept'] = 'w'
        for i in range(rng.choice([1, 2])):
            t = rng.randint(0, 80)
            p['events'].append({'id': f'w{i}', 'concepts': ['w', 'any'], 'start': [t, t + rng.choice([0, 0, 3])]})
        q['relations'].append({'id': 'nop', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'z'})
        for i in range(rng.choice([1, 2, 3])):          # records of z whose times are uncertain: the absence may hold, not surely
            t = rng.randint(0, 80)
            p['events'].append({'id': f'zp{i}', 'concepts': ['z', 'any'], 'start': [t, t + rng.randint(4, 15)]})
        # and a point record of z at the earliest start of one to three of b's candidates: on the period's
        # boundary, so a refutation one unit too eager (`pairs_refute_overeager`) drops a candidate a binding can use
        bc = next(x for x in q['steps'] if x['id'] == b)['concept']
        bcs = set(bc) if isinstance(bc, list) else {bc}
        cands = [e for e in p['events'] if bcs & set(e['concepts']) and not e['id'].startswith(('zp', 'zb', 'w'))]
        if cands:
            for i, e in enumerate(rng.sample(cands, min(len(cands), rng.choice([1, 2, 3])))):
                p['events'].append({'id': f'zb{i}', 'concepts': ['z', 'any'], 'start': [e['start'][0], e['start'][0]]})
        # and the other boundary: a point record of z at the latest start of one of a's candidates
        ac = next(x for x in q['steps'] if x['id'] == a)['concept']
        acs = set(ac) if isinstance(ac, list) else {ac}
        cands = [e for e in p['events'] if acs & set(e['concepts']) and not e['id'].startswith(('zp', 'zb', 'za', 'w'))]
        if cands:
            e = rng.choice(cands)
            p['events'].append({'id': 'za0', 'concepts': ['z', 'any'], 'start': [e['start'][1], e['start'][1]]})
    for j in range(rng.choice([1, 1, 1, 2])):
        if steps_only:
            a, b = rng.sample(names, 2) if len(names) > 1 else (names[0], 'END')
        else:
            a, b = rng.sample(names + list(ANCHORS), 2)
            if a in ANCHORS and b in ANCHORS:
                a = names[0]
        r = {'id': f'no{j}', 'kind': 'absent', 'from': a, 'to': b, 'concept': rng.choice(['x', 'y', 'z', 'z', ['x', 'z']])}
        for side in ('from', 'to'):
            if r[side] not in ANCHORS and rng.random() < 0.25:
                r[side + '_point'] = 'end'
        q['relations'].append(r)
    for i in range(rng.choice([1, 2, 3])):
        st, w = rng.randint(0, 80), rng.choice([0, 0, 3])
        e = {'id': f'z{i}', 'concepts': ['z', 'any'], 'start': [st, st + w]}
        if rng.random() < 0.3:
            e['end'] = [st + w + rng.randint(0, 10), rng.choice([st + w + 12, None])]
        p['events'].append(e)
    if rng.random() < 0.2:
        ends = sorted({x for r in absences_of(q) for x in (r['from'], r['to']) if x not in ANCHORS})
        chosen = rng.choice(ends)
        s = next(x for x in q['steps'] if x['id'] == chosen)
        s['duration'] = rng.choice([{'min': rng.randint(0, 8)}, {'max': rng.randint(3, 20)}])
    return q, p


def s1_case(rng):
    """One draw (plan 5 S1): `random_case(rng, shape, True)` unchanged, then from the same `rng` the family (O, R, L, W and V replace
    the case; G and E add to it), then a small search budget (1-5, 5-40 or 40-200) in 15% of draws, 80% of family W's."""
    shape = rng.choice(('chain', 'tree', 'graph'))
    q, p = _T().random_case(rng, shape, True)
    u = rng.random()
    fam = next(f for f, top in S1_FAMILIES if u < top)
    if fam in ('G', 'E'):
        q, p = family_g(rng, q, p, steps_only=fam == 'E')
    else:
        q, p = {'O': family_o, 'R': family_r, 'L': family_l, 'W': family_w, 'V': family_v, 'S': family_s}[fam](rng)
    small = rng.random() < (SMALL_SHARE_W if fam == 'W' else SMALL_SHARE)
    if small:
        q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
    return fam, small, q, p


def witness_ok(q, p, result):
    """Plan 5 S1: the witness's step starts extend to a world where every relation, absences included, holds (the reference's
    machinery, the witness's start times pinned)."""
    R = code('patterns.trajectory_graph_reference')
    for helper in ('_constraints', '_events', '_facts', '_with_events', 'is_possible'):
        if not hasattr(R, helper):
            raise SystemExit(f'witness check: trajectory_graph_reference has no {helper}')
    _, constraints = R._constraints(q, ())
    events = R._events(p)
    constraints = R._with_events(constraints, events)      # each absence bound to the patient's records of X
    facts = R._facts(events, p['window'])
    by = {e['id']: e for e in events}
    binding = {s: by[i] for s, i in result['binding'].items()}
    pins = []
    for s, t in result['witness'].items():
        node = ('time', binding[s]['var']['s'])
        pins += [('ZERO', node, t), (node, 'ZERO', -t)]
    return R.is_possible(binding, constraints, facts + pins)


def budget_band(q):
    """A small search budget's band, by value: 1-5, 6-40 or 41-200 (`s1_case` draws 1-5, 5-40 or 40-200)."""
    b = q.get('search_budget') or 0
    return '1-5' if b <= 5 else '6-40' if b <= 40 else '41-200'


def s1_relaxed_readings(T, engine, oracle, small):
    """The STOP 6 readings `s1_failures` relaxes at a small budget, named for the report (the reviewer's re-check): an incomplete
    none where the reference is relaxed or none (it claims nothing; beside an exact or possible reference it fails), and an incomplete status beside the reference's complete one, the same status (it claims less)."""
    if not small or engine.get('complete') is not False:
        return []
    if engine['status'] == 'none':
        return ['an incomplete none, read as claiming nothing'] if oracle['status'] in ('relaxed', 'none') else []
    ev, ov = T.differential_view(engine), T.differential_view(oracle, reference=True)
    if engine['status'] in ('possible', 'exact', 'relaxed') and ev[:2] == ov[:2] and ev != ov:
        return ['incomplete beside the reference\'s complete status, not compared on completeness']
    return []


def s1_failures(T, ref, q, p, engine, oracle, small):
    """(what is wrong, the skip's name): plan 5 S1's must-hold and its named skips."""
    if engine['status'] == 'unresolved' and engine.get('reason') == 'SEARCH_BUDGET_EXHAUSTED' and not small:
        return [], 'SEARCH_BUDGET_EXHAUSTED'
    if engine.get('note') and 'RELAXATION_SEARCH_STOPPED' in str(engine.get('note')):
        return [], 'RELAXATION_SEARCH_STOPPED'
    if small and engine['status'] == 'unresolved':
        return [], 'small budget, unresolved'
    if small and engine['status'] == 'possible' and oracle['status'] == 'exact' \
            and 'EXACT_SEARCH_STOPPED' in str(engine.get('note') or '').split('; '):
        return [], 'small_exact_stopped'        # a stopped exact search claims nothing (the coordinator's ruling at STOP 2)
    wrong = []
    ev, ov = T.differential_view(engine), T.differential_view(oracle, reference=True)
    if small and engine['status'] in ('none', 'possible', 'exact', 'relaxed') and engine.get('complete') is False \
            and ev[:2] == ov[:2]:
        # STOP 6 (development, after the aimed draws moved the stream): at a small budget the engine may report its status
        # incomplete where the reference's is complete (RELAXATION_ORDER_UNCERTAIN, EXACT_SEARCH_STOPPED): it claims less, so
        # only the completeness is left out of the comparison; the bindings and the witness are still checked
        ev = ov
    stopped_none = small and engine['status'] == 'none' and engine.get('complete') is False and oracle['status'] in ('relaxed', 'none')
    if stopped_none:
        pass        # an incomplete none at a small budget, the reference relaxed or none, claims nothing (development, w6-dev-alt5
        #             case 35366); narrowed by the rules reviewer's re-check of bd2a151: beside an exact or possible reference it fails
    elif small and engine['status'] == 'none' and oracle['status'] != 'none':
        wrong.append('none at a small budget where the reference is not none')
    elif ev != ov:
        wrong.append(f'status or view differs from the reference ({engine["status"]} vs {oracle["status"]})')
    for certainty, relaxations, binding in T.reported_bindings(engine):
        chosen = [x for x in q.get('relaxations', []) if x['id'] in relaxations]
        if not ref.binding_reaches(q, p, chosen, binding, certainty):
            wrong.append(f'a reported {certainty} binding does not reach its certainty')
    if engine['status'] == 'possible' and 'witness' in engine and not witness_ok(q, p, engine):
        wrong.append('the witness puts a record of X inside a period (no world extends it)')
    return wrong, None


def s1_features(fam, small, q):
    ab = absences_of(q)
    return {f'family {fam}': True, 'small budget': small, 'an end point on an absence': end_point_on_absence(q),
            'two absences': len(ab) >= 2, 'alternatives on X': alternatives_on_x(q),
            'durations': any('duration' in s for s in q['steps']),
            'an anchor endpoint (reported)': anchor_endpoint(q)}


# Corrections to plan v3 recorded by the coordinator's rulings (for the log): each report that applies one lists it.
PLAN_CORRECTIONS = {
    'reserved_prefix_gate': 'v3 2.1 says the reserved prefixes are refused in an absence\'s concept; the ruling (v1 2.1: "the same '
                            'gate extended to absence concepts") refuses `any-of:` only in a request that holds a list and `with-end:` '
                            'only in one that reads an end, as the engine does',
    # the coordinator's acceptance of item 9's page-work rulings (ad62eed)
    'self_absence_code': 'v3 2.1 says `from != to` and names no code; an absence from a step to itself is DEGENERATE_RELATION (by '
                         'store), the engine\'s code for any relation to itself, which api.md lists as applying to absences',
    'identity_drops_before_renaming': 'S2\'s reduction (v1 5 S2) renames X to a fresh concept; the absences 2.3 drops as identities '
                                      '(forced empty, first-own) are left out first, since renamed a first-own absence no longer '
                                      'names its step\'s concept; S3 reads only the absences the engine keeps',
    'note_on_every_withdrawn_match': '2.4\'s table names the note only for the unresolved rows; "the new note is appended" and the '
                                     'worlds checker\'s whole-source withdrawal need it on `absence_match` and `relaxed_match` too',
    'relaxed_rank_cost_first': 'S5 (ii), (iii) and S6 compare relaxed results by cost first, then certainty (the engine takes the '
                               'cheapest set first): a dearer exact set beside a cheaper possible one is no improvement',
    'three_absences_hosted': 'the census\'s refused shape "three absences" is read under the hosted limits (TOO_MANY_ABSENCES is a '
                             'hosted cap; locally 8 are allowed)',
    # rulings the STOP 6 rule review found carried by no report (finding 10), and STOP 5/6's own
    'u2_split': 'U2 as amended before measuring (the coordinator, at w6-core\'s STOP 2): U2 (a) is the plan\'s bar (the twins\' rate + '
                '5 points, pooled) over the first/last requests that are not X-coupled; U2 (b) is the X-coupled class (a first/last '
                'endpoint whose family holds a record of a kept absence\'s X, the engine\'s coupling), per evidence setting, at most its '
                'development rate on the candidate commit + 5 points (10 until STOP 6, set when the class ran at 12.5% and 52%), the '
                'rates frozen at STOP 7 for coded only and stated findings; uncertain findings has no request (the page refuses hedged '
                'free text) and is reported without a bar',
    'u1_per_request_beside_twin': 'U1 per request counts the SEARCH_BUDGET_EXHAUSTED patients not also exhausted on the request\'s '
                                  'twin (every absence removed), at most max(5%, 1 patient); the absolute counts are reported beside '
                                  'it and the pooled bar (1%) stays absolute (the coordinator, after w6-core found 5201\'s near-miss '
                                  'patients take the twin\'s own path: X has no records there, and B1 holds the twin fixed)',
    'absence_pairs_own_meter': 'the U1 pair pass (w6-core 58b3728, `_absence_pairs`) spends a meter of its own, at most '
                               '`search_budget` network checks, not reported in `search_steps`; the plan\'s 2.3 says every check '
                               'spends the search\'s budget. Hosted work can reach about twice the budget\'s checks, bounded by the '
                               '2 s time limit; the meter keeps the search exact (a test it stops keeps its candidate). Its plants '
                               '`absence_pairs_overprune` and `pairs_refute_overeager` (scoped to where the pass runs, ec4b2f6), '
                               'with `certain_filter_overprune` and `certain_closed_strict` on `_absence_certain`, are paired with '
                               'S1, and S1\'s family G aims at the pass (every G draw of 3 or more steps)',
    'unary_boxes': 'w6-core\'s STOP 2 pruning `_UNARY_BOXES` (bounds the minimal network makes necessary; exact, probed) is not in '
                   'the plan; its plant `unary_boxes_overprune` is paired with S1',
    'excluded_course_capable_open_ended': 'an excluded record of a concept that can carry an end (an event of a medicine kind carries '
                                          'it, or an event with an end does, or no event does) is read as open-ended, from its start '
                                          'to any later time (the coordinator\'s ruling on S3, w6-core commit 4 and 854beaa); plant '
                                          '`excluded_course_start_only` under S3. The crafted pass exercises all three clauses',
    'relaxed_sets_paired_with_s1': '`absence_ignored_in_relaxed_sets` is paired with S1, not S5: S5 (ii) cannot catch it, its twin '
                                   'being the most permissive request (the coordinator\'s ruling on item 9)',
    'partial_paired_with_s4': '`partial_keeps_absence` is paired with S4 only, not S2: the plant makes a part stricter, and a stricter '
                              'part\'s binding satisfies the evaluator\'s looser sub-request, so S2 cannot fail on it (STOP 6 rule '
                              'review, finding 3; the coordinator\'s ruling)',
    's1_shares': 'S1\'s family shares differ from plan 5\'s: V 15% (9%) and G 32% (38%), at w6-core\'s STOP 1, then G 28% and a '
                 'new family S 4% (two absences over overlapping periods sharing one record of X, for 0289f4e\'s '
                 '`shared_record_placed_twice`); family W at small '
                 'budgets 80% (15%) at STOP 2 (S4\'s family W too, at STOP 6); every family G draw of 3 or more steps aimed at the U1 '
                 'pair pass (STOP 6). At a small budget an incomplete status beside the reference\'s complete one, same status, is '
                 'not compared on completeness (it claims less), and an incomplete none claims nothing where the reference is '
                 'relaxed or none (beside an exact or possible reference it fails: the rules reviewer\'s re-check of bd2a151); bindings and '
                 'witnesses are still checked. Development on cac7434 (0 failures in every run), incomplete nones skipped at search '
                 'budgets 1-5 / 6-40 / 41-200, and incomplete beside complete: w6-dev 30,000 cases 24 / 3 / 3 (1-5: 1, 6-40: 1); '
                 'w6-dev 15,000 14 / 1 / 2 (none); w6-dev-alt 15,000 16 / 1 / 0 (1-5: 1); w6-dev-alt2 15,000 11 / 1 / 1 (none); '
                 'w6-dev-alt3 15,000 11 / 2 / 2 (none); w6-dev-alt4 15,000 13 / 0 / 0 (none); w6-dev-alt5 15,000 14 / 1 / 1 (none). '
                 'With the skip narrowed, w6-dev 30,000 and w6-dev-alt 15,000 again 0 failures, the counts unchanged (every '
                 'incomplete none was beside a relaxed or none reference). '
                 'The ruled report counts both in its features (`... search budget <band> (reported)`)',
    's3_aimed_unresolved': 'S3 gains requests aimed at an unresolved result (the rules reviewer\'s re-check of bd2a151, for '
                           '`exclusion_reason_overwritten`, which no request reached): each cohort\'s census requests that came '
                           'back unresolved for an uncertain order or a stopped search, and ten with relaxations (also at search '
                           'budgets 3 and 12), each with an absence of each excluded concept added over its first absence\'s period, '
                           'its own absences kept',
    'derived_unit_only': '`derived_absence_uncoupled`: unit-test plant only; S4 changes a served result in about 3 of 1,500 aimed cases '
                         'and none is false, so it is unreachable at scale; covered by a hand pair (w6-core\'s '
                         '`DerivedTests.test_a_derived_step_counting_records_of_x_is_coupled`, with the hand case for 3-028). '
                         'Not a ruled pair: 63 ruled pairs (the coordinator\'s ruling on item 9)',
    's4_aimed': 'S4\'s anchored harness gains aimed draws (STOP 6 rule review, finding 4): an absence from the index\'s hidden step '
                'where c3 could apply, read by the evaluator at the hidden step\'s anchor in each world (D61\'s truth query drops '
                'relations naming a hidden step); under coded only, the first absence\'s X widened to [x, y, z]; and a c3 pass of '
                '20,000 cases on D52c\'s stress snapshots, reported apart. The engine half draws until 10,000 are judged. For '
                'w6-core\'s store clause that an absence couples a derived step counting its X (b96ceaf), a new Nth step inside a '
                'drawn absence\'s period, its concept the absence\'s X and no other step\'s (`aim_derived_on_x`; its plant is a '
                'unit-test plant only: `derived_unit_only`)',
    's5_coupled_path': 'S5 (i) is also asked on the store\'s coupled path directly (`_coupled_match`, as plan v3 N1\'s probe), 1,000 '
                       'cases: the served census never reached it with an uncarried concept on development, so '
                       '`dead_drop_bypassed_coupled` could not be caught there (STOP 6 rule review, finding 5)',
    'page_staircase_exempt': '`page_staircase_ignores_record_links` is exempt from the page-changed floor of 30 census requests: no '
                             'census request changes on the development cohorts (a change needs a record of X shared by two '
                             'absences whose start range spans both periods); unit-like, caught by C2\'s test_absence_page.cjs '
                             'alone, named short and disclosed (the coordinator\'s ruling)',
    'l2_slow_disclosed': 'plan v3\'s L2 nit: the `slow` set is moved to a disclosure, timed and reported with (b), without (a)\'s '
                         '190 ms bar (the coordinator\'s STOP 5 ruling)',
}

# The corrections each rule's report carries (the log reads them there).
CORRECTIONS_BY_RULE = {
    'reference': ('reserved_prefix_gate', 'absence_pairs_own_meter', 'unary_boxes', 'relaxed_sets_paired_with_s1', 's1_shares'),
    'served': ('reserved_prefix_gate', 'self_absence_code', 'identity_drops_before_renaming', 'partial_paired_with_s4'),
    'exclusions': ('identity_drops_before_renaming', 'note_on_every_withdrawn_match', 'excluded_course_capable_open_ended',
                   's3_aimed_unresolved'),
    'worlds': ('partial_paired_with_s4', 's4_aimed', 'derived_unit_only'),
    'metamorphic': ('relaxed_rank_cost_first', 'relaxed_sets_paired_with_s1', 's5_coupled_path'),
    'derived': ('relaxed_rank_cost_first',),
    'unresolved': ('u2_split', 'u1_per_request_beside_twin', 'absence_pairs_own_meter'),
    'census': ('reserved_prefix_gate', 'self_absence_code', 'three_absences_hosted', 'u2_split', 'u1_per_request_beside_twin',
               'absence_pairs_own_meter', 'page_staircase_exempt'),
    'speed': ('l2_slow_disclosed',),
    'defects': ('relaxed_sets_paired_with_s1', 'partial_paired_with_s4', 'page_staircase_exempt', 'derived_unit_only'),
}


def prefix_gates(query):
    """The reserved prefixes a request's concepts may not use (the coordinator's ruling, plan v1 2.1's "the same gate extended to
    absence concepts"; a plan correction to v3 2.1's wording): W4's `any-of:` when the request holds a list (a step's concept or an
    absence's), W5's `with-end:` when it reads an end (an end point, on any relation, or a duration). A prefix exists to keep
    synthetic names from colliding, and those names exist only then."""
    out = set()
    if any(type(st['concept']) is list for st in query.get('steps', ())) or any(type(r.get('concept')) is list
                                                                                 for r in absences_of(query)):
        out.add('any-of:')
    if ended_of(query):
        out.add('with-end:')
    return out


def reserved_probe(q, k):
    """B3 (plan v1 5, the ruling on the gate): (probe, the refusal it must get or None: answered). An absence's first concept is
    given a reserved prefix that the request gates (alternately when it gates both), so the probe must be refused
    RESERVED_CONCEPT_PREFIX; a request that gates neither is given W4's or W5's prefix alternately and must be answered. The shape is
    kept (a list stays a list), so the probe gates what the case gates."""
    ab = absences_of(q)
    if not ab:
        return None, None
    out = copy.deepcopy(q)
    r = absences_of(out)[0]
    gates = sorted(prefix_gates(out))
    prefix = (gates or RESERVED_PREFIXES)[(k // PREFIX_EVERY) % len(gates or RESERVED_PREFIXES)]
    if isinstance(r['concept'], list):
        r['concept'] = [prefix + r['concept'][0], *r['concept'][1:]]
    else:
        r['concept'] = prefix + r['concept']
    return out, ('RESERVED_CONCEPT_PREFIX' if gates else None)


def reference_of(cases, label, quiet=True, extended=False):
    """S1 and B3 over `cases` draws of `label` (plan 5's seed mapping): per case, the engine (`trajectory_graph.match`) against the
    reference (`trajectory_graph_reference.match`) by plan 5 S1's must-hold; the facade (`api.match_events`) against the reference's
    view; every 25th case's reserved-prefix probe refused RESERVED_CONCEPT_PREFIX by both. The reference's split gate off (if the
    reference has it) is the recorded pair `reference_split_ungated`, never a plant."""
    T, ref, api = _T(), code('patterns.trajectory_graph_reference'), code('patterns.api')
    TG = tg()
    features, statuses, skipped, probes, caught_ungated = Counter(), Counter(), Counter(), Counter(), 0
    fails, facade_fails = [], []
    for k in range(cases):
        fam, small, q, p = s1_case(case_rng(label, 'S1', k, extended))
        for f, on in s1_features(fam, small, q).items():
            features[f] += bool(on)
        try:
            engine = TG.match(q, p)
        except ValueError as error:
            fails.append({'case': k, 'wrong': [f'a valid request refused: {refusal_of(error)}'], 'query': q})
            continue
        oracle = ref.match(q, p)
        wrong, skip = s1_failures(T, ref, q, p, engine, oracle, small)
        for what in s1_relaxed_readings(T, engine, oracle, small):
            features[f'{what}, search budget {budget_band(q)} (reported)'] += 1
        if skip:
            skipped[skip] += 1
        else:
            statuses[engine['status']] += 1
            features['relaxed'] += oracle['status'] == 'relaxed'
            features['decided pairs (reported)'] += 1
            if T.differential_view(ref.match(twin(q), p), reference=True) != T.differential_view(oracle, reference=True):
                features['the absence changes the reference\'s result'] += 1
                features[f'the absence changes the result, family {fam} (reported)'] += 1
            if hasattr(ref, 'ABSENCE_SPLIT_GATE'):
                with contextlib.ExitStack() as stack:
                    from unittest import mock
                    stack.enter_context(mock.patch.object(ref, 'ABSENCE_SPLIT_GATE', False))
                    caught_ungated += T.differential_view(engine) != T.differential_view(ref.match(q, p), reference=True)
        if wrong:
            fails.append({'case': k, 'family': fam, 'wrong': wrong, 'query': q, 'patient': p} if len(fails) < 5
                         else {'case': k, 'family': fam, 'wrong': wrong})
        if not small:
            facade = api.match_events(q, [p])['results'][0]
            if not skip and T.differential_view(facade) != T.differential_view(oracle, reference=True):
                facade_fails.append(k)
        if k % PREFIX_EVERY == 0:
            probe, want = reserved_probe(q, k)
            if probe is not None:
                probes['asked, must be refused' if want else 'asked, must be answered'] += 1
                features['B3: prefix probes that must be refused'] += bool(want)
                for who, call in (('engine', lambda: TG.match(probe, p)), ('facade', lambda: api.match_events(probe, [p]))):
                    try:
                        call()
                        got = None
                    except ValueError as error:
                        got = refusal_of(error)
                    if got != want:
                        probes[f'{who}: gave {got}, not {want or "an answer"}'] += 1
                        facade_fails.append(f'{k}: {who} prefix probe gave {got}, not {want or "an answer"}')
        if not quiet and (k + 1) % 5000 == 0:
            print(f'reference: {k + 1} cases, {len(fails)} failing', file=sys.stderr, flush=True)
    features['cases'] = cases
    floors, short = floors_of(features, S1_FLOORS)
    return {'label': label, 'cases': cases, 'extended': extended, 'skipped': dict(sorted(skipped.items())),
            'statuses': dict(sorted(statuses.items())), 'features': dict(sorted(features.items())), 'floors': floors,
            'floors_short': short, 's1_failing_cases': len(fails), 'examples': fails[:5],
            'reference_split_ungated (pair, recorded)': caught_ungated, 'b3_prefix_probes': dict(probes),
            'b3_facade_failing_cases': len(facade_fails), 'b3_facade_examples': facade_fails[:10],
            'failure_total': len(fails) + len(facade_fails)}


def refusal_of(error):
    return str(error).split(':')[0].strip()


def reference(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    with planted(plant_of(args, 'reference')):
        report = reference_of(args.cases or (S1_FLOORS['cases'] * (2 if args.extend else 1) if args.ruled else 2000), label,
                              quiet=False, extended=args.extend)
    if not args.ruled:
        report['floors_note'] = 'development size: the floors are the ruled ones, read at the cases drawn'
    return finish(args, 'reference', report, started)


# --- the cohorts: a served store per cohort and its W6 requests ----------------------------------------------------------------

page_cohort = w4.page_cohort
REQUEST_SETS = {'page': ('census',), 'seed': ('census',)}
W6_SETS = ('census', 'hosted', 'slow')


def requests_of(path, node, which):
    """The W6 requests of a cohort, as the page sends them (`w6_requests.cjs`, through the page's translator): `census` (C1: the
    absence variants of the census definitions, the templates with an absence, the anchor, composed and index shapes), `hosted`
    (M1's shapes) or `slow` (L2's two absences on the densest concepts). S3's aimed requests are built from the census here
    (`aimed_requests`). Each answered case but the refusal probes has an absence (checked by the
    evaluator's own `has_absence`)."""
    argv = [node, str(ROOT / 'demos/mockups/w6_requests.cjs'), '--cohort', str(path), '--set', which]
    out = json.loads(subprocess.run(argv, check=True, cwd=ROOT, capture_output=True, text=True).stdout)
    for c in out['cases']:
        if not has_absence(c['query']) and not c.get('probe'):
            raise SystemExit(f'w6_requests.cjs: {c["name"]} has no absence')
    return out


def load_cohorts(names, node, tmp, sets=None):
    """[w4.Cohort]: each cohort with its W6 requests (`sets`, default the census). A body another case already sends is asked once."""
    e0 = code('e0_measure')
    out = []
    for name in names:
        if name == 'page':
            path = page_cohort()
        else:
            path = Path(tmp) / f'cohort-{name}.json'
            e0.generate(int(name), path)
        cases, refusals, rejected, bodies, duplicates = [], {}, {}, set(), 0
        for which in (sets or REQUEST_SETS['page' if name == 'page' else 'seed']):
            got = requests_of(path, node, which)
            for case in got['cases']:
                body = json.dumps([case.get(k) for k in ('query', 'conditions', 'windows', 'index', 'index_anchor')], sort_keys=True)
                if body in bodies:
                    duplicates += 1
                    continue
                bodies.add(body)
                cases.append(case)
            refusals.update(got.get('refusals') or {})
            rejected.update(got.get('rejected') or {})
        out.append(w4.Cohort(name, path, Path(tmp) / f'root-{name}', cases, refusals, rejected))
        out[-1].duplicates = duplicates
    return out


def extend_while_short(names, extension, node, run, short, sets=None):
    """Every declared cohort, then the extension seeds in order while `short()` (a floor unmet). Returns (used, extended)."""
    used, extended = [], []
    with tempfile.TemporaryDirectory(prefix='w6-') as tmp:
        for name in [*names, *extension]:
            if name in extension and not short():
                break
            for cohort in load_cohorts([name], node, tmp, sets):
                try:
                    run(cohort)
                finally:
                    cohort.close()
            used.append(str(name))
            if name in extension:
                extended.append(str(name))
    return used, extended


served_safely = w5.served_safely


# --- C1's prediction, shared by S2, S3 and C1: the refusal a request should get, read from the request alone --------------------

ABSENT_KEYS = {'id', 'kind', 'from', 'to', 'concept', 'from_point', 'to_point'}


def predicted(spec, hosted=False):
    """The refusal a request should get (None: answered), read from the request alone (plan 2.1, 2.4, 2.6): an absence with a key
    outside its seven (INVALID_RELATION_FIELDS), from == to (DEGENERATE_RELATION: plan 2.1 names no code for it, api.md lists
    DEGENERATE_RELATION as applying to absences as to other relations, the engine's code for any relation from a step to itself), a reserved prefix the request gates in its
    concept (RESERVED_CONCEPT_PREFIX, `prefix_gates`), more than 8 absences (2 hosted: TOO_MANY_ABSENCES), an anchor endpoint under an index window
    (INDEX_WINDOW_ABSENCE_UNSUPPORTED), a conditioned endpoint (ABSENCE_ON_CONDITIONED_STEP), an extend_max or extend_grace naming
    an absence (UNKNOWN_RELAXATION_RELATION); otherwise W5's prediction on the request with each absence read as an `after` of its
    points (W5 refuses points on any other kind, so the absence is shown to it as the kind it accepts points on)."""
    query, conditions, index = spec['query'], spec.get('conditions') or {}, spec.get('index')
    ab = absences_of(query)
    if ab:
        for r in ab:
            if set(r) - ABSENT_KEYS or 'concept' not in r:
                return 'INVALID_RELATION_FIELDS'
        for r in ab:
            if r.get('from') == r.get('to'):
                return 'DEGENERATE_RELATION'
        gates = tuple(prefix_gates(query))
        if gates and any(type(c) is str and c.startswith(gates) for r in ab for c in absence_concepts(r)):
            return 'RESERVED_CONCEPT_PREFIX'
        # a list on an absence gates W4's prefix on the steps' concepts too (W5's prediction sees no absence's list)
        if 'any-of:' in gates and any(type(c) is str and c.startswith('any-of:')
                                      for st in query['steps'] for c in flat(st['concept'])):
            return 'RESERVED_CONCEPT_PREFIX'
        if len(ab) > (HOSTED_ABSENCES if hosted else LOCAL_ABSENCES):
            return 'TOO_MANY_ABSENCES'
        if index is not None and anchor_endpoint(query):
            return 'INDEX_WINDOW_ABSENCE_UNSUPPORTED'
        ends = {x for r in ab for x in (r['from'], r['to']) if x not in ANCHORS}
        if ends & conditioned_steps(spec):
            return 'ABSENCE_ON_CONDITIONED_STEP'
        ids = {r['id'] for r in ab}
        if any(x.get('kind') in ('extend_max', 'extend_grace') and x.get('relation') in ids for x in query.get('relaxations', ())):
            return 'UNKNOWN_RELAXATION_RELATION'
    shown = copy.deepcopy(spec)
    for r in shown['query'].get('relations', []):
        if r.get('kind') == 'absent':
            r['kind'] = 'after'
            r.pop('concept', None)
            if r['from'] in ANCHORS and r['to'] in ANCHORS:
                r['from'] = next((s['id'] for s in shown['query']['steps']), r['from'])
    return w5.predicted(shown)


# --- S2 (`served`): the served answer against the engine over the reduction ---------------------------------------------------

S2_FLOORS = {'decided patient-results': 5000, 'the absence changes the result, stated': 500,
             'the absence changes the result, coded': 500, 'a mention is the only record of X in the period': 200,
             'under an index block': 200, 'partial parts that dropped an absence': 200, 'alternatives on X': 100,
             'a W5 end point on an absence': 100, 'relaxed': 100}
PARTIAL_PER_COHORT = 40
TWIN_UNTIL = 2             # the twin is run until its floors are reached this many times over (a non-vacuity count)
BINDING_CHECKS_PER_REQUEST = w4.BINDING_CHECKS_PER_REQUEST
query_micros = w5.query_micros


def reduce_w6(query, conditions):
    """S2's reduction (plan v1 5 S2, W5's carried): each end-read step (W6's reading: an `after` or an absence with an "end" point
    on it, or a duration) asks for a fresh concept carried by the events **with an end** that carry its concept (W5); each absence's
    concept (a string or W4's list) becomes a fresh concept `w6:X/<id>`, carried by every kept event that carries one of X's
    concepts through the closure (mentions left out under coded only, by kind); then W4's reduction (lists on steps, value tags).
    Returns (query, ended units, units, tags, kinds): the X units are in `units` (each carried by an event carrying one of them).
    The absences plan 2.3 drops as identities (forced empty, first-own: `live_absences`, read on the request as sent) are left out
    first: renamed to a fresh concept, a first-own absence would no longer name its step's concept, so the engine would keep it."""
    q = copy.deepcopy(query)
    keep = {r['id'] for r in live_absences(q)}
    q['relations'] = [r for r in q.get('relations', []) if r.get('kind') != 'absent' or r['id'] in keep]
    ends = ended_of(q)
    ended = {}
    for s in q['steps']:
        if s['id'] in ends:
            e = f'w5:E/{s["id"]}'
            ended[e] = set(flat(s['concept']))
            s['concept'] = e
    for k, x in enumerate(q.get('relaxations', [])):
        if x.get('kind') == 'widen_concept' and x.get('step') in ends:
            e = f'w5:E/{x["step"]}/{k}'
            ended[e] = set(flat(x['concept']))
            x['concept'] = e
    xunits = {}
    for r in absences_of(q):
        u = f'w6:X/{r["id"]}'
        xunits[u] = set(absence_concepts(r))
        r['concept'] = u
    q, units, tags, kinds = w4.reduce_request(q, conditions)
    return q, ended, {**units, **xunits}, tags, kinds


def engine_patient(snap, pid, window, rq, ended, units, tags, kinds):
    """The patient as the engine reads the reduced request: W5's reader (W4's plus the ended units on events with an end), the X
    units carried like W4's alternatives units. The X concepts are not `wanted` of a step, so an event carrying only X is kept for
    its X unit."""
    wanted = w4.wanted_of(rq)
    return w5.engine_patient(snap, pid, window, wanted, units, tags, kinds, ended)


def _time(snap, pid, eid, which, side):
    """An event's start (or end) low or high, on the store's clock, read from the evaluator's rows (None: no such bound)."""
    for row in snap.events.get(snap.idx[pid], ()):
        if row[0] == eid:
            slo, shi, elo, ehi = row[3], row[4], row[5], row[6]
            return (elo if side == 'lo' else ehi) if which == 'end' else (slo if side == 'lo' else shi)
    return None


def hull(snap, pid, window, r, ids):
    """The absence r's open period hull [lo(f), hi(t)] on the store's clock under the binding `ids` (step -> event id), read from
    the evaluator's rows (plan 2.4: "the binding's open period hull"): lo(f) is the earliest time f can take (its event's start low,
    or end low with an "end" point; START: the window's start), hi(t) the latest t can take (start high, or end high; END: the
    window's end). An ongoing end (no high) reads as the window's end. None when a bound step is unknown or the hull is empty."""
    w0, w1 = (window['start'], window['end']) if isinstance(window, dict) else window

    def at(side, extreme):
        x = r[side]
        if x == 'START':
            return w0
        if x == 'END':
            return w1
        eid = ids.get(x)
        if eid is None or not isinstance(eid, str):
            return None
        t = _time(snap, pid, eid, r.get(side + '_point', 'start'), extreme)
        return w1 if t is None and extreme == 'hi' else t
    lo, hi = at('from', 'lo'), at('to', 'hi')
    if lo is None or hi is None or lo >= hi:
        return None
    return lo, hi


def records_of_x_in(snap, pid, r, span, kinds=()):
    """The patient's records of X (through the closure) that can lie inside the open span (start low before its end, latest end
    after its start), as (event id, kind)."""
    xs = set(absence_concepts(r))
    idx = snap.idx[pid]
    out = []
    for row in snap.events.get(idx, ()):
        eid, kind, _src, slo, shi, elo, ehi = row[:7]
        if kind in kinds or not xs & snap.carried.get((idx, eid), set()):
            continue
        latest = shi if elo is None else ehi          # a point ends where it starts; an ongoing course has no latest end
        if slo < span[1] and (latest is None or latest > span[0]):
            out.append((eid, kind))
    return out


def check_part_w6(query, conditions, keep, hidden):
    """The part's sub-request as the evaluator writes it: W5's (`check_part_w5`, every relation, absences included, kept iff both
    its ends are kept or anchors; the restriction carried) with W6's end reading (an absence's "end" point end-reads its step)."""
    import d61_measure as d61
    live = set(keep) | set(hidden) | set(s for s in d61.anchor_steps(query, conditions, hidden) if s not in ended_of(query))
    ends = live | set(ANCHORS)
    sub = {key: value for key, value in query.items() if key not in ('steps', 'relations', 'relaxations', 'budget')}
    sub['steps'] = [copy.deepcopy(s) for s in query['steps'] if s['id'] in live]
    sub['relations'] = [r for r in query.get('relations', ()) if r['from'] in ends and r['to'] in ends]
    sub['relaxations'] = []
    sub['budget'] = '0'
    full, part = ended_of(query), ended_of(sub)
    for s in sub['steps']:
        if s['id'] in full and s['id'] not in part:
            s['duration'] = {'min': 0}
    if not conditions:
        return sub, None
    _, cond = d61.check_part(query, conditions, [x for x in live if x not in hidden], hidden)
    return sub, cond


def dropped_absence(query, sub):
    kept = {r['id'] for r in sub.get('relations', ())}
    return any(r['id'] not in kept for r in absences_of(query))


def partial_sample(cases):
    pool = [c for c in cases if len([s for s in c['query']['steps'] if not s['id'].startswith('@')]) >= 2 and has_absence(c['query'])
            and not w4.is_derived(c.get('conditions'))]
    pool.sort(key=lambda c: (c.get('index') is not None, hashlib.sha256(c['name'].encode()).hexdigest()))
    return {c['name'] for c in pool[:PARTIAL_PER_COHORT]}


def binding_of_served(r):
    """The binding a served result reports: its own, or the match's beside it."""
    if r.get('binding'):
        return r['binding']
    m = next((r[k] for k in MATCH_KEYS if isinstance(r.get(k), dict) and r[k].get('binding')), None)
    return m['binding'] if m else None


def served_witness_ok(cohort, rq, patient, r):
    """A served `possible` witness (minutes from birth) checked by the reference against the reduced request (every relation,
    absences included): only when the binding names every step (no hidden step left to choose)."""
    ids = w4.binding_ids(r.get('binding'))
    if not r.get('witness') or set(ids) != {s['id'] for s in rq['steps']}:
        return None
    birth = cohort.births[r['patient_id']]
    witness = {s: (None if t is None else round(birth + t * MINUTE)) for s, t in r['witness'].items()}
    return witness_ok(rq, patient, {'binding': ids, 'witness': witness})


def served_cohort(cohort, tally, fails, examples):
    """S2 on one cohort's W6 requests without derived steps: each patient's served result (not `not_comparable`, not touched by
    excluded records: S3) against `trajectory_graph.match_prepared` over the reduction, on the windows the store matched, as W4's
    and W5's S2 compare (D52d's settled comparison under a simplified index block, a differing served binding then checked by the
    reference). Every served `possible` witness is checked by the reference. With `partial: true` (a fixed sample), each examined
    patient's largest part against the evaluator's own sub-request."""
    import d61_measure as d61
    TG, REF = tg(), code('patterns.trajectory_graph_reference')
    simp = code('index_simplify')
    snap = cohort.snap
    sample = partial_sample(cohort.cases)
    for case in cohort.cases:
        if w4.is_derived(case.get('conditions')):
            tally['requests skipped: a derived step (S6)'] += 1
            continue
        spec = d61.spec_of(case)
        want = predicted(spec)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if got == 'internal':
            continue
        if answer is None:
            tally['requests refused (C1)'] += 1
            if want is None:
                fails['a request predicted answered is refused'] += 1
                examples.append([cohort.name, case['name'], 'refused', got])
            continue
        if not has_absence(spec['query']):
            tally['requests without an absence (B1\'s)'] += 1
            continue
        tally['requests compared'] += 1
        conditions = spec.get('conditions')
        coded = bool((conditions or {}).get('exclude_kinds'))
        rq, ended, units, tags, kinds = reduce_w6(query_micros(spec['query']), w4.conditions_micros(conditions))
        pq = TG.PreparedQuery(rq)
        pq_twin = TG.PreparedQuery(twin(rq))
        windows = w4.matched_windows(cohort, spec, answer)
        index = spec.get('index') is not None
        changed = index and w4.simplified(answer)
        q = spec['query']
        alt_x, endpoint_x = alternatives_on_x(q), end_point_on_absence(q)
        checked = 0
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            if r['status'] == 'not_comparable' or r.get('excluded_steps') or r.get('excluded_absences') \
                    or r.get('reason') in WINDOW_RULES or r.get('reason') == ABSENCE_REASON:
                tally['patient-results skipped: not comparable or touched by excluded records (S3)'] += 1
                continue
            patient = engine_patient(snap, pid, w, rq, ended, units, tags, kinds)
            e = TG.match_prepared(pq, patient, trusted=True)
            if changed:
                settled = lambda x: (x['status'] in DECIDED and not (x['status'] in ('none', 'relaxed') and x.get('complete') is False)
                                     and simp.NOTE not in (x.get('note') or '').split('; '))     # noqa: E731
                if not settled(r) or not settled(e):
                    tally['patient-results skipped: simplified and not settled (D52d)'] += 1
                    continue
                same = w4.key_of(r, False)[:3] == w4.key_of(e, False)[:3]
                mine, theirs = w4.binding_ids(r.get('binding')), w4.binding_ids(e.get('binding'))
                if same and mine and mine != {k: v for k, v in theirs.items() if k in mine} and checked < BINDING_CHECKS_PER_REQUEST:
                    checked += 1
                    tally['bindings checked by the reference under a simplified index block'] += 1
                    chosen = [x for x in rq.get('relaxations', []) if x['id'] in (r.get('relaxations') or ())]
                    certainty = r['status'] if r['status'] in ('exact', 'possible') else r.get('certainty')
                    if not w4.binding_completes(REF, rq, patient, chosen, mine, certainty, theirs):
                        fails['a served binding under a simplified index block is no match of the request as sent'] += 1
                        if len(examples) < 20:
                            examples.append([cohort.name, case['name'], pid, 'binding', mine, certainty])
            else:
                same = w4.key_of(r, True) == w4.key_of(e, True)
            tally['patient-results compared'] += 1
            if r['status'] in DECIDED:
                tally['decided patient-results'] += 1
                tally[f'status {r["status"]}'] += 1
                tally['under an index block'] += index
                tally['alternatives on X'] += alt_x
                tally['a W5 end point on an absence'] += endpoint_x
                tally['relaxed'] += r['status'] == 'relaxed'
                tally[f'column {w4.column_of(case)}'] += 1
                which = 'coded' if coded else 'stated'
                if tally[f'the absence changes the result, {which}'] < TWIN_UNTIL * S2_FLOORS[f'the absence changes the result, {which}']:
                    if w4.key_of(TG.match_prepared(pq_twin, patient, trusted=True), False) != w4.key_of(e, False):
                        tally[f'the absence changes the result, {which}'] += 1
                if not coded and r.get('binding') and not index:
                    ids = w4.binding_ids(r['binding'])
                    for a in absences_of(q):
                        span = hull(snap, pid, w, a, ids)
                        recs = records_of_x_in(snap, pid, a, span) if span else []
                        if recs and all(kind in code('d52_measure').KINDS for _, kind in recs):
                            tally['a mention is the only record of X in the period'] += 1
                            break
            if not same:
                fails['served differs from the engine over the reduction'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, 'served', w4.key_of(r, not changed), 'engine',
                                     w4.key_of(e, not changed)])
            held = {ev['id'] for ev in patient['events']}
            foreign = [i for i in (w4.binding_ids(binding_of_served(r)) or {}).values() if i not in held]
            if foreign:
                # a binding naming a record the reduction does not hold (coded only: a mention); a crash in the witness check before
                # (the rules reviewer's re-check of bd2a151: the page run of x_mentions_kept_coded wrote no report)
                fails['a served binding names a record the reduction does not hold'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, 'records not in the reduction', foreign])
            elif r['status'] == 'possible' and not changed:
                ok = served_witness_ok(cohort, rq, patient, r)
                if ok is not None:
                    tally['served possible witnesses checked by the reference'] += 1
                    if not ok:
                        fails['a served possible witness puts a record of X inside a period'] += 1
                        if len(examples) < 20:
                            examples.append([cohort.name, case['name'], pid, 'witness', r.get('witness')])
        if case['name'] in sample:
            served_parts(cohort, spec if not changed else w5.unindexed(spec), answer if not changed else None, tally, fails,
                         examples, case['name'] + ('' if not changed else ' [without its index block]'))


def served_parts(cohort, spec, answer, tally, fails, examples, name):
    """S2's partial check of one request: `partial: true` served; for each examined patient's largest part, the evaluator's
    sub-request (`check_part_w6`) over the reduction must be reached by the served binding with its certainty."""
    import d61_measure as d61
    REF = code('patterns.trajectory_graph_reference')
    flagged, got = served_safely(cohort, {**spec, 'partial': True}, fails, examples, name + ' [partial]')
    if flagged is None:
        if got != 'internal':
            fails['refused with partial'] += 1
            examples.append([cohort.name, name, 'refused with partial', got])
        return
    tally['requests asked with partial'] += 1
    hidden = d61.hidden_of(spec)
    windows = w4.matched_windows(cohort, spec, flagged)
    snap = cohort.snap
    for r in flagged['results']:
        largest = (r.get('partial') or {}).get('largest')
        w = windows.get(r['patient_id'])
        if not largest or w is None:
            continue
        sub, cond = check_part_w6(spec['query'], spec.get('conditions'), largest['steps'], hidden)
        if w4.is_derived(cond):
            tally['parts skipped: a derived step (S6)'] += 1
            continue
        rq, ended, units, tags, kinds = reduce_w6(query_micros(sub), w4.conditions_micros(cond))
        patient = engine_patient(snap, r['patient_id'], w, rq, ended, units, tags, kinds)
        ids = w4.binding_ids(largest.get('binding'))
        tally['parts checked'] += 1
        tally['partial parts that dropped an absence'] += dropped_absence(spec['query'], sub)
        tally['parts that kept an absence'] += has_absence(sub)
        if not w4.binding_completes(REF, rq, patient, [], ids, largest['certainty']):
            fails['a served part\'s binding is no match of its sub-request'] += 1
            if len(examples) < 20:
                examples.append([cohort.name, name, r['patient_id'], 'part', largest['steps'], ids, largest['certainty']])


def served(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples = Counter(), Counter(), []
    short = lambda: bool(floors_of(tally, S2_FLOORS)[1])     # noqa: E731
    with planted(plant_of(args, 'served')):
        used, extended = extend_while_short(names, extension, node_of(args), lambda c: served_cohort(c, tally, fails, examples), short)
    floors, floors_short = floors_of(tally, S2_FLOORS)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'skips': ['not_comparable and results touched by excluded records (S3)', 'requests with a derived step (S6)',
                        'under a simplified index block, results D52d does not settle',
                        'partial checks: parts with a derived step, and requests under a simplified index block']}
    return finish(args, 'served', report, started)


# --- S3 (`exclusions`): excluded records of X and the flag, by the evaluator's own SQL ---------------------------------------------

S3_FLOORS = {'results changed by (a)': 100, 'flagged results (b)': 100, 'unflagged results with an absence (b)': 100}
# S3's crafted pass (the coordinator, item 9: the cohorts hold no excluded record of a medicine, so `excluded_course_start_only`
# would meet nothing): the page cohort again, built in its own temporary root, its store's `excluded_records` extended by one
# row per patient and medicine below, its start range one day long and one day after birth, so before any period that starts at
# a later step: only the open-ended reading meets the period. The aimed requests (`aimed_requests`) then put each in an absence.
S3_CRAFTED_CONCEPTS = ('midazolam', 'valproate', 'levetiracetam', 'clobazam')
S3_CRAFTED_FLOOR = 30          # results changed by (a) through a crafted row
DAY_MICROS = 86_400_000_000
MATCH_KEYS = ('absence_match', 'relaxed_match', 'unverified_match')


_EXCLUDED = {}


MEDICINE_KINDS = ('medication', 'drug_class')                     # the cohort dictionary's (a cross-check only)
MEDICINE_EVENT_KINDS = ('medication_exposure', 'dispensing')     # the snapshot's event kinds of a medicine (the ruling at STOP 3)


def concept_kinds(path):
    """{concept: kind} from a cohort file's `concepts` dictionary (the generator's own kinds)."""
    data = json.loads(Path(path).read_text(encoding='utf-8'))
    return {c: (v or {}).get('kind') for c, v in (data.get('concepts') or {}).items()}


def course_concepts(snap):
    """(can-be-a-course, carried): the concepts some event carries through the closure that can be courses, and every concept some
    event carries. The coordinator's ruling at STOP 3, read from the snapshot by the evaluator: a concept can be a course when some
    event of a medicine kind (`MEDICINE_EVENT_KINDS`) carries it through the closure, or some event with an end does (W5's
    `concepts_with_ends`); and (the third clause) when no event carries it at all (`course_capable` below)."""
    capable, carried = set(), set()
    for idx, rows in snap.events.items():
        for row in rows:
            cs = snap.carried.get((idx, row[0]), set())
            carried |= cs
            if row[5] is not None or row[1] in MEDICINE_EVENT_KINDS:
                capable |= cs
    return capable, carried


def course_capable(snap, concept, sets=None):
    capable, carried = sets or course_concepts(snap)
    return concept in capable or concept not in carried


def excluded_periods(store, snap):
    """Each patient's excluded records as (closure, start_lo, start_hi, open_ended, own concept), by the evaluator's own SQL. An
    excluded record whose own concept can be a course (`course_capable`) is open-ended, its end unknown; any other keeps its start
    range (a point)."""
    key = id(store)
    if key not in _EXCLUDED:
        sets = course_concepts(snap)
        out = defaultdict(list)
        for idx, concept, slo, shi in store.query('SELECT patient_idx, concept, start_lo, start_hi FROM excluded_records'):
            closure = snap.ancestors[concept] | {concept}
            out[idx].append((closure, slo, shi, course_capable(snap, concept, sets), concept))
        _EXCLUDED[key] = (store, out)            # the store held, so that its id is not reused while cached
    return _EXCLUDED[key][1]


def kind_check(periods, kinds):
    """The cross-check the ruling keeps (reported, never a failure): each excluded record's own concept whose cohort-dictionary
    kind (a medicine kind or not) disagrees with the snapshot's reading, {concept: [dictionary kind, open-ended]}."""
    out = {}
    for rows in periods.values():
        for _, _, _, course, own in rows:
            if (kinds.get(own) in MEDICINE_KINDS) != course:
                out[own] = [kinds.get(own), course]
    return out


def excluded_meeting(periods, snap, pid, r, span):
    """(a)'s test (plan 2.4, with the ruling on S3): an excluded record in X's closure that can lie inside the open hull (lo, hi):
    an open-ended record (a concept that can carry an end) when its earliest start is before hi; a point when its start range
    meets (lo, hi)."""
    xs = set(absence_concepts(r))
    return any(xs & closure and slo < span[1] and (course or shi > span[0])
               for closure, slo, shi, course, _ in periods.get(snap.idx[pid], ()))


def recording_sources(snap, r, coded, kinds):
    """The sources that record X, by the route's own recording-source function as the evaluator reads it: stated, the
    `source_concepts` table (closed under ancestors, checked by W4's snapshot); coded only, the sources holding an event of a kept
    kind that carries X through the closure."""
    xs = absence_concepts(r)
    if coded:
        return set().union(*(snap.sources(c, kinds) for c in xs))
    return {s for s, c in snap.source_concepts if c in xs}


def unobserved(snap, pid, r, span, sources):
    """(b)'s test: no recording source of X has a coverage period meeting the hull (the coverage rule's own test, closed)."""
    for source, lo, hi in snap.coverage.get(snap.idx[pid], ()):
        if source in sources and (lo is None or lo <= span[1]) and (hi is None or hi >= span[0]):
            return False
    return True


def binding_of(result):
    """The binding a result reports, as it or beside it (plan 2.4: "a result with a binding, or a match beside")."""
    if result.get('binding'):
        return w4.binding_ids(result['binding'])
    for key in MATCH_KEYS:
        if isinstance(result.get(key), dict) and result[key].get('binding'):
            return w4.binding_ids(result[key]['binding'])
    return None


def notes_of(m):
    return set(((m or {}).get('note') or '').split('; ')) - {''}


def expected_shape(e, touched):
    """Plan 2.4's table applied by the evaluator to the engine's result over the reduction `e`, with `touched` the absences whose
    hull meets an excluded record: (status, reason, excluded absences, the key of the match beside, its binding, whether it carries
    the note)."""
    beside = lambda key, m, note: (key, m.get('certainty'), json.dumps(w4.binding_ids(m.get('binding')), sort_keys=True), note)  # noqa: E731
    if not touched or e['status'] in ('none', 'not_comparable', 'excluded'):
        key = next((k for k in MATCH_KEYS if k in e), None)
        return (e['status'], e.get('reason') if e['status'] == 'unresolved' else None, (),
                beside(key, e[key], ABSENCE_NOTE in notes_of(e[key])) if key else None)
    # every match beside a withdrawn result carries the note (plan 2.4: "the new note is appended"; the worlds checker withdraws the
    # binding's whole-source claim on it, which an `absence_match` needs as much as the others)
    t = tuple(sorted(touched))
    if e['status'] in ('exact', 'possible'):
        return ('unresolved', ABSENCE_REASON, t, beside('absence_match', {'certainty': e['status'], 'binding': e.get('binding')}, True))
    if e['status'] == 'relaxed':
        return ('unresolved', ABSENCE_REASON, t, beside('relaxed_match', e, True))
    key = 'relaxed_match' if 'relaxed_match' in e else 'unverified_match' if 'unverified_match' in e else None
    return ('unresolved', e.get('reason'), t, beside(key, e[key], True) if key else None)


def served_shape(r):
    key = next((k for k in MATCH_KEYS if k in r), None)
    m = r.get(key) if key else None
    return (r['status'], r.get('reason') if r['status'] == 'unresolved' else None, tuple(sorted(r.get('excluded_absences') or ())),
            (key, m.get('certainty'), json.dumps(w4.binding_ids(m.get('binding')), sort_keys=True), ABSENCE_NOTE in notes_of(m))
            if key else None)


AIMED_UNRESOLVED_PER_COHORT = 40   # S3: census requests that came back unresolved (order or budget), aimed at an unresolved result
AIMED_RELAXED_PER_COHORT = 10      # ... and census requests with relaxations, also asked at cut search budgets
S3_UNRESOLVED_BUDGETS = (3, 12)    # ... and, with relaxations, asked again at these search budgets
AIMED_PER_COHORT = 40       # S3: census requests with an absence re-aimed per cohort (a fixed sample, by the digest of the name)


ANCHORED_X, ANCHORED_ANCHORS = 4, 10          # S3 (a)'s widening (the coordinator, after ad62eed; w6-core's STOP 3 design)
ANCHORED_WINDOW_MINUTES = 18 * 525960         # birth to 18 years
CODED_ONLY = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}


def anchored_requests(cohort):
    """S3 (a)'s anchored requests (w6-core's STOP 3 design, `stop3_s3.py`, adopted by the coordinator to widen (a)'s margin): X each
    of the cohort's 4 excluded concepts held by the most patients, A each of its 10 event concepts (not mentions) held by the most
    patients, the shapes START..first A, last A..END and START..END, stated and coded only, on a window from birth to 18 years."""
    xs = [c for c, _ in cohort.store.query('SELECT concept, count(DISTINCT patient_idx) n FROM excluded_records GROUP BY 1 '
                                           f'ORDER BY 2 DESC, 1 LIMIT {ANCHORED_X}')]
    dead = getattr(cohort, 'crafted_uncarried', None)          # the crafted pass's concept no event carries
    xs += [dead] if dead and dead not in xs else []
    anchors = [c for c, _ in cohort.store.query(
        'SELECT ec.concept, count(DISTINCT ec.patient_idx) n FROM event_concepts ec JOIN events e USING (patient_idx, event_id) '
        f"WHERE e.kind <> 'mention' GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT {ANCHORED_ANCHORS}")]
    windows = {pid: {'start': 0, 'end': ANCHORED_WINDOW_MINUTES} for pid in sorted(cohort.births)}
    out = []
    for x in xs:
        for a in anchors:
            for shape, step, f, t in (('START..first A', {'id': 'A', 'concept': a, 'occurrence': 'first'}, 'START', 'A'),
                                      ('last A..END', {'id': 'A', 'concept': a, 'occurrence': 'last'}, 'A', 'END'),
                                      ('START..END', {'id': 'A', 'concept': a, 'occurrence': 'any'}, 'START', 'END')):
                q = {'profile': 'trajectory-graph-1.0', 'scope': 'any', 'steps': [step], 'relaxations': [], 'budget': '0',
                     'relations': [{'id': 'n', 'kind': 'absent', 'from': f, 'to': t, 'concept': x}], 'search_budget': 40000}
                for setting, conditions in (('stated findings', None), ('coded only', CODED_ONLY)):
                    out.append({'name': f'anchored: no {x}, {shape}, A = {a} | {setting}', 'setting': setting,
                                'query': copy.deepcopy(q), 'conditions': copy.deepcopy(conditions), 'windows': windows,
                                'index': None, 'index_anchor': None, 'anchor_mode': 'none', 'aimed': True, 'anchored': True})
    return out


def aimed_requests(cohort, unresolved=frozenset()):
    """S3's aimed requests (plan v1 5 S3), built from the cohort's census requests with an absence (a fixed sample by name): each
    absence's concept replaced by each concept the snapshot holds excluded records of (the page's weight, height and head
    circumference; the generated seeds' own), and, on requests without an index window, an anchor period from START to the
    request's first user step and from its last to END (the flag's periods)."""
    import d61_measure as d61
    excluded = sorted({row[0] for row in cohort.store.query('SELECT DISTINCT concept FROM excluded_records')})
    pool = [c for c in cohort.cases if has_absence(c['query']) and not w4.is_derived(c.get('conditions'))]
    pool.sort(key=lambda c: hashlib.sha256(c['name'].encode()).hexdigest())
    out = []
    for case in pool[:AIMED_PER_COHORT]:
        for concept in excluded:
            q = copy.deepcopy(case['query'])
            for r in absences_of(q):
                r['concept'] = concept
            out.append({**case, 'name': f'{case["name"]} [aimed: X = {concept}]', 'query': q, 'aimed': True})
        spec = d61.spec_of(case)
        if spec.get('index') is None:
            users = [s for s in user_steps(spec) if s not in conditioned_steps(spec)]
            x = absence_concepts(absences_of(case['query'])[0])
            for a, b, what in (('START', users[0], 'from the start'), (users[-1], 'END', 'to the end')) if users else ():
                q = copy.deepcopy(case['query'])
                q['relations'].append({'id': 'w6:aimed', 'kind': 'absent', 'from': a, 'to': b,
                                       'concept': x if len(x) > 1 else x[0]})
                out.append({**case, 'name': f'{case["name"]} [aimed: an anchor period {what}]', 'query': q, 'aimed': True})
    # aimed at an unresolved result (the rules reviewer's re-check of bd2a151, `exclusion_reason_overwritten`): the census requests
    # that came back unresolved for an uncertain order or a stopped search (`unresolved`, from this cohort's own census pass) and a
    # few with relaxations, each with an absence of each excluded concept added over its first absence's period (its own kept), those with relaxations also at S3_UNRESOLVED_BUDGETS (a stopped
    # search beside a relaxed match)
    taken = {c['name'] for c in pool[:AIMED_PER_COHORT]}
    came = [c for c in pool if c['name'] in unresolved]           # the census requests that came back unresolved, order or budget
    relaxed = [c for c in pool if c['name'] not in unresolved and c['query'].get('relaxations')]
    for case in came[:AIMED_UNRESOLVED_PER_COHORT] + relaxed[:AIMED_RELAXED_PER_COHORT]:
        for concept in excluded:
            q = copy.deepcopy(case['query'])          # its own absences kept (they make the order uncertain), one of X added
            first = absences_of(q)[0]
            q['relations'].append({'id': 'w6:aimedU', 'kind': 'absent', 'from': first['from'], 'to': first['to'], 'concept': concept,
                                   **{k: first[k] for k in ('from_point', 'to_point') if k in first}})
            out.append({**case, 'name': f'{case["name"]} [aimed at an unresolved result: X = {concept}]', 'query': q, 'aimed': True,
                        'unresolved_aim': True})
            if q.get('relaxations'):
                for budget in S3_UNRESOLVED_BUDGETS:
                    out.append({**case, 'name': f'{case["name"]} [aimed at an unresolved result: X = {concept}, search budget '
                                f'{budget}]', 'query': {**copy.deepcopy(q), 'search_budget': budget}, 'aimed': True,
                                'unresolved_aim': True})
    return out + anchored_requests(cohort)


def exclusions_cohort(cohort, tally, fails, examples, cross=None):
    """S3 on one cohort's W6 census and aimed requests without derived steps. (a) Per result: the engine over S2's reduction gives
    the result before the rule; the evaluator finds the absences whose hull (under the engine's binding, or the match beside it)
    meets an excluded record of X's closure, applies plan 2.4's table and compares the served result's shape. (b) Per result with a
    binding (or a match beside) and each absence with a known, non-empty hull: listed in `absence_unobserved` iff no recording source
    of X has coverage meeting the hull."""
    import d61_measure as d61
    TG = tg()
    snap = cohort.snap
    if cross is not None:
        for concept, v in kind_check(excluded_periods(cohort.store, snap), concept_kinds(cohort.path)).items():
            cross[f'{cohort.name} | {concept}'] = v
    came = set()            # census requests with a result unresolved for order or budget (`aimed_requests` aims them)

    def cases():
        yield from cohort.cases
        yield from aimed_requests(cohort, frozenset(came))     # built once the census pass has filled `came`
    for case in cases():
        if w4.is_derived(case.get('conditions')) or not has_absence(case['query']):
            continue
        spec = d61.spec_of(case)
        if predicted(spec) is not None:
            continue
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if answer is None:
            if got != 'internal' and predicted(spec) is None:
                fails['a request predicted answered is refused'] += 1
                examples.append([cohort.name, case['name'], 'refused', got])
            continue
        tally['requests'] += 1
        tally['aimed requests'] += bool(case.get('aimed'))
        tally['anchored requests (S3 (a) widening)'] += bool(case.get('anchored'))
        tally['requests aimed at an unresolved result'] += bool(case.get('unresolved_aim'))
        conditions = spec.get('conditions')
        coded = bool((conditions or {}).get('exclude_kinds'))
        rq, ended, units, tags, kinds = reduce_w6(query_micros(spec['query']), w4.conditions_micros(conditions))
        pq = TG.PreparedQuery(rq)
        windows = w4.matched_windows(cohort, spec, answer)
        changed = spec.get('index') is not None and w4.simplified(answer)
        ab = live_absences(spec['query'])        # the engine reads and flags only the absences it keeps (plan 2.3, 2.4)
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            # (b)
            ids = binding_of(r)
            if ids:
                listed = set(r.get('absence_unobserved') or ())
                for a in ab:
                    span = hull(snap, pid, w, a, ids)
                    if span is None:
                        tally['(b) absences skipped: hull unknown or empty'] += 1
                        if a['id'] in listed and all(x in ANCHORS or x in ids for x in (a['from'], a['to'])):
                            fails['(b) an empty hull flagged'] += 1
                        continue
                    want = unobserved(snap, pid, a, span, recording_sources(snap, a, coded, kinds))
                    tally['flagged results (b)' if want else 'unflagged results with an absence (b)'] += 1
                    if want != (a['id'] in listed):
                        fails['(b) absence_unobserved differs from the evaluator\'s'] += 1
                        if len(examples) < 20:
                            examples.append([cohort.name, case['name'], pid, a['id'], 'want flagged' if want else 'want unflagged'])
            if r['status'] == 'unresolved' and r.get('reason') in ('OCCURRENCE_ORDER_UNCERTAIN', 'SEARCH_BUDGET_EXHAUSTED') \
                    and not case.get('aimed'):
                came.add(case['name'])
            if r['status'] == 'unresolved' and r.get('reason') != ABSENCE_REASON:
                tally[f'unresolved for {r.get("reason")}, excluded absences listed: {bool(r.get("excluded_absences"))} '
                      '(reported)'] += 1
            # (a)
            if changed:
                tally['(a) results skipped: a simplified index block'] += 1
                continue
            if r.get('excluded_steps') or 'EXCLUDED_RECORDS_MAY_MAKE_EXACT' in notes_of(r) or r.get('reason') in WINDOW_RULES \
                    or r['status'] == 'not_comparable':
                tally['(a) results skipped: the steps\' rule or coverage applied'] += 1
                continue
            e = TG.match_prepared(pq, engine_patient(snap, pid, w, rq, ended, units, tags, kinds), trusted=True)
            eids = binding_of(e)
            touched = set()
            if eids:
                for a in ab:
                    span = hull(snap, pid, w, a, eids)
                    if span is not None and excluded_meeting(excluded_periods(cohort.store, snap), snap,
                                                                    pid, a, span):
                        touched.add(a['id'])
            want, have = expected_shape(e, touched), served_shape(r)
            tally['(a) results compared'] += 1
            if touched and e['status'] not in ('none', 'not_comparable', 'excluded'):
                tally['results changed by (a)'] += 1
                tally['results changed by (a), anchored requests'] += bool(case.get('anchored'))
                dead = getattr(cohort, 'crafted_uncarried', None)
                if dead and any(dead in absence_concepts(a) for a in ab if a['id'] in touched):
                    tally['results changed by (a), X carried by no event (the third course-capable clause)'] += 1
                tally[f'(a) changed, before: {e["status"]}'] += 1
            if want != have:
                fails['(a) the served result is not plan 2.4\'s shape'] += 1
                dead = getattr(cohort, 'crafted_uncarried', None)
                if dead and any(dead in absence_concepts(a) for a in ab):
                    tally['(a) not plan 2.4\'s shape, X carried by no event (reported)'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, 'want', want, 'served', have])


def craft_excluded(cohort):
    """S3's crafted pass: the cohort's `excluded_records` table, in the pass's own store (its own temporary root), extended by one row per patient and
    S3_CRAFTED_CONCEPTS concept (start range [birth + 1 day, birth + 2 days], reason `w6_crafted`), and one of a concept the
    vocabulary knows that no event carries (`dead_concept`: the third course-capable clause, STOP 6 rule review, finding 12),
    which the anchored requests then take as X (`crafted_uncarried`). Returns the rows added."""
    db = cohort.store.db
    dead = dead_concept(cohort.snap)
    cohort.crafted_uncarried = dead
    concepts = (*S3_CRAFTED_CONCEPTS, *((dead,) if dead else ()))
    rows = [(idx, 'w6_crafted', concept, cohort.births[pid] + DAY_MICROS, cohort.births[pid] + 2 * DAY_MICROS, 'w6_crafted', 1)
            for idx, pid in cohort.store.query('SELECT patient_idx, patient_id FROM patients ORDER BY patient_idx')
            if pid in cohort.births for concept in concepts]
    cols = 'patient_idx, source, concept, start_lo, start_hi, reason, n'
    db.executemany(f'INSERT INTO excluded_records ({cols}) VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
    return len(rows)


def exclusions_crafted(args, node, fails, examples):
    """S3 on the page cohort with crafted excluded medicine records (`craft_excluded`): its own tally; failures counted with the
    run's."""
    tally, uncarried = Counter(), None
    with tempfile.TemporaryDirectory(prefix='w6-crafted-') as tmp:
        for cohort in load_cohorts(['page'], node, tmp):
            try:
                tally['crafted rows'] = craft_excluded(cohort)
                uncarried = cohort.crafted_uncarried
                exclusions_cohort(cohort, tally, fails, examples)
            finally:
                cohort.close()
    tally['uncarried'] = uncarried
    return tally


def exclusions(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples, cross = Counter(), Counter(), [], {}
    short = lambda: bool(floors_of(tally, S3_FLOORS)[1])     # noqa: E731
    with planted(plant_of(args, 'exclusions')):
        used, extended = extend_while_short(names, extension, node_of(args),
                                            lambda c: exclusions_cohort(c, tally, fails, examples, cross), short)
    floors, floors_short = floors_of(tally, S3_FLOORS)
    crafted = None
    if 'page' in names:
        with planted(plant_of(args, 'exclusions')):
            crafted = exclusions_crafted(args, node_of(args), fails, examples)
        floors['crafted: results changed by (a)'] = {'got': crafted['results changed by (a)'], 'bar': S3_CRAFTED_FLOOR}
        if crafted['results changed by (a)'] < S3_CRAFTED_FLOOR:
            floors_short.append('crafted: results changed by (a)')
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'crafted': None if crafted is None else {'what': 'the page cohort with one excluded record per patient of each of '
                                                       f'{", ".join(S3_CRAFTED_CONCEPTS)} one day after birth (craft_excluded), and '
                                                       'of a concept the vocabulary knows that no event carries, the third '
                                                       'course-capable clause, taken as X by the anchored requests',
                                                       'uncarried_concept': crafted.pop('uncarried', None),
                                                       'tally': dict(sorted(crafted.items()))},
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'skips': ['requests with a derived step', '(a): results under a simplified index block, and results the steps\' '
                        'excluded-records rule or the coverage rule touched', '(b): absences whose hull is unknown (a hidden or '
                        'derived endpoint) or empty'],
              'kind_cross_check': {'what': 'excluded records\' own concepts whose cohort-dictionary kind (medication, drug_class) '
                                           'disagrees with the snapshot\'s course reading (reported, not a failure)', 'concepts': cross},
              'disclosure': 'the snapshot keeps no end for an excluded record: one whose own concept can be a course (an event of a '
                            'medicine kind or with an end carries it through the closure, or no event carries it) is read as '
                            'open-ended, any other by its start range (the coordinator\'s rulings at item 9 and STOP 3)',
              'floor_projection': 'S3 (a) with the anchored requests (the coordinator, after ad62eed): on b1f2fa6 93 changed results '
                                  'over the five development cohorts (page 27, 66 over four seeds, 71 of the 93 from anchored '
                                  'requests) project to about 520 at page + 8101-8130, against the floor of 100 (3x: 300); the '
                                  'extension seeds stay the fallback. The crafted pass (page) holds its own floor of 30'}
    return finish(args, 'exclusions', report, started)


# --- S4 (`worlds`): every world ------------------------------------------------------------------------------------------------

S4_FLOORS = {'cases': 10000, 'decided claims with an absence': 3000, 'under an index block': 500,
             'coded only, with a mention of X in the harness': 500, 'partial claims with an absence': 300,
             'a derived step elsewhere': 300, 'family O': 500}
S4_FAMILIES = ('O', 'R', 'L', 'W', 'V', 'E')         # each at full share (plan 5 D, N8)
WORLDS_MAX = 200_000          # an engine case whose patient has more worlds than this is skipped, named and counted


def s4_engine_case(rng):
    fam = rng.choice(S4_FAMILIES)
    if fam == 'E':
        q, p = _T().random_case(rng, rng.choice(('chain', 'tree', 'graph')), True)
        q, p = family_g(rng, q, p, steps_only=True)
    else:
        q, p = {'O': family_o, 'R': family_r, 'L': family_l, 'W': family_w, 'V': family_v}[fam](rng)
    small = rng.random() < (SMALL_SHARE_W if fam == 'W' else SMALL_SHARE)      # family W as S1's (STOP 6 review, finding 4)
    if small:
        q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
    return fam, small, q, p


def worlds_engine(cases, label, extended=False):
    """S4's engine cases: families O, R, L, W, V and E at full share, 15% at small budgets (family W 80%, as S1's), each result's claims checked against
    every world by `trajectory_graph_worlds.check` (an unresolved result claims nothing; a `none` must be true)."""
    W = code('patterns.trajectory_graph_worlds')
    TG = tg()
    fails, features, statuses, skipped = [], Counter(), Counter(), Counter()
    k, judged = -1, 0
    while judged < cases and k < 3 * cases:      # `cases` judged: a draw skipped for its worlds is replaced by the next
        k += 1
        fam, small, q, p = s4_engine_case(case_rng(label, 'S4', k, extended))
        horizon = W._horizon(q, p)
        if W.count_worlds(p, horizon) > WORLDS_MAX:
            skipped[f'more than {WORLDS_MAX} worlds'] += 1
            continue
        judged += 1
        try:
            result = TG.match(q, p)
        except ValueError as error:
            fails.append({'case': k, 'family': fam, 'wrong': [f'a valid request refused: {refusal_of(error)}']})
            continue
        statuses[result['status']] += 1
        features[f'family {fam}'] += 1
        features['small budget (reported)'] += small
        decided = result['status'] in ('exact', 'possible', 'relaxed') or (result['status'] == 'none' and result.get('complete', True))
        features['decided claims with an absence'] += decided
        wrong = W.check(result, q, p, horizon)
        if wrong:
            fails.append({'case': k, 'family': fam, 'small': small, 'wrong': wrong, 'query': q, 'patient': p} if len(fails) < 5
                         else {'case': k, 'family': fam, 'small': small, 'wrong': wrong})
    return fails, features, statuses, skipped


S4_DERIVED_SHARE = 0.35       # plan 5 floors' fallback, decided here: a derived step elsewhere drawn in a fixed share
# STOP 6 rule review, finding 4 (the coordinator's ruling): the anchored harness's aimed draws, after D61's and W6's own
S4_DERIVED_ON_X = 1.0       # a new Nth step inside an absence's period, its records the absence's X and no other step's (`aim_derived_on_x`)
S4_HIDDEN_SHARE = 1.0         # where c3 could apply (one hidden `first` step, plain, no user step c2 merges it into): an absence H -> Y
S4_HIDDEN_OWN = 0.8           # ... of H's own concept (c3 read as `any` binds a later K, so "no K since H" holds more often)
S4_HIDDEN_TO_ANY = True       # ... to an `any` user step where there is one
S4_CODED_ALL_SHARE = 1.0      # under coded only, a request's first absence widened to [x, y, z], so a mention of X is likelier


def with_w6_world(rng, query, conditions, hidden_steps=(), coded=False):
    """D61's tiny request (`d61_measure.worlds_base`) with W6's draws, from the same stream after D61's: with 0.95, one absence
    (two with 0.3 of those) between two of its steps (either order: family E) that carry no condition entry (a conditioned endpoint
    is refused), never an anchor (the harness always has an index window, and an anchor endpoint there is refused), of x, y, z or
    the lists [x, z] and [x, y, z]; start points only (N4: the anchored harness refuses an end point by name). Family O's shape, an
    absence of an ordered step's own concept ending or starting at it, with 0.3 when such a step exists. Then, with 0.35, a step that
    is no absence endpoint and has no condition entry gets an Nth or count entry (a derived step elsewhere: the floors' fallback).
    Then the aimed draws (finding 4): with S4_HIDDEN_SHARE, where index_simplify's c3 could apply (one hidden step, `first`, not
    derived, and no `first` user step of its concept for c2 to merge it into, P included), an absence from the hidden step H to an unconditioned user
    step, of H's own concept with S4_HIDDEN_OWN, else of x, y or z (c3 must not fire on it: `c3_with_absence`); under coded only, with S4_CODED_ALL_SHARE, the first absence's
    X widened to [x, y, z] (a mention of X kept as a record: `x_mentions_kept_coded`). Before the hidden-step draw, the Nth step
    inside an absence's period (`aim_derived_on_x`, for `derived_absence_uncoupled`). Returns the conditions (new when there
    were none)."""
    conditioned = set(((conditions or {}).get('steps') or {}))
    eligible = [s for s in query['steps'] if s['id'] not in conditioned]
    if len(eligible) < 2 or rng.random() >= 0.95:
        return conditions
    for j in range(2 if rng.random() < 0.3 else 1):
        ordered = [s for s in eligible if s.get('occurrence') in ('first', 'last')]
        if ordered and rng.random() < 0.3:
            o = rng.choice(ordered)
            other = rng.choice([s for s in eligible if s is not o])
            a, b = (other['id'], o['id']) if o['occurrence'] == 'first' else (o['id'], other['id'])
            concept = o['concept']
        else:
            x, y = rng.sample(eligible, 2)
            a, b = x['id'], y['id']
            concept = rng.choice(['x', 'y', 'z', ['x', 'z'], ['x', 'y', 'z']])
        query['relations'].append({'id': f'w6:no{j}', 'kind': 'absent', 'from': a, 'to': b, 'concept': concept})
    ends = {x for r in absences_of(query) for x in (r['from'], r['to'])} | ended_of(query)
    ends |= {r['from'] for r in query['relations'] if r['kind'] == 'during'}       # a `during` source binds an event with an end
    free = [s for s in query['steps'] if s['id'] not in ends and s['id'] not in conditioned and s['id'] != 'P'
            and s.get('occurrence', 'any') == 'any']
    if free and rng.random() < S4_DERIVED_SHARE:
        st = rng.choice(free)
        raw = ({'occurrence': {rng.choice(('nth', 'nth_last')): rng.choice((2, 3))}} if rng.random() < 0.5
               else {'count': {'at_least': rng.choice((2, 3)), 'within': {'span': rng.randint(2, 8)}}})
        if conditions is None:
            conditions = {'profile': 'execution-store-conditions-1.1', 'steps': {}}
        conditions.setdefault('steps', {})[st['id']] = raw
    conditions = aim_derived_on_x(rng, query, conditions, hidden_steps)
    hs = list(hidden_steps or ())
    now = set(((conditions or {}).get('steps') or {}))          # the derived step just drawn included
    users = [s for s in eligible if s['id'] != 'P' and s['id'] not in now]
    merges = any(s.get('concept') == hs[0]['concept'] and s.get('occurrence') == 'first' for s in query['steps']) if hs else True
    if len(hs) == 1 and hs[0]['occurrence'] == 'first' and hs[0].get('derived') is None and users and not merges \
            and rng.random() < S4_HIDDEN_SHARE:
        anys = [s for s in users if s.get('occurrence', 'any') == 'any'] if S4_HIDDEN_TO_ANY else []
        y = rng.choice(anys or users)
        query['relations'].append({'id': 'w6:noH', 'kind': 'absent', 'from': hs[0]['id'], 'to': y['id'],
                                   'concept': hs[0]['concept'] if rng.random() < S4_HIDDEN_OWN else rng.choice(['x', 'y', 'z'])})
    first = next((r for r in query['relations'] if r['kind'] == 'absent'), None)
    if coded and first is not None and rng.random() < S4_CODED_ALL_SHARE:
        first['concept'] = ['x', 'y', 'z']
    return conditions


def aim_derived_on_x(rng, query, conditions, hidden_steps=()):
    """The aimed draw for `derived_absence_uncoupled` (S4a): with S4_DERIVED_ON_X, where the request has a drawn absence (`w6:no*`,
    not family O's or the hidden step's), its hidden steps and anchor-identical step all carry one concept, x or y (`other`), and a
    step id of A-D is unused, a new `any` step N of the other of x and y (`mine`) with an Nth (or Nth-from-last, 2 or 3) entry,
    put strictly inside that absence's period (after its `from`, before its `to`, by at least 1); every other user step moved to
    `other`, an absence of family O following its ordered step, and the drawn absence given `mine`, alone or in [x, y]. The tiny
    cohort's closure puts z on every event, so only records of x alone or of y alone can be met by no other step; for a patient
    whose records of `mine` are not also `other`'s and share no variable, the Nth step's counted records are records of the
    absence's X and nothing else binds them: only the absence couples it (D32 with W6's clause), and a match needs its true Nth
    time outside the period, which its free point in the engine's model need not be. Returns the conditions."""
    by_id = {s['id']: s for s in query['steps']}

    def own(r):
        return any(by_id.get(x, {}).get('occurrence') in ('first', 'last') and r['concept'] == by_id[x]['concept']
                   for x in (r['from'], r['to']))
    drawn = [r for r in absences_of(query) if r['id'].startswith('w6:no') and r['id'] != 'w6:noH' and not own(r)]
    pinned = {h.get('concept') for h in hidden_steps or ()} | ({by_id['P']['concept']} if 'P' in by_id else set())
    other = next(iter(pinned)) if len(pinned) == 1 else 'x' if not pinned else None
    spare = [c for c in 'ABCD' if c not in by_id]
    if not drawn or other not in ('x', 'y') or not spare or rng.random() >= S4_DERIVED_ON_X:
        return conditions
    mine = 'y' if other == 'x' else 'x'
    owned = [r for r in absences_of(query) if own(r)]
    for s in query['steps']:
        if s['id'] != 'P':
            s['concept'] = other
    for r in owned:                                   # family O: the absence of its ordered step's own concept
        o = next(by_id[x] for x in (r['from'], r['to']) if by_id.get(x, {}).get('occurrence') in ('first', 'last'))
        r['concept'] = o['concept']
    target = rng.choice(drawn)
    target['concept'] = mine if rng.random() < 0.7 else ['x', 'y']
    n = spare[0]
    query['steps'].append({'id': n, 'concept': mine, 'occurrence': 'any'})
    query['relations'] += [{'id': f'w6:in{n}', 'kind': 'after', 'from': target['from'], 'to': n, 'min': 1},
                           {'id': f'w6:{n}in', 'kind': 'after', 'from': n, 'to': target['to'], 'min': 1}]
    if conditions is None:
        conditions = {'profile': 'execution-store-conditions-1.1', 'steps': {}}
    conditions.setdefault('steps', {})[n] = {'occurrence': {rng.choice(('nth', 'nth_last')): rng.choice((2, 3))}}
    return conditions


def hidden_absences(query, hidden):
    """The request's absences with one end on a hidden step (S4's aimed draw for c3)."""
    return [r for r in absences_of(query) if r['from'] in hidden or r['to'] in hidden] if query else []


@contextlib.contextmanager
def d61_for_w6():
    """D61's anchored harness (`d61_measure.worlds_snapshot`) read with W6's meaning, in this process only: its tiny request gets
    W6's draws (`with_w6_world`); a question whose request has an absence is D61's `derived_question` (N4's absence branch, start
    points only), never D52d's anchored question (which reads no absence); the claim features count W6's. These are the
    evaluator's own readings; nothing under test is patched."""
    import d61_measure as d61
    import d52_measure as d52
    from unittest import mock
    A0 = d52.anchored_question()
    D = d61.derived_question()              # built before the patches below (it builds D52d's question inside)
    real_base, real_features, real_patient = d61.worlds_base, d61.claim_features, d52.engine_patient
    current = {}

    class WithHidden(D):
        """D61's question, also reading the request's absences with one end on the hidden step (S4's aimed draw for c3): the
        truth query drops every relation naming a hidden step (the spec places those), so these are read here, by N4's own
        rule, the hidden step at its anchor in each world (`anchor`, the period's own placement) and the user step as bound.
        An absence whose user step the part dropped is dropped with it, and so is every one on a question D61 asks of one relation
        alone (`ask(keep, only)`: its truth query holds fewer relations than the set's). Without such an absence it is D61's
        question unchanged."""

        def __init__(self, query, conditions, events, all_worlds, spec, statics, mentions=frozenset(), values=None):
            super().__init__(query, conditions, events, all_worlds, spec, statics, mentions, values)
            hidden, live, full = set(self.anch.hidden), set(self.steps), current.get('query') or query
            whole = {r['id'] for r in d61.truth_query(full, self.steps, ())['relations']}
            self.h_absences = [] if {r['id'] for r in query.get('relations', ())} != whole else \
                [r for r in hidden_absences(full, hidden) if (r['from'] if r['to'] in hidden else r['to']) in live]

        def holds(self, t, chosen, lenient=False):
            if not super().holds(t, chosen, lenient):
                return False
            for r in self.h_absences:
                ends = []
                for x in (r['from'], r['to']):
                    if x in self.anch.hidden:
                        ends.append(self.anch.anchor(x, t))
                    else:
                        e = chosen.get(x) if self.occurrence[x] == 'any' else self.target(x, t)
                        ends.append(None if e is None else t[e['sv']])
                a, b = ends
                if a is None or b is None:
                    return False
                wanted = set(r['concept']) if isinstance(r['concept'], list) else {r['concept']}
                if a < b and any(wanted & set(e['concepts']) and t[e['sv']] < b and t[e['fv']] > a for e in self.events):
                    return False
            return True

    class Dispatch:
        def __new__(cls, query, chosen, events, all_worlds, spec, statics, mentions=frozenset()):
            if hidden_absences(current.get('query') or {}, {st['id'] for st in spec[2]}):
                return WithHidden(query, None, events, all_worlds, spec, statics, mentions, None)
            if has_absence(query):
                return D(query, None, events, all_worlds, spec, statics, mentions, None)
            return A0(query, chosen, events, all_worlds, spec, statics, mentions)

    def base(rng, coded, hidden_steps):
        query, conditions, anchor = real_base(rng, coded, hidden_steps)
        conditions = with_w6_world(rng, query, conditions, hidden_steps, coded)
        current['query'] = query
        return query, conditions, anchor

    def patient(p, coded, whole=False):
        current['raw'] = p
        return real_patient(p, coded, whole)

    def features(keep, query, conditions, anchors_, hsteps, coded, applied=()):
        out = real_features(keep, query, conditions, anchors_, hsteps, coded, applied)
        tq = d61.truth_query(query, keep, anchors_)
        hidden = {h['id'] if isinstance(h, dict) else h for h in hsteps}
        if any((r['from'] if r['to'] in hidden else r['to']) in keep for r in hidden_absences(query, hidden)):
            out.append('an absence on the hidden step (reported)')
            if 'c3' in applied:
                out.append('c3 applied beside an absence on the hidden step (reported)')
        if has_absence(tq):
            out.append('decided claims with an absence')
            out.append('under an index block')
            if len(keep) < len([s for s in query['steps'] if s['id'] not in anchors_]):
                out.append('partial claims with an absence')
            raws = (conditions or {}).get('steps') or {}
            if any('occurrence' in r or 'count' in r or 'unit' in r for sid, r in raws.items() if sid in keep):
                out.append('a derived step elsewhere')
            xs = {c for r in absences_of(tq) for c in absence_concepts(r)}
            raw = current.get('raw') or {}
            if coded and any(e['kind'] in d52.KINDS and xs & set(d52.closure(e['concepts'])) for e in raw.get('events', ())):
                out.append('coded only, with a mention of X in the harness')
            if any(s.get('occurrence') in ('first', 'last') and s['concept'] in xs for s in tq['steps']
                   if any(s['id'] in (r['from'], r['to']) for r in absences_of(tq))):
                out.append('family O')
        return out
    with mock.patch.object(d61, 'worlds_base', base), mock.patch.object(d61, 'claim_features', features), \
            mock.patch.object(d52, 'engine_patient', patient), mock.patch.object(d52, 'anchored_question', lambda: Dispatch), \
            mock.patch.object(d61, 'derived_question', lambda: WithHidden):
        yield


S4_C3_CASES = 20000           # the c3 pass: D52c's stress snapshots only (finding 4: about 3 c3_with_absence catches per 1,000)


def worlds_of(cases, label, quiet=True, patients=30, requests=20, extended=False, anchored_cases=None, c3_cases=None):
    """S4: the engine cases (`worlds_engine`, half the cases) and D61's anchored harness with W6's draws (`d61_for_w6`, the other
    half: index blocks, coded only, derived steps elsewhere, partial claims). Then the c3 pass (STOP 6 rule review, finding 4):
    `c3_cases` more anchored cases from D52c's stress snapshots alone (every fourth snapshot, the shapes c3 applies to: one
    hidden `first` x), where `with_w6_world` aims an absence at the hidden step; its cases are reported apart and count toward
    no floor."""
    import d61_measure as d61
    anchored_cases = cases // 2 if anchored_cases is None else anchored_cases
    efails, features, statuses, skipped = worlds_engine(cases - anchored_cases, label, extended)
    afails, claims, afeatures, atotal, k = [], Counter(), Counter(), 0, 0
    with tempfile.TemporaryDirectory(prefix='w6-worlds-') as tmp, d61_for_w6():
        while atotal < anchored_cases:
            f, s, ft, c = d61.worlds_snapshot(Path(tmp), f'{label}-S4a', k, patients, requests)
            afails += f
            claims.update(s)
            afeatures.update(ft)
            atotal += c
            k += 1
            if not quiet and k % 10 == 0:
                print(f'worlds: anchored {atotal} cases, {len(afails)} failing', file=sys.stderr, flush=True)
        c3_cases = S4_C3_CASES if c3_cases is None else c3_cases
        cfails, cfeatures, ctotal, ck, csnaps = [], Counter(), 0, 3, 0
        while ctotal < c3_cases:
            f, _, ft, c = d61.worlds_snapshot(Path(tmp), f'{label}-S4c', ck, patients, requests)
            cfails += f
            cfeatures.update(ft)
            ctotal += c
            ck += 4
            csnaps += 1
            if not quiet and csnaps % 10 == 0:
                print(f'worlds: c3 pass {ctotal} cases, {len(cfails)} failing', file=sys.stderr, flush=True)
    engine_cases = sum(statuses.values())
    for f in ('decided claims with an absence', 'family O'):
        features[f] += afeatures[f]
    for f in ('under an index block', 'coded only, with a mention of X in the harness', 'partial claims with an absence',
              'a derived step elsewhere'):
        features[f] = afeatures[f]
    features['cases'] = engine_cases + atotal
    floors, short = floors_of(features, S4_FLOORS)
    return {'label': label, 'cases': features['cases'], 'extended': extended,
            'engine': {'cases': engine_cases, 'skipped': dict(skipped), 'statuses': dict(sorted(statuses.items())),
                       'failing_cases': len(efails), 'examples': efails[:5]},
            'anchored': {'cases': atotal, 'snapshots': k, 'claims': dict(sorted(claims.items())),
                         'features': dict(sorted(afeatures.items())), 'failing_cases': len(afails), 'examples': afails[:10]},
            'c3_pass': {'cases': ctotal, 'snapshots': csnaps, 'features': dict(sorted(cfeatures.items())),
                        'failing_cases': len(cfails), 'examples': cfails[:10]},
            'features': dict(sorted(features.items())), 'floors': floors, 'floors_short': short,
            'failure_total': len(efails) + len(afails) + len(cfails),
            'skips': [f'engine cases with more than {WORLDS_MAX} worlds', 'small-budget unresolved results claim nothing',
                      'end-point absences in the anchored harness: refused there by name (N4), judged by the engine cases only']}


def worlds(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    cases = args.cases or (S4_FLOORS['cases'] * (2 if args.extend else 1) if args.ruled else 2000)
    with planted(plant_of(args, 'worlds')):
        report = worlds_of(cases, label, quiet=False, extended=args.extend)
    return finish(args, 'worlds', report, started)


# --- S5 (`metamorphic`): served, every W6 census request ------------------------------------------------------------------------

S5_FLOORS = {'(i) requests asked': 100, '(i) requests with an Nth step elsewhere': 1, '(ii) patient pairs checked': 500,
             '(iii) requests asked': 100, '(iii) patient pairs checked': 500, '(iv) requests asked': 100, '(i) coupled-path cases': 900}
SKIPPED = ('unresolved', 'not_comparable', 'excluded')


def rank_of(r):
    """S5 (ii), (iii), S6: a result's order, exact > possible > relaxed > none; among relaxed results a cheaper set before a dearer
    one, and at the same cost exact before possible (a relaxed result "better" than another reaches a cheaper set, or the same
    cost with a firmer certainty: the engine takes the cheapest set first, so a dearer exact set beside a cheaper possible one is
    no improvement; development, 4601 C005: widening X moved {node:A} 0.25 possible to {node:A, edge:0} 0.5 exact)."""
    status = r['status']
    if status != 'relaxed':
        return (RANK[status], 0, 0)
    return (RANK['relaxed'], -float(r.get('cost') or 0), 1 if r.get('certainty') == 'exact' else 0)


def dead_concept(snap):
    """A concept the vocabulary knows (the closure table names it) that no patient's event carries, or None."""
    known = set(snap.ancestors) | {a for v in snap.ancestors.values() for a in v}
    carried = set().union(*snap.carried.values()) if snap.carried else set()
    dead = sorted(c for c in known - carried if type(c) is str)
    return dead[0] if dead else None


def user_steps(spec):
    hidden = set(code('d61_measure').hidden_of(spec))
    return [s['id'] for s in spec['query']['steps'] if s['id'] not in hidden]


def with_dead_absence(spec, concept):
    """(i): the request with one more absence, of `concept`, between two of its unconditioned user steps (start points: it reads no
    end), or from START to one when it has a single such step and no index window. None when it has neither."""
    free = [s for s in user_steps(spec) if s not in conditioned_steps(spec)]
    if len(free) >= 2:
        a, b = free[0], free[1]
    elif free and spec.get('index') is None:
        a, b = 'START', free[0]
    else:
        return None
    out = copy.deepcopy(spec)
    out['query']['relations'].append({'id': 'w6:dead', 'kind': 'absent', 'from': a, 'to': b, 'concept': concept})
    return out


def widened(spec, snap):
    """(iii): each of the request's absences widened, X replaced by an ancestor X's closure names (the first, by name), or, with
    none, given an alternative: another concept the closure knows. [(what, spec)]."""
    out = []
    for r in absences_of(spec['query']):
        xs = absence_concepts(r)
        ancestors = sorted(set().union(*(snap.ancestors.get(c, set()) for c in xs)) - set(xs))
        s2 = copy.deepcopy(spec)
        r2 = next(x for x in absences_of(s2['query']) if x['id'] == r['id'])
        if ancestors:
            r2['concept'] = ancestors[0] if len(xs) == 1 else sorted(set(xs[1:]) | {ancestors[0]})
            out.append((f'{r["id"]}: X replaced by its ancestor {ancestors[0]}', s2))
            continue
        other = sorted(c for c in snap.ancestors if c not in xs and type(c) is str and ':' not in c)
        if other:
            r2['concept'] = sorted(set(xs) | {other[0]})
            out.append((f'{r["id"]}: X given the alternative {other[0]}', s2))
    return out


def with_forced_empty(spec):
    """(iv): the request with one more absence that an `after` of it forces empty in every world (from and to swapped against an
    `after` with min >= 0, same points), or None."""
    conditioned = conditioned_steps(spec)
    for o in spec['query'].get('relations', ()):
        if o.get('kind') == 'after' and o.get('min') is not None and o['min'] >= 0 and o['from'] not in ANCHORS \
                and o['to'] not in ANCHORS and not {o['from'], o['to']} & conditioned:
            out = copy.deepcopy(spec)
            r = {'id': 'w6:empty', 'kind': 'absent', 'from': o['to'], 'to': o['from']}
            if o.get('to_point'):
                r['from_point'] = o['to_point']
            if o.get('from_point'):
                r['to_point'] = o['from_point']
            r['concept'] = next(c for s in spec['query']['steps'] for c in flat(s['concept']))
            out['query']['relations'].append(r)
            if forced_empty(out['query'], r):
                return out
    return None


def pairs_by_patient(a, b):
    other = {r['patient_id']: r for r in b['results']}
    return [(r, other[r['patient_id']]) for r in a['results'] if r['patient_id'] in other]


def metamorphic_cohort(cohort, tally, fails, examples):
    """S5 on one cohort's W6 census requests (every request the store answers). (i) and (iv): the whole answer, less the two fields
    N2 names (`strip_volatile`), equal to the request's without the added absence; (ii): per patient, never better than the twin
    (every absence removed); (iii): per patient, each widened request never better than the request. `unresolved`,
    `not_comparable` and `excluded` are skipped in (ii) and (iii), and counted."""
    import d61_measure as d61
    snap = cohort.snap
    dead = dead_concept(snap)
    if dead is None:
        tally['(i) cohorts with no concept left uncarried (reported)'] += 1

    def ask(spec, what, name):
        answer, got = served_safely(cohort, spec, fails, examples, f'{name} {what}')
        if answer is None and got != 'internal':
            tally[f'{what}: refused ({got})'] += 1
        return answer

    for case in cohort.cases:
        spec = d61.spec_of(case)
        base = ask(spec, 'request', case['name'])
        if base is None:
            continue
        name = case['name']
        nth = any('occurrence' in raw for raw in ((spec.get('conditions') or {}).get('steps') or {}).values())
        if dead is not None:
            s1 = with_dead_absence(spec, dead)
            got = ask(s1, '(i)', name) if s1 else None
            if got is not None:
                tally['(i) requests asked'] += 1
                tally['(i) requests with an Nth step elsewhere'] += nth
                if strip_volatile(got) != strip_volatile(base):
                    fails['(i) an absence of a concept no patient carries changed the answer'] += 1
                    if len(examples) < 20:
                        examples.append([cohort.name, name, '(i)', _first_difference(strip_volatile(base), strip_volatile(got))])
        s4 = with_forced_empty(spec)
        got = ask(s4, '(iv)', name) if s4 else None
        if got is not None:
            tally['(iv) requests asked'] += 1
            if strip_volatile(got) != strip_volatile(base):
                fails['(iv) an absence an after forces empty changed the answer'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, name, '(iv)', _first_difference(strip_volatile(base), strip_volatile(got))])
        if not has_absence(spec['query']):
            continue
        tw = ask(spec_twin(spec), '(ii) twin', name)
        if tw is not None:
            tally['(ii) requests asked'] += 1
            for r, t in pairs_by_patient(base, tw):
                if r['status'] in SKIPPED or t['status'] in SKIPPED:
                    tally['(ii) patient pairs skipped: unresolved, not comparable or excluded'] += 1
                    continue
                tally['(ii) patient pairs checked'] += 1
                if rank_of(r) > rank_of(t):
                    fails['(ii) a result better than its twin\'s'] += 1
                    if len(examples) < 20:
                        examples.append([cohort.name, name, r['patient_id'], '(ii)', r['status'], t['status']])
        for what, s3 in widened(spec, snap):
            got = ask(s3, '(iii)', name)
            if got is None:
                continue
            tally['(iii) requests asked'] += 1
            for w_, r in pairs_by_patient(got, base):
                if r['status'] in SKIPPED or w_['status'] in SKIPPED:
                    tally['(iii) patient pairs skipped: unresolved, not comparable or excluded'] += 1
                    continue
                tally['(iii) patient pairs checked'] += 1
                if rank_of(w_) > rank_of(r):
                    fails['(iii) widening X improved a result'] += 1
                    if len(examples) < 20:
                        examples.append([cohort.name, name, r['patient_id'], '(iii)', what, w_['status'], r['status']])


def _first_difference(a, b, path=''):
    """The first path at which two JSON values differ (an example's pointer)."""
    if type(a) is not type(b):
        return path or '/'
    if isinstance(a, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return f'{path}/{k}'
            d = _first_difference(a[k], b[k], f'{path}/{k}')
            if d:
                return d
        return None
    if isinstance(a, list):
        if len(a) != len(b):
            return f'{path} (length)'
        for i, (x, y) in enumerate(zip(a, b)):
            d = _first_difference(x, y, f'{path}/{i}')
            if d:
                return d
        return None
    return None if a == b else (path or '/')


S5_COUPLED_CASES = 1000      # STOP 6 rule review, finding 5: (i) on the store's coupled path, directly


def coupled_path_cases(label, n, tally, fails, examples):
    """S5 (i) on the store's coupled path (`execution_store._coupled_match`, D32, which decides a patient without
    `match_prepared`; plan v3 N1): S1's random case (`random_case`), 30% at small budgets, half with one coupled step, and one
    absence of a concept no patient carries (`qq`) between two of its steps or a step and START or END. The result must be
    byte-identical to the twin's (the request without it), as the per-patient drop makes it. The served census reaches this path
    only for a patient with a coupled Nth step, and its absences of an uncarried concept never did on development (0 of 24
    requests changed with `dead_drop_bypassed_coupled` planted, page and 5201), so (i) is also asked here."""
    ES, TG, T = code('patterns.execution_store'), tg(), _T()
    for k in range(n):
        rng = case_rng(label, 'S5c', k)
        q, p = T.random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
        if rng.random() < 0.3:
            q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
        names = [s['id'] for s in q['steps']]
        coupled = {(): [rng.choice(names)]} if rng.random() < 0.5 else {}
        a, b = rng.sample(names + ['START', 'END'], 2)
        if a in ('START', 'END') and b in ('START', 'END'):
            a = names[0]
        qi = {**q, 'relations': q['relations'] + [{'id': 'w6:dead', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'qq'}]}
        try:
            twin = json.dumps(ES._coupled_match(TG.PreparedQuery(q), p, coupled), sort_keys=True, default=str)
            got = json.dumps(ES._coupled_match(TG.PreparedQuery(qi), p, coupled), sort_keys=True, default=str)
        except ValueError as error:
            tally[f'(i) coupled path: refused ({refusal_of(error)})'] += 1
            continue
        tally['(i) coupled-path cases'] += 1
        tally['(i) coupled-path cases with a coupled step (reported)'] += bool(coupled)
        if got != twin:
            fails['(i) coupled path: an absence of a concept no patient carries changed the result'] += 1
            if len(examples) < 20:
                examples.append(['coupled path', k, '(i)', _first_difference(json.loads(twin), json.loads(got))])


def metamorphic(args):
    started = time.perf_counter()
    label = check_label(getattr(args, 'label', None) or (RULED_LABEL if args.ruled else DEV_LABEL), args.ruled,
                        (RULED_LABEL, DEFECTS_LABEL))          # the coupled-path cases' string seeds (`case_rng`)
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples = Counter(), Counter(), []
    short = lambda: bool(floors_of(tally, S5_FLOORS)[1])     # noqa: E731
    with planted(plant_of(args, 'metamorphic')):
        used, extended = extend_while_short(names, extension, node_of(args), lambda c: metamorphic_cohort(c, tally, fails, examples),
                                            short)
        coupled_path_cases(label, S5_COUPLED_CASES, tally, fails, examples)
    floors, floors_short = floors_of(tally, S5_FLOORS)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'excluded_by_name': {'(i), (iv)': ['each result\'s absence_unobserved', 'the header\'s exclusion_rule (carried in '
                                                  'context_id, which digests the query too)', 'elapsed_ms', 'partial_ms']},
              'skips': ['(ii), (iii): unresolved, not_comparable and excluded results, in either answer']}
    return finish(args, 'metamorphic', report, started)


# --- S6 (`derived`): Option F, derived routes against the base route -------------------------------------------------------------

S6_KINDS = ('RF', 'G', 'CNT', 'NTH')
S6_FLOORS = {f'decided, the absence changes the result, beside {k}': 200 for k in S6_KINDS}


def derived_kinds(spec):
    """{step: kind} of the request's derived steps: a rise or fall (RF), a gene step (G), a count (CNT), an Nth step (NTH)."""
    out = {}
    raws = (spec.get('conditions') or {}).get('steps') or {}
    for s in spec['query']['steps']:
        raw = raws.get(s['id']) or {}
        if 'relative' in raw:
            out[s['id']] = 'RF'
        elif 'gene' in raw or any(type(c) is str and c.startswith('gene:') for c in flat(s['concept'])):
            out[s['id']] = 'G'
        elif 'count' in raw:
            out[s['id']] = 'CNT'
        elif 'occurrence' in raw:
            out[s['id']] = 'NTH'
    return out


def unrelaxed(spec):
    out = copy.deepcopy(spec)
    out['query']['relaxations'] = []
    out['query']['budget'] = '0'
    if out.get('conditions') and out['conditions'].get('relaxations'):
        del out['conditions']['relaxations']
    return out


def without_step(spec, sid):
    """The request with step `sid` removed: its relations, relaxations and condition entry with it. None when an absence names it
    (an endpoint), when its concept is one of an absence's X, or when it is the only step left."""
    q = spec['query']
    step = next(s for s in q['steps'] if s['id'] == sid)
    xs = {c for r in absences_of(q) for c in absence_concepts(r)}
    if any(sid in (r['from'], r['to']) for r in absences_of(q)) or set(flat(step['concept'])) & xs or len(q['steps']) < 2:
        return None
    out = copy.deepcopy(spec)
    oq = out['query']
    oq['steps'] = [s for s in oq['steps'] if s['id'] != sid]
    oq['relations'] = [r for r in oq.get('relations', []) if sid not in (r['from'], r['to'])]
    kept = {r['id'] for r in oq['relations']}
    oq['relaxations'] = [x for x in oq.get('relaxations', []) if x.get('step') != sid and ('relation' not in x or x['relation'] in kept)]
    if out.get('conditions'):
        c = out['conditions']
        c['steps'] = {k: v for k, v in (c.get('steps') or {}).items() if k != sid}
        if not c['steps'] and not c.get('exclude_kinds'):
            out['conditions'] = None
        elif not any(k in raw for raw in c['steps'].values() for k in ('relative', 'gene', 'count', 'occurrence')) and \
                not any(type(x) is str and x.startswith('gene:') for s in oq['steps'] for x in flat(s['concept'])):
            # no derived step left: the base route's profile (coded only keeps its own)
            if c.get('profile', '').startswith('execution-store-conditions-gene'):
                c['profile'] = 'execution-store-conditions-1.3' if c.get('exclude_kinds') else 'execution-store-conditions-1.1'
    return out


def derived_cohort(cohort, tally, fails, examples):
    """S6 on one cohort's W6 census requests with an absence and a derived step elsewhere: per derived step (not an absence's
    endpoint, its concept outside X), unrelaxed, per patient rank(request) <= rank(the request with that step removed, on its own
    route); the floors count decided patients where the absence changes the request's result (against its twin)."""
    import d61_measure as d61
    for case in cohort.cases:
        spec = d61.spec_of(case)
        if not has_absence(spec['query']):
            continue
        kinds = derived_kinds(spec)
        if not kinds:
            continue
        d = unrelaxed(spec)
        answer, got = served_safely(cohort, d, fails, examples, case['name'])
        if answer is None:
            if got != 'internal':
                tally[f'requests refused ({got})'] += 1
            continue
        tw, _ = served_safely(cohort, spec_twin(d), fails, examples, case['name'] + ' (twin)')
        twins = {r['patient_id']: r for r in (tw or {}).get('results', [])}
        for sid, kind in sorted(kinds.items()):
            b = without_step(d, sid)
            if b is None:
                tally['derived steps skipped: an endpoint, or of a concept in X'] += 1
                continue
            base, got = served_safely(cohort, b, fails, examples, case['name'] + f' (without {sid})')
            if base is None:
                if got != 'internal':
                    tally[f'base requests refused ({got})'] += 1
                continue
            tally[f'requests checked beside {kind}'] += 1
            for r, br in pairs_by_patient(answer, base):
                if r['status'] in SKIPPED or br['status'] in SKIPPED:
                    tally['patient pairs skipped: unresolved, not comparable or excluded'] += 1
                    continue
                tally['patient pairs checked'] += 1
                t = twins.get(r['patient_id'])
                if r['status'] in DECIDED and t is not None and t['status'] != r['status']:
                    tally[f'decided, the absence changes the result, beside {kind}'] += 1
                if rank_of(r) > rank_of(br):
                    fails['the derived route is better than the base route without the derived step'] += 1
                    if len(examples) < 20:
                        examples.append([cohort.name, case['name'], r['patient_id'], kind, sid, r['status'], br['status']])


def derived(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples = Counter(), Counter(), []
    short = lambda: bool(floors_of(tally, S6_FLOORS)[1])     # noqa: E731
    with planted(plant_of(args, 'derived')):
        used, extended = extend_while_short(names, extension, node_of(args), lambda c: derived_cohort(c, tally, fails, examples), short)
    floors, floors_short = floors_of(tally, S6_FLOORS)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'skips': ['derived steps that are an absence\'s endpoint or carry one of its concepts (the removal could move the '
                        'absence)', 'unresolved, not_comparable and excluded results, in either answer'],
              'floor_projection': 'development (page, 4601, 5201-5203): RF 138, G 109, CNT 41, NTH 59 (18 Nth-beside census '
                                  'definitions added) project to about 855 / 675 / 254 / 366 at page + 8101-8130 (x 31/5), against '
                                  '200 each. Conservatively (the coordinator, on bd2a151: the page counted once, the four seeds\' '
                                  'share x 7.5): page 20 / 18 / 7 / 13, seeds 118 / 91 / 34 / 46, projecting to 905 / 700 / 262 / '
                                  '358; CNT under 300, so the ruled job takes the extension 8131-8160 from the start',
              'disclosure': 'D32\'s and D36\'s check_derived on the small generated cohorts is S4\'s derived-step floor (the '
                            'anchored harness\'s derived steps beside an absence); S6 here is the base-route comparison'}
    return finish(args, 'derived', report, started)


# --- U1, U2 (`unresolved`; ruled in the census report) ---------------------------------------------------------------------------

U1_POOLED, U1_PER_REQUEST = 0.01, 0.05
U2_MARGIN = 0.05
U2_FLOORS = {'U2: decided patient-results on requests with a first or last endpoint': 300}     # U2(a)'s: not X-coupled
# U2 as amended before measuring (the coordinator, at w6-core's STOP 2): U2(a) is the plan's bar (at most 5 points over the twins,
# pooled) over the first/last requests that are not X-coupled; U2(b) is the X-coupled class (a first/last endpoint whose concept
# family holds X), per evidence setting, at most its development rate on the candidate commit + 5 points (10 at STOP 2, when the
# class ran at 12.5% and 52% on the page; the census's rates are 2.4% and 5.8%, so the coordinator narrowed it at STOP 6: rule
# review, finding 8). Those rates are fixed at STOP 7 (the freeze record holds them); until then a ruled census refuses. The
# class's twin rate is reported beside it.
U2B_MARGIN = 0.05
# Frozen at STOP 7 (2026-12-26) on the candidate commit (b1f2fa6 + item 9), development census (page, 4601, 5201-5203): coded
# 465 X-coupled requests, stated 415; uncertain findings has none (the page refuses hedged free text, FREE_TEXT_HEDGED_UNSUPPORTED:
# the coordinator's ruling, disclosed), so it is frozen without a rate and reported without a bar.
U2B_DEV_RATES = {'coded': 0.02382, 'stated': 0.05809}
U2B_MIN_REQUESTS = 10          # each barred setting's X-coupled class holds at least 10 requests (U2(b) not empty)
MODES = {'coded only': 'coded', 'stated findings': 'stated', 'uncertain findings': 'uncertain'}


def live_absences(query):
    """The absences the engine keeps (plan 2.3, as the evaluator reads it): without those an `after` forces empty, and without the
    first-own absence (from START, at the start of a plain `first` step, of that step's own concept; plain: no duration and no
    relation reading its end)."""
    relations = query.get('relations', [])
    ends_read = {r[side] for r in relations for side in ('from', 'to') if r.get(side + '_point') == 'end'}
    first_plain = {st['id']: st['concept'] for st in query.get('steps', ())
                   if st.get('occurrence') == 'first' and 'duration' not in st and st['id'] not in ends_read}
    out = []
    for r in absences_of(query):
        if forced_empty(query, r):
            continue
        if r['from'] == 'START' and r['to'] in first_plain and r.get('to_point', 'start') == 'start' \
                and sorted(flat(r['concept'])) == sorted(flat(first_plain[r['to']])):
            continue
        out.append(r)
    return out


def carried_sets(snap):
    """Every distinct set of concepts some event of the snapshot carries through the closure."""
    return {frozenset(cs) for cs in snap.carried.values()}


def x_coupled(query, carried):
    """U2's X-coupled class, split where the engine couples (`_ABSENT_COUPLES`: an ordered step whose family holds a record of X is
    coupled), read at the cohort's level: some `first` or `last` step of the request (an absence's endpoint or not) and some absence
    the engine keeps (`live_absences`) such that some event of the cohort carries both the step's concept and one of X's (a list:
    any member; both through the closure, so either direction)."""
    live = live_absences(query)
    if not live:
        return False
    xs = [set(absence_concepts(r)) for r in live]
    for st in query.get('steps', ()):
        if st.get('occurrence', 'any') not in ('first', 'last'):
            continue
        cs = set(flat(st['concept']))
        if any(cs & e and x & e for e in carried for x in xs):
            return True
    return False


_CARRIED = {}


def cohort_carried(cohort):
    if id(cohort) not in _CARRIED:
        _CARRIED[id(cohort)] = (cohort, carried_sets(cohort.snap))
    return _CARRIED[id(cohort)][1]


def x_coupled_by_endpoint(query, ancestors):
    """The class as first worded (kept to report where it and the engine's coupling disagree): a `first` or `last` absence
    endpoint's concept family holds X: X is the step's concept, a descendant of it (a record
    of X is a record of the step) or an ancestor of it (a record of the step is a record of X), through the closure."""
    steps = {s['id']: s for s in query.get('steps', ())}
    for r in absences_of(query):
        xs = set(absence_concepts(r))
        for side in ('from', 'to'):
            st = steps.get(r[side])
            if st is None or st.get('occurrence', 'any') not in ('first', 'last'):
                continue
            for c in flat(st['concept']):
                if any(x == c or c in ancestors.get(x, ()) or x in ancestors.get(c, ()) for x in xs):
                    return True
    return False


def above_hosted_caps(spec):
    return bool(w4.hosted_refusal(spec)) or len(absences_of(spec['query'])) > HOSTED_ABSENCES


def unresolved_cohort(cohort, tally, rows, fails, examples):
    """U1 and U2 on one cohort's W6 census requests with an absence inside the hosted caps, at search budget 1,000: U1 per request
    and pooled over windowed patient-results; U2 pooled over requests with a `first`/`last` absence endpoint, against the same
    requests' twins (every absence removed)."""
    import d61_measure as d61
    for case in cohort.cases:
        spec = d61.clamp_budget(d61.spec_of(case), HOSTED_SEARCH_BUDGET)
        if not has_absence(spec['query']):
            continue
        if above_hosted_caps(spec):
            tally['requests above the hosted caps (not counted)'] += 1
            continue
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if answer is None:
            continue

        def windowed_of(a):
            return [r for r in a['results'] if r['status'] != 'excluded' and (a.get('index') is None or
                    ((a['index'].get('windows') or {}).get(r['patient_id']) is not None))]
        windowed = windowed_of(answer)
        twin_memo = []

        def twin():
            if not twin_memo:
                tw, _ = served_safely(cohort, spec_twin(spec), fails, examples, case['name'] + ' (twin)')
                twin_memo.append(windowed_of(tw) if tw else [])
            return twin_memo[0]
        exhausted = [r for r in windowed if w4.budget_unresolved(r)]
        budget = len(exhausted)
        # U1 as amended before measuring (the coordinator, after w6-core's finding on 5201 C010 and C033): per request, the
        # patients exhausted here but not on the request's twin (every absence removed) -- what the absence adds, B1 holding the
        # twin's own behaviour fixed; the absolute count is reported beside it, and the pooled bar stays absolute
        on_twin = {r['patient_id'] for r in twin() if w4.budget_unresolved(r)} if exhausted else set()
        added = sum(1 for r in exhausted if r['patient_id'] not in on_twin)
        tally['U1: windowed patient-results'] += len(windowed)
        tally['U1: SEARCH_BUDGET_EXHAUSTED'] += budget
        tally['U1: SEARCH_BUDGET_EXHAUSTED, also on the twin (reported)'] += budget - added
        allowed = max(1, U1_PER_REQUEST * len(windowed))
        row = {'cohort': cohort.name, 'windowed': len(windowed), 'budget_unresolved': budget,
               'budget_unresolved_not_on_twin': added, 'allowed': allowed}
        if added > allowed:
            fails['U1: a request over max(5%, 1 patient), counting patients not also exhausted on its twin'] += 1
            examples.append([cohort.name, case['name'], added, budget, len(windowed)])
        if budget and max(added, budget) >= allowed - 0.5:
            tally['U1: requests within half a patient of the per-request allowance, absolute or beside the twin (reported)'] += 1
            row['near_the_allowance'] = True
        coupled = ordered_endpoint(spec['query']) and x_coupled(spec['query'], cohort_carried(cohort))
        if ordered_endpoint(spec['query']) and coupled != x_coupled_by_endpoint(spec['query'], cohort.snap.ancestors):
            tally['U2: requests where the class by endpoint and the engine\'s coupling disagree (reported)'] += 1
            tally['U2: disagreeing, coupled by the data only (reported)' if coupled
                  else 'U2: disagreeing, coupled by the endpoint only (reported)'] += 1
            row['class_by_endpoint_disagrees'] = 'coupled by the data only' if coupled else 'coupled by the endpoint only'
        if coupled:
            order = sum(1 for r in windowed if r['status'] == 'unresolved' and r.get('reason') == 'OCCURRENCE_ORDER_UNCERTAIN')
            mode = MODES.get(case.get('setting'), case.get('setting') or 'stated')
            tally[f'U2(b) {mode}: requests'] += 1
            tally[f'U2(b) {mode}: windowed patient-results'] += len(windowed)
            tally[f'U2(b) {mode}: OCCURRENCE_ORDER_UNCERTAIN'] += order
            twin_order = sum(1 for r in twin() if r['status'] == 'unresolved' and r.get('reason') == 'OCCURRENCE_ORDER_UNCERTAIN')
            tally[f'U2(b) {mode}: twin windowed patient-results'] += len(twin())
            tally[f'U2(b) {mode}: twin OCCURRENCE_ORDER_UNCERTAIN'] += twin_order
            row.update(x_coupled=True, mode=mode, order_uncertain=order, twin_order_uncertain=twin_order)
        elif ordered_endpoint(spec['query']):
            order = sum(1 for r in windowed if r['status'] == 'unresolved' and r.get('reason') == 'OCCURRENCE_ORDER_UNCERTAIN')
            twin_windowed = twin()
            twin_order = sum(1 for r in twin_windowed if r['status'] == 'unresolved' and r.get('reason') == 'OCCURRENCE_ORDER_UNCERTAIN')
            tally['U2: windowed patient-results'] += len(windowed)
            tally['U2: OCCURRENCE_ORDER_UNCERTAIN'] += order
            tally['U2: twin windowed patient-results'] += len(twin_windowed)
            tally['U2: twin OCCURRENCE_ORDER_UNCERTAIN'] += twin_order
            tally['U2: decided patient-results on requests with a first or last endpoint'] += sum(1 for r in windowed if r['status'] in DECIDED)
            row.update(order_uncertain=order, twin_order_uncertain=twin_order)
        rows[f'{cohort.name} | {case["name"]}'] = row


def unresolved_section(tally, rows, fails):
    rate = lambda a, b: tally[a] / tally[b] if tally[b] else 0     # noqa: E731
    u1 = rate('U1: SEARCH_BUDGET_EXHAUSTED', 'U1: windowed patient-results')
    u2 = rate('U2: OCCURRENCE_ORDER_UNCERTAIN', 'U2: windowed patient-results')
    u2_twin = rate('U2: twin OCCURRENCE_ORDER_UNCERTAIN', 'U2: twin windowed patient-results')
    if u1 > U1_POOLED:
        fails['U1: pooled SEARCH_BUDGET_EXHAUSTED over 1%'] += 1
    if u2 > u2_twin + U2_MARGIN:
        fails['U2(a): pooled OCCURRENCE_ORDER_UNCERTAIN more than 5 points above the twins\' (not X-coupled)'] += 1
    u2b = {}
    # the floor of 10 X-coupled requests applies to each setting with a bar: once frozen, the settings U2B_DEV_RATES holds (a setting
    # that cannot reach 10 is frozen without a rate, reported without a bar); before, all three
    barred = tuple(U2B_DEV_RATES) if U2B_DEV_RATES is not None else tuple(MODES.values())
    for mode in sorted({k.split(':')[0][len('U2(b) '):] for k in tally if k.startswith('U2(b) ')} | set(MODES.values())):
        got = rate(f'U2(b) {mode}: OCCURRENCE_ORDER_UNCERTAIN', f'U2(b) {mode}: windowed patient-results')
        dev = (U2B_DEV_RATES or {}).get(mode)
        u2b[mode] = {'requests': tally[f'U2(b) {mode}: requests'], 'rate': round(got, 5), 'development_rate': dev,
                     'bar': None if dev is None else round(dev + U2B_MARGIN, 5),
                     'twin_rate': round(rate(f'U2(b) {mode}: twin OCCURRENCE_ORDER_UNCERTAIN',
                                             f'U2(b) {mode}: twin windowed patient-results'), 5)}
        if dev is not None and got > dev + U2B_MARGIN:
            fails[f'U2(b) {mode}: the X-coupled rate more than 5 points above its development rate'] += 1
        if mode in barred and tally[f'U2(b) {mode}: requests'] < U2B_MIN_REQUESTS:
            fails[f'U2(b) {mode}: fewer than {U2B_MIN_REQUESTS} X-coupled requests'] += 1
    floors, short = floors_of(tally, U2_FLOORS)
    return {'search_budget': HOSTED_SEARCH_BUDGET, 'u1_pooled_rate': round(u1, 5), 'u2_pooled_rate': round(u2, 5),
            'u2_twin_pooled_rate': round(u2_twin, 5), 'u2b': u2b, 'u2b_frozen': U2B_DEV_RATES is not None,
            'u1_near_the_allowance': sorted([n, r['budget_unresolved_not_on_twin'], r['budget_unresolved'], round(r['allowed'], 2)]
                                            for n, r in rows.items() if r.get('near_the_allowance')),
            'bars': {'U1_pooled': U1_POOLED, 'U1_per_request': 'max(5%, 1 patient), counting the patients not also exhausted on '
                                                                 'the request\'s twin (absolute counts reported)',
                     'U2(a)': 'the twins\' rate + 5 points, pooled, first/last requests not X-coupled',
                     'U2(b)': 'per setting, the X-coupled class\'s development rate (STOP 7) + 5 points'},
            'floors': floors, 'floors_short': short, 'requests': rows,
            'skips': ['requests above the hosted caps', 'refused requests (C1)']}


def unresolved(args):
    """U1 and U2 alone (development and `defects`). The ruled U1 and U2 are in the census report (`/unresolved`)."""
    started = time.perf_counter()
    if args.ruled and not getattr(args, '_nowrite', False):
        raise SystemExit('unresolved: the ruled U1 and U2 are in the census report (`census --ruled`)')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, rows, fails, examples = Counter(), {}, Counter(), []
    with planted(plant_of(args, 'unresolved')):
        used, _ = extend_while_short(names, [], node_of(args), lambda c: unresolved_cohort(c, tally, rows, fails, examples),
                                     lambda: False)
    section = unresolved_section(tally, rows, fails)
    report = {'cohorts': used, 'tally': dict(sorted(tally.items())), **section, 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:20]}
    report['floors_short'] = section['floors_short']
    return finish(args, 'unresolved', report, started)


# --- U3 (`stress`): record-dense patients, engine, per cell against its Clopper-Pearson bar ------------------------------------

STRESS_NS = (10, 40, 160, 640)
STRESS_PER = 200
STRESS_BUDGETS = (1000, 40000)
U3_CONFIDENCE, U3_ALPHA = w5.U3_CONFIDENCE, w5.U3_ALPHA
U3_EXHAUSTED_SHARE = 0.9      # plan 5 U3: a cell whose development exhaustion rate is 90% or more is reported, not barred
# U3's development counts per cell (label w6-stress-dev, 200 patients, the final code), fixed at STOP 2 and frozen in the freeze
# record before any ruled run: {'<shape> | n=<n> | budget <b>': count}. Without them `stress --ruled` refuses to rule.
# Frozen at STOP 7 (2026-12-26) on the candidate commit (b1f2fa6 + item 9), label w6-stress-dev, 200 patients per cell:
U3_DEV_COUNTS = {
    'one absence | n=10 | budget 1000': 0,
    'one absence | n=10 | budget 40000': 0,
    'two absences | n=10 | budget 1000': 0,
    'two absences | n=10 | budget 40000': 0,
    'a first endpoint coupled to X | n=10 | budget 1000': 0,
    'a first endpoint coupled to X | n=10 | budget 40000': 0,
    'linked records | n=10 | budget 1000': 0,
    'linked records | n=10 | budget 40000': 0,
    'a W5 end point | n=10 | budget 1000': 0,
    'a W5 end point | n=10 | budget 40000': 0,
    'an alternatives list | n=10 | budget 1000': 0,
    'an alternatives list | n=10 | budget 40000': 0,
    'one absence | n=40 | budget 1000': 0,
    'one absence | n=40 | budget 40000': 0,
    'two absences | n=40 | budget 1000': 0,
    'two absences | n=40 | budget 40000': 0,
    'a first endpoint coupled to X | n=40 | budget 1000': 0,
    'a first endpoint coupled to X | n=40 | budget 40000': 0,
    'linked records | n=40 | budget 1000': 0,
    'linked records | n=40 | budget 40000': 0,
    'a W5 end point | n=40 | budget 1000': 0,
    'a W5 end point | n=40 | budget 40000': 0,
    'an alternatives list | n=40 | budget 1000': 0,
    'an alternatives list | n=40 | budget 40000': 0,
    'one absence | n=160 | budget 1000': 0,
    'one absence | n=160 | budget 40000': 0,
    'two absences | n=160 | budget 1000': 0,
    'two absences | n=160 | budget 40000': 0,
    'a first endpoint coupled to X | n=160 | budget 1000': 0,
    'a first endpoint coupled to X | n=160 | budget 40000': 0,
    'linked records | n=160 | budget 1000': 0,
    'linked records | n=160 | budget 40000': 0,
    'a W5 end point | n=160 | budget 1000': 0,
    'a W5 end point | n=160 | budget 40000': 0,
    'an alternatives list | n=160 | budget 1000': 0,
    'an alternatives list | n=160 | budget 40000': 0,
    'one absence | n=640 | budget 1000': 0,
    'one absence | n=640 | budget 40000': 0,
    'two absences | n=640 | budget 1000': 0,
    'two absences | n=640 | budget 40000': 0,
    'a first endpoint coupled to X | n=640 | budget 1000': 0,
    'a first endpoint coupled to X | n=640 | budget 40000': 0,
    'linked records | n=640 | budget 1000': 31,
    'linked records | n=640 | budget 40000': 0,
    'a W5 end point | n=640 | budget 1000': 0,
    'a W5 end point | n=640 | budget 40000': 0,
    'an alternatives list | n=640 | budget 1000': 0,
    'an alternatives list | n=640 | budget 40000': 0,
}
binomial_tail, clopper_pearson_upper, cell_bar = w5.binomial_tail, w5.clopper_pearson_upper, w5.cell_bar
_A, _S = w5._A, w5._S


def _N(rid, a, b, concept, **k):
    return {'id': rid, 'kind': 'absent', 'from': a, 'to': b, 'concept': concept, **k}


def stress_patient(rng, n, pid, linked=False):
    """A record-dense patient (plan 5 U3): n records of X (`rash`, every other one also `itch`; 30% courses, a third of those
    ongoing; uncertain ranges), 10 drug courses (`drug`, `med`; 30% ongoing) and 10 seizure points over ten years. With `linked`,
    the records of X come in pairs joined end-to-start by one shared variable (B2's staircase)."""
    ev = []
    for i in range(10):
        s, w = rng.randint(0, 3000), rng.choice([0, 0, 1, 7])
        e = {'id': f'a{i}', 'concepts': ['drug', 'med'], 'start': [s, s + w]}
        if rng.random() < 0.3:
            e['end'] = [s + w, None]
        else:
            f = s + w + rng.randint(5, 400)
            e['end'] = [f, f + rng.choice([0, 3, 30])]
        ev.append(e)
    for i in range(10):
        s = rng.randint(0, 3400)
        ev.append({'id': f's{i}', 'concepts': ['seizure'], 'start': [s, s + rng.choice([0, 0, 2])]})
    i = 0
    while i < n:
        concepts = ['rash', 'itch'] if i % 2 else ['rash']
        s = rng.randint(0, 3500)
        if linked and i + 1 < n:
            ev.append({'id': f'x{i}', 'concepts': concepts, 'start': [s, s], 'end': [s + 1, s + 40], 'end_var': f'u{i}'})
            ev.append({'id': f'x{i + 1}', 'concepts': ['rash', 'itch'], 'start': [s + 1, s + 40], 'start_var': f'u{i}',
                       'end': [s + 41, s + 80]})
            i += 2
            continue
        w = rng.choice([0, 0, 2, 10])
        e = {'id': f'x{i}', 'concepts': concepts, 'start': [s, s + w]}
        if rng.random() < 0.3:
            e['end'] = [s + w, None] if rng.random() < 0.33 else [s + w + 1, s + w + rng.randint(2, 60)]
        ev.append(e)
        i += 1
    return {'patient_id': pid, 'window': {'start': 0, 'end': 3650}, 'events': ev}


# The six absence shapes of plan v1 5 U3 (all barred): (steps, relations, linked records).
STRESS_SHAPES = {
    'one absence': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', 'rash')], False),
    'two absences': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', 'rash'),
                                                             _N('no2', 'START', 'A', 'itch')], False),
    'a first endpoint coupled to X': ([_S('A', 'drug', 'first'), _S('B', 'seizure')],
                                      [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', 'med')], False),
    'linked records': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', 'rash')], True),
    'a W5 end point': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', 'rash', from_point='end')],
                       False),
    'an alternatives list': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0), _N('no', 'A', 'B', ['itch', 'rash'])],
                             False),
}


def stress_of(label, dev_counts=None, per=STRESS_PER):
    """Each cell (shape, n, budget): budget-unresolved count among `per` patients drawn from `label`'s stream
    (`random.Random(f'{label}-{n}-{k}')`, linked shapes `-linked`), ms per patient; a cell fails at its bar from `dev_counts`, except
    a cell whose development count is 90% of the patients or more (reported and disclosed, never barred)."""
    TG = tg()
    cells, failing = {}, []
    for n in STRESS_NS:
        plain = [stress_patient(random.Random(f'{label}-{n}-{k}'), n, f'P{k}') for k in range(per)]
        linked = [stress_patient(random.Random(f'{label}-{n}-{k}-linked'), n, f'P{k}', linked=True) for k in range(per)]
        for name, (steps, relations, is_linked) in STRESS_SHAPES.items():
            patients = linked if is_linked else plain
            for budget in STRESS_BUDGETS:
                pq = TG.PreparedQuery({'profile': TG.PROFILE_ID, 'steps': copy.deepcopy(steps), 'relations': copy.deepcopy(relations),
                                       'search_budget': budget})
                t0 = time.perf_counter()
                results = [TG.match_prepared(pq, p) for p in patients]
                dt = time.perf_counter() - t0
                key = f'{name} | n={n} | budget {budget}'
                count = sum(1 for r in results if w4.budget_unresolved(r))
                row = {'budget_unresolved': count, 'patients': per,
                       'statuses': dict(sorted(Counter(r['status'] if r['status'] != 'unresolved' else 'unresolved:' + r.get('reason', '')
                                                       for r in results).items())),
                       'ms_per_patient': round(1000 * dt / per, 2)}
                if dev_counts is not None:
                    x = dev_counts[key]
                    row['dev_count'] = x
                    if x >= U3_EXHAUSTED_SHARE * per:
                        row['barred'] = False
                        row['disclosed'] = 'development exhaustion of 90% or more: its bar could not fail (plan 5 U3)'
                    else:
                        p_u, b = cell_bar(x, per)
                        row.update(barred=True, p_u=round(p_u, 5), fails_at=b, passes=count < b)
                        if count >= b:
                            failing.append(key)
                cells[key] = row
    return cells, failing


def stress(args):
    started = time.perf_counter()
    label = args.label or (STRESS_LABEL if args.ruled else DEV_STRESS_LABEL)
    check_label(label, args.ruled, (STRESS_LABEL, DEFECTS_LABEL))
    dev = getattr(args, '_dev_counts', None) or U3_DEV_COUNTS
    if args.ruled and U3_DEV_COUNTS is None and not getattr(args, '_nowrite', False):
        raise SystemExit('stress: U3_DEV_COUNTS is not frozen (STOP 2 fixes it, the freeze record holds it): no ruled run without it')
    with planted(plant_of(args, 'stress')):
        cells, failing = stress_of(label, dev, args.per or STRESS_PER)
    report = {'label': label, 'per_cell': args.per or STRESS_PER, 'ns': list(STRESS_NS), 'budgets': list(STRESS_BUDGETS),
              'cells': cells, 'barred_cells': sum(1 for v in cells.values() if v.get('barred')),
              'disclosed_cells': sorted(k for k, v in cells.items() if v.get('disclosed')), 'failing_cells': failing,
              'failure_total': len(failing),
              'bar_rule': 'p_u = one-sided 95% Clopper-Pearson upper bound of the development count; a cell fails at the least b with '
                          'P(Binomial(200, p_u) >= b) <= 0.001; a cell with a development count of 90% or more is not barred'}
    if dev is None:
        report['development_bars'] = {k: dict(zip(('p_u', 'fails_at'), (round(cell_bar(v['budget_unresolved'])[0], 5),
                                                                       cell_bar(v['budget_unresolved'])[1])))
                                      for k, v in cells.items() if v['budget_unresolved'] < U3_EXHAUSTED_SHARE * STRESS_PER}
        report['note'] = 'U3_DEV_COUNTS not frozen: the counts here are what STOP 2 would freeze; no cell is barred'
    return finish(args, 'stress', report, started)


# --- B1 (`unchanged`): every request without an absence against the merge base -------------------------------------------------

def b1_split(items):
    """Assumption 8's split, as the evaluator reads it (`has_absence`): B1 compares the requests without an absence; one with an
    absence is left out, counted and a failure (B1's request sets are W5's and earlier, written before W6, so none should)."""
    kept, with_absence = [], []
    for name, served, cases in items:
        kept.append((name, served, [c for c in cases if not has_absence(c['query'])]))
        with_absence += [[name, c['name']] for c in cases if has_absence(c['query'])]
    return kept, with_absence


def unchanged(args):
    """B1 (plan 5, as v1): D61's rule 1 (W4's amended digest) on the page census, the templates, W4's alternatives census and W5's
    end-point census (`w5_requests.cjs`), `partial` off and on, at each request's own search budget and at the hosted 1,000, on the
    page cohort and each seed, against the merge base's answers (a child importing the merge base's code). The split is assumption
    8's predicate (`b1_split`). `defects` runs it reduced (`_reduced`: the page census, own budget)."""
    import d61_measure as d61
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    reduced = getattr(args, '_reduced', False)
    if reduced:
        names = ['page']
    node = node_of(args)
    with planted(plant_of(args, 'unchanged')), tempfile.TemporaryDirectory(prefix='w6-unchanged-') as tmp, \
            contextlib.ExitStack() as stack:
        if args.base:
            base_root, base = Path(args.base), 'given'
        else:
            base, why = d61.merge_base()
            if base is None:
                raise SystemExit(f'unchanged: {why}')
            base_root = stack.enter_context(d61.base_checkout(base))
        census = d61.Cohorts(names, node, 'census', Path(tmp) / 'census')
        templates = d61.Cohorts(['page'], node, 'templates', Path(tmp) / 'templates') if 'page' in names and not reduced else None
        try:
            items = census.items + ([('page templates', served, cases) for _, served, cases in templates.items] if templates else [])
            if not reduced:
                for name, served, _ in census.items:      # W4's and W5's censuses, on the cohort's own served store
                    path = served.store.cohort_path
                    items.append((f'{name} w4 alternatives', served, w4.alternatives_requests(path, node, 'census')['cases']))
                    items.append((f'{name} w5 end points', served, w5.requests_of(path, node, 'census')['cases']))
            items, with_absence = b1_split(items)
            report = {'cohorts': [str(n) for n in names], 'base': {'commit': base, 'root': str(base_root)},
                      'requests_by_set': {name: len(cases) for name, _, cases in items},
                      'split': {'predicate': 'assumption 8 (the evaluator\'s has_absence)', 'with_an_absence': with_absence[:20],
                                'with_an_absence_count': len(with_absence)}}
            paths = {name: str(served.store.cohort_path) for name, served, _ in items}
            total = 0
            budgets = (('own_budget', None),) if reduced else (('own_budget', None), ('hosted_budget', HOSTED_SEARCH_BUDGET))
            from unittest import mock
            real_anchor = d61.anchor_steps

            def anchor_steps(query, conditions, hidden):
                steps = [{**st, 'concept': tuple(st['concept'])} if type(st['concept']) is list else st for st in query['steps']]
                return real_anchor({**query, 'steps': steps}, conditions, hidden)
            for key, budget in budgets:
                digests = d61.base_digests(base_root, {name: cases for name, _, cases in items}, paths, budget)
                with mock.patch.object(d61, 'anchor_steps', anchor_steps):
                    report[key] = d61.unchanged_of(items, digests, budget)
                total += report[key]['failure_total']
        finally:
            census.close()
            if templates:
                templates.close()
    report['failure_total'] = total + len(with_absence)
    report['failures'] = {k: report[k]['failures'] for k, _ in budgets}
    report['skips'] = [] if not reduced else ['reduced (defects): the page census only, own budget']
    return finish(args, 'unchanged', report, started)


# --- C1, C2 (`census`): the W6 census through the page's translator; page parity; U1 and U2 ---------------------------------------

REFUSAL_BY = {'ABSENCE_ON_CONDITIONED_STEP': 'store', 'INDEX_WINDOW_ABSENCE_UNSUPPORTED': 'server', 'TOO_MANY_ABSENCES': 'server',
              'INVALID_RELATION_FIELDS': 'store', 'DEGENERATE_RELATION': 'store', 'RESERVED_CONCEPT_PREFIX': 'store', 'UNKNOWN_RELAXATION_RELATION': 'store'}
# The `by` of a refusal asked on the local route where it differs from the hosted one (coordinator's ruling on item 9): above 8
# absences the engine's own `validate_query` refuses (MAX_ABSENCES), a bare TrajectoryError the store route wraps as StoreRefused
# (store_trajectory.py:446): `by` 'store' (the coordinator's reading; census confirms it against the real engine after the rebase).
# A None value would mean not yet read: a hand-made request of that code then fails by name.
LOCAL_REFUSAL_BY = {'TOO_MANY_ABSENCES': 'store'}
GRID_COLUMNS = ('B', 'RF', 'C', 'G', 'GC', 'CNT', 'PT', 'IX', 'BR')
_ON = 'R:ABSENCE_ON_CONDITIONED_STEP@'
GRID_CELLS = {'B': ('A', _ON + 'condition-on-endpoint'), 'RF': ('A', _ON + 'condition-on-endpoint'),
              'C': ('A', _ON + 'condition-on-endpoint'), 'G': ('A', _ON + 'gene-endpoint'), 'GC': ('A', _ON + 'gene-endpoint'),
              'CNT': ('A', _ON + 'count-endpoint'), 'PT': ('A',),
              'IX': ('A@step-endpoints', 'R:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint'),
              'BR': ('A', 'NO:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint-under-index', 'NO@conditioned-endpoint')}
GRID_ROW = 'Q25'
TEMPLATES_W6 = ('sequence', 'tree', 'graph', 'frequency')     # `w6_requests.cjs` names them '<t> template with an absence | ...'
DEPENDENCE_ENOUGH = 3
PAGE_INDEX_REFUSAL = 'INDEX_WINDOW_ABSENCE_UNSUPPORTED'      # the page's own `analyse` error, by name (C2's B3 case, C1's BR NO)
EXPOSURE = 'valproate'
C2_TESTS = ('test_store_parity.cjs', 'test_engine_parity.cjs', 'test_query_surface.cjs', 'test_absence_page.cjs',
            'test_relation_kinds.cjs')
# The pin of the page's relation-kind sites reviews text, not behaviour: a page plant rewrites page lines, so under one it is not
# run (a catch must be a behaviour test's).
C2_TEXT_ONLY = ('test_relation_kinds.cjs',)


def w6_spec(windows, steps, relations=(), conditions=None, index=None, profile=None):
    return w5.w5_spec(windows, steps, relations, conditions, index, profile)


def handmade(base, gene=True):
    """One request per refusal code on each route it applies to (Q25's R cells and the request-form refusals), on a census case's
    windows: (name, (row, column, verdict) or None, spec, code)."""
    windows = base['windows']
    gene_cond = {'gene': dict(code('patterns.store_conditions_gene').GENE_SPEC)} if gene else None
    no = lambda a, b, **k: {'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'status_epilepticus', **k}  # noqa: E731
    two = lambda: [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}]     # noqa: E731
    order = {'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0}
    out = []
    for col in ('B', 'RF', 'C'):
        s = w6_spec(windows, two(), [order, no('M', 'A')], {'M': {'unit': 'kg', 'ge': '15'}}, profile=w4.PROFILE_OF[col])
        if col == 'C':
            s['conditions']['exclude_kinds'] = ['mention']
        out.append((f'Q25 {col}: a condition on an endpoint', (GRID_ROW, col, _ON + 'condition-on-endpoint'), s,
                    'ABSENCE_ON_CONDITIONED_STEP'))
    for col in ('G', 'GC') if gene else ():
        steps = two() + [dict(w4.GENE_STEP)]
        s = w6_spec(windows, steps, [order, no('G', 'A')], {'G': gene_cond}, profile=w4.PROFILE_OF[col])
        if col == 'GC':
            s['conditions']['exclude_kinds'] = ['mention']
        out.append((f'Q25 {col}: the gene step an endpoint', (GRID_ROW, col, _ON + 'gene-endpoint'), s, 'ABSENCE_ON_CONDITIONED_STEP'))
    out.append(('Q25 CNT: a count on an endpoint', (GRID_ROW, 'CNT', _ON + 'count-endpoint'),
                w6_spec(windows, two(), [order, no('M', 'A')], {'M': {'count': {'at_least': 2, 'within': 'window'}}},
                        profile=w4.PROFILE_OF['B']), 'ABSENCE_ON_CONDITIONED_STEP'))
    steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'H', 'concept': EXPOSURE, 'occurrence': 'first'}]
    out.append(('Q25 IX: an anchor endpoint under an index window', (GRID_ROW, 'IX', 'R:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint'),
                w6_spec(windows, steps, [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'A', 'min': 0}, no('START', 'A')],
                        index={'rule': 'index_anchor_v1', 'start': {'step': 'H', 'offset': 0}, 'end': {'step': 'H', 'offset': 525960}}),
                'INDEX_WINDOW_ABSENCE_UNSUPPORTED'))
    out += [
        ('an absence with a min', None, w6_spec(windows, two(), [order, no('M', 'A', min=0)]), 'INVALID_RELATION_FIELDS'),
        ('an absence from a step to itself', None, w6_spec(windows, two(), [order, no('A', 'A')]), 'DEGENERATE_RELATION'),
        ('an absence of a reserved any-of: concept, in a request with a list', None,
         w6_spec(windows, two(), [order, {**no('M', 'A'), 'concept': ['any-of:seizure', 'status_epilepticus']}]),
         'RESERVED_CONCEPT_PREFIX'),
        ('an absence of a reserved with-end: concept, in a request that reads an end', None,
         w6_spec(windows, two(), [{**order, 'from_point': 'end'}, {**no('M', 'A'), 'concept': 'with-end:seizure'}]),
         'RESERVED_CONCEPT_PREFIX'),
        ('nine absences', None, w6_spec(windows, two(), [order] + [{**no('M', 'A'), 'id': f'no{i}'} for i in range(LOCAL_ABSENCES + 1)]),
         'TOO_MANY_ABSENCES'),
    ]
    s = w6_spec(windows, two(), [order, no('M', 'A')])
    s['query']['relaxations'] = [{'id': 'x', 'kind': 'extend_max', 'relation': 'no', 'max': 10, 'cost': '0.25'}]
    out.append(('an extend_max naming an absence', None, s, 'UNKNOWN_RELAXATION_RELATION'))
    return out


def m1_refusals(windows):
    """M1: one request per new refusal the hosted image must give, {code: (body, code, by)}, and the hosted cap: three absences
    refused TOO_MANY_ABSENCES (plan 5 M1)."""
    out = {}
    for name, cell, spec, want in handmade({'windows': windows}, gene=False):
        if want in out or want in ('TOO_MANY_ABSENCES',):
            continue
        out[want] = (spec, want, REFUSAL_BY[want])
    base = handmade({'windows': windows}, gene=False)[0][2]
    three = w6_spec(windows, copy.deepcopy(base['query']['steps']), [base['query']['relations'][0]] +
                    [{'id': f'no{i}', 'kind': 'absent', 'from': 'M', 'to': 'A', 'concept': 'status_epilepticus'} for i in range(3)])
    out['TOO_MANY_ABSENCES'] = (three, 'TOO_MANY_ABSENCES', 'server')
    return out


PAGE_PRELOAD = r"""
// w6_measure: a planted page (C2): the page's source rewritten as it is read (W5's method). Writes MARKER once every swap applied,
// so that a swap no longer matching is a crash of the plant (not caught), never a catch by an error.
const fs = require('fs');
const read = fs.readFileSync;
const swaps = SWAPS;
const done = new Set();
fs.readFileSync = function (file, ...rest) {
  const out = read.call(this, file, ...rest);
  if (typeof file !== 'string' || typeof out !== 'string') return out;
  let text = out;
  swaps.forEach(([suffix, a, b], i) => {
    if (!file.endsWith(suffix)) return;
    if (!text.includes(a)) throw new Error('w6 page plant: ' + suffix + ' no longer holds ' + JSON.stringify(a));
    text = text.split(a).join(b);
    done.add(i);
  });
  if (done.size === swaps.length && process.env.W6_PLANT_MARKER) fs.writeFileSync(process.env.W6_PLANT_MARKER, String(done.size));
  return text;
};
"""
node_test = w5.node_test


def census_cohort(cohort, st, validator):
    """C1 on one cohort (`st`: the run's tallies), and U1 and U2 on its requests."""
    import d61_measure as d61
    tally, fails, examples, cells, dependence = st['tally'], st['fails'], st['examples'], st['cells'], st['dependence']
    tally['requests sent twice, asked once'] += getattr(cohort, 'duplicates', 0)
    for name, why in cohort.refusals.items():
        tally[f'refused by the page translator, by name ({why})'] += 1
    for name, errors in (cohort.rejected or {}).items():
        tally['refused by the page\'s analyse (never translated)'] += 1
        if any(PAGE_INDEX_REFUSAL in str(e) for e in (errors or ())):
            st['page_index_refusals'] += 1
    for case in cohort.cases:
        spec = d61.spec_of(case)
        query = spec['query']
        tally['requests (distinct)'] += 1
        for body in (spec, {**spec, 'partial': True}):
            error = next(iter(validator.iter_errors(body)), None)
            if error is not None:
                fails[f'a body does not fit the {SCHEMA_VERSION} schema'] += 1
                examples.append([cohort.name, case['name'], 'schema', error.message[:160]])
                break
        if above_hosted_caps(spec):
            tally['above the hosted caps (asked locally)'] += 1
        want = predicted(spec)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if got == 'internal':
            continue
        if got != want:
            fails['answered or refused other than predicted'] += 1
            if len(examples) < 20:
                examples.append([cohort.name, case['name'], 'predicted', want, 'got', got])
            continue
        if got:
            tally[f'refused as predicted ({got})'] += 1
            continue
        tally['answered'] += 1
        if not has_absence(query):
            continue
        partial_wanted = cohort.name == 'page' and ' template with an absence' in case['name']
        cols = w5.columns_of(cohort, case, spec) + (['PT'] if partial_wanted else [])
        for col in cols:
            cells[(GRID_ROW, col, 'A@step-endpoints' if col == 'IX' else 'A')] += 1
        if any(dependence[col] < DEPENDENCE_ENOUGH for col in cols):
            other, _ = served_safely(cohort, spec_twin(spec), fails, examples, case['name'] + ' (absences removed)')
            tally['Q25: dependence checks asked'] += 1
            if other is not None and w5.result_view(other) != w5.result_view(answer):
                for col in cols:
                    dependence[col] += 1
        if cohort.name == 'page':
            for t in TEMPLATES_W6:
                if case['name'].startswith(f'{t} template with an absence'):
                    st['templates'][t].append(case['name'])
            if spec.get('index') is not None and anchor_endpoint(query):
                tally['page-sent anchor absences under an index window (BR NO, 0 expected)'] += 1
            ends = {x for r in absences_of(query) for x in (r['from'], r['to'])}
            if ends & conditioned_steps(spec):
                tally['page-sent absences on a conditioned endpoint (BR NO, 0 expected)'] += 1
        if partial_wanted:
            flagged, refused = served_safely(cohort, {**spec, 'partial': True}, fails, examples, case['name'] + ' (partial)')
            if refused:
                fails['refused with partial'] += 1
                continue
            st['partials'].append({'name': case['name'], 'partial_stopped': flagged.get('partial_stopped'),
                                   'partial_ms': flagged.get('partial_ms')})
    if not st['handmade_done'] and cohort.cases:
        for name, cell, spec, want in handmade(cohort.cases[0]):
            try:
                cohort.ts.match(spec)
                got, by = None, None
            except code('store_trajectory').RequestError as error:
                got, by = (error.args[0] if error.args else '?'), getattr(error, 'by', None)
            except Exception as error:
                fails['internal error'] += 1
                examples.append([cohort.name, name, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
                continue
            got = got.split(':')[0] if got else got
            tally[f'hand-made refusals asked ({want})'] += 1
            want_by = LOCAL_REFUSAL_BY.get(want, REFUSAL_BY[want])
            if want_by is None:
                fails[f'the local `by` of {want} is not yet read (LOCAL_REFUSAL_BY)'] += 1
                examples.append([cohort.name, name, 'got', got, by, 'bind LOCAL_REFUSAL_BY'])
            elif got != want or by != want_by:
                fails['a hand-made request is not refused with its code and by'] += 1
                examples.append([cohort.name, name, 'want', want, want_by, 'got', got, by])
            elif cell is not None:
                cells[cell] += 1
        st['handmade_done'] = True
    unresolved_cohort(cohort, st['u_tally'], st['u_rows'], fails, examples)


def grid_of(cells, dependence, used, page_index_refusals):
    """Every Q25 cell: A answered and shown to differ from its twin on some patient, R refused by its hand-made request, NO not sent
    by the page (and the page's own refusal seen for the anchor case)."""
    grid, unexercised = {GRID_ROW: {}}, []
    for col, verdicts in GRID_CELLS.items():
        cell = {}
        for v in verdicts:
            if v.startswith('A'):
                cell[v] = {'answered': cells[(GRID_ROW, col, v)], 'differing_from_the_twin': dependence[col]}
                if col == 'BR' and 'page' not in used:
                    continue
                if not cells[(GRID_ROW, col, v)] or not dependence[col]:
                    unexercised.append(f'{GRID_ROW} {col} {v}')
            elif v.startswith('R:'):
                cell[v] = cells[(GRID_ROW, col, v)]
                if not cell[v]:
                    unexercised.append(f'{GRID_ROW} {col} {v}')
            else:
                cell[v] = 'the page sends none (test_query_surface.cjs; the census counts what it sent)'
                if v.startswith('NO:' + PAGE_INDEX_REFUSAL) and 'page' in used and not page_index_refusals:
                    unexercised.append(f'{GRID_ROW} {col} {v}: the page\'s census holds no {PAGE_INDEX_REFUSAL} refusal of its own')
        grid[GRID_ROW][col] = cell
    return grid, unexercised


def page_preload(plant, tmp):
    """(preload path, env) of a planted page, or (None, {}) unplanted."""
    if plant not in PAGE_SWAPS:
        return None, {}
    if not PAGE_SWAPS[plant]:
        raise SystemExit(f'{plant}: its swaps are written against the page (after the rebase onto the page commit)')
    preload = Path(tmp) / f'{plant}.cjs'
    preload.write_text(PAGE_PRELOAD.replace('SWAPS', json.dumps(PAGE_SWAPS[plant])))
    return preload, {'W6_PLANT_MARKER': str(Path(tmp) / 'applied')}


def page_read(path, node, preload=None, env=None):
    """`w6_requests.cjs --set page` on one cohort: {definition | setting: {errors, request, page}}, planted when `preload`."""
    argv = [node, *(['-r', str(preload)] if preload else []), str(ROOT / 'demos/mockups/w6_requests.cjs'), '--cohort', str(path),
            '--set', 'page']
    out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, env={**os.environ, **(env or {})})
    if out.returncode:
        raise SystemExit(f'w6_requests.cjs --set page failed{" under " + str(preload) if preload else ""}: {out.stderr[-400:]}')
    return json.loads(out.stdout)


def page_changed(plant, used, node):
    """The census requests a page plant changes, over the census's cohorts: a request (a definition under one evidence setting)
    changes when its `analyse` errors, its translated request or the page's own answer for some patient differ planted."""
    by_part, per_cohort, examples = Counter(), {}, []
    with tempfile.TemporaryDirectory(prefix='w6-pagechanged-') as tmp:
        preload, env = page_preload(plant, tmp)
        for name in used:
            path = page_cohort() if name == 'page' else Path(tmp) / f'cohort-{name}.json'
            if name != 'page':
                code('e0_measure').generate(int(name), path)
            base, got = page_read(path, node), page_read(path, node, preload, env)
            if not (Path(tmp) / 'applied').is_file():
                raise SystemExit(f'{plant}: the preload never applied its swaps: not a planted run')
            n = 0
            for key in base:
                parts = [f for f in ('errors', 'request', 'page') if base[key][f] != got.get(key, {}).get(f)]
                if parts:
                    n += 1
                    by_part[' + '.join(parts)] += 1
                    if len(examples) < 5:
                        examples.append([name, key, parts])
            per_cohort[name] = n
    return {'changed': sum(per_cohort.values()), 'per_cohort': per_cohort, 'by_part': dict(by_part), 'examples': examples,
            'floor': PAGE_CHANGED_FLOOR}


def census(args):
    """C1 (plan 5, as v1), U1 and U2 (their report), and C2's node tests (`test_relation_kinds.cjs` included). G1 is in `scope`."""
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    if args.ruled and U2B_DEV_RATES is None and not getattr(args, '_nowrite', False):
        raise SystemExit('census: U2B_DEV_RATES is not frozen (STOP 7 fixes it, the freeze record holds it): no ruled run without it')
    if getattr(args, '_reduced', False):
        names = ['page']
    node = node_of(args)
    schema = json.loads((ROOT / 'schemas/served-request.schema.json').read_text())
    validator = code('jsonschema').Draft202012Validator(schema)
    st = {'tally': Counter(), 'fails': Counter(), 'examples': [], 'cells': Counter(), 'dependence': Counter(),
          'templates': defaultdict(list), 'partials': [], 'handmade_done': False, 'page_index_refusals': 0,
          'u_tally': Counter(), 'u_rows': {}}
    plant = plant_of(args, 'census')
    with planted(plant if plant not in PAGE_SWAPS else None):
        used, _ = extend_while_short(names, [], node, lambda c: census_cohort(c, st, validator), lambda: False)
    fails = st['fails']
    if schema.get('x-api-version') != SCHEMA_VERSION:
        fails[f'the served-request schema is not {SCHEMA_VERSION}'] += 1
    grid, unexercised = grid_of(st['cells'], st['dependence'], used, st['page_index_refusals'])
    for t in TEMPLATES_W6:
        if 'page' in used and not st['templates'].get(t):
            fails[f'the {t} template is not answered with an absence'] += 1
    for key in [k for k in st['tally'] if '0 expected' in k]:
        if st['tally'][key]:
            fails[key] += st['tally'][key]
    parity, applied = {}, None
    with tempfile.TemporaryDirectory(prefix='w6-c2-') as tmp:
        preload, env = page_preload(plant, tmp)
        for script in C2_TESTS:
            if preload is not None and script in C2_TEXT_ONLY:
                parity[script] = {'exit': None, 'last_line': 'not run under a page plant (it pins text, not behaviour)'}
                continue
            rc_, last = node_test(node, script, preload, env)
            parity[script] = {'exit': rc_, 'last_line': last}
            if rc_ != 0:
                fails[f'C2: {script} fails'] += 1
        if preload is not None:
            applied = (Path(tmp) / 'applied').is_file()
            if not applied:
                raise SystemExit(f'{plant}: the preload never applied its swaps: not a planted run')
    u = unresolved_section(st['u_tally'], st['u_rows'], fails)
    floors_short = list(u.pop('floors_short'))
    changed = page_changed(plant, used, node) if plant in PAGE_SWAPS else None
    if changed is not None and plant in PAGE_CHANGED_EXEMPT:
        changed['disclosure'] = PAGE_CHANGED_EXEMPT[plant]
    elif changed is not None and changed['changed'] < PAGE_CHANGED_FLOOR:
        floors_short.append(f'{plant}: {changed["changed"]} census requests changed (floor {PAGE_CHANGED_FLOOR})')
    report = {'cohorts': used, 'tally': dict(sorted(st['tally'].items())), 'grid': grid, 'grid_unexercised': unexercised,
              'templates_answered_with_an_absence': {t: sorted(st['templates'].get(t, [])) for t in TEMPLATES_W6},
              'partials': {'asked': len(st['partials']), 'stopped': sum(1 for p in st['partials'] if p['partial_stopped']),
                           'partial_ms_max': max((p['partial_ms'] or 0 for p in st['partials']), default=0)},
              'c2_parity': parity, 'page_plant_applied': applied, 'page_requests_changed': changed,
              'unresolved': {'tally': dict(sorted(st['u_tally'].items())), **u},
              'floors_short': floors_short, 'failures': dict(fails),
              'failure_total': sum(fails.values()) + len(unexercised), 'examples': st['examples'][:20],
              'skips': ['requests above the hosted caps (U1, U2)', 'G1 (in `scope`)']}
    return finish(args, 'census', report, started)


# --- L1, L2 and M1's in-process side (`speed`): under the bench lock (the caller's), refused when the machine is loaded ----------

SPEED_ORDER = w5.SPEED_ORDER
SPEED_WARMUP = 1
L2_CLASSES = ('one absence on two steps', 'a first/last endpoint', 'an anchor endpoint', 'two absences', 'index window',
              'partial: true', 'a W5 end point', 'alternatives on X', 'two absences of one X')
L2_MIN_MEMBERS = 10        # plan 5 L2: each class at least 10 members in the ruled list (the generator adds members)
# {class: k_g}: 1.5 x the largest development ratio in the class, fitted at STOP 5 on exactly the ruled L2 list (its digest below) on
# the frozen candidate commit, frozen in the freeze record. Without it `speed --ruled` refuses to rule.
# Frozen (the coordinator's K_G ruling: 1.5x for every class, no cap) from the quiet fit on the freeze commit 295d40e: 3 repeats, ABBA,
# 2026-12-26 15:55:46-16:49:44 CET (3,238 s), one-minute loads before each process 1.45, 1.49, 1.56, 1.37, 1.40, the machine
# otherwise idle (bench lock held by w6-tool; the planted run 16:49-16:55, loads 1.32, 1.16, 1.22, 1.35); every class within 1.02x of
# the bd2a151 development fit, no request outside the slow set over 190 ms
K_G = {'one absence on two steps': 9.589,
       'a first/last endpoint': 3.366,
       'an anchor endpoint': 6.337,
       'two absences': 20.335,
       'index window': 19.728,
       'partial: true': 2.73,
       'a W5 end point': 2.317,
       'alternatives on X': 14.753,
       'two absences of one X': 23.023}
L2_LIST_SHA256 = 'c00cbed0bd471e77c3913853c55640bd25a877f6b39fdb039c2e7cf1a19b2ef1'      # the digest of the ruled L2 list K_G was fitted on (`l2_digest`); the ruled run asserts it
K_G_FACTOR = 1.5
K_G_ASK_ABOVE = 5
# plan v3's L2 nit ("STOP 5 shows it on the `slow` set or moves that set to a disclosure"): moved to a disclosure (the coordinator's
# STOP 5 ruling): the slow set is timed and reported, (b) applies, (a) does not
L2_DISCLOSED = 'l2 slow:'
# The rules reviewer's re-check of bd2a151 (R-S3, K_G), carried by every speed report
L2_DISCLOSURE = ('The times include the U1 pair pass\'s free checks (w6-core\'s ec4b2f6 `_absence_certain` and 58b3728 '
                 '`_absence_pairs`), which run on every request with an absence. L2 (b) at k_g = 1.5 x the largest development ratio '
                 'bounds only each class\'s worst request: the others may drift up to that ratio unseen; L2 (a), 190 ms, stays the '
                 'absolute bar. absence_path_slowed (a 3x slowdown) was caught by only 1 or 2 requests in five classes on the '
                 'development run of bd2a151: one absence on two steps (1), alternatives on X (1), an anchor endpoint (2), two '
                 'absences (2), two absences of one X (2). The class "two absences of one X" is a proxy for the shape '
                 '`_SHARED_LINKED` branches on: it fires on any record of X two live absences\' periods can both hold, so on overlapping '
                 'X lists and on different concepts one record carries too, which the class (equal X only) does not select')
HOSTED_W6 = tuple(f'hosted: {n} | stated findings' for n in ('sequence, no rescue medicine between', 'tree, no status epilepticus between',
                                                              'graph with two absences', 'no seizure while taking'))
GRAPH_TWO = HOSTED_W6[2]       # also asked with `partial: true` (M1, L2's partial class)


def class_of(entry):
    """An L2 request's one class (plan 5 L2), by precedence: partial, index window, two absences, a W5 end point on an absence,
    alternatives on X, a first/last endpoint, an anchor endpoint, one absence on two steps. Two absences are "of one X" when two of
    them have the same concept (or list), a class of its own (the coordinator, on core 0289f4e: such absences now branch near
    their shared end)."""
    q = entry['spec']['query']
    if entry.get('partial'):
        return 'partial: true'
    if entry['spec'].get('index') is not None:
        return 'index window'
    if len(absences_of(q)) >= 2:
        xs = [tuple(sorted(r['concept'])) if isinstance(r['concept'], list) else (r['concept'],) for r in absences_of(q)]
        return 'two absences of one X' if len(set(xs)) < len(xs) else 'two absences'
    if end_point_on_absence(q):
        return 'a W5 end point'
    if alternatives_on_x(q):
        return 'alternatives on X'
    if ordered_endpoint(q):
        return 'a first/last endpoint'
    if anchor_endpoint(q):
        return 'an anchor endpoint'
    return 'one absence on two steps'


def l2_digest(entries):
    """The digest of an L2 list (names, bodies, partial flags, in order): K_G's fit and the ruled run must hold the same."""
    body = [[e['name'], e['spec'], e['partial']] for e in entries]
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def l2_entries(node):
    """L2's requests: every C1 request with an absence (page cohort) inside the hosted caps and predicted answered, the hosted shapes
    and the slow set (two absences on the page's densest concepts, a disclosure; and six with one absence on two steps); with
    `partial: true`, the graph with two absences, each template with an absence and each census request on a template (`...:
    template sequence | ...`), in both settings (the coordinator's STOP 5 ruling: L2's partial class at least 12). ([{name, spec,
    partial}] at 1,000, [above the hosted caps])."""
    import d61_measure as d61
    cases = []
    for which in ('census', 'hosted', 'slow'):
        cases += [c for c in requests_of(page_cohort(), node, which)['cases'] if not c.get('probe') and has_absence(c['query'])]
    out, above = [], []
    for c in cases:
        spec = d61.clamp_budget(d61.spec_of(c), HOSTED_SEARCH_BUDGET)
        if above_hosted_caps(spec):
            above.append(c['name'])
            continue
        if predicted(spec) is not None:
            continue
        out.append({'name': c['name'], 'spec': spec, 'partial': False})
        if c['name'] == GRAPH_TWO or c['name'].startswith(tuple(f'{t} template with an absence' for t in TEMPLATES_W6)) \
                or any(f': template {t} |' in c['name'] for t in TEMPLATES_W6):      # STOP 5 ruling: every template, both settings
            out.append({'name': c['name'] + ' | partial', 'spec': spec, 'partial': True})
    return out, above


_timed = w5._timed


def _speed(inp, out):
    """A child of `speed`: one fresh process over the page cohort, importing the code at `root` (its path first, asserted). `l1`:
    each request, warm, at its own budget and at 1,000, with `partial`, `repeats` times; `twins`: each L2 request's twin (its absences
    removed, so both trees answer it) at 1,000, `repeats` times; with `l2` (the branch only): each L2 request and its twin
    interleaved, `repeats` times (`plant` in force, if any), then M1's in-process digests of the hosted shapes."""
    import d61_measure as d61
    data = json.loads(Path(inp).read_text())
    root = Path(data['root']).resolve()
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import store_trajectory
    assert Path(store_trajectory.__file__).resolve().is_relative_to(root), 'the code at root was not the code imported'
    store = store_trajectory.TrajectoryStore(cohort=data['cohort'], root=Path(data['tmp'])).start()
    status = store.status()
    assert status.get('available'), status

    def call(spec):
        try:
            return store.match(spec)
        except store_trajectory.RequestError:
            return None

    def timed(spec):
        t0 = time.perf_counter()
        answer = call(spec)
        return _timed(answer, (time.perf_counter() - t0) * 1000)
    l1 = {}
    specs = {(c['name'], b): {**d61.clamp_budget(d61.spec_of(c), b), 'partial': True} for c in data['l1'] for b in (None, HOSTED_SEARCH_BUDGET)}
    for _ in range(data['warmup']):
        for spec in specs.values():
            call(spec)
    for _ in range(data['repeats']):
        for (name, b), spec in specs.items():
            answer = call(spec)
            if answer is not None:
                l1.setdefault(f'{name} @ {b or "own"}', []).append([answer['elapsed_ms'], answer.get('partial_ms')])
    result = {'root': str(root), 'status_memory_tables': status.get('memory_tables'), 'l1': l1}
    twin_of = lambda e: {**spec_twin(e['spec']), **({'partial': True} if e['partial'] else {})}      # noqa: E731
    if data.get('twins'):
        for e in data['twins']:
            call(twin_of(e))
        twins = {}
        for _ in range(data['repeats']):
            for e in data['twins']:
                twins.setdefault(e['name'], []).append(timed(twin_of(e)))
        result['twins'] = twins
    if data.get('l2'):
        stack = contextlib.ExitStack()
        stack.enter_context(planted(data.get('plant')))
        mine = lambda e: {**e['spec'], **({'partial': True} if e['partial'] else {})}      # noqa: E731
        try:
            for e in data['l2']:
                call(mine(e))
                call(twin_of(e))
            l2, twins = {}, {}
            for _ in range(data['repeats']):
                for e in data['l2']:
                    l2.setdefault(e['name'], []).append(timed(mine(e)))
                    twins.setdefault(e['name'], []).append(timed(twin_of(e)))
        finally:
            stack.close()
        digests = {}
        by_name = {e['name']: e for e in data['l2']}
        for name in data['hosted']:
            answer = call(by_name[name]['spec']) if name in by_name else None
            digests[name] = None if answer is None else {'digest': w4.answer_digest(answer)}
        if GRAPH_TWO in by_name:
            flagged = call({**by_name[GRAPH_TWO]['spec'], 'partial': True})
            digests[GRAPH_TWO + ' | partial'] = None if flagged is None else {
                'digest': d61.partial_digest(flagged), 'stopped': flagged.get('partial_stopped'),
                'main_digest': w4.answer_digest(d61.strip_partial(flagged))}
        result.update(l2=l2, l2_twins_same_process=twins, hosted_digests=digests)
    store.close()
    Path(out).write_text(json.dumps(result))


def speed_child(code_root, payload, tmp, label):
    work = Path(tmp) / label
    work.mkdir()
    inp, out = work / 'in.json', work / 'out.json'
    inp.write_text(json.dumps({**payload, 'root': str(code_root), 'tmp': str(work / 'root')}))
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parent)}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), '_speed', str(inp), str(out)], check=True, cwd=work, env=env)
    return json.loads(out.read_text())


twin_yardstick = w5.twin_yardstick
_median = w5._median
l1_of = w5.l1_of


def l2_of(entries, extra, yardstick, k_g=None):
    """L2 per request: (a) the median main elapsed_ms at most 190 ms; (b) the median timed value at most k_g x its twin's
    min(merge base, branch) median, k_g by the request's class (`K_G`; without it, (b) is reported with each class's proposed
    k_g = 1.5 x its largest ratio). A refused request (untimed) fails. Classes under 10 members are named."""
    rows, by_class = {}, {g: [] for g in L2_CLASSES}
    for e in entries:
        name = e['name']
        values = extra['l2'].get(name)
        med_main, med = _median(values, 0), _median(values, 1)
        y = yardstick.get(name) or {}
        ratio = round(med / y['min'], 3) if med is not None and y.get('min') else None
        g = class_of(e)
        row = {'class': g, 'median_ms': med_main, 'timed_median_ms': med,
               'p95_ms': w4.percentile([v[0] for v in values or [] if v], 0.95), 'twin_min_median_ms': y.get('min'),
               'twin_base_median_ms': y.get('base'), 'twin_branch_median_ms': y.get('branch'), 'ratio_to_twin': ratio}
        rows[name] = row
        by_class[g].append(name)
    proposed = {g: (round(K_G_FACTOR * max(r), 3) if r else None)
                for g, r in ((g, [rows[n]['ratio_to_twin'] for n in names if rows[n]['ratio_to_twin'] is not None])
                             for g, names in by_class.items())}
    bars = k_g if k_g is not None else proposed
    for name, row in rows.items():
        k = bars.get(row['class'])
        row['k_g'] = k
        row['a_passes'] = row['median_ms'] is not None and row['median_ms'] <= L2_BAR_MS
        row['b_passes'] = row['ratio_to_twin'] is not None and k is not None and row['ratio_to_twin'] <= k
        row['passes'] = row['a_passes'] and (row['b_passes'] if k_g is not None else row['ratio_to_twin'] is not None)
    for name, row in rows.items():
        if name.startswith(L2_DISCLOSED):            # the slow set: timed and reported, no (a) bar (STOP 5 ruling)
            row['a_barred'] = False
            row['a_over_190_ms_disclosed'] = not row['a_passes']
            row['a_passes'] = row['median_ms'] is not None
            row['passes'] = row['a_passes'] and (row['b_passes'] if k_g is not None else row['ratio_to_twin'] is not None)
    over_a = [[n, r['median_ms']] for n, r in rows.items() if not r['a_passes']]
    disclosed = [[n, r['median_ms']] for n, r in rows.items() if r.get('a_over_190_ms_disclosed')]
    over_b = [[n, r['ratio_to_twin'], r['k_g']] for n, r in rows.items() if not r['b_passes']]
    classes = {g: {'requests': len(names), 'empty': not names, 'under_10': len(names) < L2_MIN_MEMBERS,
                   'largest_ratio': max((rows[n]['ratio_to_twin'] for n in names if rows[n]['ratio_to_twin'] is not None), default=None),
                   'proposed_k_g': proposed[g], 'k_g': (k_g or {}).get(g),
                   'proposed_above_5': proposed[g] is not None and proposed[g] > K_G_ASK_ABOVE} for g, names in by_class.items()}
    return {'requests': len(rows), 'bar_ms': L2_BAR_MS, 'k_g_frozen': k_g is not None, 'classes': classes,
            'over_190_ms': over_a, 'slow_set_over_190_ms (disclosed, no bar)': disclosed,
            'over_k_g_times_twin': over_b if k_g is not None else [],
            'over_proposed_k_g (not barred)': over_b if k_g is None else [],
            'refused_untimed': sorted(n for n, r in rows.items() if r['median_ms'] is None), 'rows': rows}


def l2_bars(l2):
    return {**w5.l2_bars(l2), 'L2_every_class_at_least_10': not any(c['under_10'] for c in l2['classes'].values())}


def plant_demonstration(plain, slowed, k_g=None):
    bars = k_g or {g: c['proposed_k_g'] for g, c in plain['classes'].items()}
    out = {}
    for g in L2_CLASSES:
        names = [n for n, r in plain['rows'].items() if r['class'] == g]
        k = bars.get(g)

        def ok(r):
            return (r['median_ms'] is not None and r['median_ms'] <= L2_BAR_MS and r['ratio_to_twin'] is not None and k is not None
                    and r['ratio_to_twin'] <= k)
        passing = [n for n in names if ok(plain['rows'][n])]
        shown = [[n, plain['rows'][n]['ratio_to_twin'], slowed['rows'][n]['ratio_to_twin'], k] for n in passing
                 if n in slowed['rows'] and not ok(slowed['rows'][n])]
        out[g] = {'requests': len(names), 'passing_unplanted': len(passing), 'k_g': k,
                  'status': 'empty' if not names else 'not demonstrable' if not passing else 'caught' if shown else 'not caught',
                  'passing_unplanted_failing_planted': shown[:20], 'count': len(shown)}
    return out


plant_caught = w5.plant_caught


def speed(args, child=None, load=None):
    """L1 (ABBA by process: merge base, branch, branch, merge base; the census's, W4's alternatives census's and W5's end-point
    census's requests, and every L2 request's twin), then L2 and M1's in-process digests in a fifth process on the branch. Under the
    bench lock (the caller's). Refused (exit 3, SPEED_LOAD_TOO_HIGH, no report) when the one-minute load is above 3.0 before any
    process. A ruled run needs `K_G` frozen and the L2 list's digest equal to the fit's. With `--plant absence_path_slowed`: each
    side's twins, then the L2 process twice on the branch, unplanted and planted, and the demonstration per class."""
    import d61_measure as d61
    import e3d_measure as e3d
    started = time.perf_counter()
    ruled_check = args.ruled and not getattr(args, '_nowrite', False)
    if ruled_check and K_G is None:
        raise SystemExit('speed: K_G is not frozen (STOP 5 fixes it, the freeze record holds it): no ruled run without it')
    child = child or speed_child
    load = load or (lambda: os.getloadavg()[0])
    node = node_of(args)
    plant = plant_of(args, 'speed')
    l1_cases = (e3d.requests_of(e3d.SERVED, node, 'census')['cases'] + w4.alternatives_requests(page_cohort(), node, 'census')['cases']
                + w5.requests_of(page_cohort(), node, 'census')['cases'])
    entries, above = l2_entries(node)
    digest = l2_digest(entries)
    if ruled_check and digest != L2_LIST_SHA256:
        raise SystemExit(f'speed: the L2 list\'s digest {digest[:16]} is not the one K_G was fitted on ({str(L2_LIST_SHA256)[:16]})')
    hosted = [n for n in HOSTED_W6 if any(e['name'] == n for e in entries)]
    payload = {'cohort': str(page_cohort()), 'l1': l1_cases, 'warmup': SPEED_WARMUP, 'repeats': args.repeats, 'twins': entries}
    l2_payload = {**payload, 'l1': [], 'twins': [], 'l2': entries, 'hosted': hosted}
    order = ['base-twins', 'branch-twins', 'branch-l2', 'branch-l2-planted'] if plant else [*SPEED_ORDER, 'branch-l2']
    loads, sides, extras = [], [], {}
    with contextlib.ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix='w6-speed-'))
        if args.base:
            base, base_root = 'given', Path(args.base)
        else:
            base, why = d61.merge_base()
            if base is None:
                raise SystemExit(f'speed: {why}')
            base_root = stack.enter_context(d61.base_checkout(base))
        for i, label in enumerate(order):
            now = load()
            loads.append(round(now, 2))
            if now > LOAD_MAX:
                print(f'SPEED_LOAD_TOO_HIGH: one-minute load {now:.2f} > {LOAD_MAX} before process {i + 1} ({label}); loads so far '
                      f'{loads}; no report written', file=sys.stderr)
                return SPEED_REFUSED
            if label.startswith('branch-l2'):
                extras[label] = child(ROOT, {**l2_payload, 'plant': plant if label.endswith('-planted') else None}, tmp, f'{i + 1}-{label}')
            elif label.endswith('-twins'):
                side = label.split('-')[0]
                sides.append((side, child(base_root if side == 'base' else ROOT, {**payload, 'l1': []}, tmp, f'{i + 1}-{label}')))
            else:
                sides.append((label, child(base_root if label == 'base' else ROOT, payload, tmp, f'{i + 1}-{label}')))
    yardstick = twin_yardstick(sides)
    extra = extras['branch-l2']
    if plant:
        plain, slowed = l2_of(entries, extra, yardstick, K_G), l2_of(entries, extras['branch-l2-planted'], yardstick, K_G)
        shown = plant_demonstration(plain, slowed, K_G)
        report = {'disclosure': L2_DISCLOSURE, 'base': base, 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats, 'yardstick': yardstick,
                  'l2_list_sha256': digest, 'unplanted': {'bars': l2_bars(plain), 'classes': plain['classes']},
                  'planted': {'bars': l2_bars(slowed), 'classes': slowed['classes']}, 'demonstration': shown,
                  'caught_on_every_class_with_members': plant_caught(shown)}
        report['failure_total'] = sum(1 for g in shown.values() if g['status'] == 'caught')
        return finish(args, 'speed', report, started)
    l1 = l1_of(sides)
    l2 = l2_of(entries, extra, yardstick, K_G)
    l2['requests_above_the_hosted_caps'] = above
    bars = {'L1_elapsed_ratio_at_most_1.05': l1['elapsed_ratio'] is not None and l1['elapsed_ratio'] <= L1_BAR,
            'L1_partial_ratio_at_most_1.05': l1['partial_ratio'] is None or l1['partial_ratio'] <= L1_BAR, **l2_bars(l2)}
    report = {'disclosure': L2_DISCLOSURE, 'base': base, 'order': list(SPEED_ORDER), 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats,
              'search_budgets': ['own', HOSTED_SEARCH_BUDGET], 'l2_list_sha256': digest,
              'memory_tables': {f'{i + 1}-{label}': r.get('status_memory_tables') for i, (label, r) in enumerate(sides)},
              'l1': l1, 'l2': l2, 'bars': bars,
              'hosted_digests': {'search_budget': HOSTED_SEARCH_BUDGET, 'function': 'w4_measure.answer_digest',
                                 'partial_function': 'd61_measure.partial_digest', 'shapes': extra['hosted_digests']},
              'processes': [{'label': label, 'l1': r['l1']} for label, r in sides]}
    report['failure_total'] = sum(1 for ok in bars.values() if ok is False)
    missing = [n for n in HOSTED_W6 if not (extra['hosted_digests'].get(n))]
    report['hosted_shapes_unanswered'] = missing
    report['failure_total'] += len(missing)
    return finish(args, 'speed', report, started)


# --- B2 (`regenerate`): groups A, C-H and W (W5's command table), and group V (W5's nine by W5's tool); `dev_run`, `volatile_diff` ---

PY = w4.PY


def _w5_ruled():
    """W5's ruled inputs, from W5's tool (no number or label of W5's written here)."""
    seeds = f'{w5.RULED_SEEDS[0]}-{w5.RULED_SEEDS[-1]}'
    extension = f'{w5.RULED_EXTENSION[0]}-{w5.RULED_EXTENSION[-1]}'
    return seeds, extension, w5.RULED_LABEL, w5.STRESS_LABEL


def _group_v():
    """Group V (plan 3.2): W5's nine reproducible reports by W5's own tool with W5's job argv exactly (`w5-job.sh`)."""
    seeds, extension, label, stress_label = _w5_ruled()
    T = 'tools/w5_measure.py'
    coh = ['--cohorts', f'page,{seeds}', '--extension', extension]
    argv = {'reference': ['reference', '--ruled', '--label', label],
            'served': ['served', '--ruled', *coh], 'pruning': ['pruning', '--ruled', *coh], 'coverage': ['coverage', '--ruled', *coh],
            'worlds': ['worlds', '--ruled', '--label', label],
            'metamorphic': ['metamorphic', '--ruled', '--label', label, '--cohorts', f'page,{seeds}'],
            'differential': ['differential', '--ruled', *coh],
            'stress': ['stress', '--ruled', '--label', stress_label],
            'unchanged': ['unchanged', '--ruled', '--cohorts', f'page,{seeds}']}
    return {f'w5-{k}': ('V', PY, [T, *v, '--node', '{node}'], w5.REPORTS[k]) for k, v in argv.items()}


GROUP_V = _group_v()
GROUPS = 'ACDEGHWV'


def _expected_exit():
    """Plan 3.2: W5's (`w5_measure._expected_exit`: e0c-defects, e1b-extraction and e1b2-extraction exit 1); group V's exit 0 (W5's
    ruled job's codes). A test pins it against W5's regeneration rows."""
    return dict(w5._expected_exit())


def _frozen():
    """The reports a W6 rerun must leave byte-identical: W5's frozen set and W5's four comparisons (plan 3.3)."""
    import d61_measure as d61
    return tuple(dict.fromkeys((*w5._frozen(), *getattr(d61, 'FROZEN_W5', ()), *d61.FROZEN_W6)))


def _w6_volatile():
    """W6's VOLATILE (plan 4): W5's unchanged, plus group V's `/seconds` (its other timing keys, `artifacts` and `result_sha256`, are
    D61's TIMING_KEYS), w5-unchanged's `/base`, and d61-census's `/failure_total` and `/rule_13_scope` (plan 3.2.1); e0d-fidelity
    as in W5 (W4's table)."""
    out = {name: list(paths) for name, paths in w5.W5_VOLATILE.items()}
    for name in GROUP_V:
        out.setdefault(name, []).append(('/seconds', 'wall time'))
    # group V's timing keys (plan 4) beyond D61's: w5-stress's per-cell milliseconds (the STOP 7 development diff's one finding)
    out.setdefault('w5-stress', []).append(('/cells/*/ms_per_patient', 'timing: milliseconds per patient in a U3 cell (group V)'))
    out.setdefault('w5-unchanged', []).append(('/base', 'the merge base the run was made against (a256d16 on W6\'s branch) and its '
                                                        'worktree path'))
    out.setdefault('d61-census', []).extend([('/failure_total', 'plan 3.2.1: the scope rule\'s count moves with W6\'s changed files'),
                                             ('/rule_13_scope', 'plan 3.2.1: W6\'s scope, not W5\'s')])
    return out


W6_VOLATILE = _w6_volatile()


def classify(name, path):
    for pattern, reason in W6_VOLATILE.get(name, ()):
        if w4.matches(pattern, path):
            return 'volatile', reason
    return w5.classify(name, path)


def w6_regeneration_equal(old, new, name):
    """B2 for one report: W5's comparison for groups A, C-H and W; for group V, every differing leaf classed by W6's table."""
    if name not in GROUP_V:
        return w5.w5_regeneration_equal(old, new, name)
    diff = [p for p in w4.leaves(old, new) if classify(name, p)[0] == 'not in the table']
    return not diff, diff, {}


def reruns(groups):
    out = w5.reruns([g for g in groups if g != 'V'])
    if 'V' in groups:
        out.update(GROUP_V)
    return out


def regenerate(args):
    """B2: each report of the groups asked regenerated by its own tool into its own path and compared with the merge base's copy
    under W6's VOLATILE, with the expected exit codes; group B's `ruled_w6` record folded in under `/d61_reports`; the frozen reports
    checked unchanged. Under the bench lock. The coordinator's rerun only (--ruled), never the implementer's."""
    import d61_measure as d61
    started = time.perf_counter()
    if not args.ruled:
        raise SystemExit('regenerate writes the reports under verification/: pass --ruled (the coordinator\'s rerun only)')
    groups = [g.strip() for g in args.group.split(',')]
    if not set(groups) <= set(GROUPS):
        raise SystemExit(f'regenerate: unknown group in {args.group} (A, C, D, E, G, H, W, V)')
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'regenerate: {why}')
    node = node_of(args)
    if 'G' in groups:
        if not args.mimic_input:
            raise SystemExit('regenerate: group G needs --mimic-input (the local copy\'s icu/ folder of the pinned open-access demo)')
        mimic = Path(args.mimic_input).resolve()
        if mimic.is_relative_to((ROOT / 'data/local-mimic').resolve()):
            raise SystemExit('regenerate: never data/local-mimic/')
        if mimic.name != 'icu':
            raise SystemExit('regenerate: --mimic-input is the copy\'s icu/ folder')
        problems = w4.pin_problems(args.mimic_input)
        if problems:
            raise SystemExit(f'regenerate: the demo copy does not match the pin: {problems}')
    expected = _expected_exit()
    out = {}
    with tempfile.TemporaryDirectory(prefix='w6-regenerate-') as tmp:
        for name, (group, tool, argv, path) in reruns(groups).items():
            if args.only and name not in args.only.split(','):
                continue
            old = w4.committed_of(base, path)
            target = ROOT / path
            saved = Path(tmp) / f'{name}.saved.json'
            if target.exists():
                saved.write_bytes(target.read_bytes())
            work = Path(tmp) / f'work-{name}'
            fields = {'path': str(target), 'work': str(work), 'mimic': str(args.mimic_input or ''),
                      'lexicons': str(Path.home() / 'ptm-local/lexicons'), 'saved': str(saved)}
            code_, seconds = w4.run_command(tool, argv, {}, ROOT, node, fields)
            written = target.is_file()
            new = json.loads(target.read_text(encoding='utf-8')) if written else None
            if not written and saved.exists():
                target.write_bytes(saved.read_bytes())
            equal, diff, memory = (False, ['no report'], {}) if old is None or new is None else w6_regeneration_equal(old, new, name)
            row = {'group': group, 'exit_code': code_, 'expected_exit_code': expected.get(name, 0), 'report_written': written,
                   'results_equal': equal, 'differences': diff[:50], 'difference_count': len(diff), 'seconds': seconds}
            if memory:
                row['memory_reported'] = memory
            if name == 'e3a-linker' and written and saved.exists():
                same, _ = w4.run_command(w4.E3A_SAME[0], w4.E3A_SAME[1:], {}, ROOT, node, fields)
                row['e3a_same_exit_code'] = same
                equal = equal and same == 0
            row['met'] = code_ == row['expected_exit_code'] and written and equal
            out[name] = row
            print(f'{name}: exit {code_}, written {written}, equal {equal}', file=sys.stderr, flush=True)
    frozen = {}
    for path in _frozen():
        then = w4.committed_of(base, path)
        frozen[path] = then is not None and (ROOT / path).is_file() and json.loads((ROOT / path).read_text(encoding='utf-8')) == then
    report = {'base': base, 'groups': groups, 'reports': out, 'frozen_unchanged': frozen, 'expected_exit': expected,
              'volatile': {name: [list(x) for x in paths] for name, paths in W6_VOLATILE.items()},
              'memory_reported_paths': {k: list(v) for k, v in w4.MEMORY_REPORTED.items()}}
    failures = sum(1 for v in out.values() if not v['met']) + sum(1 for ok in frozen.values() if not ok)
    if args.d61_record:
        record = json.loads(Path(args.d61_record).read_text())
        report['d61_reports'] = record
        failures += 1 if record.get('failure_total') or record.get('ruled_exit_code') else 0
    report['failure_total'] = failures
    return finish(args, 'regeneration', report, started)


def _dev_commands():
    """The development inputs of each producer (plan 4's development diff): W5's (groups A, C-E, H and W), and group V's on W5's
    development seeds and labels."""
    out = dict(w5.DEV_COMMANDS)
    T, dev = 'tools/w5_measure.py', ['--cohorts', f'page,{w4.DEV}']
    for k, argv in {'reference': ['reference', '--label', w5.DEV_LABEL, '--cases', '2000'],
                    'served': ['served', *dev], 'pruning': ['pruning', *dev], 'coverage': ['coverage', *dev],
                    'worlds': ['worlds', '--label', w5.DEV_LABEL, '--cases', '1000'],
                    'metamorphic': ['metamorphic', '--label', w5.DEV_LABEL, *dev],
                    'differential': ['differential', *dev, '--per-route', '10'],
                    'stress': ['stress', '--label', w5.DEV_STRESS_LABEL, '--per', '20'],
                    'unchanged': ['unchanged', '--cohorts', 'page']}.items():
        out[f'w5-{k}'] = ('V', PY, [T, *argv, '--node', '{node}', '--output', '{path}'], {})
    return out


DEV_COMMANDS = _dev_commands()


def dev_run(args):
    """The development diff's runs (plan 4): each producer of the groups asked with its development inputs (`DEV_COMMANDS`), run from
    the code at `--code-root` into `--out-dir` (never under verification/), one report per name and `runs.json`. Under the bench lock
    (the caller's)."""
    out_dir = Path(args.out_dir).resolve()
    if out_dir.is_relative_to((ROOT / 'verification').resolve()):
        raise SystemExit('dev_run: never under verification/')
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = [g.strip() for g in args.group.split(',')]
    if 'G' in groups:
        raise SystemExit('dev_run: group G is the coordinator\'s (the open-access demo copy)')
    node = node_of(args)
    log = out_dir / 'runs.json'
    runs = json.loads(log.read_text()) if log.exists() else {}
    for name, (group, tool, argv, env) in DEV_COMMANDS.items():
        if group not in groups or (args.only and name not in args.only.split(',')):
            continue
        target = out_dir / f'{name}.json'
        fields = {'path': str(target), 'work': str(out_dir / f'work-{name}'), 'mimic': '',
                  'lexicons': str(Path.home() / 'ptm-local/lexicons'), 'saved': ''}
        code_, seconds = w4.run_command(tool, argv, env, Path(args.code_root).resolve(), node, fields)
        runs[name] = {'exit_code': code_, 'seconds': seconds, 'written': target.is_file()}
        log.write_text(json.dumps(runs, indent=1))
        print(f'{name}: exit {code_}, {seconds} s, written {target.is_file()}', file=sys.stderr, flush=True)
    return 0


def volatile_diff(args):
    """Every leaf that differs between two runs of a producer (two reports, or two `dev_run` directories), each classed by W6's
    table (`classify`); a leaf `not in the table` is a finding for the coordinator before the rules freeze."""
    a, b = Path(args.a), Path(args.b)
    pairs = [(args.name, a, b)] if a.is_file() else [(p.stem, p, b / p.name) for p in sorted(a.glob('*.json'))
                                                     if p.name != 'runs.json' and (b / p.name).is_file()]
    out, findings = {}, 0
    for name, x, y in pairs:
        old, new = json.loads(x.read_text()), json.loads(y.read_text())
        rows = defaultdict(list)
        for path in w4.leaves(old, new):
            kind, reason = classify(name, path)
            rows[kind].append([path, reason] if reason else path)
        findings += len(rows.get('not in the table', []))
        out[name] = {k: v for k, v in sorted(rows.items())}
    missing = sorted(p.name for p in a.glob('*.json') if p.name != 'runs.json' and not (b / p.name).is_file()) if a.is_dir() else []
    report = {'a': str(a), 'b': str(b), 'reports': out, 'only_in_a': missing, 'not_in_the_table': findings, 'failure_total': findings}
    write(args.output, report) if args.output else print(json.dumps(report, indent=1))
    return report


def scope(args):
    """G1: `d61_measure.scope_w6_of` over the paths changed against the merge base (G1 lives here only, plan 5 G); the untouched list
    is re-derived on the candidate commit at STOP 7 and in the G1 dry run of the freeze record."""
    import d61_measure as d61
    started = time.perf_counter()
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'scope: {why}')
    report = {'profile': 'w6-scope-1.0', 'base': base, **d61.scope_w6_of(d61.changed_paths(base)),
              'seconds': round(time.perf_counter() - started)}
    write(args.output, report)
    return report


# --- the planted misses (`defects`): each paired, its rule unplanted and planted on the same reduced input, in one run -------------

MIN_ITEMS = 30          # plan 5 "Common": every (plant, rule) pair caught by at least 30 failing items, unless the rule is a unit test
# The pairs whose rule counts no items (a cell, a class, a node test, a pooled rate): caught by one, reported as unit-like.
UNIT_LIKE = {('search_budget_tenth', 'stress'), ('absence_path_slowed', 'speed'), ('order_certain_never', 'unresolved'),
             ('page_absence_as_presence', 'census'), ('index_rewrite_drops_offset', 'census'), ('page_absence_end_not_read', 'census'),
             ('page_staircase_ignores_record_links', 'census')}
DEFECT_CASES = {'reference': 15000, 'worlds': 10000}


def reduced_args(args, rule, label, names):
    """Plan 5 D's reduced input of each rule: S1 15,000 cases; S4 10,000; S2, S3, U1 and U2 the page and the first three seeds; S5,
    C1/C2 and B1 the page (B1 at its own budget, partial off: W5's reduced B1); S6 the three seeds only; U3 200 per cell; L2 3
    repeats."""
    seeds = [n for n in names if n != 'page'][:3]
    cohorts = {'served': ['page', *seeds], 'exclusions': ['page', *seeds], 'unresolved': ['page', *seeds],
               'metamorphic': ['page'], 'census': ['page'], 'unchanged': ['page'], 'derived': seeds or ['page']}.get(rule, names)
    return argparse.Namespace(**{
        'node': getattr(args, 'node', None), 'ruled': args.ruled, 'any_rule': False, 'output': None, '_nowrite': True,
        '_reduced': True, 'label': label, 'cases': DEFECT_CASES.get(rule, getattr(args, 'cases', None)), 'extend': False,
        'cohorts': ','.join(map(str, cohorts)), 'extension': None, 'base': getattr(args, 'base', None),
        'per': STRESS_PER, 'repeats': 3})


def items_of(report):
    """A planted run's failing items: its failure total (cases, patient-results or requests, as each rule counts them)."""
    return report.get('failure_total') or 0


def unit_margin(plant, rule, report, plain=None):
    """A unit-like pair's stated margin (STOP 6 rule review, finding 11): how far the planted run is past its bar. `stress`: each
    failing cell's count against the count it fails at, and (count - fails_at) / (fails_at - development count), the margin in
    units of the cell's slack; `unresolved`: the planted U1 and U2 rates against their bars, likewise in units of each bar's slack
    over the unplanted rate; `census` (a page plant): the C2 node tests that fail and their last line; `speed`: per class, caught
    or not, and the smallest planted ratio over k_g among the requests shown."""
    if report.get('error'):
        return {'error': report['error']}
    if rule == 'stress':
        out = {}
        for key in report.get('failing_cells') or ():
            c = report['cells'][key]
            slack = c['fails_at'] - c.get('dev_count', 0)
            out[key] = {'count': c['budget_unresolved'], 'fails_at': c['fails_at'], 'dev_count': c.get('dev_count'),
                        'margin_in_slacks': round((c['budget_unresolved'] - c['fails_at']) / slack, 2) if slack > 0 else None}
        return {'failing_cells': len(out), 'cells': out}
    if rule == 'unresolved':
        base = plain or {}
        out = {}
        pairs = [('U2(a)', report.get('u2_pooled_rate'), (report.get('u2_twin_pooled_rate') or 0) + U2_MARGIN,
                  base.get('u2_pooled_rate')),
                 ('U1 pooled', report.get('u1_pooled_rate'), U1_POOLED, base.get('u1_pooled_rate'))]
        pairs += [(f'U2(b) {m}', v.get('rate'), v.get('bar'), ((base.get('u2b') or {}).get(m) or {}).get('rate'))
                  for m, v in (report.get('u2b') or {}).items() if v.get('bar') is not None]
        for what, got, bar, dev in pairs:
            if got is None or bar is None:
                continue
            slack = bar - (dev or 0)
            out[what] = {'planted': got, 'bar': round(bar, 5), 'unplanted': dev, 'fails': got > bar,
                         'margin_in_slacks': round((got - bar) / slack, 2) if slack > 0 else None}
        return out
    if rule == 'census':
        return {'c2_failing': {k: v.get('last_line') for k, v in (report.get('c2_parity') or {}).items() if v.get('exit') not in (0, None)},
                'page_requests_changed': (report.get('page_requests_changed') or {}).get('changed')}
    if rule == 'speed':
        out = {}
        for g, d in (report.get('demonstration') or {}).items():
            shown = d.get('passing_unplanted_failing_planted') or []
            ratios = [r[2] / r[3] for r in shown if r[2] is not None and r[3]]
            out[g] = {'status': d.get('status'), 'count': d.get('count'),
                      'smallest_planted_ratio_over_k_g': round(min(ratios), 2) if ratios else None}
        return out
    return {}


def defects(args):
    """Every planted miss (`PLANTS`, or `--only`) under each rule that runs it, paired (plan 5 "Common"): each rule once unplanted on
    its reduced input, then each plant planted on the same input, in this one run. A rule catches a plant iff it passes unplanted
    (failure_total 0) and fails planted by at least 30 failing items (a unit-like pair, `UNIT_LIKE`, by one: speed by the
    demonstration per class; stress by a cell failing at the unplanted counts' bars). A plant is caught iff every rule that must
    catch it does."""
    started = time.perf_counter()
    label = args.label or (DEFECTS_LABEL if args.ruled else DEV_LABEL)
    check_label(label, args.ruled, (DEFECTS_LABEL,))
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    only = [p for p in (args.only or '').split(',') if p] or list(PLANTS)
    unknown = [p for p in only if p not in PLANTS]
    if unknown:
        raise SystemExit(f'unknown plants {unknown}')
    plain, table, missed = {}, {}, []

    def run(rule, plant, extra=None):
        sub = reduced_args(args, rule, label, names)
        sub.plant = plant
        for k, v in (extra or {}).items():
            setattr(sub, k, v)
        t0 = time.perf_counter()
        try:
            report = COMMANDS[rule](sub)
            if isinstance(report, int):
                raise RuntimeError(f'{rule} exited {report} (SPEED_LOAD_TOO_HIGH) and wrote nothing')
            return report, round(time.perf_counter() - t0)
        except (Exception, SystemExit) as error:
            return {'error': f'{type(error).__name__}: {str(error)[:200]}'}, round(time.perf_counter() - t0)
    rules = list(dict.fromkeys(r for p in only for r in PLANTS[p][2] if r != 'speed'))
    for rule in rules:
        report, seconds = run(rule, None)
        plain[rule] = {'failure_total': report.get('failure_total'), 'error': report.get('error'), 'seconds': seconds,
                       'failures': report.get('failures') or report.get('failing_cells'), '_report': report}
        print(f'defects: {rule} unplanted: failure_total {report.get("failure_total")}', file=sys.stderr, flush=True)
    for plant in only:
        table[plant] = {}
        for rule in PLANTS[plant][2]:
            if rule == 'speed':
                report, seconds = run(rule, plant)
                caught = bool(report.get('caught_on_every_class_with_members'))
                table[plant][rule] = {'caught': caught, 'unit_like': True, 'seconds': seconds, 'error': report.get('error'),
                                      'demonstration': report.get('demonstration'), 'margin': unit_margin(plant, rule, report)}
            else:
                extra = None
                if rule == 'stress' and 'cells' in plain[rule]['_report']:
                    extra = {'_dev_counts': {k: v['budget_unresolved'] for k, v in plain[rule]['_report']['cells'].items()}}
                report, seconds = run(rule, plant, extra)
                unit = (plant, rule) in UNIT_LIKE
                passes_unplanted = plain[rule]['error'] is None and plain[rule]['failure_total'] == 0
                items = items_of(report) if report.get('error') is None else 0
                table[plant][rule] = {'caught': passes_unplanted and items >= (1 if unit else MIN_ITEMS), 'unit_like': unit,
                                      'passes_unplanted': passes_unplanted, 'failing_items': items, 'seconds': seconds,
                                      'error': report.get('error'),
                                      'failures': report.get('failures') or report.get('failing_cells') or report.get('s1_failing_cases')}
                if unit:
                    table[plant][rule]['margin'] = unit_margin(plant, rule, report, plain[rule]['_report'])
            print(f'defects: {plant} under {rule}: caught {table[plant][rule]["caught"]}', file=sys.stderr, flush=True)
        if not all(table[plant][r]['caught'] for r in PLANTS[plant][2]):
            missed.append([plant, [r for r in PLANTS[plant][2] if not table[plant][r]['caught']]])
    report = {'label': label, 'cohorts': [str(n) for n in names], 'min_items': MIN_ITEMS,
              'unit_like': sorted([list(x) for x in UNIT_LIKE]),
              'plants': {p: {'what': PLANTS[p][0], 'rules': list(PLANTS[p][1]), 'must_catch': list(PLANTS[p][2])} for p in only},
              'pairs': sum(len(PLANTS[p][2]) for p in only),
              'unplanted': {r: {k: v for k, v in row.items() if k != '_report'} for r, row in plain.items()},
              'table': table, 'missed': missed, 'failure_total': len(missed)}
    return finish(args, 'defects', report, started)


# --- the floors table (plan 5 "Floors and fallbacks"): each rule's floors, read from development reports ---------------------------

FLOORS = {'reference': S1_FLOORS, 'served': S2_FLOORS, 'exclusions': S3_FLOORS, 'worlds': S4_FLOORS, 'metamorphic': S5_FLOORS,
          'derived': S6_FLOORS, 'unresolved': U2_FLOORS}


def floors(args):
    """The floors table: for each development report in `--reports` (one JSON per rule, named `<rule>.json`, as `dev_run` or a
    rule's own `--output` writes), each floor's development count and its ruled bar, and the classes under their stated minimum;
    with `--scale`, the count each floor would reach at the ruled size (development count x scale), the reading STOP 3 decides the
    fallbacks by."""
    started = time.perf_counter()
    root = Path(args.reports)
    table, short = {}, []
    for rule, bars in FLOORS.items():
        path = root / f'{rule}.json'
        if not path.is_file():
            table[rule] = {'report': None}
            short.append(f'{rule}: no development report')
            continue
        rep = json.loads(path.read_text())
        got = {k: (v.get('got') if isinstance(v, dict) else v) for k, v in (rep.get('floors') or {}).items()}
        scale = (args.scale or {}).get(rule, 1) if isinstance(args.scale, dict) else (args.scale or 1)
        rows = {f: {'development': got.get(f, 0), 'scaled': round(got.get(f, 0) * scale), 'bar': bar,
                    'reaches': round(got.get(f, 0) * scale) >= bar} for f, bar in bars.items()}
        table[rule] = {'report': str(path), 'scale': scale, 'floors': rows}
        short += [f'{rule}: {f}' for f, row in rows.items() if not row['reaches']]
    speed_rep = root / 'speed.json'
    if speed_rep.is_file():
        classes = (json.loads(speed_rep.read_text()).get('l2') or {}).get('classes') or {}
        table['speed'] = {'classes': {g: c.get('requests') for g, c in classes.items()}}
        short += [f'speed: L2 class {g} under {L2_MIN_MEMBERS}' for g, c in classes.items() if (c.get('requests') or 0) < L2_MIN_MEMBERS]
    report = {'reports': str(root), 'table': table, 'short': short, 'failure_total': 0, 'floors_short': short,
              'fallbacks': 'plan 5 "Floors and fallbacks": decided at STOP 3 and frozen'}
    return finish(args, 'floors', report, started)


# --- command line ------------------------------------------------------------------------------------------------------------

def exit_code(report):
    if isinstance(report, int):
        return report
    return 1 if report.get('failure_total') or report.get('floors_short') else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)

    def common(c, plant=True):
        c.add_argument('--output')
        c.add_argument('--node')
        c.add_argument('--ruled', action='store_true')
        if plant:
            c.add_argument('--plant', choices=sorted(PLANTS))
            c.add_argument('--any-rule', dest='any_rule', action='store_true', help='run a plant under a rule not listed for it')
        return c
    for name in ('reference', 'worlds'):
        c = common(sub.add_parser(name))
        c.add_argument('--label', default=DEV_LABEL)
        c.add_argument('--cases', type=int)
        c.add_argument('--extend', action='store_true', help='extended through 8160: k %% 60, the case count doubled (plan 5)')
    for name in ('served', 'exclusions', 'metamorphic', 'derived'):
        c = common(sub.add_parser(name))
        c.add_argument('--cohorts', default=DEV_COHORTS)
        c.add_argument('--extension')
        if name == 'metamorphic':
            c.add_argument('--label', help='the coupled-path cases\' label (default w6-dev; w6-rule with --ruled)')
    for name in ('unresolved', 'census', 'unchanged'):
        c = common(sub.add_parser(name))
        c.add_argument('--cohorts', default=DEV_COHORTS)
        if name == 'unchanged':
            c.add_argument('--base', help='a checkout of the merge base (default: d61.merge_base(), checked out)')
    c = common(sub.add_parser('stress'))
    c.add_argument('--label')
    c.add_argument('--per', type=int)
    c = common(sub.add_parser('speed'))
    c.add_argument('--repeats', type=int, default=8)
    c.add_argument('--base')
    c = common(sub.add_parser('defects'), plant=False)
    c.add_argument('--label')
    c.add_argument('--cohorts', default=DEV_COHORTS)
    c.add_argument('--only', help='comma-separated plant names (default: every plant)')
    c.add_argument('--base')
    c = common(sub.add_parser('regenerate'), plant=False)
    c.add_argument('--group', required=True)
    c.add_argument('--only')
    c.add_argument('--mimic-input', dest='mimic_input')
    c.add_argument('--d61-record', dest='d61_record')
    c = sub.add_parser('dev_run')
    c.add_argument('--group', required=True)
    c.add_argument('--only')
    c.add_argument('--code-root', dest='code_root', default=str(ROOT))
    c.add_argument('--out-dir', dest='out_dir', required=True)
    c.add_argument('--node')
    c = sub.add_parser('volatile_diff')
    c.add_argument('a')
    c.add_argument('b')
    c.add_argument('--name')
    c.add_argument('--output')
    c = sub.add_parser('scope')
    c.add_argument('--output', required=True)
    c = sub.add_parser('floors')
    c.add_argument('--reports', required=True)
    c.add_argument('--scale', type=float)
    c.add_argument('--output', required=True)
    c.add_argument('--ruled', action='store_true')
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv[:1] == ['_speed']:
        return _speed(argv[1], argv[2]) or 0
    args = parser().parse_args(argv)
    if getattr(args, 'output', None) and args.command not in ('volatile_diff',):
        output_for(args, args.command if args.command in PROFILES else 'scope')
    return exit_code(COMMANDS[args.command](args))


COMMANDS = {name: globals()[name] for name in ('reference', 'served', 'exclusions', 'worlds', 'metamorphic', 'derived', 'unresolved',
                                               'stress', 'unchanged', 'census', 'speed', 'defects', 'floors', 'regenerate', 'dev_run',
                                               'volatile_diff', 'scope')}

if __name__ == '__main__':
    sys.exit(main())
