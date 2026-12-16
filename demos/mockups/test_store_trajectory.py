"""The trajectory page's store endpoints (D37): the synthetic cohort in a store, answered per patient.

The server builds the generated cohort (`demos/mockups/data/`, from `synthetic/generate.py`) into a store at startup.
These tests check that the endpoint answers with the store's own results (`store_conditions.match` since D38, called
directly on the same request, on a store built the same way), that times come back in minutes from birth exactly, that
every refusal is named, that the store is served only for the synthetic cohort the page downloads, and that its build
lives outside the repository and is removed when the server closes. The MIMIC endpoints' tests are
`test_store_query.py`, unchanged. Run after `synthetic/generate.py`, with DuckDB installed.
"""
import contextlib
import copy
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
from urllib.error import HTTPError
from urllib.request import Request, urlopen

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import server  # noqa: E402
import store_parity  # noqa: E402
import store_served  # noqa: E402
import store_trajectory  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import store_conditions as sc  # noqa: E402

COHORT = store_trajectory.COHORT
DAY = 1440  # minutes
TEN_YEARS = 3653 * DAY


def requests(pids):
    """Requests in the translator's form (`storeRequest`): a plain query with a relaxation, a value condition with its
    relaxation, an Nth occurrence, a count, a rise with a smaller factor, (D39) the event-frequency shape over coded
    records only, and (D43) a count step another step can bind; minutes from birth throughout."""
    windows = {pid: {'start': 0, 'end': TEN_YEARS} for pid in pids}
    windows[pids[-1]] = None  # a patient without an index period
    q = lambda steps, relations=(), relaxations=(), scope='any': {
        'profile': 'trajectory-graph-1.0', 'scope': scope, 'steps': list(steps), 'relations': list(relations),
        'relaxations': list(relaxations), 'budget': '1', 'search_budget': 40000}
    after = {'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 365 * DAY}
    return {
        'plain': {'query': q([{'id': 'A', 'concept': 'febrile_seizure', 'occurrence': 'first'},
                              {'id': 'B', 'concept': 'sodium_channel_blocker', 'occurrence': 'first'}], [after],
                             [{'id': 'node:A', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'seizure'},
                              {'id': 'edge:0', 'kind': 'extend_max', 'cost': '0.25', 'relation': 'edge:0', 'max': 548 * DAY}]),
                  'conditions': None, 'windows': windows},
        'value': {'query': q([{'id': 'A', 'concept': 'weight', 'occurrence': 'any'}], scope='within'),
                  'conditions': {'profile': 'execution-store-conditions-1.1', 'steps': {'A': {'unit': 'kg', 'le': '9'}},
                                 'relaxations': [{'id': 'node:A', 'kind': 'widen_value', 'step': 'A', 'cost': '0.5',
                                                  'condition': {'unit': 'kg', 'le': '9.9'}}]},
                  'windows': windows},
        'nth': {'query': q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'any'},
                            {'id': 'B', 'concept': 'sodium_channel_blocker', 'occurrence': 'first'}], [after]),
                'conditions': {'profile': 'execution-store-conditions-1.1', 'steps': {'A': {'occurrence': {'nth': 2}}}},
                'windows': windows},
        'count': {'query': q([{'id': 'A', 'concept': 'febrile_seizure', 'occurrence': 'any'}], scope='within'),
                  'conditions': {'profile': 'execution-store-conditions-1.1',
                                 'steps': {'A': {'count': {'at_least': 2, 'within': {'span': 183 * DAY}}}},
                                 'relaxations': [{'id': 'count:A', 'kind': 'widen_count', 'step': 'A', 'cost': '0.5', 'at_least': 1}]},
                  'windows': windows},
        'rise': {'query': q([{'id': 'A', 'concept': 'sodium_channel_blocker', 'occurrence': 'first'},
                             {'id': 'B', 'concept': 'seizure_frequency', 'occurrence': 'any'}],
                            [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 60 * DAY}]),
                 'conditions': {'profile': 'execution-store-conditions-1.2',
                                'steps': {'B': {'relative': {'kind': 'rise', 'factor': '2', 'unit': '/month', 'floor': '1',
                                                             'baseline': {'previous': 2, 'within': 75 * DAY}}}},
                                'relaxations': [{'id': 'node:B', 'kind': 'widen_factor', 'step': 'B', 'cost': '0.5', 'factor': '1.5'}]},
                 'windows': windows},
        # D38: a gene step (the tree template's shape: the first seizure, then the SCN1A result within two years).
        'gene': {'query': q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'B', 'concept': 'gene:SCN1A',
                                                                                        'occurrence': 'any'}],
                            [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 731 * DAY}]),
                 'conditions': {'profile': 'execution-store-conditions-gene-1.0',
                                'steps': {'B': {'gene': {'report': 'first_not_negative', 'timed_by': 'recorded_at'}}}},
                 'windows': windows},
        'coded': {'query': q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'any'},
                              {'id': 'B', 'concept': 'sodium_channel_blocker', 'occurrence': 'first'}],
                             [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 183 * DAY}], scope='from_start'),
                  'conditions': {'profile': 'execution-store-conditions-1.3', 'exclude_kinds': ['mention'],
                                 'steps': {'A': {'count': {'at_least': 3, 'within': {'span': 183 * DAY}}}}},
                  'windows': windows},
        # D42: the gene step under coded only (the joint profile): the first coded seizure, then the SCN1A result.
        'gene_coded': {'query': q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'},
                                   {'id': 'B', 'concept': 'gene:SCN1A', 'occurrence': 'any'}],
                                  [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 731 * DAY}]),
                       'conditions': {'profile': 'execution-store-conditions-gene-coded-1.0', 'exclude_kinds': ['mention'],
                                      'steps': {'B': {'gene': {'report': 'first_not_negative', 'timed_by': 'recorded_at'}}}},
                       'windows': windows},
        # D43 decides the event-frequency shape's undecided counts; a count step that another step can bind (coupled)
        # stays undecided where its result would rest on a possibly reached record.
        'coupled': {'query': q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'any'},
                                {'id': 'B', 'concept': 'seizure', 'occurrence': 'any'}],
                               [{'id': 'edge:0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 30 * DAY}],
                               scope='from_start'),
                    'conditions': {'profile': 'execution-store-conditions-1.3', 'exclude_kinds': ['mention'],
                                   'steps': {'A': {'count': {'at_least': 3, 'within': {'span': 183 * DAY}}}}},
                    'windows': windows},
    }


class Running:
    def __init__(self, **options):
        self.httpd = server.serve('127.0.0.1', 0, **options)
        self.url = f'http://127.0.0.1:{self.httpd.server_port}'
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def close(self):
        self.httpd.shutdown()
        self.httpd.server_close()

    def get(self, path):
        with urlopen(self.url + path, timeout=60) as response:
            return response.status, json.load(response)

    def post(self, body, content_type='application/json'):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = Request(self.url + '/api/trajectory-store/match', data=data, headers={'Content-Type': content_type})
        try:
            with urlopen(request, timeout=120) as response:
                return response.status, json.load(response)
        except HTTPError as error:
            return error.code, json.load(error)


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class TrajectoryStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.served = Running()
        cls.cohort = json.loads(COHORT.read_text())
        cls.pids = sorted(p['patient_id'] for p in cls.cohort['patients'])
        cls.births = store_parity.birth_micros(cls.cohort)
        cls.tmp = tempfile.TemporaryDirectory()
        cls.snapshot = store_served.build(cls.cohort, Path(cls.tmp.name) / 'store', store_trajectory.STORE_LINK,  # E3d, E0d: what is served
                                          time=store_trajectory.STORE_TIME)

    @classmethod
    def tearDownClass(cls):
        cls.served.close()
        cls.tmp.cleanup()

    def direct(self, spec):
        """The store's own answer: `store_conditions.match` (D38) on a store built the same way."""
        windows = {pid: None if w is None else {'start': self.births[pid] + w['start'] * store_parity.MINUTE,
                                                'end': self.births[pid] + w['end'] * store_parity.MINUTE}
                   for pid, w in spec['windows'].items()}
        with es.open_store(self.snapshot) as store:
            return sc.match(store, store_parity.to_micros(spec['query']), windows,
                            conditions=store_parity.conditions_micros(spec['conditions']))

    def test_status_names_the_synthetic_snapshot(self):
        status, body = self.served.get('/api/trajectory-store/status')
        self.assertEqual(status, 200)
        self.assertTrue(body['available'])
        self.assertEqual(body['dataset_id'], 'synthetic-paediatric-rare-v0')
        self.assertEqual(body['patients'], len(self.pids))
        self.assertRegex(body['snapshot_id'], r'^[0-9a-f]{64}$')
        self.assertEqual(body['store_profile'], 'execution-store-3.1')
        self.assertIn('execution-store-conditions-1.2', body['conditions_profiles'])
        self.assertIn('execution-store-conditions-gene-1.0', body['conditions_profiles'])
        self.assertIn('execution-store-conditions-1.3', body['conditions_profiles'])
        self.assertIn('execution-store-conditions-gene-coded-1.0', body['conditions_profiles'])  # D42
        with es.open_store(self.snapshot) as store:  # the converter is deterministic: the same snapshot
            self.assertEqual(body['snapshot_id'], store.snapshot_id)

    def test_the_endpoint_answers_with_the_stores_own_results(self):
        for name, spec in requests(self.pids).items():
            with self.subTest(name):
                status, body = self.served.post(spec)
                self.assertEqual(status, 200, body)
                direct = self.direct(spec)
                self.assertEqual(body['counts'], direct['counts'])
                self.assertEqual(body['context_id'], direct['context_id'])
                self.assertEqual(body['conditions_profile'], (spec['conditions'] or {}).get('profile'))
                self.assertEqual(len(body['results']), len(direct['results']))
                for mine, theirs in zip(body['results'], direct['results']):
                    for key in set(mine) | set(theirs):
                        if key in ('binding', 'witness', 'relaxed_match'):
                            continue
                        self.assertEqual(mine.get(key), theirs.get(key), f"{theirs['patient_id']} {key}")
                    for got, want in ((mine.get('binding'), theirs.get('binding')),
                                      ((mine.get('relaxed_match') or {}).get('binding'), (theirs.get('relaxed_match') or {}).get('binding'))):
                        self.assertEqual(got is None, want is None)
                        if want:
                            self.assertEqual({s: d['id'] for s, d in got.items()}, want)
                    birth = self.births[theirs['patient_id']]
                    for step, t in (theirs.get('witness') or {}).items():  # minutes from birth, exactly
                        self.assertEqual(birth + round(mine['witness'][step] * store_parity.MINUTE), t)

    def test_every_status_and_reason_reaches_the_page(self):
        seen, reasons = set(), set()
        for spec in requests(self.pids).values():
            _, body = self.served.post(spec)
            seen |= {r['status'] for r in body['results']}
            reasons |= {r.get('reason') for r in body['results']}
        self.assertLessEqual({'possible', 'relaxed', 'none', 'not_comparable', 'unresolved', 'excluded'}, seen)
        self.assertLessEqual({'NO_SOURCE_COVERAGE', 'ADMISSION_EXCLUDED_RECORDS', 'NO_INDEX_WINDOW', 'FILTERED'}, reasons)

    def test_bound_events_are_described_from_the_stores_rows(self):
        _, body = self.served.post(requests(self.pids)['value'])
        with es.open_store(self.snapshot) as store:
            rows = {(pid, eid): (kind, slo, unit, value) for pid, eid, kind, slo, unit, value in store.query(
                '''SELECT p.patient_id, e.event_id, e.kind, e.start_lo, s.unit, s.value_lexical FROM events e
                   JOIN patients p USING (patient_idx) LEFT JOIN series s USING (patient_idx, event_id)''')}
        described = 0
        for r in body['results']:
            for d in (r.get('binding') or {}).values():
                kind, slo, unit, value = rows[r['patient_id'], d['id']]
                self.assertEqual((d['kind'], d['unit'], d['value']), (kind, unit, value))
                self.assertEqual(self.births[r['patient_id']] + d['start'][0] * store_parity.MINUTE, slo)
                self.assertEqual(d['record_id'], d['id'].split('/')[1].split('#')[0])
                described += 1
        self.assertGreater(described, 0)
        # A derived step's own point (an Nth occurrence) is no record, and says so.
        _, body = self.served.post(requests(self.pids)['nth'])
        points = [d for r in body['results'] for d in (r.get('binding') or {}).values() if d.get('derived')]
        self.assertTrue(points)
        self.assertTrue(all(d['id'].startswith('derived-step:') for d in points))
        # D38: a gene step's point names the genetic result it comes from and the time of its first report not negative.
        _, body = self.served.post(requests(self.pids)['gene'])
        # E0d: on the served store (mentions timed from their wording, then linked) every bound result of this request is exact,
        # and an exact result carries no witness; so the witness check also reads the same shape within one year (4 results
        # `possible`, each with a witness, on the page's cohort). Every bound gene point is described; each witnessed one is timed
        # at its first report not negative.
        within_a_year = copy.deepcopy(requests(self.pids)['gene'])
        within_a_year['query']['relations'][0]['max'] = 365 * DAY
        genes = [(r.get('witness', {}).get('B'), d) for spec in (requests(self.pids)['gene'], within_a_year)
                 for r in self.served.post(spec)[1]['results']
                 for s, d in (r.get('binding') or {}).items() if s == 'B']
        self.assertTrue(genes)
        self.assertTrue(any(at is not None for at, _ in genes))
        for at, d in genes:
            self.assertTrue(d['derived'])
            self.assertEqual(d['gene_report']['kind'], 'genetic_result')
            self.assertEqual(d['id'], f"derived-step:B/own@{d['gene_report']['id']}")
            if at is not None:
                self.assertEqual(d['gene_report']['finding'], at)  # a gene point is exact: its witness is its time

    def test_refusals_are_named(self):
        good = requests(self.pids)['plain']
        window = good['windows'][self.pids[0]]
        cases = {
            'not an object': ([1], 'REQUEST_FIELDS'),
            'an extra field': ({**good, 'detail': 'full'}, 'REQUEST_FIELDS'),
            'a gap as a string': ({**good, 'query': {**good['query'], 'relations': [{**good['query']['relations'][0], 'max': '525600'}]}},
                                  'TIME_MUST_BE_WHOLE_MINUTES'),
            'a gap as a float': ({**good, 'query': {**good['query'], 'relations': [{**good['query']['relations'][0], 'max': 1.5}]}},
                                 'TIME_MUST_BE_WHOLE_MINUTES'),
            'a gap beyond any record': ({**good, 'query': {**good['query'], 'relations': [{**good['query']['relations'][0], 'max': 10 ** 12}]}},
                                        'TIME_OUT_OF_RANGE'),
            'a boolean window end': ({**good, 'windows': {self.pids[0]: {'start': 0, 'end': True}}}, 'TIME_MUST_BE_WHOLE_MINUTES'),
            'an unknown patient': ({**good, 'windows': {'X999': window}}, 'UNKNOWN_WINDOW_PATIENT'),
            'a window with extra keys': ({**good, 'windows': {self.pids[0]: {**window, 'note': 'x'}}}, 'WINDOW_MUST_BE_START_AND_END'),
            'the engine refuses the profile': ({**good, 'query': {**good['query'], 'profile': 'other'}}, 'UNSUPPORTED_PROFILE'),
            'the store refuses a factor of 1': (self.with_factor('1'), 'INVALID_FACTOR'),
            'the store refuses an unknown conditions profile': ({**good, 'conditions': {'profile': 'x', 'steps': {}}}, 'INVALID_CONDITIONS'),
            'the store leaves out letter mentions only': ({**good, 'conditions': {'profile': 'execution-store-conditions-1.3', 'steps': {},
                                                           'exclude_kinds': ['registry_entry']}}, 'EXCLUDE_KIND_UNSUPPORTED'),
            'a count span as a string': ({**requests(self.pids)['count'], 'conditions': {'profile': 'execution-store-conditions-1.1',
                                          'steps': {'A': {'count': {'at_least': 2, 'within': {'span': '1'}}}}}}, 'TIME_MUST_BE_WHOLE_MINUTES'),
            'a count that is not an object': ({**requests(self.pids)['count'], 'conditions': {'profile': 'execution-store-conditions-1.1',
                                               'steps': {'A': {'count': [2]}}}}, 'COUNT_MUST_BE_AN_OBJECT'),
            'a count span beyond any record': ({**requests(self.pids)['count'], 'conditions': {'profile': 'execution-store-conditions-1.1',
                                                'steps': {'A': {'count': {'at_least': 2, 'within': {'span': -10 ** 10}}}}}}, 'TIME_OUT_OF_RANGE'),
            'a partial flag that is a number': ({**good, 'partial': 1}, 'PARTIAL_MUST_BE_BOOLEAN'),   # D61
            'a partial flag that is a string': ({**good, 'partial': 'true'}, 'PARTIAL_MUST_BE_BOOLEAN'),
        }
        # Who refused: the server's own check before the store, or the store (or engine) by its code.
        by_store = {'UNSUPPORTED_PROFILE', 'INVALID_FACTOR', 'INVALID_CONDITIONS', 'EXCLUDE_KIND_UNSUPPORTED'}
        for name, (body, code) in cases.items():
            with self.subTest(name):
                status, answer = self.served.post(body)
                self.assertEqual((status, answer), (400, {'error': code, 'by': 'store' if code in by_store else 'server'}))
        self.assertEqual(self.served.post(b'{not json'), (400, {'error': 'MALFORMED_REQUEST'}))
        self.assertEqual(self.served.post(b'{}', 'text/plain'), (415, {'error': 'JSON_REQUIRED'}))

    def with_factor(self, factor):
        spec = json.loads(json.dumps(requests(self.pids)['rise']))
        spec['conditions']['steps']['B']['relative']['factor'] = factor
        del spec['conditions']['relaxations']
        return spec

    def test_an_unverified_match_is_described_like_a_binding(self):
        # A match the store reports beside an order-uncertain `unresolved` (D30) gets the same description as a binding.
        _, body = self.served.post(requests(self.pids)['plain'])
        bound = next(r for r in body['results'] if r.get('binding'))
        pid, step, event = bound['patient_id'], *next(iter(bound['binding'].items()))
        store = self.served.httpd.trajectory_store
        raw = {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN', 'uncertain_steps': [step],
               'unverified_match': {'certainty': 'possible', 'binding': {step: event['id']}, 'method': 'm'}, 'complete': False}
        out = store._patient(raw)
        self.assertEqual(out['unverified_match']['binding'][step], event)
        self.assertEqual(out['unverified_match']['certainty'], 'possible')
        self.assertEqual({k: v for k, v in out.items() if k != 'unverified_match'},
                         {k: v for k, v in raw.items() if k != 'unverified_match'})

    def test_the_repository_check_holds_for_other_spellings_and_other_working_trees(self):
        self.assertTrue(store_trajectory.inside_repository(ROOT / 'verification' / 'not-yet'))
        lower = Path(str(ROOT).lower())
        if lower != ROOT and lower.exists():  # a case-insensitive disk (macOS): the same directory, spelled otherwise
            self.assertTrue(store_trajectory.inside_repository(lower / 'x'))
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(store_trajectory.inside_repository(Path(tmp) / 'root'))
            (Path(tmp) / '.git').mkdir()  # another git working tree
            self.assertTrue(store_trajectory.inside_repository(Path(tmp) / 'root' / 'deeper'))

    def test_an_internal_failure_is_named_without_detail(self):
        with mock.patch.object(sc, 'match', side_effect=RuntimeError('C001 secret')):
            self.assertEqual(self.served.post(requests(self.pids)['plain']), (500, {'error': 'INTERNAL_ERROR'}))
        with mock.patch.object(sc, 'match', side_effect=ValueError('no code here')):
            self.assertEqual(self.served.post(requests(self.pids)['plain']), (500, {'error': 'INTERNAL_ERROR'}))

    def test_the_mimic_endpoints_are_unchanged_beside_it(self):
        status, body = self.served.get('/api/store/status')
        self.assertEqual(status, 200)
        self.assertFalse(body['available'])  # no MIMIC store configured here; its rules are tested in test_store_query.py

    def test_only_the_served_synthetic_cohort_is_built_and_the_build_is_removed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            relabelled = tmp / 'cohort.json'
            relabelled.write_text(json.dumps({**self.cohort, 'dataset_id': 'mimic-iv-3.1'}))
            for cohort, root, code in ((relabelled, None, 'NOT_THE_SYNTHETIC_COHORT'), (tmp / 'missing.json', None, 'NO_SYNTHETIC_COHORT'),
                                       (COHORT, ROOT / 'verification', 'STORE_ROOT_INSIDE_REPOSITORY'), (COHORT, ROOT, 'STORE_ROOT_INSIDE_REPOSITORY')):
                with self.subTest(code=code, root=root):
                    store = store_trajectory.TrajectoryStore(cohort, root).start()
                    status = store.status()
                    store.close()
                    self.assertEqual((status['available'], status['error']), (False, code))
            # A store whose patients are not the served cohort's is refused (the cohort with a patient fewer).
            fewer = tmp / 'fewer.json'
            fewer.write_text(json.dumps(self.cohort))
            store = store_trajectory.TrajectoryStore(fewer, tmp / 'root')
            real_build = store_served.build
            with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, time=None: real_build(
                    {**cohort, 'patients': cohort['patients'][:-1]}, root, link, time=time)):
                status = store.start().status()
            store.close()
            self.assertEqual((status['available'], status['error']), (False, 'STORE_NOT_THE_SERVED_COHORT'))
            # Under a chosen root outside the repository: built there, removed on close.
            store = store_trajectory.TrajectoryStore(COHORT, tmp / 'root').start()
            self.assertTrue(store.status()['available'])
            self.assertEqual(len(list((tmp / 'root').iterdir())), 1)
            store.close()
            self.assertEqual(list((tmp / 'root').iterdir()), [])
            self.assertEqual(store.status()['error'], 'STORE_CLOSED')

    # D61: `partial: true` adds the partial match beside an answer and changes nothing else.

    PARTIAL_KEYS = set(store_trajectory.PARTIAL_KEYS)

    def flagged(self, spec):
        """(the answer without the flag, the answer with it) through the endpoint."""
        status, plain = self.served.post(spec)
        self.assertEqual(status, 200, plain)
        status, flagged = self.served.post({**spec, 'partial': True})
        self.assertEqual(status, 200, flagged)
        return plain, flagged

    @staticmethod
    def without_partial(answer):
        out = {k: v for k, v in answer.items() if k not in store_trajectory.PARTIAL_KEYS and k != 'elapsed_ms'}
        out['results'] = [{k: v for k, v in r.items() if k != 'partial'} for r in answer['results']]
        return out

    def test_without_the_flag_nothing_of_the_partial_is_in_the_answer(self):
        for name, spec in requests(self.pids).items():
            with self.subTest(name):
                _, body = self.served.post(spec)
                self.assertFalse(self.PARTIAL_KEYS & set(body))
                self.assertFalse(any('partial' in r for r in body['results']))
                _, again = self.served.post({**spec, 'partial': False})
                self.assertEqual(self.without_partial(again), self.without_partial(body))
                self.assertFalse(self.PARTIAL_KEYS & set(again))

    def test_the_flag_changes_no_existing_answer(self):
        for name, spec in requests(self.pids).items():
            with self.subTest(name):
                plain, flagged = self.flagged(spec)
                self.assertEqual(self.without_partial(flagged), self.without_partial(plain))

    def test_a_partial_is_on_exactly_the_non_matches_with_a_window_of_a_request_of_two_counted_steps(self):
        for name, spec in requests(self.pids).items():
            with self.subTest(name):
                plain, flagged = self.flagged(spec)
                counted = len(spec['query']['steps'])
                have = {r['patient_id'] for r in flagged['results'] if 'partial' in r}
                want = {r['patient_id'] for r in plain['results'] if r['status'] in ('none', 'not_comparable')} if counted >= 2 else set()
                self.assertEqual(have, want)
                self.assertEqual(sum(flagged['partial_counts'][c] for c in ('part', 'nothing', 'nothing_not_comparable', 'undecided')), len(want))
                self.assertEqual(flagged['partial_steps'], [s['id'] for s in spec['query']['steps']])
                self.assertEqual(set(flagged['step_counts']), set(flagged['partial_steps']))
                self.assertEqual(flagged['partial_rule'], 'induced_subpattern_v1')
                self.assertNotIn('partial_stopped', flagged)
                self.assertLessEqual(flagged['partial_requests'], 2 ** counted - 1)

    def test_a_partial_part_is_a_real_match_with_its_binding_described(self):
        parts = []
        for name, spec in requests(self.pids).items():
            _, flagged = self.flagged(spec)
            parts += [(name, r) for r in flagged['results'] if r.get('partial', {}).get('class') == 'part']
        self.assertTrue(parts)
        for name, r in parts:
            p = r['partial']
            self.assertGreaterEqual(p['k'], 1)
            self.assertEqual(p['largest']['steps'], [s for s in p['steps'] if p['steps'][s] == 'found' and s in p['largest']['steps']])
            for step in p['largest']['steps']:
                d = p['largest']['binding'][step]
                self.assertTrue(d['id'] and (d.get('derived') or isinstance(d['start'][0], (int, float))), (name, step, d))
            self.assertIn(p['largest']['certainty'], ('exact', 'possible'))

    def test_the_main_time_is_the_main_match_only_and_the_partial_has_its_own(self):
        _, flagged = self.flagged(requests(self.pids)['plain'])
        self.assertIsInstance(flagged['partial_ms'], int)
        self.assertIsInstance(flagged['elapsed_ms'], int)

    def test_a_partial_counted_from_the_start_of_the_call_stops_at_its_deadline(self):
        from patterns import store_partial
        with mock.patch.object(store_partial, 'DEADLINE_S', 0.0):
            _, flagged = self.flagged(requests(self.pids)['plain'])
        self.assertEqual(flagged['partial_stopped'], 'DEADLINE')
        self.assertEqual(flagged['partial_stopped_level'], 1)      # no fixed steps here: the first set not asked is a single
        self.assertEqual(flagged['partial_requests'], 0)
        examined = [r['partial'] for r in flagged['results'] if 'partial' in r]
        self.assertTrue(examined)
        self.assertTrue(all(p['class'] == 'undecided' and p['stopped'] and not p['complete'] for p in examined))
        self.assertFalse(flagged['step_counts_complete'])
        self.assertEqual(flagged['partial_counts']['stopped'], len(examined))

    def test_a_refused_sub_request_is_a_named_refusal_not_a_silent_skip(self):
        real = sc.match
        calls = []

        def refuse_the_second(*args, **kw):
            calls.append(1)
            if len(calls) == 2:
                raise ValueError('INVALID_CONDITIONS: scripted')
            return real(*args, **kw)
        with mock.patch.object(sc, 'match', refuse_the_second):
            status, body = self.served.post({**requests(self.pids)['plain'], 'partial': True})
        self.assertEqual((status, body), (400, {'error': 'PARTIAL_INVALID_CONDITIONS', 'by': 'store'}))

    def test_the_server_can_leave_the_store_out(self):
        bare = Running(trajectory_store=False)
        try:
            self.assertEqual(bare.get('/api/trajectory-store/status')[1]['error'], 'STORE_NOT_CONFIGURED')
            self.assertEqual(bare.post(requests(self.pids)['plain']), (503, {'error': 'STORE_NOT_CONFIGURED'}))
        finally:
            bare.close()


NODE = os.environ.get('NODE', 'node')


def page_templates():
    """The page's nine template requests (`e3d_requests.cjs --set templates`, the page's translator run by node over the served
    cohort, as `tools/d61_measure.py` reads them); the test is skipped without node."""
    try:
        out = subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(COHORT), '--set', 'templates'],
                             check=True, capture_output=True, text=True, cwd=ROOT).stdout
    except OSError:
        raise unittest.SkipTest('node is not available')
    return json.loads(out)['cases']


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class MemoryCopyTests(unittest.TestCase):
    """D61c: the served store copies its snapshot's views into in-memory tables at the start (`STORE_MEMORY`), and each match
    first checks that the snapshot is still there. The answers are the views' whatever the copy's row order; a copy that loses
    a row is seen; a snapshot above the row cap is served from its views; a removed snapshot fails a match uncoded; a failed copy
    closes the store. Each store opens a copy of one snapshot built here (its build is the real one, done once), so the tests
    differ only in how the copy is made. The copies share one snapshot id, which keys the narrowing's, the simplification's and
    the coded sources' caches, so those caches are emptied before each store starts and before it answers (`cold`): every store
    computes its ranges, facts and sources from its own tables (code review, F1), and the tests check that it did."""

    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(ROOT / 'tools'))
        import d61_measure
        cls.d61 = d61_measure
        cls.cases = page_templates()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cohort = json.loads(COHORT.read_text())
        cls.snapshot = store_served.build(cohort, cls.root / 'built', store_trajectory.STORE_LINK, time=store_trajectory.STORE_TIME)
        views = cls.started('views', STORE_MEMORY=False)
        try:
            cls.views = cls.answers(views)
            cls.rows = sum(views._store.query(f'SELECT count(*) FROM {name}')[0][0] for name in es.TABLES)
            cls.events = views._store.query('SELECT count(*) FROM events')[0][0]
            cls.view_status = views.status()
            cls.view_reads = views.d61c_reads
            # an event a template binds, for the planted drop (iii)
            cls.bound = next((r['patient_id'], d['id']) for answer in cls.raw.values() for r in answer['results']
                             for d in (r.get('binding') or {}).values() if not d.get('derived'))
        finally:
            views.close()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    @staticmethod
    def cold():
        """Empty the per-snapshot caches of the narrowing (`index_hull`), the simplification (`index_simplify`) and the coded
        sources (`store_conditions_coded`), so the next store reads its own tables (the modules themselves are not changed)."""
        import index_hull
        import index_simplify
        from patterns import store_conditions_coded as scc
        index_hull.clear_cache()
        index_hull._CACHE['known'] = None   # `clear_cache` leaves it
        index_simplify.clear_cache()
        scc._SOURCES.clear()

    @staticmethod
    def reads():
        """What the caches hold and how many facts queries ran so far: (facts queries, hull ranges, coded sources)."""
        import index_hull
        import index_simplify
        from patterns import store_conditions_coded as scc
        return index_simplify.CALLS['facts_queries'], len(index_hull._CACHE['ranges']), len(scc._SOURCES)

    def assertReadItsOwnTables(self, store):
        """The store's start and its answers ran the facts queries and filled the hull ranges and the coded sources themselves."""
        facts, ranges, sources = store.d61c_reads
        self.assertGreater(facts, 0, 'the facts were read from this store')
        self.assertGreater(ranges, 0, 'the hull ranges were computed on this store')
        self.assertGreater(sources, 0, 'the coded sources were read from this store')

    @classmethod
    def started(cls, name, copy_sql=None, **constants):
        """A started `TrajectoryStore` over a copy of the snapshot built once, with `store_trajectory`'s constants and its copy
        statement (`_copy_sql`) patched for the start only."""
        built = cls.snapshot

        def from_built(cohort, root, link=None, time=None):
            return Path(shutil.copytree(built, Path(root) / built.name))
        patches = [mock.patch.object(store_served, 'build', from_built)]
        patches += [mock.patch.object(store_trajectory, k, v) for k, v in constants.items()]
        if copy_sql is not None:
            patches.append(mock.patch.object(store_trajectory, '_copy_sql', copy_sql))
        store = store_trajectory.TrajectoryStore(COHORT, cls.root / name)
        cls.cold()
        with contextlib.ExitStack() as stack:
            for p in patches:
                stack.enter_context(p)
            store.start().status()  # waits for the start, inside the patches
        return store

    @classmethod
    def answers(cls, store):
        """{template: (the answer's `result_sha256` without the partial, its `partial_digest`, `partial_requests`, stopped)} with
        `partial: true` at the template's own budget, the deadline lifted so that no load can stop a partial; a refusal by code."""
        from patterns import store_partial
        out, cls.raw = {}, {}
        cls.cold()
        facts = cls.reads()[0]
        with mock.patch.object(store_partial, 'DEADLINE_S', 1e9):
            for case in cls.cases:
                try:
                    answer = store.match({**cls.d61.spec_of(case), 'partial': True})
                except store_trajectory.RequestError as error:
                    out[case['name']] = ('refused', str(error))
                    continue
                cls.raw[case['name']] = answer
                out[case['name']] = (cls.d61.result_sha256(cls.d61.strip_partial(answer)), cls.d61.partial_digest(answer),
                                     answer.get('partial_requests'), answer.get('partial_stopped'))
        now = cls.reads()
        store.d61c_reads = (now[0] - facts, now[1], now[2])   # all from this store: the caches were emptied before it answered
        return out

    @staticmethod
    def catalogue(store):
        views = {v for v, in store._store.query('SELECT view_name FROM duckdb_views() WHERE NOT internal')}
        tables = {t for t, in store._store.query('SELECT table_name FROM duckdb_tables() WHERE NOT internal AND NOT temporary')}
        return views, tables

    def test_a_started_store_holds_its_tables_in_memory_and_no_view(self):
        store = self.started('memory')
        self.addCleanup(store.close)
        status = store.status()
        self.assertTrue(status['available'], status)
        self.assertEqual(self.catalogue(store), (set(), set(es.TABLES)))
        self.assertEqual(status['memory_tables'], len(es.TABLES))
        self.assertIsInstance(status['memory_s'], float)
        self.assertNotIn('memory_skipped', status)
        self.assertLessEqual(self.rows, store_trajectory.MEMORY_MAX_ROWS)  # the page cohort is copied
        # the views' store says it copied nothing
        self.assertEqual(self.view_status['memory_tables'], 0)
        self.assertNotIn('memory_skipped', self.view_status)

    def test_the_page_templates_answer_the_same_from_the_views_the_copy_and_a_shuffled_copy(self):
        self.assertEqual(len(self.views), 9, sorted(self.views))
        self.assertIn('graph, stated findings', self.views)
        self.assertFalse([n for n, a in self.views.items() if a[0] == 'refused'])
        self.assertFalse([n for n, a in self.views.items() if a[3]], 'no partial stops with the deadline lifted')
        self.assertTrue(any(a[2] for a in self.views.values()), 'some template asks sub-requests')
        self.assertTrue(all(x > 0 for x in self.view_reads), self.view_reads)
        real = store_trajectory._copy_sql

        def shuffled(name):
            return f'SELECT setseed(0.42); {real(name)} ORDER BY hash(random())'
        memory, shuffle = self.started('memory'), self.started('shuffle', copy_sql=shuffled)
        self.addCleanup(memory.close)
        self.addCleanup(shuffle.close)
        order = 'SELECT patient_idx, event_id FROM events LIMIT 200'
        self.assertNotEqual(memory._store.query(order), shuffle._store.query(order), 'the shuffled copy is in another order')
        for name, store in (('memory', memory), ('shuffle', shuffle)):
            with self.subTest(name):
                self.assertEqual(store.status()['memory_tables'], len(es.TABLES))
                self.assertEqual(self.answers(store), self.views)
                self.assertReadItsOwnTables(store)

    def test_a_copy_that_drops_one_row_of_events_answers_otherwise(self):
        real = store_trajectory._copy_sql
        pid, eid = (x.replace("'", "''") for x in self.bound)

        def dropped(name):
            if name != 'events':
                return real(name)
            return f"{real(name)} WHERE NOT (event_id = '{eid}' AND patient_idx = (SELECT patient_idx FROM patients WHERE patient_id = '{pid}'))"
        store = self.started('dropped', copy_sql=dropped)
        self.addCleanup(store.close)
        self.assertEqual(store.status()['memory_tables'], len(es.TABLES))
        self.assertEqual(store._store.query('SELECT count(*) FROM events')[0][0], self.events - 1)
        self.assertNotEqual(self.answers(store), self.views)
        self.assertReadItsOwnTables(store)

    def test_a_snapshot_above_the_row_cap_is_served_from_its_views_with_the_same_answers(self):
        store = self.started('capped', MEMORY_MAX_ROWS=self.rows - 1)
        self.addCleanup(store.close)
        status = store.status()
        self.assertTrue(status['available'], status)
        self.assertEqual((status['memory_tables'], status['memory_skipped']), (0, 'STORE_TOO_LARGE'))
        self.assertEqual(self.catalogue(store), (set(es.TABLES), set()))
        self.assertEqual(self.answers(store), self.views)
        self.assertReadItsOwnTables(store)

    def test_a_removed_snapshot_fails_a_match_on_a_copied_store_uncoded(self):
        store = self.started('removed')
        self.addCleanup(store.close)
        self.assertEqual(store.status()['memory_tables'], len(es.TABLES))
        spec = {**self.d61.spec_of(next(c for c in self.cases if c['name'] == 'graph, stated findings')), 'partial': True}
        self.assertIn('results', store.match(spec))
        (store._store.path / 'manifest.json').unlink()
        with self.assertRaises(FileNotFoundError) as caught:  # without the check the copy would still answer
            store.match(spec)
        self.assertNotIsInstance(caught.exception, (store_trajectory.RequestError, store_trajectory.Unavailable))
        with self.assertRaises(FileNotFoundError):
            store.match({k: v for k, v in spec.items() if k != 'partial'})

    def test_a_failed_copy_closes_the_store_and_fails_its_start(self):
        import duckdb
        real, opened, open_store = store_trajectory._copy_sql, [], es.open_store

        def planted(name):
            if name == 'event_evidence':  # midway: two tables copied, the rest still views
                raise RuntimeError('planted')
            return real(name)

        def recorded(*args, **kwargs):
            opened.append(open_store(*args, **kwargs))
            return opened[-1]
        with mock.patch.object(es, 'open_store', recorded):
            store = self.started('failed', copy_sql=planted)
        self.addCleanup(store.close)
        status = store.status()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_BUILD_FAILED'))
        self.assertEqual(len(opened), 1)
        with self.assertRaises(duckdb.ConnectionException):
            opened[0].db.execute('SELECT 1')
        self.assertEqual(list((self.root / 'failed').iterdir()), [], 'the failed start removed its build')


if __name__ == '__main__':
    unittest.main()
