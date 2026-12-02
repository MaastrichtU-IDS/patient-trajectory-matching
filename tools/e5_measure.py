#!/usr/bin/env python3
"""E5a's measurement: E3b's arms in the page's own default request form, the D52d index anchor (decision log, E5a).

    python tools/e5_measure.py arms [--seeds 6901-6930] [--extend 6931-6960|none] [--output FILE] [--node NODE]
    python tools/e5_measure.py same A.json B.json          # reproducibility: two reports' results are byte-identical
    python tools/e5_measure.py structure [--base REF]      # latency, structurally; default base: git merge-base HEAD origin/main

E0b, E1c and E3b send the page's templates through `demos/mockups/e0_requests.cjs`, which pins D49's point windows
(`indexAnchor: false`). The page's default since D52d is the index anchor: the request carries a hidden step that places the
index period and a constant base window, and the server narrows the windows (`index_hull.py`) and simplifies the query
(`index_simplify.py`) before matching. E5a runs E3b's arms (G, GT, GK, GTK, C, T; X, XT, XK, XTK reported; the counterfactual GTKP)
through that path: `demos/mockups/e5_requests.cjs` writes the requests, and `match_arm` below runs `index_hull.narrow`,
`index_simplify.simplify`, `store_conditions.match` and `index_simplify.apply` exactly as `store_trajectory.TrajectoryStore.match`
does. It decides whether a phenotype timer is built at all (the pre-registered decision rule, `decision_rule` in the report).

This module imports `tools/e3_measure.py` (E3b's arms, builders, containment and report), `tools/e1_measure.py`, `tools/e0_measure.py`
and the server's own narrowing and simplification modules, and edits none of them, so no report that binds them goes stale.
The pinned form (E0b's request, `e0_requests.cjs`) is run for GT, GTK, T and GTKP only, as E5a's negative control and a reported
comparison with E3b.

Fidelity (page's cohort only): the tool's anchored match of the G arm equals `store_trajectory.TrajectoryStore.match`'s, per patient,
byte for byte, for every request the page sends. Synthetic data only; the report holds counts and identifiers of generated cohorts.
"""
from __future__ import annotations

import argparse
from collections import Counter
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

import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_measure as e3  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import store_conditions as sc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402
import store_parity  # noqa: E402

PROFILE = 'e5a-anchored-arms-1.0'
REPORT = 'verification/e5a-anchored-arms-report.json'
# E5a's seeds: 6901-6930, extended in order through 6960 (E3b's precedent: while a stated template has fewer than 30 GT candidates).
ARM_SEEDS = tuple(range(6901, 6931))
ARM_EXTEND = tuple(range(6931, 6961))
PAGE = e3.PAGE
REQUESTS = 'demos/mockups/e5_requests.cjs'
MINUTE = e0.MINUTE
STATED, CODED = e0.STATED, e0.CODED
ARMS, SHOWN = e3.ARMS, e3.SHOWN
GOLD_ARMS, LINKED_GOLD, WORLD_ARMS, EXTRACTED = e3.GOLD_ARMS, e3.LINKED_GOLD, e3.WORLD_ARMS, e3.EXTRACTED
PINNED_ARMS = ('GT', 'GTK', 'T', 'GTKP')          # the arms run in the pinned form (negative control, comparison with E3b)
# The decision rule's thresholds (pre-registered, E5a's rule 10): no phenotype timer for the page's templates if
# g <= MAX_G and g <= MAX_SHARE of the stated candidates.
MAX_G, MAX_SHARE = 5, 0.01
# Every file the arms depend on binds the report: E3b's (the extractor, the layer, the linker, the page's view), the
# anchored request writer, the page's translator, and the server's narrowing, simplification and matching path.
ARTIFACTS = tuple(sorted(set(e3.ARTIFACTS) | {
    'tools/e5_measure.py', REQUESTS, 'tools/e3_measure.py', 'demos/mockups/e0_requests.cjs',
    'demos/mockups/trajectory/store_request.js', 'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py',
    'demos/mockups/store_trajectory.py', 'demos/mockups/store_parity.py'}))
# The files that import the earlier increments' modules by design: E3a's linker wraps E1a's layer, E3b's tool builds on both,
# and this tool builds on E3b's.
IMPORTERS_OF_EARLIER = {'patterns/mention_link.py', 'tools/e3_measure.py', 'tools/e5_measure.py'}
# Latency is structural: from the merge base with origin/main, this branch may change only these paths.
ALLOWED_CHANGES = ('tools/e5_measure.py', 'tools/test_e5_measure.py', REQUESTS,
                   # import allow-lists and importer checks of earlier increments (bound by no report)
                   'patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'tools/test_e1_measure.py',
                   'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py',
                   '.github/workflows/execution-store.yml', 'docs/decisions/engine-increment-log.md', REPORT,
                   # rule 5's completion run, committed beside the ruled report (D48b ruling, 2026-12-02)
                   'verification/e5a-fidelity-page-report.json')


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def seeds_of(text):
    return em1.seeds_of(text)


# The requests: the page's own, anchored (ruled) or pinned (reported).

def requests_of(cohort_path, node, form='anchored'):
    return json.loads(subprocess.run([node, str(ROOT / REQUESTS), '--cohort', str(cohort_path), '--form', form], check=True,
                                     cwd=ROOT, capture_output=True, text=True).stdout)


def server_spec(case):
    """The request body the page posts for a case (`store_trajectory.REQUEST_KEYS`), nothing else."""
    return {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor') if case.get(k) is not None}


# The server's own path, as `TrajectoryStore.match` runs it (without its lock and its prefilled cache).

def match_case(store, births, case):
    """(result, narrowed windows, candidate patient indexes) of one case: `index_hull.narrow`, `index_simplify.simplify`,
    `store_conditions.match` and `index_simplify.apply` when the case carries an `index`, else the plain match. `result` is the
    store's answer mapped back to the sent query."""
    import index_hull
    import index_simplify
    windows = {pid: None if w is None else {'start': births[pid] + w['start'] * MINUTE, 'end': births[pid] + w['end'] * MINUTE}
               for pid, w in case['windows'].items()}
    sent, conditions = store_parity.to_micros(case['query']), case.get('conditions')
    matched, simplified = sent, None
    if case.get('index'):
        windows, _reasons, found = index_hull.narrow(store, sent, conditions, case['index'], windows, MINUTE, cache=False)
        simplified = index_simplify.simplify(store, sent, conditions, case['index'], windows, found)
        matched = simplified['query']
    result = sc.match(store, matched, windows, conditions=store_parity.conditions_micros(conditions))
    if simplified is not None:
        result = index_simplify.apply(result, simplified, sent)
    return result, windows, sc.candidates(store, matched, store_parity.conditions_micros(conditions))


def match_arm(snapshot, cohort, cases, bound=None, only=None):
    """{case: {'results': {pid: fields}, 'seconds': s, 'digest': sha256, 'with_candidate': [pid]}} as `e0.match_arm`, through the
    server's anchored path. `bound`, when given, receives {case: {pid: binding}} of the `exact` results (kept out of the report)."""
    births = store_parity.birth_micros(cohort)
    out = {}
    with es.open_store(snapshot) as store:
        ids = dict(store.query('SELECT patient_idx, patient_id FROM patients'))
        for case in cases:
            if only is not None and case['name'] not in only:
                continue
            started = time.perf_counter()
            result, windows, found = match_case(store, births, case)
            seconds = time.perf_counter() - started
            results = {}
            for r in result['results']:
                keep = {k: r[k] for k in e0.KEEP if k in r}
                if 'relaxed_match' in r:
                    keep['relaxed_match'] = {k: r['relaxed_match'][k] for k in ('relaxations', 'certainty')}
                results[r['patient_id']] = keep
            if bound is not None:
                bound[case['name']] = {r['patient_id']: r.get('binding', {}) for r in result['results'] if r['status'] == 'exact'}
            out[case['name']] = {'results': results, 'seconds': seconds, 'digest': hashlib.sha256(
                                     json.dumps(result['results'], sort_keys=True).encode()).hexdigest(),
                                 'with_candidate': sorted(ids[i] for i in found['patient_idx'] if windows.get(ids[i]))}
    return out


def fidelity(cohort_path, cohort, snapshot, cases, tmp):
    """The tool's anchored match of the G arm against the server's own `store_trajectory.TrajectoryStore.match`, per case: the
    results and the narrowed windows, per patient, as canonical JSON. `identical` is True only if every case matches on every
    patient (and at least one case was compared). Returns (report, the compared cases)."""
    import store_trajectory
    service = store_trajectory.TrajectoryStore(cohort_path, Path(tmp) / 'served').start()
    try:
        service._wait()
        births = store_parity.birth_micros(cohort)
        out = {}
        with es.open_store(snapshot) as store:
            for case in cases:
                served = service.match(server_spec(case))
                result, windows, _found = match_case(store, births, case)
                mine = {r['patient_id']: service._patient(r) for r in result['results']}
                theirs = {r['patient_id']: r for r in served['results']}
                canon = lambda d: {pid: json.dumps(v, sort_keys=True) for pid, v in d.items()}  # noqa: E731
                differ = sorted(pid for pid in set(mine) | set(theirs) if canon(mine).get(pid) != canon(theirs).get(pid))
                mine_windows = {pid: None if w is None else [service._minutes(pid, w['start']), service._minutes(pid, w['end'])]
                                for pid, w in windows.items()}
                served_windows = (served.get('index') or {}).get('windows', {})   # the union of patients: a window only one side has counts
                out[case['name']] = {'patients': len(theirs), 'results_differ': len(differ), 'examples': differ[:3],
                                     'windows_differ': sum(mine_windows.get(pid) != served_windows.get(pid)
                                                           for pid in set(mine_windows) | set(served_windows))}
    finally:
        service.close()
    ok = bool(out) and all(v['results_differ'] == 0 and v['windows_differ'] == 0 and v['patients'] > 0 for v in out.values())
    return {'cases': out, 'identical': ok}


# World classification and the gap, over the anchored arms (E3b's, with the anchored path's own bindings).

def world_classes(cohort, cases, layers, arms_run, bound):
    ancestors = si.ancestor_closure(cohort['concepts'])
    truth = {p['patient_id']: p['truth']['events'] for p in cohort['patients']}
    gold_notes = {(e['patient_id'], e['record_id']): e['annotations'] for e in layers['gold']['notes']}
    notes = {(e['patient_id'], e['record_id']): e['annotations'] for e in layers['full']['notes']}
    out = {}
    for arm in WORLD_ARMS:
        arm_notes = gold_notes if arm in LINKED_GOLD else notes
        out[arm] = {}
        for case in cases:
            name = case['name']
            if name not in STATED:
                continue
            mine, theirs = arms_run[arm][name]['results'], arms_run['T'][name]['results']
            bad = {pid: r for pid, r in mine.items() if em1.unconfirmed(r, theirs[pid])}
            out[arm][name] = {}
            for pid, r in bad.items():
                out[arm][name][pid] = em1.classify_result(pid, truth[pid], ancestors, e0.claim_type(r),
                                                          bound[arm][name].get(pid, {}), theirs[pid]['status'], arm_notes,
                                                          gold_notes, r['status'])
    return out


def components(arms_run, name, base):
    """The decision gains over `base` (GTK for the rule, GT as a reported figure), per kind of decision, as patient lists:
    `exact` (T `exact`, `base` not `exact`, GTKP `exact`), `none` (T a complete `none`, `base` undecided, GTKP a complete `none`),
    `relaxed` (T a decided relaxed result `base` leaves undecided, GTKP decides the same)."""
    t, b, p = (arms_run[a][name]['results'] for a in ('T', base, e3.COUNTERFACTUAL))
    out = {'exact': [], 'none': [], 'relaxed': []}
    for pid, r in t.items():
        dt, db, dp = e0.decided(r), e0.decided(b[pid]), e0.decided(p[pid])
        if r['status'] == 'exact' and b[pid]['status'] != 'exact' and p[pid]['status'] == 'exact':
            out['exact'].append(pid)
        elif dt == ('none',) and db is None and dp == ('none',):
            out['none'].append(pid)
        elif dt is not None and dt[0] == 'relaxed' and db is None and dp == dt:
            out['relaxed'].append(pid)
    return out


def gap_decomposition(cohort, cases, arms_run, bound_t):
    """E3b's `gap_decomposition` over the anchored results (T `exact`, GTK not), plus, per gap result, whether the
    counterfactual GTKP is `exact` (it closes the gap) and, for the ones it does not close, the cause: the bearing mentions with
    their concept, kind and the linker's decision (`residual`). `g` is the decision rule's count: T exact, GTK not, GTKP exact."""
    catalogue, ancestors = cohort['concepts'], si.ancestor_closure(cohort['concepts'])
    raw = {p['patient_id']: p for p in cohort['patients']}
    gt = list(sm.iter_patients(cohort, {}, e3.NORM, series=True, base=e3.gc, counts={}))
    t_start = e3.starts(e0.oracle_patients(cohort, gt, {}))
    decided, concept_of, mentions_of = {}, {}, {}
    for converted in gt:
        pid = converted['patient_id']
        for e in converted['events']:
            concept_of[(pid, e['event_id'])] = e['concepts'][0]
        for d in lk.decisions(raw[pid], converted, catalogue, ancestors):
            decided[(pid, d['event_id'])] = d
            mentions_of.setdefault(pid, []).append(d['event_id'])
    related = lambda a, b: a == b or a in ancestors.get(b, ()) or b in ancestors.get(a, ())  # noqa: E731
    out = {}
    for case in cases:
        name = case['name']
        if name not in STATED:
            continue
        t, k, p = (arms_run[a][name]['results'] for a in ('T', 'GTK', e3.COUNTERFACTUAL))
        candidates = set(arms_run['GTK'][name]['with_candidate'])
        gap = [pid for pid, r in t.items() if r['status'] == 'exact' and k[pid]['status'] != 'exact']
        closed = [pid for pid in gap if p[pid]['status'] == 'exact']
        comp, comp_gt = components(arms_run, name, 'GTK'), components(arms_run, name, 'GT')
        every = lambda c: sum(len(v) for v in c.values())  # noqa: E731
        within = lambda c: sum(len(set(v) & candidates) for v in c.values())  # noqa: E731
        found = {'results': len(gap), 'among_candidates': len(set(gap) & candidates), 'g': every(comp),
                 'g_exact': len(comp['exact']), 'g_none': len(comp['none']), 'g_relaxed': len(comp['relaxed']),
                 'g_among_candidates': within(comp), 'g_vs_GT': every(comp_gt),
                 'g_vs_GT_components': {k: len(v) for k, v in comp_gt.items()}, 'by_class': {c: 0 for c in e3.GAP_CLASSES},
                 'by_combination': {}, 'examples': [], 'residual': [],
                 'closed_by_phenotype_counterfactual': len(closed)}
        for pid in gap:
            step = {concept_of[(pid, str(e))] for e in bound_t[name].get(pid, {}).values() if (pid, str(e)) in concept_of}
            classes, mentions = set(), []
            for event_id in mentions_of.get(pid, ()):
                d, mine = decided[(pid, event_id)], t_start[pid][event_id]
                if e3.inside(mine, d['start']) and mine != d['start'] and any(related(concept_of[(pid, event_id)], c) for c in step):
                    classes.add(e3.gap_class(d))
                    mentions.append({'event_id': event_id, 'concept': concept_of[(pid, event_id)], 'kind': d['kind'],
                                     'status': d['status'], 'timed': d['timed']})
            classes = sorted(classes) or ['coded_only_evidence']
            for c in classes:
                found['by_class'][c] += 1
            key = ' + '.join(classes)
            found['by_combination'][key] = found['by_combination'].get(key, 0) + 1
            if len(found['examples']) < 3:
                found['examples'].append({'patient_id': pid, 'classes': classes, 'mentions': mentions[:4]})
            if pid not in closed:
                found['residual'].append({'patient_id': pid, 'classes': classes, 'candidate': pid in candidates,
                                          'step_concepts': sorted(step), 'T': t[pid]['status'], 'GTK': k[pid]['status'],
                                          'GTKP': p[pid]['status'], 'mentions': mentions[:6],
                                          'reading': READING if any(m['status'] in ('nil', 'ambiguous') for m in mentions) else None,
                                          'unlinked_bearing': sorted({f"{m['status']} {m['kind']}" for m in mentions
                                                                      if m['status'] in ('nil', 'ambiguous')})})
        out[name] = found
    return out


READING = ('GTKP does not close this gap: unlinked (nil or ambiguous) mentions bear on it (see unlinked_bearing). It is not a '
           'phenotype gap even where the class label says phenotype (linked but untimed phenotype mentions are also counted there).')


def pinned_control(cohort, snapshots, pinned_cases):
    """E0b's pinned request over GT, GTK, T and GTKP, per stated template: candidates, `exact` among them, and the gap (T
    `exact`, GTK not) with how many of its results GTKP closes (the negative control: the tool must see a closable gap here)."""
    out, runs = {}, {}
    for arm in PINNED_ARMS:
        runs[arm] = e0.match_arm(snapshots[arm], cohort, pinned_cases)
    for case in pinned_cases:
        name = case['name']
        t, k, p = (runs[a][name]['results'] for a in ('T', 'GTK', e3.COUNTERFACTUAL))
        gap = [pid for pid, r in t.items() if r['status'] == 'exact' and k[pid]['status'] != 'exact']
        out[name] = {'candidates': len(runs['GTK'][name]['with_candidate']),
                     'exact': {a: sum(runs[a][name]['results'][pid]['status'] == 'exact' for pid in runs[a][name]['with_candidate'])
                               for a in PINNED_ARMS},
                     'gap': len(gap), 'closable_by_GTKP': sum(p[pid]['status'] == 'exact' for pid in gap)}
    return out


def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = requests_of(cohort_path, node)
    pinned_asked = requests_of(cohort_path, node, 'pinned')
    layers, stage_counts = em1.layers_of(cohort)
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(em1.plan_seed(seed)), 'arms': {}, 'snapshots': {},
           'oracle_refusals': {}, 'link_counts': {},
           'layers': {k: {'layer_sha256': v['layer_sha256'], 'mentions': v['header']['mention_count']}
                      for k, v in layers.items()},
           'concepts_stage': stage_counts, 'page_linking': {},
           'anchor_modes': {c['name']: c['anchor_mode'] for c in asked['cases']}}
    snapshots, linked, provenances, bound = {}, {}, {}, {}
    needs_binding = set(WORLD_ARMS) | {'T'}
    for arm, spec in e3.ARM_SPEC.items():
        root = Path(tmp) / f'store-{seed}-{arm}'
        if spec is None:
            snapshot = e0.build_arm(cohort, root, arm, out['oracle_refusals'])
        elif spec[2]:
            patients, provenance, counts = e3.linked_patients(cohort, layers[spec[0]], spec[1])
            snapshot = e3.build_from(cohort, root, patients, provenance)
            out['link_counts'][arm] = dict(sorted(counts.items()))
            if arm in GOLD_ARMS:
                linked[arm] = patients
            provenances[arm] = provenance
        else:
            snapshot = em1.build_layer_arm(cohort, root, layers[spec[0]], spec[1])
        out['snapshots'][arm] = Path(snapshot).name
        bound[arm] = {}
        out['arms'][arm] = match_arm(snapshot, cohort, asked['cases'], bound[arm] if arm in needs_binding else None)
        snapshots[arm] = snapshot
    patients = e3.phenotype_counterfactual(cohort, linked['GTK'])
    snapshot = e3.build_from(cohort, Path(tmp) / f'store-{seed}-{e3.COUNTERFACTUAL}', patients, {
        **provenances['GTK'], 'mention_time': 'E3b counterfactual: GTK with each phenotype mention at its truth event day'})
    snapshots[e3.COUNTERFACTUAL] = snapshot
    out['snapshots'][e3.COUNTERFACTUAL] = Path(snapshot).name
    out['arms'][e3.COUNTERFACTUAL] = match_arm(snapshot, cohort, asked['cases'])
    out['containment'], out['containment_violations'] = e3.containment(cohort, linked)
    out['world'] = world_classes(cohort, asked['cases'], layers, out['arms'], bound)
    out['gap'] = gap_decomposition(cohort, asked['cases'], out['arms'], bound['T'])
    out['pinned'] = pinned_control(cohort, snapshots, [c for c in pinned_asked['cases'] if c['name'] in STATED])
    if seed == e0.COMMITTED:  # the page's cohort: the server's own matcher, on the same G store
        out['fidelity'] = fidelity(cohort_path, cohort, snapshots['G'], [c for c in asked['cases']], tmp)
    out['cohort_sha256'] = hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    return out


# The decision rule (pre-registered; recorded, not ruled) and the ruled items E5a adds to E3b's four.

def decision_rule(runs):
    """Pooled over the four stated templates, anchored form: g = g_exact + g_none + g_relaxed, the decision gains over GTK that GTKP
    closes (`components`; every patient with a result, and among the candidates, both reported); the stated candidates are GTK's. The outcome follows
    the rule as written: g <= 5 and g <= 1% of the stated candidates -> no phenotype timer for the page's templates."""
    pooled = lambda k: sum(run['gap'][n][k] for run in runs.values() for n in STATED)  # noqa: E731
    g, g_cand = pooled('g'), pooled('g_among_candidates')
    parts = {k: pooled(k) for k in ('g_exact', 'g_none', 'g_relaxed')}
    candidates = sum(len(run['arms']['GTK'][n]['with_candidate']) for run in runs.values() for n in STATED)
    gap = sum(run['gap'][n]['results'] for run in runs.values() for n in STATED)
    share = g / candidates if candidates else None
    needed = not (g <= MAX_G and candidates > 0 and g <= MAX_SHARE * candidates)
    return {'rule': f'g <= {MAX_G} and g <= {int(MAX_SHARE * 100)}% of stated candidates: no phenotype timer is built for the '
                    "page's templates (E5b waits for E1d); otherwise E5b is designed next",
            'g': g, **parts, 'g_vs_GT': pooled('g_vs_GT'),
            'base': 'GTK = gold + normalised_v1 + linked_v1, both options off by default; the page default store is G',
            'g_among_candidates': g_cand, 'stated_candidates': candidates, 'share_of_stated_candidates': share,
            'gap_T_exact_GTK_not': gap, 'gap_not_closable_by_GTKP': gap - parts['g_exact'],
            'outcome': 'phenotype_timer_needed_E5b_proceeds' if needed else 'phenotype_timer_not_needed_for_the_pages_templates'}


def residual_report(runs):
    """The anchored gaps GTKP does not close, with their causes (descriptive): per template, the pooled count, the classes,
    and every residual result (seed, patient, bearing mentions)."""
    out = {}
    for n in STATED:
        rows = [{'seed': str(seed), **r} for seed, run in runs.items() for r in run['gap'][n]['residual']]
        out[n] = {'results': len(rows), 'by_combination': dict(sorted(Counter(' + '.join(r['classes']) for r in rows).items())),
                  'among_candidates': sum(r['candidate'] for r in rows), 'rows': rows}
    return out


def anchored_check(runs):
    """Structural: every request the page sends under stated findings is anchored (`index`), never a point window, in every cohort;
    the coded-only requests' modes are reported."""
    stated = [n for n in STATED]
    bad = {str(s): {n: r['anchor_modes'].get(n) for n in stated if r['anchor_modes'].get(n) != 'index'} for s, r in runs.items()}
    bad = {s: v for s, v in bad.items() if v}
    modes = Counter(m for r in runs.values() for n, m in r['anchor_modes'].items() if n in stated)
    return {'stated_modes': dict(sorted(modes.items())), 'not_anchored': bad,
            'coded_only_modes': dict(sorted(Counter(m for r in runs.values() for n, m in r['anchor_modes'].items()
                                                    if n in CODED).items())),
            'met': not bad and sum(modes.values()) > 0}


def negative_control(runs):
    """The pinned form still shows a phenotype-closable gap on the same cohorts (the tool is able to see one)."""
    out = {}
    for n in STATED:
        out[n] = {k: sum(run['pinned'][n][k] for run in runs.values()) for k in ('candidates', 'gap', 'closable_by_GTKP')}
        out[n]['exact'] = {a: sum(run['pinned'][n]['exact'][a] for run in runs.values()) for a in PINNED_ARMS}
    closable = sum(v['closable_by_GTKP'] for v in out.values())
    return {'pinned': out, 'closable_by_GTKP_pooled': closable, 'met': closable > 0}


def fidelity_check(runs):
    page = runs.get(e0.COMMITTED)
    if page is None:
        return {'compared': False, 'met': False, 'reason': "the page's cohort was not among the seeds"}
    return {'compared': True, 'cases': page['fidelity']['cases'], 'met': page['fidelity']['identical']}


def build_report(runs, declared, extension, used):
    anchored = anchored_check(runs)
    decision = decision_rule(runs)
    residual = residual_report(runs)
    for run in runs.values():  # the residual rows live in `reported`; the per-seed gap keeps the counts
        for n in STATED:
            run['gap'][n].pop('residual')
    control = negative_control(runs)
    fid = fidelity_check(runs)
    per_run = {str(s): {'anchor_modes': r['anchor_modes'], 'pinned': r['pinned'],
                        'gap_g': {n: {k: r['gap'][n][k] for k in ('results', 'g', 'g_exact', 'g_none', 'g_relaxed', 'g_among_candidates', 'g_vs_GT')} for n in STATED},
                        **({'fidelity': r['fidelity']} if 'fidelity' in r else {})} for s, r in runs.items()}
    report = e3.build_report(runs, declared, extension, used)   # E3b's four ruled items and figures, over the anchored arms
    for key, value in (('anchored_requests', anchored), ('fidelity_to_the_server', fid), ('negative_control_pinned', control)):
        report['ruled'][key] = value
    report['profile'] = PROFILE
    report['artifacts'] = artifacts()
    report['reported']['decision_rule'] = decision
    report['reported']['residual_gaps_not_closable_by_GTKP'] = residual
    report['reported']['pinned_form_comparison'] = control['pinned']
    report['reported']['request_form'] = 'anchored (the page default since D52d); the pinned form only for ' + ', '.join(PINNED_ARMS)
    report['per_seed_e5a'] = per_run
    report['met_ruled_items'] = all(v['met'] for v in report['ruled'].values())
    report['result_sha256'] = result_digest(report)
    return report


result_digest = em1.result_digest


def arms(args):
    node = args.node or os.environ.get('NODE', 'node')
    runs, used = {}, []
    declared = seeds_of(args.seeds) if args.seeds else ARM_SEEDS
    extension = () if args.extend == 'none' else seeds_of(args.extend) if args.extend else ARM_EXTEND
    extended = []
    with tempfile.TemporaryDirectory(prefix='e5a-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            exact = lambda a: sum(runs[seed]['arms'][a][STATED[3]]['results'][p]['status'] == 'exact'  # noqa: E731
                                  for p in runs[seed]['arms'][a][STATED[3]]['with_candidate'])
            print(f'seed {seed}: ' + ', '.join(f'{a} {exact(a)}' for a in ('G', 'GT', 'GK', 'GTK', 'GTKP', 'T'))
                  + ' exact (blank, stated, anchored)', file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        count = lambda n: sum(len(runs[s]['arms']['GT'][n]['with_candidate']) for s in used)  # noqa: E731
        for seed in extension:
            if not any(count(n) < e0.MINIMUM for n in STATED):
                break
            measure(seed)
            extended.append(seed)
        report = build_report(runs, declared, extended, used)
    e0.write(args.output, report)
    summary(report)


def summary(report):
    r, u = report['ruled'], report['reported']
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in r.items())
          + f"; consistency {'met' if report['consistency']['met'] else 'MISSED'}", file=sys.stderr)
    for n in STATED:
        print(f"{n.split(',')[0]}: candidates {u['usefulness'][n]['G']['candidates']}; exact " + ', '.join(
            f"{a} {u['usefulness'][n][a]['exact']}" for a in SHOWN), file=sys.stderr)
    print('results not borne out by T: ' + ', '.join(
        f"{a} {sum(u['not_borne_out_by_T'][n][a]['not_borne_out'] for n in STATED)}" for a in e3.CONTRADICTORS), file=sys.stderr)
    print('decision rule: ' + json.dumps(u['decision_rule']), file=sys.stderr)
    print('residual gaps: ' + json.dumps({n.split(',')[0]: [v['results'], v['by_combination']]
                                          for n, v in u['residual_gaps_not_closable_by_GTKP'].items()}), file=sys.stderr)
    print('pinned negative control: ' + json.dumps({n.split(',')[0]: [v['gap'], v['closable_by_GTKP']]
                                                    for n, v in u['pinned_form_comparison'].items()}), file=sys.stderr)


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


# Latency, structurally.

def importers(root=ROOT):
    """The files outside tests, E1 and E3 tools and this one that import `e5_measure`."""
    import ast
    allowed = {'tools/e5_measure.py'}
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
            if any(m.split('.')[-1] == 'e5_measure' for m in mods):
                found.append(rel)
                break
    return found


def structure_report(base=None):
    """The merge base with origin/main is required: without it the result is `met: false` (never the importer check alone).
    The branch may change only `ALLOWED_CHANGES`; no module outside this tool imports it; and the importers of the earlier
    tools, other than this one, are none (E1c's, E3a's and E3b's checks, with this tool named as the one allowed importer)."""
    reason = None
    if base is None:
        base, reason = e3.merge_base()
    found = importers()
    earlier = sorted((set(em1.importers()) | set(e3.importers())) - IMPORTERS_OF_EARLIER)
    if base is None:
        return {'base': None, 'skipped': reason, 'importers': found, 'earlier_importers': earlier, 'met': False}
    changed = e3.changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers': found, 'earlier_importers': earlier,
            'met': not stray and not found and not earlier}


def structure(args):
    report = structure_report(args.base)
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('arms')
    p.add_argument('--seeds')
    p.add_argument('--extend')
    p.add_argument('--output')
    p.add_argument('--node')
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return {'arms': arms, 'same': same, 'structure': structure}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
