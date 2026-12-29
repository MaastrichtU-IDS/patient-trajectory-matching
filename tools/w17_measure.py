#!/usr/bin/env python3
"""W17: "X documented absent", measured. The rule tool of plan v2.3 section 6 (commit 6), the census, the crafted pass and the
reruns of section 7.

    craft         the crafted cohort (6.2): the page cohort's 48 patients with the crafted inputs, and group K's 48 conflict clones;
                  written with its manifest (deterministic; no draw)
    fixture       6.2's fixture: every crafted placement strictly inside its interval, and the 18 letter bracket requests on group K
                  through the store, exactly 648 results with N and P both bound
    reference     S1: the engine against `trajectory_graph_reference`, families N, B, F, M, A, R, G, 15% at small budgets
    served        S2: the served answer against the evaluator (negatives from the cohort file by its own code, the engine over the
                  evaluator's reduction, its own coverage and excluded-records rules), on the seeds and the crafted pass
    coverage      S3: per step, a negative step uncovered iff no negative-recording source has coverage meeting the window (own SQL)
    worlds        S4: every world (`trajectory_graph_worlds`), families N, B, F, A
    metamorphic   S5: (i) merge-base byte identity of every request without a negative step, (ii) a negative step never improves,
                  (iii) a concept no source documents absent, (iv) D61 partial against R-N
    unresolved    U1: budget-unresolved at the hosted 1,000
    census        C: `w17_requests.cjs` through the page translator; predicted refusals; page parity (`causes()`); the cells
    speed         L1, L2, L3
    scope         G: changed files within plan 4.5's list; section 5's files untouched
    defects       every ruled pair of 6.1, each rule unplanted and planted on its reduced input, at least 30 failing items (a
                  unit-like pair: at least 1 per cell or class)
    floors        6.3's floors, read from development reports
    regenerate    B2: the 64 reruns of 7.3 under W17's VOLATILE

Independence (the brief): the rules are built from the plan, not from the code under test. The evaluators never call the code they
check: negatives are derived from the cohort file by this tool's own letter filter, gene rule and downward closure (never the
sidecar); coverage and excluded records by its own SQL over the snapshot's tables; S1's reference is `trajectory_graph_reference`
and S4's truth `trajectory_graph_worlds`. The engine is used, as W6's S2 used it, only to match the evaluator's own reduction (its
semantics are S1's subject). Code under test is loaded by name at run time (`importlib`), never imported by statement here. W4's,
W5's and W6's tools are imported for their helpers.

Data. Development: the page cohort, the crafted pass (built on the page cohort, in its own store), seeds 4601, 5201-5203 and
7601-7610, the labels `w17-dev` and `w17-defects-dev`. Ruled (the coordinator's job, never the implementer's): seeds 8501-8530,
extended in order through 8560 while a floor is unmet, and the labels `w17-rule`, `w17-defects-rule` and `w17-stress-rule`; refused
without `--ruled`, and only `--ruled` writes under `verification/`. Every earlier ruled block and label is refused in every mode.
"""
from __future__ import annotations

import argparse
import contextlib
from collections import Counter, defaultdict
import copy
import datetime as dt
import hashlib
import importlib
import json
from pathlib import Path
import random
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
import w6_measure as w6  # noqa: E402  (W6's helpers; likewise)

MINUTE = 60_000_000
DAY_MINUTES = 1440
DAY_MICROS = 86_400_000_000
NAMES = ('reference', 'served', 'coverage', 'worlds', 'metamorphic', 'unresolved', 'census', 'speed', 'defects', 'scope',
         'regeneration')
REPORTS = {k: f'verification/w17-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w17-{k}-1.0' for k in (*NAMES, 'floors', 'fixture')}
RULED_SEEDS = tuple(range(8501, 8531))
RULED_EXTENSION = tuple(range(8531, 8561))
RESERVED_SEEDS = tuple(range(8561, 8621))
RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL = 'w17-rule', 'w17-defects-rule', 'w17-stress-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL)
DEV_LABEL, DEV_DEFECTS_LABEL = 'w17-dev', 'w17-defects-dev'
DEV_SEEDS = (4601, 5201, 5202, 5203, *range(7601, 7611))
DEV_COHORTS = 'page,4601,5201-5203'
NODE_DEFAULT = w4.NODE_DEFAULT
HOSTED_SEARCH_BUDGET = 1000
DECIDED = ('exact', 'possible', 'relaxed', 'none')
FOUND = ('exact', 'possible')
SKIPPED = ('unresolved', 'not_comparable', 'excluded')
RANK = {'exact': 3, 'possible': 2, 'relaxed': 1, 'none': 0}     # S5 (ii): exact > possible > relaxed (by cost) > none
SCHEMA_VERSION = '1.4.0'
ABSENT = 'absent'
NEGATIVE_CLASSES = ('no relevant variant', 'benign', 'likely benign')           # 2.7: counted
COVERAGE_REASONS = ('NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT')
EXCLUDED_REASON = 'ADMISSION_EXCLUDED_RECORDS'
PERFORMED = (None, 'active', 'final', 'amended', 'stopped')     # the converter's performed statuses, read from the plan (2.1, F1)


def code(name):
    """A module of the code under test, loaded by name at run time."""
    return importlib.import_module(name)


def page_cohort():
    return ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'


# --- seeds and labels ---------------------------------------------------------------------------------------------------------------

def _spent():
    """The ruled blocks and labels of earlier increments, refused in every mode: W6's own list (D61's, the reserve, W4's, W5's),
    W6's block and labels, and W17's reserve (8561-8620); read from their tools, so no earlier number or label is written here."""
    blocks, labels = w6._spent()
    blocks = [*blocks, (w6.RULED_SEEDS[0], w6.RULED_EXTENSION[-1]), (RESERVED_SEEDS[0], RESERVED_SEEDS[-1])]
    return blocks, (*labels, *w6.RULED_LABELS)


def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def is_spent_seed(seed):
    return isinstance(seed, int) and any(a <= seed <= b for a, b in _spent()[0])


def cohorts_of(text):
    """'page,4601,5201-5203' -> ['page', 4601, 5201, 5202, 5203] ('crafted' is the crafted pass)."""
    out = []
    for part in (text or '').split(','):
        part = part.strip()
        if not part:
            continue
        if part in ('page', 'crafted'):
            out.append(part)
        elif '-' in part:
            a, b = part.split('-')
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def check_cohorts(cohorts, ruled=False):
    for c in cohorts:
        if c in ('page', 'crafted'):
            continue
        if is_spent_seed(c):
            raise SystemExit(f'seed {c} is a spent or reserved ruled seed: refused')
        if is_ruled_seed(c) and not ruled:
            raise SystemExit(f'seed {c} is a W17 ruled seed: only the coordinator\'s --ruled run uses it')
        if not is_ruled_seed(c) and c not in DEV_SEEDS:
            raise SystemExit(f'seed {c} is neither a W17 development seed ({DEV_SEEDS}) nor a ruled one')
        if ruled and not is_ruled_seed(c):
            raise SystemExit(f'--ruled runs the ruled seeds only (got {c})')
    return cohorts


def check_label(label, ruled=False, allowed=None):
    """A ruled label needs --ruled, and --ruled takes only the ruled labels the command may take (`allowed`); an earlier
    increment's ruled label, or any other label ending `-rule`, is refused in every mode."""
    if label in _spent()[1]:
        raise SystemExit(f'{label} is an earlier increment\'s ruled label; W17 never draws from it')
    if label.endswith('-rule') and label not in RULED_LABELS:
        raise SystemExit(f'{label} ends in -rule but is not one of W17\'s ruled labels; refused')
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    if ruled and label not in (allowed or RULED_LABELS):
        raise SystemExit(f'--ruled takes the label {" or ".join(allowed or RULED_LABELS)}, not {label}')
    return label


# --- dates (the cohort file's own clock: ISO days and minutes) ------------------------------------------------------------------------

def day_of(text):
    return dt.date.fromisoformat(text[:10])


def iso(day, hhmm='00:00'):
    return f'{day.isoformat()}T{hhmm}'


def mid(a, b):
    """The day halfway between two days (rounded down)."""
    return a + (b - a) // 2


def frac(a, b, f):
    return a + dt.timedelta(days=int((b - a).days * f))


# --- the crafted pass (6.2) ---------------------------------------------------------------------------------------------------------

CRAFTED_SOURCE_LETTERS = 'letters'
CRAFTED_SOURCE_EHR = 'ehr'
CRAFTED_SOURCE_GENETICS = 'genetics'
PARENT = 'developmental_concern'          # the hierarchy: the parent of dev_regression (6.2), cohort-wide
LETTER_CONCEPTS = ('dev_regression', 'hypomelanotic_macule', PARENT)     # group K's three letter concepts
CHAIN_GENE = 'CDKL5'                       # NRV -> pathogenic -> NRV, linked by `supersedes` (T10)
BENIGN_GENE = 'SCN1A'                      # benign and likely benign results (the census's gene cells, `page_gene_nrv_only`)
UNDETERMINED_GENE = 'SCN1A'                # an unclassified record per patient (C9)
OVERLAP_GENE = 'SMN1'                      # two NRV records of one gene with overlapping ranges (the gene unit)
LETTER_GENE = 'PCDH19'                     # a letter negation of a gene, with no structured negative
EXCLUDED_CONCEPT = 'dev_regression'        # excluded records (as W6's `craft_excluded`), in the pass's own store
CRAFTED_REASON = 'w17_crafted'
K_SUFFIX = '-k'
K_BOUND = 648                              # T4: 3 x (24 AP x 6 + 24 PAP x 3)
AP_PER_K = 24
CRAFTED_INPUTS = ('family_hypothetical', 'superseded_negation', 'hierarchy', 'letter_gene_negation', 'chain_nrv_path_nrv',
                  'benign', 'likely_benign', 'undetermined_early', 'undetermined_late', 'two_nrv_overlapping',
                  'excluded_dev_regression', 'ehr_positive_early')
HGNC = {'CDKL5': 'CDKL5', 'SCN1A': 'SCN1A', 'SMN1': 'SMN1', 'PCDH19': 'PCDH19'}


def _codes(concepts):
    """{concept: (system, code)} of each concept's first coding (the converter maps a record's coding back to its concept)."""
    return {cid: (c['codings'][0]['system'], c['codings'][0]['code']) for cid, c in concepts.items() if c.get('codings')}


def _note(pid, rid, day, mentions, label='Clinic letter (W17 crafted)', supersedes=None, status=None, recorded_days=0):
    """A crafted letter in the generator's record shape: its text is the mentions' texts joined, each span its own."""
    text, spans = '', []
    for m in mentions:
        if text:
            text += ' '
        spans.append([len(text), len(text) + len(m['text'])])
        text += m['text']
    rec_day = day + dt.timedelta(days=recorded_days)
    out = {'record_id': rid, 'source': CRAFTED_SOURCE_LETTERS, 'kind': 'note', 'truth_event_id': None, 'label_as_recorded': label,
           'occurred': {'earliest': iso(day), 'latest': iso(day, '23:59'), 'precision': 'day', 'as_written': day.isoformat()},
           'recorded_at': iso(rec_day, '20:00'), 'available_at': iso(rec_day, '21:00'), 'text': text, 'language': 'en',
           'mentions': [{'span': s, 'text': m['text'], 'concept': m['concept'], 'assertion': m['assertion'],
                         'experiencer': m['experiencer'], 'truth_event_id': None} for s, m in zip(spans, mentions)]}
    if supersedes is not None:
        out['supersedes'] = supersedes
    if status is not None:
        out['status'] = status
    return out


def _gene_record(rid, gene, occurred, recorded, classification, supersedes=None, status='final', occurred_to=None):
    """A crafted genetic result: `occurred` the specimen day (or a range to `occurred_to`), `recorded` its report's day."""
    to = occurred_to or occurred
    out = {'record_id': rid, 'source': CRAFTED_SOURCE_GENETICS, 'kind': 'genetic_result', 'truth_event_id': None,
           'coding': {'system': 'HGNC', 'code': HGNC[gene], 'display': gene},
           'label_as_recorded': f'{gene}: {classification or "unclassified"} (W17 crafted)',
           'occurred': {'earliest': iso(occurred), 'latest': iso(to, '23:59'), 'precision': 'day' if to == occurred else 'approximate',
                        'as_written': occurred.isoformat()},
           'recorded_at': iso(recorded, '10:00'), 'available_at': iso(recorded, '11:00'), 'status': status,
           'attributes': {'gene': gene, 'classification': classification, 'method': 'W17 crafted panel',
                          'specimen_collected': occurred.isoformat()}}
    if supersedes is not None:
        out['supersedes'] = supersedes
    return out


def _positive(rid, concept, day, codes, source=CRAFTED_SOURCE_EHR):
    system, value = codes[concept]
    return {'record_id': rid, 'source': source, 'kind': 'condition', 'truth_event_id': None,
            'coding': {'system': system, 'code': value, 'display': concept}, 'label_as_recorded': f'{concept} (W17 crafted)',
            'occurred': {'earliest': iso(day), 'latest': iso(day, '23:59'), 'precision': 'day', 'as_written': day.isoformat()},
            'recorded_at': iso(day, '12:00'), 'available_at': iso(day, '13:00'), 'status': 'active'}


def _negations(patient, concepts):
    """The days of the patient's letter negations a negative step on any of `concepts` binds (the evaluator's own filter)."""
    records = patient['records']
    gone = {(r['source'], r['supersedes']) for r in records if r.get('supersedes')}
    days = []
    for r in records:
        if r['kind'] != 'note' or (r['source'], r['record_id']) in gone or r.get('status') not in PERFORMED:
            continue
        if any(m.get('assertion') == ABSENT and m.get('experiencer') == 'patient' and m.get('concept') in concepts
               for m in r.get('mentions', [])):
            days.append(day_of(r['occurred']['latest']))
    return sorted(days)


def _positives(patient, concepts, codes):
    """The days of the patient's positive records of `concepts` (present patient mentions, coded records), any source."""
    by_code = {v: k for k, v in codes.items()}
    days = []
    for r in patient['records']:
        if r['kind'] == 'note':
            days += [day_of(r['occurred']['earliest']) for m in r.get('mentions', [])
                     if m.get('assertion') == 'present' and m.get('experiencer') == 'patient' and m.get('concept') in concepts]
        elif r['kind'] != 'genetic_result':
            c = by_code.get(((r.get('coding') or {}).get('system'), (r.get('coding') or {}).get('code')))
            if c in concepts:
                days.append(day_of(r['occurred']['earliest']))
    return sorted(days)


def _clone(patient):
    """A group-K clone: a new id (`<id>-k`), every record id (and `supersedes`) suffixed likewise; no other change."""
    out = copy.deepcopy(patient)
    out['patient_id'] = patient['patient_id'] + K_SUFFIX
    for r in out['records']:
        r['record_id'] = r['record_id'] + K_SUFFIX
        if r.get('supersedes'):
            r['supersedes'] = r['supersedes'] + K_SUFFIX
        r['truth_event_id'] = None
    out['truth'] = {'condition_group': (patient.get('truth') or {}).get('condition_group'), 'events': []}
    return out


def crafted_cohort(page):
    """(cohort, manifest): the crafted cohort of plan 6.2 built from the page cohort `page` (a dict), deterministic.

    The original 48 keep their ids and carry every crafted input except group K's; group K is the 48 clones (`<id>-k`) carrying
    only group K's inputs. The hierarchy (`developmental_concern`, the parent of dev_regression) is the cohort's, so it holds for
    both. The excluded dev_regression records live in the pass's own store (`craft_store`), listed in the manifest."""
    cohort = copy.deepcopy(page)
    concepts = cohort['concepts']
    concepts[PARENT] = {'label': 'Developmental concern (W17 crafted)', 'kind': 'phenotype', 'parents': [], 'classes': [],
                        'codings': [{'system': 'local', 'code': 'W17-DEVCONCERN', 'display': 'Developmental concern'}]}
    concepts['dev_regression'] = {**concepts['dev_regression'], 'parents': [PARENT]}
    codes = _codes(concepts)
    originals = sorted(cohort['patients'], key=lambda p: p['patient_id'])
    manifest = {'rule': 'w17_crafted_v1', 'page_sha256': hashlib.sha256(json.dumps(page, sort_keys=True).encode()).hexdigest(),
                'patients': {}, 'excluded_rows': [], 'k': {}, 'k_bound': K_BOUND, 'inputs': list(CRAFTED_INPUTS)}
    clones = [_clone(p) for p in originals]           # before the original 48 gain their inputs
    for i, p in enumerate(originals):
        pid = p['patient_id']
        birth, lc = day_of(p['birth_date']), day_of(p['follow_up']['last_contact'])
        notes = sorted(day_of(r['occurred']['latest']) for r in p['records'] if r['kind'] == 'note')
        first, span = notes[0], (lc - notes[0]).days
        rid = lambda k: f'{pid}-W{k:02d}'        # noqa: E731
        add, inputs = [], {}
        # family and hypothetical mentions of dev_regression at birth + 30 days (they move the `first` negative if kept)
        d_fh = birth + dt.timedelta(days=30)
        add.append(_note(pid, rid(1), d_fh, [
            {'text': 'Family history: no developmental regression in the father.', 'concept': 'dev_regression',
             'assertion': ABSENT, 'experiencer': 'family'},
            {'text': 'Watch for any regression of skills.', 'concept': 'dev_regression', 'assertion': 'hypothetical',
             'experiencer': 'patient'}]))
        inputs['family_hypothetical'] = {'day': d_fh.isoformat(), 'record': rid(1)}
        # a negation superseded by an amendment without it, at birth + 45 days
        d_sup = birth + dt.timedelta(days=45)
        add.append(_note(pid, rid(2), d_sup, [{'text': 'No regression of motor or language skills.', 'concept': 'dev_regression',
                                               'assertion': ABSENT, 'experiencer': 'patient'}]))
        add.append(_note(pid, rid(3), d_sup, [{'text': 'Amended: review deferred.', 'concept': 'feeding_difficulty',
                                               'assertion': 'possible', 'experiencer': 'patient'}],
                         label='Clinic letter, amended (W17 crafted)', supersedes=rid(2), status='amended', recorded_days=2))
        inputs['superseded_negation'] = {'day': d_sup.isoformat(), 'record': rid(2), 'amendment': rid(3)}
        # the hierarchy's negation, late (after every dev_regression negation): "no developmental concerns"
        d_h = lc - dt.timedelta(days=7)
        add.append(_note(pid, rid(4), d_h, [{'text': 'No developmental concerns.', 'concept': PARENT, 'assertion': ABSENT,
                                             'experiencer': 'patient'}]))
        inputs['hierarchy'] = {'day': d_h.isoformat(), 'record': rid(4)}
        # a letter negation of a gene, with no structured negative of it
        d_lg = frac(first, lc, 0.5)
        add.append(_note(pid, rid(5), d_lg, [{'text': 'No relevant variant in PCDH19.', 'concept': 'gene:' + LETTER_GENE,
                                              'assertion': ABSENT, 'experiencer': 'patient'}]))
        inputs['letter_gene_negation'] = {'day': d_lg.isoformat(), 'record': rid(5)}
        # NRV -> pathogenic -> NRV, linked by `supersedes`: only the first report is a negative
        t0 = frac(first, lc, 0.30)
        t1, t2, t3 = frac(first, lc, 0.33), frac(first, lc, 0.40), frac(first, lc, 0.47)
        add.append(_gene_record(rid(6), CHAIN_GENE, t0, t1, 'no relevant variant'))
        add.append(_gene_record(rid(7), CHAIN_GENE, t0, t2, 'pathogenic', supersedes=rid(6), status='amended'))
        add.append(_gene_record(rid(8), CHAIN_GENE, t0, t3, 'no relevant variant', supersedes=rid(7), status='amended'))
        inputs['chain_nrv_path_nrv'] = {'reports': [t1.isoformat(), t2.isoformat(), t3.isoformat()], 'records': [rid(6), rid(7), rid(8)]}
        # a benign (even) or likely benign (odd) SCN1A result
        d_b = frac(first, lc, 0.45)
        klass = 'benign' if i % 2 == 0 else 'likely benign'
        add.append(_gene_record(rid(9), BENIGN_GENE, d_b, d_b, klass))
        inputs['benign' if i % 2 == 0 else 'likely_benign'] = {'day': d_b.isoformat(), 'record': rid(9)}
        # an unclassified SCN1A record: early on even patients (it can displace a `first`), late on odd ones (a `last`)
        d_u = frac(first, lc, 0.10 if i % 2 == 0 else 0.90)
        add.append(_gene_record(rid(10), UNDETERMINED_GENE, d_u, d_u, None))
        inputs['undetermined_early' if i % 2 == 0 else 'undetermined_late'] = {'day': d_u.isoformat(), 'record': rid(10)}
        # two NRV records of one gene with overlapping ranges (the gene unit is the record)
        d_o = frac(first, lc, 0.60)
        add.append(_gene_record(rid(11), OVERLAP_GENE, d_o, d_o + dt.timedelta(days=4), 'no relevant variant',
                                occurred_to=d_o + dt.timedelta(days=10)))
        add.append(_gene_record(rid(12), OVERLAP_GENE, d_o + dt.timedelta(days=5), d_o + dt.timedelta(days=20), 'no relevant variant',
                                occurred_to=d_o + dt.timedelta(days=15)))
        inputs['two_nrv_overlapping'] = {'records': [rid(11), rid(12)]}
        # a positive dev_regression record in ehr at birth + 10 days (ehr then records dev_regression; S3's window below)
        d_e = birth + dt.timedelta(days=10)
        add.append(_positive(rid(13), 'dev_regression', d_e, codes))
        inputs['ehr_positive_early'] = {'day': d_e.isoformat(), 'record': rid(13)}
        # excluded dev_regression records: in the pass's own store (`craft_store`), one row per patient
        d_x = frac(first, lc, 0.65)
        manifest['excluded_rows'].append({'patient_id': pid, 'concept': EXCLUDED_CONCEPT, 'day': d_x.isoformat()})
        inputs['excluded_dev_regression'] = {'day': d_x.isoformat()}
        p['records'] = p['records'] + add
        # S3 (T13): the window that ends before the letters' coverage starts (the letters' first record), with ehr covering
        letters_first = min(day_of(r['occurred']['earliest']) for r in p['records'] if r['source'] == CRAFTED_SOURCE_LETTERS)
        manifest['patients'][pid] = {'group': 'original', 'birth': birth.isoformat(), 'last_contact': lc.isoformat(),
                                     'inputs': inputs, 's3_window_end': (letters_first - dt.timedelta(days=1)).isoformat()}
    # group K: AP on the first 24 clean clones in id order, PAP on the rest (T4)
    clean = [c for c in clones if not _positives(c, ('dev_regression', 'hypomelanotic_macule'), codes)]
    ap = {c['patient_id'] for c in clean[:AP_PER_K]}
    for c in clones:
        pid = c['patient_id']
        birth, lc = day_of(c['birth_date']), day_of(c['follow_up']['last_contact'])
        notes = sorted(day_of(r['occurred']['latest']) for r in c['records'] if r['kind'] == 'note')
        d_k = mid(notes[0], lc)
        rid = lambda k: f'{pid}-W{k:02d}'        # noqa: E731
        add = [_note(pid, rid(1), d_k, [
            {'text': 'No regression of motor or language skills.', 'concept': 'dev_regression', 'assertion': ABSENT, 'experiencer': 'patient'},
            {'text': 'Skin examination: no hypomelanotic macules.', 'concept': 'hypomelanotic_macule', 'assertion': ABSENT,
             'experiencer': 'patient'},
            {'text': 'No developmental concerns.', 'concept': PARENT, 'assertion': ABSENT, 'experiencer': 'patient'}])]
        c['records'] = c['records'] + add
        entry = {'group': 'K', 'clone_of': pid[:-len(K_SUFFIX)], 'birth': birth.isoformat(), 'last_contact': lc.isoformat(),
                 'd_k': d_k.isoformat(), 'assignment': 'AP' if pid in ap else 'PAP', 'placements': {}}
        k = 2
        for concept in LETTER_CONCEPTS:
            binds = {concept} | ({PARENT} if concept == 'dev_regression' else set())   # the closure: an ancestor's negation binds
            negs = _negations(c, binds)
            late = mid(negs[-1], lc)
            if late <= negs[-1]:       # no whole day between (C007): the last-contact day, inside the window (K_LATE_ON_LAST_CONTACT)
                late = lc
            placements = {'last_negation': negs[-1].isoformat(), 'late_positive': late.isoformat(),
                          'late_interval': [negs[-1].isoformat(), lc.isoformat()]}
            c['records'].append(_positive(rid(k), concept, late, codes))
            k += 1
            if entry['assignment'] == 'PAP':
                early = mid(birth, negs[0])
                placements.update(first_negation=negs[0].isoformat(), early_positive=early.isoformat(),
                                  early_interval=[birth.isoformat(), negs[0].isoformat()])
                c['records'].append(_positive(rid(k), concept, early, codes))
                k += 1
            entry['placements'][concept] = placements
        manifest['k'][pid] = entry
        manifest['patients'][pid] = entry
    cohort['patients'] = originals + clones
    manifest['ap'] = sorted(ap)
    manifest['clean'] = [c['patient_id'] for c in clean]
    return cohort, manifest


def placements_fit(manifest):
    """6.2's fixture, first half: every K placement strictly inside its interval (a day apart from each end), and D_K inside
    [first letter, last contact]. Returns the misfits (empty: all fit)."""
    bad = []
    for pid, e in manifest['k'].items():
        lc = day_of(e['last_contact'])
        if not day_of(e['d_k']) < lc:
            bad.append([pid, 'd_k', e['d_k']])
        for concept, pl in e['placements'].items():
            for which in ('late', 'early'):
                if f'{which}_positive' not in pl:
                    continue
                lo, hi = (day_of(x) for x in pl[f'{which}_interval'])
                at = day_of(pl[f'{which}_positive'])
                # strictly inside; the late positive may sit on the last-contact day when no whole day is between
                # (K_LATE_ON_LAST_CONTACT: C007's last negation is the day before its last contact)
                if not (lo < at < hi or (which == 'late' and lo < at == hi)):
                    bad.append([pid, concept, which, pl[f'{which}_interval'], pl[f'{which}_positive']])
    return bad


def crafted_bytes(page_path=None):
    """The crafted cohort and manifest as written (sorted keys, two-space indent): byte-stable."""
    page = json.loads(Path(page_path or page_cohort()).read_text())
    cohort, manifest = crafted_cohort(page)
    return (json.dumps(cohort, indent=1, ensure_ascii=False) + '\n').encode(), \
        (json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode()


def craft(args):
    cohort_bytes, manifest_bytes = crafted_bytes(getattr(args, 'page', None))
    Path(args.output).write_bytes(cohort_bytes)
    if getattr(args, 'manifest', None):
        Path(args.manifest).write_bytes(manifest_bytes)
    manifest = json.loads(manifest_bytes)
    print(json.dumps({'cohort': args.output, 'cohort_sha256': hashlib.sha256(cohort_bytes).hexdigest(),
                      'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(), 'patients': len(manifest['patients']),
                      'ap': len(manifest['ap']), 'misfits': placements_fit(manifest)}))
    return 0


def window_of(entry):
    """A crafted patient's own window, [birth, the end of the last-contact day], in minutes from birth (the served clock)."""
    return {'start': 0, 'end': (day_of(entry['last_contact']) - day_of(entry['birth'])).days * DAY_MINUTES + DAY_MINUTES - 1}


def craft_store(tmp, name='crafted'):
    """The crafted pass's own store: the crafted cohort written under `tmp`, built (with its sidecar) in its own root, and its
    `excluded_records` extended by the manifest's rows (one day long, reason `w17_crafted`), as W6's `craft_excluded` did. Never
    the served store, never a ruled seed. Returns a `w4.Cohort` with `.manifest`."""
    si = code('patterns.synthetic_ingest')
    cohort_bytes, manifest_bytes = crafted_bytes()
    path = Path(tmp) / f'cohort-{name}.json'
    path.write_bytes(cohort_bytes)
    cohort = w4.Cohort(name, path, Path(tmp) / f'root-{name}', [], {}, {})
    cohort.manifest = json.loads(manifest_bytes)
    idx = dict((pid, i) for i, pid in cohort.store.query('SELECT patient_idx, patient_id FROM patients'))
    rows = [(idx[r['patient_id']], CRAFTED_REASON, r['concept'], si.micros(iso(day_of(r['day']))),
             si.micros(iso(day_of(r['day']), '23:59')), CRAFTED_REASON, 1) for r in cohort.manifest['excluded_rows']]
    cohort.store.db.executemany('INSERT INTO excluded_records (patient_idx, source, concept, start_lo, start_hi, reason, n) '
                                'VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
    cohort.crafted_rows = len(rows)
    return cohort


def neg_step(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'occurrence': occurrence, 'polarity': ABSENT}


def pos_step(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'occurrence': occurrence}


def request(steps, relations=(), windows=None, conditions=None, scope='within', budget='0', relaxations=(),
            search_budget=HOSTED_SEARCH_BUDGET, **extra):
    """A served request body (minutes from birth), as the page's translator writes one."""
    return {'query': {'profile': 'trajectory-graph-1.0', 'scope': scope, 'budget': budget, 'steps': list(steps),
                      'relations': list(relations), 'relaxations': list(relaxations), 'search_budget': search_budget},
            'conditions': conditions, 'windows': windows or {}, **extra}


def before(a, b, rid='r'):
    """`a` before `b` (an `after` relation from a to b, no maximum)."""
    return {'id': rid, 'kind': 'after', 'from': a, 'to': b, 'min': 0}


def bracket_requests(windows):
    """Group K's 18 letter bracket requests (6.3): 3 letter concepts x N any/first/last x P any/first, "X documented absent (N),
    then X (P), N before P", under stated findings."""
    out = []
    for concept in LETTER_CONCEPTS:
        for n_occ in ('any', 'first', 'last'):
            for p_occ in ('any', 'first'):
                out.append((f'bracket {concept} N {n_occ} P {p_occ}',
                            request([neg_step('N', concept, n_occ), pos_step('P', concept, p_occ)], [before('N', 'P')], windows)))
    return out


def both_bound(r):
    """A result with N and P both bound: exact or possible, its binding naming both."""
    return r['status'] in FOUND and {'N', 'P'} <= set((r.get('binding') or {}).keys())


def fixture_check(cohort):
    """6.2's fixture on the crafted store: the placements (`placements_fit`), and the 18 letter bracket requests on group K
    (each K patient's own window), exactly K_BOUND results with N and P both bound (AP 6, PAP 3 per patient and concept)."""
    man = cohort.manifest
    windows = {pid: window_of(e) for pid, e in man['patients'].items()}
    out = {'misfits': placements_fit(man), 'bound': 0, 'per_request': {}, 'unexpected': []}
    expected = {'AP': {'any': 2, 'first': 2, 'last': 2}, 'PAP': {'any': 1, 'first': 1, 'last': 1}}
    for name, spec in bracket_requests(windows):
        answer, refused = cohort.served(copy.deepcopy(spec))
        if answer is None:
            out['unexpected'].append([name, 'refused', refused])
            continue
        n_occ, p_occ = name.split(' N ')[1].split(' P ')
        got = 0
        for r in answer['results']:
            e = man['k'].get(r['patient_id'])
            if e is None:
                continue
            bound = both_bound(r)
            got += bound
            want = e['assignment'] == 'AP' or p_occ == 'any'
            if bound != want:
                out['unexpected'].append([name, r['patient_id'], e['assignment'], r['status'], r.get('reason')])
        out['per_request'][name] = got
        out['bound'] += got
    out['ok'] = not out['misfits'] and out['bound'] == K_BOUND and not out['unexpected']
    del expected
    return out


def fixture(args):
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='w17-fixture-') as tmp:
        cohort = craft_store(tmp)
        try:
            report = fixture_check(cohort)
            report['crafted_rows'] = cohort.crafted_rows
        finally:
            cohort.close()
    report['seconds'] = round(time.perf_counter() - started)
    report['k_bound'] = K_BOUND
    print(json.dumps({k: report[k] for k in ('ok', 'bound', 'k_bound', 'misfits', 'seconds')}))
    if getattr(args, 'output', None):
        w4.write(args.output, report)
    return 0 if report['ok'] else 1


# --- command line ------------------------------------------------------------------------------------------------------------------

COMMANDS = {'craft': craft, 'fixture': fixture}


def exit_code(report):
    if isinstance(report, int):
        return report
    return 1 if report.get('failure_total') or report.get('floors_short') else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    c = sub.add_parser('craft')
    c.add_argument('--output', required=True)
    c.add_argument('--manifest')
    c.add_argument('--page', help='the page cohort file (default: the served one)')
    c = sub.add_parser('fixture')
    c.add_argument('--output')
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    return exit_code(COMMANDS[args.command](args))


if __name__ == '__main__':
    sys.exit(main())
