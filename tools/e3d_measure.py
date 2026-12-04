#!/usr/bin/env python3
"""E3d's measurement: `linked_v1` as the way the served store times letter mentions (decision log, E3d).

    python tools/e3d_measure.py arms     [--seeds 7101-7130] [--extend 7131-7160|none] [--output FILE] [--node NODE]   # rules 1, 4
    python tools/e3d_measure.py census   [--output FILE] [--node NODE]                                                # rule 3
    python tools/e3d_measure.py fidelity [--output FILE] [--node NODE]                                                # rule 5
    python tools/e3d_measure.py worlds   [--cases 20000] [--seed e3d-rule] [--output FILE]                            # rule 2
    python tools/e3d_measure.py defects  [--cases 24000] [--seed e3d-defects-rule] [--output FILE]                    # rule 2
    python tools/e3d_measure.py latency  [--pairs 20] [--runs 5] [--output FILE] [--node NODE]                        # rules 6, 7
    python tools/e3d_measure.py ruled    [--node NODE]                  # every command above, to each one's default report
    python tools/e3d_measure.py same A.json B.json                      # two reports' results are byte-identical (rule 8)
    python tools/e3d_measure.py structure [--base REF]                  # rule 10; default base: git merge-base HEAD origin/main

The served store (`store_trajectory.TrajectoryStore`) is built by `store_served.build(cohort, root, STORE_LINK)`. Two arms:
**P**, `link=None` (`store_parity.build`: the store served before E3d, E3b's and E5a's G), and **K**, `link='linked_v1'` (the
store served now: E3b's and E5a's GK, with the rule named by a manifest label). **T** is E0b's oracle (each mention at its truth
event's day), the reference of rule 1; the counterfactual GTK (gold layer, `normalised_v1`, `linked_v1`) is reported for
continuity with E5a and no rule depends on it. Every case goes through `e5_measure.match_case`, the server's own narrowing,
simplification and matching, with the requests of `demos/mockups/e3d_requests.cjs` (the page's, anchored).

This tool reads the generator's truth only through E0b's oracle for T, and only to judge: the served store (arms P and K) never
sees it. It imports `e0_measure`, `e1_measure`, `e3_measure`, `e5_measure` and `d52_measure` and edits none of them, so no report
that binds them goes stale. It does not import the linker: only `store_served.py` does. Synthetic data only; the reports hold
counts and identifiers of generated cohorts, never a patient's record.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import d52_measure as d52  # noqa: E402
import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_measure as e3  # noqa: E402
import e5_measure as e5  # noqa: E402
from patterns import execution_store as es  # noqa: E402
import store_parity  # noqa: E402
import store_served  # noqa: E402

PROFILES = {'arms': 'e3d-arms-1.0', 'census': 'e3d-census-1.0', 'fidelity': 'e3d-fidelity-1.0', 'worlds': 'e3d-worlds-1.0',
            'defects': 'e3d-defects-1.0', 'latency': 'e3d-latency-1.0'}
REPORTS = {'arms': 'verification/e3d-arms-report.json', 'census': 'verification/e3d-census-report.json',
           'fidelity': 'verification/e3d-fidelity-report.json', 'worlds': 'verification/e3d-worlds-report.json',
           'defects': 'verification/e3d-defects-report.json', 'latency': 'verification/e3d-latency-verdict.json'}
# E3d's ruled usefulness seeds: 7101-7130, extended in order through 7160 while a stated template has fewer than 30 candidates
# pooled (E3b's and E5a's precedent). Development (spent, may be probed): the page's cohort, 4601 and 5201-5203.
ARM_SEEDS = tuple(range(7101, 7131))
ARM_EXTEND = tuple(range(7131, 7161))
DEV_SEEDS = '4601,5201-5203'
REQUESTS = 'demos/mockups/e3d_requests.cjs'
SERVED = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'
MINUTE = e0.MINUTE
STATED, CODED = e0.STATED, e0.CODED
SEQUENCE, TREE = STATED[0], STATED[1]
DEFECT_CASES = 24000   # rule 2: cases per planted defect (12,000 left exist_with_lower_bound at ~6% chance of no failure)
LIFT = 10                      # rule 4a: K's exact in Sequence + Tree at least P's + 10 (a quarter of E5a's GK lift of 36 on 30 cohorts)
BUILD_RATIO, BUILD_ADDED_S, PREFILL_RATIO, LINK_SHARE = 1.30, 0.5, 1.30, 0.20   # rule 6
MATCH_RATIO, MATCH_SECONDS = 1.25, 1.0                                          # rule 7
CLASSES = ('more_decided', 'newly_excluded', 'window_only', 'binding_only', 'store_refusal_same_code', 'non_monotone')
D34_FREE = ('patterns/build_record.py',)
# Every file the reports depend on binds them: E5a's artifact set (E3b's, the translator, the narrowing, the parity builder, the
# linker and its section patterns, the generator), the served builder and the trajectory store, the request writer, the page
# files the requests read, the worlds harness and the server's limits.
ARTIFACTS = tuple(sorted(set(e5.ARTIFACTS) | set(d52.artifacts()) | {
    'tools/e3d_measure.py', REQUESTS, 'demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py',
    'demos/mockups/option_sweep.js', 'demos/mockups/trajectory/app.js', 'demos/mockups/shared/core.js',
    'demos/mockups/server.py', 'demos/mockups/store_query.py', 'demos/mockups/match_worker.py'}))
# From the merge base with origin/main, this branch may change only these paths: every output path a command above names (the
# E1d D48b lesson), the importer checks of earlier increments (logic changes, bound by no report) and the files the plan lists.
ALLOWED_CHANGES = ('demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/test_store_served.py',
                   'demos/mockups/test_store_trajectory.py', REQUESTS, 'tools/e3d_measure.py', 'tools/test_e3d_measure.py',
                   # importer checks and import allow-lists of earlier increments (bound by no report)
                   'tools/test_e1_measure.py',
                   'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py',
                   'tools/test_e5_measure.py', 'tools/test_e1d_evaluate.py',
                   # E5a's two reports go to HISTORICAL (coordinator's decision (a))
                   'tools/check_report_provenance.py',
                   '.github/workflows/execution-store.yml', 'docs/decisions/engine-increment-log.md',
                   'demos/mockups/README.md', 'README.md') + tuple(REPORTS.values())


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


result_digest = em1.result_digest
write = e0.write


def seeds_of(text):
    return em1.seeds_of(text)


def requests_of(cohort_path, node, which='templates', root=ROOT / 'demos/mockups'):
    """The page's requests (`e3d_requests.cjs --set templates|census`), as `{cases, refusals}`."""
    script = root / 'e3d_requests.cjs'
    return json.loads(subprocess.run([node, str(script), '--cohort', str(cohort_path), '--set', which], check=True, cwd=ROOT,
                                     capture_output=True, text=True).stdout)


def mention_starts(snapshot):
    """{(patient, event id): (lo, hi)} of every mention event of a snapshot, from its own rows."""
    with es.open_store(snapshot) as store:
        return {(pid, eid): (lo, hi) for pid, eid, lo, hi in store.query(
            "SELECT p.patient_id, e.event_id, e.start_lo, e.start_hi FROM events e JOIN patients p USING (patient_idx) "
            "WHERE e.kind = 'mention'")}


def all_starts(snapshot):
    with es.open_store(snapshot) as store:
        return {(pid, eid): (lo, hi) for pid, eid, lo, hi in store.query(
            'SELECT p.patient_id, e.event_id, e.start_lo, e.start_hi FROM events e JOIN patients p USING (patient_idx)')}


# Rule 1b: mention by mention.

def mention_levels(p, k, t, gt):
    """Counts of how each mention's start sits across the arms: T's against K's (`e3.relation`; a `disjoint` is a soundness
    miss, except where the oracle refused and kept GT's range, counted apart as `oracle_refused_kept`, E3b's rule 2), K's inside
    P's (linking only narrows). Returns (counts, violations)."""
    out, violations = Counter(), []
    for key, tstart in sorted(t.items()):
        out['mentions'] += 1
        rel = e3.relation(tstart, k[key])
        if rel == 'disjoint' and tstart == gt[key]:
            out['oracle_refused_kept'] += 1
        else:
            out[f'K_{rel}'] += 1
            if rel == 'disjoint':
                violations.append({'patient_id': key[0], 'event_id': key[1], 'miss': 'T does not meet K'})
        if not e3.inside(k[key], p[key]):
            out['K_outside_P'] += 1
            violations.append({'patient_id': key[0], 'event_id': key[1], 'miss': 'K outside P'})
    out['narrowed_by_linking'] = sum(k[key] != p[key] for key in p)
    return dict(out), violations


# Arms.

def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = requests_of(cohort_path, node)
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(em1.plan_seed(seed)), 'arms': {}, 'snapshots': {},
           'oracle_refusals': {}, 'link_counts': {}, 'anchor_modes': {c['name']: c['anchor_mode'] for c in asked['cases']}}
    snapshots, bound = {}, {'K': {}, 'T': {}}
    snapshots['P'] = store_served.build(cohort, Path(tmp) / f'store-{seed}-P', None)
    snapshots['K'] = store_served.build(cohort, Path(tmp) / f'store-{seed}-K', 'linked_v1', out['link_counts'])
    snapshots['GT'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-GT', 'GT')
    snapshots['T'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-T', 'T', out['oracle_refusals'])
    gold = em1.gl.gold_layer(cohort)
    patients, provenance, counts = e3.linked_patients(cohort, gold, e3.NORM)   # reported: GTK, as E5a ran it
    snapshots['GTK'] = e3.build_from(cohort, Path(tmp) / f'store-{seed}-GTK', patients, provenance)
    for arm in ('P', 'K', 'T', 'GTK'):
        out['snapshots'][arm] = Path(snapshots[arm]).name
        out['arms'][arm] = e5.match_arm(snapshots[arm], cohort, asked['cases'], bound.get(arm))
    out['containment'], out['containment_violations'] = mention_levels(
        mention_starts(snapshots['P']), mention_starts(snapshots['K']), mention_starts(snapshots['T']), mention_starts(snapshots['GT']))
    out['misses'] = misses_of(cohort, gold, asked['cases'], out['arms'], bound)
    out['cohort_sha256'] = hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    return out


def misses_of(cohort, gold, cases, arms_run, bound):
    """{case: {patient: world class}} of K's results that T does not bear out, classified as E3b's world classification does
    (`e1_measure.classify_result` over the gold notes the served store's mentions come from)."""
    ancestors = e3.si.ancestor_closure(cohort['concepts'])
    truth = {p['patient_id']: p['truth']['events'] for p in cohort['patients']}
    notes = {(e['patient_id'], e['record_id']): e['annotations'] for e in gold['notes']}
    out = {}
    for case in cases:
        name = case['name']
        if name not in STATED:
            continue
        mine, theirs = arms_run['K'][name]['results'], arms_run['T'][name]['results']
        out[name] = {pid: em1.classify_result(pid, truth[pid], ancestors, e0.claim_type(r), bound['K'][name].get(pid, {}),
                                              theirs[pid]['status'], notes, notes, r['status'])
                     for pid, r in mine.items() if em1.unconfirmed(r, theirs[pid])}
    return out


def tally(runs, name, arm):
    """The owner's counting rule (`e0.tally`) plus the complete `none` among the candidates."""
    t = e0.tally(runs, name, arm)
    t.pop('seconds')
    none = sum(e0.decided(run['arms'][arm][name]['results'][pid]) == ('none',) for run in runs.values()
               for pid in run['arms'][arm][name]['with_candidate'])
    return {k: t[k] for k in ('candidates', 'unresolved', 'exact', 'statuses')} | {'complete_none': none}


def gap(runs, name):
    """T's `exact` that K does not reach, among K's candidates, by the status pair (descriptive)."""
    pairs, reached, t_exact = Counter(), 0, 0
    for run in runs.values():
        t, k = run['arms']['T'][name]['results'], run['arms']['K'][name]['results']
        for pid in run['arms']['K'][name]['with_candidate']:
            if t[pid]['status'] == 'exact':
                t_exact += 1
                if k[pid]['status'] == 'exact':
                    reached += 1
                else:
                    pairs[f"T exact, K {e0.status_of(k[pid])}"] += 1
    return {'T_exact_among_K_candidates': t_exact, 'reached_by_K': reached, 'not_reached': dict(sorted(pairs.items()))}


def build_arms_report(runs, declared, extension, used):
    names = STATED + CODED
    arms = ('P', 'K', 'T', 'GTK')
    usefulness = {n: {a: tally(runs, n, a) for a in arms} for n in names}
    gaps = {n: gap(runs, n) for n in STATED}
    pooled = lambda arm, ns: sum(usefulness[n][arm]['exact'] for n in ns)  # noqa: E731
    # Rule 1: soundness against T.
    not_borne, claims, worlds, examples = 0, Counter(), Counter(), []
    for seed, run in runs.items():
        for n in STATED:
            for pid, r in run['arms']['K'][n]['results'].items():
                kind = e0.claim_type(r)
                if kind:
                    claims[kind] += 1
                if em1.unconfirmed(r, run['arms']['T'][n]['results'][pid]):
                    not_borne += 1
                    worlds[run['misses'][n][pid]] += 1
                    if len(examples) < 8:
                        examples.append({'seed': str(seed), 'case': n, 'patient_id': pid, 'K': r,
                                         'T': run['arms']['T'][n]['results'][pid], 'world': run['misses'][n][pid]})
    levels = Counter()
    for run in runs.values():
        levels.update(run['containment'])
    violations = sum(len(r['containment_violations']) for r in runs.values())
    sound = {'K_results_not_borne_out_by_T': not_borne, 'claims_checked': dict(sorted(claims.items())),
             'against_the_world': dict(sorted(worlds.items())), 'mentions': dict(sorted(levels.items())),
             'mention_level_violations': violations,
             'met': not_borne == 0 and sum(claims.values()) > 0 and violations == 0 and levels.get('mentions', 0) > 0}
    # Rule 4: usefulness in the anchored form.
    lift = pooled('K', (SEQUENCE, TREE)) - pooled('P', (SEQUENCE, TREE))
    per_template = {n: {'K_exact_at_least_P': usefulness[n]['K']['exact'] >= usefulness[n]['P']['exact'],
                        'K_complete_none_at_least_P': usefulness[n]['K']['complete_none'] >= usefulness[n]['P']['complete_none']}
                    for n in STATED}
    cohorts = {str(s): {'stated_candidates': sum(len(r['arms']['K'][n]['with_candidate']) for n in STATED),
                        'timed_links': r['link_counts'].get('timed_medication', 0) + r['link_counts'].get('timed_diagnosis', 0)}
               for s, r in runs.items()}
    coded_same = {n: all(r['arms']['K'][n]['digest'] == r['arms']['P'][n]['digest']
                         and r['arms']['K'][n]['with_candidate'] == r['arms']['P'][n]['with_candidate'] for r in runs.values())
                  for n in CODED}
    refused_ok = all(r['refusals'] == e0.EXPECTED_REFUSALS for r in runs.values())
    unanchored = {str(s): [n for n in STATED if r['anchor_modes'].get(n) != 'index'] for s, r in runs.items()}
    unanchored = {s: v for s, v in unanchored.items() if v}
    useful = {'exact_lift_sequence_plus_tree': lift, 'bar': f'K exact >= P exact + {LIFT}', 'per_template': per_template,
              'cohorts': cohorts, 'coded_only_identical': coded_same, 'refusals_as_expected': refused_ok,
              'stated_not_sent_with_index': unanchored,
              'met': lift >= LIFT and all(all(v.values()) for v in per_template.values())
              and all(c['stated_candidates'] > 0 and c['timed_links'] > 0 for c in cohorts.values())
              and all(coded_same.values()) and refused_ok and not unanchored}
    share = {n: (usefulness[n]['K']['exact'] / usefulness[n]['T']['exact'] if usefulness[n]['T']['exact'] else None)
             for n in (SEQUENCE, TREE)}
    for run in runs.values():  # the per-patient results served the figures above; the report keeps the digests
        for arm in arms:
            for n in names:
                for key in ('results', 'with_candidate', 'seconds'):
                    run['arms'][arm][n].pop(key)
    report = {
        'profile': PROFILES['arms'], 'declared_seeds': list(declared), 'extension_seeds': list(extension), 'seeds_used': list(used),
        'ruled': {'rule_1_sound_against_T': sound, 'rule_4_usefulness_anchored': useful},
        'reported': {'usefulness': usefulness, 'gap_T_exact_K_not': gaps,
                     'share_of_T_exact_reached_by_K': share,
                     'link_counts': dict(sorted(sum((Counter(r['link_counts']) for r in runs.values()), Counter()).items())),
                     'oracle_refusals': dict(sorted(sum((Counter(r['oracle_refusals']) for r in runs.values()), Counter()).items())),
                     'misses_examples': examples,
                     'GTK_is_reported_only': 'continuity with E5a (gold layer, normalised_v1, linked_v1); no rule depends on it'},
        'per_seed': {str(s): {k: r[k] for k in ('cohort_sha256', 'snapshots', 'link_counts', 'containment', 'arms', 'anchor_modes')}
                     for s, r in runs.items()},
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(v['met'] for v in report['ruled'].values())
    report['result_sha256'] = result_digest(report)
    return report


def arms(args):
    node = args.node or os.environ.get('NODE', 'node')
    runs, used, extended = {}, [], []
    declared = seeds_of(args.seeds) if args.seeds else ARM_SEEDS
    extension = () if args.extend == 'none' else seeds_of(args.extend) if args.extend else ARM_EXTEND
    with tempfile.TemporaryDirectory(prefix='e3d-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            exact = lambda a, n: sum(runs[seed]['arms'][a][n]['results'][p]['status'] == 'exact'  # noqa: E731
                                     for p in runs[seed]['arms'][a][n]['with_candidate'])
            print(f'seed {seed}: ' + ', '.join(f'{a} {exact(a, SEQUENCE)}/{exact(a, TREE)}' for a in ('P', 'K', 'GTK', 'T'))
                  + ' exact (sequence/tree)', file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        count = lambda n: sum(len(runs[s]['arms']['P'][n]['with_candidate']) for s in used)  # noqa: E731
        for seed in extension:
            if not any(count(n) < e0.MINIMUM for n in STATED):
                break
            measure(seed)
            extended.append(seed)
        report = build_arms_report(runs, declared, extended, used)
    write(args.output or REPORTS['arms'], report)
    summary_arms(report)


def summary_arms(report):
    r, u = report['ruled'], report['reported']
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in r.items()), file=sys.stderr)
    for n in STATED:
        print(f"{n.split(',')[0]}: candidates {u['usefulness'][n]['P']['candidates']}; exact " + ', '.join(
            f"{a} {u['usefulness'][n][a]['exact']}" for a in ('P', 'K', 'GTK', 'T')) + '; complete none ' + ', '.join(
            f"{a} {u['usefulness'][n][a]['complete_none']}" for a in ('P', 'K', 'T')), file=sys.stderr)
    print('soundness: ' + json.dumps({k: v for k, v in r['rule_1_sound_against_T'].items() if k != 'mentions'}), file=sys.stderr)
    print('mentions: ' + json.dumps(r['rule_1_sound_against_T']['mentions']), file=sys.stderr)
    print('usefulness: ' + json.dumps({k: v for k, v in r['rule_4_usefulness_anchored'].items() if k != 'cohorts'}), file=sys.stderr)


# Census (rule 3).

def result_view(r):
    keep = {k: r[k] for k in e0.KEEP if k in r}
    if 'relaxed_match' in r:
        keep['relaxed_match'] = {k: r['relaxed_match'][k] for k in ('relaxations', 'certainty')}
    return keep


def run_cases(snapshot, cohort, cases):
    """{case: {'refused': code} or {'results': {pid: {'view', 'binding'}}, 'windows': {pid: (lo, hi) | None}}} through the
    server's anchored path."""
    births = store_parity.birth_micros(cohort)
    out = {}
    with es.open_store(snapshot) as store:
        for case in cases:
            try:
                result, windows, _found = e5.match_case(store, births, case)
            except es.StoreError as error:
                out[case['name']] = {'refused': getattr(error, 'code', None) or str(error).split(':')[0]}
                continue
            out[case['name']] = {
                'results': {r['patient_id']: {'view': result_view(r), 'binding': r.get('binding', {})} for r in result['results']},
                'windows': {pid: None if w is None else (w['start'], w['end']) for pid, w in windows.items()}}
    return out


UNDECIDED = ('possible', 'unresolved', 'not_comparable', 'relaxed')


def classify_change(p, k, pw, kw, pstarts, kstarts, pid):
    """The class of one patient's difference between P's answer and K's, or None when they are identical (view, narrowed window,
    binding and the described start of every bound event). The classes are the closed list of rule 3.4; `transition_ok(P, K)` is
    the monotonicity K's ranges lying inside P's imply, so anything it forbids, a window that widens, or a difference no class
    names is `non_monotone`."""
    pv, kv = p['view'], k['view']
    bound = set(p['binding'].values()) | set(k['binding'].values())
    same_start = all(pstarts.get((pid, e)) == kstarts.get((pid, e)) for e in bound)
    if pv == kv and pw == kw and p['binding'] == k['binding'] and same_start:
        return None
    ps, ks = pv['status'], kv['status']
    if ks == 'excluded' and ps != 'excluded':
        return 'newly_excluded' if ps in UNDECIDED and e0.decided(pv) is None else 'non_monotone'
    if not e0.transition_ok(pv, kv):
        return 'non_monotone'
    if pw is not None and kw is not None and not (pw[0] <= kw[0] and kw[1] <= pw[1]):
        return 'non_monotone'                                           # a window that widens
    if (pw is None) != (kw is None):
        return 'non_monotone'
    if pv == kv:
        return 'window_only' if pw != kw else 'binding_only'
    if ps == kv['status'] == 'relaxed':
        return 'more_decided' if float(kv.get('cost', 0)) >= float(pv.get('cost', 0)) else 'non_monotone'
    if ps in ('possible', 'unresolved', 'not_comparable') or (ps == 'relaxed' and e0.decided(pv) is None) \
            or (ps == 'none' and not pv.get('complete', True)):
        return 'more_decided' if e0.decided(kv) is not None or ks != ps else 'window_only'
    if ps == ks and {k2 for k2 in set(pv) | set(kv) if pv.get(k2) != kv.get(k2)} <= {'note', 'reason', 'cost'}:
        return 'window_only' if pw != kw else 'binding_only'
    return 'non_monotone'


def group_of(name):
    key = name.split(' | ')[0]
    return 'sweep' if key.startswith('sweep: ') else 'continuity' if 'without its gene step' in key else 'template'


def step_kinds(case, catalogue):
    return sorted({catalogue.get(s['concept'], {}).get('kind', 'unknown') for s in case['query']['steps']})


def base_requests(node, base, tmp):
    """The census requests as the page's files at the merge base write them (rule 3.1's comparison): the translator, the page and
    the sweep read from `base`, the writer from this tree."""
    root = Path(tmp) / 'base-mockups'
    for rel in ('trajectory/app.js', 'trajectory/store_request.js', 'shared/core.js', 'option_sweep.js'):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_bytes(subprocess.run(['git', 'show', f'{base}:demos/mockups/{rel}'], cwd=ROOT, check=True,
                                                capture_output=True).stdout)
    (root / 'e3d_requests.cjs').write_bytes((ROOT / REQUESTS).read_bytes())
    return requests_of(SERVED, node, 'census', root)


def census(args):
    node = args.node or os.environ.get('NODE', 'node')
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    catalogue = cohort['concepts']
    base, why = e3.merge_base()
    with tempfile.TemporaryDirectory(prefix='e3d-census-') as tmp:
        asked = requests_of(SERVED, node, 'census')
        if base is None:
            same_requests = {'compared': False, 'reason': why, 'met': False}
        else:
            before = base_requests(node, base, tmp)
            same_requests = {'compared': True, 'base': base, 'requests': len(asked['cases']),
                             'identical': json.dumps(before, sort_keys=True) == json.dumps(asked, sort_keys=True)}
            same_requests['met'] = same_requests['identical'] and len(asked['cases']) > 0
        stores = {'P': store_served.build(cohort, Path(tmp) / 'P', None), 'K': store_served.build(cohort, Path(tmp) / 'K', 'linked_v1'),
                  'T': e0.build_arm(cohort, Path(tmp) / 'T', 'T')}
        answered = {arm: run_cases(snap, cohort, asked['cases']) for arm, snap in stores.items()}
        starts = {arm: all_starts(stores[arm]) for arm in ('P', 'K')}
    cases = {c['name']: c for c in asked['cases']}
    refusal_codes = Counter(asked['refusals'].values())
    uncertain = {n: c for n, c in asked['refusals'].items() if n.endswith('| uncertain findings')}
    coded = Counter()
    stated = {'classes': Counter(), 'by_group': {}, 'by_template': {}, 'by_step_kind': {}, 'examples': {}, 'binding_ids_changed': 0, 'same_status_note_reason_cost_only_complete_none': 0,
              'changed_results': 0, 'requests_that_change': 0, 'compared_results': 0, 'newly_excluded_patients': [],
              'not_borne_out_by_T': 0, 'checked_against_T': 0, 'store_refusals': Counter(), 'not_borne_out_examples': []}
    for name, case in cases.items():
        p, k, t = answered['P'][name], answered['K'][name], answered['T'][name]
        setting = case['setting']
        if 'refused' in p or 'refused' in k:
            code = p.get('refused'), k.get('refused')
            stated['store_refusals'][f'{code[0]} / {code[1]}'] += 1
            if setting == 'stated findings':
                stated['classes']['store_refusal_same_code' if code[0] == code[1] else 'non_monotone'] += 1
            elif code[0] != code[1]:
                coded['refusal_differs'] += 1
            continue
        changed_here = 0
        for pid, pr in p['results'].items():
            cls = classify_change(pr, k['results'][pid], p['windows'].get(pid), k['windows'].get(pid), starts['P'], starts['K'], pid)
            if setting == 'coded only':
                coded['compared'] += 1
                if cls is not None:
                    coded['differs'] += 1
                    if len(stated['examples'].setdefault('coded only', [])) < 5:
                        stated['examples']['coded only'].append({'case': name, 'patient_id': pid, 'class': cls})
                continue
            stated['compared_results'] += 1
            if cls is None:
                continue
            changed_here += 1
            stated['changed_results'] += 1
            stated['classes'][cls] += 1
            for table, key in ((stated['by_group'], group_of(name)), (stated['by_template'], name.split(' | ')[0] if group_of(name) != 'sweep' else 'sweep')):
                table.setdefault(key, Counter())[cls] += 1
            for kind in step_kinds(case, catalogue):
                stated['by_step_kind'].setdefault(kind, Counter())[cls] += 1
            if cls == 'newly_excluded':
                stated['newly_excluded_patients'].append(f'{name}: {pid}')
            kv = k['results'][pid]['view']
            if (cls in ('window_only', 'binding_only') and pr['view'] != kv and pr['view']['status'] == kv['status'] == 'none'
                    and pr['view'].get('complete', True) and kv.get('complete', True)
                    and {x for x in set(pr['view']) | set(kv) if pr['view'].get(x) != kv.get(x)} <= {'note', 'reason', 'cost'}):
                stated['same_status_note_reason_cost_only_complete_none'] += 1   # reported, not ruled
            if cls == 'binding_only' and set(pr['binding'].values()) != set(k['results'][pid]['binding'].values()):
                stated['binding_ids_changed'] += 1
            stated['checked_against_T'] += 1
            if not e0.transition_ok(k['results'][pid]['view'], t['results'][pid]['view']):
                stated['not_borne_out_by_T'] += 1
                if len(stated['not_borne_out_examples']) < 5:
                    stated['not_borne_out_examples'].append({'case': name, 'patient_id': pid, 'K': k['results'][pid]['view'],
                                                             'T': t['results'][pid]['view']})
            if cls == 'non_monotone' and len(stated['examples'].setdefault('non_monotone', [])) < 10:
                stated['examples']['non_monotone'].append({'case': name, 'patient_id': pid, 'P': pr['view'], 'K': k['results'][pid]['view'],
                                                           'window_P': p['windows'].get(pid), 'window_K': k['windows'].get(pid),
                                                           'binding_P': pr['binding'], 'binding_K': k['results'][pid]['binding']})
        stated['requests_that_change'] += bool(changed_here)
    for table in (stated['by_group'], stated['by_template'], stated['by_step_kind']):
        for key in list(table):
            table[key] = {c: table[key].get(c, 0) for c in CLASSES}
    stated['classes'] = {c: stated['classes'].get(c, 0) for c in CLASSES}
    stated['store_refusals'] = dict(sorted(stated['store_refusals'].items()))
    n_defs = asked['definitions']
    ruled = {
        'rule_3_1_requests_identical': same_requests,
        'rule_3_2_coded_only_identical': {'definitions': n_defs, 'compared_results': coded['compared'], 'differ': coded['differs'],
                                          'refusal_differs': coded['refusal_differs'],
                                          'met': coded['compared'] > 0 and coded['differs'] == 0 and coded['refusal_differs'] == 0},
        'rule_3_3_uncertain_refused': {'refused': len(uncertain), 'codes': sorted(set(uncertain.values())), 'definitions': n_defs,
                                       'no_uncertain_request_sent': not any(c['setting'] == 'uncertain findings' for c in asked['cases']),
                                       'met': len(uncertain) == n_defs and set(uncertain.values()) == {'FREE_TEXT_HEDGED_UNSUPPORTED'}
                                       and not any(c['setting'] == 'uncertain findings' for c in asked['cases'])},
        'rule_3_4_stated_classified': {'classes': stated['classes'], 'non_monotone': stated['classes']['non_monotone'],
                                       'changed_results': stated['changed_results'], 'compared_results': stated['compared_results'],
                                       'met': stated['classes']['non_monotone'] == 0 and stated['compared_results'] > 0
                                       and stated['changed_results'] > 0},
        'rule_3_5_changes_borne_out_by_T': {'checked': stated['checked_against_T'], 'not_borne_out': stated['not_borne_out_by_T'],
                                            'met': stated['not_borne_out_by_T'] == 0 and stated['checked_against_T'] > 0}}
    generated = e0.generate(e0.COMMITTED, Path(tempfile.gettempdir()) / f'e3d-census-cohort-{os.getpid()}.json')
    report = {
        'profile': PROFILES['census'], 'cohort': 'the served cohort (demos/mockups/data/synthetic-paediatric-rare.json)',
        'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(),
        'generator_reproduces_the_served_cohort': generated == cohort,
        'definitions': n_defs, 'settings': ['coded only', 'stated findings', 'uncertain findings'],
        'requests_answered': len(asked['cases']), 'refusal_codes': dict(sorted(refusal_codes.items())),
        'ruled': ruled,
        'reported': {'stated_findings': stated, 'snapshots': {a: Path(s).name for a, s in stores.items()}},
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['reported']['stated_findings']['newly_excluded_patients'] = sorted(stated['newly_excluded_patients'])[:50]
    report['met'] = all(v['met'] for v in ruled.values())
    report['result_sha256'] = result_digest(report)
    write(args.output or REPORTS['census'], report)
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in ruled.items()), file=sys.stderr)
    print('stated findings: ' + json.dumps({k: stated[k] for k in ('classes', 'changed_results', 'compared_results',
                                                                  'requests_that_change', 'binding_ids_changed',
                                                                  'same_status_note_reason_cost_only_complete_none')}), file=sys.stderr)
    print('by group: ' + json.dumps(stated['by_group']), file=sys.stderr)
    print('coded only: ' + json.dumps(dict(coded)), file=sys.stderr)


# Fidelity (rule 5), its own command: the page's cohort and the full set of requests.

def compare_to_server(cohort, snapshot, cases, tmp):
    """The tool's anchored match on `snapshot` against `store_trajectory.TrajectoryStore.match`, per case: results and narrowed
    windows per patient as canonical JSON, or the refusal code when both refuse (a request the store refuses by name, as the page's
    sweep has). `identical` is True only if every case matches on every patient and at least one case was compared. `e5.match_case`
    is read through its module, so a planted defect in it shows. Returns {'cases': {name: figures}, 'identical': bool}."""
    import store_trajectory
    service = store_trajectory.TrajectoryStore(SERVED, Path(tmp) / f'served-{os.getpid()}-{id(cases)}').start()
    out = {}
    try:
        service._wait()
        births = store_parity.birth_micros(cohort)
        canon = lambda value: json.dumps(value, sort_keys=True)  # noqa: E731
        with es.open_store(snapshot) as store:
            for case in cases:
                try:
                    served = service.match(e5.server_spec(case))
                except store_trajectory.StoreRefused as error:
                    served = {'refused': str(error)}
                try:
                    result, windows, _found = e5.match_case(store, births, case)
                    mine = {'results': result['results'], 'windows': windows}
                except ValueError as error:
                    mine = {'refused': store_trajectory.refusal_code(error)}
                if 'refused' in served or 'refused' in mine:
                    same = served.get('refused') == mine.get('refused')
                    out[case['name']] = {'patients': 0, 'refused': served.get('refused'), 'results_differ': 0 if same else 1,
                                         'windows_differ': 0, 'refusal_codes_equal': same}
                    continue
                theirs = {r['patient_id']: canon(r) for r in served['results']}
                ours = {r['patient_id']: canon(service._patient(r)) for r in mine['results']}
                differ = sorted(pid for pid in set(ours) | set(theirs) if ours.get(pid) != theirs.get(pid))
                mine_windows = {pid: None if w is None else [service._minutes(pid, w['start']), service._minutes(pid, w['end'])]
                                for pid, w in mine['windows'].items()}
                served_windows = (served.get('index') or {}).get('windows', {})   # the union of patients: a window only one side has counts
                # Only a request with an `index` block has narrowed windows to compare; the server answers none for the others.
                out[case['name']] = {'patients': len(theirs), 'results_differ': len(differ), 'anchored': bool(case.get('index')),
                                     'windows_differ': sum(mine_windows.get(pid) != served_windows.get(pid)
                                                           for pid in set(mine_windows) | set(served_windows))
                                     if case.get('index') else 0}
    finally:
        service.close()
    answered = [v for v in out.values() if 'refused' not in v]
    ok = bool(answered) and all(v['results_differ'] == 0 and v['windows_differ'] == 0 and v['patients'] > 0 for v in out.values()
                                if 'refused' not in v) and all(v['results_differ'] == 0 for v in out.values())
    return {'cases': out, 'identical': ok}


def fidelity(args):
    import store_trajectory
    node = args.node or os.environ.get('NODE', 'node')
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    out = {}
    with tempfile.TemporaryDirectory(prefix='e3d-fidelity-') as tmp:
        tmp = Path(tmp)
        asked = requests_of(SERVED, node, 'templates')
        every = asked['cases'] + [c for c in requests_of(SERVED, node, 'census')['cases'] if c['setting'] != 'uncertain findings']
        k = store_served.build(cohort, tmp / 'k', 'linked_v1')
        p = store_served.build(cohort, tmp / 'p', None)
        gk, provenance, _ = e3.linked_patients(cohort, None, e3.D30)     # E3b's and E5a's GK path, as `e3_measure` builds it
        provenance = {**provenance, 'labels': {**provenance['labels'], store_served.LABEL: 'linked_v1'}}
        gk_id = Path(e3.build_from(cohort, tmp / 'gk', gk, provenance)).name
        parity_id = Path(store_parity.build(cohort, tmp / 'parity')).name

        def served(link):
            """(snapshot id, rule named by the manifest) of a started `TrajectoryStore` with `STORE_LINK` set to `link`."""
            with mock.patch.object(store_trajectory, 'STORE_LINK', link):
                service = store_trajectory.TrajectoryStore(SERVED, tmp / f'served-{link}').start()
                store = service._wait()
            try:
                return store.snapshot_id, store_served.rule_of(store)
            finally:
                service.close()

        shipped_id, shipped_rule = served(store_trajectory.STORE_LINK)
        shipped = {'snapshot_id': shipped_id, 'mention_link': shipped_rule}
        f1 = {'served_snapshot_id': shipped['snapshot_id'], 'store_served_linked_v1': Path(k).name, 'gk_arm_with_the_label': gk_id,
              'status_mention_link': shipped['mention_link']}
        f1['met'] = (shipped['snapshot_id'] == Path(k).name == gk_id and shipped['mention_link'] == 'linked_v1'
                     and store_trajectory.STORE_LINK == 'linked_v1')
        # F2: every request the page sends, the tool's `match_case` on K against `TrajectoryStore.match`, byte for byte.
        comparison = compare_to_server(cohort, k, every, tmp)
        f2 = {'requests': len(every), 'answered': sum('refused' not in v for v in comparison['cases'].values()),
              'refused_with_the_same_code': sum('refused' in v for v in comparison['cases'].values()),
              'anchored_requests_with_windows_compared': sum(v.get('anchored', False) for v in comparison['cases'].values()),
              'patients_compared': sum(v['patients'] for v in comparison['cases'].values()),
              'results_differ': sum(v['results_differ'] for v in comparison['cases'].values()),
              'windows_differ': sum(v['windows_differ'] for v in comparison['cases'].values()),
              'identical': comparison['identical'], 'met': comparison['identical']}
        f3 = {'store_served_none': Path(p).name, 'store_parity_build': parity_id, 'met': Path(p).name == parity_id}
        # F4: shown able to fail. A served store with `STORE_LINK` patched to None is P: it fails F1 (its snapshot is not the linked
        # build's) and F2 (the tool's K match differs from its answers); and a window shifted by one minute fails F2.
        off_id, _ = served(None)
        with mock.patch.object(store_trajectory, 'STORE_LINK', None):
            service = store_trajectory.TrajectoryStore(SERVED, tmp / 'served-off-f2').start()
            service._wait()
        try:
            off_differs = 0
            with es.open_store(k) as store:
                births = store_parity.birth_micros(cohort)
                for case in asked['cases']:
                    result, _windows, _found = e5.match_case(store, births, case)
                    theirs = {r['patient_id']: r for r in service.match(e5.server_spec(case))['results']}
                    off_differs += sum(json.dumps(service._patient(r), sort_keys=True) != json.dumps(theirs[r['patient_id']], sort_keys=True)
                                       for r in result['results'])
        finally:
            service.close()
        real = e5.match_case

        def shifted(store, births, case):
            result, windows, found = real(store, births, case)
            return result, {pid: None if w is None else {'start': w['start'] + MINUTE, 'end': w['end']} for pid, w in windows.items()}, found
        with mock.patch.object(e5, 'match_case', shifted):
            moved = compare_to_server(cohort, k, [c for c in asked['cases'] if c['name'] in STATED[:1]], tmp)
        f4 = {'STORE_LINK_none_fails_F1': off_id != Path(k).name, 'STORE_LINK_none_fails_F2': off_differs > 0,
              'a_window_shifted_by_a_minute_fails_F2': not moved['identical'] and sum(v['windows_differ'] for v in moved['cases'].values()) > 0}
        f4['met'] = all(f4.values())
        f4['patients_differing_when_off'] = off_differs
    out = {'F1_served_snapshot_is_the_linked_build': f1, 'F2_page_requests_match_the_server': f2, 'F3_the_off_switch': f3,
           'F4_shown_able_to_fail': f4}
    report = {'profile': PROFILES['fidelity'], 'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(), 'ruled': out,
              'met': all(v['met'] for v in out.values()), 'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['result_sha256'] = result_digest(report)
    write(args.output or REPORTS['fidelity'], report)
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in out.items()), file=sys.stderr)
    return 0 if report['met'] else 1


# Worlds and defects (rule 2): D52d's harness on linked-shaped tiny patients.

LINKED_PATIENTS = set()
LINKED_DECIDED = Counter()


def link_tiny(patient):
    """The harness patient with the linked post-pass: each mention whose concept names exactly one coded event (an exposure, or a
    point) of that concept whose start meets the mention's range takes its range intersected with that start. This mirrors
    `linked_v1`'s rules 1-3 on the integer grid; the harness has no phenotype-kind concepts to leave untouched."""
    coded = [e for e in patient['events'] if e['kind'] != 'mention']
    events, linked = [], 0
    for e in patient['events']:
        if e['kind'] == 'mention':
            m = e['start']
            found = [c for c in coded if e['concepts'][0] in c['concepts'] and c['start'][0] <= m[1] and m[0] <= c['start'][1]]
            if len(found) == 1:
                lo, hi = max(m[0], found[0]['start'][0]), min(m[1], found[0]['start'][1])
                if [lo, hi] != m:
                    linked += 1
                e = {**e, 'start': [lo, hi]}
        events.append(e)
    if linked:
        LINKED_PATIENTS.add(patient['patient_id'])
    return {**patient, 'events': events}


def linked_harness():
    """D52d's harness with `tiny_patient` linked and `check` counting the decided checks of a linked patient."""
    real_patient, real_check = d52.tiny_patient, d52.check

    def tiny_patient(rng, pid, stress=False):
        p, statics = real_patient(rng, pid, stress)
        return link_tiny(p), statics

    def check(result, query, patient, spec, statics, Anchored, horizon, mentions=frozenset(), whole=False):
        if not whole and patient['patient_id'] in LINKED_PATIENTS and result['status'] in ('exact', 'possible', 'relaxed', 'none'):
            LINKED_DECIDED['checks'] += 1
        return real_check(result, query, patient, spec, statics, Anchored, horizon, mentions, whole)

    return mock.patch.multiple(d52, tiny_patient=tiny_patient, check=check)


def worlds(args):
    LINKED_PATIENTS.clear()
    LINKED_DECIDED.clear()
    with linked_harness():
        report = d52.worlds(args.cases, args.seed)
    forms = 3                                                   # H1, H3 and H3s each check a case
    decided = LINKED_DECIDED['checks'] // forms
    report.update(profile=PROFILES['worlds'], linked_patients=len(LINKED_PATIENTS), linked_decided_cases=decided,
                  rule=('D52d rule 1 on linked-shaped tiny patients: 0 failing cases, H1 = H3 and H3 = H3s wherever both are decided, '
                        'and at least 1,000 decided cases of a patient with a mention narrowed to a coded start (the new data shape)'),
                  met=report['failing_cases'] == 0 and report['h1_h3_mismatches'] == 0 and report['h3_h3s_mismatches'] == 0
                  and decided >= 1000, artifacts=artifacts(), contains_patient_level_data=False)
    report['seconds_note'] = 'wall time is in `seconds`'
    seconds = report.pop('seconds')
    report['timings_seconds'] = {'worlds': seconds}
    report['result_sha256'] = result_digest(report)
    write(args.output or REPORTS['worlds'], report)
    print(f"worlds: {report['cases']} cases, {report['failing_cases']} failing, {report['h1_h3_mismatches']} H1/H3 and "
          f"{report['h3_h3s_mismatches']} H3/H3s mismatches, linked decided cases {decided}; met {report['met']}", file=sys.stderr)
    return 0 if report['met'] else 1


def defects(args):
    import index_anchor_reference as ref
    LINKED_PATIENTS.clear()
    runs = {}
    with linked_harness():
        for defect in ref.DEFECTS + d52.HULL_DEFECTS + d52.SIMPLIFY_DEFECTS:
            res = d52.worlds(args.cases, f'{args.seed}/{defect}', defect=defect, quiet=True)
            runs[defect] = {'cases': res['cases'], 'failing_cases': res['failing_cases'], 'h1_h3_mismatches': res['h1_h3_mismatches'],
                            'example': res['examples'][:1]}
            print(f'{defect}: {res["failing_cases"]} failing of {res["cases"]}', file=sys.stderr, flush=True)
    report = {'profile': PROFILES['defects'], 'seed': args.seed, 'cases_per_defect': args.cases, 'defects': runs,
              'rule': 'each of D52d\'s planted defects still fails at least one case on the linked-shaped harness',
              'met': all(v['failing_cases'] > 0 for v in runs.values()), 'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['result_sha256'] = result_digest(report)
    write(args.output or REPORTS['defects'], report)
    return 0 if report['met'] else 1


# Latency (rules 6 and 7).

def timed_build(cohort, root, link, link_timer=None):
    """(build seconds, prefill seconds, the prefilled ranges, the snapshot's name) of one build and the store's own prefill."""
    import index_hull
    import index_simplify
    started = time.perf_counter()
    ctx = mock.patch.object(store_served.lk, 'link_patient', link_timer) if link_timer else mock.patch.object(store_served, 'LABEL', store_served.LABEL)
    with ctx:
        snapshot = store_served.build(cohort, root, link)
    built = time.perf_counter() - started
    with es.open_store(snapshot) as store:
        index_hull.clear_cache()
        index_simplify.clear_cache()
        started = time.perf_counter()
        index_hull.prefill(store, threads=1)
        index_simplify.prefill(store, sorted({k[0] for k in index_hull.PREFILL}))
        filled = time.perf_counter() - started
        ranges = {repr(key): value for key, value in index_hull._CACHE['ranges'].items()}
    return built, filled, ranges, Path(snapshot).name


def child_rss(link, cohort_path, tmp):
    """Peak RSS (MiB) of a build in a fresh child process."""
    code = ('import json,resource,sys\nfrom pathlib import Path\nsys.path[:0]=[sys.argv[1],sys.argv[1]+"/demos/mockups"]\n'
            'import store_served\nlink=None if sys.argv[3]=="none" else sys.argv[3]\n'
            'store_served.build(json.loads(Path(sys.argv[2]).read_text()), Path(sys.argv[4]), link)\n'
            'r=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss\nprint(r/(1024*1024 if sys.platform=="darwin" else 1024))\n')
    out = subprocess.run([sys.executable, '-I', '-c', code, str(ROOT), str(cohort_path), link or 'none', str(Path(tmp) / f'rss-{link}')],
                         check=True, capture_output=True, text=True).stdout
    return round(float(out.strip()), 1)


def median(values):
    return statistics.median(values)


def latency(args):
    import server
    import store_query
    import store_trajectory
    node = args.node or os.environ.get('NODE', 'node')
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    pairs, runs = args.pairs, args.runs
    report = {'profile': PROFILES['latency'], 'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(), 'pairs': pairs,
              'runs': runs}
    with tempfile.TemporaryDirectory(prefix='e3d-latency-') as tmp:
        tmp = Path(tmp)
        # Rule 6: ABBA pairs in one process, A = the control (link None, main's exact path), B = linked_v1.
        a_build, b_build, a_fill, b_fill, order = [], [], [], [], []
        ranges = {}
        timer = {'seconds': 0.0}
        real_link = store_served.lk.link_patient

        def timed_link(*a, **k):
            started = time.perf_counter()
            try:
                return real_link(*a, **k)
            finally:
                timer['seconds'] += time.perf_counter() - started
        timed_build(cohort, tmp / 'warm', None)          # a warm-up pair, discarded
        timed_build(cohort, tmp / 'warm2', 'linked_v1')
        link_seconds = []
        for i in range(pairs):
            sides = ('A', 'B') if i % 2 == 0 else ('B', 'A')
            order.append(''.join(sides))
            got = {}
            for side in sides:
                link = None if side == 'A' else 'linked_v1'
                timer['seconds'] = 0.0
                got[side] = timed_build(cohort, tmp / f'{i}{side}', link, timed_link if side == 'B' else None)
                if side == 'B':
                    link_seconds.append(timer['seconds'])
                ranges[side] = got[side][2]
            a_build.append(got['A'][0]); b_build.append(got['B'][0]); a_fill.append(got['A'][1]); b_fill.append(got['B'][1])
        ratios = [b / a for a, b in zip(a_build, b_build)]
        added = [b - a for a, b in zip(a_build, b_build)]
        fill_ratios = [b / a for a, b in zip(a_fill, b_fill)]
        median_b = median(b_build)
        build = {'median_ratio_build': round(median(ratios), 3), 'median_added_s': round(median(added), 3),
                 'median_ratio_prefill': round(median(fill_ratios), 3),
                 'link_patient_share_of_B_build': round(median(link_seconds) / median_b, 4),
                 'median_build_s': {'A': round(median(a_build), 3), 'B': round(median_b, 3)},
                 'median_prefill_s': {'A': round(median(a_fill), 3), 'B': round(median(b_fill), 3)},
                 'order': order, 'prefilled_keys_equal': sorted(ranges['A']) == sorted(ranges['B']),
                 'prefilled_ranges_equal_keys': sum(ranges['A'].get(key) == ranges['B'].get(key) for key in ranges['A']),
                 'prefilled_keys': len(ranges['A']),
                 'peak_rss_mib': {'A': child_rss(None, SERVED, tmp), 'B': child_rss('linked_v1', SERVED, tmp)}}
        build['met'] = (build['median_ratio_build'] <= BUILD_RATIO and build['median_added_s'] <= BUILD_ADDED_S
                        and build['median_ratio_prefill'] <= PREFILL_RATIO and build['link_patient_share_of_B_build'] <= LINK_SHARE)
        # Rule 7: matching, through TrajectoryStore itself (prefilled cache and all), paired per request, ABBA.
        services = {}
        for side, link in (('A', None), ('B', 'linked_v1')):
            with mock.patch.object(store_trajectory, 'STORE_LINK', link):
                services[side] = store_trajectory.TrajectoryStore(SERVED, tmp / f'svc{side}').start()
                services[side]._wait()
        try:
            asked = requests_of(SERVED, node, 'templates')
            seconds = {}
            for case in asked['cases']:
                spec = e5.server_spec(case)
                times = {'A': [], 'B': []}
                for i in range(runs):
                    for side in (('A', 'B') if i % 2 == 0 else ('B', 'A')):
                        started = time.perf_counter()
                        services[side].match(spec)
                        times[side].append(time.perf_counter() - started)
                seconds[case['name']] = {s: median(v) for s, v in times.items()}
            stated = [n for n in seconds if n in STATED]
            coded = [n for n in seconds if n in CODED]
            ratio = lambda ns: sum(seconds[n]['B'] for n in ns) / sum(seconds[n]['A'] for n in ns)  # noqa: E731
            # (a) the hosted search budget changes no answer that linking could be blamed for: for every stated request, the
            # patients whose answer differs between the hosted and the local budget on K are exactly those on P (the budget
            # already makes some sweep results `unresolved` on P), and no page template's answer differs on K at all.
            hosted_budget, local_budget = server.HOSTED_SEARCH_BUDGET, store_query.SEARCH_BUDGET
            census_cases = [c for c in requests_of(SERVED, node, 'census')['cases'] if c['setting'] == 'stated findings'] + [
                c for c in asked['cases'] if c['name'] in STATED]
            births = store_parity.birth_micros(cohort)
            sensitive = {'P': set(), 'K': set()}
            for side, link in (('P', None), ('K', 'linked_v1')):
                with es.open_store(store_served.build(cohort, tmp / f'budget-{side}', link)) as store:
                    for case in census_cases:
                        answers = []
                        for budget in (hosted_budget, local_budget):
                            c = {**case, 'query': {**case['query'], 'search_budget': budget}}
                            try:
                                result, windows, _ = e5.match_case(store, births, c)
                                answers.append({r['patient_id']: json.dumps(r, sort_keys=True, default=str) for r in result['results']}
                                               | {'windows': json.dumps(sorted((k, v) for k, v in windows.items()), default=str)})
                            except es.StoreError as error:
                                answers.append({'refused': str(error)})
                        sensitive[side] |= {(case['name'], pid) for pid in set(answers[0]) | set(answers[1])
                                            if answers[0].get(pid) != answers[1].get(pid)}
            template_sensitive = sorted(n for n, _ in sensitive['K'] if n in STATED)
            differing = len(sensitive['K'] - sensitive['P'])    # K's set must be a subset of P's: narrowing only removes worlds
            match = {'budgets': {'hosted': hosted_budget, 'local': local_budget}, 'requests_compared': len(census_cases),
                     'budget_sensitive_answers': {'K': len(sensitive['K']), 'P': len(sensitive['P'])},
                     'budget_sensitive_answers_only_on_K': differing, 'budget_sensitive_answers_only_on_P': len(sensitive['P'] - sensitive['K']),
                     'budget_sensitive_page_templates': template_sensitive,
                     'seconds_per_request_median': {n: {s: round(t, 4) for s, t in v.items()} for n, v in seconds.items()},
                     'stated_ratio_K_over_P': round(ratio(stated), 3), 'coded_only_control_ratio': round(ratio(coded), 3),
                     'normalised_ratio': round(ratio(stated) / ratio(coded), 3),
                     'slowest_K_request_s': round(max(v['B'] for v in seconds.values()), 3),
                     'half_hosted_limit_s': server.HOSTED_MATCH_TIME_LIMIT / 2}
            match['met'] = (differing == 0 and not template_sensitive and match['normalised_ratio'] <= MATCH_RATIO
                            and match['slowest_K_request_s'] <= MATCH_SECONDS and len(census_cases) > 0)
        finally:
            for service in services.values():
                service.close()
    report['ruled'] = {'rule_6_build_cost': build, 'rule_7_match_cost': match}
    report['met'] = build['met'] and match['met']
    report['artifacts'] = artifacts()
    report['contains_patient_level_data'] = False
    report['timings_seconds'] = {'note': 'every figure of rules 6 and 7 is a timing; the verdict is `met`, not part of result_sha256'}
    report['result_sha256'] = result_digest(report)
    write(args.output or REPORTS['latency'], report)
    print(json.dumps({'build': {k: v for k, v in build.items() if k != 'order'}, 'match': {k: v for k, v in match.items() if k != 'seconds_per_request_median'}}),
          file=sys.stderr)
    return 0 if report['met'] else 1


# Ruled job, reproducibility, structure.

def ruled(args):
    """Every command to its default report, in order. Under the bench lock (`mkdir ~/ptm-local/bench.lock`) for the timings."""
    codes = []
    for name in ('arms', 'census', 'fidelity', 'worlds', 'defects', 'latency'):
        sub = argparse.Namespace(**{'seeds': None, 'extend': None, 'output': None, 'node': args.node, 'cases': 20000 if name == 'worlds' else DEFECT_CASES,
                                    'seed': 'e3d-rule' if name == 'worlds' else 'e3d-defects-rule', 'pairs': 20, 'runs': 5})
        codes.append(COMMANDS[name](sub) or 0)
    return max(codes)


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


def importers_of(names, allowed=(), root=ROOT):
    """The files outside tests (and `allowed`) that import a module named in `names`."""
    import ast
    found = []
    for path in sorted(list((root / 'patterns').rglob('*.py')) + list((root / 'tools').rglob('*.py'))
                       + list((root / 'demos').rglob('*.py'))):
        rel = path.relative_to(root).as_posix()
        if rel in allowed or Path(rel).name.startswith('test_') or 'node_modules' in rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ''] + [a.name for a in node.names] if isinstance(node, ast.ImportFrom) else [])
            if any(m.split('.')[-1] in names for m in mods):
                found.append(rel)
                break
    return found


# The files that import the linker by design: its own module, E3a's evaluator, E3b's, E5a's and E1d's tools, and (E3d) the served builder.
LINKER_USERS = {'patterns/mention_link.py', 'tools/e3_evaluate.py', 'tools/e3_measure.py', 'tools/e5_measure.py', 'tools/e1d_evaluate.py'}


def structure_report(base=None):
    """The merge base with origin/main is required: without it the result is `met: false` (never the importer checks alone).
    The branch may change only `ALLOWED_CHANGES`; no module imports this tool; the only new importer of the linker is
    `demos/mockups/store_served.py`; no file D34's runtime record covers changes (no non-test file under `patterns/` and not
    `patterns/build_record.py`); no converter, no page file and not `store_parity.py` changes."""
    reason = None
    if base is None:
        base, reason = e3.merge_base()
    importing_tool = importers_of(('e3d_measure',), {'tools/e3d_measure.py'})
    linker = sorted(set(importers_of(('mention_link',))) - LINKER_USERS)
    if base is None:
        return {'base': None, 'skipped': reason, 'importers_of_this_tool': importing_tool, 'new_linker_importers': linker, 'met': False}
    changed = e3.changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    untouched = ('demos/mockups/store_parity.py', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
                 'demos/mockups/shared/core.js', 'demos/mockups/patient-first/app.js')
    touched = [f for f in changed if f in untouched or (f.startswith('patterns/') and not Path(f).name.startswith('test_'))
               or f in D34_FREE]
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers_of_this_tool': importing_tool,
            'new_linker_importers': linker, 'converters_pages_parity_or_d34_files_changed': touched,
            'met': not stray and not importing_tool and linker == ['demos/mockups/store_served.py'] and not touched}


def structure(args):
    report = structure_report(args.base)
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


COMMANDS = {'arms': arms, 'census': census, 'fidelity': fidelity, 'worlds': worlds, 'defects': defects, 'latency': latency,
            'ruled': ruled, 'same': same, 'structure': structure}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('arms', 'census', 'fidelity', 'worlds', 'defects', 'latency', 'ruled'):
        p = sub.add_parser(name)
        p.add_argument('--node')
        if name != 'ruled':
            p.add_argument('--output')
        if name == 'arms':
            p.add_argument('--seeds')
            p.add_argument('--extend')
        if name in ('worlds', 'defects'):
            p.add_argument('--cases', type=int, default=20000 if name == 'worlds' else DEFECT_CASES)
            p.add_argument('--seed', default='e3d-rule' if name == 'worlds' else 'e3d-defects-rule')
        if name == 'latency':
            p.add_argument('--pairs', type=int, default=20)
            p.add_argument('--runs', type=int, default=5)
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return COMMANDS[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
