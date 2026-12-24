#!/usr/bin/env python3
"""W5: timing from an event's end, and durations, measured. The rule tool of plan section 10 (commit 6), and the reruns of
section 3.

    reference     S1, B3: the engine against the exhaustive reference with end points, durations and the restriction (and the
                  facade against it, the public `with-end:` refusal included)
    served        S2: the served answer against the engine over the reduction, on the routes without derived steps, each part of
                  a partial answer included
    pruning       S2b: every C1 request and the aimed requests three ways (_PRUNE on; on with _PRUNE_ENDS off; off)
    coverage      S3: coverage and excluded records of end-read steps by their base concepts, by the evaluator's own SQL
    worlds        S4: every world of small generated cases, main claims and partial claims
    metamorphic   S5: explicit start points, wider bounds, a zero duration, and `during` against its start-and-end pair
    differential  S6: each derived-route request on S against the same request on a re-coded snapshot S'' (points re-coded)
    unresolved    U1, U2 alone (development, defects): budget-unresolved and order-uncertain rates, served, at the hosted
                  search budget; the ruled U1 and U2 are in the census report
    stress        U3: exposure-heavy generated patients, engine, per cell against its Clopper-Pearson bar
    unchanged     B1: every census, template and W4 alternatives answer against the merge base
    census        C1: the W5 census through the page's translator, the refusals, the Q23 and Q24 cells; C2's suites; U1, U2
    speed         L1, L2: ABBA by process against the merge base; each W5 request against k_g x its twin, per class; M1's
                  in-process digests
    scope         G1: `d61_measure.scope_w5_of`
    defects       every planted miss, each paired: its rule unplanted and planted on the same reduced input, in one run
    regenerate    B2: the reruns of groups A, C-H (W4's table) and W (W4's own reports by W4's own tool), under W5's VOLATILE
    dev_run       the development VOLATILE diff's runs (plan 4), never under verification/
    volatile_diff every leaf that differs between two runs of a producer, classed by W5's table

Independence (plan 10): the evaluators never call the code they check. S2's, S2b's and S3's loaders read the snapshot with their own
SQL and the request as sent (never `_step_concepts`, `_load_events`, `_prune` or `_comparability`); the evaluator reads which steps
are end-read itself (`ended_of`, never `trajectory_graph.ended_steps`); S1's reference is `trajectory_graph_reference` (the
restriction natively, no name); S4's truth is `trajectory_graph_worlds`; S6's reference is the unchanged route machinery on a snapshot
whose point records no longer carry the end-read concepts. The code under test is loaded by name at run time (`importlib`), never
imported by statement here. W4's tool is imported for its helpers (it imports none of the code under test either).

Data. Development: the page cohort, seeds 4601 and 5201-5203, the labels `w5-dev` and `w5-stress-dev`. Ruled (the coordinator's job,
never the implementer's): seeds 8001-8030, extended in order through 8060 while a floor is unmet, and the labels `w5-rule`,
`w5-defects-rule` and `w5-stress-rule`; refused without `--ruled`, and only `--ruled` writes under `verification/`. The spent ruled
blocks of D61, the reserve and W4, and the ruled labels of D61 and W4, are refused in every mode.

Pre-freeze corrections (the coordinator's record, 2026-12-23):
- S1 also draws review-core-1 finding 3's shape (an ordered plain step beside an `any` end-read step, overlapping starts), and its
  ruled size is 60,000. `coupled_ignores_ended` is S1's; S4 reports it but is not relied on (1 of 8,000), and S4 is not an
  independent guard for D30/D31.
- S4's truth query keeps the restriction through d61's one-relation question (`duration: {min: 0}` on every kept end-read step).
- L2 (b) is timed with perf_counter around the call (sub-millisecond), never the whole-millisecond elapsed_ms; k_g frozen at STOP 5.
- S2 on the real page requests: (i) a refusal W5 does not add (the start twin refused alike) is counted, as census counts it, not
  failed; (ii) the partial check never ran on the page (every sampled request derived or index-simplified): the sample leaves out
  derived requests, takes unindexed ones first, and part-checks a simplified request without its block; (iii) c1's probe was
  vacuous (a relation to an end is implied in time; only the restriction shows a drop): it now targets a step whose only end read
  is H -> its end.
- STOP 7 (development inputs): S6 names two differences re-coding makes by design, not barred: the same complete `none` proved by
  the candidate filter on S'' only (the prune reads a with-end name through its base summaries), and end-read steps uncovered on S''
  only (coverage reads base concepts, points included). S5 (iii) also writes min 0 into a duration without one; S5 (iv) also asks a
  boundary twin (a B start at or just past A's end + grace). B1 reads a step listing alternatives as never anchor-identical (d61's
  pair lookup cannot hash a list). L2 lists a request refused like its start twin instead of barring it.
- The rule review (review-rules.md, all eleven accepted): L2 leaves out a request refused like its start twin (`l2_entries`, served
  once before timing) and samples the point set per class so that no class is empty; K_G is withdrawn for re-ruling on this tool's
  own entries. The point set and the slow set's non-index half use a window from birth to 2 years (every page patient followed),
  with an S2 floor on decided results without an index block. S5 (ii) skips excluded patients and asks a request that is not
  all-any and unrelaxed in its all-any unrelaxed form without its index block (`ii_form`). S2b asks a negative median as "at most k
  after", no min. `defects` runs S1 at 60,000. U3_DEV_COUNTS are STOP 2's. C1 must catch `ended_name_on_points`. `--ruled` takes
  the page and 8001-8060 only and writes only its own report's path. S1's cases floor counts drawn cases.
- K_G re-ruled (coordinator, 2026-12-24) by the plan's formula, 1.5 x each class's largest development ratio in this tool's own
  unplanted `speed` run without K_G (speed-b2.json, result_sha256 7cbadc7b74837f55c758ab7ba8f62754767255c5181860fc8244c9821328dade):
  plain end point 1.74, duration 1.675, while taking via ends 1.567, first/last end-read 1.70, index window 2.325, partial 2.103.
- review-rules R1 (re-check): the defects job runs S6 at 120 drawn requests per route (was 20; 7 caught at 60), so `witness_family_unnamed` is
  caught with margin on the three defects seeds.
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

MINUTE = 60_000_000
DAY_MINUTES = 1440
NAMES = ('reference', 'served', 'pruning', 'coverage', 'worlds', 'metamorphic', 'differential', 'stress', 'unchanged', 'census',
         'speed', 'defects', 'regeneration')       # the 13 reports (`d61_measure.W5_REPORTS`); U1 and U2 are in the census report
REPORTS = {k: f'verification/w5-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w5-{k}-1.0' for k in (*NAMES, 'unresolved')}   # `unresolved` (development, defects) writes only to --output
RULED_SEEDS = tuple(range(8001, 8031))
RULED_EXTENSION = tuple(range(8031, 8061))
RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL = 'w5-rule', 'w5-defects-rule', 'w5-stress-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL)
DEV_LABEL, DEV_STRESS_LABEL = 'w5-dev', 'w5-stress-dev'
DEV_COHORTS = 'page,4601,5201-5203'
NODE_DEFAULT = w4.NODE_DEFAULT
HOSTED_SEARCH_BUDGET = 1000
L2_BAR_MS = 190                  # the hosted 2 s kill / x7 (ids3) / 1.5 margin, on each request's median main elapsed_ms
L1_BAR = 1.05
LOAD_MAX = 3.0
SPEED_REFUSED = 3
DECIDED = ('exact', 'possible', 'relaxed', 'none')
WINDOW_RULES = w4.WINDOW_RULES
ENDED_PREFIX_TEXT = 'with-end:'  # the store's reserved prefix (plan 2.3), as the evaluator reads it


def _spent():
    """The ruled blocks and labels of earlier increments, refused in every mode (plan 6): D61's (its arms and extension), the
    reserve, and W4's; read from their own tools so that no number or label of theirs is written here."""
    import d61_measure as d61
    blocks = [(d61.RULED_SEEDS[0], d61.RULED_SEEDS[-1]), (7801, 7860), (w4.RULED_SEEDS[0], w4.RULED_EXTENSION[-1])]
    return blocks, tuple(d61.RULED_LABELS) + tuple(w4.RULED_LABELS)


# --- seeds, labels, outputs: the ruled ones only with --ruled -----------------------------------------------------------------

def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def is_spent_seed(seed):
    return isinstance(seed, int) and any(a <= seed <= b for a, b in _spent()[0])


cohorts_of = w4.cohorts_of


def check_cohorts(cohorts, ruled=False):
    """The cohorts a run may name: W5's ruled seeds (8001-8060) only with --ruled; a spent block (D61's, the reserve, W4's) never."""
    spent = [c for c in cohorts if is_spent_seed(c)]
    if spent:
        raise SystemExit(f'seeds {spent} belong to a spent ruled block of an earlier increment; W5 never runs them')
    if not ruled and any(is_ruled_seed(c) for c in cohorts):
        raise SystemExit('seeds 8001-8060 are W5\'s ruled seeds; they run only with --ruled')
    if ruled:          # review-rules 10: a ruled run takes the page and W5's ruled seeds only (never a development seed)
        other = [c for c in cohorts if c != 'page' and not is_ruled_seed(c)]
        if other:
            raise SystemExit(f'--ruled takes the page and seeds 8001-8060 only, not {other}')
    return cohorts


def check_extension(extension, ruled=False):
    """The extension seeds: with --ruled, 8031-8060 only (review-rules 10)."""
    out = check_cohorts(extension, ruled)
    if ruled and any(c not in RULED_EXTENSION for c in out):
        raise SystemExit(f'--ruled extends through 8031-8060 only, not {[c for c in out if c not in RULED_EXTENSION]}')
    return out


def check_label(label, ruled=False, allowed=None):
    """A ruled label needs --ruled, and --ruled takes only the ruled labels (`allowed`: the ones this command may take); an
    earlier increment's ruled label is refused in every mode."""
    if label in _spent()[1]:
        raise SystemExit(f'{label} is an earlier increment\'s ruled label; W5 never draws from it')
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
        if inside and Path(out).resolve() != (ROOT / REPORTS[name]).resolve():
            raise SystemExit(f'{name}: under verification/ a ruled run writes {REPORTS[name]} only (review-rules 10)')
        return out
    if ruled:
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS[name]})')


write = w4.write

# Every repository file W5's rule reports depend on: the code under test, the served path and the page code the requests come from,
# the request writers, the references and harnesses, W4's tool (imported for its helpers) and this tool. A test holds that every
# repository module a small run loads is listed.
W5_FILES = (
    'tools/w5_measure.py', 'tools/w4_measure.py', 'tools/d61_measure.py', 'tools/d52_measure.py', 'tools/e3d_measure.py',
    'tools/e0_measure.py',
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
                  'defects': ('/table/*/*/seconds',)}


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in W5_FILES if (ROOT / f).is_file()}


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


# --- the evaluator's own reading of W5's request form (plan 2.1, 2.2): never `trajectory_graph.ended_steps` ----------------------

def ended_of(query):
    """The steps whose end the request reads: named by a relation point "end", or carrying a duration (plan 2.2). A `during`
    makes no step end-read; an explicit "start" reads no end (assumption 9)."""
    out = {s['id'] for s in query.get('steps', ()) if 'duration' in s}
    for r in query.get('relations', ()):
        if r.get('kind') != 'after':
            continue
        for side in ('from', 'to'):
            if r.get(side + '_point') == 'end' and r[side] not in ('START', 'END'):
                out.add(r[side])
    return out


def reads_end(query):
    return bool(ended_of(query))


def has_end_point(query):
    return any(r.get('from_point') == 'end' or r.get('to_point') == 'end' for r in query.get('relations', ()))


def has_duration(query):
    return any('duration' in s for s in query.get('steps', ()))


def while_taking_pairs(query):
    """The step pairs related through a start and an end of one step (both `after`, the step's start read by one and its end by
    another, in either direction): the "while taking" class (plan 5 S1, L2)."""
    reads = defaultdict(set)
    for r in query.get('relations', ()):
        if r.get('kind') != 'after' or 'START' in (r['from'], r['to']) or 'END' in (r['from'], r['to']):
            continue
        pair = frozenset((r['from'], r['to']))
        for side in ('from', 'to'):
            reads[(pair, r[side])].add(r.get(side + '_point', 'start'))
    return {pair for (pair, _), points in reads.items() if points == {'start', 'end'}}


def ordered_ended(query):
    """Whether a `first` or `last` step is end-read."""
    ends = ended_of(query)
    return any(s.get('occurrence', 'any') in ('first', 'last') for s in query.get('steps', ()) if s['id'] in ends)


def start_twin(query):
    """The request with every point read as a start and every duration dropped (L2's twin, U1's reported twin): no W5 key, so the
    merge base answers it too."""
    q = copy.deepcopy(query)
    for r in q.get('relations', ()):
        r.pop('from_point', None)
        r.pop('to_point', None)
    for s in q.get('steps', ()):
        s.pop('duration', None)
    return q


def spec_twin(spec):
    return {**spec, 'query': start_twin(spec['query'])}


def with_explicit_starts(query):
    """S5(i): every `after` relation's absent points written as "start", anchors included."""
    q = copy.deepcopy(query)
    for r in q.get('relations', ()):
        if r.get('kind') == 'after':
            r.setdefault('from_point', 'start')
            r.setdefault('to_point', 'start')
    return q


# --- planted misses (plan 5): each a `--plant NAME` switch, patched in this process only ---------------------------------------

# name -> (what it plants, the rules that run it, the rules that must catch it). `defects` runs each plant under each rule named,
# each rule also unplanted on the same input in the same run (paired, plan 5 "Common"); a plant is caught iff every rule that must
# catch it passes unplanted and fails planted. The first rule named is the plan's rule the plant is listed under; a second rule is
# required only where the plan says "must" (S4's anchor_identical_ended); the others are run and reported.
PLANTS = {
    # S1
    'end_as_start': ('every relation point "end" compiled as a start (engine)', ('reference',), ('reference',)),
    'points_kept': ('the restriction left out: an end-read step keeps its base concept, so points bind (engine and store)',
                    ('reference',), ('reference',)),
    'duration_ignored': ('a step\'s duration compiles to no constraint (engine)', ('reference',), ('reference',)),
    'end_low_from_start': ('certainty reads an end\'s low as its start\'s low (engine, `certain`)', ('reference',), ('reference',)),
    # S2
    'ended_name_on_points': ('the store tags a with-end name on every event carrying the base, points included (the tag ignores '
                             '"has an end")', ('served', 'census'), ('served', 'census')),     # C1 must catch it (review-rules 9)
    'ended_name_not_loaded': ('the store never adds a with-end name at load (end-read steps bind nothing)', ('served',), ('served',)),
    'prune_name_unmapped': ('execution_store._prune gives a with-end name no posting summary (every candidate pruned)', ('served',),
                            ('served',)),
    'widening_name_unmapped': ('41eb70b\'s _step_concepts: a widening on an end-read step is appended raw (with-end:<class>)',
                               ('served',), ('served',)),
    'simplify_drops_end_relation': ('index_simplify reads a hidden step\'s relation to a user step\'s end as one to its start (c1 '
                                    'may drop it)', ('served', 'worlds'), ('served',)),
    'merge_into_ended': ('index_simplify c2 merges a hidden step into an end-read user step', ('served', 'worlds'), ('served',)),
    'partial_drops_restriction': ('store_partial.restrict does not carry the restriction to a part (no duration {min: 0} on a kept '
                                  'step the full request end-reads)', ('served',), ('served',)),
    # S2b
    'end_gap_sense_flipped': ('_prune_plan tests each end gap with its sense flipped', ('pruning',), ('pruning',)),
    'end_low_from_end_high': ('_prune_plan reads an end\'s missing low as max_end_hi (the min half tested)', ('pruning',), ('pruning',)),
    # S3
    'coverage_by_name': ('coverage looked up under the with-end name, not its base concepts', ('coverage',), ('coverage',)),
    'exclusions_by_name': ('the excluded-records rule reads the with-end name, not its base concepts', ('coverage',), ('coverage',)),
    # S1 (review-core-1 finding 3). S1 at 60,000 is its catching rule; S4 reports it but is not relied on (1 failing case of 8,000 on
    # 798f0fc), and S4 is not an independent guard for D30/D31 (coordinator, 2026-12-23).
    'coupled_ignores_ended': ('D30\'s `_coupled` never counts an `any` end-read step (a with-end name) as able to bind an ordered '
                              'step\'s event (engine)', ('reference',), ('reference',)),
    # S4
    'anchor_identical_ended': ('store_partial.anchor_identical fixes an end-read step as the period\'s own event', ('worlds',),
                               ('worlds',)),
    # S5
    'explicit_start_as_end': ('an explicit "start" point compiled as an end (engine)', ('metamorphic',), ('metamorphic',)),
    'duration_max_open': ('a duration with a max and no min compiles with no upper bound (engine)', ('metamorphic',),
                          ('metamorphic',)),
    'min_zero_strict': ('a duration min of 0 compiles as 1 (engine)', ('metamorphic',), ('metamorphic',)),
    'during_twin_off_by_grace': ('`during` compiles its grace one unit wider (engine)', ('metamorphic',), ('metamorphic',)),
    # S6
    'coupling_without_ended_name': ('derive_patient re-tags with-end names by base concept, points included (the derived routes\' '
                                    'documents ignore "has an end")', ('differential',), ('differential',)),
    'witness_family_unnamed': ('the counts post-pass reads a first or last step\'s family by its base concept (points included)',
                               ('differential',), ('differential',)),
    # U1, U2, U3
    'search_budget_one': ('every request that reads an end runs at search budget 1 (served)', ('unresolved',), ('unresolved',)),
    'order_certain_never': ('every end-read first or last target is treated as order-uncertain (served)', ('unresolved',),
                            ('unresolved',)),
    'search_budget_tenth': ('every request that reads an end gets a tenth of its search budget (engine)', ('stress',), ('stress',)),
    # B1
    'ended_always': ('every step is treated as end-read (trajectory_graph.ended_steps)', ('unchanged',), ('unchanged',)),
    'during_reads_as_ended': ('a `during` source gets the restriction (trajectory_graph.ended_steps)', ('unchanged',), ('unchanged',)),
    'context_key_always': ('the match context gains a key on every answer', ('unchanged',), ('unchanged',)),
    # C2
    'page_stop_as_start': ('the page\'s own matcher reads a stop as a start', ('census',), ('census',)),
    # L2
    'end_path_slowed': ('a request that reads an end runs its match three times (store_conditions.match)', ('speed',), ('speed',)),
}
_RECORDED = []         # the with-end entries the plants that need them saw compiled (coverage and exclusions)


def strip_ended(concept):
    return concept[len(ENDED_PREFIX_TEXT):] if type(concept) is str and concept.startswith(ENDED_PREFIX_TEXT) else concept


def _step_concepts_41eb70b(ES, TG):
    """`execution_store._step_concepts` as at 41eb70b (W5's merge base): a widening is appended raw, so a with-end widening name
    reaches `_known` (plan 2.4, finding 1)."""
    def step_concepts(query, alternatives=None):
        alternatives = alternatives or {}
        out = {s['id']: (list(alternatives[s['concept']]) if type(s['concept']) is str and s['concept'] in alternatives
                         else sorted(s['concept']) if type(s['concept']) is list else [s['concept']]) for s in query['steps']}
        for _, chosen in TG.relaxation_sets(query):
            for x in chosen:
                if x['kind'] == 'widen_concept' and x['concept'] not in out[x['step']]:
                    out[x['step']].append(x['concept'])
        return out
    return step_concepts


def _compile_wrapped(TG, rewrite):
    """A `compile_constraints` that rewrites each compiled constraint: `rewrite(c, by_id)` returns a constraint or None (dropped);
    `by_id` holds the relations the constraints were compiled from."""
    real = TG.compile_constraints

    def compile_constraints(query, relations):
        by_id = {r['id']: r for r in relations}
        return [x for x in (rewrite(c, by_id, query) for c in real(query, relations)) if x is not None]
    return compile_constraints


def _relation_of(c, by_id):
    r = by_id.get(c.source)
    return r if r is not None and r.get('kind') == 'after' else None


@contextlib.contextmanager
def planted(name):
    """The planted miss `name` in force (None: nothing planted). Each patches module attributes of the code under test, read at
    call time by every caller, and restores them after."""
    if name is None:
        yield
        return
    if name not in PLANTS:
        raise SystemExit(f'unknown plant {name}; one of {", ".join(PLANTS)}')
    from unittest import mock
    patches = []

    def patch(target, attr, new, create=False):
        patches.append(mock.patch.object(target, attr, new, create=create))

    TG, ES = tg(), es()
    C = TG.Constraint
    if name == 'end_as_start':
        def rewrite(c, by_id, query):
            r = _relation_of(c, by_id)
            if r is None:
                return c
            x = (c.x[0], 's') if c.x[1] == 'f' else c.x
            y = (c.y[0], 's') if c.y[1] == 'f' else c.y
            return C(x, y, c.lo, c.hi, c.source)
        patch(TG, 'compile_constraints', _compile_wrapped(TG, rewrite))
    elif name == 'duration_ignored':
        patch(TG, 'compile_constraints', _compile_wrapped(TG, lambda c, by_id, q: None if str(c.source).startswith('duration:') else c))
    elif name == 'duration_max_open':
        def rewrite(c, by_id, query):
            if not str(c.source).startswith('duration:'):
                return c
            step = next(s for s in query['steps'] if s['id'] == c.source[len('duration:'):])
            return C(c.x, c.y, c.lo, TG.INF, c.source) if 'min' not in step['duration'] else c
        patch(TG, 'compile_constraints', _compile_wrapped(TG, rewrite))
    elif name == 'min_zero_strict':
        patch(TG, 'compile_constraints', _compile_wrapped(
            TG, lambda c, by_id, q: C(c.x, c.y, 1, c.hi, c.source) if str(c.source).startswith('duration:') and c.lo == 0 else c))
    elif name == 'explicit_start_as_end':
        def rewrite(c, by_id, query):
            r = _relation_of(c, by_id)
            if r is None:
                return c
            x = (c.x[0], 'f') if r.get('from_point') == 'start' and c.x[0] not in TG.ANCHORS else c.x
            y = (c.y[0], 'f') if r.get('to_point') == 'start' and c.y[0] not in TG.ANCHORS else c.y
            return C(x, y, c.lo, c.hi, c.source)
        patch(TG, 'compile_constraints', _compile_wrapped(TG, rewrite))
    elif name == 'during_twin_off_by_grace':
        def rewrite(c, by_id, query):
            r = by_id.get(c.source)
            if r is not None and r.get('kind') == 'during' and c.x[1] == 'f':
                return C(c.x, c.y, c.lo, c.hi + 1, c.source)
            return c
        patch(TG, 'compile_constraints', _compile_wrapped(TG, rewrite))
    elif name == 'points_kept':
        real = TG.applied

        def applied(query, relaxations):
            concepts, relations = real(query, relaxations)
            return {k: strip_ended(v) for k, v in concepts.items()}, relations
        patch(TG, 'applied', applied)
    elif name == 'coupled_ignores_ended':
        if not hasattr(TG, '_coupled'):
            raise SystemExit('coupled_ignores_ended: trajectory_graph has no `_coupled`; bind the plant')
        real = TG._coupled

        def coupled(plan, s, targets, step_ids):
            kept = [t for t in step_ids if not (plan.occurrence[t] == 'any' and type(plan.concepts[t]) is str
                                                and plan.concepts[t].startswith(ENDED_PREFIX_TEXT))]
            return real(plan, s, targets, kept)
        patch(TG, '_coupled', coupled)
    elif name == 'end_low_from_start':
        real = TG.certain

        def certain(c, binding, times):
            if not real(c, binding, times):
                return False
            if c.x[1] == 'f' and c.x[0] not in TG.ANCHORS and times.gap(binding[c.x[0]].sv, TG._var(c.y, binding)) > c.hi:
                return False
            if c.y[1] == 'f' and c.y[0] not in TG.ANCHORS and -times.gap(binding[c.y[0]].sv, TG._var(c.x, binding)) < c.lo:
                return False
            return True
        patch(TG, 'certain', certain)
    elif name in ('ended_name_on_points', 'ended_name_not_loaded'):
        real = ES.with_alternative_names
        Ended = ES.Ended
        if name == 'ended_name_on_points':
            patch(ES, 'with_alternative_names',
                  lambda loaded, alternatives: real(loaded, {n: tuple(a) for n, a in (alternatives or {}).items()}))
        else:
            patch(ES, 'with_alternative_names',
                  lambda loaded, alternatives: real(loaded, {n: a for n, a in (alternatives or {}).items() if type(a) is not Ended}))
    elif name == 'prune_name_unmapped':
        real = ES._prune
        Ended = ES.Ended

        def prune(*a, **k):
            if k.get('alternatives'):
                k = {**k, 'alternatives': {n: v for n, v in k['alternatives'].items() if type(v) is not Ended}}
            return real(*a, **k)
        patch(ES, '_prune', prune)
    elif name == 'widening_name_unmapped':
        patch(ES, '_step_concepts', _step_concepts_41eb70b(ES, TG))
    elif name == 'simplify_drops_end_relation':
        simp = code('index_simplify')
        real = simp.simplify

        def simplify(store, query, conditions, index, windows, found):
            hidden = {x['step'] for x in ((index or {}).get('start'), (index or {}).get('end')) if x}
            stripped = {}
            q = copy.deepcopy(query)
            for r in q.get('relations', []):
                if r.get('kind') == 'after' and r['from'] in hidden and 'max' not in r and r.get('to_point') == 'end':
                    stripped[r['id']] = r.pop('to_point')
            out = real(store, q, conditions, index, windows, found)
            for r in out['query'].get('relations', []):        # a relation the rewrites kept keeps its point
                if r['id'] in stripped:
                    r['to_point'] = stripped[r['id']]
            return out
        patch(simp, 'simplify', simplify)
    elif name == 'merge_into_ended':
        simp = code('index_simplify')
        if not hasattr(simp, '_ended'):
            raise SystemExit('merge_into_ended: index_simplify has no `_ended` helper (plan 2.5 c2 gate); bind the plant to it')
        patch(simp, '_ended', lambda query: set())
    elif name == 'anchor_identical_ended':
        sp_ = code('patterns.store_partial')
        if 'anchor_identical_ended' in getattr(sp_, 'DEFECTS', ()):
            patch(sp_, '_DEFECT', 'anchor_identical_ended')
        elif hasattr(sp_, '_ended_steps'):
            real = sp_.anchor_identical
            patch(sp_, 'anchor_identical',
                  lambda query, conditions, hidden: real(start_twin(query), conditions, hidden))
        else:
            raise SystemExit('anchor_identical_ended: store_partial has neither the defect nor `_ended_steps`; bind the plant')
    elif name == 'partial_drops_restriction':
        sp_ = code('patterns.store_partial')
        real = sp_.restrict

        def restrict(query, conditions, keep, fixed):
            sub, cond = real(query, conditions, keep, fixed)
            own = {s['id']: s for s in query['steps']}
            sub = {**sub, 'steps': [({k: v for k, v in s.items() if k != 'duration'} if 'duration' in s and 'duration' not in own[s['id']]
                                     else s) for s in sub['steps']]}
            return sub, cond
        patch(sp_, 'restrict', restrict)
    elif name in ('end_gap_sense_flipped', 'end_low_from_end_high'):
        if name == 'end_low_from_end_high':
            patch(ES, '_SUMMARY', {**ES._SUMMARY, ('f', 'lo'): ES._SUMMARY[('f', 'hi')]})
        else:
            real = ES._prune_plan
            end = ES._SUMMARY[('f', 'hi')]

            def prune_plan(pq, ends=None):
                return [(steps, pairs, tuple((cx, ex, cy, ey, k, -sense) if end in (ex, ey) else (cx, ex, cy, ey, k, sense)
                                             for cx, ex, cy, ey, k, sense in gaps)) for steps, pairs, gaps in real(pq, ends)]
            patch(ES, '_prune_plan', prune_plan)
    elif name in ('coverage_by_name', 'exclusions_by_name'):
        real_compile = ES.compile_alternatives
        Ended = ES.Ended

        def compile_(query):
            out = real_compile(query)
            _RECORDED.extend((n, tuple(a)) for n, a in out[1].items() if type(a) is Ended)
            return out
        patch(ES, 'compile_alternatives', compile_)

        def rename(per_step):
            out = {}
            for sid, cs in per_step.items():
                cs = list(cs)
                for n, bases in _RECORDED:
                    if bases and set(bases) <= set(cs):
                        cs = [c for c in cs if c not in bases] + [n]
                out[sid] = cs
            return out
        if name == 'coverage_by_name':
            cc = code('patterns.store_conditions_coded')
            real_es, real_cc = ES._comparability, cc._comparability
            patch(ES, '_comparability', lambda store, per_step, *a, **k: real_es(store, rename(per_step), *a, **k))
            patch(cc, '_comparability', lambda store, per_step, *a, **k: real_cc(store, rename(per_step), *a, **k))
        else:
            real_ex = ES._excluded_starts
            patch(ES, '_excluded_starts', lambda store, query, per_step, *a, **k: real_ex(store, query, rename(per_step), *a, **k))
    elif name == 'coupling_without_ended_name':
        Ended = ES.Ended
        for module_name in ('patterns.execution_store', 'patterns.store_conditions_relative', 'patterns.store_conditions_gene'):
            module = code(module_name)
            real = module.derive_patient

            def derive(request, pid, window, events, mentions, *a, real=real, **k):
                names = {n: set(bases) for n, bases in (getattr(request, 'alternatives', None) or {}).items() if type(bases) is Ended}
                if names:
                    events = [{**e, 'concepts': sorted(set(e['concepts']) | {n for n, bases in names.items() if bases & set(e['concepts'])})}
                              for e in events]
                return real(request, pid, window, events, mentions, *a, **k)
            patch(module, 'derive_patient', derive)
    elif name == 'witness_family_unnamed':
        counts = code('patterns.store_conditions_counts')
        real = counts._witness

        def witness(pq, request, derived, binding, back, doc):
            plan = pq.plan()
            saved = plan.concepts
            plan.concepts = {s: strip_ended(c) for s, c in saved.items()}
            try:
                return real(pq, request, derived, binding, back, doc)
            finally:
                plan.concepts = saved
        patch(counts, '_witness', witness)
    elif name in ('search_budget_one', 'search_budget_tenth'):
        real = TG.PreparedQuery

        class Prepared(real):
            def __init__(self, query, *a, **k):
                if ended_of(query):
                    budget = query.get('search_budget', 40_000)
                    clone = type(query)(query)
                    clone['search_budget'] = 1 if name == 'search_budget_one' else max(1, budget // 10)
                    query = clone
                super().__init__(query, *a, **k)
        patch(TG, 'PreparedQuery', Prepared)
    elif name == 'order_certain_never':
        real = TG.match_prepared

        def match_prepared(pq, patient, trusted=False):
            out = real(pq, patient, trusted)
            query = getattr(pq, 'query', None) or {}
            if out.get('status') in ('exact', 'possible', 'relaxed') and ordered_ended(query):
                return {'patient_id': out['patient_id'], 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN'}
            return out
        patch(TG, 'match_prepared', match_prepared)
    elif name in ('ended_always', 'during_reads_as_ended'):
        real = TG.ended_steps
        if name == 'ended_always':
            patch(TG, 'ended_steps', lambda query: {s['id'] for s in query['steps']})
        else:
            patch(TG, 'ended_steps', lambda query: real(query) | {r['from'] for r in query.get('relations', []) if r.get('kind') == 'during'})
    elif name == 'context_key_always':
        real = ES.match_context

        def context(*a, **k):
            ctx, _ = real(*a, **k)
            ctx = {**ctx, 'ended': {}}
            return ctx, ES._digest(ctx)
        patch(ES, 'match_context', context)
    elif name == 'end_path_slowed':
        SC = sc()
        real_match = SC.match

        def slowed(store, query, *rest, **kw):
            if ended_of(query):
                for _ in range(2):
                    real_match(store, query, *rest, **kw)
            return real_match(store, query, *rest, **kw)
        patch(SC, 'match', slowed)
    elif name == 'page_stop_as_start':
        pass            # a page plant: `census` runs the parity suites with a preload that rewrites the page (PAGE_STOP_AS_START)
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()
        if name in ('coverage_by_name', 'exclusions_by_name'):
            _RECORDED.clear()


def plant_of(args, rule):
    """The plant a run puts in force, refused when the rule is not one that runs it (a plant is a test of its rule)."""
    name = getattr(args, 'plant', None)
    if name is not None and name not in PLANTS:
        raise SystemExit(f'unknown plant {name}; one of {", ".join(PLANTS)}')
    if name is not None and rule not in PLANTS[name][1] and not getattr(args, 'any_rule', False):
        raise SystemExit(f'{name} is run under {", ".join(PLANTS[name][1])}, not {rule} (pass --any-rule to run it anyway)')
    return name


# --- S1 (`reference`) and B3: the engine and the facade against the exhaustive reference -------------------------------------

# 'cases': the ruled size, 60,000 (coordinator, after review-core-1 finding 3: the thinnest D30/D31 mutant gave 10 at 20,000)
S1_FLOORS = {'cases': 60000, 'a from_point end': 8000, 'a to_point end': 2000, 'a duration': 4000,
             'first or last on an end-read step': 2000, 'the restriction excludes a point': 2000, 'shared variables': 1000,
             'the while-taking class': 500, 'extend_max on an end-point relation': 300, 'widen_concept on an end-read step': 300,
             'alternatives on an end-read step': 300, 'an ordered plain step beside an any end-read step of its concept': 1000,
             'a first or last step whose end only its duration reads': 1000}
PREFIX_EVERY = 25         # B3: every 25th case is also asked with a public `with-end:` concept on an end-read step


def with_w5(rng, q, p):
    """S1's W5 draws on `test_trajectory_graph.random_case`'s case, from the same `rng`, after it (finding 9: random_case itself is
    unchanged, so W4's group W reproduces): a point "end" on each non-anchor side of an `after` with probability 0.45, else an explicit
    "start" with 0.1 (an anchor side "start" with 0.05); a duration with 0.3 (probe 1's bounds); then, on the end-read steps,
    alternatives (0.15 each), a `widen_concept` to the other concept (moved there, or added, 0.5), and an `extend_max` on an end-point
    relation with a max (0.3, when the case has none). Before the alternatives (review-core-1 finding 3), with 0.25: a plain step
    moved onto an `any` end-read step's concept and made `first` or `last`, and two of that concept's events given overlapping
    start ranges, one of them with an end (`overlap_starts`), so the ordered step's target is uncertain and the end-read step can
    bind one of its possible targets. Then, with 0.15, a step made `first` or `last` with a duration (kept if it has one) and its
    concept's starts overlapped the same way (D30's end-read test reached through a duration alone). Concepts are carried by exposures and points alike (random_case's events)."""
    q = copy.deepcopy(q)
    for r in q['relations']:
        if r['kind'] != 'after':
            continue
        for side in ('from', 'to'):
            if r[side] in ('START', 'END'):
                if rng.random() < 0.05:
                    r[side + '_point'] = 'start'
            elif rng.random() < 0.45:
                r[side + '_point'] = 'end'
            elif rng.random() < 0.1:
                r[side + '_point'] = 'start'
    for s in q['steps']:
        if rng.random() < 0.3:
            lo, hi = rng.choice([None, 0, 3, 10]), rng.choice([None, 5, 20, 40])
            if lo is not None and hi is not None and hi < lo:
                hi = None
            s['duration'] = {**({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})} or {'min': 0}
    ends = sorted(ended_of(q))
    if rng.random() < 0.25:
        by_id = {s['id']: s for s in q['steps']}
        anys = [s for s in ends if by_id[s].get('occurrence', 'any') == 'any']
        plains = sorted(s for s in by_id if s not in ends)
        if anys and plains:
            e, o = rng.choice(anys), rng.choice(plains)
            by_id[o].update(concept=by_id[e]['concept'], occurrence=rng.choice(('first', 'last')))
            p = overlap_starts(rng, p, by_id[e]['concept'])
    if rng.random() < 0.15:
        o = rng.choice(q['steps'])
        o['occurrence'] = rng.choice(('first', 'last'))
        o.setdefault('duration', {'min': rng.choice((0, 0, 3))})
        p = overlap_starts(rng, p, o['concept'])
        ends = sorted(ended_of(q))
    for s in q['steps']:
        if s['id'] in ends and rng.random() < 0.15:
            s['concept'] = ['x', 'y']
    if ends and rng.random() < 0.5:
        sid = rng.choice(ends)
        own = next(s for s in q['steps'] if s['id'] == sid)['concept']
        other = 'y' if own == 'x' else 'x'
        widen = next((x for x in q['relaxations'] if x['kind'] == 'widen_concept'), None)
        if widen is None:
            q['relaxations'].append({'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': sid, 'concept': other})
        else:
            widen.update(step=sid, concept=other)
    if not any(x['kind'] == 'extend_max' for x in q['relaxations']) and rng.random() < 0.3:
        pool = [r for r in q['relations'] if r['kind'] == 'after' and r.get('max') is not None
                and 'end' in (r.get('from_point'), r.get('to_point'))]
        if pool:
            r = rng.choice(pool)
            q['relaxations'].append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'], 'max': r['max'] + 15})
    return q, p


def overlap_starts(rng, p, concept):
    """A copy of patient p in which two events carrying `concept` get overlapping start ranges
    [s, s+6] and [s+d, s+d+6] (d in 0-5), the first with a recorded end after both (D30's uncertain order, beside an event an
    end-read step can bind). p unchanged when fewer than two such events, or when any event names a shared variable (moving a
    range could leave one empty)."""
    if any(k.endswith('_var') for e in p['events'] for k in e):
        return p
    p = copy.deepcopy(p)
    pool = [e for e in p['events'] if concept in e['concepts']]
    if len(pool) < 2:
        return p
    a, b = rng.sample(pool, 2)
    s, d = rng.randint(0, 70), rng.randint(0, 5)
    a['start'], b['start'] = [s, s + 6], [s + d, s + d + 6]
    end = s + 12 + rng.randint(0, 20)
    a['end'] = [end, rng.choice([end, end + 5, None])]
    if 'end' in b and b['end'][0] < s + d + 6:
        del b['end']
    return p


def s1_case(rng):
    """One draw: `random_case(rng, shape, True)` unchanged, then `with_w5` from the same stream."""
    T = code('patterns.test_trajectory_graph')
    shape = rng.choice(('chain', 'tree', 'graph'))
    q, p = T.random_case(rng, shape, True)
    return with_w5(rng, q, p)


def carriers(concept):
    return set(concept) if type(concept) is list else {concept}


def coupled_shape(q):
    """Review-core-1 finding 3's shape: a `first` or `last` step that reads no end beside an `any` end-read step sharing a concept."""
    ends = ended_of(q)
    shared = set()
    for s in q['steps']:
        if s['id'] in ends and s.get('occurrence', 'any') == 'any':
            shared |= carriers(s['concept'])
    return any(s['id'] not in ends and s.get('occurrence', 'any') in ('first', 'last') and carriers(s['concept']) & shared
               for s in q['steps'])


def s1_features(q, p):
    """The floors a case counts toward, by the evaluator's own reading of the case."""
    ends = ended_of(q)
    steps = {s['id']: s for s in q['steps']}
    widened = defaultdict(set)
    for x in q['relaxations']:
        if x['kind'] == 'widen_concept':
            widened[x['step']].add(x['concept'])
    excluded = any(not ('end' in e) and (carriers(steps[s]['concept']) | widened[s]) & set(e['concepts'])
                   for s in ends for e in p['events'])
    end_relations = {r['id'] for r in q['relations'] if 'end' in (r.get('from_point'), r.get('to_point'))}
    return {'a from_point end': any(r.get('from_point') == 'end' for r in q['relations']),
            'a to_point end': any(r.get('to_point') == 'end' for r in q['relations']),
            'a duration': has_duration(q),
            'first or last on an end-read step': ordered_ended(q),
            'the restriction excludes a point': excluded,
            'shared variables': any('start_var' in e or 'end_var' in e for e in p['events']),
            'the while-taking class': bool(while_taking_pairs(q)),
            'extend_max on an end-point relation': any(x['kind'] == 'extend_max' and x['relation'] in end_relations
                                                       for x in q['relaxations']),
            'widen_concept on an end-read step': any(x['kind'] == 'widen_concept' and x['step'] in ends for x in q['relaxations']),
            'alternatives on an end-read step': any(type(steps[s]['concept']) is list for s in ends),
            'an ordered plain step beside an any end-read step of its concept': coupled_shape(q),
            'a first or last step whose end only its duration reads': any(
                s.get('occurrence', 'any') != 'any' and 'duration' in s and s['id'] not in ended_of({**q, 'steps': [
                    {k: v for k, v in x.items() if k != 'duration'} for x in q['steps']]}) for s in q['steps']),
            'explicit start points (reported)': any('start' in (r.get('from_point'), r.get('to_point')) for r in q['relations']),
            'a during beside an end read (reported)': bool(ends) and any(r['kind'] == 'during' for r in q['relations'])}


def refusal_of(error):
    return str(error).split(':')[0].strip()


def prefix_probe(q):
    """B3's public refusal (finding 3): the case with an end-read step's concept replaced by a `with-end:` name (as a plain dict, so
    never the store's own compiled query)."""
    ends = sorted(ended_of(q))
    if not ends:
        return None
    out = copy.deepcopy(q)
    for s in out['steps']:
        if s['id'] == ends[0]:
            s['concept'] = ENDED_PREFIX_TEXT + (s['concept'] if type(s['concept']) is str else s['concept'][0])
    return out


def reference_of(cases, label, quiet=True):
    """S1 and B3 over `cases` draws of `label`'s stream: status, the reference's view and every reported binding (`binding_reaches`)
    on every case, for the engine (`trajectory_graph.match`) and for the facade (`api.match_events`); and every 25th case's public
    `with-end:` probe refused RESERVED_CONCEPT_PREFIX by both."""
    T, ref, api = code('patterns.test_trajectory_graph'), code('patterns.trajectory_graph_reference'), code('patterns.api')
    TG = tg()
    rng = random.Random(f'w5/s1/{label}')
    features, statuses, fails, facade_fails, skipped, probes = Counter(), Counter(), [], [], Counter(), Counter()
    for k in range(cases):
        q, p = s1_case(rng)
        try:
            engine = TG.match(q, p)
        except ValueError as error:
            fails.append({'case': k, 'wrong': [f'a valid request refused: {refusal_of(error)}'], 'query': q})
            continue
        oracle = ref.match(q, p)
        statuses[engine['status']] += 1
        if engine['status'] == 'unresolved' and engine.get('reason') == 'SEARCH_BUDGET_EXHAUSTED':
            skipped['budget-unresolved (SEARCH_BUDGET_EXHAUSTED), as the engine tests skip them'] += 1
            continue
        for f, on in s1_features(q, p).items():
            features[f] += bool(on)
        wrong = []
        if T.differential_view(engine) != T.differential_view(oracle, reference=True):
            wrong.append('status or view differs from the reference')
        for certainty, relaxations, binding in T.reported_bindings(engine):
            chosen = [x for x in q['relaxations'] if x['id'] in relaxations]
            if not ref.binding_reaches(q, p, chosen, binding, certainty):
                wrong.append(f'a reported {certainty} binding does not reach its certainty')
        if wrong:
            fails.append({'case': k, 'wrong': wrong, 'query': q, 'patient': p} if len(fails) < 5 else {'case': k, 'wrong': wrong})
        facade = api.match_events(q, [p])['results'][0]
        if T.differential_view(facade) != T.differential_view(oracle, reference=True):
            facade_fails.append(k)
        if k % PREFIX_EVERY == 0:
            probe = prefix_probe(q)
            if probe is not None:
                probes['asked'] += 1
                for who, call in (('engine', lambda: TG.match(probe, p)), ('facade', lambda: api.match_events(probe, [p]))):
                    try:
                        call()
                        got = None
                    except ValueError as error:
                        got = refusal_of(error)
                    if got != 'RESERVED_CONCEPT_PREFIX':
                        probes[f'{who}: not refused RESERVED_CONCEPT_PREFIX'] += 1
                        facade_fails.append(f'{k}: {who} prefix probe gave {got}')
        if not quiet and (k + 1) % 5000 == 0:
            print(f'reference: {k + 1} cases, {len(fails)} failing', file=sys.stderr, flush=True)
    decided = cases - sum(skipped.values())
    features['cases'] = cases          # review-rules 11: drawn cases (W4's reading); the budget skips are reported beside it
    floors, short = floors_of(features, S1_FLOORS)
    return {'label': label, 'cases': cases, 'compared': decided, 'skipped': dict(skipped), 'statuses': dict(sorted(statuses.items())),
            'features': dict(sorted(features.items())), 'floors': floors, 'floors_short': short,
            's1_failing_cases': len(fails), 'examples': fails[:5], 'b3_prefix_probes': dict(probes),
            'b3_facade_failing_cases': len(facade_fails), 'b3_facade_examples': facade_fails[:10],
            'failure_total': len(fails) + len(facade_fails)}


def reference(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    with planted(plant_of(args, 'reference')):
        report = reference_of(args.cases or (S1_FLOORS['cases'] if args.ruled else 2000), label, quiet=False)
    if not getattr(args, '_nowrite', False):
        census = w4.api_census_unchanged(node_of(args))
        report['b3_test_api_census'] = census
        report['failure_total'] += 0 if census['ok'] else 1
    if not args.ruled:
        report['floors_note'] = 'development size: the floors are the ruled ones, read at the cases drawn'
    return finish(args, 'reference', report, started)


# --- the cohorts: a served store per cohort and its W5 requests ----------------------------------------------------------------

page_cohort = w4.page_cohort
REQUEST_SETS = {'page': ('census',), 'seed': ('census', 'point')}


def requests_of(path, node, which):
    """The W5 requests of a cohort, as the page sends them: `census` (C1, `w5_requests.cjs`: the end-point and duration variants of
    the census definitions, the templates with an end point, the Blank chains via ends, the Allen forms and presets, the index
    shape, the refusals), or from `w5_rule_requests.cjs`: `point` (the census definitions under a window from birth to 2 years, so
    with no index block), `hosted` (M1's four shapes) or `slow` (L2's "while taking" chains via ends). Each answered case but the
    refusal probes reads an end (checked by the evaluator's own `ended_of`)."""
    script = 'w5_requests.cjs' if which == 'census' else 'w5_rule_requests.cjs'
    argv = [node, str(ROOT / 'demos/mockups' / script), '--cohort', str(path)] + ([] if which == 'census' else ['--set', which])
    out = json.loads(subprocess.run(argv, check=True, cwd=ROOT, capture_output=True, text=True).stdout)
    for c in out['cases']:
        if not reads_end(c['query']) and not c.get('probe'):
            raise SystemExit(f'{script}: {c["name"]} reads no end')
    return out


def load_cohorts(names, node, tmp, sets=None):
    """[w4.Cohort]: the page cohort with C1's census, each generated seed with `census` + `point`. A body another case already sends
    is asked once (`duplicates`)."""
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


def extend_while_short(names, extension, node, run, short, sets=None, prefix='w5-'):
    """Every declared cohort, then the extension seeds in order while `short()` (a floor unmet). Returns (used, extended)."""
    used, extended = [], []
    with tempfile.TemporaryDirectory(prefix=prefix) as tmp:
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


def served_safely(cohort, spec, fails, examples, what):
    """(answer, code) of a served request; an internal error is counted as a failure of the rule (never a skip)."""
    try:
        return cohort.served(spec)
    except Exception as error:
        fails['internal error'] += 1
        examples.append([cohort.name, what, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
        return None, 'internal'


# --- C1's prediction, shared by S2 and C1: the refusal a request should get, read from the request alone -----------------------

VALUE_KEYS = w4.VALUE_KEYS


def predicted(spec):
    """The refusal a request should get (None: answered), read from the request alone (plan 2.1, 2.4, 2.5): a hidden step that is
    end-read (INDEX_END_UNSUPPORTED); an end-read step with an Nth occurrence (NTH_STEP_HAS_NO_END) or another condition entry
    (END_ON_CONDITIONED_STEP); a public `with-end:` concept in a request that reads an end (RESERVED_CONCEPT_PREFIX); a point other
    than "start" or "end" (INVALID_RELATION_POINT), "end" on an anchor (POINT_ON_ANCHOR), a malformed duration (INVALID_DURATION);
    otherwise W4's prediction (alternatives)."""
    query, conditions, index = spec['query'], spec.get('conditions') or {}, spec.get('index') or {}
    for r in query.get('relations', ()):
        for side in ('from', 'to'):
            point = r.get(side + '_point')
            if point is None:
                continue
            if r.get('kind') != 'after':
                return 'INVALID_RELATION_FIELDS'
            if point not in ('start', 'end'):
                return 'INVALID_RELATION_POINT'
            if point == 'end' and r[side] in ('START', 'END'):
                return 'POINT_ON_ANCHOR'
    for s in query.get('steps', ()):
        if 'duration' in s:
            d = s['duration']
            if isinstance(d, dict) and any(type(v) is not int for v in d.values()):
                return 'TIME_MUST_BE_WHOLE_MINUTES'      # store_trajectory.check_request, before the engine (by: server)
            if not (isinstance(d, dict) and d and set(d) <= {'min', 'max'} and all(type(v) is int and v >= 0 for v in d.values())
                    and d.get('min', 0) <= d.get('max', d.get('min', 0))):
                return 'INVALID_DURATION'
    ends = ended_of(query)
    if ends:
        named = [c for s in query['steps'] for c in flat(s['concept'])]
        named += [x.get('concept') for x in [*query.get('relaxations', []), *(conditions.get('relaxations') or [])] if isinstance(x, dict)]
        if any(type(c) is str and c.startswith(ENDED_PREFIX_TEXT) for c in named):
            return 'RESERVED_CONCEPT_PREFIX'
        hidden = {x['step'] for x in (index.get('start'), index.get('end')) if isinstance(x, dict)}
        if hidden & ends:
            return 'INDEX_END_UNSUPPORTED'
        cond_steps = conditions.get('steps') or {}
        for sid in sorted(ends):
            raw = cond_steps.get(sid) or {}
            if 'occurrence' in raw:
                return 'NTH_STEP_HAS_NO_END'
            if raw:
                return 'END_ON_CONDITIONED_STEP'
            if any(c.startswith('gene:') for s in query['steps'] if s['id'] == sid for c in flat(s['concept'])):
                return 'END_ON_CONDITIONED_STEP'
    return w4.predicted(spec)


# --- S2 (`served`): the served answer against the engine over the reduction ---------------------------------------------------

S2_FLOORS = {'decided patient-results': 5000, 'exact with an end point': 500, 'exact with a duration': 300, 'relaxed': 200,
             'decided with widen_concept on an end-read step, stated': 100, 'decided with widen_concept on an end-read step, coded': 100,
             'under an index block': 200, 'decided without an index block': 200, 'on the no-conditions path': 100, 'parts that dropped an end relation': 200,
             'patient-results where the unrestricted engine differs': 200}
PARTIAL_PER_COHORT = 40        # S2's partial checks: requests per cohort with `partial: true` (a fixed sample, by name)
UNRESTRICTED_UNTIL = 2         # the unrestricted engine is run until its floor is reached this many times over (a non-vacuity count)


def query_micros(query):
    """The page's query on the store's clock (the evaluator's own conversion): W4's, plus each step's duration bounds."""
    q = w4.query_micros(query)
    for s in q.get('steps', ()):
        for k in ('min', 'max'):
            if k in s.get('duration', {}):
                s['duration'][k] *= MINUTE
    return q


def reduce_ends(query):
    """The end-read half of S2's reduction (plan 5 S2): each end-read step asks for a fresh concept E, and each widening on it for a
    fresh concept, carried by every event **with an end** (end_lo not null, the evaluator's SQL) that carries the step's concept (or
    one of its alternatives) or the widening's. Returns (query, {E: base concepts}). The rest (lists elsewhere, value tags) is W4's
    reduction, applied after."""
    q = copy.deepcopy(query)
    ends = ended_of(q)
    units = {}
    for s in q['steps']:
        if s['id'] in ends:
            e = f'w5:E/{s["id"]}'
            units[e] = carriers(s['concept'])
            s['concept'] = e
    for k, x in enumerate(q.get('relaxations', [])):
        if x.get('kind') == 'widen_concept' and x.get('step') in ends:
            e = f'w5:E/{x["step"]}/{k}'
            units[e] = carriers(x['concept'])
            x['concept'] = e
    return q, units


def reduce_w5(query, conditions):
    """(reduced query, ended units, W4's units, W4's tags, kinds left out)."""
    q, ended = reduce_ends(query)
    q, units, tags, kinds = w4.reduce_request(q, conditions)
    return q, ended, units, tags, kinds


def wanted_of(query):
    return w4.wanted_of(query)


def engine_patient(snap, pid, window, wanted, units, tags, kinds, ended, points_too=False):
    """The patient as the engine reads the reduced request: W4's reader (`w4.engine_patient`: each kept event listing the wanted
    concepts it carries, U where it carries an alternative, T where a reading meets the tag), plus each ended unit E on each kept
    event **with an end** carrying one of E's base concepts (`points_too`: on points as well, for the unrestricted count)."""
    idx = snap.idx[pid]
    linked = idx in snap.linked
    events = []
    for row in snap.events.get(idx, ()):
        eid, kind, elo = row[0], row[1], row[5]
        if kind in kinds:
            continue
        carried = snap.carried.get((idx, eid), set())
        cs = (carried & wanted) | {u for u, alts in units.items() if carried & alts}
        cs |= {t for t, (concept, condition) in tags.items() if snap.meets(idx, eid, concept, condition)}
        if elo is not None or points_too:
            cs |= {u for u, bases in ended.items() if carried & bases}
        if not cs and not linked:
            continue
        events.append(_event_of(row, sorted(cs)))
    return {'patient_id': pid, 'window': window, 'events': events}


def _event_of(row, concepts):
    eid, kind, _source, slo, shi, elo, ehi, sv, fv, proper = row
    e = {'id': eid, 'concepts': concepts, 'start': [slo, shi]}
    if sv is not None:
        e['start_var'] = sv
    if elo is not None:
        e['end'] = [elo, ehi]
        if fv is not None:
            e['end_var'] = fv
        if proper:
            e['proper'] = True
    return e


def anchor_steps_w5(query, conditions, hidden):
    """The anchor-identical steps as W5 reads them (plan 2.5): D61's, less every end-read step (it binds only courses, so is never
    the period's own event)."""
    import d61_measure as d61
    ends = ended_of(query)
    return [s for s in d61.anchor_steps(query, conditions, hidden) if s not in ends]


def check_part_w5(query, conditions, keep, hidden):
    """The part's sub-request as the evaluator writes it: D61's `check_part` (the kept steps, the fixed ones, every relation among
    them and START and END, the kept steps' conditions, no relaxation) with W5's anchors (`anchor_steps_w5`), carrying the
    restriction: a kept step the full request end-reads, and the part does not, gets `duration: {min: 0}` (plan 2.5)."""
    import d61_measure as d61
    live = set(keep) | set(hidden) | set(anchor_steps_w5(query, conditions, hidden))
    ends = live | {'START', 'END'}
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
    _, cond = d61.check_part(query, conditions, [x for x in live if x not in hidden], hidden)   # its profile rule (anchors carry none)
    return sub, cond


def dropped_end_relation(query, sub):
    kept = {r['id'] for r in sub.get('relations', ())}
    return any('end' in (r.get('from_point'), r.get('to_point')) and r['id'] not in kept for r in query.get('relations', ()))


PROBE_MEDICINES = ('carbamazepine', 'lamotrigine', 'prednisolone', 'phenytoin')   # recorded both dispensed (points) and as courses


def index_probes(cohort):
    """S2's own index requests (named): the page never writes a relation from a hidden step to a user step's end, nor a user step
    identical to an end-read hidden concept, so c1's and c2's W5 gates are not observable through the census. For each census request
    with an index block placed by a hidden first or last step H (offset 0) and an end-read user step X: (a) when H is `first` and
    some user step Y reads no end and has no condition entry, Y given H's concept (so c1's "every event carries H's concept" holds),
    its relaxations dropped, and a relation H -> Y's end, min 0, no max: Y's only end read, so dropping it (c1 reading it as a
    start) would let Y bind points (c1's gate; a relation to an end is implied in time, never in the restriction); (b) with H's
    concept a medicine recorded both as dispensings (points) and as courses, a user step M of that concept and H's occurrence,
    end-read by a duration {min: 0}, and a relation H -> M, min 0 (c2's gate: merged, M would bind H's event, a dispensing)."""
    out = []
    for case in cohort.cases:
        ix = case.get('index') or {}
        start = ix.get('start')
        if not start or start.get('offset') != 0:
            continue
        steps = {s['id']: s for s in case['query']['steps']}
        h = steps.get(start['step']) or {}
        if h.get('occurrence') not in ('first', 'last') or type(h.get('concept')) is not str:
            continue
        hidden = {x['step'] for x in (ix.get('start'), ix.get('end')) if x}
        ends = ended_of(case['query'])
        users = [sid for sid in sorted(ends) if sid not in hidden]
        if not users:
            continue
        conditioned = set(((case.get('conditions') or {}).get('steps') or {}))
        plain = [sid for sid in sorted(steps) if sid not in hidden and sid not in ends and sid not in conditioned]
        if h['occurrence'] == 'first' and plain:
            y = plain[0]
            q = copy.deepcopy(case['query'])
            for st in q['steps']:
                if st['id'] == y:
                    st['concept'] = h['concept']
                    st.pop('occurrence', None)
            q['relaxations'] = [x for x in q.get('relaxations', []) if x.get('step') != y]
            q['relations'].append({'id': 'w5:c1', 'kind': 'after', 'from': h['id'], 'to': y, 'min': 0, 'to_point': 'end'})
            out.append({**case, 'name': case['name'] + f' [c1 probe: H to {y}\'s end, {y} of H\'s concept]', 'query': q, 'probe': True})
        q = copy.deepcopy(case['query'])
        medicine = PROBE_MEDICINES[len(out) // 2 % len(PROBE_MEDICINES)]
        next(s for s in q['steps'] if s['id'] == h['id'])['concept'] = medicine
        q['steps'].append({'id': 'W5M', 'concept': medicine, 'occurrence': h['occurrence'], 'duration': {'min': 0}})
        q['relations'].append({'id': 'w5:c2', 'kind': 'after', 'from': h['id'], 'to': 'W5M', 'min': 0})
        out.append({**case, 'name': case['name'] + f' [c2 probe: H and M {medicine}, M end-read]', 'query': q, 'probe': True})
    return out


def partial_sample(cases):
    """S2's partial checks: the requests with two or more user steps that read an end and no derived step (S2 skips those), a fixed
    sample by the digest of the name, the requests without an index block first (a simplified index block is never part-checked,
    and on the page every sampled index request was simplified)."""
    pool = [c for c in cases if len([s for s in c['query']['steps'] if not s['id'].startswith('@')]) >= 2 and reads_end(c['query'])
            and not w4.is_derived(c.get('conditions'))]
    pool.sort(key=lambda c: (c.get('index') is not None, hashlib.sha256(c['name'].encode()).hexdigest()))
    return {c['name'] for c in pool[:PARTIAL_PER_COHORT]}


def served_cohort(cohort, tally, fails, examples):
    """S2 on one cohort's W5 requests without derived steps (and S2's index probes): each patient's served result (not
    `not_comparable`, not touched by excluded records, both left to S3) against `trajectory_graph.match_prepared` over the reduction,
    on the windows the store matched, as W4's S2 compares (D52d's settled comparison under a simplified index block, a served
    binding then checked by the reference). With `partial: true` (a fixed sample), each examined patient's largest part: the
    evaluator's own sub-request (the restriction carried) must be reached by the served binding with its certainty."""
    import d61_measure as d61
    TG, REF = tg(), code('patterns.trajectory_graph_reference')
    simp = code('index_simplify')
    snap = cohort.snap
    sample = partial_sample(cohort.cases)
    for case in [*cohort.cases, *index_probes(cohort)]:
        if w4.is_derived(case.get('conditions')):
            tally['requests skipped: a derived step (S6)'] += 1
            continue
        if case.get('probe'):
            tally['requests: S2 index probes'] += 1
        spec = d61.spec_of(case)
        want = predicted(spec)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if got == 'internal':
            continue
        if answer is None:
            tally['requests refused (C1)'] += 1
            if want is None and got not in REFUSAL_BY:
                # a refusal W5 does not add (census's reading): the request's start twin (no W5 key) is refused alike
                _, twin_got = served_safely(cohort, spec_twin(spec), fails, examples, case['name'] + ' (twin)')
                if twin_got == got:
                    tally[f'requests refused as their start twin ({got})'] += 1
                    continue
            if want is None:
                fails['a request predicted answered is refused'] += 1
                examples.append([cohort.name, case['name'], 'refused', got])
            continue
        tally['requests compared'] += 1
        conditions = spec.get('conditions')
        coded = bool((conditions or {}).get('exclude_kinds'))
        rq, ended, units, tags, kinds = reduce_w5(query_micros(spec['query']), w4.conditions_micros(conditions))
        pq = TG.PreparedQuery(rq)
        wanted = wanted_of(rq)
        windows = w4.matched_windows(cohort, spec, answer)
        index = spec.get('index') is not None
        changed = index and w4.simplified(answer)
        no_conditions = conditions is None
        q = spec['query']
        endpoint, duration = has_end_point(q), has_duration(q)
        widened = any(x.get('kind') == 'widen_concept' and x.get('step') in ended_of(q) for x in q.get('relaxations', ()))
        unrestricted = tally['patient-results where the unrestricted engine differs'] < UNRESTRICTED_UNTIL * \
            S2_FLOORS['patient-results where the unrestricted engine differs']
        checked = 0
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            if r['status'] == 'not_comparable' or r.get('excluded_steps') or r.get('reason') in WINDOW_RULES:
                tally['patient-results skipped: not comparable or touched by excluded records (S3)'] += 1
                continue
            patient = engine_patient(snap, pid, w, wanted, units, tags, kinds, ended)
            e = TG.match_prepared(pq, patient, trusted=True)
            if changed:
                settled = lambda x: (x['status'] in DECIDED and not (x['status'] in ('none', 'relaxed') and x.get('complete') is False)
                                     and simp.NOTE not in (x.get('note') or '').split('; '))     # noqa: E731
                if not settled(r) or not settled(e):
                    tally['patient-results skipped: simplified and not settled (D52d)'] += 1
                    continue
                same = w4.key_of(r, False)[:3] == w4.key_of(e, False)[:3]
                mine, theirs = w4.binding_ids(r.get('binding')), w4.binding_ids(e.get('binding'))
                if same and mine and mine != {k: v for k, v in theirs.items() if k in mine} and checked < w4.BINDING_CHECKS_PER_REQUEST:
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
                tally['decided without an index block'] += not index        # the point set's (review-rules 4)
                tally['on the no-conditions path'] += no_conditions
                tally['exact with an end point'] += r['status'] == 'exact' and endpoint
                tally['exact with a duration'] += r['status'] == 'exact' and duration
                tally['relaxed'] += r['status'] == 'relaxed'
                if widened:
                    tally['decided with widen_concept on an end-read step, ' + ('coded' if coded else 'stated')] += 1
                tally[f'column {w4.column_of(case)}'] += 1
            if not same:
                fails['served differs from the engine over the reduction'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, 'served', w4.key_of(r, not changed), 'engine', w4.key_of(e, not changed)])
            if unrestricted and ended:
                with planted('points_kept'):
                    u = TG.match_prepared(TG.PreparedQuery(rq), engine_patient(snap, pid, w, wanted, units, tags, kinds, ended,
                                                                               points_too=True), trusted=True)
                if w4.key_of(u, True) != w4.key_of(e, True):
                    tally['patient-results where the unrestricted engine differs'] += 1
        if case['name'] in sample:
            # a simplified index block is never part-checked (the sub-request would be the simplified one); its request without the
            # block is (`unindexed`): on the page every sampled request has a block and the store simplified each
            served_parts(cohort, spec if not changed else unindexed(spec), answer if not changed else None, tally, fails, examples,
                         case['name'] + ('' if not changed else ' [without its index block]'))


def unindexed(spec):
    """The request without its index block: no `index`, no hidden step (an `@` id), and no relation, relaxation or condition entry
    naming one. The user steps keep their scope relations."""
    q = copy.deepcopy(spec['query'])
    hidden = {s['id'] for s in q['steps'] if s['id'].startswith('@')}
    q['steps'] = [s for s in q['steps'] if s['id'] not in hidden]
    q['relations'] = [r for r in q.get('relations', []) if r['from'] not in hidden and r['to'] not in hidden]
    q['relaxations'] = [x for x in q.get('relaxations', []) if x.get('step') not in hidden
                        and x.get('relation') in (None, *(r['id'] for r in q['relations']))]
    out = {k: v for k, v in spec.items() if k not in ('index', 'index_anchor')}
    out['query'] = q
    if spec.get('conditions'):
        c = copy.deepcopy(spec['conditions'])
        c['steps'] = {k: v for k, v in (c.get('steps') or {}).items() if k not in hidden}
        c['relaxations'] = [x for x in c.get('relaxations') or [] if x.get('step') not in hidden]
        if not c['relaxations']:
            del c['relaxations']
        out['conditions'] = c
    return out


def served_parts(cohort, spec, answer, tally, fails, examples, name):
    """S2's partial check of one request: `partial: true` served; for each examined patient with a largest part, the evaluator's
    sub-request (`check_part_w5`, the restriction carried) over the reduction must be reached by the served binding with its
    certainty (`binding_completes`: the hidden steps chosen by the reference)."""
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
        sub, cond = check_part_w5(spec['query'], spec.get('conditions'), largest['steps'], hidden)
        if w4.is_derived(cond):
            tally['parts skipped: a derived step (S6)'] += 1
            continue
        rq, ended, units, tags, kinds = reduce_w5(query_micros(sub), w4.conditions_micros(cond))
        patient = engine_patient(snap, r['patient_id'], w, wanted_of(rq), units, tags, kinds, ended)
        ids = w4.binding_ids(largest.get('binding'))
        tally['parts checked'] += 1
        tally['parts that dropped an end relation'] += dropped_end_relation(spec['query'], sub)
        tally['parts that carried the restriction'] += any('duration' in s and 'duration' not in
                                                           next(x for x in spec['query']['steps'] if x['id'] == s['id']) for s in sub['steps'])
        if not w4.binding_completes(REF, rq, patient, [], ids, largest['certainty']):
            fails['a served part\'s binding is no match of its sub-request (the restriction carried)'] += 1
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
              'skips': ['not_comparable and results touched by excluded records (S3)', 'refused requests the prediction refuses (C1)',
                        'requests with a derived step (S6)', 'under a simplified index block, results D52d does not settle',
                        'partial checks: parts with a derived step, and requests under a simplified index block']}
    return finish(args, 'served', report, started)


# --- S2b (`pruning`): every C1 request and the aimed requests, three ways ------------------------------------------------------

S2B_FLOORS = {'candidates pruned by the end gaps alone, on concepts with recorded stops': 50}
AIMED_A, AIMED_B = 6, 6        # per cohort: the concepts with recorded stops and the commonest other concepts paired with them
YEAR18 = 18 * w4.YEAR_MINUTES


def family(snap, concept):
    return {concept} | snap.ancestors.get(concept, set()) | {c for c, ups in snap.ancestors.items() if concept in ups}


def aimed_requests(cohort):
    """S2b's aimed requests (finding 13), by the evaluator's own SQL: for each concept A with recorded stops (the AIMED_A with the
    most candidates: patients none of whose events carrying A is ongoing, and some of which has an end), and each of the AIMED_B
    concepts most patients carry outside A's family, "B starts within k after A stops", k the median over A's candidates carrying B
    of min_start_lo(B) - max_end_hi(A) (an event without an end counting its start), rounded up to a minute; a negative median is
    asked with no min (review-rules 5). Windows: birth to 18 years (the store's own windows, no follow-up rule). ([case], {A: candidates})."""
    snap = cohort.snap
    rows = defaultdict(lambda: defaultdict(list))
    for idx, events in snap.events.items():
        for row in events:
            for c in snap.carried.get((idx, row[0]), ()):
                rows[c][idx].append(row)
    usable = lambda c: not c.startswith(('gene:', 'w4:', 'w5:'))      # noqa: E731
    stopped = {}
    for c, by_idx in rows.items():
        if not usable(c):
            continue
        cands = [idx for idx, rs in by_idx.items() if all(r[5] is None or r[6] is not None for r in rs) and any(r[5] is not None for r in rs)]
        if cands:
            stopped[c] = cands
    tops = sorted(stopped, key=lambda c: (-len(stopped[c]), c))[:AIMED_A]
    common = sorted((c for c in rows if usable(c)), key=lambda c: (-len(rows[c]), c))
    windows = {pid: {'start': 0, 'end': YEAR18} for pid in cohort.births}
    out = []
    for a in tops:
        fam = family(snap, a)
        for b in [c for c in common if c not in fam][:AIMED_B]:
            gaps = []
            for idx in stopped[a]:
                if idx not in rows[b]:
                    continue
                end_hi = max((r[6] if r[5] is not None else r[4]) for r in rows[a][idx])
                gaps.append(min(r[3] for r in rows[b][idx]) - end_hi)
            if not gaps:
                continue
            gaps.sort()
            k = gaps[len(gaps) // 2]
            k_min = -(-k // MINUTE)
            # a negative median (B usually starts before A stops) is asked as "B starts at most k after A stops", no min, as STOP 5's
            # attainability probe asked it (review-rules 5); a non-negative one keeps its min 0
            relation = {'id': 'r', 'kind': 'after', 'from': 'A', 'from_point': 'end', 'to': 'B', 'max': k_min, **({'min': 0} if k >= 0 else {})}
            query = {'profile': 'trajectory-graph-1.0', 'scope': 'any',
                     'steps': [{'id': 'A', 'concept': a, 'occurrence': 'any'}, {'id': 'B', 'concept': b, 'occurrence': 'any'}],
                     'relations': [relation], 'relaxations': [], 'budget': '0', 'search_budget': HOSTED_SEARCH_BUDGET}
            what = f'within {k_min} min after {a} stops' if k >= 0 else f'at most {k_min} min after {a} stops (before it, by {-k_min} min)'
            out.append({'name': f'S2b aimed: {b} {what}', 'query': query, 'windows': windows, 'aimed': True, 'stopped_concept': a})
    return out, {a: len(stopped[a]) for a in tops}


@contextlib.contextmanager
def prune_counter():
    """Counts the candidates the store's two pruning passes return (`execution_store._prune`, the gene module's own), whatever is
    in force under them (a plant included). Instrumentation only: the passes' results are returned unchanged."""
    from unittest import mock
    counted = {'pruned': 0}
    patches = []
    for module in (es(), code('patterns.store_conditions_gene')):
        real = module._prune

        def counting(*a, real=real, **k):
            out = real(*a, **k)
            counted['pruned'] += len(out)
            return out
        patches.append(mock.patch.object(module, '_prune', counting))
    for p in patches:
        p.start()
    try:
        yield counted
    finally:
        for p in reversed(patches):
            p.stop()


def three_ways(cohort, spec, fails, examples, name):
    """(results equal three ways, {way: pruned}) of one request: _PRUNE on; on with _PRUNE_ENDS off; off."""
    from unittest import mock
    ES = es()
    answers, pruned = {}, {}
    for way, (on, ends) in (('on', (True, True)), ('ends_off', (True, False)), ('off', (False, True))):
        with mock.patch.object(ES, '_PRUNE', on), mock.patch.object(ES, '_PRUNE_ENDS', ends), prune_counter() as counted:
            answer, got = served_safely(cohort, spec, fails, examples, f'{name} [{way}]')
        answers[way] = got if answer is None else json.dumps([answer['results'], answer.get('counts')], sort_keys=True)
        pruned[way] = counted['pruned']
    return len(set(answers.values())) == 1, pruned, answers['on']


def pruning_cohort(cohort, tally, fails, examples, stopped):
    import d61_measure as d61
    aimed, tops = aimed_requests(cohort)
    stopped[cohort.name] = tops
    tally['aimed requests'] += len(aimed)
    for case in [*cohort.cases, *aimed]:
        spec = d61.spec_of(case)
        equal, pruned, on = three_ways(cohort, spec, fails, examples, case['name'])
        if on == 'internal':
            continue
        tally['requests asked three ways'] += 1
        tally['candidates pruned, pruning on'] += pruned['on']
        tally['candidates pruned, end gaps off'] += pruned['ends_off']
        by_ends = max(0, pruned['on'] - pruned['ends_off'])
        tally['candidates pruned by the end gaps alone'] += by_ends
        if case.get('aimed'):
            tally['candidates pruned by the end gaps alone, on concepts with recorded stops'] += by_ends
            tally['aimed requests with an end-gap pruning'] += by_ends > 0
        if not equal:
            fails['results differ between pruning on, end gaps off and pruning off'] += 1
            if len(examples) < 20:
                examples.append([cohort.name, case['name'], pruned])


def pruning(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, fails, examples, stopped = Counter(), Counter(), [], {}
    with planted(plant_of(args, 'pruning')):
        used, _ = extend_while_short(names, [], node_of(args), lambda c: pruning_cohort(c, tally, fails, examples, stopped), lambda: False)
    floors, short = floors_of(tally, S2B_FLOORS)
    report = {'cohorts': used, 'tally': dict(sorted(tally.items())), 'floors': floors, 'floors_short': short,
              'stopped_concepts_by_cohort': stopped, 'failures': dict(fails), 'failure_total': sum(fails.values()),
              'examples': examples[:20], 'skips': ['refused requests (C1), asked three ways all the same']}
    return finish(args, 'pruning', report, started)


# --- S3 (`coverage`): coverage and excluded records of end-read steps by their base concepts -----------------------------------

S3_FLOORS = {'not_comparable on W5 requests': 50, 'not_comparable under coded only': 20,
             'patient-results where an end-read step admits an excluded record': 20}


def exclusion_variants(cohort):
    """S3's own requests (named): the generated cohorts' excluded records are of concepts no census step end-reads, so for each concept
    E with excluded records: "E, lasting at least 0" (one step) and "X, then E stops after it" (X the rarest concept some event carries,
    unrelated to E), under each scope, stated and coded only, on windows of a day either side of each patient's excluded records."""
    snap = cohort.snap
    base = cohort.cases[0]
    excluded = sorted({c for c, in cohort.store.query('SELECT DISTINCT concept FROM excluded_records')})
    if not excluded:
        return []
    seen = Counter(c for (idx, eid), cs in snap.carried.items() for c in cs)
    windows = {pid: dict(w) for pid, w in base['windows'].items() if w is not None}
    for idx, records in snap.excluded.items():
        pid = next(p for p, i in snap.idx.items() if i == idx)
        minute = (min(r[1] for r in records) - cohort.births[pid]) // MINUTE
        windows[pid] = {'start': max(0, minute - DAY_MINUTES), 'end': minute + DAY_MINUTES}
    out = []
    for e in excluded:
        related = family(snap, e)
        xs = [c for c, n in sorted(seen.items(), key=lambda x: (x[1], x[0])) if c not in related and not c.startswith(('gene:', 'w4:', 'w5:'))]
        if not xs:
            continue
        shapes = {'E lasting at least 0': ([{'id': 'A', 'concept': e, 'occurrence': 'any', 'duration': {'min': 0}}], []),
                  'X, then E stops after it': ([{'id': 'X', 'concept': xs[0], 'occurrence': 'any'}, {'id': 'A', 'concept': e, 'occurrence': 'any'}],
                                               [{'id': 'r', 'kind': 'after', 'from': 'X', 'to': 'A', 'to_point': 'end', 'min': 0}])}
        for shape, (steps, relations) in shapes.items():
            for scope in ('any', 'within', 'from_start', 'after'):
                for coded in (False, True):
                    case = {'name': f'S3 exclusions: {e} / {shape} / {scope}' + (' / coded only' if coded else ''),
                            'query': {'profile': 'trajectory-graph-1.0', 'scope': scope, 'steps': copy.deepcopy(steps),
                                      'relations': copy.deepcopy(relations), 'relaxations': [], 'budget': '0'},
                            'windows': windows}
                    if coded:
                        case['conditions'] = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}
                    out.append(case)
    return out


def coverage_cohort(cohort, tally, fails, examples, closure):
    """S3 on one cohort, W4's checks (`w4.coverage_cohort`) over W5's requests (derived steps included) and S3's exclusion variants: an
    end-read step is covered when a source recording its **base** concept (or alternatives, or a widening's) covers the window, and
    an excluded record of its base concept reaches it (plan 2.2, disclosed). The concepts come from the request as sent
    (`w4.step_concepts_of`), never from the compiled names."""
    import d61_measure as d61
    snap = cohort.snap
    closed, missing = snap.closed_under_ancestors()
    closure[cohort.name] = {'closed': closed, 'missing_examples': missing}
    variants = exclusion_variants(cohort)
    tally['requests: S3 exclusion variants'] += len(variants)
    for case in [*cohort.cases, *variants]:
        spec = d61.spec_of(case)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if answer is None:
            continue
        tally['requests checked'] += 1
        conditions = spec.get('conditions')
        kinds = tuple((conditions or {}).get('exclude_kinds') or ())
        merged = set((((answer.get('index') or {}).get('simplify') or {}).get('merged') or {}))
        query = spec['query']
        per_step = w4.step_concepts_of(query, conditions)
        steps = w4.evaluable_steps(query, conditions, merged)
        everything = len(steps) == len([s for s in query['steps'] if s['id'] not in merged])
        able = {sid: set().union(*[snap.sources(c, kinds, per_step[sid][1]) for c in per_step[sid][0]]) for sid in steps}
        unrecorded = [sid for sid in steps if not able[sid]]
        windows = w4.matched_windows(cohort, spec, answer)
        scope = query.get('scope', 'any')
        ends = ended_of(query)
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            idx = snap.idx[pid]
            periods = snap.coverage.get(idx, ())
            uncovered = [sid for sid in steps if not any(src in able[sid] and lo <= w['end'] and hi >= w['start'] for src, lo, hi in periods)]
            touched = [sid for sid in steps + [x for x in merged if x not in steps]
                       if any(set(per_step.get(sid, ((), None))[0]) & concepts and w4.admits_start(scope, w, lo, hi)
                              for concepts, lo, hi in snap.excluded.get(idx, ()))]
            tally['patient-results checked'] += 1
            wrong = []
            status, reason = r['status'], r.get('reason')
            if status == 'none':
                if uncovered:
                    wrong.append(f'none, but steps {uncovered} are not covered')
                if touched:
                    wrong.append(f'none, but steps {touched} admit an excluded record of their concepts')
            elif status == 'not_comparable' and reason in w4.COVERAGE_REASONS:
                tally['not_comparable on W5 requests'] += 1
                tally['not_comparable under coded only'] += bool(kinds)
                said = [sid for sid in r.get('uncovered_steps') or () if sid in steps]
                if sorted(said) != sorted(uncovered):
                    wrong.append(f'not comparable for {r.get("uncovered_steps")}, the evaluator finds {uncovered} uncovered')
                if everything and reason != ('NO_SOURCE_RECORDS_CONCEPT' if unrecorded else 'NO_SOURCE_COVERAGE'):
                    wrong.append(f'reason {reason}, the evaluator finds unrecorded steps {unrecorded}')
            elif status == 'not_comparable' and reason == 'ADMISSION_EXCLUDED_RECORDS':
                tally['not_comparable by excluded records'] += 1
                if not touched and not everything:
                    tally['excluded-records results not re-derived (a step outside the evaluable ones)'] += 1
                elif not touched:
                    wrong.append('not comparable by excluded records, but no step admits one')
            elif status == 'relaxed' and touched:
                wrong.append(f'relaxed, but steps {touched} admit an excluded record (unresolved expected)')
            tally['patient-results where an end-read step admits an excluded record'] += bool(set(touched) & ends)
            if wrong:
                fails['served coverage or exclusion differs from the evaluator'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, status, reason, wrong])


def coverage(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples, closure = Counter(), Counter(), [], {}
    short = lambda: bool(floors_of(tally, S3_FLOORS)[1])     # noqa: E731
    with planted(plant_of(args, 'coverage')):
        used, extended = extend_while_short(names, extension, node_of(args),
                                            lambda c: coverage_cohort(c, tally, fails, examples, closure), short)
    floors, floors_short = floors_of(tally, S3_FLOORS)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'source_concepts_closed_under_ancestors': closure,
              'disclosed': 'an excluded point of an end-read step\'s base concept makes the step not comparable, although no point '
                           'could bind it (plan 2.2: sound, over-conservative)',
              'not_re_derived': ['a gene step\'s and a rise\'s or fall\'s own sources', 'a hidden step c2 merged into a user step']}
    return finish(args, 'coverage', report, started)


# --- S4 (`worlds`): every world of small generated cases, main and partial claims -----------------------------------------------

S4_FLOORS = {'cases': 8000, 'decided claims on end-read steps': 2000, 'under an index block': 500, 'coded only': 500,
             'a duration': 300, 'first or last on an end-read step': 300, 'with an Nth or count step elsewhere': 300,
             'an ordered plain step beside an any end-read step of its concept': 300,
             'partial: index-block cases with an end-read user step of the hidden step\'s concept and occurrence': 100}


def with_w5_world(rng, query, conditions):
    """D61's tiny request (`d61_measure.worlds_base`) with W5's draws on its steps without a condition entry: a point "end" on each
    such side of an `after` (0.4), a duration of 0-3 units (0.25 each step), and the anchor-identical step P end-read by a duration
    {min: 0} half the time (so the partial claims see an end-read step of the hidden step's concept and occurrence). When no step is
    end-read, the first eligible step gets a duration {min: 0}. Then, with 0.3 (review-core-1 finding 3), a plain eligible step
    other than P moved onto an `any` end-read step's concept and made `first` or `last`. Returns the end-read steps."""
    conditioned = set(((conditions or {}).get('steps') or {}))
    eligible = [s for s in query['steps'] if s['id'] not in conditioned]
    ids = {s['id'] for s in eligible}
    for r in query['relations']:
        if r['kind'] != 'after':
            continue
        for side in ('from', 'to'):
            if r[side] in ids and rng.random() < 0.4:
                r[side + '_point'] = 'end'
    for s in eligible:
        if s['id'] == 'P':
            if rng.random() < 0.5:
                s['duration'] = {'min': 0}
        elif rng.random() < 0.25:
            lo, hi = rng.choice((None, 0, 1)), rng.choice((None, 2, 3))
            s['duration'] = {**({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})} or {'min': 0}
    if not ended_of(query) and eligible:
        eligible[0]['duration'] = {'min': 0}
    ends = ended_of(query)
    if rng.random() < 0.3:
        anys = [s for s in eligible if s['id'] in ends and s['id'] != 'P' and s.get('occurrence', 'any') == 'any']
        plains = [s for s in eligible if s['id'] not in ends and s['id'] != 'P']
        if anys and plains:
            e, o = rng.choice(anys), rng.choice(plains)
            o.update(concept=e['concept'], occurrence=rng.choice(('first', 'last')))
    return ended_of(query)


def _w5_value(r, side, start, end, times, bound, t):
    """A relation side's time in world t, W5's reading: START and END the period's, a step its start or (point "end") its event's
    end."""
    x = r[side]
    if x == 'START':
        return start
    if x == 'END':
        return end
    return t[bound[x]['fv']] if r.get(side + '_point') == 'end' else times[x]


def _w5_constraints(self, t, bound, times, start, end):
    """Every duration and relation of a W5-reading question in world t (`after` by its points; `during` as before)."""
    for s, d in self.w5_duration.items():
        span = t[bound[s]['fv']] - times[s]
        if span < d.get('min', 0) or ('max' in d and span > d['max']):
            return False
    for r in self.relations:
        b = _w5_value(r, 'to', start, end, times, bound, t)
        if r['kind'] == 'after':
            a = _w5_value(r, 'from', start, end, times, bound, t)
            if (r.get('min') is not None and b - a < r['min']) or (r.get('max') is not None and b - a > r['max']):
                return False
        elif b < times[r['from']] or b - t[bound[r['from']]['fv']] > r.get('grace', 0):
            return False
    return True


def _w5_restrict(self, query):
    """The restriction, the evaluator's reading: an end-read step's family holds no point (its first or last target too)."""
    self.w5_ended = ended_of(query)
    self.w5_duration = {s['id']: s['duration'] for s in query['steps'] if 'duration' in s}
    for s in self.w5_ended:
        if s in self.family:
            self.family[s] = [e for e in self.family[s] if not e['point']]


_W5_QUESTIONS = {}


def w5_questions():
    """(Anchored, Derived): D52d's anchored question and D61's anchored derived question as W5 reads them (the evaluator's own
    subclasses): `after` compares each side's start or end by its points, a duration bounds end minus start, and an end-read step
    binds only events with an end. D52d's and D61's own `holds` read starts only, so they are not used for W5's requests."""
    if _W5_QUESTIONS:
        return _W5_QUESTIONS['A'], _W5_QUESTIONS['D']
    import d52_measure as d52
    import d61_measure as d61
    A0, D0 = d52.anchored_question(), d61.derived_question()

    class Anchored(A0):
        def __init__(self, query, chosen, events, all_worlds, spec, statics, mentions=frozenset()):
            super().__init__(query, chosen, events, all_worlds, spec, statics, mentions)
            _w5_restrict(self, query)

        def holds(self, t, chosen):
            per = self.period(t)
            if per is None:
                return False
            start, end = per
            clamped = max(0, start)
            bound = dict(chosen)
            for s in self.steps:
                if self.occurrence[s] != 'any':
                    e = self.target(s, t)
                    if e is None:
                        return False
                    bound[s] = e
            if any(s in self.w5_ended and bound[s]['point'] for s in self.steps):
                return False
            times = {s: t[bound[s]['sv']] for s in self.steps}
            for s in self.steps:
                v = times[s]
                if self.scope in ('from_start', 'within') and v < clamped:
                    return False
                if self.scope == 'within' and v > end:
                    return False
                if self.scope == 'after' and v < end:
                    return False
            return _w5_constraints(self, t, bound, times, start, end)

    class Derived(D0):
        def __init__(self, query, conditions, events, all_worlds, spec, statics, mentions=frozenset(), values=None):
            super().__init__(query, conditions, events, all_worlds, spec, statics, mentions, values)
            _w5_restrict(self, query)

        def holds(self, t, chosen, lenient=False):
            per = self.anch.period(t)
            if per is None:
                return False
            start, end = per
            clamped = max(0, start)
            bound, times = dict(chosen), {}
            for st in self.steps:
                spec = self.derived.get(st)
                if spec is not None and spec[0] == 'nth':
                    starts = sorted(t[e['sv']] for e in self.coded[st])
                    if len(starts) < spec[2]:
                        return False
                    times[st] = starts[spec[2] - 1] if spec[1] == 'nth' else starts[-spec[2]]
                    continue
                if self.occurrence[st] != 'any':
                    e = self.target(st, t)
                    if e is None:
                        return False
                    bound[st] = e
                if st in self.w5_ended and bound[st]['point']:
                    return False
                if spec is not None and spec[0] == 'count':
                    te = t[bound[st]['sv']]
                    lo = te - spec[2]
                    if sum(1 for x in self.coded[st] if x is not bound[st] and lo <= t[x['sv']] <= te) < spec[1] - 1:
                        return False
                times[st] = t[bound[st]['sv']]
            for st in self.steps:
                v = times[st]
                if self.scope in ('from_start', 'within') and v < clamped:
                    return False
                if self.scope == 'within' and v > end:
                    return False
                if self.scope == 'after' and v < end:
                    return False
            return _w5_constraints(self, t, bound, times, start, end)
    _W5_QUESTIONS.update(A=Anchored, D=Derived)
    return Anchored, Derived


def worlds_questions_w5(query, conditions, spec, statics, mentions, values):
    """W4's `worlds_questions` (the question of each relaxation set) with W5's questions (`w5_questions`)."""
    W = code('patterns.trajectory_graph_worlds')
    Anchored, Derived = w5_questions()

    def make(events, all_worlds):
        cache = {}

        def ask(chosen=()):
            key = tuple(x['id'] for x in chosen)
            if key not in cache:
                concept, relations = W._plan(query, chosen)
                q = {**query, 'steps': [{**st, 'concept': concept[st['id']]} for st in query['steps']], 'relations': relations,
                     'relaxations': []}
                steps = {st['id'] for st in q['steps']}
                kept = {sid: raw for sid, raw in ((conditions or {}).get('steps') or {}).items() if sid in steps}
                if kept or any(r['kind'] == 'during' for r in relations):
                    cache[key] = Derived(q, {'steps': kept} if kept else None, events, all_worlds, spec, statics, mentions, values)
                else:
                    cache[key] = Anchored(q, (), events, all_worlds, spec, statics, mentions)
            return cache[key]
        return ask
    return make


def check_result_w5(result, query, ask, events, all_worlds, whole=False):
    """W4's `check_result` with W5's reading of a binding: an end-read step's event must carry its concept **and have an end**."""
    W = code('patterns.trajectory_graph_worlds')
    ends = ended_of(query)
    by_id = {e['id']: e for e in events}
    sets = W._sets(query)
    unrelaxed = ask(())
    period = getattr(unrelaxed, 'period', None) or unrelaxed.anch.period

    def bound(question, st, e):
        concept = question.concept[st]
        base = concept if type(concept) is str else (concept[0] if isinstance(concept, (tuple, list)) else getattr(concept, 'concept', concept))
        return e is not None and strip_ended(base) in e['concepts'] and (st not in ends or not e.get('point'))

    def holds(question, certainty, binding, settled=True):
        free = {st: by_id.get(binding.get(st)) for st in question.free}
        if not all(bound(question, st, e) for st, e in free.items()):
            return False
        if certainty == 'exact':
            return question.exact_for(free)
        return any(question.holds(t, free) for t in all_worlds) and (not settled or not question.exact())
    status, complete = result['status'], result.get('complete', True)
    if status == 'excluded':
        return ['excluded, but some world places a period'] if any(period(t) for t in all_worlds) else []
    wrong = []
    if status == 'exact' and not holds(unrelaxed, 'exact', result['binding']):
        wrong.append('exact, but its binding fails in some world')
    if status == 'possible' and not holds(unrelaxed, 'possible', result['binding'], W.claims_no_exact(result, whole)):
        wrong.append('possible, but impossible, or some binding is exact')
    if status in ('relaxed', 'none') and unrelaxed.possible():
        wrong.append(f'{status}, but the unrelaxed request is possible')
    if status == 'relaxed':
        ids = result['relaxations']
        chosen = next(c for c in sets if [x['id'] for x in c] == ids)
        if complete:
            for c in sets[:sets.index(chosen)]:
                if ask(c).possible():
                    wrong.append(f'relaxed by {ids}, but the cheaper set {[x["id"] for x in c]} is possible')
        if not holds(ask(chosen), result['certainty'], result['binding'], not W.stopped_relaxed(result)):
            wrong.append(f'relaxed {result["certainty"]} by {ids}, which its binding does not reach')
    if status == 'none' and complete:
        for c in sets:
            if ask(c).possible():
                wrong.append(f'none, but the set {[x["id"] for x in c]} is possible')
    if status == 'unresolved' and 'relaxed_match' in result:
        m = result['relaxed_match']
        chosen = next(c for c in sets if [x['id'] for x in c] == m['relaxations'])
        if not holds(ask(chosen), m['certainty'], m['binding'], W.claims_no_exact(m, whole, result)):
            wrong.append('the relaxed match beside unresolved does not reach its certainty')
    return wrong


def end_margin(query):
    """How far past every recorded time an open end must reach so that every bound reading an end is decided as uncapped: the
    magnitudes of the finite bounds of each `after` that reads an end (its `extend_max` values included) and of each duration
    (0 for a request that reads no end). The evaluator's own sum, added to D52d's horizon."""
    extended = defaultdict(list)
    for x in query.get('relaxations', ()):
        if x.get('kind') == 'extend_max':
            extended[x['relation']].append(x['max'])
    total = 0
    for r in query.get('relations', ()):
        if r.get('kind') == 'after' and 'end' in (r.get('from_point'), r.get('to_point')):
            total += sum(abs(v) for v in [r.get('min'), r.get('max'), *extended.get(r['id'], [])] if v is not None)
    for s in query.get('steps', ()):
        total += sum(abs(v) for v in (s.get('duration') or {}).values())
    return total


def worlds_snapshot(root, label, k, patients=30, requests=20):
    """One snapshot of S4's main claims: D52d's tiny patients (with D61's measurements), D52d's index periods, D61's tiny requests
    with W5's draws; each request through the served path; each patient's result checked against every world of the request and
    patient (the worlds checker reads end points, durations and the restriction natively), over the kept records and, for a patient
    with excluded records, over the whole source. (failing, features, cases, statuses)."""
    import d52_measure as d52
    import d61_measure as d61
    import index_anchor_reference as ref
    hull, simp, ES, SC = code('index_hull'), code('index_simplify'), es(), sc()
    W = code('patterns.trajectory_graph_worlds')
    rng = random.Random(f'w5/s4/{label}/{k}')
    stress = k % 4 == 3
    ingest, statics = d52.tiny_ingest(rng, f'{k}', patients, stress)
    readings = d61.augment_measurements(random.Random(f'w5v/{label}/{k}'), ingest)
    by_id = {p['patient_id']: p for p in ingest['patients']}
    fails, features, statuses, cases = [], Counter(), Counter(), 0
    with ES.open_store(ES.build(ingest, root / f's{k}')) as store:
        for j in range(requests):
            shape, start, end, hsteps = d52.tiny_spec(rng, stress)
            coded = rng.random() < 0.5
            query, conditions, _ = d61.worlds_base(rng, coded, hsteps)
            ends = with_w5_world(rng, query, conditions)
            bases = {pid: d52.base_window(start, end, statics[pid]) for pid in by_id}
            out = ref.rewrite_sides({'query': query, 'conditions': conditions, 'windows': bases}, start, end, hsteps,
                                    [{'id': st['id']} for st in query['steps']], bases)
            try:
                narrowed, _, found = hull.narrow(store, out['query'], out['conditions'], out['index'], out['windows'])
                simplified_ = simp.simplify(store, out['query'], out['conditions'], out['index'], narrowed, found)
                answer = simp.apply(SC.match(store, simplified_['query'], narrowed, conditions=simplified_['conditions']),
                                    simplified_, out['query'])
            except (ES.StoreError, hull.IndexRefused) as error:
                fails.append({'snapshot': k, 'request': j, 'wrong': [f'refused: {error}']})
                cases += len(by_id)
                continue
            except Exception as error:      # an internal error is a failing case, never a skip
                fails.append({'snapshot': k, 'request': j, 'wrong': [f'internal error: {type(error).__name__}: {str(error)[:120]}']})
                cases += len(by_id)
                continue
            cond_steps = (conditions or {}).get('steps') or {}
            elsewhere = any('occurrence' in raw or 'count' in raw for raw in cond_steps.values())
            ordered = any(st.get('occurrence', 'any') != 'any' for st in query['steps'] if st['id'] in ends)
            spec = (start, end, hsteps)
            for r in answer['results']:
                pid = r['patient_id']
                cases += 1
                statuses[r['status']] += 1
                p = by_id[pid]
                mentions = frozenset(e['event_id'] for e in p['events'] if e['kind'] in d52.KINDS)
                make = worlds_questions_w5(query, conditions, spec, statics[pid], mentions, readings[pid])
                patient = d52.engine_patient(p, coded)
                horizon = d52.horizon_of(patient, statics[pid]) + end_margin(query)
                events, all_worlds = W.worlds(patient, horizon)
                wrong = check_result_w5(r, query, make(events, all_worlds), events, all_worlds)
                if p.get('excluded'):
                    whole = d52.engine_patient(p, coded, whole=True)
                    we, ww = W.worlds(whole, horizon)
                    wrong += [f'{x} (whole source)' for x in check_result_w5(r, query, make(we, ww), we, ww, whole=True)]
                decided = r['status'] in ('exact', 'possible', 'relaxed') or (r['status'] == 'none' and r.get('complete', True))
                if decided:
                    features['decided claims'] += 1
                    features['decided claims on end-read steps'] += 1
                    features['under an index block'] += 1
                    features['coded only'] += coded
                    features['a duration'] += has_duration(query)
                    features['an end point'] += has_end_point(query)
                    features['first or last on an end-read step'] += ordered
                    features['with an Nth or count step elsewhere'] += elsewhere
                    features['an ordered plain step beside an any end-read step of its concept'] += coupled_shape(query)
                if wrong:
                    fails.append({'snapshot': k, 'request': j, 'patient': pid, 'shape': shape, 'status': r['status'], 'wrong': wrong})
    return fails, features, cases, statuses


@contextlib.contextmanager
def d61_for_w5():
    """D61's partial harness (`d61_measure.worlds_snapshot`) read with W5's meaning, in this process only: its tiny request gets W5's
    draws (`with_w5_world`, from the same stream, after D61's), its anchor-identical steps leave out end-read steps
    (`anchor_steps_w5`), its truth query carries the restriction to a part (a kept step the full request end-reads gets
    `duration: {min: 0}`), its horizon takes the request's end margin (`end_margin`), its questions read W5's meaning (`w5_questions`), and its claim
    features count the W5 ones. These are the evaluator's own readings; nothing under test is
    patched."""
    import d61_measure as d61
    from unittest import mock
    import d52_measure as d52
    Anchored, Derived = w5_questions()          # built before the patches below
    real_base, real_anchor, real_truth, real_features = d61.worlds_base, d61.anchor_steps, d61.truth_query, d61.claim_features
    real_horizon = d52.horizon_of
    current = {}

    def horizon(patient, statics):         # D52d's horizon with the request's end margin (`end_margin`)
        return real_horizon(patient, statics) + end_margin(current.get('query') or {})

    def base(rng, coded, hidden_steps):
        query, conditions, anchor = real_base(rng, coded, hidden_steps)
        with_w5_world(rng, query, conditions)
        current['query'] = query
        return query, conditions, anchor

    def anchors(query, conditions, hidden):
        ends = ended_of(query)
        return [s for s in real_anchor(query, conditions, hidden) if s not in ends]

    def truth(query, keep, anchors_):
        # Every kept step the full request end-reads gets `duration: {min: 0}` unless it has a duration, whether or not the part
        # still end-reads it: d61's `ask(keep, only)` filters the relations after this, so a step end-read only through a dropped
        # relation (an anchor's `to_point: end`, say) would otherwise lose the restriction in a one-relation question (w5-core,
        # 2026-12-23: the 6 partial failures at snapshot 1, request 7, patient 1-029). {min: 0} binds nothing else.
        out = real_truth(query, keep, anchors_)
        full = ended_of(query)
        out['steps'] = [({**s, 'duration': {'min': 0}} if s['id'] in full and 'duration' not in s else s) for s in out['steps']]
        return out

    def features(keep, query, conditions, anchors_, hsteps, coded, applied=()):
        out = real_features(keep, query, conditions, anchors_, hsteps, coded, applied)
        ends = ended_of(query) & set(keep)
        heads = {(h['concept'], h['occurrence']) for h in hsteps if h['occurrence'] in ('first', 'last') and h['derived'] is None}
        steps = {s['id']: s for s in query['steps']}
        if ends:
            out.append('decided claims on end-read steps')
        if any((steps[s]['concept'], steps[s].get('occurrence')) in heads for s in ended_of(query)):
            out.append('partial: index-block cases with an end-read user step of the hidden step\'s concept and occurrence')
        return out
    with mock.patch.object(d61, 'worlds_base', base), mock.patch.object(d61, 'anchor_steps', anchors), \
            mock.patch.object(d61, 'truth_query', truth), mock.patch.object(d61, 'claim_features', features), \
            mock.patch.object(d52, 'horizon_of', horizon), mock.patch.object(d52, 'anchored_question', lambda: Anchored), \
            mock.patch.object(d61, 'derived_question', lambda: Derived):
        yield


def worlds_of(cases, label, quiet=True, patients=30, requests=20, partial_cases=None):
    import d61_measure as d61
    fails, features, statuses, total, k = [], Counter(), Counter(), 0, 0
    partial_cases = cases // 2 if partial_cases is None else partial_cases
    with tempfile.TemporaryDirectory(prefix='w5-worlds-') as tmp:
        while total < cases:
            f, ft, c, st = worlds_snapshot(Path(tmp), label, k, patients, requests)
            fails += f
            features.update(ft)
            statuses.update(st)
            total += c
            k += 1
            if not quiet and k % 10 == 0:
                print(f'worlds: {total} cases, {len(fails)} failing', file=sys.stderr, flush=True)
        pfails, claims, pfeatures, ptotal, pk = [], Counter(), Counter(), 0, 0
        with d61_for_w5():
            while ptotal < partial_cases:
                f, s, ft, c = d61.worlds_snapshot(Path(tmp), f'w5/{label}', pk, patients, requests)
                pfails += f
                claims.update(s)
                pfeatures.update(ft)
                ptotal += c
                pk += 1
    features['cases'] = total
    features['partial: index-block cases with an end-read user step of the hidden step\'s concept and occurrence'] = \
        pfeatures['partial: index-block cases with an end-read user step of the hidden step\'s concept and occurrence']
    floors, short = floors_of(features, S4_FLOORS)
    return {'label': label, 'cases': total, 'snapshots': k, 'statuses': dict(sorted(statuses.items())),
            'features': dict(sorted(features.items())), 'floors': floors, 'floors_short': short,
            'partial': {'cases': ptotal, 'snapshots': pk, 'claims': dict(sorted(claims.items())),
                        'features': dict(sorted(pfeatures.items())), 'failing_cases': len(pfails), 'examples': pfails[:10]},
            'failing_cases': len(fails) + len(pfails), 'failure_total': len(fails) + len(pfails), 'examples': fails[:10],
            'skips': ['rises and falls, and counts in the index period: not drawn, as D61\'s harness (S6 covers rises)']}


def worlds(args):
    """S4. Not an independent guard for D30/D31's order and envelope rules (review-core-1 finding 3): on 798f0fc the plant
    `coupled_ignores_ended` fails 1 case of 8,000 here, and the reviewer's D30/D31 mutants changed no main claim on the prototype store.
    S4 carries the shape's floor; the plant runs here only by hand (`--plant coupled_ignores_ended --any-rule`), outside the defects
    pairs; S1 at 60,000 is its catching rule."""
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    cases = args.cases or (S4_FLOORS['cases'] if args.ruled else 2000)
    with planted(plant_of(args, 'worlds')):
        report = worlds_of(cases, label, quiet=False, partial_cases=getattr(args, 'partial_cases', None))
    return finish(args, 'worlds', report, started)


# --- S5 (`metamorphic`): explicit starts, wider bounds, a zero duration, `during` against its pair -------------------------------

S5_DURING_CASES = 4000         # (iv): engine-level draws, label-seeded
S5_FLOORS = {'(i) requests asked with explicit starts': 100, '(ii) patient pairs checked': 500, '(iii) requests asked': 100,
             '(iv) patients compared': 500}


def wider(query):
    """S5(ii)'s wider request: each duration's min halved (0 written when it had none) and its max doubled; each end-point relation's
    bounds a day wider either side. A duration with only a max is written {min: 0, max: 2 max} (the same meaning, wider)."""
    q = copy.deepcopy(query)
    for s in q['steps']:
        d = s.get('duration')
        if d:
            s['duration'] = {'min': d.get('min', 0) // 2, **({'max': 2 * d['max']} if 'max' in d else {})}
    for r in q['relations']:
        if r.get('kind') == 'after' and 'end' in (r.get('from_point'), r.get('to_point')):
            if r.get('min') is not None:
                r['min'] -= DAY_MINUTES
            if r.get('max') is not None:
                r['max'] += DAY_MINUTES
    return q


def all_any_unrelaxed(spec):
    q, cond = spec['query'], spec.get('conditions') or {}
    return (all(s.get('occurrence', 'any') == 'any' for s in q['steps']) and not q.get('relaxations') and not cond.get('relaxations')
            and not (cond.get('steps') or {}))


def ii_form(spec):
    """S5(ii)'s form of a request that is not all-any and unrelaxed (review-rules 3: on the page none is, its hidden index steps
    being first or last): without its index block (`unindexed`), every step `any`, no relaxation. None for a request with a
    condition entry (a derived step: S6's) or one that reads no end."""
    if (spec.get('conditions') or {}).get('steps') or not reads_end(spec['query']):
        return None
    out = unindexed(spec)
    q = out['query']
    for s in q['steps']:
        s['occurrence'] = 'any'
    q['relaxations'] = []
    q['budget'] = '0'
    if out.get('conditions'):
        out['conditions'] = {k: v for k, v in out['conditions'].items() if k != 'relaxations'}
    return out


def with_zero_duration(query):
    q = copy.deepcopy(query)
    ends = ended_of(q)
    for s in q['steps']:
        if s['id'] in ends and 'duration' not in s:
            s['duration'] = {'min': 0}
        elif 'duration' in s and 'min' not in s['duration']:
            s['duration'] = {'min': 0, **s['duration']}       # a duration's absent min is 0: writing it changes nothing
    return q


def metamorphic_cohort(cohort, tally, fails, examples):
    """S5 (i)-(iii) on one cohort's W5 requests, served."""
    import d61_measure as d61

    def fail(rule, case, pid, *detail):
        fails[rule] += 1
        if len(examples) < 30:
            examples.append([cohort.name, case['name'], pid, rule, *detail])
    for case in cohort.cases:
        spec = d61.spec_of(case)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if answer is None:
            continue
        tally['requests'] += 1
        # (i) every absent point written "start", anchors included: identical results and counts
        other, _ = served_safely(cohort, {**spec, 'query': with_explicit_starts(spec['query'])}, fails, examples, case['name'] + ' [i]')
        tally['(i) requests asked with explicit starts'] += 1
        if other is None or other['results'] != answer['results'] or other.get('counts') != answer.get('counts'):
            fail('(i) explicit "start" points change the answer', case, None)
        # (iii) a duration {min: 0} on each end-read step without one, and min 0 written into each duration without a min: identical
        if any('duration' not in s for s in spec['query']['steps'] if s['id'] in ended_of(spec['query'])) or \
                any('min' not in s.get('duration', {'min': 0}) for s in spec['query']['steps']):
            zero, _ = served_safely(cohort, {**spec, 'query': with_zero_duration(spec['query'])}, fails, examples, case['name'] + ' [iii]')
            tally['(iii) requests asked'] += 1
            if zero is None or zero['results'] != answer['results'] or zero.get('counts') != answer.get('counts'):
                fail('(iii) a duration {min: 0} on an end-read step changes the answer', case, None)
        # (ii) wider bounds, all-any and unrelaxed: exact is never lost; a complete none under the wider is none under the narrower.
        # A request with an index block whose hidden steps are first or last is asked without its block (`unindexed`), review-rules 3
        base, narrow_answer = None, None
        if all_any_unrelaxed(spec):
            base, narrow_answer = spec, answer
        elif ii_form(spec) is not None:
            base = ii_form(spec)
            narrow_answer, _ = served_safely(cohort, base, fails, examples, case['name'] + ' [ii, all-any unrelaxed form]')
            if narrow_answer is None:
                tally['(ii) skipped: its all-any unrelaxed form refused'] += 1
                base = None
            else:
                tally['(ii) requests asked in their all-any unrelaxed form'] += 1
        if base is not None:
            wide, _ = served_safely(cohort, {**base, 'query': wider(base['query'])}, fails, examples, case['name'] + ' [ii]')
            if wide is None:
                fail('(ii) the wider request is refused', case, None)
                continue
            tally['(ii) requests all-any, unrelaxed'] += 1
            narrow, broad = w4.by_patient(narrow_answer), w4.by_patient(wide)
            for pid, r in narrow.items():
                u = broad.get(pid)
                if u is None:
                    continue
                if 'excluded' in (r['status'], u['status']):         # windowless: nothing compared (review-rules 3)
                    tally['(ii) skipped: excluded on either side'] += 1
                    continue
                if 'not_comparable' in (r['status'], u['status']):
                    tally['(ii) skipped: not_comparable on either side'] += 1
                    continue
                if w4.budget_unresolved(r) or w4.budget_unresolved(u):
                    tally['(ii) skipped: budget-unresolved on either side'] += 1
                    continue
                tally['(ii) patient pairs checked'] += 1
                if r['status'] == 'exact' and u['status'] != 'exact':
                    fail('(ii) exact under the narrower request, not under the wider', case, pid, u['status'])
                if u['status'] == 'none' and u.get('complete', True) and r['status'] != 'none':
                    fail('(ii) a complete none under the wider request, not under the narrower', case, pid, r['status'])


def during_pairs(label, cases, tally, fails, examples):
    """S5(iv), engine level: S1's draws (`random_case`, then `with_w5`) holding a `during` from A to B, the events with no end of the A
    concept, or of a concept A widens to, dropped from the patient (so every event that can bind A has an end); `during(A, B, g)` against the pair `after(A start ->
    B start, min 0)` and `after(A end -> B start, max g)`, an `extend_grace` read as the pair's `extend_max`: status, binding and
    relaxations equal; on the patient and on its boundary twin (`grace_edge`: a B start just at or just past an A end + g)."""
    T = code('patterns.test_trajectory_graph')
    TG = tg()
    rng = random.Random(f'w5/s5iv/{label}')
    for k in range(cases):
        q, p = s1_case(rng)
        durings = [r for r in q['relations'] if r['kind'] == 'during']
        if not durings:
            continue
        r0 = durings[0]
        concept = next(s for s in q['steps'] if s['id'] == r0['from'])['concept']
        drop = carriers(concept) | {x['concept'] for x in q['relaxations'] if x['kind'] == 'widen_concept' and x['step'] == r0['from']}
        events = [e for e in p['events'] if 'end' in e or not (set(e['concepts']) & drop)]
        if not events:
            continue
        patient = {**p, 'events': events}
        twin = copy.deepcopy(q)
        twin['relations'] = [x for x in twin['relations'] if x['id'] != r0['id']]
        twin['relations'] += [{'id': r0['id'], 'kind': 'after', 'from': r0['from'], 'to': r0['to'], 'min': 0},
                              {'id': r0['id'] + ':end', 'kind': 'after', 'from': r0['from'], 'to': r0['to'], 'from_point': 'end',
                               'max': r0.get('grace', 0)}]
        for x in twin['relaxations']:
            if x.get('kind') == 'extend_grace' and x.get('relation') == r0['id']:
                x.update(kind='extend_max', relation=r0['id'] + ':end', max=x.pop('grace'))
        for which, pat in (('', patient), (' (boundary)', grace_edge(random.Random(f'w5/s5iv-edge/{label}/{k}'), patient, drop,
                                                                       carriers(next(s for s in q['steps'] if s['id'] == r0['to'])['concept']),
                                                                       r0.get('grace', 0)))):
            if pat is None:
                continue
            try:
                a, b = TG.match(q, pat), TG.match(twin, pat)
            except ValueError as error:
                fails['(iv) refused'] += 1
                examples.append(['engine', k, '(iv) refused' + which, refusal_of(error)])
                continue
            if 'SEARCH_BUDGET_EXHAUSTED' in (a.get('reason'), b.get('reason')):
                tally['(iv) skipped: budget-unresolved'] += 1
                continue
            tally['(iv) patients compared' + which] += 1
            if T.differential_view(a) != T.differential_view(b):
                fails['(iv) during differs from its start-and-end pair'] += 1
                if len(examples) < 30:
                    examples.append(['engine', k, '(iv)' + which, T.differential_view(a), T.differential_view(b), q, pat])


def grace_edge(rng, patient, a_concepts, b_concepts, grace):
    """S5(iv)'s boundary patient: an event that can bind A gets a certain end x, and another event carrying B's concept starts at
    exactly x + grace + 1 (just outside the grace) or x + grace (just inside), so an off-by-one in the grace shows. None when no such
    pair, or when any event names a shared variable."""
    if any(k.endswith('_var') for e in patient['events'] for k in e):
        return None
    out = copy.deepcopy(patient)
    froms = [e for e in out['events'] if 'end' in e and set(e['concepts']) & a_concepts]
    if not froms:
        return None
    a = rng.choice(froms)
    tos = [e for e in out['events'] if e is not a and set(e['concepts']) & b_concepts]
    if not tos:
        return None
    b = rng.choice(tos)
    x = max(a['end'][0], a['start'][1])
    a['end'] = [x, x]
    v = x + grace + rng.choice((1, 1, 0))
    b['start'] = [v, v]
    if 'end' in b and b['end'][0] < v:
        b['end'] = [v, None if b['end'][1] is None else max(v, b['end'][1])]
    return out


def metamorphic(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    label = check_label(getattr(args, 'label', None) or DEV_LABEL, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    tally, fails, examples = Counter(), Counter(), []
    with planted(plant_of(args, 'metamorphic')):
        used, _ = extend_while_short(names, [], node_of(args), lambda c: metamorphic_cohort(c, tally, fails, examples), lambda: False)
        during_pairs(label, args.cases or S5_DURING_CASES, tally, fails, examples)
    floors, short = floors_of(tally, S5_FLOORS)
    report = {'cohorts': used, 'label': label, 'tally': dict(sorted(tally.items())), 'floors': floors, 'floors_short': short,
              'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:30],
              'skips': ['(ii): patients not_comparable or budget-unresolved on either side', '(iv): budget-unresolved cases',
                        'refused requests (C1)']}
    return finish(args, 'metamorphic', report, started)


# --- S6 (`differential`): each derived-route request on S against the same request on the re-coded snapshot S'' ------------------

S6_ROUTES = ('B1.1', 'RF', 'C', 'G', 'GC', 'CNT', 'NTH')
S6_MEDICINES = ('valproate', 'stiripentol', 'clobazam', 'levetiracetam', 'carbamazepine', 'topiramate', 'sodium_channel_blocker',
                'antiseizure')
S6_OTHERS = ('febrile_seizure', 'seizure', 'dravet', 'status_epilepticus', 'myoclonic_seizure', 'weight', 'dev_delay')
S6_FLOORS = {'decided, beside a rise or fall (RF)': 300, 'decided, beside a gene step (G)': 300,
             'decided, beside a gene step, coded (GC)': 300, 'decided, beside a count (CNT)': 300, 'decided, beside an Nth step': 300,
             'results the counts post-pass refines': 100, 'decided, first or last on the end-read step': 100,
             'decided, linked patients': 50}
S6_KEYS = w4.S6_KEYS
DAY = w4.DAY


def s6_request(rng, route, medicines, others, windows_of):
    """One drawn request of `route` (store clock): an end-read medicine step A (a relation from its end, or a duration, or both;
    any, first or last), 0-2 plain steps of other concepts, and the route's derived step: a value step (B1.1), a rise or fall (RF),
    coded only (C), a gene step (G, GC), a count (CNT) or an Nth occurrence (NTH), each of a concept outside A's family (checked by
    `s6_accepted`)."""
    gc, rc, cc, es_ = code('patterns.store_conditions_gene'), code('patterns.store_conditions_relative'), \
        code('patterns.store_conditions_coded'), es()
    a = {'id': 'A', 'concept': rng.choice(medicines), 'occurrence': rng.choice(('any', 'any', 'first', 'last'))}
    steps, conds = [a], {}
    for sid in 'BC'[:rng.randint(0, 2)]:
        steps.append({'id': sid, 'concept': rng.choice(others), 'occurrence': rng.choice(('any', 'any', 'first', 'last'))})
    profile = None
    if route == 'B1.1':
        steps.append({'id': 'M', 'concept': 'weight'})
        conds['M'] = {'unit': 'kg', 'ge': rng.choice(('10', '15', '25'))}
        profile = es_.CONDITIONS_PROFILE_1_1
    elif route == 'RF':
        steps.append({'id': 'M', 'concept': 'seizure_frequency'})
        conds['M'] = {'relative': {'kind': rng.choice(('rise', 'fall')), 'factor': rng.choice(('1.5', '2')), 'unit': '/month',
                                   'floor': '1', 'baseline': {'previous': rng.randint(1, 2), 'within': 75 * DAY}}}
        profile = rc.CONDITIONS_PROFILE_1_2
    elif route == 'C':
        profile = cc.CONDITIONS_PROFILE_1_3
    elif route in ('G', 'GC'):
        steps.append({'id': 'G', 'concept': rng.choice(('gene:SCN1A', 'gene:CDKL5'))})
        conds['G'] = {'gene': dict(gc.GENE_SPEC)}
        profile = gc.GENE_PROFILE if route == 'G' else gc.GENE_CODED_PROFILE
    elif route == 'CNT':
        steps.append({'id': 'N', 'concept': rng.choice(('dravet', 'seizure', 'febrile_seizure')), 'occurrence': 'any'})
        conds['N'] = {'count': {'at_least': rng.choice((2, 3, 4)), 'within': rng.choice(('window', {'span': 365 * DAY}))}}
        profile = es_.CONDITIONS_PROFILE_1_1
    elif route == 'NTH':
        steps.append({'id': 'N', 'concept': rng.choice(('dravet', 'seizure', 'febrile_seizure')), 'occurrence': 'any'})
        conds['N'] = {'occurrence': {rng.choice(('nth', 'nth_last')): rng.choice((2, 3))}}
        profile = es_.CONDITIONS_PROFILE_1_1
    rng.shuffle(steps)
    relations = []
    for i in range(1, len(steps)):
        x, y = steps[rng.randrange(i)]['id'], steps[i]['id']
        if rng.random() < 0.5:
            x, y = y, x
        lo = rng.choice((-200, 0, 0, 30)) * DAY
        r = {'id': f'R{i}', 'kind': 'after', 'from': x, 'to': y, 'min': lo, 'max': lo + rng.choice((90, 365, 1500)) * DAY}
        if 'A' in (x, y) and rng.random() < 0.6:
            r['from_point' if x == 'A' else 'to_point'] = 'end'
        relations.append(r)
    if 'A' not in ended_of({'steps': steps, 'relations': relations}) or rng.random() < 0.3:
        a['duration'] = rng.choice(({'min': 30 * DAY}, {'max': 365 * DAY}, {'min': 0}))
    query = {'profile': tg().PROFILE_ID, 'scope': rng.choice(tg().SCOPES), 'steps': steps, 'relations': relations, 'relaxations': [],
             'budget': '0'}
    conditions = None
    if profile is not None:
        conditions = {'profile': profile, 'steps': conds}
        if route in ('C', 'GC'):
            conditions['exclude_kinds'] = ['mention']
    return query, conditions, windows_of(rng)


def s6_accepted(query, conditions, known, ancestors):
    """Whether a drawn request names only the snapshot's concepts, no other step's concept meets an end-read concept's family (so
    re-coding the end-read concepts' points changes no other step), and its route's `Request` accepts it."""
    ends = ended_of(query)
    fam = lambda c: {c} | set(ancestors.get(c, ())) | {d for d, ups in ancestors.items() if c in ups}      # noqa: E731
    read = set().union(*[fam(c) for s in query['steps'] if s['id'] in ends for c in flat(s['concept'])])
    for s in query['steps']:
        for c in flat(s['concept']):
            if not c.startswith('gene:') and c not in known:
                return False
            if s['id'] not in ends and fam(c) & read:
                return False
    return w4.s6_accepted(query, conditions, known)


def recoded(ingest, concepts):
    """S'' (finding 12): the ingest with every point record (no end) carrying one of `concepts` through the closure re-coded: each of
    its concepts whose closure meets `concepts` is replaced by a fresh concept `w5recoded:<concept>` that no step names and that has
    no ancestor. Its times, variables, source and window stay; nothing is deleted."""
    prime = copy.deepcopy(ingest)
    anc = prime['closure']['ancestors']
    fresh = set()
    for p in prime['patients']:
        for e in p['events']:
            if 'end' in e:
                continue
            swapped = []
            for c in e['concepts']:
                if ({c} | set(anc.get(c, ()))) & concepts:
                    swapped.append(f'w5recoded:{c}')
                    fresh.add(f'w5recoded:{c}')
                else:
                    swapped.append(c)
            e['concepts'] = swapped
    for c in fresh:
        anc[c] = []
    prime['closure']['version'] = ingest['closure']['version'] + '+w5recoded'
    return prime


def differential_cohort(name, path, per_route, tally, fails, examples, node, tmp):
    """S6 on one cohort: `per_route` drawn requests per route, on S and on S'' (both built from the cohort's ingest with every third
    patient linked, `w4.with_links`), through the unchanged route machinery (`store_conditions.match`), stated and coded."""
    gc, sp, sc_, es_ = code('patterns.store_conditions_gene'), code('store_parity'), sc(), es()
    cohort = json.loads(Path(path).read_text(encoding='utf-8'))
    ingest = gc.synthetic_ingest(cohort, series=True)
    known = set(ingest['closure']['ancestors'])
    ancestors = ingest['closure']['ancestors']
    ingest, _ = w4.with_links(ingest, [c for c in (*S6_MEDICINES, *S6_OTHERS) if c in known])
    tests = code('patterns.test_gene_steps')
    rng = random.Random(f'w5/s6/{name}')
    medicines = [c for c in S6_MEDICINES if c in known]
    others = [c for c in S6_OTHERS if c in known]
    requests = []
    for route in S6_ROUTES:
        got = tries = 0
        while got < per_route and tries < per_route * 50:
            tries += 1
            q, c, w = s6_request(rng, route, medicines, others, lambda r: tests.windows_for(r, ingest))
            if s6_accepted(q, c, known, ancestors):
                requests.append((route, q, c, w))
                got += 1
    read = set()
    for _, q, _, _ in requests:
        read |= {c for s in q['steps'] if s['id'] in ended_of(q) for c in flat(s['concept'])}
    prime = recoded(ingest, read)
    root = Path(tmp) / f's6-{name}'
    S = es_.open_store(es_.build(ingest, root / 's'), verify='content')
    SP = es_.open_store(es_.build(prime, root / 'spp'), verify='content')
    try:
        snap = w4.Snapshot(S)
        linked = {pid for pid, idx in snap.idx.items() if idx in snap.linked}
        for route, query, conditions, windows in requests:
            tally[f'requests ({route})'] += 1
            try:
                a = sc_.match(S, query, windows, conditions=conditions)
            except ValueError as error:
                tally[f'refused on S ({refusal_of(error)})'] += 1
                try:
                    sc_.match(SP, query, windows, conditions=conditions)
                    fails['refused on S only'] += 1
                    examples.append([name, route, 'refused on S only', str(error)[:160]])
                except ValueError:
                    pass
                continue
            except Exception as error:
                fails['internal error'] += 1
                examples.append([name, route, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
                continue
            b = sc_.match(SP, query, windows, conditions=conditions)
            tally['results the counts post-pass refines'] += ((a.get('derived_steps') or {}).get('count_refinement') or {}).get('refined', 0)
            nth = route == 'NTH'
            ordered = ordered_ended(query)
            for x, y in zip(a['results'], b['results'], strict=True):
                pid = x['patient_id']
                if any(x.get(k) != y.get(k) for k in S6_KEYS):
                    if 'not_comparable' in (x['status'], y['status']) and x.get('reason') != y.get('reason'):
                        tally['not_comparable differences named (re-coding removed a source\'s last record of the concept)'] += 1
                        continue
                    extra = set(y.get('uncovered_steps') or ()) - set(x.get('uncovered_steps') or ())
                    if ([k for k in S6_KEYS if x.get(k) != y.get(k)] == ['uncovered_steps'] and extra and extra <= ended_of(query)
                            and set(x.get('uncovered_steps') or ()) <= set(y['uncovered_steps'])):
                        # coverage reads an end-read step by its base concepts (S3), points included: on S'' a source whose
                        # only records of the concept were the re-coded points no longer covers it
                        tally['uncovered on S\'\' only, end-read steps (re-coding removed a source\'s points of the concept)'] += 1
                        continue
                    if ([k for k in S6_KEYS if x.get(k) != y.get(k)] == ['reason'] and x['status'] == 'none'
                            and x.get('reason') is None and y.get('reason') == 'FILTERED'):
                        # the same complete `none`, proved on S'' by the candidate filter: the prune reads a with-end name through
                        # its base concepts' summaries (conservative), and S'' no longer has the re-coded points they counted
                        tally['none on both, FILTERED on S\'\' only (the prune\'s base summary counted the re-coded points)'] += 1
                        continue
                    fails['the request on S differs from the same request on S\'\''] += 1
                    if len(examples) < 20:
                        examples.append([name, route, pid, {k: x.get(k) for k in S6_KEYS if x.get(k) != y.get(k)},
                                         {k: y.get(k) for k in S6_KEYS if x.get(k) != y.get(k)}])
                tally[f'patient-results compared ({route})'] += 1
                if x['status'] in DECIDED:
                    tally[{'B1.1': 'decided, beside a value condition (B1.1)', 'RF': 'decided, beside a rise or fall (RF)',
                           'C': 'decided, coded only (C)', 'G': 'decided, beside a gene step (G)',
                           'GC': 'decided, beside a gene step, coded (GC)', 'CNT': 'decided, beside a count (CNT)',
                           'NTH': 'decided, beside an Nth step'}[route]] += 1
                    tally['decided, first or last on the end-read step'] += ordered
                    tally['decided, linked patients'] += pid in linked
    finally:
        S.close()
        SP.close()
        es_.close_pools()


def differential(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_extension(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples = Counter(), Counter(), []
    short = lambda: bool(floors_of(tally, S6_FLOORS)[1])     # noqa: E731
    per_route = args.per_route or 40
    used, extended = [], []
    e0 = code('e0_measure')
    with planted(plant_of(args, 'differential')), tempfile.TemporaryDirectory(prefix='w5-s6-') as tmp:
        for name in [*names, *extension]:
            if name in extension and not short():
                break
            path = page_cohort() if name == 'page' else Path(tmp) / f'cohort-{name}.json'
            if name != 'page':
                e0.generate(int(name), path)
            differential_cohort(str(name), path, per_route, tally, fails, examples, node_of(args), tmp)
            used.append(str(name))
            if name in extension:
                extended.append(str(name))
    floors, floors_short = floors_of(tally, S6_FLOORS)
    report = {'cohorts': used, 'extended': extended, 'per_route': per_route, 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': floors_short, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:20],
              'skips': ['a not_comparable whose reason differs between S and S\'\' (re-coding can remove a source\'s last record of '
                        'the concept: named, counted, never failed)']}
    return finish(args, 'differential', report, started)


# --- U1, U2 (`unresolved`): budget-unresolved and order-uncertain, served, at the hosted search budget ----------------------------

U1_POOLED, U1_PER_REQUEST = 0.01, 0.05
U2_POOLED = 0.05
U2_FLOORS = {'U2: decided patient-results on first or last end-read requests': 200}


def unresolved_cohort(cohort, tally, rows, fails, examples):
    import d61_measure as d61
    for case in cohort.cases:
        spec = d61.clamp_budget(d61.spec_of(case), HOSTED_SEARCH_BUDGET)
        if w4.hosted_refusal(spec):
            tally['requests above the hosted caps (not counted)'] += 1
            continue
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if answer is None:
            continue
        windowed = [r for r in answer['results'] if r['status'] != 'excluded' and (answer.get('index') is None or
                    ((answer['index'].get('windows') or {}).get(r['patient_id']) is not None))]
        budget = sum(1 for r in windowed if w4.budget_unresolved(r))
        order = sum(1 for r in windowed if r['status'] == 'unresolved' and r.get('reason') == 'OCCURRENCE_ORDER_UNCERTAIN')
        ordered = ordered_ended(spec['query'])
        tally['U1: windowed patient-results'] += len(windowed)
        tally['U1: SEARCH_BUDGET_EXHAUSTED'] += budget
        allowed = max(1, U1_PER_REQUEST * len(windowed))
        row = {'cohort': cohort.name, 'windowed': len(windowed), 'budget_unresolved': budget, 'allowed': allowed,
               'order_uncertain': order, 'first_or_last_end_read': ordered}
        if budget > allowed:
            fails['U1: a request over 5% or 1 patient'] += 1
            examples.append([cohort.name, case['name'], budget, len(windowed)])
        if ordered:
            tally['U2: windowed patient-results on first or last end-read requests'] += len(windowed)
            tally['U2: OCCURRENCE_ORDER_UNCERTAIN'] += order
            tally['U2: decided patient-results on first or last end-read requests'] += sum(1 for r in windowed if r['status'] in DECIDED)
        rows[f'{cohort.name} | {case["name"]}'] = row


def unresolved_section(tally, rows, fails):
    """U1's and U2's pooled rates and bars from the per-request rows (`unresolved_cohort`); the pooled failures added to `fails`."""
    u1 = tally['U1: SEARCH_BUDGET_EXHAUSTED'] / tally['U1: windowed patient-results'] if tally['U1: windowed patient-results'] else 0
    u2 = (tally['U2: OCCURRENCE_ORDER_UNCERTAIN'] / tally['U2: windowed patient-results on first or last end-read requests']
          if tally['U2: windowed patient-results on first or last end-read requests'] else 0)
    if u1 > U1_POOLED:
        fails['U1: pooled SEARCH_BUDGET_EXHAUSTED over 1%'] += 1
    if u2 > U2_POOLED:
        fails['U2: pooled OCCURRENCE_ORDER_UNCERTAIN over 5%'] += 1
    floors, short = floors_of(tally, U2_FLOORS)
    return {'search_budget': HOSTED_SEARCH_BUDGET, 'u1_pooled_rate': round(u1, 5), 'u2_pooled_rate': round(u2, 5),
            'bars': {'U1_pooled': U1_POOLED, 'U1_per_request': 'max(5%, 1 patient)', 'U2_pooled': U2_POOLED},
            'floors': floors, 'floors_short': short, 'requests': rows,
            'skips': ['requests above the hosted caps', 'refused requests (C1)']}


def unresolved(args):
    """U1 and U2 alone (development and `defects`). The ruled U1 and U2 are in the census report (`/unresolved`): C1's job asks the
    same requests, and the plan names no report of their own (G1's list of W5 reports has none)."""
    started = time.perf_counter()
    if args.ruled and not getattr(args, '_nowrite', False):
        raise SystemExit('unresolved: the ruled U1 and U2 are in the census report (`census --ruled`)')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, rows, fails, examples = Counter(), {}, Counter(), []
    with planted(plant_of(args, 'unresolved')):
        used, _ = extend_while_short(names, [], node_of(args), lambda c: unresolved_cohort(c, tally, rows, fails, examples), lambda: False)
    section = unresolved_section(tally, rows, fails)
    report = {'cohorts': used, 'tally': dict(sorted(tally.items())), **section, 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:20]}
    return finish(args, 'unresolved', report, started)


# --- U3 (`stress`): exposure-heavy patients, engine, per cell against its Clopper-Pearson bar ------------------------------------

STRESS_NS = (10, 20, 40, 80)
STRESS_PER = 200
STRESS_BUDGETS = (1000, 40000)
U3_CONFIDENCE, U3_ALPHA = 0.95, 0.001
# U3's development counts per cell (label w5-stress-dev, 200 patients, the final code), fixed at STOP 2 and frozen in the freeze
# record before any ruled run: {'<shape> | n=<n> | budget <b>': count}. Without them `stress --ruled` refuses to rule.
U3_DEV_COUNTS = {   # review-rules 7: ~/ptm-local/w5/core/stop2_u3.json (STOP 2, w5-stress-dev, 200 per cell), its 48 barred cells,
    # keys converted from 'n=<n> | <shape> | budget <b>' to `stress_of`'s '<shape> | n=<n> | budget <b>'
    'W5 chain 4 nested while taking + switch | n=10 | budget 1000': 0,
    'W5 chain 4 nested while taking + switch | n=10 | budget 40000': 0,
    'W5 chain 4 nested while taking + switch | n=20 | budget 1000': 0,
    'W5 chain 4 nested while taking + switch | n=20 | budget 40000': 0,
    'W5 chain 4 nested while taking + switch | n=40 | budget 1000': 0,
    'W5 chain 4 nested while taking + switch | n=40 | budget 40000': 0,
    'W5 chain 4 nested while taking + switch | n=80 | budget 1000': 0,
    'W5 chain 4 nested while taking + switch | n=80 | budget 40000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=10 | budget 1000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=10 | budget 40000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=20 | budget 1000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=20 | budget 40000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=40 | budget 1000': 14,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=40 | budget 40000': 0,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=80 | budget 1000': 12,
    'W5 cycle: B while A, C starts after A stops and before B+60 | n=80 | budget 40000': 0,
    'W5 duration >= 180 and seizure while taking | n=10 | budget 1000': 0,
    'W5 duration >= 180 and seizure while taking | n=10 | budget 40000': 0,
    'W5 duration >= 180 and seizure while taking | n=20 | budget 1000': 0,
    'W5 duration >= 180 and seizure while taking | n=20 | budget 40000': 0,
    'W5 duration >= 180 and seizure while taking | n=40 | budget 1000': 0,
    'W5 duration >= 180 and seizure while taking | n=40 | budget 40000': 0,
    'W5 duration >= 180 and seizure while taking | n=80 | budget 1000': 0,
    'W5 duration >= 180 and seizure while taking | n=80 | budget 40000': 0,
    'W5 first drug stopped, seizure within 30 | n=10 | budget 1000': 0,
    'W5 first drug stopped, seizure within 30 | n=10 | budget 40000': 0,
    'W5 first drug stopped, seizure within 30 | n=20 | budget 1000': 0,
    'W5 first drug stopped, seizure within 30 | n=20 | budget 40000': 0,
    'W5 first drug stopped, seizure within 30 | n=40 | budget 1000': 0,
    'W5 first drug stopped, seizure within 30 | n=40 | budget 40000': 0,
    'W5 first drug stopped, seizure within 30 | n=80 | budget 1000': 0,
    'W5 first drug stopped, seizure within 30 | n=80 | budget 40000': 0,
    'W5 seizure within 7 after drug stopped | n=10 | budget 1000': 0,
    'W5 seizure within 7 after drug stopped | n=10 | budget 40000': 0,
    'W5 seizure within 7 after drug stopped | n=20 | budget 1000': 0,
    'W5 seizure within 7 after drug stopped | n=20 | budget 40000': 0,
    'W5 seizure within 7 after drug stopped | n=40 | budget 1000': 0,
    'W5 seizure within 7 after drug stopped | n=40 | budget 40000': 0,
    'W5 seizure within 7 after drug stopped | n=80 | budget 1000': 0,
    'W5 seizure within 7 after drug stopped | n=80 | budget 40000': 0,
    'W5 while taking via end (2 steps) | n=10 | budget 1000': 0,
    'W5 while taking via end (2 steps) | n=10 | budget 40000': 0,
    'W5 while taking via end (2 steps) | n=20 | budget 1000': 0,
    'W5 while taking via end (2 steps) | n=20 | budget 40000': 0,
    'W5 while taking via end (2 steps) | n=40 | budget 1000': 0,
    'W5 while taking via end (2 steps) | n=40 | budget 40000': 0,
    'W5 while taking via end (2 steps) | n=80 | budget 1000': 0,
    'W5 while taking via end (2 steps) | n=80 | budget 40000': 0,
}


def stress_patient(rng, n, pid):
    """Probe 4's exposure-heavy patient (plan 2.10): n exposures of one drug (30% ongoing, uncertain ranges), 2n dispensing points of
    the drug, and max(3, n) seizure points."""
    ev = []
    for i in range(n):
        s = rng.randint(0, 3000)
        w = rng.choice([0, 0, 1, 7])
        e = {'id': f'x{i}', 'concepts': ['drug', 'med'], 'start': [s, s + w]}
        if rng.random() < 0.3:
            e['end'] = [s, None]
        else:
            f = s + rng.randint(5, 400)
            e['end'] = [f, f + rng.choice([0, 3, 30])]
        ev.append(e)
    for i in range(n * 2):
        s = rng.randint(0, 3400)
        ev.append({'id': f'd{i}', 'concepts': ['drug', 'med'], 'start': [s, s]})
    for i in range(max(3, n)):
        s = rng.randint(0, 3400)
        w = rng.choice([0, 0, 2, 30])
        ev.append({'id': f's{i}', 'concepts': ['seizure'], 'start': [s, s + w]})
    return {'patient_id': pid, 'window': {'start': 0, 'end': 3650}, 'events': ev}


def _A(rid, a, b, lo=None, hi=None, **k):
    return {'id': rid, 'kind': 'after', 'from': a, 'to': b, **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi}), **k}


def _D(rid, a, b, g=0):
    return {'id': rid, 'kind': 'during', 'from': a, 'to': b, 'grace': g}


def _S(i, c, occ='any', **k):
    return {'id': i, 'concept': c, 'occurrence': occ, **k}


# Probe 4's shapes: the six W5 shapes are barred, the four twins (no W5 key) reported.
STRESS_SHAPES = {
    'W5 while taking via end (2 steps)': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r1', 'A', 'B', 0), _A('r2', 'A', 'B', None, 7, from_point='end')]),
    'W5 seizure within 7 after drug stopped': ([_S('A', 'drug'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0, 7, from_point='end')]),
    'W5 chain 4 nested while taking + switch': ([_S('A', 'drug'), _S('B', 'seizure'), _S('C', 'drug'), _S('D', 'seizure')],
                                                [_A('r1', 'A', 'B', 0), _A('r2', 'A', 'B', None, 0, from_point='end'),
                                                 _A('r3', 'A', 'C', 0, 30, from_point='end'), _A('r4', 'C', 'D', 0),
                                                 _A('r5', 'C', 'D', None, 0, from_point='end')]),
    'W5 first drug stopped, seizure within 30': ([_S('A', 'drug', 'first'), _S('B', 'seizure')], [_A('r', 'A', 'B', 0, 30, from_point='end')]),
    'W5 cycle: B while A, C starts after A stops and before B+60': (
        [_S('A', 'drug'), _S('B', 'seizure'), _S('C', 'drug', duration={'min': 30})],
        [_A('r1', 'A', 'B', 0), _A('r2', 'A', 'B', None, 0, from_point='end'), _A('r3', 'A', 'C', 0, None, from_point='end'),
         _A('r4', 'B', 'C', None, 60)]),
    'W5 duration >= 180 and seizure while taking': ([_S('A', 'drug', duration={'min': 180}), _S('B', 'seizure')],
                                                    [_A('r1', 'A', 'B', 0), _A('r2', 'A', 'B', None, 0, from_point='end')]),
    'twin during (2 steps)': ([_S('A', 'drug'), _S('B', 'seizure')], [_D('d', 'A', 'B', 7)]),
    'twin chain 4 during + start gap': ([_S('A', 'drug'), _S('B', 'seizure'), _S('C', 'drug'), _S('D', 'seizure')],
                                        [_D('d1', 'A', 'B'), _A('r3', 'A', 'C', 0, 400), _D('d2', 'C', 'D')]),
    'twin first drug during grace 30': ([_S('A', 'drug', 'first'), _S('B', 'seizure')], [_D('d', 'A', 'B', 30)]),
    'twin cycle with during': ([_S('A', 'drug'), _S('B', 'seizure'), _S('C', 'drug')],
                               [_D('d', 'A', 'B'), _A('r3', 'A', 'C', 0), _A('r4', 'B', 'C', None, 60)]),
}


def binomial_tail(n, p, b):
    """P(Binomial(n, p) >= b), exactly (math.comb)."""
    if b <= 0:
        return 1.0
    return sum(math.comb(n, k) * p ** k * (1 - p) ** (n - k) for k in range(b, n + 1))


def clopper_pearson_upper(x, n, confidence=U3_CONFIDENCE):
    """The one-sided upper Clopper-Pearson bound: the p at which P(Binomial(n, p) <= x) = 1 - confidence (bisection; 1 when x = n)."""
    if x >= n:
        return 1.0
    lo, hi = x / n, 1.0
    for _ in range(200):
        mid = (lo + hi) / 2
        if 1 - binomial_tail(n, mid, x + 1) > 1 - confidence:
            lo = mid
        else:
            hi = mid
    return hi


def cell_bar(x, n=STRESS_PER, alpha=U3_ALPHA):
    """U3's per-cell failing count (plan 5 U3): from the development count x, p_u = the one-sided 95% Clopper-Pearson upper bound;
    the cell fails at b, the least count with P(Binomial(n, p_u) >= b) <= alpha. (p_u, b)."""
    p_u = clopper_pearson_upper(x, n)
    b = 0
    while binomial_tail(n, p_u, b) > alpha:
        b += 1
    return p_u, b


def stress_of(label, dev_counts=None, per=STRESS_PER):
    """Each cell (shape, n, budget): budget-unresolved count among `per` patients drawn from `label`'s stream
    (`random.Random(f'{label}-{n}-{k}')`, probe 4's), ms per patient; a W5 cell fails at its bar from `dev_counts`."""
    TG = tg()
    cells, failing = {}, []
    for n in STRESS_NS:
        patients = [stress_patient(random.Random(f'{label}-{n}-{k}'), n, f'P{k}') for k in range(per)]
        for name, (steps, relations) in STRESS_SHAPES.items():
            for budget in STRESS_BUDGETS:
                pq = TG.PreparedQuery({'profile': TG.PROFILE_ID, 'steps': copy.deepcopy(steps), 'relations': copy.deepcopy(relations),
                                       'search_budget': budget})
                t0 = time.perf_counter()
                results = [TG.match_prepared(pq, p) for p in patients]
                dt = time.perf_counter() - t0
                key = f'{name} | n={n} | budget {budget}'
                count = sum(1 for r in results if w4.budget_unresolved(r))
                row = {'budget_unresolved': count, 'patients': per, 'barred': name.startswith('W5 '),
                       'statuses': dict(sorted(Counter(r['status'] if r['status'] != 'unresolved' else 'unresolved:' + r.get('reason', '')
                                                       for r in results).items())),
                       'ms_per_patient': round(1000 * dt / per, 2)}
                if row['barred'] and dev_counts is not None:
                    p_u, b = cell_bar(dev_counts[key])
                    row.update(dev_count=dev_counts[key], p_u=round(p_u, 5), fails_at=b, passes=count < b)
                    if count >= b:
                        failing.append(key)
                cells[key] = row
    return cells, failing


def stress(args):
    started = time.perf_counter()
    label = args.label or (STRESS_LABEL if args.ruled else DEV_STRESS_LABEL)
    check_label(label, args.ruled, (STRESS_LABEL, DEFECTS_LABEL))
    dev = getattr(args, '_dev_counts', None) or U3_DEV_COUNTS      # `defects` pairs a planted run with its unplanted counts
    if args.ruled and U3_DEV_COUNTS is None and not getattr(args, '_nowrite', False):
        raise SystemExit('stress: U3_DEV_COUNTS is not frozen (STOP 2 fixes it, the freeze record holds it): no ruled run without it')
    with planted(plant_of(args, 'stress')):
        cells, failing = stress_of(label, dev, args.per or STRESS_PER)
    barred = [k for k, v in cells.items() if v['barred']]
    report = {'label': label, 'per_cell': args.per or STRESS_PER, 'ns': list(STRESS_NS), 'budgets': list(STRESS_BUDGETS),
              'barred_cells': len(barred), 'cells': cells, 'failing_cells': failing, 'failure_total': len(failing),
              'bar_rule': 'p_u = one-sided 95% Clopper-Pearson upper bound of the development count; a cell fails at the least b with '
                          'P(Binomial(200, p_u) >= b) <= 0.001',
              'false_fail_rate': 'at most 0.001 per cell within its development bound, at most 4.8% over 48 cells (union bound)'}
    if dev is None:
        report['development_bars'] = {k: dict(zip(('p_u', 'fails_at'), (round(cell_bar(cells[k]['budget_unresolved'])[0], 5),
                                                                       cell_bar(cells[k]['budget_unresolved'])[1]))) for k in barred}
        report['note'] = 'U3_DEV_COUNTS not frozen: the counts here are what STOP 2 would freeze; no cell is barred'
    return finish(args, 'stress', report, started)


# --- B1 (`unchanged`): every request not using W5 against the merge base -------------------------------------------------------

B1_NAME_TABLES = (('event_concepts', 'concept'), ('concept_closure', 'concept'), ('concept_closure', 'ancestor'),
                  ('source_concepts', 'concept'), ('excluded_records', 'concept'))


def b1_split(items):
    """Assumption 9's split, as the evaluator reads it (`ended_of`): B1 compares the requests that read no end; one that reads an
    end is left out, counted and a failure (B1's request sets are W4's and earlier, written before W5, so none should)."""
    kept, reading = [], []
    for name, served, cases in items:
        kept.append((name, served, [c for c in cases if not reads_end(c['query'])]))
        reading += [[name, c['name']] for c in cases if reads_end(c['query'])]
    return kept, reading


def names_in_tables(store):
    """The with-end names found in the snapshot's tables (plan 2.4: "the names are in no table"), by the evaluator's SQL."""
    found = {}
    for table, column in B1_NAME_TABLES:
        try:
            rows = store.query(f"SELECT count(*) FROM {table} WHERE {column} LIKE 'with-end:%'")
        except Exception as error:         # a table the snapshot lacks: named, never a pass by silence
            found[f'{table}.{column}'] = f'unreadable: {type(error).__name__}'
            continue
        if rows[0][0]:
            found[f'{table}.{column}'] = rows[0][0]
    return found


@contextlib.contextmanager
def compiled_watch(seen):
    """B1's "no Request newly built for a request without lists, end reads or conditions" (plan 2.4): every query
    `execution_store.compile_alternatives` returns as a `trajectory_graph.CompiledQuery` for a query sent with no list and no end
    read is recorded in `seen` (absent before W5: `seen['not checkable']`)."""
    ES, TG = es(), tg()
    original = getattr(ES, 'compile_alternatives', None)
    cls = getattr(TG, 'CompiledQuery', None)
    if original is None or cls is None:
        seen['not checkable'] = 'no execution_store.compile_alternatives or trajectory_graph.CompiledQuery (before W5)'
        yield
        return

    def watched(query, *a, **k):
        out = original(query, *a, **k)
        plain_query = query.get('query', query) if isinstance(query, dict) else query
        if isinstance(plain_query, dict) and not w4.has_list(plain_query) and not reads_end(plain_query):
            got = out[0] if isinstance(out, tuple) else out
            if isinstance(got, cls):
                seen['built'] = seen.get('built', 0) + 1
        return out
    from unittest import mock
    with mock.patch.object(ES, 'compile_alternatives', watched):
        yield


def unchanged(args):
    """B1 (plan 5, as v1): D61's rule 1 with W4's amended digest on the census (994 requests), the 9 templates and W4's alternatives
    census (`w4_requests.cjs`), `partial` off and on, at each request's own search budget and at the hosted 1,000, on the page
    cohort and each seed, against the merge base's answers (a child importing the merge base's code). The split is assumption 9's
    predicate (`b1_split`); the with-end names in no table; no CompiledQuery for a request without lists or end reads. W4's F shapes
    re-counted (0 each). `defects` runs it reduced (`_reduced`: the page's census and W4's alternatives census, own budget)."""
    import d61_measure as d61
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    reduced = getattr(args, '_reduced', False)
    if reduced:
        names = ['page']
    node = node_of(args)
    seen = {}
    with planted(plant_of(args, 'unchanged')), tempfile.TemporaryDirectory(prefix='w5-unchanged-') as tmp, \
            contextlib.ExitStack() as stack:
        stack.enter_context(compiled_watch(seen))
        if args.base:
            base_root, base = Path(args.base), 'given'
        else:
            base, why = d61.merge_base()
            if base is None:
                raise SystemExit(f'unchanged: {why}')
            base_root = stack.enter_context(d61.base_checkout(base))
        census = d61.Cohorts(names, node, 'census', Path(tmp) / 'census')     # the page's census; each seed's templates
        templates = d61.Cohorts(['page'], node, 'templates', Path(tmp) / 'templates') if 'page' in names and not reduced else None
        try:
            items = census.items + ([('page templates', served, cases) for _, served, cases in templates.items] if templates else [])
            for name, served, _ in census.items:      # W4's alternatives census, on the cohort's own served store
                path = served.store.cohort_path
                items.append((f'{name} w4 alternatives', served, w4.alternatives_requests(path, node, 'census')['cases']))
            items, reading = b1_split(items)
            shapes = Counter()
            for _, _, cases in items:
                for case in cases:
                    shapes.update(w4.f_shapes(d61.spec_of(case)))
            report = {'cohorts': [str(n) for n in names], 'base': {'commit': base, 'root': str(base_root)},
                      'requests_by_set': {name: len(cases) for name, _, cases in items},
                      'split': {'predicate': 'assumption 9 (the evaluator\'s ended_of)', 'reading_an_end': reading[:20],
                                'reading_an_end_count': len(reading)},
                      'f_shapes': {f'F{k}': shapes[f'F{k}'] for k in range(1, 8)}}
            paths = {name: str(served.store.cohort_path) for name, served, _ in items}
            total = 0
            budgets = (('own_budget', None),) if reduced else (('own_budget', None), ('hosted_budget', HOSTED_SEARCH_BUDGET))
            from unittest import mock
            real_anchor = d61.anchor_steps

            def anchor_steps(query, conditions, hidden):
                # W4's alternatives requests list concepts, which d61's anchor-identical reading (a pair lookup) cannot hash; a
                # step listing alternatives is never anchor-identical (c2 needs H's own concept), so it is read as a tuple
                steps = [{**st, 'concept': tuple(st['concept'])} if type(st['concept']) is list else st for st in query['steps']]
                return real_anchor({**query, 'steps': steps}, conditions, hidden)
            for key, budget in budgets:
                digests = d61.base_digests(base_root, {name: cases for name, _, cases in items}, paths, budget)
                with mock.patch.object(d61, 'anchor_steps', anchor_steps):
                    report[key] = d61.unchanged_of(items, digests, budget)
                total += report[key]['failure_total']
            report['names_in_tables'] = {name: names_in_tables(served.store._wait()) for name, served, _ in census.items}
        finally:
            census.close()
            if templates:
                templates.close()
    named = sum(1 for found in report['names_in_tables'].values() for _ in found)
    report['compiled_query_for_a_plain_request'] = seen
    report['failure_total'] = (total + sum(report['f_shapes'].values()) + len(reading) + named + seen.get('built', 0))
    report['failures'] = {k: report[k]['failures'] for k, _ in budgets}
    report['skips'] = [] if not reduced else ['reduced (defects): the page only, own budget']
    return finish(args, 'unchanged', report, started)


# --- C1, C2 (`census`): the W5 census through the page's translator; page parity; U1 and U2 ---------------------------------------

REFUSAL_BY = {'INVALID_RELATION_POINT': 'store', 'POINT_ON_ANCHOR': 'store', 'INVALID_DURATION': 'store',
              'END_ON_CONDITIONED_STEP': 'store', 'INDEX_END_UNSUPPORTED': 'store', 'NTH_STEP_HAS_NO_END': 'store',
              'RESERVED_CONCEPT_PREFIX': 'store', 'INVALID_RELATION_FIELDS': 'store', 'TIME_MUST_BE_WHOLE_MINUTES': 'server'}
GRID_COLUMNS = ('B', 'RF', 'C', 'G', 'GC', 'CNT', 'PT', 'IX', 'BR')
_COND = 'R:END_ON_CONDITIONED_STEP@condition-on-step'
GRID_CELLS = {'B': ('A', _COND, 'R:NTH_STEP_HAS_NO_END@nth-step'), 'RF': ('A', _COND), 'C': ('A', _COND),
              'G': ('A', 'R:END_ON_CONDITIONED_STEP@gene-step'), 'GC': ('A', 'R:END_ON_CONDITIONED_STEP@gene-step'),
              'CNT': ('A', 'R:END_ON_CONDITIONED_STEP@count-step'), 'PT': ('A',), 'IX': ('A', 'R:INDEX_END_UNSUPPORTED@hidden-step'),
              'BR': ('A', 'NO@non-medicine', 'NO@count-step')}
GRID_ROWS = ('Q23', 'Q24')     # Q23 relation end points, Q24 step duration (plan 2.6): the same cells
TEMPLATES_W5 = ('sequence', 'tree', 'graph', 'frequency')     # `w5_requests.cjs` names them '<t> template with an end point | ...'
DEPENDENCE_ENOUGH = 3      # C1's dependence check: requests shown to differ from their feature-removed twin, per cell, before it stops
COUNT_STEP_REFUSAL = 'count step with an end point'       # the page's own refusal (analyse), by name, in the translator's refusals
SCHEMA_VERSION = '1.2.0'
EXPOSURE = 'valproate'     # a medicine the page cohort records with stopped courses (plan 2.6)


def without_points(query):
    """Q23's feature removed: every point dropped, durations kept."""
    q = copy.deepcopy(query)
    for r in q.get('relations', ()):
        r.pop('from_point', None)
        r.pop('to_point', None)
    return q


def without_durations(query):
    """Q24's feature removed: every duration dropped, points kept."""
    q = copy.deepcopy(query)
    for s in q.get('steps', ()):
        s.pop('duration', None)
    return q


def columns_of(cohort, case, spec):
    out = [w4.column_of(case)]
    if w4.counted(case):
        out.append('CNT')
    if spec.get('index') is not None:
        out.append('IX')
    if cohort.name == 'page':
        out.append('BR')
    return out


def result_view(answer):
    return {r['patient_id']: (r['status'], r.get('certainty'), json.dumps(w4.binding_ids(r.get('binding')), sort_keys=True))
            for r in answer['results']}


def w5_spec(windows, steps, relations=(), conditions=None, index=None, profile=None):
    out = {'query': {'profile': 'trajectory-graph-1.0', 'scope': 'any', 'steps': steps, 'relations': list(relations),
                     'relaxations': [], 'budget': '0'}, 'windows': windows}
    if conditions is not None or profile is not None:
        out['conditions'] = {'profile': profile, 'steps': conditions or {}}
    if index is not None:
        out['index'] = index
    return out


def handmade(base, gene=True):
    """One request per refusal code on each route it applies to (C1's last item; Q23's and Q24's R cells), built on a census case's
    windows: (name, (row, column, verdict) or None, spec, code). `gene=False` leaves out the gene routes (M1's image step reads no
    gene specification)."""
    windows = base['windows']
    gene_cond = {'gene': dict(code('patterns.store_conditions_gene').GENE_SPEC)} if gene else None
    out = []
    for row in GRID_ROWS:
        def feature(steps, read='M'):
            """the end read on step `read`: a relation from its end (Q23), or a duration (Q24)."""
            relations = [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'M', 'min': 0}]
            if row == 'Q23':
                if read == 'M':
                    relations = [{'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0, 'from_point': 'end'}]
                else:
                    relations.append({'id': 'e', 'kind': 'after', 'from': read, 'to': 'A', 'min': 0, 'from_point': 'end'})
            else:
                next(s for s in steps if s['id'] == read)['duration'] = {'min': 0}
            return relations
        for col in ('B', 'RF', 'C'):
            steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}]
            s = w5_spec(windows, steps, feature(steps), {'M': {'unit': 'kg', 'ge': '15'}}, profile=w4.PROFILE_OF[col])
            if col == 'C':
                s['conditions']['exclude_kinds'] = ['mention']
            out.append((f'{row} {col}: a condition on the end-read step', (row, col, _COND), s, 'END_ON_CONDITIONED_STEP'))
        steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}]
        out.append((f'{row} B: an Nth occurrence on the end-read step', (row, 'B', 'R:NTH_STEP_HAS_NO_END@nth-step'),
                    w5_spec(windows, steps, feature(steps), {'M': {'occurrence': {'nth': 2}}}, profile=w4.PROFILE_OF['B']),
                    'NTH_STEP_HAS_NO_END'))
        for col in ('G', 'GC') if gene else ():
            steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}, dict(w4.GENE_STEP)]
            s = w5_spec(windows, steps, feature(steps, read='G'), {'G': gene_cond}, profile=w4.PROFILE_OF[col])
            if col == 'GC':
                s['conditions']['exclude_kinds'] = ['mention']
            out.append((f'{row} {col}: the gene step end-read', (row, col, 'R:END_ON_CONDITIONED_STEP@gene-step'), s,
                        'END_ON_CONDITIONED_STEP'))
        steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}]
        out.append((f'{row} CNT: a count on the end-read step', (row, 'CNT', 'R:END_ON_CONDITIONED_STEP@count-step'),
                    w5_spec(windows, steps, feature(steps), {'M': {'count': {'at_least': 2, 'within': 'window'}}},
                            profile=w4.PROFILE_OF['B']), 'END_ON_CONDITIONED_STEP'))
        steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'H', 'concept': EXPOSURE, 'occurrence': 'first'}]
        if row == 'Q23':
            rel = [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'A', 'min': 0, 'from_point': 'end'}]
        else:
            steps[1]['duration'] = {'min': 0}
            rel = [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'A', 'min': 0}]
        out.append((f'{row} IX: the hidden step end-read', (row, 'IX', 'R:INDEX_END_UNSUPPORTED@hidden-step'),
                    w5_spec(windows, steps, rel, index={'rule': 'index_anchor_v1', 'start': {'step': 'H', 'offset': 0},
                                                         'end': {'step': 'H', 'offset': 525960}}), 'INDEX_END_UNSUPPORTED'))
    two = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': EXPOSURE}]
    out += [
        ('a point neither start nor end', None,
         w5_spec(windows, copy.deepcopy(two), [{'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0, 'from_point': 'middle'}]),
         'INVALID_RELATION_POINT'),
        ('"end" on the anchor START', None,
         w5_spec(windows, copy.deepcopy(two), [{'id': 'r', 'kind': 'after', 'from': 'START', 'to': 'M', 'min': 0, 'from_point': 'end'}]),
         'POINT_ON_ANCHOR'),
        ('a duration with min above max', None,
         w5_spec(windows, [two[0], {**two[1], 'duration': {'min': 2880, 'max': 1440}}], [{'id': 'r', 'kind': 'after', 'from': 'A',
                                                                                             'to': 'M', 'min': 0}]),
         'INVALID_DURATION'),
        ('a duration with no bound', None,
         w5_spec(windows, [two[0], {**two[1], 'duration': {}}], [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'M', 'min': 0}]),
         'INVALID_DURATION'),
        ('a duration in part minutes', None,
         w5_spec(windows, [two[0], {**two[1], 'duration': {'min': 1.5}}], [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'M',
                                                                             'min': 0}]),
         'TIME_MUST_BE_WHOLE_MINUTES'),
        ('a public with-end: concept in a request that reads an end', None,
         w5_spec(windows, [{'id': 'A', 'concept': ENDED_PREFIX_TEXT + 'seizure'}, {'id': 'M', 'concept': EXPOSURE}],
                 [{'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0, 'from_point': 'end'}]),
         'RESERVED_CONCEPT_PREFIX'),
        ('a point on during', None,
         w5_spec(windows, copy.deepcopy(two), [{'id': 'r', 'kind': 'during', 'from': 'A', 'to': 'M', 'from_point': 'end'}]),
         'INVALID_RELATION_FIELDS'),
    ]
    return out


def m1_refusals(windows):
    """M1 (5): one request per new store refusal, {code: (body, code, by)} (the image step posts each and expects 400 with its code
    and `by`; a test runs them in process)."""
    out = {}
    for name, cell, spec, want in handmade({'windows': windows}, gene=False):
        if want in ('INVALID_RELATION_FIELDS', 'TIME_MUST_BE_WHOLE_MINUTES') or want in out:
            continue
        out[want] = (spec, want, REFUSAL_BY[want])
    return out


# C2's planted miss: the page's own matcher reads a stop as a start. The swaps are written against the page's compile once it
# exists (W5's page commit); the preload writes `W5_PLANT_MARKER` when every swap applied, so that a swap no longer matching is
# a crash of the plant (not caught), never a catch by an error.
PAGE_STOP_AS_START_SWAPS = [
    # the page's matcher (app.js, the `after` edge's constraint): a stop on either side read as the step's start
    ["C(ref(e.from, edgePoint(e, 'from') === 'end' ? 'f' : 's'), ref(e.to, edgePoint(e, 'to') === 'end' ? 'f' : 's'),",
     "C(ref(e.from, 's'), ref(e.to, 's'),"],
]
PAGE_STOP_AS_START = r"""
// w5_measure --plant page_stop_as_start: the page's own matcher reads a stop as a start (C2's planted miss).
const fs = require('fs');
const read = fs.readFileSync;
const swaps = SWAPS;
let applied = 0;
fs.readFileSync = function (file, ...rest) {
  const out = read.call(this, file, ...rest);
  if (typeof file === 'string' && file.endsWith('trajectory/app.js') && typeof out === 'string') {
    let text = out;
    for (const [a, b] of swaps) {
      if (!text.includes(a)) throw new Error('page_stop_as_start: app.js no longer holds ' + JSON.stringify(a));
      text = text.split(a).join(b);
    }
    applied += 1;
    if (process.env.W5_PLANT_MARKER) fs.writeFileSync(process.env.W5_PLANT_MARKER, String(applied));
    return text;
  }
  return out;
};
"""


def node_test(node, script, require=None, env=None):
    """(exit code, last line of output) of one of the page's node tests (C2), optionally with a `--require` preload."""
    args = [node] + (['--require', str(require)] if require else []) + [str(ROOT / 'demos/mockups' / script)]
    env = {**os.environ, 'NODE': node, 'PATH': os.pathsep.join([str(Path(sys.executable).parent), os.environ.get('PATH', '')]),
           **(env or {})}
    done = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=env)
    lines = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode, (lines[-1] if lines else '')[:300]


def ended_events(snap):
    """{(patient idx, event id)} of the events with an end (end_lo not null), by the evaluator's SQL (`w4.Snapshot`)."""
    return {(idx, row[0]) for idx, rows in snap.events.items() for row in rows if row[5] is not None}


def concepts_with_ends(snap):
    """The concepts some event with an end carries, and those some event carries (the BR NO@non-medicine reading)."""
    ended, carried = set(), set()
    for (idx, eid), cs in snap.carried.items():
        carried |= cs
    for idx, rows in snap.events.items():
        for row in rows:
            if row[5] is not None:
                ended |= snap.carried.get((idx, row[0]), set())
    return ended, carried


def census_cohort(cohort, st, validator):
    """C1 on one cohort (`st`: the run's tallies), and U1 and U2 on its requests."""
    import d61_measure as d61
    tally, fails, examples, cells, dependence = st['tally'], st['fails'], st['examples'], st['cells'], st['dependence']
    tally['requests sent twice, asked once'] += getattr(cohort, 'duplicates', 0)
    for name, why in cohort.refusals.items():
        tally[f'refused by the page translator, by name ({why})'] += 1
    for name, errors in (cohort.rejected or {}).items():
        tally['refused by the page\'s analyse (never translated)'] += 1
        if name.startswith(COUNT_STEP_REFUSAL) and errors:
            st['count_step_refused_on_the_page'] = True
    snap = cohort.snap
    ended = ended_events(snap)
    with_ends, carried = concepts_with_ends(snap)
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
        hosted = w4.hosted_refusal(spec)
        if hosted:
            tally[f'hosted refusal {hosted}'] += 1
            if w4.hosted_refusal(spec_twin(spec)) != hosted:
                fails['refused by the hosted caps, but its start twin is not (W5 adds no cap)'] += 1
                examples.append([cohort.name, case['name'], 'hosted', hosted])
        want = predicted(spec)
        answer, got = served_safely(cohort, spec, fails, examples, case['name'])
        if got == 'internal':
            continue
        if got != want and want is None and got not in REFUSAL_BY:
            # a refusal W5 does not add: the request's start twin (no W5 key) is refused alike
            _, twin_got = served_safely(cohort, spec_twin(spec), fails, examples, case['name'] + ' (twin)')
            if twin_got == got:
                tally[f'refused as its start twin ({got})'] += 1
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
        ends = ended_of(query)
        for r in answer['results']:        # the restriction, read off the answer: an end-read step binds an event with an end
            ids = w4.binding_ids(r.get('binding'))
            idx = snap.idx.get(r['patient_id'])
            for sid in ends:
                eid = ids.get(sid)
                if eid is not None and (idx, eid) not in ended:
                    fails['an end-read step binds an event with no end'] += 1
                    if len(examples) < 20:
                        examples.append([cohort.name, case['name'], r['patient_id'], sid, eid])
        partial_wanted = cohort.name == 'page' and (' template with an end point' in case['name'] or case['name'].startswith('blank chain'))
        cols = columns_of(cohort, case, spec) + (['PT'] if partial_wanted else [])
        rows = [row for row, has in (('Q23', has_end_point(query)), ('Q24', has_duration(query))) if has]
        for row in rows:
            for col in cols:
                cells[(row, col, 'A')] += 1
            if any(dependence[(row, col)] < DEPENDENCE_ENOUGH for col in cols):
                twin = {**spec, 'query': without_points(query) if row == 'Q23' else without_durations(query)}
                other, other_got = served_safely(cohort, twin, fails, examples, case['name'] + f' ({row} removed)')
                tally[f'{row}: dependence checks asked'] += 1
                if other is not None and result_view(other) != result_view(answer):
                    for col in cols:
                        dependence[(row, col)] += 1
        if cohort.name == 'page':
            for t in TEMPLATES_W5:
                if case['name'].startswith(f'{t} template with an end point'):
                    st['templates'][t].append(case['name'])
            steps = (spec.get('conditions') or {}).get('steps') or {}
            for s in query['steps']:
                if s['id'] not in ends:
                    continue
                if 'count' in (steps.get(s['id']) or {}):
                    tally['page-sent end reads on a count step (BR NO, 0 expected)'] += 1
                concepts = set(flat(s['concept']))
                if concepts & carried and not concepts & with_ends:
                    tally['page-sent end reads on a step no event with an end carries (BR NO@non-medicine, 0 expected)'] += 1
        if partial_wanted:
            flagged, refused = served_safely(cohort, {**spec, 'partial': True}, fails, examples, case['name'] + ' (partial)')
            if refused:
                fails['refused with partial'] += 1
                continue
            st['partials'].append({'name': case['name'], 'partial_stopped': flagged.get('partial_stopped'),
                                   'partial_ms': flagged.get('partial_ms')})
    if not st['handmade_done']:
        for name, cell, spec, want in handmade(cohort.cases[0]):
            try:
                cohort.ts.match(spec)
                got, by = None, None
            except code('store_trajectory').RequestError as error:
                got, by = (error.args[0] if error.args else '?'), error.by
            except Exception as error:
                fails['internal error'] += 1
                examples.append([cohort.name, name, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
                continue
            got = got.split(':')[0] if got else got
            tally[f'hand-made refusals asked ({want})'] += 1
            if got != want or by != REFUSAL_BY[want]:
                fails['a hand-made request is not refused with its code and by'] += 1
                examples.append([cohort.name, name, 'want', want, REFUSAL_BY[want], 'got', got, by])
            elif cell is not None:
                cells[cell] += 1
        st['handmade_done'] = True
    unresolved_cohort(cohort, st['u_tally'], st['u_rows'], fails, examples)


def grid_of(cells, dependence, used, count_step_refused):
    """Every Q23 and Q24 cell: A answered (and shown to depend on its feature), R refused by its hand-made request, NO not sent by
    the page (C2's test_query_surface.cjs holds the page's side; the census counts what the page sent)."""
    grid, unexercised = {}, []
    for row in GRID_ROWS:
        grid[row] = {}
        for col, verdicts in GRID_CELLS.items():
            cell = {}
            for v in verdicts:
                if v == 'A':
                    cell[v] = {'answered': cells[(row, col, 'A')], 'differing_from_the_feature_removed': dependence[(row, col)]}
                    if col == 'BR' and 'page' not in used:
                        continue
                    if not cells[(row, col, 'A')] or not dependence[(row, col)]:
                        unexercised.append(f'{row} {col} A')
                elif v.startswith('R:'):
                    cell[v] = cells[(row, col, v)]
                    if not cell[v]:
                        unexercised.append(f'{row} {col} {v}')
                else:
                    cell[v] = 'the page sends none (test_query_surface.cjs)'
                    if v == 'NO@count-step' and 'page' in used and not count_step_refused:
                        unexercised.append(f'{row} {col} {v}: the page\'s census holds no "{COUNT_STEP_REFUSAL}" refusal')
            grid[row][col] = cell
    return grid, unexercised


def census(args):
    """C1 (plan 5, as v1), U1 and U2 (plan 5 U; their report), and C2's node tests. G1 lives in `scope` only."""
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    if getattr(args, '_reduced', False):
        names = ['page']
    node = node_of(args)
    schema = json.loads((ROOT / 'schemas/served-request.schema.json').read_text())
    validator = code('jsonschema').Draft202012Validator(schema)
    st = {'tally': Counter(), 'fails': Counter(), 'examples': [], 'cells': Counter(), 'dependence': Counter(),
          'templates': defaultdict(list), 'partials': [], 'handmade_done': False, 'count_step_refused_on_the_page': False,
          'u_tally': Counter(), 'u_rows': {}}
    plant = plant_of(args, 'census')
    with planted(plant if plant != 'page_stop_as_start' else None):
        used, _ = extend_while_short(names, [], node, lambda c: census_cohort(c, st, validator), lambda: False)
    fails = st['fails']
    if schema.get('x-api-version') != SCHEMA_VERSION:
        fails[f'the served-request schema is not {SCHEMA_VERSION}'] += 1
    grid, unexercised = grid_of(st['cells'], st['dependence'], used, st['count_step_refused_on_the_page'])
    for t in TEMPLATES_W5:
        if 'page' in used and not st['templates'].get(t):
            fails[f'the {t} template is not answered with an end point'] += 1
    for key in [k for k in st['tally'] if '0 expected' in k]:
        if st['tally'][key]:
            fails[key] += st['tally'][key]
    # C2: page parity, each node test passing; the planted page reading a stop as a start fails parity.
    parity, applied = {}, None
    with tempfile.TemporaryDirectory(prefix='w5-c2-') as tmp:
        preload, env = None, {}
        if plant == 'page_stop_as_start':
            if not PAGE_STOP_AS_START_SWAPS:
                raise SystemExit('page_stop_as_start: its swaps are written against the page\'s compile (after the rebase)')
            preload = Path(tmp) / 'page_stop_as_start.cjs'
            preload.write_text(PAGE_STOP_AS_START.replace('SWAPS', json.dumps(PAGE_STOP_AS_START_SWAPS)))
            env = {'W5_PLANT_MARKER': str(Path(tmp) / 'applied')}
        for script in ('test_store_parity.cjs', 'test_engine_parity.cjs', 'test_query_surface.cjs'):
            rc_, last = node_test(node, script, preload, env)
            parity[script] = {'exit': rc_, 'last_line': last}
            if rc_ != 0:
                fails[f'C2: {script} fails'] += 1
        if preload is not None:
            applied = (Path(tmp) / 'applied').is_file()
            if not applied:
                raise SystemExit('page_stop_as_start: the preload never applied its swaps (no app.js read): not a planted run')
    u = unresolved_section(st['u_tally'], st['u_rows'], fails)
    floors_short = list(u.pop('floors_short'))
    report = {'cohorts': used, 'tally': dict(sorted(st['tally'].items())), 'grid': grid, 'grid_unexercised': unexercised,
              'templates_answered_with_an_end_point': {t: sorted(st['templates'].get(t, [])) for t in TEMPLATES_W5},
              'partials': {'asked': len(st['partials']), 'stopped': sum(1 for p in st['partials'] if p['partial_stopped']),
                           'partial_ms_max': max((p['partial_ms'] or 0 for p in st['partials']), default=0)},
              'c2_parity': parity, 'page_plant_applied': applied,
              'unresolved': {'tally': dict(sorted(st['u_tally'].items())), **u},
              'floors_short': floors_short, 'failures': dict(fails),
              'failure_total': sum(fails.values()) + len(unexercised), 'examples': st['examples'][:20],
              'skips': ['requests above the hosted caps (U1, U2)', 'G1 (in `scope`)']}
    return finish(args, 'census', report, started)


# --- L1, L2 and M1's in-process side (`speed`): under the bench lock (the caller's), refused when the machine is loaded ----------

SPEED_ORDER = ('base', 'branch', 'branch', 'base')
SPEED_WARMUP = 1
L2_CLASSES = ('plain end point', 'duration', 'while taking via ends', 'first/last end-read', 'index window', 'partial: true')
# {class: k_g}: 1.5 x the largest development ratio in the class (plan 5 L2), frozen. The STOP 5 values (w5-core's stop5_l2.json, 24
# hand-made requests in whole ms) were withdrawn (review-rules 2); the coordinator re-ruled K_G on 2026-12-24 from this tool's own L2
# entries timed with perf_counter (speed-b2.json, result_sha256 7cbadc7b...; the module docstring records it in full).
K_G = {'plain end point': 1.74, 'duration': 1.675, 'while taking via ends': 1.567, 'first/last end-read': 1.70,
       'index window': 2.325, 'partial: true': 2.103}
K_G_FACTOR = 1.5
K_G_ASK_ABOVE = 5      # a k_g above 5 goes to the coordinator before the freeze
HOSTED_W5 = tuple(f'hosted: {n} | stated findings' for n in ('sequence after it stops', 'tree with a duration', 'graph with an end point',
                                                              'switch between two medicines'))    # `w5_rule_requests.cjs --set hosted`
GRAPH_END = HOSTED_W5[2]       # also asked with `partial: true` (M1 (3), L2's partial class)


def class_of(entry):
    """An L2 request's one class (plan 5 L2), by precedence: partial, index window, first/last end-read, while taking via ends,
    duration, plain end point."""
    q = entry['spec']['query']
    if entry.get('partial'):
        return 'partial: true'
    if entry['spec'].get('index') is not None:
        return 'index window'
    if ordered_ended(q):
        return 'first/last end-read'
    if while_taking_pairs(q):
        return 'while taking via ends'
    if has_duration(q):
        return 'duration'
    return 'plain end point'


L2_POINT_PER_CLASS = 12     # L2's sample of the point set (no index block) per class, by the digest of the name (review-rules 2)


def l2_entries(node):
    """L2's requests: every C1 request (page cohort) inside the hosted caps and predicted answered, the hosted shapes, the slow set,
    and a fixed sample of the point set (no index block, a window every page patient is followed to) of L2_POINT_PER_CLASS per class,
    so that the plain end point, duration and while-taking classes have real members (review-rules 2); with `partial: true`, Graph
    with an end point and each template with an end point. A request the store refuses with the same code as its start twin is left
    out and reported by name (S2's and C1's reading of a refusal W5 does not add, review-rules 1): served once on the page cohort
    here, before any timing. ([{name, spec, partial}] at 1,000, [above the hosted caps], {name: refusal code})."""
    import d61_measure as d61
    cases, sample = [], []
    for which in ('census', 'hosted', 'slow'):
        cases += [c for c in requests_of(page_cohort(), node, which)['cases'] if not c.get('probe')]
    by_class = defaultdict(list)
    for c in requests_of(page_cohort(), node, 'point')['cases']:
        by_class[class_of({'spec': d61.spec_of(c), 'partial': False})].append(c)
    for g, members in sorted(by_class.items()):
        members.sort(key=lambda c: hashlib.sha256(c['name'].encode()).hexdigest())
        sample += members[:L2_POINT_PER_CLASS]
    out, above = [], []
    for c in cases + sample:
        spec = d61.clamp_budget(d61.spec_of(c), HOSTED_SEARCH_BUDGET)
        if w4.hosted_refusal(spec):
            above.append(c['name'])
            continue
        if predicted(spec) is not None:
            continue
        out.append({'name': c['name'], 'spec': spec, 'partial': False})
        if c['name'] == GRAPH_END or c['name'].startswith(tuple(f'{t} template with an end point' for t in TEMPLATES_W5)):
            out.append({'name': c['name'] + ' | partial', 'spec': spec, 'partial': True})
    alike = {}
    with tempfile.TemporaryDirectory(prefix='w5-l2-') as tmp:
        [cohort] = load_cohorts(['page'], node, tmp, sets=('hosted',))
        try:
            kept = []
            for e in out:
                spec = {**e['spec'], **({'partial': True} if e['partial'] else {})}
                answer, got = cohort.served(spec)
                if answer is None:
                    _, twin_got = cohort.served({**spec_twin(e['spec']), **({'partial': True} if e['partial'] else {})})
                    if twin_got == got:
                        alike[e['name']] = got
                        continue
                kept.append(e)
        finally:
            cohort.close()
    return kept, above, alike


def _timed(answer, wall_ms):
    """A timing: [main elapsed_ms, the timed value, partial_ms]. The timed value is the call's own wall time in ms, perf_counter around
    `store.match` to 1 microsecond (the coordinator's ruling: the server's whole-millisecond elapsed_ms must not decide L2 (b)'s
    ratio); for a partial request it holds the main match and the partial pass together (plan 5 L2's class: elapsed + partial_ms).
    (a) still reads the main elapsed_ms."""
    if answer is None:
        return None
    return [answer['elapsed_ms'], round(wall_ms, 3), answer.get('partial_ms')]


def _speed(inp, out):
    """A child of `speed`: one fresh process over the page cohort, importing the code at `root` (its path first, asserted). `l1`:
    each census and W4 alternatives request, warm, at its own budget and at 1,000, with `partial`, `repeats` times; `twins`: each L2
    request's start twin (no W5 key, so both trees answer it) at 1,000, `repeats` times; with `l2` (the branch only): each L2 request
    and its twin interleaved, `repeats` times (`plant` in force, if any), then M1's in-process digests of the hosted shapes."""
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
        started = time.perf_counter()
        answer = call(spec)
        return _timed(answer, (time.perf_counter() - started) * 1000)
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
        if GRAPH_END in by_name:
            flagged = call({**by_name[GRAPH_END]['spec'], 'partial': True})
            digests[GRAPH_END + ' | partial'] = None if flagged is None else {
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


def _median(values, k):
    import d61_measure as d61
    timed = [v[k] for v in values or [] if v is not None]
    return d61.median(timed) if timed else None


def twin_yardstick(sides):
    """{L2 request: {'base': median, 'branch': median, 'min': min of the two}} of its twin's timed value, each side's ABBA processes
    pooled (plan 5 L2 (b): a slower branch cannot raise its own bar)."""
    pooled = {'base': defaultdict(list), 'branch': defaultdict(list)}
    for side, result in sides:
        for name, times in (result.get('twins') or {}).items():
            pooled[side][name] += times
    out = {}
    for name in set(pooled['base']) | set(pooled['branch']):
        b, r = _median(pooled['base'].get(name), 1), _median(pooled['branch'].get(name), 1)
        timed = [v for v in (b, r) if v is not None]
        out[name] = {'base': b, 'branch': r, 'min': min(timed) if timed else None}
    return out


def l2_of(entries, extra, yardstick, k_g=None):
    """L2 per request: (a) the median main elapsed_ms at most 190 ms; (b) the median timed value (the call's wall time, sub-millisecond)
    at most k_g x its twin's
    min(merge base, branch) median, k_g by the request's class (`K_G`; without it, (b) is reported, not barred, with each class's
    proposed k_g = 1.5 x its largest ratio). A refused request (untimed) fails, unless its start twin is refused alike on both trees
    (a refusal W5 does not add, as S2 and C1 read it: listed, not barred; STOP 7 found 40, the page's "diary rises x1" and narrowing
    value sweeps). Empty classes are reported as empty."""
    rows, by_class, alike = {}, {g: [] for g in L2_CLASSES}, []
    for e in entries:
        name = e['name']
        values = extra['l2'].get(name)
        med_main, med = _median(values, 0), _median(values, 1)
        y = yardstick.get(name) or {}
        if med is None and y.get('min') is None:      # refused, and its start twin refused alike on both trees: not W5's refusal
            alike.append(name)
            continue
        ratio = round(med / y['min'], 3) if med is not None and y.get('min') else None
        g = class_of(e)
        row = {'class': g, 'median_ms': med_main, 'timed_median_ms': med, 'p95_ms': w4.percentile([v[0] for v in values or [] if v], 0.95),
               'twin_min_median_ms': y.get('min'), 'twin_base_median_ms': y.get('base'), 'twin_branch_median_ms': y.get('branch'),
               'ratio_to_twin': ratio}
        if e['partial']:
            partials = [v[2] for v in values or [] if v is not None and len(v) > 2 and v[2] is not None]
            row['partial_ms_median'] = (_median([[0, p] for p in partials], 1) if partials else
                                        round(med - med_main, 2) if med is not None and med_main is not None else None)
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
    over_a = [[n, r['median_ms']] for n, r in rows.items() if not r['a_passes']]
    over_b = [[n, r['ratio_to_twin'], r['k_g']] for n, r in rows.items() if not r['b_passes']]
    classes = {g: {'requests': len(names), 'empty': not names,
                   'largest_ratio': max((rows[n]['ratio_to_twin'] for n in names if rows[n]['ratio_to_twin'] is not None), default=None),
                   'proposed_k_g': proposed[g], 'k_g': (k_g or {}).get(g),
                   'proposed_above_5': proposed[g] is not None and proposed[g] > K_G_ASK_ABOVE} for g, names in by_class.items()}
    return {'requests': len(rows), 'bar_ms': L2_BAR_MS, 'k_g_frozen': k_g is not None, 'classes': classes,
            'over_190_ms': over_a, 'over_k_g_times_twin': over_b if k_g is not None else [],
            'over_proposed_k_g (not barred)': over_b if k_g is None else [],
            'refused_untimed': sorted(n for n, r in rows.items() if r['median_ms'] is None),
            'refused_as_their_start_twin (not barred)': sorted(alike), 'rows': rows}


def l2_bars(l2):
    return {'L2_a_median_at_most_190_ms': not l2['over_190_ms'],
            'L2_b_median_at_most_k_g_times_twin': (not l2['over_k_g_times_twin']) if l2['k_g_frozen'] else None,
            'L2_every_request_timed': not l2['refused_untimed']}


def plant_demonstration(plain, slowed, k_g=None):
    """Plan 5 L2: a class counts as caught only if some member passes unplanted and fails planted, by (a) or (b) (without a frozen
    `K_G`, (b) at the unplanted run's proposed k_g); the plant is caught iff every non-empty class is caught."""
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


def plant_caught(shown):
    statuses = [g['status'] for g in shown.values() if g['status'] != 'empty']
    return bool(statuses) and all(st == 'caught' for st in statuses)


def l1_of(sides):
    keys = set.intersection(*[set(r['l1']) for _, r in sides])
    sums = {label: {'elapsed_ms': 0, 'partial_ms': 0} for label in ('base', 'branch')}
    for label, r in sides:
        for k in keys:
            for elapsed, partial in r['l1'][k]:
                sums[label]['elapsed_ms'] += elapsed
                sums[label]['partial_ms'] += partial or 0
    return {'requests_by_budget': len(keys), 'summed': sums,
            'elapsed_ratio': round(sums['branch']['elapsed_ms'] / sums['base']['elapsed_ms'], 4) if sums['base']['elapsed_ms'] else None,
            'partial_ratio': round(sums['branch']['partial_ms'] / sums['base']['partial_ms'], 4) if sums['base']['partial_ms'] else None,
            'only_one_side': sorted(set.union(*[set(r['l1']) for _, r in sides]) - keys)[:20]}


def speed(args, child=None, load=None):
    """L1 (ABBA by process: merge base, branch, branch, merge base; the census's and W4's alternatives census's requests, and every L2
    request's start twin), then L2 and M1's in-process digests in a fifth process on the branch. Under the bench lock (the caller's).
    Refused (exit 3, SPEED_LOAD_TOO_HIGH, no report) when the one-minute load is above 3.0 before any process. A ruled run needs
    `K_G` frozen. With `--plant end_path_slowed`: each side's twins (the yardstick), then the L2 process twice on the branch,
    unplanted and planted, and the demonstration per class. `child` and `load` are for tests."""
    import d61_measure as d61
    import e3d_measure as e3d
    started = time.perf_counter()
    if args.ruled and K_G is None and not getattr(args, '_nowrite', False):
        raise SystemExit('speed: K_G is not frozen (STOP 5 fixes it, the freeze record holds it): no ruled run without it')
    child = child or speed_child
    load = load or (lambda: os.getloadavg()[0])
    node = node_of(args)
    plant = plant_of(args, 'speed')
    l1_cases = e3d.requests_of(e3d.SERVED, node, 'census')['cases'] + w4.alternatives_requests(page_cohort(), node, 'census')['cases']
    entries, above, alike = l2_entries(node)
    hosted = [n for n in HOSTED_W5 if any(e['name'] == n for e in entries)]
    payload = {'cohort': str(page_cohort()), 'l1': l1_cases, 'warmup': SPEED_WARMUP, 'repeats': args.repeats, 'twins': entries}
    l2_payload = {**payload, 'l1': [], 'twins': [], 'l2': entries, 'hosted': hosted}
    order = ['base-twins', 'branch-twins', 'branch-l2', 'branch-l2-planted'] if plant else [*SPEED_ORDER, 'branch-l2']
    loads, sides, extras = [], [], {}
    with contextlib.ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix='w5-speed-'))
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
        report = {'base': base, 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats, 'yardstick': yardstick,
                  'unplanted': {'bars': l2_bars(plain), 'classes': plain['classes']},
                  'planted': {'bars': l2_bars(slowed), 'classes': slowed['classes']}, 'demonstration': shown,
                  'medians': {n: {'unplanted': r['timed_median_ms'], 'planted': slowed['rows'][n]['timed_median_ms'],
                                  'class': r['class']} for n, r in plain['rows'].items()}}
        report['requests_refused_as_their_start_twin'] = alike
        report['caught_on_every_class_with_members'] = plant_caught(shown)
        report['failure_total'] = sum(1 for g in shown.values() if g['status'] == 'caught')
        return finish(args, 'speed', report, started)
    l1 = l1_of(sides)
    l2 = l2_of(entries, extra, yardstick, K_G)
    l2['requests_above_the_hosted_caps'] = above
    l2['requests_refused_as_their_start_twin'] = alike
    bars = {'L1_elapsed_ratio_at_most_1.05': l1['elapsed_ratio'] is not None and l1['elapsed_ratio'] <= L1_BAR,
            'L1_partial_ratio_at_most_1.05': l1['partial_ratio'] is None or l1['partial_ratio'] <= L1_BAR, **l2_bars(l2)}
    report = {'base': base, 'order': list(SPEED_ORDER), 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats,
              'search_budgets': ['own', HOSTED_SEARCH_BUDGET],
              'memory_tables': {f'{i + 1}-{label}': r.get('status_memory_tables') for i, (label, r) in enumerate(sides)},
              'l1': l1, 'l2': l2, 'bars': bars,
              'hosted_digests': {'search_budget': HOSTED_SEARCH_BUDGET, 'function': 'w4_measure.answer_digest',
                                 'partial_function': 'd61_measure.partial_digest', 'shapes': extra['hosted_digests']},
              'processes': [{'label': label, 'l1': r['l1']} for label, r in sides]}
    report['failure_total'] = sum(1 for ok in bars.values() if ok is False)
    missing = [n for n in HOSTED_W5 if not (extra['hosted_digests'].get(n))]
    report['hosted_shapes_unanswered'] = missing
    report['failure_total'] += len(missing)
    es_tables = len(es().TABLES)
    bad_tables = [k for k, v in report['memory_tables'].items() if 'branch' in k and v != es_tables]
    report['memory_tables_branch_not_all_tables'] = bad_tables
    report['failure_total'] += len(bad_tables)
    return finish(args, 'speed', report, started)


# --- B2 (`regenerate`): W4's reruns (groups A, C-H) and group W, under W5's VOLATILE; `dev_run` and `volatile_diff` ---------------

PY = w4.PY


def _w4_ruled():
    """W4's ruled inputs, from W4's tool (no number or label of W4's written here)."""
    seeds = f'{w4.RULED_SEEDS[0]}-{w4.RULED_SEEDS[-1]}'
    extension = f'{w4.RULED_EXTENSION[0]}-{w4.RULED_EXTENSION[-1]}'
    return seeds, extension, w4.RULED_LABEL


def _group_w():
    """Group W (plan 3.2): W4's seven reproducible reports by W4's own tool with W4's job argv exactly (`w4-job.sh`)."""
    seeds, extension, label = _w4_ruled()
    T = 'tools/w4_measure.py'
    cohorts = ['--cohorts', f'page,{seeds}']
    argv = {'reference': ['reference', '--ruled', '--label', label, '--cases', '20000'],
            'served': ['served', '--ruled', *cohorts, '--extension', extension],
            'coverage': ['coverage', '--ruled', *cohorts, '--extension', extension],
            'metamorphic': ['metamorphic', '--ruled', *cohorts],
            'differential': ['differential', '--ruled', *cohorts, '--extension', extension],
            'worlds': ['worlds', '--ruled', '--label', label, '--cases', '12000'],
            'unchanged': ['unchanged', '--ruled', *cohorts]}
    return {f'w4-{k}': ('W', PY, [T, *v, '--node', '{node}'], w4.REPORTS[k]) for k, v in argv.items()}


GROUP_W = _group_w()
GROUPS = 'ACDEGHW'


def _expected_exit():
    """Plan 3.2 (finding 7): exit 1 for e0c-defects (by design), e1b-extraction and e1b2-extraction; a test pins it against W4's
    regeneration rows (every row with `results_equal` true: its `exit_code`)."""
    import d61_measure as d61
    return {**d61.EXPECTED_EXIT, 'e1b-extraction': 1, 'e1b2-extraction': 1}


def _frozen():
    """The reports a W5 rerun must leave byte-identical: D61's frozen, W4's three, and the four W4 freezes (plan 3.3)."""
    import d61_measure as d61
    four = getattr(d61, 'FROZEN_W5', None) or tuple(f'verification/w4-{k}-report.json' for k in ('speed', 'defects', 'census',
                                                                                                    'regeneration'))
    return tuple(dict.fromkeys((*d61.FROZEN, *w4.FREEZES_W4, *four)))


def _w5_volatile():
    """W5's VOLATILE (plan 4): W4's (`w4_measure.W4_VOLATILE`, unchanged), plus group W's `/seconds` and w4-unchanged's `/base` (the
    merge base and its worktree path). Group W's timing keys (`artifacts`, `seconds`, `result_sha256`) are D61's TIMING_KEYS."""
    out = {name: list(paths) for name, paths in w4.W4_VOLATILE.items()}
    for name in GROUP_W:
        out.setdefault(name, []).append(('/seconds', 'wall time'))
    out['w4-unchanged'].append(('/base', 'the merge base the run was made against (41eb70b on W5\'s branch) and its worktree path'))
    return out


W5_VOLATILE = _w5_volatile()


def classify(name, path):
    """Why a differing leaf may differ, by W5's table: W5's additions, then W4's classes (`w4_measure.classify`)."""
    for pattern, reason in W5_VOLATILE.get(name, ()):
        if w4.matches(pattern, path):
            return 'volatile', reason
    return w4.classify(name, path)


def w5_regeneration_equal(old, new, name):
    """B2 for one report: W4's comparison (`w4_measure.w4_regeneration_equal`) for groups A and C-H (W5's VOLATILE is W4's there);
    for group W, every differing leaf classed by W5's table."""
    if name not in GROUP_W:
        return w4.w4_regeneration_equal(old, new, name)
    diff = [p for p in w4.leaves(old, new) if classify(name, p)[0] == 'not in the table']
    return not diff, diff, {}


def reruns(groups):
    out = w4.reruns([g for g in groups if g != 'W'])
    if 'W' in groups:
        out.update(GROUP_W)
    return out


def regenerate(args):
    """B2: each report of the groups asked regenerated by its own tool into its own path and compared with the merge base's copy
    under W5's VOLATILE, with the expected exit codes; group B's `ruled_w5` record folded in under `/d61_reports`; the frozen reports
    checked unchanged. Under the bench lock. The coordinator's rerun only (--ruled), never the implementer's."""
    import d61_measure as d61
    started = time.perf_counter()
    if not args.ruled:
        raise SystemExit('regenerate writes the reports under verification/: pass --ruled (the coordinator\'s rerun only)')
    groups = [g.strip() for g in args.group.split(',')]
    if not set(groups) <= set(GROUPS):
        raise SystemExit(f'regenerate: unknown group in {args.group} (A, C, D, E, G, H, W)')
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
            raise SystemExit('regenerate: --mimic-input is the copy\'s icu/ folder (W4\'s rerun of group G exited 2 on its parent)')
        problems = w4.pin_problems(args.mimic_input)
        if problems:
            raise SystemExit(f'regenerate: the demo copy does not match the pin: {problems}')
    expected = _expected_exit()
    out = {}
    with tempfile.TemporaryDirectory(prefix='w5-regenerate-') as tmp:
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
            equal, diff, memory = (False, ['no report'], {}) if old is None or new is None else w5_regeneration_equal(old, new, name)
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
              'volatile': {name: [list(x) for x in paths] for name, paths in W5_VOLATILE.items()},
              'memory_reported_paths': {k: list(v) for k, v in w4.MEMORY_REPORTED.items()}}
    failures = sum(1 for v in out.values() if not v['met']) + sum(1 for ok in frozen.values() if not ok)
    if args.d61_record:
        record = json.loads(Path(args.d61_record).read_text())
        report['d61_reports'] = record
        failures += 1 if record.get('failure_total') or record.get('ruled_exit_code') else 0
    report['failure_total'] = failures
    return finish(args, 'regeneration', report, started)


def _dev_commands():
    """The development inputs of each producer (plan 4's development diff): W4's (`w4_measure.DEV_COMMANDS`, groups A, C-E, H), and
    group W's on W4's development seeds and label."""
    out = dict(w4.DEV_COMMANDS)
    T, dev = 'tools/w4_measure.py', ['--cohorts', f'page,{w4.DEV}']
    for k, argv in {'reference': ['reference', '--label', w4.DEV_LABEL, '--cases', '2000'],
                    'served': ['served', *dev], 'coverage': ['coverage', *dev], 'metamorphic': ['metamorphic', *dev],
                    'differential': ['differential', *dev, '--per-route', '10'],
                    'worlds': ['worlds', '--label', w4.DEV_LABEL, '--cases', '1000'],
                    'unchanged': ['unchanged', '--cohorts', 'page']}.items():
        out[f'w4-{k}'] = ('W', PY, [T, *argv, '--node', '{node}', '--output', '{path}'], {})
    return out


DEV_COMMANDS = _dev_commands()


def dev_run(args):
    """The development diff's runs (plan 4): each producer of the groups asked with its development inputs (`DEV_COMMANDS`), run from
    the code at `--code-root` (the merge base's worktree or this tree) into `--out-dir` (never under verification/), one report per
    name and `runs.json`. Under the bench lock (the caller's)."""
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
        fields = {'path': str(target), 'work': str(out_dir / f'work-{name}'), 'mimic': '', 'lexicons': str(Path.home() / 'ptm-local/lexicons'),
                  'saved': ''}
        code_, seconds = w4.run_command(tool, argv, env, Path(args.code_root).resolve(), node, fields)
        runs[name] = {'exit_code': code_, 'seconds': seconds, 'written': target.is_file()}
        log.write_text(json.dumps(runs, indent=1))
        print(f'{name}: exit {code_}, {seconds} s, written {target.is_file()}', file=sys.stderr, flush=True)
    return 0


def volatile_diff(args):
    """Every leaf that differs between two runs of a producer (`a`, `b`: two reports, or two `dev_run` directories), each classed by
    W5's table (`classify`); a leaf `not in the table` is a finding for the coordinator before the rules freeze."""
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
    """G1: `d61_measure.scope_w5_of` over the paths changed against the merge base (G1 lives here only, plan 5 G)."""
    import d61_measure as d61
    started = time.perf_counter()
    if not hasattr(d61, 'scope_w5_of'):
        raise SystemExit('scope: d61_measure has no scope_w5_of (W5\'s d61 commit)')
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'scope: {why}')
    report = {'profile': 'w5-scope-1.0', 'base': base, **d61.scope_w5_of(d61.changed_paths(base)),
              'seconds': round(time.perf_counter() - started)}
    write(args.output, report)
    return report


# --- the planted misses (`defects`): each paired, its rule unplanted and planted on the same reduced input, in one run -------------

def reduced_args(args, rule, label, names):
    """Plan 5.D's reduced input of each rule: S1 60,000 cases (review-rules 6: `coupled_ignores_ended`, S1's alone, at the ruled size); S4 2,000; S2, S2b, S3, U1 and U2 the page and the first three seeds;
    S5, C1/C2 and B1 the page (B1 at its own budget); S6 the seeds only, 120 per route (review-rules R1: `witness_family_unnamed` was caught by 2-3 cases at 20, 7 at 60); U3 200 per cell; L2 3 repeats."""
    seeds = [n for n in names if n != 'page'][:3]
    cohorts = {'served': ['page', *seeds], 'pruning': ['page', *seeds], 'coverage': ['page', *seeds], 'unresolved': ['page', *seeds],
               'metamorphic': ['page'], 'census': ['page'], 'unchanged': ['page'], 'differential': seeds or ['page']}.get(rule, names)
    return argparse.Namespace(**{
        'node': getattr(args, 'node', None), 'ruled': args.ruled, 'any_rule': False, 'output': None, '_nowrite': True,
        '_reduced': True, 'label': label, 'cases': {'reference': 60000, 'worlds': 2000, 'metamorphic': 500}.get(rule, args.cases),
        'cohorts': ','.join(map(str, cohorts)), 'extension': None, 'base': getattr(args, 'base', None),
        'per_route': getattr(args, 'per_route', None) or 120, 'per': STRESS_PER, 'repeats': 3, 'partial_cases': None})


def defects(args):
    """Every planted miss (`PLANTS`, or `--only`) under each rule that runs it, paired (plan 5 "Common"): each rule once unplanted on
    its reduced input, then each plant planted on the same input, in this one run. A rule catches a plant iff it passes unplanted
    (failure_total 0) and fails planted (speed: the demonstration per class; stress: some cell failing at the unplanted counts'
    bars). A plant is caught iff every rule that must catch it does. S1, S4, S5's (iv) and U3 draw from `--label`."""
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
    rules = list(dict.fromkeys(r for p in only for r in PLANTS[p][1] if r != 'speed'))
    for rule in rules:
        report, seconds = run(rule, None)
        plain[rule] = {'failure_total': report.get('failure_total'), 'error': report.get('error'), 'seconds': seconds,
                       'failures': report.get('failures') or report.get('failing_cells'), '_report': report}
        print(f'defects: {rule} unplanted: failure_total {report.get("failure_total")}', file=sys.stderr, flush=True)
    for plant in only:
        table[plant] = {}
        for rule in PLANTS[plant][1]:
            if rule == 'speed':        # the speed rule pairs within itself (its unplanted and planted L2 processes)
                report, seconds = run(rule, plant)
                caught = bool(report.get('caught_on_every_class_with_members'))
                table[plant][rule] = {'caught': caught, 'seconds': seconds, 'error': report.get('error'),
                                      'demonstration': report.get('demonstration')}
            else:
                extra = None
                if rule == 'stress' and 'cells' in plain[rule]['_report']:
                    extra = {'_dev_counts': {k: v['budget_unresolved'] for k, v in plain[rule]['_report']['cells'].items()}}
                report, seconds = run(rule, plant, extra)
                passes_unplanted = plain[rule]['error'] is None and plain[rule]['failure_total'] == 0
                fails_planted = report.get('error') is None and bool(report.get('failure_total'))
                table[plant][rule] = {'caught': passes_unplanted and fails_planted, 'passes_unplanted': passes_unplanted,
                                      'failure_total': report.get('failure_total'), 'seconds': seconds, 'error': report.get('error'),
                                      'failures': report.get('failures') or report.get('failing_cells') or report.get('failing_cases')}
            print(f'defects: {plant} under {rule}: caught {table[plant][rule]["caught"]}', file=sys.stderr, flush=True)
        must = PLANTS[plant][2]
        if not all(table[plant].get(r, {}).get('caught') for r in must):
            missed.append([plant, [r for r in must if not table[plant].get(r, {}).get('caught')]])
    report = {'label': label, 'cohorts': [str(n) for n in names],
              'plants': {p: {'what': PLANTS[p][0], 'rules': list(PLANTS[p][1]), 'must_catch': list(PLANTS[p][2])} for p in only},
              'unplanted': {r: {k: v for k, v in row.items() if k != '_report'} for r, row in plain.items()},
              'table': table, 'missed': missed, 'failure_total': len(missed)}
    return finish(args, 'defects', report, started)


# --- command line ------------------------------------------------------------------------------------------------------------

def exit_code(report):
    if isinstance(report, int):
        return report
    return 1 if report.get('failure_total') or report.get('floors_short') else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)

    def common(c, cohorts=False, label=False, plant=True):
        c.add_argument('--output')
        c.add_argument('--node')
        c.add_argument('--ruled', action='store_true')
        if plant:
            c.add_argument('--plant', choices=sorted(PLANTS))
            c.add_argument('--any-rule', dest='any_rule', action='store_true', help='run a plant under a rule not listed for it')
        if cohorts:
            c.add_argument('--cohorts', default=DEV_COHORTS, help='for example page,4601,5201-5203 (ruled: page,8001-8030)')
            c.add_argument('--extension', help='seeds taken in order while a floor is unmet (ruled: 8031-8060)')
        if label:
            c.add_argument('--label', default=DEV_LABEL, help=f'ruled: {RULED_LABEL}')
            c.add_argument('--cases', type=int)
        return c
    c = common(sub.add_parser('reference'), label=True)
    for name in ('served', 'pruning', 'coverage', 'unresolved', 'census'):
        common(sub.add_parser(name), cohorts=True)
    common(sub.add_parser('metamorphic'), cohorts=True, label=True)
    c = common(sub.add_parser('differential'), cohorts=True)
    c.add_argument('--per-route', dest='per_route', type=int, help='drawn requests per route and cohort (default 40)')
    c = common(sub.add_parser('worlds'), label=True)
    c.add_argument('--partial-cases', dest='partial_cases', type=int, help='cases whose partial claims are checked')
    c = common(sub.add_parser('stress'), label=True)
    c.set_defaults(label=None)          # stress: w5-stress-dev (ruled: w5-stress-rule)
    c.add_argument('--per', type=int, help=f'patients per cell (default {STRESS_PER})')
    c = common(sub.add_parser('unchanged'), cohorts=True)
    c.add_argument('--base', help='a checkout of the merge base (default: a temporary worktree of the merge base)')
    c = common(sub.add_parser('speed'))
    c.add_argument('--repeats', type=int, default=8)
    c.add_argument('--base', help='a checkout of the merge base (default: a temporary worktree)')
    common(sub.add_parser('scope'), plant=False)
    c = common(sub.add_parser('defects'), cohorts=True, label=True, plant=False)
    c.set_defaults(label=None)          # defects: w5-dev (ruled: w5-defects-rule)
    c.add_argument('--only', help='a comma-separated subset of the plants')
    c.add_argument('--base', help='unchanged and speed: a checkout of the merge base (default: a temporary worktree)')
    c.add_argument('--per-route', dest='per_route', type=int, help='differential: drawn requests per route and cohort')
    c = common(sub.add_parser('regenerate'), plant=False)
    c.add_argument('--group', required=True, help='A, C, D, E, G, H or W, or several: A,C,D')
    c.add_argument('--only', help='a comma-separated subset of the reports')
    c.add_argument('--d61-record', dest='d61_record', help='ruled_w5\'s comparison (group B), folded in under /d61_reports')
    c.add_argument('--mimic-input', dest='mimic_input', help='group G: the local copy\'s icu/ folder of the pinned open-access demo')
    c = sub.add_parser('dev_run')
    c.add_argument('--code-root', dest='code_root', required=True, help='the merge base\'s worktree, or this tree')
    c.add_argument('--out-dir', dest='out_dir', required=True, help='where the development reports go (never verification/)')
    c.add_argument('--group', required=True, help='A, C, D, E, H or W, or several: A,C,D (G: the coordinator runs it)')
    c.add_argument('--only', help='a comma-separated subset of the reports')
    c.add_argument('--node')
    c = sub.add_parser('volatile_diff')
    c.add_argument('--name', help='with two reports: the report name (selects W5\'s VOLATILE for it)')
    c.add_argument('a', help='a report, or a dev_run directory')
    c.add_argument('b', help='a report, or a dev_run directory')
    c.add_argument('--output')
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '_speed':
        return _speed(argv[1], argv[2])
    args = parser().parse_args(argv)
    result = COMMANDS[args.command](args)
    if isinstance(result, dict):
        summary = {k: v for k, v in result.items() if k not in ('examples', 'artifacts', 'processes', 'cases', 'cells', 'requests')}
        print(json.dumps(summary, indent=1, default=str)[:6000], file=sys.stderr)
    return exit_code(result)


COMMANDS = {name: globals()[name] for name in ('reference', 'served', 'pruning', 'coverage', 'worlds', 'metamorphic', 'differential',
                                               'unresolved', 'stress', 'unchanged', 'census', 'speed', 'regenerate', 'dev_run',
                                               'volatile_diff', 'scope', 'defects')}


if __name__ == '__main__':
    sys.exit(main())
