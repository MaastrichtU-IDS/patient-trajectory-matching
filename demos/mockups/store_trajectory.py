"""The trajectory page's queries answered by the execution store, on the synthetic cohort (D29 stage 2, D37).

`server.py` serves two endpoints from this module:

- `GET /api/trajectory-store/status`: whether the store is ready, its snapshot and profiles, or why there is none;
- `POST /api/trajectory-store/match`: the page's query as its translator writes it (`trajectory/store_request.js`,
  `storeRequest`): `{"query", "conditions", "windows"}`, every time in whole minutes from each patient's birth. The
  answer is `store_conditions.match`'s (D38, the one entry point), which routes a gene step's request to
  `store_conditions_gene` (under coded only too, the joint profile, D42), a coded-only request (profile 1.3, D39) to
  `store_conditions_coded`, and every other to
  `store_conditions_relative.match`, which hands every request but a rise's (profile 1.2) to `execution_store.match`
  unchanged, with times turned back into minutes from birth and each bound event described from the store's own rows
  (kind, source, record, recorded times, value); a gene step's point by the genetic result it comes from.

**The store.** At startup the cohort the page downloads (`data/synthetic-paediatric-rare.json`) is built into a
store by the converter itself emitting series, with the period label, and with each letter mention linked to the coded
event it restates (`store_served.build`, E3d: `STORE_LINK` = `linked_v1`; with `None` it is `store_parity.build`, as the
parity test and D36 build it), each mention first timed from its letter's wording (E0d: `STORE_TIME` = `normalised_v2`,
E0c's normaliser, before the link; with `None`, D30's range under the link, E3d's store). The status names both rules
from the snapshot's own manifest (`mention_link`, `mention_time`), and a store whose manifest disagrees with `STORE_LINK`
or `STORE_TIME` is not served (`STORE_LINK_MISMATCH`, `STORE_TIME_MISMATCH`). In a fresh process the start takes about
6 s on a development Mac (the normaliser's import about 1.75 s, then a first build of about 4 s; about 1 s with
`STORE_TIME = None`), and the build goes into a fresh temporary directory, removed when the server
closes cleanly or on SIGTERM, SIGINT or SIGHUP (never on SIGKILL, which no process can catch); `root` (the server's
`--trajectory-store-root`) puts that directory somewhere else, never inside this checkout or any git working tree.
Since D61c (`STORE_MEMORY`) the opened snapshot is copied into memory once at the start, after the snapshot's checks and
before anything reads it: each of its views over the Parquet files becomes an in-memory table of the same name and
content, so a statement no longer rescans the files (Graph's partial about halves). A snapshot of more than
`MEMORY_MAX_ROWS` rows is not copied and is served from its views (`status.memory_skipped`: `STORE_TOO_LARGE`);
`status.memory_tables` says how many tables were copied. Because a copied store no longer reads its files, each match
first checks that the snapshot is still there (its manifest): a removed snapshot fails the match uncoded, as it did when
every statement read the files.

**Per-patient answers, for synthetic data only.** Unlike the MIMIC endpoints (`store_query.py`, aggregate counts
only), these answer per patient: the data are synthetic and the page already holds every record of the cohort. A
content check keeps it so. The cohort's dataset id must be the generator's, and the built snapshot's dataset id and
patients must be exactly those of the cohort file the server serves; otherwise nothing is served.

**Named refusals.** A request whose shape is wrong gets a named `RequestError` (`by: server`); one the store or the
engine refuses gets their code (`StoreRefused`, `by: store`). Times must be whole minutes (integers),
so no string or float reaches the conversion to the store's clock.

The windows are the page's (it places each patient's index period by its own rule, over its own reconciled view of
the records). The store takes windows as input; it reads no generator truth itself. Since D52 a period placed by an
event is a hidden step of the query, and the page sends a constant base window with an `index` block naming the step
and its offsets; the server narrows each base window to the hull of the periods the store's records allow
(`index_hull.py`, `index_hull_v1`), which never changes what the request matches, and answers with the narrowed windows
and the reason for each patient it excluded (`index`). Since D52c the narrowed request is simplified before it is matched
(`index_simplify.py`, `index_simplify_v1`: implied order relations dropped, a hidden step merged into an identical user
step, or a `first` hidden step bounded only from above matched as an `any` step), each rewrite giving the same truth value
in every world, and the answer is mapped back (`index.simplify` says what was done); and the narrowing's ranges for the
page's template anchors are computed when the store opens (`prefill_s`), before the server reports ready.
"""
from __future__ import annotations

import atexit
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tempfile
import threading
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(HERE))

PROFILE = 'mockup-trajectory-store-1.0'
# E3d: how the served store times a letter mention. `linked_v1` (E3a) narrows a mention that restates exactly one coded
# medication or diagnosis to that record's start; `None` is D30's range alone (the store as served before E3d, the
# control). The build's provenance carries the rule, so a snapshot says which rule built it (`status.mention_link`).
STORE_LINK = 'linked_v1'
# E0d: how the served store times a letter mention before linking it. `normalised_v2` (E0c, `patterns/mention_time2.py`)
# narrows each mention's start to the range its letter's wording gives, clamped to D30's; `None` is D30's range under the
# link (E3d's store). It needs `STORE_LINK` (a time without a link is refused); the snapshot names it (`status.mention_time`).
STORE_TIME = 'normalised_v2'
# D61c: how the served store reads its snapshot. `True` copies each of the snapshot's views over its Parquet files into an
# in-memory table of the same name at the start (after the snapshot's checks, before the description of the events and the
# pre-fill), so no statement rescans the files; `False` reads through the views (the store as served before D61c). A
# snapshot of more than `MEMORY_MAX_ROWS` rows in total is served from its views (`status.memory_skipped`).
STORE_MEMORY = True
MEMORY_MAX_ROWS = 120_000  # about 4 times the page cohort's 29,685 rows: keeps a larger cohort within a worker's RLIMIT_AS
COHORT = HERE / 'data' / 'synthetic-paediatric-rare.json'
SYNTHETIC_DATASET = 'synthetic-paediatric-rare-v0'
CODE = re.compile(r'[A-Z][A-Z0-9_]*')
MINUTE = 60_000_000
TIME_LIMIT = 10 ** 9  # minutes, about 1,900 years: far beyond any window or gap the page writes
REQUEST_KEYS = {'query', 'conditions', 'windows', 'index', 'index_anchor', 'partial'}
# W17: the snapshot paths this process built a sidecar for (a hosted child must build none: plan S7, `child_builds_sidecar`)
SIDECAR_BUILDS = []
# W17's planted defects (tests and tools/w17_measure.py only; None in every real run): `child_builds_sidecar`, a child
# builds the sidecar instead of opening the parent's; `partial_keeps_negative` (S5 iv), every D61 sub-request keeps the
# request's negative steps, so a part without one is never asked.
_W17_DEFECT = None
# D61: what `partial: true` adds to an answer (top-level keys), beside each examined result's `partial`; nothing else changes.
PARTIAL_KEYS = ('partial_rule', 'partial_counts', 'partial_requests', 'partial_ms', 'partial_steps', 'partial_anchor',
                'partial_stopped', 'partial_stopped_level', 'step_counts', 'step_counts_undecided', 'step_counts_complete', 'anchor_counts',
                'anchor_counts_undecided')
WORKERS = 1  # the server matches on one worker; D52's narrowing runs its queries on as many DuckDB threads (review, S3)
BUILD_WAIT = 120  # seconds a request waits for the startup build
HOW_TO_BUILD = ['python demos/mockups/synthetic/generate.py',
                'python -m pip install -r patterns/requirements-store.lock.txt',
                'python demos/mockups/server.py']


class RequestError(ValueError):
    """A request the server refuses by name, before the store sees it; the message is the code."""

    by = 'server'


class StoreRefused(RequestError):
    """A request the store or the engine refuses by name; the message is their code."""

    by = 'store'


class Unavailable(RuntimeError):
    """No store to answer from; the message is the code."""


def require(condition, code):
    if not condition:
        raise RequestError(code)


def _minutes(value, code='TIME_MUST_BE_WHOLE_MINUTES'):
    """A time in whole minutes: an integer (not a bool), within TIME_LIMIT (else TIME_OUT_OF_RANGE)."""
    require(type(value) is int, code)
    require(-TIME_LIMIT <= value <= TIME_LIMIT, 'TIME_OUT_OF_RANGE')
    return value


def inside_repository(path):
    """Whether `path` lies in this checkout or in any git working tree, judged on its nearest existing ancestor by file
    identity (so a path spelled in another case on a case-insensitive disk is still inside)."""
    path = Path(os.path.abspath(os.path.expanduser(str(path))))
    existing = next(p for p in (path, *path.parents) if p.exists())
    for p in (existing, *existing.parents):
        try:
            if os.path.samefile(p, ROOT) or (p / '.git').exists():
                return True
        except OSError:
            continue
    return False


VALUE_KEYS = ('unit', 'eq', 'gt', 'ge', 'lt', 'le')   # a step's value condition (execution-store-conditions-1.1)


def check_request(spec, patient_ids):
    """The request's shape, before anything is converted: (query, conditions, windows). Only the fields the conversion
    to the store's clock reads are checked here; the store and the engine refuse everything else by name."""
    require(isinstance(spec, dict) and REQUEST_KEYS >= set(spec) and {'query', 'windows'} <= set(spec), 'REQUEST_FIELDS')
    query, conditions, windows = spec['query'], spec.get('conditions'), spec['windows']
    require(isinstance(query, dict), 'QUERY_MUST_BE_AN_OBJECT')
    require('relations' in query, 'RELATIONS_REQUIRED')   # the schema requires the key; the conversion reads it (F6)
    require(isinstance(query['relations'], list), 'RELATIONS_MUST_BE_A_LIST')
    require(isinstance(query.get('relaxations', []), list), 'RELAXATIONS_MUST_BE_A_LIST')
    for r in query['relations']:
        require(isinstance(r, dict), 'RELATION_MUST_BE_AN_OBJECT')
        for k in ('min', 'max', 'grace'):
            if k in r:
                _minutes(r[k], 'TIME_MUST_BE_WHOLE_MINUTES')
    steps = query.get('steps')
    for st in steps if isinstance(steps, list) else []:  # W5: a step's duration bounds, in whole minutes
        duration = st.get('duration') if isinstance(st, dict) else None
        if isinstance(duration, dict):
            for k in ('min', 'max'):
                if k in duration:
                    _minutes(duration[k], 'TIME_MUST_BE_WHOLE_MINUTES')
    for x in query.get('relaxations', []):
        require(isinstance(x, dict), 'RELAXATION_MUST_BE_AN_OBJECT')
        for k in ('max', 'grace'):
            if k in x:
                _minutes(x[k], 'TIME_MUST_BE_WHOLE_MINUTES')
    if conditions is not None:
        require(isinstance(conditions, dict), 'CONDITIONS_MUST_BE_AN_OBJECT')
        steps = conditions.get('steps', {})
        require(isinstance(steps, dict) and all(isinstance(s, dict) for s in steps.values()), 'CONDITION_STEPS_MUST_BE_OBJECTS')
        for raw in steps.values():
            count = raw.get('count')
            if count is not None:
                require(isinstance(count, dict), 'COUNT_MUST_BE_AN_OBJECT')
                if isinstance(count.get('within'), dict):
                    _minutes(count['within'].get('span'), 'TIME_MUST_BE_WHOLE_MINUTES')
            relative = raw.get('relative')
            if relative is not None:
                require(isinstance(relative, dict) and isinstance(relative.get('baseline'), dict), 'RELATIVE_MUST_HAVE_A_BASELINE')
                _minutes(relative['baseline'].get('within'), 'TIME_MUST_BE_WHOLE_MINUTES')
    require(type(spec.get('partial', False)) is bool, 'PARTIAL_MUST_BE_BOOLEAN')
    index = spec.get('index')
    if index is not None:  # D52: the hidden steps that place the period, and their offsets (index_hull.py)
        require(isinstance(index, dict) and set(index) == {'rule', 'start', 'end'} and index['rule'] == 'index_anchor_v1',
                'INDEX_MUST_NAME_ITS_RULE_AND_SIDES')
        steps = {s.get('id') for s in query.get('steps', []) if isinstance(s, dict)}
        for side in ('start', 'end'):
            x = index[side]
            if x is not None:
                require(isinstance(x, dict) and set(x) == {'step', 'offset'} and x['step'] in steps, 'INDEX_SIDE_MUST_NAME_A_STEP')
                _minutes(x['offset'], 'TIME_MUST_BE_WHOLE_MINUTES')
        require(index['start'] is not None or index['end'] is not None, 'INDEX_SIDE_MUST_NAME_A_STEP')
        # F1: the hull reads only a hidden step's occurrence, so a value condition on it would be ignored by the narrowing
        named = {x['step'] for x in (index['start'], index['end']) if x is not None}
        require(not any(any(k in raw for k in VALUE_KEYS) for step, raw in (conditions or {}).get('steps', {}).items()
                        if step in named), 'INDEX_STEP_VALUE_CONDITION_UNSUPPORTED')
        # F2: a count "within the window" would read the hull's narrowed window, not each world's period
        require(not any(isinstance(raw.get('count'), dict) and raw['count'].get('within') == 'window'
                        for raw in (conditions or {}).get('steps', {}).values()), 'INDEX_WINDOW_COUNT_UNSUPPORTED')
        # F3, F4: a relaxation on a hidden step would be merged away (c2) or ignored by the hull's range (c1, c3)
        tried = [x for x in (*query.get('relaxations', []), *((conditions or {}).get('relaxations') or []))
                 if isinstance(x, dict)]
        require(not any(isinstance(x.get('step'), str) and x['step'] in named for x in tried), 'INDEX_STEP_RELAXATION_UNSUPPORTED')
        # W6 (B3): an absence cannot start or end at the window's edge when the window is set from an event
        import index_simplify
        require(not index_simplify.index_absence_anchored(query, index), index_simplify.INDEX_ABSENCE_REFUSAL)
        # W17: the narrowing reads the main postings only, which hold no negative record (before `index_hull.narrow`)
        require(not index_simplify.index_negative(query, index), index_simplify.INDEX_NEGATIVE_REFUSAL)
    point = spec.get('index_anchor')
    if point is not None:  # D52: a period kept as D49's point window, and why (echoed in the answer for the page)
        require(isinstance(point, dict) and set(point) == {'mode', 'reason'} and point['mode'] == 'point'
                and isinstance(point['reason'], str) and CODE.fullmatch(point['reason']), 'INDEX_ANCHOR_MUST_BE_A_POINT_AND_A_REASON')
        require(index is None, 'INDEX_ANCHOR_AND_INDEX_TOGETHER')
    require(isinstance(windows, dict), 'WINDOWS_MUST_BE_AN_OBJECT')
    for pid, w in windows.items():
        require(pid in patient_ids, 'UNKNOWN_WINDOW_PATIENT')
        if w is not None:
            require(isinstance(w, dict) and set(w) == {'start', 'end'}, 'WINDOW_MUST_BE_START_AND_END')
            _minutes(w['start'], 'TIME_MUST_BE_WHOLE_MINUTES')
            _minutes(w['end'], 'TIME_MUST_BE_WHOLE_MINUTES')
    return query, conditions, windows


def _copy_sql(name):
    """D61c: the statement that copies one of the snapshot's views into memory (no ORDER BY: the answers do not depend on
    the rows' physical order, which a test holds with a shuffled copy)."""
    return f'CREATE TABLE "_mem_{name}" AS SELECT * FROM {name}'


def _in_memory(store):
    """D61c: each of the snapshot's views replaced by an in-memory table of the same name and content, unless the snapshot
    holds more than `MEMORY_MAX_ROWS` rows. Returns (tables copied, seconds, why the copy was skipped or None). The views must
    be exactly the store's tables (else `STORE_TABLES_UNEXPECTED`); on any failure the store is closed and the error raised."""
    from patterns import execution_store as es
    started = time.perf_counter()
    try:
        views = {name for name, in store.query('SELECT view_name FROM duckdb_views() WHERE NOT internal')}
        if views != set(es.TABLES):
            raise Unavailable('STORE_TABLES_UNEXPECTED')
        rows = sum(store.query(f'SELECT count(*) FROM {name}')[0][0] for name in es.TABLES)
        if rows > MEMORY_MAX_ROWS:
            return 0, round(time.perf_counter() - started, 3), 'STORE_TOO_LARGE'
        for name in es.TABLES:
            store.db.execute(_copy_sql(name))
            store.db.execute(f'DROP VIEW {name}')
            store.db.execute(f'ALTER TABLE "_mem_{name}" RENAME TO {name}')
        left = store.query('SELECT view_name FROM duckdb_views() WHERE NOT internal')
        if left:
            raise AssertionError(f'views left after the copy: {sorted(v for v, in left)}')
    except BaseException:
        store.close()
        raise
    return len(es.TABLES), round(time.perf_counter() - started, 3), None


def refusal_code(error):
    """The stable code of a store or engine refusal, or None when the error carries none."""
    code = getattr(error, 'code', None) or str(error).split(':')[0].strip()
    return code if CODE.fullmatch(code or '') else None


class TrajectoryStore:
    """The synthetic cohort in an execution store, built on a background thread at `start()`."""

    def __init__(self, cohort=COHORT, root=None):
        self.cohort_path = Path(cohort)
        self.root = None if root is None else Path(root).expanduser().resolve()
        self._ready = threading.Event()
        self._lock = threading.Lock()  # one DuckDB connection: one query at a time
        self._error = None
        self._store = None
        self._scratch = None
        self._thread = None
        self.built_s = None
        self.prefill_s = None  # D52c: the narrowing's cache filled for the page's template anchors at the start
        self.prefill_keys = []
        self.prefill_error = None  # D52c review, S1: a failed pre-fill is reported; the store is still offered
        self.memory_tables, self.memory_s, self.memory_skipped = 0, None, None  # D61c: the copy into memory
        self.negatives, self._idx = None, {}  # W17: the sidecar (store_negatives.Sidecar), and patient ids to indices

    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._open, name='trajectory-store-build', daemon=True)
            self._thread.start()
            atexit.register(self.close)
        return self

    def _open(self):
        try:
            self._build()
        except Unavailable as error:
            self._error = str(error)
        except Exception:  # noqa: BLE001 - the status names the failure; no detail leaves the server
            self._error = 'STORE_BUILD_FAILED'
            self._cleanup()
        finally:
            self._ready.set()

    def _build(self):
        started = time.perf_counter()
        try:
            import duckdb  # noqa: F401 - the store's dependency, named when missing
            from patterns import execution_store as es
            import store_parity
            import store_served
        except ImportError:
            raise Unavailable('STORE_DEPENDENCY_MISSING') from None
        if not self.cohort_path.is_file():
            raise Unavailable('NO_SYNTHETIC_COHORT')
        cohort = json.loads(self.cohort_path.read_text())
        if cohort.get('dataset_id') != SYNTHETIC_DATASET:
            raise Unavailable('NOT_THE_SYNTHETIC_COHORT')
        if self.root is not None:
            if inside_repository(self.root):
                raise Unavailable('STORE_ROOT_INSIDE_REPOSITORY')
            self.root.mkdir(parents=True, exist_ok=True)
        self._scratch = Path(tempfile.mkdtemp(prefix='ptm-trajectory-store-', dir=self.root))
        snapshot = store_served.build(cohort, self._scratch / 'store', STORE_LINK, time=STORE_TIME)
        store = es.open_store(snapshot)
        if store_served.rule_of(store) != STORE_LINK:  # E3d: the snapshot must say it was built by the rule served
            store.close()
            raise Unavailable('STORE_LINK_MISMATCH')
        if store_served.time_of(store) != STORE_TIME:  # E0d: and by the timing rule served
            store.close()
            raise Unavailable('STORE_TIME_MISMATCH')
        ids = sorted(pid for pid, in store.query('SELECT patient_id FROM patients'))
        if store.manifest.get('dataset_id') != SYNTHETIC_DATASET or ids != sorted(p['patient_id'] for p in cohort['patients']):
            store.close()
            raise Unavailable('STORE_NOT_THE_SERVED_COHORT')
        # W17: the sidecar of documented absences, beside the snapshot (never inside it). Built only by the process that built
        # the snapshot (its path is under this instance's own scratch); a hosted child, handed the parent's snapshot by
        # `match_worker`, only opens the parent's, pinned to the snapshot and the cohort, and never builds one.
        from patterns import store_negatives
        try:
            if _W17_DEFECT == 'child_builds_sidecar' or Path(snapshot).resolve().is_relative_to(self._scratch.resolve()):
                SIDECAR_BUILDS.append(str(snapshot))
                store_negatives.build(cohort, store)
            self.negatives = store_negatives.check_cohort(store, cohort)
        except es.StoreError as error:
            store.close()
            raise Unavailable(getattr(error, 'code', None) or str(error).split(':')[0]) from None
        if STORE_MEMORY:  # D61c: before anything reads the tables, so the description and the pre-fill read the copies too
            self.memory_tables, self.memory_s, self.memory_skipped = _in_memory(store)
        self.births = store_parity.birth_micros(cohort)
        self._idx = {pid: idx for idx, pid in store.query('SELECT patient_idx, patient_id FROM patients')}
        self.events = self._describe_all(store)
        self.patients = len(ids)
        # D52c (pre-registered): the narrowing's ranges (and the simplification's facts) for the page's template anchors,
        # before the store is offered, so readiness waits for them and no user request pays them (reported: prefill_s).
        # A failure here takes nothing down (review, S1): it is named in the status (`prefill_error`), the store is
        # offered, and a request computes its ranges and facts on first use, as before D52c.
        filled = time.perf_counter()
        try:
            import index_hull
            import index_simplify
            self.prefill_keys = index_hull.prefill(store, threads=WORKERS)
            index_simplify.prefill(store, sorted({k[0] for k in index_hull.PREFILL}))
        except Exception:  # noqa: BLE001 - the status names the failure; no detail leaves the server
            self.prefill_keys, self.prefill_error = [], 'PREFILL_FAILED'
        self.prefill_s = round(time.perf_counter() - filled, 3)
        self._store = store
        self.built_s = round(time.perf_counter() - started, 2)

    def _describe_all(self, store):
        """{(patient, event id): description}: what the page shows for a bound event, from the store's own rows."""
        rows = store.query('''SELECT p.patient_id, e.event_id, e.kind, e.source, e.start_lo, e.start_hi, e.end_lo, e.end_hi,
                                     e.ongoing, ev.evidence, s.value_lexical, s.unit
                              FROM events e JOIN patients p USING (patient_idx)
                              LEFT JOIN event_evidence ev USING (patient_idx, event_id)
                              LEFT JOIN series s USING (patient_idx, event_id)''')
        from patterns import store_conditions_gene as gc
        out = {}
        for pid, eid, kind, source, slo, shi, elo, ehi, ongoing, evidence, value, unit in rows:
            evidence = json.loads(evidence) if evidence else {}
            mention = evidence.get('mention') or {}
            d = {'id': eid, 'kind': kind, 'source': source, 'record_id': evidence.get('record_id'),
                 'record_kind': evidence.get('record_kind'),
                 'display': (evidence.get('coding') or {}).get('display') or mention.get('text'),
                 'as_written': (evidence.get('occurred') or {}).get('as_written'),
                 'start': [slo, shi]}
            if elo is not None or ongoing:
                d['end'] = [elo, ehi]
            if ongoing:
                d['ongoing'] = True
            if value is not None:
                d['value'], d['unit'] = value, unit
            if 'gene_reports' in evidence:  # D38: the time of its first report that is not negative, if any
                verdict, span = gc.finding(evidence['gene_reports'])
                if verdict == 'found':
                    d['finding'] = span[0]
            out[pid, eid] = d
        return out

    def _wait(self):
        if not self._ready.wait(BUILD_WAIT):
            raise Unavailable('STORE_BUILDING')
        if self._store is None:
            raise Unavailable(self._error or 'STORE_CLOSED')
        return self._store

    def status(self):
        try:
            store = self._wait()
        except Unavailable as error:
            return {'profile': PROFILE, 'available': False, 'error': str(error), 'how_to_build': HOW_TO_BUILD}
        from patterns import store_conditions as sc
        import store_served
        if store_served.rule_of(store) != STORE_LINK:  # fail closed: what is named is what the manifest says
            return {'profile': PROFILE, 'available': False, 'error': 'STORE_LINK_MISMATCH', 'how_to_build': HOW_TO_BUILD}
        if store_served.time_of(store) != STORE_TIME:  # E0d: the same for the timing rule
            return {'profile': PROFILE, 'available': False, 'error': 'STORE_TIME_MISMATCH', 'how_to_build': HOW_TO_BUILD}
        return {'profile': PROFILE, 'available': True, 'snapshot_id': store.snapshot_id,
                'store_profile': store.manifest.get('profile'), 'dataset_id': store.manifest.get('dataset_id'),
                'patients': self.patients, 'conditions_profiles': sc.profiles(),
                'built_s': self.built_s, 'prefill_s': self.prefill_s, 'prefill_keys': self.prefill_keys,
                **({'prefill_error': self.prefill_error} if self.prefill_error else {}),
                'memory_tables': self.memory_tables, 'memory_s': self.memory_s,
                **({'memory_skipped': self.memory_skipped} if self.memory_skipped else {}),
                'mention_link': store_served.rule_of(store), 'mention_time': store_served.time_of(store),
                **({'negatives_id': self.negatives.id} if self.negatives is not None else {}),  # W17: the sidecar
                'series': True, 'per_patient': True}

    def match(self, spec):
        """The store's answer to the translated page query, per patient, times in minutes from birth."""
        from patterns import store_conditions as sc
        import store_parity
        call_started = time.perf_counter()  # D61: a partial's deadline is counted from here, the main match included
        store = self._wait()
        query, conditions, windows = check_request(spec, self.births)
        micros = {pid: None if w is None else {'start': self.births[pid] + w['start'] * MINUTE,
                                               'end': self.births[pid] + w['end'] * MINUTE}
                  for pid, w in windows.items()}
        started = time.perf_counter()
        index, narrowed = spec.get('index'), None
        try:
            with self._lock:
                (store.path / 'manifest.json').stat()  # D61c: the copy no longer reads the files; a removed snapshot fails uncoded
                sent = store_parity.to_micros(query)
                matched, simplified = sent, None
                if index is not None:  # D52: each base window narrowed to the hull of the periods the records allow
                    import index_hull
                    import index_simplify
                    micros, reasons, found = index_hull.narrow(store, sent, conditions, index, micros, MINUTE, threads=WORKERS)
                    # D52c: the narrowed request simplified (index_simplify_v1), matched, and its answer mapped back.
                    simplified = index_simplify.simplify(store, sent, conditions, index, micros, found)
                    matched = simplified['query']
                    narrowed = {'rule': index_hull.RULE, 'reasons': reasons,
                                'windows': {pid: None if w is None else [self._minutes(pid, w['start']), self._minutes(pid, w['end'])]
                                            for pid, w in micros.items()},
                                'simplify': index_simplify.describe(simplified)}
                result = sc.match(store, matched, micros, workers=WORKERS, conditions=store_parity.conditions_micros(conditions))
                if simplified is not None:
                    result = index_simplify.apply(result, simplified, sent)
                main_done = time.perf_counter()
                if spec.get('partial'):
                    partial = self._partial(store, sent, conditions, result, index, micros,
                                            found if index is not None else None, call_started)
        except ValueError as error:  # StoreError and the engine's TrajectoryError are ValueErrors with a code
            code = refusal_code(error)
            if code is None:
                raise
            raise StoreRefused(code) from None
        elapsed = round((main_done - started) * 1000)  # the main match only, with or without `partial`
        out = {'profile': PROFILE, 'snapshot_id': result['snapshot_id'], 'context_id': result['context_id'],
               'match_profile': result['profile'], 'store_profile': store.manifest.get('profile'),
               'conditions_profile': (conditions or {}).get('profile'), 'counts': result['counts'],
               'elapsed_ms': elapsed, 'results': [self._patient(r) for r in result['results']]}
        if narrowed is not None:
            out['index'] = narrowed
        if spec.get('index_anchor') is not None:
            out['index_anchor'] = spec['index_anchor']
        if spec.get('partial'):
            self._add_partial(out, partial)
        return out

    def _partial(self, store, sent, conditions, result, index, micros, found, call_started):
        """D61: `store_partial.parts` over the main request's narrowed windows, each sub-request going through the same path
        as the main one (simplify, match, apply). Called with the store's lock held."""
        from patterns import store_conditions as sc
        from patterns import store_partial
        import store_parity
        t0 = time.perf_counter()
        hidden = [x['step'] for x in (index['start'], index['end']) if x] if index is not None else []
        windowed = {pid for pid, w in micros.items() if w is not None}

        def run(query, sub_conditions, pids):
            if _W17_DEFECT == 'partial_keeps_negative':  # W17 plant (S5 iv) only
                from patterns import trajectory_graph as tg
                have = {x['id'] for x in query['steps']}
                lost = [x for x in sent['steps'] if x['id'] in tg.negative_steps(sent) and x['id'] not in have]
                ids = have | {x['id'] for x in lost} | {'START', 'END'}
                query = {**query, 'steps': query['steps'] + lost,
                         'relations': query['relations'] + [r for r in sent['relations'] if r not in query['relations']
                                                            and r['from'] in ids and r['to'] in ids]}
            wanted = set(pids)
            windows = {pid: (w if pid in wanted else None) for pid, w in micros.items()}
            matched, simplified = query, None
            if index is not None:
                import index_simplify
                simplified = index_simplify.simplify(store, query, sub_conditions, index, windows, found)
                matched = simplified['query']
            answer = sc.match(store, matched, windows, workers=WORKERS, conditions=store_parity.conditions_micros(sub_conditions))
            if simplified is not None:
                answer = index_simplify.apply(answer, simplified, query)
            return answer['results']

        try:
            out = store_partial.parts(run, sent, conditions, result, hidden, call_started, windowed=windowed)
        except ValueError as error:   # a sub-request's refusal carries a code of its own, never a main request's
            code = refusal_code(error)
            if code is None:
                raise
            raise StoreRefused(code if code.startswith('PARTIAL_') else 'PARTIAL_' + code) from None
        out['ms'] = round((time.perf_counter() - t0) * 1000)
        return out

    def _add_partial(self, out, partial):
        """The partial's fields beside the answer: its own top-level keys and each examined result's `partial`, with the
        largest part's binding described in minutes as a match's is. Nothing the answer already holds is changed."""
        from patterns import store_partial
        for pid, p in partial['patients'].items():
            if p['largest'] is not None:
                p['largest']['binding'] = self._binding(pid, p['largest']['binding'])
                if 'witness' in p['largest']:
                    p['largest']['witness'] = {s: self._minutes(pid, t) for s, t in p['largest']['witness'].items()}
        out['partial_rule'] = store_partial.PARTIAL_RULE
        out['partial_counts'] = partial['counts']
        out['partial_requests'] = partial['requests']
        out['partial_ms'] = partial['ms']
        out['partial_steps'] = partial['steps']
        out['partial_anchor'] = partial['anchor']
        if 'stopped' in partial:
            out['partial_stopped'] = partial['stopped']
            out['partial_stopped_level'] = partial['stopped_level']
        for key in ('step_counts', 'step_counts_undecided', 'step_counts_complete', 'anchor_counts', 'anchor_counts_undecided'):
            if key in partial:
                out[key] = partial[key]
        for r in out['results']:
            if r['patient_id'] in partial['patients']:
                r['partial'] = partial['patients'][r['patient_id']]

    def _patient(self, r):
        """A store result with its binding described and its times in minutes from birth; every other field as is."""
        pid = r['patient_id']
        out = {k: v for k, v in r.items() if k not in ('binding', 'witness', 'relaxed_match', 'unverified_match', 'absence_match')}
        if 'binding' in r:
            out['binding'] = self._binding(pid, r['binding'])
        if 'witness' in r:
            out['witness'] = {s: self._minutes(pid, t) for s, t in r['witness'].items()}
        for key in ('relaxed_match', 'unverified_match', 'absence_match'):  # a match beside an unresolved status (W6: absence_match)
            if key in r:
                m = dict(r[key])
                if 'binding' in m:
                    m['binding'] = self._binding(pid, m['binding'])
                if 'witness' in m:
                    m['witness'] = {s: self._minutes(pid, t) for s, t in m['witness'].items()}
                out[key] = m
        return out

    def _minutes(self, pid, t):
        if t is None:
            return None
        whole, rest = divmod(t - self.births[pid], MINUTE)
        return whole if not rest else (t - self.births[pid]) / MINUTE

    def _binding(self, pid, binding):
        out = {}
        for step, eid in binding.items():
            d = self.events.get((pid, eid))
            source = self.events.get((pid, eid.split('@', 1)[1])) if '@' in eid and eid.startswith('derived-step:') else None
            if d is None and source is not None and 'finding' in source:  # D38: a gene step's point, from its result
                g = dict(source)
                g['start'] = [self._minutes(pid, t) for t in g['start']]
                g['finding'] = self._minutes(pid, g['finding'])
                out[step] = {'id': eid, 'derived': True, 'gene_report': g}
                continue
            if d is None and self.negatives is not None:  # W17: a negative record, described from the sidecar
                from patterns import store_negatives
                n = store_negatives.describe(self._store, self._idx.get(pid), eid) if self._store is not None else None
                if n is not None:
                    n['start'] = [self._minutes(pid, t) for t in n['start']]
                    out[step] = n
                    continue
            if d is None:  # a derived step's own point (an Nth occurrence), which no record holds
                out[step] = {'id': eid, 'derived': True}
                continue
            d = dict(d)
            d['start'] = [self._minutes(pid, t) for t in d['start']]
            if 'end' in d:
                d['end'] = [self._minutes(pid, t) for t in d['end']]
            out[step] = d
        return out

    def _cleanup(self):
        if self._scratch is not None:
            shutil.rmtree(self._scratch, ignore_errors=True)
            self._scratch = None

    def close(self):
        """Close the store and remove its build."""
        if self._thread is not None:
            self._ready.wait(BUILD_WAIT)
        with self._lock:
            if self._store is not None:
                self._store.close()
                self._store = None
                self._error = self._error or 'STORE_CLOSED'
            self._cleanup()
