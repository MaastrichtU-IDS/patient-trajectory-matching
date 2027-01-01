#!/usr/bin/env python3
"""D61: partial matching, measured. The tool's commands, and the rules they evaluate (plan section 5).

    census           the split of today's non-matches by the served partial (class and k), by group and setting
    structure        rule 4: the served partial's structure against an evaluator that asks every sub-request itself
    step_counts      rule 15: the served per-step counts against independent single-step requests
    unchanged        rule 1: no existing answer changes with the flag, nor against the merge base
    coupled          rule 4's and 15's coupled-case fixture (a 432-patient store): build and assertion

Every request goes through the served path, `store_trajectory.TrajectoryStore.match` in process, with `partial: true`.
The evaluator is independent of `patterns/store_partial.py`: it has its own `anchor_steps` and `check_part` (the
restriction, written from the plan's section 2), asks the sub-requests itself through the same served path with the flag
off, and reads the statuses of those answers, never the served partial's categories. `tools/test_d61_measure.py` imports
no module of the code under test through it (an import check).

A run names its cohorts (`--cohorts page,4601,5201-5203`); the ruled seeds (7701-7760) and the ruled worlds labels are
refused without `--ruled`, and only `--ruled` writes to `verification/`. Development output goes to `--output`.
Development data only: the page cohort and seeds 4601, 5201-5203.
"""
from __future__ import annotations

import argparse
import contextlib
from collections import Counter, defaultdict
from itertools import combinations
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MINUTE = 60_000_000
NONMATCH = ('none', 'not_comparable')
FOUND = ('exact', 'possible')
PROFILES = {'arms': 'd61-arms-1.0', 'census': 'd61-census-1.0', 'worlds': 'd61-worlds-1.0', 'defects': 'd61-defects-1.0',
            'latency': 'd61-latency-1.0'}
REPORTS = {k: f'verification/d61-{k}-report.json' for k in PROFILES}
# Ruled (never run before the ruled run): arms on 7701-7730, extended in order through 7760 while a stated template has fewer than
# 30 pooled Dravet non-matches; worlds and defects at two labels of their own.
ARM_SEEDS = tuple(range(7701, 7731))
ARM_EXTEND = tuple(range(7731, 7761))
RULED_SEEDS = ARM_SEEDS + ARM_EXTEND
WORLDS_SEED, DEFECTS_SEED = 'd61-rule', 'd61-defects-rule'
RULED_LABELS = (WORLDS_SEED, DEFECTS_SEED)
DEV_COHORTS = 'page,4601,5201-5203'
FIXTURE_COHORTS = (12, 60, 67, 107, 110, 133, 181, 183, 205)       # D54's pool cohorts; cohort i is seed 20261103 + i (rule 4)
FIXTURE_SHAPE = 'event frequency under the 3rd seizure for 12 months'   # D52d's request (the count step A coupled with the 3rd-seizure anchor)
STEP_KEYS = ('uncovered_steps', 'unrecorded_steps', 'excluded_steps')   # the evaluator's own list of a not_comparable's step lists
SPLIT = {'part': 'part', 'nothing': 'nothing', 'nothing (not comparable)': 'nothing_not_comparable', 'undecided': 'undecided'}


# --- seeds, labels, outputs: the ruled ones only with --ruled -----------------------------------------------------------

def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_SEEDS[-1]


def cohorts_of(text):
    """['page', 4601, 5201, ...] from 'page,4601,5201-5203'."""
    out = []
    for part in text.split(','):
        part = part.strip()
        if part == 'page':
            out.append('page')
        elif '-' in part:
            a, b = part.split('-')
            out.extend(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def check_cohorts(cohorts, ruled=False):
    """The cohorts a run may name: the ruled seeds only with --ruled."""
    if not ruled and any(is_ruled_seed(c) for c in cohorts):
        raise SystemExit('seeds 7701-7760 are the ruled seeds; they run only with --ruled')
    return cohorts


def check_label(label, ruled=False):
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    return label


def output_for(args, name):
    """A command writes to `verification/` only in the ruled run; otherwise it needs --output."""
    if getattr(args, 'output', None):
        return args.output
    if getattr(args, 'ruled', False):
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS[name]})')


def write(output, report):
    text = json.dumps(report, indent=1) + '\n'
    if output:
        Path(output).write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)


# --- the reports' bindings (D61b): `artifacts` and `result_sha256` ---------------------------------------------------------

# What D61's measurement loads and reads, beyond what E0d's set holds (D61b plan, review edit 4). The set follows E0d's convention
# literally (E0d's own tool left out), and a test holds that every repository module a small census, worlds and arms run loads is in
# it. Not modules: `option_sweep.js` (read by `e3d_requests.cjs`), the generator (the cohort) and the mention-time data folder, which
# E0d's set lists.
D61_FILES = (
    'patterns/store_partial.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py', 'tools/d61_measure.py',
    'tools/d61_arms.py', 'demos/mockups/e3d_requests.cjs', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/shared/core.js',
    'demos/mockups/trajectory/app.js', 'demos/mockups/d61_partial.cjs', 'demos/mockups/option_sweep.js',
    'patterns/execution_store.py', 'patterns/store_conditions_coded.py', 'patterns/trajectory_graph.py',
    'demos/mockups/index_simplify.py', 'demos/mockups/index_hull.py',
    'demos/mockups/server.py', 'demos/mockups/match_worker.py',      # the latency report's hosted digests, read by the image check
    # the loaded modules outside E0d's set (review edit 4)
    'patterns/series_values.py', 'patterns/store_conditions_relative.py', 'tools/benchmark_index_anchor.py',
    'tools/scaling_build_worker.py', 'tools/e1_truth_strip.py', 'patterns/_resources.py', 'patterns/__init__.py',
    # W17 (T39): the negatives sidecar module, loaded through `store_conditions`'s dispatch
    'patterns/store_negatives.py')


def artifact_files():
    """E0d's artifact set without E0d's own tool, plus D61's files."""
    # Loaded by path, not imported: E0d's own test requires that no module import its tool (it stays a leaf). Its `ARTIFACTS` is
    # computed at load, from E3d's set and the data folder's glob, so it is read from the tool itself, never copied here.
    import importlib.util
    spec = importlib.util.spec_from_file_location('_e0d_measure_set', ROOT / 'tools/e0d_measure.py')
    e0d_measure = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = e0d_measure
    try:
        spec.loader.exec_module(e0d_measure)
    finally:
        sys.modules.pop(spec.name, None)
    return tuple(sorted((set(e0d_measure.ARTIFACTS) - {'tools/e0d_measure.py'}) | set(D61_FILES)))


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in artifact_files()}


# Per report, the paths a rerun does not reproduce (timings, the merge base's name, the scope of the branch): outside `result_sha256`
# and outside the comparison with the committed report (`compare_d61`). Latency is nothing but timings and their bars, but for its
# counts, its stops and the hosted digests the image step reads.
RESULT_EXCLUDE = {
    'census': ('/partial_ms_median', '/rule_13_scope'),
    'arms': (),
    'worlds': ('/seconds',),
    'defects': ('/seconds',),
    'latency': ('/partial_ms', '/main_ratio_flag_over_plain', '/wall_over_deadline_plus_longest', '/bars', '/failure_total'),
    'compare': ('/base',)}


def result_digest(report, name):
    """E0d's `result_digest` (the report without its `artifacts`, `timings_seconds` and own digest), also without the paths this
    report's rerun does not reproduce (`RESULT_EXCLUDE`)."""
    body = drop_paths({k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256')},
                      RESULT_EXCLUDE.get(name, ()))
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def bind(report, name):
    """The report with its `artifacts` (the sha256 of each file it depends on) and `result_sha256`, which the provenance gate
    reads: a change to any of those files makes the report stale."""
    report['artifacts'] = artifacts()
    report['result_sha256'] = result_digest(report, name)
    return report


# --- the evaluator's own reading of a request (never `store_partial`'s) ------------------------------------------------

def spec_of(case):
    """The served request of a census case."""
    return {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor') if case.get(k) is not None}


def hidden_of(spec):
    index = spec.get('index')
    return list(dict.fromkeys(x['step'] for x in (index['start'], index['end']) if x)) if index else []


def anchor_steps(query, conditions, hidden):
    """The user steps identical to a hidden step: the hidden step is `first` or `last` with no condition, the user step has its
    concept and occurrence, no condition and no relaxation naming it (plan section 2)."""
    cond = set((conditions or {}).get('steps') or ())
    named = {x['step'] for x in [*query.get('relaxations', ()), *(conditions or {}).get('relaxations', ())] if 'step' in x}
    heads = {(s['concept'], s.get('occurrence')) for s in query['steps']
             if s['id'] in hidden and s.get('occurrence') in ('first', 'last') and s['id'] not in cond}
    return [s['id'] for s in query['steps']
            if s['id'] not in hidden and s['id'] not in cond and s['id'] not in named and (s['concept'], s.get('occurrence')) in heads]


def check_part(query, conditions, keep, hidden):
    """The sub-request for the counted steps `keep`, from plan section 2: the steps `keep` plus the fixed ones (hidden and
    anchor-identical), every relation whose two ends are among those or START or END, each kept step's conditions whole,
    no relaxation, budget 0, the request's own search budget. The profile: a gene request with no gene step left is 1.3 under
    coded only, else 1.2 with a relative condition left, else 1.1; a stated sub-request with no condition left carries none."""
    live = set(keep) | set(hidden) | set(anchor_steps(query, conditions, hidden))
    ends = live | {'START', 'END'}
    sub = {key: value for key, value in query.items() if key not in ('steps', 'relations', 'relaxations', 'budget')}
    sub['steps'] = [s for s in query['steps'] if s['id'] in live]
    sub['relations'] = [r for r in query.get('relations', ()) if r['from'] in ends and r['to'] in ends]
    sub['relaxations'] = []
    sub['budget'] = '0'
    if not conditions:
        return sub, None
    kept = {sid: raw for sid, raw in (conditions.get('steps') or {}).items() if sid in live}
    coded = 'exclude_kinds' in conditions
    profile = conditions['profile']
    if 'gene' in profile and not any('gene' in raw for raw in kept.values()):
        profile = 'execution-store-conditions-1.3' if coded else (
            'execution-store-conditions-1.2' if any('relative' in raw for raw in kept.values()) else 'execution-store-conditions-1.1')
    if not kept and not coded:
        return sub, None
    out = {key: value for key, value in conditions.items() if key not in ('steps', 'relaxations', 'profile')}
    out.update(profile=profile, steps=kept)
    return sub, out


def sub_spec(spec, keep):
    """The served request for the counted steps `keep`: the request's own windows and index block."""
    hidden = hidden_of(spec)
    query, conditions = check_part(spec['query'], spec.get('conditions'), keep, hidden)
    out = {k: v for k, v in spec.items() if k not in ('query', 'conditions')}
    out['query'] = query
    if conditions is not None:
        out['conditions'] = conditions
    return out


def category(result):
    """found | absent | undecided | uncovered, from a sub-result's own status."""
    status = result['status']
    if status in FOUND:
        return 'found'
    if status == 'none':
        return 'absent' if result.get('complete', True) else 'undecided'
    if status == 'not_comparable':
        return 'uncovered'
    return 'undecided'


def full_category(main_result):
    """The category of the set of all counted steps, from the main answer (the unrelaxed request itself): a `none` says the
    unrelaxed request has no binding, complete or not (an incomplete one is incomplete about relaxations, which a sub-request
    has none of); a `not_comparable` claims nothing; the examined results are no others."""
    return {'none': 'absent', 'not_comparable': 'uncovered'}.get(main_result['status'], 'undecided')


def lattice_facts(steps, cats, carry_undecided=True):
    """From each set's category (an exhaustive reading: {frozenset: category}, sets of size 1 to n - 1), the sets the
    level-wise lattice tries and what it finds: ({set: category} tried, found, absent). A set is tried when it is a single or
    every subset one smaller was tried and found (or, carrying undecided sets, undecided). The set of all steps is the main
    request, whose own answer `cats` holds."""
    tried = {}
    for size in range(1, len(steps) + 1):
        for combo in combinations(steps, size):
            s = frozenset(combo)
            if size == 1 or all(s - {x} in tried and tried[s - {x}] in (('found', 'undecided') if carry_undecided else ('found',))
                                for x in s):
                tried[s] = cats[s]
    return tried


def expected_partial(spec, main_result, cats, period, steps, anchors, sub_result, carry_undecided=True, stopped=False):
    """What the plan says one examined patient's partial is, from the raw categories of the evaluator's own sub-requests.

    `cats` {frozenset: category} for every set of size 1 to n (the set of all steps: the main answer's); `sub_result(set)` the sub-result (for bindings, reasons);
    `period` the category of the fixed-only request (None without fixed steps). Returns the expected fields."""
    n = len(steps)
    tried = lattice_facts(steps, cats, carry_undecided)
    found = [s for s, c in tried.items() if c == 'found']
    absent = {s for s, c in tried.items() if c == 'absent'}
    if period == 'absent':
        absent.add(frozenset())
    k = max((len(s) for s in found), default=0)
    proven = set().union(*found) if found else set()
    step_map, reasons = {}, {}
    for x in steps:
        c = cats[frozenset([x])]
        if x in proven:
            step_map[x] = 'found'
        else:
            step_map[x] = {'absent': 'absent', 'uncovered': 'not_comparable', 'undecided': 'undecided'}[c]
            if c == 'uncovered':
                r = sub_result(frozenset([x]))
                reasons[x] = {'reason': r.get('reason'), **{key: r[key] for key in STEP_KEYS if key in r}}
    if k:
        klass = 'part'
    elif set(step_map.values()) == {'absent'}:
        klass = 'nothing'
    elif set(step_map.values()) <= {'absent', 'not_comparable'}:
        klass = 'nothing (not comparable)'
    else:
        klass = 'undecided'
    complete = True if k >= n else (not stopped and all(any(a <= frozenset(c) for a in absent) for c in combinations(steps, k + 1)))
    out = {'n': n, 'k': k, 'class': klass, 'steps': step_map, 'not_comparable': reasons, 'complete': complete,
           'anchor': anchors, 'largest': None, 'relations': {}, 'found_sets': [sorted(x) for x in found]}
    out['period'] = None if period is None else {'found': 'found', 'absent': 'absent', 'uncovered': 'not_comparable'}.get(period, 'undecided')
    if k:
        relations = [r for r in spec['query'].get('relations', ()) if r['from'] in steps and r['to'] in steps]
        order = {x: i for i, x in enumerate(steps)}

        def key(s):
            r = sub_result(s)
            return (0 if r['status'] == 'exact' else 1, -sum(1 for q in relations if q['from'] in s and q['to'] in s),
                    sorted(order[x] for x in s))
        best = min((s for s in found if len(s) == k), key=key)
        r = sub_result(best)
        out['largest'] = {'steps': [x for x in steps if x in best], 'certainty': r['status'], 'binding': r.get('binding', {})}
        held = {q['id']: 'holds' for q in relations if q['from'] in best and q['to'] in best}
        related = {frozenset((q['from'], q['to'])) for q in relations}
        for a, b in combinations(out['largest']['steps'], 2):
            if frozenset((a, b)) not in related:
                held[f'{a}+{b}'] = 'unrelated'
        out['relations'] = held
    return out


def served_sets(spec, main, cats_of, steps):
    """The patients each set is asked over in the served lattice, from the evaluator's own reading: level 1 and the fixed-only
    check over every windowed non-match, relaxed or unresolved patient, a larger set over the examined patients that tried it.
    Returns (level1, {set: [pids]}) for the sets of two or more steps."""
    results = {r['patient_id']: r for r in main['results']}
    level1 = [pid for pid, r in results.items() if r['status'] in (*NONMATCH, 'relaxed', 'unresolved')]
    tried = defaultdict(list)
    for pid, cats in cats_of.items():
        for s in lattice_facts(steps, cats):
            if len(s) >= 2 and len(s) < len(steps):
                tried[s].append(pid)
    return level1, dict(tried)


def stopped_checks(pid, p, exp, fails):
    """What a stop cannot excuse, for a patient whose lattice stopped: every step the served partial decided equals the
    evaluator's (only `not_asked` may differ, and an undecided single may be proven found by a superset the stop never
    reached), every found set it reports is found for the evaluator (so its k is at most the evaluator's, and `largest` is
    one of the found sets), `nothing` only where the evaluator says `nothing`, and `complete` is false."""
    for x, v in p['steps'].items():
        if v == 'not_asked' or v == exp['steps'][x] or (v == 'undecided' and exp['steps'][x] == 'found'):
            continue
        fails.append(('a stopped patient\'s decided step differs', pid, f"{x}: served {v}, evaluator {exp['steps'][x]}"))
    if p['k'] > exp['k']:
        fails.append(('a stopped patient\'s k exceeds the evaluator\'s', pid, f"served {p['k']}, evaluator {exp['k']}"))
    if p['largest'] is not None and frozenset(p['largest']['steps']) not in {frozenset(s) for s in exp['found_sets']}:
        fails.append(('a stopped patient\'s largest is not a found set', pid, str(p['largest']['steps'])))
    if p['class'] == 'nothing' and exp['class'] != 'nothing':
        fails.append(('a stopped patient is served nothing', pid, f"evaluator {exp['class']}"))
    if p['complete']:
        fails.append(('a stopped patient is complete', pid, ''))
    if (p['k'] >= 1) != (p['class'] == 'part'):
        fails.append(('k >= 1 iff part', pid, f"{p['k']} {p['class']}"))
    if 'not_asked' in p['steps'].values() and p['class'] == 'nothing':
        fails.append(('a not_asked step is never nothing', pid, str(p['steps'])))


def downward_closure(pid, cats, period, fails):
    """The evaluator's raw reading is consistent: no set found while a subset is absent (the fixed steps alone included)."""
    for s, c in cats.items():
        if c != 'found':
            continue
        if period == 'absent':
            fails.append(('downward closure', pid, f'{sorted(s)} found while the period is absent'))
        for size in range(1, len(s)):
            for t in combinations(sorted(s), size):
                if cats.get(frozenset(t)) == 'absent':
                    fails.append(('downward closure', pid, f'{sorted(s)} found while {list(t)} is absent'))


def check_structure(spec, main, served, ask, carry_undecided=True, stats=None, recheck=None):
    """Rule 4 for one request: the served partial against the evaluator's. `main` is the answer without the flag, `served` the
    answer with it, `ask(keep)` the evaluator's own sub-request answer {patient id: result} for the counted steps `keep`
    (`frozenset()` for the fixed steps alone), over every patient. Returns (failures, examined): failures are
    (check, patient, detail) triples. It checks every field of every examined patient's partial, a stopped patient's too
    (what a stop cannot excuse). `stats` (a Counter) gets the stopped patients and requests, and the R1 cases: when a field
    differs and `recheck(keep, pids)` (the same sub-request over exactly the patients the served lattice asked it over) makes
    the evaluator agree, the difference is the patient-set dependence of c3, reported as R1 and not a failure."""
    stats = Counter() if stats is None else stats
    query, conditions = spec['query'], spec.get('conditions')
    hidden = hidden_of(spec)
    anchors = anchor_steps(query, conditions, hidden)
    steps = [s['id'] for s in query['steps'] if s['id'] not in hidden and s['id'] not in anchors]
    n = len(steps)
    fails = []
    results = {r['patient_id']: r for r in main['results']}
    examined = [pid for pid, r in results.items() if r['status'] in NONMATCH] if n >= 2 else []
    got = {r['patient_id']: r['partial'] for r in served['results'] if 'partial' in r}
    if sorted(got) != sorted(examined):
        fails.append(('partial on exactly the examined results', None, f'served {len(got)}, expected {len(examined)}'))
    if sum(served['partial_counts'].values()) - served['partial_counts']['stopped'] != len(examined):
        fails.append(('partial_counts sums to the examined results', None, str(served['partial_counts'])))
    if n < 2:
        return fails, 0
    if served.get('partial_steps') != steps:
        fails.append(('counted steps', None, f"{served.get('partial_steps')} against {steps}"))
    stopped_all = 'partial_stopped' in served
    if stopped_all:
        stats['stopped_requests'] += 1
    subs = {}
    for size in range(1, n):
        for combo in combinations(steps, size):
            s = frozenset(combo)
            subs[s] = ask(s)
    fixed = bool(hidden or anchors)
    period = {pid: category(r) for pid, r in ask(frozenset()).items()} if fixed else {}

    def expected(pid, subs_of, period_of):
        cats = {s: category(subs_of[s][pid]) for s in subs_of}
        cats[frozenset(steps)] = full_category(results[pid])
        return cats, expected_partial(spec, results[pid], cats, period_of.get(pid) if fixed else None, steps, anchors,
                                      lambda s: subs_of[s][pid], carry_undecided, stopped_all)

    def compare(pid, p, exp):
        out = []
        mine = {'n': p['n'], 'k': p['k'], 'class': p['class'], 'steps': p['steps'], 'not_comparable': p['not_comparable'],
                'complete': p['complete'], 'anchor': p['anchor'], 'relations': p['relations']}
        for field in ('n', 'k', 'class', 'steps', 'not_comparable', 'complete', 'anchor', 'relations'):
            if mine[field] != exp[field]:
                out.append((field, pid, f'served {mine[field]!r}, evaluator {exp[field]!r}'))
        if fixed:
            if p.get('period') != exp['period']:
                out.append(('period', pid, f"served {p.get('period')!r}, evaluator {exp['period']!r}"))
        elif 'period' in p:
            out.append(('period', pid, 'present without fixed steps'))
        want, have = exp['largest'], p['largest']
        if (want is None) != (have is None) or (want is not None and (
                want['steps'] != have['steps'] or want['certainty'] != have['certainty'] or want['binding'] != have['binding'])):
            out.append(('largest', pid, f"served {None if have is None else (have['steps'], have['certainty'])}, "
                                        f"evaluator {None if want is None else (want['steps'], want['certainty'])}"))
        return out

    cats_of, rechecked = {}, None
    for pid in examined:
        cats_of[pid] = {s: category(subs[s][pid]) for s in subs}
        cats_of[pid][frozenset(steps)] = full_category(results[pid])
    for pid in examined:
        if pid not in got:
            continue
        p = got[pid]
        cats, exp = expected(pid, subs, period)
        downward_closure(pid, cats, period.get(pid) if fixed else None, fails)
        if p.get('period') == 'absent' and p['k'] >= 1:
            fails.append(('downward closure', pid, 'a part is served while the period is absent'))
        if p['stopped']:
            stats['stopped_patients'] += 1
            stopped_checks(pid, p, exp, fails)
            continue
        if 'not_asked' in p['steps'].values():
            fails.append(('not_asked only in stopped partials', pid, str(p['steps'])))
        found = compare(pid, p, exp)
        if found and recheck is not None:
            if rechecked is None:
                level1, per_set = served_sets(spec, main, cats_of, steps)
                again = {s: recheck(s, level1 if len(s) == 1 else per_set.get(s, [])) for s in subs}
                again_period = recheck(frozenset(), level1) if fixed else {}
                rechecked = ({s: {**subs[s], **again[s]} for s in subs}, {**period, **{q: category(r) for q, r in again_period.items()}})
            _, exp2 = expected(pid, rechecked[0], rechecked[1])
            if not compare(pid, p, exp2):
                stats['r1_patient_set_differences'] += 1
                found = []
        fails.extend(found)
        if results[pid]['status'] == 'none' and p['k'] >= n:
            fails.append(('k < n under every none', pid, str(p['k'])))
        have = p['largest']
        if have is not None:
            for step in have['steps']:
                if p['steps'].get(step) != 'found':
                    fails.append(('every step of largest is found', pid, step))
            for key in p['relations']:
                ends = key.split('+') if '+' in key else [r for q in query['relations'] if q['id'] == key for r in (q['from'], q['to'])]
                if not all(e in have['steps'] for e in ends):
                    fails.append(('relations only on pairs of largest', pid, key))
        elif p['relations']:
            fails.append(('relations only on pairs of largest', pid, str(p['relations'])))
        if (p['k'] >= 1) != (p['class'] == 'part'):
            fails.append(('k >= 1 iff part', pid, f"{p['k']} {p['class']}"))
    if stopped_all:
        for pid, p in got.items():
            if p['complete'] and not p['stopped']:
                fails.append(('a stopped lattice is never complete', pid, ''))
    return fails, len(examined)


def lattices_differ(spec, main, ask):
    """Per examined patient, whether the carry-undecided lattice and the found-only lattice (the planted 'pass on only found'
    defect) give a different (k, complete): the coupled case. The evaluator's own reading: {pid: ((k, complete), (k, complete))}."""
    query, conditions = spec['query'], spec.get('conditions')
    hidden = hidden_of(spec)
    anchors = anchor_steps(query, conditions, hidden)
    steps = [s['id'] for s in query['steps'] if s['id'] not in hidden and s['id'] not in anchors]
    results = {r['patient_id']: r for r in main['results']}
    examined = [pid for pid, r in results.items() if r['status'] in NONMATCH]
    subs = {frozenset(c): ask(frozenset(c)) for size in range(1, len(steps)) for c in combinations(steps, size)}
    period = {pid: category(r) for pid, r in ask(frozenset()).items()} if (hidden or anchors) else {}
    out = {}
    for pid in examined:
        cats = {s: category(subs[s][pid]) for s in subs}
        cats[frozenset(steps)] = full_category(results[pid])
        row = []
        for carry in (True, False):
            e = expected_partial(spec, results[pid], cats, period.get(pid), steps, anchors, lambda s, pid=pid: subs[s][pid], carry)
            row.append((e['k'], e['complete']))
        out[pid] = tuple(row)
    return out


# --- the served path ---------------------------------------------------------------------------------------------------

# D61c: `status()['memory_tables']` of every store `Served` starts (not the fixture's, which `served_over` wraps unstarted and never
# copies), so that `compare_d61c` can require the copy into memory in force on each (no fallback to views through the row cap).
MEMORY_TABLES_SEEN = []


class Served:
    """A `TrajectoryStore` over a cohort (the page's or a generated one), and the evaluator's asks through it."""

    def __init__(self, cohort_path, root, store=None):
        import store_trajectory
        self.module = store_trajectory
        if store is not None:      # an already opened store (the fixture's)
            self.store = store
            return
        self.store = store_trajectory.TrajectoryStore(cohort=cohort_path, root=root).start()
        status = self.store.status()
        if not status.get('available'):
            raise SystemExit(f"the served store is not available: {status.get('error')}")
        MEMORY_TABLES_SEEN.append(status.get('memory_tables'))

    def match(self, spec, partial=False):
        return self.store.match({**spec, 'partial': True} if partial else spec)

    def asker(self, spec):
        """`ask(keep)` for `check_structure`: the evaluator's own sub-request through the served path, cached."""
        cache = {}

        def ask(keep):
            key = frozenset(keep)
            if key not in cache:
                answer = self.match(sub_spec(spec, key))
                cache[key] = {r['patient_id']: r for r in answer['results']}
            return cache[key]
        return ask

    def restricted_asker(self, spec):
        """`ask(keep, pids)`: the same sub-request with the windows of every other patient left out, as the served lattice
        asks it (c3 reads the windowed set), for the R1 recheck."""
        cache = {}

        def ask(keep, pids):
            key = (frozenset(keep), frozenset(pids))
            if key not in cache:
                sub = sub_spec(spec, key[0])
                sub['windows'] = {pid: (w if pid in key[1] else None) for pid, w in spec['windows'].items()}
                cache[key] = {r['patient_id']: r for r in self.match(sub)['results']}
            return cache[key]
        return ask

    def pair(self, spec):
        """(plain, flagged, failure, code): the answers without and with the flag. A refusal of only one of them is a failure
        (rule 1: the answer is equal, by code when it is a refusal); both refusing with one code is no failure."""
        error = self.module.RequestError
        plain = flagged = plain_code = flagged_code = None
        self.plain_seen = {}
        try:
            with capture_main() as self.plain_seen:     # W4: the plain answer's context and snapshot identity (`result_sha256`)
                plain = self.match(spec)
        except error as e:
            plain_code = refusal(e)
        try:
            flagged = self.match(spec, partial=True)
        except error as e:
            flagged_code = refusal(e)
        if plain is not None and flagged is not None:
            return plain, flagged, None, None
        if plain is None and flagged is None:
            if plain_code != flagged_code:
                return None, None, ('the refusal codes differ with the flag', f'{plain_code} / {flagged_code}'), plain_code
            return None, None, None, plain_code
        if plain is not None:
            return None, None, ('refused only with the flag', flagged_code), flagged_code
        return None, None, ('refused only without the flag', plain_code), plain_code

    def close(self):
        self.store.close()


def store_origin(store):
    """The store's earliest event start, to the minute below: the fixture's one common birth, so that times in whole minutes
    from it are within the served request's limit (the D54 pool's clock is absolute)."""
    (lo,), = store.query('SELECT min(start_lo) FROM events')
    return lo // MINUTE * MINUTE


def served_over(snapshot):
    """A `TrajectoryStore` over an already built snapshot (the coupled-case fixture), every patient born at the store's
    origin. The same `match` as the served one."""
    import store_trajectory
    from patterns import execution_store as es
    store = es.open_store(snapshot)
    ts = store_trajectory.TrajectoryStore()
    ts._store = store
    origin = store_origin(store)
    ts.births = {pid: origin for pid, in store.query('SELECT patient_id FROM patients')}
    ts.events = {}
    ts.patients = len(ts.births)
    ts._ready.set()
    return ts


class Cohorts:
    """The cohorts of a run: each a cohort file, a served store and its requests."""

    def __init__(self, names, node, which, tmp, requests=None):
        import e3d_measure as e3d
        self.e3d, self.e0 = e3d, e3d.e0
        self.items = []
        for name in names:
            if name == 'page':
                path = self.e3d.SERVED
                asked = json.loads(Path(requests).read_text()) if requests else self.e3d.requests_of(path, node, which)
            else:
                path = Path(tmp) / f'cohort-{name}.json'
                self.e0.generate(int(name), path)
                asked = self.e3d.requests_of(path, node, 'templates')
            served = Served(path, Path(tmp) / f'root-{name}')
            self.items.append((str(name), served, asked['cases']))

    def close(self):
        for _, served, _ in self.items:
            served.close()


def node_of(args):
    NODE_DEFAULT = str(Path.home() / "ptm-local/bin/node")
    return getattr(args, 'node', None) or os.environ.get('NODE') or NODE_DEFAULT


def group_of(name):
    key = name.split(' | ')[0]
    return 'sweep' if key.startswith('sweep: ') else 'continuity' if 'without its gene step' in key else 'template'


def setting_of(case):
    return 'coded only' if 'exclude_kinds' in (case.get('conditions') or {}) else 'stated'


def refusal(error):
    return getattr(error, 'args', ['?'])[0]


# --- census ------------------------------------------------------------------------------------------------------------

def census_of(cohorts, with_partial=True):
    """The split of the examined non-matches by class, per setting and group (plan 3.1), from the served partial, with the full
    statuses, k, and the sub-requests the partial asked."""
    split = defaultdict(Counter)
    totals = defaultdict(Counter)
    kdist = defaultdict(Counter)
    kall = defaultdict(Counter)
    status =defaultdict(Counter)
    by_full = defaultdict(Counter)
    cost = defaultdict(list)
    refused, answered, with_examined, stopped, fails = Counter(), 0, 0, Counter(), Counter()
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            if with_partial:
                plain, answer, failure, code = served.pair(spec)
            else:
                plain, failure, code = None, None, None
                try:
                    answer = served.match(spec)
                except served.module.RequestError as error:
                    answer, code = None, refusal(error)
            if failure:
                fails[failure[0]] += 1
                continue
            if answer is None:
                refused[code] += 1
                continue
            answered += 1
            setting, group = setting_of(case), group_of(case['name'])
            n = len(answer.get('partial_steps', ()))
            examined = 0
            for r in answer['results']:
                key = r['status'] if r['status'] != 'none' else (
                    'none (FILTERED)' if r.get('reason') == 'FILTERED' else 'none' if r.get('complete', True) else 'none (incomplete)')
                status[setting][key + (' n>=2' if n >= 2 else ' n<=1')] += 1
                p = r.get('partial')
                if p is None:
                    continue
                examined += 1
                split[(group, setting)][p['class']] += 1
                totals[setting][p['class']] += 1
                kall[f"{setting} | n={p['n']}"][f"{p['k']}{'' if p['complete'] else '+'}"] += 1
                if group == 'template':
                    kdist[(case['name'], setting)][f"{p['k']}{'' if p['complete'] else '+'} of {p['n']}"] += 1
                by_full[setting][f"{r['status']}{'/' + r['reason'] if r.get('reason') else ''} -> {p['class']}"] += 1
            if examined:
                with_examined += 1
            if with_partial and n >= 2:
                cost[group].append(answer['partial_ms'])
            if answer.get('partial_stopped'):
                stopped[answer['partial_stopped']] += 1
    return {'cohorts': [c[0] for c in cohorts], 'requests': sum(len(c[2]) for c in cohorts), 'answered': answered,
            'refused': dict(refused), 'failures': dict(fails), 'failure_total': sum(fails.values()),
            'answered_with_an_examined_patient': with_examined, 'stopped_requests': dict(stopped),
            'totals': {s: {SPLIT[c]: v[c] for c in SPLIT} for s, v in sorted(totals.items())},
            'split': {f'{g} | {s}': {SPLIT[c]: v[c] for c in SPLIT} for (g, s), v in sorted(split.items())},
            'k_by_n': {key: dict(sorted(v.items())) for key, v in sorted(kall.items())},
            'k_by_template': {f'{n} | {s}': dict(sorted(v.items())) for (n, s), v in sorted(kdist.items())},
            'by_full_status': {s: dict(sorted(v.items())) for s, v in sorted(by_full.items())},
            'statuses': {s: dict(sorted(v.items())) for s, v in sorted(status.items())},
            'partial_ms_median': {g: sorted(v)[len(v) // 2] for g, v in sorted(cost.items()) if v}}


def census(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-census-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            report = census_of(cohorts.items)
        finally:
            cohorts.close()
        if getattr(args, 'with_u', False) or getattr(args, 'ruled', False):
            import d61_arms
            items, more = d61_arms.load_items(names, node_of(args), args.set, tmp, args.requests)
            try:
                report['rule_8_and_R2_nothing_against_U'] = d61_arms.nothing_against_u(items, tmp)
            finally:
                more.close()
    report['profile'] = PROFILES['census']
    write(output_for(args, 'census'), bind(report, 'census'))
    return report


# --- structure (rule 4) ------------------------------------------------------------------------------------------------

def structure_of(cohorts):
    fails, examined, requests, refused, stats = Counter(), 0, 0, Counter(), Counter()
    examples = []
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            main, part, failure, code = served.pair(spec)
            if failure:
                fails[failure[0]] += 1
                examples.append([name, case['name'], None, failure[0], failure[1]]) if len(examples) < 20 else None
                continue
            if main is None:
                refused[code] += 1
                continue
            try:
                found, count = check_structure(spec, main, part, served.asker(spec), stats=stats, recheck=served.restricted_asker(spec))
            except served.module.RequestError as error:
                found, count = [('an evaluator sub-request was refused', None, refusal(error))], 0
            requests += 1
            examined += count
            for check, pid, detail in found:
                fails[check] += 1
                if len(examples) < 20:
                    examples.append([name, case['name'], pid, check, detail])
    return {'cohorts': [c[0] for c in cohorts], 'requests': requests, 'refused': dict(refused), 'examined_patient_results': examined,
            'stopped_requests': stats['stopped_requests'], 'stopped_patients': stats['stopped_patients'],
            'r1_patient_set_differences': stats['r1_patient_set_differences'],
            'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples}


def structure(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-structure-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            report = structure_of(cohorts.items)
        finally:
            cohorts.close()
    report['profile'] = 'd61-structure-1.0'
    write(args.output, report)
    return report


# --- per-step counts (rule 15) -----------------------------------------------------------------------------------------

def check_step_counts(spec, main, served, ask, stats=None):
    """Rule 15 for one request: per counted step, the served `step_counts` against an independent single-step request over every
    windowed patient (`ask({step})`, the evaluator's `check_part`, through the served path). Returns (failures, steps checked,
    allowed differences, per step): a patient the full match finds whose independent single is undecided is the coupled
    case, added to the independent count and reported; a full-found patient whose single is absent or not comparable is a
    failure, as is any other difference. `step_counts_undecided` must equal the independent undecided singles among the
    patients the full match does not find, and `step_counts_complete` must be false iff that is non-zero for some step."""
    query, conditions = spec['query'], spec.get('conditions')
    hidden = hidden_of(spec)
    anchors = anchor_steps(query, conditions, hidden)
    steps = [s['id'] for s in query['steps'] if s['id'] not in hidden and s['id'] not in anchors]
    stats = Counter() if stats is None else stats
    if not steps:
        return [], 0, 0, {}
    if 'partial_stopped' in served and served.get('partial_stopped_level', 1) <= 1:
        stats['stopped_at_level_1'] += 1     # not-asked singles make the per-step counts differ legitimately: reported, not compared
        return [], 0, 0, {}
    results = {r['patient_id']: r for r in main['results']}
    full = {pid for pid, r in results.items() if r['status'] in FOUND}
    windowed = {pid for pid, r in results.items() if r['status'] != 'excluded'}
    fails, allowed, per = [], 0, {}
    undecided_total = 0
    for x in steps:
        single = {pid: category(r) for pid, r in ask(frozenset([x])).items() if pid in windowed}
        direct = sum(1 for c in single.values() if c == 'found')
        coupled = [pid for pid in full if single.get(pid) == 'undecided']
        bad = [pid for pid in full if single.get(pid) in ('absent', 'uncovered')]
        for pid in bad:
            fails.append(('a full-found patient whose single is absent or not comparable', x, pid))
        want = direct + len(coupled)
        have = served.get('step_counts', {}).get(x)
        if have != want:
            fails.append(('step_counts', x, f'served {have}, independent {direct} + {len(coupled)} coupled'))
        und = sum(1 for pid, c in single.items() if c == 'undecided' and pid not in full)
        undecided_total += und
        if served.get('step_counts_undecided', {}).get(x) != und:
            fails.append(('step_counts_undecided', x, f"served {served.get('step_counts_undecided', {}).get(x)}, independent {und}"))
        allowed += len(coupled)
        per[x] = {'direct': direct, 'coupled': len(coupled), 'served': have, 'undecided': und}
    if served.get('step_counts_complete') != (undecided_total == 0):
        fails.append(('step_counts_complete', None, f"served {served.get('step_counts_complete')}, undecided {undecided_total}"))
    if anchors:    # reported, not ruled: the anchor step's count is the full match's found patients plus the fixed-only found ones
        level1 = {pid for pid, r in results.items() if r['status'] in (*NONMATCH, 'relaxed', 'unresolved')}
        fixed_only = {pid: category(r) for pid, r in ask(frozenset()).items() if pid in level1}
        want = len(full) + sum(1 for c in fixed_only.values() if c == 'found')
        und = sum(1 for c in fixed_only.values() if c == 'undecided')
        stats['anchor_counts_checked'] += 1
        if any(served.get('anchor_counts', {}).get(a) != want for a in anchors) or served.get('anchor_counts_undecided') != und:
            stats['anchor_counts_differences'] += 1
    return fails, len(steps), allowed, per


def step_counts_of(cohorts):
    fails, steps, allowed, requests, refused, stats = Counter(), 0, 0, 0, Counter(), Counter()
    examples, coupled = [], {}
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            main, part, failure, code = served.pair(spec)
            if failure:
                fails[failure[0]] += 1
                continue
            if main is None:
                refused[code] += 1
                continue
            try:
                found, count, tolerated, per = check_step_counts(spec, main, part, served.asker(spec), stats)
            except served.module.RequestError as error:
                found, count, tolerated, per = [('an evaluator sub-request was refused', None, refusal(error))], 0, 0, {}
            requests += 1
            steps += count
            allowed += tolerated
            for check, x, detail in found:
                fails[check] += 1
                if len(examples) < 20:
                    examples.append([name, case['name'], x, check, detail])
            if tolerated:
                coupled[f"{name} | {case['name']}"] = per
    return {'cohorts': [c[0] for c in cohorts], 'requests': requests, 'refused': dict(refused), 'steps_checked': steps,
            'requests_stopped_at_level_1': stats['stopped_at_level_1'],
            'anchor_counts_checked': stats['anchor_counts_checked'], 'anchor_counts_differences': stats['anchor_counts_differences'],
            'allowed_coupled_differences': allowed, 'coupled': coupled, 'failures': dict(fails),
            'failure_total': sum(fails.values()), 'examples': examples}


def step_counts(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-steps-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            report = step_counts_of(cohorts.items)
        finally:
            cohorts.close()
    report['profile'] = 'd61-step-counts-1.0'
    write(args.output, report)
    return report


# --- unchanged (rule 1) ------------------------------------------------------------------------------------------------

def strip_partial(answer):
    """The answer without what `partial: true` adds: the top-level partial keys and each result's `partial`."""
    import store_trajectory
    out = {k: v for k, v in answer.items() if k not in store_trajectory.PARTIAL_KEYS}
    out['results'] = [{k: v for k, v in r.items() if k != 'partial'} for r in answer['results']]
    return out


def result_sha256(answer, context=None, identity=None):
    """The digest of what an answer holds that must not move: its results, counts and index block; with `context`, the store-level
    match context of the request's main call (`capture_main`) minus `artifacts` and `snapshot_id`; with `identity`, the snapshot's
    builder-free identity (`builder_free_identity`).

    W4 (amendment (a), plan 2.7): `context_id` digests the engine's artifact digests and the snapshot id, and the snapshot id
    digests the builder's own source (`execution_store.snapshot_identity`), so an edit to either moves `context_id` with no change
    in what the answer depends on. The digest therefore takes the context without those two keys, and in place of the snapshot id
    what names the snapshot's content: profile, input digest, closure version and each table's rows and content digest. The
    artifact digests stay bound by the reports' `artifacts` maps. Called with `answer` alone (an answer compared with another from
    the same code, as `check_unchanged` compares the flagged answer with the plain one), the digest is of the answer's results,
    counts and index alone; `unchanged` and its merge-base child `_digests` always pass both captures."""
    body = {'results': answer['results'], 'counts': answer['counts'], 'index': answer.get('index')}
    if context is not None:
        body['context'] = {k: v for k, v in context.items() if k not in CONTEXT_EXCLUDE}
    if identity is not None:
        body['identity'] = identity
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


# W4: the context keys a code edit moves with nothing the answer depends on changed (`result_sha256`). The engine's artifact
# digests (`execution_store.ENGINE_ARTIFACTS`) and the snapshot id, which digests the builder's artifacts.
CONTEXT_EXCLUDE = ('artifacts', 'snapshot_id')


def builder_free_identity(manifest):
    """`execution_store.snapshot_identity`'s inputs without `builder_artifacts`: the profile, the canonical input digest, the closure
    version and each table's rows and content digest, read from the opened store's manifest. Equal for two snapshots built from the
    same input with the same table contents by builders that differ only in their source (W4, plan 2.8)."""
    return {'profile': manifest['profile'], 'input_digest': manifest['input_digest'], 'closure_version': manifest['closure_version'],
            'tables': {n: {'rows': t['rows'], 'content_digest': t['content_digest']} for n, t in sorted(manifest['tables'].items())}}


@contextlib.contextmanager
def capture_main():
    """W4 (amendment (a)): `patterns.store_conditions.match` wrapped for the duration, so that the store-level result of the first
    call (the request's main match; `TrajectoryStore.match` calls it before any partial sub-request, `store_trajectory.py`) is
    recorded, which the served answer does not carry (it keeps only `context_id`). Yields a dict that holds, after the call,
    `context` (that result's `context`), `identity` (`builder_free_identity` of the store matched) and `query` (the query matched,
    index-simplified when the request has an index block). The module attribute is read at call time by every caller, so the wrap
    is seen by the served path. With no `patterns.store_conditions` importable (a stub merge base in the tests) nothing is wrapped
    and the dict stays empty, so the digest is the one-argument form and differs from a captured one: a missing capture fails the
    comparison, never passes it."""
    seen = {}
    try:
        from patterns import store_conditions as sc
    except ImportError:
        yield seen
        return
    original = sc.match

    def wrapped(store, query, windows, *args, **kwargs):
        out = original(store, query, windows, *args, **kwargs)
        if 'context' not in seen:
            seen.update(context=out.get('context'), identity=builder_free_identity(store.manifest), query=query)
        return out
    sc.match = wrapped
    try:
        yield seen
    finally:
        sc.match = original


def captured_sha256(answer, seen):
    """`result_sha256` of `answer` with what `capture_main` recorded for it (the one-argument form when nothing was)."""
    return result_sha256(answer, seen.get('context'), seen.get('identity'))


def check_unchanged(spec, plain, flagged, base_sha=None, seen=None):
    """Rule 1 for one request: the flagged answer minus the partial's fields against the plain answer (`result_sha256`), the
    plain answer against the merge base's digest when given, and `partial` on exactly the none and not_comparable results
    with a window in a request of at least two counted steps. Returns failures as (check, detail). W4: `seen` is what
    `capture_main` recorded for the plain answer; the merge base's digest is compared with `captured_sha256(plain, seen)`."""
    fails = []
    if result_sha256(strip_partial(flagged)) != result_sha256(plain):
        fails.append(('the answer with the flag, minus the partial, differs from the answer without it', ''))
    stripped, original = strip_partial(flagged), {k: v for k, v in plain.items() if k != 'elapsed_ms'}
    if {k: v for k, v in stripped.items() if k != 'elapsed_ms'} != original:
        fails.append(('a field other than the result digest differs with the flag', ''))
    if base_sha is not None and captured_sha256(plain, seen or {}) != base_sha:
        fails.append(('the answer differs from the merge base\'s', ''))
    hidden = hidden_of(spec)
    steps = [s for s in spec['query']['steps'] if s['id'] not in hidden and s['id'] not in anchor_steps(spec['query'], spec.get('conditions'), hidden)]
    expected = {r['patient_id'] for r in plain['results'] if r['status'] in NONMATCH} if len(steps) >= 2 else set()
    placed = {r['patient_id'] for r in flagged['results'] if 'partial' in r}
    if placed - expected:
        fails.append(('partial on a result that is not an examined one', str(sorted(placed - expected))[:200]))
    if expected - placed:
        fails.append(('an examined result without a partial', str(sorted(expected - placed))[:200]))
    counts = flagged['partial_counts']
    if sum(counts[c] for c in ('part', 'nothing', 'nothing_not_comparable', 'undecided')) != len(expected):
        fails.append(('partial_counts does not sum to the examined results', str(counts)))
    return fails


def clamp_budget(spec, budget):
    """D61c: the spec with its query's `search_budget` clamped to `budget` as the hosted server clamps it (`server.py`: a larger
    integer, or none, becomes `budget`); the spec itself when `budget` is None."""
    if budget is None:
        return spec
    query = spec['query']
    own = query.get('search_budget', budget)
    if 'search_budget' not in query or (type(own) is int and own > budget):
        own = budget
    return {**spec, 'query': {**query, 'search_budget': own}}


GRAPH_STATED = ('graph, stated findings', 'graph | stated findings')    # the page's Graph template, by its name in each request set


def unchanged_of(cohorts, base=None, budget=None):
    """Rule 1: every request with and without the flag, against the merge base's answers (`base`) when given. D61c: with `budget`
    each request's search budget is clamped to it first (as the merge-base child clamps it), and a partial is left out of the
    digest comparison only when the merge base stopped; a stop here alone is a failure."""
    fails, requests, refused, compared = Counter(), 0, Counter(), 0
    examples = []
    digested, stopped_out = 0, []        # D61b: the served partial against the merge base's, request by request
    graph_compared = []                  # D61c: the cohorts whose Graph (stated findings) partial was compared
    for name, served, cases in cohorts:
        for case in cases:
            spec = clamp_budget(spec_of(case), budget)
            plain, flagged, failure, code = served.pair(spec)
            seen = getattr(served, 'plain_seen', None) or {}     # W4: what `capture_main` recorded for the plain answer
            if failure:
                fails[failure[0]] += 1
                continue
            if plain is None:
                refused[code] += 1
                if base is not None and base.get(f"{name}|{case['name']}") != {'refused': code}:
                    fails['refused here, not at the merge base'] += 1
                continue
            requests += 1
            sha = None
            if base is not None:
                want = base.get(f"{name}|{case['name']}")
                sha = want.get('sha') if isinstance(want, dict) else None
                compared += 1
                if sha is None:
                    fails['the merge base refused or lacks this request'] += 1
                    sha = captured_sha256(plain, seen)
            for check, detail in check_unchanged(spec, plain, flagged, sha, seen):
                fails[check] += 1
                if len(examples) < 20:
                    examples.append([name, case['name'], check, detail])
            then = want.get('partial') if base is not None and isinstance(want, dict) else None
            if then is not None:         # a merge base that serves a partial (D61 and later): its digest, unless the merge base stopped
                if then['stopped']:
                    stopped_out.append([name, case['name'], then['stopped'], flagged.get('partial_stopped')])
                elif flagged.get('partial_stopped'):     # D61c: a stop on this side alone is a failure, never an exclusion
                    fails['stopped here, not at the merge base'] += 1
                    if len(examples) < 20:
                        examples.append([name, case['name'], 'stopped here, not at the merge base', flagged.get('partial_stopped')])
                else:
                    digested += 1
                    if case['name'] in GRAPH_STATED:
                        graph_compared.append(name)
                    if partial_digest(flagged) != then['digest']:
                        fails['the partial differs from the merge base\'s'] += 1
                        if len(examples) < 20:
                            examples.append([name, case['name'], 'the partial differs from the merge base\'s', ''])
    return {'cohorts': [c[0] for c in cohorts], 'requests': requests, 'refused': dict(refused),
            'compared_with_the_merge_base': compared, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples,
            'partial_digests_compared': digested, 'partial_digests_excluded_stopped': stopped_out,
            'graph_stated_compared': graph_compared, 'search_budget_clamp': budget}


def base_digests(code_root, cases_by_cohort, cohort_paths, budget=None):
    """{`cohort|case name`: {'sha': ...} or {'refused': code}}: the answers (without the flag) of the code at `code_root`, in a
    subprocess that imports `store_trajectory` from there."""
    with tempfile.TemporaryDirectory(prefix='d61-base-') as tmp:
        inp = Path(tmp) / 'in.json'
        inp.write_text(json.dumps({'cases': cases_by_cohort, 'cohorts': cohort_paths, 'root': str(code_root), 'tmp': tmp,
                                   'budget': budget}))
        out = Path(tmp) / 'out.json'
        subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), '_digests', str(inp), str(out)], check=True, cwd=tmp)
        return json.loads(out.read_text())


def _digests(inp, out):
    """The child of `base_digests`: run from the base checkout's code (its path first), never this tree's."""
    data = json.loads(Path(inp).read_text())
    root = Path(data['root'])
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import store_trajectory
    assert Path(store_trajectory.__file__).resolve().is_relative_to(root.resolve()), 'the base code was not the code imported'
    if (root / 'patterns/store_conditions.py').is_file():     # W4: `capture_main` wraps the merge base's entry, not this tree's
        from patterns import store_conditions
        assert Path(store_conditions.__file__).resolve().is_relative_to(root.resolve()), 'the base store_conditions was not imported'
    answers, budget = {}, data.get('budget')     # D61c: the same clamp as the branch side's, before both matches
    for name, path in data['cohorts'].items():
        store = store_trajectory.TrajectoryStore(cohort=path, root=Path(data['tmp']) / f'root-{name}').start()
        assert store.status().get('available'), store.status()
        for case in data['cases'][name]:
            spec = clamp_budget(spec_of(case), budget)
            try:
                with capture_main() as seen:     # W4: the merge base's own `store_conditions.match`, wrapped as on the branch side
                    plain = store.match(spec)
                answers[f"{name}|{case['name']}"] = {'sha': captured_sha256(plain, seen)}
                flagged = store.match({**spec, 'partial': True})
                if 'partial_counts' in flagged:       # a merge base before D61 serves no partial
                    answers[f"{name}|{case['name']}"]['partial'] = {'digest': partial_digest(flagged),
                                                                    'stopped': flagged.get('partial_stopped')}
            except store_trajectory.RequestError as error:
                answers[f"{name}|{case['name']}"] = {'refused': refusal(error)}
        store.close()
    Path(out).write_text(json.dumps(answers))


def unchanged(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-unchanged-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            base, budget = None, getattr(args, 'budget', None)
            if args.base:
                paths = {name: str(served.store.cohort_path) for name, served, _ in cohorts.items}
                base = base_digests(Path(args.base), {name: cases for name, _, cases in cohorts.items}, paths, budget)
            report = unchanged_of(cohorts.items, base, budget)
        finally:
            cohorts.close()
    report['profile'] = 'd61-unchanged-1.0'
    write(args.output, report)
    return report


# --- the coupled-case fixture (rules 4 and 15) -------------------------------------------------------------------------

def build_fixture(root):
    """The 432-patient store of nine D54 pool cohorts, relabelled as `scaling_build_worker` does (patient id
    `{index:04d}-{id}`, a clock per patient). Returns the snapshot path."""
    import scaling_build_worker as sbw
    from patterns import execution_store as es
    from patterns import synthetic_ingest as si
    gen = sbw.load_generator()
    header = prov = None
    patients = []
    for index in FIXTURE_COHORTS:
        seed = sbw.SEED_BASE + index
        cohort = json.loads(json.dumps(gen.serialise(gen.build(seed), seed), ensure_ascii=False))
        own = si.synthetic_header(cohort)
        if header is None:
            header, prov = own, si.synthetic_provenance(cohort, {})
        elif own['closure'] != header['closure']:
            raise ValueError('closure differs')
        for p in si.iter_patients(cohort, {}):
            p['patient_id'] = f"{index:04d}-{p['patient_id']}"
            p['clock_id'] = f"patient_{p['patient_id']}"
            patients.append(p)
    with es.StoreBuilder(root, {**header, 'dataset_id': 'd61-coupled-fixture'}) as b:
        for p in patients:
            b.add(p)
        return b.finish(prov), len(patients)


def three_step(spec):
    """D52d's shape with a third step C (stiripentol after B), the round-2 plan's variant."""
    import copy
    s = copy.deepcopy(spec)
    q = s['query']
    q['steps'].insert(2, {'id': 'C', 'concept': 'stiripentol', 'occurrence': 'any'})
    q['relations'] += [{'id': 'edge:1', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 0},
                       {'id': 'index:scope:C', 'kind': 'after', 'from': 'START', 'to': 'C', 'min': 0},
                       {'id': 'index:scope-start:C', 'kind': 'after', 'from': '@index_start', 'to': 'C', 'min': 0}]
    return s


def coupled_requests(snapshot, node, tmp):
    """{label: request spec in minutes} for D52d's 'event frequency under the 3rd seizure', two-step and three-step, over the
    fixture store's base windows (D52d's rule: each patient's first record to its last coverage)."""
    import benchmark_index_anchor as bia
    from patterns import execution_store as es
    path = Path(tmp) / 'd52d-requests.json'
    subprocess.run([node, str(ROOT / 'demos/mockups/d52_anchor.cjs'), 'requests', '--output', str(path)], check=True, cwd=ROOT,
                   capture_output=True)
    data = json.loads(path.read_text())
    with es.open_store(snapshot) as store:
        base, origin = bia.base_windows(bia.scale_facts(store)), store_origin(store)
    windows = {pid: {'start': (w['start'] - origin) // MINUTE, 'end': -(-(w['end'] - origin) // MINUTE)} for pid, w in base.items()}
    candidate = data['scale'][FIXTURE_SHAPE]['candidate']
    out = {}
    for label, c in (('two-step', candidate), ('three-step', three_step(candidate))):
        out[label] = {'query': c['query'], 'conditions': c['conditions'], 'index': c['index'], 'windows': windows}
    return out


def coupled_check(spec, served):
    """The fixture's assertion for one request: the served partial against the evaluator (rule 4: 0 failures), the carry and
    found-only lattices differing on at least one examined patient (otherwise vacuous), and the anchor step's derived count
    against the direct one (rule 15). Returns the figures."""
    main = served.match(spec)
    part = served.match(spec, partial=True)
    ask = served.asker(spec)
    fails, examined = check_structure(spec, main, part, ask)
    differ = {pid: v for pid, v in lattices_differ(spec, main, ask).items() if v[0] != v[1]}
    counts_fails, steps, allowed, per = check_step_counts(spec, main, part, ask)
    return {'examined': examined, 'structure_failures': len(fails), 'structure_examples': fails[:5],
            'lattice_differences': len(differ), 'lattice_examples': {pid: v for pid, v in sorted(differ.items())[:5]},
            'step_counts': part.get('step_counts'), 'per_step': per, 'coupled_full_matches': allowed,
            'step_count_failures': len(counts_fails), 'partial_requests': part['partial_requests'],
            'vacuous': not differ}


def finish_coupled(report):
    """The fixture's verdict fields: vacuous (the lattices never differ), rule 15's floor (at least one coupled full match: a full
    match whose single is undecided) and the failure total that the exit code reads."""
    reqs = report['requests'].values()
    report['vacuous'] = all(r['vacuous'] for r in reqs)
    report['coupled_full_matches'] = sum(r['coupled_full_matches'] for r in reqs)
    report['coupled_floor_met'] = report['coupled_full_matches'] >= 1
    report['failure_total'] = sum(r['structure_failures'] + r['step_count_failures'] for r in reqs) + (0 if report['coupled_floor_met'] else 1)
    return report


def coupled(args):
    node = node_of(args)
    with tempfile.TemporaryDirectory(prefix='d61-coupled-') as tmp:
        if args.snapshot:
            snapshot, patients = args.snapshot, None
        else:
            snapshot, patients = build_fixture(Path(tmp) / 'store')
        specs = coupled_requests(snapshot, node, tmp)
        served = Served(None, None, served_over(snapshot))
        try:
            report = {'profile': 'd61-coupled-1.0', 'patients': patients, 'cohorts': list(FIXTURE_COHORTS),
                      'requests': {label: coupled_check(spec, served) for label, spec in specs.items()}}
        finally:
            served.close()
    finish_coupled(report)
    write(args.output, report)
    return report


# --- worlds (rule 2): every partial claim, in every world, on D52d's tiny anchored harness ------------------------------

def _sp():
    """The code under test, loaded by name at run time (the evaluator never imports it by statement)."""
    import importlib
    return importlib.import_module('patterns.store_partial')


def worlds_base(rng, coded, hidden_steps):
    """A page-semantics request of 2-4 counted steps (any, first, last), an anchor-identical step with relations to them
    (when the index's first step is a first or last event), relations among the steps and from START and END, and their
    relaxations. Nth, count and value conditions and `during` are not drawn: the harness's question has no reading of them
    (the report names them as not covered)."""
    import d52_measure as d52
    from patterns import trajectory_graph as tg
    n = rng.choice((2, 2, 3, 3, 4))
    steps = [{'id': sid, 'concept': rng.choice(('x', 'x', 'y', 'z')), 'occurrence': rng.choice(('any', 'any', 'any', 'first', 'last'))}
             for sid in 'ABCD'[:n]]
    head = hidden_steps[0]
    anchor = head['occurrence'] in ('first', 'last') and head['derived'] is None and rng.random() < 0.6
    if anchor:
        steps.append({'id': 'P', 'concept': head['concept'], 'occurrence': head['occurrence']})
    ids = [s['id'] for s in steps]
    relations, relaxations = [], []
    # Derived user steps (D32's readings): an Nth or Nth-from-last occurrence, or a count within a span, on an `any` step.
    derived = {}
    for st in steps[:n]:
        if st['occurrence'] == 'any' and rng.random() < 0.3:
            if rng.random() < 0.5:
                derived[st['id']] = {'occurrence': {rng.choice(('nth', 'nth_last')): rng.choice((2, 2, 3))}}
            else:
                derived[st['id']] = {'count': {'at_least': rng.choice((2, 2, 3)), 'within': {'span': rng.randint(2, 8)}}}
        elif st['occurrence'] == 'any' and rng.random() < 0.25:      # a threshold on a measurement's value (D28), in kg
            bounds = rng.choice((('ge',), ('le',), ('gt',), ('lt',), ('ge', 'le')))
            derived[st['id']] = {'unit': 'kg', **{b: rng.choice(('6', '8', '10')) if len(bounds) == 1 else ('6' if b == 'ge' else '10')
                                                   for b in bounds}}

    def after(a, b, name):
        lo = rng.randint(-4, 2)
        r = {'id': name, 'kind': 'after', 'from': a, 'to': b, 'min': lo}
        if rng.random() < 0.7:
            r['max'] = lo + rng.randint(1, 6)
        relations.append(r)
    for i in range(n - 1):
        if rng.random() < 0.8:
            after(ids[i], ids[i + 1], f'edge:{i}')
    if anchor:
        for j in rng.sample(ids[:n], rng.choice((1, 1, 2))):
            if rng.random() < 0.6:
                after('P', j, f'edge:P{j}')
            else:
                after(j, 'P', f'edge:{j}P')
    # `during`: the first step's start inside the second's exposure, up to a grace after its end (the first is no Nth step: it
    # needs a bound event with an end)
    if rng.random() < 0.3:
        pool = [i for i in ids[:n] if not ('occurrence' in derived.get(i, {}))]      # (a value step has a bound event)
        if pool and len(ids[:n]) >= 2:
            a = rng.choice(pool)
            b = rng.choice([i for i in ids[:n] if i != a])
            relations.append({'id': 'edge:D', 'kind': 'during', 'from': a, 'to': b, 'grace': rng.randint(0, 2)})
    if rng.random() < 0.4:
        relations.append({'id': 'edge:S', 'kind': 'after', 'from': 'START', 'to': rng.choice(ids), 'min': rng.randint(-1, 1)})
    if rng.random() < 0.3:
        lo = rng.randint(-3, 2)
        relations.append({'id': 'edge:E', 'kind': 'after', 'from': 'END', 'to': rng.choice(ids), 'min': lo, 'max': lo + rng.randint(0, 5)})
    for s in steps:
        if s['concept'] != 'z' and rng.random() < 0.25:
            relaxations.append({'id': f"node:{s['id']}", 'kind': 'widen_concept', 'step': s['id'], 'concept': 'z', 'cost': '0.5'})
    for r in relations:
        if 'max' in r and rng.random() < 0.2:
            relaxations.append({'id': f"x:{r['id']}", 'kind': 'extend_max', 'relation': r['id'], 'max': r['max'] + 2, 'cost': '0.25'})
    query = {'profile': tg.PROFILE_ID, 'scope': rng.choice(tg.SCOPES), 'steps': steps, 'relations': relations,
             'relaxations': relaxations, 'budget': rng.choice((0, '0.5', '1')), 'search_budget': 40000}
    if coded:
        conditions = {'profile': d52.CODED, 'steps': derived, 'exclude_kinds': list(d52.KINDS)}
    else:
        conditions = {'profile': 'execution-store-conditions-1.1', 'steps': derived} if derived else None
    return query, conditions, anchor


def truth_query(query, keep, anchors):
    """The original request restricted to the counted steps `keep` and the anchor-identical ones (relations among them and
    START and END), as the worlds question reads it: no hidden step (the harness's spec holds those), no relaxation."""
    live = set(keep) | set(anchors)
    ends = live | {'START', 'END'}
    out = {k: v for k, v in query.items() if k not in ('steps', 'relations', 'relaxations')}
    out['steps'] = [s for s in query['steps'] if s['id'] in live]
    out['relations'] = [r for r in query.get('relations', ()) if r['from'] in ends and r['to'] in ends]
    out['relaxations'] = []
    out['budget'] = '0'
    return out


def truth_conditions(conditions, tq):
    """The original conditions of the steps the restricted truth query keeps (None when no derived step is left)."""
    live = {st['id'] for st in tq['steps']}
    kept = {sid: raw for sid, raw in ((conditions or {}).get('steps') or {}).items() if sid in live}
    return {'steps': kept} if kept else None


def augment_measurements(rng, ingest):
    """D61's own addition to D52d's tiny patients, drawn from its own stream after `tiny_patient` (D52d's draws are unchanged):
    to most patients one or two point measurement events of x or y, each with a series row in kg. {patient id: {event id:
    (unit, Decimal)}}. A patient the addition would make too costly for the worlds enumeration keeps its original events."""
    from decimal import Decimal
    import d52_measure as d52
    from patterns import execution_store as es
    from patterns import series_values as sv
    from patterns import trajectory_graph_worlds as tw
    out = {}
    for p in ingest['patients']:
        out[p['patient_id']] = {}
        if rng.random() > 0.7:
            continue
        events, series, values = list(p['events']), list(p.get('series', [])), {}
        for j in range(rng.choice((1, 2))):
            concept, lo, text = rng.choice(('x', 'y')), rng.randint(0, 6), rng.choice(('5', '7', '9', '11'))
            eid = f'm{j}'
            events.append({'event_id': eid, 'kind': 'registry', 'source': 'ehr', 'concepts': [concept], 'start': [lo, lo], 'evidence': {}})
            value = sv.decimal_of(text)
            series.append({'event_id': eid, 'item_class': concept, 'value_lexical': text, 'value_decimal': sv.decimal_text(value),
                           'value_micro': sv.micro_value(value), 'unit': 'kg'})
            values[eid] = ('kg', Decimal(text))
        candidate = dict(p, events=sorted(events, key=lambda e: e['event_id']), series=sorted(series, key=lambda r: r['event_id']))
        try:
            es.validate_patient(candidate, d52.ANCESTORS)
        except es.IngestError:
            continue
        if tw.count_worlds(d52.engine_patient(candidate, False), 40) > d52.MAX_WORLDS:
            continue
        p['events'], p['series'] = candidate['events'], candidate['series']
        out[p['patient_id']] = values
    return out


def derived_question():
    """The worlds question with an anchored period (as `d52_measure.anchored_question`) and D32's derived steps and `during`
    (as `trajectory_graph_worlds._DerivedQuestion`): the period is placed per world from the hidden step's anchor; the scope
    reads the start clamped at birth, relations from START the unclamped start (D52, Q2); counts are by span only (a count
    in the index period is refused by the translator, `INDEX_PERIOD_COUNT_UNSUPPORTED`)."""
    import d52_measure as d52
    from patterns import trajectory_graph_worlds as tw
    Anchored = d52.anchored_question()

    class AnchoredDerived(tw._DerivedQuestion):
        def __init__(self, query, conditions, events, all_worlds, spec, statics, mentions=frozenset(), values=None):
            # W6 (plan v3, N4): this harness reads starts only, for every relation (it draws no W5 point), so an absence that reads
            # an end is refused by name; such absences are judged by `trajectory_graph_worlds` cases only.
            for r in query.get('relations', ()):
                if r.get('kind') == 'absent' and 'end' in (r.get('from_point'), r.get('to_point')):
                    raise ValueError('ABSENCE_END_POINT_UNSUPPORTED_IN_ANCHORED_HARNESS')
            super().__init__(query, conditions, (), events, all_worlds, None, mentions)
            self.anch = Anchored(query, (), events, all_worlds, spec, statics, mentions)
            # A threshold condition (D28) keeps the events with a reading in its unit inside its bounds; it reads no time.
            for sid, raw in ((conditions or {}).get('steps') or {}).items():
                if 'unit' in raw:
                    self.family[sid] = [e for e in self.family[sid] if self.meets(raw, (values or {}).get(e['id']))]

        @staticmethod
        def meets(raw, reading):
            from decimal import Decimal
            if reading is None or reading[0] != raw['unit']:
                return False
            v = reading[1]
            return all(v == Decimal(raw[k]) if k == 'eq' else v > Decimal(raw[k]) if k == 'gt' else v >= Decimal(raw[k]) if k == 'ge'
                       else v < Decimal(raw[k]) if k == 'lt' else v <= Decimal(raw[k]) for k in raw if k != 'unit')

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
            value = lambda x: start if x == 'START' else end if x == 'END' else times[x]
            for r in self.relations:
                a, b = value(r['from']), value(r['to'])
                if r['kind'] == 'after':
                    if (r.get('min') is not None and b - a < r['min']) or (r.get('max') is not None and b - a > r['max']):
                        return False
                elif r['kind'] == 'absent':
                    # W6 (plan v3, N4): no record of X lies inside the open period (a, b): a record with start s and end e (a point
                    # has e = s) lies inside when a < b, s < b and e > a. Every record of X counts (the patient's events carrying
                    # one of X's concepts through the closure, the endpoints' own included), both its variables read.
                    wanted = set(r['concept']) if isinstance(r['concept'], list) else {r['concept']}
                    if a < b and any(wanted & set(e['concepts']) and t[e['sv']] < b and t[e['fv']] > a for e in self.events):
                        return False
                elif r['kind'] == 'during':
                    if b < a or b - t[bound[r['from']]['fv']] > r.get('grace', 0):
                        return False
            return True

    return AnchoredDerived


def check_claims(p, counted, ask, relations=(), claims=None):
    """The failing claims of one served patient partial `p`, and how many of each kind were checked. `ask(keep)` is the
    worlds question of the restricted request: `.possible()` (some world), `.exact()` (every world)."""
    wrong, seen = [], Counter()
    steps = p['steps']
    claims = [] if claims is None else claims         # each decided claim's own step set, for the per-claim feature floors
    for sid, verdict in steps.items():
        if verdict in ('found', 'absent'):
            claims.append((sid,))
        if verdict == 'found':
            seen['found single'] += 1
            if not ask((sid,)).possible():
                wrong.append(f'single {sid} is found, but holds in no world')
        elif verdict == 'absent':
            seen['absent single'] += 1
            if ask((sid,)).possible():
                wrong.append(f'single {sid} is absent, but holds in some world')
    if p['class'] == 'nothing' and any(v != 'absent' for v in steps.values()):
        wrong.append('nothing, but a single is not absent')
    big = p.get('largest')
    if big:
        keep = tuple(big['steps'])
        claims.append(keep)
        seen[f'found at k={min(len(keep), 3)}'] += 1
        question = ask(keep)
        if not question.possible():
            wrong.append(f'the largest set {list(keep)} holds in no world')
        elif big['certainty'] == 'exact' and not question.exact():
            wrong.append(f'the largest set {list(keep)} is exact, but fails in some world')
        if len(keep) != p['k']:
            wrong.append('k differs from the size of the largest set')
        # the per-relation verdicts: `holds` for exactly the original relations inside the set (each holding in some world
        # with the set's steps), `unrelated` for exactly the pairs no relation joins
        held = p.get('relations') or {}
        inside = {r['id'] for r in relations if r['from'] in keep and r['to'] in keep}
        said = {rid for rid, v in held.items() if v == 'holds'}
        if said != inside:
            wrong.append(f'the relations said to hold are {sorted(said)}, not those inside the set: {sorted(inside)}')
        for rid in said & inside:
            seen['holds verdict'] += 1
            if not ask(keep, rid).possible():
                wrong.append(f'relation {rid} is said to hold for the set {list(keep)}, but holds in no world')
        related = {frozenset((r['from'], r['to'])) for r in relations if r['from'] in counted and r['to'] in counted}
        unrelated = {f'{a}+{b}' for a, b in combinations(keep, 2) if frozenset((a, b)) not in related}
        if {k for k, v in held.items() if v == 'unrelated'} != unrelated:
            wrong.append('the unrelated pairs differ from the pairs no relation joins')
    elif p['k']:
        wrong.append('k above 0 with no largest set')
    if p['complete'] and not p.get('stopped'):
        k = p['k']
        seen['complete k'] += 1
        for keep in combinations(counted, k + 1):
            seen['complete k+1 set'] += 1
            claims.append(keep)
            if ask(keep).possible():
                wrong.append(f'complete at k={k}, but the set {list(keep)} holds in some world')
    return wrong, seen


def claim_features(keep, query, conditions, anchors, hsteps, coded, applied=()):
    """The plan's features that one decided claim, over the set `keep` (with the fixed steps), carries."""
    kept, anchors = set(keep), set(anchors)
    raws = {sid: r for sid, r in ((conditions or {}).get('steps') or {}).items() if sid in kept}
    inside = kept | anchors
    on = {'a derived user step': any('occurrence' in r or 'count' in r for r in raws.values()),
          'a value condition': any('unit' in r for r in raws.values()),
          'during': any(r['kind'] == 'during' and r['from'] in inside and r['to'] in inside for r in query['relations']),
          'a count user step under an Nth hidden anchor (reported)': any('count' in r for r in raws.values())
          and any(st['derived'] and 'nth' in st['derived'] for st in hsteps),
          'c2 or c3 inside a sub-request': bool(applied), 'an anchor-identical step': bool(anchors),
          'a relation between an anchor-identical step and a counted step': any(
              (r['from'] in anchors and r['to'] in kept) or (r['to'] in anchors and r['from'] in kept) for r in query['relations']),
          'coded only': bool(coded), 'k >= 3': len(kept) >= 3}
    return [f for f, v in on.items() if v]


def worlds_snapshot(root, label, k, patients=30, requests=20, defect=None):
    """One snapshot of rule 2: (failing claims, claims by kind, features of decided claims, cases)."""
    import random
    from unittest.mock import patch
    import d52_measure as d52
    import index_anchor_reference as ref
    import index_hull as hull
    import index_simplify as simp
    from patterns import execution_store as es
    from patterns import store_conditions as sc
    from patterns import trajectory_graph_worlds as tw
    sp = _sp()
    Anchored = d52.anchored_question()
    Derived = derived_question()
    rng = random.Random(f'd61/{label}/{k}')
    stress = k % 4 == 3
    ingest, statics = d52.tiny_ingest(rng, f'{k}', patients, stress)
    readings = augment_measurements(random.Random(f'd61v/{label}/{k}'), ingest)      # its own stream: D52d's draws are unchanged
    by_id = {p['patient_id']: p for p in ingest['patients']}
    fails, seen, features, cases = [], Counter(), Counter(), 0
    with es.open_store(es.build(ingest, root / f's{k}')) as store, patch.object(sp, '_DEFECT', defect):
        for j in range(requests):
            shape, start, end, hsteps = d52.tiny_spec(rng, stress)
            coded = rng.random() < 0.5
            query, conditions, has_anchor = worlds_base(rng, coded, hsteps)
            bases = {pid: d52.base_window(start, end, statics[pid]) for pid in by_id}
            out = ref.rewrite_sides({'query': query, 'conditions': conditions, 'windows': bases}, start, end, hsteps,
                                    [{'id': s['id']} for s in query['steps']], bases)
            hidden = [s['id'] for s in hsteps]
            applied_by_set = {}

            anchors = anchor_steps(out['query'], out['conditions'], hidden)
            counted_ids = {st['id'] for st in query['steps']} - set(anchors)

            def run(q, c, pids):
                windows = {pid: (w if pid in pids else None) for pid, w in out['windows'].items()}
                narrowed, _, found = hull.narrow(store, q, c, out['index'], windows)
                s = simp.simplify(store, q, c, out['index'], narrowed, found)
                key = frozenset(st['id'] for st in q['steps'] if st['id'] in counted_ids)
                applied_by_set.setdefault(key, set()).update(r for r, on in (('c2', s['record']['merged']), ('c3', s['record']['existential'])) if on)
                return simp.apply(sc.match(store, s['query'], narrowed, conditions=s['conditions']), s, q)['results']
            try:
                main = {'results': run(out['query'], out['conditions'], set(by_id))}
                result = sp.parts(run, out['query'], out['conditions'], main, hidden, time.perf_counter(), deadline_s=1e9,
                                  max_requests=10 ** 9)
            except (es.StoreError, hull.IndexRefused) as error:      # a sub-request the engine refuses is a failing claim
                fails.append({'snapshot': k, 'request': j, 'wrong': [f'a sub-request was refused: {error}']})
                cases += len(by_id)       # the request's patients are cases, so a defect that refuses everything still ends the run
                continue
            counted = [s['id'] for s in query['steps'] if s['id'] not in anchors]
            if result['steps'] != counted or sorted(result['anchor']) != sorted(anchors):
                fails.append({'snapshot': k, 'request': j, 'wrong': ['the served counted or anchor steps differ from the evaluator\'s']})
            spec = (start, end, hsteps)
            for pid, p in result['patients'].items():
                cases += 1
                patient = d52.engine_patient(by_id[pid], coded)
                mentions = frozenset(e['event_id'] for e in by_id[pid]['events'] if e['kind'] in d52.KINDS)
                events, all_worlds = tw.worlds(patient, d52.horizon_of(patient, statics[pid]))
                cache = {}

                def ask(keep, only=None, cache=cache, events=events, all_worlds=all_worlds, pid=pid, mentions=mentions):
                    key = (frozenset(keep), only)
                    if key not in cache:
                        tq = truth_query(query, keep, anchors)
                        if only is not None:       # the one relation `only`, with the set's steps
                            tq['relations'] = [r for r in tq['relations'] if r['id'] == only]
                        tc = truth_conditions(conditions, tq)
                        if tc or any(r['kind'] == 'during' for r in tq['relations']):
                            cache[key] = Derived(tq, tc, events, all_worlds, spec, statics[pid], mentions, readings[pid])
                        else:
                            cache[key] = Anchored(tq, (), events, all_worlds, spec, statics[pid], mentions)
                    return cache[key]
                claims = []
                wrong, counts = check_claims(p, counted, ask, query['relations'], claims)
                seen.update(counts)
                for keep in claims:          # each decided claim counts toward the features its own set carries (rule 2)
                    features['decided claims'] += 1
                    for feature in claim_features(keep, query, conditions, anchors, hsteps, coded,
                                                  applied_by_set.get(frozenset(keep), ())):
                        features[feature] += 1
                if wrong:
                    fails.append({'snapshot': k, 'request': j, 'patient': pid, 'shape': shape, 'wrong': wrong})
    return fails, seen, features, cases


def worlds_of(cases, label, defect=None, quiet=True, patients=30, requests=20):
    started = time.perf_counter()
    fails, seen, features, total, k = [], Counter(), Counter(), 0, 0
    with tempfile.TemporaryDirectory(prefix='d61-worlds-') as tmp:
        while total < cases:
            f, s, ft, c = worlds_snapshot(Path(tmp), label, k, patients, requests, defect)
            fails += f
            seen.update(s)
            features.update(ft)
            total += c
            k += 1
            if not quiet and k % 20 == 0:
                print(f'{label}: {total} cases, {len(fails)} failing', file=sys.stderr)
    found2 = seen['found at k=2'] + seen['found at k=3']
    floors = {'found claims at k >= 2': (found2, 1000), 'absent-single claims': (seen['absent single'], 1000),
              'complete-k claims': (seen['complete k'], 200)}
    # The plan's two features the harness does not yet draw (a derived user step; `during`) stay in the floors at their count,
    # 0, so the rule reads as short, never as met, until the harness draws them.
    feature_floors = {f: (features[f], 100) for f in ('a derived user step', 'a value condition', 'during', 'c2 or c3 inside a sub-request',
                      'an anchor-identical step', 'a relation between an anchor-identical step and a counted step',
                      'coded only', 'k >= 3')}
    not_covered = ['a count in the index period (the translator refuses it: INDEX_PERIOD_COUNT_UNSUPPORTED)',
                   'a rise or a fall (D33 relative condition): its truth needs the readings table with excluded-record variables']
    short = [f for f, (n, bar) in {**floors, **feature_floors}.items() if n < bar]
    return {'profile': PROFILES['worlds'], 'seed': label, 'defect': defect, 'cases': total, 'snapshots': k,
            'failing_cases': len(fails), 'failure_total': len(fails), 'examples': fails[:10],
            'claims': dict(sorted(seen.items())), 'features': dict(sorted(features.items())),
            'floors': {f: {'got': n, 'bar': bar} for f, (n, bar) in {**floors, **feature_floors}.items()},
            'floors_short': short, 'features_not_covered': not_covered, 'vacuous': bool(short),
            'seconds': round(time.perf_counter() - started)}


def worlds(args):
    label = check_label(args.label, getattr(args, 'ruled', False))
    report = worlds_of(args.cases, label, quiet=False)
    write(output_for(args, 'worlds'), bind(report, 'worlds'))
    return report


# --- planted defects (rule 3): each caught at least once by the function the plan names for it -------------------------------

# defect -> the rule's function that must catch it (plan section 5, rule 3's table)
CATCHERS = {'keep_relaxations': 'structure', 'drop_scope': 'worlds', 'drop_hidden_step': 'worlds', 'drop_anchor_step': 'worlds',
            'drop_induced_relation': 'worlds', 'undecided_as_found': 'structure', 'uncovered_as_absent': 'structure',
            'coded_dropped': 'worlds', 'stop_at_singles': 'structure', 'k_from_singles': 'worlds',
            'found_only_lattice': 'coupled', 'drop_full_found': 'step_counts', 'skip_relaxed_unresolved': 'step_counts',
            'uncovered_complete': 'structure', 'largest_unordered': 'structure', 'anchor_counted': 'structure',
            'drop_value_condition': 'worlds'}
CASE_FLOOR = 12000


def defects_of(cases, label, cohorts, fixture=None, only=None):
    """Every planted defect run through the function that must catch it, over `cases` worlds cases (rule 2's) or the census
    and template cohorts (rules 4 and 15) or the coupled-case fixture. {defect: {'caught_by', 'caught', 'failures', 'cases'}}."""
    from unittest.mock import patch
    sp = _sp()
    assert set(CATCHERS) == set(sp.DEFECTS), 'the evaluator names a catcher for every planted defect, and only those'
    out = {}
    for defect in sp.DEFECTS:
        if only and defect not in only:
            continue
        rule = CATCHERS[defect]
        if rule == 'worlds':
            r = worlds_of(cases, label, defect=defect)
            row = {'cases': r['cases'], 'failures': r['failing_cases']}
        else:
            with patch.object(sp, '_DEFECT', defect):
                if rule == 'structure':
                    r = structure_of(cohorts)
                    row = {'cases': r['examined_patient_results'], 'failures': r['failure_total']}
                elif rule == 'step_counts':
                    r = step_counts_of(cohorts)
                    row = {'cases': r['steps_checked'], 'failures': r['failure_total']}
                else:
                    if fixture is None:
                        row = {'cases': 0, 'failures': 0, 'skipped': 'no fixture given'}
                        out[defect] = {'caught_by': rule, 'caught': None, **row}
                        continue
                    r = fixture()
                    row = {'cases': sum(q['examined'] for q in r['requests'].values()), 'failures': r['failure_total']}
        out[defect] = {'caught_by': rule, 'caught': row['failures'] > 0, **row}
    return out


def defects(args):
    label = check_label(args.label, getattr(args, 'ruled', False))
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    only = args.only.split(',') if args.only else None
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='d61-defects-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            fixture = None
            if args.snapshot:
                node = node_of(args)

                def fixture():
                    specs = coupled_requests(args.snapshot, node, tmp)
                    served = Served(None, None, served_over(args.snapshot))
                    try:
                        return finish_coupled({'requests': {n: coupled_check(s, served) for n, s in specs.items()}})
                    finally:
                        served.close()
            rows = defects_of(args.cases, label, cohorts.items, fixture, only)
        finally:
            cohorts.close()
    missed = [d for d, r in rows.items() if r['caught'] is False]
    report = {'profile': PROFILES['defects'], 'seed': label, 'cases': args.cases, 'defects': rows, 'not_caught': missed,
              'not_run': [d for d, r in rows.items() if r['caught'] is None], 'failure_total': len(missed) + sum(1 for r in rows.values() if r['caught'] is None),
              'seconds': round(time.perf_counter() - started)}
    write(output_for(args, 'defects'), bind(report, 'defects'))
    return report


DEADLINE_S = 1.5       # the plan's deadline (section 4.3; 1.5 since D61b), counted from the start of the served call: the evaluator's own copy (a test keeps it equal to store_partial's)


# --- latency (rule 9) --------------------------------------------------------------------------------------------------

def percentile(values, q):
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(q * len(ordered)))] if ordered else None


def latency_of(cohorts, repeats=8, sub_timer=True):
    """Rule 9: in process, warm, one worker, every request with at least two counted steps, `repeats` times: `partial_ms`; the
    main request's `elapsed_ms` with and without the flag in ABBA pairs; the call's wall time against DEADLINE_S plus the
    longest sub-request (the evaluator's own timing of each single); the stopped partials; `partial_requests` against 2^n - 1."""
    partial_ms, wall_over, request_over, stopped, stopped_templates = [], [], [], Counter(), []
    plain_ms = flagged_ms = 0.0
    requests = 0
    for name, served, cases in cohorts:
        deadline = DEADLINE_S
        for case in cases:
            spec = spec_of(case)
            plain, flagged, failure, code = served.pair(spec)
            if failure or plain is None or len(flagged.get('partial_steps', ())) < 2:
                continue
            n = len(flagged['partial_steps'])
            requests += 1
            longest = 0.0
            if sub_timer:
                for sid in flagged['partial_steps']:
                    began = time.perf_counter()
                    served.match(sub_spec(spec, {sid}))
                    longest = max(longest, time.perf_counter() - began)
            for _ in range(repeats):
                a1 = served.match(spec)['elapsed_ms']
                began = time.perf_counter()
                b1 = served.match(spec, partial=True)
                wall = time.perf_counter() - began
                b2 = served.match(spec, partial=True)
                a2 = served.match(spec)['elapsed_ms']
                plain_ms += a1 + a2
                flagged_ms += b1['elapsed_ms'] + b2['elapsed_ms']
                partial_ms.extend((b1['partial_ms'], b2['partial_ms']))
                if wall > deadline + longest:
                    wall_over.append([name, case['name'], round(wall, 3), round(longest, 3)])
                if b1['partial_requests'] > 2 ** n - 1:
                    request_over.append([name, case['name'], b1['partial_requests'], n])
            if flagged.get('partial_stopped'):
                stopped[flagged['partial_stopped']] += 1
                if group_of(case['name']) == 'template':
                    stopped_templates.append([name, case['name'], flagged['partial_stopped']])
    p95 = percentile(partial_ms, 0.95)
    ratio = flagged_ms / plain_ms if plain_ms else None
    bars = {'partial_p95_s': p95 is not None and p95 / 1000 <= 0.5, 'call_within_deadline_plus_longest': not wall_over,
            'no_template_stopped': not stopped_templates, 'main_ratio_at_most_1.05': ratio is not None and ratio <= 1.05,
            'partial_requests_within_bound': not request_over}
    return {'profile': PROFILES['latency'], 'cohorts': [c[0] for c in cohorts], 'requests': requests, 'repeats': repeats,
            'partial_ms': {'p50': percentile(partial_ms, 0.5), 'p95': p95, 'max': max(partial_ms, default=None)},
            'main_ratio_flag_over_plain': None if ratio is None else round(ratio, 4),
            'wall_over_deadline_plus_longest': wall_over[:10], 'partial_requests_over_bound': request_over[:10],
            'stopped_partials': dict(stopped), 'stopped_templates': stopped_templates, 'bars': bars,
            'failure_total': sum(1 for ok in bars.values() if not ok)}


HOSTED_SEARCH_BUDGET = 1000      # server.py's HOSTED_SEARCH_BUDGET: the budget a hosted request is clamped to


def partial_digest(answer):
    """The sha256 of what a partial answer says, without timings and counters of work: each examined patient's `partial`, the
    steps and their counts. The image step (`mockups-image.yml`) computes the hosted answer's digest by this same function."""
    keys = ('partial_steps', 'partial_anchor', 'partial_counts', 'step_counts', 'step_counts_undecided', 'step_counts_complete',
            'anchor_counts', 'anchor_counts_undecided')
    body = {'results': {r['patient_id']: r['partial'] for r in answer['results'] if r.get('partial')}, **{k: answer.get(k) for k in keys}}
    return hashlib.sha256(json.dumps(body, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def hosted_digests(cohorts, budget=HOSTED_SEARCH_BUDGET):
    """Rule 10's in-process side: for each of the page's stated templates (the four the image posts), the partial answer at the
    hosted search budget, as a digest and whether it stopped. {name: {'digest', 'stopped'}}."""
    out = {}
    for _, served, cases in cohorts:
        for case in cases:
            if not case['name'].endswith('stated findings'):
                continue
            spec = spec_of(case)
            answer = served.match({**spec, 'query': {**spec['query'], 'search_budget': budget}}, partial=True)
            out[case['name']] = {'digest': partial_digest(answer), 'stopped': answer.get('partial_stopped')}
    return out


def latency(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-latency-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            report = latency_of(cohorts.items, repeats=args.repeats)
            if 'page' in names:       # rule 10's in-process partials at the hosted budget, for the image step to compare with
                with tempfile.TemporaryDirectory(prefix='d61-hosted-') as tmp2:
                    page = Cohorts(['page'], node_of(args), 'templates', tmp2)
                    try:
                        templates = hosted_digests(page.items)
                    finally:
                        page.close()
                report['hosted_digests'] = {'search_budget': HOSTED_SEARCH_BUDGET, 'function': 'd61_measure.partial_digest',
                                            'templates': templates}
                report['bars']['four_stated_templates_digested'] = len(templates) == 4
                report['failure_total'] = sum(1 for ok in report['bars'].values() if not ok)
        finally:
            cohorts.close()
    write(output_for(args, 'latency'), bind(report, 'latency'))
    return report


# --- search budget (rule 11) ---------------------------------------------------------------------------------------------

def budget_differences(small, large):
    """How a partial at the small search budget differs from the large one's, per patient: 'toward undecided' (the small one
    leaves a step or the class undecided where the large one decided) or 'other'. {pid: kind}."""
    out = {}
    for r, s in zip(sorted(small['results'], key=lambda r: r['patient_id']), sorted(large['results'], key=lambda r: r['patient_id'])):
        a, b = r.get('partial'), s.get('partial')
        if a == b:
            continue
        undecided = a is not None and (a.get('class') == 'undecided' or 'undecided' in (a.get('steps') or {}).values())
        out[r['patient_id']] = 'toward undecided' if undecided else 'other'
    return out


def budget_of(cohorts, small=1000, large=40000):
    """Rule 11: every template's partial at a search budget of `small` equals its partial at `large`; a difference toward
    undecided is reported, any other is a miss."""
    compared, toward, other, examples = 0, 0, 0, []
    for name, served, cases in cohorts:
        for case in cases:
            if group_of(case['name']) != 'template':
                continue
            answers = []
            for budget in (small, large):
                spec = spec_of(case)
                spec = {**spec, 'query': {**spec['query'], 'search_budget': budget}}
                try:
                    answers.append(served.match(spec, partial=True))
                except served.module.RequestError:
                    answers.append(None)
            if None in answers:
                continue
            compared += 1
            for pid, kind in budget_differences(*answers).items():
                toward += kind == 'toward undecided'
                other += kind == 'other'
                if kind == 'other' and len(examples) < 10:
                    examples.append([name, case['name'], pid])
    return {'profile': 'd61-budget-1.0', 'cohorts': [c[0] for c in cohorts], 'requests_compared': compared,
            'search_budget': {'small': small, 'large': large}, 'differences_toward_undecided': toward,
            'other_differences': other, 'examples': examples, 'failure_total': other}


def budget(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-budget-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            report = budget_of(cohorts.items)
        finally:
            cohorts.close()
    write(args.output, report)
    return report


# --- scope (rule 13) -----------------------------------------------------------------------------------------------------

# Unchanged from the merge base (plan rule 13).
UNTOUCHED = ('patterns/execution_store.py', 'patterns/store_conditions.py', 'patterns/store_conditions_coded.py',
             'patterns/store_conditions_counts.py', 'patterns/store_conditions_gene.py', 'patterns/trajectory_graph.py',
             'patterns/trajectory_graph_worlds.py', 'patterns/trajectory_times.py', 'demos/mockups/store_request.js',
             'demos/mockups/server.py', 'demos/mockups/match_worker.py', 'demos/mockups/index_hull.py',
             'demos/mockups/index_simplify.py', 'demos/mockups/store_served.py', 'demos/mockups/shared/core.js',
             'demos/mockups/e3d_requests.cjs', 'demos/mockups/synthetic/generate.py')
# From the merge base this branch may change only these paths (the files the plan lists, the tool, the tests, the docs, and the
# regenerated reports under verification/).
ALLOWED_CHANGES = (
    'patterns/store_partial.py', 'patterns/test_store_partial.py', 'tools/d61_measure.py', 'tools/test_d61_measure.py',
    'tools/d61_arms.py', 'tools/test_d61_arms.py', 'demos/mockups/d61_partial.cjs', 'demos/mockups/test_d61_partial.cjs',
    'demos/mockups/store_trajectory.py', 'demos/mockups/test_store_trajectory.py', 'demos/mockups/trajectory/app.js',
    'demos/mockups/shared/style.css', 'demos/mockups/test_engine_parity.cjs', 'demos/mockups/test_server_access.py',
    '.github/workflows/execution-store.yml', '.github/workflows/mockups-image.yml', '.github/workflows/mockups.yml', 'tools/check_report_provenance.py',
    'tools/check_test_counts.py', 'tools/test_e3d_measure.py', 'verification/test-count-report.json', 'docs/execution-store.md', 'demos/mockups/README.md',
    'docs/status.md', 'docs/decisions/engine-increment-log.md')


def changed_paths(base):
    """The paths the working tree differs in from `base` (committed, staged, modified and untracked)."""
    def lines(*cmd):
        return subprocess.run(['git', *cmd], cwd=ROOT, capture_output=True, text=True, check=True).stdout.splitlines()
    paths = set(lines('diff', '--name-only', base)) | set(lines('ls-files', '--others', '--exclude-standard'))
    return sorted(p for p in paths if p)


def scope_of(paths):
    """Rule 13: no path in UNTOUCHED changed; every other changed path is allowed (a regenerated report under verification/
    included). {'untouched_changed', 'not_allowed'}."""
    untouched = [p for p in paths if p in UNTOUCHED]
    stray = [p for p in paths if p not in ALLOWED_CHANGES and not p.startswith('verification/d61-')
             and not (p.startswith('verification/') and p.endswith('-report.json')) and p not in UNTOUCHED]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'failure_total': len(untouched) + len(stray)}


def merge_base():
    """(the merge base of HEAD and origin/main, None) or (None, why)."""
    done = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=ROOT, capture_output=True, text=True)
    return (done.stdout.strip(), None) if done.returncode == 0 and done.stdout.strip() else (None, done.stderr.strip() or 'no merge base')


def scope(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope: {why}')
    report = {'profile': 'd61-scope-1.0', 'base': base, **scope_of(changed_paths(base))}
    write(args.output, report)
    return report


# --- D61b: its own scope rule (review edit 9) ---------------------------------------------------------------------------------

# D61b changes the partial's deadline, D61's reports' bindings and the provenance gate, and nothing a live report binds: `server.py`,
# `match_worker.py`, `store_trajectory.py`, `app.js` and every other bound module stay byte-identical, so that the increment is free of
# regeneration (D61's 27 reports bind them).
UNTOUCHED_B = (*UNTOUCHED, 'demos/mockups/store_trajectory.py', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
               'demos/mockups/d61_partial.cjs', 'demos/mockups/store_parity.py', 'demos/mockups/store_served.py',
               'patterns/series_values.py', 'patterns/store_conditions_relative.py')
ALLOWED_CHANGES_B = (
    'patterns/store_partial.py', 'patterns/test_store_partial.py', 'tools/d61_measure.py', 'tools/test_d61_measure.py',
    'tools/d61_arms.py', 'tools/test_d61_arms.py', 'demos/mockups/test_server_access.py', 'demos/mockups/d61b_planted_worker.py',
    'tools/check_report_provenance.py', 'tools/test_report_provenance.py', 'tools/check_test_counts.py',
    'verification/test-count-report.json', 'docs/execution-store.md', 'docs/status.md', 'docs/decisions/engine-increment-log.md',
    '.github/workflows/mockups-image.yml')


def scope_b_of(paths):
    """D61b's own scope: no path in `UNTOUCHED_B` changed, every other changed path allowed (`verification/d61*` reports included).
    {'untouched_changed', 'not_allowed'}."""
    untouched = [p for p in paths if p in UNTOUCHED_B]
    stray = [p for p in paths if p not in ALLOWED_CHANGES_B and not p.startswith('verification/d61') and p not in UNTOUCHED_B]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray, 'failure_total': len(untouched) + len(stray)}


def scope_b(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_b: {why}')
    report = {'profile': 'd61b-scope-1.0', 'base': base, **scope_b_of(changed_paths(base))}
    write(args.output, report)
    return report


# --- D61b: the re-run against the committed D61 reports (review edit 6) ---------------------------------------------------------

# Rule 1 of D61b: each rerun report's body equals the committed D61 report's, but for these paths (by name; a `*` is any one key),
# each with its reason. Only the keys the committed report has are compared; the keys the rerun adds are printed.
COMPARE_EXCLUDE = {
    'census': (('/artifacts', 'D61b adds the binding'), ('/result_sha256', 'D61b adds the binding'),
               ('/partial_ms_median', 'a wall-clock median'),
               ('/rule_13_scope', 'records the merge base and the branch\'s changed paths: it differs on every rerun, and D61b has its own scope rule')),
    'arms': (('/artifacts', 'D61b adds the binding'), ('/result_sha256', 'D61b adds the binding')),
    'worlds': (('/artifacts', 'D61b adds the binding'), ('/result_sha256', 'D61b adds the binding'), ('/seconds', 'wall-clock seconds')),
    'defects': (('/artifacts', 'D61b adds the binding'), ('/result_sha256', 'D61b adds the binding'), ('/seconds', 'wall-clock seconds'))}
# Worlds and defects call `store_partial.parts(..., deadline_s=1e9)`: they cannot depend on the deadline, so their equality checks the
# harness's determinism and the report writer. Latency is compared on `/hosted_digests` (the image check reads them) and by its bars.
DEADLINE_INDEPENDENT = ('worlds', 'defects')


def project(old, new):
    """`new` restricted to the keys `old` has, recursively (lists elementwise when equally long; else as they are)."""
    if isinstance(old, dict) and isinstance(new, dict):
        return {k: project(old[k], new[k]) for k in old if k in new}
    if isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        return [project(a, b) for a, b in zip(old, new)]
    return new


def added_paths(old, new, path='', out=None, limit=40):
    """The paths `new` has that `old` has not (dicts only)."""
    out = [] if out is None else out
    if isinstance(old, dict) and isinstance(new, dict):
        for k in new:
            if k not in old:
                out.append(f'{path}/{k}')
            elif len(out) < limit:
                added_paths(old[k], new[k], f'{path}/{k}', out, limit)
    elif isinstance(old, list) and isinstance(new, list) and len(old) == len(new):
        for i, (a, b) in enumerate(zip(old, new)):
            added_paths(a, b, f'{path}/{i}', out, limit)
    return out[:limit]


def compare_d61(committed, current):
    """D61b's rule 1: the rerun D61 reports (`current`, {name: report}) against the committed ones (`committed`, from the merge base),
    census, arms, worlds, defects and latency. Returns the report: per name the differing paths (excluding `COMPARE_EXCLUDE`'s),
    the keys added, and the checks that make the rerun a record: the bindings present and right, the per-request partial digests
    compared (not zero, no stopped request counted as equal), the latency bars, every stop reported."""
    out, fails = {}, 0
    for name in ('census', 'arms', 'worlds', 'defects', 'latency'):
        old, new = committed.get(name), current.get(name)
        row = {'differences': [], 'added_keys': [], 'problems': []}
        out[name] = row
        if old is None or new is None:
            row['problems'].append('the committed report or the rerun is missing')
        else:
            if name == 'latency':
                a, b = old.get('hosted_digests'), new.get('hosted_digests')
                row['differences'] = differences(a, b, '/hosted_digests')
                row['added_keys'] = added_paths(old, new)
                bad = [k for k, ok in new.get('bars', {}).items() if not ok]
                if bad or new.get('failure_total'):
                    row['problems'].append(f'latency bars not met: {bad}')
                if new.get('stopped_templates'):
                    row['problems'].append(f'a template stopped: {new["stopped_templates"]}')
            else:
                paths = [p for p, _ in COMPARE_EXCLUDE[name]]
                a, b = drop_paths(old, paths), drop_paths(new, paths)
                row['differences'] = differences(a, project(a, b), limit=40)
                row['added_keys'] = [x for x in added_paths(a, b) if not any(x == p or x.startswith(p + '/') for p in paths)]
            if not isinstance(new.get('artifacts'), dict) or not new.get('artifacts'):
                row['problems'].append('the rerun carries no `artifacts`')
            elif new.get('result_sha256') != result_digest(new, name):
                row['problems'].append('`result_sha256` is not the digest of the report')
        for rule, key in (('census', 'rule_1_unchanged'), ('arms', 'rule_1_unchanged_on_ruled_templates')):
            if name == rule and new is not None:
                r = new.get(key) or {}
                if not r.get('partial_digests_compared'):
                    row['problems'].append(f'{key}: no per-request partial digest was compared with the merge base')
                if r.get('failures'):
                    row['problems'].append(f'{key}: failures {r["failures"]}')
        fails += len(row['differences']) + len(row['problems'])
    stops = {'census': (current.get('census') or {}).get('stopped_requests'),
             'arms': ((current.get('arms') or {}).get('partial_stops') or {}).get('stopped'),
             'latency': (current.get('latency') or {}).get('stopped_partials'),
             'latency_hosted': {k: v['stopped'] for k, v in ((current.get('latency') or {}).get('hosted_digests') or {}).get('templates', {}).items()
                                if v.get('stopped')},
             'excluded_from_the_partial_digest_comparison': {
                 'census': ((current.get('census') or {}).get('rule_1_unchanged') or {}).get('partial_digests_excluded_stopped'),
                 'arms': ((current.get('arms') or {}).get('rule_1_unchanged_on_ruled_templates') or {}).get('partial_digests_excluded_stopped')}}
    return {'profile': 'd61b-compare-1.0', 'reports': out, 'stops': stops, 'deadline_independent': list(DEADLINE_INDEPENDENT),
            'excluded': {k: dict(v) for k, v in COMPARE_EXCLUDE.items()}, 'failure_total': fails}


def committed_reports(base):
    """{name: the D61 report as committed at `base`} (None for one that is not there)."""
    out = {}
    for name, path in REPORTS.items():
        shown = subprocess.run(['git', 'show', f'{base}:{path}'], cwd=ROOT, capture_output=True, text=True)
        out[name] = json.loads(shown.stdout) if shown.returncode == 0 else None
    return out


def ruled_b(args, commands=None):
    """D61b's ruled job: D61's ruled job again (the same seeds, labels and fixture; its five reports are rewritten, with D61b's scope in
    place of D61's rule 13) and then the comparison with the committed reports (`verification/d61b-compare-report.json`). Exits
    non-zero on any difference or miss. Spends seeds 7701-7760 and the two ruled labels: the coordinator runs it, never the
    implementer."""
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'ruled_b: {why}')
    committed = committed_reports(base)         # read first: the rerun overwrites the working tree's copies
    table = dict(commands) if commands else {**COMMANDS, 'scope': scope_b}
    code = ruled(args, commands=table)
    current = {name: json.loads((ROOT / path).read_text(encoding='utf-8')) for name, path in REPORTS.items() if name != 'regeneration'}
    report = compare_d61(committed, current)
    report['base'] = base
    report['ruled_exit_code'] = code
    report['scope'] = scope_b_of(changed_paths(base))
    report['failure_total'] += report['scope']['failure_total'] + (1 if code else 0)
    write(str(ROOT / 'verification/d61b-compare-report.json'), bind(report, 'compare'))
    print(json.dumps({'ruled_exit_code': code, 'failure_total': report['failure_total'],
                      'differences': {k: v['differences'][:5] for k, v in report['reports'].items() if v['differences']},
                      'problems': {k: v['problems'] for k, v in report['reports'].items() if v['problems']},
                      'added_keys': {k: v['added_keys'] for k, v in report['reports'].items()}, 'stops': report['stops']}, indent=1),
          file=sys.stderr)
    return 1 if code or report['failure_total'] else 0


# --- D61c: the served store answers from an in-memory copy of its snapshot (rules 1, 2, 5 and 6) -------------------------------

# Rule 6 (`scope_c`): what D61c may change from its merge base, every path by name; and what it may not, `patterns/` and the
# generator by prefix (so that a new or forgotten module cannot slip through), the rest by name.
UNTOUCHED_C_PREFIXES = ('patterns/', 'demos/mockups/synthetic/')
UNTOUCHED_C = ('demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/server.py', 'demos/mockups/match_worker.py',
               'demos/mockups/store_parity.py', 'demos/mockups/store_served.py', 'demos/mockups/test_server_access.py',
               'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/d61_partial.cjs',
               'demos/mockups/e3d_requests.cjs')
# The 12 non-D61 reports D61c's change stales, regenerated by `regenerate --only` (rule 1), by exact path.
REGENERATED_C = ('verification/e0c-soundness-report.json', 'verification/e0c-defects-report.json', 'verification/e0c-arms-report.json',
                 'verification/e3d-arms-report.json', 'verification/e3d-census-report.json', 'verification/e3d-worlds-report.json',
                 'verification/e3d-defects-report.json', 'verification/e0d-arms-report.json', 'verification/e0d-census-report.json',
                 'verification/e0d-worlds-report.json', 'verification/e0d-defects-report.json', 'verification/e0d-fidelity-report.json')
D61C_COMPARE_REPORT = 'verification/d61c-compare-report.json'
ALLOWED_CHANGES_C = (
    'demos/mockups/store_trajectory.py', 'demos/mockups/test_store_trajectory.py', 'tools/d61_measure.py', 'tools/test_d61_measure.py',
    'tools/check_report_provenance.py', 'tools/test_report_provenance.py', 'tools/check_test_counts.py',
    'verification/test-count-report.json', 'docs/execution-store.md', 'docs/status.md', 'docs/decisions/engine-increment-log.md',
    '.github/workflows/mockups-image.yml', *REPORTS.values(), D61C_COMPARE_REPORT, *REGENERATED_C)
SERVED_CHANGE = 'demos/mockups/store_trajectory.py'


def scope_c_of(paths):
    """Rule 6: no untouched path changed (`patterns/` and the generator by prefix, the rest by name); every changed path on the
    allowed list, which names each report; every changed path under `verification/` listed; and, so that the rule is not vacuous,
    the served module among the changed paths."""
    untouched = [p for p in paths if p.startswith(UNTOUCHED_C_PREFIXES) or p in UNTOUCHED_C]
    stray = [p for p in paths if p not in ALLOWED_CHANGES_C and p not in untouched]
    vacuous = SERVED_CHANGE not in paths
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')],
            'served_change_present': not vacuous, 'failure_total': len(untouched) + len(stray) + (1 if vacuous else 0)}


def scope_c(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_c: {why}')
    report = {'profile': 'd61c-scope-1.0', 'base': base, **scope_c_of(changed_paths(base))}
    write(args.output, report)
    return report


# Rule 1's exact counts of per-request partial digests compared with the merge base's: the page census (994 requests, 934 answered)
# at each request's own budget and clamped to 1,000, and the ruled templates (30 seeds, 9 templates).
D61C_DIGESTS = (('census', 'rule_1_unchanged', 934), ('census', 'rule_1_unchanged_hosted_budget', 934),
                ('arms', 'rule_1_unchanged_on_ruled_templates', 270))
# The search-budget clamp each pass must record (code review, F3): the hosted-budget pass at 1,000, the other two at none.
D61C_CLAMPS = {'rule_1_unchanged': None, 'rule_1_unchanged_hosted_budget': HOSTED_SEARCH_BUDGET,
               'rule_1_unchanged_on_ruled_templates': None}


def compare_d61c(committed, current, memory_seen):
    """D61c's rule 1: everything `compare_d61` checks, and for each of the three rule-1 passes: present, no failures, exactly the
    stated number of partial digests compared, none left out because the merge base stopped, and the page's (or every used ruled
    seed's) Graph among the compared; and the copy into memory in force on every store `Served` started (`memory_seen`, each
    `status()['memory_tables']`, equal to the store's table count)."""
    from patterns import execution_store as es
    report = compare_d61(committed, current)
    report['profile'] = 'd61c-compare-1.0'
    checks, fails = {}, 0
    used = [str(s) for s in ((current.get('arms') or {}).get('seeds') or {}).get('used') or []]
    for name, key, want in D61C_DIGESTS:
        r = (current.get(name) or {}).get(key)
        problems = []
        if not isinstance(r, dict):
            problems.append(f'{key}: missing from the {name} report')
            r = {}
        else:
            if r.get('failures'):
                problems.append(f'{key}: failures {r["failures"]}')
            if r.get('partial_digests_compared') != want:
                problems.append(f'{key}: {r.get("partial_digests_compared")} partial digests compared, not {want}')
            if r.get('partial_digests_excluded_stopped'):
                problems.append(f'{key}: requests left out as stopped at the merge base: {r["partial_digests_excluded_stopped"][:5]}')
            if 'search_budget_clamp' not in r or r['search_budget_clamp'] != D61C_CLAMPS[key]:
                problems.append(f'{key}: search budget clamp {r.get("search_budget_clamp", "not recorded")}, not {D61C_CLAMPS[key]}')
            graphs = set(r.get('graph_stated_compared') or ())
            needed = {'page'} if name == 'census' else set(used)
            if not needed or needed - graphs:
                problems.append(f'{key}: the Graph template (stated findings) not compared for {sorted(needed - graphs) or "any cohort"}')
        checks[key] = {'report': name, 'partial_digests_compared': r.get('partial_digests_compared'), 'expected': want,
                       'search_budget_clamp': r.get('search_budget_clamp'), 'expected_clamp': D61C_CLAMPS[key],
                       'graph_stated_compared': r.get('graph_stated_compared'), 'problems': problems}
        fails += len(problems)
    tables = len(es.TABLES)
    seen = list(memory_seen)
    memory = {'seen': seen, 'expected_each': tables, 'problems': []}
    if not seen:
        memory['problems'].append('no served store recorded its copy into memory')
    elif any(x != tables for x in seen):
        memory['problems'].append(f'a served store did not copy its {tables} tables into memory: {seen}')
    fails += len(memory['problems'])
    report['rule_1_d61c'] = checks
    report['memory_tables_seen'] = memory
    report['failure_total'] += fails
    return report


# Rule 5 before the regeneration: the gate names exactly these 17 reports, through exactly these two files.
STALE_BEFORE_C = (*REPORTS.values(), 'verification/e0c-arms-report.json', 'verification/e0c-defects-report.json',
                  'verification/e0c-soundness-report.json', 'verification/e0d-arms-report.json', 'verification/e0d-census-report.json',
                  'verification/e0d-defects-report.json', 'verification/e0d-fidelity-report.json', 'verification/e0d-worlds-report.json',
                  'verification/e3d-arms-report.json', 'verification/e3d-census-report.json', 'verification/e3d-defects-report.json',
                  'verification/e3d-worlds-report.json')
STALE_FILES_C = ('demos/mockups/store_trajectory.py', 'tools/d61_measure.py')


def provenance_sets(text):
    """(reports, files, problems, reports counted, lines not read) from `check_report_provenance.py`'s output."""
    import re
    reports, files, unread, counted, problems = set(), set(), [], None, None
    for line in text.splitlines():
        if line.startswith('::error::'):
            got = re.match(r'::error::(verification/[^:]+): (\S+) no longer matches its recorded digest$', line)
            if got:
                reports.add(got.group(1))
                files.add(got.group(2))
            else:
                unread.append(line)
        got = re.match(r'report provenance: (\d+) reports, \d+ bindings, (\d+) stale', line)
        if got:
            counted, problems = int(got.group(1)), int(got.group(2))
    return reports, files, problems, counted, unread


def rule_5_before(text):
    """Rule 5 before the regeneration, mechanically: the gate's reports are exactly `STALE_BEFORE_C`, its files exactly
    `STALE_FILES_C`, 22 problems, and no line of another kind. The reports it counted are recorded: 84 here (`d61b-compare` is
    historical and `d61c-compare` not yet written); rule 5's floor of 85 holds once `d61c-compare-report.json` is committed, which
    the gate itself shows after the ruled job."""
    reports, files, problems, counted, unread = provenance_sets(text)
    fails = []
    if reports != set(STALE_BEFORE_C):
        fails.append(f'reports not the 17: extra {sorted(reports - set(STALE_BEFORE_C))}, missing {sorted(set(STALE_BEFORE_C) - reports)}')
    if files != set(STALE_FILES_C):
        fails.append(f'files not the two: {sorted(files)}')
    if problems != 22:
        fails.append(f'{problems} problems, not 22')
    if counted is None:
        fails.append('the gate printed no count')
    if unread:
        fails.append(f'lines of another kind: {unread[:5]}')
    return {'reports': sorted(reports), 'files': sorted(files), 'problems': problems, 'reports_counted': counted,
            'failures': fails, 'failure_total': len(fails)}


BOUND_AFTER_C = {**{path: name for name, path in REPORTS.items()}, D61C_COMPARE_REPORT: 'compare'}


def rule_5_after_of(text, reports, tracked, skipped, served_digest, base_digest):
    """Rule 5 after the ruled job and the regeneration (code review, F2): the gate prints no problem and 0 stale and counts at least
    85 reports; each of the five D61 reports and `d61c-compare-report` is tracked, not skipped by the gate (`HISTORICAL`,
    `UNBOUND`), binds `demos/mockups/store_trajectory.py` at its current digest, which is not the merge base's, and carries the
    `result_sha256` of its own body. `reports` maps each path to its parsed report (None when missing)."""
    found, files, problems, counted, unread = provenance_sets(text)
    errors = [line for line in text.splitlines() if line.startswith('::error::')]
    fails = []
    if errors or problems != 0:
        fails.append(f'the gate is not clean: {problems} stale, {errors[:5]}')
    if counted is None or counted < 85:
        fails.append(f'{counted} reports counted, fewer than 85')
    if served_digest == base_digest:
        fails.append(f'{SERVED_CHANGE} has the merge base\'s digest')
    rows = {}
    for path, name in BOUND_AFTER_C.items():
        report, problem = reports.get(path), []
        if path not in tracked:
            problem.append('not tracked')
        if path in skipped:
            problem.append('skipped by the gate (HISTORICAL or UNBOUND)')
        if not isinstance(report, dict):
            problem.append('missing or unreadable')
        else:
            bound = (report.get('artifacts') or {}).get(SERVED_CHANGE)
            if bound != served_digest:
                problem.append(f'binds {SERVED_CHANGE} at {bound}, not at its current digest')
            if report.get('result_sha256') != result_digest(report, name):
                problem.append('`result_sha256` is not the digest of the report')
        rows[path] = problem
        fails.extend(f'{path}: {x}' for x in problem)
    return {'reports_counted': counted, 'problems': problems, 'served_digest': served_digest, 'base_digest': base_digest,
            'reports': rows, 'failures': fails, 'failure_total': len(fails)}


def rule_5_after(args):
    """The coordinator's check after the ruled job's commit and the regeneration's (rule 5, after): `rule_5_after_of` on the gate's
    output and the committed reports. Exits non-zero on any miss."""
    import importlib.util
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'rule_5_after: {why}')
    gate = subprocess.run([sys.executable, str(ROOT / 'tools/check_report_provenance.py')], cwd=ROOT, capture_output=True, text=True)
    spec = importlib.util.spec_from_file_location('_d61c_gate', ROOT / 'tools/check_report_provenance.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    tracked = set(module.tracked_reports())
    reports = {}
    for path in BOUND_AFTER_C:
        try:
            reports[path] = json.loads((ROOT / path).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            reports[path] = None
    shown = subprocess.run(['git', 'show', f'{base}:{SERVED_CHANGE}'], cwd=ROOT, capture_output=True)
    report = {'profile': 'd61c-rule-5-after-1.0', 'base': base, **rule_5_after_of(
        gate.stdout + gate.stderr, reports, tracked, set(module.HISTORICAL) | set(module.UNBOUND),
        hashlib.sha256((ROOT / SERVED_CHANGE).read_bytes()).hexdigest(),
        hashlib.sha256(shown.stdout).hexdigest() if shown.returncode == 0 else None)}
    write(args.output, report)
    return report


def ruled_c(args, commands=None):
    """D61c's ruled job: rule 5's stale set read first (before anything is rewritten), D61's ruled job again (the same seeds, labels and
    fixture, with D61c's scope in place of D61's rule 13 and the hosted-budget census pass), then `compare_d61c` against the reports
    committed at the merge base (`verification/d61c-compare-report.json`, bound). Exits non-zero on any difference or miss. Spends
    seeds 7701-7760 and the two ruled labels: the coordinator runs it, never the implementer."""
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'ruled_c: {why}')
    gate = subprocess.run([sys.executable, str(ROOT / 'tools/check_report_provenance.py')], cwd=ROOT, capture_output=True, text=True)
    provenance = rule_5_before(gate.stdout + gate.stderr)
    committed = committed_reports(base)         # read first: the rerun overwrites the working tree's copies
    MEMORY_TABLES_SEEN.clear()
    table = dict(commands) if commands else {**COMMANDS, 'scope': scope_c}
    code = ruled(args, commands=table, hosted_budget=True)
    current = {name: json.loads((ROOT / path).read_text(encoding='utf-8')) for name, path in REPORTS.items()}
    report = compare_d61c(committed, current, MEMORY_TABLES_SEEN)
    report['base'] = base
    report['ruled_exit_code'] = code
    report['scope'] = scope_c_of(changed_paths(base))
    report['rule_5_before_regeneration'] = provenance
    report['failure_total'] += report['scope']['failure_total'] + provenance['failure_total'] + (1 if code else 0)
    write(str(ROOT / D61C_COMPARE_REPORT), bind(report, 'compare'))
    print(json.dumps({'ruled_exit_code': code, 'failure_total': report['failure_total'],
                      'differences': {k: v['differences'][:5] for k, v in report['reports'].items() if v['differences']},
                      'problems': {k: v['problems'] for k, v in report['reports'].items() if v['problems']},
                      'rule_1_d61c': {k: v['problems'] for k, v in report['rule_1_d61c'].items() if v['problems']},
                      'memory_tables_seen': report['memory_tables_seen'], 'rule_5': provenance['failures'],
                      'scope': {k: report['scope'][k] for k in ('untouched_changed', 'not_allowed', 'served_change_present')},
                      'added_keys': {k: v['added_keys'] for k, v in report['reports'].items()}, 'stops': report['stops']}, indent=1),
          file=sys.stderr)
    return 1 if code or report['failure_total'] else 0


# Rule 2 (`speed_c`): four fresh processes in ABBA order (merge base, branch, branch, merge base) over the page cohort, under the
# bench lock (the caller's), refused when the machine is loaded.
SPEED_LOAD_MAX = 3.0
SPEED_REFUSED = 3                 # the exit code of a refused run: neither a pass nor a miss, and no report
SPEED_WARMUP, SPEED_REPEATS = 3, 21
SPEED_ORDER = ('base', 'branch', 'branch', 'base')
SPEED_BARS = {'2a_graph_ratio_max': 0.60, '2b_sequence_tree_ratio_max': 1.00, '2c_replay_factor': 8, '2d_base_replay_factor': 7}
SPEED_REPORTED_FACTORS = (9, 10)


def replay(outside_s, subs_s, factor, deadline=DEADLINE_S, gaps_s=(), after_s=0.0):
    """A measured call replayed through `store_partial`'s guard, every time scaled by `factor`: the clock starts after `outside_s`,
    and a sub-request starts only when the clock plus the longest so far is under the deadline (the evaluator's own copy of the
    rule). With all of the call's time outside the lattice as `outside_s` this is the conservative replay (2c); in order (code
    review, F6), `outside_s` is the time before the first sub-request, `gaps_s[i]` the time after sub-request i before the next,
    and `after_s` the time after the last, which the guard never sees (2d). {'complete', 'asked', 'stopped_after', 'finish'}
    (seconds; `finish` includes `after_s`)."""
    t, longest, asked = outside_s * factor, 0.0, 0
    for i, s in enumerate(subs_s):
        if t + longest >= deadline:
            return {'complete': False, 'asked': asked, 'stopped_after': asked, 'finish': round(t + after_s * factor, 3)}
        d = s * factor
        t += d
        longest = max(longest, d)
        asked += 1
        if i < len(gaps_s) and i + 1 < len(subs_s):
            t += gaps_s[i] * factor
    return {'complete': True, 'asked': asked, 'stopped_after': None, 'finish': round(t + after_s * factor, 3)}


def median(values):
    ordered = sorted(values)
    n = len(ordered)
    if not n:
        return None
    return ordered[n // 2] if n % 2 else (ordered[n // 2 - 1] + ordered[n // 2]) / 2


def _speed(inp, out):
    """A child of `speed_c`: one process over the page cohort, from the code at `root` (its path first, asserted). Warm-up, then
    `SPEED_REPEATS` unwrapped calls of each stated template, then as many Graph calls with a timer around each `run` the partial asks
    (`store_partial.parts` wrapped in this process only; the served files are never edited)."""
    data = json.loads(Path(inp).read_text())
    root = Path(data['root']).resolve()
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import importlib
    import store_trajectory
    assert Path(store_trajectory.__file__).resolve().is_relative_to(root), 'the code at root was not the code imported'
    # the module the served path imports, loaded here by name so that the wrap below does not depend on the warm-up (code review,
    # F5); the evaluator itself imports none of the code under test
    lattice = importlib.import_module('patterns.store_partial')
    assert Path(lattice.__file__).resolve().is_relative_to(root), 'the partial at root was not the one imported'
    store = store_trajectory.TrajectoryStore(cohort=data['cohort'], root=Path(data['tmp'])).start()
    status = store.status()
    assert status.get('available'), status
    specs = {c['name']: {**clamp_budget(spec_of(c), data['budget']), 'partial': True} for c in data['cases']}
    for _ in range(data['warmup']):
        for spec in specs.values():
            store.match(spec)
    calls = {name: [] for name in specs}
    for _ in range(data['repeats']):
        for name, spec in specs.items():
            began = time.perf_counter()
            answer = store.match(spec)
            wall = time.perf_counter() - began
            calls[name].append({'wall_s': wall, 'partial_ms': answer.get('partial_ms'), 'elapsed_ms': answer.get('elapsed_ms'),
                                'partial_requests': answer.get('partial_requests'), 'partial_stopped': answer.get('partial_stopped'),
                                'digest': partial_digest(answer)})
    original, runs = lattice.parts, []

    def timed_parts(run, *rest, **kw):
        def timed_run(*a, **k):
            t0 = time.perf_counter()
            try:
                return run(*a, **k)
            finally:
                runs.append((t0, time.perf_counter()))
        return original(timed_run, *rest, **kw)
    wrapped = []
    lattice.parts = timed_parts
    try:
        for _ in range(data['repeats']):
            runs.clear()
            began = time.perf_counter()
            answer = store.match(specs[data['graph']])
            ended = time.perf_counter()
            wall, subs = ended - began, [b - a for a, b in runs]
            # code review, F6: the time outside the lattice split by where it falls: before the first sub-request (the main match
            # and the partial's set-up), between sub-requests, and after the last (the answer's assembly)
            wrapped.append({'wall_s': wall, 'partial_ms': answer.get('partial_ms'), 'partial_requests': answer.get('partial_requests'),
                            'partial_stopped': answer.get('partial_stopped'), 'digest': partial_digest(answer), 'subs_s': subs,
                            'outside_s': wall - sum(subs), 'before_s': (runs[0][0] - began) if runs else wall,
                            'gaps_s': [runs[i + 1][0] - runs[i][1] for i in range(len(runs) - 1)],
                            'after_s': (ended - runs[-1][1]) if runs else 0.0})
    finally:
        lattice.parts = original
    store.close()
    Path(out).write_text(json.dumps({'root': str(root), 'status_memory_tables': status.get('memory_tables'), 'calls': calls,
                                     'wrapped_graph': wrapped}))


def speed_side(code_root, cases, cohort, tmp, graph, label):
    """One fresh process of `speed_c` (`_speed`), its result."""
    work = Path(tmp) / label
    work.mkdir()
    inp, out = work / 'in.json', work / 'out.json'
    inp.write_text(json.dumps({'root': str(code_root), 'cohort': str(cohort), 'tmp': str(work / 'root'), 'cases': cases, 'graph': graph,
                               'budget': HOSTED_SEARCH_BUDGET, 'warmup': SPEED_WARMUP, 'repeats': SPEED_REPEATS}))
    subprocess.run([sys.executable, '-I', str(Path(__file__).resolve()), '_speed', str(inp), str(out)], check=True, cwd=work)
    return json.loads(out.read_text())


def speed_of(sides, graph):
    """Rule 2's bars and the equal-work checks from the four processes (`sides`: [(label, result)] in ABBA order)."""
    fails = []
    by = defaultdict(list)
    for label, result in sides:
        by[label].append(result)
    names = sorted(sides[0][1]['calls'])
    templates, ratios = {}, {}
    for name in names:
        row = {}
        for label in ('base', 'branch'):
            calls = [c for r in by[label] for c in r['calls'][name]]
            row[label] = {'partial_ms_median': median([c['partial_ms'] for c in calls]),
                          'partial_ms_median_by_process': [median([c['partial_ms'] for c in r['calls'][name]]) for r in by[label]],
                          'elapsed_ms_median': median([c['elapsed_ms'] for c in calls]),
                          'wall_ms_median': round(1000 * median([c['wall_s'] for c in calls]), 1),
                          'partial_requests': sorted({c['partial_requests'] for c in calls}, key=str),
                          'stopped': sum(1 for c in calls if c['partial_stopped']), 'digests': sorted({c['digest'] for c in calls})}
        templates[name] = row
        if row['base']['stopped'] or row['branch']['stopped']:
            fails.append(f'{name}: a timed answer stopped ({row["base"]["stopped"]} merge base, {row["branch"]["stopped"]} branch)')
        if len(set(row['base']['partial_requests'] + row['branch']['partial_requests'])) != 1:
            fails.append(f'{name}: partial_requests differ: {row["base"]["partial_requests"]} / {row["branch"]["partial_requests"]}')
        if len(set(row['base']['digests'] + row['branch']['digests'])) != 1:
            fails.append(f'{name}: the partial digests differ between or within the sides')
        b, a = row['base']['partial_ms_median'], row['branch']['partial_ms_median']
        ratios[name] = round(a / b, 3) if b else None
    graphs = [n for n in names if n == graph]
    if len(graphs) != 1:
        fails.append(f'exactly one case named {graph!r} is needed, found {len(graphs)}')
    elif templates[graph]['branch']['partial_requests'] != [10]:
        fails.append(f'Graph asked {templates[graph]["branch"]["partial_requests"]} sub-requests, not 10')
    wrapped = {}
    for label in ('base', 'branch'):
        calls = [c for r in by[label] for c in r['wrapped_graph']]
        lengths = {len(c['subs_s']) for c in calls}
        if any(c['partial_stopped'] for c in calls) or len(lengths) != 1 or any(len(c['subs_s']) != c['partial_requests'] for c in calls):
            fails.append(f'{label}: a wrapped Graph call stopped or asked a different number of sub-requests ({sorted(lengths)})')
            wrapped[label] = None
            continue
        n = lengths.pop()
        subs = [median([c['subs_s'][i] for c in calls]) for i in range(n)]
        outside = median([c['outside_s'] for c in calls])
        before = median([c['before_s'] for c in calls])
        gaps = [median([c['gaps_s'][i] for c in calls]) for i in range(n - 1)]
        after = median([c['after_s'] for c in calls])
        unwrapped = templates.get(graph, {}).get(label, {}).get('partial_ms_median')
        wrapped[label] = {'subs_s_median_by_position': [round(x, 5) for x in subs], 'outside_s_median': round(outside, 5),
                          'before_s_median': round(before, 5), 'gaps_s_median_by_position': [round(x, 5) for x in gaps],
                          'after_s_median': round(after, 5),
                          'partial_ms_median': median([c['partial_ms'] for c in calls]),
                          'wrapper_overhead': round(median([c['partial_ms'] for c in calls]) / unwrapped, 3) if unwrapped else None,
                          # 2c reads the conservative replay (all the time outside the lattice first), 2d the replay in order
                          'replay': {f'x{f}': replay(outside, subs, f) for f in (5, 6, 7, 8, 9, 10, 11)},
                          'replay_in_order': {f'x{f}': replay(before, subs, f, gaps_s=gaps, after_s=after) for f in (5, 6, 7, 8, 9, 10, 11)}}
    from patterns import execution_store as es       # code review, F4: the copy in force on the branch, absent at the merge base
    for i, (label, result) in enumerate(sides):
        tables = result.get('status_memory_tables')
        if label == 'branch' and tables != len(es.TABLES):
            fails.append(f'process {i + 1} (branch): memory_tables {tables}, not {len(es.TABLES)}')
        if label == 'base' and tables not in (None, 0):
            fails.append(f'process {i + 1} (merge base): memory_tables {tables}, not absent or 0')
    seq = next((n for n in names if n.startswith('sequence') and n.endswith('stated findings')), None)
    tree = next((n for n in names if n.startswith('tree') and n.endswith('stated findings')), None)
    if seq is None or tree is None:
        fails.append('the Sequence or Tree template (stated findings) is missing')
    bars = {
        '2a_graph_partial_ms_ratio_at_most_0.60': ratios.get(graph) is not None and ratios[graph] <= SPEED_BARS['2a_graph_ratio_max'],
        '2b_sequence_and_tree_ratios_at_most_1.00': all(ratios.get(n) is not None and ratios[n] <= SPEED_BARS['2b_sequence_tree_ratio_max']
                                                         for n in (seq, tree)),
        '2c_branch_replay_complete_at_x8': bool(wrapped.get('branch')) and wrapped['branch']['replay']['x8']['complete'],
        '2d_base_replay_stops_at_x7': bool(wrapped.get('base')) and not wrapped['base']['replay_in_order']['x7']['complete']}
    return {'templates': templates, 'ratios_branch_over_base': ratios, 'wrapped_graph': wrapped, 'bars': bars,
            'reported': {'2e_graph_partial_ms_median_branch': templates.get(graph, {}).get('branch', {}).get('partial_ms_median'),
                         **{f'replay_branch_x{f}': (wrapped.get('branch') or {}).get('replay', {}).get(f'x{f}') for f in SPEED_REPORTED_FACTORS}},
            'equal_work_failures': fails, 'failure_total': len(fails) + sum(1 for ok in bars.values() if not ok)}


def speed_c(args, side=None, load=None):
    """Rule 2: Graph's, Sequence's and Tree's partial on the branch against the merge base, four fresh processes in ABBA order. Run
    under the bench lock (the caller holds it). Refused (exit 3, `SPEED_LOAD_TOO_HIGH` on stderr, no report) when the one-minute load
    is above `SPEED_LOAD_MAX` before any of the four processes. `side` and `load` are for tests."""
    import e3d_measure as e3d
    side = side or speed_side
    load = load or (lambda: os.getloadavg()[0])
    output = args.output
    if not output:
        raise SystemExit('speed_c: pass --output FILE')
    if Path(output).resolve().is_relative_to((ROOT / 'verification').resolve()) and not getattr(args, 'ruled', False):
        raise SystemExit('speed_c: writing under verification/ needs --ruled')
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'speed_c: {why}')
    cases = [c for c in e3d.requests_of(e3d.SERVED, node_of(args), 'templates')['cases'] if c['name'].endswith('stated findings')]
    graph = 'graph, stated findings'
    loads, sides = [], []
    with tempfile.TemporaryDirectory(prefix='d61c-speed-') as tmp, base_checkout(base) as base_root:
        for i, label in enumerate(SPEED_ORDER):
            now = load()
            loads.append(round(now, 2))
            if now > SPEED_LOAD_MAX:
                print(f'SPEED_LOAD_TOO_HIGH: one-minute load {now:.2f} > {SPEED_LOAD_MAX} before process {i + 1} ({label}); '
                      f'loads so far {loads}; no report written', file=sys.stderr)
                return SPEED_REFUSED
            sides.append((label, side(base_root if label == 'base' else ROOT, cases, e3d.SERVED, tmp, graph, f'{i + 1}-{label}')))
    report = {'profile': 'd61c-speed-1.0', 'base': base, 'order': list(SPEED_ORDER), 'loads_1min': loads, 'load_max': SPEED_LOAD_MAX,
              'search_budget': HOSTED_SEARCH_BUDGET, 'warmup_calls_per_template': SPEED_WARMUP, 'repeats': SPEED_REPEATS,
              'deadline_s': DEADLINE_S, 'memory_tables': {f'{i + 1}-{label}': r.get('status_memory_tables') for i, (label, r) in enumerate(sides)},
              **speed_of(sides, graph),
              'processes': [{'label': label, 'calls': r['calls'], 'wrapped_graph': r['wrapped_graph']} for label, r in sides]}
    write(output, report)
    print(json.dumps({k: report[k] for k in ('loads_1min', 'ratios_branch_over_base', 'bars', 'reported', 'equal_work_failures',
                                             'failure_total', 'memory_tables')}, indent=1), file=sys.stderr)
    return 1 if report['failure_total'] else 0


# --- regeneration (rule 12) and the ruled job: written, never run before the ruled run -----------------------------------------

# Each regenerated report by its own tool on its own spent seeds (plan 6.2: 27 regenerated, 2 frozen).
REGENERATED = {}
for _name, _cmds in {'d46_windows': ('d46-window', ('census', 'reference', 'usefulness')),
                     'd47_page': ('d47-page', ('census', 'reference', 'usefulness')),
                     'd52_anchor': ('d52d-anchor', ('census', 'reference', 'usefulness'))}.items():
    for _c in _cmds[1]:
        REGENERATED[f'{_cmds[0]}-{_c}'] = ('node', [f'demos/mockups/{_name}.cjs', _c, '--output', '{path}'],
                                           f'verification/{_cmds[0]}-{_c}-report.json')
REGENERATED['d49-flip-usefulness'] = ('node', ['demos/mockups/d49_flip.cjs', 'usefulness', '--output', '{path}'],
                                      'verification/d49-flip-usefulness-report.json')
for _c in ('soundness', 'defects', 'arms'):
    REGENERATED[f'e0b-mention-time-{_c}'] = (sys.executable, ['tools/e0_measure.py', _c, '--committed', '--output', '{path}']
                                             if _c != 'arms' else ['tools/e0_measure.py', 'arms', '--node', '{node}', '--output', '{path}'],
                                             f'verification/e0b-mention-time-{_c}-report.json')
REGENERATED.update({
    'e0c-soundness': (sys.executable, ['tools/e0c_measure.py', 'soundness', '--committed', '--ruled', '--output', '{path}'],
                      'verification/e0c-soundness-report.json'),
    'e0c-defects': (sys.executable, ['tools/e0c_measure.py', 'defects', '--ruled', '--output', '{path}'], 'verification/e0c-defects-report.json'),
    'e0c-arms': (sys.executable, ['tools/e0c_measure.py', 'arms', '--ruled', '--node', '{node}', '--output', '{path}'],
                 'verification/e0c-arms-report.json')})
for _c in ('arms', 'census'):
    REGENERATED[f'e3d-{_c}'] = (sys.executable, ['tools/e3d_measure.py', _c, '--node', '{node}', '--output', '{path}'],
                                f'verification/e3d-{_c}-report.json')
for _c in ('worlds', 'defects'):
    REGENERATED[f'e3d-{_c}'] = (sys.executable, ['tools/e3d_measure.py', _c, '--output', '{path}'], f'verification/e3d-{_c}-report.json')
for _c in ('arms', 'census', 'worlds', 'defects', 'fidelity'):
    REGENERATED[f'e0d-{_c}'] = (sys.executable, ['tools/e0d_measure.py', _c, '--ruled', '--node', '{node}', '--output', '{path}'],
                                f'verification/e0d-{_c}-report.json')
REGENERATED['e1c-arms'] = (sys.executable, ['tools/e1_measure.py', 'arms', '--node', '{node}', '--output', '{path}'],
                           'verification/e1c-arms-report.json')
REGENERATED['e3b-arms'] = (sys.executable, ['tools/e3_measure.py', 'arms', '--node', '{node}', '--output', '{path}'],
                           'verification/e3b-arms-report.json')
FROZEN = ('verification/e0d-latency-verdict.json', 'verification/e0d-regeneration-report.json')
EXPECTED_EXIT = {'e0c-defects': 1}
TIMING_KEYS = {'artifacts', 'result_sha256', 'timings_seconds', 'seconds', 'elapsed_ms'}
# The paths a regeneration legitimately changes, each with its reason (a `*` stands for any one key). Nothing else is ignored.
_BASE = ('/base', 'the merge base the run was made against: it moves with main')
_COST = ('/view_cost/*/median_ms_all_patients', 'a wall-clock median of the page views')
_CENSUS_BASE = ('/ruled/rule_3_1_requests_identical/base', 'the merge base of the requests comparison (E5b D48b finding; E0d drops it too)')
VOLATILE = {'d46-window-census': (_BASE, _COST), 'd47-page-census': (_BASE, _COST, ('/elapsed_s', 'wall-clock seconds of the run')),
            'd52d-anchor-census': (_BASE,), 'e3d-census': (_CENSUS_BASE,), 'e0d-census': (_CENSUS_BASE,)}


def drop_paths(value, patterns, path=''):
    """`value` without the dicts' keys whose path matches a pattern (`/a/*/b`)."""
    if isinstance(value, dict):
        out = {}
        for k, v in value.items():
            here = f'{path}/{k}'
            if any(len(q := pat.split('/')) == len(here.split('/')) and all(a in ('*', b) for a, b in zip(q, here.split('/')))
                   for pat in patterns):
                continue
            out[k] = drop_paths(v, patterns, here)
        return out
    if isinstance(value, list):
        return [drop_paths(v, patterns, f'{path}/{i}') for i, v in enumerate(value)]
    return value


def e0d_digest(report):
    """E0d's `result_digest`: the report without its artifacts, timings and own digest."""
    body = {k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256')}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def strip(value, keys):
    if isinstance(value, dict):
        return {k: strip(v, keys) for k, v in value.items() if k not in keys}
    if isinstance(value, list):
        return [strip(v, keys) for v in value]
    return value


def differences(a, b, path='', out=None, limit=20):
    """The paths at which two JSON values differ (at most `limit`)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f'{path}/{k}')
            else:
                differences(a[k], b[k], f'{path}/{k}', out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            differences(x, y, f'{path}/{i}', out, limit)
    elif a != b:
        out.append(path or '/')
    return out[:limit]


def regeneration_equal(old, new, name=None):
    """Each regenerated report equals its committed figures but for timings, digests, artifacts and the named volatile paths
    (`VOLATILE`); any other difference is traced (returned). An E0d report's `result_sha256` must also equal the committed one
    (plan 6.2); where the report carries a volatile path (the census's merge base) the digest is compared without it.
    (equal, the differing paths)."""
    volatile = [path for path, _ in VOLATILE.get(name, ())]
    a, b = drop_paths(strip(old, TIMING_KEYS), volatile), drop_paths(strip(new, TIMING_KEYS), volatile)
    diff = differences(a, b)
    if name and name.startswith('e0d-'):
        if volatile:
            same = e0d_digest(drop_paths(old, volatile)) == e0d_digest(drop_paths(new, volatile))
        else:
            same = old.get('result_sha256') is not None and old.get('result_sha256') == new.get('result_sha256')
        if not same:
            diff.append('/result_sha256')
    return not diff, diff


def regenerate(args):
    """Rule 12: each report regenerated by its own tool into its own path and compared with the merge base's copy. Under the bench
    lock; the coordinator runs it, never the implementer."""
    node = node_of(args)
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'regenerate: {why}')
    out = {}
    for name, (tool, argv, path) in REGENERATED.items():
        if args.only and name not in args.only.split(','):
            continue
        shown = subprocess.run(['git', 'show', f'{base}:{path}'], cwd=ROOT, capture_output=True, text=True)
        old = json.loads(shown.stdout) if shown.returncode == 0 else None
        target = ROOT / path
        aside = target.with_name(target.name + '.before-regenerate')
        if target.exists():
            target.replace(aside)
        started = time.perf_counter()
        done = subprocess.run([node if tool == 'node' else tool, *[a.format(node=node, path=str(target)) for a in argv]], cwd=ROOT)
        written = target.is_file()
        new = json.loads(target.read_text(encoding='utf-8')) if written else None
        if aside.exists():
            if written:
                aside.unlink()
            else:
                aside.replace(target)
        equal, diff = (False, ['no report']) if old is None or new is None else regeneration_equal(old, new, name)
        out[name] = {'exit_code': done.returncode, 'expected_exit_code': EXPECTED_EXIT.get(name, 0), 'report_written': written,
                     'results_equal': equal, 'differences': diff, 'seconds': round(time.perf_counter() - started),
                     'met': done.returncode == EXPECTED_EXIT.get(name, 0) and written and equal}
        print(f'{name}: exit {done.returncode}, written {written}, equal {equal}', file=sys.stderr, flush=True)
    report = {'profile': 'd61-regeneration-1.0', 'base': base, 'reports': out, 'frozen': list(FROZEN),
              'failure_total': sum(1 for v in out.values() if not v['met'])}
    write(args.output, report)
    return report


@contextlib.contextmanager
def base_checkout(base):
    """A detached git worktree of the merge base (rule 1's served-answer comparison), removed afterwards."""
    with tempfile.TemporaryDirectory(prefix='d61-base-') as tmp:
        path = Path(tmp) / 'base'
        subprocess.run(['git', 'worktree', 'add', '--detach', str(path), base], cwd=ROOT, check=True, capture_output=True)
        try:
            yield path
        finally:
            subprocess.run(['git', 'worktree', 'remove', '--force', str(path)], cwd=ROOT, capture_output=True)


def nest(report, nested):
    """Records the rules `nested` ({key: rule report}) inside `report`: its failure total and vacuity take theirs in."""
    report.update(nested)
    report['failure_total'] = report.get('failure_total', 0) + sum(r.get('failure_total', 0) for r in nested.values())
    report['vacuous'] = bool(report.get('vacuous')) or any(r.get('vacuous') for r in nested.values())
    return report


def ruled(args, commands=None, hosted_budget=False):
    """The ruled job: every rule the plan places in the ruled run, recorded in the five reports under `verification/`. Rules 1
    (answers unchanged, also against the merge base), 4 (structure), 11 (search budget), 13 (scope) and 15 (per-step counts)
    and the coupled fixture go into the census report; rules 1 and 15 on the ruled templates go into the arms report; the
    fixture also feeds `defects`, so `found_only_lattice` runs. Never run before the coordinator's ruled run (it spends seeds
    7701-7760 and the two worlds labels). `commands` is the table of the rules' functions (a test substitutes it). D61c
    (`hosted_budget`): the census report also holds `rule_1_unchanged_hosted_budget`, rule 1 on the page census with every
    request's search budget clamped to the hosted 1,000, against the same merge-base worktree."""
    import types
    commands = commands or COMMANDS
    node = node_of(args)
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'ruled: {why}')

    def run(name, **extra):
        ns = types.SimpleNamespace(**{'output': os.devnull, 'node': node, 'ruled': True, 'requests': None, 'snapshot': None,
                                      'only': None, 'set': 'census', 'base': None, 'with_u': False, 'extension': None,
                                      'repeats': 8, 'label': None, 'cases': CASE_FLOOR, 'budget': None, **extra})
        return commands[name](ns)

    reports = {}
    with tempfile.TemporaryDirectory(prefix='d61-ruled-') as tmp, base_checkout(base) as base_root:
        snapshot, _ = build_fixture(Path(tmp) / 'store')
        census_report = run('census', cohorts='page', with_u=True)
        fixture = run('coupled', snapshot=snapshot)
        arms_report = run('arms', cohorts=','.join(map(str, ARM_SEEDS)), extension=ARM_EXTEND)
        used = ','.join(arms_report['seeds']['used'])
        census_rules = {
            'rule_1_unchanged': run('unchanged', cohorts='page', base=str(base_root)),
            'rule_4_structure': run('structure', cohorts='page'),
            'rule_11_budget': run('budget', cohorts='page'),
            'rule_13_scope': run('scope'),
            'rule_15_step_counts': run('step_counts', cohorts='page'),
            'coupled_fixture': fixture}
        if hosted_budget:
            census_rules['rule_1_unchanged_hosted_budget'] = run('unchanged', cohorts='page', base=str(base_root),
                                                                 budget=HOSTED_SEARCH_BUDGET)
        reports['census'] = nest(census_report, census_rules)
        reports['arms'] = nest(arms_report, {
            'rule_1_unchanged_on_ruled_templates': run('unchanged', cohorts=used, base=str(base_root)),
            'rule_15_step_counts_on_ruled_templates': run('step_counts', cohorts=used)})
        reports['worlds'] = run('worlds', label=WORLDS_SEED, cases=12000)
        reports['defects'] = run('defects', label=DEFECTS_SEED, cohorts='page', snapshot=snapshot)
        reports['latency'] = run('latency', cohorts='page')
    codes = {}
    for name, report in reports.items():
        write(str(ROOT / REPORTS[name]), bind(report, name))      # D61b: the nested rules are in by now, so the digest is taken here
        codes[name] = exit_code(report)
    print(json.dumps(codes), file=sys.stderr)
    return max(codes.values())


# --- W4: "A or B" within a step. Its scope (G1) and the D61 reports' rerun against the committed ones (group B) ----------------

# G1 (`scope_w4`): what W4 may change from its merge base. `patterns/` and the generator by prefix, with the modules W4 edits and
# the package's tests named as the exceptions, so that a new or forgotten module cannot slip through; every other path by name; and
# every report by exact path. Here, not in `tools/w4_measure.py` (which imports it), so that `ruled_w4`'s closure stays inside
# `ruled_c`'s and the five D61 reports bind no new file (plan 2.7, R2-2).
UNTOUCHED_W4_PREFIXES = ('patterns/', 'demos/mockups/synthetic/')
PATTERNS_W4 = ('patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/execution_store.py',
               'patterns/execution_store_reference.py', 'patterns/store_conditions.py', 'patterns/store_conditions_relative.py',
               'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py', 'patterns/store_conditions_counts.py',
               'patterns/api.py')
# Named as untouched (plan 6 and the brief), also inside the prefixes: listed so that the report says which rule a change broke.
UNTOUCHED_W4 = ('patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/store_partial.py', 'patterns/__init__.py',
                'demos/mockups/e3d_requests.cjs', 'demos/mockups/option_sweep.js', 'demos/mockups/synthetic/generate.py')
ALLOWED_CHANGES_W4 = (
    # the served path, the page and the surface
    'demos/mockups/server.py', 'demos/mockups/match_worker.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_parity.py',
    'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/trajectory/app.js',
    'demos/mockups/trajectory/store_request.js', 'demos/mockups/trajectory/index.html', 'demos/mockups/shared/core.js',
    'demos/mockups/shared/limits.js', 'schemas/served-request.schema.json', 'schemas/mockup-server.openapi.json',
    # W4's tool, its request sets and the tools W4 amends
    'tools/w4_measure.py', 'demos/mockups/w4_requests.cjs', 'demos/mockups/w4_rule_requests.cjs', 'demos/mockups/alternatives_sweep.js',
    'tools/d61_measure.py',
    'tools/e0c_measure.py', 'tools/e0d_measure.py', 'tools/check_report_closure.py', 'tools/check_report_provenance.py',
    'tools/check_test_counts.py',
    'demos/mockups/shared/style.css',
    # docs and CI
    'docs/api.md', 'docs/api-changelog.md', 'docs/query-surface.md', 'docs/trajectory-graph-profile.md', 'docs/execution-store.md',
    'docs/design.md', 'docs/architecture.md', 'docs/issues.md', 'docs/README.md', 'docs/status.md', 'docs/roadmap.md',
    'docs/decisions/engine-increment-log.md', 'demos/mockups/README.md', '.github/workflows/mockups-image.yml',
    '.github/workflows/mockups.yml', '.github/workflows/execution-store.yml', '.github/scripts/expected-wheel-files.json',
    # the ledger and the test counts
    'verification/closure-bindings.json', 'verification/test-count-report.json')
# The reports W4 writes or reruns, by exact path: its own rule reports (P7), the five D61 reports (`ruled_w4`), D61's 27
# (`REGENERATED`, group A) and groups C-H (plan 3.1). The three frozen ones (e1d-challenge, e1d-fidelity, d61c-compare) stay
# byte-identical and are not listed.
W4_REPORTS = tuple(f'verification/w4-{k}-report.json' for k in (
    'reference', 'served', 'coverage', 'worlds', 'metamorphic', 'differential', 'unchanged', 'census', 'speed', 'defects', 'regeneration'))
RERUN_W4 = ('verification/d52d-anchor-defects-report.json', 'verification/d52d-anchor-worlds-report.json',
            'verification/d60-stop-grouping-census-report.json', 'verification/e1a-mention-layer-report.json',
            'verification/e1b-extraction-report.json', 'verification/e1b2-extraction-report.json', 'verification/e3a-linker-report.json',
            'verification/execution-store-mimic-demo-report.json', 'verification/execution-store-scaling-report.json')
# Tests may be added or changed where W4 works: `test_*` files directly under these directories (none writes a bound report).
TEST_DIRS_W4 = ('patterns/', 'tools/', 'demos/mockups/')
# Non-vacuity: the engine and the store are among the changed paths.
SERVED_CHANGES_W4 = ('patterns/trajectory_graph.py', 'patterns/execution_store.py')


def is_test_w4(path):
    head, _, name = path.rpartition('/')
    return f'{head}/' in TEST_DIRS_W4 and name.startswith('test_') and name.endswith(('.py', '.cjs'))


def scope_w4_of(paths):
    """G1: no untouched path changed (`patterns/` and the generator by prefix, bar `PATTERNS_W4` and the tests; the named untouched
    files); every other changed path allowed by name, a report by exact path; and, so that the rule is not vacuous, the engine and
    the store among the changed paths."""
    allowed = {*ALLOWED_CHANGES_W4, *PATTERNS_W4, *W4_REPORTS, *RERUN_W4, *REPORTS.values(), *(v[2] for v in REGENERATED.values())}
    untouched = [p for p in paths if p in UNTOUCHED_W4 or (p.startswith(UNTOUCHED_W4_PREFIXES) and p not in PATTERNS_W4
                                                            and not is_test_w4(p))]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w4(p)]
    missing = [p for p in SERVED_CHANGES_W4 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')],
            'served_changes_missing': missing, 'failure_total': len(untouched) + len(stray) + len(missing)}


def scope_w4(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_w4: {why}')
    report = {'profile': 'w4-scope-1.0', 'base': base, **scope_w4_of(changed_paths(base))}
    write(args.output, report)
    return report


def ruled_w4(args, commands=None, profile='w4-d61-compare-1.0'):
    """W4's group B (plan 3.1, R2-2): D61's ruled job again (the same seeds, labels and fixture, with the hosted-budget census pass and
    W4's scope `scope_w4` in place of D61's rule 13), then `compare_d61c` against the reports committed at the merge base, as
    `ruled_c` compares them. Rule 1 runs with W4's amended digest (`result_sha256`). Runs no provenance gate. The comparison (each
    report equal or its differing paths, the rule-1 digest counts and clamps, and the memory-tables check) is written to `--output`,
    not a bound report; `w4_measure.py regenerate` folds it into W4's B2 report under `/d61_reports`, so a miss is recorded there.
    Exits non-zero on any difference or miss. Spends seeds 7701-7760 and the two D61 ruled labels again: the coordinator runs it,
    never the implementer. `profile` names the comparison (W5's `ruled_w5` passes its own); its default keeps W4's."""
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'ruled_w4: {why}')
    committed = committed_reports(base)         # read first: the rerun overwrites the working tree's copies
    MEMORY_TABLES_SEEN.clear()
    table = dict(commands) if commands else {**COMMANDS, 'scope': scope_w4}
    code = ruled(args, commands=table, hosted_budget=True)
    current = {name: json.loads((ROOT / path).read_text(encoding='utf-8')) for name, path in REPORTS.items()}
    report = compare_d61c(committed, current, MEMORY_TABLES_SEEN)
    report['profile'] = profile
    report['base'] = base
    report['ruled_exit_code'] = code
    report['failure_total'] += 1 if code else 0
    write(args.output, report)
    print(json.dumps({'ruled_exit_code': code, 'failure_total': report['failure_total'],
                      'differences': {k: v['differences'][:5] for k, v in report['reports'].items() if v['differences']},
                      'problems': {k: v['problems'] for k, v in report['reports'].items() if v['problems']},
                      'rule_1_d61c': {k: v['problems'] for k, v in report['rule_1_d61c'].items() if v['problems']},
                      'memory_tables_seen': report['memory_tables_seen'],
                      'added_keys': {k: v['added_keys'] for k, v in report['reports'].items()}, 'stops': report['stops']}, indent=1),
          file=sys.stderr)
    return 1 if code or report['failure_total'] else 0


# --- W5: timing from an event's end, and durations. Its scope (G1) and the D61 reports' rerun (group B), on W4's pattern ---------

# G1 (`scope_w5`): what W5 may change from its merge base (W5 plan 3.1, 3.2.1, 10). As W4's: `patterns/` and the generator by
# prefix, with the modules W5 edits and the package's tests named as the exceptions; every other path by name; every report by exact
# path. Here, not in `tools/w5_measure.py`, so that `ruled_w5`'s closure stays inside `ruled_c`'s and the five D61 reports bind no
# new file.
PATTERNS_W5 = ('patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
               'patterns/execution_store.py', 'patterns/execution_store_reference.py', 'patterns/store_conditions.py',
               'patterns/store_conditions_relative.py', 'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py',
               'patterns/store_partial.py', 'patterns/api.py')
# Named as untouched (W5 plan 3.1 and 10), some also inside the prefixes: listed so that the report says which rule a change broke.
# `server.py` and `match_worker.py` would not widen the stale set, but W5 has no need of them; W4's tool and request sets stay as
# committed so that group W reproduces.
UNTOUCHED_W5 = ('patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/__init__.py',
                'demos/mockups/server.py', 'demos/mockups/match_worker.py', 'demos/mockups/synthetic/generate.py',
                'tools/w4_measure.py', 'demos/mockups/w4_requests.cjs', 'demos/mockups/w4_rule_requests.cjs',
                'demos/mockups/alternatives_sweep.js', 'demos/mockups/e3d_requests.cjs', 'demos/mockups/option_sweep.js')
ALLOWED_CHANGES_W5 = (
    # the served path, the page and the surface
    'demos/mockups/store_trajectory.py', 'demos/mockups/store_parity.py', 'demos/mockups/index_hull.py',
    'demos/mockups/index_simplify.py', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
    'demos/mockups/trajectory/index.html', 'demos/mockups/shared/core.js', 'demos/mockups/shared/limits.js',
    'demos/mockups/shared/style.css', 'schemas/served-request.schema.json', 'schemas/mockup-server.openapi.json',
    # W5's tool, its request sets, and the tools W5 amends
    'tools/w5_measure.py', 'demos/mockups/w5_requests.cjs', 'demos/mockups/w5_rule_requests.cjs', 'demos/mockups/endpoint_sweep.js',
    'tools/d61_measure.py', 'tools/e0d_measure.py', 'tools/check_report_closure.py', 'tools/check_report_provenance.py',
    'tools/report_closure.py', 'tools/check_test_counts.py',
    # docs and CI
    'docs/api.md', 'docs/api-changelog.md', 'docs/query-surface.md', 'docs/trajectory-graph-profile.md', 'docs/execution-store.md',
    'docs/design.md', 'docs/architecture.md', 'docs/issues.md', 'docs/README.md', 'docs/status.md', 'docs/roadmap.md',
    'docs/decisions/engine-increment-log.md', 'demos/mockups/README.md', '.github/workflows/mockups-image.yml',
    '.github/workflows/mockups.yml', '.github/workflows/execution-store.yml', '.github/scripts/expected-wheel-files.json',
    # the ledger and the test counts
    'verification/closure-bindings.json', 'verification/test-count-report.json')
# The reports W5 writes or reruns, by exact path: its own rule reports (P6/P7), the five D61 reports (`ruled_w5`, group B), D61's 27
# (`REGENERATED`, group A), W4's groups C-H (`RERUN_W4`) and group W (`RERUN_W5`: W4's seven reproducible reports, w4-unchanged
# included). The four frozen W4 records (w4-speed, -defects, -census, -regeneration) stay byte-identical and are not listed.
W5_REPORTS = tuple(f'verification/w5-{k}-report.json' for k in (
    'reference', 'served', 'pruning', 'coverage', 'worlds', 'metamorphic', 'differential', 'stress', 'unchanged', 'census', 'speed',
    'defects', 'regeneration'))
RERUN_W5 = tuple(f'verification/w4-{k}-report.json' for k in (
    'reference', 'served', 'coverage', 'metamorphic', 'differential', 'worlds', 'unchanged'))
FROZEN_W5 = tuple(f'verification/w4-{k}-report.json' for k in ('speed', 'defects', 'census', 'regeneration'))
SERVED_CHANGES_W5 = SERVED_CHANGES_W4


def scope_w5_of(paths):
    """G1 for W5, as `scope_w4_of`: no untouched path changed (`patterns/` and the generator by prefix, bar `PATTERNS_W5` and the
    tests; the named untouched files); every other changed path allowed by name, a report by exact path (a frozen W4 record is not
    allowed to change); and, so that the rule is not vacuous, the engine and the store among the changed paths."""
    allowed = {*ALLOWED_CHANGES_W5, *PATTERNS_W5, *W5_REPORTS, *RERUN_W5, *RERUN_W4, *REPORTS.values(),
               *(v[2] for v in REGENERATED.values())}
    untouched = [p for p in paths if p in UNTOUCHED_W5 or (p.startswith(UNTOUCHED_W4_PREFIXES) and p not in PATTERNS_W5
                                                            and not is_test_w4(p))]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w4(p)]
    missing = [p for p in SERVED_CHANGES_W5 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')],
            'served_changes_missing': missing, 'failure_total': len(untouched) + len(stray) + len(missing)}


def scope_w5(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_w5: {why}')
    report = {'profile': 'w5-scope-1.0', 'base': base, **scope_w5_of(changed_paths(base))}
    write(args.output, report)
    return report


def ruled_w5(args, commands=None):
    """W5's group B (W5 plan 3.2.1): `ruled_w4` with W5's scope `scope_w5` in place of D61's rule 13 and its own profile. The same
    seeds, labels and fixture as D61 and W4 (spent again: the coordinator runs it, never the implementer); runs no provenance gate;
    the comparison is written to `--output`, outside verification/, for `w5_measure.py regenerate` to fold in."""
    return ruled_w4(args, commands=dict(commands) if commands else {**COMMANDS, 'scope': scope_w5}, profile='w5-d61-compare-1.0')


# --- W6: "no X recorded between A and B". Its scope (G1) and the D61 reports' rerun (group B), on W5's pattern ------------------

# G1 (`scope_w6`): what W6 may change from its merge base (W6 plan v1 3.1, 3.2.1, 10; v2's four checkers that refuse `absent` by
# name). As W5's: `patterns/` and the generator by prefix, with the modules W6 edits and the package's tests named as the exceptions;
# every other path by name; every report by exact path. Here, not in `tools/w6_measure.py`, so that `ruled_w6`'s closure stays inside
# `ruled_c`'s and the five D61 reports bind no new file.
PATTERNS_W6 = ('patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
               'patterns/trajectory_graph_sulo.py', 'patterns/execution_store.py', 'patterns/execution_store_reference.py',
               'patterns/prepared_reference.py', 'patterns/store_conditions.py', 'patterns/store_conditions_relative.py',
               'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py', 'patterns/store_conditions_counts.py',
               'patterns/store_partial.py', 'patterns/api.py',
               # v2 (review S8): the checkers that refuse `absent` by name (no rerun cost: the union stays 61)
               'patterns/count_narrowing_cases.py', 'patterns/verify_mimic_store_ingest.py',
               'patterns/fixtures/trajectory_graph_before_kernel.py')
# Named as untouched (W6 plan v1 3.1 and the brief), some also inside the prefixes: listed so that the report says which rule a change
# broke. W4's and W5's tools and request sets stay as committed so that groups W and V reproduce.
UNTOUCHED_W6 = ('patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/__init__.py',
                'demos/mockups/match_worker.py', 'demos/mockups/synthetic/generate.py',
                'tools/w4_measure.py', 'demos/mockups/w4_requests.cjs', 'demos/mockups/w4_rule_requests.cjs',
                'demos/mockups/alternatives_sweep.js', 'tools/w5_measure.py', 'demos/mockups/w5_requests.cjs',
                'demos/mockups/w5_rule_requests.cjs', 'demos/mockups/endpoint_sweep.js', 'demos/mockups/e3d_requests.cjs',
                'demos/mockups/option_sweep.js')
ALLOWED_CHANGES_W6 = (
    # the served path, the page and the surface
    'demos/mockups/server.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_parity.py', 'demos/mockups/index_hull.py',
    'demos/mockups/index_simplify.py', 'demos/mockups/index_anchor_reference.py', 'demos/mockups/trajectory/app.js',
    'demos/mockups/trajectory/store_request.js', 'demos/mockups/trajectory/index.html', 'demos/mockups/shared/core.js',
    'demos/mockups/shared/limits.js', 'demos/mockups/shared/style.css', 'schemas/served-request.schema.json',
    'schemas/mockup-server.openapi.json',
    # the page's hand-built absence cases, read only by its tests (`test_absence_page.cjs`, `test_engine_parity.cjs`,
    # `test_relation_kinds.cjs`); not named `test_*`, so `is_test_w4` does not cover it (STOP 6 rule review, finding 1)
    'demos/mockups/w6_cases.cjs',
    # W6's tool, its request sets, and the tools W6 amends
    'tools/w6_measure.py', 'demos/mockups/w6_requests.cjs', 'demos/mockups/absence_sweep.js',
    'tools/d61_measure.py', 'tools/check_report_closure.py', 'tools/check_report_provenance.py', 'tools/report_closure.py',
    'tools/check_test_counts.py',
    # docs and CI
    'docs/api.md', 'docs/api-changelog.md', 'docs/query-surface.md', 'docs/trajectory-graph-profile.md', 'docs/execution-store.md',
    'docs/design.md', 'docs/architecture.md', 'docs/issues.md', 'docs/README.md', 'docs/status.md', 'docs/roadmap.md',
    'docs/decisions/engine-increment-log.md', 'demos/mockups/README.md', '.github/workflows/mockups-image.yml',
    '.github/workflows/mockups.yml', '.github/workflows/execution-store.yml', '.github/scripts/expected-wheel-files.json',
    # the ledger and the test counts
    'verification/closure-bindings.json', 'verification/test-count-report.json')
# The reports W6 writes or reruns, by exact path: its own rule reports, the five D61 reports (`ruled_w6`, group B), D61's 27
# (`REGENERATED`, group A), W4's groups C-H (`RERUN_W4`), group W (`RERUN_W5`: W4's seven) and group V (`RERUN_W6`: W5's nine
# reproducible reports, w5-unchanged included). The four frozen W5 records (w5-speed, -defects, -census, -regeneration) and the
# four frozen W4 records stay byte-identical and are not listed.
W6_REPORTS = tuple(f'verification/w6-{k}-report.json' for k in (
    'reference', 'served', 'exclusions', 'worlds', 'metamorphic', 'derived', 'stress', 'unchanged', 'census', 'speed', 'defects',
    'regeneration'))
RERUN_W6 = tuple(f'verification/w5-{k}-report.json' for k in (
    'reference', 'served', 'pruning', 'coverage', 'worlds', 'metamorphic', 'differential', 'stress', 'unchanged'))
FROZEN_W6 = tuple(f'verification/w5-{k}-report.json' for k in ('speed', 'defects', 'census', 'regeneration'))
SERVED_CHANGES_W6 = SERVED_CHANGES_W4


def scope_w6_of(paths):
    """G1 for W6, as `scope_w5_of`: no untouched path changed (`patterns/` and the generator by prefix, bar `PATTERNS_W6` and the
    tests; the named untouched files); every other changed path allowed by name, a report by exact path (a frozen W4 or W5 record is
    not allowed to change); and, so that the rule is not vacuous, the engine and the store among the changed paths."""
    allowed = {*ALLOWED_CHANGES_W6, *PATTERNS_W6, *W6_REPORTS, *RERUN_W6, *RERUN_W5, *RERUN_W4, *REPORTS.values(),
               *(v[2] for v in REGENERATED.values())}
    untouched = [p for p in paths if p in UNTOUCHED_W6 or (p.startswith(UNTOUCHED_W4_PREFIXES) and p not in PATTERNS_W6
                                                            and not is_test_w4(p))]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w4(p)]
    missing = [p for p in SERVED_CHANGES_W6 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')],
            'served_changes_missing': missing, 'failure_total': len(untouched) + len(stray) + len(missing)}


def scope_w6(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_w6: {why}')
    report = {'profile': 'w6-scope-1.0', 'base': base, **scope_w6_of(changed_paths(base))}
    write(args.output, report)
    return report


def ruled_w6(args, commands=None):
    """W6's group B (W6 plan v1 3.2.1): `ruled_w4` with W6's scope `scope_w6` in place of D61's rule 13 and its own profile. The same
    seeds, labels and fixture as D61, W4 and W5 (spent again: the coordinator runs it, never the implementer); runs no provenance
    gate; the comparison is written to `--output`, outside verification/, for `w6_measure.py regenerate` to fold in. Pre-stated (W6
    plan v1 3.2.1): d61-census's `/failure_total` and `/rule_13_scope` differ from the committed values by construction (rule 13 is
    `scope_w6`), which W6's VOLATILE lists."""
    return ruled_w4(args, commands=dict(commands) if commands else {**COMMANDS, 'scope': scope_w6}, profile='w6-d61-compare-1.0')


# --- W17: "X documented absent". Its scope (G) and the D61 reports' rerun (group B), on W6's pattern ------------------------------

# G (`scope_w17`): W17's scope (W17 plan 4.5, 5, 7.1-7.3), the same rule as `w17_measure.scope_of`. The sets are inline, not
# imported from `tools/w17_measure.py`, so that `ruled_w17`'s closure stays inside this file and the five D61 reports bind no new
# file; a test checks them equal to w17_measure's `ALLOWED_W17`, `UNTOUCHED_W17`, `UNTOUCHED_PREFIXES_W17`, `SERVED_CHANGES_W17`
# and `rerun_paths()`. `STALE_UNION_W17` is the one copy of the 69 (w17_measure reads it from here).
ALLOWED_W17 = (
    'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
    'patterns/api.py', 'schemas/served-request.schema.json', 'patterns/store_conditions.py', 'patterns/store_negatives.py',
    'demos/mockups/store_trajectory.py', 'demos/mockups/index_simplify.py', 'demos/mockups/trajectory/app.js',
    'demos/mockups/shared/core.js', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/trajectory/workspace.js',
    'tools/d61_measure.py', 'tools/w17_measure.py', 'demos/mockups/w17_requests.cjs', 'demos/mockups/negatives_parity.py',
    '.github/workflows/mockups.yml', 'docs/query-surface.md', 'docs/trajectory-graph-profile.md', 'docs/execution-store.md',
    'docs/api.md', 'docs/api-changelog.md', 'patterns/test_trajectory_graph.py', 'patterns/test_api.py',
    'demos/mockups/test_relation_kinds.cjs', 'verification/closure-bindings.json',
    # T39 (ledger #105): `ruled_w17` enters the five D61 reports' producer rows; the ship steps W6 took (9ac034d, febf5ee,
    # 8b23c88): route 4's freezes in the gate and its tests, and the log entry. Each binds no report.
    'tools/check_report_closure.py', 'tools/check_report_provenance.py', 'tools/test_report_closure.py',
    'tools/test_report_provenance.py', 'docs/decisions/engine-increment-log.md',
    # the contract-check totals (`tools/check_test_counts.py --write`, CI's contracts job): the engine tests W17 adds
    'docs/status.md', 'verification/test-count-report.json')
UNTOUCHED_W17 = (
    'patterns/execution_store.py', 'patterns/synthetic_ingest.py', 'demos/mockups/store_served.py', 'patterns/store_conditions_gene.py',
    'demos/mockups/match_worker.py', 'demos/mockups/index_hull.py', 'demos/mockups/server.py', 'patterns/__init__.py',
    'patterns/temporal_stn.py', 'patterns/trajectory_times.py',
    'tools/w4_measure.py', 'tools/w5_measure.py', 'tools/w6_measure.py', 'demos/mockups/w4_requests.cjs',
    'demos/mockups/alternatives_sweep.js', 'demos/mockups/w5_requests.cjs', 'demos/mockups/endpoint_sweep.js',
    'demos/mockups/w6_requests.cjs', 'demos/mockups/absence_sweep.js', 'demos/mockups/e3d_requests.cjs',
    'demos/mockups/option_sweep.js', 'patterns/test_api_census.py')
UNTOUCHED_PREFIXES_W17 = ('demos/mockups/synthetic/',)          # the generator
SERVED_CHANGES_W17 = ('patterns/trajectory_graph.py', 'patterns/store_negatives.py', 'demos/mockups/store_trajectory.py')
# The 69 reports W17 stales (plan 7.1, reviewer-confirmed): exactly W6's reruns and W6's own reports. Of them the five frozen
# (7.2) are not rerun and may not change; W17 adds its own eleven.
STALE_UNION_W17 = tuple(sorted({*(v[2] for v in REGENERATED.values()), *REPORTS.values(), *RERUN_W4, *RERUN_W5, *RERUN_W6,
                                *W6_REPORTS}))
FROZEN_W17 = tuple(f'verification/w6-{k}-report.json' for k in ('speed', 'defects', 'census', 'regeneration', 'exclusions'))
W17_REPORTS = tuple(f'verification/w17-{k}-report.json' for k in (
    'reference', 'served', 'coverage', 'worlds', 'metamorphic', 'unresolved', 'census', 'speed', 'defects', 'scope',
    'regeneration'))


def is_test_w17(path):
    """W17's T26: new or edited tests, binding no report (never `test_api_census.py`, T27)."""
    name = path.rsplit('/', 1)[-1]
    return path != 'patterns/test_api_census.py' and (
        (path.startswith('tools/') and name.startswith('test_w17_') and name.endswith('.py'))
        or (path.startswith('demos/mockups/') and name.startswith('test_') and name.endswith(('.cjs', '.py'))))


def scope_w17_of(paths):
    """G for W17, as `w17_measure.scope_of`: no untouched path changed (the named files, the generator by prefix); every other
    changed path allowed by name, a report by exact path (the stale union less the five frozen, and W17's own); and, so that the
    rule is not vacuous, the engine, the sidecar module and the store among the changed paths."""
    frozen = set(FROZEN_W17)
    allowed = {*ALLOWED_W17, *(p for p in STALE_UNION_W17 if p not in frozen), *W17_REPORTS}
    untouched = [p for p in paths if p in UNTOUCHED_W17 or p.startswith(UNTOUCHED_PREFIXES_W17)]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w17(p)]
    missing = [p for p in SERVED_CHANGES_W17 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')], 'served_changes_missing': missing,
            'failure_total': len(untouched) + len(stray) + len(missing)}


def scope_w17(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_w17: {why}')
    report = {'profile': 'w17-scope-1.0', 'base': base, **scope_w17_of(changed_paths(base))}
    write(args.output, report)
    return report


def ruled_w17(args, commands=None):
    """W17's group B (W17 plan 7.3): `ruled_w4` with W17's scope `scope_w17` in place of D61's rule 13 and its own profile. The
    same seeds, labels and fixture as D61, W4, W5 and W6 (spent again: the coordinator runs it, never the implementer); runs no
    provenance gate; the comparison is written to `--output`, outside verification/, for `w17_measure.py regenerate` to fold in.
    Pre-stated (W17 plan 7.4): d61-census's `/failure_total` differs from the committed value (the scope cause), which W17's
    VOLATILE lists."""
    return ruled_w4(args, commands=dict(commands) if commands else {**COMMANDS, 'scope': scope_w17}, profile='w17-d61-compare-1.0')


# --- W18: page time uncertainty. Its scope (G) and the D61 reports' rerun (group B), on W17's pattern ------------------------------

# G (`scope_w18`): W18's scope (W18 plan v2.1 4.5, 5, 7.1-7.3), the same rule as `w18_measure.scope_of`. The sets are inline, not
# imported from `tools/w18_measure.py`, so that `ruled_w18`'s closure stays inside this file and the five D61 reports bind no new
# file; `tools/test_w18_measure.py` checks them equal to w18_measure's (the drift test, inside T26's pattern: plan V12).
# Every file of 4.5 is allowed from the first freeze, W17's ship exceptions (T41, T43) and D-7's image workflow included.
ALLOWED_W18 = (
    # the page, its mirror and fixtures
    'demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/workspace.js',
    'demos/mockups/index_reference.py', 'demos/mockups/test_store_parity.cjs', 'demos/mockups/test_relation_kinds.cjs',
    # the tool, the gates and their tests
    'tools/w18_measure.py', 'demos/mockups/w18_page.cjs', 'tools/d61_measure.py', 'tools/check_report_provenance.py',
    'tools/check_report_closure.py', 'tools/report_closure.py', 'tools/test_report_closure.py', 'tools/test_report_provenance.py',
    'tools/test_e3d_measure.py',
    # CI: the tool's tests (with fetch-depth 0), the page's time tests, and D-7's hosted digest check
    '.github/workflows/execution-store.yml', '.github/workflows/mockups.yml', '.github/workflows/mockups-image.yml',
    # docs
    'docs/decisions/engine-increment-log.md', 'docs/status.md', 'docs/api-changelog.md', 'demos/mockups/README.md',
    'docs/query-surface.md',
    # the D62 ledger (regenerated with the ruled job)
    'verification/closure-bindings.json',
    # plan rows T2 and T5: two page tests W18's behaviour moves, and the D46/D47 tools' re-pointed defect texts (T13)
    'demos/mockups/test_query_surface.cjs', 'demos/mockups/test_workspace_page.cjs', 'demos/mockups/d46_windows.cjs',
    'demos/mockups/d47_page.cjs')
# Section 5: untouched. `patterns/` and `schemas/` whole (W18 edits no engine, store or API file and adds no `patterns/` test), the
# generator by prefix, and the named files.
UNTOUCHED_W18 = (
    'demos/mockups/trajectory/store_request.js', 'demos/mockups/store_trajectory.py', 'demos/mockups/index_hull.py',
    'demos/mockups/index_simplify.py', 'demos/mockups/patient-first/app.js', 'tools/w17_measure.py')
UNTOUCHED_PREFIXES_W18 = ('patterns/', 'schemas/', 'demos/mockups/synthetic/', 'data/local-mimic/')
SERVED_CHANGES_W18 = ('demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js')     # not vacuous: the page changed
# The 67 reports W18 stales (plan 7.1, `bindings-plan.txt`): W17's 69 less the 13 that bind only engine or store files, plus W17's
# own eleven. Of them the four frozen (7.2) are not rerun and may not change; W18 adds its own eleven.
ENGINE_ONLY_W18 = tuple(f'verification/{n}-report.json' for n in (
    'd52d-anchor-defects', 'd52d-anchor-worlds', 'e1a-mention-layer', 'e1b-extraction', 'e1b2-extraction', 'e3a-linker',
    'execution-store-mimic-demo', 'execution-store-scaling', 'w6-census', 'w6-defects', 'w6-exclusions', 'w6-regeneration',
    'w6-speed'))
STALE_UNION_W18 = tuple(sorted({*(p for p in STALE_UNION_W17 if p not in ENGINE_ONLY_W18), *W17_REPORTS}))
FROZEN_W18 = tuple(f'verification/w17-{k}-report.json' for k in ('speed', 'defects', 'regeneration', 'scope'))
W18_REPORTS = tuple(f'verification/w18-{k}-report.json' for k in (
    'readings', 'joins', 'soundness', 'order', 'views', 'unresolved', 'speed', 'parity', 'defects', 'scope', 'regeneration'))


def is_test_w18(path):
    """W18's T26 pattern: new or edited `tools/test_w18_*.py`, `demos/mockups/test_*.cjs` and `demos/mockups/test_*.py`."""
    name = path.rsplit('/', 1)[-1]
    return ((path.startswith('tools/') and name.startswith('test_w18_') and name.endswith('.py'))
            or (path.startswith('demos/mockups/') and path.count('/') == 2 and name.startswith('test_')
                and name.endswith(('.cjs', '.py'))))


def scope_w18_of(paths):
    """G for W18, as `w18_measure.scope_of`: no untouched path changed (the named files; `patterns/`, `schemas/`, the generator
    and the local MIMIC copy by prefix); every other changed path allowed by name, a report by exact path (the stale union less
    the four frozen, and W18's own); and, so that the rule is not vacuous, both page files among the changed paths."""
    frozen = set(FROZEN_W18)
    allowed = {*ALLOWED_W18, *(p for p in STALE_UNION_W18 if p not in frozen), *W18_REPORTS}
    untouched = [p for p in paths if p in UNTOUCHED_W18 or p.startswith(UNTOUCHED_PREFIXES_W18)]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w18(p)]
    missing = [p for p in SERVED_CHANGES_W18 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')], 'served_changes_missing': missing,
            'failure_total': len(untouched) + len(stray) + len(missing)}


def scope_w18(args):
    base, why = merge_base()
    if base is None:
        raise SystemExit(f'scope_w18: {why}')
    report = {'profile': 'w18-scope-1.0', 'base': base, **scope_w18_of(changed_paths(base))}
    write(args.output, report)
    return report


def ruled_w18(args, commands=None):
    """W18's group B (W18 plan 7.3): `ruled_w4` with W18's scope `scope_w18` in place of D61's rule 13 and its own profile. The
    same seeds, labels and fixture as D61, W4, W5, W6 and W17 (spent again: the coordinator runs it, never the implementer); runs
    no provenance gate; the comparison is written to `--output`, outside verification/, for `w18_measure.py regenerate` to fold
    in. Pre-stated (W18 plan 7.4): d61-census's `/failure_total` is expected to be 0 (W18's own scope; T42 found the same for
    `ruled_w17`)."""
    return ruled_w4(args, commands=dict(commands) if commands else {**COMMANDS, 'scope': scope_w18}, profile='w18-d61-compare-1.0')


# --- arms (rules 5, 6, 7 and R4) and rule 8 with R2: the generator's truth, in tools/d61_arms.py -----------------------------

def stops_of(cohorts):
    """D61b: the requests of `cohorts` ((name, served, cases)) asked with `partial: true`, and how many partials stopped, by the
    stop's name. Reported, not a bar: a stop is how a different deadline could change an answer."""
    stopped, asked = Counter(), 0
    for _, served, cases in cohorts:
        for case in cases:
            try:
                answer = served.match(spec_of(case), partial=True)
            except served.module.RequestError:
                continue
            asked += 1
            if answer.get('partial_stopped'):
                stopped[answer['partial_stopped']] += 1
    return {'requests': asked, 'stopped': dict(stopped), 'stopped_total': sum(stopped.values())}


def pool_seeds(declared, extension, counts_of, minimum=30, templates=('sequence', 'tree', 'graph')):
    """The arms' seeds (plan 6.1): every declared seed, then, in order, extension seeds while a stated template has fewer than
    `minimum` pooled non-matching Dravet patients. `counts_of(seed)` is that seed's {template: count}.
    Returns (used, extended, pooled)."""
    pooled, used, extended = Counter(), [], []
    for seed in declared:
        pooled.update(counts_of(seed))
        used.append(seed)
    for seed in extension:
        if not any(pooled[t] < minimum for t in templates):
            break
        pooled.update(counts_of(seed))
        used.append(seed)
        extended.append(seed)
    return used, extended, {t: pooled[t] for t in templates}


def arms(args):
    import d61_arms
    ruled_run = getattr(args, 'ruled', False)
    declared = check_cohorts(cohorts_of(args.cohorts), ruled_run)
    extension = list(getattr(args, 'extension', None) or ())
    check_cohorts(extension, ruled_run)
    with tempfile.TemporaryDirectory(prefix='d61-arms-') as tmp:
        items, closers = [], []

        def counts_of(name):
            more, cohorts = d61_arms.load_items([name], node_of(args), args.set, tmp, args.requests)
            items.extend(more)
            closers.append(cohorts)
            return d61_arms.dravet_nonmatches(more[0])
        try:
            used, extended, pooled = pool_seeds(declared, extension, counts_of, d61_arms.MINIMUM_DRAVET)
            rules = {'rule_5_soundness_against_T': d61_arms.arms_of(items, tmp, enforce_floor=ruled_run),
                     'rule_6_and_R4_truth_links': d61_arms.truth_links(items),
                     'rule_7_usefulness': d61_arms.usefulness(items)}
            stops = stops_of([(i.name, i.served, i.cases) for i in items])
        finally:
            for c in closers:
                c.close()
    report = {'profile': PROFILES['arms'], 'cohorts': [str(n) for n in used],
              'seeds': {'declared': [str(n) for n in declared], 'extension': [str(n) for n in extension], 'extended': [str(n) for n in extended],
                        'used': [str(n) for n in used], 'dravet_nonmatches_pooled': pooled,
                        'minimum': d61_arms.MINIMUM_DRAVET}, **rules,
              'partial_stops': stops,       # D61b: any stop in a rerun is reported, so that a difference can be attributed
              'failure_total': sum(r.get('failure_total', 0) for r in rules.values()),
              'vacuous': any(r.get('vacuous') for r in rules.values())}
    write(output_for(args, 'arms'), bind(report, 'arms'))
    return report


# --- command line ------------------------------------------------------------------------------------------------------

def exit_code(report):
    """Non-zero when a rule failed or the fixture was vacuous: a miss is a record, never silent."""
    return 1 if report.get('failure_total') or report.get('vacuous') else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '_digests':
        return _digests(argv[1], argv[2])
    if argv and argv[0] == '_speed':
        return _speed(argv[1], argv[2])
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)

    def common(c, cohorts=True):
        c.add_argument('--output')
        c.add_argument('--node')
        c.add_argument('--ruled', action='store_true')
        if cohorts:
            c.add_argument('--cohorts', required=True, help='for example page,4601,5201-5203')
            c.add_argument('--set', default='census', help='the page cohort\'s request set (census or templates)')
            c.add_argument('--requests', help='a saved e3d_requests.cjs output for the page cohort')

    for name in ('census', 'structure', 'step_counts', 'unchanged', 'latency', 'budget', 'defects', 'arms'):
        c = sub.add_parser(name)
        common(c)
        if name == 'census':
            c.add_argument('--with-u', dest='with_u', action='store_true', help='add rule 8 and R2 (the truth-complete judge U)')
        if name == 'unchanged':
            c.add_argument('--base', help='a checkout of the merge base (a git worktree) to compare the answers against')
            c.add_argument('--budget', type=int, help='D61c: clamp every request\'s search budget to this (both sides), e.g. 1000')
        if name == 'latency':
            c.add_argument('--repeats', type=int, default=8)
        if name == 'defects':
            c.add_argument('--label', default='d61-defects-dev')
            c.add_argument('--cases', type=int, default=CASE_FLOOR)
            c.add_argument('--only', help='a comma-separated subset of the planted defects')
            c.add_argument('--snapshot', help='the coupled-case fixture\'s store, for found_only_lattice')
    c = sub.add_parser('worlds')
    common(c, cohorts=False)
    c.add_argument('--label', default='d61-dev')
    c.add_argument('--cases', type=int, default=12000)
    c = sub.add_parser('coupled')
    common(c, cohorts=False)
    c.add_argument('--snapshot', help='a built fixture store (skips the build)')
    c = sub.add_parser('scope')
    common(c, cohorts=False)
    c = sub.add_parser('regenerate')
    common(c, cohorts=False)
    c.add_argument('--only', help='a comma-separated subset of the reports')
    c = sub.add_parser('ruled')
    common(c, cohorts=False)
    c = sub.add_parser('ruled_b')
    common(c, cohorts=False)
    c = sub.add_parser('scope_b')
    common(c, cohorts=False)
    for name in ('ruled_c', 'scope_c', 'speed_c', 'rule_5_after', 'ruled_w4', 'scope_w4', 'ruled_w5', 'scope_w5', 'ruled_w6', 'scope_w6',
                 'ruled_w17', 'scope_w17', 'ruled_w18', 'scope_w18'):
        c = sub.add_parser(name)
        common(c, cohorts=False)
    args = p.parse_args(argv)
    if args.command in ('ruled', 'ruled_b', 'ruled_c', 'ruled_w4', 'ruled_w5', 'ruled_w6', 'ruled_w17', 'ruled_w18'):
        if not args.ruled:
            raise SystemExit(f'{args.command}: pass --ruled (it spends the ruled seeds and labels, once)')
        if args.command in ('ruled_w4', 'ruled_w5', 'ruled_w6', 'ruled_w17', 'ruled_w18') and (not args.output or Path(args.output).resolve().is_relative_to(ROOT / 'verification')):
            raise SystemExit(f'{args.command}: pass --output FILE, outside verification/ (the comparison the B2 report folds in)')
    elif args.command == 'census':
        if not args.ruled and not args.output:
            raise SystemExit('census: pass --output FILE (development) or --ruled')
        args.output = output_for(args, 'census')
    elif args.command in ('arms', 'worlds', 'defects', 'latency') and (args.ruled or args.output):
        args.output = output_for(args, args.command)
    elif args.command == 'speed_c' and not args.output:
        raise SystemExit('speed_c: pass --output FILE (and --ruled to write under verification/)')
    elif not args.output:
        raise SystemExit(f'{args.command}: pass --output FILE')
    if args.command == 'regenerate' and not args.output:
        raise SystemExit('regenerate: pass --output FILE')
    result = COMMANDS[args.command](args)
    if isinstance(result, int):
        return result
    summary = {k: v for k, v in result.items() if k not in ('examples', 'k_by_template', 'by_full_status', 'statuses', 'split', 'coupled')}
    print(json.dumps(summary, indent=1)[:4000], file=sys.stderr)
    # a rule that fails, or a fixture that is vacuous, is a non-zero exit (a miss is a record, never silent)
    return exit_code(result)


COMMANDS = {'census': census, 'structure': structure, 'step_counts': step_counts, 'unchanged': unchanged, 'coupled': coupled,
            'worlds': worlds, 'defects': defects, 'latency': latency, 'arms': arms, 'budget': budget, 'scope': scope,
            'regenerate': regenerate, 'ruled': ruled, 'scope_b': scope_b, 'ruled_b': ruled_b, 'scope_c': scope_c, 'ruled_c': ruled_c,
            'speed_c': speed_c, 'rule_5_after': rule_5_after, 'scope_w4': scope_w4, 'ruled_w4': ruled_w4,
            'scope_w5': scope_w5, 'ruled_w5': ruled_w5, 'scope_w6': scope_w6, 'ruled_w6': ruled_w6,
            'scope_w17': scope_w17, 'ruled_w17': ruled_w17, 'scope_w18': scope_w18, 'ruled_w18': ruled_w18}


if __name__ == '__main__':
    sys.exit(main())
