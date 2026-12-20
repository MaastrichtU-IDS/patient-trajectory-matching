"""The public engine API (roadmap W3, `patterns/api.py`, `docs/api.md`): its pinned names and version, the rules that keep it a
thin facade (module imports only, no early binding, no name a measurement tool would miss), the refusal-code rule against the
mockup server's, and answers byte for byte those of the modules it calls.

- Names: exactly the nine of `docs/api.md`, `API_VERSION` equal to the served-request schema's `x-api-version`, and a heading of
  `docs/api-changelog.md` for it.
- Rules: only `from . import <module> as _alias` (and `import re as _re`), no module attribute read outside a function body
  (so nothing is bound at import), and the five scans over `patterns/` that look for by-name imports and for `mention_layer`.
- `refusal_code`: fixed cases, and agreement with `demos/mockups/store_trajectory.refusal_code`.
- Byte identity on fixtures: `test_count_narrowing`'s snapshot requests (profiles 1.1, 1.2, 1.3 and gene, 1 and 2 workers, both
  detail levels), `match_events` against `trajectory_graph.run`, and `evidence`. `demos/mockups/test_api_census.py` does the
  same on every request the page sends.
- Import cost: importing the facade does not import DuckDB.

The store parts need DuckDB (`patterns/requirements-store.lock.txt`); importing this module does not.
"""
import ast
import io
import json
from pathlib import Path
import re
import subprocess
import sys
import unittest

from . import api
from . import execution_store

try:
    import duckdb
except ImportError:  # pragma: no cover - the store parts are skipped
    duckdb = None

ROOT = Path(__file__).resolve().parents[1]
PUBLIC = {'API_VERSION', 'close_pools', 'conditions_profiles', 'engine_profile', 'evidence', 'match', 'match_events',
          'open_store', 'refusal_code'}
PLAIN_IMPORTS = {('re', '_re')}          # the only stdlib import, under a private name
NAMES_START, NAMES_END = '<!-- api-names:start -->', '<!-- api-names:end -->'


def _tree():
    return ast.parse((ROOT / 'patterns/api.py').read_text())


def _run_test(dotted):
    """Run one test of another module and return its result (the scans of two older modules, read as they are)."""
    result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(unittest.defaultTestLoader.loadTestsFromName(dotted))
    return result


class NamesTests(unittest.TestCase):
    def test_the_public_names_are_pinned(self):
        self.assertEqual({n for n in vars(api) if not n.startswith('_')}, PUBLIC)
        self.assertEqual(api.API_VERSION, '1.0.0')

    def test_the_schema_carries_the_api_version(self):
        schema = json.loads((ROOT / 'schemas/served-request.schema.json').read_text())
        self.assertEqual(schema['x-api-version'], api.API_VERSION)

    def test_the_doc_lists_exactly_the_names(self):
        text = (ROOT / 'docs/api.md').read_text()
        self.assertEqual(text.count(NAMES_START), 1)
        block = text.split(NAMES_START, 1)[1].split(NAMES_END, 1)[0]
        listed = re.findall(r'^- `([A-Za-z_]+)`', block, re.M)
        self.assertEqual(len(listed), len(set(listed)), 'a name is listed twice')
        self.assertEqual(set(listed), PUBLIC)

    def test_the_changelog_has_a_heading_for_the_version(self):
        headings = re.findall(r'^## (\S+)', (ROOT / 'docs/api-changelog.md').read_text(), re.M)
        self.assertIn(api.API_VERSION, headings)

    def test_the_doc_states_the_store_clock_and_the_version_rule(self):
        text = (ROOT / 'docs/api.md').read_text()
        for needle in ('0001-01-01T00:00', '60,000,000', 'x-api-version', 'API_VERSION', 'mockup-server.openapi.json'):
            self.assertIn(needle, text)

    def test_no_all_and_no_future_import(self):
        """No `__all__`, no `__future__` import, no definition beyond the nine names and private helpers."""
        tree = _tree()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom):
                self.assertNotEqual(node.module, '__future__')
        assigned = {t.id for n in tree.body if isinstance(n, ast.Assign) for t in n.targets if isinstance(t, ast.Name)}
        self.assertNotIn('__all__', assigned)


class ImportRuleTests(unittest.TestCase):
    def test_only_modules_are_imported(self):
        seen = 0
        for node in ast.walk(_tree()):
            if isinstance(node, ast.ImportFrom):
                self.assertEqual((node.level, node.module), (1, None), ast.dump(node))
                for a in node.names:
                    seen += 1
                    self.assertTrue((ROOT / 'patterns' / f'{a.name}.py').is_file(), a.name)
                    self.assertNotEqual(a.name, 'mention_layer')
                    self.assertTrue(a.asname and a.asname.startswith('_'), a.name)
            if isinstance(node, ast.Import):
                self.assertTrue({(a.name, a.asname) for a in node.names} <= PLAIN_IMPORTS, ast.dump(node))
        self.assertGreaterEqual(seen, 3)

    def test_no_module_attribute_is_read_outside_a_function_body(self):
        """Nothing a module provides is bound at import (`_run = _tg.run`, a default argument, a decorator): a measurement tool
        patches module attributes, and an early binding would bypass the patch."""
        tree = _tree()
        aliases = {a.asname for n in tree.body if isinstance(n, ast.ImportFrom) for a in n.names}
        self.assertTrue(aliases)
        inside = set()
        for fn in (n for n in tree.body if isinstance(n, ast.FunctionDef)):
            for stmt in fn.body:
                inside.update(id(x) for x in ast.walk(stmt))
        reads = 0
        for node in ast.walk(tree):
            if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id in aliases:
                reads += 1
                self.assertTrue(id(node) in inside, f'line {node.lineno}: {node.value.id}.{node.attr} bound at import')
        self.assertGreaterEqual(reads, 6)


class TreeScanTests(unittest.TestCase):
    """The five scans over `patterns/` that the facade has to pass (the plan's §7.1)."""

    def test_no_by_name_import_of_a_called_function(self):
        from tools import benchmark_count_requests as bcr
        targets = {}
        for module in ('execution_store', 'store_conditions', 'store_conditions_coded', 'trajectory_graph'):
            tree = ast.parse((ROOT / 'patterns' / f'{module}.py').read_text())
            targets[f'patterns.{module}'] = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)]
        self.assertTrue(all(targets.values()))
        self.assertIsNone(bcr.by_name_imports(targets).get('patterns/api.py'))

    def test_no_by_name_import_of_a_coded_function(self):
        from tools import benchmark_coded_default as bcd
        self.assertEqual(bcd.bypasses(), ([], []))

    def test_the_mention_layer_is_not_imported(self):
        from tools import e1_measure
        self.assertNotIn('patterns/api.py', e1_measure.importers())

    def test_the_older_import_scans_of_the_option_modules_pass(self):
        for dotted in ('patterns.test_mention_time2.BaseTests.test_no_build_benchmark_or_page_module_imports_the_option',
                       'patterns.test_synthetic_mentions.DefaultTests.test_no_build_benchmark_or_page_module_imports_the_option'):
            result = _run_test(dotted)
            self.assertEqual((result.testsRun, result.wasSuccessful(), len(result.skipped)), (1, True, 0), dotted)


class RefusalCodeTests(unittest.TestCase):
    CASES = (execution_store.StoreError('INVALID_CONDITION', 'X'), ValueError('UNKNOWN_QUERY_FIELD: x'),
             ValueError('É_CODE'), ValueError('A²'), ValueError('lower'), ValueError(''), ValueError('1ABC'),
             ValueError('A_1: x'), ValueError(' CODE : x'), ValueError('CODE'), ValueError('A-B'), ValueError('a: B'))

    def test_codes(self):
        self.assertEqual(api.refusal_code(execution_store.StoreError('INVALID_CONDITION', 'X')), 'INVALID_CONDITION')
        self.assertEqual(api.refusal_code(ValueError('UNKNOWN_QUERY_FIELD: x')), 'UNKNOWN_QUERY_FIELD')
        for msg in ('É_CODE', 'A²', 'lower', '', '1ABC', 'A-B'):
            self.assertIsNone(api.refusal_code(ValueError(msg)), msg)
        self.assertIsNone(api.refusal_code(KeyError('INVALID_CONDITION')))

    def test_it_agrees_with_the_servers_on_every_refusal(self):
        """The mockup server's `store_trajectory.refusal_code`, which it applies only to caught ValueErrors."""
        sys.path.insert(0, str(ROOT / 'demos' / 'mockups'))
        try:
            import store_trajectory
        finally:
            sys.path.remove(str(ROOT / 'demos' / 'mockups'))
        for error in self.CASES:
            self.assertEqual(api.refusal_code(error), store_trajectory.refusal_code(error), repr(error))


class ImportCostTests(unittest.TestCase):
    def test_importing_the_facade_does_not_import_duckdb(self):
        out = subprocess.run([sys.executable, '-c', "import sys, patterns.api; print('duckdb' in sys.modules)"],
                             cwd=ROOT, capture_output=True, text=True, check=True)
        self.assertEqual(out.stdout.strip(), 'False')


_STATE = {}


def setUpModule():
    if duckdb is None:
        return
    from . import test_count_narrowing as tcn
    tcn.setUpModule()
    _STATE['tcn'] = tcn


def tearDownModule():
    if 'tcn' in _STATE:
        _STATE['tcn'].tearDownModule()


@unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
class ByteIdentityTests(unittest.TestCase):
    """The facade's answers are those of the modules it calls, byte for byte."""

    def test_match_equals_the_dispatcher_on_the_snapshot_requests(self):
        from . import count_narrowing_cases as cn
        from . import store_conditions as sc
        tcn = _STATE['tcn']
        compared = 0
        for name, profiles in (('fixture', ('1.1', '1.2', '1.3')), ('gene', ('gene', '1.3', 'gene-coded'))):
            state = tcn._STATE[name]
            for profile in profiles:
                for seed in range(tcn.SNAPSHOT):
                    query, conditions, windows = cn.snapshot_case(seed, name, state['ingest'], state['pool'], profile)
                    for workers in (1, 2):
                        for detail in ('full', 'decided'):
                            direct = sc.match(state['store'], query, windows, detail=detail, workers=workers,
                                              conditions=conditions)
                            facade = api.match(state['store'], query, windows, conditions, workers=workers, detail=detail)
                            self.assertEqual(json.dumps(facade), json.dumps(direct), (name, profile, seed, workers, detail))
                            compared += 1
        self.assertEqual(compared, 2 * 2 * 8 * 6)
        api.close_pools()

    def test_match_without_conditions_is_the_dispatchers(self):
        from . import count_narrowing_cases as cn
        from . import store_conditions as sc
        tcn = _STATE['tcn']
        state = tcn._STATE['fixture']
        query, _, windows = cn.snapshot_case(0, 'fixture', state['ingest'], state['pool'], '1.1')
        self.assertEqual(json.dumps(api.match(state['store'], query, windows)),
                         json.dumps(sc.match(state['store'], query, windows, detail='full', workers=1, conditions=None)))

    def test_match_events_equals_the_engine(self):
        from . import trajectory_graph as tg
        patients = [{'patient_id': 'P', 'window': {'start': 0, 'end': 20}, 'events': [
            {'id': 'a', 'concepts': ['x'], 'start': [1, 1]}, {'id': 'd', 'concepts': ['d'], 'start': [11, 11]}]},
            {'patient_id': 'Q', 'window': {'start': 0, 'end': 20}, 'events': [{'id': 'a', 'concepts': ['x'], 'start': [1, 1]}]}]
        query = {'profile': tg.PROFILE_ID, 'scope': 'any', 'steps': [{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'd'}],
                 'relations': [{'id': 'R1', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 30}],
                 'relaxations': [], 'budget': 0}
        self.assertEqual(json.dumps(api.match_events(query, patients)), json.dumps(tg.run(query, patients)))
        self.assertEqual(api.engine_profile(), tg.PROFILE_ID)
        with self.assertRaises(ValueError) as refused:
            api.match_events({**query, 'extra': 1}, patients)
        self.assertEqual(api.refusal_code(refused.exception), tg_code(query, patients))

    def test_conditions_profiles_are_the_dispatchers(self):
        from . import store_conditions as sc
        self.assertEqual(api.conditions_profiles(), sc.profiles())

    def test_evidence_is_the_stores(self):
        state = _STATE['tcn']._STATE['fixture']
        store = state['store']
        pid = next(iter(state['ingest']['patients']))['patient_id'] if isinstance(state['ingest'], dict) else None
        self.assertIsNotNone(pid)
        every = store.evidence(pid)
        self.assertTrue(every)
        self.assertEqual(json.dumps(api.evidence(store, pid)), json.dumps(every))
        ids = sorted(every)[:2] + ['no-such-event']
        self.assertEqual(json.dumps(api.evidence(store, pid, ids)), json.dumps({k: every[k] for k in sorted(every)[:2]}))
        self.assertEqual(api.evidence(store, pid, []), {})
        self.assertEqual(api.evidence(store, 'no-such-patient'), {})

    def test_open_store_is_the_stores_opener(self):
        state = _STATE['tcn']._STATE['fixture']
        path, snapshot = state['store'].path, state['store'].snapshot_id
        with api.open_store(path, expected_snapshot_id=snapshot) as store:
            self.assertEqual(store.snapshot_id, snapshot)
        with self.assertRaises(execution_store.StoreError) as refused:
            api.open_store(path, expected_snapshot_id='0' * len(snapshot))
        self.assertEqual(api.refusal_code(refused.exception), 'SNAPSHOT_ID_NOT_EXPECTED')


def tg_code(query, patients):
    from . import trajectory_graph as tg
    try:
        tg.run({**query, 'extra': 1}, patients)
    except ValueError as error:
        return api.refusal_code(error)


if __name__ == '__main__':
    unittest.main()
