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
           'anchor': anchors, 'largest': None, 'relations': {}}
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


def check_structure(spec, main, served, ask, carry_undecided=True):
    """Rule 4 for one request: the served partial against the evaluator's. `main` is the answer without the flag, `served` the
    answer with it, `ask(keep)` the evaluator's own sub-request answer {patient id: result} for the counted steps `keep`
    (`frozenset()` for the fixed steps alone), over every patient. Returns (failures, examined): failures are
    (check, patient, detail) triples. It checks every field of every examined patient's partial."""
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
    cats, subs = {}, {}
    for size in range(1, n):
        for combo in combinations(steps, size):
            s = frozenset(combo)
            subs[s] = ask(s)
    fixed = bool(hidden or anchors)
    period = {pid: category(r) for pid, r in ask(frozenset()).items()} if fixed else {}
    for pid in examined:
        if pid not in got:
            continue
        p = got[pid]
        cats = {s: category(subs[s][pid]) for s in subs}
        cats[frozenset(steps)] = full_category(results[pid])
        exp = expected_partial(spec, results[pid], cats, period.get(pid) if fixed else None, steps, anchors,
                               lambda s, pid=pid: subs[s][pid], carry_undecided, stopped_all)
        mine = {'n': p['n'], 'k': p['k'], 'class': p['class'], 'steps': p['steps'], 'not_comparable': p['not_comparable'],
                'complete': p['complete'], 'anchor': p['anchor'], 'relations': p['relations']}
        # a stopped patient's detail may differ from an exhaustive reading; the checks below keep what a stop cannot change
        if p['stopped']:
            if p['class'] == 'nothing' and 'not_asked' in p['steps'].values():
                fails.append(('a not_asked step is never nothing', pid, str(p['steps'])))
            continue
        if 'not_asked' in p['steps'].values():
            fails.append(('not_asked only in stopped partials', pid, str(p['steps'])))
        for field in ('n', 'k', 'class', 'steps', 'not_comparable', 'complete', 'anchor', 'relations'):
            if mine[field] != exp[field]:
                fails.append((field, pid, f'served {mine[field]!r}, evaluator {exp[field]!r}'))
        if fixed:
            if p.get('period') != exp['period']:
                fails.append(('period', pid, f"served {p.get('period')!r}, evaluator {exp['period']!r}"))
        elif 'period' in p:
            fails.append(('period', pid, 'present without fixed steps'))
        want, have = exp['largest'], p['largest']
        if (want is None) != (have is None) or (want is not None and (
                want['steps'] != have['steps'] or want['certainty'] != have['certainty'] or want['binding'] != have['binding'])):
            fails.append(('largest', pid, f"served {None if have is None else (have['steps'], have['certainty'])}, "
                                          f"evaluator {None if want is None else (want['steps'], want['certainty'])}"))
        if results[pid]['status'] == 'none' and p['k'] >= n:
            fails.append(('k < n under every none', pid, str(p['k'])))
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
            if p['complete']:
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
    refused, answered, with_examined, stopped = Counter(), 0, 0, Counter()
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            try:
                answer = served.match(spec, partial=with_partial)
            except served.module.RequestError as error:
                refused[refusal(error)] += 1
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
            'refused': dict(refused), 'answered_with_an_examined_patient': with_examined, 'stopped_requests': dict(stopped),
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
    report['profile'] = PROFILES['census']
    write(output_for(args, 'census'), report)
    return report


# --- structure (rule 4) ------------------------------------------------------------------------------------------------

def structure_of(cohorts):
    fails, examined, requests, refused = Counter(), 0, 0, Counter()
    examples = []
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            try:
                main = served.match(spec)
                part = served.match(spec, partial=True)
                found, count = check_structure(spec, main, part, served.asker(spec))
            except served.module.RequestError as error:
                refused[refusal(error)] += 1
                continue
            requests += 1
            examined += count
            for check, pid, detail in found:
                fails[check] += 1
                if len(examples) < 20:
                    examples.append([name, case['name'], pid, check, detail])
    return {'cohorts': [c[0] for c in cohorts], 'requests': requests, 'refused': dict(refused), 'examined_patient_results': examined,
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

def check_step_counts(spec, main, served, ask):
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
    if not steps:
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
    if served.get('step_counts_complete') != (undecided_total == 0 and 'partial_stopped' not in served):
        fails.append(('step_counts_complete', None, f"served {served.get('step_counts_complete')}, undecided {undecided_total}"))
    return fails, len(steps), allowed, per


def step_counts_of(cohorts):
    fails, steps, allowed, requests, refused = Counter(), 0, 0, 0, Counter()
    examples, coupled = [], {}
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            try:
                main = served.match(spec)
                part = served.match(spec, partial=True)
                found, count, tolerated, per = check_step_counts(spec, main, part, served.asker(spec))
            except served.module.RequestError as error:
                refused[refusal(error)] += 1
                continue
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


def result_sha256(answer):
    """The digest of what an answer holds that must not move: results, counts, context_id and the index block."""
    body = {'results': answer['results'], 'counts': answer['counts'], 'context_id': answer['context_id'], 'index': answer.get('index')}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def check_unchanged(spec, plain, flagged, base_sha=None):
    """Rule 1 for one request: the flagged answer minus the partial's fields against the plain answer (`result_sha256`), the
    plain answer against the merge base's digest when given, and `partial` on exactly the none and not_comparable results
    with a window in a request of at least two counted steps. Returns failures as (check, detail)."""
    fails = []
    if result_sha256(strip_partial(flagged)) != result_sha256(plain):
        fails.append(('the answer with the flag, minus the partial, differs from the answer without it', ''))
    stripped, original = strip_partial(flagged), {k: v for k, v in plain.items() if k != 'elapsed_ms'}
    if {k: v for k, v in stripped.items() if k != 'elapsed_ms'} != original:
        fails.append(('a field other than the result digest differs with the flag', ''))
    if base_sha is not None and result_sha256(plain) != base_sha:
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


def unchanged_of(cohorts, base=None):
    fails, requests, refused, compared = Counter(), 0, Counter(), 0
    examples = []
    for name, served, cases in cohorts:
        for case in cases:
            spec = spec_of(case)
            try:
                plain = served.match(spec)
                flagged = served.match(spec, partial=True)
            except served.module.RequestError as error:
                refused[refusal(error)] += 1
                if base is not None and base.get(f"{name}|{case['name']}") != {'refused': refusal(error)}:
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
                    sha = result_sha256(plain)
            for check, detail in check_unchanged(spec, plain, flagged, sha):
                fails[check] += 1
                if len(examples) < 20:
                    examples.append([name, case['name'], check, detail])
    return {'cohorts': [c[0] for c in cohorts], 'requests': requests, 'refused': dict(refused),
            'compared_with_the_merge_base': compared, 'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples}


def base_digests(code_root, cases_by_cohort, cohort_paths):
    """{`cohort|case name`: {'sha': ...} or {'refused': code}}: the answers (without the flag) of the code at `code_root`, in a
    subprocess that imports `store_trajectory` from there."""
    with tempfile.TemporaryDirectory(prefix='d61-base-') as tmp:
        inp = Path(tmp) / 'in.json'
        inp.write_text(json.dumps({'cases': cases_by_cohort, 'cohorts': cohort_paths, 'root': str(code_root), 'tmp': tmp}))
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
    answers = {}
    for name, path in data['cohorts'].items():
        store = store_trajectory.TrajectoryStore(cohort=path, root=Path(data['tmp']) / f'root-{name}').start()
        assert store.status().get('available'), store.status()
        for case in data['cases'][name]:
            try:
                answers[f"{name}|{case['name']}"] = {'sha': result_sha256(store.match(spec_of(case)))}
            except store_trajectory.RequestError as error:
                answers[f"{name}|{case['name']}"] = {'refused': refusal(error)}
        store.close()
    Path(out).write_text(json.dumps(answers))


def unchanged(args):
    names = check_cohorts(cohorts_of(args.cohorts), getattr(args, 'ruled', False))
    with tempfile.TemporaryDirectory(prefix='d61-unchanged-') as tmp:
        cohorts = Cohorts(names, node_of(args), args.set, tmp, args.requests)
        try:
            base = None
            if args.base:
                paths = {name: str(served.store.cohort_path) for name, served, _ in cohorts.items}
                base = base_digests(Path(args.base), {name: cases for name, _, cases in cohorts.items}, paths)
            report = unchanged_of(cohorts.items, base)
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
    report['vacuous'] = all(r['vacuous'] for r in report['requests'].values())
    report['failure_total'] = sum(r['structure_failures'] + r['step_count_failures'] for r in report['requests'].values())
    write(args.output, report)
    return report


# --- command line ------------------------------------------------------------------------------------------------------

def exit_code(report):
    """Non-zero when a rule failed or the fixture was vacuous: a miss is a record, never silent."""
    return 1 if report.get('failure_total') or report.get('vacuous') else 0


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] == '_digests':
        return _digests(argv[1], argv[2])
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

    for name in ('census', 'structure', 'step_counts', 'unchanged'):
        c = sub.add_parser(name)
        common(c)
        if name == 'unchanged':
            c.add_argument('--base', help='a checkout of the merge base (a git worktree) to compare the answers against')
    c = sub.add_parser('coupled')
    common(c, cohorts=False)
    c.add_argument('--snapshot', help='a built fixture store (skips the build)')
    args = p.parse_args(argv)
    if args.command in ('census',) and not args.ruled and not args.output:
        raise SystemExit('census: pass --output FILE (development) or --ruled')
    if args.command in ('structure', 'step_counts', 'unchanged', 'coupled') and not args.output:
        raise SystemExit(f'{args.command}: pass --output FILE')
    if args.command == 'census':
        args.output = output_for(args, 'census')
    result = {'census': census, 'structure': structure, 'step_counts': step_counts, 'unchanged': unchanged, 'coupled': coupled}[args.command](args)
    summary = {k: v for k, v in result.items() if k not in ('examples', 'k_by_template', 'by_full_status', 'statuses', 'split', 'coupled')}
    print(json.dumps(summary, indent=1)[:4000], file=sys.stderr)
    # a rule that fails, or a fixture that is vacuous, is a non-zero exit (a miss is a record, never silent)
    return exit_code(result)


if __name__ == '__main__':
    sys.exit(main())
