"""W5 on the served path: the clock conversion and the request check of step durations, the index narrowing's refusal of an
end-read hidden step, `index_simplify`'s three gates, and, on the page cohort, a widened end-read step (review finding 1) and a
partial whose end-read user step has the hidden step's concept and occurrence (review finding 2).

Tests that read the generated cohort skip without it (CI generates it first); tests that build a store skip without DuckDB.
"""
from __future__ import annotations

import copy
import importlib.util
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
for p in (str(ROOT), str(HERE)):
    if p not in sys.path:
        sys.path.insert(0, p)

import store_parity  # noqa: E402
import store_trajectory as st  # noqa: E402

HAVE_DUCKDB = importlib.util.find_spec('duckdb') is not None
DAY = 1440
YEAR = 365 * DAY
H = '@index_start'
PROFILE = 'trajectory-graph-1.0'
CODED = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}


def after(rid, a, b, lo=None, hi=None, fp=None, tp=None):
    r = {'id': rid, 'kind': 'after', 'from': a, 'to': b}
    r.update({k: v for k, v in (('min', lo), ('max', hi), ('from_point', fp), ('to_point', tp)) if v is not None})
    return r


def q(steps, relations, relaxations=(), budget='0'):
    return {'profile': PROFILE, 'scope': 'any', 'search_budget': 1000, 'steps': steps, 'relations': relations,
            'relaxations': list(relaxations), 'budget': budget}


class ClockTests(unittest.TestCase):
    """`store_parity.to_micros` converts a step's duration bounds, and `check_request` checks them in whole minutes; both are
    byte-identical without a duration."""

    def test_to_micros_converts_durations_and_leaves_everything_else_as_before(self):
        query = q([{'id': 'A', 'concept': 'x', 'duration': {'min': 3, 'max': 90 * DAY}}, {'id': 'B', 'concept': 'y'}],
                  [after('r', 'A', 'B', 0, 7 * DAY, fp='end')])
        out = store_parity.to_micros(query)
        self.assertEqual(out['steps'][0]['duration'], {'min': 3 * store_parity.MINUTE, 'max': 90 * DAY * store_parity.MINUTE})
        self.assertEqual(out['relations'][0]['max'], 7 * DAY * store_parity.MINUTE)
        self.assertEqual(query['steps'][0]['duration'], {'min': 3, 'max': 90 * DAY})        # the request given is untouched
        plain = q([{'id': 'A', 'concept': 'x'}], [])
        self.assertEqual(store_parity.to_micros(plain), plain)
        # a malformed duration or step list is left for the engine to refuse by name
        for steps in ([{'id': 'A', 'concept': 'x', 'duration': 5}], [{'id': 'A', 'concept': 'x', 'duration': {'min': 'a'}}], 'x', [3]):
            self.assertEqual(store_parity.to_micros({**plain, 'steps': steps})['steps'], steps)
        self.assertNotIn('steps', store_parity.to_micros({'relations': []}))

    def test_check_request_wants_durations_in_whole_minutes(self):
        windows = {'P1': {'start': 0, 'end': 10}}
        for d in ({'min': 1.5}, {'max': True}, {'min': '3'}, {'max': None}):
            spec = {'query': q([{'id': 'A', 'concept': 'x', 'duration': d}], []), 'windows': windows}
            with self.subTest(d=d), self.assertRaises(st.RequestError) as caught:
                st.check_request(spec, {'P1'})
            self.assertEqual(str(caught.exception), 'TIME_MUST_BE_WHOLE_MINUTES')
        with self.assertRaises(st.RequestError) as caught:
            st.check_request({'query': q([{'id': 'A', 'concept': 'x', 'duration': {'max': 10 ** 15}}], []), 'windows': windows}, {'P1'})
        self.assertEqual(str(caught.exception), 'TIME_OUT_OF_RANGE')
        for d in ({'min': 0}, {'min': -1}, {'max': 5}, 7, [1]):    # the engine refuses what is not a duration (INVALID_DURATION)
            st.check_request({'query': q([{'id': 'A', 'concept': 'x', 'duration': d}], []), 'windows': windows}, {'P1'})


class HiddenStepTests(unittest.TestCase):
    """A hidden index step may not be end-read: INDEX_END_UNSUPPORTED, before any SQL."""

    def test_an_end_read_hidden_step_is_refused_by_name(self):
        import index_hull as hull
        index = {'rule': 'index_anchor_v1', 'start': {'step': H, 'offset': 0}, 'end': {'step': H, 'offset': YEAR}}
        steps = [{'id': 'B', 'concept': 'seizure'}, {'id': H, 'concept': 'antiseizure', 'occurrence': 'first'}]
        for query in (q(steps, [after('r', H, 'B', 0, 30 * DAY, fp='end')]),
                      q(steps, [after('r', 'B', H, 0, None, tp='end')]),
                      q([steps[0], {**steps[1], 'duration': {'min': 0}}], [])):
            with self.subTest(query=query['relations']), self.assertRaises(hull.IndexRefused) as caught:
                hull.hidden_steps(query, None, index)
            self.assertEqual(caught.exception.code, 'INDEX_END_UNSUPPORTED')
        self.assertEqual(hull.hidden_steps(q(steps, [after('r', H, 'B', 0, 30 * DAY, fp='start')]), None, index),
                         {H: ('antiseizure', 1, False)})
        # an end-read user step beside the hidden step is answered
        self.assertEqual(hull.hidden_steps(q([{**steps[0], 'duration': {'min': 0}}, steps[1]], []), None, index),
                         {H: ('antiseizure', 1, False)})


@unittest.skipUnless(HAVE_DUCKDB, 'needs DuckDB')
@unittest.skipUnless(st.COHORT.is_file(), 'needs the generated cohort (CI generates it first)')
class ServedTests(unittest.TestCase):
    """On the page cohort, through `TrajectoryStore.match`."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='w5-served-')
        cls.server = st.TrajectoryStore(root=cls.tmp.name).start()
        cls.server._wait()
        cls.windows = {pid: {'start': 0, 'end': 18 * YEAR} for pid in cls.server.births}

    @classmethod
    def tearDownClass(cls):
        cls.server.close()
        cls.tmp.cleanup()

    def simplify(self, query, index):
        import index_hull as hull
        import index_simplify as isx
        store = self.server._wait()
        sent = store_parity.to_micros(query)
        micros = {pid: {'start': self.server.births[pid], 'end': self.server.births[pid] + w['end'] * st.MINUTE}
                  for pid, w in self.windows.items()}
        micros, _, found = hull.narrow(store, sent, None, index, micros, st.MINUTE)
        return isx.simplify(store, sent, None, index, micros, found)['record']

    INDEX = {'rule': 'index_anchor_v1', 'start': {'step': H, 'offset': 0}, 'end': {'step': H, 'offset': 10 * YEAR}}

    def test_c1_drops_only_a_relation_between_starts(self):
        import index_simplify as isx
        steps = [{'id': 'A', 'concept': 'valproate'}, {'id': H, 'concept': 'antiseizure', 'occurrence': 'first'}]
        starts = q(steps, [after('index:scope-start:A', H, 'A', 0)])
        self.assertEqual(self.simplify(starts, self.INDEX)['dropped'], ['index:scope-start:A'])
        ended = q(steps, [after('index:scope-start:A', H, 'A', 0, tp='end')])
        self.assertEqual(self.simplify(ended, self.INDEX)['dropped'], [])
        with mock.patch.object(isx, '_DEFECT', 'simplify_drops_end_relation'):
            self.assertEqual(self.simplify(ended, self.INDEX)['dropped'], ['index:scope-start:A'])

    def test_c2_never_merges_into_an_end_read_user_step(self):
        import index_simplify as isx
        steps = [{'id': 'A', 'concept': 'valproate', 'occurrence': 'first'}, {'id': 'B', 'concept': 'seizure'},
                 {'id': H, 'concept': 'valproate', 'occurrence': 'first'}]
        scope = [after('index:scope-start:A', H, 'A', 0), after('index:scope-start:B', H, 'B', 0)]
        self.assertEqual(self.simplify(q(steps, [*scope, after('r', 'A', 'B', 0, 7 * DAY)]), self.INDEX)['merged'], {H: 'A'})
        ended = q(steps, [*scope, after('r', 'A', 'B', 0, 7 * DAY, fp='end')])
        self.assertEqual(self.simplify(ended, self.INDEX)['merged'], {})
        lasting = q([{**steps[0], 'duration': {'min': 30 * DAY}}, *steps[1:]], [*scope, after('r', 'A', 'B', 0)])
        self.assertEqual(self.simplify(lasting, self.INDEX)['merged'], {})
        with mock.patch.object(isx, '_DEFECT', 'merge_into_ended'):
            self.assertEqual(self.simplify(ended, self.INDEX)['merged'], {H: 'A'})

    def test_c3_does_not_fire_when_a_relation_touching_the_hidden_step_names_an_end(self):
        import index_simplify as isx
        steps = [{'id': 'A', 'concept': 'antiseizure'}, {'id': 'B', 'concept': 'seizure'}, {'id': H, 'concept': 'seizure', 'occurrence': 'first'}]
        starts = q(steps, [after('index:scope-start:A', H, 'A', 0), after('index:scope-start:B', H, 'B', 0)])
        self.assertIsNotNone(self.simplify(starts, self.INDEX)['existential'])
        ended = q(steps, [after('index:scope-start:A', H, 'A', 0, tp='end'), after('index:scope-start:B', H, 'B', 0)])
        self.assertIsNone(self.simplify(ended, self.INDEX)['existential'])
        with mock.patch.object(isx, '_DEFECT', 'simplify_drops_end_relation'):
            self.assertIsNotNone(self.simplify(ended, self.INDEX)['existential'])

    def test_an_end_read_hidden_step_is_refused_on_the_served_path(self):
        query = q([{'id': 'B', 'concept': 'seizure'}, {'id': H, 'concept': 'antiseizure', 'occurrence': 'first'}],
                  [after('r', H, 'B', 0, 30 * DAY, fp='end'), after('index:scope-start:B', H, 'B', 0)])
        with self.assertRaises(ValueError) as caught:
            self.server.match({'query': query, 'windows': self.windows, 'index': self.INDEX})
        self.assertEqual(st.refusal_code(caught.exception), 'INDEX_END_UNSUPPORTED')

    def test_a_widened_end_read_step_is_answered(self):
        """Review finding 1, the page's own shape: "as any drug in the same class" on a stopped medicine."""
        widen = [{'id': 'w', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'sodium_channel_blocker'}]
        query = q([{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'seizure'}],
                  [after('r', 'A', 'B', 0, 30 * DAY, fp='end')], widen, budget='1')
        for extra in ({}, {'conditions': CODED}):
            with self.subTest(coded=bool(extra)):
                answer = self.server.match({'query': copy.deepcopy(query), 'windows': self.windows, **extra})
                self.assertTrue(answer['results'])
                self.assertNotIn('error', answer)

    def test_a_partial_counts_an_end_read_step_identical_to_the_hidden_step(self):
        """Review finding 2: index the first valproate record; the first valproate course stopped, then a seizure within 7
        days. The end-read step is not the period's own event, so some patient has a part and the step is counted; fixing it
        (the plant) gives none."""
        from patterns import store_partial
        query = q([{'id': 'A', 'concept': 'valproate', 'occurrence': 'first'}, {'id': 'B', 'concept': 'seizure'},
                   {'id': H, 'concept': 'valproate', 'occurrence': 'first'}],
                  [after('r', 'A', 'B', 0, 7 * DAY, fp='end'), after('index:scope-start:A', H, 'A', 0),
                   after('index:scope-start:B', H, 'B', 0)])
        spec = {'query': query, 'windows': self.windows, 'index': self.INDEX, 'partial': True}
        fixed = self.server.match(copy.deepcopy(spec))
        with mock.patch.object(store_partial, '_DEFECT', 'anchor_identical_ended'):
            planted = self.server.match(copy.deepcopy(spec))
        self.assertGreater(fixed['partial_counts']['part'], 0, fixed['partial_counts'])
        self.assertIn('A', fixed['step_counts'])
        self.assertEqual(planted['partial_counts']['part'], 0, planted['partial_counts'])
        self.assertNotIn('A', planted['step_counts'])


if __name__ == '__main__':
    unittest.main()
