#!/usr/bin/env python3
"""E1c's measurement: the end-to-end arms with extracted mentions (decision log, E1c), over E0b's tooling.

    python tools/e1_measure.py arms [--seeds 6501-6530] [--extend 6531-6570|none] [--output FILE] [--node NODE]
    python tools/e1_measure.py same A.json B.json          # reproducibility: two reports' results are byte-identical
    python tools/e1_measure.py structure [--base REF]      # latency, structurally: what the branch touches and who imports

`--seeds` accepts `page` (the page's cohort, the generator's default seed) beside numbers and ranges. This module imports
`tools/e0_measure.py` and edits none of E0b's, E1a's, E1b's or E1b2's files. E1c measures a rule-based extractor that is
NOT shipped (E1b2 missed its rule 4): the extracted arms are measured arms, never a page or build path.

Stores per cohort (each built as `store_parity.build` builds the page's store: the converter emitting series, through D38's
gene wrapper; every layer arm through `patterns/mention_layer`, E1a's path, never another route):
  G    gold mentions, D30 timing (`store_parity.build` itself, today's)
  GT   gold, `normalised_v1`                              (E0b's GT)
  T    GT with each mention at its truth event's day       (E0b's oracle; this tool only, no page or build loads it)
  GL   the gold layer (`e1_gold_layer.gold_layer`) through the layer path, D30       (E1a's identity, end to end: = G)
  GLT  the gold layer, `normalised_v1`                                              (= GT)
  X    extracted by E1b2's ruled extractor, D30 timing
  XT   extracted, `normalised_v1`
  X1   the localisation stage "concepts": X's mentions with the assertion and experiencer of the gold mention of the same
       concept that overlaps them (an extracted mention with none keeps its own reading and is counted), D30
  X1T  the same, `normalised_v1`
  C    coded only (the floor): the coded-only templates, under every store above.

Localisation ladder. The stages are `concepts` (X1), `assertion_experiencer` (X) and `timing` (XT), applied in that order and
cumulatively, so a result that moves against G is attributed to the first stage at which it moves. An arm's path from G keeps
the stages the arm differs from G in: GT: timing; X1: concepts; X: concepts, assertion_experiencer; X1T: concepts, timing;
XT: all three. The stages are cumulative, so this localises; it does not prove (`stage_nodes`).

Truth oracle T, and what "not borne out" means. A result of an arm is *not borne out by T* when
`e0_measure.transition_ok(arm result, T result)` fails: a decided claim of the arm (`exact`, a complete `none`, a relaxed result)
that T does not bear out. For G and GT this is E0b's contradiction, whose premise holds (the smaller store holds the same events,
each narrower), so it is ruled at 0. For X, which invents and drops events, the premise fails: T is not world truth, so the
figure is *not a contradiction count* and is reported with no bar, by kind of claim and by status pair, each localised to the
first stage of its path at which the result is not borne out. Three further reported views correct for that:
  - the world classification: each extracted result not borne out is classified against the generator's truth (this evaluator
    reads it; no arm's build does). For an `exact`, each mention it binds: `false_in_world` (no truth event of the patient
    carries its concept, or a gold mention of that concept overlapping it says absent, hypothetical, possible or family),
    `concept_true_somewhere` (no gold mention overlaps it, but a truth event of the patient carries the concept: true by the text,
    unannotated by gold), `gold_supported` (a gold present-patient mention overlaps it). A result is `false_in_world` if any
    bound mention is, else `concept_true_somewhere` if any is, else `gold_supported_only` (T disagrees for another reason: a dropped
    or mistimed event), and `dropped_event` if it binds no mention at all (the `exact` rests on coded evidence, and T, whose gold
    mentions are true events, finds an earlier or other event the extractor dropped). A `none` where T has a match is
    `missed_by_extractor`. A truth event of the concept is looked for
    anywhere in the patient's life, not inside the step's window: `concept_true_somewhere` says the concept is true of the
    patient at some time, not that the step holds in its window, and the classification does not check timing. A result
    whose index window (excluded or not) differs from T's is `excluded_differs`;
  - the full status matrix T -> arm per template and arm, with the undercount directions (`t_decided_x_undecided`,
    `t_none_x_possible`: an invented finding turning a correct `none` into `possible`) localised to a stage;
  - the moves against G that appear at an intermediate stage and are undone later (`moves_undone`).
An unmatched extracted mention (no gold mention of its concept overlaps it) keeps its own reading in X1, so its own assertion
errors (a test order read as present) land in stage `concepts`, not in `assertion_experiencer`.

Synthetic data only; the report holds counts and, for a contradiction, identifiers of generated cohorts (no patient data).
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
import e1_gold_layer as gl  # noqa: E402
import extract_mentions2 as xm2  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import store_conditions as sc  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

PROFILE = 'e1c-end-to-end-arms-1.0'
REPORT = 'verification/e1c-arms-report.json'
# E1c's fresh seeds (e1-plan section 2): arms 6501-6530, extended in order through 6570 by E0b's precedent.
ARM_SEEDS = tuple(range(6501, 6531))
ARM_EXTEND = tuple(range(6531, 6571))
PAGE = 'page'
D30 = 'at_or_before_letter'
NORM = sm.NORMALISED
# arm: (concepts, timing). `concepts` is gold, ext_concepts (assertion and experiencer from gold) or full.
LAYER_ARMS = {'GL': ('gold', D30), 'GLT': ('gold', NORM), 'X1': ('ext_concepts', D30), 'X1T': ('ext_concepts', NORM),
              'X': ('full', D30), 'XT': ('full', NORM)}
ARMS = ('G', 'GT', 'GL', 'GLT', 'X1', 'X1T', 'X', 'XT', 'T')
SHOWN = ('G', 'GT', 'X1', 'X', 'X1T', 'XT', 'T')          # the arms of the usefulness figures
AGAINST_G = ('GT', 'X1', 'X', 'X1T', 'XT')                # the arms whose moves against G are localised
CONTRADICTORS = ('G', 'GT', 'X1', 'X', 'X1T', 'XT')       # the arms scored against T
RULED_CLEAN = ('G', 'GT')                                 # ruled at 0 results not borne out by T
EXTRACTED = ('X1', 'X', 'X1T', 'XT')
STAGES = ('concepts', 'assertion_experiencer', 'timing')
MINIMUM = e0.MINIMUM
STATED, CODED = e0.STATED, e0.CODED
# Every file of the extractor binds the report (code, lexicon, additions, medspaCy rules, pins), so a lexicon change stales it.
EXTRACTOR_FILES = tuple(sorted(f.relative_to(ROOT).as_posix() for d in ('tools/extraction', 'tools/extraction2')
                               for f in (ROOT / d).rglob('*') if f.is_file() and '__pycache__' not in f.parts
                               and f.suffix != '.pyc'))
ARTIFACTS = tuple(sorted(set(e0.ARTIFACTS) | set(EXTRACTOR_FILES) | {
    'tools/e1_measure.py', 'tools/e1_gold_layer.py', 'tools/extract_mentions2.py', 'patterns/mention_layer.py',
    'schemas/mention-layer-1.0.schema.json'}))
# Latency is structural (rule 7): E1c may change only these paths from its base, and no module outside `tools/` imports the
# layer path or this tool.
# `patterns/test_mention_layer.py`: two entries added to E1a's import allow-list (coordinator's decision, 2026-12-01, on E1b's and
# E1b2's precedent); no other change to it.
# patterns/test_synthetic_mentions.py: its import allow-list gains this tool, as E1b and E1b2 added theirs (CI caught it, 2026-12-01).
ALLOWED_CHANGES = ('tools/e1_measure.py', 'tools/test_e1_measure.py', 'patterns/test_mention_layer.py',
                   'patterns/test_synthetic_mentions.py',
                   # brought in from main by the merge, not changed by E1c: the provenance gate fix (#202)
                   'tools/check_report_provenance.py', 'tools/test_report_provenance.py',
                   '.github/workflows/execution-store.yml',
                   'docs/decisions/engine-increment-log.md', REPORT)
BASE = '4b33b21'


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def seeds_of(text):
    """`e0.seeds_of`, with `page` for the page's cohort."""
    out = []
    for part in text.split(','):
        out.extend([e0.COMMITTED] if part == PAGE else e0.seeds_of(part))
    return tuple(out)


def plan_seed(seed):
    import generate as g
    return g.SEED if seed == e0.COMMITTED else int(seed)


# The layers.

def overlap(a, b):
    return min(a[1], b[1]) - max(a[0], b[0])


def concepts_layer(cohort, gold, extracted):
    """The stage `concepts`: the extracted layer's mentions with each one's assertion and experiencer replaced by those of the
    gold mention of the same concept whose span overlaps it most (ties: the earlier gold mention). An extracted mention with no
    such gold mention keeps its own reading. Returns (layer, {'mentions', 'matched', 'unmatched'}).

    This is a tool, so it may read the gold layer; the extractor never does."""
    gold_by_note = {(e['patient_id'], e['source'], e['record_id']): e['annotations'] for e in gold['notes']}
    counts = Counter()
    annotations = {}
    for entry in extracted['notes']:
        key = (entry['patient_id'], entry['source'], entry['record_id'])
        mine = []
        for m in entry['annotations']:
            best, best_overlap = None, 0
            for g in gold_by_note[key]:
                if g['concept'] == m['concept'] and overlap(g['span'], m['span']) > best_overlap:
                    best, best_overlap = g, overlap(g['span'], m['span'])
            counts['mentions'] += 1
            if best is None:
                counts['unmatched'] += 1
                mine.append(dict(m))
            else:
                counts['matched'] += 1
                mine.append({**m, 'assertion': best['assertion'], 'experiencer': best['experiencer']})
        annotations[key] = mine
    layer = ml.build_layer(cohort, annotations, 'extracted', extracted['header']['extractor'])
    ml.check_layer(cohort, layer)
    return layer, dict(counts)


def layers_of(cohort):
    """{'gold', 'extracted', 'concepts'} for a cohort, and the concept stage's matching counts."""
    gold = gl.gold_layer(cohort)
    extracted = xm2.extract_layer(cohort)
    staged, counts = concepts_layer(cohort, gold, extracted)
    return {'gold': gold, 'full': extracted, 'ext_concepts': staged}, counts


# The stores.

def build_layer_arm(cohort, root, layer, timing):
    """The snapshot of a cohort whose mentions come from `layer`, through E1a's layer path (`mention_layer`), as
    `store_parity.build` builds the page's store: series emitted by the converter, through D38's gene wrapper."""
    skipped, counts = {}, {}
    patients = list(ml.iter_patients(cohort, skipped, timing, True, gc, counts, layer))
    provenance = ml.synthetic_provenance(cohort, skipped, timing, True, gc, counts, layer)
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for p in patients:
            builder.add(p)
        return builder.finish(provenance)


def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = e0.requests_of(cohort_path, node)
    layers, stage_counts = layers_of(cohort)
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(plan_seed(seed)), 'arms': {}, 'snapshots': {},
           'oracle_refusals': {}, 'layers': {k: {'layer_sha256': v['layer_sha256'], 'mentions': v['header']['mention_count'],
                                                 'duplicate_mentions': v['header']['duplicate_mentions']}
                                             for k, v in layers.items()},
           'concepts_stage': stage_counts}
    snapshots = {}
    for arm in ARMS:
        root = Path(tmp) / f'store-{seed}-{arm}'
        if arm in LAYER_ARMS:
            concepts, timing = LAYER_ARMS[arm]
            snapshot = build_layer_arm(cohort, root, layers[concepts], timing)
        else:
            snapshot = e0.build_arm(cohort, root, arm, out['oracle_refusals'])
        out['snapshots'][arm] = Path(snapshot).name
        out['arms'][arm] = e0.match_arm(snapshot, cohort, asked['cases'])
        snapshots[arm] = snapshot
    out['world'] = world_classes(cohort, snapshots, asked['cases'], layers, out['arms'])
    out['cohort_sha256'] = hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    return out


# The world classification (an evaluator: it reads the generator's truth; no arm's build does).

def exact_bindings(snapshot, cohort, case):
    """{patient_id: the binding of its `exact` result} for one case, matched as `e0.match_arm` matches it."""
    import store_parity
    births = store_parity.birth_micros(cohort)
    windows = {pid: None if w is None else {'start': births[pid] + w['start'] * e0.MINUTE,
                                            'end': births[pid] + w['end'] * e0.MINUTE} for pid, w in case['windows'].items()}
    with es.open_store(snapshot) as store:
        result = sc.match(store, store_parity.to_micros(case['query']), windows,
                             conditions=store_parity.conditions_micros(case.get('conditions')))
    return {r['patient_id']: r.get('binding', {}) for r in result['results'] if r['status'] == 'exact'}


def classify_mention(patient, truth_events, ancestors, mention, gold_mentions):
    """`gold_supported`, `concept_true_somewhere` or `false_in_world` for one bound extracted mention (see the module docstring)."""
    near = [g for g in gold_mentions if g['concept'] == mention['concept'] and overlap(g['span'], mention['span']) > 0]
    if near:
        return 'gold_supported' if any(g['assertion'] == 'present' and g['experiencer'] == 'patient' for g in near) \
            else 'false_in_world'
    if any(e0.carries(e, mention['concept'], ancestors) for e in truth_events):
        return 'concept_true_somewhere'
    return 'false_in_world'


def classify_result(patient, truth_events, ancestors, claim, binding, t_status, notes, gold_notes, arm_status=None):
    """The class of one extracted result that T does not bear out."""
    if (arm_status == 'excluded') != (t_status == 'excluded'):
        return 'excluded_differs'
    if claim != 'exact':
        return 'missed_by_extractor' if claim == 'complete_none' else 'relaxed_unclassified'
    classes = []
    for event_id in binding.values():
        if '#m' not in str(event_id):
            continue
        record_id, i = str(event_id).split('/', 1)[1].split('#m')
        mention = notes[(patient, record_id)][int(i)]
        classes.append(classify_mention(patient, truth_events, ancestors, mention, gold_notes[(patient, record_id)]))
    if not classes:
        return 'dropped_event'
    return ('false_in_world' if 'false_in_world' in classes else 'concept_true_somewhere' if 'concept_true_somewhere' in classes
            else 'gold_supported_only')


def world_classes(cohort, snapshots, cases, layers, arms_run):
    """{arm: {case: {patient_id: class}}} for each extracted arm's results that T does not bear out (stated templates)."""
    ancestors = si.ancestor_closure(cohort['concepts'])
    truth = {p['patient_id']: p['truth']['events'] for p in cohort['patients']}
    gold_notes = {(e['patient_id'], e['record_id']): e['annotations'] for e in layers['gold']['notes']}
    out = {}
    for arm in EXTRACTED:
        notes = {(e['patient_id'], e['record_id']): e['annotations'] for e in layers[LAYER_ARMS[arm][0]]['notes']}
        out[arm] = {}
        for case in cases:
            name = case['name']
            if name not in STATED:
                continue
            mine, theirs = arms_run[arm][name]['results'], arms_run['T'][name]['results']
            bad = {pid: r for pid, r in mine.items() if unconfirmed(r, theirs[pid])}
            out[arm][name] = {}
            if not bad:
                continue
            bound = exact_bindings(snapshots[arm], cohort, case)
            for pid, r in bad.items():
                out[arm][name][pid] = classify_result(pid, truth[pid], ancestors, e0.claim_type(r), bound.get(pid, {}),
                                                      theirs[pid]['status'], notes, gold_notes, r['status'])
    return out


# Figures.

def stage_nodes(arm):
    """The path with the chain's own intermediate arms: XT's path is X1, X, XT; X1T's is X1, X1T; X's is X1, X."""
    return {'GT': [('timing', 'GT')], 'X1': [('concepts', 'X1')],
            'X': [('concepts', 'X1'), ('assertion_experiencer', 'X')],
            'X1T': [('concepts', 'X1'), ('timing', 'X1T')],
            'XT': [('concepts', 'X1'), ('assertion_experiencer', 'X'), ('timing', 'XT')]}[arm]


def result_in(run, arm, name, pid):
    return run['arms'][arm][name]['results'][pid]


def unconfirmed(a, t):
    return not e0.transition_ok(a, t)


def localise_moves(runs, name, arm):
    """Every result of `arm` whose status differs from G's, attributed to the first stage of the arm's path at which it
    differs from G's. Returns the figures and the examples."""
    stages, moved, matrix, every = Counter(), 0, Counter(), Counter()
    unlocalised, examples, undone = 0, [], Counter()
    for seed, run in runs.items():
        with_candidate = set(run['arms'][arm][name]['with_candidate'])
        for pid, g in run['arms']['G'][name]['results'].items():
            final = e0.status_of(result_in(run, arm, name, pid))
            before = e0.status_of(g)
            every[f'{before} -> {final}'] += 1
            if pid in with_candidate:
                matrix[f'{before} -> {final}'] += 1
            if final == before:
                first = next((stage for stage, node in stage_nodes(arm)[:-1]
                              if e0.status_of(result_in(run, node, name, pid)) != before), None)
                if first:
                    undone[first] += 1
                continue
            moved += 1
            found = next((stage for stage, node in stage_nodes(arm)
                          if e0.status_of(result_in(run, node, name, pid)) != before), None)
            if found is None or e0.status_of(result_in(run, stage_nodes(arm)[-1][1], name, pid)) != final:
                unlocalised += 1
                continue
            stages[found] += 1
            if len(examples) < 5:
                examples.append({'seed': seed, 'patient_id': pid, 'stage': found, 'G': before, arm: final})
    return {'moved': moved, 'by_stage': {s: stages.get(s, 0) for s in STAGES}, 'unlocalised': unlocalised,
            'moves_undone': {s: undone.get(s, 0) for s in STAGES[:2]},
            'candidate_transitions': dict(sorted(matrix.items())), 'all_transitions': dict(sorted(every.items())),
            'examples': examples}


def not_borne_out(runs, name, arm):
    """The results of `arm` that T contradicts: counted by kind of claim and by status pair, each localised to the first
    stage of the arm's path at which the result contradicts T (the stage `gold` for G and GT themselves)."""
    kinds, pairs, stages, examples, total, among = Counter(), Counter(), Counter(), [], 0, 0
    claims, world, world_by_stage = Counter(), Counter(), Counter()
    for seed, run in runs.items():
        with_candidate = set(run['arms'][arm][name]['with_candidate'])
        for pid, r in run['arms'][arm][name]['results'].items():
            t = result_in(run, 'T', name, pid)
            kind = e0.claim_type(r)
            if kind:
                claims[kind] += 1
            if not unconfirmed(r, t):
                continue
            total += 1
            among += pid in with_candidate
            kinds[kind or 'other'] += 1
            pairs[f'{e0.status_of(r)} vs T {e0.status_of(t)}'] += 1
            if arm in ('G', 'GT'):
                stage = 'gold'
            else:
                stage = next((s for s, node in stage_nodes(arm) if unconfirmed(result_in(run, node, name, pid), t)), None)
            stages[stage or 'unlocalised'] += 1
            if arm in EXTRACTED:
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
    """The full status matrix T -> arm (every patient, and among the arm's candidates) and the undercount directions, each
    localised to the first stage of the arm's path at which it holds: `t_decided_x_undecided` (T decides, the arm does not),
    `t_none_x_possible` (an invented finding turns T's `none` into `possible`), `t_none_x_exact`, `t_exact_x_none`."""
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


def identity(runs, names, left, right):
    """Whether `left`'s and `right`'s results are byte-identical in every case, patient and seed (the sha256 of the case's
    full per-patient results, bindings and witnesses included, and its candidate list)."""
    return all(run['arms'][left][n]['digest'] == run['arms'][right][n]['digest']
               and run['arms'][left][n]['with_candidate'] == run['arms'][right][n]['with_candidate']
               for run in runs.values() for n in names)


def timings(runs, names):
    return {arm: round(sum(run['arms'][arm][n]['seconds'] for run in runs.values() for n in names), 3) for arm in ARMS}


def refusal_check(runs):
    refusals = [r['refusals'] for r in runs.values()]
    return {'refusals': refusals[0], 'expected': e0.EXPECTED_REFUSALS, 'met': all(r == e0.EXPECTED_REFUSALS for r in refusals)}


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
    contradicted = {n: {arm: not_borne_out(runs, n, arm) for arm in CONTRADICTORS} for n in STATED}
    matrices = {n: {arm: against_T(runs, n, arm) for arm in EXTRACTED} for n in STATED}
    undone = {n: {arm: moves[n][arm]['moves_undone'] for arm in AGAINST_G} for n in STATED}
    world_total = {arm: dict(sum((Counter(contradicted[n][arm]['against_the_world']) for n in STATED), Counter()))
                   for arm in EXTRACTED}
    cohort_candidates = {str(seed): {'coded_only': sum(len(run['arms']['G'][n]['with_candidate']) for n in CODED),
                                     'stated': sum(len(run['arms']['G'][n]['with_candidate']) for n in STATED)}
                         for seed, run in runs.items()}
    coded_bound = all(v['coded_only'] > 0 for v in cohort_candidates.values())
    stated_bound = all(v['stated'] > 0 for v in cohort_candidates.values())
    moved = sum(moves[n][a]['moved'] for n in STATED for a in AGAINST_G)
    unlocalised = sum(moves[n][a]['unlocalised'] for n in STATED for a in AGAINST_G)
    clean = {arm: sum(contradicted[n][arm]['not_borne_out'] for n in STATED) for arm in RULED_CLEAN}
    checked = {arm: dict(sum((Counter(contradicted[n][arm]['claims_checked']) for n in STATED), Counter()))
               for arm in RULED_CLEAN}
    # The negative control: under coded only, every arm's results are G's.
    control = {n: {arm: identity(runs, [n], 'G', arm) for arm in ARMS if arm != 'G'} for n in CODED}
    layer_identity = {'GL_equals_G': identity(runs, names, 'G', 'GL'), 'GLT_equals_GT': identity(runs, names, 'GT', 'GLT')}
    extracted_by_kind = {arm: {k: sum(contradicted[n][arm]['by_kind'].get(k, 0) for n in STATED)
                               for k in ('exact', 'complete_none', 'relaxed', 'other')} for arm in EXTRACTED}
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
        'oracle_sound_for_gold': {'results_not_borne_out': clean, 'claims_checked': checked,
                                  'met': all(v == 0 for v in clean.values()) and all(
                                      sum(c.values()) > 0 for c in checked.values())},
        'coded_only_identical': {'identical': control, 'coded_only_candidates_per_cohort_above_0': coded_bound,
                                 'met': all(all(v.values()) for v in control.values()) and coded_bound},
        'gold_layer_equals_gold': {**layer_identity, 'stated_candidates_per_cohort_above_0': stated_bound,
                                   'met': all(layer_identity.values()) and stated_bound},
        'templates_answered': refusal_check(runs),
    }
    # Not a ruled item: an arm's last node is the arm, so this fails only through a bug in the tool.
    consistency = {'moved': moved, 'unlocalised': unlocalised, 'met': unlocalised == 0}
    report = {
        'profile': PROFILE, 'declared_seeds': list(declared), 'extension_seeds': list(extension), 'seeds_used': list(used),
        'extractor': engine2.header(), 'ruled': ruled, 'consistency': consistency,
        'reported': {'usefulness': usefulness, 'coded_only_floor': floor, 'moves_against_G': moves,
                     'not_borne_out_by_T': contradicted, 'not_borne_out_by_kind': extracted_by_kind,
                     'not_borne_out_against_the_world': world_total, 'T_to_arm_matrices': matrices,
                     'moves_undone_at_a_later_stage': undone, 'candidates_per_cohort': cohort_candidates,
                     'oracle_refusals': dict(sum((Counter(r['oracle_refusals']) for r in runs.values()), Counter())),
                     'concepts_stage': dict(sum((Counter(r['concepts_stage']) for r in runs.values()), Counter()))},
        'templates': templates,
        'per_seed': {str(s): {k: r[k] for k in ('cohort_sha256', 'snapshots', 'layers', 'concepts_stage', 'arms')}
                     for s, r in runs.items()},
        'artifacts': artifacts(), 'contains_patient_level_data': False,
    }
    report['met_ruled_items'] = all(v['met'] for v in ruled.values())
    report['result_sha256'] = result_digest(report)
    report['timings_seconds'] = {'note': 'wall time of the matches, summed over seeds and templates; not part of result_sha256',
                                 'by_arm': time}
    return report


def result_digest(report):
    """The sha256 of everything a rerun must reproduce: the report without its timings and its own digest."""
    body = {k: v for k, v in report.items() if k not in ('timings_seconds', 'result_sha256')}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def arms(args):
    node = args.node or os.environ.get('NODE', 'node')
    runs, used = {}, []
    declared = seeds_of(args.seeds) if args.seeds else ARM_SEEDS
    extension = () if args.extend == 'none' else seeds_of(args.extend) if args.extend else ARM_EXTEND
    extended = []
    with tempfile.TemporaryDirectory(prefix='e1c-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            print(f'seed {seed}: ' + ', '.join(
                f"{a} {sum(runs[seed]['arms'][a][STATED[0]]['results'][p]['status'] == 'exact' for p in runs[seed]['arms'][a][STATED[0]]['with_candidate'])}"
                for a in ('G', 'GT', 'X', 'XT', 'T')) + ' exact (sequence, stated)', file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        pooled = lambda n: sum(len(runs[s]['arms']['GT'][n]['with_candidate']) for s in used)
        for seed in extension:
            if not any(pooled(n) < MINIMUM for n in STATED):
                break
            measure(seed)
            extended.append(seed)
        report = build_report(runs, declared, extended, used)
    e0.write(args.output, report)
    r, u = report['ruled'], report['reported']
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in r.items())
          + f"; consistency {'met' if report['consistency']['met'] else 'MISSED'}", file=sys.stderr)
    for n in STATED:
        print(f"{n.split(',')[0]}: " + '; '.join(
            f"{a} {u['usefulness'][n][a]['types_unresolved']}/{u['usefulness'][n][a]['types']} types unresolved, "
            f"{u['usefulness'][n][a]['unresolved']}/{u['usefulness'][n][a]['candidates']} cand, exact "
            f"{u['usefulness'][n][a]['exact']}" for a in ('G', 'GT', 'X', 'XT', 'T')), file=sys.stderr)
    print('results not borne out by T: ' + ', '.join(
        f"{a} {sum(u['not_borne_out_by_T'][n][a]['not_borne_out'] for n in STATED)}" for a in CONTRADICTORS),
          file=sys.stderr)
    print('against the world: ' + json.dumps(u['not_borne_out_against_the_world']), file=sys.stderr)
    for n in STATED:
        for arm in ('X', 'XT'):
            m = u['T_to_arm_matrices'][n][arm]
            print(f"{n.split(',')[0]} {arm}: T decided->undecided {m['t_decided_x_undecided']['total']}, T none->possible "
                  f"{m['t_none_x_possible']['total']} {m['t_none_x_possible']['by_stage']}", file=sys.stderr)


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


# Latency, structurally.

def importers(root=ROOT):
    """The files outside tests and the E1 tools that import `mention_layer` or `e1_measure` (E1a's check, kept for E1c)."""
    import ast
    names = ('mention_layer', 'e1_measure')
    allowed = {'tools/e1_measure.py', 'tools/e1_gold_layer.py', 'tools/extract_mentions.py', 'tools/extract_mentions2.py',
               'tools/e1_evaluate.py', 'tools/e1b2_evaluate.py', 'patterns/mention_layer.py'}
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


def changed_since(base):
    out = subprocess.run(['git', 'diff', '--name-only', base], cwd=ROOT, check=True, capture_output=True, text=True).stdout
    return sorted(set(out.split()) | set(subprocess.run(
        ['git', 'ls-files', '--others', '--exclude-standard'], cwd=ROOT, check=True, capture_output=True, text=True).stdout.split()))


def structure(args):
    changed = changed_since(args.base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    report = {'base': args.base, 'changed': changed, 'outside_allowed': stray, 'importers': importers(),
              'met': not stray and not importers()}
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
    p.add_argument('--base', default=BASE)
    args = parser.parse_args(argv)
    return {'arms': arms, 'same': same, 'structure': structure}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
