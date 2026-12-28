"""Per-dataset access over HTTP (D50): the server with a realm (keys served on loopback by this test, generated here),
and without one. No network: the realm, its keys and its tokens are all local.

Datasets here: the synthetic cohort as the public dataset, and the same cohort registered twice more behind
`approved` and behind a role (a registry may raise a kind's floor), so every tier is exercised on real stores; plus
the synthetic MIMIC fixture as the MIMIC-IV demo kind (approved, aggregate counts, served with its own pin as in
test_store_query.py). Needs the hosting lock (PyJWT, cryptography) and the store lock (DuckDB).
"""
import io
import json
import os
from pathlib import Path
import shutil
import socketserver
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import access  # noqa: E402
import match_worker  # noqa: E402
import server  # noqa: E402
import store_query  # noqa: E402
import store_served  # noqa: E402
import store_trajectory  # noqa: E402
from test_access import AUDIENCE, ISSUER, Realm  # noqa: E402
from test_store_query import FIXTURE, query as mimic_query  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import mimic_store_ingest as msi  # noqa: E402
from patterns import trajectory_graph as tg  # noqa: E402

ROLE = 'dataset:test:read'


def registry(mimic_store=None):
    entries = [
        {'id': 'synthetic-paediatric-rare', 'kind': 'synthetic-trajectory', 'title': 'Synthetic', 'access': 'public',
         'results': 'per_patient'},
        {'id': 'synthetic-approved', 'kind': 'synthetic-trajectory', 'title': 'Synthetic, approved users',
         'access': 'approved', 'results': 'per_patient'},
        {'id': 'synthetic-credentialed', 'kind': 'synthetic-trajectory', 'title': 'Synthetic, role holders',
         'access': {'role': ROLE}, 'results': 'per_patient'}]
    if mimic_store:
        entries.append({'id': 'mimic-iv-demo', 'kind': 'mimic-demo-aggregate', 'title': 'MIMIC-IV demo fixture',
                        'access': 'approved', 'results': 'aggregate', 'store': str(mimic_store)})
    return {'datasets': entries}


class Client:
    def __init__(self, httpd):
        self.httpd = httpd
        self.url = f'http://127.0.0.1:{httpd.server_port}'
        threading.Thread(target=httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def call(self, path, token=None, body=None, headers=None):
        """(status, json body, response headers)."""
        headers = dict(headers or {})
        if token is not None:
            headers['Authorization'] = 'Bearer ' + token
        data = None
        if body is not None:
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            headers.setdefault('Content-Type', 'application/json')
        try:
            with urlopen(Request(self.url + path, data=data, headers=headers), timeout=60) as response:
                return response.status, json.load(response), response.headers
        except HTTPError as error:
            return error.code, json.load(error), error.headers


class KeyServer:
    """The realm's key set on a loopback port, as Keycloak's certs endpoint would serve it in-cluster."""

    def __init__(self, realm):
        class Keys(BaseHTTPRequestHandler):
            def do_GET(self):
                body = json.dumps(realm.jwks()).encode()
                self.send_response(200 if self.path == '/certs' else 404)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        class Quick(HTTPServer):
            def server_bind(self):  # no reverse-DNS lookup
                socketserver.TCPServer.server_bind(self)
        self.httpd = Quick(('127.0.0.1', 0), Keys)
        self.uri = f'http://127.0.0.1:{self.httpd.server_address[1]}/certs'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()


def wait_ready(client, seconds=120):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if client.call('/api/ready')[0] == 200:
            return
        time.sleep(0.2)
    # Say why: each dataset's state, and a hosted match worker's last start error.
    why = [(d.id, d.state(), getattr(d.matcher, '_last_error', None)) for d in client.httpd.registry.datasets]
    raise AssertionError(f'not ready: {why}')


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class RealmTests(unittest.TestCase):
    """A server with a realm: tokens decide."""

    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1,localhost', 'NO_PROXY': '127.0.0.1,localhost'})
        cls.env.start()
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        demo = msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', tmp / 'demo')
        with es.open_store(demo) as store:
            ids = {pid for pid, in store.query('SELECT patient_id FROM patients')}
        pin = (len(ids), store_query.subjects_digest(ids))
        (tmp / 'datasets.json').write_text(json.dumps(registry(demo.parent)))
        cls.realm = Realm()
        cls.keys = KeyServer(cls.realm)
        verifier = access.OidcVerifier(ISSUER, cls.keys.uri, AUDIENCE, client_id='ptm-mockups')
        cls.log = io.StringIO()
        cls.client = Client(server.serve('127.0.0.1', 0, demo_pin=pin, datasets_file=tmp / 'datasets.json',
                                         verifier=verifier, log_format='json'))
        wait_ready(cls.client)
        cls.tokens = {
            'signed_in': cls.realm.token(realm_access={'roles': ['default-roles-ids-apps']}),
            'approved': cls.realm.token(realm_access={'roles': ['approved']}),
            'credentialed': cls.realm.token(realm_access={'roles': ['approved', ROLE]}),
        }

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.keys.close()
        cls.tmp.cleanup()
        cls.env.stop()

    def call(self, *args, **kwargs):
        return self.client.call(*args, **kwargs)

    def test_an_anonymous_caller_reaches_public_datasets_only(self):
        status, body, _ = self.call('/api/datasets')
        self.assertEqual(status, 200)
        self.assertEqual([d['id'] for d in body['datasets']], ['synthetic-paediatric-rare'])
        self.assertEqual(body['caller'], {'signed_in': False, 'approved': False, 'owner': False})
        self.assertEqual(self.call('/api/datasets/synthetic-paediatric-rare/status')[0], 200)
        self.assertEqual(self.call('/api/trajectory-store/status')[0], 200)  # the alias: the first synthetic dataset
        # A dataset the caller may not use is a 404, exactly like one that does not exist.
        for path in ('/api/datasets/synthetic-approved/status', '/api/datasets/synthetic-credentialed/status',
                     '/api/datasets/mimic-iv-demo/status', '/api/datasets/mimic-iv-demo/catalogue',
                     '/api/datasets/synthetic-approved/match', '/api/datasets/mimic-iv-demo/match'):
            body = mimic_query() if path.endswith('match') else None
            self.assertEqual(self.call(path, body=body)[:2], (404, {'error': 'DATASET_NOT_FOUND'}), path)
        # The old MIMIC routes answer as if no store were configured: they say nothing about a hidden dataset.
        status, body, _ = self.call('/api/store/status')
        self.assertEqual((status, body['configured'], body['error']), (200, False, 'STORE_NOT_CONFIGURED'))
        self.assertEqual(self.call('/api/store/catalogue')[:2], (503, {'error': 'STORE_NOT_CONFIGURED'}))
        self.assertEqual(self.call('/api/store/match', body=mimic_query())[:2], (503, {'error': 'STORE_NOT_CONFIGURED'}))

    def test_each_tier_by_token(self):
        expected = {  # (public, approved, role, mimic demo)
            'signed_in': (200, 404, 404, 404),
            'approved': (200, 200, 404, 200),
            'credentialed': (200, 200, 200, 200),
        }
        paths = ('/api/datasets/synthetic-paediatric-rare/status', '/api/datasets/synthetic-approved/status',
                 '/api/datasets/synthetic-credentialed/status', '/api/datasets/mimic-iv-demo/status')
        for who, statuses in expected.items():
            got = tuple(self.call(p, self.tokens[who])[0] for p in paths)
            self.assertEqual(got, statuses, who)
        self.assertEqual(self.call(paths[1], self.tokens['signed_in'])[1], {'error': 'DATASET_NOT_FOUND'})
        self.assertEqual(self.call(paths[2], self.tokens['approved'])[1], {'error': 'DATASET_NOT_FOUND'})
        listed = {who: [d['id'] for d in self.call('/api/datasets', token)[1]['datasets']]
                  for who, token in self.tokens.items()}
        self.assertEqual(listed, {
            'signed_in': ['synthetic-paediatric-rare'],
            'approved': ['synthetic-paediatric-rare', 'synthetic-approved', 'mimic-iv-demo'],
            'credentialed': ['synthetic-paediatric-rare', 'synthetic-approved', 'synthetic-credentialed',
                             'mimic-iv-demo']})
        caller = self.call('/api/datasets', self.tokens['signed_in'])[1]['caller']
        self.assertEqual(caller, {'signed_in': True, 'approved': False, 'owner': False})  # "awaiting approval"

    def test_a_match_reaches_the_store_only_for_a_permitted_caller(self):
        # The role dataset's store sees the request only with the role: an empty body is its own named 400.
        path = '/api/datasets/synthetic-credentialed/match'
        self.assertEqual(self.call(path, self.tokens['approved'], body={})[:2], (404, {'error': 'DATASET_NOT_FOUND'}))
        status, body, _ = self.call(path, self.tokens['credentialed'], body={})
        self.assertEqual((status, body['by']), (400, 'server'))
        # The MIMIC demo kind answers an approved caller with aggregate counts, through both routes.
        for route in ('/api/datasets/mimic-iv-demo/match', '/api/store/match'):
            status, body, _ = self.call(route, self.tokens['approved'], body=mimic_query())
            self.assertEqual(status, 200, body)
            self.assertIn('counts', body)
            self.assertNotIn('results', body)

    def test_tampered_expired_and_misdirected_tokens_are_refused_everywhere(self):
        good = self.tokens['credentialed']
        header, payload, signature = good.split('.')
        now = int(time.time())
        bad = {
            'tampered': '.'.join([header, payload[:-4] + ('AAAA' if payload[-4:] != 'AAAA' else 'BBBB'), signature]),
            'resigned elsewhere': Realm().token(realm_access={'roles': ['approved', ROLE]}),
            'expired': self.realm.token(iat=now - 7200, exp=now - 3600),
            'wrong issuer': self.realm.token(iss='https://keycloak.example.test/realms/ids3'),
            'wrong audience': self.realm.token(aud='account'),
            'id token': self.realm.token(typ='ID'),
        }
        for name, token in bad.items():
            for path in ('/api/datasets', '/api/datasets/synthetic-paediatric-rare/status',
                         '/api/datasets/synthetic-credentialed/status', '/api/store/status'):
                status, body, headers = self.call(path, token)
                self.assertEqual((status, body), (401, {'error': 'TOKEN_INVALID'}), (name, path))
                self.assertEqual(headers['WWW-Authenticate'], 'Bearer realm="ptm", error="invalid_token"')
        status, _, _ = self.call('/api/datasets/synthetic-credentialed/status', headers={'Authorization': 'Basic eDp5'})
        self.assertEqual(status, 401)

    def test_names_routes_and_auth_config(self):
        self.assertEqual(self.call('/api/datasets/nope/status')[:2], (404, {'error': 'DATASET_NOT_FOUND'}))
        self.assertEqual(self.call('/api/datasets/synthetic-paediatric-rare/catalogue')[0], 404)
        self.assertEqual(self.call('/api/auth-config')[1],
                         {'enabled': True, 'issuer': ISSUER, 'client_id': 'ptm-mockups', 'audience': AUDIENCE})
        self.assertEqual(self.call('/api/ready')[:2], (200, {'ready': True}))  # no detail for anyone but the owner

    def test_security_headers(self):
        for path in ('/api/health', '/index.html'):
            with urlopen(self.client.url + path, timeout=10) as response:
                self.assertEqual(response.headers['X-Content-Type-Options'], 'nosniff')
                self.assertEqual(response.headers['X-Frame-Options'], 'DENY')
                self.assertEqual(response.headers['Referrer-Policy'], 'no-referrer')

    def test_the_request_log_holds_no_token_body_or_address(self):
        out = io.StringIO()
        token = self.tokens['approved']
        with mock.patch.object(sys, 'stdout', out):
            # A line is written just after its response is sent, so an earlier test's last line can land here: wait
            # for a sentinel request's own line, then start from an empty log.
            self.call('/api/health')
            deadline = time.time() + 5
            while '"route": "/api/health"' not in out.getvalue() and time.time() < deadline:
                time.sleep(0.02)
            out.seek(0)
            out.truncate()
            self.call('/api/datasets/synthetic-approved/status', token)
            self.call('/api/datasets/synthetic-credentialed/status', token)
            self.call('/api/datasets/mimic-iv-demo/match', token, body=mimic_query())
            self.call('/api/datasets', 'x.y.z')
            deadline = time.time() + 5  # a line is written just after its response is sent
            while out.getvalue().count('\n') < 4 and time.time() < deadline:
                time.sleep(0.02)
        text = out.getvalue()
        lines = [json.loads(line) for line in text.splitlines()]
        self.assertEqual([(l['route'], l['status'], l['auth']) for l in lines], [
            ('/api/datasets/{id}/status', 200, 'bearer'), ('/api/datasets/{id}/status', 404, 'bearer'),
            ('/api/datasets/{id}/match', 200, 'bearer'), ('/api/datasets', 401, 'refused')])
        self.assertEqual(lines[0]['user'], 'f3c1e8a0-user')
        for secret in (token, token.split('.')[2], 'Bearer', 'Authorization', '127.0.0.1', '910001', 'x.y.z'):
            self.assertNotIn(secret, text)


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class WithoutRealmTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.file = Path(self.tmp.name) / 'datasets.json'
        self.file.write_text(json.dumps(registry()))

    def tearDown(self):
        self.tmp.cleanup()

    def test_on_loopback_the_operator_is_the_owner(self):
        client = Client(server.serve('127.0.0.1', 0, datasets_file=self.file, verifier=None))
        try:
            body = client.call('/api/datasets')[1]
            self.assertEqual(len(body['datasets']), 3)
            self.assertEqual(body['caller']['owner'], True)
            self.assertEqual(body['auth'], {'enabled': False})
            self.assertEqual(client.call('/api/datasets/synthetic-credentialed/status')[0], 200)
            self.assertEqual(client.call('/api/auth-config')[1], {'enabled': False})
            self.assertEqual(client.call('/api/datasets', 'a.b.c')[:2], (401, {'error': 'AUTH_NOT_CONFIGURED'}))
        finally:
            client.close()

    def test_a_non_loopback_bind_refuses_a_non_public_dataset_without_a_realm(self):
        for host in ('0.0.0.0', '::', '10.42.0.7'):
            with self.assertRaises(ValueError) as caught:
                server.serve(host, 0, datasets_file=self.file, verifier=None)
            self.assertEqual(str(caught.exception), 'NON_PUBLIC_DATASET_NEEDS_OIDC_ON_A_NON_LOOPBACK_BIND')
        with self.assertRaises(ValueError):  # the flags' MIMIC demo is non-public too
            server.serve('0.0.0.0', 0, mimic_store='/nowhere', verifier=None)
        with mock.patch.dict(os.environ, {'PTM_OIDC_ISSUER': ISSUER}):  # an incomplete realm is refused, not ignored
            with self.assertRaises(ValueError):
                server.serve('127.0.0.1', 0)

    def test_health_answers_while_the_store_builds_and_ready_waits_for_it(self):
        release = threading.Event()
        real_build = store_trajectory.TrajectoryStore._build

        def slow(store):
            release.wait(60)
            return real_build(store)
        with mock.patch.object(store_trajectory.TrajectoryStore, '_build', slow):
            client = Client(server.serve('127.0.0.1', 0))
            try:
                started = time.time()
                self.assertEqual(client.call('/api/health')[:2], (200, {'profile': 'trajectory-graph-1.0'}))
                self.assertLess(time.time() - started, 5)
                self.assertEqual(client.call('/api/ready')[:2],  # the owner (loopback) also gets the counts
                                 (503, {'ready': False, 'datasets': {'ready': 0, 'pending': 1, 'failed': 0, 'idle': 0}}))
                release.set()
                wait_ready(client)
            finally:
                release.set()
                client.close()

    def test_body_limit_and_match_concurrency(self):
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, max_body=100, match_concurrency=1))
        entered, release = threading.Event(), threading.Event()

        def blocked(query, patients):
            entered.set()
            release.wait(30)
            return {'profile': 'trajectory-graph-1.0', 'results': []}
        try:
            self.assertEqual(client.call('/api/trajectory-graph/match', body=b'{"query": "' + b'x' * 200 + b'"}')[:2],
                             (413, {'error': 'BODY_TOO_LARGE'}))
            with mock.patch.object(tg, 'run', blocked), mock.patch.object(server, 'GATE_WAIT', 0.2):
                first = threading.Thread(target=client.call, args=('/api/trajectory-graph/match',),
                                         kwargs={'body': {'query': {}, 'patients': []}})
                first.start()
                self.assertTrue(entered.wait(10))
                status, body, headers = client.call('/api/trajectory-graph/match', body={'query': {}, 'patients': []})
                self.assertEqual((status, body, headers['Retry-After']), (503, {'error': 'BUSY'}, '2'))
                release.set()
                first.join(10)
        finally:
            release.set()
            client.close()


class HardeningTests(unittest.TestCase):
    """The security review's findings (D50): bounded work per request, the hosted surface, malformed requests, the
    owner's Host check, readiness that opens nothing, and the Content-Security-Policy."""

    def engine_body(self, copies):
        query = json.loads((ROOT / 'examples/trajectory-graph/query.json').read_text())
        patients = json.loads((ROOT / 'examples/trajectory-graph/patients.json').read_text())
        many = []
        for i in range(copies):
            for p in patients:
                q = json.loads(json.dumps(p))
                q['patient_id'] = f"{p['patient_id']}x{i}"
                many.append(q)
        return {'query': query, 'patients': many}

    def test_the_reviewers_flood_scaled_down_is_bounded(self):
        # The review: valid engine requests near the body cap, many at once, each read and parsed before any gate,
        # on unbounded threads. Scaled down: 14 at once against 2 match slots and 6 request threads.
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, match_concurrency=2, max_threads=6))
        body = json.dumps(self.engine_body(60)).encode()   # 300 patients: valid, under MAX_PATIENTS
        lock, release = threading.Lock(), threading.Event()
        parsed, peak, codes = [0], [0], []
        real_read = server.Handler.read_json

        def counting_read(handler):
            result = real_read(handler)
            with lock:
                parsed[0] += 1
                peak[0] = max(peak[0], parsed[0])
            return result

        def blocked(query, patients):
            release.wait(20)
            with lock:
                parsed[0] -= 1
            return {'profile': 'trajectory-graph-1.0', 'results': []}

        def post():
            try:
                with urlopen(Request(client.url + '/api/trajectory-graph/match', data=body,
                                     headers={'Content-Type': 'application/json'}), timeout=30) as response:
                    codes.append(response.status)
            except HTTPError as error:
                codes.append(error.code)
            except OSError:
                codes.append('dropped')
        try:
            with mock.patch.object(server.Handler, 'read_json', counting_read), \
                    mock.patch.object(tg, 'run', blocked), mock.patch.object(server, 'GATE_WAIT', 0.5):
                threads = [threading.Thread(target=post) for _ in range(14)]
                for t in threads:
                    t.start()
                time.sleep(1.5)  # the gate's waiters have given up; two matches still hold their slots
                self.assertEqual(client.call('/api/health')[0], 200, 'the server answers during the flood')
                self.assertEqual(peak[0], 2, 'bodies are read only inside a match slot')
                release.set()
                for t in threads:
                    t.join(30)
            # Two were answered and the rest refused BUSY; on a slow machine a request that only arrives after the
            # release is answered too, which is fine: the property is that no more than two bodies were ever parsed.
            # A refusal beyond the request threads is written by `Server.process_request` before the body is read, and
            # the socket is then shut down: a client still uploading its large body may see a reset instead of the 503
            # ('dropped', seen on a slow CI runner, PR #234). It is the same refusal, and its body was never parsed.
            self.assertEqual(len(codes), 14)
            self.assertEqual(set(codes) - {200, 503, 'dropped'}, set(), codes)
            self.assertGreaterEqual(codes.count(200), 2, codes)
            self.assertGreaterEqual(codes.count(503) + codes.count('dropped'), 8, codes)
            self.assertGreaterEqual(codes.count(503), 1, ('at least one refusal is seen as BUSY', codes))
            self.assertEqual(peak[0], 2)
        finally:
            release.set()
            client.close()

    def test_requests_above_the_caps_are_refused_before_any_work(self):
        client = Client(server.serve('127.0.0.1', 0))
        try:
            too_many = self.engine_body(server.MAX_PATIENTS // 5 + 1)
            self.assertEqual(client.call('/api/trajectory-graph/match', body=too_many)[:2],
                             (400, {'error': 'TOO_MANY_PATIENTS'}))
            body = self.engine_body(1)
            body['patients'] = body['patients'][:1]
            body['patients'][0]['events'] = [{'id': f'e{i}'} for i in range(server.MAX_EVENTS + 1)]
            self.assertEqual(client.call('/api/trajectory-graph/match', body=body)[:2],
                             (400, {'error': 'TOO_MANY_EVENTS'}))
            wide = {'query': {'steps': [{}] * (server.MAX_STEPS + 1)}, 'windows': {}}
            self.assertEqual(client.call('/api/trajectory-store/match', body=wide)[:2],
                             (400, {'error': 'TOO_MANY_STEPS', 'by': 'server'}))
            many = {'query': {'steps': [], 'relations': [{}] * (server.MAX_RELATIONS + 1)}, 'windows': {}}
            self.assertEqual(client.call('/api/trajectory-store/match', body=many)[:2],
                             (400, {'error': 'TOO_MANY_RELATIONS', 'by': 'server'}))
        finally:
            client.close()

    def test_the_request_thread_cap_keeps_a_reserve_for_the_probes(self):
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, max_threads=1))
        import socket
        port = client.httpd.server_port
        idle = [socket.create_connection(('127.0.0.1', port))]  # holds the only ordinary slot
        try:
            time.sleep(0.2)
            # Beyond the cap, a reserve thread still answers the probes, and nothing else.
            self.assertEqual(client.call('/api/health')[:2], (200, {'profile': 'trajectory-graph-1.0'}))
            self.assertEqual(client.call('/api/ready')[0], 200)
            status, body, headers = client.call('/api/datasets')
            self.assertEqual((status, body, headers['Retry-After']), (503, {'error': 'BUSY'}, '2'))
            # With the reserve held too, 503 BUSY at once, without a thread.
            idle += [socket.create_connection(('127.0.0.1', port)) for _ in range(server.PROBE_RESERVE)]
            time.sleep(0.2)
            status, body, headers = client.call('/api/health')
            self.assertEqual((status, body, headers['Retry-After']), (503, {'error': 'BUSY'}, '2'))
        finally:
            for sock in idle:
                sock.close()
        deadline = time.time() + 5
        while client.call('/api/datasets')[0] != 200 and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(client.call('/api/datasets')[0], 200)
        self.assertEqual(server.Handler.timeout, 30)  # an idle connection holds its slot for 30 s at most
        client.close()

    def test_a_nul_byte_in_a_path_is_a_404(self):
        import socket
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, hosted=True))
        err = io.StringIO()
        try:
            with mock.patch.object(sys, 'stderr', err):
                for raw in (b'GET /index%00.html HTTP/1.0\r\n\r\n', b'GET /shared/\x00core.js HTTP/1.0\r\n\r\n',
                            b'GET /api/health%00 HTTP/1.0\r\n\r\n'):
                    with socket.create_connection(('127.0.0.1', client.httpd.server_port), timeout=5) as sock:
                        sock.sendall(raw)
                        reply = sock.recv(256)
                    self.assertTrue(reply.startswith(b'HTTP/1.0 404'), (raw, reply[:40]))
                time.sleep(0.2)
            self.assertNotIn('Traceback', err.getvalue())
            self.assertNotIn('ValueError', err.getvalue())
        finally:
            client.close()

    def test_the_hosted_surface(self):
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, hosted=True))
        try:
            for path in ('/server.py', '/access.py', '/README.md', '/shared/', '/test_access.py', '/results/build.py'):
                with self.assertRaises(HTTPError, msg=path) as caught:
                    urlopen(client.url + path, timeout=10)
                self.assertEqual(caught.exception.code, 404, path)
            for path in ('/', '/index.html', '/trajectory/', '/shared/core.js', '/shared/auth.js'):
                with urlopen(client.url + path, timeout=10) as response:
                    self.assertEqual(response.status, 200, path)
                    self.assertEqual(response.headers['Server'], 'ptm')
            self.assertEqual(client.call('/api/trajectory-graph/match', body=self.engine_body(1))[:2],
                             (404, {'error': 'NOT_FOUND'}))  # the anonymous engine route is off when hosted
            self.assertFalse(client.call('/api/datasets')[1]['caller']['owner'])  # no loopback owner when hosted
        finally:
            client.close()

    def test_a_malformed_request_line_logs_no_address_or_traceback(self):
        import socket
        for log_format in ('text', 'json'):
            client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, log_format=log_format))
            err, out = io.StringIO(), io.StringIO()
            try:
                with mock.patch.object(sys, 'stderr', err), mock.patch.object(sys, 'stdout', out):
                    for raw in (b'GET / HTTP/9.9.9\r\n\r\n', b'GET /api/health HTTP/1.1 extra\r\n\r\n'):
                        with socket.create_connection(('127.0.0.1', client.httpd.server_port), timeout=5) as sock:
                            sock.sendall(raw)
                            reply = sock.recv(1024)
                        self.assertTrue(reply, raw)  # an error page (HTTP/0.9 style for a bad version), not a hang
                    time.sleep(0.2)
                logged = err.getvalue() + out.getvalue()
                self.assertNotIn('Traceback', logged)
                self.assertNotIn('127.0.0.1', logged) if log_format == 'json' else None
                self.assertEqual(client.call('/api/health')[0], 200)
            finally:
                client.close()

    def test_the_owner_is_only_a_request_addressed_to_localhost(self):
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False))
        try:
            self.assertTrue(client.call('/api/datasets')[1]['caller']['owner'])  # Host: 127.0.0.1:<port>
            for host in ('rebind.attacker.example', f'rebind.attacker.example:{client.httpd.server_port}',
                         'tunnel.example.org'):
                caller = client.call('/api/datasets', headers={'Host': host})[1]['caller']
                self.assertFalse(caller['owner'], host)
        finally:
            client.close()

    def test_readiness_opens_nothing_and_details_only_for_the_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, mimic_store=tmp))
            try:
                anonymous = {'Host': 'elsewhere.example'}
                self.assertEqual(client.call('/api/ready', headers=anonymous)[:2], (200, {'ready': True}))
                self.assertEqual(client.call('/api/ready')[1],
                                 {'ready': True, 'datasets': {'ready': 0, 'pending': 0, 'failed': 0, 'idle': 1}})
                self.assertFalse(client.httpd.store.opened, 'a readiness probe never opens a store')
            finally:
                client.close()

    def test_the_content_security_policy_covers_every_page(self):
        realm = access.OidcVerifier(ISSUER, 'http://127.0.0.1:9/certs', AUDIENCE)
        client = Client(server.serve('127.0.0.1', 0, trajectory_store=False, verifier=realm))
        try:
            with urlopen(client.url + '/index.html', timeout=10) as response:
                csp = response.headers['Content-Security-Policy']
        finally:
            client.close()
        directives = dict(d.strip().split(' ', 1) for d in csp.split(';'))
        self.assertEqual(directives['default-src'], "'self'")
        self.assertEqual(directives['frame-ancestors'], "'none'")
        self.assertEqual(directives['connect-src'], "'self' https://keycloak.example.test")
        self.assertNotIn('unsafe-inline', directives['script-src'])
        self.assertNotIn('unsafe-eval', directives['script-src'])
        import base64
        import hashlib
        import re
        pages = sorted(HERE.glob('**/*.html'))
        self.assertGreaterEqual(len(pages), 6)
        for page in pages:
            text = page.read_text(encoding='utf-8')
            for script in re.findall(r'<script>(.*?)</script>', text, re.S):
                digest = base64.b64encode(hashlib.sha256(script.encode()).digest()).decode()
                self.assertIn(f"'sha256-{digest}'", directives['script-src'], page)
            self.assertIsNone(re.search(r'<[^>]+\son[a-z]+\s*=', text), f'inline event handler in {page}')
            self.assertNotIn('javascript:', text, page)
            self.assertIsNone(re.search(r'<(script|link|img)[^>]+(src|href)="(https?:)?//', text), f'external resource in {page}')
        for script in sorted(HERE.glob('**/*.js')):
            text = script.read_text(encoding='utf-8')
            self.assertIsNone(re.search(r'\son[a-z]+=\\?["\']', text), f'inline handler in markup built by {script}')
            self.assertNotIn('eval(', text, script)
            self.assertNotIn('new Function', text, script)


# D50c: a synthetic-store worker run as itself, with any store build it would run made to take 6 s more (`slow`) or to
# fail (`refuse`), and (with a directory) the modules it had loaded written there when it exits normally.
TRAP = '''
import atexit, json, os, runpy, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1]); sys.path.insert(0, sys.argv[2])
from patterns import execution_store as es
mode, record = sys.argv[3], sys.argv[4]

class Builder(es.StoreBuilder):
    def __init__(self, *args, **kwargs):
        if mode == 'refuse':
            raise RuntimeError('A_WORKER_BUILT_A_STORE')
        time.sleep(6)
        super().__init__(*args, **kwargs)
es.StoreBuilder = Builder
if record:
    atexit.register(lambda: Path(record, str(os.getpid())).write_text(json.dumps(sorted(sys.modules))))
sys.argv = sys.argv[5:]
runpy.run_path(sys.argv[0], run_name='__main__')
'''


def trapped(command, mode, record=''):
    """A worker's command ([python, -I, match_worker.py, *args]) run under TRAP."""
    return [command[0], '-I', '-c', TRAP, str(ROOT), str(HERE), mode, str(record), *command[2:]]


def costly_request(windows, steps=6, relaxations=5, search_budget=10_000_000):
    """A costly shape within the hosted caps: seizure steps chained by `after` 1 to 2 days, with tiny-cost relaxations
    so every subset of them is tried. D50's shape cycled first, last and any with 4 relaxations (about 7 s in process
    on E3d's store); since E0d times letter mentions from their wording it takes about 0.35 s, so every step is `any`
    and there are 5 relaxations: about 8.6 s in process on the served store and 3.1 s with `STORE_TIME = None`, at the
    hosted search budget (development Mac)."""
    day = 1440
    occ = ('any',)
    return {'query': {'profile': 'trajectory-graph-1.0', 'scope': 'any',
                      'steps': [{'id': f'S{i}', 'concept': 'seizure', 'occurrence': occ[i % len(occ)]} for i in range(steps)],
                      'relations': [{'id': f'edge:{i}', 'kind': 'after', 'from': f'S{i}', 'to': f'S{i + 1}',
                                     'min': day, 'max': 2 * day} for i in range(steps - 1)],
                      'relaxations': [{'id': f'gap:{i}', 'kind': 'extend_max', 'relation': f'edge:{i}',
                                       'max': 5 * day, 'cost': '0.01'} for i in range(relaxations)],
                      'budget': '1', 'search_budget': search_budget},
            'conditions': None, 'windows': windows}


NODE = os.environ.get('NODE', 'node')
PAGE_REQUESTS = {}


def page_requests(which):
    """The trajectory page's own store requests (`e3d_requests.cjs --set templates|census`, the page's translator run by
    node over the served cohort), cached; the test is skipped without node or the cohort."""
    if not store_trajectory.COHORT.is_file():
        raise unittest.SkipTest('run demos/mockups/synthetic/generate.py first')
    if which not in PAGE_REQUESTS:
        try:
            out = subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(store_trajectory.COHORT), '--set', which],
                                 check=True, capture_output=True, text=True, cwd=ROOT).stdout
        except OSError:
            raise unittest.SkipTest('node is not available')
        PAGE_REQUESTS[which] = json.loads(out)
    return PAGE_REQUESTS[which]


def page_body(case):
    """A page case as the page (and the image check) posts it: a copy, so a test may change it."""
    return json.loads(json.dumps({k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor')
                                  if case.get(k) is not None}))


def is_index(relation):
    return relation['id'].startswith(server.INDEX_RELATION_PREFIX)


def sized(steps, index, user):
    """A store request of `steps` steps, `index` relations labelled `index:` and `user` others (shape only)."""
    ids = [f'S{i}' for i in range(steps)] or ['START']
    after = lambda rid, i: {'id': rid, 'kind': 'after', 'from': 'START', 'to': ids[i % len(ids)], 'min': 0}
    return {'query': {'profile': 'trajectory-graph-1.0', 'scope': 'any',
                      'steps': [{'id': s, 'concept': 'seizure', 'occurrence': 'any'} for s in ids[:steps]],
                      'relations': [after(f'index:scope:{i}', i) for i in range(index)] + [after(f'edge:{i}', i) for i in range(user)],
                      'relaxations': []},
            'conditions': None, 'windows': {}, 'index': {'rule': 'index_anchor_v1', 'start': {'step': 'S0', 'offset': 0}, 'end': None}}


class IndexRelationCapTests(unittest.TestCase):
    """D50d: since D52d the page writes an anchored request's scope and eligibility as `index:` relations (Graph: 12, beside
    4 of the user's), so the hosted cap of 8 relations refused every anchored template and the page matched in the
    browser. The user's relations are capped as before; the `index:` ones by what the translator can write for the
    request's step count (3 * steps - 1); any caller can label a relation `index:`, so that is all they buy. Since the
    review's L1 only the translator's shape counts as `index:` (`after`, an index block, from or to START, END or its step)."""

    def test_every_page_request_is_within_the_caps_hosted_and_locally(self):
        templates = page_requests('templates')
        self.assertEqual(len(templates['cases']), 9, [c['name'] for c in templates['cases']])
        graph = next(c for c in templates['cases'] if c['name'] == 'graph, stated findings')['query']['relations']
        self.assertEqual((sum(map(is_index, graph)), len(graph)), (12, 16), 'the shape D50d was found on')
        self.assertGreater(len(graph), server.HOSTED_MAX_RELATIONS, 'refused before D50d')
        cases = templates['cases'] + page_requests('census')['cases']
        for case in cases:
            for hosted in (True, False):
                server.check_size(page_body(case), hosted=hosted)   # raises SizeError above a cap
        self.assertGreater(len(cases), 400)

    def test_page_requests_stay_within_the_translators_bound(self):
        # 3U + H + 1 (U user steps, H hidden ones), at most 3 * steps - 1: the bound max_index_relations states.
        for case in page_requests('templates')['cases'] + page_requests('census')['cases']:
            q = case['query']
            hidden = sum(1 for s in q['steps'] if s['id'] in ('@index_start', '@index_end'))
            index = sum(map(is_index, q['relations']))
            self.assertEqual(case['anchor_mode'] == 'index', hidden > 0, case['name'])
            self.assertLessEqual(index, 3 * (len(q['steps']) - hidden) + hidden + 1 if hidden else 0, case['name'])
            self.assertLessEqual(index, server.max_index_relations(len(q['steps'])), case['name'])

    def test_too_many_user_relations_are_refused_beside_the_index_relations(self):
        steps, most = server.HOSTED_MAX_STEPS, server.max_index_relations(server.HOSTED_MAX_STEPS)
        self.assertEqual(most, 17)
        server.check_size(sized(steps, most, server.HOSTED_MAX_RELATIONS), hosted=True)
        with self.assertRaises(server.SizeError) as caught:
            server.check_size(sized(steps, 0, server.HOSTED_MAX_RELATIONS + 1), hosted=True)
        self.assertEqual(str(caught.exception), 'TOO_MANY_RELATIONS')
        with self.assertRaises(server.SizeError) as caught:
            server.check_size(sized(steps, most, server.HOSTED_MAX_RELATIONS + 1), hosted=True)
        self.assertEqual(str(caught.exception), 'TOO_MANY_RELATIONS')
        # A relation without a string id, or not a dict, is the user's (the store refuses it by name).
        odd = sized(steps, 0, server.HOSTED_MAX_RELATIONS)
        odd['query']['relations'].append({'id': 7})
        with self.assertRaises(server.SizeError):
            server.check_size(odd, hosted=True)
        local = sized(server.MAX_STEPS, 0, server.MAX_RELATIONS + 1)
        with self.assertRaises(server.SizeError):
            server.check_size(local)

    def test_too_many_index_relations_for_the_step_count_are_refused(self):
        for steps in range(0, server.HOSTED_MAX_STEPS + 1):
            most = server.max_index_relations(steps)
            self.assertEqual(most, max(0, 3 * steps - 1))
            server.check_size(sized(steps, most, 0), hosted=True)
            with self.assertRaises(server.SizeError) as caught:
                server.check_size(sized(steps, most + 1, 0), hosted=True)
            self.assertEqual(str(caught.exception), 'TOO_MANY_INDEX_RELATIONS', steps)
        with self.assertRaises(server.SizeError):
            server.check_size(sized(server.MAX_STEPS, server.max_index_relations(server.MAX_STEPS) + 1, 0))

    def test_page_requests_index_relations_all_have_the_translators_shape(self):
        # L1: every `index:` relation the page writes is `after`, in a request with an index block, from or to START, END or
        # a step of that block, so index_relations counts them all.
        for case in page_requests('templates')['cases'] + page_requests('census')['cases']:
            body = page_body(case)
            self.assertEqual(server.index_relations(body), sum(map(is_index, body['query']['relations'])), case['name'])

    def test_index_labelled_relations_not_in_the_translators_shape_are_the_users(self):
        # D50d review, L1: the allowance is for the translator's shape only; anything else counts against the user's cap.
        full = lambda: sized(server.HOSTED_MAX_STEPS, 0, server.HOSTED_MAX_RELATIONS)
        shaped = {'id': 'index:scope:S3', 'kind': 'after', 'from': 'START', 'to': 'S3', 'min': 0}
        variants = {'during': (lambda b: b['query']['relations'].append({**shaped, 'kind': 'during'})),
                    'no kind': (lambda b: b['query']['relations'].append({k: v for k, v in shaped.items() if k != 'kind'})),
                    'no index block': (lambda b: (b.pop('index'), b['query']['relations'].append(shaped))),
                    'index block not a dict': (lambda b: (b.update(index=['S0']), b['query']['relations'].append(shaped))),
                    'neither START, END nor an index step': (lambda b: b['query']['relations'].append(
                        {**shaped, 'from': 'S1', 'to': 'S3'})),
                    'a step the index block does not name': (lambda b: b['query']['relations'].append(
                        {**shaped, 'from': 'S2', 'to': 'S3'}))}
        for name, change in variants.items():
            body = full()
            change(body)
            with self.assertRaises(server.SizeError, msg=name) as caught:
                server.check_size(body, hosted=True)
            self.assertEqual(str(caught.exception), 'TOO_MANY_RELATIONS', name)
            self.assertEqual(server.index_relations(body), 0, name)
        body = full()
        body['query']['relations'].append(shaped)
        server.check_size(body, hosted=True)   # the translator's shape: the allowance, not the user's cap
        self.assertEqual(server.index_relations(body), 1)
        # From or to the block's step counts (the scope-start shape), as does a relation to END.
        body = full()
        body['query']['relations'] += [{**shaped, 'id': 'index:scope-start:S3', 'from': 'S0'},
                                       {**shaped, 'id': 'index:followed', 'from': 'S3', 'to': 'END'}]
        self.assertEqual(server.index_relations(body), 2)
        server.check_size(body, hosted=True)

    def test_spoofed_index_ids_cannot_pass_the_bound(self):
        # However a request labels its relations, it carries at most the relation cap plus 3 * the step cap - 1.
        most = server.HOSTED_MAX_RELATIONS + server.max_index_relations(server.HOSTED_MAX_STEPS)
        self.assertEqual(most, 25)
        for index in range(0, most + 2):
            body = sized(server.HOSTED_MAX_STEPS, index, most + 1 - index)
            with self.assertRaises(server.SizeError, msg=index):
                server.check_size(body, hosted=True)
        # More steps to raise the index bound are themselves capped. `sized` writes an index block naming S0, which is
        # then a hidden step and not the user's (I2), so it takes two more steps than the cap to be refused.
        server.check_size(sized(server.HOSTED_MAX_STEPS + 1, 0, 0), hosted=True)
        with self.assertRaises(server.SizeError) as caught:
            server.check_size(sized(server.HOSTED_MAX_STEPS + 2, 0, 0), hosted=True)
        self.assertEqual(str(caught.exception), 'TOO_MANY_STEPS')


# W4: `server.py` reads the engine through the public facade (`api.engine_profile`, `api.match_events`). The local engine
# route's refusal bodies must not move. These are the answers 835e975 (W3) gave to each request below, run at that commit.
ENGINE_ROUTE_BODIES = {
    'bad search budget': (400, {"error": "INVALID_SEARCH_BUDGET"}),
    'body a list': (400, {"error": "REQUEST_FIELDS_MUST_BE_QUERY_AND_PATIENTS"}),
    'body a string': (400, {"error": "REQUEST_FIELDS_MUST_BE_QUERY_AND_PATIENTS"}),
    'duplicate event': (400, {"error": "DUPLICATE_EVENT"}),
    'extra field': (400, {"error": "REQUEST_FIELDS_MUST_BE_QUERY_AND_PATIENTS"}),
    'invalid cost': (400, {"error": "INVALID_COST"}),
    'invalid cost, relaxation': (400, {"error": "INVALID_COST"}),
    'invalid event start': (400, {"error": "INVALID_EVENT_START"}),
    'invalid patient': (400, {"error": "INVALID_EVENT"}),
    'invalid window': (400, {"error": "INVALID_WINDOW"}),
    'missing patients': (400, {"error": "REQUEST_FIELDS_MUST_BE_QUERY_AND_PATIENTS"}),
    'no steps': (400, {"error": "NO_STEPS"}),
    'patient not an object': (400, {"error": "INVALID_PATIENT"}),
    'patients not a list': (400, {"error": "REQUEST_FIELDS_MUST_BE_QUERY_AND_PATIENTS"}),
    'query not an object': (400, {"error": "UNSUPPORTED_PROFILE"}),
    'too many events': (400, {"error": "TOO_MANY_EVENTS"}),
    'too many patients': (400, {"error": "TOO_MANY_PATIENTS"}),
    'too many relations': (400, {"error": "TOO_MANY_RELATIONS"}),
    'too many relaxations': (400, {"error": "TOO_MANY_RELAXATIONS"}),
    'too many steps': (400, {"error": "TOO_MANY_STEPS"}),
    'unknown relation step': (400, {"error": "UNKNOWN_RELATION_STEP"}),
    'unsupported profile': (400, {"error": "UNSUPPORTED_PROFILE"}),
}


def engine_route_cases():
    query = json.loads((ROOT / 'examples/trajectory-graph/query.json').read_text())
    patients = json.loads((ROOT / 'examples/trajectory-graph/patients.json').read_text())

    def body(query_change=lambda q: None, patients_change=lambda p: None):
        q, p = json.loads(json.dumps(query)), json.loads(json.dumps(patients))
        query_change(q)
        patients_change(p)
        return {'query': q, 'patients': p}
    first = query['relations'][0]['id']
    return {
        'extra field': {**body(), 'x': 1},
        'missing patients': {'query': query},
        'patients not a list': {'query': query, 'patients': {}},
        'body a list': [],
        'body a string': 'x',
        'too many patients': {'query': query, 'patients': [patients[0]] * (server.MAX_PATIENTS + 1)},
        'too many events': {'query': query, 'patients': [{**patients[0], 'events': [{'id': f'e{i}'} for i in range(server.MAX_EVENTS + 1)]}]},
        'too many steps': {'query': {**query, 'steps': [query['steps'][0]] * (server.MAX_STEPS + 1)}, 'patients': []},
        'too many relations': {'query': {**query, 'relations': [{}] * (server.MAX_RELATIONS + 1)}, 'patients': []},
        'too many relaxations': {'query': {**query, 'relaxations': [{}] * (server.MAX_RELATIONS + 1)}, 'patients': []},
        'invalid cost': body(lambda q: q.update(budget='x')),
        'invalid cost, relaxation': body(lambda q: q.update(relaxations=[
            {'id': 'x', 'kind': 'extend_max', 'cost': 'y', 'relation': first, 'max': 99999}])),
        'unsupported profile': body(lambda q: q.update(profile='other')),
        'query not an object': {'query': 3, 'patients': []},
        'invalid patient': body(patients_change=lambda p: p[0].update(events=[{'id': 'a', 'concept': 'x', 'start': [5, 1]}])),
        'patient not an object': {'query': query, 'patients': [3]},
        'invalid event start': body(patients_change=lambda p: p[0]['events'][0].update(start=[5, 1])),
        'duplicate event': body(patients_change=lambda p: p[0]['events'].append(dict(p[0]['events'][0]))),
        'invalid window': body(patients_change=lambda p: p[0].update(window={'start': 5, 'end': 1})),
        'no steps': body(lambda q: q.update(steps=[])),
        'unknown relation step': body(lambda q: q['relations'][0].update(to='Z')),
        'bad search budget': body(lambda q: q.update(search_budget=0)),
    }


class EngineRouteRefusalTests(unittest.TestCase):
    def test_every_refusal_body_equals_its_835e975_value(self):
        cases = engine_route_cases()
        self.assertEqual(set(cases), set(ENGINE_ROUTE_BODIES))
        client = Client(server.serve('127.0.0.1', 0))
        try:
            wait_ready(client)
            for name, request in cases.items():
                with self.subTest(name):
                    status, body, _ = client.call('/api/trajectory-graph/match', body=request)
                    self.assertEqual((status, body), ENGINE_ROUTE_BODIES[name])
            # a body that is not JSON, and the answer to a valid request
            self.assertEqual(client.call('/api/trajectory-graph/match', body=b'{not json')[:2], (400, {'error': 'MALFORMED_REQUEST'}))
            status, body, _ = client.call('/api/trajectory-graph/match', body=cases_ok())
            self.assertEqual((status, len(body['results'])), (200, 5))
            self.assertEqual(client.call('/api/health')[:2], (200, {'profile': 'trajectory-graph-1.0'}))
        finally:
            client.close()


def cases_ok():
    return {'query': json.loads((ROOT / 'examples/trajectory-graph/query.json').read_text()),
            'patients': json.loads((ROOT / 'examples/trajectory-graph/patients.json').read_text())}


def with_hidden_steps(body, user, hidden=2):
    """`body` (a `sized` request) with `hidden` translator steps (`@index_start`, `@index_end`) added to its `user` steps,
    and an index block naming them, as the page writes an index period."""
    body['query']['steps'] = body['query']['steps'][:user]
    names = ['@index_start', '@index_end'][:hidden]
    body['query']['steps'] += [{'id': n, 'concept': 'seizure', 'occurrence': 'first' if 'start' in n else 'last'} for n in names]
    body['index'] = {'rule': 'index_anchor_v1', 'start': {'step': names[0], 'offset': 0},
                     'end': {'step': names[-1], 'offset': 0}}
    return body


class HiddenStepCapTests(unittest.TestCase):
    """I2: the hosted step cap counts the user's steps, not the ones the translator adds for an index period (the steps the
    index block names), so Graph with a sixth user step and an event-placed end is not refused."""

    def raised(self, body):
        try:
            server.check_size(body, hosted=True)
        except server.SizeError as error:
            return str(error)
        return None

    def test_every_page_request_passes_unchanged(self):
        for case in page_requests('templates')['cases'] + page_requests('census')['cases']:
            self.assertIsNone(self.raised(page_body(case)), case['name'])
            server.check_size(page_body(case))

    def test_six_user_steps_and_two_hidden_ones_are_answered_but_seven_are_not(self):
        six = with_hidden_steps(sized(server.HOSTED_MAX_STEPS, 0, 0), server.HOSTED_MAX_STEPS)
        self.assertEqual(len(six['query']['steps']), server.HOSTED_MAX_STEPS + 2)
        self.assertIsNone(self.raised(six))
        seven = with_hidden_steps(sized(server.HOSTED_MAX_STEPS + 1, 0, 0), server.HOSTED_MAX_STEPS + 1)
        self.assertEqual(self.raised(seven), 'TOO_MANY_STEPS')
        one_hidden = with_hidden_steps(sized(server.HOSTED_MAX_STEPS + 1, 0, 0), server.HOSTED_MAX_STEPS, hidden=1)
        self.assertEqual(len(one_hidden['query']['steps']), server.HOSTED_MAX_STEPS + 1)
        self.assertIsNone(self.raised(one_hidden))
        self.assertEqual(server.hidden_step_count(six), 2)
        self.assertEqual(server.hidden_step_count(one_hidden), 1)
        self.assertEqual(server.hidden_step_count(seven), 2, 'two hidden, but seven user steps')

    def test_a_block_that_does_not_name_a_step_counts_every_step(self):
        for name, side in {'a missing step': {'step': 'NOPE', 'offset': 0}, 'a list': {'step': ['S0'], 'offset': 0},
                           'a number': {'step': 3, 'offset': 0}, 'a dict': {'step': {'S0': 1}, 'offset': 0},
                           'no step': {'offset': 0}, 'not an object': 'S0'}.items():
            for key in ('start', 'end'):
                body = with_hidden_steps(sized(server.HOSTED_MAX_STEPS, 0, 0), server.HOSTED_MAX_STEPS)
                body['index'][key] = side
                self.assertEqual(server.hidden_step_count(body), 0, (name, key))
                self.assertEqual(self.raised(body), 'TOO_MANY_STEPS', (name, key))
        body = with_hidden_steps(sized(server.HOSTED_MAX_STEPS, 0, 0), server.HOSTED_MAX_STEPS)
        body['index'] = ['@index_start']
        self.assertEqual(self.raised(body), 'TOO_MANY_STEPS')
        body['index'] = {'start': {'step': '@index_start'}, 'end': None}
        self.assertEqual(server.hidden_step_count(body), 1)

    def test_one_step_named_twice_is_one_hidden_step(self):
        body = with_hidden_steps(sized(server.HOSTED_MAX_STEPS, 0, 0), server.HOSTED_MAX_STEPS, hidden=1)
        self.assertEqual(server.hidden_step_count(body), 1)
        self.assertEqual(body['index']['start']['step'], body['index']['end']['step'])
        body['query']['steps'].append({'id': 'EXTRA', 'concept': 'seizure', 'occurrence': 'any'})
        self.assertEqual(self.raised(body), 'TOO_MANY_STEPS', 'a second hidden step needs a second name')

    def test_the_most_relations_a_hosted_request_can_carry_is_31(self):
        steps = server.HOSTED_MAX_STEPS + 2
        most = server.max_index_relations(steps)
        self.assertEqual((most, server.HOSTED_MAX_RELATIONS + most), (23, 31))
        body = with_hidden_steps(sized(steps, most, server.HOSTED_MAX_RELATIONS), server.HOSTED_MAX_STEPS)
        self.assertIsNone(self.raised(body))
        self.assertEqual(len(body['query']['relations']), 31)
        body['query']['relations'].append({**body['query']['relations'][-1], 'id': 'index:one-more'})
        self.assertEqual(self.raised(body), 'TOO_MANY_INDEX_RELATIONS')


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class HostedStoreBoundTests(unittest.TestCase):
    """The security re-check's M1 residual: one small request must not hold the synthetic store for long. Hosted, the
    search budget is clamped, the caps are lower, and every match runs in a child process killed at the time limit."""

    @classmethod
    def setUpClass(cls):
        from test_store_trajectory import requests
        cls.client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=1.0))
        wait_ready(cls.client)
        pids = sorted(json.loads(store_trajectory.COHORT.read_text())['patients'], key=lambda p: p['patient_id'])
        cls.pids = [p['patient_id'] for p in pids]
        cls.page_like = requests(cls.pids)
        cls.windows = {pid: {'start': 0, 'end': 3653 * 10 * 1440} for pid in cls.pids}

    @classmethod
    def tearDownClass(cls):
        cls.client.close()

    def adversarial(self, steps=6, relaxations=5, search_budget=10_000_000):
        return costly_request(self.windows, steps, relaxations, search_budget)

    def test_a_costly_request_is_cut_at_the_time_limit_and_the_store_recovers(self):
        started = time.perf_counter()
        status, body, _ = self.client.call('/api/trajectory-store/match', body=self.adversarial())
        elapsed = time.perf_counter() - started
        self.assertEqual((status, body), (503, {'error': 'MATCH_TIME_LIMIT'}))
        self.assertLess(elapsed, 4, 'cut near the 1 s limit (plus waiting for the child to be ready)')
        # The child is started again; the page's own kind of request is answered.
        for name, request in list(self.page_like.items())[:2]:
            status, body, _ = self.client.call('/api/trajectory-store/match', body=request)
            self.assertEqual(status, 200, (name, body))

    def test_the_adversarial_eight_step_shape_with_31_relations_is_killed_and_the_next_is_answered(self):
        # I2: 6 user steps and 2 hidden ones, the most relations (8 + 23 = 31) and the most relaxations, at the hosted budget.
        steps = server.HOSTED_MAX_STEPS
        request = costly_request(self.windows, steps, server.HOSTED_MAX_RELAXATIONS, 10_000_000)
        query = request['query']
        user = query['relations']
        first = len(user)
        user += [{**user[0], 'id': f'edge:{first + i}', 'to': f'S{i + 2}'} for i in range(server.HOSTED_MAX_RELATIONS - first)]
        with_hidden_steps(request, steps)
        ids = [s['id'] for s in query['steps']]
        most = server.max_index_relations(len(ids))
        query['relations'] += [{'id': f'index:scope:{i}', 'kind': 'after', 'from': 'START', 'to': ids[i % len(ids)], 'min': 0}
                               for i in range(most)]
        self.assertEqual((len(query['relations']), len(query['relaxations']), len(ids)), (31, 6, 8))
        server.check_size(request, hosted=True)
        status, body, _ = self.client.call('/api/trajectory-store/match', body=request)
        self.assertEqual((status, body), (503, {'error': 'MATCH_TIME_LIMIT'}))
        for name, page in list(self.page_like.items())[:2]:
            status, body, _ = self.client.call('/api/trajectory-store/match', body=page)
            self.assertEqual(status, 200, (name, body))

    def test_hosted_answers_equal_the_in_process_store(self):
        # Through the child, at the clamped budget, the page's requests get the in-process store's answers at 40,000.
        local = Client(server.serve('127.0.0.1', 0))
        try:
            wait_ready(local)
            for name, request in self.page_like.items():
                hosted = self.client.call('/api/trajectory-store/match', body=request)
                direct = local.call('/api/trajectory-store/match', body=request)
                self.assertEqual(hosted[0], direct[0], name)
                if hosted[0] == 200:
                    # the context id digests the request, search budget included, so it differs by design
                    strip = lambda b: {k: v for k, v in b.items() if k not in ('elapsed_ms', 'context_id')}
                    self.assertEqual(strip(hosted[1]), strip(direct[1]), name)
        finally:
            local.close()

    def test_the_pages_anchored_templates_are_answered_hosted(self):
        # D50d: posted as the image check posts them (E0d rule 8), every template under both settings, anchored since
        # D52d, is answered by the hosted store rather than refused (400 TOO_MANY_RELATIONS sent the page to the browser).
        cases = page_requests('templates')['cases']
        self.assertEqual(sum(c['anchor_mode'] == 'index' for c in cases), 9)
        for case in cases:
            status, body, _ = self.client.call('/api/trajectory-store/match', body=page_body(case))
            self.assertEqual(status, 200, (case['name'], str(body)[:300]))
            self.assertTrue(body.get('results') and 'error' not in body, case['name'])
        # Past the user's cap the server still refuses, index relations or not.
        graph = page_body(next(c for c in cases if c['name'] == 'graph, stated findings'))
        user = [r for r in graph['query']['relations'] if not is_index(r)]
        graph['query']['relations'] += [{**user[0], 'id': f'extra:{i}'} for i in range(server.HOSTED_MAX_RELATIONS + 1 - len(user))]
        self.assertEqual(self.client.call('/api/trajectory-store/match', body=graph)[:2],
                         (400, {'error': 'TOO_MANY_RELATIONS', 'by': 'server'}))

    def test_a_hosted_partial_request_is_answered_within_the_time_limit_and_the_worker_is_not_killed(self):
        # D61: the page's second request, `partial: true`, runs in the same child. The partial's deadline is counted from the
        # call's start, so the call is bounded; on a template it is answered with the partial's counts, inside the limit (so
        # the child is not killed).
        cases = [c for c in page_requests('templates')['cases'] if 'stated' in c['name']]
        self.assertTrue(cases)
        for case in cases:
            body = {**page_body(case), 'partial': True}
            started = time.perf_counter()
            status, answer, _ = self.client.call('/api/trajectory-store/match', body=body)
            elapsed = time.perf_counter() - started
            self.assertEqual(status, 200, (case['name'], str(answer)[:300]))
            self.assertIn('partial_counts', answer, case['name'])
            self.assertLess(elapsed, 1.0, (case['name'], 'within the 1 s time limit, so not killed'))
            self.assertNotIn('error', answer)
        status, answer, _ = self.client.call('/api/trajectory-store/match', body={**page_body(cases[0]), 'partial': 'yes'})
        self.assertEqual(status, 400, answer)

    def test_hosted_caps_and_the_budget_clamp(self):
        call = lambda body: self.client.call('/api/trajectory-store/match', body=body)[:2]
        self.assertEqual(call(self.adversarial(steps=server.HOSTED_MAX_STEPS + 1, relaxations=0)),
                         (400, {'error': 'TOO_MANY_STEPS', 'by': 'server'}))
        too_relaxed = self.adversarial(relaxations=0)
        too_relaxed['query']['relaxations'] = [{'id': f'concept:S{i % 6}', 'kind': 'widen_concept', 'step': f'S{i % 6}',
                                                'concept': 'seizure', 'cost': '0.01'} for i in range(server.HOSTED_MAX_RELAXATIONS + 1)]
        self.assertEqual(call(too_relaxed), (400, {'error': 'TOO_MANY_RELAXATIONS', 'by': 'server'}))
        costly = self.adversarial(relaxations=1)
        costly['query']['budget'] = '1.5'
        self.assertEqual(call(costly), (400, {'error': 'RELAXATION_BUDGET_ABOVE_HOSTED_MAX', 'by': 'server'}))
        original = self.adversarial()
        clamped = server.hosted_request(original)
        self.assertEqual(clamped['query']['search_budget'], server.HOSTED_SEARCH_BUDGET)
        self.assertEqual(original['query']['search_budget'], 10_000_000, "the caller's request is not changed")
        lower = self.adversarial(search_budget=200)
        self.assertEqual(server.hosted_request(lower)['query']['search_budget'], 200)
        missing = self.adversarial()
        del missing['query']['search_budget']
        self.assertEqual(server.hosted_request(missing)['query']['search_budget'], server.HOSTED_SEARCH_BUDGET)
        # W4: a step lists at most 8 alternatives hosted, a request 16 in all; locally only the engine's 64 per step.
        def listing(*sizes):
            body = self.adversarial(steps=len(sizes), relaxations=0)
            for step, n in zip(body['query']['steps'], sizes):
                step['concept'] = [f'c{k}' for k in range(n)]
            return body
        self.assertEqual(call(listing(server.HOSTED_MAX_ALTERNATIVES_PER_STEP + 1)),
                         (400, {'error': 'TOO_MANY_ALTERNATIVES', 'by': 'server'}))
        self.assertEqual(call(listing(8, 8, 1 + 1)), (400, {'error': 'TOO_MANY_ALTERNATIVES', 'by': 'server'}))
        for sizes in ((8, 8), (8,), (2, 2, 2)):
            server.check_size(listing(*sizes), hosted=True)
        server.check_size(listing(9, 9), hosted=False)
        self.assertEqual(self.client.call('/api/limits')[1],
                         {'hosted': True, 'search_budget': server.HOSTED_SEARCH_BUDGET, 'match_time_limit_s': 1.0,
                          'max_steps': server.HOSTED_MAX_STEPS, 'max_relaxations': server.HOSTED_MAX_RELAXATIONS,
                          'max_alternatives_per_step': server.HOSTED_MAX_ALTERNATIVES_PER_STEP,
                          'max_alternatives': server.HOSTED_MAX_ALTERNATIVES,
                          'max_absences': server.HOSTED_MAX_ABSENCES,
                          'store_query': {'search_budget': server.HOSTED_STORE_SEARCH_BUDGET,
                                          'max_steps': server.HOSTED_STORE_MAX_STEPS,
                                          'max_relations': server.HOSTED_STORE_MAX_RELATIONS,
                                          'max_relaxations': server.HOSTED_STORE_MAX_RELAXATIONS,
                                          'max_budget': '1'}})

    def test_a_hosted_realm_needs_the_client_id(self):
        realm = access.OidcVerifier(ISSUER, 'http://127.0.0.1:9/certs', AUDIENCE)  # no client id
        with self.assertRaises(ValueError) as caught:
            server.serve('127.0.0.1', 0, trajectory_store=False, hosted=True, verifier=realm)
        self.assertEqual(str(caught.exception), 'HOSTED_REALM_NEEDS_PTM_OIDC_CLIENT_ID')


class PlantedMatcher(match_worker.IsolatedMatcher):
    """D61b: an `IsolatedMatcher` whose child is `d61b_planted_worker.py` (slow sub-requests planted at the child's own
    `store_conditions.match`, which a patch in this process never reaches: the child is `python -I match_worker.py`). The server is
    handed this class by patching `match_worker.IsolatedMatcher` while it is built; no production hook."""
    plan_file = None

    def _command(self, scratch):
        command = super()._command(scratch)
        return [command[0], '-I', str(HERE / 'd61b_planted_worker.py'), str(self.plan_file), *command[3:]]


class DeadlineReserveTests(unittest.TestCase):
    def test_the_kill_leaves_the_partials_reserve_beyond_its_deadline(self):
        # D61b: the guard is not a bound (a sub-request can be several times the longest before it, and the first has no
        # estimate), so the kill must stay `PARTIAL_RESERVE_S` beyond the deadline. A `PTM_MATCH_TIME_LIMIT` under 2.0 is accepted
        # (anything in (0, 30]) and makes a hosted partial killable; the next test holds every deployed configmap to the reserve.
        from patterns import store_partial
        self.assertEqual(server.HOSTED_MATCH_TIME_LIMIT, 2.0)
        self.assertGreaterEqual(server.HOSTED_MATCH_TIME_LIMIT - store_partial.DEADLINE_S, store_partial.PARTIAL_RESERVE_S)
        self.assertEqual(store_partial.PARTIAL_RESERVE_S, 0.5)

    def test_every_deployed_match_time_limit_leaves_the_reserve(self):
        # The deadline does not follow `PTM_MATCH_TIME_LIMIT` (deriving it would change served code); instead every
        # deployment the repository holds must configure a limit that leaves `PARTIAL_RESERVE_S` beyond `DEADLINE_S`, so
        # lowering the limit in a configmap without lowering the deadline fails here, before it reaches a cluster. A
        # deployment that does not set it gets `HOSTED_MATCH_TIME_LIMIT`, held by the test above.
        import re
        from patterns import store_partial
        maps = sorted((ROOT / 'deploy').rglob('configmap.yaml'))
        found = {}
        for path in maps:
            for line in path.read_text().splitlines():
                hit = re.match(r'\s*PTM_MATCH_TIME_LIMIT:\s*["\']?([^"\'\s#]+)', line)
                if hit:
                    found[path.relative_to(ROOT).as_posix()] = hit.group(1)
        self.assertIn('deploy/ids3/ptm/dev/configmap.yaml', found, ('the hosted deployment sets no limit any more', maps))
        for where, raw in found.items():
            with mock.patch.dict(os.environ, {'PTM_MATCH_TIME_LIMIT': raw}):
                limit = server.match_time_limit_from(None, hosted=True)   # the server's own parse and bounds
            self.assertGreaterEqual(limit - store_partial.DEADLINE_S, store_partial.PARTIAL_RESERVE_S,
                                    (where, raw, 'leaves less than the reserve beyond the partial deadline'))


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class HostedPartialDeadlineTests(unittest.TestCase):
    """D61b rule 3: a partial that is slowed inside the child, at the hosted limit (2.0 s), stops by `DEADLINE` and is never killed.
    The two plants a uniform one cannot be: (a) fast sub-requests, then one about 5x the longest just under the deadline; (b) a main
    match ending just under the deadline and an unguarded first sub-request after it."""

    @classmethod
    def setUpClass(cls):
        page_requests('templates')      # skips without node
        cls.plan = Path(tempfile.mkdtemp(prefix='d61b-plan-')) / 'plan'
        cls.plan.write_text('none')
        PlantedMatcher.plan_file = cls.plan
        with mock.patch.object(match_worker, 'IsolatedMatcher', PlantedMatcher):
            cls.client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=server.HOSTED_MATCH_TIME_LIMIT))
        wait_ready(cls.client)
        cls.matcher = next(d.matcher for d in cls.client.httpd.registry.datasets if getattr(d, 'matcher', None))

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'client'):
            cls.client.close()
        shutil.rmtree(cls.plan.parent, ignore_errors=True)

    def graph(self):
        case = next(c for c in page_requests('templates')['cases'] if c['name'] == 'graph, stated findings')
        return {**page_body(case), 'partial': True}

    def call(self, plan):
        self.plan.write_text(plan)
        started = time.perf_counter()
        status, answer, _ = self.client.call('/api/trajectory-store/match', body=self.graph())
        return status, answer, time.perf_counter() - started

    def test_the_planted_worker_is_in_use_and_unplanted_graph_completes(self):
        self.assertIsInstance(self.matcher, PlantedMatcher)
        status, answer, elapsed = self.call('none')
        self.assertEqual(status, 200, str(answer)[:300])
        self.assertIsNone(answer.get('partial_stopped'))

    def test_both_plants_end_by_the_deadline_with_the_worker_alive(self):
        from patterns import store_partial
        self.call('none')           # warm
        kills = self.matcher.kills
        for plan in ('a', 'b'):
            with self.subTest(plan=plan):
                status, answer, elapsed = self.call(plan)
                self.assertEqual(status, 200, (plan, str(answer)[:300]))              # not 503 MATCH_TIME_LIMIT
                self.assertNotEqual(answer.get('error'), 'MATCH_TIME_LIMIT')
                self.assertEqual(answer.get('partial_stopped'), 'DEADLINE', plan)
                self.assertGreater(elapsed, store_partial.DEADLINE_S, f'{plan}: the plant really overshot the deadline')
                self.assertLess(elapsed, server.HOSTED_MATCH_TIME_LIMIT, plan)
                self.assertEqual(self.matcher.kills, kills, f'{plan}: the worker was killed')


class HostedMimicBoundTests(unittest.TestCase):
    """The phase 2 security review's M3: one crafted MIMIC demo request held the store, in-process and under its lock,
    for 73.7 s. Hosted, its matches now run in child processes killed at the time limit, at a lower search budget,
    and the request's shape is capped (steps, relations, relaxations, cost budget)."""

    @classmethod
    def setUpClass(cls):
        cls.env = mock.patch.dict(os.environ, {'no_proxy': '127.0.0.1,localhost', 'NO_PROXY': '127.0.0.1,localhost'})
        cls.env.start()
        cls.tmp = tempfile.TemporaryDirectory()
        tmp = Path(cls.tmp.name)
        demo = msi.stream_build(FIXTURE, 'mimic-iv-demo-2.2', tmp / 'demo')
        with es.open_store(demo) as store:
            ids = {pid for pid, in store.query('SELECT patient_id FROM patients')}
        cls.pin = (len(ids), store_query.subjects_digest(ids))
        (tmp / 'datasets.json').write_text(json.dumps({'datasets': [registry(demo.parent)['datasets'][-1]]}))
        cls.realm = Realm()
        cls.keys = KeyServer(cls.realm)
        verifier = access.OidcVerifier(ISSUER, cls.keys.uri, AUDIENCE, client_id='ptm-mockups')
        cls.client = Client(server.serve('127.0.0.1', 0, demo_pin=cls.pin, datasets_file=tmp / 'datasets.json',
                                         verifier=verifier, hosted=True, match_time_limit=2.0))
        wait_ready(cls.client)
        cls.token = cls.realm.token(realm_access={'roles': ['approved']})
        cls.dataset = cls.client.httpd.registry.get('mimic-iv-demo')
        cls.demo = demo

    @classmethod
    def tearDownClass(cls):
        cls.client.close()
        cls.keys.close()
        cls.tmp.cleanup()
        cls.env.stop()

    def match(self, body):
        return self.client.call('/api/datasets/mimic-iv-demo/match', self.token, body)[:2]

    def test_matches_run_in_the_child_with_the_in_process_answers(self):
        self.assertIsInstance(self.dataset.matcher, server.match_worker.IsolatedStoreQuery)
        local = store_query.StoreService(self.demo, pin=self.pin)
        strip = lambda b: {k: v for k, v in b.items() if k != 'timing'}  # noqa: E731
        with mock.patch.object(self.dataset.service, 'match', side_effect=AssertionError('matched in-process')):
            status, body = self.match(mimic_query())
        self.assertEqual(status, 200, body)
        self.assertEqual(strip(body), strip(local.match(mimic_query())))

    def test_a_match_past_the_time_limit_is_killed_and_the_next_is_answered(self):
        matcher = self.dataset.matcher
        kills = matcher.kills
        with mock.patch.object(matcher, 'time_limit', 0.0005):  # every match is now too slow
            self.assertEqual(self.match(mimic_query()), (503, {'error': 'MATCH_TIME_LIMIT'}))
        self.assertEqual(matcher.kills, kills + 1)
        deadline = time.time() + 60
        while matcher.state() != 'ready' and time.time() < deadline:  # the spare has taken over; its own spare builds
            time.sleep(0.1)
        self.assertEqual(self.match(mimic_query())[0], 200)

    def test_hosted_caps_on_the_request_shape(self):
        def steps(n, **extra):
            return [{'id': 'ABCDEF'[i], 'concept': mimic_query()['steps'][1]['concept'], 'occurrence': 'any', **extra}
                    for i in range(n)]
        if server.HOSTED_STORE_MAX_STEPS < len(store_query.STEP_IDS):
            self.assertEqual(self.match(mimic_query(steps=steps(server.HOSTED_STORE_MAX_STEPS + 1))),
                             (400, {'error': 'TOO_MANY_STEPS'}))
        relation = mimic_query()['relations'][0]
        self.assertEqual(self.match(mimic_query(relations=[relation] * (server.HOSTED_STORE_MAX_RELATIONS + 1))),
                         (400, {'error': 'TOO_MANY_RELATIONS'}))
        widened = {'widen_concept': {'concept': 'x', 'cost': '0.25'}}
        n = server.HOSTED_STORE_MAX_RELAXATIONS + 1
        many = mimic_query(steps=steps(min(n, 6), **widened),
                           relations=[{**relation, 'from': 'A', 'to': 'B', 'extend_max': {'max': {'amount': 2, 'unit': 'day'},
                                                                                            'cost': '0.25'}}] * max(0, n - 6))
        self.assertEqual(self.match(many), (400, {'error': 'TOO_MANY_RELAXATIONS'}))
        self.assertEqual(self.match(mimic_query(budget='1.5')), (400, {'error': 'RELAXATION_BUDGET_ABOVE_HOSTED_MAX'}))
        self.assertEqual(self.match(mimic_query(budget='1'))[0], 200)
        self.assertEqual(self.match({'steps': 'not a list'}), (400, {'error': 'REQUEST_FIELDS'}))  # the store's own check

    def test_the_child_runs_at_the_hosted_search_budget(self):
        self.assertEqual(self.dataset.service.search_budget, server.HOSTED_STORE_SEARCH_BUDGET)
        self.assertEqual(json.loads(self.dataset.matcher.config)['search_budget'], server.HOSTED_STORE_SEARCH_BUDGET)


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class HostedWorkerFloodTests(unittest.TestCase):
    """The final check's medium-low: a client sending costly matches back to back kept the worker's queue full, and
    legitimate matches waited 12 to 16 s. Now a spare worker takes over at once after a kill (the rebuild is off the
    request path), a match waits at most GATE_WAIT for the worker (then 503 BUSY), and each kill is logged."""

    def test_the_reviewers_flood_scaled_down_keeps_legitimate_matches_bounded(self):
        from test_store_trajectory import requests
        out = io.StringIO()
        gate_wait = mock.patch.object(server, 'GATE_WAIT', 1.0)
        gate_wait.start()
        self.addCleanup(gate_wait.stop)
        with mock.patch.object(sys, 'stdout', out):
            client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=0.5, log_format='json'))
        try:
            wait_ready(client)
            pids = sorted(p['patient_id'] for p in json.loads(store_trajectory.COHORT.read_text())['patients'])
            light = list(requests(pids).values())[0]
            heavy = costly_request({pid: {'start': 0, 'end': 3653 * 10 * 1440} for pid in pids})
            stop = time.time() + 4
            attack, user = [], []

            def attacker():  # faster than the time limit: four costly matches a second
                while time.time() < stop:
                    threading.Thread(target=lambda: attack.append(
                        client.call('/api/trajectory-store/match', body=heavy)[:2])).start()
                    time.sleep(0.25)

            def legitimate():
                while time.time() < stop:
                    started = time.perf_counter()
                    status, body, _ = client.call('/api/trajectory-store/match', body=light)
                    user.append((status, body.get('error'), round(time.perf_counter() - started, 2)))
                    time.sleep(0.3)
            with mock.patch.object(sys, 'stdout', out):
                threads = [threading.Thread(target=attacker), threading.Thread(target=legitimate)]
                for t in threads:
                    t.start()
                for t in threads:
                    t.join(30)
                time.sleep(3)  # the attacker's last requests finish
            self.assertTrue(user and attack)
            # Every legitimate match is answered or refused BUSY within GATE_WAIT plus one time limit (and a margin).
            self.assertLess(max(seconds for _, _, seconds in user), 1.0 + 0.5 + 1.0, user)
            self.assertTrue(all(status == 200 or (status, error) == (503, 'BUSY') for status, error, _ in user), user)
            self.assertGreater(sum(1 for status, _, _ in user if status == 200), 0, user)
            self.assertTrue(all(code in (503,) for code, _ in attack), attack)
            kills = [json.loads(line) for line in out.getvalue().splitlines() if '"match_killed"' in line]
            self.assertGreater(len(kills), 0)
            self.assertEqual(set(kills[0]), {'ts', 'event', 'reason'})  # no body, no address
            # After the flood, once a worker is built again (off any request's path; a few seconds on a slow
            # machine), a legitimate match is answered quickly.
            deadline = time.time() + 15
            while client.call('/api/ready')[0] != 200 and time.time() < deadline:
                time.sleep(0.2)
            started = time.perf_counter()
            self.assertEqual(client.call('/api/trajectory-store/match', body=light)[0], 200)
            self.assertLess(time.perf_counter() - started, 1.0)
        finally:
            client.close()

    def test_one_client_within_the_front_doors_bounds_cannot_starve_others(self):
        # Traefik now lets one client have one match in flight and about one per 3 s (ingress-match.yaml). Scaled down
        # in the time limit only (0.5 s; still one costly match per 3 s, one at a time, as the spare worker's rebuild
        # takes about a second whatever the limit), every legitimate match is answered, after waiting at most for the
        # one costly match ahead of it.
        client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=0.5))
        try:
            wait_ready(client)
            self.one_client_flood(client)
        finally:
            client.close()

    def test_one_client_cannot_starve_others_however_slow_the_build(self):
        # D50c: E0d's build takes about 6 s, and with every spare worker rebuilding the store the test above answered 6
        # of 14 legitimate matches. Here the server's build, and any build a worker would run (SLOW_BUILD), take 6 s
        # more; the workers open the server's snapshot, so a spare's replacement never pays it, and the bar is the same.
        real_build = store_served.build

        def slow_build(*args, **kwargs):
            time.sleep(6)
            return real_build(*args, **kwargs)
        command = match_worker.IsolatedMatcher._command
        with mock.patch.object(store_served, 'build', slow_build), \
                mock.patch.object(match_worker.IsolatedMatcher, '_command',
                                  lambda matcher, scratch: trapped(command(matcher, scratch), 'slow')):
            started = time.perf_counter()
            client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=0.5))
            try:
                wait_ready(client)
                self.assertGreater(time.perf_counter() - started, 6, "the server's own build did take 6 s more")
                self.one_client_flood(client)
            finally:
                client.close()

    def one_client_flood(self, client):
        """One costly match per 3 s, one at a time, for 7 s, beside a legitimate match every 0.3 s; the bars."""
        from test_store_trajectory import requests
        pids = sorted(p['patient_id'] for p in json.loads(store_trajectory.COHORT.read_text())['patients'])
        light = list(requests(pids).values())[0]
        heavy = costly_request({pid: {'start': 0, 'end': 3653 * 10 * 1440} for pid in pids})
        stop = time.time() + 7
        attack, user = [], []

        def attacker():
            while time.time() < stop:
                started = time.time()
                attack.append(client.call('/api/trajectory-store/match', body=heavy)[0])
                time.sleep(max(0, 3 - (time.time() - started)))

        def legitimate():
            while time.time() < stop:
                started = time.perf_counter()
                status = client.call('/api/trajectory-store/match', body=light)[0]
                user.append((status, round(time.perf_counter() - started, 2)))
                time.sleep(0.3)
        threads = [threading.Thread(target=attacker), threading.Thread(target=legitimate)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(30)
        self.assertTrue(attack and all(code == 503 for code in attack), attack)
        # Each legitimate match is answered after at most the one costly match ahead of it, or, on a machine too
        # slow to rebuild the spare between two costly matches, refused at once (BUSY): never left waiting.
        self.assertTrue(all(status in (200, 503) for status, _ in user), user)
        self.assertGreaterEqual(sum(1 for status, _ in user if status == 200), 0.8 * len(user), user)
        self.assertLess(max(seconds for _, seconds in user), 0.5 + 1.0, user)

    def test_a_worker_that_answers_internal_is_killed_and_never_reused(self):
        # D52b's review: a child that answered `internal` (a MemoryError, say) was reused, and stayed broken until a
        # time limit. Now it is killed like a timed-out one, the kill is logged, and the request is a plain 500.
        import match_worker
        from test_store_trajectory import requests
        events = []
        out = io.StringIO()
        with mock.patch.object(sys, 'stdout', out):
            client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=5, log_format='json'))
        try:
            wait_ready(client)
            matcher = client.httpd.registry.first('synthetic-trajectory').matcher
            matcher.on_event = lambda event, **fields: events.append((event, fields))
            pids = sorted(p['patient_id'] for p in json.loads(store_trajectory.COHORT.read_text())['patients'])
            light = list(requests(pids).values())[0]
            child = matcher._active
            real_read = match_worker._Child.read
            with mock.patch.object(match_worker._Child, 'read',
                                   lambda self, timeout: (real_read(self, timeout), {'internal': True})[1]):
                status, body, _ = client.call('/api/trajectory-store/match', body=light)
            self.assertEqual((status, body), (500, {'error': 'INTERNAL_ERROR'}))
            self.assertIsNotNone(child.process.poll(), 'the worker that answered internal is killed')
            self.assertIsNot(matcher._active, child, 'and never reused')
            self.assertEqual(events[0], ('match_killed', {'reason': 'MATCH_WORKER_INTERNAL'}))
            self.assertEqual(matcher.kills, 1)
            deadline = time.time() + 15
            while client.call('/api/ready')[0] != 200 and time.time() < deadline:
                time.sleep(0.2)
            self.assertEqual(client.call('/api/trajectory-store/match', body=light)[0], 200)  # the spare answers
        finally:
            client.close()

    def test_a_failure_after_the_write_kills_the_worker_and_is_named(self):
        import match_worker
        served = store_trajectory.TrajectoryStore(store_trajectory.COHORT).start()  # the server's store (D50c)
        self.addCleanup(served.close)
        matcher = match_worker.IsolatedMatcher(served, time_limit=5).start()
        # The children start once the server's build is done, which may be longer than a match's 3 s wait for the
        # child, so wait for readiness first, as the server's /api/ready does.
        deadline = time.time() + 120
        while matcher.state() != 'ready' and time.time() < deadline:
            time.sleep(0.2)
        try:
            pids = sorted(p['patient_id'] for p in json.loads(store_trajectory.COHORT.read_text())['patients'])
            from test_store_trajectory import requests
            light = list(requests(pids).values())[0]
            self.assertIn('results', matcher.match(light))
            for failure in (EOFError('closed'), ValueError('garbage')):
                child = matcher._active
                with mock.patch.object(match_worker._Child, 'read', side_effect=failure):
                    with self.assertRaises(store_trajectory.Unavailable) as caught:
                        matcher.match(light)
                self.assertEqual(str(caught.exception), 'MATCH_WORKER_FAILED')  # a crash is not a time limit
                self.assertIsNotNone(child.process.poll(), 'the worker is killed, never reused')
                deadline = time.time() + 10
                while matcher._spare is None and time.time() < deadline:
                    time.sleep(0.1)
                self.assertIn('results', matcher.match(light))
            self.assertEqual(matcher.kills, 2)
        finally:
            matcher.close()

    def test_the_worker_confines_duckdbs_threads(self):
        # DuckDB 2.0 starts 4 async threads per CPU it sees; the worker opens every database with one worker thread and
        # one async thread, so its address space (and RLIMIT_AS) does not depend on the host's CPUs. In a subprocess,
        # as the worker does it, so this test process's duckdb is left alone.
        import subprocess
        code = ('import sys; sys.path.insert(0, sys.argv[1]); import match_worker; match_worker.confine_duckdb(); '
                'import duckdb; db = duckdb.connect(":memory:", config={"preserve_insertion_order": False}); '
                'print(db.execute("select current_setting(\'threads\'), current_setting(\'async_threads\')").fetchall())')
        out = subprocess.run([sys.executable, '-I', '-c', code, str(HERE)], capture_output=True, text=True, timeout=60)
        self.assertEqual(out.stdout.strip(), '[(1, 1)]', out.stderr[-500:])

    def test_the_time_limit_must_be_finite_and_bounded_when_hosted(self):
        for bad in (float('inf'), float('nan'), 0, -1, 31, True):
            with self.assertRaises(ValueError, msg=bad):
                server.match_time_limit_from(bad, hosted=True)
        for raw in ('inf', '0', '', 'abc', '45'):
            with mock.patch.dict(os.environ, {'PTM_MATCH_TIME_LIMIT': raw}):
                if raw == '':
                    self.assertEqual(server.match_time_limit_from(None, hosted=True), server.HOSTED_MATCH_TIME_LIMIT)
                else:
                    with self.assertRaises(ValueError, msg=raw):
                        server.match_time_limit_from(None, hosted=True)
        self.assertEqual(server.match_time_limit_from(None, hosted=False), 0)  # locally: in-process, as before
        self.assertEqual(server.match_time_limit_from(0, hosted=False), 0)
        self.assertEqual(server.match_time_limit_from(30, hosted=True), 30)
        with self.assertRaises(ValueError):
            server.serve('127.0.0.1', 0, trajectory_store=False, hosted=True, match_time_limit=float('inf'))


@unittest.skipUnless(store_trajectory.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class WorkerOpensTheServersSnapshotTests(unittest.TestCase):
    """D50c: a synthetic-store worker opens the snapshot the server has built and checked, pinned to its snapshot id,
    through TrajectoryStore's own checks, and builds nothing; the snapshot stays the server's."""

    @classmethod
    def setUpClass(cls):
        from test_store_trajectory import requests
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.served = store_trajectory.TrajectoryStore(store_trajectory.COHORT, cls.root / 'server').start()
        assert cls.served.status()['available'], cls.served.status()
        cls.snapshot, cls.snapshot_id = cls.served._store.path, cls.served._store.snapshot_id
        cohort = json.loads(store_trajectory.COHORT.read_text())
        cls.pids = sorted(p['patient_id'] for p in cohort['patients'])
        cls.page_like = requests(cls.pids)
        # D52: an indexed request (the narrowing and its pre-filled ranges), as test_index_anchor sends it.
        query = {'profile': 'trajectory-graph-1.0', 'scope': 'any', 'steps': [
                     {'id': 'A', 'concept': 'seizure', 'occurrence': 'any'},
                     {'id': '@index_start', 'concept': 'seizure', 'occurrence': 'first'}],
                 'relations': [{'id': 'index:scope-start:A', 'kind': 'after', 'from': '@index_start', 'to': 'A', 'min': 0},
                               {'id': 'index:followed', 'kind': 'after', 'from': '@index_start', 'to': 'END', 'min': 1440}],
                 'relaxations': [], 'budget': '0', 'search_budget': 40000}
        cls.page_like['indexed'] = {'query': query, 'windows': {pid: {'start': 0, 'end': 10 ** 7} for pid in cls.pids},
                                    'index': {'rule': 'index_anchor_v1', 'start': {'step': '@index_start', 'offset': 0},
                                              'end': {'step': '@index_start', 'offset': 1440}}}

    @classmethod
    def tearDownClass(cls):
        cls.served.close()
        cls.tmp.cleanup()

    def matcher(self, mode=None, record=''):
        matcher = match_worker.IsolatedMatcher(self.served, self.root / 'workers', time_limit=30)
        if mode:
            command = matcher._command
            matcher._command = lambda scratch: trapped(command(scratch), mode, record)
        self.addCleanup(matcher.close)
        return matcher

    def ready(self, matcher):
        matcher.start()
        deadline = time.time() + 120
        while matcher.state() != 'ready' and time.time() < deadline:
            time.sleep(0.1)
        self.assertEqual(matcher.state(), 'ready', matcher._last_error)
        return matcher

    def refusal(self, matcher):
        with self.assertRaises(store_trajectory.Unavailable) as caught:
            matcher._launch()
        self.assertEqual(str(caught.exception), 'MATCH_WORKER_FAILED')
        return matcher._last_error

    def test_a_worker_opens_the_servers_snapshot_builds_nothing_and_answers_as_the_server(self):
        record = self.root / 'modules'
        record.mkdir(exist_ok=True)
        matcher = self.ready(self.matcher('refuse', record))  # any build in a worker would fail its start
        children = [matcher._active, matcher._spare]
        for child in children:  # nothing was written in a worker's own directory but its start's log
            self.assertEqual(sorted(p.name for p in child.scratch.rglob('*') if p.is_file()), ['start.stderr'])
        # The page's requests (and an indexed one) get the in-process store's answers, field for field.
        strip = lambda body: {k: v for k, v in body.items() if k != 'elapsed_ms'}  # noqa: E731
        for name, request in self.page_like.items():
            self.assertEqual(strip(matcher.match(request)), strip(self.served.match(request)), name)
        # and its refusals: the server's own (a request's shape) and the store's.
        for bad in ({'query': {}, 'windows': {'nobody': None}}, {**self.page_like['plain'], 'extra': 1},
                    {**self.page_like['plain'], 'query': {**self.page_like['plain']['query'], 'scope': 'nowhere'}}):
            with self.assertRaises(store_trajectory.RequestError) as direct:
                self.served.match(bad)
            with self.assertRaises(store_trajectory.RequestError) as through:
                matcher.match(bad)
            self.assertEqual((type(through.exception), str(through.exception)),
                             (type(direct.exception), str(direct.exception)))
        for child in children:  # stdin closed: each worker exits by itself and records what it loaded
            child.process.stdin.close()
            child.process.wait(30)
        loaded = [set(json.loads(p.read_text())) for p in record.iterdir()]
        self.assertEqual(len(loaded), 2)
        for modules in loaded:
            self.assertIn('store_served', modules)  # its rule labels are read; its build is never run
            self.assertFalse(modules & {'patterns.mention_time2', 'patterns.synthetic_mentions2'}, 'no normaliser (E0d)')

    def test_a_pin_mismatch_a_tampered_snapshot_or_another_cohort_is_refused(self):
        matcher = self.matcher()
        with mock.patch.object(matcher, '_snapshot', return_value=(self.snapshot, '0' * 64)):
            self.assertEqual(self.refusal(matcher), 'SNAPSHOT_ID_NOT_EXPECTED')
        copies = self.root / 'copies'

        def copy(name, edit):
            target = copies / name / self.snapshot_id
            shutil.copytree(self.snapshot, target)
            for path in target.rglob('*'):
                if path.is_file():
                    path.chmod(0o644)
            edit(target)
            return target

        def flip(target):  # one byte of one Parquet file
            path = sorted(target.rglob('*.parquet'))[0]
            data = bytearray(path.read_bytes())
            data[len(data) // 2] ^= 0xFF
            path.write_bytes(bytes(data))

        def relabel(target):  # the manifest's label naming the link rule (outside the snapshot id)
            manifest = json.loads((target / 'manifest.json').read_text())
            manifest['labels'][store_served.LABEL] = 'another_rule'
            (target / 'manifest.json').write_text(json.dumps(manifest))
        with mock.patch.object(matcher, '_snapshot', return_value=(copy('flipped', flip), self.snapshot_id)):
            self.assertEqual(self.refusal(matcher), 'SNAPSHOT_FILE_MISMATCH')
        with mock.patch.object(matcher, '_snapshot', return_value=(copy('relabelled', relabel), self.snapshot_id)):
            self.assertEqual(self.refusal(matcher), 'STORE_LINK_MISMATCH')  # TrajectoryStore's own check, in the worker
        # The worker checks the snapshot holds exactly the cohort the server serves (its own content check).
        fewer = self.root / 'fewer.json'
        cohort = json.loads(store_trajectory.COHORT.read_text())
        fewer.write_text(json.dumps({**cohort, 'patients': cohort['patients'][:-1]}))
        with mock.patch.object(self.served, 'cohort_path', fewer):
            self.assertEqual(self.refusal(matcher), 'STORE_NOT_THE_SERVED_COHORT')
        # A server whose own store failed hands nothing over: its code is the reason.
        failed = store_trajectory.TrajectoryStore(self.root / 'missing.json', self.root / 'failed').start()
        self.addCleanup(failed.close)
        self.assertEqual(self.refusal(match_worker.IsolatedMatcher(failed, self.root / 'workers')), 'NO_SYNTHETIC_COHORT')

    def test_the_servers_snapshot_is_read_only_and_survives_its_workers(self):
        matcher = self.ready(self.matcher())
        for path in self.snapshot.rglob('*'):
            if path.is_file():
                self.assertEqual(stat.S_IMODE(path.stat().st_mode) & 0o222, 0, path)
        light = self.page_like['plain']
        child = matcher._active
        with mock.patch.object(matcher, 'time_limit', 0.0005):  # killed at the time limit
            with self.assertRaises(store_trajectory.Unavailable):
                matcher.match(light)
        self.assertIsNotNone(child.process.poll())
        self.assertFalse(child.scratch.exists(), "the worker's own directory is removed")
        es.open_store(self.snapshot, expected_snapshot_id=self.snapshot_id).close()  # every file as the manifest says
        self.assertIn('results', matcher.match(light))  # the spare, on the same snapshot
        matcher.close()
        es.open_store(self.snapshot, expected_snapshot_id=self.snapshot_id).close()
        self.assertIn('results', self.served.match(light))

    def test_a_removed_snapshot_fails_closed(self):
        # The server's store removes its snapshot when it closes. The server closes its workers first, but if the
        # snapshot goes while a worker runs, no answer is given from it and no new worker starts.
        served = store_trajectory.TrajectoryStore(store_trajectory.COHORT, self.root / 'removed').start()
        self.addCleanup(served.close)
        matcher = match_worker.IsolatedMatcher(served, self.root / 'workers', time_limit=30)
        self.addCleanup(matcher.close)
        self.ready(matcher)
        light = self.page_like['plain']
        self.assertIn('results', matcher.match(light))
        snapshot = served._store.path
        served.close()
        self.assertFalse(snapshot.exists())
        with self.assertRaises(RuntimeError) as caught:
            matcher.match(light)
        self.assertEqual(str(caught.exception), 'INTERNAL_ERROR')  # the worker answered `internal` and was killed
        self.assertEqual(self.refusal(matcher), 'STORE_CLOSED')

    # The security review's lows (D50c), each fixed.

    def events(self, matcher):
        events = []
        matcher.on_event = lambda event, **fields: events.append((event, fields))
        return events

    def test_a_killed_workers_temporary_files_go_with_it(self):
        # L1: the store's DuckDB spill directory was made in the system temp, and a SIGKILL skips the store's close,
        # so every kill left one behind (/tmp in the pod is a 512 MiB emptyDir). It now lives in the worker's scratch.
        matcher = self.ready(self.matcher())
        child = matcher._active
        spill = list(child.scratch.glob('execution-store-spill-*'))
        self.assertEqual(len(spill), 1, list(child.scratch.iterdir()))
        with mock.patch.object(matcher, 'time_limit', 0.0005):
            with self.assertRaises(store_trajectory.Unavailable):
                matcher.match(self.page_like['plain'])
        self.assertIsNotNone(child.process.poll())
        self.assertFalse(spill[0].exists())

    def test_a_failed_spawn_is_named_and_the_next_refill_tries_again(self):
        # L2: an OSError while spawning (fork, file descriptors, disk) killed the spare's thread with `_building` left
        # set, so no spare was ever started again.
        matcher = self.ready(self.matcher())
        events = self.events(matcher)
        matcher._take_spare().kill()
        real, calls = match_worker.subprocess.Popen, []

        def popen(*args, **kwargs):
            calls.append(1)
            if len(calls) == 1:
                raise OSError(11, 'Resource temporarily unavailable')
            return real(*args, **kwargs)
        with mock.patch.object(match_worker.subprocess, 'Popen', popen):
            matcher._refill()
            deadline = time.time() + 30
            while matcher._building and time.time() < deadline:
                time.sleep(0.05)
            self.assertFalse(matcher._building)
            self.assertIsNone(matcher._spare)
            self.assertEqual(events, [('match_worker_start_failed', {'reason': 'WORKER_SPAWN_FAILED'})])
            matcher._refill()
            deadline = time.time() + 30
            while matcher._spare is None and time.time() < deadline:
                time.sleep(0.05)
        self.assertIsNotNone(matcher._spare)
        self.assertEqual(len(calls), 2)

    def test_a_snapshot_that_cannot_be_made_read_only_is_logged_once_and_still_served(self):
        # L3: a store root that refuses chmod made every start fail, for a hardening that is not a boundary.
        matcher = self.matcher()
        events = self.events(matcher)
        with mock.patch.object(Path, 'chmod', side_effect=OSError(1, 'Operation not permitted')):
            self.ready(matcher)
        self.assertEqual(events, [('match_worker_snapshot_not_read_only', {'reason': 'SNAPSHOT_CHMOD_FAILED'})])
        self.assertIn('results', matcher.match(self.page_like['plain']))

    def test_a_start_failing_while_closing_is_not_logged(self):
        # The review's I2: a start racing the server's close may fail on the removed snapshot; that is not an event.
        failed = store_trajectory.TrajectoryStore(self.root / 'missing.json', self.root / 'closing').start()
        self.addCleanup(failed.close)
        matcher = match_worker.IsolatedMatcher(failed, self.root / 'workers')
        events = self.events(matcher)
        self.assertEqual(self.refusal(matcher), 'NO_SYNTHETIC_COHORT')
        self.assertEqual(len(events), 1)
        matcher.close()
        self.assertEqual(self.refusal(matcher), 'NO_SYNTHETIC_COHORT')
        self.assertEqual(len(events), 1)

    def test_the_server_closes_its_workers_before_its_store(self):
        client = Client(server.serve('127.0.0.1', 0, hosted=True, match_time_limit=1.0))
        wait_ready(client)
        dataset = client.httpd.registry.first('synthetic-trajectory')
        children, order = [dataset.matcher._active, dataset.matcher._spare], []
        snapshot = dataset.service._store.path
        for name, target in (('workers', dataset.matcher), ('store', dataset.service)):
            close = target.close
            target.close = lambda name=name, close=close: (order.append((name, [c.alive() for c in children],
                                                                         snapshot.exists())), close())
        client.close()
        self.assertEqual(order, [('workers', [True, True], True), ('store', [False, False], True)])
        self.assertFalse(snapshot.exists())


class ImageContentsTests(unittest.TestCase):
    """The hosted image copies every local module the server and the match worker import (E0d rule 8 found index_hull.py
    and index_simplify.py missing from the image since D52d: every anchored request failed inside the worker)."""

    def test_every_local_module_the_server_imports_is_in_the_image(self):
        import ast
        import fnmatch
        import re
        here = Path(__file__).resolve().parent
        root = here.parents[1]
        local = {p.stem for p in here.glob('*.py')}

        def imports(module):
            out = set()
            for node in ast.walk(ast.parse((here / f'{module}.py').read_text(encoding='utf-8'))):
                if isinstance(node, ast.Import):
                    out |= {a.name.split('.')[0] for a in node.names}
                elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
                    out.add(node.module.split('.')[0])
            return out & local
        seen, todo = set(), ['server', 'match_worker', 'workspace_server']
        while todo:
            module = todo.pop()
            if module not in seen:
                seen.add(module)
                todo += sorted(imports(module) - seen)
        self.assertIn('index_hull', seen)
        copied = {path[len('demos/mockups/'):] for path in self.copied_sources() if re.fullmatch(r'demos/mockups/[\w*]+\.py', path)}
        allowed = {line[len('!demos/mockups/'):] for line in
                   (root / 'deploy/ids3/mockups.Dockerfile.dockerignore').read_text(encoding='utf-8').splitlines()
                   if line.startswith('!demos/mockups/') and line.endswith('.py')}
        for module in sorted(seen):
            name = f'{module}.py'
            self.assertTrue(any(fnmatch.fnmatch(name, pat) for pat in copied), f'{name} is not copied into the image')
            self.assertTrue(any(fnmatch.fnmatch(name, pat) for pat in allowed), f'{name} is not in the image allow-list')

    @staticmethod
    def instructions():
        """The final stage's instructions of deploy/ids3/mockups.Dockerfile, continuations joined, comments dropped."""
        root = Path(__file__).resolve().parents[2]
        text = (root / 'deploy/ids3/mockups.Dockerfile').read_text(encoding='utf-8')
        lines = [line for line in text.splitlines() if not line.lstrip().startswith('#')]
        joined = '\n'.join(lines).replace('\\\n', ' ')
        stages = [[]]
        for line in joined.splitlines():
            if line.split()[:1] == ['FROM']:
                stages.append([])
            if line.strip():
                stages[-1].append(line.strip())
        return stages[-1]

    @classmethod
    def copied_sources(cls):
        """The source paths of the final stage's COPY instructions (W8, C4): read from COPY only, never from a comment
        or the CMD, and never from a `--from=` stage."""
        out = []
        for line in cls.instructions():
            words = line.split()
            if words[0] != 'COPY' or any(w.startswith('--from=') for w in words):
                continue
            out += [w for w in words[1:-1] if not w.startswith('--')]
        return out

    def test_the_image_runs_workspace_server(self):
        """W8: the image's entry point is workspace_server.py (server.py, unchanged, plus the concept-search routes)."""
        import json
        cmd = [line for line in self.instructions() if line.startswith('CMD')]
        self.assertEqual(len(cmd), 1)
        self.assertEqual(json.loads(cmd[0][len('CMD'):].strip())[:2], ['python', 'demos/mockups/workspace_server.py'])

    def test_the_generator_is_copied_into_the_final_stage(self):
        """W8 (C23): concept_search.counts_allowed compares the cohort with the committed generator's output, so the
        final stage holds the generator."""
        self.assertIn('demos/mockups/synthetic/generate.py', self.copied_sources())


if __name__ == '__main__':
    unittest.main()
