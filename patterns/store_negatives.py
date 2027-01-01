"""Documented absences in the execution store (roadmap W17): a step with `polarity: "absent"`, "X documented absent".

A negative step binds only *negative records*: statements, written at a known time, that a concept was absent. The
execution store holds none, so they live in a *sidecar* beside the snapshot (`<snapshot>.negatives/`, a sibling
directory, never inside it): the snapshot's identity, its files and every answer to a request without a negative step
stay byte for byte as they are. `patterns/execution_store.py`, the converter and the build are untouched, and no build
loads this module; the store's dispatcher (`store_conditions.match`) routes a request with a negative step here.

What a negative record is (`NEGATIVES_RULE`), and nothing else:
- (L) a letter's mention with assertion `absent` and experiencer `patient`, of a concept that is not a gene, in a note
  that is performed and not superseded (the converter's own two tests, written again here: they are inline in
  `synthetic_ingest.convert_patient`), timed by the letter's own date range (the note's `occurred`), never D30's range;
- (G) for a coded genetic result, each report classified no relevant variant, benign or likely benign before the
  record's first finding or unclassified report (D38's order), timed at that report's `recorded_at`.
Each is a point with its own variable, listing its own concept. A negative step of concept C binds the negative records
of C or of an ancestor of C (the closure runs downward: "no seizures" documents febrile seizures absent).

The sidecar (`build`, `open_sidecar`): `negatives.parquet` (patient_idx, negative_id, source, kind, concept, start_lo,
start_hi, evidence) and `manifest.json` (the rule, the snapshot id, the cohort's sha256, this module's sha256, the Parquet
file's sha256, the patient set's sha256, the row count). Its identity, `negatives_id`, is the sha256 of the manifest. It
is read into a Python dict once per snapshot (the caller holds the store's lock) and verified on open: a missing sidecar
is `NEGATIVES_NOT_BUILT`, one that is not the snapshot's (its id, or its file's digest) `NEGATIVES_SNAPSHOT_MISMATCH`;
`check_cohort` refuses one built from another cohort (`NEGATIVES_SNAPSHOT_MISMATCH`) or over other patients
(`NEGATIVES_NOT_THE_SERVED_COHORT`).

A request (`match`): the plain profile, or profile 1.3 (coded only) without step entries. A condition entry on a negative
step is `NEGATIVE_STEP_CONDITIONED`, any other step condition entry `NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED`, any other
profile likewise. The answer is the store's own rule with negative steps added:
- candidates: a positive step's patients from the postings, a negative step's from the sidecar, intersected; no time
  pruning (the posting summaries hold no negative record);
- loading: the store's loader for the positive steps (with D39's left-out kinds dropped), plus each candidate's negative
  records of the requested concepts, each listing the `documented-absent:` names of the negative steps it can bind; rows of
  a left-out kind are left out;
- matching: the engine on the internal query, in this process, inside `negatives_loaded()` (a `workers` argument is
  accepted and ignored: the worker pools never see the context);
- coverage: the store's rule (`COVERAGE_RULE`, its text unchanged), a negative step recorded by the sources holding a
  negative record that can bind it (`recorders`);
- excluded records: the store's rule for positive steps; never applied to a negative step, except that an unclassified
  genetic record of the step's gene is an excluded record of a negative gene step (as of a positive one, D38);
- the context: the store's, plus `negatives_id` and the rule.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import execution_store as es
from . import store_conditions_coded as cc
from . import trajectory_graph as tg
from ._resources import ROOT

MODULE_PATH = 'patterns/store_negatives.py'
SUFFIX = '.negatives'
PARQUET, MANIFEST = 'negatives.parquet', 'manifest.json'
NEGATIVES_RULE = ('documented_v1: a negative record is (L) a letter mention asserted absent of the patient, of a concept '
                  'that is not a gene, in a performed note no record supersedes, a point within the letter\'s own date '
                  'range; or (G) a report of a coded genetic result classified no relevant variant, benign or likely '
                  'benign before the record\'s first finding or unclassified report, a point at its recorded_at. A '
                  'negative step binds the negative records of its concept or of an ancestor of it; a positive step never '
                  'binds one, and one is never a record of X for an absence. Coverage: the store\'s rule, a negative step '
                  'recorded by the sources holding a negative record that can bind it. Excluded records: never applied to '
                  'a negative step, except an unclassified genetic record of its gene')
# The converter's tests, written again (synthetic_ingest.PERFORMED, MENTION_KINDS; a test pins them equal).
PERFORMED = (None, 'active', 'final', 'amended', 'stopped')
NOTE_KINDS = ('note',)
GENE_PREFIX = 'gene:'
LETTER_KIND, GENE_KIND = 'mention', 'genetic_result'
# D38's classes (store_conditions_gene.NEGATIVE, NOT_NEGATIVE; a test pins them equal).
NEGATIVE = ('no relevant variant', 'benign', 'likely benign')
NOT_NEGATIVE = ('pathogenic', 'likely pathogenic', 'uncertain significance', 'homozygous deletion')

# Planted defects (tools/w17_measure.py and the tests only; None in every real run). Each names the miss it plants.
DEFECTS = ('negatives_not_loaded', 'negative_time_d30', 'hypothetical_or_family_kept', 'gene_letter_negation_counted',
           'gene_negative_after_finding', 'gene_benign_not_negative', 'coded_only_keeps_letter_negatives',
           'negative_closure_upward', 'prune_drops_negative_patients', 'exclusions_applied_to_negative',
           'undetermined_ignored_for_negative_gene', 'superseded_note_negation_kept', 'negative_description_missing',
           'coverage_by_positive_sources', 'negative_coverage_ignored')
# Elsewhere: `context_negatives_id_always` (store_conditions._NEGATIVES_DEFECT), `child_builds_sidecar`
# (demos/mockups/store_trajectory._W17_DEFECT) and `negatives_not_renamed` (trajectory_graph._W17_DEFECT, the trusted path).
_DEFECT = None


class NegativesError(es.StoreError):
    """A refusal of this module (a StoreError, so the server reports its code)."""


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _canonical(value):
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False)


def module_digest():
    return _sha((ROOT / MODULE_PATH).read_bytes())


def sidecar_path(snapshot):
    """The sidecar's directory: a sibling of the snapshot directory, never inside it."""
    snapshot = Path(snapshot)
    return snapshot.parent / (snapshot.name + SUFFIX)


def cohort_digest(cohort):
    return _sha(_canonical(cohort).encode('utf-8'))


def _micros(text):
    from . import synthetic_ingest as si   # the clock only (micros from 0001-01-01, patient-local)
    return si.micros(text)


# Building.

def letter_negatives(cohort):
    """{patient_id: [row]} of (L) letter negations, from the cohort's records (no generator truth is read)."""
    out = {}
    for patient in cohort['patients']:
        rows = out.setdefault(patient['patient_id'], [])
        records = patient['records']
        superseded = {(r['source'], r['supersedes']) for r in records if r.get('supersedes')}
        for record in records:
            if record['kind'] not in NOTE_KINDS:
                continue
            gone = (record['source'], record['record_id']) in superseded and _DEFECT != 'superseded_note_negation_kept'
            if gone or record.get('status') not in PERFORMED:
                continue
            lo, hi = _micros(record['occurred']['earliest']), _micros(record['occurred']['latest'])
            if _DEFECT == 'negative_time_d30':  # planted: D30's backward range, from birth to the letter
                lo = _micros(patient['birth_date'][:10] + 'T00:00')
            for i, m in enumerate(record.get('mentions', [])):
                if m.get('assertion') != 'absent' and not (_DEFECT == 'hypothetical_or_family_kept'
                                                           and m.get('assertion') == 'hypothetical'):
                    continue
                if m.get('experiencer') != 'patient' and _DEFECT != 'hypothetical_or_family_kept':
                    continue
                if m['concept'].startswith(GENE_PREFIX) and _DEFECT != 'gene_letter_negation_counted':
                    continue
                rows.append({'negative_id': f"{record['source']}/{record['record_id']}#n{i}", 'source': record['source'],
                             'kind': LETTER_KIND, 'concept': m['concept'], 'start_lo': lo, 'start_hi': hi,
                             'evidence': {'record_id': record['record_id'], 'source': record['source'],
                                          'record_kind': record['kind'],
                                          'occurred': {k: record['occurred'].get(k) for k in
                                                       ('earliest', 'latest', 'precision', 'as_written')},
                                          'mention': {k: m.get(k) for k in ('span', 'text', 'assertion', 'experiencer')}}})
    return out


def report_negatives(reports):
    """[(index, report)] of the negative reports of one genetic record before its first finding or unclassified report,
    in D38's order (recorded_at, then supersession order)."""
    order = sorted(range(len(reports)), key=lambda i: (reports[i]['recorded_at'], i))
    out = []
    for i in order:
        c = reports[i].get('classification')
        negative = c in NEGATIVE[:1] if _DEFECT == 'gene_benign_not_negative' else c in NEGATIVE
        if negative:
            out.append((i, reports[i]))
            continue
        if _DEFECT == 'gene_negative_after_finding':
            continue
        break
    return out


def gene_negatives(store, cohort=None):
    """{patient_idx: [row]} of (G) gene negatives, from the snapshot's genetic results' `gene_reports` (D38). The
    report's `method` (C7's description; the snapshot does not keep it) is read from the cohort file's record of that
    report, else of the result's own record."""
    from . import store_conditions_gene as gc
    methods = {}
    for patient in (cohort or {}).get('patients', []):
        for r in patient['records']:
            if r['kind'] == GENE_KIND and (r.get('attributes') or {}).get('method'):
                methods[(patient['patient_id'], r['record_id'])] = r['attributes']['method']
    pid_of = dict(store.query('SELECT patient_idx, patient_id FROM patients')) if methods else {}
    kinds = list(gc.label_kinds(store))
    rows = store.query(f"""SELECT e.patient_idx, e.event_id, e.source, e.kind, ec.concept, ev.evidence
                           FROM events e JOIN event_concepts ec USING (patient_idx, event_id)
                           JOIN event_evidence ev USING (patient_idx, event_id)
                           WHERE e.kind IN {es._in(kinds)} ORDER BY e.patient_idx, e.event_id, ec.concept""", kinds)
    out = {}
    for idx, eid, source, kind, concept, evidence in rows:
        evidence = json.loads(evidence) if evidence else {}
        reports = evidence.get('gene_reports')
        if not isinstance(reports, list) or not reports:
            continue
        for k, report in report_negatives(reports):
            t = report['recorded_at']
            out.setdefault(idx, []).append({
                'negative_id': f'{eid}#g{k}', 'source': source, 'kind': GENE_KIND, 'concept': concept, 'start_lo': t,
                'start_hi': t, 'evidence': {'record_id': evidence.get('record_id'), 'source': source, 'event_id': eid,
                                            'coding': evidence.get('coding'),
                                            'report': {'record_id': report.get('record_id'), 'recorded_at': t,
                                                       'classification': report.get('classification'),
                                                       'method': methods.get((pid_of.get(idx), report.get('record_id')))
                                                       or methods.get((pid_of.get(idx), evidence.get('record_id')))}}})
    return out


def build(cohort, store, directory=None):
    """Write the sidecar of `store` (built from `cohort`) beside its snapshot, and return its manifest. The directory
    must not exist (a sidecar is written once, as a snapshot is)."""
    import duckdb
    target = Path(directory) if directory is not None else sidecar_path(store.path)
    by_id = dict((pid, idx) for idx, pid in store.query('SELECT patient_idx, patient_id FROM patients'))
    rows = []
    for pid, mine in letter_negatives(cohort).items():
        if pid in by_id:
            rows += [{'patient_idx': by_id[pid], **r} for r in mine]
    for idx, mine in gene_negatives(store, cohort).items():
        rows += [{'patient_idx': idx, **r} for r in mine]
    rows.sort(key=lambda r: (r['patient_idx'], r['negative_id'], r['concept']))
    target.mkdir(parents=True, exist_ok=False)
    con = duckdb.connect()
    try:
        con.execute('CREATE TABLE n (patient_idx INTEGER, negative_id VARCHAR, source VARCHAR, kind VARCHAR, '
                    'concept VARCHAR, start_lo BIGINT, start_hi BIGINT, evidence VARCHAR)')
        con.executemany('INSERT INTO n VALUES (?, ?, ?, ?, ?, ?, ?, ?)',
                        [(r['patient_idx'], r['negative_id'], r['source'], r['kind'], r['concept'], r['start_lo'],
                          r['start_hi'], _canonical(r['evidence'])) for r in rows])
        con.execute(f"COPY (SELECT * FROM n ORDER BY patient_idx, negative_id, concept) TO '{target / PARQUET}' "
                    "(FORMAT PARQUET)")
    finally:
        con.close()
    manifest = {'rule': NEGATIVES_RULE, 'snapshot_id': store.snapshot_id, 'cohort_sha256': cohort_digest(cohort),
                'module_sha256': module_digest(), 'parquet_sha256': _sha((target / PARQUET).read_bytes()),
                'patients_sha256': _sha('\n'.join(sorted(p['patient_id'] for p in cohort['patients'])).encode()),
                'rows': len(rows)}
    (target / MANIFEST).write_text(_canonical(manifest))
    return manifest


# Opening.

class Sidecar:
    """A verified sidecar, read: `rows[patient_idx]` the patient's rows; `id` the manifest's sha256."""

    def __init__(self, directory, manifest, rows):
        self.directory, self.manifest, self.rows = directory, manifest, rows
        self.id = _sha(_canonical(manifest).encode('utf-8'))
        self.by_id = {(idx, r['negative_id']): r for idx, mine in rows.items() for r in mine}


_OPEN = {}  # (directory, snapshot id, files digest) -> Sidecar; a snapshot and its sidecar never change. Verified on the
# first open only: a later change to the files on disk is not seen by this process (the served image is read-only).


def open_sidecar(store):
    """The store's sidecar, verified against the snapshot (cached per snapshot)."""
    directory = sidecar_path(store.path)
    key = (str(directory), store.snapshot_id, store.files_digest)
    if key in _OPEN:
        return _OPEN[key]
    if not (directory / MANIFEST).is_file() or not (directory / PARQUET).is_file():
        raise NegativesError('NEGATIVES_NOT_BUILT', str(directory.name))
    manifest = json.loads((directory / MANIFEST).read_text())
    if manifest.get('snapshot_id') != store.snapshot_id or manifest.get('rule') != NEGATIVES_RULE:
        raise NegativesError('NEGATIVES_SNAPSHOT_MISMATCH', 'snapshot')
    data = (directory / PARQUET).read_bytes()
    if _sha(data) != manifest.get('parquet_sha256'):
        raise NegativesError('NEGATIVES_SNAPSHOT_MISMATCH', 'file')
    import duckdb
    con = duckdb.connect()
    try:
        found = con.execute(f"SELECT patient_idx, negative_id, source, kind, concept, start_lo, start_hi, evidence "
                            f"FROM read_parquet('{directory / PARQUET}') ORDER BY patient_idx, negative_id, concept").fetchall()
    finally:
        con.close()
    rows = {}
    for idx, nid, source, kind, concept, lo, hi, evidence in found:
        rows.setdefault(idx, []).append({'negative_id': nid, 'source': source, 'kind': kind, 'concept': concept,
                                         'start_lo': lo, 'start_hi': hi, 'evidence': json.loads(evidence)})
    if len(found) != manifest.get('rows'):
        raise NegativesError('NEGATIVES_SNAPSHOT_MISMATCH', 'rows')
    sidecar = Sidecar(directory, manifest, rows)
    _OPEN[key] = sidecar
    return sidecar


def check_cohort(store, cohort):
    """Refuse a sidecar built from another cohort, or over another set of patients than the snapshot's and the cohort's."""
    sidecar = open_sidecar(store)
    if sidecar.manifest.get('cohort_sha256') != cohort_digest(cohort):
        raise NegativesError('NEGATIVES_SNAPSHOT_MISMATCH', 'cohort')
    ids = sorted(pid for pid, in store.query('SELECT patient_id FROM patients'))
    mine = sorted(p['patient_id'] for p in cohort['patients'])
    if ids != mine or sidecar.manifest.get('patients_sha256') != _sha('\n'.join(mine).encode()):
        raise NegativesError('NEGATIVES_NOT_THE_SERVED_COHORT')
    return sidecar


def describe(store, patient_idx, negative_id):
    """What a bound negative record is, for the page: its kind, source, time and evidence; None if the sidecar holds no
    such record (or under the planted `negative_description_missing`)."""
    if _DEFECT == 'negative_description_missing':
        return None
    row = open_sidecar(store).by_id.get((patient_idx, negative_id))
    if row is None:
        return None
    ev = row['evidence']
    out = {'id': negative_id, 'kind': row['kind'], 'source': row['source'], 'record_id': ev.get('record_id'),
           'polarity': 'absent', 'concept': row['concept'], 'start': [row['start_lo'], row['start_hi']]}
    if row['kind'] == LETTER_KIND:
        out.update(record_kind=ev.get('record_kind'), display=(ev.get('mention') or {}).get('text'),
                   span=(ev.get('mention') or {}).get('span'), as_written=(ev.get('occurred') or {}).get('as_written'))
    else:
        out.update(record_kind=GENE_KIND, display=(ev.get('coding') or {}).get('display'),
                   classification=(ev.get('report') or {}).get('classification'),
                   method=(ev.get('report') or {}).get('method'),
                   report_record_id=(ev.get('report') or {}).get('record_id'))
    return out


# The request.

def is_negative_request(query):
    """The gate, on a request as sent: some step has `polarity: "absent"` (malformed reads as no)."""
    return isinstance(query, dict) and isinstance(query.get('steps'), list) and bool(tg.negative_steps(query))


def _kinds(conditions, query):
    """The kinds a request leaves out: () for the plain profile, profile 1.3's `exclude_kinds` otherwise. Every other
    profile, and any step entry, is refused by name (W17 refuses conditions beside a negative step, Q6)."""
    if conditions is None:
        return ()
    if not isinstance(conditions, dict):
        raise es.StoreError('INVALID_CONDITIONS', 'conditions')
    steps = conditions.get('steps') or {}
    negative = tg.negative_steps(query)
    if isinstance(steps, dict) and any(sid in negative for sid in steps):
        raise NegativesError('NEGATIVE_STEP_CONDITIONED', ', '.join(sorted(sid for sid in steps if sid in negative)))
    if steps or conditions.get('profile') != cc.CONDITIONS_PROFILE_1_3 or conditions.get('relaxations', []) != [] \
            or not set(conditions) <= {'profile', 'steps', 'relaxations', 'exclude_kinds'}:
        raise NegativesError('NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED', str(conditions.get('profile')))
    return cc.exclude_kinds(conditions.get('exclude_kinds'))


def _prepare(query):
    """(PreparedQuery, alternatives, internal query) of a request with a negative step, validated where negatives are
    loaded, refused as the store refuses lists and end points (W4, W5), compiled (`es.engine_query`)."""
    with tg.negatives_loaded():
        tg.validate_query(query)
        es.refuse_alternatives(query, {})
        es.refuse_end_points(query, {})
        compiled, alternatives = (query, {}) if not es._needs_compiling(query) else es.compile_alternatives(query)
        pq = tg.PreparedQuery(compiled)
    return pq, alternatives, pq.query


def _wanted(store, query):
    """{negative step id: (its concept, the concepts whose negative records it binds)}: the concept and its ancestors
    through the snapshot's closure (the closure runs downward: an ancestor's negation documents the concept absent)."""
    out, negative = {}, tg.negative_steps(query)
    for s in query['steps']:
        if s['id'] not in negative:
            continue
        c = s['concept']
        ancestors = {a for a, in store.query('SELECT ancestor FROM concept_closure WHERE concept = ?', [c])}
        if _DEFECT == 'negative_closure_upward':  # planted: descendants' negations document the concept absent
            ancestors = {d for d, in store.query('SELECT concept FROM concept_closure WHERE ancestor = ?', [c])}
        out[s['id']] = (c, ancestors | {c})
    return out


def _negative_rows(sidecar, idx, wanted, kinds):
    """[(row, the negative steps it can bind)] of one patient's sidecar rows, kinds left out dropped."""
    out = []
    for row in sidecar.rows.get(idx, []):
        if row['kind'] in kinds and _DEFECT != 'coded_only_keeps_letter_negatives':
            continue
        steps = [sid for sid, (_, binds) in wanted.items() if row['concept'] in binds]
        if steps:
            out.append((row, steps))
    return out


def _negative_events(sidecar, idx, wanted, kinds, original):
    """One patient's negative records as engine events: a point each, `polarity: "absent"`, listing the concepts of the
    negative steps it can bind (`original`: {step: its concept}); the engine gives them their `documented-absent:` names
    (`trajectory_graph.with_polarity`, on the trusted path too), so a negative record can never bind a positive step. One
    event per record id (a record listing two concepts is one event carrying both)."""
    events = {}
    for row, steps in _negative_rows(sidecar, idx, wanted, kinds):
        e = events.setdefault(row['negative_id'], {'id': row['negative_id'], 'concepts': set(), 'polarity': 'absent',
                                                  'start': [row['start_lo'], row['start_hi']]})
        e['concepts'] |= {original[sid] for sid in steps}
    return [{**e, 'concepts': sorted(e['concepts'])} for _, e in sorted(events.items())]


def _candidates(store, sidecar, query, per_step, wanted, kinds):
    """(sorted candidate patient_idx, plan): positive steps by their postings (the store's filter), negative steps by
    the sidecar, intersected rarest first."""
    positive = {sid: cs for sid, cs in per_step.items() if sid not in wanted}
    es._known(store, sorted({c for cs in positive.values() for c in cs} | {c for c, _ in wanted.values()}))
    es._visible_to_exclusions(store, sorted({c for cs in positive.values() for c in cs}))
    plan = []
    for step, concepts in per_step.items():
        if step in wanted:
            patients = {idx for idx in sidecar.rows if _negative_rows(sidecar, idx, {step: wanted[step]}, kinds)}
            if _DEFECT == 'prune_drops_negative_patients':  # planted: only patients with a positive record of the concept
                c = wanted[step][0]
                patients &= {r[0] for r in store.query(
                    'SELECT DISTINCT patient_idx FROM concept_postings WHERE concept = ?', [c])}
        else:
            patients = {r[0] for r in store.query(
                f'SELECT DISTINCT patient_idx FROM concept_postings WHERE concept IN {es._in(concepts)}', concepts)}
        plan.append({'step': step, 'concepts': concepts, 'patients': patients})
    plan.sort(key=lambda s: (len(s['patients']), s['step']))
    survivors = None
    for s in plan:
        survivors = set(s['patients']) if survivors is None else survivors & s['patients']
        if not survivors:
            break
    return sorted(survivors or ()), [{'step': s['step'], 'concepts': s['concepts'], 'patients': len(s['patients'])}
                                     for s in plan]


def _recorders(sidecar, wanted, kinds, per_step):
    """{documented-absent name: the sources holding a negative record that can bind its step} (coverage)."""
    out = {}
    for sid, (c, binds) in wanted.items():
        name = per_step[sid][0]
        found = set()
        for idx in sidecar.rows:
            for row, steps in _negative_rows(sidecar, idx, {sid: (c, binds)}, kinds):
                found.add(row['source'])
        out[name] = found
    return out


def _undetermined(store, query, wanted, decided, windows_by_idx):
    """The excluded-records rule's input for negative gene steps: {patient_idx: ({step: admitted starts}, {step: all
    starts})} of each unclassified genetic record of the step's gene (D38: a record whose reports leave the finding
    undetermined, its start from the earliest to the latest recorded_at)."""
    from . import store_conditions_gene as gc
    genes = {sid: c for sid, (c, _) in wanted.items() if c.startswith(GENE_PREFIX)}
    if not genes or not decided or _DEFECT == 'undetermined_ignored_for_negative_gene':
        return {}
    kinds = list(gc.label_kinds(store))
    concepts = sorted(set(genes.values()))
    rows = store.query(f"""SELECT DISTINCT e.patient_idx, cc.ancestor, e.event_id, ev.evidence FROM events e
                           JOIN event_concepts ec USING (patient_idx, event_id)
                           JOIN concept_closure cc ON cc.concept = ec.concept
                           JOIN event_evidence ev USING (patient_idx, event_id)
                           WHERE e.kind IN {es._in(kinds)} AND cc.ancestor IN {es._in(concepts)}""", kinds + concepts)
    scope = query.get('scope', 'any')
    out = {}
    for idx, ancestor, eid, evidence in rows:
        if idx not in decided:
            continue
        reports = (json.loads(evidence) if evidence else {}).get('gene_reports')
        if not reports:
            continue
        verdict, span = gc.finding(reports)
        if verdict != 'undetermined':
            continue
        admitted, every = out.setdefault(idx, ({}, {}))
        for sid, c in genes.items():
            if c == ancestor:
                every.setdefault(sid, []).append(tuple(span))
                if es.admits_start(scope, windows_by_idx[idx], *span):
                    admitted.setdefault(sid, []).append(tuple(span))
    return out


def match_context(store, query, windows, conditions=None):
    """The store's context (`execution_store.match_context`, or D39's under coded only), plus the sidecar's identity
    and the rule; and its digest."""
    if conditions is None:
        context, _ = es.match_context(store, query, windows, None)
    else:
        context, _ = cc.match_context(store, query, windows, conditions)
    context = {**context, 'artifacts': {**context['artifacts'], MODULE_PATH: module_digest()},
               'negatives_id': open_sidecar(store).id, 'negatives_rule': NEGATIVES_RULE}
    return context, es._digest(context)


def candidates(store, query, conditions=None):
    """The patients who could match a request with a negative step, and the plan."""
    kinds = _kinds(conditions, query)
    pq, alternatives, internal = _prepare(query)
    sidecar = open_sidecar(store)
    per_step = es._step_concepts(internal, alternatives=alternatives)
    found, plan = _candidates(store, sidecar, query, per_step, _wanted(store, query), kinds)
    return {'patient_idx': found, 'plan': plan}


def match(store, query, windows, detail='full', chunk=es.CHUNK_PATIENTS, workers=1, conditions=None):
    """The store's answer to a request with a negative step (the module's docstring); `workers` is accepted and ignored."""
    if not (type(workers) is int and workers >= 1):
        raise es.StoreError('INVALID_WORKERS', repr(workers))
    if detail not in es.DETAILS:
        raise es.StoreError('INVALID_DETAIL', repr(detail))
    kinds = _kinds(conditions, query)
    pq, alternatives, internal = _prepare(query)
    sidecar = open_sidecar(store)
    given = query
    wanted = _wanted(store, query)
    original = {sid: c for sid, (c, _) in wanted.items()}
    patients = store.query('SELECT patient_idx, patient_id FROM patients ORDER BY patient_idx')
    linked = {idx for idx, in store.query('SELECT patient_idx FROM patients WHERE shared_variables')}
    by_id = {pid: idx for idx, pid in patients}
    unknown = sorted(set(windows) - set(by_id))
    if unknown:
        raise es.StoreError('UNKNOWN_WINDOW_PATIENT', ', '.join(unknown[:5]))
    windows_by_idx = {}
    for idx, pid in patients:
        w = windows.get(pid)
        if w is not None:
            es._check_window(pid, w)
        windows_by_idx[idx] = w
    pid_of = dict(patients)
    per_step = es._step_concepts(internal, alternatives=alternatives)
    found, plan = _candidates(store, sidecar, query, per_step, wanted, kinds)
    positive = {sid: cs for sid, cs in per_step.items() if sid not in wanted}
    live = [i for i in found if windows_by_idx[i] is not None]
    results = {}
    load = es.load_concepts(internal, positive, alternatives)
    for k in range(0, len(live), chunk):
        part = live[k:k + chunk]
        mine = [i for i in part if i in linked]
        if kinds:
            events, _ = cc._load_kept(store, part, load, mine, None, kinds, alternatives=alternatives)
        else:
            events = es._load_events(store, part, load, mine, alternatives=alternatives)
        with tg.negatives_loaded():
            for idx in part:
                own = [] if _DEFECT == 'negatives_not_loaded' else _negative_events(sidecar, idx, wanted, kinds, original)
                results[idx] = tg.match_prepared(
                    pq, {'patient_id': pid_of[idx], 'window': windows_by_idx[idx], 'events': events.get(idx, []) + own},
                    trusted=True)
        del events
    filtered = [idx for idx, _ in patients if windows_by_idx[idx] is not None and idx not in results]
    filtered_result = lambda idx: {'patient_id': pid_of[idx], 'status': 'none', 'reason': 'FILTERED', 'complete': True}
    nones = sorted(filtered + [idx for idx, r in results.items() if r['status'] == 'none'])
    recorders = {} if _DEFECT == 'negative_coverage_ignored' else _recorders(sidecar, wanted, kinds, per_step)
    covered = per_step if _DEFECT != 'negative_coverage_ignored' else positive
    if _DEFECT == 'coverage_by_positive_sources':  # planted: a negative step recorded by its concept's positive sources
        covered, recorders = {**positive, **{sid: [c] for sid, (c, _) in wanted.items()}}, {}
    for idx, reason, missing, unrecorded in cc._comparability(store, covered, nones, windows_by_idx, kinds,
                                                              chunk * es.SET_CHUNK_FACTOR, None, recorders):
        results[idx] = {'patient_id': pid_of[idx], 'status': 'not_comparable', 'reason': reason, 'uncovered_steps': missing}
        if unrecorded:
            results[idx]['unrecorded_steps'] = unrecorded
    decided = {idx for idx, w in windows_by_idx.items()
               if w is not None and (results[idx]['status'] in es.DECIDED if idx in results else True)}
    base = per_step if _DEFECT == 'exclusions_applied_to_negative' else positive
    if _DEFECT == 'exclusions_applied_to_negative':
        base = {**positive, **{sid: [c] for sid, (c, _) in wanted.items()}}
    touched = es._excluded_starts(store, internal, base, decided, windows_by_idx)
    for idx, (admitted, every) in _undetermined(store, internal, wanted, decided, windows_by_idx).items():
        mine_a, mine_e = touched.setdefault(idx, ({}, {}))
        for sid, starts in admitted.items():
            mine_a[sid] = sorted(set(mine_a.get(sid, [])) | set(starts))
        for sid, starts in every.items():
            mine_e[sid] = sorted(set(mine_e.get(sid, [])) | set(starts))
    bound = [idx for idx in touched if idx in results and (
        results[idx].get('binding') or results[idx].get('relaxed_match', {}).get('binding')
        or results[idx].get('unverified_match', {}).get('binding'))]
    starts = es._bound_starts(store, bound)
    for idx in bound:  # a negative record's start, for the displacement test
        for row in sidecar.rows.get(idx, []):
            starts.setdefault(idx, {}).setdefault(row['negative_id'], [row['start_lo'], row['start_hi']])
    for idx, (hit, every) in touched.items():
        results[idx] = es.apply_exclusions(internal, results[idx] if idx in results else filtered_result(idx),
                                           hit, starts.get(idx, {}), every)
    if tg.absences(internal):  # W6: X's recording sources are those of its kept events (D39) on coded only
        recording = None if not kinds else (
            lambda cs: set().union(*cc._sources(store, {'': cs}, {}, kinds).values()))
        es.apply_absence_rules(store, internal, results, windows_by_idx, alternatives, recording=recording, per_step=positive)
    counts = {}
    for r in results.values():
        counts[r['status']] = counts.get(r['status'], 0) + 1
    implicit_filtered = sum(1 for idx in filtered if idx not in results)
    windowless = sum(1 for w in windows_by_idx.values() if w is None)
    if implicit_filtered:
        counts['none'] = counts.get('none', 0) + implicit_filtered
    if windowless:
        counts['excluded'] = counts.get('excluded', 0) + windowless
    context, context_id = match_context(store, given, windows, conditions)
    out = {'profile': es.MATCH_PROFILE, 'engine': tg.PROFILE_ID, 'snapshot_id': store.snapshot_id,
           'verified': store.verified, 'coverage_rule': es.COVERAGE_RULE, 'exclusion_rule': es.exclusion_rule(internal),
           'labels': store.manifest.get('labels'), 'context': context, 'context_id': context_id,
           'plan': plan, 'candidates': len(found), 'counts': dict(sorted(counts.items())),
           'negatives': {'id': sidecar.id, 'rule': NEGATIVES_RULE}}
    if kinds:
        out['excluded_kinds'] = {'kinds': list(kinds), 'rule': cc.EXCLUDE_RULE}
    if detail == 'decided':
        out['detail'] = 'decided'
        out['implicit'] = {'FILTERED': implicit_filtered, 'NO_INDEX_WINDOW': windowless}
        out['results'] = [results[idx] for idx in sorted(results)]
    else:
        out['results'] = [results[idx] if idx in results else
                          filtered_result(idx) if windows_by_idx[idx] is not None else
                          {'patient_id': pid, 'status': 'excluded', 'reason': 'NO_INDEX_WINDOW'}
                          for idx, pid in patients]
    return out
