#!/usr/bin/env python3
"""E1d's evaluator: the letter-reading tools on letters they were not built from (an AI-written, cross-reviewed challenge set).

    python tools/e1d_evaluate.py probe [--output FILE]                  # development probe: the Claude set + 2 named GPT patients
    python tools/e1d_evaluate.py ruled [--only development] [--output verification/e1d-challenge-report.json]
    python tools/e1d_evaluate.py fidelity [--only development] [--output FILE]    # the substitution's own checks, apart
    python tools/e1d_evaluate.py same A B                               # two reports, one result_sha256
    python tools/e1d_evaluate.py structure [--base REF]                 # staleness and latency, structurally

The letters, their gold annotations and the hidden keys stay OUTSIDE the repository (`~/ptm-local/letters/`, `--letters DIR`):
the repository holds this tool, tests on small invented fixture letters and a report with digests and aggregates only. Each
challenge patient's cohort is rebuilt from its seed (the key names seed and patient id); the patient's five letters replace
its note records (by record id); the gold annotations that name a catalogue concept become the patient's gold mention layer
(`mention_layer.build_layer`, built FROM the substituted cohort: the generator's text digests do not apply); every coded record
stays as generated, so the linker has real coded records to link to. The patient's other generated letters are dropped (they
are not part of the set and would sit between the five visits as unseen "previous letters").

Per set (GPT is primary: its writer is independent of everything built; Claude is reported only):
  (a) the extractor of E1b2's ruled configuration against the gold (`e1_evaluate.evaluate`, unchanged);
  (b) `normalised_v1` on the gold mentions (arm GT) and on the extracted ones (XT): soundness against the key's day;
  (c) `linked_v1` on the gold mentions, through the layer path only: link accuracy against the annotated event, timing
      soundness against the key's day, coverage, NIL and ambiguity.
Excluded: `anaphor` annotations (concept recognition, timing and linking: not in the gold layer, extracted mentions that sit
only on them are set aside), `plural` from linking, `routine` and `not_in_timeline` annotations (no catalogue concept: not
in the gold layer; extracted mentions that sit only on them are set aside, and those that read present-patient against an
annotation that says otherwise are counted apart).

This is the only E1d code that reads the key, the gold annotations and the generator's truth (the extractor and the linker
never do). Synthetic data only.
"""
from __future__ import annotations

import argparse
from collections import Counter
import copy
import datetime as dt
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1_evaluate as ev  # noqa: E402
import e1b2_evaluate as ev2  # noqa: E402
import e3_evaluate as e3  # noqa: E402
from e1_truth_strip import strip  # noqa: E402
import extract_mentions2 as xm2  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

LETTERS = Path.home() / 'ptm-local/letters'
SETS = {'gpt': {'dir': 'frozen/gpt-r4', 'key': 'key-gpt.json', 'list': 'frozen/gpt-r4.sha256', 'primary': True},
        'claude': {'dir': 'frozen/claude-r4', 'key': 'key-claude.json', 'list': 'frozen/claude-r4.sha256', 'primary': False}}
# Development data (fixed before the probe, chosen by id and language alone): the whole Claude set and these two GPT
# patients (G01, the first English one, and G04, the first French one). The other ten GPT patients are the held-out ruled data.
DEVELOPMENT_GPT = ('G01', 'G04')
TIMINGS = (sm.NORMALISED, 'at_or_before_letter')
LANGUAGES = ('en', 'nl', 'fr')
REPORT = 'verification/e1d-challenge-report.json'
FIDELITY_REPORT = 'verification/e1d-fidelity-report.json'  # the fidelity command's output named by the rules (rule 2)
BASE = None   # the merge base with origin/main is computed (`structure`)
# Bars of the decision rules (recorded, not ruled): D-link's accuracy, and E1b's and E1b2's extractor bars.
D_LINK_MIN_ACCURACY = 0.99
# D-norm's non-vacuity floor (added by the drafter, for review): 0 misses means something only if the normaliser narrowed
# a meaningful number of the gold mentions; below this many narrowed mentions the rule is not met.
D_NORM_MIN_NARROWED = 30
# D-link's floor (same reason): at least this many timed medication and diagnosis links per composition.
D_LINK_MIN_TIMED = 30
# The ruled reference day (S1): for EVERY `which` it is the truth event's `day`, the store's contract and E0b's `truth_day`
# (a stop: the course's start, not `end_day`; a genetic result, reclassification or provisional diagnosis: the event's `day`,
# not `reported_day`). The alternative readings are diagnostics only, with their own miss counts: the truth event's field
# below, where the `which` has one.
REFERENCE_FIELD = {w: 'day' for w in ('event', 'start', 'stop', 'collected', 'reported', 'reclassified', 'provisional',
                                      'diagnosis', 'procedure')}
ALTERNATIVE_FIELD = {'stop': 'end_day', 'reported': 'reported_day'}
EXTRACTOR_BARS = ev.BARS
SPAN_SHOWN = 60   # a miss's span is shown to at most this many characters
# A family row of a timeline names no truth event; its concept is the one the row's own label names, in this fixed table (the
# labels are the build script's: each row names one catalogue concept, or none, or two, which is none). An unknown label is refused.
FAMILY_CONCEPT = {
    'Father had febrile seizures in childhood': 'febrile_seizure',
    'Maternal aunt had febrile seizures as a child': 'febrile_seizure',
    'Paternal uncle had febrile seizures in childhood': 'febrile_seizure',
    'Paternal grandmother has epilepsy': 'epilepsy',
    'Maternal aunt has epilepsy': 'epilepsy',
    'No family history of epilepsy or neurological disease': 'epilepsy',
    'Maternal cousin had epilepsy with febrile seizures': None,
    'Father has skin lesions, tuberous sclerosis not diagnosed in the family': None,
    'Parents are healthy carriers of an SMN1 deletion': None,
    'No family history of intellectual disability': None}
EXTRACTOR_FILES = {f.relative_to(ROOT).as_posix() for sub in ('tools/extraction', 'tools/extraction2')
                   for f in (ROOT / sub).rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix != '.pyc'}


def derive_family_concept(label, concepts):
    """The mapping rule of `FAMILY_CONCEPT`: a family label that names exactly one catalogue concept's label (a phenotype or
    a diagnosis; case and a trailing plural ignored; a name inside a longer one does not count) maps to that concept; two or
    none map to None."""
    text = label.lower()
    found = []
    for concept, c in concepts.items():
        if c['kind'] not in ('phenotype', 'diagnosis'):
            continue
        name = c['label'].lower()
        at = text.find(name)
        if at >= 0:
            found.append((at, at + len(name), concept))
    found = [f for f in found if not any(o != f and o[0] <= f[0] and f[1] <= o[1] for o in found)]
    return found[0][2] if len(found) == 1 else None


ARTIFACTS = tuple(sorted(set(ev2.ARTIFACTS) | set(e3.ARTIFACTS) | EXTRACTOR_FILES | {
    'tools/e1d_evaluate.py', 'tools/e1b2_evaluate.py', 'tools/e3_evaluate.py', 'tools/e1_truth_strip.py',
    'tools/extract_mentions2.py', 'patterns/mention_link.py', 'patterns/mention_layer.py', 'patterns/mention_time.py',
    'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py', 'schemas/mention-layer-1.0.schema.json'}))
# Latency is structural: from the merge base with origin/main this branch may change only these paths.
ALLOWED_CHANGES = ('tools/e1d_evaluate.py', 'tools/test_e1d_evaluate.py', REPORT, FIDELITY_REPORT,
                   # import allow-lists and importer checks of earlier increments (bound by no report; additions only)
                   'patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'tools/test_e1_measure.py',
                   'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py',
                   'tools/test_e5_measure.py', 'tools/test_extraction.py',
                   '.github/workflows/execution-store.yml', 'docs/decisions/engine-increment-log.md')


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


# The letters, the key and their digests.

def find_nth(text, span, n):
    """The position of the n-th (1-based) non-overlapping occurrence of `span` in `text`, else -1 (the checker's rule)."""
    pos, start = -1, 0
    for _ in range(n):
        pos = text.find(span, start)
        if pos < 0:
            return -1
        start = pos + len(span)
    return pos


def frozen_digests(root, name):
    """{file name: sha256} of the set's frozen list."""
    out = {}
    for line in (Path(root) / SETS[name]['list']).read_text(encoding='utf-8').splitlines():
        if line.strip():
            digest, _, file = line.partition('  ')
            out[file.strip()] = digest.strip()
    return out


def load_set(root, name, patients=None):
    """(key, {(label, visit): letter}, {file: sha256}) for the named patients (None: all). Each loaded file's digest is
    checked against the frozen list; a mismatch is `LETTER_DIGEST:<file>`."""
    root = Path(root)
    spec = SETS[name]
    key_bytes = (root / spec['key']).read_bytes()
    key = json.loads(key_bytes)
    frozen = frozen_digests(root, name)
    letters, digests = {}, {}
    for label in sorted(key['patients']):
        if patients is not None and label not in patients:
            continue
        for visit in sorted(key['patients'][label]['visits']):
            file = f'{key["set"]}-{label}-{visit}.json'
            data = (root / spec['dir'] / file).read_bytes()
            digests[file] = sha256_bytes(data)
            if frozen.get(file) != digests[file]:
                raise ValueError(f'LETTER_DIGEST:{file}')
            letters[(label, visit)] = json.loads(data.decode('utf-8'))
    return key, letters, digests


def set_digests(root, name):
    """The digests the report records for a whole set: the key's, the frozen list's and every letter file's."""
    root = Path(root)
    spec = SETS[name]
    files = {p.name: sha256_bytes(p.read_bytes()) for p in sorted((root / spec['dir']).glob('*.json'))}
    # keyed by letter id (the file name without `.json`): the letters live outside the repository, and a key shaped
    # like a relative file path reads to `check_report_provenance` as a repository binding (90 stale, found after
    # measuring, once the report was tracked)
    return {'key_sha256': sha256_bytes((root / spec['key']).read_bytes()),
            'frozen_list_sha256': sha256_bytes((root / spec['list']).read_bytes()),
            'letters_sha256': {Path(f).stem: d for f, d in files.items()},
            'matches_frozen_list': files == frozen_digests(root, name)}


# The substitution.

def annotation_concept(annotation, event, patient, concepts):
    """(concept or None, why) of a timeline annotation. A timeline event with a truth event takes that event's concept (a
    genetic test: its gene's concept); a family row takes its label's concept from `FAMILY_CONCEPT`."""
    if event['truth_event_id'] is None:
        label = event['label']
        if label not in FAMILY_CONCEPT:
            raise ValueError(f'UNMAPPED_FAMILY_LABEL:{label}')
        return FAMILY_CONCEPT[label], 'family_row'
    truth = {e['event_id']: e for e in patient['truth']['events']}[event['truth_event_id']]
    concept = f"gene:{truth['gene']}" if truth['kind'] == 'genetic' else truth['concept']
    return (concept, 'event') if concept in concepts else (None, 'no_catalogue_concept')


def substitute(cohort, label, key_patient, letters, keep_other_notes=False):
    """(a one-patient cohort with the patient's letters replaced, meta). `cohort` is the generated cohort of the patient's
    seed (not changed); `letters` is {visit: letter}. Raises `ValueError` with a code on any disagreement between the key,
    the letters and the cohort. `meta` is {record_id: {...}}: per replaced note its label, visit, language, date, the gold
    `mentions` (parallel to the note's `mentions`: each with the key's event, truth event id, day and `which`), and the spans
    of the `unconcepted` and `anaphor` annotations."""
    found = [p for p in cohort['patients'] if p['patient_id'] == key_patient['patient_id']]
    if len(found) != 1:
        raise ValueError(f'PATIENT_MISSING:{label}')
    patient = copy.deepcopy(found[0])
    if patient['birth_date'][:10] != key_patient['birth_date']:
        raise ValueError(f'BIRTH_DATE:{label}')
    truth_ids = {e['event_id'] for e in patient['truth']['events']}
    for event_id, event in key_patient['events'].items():
        if event['truth_event_id'] is not None and event['truth_event_id'] not in truth_ids:
            raise ValueError(f'TRUTH_EVENT_MISSING:{label}:{event_id}')
    truth_events = {e['event_id']: e for e in patient['truth']['events']}
    concepts = cohort['concepts']
    by_id = {r['record_id']: r for r in patient['records']}
    replaced, meta = {}, {}
    for visit, vis in sorted(key_patient['visits'].items()):
        record = by_id.get(vis['note_record_id'])
        letter = letters[visit]
        if record is None or record['kind'] != 'note':
            raise ValueError(f'NOTE_MISSING:{label}:{visit}')
        if record['occurred']['earliest'][:10] != vis['date'] or letter['visit_date'] != vis['date']:
            raise ValueError(f'VISIT_DATE:{label}:{visit}')
        if (letter['patient'], letter['visit']) != (label, visit):
            raise ValueError(f'LETTER_IDENTITY:{label}:{visit}')
        text = letter['letter_text']
        gold, unconcepted, anaphor = [], [], []
        for a in letter['annotations']:
            start = find_nth(text, a['span'], a['occurrence'])
            if start < 0:
                raise ValueError(f'SPAN_NOT_FOUND:{label}:{visit}')
            span = [start, start + len(a['span'])]
            base = {'span': span, 'event_id': a['event_id'], 'time_phrase': a.get('time_phrase'),
                    'assertion': a['assertion'], 'experiencer': a['experiencer'], 'plural': bool(a.get('plural')),
                    'text': a['span']}
            if a['event_id'] in ('routine', 'not_in_timeline'):
                unconcepted.append({**base, 'category': a['event_id']})
                continue
            event = key_patient['events'][a['event_id']]
            if a.get('anaphor'):
                anaphor.append({**base, 'category': 'anaphor'})
                continue
            concept, why = annotation_concept(a, event, patient, concepts)
            if concept is None:
                unconcepted.append({**base, 'category': why})
                continue
            truth = truth_events.get(event['truth_event_id'])
            day = alt_day = None
            if truth is not None:
                day = truth[REFERENCE_FIELD.get(event['which'], 'day')]
                alt_day = truth.get(ALTERNATIVE_FIELD[event['which']]) if event['which'] in ALTERNATIVE_FIELD else None
            gold.append({**base, 'concept': concept, 'truth_event_id': event['truth_event_id'], 'which': event['which'],
                         'day': day, 'alt_day': alt_day, 'family_row': event['truth_event_id'] is None})
        gold.sort(key=lambda m: (m['span'][0], m['span'][1], m['concept'], m['assertion']))
        mentions = [{'span': m['span'], 'text': text[m['span'][0]:m['span'][1]], 'concept': m['concept'],
                     'assertion': m['assertion'], 'experiencer': m['experiencer'], 'truth_event_id': None} for m in gold]
        record['text'] = text
        record['language'] = letter['language']
        record['mentions'] = mentions
        replaced[record['record_id']] = record
        meta[record['record_id']] = {'label': label, 'visit': visit, 'language': letter['language'], 'date': vis['date'],
                                     'mentions': gold, 'unconcepted': unconcepted, 'anaphor': anaphor}
    if not keep_other_notes:
        patient['records'] = [r for r in patient['records'] if r['kind'] != 'note' or r['record_id'] in replaced]
    patient['quality'] = []
    shell = {k: v for k, v in cohort.items() if k != 'patients'}
    return {**shell, 'patients': [patient]}, meta


def gold_layer(cohort):
    """The sealed gold layer of a substituted cohort: each note's own mentions, the converter's five fields (built FROM the
    substituted cohort; `check_layer` accepts it)."""
    annotations = {}
    for patient in cohort['patients']:
        for record in patient['records']:
            if record['kind'] in si.MENTION_KINDS:
                annotations[(patient['patient_id'], record['source'], record['record_id'])] = [
                    ml.pick(m, ml.CONVERTER_FIELDS) for m in record.get('mentions', [])]
    layer = ml.build_layer(cohort, annotations, 'gold')
    ml.check_layer(cohort, layer)
    return layer


class Case:
    """One challenge patient: the substituted cohort, its meta and the scoring's inputs."""

    def __init__(self, set_name, label, language, cohort, meta, scored):
        self.set_name, self.label, self.language = set_name, label, language
        self.cohort, self.meta, self.scored = cohort, meta, scored


def build_cases(root, set_name, patients, tmp, keep_other_notes=False):
    """The `Case` of each named patient of a set (cohorts generated once per seed into `tmp`)."""
    key, letters, _ = load_set(root, set_name, patients)
    generated = {}
    cases = []
    for label in sorted(patients if patients is not None else key['patients']):
        kp = key['patients'][label]
        if kp['seed'] not in generated:
            generated[kp['seed']] = e0.generate(kp['seed'], Path(tmp) / f'cohort-{kp["seed"]}.json')
        cohort, meta = substitute(generated[kp['seed']], label, kp, {v: letters[(label, v)] for v in kp['visits']},
                                  keep_other_notes)
        cases.append(Case(set_name, label, kp['language'], cohort, meta, set(meta)))
    return cases


# (a) The extractor.

def overlap_any(span, others):
    return [o for o in others if ev.overlap(span, o['span']) > 0]


def extractor_layer(case, extractor=None):
    """(the extractor's layer, the layer for scoring, the set-aside tally). A mention that sits only on `unconcepted` or `anaphor`
    spans (overlapping no gold mention) is set aside from the scoring layer; the tally holds, by annotation category, the
    mentions set aside, and the present-patient ones that contradict the annotation they sit on."""
    layer = xm2.extract_layer(case.cohort, extractor)
    aside = Counter()
    kept = {}
    for note in layer['notes']:
        rid = note['record_id']
        meta = case.meta.get(rid)
        if meta is None:
            kept[(note['patient_id'], note['source'], rid)] = note['annotations']
            continue
        out = []
        for e in note['annotations']:
            on_gold = overlap_any(e['span'], meta['mentions'])
            sits = overlap_any(e['span'], meta['unconcepted'] + meta['anaphor'])
            if sits and not on_gold:
                for s in sits[:1]:
                    aside[f"set_aside_{s['category']}"] += 1
                    if ev.is_pp(e):
                        aside['set_aside_present_patient'] += 1
                        if not (s['assertion'] == 'present' and s['experiencer'] == 'patient'):
                            aside['set_aside_present_patient_against_annotation'] += 1
                            aside[f"against_{s['category']}_{s['assertion']}_{s['experiencer']}"] += 1
                continue
            out.append(e)
        kept[(note['patient_id'], note['source'], rid)] = out
    scoring = ml.build_layer(case.cohort, kept, 'extracted', layer['header']['extractor'])
    ml.check_layer(case.cohort, scoring)
    return layer, scoring, aside


def extraction_figures(case, layer, scoring, aside):
    """`e1_evaluate.evaluate` on the scoring layer, with the set-aside tally and the combined rule-4 reading."""
    result = ev.evaluate(case.cohort, scoring)
    result['set_aside'] = dict(sorted(aside.items()))
    return result


def combined_rule4(result):
    """E1b2's rule-4 share, and the share counting also the set-aside present-patient mentions that contradict an annotation."""
    r4 = result['rule4']
    against = result['set_aside'].get('set_aside_present_patient_against_annotation', 0)
    all_pp = result['set_aside'].get('set_aside_present_patient', 0)
    emitted = r4['emitted_present_patient'] + all_pp
    return {'e1b2_definition_share': r4['share'], 'false_present_patient': r4['false_present_patient'],
            'emitted_present_patient': r4['emitted_present_patient'],
            'set_aside_present_patient': all_pp, 'set_aside_against_annotation': against,
            'share_counting_the_set_aside': ev.ratio(r4['false_present_patient'] + against, emitted)}


# (b) The normaliser.

def eligible_for_timing(m):
    return m['assertion'] == 'present' and m['experiencer'] == 'patient' and m['day'] is not None and not m['family_row']


def time_rows(case, layer):
    """One row per gold mention that has a truth day and is present about the patient, for each arm (GT, and XT when the
    extractor emitted a present-patient mention for it): the arm's narrowing and whether the key's day falls inside."""
    cohort = case.cohort
    patient = cohort['patients'][0]
    ancestors = si.ancestor_closure(cohort['concepts'])
    previous = sm.previous_letters(patient)
    extracted = {(n['patient_id'], n['source'], n['record_id']): n['annotations'] for n in layer['notes']}
    rows = []
    for record in patient['records']:
        if record['kind'] not in si.MENTION_KINDS or record['record_id'] not in case.meta:
            continue
        meta = case.meta[record['record_id']]
        gold = record['mentions']
        ext = extracted[(patient['patient_id'], record['source'], record['record_id'])]
        pairs, _, _ = ev.match_note(gold, ext, ancestors)
        prev = previous[(record['source'], record['record_id'])]
        d30 = [si.earliest(patient), si.micros(record['occurred']['latest'])]
        for gi, g in enumerate(gold):
            m = meta['mentions'][gi]
            if not eligible_for_timing(m):
                continue
            lo, hi = e0.day_bounds(patient, m['day'])
            alt = e0.day_bounds(patient, m['alt_day']) if m['alt_day'] is not None else None
            for arm, span in (('gt', g['span']),
                              ('xt', ext[pairs[gi]]['span'] if gi in pairs and ev.is_pp(ext[pairs[gi]]) else None)):
                if span is None:
                    continue
                start, why = ev.temporal_arm(patient, record, prev, span)
                miss = start is not None and not (start[0] <= hi and lo <= start[1])
                rows.append({'set': case.set_name, 'patient': case.label, 'visit': meta['visit'], 'language': meta['language'],
                             'arm': arm, 'which': m['which'], 'concept_kind': cohort['concepts'][m['concept']]['kind'],
                             'narrowed': start is not None, 'rule': why, 'miss': miss,
                             'alt_scored': alt is not None and start is not None,
                             'alt_miss': (alt is not None and start is not None
                                          and not (start[0] <= alt[1] and alt[0] <= start[1])),
                             'width_days': e0.days_covered(start or d30), 'd30_days': e0.days_covered(d30),
                             'days_outside': (round(((start[0] - hi) if start[0] > hi else (lo - start[1])) / e0.DAY, 2)
                                              if miss else None),
                             'time_phrase': m['time_phrase'], 'span': m['text'][:SPAN_SHOWN]})
    return rows


def summarise_time(rows):
    out = {}
    for arm in ('gt', 'xt'):
        r = [x for x in rows if x['arm'] == arm]
        narrowed = [x for x in r if x['narrowed']]
        misses = [x for x in r if x['miss']]
        out[arm] = {
            'scored': len(r), 'narrowed': len(narrowed), 'fallback': len(r) - len(narrowed), 'misses': len(misses),
            'width_median_days': e0._quantile([x['width_days'] for x in r], 0.5),
            'width_p90_days': e0._quantile([x['width_days'] for x in r], 0.9),
            'd30_median_days': e0._quantile([x['d30_days'] for x in r], 0.5),
            'narrowed_by_rule': dict(sorted(Counter(x['rule'] for x in narrowed).items())),
            'fallback_by_reason': dict(sorted(Counter(x['rule'] for x in r if not x['narrowed']).items())),
            'by_which': {w: {'scored': sum(1 for x in r if x['which'] == w),
                             'misses': sum(1 for x in misses if x['which'] == w)} for w in sorted({x['which'] for x in r})},
            'misses_by_rule': dict(sorted(Counter(x['rule'] for x in misses).items())),
            'alternative_readings': {w: {'narrowed_scored': sum(1 for x in r if x['which'] == w and x['alt_scored']),
                                         'misses': sum(1 for x in r if x['which'] == w and x['alt_miss'])}
                                     for w in sorted(ALTERNATIVE_FIELD)},
            'misses_by_language': dict(sorted(Counter(x['language'] for x in misses).items())),
            'miss_list': [{k: x[k] for k in ('set', 'patient', 'visit', 'language', 'which', 'concept_kind', 'rule',
                                              'days_outside', 'time_phrase', 'span')} for x in misses]}
    return out


# (c) The linker.

def link_scores(case, timing, layer):
    """The linker's decisions on the gold layer's mentions, through the layer path only, scored against the key (the same
    counter keys as E3a's `score_cohort`, so `e3_evaluate.accuracy_block` reads them)."""
    cohort = case.cohort
    patient = cohort['patients'][0]
    catalogue = cohort['concepts']
    ancestors = si.ancestor_closure(catalogue)
    (converted,) = list(ml.iter_patients(cohort, {}, timing, False, si, {}, layer))
    linked = lk.link_patient(patient, converted, catalogue, ancestors, lk.LINKED, None)
    found = {d['event_id']: d for d in lk.decisions(patient, converted, catalogue, ancestors)}
    after = {e['event_id']: e for e in linked['events'] if e['kind'] == 'mention'}
    before = {e['event_id']: e for e in converted['events'] if e['kind'] == 'mention'}
    records = {(r['source'], r['record_id']): r for r in patient['records']}
    by_id = {e['event_id']: e for e in converted['events']}
    out = Counter()
    lists = {'misses': [], 'wrong_timed': [], 'wrong_links': []}
    widths = {'before': [], 'after': []}
    truth_id = lambda e: records[(e['evidence']['source'], e['evidence']['record_id'])].get('truth_event_id')  # noqa: E731
    for event_id, d in sorted(found.items()):
        ev_ = before[event_id]
        rid = ev_['evidence']['record_id']
        i = int(event_id.rsplit('#m', 1)[1])
        m = case.meta[rid]['mentions'][i]
        if m['plural']:
            out['excluded_plural'] += 1
            continue
        if m['truth_event_id'] is None or not eligible_for_timing(m):
            out['excluded_no_truth_event'] += 1
            continue
        kind = d['kind']
        narrowed = 'mention_time' in ev_['evidence']
        out['mentions'] += 1
        out[f'mentions_{kind}'] += 1
        out[f"lang_{case.meta[rid]['language']}"] += 1
        if timing == sm.NORMALISED and not narrowed:
            out['gt_fallbacks'] += 1
        new = after[event_id]['start']
        widths['before'].append(e0.days_covered(ev_['start']))
        widths['after'].append(e0.days_covered(new))
        out[f"status_{d['status']}"] += 1
        if d['status'] == 'unsupported':
            continue
        lo, hi = e0.day_bounds(patient, m['day'])
        alt = e0.day_bounds(patient, m['alt_day']) if m['alt_day'] is not None else None
        tid = m['truth_event_id']
        if not (new[0] <= hi and lo <= new[1]):
            out['misses_all'] += 1
        label = {'patient': case.label, 'visit': case.meta[rid]['visit'], 'language': case.meta[rid]['language'],
                 'kind': kind, 'which': m['which'], 'time_phrase': m['time_phrase']}
        if d['status'] == 'linked':
            out[f'linked_{kind}'] += 1
            tids = {truth_id(by_id[t]) for t in d['targets']}
            acc = 'pure' if tids == {tid} else ('partial' if tid in tids else 'wrong')
            out[f'link_{kind}_{acc}'] += 1
            if acc != 'pure':
                lists['wrong_links'].append({**label, 'class': acc, 'tier': d.get('tier'), 'timed': d['timed']})
            if d.get('tier') == 'compatible':
                out[f'tier_compatible_{kind}'] += 1
            if d['timed']:
                out['timed'] += 1
                out[f'timed_{kind}'] += 1
                out[f'timed_{acc}'] += 1
                if acc != 'pure':
                    out['wrong_timed'] += 1
                    lists['wrong_timed'].append({**label, 'class': acc})
                if timing == sm.NORMALISED and not narrowed:
                    out['gt_fallbacks_timed'] += 1
                if alt is not None:
                    out[f"alt_timed_{m['which']}"] += 1
                    out[f"alt_misses_{m['which']}"] += not (new[0] <= alt[1] and alt[0] <= new[1])
                if not (new[0] <= hi and lo <= new[1]):
                    out['misses'] += 1
                    lists['misses'].append({**label, 'class': acc, 'days_outside': round(
                        ((new[0] - hi) if new[0] > hi else (lo - new[1])) / e0.DAY, 2)})
            elif d.get('reason') == 'fallback_disjoint':
                out['fallback_disjoint'] += 1
        elif d['status'] == 'nil':
            has = any(truth_id(e) == tid for e in converted['events'] if e['kind'] in lk.TARGETS[kind])
            out['nil_correct' if not has else 'nil_record_exists'] += 1
            out[f"nil_{d['reason']}"] += 1
        elif d['status'] == 'ambiguous':
            out[f'ambiguous_{kind}'] += 1
            out['ambiguous_truth_among' if any(truth_id(by_id[c]) == tid for c in d['candidate_ids'])
                else 'ambiguous_truth_not_among'] += 1
        if d['status'] != 'linked':
            no_record = not any(truth_id(e) == tid for e in converted['events'] if e['kind'] in lk.TARGETS[kind])
            out['no_record_mentions'] += no_record
            out['no_record_nil'] += no_record and d['status'] == 'nil'
    return out, lists, widths


def link_summary(parts):
    """The pooled linker figures for a list of `link_scores` results (one timing)."""
    pooled, lists, widths = Counter(), {'misses': [], 'wrong_timed': [], 'wrong_links': []}, {'before': [], 'after': []}
    for out, found, w in parts:
        pooled.update(out)
        for k in lists:
            lists[k].extend(found[k])
        for k in widths:
            widths[k].extend(w[k])
    r = {'pooled': dict(sorted(pooled.items()))}
    timed = pooled['timed']
    r.update({
        'timed_share_of_mentions': ev.ratio(timed, pooled['mentions']),
        'timing_misses': len(lists['misses']), 'timing_miss_list': lists['misses'],
        'wrong_timed': len(lists['wrong_timed']), 'wrong_timed_list': lists['wrong_timed'],
        'wrong_link_list': lists['wrong_links'],
        'timed_link_accuracy': ev.ratio(pooled['timed_pure'], timed),
        'fallback_coverage': ev.ratio(pooled['gt_fallbacks_timed'], pooled['gt_fallbacks']),
        'widths': {'before': e3.width_stats(widths['before']), 'after': e3.width_stats(widths['after'])},
        'accuracy': e3.accuracy_block({'pooled': dict(pooled)})})
    return r


# Behavioural checks (the deletion test, the layer path).

def digest(value):
    return sha256_bytes(json.dumps(value, sort_keys=True).encode('utf-8'))


def truth_free_checks(case, layer, gold):
    """Rule 1, behaviour: the extractor's layer is unchanged, and the linked ingest (with the gold layer) is byte-identical,
    on the cohort with the truth, the data-quality cases, every truth link and every annotation deleted, and (the linker) with
    each patient's records shuffled."""
    import random
    stripped = strip(case.cohort)
    shuffled = copy.deepcopy(stripped)
    rng = random.Random(7)
    for patient in shuffled['patients']:
        rng.shuffle(patient['records'])
    differs = {'extractor': int(ml.canonical(xm2.extract_layer(stripped)) != ml.canonical(layer))}
    for timing in TIMINGS:
        base = digest(lk.synthetic_ingest(case.cohort, timing, False, si, gold, lk.LINKED))
        differs[f'linker_{timing}'] = (int(digest(lk.synthetic_ingest(stripped, timing, False, si, gold, lk.LINKED)) != base)
                                       + int(digest(lk.synthetic_ingest(shuffled, timing, False, si, gold, lk.LINKED)) != base))
    return {'checked': 1, 'differs': differs}


def layer_is_read(case, gold):
    """The layer is the only source of mentions: with an empty layer there are no mention events, with the gold layer there
    are some, and the output does not depend on the cohort's own `mentions` (they are the same list here, so the empty layer
    is the discriminating case)."""
    empty = ml.build_layer(case.cohort, {(p['patient_id'], r['source'], r['record_id']): []
                                         for p in case.cohort['patients'] for r in p['records']
                                         if r['kind'] in si.MENTION_KINDS}, 'gold')
    count = lambda layer: sum(1 for p in ml.iter_patients(case.cohort, {}, sm.NORMALISED, False, si, {}, layer)  # noqa: E731
                              for e in p['events'] if e['kind'] == 'mention')
    return {'gold_mention_events': count(gold), 'empty_layer_mention_events': count(empty)}


# One case, one part.

def run_case(case, extractor=None):
    gold = gold_layer(case.cohort)
    layer, scoring, aside = extractor_layer(case, extractor)
    extraction = extraction_figures(case, layer, scoring, aside)
    rows = time_rows(case, scoring)
    links = {t: link_scores(case, t, gold) for t in TIMINGS}
    checks = {'truth_free': truth_free_checks(case, layer, gold), 'layer_is_read': layer_is_read(case, gold)}
    return {'label': case.label, 'language': case.language, 'set': case.set_name, 'notes': len(case.meta),
            'gold_mentions': sum(len(m['mentions']) for m in case.meta.values()),
            'unconcepted': dict(sorted(Counter(u['category'] for m in case.meta.values() for u in m['unconcepted']).items())),
            'anaphor': sum(len(m['anaphor']) for m in case.meta.values()),
            'layer_sha256': layer['layer_sha256'], 'gold_layer_sha256': gold['layer_sha256'],
            'extraction': extraction, 'time_rows': rows, 'links': links, 'checks': checks}


def pool(results, language=None):
    """The pooled figures for case results (of one language when given)."""
    rs = [r for r in results if language is None or r['language'] == language]
    if not rs:
        return None
    extraction = ev.merge([r['extraction'] for r in rs])
    aside = Counter()
    for r in rs:
        aside.update(r['extraction']['set_aside'])
    extraction['set_aside'] = dict(sorted(aside.items()))
    rows = [x for r in rs for x in r['time_rows']]
    return {'cases': [r['label'] for r in rs], 'notes': sum(r['notes'] for r in rs),
            'gold_mentions': sum(r['gold_mentions'] for r in rs), 'anaphor_excluded': sum(r['anaphor'] for r in rs),
            'unconcepted': dict(sorted(sum((Counter(r['unconcepted']) for r in rs), Counter()).items())),
            'extractor': {**ev.public(extraction), 'rule4_combined': combined_rule4(extraction)},
            'normaliser': summarise_time(rows),
            'linker': {t: link_summary([r['links'][t] for r in rs]) for t in TIMINGS}}


def part(results):
    out = {'all': pool(results)}
    out.update({lang: pool(results, lang) for lang in LANGUAGES if pool(results, lang)})
    out['per_patient'] = {r['label']: {'language': r['language'], 'notes': r['notes'], 'gold_mentions': r['gold_mentions'],
                                       'emitted': r['extraction']['counts'].get('emitted', 0),
                                       'gt_scored': sum(1 for x in r['time_rows'] if x['arm'] == 'gt'),
                                       'gt_misses': sum(1 for x in r['time_rows'] if x['arm'] == 'gt' and x['miss']),
                                       'layer_sha256': r['layer_sha256'], 'gold_layer_sha256': r['gold_layer_sha256']}
                          for r in results}
    out['checks'] = {'truth_free_cases': sum(r['checks']['truth_free']['checked'] for r in results),
                     'truth_free_differs': sum(sum(r['checks']['truth_free']['differs'].values()) for r in results),
                     'gold_mention_events_min': min(r['checks']['layer_is_read']['gold_mention_events'] for r in results),
                     'empty_layer_mention_events_max': max(r['checks']['layer_is_read']['empty_layer_mention_events']
                                                           for r in results)}
    return out


def run_part(root, set_name, patients, keep_other_notes=False):
    with tempfile.TemporaryDirectory(prefix='e1d-') as tmp:
        cases = build_cases(root, set_name, patients, tmp, keep_other_notes)
        results = []
        for case in cases:
            results.append(run_case(case))
            print('case', set_name, case.label, case.language, flush=True, file=sys.stderr)
    return part(results)


# Decisions (recorded, not ruled) and rules.

def decisions(heldout_gpt):
    """The pre-registered decision rules on the GPT held-out part."""
    a = heldout_gpt['all']
    d_norm = {'gt_scored': a['normaliser']['gt']['scored'], 'gt_narrowed': a['normaliser']['gt']['narrowed'],
              'gt_misses': a['normaliser']['gt']['misses'], 'min_narrowed_for_non_vacuity': D_NORM_MIN_NARROWED}
    d_norm['eligible_for_a_default_switch_increment'] = (d_norm['gt_narrowed'] >= D_NORM_MIN_NARROWED
                                                         and d_norm['gt_misses'] == 0)
    d_link = {}
    for t in TIMINGS:
        link = a['linker'][t]
        d_link[t] = {'timing_misses': link['timing_misses'], 'timed_medication_and_diagnosis': link['pooled'].get('timed', 0),
                     'timed_link_accuracy': link['timed_link_accuracy']}
        d_link[t]['min_timed'] = D_LINK_MIN_TIMED
        d_link[t]['holds'] = (d_link[t]['timed_medication_and_diagnosis'] >= D_LINK_MIN_TIMED and link['timing_misses'] == 0
                              and (link['timed_link_accuracy'] or 0) >= D_LINK_MIN_ACCURACY)
    d_link['eligible_for_a_default_switch_increment'] = all(d_link[t]['holds'] for t in TIMINGS)
    x = a['extractor']
    d_extract = {'recall_present_patient': x['rule5']['recall'], 'bar_recall': EXTRACTOR_BARS['rule5_present_patient_recall_min'],
                 'false_present_patient_share': x['rule4']['share'],
                 'bar_false_present_patient_share': EXTRACTOR_BARS['rule4_false_present_patient_share_max'],
                 'class_shares': {k: v['share'] for k, v in x['rule4']['per_gold_class_read_as_present_patient'].items()},
                 'bar_class_share': EXTRACTOR_BARS['rule4_class_read_as_present_max'],
                 'false_present_patient_share_counting_the_set_aside': x['rule4_combined']['share_counting_the_set_aside']}
    d_extract['bars_met'] = ((d_extract['recall_present_patient'] or 0) >= d_extract['bar_recall']
                             and (d_extract['false_present_patient_share'] or 0) <= d_extract['bar_false_present_patient_share']
                             and all((s or 0) <= d_extract['bar_class_share'] for s in d_extract['class_shares'].values()))
    return {'D-norm': d_norm, 'D-link': d_link, 'D-extract': d_extract,
            'note': 'recorded, not ruled; nothing ships in E1d; a pass of D-extract informs the next extractor work'}


def rules_met(parts):
    """The ruled rules on every part that is ruled (the GPT held-out part): truth-free, the layer is read, lower bounds."""
    out = {}
    for name, p in parts.items():
        a = p['all']
        langs = [lang for lang in LANGUAGES if lang in p]
        out[name] = {
            'truth_free': p['checks']['truth_free_differs'] == 0 and p['checks']['truth_free_cases'] > 0,
            'layer_is_read': p['checks']['gold_mention_events_min'] > 0 and p['checks']['empty_layer_mention_events_max'] == 0,
            'lower_bounds': bool(a['gold_mentions'] > 0 and a['extractor']['counts'].get('emitted', 0) > 0
                                 and a['normaliser']['gt']['scored'] > 0 and a['linker'][sm.NORMALISED]['pooled'].get('mentions', 0) > 0
                                 and all(p[lang]['gold_mentions'] > 0 and p[lang]['normaliser']['gt']['scored'] > 0
                                         for lang in langs)),
            'languages': langs}
        out[name]['met'] = all(out[name][k] for k in ('truth_free', 'layer_is_read', 'lower_bounds'))
    return out


def result_digest(report):
    return digest(report['results'])


def heldout_labels(root):
    key = json.loads((Path(root) / SETS['gpt']['key']).read_text(encoding='utf-8'))
    return [label for label in sorted(key['patients']) if label not in DEVELOPMENT_GPT]


def ruled(args):
    root = Path(args.letters)
    parts = {}
    heldout = args.only != 'development'
    if heldout:
        parts['gpt_heldout'] = run_part(root, 'gpt', heldout_labels(root))
    apart = {'gpt_development': run_part(root, 'gpt', list(DEVELOPMENT_GPT)),
             'claude_all_development': run_part(root, 'claude', None)}
    ruled_rules = rules_met(parts) if heldout else {}
    results = {'ruled': parts, 'development_reported_apart': apart, 'development_rules_reported_apart': rules_met(apart),
               'decisions': decisions(parts['gpt_heldout']) if heldout else None, 'rules_met_by_part': ruled_rules}
    # a development run records only the GPT key's digest (it does not read the held-out letter files, even to hash them)
    digests = {name: ({'key_sha256': sha256_bytes((root / SETS[name]['key']).read_bytes())}
                      if name == 'gpt' and not heldout else set_digests(root, name)) for name in SETS}
    report = {
        'rule': 'E1d rules (decision log, E1d)', 'only': args.only or 'all', 'base': ev.base_commit(),
        'caveat': ('Challenge letters are AI-written (GPT: the primary set, whose writer is independent of the tools; Claude: '
                   'reported only, development data) and cross-reviewed; recall and precision on them test the tools on text '
                   'they were not built from, but the gold is another model\'s annotation, not a clinician\'s.'),
        'bars_fixed_in_advance': {'extractor': EXTRACTOR_BARS, 'd_link_min_accuracy': D_LINK_MIN_ACCURACY},
        'development_patients': {'gpt': list(DEVELOPMENT_GPT), 'claude': 'all'},
        'extractor': engine2.header(), 'letter_sets': digests, 'results': results,
        'rules_met': ruled_rules, 'met': bool(heldout) and all(r['met'] for r in ruled_rules.values()),
        'disclosure': ('The report holds no letter text beyond, for each miss, the annotation\'s time phrase and its span '
                       f'shortened to {SPAN_SHOWN} characters, which attribute it; the letters, the annotations and the keys stay '
                       'outside the repository and are recorded here by sha256.'),
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['result_sha256'] = result_digest(report)
    Path(args.output).write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'rules_met': ruled_rules, 'met': report['met'], 'result_sha256': report['result_sha256']}))
    return 0 if report['met'] else 1


def probe(args):
    """The development probe: the Claude set and the two named GPT development patients only."""
    root = Path(args.letters)
    out = {'kind': 'development_probe', 'development_patients': {'gpt': list(DEVELOPMENT_GPT), 'claude': 'all'},
           'gpt_development': run_part(root, 'gpt', list(DEVELOPMENT_GPT)),
           'claude_all_development': run_part(root, 'claude', None)}
    if args.output:
        Path(args.output).write_text(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    for name in ('gpt_development', 'claude_all_development'):
        a = out[name]['all']
        print(name, json.dumps({'extractor': {k: a['extractor'][k] for k in ('concept', 'rule4', 'rule5')},
                                'normaliser': {k: {x: v for x, v in a['normaliser'][k].items() if x != 'miss_list'}
                                               for k in ('gt', 'xt')}}, sort_keys=True)[:1500])
    return out


# The substitution's own checks, apart.

def fidelity_case(case, generated):
    """The substitution's checks for one case: only the five letters differ from the generated patient (every other record
    equal byte for byte), the gold layer reproduces the own-annotations path (arms G and GT), and the text digests are the
    letters'."""
    patient = case.cohort['patients'][0]
    original = {r['record_id']: r for p in generated['patients'] if p['patient_id'] == patient['patient_id']
                for r in p['records']}
    other_equal = all(digest(r) == digest(original[r['record_id']]) for r in patient['records']
                      if r['record_id'] not in case.scored)
    gold = gold_layer(case.cohort)
    same = {}
    for timing in TIMINGS:
        a = ml.synthetic_ingest(case.cohort, timing, False, si, gold)
        b = sm.synthetic_ingest(case.cohort, timing, False, si)
        same[timing] = ml.canonical(a['patients']) == ml.canonical(b['patients'])
    return {'label': case.label, 'replaced_notes': len(case.scored), 'other_records_unchanged': other_equal,
            'gold_layer_identity_by_timing': same}


def fidelity(args):
    root = Path(args.letters)
    rows = []
    with tempfile.TemporaryDirectory(prefix='e1d-fidelity-') as tmp:
        for name, patients in (('gpt', list(DEVELOPMENT_GPT) if args.only == 'development' else heldout_labels(root)
                                + list(DEVELOPMENT_GPT)), ('claude', None)):
            key = json.loads((root / SETS[name]['key']).read_text(encoding='utf-8'))
            for case in build_cases(root, name, patients, tmp):
                generated = e0.generate(key['patients'][case.label]['seed'], Path(tmp) / 'gen.json')
                rows.append({'set': name, **fidelity_case(case, generated)})
    ok = all(r['other_records_unchanged'] and all(r['gold_layer_identity_by_timing'].values()) for r in rows)
    out = {'rule': 'E1d fidelity of the substitution', 'cases': rows, 'met': ok, 'artifacts': artifacts()}
    if args.output:
        Path(args.output).write_text(json.dumps(out, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps({'met': ok, 'cases': len(rows)}))
    return 0 if ok else 1


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


# Latency, structurally.

def importers(root=ROOT):
    """The files outside tests and this tool that import `e1d_evaluate`."""
    import ast
    found = []
    for path in sorted(list((root / 'patterns').rglob('*.py')) + list((root / 'tools').rglob('*.py'))
                       + list((root / 'demos').rglob('*.py'))):
        rel = path.relative_to(root).as_posix()
        if rel == 'tools/e1d_evaluate.py' or Path(rel).name.startswith('test_') or 'node_modules' in rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ''] + [a.name for a in node.names] if isinstance(node, ast.ImportFrom) else [])
            if any(m.split('.')[-1] == 'e1d_evaluate' for m in mods):
                found.append(rel)
                break
    return found


def structure_report(base=None):
    """The merge base with origin/main is required (without it the result is `met: false`). The branch may change only
    `ALLOWED_CHANGES`; no module imports this tool; and no earlier importer check is tripped except by this tool and the
    tests, whose allow-lists name it."""
    reason = None
    if base is None:
        base, reason = merge_base()
    found = importers()
    if base is None:
        return {'base': None, 'skipped': reason, 'importers': found, 'met': False}
    changed = e3.changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers': found, 'met': not stray and not found}


def merge_base():
    run = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=ROOT, capture_output=True, text=True)
    if run.returncode or not run.stdout.strip():
        return None, 'origin/main is not available in this clone'
    return run.stdout.strip(), None


def structure(args):
    report = structure_report(args.base)
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('probe', 'ruled', 'fidelity'):
        p = sub.add_parser(name)
        p.add_argument('--letters', default=str(LETTERS))
        p.add_argument('--output', default=REPORT if name == 'ruled' else None)
        if name != 'probe':
            p.add_argument('--only', choices=('development',), default=None)
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return {'probe': lambda a: probe(a) and 0, 'ruled': ruled, 'fidelity': fidelity, 'same': same,
            'structure': structure}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
