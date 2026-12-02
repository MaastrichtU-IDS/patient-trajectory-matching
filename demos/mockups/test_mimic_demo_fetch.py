"""The hosted MIMIC-IV demo fetch (mimic_demo_fetch.py) and its dataset in the server, offline.

A loopback HTTP server stands in for PhysioNet, serving small stand-in files with test pins: never the demo itself.
The server tests replace the fetch-and-build step, so no download and no store build happen here; the store that
"arrives" is the synthetic MIMIC fixture, served with its own pin as in test_store_query.py.
"""
import hashlib
import json
from pathlib import Path
import socketserver
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import mimic_demo_fetch as fetcher  # noqa: E402
import server  # noqa: E402
import store_query  # noqa: E402
import store_trajectory  # noqa: E402
from test_server_access import Client, wait_ready  # noqa: E402

FILES = {'icu/chartevents.csv.gz': b'chart', 'icu/d_items.csv.gz': b'items', 'icu/icustays.csv.gz': b'stays',
         'icu/inputevents.csv.gz': b'inputs'}
PINS = {path: hashlib.sha256(data).hexdigest() for path, data in FILES.items()}


class StandIn:
    """A loopback server with the four files and a SHA256SUMS.txt, whose contents a test may change."""

    def __init__(self):
        self.files = dict(FILES)
        self.status = None  # a test may make every answer this HTTP status (429: rate-limited)
        self.requests = 0
        self.sums = ''.join(f'{d} {p}\n' for p, d in PINS.items()) + 'deadbeef hosp/patients.csv.gz\n'
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                path = self.path.lstrip('/')
                outer.requests += 1
                body = outer.sums.encode() if path == 'SHA256SUMS.txt' else outer.files.get(path)
                if outer.status is not None:
                    body = None
                self.send_response(outer.status or (200 if body is not None else 404))
                self.send_header('Content-Length', str(len(body or b'')))
                self.end_headers()
                self.wfile.write(body or b'')

            def log_message(self, *args):
                pass

        class Quick(HTTPServer):
            def server_bind(self):
                socketserver.TCPServer.server_bind(self)
        self.httpd = Quick(('127.0.0.1', 0), Handler)
        self.base = f'http://127.0.0.1:{self.httpd.server_address[1]}/'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


class FetchTests(unittest.TestCase):
    def setUp(self):
        self.standin = StandIn()
        self.tmp = tempfile.TemporaryDirectory()
        self.built = []

    def tearDown(self):
        self.standin.close()
        self.tmp.cleanup()

    def fake_build(self, icu, output):
        self.built.append(sorted(p.name for p in icu.iterdir()))
        store = Path(output) / 'store' / 'snap'
        store.mkdir(parents=True)
        (store / 'manifest.json').write_text(json.dumps({'snapshot_id': self.built_id}))
        return Path(output) / 'store'

    built_id = 'fake-snapshot'

    def run_fetch(self, snapshot_id='fake-snapshot'):
        return fetcher.fetch_and_build(self.tmp.name, base=self.standin.base, pins=PINS, build_store=self.fake_build,
                                       allow_http=True, snapshot_id=snapshot_id)

    def failure(self):
        with self.assertRaises(fetcher.FetchError) as caught:
            self.run_fetch()
        self.assertFalse((Path(self.tmp.name) / 'build').exists(), 'a failure leaves no store behind')
        self.assertEqual(self.built, [], 'nothing unchecked is built')
        return str(caught.exception)

    def test_checked_files_are_built_and_the_downloads_removed(self):
        store = self.run_fetch()
        self.assertEqual(store, Path(self.tmp.name) / 'build' / 'store')
        self.assertEqual(self.built, [['chartevents.csv.gz', 'd_items.csv.gz', 'icustays.csv.gz', 'inputevents.csv.gz']])
        self.assertEqual((Path(self.tmp.name) / 'd_items.csv.gz').read_bytes(), b'items')
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['build', 'd_items.csv.gz', 'download'])

    def test_a_file_that_does_not_match_its_pin_is_refused(self):
        self.standin.files['icu/chartevents.csv.gz'] = b'tampered'
        self.assertEqual(self.failure(), 'CHECKSUM_MISMATCH')

    def test_published_sums_that_disagree_with_the_pins_are_refused(self):
        self.standin.sums = self.standin.sums.replace(PINS['icu/icustays.csv.gz'], '0' * 64)
        self.assertEqual(self.failure(), 'PHYSIONET_SUMS_DISAGREE')

    def test_an_unreachable_source_is_named(self):
        self.standin.close()
        self.assertEqual(self.failure(), 'PHYSIONET_UNREACHABLE')

    def test_only_https_unless_a_test_says_otherwise(self):
        with self.assertRaises(fetcher.FetchError) as caught:
            fetcher.get('http://physionet.org/files/mimic-iv-demo/2.2/SHA256SUMS.txt')
        self.assertEqual(str(caught.exception), 'NOT_HTTPS')
        self.assertTrue(fetcher.BASE.startswith('https://physionet.org/'))
        self.assertEqual(set(fetcher.PINS), set(FILES))
        pinned = json.loads((ROOT / 'data/mimic-inputevents-demo-pin.json').read_text())['files']
        self.assertEqual(fetcher.PINS['icu/inputevents.csv.gz'], pinned['inputevents']['file_sha256'])
        self.assertEqual(fetcher.PINS['icu/icustays.csv.gz'], pinned['icustays']['file_sha256'])
        self.assertEqual(fetcher.PINS['icu/d_items.csv.gz'], pinned['d_items']['file_sha256'])

    def test_a_build_that_is_not_the_pinned_snapshot_is_never_published(self):
        with self.assertRaises(fetcher.FetchError) as caught:
            self.run_fetch(snapshot_id='another-snapshot')
        self.assertEqual(str(caught.exception), 'SNAPSHOT_ID_NOT_PINNED')
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['download'],
                         'nothing published or left behind but the checked download')

    def test_redirects_are_refused_and_the_download_has_a_deadline(self):
        import http.server
        standin = self.standin

        class Redirect(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(302)
                self.send_header('Location', standin.base + 'SHA256SUMS.txt')
                self.send_header('Content-Length', '0')
                self.end_headers()

            def log_message(self, *args):
                pass

        class Quick(HTTPServer):
            def server_bind(self):
                socketserver.TCPServer.server_bind(self)
        redirecting = Quick(('127.0.0.1', 0), Redirect)
        threading.Thread(target=redirecting.serve_forever, daemon=True).start()
        try:
            with self.assertRaises(fetcher.FetchError) as caught:
                fetcher.fetch(Path(self.tmp.name) / 'd', base=f'http://127.0.0.1:{redirecting.server_address[1]}/',
                              pins=PINS, allow_http=True)
            self.assertEqual(str(caught.exception), 'PHYSIONET_REDIRECT')
        finally:
            redirecting.shutdown()
            redirecting.server_close()
        with self.assertRaises(fetcher.FetchError) as caught:
            fetcher.fetch(Path(self.tmp.name) / 'd', base=self.standin.base, pins=PINS, allow_http=True, deadline_s=0)
        self.assertEqual(str(caught.exception), 'FETCH_DEADLINE_EXCEEDED')

    def test_a_trickling_server_cannot_hold_the_download_past_its_deadline(self):
        import http.server

        class Trickle(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                self.send_response(200)
                self.send_header('Content-Length', '1000')
                self.end_headers()
                try:
                    for _ in range(1000):  # a byte every 0.1 s: never idle long enough for the socket timeout
                        self.wfile.write(b'x')
                        self.wfile.flush()
                        time.sleep(0.1)
                except OSError:
                    pass

            def log_message(self, *args):
                pass

        class Quick(HTTPServer):
            def server_bind(self):
                socketserver.TCPServer.server_bind(self)
        trickling = Quick(('127.0.0.1', 0), Trickle)
        threading.Thread(target=trickling.serve_forever, daemon=True).start()
        try:
            started = time.monotonic()
            with self.assertRaises(fetcher.FetchError) as caught:
                fetcher.get(f'http://127.0.0.1:{trickling.server_address[1]}/x', allow_http=True,
                            deadline=time.monotonic() + 1)
            self.assertEqual(str(caught.exception), 'FETCH_DEADLINE_EXCEEDED')
            self.assertLess(time.monotonic() - started, 5, 'stopped near the deadline, not after 100 s')
        finally:
            trickling.shutdown()
            trickling.server_close()

    def test_the_fetch_gate_is_closed_until_the_fetch_is_done(self):
        import datasets
        entry = datasets.parse({'datasets': [{
            'id': 'mimic-iv-demo', 'kind': 'mimic-demo-aggregate', 'title': 'MIMIC-IV demo', 'access': 'approved',
            'results': 'aggregate', 'store': '/x/build/store', 'fetch': 'physionet:mimic-iv-demo-2.2'}]})[0]
        dataset = datasets.Dataset(entry, None)
        self.assertEqual(dataset.fetch_gate(), 'STORE_BUILDING', 'closed before the fetch has started')
        dataset.fetch_state = 'pending'
        self.assertEqual(dataset.fetch_gate(), 'STORE_BUILDING')
        dataset.fetch_state, dataset.fetch_error = 'failed', 'CHECKSUM_MISMATCH'
        self.assertEqual(dataset.fetch_gate(), 'CHECKSUM_MISMATCH')
        dataset.fetch_state, dataset.fetch_error = 'ready', None
        self.assertIsNone(dataset.fetch_gate())

    def test_leftovers_of_an_interrupted_run_are_removed(self):
        dest = Path(self.tmp.name)
        for name in ('mimic-demo-incoming-abc', '.stale-mimic-demo-incoming-def'):
            (dest / name / 'build').mkdir(parents=True)
        (dest / 'keep.txt').write_text('x')
        self.run_fetch()  # through fetch_and_build: prepare's clearing is tested on its own below
        fetcher.clear_leftovers(dest)
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ['build', 'd_items.csv.gz', 'download', 'keep.txt'])
        with mock.patch.object(fetcher, 'reusable', lambda *a: dest / 'build' / 'store'):
            (dest / 'mimic-demo-incoming-ghi').mkdir()
            fetcher.prepare(dest)
        self.assertFalse((dest / 'mimic-demo-incoming-ghi').exists(), 'prepare clears leftovers first')

    def test_a_build_failure_is_named(self):
        def failing(icu, output):
            raise fetcher.FetchError('STORE_BUILD_FAILED')
        with self.assertRaises(fetcher.FetchError):
            fetcher.fetch_and_build(self.tmp.name, base=self.standin.base, pins=PINS, build_store=failing,
                                    allow_http=True)
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['download'])

    def test_a_retry_after_a_failed_build_does_not_download_again(self):
        def failing(icu, output):
            raise fetcher.FetchError('STORE_BUILD_TIMED_OUT')
        with self.assertRaises(fetcher.FetchError):
            fetcher.fetch_and_build(self.tmp.name, base=self.standin.base, pins=PINS, build_store=failing,
                                    allow_http=True)
        asked = self.standin.requests
        self.standin.close()  # PhysioNet now unreachable (or refusing): the checked download is enough
        store = self.run_fetch()
        self.assertEqual(store, Path(self.tmp.name) / 'build' / 'store')
        self.assertEqual(asked, 5, 'the sums and the four files, once')

    def test_a_kept_download_that_no_longer_matches_its_pins_is_fetched_again(self):
        self.run_fetch()
        cached = Path(self.tmp.name) / 'download' / 'icu' / 'icustays.csv.gz'
        cached.write_bytes(b'altered on the volume')
        asked = self.standin.requests
        self.run_fetch()
        self.assertEqual(self.standin.requests - asked, 5, 'fetched again in full')
        self.assertEqual(cached.read_bytes(), b'stays')
        self.standin.close()
        cached.write_bytes(b'altered again')
        self.assertEqual(self.failure_keeping_store(), 'PHYSIONET_UNREACHABLE')
        self.assertFalse((Path(self.tmp.name) / 'download').exists(), 'an unverifiable download is removed')

    def failure_keeping_store(self):
        with self.assertRaises(fetcher.FetchError) as caught:
            self.run_fetch()
        return str(caught.exception)

    def test_the_build_runs_on_scratch_and_only_the_finished_store_reaches_the_volume(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        outputs = []

        def build(icu, output):
            outputs.append(Path(output))
            return self.fake_build(icu, output)
        store = fetcher.fetch_and_build(self.tmp.name, base=self.standin.base, pins=PINS, build_store=build,
                                        allow_http=True, snapshot_id='fake-snapshot', scratch_root=scratch.name)
        self.assertEqual(outputs[0].parents[1], Path(scratch.name), 'built under the scratch root')
        self.assertTrue((store / 'snap' / 'manifest.json').is_file())
        self.assertEqual(list(Path(scratch.name).iterdir()), [], 'scratch emptied')
        self.assertEqual(sorted(p.name for p in Path(self.tmp.name).iterdir()), ['build', 'd_items.csv.gz', 'download'])

    def test_a_refusal_by_physionet_is_logged_with_its_status(self):
        self.standin.status = 429
        with self.assertRaises(fetcher.FetchError) as caught:
            self.run_fetch()
        self.assertEqual((str(caught.exception), caught.exception.detail), ('PHYSIONET_UNREACHABLE', 'HTTP 429'))


class PersistedStoreTests(unittest.TestCase):
    """A store kept on a persistent volume is reused at start only when it opens, content-verified, as the pinned
    snapshot, with the pinned d_items; anything else is fetched and built again. The synthetic MIMIC fixture's store
    stands in for the demo's, with its own snapshot id as the pin."""

    @classmethod
    def setUpClass(cls):
        from test_store_query import FIXTURE
        from patterns import mimic_store_ingest as msi
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dest = Path(cls.tmp.name) / 'volume'
        snapshot = msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', cls.dest / 'build' / 'store')
        cls.snapshot_id = json.loads((snapshot / 'manifest.json').read_text())['snapshot_id']
        items = (FIXTURE / 'd_items.csv').read_bytes()
        (cls.dest / 'd_items.csv.gz').write_bytes(items)
        cls.pins = {**PINS, 'icu/d_items.csv.gz': hashlib.sha256(items).hexdigest()}

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def copy(self):
        import shutil
        target = Path(tempfile.mkdtemp(dir=self.tmp.name)) / 'volume'
        shutil.copytree(self.dest, target)
        return target

    def test_a_verified_store_is_reused_without_fetching(self):
        def no_fetch(*args, **kwargs):
            raise AssertionError('fetched although a verified store was on the volume')
        with mock.patch.object(fetcher, 'fetch_and_build', no_fetch):
            store, how = fetcher.prepare(self.copy(), pins=self.pins, snapshot_id=self.snapshot_id)
        self.assertEqual(how, 'reused')

    def test_nothing_on_the_volume_is_trusted_without_the_checks(self):
        cases = {}
        cases['another snapshot id pinned'] = (self.copy(), '0' * 64, self.pins)
        # Every Parquet file, at several offsets (footer and statistics included): with the file check, any
        # changed byte is refused. The old single case (the first file the glob returned, its middle byte) passed
        # or failed with the filesystem's listing order (CI, 2026-12-02).
        reference = self.copy()
        for parquet in sorted(reference.glob('build/store/*/**/*.parquet')):
            for frac in (0.0, 0.25, 0.5, 0.75, 0.97):
                tampered = self.copy()
                target = tampered / parquet.relative_to(reference)
                data = bytearray(target.read_bytes())
                data[min(int(len(data) * frac), len(data) - 1)] ^= 0xFF
                target.write_bytes(bytes(data))
                cases[f'{parquet.relative_to(reference)} edited at {frac}'] = (tampered, self.snapshot_id, self.pins)
        no_items = self.copy()
        (no_items / 'd_items.csv.gz').unlink()
        cases['d_items missing'] = (no_items, self.snapshot_id, self.pins)
        cases['d_items not the pinned file'] = (self.copy(), self.snapshot_id, PINS)
        empty = Path(tempfile.mkdtemp(dir=self.tmp.name))
        cases['an empty volume'] = (empty, self.snapshot_id, self.pins)
        for name, (dest, pin, pins) in cases.items():
            self.assertIsNone(fetcher.reusable(dest, pin, pins), name)

    def test_an_unverifiable_store_is_replaced_by_a_fresh_build(self):
        dest = self.copy()
        standin = StandIn()
        try:
            def fake_build(icu, output):
                snap = Path(output) / 'store' / 'fresh'
                snap.mkdir(parents=True)
                (snap / 'manifest.json').write_text(json.dumps({'snapshot_id': '0' * 64}))
                return Path(output) / 'store'
            store, how = fetcher.prepare(dest, base=standin.base, pins=PINS, build_store=fake_build, allow_http=True,
                                         snapshot_id='0' * 64)
        finally:
            standin.close()
        self.assertEqual(how, 'built')
        self.assertEqual([p.name for p in (dest / 'build' / 'store').iterdir()], ['fresh'])
        self.assertEqual(sorted(p.name for p in dest.iterdir()), ['build', 'd_items.csv.gz', 'download'])  # no scratch left


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class ServedTests(unittest.TestCase):
    """The fetched dataset in the server: unavailable while building or when its source fails, never holding back
    readiness or the public dataset; served through the store service's content gate once built."""

    def registry(self, tmp):
        path = Path(tmp) / 'datasets.json'
        path.write_text(json.dumps({'datasets': [
            {'id': 'synthetic-paediatric-rare', 'kind': 'synthetic-trajectory', 'title': 'Synthetic',
             'access': 'public', 'results': 'per_patient'},
            {'id': 'mimic-iv-demo', 'kind': 'mimic-demo-aggregate', 'title': 'MIMIC-IV demo', 'access': 'approved',
             'results': 'aggregate', 'store': str(Path(tmp) / 'demo' / 'build' / 'store'),
             'fetch': 'physionet:mimic-iv-demo-2.2'}]}))
        return path

    def test_an_unreachable_source_leaves_the_dataset_unavailable_and_the_rest_working(self):
        events = []

        def unreachable(dest):
            raise fetcher.FetchError('PHYSIONET_UNREACHABLE')
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(server, 'log_event',
                                                                     lambda e, **f: events.append((e, f))):
            client = Client(server.serve('127.0.0.1', 0, datasets_file=self.registry(tmp),
                                         fetch_and_build=unreachable))
            try:
                dataset = client.httpd.registry.get('mimic-iv-demo')
                dataset.start_fetch(unreachable, server.log_event, attempts=(0,))  # one attempt, now
                deadline = time.time() + 10
                while dataset.fetch_state != 'failed' and time.time() < deadline:
                    time.sleep(0.05)
                wait_ready(client)  # readiness does not wait for a fetched dataset
                self.assertEqual(client.call('/api/datasets/mimic-iv-demo/status')[:2],  # the loopback owner
                                 (503, {'error': 'PHYSIONET_UNREACHABLE'}))
                self.assertEqual(client.call('/api/store/match', body={'steps': []})[:2],
                                 (503, {'error': 'PHYSIONET_UNREACHABLE'}))
                self.assertEqual(client.call('/api/datasets/synthetic-paediatric-rare/status')[0], 200)
                listed = {d['id']: d['ready'] for d in client.call('/api/datasets')[1]['datasets']}
                self.assertEqual(listed, {'synthetic-paediatric-rare': True, 'mimic-iv-demo': False})
                self.assertIn(('mimic_demo_fetch', {'dataset': 'mimic-iv-demo', 'ok': False,
                                                    'error': 'PHYSIONET_UNREACHABLE', 'seconds': 0.0}), events)
            finally:
                client.close()

    @staticmethod
    def fixture_pin(tmp):
        """(pin, snapshot id) of the synthetic MIMIC fixture, which stands in for the demo's store."""
        from test_store_query import FIXTURE
        from patterns import execution_store as es
        from patterns import mimic_store_ingest as msi
        with es.open_store(msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', Path(tmp) / 'pin')) as store:
            ids = {pid for pid, in store.query('SELECT patient_id FROM patients')}
            snapshot_id = store.manifest['snapshot_id']
        return (len(ids), store_query.subjects_digest(ids)), snapshot_id

    @staticmethod
    def with_pin(pin):
        real = store_query.StoreService
        return mock.patch.object(server.store_query, 'StoreService',
                                 lambda path=None, d_items=None, **k: real(path, d_items, **{**k, 'pin': pin}))

    def test_a_built_store_is_served_through_the_content_gate(self):
        from test_store_query import FIXTURE
        from patterns import mimic_store_ingest as msi
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'demo' / 'build' / 'store'

            def arrive(dest):  # the synthetic MIMIC fixture stands in for the demo's store
                return msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', target).parent
            pin, snapshot_id = self.fixture_pin(tmp)
            with self.with_pin(pin), mock.patch.object(fetcher, 'SNAPSHOT_ID', snapshot_id):
                client = Client(server.serve('127.0.0.1', 0, datasets_file=self.registry(tmp), fetch_and_build=arrive))
            try:
                dataset = client.httpd.registry.get('mimic-iv-demo')
                self.assertEqual(dataset.service.expected_snapshot_id, snapshot_id)
                deadline = time.time() + 60
                while dataset.state() != 'ready' and time.time() < deadline:
                    time.sleep(0.1)
                status, body, _ = client.call('/api/datasets/mimic-iv-demo/status')
                self.assertEqual((status, body['available'], body['patients'], body['snapshot_id']),
                                 (200, True, pin[0], snapshot_id))
            finally:
                client.close()

    def test_the_store_service_opens_no_other_snapshot(self):
        from test_store_query import FIXTURE
        from patterns import mimic_store_ingest as msi
        with tempfile.TemporaryDirectory() as tmp:
            pin, snapshot_id = self.fixture_pin(tmp)
            store = msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', Path(tmp) / 'demo' / 'build' / 'store').parent
            other = store_query.StoreService(store, pin=pin, expected_snapshot_id='0' * 64).status()
            self.assertEqual((other['available'], other['error']), (False, 'SNAPSHOT_UNREADABLE'))
            self.assertTrue(store_query.StoreService(store, pin=pin, expected_snapshot_id=snapshot_id).status()['available'])

    def test_the_start_path_opens_the_fetched_store_only_once_it_is_ready(self):
        """The phase 2 security review's M1: main()'s startup report opened the store before the fetch had placed
        and checked it, and the failure was remembered for good. Run main() itself, with the fetch held back."""
        import io
        from test_store_query import FIXTURE
        from patterns import mimic_store_ingest as msi
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'demo' / 'build' / 'store'
            pin, snapshot_id = self.fixture_pin(tmp)
            release, started, out = threading.Event(), {}, io.StringIO()

            def held_back(dest):  # mimic_demo_fetch.prepare, standing in: the store arrives only when released
                release.wait(60)
                return msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', target).parent, 'built'
            real_serve = server.serve

            def serve(*args, **kwargs):
                started['httpd'] = real_serve(*args, **kwargs)
                return started['httpd']
            argv = ['server.py', '--port', '0', '--datasets', str(self.registry(tmp)), '--no-trajectory-store']
            with self.with_pin(pin), mock.patch.object(fetcher, 'SNAPSHOT_ID', snapshot_id), \
                    mock.patch.object(fetcher, 'prepare', held_back), mock.patch.object(server, 'serve', serve), \
                    mock.patch.object(server.signal, 'signal'), mock.patch.object(sys, 'argv', argv), \
                    mock.patch.object(sys, 'stdout', out):
                thread = threading.Thread(target=server.main, daemon=True)
                thread.start()
                try:
                    deadline = time.time() + 30
                    while 'store query page:' not in out.getvalue() and time.time() < deadline:
                        time.sleep(0.05)
                    self.assertIn('store query page: MIMIC-IV demo pending', out.getvalue())
                    dataset = started['httpd'].registry.get('mimic-iv-demo')
                    service = dataset.service
                    self.assertEqual((service.opened, service.error), (False, None), 'nothing opened, nothing remembered')
                    with self.assertRaises(store_query.Unavailable) as caught:
                        service.status()  # any open meanwhile is refused, and not remembered either
                    self.assertEqual(str(caught.exception), 'STORE_BUILDING')
                    self.assertFalse(service.opened)
                    release.set()
                    deadline = time.time() + 60
                    while dataset.state() != 'ready' and time.time() < deadline:
                        time.sleep(0.1)
                    status = service.status()
                    self.assertEqual((status['available'], status['snapshot_id']), (True, snapshot_id))
                finally:
                    release.set()
                    if 'httpd' in started:
                        started['httpd'].shutdown()
                    thread.join(30)


if __name__ == '__main__':
    unittest.main()
