"""W8: the terminology search on the server (`concept_search.py`, `workspace_server.py`), checked against values fixed
in advance in the W8 plan (frozen with it, from b86f147's served build).

- Index (T-I1 to T-I5), counts off by default (T-G1 to T-G6), search (T-S1, T-P0, T-P1).
- HTTP through `workspace_server` on loopback (T-H1 to T-H13, T-W1): refusals, access, readiness that never waits,
  the search's own semaphore, logs, a flood, a failure.
- Evidence fields against the store (T-E1, T-E2).
- Existing answers unchanged (T-B1, against the real merge base, in three configurations; T-B5). T-B1 takes about
  12 minutes and runs only with PTM_W8_BYTE_IDENTITY=1 (it needs the merge base in git history).

Needs DuckDB, the hosting lock (PyJWT, cryptography), node (`NODE`) and the synthetic cohort (`synthetic/generate.py`).
Synthetic data only; every server here listens on 127.0.0.1.
"""
import contextlib
import http.client
import io
import json
import os
from pathlib import Path
import re
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from urllib.parse import quote

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import access  # noqa: E402
import concept_search as cs  # noqa: E402
import datasets  # noqa: E402
import server  # noqa: E402
import store_trajectory as st  # noqa: E402
import workspace_server as wsrv  # noqa: E402

NODE = os.environ.get('NODE', 'node')
PYTHON = sys.executable
COHORT = st.COHORT
SR6 = 'putting any non-synthetic dataset on this route needs a D50-style disclosure review first'
NOT_CONTROLLED = 'The count is synthetic-only and not disclosure-controlled.'
FIXED_NARROWER = {
    'antiseizure': ['cannabidiol', 'carbamazepine', 'clobazam', 'fenfluramine', 'lamotrigine', 'levetiracetam',
                    'oxcarbazepine', 'phenytoin', 'stiripentol', 'topiramate', 'valproate', 'vigabatrin'],
    'sodium_channel_blocker': ['carbamazepine', 'lamotrigine', 'oxcarbazepine', 'phenytoin'],
    'seizure': ['epileptic_spasm', 'febrile_seizure', 'myoclonic_seizure', 'seizure_cluster', 'status_epilepticus'],
    'epilepsy': ['cdkl5', 'dee', 'dravet', 'gefs_plus', 'generalized_epilepsy', 'idiopathic_generalized_epilepsy', 'pcdh19'],
    'dee': ['cdkl5', 'dravet', 'pcdh19'],
    'generalized_epilepsy': ['dravet'],
}
FIXED_PATIENTS = {'seizure': 43, 'febrile_seizure': 24, 'antiseizure': 33, 'sodium_channel_blocker': 10, 'dravet': 12,
                  'valproate': 17, 'asthma': 0, 'cannabidiol': 0, 'topiramate': 0}
G40 = [('dravet', 80, 'ICD-10-CM G40.83'), ('epilepsy', 80, 'ICD-10 G40.9'), ('generalized_epilepsy', 80, 'ICD-10 G40.4'),
       ('idiopathic_generalized_epilepsy', 80, 'ICD-10 G40.3')]
FIXED_SEARCH = {
    'G40': G40,
    'HP:0001250': [('seizure', 100, 'HPO HP:0001250')],
    'N03AF01': [('carbamazepine', 100, 'ATC N03AF01')],
    '84757009': [('epilepsy', 100, 'SNOMED CT 84757009')],
    'SCN1A': [('gene:SCN1A', 100, 'HGNC SCN1A')],
    'valpro': [('valproate', 70, 'ATC N03AG01')],
    'dravet': [('dravet', 70, 'ORPHA ORPHA:33069')],
    'blocker': [],
    'zzz': [],
}
SEI = ['seizure', 'seizure_cluster', 'seizure_frequency', 'febrile_seizure', 'gefs_plus', 'myoclonic_seizure',
       'simple_febrile_seizures', 'antiseizure', 'sodium_channel_blocker']
EPILEP = [('epilepsy', 70), ('epileptic_spasm', 70), ('dee', 55), ('generalized_epilepsy', 55), ('gefs_plus', 55),
          ('idiopathic_generalized_epilepsy', 55), ('pcdh19', 55), ('status_epilepticus', 55), ('cdkl5', 40), ('dravet', 40)]
CLOSURE_SQL = 'SELECT concept, ancestor FROM concept_closure'
POSTINGS_SQL = 'SELECT concept, count(DISTINCT patient_idx) FROM concept_postings GROUP BY concept'


def hit_text(hit):
    return None if hit is None else f"{hit['system']} {hit['code']}"


# ------------------------------------------------------------------ one served store, shared by the in-process tests

class Served:
    """The served cohort's store, built once for the module, and its closure and postings rows."""
    store = service = tmp = None

    @classmethod
    def get(cls):
        if cls.service is None:
            try:
                import duckdb  # noqa: F401
            except ImportError:
                raise unittest.SkipTest('needs DuckDB')
            if not COHORT.is_file():
                raise unittest.SkipTest('run demos/mockups/synthetic/generate.py first')
            cls.tmp = tempfile.TemporaryDirectory()
            cls.service = st.TrajectoryStore(COHORT, cls.tmp.name).start()
            cls.store = cls.service._wait()
            cls.closure = cls.store.query(CLOSURE_SQL)
            cls.postings = cls.store.query(POSTINGS_SQL)
            cls.cohort_bytes = COHORT.read_bytes()
            cls.cohort = json.loads(cls.cohort_bytes)
        return cls

    @classmethod
    def close(cls):
        if cls.service is not None:
            cls.service.close()
            cls.tmp.cleanup()
            cls.service = None


def tearDownModule():
    Served.close()


def served_index(counts=True):
    s = Served.get()
    return cs.build_index(s.cohort['concepts'], s.closure, s.postings if counts else None, counts)


# ------------------------------------------------------------------ fake services for HTTP tests that need no real store

class FakeStore:
    """A store answering the closure and postings statements with given rows; counts statements and manifest reads."""

    def __init__(self, snapshot_id, dataset_id, closure, postings, block=None, fail=False, delay=0.0):
        self.snapshot_id = snapshot_id
        self._manifest = {'dataset_id': dataset_id}
        self.closure, self.postings = closure, postings
        self.block, self.fail, self.delay = block, fail, delay
        self.statements, self.postings_run, self.manifest_reads = 0, 0, 0

    @property
    def manifest(self):
        self.manifest_reads += 1
        return self._manifest

    def query(self, sql, params=()):
        self.statements += 1
        if self.block is not None:
            self.block.wait()
        if self.delay:
            time.sleep(self.delay)
        if self.fail:
            raise RuntimeError('fake failure')
        if 'concept_postings' in sql:
            self.postings_run += 1
            return list(self.postings)
        return list(self.closure)


class FakeService:
    """The TrajectoryStore attributes the W8 route and index thread read: _ready, _store, _lock, _error, cohort_path."""

    def __init__(self, store, cohort_path=COHORT, ready=True, error=None):
        self._ready = threading.Event()
        self._store = store
        self._lock = threading.Lock()
        self._error = error
        self.cohort_path = Path(cohort_path)
        if ready:
            self._ready.set()

    def close(self):
        pass


class CountingDataset(datasets.Dataset):
    """A dataset that counts reads of its kind and service (T-H4: a refused caller reaches neither)."""
    reads = 0
    kind = property(lambda self: (type(self)._count(), self.entry.kind)[1])
    service = property(lambda self: (type(self)._count(), self._service)[1], lambda self, v: setattr(self, '_service', v))

    @classmethod
    def _count(cls):
        cls.reads += 1


def entries(*raw):
    return datasets.parse({'datasets': list(raw)})


def synthetic_entry(dataset_id, access_='public', cohort=None):
    out = {'id': dataset_id, 'kind': 'synthetic-trajectory', 'title': dataset_id, 'access': access_, 'results': 'per_patient'}
    if cohort:
        out['cohort'] = str(cohort)
    return out


def fake_server(pairs, verifier=None, max_threads=None, counting=False):
    """A hosted server (workspace_server.install over server.serve) whose registry holds `pairs` of (entry, service)."""
    httpd = server.serve('127.0.0.1', 0, trajectory_store=False, hosted=True, verifier=verifier, log_format='json',
                         max_threads=max_threads)
    kind = CountingDataset if counting else datasets.Dataset
    registry = datasets.Registry([kind(entry, service) for entry, service in pairs])
    httpd.registry = registry
    httpd.RequestHandlerClass.func.registry = registry
    events = []
    wsrv.install(httpd, on_event=lambda event, **fields: events.append((event, fields)))
    httpd.events = events
    return httpd


class Client:
    """Raw HTTP on loopback: (status, headers as a list, body bytes), one connection per request."""

    def __init__(self, httpd, serve=True):
        self.httpd = httpd
        self.port = httpd.server_port
        if serve:
            threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def raw(self, method, path, body=None, headers=None, timeout=60):
        conn = http.client.HTTPConnection('127.0.0.1', self.port, timeout=timeout)
        try:
            conn.putrequest(method, path, skip_accept_encoding=True)
            for k, v in (headers or {}).items():
                conn.putheader(k, v)
            if body is not None:
                conn.putheader('Content-Length', str(len(body)))
            try:
                conn.endheaders(body)
            except (BrokenPipeError, ConnectionResetError):
                pass  # the server answered and closed before reading the whole body (an over-cap body): read its answer
            try:
                response = conn.getresponse()
                return response.status, response.getheaders(), response.read()
            except (ConnectionResetError, http.client.RemoteDisconnected, BrokenPipeError):
                return None, [], b'connection closed without an answer'
        finally:
            conn.close()

    def get(self, path, token=None):
        status, headers, body = self.raw('GET', path, headers={'Authorization': 'Bearer ' + token} if token else None)
        try:
            value = json.loads(body)
        except ValueError:
            value = None
        return status, value, dict(headers), body

    def wait_index(self, path='/api/trajectory-store/concepts?q=G40', seconds=60, token=None):
        deadline = time.time() + seconds
        while time.time() < deadline:
            status, value, _, _ = self.get(path, token)
            if status == 200:
                return value
            time.sleep(0.05)
        raise AssertionError(f'index not ready: {status} {value}')


def fake_synthetic(dataset_id='synthetic-paediatric-rare', dataset_label=cs.SYNTHETIC_DATASET, **kw):
    s = Served.get()
    store = FakeStore('snap-' + dataset_id, dataset_label, s.closure, s.postings, **{k: v for k, v in kw.items() if k != 'cohort_path'})
    return FakeService(store, cohort_path=kw.get('cohort_path', COHORT)), store


# ================================================================== index

@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class IndexTests(unittest.TestCase):
    def test_i1_concepts_closure_and_postings(self):
        s = Served.get()
        index = served_index()
        self.assertEqual(len(index.entries), 62)
        self.assertEqual(index.unlabelled, [])
        self.assertEqual(len(s.closure), 98)
        self.assertEqual(len(s.postings), 61)
        self.assertEqual(cs.SYNTHETIC_DATASET, st.SYNTHETIC_DATASET)

    def test_i2_narrower_from_the_store_closure(self):
        index = served_index()
        for e in index.entries:
            self.assertEqual(e['narrower'], FIXED_NARROWER.get(e['id'], []), e['id'])

    def test_i3_patients(self):
        index = served_index()
        self.assertEqual({c: index.by_id[c]['patients'] for c in FIXED_PATIENTS}, FIXED_PATIENTS)

    def test_i3b_no_count_for_gene_concepts(self):
        s = Served.get()
        index = served_index()
        genes = [e for e in index.entries if e['kind'] == 'gene']
        self.assertEqual(len(genes), 7)
        self.assertTrue(all('patients' not in e for e in genes))
        self.assertTrue(all('patients' in e for e in index.entries if e['kind'] != 'gene'))
        # The reason: the store's postings count every patient with an SCN1A record (a test or a negative report too).
        self.assertEqual(dict(s.postings)['gene:SCN1A'], 15)

    def test_i4_one_index_per_snapshot(self):
        s = Served.get()
        store = FakeStore('s1', cs.SYNTHETIC_DATASET, s.closure, s.postings)
        service = FakeService(store)
        dataset = datasets.Dataset(entries(synthetic_entry('d1'))[0], service)
        indexes = wsrv.Indexes()
        wsrv.build_for(dataset, indexes)
        wsrv.build_for(dataset, indexes)  # the same snapshot never rebuilds
        self.assertEqual(indexes.builds, 1)
        store.snapshot_id = 's2'
        wsrv.build_for(dataset, indexes)
        self.assertEqual(indexes.builds, 2)
        self.assertIsNotNone(indexes.get(('d1', 's1'))[0])
        self.assertIsNotNone(indexes.get(('d1', 's2'))[0])

    def test_i5_index_cap(self):
        concepts = {f'c{i}': {'label': f'C {i}', 'kind': 'phenotype', 'codings': []} for i in range(cs.MAX_INDEX_CONCEPTS + 1)}
        closure = [(c, c) for c in concepts]
        with self.assertRaises(cs.SearchError) as caught:
            cs.build_index(concepts, closure, None, False)
        self.assertEqual(caught.exception.code, 'INDEX_TOO_LARGE')


# ================================================================== counts off by default

@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class CountsTests(unittest.TestCase):
    def test_g1_counts_allowed(self):
        b = Served.get().cohort_bytes
        self.assertTrue(cs.counts_allowed('synthetic-trajectory', 'synthetic-paediatric-rare-v0', b))
        for kind, dataset_id in (('synthetic-trajectory', 'other-v0'), ('mimic-demo-aggregate', 'synthetic-paediatric-rare-v0'),
                                 ('mimic-iv', 'synthetic-paediatric-rare-v0'), ('unknown-kind', 'synthetic-paediatric-rare-v0'),
                                 ('synthetic-trajectory', None)):
            self.assertFalse(cs.counts_allowed(kind, dataset_id, b), (kind, dataset_id))

    def test_g3_no_patients_without_counts_and_no_default(self):
        index = served_index(counts=False)
        self.assertTrue(all('patients' not in e for e in index.entries))
        s = Served.get()
        with self.assertRaises(TypeError):
            cs.build_index(s.cohort['concepts'], s.closure, s.postings)  # noqa - no default for counts
        with self.assertRaises(TypeError):
            cs.build_index(s.cohort['concepts'], s.closure, s.postings, 1)

    def test_g4_the_two_sentences_are_kept(self):
        norm = lambda text: ' '.join(text.split())  # noqa: E731
        for name, text in (('concept_search.py', cs.__doc__), ('docs/hosting-plan.md', (ROOT / 'docs/hosting-plan.md').read_text()),
                           ('demos/mockups/README.md', (HERE / 'README.md').read_text())):
            self.assertIn(NOT_CONTROLLED, norm(text), name)
            self.assertIn(SR6, norm(text), name)

    def test_g6_a_mislabelled_cohort_gets_no_counts(self):
        s = Served.get()
        altered = json.loads(s.cohort_bytes)
        record = next(r for p in altered['patients'] for r in p['records'] if r.get('label_as_recorded'))
        record['label_as_recorded'] += ' (edited)'
        self.assertEqual(altered['dataset_id'], cs.SYNTHETIC_DATASET)
        text = (json.dumps(altered, indent=1, ensure_ascii=False) + '\n').encode('utf-8')
        self.assertFalse(cs.counts_allowed('synthetic-trajectory', cs.SYNTHETIC_DATASET, text))
        counts = cs.counts_allowed('synthetic-trajectory', cs.SYNTHETIC_DATASET, text)
        index = cs.build_index(altered['concepts'], s.closure, s.postings if counts else None, counts)
        found = cs.answer('d', 's', index, 'g40', cs.SEARCH_KINDS, 10)['results']
        self.assertEqual([r['id'] for r in found], [x[0] for x in G40])
        self.assertTrue(all('patients' not in r for r in found))
        self.assertTrue(cs.counts_allowed('synthetic-trajectory', cs.SYNTHETIC_DATASET, s.cohort_bytes))
        # A generator that raises: no counts, no error.
        with tempfile.TemporaryDirectory() as tmp:
            broken = Path(tmp) / 'generate.py'
            broken.write_text('raise RuntimeError("broken generator")\n')
            with mock.patch.object(cs, 'GENERATOR', broken), mock.patch.dict(cs._GENERATED, {}, clear=True):
                self.assertIsNone(cs.generator_text())
                self.assertFalse(cs.counts_allowed('synthetic-trajectory', cs.SYNTHETIC_DATASET, s.cohort_bytes))


# ================================================================== search

@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class SearchTests(unittest.TestCase):
    def found(self, q):
        return [(e['id'], score, hit_text(hit)) for e, score, hit in cs.search(served_index(), cs.normalise_query(q), cs.SEARCH_KINDS, 10)]

    def test_s1_fixed_queries(self):
        for q, expected in FIXED_SEARCH.items():
            self.assertEqual(self.found(q), expected, q)
        sei = self.found('sei')
        self.assertEqual([x[0] for x in sei], SEI)
        self.assertEqual(sei[0][2], 'SNOMED CT 91175000')
        self.assertEqual([x[1] for x in sei], [70, 70, 70, 55, 55, 55, 55, 35, 35])
        self.assertEqual(sei[7][2], None)
        self.assertEqual(sei[8][2], None)
        self.assertEqual([(x[0], x[1]) for x in self.found('epilep')], EPILEP)

    def test_p0_locale_order_equals_casefold_order(self):
        labels = [e['label'] for e in served_index().entries]
        out = node_json(PAGE_JS + 'out = JSON.parse(INPUT).slice().sort((a, b) => a.localeCompare(b));', labels)
        self.assertEqual(out, sorted(labels, key=lambda x: (x.casefold(), x)))

    def test_p1_python_search_equals_the_page_search(self):
        index = served_index()
        queries = corpus(index)
        kinds_sets = [list(cs.SEARCH_KINDS), ['phenotype', 'diagnosis'], ['medication', 'drug_class'],
                      ['phenotype', 'diagnosis', 'medication', 'drug_class'],  # ABSENCE_KINDS
                      ['phenotype', 'diagnosis', 'medication', 'drug_class', 'gene']]  # the bound editor's, without special
        kinds_sets += [[k] for k in cs.SEARCH_KINDS]
        jobs = [(q, kinds) for q in queries for kinds in kinds_sets]
        page = node_json(PAGE_JS + '''
          const all = eval('(' + searchConcepts.toString().replace('.slice(0, 10);', ';') + ')');
          out = JSON.parse(INPUT).map(([q, kinds]) => [searchConcepts(q, kinds), all(q, kinds)].map(list =>
            list.map(r => [r.e.id, r.score, r.hit ? r.hit.system + ' ' + r.hit.code : null])));''', jobs)
        differences = 0
        for (q, kinds), (top, every) in zip(jobs, page):
            mine = [[e['id'], score, hit_text(hit)] for e, score, hit in cs.search(index, q.strip().lower(), kinds, None)]
            if mine[:10] != top or mine != every:
                differences += 1
        print(f'\nT-P1: {len(queries)} queries, {len(jobs)} jobs, {differences} differences', flush=True)
        self.assertGreaterEqual(len(queries), 400)
        self.assertEqual(differences, 0)


def corpus(index):
    """About 535 distinct queries: each label, its words and prefixes, each code, bare code and code prefix, display
    fragments, the fixed queries, and some that match nothing."""
    out = set()
    for e in index.entries:
        name = e['label'].lower()
        out |= {name, name[:1], name[:2], name[:3], name[:5]}
        out |= {w for w in re.split(r'[\s-]+', name) if w}
        for c in e['codings']:
            code = c['code'].lower()
            bare = re.sub(r'^[a-z]+:', '', code)
            out |= {code, bare, code[:3], bare[:2]}
            out |= {c['display'].lower()[:6]}
    out |= {q.lower() for q in FIXED_SEARCH} | {'sei', 'epilep', 'zz', 'q', '9', 'g4', 'n03', 'hp:', 'orpha'}
    return sorted(q for q in out if q.strip() and cs.is_printable_ascii(q))


PAGE_JS = r'''
const fs = require('node:fs'), vm = require('node:vm'), path = require('node:path');
const here = process.env.MOCKUPS;
const stub = {addEventListener() {}, querySelector() { return null; }, querySelectorAll() { return []; }, getElementById() { return null; }};
const context = vm.createContext({document: stub, addEventListener() {}, console, structuredClone, setTimeout, clearTimeout,
                                  DATA: fs.readFileSync(path.join(here, 'data/synthetic-paediatric-rare.json'), 'utf8'),
                                  INPUT: fs.readFileSync(process.env.INPUT_FILE, 'utf8'), out: null});
const app = fs.readFileSync(path.join(here, 'trajectory/app.js'), 'utf8').replace(/\nmain\(\);\s*$/, '\n');
const run = code => vm.runInContext(code, context);
run(fs.readFileSync(path.join(here, 'shared/core.js'), 'utf8') + '\n' + app + '\n' + fs.readFileSync(path.join(here, 'trajectory/store_request.js'), 'utf8') + `
  state.data = JSON.parse(DATA); state.concepts = state.data.concepts;
  for (const [cid, c] of Object.entries(state.concepts)) for (const coding of c.codings) state.codeIndex.set(coding.system + '|' + coding.code, cid);
  for (const p of state.data.patients) state.patients.set(p.patient_id, p);
  state.freeText = 'present';
`);
if (process.env.WITH_WORKSPACE === '1') run(fs.readFileSync(path.join(here, 'trajectory/workspace.js'), 'utf8'));
run(process.env.BODY);
process.stdout.write(JSON.stringify(run('out')));
'''


def node_json(script, value, workspace=False):
    """Run `script` (PAGE_JS plus a body, split at the marker) in node over the page's own code; INPUT is `value`."""
    head, body = script[:len(PAGE_JS)], script[len(PAGE_JS):]
    with tempfile.TemporaryDirectory() as tmp:
        data = Path(tmp) / 'input.json'
        data.write_text(json.dumps(value))
        env = dict(os.environ, MOCKUPS=str(HERE), INPUT_FILE=str(data), BODY=body, WITH_WORKSPACE='1' if workspace else '0')
        try:
            out = subprocess.run([NODE, '-e', head], check=True, capture_output=True, text=True, env=env, cwd=ROOT,
                                 stdin=subprocess.DEVNULL, timeout=600).stdout
        except OSError:
            if os.environ.get('CI'):  # CI has node: a missing node there is a failure, not a skip
                raise AssertionError(f'node is not available at {NODE!r} (CI is set)') from None
            raise unittest.SkipTest(f'node is not available at {NODE!r}: T-P0, T-P1 and T-E2 not run')
    return json.loads(out)


# ================================================================== HTTP

def concepts_path(dataset=None, query='q=G40'):
    return (f'/api/datasets/{dataset}/concepts' if dataset else '/api/trajectory-store/concepts') + ('?' + query if query is not None else '')


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class HttpServedTests(unittest.TestCase):
    """The real served store, through workspace_server.serve(..., hosted=True)."""

    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('needs DuckDB')
        cls.env = mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1,localhost', 'NO_PROXY': '127.0.0.1,localhost'})
        cls.env.start()
        for name in ('PTM_DATASETS', 'PTM_OIDC_ISSUER', 'PTM_OIDC_JWKS_URI', 'PTM_OIDC_AUDIENCE'):
            os.environ.pop(name, None)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.out = io.StringIO()
        with contextlib.redirect_stdout(cls.out):
            cls.httpd = wsrv.serve('127.0.0.1', 0, trajectory_store_root=cls.tmp.name, hosted=True, log_format='json')
        cls.client = Client(cls.httpd)
        with contextlib.redirect_stdout(cls.out):
            deadline = time.time() + 180
            while time.time() < deadline and cls.client.get('/api/ready')[0] != 200:
                time.sleep(0.2)
            cls.client.wait_index()
        cls.templates = json.loads(subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(COHORT), '--set', 'templates'],
                                                  check=True, capture_output=True, text=True, cwd=ROOT).stdout)['cases']

    @classmethod
    def tearDownClass(cls):
        with contextlib.redirect_stdout(cls.out):
            cls.client.close()
        cls.tmp.cleanup()
        cls.env.stop()

    def get(self, path, token=None):
        with contextlib.redirect_stdout(self.out):
            return self.client.get(path, token)

    def match(self, case=0):
        body = json.dumps({k: self.templates[case][k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor')
                           if self.templates[case].get(k) is not None}).encode()
        with contextlib.redirect_stdout(self.out):
            return self.client.raw('POST', '/api/trajectory-store/match', body, {'Content-Type': 'application/json'})

    def test_h1_both_routes(self):
        for path in (concepts_path(), concepts_path('synthetic-paediatric-rare')):
            status, value, headers, _ = self.get(path)
            self.assertEqual(status, 200, path)
            self.assertEqual([(r['id'], r['score'], hit_text(r['hit'])) for r in value['results']], G40)
            self.assertTrue(all('patients' in r for r in value['results']))
            self.assertEqual([r['narrower'] for r in value['results']], [FIXED_NARROWER.get(x[0], []) for x in G40])
            self.assertEqual(value['profile'], cs.PROFILE)
            self.assertEqual(value['dataset'], 'synthetic-paediatric-rare')
            self.assertEqual(headers['Cache-Control'], 'no-store')
            self.assertIn("default-src 'self'", headers['Content-Security-Policy'])
            self.assertEqual(headers['X-Content-Type-Options'], 'nosniff')
        status, value, _, _ = self.get(concepts_path(query='q=SCN1A'))
        self.assertEqual([(r['id'], 'patients' in r) for r in value['results']], [('gene:SCN1A', False)])

    def test_h2_refusals(self):
        refused = {
            '': 'QUERY_REQUIRED', 'q=': 'QUERY_REQUIRED', 'q=%20%20': 'QUERY_REQUIRED', 'q=' + 'a' * 65: 'QUERY_TOO_LONG',
            'q=%C3%A9': 'QUERY_NOT_ASCII', 'q=%01': 'QUERY_NOT_ASCII', 'q=%ff': 'MALFORMED_QUERY',
            'q=a&&limit=5': 'MALFORMED_QUERY', '=x': 'MALFORMED_QUERY',
            'q=a&kinds=special': 'INVALID_KIND', 'q=a&kinds=foo': 'INVALID_KIND',
            'q=a&kinds=phenotype,diagnosis,medication,drug_class,gene,measurement,phenotype': 'INVALID_KIND',
            'q=a&kinds=gene,gene': 'DUPLICATE_KIND',
            'q=a&limit=0': 'INVALID_LIMIT', 'q=a&limit=26': 'INVALID_LIMIT', 'q=a&limit=1e1': 'INVALID_LIMIT',
            'q=a&limit=+5': 'INVALID_LIMIT', 'q=a&q=b': 'DUPLICATE_PARAMETER', 'q=a&x=1': 'UNKNOWN_PARAMETER',
            'q=a&access_token=abc': 'UNKNOWN_PARAMETER',
        }
        for query, code in refused.items():
            status, value, _, _ = self.get(concepts_path(query=query))
            self.assertEqual((status, value), (400, {'error': code}), query)
        status, value, _, _ = self.get(concepts_path(query=None))
        self.assertEqual((status, value), (400, {'error': 'QUERY_REQUIRED'}))
        long_path = concepts_path(query='q=a&kinds=' + 'g' * 600)[:513]
        self.assertEqual(len(long_path.encode()), 513)
        self.assertEqual(self.get(long_path)[:2], (400, {'error': 'REQUEST_TARGET_TOO_LONG'}))
        for query in ('q=G40+', 'q=G40%20'):
            status, value, _, _ = self.get(concepts_path(query=query))
            self.assertEqual((status, [r['id'] for r in value['results']]), (200, [x[0] for x in G40]), query)
        status, value, _, _ = self.get(concepts_path(query='q=a+b'))
        self.assertEqual((status, value['query']), (200, 'a b'))

    def test_h3_post_and_head_are_404(self):
        for path in (concepts_path(), concepts_path('synthetic-paediatric-rare')):
            for method in ('POST', 'HEAD'):
                with contextlib.redirect_stdout(self.out):
                    status, _, _ = self.client.raw(method, path, b'{}' if method == 'POST' else None,
                                                   {'Content-Type': 'application/json'} if method == 'POST' else None)
                self.assertEqual(status, 404, (method, path))

    def test_sources_are_not_served(self):
        """Hosted, no .py file is served: the image ships the generator now (amendment 1, the reviewer's v2.2 re-check)."""
        for path in ('/synthetic/generate.py', '/workspace_server.py', '/concept_search.py', '/server.py'):
            with contextlib.redirect_stdout(self.out):
                status, _, body = self.client.raw('GET', path)
            self.assertEqual(status, 404, path)
            self.assertNotIn(b'def build', body, path)

    def test_h6_busy(self):
        gate = self.httpd._ws_gate
        for _ in range(cs.SEARCH_CONCURRENCY):
            self.assertTrue(gate.acquire(blocking=False))
        try:
            started = time.perf_counter()
            status, value, headers, _ = self.get(concepts_path())
            self.assertLess(time.perf_counter() - started, 0.2)
            self.assertEqual((status, value, headers['Retry-After']), (503, {'error': 'BUSY'}, '1'))
        finally:
            for _ in range(cs.SEARCH_CONCURRENCY):
                gate.release()

    def test_h7_separate_from_the_match_gate(self):
        gate = self.httpd.RequestHandlerClass.func.match_gate
        held = 0
        while gate is not None and gate.acquire(blocking=False):
            held += 1
        try:
            self.assertGreater(held, 0)
            started = time.perf_counter()
            self.assertEqual(self.get(concepts_path())[0], 200)
            self.assertLess(time.perf_counter() - started, 0.5)
        finally:
            for _ in range(held):
                gate.release()
        search = self.httpd._ws_gate
        for _ in range(cs.SEARCH_CONCURRENCY):
            search.acquire(blocking=False)
        try:
            self.assertEqual(self.match()[0], 200)
        finally:
            for _ in range(cs.SEARCH_CONCURRENCY):
                search.release()

    def test_h8_the_log_holds_the_route_never_the_query(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.client.get(concepts_path(query='q=valproatesecret'))
            self.client.get(concepts_path('synthetic-paediatric-rare', query='q=dravetsecret'))
        text = out.getvalue()
        lines = [json.loads(line) for line in text.splitlines() if line.startswith('{')]
        self.assertEqual([(x['route'], x['status'], x['auth']) for x in lines if x['event'] == 'request'],
                         [(wsrv.ALIAS, 200, 'anonymous'), (wsrv.DATASET_TEMPLATE, 200, 'anonymous')])
        self.assertNotIn('secret', text)
        self.assertNotIn('q=', text)
        index_events = [json.loads(line) for line in self.out.getvalue().splitlines() if '"concept_index"' in line]
        self.assertEqual(len(index_events), 1)
        self.assertEqual(set(index_events[0]), {'ts', 'event', 'dataset', 'ok', 'concepts', 'counts', 'ms'})

    def test_h10_in_process_timing(self):
        index = served_index()
        times = []
        for k in range(1000):
            q = ['g40', 'sei', 'epilep', 'valpro', 'scn1a'][k % 5]
            started = time.perf_counter()
            cs.search(index, q, cs.SEARCH_KINDS, 10)
            times.append((time.perf_counter() - started) * 1000)
        print(f'\nT-H10: 1,000 searches, median {statistics.median(times):.3f} ms, max {max(times):.3f} ms', flush=True)

    def test_h11_flood(self):
        stop = time.time() + 5
        self.httpd.max_threads = 6
        self.httpd.__dict__.pop('_slots', None)  # the slots are made at the next request, with 6
        counts = {'ok': 0, 'busy': 0, 'other': 0}
        lock = threading.Lock()

        def flood():
            while time.time() < stop:
                try:
                    status = self.client.raw('GET', concepts_path(query='q=sei'), timeout=10)[0]
                except OSError:
                    status = None
                with lock:
                    counts['ok' if status == 200 else 'busy' if status == 503 else 'other'] += 1
        with contextlib.redirect_stdout(io.StringIO()):
            workers = [threading.Thread(target=flood) for _ in range(16)]
            for w in workers:
                w.start()
            health = []
            while time.time() < stop:
                health.append(self.client.raw('GET', '/api/health', timeout=10)[0])
                time.sleep(0.2)
            for w in workers:
                w.join()
        print(f'\nT-H11: flood {counts}, health {len(health)} probes, {health.count(200)} answered 200', flush=True)
        self.assertTrue(health and all(s == 200 for s in health))
        self.assertEqual(self.match()[0], 200)

    def test_h12_an_unexpected_failure_is_a_500(self):
        out = io.StringIO()
        with mock.patch.object(cs, 'search', side_effect=RuntimeError('a secret detail')), contextlib.redirect_stdout(out):
            status, value, _, _ = self.client.get(concepts_path())
        self.assertEqual((status, value), (500, {'error': 'INTERNAL_ERROR'}))
        lines = [json.loads(line) for line in out.getvalue().splitlines() if line.startswith('{')]
        self.assertEqual([x['status'] for x in lines if x['event'] == 'request'], [500])
        self.assertNotIn('secret', out.getvalue())
        self.assertEqual(self.get(concepts_path())[0], 200)  # still serving


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class HttpFakeTests(unittest.TestCase):
    """Servers over fake services: access, readiness, counts and keys, without building a store per case."""

    @classmethod
    def setUpClass(cls):
        Served.get()
        cls.env = mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1,localhost', 'NO_PROXY': '127.0.0.1,localhost'})
        cls.env.start()
        for name in ('PTM_DATASETS', 'PTM_OIDC_ISSUER', 'PTM_OIDC_JWKS_URI', 'PTM_OIDC_AUDIENCE'):
            os.environ.pop(name, None)
        cls.quiet = contextlib.redirect_stdout(io.StringIO())
        cls.quiet.__enter__()

    @classmethod
    def tearDownClass(cls):
        cls.quiet.__exit__(None, None, None)
        cls.env.stop()

    def serve(self, pairs, **kw):
        client = Client(fake_server(pairs, **kw))
        self.addCleanup(client.close)
        return client

    def test_g2_a_store_not_labelled_synthetic_gets_no_counts(self):
        service, store = fake_synthetic(dataset_label='other-v0')
        client = self.serve([(entries(synthetic_entry('synthetic-paediatric-rare'))[0], service)])
        value = client.wait_index()
        self.assertEqual([(r['id'], r['score'], hit_text(r['hit'])) for r in value['results']], G40)
        self.assertEqual([r['narrower'] for r in value['results']], [FIXED_NARROWER.get(x[0], []) for x in G40])
        self.assertTrue(all('patients' not in r for r in value['results']))
        sei = client.get(concepts_path(query='q=sei'))[1]['results']
        self.assertEqual([r['id'] for r in sei], SEI)
        self.assertTrue(all('patients' not in r for r in sei))
        self.assertEqual(store.postings_run, 0)

    def test_g5_no_request_reads_the_cohort_the_manifest_or_the_store(self):
        service, store = fake_synthetic()
        client = self.serve([(entries(synthetic_entry('synthetic-paediatric-rare'))[0], service)])
        client.wait_index()
        statements, reads = store.statements, store.manifest_reads
        opened = []
        real_open, real_text, real_bytes = open, Path.read_text, Path.read_bytes

        def spy_open(file, *a, **k):
            if str(file).endswith('synthetic-paediatric-rare.json'):
                opened.append(file)
            return real_open(file, *a, **k)

        def spy(real):
            def read(self_, *a, **k):
                if self_.name == 'synthetic-paediatric-rare.json':
                    opened.append(self_)
                return real(self_, *a, **k)
            return read
        with mock.patch('builtins.open', spy_open), mock.patch.object(Path, 'read_text', spy(real_text)), \
                mock.patch.object(Path, 'read_bytes', spy(real_bytes)):
            for k in range(1000):
                self.assertEqual(client.raw('GET', concepts_path(query=f'q={["G40", "sei", "epilep", "SCN1A"][k % 4]}'))[0], 200)
        self.assertEqual(opened, [])
        self.assertEqual((store.statements, store.manifest_reads), (statements, reads))

    def realm(self):
        from test_access import AUDIENCE, ISSUER, Realm
        from test_server_access import KeyServer
        realm = Realm()
        keys = KeyServer(realm)
        self.addCleanup(keys.close)
        return realm, access.OidcVerifier(ISSUER, keys.uri, AUDIENCE, client_id='ptm-mockups')

    def test_h4_access(self):
        realm, verifier = self.realm()
        approved = realm.token(realm_access={'roles': ['approved']})
        public, _ = fake_synthetic('pub')
        hidden, _ = fake_synthetic('hidden')
        mimic, mimic_store = fake_synthetic('mimic')
        raw = [synthetic_entry('synthetic-paediatric-rare'), synthetic_entry('synthetic-approved', 'approved'),
               {'id': 'mimic-iv-demo', 'kind': 'mimic-demo-aggregate', 'title': 'MIMIC demo', 'access': 'approved',
                'results': 'aggregate', 'store': '/nonexistent/store'}]
        client = self.serve(list(zip(entries(*raw), (public, hidden, mimic))), verifier=verifier, counting=True)
        client.wait_index()
        client.wait_index(concepts_path('synthetic-approved'), token=approved)
        self.assertEqual(client.get(concepts_path('synthetic-paediatric-rare'))[0], 200)
        self.assertEqual(client.get(concepts_path())[0], 200)
        unknown = client.raw('GET', concepts_path('no-such-dataset'))
        for path in (concepts_path('synthetic-approved'), concepts_path('mimic-iv-demo')):
            CountingDataset.reads = 0
            got = client.raw('GET', path)
            self.assertEqual((got[0], got[2]), (404, b'{"error": "DATASET_NOT_FOUND"}'), path)
            self.assertEqual(got[2], unknown[2])
            self.assertEqual(CountingDataset.reads, 0, path)  # neither the kind check nor any index work
        self.assertEqual(client.get(concepts_path('synthetic-approved'), approved)[0], 200)
        status, value, headers, _ = client.get(concepts_path('synthetic-approved'), 'not-a-token')
        self.assertEqual((status, value), (401, {'error': 'TOKEN_INVALID'}))
        self.assertIn('invalid_token', headers['WWW-Authenticate'])
        self.assertEqual(client.get(concepts_path('mimic-iv-demo'), approved)[:2], (404, {'error': 'NOT_FOUND'}))
        self.assertEqual(mimic_store.statements, 0)
        # Only an approved synthetic dataset: the alias has none for an anonymous caller.
        only, _ = fake_synthetic('only')
        second = self.serve([(entries(synthetic_entry('synthetic-approved', 'approved'))[0], only)], verifier=verifier)
        second.wait_index(concepts_path('synthetic-approved'), token=approved)
        self.assertEqual(second.get(concepts_path())[:2], (503, {'error': 'STORE_NOT_CONFIGURED'}))
        self.assertEqual(second.raw('GET', concepts_path('synthetic-approved'))[2], second.raw('GET', concepts_path('nope'))[2])

    def test_h5_readiness_never_waits(self):
        entry = entries(synthetic_entry('synthetic-paediatric-rare'))[0]
        s = Served.get()
        cases = []
        unready = FakeService(FakeStore('s', cs.SYNTHETIC_DATASET, s.closure, s.postings), ready=False)
        cases.append((unready, 'STORE_BUILDING'))
        block = threading.Event()
        self.addCleanup(block.set)
        cases.append((FakeService(FakeStore('s', cs.SYNTHETIC_DATASET, s.closure, s.postings, block=block)), 'INDEX_BUILDING'))
        broken = FakeService(None, error='STORE_BUILD_FAILED')
        cases.append((broken, 'STORE_BUILD_FAILED'))
        failing = FakeService(FakeStore('s', cs.SYNTHETIC_DATASET, s.closure, s.postings, fail=True))
        for service, code in cases:
            client = self.serve([(entry, service)])
            started = time.perf_counter()
            status, value, _, _ = client.get(concepts_path())
            self.assertLess(time.perf_counter() - started, 0.2, code)
            self.assertEqual((status, value), (503, {'error': code}))
        client = self.serve([(entry, failing)])
        deadline = time.time() + 10
        while time.time() < deadline and client.get(concepts_path())[1] != {'error': 'INDEX_BUILD_FAILED'}:
            time.sleep(0.02)
        self.assertEqual(client.get(concepts_path())[:2], (503, {'error': 'INDEX_BUILD_FAILED'}))

    def test_h9_a_reserve_thread_serves_probes_only(self):
        service, _ = fake_synthetic()
        httpd = fake_server([(entries(synthetic_entry('synthetic-paediatric-rare'))[0], service)], max_threads=0)
        client = Client(httpd)
        self.addCleanup(client.close)
        time.sleep(0.3)
        self.assertEqual(client.get(concepts_path())[:2], (503, {'error': 'BUSY'}))
        self.assertEqual(client.get('/api/health')[0], 200)

    def test_h13_each_dataset_its_own_index(self):
        s = Served.get()
        with tempfile.TemporaryDirectory() as tmp:
            other = json.loads(s.cohort_bytes)
            other['concepts']['zz_private'] = {'label': 'Zebra private finding', 'kind': 'phenotype', 'parents': [],
                                               'codings': [{'system': 'local', 'code': 'ZZ-1', 'display': 'Zebra private finding'}]}
            path = Path(tmp) / 'other.json'
            path.write_text(json.dumps(other))
            public = FakeService(FakeStore('snap-a', cs.SYNTHETIC_DATASET, s.closure, s.postings))
            private = FakeService(FakeStore('snap-b', cs.SYNTHETIC_DATASET, s.closure + [('zz_private', 'zz_private')], s.postings,
                                            delay=1.0), cohort_path=path)
            realm, verifier = self.realm()
            approved = realm.token(realm_access={'roles': ['approved']})
            raw = [synthetic_entry('synthetic-paediatric-rare', cohort=COHORT), synthetic_entry('synthetic-approved', 'approved', cohort=path)]
            client = self.serve(list(zip(entries(*raw), (public, private))), verifier=verifier)
            # Both indexes built (the private one last, by its store's delay): the approved search finds its own concept.
            deadline, found = time.time() + 20, None
            while time.time() < deadline and found != ['zz_private']:
                status, value, _, _ = client.get(concepts_path('synthetic-approved', 'q=zebra'), approved)
                found = [r['id'] for r in value['results']] if status == 200 else None
                time.sleep(0.05)
            self.assertEqual(found, ['zz_private'])
            self.assertEqual(public._store.statements, 2)  # the public index was built (closure and postings)
            for path_ in (concepts_path(query='q=zebra'), concepts_path('synthetic-paediatric-rare', 'q=zebra')):
                status, value, _, _ = client.get(path_)
                self.assertEqual((status, value['results']), (200, []), path_)


# ================================================================== T-W1, T-B5

class EntryPointTests(unittest.TestCase):
    def test_w1_import_changes_nothing_and_main_patches_serve(self):
        self.assertIs(server.serve, wsrv._ORIGINAL_SERVE)
        with mock.patch.object(server, 'main') as main, mock.patch.object(server, 'serve', server.serve):
            wsrv.main()
            self.assertIs(server.serve, wsrv.serve)
            main.assert_called_once_with()
        self.assertIs(server.serve, wsrv._ORIGINAL_SERVE)

    @unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
    def test_w1_the_entry_point_serves_and_cleans_up(self):
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, no_proxy='127.0.0.1', NO_PROXY='127.0.0.1')
            for name in ('PTM_DATASETS', 'PTM_OIDC_ISSUER', 'PTM_OIDC_JWKS_URI', 'PTM_OIDC_AUDIENCE'):
                env.pop(name, None)
            proc = subprocess.Popen([PYTHON, str(HERE / 'workspace_server.py'), '--port', '0', '--trajectory-store-root', tmp],
                                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env, cwd=ROOT)
            try:
                line = proc.stdout.readline()
                port = int(re.search(r':(\d+)/', line).group(1))
                deadline, status = time.time() + 120, None
                while time.time() < deadline:
                    try:
                        conn = http.client.HTTPConnection('127.0.0.1', port, timeout=10)
                        conn.request('GET', concepts_path())
                        response = conn.getresponse()
                        status, body = response.status, response.read()
                        conn.close()
                    except OSError:
                        status = None
                    if status == 200:
                        break
                    time.sleep(0.2)
                self.assertEqual(status, 200)
                self.assertEqual([r['id'] for r in json.loads(body)['results']], [x[0] for x in G40])
                self.assertTrue(any(Path(tmp).iterdir()))
            finally:
                proc.send_signal(signal.SIGTERM)
                proc.wait(60)
                proc.stdout.close()
            self.assertEqual(list(Path(tmp).iterdir()), [])

    def test_b5_one_override_and_named_helpers(self):
        names = {k for k in vars(wsrv.ConceptRoutes) if not (k.startswith('__') and k.endswith('__'))}
        self.assertEqual({k for k in names if not k.startswith('_ws_')}, {'do_GET'})
        handler_names = set()
        for cls in server.Handler.__mro__:
            handler_names |= set(vars(cls))
        self.assertFalse({k for k in names if k.startswith('_ws_')} & handler_names)
        self.assertEqual(names & handler_names, {'do_GET'})


# ================================================================== evidence against the store

@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class EvidenceTests(unittest.TestCase):
    def test_e1_event_evidence_equals_the_cohort_records(self):
        s = Served.get()
        records = {(p['patient_id'], r['record_id']): r for p in s.cohort['patients'] for r in p['records']}
        from patterns.synthetic_ingest import micros
        rows = s.store.query('SELECT p.patient_id, e.source, e.recorded_at, e.available_at, ev.evidence FROM events e '
                             'JOIN patients p USING (patient_idx) JOIN event_evidence ev USING (patient_idx, event_id)')
        differences = 0
        for pid, source, recorded, available, evidence in rows:
            ev = json.loads(evidence)
            r = records[pid, ev['record_id']]
            same = (source == r['source'] and ev.get('record_kind') == r['kind'] and ev.get('occurred') == r.get('occurred')
                    and recorded == micros(r['recorded_at']) and available == micros(r['available_at'])
                    and ('mention' in ev or ev.get('coding') == r.get('coding')))
            differences += not same
        print(f'\nT-E1: {len(rows)} events, {differences} differences', flush=True)
        self.assertEqual((len(rows), differences), (8334, 0))

    def test_e2_evidence_rows_for_every_store_bound_event(self):
        s = Served.get()
        status = s.service.status()
        bindings = [[pid, s.service._binding(pid, {'S': eid})['S']] for (pid, eid) in sorted(s.service.events)]
        rows = node_json(PAGE_JS + '''
          const input = JSON.parse(INPUT);
          state.store = input.status;
          out = input.bindings.map(([pid, d]) => {
            const view = evidenceFor(pid), best = storeBest(view, {S: d}, null, 'exact');
            return [d.kind, d.start[1] - d.start[0], ptmWorkspace.evidenceRow(pid, best.bind.get('S'))];
          });''', {'status': status, 'bindings': bindings}, workspace=True)
        records = {r['record_id']: r for p in s.cohort['patients'] for r in p['records']}
        mentions = [(w, row) for kind, w, row in rows if kind == 'mention']
        others = [(b[1], row) for b, (kind, w, row) in zip(bindings, rows) if kind != 'mention']
        precision = {'minute': 'to the minute', 'day': 'to the day', 'month': 'to the month', 'approximate': 'approximate'}
        day = [row for w, row in mentions if row['certainty'] == 'placed by the store to the day (from the letter\'s wording or a linked record)']
        within = [row for w, row in mentions if re.fullmatch(r'placed by the store within \d+\.\d days \(from the letter\'s wording or a linked record\)', row['certainty'])]
        self.assertEqual((len(mentions), len(day), len(within)), (2444, 1646, 798))
        for w, row in mentions:
            self.assertFalse(any(row['certainty'].startswith(p) for p in precision.values()))
            self.assertEqual(row['written'], '')
            self.assertTrue(any(n.startswith('letter dated ') for n in row['notes']))
            self.assertTrue(any(n.startswith('the store placed this mention by its wording or a linked record (') for n in row['notes']))
        differs = 0
        for d, row in others:
            record = records[d['record_id']]
            self.assertTrue(row['certainty'].startswith(precision[record['occurred']['precision']] + ', '), d['id'])
            self.assertEqual(row['written'], record['occurred'].get('as_written') or '')
            differs += "the store's range differs from the record's" in row['notes']
        print(f'\nT-E2: {len(mentions)} mention rows ({len(day)} to the day, {len(within)} within N days), '
              f'{len(others)} other rows, {differs} ranges differing', flush=True)
        self.assertEqual((len(others), differs), (5890, 0))


# ================================================================== T-B1: existing answers unchanged, against the merge base

TIMING_KEYS = {'elapsed_ms', 'built_s', 'prefill_s', 'memory_s', 'partial_ms'}


def strip_timing(value):
    if isinstance(value, dict):
        return {k: strip_timing(v) for k, v in value.items() if k not in TIMING_KEYS}
    if isinstance(value, list):
        return [strip_timing(v) for v in value]
    return value


def split_partial(value):
    """(main part, partial block, stopped) of a partial answer: the partial block is everything in PARTIAL_KEYS and each
    result's `partial`."""
    keys = set(getattr(st, 'PARTIAL_KEYS', ())) | {'partial_stopped', 'partial_stopped_level', 'partial_rule'}
    main = {k: v for k, v in value.items() if k not in keys}
    block = {k: v for k, v in value.items() if k in keys}
    if isinstance(main.get('results'), list):
        main['results'] = [{k: v for k, v in r.items() if k != 'partial'} for r in main['results']]
        block['results'] = [r.get('partial') for r in value['results']]
    return main, block, bool(value.get('partial_stopped'))


@unittest.skipUnless(os.environ.get('PTM_W8_BYTE_IDENTITY') == '1', 'T-B1 runs with PTM_W8_BYTE_IDENTITY=1 (about 12 minutes)')
class ByteIdentityTests(unittest.TestCase):
    """T-B1. A: the merge base, in a worktree outside the main checkout. B: this tree. A' (control): a second A."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='w8-b1-')
        tmp = Path(cls.tmp.name)
        base = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], check=True, capture_output=True, text=True,
                              cwd=ROOT).stdout.strip()
        cls.base = base
        cls.worktree = tmp / 'base'
        subprocess.run(['git', 'worktree', 'add', '--detach', str(cls.worktree), base], check=True, capture_output=True, cwd=ROOT)
        (cls.worktree / 'demos/mockups/data').mkdir(exist_ok=True)
        shutil.copyfile(COHORT, cls.worktree / 'demos/mockups/data/synthetic-paediatric-rare.json')
        cls.requests = cls.request_set()

    @classmethod
    def tearDownClass(cls):
        subprocess.run(['git', 'worktree', 'remove', '--force', str(cls.worktree)], capture_output=True, cwd=ROOT)
        cls.tmp.cleanup()

    @classmethod
    def request_set(cls):
        def node_cases(which):
            return json.loads(subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(COHORT), '--set', which],
                                             check=True, capture_output=True, text=True, cwd=ROOT).stdout)['cases']

        def body(case, **extra):
            return json.dumps({**{k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor')
                                  if case.get(k) is not None}, **extra}).encode()
        out = [('GET', path, None) for path in sorted(server.GET_ROUTES)]
        out += [('GET', '/api/datasets/synthetic-paediatric-rare/status', None),
                ('GET', '/api/datasets/synthetic-paediatric-rare/catalogue', None),
                ('GET', '/api/datasets/no-such-dataset/status', None), ('GET', '/api/no-such-route', None),
                ('HEAD', '/api/no-such-route', None), ('POST', '/api/no-such-route', b'{}')]
        templates = node_cases('templates')
        out += [('POST', '/api/trajectory-store/match', body(c)) for c in templates]
        out += [('POST', '/api/trajectory-store/match', body(c)) for c in node_cases('census')]
        out += [('POST', '/api/trajectory-store/match', body(c, partial=True)) for c in templates]  # the page's D61 requests
        q = json.loads(body(templates[0]))
        malformed = [b'', b'{', b'[]', b'"text"', b'null', json.dumps({}).encode(), json.dumps({'query': None}).encode(),
                     json.dumps({'query': {}}).encode(), json.dumps({**q, 'extra': 1}).encode(),
                     json.dumps({**q, 'windows': 'x'}).encode(), json.dumps({**q, 'conditions': []}).encode(),
                     json.dumps({**q, 'partial': 'yes'}).encode(), json.dumps({**q, 'index': 5}).encode(),
                     json.dumps({'query': {**q['query'], 'steps': []}}).encode(),
                     json.dumps({'query': {**q['query'], 'steps': q['query']['steps'] * 40}}).encode(),
                     b'{"query": ' + b'[' * 200 + b']' * 200 + b'}', b'\xff\xfe', b'{"a": "\\ud800"}',
                     json.dumps({**q, 'windows': {'C001': {'start': 'x', 'end': 0}}}).encode(),
                     b'x' * (server.MAX_BODY + 10)]
        out += [('POST', '/api/trajectory-store/match', m) for m in malformed]
        out += [('GET', p, None) for p in ('/', '/trajectory/', '/trajectory/index.html', '/shared/core.js', '/trajectory/app.js',
                                           '/server.py')]
        return out

    # -------------------------------------------------------------- servers

    def launch(self, tree, entry, mode, env_extra=None):
        """A server subprocess from `tree`: 'cli' (the real entry point, local) or 'hosted' (a launcher calling serve)."""
        root = Path(tempfile.mkdtemp(dir=self.tmp.name))
        env = dict(os.environ, no_proxy='127.0.0.1', NO_PROXY='127.0.0.1', **(env_extra or {}))
        for name in ('PTM_DATASETS', 'PTM_OIDC_ISSUER', 'PTM_OIDC_JWKS_URI', 'PTM_OIDC_AUDIENCE', 'PTM_LOG_FORMAT'):
            if name not in (env_extra or {}):
                env.pop(name, None)
        mockups = tree / 'demos/mockups'
        if mode == 'cli':
            cmd = [PYTHON, str(mockups / f'{entry}.py'), '--host', '127.0.0.1', '--port', '0', '--trajectory-store-root', str(root)]
        else:
            launcher = (f'import sys; sys.path.insert(0, {str(mockups)!r}); import {entry} as m; '
                        f'h = m.serve("127.0.0.1", 0, trajectory_store_root={str(root)!r}, hosted=True, match_time_limit=2.0, '
                        f'log_format="json"); print("PORT", h.server_port, flush=True); h.serve_forever()')
            cmd = [PYTHON, '-c', launcher]
        proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, env=env, cwd=tree)
        line = proc.stdout.readline()
        port = int(re.search(r'PORT (\d+)', line).group(1) if line.startswith('PORT') else re.search(r':(\d+)/', line).group(1))
        lines = []
        reader = threading.Thread(target=lambda: lines.extend(proc.stdout), daemon=True)
        reader.start()
        client = Client(type('H', (), {'server_port': port})(), serve=False)
        deadline = time.time() + 180
        while time.time() < deadline:
            try:
                if client.raw('GET', '/api/ready')[0] == 200:
                    break
            except OSError:
                pass
            time.sleep(0.2)
        return proc, client, lines, reader

    def stop(self, proc, reader):
        proc.send_signal(signal.SIGTERM)
        proc.wait(60)
        reader.join(10)

    def exchange(self, client, token=None):
        out = []
        for method, path, body in self.requests:
            headers = {'Authorization': 'Bearer ' + token} if token else {}
            if body is not None:
                headers['Content-Type'] = 'application/json'
            status, headers_, data = client.raw(method, path, body, headers, timeout=120)
            out.append((method, path, status, [(k, v) for k, v in headers_ if k not in ('Date', 'Last-Modified')], data))
        return out

    def compare(self, a, b, expect_script=True):
        """Differences between two exchanges, beyond the frozen keys and the partial rule; plus the counts."""
        differences, expected, deadline_partials, time_limited = [], 0, 0, [0, 0]
        for x, y in zip(a, b):
            method, path = x[0], x[1]
            for k, side in enumerate((x, y)):
                if side[2] == 503 and b'MATCH_TIME_LIMIT' in side[4]:
                    time_limited[k] += 1
            if expect_script and path in ('/trajectory/', '/trajectory/index.html'):
                expected += 1
                added = [line for line in y[4].decode().splitlines() if line not in x[4].decode().splitlines()]
                removed = [line for line in x[4].decode().splitlines() if line not in y[4].decode().splitlines()]
                headers_x = [h for h in x[3] if h[0] != 'Content-Length']
                headers_y = [h for h in y[3] if h[0] != 'Content-Length']
                if (x[2], headers_x) != (y[2], headers_y) or added != ['<script src="workspace.js"></script>'] or removed:
                    differences.append((method, path, 'index.html differs beyond the added script line'))
                continue
            if (x[2], x[3]) != (y[2], y[3]) and not self.same_but_length(x, y):
                differences.append((method, path, 'status or headers'))
                continue
            try:
                vx, vy = json.loads(x[4]), json.loads(y[4])
            except ValueError:
                if x[4] != y[4]:
                    differences.append((method, path, 'body'))
                continue
            vx, vy = strip_timing(vx), strip_timing(vy)
            if isinstance(vx, dict) and isinstance(vy, dict) and ('partial_rule' in vx or 'partial_rule' in vy):
                mx, bx, sx = split_partial(vx)
                my, by, sy = split_partial(vy)
                if mx != my:
                    differences.append((method, path, 'partial answer main part'))
                elif not sx and not sy:
                    if bx != by:
                        differences.append((method, path, 'partial block'))
                else:
                    deadline_partials += 1
                    if bx.get('partial_rule') != by.get('partial_rule'):
                        differences.append((method, path, 'partial rule'))
                continue
            if vx != vy:
                differences.append((method, path, 'body'))
        return differences, expected, deadline_partials, time_limited

    @staticmethod
    def same_but_length(x, y):
        """Headers equal except Content-Length, which the frozen timing keys (removed from bodies) can change."""
        if x[2] != y[2]:
            return False
        strip = lambda hs: [h for h in hs if h[0] != 'Content-Length']  # noqa: E731
        return strip(x[3]) == strip(y[3])

    def request_logs(self, lines):
        out = []
        for line in lines:
            if line.startswith('{'):
                value = json.loads(line)
                if value.get('event') == 'request':
                    out.append({k: v for k, v in value.items() if k not in ('ts', 'ms')})
        return out

    def run_pair(self, mode, entry_b, env_extra=None, callers=(None,), control=False):
        a = self.launch(self.worktree, 'server', mode, env_extra)
        b = self.launch(self.worktree, 'server', mode, env_extra) if control else self.launch(ROOT, entry_b, mode, env_extra)
        report = []
        try:
            for token in callers:
                ea, eb = self.exchange(a[1], token), self.exchange(b[1], token)
                statuses = {}
                for x in ea:
                    statuses[x[2]] = statuses.get(x[2], 0) + 1
                print(f'\nT-B1 {mode}{" control" if control else ""}: statuses {dict(sorted(statuses.items(), key=str))}', flush=True)
                report.append(self.compare(ea, eb, expect_script=not control))
        finally:
            self.stop(a[0], a[3])
            self.stop(b[0], b[3])
        logs = None
        if mode == 'hosted':  # the exchanges' own lines: the last ones, after the readiness polls
            n = len(callers) * sum(1 for _, path, _ in self.requests if path.startswith('/api/'))
            logs = (self.request_logs(a[2])[-n:], self.request_logs(b[2])[-n:])
            self.assertEqual((len(logs[0]), len(logs[1])), (n, n))
        return report, logs, len(self.requests)

    def check(self, name, report, logs, n, control=False):
        for k, (differences, expected, deadline_partials, time_limited) in enumerate(report):
            print(f'\nT-B1 {name}, caller {k}: {n} requests, {len(differences)} differences, {expected} expected index.html '
                  f'differences, {deadline_partials} deadline-dependent partial blocks, time-limited {time_limited}', flush=True)
            self.assertEqual(differences, [], name)
            self.assertEqual(expected, 0 if control else 2, name)
            self.assertEqual(time_limited, [0, 0], name)
            self.assertEqual(deadline_partials, 0, name)
        if logs is not None:
            self.assertEqual(len(logs[0]), len(logs[1]), name)
            self.assertEqual([x for x, y in zip(*logs) if x != y], [], name)

    def test_b1(self):
        started = time.time()
        report, logs, n = self.run_pair('hosted', 'workspace_server', control=True)
        self.check('control (hosted, A against A\')', report, logs, n, control=True)
        report, logs, n = self.run_pair('cli', 'workspace_server')
        self.check('(a) local, real entry points', report, logs, n)
        report, logs, n = self.run_pair('hosted', 'workspace_server')
        self.check('(b) hosted', report, logs, n)
        from test_access import AUDIENCE, ISSUER, Realm
        from test_server_access import KeyServer
        realm = Realm()
        keys = KeyServer(realm)
        try:
            registry = Path(self.tmp.name) / 'datasets.json'
            registry.write_text(json.dumps({'datasets': [synthetic_entry('synthetic-paediatric-rare', 'approved')]}))
            env = {'PTM_OIDC_ISSUER': ISSUER, 'PTM_OIDC_JWKS_URI': keys.uri, 'PTM_OIDC_AUDIENCE': AUDIENCE,
                   'PTM_OIDC_CLIENT_ID': 'ptm-mockups', 'PTM_DATASETS': str(registry)}
            callers = (None, 'not-a-token', realm.token(realm_access={'roles': ['approved']}, exp=int(time.time()) + 7200))
            report, logs, n = self.run_pair('hosted', 'workspace_server', env, callers)
            self.check('(c) hosted with a realm', report, logs, n)
        finally:
            keys.close()
        print(f'\nT-B1: {time.time() - started:.0f} s', flush=True)


if __name__ == '__main__':
    unittest.main()
