"""`schemas/mockup-server.openapi.json` against the mockup server (roadmap W3): the file describes exactly the routes `server.py`
serves, gives each POST route its own body, and lists the statuses the server answers with.

- Static: the (method, path) pairs of the server (`GET_ROUTES`, `POST_ROUTES`, `DATASET_ROUTE`'s alternatives, and the path
  literals compared with `path` in `do_GET` and `do_POST`, read from the AST of `server.py`) equal the operations of the file.
- Live: a local server and a `hosted=True` one on 127.0.0.1. Every documented operation answers (POST bodies `{}`) with a status its
  own document lists and a body its own schema accepts; an undocumented route is a 404, and so is the engine route hosted
  (`x-hosted: false`). A bad bearer token is the documented 401.
- Bodies: each POST operation's request schema accepts one known-good body for its route and rejects `{}`, and the routes' forms
  differ (the store-query body is not a served request).
- References: every `$ref` resolves.

Synthetic data only. Run after `synthetic/generate.py`, with DuckDB and jsonschema installed.
"""
import ast
import json
from pathlib import Path
import re
import sys
import threading
import time
import unittest
from urllib.error import HTTPError
from urllib.parse import quote, unquote, urljoin
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
import server  # noqa: E402

try:
    import jsonschema
    import referencing
    from referencing.jsonschema import DRAFT202012
except ImportError:  # pragma: no cover
    jsonschema = None

OPENAPI = ROOT / 'schemas' / 'mockup-server.openapi.json'
SERVED = ROOT / 'schemas' / 'served-request.schema.json'
SERVER = HERE / 'server.py'
BASE = 'https://example.invalid/schemas/mockup-server.openapi.json'
METHODS = ('get', 'post')
EXAMPLE = ROOT / 'examples' / 'trajectory-graph'
SYNTHETIC_ID = 'synthetic-paediatric-rare'


def doc():
    return json.loads(OPENAPI.read_text())


def documented(spec):
    """{(METHOD, path)} of the operations of the file."""
    return {(m.upper(), p) for p, item in spec['paths'].items() for m in item if m in METHODS}


def dispatch_literals(tree):
    """{'GET': {paths}, 'POST': {paths}}: the `/api/` string literals that `do_GET` and `do_POST` compare with `path`."""
    literal = {'GET': set(), 'POST': set()}
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name in ('do_GET', 'do_POST')):
        for cmp in (n for n in ast.walk(fn) if isinstance(n, ast.Compare)):
            if isinstance(cmp.left, ast.Name) and cmp.left.id == 'path':
                literal[fn.name[3:]] |= {k.value for c in cmp.comparators for k in ast.walk(c)
                                         if isinstance(k, ast.Constant) and isinstance(k.value, str)
                                         and k.value.startswith('/api/')}
    return literal


def server_routes(source):
    """{(METHOD, path)} that the server's source routes: the route constants, the alternatives of `DATASET_ROUTE`, and the path
    literals that `do_GET` and `do_POST` compare with `path` (on the AST of `source`)."""
    tree = ast.parse(source)
    routes = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) \
                and node.targets[0].id in ('GET_ROUTES', 'POST_ROUTES'):
            method = 'GET' if node.targets[0].id == 'GET_ROUTES' else 'POST'
            routes |= {(method, c.value) for c in ast.walk(node.value) if isinstance(c, ast.Constant) and isinstance(c.value, str)}
    for method, paths in dispatch_literals(tree).items():
        routes |= {(method, p) for p in paths}
    dataset = re.search(r"DATASET_ROUTE\s*=\s*re\.compile\(r'/api/datasets/\(\[\^/\]\+\)/\(([a-z|]+)\)'\)", source)
    for operation in dataset.group(1).split('|'):
        routes.add(('POST' if operation == 'match' else 'GET', f'/api/datasets/{{id}}/{operation}'))
    return routes


class Refs:
    """Resolution of the file's `$ref`s, and validation against a schema or a response of the file."""

    def __init__(self, spec):
        self.spec = spec
        served = json.loads(SERVED.read_text())
        make = lambda contents: referencing.Resource.from_contents(contents, default_specification=DRAFT202012)  # noqa: E731
        self.registry = referencing.Registry().with_resources([
            (BASE, make(spec)), (urljoin(BASE, 'served-request.schema.json'), make(served)), (served['$id'], make(served))])

    @staticmethod
    def pointer(parts):
        return '#/' + '/'.join(quote(str(p).replace('~', '~0').replace('/', '~1'), safe='~') for p in parts)

    def validator(self, parts):
        return jsonschema.Draft202012Validator({'$ref': BASE + self.pointer(parts)}, registry=self.registry)

    def deref(self, node, parts):
        """A response object and its pointer, following a `$ref` to `#/components/...`."""
        while '$ref' in node:
            parts = [unquote(p).replace('~1', '/').replace('~0', '~') for p in node['$ref'][2:].split('/')]
            node = self.spec
            for p in parts:
                node = node[p]
        return node, parts

    def response_schema(self, path, method, status):
        _, parts = self.deref(self.spec['paths'][path][method]['responses'][status], ['paths', path, method, 'responses', status])
        return self.validator([*parts, 'content', 'application/json', 'schema'])

    def body_schema(self, path):
        return self.validator(['paths', path, 'post', 'requestBody', 'content', 'application/json', 'schema'])

    def all_refs(self):
        found = []

        def walk(node):
            if isinstance(node, dict):
                for k, v in node.items():
                    if k == '$ref' and isinstance(v, str):
                        found.append(v)
                    else:
                        walk(v)
            elif isinstance(node, list):
                for v in node:
                    walk(v)
        walk(self.spec)
        return found

    def resolves(self, ref):
        try:
            self.registry.resolver(BASE).lookup(ref)
            return True
        except Exception:  # noqa: BLE001 - any failure is "does not resolve"
            return False


SERVED_BODY = {'query': {'profile': 'trajectory-graph-1.0', 'scope': 'any', 'budget': '1', 'search_budget': 40000,
                         'steps': [{'id': 'A', 'concept': 'febrile_seizure', 'occurrence': 'first'},
                                   {'id': 'B', 'concept': 'sodium_channel_blocker', 'occurrence': 'first'}],
                         'relations': [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 525600}],
                         'relaxations': [{'id': 'node:A', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'seizure'}]},
               'conditions': None, 'windows': {'P1': {'start': 0, 'end': 5256000}, 'P2': None}}
STORE_BODY = {'window': 'all_stays', 'scope': 'any', 'budget': '1',
              'steps': [{'id': 'A', 'concept': 'https://example.org/trajectory/mimic-record-item/910001', 'occurrence': 'any',
                         'condition': {'unit': 'per min', 'lower': {'op': 'ge', 'value': '74'}},
                         'widen_value': {'condition': {'unit': 'per min', 'lower': {'op': 'ge', 'value': '70'}}, 'cost': '0.5'}},
                        {'id': 'B', 'concept': 'https://example.org/trajectory/mimic-record-item/2001', 'occurrence': 'any'}],
              'relations': [{'kind': 'after', 'from': 'A', 'to': 'B', 'min': {'amount': -1, 'unit': 'day'},
                             'max': {'amount': 1, 'unit': 'day'}}]}


def engine_body():
    return {'query': json.loads((EXAMPLE / 'query.json').read_text()),
            'patients': json.loads((EXAMPLE / 'patients.json').read_text())}


def call(url, method, path, body=None, headers=None):
    data = None if body is None else (body if isinstance(body, bytes) else json.dumps(body).encode())
    head = {'Content-Type': 'application/json'} if data is not None else {}
    head.update(headers or {})
    try:
        with urlopen(Request(url + path, data=data, method=method, headers=head), timeout=60) as response:
            return response.status, response.read()
    except HTTPError as error:
        return error.code, error.read()


def raw_post(url, path):
    """A POST with no Content-Length header (urllib always sends one)."""
    import http.client
    connection = http.client.HTTPConnection(url.split('//')[1], timeout=30)
    try:
        connection.putrequest('POST', path)
        connection.putheader('Content-Type', 'application/json')
        connection.endheaders()
        response = connection.getresponse()
        return response.status, response.read()
    finally:
        connection.close()


@unittest.skipUnless(jsonschema, 'needs jsonschema (requirements.lock.txt)')
class StaticTests(unittest.TestCase):
    def test_the_file_describes_the_14_operations_the_server_routes(self):
        spec = doc()
        self.assertEqual(spec['openapi'], '3.1.0')
        served = server_routes(SERVER.read_text())
        self.assertEqual(len(served), 14)
        self.assertEqual(documented(spec), served)

    def test_the_constants_and_the_dispatch_literals_agree(self):
        """A route added to `do_GET` or `do_POST` without the constants (or the reverse) is seen."""
        literal = dispatch_literals(ast.parse(SERVER.read_text()))
        self.assertEqual(literal['GET'], set(server.GET_ROUTES))
        self.assertEqual(literal['POST'], set(server.POST_ROUTES))

    def test_a_route_outside_the_file_is_seen(self):
        """The static reader finds a path literal added to `do_GET` (in a scratch source, never the server's)."""
        source = SERVER.read_text()
        planted = source.replace("        if path == '/api/health':",
                                 "        if path == '/api/extra':\n            return None\n        if path == '/api/health':", 1)
        self.assertNotEqual(planted, source)
        self.assertIn(('GET', '/api/extra'), server_routes(planted))
        self.assertNotEqual(documented(doc()), server_routes(planted))

    def test_every_post_operation_has_its_own_body(self):
        spec = doc()
        posts = sorted(p for p, item in spec['paths'].items() if 'post' in item)
        self.assertEqual(len(posts), 4)
        bodies = {json.dumps(spec['paths'][p]['post']['requestBody'], sort_keys=True) for p in posts}
        self.assertEqual(len(bodies), 4)
        self.assertIs(spec['paths']['/api/trajectory-graph/match']['post']['x-hosted'], False)

    def test_the_statuses_cover_what_the_server_can_return(self):
        spec = doc()
        listed = lambda path, method: set(spec['paths'][path][method]['responses'])  # noqa: E731
        for (method, path) in documented(spec):
            self.assertIn('200', listed(path, method.lower()), (method, path))
        for path in ('/api/datasets', '/api/store/status', '/api/store/catalogue', '/api/trajectory-store/status',
                     '/api/datasets/{id}/status', '/api/datasets/{id}/catalogue'):
            self.assertLessEqual({'401', '503'}, listed(path, 'get'), path)
        for path in ('/api/store/match', '/api/trajectory-store/match', '/api/datasets/{id}/match'):
            self.assertLessEqual({'400', '401', '411', '413', '415', '503'}, listed(path, 'post'), path)
        self.assertLessEqual({'400', '404', '411', '413', '415'}, listed('/api/trajectory-graph/match', 'post'))
        self.assertNotIn('401', listed('/api/trajectory-graph/match', 'post'))   # no caller on the engine route
        responses = spec['components']['responses']
        for code in ('LOGIN_REQUIRED', 'TOKEN_INVALID', 'AUTH_NOT_CONFIGURED'):
            self.assertIn(code, json.dumps(responses['401']))
        for code in ('BUSY', 'STORE_BUILDING', 'MATCH_TIME_LIMIT', 'STORE_NOT_CONFIGURED', 'AUTH_UNAVAILABLE'):
            self.assertIn(code, json.dumps(responses['503']))


@unittest.skipUnless(jsonschema, 'needs jsonschema (requirements.lock.txt)')
class ReferenceAndBodyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = doc()
        cls.refs = Refs(cls.spec)

    def test_every_ref_resolves(self):
        refs = self.refs.all_refs()
        self.assertGreater(len(refs), 30)
        for ref in refs:
            self.assertTrue(self.refs.resolves(ref), ref)
        self.assertFalse(self.refs.resolves('#/components/schemas/NoSuchSchema'))

    def test_each_post_operation_accepts_its_known_good_body_and_rejects_an_empty_one(self):
        good = {'/api/trajectory-store/match': SERVED_BODY, '/api/store/match': STORE_BODY,
                '/api/trajectory-graph/match': engine_body()}
        for path, body in good.items():
            validator = self.refs.body_schema(path)
            self.assertEqual([e.message for e in validator.iter_errors(body)][:1], [], path)
            self.assertFalse(validator.is_valid({}), path)
        dataset = self.refs.body_schema('/api/datasets/{id}/match')
        self.assertTrue(dataset.is_valid(SERVED_BODY))
        self.assertTrue(dataset.is_valid(STORE_BODY))
        self.assertFalse(dataset.is_valid({}))
        self.assertFalse(dataset.is_valid(engine_body()))

    def test_the_routes_forms_differ(self):
        served, store, engine = (self.refs.body_schema(p) for p in
                                 ('/api/trajectory-store/match', '/api/store/match', '/api/trajectory-graph/match'))
        self.assertFalse(served.is_valid(STORE_BODY))
        self.assertFalse(store.is_valid(SERVED_BODY))
        self.assertFalse(engine.is_valid(SERVED_BODY))
        self.assertFalse(store.is_valid(engine_body()))

    def test_the_served_request_is_the_schema_file(self):
        node = self.spec['paths']['/api/trajectory-store/match']['post']['requestBody']['content']['application/json']['schema']
        self.assertEqual(node, {'$ref': 'served-request.schema.json'})


@unittest.skipUnless(jsonschema, 'needs jsonschema (requirements.lock.txt)')
class LiveTests(unittest.TestCase):
    """The documented operations against a running server, local and hosted."""

    hosted = False

    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('needs DuckDB')
        if not (HERE / 'data' / 'synthetic-paediatric-rare.json').is_file():
            raise unittest.SkipTest('run demos/mockups/synthetic/generate.py first')
        cls.spec = doc()
        cls.refs = Refs(cls.spec)
        cls.httpd = server.serve('127.0.0.1', 0, hosted=cls.hosted)
        cls.url = f'http://127.0.0.1:{cls.httpd.server_port}'
        threading.Thread(target=cls.httpd.serve_forever, daemon=True).start()
        deadline = time.time() + 120
        while time.time() < deadline and call(cls.url, 'GET', '/api/ready')[0] != 200:
            time.sleep(0.5)

    @classmethod
    def tearDownClass(cls):
        cls.httpd.shutdown()
        cls.httpd.server_close()

    def check(self, method, path, status, raw, concrete):
        listed = self.spec['paths'][path][method.lower()]['responses']
        self.assertIn(str(status), listed, (method, concrete, status, raw[:200]))
        validator = self.refs.response_schema(path, method.lower(), str(status))
        errors = [e.message for e in validator.iter_errors(json.loads(raw))]
        self.assertEqual(errors[:1], [], (method, concrete, status))

    def test_every_documented_operation_answers_with_a_documented_status(self):
        seen = set()
        for method, path in sorted(documented(self.spec)):
            for ident in (['nope', SYNTHETIC_ID] if '{id}' in path else [None]):
                concrete = path if ident is None else path.replace('{id}', ident)
                status, raw = call(self.url, method, concrete, None if method == 'GET' else {})
                if self.hosted and path == '/api/trajectory-graph/match':
                    self.assertEqual(status, 404, concrete)
                self.check(method, path, status, raw, concrete)
                seen.add((method, path))
        self.assertEqual(seen, documented(self.spec))

    def test_a_bad_bearer_token_is_the_documented_401(self):
        for method, path in (('GET', '/api/datasets'), ('GET', '/api/trajectory-store/status'),
                             ('POST', '/api/trajectory-store/match')):
            status, raw = call(self.url, method, path, None if method == 'GET' else {}, {'Authorization': 'Bearer x'})
            self.assertEqual(status, 401, path)
            self.check(method, path, status, raw, path)

    def test_the_wire_refusals_are_documented(self):
        path = '/api/trajectory-store/match'
        for status, send in ((415, lambda: call(self.url, 'POST', path, b'{}', {'Content-Type': 'text/plain'})),
                             (400, lambda: call(self.url, 'POST', path, b'{not json')),
                             (411, lambda: raw_post(self.url, path)),
                             (413, lambda: call(self.url, 'POST', path, b'', {'Content-Type': 'application/json'}))):
            got, raw = send()
            self.assertEqual(got, status)
            self.check('POST', path, got, raw, path)

    def test_an_undocumented_route_is_a_404(self):
        for method in ('GET', 'POST'):
            status, raw = call(self.url, method, '/api/undocumented', None if method == 'GET' else {})
            self.assertEqual(status, 404)
            self.assertEqual(json.loads(raw), {'error': 'NOT_FOUND'})
        self.assertNotIn('/api/undocumented', self.spec['paths'])

    def test_the_engine_route_is_local_only(self):
        status, _ = call(self.url, 'POST', '/api/trajectory-graph/match', engine_body())
        self.assertEqual(status, 404 if self.hosted else 200)


class HostedLiveTests(LiveTests):
    hosted = True


if __name__ == '__main__':
    unittest.main()
