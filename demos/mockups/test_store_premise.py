"""The opt-in snapshot of the trajectory store and the labelled answer (E5b): `store_premise.py` and its use in `store_trajectory.py`.

- The status names the rule and premise from the premise snapshot's own manifest; its snapshot id is `store_premise.build`'s; the
  default's (`mention_link`, snapshot id) are what E3d served.
- Without the field the answer is the default's, byte for byte (the same requests answered with the opt-in not served); an unknown
  value of the field is refused by name.
- `annotate`: a result carries `premise` if and only if it differs from the default (a status, a binding, a narrowed window or an
  index reason each count), and the answer's block counts them.
- Readiness: a premise build that fails NEVER makes the default unavailable or not ready, and `/api/ready` is ready once the premise
  build has finished or recorded its error (not before); an opt-in request on a failed build gets the named refusal
  `MENTION_PREMISE_UNAVAILABLE`.
- The three fail-closed paths (`STORE_PREMISE_IN_DEFAULT`, `STORE_PREMISE_MISMATCH`, `PREMISE_STORE_FAILED`); `STORE_PREMISE = None` serves
  no opt-in; nothing here reads an environment variable or a setting; a hosted worker's answer equals the in-process one.
Store-building tests skip without DuckDB. Run after `synthetic/generate.py`.
"""
import ast
import json
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import store_premise  # noqa: E402
import store_trajectory  # noqa: E402

try:
    import duckdb  # noqa: F401
except ImportError:  # pragma: no cover - the store extra is optional
    duckdb = None

COHORT = store_trajectory.COHORT
FIELD, PREMISE = store_premise.FIELD, store_premise.PREMISE


def canon(value):
    return json.dumps(value, sort_keys=True)


def result(pid, status='exact', **kw):
    return {'patient_id': pid, 'status': status, 'certainty': status if status == 'exact' else None, **kw}


def answer(results, windows=None, reasons=None, snapshot='d' * 64):
    out = {'snapshot_id': snapshot, 'results': results, 'elapsed_ms': 1}
    if windows is not None:
        out['index'] = {'windows': windows, 'reasons': reasons or {}}
    return out


class AnnotateTests(unittest.TestCase):
    """The labelling, on constructed answers (no store)."""

    def annotated(self, default, premise):
        return store_premise.annotate(default, {**premise, 'snapshot_id': 'p' * 64})

    def test_equal_results_are_unmarked_and_each_difference_is_marked(self):
        d = answer([result('A'), result('B', 'possible'), result('C', binding={'A': {'start': [1, 1]}}), result('D', 'excluded'),
                    result('E')], windows={p: [0, 10] for p in 'ABCDE'})
        p = answer([result('A'), result('B', 'exact'), result('C', binding={'A': {'start': [2, 2]}}), result('D', 'excluded'),
                    result('E')], windows={'A': [0, 10], 'B': [0, 10], 'C': [0, 10], 'D': [0, 10], 'E': [3, 10]})
        out = self.annotated(d, p)
        marked = {r['patient_id']: r.get('premise') for r in out['results']}
        self.assertIsNone(marked['A'])
        self.assertIsNone(marked['D'])
        self.assertEqual(marked['B']['differs'], ['certainty', 'status'])
        self.assertEqual(marked['B']['without'], {'status': 'possible', 'certainty': None})
        self.assertEqual(marked['C']['differs'], ['binding'])
        self.assertEqual(marked['E']['differs'], ['window'])                 # only the window narrowed: still marked
        self.assertEqual(marked['E']['without'], {'status': 'exact', 'certainty': 'exact'})
        self.assertEqual(out['snapshot_id'], 'p' * 64)
        self.assertEqual(out['premise'], {'name': PREMISE, 'rule': store_premise.RULE, 'statement': store_premise.STATEMENT,
                                          'default_snapshot_id': 'd' * 64, 'results_relying': 3, 'results': 5})

    def test_an_exclusion_caused_by_the_premise_and_an_index_reason_are_marked(self):
        d = answer([result('A', 'possible'), result('B', 'excluded')], windows={'A': [0, 10], 'B': None}, reasons={'B': 'NO_INDEX_WINDOW'})
        p = answer([result('A', 'excluded'), result('B', 'excluded')], windows={'A': None, 'B': None},
                   reasons={'A': 'NO_INDEX_WINDOW', 'B': 'INDEX_AFTER_LAST_CONTACT'})
        out = self.annotated(d, p)
        a, b = out['results']
        self.assertEqual((a['premise']['differs'], a['premise']['without']['status']), (['status', 'window', 'index_reason'], 'possible'))
        self.assertEqual(b['premise']['differs'], ['index_reason'])
        self.assertEqual(out['premise']['results_relying'], 2)

    def test_the_whole_answer_equal_marks_nothing_and_says_so(self):
        d = answer([result('A'), result('B', 'none')], windows={'A': [0, 1], 'B': [0, 1]})
        out = self.annotated(d, json.loads(json.dumps(d)))
        self.assertTrue(all('premise' not in r for r in out['results']))
        self.assertEqual((out['premise']['results_relying'], out['premise']['results']), (0, 2))

    def test_a_witness_difference_alone_is_marked(self):
        d = answer([result('A', witness={'A': 5})])
        p = answer([result('A', witness={'A': 6})])
        self.assertEqual(self.annotated(d, p)['results'][0]['premise']['differs'], ['witness'])

    def test_the_input_answers_are_not_edited(self):
        d = answer([result('A')])
        p = answer([result('A', 'possible')])
        before = canon([d, p])
        self.annotated(d, p)
        self.assertEqual(canon([d, p]), before)

    def test_no_environment_setting_or_argument_turns_it_on(self):
        tree = ast.parse((HERE / 'store_premise.py').read_text(encoding='utf-8'))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        self.assertFalse(names & {'environ', 'getenv', 'putenv'})
        self.assertEqual((FIELD, PREMISE, store_premise.RULE), ('mention_premise', 'coding_completeness_v1', 'phenotype_contained_v1'))
        self.assertNotIn('mention_premise', (HERE / 'datasets.py').read_text(encoding='utf-8'))
        self.assertNotIn('mention_premise', (HERE / 'server.py').read_text(encoding='utf-8'))


def specs(pids):
    from test_store_trajectory import requests
    return requests(pids)


@unittest.skipUnless(duckdb is not None and COHORT.is_file(), 'DuckDB and the generated cohort (demos/mockups/synthetic/generate.py) are needed')
class ServedPremiseTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5b-store-')
        cls.cohort = json.loads(COHORT.read_text())
        cls.pids = sorted(p['patient_id'] for p in cls.cohort['patients'])
        cls.service = store_trajectory.TrajectoryStore(COHORT, Path(cls.tmp.name) / 'on').start()
        cls.service._wait()
        with mock.patch.object(store_trajectory, 'STORE_PREMISE', None):
            cls.off = store_trajectory.TrajectoryStore(COHORT, Path(cls.tmp.name) / 'off').start()
            cls.off._wait()

    @classmethod
    def tearDownClass(cls):
        cls.service.close()
        cls.off.close()
        cls.tmp.cleanup()

    def test_status_names_the_rule_and_premise_from_the_premise_manifest(self):
        status = self.service.status()
        m = status['mention_premise']
        self.assertTrue(status['available'] and m['available'])
        self.assertEqual((m['rule'], m['premise']), ('phenotype_contained_v1', 'coding_completeness_v1'))
        self.assertEqual(m['snapshot_id'], self.service._premise_store.snapshot_id)
        self.assertEqual(m['default_snapshot_id'], status['snapshot_id'])
        self.assertNotEqual(m['snapshot_id'], status['snapshot_id'])
        with store_premise_open(self.tmp.name, self.cohort) as snapshot:
            self.assertEqual(m['snapshot_id'], snapshot)                                   # store_premise.build's snapshot
        self.assertEqual(status['mention_link'], 'linked_v1')
        self.assertEqual(self.service._premise_store.manifest['labels']['mention_premise'], 'phenotype_contained_v1')
        self.assertNotIn('mention_premise', self.service._store.manifest.get('labels') or {})

    def test_status_keys_are_mains_plus_one(self):
        on, off = self.service.status(), self.off.status()
        self.assertEqual(set(on) - set(off), set())
        self.assertEqual(off['mention_premise'], {'available': False, 'error': 'MENTION_PREMISE_NOT_SERVED'})
        self.assertEqual(set(on) - {'mention_premise'} , {'profile', 'available', 'snapshot_id', 'store_profile', 'dataset_id', 'patients',
                                                           'conditions_profiles', 'built_s', 'prefill_s', 'prefill_keys', 'mention_link',
                                                           'series', 'per_patient'})
        self.assertEqual(on['snapshot_id'], off['snapshot_id'])                             # the default snapshot is the same either way

    def test_without_the_field_the_answer_is_the_defaults_byte_for_byte(self):
        for name, spec in specs(self.pids).items():
            with self.subTest(name):
                a, b = self.service.match(spec), self.off.match(spec)
                for k in ('elapsed_ms',):
                    a.pop(k), b.pop(k)
                self.assertEqual(canon(a), canon(b))
                self.assertNotIn('premise', a)

    def test_an_opt_in_request_leaves_the_defaults_range_cache_warm(self):
        import index_hull
        query = {'profile': 'trajectory-graph-1.0', 'scope': 'any',
                 'steps': [{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'}, {'id': '@index_start', 'concept': 'seizure', 'occurrence': 'first'}],
                 'relations': [{'id': 'index:scope-start:A', 'kind': 'after', 'from': '@index_start', 'to': 'A', 'min': 0},
                               {'id': 'index:followed', 'kind': 'after', 'from': '@index_start', 'to': 'END', 'min': 1440}],
                 'relaxations': [], 'budget': '0', 'search_budget': 40000}
        index = {'rule': 'index_anchor_v1', 'start': {'step': '@index_start', 'offset': 0}, 'end': {'step': '@index_start', 'offset': 1440}}
        spec = {'query': query, 'conditions': {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']},
                'windows': {pid: {'start': 0, 'end': 10 ** 7} for pid in self.pids}, 'index': index}
        self.service.match(spec)                                    # warms the default's cache
        before = index_hull.CALLS['range_queries']
        self.service.match(spec)
        self.assertEqual(index_hull.CALLS['range_queries'], before, 'a repeated default request makes no range query')
        out = self.service.match({**spec, FIELD: PREMISE})
        self.assertIn('premise', out)
        self.assertGreater(index_hull.CALLS['range_queries'], before, 'the opt-in computes its own ranges')
        after = index_hull.CALLS['range_queries']
        self.service.match(spec)
        self.assertEqual(index_hull.CALLS['range_queries'], after, 'a default request after an opt-in finds its ranges cached')

    def test_with_the_field_the_answer_is_labelled_and_the_default_is_the_comparison(self):
        spec = specs(self.pids)['plain']
        default = self.service.match(spec)
        out = self.service.match({**spec, FIELD: PREMISE})
        self.assertEqual(out['premise']['default_snapshot_id'], default['snapshot_id'])
        self.assertEqual(out['snapshot_id'], self.service._premise_store.snapshot_id)
        by = {r['patient_id']: r for r in default['results']}
        relying = 0
        for r in out['results']:
            if 'premise' in r:
                relying += 1
            else:                                           # unmarked: it holds without the premise, as the default answered
                self.assertEqual(canon(r), canon(by[r['patient_id']]), r['patient_id'])
        self.assertEqual(out['premise']['results_relying'], relying)
        self.assertEqual(out['premise']['results'], len(out['results']))

    def test_an_unknown_value_is_refused_by_name_and_only_the_field_turns_it_on(self):
        spec = specs(self.pids)['plain']
        for value in ('x', None, True, 'coding_completeness_v2'):
            with self.subTest(value=value), self.assertRaises(store_trajectory.RequestError) as caught:
                self.service.match({**spec, FIELD: value})
            self.assertEqual((str(caught.exception), caught.exception.by), ('UNKNOWN_MENTION_PREMISE', 'server'))
        self.assertNotIn('premise', self.service.match(spec))

    def test_the_opt_in_is_unavailable_when_it_is_not_served(self):
        spec = specs(self.pids)['plain']
        with self.assertRaises(store_trajectory.RequestError) as caught:
            self.off.match({**spec, FIELD: PREMISE})
        self.assertEqual(str(caught.exception), 'MENTION_PREMISE_UNAVAILABLE')
        self.assertIn('results', self.off.match(spec))

    def test_a_failed_premise_build_never_makes_the_default_unavailable(self):
        spec = specs(self.pids)['plain']
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(store_premise, 'build', side_effect=RuntimeError('secret')):
            service = store_trajectory.TrajectoryStore(COHORT, Path(tmp) / 'root').start()
            try:
                status = service.status()
                self.assertTrue(status['available'])
                self.assertEqual(status['mention_premise'], {'available': False, 'error': 'PREMISE_STORE_FAILED'})
                self.assertNotIn('secret', json.dumps(status))
                self.assertIn('results', service.match(spec))
                with self.assertRaises(store_trajectory.RequestError) as caught:
                    service.match({**spec, FIELD: PREMISE})
                self.assertEqual(str(caught.exception), 'MENTION_PREMISE_UNAVAILABLE')
            finally:
                service.close()

    def test_readiness_waits_for_the_premise_build_to_finish_or_fail_and_not_to_succeed(self):
        import server
        gate = threading.Event()
        real = store_premise.build

        def slow_then_fail(*a, **k):
            gate.wait(60)
            raise RuntimeError('fails after the gate')
        with mock.patch.object(store_premise, 'build', slow_then_fail):
            from test_store_trajectory import Running
            served = Running()
            try:
                state = served.httpd.registry.first('synthetic-trajectory')
                deadline = time.time() + 60
                while state.service._store is None and time.time() < deadline:   # the default snapshot is built and open
                    time.sleep(0.1)
                self.assertIsNotNone(state.service._store)
                code = self.get_status(served, '/api/ready')
                self.assertEqual(code, 503, 'the default is built but the premise build is still running')
                gate.set()
                deadline = time.time() + 60
                while self.get_status(served, '/api/ready') != 200 and time.time() < deadline:
                    time.sleep(0.2)
                self.assertEqual(self.get_status(served, '/api/ready'), 200, 'the premise build recorded its error: ready')
                self.assertEqual(state.state(), 'ready')
                status, body = served.get('/api/trajectory-store/status')
                self.assertEqual((status, body['available'], body['mention_premise']['error']), (200, True, 'PREMISE_STORE_FAILED'))
                spec = specs(self.pids)['plain']
                self.assertEqual(served.post(spec)[0], 200)
                self.assertEqual(served.post({**spec, FIELD: PREMISE}), (400, {'error': 'MENTION_PREMISE_UNAVAILABLE', 'by': 'server'}))
            finally:
                gate.set()
                served.close()
        self.assertIs(real, store_premise.build)

    @staticmethod
    def get_status(served, path):
        from urllib.error import HTTPError
        from urllib.request import urlopen
        try:
            with urlopen(served.url + path, timeout=30) as response:
                return response.status
        except HTTPError as error:
            return error.code

    def test_a_default_snapshot_carrying_the_label_is_not_served(self):
        real_build = store_premise.build
        with tempfile.TemporaryDirectory() as tmp:
            import store_served
            with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, link_counts=None: real_build(cohort, root)):
                service = store_trajectory.TrajectoryStore(COHORT, Path(tmp) / 'root').start()
                status = service.status()
                service.close()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_PREMISE_IN_DEFAULT'))

    def test_a_premise_snapshot_that_does_not_name_the_rule_is_not_offered(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(store_premise, 'rule_of', lambda store: None):
            service = store_trajectory.TrajectoryStore(COHORT, Path(tmp) / 'root').start()
            try:
                self.assertTrue(service._wait() is not None)
                self.assertEqual(service.premise_error, 'STORE_PREMISE_MISMATCH')
                self.assertIsNone(service._premise_store)
            finally:
                service.close()

    def test_a_hosted_worker_answers_as_the_process_does(self):
        import match_worker
        spec = {**specs(self.pids)['plain'], FIELD: PREMISE}
        matcher = match_worker.IsolatedMatcher(COHORT, time_limit=20).start()
        try:
            deadline = time.time() + 120
            while matcher.state() != 'ready' and time.time() < deadline:
                time.sleep(0.2)
            hosted = matcher.match(spec)
            mine = self.service.match(spec)
            for a in (hosted, mine):
                a.pop('elapsed_ms')
            self.assertEqual(canon(hosted), canon(mine))
            self.assertIn('premise', hosted)
            with self.assertRaises(store_trajectory.RequestError) as caught:
                matcher.match({**spec, FIELD: 'x'})
            self.assertEqual(str(caught.exception), 'UNKNOWN_MENTION_PREMISE')
        finally:
            matcher.close()


class store_premise_open:
    """The snapshot id `store_premise.build` gives for the cohort, built apart (a context manager for its scratch directory)."""

    def __init__(self, tmp, cohort):
        self.tmp, self.cohort = tmp, cohort

    def __enter__(self):
        self.dir = tempfile.TemporaryDirectory(dir=self.tmp)
        return Path(store_premise.build(self.cohort, Path(self.dir.name) / 's')).name

    def __exit__(self, *exc):
        self.dir.cleanup()


if __name__ == '__main__':
    unittest.main()
