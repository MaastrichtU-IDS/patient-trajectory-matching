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
parity test and D36 build it). The status names the rule from the snapshot's own manifest (`mention_link`), and a store
whose manifest disagrees with `STORE_LINK` is not served (`STORE_LINK_MISMATCH`). The build takes about a second and goes into a fresh temporary directory, removed when the server
closes cleanly or on SIGTERM, SIGINT or SIGHUP (never on SIGKILL, which no process can catch); `root` (the server's
`--trajectory-store-root`) puts that directory somewhere else, never inside this checkout or any git working tree.

**The opt-in snapshot (E5b).** After the default snapshot a second one is built, the same build with each phenotype mention then
timed by `phenotype_contained_v1` (`store_premise.build`; one-sided: "no earlier than the coded episode"), which rests on the
coding-completeness premise. A request carrying `mention_premise: coding_completeness_v1` is matched on both snapshots under the
one lock and answered with the premise snapshot's results, each that differs from the default's marked (`store_premise.annotate`);
a request without the field takes the default code path, unchanged. The opt-in is never a default, and a failed premise build
never makes the default unavailable: readiness waits for the premise build to finish or to record its error (`status.mention_premise`:
`available`, or `error` = `PREMISE_STORE_FAILED` or `STORE_PREMISE_MISMATCH`), and an opt-in request then gets the named refusal
`MENTION_PREMISE_UNAVAILABLE`. A default snapshot whose manifest carries the `mention_premise` label is not served
(`STORE_PREMISE_IN_DEFAULT`). `STORE_PREMISE = None` serves no opt-in.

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
from collections import OrderedDict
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
# E5b: the opt-in second snapshot. `phenotype_contained_v1` (one-sided: no earlier than the coded episode) rests on the
# coding-completeness premise, so it is built beside the default snapshot and used only for a request that carries the field
# `mention_premise: coding_completeness_v1`; the answer is labelled. `None` means the opt-in is not served (the off switch and
# the control). Never a default: no setting, environment variable or page state turns it on except that field.
STORE_PREMISE = 'phenotype_contained_v1'
COHORT = HERE / 'data' / 'synthetic-paediatric-rare.json'
SYNTHETIC_DATASET = 'synthetic-paediatric-rare-v0'
CODE = re.compile(r'[A-Z][A-Z0-9_]*')
MINUTE = 60_000_000
TIME_LIMIT = 10 ** 9  # minutes, about 1,900 years: far beyond any window or gap the page writes
REQUEST_KEYS = {'query', 'conditions', 'windows', 'index', 'index_anchor', 'mention_premise'}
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


def check_request(spec, patient_ids):
    """The request's shape, before anything is converted: (query, conditions, windows). Only the fields the conversion
    to the store's clock reads are checked here; the store and the engine refuse everything else by name."""
    require(isinstance(spec, dict) and REQUEST_KEYS >= set(spec) and {'query', 'windows'} <= set(spec), 'REQUEST_FIELDS')
    query, conditions, windows = spec['query'], spec.get('conditions'), spec['windows']
    if 'mention_premise' in spec:  # E5b: the one value is the premise's name
        require(spec['mention_premise'] == 'coding_completeness_v1', 'UNKNOWN_MENTION_PREMISE')
    require(isinstance(query, dict), 'QUERY_MUST_BE_AN_OBJECT')
    require(isinstance(query.get('relations', []), list), 'RELATIONS_MUST_BE_A_LIST')
    require(isinstance(query.get('relaxations', []), list), 'RELAXATIONS_MUST_BE_A_LIST')
    for r in query.get('relations', []):
        require(isinstance(r, dict), 'RELATION_MUST_BE_AN_OBJECT')
        for k in ('min', 'max', 'grace'):
            if k in r:
                _minutes(r[k], 'TIME_MUST_BE_WHOLE_MINUTES')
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
        self._premise_store = None   # E5b: the opt-in snapshot, or None (see `premise_error`)
        self.premise_error = None
        self.premise_events = {}
        self.premise_s = None
        self._scratch = None
        self._thread = None
        self.built_s = None
        self.prefill_s = None  # D52c: the narrowing's cache filled for the page's template anchors at the start
        self.prefill_keys = []
        self.prefill_error = None  # D52c review, S1: a failed pre-fill is reported; the store is still offered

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
            import store_premise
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
        snapshot = store_served.build(cohort, self._scratch / 'store', STORE_LINK)
        store = es.open_store(snapshot)
        if store_served.rule_of(store) != STORE_LINK:  # E3d: the snapshot must say it was built by the rule served
            store.close()
            raise Unavailable('STORE_LINK_MISMATCH')
        ids = sorted(pid for pid, in store.query('SELECT patient_id FROM patients'))
        if store.manifest.get('dataset_id') != SYNTHETIC_DATASET or ids != sorted(p['patient_id'] for p in cohort['patients']):
            store.close()
            raise Unavailable('STORE_NOT_THE_SERVED_COHORT')
        if store_premise.LABEL in (store.manifest.get('labels') or {}):  # E5b: the default snapshot never carries the premise
            store.close()
            raise Unavailable('STORE_PREMISE_IN_DEFAULT')
        self.births = store_parity.birth_micros(cohort)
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
        self._build_premise(cohort, ids)
        self.built_s = round(time.perf_counter() - started, 2)

    def _build_premise(self, cohort, ids):
        """E5b: the opt-in snapshot, after the default one is open. A failure here is named in `premise_error` and never touches
        the default: the store is still offered (readiness waits for this build to finish or fail, not to succeed)."""
        if STORE_PREMISE is None:
            self.premise_error = 'MENTION_PREMISE_NOT_SERVED'
            return
        started = time.perf_counter()
        premise = None
        try:
            import store_premise
            from patterns import execution_store as es
            premise = es.open_store(store_premise.build(cohort, self._scratch / 'premise-store'))
            if store_premise.rule_of(premise) != STORE_PREMISE:
                raise Unavailable('STORE_PREMISE_MISMATCH')
            if premise.manifest.get('dataset_id') != SYNTHETIC_DATASET or ids != sorted(pid for pid, in premise.query('SELECT patient_id FROM patients')):
                raise Unavailable('STORE_PREMISE_MISMATCH')
            self.premise_events = self._describe_all(premise)
            # No pre-fill here: the narrowing's cache holds one snapshot at a time (index_hull._CACHE), so filling it for this
            # snapshot would empty the default's, which a default request must find warm (D52c). An opt-in request computes
            # its ranges on first use, and the latency run reports what that costs.
            self._premise_store = premise
        except Unavailable as error:
            self.premise_error = str(error)
        except Exception:  # noqa: BLE001 - named, no detail leaves the server
            self.premise_error = 'PREMISE_STORE_FAILED'
        if self._premise_store is None:
            if premise is not None:
                premise.close()
            self.premise_events = {}
        self.premise_s = round(time.perf_counter() - started, 3)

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
        import store_premise
        import store_served
        if store_served.rule_of(store) != STORE_LINK:  # fail closed: what is named is what the manifest says
            return {'profile': PROFILE, 'available': False, 'error': 'STORE_LINK_MISMATCH', 'how_to_build': HOW_TO_BUILD}
        if store_premise.LABEL in (store.manifest.get('labels') or {}):
            return {'profile': PROFILE, 'available': False, 'error': 'STORE_PREMISE_IN_DEFAULT', 'how_to_build': HOW_TO_BUILD}
        return {'profile': PROFILE, 'available': True, 'snapshot_id': store.snapshot_id,
                'store_profile': store.manifest.get('profile'), 'dataset_id': store.manifest.get('dataset_id'),
                'patients': self.patients, 'conditions_profiles': sc.profiles(),
                'built_s': self.built_s, 'prefill_s': self.prefill_s, 'prefill_keys': self.prefill_keys,
                **({'prefill_error': self.prefill_error} if self.prefill_error else {}),
                'mention_link': store_served.rule_of(store), 'series': True, 'per_patient': True,
                'mention_premise': self._premise_status()}

    def _premise_status(self):
        """The opt-in's status, read from the premise snapshot's own manifest label, never from a constant."""
        import store_premise
        if self._premise_store is None:
            return {'available': False, 'error': self.premise_error or 'MENTION_PREMISE_NOT_SERVED'}
        m = self._premise_store.manifest
        return {'available': True, 'rule': store_premise.rule_of(self._premise_store), 'premise': store_premise.PREMISE,
                'statement': store_premise.STATEMENT, 'snapshot_id': self._premise_store.snapshot_id,
                'default_snapshot_id': self._store.snapshot_id if self._store is not None else None,
                'dataset_id': m.get('dataset_id'), 'premise_s': self.premise_s}

    def match(self, spec):
        """The store's answer to the translated page query, per patient, times in minutes from birth. With the request field
        `mention_premise` (E5b) it is the labelled answer of the premise snapshot (`store_premise.annotate`)."""
        store = self._wait()
        query, conditions, windows = check_request(spec, self.births)
        if 'mention_premise' not in spec:
            with self._lock:
                return self._match_on(store, self.events, spec, query, conditions, windows)
        import store_premise
        if self._premise_store is None:
            raise RequestError('MENTION_PREMISE_UNAVAILABLE')
        with self._lock:  # both matches under the one lock: one DuckDB connection each, one query at a time
            default = self._match_on(store, self.events, spec, query, conditions, windows)
            kept = self._keep_caches()
            try:
                premise = self._match_on(self._premise_store, self.premise_events, spec, query, conditions, windows)
            finally:
                self._restore_caches(kept)  # the narrowing's caches hold one snapshot each: the default's must outlive this match
        out = store_premise.annotate(default, premise)
        out['elapsed_ms'] = default['elapsed_ms'] + premise['elapsed_ms']
        return out

    @staticmethod
    def _keep_caches():
        """The default snapshot's narrowing caches (`index_hull._CACHE`, `index_simplify._FACTS`: one snapshot each), copied."""
        import index_hull
        import index_simplify
        return ({**index_hull._CACHE, 'ranges': OrderedDict(index_hull._CACHE['ranges'])},
                {**index_simplify._FACTS, 'concepts': dict(index_simplify._FACTS['concepts'])})

    @staticmethod
    def _restore_caches(kept):
        import index_hull
        import index_simplify
        index_hull._CACHE.clear()
        index_hull._CACHE.update(kept[0])
        index_simplify._FACTS.clear()
        index_simplify._FACTS.update(kept[1])

    def _match_on(self, store, events, spec, query, conditions, windows):
        from patterns import store_conditions as sc
        import store_parity
        micros = {pid: None if w is None else {'start': self.births[pid] + w['start'] * MINUTE,
                                               'end': self.births[pid] + w['end'] * MINUTE}
                  for pid, w in windows.items()}
        started = time.perf_counter()
        index, narrowed = spec.get('index'), None
        try:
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
        except ValueError as error:  # StoreError and the engine's TrajectoryError are ValueErrors with a code
            code = refusal_code(error)
            if code is None:
                raise
            raise StoreRefused(code) from None
        elapsed = round((time.perf_counter() - started) * 1000)
        out = {'profile': PROFILE, 'snapshot_id': result['snapshot_id'], 'context_id': result['context_id'],
               'match_profile': result['profile'], 'store_profile': store.manifest.get('profile'),
               'conditions_profile': (conditions or {}).get('profile'), 'counts': result['counts'],
               'elapsed_ms': elapsed, 'results': [self._patient(r, events) for r in result['results']]}
        if narrowed is not None:
            out['index'] = narrowed
        if spec.get('index_anchor') is not None:
            out['index_anchor'] = spec['index_anchor']
        return out

    def _patient(self, r, events=None):
        """A store result with its binding described and its times in minutes from birth; every other field as is. `events` are
        the descriptions of the snapshot it came from (the default's unless E5b's premise snapshot)."""
        pid = r['patient_id']
        events = self.events if events is None else events
        out = {k: v for k, v in r.items() if k not in ('binding', 'witness', 'relaxed_match', 'unverified_match')}
        if 'binding' in r:
            out['binding'] = self._binding(pid, r['binding'], events)
        if 'witness' in r:
            out['witness'] = {s: self._minutes(pid, t) for s, t in r['witness'].items()}
        for key in ('relaxed_match', 'unverified_match'):  # a match reported beside an unresolved status
            if key in r:
                m = dict(r[key])
                if 'binding' in m:
                    m['binding'] = self._binding(pid, m['binding'], events)
                if 'witness' in m:
                    m['witness'] = {s: self._minutes(pid, t) for s, t in m['witness'].items()}
                out[key] = m
        return out

    def _minutes(self, pid, t):
        if t is None:
            return None
        whole, rest = divmod(t - self.births[pid], MINUTE)
        return whole if not rest else (t - self.births[pid]) / MINUTE

    def _binding(self, pid, binding, events=None):
        events = self.events if events is None else events
        out = {}
        for step, eid in binding.items():
            d = events.get((pid, eid))
            source = events.get((pid, eid.split('@', 1)[1])) if '@' in eid and eid.startswith('derived-step:') else None
            if d is None and source is not None and 'finding' in source:  # D38: a gene step's point, from its result
                g = dict(source)
                g['start'] = [self._minutes(pid, t) for t in g['start']]
                g['finding'] = self._minutes(pid, g['finding'])
                out[step] = {'id': eid, 'derived': True, 'gene_report': g}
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
