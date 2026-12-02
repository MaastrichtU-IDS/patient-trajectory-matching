#!/usr/bin/env python3
"""E3b's measurement: the end-to-end arms with linked mention timing (decision log, E3b), over E1c's and E3a's tooling.

    python tools/e3_measure.py arms [--seeds 6761-6790] [--extend 6791-6830|none] [--output FILE] [--node NODE]
    python tools/e3_measure.py same A.json B.json          # reproducibility: two reports' results are byte-identical
    python tools/e3_measure.py structure [--base REF]      # latency, structurally; default base: git merge-base HEAD origin/main

`--seeds` accepts `page` (the page's cohort) beside numbers and ranges. This module imports `tools/e1_measure.py` (E1c's
arms, ladder and world classification), `tools/e3_evaluate.py` (E3a's evaluator) and `patterns/mention_link.py` (the linker),
and edits none of them, so no report that binds them goes stale.

Stores per cohort (series emitted by the converter, through D38's gene wrapper; every linked arm through
`mention_link.iter_patients`, every layer arm through `mention_layer`, never another route):
  G    gold mentions, D30 timing (`store_parity.build`)          GT   gold, `normalised_v1` (E0b)
  GK   gold, D30, linked_v1                                      GTK  gold, `normalised_v1`, linked_v1
  T    the oracle (E0b): GT with each mention at its truth event's day; this tool only
  X    E1b2's not-shipped extractor, D30                          XT   extracted, `normalised_v1`
  XK   extracted, D30, linked_v1                                  XTK  extracted, `normalised_v1`, linked_v1
  X1   the intermediate node "concepts" (X's mentions with gold's assertion and experiencer); built, not reported as an arm
  C    coded only (the floor): the coded-only templates, under every store above.

Localisation ladder: `concepts` (X1), `assertion_experiencer` (X), `timing` (XT), `linking` (XK, XTK), applied in that order
and cumulatively. A path from G keeps the stages the arm differs from G in: GT: timing; GK: linking; GTK: timing, linking;
X: concepts, assertion_experiencer; XT: those and timing; XK: those and linking; XTK: all four. It localises; it does not prove.

The oracle's premise, and where it fails. `e0_measure.transition_ok(big, small)` is a theorem when `small`'s events are
`big`'s, each start within `big`'s. For G and GT it holds by construction (T is the truth day inside GT's range). For a
linked mention it does NOT: E3a's range is the linked record's start, narrower than the truth day T uses, so T's range can
be the wider (the plan's G contains GT contains GTK contains T fails there). What does hold is E3a's soundness (the arm's
range meets T's) and the nesting of the narrowings. `containment` counts both, per arm. So "0 results not borne out by T"
for GK and GTK is an empirical ruling, not a theorem; and an arm narrower than T can claim `exact` where T, with a whole
day, says `possible`: such a result would be T's granularity, not necessarily a linking error.
For the X arms the premise also fails, as in E1c: `not borne out by T` is reported with the world classification.

The page's own linking. D47's rule 5 (`shared/core.js`, `reconcile`) attaches each stated or hedged letter mention to the
nearest compatible happening; E3a's linker takes the one coded event. `page_linking` runs the page's view
(`demos/mockups/d47_page.cjs view`, which reads no truth) and this evaluator scores both against `truth_event_id`. Reported only.

Synthetic data only; the report holds counts and identifiers of generated cohorts (no patient data).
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

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1_measure as em  # noqa: E402
import e3_evaluate as ev  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

PROFILE = 'e3b-linked-arms-1.0'
REPORT = 'verification/e3b-arms-report.json'
# E3b's seeds (e3-plan section 4): 6761-6790, extended in order through 6830 by E0b's precedent.
ARM_SEEDS = tuple(range(6761, 6791))
ARM_EXTEND = tuple(range(6791, 6831))
PAGE = em.PAGE
D30, NORM, LINKED = em.D30, em.NORM, lk.LINKED
# arm: (concepts, timing, linked). `concepts` is gold, ext_concepts or full; None builds the arm by E0b's path.
ARM_SPEC = {'G': None, 'GT': None, 'T': None,
            'GK': ('gold', D30, True), 'GTK': ('gold', NORM, True),
            'X1': ('ext_concepts', D30, False), 'X': ('full', D30, False), 'XT': ('full', NORM, False),
            'XK': ('full', D30, True), 'XTK': ('full', NORM, True)}
# Reported counterfactual (not a ruled arm): GTK with every phenotype mention at T's range (its truth day). It tests whether the
# gap between T and GTK is caused by the phenotype mentions, which the descriptive attribution (`gap_decomposition`) only suggests.
# Chosen over E3a's `all_kinds` timing because that one is a hull of linked records, which a free-text-only episode beside a coded
# one gets wrong (E3a's 428 misses), so it would test the linker, not the cause.
COUNTERFACTUAL = 'GTKP'
ARMS = tuple(ARM_SPEC) + (COUNTERFACTUAL,)
SHOWN = ('G', 'GT', 'GK', 'GTK', COUNTERFACTUAL, 'X', 'XT', 'XK', 'XTK', 'T')   # the arms of the usefulness figures
GOLD_ARMS = ('G', 'GT', 'GK', 'GTK')
EXTRACTED = ('X', 'XT', 'XK', 'XTK')
LINKED_GOLD = ('GK', 'GTK')                                      # gold arms whose results more decided than T's are world-classified
WORLD_ARMS = LINKED_GOLD + EXTRACTED
AGAINST_G = ('GT', 'GK', 'GTK', 'X', 'XT', 'XK', 'XTK')
CONTRADICTORS = GOLD_ARMS + EXTRACTED
RULED_CLEAN = GOLD_ARMS                                          # ruled at 0 results not borne out by T
STAGES = ('concepts', 'assertion_experiencer', 'timing', 'linking')
STATED, CODED, MINIMUM = e0.STATED, e0.CODED, e0.MINIMUM
PAGE_SCRIPT = 'demos/mockups/d47_page.cjs'
# Every file the arms depend on binds the report: E1c's (the extractor's every file included), E3a's (the linker, its section
# rules and pins), the page's view and this tool.
ARTIFACTS = tuple(sorted(set(em.ARTIFACTS) | set(ev.ARTIFACTS) | {
    'tools/e3_measure.py', 'tools/e3_evaluate.py', 'tools/e1_measure.py', 'patterns/mention_link.py', PAGE_SCRIPT,
    lk.SECTION_FILE}))
# Latency is structural: from the merge base with origin/main, this branch may change only these paths.
ALLOWED_CHANGES = ('tools/e3_measure.py', 'tools/test_e3_measure.py',
                   # import allow-lists, additions only (E1c's and E3a's precedent; bound by no report)
                   'patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'tools/test_e1_measure.py',
                   'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py',
                   '.github/workflows/execution-store.yml', 'docs/decisions/engine-increment-log.md', REPORT)


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def seeds_of(text):
    return em.seeds_of(text)


# The stores.

def build_from(cohort, root, patients, provenance):
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for p in patients:
            builder.add(p)
        return builder.finish(provenance)


def linked_patients(cohort, layer, timing):
    """(patients, provenance, link counts) of a linked arm, through `mention_link`'s own path."""
    skipped, counts, link_counts = {}, {}, {}
    patients = list(lk.iter_patients(cohort, skipped, timing, True, gc, counts, layer, LINKED, link_counts))
    provenance = lk.synthetic_provenance(cohort, skipped, timing, True, gc, counts, layer, LINKED, link_counts)
    return patients, provenance, link_counts


def starts(patients):
    """{patient_id: {event_id: start}} of every mention event."""
    return {p['patient_id']: {e['event_id']: e['start'] for e in p['events'] if e['kind'] == 'mention'} for p in patients}


def inside(inner, outer):
    return outer[0] <= inner[0] and inner[1] <= outer[1]


def meets(a, b):
    return a[0] <= b[1] and b[0] <= a[1]


def relation(t, arm):
    """How T's start sits against an arm's: `T_inside_arm` (equal included), `arm_inside_T` (the arm is the narrower),
    `overlap` (each has a point the other lacks), `disjoint` (a soundness miss)."""
    if inside(t, arm):
        return 'T_inside_arm'
    if inside(arm, t):
        return 'arm_inside_T'
    return 'overlap' if meets(t, arm) else 'disjoint'


def containment(cohort, linked):
    """The oracle's premise, mention by mention. `transition_ok(arm, T)` is a theorem when T's start lies inside the arm's
    (each mention's worlds are T's within the arm's): it holds by construction for G and GT (E0b: T is the truth day inside
    GT's range) but NOT for a linked mention narrower than the truth day (E3a: the range is the linked record's start,
    which `day_bounds` makes narrower than the day). So this counts, per arm, the relation of T's start to the arm's
    (`relation`), and the nestings of the narrowings (GT in G, GK in G, GTK in GT; each must hold). A `disjoint` is a
    soundness miss (E3a's rule 3, end to end). A mention whose truth the oracle refuses keeps GT's range, counted apart as
    `oracle_refused_kept` and left out of the relations. Returns (counts, violations)."""
    def plain(timing):
        skipped, counts = {}, {}
        return list(sm.iter_patients(cohort, skipped, timing, series=True, base=gc, counts=counts))
    g, gt = plain(D30), plain(NORM)
    t = e0.oracle_patients(cohort, gt, {})
    by = {'G': starts(g), 'GT': starts(gt), 'T': starts(t)}
    by.update({arm: starts(patients) for arm, patients in linked.items()})
    out, violations, mentions = Counter(), [], 0
    nested = (('GT', 'G'), ('GK', 'G'), ('GTK', 'GT'))
    for pid, ts in by['T'].items():
        for event_id, tstart in ts.items():
            mentions += 1
            kept = tstart == by['GT'][pid][event_id]
            for arm in GOLD_ARMS:
                rel = relation(tstart, by[arm][pid][event_id])
                if rel == 'disjoint' and kept:
                    out['oracle_refused_kept'] += 1
                    continue
                out[f'{arm}_{rel}'] += 1
                if rel == 'disjoint':
                    violations.append({'patient_id': pid, 'event_id': event_id, 'arm': arm})
            for small, big in nested:
                if not inside(by[small][pid][event_id], by[big][pid][event_id]):
                    out[f'{small}_outside_{big}'] += 1
                    violations.append({'patient_id': pid, 'event_id': event_id, 'nested': f'{small} in {big}'})
    out['mentions'] = mentions
    out['narrowed_by_linking'] = sum(by['GTK'][pid][i] != by['GT'][pid][i] for pid, d in by['GT'].items() for i in d)
    return dict(out), violations


def phenotype_counterfactual(cohort, gtk_patients):
    """GTK's patients with each phenotype mention's start set to T's (the oracle's start: its truth event's day within GT's
    range, GT's own range where the oracle refuses). Evaluator-only: it reads the truth through the oracle."""
    gt = list(sm.iter_patients(cohort, {}, NORM, series=True, base=gc, counts={}))
    t = starts(e0.oracle_patients(cohort, gt, {}))
    catalogue = cohort['concepts']
    out = []
    for patient in gtk_patients:
        pid = patient['patient_id']
        events = [({**e, 'start': t[pid][e['event_id']]}
                   if e['kind'] == 'mention' and catalogue.get(e['concepts'][0], {}).get('kind') == 'phenotype' else e)
                  for e in patient['events']]
        out.append({**patient, 'events': events})
    return out


def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = e0.requests_of(cohort_path, node)
    layers, stage_counts = em.layers_of(cohort)
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(em.plan_seed(seed)), 'arms': {}, 'snapshots': {},
           'oracle_refusals': {}, 'link_counts': {},
           'layers': {k: {'layer_sha256': v['layer_sha256'], 'mentions': v['header']['mention_count']}
                      for k, v in layers.items()},
           'concepts_stage': stage_counts}
    snapshots, linked, provenances = {}, {}, {}
    for arm, spec in ARM_SPEC.items():
        root = Path(tmp) / f'store-{seed}-{arm}'
        if spec is None:
            snapshot = e0.build_arm(cohort, root, arm, out['oracle_refusals'])
        elif spec[2]:
            patients, provenance, counts = linked_patients(cohort, layers[spec[0]], spec[1])
            snapshot = build_from(cohort, root, patients, provenance)
            out['link_counts'][arm] = dict(sorted(counts.items()))
            if arm in GOLD_ARMS:
                linked[arm] = patients
            provenances[arm] = provenance
        else:
            snapshot = em.build_layer_arm(cohort, root, layers[spec[0]], spec[1])
        out['snapshots'][arm] = Path(snapshot).name
        out['arms'][arm] = e0.match_arm(snapshot, cohort, asked['cases'])
        snapshots[arm] = snapshot
    patients = phenotype_counterfactual(cohort, linked['GTK'])
    snapshot = build_from(cohort, Path(tmp) / f'store-{seed}-{COUNTERFACTUAL}', patients, {
        **provenances['GTK'], 'mention_time': 'E3b counterfactual: GTK with each phenotype mention at its truth event day'})
    out['snapshots'][COUNTERFACTUAL] = Path(snapshot).name
    out['arms'][COUNTERFACTUAL] = e0.match_arm(snapshot, cohort, asked['cases'])
    out['containment'], out['containment_violations'] = containment(cohort, linked)
    out['world'] = world_classes(cohort, snapshots, asked['cases'], layers, out['arms'])
    out['gap'] = gap_decomposition(cohort, snapshots, asked['cases'], out['arms'])
    out['page_linking'] = page_linking(cohort, cohort_path, node)
    out['cohort_sha256'] = hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    return out


# The world classification: E1c's classifiers over this tool's arms.

def world_classes(cohort, snapshots, cases, layers, arms_run):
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
            bad = {pid: r for pid, r in mine.items() if em.unconfirmed(r, theirs[pid])}
            out[arm][name] = {}
            if not bad:
                continue
            bound = em.exact_bindings(snapshots[arm], cohort, case)
            for pid, r in bad.items():
                out[arm][name][pid] = em.classify_result(pid, truth[pid], ancestors, e0.claim_type(r), bound.get(pid, {}),
                                                         theirs[pid]['status'], arm_notes, gold_notes, r['status'])
    return out


# The remaining gap: where T is `exact` and GTK is not (an evaluator: it reads the truth through T).

GAP_CLASSES = ('phenotype', 'gene', 'medication_diagnosis', 'nil_or_ambiguous', 'coded_only_evidence')


def gap_class(decision):
    """The class of a mention GTK leaves wider than T: `nil_or_ambiguous` (the linker did not link it), else by the kind of
    its concept: `phenotype` or `gene` (linked or not, recorded and never timed by design), else `medication_diagnosis`
    (linkable: timed, yet still wider than the truth day)."""
    if decision['status'] in ('nil', 'ambiguous'):
        return 'nil_or_ambiguous'
    if decision['kind'] in ('phenotype', 'gene'):
        return decision['kind']
    return 'medication_diagnosis'


def gap_decomposition(cohort, snapshots, cases, arms_run):
    """For each stated template, every result where T is `exact` and GTK is not, attributed to the classes of the letter
    mentions that GTK leaves strictly wider than T (T inside GTK's range, not equal; GTK's range is the linker's decision on the
    `normalised_v1` conversion) and that bear on the step: a mention of the patient whose concept equals, or is an ancestor
    or a descendant of, the concept of any event T's `exact` binds (a bound mention, which GTK may leave wide, or a rival
    mention that could be the step's earlier occurrence and so keeps GTK from `exact`). A result with no such mention rests
    on `coded_only_evidence`. A result may have several classes (counted in each, and as a combination). Deterministic: the
    classes come from the linker's decisions and the bound events' concepts, nothing else."""
    catalogue, ancestors = cohort['concepts'], si.ancestor_closure(cohort['concepts'])
    raw = {p['patient_id']: p for p in cohort['patients']}
    gt = list(sm.iter_patients(cohort, {}, NORM, series=True, base=gc, counts={}))
    t_start = starts(e0.oracle_patients(cohort, gt, {}))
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
        t, k = arms_run['T'][name]['results'], arms_run['GTK'][name]['results']
        gap = [pid for pid, r in t.items() if r['status'] == 'exact' and k[pid]['status'] != 'exact']
        found = {'results': len(gap), 'among_candidates': len(set(gap) & set(arms_run['GTK'][name]['with_candidate'])),
                 'by_class': {c: 0 for c in GAP_CLASSES}, 'by_combination': {}, 'examples': [],
                 'closed_by_phenotype_counterfactual': sum(arms_run[COUNTERFACTUAL][name]['results'][pid]['status'] == 'exact'
                                                           for pid in gap)}
        bound = em.exact_bindings(snapshots['T'], cohort, case) if gap else {}
        for pid in gap:
            step = {concept_of[(pid, str(e))] for e in bound.get(pid, {}).values() if (pid, str(e)) in concept_of}
            classes, mentions = set(), []
            for event_id in mentions_of.get(pid, ()):
                d, mine = decided[(pid, event_id)], t_start[pid][event_id]
                if inside(mine, d['start']) and mine != d['start'] and any(
                        related(concept_of[(pid, event_id)], c) for c in step):
                    classes.add(gap_class(d))
                    mentions.append({'event_id': event_id, 'kind': d['kind'], 'status': d['status'], 'timed': d['timed']})
            classes = sorted(classes) or ['coded_only_evidence']
            for c in classes:
                found['by_class'][c] += 1
            key = ' + '.join(classes)
            found['by_combination'][key] = found['by_combination'].get(key, 0) + 1
            if len(found['examples']) < 3:
                found['examples'].append({'patient_id': pid, 'classes': classes, 'mentions': mentions[:4]})
        out[name] = found
    return out


# The page's linking against E3a's, scored against `truth_event_id` (an evaluator: it reads the truth).

def page_view(cohort_path, node):
    with tempfile.TemporaryDirectory(prefix='e3b-view-') as tmp:
        out = Path(tmp) / 'view.json'
        subprocess.run([node, str(ROOT / PAGE_SCRIPT), 'view', '--cohort', str(cohort_path), '--output', str(out)],
                       check=True, cwd=ROOT, capture_output=True)
        return json.loads(out.read_text(encoding='utf-8'))


def page_holders(view):
    """{patient_id: {'record#i': the record ids of the page's item that holds the mention}}."""
    return {pid: {m: it['records'] for it in v['items'] for m in it['mentions']} for pid, v in view.items()}


def accuracy(held_truth_ids, tid):
    """pure when every held record carries the mention's truth event, partial when some do, else wrong."""
    return 'pure' if held_truth_ids == {tid} else 'partial' if tid in held_truth_ids else 'wrong'


def compare_linking(cohort, view):
    """Per present mention both sides know: E3a's decision and the page's item, each scored against the truth. A mention the
    scorer refuses by name (E0b's `truth_event`) is counted and left out."""
    ancestors = si.ancestor_closure(cohort['concepts'])
    codes, catalogue = si._codes(cohort), cohort['concepts']
    holders = page_holders(view)
    out = Counter()
    for patient in sorted(cohort['patients'], key=lambda p: p['patient_id']):
        pid = patient['patient_id']
        converted, _ = sm.convert_patient(patient, codes, D30, False, si, {})
        found = {d['event_id']: d for d in lk.decisions(patient, converted, catalogue, ancestors)}
        records = {r['record_id']: r for r in patient['records']}
        coded_truth = {rid: r.get('truth_event_id') for rid, r in records.items() if r['kind'] != 'note'}
        on_page = holders[pid]
        by_source = {(r['source'], r['record_id']): r for r in patient['records']}
        event_truth = {e['event_id']: by_source[(e['evidence']['source'], e['evidence']['record_id'])].get('truth_event_id')
                       for e in converted['events'] if e['kind'] != 'mention'}
        for event_id, d in found.items():
            record_id, i = event_id.split('/', 1)[1].split('#m')
            key = f'{record_id}#{i}'
            if key not in on_page:
                out['only_e3a'] += 1
                continue
            out['joined'] += 1
            try:
                tid = e0.truth_event(patient, records[record_id], int(i), ancestors)['event_id']
            except e0.Refused:
                out['refused'] += 1
                continue
            page = on_page[key]
            kind = d['kind']
            # E3a's side: linked (timed or recorded), ambiguous, nil, unsupported.
            mine = d['status']
            targets = {t.split('/', 1)[1] for t in d['targets']}
            # The page's side: a happening with records, or a mention-only happening.
            if page:
                p_acc = accuracy({coded_truth[r] for r in page if r in coded_truth}, tid)
                out[f'page_linked_{p_acc}'] += 1
                out[f'page_linked_{p_acc}_{kind}'] += 1
            else:
                exists = any(t == tid for t in coded_truth.values())
                p_acc = 'spoken_record_exists' if exists else 'spoken_correct'
                out[f'page_{p_acc}'] += 1
            if mine == 'linked':
                m_acc = accuracy({coded_truth[r] for r in targets if r in coded_truth}, tid)
                out[f'e3a_linked_{m_acc}'] += 1
                out[f"e3a_{'timed' if d['timed'] else 'recorded'}_{m_acc}"] += 1
            elif mine in ('nil', 'ambiguous'):
                has = any(event_truth[e['event_id']] == tid for e in converted['events'] if e['kind'] in lk.TARGETS[kind])
                m_acc = ('nil_correct' if not has else 'nil_record_exists') if mine == 'nil' else 'ambiguous'
                out[f'e3a_{m_acc}'] += 1
            else:
                m_acc = 'unsupported'
                out['e3a_unsupported'] += 1
            # agreement
            if mine == 'linked' and page:
                same = bool(targets & set(page))
                out['agree_both_linked_same_happening' if same else 'differ_both_linked_different_happening'] += 1
                if d['timed']:
                    out['timed_same_happening' if same else 'timed_different_happening'] += 1
                    out[f'page_on_e3a_timed_{p_acc}'] += 1
            elif mine == 'linked':
                out['differ_e3a_linked_page_spoken'] += 1
                if d['timed']:
                    out['timed_page_spoken'] += 1
            elif page:
                out[f'differ_page_linked_e3a_{mine}'] += 1
                out[f'page_on_e3a_{mine}_{p_acc}'] += 1
            else:
                out[f'agree_both_unlinked_e3a_{mine}'] += 1
    return dict(sorted(out.items()))


def page_linking(cohort, cohort_path, node):
    return compare_linking(cohort, page_view(cohort_path, node))


# Figures: E1c's, over this tool's ladder.

def stage_nodes(arm):
    return {'GT': [('timing', 'GT')], 'GK': [('linking', 'GK')],
            'GTK': [('timing', 'GT'), ('linking', 'GTK')],
            'X': [('concepts', 'X1'), ('assertion_experiencer', 'X')],
            'XT': [('concepts', 'X1'), ('assertion_experiencer', 'X'), ('timing', 'XT')],
            'XK': [('concepts', 'X1'), ('assertion_experiencer', 'X'), ('linking', 'XK')],
            'XTK': [('concepts', 'X1'), ('assertion_experiencer', 'X'), ('timing', 'XT'), ('linking', 'XTK')]}[arm]


def result_in(run, arm, name, pid):
    return run['arms'][arm][name]['results'][pid]


def localise_moves(runs, name, arm, base='G'):
    """Every result of `arm` whose status differs from `base`'s, attributed to the first stage of the arm's path at which
    it differs from `base`'s (`base` G: the path from G; GT: pass `base='GT'` for the arms that extend it: GTK, XTK)."""
    nodes = stage_nodes(arm)
    stages, moved, matrix, every = Counter(), 0, Counter(), Counter()
    unlocalised, examples, undone = 0, [], Counter()
    for seed, run in runs.items():
        with_candidate = set(run['arms'][arm][name]['with_candidate'])
        for pid, g in run['arms'][base][name]['results'].items():
            final = e0.status_of(result_in(run, arm, name, pid))
            before = e0.status_of(g)
            every[f'{before} -> {final}'] += 1
            if pid in with_candidate:
                matrix[f'{before} -> {final}'] += 1
            if final == before:
                first = next((s for s, node in nodes[:-1] if e0.status_of(result_in(run, node, name, pid)) != before), None)
                if first:
                    undone[first] += 1
                continue
            moved += 1
            found = next((s for s, node in nodes if e0.status_of(result_in(run, node, name, pid)) != before), None)
            if found is None or e0.status_of(result_in(run, nodes[-1][1], name, pid)) != final:
                unlocalised += 1
                continue
            stages[found] += 1
            if len(examples) < 5:
                examples.append({'seed': seed, 'patient_id': pid, 'stage': found, base: before, arm: final})
    return {'moved': moved, 'by_stage': {s: stages.get(s, 0) for s in STAGES}, 'unlocalised': unlocalised,
            'moves_undone': {s: undone.get(s, 0) for s in STAGES[:-1]},
            'candidate_transitions': dict(sorted(matrix.items())), 'all_transitions': dict(sorted(every.items())),
            'examples': examples}


def not_borne_out(runs, name, arm):
    """E1c's `not_borne_out` over this ladder: the results of `arm` that T does not bear out, by kind of claim and status
    pair, each localised to the first stage of the arm's path at which the result is not borne out (`gold` for G)."""
    kinds, pairs, stages, examples, total, among = Counter(), Counter(), Counter(), [], 0, 0
    claims, world, world_by_stage = Counter(), Counter(), Counter()
    for seed, run in runs.items():
        with_candidate = set(run['arms'][arm][name]['with_candidate'])
        for pid, r in run['arms'][arm][name]['results'].items():
            t = result_in(run, 'T', name, pid)
            kind = e0.claim_type(r)
            if kind:
                claims[kind] += 1
            if not em.unconfirmed(r, t):
                continue
            total += 1
            among += pid in with_candidate
            kinds[kind or 'other'] += 1
            pairs[f'{e0.status_of(r)} vs T {e0.status_of(t)}'] += 1
            stage = 'gold' if arm == 'G' else next(
                (s for s, node in stage_nodes(arm) if em.unconfirmed(result_in(run, node, name, pid), t)), None)
            stages[stage or 'unlocalised'] += 1
            if arm in WORLD_ARMS:
                kind_of_world = run.get('world', {}).get(arm, {}).get(name, {}).get(pid, 'unclassified')
                world[kind_of_world] += 1
                world_by_stage[f'{stage}: {kind_of_world}'] += 1
            if len(examples) < 8:
                examples.append({'seed': seed, 'patient_id': pid, 'stage': stage, 'candidate': pid in with_candidate,
                                 arm: r, 'T': t})
    return {'not_borne_out': total, 'among_candidates': among, 'by_kind': dict(sorted(kinds.items())),
            'by_status_pair': dict(sorted(pairs.items())), 'by_stage': dict(sorted(stages.items())),
            'claims_checked': dict(sorted(claims.items())), 'against_the_world': dict(sorted(world.items())),
            'against_the_world_by_stage': dict(sorted(world_by_stage.items())), 'examples': examples}


def against_T(runs, name, arm):
    """E1c's T -> arm matrix and undercount directions, localised over this ladder."""
    every, matrix = Counter(), Counter()
    tests = {'t_decided_x_undecided': lambda r, t: e0.decided(t) is not None and e0.decided(r) is None,
             't_none_x_possible': lambda r, t: t['status'] == 'none' and r['status'] == 'possible',
             't_none_x_exact': lambda r, t: t['status'] == 'none' and r['status'] == 'exact',
             't_exact_x_none': lambda r, t: t['status'] == 'exact' and r['status'] == 'none'}
    found = {k: {'total': 0, 'by_stage': Counter()} for k in tests}
    for run in runs.values():
        with_candidate = set(run['arms'][arm][name]['with_candidate'])
        for pid, r in run['arms'][arm][name]['results'].items():
            t = result_in(run, 'T', name, pid)
            every[f'{e0.status_of(t)} -> {e0.status_of(r)}'] += 1
            if pid in with_candidate:
                matrix[f'{e0.status_of(t)} -> {e0.status_of(r)}'] += 1
            for k, test in tests.items():
                if test(r, t):
                    found[k]['total'] += 1
                    stage = next((s for s, node in stage_nodes(arm) if test(result_in(run, node, name, pid), t)), None)
                    found[k]['by_stage'][stage or 'unlocalised'] += 1
    return {'candidate_matrix_T_to_arm': dict(sorted(matrix.items())), 'all_matrix_T_to_arm': dict(sorted(every.items())),
            **{k: {'total': v['total'], 'by_stage': dict(sorted(v['by_stage'].items()))} for k, v in found.items()}}


def timings(runs, names):
    return {arm: round(sum(run['arms'][arm][n]['seconds'] for run in runs.values() for n in names), 3) for arm in ARMS}


def refusal_check(runs):
    refusals = [r['refusals'] for r in runs.values()]
    return {'refusals': refusals[0], 'expected': e0.EXPECTED_REFUSALS, 'met': all(r == e0.EXPECTED_REFUSALS for r in refusals)}


def pooled(runs, key):
    return dict(sorted(sum((Counter(r[key]) for r in runs.values()), Counter()).items()))


def link_totals(runs):
    """{arm: link counts pooled over cohorts} and, per arm, whether every cohort has more than 0 timed links."""
    out, every = {}, {}
    for arm in ('GK', 'GTK', 'XK', 'XTK'):
        out[arm] = dict(sorted(sum((Counter(r['link_counts'][arm]) for r in runs.values()), Counter()).items()))
        every[arm] = all(r['link_counts'][arm].get('timed_medication', 0) + r['link_counts'][arm].get('timed_diagnosis', 0) > 0
                         for r in runs.values())
    return out, every


def gap_totals(runs):
    """The gap decomposition pooled over cohorts, per template (examples keep the first three, with their seed)."""
    out = {}
    for n in STATED:
        total = {'results': 0, 'among_candidates': 0, 'closed_by_phenotype_counterfactual': 0, 'by_class': Counter(), 'by_combination': Counter(), 'examples': []}
        for seed, run in runs.items():
            g = run['gap'][n]
            total['results'] += g['results']
            total['among_candidates'] += g['among_candidates']
            total['closed_by_phenotype_counterfactual'] += g['closed_by_phenotype_counterfactual']
            total['by_class'].update(g['by_class'])
            total['by_combination'].update(g['by_combination'])
            total['examples'].extend({'seed': seed, **e} for e in g['examples'][:3 - len(total['examples'])])
        out[n] = {**total, 'by_class': {c: total['by_class'].get(c, 0) for c in GAP_CLASSES},
                  'by_combination': dict(sorted(total['by_combination'].items()))}
    return out


def page_totals(runs):
    total = pooled(runs, 'page_linking')
    joined = total.get('joined', 0) - total.get('refused', 0)
    agree = total.get('agree_both_linked_same_happening', 0) + total.get('agree_both_unlinked_e3a_nil', 0) \
        + total.get('agree_both_unlinked_e3a_ambiguous', 0) + total.get('agree_both_unlinked_e3a_unsupported', 0)
    total['scored_mentions'] = joined
    total['agreement_share'] = round(agree / joined, 4) if joined else None
    return total


def build_report(runs, declared, extension, used):
    names = STATED + CODED
    templates = {n: {arm: e0.tally(runs, n, arm) for arm in SHOWN} for n in names}
    for n in names:
        for arm in SHOWN:
            templates[n][arm].pop('seconds')
    floor = {arm: {'candidates': sum(templates[n][arm]['candidates'] for n in CODED),
                   'unresolved': sum(templates[n][arm]['unresolved'] for n in CODED),
                   'exact': sum(templates[n][arm]['exact'] for n in CODED)} for arm in SHOWN}
    usefulness = {n: {arm: {'candidates': templates[n][arm]['candidates'], 'unresolved': templates[n][arm]['unresolved'],
                            'exact': templates[n][arm]['exact'], **templates[n][arm]['distinct_child_types'],
                            'without_C001': templates[n][arm]['without_C001'], 'statuses': templates[n][arm]['statuses']}
                      for arm in SHOWN} for n in STATED}
    moves = {n: {arm: localise_moves(runs, n, arm) for arm in AGAINST_G} for n in STATED}
    moves_gt = {n: {arm: localise_moves(runs, n, arm, 'GT') for arm in ('GTK', 'XTK')} for n in STATED}
    transitions_gt = {n: {arm: {k: localise_moves(runs, n, arm, 'GT')[k] for k in ('moved', 'candidate_transitions')}
                          for arm in ('GK', 'GTK', 'XT', 'XTK')} for n in STATED}
    contradicted = {n: {arm: not_borne_out(runs, n, arm) for arm in CONTRADICTORS} for n in STATED}
    matrices = {n: {arm: against_T(runs, n, arm) for arm in EXTRACTED} for n in STATED}
    undone = {n: {arm: moves[n][arm]['moves_undone'] for arm in AGAINST_G} for n in STATED}
    world_total = {arm: dict(sum((Counter(contradicted[n][arm]['against_the_world']) for n in STATED), Counter()))
                   for arm in WORLD_ARMS}
    cohort_candidates = {str(seed): {'coded_only': sum(len(run['arms']['G'][n]['with_candidate']) for n in CODED),
                                     'stated': sum(len(run['arms']['G'][n]['with_candidate']) for n in STATED)}
                         for seed, run in runs.items()}
    coded_bound = all(v['coded_only'] > 0 for v in cohort_candidates.values())
    stated_bound = all(v['stated'] > 0 for v in cohort_candidates.values())
    links, links_every_cohort = link_totals(runs)
    moved = sum(moves[n][a]['moved'] for n in STATED for a in AGAINST_G)
    unlocalised = sum(moves[n][a]['unlocalised'] for n in STATED for a in AGAINST_G)
    clean = {arm: sum(contradicted[n][arm]['not_borne_out'] for n in STATED) for arm in RULED_CLEAN}
    checked = {arm: dict(sum((Counter(contradicted[n][arm]['claims_checked']) for n in STATED), Counter()))
               for arm in RULED_CLEAN}
    control = {n: {arm: em.identity(runs, [n], 'G', arm) for arm in ARMS if arm != 'G'} for n in CODED}  # GTKP included: it changes mentions only (review re-check)
    violations = sum(len(r['containment_violations']) for r in runs.values())
    containment_total = pooled(runs, 'containment')
    extracted_by_kind = {arm: {k: sum(contradicted[n][arm]['by_kind'].get(k, 0) for n in STATED)
                               for k in ('exact', 'complete_none', 'relaxed', 'other')} for arm in EXTRACTED}
    page = page_totals(runs)
    gap = gap_totals(runs)
    for run in runs.values():  # the per-patient results served the figures above; the report keeps the digests
        for arm in ARMS:
            for n in names:
                run['arms'][arm][n].pop('results')
                run['arms'][arm][n].pop('with_candidate')
    time = timings(runs, names)
    for run in runs.values():
        for arm in ARMS:
            for n in names:
                run['arms'][arm][n].pop('seconds')
    ruled = {
        'oracle_sound_for_gold_and_linked': {
            'results_not_borne_out': clean, 'claims_checked': checked,
            'soundness_and_nesting_violations': violations, 'premise': containment_total,
            'met': all(v == 0 for v in clean.values()) and all(sum(c.values()) > 0 for c in checked.values())
            and violations == 0},
        'coded_only_identical': {'identical': control, 'coded_only_candidates_per_cohort_above_0': coded_bound,
                                 'met': all(all(v.values()) for v in control.values()) and coded_bound},
        'templates_answered': refusal_check(runs),
        'lower_bounds': {'stated_candidates_per_cohort_above_0': stated_bound,
                         'timed_links_per_cohort_above_0': links_every_cohort,
                         'met': stated_bound and all(links_every_cohort[a] for a in ('GK', 'GTK'))},
    }
    consistency = {'moved': moved, 'unlocalised': unlocalised, 'met': unlocalised == 0}
    report = {
        'profile': PROFILE, 'declared_seeds': list(declared), 'extension_seeds': list(extension), 'seeds_used': list(used),
        'extractor': engine2.header(), 'ruled': ruled, 'consistency': consistency,
        'reported': {'usefulness': usefulness, 'coded_only_floor': floor, 'moves_against_G': moves,
                     'moves_against_GT': moves_gt, 'transitions_against_GT': transitions_gt,
                     'not_borne_out_by_T': contradicted, 'not_borne_out_by_kind': extracted_by_kind,
                     'not_borne_out_against_the_world': world_total, 'T_to_arm_matrices': matrices,
                     'moves_undone_at_a_later_stage': undone, 'candidates_per_cohort': cohort_candidates,
                     'link_counts': links, 'page_rule5_against_linked_v1': page,
                     'gap_T_exact_GTK_not': gap,
                     'linked_arms_world_diagnostic': {
                         'results_not_borne_out': {a: sum(contradicted[n][a]['not_borne_out'] for n in STATED) for a in LINKED_GOLD},
                         'against_the_world': {a: world_total[a] for a in LINKED_GOLD},
                         'false_in_world': {a: world_total[a].get('false_in_world', 0) for a in LINKED_GOLD},
                         'every_failure_classified': all(sum(world_total[a].values()) == sum(
                             contradicted[n][a]['not_borne_out'] for n in STATED) for a in LINKED_GOLD)},
                     'oracle_refusals': pooled(runs, 'oracle_refusals'),
                     'concepts_stage': pooled(runs, 'concepts_stage')},
        'templates': templates,
        'per_seed': {str(s): {k: r[k] for k in ('cohort_sha256', 'snapshots', 'layers', 'concepts_stage', 'link_counts',
                                                'containment', 'containment_violations', 'page_linking', 'gap', 'arms')}
                     for s, r in runs.items()},
        'artifacts': artifacts(), 'contains_patient_level_data': False,
    }
    report['met_ruled_items'] = all(v['met'] for v in ruled.values())
    report['result_sha256'] = result_digest(report)
    report['timings_seconds'] = {'note': 'wall time of the matches, summed over seeds and templates; not part of result_sha256',
                                 'by_arm': time}
    return report


result_digest = em.result_digest


def arms(args):
    node = args.node or os.environ.get('NODE', 'node')
    runs, used = {}, []
    declared = seeds_of(args.seeds) if args.seeds else ARM_SEEDS
    extension = () if args.extend == 'none' else seeds_of(args.extend) if args.extend else ARM_EXTEND
    extended = []
    with tempfile.TemporaryDirectory(prefix='e3b-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            exact = lambda a: sum(runs[seed]['arms'][a][e0.STATED[3]]['results'][p]['status'] == 'exact'  # noqa: E731
                                  for p in runs[seed]['arms'][a][e0.STATED[3]]['with_candidate'])
            print(f'seed {seed}: ' + ', '.join(f'{a} {exact(a)}' for a in ('G', 'GT', 'GK', 'GTK', 'T'))
                  + ' exact (blank, stated)', file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        count = lambda n: sum(len(runs[s]['arms']['GT'][n]['with_candidate']) for s in used)  # noqa: E731
        for seed in extension:
            if not any(count(n) < MINIMUM for n in STATED):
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
            f"{a} {u['usefulness'][n][a]['exact']}" for a in SHOWN) + '; unresolved types ' + ', '.join(
            f"{a} {u['usefulness'][n][a]['types_unresolved']}" for a in ('G', 'GTK', 'T')), file=sys.stderr)
    print('results not borne out by T: ' + ', '.join(
        f"{a} {sum(u['not_borne_out_by_T'][n][a]['not_borne_out'] for n in STATED)}" for a in CONTRADICTORS), file=sys.stderr)
    print('against the world (GK, GTK and the X arms): ' + json.dumps(u['not_borne_out_against_the_world']), file=sys.stderr)
    print('premise: ' + json.dumps(r['oracle_sound_for_gold_and_linked']['premise']), file=sys.stderr)
    print('gap (T exact, GTK not): ' + json.dumps({n.split(',')[0]: [g['results'], g['by_class'], g['by_combination']] for n, g in u['gap_T_exact_GTK_not'].items()}), file=sys.stderr)
    print('page rule 5 vs linked_v1: ' + json.dumps(u['page_rule5_against_linked_v1']), file=sys.stderr)


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


# Latency, structurally.

def importers(root=ROOT):
    """The files outside tests and the E1, E3 tools that import `e3_measure`, and outside the linker's own users that import
    `mention_link` or `e3_evaluate` (E3a's check, kept)."""
    import ast
    names = ('mention_link', 'e3_evaluate', 'e3_measure')
    allowed = {'tools/e3_measure.py', 'tools/e3_evaluate.py', 'patterns/mention_link.py'}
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


def merge_base():
    """`git merge-base HEAD origin/main`, or None (with the reason) when `origin/main` is not available."""
    run = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=ROOT, capture_output=True, text=True)
    if run.returncode or not run.stdout.strip():
        return None, 'origin/main is not available in this clone'
    return run.stdout.strip(), None


def changed_since(base):
    run_git = lambda *a: subprocess.run(['git', *a], cwd=ROOT, check=True, capture_output=True, text=True).stdout  # noqa: E731
    return sorted(set(run_git('diff', '--name-only', base).split())
                  | set(run_git('ls-files', '--others', '--exclude-standard').split()))


def structure_report(base=None):
    reason = None
    if base is None:
        base, reason = merge_base()
    found = importers()
    if base is None:
        # The ruled job needs the merge base: without it the structure result is not met (never the importer check alone).
        return {'base': None, 'skipped': reason, 'importers': found, 'met': False}
    changed = changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers': found, 'met': not stray and not found}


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
