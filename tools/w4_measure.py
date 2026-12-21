#!/usr/bin/env python3
"""W4: "A or B" within a step, measured. The rule tool of plan section 10 (P7), and the reruns of section 3.

    reference     S1, B3: the engine against the exhaustive reference over the union (and the facade against it)
    served        S2: the served answer against the engine over the reduction, on the routes without derived steps
    coverage      S3: coverage and excluded records over the union, by the evaluator's own SQL
    worlds        S4: every world of small generated cases (D52d's and D61's tiny anchored harness, with alternatives)
    metamorphic   S5: monotonicity, permutation, and a list with a descendant, on the alternatives census
    differential  S6: the alternatives request on S against the same request with a fresh parent U on S' (the derived routes)
    unchanged     B1: every census and template answer against the merge base (D61's rule 1 with W4's amended digest)
    census        C1: the alternatives census through the page's translator, the refusals, the Q22 cells; C2's suites; G1
    speed         L1-L3: ABBA by process against the merge base; the alternatives requests per request; I2's shape;
                  and the in-process digests the image check (M1) compares with
    scope         G1: `d61_measure.scope_w4`
    defects       every planted miss (`--plant NAME`) under the rule that must catch it
    regenerate    B2: the reruns of groups A and C-H (plan 3.1), compared under W4's VOLATILE, with group B's record folded in
    volatile_diff the development VOLATILE diff (plan 3.3): every leaf that differs between two runs of a producer

Independence (plan 10): the evaluators never call the code they check. S2's and S3's loaders read the snapshot with their own SQL
and the request's own concept lists (never `_step_concepts`, `_load_events`, `_prune` or `_comparability`); S1's reference is
`trajectory_graph_reference` (the union natively, no name); S4's truth is `trajectory_graph_worlds` over the reduced request and
patient; S6's reference is the unchanged route machinery on a snapshot S' where a fresh concept U is a parent of the alternatives.
The code under test is loaded by name at run time (`importlib`), never imported by statement here.

Data. Development: the page cohort, seeds 4601 and 5201-5203, the label `w4-dev`. Ruled (the coordinator's job, never the
implementer's): seeds 7901-7930, extended in order through 7960 while a floor is unmet, and the labels `w4-rule` and
`w4-defects-rule`; refused without `--ruled`, and only `--ruled` writes under `verification/`.
"""
from __future__ import annotations

import argparse
import contextlib
from collections import Counter, defaultdict
import copy
from decimal import Decimal
import hashlib
import importlib
import itertools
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

MINUTE = 60_000_000
NAMES = ('reference', 'served', 'coverage', 'worlds', 'metamorphic', 'differential', 'unchanged', 'census', 'speed', 'defects',
         'regeneration')
REPORTS = {k: f'verification/w4-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w4-{k}-1.0' for k in NAMES}
RULED_SEEDS = tuple(range(7901, 7931))
RULED_EXTENSION = tuple(range(7931, 7961))
RULED_LABEL, DEFECTS_LABEL = 'w4-rule', 'w4-defects-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL)
DEV_LABEL = 'w4-dev'
DEV_COHORTS = 'page,4601,5201-5203'
NODE_DEFAULT = str(Path.home() / 'ptm-local/bin/node')
HOSTED_SEARCH_BUDGET = 1000
HOSTED_PER_STEP, HOSTED_PER_REQUEST = 8, 16
L2_SUM_FACTOR = 1.5               # L2 amended at STOP 7: a request whose slowest single form is over the bar, at most 1.5x their sum
HOSTED_BUDGET_MAC_MS = 2000 / 7   # the hosted 2 s kill over ids3's x7, on the Mac (L2's pre-existing engine cost, reported)
L2_BAR_MS = 190                  # the 2 s kill / x7 (ids3) / 1.5 margin (plan 10 L2), on each request's median main elapsed_ms
L1_BAR = 1.05
LOAD_MAX = 3.0
SPEED_REFUSED = 3                # a refused timed run (load too high): neither a pass nor a miss, and no report
WINDOW_RULES = ('NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT', 'ADMISSION_EXCLUDED_RECORDS')
COVERAGE_REASONS = ('NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT')
DECIDED = ('exact', 'possible', 'relaxed', 'none')


# --- seeds, labels, outputs: the ruled ones only with --ruled -----------------------------------------------------------------

def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def cohorts_of(text):
    """['page', 4601, 5201, ...] from 'page,4601,5201-5203'."""
    out = []
    for part in (text or '').split(','):
        part = part.strip()
        if not part:
            continue
        if part == 'page':
            out.append('page')
        elif '-' in part:
            a, b = part.split('-')
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def check_cohorts(cohorts, ruled=False):
    """The cohorts a run may name: the ruled seeds (7901-7960) only with --ruled (plan 11: the tool refuses ruled blocks in
    development mode)."""
    if not ruled and any(is_ruled_seed(c) for c in cohorts):
        raise SystemExit('seeds 7901-7960 are W4\'s ruled seeds; they run only with --ruled')
    return cohorts


def check_label(label, ruled=False):
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    if ruled and label not in RULED_LABELS:
        raise SystemExit(f'--ruled takes the label {RULED_LABEL} or {DEFECTS_LABEL}, not {label}')
    return label


def output_for(args, name):
    """Only the ruled run writes under `verification/` (its own report's path); otherwise --output, outside `verification/`."""
    out = getattr(args, 'output', None)
    ruled = getattr(args, 'ruled', False)
    if out:
        inside = Path(out).resolve().is_relative_to((ROOT / 'verification').resolve())
        if inside and not ruled:
            raise SystemExit(f'{name}: writing under verification/ needs --ruled')
        return out
    if ruled:
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS[name]})')


def write(output, report):
    text = json.dumps(report, indent=1, sort_keys=False, default=str) + '\n'
    if output:
        Path(output).write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)


# --- the reports' bindings: `artifacts` and `result_sha256` --------------------------------------------------------------------

# Every repository file W4's rule reports depend on: the code under test, the served path and the page code the requests come
# from, the request writers, the references and harnesses the evaluators use, and this tool. A test holds that every repository
# module a small run loads is listed.
W4_FILES = (
    'tools/w4_measure.py', 'tools/d61_measure.py', 'tools/d52_measure.py', 'tools/e3d_measure.py', 'tools/e0_measure.py',
    'demos/mockups/w4_requests.cjs', 'demos/mockups/w4_rule_requests.cjs', 'demos/mockups/alternatives_sweep.js', 'demos/mockups/option_sweep.js',
    'demos/mockups/e3d_requests.cjs', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
    'demos/mockups/shared/core.js', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py',
    'demos/mockups/store_parity.py', 'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py',
    'demos/mockups/index_anchor_reference.py', 'demos/mockups/server.py', 'demos/mockups/match_worker.py',
    'demos/mockups/synthetic/generate.py',
    'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
    'patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/execution_store.py', 'patterns/store_conditions.py',
    'patterns/store_conditions_relative.py', 'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py',
    'patterns/store_conditions_counts.py', 'patterns/store_partial.py', 'patterns/series_values.py', 'patterns/api.py',
    'patterns/_resources.py', 'patterns/__init__.py', 'patterns/synthetic_ingest.py', 'patterns/test_trajectory_graph.py', 'patterns/test_gene_steps.py',
    'schemas/served-request.schema.json', 'schemas/execution-store-manifest.schema.json')

# Per report, the paths a rerun does not reproduce (timings, and the merge base's name): outside `result_sha256`.
RESULT_EXCLUDE = {'speed': ('/l1', '/l2', '/l3', '/loads_1min', '/processes'), 'unchanged': ('/base',),
                  'regeneration': ('/base', '/reports/*/seconds'), 'census': ('/g1_scope',)}


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in W4_FILES if (ROOT / f).is_file()}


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


def has_list(query):
    return any(type(s.get('concept')) is list for s in query.get('steps', ()))


def flat(concept):
    return list(concept) if type(concept) is list else [concept]


# --- planted misses (plan 10): each a `--plant NAME` switch, patched in this process only ---------------------------------------

# name -> (what it plants, the rules that must catch it). `defects` runs each under each rule named and requires a failure from
# at least one (S4's own planted list is S2's plus `coupling_without_name`; plan 10).
PLANTS = {
    'first_alternative_only': ('the name stands for its first alternative only (engine and store)', ('reference', 'served', 'worlds')),
    'all_alternatives': ('the name is added only to events carrying every alternative (engine and store)',
                         ('reference', 'metamorphic')),
    'prune_union_dropped': ('execution_store._prune gives a name no posting summary (every candidate pruned)', ('served', 'worlds')),
    'gene_prune_union_dropped': ('the gene module\'s own _prune gives a name no posting summary', ('differential',)),
    'simplify_any_below': ('index_simplify c1 drops an implied order when any alternative is below the hidden concept',
                           ('served',)),
    'simplify_unflattened': ('index_simplify._concepts_of keeps the list (c1 and c3 raise TypeError)', ('census',)),
    'coded_union_unrefined': ('coded _refine reads each step\'s first alternative only', ('served', 'worlds')),
    'no_conditions_untagged': ('a request with no conditions is not compiled (the engine is left to augment)',
                               ('served', 'worlds')),          # plan: S2, or a collision in C1; C1 raised none (dev)
    'alternatives_as_tag': ('the alternatives map is put in Request.tags', ('census', 'served', 'worlds')),
    'coverage_first_only': ('coverage reads each step\'s first alternative only', ('coverage',)),
    'exclusions_first_only': ('the excluded-records rule reads each step\'s first alternative only', ('coverage',)),
    'tagged_load_drops_name': ('the name is added before _load_tagged\'s filter, so a value request loses it', ('differential',)),
    'coupling_without_name': ('derive_patient sees the events before the name is added (coupling under-detected)',
                              ('differential',)),
    'colon_concepts_refused': ('_valid_concept refuses a concept with a colon (so gene steps)', ('unchanged',)),
    'context_key_always': ('the match context gains a key on every answer', ('unchanged',)),
    'order_dependent_name': ('the compiled map takes the first alternative as sent (order-dependent)', ('metamorphic',)),
    'alternatives_without_closure': ('the name only on events whose own concept is an alternative (no descendants)',
                                     ('metamorphic',)),
    'page_first_only': ('the page\'s own search reads each step\'s first alternative only', ('census',)),
    'union_path_slowed': ('a request with alternatives runs its match once more per alternative, twice over (a duplicate scan on '
                          'the union path only)', ('speed',)),
}
_RECORDED = []         # the alternatives lists the plants that need them saw compiled (coverage and exclusions)


def _first_only(alternatives):
    return {name: frozenset([min(alts)]) for name, alts in alternatives.items()}


def _every(alternatives, concepts):
    return [name for name, alts in sorted(alternatives.items()) if set(alts) <= set(concepts)]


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

    def patch(target, attr, new):
        patches.append(mock.patch.object(target, attr, new))

    TG, ES = tg(), es()
    if name in ('first_alternative_only', 'all_alternatives'):
        real_engine, real_store = TG.with_alternatives, ES.with_alternative_names
        if name == 'first_alternative_only':
            patch(TG, 'with_alternatives', lambda alternatives, patient: real_engine(_first_only(alternatives), patient))
            patch(ES, 'with_alternative_names',
                  lambda loaded, alternatives: real_store(loaded, {n: (min(a),) for n, a in (alternatives or {}).items()}))
        else:
            def engine(alternatives, patient):
                events = []
                for e in patient.get('events', []):
                    TG.require(not any(n in e['concepts'] for n in alternatives), 'ALTERNATIVES_NAME_COLLISION')
                    extra = _every(alternatives, e['concepts'])
                    events.append({**e, 'concepts': [*e['concepts'], *extra]} if extra else e)
                return {**patient, 'events': events}

            def store(loaded, alternatives):
                for events in (loaded.values() if alternatives else ()):
                    for event in events:
                        extra = _every(alternatives, event['concepts'])
                        if extra:
                            event['concepts'] = sorted([*event['concepts'], *extra])
                return loaded
            patch(TG, 'with_alternatives', engine)
            patch(ES, 'with_alternative_names', store)
    elif name in ('prune_union_dropped', 'gene_prune_union_dropped'):
        module = ES if name == 'prune_union_dropped' else code('patterns.store_conditions_gene')
        real_prune, real_union, inside = module._prune, ES.union_summaries, []

        def prune(*a, **k):
            inside.append(1)
            try:
                return real_prune(*a, **k)
            finally:
                inside.pop()
        patch(module, '_prune', prune)
        patch(ES, 'union_summaries', lambda rows, ends: {} if inside else real_union(rows, ends))
    elif name == 'simplify_any_below':
        simp = code('index_simplify')
        patches.append(mock.patch.object(simp, 'all', any, create=True))     # c1's `all(...)` is the module's only one
    elif name == 'simplify_unflattened':
        simp = code('index_simplify')

        def unflattened(query, conditions, sid):
            out = [s['concept'] for s in query['steps'] if s['id'] == sid]
            out += [x['concept'] for x in query.get('relaxations', []) if x.get('kind') == 'widen_concept' and x.get('step') == sid]
            out += [x['concept'] for x in (conditions or {}).get('relaxations', []) if x.get('step') == sid and 'concept' in x]
            return out
        patch(simp, '_concepts_of', unflattened)
    elif name == 'coded_union_unrefined':
        cc = code('patterns.store_conditions_coded')
        real_refine, real_steps = cc._refine, ES._step_concepts

        def refine(store, survivors, request):
            short = {n: (min(a),) for n, a in request.alternatives.items()}
            with mock.patch.object(ES, '_step_concepts', lambda q, alternatives=None: real_steps(q, alternatives=short)):
                return real_refine(store, survivors, request)
        patch(cc, '_refine', refine)
    elif name == 'no_conditions_untagged':
        real = ES.engine_query
        patch(ES, 'engine_query', lambda query, request: (query, {}) if request is None else real(query, request))
    elif name == 'union_path_slowed':
        SC = importlib.import_module('patterns.store_conditions')
        real_match = SC.match

        def slowed(store, query, *rest, **kw):
            lists = [s['concept'] for s in query.get('steps', []) if type(s['concept']) is list]
            for _ in range(2 * sum(len(c) for c in lists)):
                real_match(store, query, *rest, **kw)
            return real_match(store, query, *rest, **kw)
        patch(SC, 'match', slowed)
    elif name == 'alternatives_as_tag':
        real = ES.compiled_copy

        def compiled(request, query):
            out = real(request, query)
            if request.alternatives:
                tags = getattr(request, 'tags', None)
                if tags is None:
                    request.tags = tags = {}
                tags.update({n: (alts[0], {}) for n, alts in request.alternatives.items()})
                request.alternatives = {}
            return out
        patch(ES, 'compiled_copy', compiled)
    elif name in ('coverage_first_only', 'exclusions_first_only'):
        real_compile = ES.compile_alternatives

        def compile_(query):
            out = real_compile(query)
            _RECORDED.extend(tuple(a) for a in out[1].values())
            return out
        patch(ES, 'compile_alternatives', compile_)

        def shorten(per_step):
            out = {}
            for sid, cs in per_step.items():
                drop = set()
                for alts in _RECORDED:
                    if sum(1 for a in alts if a in cs) >= 2:
                        drop |= set(alts[1:])
                out[sid] = [c for c in cs if c not in drop]
            return out
        if name == 'coverage_first_only':
            cc = code('patterns.store_conditions_coded')
            real_es, real_cc = ES._comparability, cc._comparability
            patch(ES, '_comparability', lambda store, per_step, *a, **k: real_es(store, shorten(per_step), *a, **k))
            patch(cc, '_comparability', lambda store, per_step, *a, **k: real_cc(store, shorten(per_step), *a, **k))
        else:
            real_ex = ES._excluded_starts
            patch(ES, '_excluded_starts', lambda store, query, per_step, *a, **k: real_ex(store, query, shorten(per_step), *a, **k))
    elif name == 'tagged_load_drops_name':
        real = ES._load_events

        def load(store, idxs, per_step, linked=(), tags=None, alternatives=None):
            return real(store, idxs, per_step, linked, tags, alternatives=None if tags else alternatives)
        patch(ES, '_load_events', load)
    elif name == 'coupling_without_name':
        prefix = TG.ALTERNATIVES_PREFIX
        for module_name in ('patterns.execution_store', 'patterns.store_conditions_relative', 'patterns.store_conditions_gene'):
            module = code(module_name)
            real = module.derive_patient

            def derive(request, pid, window, events, mentions, *a, real=real, **k):
                names = {e['id']: [c for c in e['concepts'] if c.startswith(prefix)] for e in events}
                bare = [{**e, 'concepts': [c for c in e['concepts'] if not c.startswith(prefix)]} if names[e['id']] else e
                        for e in events]
                out = real(request, pid, window, bare, mentions, *a, **k)
                for doc in (out.first, out.second):         # the engine's documents get the names back: only coupling misses them
                    if doc is not None:
                        doc['events'] = [{**e, 'concepts': sorted(set(e['concepts']) | set(names.get(e['id'], ())))}
                                         if names.get(e['id']) else e for e in doc['events']]
                return out
            patch(module, 'derive_patient', derive)
    elif name == 'colon_concepts_refused':
        real = TG._valid_concept
        patch(TG, '_valid_concept', lambda c: real(c) and not any(':' in x for x in flat(c) if type(x) is str))
    elif name == 'context_key_always':
        real = ES.match_context

        def context(*a, **k):
            ctx, _ = real(*a, **k)
            ctx = {**ctx, 'alternatives': {}}
            return ctx, ES._digest(ctx)
        patch(ES, 'match_context', context)
    elif name == 'order_dependent_name':
        real = ES.compile_alternatives

        def compile_(query):
            compiled, alternatives = real(query)
            for s in query.get('steps', ()):
                if type(s['concept']) is list:
                    alternatives[TG.alternatives_name(s['concept'])] = (s['concept'][0],)
            return compiled, alternatives
        patch(ES, 'compile_alternatives', compile_)
    elif name == 'alternatives_without_closure':
        real = ES._load_events

        def load(store, idxs, per_step, linked=(), tags=None, alternatives=None):
            out = real(store, idxs, per_step, linked, tags, alternatives=None)
            if not alternatives or not idxs:
                return out
            own = defaultdict(set)
            for idx, eid, concept in store.db.execute(
                    'SELECT patient_idx, event_id, concept FROM event_concepts WHERE patient_idx BETWEEN ? AND ?',
                    [min(idxs), max(idxs)]).fetchall():
                own[idx, eid].add(concept)
            for idx, events in out.items():
                for e in events:
                    extra = [n for n, alts in sorted(alternatives.items()) if own[idx, e['id']] & set(alts)]
                    if extra:
                        e['concepts'] = sorted([*e['concepts'], *extra])
            return out
        patch(ES, '_load_events', load)
    elif name == 'page_first_only':
        pass            # a page plant: `census` runs the parity suites with a preload that rewrites the page (`page_plant`)
    for p in patches:
        p.start()
    try:
        yield
    finally:
        for p in reversed(patches):
            p.stop()
        _RECORDED.clear()


def plant_of(args, rule):
    """The plant a run puts in force, refused when the rule is not one that must catch it (a plant is a test of its rule)."""
    name = getattr(args, 'plant', None)
    if name is not None and name not in PLANTS:
        raise SystemExit(f'unknown plant {name}; one of {", ".join(PLANTS)}')
    if name is not None and rule not in PLANTS[name][1] and not getattr(args, 'any_rule', False):
        raise SystemExit(f'{name} is caught by {", ".join(PLANTS[name][1])}, not {rule} (pass --any-rule to run it anyway)')
    return name


# --- S1 (`reference`) and B3: the engine and the facade against the exhaustive reference -------------------------------------

S1_FLOORS = {'cases': 20000, 'first or last on an alternatives step': 2000, 'an event carrying two alternatives of one step': 1000,
             'shared variables': 1000, 'widen_concept on an alternatives step': 300}
S1_CLOSURE = {'x1': ['x1', 'x'], 'x2': ['x2', 'x'], 'y1': ['y1', 'y'], 'y2': ['y2', 'y'], 'z': ['z']}
S1_POOL = ('x', 'x1', 'x2', 'y', 'y1', 'y2', 'z')


def s1_case(rng):
    """One draw: `test_trajectory_graph.random_case`'s chain, tree or graph (or a proper exposure case with shared variables),
    re-coded over a small closure (x1, x2 under x; y1, y2 under y; z alone), so that an alternative can be a descendant of another,
    one event can carry two alternatives (a parent and its child, or two leaves), and steps can share concepts; 1-3 steps list 2-4
    alternatives; widenings land on an alternatives step 70% of the time. The draw is this tool's (written from the plan), only the
    base shapes are the engine tests'."""
    T = code('patterns.test_trajectory_graph')
    shape = rng.choice(('chain', 'tree', 'graph'))
    if rng.random() < 0.3:
        q, p = T.proper_case(rng, shape)
    else:
        q, p = T.random_case(rng, shape, rng.random() < 0.6)
    for e in p['events']:
        leaves = rng.sample(sorted(S1_CLOSURE), 2 if rng.random() < 0.3 else 1)
        e['concepts'] = sorted({c for leaf in leaves for c in S1_CLOSURE[leaf]})
    steps = q['steps']
    for s in steps:
        s['concept'] = rng.choice(S1_POOL)
        if rng.random() < 0.35:
            s['occurrence'] = rng.choice(('first', 'last'))
    for s in rng.sample(steps, rng.randint(1, min(3, len(steps)))):
        s['concept'] = rng.sample(S1_POOL, rng.randint(2, 4))
    listed = [s['id'] for s in steps if type(s['concept']) is list]
    for x in q['relaxations']:
        if x['kind'] == 'widen_concept':
            x['step'] = rng.choice(listed) if rng.random() < 0.7 else x['step']
            x['concept'] = rng.choice(('x', 'y', 'z'))
    tg().validate_query(q)
    tg().validate_patient(p)
    return q, p


def s1_features(q, p):
    """The floors a case counts toward, by the evaluator's own reading of the case."""
    listed = {s['id']: set(s['concept']) for s in q['steps'] if type(s['concept']) is list}
    return {'first or last on an alternatives step': any(s.get('occurrence', 'any') != 'any' for s in q['steps'] if s['id'] in listed),
            'an event carrying two alternatives of one step': any(len(alts & set(e['concepts'])) >= 2 for alts in listed.values()
                                                                   for e in p['events']),
            'shared variables': any('start_var' in e or 'end_var' in e for e in p['events']),
            'widen_concept on an alternatives step': any(x['kind'] == 'widen_concept' and x['step'] in listed
                                                         for x in q['relaxations']),
            'during from an alternatives step': any(r['kind'] == 'during' and r['from'] in listed for r in q['relations']),
            'overlapping alternatives across steps': len(listed) >= 2 and any(a & b for i, a in enumerate(listed.values())
                                                                              for b in list(listed.values())[i + 1:]),
            'an alternative below another': any(c != d and d in S1_CLOSURE.get(c, ()) for alts in listed.values()
                                                for c in alts for d in alts)}


def reference_of(cases, label, quiet=True):
    """S1 and B3 over `cases` draws of `label`'s stream: status, the reference's view and every reported binding (`binding_reaches`)
    on every case, for the engine (`trajectory_graph.match`) and for the facade (`api.match_events`)."""
    T, ref, api = code('patterns.test_trajectory_graph'), code('patterns.trajectory_graph_reference'), code('patterns.api')
    TG = tg()
    rng = random.Random(f'w4/s1/{label}')
    features, statuses, fails, facade_fails, skipped = Counter(), Counter(), [], [], Counter()
    for k in range(cases):
        q, p = s1_case(rng)
        engine, oracle = TG.match(q, p), ref.match(q, p)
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
        if not quiet and (k + 1) % 5000 == 0:
            print(f'reference: {k + 1} cases, {len(fails)} failing', file=sys.stderr, flush=True)
    decided = cases - sum(skipped.values())
    floors = {f: {'got': decided if f == 'cases' else features[f], 'bar': bar} for f, bar in S1_FLOORS.items()}
    return {'label': label, 'cases': cases, 'compared': decided, 'skipped': dict(skipped), 'statuses': dict(sorted(statuses.items())),
            'features': dict(sorted(features.items())), 'floors': floors,
            'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']],
            's1_failing_cases': len(fails), 'examples': fails[:5],
            'b3_facade_failing_cases': len(facade_fails), 'b3_facade_examples': facade_fails[:10],
            'failure_total': len(fails) + len(facade_fails)}


def api_census_unchanged(node):
    """B3's first half: `demos/mockups/test_api_census.py` (the facade against the dispatcher on every page request, byte for
    byte), run here by name with this run's node. A skip (no node) counts as not run."""
    import unittest
    os.environ.setdefault('NODE', node)
    suite = unittest.defaultTestLoader.loadTestsFromName('test_api_census')
    result = unittest.TextTestRunner(stream=open(os.devnull, 'w'), verbosity=0).run(suite)
    return {'module': 'demos/mockups/test_api_census.py', 'run': result.testsRun, 'skipped': len(result.skipped),
            'failures': len(result.failures) + len(result.errors),
            'ok': result.wasSuccessful() and result.testsRun > 0 and not result.skipped}


def reference(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled)
    with planted(plant_of(args, 'reference')):
        report = reference_of(args.cases or (S1_FLOORS['cases'] if args.ruled else 2000), label, quiet=False)
    census = api_census_unchanged(node_of(args))
    report['b3_test_api_census'] = census
    report['failure_total'] += 0 if census['ok'] else 1
    if not args.ruled:      # development size: the floors scale with the cases
        report['floors_note'] = 'development size: the floors are the ruled ones, read at the cases drawn'
    return finish(args, 'reference', report, started)


# --- the cohorts: a served store per cohort and its alternatives requests -----------------------------------------------------

def page_cohort():
    return ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'


def alternatives_requests(path, node, which):
    """The alternatives requests of a cohort, as the page sends them: `census` (C1's census, `w4_requests.cjs`: the alternative
    sets, the templates with an "or" step and with 2, 4 and 8 alternatives, the 1-6-step Blank chains and the sibling variants of
    the census definitions), or from `w4_rule_requests.cjs`: `point` (the census's sweep definitions under a window from birth to
    18 years, so with no index block), `hosted` (L2, L3 and M1's shapes) or `slow` (L2's second group: shapes whose single forms
    are slow without any "or"). Each case but I2's Graph is checked to send a list."""
    script = 'w4_requests.cjs' if which == 'census' else 'w4_rule_requests.cjs'
    args = [node, str(ROOT / 'demos/mockups' / script), '--cohort', str(path)] + ([] if which == 'census' else ['--set', which])
    out = json.loads(subprocess.run(args, check=True, cwd=ROOT, capture_output=True, text=True).stdout)
    for c in out['cases']:
        if not has_list(c['query']) and which != 'hosted':      # the hosted set holds I2's Graph, which lists nothing
            raise SystemExit(f'{script}: {c["name"]} sends no list')
    return out


REQUEST_SETS = {'page': ('census',), 'seed': ('census', 'point')}


class Cohort:
    """One cohort: its file, a served store (`store_trajectory.TrajectoryStore`, the served path in process) and its alternatives
    requests. The snapshot's own rows, read by the evaluator's SQL, are in `snap` (`Snapshot`)."""

    def __init__(self, name, path, root, cases, refusals, rejected):
        st = code('store_trajectory')
        self.name, self.path, self.cases, self.refusals, self.rejected = str(name), Path(path), cases, refusals, rejected
        self.ts = st.TrajectoryStore(cohort=path, root=root).start()
        status = self.ts.status()
        if not status.get('available'):
            raise SystemExit(f'the served store of {name} is not available: {status.get("error")}')
        self.store = self.ts._wait()
        self.births = self.ts.births
        self._snap = None

    @property
    def snap(self):
        if self._snap is None:
            self._snap = Snapshot(self.store)
        return self._snap

    def served(self, spec):
        """(answer, refusal code): the served answer to `spec` (`TrajectoryStore.match`), or its refusal's code. Any other
        exception is the internal error it is (the caller counts it)."""
        st = code('store_trajectory')
        try:
            return self.ts.match(spec), None
        except st.RequestError as error:
            return None, error.args[0] if error.args else '?'

    def close(self):
        self.ts.close()


def load_cohorts(names, node, tmp, sets=None):
    """[Cohort]: the page cohort with C1's census (`census`), each generated seed with `census` + `point`. A request whose body
    (query, conditions, windows, index, index anchor) another case already sends is asked once (`Cohort.duplicates`), so every
    rule counts distinct requests."""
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
            got = alternatives_requests(path, node, which)
            for case in got['cases']:
                body = json.dumps([case.get(k) for k in ('query', 'conditions', 'windows', 'index', 'index_anchor')], sort_keys=True)
                if body in bodies:
                    duplicates += 1
                    continue
                bodies.add(body)
                cases.append(case)
            refusals.update(got['refusals'])
            rejected.update(got.get('rejected') or {})
        out.append(Cohort(name, path, Path(tmp) / f'root-{name}', cases, refusals, rejected))
        out[-1].duplicates = duplicates
    return out


@contextlib.contextmanager
def cohorts_open(names, node, sets=None, prefix='w4-'):
    with tempfile.TemporaryDirectory(prefix=prefix) as tmp:
        cohorts = []
        try:
            cohorts = load_cohorts(names, node, tmp, sets)
            yield cohorts, tmp
        finally:
            for c in cohorts:
                c.close()


def extend_while_short(names, extension, node, run, short, sets=None, prefix='w4-'):
    """The cohorts of a ruled run (plan 10): every declared cohort, then the extension seeds in order while `short()` (a floor
    unmet). `run(cohort)` takes in one cohort at a time. Returns (used, extended)."""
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


# --- the evaluator's own reading of the snapshot (S2, S3): its own SQL, never the store's loaders -----------------------------

class Snapshot:
    """The snapshot's rows, read once with the evaluator's own SQL: each event with its kind, source and times, the concepts it
    carries through the closure, its series rows; the closure; the coverage periods and the excluded records; and which patients
    share time variables."""

    def __init__(self, store):
        q = store.query
        self.idx = {pid: idx for idx, pid in q('SELECT patient_idx, patient_id FROM patients')}
        self.linked = {idx for idx, flag in q('SELECT patient_idx, shared_variables FROM patients') if flag}
        self.events = defaultdict(list)
        for row in q('SELECT patient_idx, event_id, kind, source, start_lo, start_hi, end_lo, end_hi, start_var, end_var, proper '
                     'FROM events ORDER BY patient_idx, event_id'):
            self.events[row[0]].append(row[1:])
        self.ancestors = defaultdict(set)
        for concept, ancestor in q('SELECT concept, ancestor FROM concept_closure'):
            self.ancestors[concept].add(ancestor)
        self.carried = defaultdict(set)
        for idx, eid, concept in q('SELECT patient_idx, event_id, concept FROM event_concepts'):
            self.carried[idx, eid] |= self.ancestors[concept] | {concept}
        self.series = defaultdict(list)
        for idx, eid, item, value, unit in q('SELECT patient_idx, event_id, item_class, value_decimal, unit FROM series'):
            self.series[idx, eid].append((self.ancestors[item] | {item}, Decimal(value), unit))
        self.coverage = defaultdict(list)
        for idx, source, lo, hi in q('SELECT patient_idx, source, lo, hi FROM coverage'):
            self.coverage[idx].append((source, lo, hi))
        self.excluded = defaultdict(list)
        for idx, concept, lo, hi in q('SELECT patient_idx, concept, start_lo, start_hi FROM excluded_records'):
            self.excluded[idx].append((self.ancestors[concept] | {concept}, lo, hi))
        self.source_concepts = {(s, c) for s, c in q('SELECT source, concept FROM source_concepts')}
        self._sources = {}

    def meets(self, idx, eid, concept, condition):
        """Whether the event holds a series row of `concept` (through the closure) in the condition's unit, inside its bounds."""
        for concepts, value, unit in self.series.get((idx, eid), ()):
            if concept in concepts and unit == condition.get('unit') and value_meets(value, condition):
                return True
        return False

    def sources(self, concept, kinds=(), tag=None):
        """The sources recording `concept`: those holding an event (of a kept kind) that carries it through the closure; for a
        value tag (`tag` = its condition), those holding such an event with a series row of the concept in the tag's unit."""
        key = (concept, tuple(kinds), None if tag is None else tag.get('unit'))
        if key not in self._sources:
            found = set()
            for idx, events in self.events.items():
                for eid, kind, source, *_ in events:
                    if kind in kinds or concept not in self.carried.get((idx, eid), ()):
                        continue
                    if tag is not None and not any(concept in cs and unit == tag.get('unit') for cs, _, unit in self.series.get((idx, eid), ())):
                        continue
                    found.add(source)
            self._sources[key] = found
        return self._sources[key]

    def closed_under_ancestors(self):
        """Whether `source_concepts` holds, for each (source, concept), every ancestor of the concept with that source (plan 10
        S5(iii), S6: checked first, reported). Returns (closed, examples of a missing pair)."""
        missing = [(s, a) for s, c in sorted(self.source_concepts) for a in sorted(self.ancestors.get(c, ())) if (s, a) not in self.source_concepts]
        return not missing, missing[:10]


VALUE_KEYS = ('unit', 'eq', 'gt', 'ge', 'lt', 'le')


def value_meets(value, condition):
    for k, bound in condition.items():
        if k == 'unit':
            continue
        b = Decimal(str(bound))
        if not {'eq': value == b, 'gt': value > b, 'ge': value >= b, 'lt': value < b, 'le': value <= b}[k]:
            return False
    return True


def is_derived(conditions):
    """Whether a request has a derived step (an Nth occurrence, a count, a rise or fall, a gene) or a derived relaxation: the
    routes S2's engine reduction does not read (S6 covers them)."""
    steps = (conditions or {}).get('steps') or {}
    if any({'occurrence', 'count', 'relative', 'gene'} & set(raw) for raw in steps.values()):
        return True
    return any(x.get('kind') in ('widen_count', 'widen_factor') for x in (conditions or {}).get('relaxations') or ())


def reduce_request(query, conditions):
    """The reduction (plan 10 S2): each alternatives step asks for a fresh concept U, carried by every event that carries one of
    its alternatives; each value condition becomes a fresh tag T, carried by the events with a reading inside it (a value
    relaxation, a widening to the tag of its condition, after the query's own, in order, as the store's compilation orders them).
    Returns (query, {U: alternatives}, {T: (concept, condition)}, kinds left out). Built from the request alone."""
    q = copy.deepcopy(query)
    units, tags = {}, {}
    for s in q['steps']:
        if type(s['concept']) is list:
            u = f'w4:U/{s["id"]}'
            units[u] = set(s['concept'])
            s['concept'] = u
    cond_steps = (conditions or {}).get('steps') or {}
    base = {s['id']: s['concept'] for s in query['steps']}

    def tag(concept, condition):
        name = 'w4:T/' + hashlib.sha256(json.dumps([concept, condition], sort_keys=True).encode()).hexdigest()[:16]
        tags[name] = (concept, condition)
        return name
    own = {sid: {k: raw[k] for k in VALUE_KEYS if k in raw} for sid, raw in cond_steps.items()}
    own = {sid: v for sid, v in own.items() if v}
    for s in q['steps']:
        if s['id'] in own:
            s['concept'] = tag(base[s['id']], own[s['id']])
    relaxations = []
    for x in q.get('relaxations', []):
        if x['kind'] == 'widen_concept' and x['step'] in own:
            x = {**x, 'concept': tag(x['concept'], own[x['step']])}
        relaxations.append(x)
    for x in (conditions or {}).get('relaxations') or ():
        if x.get('kind') == 'widen_value':
            relaxations.append({'id': x['id'], 'kind': 'widen_concept', 'step': x['step'], 'cost': x['cost'],
                                'concept': tag(base[x['step']], x['condition'])})
    if relaxations or 'relaxations' in q:
        q['relaxations'] = relaxations
    return q, units, tags, tuple((conditions or {}).get('exclude_kinds') or ())


def wanted_of(query):
    """The string concepts a reduced query names (steps and widenings)."""
    out = {s['concept'] for s in query['steps']}
    out |= {x['concept'] for x in query.get('relaxations', []) if x.get('kind') == 'widen_concept'}
    return out


def engine_patient(snap, pid, window, wanted, units, tags, kinds):
    """The patient as the engine reads the reduced request: each kept event (not of a left-out kind) listing the wanted concepts it
    carries, U where it carries an alternative, T where a reading meets the tag; a patient whose events share time variables gets
    every kept event (those carrying nothing with no concepts)."""
    idx = snap.idx[pid]
    linked = idx in snap.linked
    events = []
    for eid, kind, _source, slo, shi, elo, ehi, sv, fv, proper in snap.events.get(idx, ()):
        if kind in kinds:
            continue
        carried = snap.carried.get((idx, eid), set())
        cs = (carried & wanted) | {u for u, alts in units.items() if carried & alts}
        cs |= {t for t, (concept, condition) in tags.items() if snap.meets(idx, eid, concept, condition)}
        if not cs and not linked:
            continue
        e = {'id': eid, 'concepts': sorted(cs), 'start': [slo, shi]}
        if sv is not None:
            e['start_var'] = sv
        if elo is not None:
            e['end'] = [elo, ehi]
            if fv is not None:
                e['end_var'] = fv
            if proper:
                e['proper'] = True
        events.append(e)
    return {'patient_id': pid, 'window': window, 'events': events}


def windows_micros(cohort, windows):
    """Page windows (minutes from birth: {start, end}, or [start, end] as an answer's narrowed windows) on the store's clock."""
    out = {}
    for pid, w in windows.items():
        if w is None:
            out[pid] = None
            continue
        a, b = (w[0], w[1]) if isinstance(w, list) else (w['start'], w['end'])
        out[pid] = {'start': cohort.births[pid] + a * MINUTE, 'end': cohort.births[pid] + b * MINUTE}
    return out


def query_micros(query):
    """The page's query on the store's clock (the evaluator's own conversion): relation bounds and relaxation limits, minutes to
    microseconds."""
    q = copy.deepcopy(query)
    for r in q.get('relations', []):
        for k in ('min', 'max', 'grace'):
            if r.get(k) is not None:
                r[k] *= MINUTE
    for x in q.get('relaxations', []):
        for k in ('max', 'grace'):
            if x.get(k) is not None:
                x[k] *= MINUTE
    return q


def conditions_micros(conditions):
    """The page's conditions on the store's clock: a count's span and a rise's baseline window."""
    if conditions is None:
        return None
    c = copy.deepcopy(conditions)
    for raw in (c.get('steps') or {}).values():
        within = (raw.get('count') or {}).get('within')
        if isinstance(within, dict):
            within['span'] *= MINUTE
        if 'relative' in raw:
            raw['relative']['baseline']['within'] *= MINUTE
    return c


def matched_windows(cohort, spec, answer):
    """The windows the store matched, on its clock: the narrowed ones of an index request (from the answer), else the request's."""
    if spec.get('index') is not None:
        return windows_micros(cohort, answer['index']['windows'])
    return windows_micros(cohort, spec['windows'])


def simplified(answer):
    """Whether the index simplification changed the matched request (c1, c2 or c3)."""
    record = ((answer.get('index') or {}).get('simplify') or {})
    return bool(record.get('dropped') or record.get('merged') or record.get('existential'))


def binding_ids(binding):
    return {s: (v['id'] if isinstance(v, dict) else v) for s, v in (binding or {}).items()}


def key_of(r, with_binding):
    """What S2 compares: status, certainty, relaxations, completeness, an unresolved result's reason (a `none`'s reason is the
    store's candidate filter, FILTERED, which the engine does not run), and with `with_binding` the binding's event ids."""
    out = (r['status'], r.get('certainty'), tuple(r.get('relaxations') or ()), r.get('complete', True),
           r.get('reason') if r['status'] == 'unresolved' else None)
    if with_binding:
        out += (json.dumps(binding_ids(r.get('binding')), sort_keys=True),)
    return out


def column_of(case):
    """The composition column a request is routed by (docs/query-surface.md section 3): B, RF, C, G, GC."""
    profile = (case.get('conditions') or {}).get('profile')
    return {None: 'B', 'execution-store-conditions-1.0': 'B', 'execution-store-conditions-1.1': 'B',
            'execution-store-conditions-1.2': 'RF', 'execution-store-conditions-1.3': 'C',
            'execution-store-conditions-gene-1.0': 'G', 'execution-store-conditions-gene-coded-1.0': 'GC'}.get(profile, profile)


def counted(case):
    return any('count' in raw for raw in ((case.get('conditions') or {}).get('steps') or {}).values())


def alternatives_ordered(query):
    return any(s.get('occurrence', 'any') in ('first', 'last') for s in query['steps'] if type(s['concept']) is list)


# --- S2 (`served`): the served answer against the engine over the reduction ---------------------------------------------------

S2_FLOORS = {'decided patient-results': 5000, 'exact with first or last on an alternatives step': 500, 'relaxed': 200,
             'under an index block': 200, 'on the no-conditions path': 100}


BINDING_CHECKS_PER_REQUEST = 4     # S2: served bindings differing from the engine's, checked by the reference, per request


def binding_completes(ref, query, patient, chosen, ids, certainty, hint=None):
    """Whether a served binding, which leaves out the index block's hidden steps, is a match of `query` with its certainty for some
    choice of the hidden steps' events (the engine's own choice `hint` first, then each event carrying the step's concept that may
    be the first or last as the step asks; `binding_reaches`)."""
    missing = [s for s in query['steps'] if s['id'] not in ids]
    if hint and all(s['id'] in hint for s in missing) and \
            ref.binding_reaches(query, patient, chosen, {**ids, **{s['id']: hint[s['id']] for s in missing}}, certainty):
        return True
    pools = []
    for s in missing:
        pool = [e for e in patient['events'] if s['concept'] in e['concepts']]
        if pool and s.get('occurrence') == 'first':      # only an event that may start first can be the first
            bound = min(e['start'][1] for e in pool)
            pool = [e for e in pool if e['start'][0] <= bound]
        elif pool and s.get('occurrence') == 'last':
            bound = max(e['start'][0] for e in pool)
            pool = [e for e in pool if e['start'][1] >= bound]
        pools.append([e['id'] for e in pool])
    for choice in itertools.product(*pools):
        if ref.binding_reaches(query, patient, chosen, {**ids, **{s['id']: e for s, e in zip(missing, choice)}}, certainty):
            return True
    return False


YEAR_MINUTES = 525960


def earlier_start_variants(cases):
    """S2's own variants of the census (named): each request whose index block places the start by a hidden first step with
    offset 0 and relates an alternatives step `after` that hidden step, again with the start a year earlier. With offset 0 the
    window's start already keeps every bound event after the hidden one, so the simplification's c1 (an implied order dropped only
    when every alternative is below the hidden concept) is exercised only when the window opens before it."""
    out = []
    for case in cases:
        ix = case.get('index') or {}
        start = ix.get('start')
        if not start or start.get('offset') != 0:
            continue
        steps = {s['id']: s for s in case['query']['steps']}
        if (steps.get(start['step']) or {}).get('occurrence') != 'first':
            continue
        if not any(r.get('kind') == 'after' and r.get('from') == start['step'] and type(steps.get(r.get('to'), {}).get('concept')) is list
                   for r in case['query']['relations']):
            continue
        out.append({**case, 'name': case['name'] + ' [start a year earlier]', 'earlier': True,
                    'index': {**ix, 'start': {**start, 'offset': -YEAR_MINUTES}}})
    return out


C1_PROBE_XS = 2       # S2's c1 probes: concepts X per request, taken in turn round the census's listed concepts


def c1_probes(cohort):
    """S2's own c1 probes (named): the page's shapes always bound an alternatives step below the index period's hidden first step by
    another relation as well (an edge from it, or a chain from a step below it), so c1's rule (an implied order dropped only when
    every alternative is below the hidden concept) is not observable through them. For each request with an index block placed by
    a hidden first step, offset 0, and one user step listing alternatives, the step is given [D, X]: D the hidden concept's
    descendant fewest events carry, X two concepts some census list names that are not below the hidden concept (taken in turn
    round them, request by request); the start a year earlier."""
    snap = cohort.snap
    seen = Counter(c for cs in snap.carried.values() for c in cs)
    listed = sorted({c for case in cohort.cases for s in case['query']['steps'] if type(s['concept']) is list for c in s['concept']})
    out = []
    for case in cohort.cases:
        start = (case.get('index') or {}).get('start')
        if not start or start.get('offset') != 0:
            continue
        steps = {s['id']: s for s in case['query']['steps']}
        hidden = steps.get(start['step']) or {}
        users = [s for s in case['query']['steps'] if s['id'] != start['step'] and s['id'] != (case['index'].get('end') or {}).get('step')]
        if hidden.get('occurrence') != 'first' or len(users) != 1 or type(users[0]['concept']) is not list:
            continue
        concept = hidden['concept']
        below = sorted((c for c, ups in snap.ancestors.items() if concept in ups and c != concept and seen.get(c)),
                       key=lambda c: (seen[c], c))
        if not below:
            continue
        others = [x for x in listed if x != concept and concept not in snap.ancestors.get(x, ())]
        k = len(out) // C1_PROBE_XS if others else 0
        for x in [others[(k * C1_PROBE_XS + j) % len(others)] for j in range(min(C1_PROBE_XS, len(others)))]:
            query = copy.deepcopy(case['query'])
            for s in query['steps']:
                if s['id'] == users[0]['id']:
                    s['concept'] = [below[0], x]
            out.append({**case, 'name': f'{case["name"]} [c1 probe: {below[0]} or {x}, start a year earlier]', 'query': query,
                        'probe': True, 'index': {**case['index'], 'start': {**start, 'offset': -YEAR_MINUTES}}})
    return out


def served_cohort(cohort, tally, fails, examples):
    """S2 on one cohort's alternatives requests without derived steps: each patient's served result (not `not_comparable`, not
    touched by excluded records, both left to S3) against `trajectory_graph.match_prepared` over the reduction, on the windows the
    store matched. Without an index block, or under one the simplification left unchanged: status, certainty, relaxations,
    completeness, reason and binding. Under one it changed (c1, c2, c3): D52d's comparison, where both are decided and the served
    one settled (status, certainty, relaxations), and the served binding checked by the reference (`binding_reaches`) on the
    unsimplified reduction. The census is joined by S2's own earlier-start variants (`earlier_start_variants`) and c1 probes
    (`c1_probes`)."""
    import d61_measure as d61
    TG, REF = tg(), code('patterns.trajectory_graph_reference')
    simp = code('index_simplify')
    snap = cohort.snap
    for case in [*cohort.cases, *earlier_start_variants(cohort.cases), *c1_probes(cohort)]:
        if is_derived(case.get('conditions')):
            tally['requests skipped: a derived step (S6)'] += 1
            continue
        if case.get('earlier'):
            tally['requests: index start a year earlier (S2 variants)'] += 1
        if case.get('probe'):
            tally['requests: c1 probes (S2 variants)'] += 1
        spec = d61.spec_of(case)
        try:
            answer, code_ = cohort.served(spec)
        except Exception as error:      # an internal error is a failure of the rule, never a skip
            fails['internal error'] += 1
            examples.append([cohort.name, case['name'], f'internal error: {type(error).__name__}: {str(error)[:160]}'])
            continue
        if answer is None:
            tally['requests refused (C1)'] += 1
            continue
        tally['requests compared'] += 1
        if any(set(VALUE_KEYS) & set(raw) for raw in ((spec.get('conditions') or {}).get('steps') or {}).values()):
            tally['requests compared with a value condition'] += 1
        tally['requests compared under an index block, ' + ('simplified' if spec.get('index') is not None and simplified(answer)
                                                            else 'not simplified' if spec.get('index') is not None else 'none')] += 1
        reduced, units, tags, kinds = reduce_request(query_micros(spec['query']), conditions_micros(spec.get('conditions')))
        pq = TG.PreparedQuery(reduced)
        wanted = wanted_of(reduced)
        windows = matched_windows(cohort, spec, answer)
        index = spec.get('index') is not None
        changed = index and simplified(answer)
        no_conditions = spec.get('conditions') is None
        ordered = alternatives_ordered(spec['query'])
        checked = 0
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            if r['status'] == 'not_comparable' or r.get('excluded_steps') or r.get('reason') in WINDOW_RULES:
                tally['patient-results skipped: not comparable or touched by excluded records (S3)'] += 1
                continue
            e = TG.match_prepared(pq, engine_patient(snap, pid, w, wanted, units, tags, kinds), trusted=True)
            if changed:
                settled = lambda x: (x['status'] in DECIDED and not (x['status'] in ('none', 'relaxed') and x.get('complete') is False)
                                     and simp.NOTE not in (x.get('note') or '').split('; '))     # noqa: E731
                if not settled(r) or not settled(e):
                    tally['patient-results skipped: simplified and not settled (D52d)'] += 1
                    continue
                same = key_of(r, False)[:3] == key_of(e, False)[:3]
                mine, theirs = binding_ids(r.get('binding')), binding_ids(e.get('binding'))
                if same and mine and mine == {k: v for k, v in theirs.items() if k in mine}:
                    tally['bindings under a simplified index block equal to the engine\'s'] += 1
                elif same and mine and checked >= BINDING_CHECKS_PER_REQUEST:
                    tally['bindings under a simplified index block differing from the engine\'s, past the per-request cap'] += 1
                elif same and mine:
                    checked += 1
                    # the simplified request may report another binding (D52d), but every one must be a match of the request as
                    # sent: one differing from the engine's is checked by the reference on the unsimplified reduction
                    tally['bindings checked by the reference under a simplified index block'] += 1
                    chosen = [x for x in reduced.get('relaxations', []) if x['id'] in (r.get('relaxations') or ())]
                    patient = engine_patient(snap, pid, w, wanted, units, tags, kinds)
                    certainty = r['status'] if r['status'] in ('exact', 'possible') else r.get('certainty')
                    if not binding_completes(REF, reduced, patient, chosen, binding_ids(r['binding']), certainty, theirs):
                        fails['a served binding under a simplified index block is no match of the request as sent'] += 1
                        if len(examples) < 20:
                            examples.append([cohort.name, case['name'], pid, 'binding', binding_ids(r['binding']), certainty])
            else:
                same = key_of(r, True) == key_of(e, True)
            tally['patient-results compared'] += 1
            if r['status'] in DECIDED:
                tally['decided patient-results'] += 1
                tally[f'status {r["status"]}'] += 1
                if index:
                    tally['under an index block'] += 1
                if no_conditions:
                    tally['on the no-conditions path'] += 1
                if r['status'] == 'exact' and ordered:
                    tally['exact with first or last on an alternatives step'] += 1
                if r['status'] == 'relaxed':
                    tally['relaxed'] += 1
                tally[f'column {column_of(case)}'] += 1
            if not same:
                fails['served differs from the engine over the reduction'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, 'served', key_of(r, not changed), 'engine', key_of(e, not changed)])


def served(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_cohorts(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples = Counter(), Counter(), []
    floors = lambda: {f: {'got': tally[f], 'bar': bar} for f, bar in S2_FLOORS.items()}     # noqa: E731
    short = lambda: any(v['got'] < v['bar'] for v in floors().values())                     # noqa: E731
    with planted(plant_of(args, 'served')):
        used, extended = extend_while_short(names, extension, node_of(args), lambda c: served_cohort(c, tally, fails, examples), short)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors(),
              'floors_short': [f for f, v in floors().items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:20],
              'skips': ['not_comparable and results touched by excluded records (S3)', 'refused requests (C1)',
                        'requests with a derived step (S6)', 'under a simplified index block, results D52d does not settle']}
    return finish(args, 'served', report, started)



# --- S3 (`coverage`): coverage and excluded records over the union, by the evaluator's own SQL --------------------------------

S3_FLOORS = {'not_comparable on alternatives requests': 50, 'not_comparable under coded only': 20,
             'gene-request patient-results with coverage checked': 200,
             'patient-results where an alternatives step admits an excluded record': 50}


def step_concepts_of(query, conditions):
    """{step: (concepts it may be bound by, value condition or None)} read from the request alone: its concept or alternatives,
    every concept a widening names (a query `widen_concept`, a conditions `widen_count` with a concept); a value step's condition
    (a value relaxation's wider condition does not change which sources record it: only the unit counts)."""
    cond_steps = (conditions or {}).get('steps') or {}
    out = {}
    for s in query['steps']:
        cs = flat(s['concept'])
        cs += [x['concept'] for x in query.get('relaxations', []) if x.get('kind') == 'widen_concept' and x.get('step') == s['id']]
        cs += [x['concept'] for x in (conditions or {}).get('relaxations') or () if x.get('step') == s['id'] and 'concept' in x]
        value = {k: cond_steps[s['id']][k] for k in VALUE_KEYS if k in cond_steps.get(s['id'], {})} or None
        out[s['id']] = (list(dict.fromkeys(cs)), value)
    return out


def evaluable_steps(query, conditions, merged):
    """The steps whose coverage the evaluator re-derives: every step but a gene step and a rise or fall (their sources are the
    gene findings' and the readings', not re-derived here; named) and a hidden step the simplification merged away (c2)."""
    cond_steps = (conditions or {}).get('steps') or {}
    return [s['id'] for s in query['steps'] if s['id'] not in merged
            and not ({'gene', 'relative'} & set(cond_steps.get(s['id'], {}))) and not any(c.startswith('gene:') for c in flat(s['concept']))]


def admits_start(scope, window, lo, hi):
    """The scope's admission of an excluded record's start (docs/execution-store.md, "Excluded records"): `within` keeps a step's
    start in the window, `from_start` after its start, `after` after its end, `any` anywhere."""
    if scope == 'within':
        return lo <= window['end'] and hi >= window['start']
    if scope == 'from_start':
        return hi >= window['start']
    if scope == 'after':
        return hi >= window['end']
    return True


def exclusion_variants(cohort):
    """S3's own requests (named): the generated cohorts' excluded records are of concepts the page never lists as alternatives
    (measurements without a unit), so S3 adds, for each concept E with excluded records, one-step requests listing [X, E] and
    [E, X] (X the rarest concept some event carries, unrelated to E) under each scope, stated and coded only, on windows of a day
    either side of each patient's excluded records (the census windows elsewhere): a step admitting an excluded record of its
    second alternative is then exercised."""
    snap = cohort.snap
    base = cohort.cases[0]
    excluded = sorted({c for c, in cohort.store.query('SELECT DISTINCT concept FROM excluded_records')})
    if not excluded:
        return []
    seen = Counter(c for (idx, eid), cs in snap.carried.items() for c in cs)
    windows = {pid: dict(w) for pid, w in base['windows'].items()}
    for idx, records in snap.excluded.items():
        pid = next(p for p, i in snap.idx.items() if i == idx)
        lo = min(r[1] for r in records)
        minute = (lo - cohort.births[pid]) // MINUTE
        windows[pid] = {'start': max(0, minute - 1440), 'end': minute + 1440}
    out = []
    for e in excluded:
        related = snap.ancestors.get(e, set()) | {e}
        xs = [c for c, n in sorted(seen.items(), key=lambda x: (x[1], x[0]))
              if c not in related and e not in snap.ancestors.get(c, set()) and not c.startswith(('gene:', 'w4:'))]
        if not xs:
            continue
        for pair in ([xs[0], e], [e, xs[0]]):
            for scope in ('any', 'within', 'from_start', 'after'):
                for coded in (False, True):
                    case = {'name': f'S3 exclusions: {pair} / {scope}' + (' / coded only' if coded else ''),
                            'query': {**base['query'], 'scope': scope,
                                      'steps': [{'id': 'A', 'concept': pair, 'occurrence': 'any'}], 'relations': [], 'relaxations': []},
                            'windows': windows}
                    if coded:
                        case['conditions'] = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}
                    out.append(case)
    return out


def coverage_cohort(cohort, tally, fails, examples, closure):
    """S3 on one cohort: for every alternatives request (derived steps included) and each patient result with a window,
    - a served `none` (any completeness) has every evaluable step covered, and no step admits an excluded record of its concepts
      (an alternative's included): such a record would have made it not comparable;
    - a served `not_comparable` by a coverage rule names exactly the uncovered evaluable steps the evaluator finds (and, when
      every step is evaluable, the same reason: NO_SOURCE_RECORDS_CONCEPT when some step no source records at all);
    - a served `not_comparable` by the excluded-records rule has some step admitting an excluded record of its concepts;
    - a served `relaxed` has no step admitting one (it would be `unresolved`).
    A step is covered when a source recording any of its concepts (an event of a kept kind carrying it through the closure; for a
    value step, such an event with a reading in its unit) has a coverage period meeting the window the store matched."""
    import d61_measure as d61
    snap = cohort.snap
    closed, missing = snap.closed_under_ancestors()
    closure[cohort.name] = {'closed': closed, 'missing_examples': missing}
    variants = exclusion_variants(cohort)
    tally['requests: S3 exclusion variants'] += len(variants)
    for case in [*cohort.cases, *variants]:
        spec = d61.spec_of(case)
        try:
            answer, code_ = cohort.served(spec)
        except Exception as error:
            fails['internal error'] += 1
            examples.append([cohort.name, case['name'], f'internal error: {type(error).__name__}: {str(error)[:160]}'])
            continue
        if answer is None:
            continue
        tally['requests checked'] += 1
        conditions = spec.get('conditions')
        kinds = tuple((conditions or {}).get('exclude_kinds') or ())
        merged = set((((answer.get('index') or {}).get('simplify') or {}).get('merged') or {}))
        query = spec['query']
        per_step = step_concepts_of(query, conditions)
        steps = evaluable_steps(query, conditions, merged)
        everything = len(steps) == len([s for s in query['steps'] if s['id'] not in merged])
        able = {sid: set().union(*[snap.sources(c, kinds, per_step[sid][1]) for c in per_step[sid][0]]) for sid in steps}
        unrecorded = [sid for sid in steps if not able[sid]]
        windows = matched_windows(cohort, spec, answer)
        scope = query.get('scope', 'any')
        gene = column_of(case) in ('G', 'GC')
        alts = [s['id'] for s in query['steps'] if type(s['concept']) is list]
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            idx = snap.idx[pid]
            periods = snap.coverage.get(idx, ())
            uncovered = [sid for sid in steps if not any(src in able[sid] and lo <= w['end'] and hi >= w['start'] for src, lo, hi in periods)]
            touched = [sid for sid in steps + [x for x in merged if x not in steps]
                       if any(set(per_step.get(sid, ((), None))[0]) & concepts and admits_start(scope, w, lo, hi)
                              for concepts, lo, hi in snap.excluded.get(idx, ()))]
            tally['patient-results checked'] += 1
            if gene and set(alts) <= set(steps):
                tally['gene-request patient-results with coverage checked'] += 1
            wrong = []
            status, reason = r['status'], r.get('reason')
            if status == 'none':
                if uncovered:
                    wrong.append(f'none, but steps {uncovered} are not covered')
                if touched:
                    wrong.append(f'none, but steps {touched} admit an excluded record of their concepts')
            elif status == 'not_comparable' and reason in COVERAGE_REASONS:
                tally['not_comparable on alternatives requests'] += 1
                if kinds:
                    tally['not_comparable under coded only'] += 1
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
            if touched and set(touched) & set(alts):
                tally['patient-results where an alternatives step admits an excluded record'] += 1
            if wrong:
                fails['served coverage or exclusion differs from the evaluator'] += 1
                if len(examples) < 20:
                    examples.append([cohort.name, case['name'], pid, status, reason, wrong])


def coverage(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_cohorts(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples, closure = Counter(), Counter(), [], {}
    floors = lambda: {f: {'got': tally[f], 'bar': bar} for f, bar in S3_FLOORS.items()}     # noqa: E731
    short = lambda: any(v['got'] < v['bar'] for v in floors().values())                     # noqa: E731
    with planted(plant_of(args, 'coverage')):
        used, extended = extend_while_short(names, extension, node_of(args),
                                            lambda c: coverage_cohort(c, tally, fails, examples, closure), short)
    report = {'cohorts': used, 'extended': extended, 'tally': dict(sorted(tally.items())), 'floors': floors(),
              'floors_short': [f for f, v in floors().items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:20],
              'source_concepts_closed_under_ancestors': closure,
              'not_re_derived': ['a gene step\'s and a rise\'s or fall\'s own sources (the gene findings\', the readings\')',
                                 'a hidden step the index simplification merged into a user step (c2)']}
    return finish(args, 'coverage', report, started)



# --- S4 (`worlds`): every world of small generated cases ----------------------------------------------------------------------

S4_FLOORS = {'cases': 8000, 'decided claims with first or last on an alternatives step': 2000, 'under an index block': 500,
             'coded only': 500, 'during from an alternatives step': 300, 'with an Nth or count step elsewhere': 500}
S4_CONCEPTS = ('x', 'y', 'z')       # D52d's tiny closure: x and y under z


def with_alternatives_drawn(rng, query, conditions):
    """D61's tiny request (`d61_measure.worlds_base`) with 1 or 2 of its counted steps (never the anchor-identical step, never a
    step with a condition entry) listing 2 or 3 of x, y and z (z the parent of x and y, so a list may hold a descendant), half of
    them `first` or `last`; and, when it has none, a `during` from an alternatives step a quarter of the time."""
    conditioned = set(((conditions or {}).get('steps') or {}))
    eligible = [st for st in query['steps'] if st['id'] != 'P' and st['id'] not in conditioned]
    if not eligible:
        return []
    picked = rng.sample(eligible, 2 if len(eligible) >= 2 and rng.random() < 0.3 else 1)
    for st in picked:
        st['concept'] = sorted(rng.sample(S4_CONCEPTS, rng.choice((2, 2, 3))))
        if rng.random() < 0.5:
            st['occurrence'] = rng.choice(('first', 'last'))
    ids = [st['id'] for st in query['steps'] if st['id'] != 'P']
    if not any(r['kind'] == 'during' for r in query['relations']) and len(ids) >= 2 and rng.random() < 0.25:
        a = picked[0]['id']
        b = rng.choice([i for i in ids if i != a])
        if 'occurrence' not in (((conditions or {}).get('steps') or {}).get(a) or {}):
            query['relations'].append({'id': 'edge:D', 'kind': 'during', 'from': a, 'to': b, 'grace': rng.randint(0, 2)})
    return [st['id'] for st in picked]


def reduced_events(patient, units):
    """The worlds' patient with U on each event carrying an alternative (the events' concepts are through the closure)."""
    return {**patient, 'events': [{**e, 'concepts': sorted(set(e['concepts']) | {u for u, alts in units.items() if alts & set(e['concepts'])})}
                                  for e in patient['events']]}


def worlds_questions(query, conditions, spec, statics, mentions, values):
    """`ask(chosen)`: the worlds question of the reduced `query` under the relaxation set `chosen` (applied to the query, so that
    D61's derived question, which takes none, reads it): D52d's anchored question, or D61's anchored derived question when the
    request has a condition or a `during`."""
    import d52_measure as d52
    import d61_measure as d61
    W = code('patterns.trajectory_graph_worlds')
    Anchored, Derived = d52.anchored_question(), d61.derived_question()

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


def check_result(result, query, ask, events, all_worlds, whole=False):
    """The claims of one served result that are false in the reduced request's worlds (D52d's `check`, with the question of each
    relaxation set from `ask`)."""
    W = code('patterns.trajectory_graph_worlds')
    by_id = {e['id']: e for e in events}
    sets = W._sets(query)
    unrelaxed = ask(())
    period = getattr(unrelaxed, 'period', None) or unrelaxed.anch.period

    def holds(question, certainty, binding, settled=True):
        free = {st: by_id.get(binding.get(st)) for st in question.free}
        if any(e is None or question.concept[st] not in e['concepts'] for st, e in free.items()):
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


def worlds_snapshot(root, label, k, patients=30, requests=20):
    """One snapshot of S4: D52d's tiny patients (with D61's measurements), D52d's index periods, D61's tiny requests with
    alternatives drawn; each request through the served path (`index_hull.narrow`, `index_simplify`, `store_conditions.match`,
    `index_simplify.apply`); each patient's result checked against every world of the reduced request and patient, over the kept
    records and, for a patient with excluded records, over the whole source. (failing, features, cases, statuses)."""
    import d52_measure as d52
    import d61_measure as d61
    import index_anchor_reference as ref
    hull, simp, ES, SC = code('index_hull'), code('index_simplify'), es(), sc()
    W = code('patterns.trajectory_graph_worlds')
    rng = random.Random(f'w4/s4/{label}/{k}')
    stress = k % 4 == 3
    ingest, statics = d52.tiny_ingest(rng, f'{k}', patients, stress)
    readings = d61.augment_measurements(random.Random(f'w4v/{label}/{k}'), ingest)
    by_id = {p['patient_id']: p for p in ingest['patients']}
    fails, features, statuses, cases = [], Counter(), Counter(), 0
    make = None
    with ES.open_store(ES.build(ingest, root / f's{k}')) as store:
        for j in range(requests):
            shape, start, end, hsteps = d52.tiny_spec(rng, stress)
            coded = rng.random() < 0.5
            query, conditions, _ = d61.worlds_base(rng, coded, hsteps)
            listed = with_alternatives_drawn(rng, query, conditions)
            if not listed:
                continue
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
            rq, units, _, _ = reduce_request(query, None)
            cond_steps = (conditions or {}).get('steps') or {}
            elsewhere = any('occurrence' in raw or 'count' in raw for raw in cond_steps.values())
            ordered = any(st.get('occurrence', 'any') != 'any' for st in query['steps'] if st['id'] in listed)
            during = any(r['kind'] == 'during' and r['from'] in listed for r in query['relations'])
            spec = (start, end, hsteps)
            for r in answer['results']:
                pid = r['patient_id']
                cases += 1
                statuses[r['status']] += 1
                p = by_id[pid]
                mentions = frozenset(e['event_id'] for e in p['events'] if e['kind'] in d52.KINDS)
                make = worlds_questions(rq, conditions, spec, statics[pid], mentions, readings[pid])
                patient = reduced_events(d52.engine_patient(p, coded), units)
                horizon = d52.horizon_of(patient, statics[pid])
                events, all_worlds = W.worlds(patient, horizon)
                wrong = check_result(r, rq, make(events, all_worlds), events, all_worlds)
                if p.get('excluded'):
                    whole = reduced_events(d52.engine_patient(p, coded, whole=True), units)
                    we, ww = W.worlds(whole, horizon)
                    wrong += [f'{x} (whole source)' for x in check_result(r, rq, make(we, ww), we, ww, whole=True)]
                decided = r['status'] in ('exact', 'possible', 'relaxed') or (r['status'] == 'none' and r.get('complete', True))
                if decided:
                    features['decided claims'] += 1
                    features['under an index block'] += 1
                    features['coded only'] += coded
                    features['decided claims with first or last on an alternatives step'] += ordered
                    features['during from an alternatives step'] += during
                    features['with an Nth or count step elsewhere'] += elsewhere
                    features['a value condition elsewhere'] += any('unit' in raw for raw in cond_steps.values())
                    features['two alternatives steps'] += len(listed) >= 2
                if wrong:
                    fails.append({'snapshot': k, 'request': j, 'patient': pid, 'shape': shape, 'status': r['status'], 'wrong': wrong})
    return fails, features, cases, statuses


def worlds_of(cases, label, quiet=True, patients=30, requests=20):
    fails, features, statuses, total, k = [], Counter(), Counter(), 0, 0
    with tempfile.TemporaryDirectory(prefix='w4-worlds-') as tmp:
        while total < cases:
            f, ft, c, st = worlds_snapshot(Path(tmp), label, k, patients, requests)
            fails += f
            features.update(ft)
            statuses.update(st)
            total += c
            k += 1
            if not quiet and k % 10 == 0:
                print(f'worlds: {total} cases, {len(fails)} failing', file=sys.stderr, flush=True)
    features['cases'] = total
    floors = {f: {'got': features[f], 'bar': bar} for f, bar in S4_FLOORS.items()}
    return {'label': label, 'cases': total, 'snapshots': k, 'statuses': dict(sorted(statuses.items())),
            'features': dict(sorted(features.items())), 'floors': floors,
            'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']],
            'failing_cases': len(fails), 'failure_total': len(fails), 'examples': fails[:10],
            'skips': ['rises and falls, and counts in the index period: not drawn, as D61\'s harness (S6 covers rises)']}


def worlds(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled)
    with planted(plant_of(args, 'worlds')):
        report = worlds_of(args.cases or (12000 if args.ruled else 2000), label, quiet=False)
    return finish(args, 'worlds', report, started)


# --- S5 (`metamorphic`): monotonicity, permutation and a descendant beside its ancestor, on every C1 request --------------------

def with_concept(spec, sid, concept):
    out = copy.deepcopy(spec)
    for s in out['query']['steps']:
        if s['id'] == sid:
            s['concept'] = concept
    return out


def all_any_unrelaxed(spec):
    """S5(i)'s requests: every step (an index block's hidden ones included) `any`, no relaxation in the query or the conditions,
    and no condition on an alternatives step (a count or a value would make the union not monotone)."""
    q, cond = spec['query'], spec.get('conditions') or {}
    alts = {s['id'] for s in q['steps'] if type(s['concept']) is list}
    return (all(s.get('occurrence', 'any') == 'any' for s in q['steps']) and not q.get('relaxations') and not cond.get('relaxations')
            and not any(sid in alts for sid in (cond.get('steps') or {})))


def result_key(r):
    return key_of(r, True)


def by_patient(answer):
    return {r['patient_id']: r for r in answer['results']}


def budget_unresolved(r):
    return r['status'] == 'unresolved' and r.get('reason') == 'SEARCH_BUDGET_EXHAUSTED'


def descendant_of(snap, concept, seen):
    """A descendant of `concept` some event carries as its own (the one most often carried, then by name), or None."""
    below = [c for c, ups in snap.ancestors.items() if concept in ups and c != concept]
    below.sort(key=lambda c: (-seen.get(c, 0), c))
    return below[0] if below and seen.get(below[0]) else None


def metamorphic_cohort(cohort, tally, fails, examples, closure):
    """S5 on one cohort: (i) monotone union, (ii) order independence, (iii) X beside a descendant of X answers as X alone."""
    import d61_measure as d61
    snap = cohort.snap
    closed, missing = snap.closed_under_ancestors()
    closure[cohort.name] = {'closed': closed, 'missing_examples': missing}
    seen = Counter()
    for idx, rows in snap.events.items():
        for row in rows:
            seen.update(snap.carried.get((idx, row[0]), ()))

    def ask(spec, what):
        try:
            return cohort.served(spec)
        except Exception as error:
            fails['internal error'] += 1
            examples.append([cohort.name, what, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
            return None, 'internal'

    def fail(rule, case, pid, *detail):
        fails[rule] += 1
        if len(examples) < 30:
            examples.append([cohort.name, case['name'], pid, rule, *detail])

    for case in cohort.cases:
        spec = d61.spec_of(case)
        answer, code_ = ask(spec, case['name'])
        if answer is None:
            continue
        tally['requests'] += 1
        mine = by_patient(answer)
        alts = [(s['id'], list(s['concept'])) for s in spec['query']['steps'] if type(s['concept']) is list]
        # (ii) the alternatives reversed (each list), and rotated by one: identical results and counts
        for how, turn in (('reversed', lambda xs: xs[::-1]), ('rotated', lambda xs: xs[1:] + xs[:1])):
            other = spec
            for sid, xs in alts:
                other = with_concept(other, sid, turn(xs))
            got, _ = ask(other, case['name'] + f' [{how}]')
            tally['(ii) permutations asked'] += 1
            if got is None or got['results'] != answer['results'] or got.get('counts') != answer.get('counts'):
                fail('(ii) a permutation changes the answer', case, None, how)
        # (i) each single alternative of each alternatives step
        if all_any_unrelaxed(spec):
            tally['(i) requests all-any, unrelaxed'] += 1
            for sid, xs in alts:
                for x in xs:
                    single, _ = ask(with_concept(spec, sid, x), case['name'] + f' [{sid}={x}]')
                    if single is None:
                        tally['(i) single-alternative requests refused'] += 1
                        continue
                    for pid, r in by_patient(single).items():
                        u = mine.get(pid)
                        if u is None:
                            continue
                        if 'not_comparable' in (r['status'], u['status']):
                            tally['(i) skipped: not_comparable on either side'] += 1
                            continue
                        if budget_unresolved(r) or budget_unresolved(u):
                            tally['(i) skipped: budget-unresolved on either side'] += 1
                            continue
                        tally['(i) patient pairs checked'] += 1
                        if r['status'] == 'exact' and u['status'] != 'exact':
                            fail('(i) exact under a single alternative, not under the list', case, pid, sid, x, u['status'])
                        if u['status'] == 'none' and u.get('complete', True) and r['status'] != 'none':
                            fail('(i) a complete none under the list, not under a single alternative', case, pid, sid, x, r['status'])
        # (iii) the step's first alternative X with a descendant of X: X's results
        for sid, xs in alts:
            x = xs[0]
            d = descendant_of(snap, x, seen)
            if d is None:
                tally['(iii) alternatives steps whose first alternative has no carried descendant'] += 1
                continue
            single, _ = ask(with_concept(spec, sid, x), case['name'] + f' [{sid}={x}]')
            pair, _ = ask(with_concept(spec, sid, [x, d]), case['name'] + f' [{sid}=[{x}, {d}]]')
            if single is None or pair is None:
                if (single is None) != (pair is None):
                    fail('(iii) X and [X, descendant] refused differently', case, None, sid, x, d)
                continue
            tally['(iii) steps checked'] += 1
            ps = by_patient(pair)
            for pid, r in by_patient(single).items():
                u = ps.get(pid)
                if u is None:
                    continue
                if 'not_comparable' in (r['status'], u['status']):
                    tally['(iii) skipped: not_comparable on either side'] += 1
                    if not closed and r['status'] != u['status']:
                        tally['(iii) coverage differs (source_concepts not closed under ancestors), named'] += 1
                    continue
                if budget_unresolved(r) or budget_unresolved(u):
                    tally['(iii) skipped: budget-unresolved on either side'] += 1
                    continue
                tally['(iii) patient pairs checked'] += 1
                if result_key(r) != result_key(u):
                    fail('(iii) [X, descendant of X] differs from X', case, pid, sid, x, d, result_key(r), result_key(u))


def metamorphic(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, fails, examples, closure = Counter(), Counter(), [], {}
    with planted(plant_of(args, 'metamorphic')):
        used, _ = extend_while_short(names, [], node_of(args), lambda c: metamorphic_cohort(c, tally, fails, examples, closure),
                                     lambda: False)
    report = {'cohorts': used, 'tally': dict(sorted(tally.items())), 'failures': dict(fails), 'failure_total': sum(fails.values()),
              'examples': examples[:30], 'source_concepts_closed_under_ancestors': closure,
              'skips': ['(i), (iii): patients not_comparable on either side', '(i), (iii): patients budget-unresolved '
                        '(SEARCH_BUDGET_EXHAUSTED) on either side', '(iii): patients whose coverage differs, when source_concepts '
                        'is not closed under ancestors (within the not_comparable skip, counted)', 'refused requests (C1)']}
    return finish(args, 'metamorphic', report, started)



# --- S6 (`differential`): the alternatives request on S against its U request on S' (W5) -----------------------------------------

S6_ROUTES = ('B', 'B1.1', 'RF', 'C', 'G', 'GC', 'CNT')
S6_PLAIN = ('febrile_seizure', 'seizure', 'dravet', 'stiripentol', 'sodium_channel_blocker', 'weight', 'status_epilepticus',
            'clobazam', 'valproate', 'antiseizure', 'myoclonic_seizure')
S6_FLOORS = {'decided (B)': 300, 'decided, beside a value condition (B1.1)': 300, 'decided, beside a rise or fall (RF)': 300,
             'decided, coded only (C)': 300, 'decided, beside a gene step (G)': 300, 'decided, beside a gene step, coded (GC)': 300,
             'decided, beside a count (CNT)': 300, 'decided, beside an Nth step': 300,
             'results the counts post-pass refines': 100, 'coupled Nth results (OCCURRENCE_TIME_COUPLED)': 100,
             'gene-coded requests': 1, 'decided, linked patients': 50}
S6_KEYS = ('status', 'certainty', 'binding', 'relaxations', 'complete', 'reason', 'uncovered_steps', 'excluded_steps',
           'relaxed_match', 'unverified_match')
DAY = 86_400_000_000


def s6_request(rng, route, plain, windows_of):
    """One drawn request of `route` (the generator of P5's development S6, `patterns/test_store_alternatives.py`'s shapes), with an
    Nth step whose concept is, half the time, one of step A's alternatives (so the alternatives step can bind its events)."""
    gc, rc, cc, es_ = code('patterns.store_conditions_gene'), code('patterns.store_conditions_relative'), \
        code('patterns.store_conditions_coded'), es()
    alts = lambda: rng.sample(plain, rng.choice((2, 2, 3, 4)))      # noqa: E731
    steps = [{'id': 'A', 'concept': alts(), 'occurrence': rng.choice(('any', 'any', 'first', 'last'))}]
    conds, relaxations = {}, []
    for sid in 'BC'[:rng.randint(0, 2)]:
        concept = alts() if rng.random() < 0.3 else rng.choice(plain)
        steps.append({'id': sid, 'concept': concept, 'occurrence': rng.choice(('any', 'any', 'first', 'last'))})
        if route != 'B' and type(concept) is str and rng.random() < 0.45:
            if rng.random() < 0.75:
                steps[-1]['concept'] = rng.choice(steps[0]['concept'])
            steps[-1]['occurrence'] = 'any'
            conds[sid] = {'occurrence': {rng.choice(('nth', 'nth_last')): rng.choice((2, 3))}}
    if rng.random() < 0.3:
        relaxations.append({'id': 'wA', 'kind': 'widen_concept', 'step': 'A', 'concept': rng.choice(plain),
                            'cost': rng.choice(('0.5', '1'))})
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
    elif conds:
        profile = es_.CONDITIONS_PROFILE_1_1
    rng.shuffle(steps)
    relations = []
    for i in range(1, len(steps)):
        a, b = steps[rng.randrange(i)]['id'], steps[i]['id']
        if rng.random() < 0.5:
            a, b = b, a
        lo = rng.choice((-200, 0, 0, 30)) * DAY
        relations.append({'id': f'R{i}', 'kind': 'after', 'from': a, 'to': b, 'min': lo, 'max': lo + rng.choice((90, 365, 1500)) * DAY})
    query = {'profile': tg().PROFILE_ID, 'scope': rng.choice(tg().SCOPES), 'steps': steps, 'relations': relations,
             'relaxations': relaxations, 'budget': rng.choice((0, '0.5', '1'))}
    conditions = None
    if profile is not None:
        conditions = {'profile': profile, 'steps': conds}
        if route in ('C', 'GC'):
            conditions['exclude_kinds'] = ['mention']
    return query, conditions, windows_of(rng)


def s6_accepted(query, conditions, known):
    """Whether a drawn request names only the snapshot's concepts and its route's `Request` accepts it."""
    es_, sc_ = es(), sc()
    if any(c not in known for s in query['steps'] for c in flat(s['concept']) if not c.startswith('gene:')):
        return False
    try:
        if conditions is None:
            es_.engine_query(query, None)
        elif conditions['profile'] in es_.CONDITIONS_PROFILES:
            es_.Request(query, conditions)
        else:
            sc_._module(conditions).Request(query, conditions)
    except ValueError:
        return False
    return True


def s6_route(query, conditions):
    """The route a request is tallied under (S6's floors)."""
    profile = (conditions or {}).get('profile')
    steps = (conditions or {}).get('steps') or {}
    if profile == code('patterns.store_conditions_gene').GENE_CODED_PROFILE:
        return 'GC'
    if profile == code('patterns.store_conditions_gene').GENE_PROFILE:
        return 'G'
    if any('relative' in raw for raw in steps.values()):
        return 'RF'
    if any('count' in raw for raw in steps.values()):
        return 'CNT'
    if (conditions or {}).get('exclude_kinds'):
        return 'C'
    if any(set(VALUE_KEYS) & set(raw) for raw in steps.values()):
        return 'B1.1'
    return 'B'


S6_LABELS = {'B': 'decided (B)', 'B1.1': 'decided, beside a value condition (B1.1)', 'RF': 'decided, beside a rise or fall (RF)',
             'C': 'decided, coded only (C)', 'G': 'decided, beside a gene step (G)', 'GC': 'decided, beside a gene step, coded (GC)',
             'CNT': 'decided, beside a count (CNT)'}


def with_parents(ingest, requests):
    """S': the ingest with one fresh concept U per (request, alternatives step), each added as a parent of every concept carrying one
    of that step's alternatives (the alternatives and their descendants); and the requests with each list replaced by its U."""
    prime = copy.deepcopy(ingest)
    anc = prime['closure']['ancestors']
    out = []
    for k, (query, conditions, windows, origin) in enumerate(requests):
        uq = copy.deepcopy(query)
        for s in uq['steps']:
            if type(s['concept']) is list:
                u = f'w4u_{k}_{s["id"]}'
                alts = set(s['concept'])
                for concept in list(anc):
                    if concept in alts or alts & set(anc[concept]):
                        anc[concept] = sorted(set(anc[concept]) | {u})
                anc[u] = []
                s['concept'] = u
        out.append(uq)
    prime['closure']['version'] = ingest['closure']['version'] + '+w4u'
    return prime, out


def with_links(ingest, plain, every=3):
    """The ingest with every `every`-th patient linked (R2-6): two of its events carrying a drawn concept, not measurements, are
    given one shared start variable (the second takes the first's start range). The generated cohorts have no linked patient."""
    out = copy.deepcopy(ingest)
    linked = []
    for k, p in enumerate(out['patients']):
        if k % every:
            continue
        pair = [e for e in p['events'] if 'end' not in e and e['kind'] != 'measurement' and set(e['concepts']) & set(plain)][:2]
        if len(pair) < 2:
            continue
        pair[1]['start'] = list(pair[0]['start'])
        for e in pair:
            e['start_var'] = 'w4.link'
        linked.append(p['patient_id'])
    return out, linked


def differential_cohort(name, path, per_route, tally, fails, examples, closure, node, tmp):
    """S6 on one cohort: its C1 requests without an index block (the census translated to the store's clock) and `per_route` drawn
    requests per route, on S and (as U requests) on S'. Both snapshots are built from the cohort's ingest with every third patient
    linked (`with_links`)."""
    gc, sp, sc_, es_ = code('patterns.store_conditions_gene'), code('store_parity'), sc(), es()
    cohort = json.loads(Path(path).read_text(encoding='utf-8'))
    ingest = gc.synthetic_ingest(cohort, series=True)
    known = set(ingest['closure']['ancestors'])
    ingest, _ = with_links(ingest, [c for c in S6_PLAIN if c in known])
    births = sp.birth_micros(cohort)
    clock = type('Clock', (), {'births': births})
    requests = []
    for which in REQUEST_SETS['page' if name == 'page' else 'seed']:
        for case in alternatives_requests(path, node, which)['cases']:
            if case.get('index') is None:
                requests.append((query_micros(case['query']), conditions_micros(case.get('conditions')),
                                 windows_micros(clock, case['windows']), 'census'))
    tests = code('patterns.test_gene_steps')
    rng = random.Random(f'w4/s6/{name}')
    plain = [c for c in S6_PLAIN if c in known]
    for route in S6_ROUTES:
        got = tries = 0
        while got < per_route and tries < per_route * 50:
            tries += 1
            q, c, w = s6_request(rng, route, plain, lambda r: tests.windows_for(r, ingest))
            if s6_accepted(q, c, known):
                requests.append((q, c, w, 'drawn'))
                got += 1
    prime, u_queries = with_parents(ingest, requests)
    root = Path(tmp) / f's6-{name}'
    S = es_.open_store(es_.build(ingest, root / 's'), verify='content')
    SP = es_.open_store(es_.build(prime, root / 'sp'), verify='content')
    try:
        snap = Snapshot(S)
        closed, missing = Snapshot(SP).closed_under_ancestors()
        closure[name] = {'closed': closed, 'missing_examples': missing}
        linked = {pid for pid, idx in snap.idx.items() if idx in snap.linked}
        for (query, conditions, windows, origin), uq in zip(requests, u_queries):
            route = s6_route(query, conditions)
            tally[f'requests ({origin}, {route})'] += 1
            if route == 'GC':
                tally['gene-coded requests'] += 1
            try:
                a = sc_.match(S, query, windows, conditions=conditions)
            except ValueError as error:
                tally[f'refused on S ({str(error).split(":")[0]})'] += 1
                try:
                    sc_.match(SP, uq, windows, conditions=conditions)
                    fails['refused on S only'] += 1
                    examples.append([name, origin, route, 'refused on S only', str(error)[:160]])
                except ValueError:
                    pass
                continue
            except Exception as error:
                fails['internal error'] += 1
                examples.append([name, origin, route, f'internal error: {type(error).__name__}: {str(error)[:160]}'])
                continue
            b = sc_.match(SP, uq, windows, conditions=conditions)
            tally['results the counts post-pass refines'] += ((a.get('derived_steps') or {}).get('count_refinement') or {}).get('refined', 0)
            nth = [sid for sid, raw in ((conditions or {}).get('steps') or {}).items() if 'occurrence' in raw]
            steps = {s['id']: s for s in query['steps']}
            coupled = any(steps[sid]['concept'] in {c for s in query['steps'] if type(s['concept']) is list for c in s['concept']}
                          for sid in nth if type(steps[sid]['concept']) is str)
            for x, y in zip(a['results'], b['results'], strict=True):
                pid = x['patient_id']
                if any(x.get(k) != y.get(k) for k in S6_KEYS):
                    if 'not_comparable' in (x['status'], y['status']) and not closed:
                        tally['not_comparable differences named (source_concepts not closed under ancestors)'] += 1
                        continue
                    fails['the alternatives request on S differs from its U request on S\''] += 1
                    if len(examples) < 20:
                        examples.append([name, origin, route, pid, {k: x.get(k) for k in S6_KEYS if x.get(k) != y.get(k)},
                                         {k: y.get(k) for k in S6_KEYS if x.get(k) != y.get(k)}])
                tally[f'patient-results compared ({route})'] += 1
                if coupled and x.get('reason') == 'OCCURRENCE_TIME_COUPLED':
                    tally['coupled Nth results (OCCURRENCE_TIME_COUPLED)'] += 1
                if x['status'] in DECIDED:
                    tally[S6_LABELS[route]] += 1
                    if nth:
                        tally['decided, beside an Nth step'] += 1
                    if pid in linked:
                        tally['decided, linked patients'] += 1
    finally:
        S.close()
        SP.close()
        es_.close_pools()


def differential(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    extension = check_cohorts(cohorts_of(args.extension), args.ruled) if args.extension else []
    tally, fails, examples, closure = Counter(), Counter(), [], {}
    floors = lambda: {f: {'got': tally[f], 'bar': bar} for f, bar in S6_FLOORS.items()}     # noqa: E731
    short = lambda: any(v['got'] < v['bar'] for v in floors().values())                     # noqa: E731
    per_route = args.per_route or 40
    used, extended = [], []
    e0 = code('e0_measure')
    with planted(plant_of(args, 'differential')), tempfile.TemporaryDirectory(prefix='w4-s6-') as tmp:
        for name in [*names, *extension]:
            if name in extension and not short():
                break
            path = page_cohort() if name == 'page' else Path(tmp) / f'cohort-{name}.json'
            if name != 'page':
                e0.generate(int(name), path)
            differential_cohort(str(name), path, per_route, tally, fails, examples, closure, node_of(args), tmp)
            used.append(str(name))
            if name in extension:
                extended.append(str(name))
    report = {'cohorts': used, 'extended': extended, 'per_route': per_route, 'tally': dict(sorted(tally.items())),
              'floors': floors(), 'floors_short': [f for f, v in floors().items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:20], 'source_concepts_closed_under_ancestors': closure,
              'skips': ['C1 requests with an index block (S2 covers the narrowing; sc.match has none)',
                        'not_comparable differences, only when source_concepts is not closed under ancestors (named, counted)']}
    return finish(args, 'differential', report, started)



# --- B1 (`unchanged`): every answer the page can send today, byte-identical with the merge base's ---------------------------------

def f_shapes(spec):
    """The F1-F7 shapes a request has (plan 4): the tool re-counts them over the census and the templates (0 each)."""
    query, conditions, index = spec['query'], spec.get('conditions') or {}, spec.get('index')
    hidden = {x['step'] for x in ((index or {}).get('start'), (index or {}).get('end')) if isinstance(x, dict)} if index else set()
    steps = conditions.get('steps') or {}
    relaxations = [*query.get('relaxations', []), *(conditions.get('relaxations') or [])]
    costs = [x.get('cost') for x in relaxations if 'cost' in x]
    out = []
    if any(set(VALUE_KEYS) & set(steps.get(h) or {}) for h in hidden):
        out.append('F1')
    if index and any(isinstance(raw.get('count'), dict) and raw['count'].get('within') == 'window' for raw in steps.values()):
        out.append('F2')
    if any(x.get('step') in hidden for x in (conditions.get('relaxations') or [])):
        out.append('F3')
    if any(x.get('kind') == 'widen_concept' and x.get('step') in hidden for x in query.get('relaxations', [])):
        out.append('F4')
    if any(type(c) is int and c < 0 for c in costs):
        out.append('F5')
    if 'relations' not in query:
        out.append('F6')
    if any(isinstance(c, str) and any(ch.isdigit() and not ch.isascii() for ch in c) for c in costs):
        out.append('F7')
    return out


def unchanged(args):
    """B1: D61's rule 1 with the amendment (plan 2.7), on the page census (994 requests) and the 9 templates on the page cohort and
    each seed, `partial` off and on, at each request's own search budget and at the hosted 1,000, against the merge base's answers
    (a child process importing the merge base's code: `--base`, or a temporary worktree of the merge base). The F shapes are
    re-counted (0 each)."""
    import d61_measure as d61
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    with planted(plant_of(args, 'unchanged')), tempfile.TemporaryDirectory(prefix='w4-unchanged-') as tmp, \
            contextlib.ExitStack() as stack:
        if args.base:
            base_root, base = Path(args.base), 'given'
        else:
            base, why = d61.merge_base()
            if base is None:
                raise SystemExit(f'unchanged: {why}')
            base_root = stack.enter_context(d61.base_checkout(base))
        census = d61.Cohorts(names, node, 'census', Path(tmp) / 'census')     # the page's census; each seed's templates
        templates = d61.Cohorts(['page'], node, 'templates', Path(tmp) / 'templates') if 'page' in names else None
        try:
            items = census.items + ([('page templates', served, cases) for _, served, cases in templates.items] if templates else [])
            shapes = Counter()
            for _, _, cases in items:
                for case in cases:
                    shapes.update(f_shapes(d61.spec_of(case)))
            report = {'cohorts': [str(n) for n in names], 'base': {'commit': base, 'root': str(base_root)},
                      'f_shapes': {f'F{k}': shapes[f'F{k}'] for k in range(1, 8)}}
            paths = {name: str(served.store.cohort_path) for name, served, _ in items}
            total = 0
            for key, budget in (('own_budget', None), ('hosted_budget', HOSTED_SEARCH_BUDGET)):
                digests = d61.base_digests(base_root, {name: cases for name, _, cases in items}, paths, budget)
                report[key] = d61.unchanged_of(items, digests, budget)
                total += report[key]['failure_total']
        finally:
            census.close()
            if templates:
                templates.close()
    report['failure_total'] = total + sum(report['f_shapes'].values())
    report['failures'] = {k: report[k]['failures'] for k in ('own_budget', 'hosted_budget')}
    report['skips'] = []
    return finish(args, 'unchanged', report, started)



# --- C1, C2 (`census`): the alternatives census through the page's translator; page parity ---------------------------------------

REFUSAL_BY = {'ALTERNATIVES_WITH_CONDITION': 'store', 'INDEX_ALTERNATIVES_UNSUPPORTED': 'store', 'RESERVED_CONCEPT_PREFIX': 'store',
              'TOO_MANY_ALTERNATIVES': 'server'}
TEMPLATE_NAMES = ('sequence', 'tree', 'graph', 'frequency')    # as the census names them: '<t> template with <step> as <k> alternatives'
Q22_CELLS = {'B': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'), 'RF': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'),
             'C': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'), 'G': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'),
             'GC': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'),
             'CNT': ('A', 'R:ALTERNATIVES_WITH_CONDITION@condition-on-step'), 'PT': ('A',),
             'IX': ('A', 'R:INDEX_ALTERNATIVES_UNSUPPORTED@hidden-step'), 'BR': ('A', 'NO@gene-or-measure', 'NO@count-or-nth')}
PROFILE_OF = {'B': 'execution-store-conditions-1.1', 'RF': 'execution-store-conditions-1.2', 'C': 'execution-store-conditions-1.3',
              'G': 'execution-store-conditions-gene-1.0', 'GC': 'execution-store-conditions-gene-coded-1.0'}
GENE_STEP = {'id': 'G', 'concept': 'gene:SCN1A'}


def predicted(spec):
    """The refusal C1 predicts for a request, read from the request alone (None: answered): a condition entry on a step listing
    alternatives, or a gene alternative (ALTERNATIVES_WITH_CONDITION); an index block's hidden step with a list
    (INDEX_ALTERNATIVES_UNSUPPORTED); a concept beginning `any-of:` in a request with a list (RESERVED_CONCEPT_PREFIX)."""
    query, conditions, index = spec['query'], spec.get('conditions') or {}, spec.get('index') or {}
    alts = {s['id']: s['concept'] for s in query['steps'] if type(s['concept']) is list}
    if not alts:
        return None
    hidden = {x['step'] for x in (index.get('start'), index.get('end')) if isinstance(x, dict)}
    if hidden & set(alts):
        return 'INDEX_ALTERNATIVES_UNSUPPORTED'
    named = [c for s in query['steps'] for c in flat(s['concept'])]
    named += [x.get('concept') for x in [*query.get('relaxations', []), *(conditions.get('relaxations') or [])] if isinstance(x, dict)]
    if any(type(c) is str and c.startswith('any-of:') for c in named):
        return 'RESERVED_CONCEPT_PREFIX'
    if set(alts) & set(conditions.get('steps') or {}) or any(c.startswith('gene:') for cs in alts.values() for c in cs):
        return 'ALTERNATIVES_WITH_CONDITION'
    return None


def hosted_refusal(spec):
    """`server.check_size`'s hosted refusal of a request, or None."""
    server = code('server')
    try:
        server.check_size(spec, hosted=True)
    except server.SizeError as error:
        return str(error)
    return None


def handmade(base):
    """One request per refusal code under W, on each route it applies to (C1's last item; Q22's R cells): built on a census case's
    windows. (name, column, spec, code)."""
    windows = base['windows']
    P = 'trajectory-graph-1.0'

    def spec(steps, relations=(), conditions=None, index=None, profile=None):
        out = {'query': {'profile': P, 'scope': 'any', 'steps': steps, 'relations': list(relations), 'relaxations': [], 'budget': '0'},
               'windows': windows}
        if conditions is not None or profile is not None:
            out['conditions'] = {'profile': profile, 'steps': conditions or {}}
        if index is not None:
            out['index'] = index
        return out
    after = {'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'M', 'min': 0}
    out = []
    gene_cond = {'gene': dict(code('patterns.store_conditions_gene').GENE_SPEC)}
    for col in ('B', 'RF', 'C', 'G', 'GC'):
        steps = [{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': ['weight', 'height']}]
        conds = {'M': {'unit': 'kg', 'ge': '15'}}
        if col in ('G', 'GC'):
            steps.append(dict(GENE_STEP))
            conds['G'] = gene_cond
        s = spec(steps, [after], conds, profile=PROFILE_OF[col])
        if col in ('C', 'GC'):
            s['conditions']['exclude_kinds'] = ['mention']
        out.append((f'Q22 {col}: a value condition on an alternatives step', col, s, 'ALTERNATIVES_WITH_CONDITION'))
    out.append(('Q22 CNT: a count on an alternatives step', 'CNT',
                spec([{'id': 'A', 'concept': ['seizure', 'febrile_seizure']}, {'id': 'M', 'concept': 'sodium_channel_blocker'}], [after],
                     {'A': {'count': {'at_least': 2, 'within': 'window'}}}, profile=PROFILE_OF['B']), 'ALTERNATIVES_WITH_CONDITION'))
    out.append(('Q22 CNT: an Nth occurrence on an alternatives step', 'CNT',
                spec([{'id': 'A', 'concept': ['seizure', 'febrile_seizure']}, {'id': 'M', 'concept': 'sodium_channel_blocker'}], [after],
                     {'A': {'occurrence': {'nth': 2}}}, profile=PROFILE_OF['B']), 'ALTERNATIVES_WITH_CONDITION'))
    out.append(('Q22 G: gene alternatives', 'G',
                spec([{'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': ['gene:SCN1A', 'gene:CDKL5']}], [after],
                     {'M': gene_cond}, profile=PROFILE_OF['G']), 'ALTERNATIVES_WITH_CONDITION'))
    out.append(('Q22 IX: a hidden step listing alternatives', 'IX',
                {**spec([{'id': 'A', 'concept': 'seizure'}, {'id': 'H', 'concept': ['seizure', 'febrile_seizure'], 'occurrence': 'first'}],
                        [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'A', 'min': 0}]),
                 'index': {'rule': 'index_anchor_v1', 'start': {'step': 'H', 'offset': 0}, 'end': {'step': 'H', 'offset': 525960}}},
                'INDEX_ALTERNATIVES_UNSUPPORTED'))
    for col, profile in (('B', None), ('C', PROFILE_OF['C']), ('G', PROFILE_OF['G'])):
        steps = [{'id': 'A', 'concept': ['seizure', 'any-of:' + '0' * 64]}, {'id': 'M', 'concept': 'sodium_channel_blocker'}]
        conds = None
        if col == 'G':
            steps.append(dict(GENE_STEP))
            conds = {'G': gene_cond}
        s = spec(steps, [after], conds, profile=profile)
        if col == 'C':
            s['conditions']['exclude_kinds'] = ['mention']
        out.append((f'R2-4 {col}: a reserved any-of: concept beside a list', col, s, 'RESERVED_CONCEPT_PREFIX'))
    many = [f'c{k}' for k in range(9)]
    out.append(('hosted: 9 alternatives in a step', 'hosted', spec([{'id': 'A', 'concept': many}]), 'TOO_MANY_ALTERNATIVES'))
    out.append(('hosted: 17 alternatives in a request', 'hosted',
                spec([{'id': 'A', 'concept': many[:8]}, {'id': 'B', 'concept': [f'd{k}' for k in range(8)]},
                      {'id': 'C', 'concept': ['e0', 'e1']}]), 'TOO_MANY_ALTERNATIVES'))
    return out


def node_test(node, script, require=None):
    """(exit code, last line of output) of one of the page's node tests (C2), optionally with a `--require` preload."""
    args = [node] + (['--require', str(require)] if require else []) + [str(ROOT / 'demos/mockups' / script)]
    env = {**os.environ, 'NODE': node, 'PATH': os.pathsep.join([str(Path(sys.executable).parent), os.environ.get('PATH', '')])}
    done = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, env=env)
    lines = (done.stdout + done.stderr).strip().splitlines()
    return done.returncode, (lines[-1] if lines else '')[:300]


PAGE_FIRST_ONLY = r"""
// w4_measure --plant page_first_only: the page's own candidates read a step's first alternative only (C2's planted miss).
const fs = require('fs');
const read = fs.readFileSync;
const swaps = [[": stepConcepts(n);\n    const evs", ": [n.concept];\n    const evs"],
               ["hasOr(n) ? i => stepConcepts(n).some(", "hasOr(n) ? i => [n.concept].some("]];
fs.readFileSync = function (file, ...rest) {
  const out = read.call(this, file, ...rest);
  if (typeof file === 'string' && file.endsWith('trajectory/app.js') && typeof out === 'string') {
    let text = out;
    for (const [a, b] of swaps) {
      if (!text.includes(a)) throw new Error('page_first_only: app.js no longer holds ' + JSON.stringify(a));
      text = text.replace(a, b);
    }
    return text;
  }
  return out;
};
"""


def census_cohort(cohort, tally, fails, examples, cells, templates, partials):
    import d61_measure as d61
    validator = code('jsonschema').Draft202012Validator(json.loads((ROOT / 'schemas/served-request.schema.json').read_text()))
    tally['requests sent twice, asked once'] += getattr(cohort, 'duplicates', 0)
    for code_ in cohort.refusals.values():
        tally[f'refused by the page translator, by name ({code_})'] += 1
    for case in cohort.cases:
        spec = d61.spec_of(case)
        tally['requests (distinct)'] += 1
        for body in (spec, {**spec, 'partial': True}):
            if next(iter(validator.iter_errors(body)), None) is not None:
                fails['a body does not fit the 1.1.0 schema'] += 1
                examples.append([cohort.name, case['name'], 'schema', next(iter(validator.iter_errors(body))).message[:160]])
                break
        hosted = hosted_refusal(spec)
        if hosted:
            tally[f'hosted refusal {hosted}'] += 1
            if hosted != 'TOO_MANY_ALTERNATIVES' and hosted_refusal(first_alternative(spec)) != hosted:
                fails['refused by the hosted caps with another code than its single-alternative form'] += 1
                examples.append([cohort.name, case['name'], 'hosted', hosted])
        want = predicted(spec)
        try:
            answer, got = cohort.served(spec)
        except Exception as error:
            fails['internal error'] += 1
            examples.append([cohort.name, case['name'], f'internal error: {type(error).__name__}: {str(error)[:160]}'])
            continue
        if got != want and want is None and got not in REFUSAL_BY:
            # a refusal W does not add: the request's single-alternative form (each list cut to its first) is refused alike
            try:
                _, single = cohort.served(first_alternative(spec))
            except Exception:
                single = 'internal'
            if single == got:
                tally[f'refused as its single-alternative form ({got})'] += 1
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
        col = column_of(case)
        cells[(col, 'A')] += 1
        if counted(case):
            cells[('CNT', 'A')] += 1
        if spec.get('index') is not None:
            cells[('IX', 'A')] += 1
        if cohort.name == 'page':
            cells[('BR', 'A')] += 1
            for t in TEMPLATE_NAMES:
                if re.match(rf'{t} template with [A-Z] as \d+ alternatives \|', case['name']):
                    templates[t].append(case['name'])
        steps = (spec.get('conditions') or {}).get('steps') or {}
        for s in spec['query']['steps']:
            if type(s['concept']) is list:
                raw = steps.get(s['id']) or {}
                if any(c.startswith('gene:') for c in s['concept']) or set(VALUE_KEYS) & set(raw):
                    tally['page-sent lists on a gene or measurement step (BR NO, 0 expected)'] += 1
                if 'count' in raw or 'occurrence' in raw:
                    tally['page-sent lists on a count or Nth step (BR NO, 0 expected)'] += 1
        partial_wanted = cohort.name == 'page' and (' template with ' in case['name'] or case['name'].startswith('blank chain of '))
        if partial_wanted:
            flagged, refused = cohort.served({**spec, 'partial': True})
            if refused:
                fails['refused with partial'] += 1
                continue
            cells[('PT', 'A')] += 1
            partials.append({'name': case['name'], 'partial_counts': flagged.get('partial_counts'),
                             'partial_stopped': flagged.get('partial_stopped'), 'partial_ms': flagged.get('partial_ms')})
    if cohort.name == 'page' or not cells.get(('handmade', cohort.name)):
        for name, col, spec, want in handmade(cohort.cases[0]):
            if col == 'hosted':
                got, by = hosted_refusal(spec), 'server'
            else:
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
            elif col != 'hosted':
                cells[(col, 'R')] += 1
        cells[('handmade', cohort.name)] = 1


def census(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    tally, fails, examples, cells, templates, partials = Counter(), Counter(), [], Counter(), defaultdict(list), []
    plant = plant_of(args, 'census')
    with planted(plant if plant != 'page_first_only' else None):
        used, _ = extend_while_short(names, [], node, lambda c: census_cohort(c, tally, fails, examples, cells, templates, partials),
                                     lambda: False)
    # Q22: every cell exercised (A: answered alternatives requests in the column; R: the hand-made refusal; BR's NO cells by
    # test_query_surface.cjs, below, and no page-sent list on such a step).
    q22 = {}
    for col, verdicts in Q22_CELLS.items():
        q22[col] = {v: (cells[(col, 'A')] if v == 'A' else cells[(col, 'R')] if v.startswith('R:') else None) for v in verdicts}
    unexercised = [f'{col} {v}' for col, vs in q22.items() for v, n in vs.items() if n is not None and n == 0]
    for t in TEMPLATE_NAMES:
        if 'page' in used and not templates.get(t):
            fails[f'the {t} template is not answered with alternatives on its medicine step'] += 1
    for key in ('page-sent lists on a gene or measurement step (BR NO, 0 expected)', 'page-sent lists on a count or Nth step (BR NO, 0 expected)'):
        if tally[key]:
            fails[key] += tally[key]
    # C2: page parity, each node test passing; the planted page union reading the first alternative only fails parity.
    parity = {}
    with tempfile.TemporaryDirectory(prefix='w4-c2-') as tmp:
        preload = None
        if plant == 'page_first_only':
            preload = Path(tmp) / 'page_first_only.cjs'
            preload.write_text(PAGE_FIRST_ONLY)
        for script in ('test_store_parity.cjs', 'test_engine_parity.cjs', 'test_query_surface.cjs'):
            rc_, last = node_test(node, script, preload)
            parity[script] = {'exit': rc_, 'last_line': last}
            if rc_ != 0:
                fails[f'C2: {script} fails'] += 1
    import d61_measure as d61
    base, why = d61.merge_base()
    g1 = d61.scope_w4_of(d61.changed_paths(base)) if base else {'error': why, 'failure_total': 1}
    report = {'cohorts': used, 'tally': dict(sorted(tally.items())), 'q22_cells': q22, 'q22_unexercised': unexercised,
              'templates_answered_with_alternatives': {t: sorted(templates.get(t, [])) for t in TEMPLATE_NAMES},
              'partials': {'asked': len(partials), 'stopped': sum(1 for p in partials if p['partial_stopped']),
                           'partial_ms_max': max((p['partial_ms'] or 0 for p in partials), default=0)},
              'c2_parity': parity, 'failures': dict(fails), 'failure_total': sum(fails.values()) + len(unexercised),
              'examples': examples[:20],
              'g1_scope': g1, 'skips': []}
    report['failure_total'] += (g1 or {}).get('failure_total', 0)
    return finish(args, 'census', report, started)



# --- L1-L3 and M1's in-process side (`speed`): under the bench lock (the caller's), refused when the machine is loaded ------------

SPEED_ORDER = ('base', 'branch', 'branch', 'base')
SPEED_WARMUP = 1
GRAPH_OR = 'hosted: graph with B as 2 alternatives | stated findings'
I2_GRAPH = 'hosted: graph plus a sixth step, end placed by an event | stated findings'


def answer_digest(answer):
    """M1 (4): the sha256 of an answer's results and counts, no context (the image step computes the hosted answer's digest by this
    same function); a partial answer's by `d61_measure.partial_digest`."""
    body = {'results': answer['results'], 'counts': answer['counts']}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def adversarial_request(windows, steps=8, relaxations=6):
    """I2's adversarial shape (reported, not barred; its kill at 2 s is tested in `test_server_access.py`): `steps` seizure steps
    chained by `after` 1 to 2 days, tiny-cost relaxations on the first edges, at the hosted search budget."""
    day = 1440
    return {'query': {'profile': 'trajectory-graph-1.0', 'scope': 'any',
                      'steps': [{'id': f'S{i}', 'concept': 'seizure', 'occurrence': 'any'} for i in range(steps)],
                      'relations': [{'id': f'edge:{i}', 'kind': 'after', 'from': f'S{i}', 'to': f'S{i + 1}', 'min': day, 'max': 2 * day}
                                    for i in range(steps - 1)],
                      'relaxations': [{'id': f'gap:{i}', 'kind': 'extend_max', 'relation': f'edge:{i}', 'max': 5 * day, 'cost': '0.01'}
                                      for i in range(relaxations)],
                      'budget': '1', 'search_budget': HOSTED_SEARCH_BUDGET}, 'windows': windows}


F_CODES = {'F1': ('INDEX_STEP_VALUE_CONDITION_UNSUPPORTED', 'server'), 'F2': ('INDEX_WINDOW_COUNT_UNSUPPORTED', 'server'),
           'F3': ('INDEX_STEP_RELAXATION_UNSUPPORTED', 'server'), 'F4': ('INDEX_STEP_RELAXATION_UNSUPPORTED', 'server'),
           'F5': ('INVALID_COST', 'store'), 'F6': ('RELATIONS_REQUIRED', 'server'), 'F7': ('INVALID_COST', 'store')}


def f_requests(windows):
    """M1 (6): one request per F shape (plan 4), {F: (body, code, by)}, on `windows` (the cohort's, minutes from birth). The image
    step posts each and expects 400 with the code and `by`; a test runs them in process."""
    P, H = 'trajectory-graph-1.0', '@index_start'

    def body(steps, relations, conditions=None, relaxations=(), index=None, budget='0'):
        out = {'query': {'profile': P, 'scope': 'any', 'steps': steps, 'relations': relations, 'relaxations': list(relaxations),
                         'budget': budget}, 'windows': windows}
        if conditions is not None:
            out['conditions'] = conditions
        if index is not None:
            out['index'] = index
        return out
    start = {'rule': 'index_anchor_v1', 'start': {'step': H, 'offset': 0}, 'end': None}
    scope = {'id': 'index:scope-start:X', 'kind': 'after', 'from': H, 'to': 'X', 'min': 0}
    out = {
        'F1': body([{'id': 'X', 'concept': 'seizure'}, {'id': '@index_end', 'concept': 'weight', 'occurrence': 'first'}],
                   [{'id': 'r', 'kind': 'after', 'from': 'X', 'to': '@index_end', 'min': 0},
                    {'id': 'index:followed', 'kind': 'after', 'from': '@index_end', 'to': 'END', 'min': 0}],
                   {'profile': 'execution-store-conditions-1.1', 'steps': {'@index_end': {'unit': 'kg', 'ge': '15'}}},
                   index={'rule': 'index_anchor_v1', 'start': None, 'end': {'step': '@index_end', 'offset': 0}}),
        'F2': body([{'id': H, 'concept': 'dravet', 'occurrence': 'first'}, {'id': 'X', 'concept': 'seizure'}], [scope],
                   {'profile': 'execution-store-conditions-1.3', 'steps': {'X': {'count': {'at_least': 3, 'within': 'window'}}},
                    'exclude_kinds': ['mention']}, index=start),
        'F3': body([{'id': H, 'concept': 'dravet', 'occurrence': 'first'}, {'id': 'X', 'concept': 'seizure'}], [scope],
                   {'profile': 'execution-store-conditions-1.1', 'steps': {},
                    'relaxations': [{'id': 'c', 'kind': 'widen_count', 'step': H, 'cost': '0.5', 'at_least': 1}]},
                   index=start, budget='1'),
        'F4': body([{'id': H, 'concept': 'dravet', 'occurrence': 'first'}, {'id': 'X', 'concept': 'seizure'}], [scope],
                   relaxations=[{'id': f'node:{H}', 'kind': 'widen_concept', 'step': H, 'concept': 'dee', 'cost': '0.5'}],
                   index=start, budget='1'),
        'F5': body([{'id': 'A', 'concept': 'seizure'}, {'id': 'B', 'concept': 'dravet'}],
                   [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 1440}],
                   relaxations=[{'id': 'x', 'kind': 'extend_max', 'relation': 'r', 'max': 2880, 'cost': -1}], budget='1'),
        'F6': body([{'id': 'A', 'concept': 'seizure'}], []),
        'F7': body([{'id': 'A', 'concept': 'seizure'}, {'id': 'B', 'concept': 'dravet'}],
                   [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 1440}],
                   relaxations=[{'id': 'x', 'kind': 'extend_max', 'relation': 'r', 'max': 2880, 'cost': '\u0661'}], budget='1')}
    del out['F6']['query']['relations']
    return {k: (v, *F_CODES[k]) for k, v in out.items()}


def first_alternative(spec, k=0):
    """A request's single-alternative form: each list replaced by its first alternative (L2's reported ratio), or by its `k`th
    (taken round the list)."""
    out = copy.deepcopy(spec)
    for s in out['query']['steps']:
        if type(s['concept']) is list:
            s['concept'] = s['concept'][k % len(s['concept'])]
    return out


def list_width(spec):
    return max((len(s['concept']) for s in spec['query']['steps'] if type(s['concept']) is list), default=0)


def stack_plant(name):
    """An ExitStack holding the planted miss `name` (None: nothing) until it is closed."""
    stack = contextlib.ExitStack()
    stack.enter_context(planted(name))
    return stack


def _speed(inp, out):
    """A child of `speed`: one fresh process over the page cohort, importing the code at `root` (its path first, asserted). `l1`: each
    census request, warm, at its own search budget and at the hosted 1,000, with `partial`, `repeats` times; with `l2` (the branch
    only): each alternatives request at 1,000 without `partial` and each of its single-alternative forms, interleaved, `repeats`
    times (with `plant` in force, if any); with `slow`: the slow set's single forms, `repeats` times; Graph with "or" and `partial` with each sub-request timed (`store_partial.parts` wrapped in this process only), and the
    adversarial shape once."""
    import d61_measure as d61
    data = json.loads(Path(inp).read_text())
    root = Path(data['root']).resolve()
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import store_trajectory
    assert Path(store_trajectory.__file__).resolve().is_relative_to(root), 'the code at root was not the code imported'
    lattice = importlib.import_module('patterns.store_partial')
    assert Path(lattice.__file__).resolve().is_relative_to(root), 'the partial at root was not the one imported'
    store = store_trajectory.TrajectoryStore(cohort=data['cohort'], root=Path(data['tmp'])).start()
    status = store.status()
    assert status.get('available'), status

    def call(spec):
        try:
            return store.match(spec)
        except store_trajectory.RequestError:
            return None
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
    if data.get('slow'):
        # L2's slow set (amended at STOP 7, review A3): its requests' single-alternative forms only (no list, so the merge base
        # answers them too), warm, `repeats` times: the merge base's medians fix each slow request's group and limit.
        sforms = {c['name']: [first_alternative(d61.clamp_budget(d61.spec_of(c), HOSTED_SEARCH_BUDGET), k)
                              for k in range(list_width(d61.spec_of(c)))] for c in data['slow']}
        for forms_ in sforms.values():
            for form in forms_:
                call(form)
        slow_times = {name: [[] for _ in forms_] for name, forms_ in sforms.items()}
        for _ in range(data['repeats']):
            for name, forms_ in sforms.items():
                for k, form in enumerate(forms_):
                    answer = call(form)
                    slow_times[name][k].append(None if answer is None else answer['elapsed_ms'])
        result['slow_forms'] = slow_times
    if data.get('l2'):
        # Each request and every one of its single-alternative forms (`first_alternative(spec, k)`), in this process and with the
        # same repeats, interleaved (L2 as amended at STOP 7). A planted miss (`plant`, speed's only) is in force for the timings.
        l2, each = {}, {}
        specs = {c['name']: d61.clamp_budget(d61.spec_of(c), HOSTED_SEARCH_BUDGET) for c in data['l2']}
        forms = {name: [first_alternative(spec, k) for k in range(list_width(spec))] for name, spec in specs.items()}
        slowed = stack_plant(data.get('plant'))
        for name, spec in specs.items():
            call(spec)
            for form in forms[name]:
                call(form)
        for _ in range(data['repeats']):
            for name, spec in specs.items():
                answer = call(spec)
                l2.setdefault(name, []).append(None if answer is None else answer['elapsed_ms'])
                times = each.setdefault(name, [[] for _ in forms[name]])
                for k, form in enumerate(forms[name]):
                    answer = call(form)
                    times[k].append(None if answer is None else answer['elapsed_ms'])
        ratio = {name: times[0] for name, times in each.items() if times}
        graph = {**specs[data['graph_or']], 'partial': True}
        original, runs, wrapped = lattice.parts, [], []

        def timed_parts(run, *rest, **kw):
            def timed_run(*a, **k):
                t0 = time.perf_counter()
                try:
                    return run(*a, **k)
                finally:
                    runs.append((t0, time.perf_counter()))
            return original(timed_run, *rest, **kw)
        lattice.parts = timed_parts
        try:
            for _ in range(data['repeats']):
                runs.clear()
                began = time.perf_counter()
                answer = store.match(graph)
                wall = time.perf_counter() - began
                wrapped.append({'elapsed_ms': answer['elapsed_ms'], 'partial_ms': answer.get('partial_ms'),
                                'partial_requests': answer.get('partial_requests'), 'partial_stopped': answer.get('partial_stopped'),
                                'subs_s': [b - a for a, b in runs], 'outside_s': wall - sum(b - a for a, b in runs)})
        finally:
            lattice.parts = original
        slowed.close()
        digests = {}
        for name in data['hosted']:
            answer = call(specs[name])
            digests[name] = None if answer is None else {'digest': answer_digest(answer)}
        flagged = store.match(graph)
        digests[data['graph_or'] + ' | partial'] = {'digest': d61.partial_digest(flagged), 'stopped': flagged.get('partial_stopped'),
                                                    'main_digest': answer_digest(d61.strip_partial(flagged))}
        began = time.perf_counter()
        adversarial = call(adversarial_request(data['adversarial_windows']))
        result.update(l2=l2, single_alternative=ratio, each_single_alternative=each, graph_or_partial=wrapped, hosted_digests=digests,
                      adversarial={'elapsed_ms': None if adversarial is None else adversarial['elapsed_ms'],
                                   'wall_ms': round(1000 * (time.perf_counter() - began), 1)})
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


def percentile(values, q):
    ordered = sorted(v for v in values if v is not None)
    if not ordered:
        return None
    return ordered[min(len(ordered) - 1, int(math.ceil(q * len(ordered))) - 1)]


def _median_of(values):
    import d61_measure as d61
    timed = [v for v in values or [] if v is not None]
    return d61.median(timed) if timed else None


def form_minimum(abba):
    """Per single form, min(merge-base median, branch median) from the ABBA processes (review B1); None when neither timed it."""
    base, branch = abba.get('base') or [], abba.get('branch') or []
    out = []
    for k in range(max(len(base), len(branch))):
        timed = [v for v in (base[k] if k < len(base) else None, branch[k] if k < len(branch) else None) if v is not None]
        out.append(min(timed) if timed else None)
    return out


def l2_of(extra, yardstick=None):
    """L2 (plan 10, amended at STOP 7, revised after its reviews A2, A3 and B1) from the branch's L2 process. `yardstick`:
    {slow-set request: {'base': [the merge base's median per single-alternative form], 'branch': [the branch's]}}, both from
    L1's ABBA processes.
    - A slow-set request's group and limit come from min(merge base, branch) per single form (`form_minimum`): a W4 slowdown on
      the non-alternatives path cannot raise its own bar, and a W4 speed-up tightens it. Slowest such form at or under 190 ms,
      the request's median must be at most 190 ms (`over_bar`); over 190 ms (`over_bar_with_a_single_form_over_bar`), at most
      1.5x the sum of those forms (`over_1.5x_the_sum_of_single_forms`).
    - Every other request (the census's and the hosted shapes) is held to 190 ms. One whose single form takes more than 190 ms
      on the branch (same process, same repeats) would have been in the second group: that is a slower single form, a finding,
      so it fails L2 (`census_requests_with_a_single_form_over_the_bar`), never an exemption.
    - Graph with "or" and `partial` is held to its request's bar. Reported: each request's ratios to its first and slowest
      single forms (the branch's, same process), p95, the requests above the caps, and how many of the second group exceed
      the hosted 2 s / x7 budget on a single form alone (min of the two sides; pre-existing engine cost)."""
    import d61_measure as d61
    yardstick = yardstick or {}
    rows, over, over_sum, single_over, census_over = {}, [], [], [], []
    for name, values in extra['l2'].items():
        med = _median_of(values)
        forms = [_median_of(times) for times in (extra.get('each_single_alternative') or {}).get(name) or []]
        timed = [f for f in forms if f is not None]
        first = _median_of((extra.get('single_alternative') or {}).get(name))
        slowest = max(timed, default=None)
        row = {'median_ms': med, 'p95_ms': percentile(values, 0.95), 'slow_set': name in yardstick,
               'single_alternative_median_ms': first, 'ratio_to_single': round(med / first, 3) if med is not None and first else None,
               'each_single_alternative_median_ms': forms, 'slowest_single_ms': slowest, 'sum_of_singles_ms': sum(timed) if timed else None,
               'ratio_to_slowest_single': round(med / slowest, 3) if med is not None and slowest else None}
        if name in yardstick:
            least = form_minimum(yardstick[name])
            base = [f for f in least if f is not None]
            row.update(abba_base_single_median_ms=yardstick[name].get('base'), abba_branch_single_median_ms=yardstick[name].get('branch'),
                       min_single_median_ms=least, min_slowest_single_ms=max(base, default=None),
                       min_sum_of_singles_ms=sum(base) if base else None)
            second = bool(base) and max(base) > L2_BAR_MS
        else:
            second = False
            if slowest is not None and slowest > L2_BAR_MS:
                census_over.append([name, slowest])
        if second:
            single_over.append(name)
            row.update(group='single form over the bar', limit_ms=round(L2_SUM_FACTOR * row['min_sum_of_singles_ms'], 1))
        else:
            row.update(group='bar', limit_ms=L2_BAR_MS)
        row['passes'] = med is not None and med <= row['limit_ms']
        if med is not None and not row['passes']:
            (over_sum.append([name, med, row['limit_ms']]) if second else over.append([name, med]))
        rows[name] = row
    graph = extra['graph_or_partial']
    partial = {'elapsed_ms_median': d61.median([g['elapsed_ms'] for g in graph]),
               'partial_ms_median': d61.median([g['partial_ms'] or 0 for g in graph]),
               'partial_requests': sorted({g['partial_requests'] for g in graph}, key=str),
               'partial_stopped': sum(1 for g in graph if g['partial_stopped']),
               'replay_x8_conservative': d61.replay(d61.median([g['outside_s'] for g in graph]),
                                                    [d61.median([g['subs_s'][i] for g in graph if len(g['subs_s']) > i])
                                                     for i in range(min(len(g['subs_s']) for g in graph))], 8)}
    main, own = partial['elapsed_ms_median'], rows.get(GRAPH_OR, {})
    limit = own.get('limit_ms', L2_BAR_MS)
    if main is not None and main > limit:
        (over_sum.append([GRAPH_OR + ' | partial', main, limit]) if own.get('group') == 'single form over the bar'
         else over.append([GRAPH_OR + ' | partial', main]))
    hosted = [n for n in single_over if (rows[n]['min_slowest_single_ms'] or 0) > HOSTED_BUDGET_MAC_MS]
    return {'requests': len(rows), 'bar_ms': L2_BAR_MS, 'sum_factor': L2_SUM_FACTOR,
            'groups_from': 'min(merge base, branch) per single form, ABBA (slow set); 190 ms for the rest',
            'over_bar': over, 'over_bar_with_a_single_form_over_bar': single_over, 'over_1.5x_the_sum_of_single_forms': over_sum,
            'census_requests_with_a_single_form_over_the_bar': census_over,
            'refused_untimed': sorted(n for n, r in rows.items() if r['median_ms'] is None),
            'hosted_budget_mac_ms': round(HOSTED_BUDGET_MAC_MS, 1),
            'single_form_over_the_hosted_budget': {'count': len(hosted), 'requests': hosted},
            'requests_above_the_hosted_caps': extra.get('above_caps', []), 'graph_or_partial': partial, 'rows': rows}


def abba_yardstick(sides):
    """{slow-set request: {'base': [...], 'branch': [...]}}: the ABBA processes' pooled single-form medians, each side."""
    base, branch = yardstick_of(sides, 'base'), yardstick_of(sides, 'branch')
    return {name: {'base': forms, 'branch': branch.get(name)} for name, forms in base.items()}


def yardstick_of(sides, label='base'):
    """{slow-set request: [median per single form]} over the ABBA processes labelled `label` (their timings pooled)."""
    pooled = {}
    for side, result in sides:
        if side != label:
            continue
        for name, forms in (result.get('slow_forms') or {}).items():
            into = pooled.setdefault(name, [[] for _ in forms])
            for k, times in enumerate(forms):
                into[k] += times
    return {name: [_median_of(times) for times in forms] for name, forms in pooled.items()}


def plant_demonstration(plain, planted_):
    """Reviews A2 and B1: a group is caught only if some request in it passes its bar unplanted and fails it planted (same
    process family, same repeats); `not demonstrable` if none passes unplanted; `empty` if it has no request (neither a catch
    nor a miss)."""
    out = {}
    for group in ('bar', 'single form over the bar'):
        names = [n for n, r in plain['rows'].items() if r['group'] == group and r['median_ms'] is not None]   # refused: untimed
        passing = [n for n in names if plain['rows'][n]['passes']]
        shown = [[n, plain['rows'][n]['median_ms'], planted_['rows'][n]['median_ms'], plain['rows'][n]['limit_ms']]
                 for n in passing if n in planted_['rows'] and not planted_['rows'][n]['passes']]
        out[group] = {'requests': len(names), 'passing_unplanted': len(passing),
                      'status': 'empty' if not names else 'not demonstrable' if not passing else 'caught' if shown else 'not caught',
                      'passing_unplanted_failing_planted': shown[:20], 'count': len(shown)}
    return out


def plant_caught(shown):
    """Review B1: the plant is caught iff every group with members is caught, and at least one is."""
    statuses = [g['status'] for g in shown.values() if g['status'] != 'empty']
    return bool(statuses) and all(st == 'caught' for st in statuses)


def l2_bars(l2):
    return {'L2_median_at_most_190_ms_where_every_single_form_is': not l2['over_bar'],
            'L2_median_at_most_1.5x_the_single_forms_sum_where_one_is_over_190_ms': not l2['over_1.5x_the_sum_of_single_forms'],
            'L2_no_census_request_with_a_single_form_over_190_ms': not l2['census_requests_with_a_single_form_over_the_bar']}


def speed_of(sides, branch_extra):
    """L1, L2 and L3 from the four ABBA processes (`sides`: [(label, result)]) and the branch's L2 process."""
    import d61_measure as d61
    sums = {label: {'elapsed_ms': 0, 'partial_ms': 0} for label in ('base', 'branch')}
    keys = set.intersection(*[set(r['l1']) for _, r in sides])
    for label, r in sides:
        for k in keys:
            for elapsed, partial in r['l1'][k]:
                sums[label]['elapsed_ms'] += elapsed
                sums[label]['partial_ms'] += partial or 0
    l1 = {'requests_by_budget': len(keys), 'summed': sums,
          'elapsed_ratio': round(sums['branch']['elapsed_ms'] / sums['base']['elapsed_ms'], 4) if sums['base']['elapsed_ms'] else None,
          'partial_ratio': round(sums['branch']['partial_ms'] / sums['base']['partial_ms'], 4) if sums['base']['partial_ms'] else None,
          'only_one_side': sorted(set.union(*[set(r['l1']) for _, r in sides]) - keys)[:20]}
    yardstick = abba_yardstick(sides)
    l2 = l2_of(branch_extra, yardstick)
    l2_rows = l2['rows']
    l2['slow_set_single_forms_abba'] = {
        name: {'base_median_ms': y['base'], 'branch_median_ms': y['branch'], 'min_median_ms': form_minimum(y),
               'branch_over_base': [round(b / a, 3) if a and b is not None else None for a, b in zip(y['base'], y['branch'] or [])]}
        for name, y in yardstick.items()}
    i2 = l2_rows.get(I2_GRAPH, {}).get('median_ms')
    l3 = {'i2_graph_sixth_step_median_ms': i2, 'bar_ms': L2_BAR_MS, 'adversarial_8_step': branch_extra['adversarial']}
    bars = {'L1_elapsed_ratio_at_most_1.05': l1['elapsed_ratio'] is not None and l1['elapsed_ratio'] <= L1_BAR,
            'L1_partial_ratio_at_most_1.05': l1['partial_ratio'] is None or l1['partial_ratio'] <= L1_BAR,
            **l2_bars(l2),
            'L3_i2_median_at_most_190_ms': i2 is not None and i2 <= L2_BAR_MS}
    return {'l1': l1, 'l2': l2, 'l3': l3, 'bars': bars}


def speed(args, child=None, load=None):
    """L1 (ABBA by process: merge base, branch, branch, merge base, over the page census's answered requests), then L2, L3 and M1's
    in-process digests in a fifth process on the branch. Under the bench lock (the caller's). Refused (exit 3, SPEED_LOAD_TOO_HIGH,
    no report) when the one-minute load is above 3.0 before any process. With `--plant` (`union_path_slowed`): the merge base's
    and the branch's slow-set single forms (the yardstick, min per form), then the L2 process twice on the branch, unplanted and
    planted; a group is caught only if a request in it passes its bar unplanted and fails it planted (`not demonstrable` if none
    passes unplanted, `empty` with no request), and the plant is caught iff every group with members is, and one is.
    `child` and `load` are for tests."""
    import d61_measure as d61
    import e3d_measure as e3d
    started = time.perf_counter()
    child = child or speed_child
    load = load or (lambda: os.getloadavg()[0])
    node = node_of(args)
    census_cases = e3d.requests_of(e3d.SERVED, node, 'census')['cases']
    alternatives = []
    plant = plant_of(args, 'speed')
    for which in ('census', 'hosted', 'slow'):
        alternatives += alternatives_requests(page_cohort(), node, which)['cases']
    above = [c['name'] for c in alternatives if hosted_refusal(d61.spec_of(c))]
    inside = [c for c in alternatives if not hosted_refusal(d61.spec_of(c)) and predicted(d61.spec_of(c)) is None]
    hosted = [c['name'] for c in alternatives if c['name'].startswith('hosted: ')]
    births = code('store_parity').birth_micros(json.loads(page_cohort().read_text()))
    windows = {pid: {'start': 0, 'end': 3653 * 10 * 1440} for pid in births}
    slow = [c for c in inside if c['name'].startswith('l2 slow: ')]
    payload = {'cohort': str(page_cohort()), 'l1': census_cases, 'warmup': SPEED_WARMUP, 'repeats': args.repeats, 'slow': slow}
    l2_payload = {**payload, 'l1': [], 'slow': [], 'l2': inside, 'graph_or': GRAPH_OR, 'hosted': hosted, 'adversarial_windows': windows}
    order = ['base-slow', 'branch-slow', 'branch-l2', 'branch-l2-planted'] if plant else [*SPEED_ORDER, 'branch-l2']
    loads, sides, extras = [], [], {}
    with contextlib.ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix='w4-speed-'))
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
                extras[label] = child(ROOT, {**l2_payload, 'plant': plant if label.endswith('-planted') else None}, tmp,
                                      f'{i + 1}-{label}')
                extras[label]['above_caps'] = above
            elif label.endswith('-slow'):       # the plant run's yardstick: each side's slow-set single forms alone
                side = label.split('-')[0]
                sides.append((side, child(base_root if side == 'base' else ROOT, {**payload, 'l1': []}, tmp, f'{i + 1}-{label}')))
            else:
                sides.append((label, child(base_root if label == 'base' else ROOT, payload, tmp, f'{i + 1}-{label}')))
    extra = extras['branch-l2']
    if plant:
        # Review A2: the plant is shown on a group only by a request that passes its bar unplanted and fails it planted, both
        # runs on the branch in this session with the same repeats and the merge base's yardstick.
        yardstick = abba_yardstick(sides)
        plain, slowed = l2_of(extra, yardstick), l2_of(extras['branch-l2-planted'], yardstick)
        shown = plant_demonstration(plain, slowed)
        report = {'base': base, 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats, 'yardstick': yardstick,
                  'unplanted': {'bars': l2_bars(plain), 'over_bar': plain['over_bar'],
                                'over_1.5x_the_sum_of_single_forms': plain['over_1.5x_the_sum_of_single_forms']},
                  'planted': {'bars': l2_bars(slowed), 'over_bar': slowed['over_bar'],
                              'over_1.5x_the_sum_of_single_forms': slowed['over_1.5x_the_sum_of_single_forms']},
                  'demonstration': shown,
                  'medians': {n: {'unplanted': r['median_ms'], 'planted': slowed['rows'].get(n, {}).get('median_ms'),
                                  'limit_ms': r['limit_ms'], 'group': r['group']} for n, r in plain['rows'].items()}}
        report['caught_on_every_group_with_members'] = plant_caught(shown)
        report['failure_total'] = sum(1 for g in shown.values() if g['status'] == 'caught')   # the misses the plant made
        return finish(args, 'speed', report, started)
    report = {'base': base, 'order': list(SPEED_ORDER), 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats,
              'search_budgets': ['own', HOSTED_SEARCH_BUDGET],
              'memory_tables': {f'{i + 1}-{label}': r.get('status_memory_tables') for i, (label, r) in enumerate(sides)},
              **speed_of(sides, extra),
              'hosted_digests': {'search_budget': HOSTED_SEARCH_BUDGET, 'function': 'w4_measure.answer_digest',
                                 'partial_function': 'd61_measure.partial_digest', 'shapes': extra['hosted_digests']},
              'processes': [{'label': label, 'l1': r['l1']} for label, r in sides]}
    report['failure_total'] = sum(1 for ok in report['bars'].values() if not ok)
    es_tables = len(es().TABLES)
    bad_tables = [k for k, v in report['memory_tables'].items() if 'branch' in k and v != es_tables]
    report['failure_total'] += len(bad_tables)
    report['memory_tables_branch_not_all_tables'] = bad_tables
    return finish(args, 'speed', report, started)



# --- B2 (`regenerate`): the reruns of groups A and C-H, compared under W4's VOLATILE; `dev_run` and `volatile_diff` ----------------

def _d61():
    import d61_measure as d61
    return d61


PY = '{python}'
# Groups C-H (plan 3.1), an explicit table never read from usage text (a test checks each against the tool's argparse): name ->
# (group, tool, argv, report path). `{path}` is the report's path, `{node}` NODE, `{python}` this interpreter, `{work}` a scratch
# directory, `{mimic}` the local copy of the pinned open-access demo (group G).
RERUNS_CH = {
    'd52d-anchor-defects': ('C', PY, ['tools/d52_measure.py', 'defects', '--cases', '12000', '--seed', 'd52d-defects-rule', '--output', '{path}'],
                            'verification/d52d-anchor-defects-report.json'),
    'd52d-anchor-worlds': ('C', PY, ['tools/d52_measure.py', 'worlds', '--cases', '200000', '--seed', 'd52d-rule', '--output', '{path}'],
                           'verification/d52d-anchor-worlds-report.json'),
    'd60-stop-grouping-census': ('D', 'node', ['demos/mockups/d60_stop_grouping.cjs', 'census', '--seeds', '5201-5230,6303-6330',
                                               '--output', '{path}'], 'verification/d60-stop-grouping-census-report.json'),
    'e1a-mention-layer': ('E', PY, ['tools/e1_gold_layer.py', 'ruled', '--page', '--seeds', '6405-6430', '--development-seeds', '6401-6404',
                                    '--output', '{path}'], 'verification/e1a-mention-layer-report.json'),
    'e1b-extraction': ('E', PY, ['tools/e1_evaluate.py', 'ruled', '--seeds', '6571-6600', '--releases', '{lexicons}', '--output', '{path}'],
                       'verification/e1b-extraction-report.json'),
    'e1b2-extraction': ('E', PY, ['tools/e1b2_evaluate.py', 'ruled', '--seeds', '6601-6630', '--releases', '{lexicons}', '--output', '{path}'],
                        'verification/e1b2-extraction-report.json'),
    'e3a-linker': ('E', PY, ['tools/e3_evaluate.py', 'ruled', '--output', '{path}'], 'verification/e3a-linker-report.json'),
    'execution-store-mimic-demo': ('G', PY, ['-m', 'patterns.verify_mimic_store_ingest', '--input-dir', '{mimic}', '--workers', '8',
                                             '--census-workers', '14', '--output', '{path}'], 'verification/execution-store-mimic-demo-report.json'),
    'execution-store-scaling': ('H', PY, ['tools/benchmark_execution_store.py', '--sizes', '1000,10000,100000,300000,1000000', '--memory-limit',
                                          '4GB', '--budget-seconds', '14400', '--keep', '--work-dir', '{work}', '--output', '{path}'],
                                'verification/execution-store-scaling-report.json'),
}
# e3a's second step (plan 3.1): `e3_evaluate.py same` against the saved copy.
E3A_SAME = [PY, 'tools/e3_evaluate.py', 'same', '{saved}', '{path}']
FREEZES_W4 = ('verification/e1d-challenge-report.json', 'verification/e1d-fidelity-report.json', 'verification/d61c-compare-report.json')

# The development inputs of each producer (plan 3.3's development diff; `dev_run`): the tools' own development modes (the node
# tools' smoke runs, `probe`), otherwise their seed arguments pointed at the development seeds and the `w4-dev` label.
DEV = '5201-5203'


def _dev_commands():
    out = {}
    for prefix, script, cmds, env in (('d46-window', 'd46_windows', ('census', 'reference', 'usefulness'), 'D46_SMOKE'),
                                      ('d47-page', 'd47_page', ('census', 'reference', 'usefulness'), 'D47_SMOKE'),
                                      ('d52d-anchor', 'd52_anchor', ('census', 'reference', 'usefulness'), 'D52_SMOKE')):
        for c in cmds:
            out[f'{prefix}-{c}'] = ('A', 'node', [f'demos/mockups/{script}.cjs', c, '--output', '{path}'], {env: '1'})
    out['d49-flip-usefulness'] = ('A', 'node', ['demos/mockups/d49_flip.cjs', 'usefulness', '--output', '{path}'], {'D49_SMOKE': '1'})
    for c in ('soundness', 'defects', 'arms'):
        out[f'e0b-mention-time-{c}'] = ('A', PY, ['tools/e0_measure.py', c, '--seeds', DEV, '--output', '{path}']
                                        + (['--node', '{node}'] if c == 'arms' else []), {})
        out[f'e0c-{c}'] = ('A', PY, ['tools/e0c_measure.py', c, '--seeds', DEV, '--output', '{path}']
                           + (['--node', '{node}'] if c == 'arms' else []), {})
    out['e3d-arms'] = ('A', PY, ['tools/e3d_measure.py', 'arms', '--seeds', DEV, '--node', '{node}', '--output', '{path}'], {})
    out['e3d-census'] = ('A', PY, ['tools/e3d_measure.py', 'census', '--node', '{node}', '--output', '{path}'], {})
    for c in ('worlds', 'defects'):
        out[f'e3d-{c}'] = ('A', PY, ['tools/e3d_measure.py', c, '--cases', '1000', '--seed', DEV_LABEL, '--output', '{path}'], {})
        out[f'e0d-{c}'] = ('A', PY, ['tools/e0d_measure.py', c, '--cases', '1000', '--seed', DEV_LABEL, '--node', '{node}', '--output', '{path}'], {})
    out['e0d-arms'] = ('A', PY, ['tools/e0d_measure.py', 'arms', '--seeds', DEV, '--node', '{node}', '--output', '{path}'], {})
    for c in ('census', 'fidelity'):
        out[f'e0d-{c}'] = ('A', PY, ['tools/e0d_measure.py', c, '--node', '{node}', '--output', '{path}'], {})
    out['e1c-arms'] = ('A', PY, ['tools/e1_measure.py', 'arms', '--seeds', DEV, '--node', '{node}', '--output', '{path}'], {})
    out['e3b-arms'] = ('A', PY, ['tools/e3_measure.py', 'arms', '--seeds', DEV, '--node', '{node}', '--output', '{path}'], {})
    out['d52d-anchor-defects'] = ('C', PY, ['tools/d52_measure.py', 'defects', '--cases', '1000', '--seed', DEV_LABEL, '--output', '{path}'], {})
    out['d52d-anchor-worlds'] = ('C', PY, ['tools/d52_measure.py', 'worlds', '--cases', '2000', '--seed', DEV_LABEL, '--output', '{path}'], {})
    out['d60-stop-grouping-census'] = ('D', 'node', ['demos/mockups/d60_stop_grouping.cjs', 'census', '--seeds', DEV, '--output', '{path}'], {})
    out['e1a-mention-layer'] = ('E', PY, ['tools/e1_gold_layer.py', 'ruled', '--seeds', DEV, '--development-seeds', '4601', '--output', '{path}'], {})
    out['e1b-extraction'] = ('E', PY, ['tools/e1_evaluate.py', 'probe', '--seeds', DEV, '--output', '{path}'], {})
    out['e1b2-extraction'] = ('E', PY, ['tools/e1b2_evaluate.py', 'probe', '--seeds', DEV, '--output', '{path}'], {})
    out['e3a-linker'] = ('E', PY, ['tools/e3_evaluate.py', 'probe', '--seeds', DEV, '--output', '{path}'], {})
    out['execution-store-scaling'] = ('H', PY, ['tools/benchmark_execution_store.py', '--sizes', '1000,10000', '--queries', '10', '--repeats', '1',
                                                '--memory-limit', '4GB', '--budget-seconds', '1800', '--keep', '--work-dir', '{work}',
                                                '--output', '{path}'], {})
    return out


DEV_COMMANDS = _dev_commands()

_SNAP = 'a snapshot id: execution_store.snapshot_identity digests the builder\'s source, so a builder edit renames every snapshot'
_SIZES = '/sizes/*/'


def _w4_volatile():
    d61 = _d61()
    out = {name: list(paths) for name, paths in d61.VOLATILE.items()}

    def add(names, *paths, reason=_SNAP):
        for name in names:
            out.setdefault(name, []).extend((p, reason) for p in paths)
    add(('d49-flip-usefulness', 'd52d-anchor-usefulness'), '/per_seed/*/snapshot_id')
    add(('e0b-mention-time-arms', 'e0c-arms', 'e0d-arms', 'e1c-arms', 'e3b-arms', 'e3d-arms'), '/per_seed/*/snapshots/*')
    add(('e0d-census', 'e3d-census'), '/reported/snapshots/*')
    add(('e0d-fidelity',), '/k2_snapshot_id', '/ruled/F1_served_snapshot_is_K2/served_snapshot_id',
        '/ruled/F1_served_snapshot_is_K2/store_served_linked_v1_normalised_v2', '/ruled/F3_the_off_switches/store_served_linked_v1',
        '/ruled/F3_the_off_switches/e3d_gk_build_with_its_label', '/ruled/F3_the_off_switches/store_served_none',
        '/ruled/F3_the_off_switches/store_parity_build')
    add(('execution-store-mimic-demo',), '/snapshot/snapshot_id')
    add(('execution-store-scaling',), '/sizes/*/snapshot_id')
    add(('e1a-mention-layer', 'e1b-extraction', 'e1b2-extraction'), '/base', reason='git merge-base HEAD main: it moves with main')
    add(('d52d-anchor-worlds',), '/seconds', reason='wall time (d52_measure.py)')
    add(('execution-store-mimic-demo',), '/timings_seconds', '/resources', reason='wall time and memory')
    run = 'the run\'s own time, commit, machine and code digests'
    add(('execution-store-scaling',), '/generated_at', '/commit/head', '/commit/dirty', '/build_provenance/modules/*',
        '/build_provenance/files/*', '/build_provenance/root', '/build_provenance/settings/environment/*', '/build_provenance/versions/*',
        '/environment/*', reason=run)
    timings = ['/total_seconds', *(_SIZES + k for k in ('add_seconds', 'build_seconds', 'convert_seconds', 'generate_seconds', 'wall_seconds')),
               _SIZES + 'build_phase/wall_seconds', _SIZES + 'query_phase/wall_seconds', _SIZES + 'stress_drawn_budgets/query_phase/wall_seconds',
               _SIZES + 'build_stages/stages/*/add_seconds', _SIZES + 'build_stages/stages/*/seconds',
               _SIZES + 'build_stages/stages/*/statement_seconds/*', _SIZES + 'open_verify_seconds/cold', _SIZES + 'open_verify_seconds/warm',
               _SIZES + 'profile/match_cprofile/match_seconds_profiled_total', _SIZES + 'profile/match_cprofile/wall_seconds_with_profiler',
               _SIZES + 'profile/match_cprofile/parts_seconds/*', _SIZES + 'profile/match_cprofile/parts_share/*',
               *(_SIZES + 'profile/verify_stages/' + k for k in ('content_seconds', 'files_seconds', 'content_rows_per_second',
                                                                 'files_bytes_per_second')),
               _SIZES + 'profile/verify_stages/stages/*/seconds',
               *(_SIZES + 'queries/' + k for k in ('candidates_seconds/*', 'candidates_seconds_per_repeat_p50', 'match_seconds/*',
                                                   'match_seconds_per_repeat_p50')),
               _SIZES + 'queries/per_query/*/candidates_seconds', _SIZES + 'queries/per_query/*/match_seconds',
               _SIZES + 'stress_drawn_budgets/per_query/*/match_seconds']
    add(('execution-store-scaling',), *timings, reason='the run\'s timings')
    return out


W4_VOLATILE = _w4_volatile()
# Scaling's memory figures: reported with their committed values, never compared (plan 3.3).
MEMORY_REPORTED = {'execution-store-scaling': (
    _SIZES + 'build_phase/peak_rss_bytes', _SIZES + 'query_phase/peak_rss_bytes', _SIZES + 'stress_drawn_budgets/query_phase/peak_rss_bytes',
    _SIZES + 'build_stages/process_peak_rss_bytes', _SIZES + 'build_stages/process_peak_rss_over_memory_limit',
    *(_SIZES + 'build_stages/stages/*/' + k for k in ('add_rss_max_bytes', 'add_rss_samples', 'duckdb_memory_max_bytes',
                                                       'duckdb_temporary_max_bytes', 'peak_rss_bytes', 'process_peak_rss_bytes', 'rss_bytes')),
    _SIZES + 'profile/match_cprofile/process_peak_rss_bytes', _SIZES + 'profile/verify_stages/process_peak_rss_bytes',
    _SIZES + 'profile/verify_stages/stages/*/peak_rss_bytes', _SIZES + 'profile/verify_stages/stages/*/rss_bytes')}
# Keys a rerun adds by design: e0d-fidelity's F3 under (b') (plan 3.2); the recomputed id must equal e3d_recorded_K.
EXPECTED_ADDED = {'e0d-fidelity': ('/ruled/F3_the_off_switches/e3d_builder_artifacts',
                                   '/ruled/F3_the_off_switches/store_served_linked_v1_with_e3d_builder')}


def matches(pattern, path):
    """Whether `pattern` (`/a/*/b`, `*` one key) names `path` or one of its ancestors."""
    q, p = pattern.split('/'), path.split('/')
    return len(q) <= len(p) and all(a in ('*', b) for a, b in zip(q, p))


def leaves(a, b, path='', out=None):
    """Every leaf path at which two JSON values differ (a key on one side only is its own path), with no limit."""
    out = [] if out is None else out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            if k not in a or k not in b:
                out.append(f'{path}/{k}')
            else:
                leaves(a[k], b[k], f'{path}/{k}', out)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            leaves(x, y, f'{path}/{i}', out)
    elif a != b:
        out.append(path or '/')
    return out


def classify(name, path):
    """Why a differing leaf of report `name` may differ: ('volatile', reason), ('timing', key), ('memory', 'reported'),
    ('added', 'expected (b')') or ('not in the table', '') (a finding)."""
    for pattern, reason in W4_VOLATILE.get(name, ()):
        if matches(pattern, path):
            return 'volatile', reason
    if any(part in _d61().TIMING_KEYS for part in path.split('/')):
        return 'timing', 'TIMING_KEYS'
    if any(matches(pattern, path) for pattern in MEMORY_REPORTED.get(name, ())):
        return 'memory', 'reported, not compared'
    if path in EXPECTED_ADDED.get(name, ()):
        return 'added', 'expected (plan 3.2, b\')'
    return 'not in the table', ''


def value_at(value, path):
    for part in [p for p in path.split('/') if p]:
        if isinstance(value, dict):
            value = value.get(part)
        elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
            value = value[int(part)]
        else:
            return None
    return value


def w4_regeneration_equal(old, new, name):
    """B2 for one report: equal to its committed figures but for TIMING_KEYS, W4's VOLATILE, the memory figures (reported) and the
    expected additions; an E0d report's `result_sha256` equal after removing those paths; e0d-fidelity's `met` true and its
    recomputed F3 id equal to `e3d_recorded_K`. (equal, differing paths, memory {path: [committed, rerun]})."""
    d61 = _d61()
    diff = [p for p in leaves(old, new) if classify(name, p)[0] == 'not in the table']
    memory = {p: [value_at(old, p), value_at(new, p)] for p in leaves(old, new) if classify(name, p)[0] == 'memory'}
    if name.startswith('e0d-'):
        drop = [p for p, _ in W4_VOLATILE.get(name, ())] + list(EXPECTED_ADDED.get(name, ()))
        if d61.e0d_digest(d61.drop_paths(old, drop)) != d61.e0d_digest(d61.drop_paths(new, drop)):
            diff.append('/result_sha256 (after removing the volatile paths)')
    if name == 'e0d-fidelity':
        f3 = (new.get('ruled') or {}).get('F3_the_off_switches') or {}
        if not new.get('met') or f3.get('store_served_linked_v1_with_e3d_builder') != f3.get('e3d_recorded_K') \
                or f3.get('e3d_recorded_K') != value_at(old, '/ruled/F3_the_off_switches/e3d_recorded_K'):
            diff.append('/ruled/F3_the_off_switches (met, or the recomputed id is not e3d_recorded_K)')
    return not diff, diff, memory


def reruns(groups):
    """{name: (group, tool, argv, path)} of the groups asked: A from `d61_measure.REGENERATED`'s argv, C-H from `RERUNS_CH`."""
    d61 = _d61()
    out = {}
    if 'A' in groups:
        out.update({name: ('A', tool, argv, path) for name, (tool, argv, path) in d61.REGENERATED.items()})
    out.update({name: v for name, v in RERUNS_CH.items() if v[0] in groups})
    return out


def pin_problems(input_dir):
    """Group G: the local copy of the open-access demo against `data/clinical-source-demo-pin.json` (each pinned file's sha256)."""
    pin = json.loads((ROOT / 'data/clinical-source-demo-pin.json').read_text())
    problems = []
    for name, want in pin['files'].items():
        found = sorted(Path(input_dir).rglob(f'{name}.csv.gz'))
        if len(found) != 1:
            problems.append(f'{name}: {len(found)} files named {name}.csv.gz')
            continue
        got = hashlib.sha256(found[0].read_bytes()).hexdigest()
        if got != want['file_sha256']:
            problems.append(f'{name}: sha256 {got} is not the pin\'s')
    return problems


def committed_of(base, path):
    """The report at `path` as committed at `base` (parsed), or None."""
    shown = subprocess.run(['git', 'show', f'{base}:{path}'], cwd=ROOT, capture_output=True, text=True)
    return json.loads(shown.stdout) if shown.returncode == 0 else None


def run_command(tool, argv, env, cwd, node, fields):
    exe = {'node': node, PY: sys.executable}.get(tool, tool)
    args = [exe, *[a.format(node=node, python=sys.executable, **fields) for a in argv]]
    started = time.perf_counter()
    done = subprocess.run(args, cwd=cwd, env={**os.environ, **env})
    return done.returncode, round(time.perf_counter() - started)


def regenerate(args):
    """B2: each report of the groups asked regenerated by its own tool into its own path (under verification/: the coordinator's
    rerun, with --ruled) and compared with the merge base's copy under W4's VOLATILE; group B's `ruled_w4` record folded in under
    `/d61_reports`; the frozen reports checked unchanged. Under the bench lock. Never run by the implementer."""
    d61 = _d61()
    started = time.perf_counter()
    if not args.ruled:
        raise SystemExit('regenerate writes the reports under verification/: pass --ruled (the coordinator\'s rerun only)')
    groups = [g.strip() for g in args.group.split(',')]
    if not set(groups) <= set('ACDEGH'):
        raise SystemExit(f'regenerate: unknown group in {args.group} (A, C, D, E, G, H)')
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'regenerate: {why}')
    node = node_of(args)
    if 'G' in groups:
        if not args.mimic_input:
            raise SystemExit('regenerate: group G needs --mimic-input (the local copy of the pinned open-access demo)')
        if Path(args.mimic_input).resolve().is_relative_to((ROOT / 'data/local-mimic').resolve()):
            raise SystemExit('regenerate: never data/local-mimic/')
        problems = pin_problems(args.mimic_input)
        if problems:
            raise SystemExit(f'regenerate: the demo copy does not match the pin: {problems}')
    out = {}
    with tempfile.TemporaryDirectory(prefix='w4-regenerate-') as tmp:
        for name, (group, tool, argv, path) in reruns(groups).items():
            if args.only and name not in args.only.split(','):
                continue
            old = committed_of(base, path)
            target = ROOT / path
            saved = Path(tmp) / f'{name}.saved.json'
            if target.exists():
                saved.write_bytes(target.read_bytes())
            work = Path(tmp) / f'work-{name}'
            fields = {'path': str(target), 'work': str(work), 'mimic': str(args.mimic_input or ''),
                      'lexicons': str(Path.home() / 'ptm-local/lexicons'), 'saved': str(saved)}
            code_, seconds = run_command(tool, argv, {}, ROOT, node, fields)
            written = target.is_file()
            new = json.loads(target.read_text(encoding='utf-8')) if written else None
            if not written and saved.exists():
                target.write_bytes(saved.read_bytes())
            equal, diff, memory = (False, ['no report'], {}) if old is None or new is None else w4_regeneration_equal(old, new, name)
            row = {'group': group, 'exit_code': code_, 'expected_exit_code': d61.EXPECTED_EXIT.get(name, 0), 'report_written': written,
                   'results_equal': equal, 'differences': diff[:50], 'difference_count': len(diff), 'seconds': seconds}
            if memory:
                row['memory_reported'] = memory
            if name == 'e3a-linker' and written and saved.exists():
                same, _ = run_command(E3A_SAME[0], E3A_SAME[1:], {}, ROOT, node, fields)
                row['e3a_same_exit_code'] = same
                equal = equal and same == 0
            row['met'] = code_ == row['expected_exit_code'] and written and equal
            out[name] = row
            print(f'{name}: exit {code_}, written {written}, equal {equal}', file=sys.stderr, flush=True)
    frozen = {}
    for path in (*d61.FROZEN, *FREEZES_W4):
        then = committed_of(base, path)
        frozen[path] = then is not None and (ROOT / path).is_file() and json.loads((ROOT / path).read_text(encoding='utf-8')) == then
    report = {'base': base, 'groups': groups, 'reports': out, 'frozen_unchanged': frozen,
              'volatile': {name: [list(x) for x in paths] for name, paths in W4_VOLATILE.items()},
              'memory_reported_paths': {k: list(v) for k, v in MEMORY_REPORTED.items()}}
    failures = sum(1 for v in out.values() if not v['met']) + sum(1 for ok in frozen.values() if not ok)
    if args.d61_record:
        record = json.loads(Path(args.d61_record).read_text())
        report['d61_reports'] = record
        failures += 1 if record.get('failure_total') or record.get('ruled_exit_code') else 0
    report['failure_total'] = failures
    return finish(args, 'regeneration', report, started)


def dev_run(args):
    """The development diff's runs (plan 3.3): each producer of the groups asked, with its development inputs (`DEV_COMMANDS`), run
    from the code at `--code-root` (the merge base's worktree or this tree) into `--out-dir` (never under verification/), one report
    per name and `runs.json` (exit codes, seconds). Under the bench lock (the caller's)."""
    out_dir = Path(args.out_dir).resolve()
    if out_dir.is_relative_to((ROOT / 'verification').resolve()):
        raise SystemExit('dev_run: never under verification/')
    out_dir.mkdir(parents=True, exist_ok=True)
    groups = [g.strip() for g in args.group.split(',')]
    node = node_of(args)
    runs = {}
    log = out_dir / 'runs.json'
    if log.exists():
        runs = json.loads(log.read_text())
    for name, (group, tool, argv, env) in DEV_COMMANDS.items():
        if group not in groups or (args.only and name not in args.only.split(',')):
            continue
        target = out_dir / f'{name}.json'
        fields = {'path': str(target), 'work': str(out_dir / f'work-{name}'), 'mimic': '', 'lexicons': str(Path.home() / 'ptm-local/lexicons'),
                  'saved': ''}
        code_, seconds = run_command(tool, argv, env, Path(args.code_root).resolve(), node, fields)
        runs[name] = {'exit_code': code_, 'seconds': seconds, 'written': target.is_file()}
        log.write_text(json.dumps(runs, indent=1))
        print(f'{name}: exit {code_}, {seconds} s, written {target.is_file()}', file=sys.stderr, flush=True)
    return 0


def volatile_diff(args):
    """Every leaf that differs between two runs of a producer (`a`, `b`: two reports, or two `dev_run` directories), each classed
    by W4's table (`classify`); a leaf `not in the table` is a finding for the coordinator before the rules freeze."""
    a, b = Path(args.a), Path(args.b)
    pairs = [(args.name, a, b)] if a.is_file() else [(p.stem, p, b / p.name) for p in sorted(a.glob('*.json'))
                                                     if p.name != 'runs.json' and (b / p.name).is_file()]
    out, findings = {}, 0
    for name, x, y in pairs:
        old, new = json.loads(x.read_text()), json.loads(y.read_text())
        rows = defaultdict(list)
        for path in leaves(old, new):
            kind, reason = classify(name, path)
            rows[kind].append([path, reason] if reason else path)
        findings += len(rows.get('not in the table', []))
        out[name] = {k: v for k, v in sorted(rows.items())}
    missing = sorted(p.name for p in a.glob('*.json') if p.name != 'runs.json' and not (b / p.name).is_file()) if a.is_dir() else []
    report = {'a': str(a), 'b': str(b), 'reports': out, 'only_in_a': missing, 'not_in_the_table': findings, 'failure_total': findings}
    write(args.output, report) if args.output else print(json.dumps(report, indent=1))
    return report


def scope(args):
    """G1: `d61_measure.scope_w4_of` over the paths changed against the merge base."""
    d61 = _d61()
    started = time.perf_counter()
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'scope: {why}')
    report = {'profile': 'w4-scope-1.0', 'base': base, **d61.scope_w4_of(d61.changed_paths(base)),
              'seconds': round(time.perf_counter() - started)}
    write(args.output, report)
    return report



# --- the planted misses (`defects`): each under every rule that must catch it -----------------------------------------------------

def defects(args):
    """Every planted miss (`PLANTS`, or `--only`) run under each rule listed for it, which must fail (a failure, not a floor). S1
    and S4 draw from `--label` (ruled: w4-defects-rule); the cohort rules run on `--cohorts`. Nothing is written but this report."""
    started = time.perf_counter()
    label = check_label(args.label, args.ruled) if args.ruled else args.label
    if args.ruled and label != DEFECTS_LABEL:
        raise SystemExit(f'defects --ruled takes the label {DEFECTS_LABEL}')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    only = [p for p in (args.only or '').split(',') if p] or list(PLANTS)
    table, missed = {}, []
    for plant in only:
        if plant not in PLANTS:
            raise SystemExit(f'unknown plant {plant}')
        table[plant] = {}
        for rule in PLANTS[plant][1]:
            sub = argparse.Namespace(**{'repeats': 8, **vars(args), 'plant': plant, 'any_rule': False, 'output': None, 'ruled': args.ruled,
                                        'label': label, 'cases': args.cases or 2000, 'cohorts': ','.join(map(str, names)),
                                        'extension': None, 'base': args.base, 'per_route': args.per_route, '_nowrite': True})
            try:
                report = COMMANDS[rule](sub)
                if isinstance(report, int):         # speed refused above load 3.0: not run, so not caught
                    raise RuntimeError(f'{rule} exited {report} (SPEED_LOAD_TOO_HIGH) and wrote nothing')
                failures = report.get('failure_total', 0)
                caught = report['caught_on_every_group_with_members'] if rule == 'speed' else failures > 0
                table[plant][rule] = {'failure_total': failures, 'caught': caught,
                                      'failures': report.get('failures') or report.get('failing_cases') or report.get('demonstration')}
            except Exception as error:      # a plant that crashes its rule is caught only if the rule reports it; record the crash
                table[plant][rule] = {'caught': False, 'error': f'{type(error).__name__}: {str(error)[:200]}'}
            if not table[plant][rule]['caught']:
                missed.append([plant, rule])
            print(f'defects: {plant} under {rule}: caught {table[plant][rule]["caught"]}', file=sys.stderr, flush=True)
    report = {'label': label, 'cohorts': [str(n) for n in names], 'plants': {p: PLANTS[p][0] for p in only}, 'table': table,
              'missed': missed, 'failure_total': len(missed)}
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
            c.add_argument('--cohorts', default=DEV_COHORTS, help='for example page,4601,5201-5203 (ruled: page,7901-7930)')
            c.add_argument('--extension', help='seeds taken in order while a floor is unmet (ruled: 7931-7960)')
        if label:
            c.add_argument('--label', default=DEV_LABEL)
            c.add_argument('--cases', type=int)
        return c
    common(sub.add_parser('reference'), label=True)
    for name in ('served', 'coverage', 'metamorphic'):
        common(sub.add_parser(name), cohorts=True)
    c = common(sub.add_parser('differential'), cohorts=True)
    c.add_argument('--per-route', dest='per_route', type=int, help='drawn requests per route and cohort (default 40)')
    common(sub.add_parser('worlds'), label=True)
    c = common(sub.add_parser('unchanged'), cohorts=True)
    c.add_argument('--base', help='a checkout of the merge base (default: a temporary worktree of `git merge-base HEAD main`)')
    common(sub.add_parser('census'), cohorts=True)
    c = common(sub.add_parser('speed'))
    c.add_argument('--repeats', type=int, default=8)
    c.add_argument('--base', help='a checkout of the merge base (default: a temporary worktree)')
    common(sub.add_parser('scope'), plant=False)
    c = common(sub.add_parser('defects'), cohorts=True, label=True, plant=False)
    c.add_argument('--only', help='a comma-separated subset of the plants')
    c.add_argument('--base', help='unchanged: a checkout of the merge base (default: a temporary worktree)')
    c.add_argument('--per-route', dest='per_route', type=int, help='differential: drawn requests per route and cohort')
    c = common(sub.add_parser('regenerate'), plant=False)
    c.add_argument('--group', required=True, help='A, C, D, E, G or H, or several: A,C,D')
    c.add_argument('--only', help='a comma-separated subset of the reports')
    c.add_argument('--d61-record', dest='d61_record', help='ruled_w4\'s comparison (group B), folded in under /d61_reports')
    c.add_argument('--mimic-input', dest='mimic_input', help='group G: the local copy of the pinned open-access demo')
    c = sub.add_parser('dev_run')
    c.add_argument('--code-root', dest='code_root', required=True, help='the merge base\'s worktree, or this tree')
    c.add_argument('--out-dir', dest='out_dir', required=True, help='where the development reports go (never verification/)')
    c.add_argument('--group', required=True, help='A, C, D, E or H, or several: A,C,D (G: the coordinator runs it)')
    c.add_argument('--only', help='a comma-separated subset of the reports')
    c.add_argument('--node')
    c = sub.add_parser('volatile_diff')
    c.add_argument('--name', help='with two reports: the report name (selects W4\'s VOLATILE for it)')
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
        summary = {k: v for k, v in result.items() if k not in ('examples', 'artifacts', 'processes', 'cases')}
        print(json.dumps(summary, indent=1, default=str)[:6000], file=sys.stderr)
    return exit_code(result)


COMMANDS = {name: globals()[name] for name in ('reference', 'served', 'coverage', 'worlds', 'metamorphic', 'differential', 'unchanged', 'census', 'speed', 'regenerate', 'dev_run', 'volatile_diff', 'scope', 'defects') if name in globals()}


if __name__ == '__main__':
    sys.exit(main())
