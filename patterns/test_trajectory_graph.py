"""Trajectory-graph profile: semantics, decision methods, budgets and the exhaustive reference."""
from collections import Counter
import contextlib
from copy import deepcopy
from dataclasses import replace
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import random
import sys
import time
import unittest
from unittest import mock

from . import trajectory_graph as tg
from . import trajectory_graph_reference as ref
from . import trajectory_graph_worlds as worlds


def query(steps, relations=(), **extra):
    return {'profile': tg.PROFILE_ID, 'steps': list(steps), 'relations': list(relations), **extra}


def patient(events, window=(0, 1000), pid='P1'):
    return {'patient_id': pid, 'window': None if window is None else {'start': window[0], 'end': window[1]},
            'events': list(events)}


def event(eid, concept, start, end=None, *more):
    out = {'id': eid, 'concepts': [concept, *more], 'start': list(start)}
    if end is not None:
        out['end'] = list(end)
    return out


SEQUENCE = query([{'id': 'A', 'concept': 'febrile_seizure', 'occurrence': 'first'},
                  {'id': 'B', 'concept': 'blocker'},
                  {'id': 'C', 'concept': 'rise'}],
                 [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 365},
                  {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 0, 'max': 60}])


class SemanticsTests(unittest.TestCase):
    def test_a_sequence_with_exact_times_is_an_exact_match(self):
        p = patient([event('a', 'febrile_seizure', (100, 100)), event('b', 'blocker', (200, 200)),
                     event('c', 'rise', (230, 230))])
        result = tg.match(SEQUENCE, p)
        self.assertEqual(result['status'], 'exact')
        self.assertEqual(result['binding'], {'A': 'a', 'B': 'b', 'C': 'c'})
        self.assertEqual(result['method'], 'forest_arc_consistency')

    def test_uncertain_times_that_only_some_choices_satisfy_are_possible(self):
        # The rise is known only to fall in [200, 300]; it is within 60 days of the blocker
        # for some times in that range and not for others.
        p = patient([event('a', 'febrile_seizure', (100, 100)), event('b', 'blocker', (200, 200)),
                     event('c', 'rise', (200, 300))])
        result = tg.match(SEQUENCE, p)
        self.assertEqual(result['status'], 'possible')
        self.assertEqual(result['method'], 'point_forest_intervals')
        self.assertLessEqual(result['witness']['C'] - result['witness']['B'], 60)

    def test_first_occurrence_binds_only_the_earliest_event(self):
        p = patient([event('a1', 'febrile_seizure', (10, 10)), event('a2', 'febrile_seizure', (150, 150)),
                     event('b', 'blocker', (500, 500)), event('c', 'rise', (520, 520))])
        # Only a2 is within a year of b, but A is the first febrile seizure.
        self.assertEqual(tg.match(SEQUENCE, p)['status'], 'none')
        anyq = deepcopy(SEQUENCE)
        anyq['steps'][0]['occurrence'] = 'any'
        self.assertEqual(tg.match(anyq, p)['binding']['A'], 'a2')

    def test_during_uses_the_exposure_end_and_its_grace(self):
        q = query([{'id': 'M', 'concept': 'blocker'}, {'id': 'R', 'concept': 'rise'}],
                  [{'id': 'MR', 'kind': 'during', 'from': 'M', 'to': 'R', 'grace': 10}])
        exposure = event('m', 'blocker', (100, 100), (200, 200))
        self.assertEqual(tg.match(q, patient([exposure, event('r', 'rise', (205, 205))]))['status'], 'exact')
        self.assertEqual(tg.match(q, patient([exposure, event('r', 'rise', (215, 215))]))['status'], 'none')
        ongoing = event('m', 'blocker', (100, 100), (150, None))
        # An ongoing exposure may still be running at 400, but need not be.
        self.assertEqual(tg.match(q, patient([ongoing, event('r', 'rise', (400, 400))]))['status'], 'possible')

    def test_scope_and_anchors_are_unary_constraints(self):
        q = query([{'id': 'A', 'concept': 'x'}],
                  [{'id': 'SA', 'kind': 'after', 'from': 'START', 'to': 'A', 'min': 0, 'max': 30}], scope='within')
        self.assertEqual(tg.match(q, patient([event('a', 'x', (110, 120))], (100, 200)))['status'], 'exact')
        self.assertEqual(tg.match(q, patient([event('a', 'x', (120, 140))], (100, 200)))['status'], 'possible')
        self.assertEqual(tg.match(q, patient([event('a', 'x', (90, 95))], (100, 200)))['status'], 'none')

    def test_no_index_window_excludes_the_patient(self):
        self.assertEqual(tg.match(SEQUENCE, patient([], None))['status'], 'excluded')

    def test_relaxation_is_cost_ordered_and_stops_at_the_first_match(self):
        q = deepcopy(SEQUENCE)
        q['relaxations'] = [
            {'id': 'wider-gap', 'kind': 'extend_max', 'cost': '0.25', 'relation': 'BC', 'max': 90},
            {'id': 'any-seizure', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'seizure'}]
        q['budget'] = 1
        p = patient([event('a', 'seizure', (100, 100)), event('b', 'blocker', (200, 200)),
                     event('c', 'rise', (280, 280))])
        result = tg.match(q, p)
        self.assertEqual((result['status'], result['relaxations'], result['cost']),
                         ('relaxed', ['wider-gap', 'any-seizure'], '0.75'))
        self.assertEqual(result['certainty'], 'exact')
        q['budget'] = '0.5'
        self.assertEqual(tg.match(q, p)['status'], 'none')


class SharedTimeTests(unittest.TestCase):
    """One event bound to two steps, or two events naming one variable, has one time."""
    TWICE = [{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'x'}]

    def test_one_event_cannot_take_two_times_for_two_steps(self):
        # The only x is known to fall in [0, 100]. Taking it at 0 for A and at 100 for B
        # would satisfy the gap, but it happened once: B - A is 0, never 5 or more.
        q = query(self.TWICE, [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 5}])
        for e in (event('e', 'x', (0, 100)), event('e', 'x', (0, 100), (100, 200))):
            with self.subTest(point='end' not in e):
                self.assertEqual(tg.match(q, patient([e])), {'patient_id': 'P1', 'status': 'none', 'complete': True})
                self.assertIsNone(ref.classify(q, patient([e])))
        # With a second x the steps can take one each.
        result = tg.match(q, patient([event('e', 'x', (0, 100)), event('f', 'x', (50, 60))]))
        self.assertEqual((result['status'], result['binding']), ('possible', {'A': 'e', 'B': 'f'}))

    def test_terms_on_one_variable_differ_by_exactly_zero(self):
        # B starts 0 to 0 days after A: always true of one event, however uncertain its time.
        q = query(self.TWICE, [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 0}])
        self.assertEqual(tg.match(q, patient([event('e', 'x', (0, 100))]))['status'], 'exact')
        # An exposure ends at or after it starts, so a step during itself always holds.
        q = query(self.TWICE, [{'id': 'AB', 'kind': 'during', 'from': 'A', 'to': 'B'}])
        self.assertEqual(tg.match(q, patient([event('e', 'x', (0, 50), (10, 80))]))['status'], 'exact')

    def test_events_that_name_one_variable_share_its_time(self):
        q = query([{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}],
                  [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 0}])
        a, b = event('a', 'x', (0, 100)), event('b', 'y', (40, 60))
        self.assertEqual(tg.match(q, patient([a, b]))['status'], 'possible')
        shared = [{**a, 'start_var': 'onset'}, {**b, 'start_var': 'onset'}]
        self.assertEqual(tg.match(q, patient(shared))['status'], 'exact')
        q['relations'][0].update(min=5, max=None)
        del q['relations'][0]['max']
        self.assertEqual(tg.match(q, patient([a, b]))['status'], 'possible')
        self.assertEqual(tg.match(q, patient(shared))['status'], 'none')

    def test_a_shared_variable_lies_in_every_range_that_names_it(self):
        # a alone could be in the first 30 days; b says their shared time is 40 to 60.
        q = query([{'id': 'A', 'concept': 'x'}], [{'id': 'SA', 'kind': 'after', 'from': 'START', 'to': 'A', 'max': 30}])
        a, b = event('a', 'x', (0, 100)), event('b', 'y', (40, 60))
        self.assertEqual(tg.match(q, patient([a, b]))['status'], 'possible')
        self.assertEqual(tg.match(q, patient([{**a, 'start_var': 'v'}, {**b, 'start_var': 'v'}]))['status'], 'none')

    def test_an_exposure_orders_the_variables_it_names(self):
        # p and r are a dose's start and stop, recorded as points; the exposure m names the
        # same two times, so r is never before p, even if no step is bound to m.
        q = query([{'id': 'P', 'concept': 'x'}, {'id': 'R', 'concept': 'y'}],
                  [{'id': 'PR', 'kind': 'after', 'from': 'P', 'to': 'R', 'min': 0}])
        p, r = event('p', 'x', (0, 50)), event('r', 'y', (10, 60))
        m = {**event('m', 'z', (0, 50), (10, 60)), 'start_var': 'on', 'end_var': 'off'}
        self.assertEqual(tg.match(q, patient([p, r, m]))['status'], 'possible')
        linked = [{**p, 'start_var': 'on'}, {**r, 'start_var': 'off'}, m]
        self.assertEqual(tg.match(q, patient(linked))['status'], 'exact')
        self.assertEqual(ref.classify(q, patient(linked)), 'exact')

    def test_a_forest_binding_that_shares_a_variable_is_checked_jointly(self):
        # The interval programme over a forest of point steps takes each step's time
        # independently, and arc consistency relates only adjacent steps. A and B, either side
        # of C, both bind e, at 40 and at 100, which e cannot be; the joint check refuses
        # that, and search finds f for A. Without f nothing matches.
        q = query([{'id': 'A', 'concept': 'x'}, {'id': 'C', 'concept': 'y'}, {'id': 'B', 'concept': 'x'}],
                  [{'id': 'AC', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 10},
                   {'id': 'CB', 'kind': 'after', 'from': 'C', 'to': 'B', 'min': 10}])
        e, f, g = event('e', 'x', (0, 100)), event('f', 'x', (0, 10)), event('g', 'y', (50, 50))
        p = patient([e, f, g])
        decision = tg.decide(q, tg.Times(tg.events_of(p), p['window']), (), 10_000)['possible']
        self.assertEqual((decision['method'], tg._binding_ids(decision['binding'])),
                         ('bounded_backtracking', {'A': 'f', 'B': 'e', 'C': 'g'}))
        self.assertEqual(tg.match(q, patient([e, g]))['status'], 'none')
        # Here the programme's binding e, e, f is consistent, and the check confirms it.
        q = query([{'id': s, 'concept': 'x'} for s in 'ABC'],
                  [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 0},
                   {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 20, 'max': 30}])
        p = patient([event('e', 'x', (0, 100)), event('f', 'x', (95, 100))])
        result = tg.match(q, p)
        self.assertEqual((result['status'], result['method'], result['binding']),
                         ('possible', 'point_forest_intervals_checked', {'A': 'e', 'B': 'e', 'C': 'f'}))
        self.assertEqual(result['witness']['A'], result['witness']['B'])
        self.assertTrue(20 <= result['witness']['C'] - result['witness']['B'] <= 30)
        self.assertTrue(ref.binding_reaches(q, p, (), result['binding'], 'possible'))


class ExampleTests(unittest.TestCase):
    def test_the_committed_example_shows_each_outcome(self):
        root = tg.Path(__file__).resolve().parents[1] / 'examples/trajectory-graph'
        q = json.loads((root / 'query.json').read_text())
        patients = json.loads((root / 'patients.json').read_text())
        results = {r['patient_id']: r for r in tg.run(q, patients)['results']}
        self.assertEqual({pid: r['status'] for pid, r in results.items()},
                         {'P1': 'exact', 'P2': 'possible', 'P3': 'relaxed', 'P4': 'none', 'P5': 'excluded'})
        self.assertEqual(results['P3']['relaxations'], ['A-as-any-seizure', '60-days-after-stopping'])
        self.assertEqual([ref.match(q, p)['status'] for p in patients], [results[p['patient_id']]['status'] for p in patients])


class DecisionMethodTests(unittest.TestCase):
    def test_a_large_tree_is_decided_without_search(self):
        """Six steps with 300 candidates each: 300^6 bindings, decided by propagation alone."""
        rng = random.Random(7)
        steps = [{'id': s, 'concept': s} for s in 'ABCDEF']
        relations = [{'id': f'{a}{b}', 'kind': 'after', 'from': a, 'to': b, 'min': 5, 'max': 40}
                     for a, b in ('AB', 'AC', 'BD', 'BE', 'CF')]
        events = [event(f'{s}{i}', s, (t, t + rng.randint(0, 6)))
                  for s in 'ABCDEF' for i, t in enumerate(sorted(rng.sample(range(0, 20000), 300)))]
        q, p = query(steps, relations, search_budget=1), patient(events, (0, 30000))
        started = time.perf_counter()
        result = tg.match(q, p)
        self.assertLess(time.perf_counter() - started, 20)
        self.assertIn(result['status'], ('exact', 'possible'))
        self.assertIn(result['method'], ('forest_arc_consistency', 'point_forest_intervals'))
        self.assertTrue(result['complete'])
        self.assertTrue(ref.binding_reaches(q, p, (), result['binding'], result['status']))

    def test_a_cycle_falls_back_to_bounded_search(self):
        q = query([{'id': s, 'concept': 'x'} for s in 'ABC'],
                  [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 1, 'max': 5},
                   {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 1, 'max': 5},
                   {'id': 'AC', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 1, 'max': 10}])
        p = patient([event(f'e{i}', 'x', (i * 3, i * 3)) for i in range(6)])
        result = tg.match(q, p)
        self.assertEqual((result['status'], result['method']), ('exact', 'bounded_backtracking'))

    def test_an_exhausted_budget_is_unresolved_never_a_non_match(self):
        # A cycle with no solution: B and C must each be 1-2 after A and 10 apart. With exact
        # times arc consistency proves that alone; with wide uncertain ranges every pair is
        # plausible, so only the joint test can, binding by binding.
        q = query([{'id': s, 'concept': 'x'} for s in 'ABC'],
                  [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 1, 'max': 2},
                   {'id': 'AC', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 1, 'max': 2},
                   {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 10, 'max': 10}],
                  search_budget=50,
                  relaxations=[{'id': 'loose', 'kind': 'extend_max', 'cost': 1, 'relation': 'AC', 'max': 20}], budget=1)
        p = patient([event(f'e{i}', 'x', (i, i + 500)) for i in range(15)])
        result = tg.match(q, p)
        self.assertEqual((result['status'], result['reason']), ('unresolved', 'SEARCH_BUDGET_EXHAUSTED'))
        self.assertFalse(result['complete'])
        self.assertEqual(result['relaxed_match']['relaxations'], ['loose'])
        q['search_budget'] = 1_000_000
        self.assertEqual(tg.match(q, p)['status'], 'relaxed')
        q['relaxations'] = []
        self.assertEqual(tg.match(q, p), {'patient_id': 'P1', 'status': 'none', 'complete': True})

    def test_arc_consistency_alone_refutes_a_contradictory_cycle_on_exact_times(self):
        q = query([{'id': s, 'concept': 'x'} for s in 'ABC'],
                  [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 1, 'max': 2},
                   {'id': 'AC', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 1, 'max': 2},
                   {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 10, 'max': 10}], search_budget=1)
        p = patient([event(f'e{i}', 'x', (i, i)) for i in range(40)])
        self.assertEqual(tg.match(q, p), {'patient_id': 'P1', 'status': 'none', 'complete': True})
        decision = tg.decide(q, tg.Times(tg.events_of(p), p['window']), (), 1)
        self.assertEqual(decision['possible']['method'], 'arc_consistency')

    def test_two_relations_that_leave_a_pair_no_gap_are_no_match(self):
        # C during the point A (so 0 to 0 after it) and at least 3 days after it: each is
        # plausible alone, together impossible. The interval programme used to crash here.
        q = query([{'id': 'A', 'concept': 'x'}, {'id': 'C', 'concept': 'y'}],
                  [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'C', 'grace': 0},
                   {'id': 'a', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 3}])
        p = patient([event('e', 'x', (0, 50)), event('f', 'y', (0, 50))])
        self.assertEqual(tg.match(q, p), {'patient_id': 'P1', 'status': 'none', 'complete': True})
        self.assertIsNone(ref.classify(q, p))


class ValidationTests(unittest.TestCase):
    def test_queries_outside_the_profile_are_refused_by_name(self):
        cases = [
            ('UNSUPPORTED_PROFILE', {**SEQUENCE, 'profile': 'other'}),
            ('DUPLICATE_STEP', query([{'id': 'A', 'concept': 'x'}, {'id': 'A', 'concept': 'y'}])),
            ('UNKNOWN_RELATION_STEP', query([{'id': 'A', 'concept': 'x'}],
                                            [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'Z'}])),
            # An exposure has to be a step: an anchor has no end.
            ('UNKNOWN_RELATION_STEP', query([{'id': 'A', 'concept': 'x'}],
                                            [{'id': 'r', 'kind': 'during', 'from': 'START', 'to': 'A'}])),
            ('INVALID_BOUNDS', query([{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}],
                                     [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 5, 'max': 1}])),
            ('RELAXATION_MUST_WIDEN', {**SEQUENCE, 'relaxations': [
                {'id': 'x', 'kind': 'extend_max', 'cost': 1, 'relation': 'BC', 'max': 10}]}),
        ]
        for code, q in cases:
            with self.subTest(code=code):
                with self.assertRaisesRegex(tg.TrajectoryError, code):
                    tg.validate_query(q)

    def test_a_cost_is_a_non_negative_integer_or_a_decimal_string(self):
        """W4 F5: a negative integer cost bought relaxations above the budget."""
        relax = lambda cost: {**SEQUENCE, 'relaxations': [  # noqa: E731
            {'id': 'x', 'kind': 'extend_max', 'cost': cost, 'relation': 'BC', 'max': 100}]}
        for good in (0, 1, '0', '1', '0.5', '1.', '.5'):
            tg.validate_query(relax(good))
            tg.validate_query({**SEQUENCE, 'budget': good})
        for bad in (-1, -2, '-1', True, 1.0, None):
            for q in (relax(bad), {**SEQUENCE, 'budget': bad}):
                with self.subTest(cost=bad):
                    with self.assertRaisesRegex(tg.TrajectoryError, 'INVALID_COST'):
                        tg.validate_query(q)

    def test_a_cost_with_a_non_ascii_digit_is_refused(self):
        """W4 F7: `str.isdigit` admits `"²"` (then a ValueError in `Fraction`, no code) and `"١"` (read as 1)."""
        relax = lambda cost: {**SEQUENCE, 'relaxations': [  # noqa: E731
            {'id': 'x', 'kind': 'extend_max', 'cost': cost, 'relation': 'BC', 'max': 100}]}
        for bad in ('²', '١', '١.٥', '1٫5', '१'):
            for q in (relax(bad), {**SEQUENCE, 'budget': bad}):
                with self.subTest(cost=bad):
                    with self.assertRaisesRegex(tg.TrajectoryError, 'INVALID_COST'):
                        tg.validate_query(q)
        for kept in ('1.', '.5', '0.5', '10'):   # byte-identical spellings stay
            tg.validate_query({**SEQUENCE, 'budget': kept})

    def test_patient_records_outside_the_profile_are_refused_by_name(self):
        for code, p in {'INVALID_EVENT_START': patient([event('a', 'x', (5, 1))]),
                        'INVALID_EVENT_END': patient([event('a', 'x', (5, 6), (1, 2))]),
                        'DUPLICATE_EVENT': patient([event('a', 'x', (1, 1)), event('a', 'y', (2, 2))]),
                        'INVALID_WINDOW': {'patient_id': 'P', 'window': {'start': 5, 'end': 1}, 'events': []}}.items():
            with self.subTest(code=code):
                with self.assertRaisesRegex(tg.TrajectoryError, code):
                    tg.validate_patient(p)

    def test_time_variables_are_named_by_strings_and_must_admit_a_time(self):
        exposure = event('m', 'x', (0, 10), (5, 20))
        cases = [
            ('INVALID_EVENT_VARIABLE', [{**event('a', 'x', (1, 1)), 'start_var': 3}]),
            ('INVALID_EVENT_VARIABLE', [{**exposure, 'end_var': ''}]),
            # A point's end is its start: it has no end variable.
            ('INVALID_EVENT_VARIABLE', [{**event('a', 'x', (1, 1)), 'end_var': 'v'}]),
            # The ranges naming one variable do not meet.
            ('EMPTY_SHARED_VARIABLE', [{**event('a', 'x', (0, 5)), 'start_var': 'v'},
                                       {**event('b', 'x', (6, 9)), 'start_var': 'v'}]),
            # They meet, but each exposure ends after the other starts: on is off, and the
            # ranges of on (12 to 20) and off (5 to 10) do not meet.
            ('EMPTY_SHARED_VARIABLE', [{**event('a', 'x', (0, 20), (5, 10)), 'start_var': 'on', 'end_var': 'off'},
                                       {**event('b', 'x', (5, 10), (12, 20)), 'start_var': 'off', 'end_var': 'on'}]),
        ]
        for code, events in cases:
            with self.subTest(code=code, events=events):
                with self.assertRaisesRegex(tg.TrajectoryError, code):
                    tg.validate_patient(patient(events))
        # Defaults are names too: naming another event's default shares its time.
        tg.validate_patient(patient([exposure, {**event('b', 'x', (6, 9)), 'start_var': 'm.f'}]))
        times = tg.Times(tg.events_of(patient([exposure, {**event('b', 'x', (6, 9)), 'start_var': 'm.f'}])), None)
        self.assertEqual((times.dom['m.f'], times.dom['m.s'], times.gap('m.s', 'm.f')), ((6, 9), (0, 9), 9))

    def test_linked_variables_are_capped_before_any_is_solved(self):
        # Back-to-back exposures, each starting when the one before ends, link every
        # variable. The patient's network is solved in time cubic in that component, so
        # components built by sharing may together cost no more than one of the limit.
        def chain(n, tag='v'):
            return [{**event(f'{tag}{i}', 'x', (10 * i, 10 * i + 15), (10 * i + 10, 10 * i + 25)),
                     'start_var': f'{tag}{i}', 'end_var': f'{tag}{i + 1}'} for i in range(n - 1)]
        limit = tg.MAX_LINKED_VARIABLES
        started = time.perf_counter()
        tg.validate_patient(patient(chain(limit)))
        self.assertLess(time.perf_counter() - started, 10)
        for events in (chain(limit + 1), chain(limit, 'v') + chain(limit // 2, 'w')):
            with self.assertRaisesRegex(tg.TrajectoryError, 'SHARED_VARIABLE_COMPONENT_LIMIT'):
                tg.validate_patient(patient(events))
        # Unshared exposures link only their own two variables and are not counted.
        tg.validate_patient(patient([event(f'e{i}', 'x', (i, i + 1), (i + 2, i + 3)) for i in range(2 * limit)]))


def random_case(rng, shape, intervals):
    n = rng.randint(2, 4)
    names = 'ABCD'[:n]
    concepts = ['x', 'y']
    steps = [{'id': s, 'concept': rng.choice(concepts), 'occurrence': rng.choice(['any', 'any', 'first', 'last'])}
             for s in names]
    pairs = [(names[i - 1], names[i]) for i in range(1, n)] if shape == 'chain' else \
            [(names[rng.randrange(i)], names[i]) for i in range(1, n)]
    if shape == 'graph' and n >= 3:
        pairs.append((names[0], names[-1]))
    relations = []
    for k, (a, b) in enumerate(pairs):
        if intervals and rng.random() < 0.4:
            relations.append({'id': f'r{k}', 'kind': 'during', 'from': a, 'to': b, 'grace': rng.choice([0, 5, 15])})
        else:
            lo = rng.choice([None, -5, 0, 3])
            hi = rng.choice([None, 10, 25]) if lo is None or lo <= 10 else None
            relations.append({'id': f'r{k}', 'kind': 'after', 'from': a, 'to': b,
                              **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})})
    if rng.random() < 0.3:
        relations.append({'id': 'anchor', 'kind': 'after', 'from': 'START', 'to': names[0], 'min': 0, 'max': 40})
    if rng.random() < 0.25:
        # A second relation on a pair already related, either way round; together the two
        # may leave the pair no gap at all.
        a, b = rng.choice(pairs)
        if rng.random() < 0.5:
            a, b = b, a
        if rng.random() < 0.5:
            relations.append({'id': 'twin', 'kind': 'during', 'from': a, 'to': b, 'grace': rng.choice([0, 0, 4])})
        else:
            lo = rng.choice([None, -10, 0, 3, 12])
            hi = rng.choice([None, *[v for v in (0, 5, 20) if lo is None or v >= lo]])
            relations.append({'id': 'twin', 'kind': 'after', 'from': a, 'to': b,
                              **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})})
    relaxations = []
    if rng.random() < 0.6:
        relaxations.append({'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(names),
                            'concept': 'any'})
    afters = [r for r in relations if r['kind'] == 'after' and r.get('max') is not None]
    if afters and rng.random() < 0.6:
        r = rng.choice(afters)
        relaxations.append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'], 'max': r['max'] + 15})
    q = query(steps, relations, scope=rng.choice(['any', 'any', 'from_start', 'within']),
              relaxations=relaxations, budget=1, search_budget=10_000_000)
    events = []
    for i in range(rng.randint(3, 9)):
        start = rng.randint(0, 80)
        width = rng.choice([0, 0, 2, 6])
        e = event(f'e{i}', rng.choice(concepts), (start, start + width), None, 'any')
        if intervals and rng.random() < 0.4:
            end = start + width + rng.randint(0, 20)
            e['end'] = [end, rng.choice([end, end + 5, None])]
        events.append(e)
    if rng.random() < 0.4:
        share_variables(rng, events)
    return q, patient(events, (10, 70))


def share_variables(rng, events):
    """Let some events name another's variable: the same time recorded twice, perhaps with a
    different range, or an event that starts or ends when an exposure does. A sharing the
    profile refuses (no time fits every range) is undone."""
    for _ in range(rng.randint(1, 3)):
        a, b = rng.sample(events, 2)
        before = dict(b)
        ends = [p for p in ('end',) if 'end' in a and a['end'][1] is not None]
        part = rng.choice(['start', 'start', *ends])
        name = a.get(f'{part}_var', f"{a['id']}.{'s' if part == 'start' else 'f'}")
        lo, hi = a[part]
        lo, hi = lo + rng.choice([0, 0, 1, 4]), hi + rng.choice([0, 0, 3, -2])
        mine = rng.choice(['start', 'end']) if 'end' in b else 'start'
        b[f'{mine}_var'] = name
        if mine == 'start':
            b['start'] = [lo, max(lo, hi)]
            if 'end' in b and b['end'][0] < lo:
                b['end'] = [lo, None if b['end'][1] is None else max(lo, b['end'][1])]
        else:
            b['end'] = [max(lo, b['start'][0]), max(lo, hi, b['start'][0])]
        try:
            tg.validate_patient(patient(events))
        except tg.TrajectoryError:
            b.clear()
            b.update(before)


def proper_case(rng, shape):
    """A differential case with proper exposures: some may otherwise end as they start, events often
    start when an exposure ends (between events two related steps can bind), and `after` bounds sit
    near zero and `during` graces at zero, where whether an end may equal its start decides."""
    q, p = random_case(rng, shape, True)
    events = p['events']
    for e in events:
        if 'end' in e and rng.random() < 0.7:
            before = list(e['end'])
            if rng.random() < 0.6:
                e['end'] = [e['start'][0], e['start'][1] + rng.choice([1, 1, 2, 5])]
            e['proper'] = True
            try:
                tg.validate_patient(p)
            except tg.TrajectoryError:  # an exposure that already shares its end: left as it was
                del e['proper']
                e['end'] = before
    concept = {s['id']: s['concept'] for s in q['steps']}
    related = [(r['from'], r['to']) for r in q['relations'] if r['from'] in concept and r['to'] in concept]
    for _ in range(rng.randint(1, 4)):
        x, y = rng.choice(related) if related and rng.random() < 0.7 else (None, None)
        exposures = [e for e in events if 'end' in e and e['end'][1] is not None
                     and (x is None or concept[x] in e['concepts'])]
        others = [e for e in events if (y is None or concept[y] in e['concepts'])]
        if not exposures:
            continue
        a = rng.choice(exposures)
        others = [e for e in others if e is not a]
        if not others:
            continue
        b = rng.choice(others)
        before = dict(b)
        b['start_var'], b['start'] = a.get('end_var', a['id'] + '.f'), list(a['end'])
        if 'end' in b:
            b['end'] = [max(b['end'][0], b['start'][0]),
                        None if b['end'][1] is None else max(b['end'][1], b['start'][1] + 1)]
        try:
            tg.validate_patient(p)
        except tg.TrajectoryError:
            b.clear()
            b.update(before)
    if rng.random() < 0.3:
        share_variables(rng, events)
    for r in q['relations']:
        if r['kind'] == 'after' and r['from'] not in tg.ANCHORS and r['to'] not in tg.ANCHORS and rng.random() < 0.6:
            r.pop('min', None), r.pop('max', None)
            lo = rng.choice([None, 0, 1, 1, 2])
            hi = rng.choice([None, 0, 1, 3]) if lo is None else rng.choice([None, lo, lo + 2])
            r.update({} if lo is None else {'min': lo}, **({} if hi is None else {'max': hi}))
        elif r['kind'] == 'during' and rng.random() < 0.5:
            r['grace'] = 0
    for x in list(q['relaxations']):
        if x['kind'] == 'extend_max':
            r = next(r for r in q['relations'] if r['id'] == x['relation'])
            if r.get('max') is None:
                q['relaxations'].remove(x)
            else:
                x['max'] = max(x['max'], r['max'])
    tg.validate_query(q)
    return q, p


def without_proper(p):
    return {**p, 'events': [{k: v for k, v in e.items() if k != 'proper'} for e in p['events']]}


def differential_view(r, reference=False):
    """What the engine and the reference both report (the reference has no search budget and no bindings)."""
    status = r['status']
    if reference:
        if status == 'relaxed':
            return status, (r['certainty'], r['relaxations'], r['cost']), not r['passed']
        if status == 'none':
            return status, None, not r['passed']
        if status == 'unresolved':
            beside = r.get('unverified') or (r['relaxed'] and (r['relaxed']['certainty'], r['relaxed']['relaxations'],
                                                                r['relaxed']['cost']) if 'relaxed' in r else None)
            return status, r['reason'], beside
        return status, None, True
    if status == 'relaxed':
        return status, (r['certainty'], r['relaxations'], r['cost']), r['complete']
    if status == 'none':
        return status, None, r['complete']
    if status == 'unresolved':
        if 'unverified_match' in r:
            beside = r['unverified_match']['certainty']
        elif 'relaxed_match' in r:
            m = r['relaxed_match']
            beside = (m['certainty'], m['relaxations'], m['cost'])
        else:
            beside = None
        return status, r['reason'], beside
    return status, None, r.get('complete', True)


def reported_bindings(r):
    """(certainty, relaxation ids, binding) for every binding a result reports, beside its status or as it."""
    if r['status'] in ('exact', 'possible'):
        yield r['status'], [], r['binding']
    if r['status'] == 'relaxed':
        yield r['certainty'], r['relaxations'], r['binding']
    if 'relaxed_match' in r:
        yield r['relaxed_match']['certainty'], r['relaxed_match']['relaxations'], r['relaxed_match']['binding']
    if 'unverified_match' in r:
        yield r['unverified_match']['certainty'], [], r['unverified_match']['binding']


class DifferentialTests(unittest.TestCase):
    """The engine agrees with exhaustive enumeration, and every binding it reports really has
    the certainty it claims."""

    def check(self, shape, intervals, seeds, make=None):
        for seed in seeds:
            rng = random.Random(f'{shape}-{intervals}-{seed}' if make is None else f'proper-{shape}-{seed}')
            q, p = random_case(rng, shape, intervals) if make is None else make(rng, shape)
            with self.subTest(shape=shape, intervals=intervals, seed=seed):
                engine, oracle = tg.match(q, p), ref.match(q, p)
                self.assertEqual(engine['status'], oracle['status'], (q, p))
                self.assertEqual(differential_view(engine), differential_view(oracle, reference=True), (q, p))
                for certainty, relaxations, binding in reported_bindings(engine):
                    chosen = [x for x in q['relaxations'] if x['id'] in relaxations]
                    self.assertTrue(ref.binding_reaches(q, p, chosen, binding, certainty))

    def test_chains_of_point_events(self):
        self.check('chain', False, range(300))

    def test_trees_of_point_events(self):
        self.check('tree', False, range(300))

    def test_graphs_with_a_cycle(self):
        self.check('graph', False, range(300))

    def test_trees_with_exposures_and_during(self):
        self.check('tree', True, range(300))

    def test_graphs_with_exposures_and_during(self):
        self.check('graph', True, range(300))

    def test_proper_exposures_with_shared_variables(self):
        for shape in ('chain', 'tree', 'graph'):
            self.check(shape, True, range(300), make=proper_case)


def alternatives_case(rng):
    """W4's S1 draw (plan 10, S1): a differential case whose query lists alternatives on 1 to 3 steps, 2 to 4 each, over a small
    closure. Events carry a leaf concept and its parent (x1, x2 under x; y1, y2 under y; z alone, under nothing), so an
    alternative may be a descendant of another, two alternatives of one step may both be carried by one event (a parent and its
    child, or an event coded with two leaves), and steps may share concepts. Occurrences any, first and last; `during` from an
    alternatives step; shared variables; `widen_concept` on an alternatives step."""
    closure = {'x1': ['x1', 'x'], 'x2': ['x2', 'x'], 'y1': ['y1', 'y'], 'y2': ['y2', 'y'], 'z': ['z']}
    pool = ['x', 'x1', 'x2', 'y', 'y1', 'y2', 'z']
    q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), rng.random() < 0.6)
    for e in p['events']:
        leaves = rng.sample(sorted(closure), 2 if rng.random() < 0.25 else 1)
        e['concepts'] = sorted({c for leaf in leaves for c in closure[leaf]}) + ['any']
    steps = q['steps']
    for s in steps:
        s['concept'] = rng.choice(pool)
    for s in rng.sample(steps, rng.randint(1, min(3, len(steps)))):
        s['concept'] = rng.sample(pool, rng.randint(2, 4))
    for x in q['relaxations']:
        if x['kind'] == 'widen_concept':
            listed = [s['id'] for s in steps if type(s['concept']) is list]
            x['step'] = rng.choice(listed) if rng.random() < 0.7 else x['step']
            x['concept'] = rng.choice(['any', 'x', 'y'])
    tg.validate_query(q)
    tg.validate_patient(p)
    return q, p


def alternatives_features(q, p):
    """Which of S1's floors a case counts toward."""
    listed = {s['id']: s['concept'] for s in q['steps'] if type(s['concept']) is list}
    return {'ordered': any(s.get('occurrence', 'any') != 'any' for s in q['steps'] if s['id'] in listed),
            'two_alternatives_on_one_event': any(len(set(alts) & set(e['concepts'])) >= 2 for alts in listed.values()
                                                 for e in p['events']),
            'shared_variables': any('start_var' in e or 'end_var' in e for e in p['events']),
            'widen_on_alternatives': any(x['kind'] == 'widen_concept' and x['step'] in listed for x in q['relaxations']),
            'during_from_alternatives': any(r['kind'] == 'during' and r['from'] in listed for r in q['relations'])}


class AlternativesTests(unittest.TestCase):
    """W4: a step's concept may list alternatives. The engine matches the union through one synthetic concept; the reference
    (`trajectory_graph_reference.carries`) takes the union natively, with no name. S1 at development size, and its planted
    misses; permutation; the bounds; the collision; the reserved prefix; patient validation."""

    CASES = 2000

    def disagreements(self, cases, first=False):
        out = []
        for q, p in cases:
            if first and out:
                break
            engine, oracle = tg.match(q, p), ref.match(q, p)
            if differential_view(engine) != differential_view(oracle, reference=True):
                out.append((q, p))
                continue
            for certainty, relaxations, binding in reported_bindings(engine):
                chosen = [x for x in q['relaxations'] if x['id'] in relaxations]
                if not ref.binding_reaches(q, p, chosen, binding, certainty):
                    out.append((q, p))
                    break
        return out

    @classmethod
    def setUpClass(cls):
        rng = random.Random('w4-alternatives-s1')
        cls.cases = [alternatives_case(rng) for _ in range(cls.CASES)]

    def test_s1_the_engine_equals_the_reference_over_the_union(self):
        self.assertEqual(self.disagreements(self.cases), [])
        features = Counter(k for q, p in self.cases for k, v in alternatives_features(q, p).items() if v)
        statuses = Counter(tg.match(q, p)['status'] for q, p in self.cases)
        # S1's floors at a tenth of the ruled size (20,000 cases): the draws reach every shape the rule names.
        self.assertGreaterEqual(features['ordered'], 200, features)
        self.assertGreaterEqual(features['two_alternatives_on_one_event'], 100, features)
        self.assertGreaterEqual(features['shared_variables'], 100, features)
        self.assertGreaterEqual(features['widen_on_alternatives'], 30, features)
        self.assertGreaterEqual(features['during_from_alternatives'], 30, features)
        self.assertTrue({'exact', 'possible', 'relaxed', 'none'} <= set(statuses), statuses)

    def test_s1_fails_with_the_first_alternative_only_and_with_all_alternatives(self):
        with mock.patch.object(tg, 'concept_key', lambda c: c if type(c) is str else c[0]):
            self.assertTrue(self.disagreements(self.cases, first=True), 'first_alternative_only')
        real = tg.with_alternatives

        def every(alternatives, patient):     # the name only on an event carrying every alternative
            out = real(alternatives, patient)
            return {**out, 'events': [{**e, 'concepts': [c for c in e['concepts']
                                                         if c not in alternatives or alternatives[c] <= set(before['concepts'])]}
                                      for e, before in zip(out['events'], patient['events'])]}
        with mock.patch.object(tg, 'with_alternatives', every):
            self.assertTrue(self.disagreements(self.cases, first=True), 'all_alternatives')

    def test_the_order_of_the_alternatives_changes_nothing(self):
        rng = random.Random('w4-permute')
        for q, p in self.cases[:300]:
            permuted = deepcopy(q)
            for s in permuted['steps']:
                if type(s['concept']) is list:
                    rng.shuffle(s['concept'])
            self.assertEqual(tg.match(permuted, p), tg.match(q, p))
            names = {tg.concept_key(s['concept']) for s in q['steps']}
            self.assertEqual(names, {tg.concept_key(s['concept']) for s in permuted['steps']})

    def test_a_list_of_one_and_more_than_64_alternatives_are_refused(self):
        base = query([{'id': 'a', 'concept': ['x', 'y']}])
        tg.validate_query(base)
        ok = query([{'id': 'a', 'concept': [f'c{i}' for i in range(tg.MAX_ALTERNATIVES)]}])
        self.assertIs(tg.validate_query(ok), ok)
        for bad in (['x'], [f'c{i}' for i in range(tg.MAX_ALTERNATIVES + 1)], [], ['x', 'x'], ['x', ''], ['x', 3], ('x', 'y'),
                    ['x', ['y']]):
            with self.subTest(bad=bad), self.assertRaisesRegex(tg.TrajectoryError, '^INVALID_CONCEPT$'):
                tg.validate_query(query([{'id': 'a', 'concept': bad}]))
        # a widening stays one concept
        with self.assertRaisesRegex(tg.TrajectoryError, '^INVALID_CONCEPT$'):
            tg.validate_query(query([{'id': 'a', 'concept': ['x', 'y']}],
                                    relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'a', 'concept': ['z', 'w']}]))

    def test_a_union_matches_any_alternative_first_and_last_over_the_union(self):
        events = [event('e1', 'y', (5, 5)), event('e2', 'x', (9, 9)), event('e3', 'z', (20, 20)), event('e4', 'x', (30, 30), None, 'y')]
        p = patient(events, (0, 100))
        for which, want in (('first', 'e1'), ('last', 'e4'), ('any', 'e1')):
            r = tg.match(query([{'id': 'a', 'concept': ['x', 'y'], 'occurrence': which}]), p)
            self.assertEqual((r['status'], r['binding']), ('exact', {'a': want}), which)
        r = tg.match(query([{'id': 'a', 'concept': ['q', 'w']}]), p)
        self.assertEqual(r['status'], 'none')
        # an event carrying two alternatives is one candidate: two steps listing the same alternatives bind two events
        two = query([{'id': 'a', 'concept': ['x', 'y']}, {'id': 'b', 'concept': ['y', 'x']}],
                    [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'b', 'min': 1}])
        self.assertEqual(tg.match(two, patient([event('e4', 'x', (30, 30), None, 'y')], (0, 100)))['status'], 'none')

    def test_an_event_already_carrying_the_name_is_refused(self):
        alts = ['x', 'y']
        name = tg.alternatives_name(alts)
        p = patient([event('e1', 'x', (5, 5), None, name)], (0, 100))
        with self.assertRaisesRegex(tg.TrajectoryError, '^ALTERNATIVES_NAME_COLLISION$'):
            tg.match(query([{'id': 'a', 'concept': alts}]), p)
        self.assertEqual(tg.match(query([{'id': 'a', 'concept': 'x'}]), p)['status'], 'exact')     # without a list: untouched

    def test_the_reserved_prefix_is_refused_in_a_query_with_alternatives_only(self):
        name = tg.alternatives_name(['x', 'y'])
        lists = {'id': 'a', 'concept': ['x', 'y']}
        for q in (query([lists, {'id': 'b', 'concept': name}]),
                  query([{'id': 'a', 'concept': ['x', name]}]),
                  query([lists], relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'a', 'concept': 'any-of:z'}])):
            with self.subTest(q=q), self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
                tg.validate_query(q)
        plain = query([{'id': 'b', 'concept': name}])
        self.assertIs(tg.validate_query(plain), plain)      # without alternatives, byte-identical: any string concept

    def test_a_malformed_patient_is_refused_by_the_same_code_with_and_without_alternatives(self):
        good = event('e1', 'x', (5, 5))
        bad_patients = ([], 'p', None, {}, {'patient_id': ''},
                        {'patient_id': 'P', 'events': [{'id': 'e1'}]}, {'patient_id': 'P', 'events': ['e']},
                        {'patient_id': 'P', 'events': [{**good, 'concepts': 'x'}]},
                        {'patient_id': 'P', 'events': [{**good, 'concepts': []}]},
                        {'patient_id': 'P', 'events': [{**good, 'start': [5]}]}, {'patient_id': 'P', 'window': {'start': 3}},
                        {'patient_id': 'P', 'extra': 1}, patient([good, good]))
        for p in bad_patients:
            codes = []
            for concept in ('x', ['x', 'y']):
                try:
                    tg.match(query([{'id': 'a', 'concept': concept}]), p)
                    codes.append(None)
                except tg.TrajectoryError as error:
                    codes.append(str(error))
            with self.subTest(p=p):
                self.assertIsNotNone(codes[0])
                self.assertEqual(codes[0], codes[1])

    def test_a_query_without_a_list_prepares_no_alternatives_and_touches_no_event(self):
        q, p = random_case(random.Random('w4-untouched'), 'tree', True)
        self.assertEqual(tg.PreparedQuery(q).alternatives, {})
        with mock.patch.object(tg, 'with_alternatives', side_effect=AssertionError('called')):
            tg.match(q, p)


class ProperIntervalTests(unittest.TestCase):
    """`proper: true` makes an exposure end strictly after it starts: start - end <= -1 in `Times`."""

    def chain(self, proper=True, x_end=(1, 6)):
        # Y starts when X ends.
        x = {**event('X', 'x', (1, 5), x_end), **({'proper': True} if proper else {})}
        return patient([x, {**event('Y', 'y', (0, 10)), 'start_var': 'X.f'}])

    def test_an_event_that_starts_when_a_proper_exposure_ends_starts_strictly_later(self):
        q = lambda lo, hi=None: query([{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}],
                                      [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'b', 'min': lo,
                                        **({} if hi is None else {'max': hi})}])
        # Equal starts need X to end as it starts: possible without `proper`, none with it.
        self.assertEqual(tg.match(q(0, 0), self.chain(False))['status'], 'possible')
        self.assertEqual(tg.match(q(0, 0), self.chain())['status'], 'none')
        # At least one step later holds in every timeline: possible without `proper`, exact with it.
        self.assertEqual(tg.match(q(1), self.chain(False))['status'], 'possible')
        self.assertEqual(tg.match(q(1), self.chain())['status'], 'exact')
        for case in (q(0, 0), q(1), q(1, 3), q(0)):
            for p in (self.chain(), self.chain(False)):
                self.assertEqual(tg.match(case, p)['status'], ref.match(case, p)['status'], (case, p))

    def test_strictness_tightens_a_lone_exposure_and_links_only_its_own_variables(self):
        times = tg.Times(tg.events_of(patient([{**event('m', 'x', (5, 9), (5, 9)), 'proper': True},
                                               event('n', 'x', (5, 9), (5, 9))])), None)
        self.assertEqual((times.dom['m.s'], times.dom['m.f'], times.gap('m.f', 'm.s')), ((5, 8), (6, 9), -1))
        self.assertEqual((times.dom['n.s'], times.dom['n.f'], times.gap('n.f', 'n.s')), ((5, 9), (5, 9), 0))
        self.assertFalse(times.shared)
        self.assertFalse(times.linked('m.f', 'n.s'))
        self.assertEqual(times.gap('m.f', 'n.s'), 9 - 6)  # still the product of the two ranges
        # Shared: Y's start is m's end, so it is at least one step after m's start.
        times = tg.Times(tg.events_of(patient([{**event('m', 'x', (5, 9), (5, 9)), 'proper': True},
                                               {**event('y', 'x', (0, 20)), 'start_var': 'm.f'}])), None)
        self.assertEqual((times.dom['m.f'], times.gap('m.f', 'm.s')), ((6, 9), -1))

    def test_proper_is_a_boolean_on_an_exposure_that_can_end_after_it_starts(self):
        for code, events in [
                ('INVALID_EVENT_PROPER', [{**event('a', 'x', (1, 1)), 'proper': True}]),  # a point
                ('INVALID_EVENT_PROPER', [{**event('a', 'x', (1, 1)), 'proper': False}]),
                ('INVALID_EVENT_PROPER', [{**event('a', 'x', (1, 1), (2, 2)), 'proper': 1}]),
                # It cannot end after it starts: both at 5. Nothing is shared (D25).
                ('EMPTY_PROPER_EVENT', [{**event('a', 'x', (5, 5), (5, 5)), 'proper': True}]),
                # The same with names of its own, and beside an unrelated pair of events that do share a variable.
                ('EMPTY_PROPER_EVENT', [{**event('a', 'x', (5, 5), (5, 5)), 'start_var': 'p', 'end_var': 'q',
                                         'proper': True},
                                        {**event('b', 'x', (0, 9)), 'start_var': 'w'},
                                        {**event('c', 'x', (0, 9)), 'start_var': 'w'}]),
                # One variable for start and end ends as it starts.
                ('EMPTY_PROPER_EVENT', [{**event('a', 'x', (1, 5), (1, 5)), 'end_var': 'a.s', 'proper': True}]),
                # Proper, and sharing its end with another event's start whose range leaves it no room: shared.
                ('EMPTY_SHARED_VARIABLE', [{**event('a', 'x', (5, 9), (5, 20)), 'proper': True},
                                           {**event('b', 'x', (0, 5)), 'start_var': 'a.f'}]),
                # Y starts when X ends and X when Y ends, each strictly after it starts.
                ('EMPTY_SHARED_VARIABLE', [{**event('X', 'x', (0, 9), (0, 9)), 'start_var': 'u', 'end_var': 'v',
                                            'proper': True},
                                           {**event('Y', 'x', (0, 9), (0, 9)), 'start_var': 'v', 'end_var': 'u'}])]:
            with self.subTest(code=code, events=events):
                with self.assertRaisesRegex(tg.TrajectoryError, code):
                    tg.validate_patient(patient(events))
        # The same records without `proper` are valid: an end may equal its start.
        tg.validate_patient(patient([event('a', 'x', (5, 5), (5, 5))]))
        tg.validate_patient(patient([{**event('a', 'x', (1, 5), (1, 5)), 'end_var': 'a.s'}]))
        # The store's trusted path builds the same network, so it refuses the same records.
        with self.assertRaisesRegex(tg.TrajectoryError, 'EMPTY_PROPER_EVENT'):
            tg.match_prepared(tg.PreparedQuery(query([{'id': 'a', 'concept': 'x'}])),
                              patient([{**event('a', 'x', (5, 5), (5, 5)), 'proper': True}]), trusted=True)

    def test_proper_false_is_the_default_byte_for_byte(self):
        for shape, intervals in (('tree', True), ('graph', True)):
            for seed in range(150):
                q, p = random_case(random.Random(f'{shape}-{intervals}-{seed}'), shape, intervals)
                explicit = {**p, 'events': [{**e, 'proper': False} if 'end' in e else e for e in p['events']]}
                self.assertEqual(json.dumps(tg.match(q, explicit)), json.dumps(tg.match(q, p)))
                times, plain = tg.Times(tg.events_of(explicit), p['window']), tg.Times(tg.events_of(p), p['window'])
                self.assertEqual((times.dom, times.distance), (plain.dom, plain.distance))

    def test_proper_changes_decisions_and_the_closed_form_stays_exact(self):
        # The proper cases are not vacuous: dropping `proper` changes the reference's answer on some of
        # them, and an engine that ignores it (the 0 edge) disagrees with the reference there.
        changed, wrong = 0, 0
        original_solve = tg.Times._solve
        cases = [proper_case(random.Random(f'proper-{shape}-{seed}'), shape)
                 for shape in ('chain', 'tree', 'graph') for seed in range(300)]
        for q, p in cases:
            changed += ref.match(q, p) != ref.match(q, without_proper(p))
        tg.Times._solve = lambda self, root, members, bounds, orders, strict=(), empty='EMPTY_SHARED_VARIABLE': \
            original_solve(self, root, members, bounds, orders, (), empty)
        try:
            wrong = sum(tg.match(q, p)['status'] != ref.match(q, p)['status'] for q, p in cases)
        finally:
            tg.Times._solve = original_solve
        self.assertGreaterEqual(changed, 10)
        self.assertGreaterEqual(wrong, 5)
        # The pairwise kernel's closed form decides as the original tests do on every proper case.
        original = tg._arc_spec
        want = [json.dumps(tg.match(q, p)) for q, p in cases]
        tg._arc_spec = lambda a, constraints, kind: None
        try:
            self.assertEqual([json.dumps(tg.match(q, p)) for q, p in cases], want)
        finally:
            tg._arc_spec = original


def d30_moves(q, p):
    """Whether D30's occurrence fixes can touch this case: under the unrelaxed query or some relaxation set, a
    `first` or `last` step's target is uncertain, or `last` picks another event than the order before D30 did.
    The kernel comparison with the frozen engine is made on every other case (OccurrenceOrderTests and the
    differential cover these)."""
    times = tg.patient_times(p)
    pq = tg.PreparedQuery(q)
    for _, chosen in [(0, ())] + pq.sets:
        plan = pq.plan(chosen)
        for s in plan.ordered:
            target = times.occurrence(plan.concepts[s], plan.occurrence[s])
            if target is None:
                continue
            if not target.certain or (plan.occurrence[s] == 'last' and target.record is not target.records[-1]):
                return True
    return False


class KernelIdentityTests(unittest.TestCase):
    """The engine decides as it did before its pairwise kernel was rewritten (D21): every result field,
    and every intermediate decision, equals the old engine's on seeded cases of every shape.

    The old engine is kept whole, byte for byte, as `patterns/fixtures/trajectory_graph_before_kernel.py`
    (the engine at main 12b3440; its digest is pinned below, so it cannot drift). A frozen copy, rather
    than a fixture of recorded outputs, lets the comparison run on any number of new cases, including
    wider ones than the differential's, and compare `decide`'s intermediate results (method, search steps,
    witness) as well as `match`'s. The fixtures directory is not packaged."""
    FROZEN = Path(__file__).resolve().parent / 'fixtures/trajectory_graph_before_kernel.py'
    FROZEN_SHA256 = 'aa7a2e7abf3ccee2f7350182acebaccf24ab20023e022685554e31b097df3722'

    @classmethod
    def frozen(cls):
        assert hashlib.sha256(cls.FROZEN.read_bytes()).hexdigest() == cls.FROZEN_SHA256, 'the frozen engine changed'
        name = 'patterns._trajectory_graph_before_kernel'
        if name not in sys.modules:
            spec = importlib.util.spec_from_file_location(name, cls.FROZEN)
            sys.modules[name] = module = importlib.util.module_from_spec(spec)  # dataclasses look it up
            spec.loader.exec_module(module)
        return sys.modules[name]

    @classmethod
    def setUpClass(cls):
        cls.old = cls.frozen()

    @staticmethod
    def decisions(engine, q, p):
        """`decide` for the unrelaxed query and every relaxation set, with events as their fields."""
        times = engine.Times(engine.events_of(p), p['window'])
        event = lambda e: (e.id, sorted(e.concepts), e.s, e.f, e.point, e.sv, e.fv)
        out = []
        for _, chosen in [(0, ())] + engine.relaxation_sets(q):
            d = engine.decide(q, times, chosen, q.get('search_budget', 40_000))
            row = {'forest': d['forest']}
            for kind in ('exact', 'possible'):
                if kind in d:
                    row[kind] = {k: [(s, event(e)) for s, e in v.items()] if k == 'binding' else
                                 list(v.items()) if k == 'witness' else v for k, v in d[kind].items()}
            out.append(row)
        return out

    def setUp(self):
        self.counts = Counter()

    def tearDown(self):
        # Most cases are untouched by D30 and still decided exactly as by the frozen engine.
        if self.counts:
            assert self.counts['compared'] > self.counts['moved by D30'], self.counts

    def compare(self, q, p):
        if p['window'] is not None and d30_moves(q, p):
            self.counts['moved by D30'] += 1
            return
        self.counts['compared'] += 1
        old, new = self.old.match(q, p), tg.match(q, p)
        self.assertEqual(new, old)
        self.assertEqual(json.dumps(new), json.dumps(old))  # key order too
        pq = tg.PreparedQuery(q)
        self.assertEqual(tg.match_prepared(pq, p, trusted=True), old)
        if p['window'] is not None:
            self.assertEqual(self.decisions(tg, q, p), self.decisions(self.old, q, p))

    def wide(self, rng, q, p, intervals):
        """The case with more events, so that domains are wider, and more variables shared."""
        events = list(p['events'])
        for i in range(rng.randint(6, 24)):
            start = rng.randint(-25, 80)  # some before time zero
            width = rng.choice([0, 0, 2, 6, 15])
            e = event(f'w{i}', rng.choice(['x', 'y']), (start, start + width), None, 'any')
            if intervals and rng.random() < 0.4:
                end = start + width + rng.randint(0, 20)
                e['end'] = [end, rng.choice([end, end + 5, None])]
            events.append(e)
        if rng.random() < 0.5:
            share_variables(rng, events)
        q = {**q, 'search_budget': rng.choice([q['search_budget'], 1, 7, 60])}
        if rng.random() < 0.3:
            # Unary constraints the differential's generator does not make: a step before the window's end,
            # or a scope after it.
            step = rng.choice(q['steps'])['id']
            bound = rng.choice([{'max': 0}, {'min': -30}, {'min': -40, 'max': -5}])
            q = {**q, 'relations': q['relations'] + [{'id': 'to-end', 'kind': 'after', 'from': step, 'to': 'END', **bound}]}
        elif rng.random() < 0.15:
            q = {**q, 'scope': 'after'}
        return q, {**p, 'events': events}

    def test_the_engine_decides_as_before_on_seeded_cases(self):
        for shape, intervals in (('chain', False), ('tree', False), ('graph', False), ('tree', True), ('graph', True),
                                 ('chain', True)):
            for seed in range(400):
                rng = random.Random(f'kernel-{shape}-{intervals}-{seed}')
                q, p = random_case(rng, shape, intervals)
                with self.subTest(shape=shape, intervals=intervals, seed=seed):
                    self.compare(q, p)
                    self.compare(*self.wide(rng, q, p, intervals))

    def test_the_differential_cases_and_their_relatives_decide_as_before(self):
        moved = PreparedQueryTests.variants
        for shape, intervals in (('chain', False), ('tree', False), ('graph', False), ('tree', True), ('graph', True)):
            for seed in range(300):
                rng = random.Random(f'{shape}-{intervals}-{seed}')
                q, p = random_case(rng, shape, intervals)
                for patient_ in moved(None, p) + [{**p, 'window': None}]:
                    with self.subTest(shape=shape, intervals=intervals, seed=seed):
                        self.compare(q, patient_)

    def test_the_original_test_decides_where_the_closed_form_is_refused(self):
        # `_arc_spec` refuses the closed form only for bounds outside the profile, which validation never
        # lets through; with it refusing everything, every pair and unary check takes `certain` or
        # `plausible` itself, and the engine still decides as before.
        contradiction = [tg.Constraint(('A', 's'), ('B', 's'), 5, 1, 'r')]
        self.assertIsNone(tg._arc_spec('A', contradiction, 'plausible'))
        self.assertIsNotNone(tg._arc_spec('A', contradiction, 'certain'))
        original = tg._arc_spec
        tg._arc_spec = lambda a, constraints, kind: None
        try:
            for seed in range(150):
                rng = random.Random(f'kernel-refused-{seed}')
                intervals = rng.random() < 0.5
                q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), intervals)
                with self.subTest(seed=seed):
                    self.compare(*self.wide(rng, q, p, intervals))
        finally:
            tg._arc_spec = original

    def test_shared_variable_cases_decide_as_before(self):
        # Every case shares variables, between points, exposures and their ends, so pairs of steps meet
        # linked events often: those pairs take the original test.
        for seed in range(400):
            rng = random.Random(f'kernel-shared-{seed}')
            q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
            for _ in range(rng.randint(1, 3)):
                share_variables(rng, p['events'])
            with self.subTest(seed=seed):
                self.compare(q, p)
                self.compare(*self.wide(rng, q, p, True))


def tiny_case(rng):
    """A case small enough to enumerate every choice of times: two to four events on a short grid, often of
    one concept with overlapping ranges, so that which is first or last is uncertain; some exposures, some
    proper; sometimes one event naming another's variable."""
    while True:
        events = []
        for i in range(rng.randint(2, 4)):
            lo = rng.randint(0, 5)
            # Concept x, y or both (D30 review): families of two steps' concepts overlap without nesting.
            e = {'id': f'e{i}', 'concepts': [*rng.choice([['x'], ['x'], ['y'], ['x', 'y']]), 'any'],
                 'start': [lo, lo + rng.choice([0, 1, 3, 4])]}
            if rng.random() < 0.35:
                end = e['start'][1] + rng.randint(0, 2)
                e['end'] = [end, end + rng.choice([0, 1, 2])]
                if rng.random() < 0.3 and e['end'][1] > e['start'][0]:
                    e['proper'] = True
            events.append(e)
        if rng.random() < 0.15:
            a, b = rng.sample(events, 2)
            b['start_var'], b['start'] = a.get('start_var', a['id'] + '.s'), list(a['start'])
            if 'end' in b:
                b['end'] = [max(b['end'][0], b['start'][1] + 1), max(b['end'][1], b['start'][1] + 1)]
        n = rng.randint(1, 3)
        names = 'ABC'[:n]
        steps = [{'id': s, 'concept': rng.choice(['x', 'x', 'y']),
                  'occurrence': rng.choice(['first', 'last', 'first', 'last', 'any'])} for s in names]
        relations = []
        for k in range(1, n):
            a, b = names[rng.randrange(k)], names[k]
            if rng.random() < 0.4:
                relations.append({'id': f'r{k}', 'kind': 'during', 'from': a, 'to': b, 'grace': rng.choice([0, 1, 2])})
            else:
                lo, hi = rng.choice([(None, 3), (0, None), (1, 4), (-2, 2), (2, None), (None, None)])
                relations.append({'id': f'r{k}', 'kind': 'after', 'from': a, 'to': b,
                                  **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})})
        if rng.random() < 0.5:
            s = rng.choice(names)
            bound = rng.choice([{'min': 0}, {'max': 0}, {'min': 1}, {'max': -1}, {'min': -2, 'max': 2}])
            relations.append({'id': 'anchor', 'kind': 'after', **rng.choice([{'from': 'END', 'to': s}, {'from': s, 'to': 'END'},
                                                                           {'from': 'START', 'to': s}]), **bound})
        relaxations = []
        if rng.random() < 0.4:
            relaxations.append({'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(names),
                                'concept': 'any'})
        afters = [r for r in relations if r['kind'] == 'after' and r.get('max') is not None]
        if afters and rng.random() < 0.4:
            r = rng.choice(afters)
            relaxations.append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'], 'max': r['max'] + 3})
        start = rng.randint(0, 4)
        q = query(steps, relations, scope=rng.choice(['any', 'any', 'from_start', 'within', 'after']),
                  relaxations=relaxations, budget=1, search_budget=10_000_000)
        p = patient(events, (start, start + rng.randint(1, 6)))
        try:
            tg.validate_query(q)
            tg.validate_patient(p)
        except tg.TrajectoryError:
            continue
        if worlds.count_worlds(p, 20) <= 3000:
            return q, p


REVIEW_CASES = {
    # The review of the D30 draft. M may fall anywhere from day 60 to 365; L is day 69.
    'last before END': (query([{'id': 'a', 'concept': 'K', 'occurrence': 'last'}],
                              [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'END', 'min': 0}]),
                        patient([event('M', 'K', (60, 365)), event('L', 'K', (69, 69))], (0, 90)), 'possible'),
    'last after END': (query([{'id': 'a', 'concept': 'K', 'occurrence': 'last'}],
                             [{'id': 'r', 'kind': 'after', 'from': 'END', 'to': 'a', 'min': 1}]),
                       patient([event('M', 'K', (60, 365)), event('L', 'K', (69, 69))], (0, 90)), 'possible'),
    'first after END': (query([{'id': 'a', 'concept': 'K', 'occurrence': 'first'}],
                              [{'id': 'r', 'kind': 'after', 'from': 'END', 'to': 'a', 'min': 1}]),
                        patient([event('M', 'K', (60, 365)), event('L', 'K', (69, 69))], (0, 90)), 'none'),
    'first before END': (query([{'id': 'a', 'concept': 'K', 'occurrence': 'first'}],
                               [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'END', 'min': 0}]),
                         patient([event('M', 'K', (60, 365)), event('L', 'K', (69, 69))], (0, 90)), 'exact'),
    # A exposure A starting between day 60 and 365, ending at 800; B from 64 to 70 (or to 900); X at 400 (or 850).
    # D30 and D31 left these two and the next unresolved; the target split (D35) decides them `possible`, which is true
    # (the tests of those increments run with the split off).
    'X during the first exposure (exact claimed)': (
        query([{'id': 'e', 'concept': 'E', 'occurrence': 'first'}, {'id': 'x', 'concept': 'X'}],
              [{'id': 'r', 'kind': 'during', 'from': 'e', 'to': 'x'}]),
        patient([event('A', 'E', (60, 365), (800, 800)), event('B', 'E', (64, 64), (70, 70)), event('X', 'X', (400, 400))],
                (0, 900)), 'possible'),
    'X during the first exposure (none claimed)': (
        query([{'id': 'e', 'concept': 'E', 'occurrence': 'first'}, {'id': 'x', 'concept': 'X'}],
              [{'id': 'r', 'kind': 'during', 'from': 'e', 'to': 'x'}]),
        patient([event('A', 'E', (60, 365), (800, 800)), event('B', 'E', (64, 64), (900, 900)), event('X', 'X', (850, 850))],
                (0, 900)), 'possible'),
    # One event bound to a first and a last step that may be different events (found while fixing the above).
    'first then last on one event': (
        query([{'id': 'a', 'concept': 'K', 'occurrence': 'first'}, {'id': 'b', 'concept': 'K', 'occurrence': 'last'}],
              [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'b', 'min': 10}]),
        patient([event('M', 'K', (60, 365)), event('L', 'K', (69, 69))], (0, 900)), 'possible'),
    # The review of D30 (M1): coupling through another uncertain ordered step. A {K}, M {J, K} and Z {J}, each in
    # [0, 3]; f the first K, l the last J. M may be either step's target. Since D31 the first is `none`, as it should
    # be: the order fact "the first K starts at or before the last J" (M carries both) refutes it; D30 left it
    # unresolved. The second needs that fact in the exact phase: D31's first attempt left it unresolved, its second
    # attempt (the facts in the exact phase, certainty decided jointly) says `exact`, which holds in every choice.
    'last J strictly before first K (impossible)': (
        query([{'id': 'f', 'concept': 'K', 'occurrence': 'first'}, {'id': 'l', 'concept': 'J', 'occurrence': 'last'}],
              [{'id': 'r', 'kind': 'after', 'from': 'l', 'to': 'f', 'min': 1}]),
        patient([event('A', 'K', (0, 3)), event('M', 'J', (0, 3), None, 'K'), event('Z', 'J', (0, 3))], (0, 10)),
        'none'),
    'first K at or before last J (holds in every choice)': (
        query([{'id': 'f', 'concept': 'K', 'occurrence': 'first'}, {'id': 'l', 'concept': 'J', 'occurrence': 'last'}],
              [{'id': 'r', 'kind': 'after', 'from': 'f', 'to': 'l', 'min': 0}]),
        patient([event('A', 'K', (0, 3)), event('M', 'J', (0, 3), None, 'K'), event('Z', 'J', (0, 3))], (0, 10)),
        'exact'),
}



class OccurrenceOrderTests(unittest.TestCase):
    """D30: `first` and `last` are sound against the true semantics (`trajectory_graph_worlds`), which every
    choice of times defines, not against a second copy of the engine's rule. The engine before D30 is not."""

    @classmethod
    def setUpClass(cls):
        cls.old = KernelIdentityTests.frozen()

    def test_the_review_cases(self):
        for name, (q, p, status) in REVIEW_CASES.items():
            with self.subTest(case=name):
                new, old = tg.match(q, p), self.old.match(q, p)
                self.assertEqual(new['status'], status, new)
                self.assertEqual(worlds.check(new, q, p), [], new)
                self.assertEqual(ref.match(q, p)['status'], status)
                if name != 'first before END':  # the old engine called this one possible: unsound only in its
                    self.assertNotEqual(worlds.check(old, q, p), [], (name, old))  # claim that nothing is exact

    def test_the_old_engine_under_claimed_exact(self):
        q, p, _ = REVIEW_CASES['first before END']
        self.assertEqual(self.old.match(q, p)['status'], 'possible')
        self.assertEqual(worlds.check(self.old.match(q, p), q, p), ['possible, but impossible, or some binding is exact'])

    def test_seeded_small_cases_are_sound_and_the_old_engine_is_not(self):
        rng = random.Random('d30-worlds')
        seen, old_wrong, unresolved = 0, 0, 0
        for seed in range(3000):
            q, p = tiny_case(rng)
            new = tg.match(q, p)
            with self.subTest(seed=seed):
                self.assertEqual(worlds.check(new, q, p), [], (q, p, new))
                self.assertEqual(differential_view(new), differential_view(ref.match(q, p), reference=True), (q, p))
            seen += 1
            unresolved += new['status'] == 'unresolved'
            if not any(e.get('proper') for e in p['events']):  # the frozen engine predates `proper`
                old_wrong += bool(worlds.check(self.old.match(q, p), q, p))
        self.assertGreater(old_wrong, 20)
        self.assertLess(unresolved, seen // 4)

    def test_planted_defects_fail_the_worlds_check(self):
        """Each part of the order rule, undone, makes some small case unsound: the rule switched off, or a step
        taken as safe although another step can bind its events, a relation reads its end, or its events share
        variables. (Taking `last` by the old order is caught with the rule off, by the frozen engine above: with
        the rule on, an uncertain target is never trusted, whichever event the order picks.)"""
        def wrong_cases():
            rng = random.Random('d30-worlds')
            cases = [tiny_case(rng) for _ in range(3000)] + [(q, p) for q, p, _ in REVIEW_CASES.values()]
            return sum(bool(worlds.check(tg.match(q, p), q, p)) for q, p in cases)
        self.assertEqual(wrong_cases(), 0)
        tg._ORDER_RULE = False
        try:
            self.assertGreater(wrong_cases(), 0)
        finally:
            tg._ORDER_RULE = True
        def picked_only(plan, s, targets, step_ids):  # D30 as first built: another ordered step's picked event only
            concept, records = plan.concepts[s], targets[s].records
            for t in step_ids:
                if t == s:
                    continue
                if plan.occurrence[t] == 'any':
                    if any(plan.concepts[t] in r[tg._EVENT].concepts for r in records):
                        return True
                elif targets[t] is not None and concept in targets[t].record[tg._EVENT].concepts:
                    return True
            return False
        for name, planted in (('coupling ignored', ('_coupled', lambda *a: False)),
                              ('coupling through picked events only (M1)', ('_coupled', picked_only)),
                              ('ends ignored', ('_reads_end', lambda *a: False)),
                              ('links ignored', ('_safe', lambda plan, s, targets, ids: not tg._reads_end(plan, s, targets)
                                                 and not tg._coupled(plan, s, targets, ids)))):
            attr, value = planted
            original = getattr(tg, attr)
            setattr(tg, attr, value)
            try:
                with self.subTest(defect=name):
                    self.assertGreater(wrong_cases(), 0)
            finally:
                setattr(tg, attr, original)

    def test_the_reference_is_sound_too(self):
        """The reference re-implements the rule; its statuses must also be true of every world."""
        rng = random.Random('d30-worlds-reference')
        for seed in range(1500):
            q, p = tiny_case(rng)
            r = ref.match(q, p)
            events, all_worlds = worlds.worlds(p, 20)
            ask = lambda chosen: worlds._Question(q, chosen, events, all_worlds, p['window'])
            unrelaxed = ask(())
            with self.subTest(seed=seed):
                if r['status'] == 'exact':
                    self.assertTrue(unrelaxed.exact())
                if r['status'] == 'possible':
                    self.assertTrue(unrelaxed.possible() and not unrelaxed.exact())
                if r['status'] in ('none', 'relaxed'):
                    self.assertFalse(unrelaxed.possible())
                if r['status'] == 'none' and not r['passed']:
                    self.assertFalse(any(ask(c).possible() for c in worlds._sets(q)))

    def test_the_levers_change_no_output(self):
        """D30 review: with the cost levers (`_LEVERS`: the sweep in `_Arc.revise`, the second search without its exact
        phase, the direct certainty test) on and off, `match` and `decide` give the same output, byte for byte, on the
        differential cases, the kernel comparison's wide cases, the small worlds cases and the review's cases."""
        cases = [(q, p) for q, p, _ in REVIEW_CASES.values()]
        for shape, intervals in (('chain', False), ('tree', False), ('graph', False), ('tree', True), ('graph', True)):
            for seed in range(300):
                rng = random.Random(f'{shape}-{intervals}-{seed}')
                q, p = random_case(rng, shape, intervals)
                cases.append((q, p))
                cases.append(KernelIdentityTests.wide(None, rng, q, p, intervals))
        rng = random.Random('d30-worlds')
        cases += [tiny_case(rng) for _ in range(3000)]
        def outputs():
            out = []
            for q, p in cases:
                out.append(json.dumps(tg.match(q, p)))
                if p['window'] is not None:
                    out.append(repr(KernelIdentityTests.decisions(tg, q, p)))
            return out
        on = outputs()
        tg._LEVERS = False
        try:
            off = outputs()
        finally:
            tg._LEVERS = True
        self.assertEqual(len(on), len(off))
        self.assertEqual([i for i, (a, b) in enumerate(zip(on, off)) if a != b], [])

    def test_last_picks_the_same_event_as_before_on_exact_times(self):
        rng = random.Random('d30-exact-times')
        for _ in range(500):
            events = [event(f'e{i}', 'x', (t, t), (t + d, t + d) if d is not None else None)
                      for i, (t, d) in enumerate((rng.randint(0, 9), rng.choice([None, 0, 3])) for _ in range(rng.randint(1, 6)))]
            evs = tg.events_of(patient(events))
            before = sorted(evs, key=lambda e: (e.s, e.f, e.id))[-1]
            self.assertIs(tg.candidates({'occurrence': 'last'}, 'x', evs)[0], before)


def ordered_case(rng):
    """A small case of two or three steps, most of them `first` or `last`, over events of concept x, y or both, after
    the D30 review's targeted fuzz (`fuzz3.py`): families of two ordered steps overlap without nesting, so one step can
    bind another's possible target. Some exposures, an anchor, a cycle and a widening now and then."""
    while True:
        events = []
        for i in range(rng.randint(2, 4)):
            lo = rng.randint(0, 2)
            e = {'id': f'e{i}', 'concepts': rng.choice([['x'], ['y'], ['x', 'y'], ['x'], ['y']]),
                 'start': [lo, lo + rng.choice([0, 1, 2, 3])]}
            if rng.random() < 0.25:
                end = e['start'][1] + rng.randint(0, 2)
                e['end'] = [end, end + rng.choice([0, 1])]
            events.append(e)
        k = rng.randint(2, 3)
        names = 'ABC'[:k]
        steps = [{'id': s, 'concept': rng.choice('xy'), 'occurrence': rng.choice(['first', 'last', 'any'])} for s in names]
        relations = []
        for j in range(1, k):
            a, b = names[rng.randrange(j)], names[j]
            if rng.random() < 0.5:
                a, b = b, a
            lo, hi = rng.choice([(None, -1), (0, None), (1, None), (None, 0), (-1, 1), (0, 0), (2, None), (None, -2)])
            relations.append({'id': f'r{j}', 'kind': 'after', 'from': a, 'to': b,
                              **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})})
        if k == 3 and rng.random() < 0.3:
            relations.append({'id': 'c', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': rng.choice([-1, 0, 1])})
        if rng.random() < 0.3:
            relations.append({'id': 'w', 'kind': 'after', 'from': 'START', 'to': rng.choice(names),
                              'max': rng.choice([0, 1, 2])})
        relaxations = []
        if rng.random() < 0.3:
            relaxations.append({'id': 'wd', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(names),
                                'concept': rng.choice('xy')})
        q = query(steps, relations, relaxations=relaxations, budget=1, search_budget=10_000_000)
        p = patient(events, (0, 8), 'P')
        try:
            tg.validate_query(q)
            tg.validate_patient(p)
        except tg.TrajectoryError:
            continue
        if worlds.count_worlds(p, 20) <= 5000:
            return q, p


def during_case(rng):
    """D35: a small case whose `first` or `last` step a `during` reads: its family of exposures, points and wide points
    (concept x, y or both), another step during it or bounding it, sometimes an `any` step that can bind one of the
    family's events, sometimes a second ordered step, and now and then a shared variable, so that the target split's
    gate refuses some cases; grace and widening relaxations."""
    while True:
        events = []
        for i in range(rng.randint(2, 4)):
            lo = rng.randint(0, 4)
            kind = rng.choice(['exposure', 'exposure', 'point', 'wide'])
            e = {'id': f'e{i}', 'concepts': rng.choice([['x'], ['x'], ['y'], ['x', 'y']]),
                 'start': [lo, lo + (rng.choice([3, 4, 5]) if kind == 'wide' else rng.choice([0, 1, 2]))]}
            if kind == 'exposure':
                end = e['start'][1] + rng.randint(0, 3)
                e['end'] = [end, end + rng.choice([0, 1, 2])]
                if rng.random() < 0.25 and e['end'][1] > e['start'][0]:
                    e['proper'] = True
            events.append(e)
        if rng.random() < 0.12:
            a, b = rng.sample(events, 2)
            b['start_var'], b['start'] = a.get('start_var', a['id'] + '.s'), list(a['start'])
            if 'end' in b:
                b['end'] = [max(b['end'][0], b['start'][1] + 1), max(b['end'][1], b['start'][1] + 1)]
        k = rng.choice([2, 2, 3])
        names = 'ABC'[:k]
        steps = [{'id': 'A', 'concept': rng.choice('xy'), 'occurrence': rng.choice(['first', 'last'])}]
        steps.append({'id': 'B', 'concept': rng.choice('xyxy'), 'occurrence': rng.choice(['any', 'any', 'first', 'last'])})
        if k == 3:
            steps.append({'id': 'C', 'concept': rng.choice('xy'), 'occurrence': rng.choice(['any', 'first', 'last'])})
        relations = [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': rng.choice([0, 0, 1, 2])}]
        if k == 3:
            if rng.random() < 0.5:
                relations.append({'id': 'd2', 'kind': 'during', 'from': rng.choice('AB'), 'to': 'C',
                                  'grace': rng.choice([0, 1])})
            else:
                lo, hi = rng.choice([(0, None), (None, 2), (1, 3), (-2, 0)])
                relations.append({'id': 'a2', 'kind': 'after', 'from': rng.choice('AB'), 'to': 'C',
                                  **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})})
        if rng.random() < 0.3:
            relations.append({'id': 'w', 'kind': 'after', **rng.choice([{'from': 'START', 'to': 'A'}, {'from': 'A', 'to': 'END'}]),
                              **rng.choice([{'min': 0}, {'max': 2}, {'min': 1}])})
        relaxations = []
        if rng.random() < 0.35:
            relaxations.append({'id': 'g', 'kind': 'extend_grace', 'cost': '0.25', 'relation': 'd',
                                'grace': relations[0]['grace'] + rng.choice([1, 2])})
        if rng.random() < 0.25:
            relaxations.append({'id': 'wd', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(names),
                                'concept': rng.choice('xy')})
        start = rng.randint(0, 3)
        q = query(steps, relations, scope=rng.choice(['any', 'any', 'from_start', 'within']), relaxations=relaxations,
                  budget=1, search_budget=10_000_000)
        p = patient(events, (start, start + rng.randint(2, 7)), 'P')
        try:
            tg.validate_query(q)
            tg.validate_patient(p)
        except tg.TrajectoryError:
            continue
        if worlds.count_worlds(p, 20) <= 4000:
            return q, p


ORDER_NOTES = ('RELAXATION_ORDER_UNCERTAIN', 'CHEAPER_RELAXATION_ORDER_UNCERTAIN')


def undecided(r):
    """D31's rule: an `unresolved` result, or one left incomplete by an undecided relaxation set."""
    return r['status'] == 'unresolved' or (r.get('complete') is False and r['status'] in ('none', 'relaxed')
                                           and r.get('note') in ORDER_NOTES)


def incomplete(r):
    """Undecided, or a `none` or `relaxed` result whose relaxation search stopped: what a change may still leave."""
    return undecided(r) or (r.get('complete') is False and r['status'] in ('none', 'relaxed'))


def envelope_cases(tiny=3000, ordered=1500):
    rng = random.Random('d30-worlds')
    cases = [tiny_case(rng) for _ in range(tiny)]
    rng = random.Random('d31-ordered')
    return cases + [ordered_case(rng) for _ in range(ordered)] + [(q, p) for q, p, _ in REVIEW_CASES.values()]


class EnvelopeSearchTests(unittest.TestCase):
    """D31, lever 1: one envelope search for unsafe `first` and `last` steps the argument covers. It is sound against
    the true semantics (`trajectory_graph_worlds`), agrees with the reference (which writes it again), and moves a
    result of D30 (the switch `_ENVELOPE` off) only from undecided to decided, or within undecided. These tests keep
    D31's record: they run with the target split (D35) off, in the engine and the reference."""

    @classmethod
    def setUpClass(cls):
        cls.cases = envelope_cases()

    def setUp(self):
        tg._SPLIT = ref.SPLIT = False

    def tearDown(self):
        tg._SPLIT = ref.SPLIT = True

    def test_small_cases_are_sound_agree_with_the_reference_and_move_only_to_decisions(self):
        moved = Counter()
        for i, (q, p) in enumerate(self.cases):
            new = tg.match(q, p)
            tg._ENVELOPE = False
            try:
                old = tg.match(q, p)
            finally:
                tg._ENVELOPE = True
            with self.subTest(case=i):
                self.assertEqual(worlds.check(new, q, p), [], (q, p, new))
                self.assertEqual(differential_view(new), differential_view(ref.match(q, p), reference=True), (q, p))
                for certainty, relaxations, binding in reported_bindings(new):
                    chosen = [x for x in q.get('relaxations', []) if x['id'] in relaxations]
                    self.assertTrue(ref.binding_reaches(q, p, chosen, binding, certainty), (q, p, new))
                if new != old:
                    self.assertTrue(undecided(old), (q, p, old, new))
                    moved['to a decision' if not incomplete(new) else 'within undecided'] += 1
        self.assertGreater(moved['to a decision'], 300)
        self.assertGreater(moved['within undecided'], 0)

    def test_planted_defects(self):
        """Dropping the order facts cannot make a result unsound (the model still over-approximates), so the worlds
        check cannot see it; the reference does, and so does the D30 review's M1 case, which needs a fact. Each of the
        other defects makes some small case unsound: a fact reversed, a conditional fact applied to every event, the
        split's point without the blocked targets below it (so true targets starting before λ are missed), and an
        exact claim made on the split instead of the envelope."""
        cases = self.cases
        def wrong():
            return sum(bool(worlds.check(tg.match(q, p), q, p)) for q, p in cases)
        def disagree():
            return sum(differential_view(tg.match(q, p)) != differential_view(ref.match(q, p), reference=True)
                       for q, p in cases)
        self.assertEqual(wrong(), 0)
        facts = tg._order_facts
        reverse = lambda *a: [tg.OrderFact(c.y, c.x, c.lo, c.hi, c.source, c.concept) for c in facts(*a)]
        everywhere = lambda *a: [tg.OrderFact(c.x, c.y, c.lo, c.hi, c.source, None) for c in facts(*a)]
        split = tg._Occurrence.split
        def point_only(self, blocked, others):
            out = split(self, blocked, others)
            return [r for r in out if r[tg._EVENT].sv in self.times.synthetic] or out
        search = tg._envelope_search
        def exact_on_split(query, times, relaxations, budget, plan, targets, safe, unsafe, uncertain, step_ids):
            wide = dict(safe)
            for s in unsafe:
                wide[s] = targets[s].split(*tg._blocked(plan, s, targets, step_ids, unsafe))
            r = tg.decide(query, times, relaxations, budget, plan, wide)
            return r, (None if r['exact']['found'] or not r['possible']['found'] else ('possible', uncertain))
        q, p, _ = REVIEW_CASES['last J strictly before first K (impossible)']
        tg._order_facts = lambda *a: []
        try:
            with self.subTest(defect='order facts dropped'):
                self.assertEqual(wrong(), 0)
                self.assertGreater(disagree(), 0)
                self.assertEqual(tg.match(q, p)['status'], 'unresolved')
        finally:
            tg._order_facts = facts
        for name, attr, owner, planted in (('a fact reversed', '_order_facts', tg, reverse),
                                           ('a conditional fact applied to every event', '_order_facts', tg, everywhere),
                                           ('the split without its blocked targets', 'split', tg._Occurrence, point_only),
                                           ('exact claimed on the split', '_envelope_search', tg, exact_on_split)):
            original = getattr(owner, attr)
            setattr(owner, attr, planted)
            try:
                with self.subTest(defect=name):
                    self.assertGreater(wrong(), 0)
            finally:
                setattr(owner, attr, original)

    def test_the_exact_phase_order_facts_move_only_undecided_sets_to_exact(self):
        """D31, second attempt: the order facts in the exact phase, certainty decided jointly. Against the first attempt
        (the switch `_EXACT_FACTS` off) a result moves only from undecided to `exact` (or to a relaxed match found by a
        set the facts now decide), every moved result is sound, and the reference, switched alike, agrees both ways."""
        moved = Counter()
        for i, (q, p) in enumerate(self.cases):
            new = tg.match(q, p)
            tg._EXACT_FACTS = ref.EXACT_FACTS = False
            try:
                old, old_ref = tg.match(q, p), ref.match(q, p)
            finally:
                tg._EXACT_FACTS = ref.EXACT_FACTS = True
            with self.subTest(case=i):
                self.assertEqual(differential_view(old), differential_view(old_ref, reference=True), (q, p))
                if new != old:
                    self.assertTrue(undecided(old), (q, p, old, new))
                    self.assertEqual(worlds.check(new, q, p), [], (q, p, new))
                    moved[new['status']] += 1
        self.assertGreater(moved['exact'], 10)
        q, p, _ = REVIEW_CASES['first K at or before last J (holds in every choice)']
        self.assertEqual(tg.match(q, p)['method'], 'bounded_backtracking_with_order_facts')

    def test_planted_defects_in_the_exact_phase_order_facts(self):
        """An exact-phase fact reversed, or a conditional one applied to every event, makes some small case unsound.
        Leaving the facts out of the exact phase cannot (it is the first attempt); the reference and the second M1 case
        see it."""
        searched = []
        original = tg._exact_with_facts
        def spy(*a):
            searched.append(True)
            return original(*a)
        cases = []
        tg._exact_with_facts = spy
        try:
            for q, p in self.cases:
                searched.clear()
                tg.match(q, p)
                if searched:
                    cases.append((q, p))
        finally:
            tg._exact_with_facts = original
        self.assertGreater(len(cases), 50)
        def wrong():
            return sum(bool(worlds.check(tg.match(q, p), q, p)) for q, p in cases)
        self.assertEqual(wrong(), 0)
        reverse = lambda t, plan, base, facts, budget, steps: original(
            t, plan, base, [tg.OrderFact(c.x, c.y, -c.hi, -c.lo, c.source, c.concept) for c in facts], budget, steps)
        everywhere = lambda t, plan, base, facts, budget, steps: original(
            t, plan, base, [tg.OrderFact(c.x, c.y, c.lo, c.hi, c.source, None) for c in facts], budget, steps)
        for name, planted in (('an exact-phase fact reversed', reverse),
                              ('an exact-phase conditional fact applied to every event', everywhere)):
            tg._exact_with_facts = planted
            try:
                with self.subTest(defect=name):
                    self.assertGreater(wrong(), 0)
            finally:
                tg._exact_with_facts = original
        tg._EXACT_FACTS = False
        try:
            with self.subTest(defect='exact-phase facts dropped'):
                self.assertEqual(wrong(), 0)
                self.assertGreater(sum(differential_view(tg.match(q, p)) != differential_view(ref.match(q, p), reference=True)
                                       for q, p in cases), 0)
                q, p, _ = REVIEW_CASES['first K at or before last J (holds in every choice)']
                self.assertEqual(tg.match(q, p)['status'], 'unresolved')
        finally:
            tg._EXACT_FACTS = True

    def test_steps_on_one_concept_and_occurrence_share_their_point(self):
        """Two `first` steps on one concept have one target in every choice of times: "the first K, then the first K
        again within 2" holds in every choice, and the envelope search says `exact` (D30: unresolved)."""
        q = query([{'id': 'a', 'concept': 'K', 'occurrence': 'first'}, {'id': 'b', 'concept': 'K', 'occurrence': 'first'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'b', 'min': -2, 'max': 2}])
        p = patient([event('M', 'K', (0, 5)), event('L', 'K', (2, 3))], (0, 10))
        self.assertEqual(tg.match(q, p)['status'], 'exact')
        self.assertEqual(ref.match(q, p)['status'], 'exact')
        self.assertEqual(worlds.check(tg.match(q, p), q, p), [])
        tg._ENVELOPE = False
        try:
            self.assertEqual(tg.match(q, p)['status'], 'unresolved')
        finally:
            tg._ENVELOPE = True

    def test_uncovered_steps_keep_the_path_of_d30(self):
        """A step whose end a relation reads, among exposures, or whose events share a variable, is not covered: the
        set keeps D30's two searches (the review's "X during the first exposure" cases), byte for byte."""
        for name in ('X during the first exposure (exact claimed)', 'X during the first exposure (none claimed)'):
            q, p, _ = REVIEW_CASES[name]
            status = 'unresolved'  # D31's status; the target split (D35, off here) decides them `possible`
            new = tg.match(q, p)
            tg._ENVELOPE = False
            try:
                self.assertEqual(tg.match(q, p), new)
            finally:
                tg._ENVELOPE = True
            self.assertEqual(new['status'], status)


def split_cases(each=600):
    """D35's suite cases: `tiny_case`, `ordered_case` and `during_case`, `each` of every generator, and the review's."""
    cases = []
    for name, make in (('tiny', tiny_case), ('ordered', ordered_case), ('during', during_case)):
        rng = random.Random(f'd35-{name}')
        cases += [make(rng) for _ in range(each)]
    return cases + [(q, p) for q, p, _ in REVIEW_CASES.values()]


def split_runs(q, p):
    """The engine's result, and whether the target split ran on some set and decided every set it ran on."""
    calls, inner = [], tg._target_split
    def spy(*a):
        out = inner(*a)
        calls.append(out is not None)
        return out
    tg._target_split = spy
    try:
        r = tg.match(q, p)
    finally:
        tg._target_split = inner
    return r, bool(calls), bool(calls) and all(calls)


def engine_undecided(r):
    """D31's second attempt, as the D35 rule reads it: `unresolved`, or any result that is not `complete`."""
    return r['status'] == 'unresolved' or r.get('complete') is False


# D35: "X during the first K", where K's events tie at their earliest start. A is a point at 0; B is an exposure that
# may start at 0 or 1 and ends at 5; X is at 3. A precedes B in the profile's order, so A wins the tie: B is never the
# first K, and X (at 3) is during A in no choice of times. With the tie ignored (delta 0), B could be first at 0.
TIE_CASE = (query([{'id': 'k', 'concept': 'K', 'occurrence': 'first'}, {'id': 'x', 'concept': 'X'}],
                  [{'id': 'r', 'kind': 'during', 'from': 'k', 'to': 'x'}]),
            patient([event('A', 'K', (0, 0)), event('B', 'K', (0, 1), (5, 5)), event('X', 'X', (3, 3))], (0, 10)))


class TargetSplitTests(unittest.TestCase):
    """D35: the target split decides the sets D30 and D31 leave undecided, exactly. It is sound against the true
    semantics (`trajectory_graph_worlds.check`), equal to the truth by enumeration wherever it ran and completed
    (`trajectory_graph_worlds.truth`), agrees with the reference (which writes it again), and moves a result of the
    switch off (`_SPLIT`) only from undecided."""

    @classmethod
    def setUpClass(cls):
        cls.cases = split_cases()

    def test_small_cases_are_sound_exact_agree_with_the_reference_and_move_only_from_undecided(self):
        seen = Counter()
        for i, (q, p) in enumerate(self.cases):
            new, ran, completed = split_runs(q, p)
            tg._SPLIT = False
            try:
                old = tg.match(q, p)
            finally:
                tg._SPLIT = True
            with self.subTest(case=i):
                self.assertEqual(worlds.check(new, q, p), [], (q, p, new))
                if completed:
                    self.assertEqual(worlds.result_key(new), worlds.truth(q, p), (q, p, new))
                self.assertEqual(differential_view(new), differential_view(ref.match(q, p), reference=True), (q, p))
                for certainty, relaxations, binding in reported_bindings(new):
                    chosen = [x for x in q.get('relaxations', []) if x['id'] in relaxations]
                    self.assertTrue(ref.binding_reaches(q, p, chosen, binding, certainty), (q, p, new))
                if new != old:
                    self.assertTrue(engine_undecided(old), (q, p, old, new))
                    seen['to a decision' if not engine_undecided(new) else 'within undecided'] += 1
                seen['ran'] += ran
                seen['refused or stopped'] += ran and not completed
        self.assertGreater(seen['to a decision'], 300, seen)
        self.assertGreater(seen['refused or stopped'], 0, seen)  # the gate refuses some (shared variables)

    def test_the_review_cases_are_decided_as_the_truth(self):
        """The D30 review's "X during the first exposure" cases, unresolved by D30 and D31, are `possible`, which is
        true; so is "first then last on one event"."""
        for name in ('X during the first exposure (exact claimed)', 'X during the first exposure (none claimed)',
                     'first then last on one event'):
            q, p, status = REVIEW_CASES[name]
            new, ran, completed = split_runs(q, p)
            with self.subTest(case=name):
                self.assertTrue(ran and completed)
                self.assertEqual(new['status'], 'possible')
                self.assertEqual(worlds.result_key(new), worlds.truth(q, p))
                tg._SPLIT = False
                try:
                    self.assertEqual(tg.match(q, p)['status'], 'unresolved')
                finally:
                    tg._SPLIT = True

    def test_a_tie_at_the_earliest_start_is_won_by_the_profile_order(self):
        q, p = TIE_CASE
        self.assertEqual(worlds.truth(q, p), ('none', None, None))
        self.assertEqual(tg.match(q, p)['status'], 'none')
        self.assertEqual(ref.match(q, p)['status'], 'none')
        delta = tg._split_delta
        tg._split_delta = lambda which, t, y: 0
        try:
            self.assertNotEqual(worlds.check(tg.match(q, p), q, p), [])
        finally:
            tg._split_delta = delta

    def test_the_gate(self):
        """A split family that names a shared variable, or a product of possible targets above `SPLIT_LIMIT`, leaves
        the set undecided as D30 or D31 left it. The reference's limit is the engine's."""
        self.assertEqual(ref.SPLIT_LIMIT, tg.SPLIT_LIMIT)
        q, p = deepcopy(REVIEW_CASES['X during the first exposure (exact claimed)'][:2])
        p['events'].append({'id': 'S', 'concepts': ['Y'], 'start': [60, 365], 'start_var': 'A.s'})
        new, ran, completed = split_runs(q, p)
        self.assertTrue(ran and not completed)
        self.assertEqual(new['status'], 'unresolved')
        many = [event(f'k{i}', 'K', (0, 9)) for i in range(tg.SPLIT_LIMIT)] + [event('E', 'K', (0, 9), (12, 12)),
                                                                              event('X', 'X', (11, 11))]
        q = query([{'id': 'k', 'concept': 'K', 'occurrence': 'first'}, {'id': 'x', 'concept': 'X'}],
                  [{'id': 'r', 'kind': 'during', 'from': 'k', 'to': 'x'}])
        new, ran, completed = split_runs(q, patient(many, (0, 20)))
        self.assertTrue(ran and not completed)
        self.assertEqual(new['status'], 'unresolved')
        new, ran, completed = split_runs(q, patient(many[1:], (0, 20)))
        self.assertTrue(ran and completed)
        self.assertEqual(new['status'], 'possible')

    def test_planted_defects(self):
        """Each defect makes some small case unsound or, where the split ran and completed, different from the truth:
        the tie delta ignored, the narrowing dropped (no bound from an unbound event of the family), exact tested on
        one scenario only, and a `during` reading the picked event's end instead of the scenario target's."""
        cases = self.cases + [TIE_CASE]
        def wrong():
            n = 0
            for q, p in cases:
                r, ran, completed = split_runs(q, p)
                n += bool(worlds.check(r, q, p)) or (completed and worlds.result_key(r) != worlds.truth(q, p))
            return n
        self.assertEqual(wrong(), 0)
        exact = tg._split_exact
        def picked_end(view, s, target, occurrence):
            r = tg._view_record(view, target)
            return (*r[:5], replace(r[tg._EVENT], fv=occurrence.record[tg._EVENT].fv))
        for name, attr, planted in (('the tie delta ignored', '_split_delta', lambda which, t, y: 0),
                                    ('the narrowing dropped', '_split_bounds', lambda which, t, family: (-tg.INF, tg.INF)),
                                    ('exact tested on one scenario', '_split_exact', lambda *a: exact(*a[:-1], a[-1][:1])),
                                    ("a during reading the picked event's end", '_split_record', picked_end)):
            original = getattr(tg, attr)
            setattr(tg, attr, planted)
            try:
                with self.subTest(defect=name):
                    self.assertGreater(wrong(), 0)
            finally:
                setattr(tg, attr, original)


class PreparedQueryTests(unittest.TestCase):
    """A prepared query, reused across patients, decides as a fresh `match` does; `trusted` changes
    only what is checked, never what is decided."""

    def variants(self, p):
        """The case's patient and two relatives, to run one prepared query over several patients."""
        shift = lambda pair, d: [None if t is None else t + d for t in pair]
        moved = {**p, 'events': [{**e, 'start': shift(e['start'], 3), **({'end': shift(e['end'], 3)} if 'end' in e else {})}
                                 for e in p['events']]}
        return [p, moved, {**p, 'events': list(reversed(p['events']))}]

    def test_one_prepared_query_equals_fresh_matches_on_the_differential_cases(self):
        for shape, intervals in (('chain', False), ('tree', False), ('graph', False), ('tree', True), ('graph', True)):
            for seed in range(150):
                rng = random.Random(f'{shape}-{intervals}-{seed}')
                q, p = random_case(rng, shape, intervals)
                pq = tg.PreparedQuery(q)
                for patient_ in self.variants(p):
                    with self.subTest(shape=shape, intervals=intervals, seed=seed):
                        want = tg.match(q, patient_)
                        self.assertEqual(json.dumps(tg.match_prepared(pq, patient_), sort_keys=True),
                                         json.dumps(want, sort_keys=True))
                        self.assertEqual(tg.match_prepared(pq, patient_, trusted=True), want)

    def test_the_plan_of_each_relaxation_set_is_built_once_and_not_shared(self):
        q = deepcopy(SEQUENCE)
        q['relations'][0]['max'] = 10
        q['relaxations'] = [{'id': 'x', 'kind': 'extend_max', 'relation': 'AB', 'max': 400, 'cost': '0.5'}]
        q['budget'] = '1'
        pq = tg.PreparedQuery(q)
        self.assertEqual([tuple(x['id'] for x in chosen) for _, chosen in pq.sets], [('x',)])
        self.assertIs(pq.plan(), pq.plan())
        self.assertIs(pq.plan(pq.sets[0][1]), pq.plan(pq.sets[0][1]))
        self.assertIsNot(pq.plan(), pq.plan(pq.sets[0][1]))
        p = patient([event('a', 'febrile_seizure', (100, 100)), event('b', 'blocker', (200, 200)),
                     event('c', 'rise', (230, 230))])
        first = tg.match_prepared(pq, p)
        self.assertEqual(first['status'], 'relaxed')
        self.assertEqual(tg.match_prepared(pq, p), first)  # the original relation was not widened in place
        self.assertEqual(q['relations'][0]['max'], 10)

    def test_a_query_is_refused_when_it_is_prepared_and_a_patient_when_it_is_matched(self):
        with self.assertRaisesRegex(tg.TrajectoryError, 'NO_STEPS'):
            tg.PreparedQuery({'profile': tg.PROFILE_ID, 'steps': []})
        pq = tg.PreparedQuery(SEQUENCE)
        bad = patient([event('a', 'febrile_seizure', (100, 90))])
        with self.assertRaisesRegex(tg.TrajectoryError, 'INVALID_EVENT_START'):
            tg.match_prepared(pq, bad)
        # `trusted` skips the record's checks (the store validated it) but not the time network's.
        clash = patient([{**event('a', 'febrile_seizure', (100, 110)), 'start_var': 'v'},
                         {**event('b', 'blocker', (200, 210)), 'start_var': 'v'}])
        with self.assertRaisesRegex(tg.TrajectoryError, 'EMPTY_SHARED_VARIABLE'):
            tg.match_prepared(pq, clash, trusted=True)


# D48: the hull check of a joint search that has spent HULL_AFTER steps. D40's budgeted generators (263eb5d, reverted
# with D40's settling and restored here) make searches stop; the checks run with HULL_AFTER = 1 so that every search
# with a budget above 1 is checked before its first step.

def budget_case(rng, make):
    """D40: a case from `make` (`tiny_case`, `ordered_case` or `during_case`) whose bounded searches stop: a search
    budget of 1 to 12, and two to five more events at exact times (an exact event adds no choice of times, so the worlds
    stay as few), and steps made `any` steps now and then, so that steps often have more candidates than the budget
    lets a search try."""
    while True:
        q, p = make(rng)
        p = deepcopy(p)
        for i in range(rng.randint(2, 5)):
            t = rng.randint(0, 8)
            e = {'id': f'z{i}', 'concepts': [*rng.choice([['x'], ['y'], ['x', 'y']]), 'any'], 'start': [t, t]}
            if rng.random() < 0.3:
                e['end'] = [t + rng.randint(0, 3)] * 2
            p['events'].append(e)
        q = {**q, 'search_budget': rng.choice([1, 1, 2, 3, 5, 12])}
        # An `any` step tries every candidate, so its search stops more often: one step made `any` half the time,
        # every step a quarter of the time.
        k, every = rng.randrange(len(q['steps'])), rng.random() < 0.25
        if every or rng.random() < 0.5:
            q['steps'] = [{**s, 'occurrence': 'any'} if every or i == k else s for i, s in enumerate(q['steps'])]
        try:
            tg.validate_patient(p)
        except tg.TrajectoryError:
            continue
        return q, p


def search_case(rng):
    """D40: a case built to make bounded searches stop: three or four steps, mostly `any`, on concepts x and y whose
    families overlap, related by a tree of relations and one or two more (so there is a cycle), on five to eight events,
    three of them with narrow uncertain ranges (some exposures, some sharing a variable) on a short grid, with a search
    budget of 1 to 12. Sometimes a `first` or `last` step, a widening or a longer bound."""
    while True:
        events = []
        for i in range(rng.randint(5, 8)):
            lo = rng.randint(0, 8)
            e = {'id': f'e{i}', 'concepts': rng.choice([['x'], ['y'], ['x', 'y'], ['x'], ['y']]),
                 'start': [lo, lo + (rng.choice([0, 0, 1, 2]) if i < 3 else 0)]}
            if rng.random() < 0.25:
                end = e['start'][1] + rng.randint(0, 3)
                e['end'] = [end, end + (rng.choice([0, 1]) if i < 3 else 0)]
            events.append(e)
        if rng.random() < 0.1:
            a, b = rng.sample(events[:3], 2)
            b['start_var'], b['start'] = a.get('start_var', a['id'] + '.s'), list(a['start'])
            if 'end' in b:
                b['end'] = [max(b['end'][0], b['start'][1] + 1), max(b['end'][1], b['start'][1] + 1)]
        k = rng.choice([3, 3, 4])
        names = 'ABCD'[:k]
        steps = [{'id': s, 'concept': rng.choice('xy'),
                  'occurrence': rng.choice(['any', 'any', 'any', 'any', 'first', 'last'])} for s in names]
        def relation(rid, a, b):
            if rng.random() < 0.15:
                return {'id': rid, 'kind': 'during', 'from': a, 'to': b, 'grace': rng.choice([0, 1])}
            lo = rng.choice([-4, -2, -1, 0, 0, 1, None])
            hi = None if lo is None and rng.random() < 0.5 else rng.choice([1, 3, 5]) if lo is None else lo + rng.choice([1, 3, 5, 8])
            return {'id': rid, 'kind': 'after', 'from': a, 'to': b,
                    **({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})}
        relations = [relation(f'r{j}', names[rng.randrange(j)], names[j]) for j in range(1, k)]
        for j in range(rng.randint(1, 2)):
            a, b = rng.sample(names, 2)
            relations.append(relation(f'c{j}', a, b))
        if rng.random() < 0.3:
            relations.append({'id': 'w', 'kind': 'after', 'from': 'START', 'to': rng.choice(names),
                              'min': rng.choice([0, 1, 2])})
        relaxations = []
        if rng.random() < 0.3:
            relaxations.append({'id': 'wd', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(names),
                                'concept': rng.choice('xy')})
        bounded = [r for r in relations if r['kind'] == 'after' and r.get('max') is not None]
        if bounded and rng.random() < 0.3:
            r = rng.choice(bounded)
            relaxations.append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'],
                                'max': r['max'] + 2})
        q = query(steps, relations, scope=rng.choice(['any', 'any', 'from_start']), relaxations=relaxations, budget=1,
                  search_budget=rng.choice([1, 1, 2, 3, 5, 12]))
        p = patient(events, (0, 12), 'P')
        try:
            tg.validate_query(q)
            tg.validate_patient(p)
        except tg.TrajectoryError:
            continue
        if worlds.count_worlds(p, 20) <= 3000:
            return q, p


BUDGET_GENERATORS = (('tiny', lambda rng: budget_case(rng, tiny_case)),
                     ('ordered', lambda rng: budget_case(rng, ordered_case)),
                     ('during', lambda rng: budget_case(rng, during_case)),
                     ('search', search_case))


def budget_cases(each=300, seed='d48'):
    """`each` cases of every budgeted generator."""
    cases = []
    for name, make in BUDGET_GENERATORS:
        rng = random.Random(f'{seed}-{name}')
        cases += [make(rng) for _ in range(each)]
    return cases


@contextlib.contextmanager
def hull_switch(on=True, after=None):
    """D48's switch and threshold for the duration of a block."""
    saved = tg._HULL, tg.HULL_AFTER
    tg._HULL = on
    if after is not None:
        tg.HULL_AFTER = after
    try:
        yield
    finally:
        tg._HULL, tg.HULL_AFTER = saved


def hull_runs(q, p, after=1):
    """The engine's result with the hull check on (from `after` steps), and how many checks ran and refuted."""
    calls, inner = [], tg._hull_refutes
    def spy(*a):
        out = inner(*a)
        calls.append(out)
        return out
    tg._hull_refutes = spy
    try:
        with hull_switch(True, after):
            r = tg.match(q, p)
    finally:
        tg._hull_refutes = inner
    return r, len(calls), sum(calls)


def unhulled(q, p):
    """The engine's result with the hull check off: main's engine."""
    with hull_switch(False):
        return tg.match(q, p)


def decided_view(r):
    """What a decided engine result and the reference both say: status, and the relaxation set and certainty."""
    return r['status'], r.get('relaxations'), r.get('certainty')


def d48_check(q, p, seen, after=1):
    """D48's checks on one case; returns the failures (empty when every check passes) and counts what moved:
    - the worlds check finds nothing wrong in the result (`trajectory_graph_worlds.check`);
    - a decided result (not `unresolved`, and `complete`) equals the truth by enumeration and the reference's result;
    - against the switch off, a changed result was undecided (`engine_undecided`), and every field of a result the
      switch off decided is unchanged;
    - with the query's search budget raised to 40,000 (no search stops), the result equals the switch off's in every
      field."""
    new, ran, refuted = hull_runs(q, p, after)
    old = unhulled(q, p)
    out = [f'worlds: {w}' for w in worlds.check(new, q, p)]
    if not engine_undecided(new):
        truth = worlds.truth(q, p)
        if worlds.result_key(new) != truth:
            out.append(f'decided {worlds.result_key(new)} but the truth is {truth}')
        reference = ref.match(q, p)
        if reference.get('passed') or reference['status'] == 'unresolved' or decided_view(new) != decided_view(reference):
            out.append(f'decided {decided_view(new)} but the reference says {reference}')
    if new != old:
        if not engine_undecided(old):
            out.append(f'a decided result changed: {old} -> {new}')
        seen['to a decision' if not engine_undecided(new) else 'within undecided'] += 1
    large = {**q, 'search_budget': 40_000}
    big, big_ran, big_refuted = hull_runs(large, p, after)
    if big != unhulled(large, p):
        out.append('at a budget of 40,000 the result differs from the switch off\'s')
    seen['checks'] += ran + big_ran
    seen['refuted'] += refuted + big_refuted
    seen['undecided before'] += engine_undecided(old)
    return out


def oracle_facts(rng, step_ids, events):
    """Zero to two random order facts between two steps, as the envelope search and the target split make them: an
    `OrderFact` with or without a concept, or a `TargetFact` on a random set of event ids."""
    facts = []
    for _ in range(rng.choice([0, 1, 1, 2]) if len(step_ids) > 1 else 0):
        a, b = rng.sample(step_ids, 2)
        lo = rng.choice([-tg.INF, -2, 0, 0, 1])
        hi = rng.choice([tg.INF, tg.INF, 0, 2, 4]) if lo == -tg.INF else lo + rng.choice([0, 1, 3, tg.INF])
        if rng.random() < 0.3:
            ids = frozenset(e.id for e in events if rng.random() < 0.5)
            facts.append(tg.TargetFact((a, 's'), (b, 's'), lo, hi, 'order', None, ids))
        else:
            facts.append(tg.OrderFact((a, 's'), (b, 's'), lo, hi, 'order', rng.choice([None, 'x', 'y'])))
    return facts


def satisfiable(step_ids, domains, constraints, facts, patient_, all_worlds):
    """The brute-force oracle: whether some binding of the domains and some world satisfy every constraint and every
    fact that applies to the binding, each read directly in the world (no network)."""
    anchor = {'START': patient_['window']['start'], 'END': patient_['window']['end']}
    from itertools import product
    for chosen in product(*[domains[s] for s in step_ids]):
        b = dict(zip(step_ids, chosen))
        live = list(constraints) + [c for c in facts if c.applies(b, TIMES_STUB)]
        def value(t, term):
            if term[0] in anchor:
                return anchor[term[0]]
            e = b[term[0]]
            return t[e.sv if term[1] == 's' else e.fv]
        for t in all_worlds:
            if all(c.lo <= value(t, c.y) - value(t, c.x) <= c.hi for c in live):
                return True
    return False


class _NoSynthetic:
    """A stand-in for `Times` when a fact's condition is read on a patient's own events: none of them is a point
    `_Occurrence` adds."""
    synthetic = frozenset()


TIMES_STUB = _NoSynthetic()


def oracle_case(rng):
    """One random small network for the oracle: a budgeted case's query and patient, one of its relaxation sets, each
    step's candidates as its domain (no filtering, so the check meets every event), random order facts. None when a
    domain is empty or the brute force would be too large."""
    q, p = rng.choice(BUDGET_GENERATORS)[1](rng)
    times = tg.patient_times(p)
    sets = [()] + [chosen for _, chosen in tg.relaxation_sets(q)]
    plan = tg._Plan(q, rng.choice(sets))
    step_ids = [s['id'] for s in q['steps']]
    domains = {s: [r[tg._EVENT] for r in plan.candidates(s, times)] for s in step_ids}
    if not all(domains.values()):
        return None
    facts = oracle_facts(rng, step_ids, [e for d in domains.values() for e in d])
    return q, p, times, step_ids, domains, plan.constraints, facts


def oracle_check(rng, refute=None, max_work=60_000):
    """One oracle case: (ran, refuted, wrong), wrong meaning the check refuted a network some binding satisfies."""
    case = oracle_case(rng)
    if case is None:
        return False, False, False
    q, p, times, step_ids, domains, constraints, facts = case
    refuted = (refute or tg._hull_refutes)(step_ids, domains, constraints, facts, times)
    if not refuted:
        return True, False, False
    # The size guard comes before the worlds are enumerated (D48 review, S3): `count_worlds` is the product of the
    # variables' range widths, an upper bound on their number, computed without building them.
    horizon = worlds._horizon(q, p)
    if math.prod(len(d) for d in domains.values()) * worlds.count_worlds(p, horizon) > max_work:
        return False, False, False
    _, all_worlds = worlds.worlds(p, horizon)
    return True, True, satisfiable(step_ids, domains, constraints, facts, p, all_worlds)


def planted_hull_defects():
    """D48's planted defects, each a replacement for `_hull_refutes` built on the real one."""
    real = tg._hull_refutes
    unconditional = lambda facts: [tg.OrderFact(c.x, c.y, c.lo, c.hi, c.source, None) for c in facts]
    tighter = lambda cs: [replace(c, lo=c.lo + 1) if c.lo != -tg.INF else c for c in cs]
    return {
        'refutes always': lambda ids, d, cs, fs, t: True,
        'the refutation inverted': lambda ids, d, cs, fs, t: not real(ids, d, cs, fs, t),
        "each step's hull from its first event only": lambda ids, d, cs, fs, t: real(ids, {s: d[s][:1] for s in d}, cs, fs, t),
        'every fact applied whatever its condition': lambda ids, d, cs, fs, t: real(ids, d, cs, unconditional(fs), t),
        'a lower bound off by one': lambda ids, d, cs, fs, t: real(ids, d, tighter(cs), fs, t),
    }


def cycle_case(n=(5, 10, 12, 30), budget=10_000):
    """D48: a set no binding satisfies that pairwise tests cannot see, with a search tree larger than its budget. A, B
    and C form a cycle with negative total length whichever events are bound (C at least B, B at least A + 10, C at most
    A + 2), each pair plausible alone over wide ranges; D, related to A only, is searched before C (fewer events) and
    multiplies the dead ends, as S3 does in seed 44's patient."""
    events = []
    for step, count in zip('ADBC', n):
        events += [event(f'{step.lower()}{i}', step.lower(), (i, i + 60)) for i in range(count)]
    q = query([{'id': s, 'concept': s.lower()} for s in 'ABCD'],
              [{'id': 'AB', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 10},
               {'id': 'AC', 'kind': 'after', 'from': 'A', 'to': 'C', 'max': 2},
               {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 0},
               {'id': 'AD', 'kind': 'after', 'from': 'A', 'to': 'D', 'min': -100, 'max': 100}],
              search_budget=budget)
    return q, patient(events, (0, 1000))


def during_cycle_case(n=(4, 9, 11, 25), budget=40_000):
    """D48 review, S2: seed 44's shape with `during`. A is a point (so its exposure ends where it starts); B starts
    during A, C during A with 2 days' grace, and C at least 10 after B: C is within A + 2 and at least A + 10, whichever
    events are bound. Each pair is plausible alone over wide ranges; D, related to A only, is searched before C."""
    events = []
    for step, count in zip('ADBC', n):
        events += [event(f'{step.lower()}{i}', step.lower(), (i, i + 60)) for i in range(count)]
    q = query([{'id': s, 'concept': s.lower()} for s in 'ABCD'],
              [{'id': 'AB', 'kind': 'during', 'from': 'A', 'to': 'B'},
               {'id': 'AC', 'kind': 'during', 'from': 'A', 'to': 'C', 'grace': 2},
               {'id': 'BC', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 10},
               {'id': 'AD', 'kind': 'after', 'from': 'A', 'to': 'D', 'min': -100, 'max': 100}],
              search_budget=budget)
    return q, patient(events, (0, 1000))


def linked_cycle_case(budget=40_000):
    """D48 review, S2: `cycle_case` with linked variables: each of the first five B events names an A event's start
    variable (one time for both), and two C events share a variable with each other, so the search meets linked records
    (the hull network leaves those links out, which only widens it)."""
    q, p = cycle_case(budget=budget)
    for e in p['events']:
        if e['id'][0] == 'b' and int(e['id'][1:]) < 5:
            k = int(e['id'][1:])
            e['start_var'], e['start'] = f'a{k}.s', [k, k + 60]
        if e['id'] in ('c0', 'c1'):
            e['start_var'], e['start'] = 'cshared', [0, 60]
    return q, p


def mid_tree_cases():
    """The constructed cases that refute mid-tree, each with a satisfiable variant (one relation relaxed so the cycle
    no longer has a negative length, the search still running)."""
    plain, during, linked = cycle_case(budget=40_000), during_cycle_case(), linked_cycle_case()
    loosen = lambda case, rid, **change: ({**case[0], 'relations': [{**r, **change} if r['id'] == rid else r
                                                                     for r in case[0]['relations']]}, case[1])
    return {'cycle': (plain, loosen(plain, 'BC', min=-100)),
            'during': (during, loosen(during, 'BC', min=-100)),
            'linked': (linked, loosen(linked, 'BC', min=-100))}


# D48b: two of D48's 26 cases (seed d48-rule, generator `during`), each main's own result, whose relaxed set's exact search
# stopped at the case's small budget, so its `possible` claim cannot also claim that no binding is exact.
STOPPED_RELAXED_MATCH = (
    query([{'id': 'A', 'concept': 'y', 'occurrence': 'any'}, {'id': 'B', 'concept': 'y', 'occurrence': 'last'}],
          [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': 0},
           {'id': 'w', 'kind': 'after', 'from': 'START', 'to': 'A', 'min': 1}],
          scope='any', relaxations=[{'id': 'wd', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'x'}],
          budget=1, search_budget=1),
    patient([{'id': 'e0', 'concepts': ['x', 'y'], 'start': [4, 8]},
             {'id': 'e1', 'concepts': ['y'], 'start': [1, 3], 'end': [5, 7]},
             {'id': 'z0', 'concepts': ['x', 'any'], 'start': [2, 2], 'end': [4, 4]},
             {'id': 'z1', 'concepts': ['y', 'any'], 'start': [2, 2], 'end': [4, 4]},
             {'id': 'z2', 'concepts': ['x', 'any'], 'start': [3, 3], 'end': [3, 3]},
             {'id': 'z3', 'concepts': ['y', 'any'], 'start': [3, 3]}, {'id': 'z4', 'concepts': ['y', 'any'], 'start': [4, 4]}],
            (2, 5), 'P'))
STOPPED_RELAXED = (
    query([{'id': 'A', 'concept': 'x', 'occurrence': 'last'}, {'id': 'B', 'concept': 'y', 'occurrence': 'any'}],
          [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': 1}],
          scope='within', relaxations=[{'id': 'wd', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'A', 'concept': 'y'}],
          budget=1, search_budget=3),
    patient([{'id': 'e0', 'concepts': ['x', 'y'], 'start': [2, 4], 'end': [6, 7]},
             {'id': 'e1', 'concepts': ['x', 'y'], 'start': [3, 6]}, {'id': 'z0', 'concepts': ['y', 'any'], 'start': [3, 3]},
             {'id': 'z1', 'concepts': ['x', 'y', 'any'], 'start': [1, 1]},
             {'id': 'z2', 'concepts': ['x', 'y', 'any'], 'start': [6, 6]},
             {'id': 'z3', 'concepts': ['x', 'any'], 'start': [1, 1]}, {'id': 'z4', 'concepts': ['x', 'any'], 'start': [7, 7]}],
            (0, 6), 'P'))


class StoppedRelaxedClaimTests(unittest.TestCase):
    """D48b: the worlds check (`check`, not `check_derived`) reads a `relaxed` result with `complete: false`, and a relaxed
    match beside `unresolved` with reason `SEARCH_BUDGET_EXHAUSTED`, as claiming only that their binding reaches
    `possible`; a wrong claim on a complete search, or beside an order-uncertain `unresolved`, is still flagged."""

    def test_the_two_shapes_are_not_flagged_and_their_strict_twins_still_are(self):
        q, p = STOPPED_RELAXED_MATCH
        with hull_switch(False):
            r = tg.match(q, p)
        self.assertEqual((r['status'], r['reason'], r['relaxed_match']['certainty']),
                         ('unresolved', 'SEARCH_BUDGET_EXHAUSTED', 'possible'))
        self.assertEqual(worlds.check(r, q, p), [])
        # With the budget raised the set is exact, so the strict reading of the same match is wrong.
        self.assertEqual(unhulled({**q, 'search_budget': 40_000}, p)['status'], 'exact')
        twin = {**r, 'reason': 'OCCURRENCE_ORDER_UNCERTAIN', 'uncertain_steps': ['B']}
        self.assertEqual(worlds.check(twin, q, p), ['the relaxed match beside unresolved does not reach its certainty'])
        q, p = STOPPED_RELAXED
        with hull_switch(False):
            r = tg.match(q, p)
        self.assertEqual((r['status'], r['certainty'], r['complete']), ('relaxed', 'possible', False))
        self.assertEqual(worlds.check(r, q, p), [])
        self.assertEqual(unhulled({**q, 'search_budget': 40_000}, p)['certainty'], 'exact')
        complete = {**r, 'complete': True}
        self.assertEqual(worlds.check(complete, q, p), ["relaxed possible by ['wd'], which its binding does not reach"])
        # The coordinator's C1: at a relaxed result only the incomplete shape withdraws the claim; a note does not, as
        # before D48b (neither EXACT_SEARCH_STOPPED nor the excluded-records mark, over either reading).
        for note in ('EXACT_SEARCH_STOPPED', 'EXCLUDED_RECORDS_MAY_MAKE_EXACT'):
            for whole in (False, True):
                with self.subTest(note=note, whole=whole):
                    self.assertEqual(worlds.check({**complete, 'note': note}, q, p, whole=whole),
                                     ["relaxed possible by ['wd'], which its binding does not reach"])

    def test_the_reading_by_shape(self):
        relaxed = {'status': 'relaxed', 'certainty': 'possible', 'complete': False}
        self.assertTrue(worlds.stopped_relaxed(relaxed))
        self.assertFalse(worlds.stopped_relaxed({**relaxed, 'complete': True}))
        self.assertFalse(worlds.stopped_relaxed({'status': 'possible', 'complete': False}))
        match = {'certainty': 'possible'}
        stopped = {'status': 'unresolved', 'reason': 'SEARCH_BUDGET_EXHAUSTED', 'relaxed_match': match}
        self.assertFalse(worlds.claims_no_exact(match, False, stopped))
        self.assertTrue(worlds.claims_no_exact(match, False, {**stopped, 'reason': 'OCCURRENCE_ORDER_UNCERTAIN'}))
        self.assertTrue(worlds.claims_no_exact({'certainty': 'possible'}, False, stopped))  # not the match beside it
        possible = {'status': 'possible', 'complete': False}  # a `possible` result: its note alone, as before
        self.assertTrue(worlds.claims_no_exact(possible, False, possible))
        self.assertFalse(worlds.claims_no_exact({**possible, 'note': 'EXACT_SEARCH_STOPPED'}, False, possible))


class HullCheckTests(unittest.TestCase):
    """D48: a joint search that reaches HULL_AFTER steps checks once whether its steps' hulls admit any choice of times
    (`_hull_refutes`); no solution ends the search complete and empty. The check never refutes a satisfiable network
    (a brute-force oracle), results stay sound and equal to the truth and the reference, a decided result never changes,
    and the planted defects are caught."""

    @classmethod
    def setUpClass(cls):
        cls.cases = budget_cases()

    def test_the_cycle_case_moves_from_stopped_to_none_as_a_large_budget_decides_it(self):
        q, p = cycle_case()
        old = unhulled(q, p)
        self.assertEqual((old['status'], old['reason']), ('unresolved', 'SEARCH_BUDGET_EXHAUSTED'))
        new, ran, refuted = hull_runs(q, p, after=tg.HULL_AFTER)
        self.assertEqual(new, {'patient_id': 'P1', 'status': 'none', 'complete': True})
        self.assertEqual((ran, refuted), (1, 1))
        self.assertEqual(unhulled({**q, 'search_budget': 1_000_000}, p), new)
        # The phase is reported complete, with the steps spent and the mark, under its own method.
        times, plan = tg.patient_times(p), tg._Plan(q, ())
        phase = tg.decide(q, times, (), q['search_budget'], plan)['possible']
        self.assertEqual(phase, {'found': False, 'complete': True, 'method': 'bounded_backtracking',
                                 'search_steps': tg.HULL_AFTER, 'hull_refuted': True})
        with hull_switch(False):
            phase = tg.decide(q, times, (), q['search_budget'], plan)['possible']
        self.assertEqual((phase['complete'], phase['search_steps'], 'hull_refuted' in phase), (False, 10_001, False))

    def test_a_search_within_the_threshold_or_with_a_small_budget_never_checks(self):
        q, p = cycle_case(budget=tg.HULL_AFTER)
        new, ran, _ = hull_runs(q, p, after=tg.HULL_AFTER)
        self.assertEqual((ran, new['reason']), (0, 'SEARCH_BUDGET_EXHAUSTED'))
        self.assertIsInstance(tg._meter(tg.HULL_AFTER, None), tg.Budget)
        self.assertNotIsInstance(tg._meter(tg.HULL_AFTER, None), tg._HullBudget)
        self.assertIsInstance(tg._meter(tg.HULL_AFTER + 1, None), tg._HullBudget)
        with hull_switch(False):
            self.assertNotIsInstance(tg._meter(40_000, None), tg._HullBudget)
        # The budgeted cases (budgets 1 to 12) at the default threshold: no check, and main's result.
        for q, p in self.cases[::10]:
            new, ran, _ = hull_runs(q, p, after=tg.HULL_AFTER)
            self.assertEqual((ran, new), (0, unhulled(q, p)))

    def test_a_search_the_check_does_not_refute_takes_exactly_the_steps_it_took(self):
        q, p = cycle_case()
        # C at least B - 100: the cycle stays (so the search runs) but its length is no longer negative.
        q = {**q, 'relations': [{**r, 'min': -100} if r['id'] == 'BC' else r for r in q['relations']]}
        times, plan = tg.patient_times(p), tg._Plan(q, ())
        calls, inner = [], tg._hull_refutes
        tg._hull_refutes = lambda *a: calls.append(inner(*a)) or calls[-1]
        try:
            with hull_switch(True, 1):
                on = tg.decide(q, times, (), 40_000, plan)
        finally:
            tg._hull_refutes = inner
        with hull_switch(False):
            off = tg.decide(q, times, (), 40_000, plan)
        self.assertEqual(calls, [False])
        self.assertEqual(on['possible']['method'], 'bounded_backtracking')
        self.assertEqual(on, off)

    def test_a_refutation_mid_tree_unwinds_complete_at_every_depth_and_shape(self):
        # D48 review, S2: the check fires at step HULL_AFTER with a partial binding on the stack (thresholds from the
        # first descent down to deep in the tree), and the search unwinds level by level to a complete, empty phase.
        for name, (refuted, satisfied) in mid_tree_cases().items():
            q, p = refuted
            times, plan = tg.patient_times(p), tg._Plan(q, ())
            large = unhulled({**q, 'search_budget': 1_000_000}, p)
            self.assertEqual((large['status'], large['complete']), ('none', True), name)
            for after in (2, 3, 4, 5, 9, 17, 60, 333, 999):
                with self.subTest(shape=name, after=after):
                    new, ran, hits = hull_runs(q, p, after=after)
                    self.assertEqual((new, ran, hits), (large, 1, 1))
                    with hull_switch(True, after):
                        phase = tg.decide(q, times, (), q['search_budget'], plan)['possible']
                    self.assertEqual(phase, {'found': False, 'complete': True, 'method': 'bounded_backtracking',
                                             'search_steps': after, 'hull_refuted': True})
            q, p = satisfied
            times, plan = tg.patient_times(p), tg._Plan(q, ())
            with hull_switch(False):
                off = tg.decide(q, times, (), q['search_budget'], plan)
            for after in (1, 2, 3, 5):
                with self.subTest(shape=name, satisfiable=True, after=after):
                    with hull_switch(True, after):
                        self.assertEqual(tg.decide(q, times, (), q['search_budget'], plan), off)
                    self.assertEqual(hull_runs(q, p, after=after)[0], unhulled(q, p))

    def test_budgeted_cases_hold_with_the_check_mid_search(self):
        # D48 review, S2: the generators at HULL_AFTER 2 and 3, where the check fires after a first descent.
        for after in (2, 3):
            seen = Counter()
            for i, (q, p) in enumerate(self.cases):
                self.assertEqual(d48_check(q, p, seen, after=after), [], f'after {after}, case {i}: {q} {p}')
            self.assertGreater(seen['checks'], 0, seen)

    def test_budgeted_cases_are_sound_decided_like_the_truth_and_move_only_from_undecided(self):
        seen = Counter()
        for i, (q, p) in enumerate(self.cases):
            failures = d48_check(q, p, seen)
            self.assertEqual(failures, [], f'case {i}: {q} {p}')
        # The check ran and refuted, and moved stopped searches, so the comparison means something (a search with a
        # budget of 1 is never checked: its limit does not exceed HULL_AFTER).
        self.assertGreater(seen['refuted'], 40, seen)
        self.assertGreater(seen['to a decision'], 4, seen)

    def test_the_check_never_refutes_a_network_some_binding_satisfies(self):
        rng = random.Random('d48-oracle')
        counted = Counter()
        while counted['refuted'] < 300:
            ran, refuted, wrong = oracle_check(rng)
            counted['ran'] += ran
            counted['refuted'] += refuted
            self.assertFalse(wrong)
        self.assertGreater(counted['ran'], counted['refuted'])

    def test_planted_defects_are_caught(self):
        for name, planted in planted_hull_defects().items():
            with self.subTest(defect=name):
                saved = tg._hull_refutes
                tg._hull_refutes = planted
                try:
                    caught = sum(bool(d48_check(q, p, Counter())) for q, p in self.cases[:600])
                finally:
                    tg._hull_refutes = saved
                rng = random.Random(f'd48-oracle-{name}')
                wrong = sum(oracle_check(rng, planted)[2] for _ in range(400))
                self.assertGreater(caught + wrong, 0)


class ScopedCertaintyTests(unittest.TestCase):
    """W4 (L2): `_refused`, a complete binding's joint certainty tested on each constraint group's scope (its steps and
    every step a fact names) and memoised, refuses exactly where `_certain_jointly` over the whole binding refuses some
    group, in both exact phases with facts (D31's `_exact_with_facts`, D35's `_split_exact`), and so changes no answer
    (the switch `_SCOPED`). Each part of the argument is needed: facts left out of a scope's network, a memo keyed
    without the scope's events, or a scope without the steps the facts name, each refuses a binding the whole test
    accepts. These run with the model off and `_refused` asked at every complete binding (`LATE`), so that it sees
    every binding."""

    @classmethod
    def setUpClass(cls):
        cls.cases = envelope_cases() + split_cases()

    def setUp(self):
        self.late, tg._ModelBounds.LATE, tg._MODEL = tg._ModelBounds.LATE, 1, False

    def tearDown(self):
        tg._ModelBounds.LATE, tg._MODEL = self.late, True

    def refusals(self, refused=None):
        """{(phase, refused): calls}, and the calls where `refused` (default `_refused`) and the whole binding's test
        disagree, over every case."""
        seen, disagree, inner = Counter(), [], tg._refused
        planted = refused or inner
        def spy(scopes, memo, tag, binding, facts, times):
            out = planted(scopes, memo, tag, binding, facts, times)
            whole = any(not tg._certain_jointly(binding, group, facts, times) for _, group in scopes)
            seen[('split' if tag is not None else 'envelope', out)] += 1
            if out != whole:
                disagree.append((tag, sorted(binding)))
            return out
        tg._refused = spy
        try:
            for q, p in self.cases:
                tg.match(q, p)
        finally:
            tg._refused = inner
        return seen, disagree

    def test_a_refusal_is_the_whole_bindings_and_both_phases_refuse(self):
        seen, disagree = self.refusals()
        self.assertEqual(disagree, [])
        self.assertGreater(seen[('envelope', True)], 40, seen)
        self.assertGreater(seen[('split', True)], 80, seen)

    def test_no_answer_changes(self):
        for i, (q, p) in enumerate(self.cases):
            new = tg.match(q, p)
            tg._SCOPED = False
            try:
                old = tg.match(q, p)
            finally:
                tg._SCOPED = True
            with self.subTest(case=i):
                self.assertEqual(new, old, (q, p))

    def test_planted_defects_in_the_scoped_test(self):
        inner = tg._refused
        without_facts = lambda scopes, memo, tag, binding, facts, times: inner(scopes, {}, tag, binding, [], times)
        unkeyed = {}
        def keyed_without_events(scopes, memo, tag, binding, facts, times):
            for scope, group in scopes:
                if (tag, scope) not in unkeyed:
                    unkeyed[(tag, scope)] = tg._certain_jointly({s: binding[s] for s in scope}, group, facts, times)
                if not unkeyed[(tag, scope)]:
                    return True
            return False
        for name, planted in (('facts left out of a scope', without_facts),
                              ('a memo keyed without the events', keyed_without_events)):
            unkeyed.clear()
            with self.subTest(defect=name):
                self.assertGreater(len(self.refusals(planted)[1]), 0)

    def test_a_fact_through_a_step_the_constraint_does_not_name(self):
        """B - A >= 0 is certain only through the facts A <= H <= B; X is named by nothing. The scope of the constraint
        is A, H and B (not every step, so `_refused` tests it), and it is certain there; without H it is not."""
        times = tg.patient_times(patient([event('a', 'K', (0, 10)), event('h', 'K', (0, 10)), event('b', 'K', (0, 10)),
                                          event('x', 'K', (0, 10))], (0, 10)))
        binding = {s: e for s, e in zip('AHBX', times.events)}
        facts = [tg.OrderFact(('A', 's'), ('H', 's'), 0, math.inf, 'order'),
                 tg.OrderFact(('H', 's'), ('B', 's'), 0, math.inf, 'order')]
        constraint = tg.Constraint(('A', 's'), ('B', 's'), 0, math.inf, 'r')
        scopes = tg._scopes([constraint], facts, list('AHBX'))
        self.assertEqual(scopes, [(('A', 'H', 'B'), [constraint])])
        self.assertTrue(tg._certain_jointly(binding, [constraint], facts, times))
        self.assertFalse(tg._refused(scopes, {}, None, binding, facts, times))
        narrow = tg._scopes([constraint], [], list('AHBX'))
        self.assertEqual(narrow, [(('A', 'B'), [constraint])])
        self.assertTrue(tg._refused(narrow, {}, None, binding, facts, times))


class ModelBoundsTests(unittest.TestCase):
    """W4 (L2): the exact phases with facts refuse a complete binding by the bounds of one network over every candidate
    (`_ModelBounds`), and pass over a last step none of whose candidates survives them. Every refusal and every
    candidate passed over is one `_certain_jointly` refuses, in both phases (D31's `_exact_with_facts`, D35's
    `_split_exact`); no answer changes (the switch `_MODEL`, with `_SCOPED`); and a model without the facts, or with
    them reversed, is caught. The model is built at the first complete binding here (`LATE`), so that the small cases
    use it."""

    @classmethod
    def setUpClass(cls):
        cls.cases = envelope_cases() + split_cases()

    def setUp(self):
        self.late, tg._ModelBounds.LATE = tg._ModelBounds.LATE, 1

    def tearDown(self):
        tg._ModelBounds.LATE = self.late

    def check(self, build=None):
        """{(phase, what): count}, and the refusals `_certain_jointly` does not make, over every case."""
        seen, wrong, phase = Counter(), [], ['envelope']
        refutes, survivors, inner_build, split = (tg._ModelBounds.refutes, tg._ModelBounds.survivors,
                                                  tg._ModelBounds._build, tg._split_exact)
        def spy_refutes(model, b):
            out = refutes(model, b)
            seen[(phase[-1], 'refuted' if out else 'tested')] += 1
            if out and tg._certain_jointly(b, model.constraints, model.facts, model.times):
                wrong.append(('refutes', phase[-1], sorted(b)))
            return out
        def spy_survivors(model, b, step, candidates):
            out = survivors(model, b, step, candidates)
            if out is not None:
                for i, e in enumerate(candidates):
                    if i not in out:
                        seen[(phase[-1], 'passed over')] += 1
                        if tg._certain_jointly({**b, step: e}, model.constraints, model.facts, model.times):
                            wrong.append(('survivors', phase[-1], sorted(b)))
            return out
        def spy_split(*a):
            phase.append('split')
            try:
                return split(*a)
            finally:
                phase.pop()
        tg._ModelBounds.refutes, tg._ModelBounds.survivors, tg._split_exact = spy_refutes, spy_survivors, spy_split
        if build is not None:
            tg._ModelBounds._build = lambda model: build(model, inner_build)
        try:
            for q, p in self.cases:
                tg.match(q, p)
        finally:
            tg._ModelBounds.refutes, tg._ModelBounds.survivors, tg._split_exact = refutes, survivors, split
            tg._ModelBounds._build = inner_build
        return seen, wrong

    def test_every_refusal_is_certaintys_and_both_phases_refuse(self):
        seen, wrong = self.check()
        self.assertEqual(wrong, [])
        for key in (('envelope', 'refuted'), ('split', 'refuted'), ('envelope', 'passed over'), ('split', 'passed over')):
            self.assertGreater(seen[key], 20, (key, seen))

    def test_no_answer_changes(self):
        for i, (q, p) in enumerate(self.cases):
            new = tg.match(q, p)
            tg._MODEL = tg._SCOPED = False
            try:
                old = tg.match(q, p)
            finally:
                tg._MODEL = tg._SCOPED = True
            with self.subTest(case=i):
                self.assertEqual(new, old, (q, p))

    def test_planted_defects_in_the_model(self):
        def without_facts(model, build):
            facts, model.facts = model.facts, []
            try:
                return build(model)
            finally:
                model.facts = facts
        def reversed_facts(model, build):
            facts = model.facts
            model.facts = [replace(c, x=c.y, y=c.x) for c in facts]
            try:
                return build(model)
            finally:
                model.facts = facts
        for name, planted in (('the model without the facts', without_facts),
                              ('the model with the facts reversed', reversed_facts)):
            with self.subTest(defect=name):
                self.assertGreater(len(self.check(planted)[1]), 0)


# W4 (L2) review F2: a case of fresh draws (`tiny`) whose last step's survivors depend on the other step's event: the model's
# memo keyed without that event answers `possible` {e2, e2, e2}; the truth is `exact` on e1.
SURVIVORS_CASE = (
    query([{'id': 'A', 'concept': 'x', 'occurrence': 'last'}, {'id': 'B', 'concept': 'x', 'occurrence': 'any'},
           {'id': 'C', 'concept': 'x', 'occurrence': 'any'}],
          [{'id': 'r1', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': -2, 'max': 2},
           {'id': 'r2', 'kind': 'during', 'from': 'B', 'to': 'C', 'grace': 0},
           {'id': 'anchor', 'kind': 'after', 'from': 'END', 'to': 'B', 'max': 0}],
          scope='within', relaxations=[], budget=1, search_budget=10_000_000),
    patient([event('e0', 'x', (1, 1), (1, 2), 'any'), event('e1', 'x', (3, 7), None, 'any'),
             event('e2', 'x', (1, 4), (4, 6), 'any'), event('e3', 'x', (1, 5), None, 'any')], (1, 7)))
# W4 (L2) review F3: a case of fresh draws (`tiny`) where the model refutes some of the last step's candidates and the
# search accepts a later one: passing over the step when any candidate is refuted (not all) loses that binding, and the
# set goes on to the target split.
PARTLY_REFUTED_CASE = (
    query([{'id': 'A', 'concept': 'y', 'occurrence': 'first'}, {'id': 'B', 'concept': 'x', 'occurrence': 'any'},
           {'id': 'C', 'concept': 'x', 'occurrence': 'any'}],
          [{'id': 'r1', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': 2},
           {'id': 'r2', 'kind': 'after', 'from': 'B', 'to': 'C', 'min': 0}],
          scope='any', relaxations=[], budget=1, search_budget=10_000_000),
    patient([event('e0', 'x', (2, 3), None, 'y', 'any'), event('e1', 'x', (1, 4), None, 'any'),
             event('e2', 'x', (2, 3), None, 'y', 'any')], (4, 5)))


class ExactPhaseOracleTests(unittest.TestCase):
    """W4 (L2) review F1-F4: the refusals of `_refused` and `_ModelBounds` checked against oracles that do not share
    their code. Each exact phase with facts gives the same answer, binding, completion and step count with the switches
    on and off, also at small search budgets (so a passover must spend a step per candidate); each built model's matrix
    is an independent Floyd-Warshall over the same nodes and edges; `survivors` is `refutes` candidate by candidate;
    `_refused` is its memo-free self; two fixed cases and a memo case each part of the code is needed for; and the
    model's size is capped. The model is built at the first complete binding (`LATE`), so that the small cases use it."""

    BUDGETS = (1, 2, 3, 4, 6, 9, 13, 20, 30, 45, 70, 100)

    @classmethod
    def setUpClass(cls):
        cls.cases = envelope_cases() + split_cases()

    def setUp(self):
        self.late, tg._ModelBounds.LATE = tg._ModelBounds.LATE, 1

    def tearDown(self):
        tg._ModelBounds.LATE = self.late
        tg._MODEL = tg._SCOPED = True

    def runs(self, q, p, on):
        """The answer, and each exact phase's (phase, found, complete, search_steps), with both switches on or off."""
        log, inner_e, inner_s = [], tg._exact_with_facts, tg._split_exact
        def spy(name, inner):
            def run(*a):
                out = inner(*a)
                log.append((name, out.get('found'), out.get('complete'), out.get('search_steps')))
                return out
            return run
        tg._exact_with_facts, tg._split_exact = spy('envelope', inner_e), spy('split', inner_s)
        tg._MODEL = tg._SCOPED = on
        try:
            return tg.match(q, p), log
        finally:
            tg._exact_with_facts, tg._split_exact = inner_e, inner_s
            tg._MODEL = tg._SCOPED = True

    def test_every_exact_phase_is_the_same_search_at_every_budget(self):
        ran = []
        for i, (q, p) in enumerate(self.cases):
            on, off = self.runs(q, p, True), self.runs(q, p, False)
            with self.subTest(case=i):
                self.assertEqual(on, off, (q, p))
            if on[1]:
                ran.append((q, p))
        self.assertGreater(len(ran), 300)
        for i, (q, p) in enumerate(ran[:400]):
            for budget in self.BUDGETS:
                small = {**q, 'search_budget': budget}
                with self.subTest(case=i, budget=budget):
                    self.assertEqual(self.runs(small, p, True), self.runs(small, p, False), (small, p))

    @staticmethod
    def closure(model):
        """An independent Floyd-Warshall over the model's nodes: ranges, `Times.gap` on linked pairs, every applying
        fact pair. (index, distances, feasible)."""
        t, inf = model.times, math.inf
        nodes = sorted({v for s in model.step_ids for e in model.domains[s] for v in (e.sv, e.fv)})
        nodes += [('anchor', a) for a in tg.ANCHORS]
        ix = {v: k + 1 for k, v in enumerate(nodes)}
        n = len(nodes) + 1
        d = [[0 if i == j else inf for j in range(n)] for i in range(n)]
        for v, k in ix.items():
            lo, hi = t.dom[v]
            d[0][k], d[k][0] = min(d[0][k], hi), min(d[k][0], -lo)
        for u in nodes:
            for v in nodes:
                if u != v and t.linked(u, v):
                    d[ix[u]][ix[v]] = min(d[ix[u]][ix[v]], t.gap(u, v))
        for c in model.facts:
            for ex in model.domains[c.x[0]]:
                for ey in model.domains[c.y[0]]:
                    if c.applies_to(ey, t):
                        x, y = ix[tg._var(c.x, {c.x[0]: ex})], ix[tg._var(c.y, {c.y[0]: ey})]
                        if c.hi != inf:
                            d[x][y] = min(d[x][y], c.hi)
                        if c.lo != -inf:
                            d[y][x] = min(d[y][x], -c.lo)
        for k in range(n):
            for i in range(n):
                if d[i][k] != inf:
                    for j in range(n):
                        if d[i][k] + d[k][j] < d[i][j]:
                            d[i][j] = d[i][k] + d[k][j]
        return ix, d, all(d[i][i] >= 0 for i in range(n))

    def test_each_model_is_its_closure_and_survivors_are_refutes_and_the_memo_is_its_own(self):
        seen, bad = Counter(), Counter()
        build, survivors, refused = tg._ModelBounds._build, tg._ModelBounds.survivors, tg._refused
        def spy_build(model):
            ok = build(model)
            if ok:
                seen['matrix'] += 1
                ix, d, feasible = self.closure(model)
                if not feasible or any(model.distance[model.index[u]][model.index[v]] != d[ix[u]][ix[v]]
                                       for u in ix for v in ix):
                    bad['matrix'] += 1
            return ok
        def spy_survivors(model, b, step, candidates):
            out = survivors(model, b, step, candidates)
            if out is not None:
                seen['survivors'] += 1
                direct = frozenset(i for i, e in enumerate(candidates) if not model.refutes({**b, step: e}))
                bad['survivors'] += out != direct
            return out
        def spy_refused(scopes, memo, tag, binding, facts, times):
            out = refused(scopes, memo, tag, binding, facts, times)
            seen['refused'] += 1
            bad['refused'] += out != refused(scopes, {}, tag, binding, facts, times)
            return out
        tg._ModelBounds._build, tg._ModelBounds.survivors, tg._refused = spy_build, spy_survivors, spy_refused
        try:
            for model in (True, False):  # with the model off, `_refused` sees every complete binding
                tg._MODEL = model
                for q, p in self.cases + [SURVIVORS_CASE, PARTLY_REFUTED_CASE]:
                    tg.match(q, p)
        finally:
            tg._ModelBounds._build, tg._ModelBounds.survivors, tg._refused = build, survivors, refused
            tg._MODEL = True
        self.assertEqual(+bad, Counter(), seen)
        self.assertGreater(seen['matrix'], 1000, seen)
        self.assertGreater(seen['survivors'], 50, seen)
        self.assertGreater(seen['refused'], 1000, seen)

    def test_the_survivors_case(self):
        q, p = SURVIVORS_CASE
        r = tg.match(q, p)
        self.assertEqual((r['status'], r['binding']), ('exact', {'A': 'e1', 'B': 'e1', 'C': 'e1'}))
        self.assertEqual(r, self.runs(q, p, False)[0])

    def test_a_last_step_partly_refuted(self):
        q, p = PARTLY_REFUTED_CASE
        alive = []
        survivors = tg._ModelBounds.survivors
        def spy(model, b, step, candidates):
            out = survivors(model, b, step, candidates)
            alive.append((out, len(candidates)))
            return out
        tg._ModelBounds.survivors = spy
        try:
            r = tg.match(q, p)
        finally:
            tg._ModelBounds.survivors = survivors
        self.assertTrue(any(out is not None and 0 < len(out) < n and min(out) > min(set(range(n)) - out)
                            for out, n in alive), alive)
        self.assertEqual((r['status'], r['method']), ('exact', 'bounded_backtracking_with_order_facts'))
        self.assertEqual(r, self.runs(q, p, False)[0])

    def test_the_scope_memo_keeps_scenarios_apart(self):
        """Two scenarios whose views narrow one split target differently, with the same events: the scope's certainty
        differs, so the memo must not answer one scenario from the other (`tag`). Built at `_refused`: in `_split_exact`
        every edge between targets comes with a fact naming both steps, so two scenarios sharing a scope and its events
        have not yet been seen to differ."""
        times = tg.patient_times(patient([event('t', 'K', (0, 10)), event('x', 'J', (3, 3)), event('y', 'J', (0, 10))],
                                         (0, 10)))
        t, x, y = sorted(times.events, key=lambda e: e.id)
        views = [tg._scenario_view(times, {t: (0, 2)}), tg._scenario_view(times, {t: (5, 8)})]
        constraint = tg.Constraint(('S', 's'), ('X', 's'), 0, math.inf, 'r')
        scopes = tg._scopes([constraint], [], ['S', 'X', 'Y'])
        self.assertEqual(scopes, [(('S', 'X'), [constraint])])
        binding, memo = {'S': t, 'X': x, 'Y': y}, {}
        self.assertFalse(tg._refused(scopes, memo, 0, binding, [], views[0]))
        self.assertTrue(tg._refused(scopes, memo, 1, binding, [], views[1]))
        self.assertFalse(tg._refused(scopes, memo, 0, binding, [], views[0]))

    def test_the_model_is_capped(self):
        """No model over `MAX_VARIABLES` variables (a large-candidate search builds none), and one search's models share
        `CELLS`."""
        times = tg.patient_times(patient([event(f'e{i:03}', 'K', (i, i + 1)) for i in range(600)], (0, 1000)))
        events = sorted(times.events, key=lambda e: e.id)
        constraint = tg.Constraint(('A', 's'), ('B', 's'), 0, math.inf, 'r')
        binding = {'A': events[0], 'B': events[1]}
        def model(domains, cells=None):
            m = tg._ModelBounds(times, ['A', 'B'], domains, [constraint], [], cells)
            m.late = 1
            m.refutes(binding)
            return m
        large = {'A': events[:1], 'B': events}
        self.assertEqual(model(large).size, 600)
        self.assertIsNone(model(large).distance)
        with mock.patch.object(tg._ModelBounds, 'MAX_VARIABLES', 1000):
            self.assertIsNotNone(model(large).distance)
        small = {'A': events[:1], 'B': events[:10]}  # 10 variables, the anchors and zero: 13 * 13 cells
        cells = [200]
        self.assertIsNotNone(model(small, cells).distance)
        self.assertEqual(cells, [200 - 169])
        self.assertIsNone(model(small, cells).distance)


# W4 (L2, A1): a case of fresh draws (`tiny`) whose possible phase passes over the last step under one event of the steps
# before and not under another: an answer memoised without those events passes over a feasible candidate (`none`; the
# truth is `possible`).
DEAD_END_CASE = (
    query([{'id': 'A', 'concept': 'x', 'occurrence': 'first'}, {'id': 'B', 'concept': 'x', 'occurrence': 'first'},
           {'id': 'C', 'concept': 'x', 'occurrence': 'last'}],
          [{'id': 'r1', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': 1},
           {'id': 'r2', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 1, 'max': 4}],
          scope='within', relaxations=[], budget=1, search_budget=10_000_000),
    patient([event('e0', 'x', (3, 3), None, 'any'), event('e1', 'x', (2, 6), None, 'y', 'any'),
             event('e2', 'y', (2, 5), None, 'any')], (3, 4)))

# W4 (L2, A1): a case of fresh draws (`ordered`) where the passover's answer depends on the step before the last: an answer
# memoised by the other steps but computed with that step bound (and another left out) passes over a feasible candidate
# (`none`; the truth is `possible`).
DEAD_END_BEFORE_CASE = (
    query([{'id': 'A', 'concept': 'y', 'occurrence': 'first'}, {'id': 'B', 'concept': 'y', 'occurrence': 'any'},
           {'id': 'C', 'concept': 'x', 'occurrence': 'any'}],
          [{'id': 'r1', 'kind': 'after', 'from': 'B', 'to': 'A', 'max': 0},
           {'id': 'r2', 'kind': 'after', 'from': 'C', 'to': 'A', 'max': -2},
           {'id': 'w', 'kind': 'after', 'from': 'START', 'to': 'B', 'max': 0}],
          relaxations=[], budget=1, search_budget=10_000_000),
    patient([event('e0', 'y', (0, 2)), event('e1', 'y', (2, 3)), event('e2', 'x', (0, 3), None, 'y'),
             event('e3', 'y', (1, 1))], (0, 8), pid='P'))


class DeadEndTests(unittest.TestCase):
    """W4 (L2, A1): the possible phase's search passes over the last step's candidates that are infeasible without the
    step before it (`_dead_ends`). Every search (each `_backtrack`, in every phase) takes the same steps to the same
    binding or stop with the switch `_DEAD_ENDS` on and off, also at small search budgets; every candidate passed over
    is refused by the joint test on the whole binding; and survivors memoised without the events, computed with the
    wrong step left out, a last step passed over whole when some candidate survives, or candidates passed over once a
    search stops testing, are caught."""

    BUDGETS = ExactPhaseOracleTests.BUDGETS

    @classmethod
    def setUpClass(cls):
        cls.cases = envelope_cases() + split_cases() + [DEAD_END_CASE, DEAD_END_BEFORE_CASE]

    def tearDown(self):
        tg._DEAD_ENDS, tg._DEAD_ENDS_SLACK = True, 8

    def test_the_dead_end_cases(self):
        for q, p in (DEAD_END_CASE, DEAD_END_BEFORE_CASE):
            r = tg.match(q, p)
            with self.subTest(case=q['steps']):
                self.assertEqual(r['status'], 'possible')
                self.assertEqual(r, self.searches(q, p, False)[0])

    def searches(self, q, p, on):
        """The answer, and each search's (order, steps, binding ids or None)."""
        log, inner = [], tg._backtrack
        def spy(order, domains, accept, budget, survivors=None):
            out = inner(order, domains, accept, budget, survivors)
            log.append((tuple(order), budget.steps, None if out is None else tuple(sorted((s, e.id) for s, e in out.items()))))
            return out
        tg._backtrack, tg._DEAD_ENDS = spy, on
        try:
            return tg.match(q, p), log
        finally:
            tg._backtrack, tg._DEAD_ENDS = inner, True

    def passovers(self, dead_ends=None):
        """{passed, kept}: candidates passed over and left; and those passed over that the joint test admits."""
        seen, wrong, inner = Counter(), [], tg._dead_ends
        planted = dead_ends or inner
        def spy(order, domains, ok):
            hook = planted(order, domains, ok)
            if hook is None:
                return None
            def check(binding, step, candidates):
                out = hook(binding, step, candidates)
                for i, c in enumerate(candidates):
                    seen['kept' if i in out else 'passed'] += 1
                    if i not in out and ok({**binding, step: c}):
                        wrong.append((sorted(binding), step))
                return out
            return check
        tg._dead_ends = spy
        try:
            for q, p in self.cases:
                tg.match(q, p)
        finally:
            tg._dead_ends = inner
        return seen, wrong

    def test_every_search_is_the_same_at_every_budget(self):
        self.same_at_every_budget()

    def test_every_search_is_the_same_when_testing_stops_at_once(self):
        tg._DEAD_ENDS_SLACK = 0
        try:
            self.same_at_every_budget(floor=5)
        finally:
            tg._DEAD_ENDS_SLACK = 8

    def same_at_every_budget(self, floor=15):
        passed = []
        inner = tg._dead_ends
        for i, (q, p) in enumerate(self.cases):
            hit = []
            def spy(order, domains, ok):
                hook = inner(order, domains, ok)
                def check(b, s, c):
                    out = hook(b, s, c)
                    hit.append(out)
                    return out
                return None if hook is None else check
            tg._dead_ends = spy
            try:
                on = self.searches(q, p, True)
            finally:
                tg._dead_ends = inner
            with self.subTest(case=i):
                self.assertEqual(on, self.searches(q, p, False), (q, p))
            if any(False in out.known.values() for out in hit):
                passed.append((q, p))
        self.assertGreater(len(passed), floor)
        for i, (q, p) in enumerate(passed):
            for budget in self.BUDGETS:
                small = {**q, 'search_budget': budget}
                with self.subTest(case=i, budget=budget):
                    self.assertEqual(self.searches(small, p, True), self.searches(small, p, False), (small, p))

    def test_the_survivors_are_tested_once_and_when_asked(self):
        asked = []
        alive = tg._Alive(lambda i: asked.append(i) or i % 2 == 0)
        self.assertEqual(asked, [])
        self.assertEqual([i in alive for i in (3, 0, 3, 1, 0)], [False, True, False, False, True])
        self.assertEqual(asked, [3, 0, 1])

    def test_every_passover_is_the_joint_tests(self):
        seen, wrong = self.passovers()
        self.assertEqual(wrong, [])
        self.assertGreater(seen['passed'], 50, seen)

    def test_planted_defects_in_the_passover(self):
        def left(binding, step, candidates, out, ok):
            rest = {s: e for s, e in binding.items() if s != out}
            return frozenset(i for i, c in enumerate(candidates) if ok({**rest, step: c}))
        def unkeyed(order, domains, ok):
            if len(order) < 3 or len(domains[order[-2]]) < 2:
                return None
            memo = {}
            def hook(binding, step, candidates):
                if 'out' not in memo:
                    memo['out'] = left(binding, step, candidates, order[-2], ok)
                return memo['out']
            return hook
        def wrong_step(order, domains, ok):
            if len(order) < 3 or len(domains[order[-2]]) < 2:
                return None
            memo = {}
            def hook(binding, step, candidates):
                key = tuple(id(binding[s]) for s in order[:-2])
                if key not in memo:
                    memo[key] = left(binding, step, candidates, order[0], ok)
                return memo[key]
            return hook
        def whole(order, domains, ok):
            if len(order) < 3 or len(domains[order[-2]]) < 2:
                return None
            def hook(binding, step, candidates):
                out = left(binding, step, candidates, order[-2], ok)
                return out if len(out) == len(candidates) else frozenset()
            return hook
        def stopped(order, domains, ok):
            if len(order) < 3 or len(domains[order[-2]]) < 2:
                return None
            memo, seen = {}, [0, 0]
            def hook(binding, step, candidates):
                key = tuple(id(binding[s]) for s in order[:-2])
                if key not in memo:
                    rest = {s: e for s, e in binding.items() if s != order[-2]}
                    def test(i):
                        if seen[True] > seen[False] + tg._DEAD_ENDS_SLACK:
                            return False
                        alive = ok({**rest, step: candidates[i]})
                        seen[alive] += 1
                        return alive
                    memo[key] = tg._Alive(test)
                return memo[key]
            return hook
        for name, planted in (('survivors memoised without the events', unkeyed),
                              ('candidates no longer tested passed over', stopped),
                              ('survivors with the first step left out, memoised by the others', wrong_step),
                              ('the last step passed over whole when some candidate is refused', whole)):
            with self.subTest(defect=name):
                tg._DEAD_ENDS_SLACK = 0 if planted is stopped else 8
                self.assertGreater(len(self.passovers(planted)[1]), 0)


# --- W5: timing from an event's end, and durations ------------------------------------------------------------------------

# The digest of `random_case`'s output (and the rng state it leaves) for 50 seeds of each shape, computed at 41eb70b (W5 plan
# 3.2, finding 9): group W's w4-reference and w4-worlds draw through it, so W5 leaves its stream unchanged and draws after it.
RANDOM_CASE_STREAM_41EB70B = '73353f2f82c79489fc0b585a5759833cc970d8d3ab4737f2059635c827a39b0e'


def end_point_draws(rng, q, p):
    """W5's draws on a `random_case`, from the same rng after it (the development form of S1's `with_w5`): an `"end"` point on
    each non-anchor side of an `after` with probability 0.45, else sometimes an explicit `"start"` (anchors too); a duration
    with probability 0.3; `any`, the widening's concept, taken off some events, so a widening covers some courses and not
    others; alternatives on an end-read step; the widening and `extend_max` moved onto an end-read step and an end-point
    relation. Concepts are carried by exposures and points alike."""
    q, p = deepcopy(q), deepcopy(p)
    for r in q['relations']:
        if r['kind'] != 'after':
            continue
        for side in ('from', 'to'):
            if r[side] in tg.ANCHORS:
                if rng.random() < 0.1:
                    r[side + '_point'] = 'start'
            elif rng.random() < 0.45:
                r[side + '_point'] = 'end'
            elif rng.random() < 0.15:
                r[side + '_point'] = 'start'
    for s in q['steps']:
        if rng.random() < 0.3:
            lo, hi = rng.choice([None, 0, 3, 10]), rng.choice([None, 5, 20, 40])
            if lo is not None and hi is not None and hi < lo:
                hi = None
            s['duration'] = {**({} if lo is None else {'min': lo}), **({} if hi is None else {'max': hi})} or {'min': 0}
    for e in p['events']:  # `random_case` gives every event `any`, the widening's concept: take it off some (review nit 8)
        if rng.random() < 0.3:
            e['concepts'] = [c for c in e['concepts'] if c != 'any']
    ends = sorted(tg.ended_steps(q))
    if ends and rng.random() < 0.15:
        pick = rng.choice(ends)
        next(s for s in q['steps'] if s['id'] == pick)['concept'] = ['x', 'y']
    # review-core-1 finding 3: an ordered plain step and an `any` end-read step on one concept, with an exposure of it whose
    # start overlaps another event's, so the end-read step can bind what the ordered step might (D30's coupling).
    ordered = [s for s in q['steps'] if s['id'] not in ends and s.get('occurrence', 'any') != 'any' and type(s['concept']) is str]
    loose = [s for s in q['steps'] if s['id'] in ends and s.get('occurrence', 'any') == 'any']
    if ordered and loose and rng.random() < 0.5:
        x, y = rng.choice(ordered), rng.choice(loose)
        y['concept'] = x['concept']
        carriers = sorted((e for e in p['events'] if x['concept'] in e['concepts']), key=lambda e: e['start'][0])
        if carriers:  # the ordered step's likeliest target: the earliest carrier for `first`, the latest for `last`
            lo, hi = carriers[0 if x.get('occurrence') == 'first' else -1]['start'] if rng.random() < 0.7 else rng.choice(carriers)['start']
            late = hi + rng.choice([0, 3, 6])
            p['events'].append({'id': 'e-coupled', 'concepts': [x['concept'], 'any'], 'start': [lo, late],
                                'end': [late + rng.choice([0, 2, 8]), rng.choice([None, late + 20])]})
    for x in q['relaxations']:
        if x['kind'] == 'widen_concept' and ends and rng.random() < 0.5:
            x['step'] = rng.choice(ends)
        if x['kind'] == 'extend_max' and rng.random() < 0.5:
            pointed = [r for r in q['relations'] if r['kind'] == 'after' and r.get('max') is not None
                       and 'end' in (r.get('from_point'), r.get('to_point'))]
            if pointed:
                r = rng.choice(pointed)
                x['relation'], x['max'] = r['id'], r['max'] + 15
    tg.validate_query(q)
    tg.validate_patient(p)
    return q, p


def end_point_case(rng):
    q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
    return end_point_draws(rng, q, p)


def end_point_features(q, p):
    """Which of S1's floors a case counts toward (W5 plan 5, S1)."""
    ends = tg.ended_steps(q)
    step = {s['id']: s for s in q['steps']}
    concepts = lambda sid: step[sid]['concept'] if type(step[sid]['concept']) is list else [step[sid]['concept']]
    pairs = Counter(frozenset((r['from'], r['to'])) for r in q['relations'])
    return {'from_end': any(r.get('from_point') == 'end' for r in q['relations']),
            'to_end': any(r.get('to_point') == 'end' for r in q['relations']),
            'explicit_start': any('start' in (r.get('from_point'), r.get('to_point')) for r in q['relations']),
            'duration': any('duration' in s for s in q['steps']),
            'ordered_end_read': any(step[s].get('occurrence', 'any') != 'any' for s in ends),
            'restriction_excludes_a_point': any('end' not in e and set(concepts(s)) & set(e['concepts']) for s in ends
                                                for e in p['events']),
            'shared_variables': any('start_var' in e or 'end_var' in e for e in p['events']),
            'while_taking': any(pairs[frozenset((r['from'], r['to']))] > 1 and 'end' in (r.get('from_point'), r.get('to_point'))
                                for r in q['relations']),
            'extend_on_end_relation': any(x['kind'] == 'extend_max' and 'end' in (
                next(r for r in q['relations'] if r['id'] == x['relation']).get('from_point'),
                next(r for r in q['relations'] if r['id'] == x['relation']).get('to_point')) for x in q['relaxations']),
            'widen_on_end_read': any(x['kind'] == 'widen_concept' and x['step'] in ends for x in q['relaxations']),
            'widening_covers_some_courses': any(x['kind'] == 'widen_concept' and x['step'] in ends
                                                and {x['concept'] in e['concepts'] for e in p['events'] if 'end' in e} == {True, False}
                                                for x in q['relaxations']),
            'alternatives_on_end_read': any(type(step[s]['concept']) is list for s in ends),
            'ordered_plain_beside_end_read': any(sid not in ends and s.get('occurrence', 'any') != 'any' and type(s['concept']) is str
                                                 and any(step[u]['concept'] == s['concept'] and step[u].get('occurrence', 'any') == 'any'
                                                         for u in ends) for sid, s in step.items())}


def w5_tiny_case(rng):
    """`tiny_case` with W5's draws: end points on `after` sides, durations, so that the worlds check can enumerate it."""
    q, p = tiny_case(rng)
    q, p = deepcopy(q), deepcopy(p)
    for r in q['relations']:
        if r['kind'] == 'after':
            for side in ('from', 'to'):
                if r[side] not in tg.ANCHORS and rng.random() < 0.5:
                    r[side + '_point'] = 'end'
    for s in q['steps']:
        if rng.random() < 0.3:
            s['duration'] = rng.choice([{'min': 0}, {'min': 1}, {'max': 1}, {'min': 1, 'max': 2}, {'max': 0}])
    for x in q['relaxations']:
        if x['kind'] == 'extend_max':
            x['max'] = max(x['max'], next(r for r in q['relations'] if r['id'] == x['relation'])['max'])
    tg.validate_query(q)
    return q, p


class EndPointTests(unittest.TestCase):
    """W5: `after` reads either side's start or end, a step may carry a duration, and an end-read step binds only events with an
    end of their own. The engine against the reference (S1 at development size) and the worlds check, with their planted misses;
    the request's refusals; the reserved prefix and the store's `CompiledQuery`; byte-identity without W5's keys."""

    CASES = 1500

    @classmethod
    def setUpClass(cls):
        rng = random.Random('w5-dev-s1-tests')
        cls.cases = [end_point_case(rng) for _ in range(cls.CASES)]

    disagreements = AlternativesTests.disagreements

    def test_random_case_stream_unchanged(self):
        h = hashlib.sha256()
        for shape in ('chain', 'tree', 'graph'):
            for seed in range(50):
                rng = random.Random(f'w5-stream-{shape}-{seed}')
                q, p = random_case(rng, shape, True)
                h.update(json.dumps([q, p, rng.random()], sort_keys=True).encode())
        self.assertEqual(h.hexdigest(), RANDOM_CASE_STREAM_41EB70B)

    def test_s1_the_engine_equals_the_reference_with_end_points_and_durations(self):
        self.assertEqual(self.disagreements(self.cases), [])
        features = Counter(k for q, p in self.cases for k, v in end_point_features(q, p).items() if v)
        statuses = Counter(tg.match(q, p)['status'] for q, p in self.cases)
        # S1's floors at about a tenth of the ruled size (20,000 cases)
        for name, floor in (('from_end', 600), ('to_end', 200), ('duration', 300), ('ordered_end_read', 200),
                            ('restriction_excludes_a_point', 200), ('shared_variables', 100), ('while_taking', 30),
                            ('extend_on_end_relation', 30), ('widen_on_end_read', 30), ('alternatives_on_end_read', 30),
                            ('explicit_start', 100), ('ordered_plain_beside_end_read', 100),
                            ('widening_covers_some_courses', 100)):
            self.assertGreaterEqual(features[name], floor, (name, features))
        self.assertTrue({'exact', 'possible', 'relaxed', 'none'} <= set(statuses), statuses)

    # review-core-1 finding 3: S1 development cases w5-dev-3126 and w5-dev-8268 (drawn before the coupling component), where an
    # ordered plain step and an `any` end-read step share a concept; `_coupled` must count the end-read step as able to bind
    # the ordered step's target, or the engine answers `possible` where the reference proves `exact`.
    COUPLED_CASES = (
        ({'profile': tg.PROFILE_ID, 'scope': 'any', 'budget': 1, 'search_budget': 10_000_000,
          'steps': [{'id': 'A', 'concept': 'y', 'occurrence': 'first'},
                    {'id': 'B', 'concept': ['x', 'y'], 'occurrence': 'any', 'duration': {'min': 3}}],
          'relations': [{'id': 'r0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}],
          'relaxations': [{'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'B', 'concept': 'any'}]},
         {'patient_id': 'P1', 'window': {'start': 10, 'end': 70}, 'events': [
             {'id': 'e0', 'concepts': ['y', 'any'], 'start': [18, 24], 'end': [34, None]},
             {'id': 'e1', 'concepts': ['x', 'any'], 'start': [51, 57]}, {'id': 'e2', 'concepts': ['x', 'any'], 'start': [31, 31]},
             {'id': 'e3', 'concepts': ['x', 'any'], 'start': [58, 60], 'end': [61, 61]},
             {'id': 'e4', 'concepts': ['y', 'any'], 'start': [35, 41]}, {'id': 'e5', 'concepts': ['y', 'any'], 'start': [24, 30]},
             {'id': 'e6', 'concepts': ['x', 'any'], 'start': [62, 62], 'end': [63, 68]}]}),
        ({'profile': tg.PROFILE_ID, 'scope': 'within', 'budget': 1, 'search_budget': 10_000_000,
          'steps': [{'id': 'A', 'concept': 'y', 'occurrence': 'last'},
                    {'id': 'B', 'concept': 'y', 'occurrence': 'any', 'duration': {'max': 20}}],
          'relations': [{'id': 'r0', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'max': 10}],
          'relaxations': [{'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'B', 'concept': 'any'},
                          {'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': 'r0', 'max': 25}]},
         {'patient_id': 'P1', 'window': {'start': 10, 'end': 70}, 'events': [
             {'id': 'e0', 'concepts': ['x', 'any'], 'start': [7, 9]},
             {'id': 'e1', 'concepts': ['y', 'any'], 'start': [63, 65], 'end': [74, 79]},
             {'id': 'e2', 'concepts': ['x', 'any'], 'start': [63, 65]}, {'id': 'e3', 'concepts': ['x', 'any'], 'start': [68, 68]},
             {'id': 'e4', 'concepts': ['y', 'any'], 'start': [56, 56], 'end': [61, 61]},
             {'id': 'e5', 'concepts': ['x', 'any'], 'start': [56, 62], 'end': [71, 71]},
             {'id': 'e6', 'concepts': ['y', 'any'], 'start': [57, 63]}, {'id': 'e7', 'concepts': ['x', 'any'], 'start': [52, 58]},
             {'id': 'e8', 'concepts': ['y', 'any'], 'start': [42, 42]}]}),
    )

    def test_an_end_read_any_step_couples_with_an_ordered_step_of_its_concept(self):
        for k, (q, p) in enumerate(self.COUPLED_CASES):
            with self.subTest(k):
                engine, oracle = tg.match(q, p), ref.match(q, p)
                self.assertEqual(differential_view(engine), differential_view(oracle, reference=True))
                self.assertEqual(engine['status'], 'exact')

    def test_s1_fails_with_end_points_read_as_starts_and_with_points_kept(self):
        real = tg.compile_constraints

        def end_as_start(query, relations):
            during = {r['id'] for r in relations if r['kind'] == 'during'}
            return [tg.Constraint((c.x[0], 's') if c.x[1] == 'f' and c.source not in during and not c.source.startswith('duration:') else c.x,
                                  (c.y[0], 's') if c.y[1] == 'f' and not c.source.startswith('duration:') else c.y, c.lo, c.hi, c.source)
                    for c in real(query, relations)]
        with mock.patch.object(tg, 'compile_constraints', end_as_start):
            self.assertTrue(self.disagreements(self.cases, first=True), 'end_as_start')
        real_applied = tg.applied

        def points_kept(query, relaxations):
            concepts, relations = real_applied(query, relaxations)
            return {k: v[len(tg.ENDED_PREFIX):] if v.startswith(tg.ENDED_PREFIX) else v for k, v in concepts.items()}, relations
        with mock.patch.object(tg, 'applied', points_kept):
            self.assertTrue(self.disagreements(self.cases, first=True), 'points_kept')
        no_duration = lambda query, relations: [c for c in real(query, relations) if not c.source.startswith('duration:')]
        with mock.patch.object(tg, 'compile_constraints', no_duration):
            self.assertTrue(self.disagreements(self.cases, first=True), 'duration_ignored')

    def test_the_worlds_check_finds_no_violation_and_catches_end_as_start(self):
        rng = random.Random('w5-dev-worlds-tests')
        cases = [w5_tiny_case(rng) for _ in range(600)]
        read = Counter()
        for q, p in cases:
            r = tg.match(q, p)
            self.assertEqual(worlds.check(r, q, p), [], (q, p, r))
            if not undecided(r) and not incomplete(r):
                self.assertEqual(worlds.result_key(r), worlds.truth(q, p), (q, p, r))
            read.update(k for k, v in (('end_read', bool(tg.ended_steps(q))), ('duration', any('duration' in s for s in q['steps'])))
                        if v)
        self.assertGreaterEqual(read['end_read'], 200, read)
        self.assertGreaterEqual(read['duration'], 100, read)
        real_applied = tg.applied

        def points_kept(query, relaxations):
            concepts, relations = real_applied(query, relaxations)
            return {k: v[len(tg.ENDED_PREFIX):] if v.startswith(tg.ENDED_PREFIX) else v for k, v in concepts.items()}, relations
        with mock.patch.object(tg, 'applied', points_kept):
            self.assertTrue(any(worlds.check(tg.match(q, p), q, p) for q, p in cases), 'points_kept')

    def test_an_explicit_start_point_is_the_request_without_it(self):
        for q, p in self.cases[:400]:
            plain = deepcopy(q)
            for r in plain['relations']:
                for side in ('from', 'to'):
                    if r.get(side + '_point') == 'start':
                        del r[side + '_point']
            if plain != q:
                self.assertEqual(tg.match(q, p), tg.match(plain, p))
                self.assertEqual(tg.ended_steps(q), tg.ended_steps(plain))
        anchored = query([{'id': 'a', 'concept': 'x'}],
                         [{'id': 'r', 'kind': 'after', 'from': 'START', 'from_point': 'start', 'to': 'a', 'to_point': 'start', 'min': 0}])
        self.assertEqual(tg.ended_steps(anchored), set())
        self.assertEqual(tg.match(anchored, patient([event('e', 'x', (5, 5))])), tg.match(
            query([{'id': 'a', 'concept': 'x'}], [{'id': 'r', 'kind': 'after', 'from': 'START', 'to': 'a', 'min': 0}]),
            patient([event('e', 'x', (5, 5))])))

    def test_a_stopped_course_and_not_a_point_binds_an_end_read_step(self):
        # "a seizure within 7 days after valproate was stopped": the dispensing at 10 does not count, the course ending at 40 does
        stopped = query([{'id': 'v', 'concept': 'vpa'}, {'id': 's', 'concept': 'seizure'}],
                        [{'id': 'r', 'kind': 'after', 'from': 'v', 'from_point': 'end', 'to': 's', 'min': 0, 'max': 7}])
        dispensing, course = event('d', 'vpa', (10, 10)), event('c', 'vpa', (20, 20), (40, 40))
        self.assertEqual(tg.match(stopped, patient([dispensing, event('s1', 'seizure', (12, 12))]))['status'], 'none')
        r = tg.match(stopped, patient([dispensing, course, event('s1', 'seizure', (12, 12)), event('s2', 'seizure', (45, 45))]))
        self.assertEqual((r['status'], r['binding']), ('exact', {'v': 'c', 's': 's2'}))
        # an ongoing course ends any time after its start: possible, never exact
        ongoing = event('o', 'vpa', (20, 20), (20, None))
        self.assertEqual(tg.match(stopped, patient([ongoing, event('s2', 'seizure', (45, 45))]))['status'], 'possible')
        # first and last range over the courses only
        first = query([{'id': 'v', 'concept': 'vpa', 'occurrence': 'first', 'duration': {'min': 0}}])
        self.assertEqual(tg.match(first, patient([dispensing, course]))['binding'], {'v': 'c'})
        # a widening on the step is restricted too
        widened = query([{'id': 'v', 'concept': 'vpa', 'duration': {'min': 5}}], relaxations=[
            {'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'v', 'concept': 'asm'}], budget=1)
        r = tg.match(widened, patient([event('p', 'asm', (3, 3)), event('l', 'asm', (8, 8), (30, 30))]))
        self.assertEqual((r['status'], r['relaxations'], r['binding']), ('relaxed', ['w'], {'v': 'l'}))
        self.assertEqual(tg.match(widened, patient([event('p', 'asm', (3, 3))]))['status'], 'none')
        # a `during` from the step does not restrict it (its meaning is unchanged)
        during = query([{'id': 'v', 'concept': 'vpa'}, {'id': 's', 'concept': 'seizure'}],
                       [{'id': 'r', 'kind': 'during', 'from': 'v', 'to': 's', 'grace': 3}])
        self.assertEqual(tg.match(during, patient([dispensing, event('s1', 'seizure', (12, 12))]))['status'], 'exact')
        self.assertEqual(tg.PreparedQuery(during).ended, {})

    def test_durations_and_end_to_end(self):
        course = event('c', 'vpa', (0, 0), (90, 90))
        for d, want in (({'min': 90}, 'exact'), ({'min': 91}, 'none'), ({'max': 89}, 'none'), ({'min': 10, 'max': 90}, 'exact')):
            self.assertEqual(tg.match(query([{'id': 'v', 'concept': 'vpa', 'duration': d}]), patient([course]))['status'], want, d)
        lasting = query([{'id': 'v', 'concept': 'vpa', 'duration': {'max': 90}}])
        self.assertEqual(tg.match(lasting, patient([event('o', 'vpa', (0, 0), (0, None))]))['status'], 'possible')
        self.assertEqual(tg.match(lasting, patient([event('p', 'vpa', (0, 0))]))['status'], 'none')     # a point has no course
        # B ends 0 to 5 after A ends; meets is [0, 0] from an end: exact only on a shared variable
        ends = query([{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}],
                     [{'id': 'r', 'kind': 'after', 'from': 'a', 'from_point': 'end', 'to': 'b', 'to_point': 'end', 'min': 0, 'max': 5}])
        self.assertEqual(tg.match(ends, patient([event('a1', 'x', (0, 0), (10, 10)), event('b1', 'y', (2, 2), (14, 14))]))['status'],
                         'exact')
        meets = query([{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}],
                      [{'id': 'r', 'kind': 'after', 'from': 'a', 'from_point': 'end', 'to': 'b', 'min': 0, 'max': 0}])
        shared = {**event('b1', 'y', (10, 10), (20, 20)), 'start_var': 'a1.f'}
        self.assertEqual(tg.match(meets, patient([event('a1', 'x', (0, 0), (10, 10)), shared]))['status'], 'exact')
        self.assertEqual(tg.match(meets, patient([event('a1', 'x', (0, 0), (9, 11)), event('b1', 'y', (10, 10), (20, 20))]))['status'],
                         'possible')

    def test_the_request_is_refused_by_name(self):
        ok = [{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}]
        after = {'id': 'r', 'kind': 'after', 'from': 'a', 'to': 'b'}
        refused = (
            (query(ok, [{**after, 'from_point': 'stop'}]), 'INVALID_RELATION_POINT'),
            (query(ok, [{**after, 'to_point': None}]), 'INVALID_RELATION_POINT'),
            (query(ok, [{**after, 'from': 'START', 'from_point': 'end'}]), 'POINT_ON_ANCHOR'),
            (query(ok, [{**after, 'to': 'END', 'to_point': 'end'}]), 'POINT_ON_ANCHOR'),
            (query(ok, [{'id': 'r', 'kind': 'during', 'from': 'a', 'to': 'b', 'to_point': 'end'}]), 'INVALID_RELATION_FIELDS'),
            *((query([{'id': 'a', 'concept': 'x', 'duration': d}]), 'INVALID_DURATION')
              for d in ({}, {'min': -1}, {'min': 5, 'max': 4}, {'min': 1.5}, {'max': True}, {'least': 1}, [1, 2], None, {'min': '1'})),
        )
        for q, code in refused:
            with self.subTest(q=q), self.assertRaisesRegex(tg.TrajectoryError, f'^{code}$'):
                tg.validate_query(q)
        for q in (query(ok, [{**after, 'from_point': 'start', 'to_point': 'end'}]),
                  query(ok, [{**after, 'from': 'START', 'from_point': 'start'}]),
                  query([{'id': 'a', 'concept': 'x', 'duration': {'min': 0}}]),
                  query([{'id': 'a', 'concept': 'x', 'duration': {'min': 3, 'max': 3}}])):
            self.assertIs(tg.validate_query(q), q)

    PREFIX = query([{'id': 'A', 'concept': 'with-end:X'}, {'id': 'B', 'concept': 'Y'}],
                   [{'id': 'r', 'kind': 'after', 'from': 'A', 'from_point': 'end', 'to': 'B', 'min': 0, 'max': 5}])
    PREFIX_PATIENT = patient([event('pt', 'with-end:X', (10, 10)), event('y', 'Y', (12, 12))], (0, 100))

    def test_the_reserved_prefix_is_refused_on_the_facade_in_a_query_that_reads_an_end(self):
        # the reviewer's probe (finding 3): a point carrying `with-end:X` would otherwise bind an end-read step
        from . import api
        for call in (lambda q: tg.match(q, self.PREFIX_PATIENT), lambda q: api.match_events(q, [self.PREFIX_PATIENT]),
                     tg.PreparedQuery, tg.validate_query):
            with self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
                call(deepcopy(self.PREFIX))
        for q in (query([{'id': 'A', 'concept': 'X', 'duration': {'min': 0}}, {'id': 'B', 'concept': ['Y', 'with-end:Z']}]),
                  query([{'id': 'A', 'concept': 'X', 'duration': {'min': 0}}],
                        relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'A', 'concept': 'with-end:Z'}])):
            with self.subTest(q=q), self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
                tg.validate_query(q)
        plain = query([{'id': 'A', 'concept': 'with-end:X'}])       # reads no end: a concept like any other, matched literally
        self.assertIs(tg.validate_query(plain), plain)
        self.assertEqual(tg.match(plain, self.PREFIX_PATIENT)['status'], 'exact')
        # the reference agrees that no point binds the step
        self.assertEqual(ref.match(query([{'id': 'A', 'concept': 'X'}, {'id': 'B', 'concept': 'Y'}], self.PREFIX['relations']),
                                   patient([event('pt', 'X', (10, 10)), event('y', 'Y', (12, 12))], (0, 100)))['status'], 'none')

    def test_the_store_s_compiled_query_carries_its_names_and_a_copy_without_the_type_is_refused(self):
        compiled = tg.CompiledQuery(deepcopy(self.PREFIX))
        self.assertIs(tg.validate_query(compiled), compiled)
        pq = tg.PreparedQuery(compiled)
        self.assertEqual(pq.ended, {})                      # the store tagged its events at load
        tagged = patient([event('c', 'X', (0, 0), (8, 8), 'with-end:X'), event('pt', 'X', (10, 10)), event('y', 'Y', (12, 12))],
                         (0, 100))
        self.assertEqual(tg.match_prepared(pq, tagged)['binding'], {'A': 'c', 'B': 'y'})
        for lost in ({**compiled}, json.loads(json.dumps(compiled)), dict(compiled)):
            with self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
                tg.validate_query(lost)
        # the type allows the prefix on an end-read step or its widening only
        bad = tg.CompiledQuery(query([{'id': 'A', 'concept': 'X', 'duration': {'min': 0}}, {'id': 'B', 'concept': 'with-end:Y'}]))
        with self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
            tg.validate_query(bad)
        widened = tg.CompiledQuery(query([{'id': 'A', 'concept': 'with-end:X', 'duration': {'min': 0}}],
                                         relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'A',
                                                       'concept': 'with-end:Z'}]))
        self.assertIs(tg.validate_query(widened), widened)
        self.assertEqual(tg.applied(widened, widened['relaxations'])[0], {'A': 'with-end:Z'})   # idempotent
        # and requires it there: a query given the type but never compiled is refused, not left to bind nothing (nit 6)
        for uncompiled in (query([{'id': 'A', 'concept': 'X', 'duration': {'min': 1}}]),
                           query([{'id': 'A', 'concept': ['X', 'Y'], 'duration': {'min': 1}}]),
                           query([{'id': 'A', 'concept': 'with-end:X', 'duration': {'min': 0}}],
                                 relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': 1, 'step': 'A', 'concept': 'Z'}])):
            with self.subTest(uncompiled=uncompiled), self.assertRaisesRegex(tg.TrajectoryError, '^RESERVED_CONCEPT_PREFIX$'):
                tg.validate_query(tg.CompiledQuery(uncompiled))

    def test_an_event_already_carrying_a_with_end_name_is_refused_and_a_malformed_patient_by_the_same_code(self):
        q = query([{'id': 'a', 'concept': 'x', 'duration': {'min': 0}}])
        with self.assertRaisesRegex(tg.TrajectoryError, '^ENDED_NAME_COLLISION$'):
            tg.match(q, patient([event('e1', 'x', (5, 5), None, 'with-end:x')]))
        good = event('e1', 'x', (5, 5))
        for p in ([], 'p', None, {}, {'patient_id': ''}, {'patient_id': 'P', 'events': [{'id': 'e1'}]},
                  {'patient_id': 'P', 'events': ['e']}, {'patient_id': 'P', 'events': [{**good, 'concepts': 'x'}]},
                  {'patient_id': 'P', 'events': [{**good, 'start': [5]}]}, patient([good, good])):
            codes = []
            for qq in (query([{'id': 'a', 'concept': 'x'}]), q):
                try:
                    tg.match(qq, p)
                    codes.append(None)
                except tg.TrajectoryError as error:
                    codes.append(str(error))
            with self.subTest(p=p):
                self.assertIsNotNone(codes[0])
                self.assertEqual(codes[0], codes[1])

    def test_a_query_that_reads_no_end_prepares_no_names_and_reads_ends_as_before(self):
        rng = random.Random('w5-untouched')
        for _ in range(50):
            q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
            pq = tg.PreparedQuery(q)
            self.assertEqual((tg.ended_steps(q), pq.ended), (set(), {}))
            self.assertEqual(pq.plan().during_from, {r['from'] for r in q['relations'] if r['kind'] == 'during'})
            self.assertEqual(tg.applied(q, ())[0], {s['id']: s['concept'] for s in q['steps']})
            with mock.patch.object(tg, 'with_ended', side_effect=AssertionError('called')):
                tg.match(q, p)
        q = query([{'id': 'a', 'concept': 'x', 'duration': {'min': 0}}, {'id': 'b', 'concept': 'y'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'b', 'to': 'a', 'to_point': 'end', 'min': 0}])
        self.assertEqual(tg.PreparedQuery(q).plan().during_from, {'a'})
        self.assertEqual(tg.ended_steps(q), {'a'})



# W6: absences ("no X recorded between A and B"). S1's draw at development size: `random_case`'s stream unchanged, then
# from the same rng one of seven families (plan v3 section 5 S1; family V at 15%, raised at STOP 1 so that its plant
# reaches 30 catches in 6,000 cases), and small search budgets on 15% of draws (80% of family W's, raised at STOP 2 for
# `stopped_absence_as_none` once the absence search spent fewer checks).
W6_ANCHORS = ('START', 'END')


def _w6_minimal_o(rng):
    """Family O: one ordered step over 2-4 overlapping records of its concept, optionally one `any` step, the aimed
    absence before the first (after the last) of its own concept, scopes drawn; 60% of `first` cases end-read A."""
    which = rng.choice(['first', 'last'])
    steps = [{'id': 'A', 'concept': 'x', 'occurrence': which}]
    rel = []
    if rng.random() < 0.5:
        steps.append({'id': 'B', 'concept': 'y', 'occurrence': 'any'})
        rel.append({'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0} if which == 'first' else
                   {'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': 0})
    a, b = ('START', 'A') if which == 'first' else ('A', 'END')
    rel.append({'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'x'})
    q = query(steps, rel, scope=rng.choice(['any', 'any', 'from_start', 'within', 'after']), relaxations=[], budget=0,
              search_budget=10 ** 7)
    if which == 'first' and rng.random() < 0.6:  # W5's restriction narrows A's family: the first-own drop must not apply
        if rng.random() < 0.5:
            steps[0]['duration'] = {'min': rng.choice([0, 1, 3])}
        else:
            rel.append({'id': 'e', 'kind': 'absent', 'from': 'A', 'from_point': 'end', 'to': 'END', 'concept': 'y'})
    ev, r0 = [], rng.randint(5, 50)
    for i in range(rng.randint(2, 4)):
        lo, w = r0 + rng.randint(-3, 3), rng.choice([0, 2, 5])
        e = event(f'u{i}', 'x', (lo, lo + w), None, 'any')
        if rng.random() < 0.3:
            e['end'] = [lo + w + 1, lo + w + rng.choice([2, 8])]
        ev.append(e)
    for i in range(rng.randint(0, 2)):
        s = rng.randint(10, 70)
        ev.append(event(f'y{i}', 'y', (s, s + rng.choice([0, 3])), None, 'any'))
    return q, patient(ev, (10, 70))


def _w6_end_read_ordered(rng):
    """Family R (B1): an uncertain `first`/`last` step over courses, an absence reading its end."""
    which = rng.choice(['first', 'last'])
    a, b = ('A', 'END') if rng.random() < 0.5 else ('START', 'A')
    r = {'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'y'}
    r[('from' if a == 'A' else 'to') + '_point'] = 'end'
    q = query([{'id': 'A', 'concept': 'x', 'occurrence': which}], [r], scope='any', relaxations=[], budget=0,
              search_budget=10 ** 7)
    ev, r0 = [], rng.randint(15, 40)
    for i in range(rng.randint(2, 3)):
        lo, w = r0 + rng.randint(-2, 2), rng.choice([2, 4])
        e, end = event(f'u{i}', 'x', (lo, lo + w), None, 'any'), lo + w + rng.randint(1, 15)
        e['end'] = [end, end + rng.choice([0, 5, 10])]
        ev.append(e)
    for i in range(rng.randint(1, 3)):
        s = rng.randint(10, 69)
        ev.append(event(f'y{i}', 'y', (s, s + rng.choice([0, 2])), None, 'any'))
    return q, patient(ev, (10, 70))


def _w6_general(rng, family):
    """Families G and E: `random_case` (its stream unchanged), then 1-2 absences (E: between two steps, so either order),
    concepts x, y, z or [x, z], end points 25%, extra z records (some open-ended), durations on a step 20%."""
    q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
    names = [s['id'] for s in q['steps']]
    for j in range(rng.choice([1, 1, 1, 2])):
        if family == 'E':
            a, b = rng.sample(names, 2) if len(names) > 1 else (names[0], 'END')
        else:
            a, b = rng.sample(names + list(W6_ANCHORS), 2)
            if a in W6_ANCHORS and b in W6_ANCHORS:
                a = names[0]
        r = {'id': f'no{j}', 'kind': 'absent', 'from': a, 'to': b, 'concept': rng.choice(['x', 'y', 'z', 'z', ['x', 'z']])}
        for side in ('from', 'to'):
            if r[side] not in W6_ANCHORS and rng.random() < 0.25:
                r[side + '_point'] = 'end'
        q['relations'].append(r)
    for i in range(rng.choice([1, 2, 3])):
        st, w = rng.randint(0, 80), rng.choice([0, 0, 3])
        e = {'id': f'z{i}', 'concepts': ['z', 'any'], 'start': [st, st + w]}
        if rng.random() < 0.3:
            e['end'] = [st + w + rng.randint(0, 10), rng.choice([st + w + 12, None])]
        p['events'].append(e)
    if rng.random() < 0.2:
        s = rng.choice(q['steps'])
        s['duration'] = rng.choice([{'min': rng.randint(0, 8)}, {'max': rng.randint(3, 20)}])
    return q, p


def _w6_linked_records(rng):
    """Family L (B2): two records of X joined end-to-start between two steps; sometimes a third linked to a step's record."""
    a0 = rng.randint(5, 25)
    b0, wa, wb = a0 + rng.randint(3, 20), rng.choice([0, 0, 4]), rng.choice([0, 0, 4])
    rel = [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}] if rng.random() < 0.7 else []
    rel.append({'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'})
    q = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}], rel, scope='any', relaxations=[], budget=0,
              search_budget=10 ** 7)
    s1, top = rng.randint(0, a0), b0 + wb + rng.randint(0, 15)
    x1 = event('x1', 'x', (s1, s1), None, 'any')
    x1['end'], x1['end_var'] = [s1 + rng.randint(0, 5), top], 'u'
    x2 = event('x2', 'x', (s1, top), None, 'any')
    x2['start_var'], x2['end'] = 'u', [rng.randint(a0, b0 + wb + 5), top + 5 + rng.randint(0, 5)]
    ev = [event('a1', 'a', (a0, a0 + wa), None, 'any'), event('b1', 'b', (b0, b0 + wb), None, 'any'), x1, x2]
    if rng.random() < 0.3:
        x3 = event('x3', 'x', (a0, a0 + wa), None, 'any')
        x3['start_var'] = 'a1.s'
        ev.append(x3)
    return q, patient(ev, (0, top + 10))


def _w6_witness(rng):
    """Family W (S3): an uncertain step and a record of X inside its range."""
    lo, w = rng.randint(10, 30), rng.randint(6, 20)
    xs = lo + rng.randint(1, w - 1)
    a, b = ('A', 'END') if rng.random() < 0.5 else ('START', 'A')
    q = query([{'id': 'A', 'concept': 'a'}], [{'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'x'}],
              scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    return q, patient([event('a1', 'a', (lo, lo + w), None, 'any'),
                       event('x1', 'x', (xs, xs + rng.choice([0, 0, 2])), None, 'any')], (0, 80))


def _w6_vacuous(rng):
    """Family V (S5 iv): first/last steps over uncertain records, an `after` A -> B (min >= 0) and an absence B -> A."""
    which = rng.choice(['first', 'last'])
    rel = [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': rng.choice([0, 0, 1])},
           {'id': 'no', 'kind': 'absent', 'from': 'B', 'to': 'A', 'concept': rng.choice(['x', 'y', 'z'])}]
    q = query([{'id': 'A', 'concept': 'x', 'occurrence': which}, {'id': 'B', 'concept': 'y'}], rel, scope='any',
              relaxations=[], budget=0, search_budget=10 ** 7)
    r0, ev = rng.randint(15, 40), []
    for i in range(rng.randint(2, 3)):
        lo = r0 + rng.randint(-3, 3)
        ev.append(event(f'u{i}', 'x', (lo, lo + rng.choice([0, 3, 5])), None, 'any'))
    for i in range(rng.randint(1, 2)):
        s = r0 + rng.randint(-5, 10)
        ev.append(event(f'b{i}', 'y', (s, s + rng.choice([0, 2])), None, 'any'))
    if rng.random() < 0.5:
        s = r0 + rng.randint(-5, 5)
        ev.append(event('z0', 'z', (s, s), None, 'any'))
    return q, patient(ev, (10, 70))


def absence_case(rng):
    """(family, small budget, query, patient): one S1 draw."""
    u = rng.random()
    family = ('O' if u < 0.18 else 'R' if u < 0.27 else 'L' if u < 0.37 else 'W' if u < 0.44 else 'V' if u < 0.59
              else 'E' if u < 0.68 else 'G')
    make = {'O': _w6_minimal_o, 'R': _w6_end_read_ordered, 'L': _w6_linked_records, 'W': _w6_witness, 'V': _w6_vacuous}
    q, p = make[family](rng) if family in make else _w6_general(rng, family)
    small = rng.random() < (0.8 if family == 'W' else 0.15)  # W at 80% (STOP 2): `stopped_absence_as_none`'s aim
    if small:
        q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
    return family, small, q, p


# W6: the engine's planted misses, each a switch (or `_DEFECT`) and its planted value (S1 must catch every one).
ABSENCE_PLANTS = {
    'no_couple': ('_ABSENT_COUPLES', False), 'absence_end_not_read': ('_ABSENCE_END_READ', False),
    'staircase_ignores_record_links': ('_STAIRCASE_COMPONENTS', False), 'stopped_absence_as_none': ('_STOPPED_AS_NONE', True),
    'witness_ignores_absence': ('_WITNESS_FROM_ABSENCE', False), 'engine_split_ungated': ('_ABSENCE_SPLIT_GATE', False),
    'vacuous_absence_kept': ('_DROP_VACUOUS', False), 'first_own_kept': ('_DROP_FIRST_OWN', False),
    'first_own_drop_unguarded': ('_FIRST_OWN_GUARD', False), 'shared_record_placed_twice': ('_SHARED_LINKED', False),
    **{name: ('_DEFECT', name) for name in tg.DEFECTS}}


def absence_witness_holds(q, p, r):
    """Whether a `possible` result's witness (each step's start) extends to a choice of times where every relation,
    absences included, holds (the reference's machinery)."""
    _, constraints = ref._constraints(q, ())
    events = ref._events(p)
    constraints = ref._with_events(constraints, events)
    by = {e['id']: e for e in events}
    binding = {s: by[i] for s, i in r['binding'].items()}
    pins = []
    for s, t in r['witness'].items():
        node = ('time', binding[s]['var']['s'])
        pins += [('ZERO', node, t), (node, 'ZERO', -t)]
    return ref.is_possible(binding, constraints, ref._facts(events, p['window']) + pins)


def absence_failures(q, p, small, engine=None, oracle=None):
    """S1's failures of the engine on one case against the reference, or a named skip: (failures, skip)."""
    e = tg.match(q, p) if engine is None else engine
    if e['status'] == 'unresolved' and e.get('reason') == 'SEARCH_BUDGET_EXHAUSTED':
        return [], 'budget'
    if e.get('note') == 'RELAXATION_SEARCH_STOPPED':
        return [], 'relaxation_stopped'
    if small and e['status'] == 'unresolved':
        return [], 'small_unresolved'
    r = ref.match(q, p) if oracle is None else oracle
    out = []
    if small and e['status'] == 'none' and r['status'] != 'none':
        out.append('none where the reference is not none')
    elif small and (e['status'], e.get('note'), r['status']) == ('possible', 'EXACT_SEARCH_STOPPED', 'exact'):
        return out, 'small_exact_stopped'   # a stopped exact search claims nothing about exactness
    elif e['status'] != r['status'] or (e['status'] == 'relaxed' and (e['relaxations'], e['certainty']) !=
                                        (r['relaxations'], r['certainty'])):
        out.append(f"status {e['status']} vs reference {r['status']}")
    elif not small:
        for certainty, relaxations, binding in reported_bindings(e):
            chosen = [x for x in q['relaxations'] if x['id'] in relaxations]
            if not ref.binding_reaches(q, p, chosen, binding, certainty):
                out.append(f'binding {binding} does not reach {certainty}')
    if e['status'] == 'possible' and not absence_witness_holds(q, p, e):
        out.append('the witness puts a record of X inside')
    return out, None


@contextlib.contextmanager
def absence_plant(name):
    switch, value = ABSENCE_PLANTS[name]
    with mock.patch.object(tg, switch, value):
        yield


class AbsenceTests(unittest.TestCase):
    """W6: an absence, `{kind: absent, from, to, concept}`, says no record of X lies inside the open period between its
    ends. S1 at development size against the reference with every engine plant, the worlds check, the reviewer's hand
    cases (B1, B2, S3), the drops, the budget, the refusals, and byte-identity of a request without an absence."""

    CASES = 1500

    @classmethod
    def setUpClass(cls):
        rng = random.Random('w6-dev-s1-tests')
        cls.cases = [absence_case(rng) for _ in range(cls.CASES)]
        cls.engine = [tg.match(q, p) for _, _, q, p in cls.cases]
        cls.oracle = [ref.match(q, p) for _, _, q, p in cls.cases]

    def test_s1_the_engine_equals_the_reference_with_absences(self):
        tally, failures = Counter(), []
        for (family, small, q, p), e, r in zip(self.cases, self.engine, self.oracle):
            found, skip = absence_failures(q, p, small, e, r)
            tally[skip or 'decided'] += 1
            tally['family ' + family] += 1
            if found:
                failures.append((found, q, p))
            if skip is None:
                twin = ref.match({**q, 'relations': [x for x in q['relations'] if x['kind'] != 'absent']}, p)
                tally['absence changes'] += (twin['status'], twin.get('certainty')) != (r['status'], r.get('certainty'))
            absent = tg.absences(q)
            tally['two absences'] += len(absent) >= 2
            tally['end point'] += any('end' in (x.get('from_point'), x.get('to_point')) for x in absent)
            tally['alternatives on X'] += any(type(x['concept']) is list for x in absent)
            tally['duration'] += any('duration' in s for s in q['steps'])
            tally['small'] += small
            tally[e['status']] += 1
        self.assertEqual(failures[:3], [])
        # floors at a quarter of the development probe's 6,000 cases, with margin
        for name, floor in (('decided', 1300), ('absence changes', 400), ('family O', 200), ('family L', 100),
                            ('family E', 100), ('family R', 100), ('family W', 70), ('family V', 150), ('two absences', 150),
                            ('end point', 300), ('alternatives on X', 100), ('duration', 100), ('small', 150),
                            ('exact', 150), ('possible', 150), ('none', 400), ('relaxed', 10)):
            self.assertGreaterEqual(tally[name], floor, (name, tally))

    def test_s1_catches_every_engine_plant(self):
        caught = Counter()
        for name in ABSENCE_PLANTS:
            with absence_plant(name):
                for (_, small, q, p), r in zip(self.cases, self.oracle):
                    try:
                        found, _ = absence_failures(q, p, small, oracle=r)
                    except Exception:  # noqa: BLE001 (a plant may also break the engine outright)
                        found = ['error']
                    if found:
                        caught[name] += 1
                        if caught[name] >= 5:
                            break
        # The pair pass's plants act only where the pass runs (another step searched before an absence's ends), which the
        # random families seldom draw: here at least once, with an aimed case each in the pair-pass tests (and w6-tool's
        # S1 family aimed at the pass for the counts).
        aimed = {'absence_pairs_overprune', 'pairs_refute_overeager'}
        # A record that two absences' periods can both hold, with no other link, is rarer still (w6-tool's S1 drew one in
        # about 10,000 cases): caught by its hand case (`test_a_record_two_absences_read_is_placed_once`), not here.
        hand = {'shared_record_placed_twice'}
        self.assertEqual({n for n in ABSENCE_PLANTS if caught[n] < (0 if n in hand else 1 if n in aimed else 5)}, set(), caught)

    def test_the_worlds_check_finds_no_violation(self):
        checked = Counter()
        for (family, small, q, p), e in zip(self.cases, self.engine):
            if family == 'G' or worlds.count_worlds(p, worlds._horizon(q, p)) > 20_000:
                continue
            self.assertEqual(worlds.check(e, q, p), [], (q, p, e))
            checked[family] += 1
            if not undecided(e) and not incomplete(e) and not small:
                self.assertEqual(worlds.result_key(e), worlds.truth(q, p), (q, p, e))
        self.assertGreaterEqual(sum(checked.values()), 300, checked)

    def test_the_reviewer_s_hand_cases(self):
        # B1: an absence from a first step's end; the order rule must see the end read
        q = query([{'id': 'A', 'concept': 'x', 'occurrence': 'first'}],
                  [{'id': 'no', 'kind': 'absent', 'from': 'A', 'from_point': 'end', 'to': 'END', 'concept': 'y'}],
                  search_budget=1000)
        u0, u1 = event('u0', 'x', (15, 19), (30, 40)), event('u1', 'x', (16, 18), (20, 22))
        p = patient([u0, u1, event('y', 'y', (25, 25))], (10, 60))
        self.assertEqual((tg.match(q, p)['status'], ref.match(q, p)['status'], worlds.truth(q, p)[0]),
                         ('possible', 'possible', 'possible'))
        with absence_plant('absence_end_not_read'):
            self.assertEqual(tg.match(q, p)['status'], 'none')
        # B2: two records of X linked to each other (x2 starts when x1 ends): no placement exists
        q = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                   {'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'}], search_budget=1000)
        x1 = {**event('x1', 'x', (0, 0), (0, 30)), 'end_var': 'u'}
        x2 = {**event('x2', 'x', (0, 30), (25, 30)), 'start_var': 'u'}
        p = patient([event('a1', 'a', (10, 10)), event('b1', 'b', (20, 20)), x1, x2], (0, 40))
        self.assertEqual((tg.match(q, p)['status'], ref.match(q, p)['status'], worlds.truth(q, p)[0]), ('none', 'none', 'none'))
        with absence_plant('staircase_ignores_record_links'):
            self.assertEqual(tg.match(q, p)['status'], 'possible')
        # S3: x certain at 15, A in [10, 20], no x from START to A: the witness must put A at 15 or before
        q = query([{'id': 'A', 'concept': 'a'}], [{'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'x'}])
        p = patient([event('a1', 'a', (10, 20)), event('x1', 'x', (15, 15))], (0, 30))
        r = tg.match(q, p)
        self.assertEqual(r['status'], 'possible')
        self.assertLessEqual(r['witness']['A'], 15)
        self.assertTrue(absence_witness_holds(q, p, r))
        with absence_plant('witness_ignores_absence'):
            self.assertFalse(absence_witness_holds(q, p, tg.match(q, p)))

    def test_a_record_two_absences_read_is_placed_once(self):
        # w6-tool's S1 (w6-dev-alt, case 10708, family G): zp1 is a record of z read by both absences. A -> B (A at 5,
        # B from 14) keeps it out only at 14 or later; START -> C (window start 10, C at 28) only at 10 or earlier. Each
        # absence's boxes alone place it at their own extreme, so without `_SHARED_LINKED` the product of the two
        # absences' boxes held; placed once, jointly, no world exists.
        q = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}, {'id': 'C', 'concept': 'c'}],
                  [{'id': 'nop', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'z'},
                   {'id': 'no1', 'kind': 'absent', 'from': 'START', 'to': 'C', 'concept': 'z'}], search_budget=1000)
        p = patient([event('a1', 'a', (5, 5)), event('b1', 'b', (14, 16)), event('c1', 'c', (28, 28)),
                     event('zp1', 'z', (9, 15))], (10, 40))
        self.assertEqual((tg.match(q, p)['status'], ref.match(q, p)['status'], worlds.truth(q, p)[0]), ('none', 'none', 'none'))
        with absence_plant('shared_record_placed_twice'):
            self.assertEqual(tg.match(q, p)['status'], 'possible')
        # either absence alone holds (zp1 at 14 or 15 for the first, at 9 or 10 for the second)
        for keep in ('nop', 'no1'):
            one = {**q, 'relations': [r for r in q['relations'] if r['id'] == keep]}
            self.assertEqual((tg.match(one, p)['status'], ref.match(one, p)['status']), ('possible', 'possible'), keep)
        # the case as S1 drew it: the served binding (A=e1, B=e4, C=w0) reached no world
        q = query([{'id': 'A', 'concept': 'y'}, {'id': 'B', 'concept': 'y'}, {'id': 'C', 'concept': 'w'}],
                  [{'id': 'r0', 'kind': 'during', 'from': 'A', 'to': 'B', 'grace': 15},
                   {'id': 'r1', 'kind': 'during', 'from': 'B', 'to': 'C', 'grace': 5},
                   {'id': 'r2', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': 3, 'max': 10},
                   {'id': 'nop', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'z'},
                   {'id': 'no0', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'y'},
                   {'id': 'no1', 'kind': 'absent', 'from': 'START', 'to': 'C', 'concept': 'z'}],
                  relaxations=[{'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': 'r2', 'max': 25}],
                  scope='any', budget=1, search_budget=10 ** 7)
        p = patient([event('e0', 'x', (10, 10)), event('e1', 'y', (5, 5)), event('e2', 'y', (42, 42), (49, 54)),
                     event('e3', 'y', (56, 56)), event('e4', 'y', (14, 16), (27, None)), event('w0', 'w', (28, 31)),
                     event('zp0', 'z', (76, 87)), event('zp1', 'z', (9, 15)), event('zb0', 'z', (42, 42)),
                     event('za0', 'z', (56, 56)), event('z0', 'z', (31, 34), (43, 46))], (10, 70))
        self.assertEqual(absence_failures(q, p, False), ([], None))
        with absence_plant('shared_record_placed_twice'):
            self.assertTrue(absence_failures(q, p, False)[0])

    def test_the_meaning_on_small_cases(self):
        between = lambda concept='x', **points: query(
            [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
            [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
             {'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': concept, **points}])
        ab = [event('a1', 'a', (10, 10)), event('b1', 'b', (20, 20))]
        status = lambda q, *more: tg.match(q, patient(ab + list(more), (0, 100)))['status']
        self.assertEqual(status(between()), 'exact')                                     # no record of X at all
        self.assertEqual(status(between(), event('x1', 'x', (15, 15))), 'none')           # a point inside
        self.assertEqual(status(between(), event('x1', 'x', (10, 10))), 'exact')          # at an endpoint: not inside
        self.assertEqual(status(between(), event('x1', 'x', (20, 20))), 'exact')
        self.assertEqual(status(between(), event('x1', 'x', (5, 5), (12, 12))), 'none')   # overlaps from before
        self.assertEqual(status(between(), event('x1', 'x', (5, 5), (10, 10))), 'exact')  # ends at A: not inside
        self.assertEqual(status(between(), event('x1', 'x', (5, 5), (5, None))), 'possible')  # ongoing: may have ended
        self.assertEqual(status(between(), event('x1', 'x', (5, 5), (12, None))), 'none')     # still running at 12
        self.assertEqual(status(between(), event('x1', 'x', (12, 25))), 'possible')       # may lie after B
        self.assertEqual(status(between(['x', 'z']), event('z1', 'z', (15, 15))), 'none')  # a list: any alternative
        self.assertEqual(status(between('z'), event('x1', 'x', (15, 15))), 'exact')
        # the endpoints' own records count: no a between the first a and b fails for a continuing course
        own = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                    [{'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'a'}])
        self.assertEqual(tg.match(own, patient([event('a1', 'a', (10, 10), (30, 30)), event('b1', 'b', (20, 20))]))['status'],
                         'none')
        # an empty period holds nothing; both anchors: no x in the window
        empty = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                      [{'id': 'no', 'kind': 'absent', 'from': 'B', 'to': 'A', 'concept': 'x'}])
        self.assertEqual(status(empty, event('x1', 'x', (15, 15))), 'exact')
        window = query([{'id': 'A', 'concept': 'a'}], [{'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'END', 'concept': 'x'}])
        self.assertEqual(tg.match(window, patient([event('a1', 'a', (10, 10)), event('x1', 'x', (150, 150))], (0, 100)))['status'],
                         'exact')
        self.assertEqual(tg.match(window, patient([event('a1', 'a', (10, 10)), event('x1', 'x', (50, 50))], (0, 100)))['status'],
                         'none')
        # an end point: from A's stop
        stop = query([{'id': 'A', 'concept': 'a'}], [{'id': 'no', 'kind': 'absent', 'from': 'A', 'from_point': 'end',
                                                      'to': 'END', 'concept': 'x'}])
        self.assertEqual(tg.match(stop, patient([event('a1', 'a', (10, 10), (40, 40)), event('x1', 'x', (30, 30))], (0, 100)))[
            'status'], 'exact')
        self.assertEqual(tg.match(stop, patient([event('a1', 'a', (10, 10)), event('x1', 'x', (30, 30))], (0, 100)))['status'],
                         'none')                                                         # a point binds no end-read step

    def test_records_of_x_never_include_an_envelope_point(self):
        p = patient([event('u0', 'x', (10, 15)), event('u1', 'x', (12, 14))], (0, 50))
        times = tg.patient_times(p, False)
        before = [e.id for e in tg._x_records(times, 'x')]
        target = times.occurrence('x', 'first')
        self.assertFalse(target.certain)
        point = target.synthetic()
        self.assertIn(point[tg._EVENT].sv, times.synthetic)
        self.assertEqual([e.id for e in tg._x_records(times, 'x')], before)
        self.assertEqual(sorted(before), ['u0', 'u1'])

    def test_a_spent_budget_is_unresolved_never_none(self):
        # a chain of records of X linked to each other end to start: every placement must be tried before "no world"
        chain = []
        for i in range(6):
            e = event(f'x{i}', 'x', (0, 40), (0, 40))
            e['start_var'], e['end_var'] = f'v{i}', f'v{i + 1}'
            chain.append(e)
        chain[0]['start'] = [0, 0]
        chain[-1]['end'] = [40, 40]
        q = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 1},
                   {'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'}], search_budget=10 ** 6)
        p = patient([event('a1', 'a', (10, 10)), event('b1', 'b', (20, 20))] + chain, (0, 40))
        self.assertEqual(tg.match(q, p)['status'], 'none')
        self.assertEqual(ref.match(q, p)['status'], 'none')
        small = {**q, 'search_budget': 5}
        r = tg.match(small, p)
        self.assertEqual((r['status'], r.get('reason')), ('unresolved', 'SEARCH_BUDGET_EXHAUSTED'))
        # the planted miss `absence_budget_free` (the absence search's checks spend nothing) answers `none` there
        real = tg._absence_feasible
        free = lambda binding, base, plan, times, meter: real(binding, base, plan, times, tg.Budget(10 ** 9))
        with mock.patch.object(tg, '_absence_feasible', free):
            self.assertEqual(tg.match(small, p)['status'], 'none')
        with absence_plant('stopped_absence_as_none'):
            self.assertEqual(tg.match(small, p)['status'], 'none')

    def test_the_pair_pass_spares_the_search_the_pairs_no_binding_holds(self):
        # U1's shape: a step C searched before the absence's ends (fewest candidates), and a record of X between every A and
        # every B. Without the pass the search tries every pair again under each C; with it, A has no partner and the
        # search refutes at once: `none`, complete, where it used to stop. The same answer at any budget large enough.
        events = [event(f'c{i}', 'c', (i, i)) for i in range(4)] + [event(f'a{i}', 'a', (10 + i, 10 + i)) for i in range(5)] + \
            [event(f'b{i}', 'b', (30 + i, 30 + i)) for i in range(8)] + [event('x1', 'x', (20, 20))]
        q = query([{'id': 'C', 'concept': 'c'}, {'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                   {'id': 's', 'kind': 'after', 'from': 'C', 'to': 'B', 'min': 0},
                   {'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'}], search_budget=10 ** 6)
        p = patient(events, (0, 100))
        self.assertEqual(ref.match(q, p)['status'], 'none')
        for on in (False, True):
            with mock.patch.object(tg, '_ABSENCE_PAIRS', on):
                self.assertEqual(tg.match(q, p), {'patient_id': 'P1', 'status': 'none', 'complete': True}, on)
        small = {**q, 'search_budget': 100}
        with mock.patch.object(tg, '_ABSENCE_PAIRS', False):
            self.assertEqual(tg.match(small, p)['reason'], 'SEARCH_BUDGET_EXHAUSTED')
        self.assertEqual(tg.match(small, p), {'patient_id': 'P1', 'status': 'none', 'complete': True})
        # a B after x leaves exactly one partner for each A: the pass keeps them, and the binding is the search's own
        late = patient(events[:-1] + [event('x1', 'x', (20, 20)), event('b9', 'b', (15, 15))], (0, 100))
        got = tg.match(q, late)
        with mock.patch.object(tg, '_ABSENCE_PAIRS', False):
            self.assertEqual(got, tg.match(q, late))
        self.assertEqual(got['status'], 'exact')
        # the planted over-prune (a partner only where the absence holds for certain) drops what a binding can use
        unsure = patient(events[:-1] + [event('x1', 'x', (5, 40))], (0, 100))
        self.assertEqual(tg.match(q, unsure)['status'], 'possible')
        with absence_plant('absence_pairs_overprune'):
            self.assertEqual(tg.match(q, unsure)['status'], 'none')
        # a record of X starting by B's earliest instant (25..30) may be outside the period from any A to b0 (when it starts at
        # 30, s < t fails): the domains refute no such pair, so the answer is `possible`; the planted refutation, one unit
        # too eager, drops every pair
        edge = patient(events[:-1] + [event('x1', 'x', (25, 30))], (0, 100))
        self.assertEqual(ref.match(q, edge)['status'], 'possible')
        self.assertEqual(tg.match(q, edge)['status'], 'possible')
        with absence_plant('pairs_refute_overeager'):
            self.assertEqual(tg.match(q, edge)['status'], 'none')

    def test_the_pair_pass_changes_no_answer_a_search_completed(self):
        # on S1's development cases: with the pass off and on, the same answer wherever the search without it did not stop
        moved = Counter()
        for (_, _, q, p), e in zip(self.cases, self.engine):
            with mock.patch.object(tg, '_ABSENCE_PAIRS', False):
                off = tg.match(q, p)
            if off.get('reason') == 'SEARCH_BUDGET_EXHAUSTED' or 'STOPPED' in str(off.get('note') or ''):
                moved['stopped without the pass'] += 1
                continue
            self.assertEqual(e, off, q)
            moved['compared'] += 1
        self.assertGreater(moved['compared'], 1000)

    def test_the_exact_test_s_closed_form_gives_the_network_s_verdict(self):
        # L2: `_absence_certain`'s closed form (records over unlinked variables) against its network, on every plain call
        real, tally = tg._absence_certain, Counter()

        def both(binding, plan, times, facts=(), plain=False):
            got = real(binding, plan, times, facts, plain)
            if plain:
                with mock.patch.object(tg, '_CERTAIN_CLOSED', False), mock.patch.object(tg, '_CERTAIN_FILTER', False):
                    self.assertEqual(got, real(binding, plan, times, facts, plain))
                tally[got] += 1
            return got
        with mock.patch.object(tg, '_absence_certain', both):
            for _, _, q, p in self.cases:
                tg.match(q, p)
        self.assertGreater(min(tally[True], tally[False]), 100, tally)

    def test_the_l2_savings_change_no_answer(self):
        # `_CERTAIN_FILTER`, `_CERTAIN_CLOSED` and `_PAIRS_REFUTE` off and on: the same answers on S1's development cases
        for switch in ('_CERTAIN_FILTER', '_CERTAIN_CLOSED', '_PAIRS_REFUTE'):
            with mock.patch.object(tg, switch, False):
                off = [tg.match(q, p) for _, _, q, p in self.cases]
            for e, o, (_, _, q, _) in zip(self.engine, off, self.cases):
                if o.get('reason') == 'SEARCH_BUDGET_EXHAUSTED' or 'STOPPED' in str(o.get('note') or ''):
                    continue
                self.assertEqual(e, o, (switch, q))

    def test_two_absences_check_each_one_s_boxes_alone_first(self):
        # two absences over many independent records: checking each one's boxes alone first changes no decision
        rng = random.Random('w6-dev-boxes')
        for _ in range(40):
            ev = [event('a1', 'a', (20, 30)), event('b1', 'b', (50, 60)), event('c1', 'c', (80, 90))]
            for i in range(rng.randint(5, 25)):
                s = rng.randint(0, 100)
                ev.append(event(f'x{i}', 'x', (s, s + rng.choice([0, 3])), *(((s + 4, s + 9),) if rng.random() < 0.3 else ())))
            q = query([{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}, {'id': 'C', 'concept': 'c'}],
                      [{'id': 'n1', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'},
                       {'id': 'n2', 'kind': 'absent', 'from': 'B', 'to': 'C', 'concept': 'x'}])
            p = patient(ev, (0, 110))
            with_boxes = tg.match(q, p)
            with mock.patch.object(tg, '_PER_ABSENCE_BOXES', False):
                without = tg.match(q, p)
            self.assertEqual(with_boxes['status'], without['status'])
            self.assertEqual(with_boxes['status'], ref.match(q, p)['status'])

    def test_the_drops(self):
        # forced empty (S5 iv): an absence from B to A beside an `after` from A to B, min >= 0, same points
        q = query([{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                   {'id': 'no', 'kind': 'absent', 'from': 'B', 'to': 'A', 'concept': 'z'}])
        self.assertEqual(tg.forced_empty(q), {'no'})
        self.assertEqual(tg.compile_absences(q), [])
        for change in ({'min': -1}, {'min': None}, {'from_point': 'end'}):
            other = deepcopy(q)
            other['relations'][0].update(change)
            if other['relations'][0]['min'] is None:
                del other['relations'][0]['min']
            self.assertEqual(tg.forced_empty(other), set(), change)
        # first-own: from START to a plain `first` step, its own concept; not with a duration or an end read on it
        first = query([{'id': 'A', 'concept': 'x', 'occurrence': 'first'}],
                      [{'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'x'}])
        self.assertEqual(tg.compile_absences(first), [])
        for change in ({'duration': {'min': 0}}, {'concept': 'y'}, {'occurrence': 'last'}):
            other = deepcopy(first)
            other['steps'][0].update(change)
            self.assertEqual(len(tg.compile_absences(other)), 1, change)
        read = deepcopy(first)
        read['relations'].append({'id': 'e', 'kind': 'absent', 'from': 'A', 'from_point': 'end', 'to': 'END', 'concept': 'y'})
        self.assertEqual([a[3] for a in tg.compile_absences(read)], ['no', 'e'])
        # no record in the patient (S5 i): the twin's path exactly, unless the absence reads an end
        q = query([{'id': 'A', 'concept': 'a', 'occurrence': 'first'}, {'id': 'B', 'concept': 'b'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                   {'id': 'no', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'nowhere'}])
        twin = query(q['steps'], q['relations'][:1])
        rng = random.Random('w6-dev-dead')
        for _ in range(60):
            ev = [event(f'a{i}', 'a', (s, s + rng.choice([0, 5]))) for i, s in enumerate(rng.sample(range(50), 3))]
            ev += [event(f'b{i}', 'b', (s, s + rng.choice([0, 5]))) for i, s in enumerate(rng.sample(range(50), 2))]
            p = patient(ev, (0, 60))
            self.assertEqual(tg.match(q, p), tg.match(twin, p))
        pq = tg.PreparedQuery(q)
        times = tg.patient_times(patient([event('a0', 'a', (1, 1))]), False)
        self.assertIs(tg.live_prepared(pq, times), pq.without(frozenset({'no'})))
        ended = query(q['steps'], q['relations'][:1] + [{**q['relations'][1], 'from_point': 'end'}])
        pe = tg.PreparedQuery(ended)
        self.assertIs(tg.live_prepared(pe, times), pe)

    def test_the_request_is_refused_by_name(self):
        ok = [{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}]
        absent = {'id': 'n', 'kind': 'absent', 'from': 'a', 'to': 'b', 'concept': 'z'}
        refused = [
            *((query(ok, [{**absent, key: 1}]), 'INVALID_RELATION_FIELDS') for key in ('min', 'max', 'grace', 'unit')),
            (query(ok, [{k: v for k, v in absent.items() if k != 'concept'}]), 'INVALID_CONCEPT'),
            *((query(ok, [{**absent, 'concept': c}]), 'INVALID_CONCEPT') for c in ('', ['z'], ['z', 'z'], 5, None, ['z', ''])),
            (query(ok, [{**absent, 'to': 'c'}]), 'UNKNOWN_RELATION_STEP'),
            (query(ok, [{**absent, 'to': 'a'}]), 'DEGENERATE_RELATION'),
            (query(ok, [{**absent, 'from': 'START', 'from_point': 'end'}]), 'POINT_ON_ANCHOR'),
            (query(ok, [{**absent, 'to_point': 'stop'}]), 'INVALID_RELATION_POINT'),
            (query(ok, [{**absent, 'concept': ['z', 'any-of:x']}]), 'RESERVED_CONCEPT_PREFIX'),
            (query([{'id': 'a', 'concept': ['x', 'w']}, ok[1]], [{**absent, 'concept': 'any-of:x'}]), 'RESERVED_CONCEPT_PREFIX'),
            (query(ok, [{**absent, 'concept': 'with-end:z', 'from_point': 'end'}]), 'RESERVED_CONCEPT_PREFIX'),
            (tg.CompiledQuery(query([{'id': 'a', 'concept': 'with-end:x', 'duration': {'min': 0}}, ok[1]],
                                    [{**absent, 'concept': 'with-end:z'}])), 'RESERVED_CONCEPT_PREFIX'),
            (query(ok, [{**absent, 'id': f'n{i}'} for i in range(tg.MAX_ABSENCES + 1)]), 'TOO_MANY_ABSENCES'),
            (query(ok, [absent], relaxations=[{'id': 'w', 'kind': 'extend_max', 'cost': 1, 'relation': 'n', 'max': 5}]),
             'UNKNOWN_RELAXATION_RELATION'),
            (query(ok, [absent], relaxations=[{'id': 'w', 'kind': 'extend_grace', 'cost': 1, 'relation': 'n', 'grace': 5}]),
             'UNKNOWN_RELAXATION_RELATION'),
            (query(ok, [{**absent, 'from': 'START', 'to': 'START'}]), 'DEGENERATE_RELATION'),
            (query(ok, [{'id': 'r', 'kind': 'after', 'from': 'START', 'to': 'END'}]), 'DEGENERATE_RELATION'),
        ]
        for q, code in refused:
            with self.subTest(q=q), self.assertRaisesRegex(tg.TrajectoryError, f'^{code}$'):
                tg.validate_query(q)
        for q in (query(ok, [absent]), query(ok, [{**absent, 'from': 'START', 'to': 'END'}]),
                  query(ok, [{**absent, 'concept': ['z', 'w'], 'from_point': 'end', 'to_point': 'start'}]),
                  query(ok, [{**absent, 'concept': 'with-end:z'}]),       # reads no end: a concept like any other
                  query(ok, [{**absent, 'id': f'n{i}'} for i in range(tg.MAX_ABSENCES)])):
            self.assertIs(tg.validate_query(q), q)

    def test_an_absence_is_never_compiled_as_a_constraint(self):
        q = query([{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}],
                  [{'id': 'n', 'kind': 'absent', 'from': 'a', 'to': 'b', 'concept': 'z'}])
        self.assertEqual(tg.compile_constraints(q, q['relations']), [])
        self.assertEqual(tg.PreparedQuery(q).plan().during_from, set())
        with absence_plant('absence_read_as_during'):
            self.assertEqual(len(tg.compile_constraints(q, q['relations'])), 2)
        read = query(q['steps'], [{**q['relations'][0], 'to_point': 'end'}])
        self.assertEqual(tg.PreparedQuery(read).plan().during_from, {'b'})
        self.assertEqual(tg.ended_steps(read), {'b'})

    def test_the_horizon_takes_one_more_per_absence_that_reads_an_end(self):
        steps = [{'id': 'a', 'concept': 'x'}, {'id': 'b', 'concept': 'y'}]
        absent = {'id': 'n', 'kind': 'absent', 'from': 'a', 'to': 'b', 'concept': 'z'}
        self.assertEqual(worlds._margin(query(steps, [absent])), 0)
        self.assertEqual(worlds._margin(query(steps, [{**absent, 'from_point': 'end'}])), 1)
        self.assertEqual(worlds._margin(query(steps, [{**absent, 'from_point': 'end', 'to_point': 'end'},
                                                      {**absent, 'id': 'm', 'to_point': 'end'}])), 2)

    def test_a_request_without_an_absence_takes_none_of_the_absence_paths(self):
        rng = random.Random('w6-untouched')
        for _ in range(60):
            q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
            pq = tg.PreparedQuery(q)
            self.assertEqual((tg.absences(q), pq.absent, pq.plan().absences), ([], False, []))
            with mock.patch.object(tg, '_absence_feasible', side_effect=AssertionError('called')), \
                    mock.patch.object(tg, '_absence_certain', side_effect=AssertionError('called')):
                self.assertIs(tg.live_prepared(pq, tg.patient_times(p, False)), pq)
                tg.match(q, p)

    def test_two_absences_over_dense_x_stay_within_the_hosted_budget(self):
        # STOP 2 (U3): 160 records of X, two absences, budget 1,000. Without `_UNARY_BOXES` the boxes of the period
        # before a seizure outrun the budget for most patients; with them every patient is decided, the same way
        rng = random.Random('w6-dev-u3-test')
        def patient(k):
            ev = [{'id': f'x{i}', 'concepts': ['asm'], 'start': [s, s + rng.choice([0, 0, 1, 7])]}
                  for i, s in enumerate(rng.randint(0, 3000) for _ in range(160))]
            ev += [{'id': f's{i}', 'concepts': ['seizure'], 'start': [s, s + rng.choice([0, 2, 30])]}
                   for i, s in enumerate(rng.randint(0, 3400) for _ in range(20))]
            ev += [{'id': f'e{i}', 'concepts': ['status_epilepticus'], 'start': [s, s + 1]}
                   for i, s in enumerate(rng.randint(200, 3600) for _ in range(3))]
            return {'patient_id': f'P{k}', 'window': {'start': 0, 'end': 3650}, 'events': ev}
        q = {'profile': tg.PROFILE_ID, 'search_budget': 1000,
             'steps': [{'id': 'A', 'concept': 'seizure'}, {'id': 'B', 'concept': 'status_epilepticus'}],
             'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 1},
                           {'id': 'm', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'asm'},
                           {'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'asm'}]}
        ps = [patient(k) for k in range(12)]
        got = [tg.match(q, p) for p in ps]
        self.assertFalse([r for r in got if r['status'] == 'unresolved'])
        with mock.patch.object(tg, '_UNARY_BOXES', False):
            plain = [tg.match(q, p) for p in ps]
        self.assertTrue([r for r in plain if r.get('reason') == 'SEARCH_BUDGET_EXHAUSTED'])
        self.assertEqual([r for r in got], [r if r['status'] != 'unresolved' else g for r, g in zip(plain, got)])


# W17: documented absences ("X documented absent"). S1's draw at development size, plan v2.2 section 6 S1: seven families
# (N 25%, B 15%, F 15%, M 10%, A 10%, R 10%, G 15%), small search budgets on 15% of draws. The closure is the caller's: a
# negative record lists its concept and every concept below it, so families draw concepts directly.
W17_CONCEPTS = ('x', 'y')


def neg(eid, concept, start, *more):
    """A negative record: a point stating that `concept` (and `more`) was documented absent."""
    return {'id': eid, 'concepts': [concept, *more], 'start': list(start), 'polarity': 'absent'}


def nstep(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'polarity': 'absent', 'occurrence': occurrence}


def nmatch(q, p):
    """The engine on caller-supplied records, where negatives are loaded (as `api.match_events` runs it)."""
    with tg.negatives_loaded():
        return tg.match(q, p)


def _w17_point(rng, lo=0, hi=80, widths=(0, 0, 2, 6)):
    s = rng.randint(lo, hi)
    return (s, s + rng.choice(widths))


def _w17_records(rng, concepts, k, negative_share=0.5):
    out = []
    for i in range(k):
        c = rng.choice(concepts)
        if rng.random() < negative_share:
            out.append(neg(f'n{i}', c, _w17_point(rng)))
        else:
            e = event(f'p{i}', c, _w17_point(rng))
            if rng.random() < 0.3:
                end = e['start'][1] + rng.randint(0, 15)
                e['end'] = [end, rng.choice([end, end + 5, None])]
            out.append(e)
    return out


def _w17_after(rng, rid, a, b):
    lo = rng.choice([None, -5, 0, 0, 1, 3])
    hi = rng.choice([None, 10, 25, 40]) if lo is None or lo <= 10 else None
    return {'id': rid, 'kind': 'after', 'from': a, 'to': b, **({} if lo is None else {'min': lo}),
            **({} if hi is None else {'max': hi})}


def _w17_family_n(rng):
    """N: a negative step with one or two positive steps, `after` relations either way, mixed records."""
    c = rng.choice(W17_CONCEPTS)
    steps = [nstep('N', c, rng.choice(['any', 'any', 'first', 'last']))]
    rel = []
    for i, sid in enumerate(['A', 'B'][:rng.choice([1, 2])]):
        steps.append({'id': sid, 'concept': rng.choice(W17_CONCEPTS), 'occurrence': rng.choice(['any', 'any', 'first'])})
        a, b = ('N', sid) if rng.random() < 0.5 else (sid, 'N')
        rel.append(_w17_after(rng, f'r{i}', a, b))
    if rng.random() < 0.3:
        rel.append({'id': 'anchor', 'kind': 'after', 'from': 'START', 'to': 'N', 'min': 0, 'max': rng.choice([30, 60])})
    q = query(steps, rel, scope=rng.choice(['any', 'any', 'from_start', 'within']), relaxations=[], budget=0,
              search_budget=10 ** 7)
    return q, patient(_w17_records(rng, list(W17_CONCEPTS), rng.randint(3, 8)), (10, 70))


def _w17_family_b(rng):
    """B: negative and positive records of one concept, in conflict both ways, with the bracket request (documented
    absent, then recorded) or its reverse."""
    ev = []
    for i in range(rng.randint(1, 3)):
        ev.append(neg(f'n{i}', 'x', _w17_point(rng, 10, 60)))
    for i in range(rng.randint(1, 3)):
        e = event(f'p{i}', 'x', _w17_point(rng, 0, 75, (0, 3, 10)))
        if rng.random() < 0.25:
            e['end'] = [e['start'][1] + 2, None]
        ev.append(e)
    if rng.random() < 0.4:
        ev.append(event('y0', 'y', _w17_point(rng)))
    which_n, which_p = rng.choice(['any', 'first', 'last']), rng.choice(['any', 'first'])
    a, b = ('N', 'P') if rng.random() < 0.75 else ('P', 'N')
    q = query([nstep('N', 'x', which_n), {'id': 'P', 'concept': 'x', 'occurrence': which_p}],
              [{'id': 'r', 'kind': 'after', 'from': a, 'to': b, 'min': rng.choice([0, 1, 1])}],
              scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    return q, patient(ev, (0, 80))


def _w17_family_f(rng):
    """F: a `first` or `last` negative step over 2-4 negative records with day-range times, and a positive step."""
    which = rng.choice(['first', 'last'])
    r0, ev = rng.randint(15, 50), []
    for i in range(rng.randint(2, 4)):
        lo = r0 + rng.randint(-4, 4)
        ev.append(neg(f'n{i}', 'x', (lo, lo + rng.choice([0, 1, 3, 6]))))
    for i in range(rng.randint(1, 2)):
        ev.append(event(f'y{i}', 'y', _w17_point(rng, 5, 75)))
    a, b = ('N', 'A') if rng.random() < 0.5 else ('A', 'N')
    q = query([nstep('N', 'x', which), {'id': 'A', 'concept': 'y'}], [_w17_after(rng, 'r', a, b)],
              scope=rng.choice(['any', 'from_start']), relaxations=[], budget=0, search_budget=10 ** 7)
    return q, patient(ev, (10, 70))


def _w17_family_m(rng):
    """M: records listing several concepts, mixed polarities; steps on either concept, either polarity."""
    ev = []
    for i in range(rng.randint(3, 7)):
        cs = rng.choice([['x'], ['y'], ['x', 'y'], ['y', 'x']])
        if rng.random() < 0.5:
            ev.append(neg(f'n{i}', *cs, _w17_point(rng))) if False else ev.append(
                {'id': f'n{i}', 'concepts': cs, 'start': list(_w17_point(rng)), 'polarity': 'absent'})
        else:
            ev.append({'id': f'p{i}', 'concepts': cs, 'start': list(_w17_point(rng))})
    steps = [nstep('N', rng.choice(W17_CONCEPTS), rng.choice(['any', 'first', 'last'])),
             {'id': 'A', 'concept': rng.choice(W17_CONCEPTS)}]
    if rng.random() < 0.4:
        steps.append(nstep('M', rng.choice(W17_CONCEPTS)))
    rel = [_w17_after(rng, f'r{i}', *rng.sample([s['id'] for s in steps], 2)) for i in range(len(steps) - 1)]
    q = query(steps, rel, scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    return q, patient(ev, (0, 90))


def _w17_family_a(rng):
    """A: a negative step as an endpoint of a W6 absence of the same concept, records of X (and negatives of X) near it."""
    ev = [neg(f'n{i}', 'x', _w17_point(rng, 10, 60)) for i in range(rng.randint(1, 3))]
    ev += [event(f'p{i}', 'x', _w17_point(rng, 0, 75, (0, 2, 8))) for i in range(rng.randint(0, 2))]
    ev += [event(f'y{i}', 'y', _w17_point(rng, 5, 75)) for i in range(rng.randint(1, 2))]
    shape = rng.choice(['start', 'end', 'pair'])
    steps = [nstep('N', 'x', rng.choice(['any', 'any', 'first', 'last']))]
    rel = []
    if shape == 'start':
        rel.append({'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'N', 'concept': rng.choice(['x', 'x', 'y'])})
    elif shape == 'end':
        rel.append({'id': 'no', 'kind': 'absent', 'from': 'N', 'to': 'END', 'concept': rng.choice(['x', 'x', 'y'])})
    else:
        steps.append({'id': 'A', 'concept': 'y'})
        a, b = ('N', 'A') if rng.random() < 0.5 else ('A', 'N')
        rel += [{'id': 'r', 'kind': 'after', 'from': a, 'to': b, 'min': 0},
                {'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': 'x'}]
    q = query(steps, rel, scope='any', relaxations=[], budget=0, search_budget=10 ** 7)
    return q, patient(ev, (5, 80))


def _w17_family_r(rng):
    """R: relation relaxations (extend_max, extend_grace) around a negative step, widen_concept on positive steps only."""
    q, p = _w17_family_n(rng)
    afters = [r for r in q['relations'] if r['kind'] == 'after' and r.get('max') is not None]
    for r in afters[:1]:
        r['max'] = max(r.get('min') or 0, r['max'] - 10)
        q['relaxations'].append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'],
                                 'max': r['max'] + 20})
    positive = [s for s in q['steps'] if s.get('polarity') != 'absent']
    if rng.random() < 0.5:
        q['relaxations'].append({'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5',
                                 'step': rng.choice(positive)['id'], 'concept': 'any'})
        for e in p['events']:
            if 'polarity' not in e and rng.random() < 0.5:
                e['concepts'] = [*e['concepts'], 'any']
    if rng.random() < 0.4:  # a `during` into the negative step (its start inside a positive course), with a grace to widen
        host = positive[0]['id']
        q['relations'].append({'id': 'in', 'kind': 'during', 'from': host, 'to': 'N', 'grace': 0})
        q['relaxations'].append({'id': 'grace', 'kind': 'extend_grace', 'cost': '0.5', 'relation': 'in', 'grace': 10})
    q['budget'] = 1
    return q, p


def _w17_family_g(rng):
    """G: `random_case` (its stream unchanged), then one negative step related to a step, and 1-4 negative records."""
    q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
    c = rng.choice(['x', 'y'])
    q['steps'].append(nstep('N', c, rng.choice(['any', 'any', 'first', 'last'])))
    other = rng.choice([s['id'] for s in q['steps'][:-1]])
    a, b = ('N', other) if rng.random() < 0.5 else (other, 'N')
    q['relations'].append(_w17_after(rng, 'rn', a, b))
    for i in range(rng.randint(1, 4)):
        p['events'].append(neg(f'n{i}', rng.choice(['x', 'x', 'y']), _w17_point(rng)))
    return q, p


W17_FAMILIES = (('N', 0.25, _w17_family_n), ('B', 0.40, _w17_family_b), ('F', 0.55, _w17_family_f),
                ('M', 0.65, _w17_family_m), ('A', 0.75, _w17_family_a), ('R', 0.85, _w17_family_r),
                ('G', 1.0, _w17_family_g))


def negative_case(rng):
    """(family, small budget, query, patient): one W17 S1 draw."""
    u = rng.random()
    family, make = next((f, m) for f, top, m in W17_FAMILIES if u < top)
    q, p = make(rng)
    small = rng.random() < 0.15
    if small:
        q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
    return family, small, q, p


def negative_failures(q, p, small, engine=None, oracle=None):
    """S1's failures of the engine on one case against the reference, or a named skip, as W6's `absence_failures`, with
    the relaxed form of the stopped-exact skip from the start (W6's case 1230: `relaxed`, certainty `possible`,
    `complete: false` where the reference's relaxed match on the same set is exact)."""
    e = nmatch(q, p) if engine is None else engine
    if small and e['status'] == 'relaxed' and e['certainty'] == 'possible' and not e['complete']:
        r = ref.match(q, p) if oracle is None else oracle
        if r['status'] == 'relaxed' and (r['relaxations'], r['certainty']) == (e['relaxations'], 'exact'):
            return [], 'small_exact_stopped'
    return absence_failures(q, p, small, e, oracle)


W17_ENGINE_PLANTS = ('polarity_ignored', 'negative_counted_as_x')


@contextlib.contextmanager
def w17_plant(name):
    with mock.patch.object(tg, '_W17_DEFECT', name):
        yield


class DocumentedAbsenceTests(unittest.TestCase):
    """W17: a step with `polarity: "absent"` binds only negative records ("X documented absent"). S1 at development size
    against the reference with every engine plant, the worlds check, hand cases, the refusals, the gated prefix, the
    loaded-negatives context, and byte-identity of a request without a negative step."""

    CASES = 1500

    @classmethod
    def setUpClass(cls):
        rng = random.Random('w17-dev-s1-tests')
        cls.cases = [negative_case(rng) for _ in range(cls.CASES)]
        cls.engine = [nmatch(q, p) for _, _, q, p in cls.cases]
        cls.oracle = [ref.match(q, p) for _, _, q, p in cls.cases]

    def test_s1_the_engine_equals_the_reference_with_negative_steps(self):
        tally, failures = Counter(), []
        for (family, small, q, p), e, r in zip(self.cases, self.engine, self.oracle):
            found, skip = negative_failures(q, p, small, e, r)
            tally[skip or 'decided'] += 1
            tally['family ' + family] += 1
            if found:
                failures.append((found, q, p))
            tally[e['status']] += 1
            tally['small'] += small
            if skip is None and e['status'] in ('exact', 'possible'):
                tally['negative bound'] += 1
        self.assertEqual(failures[:3], [])
        for name, floor in (('decided', 1200), ('family N', 300), ('family B', 170), ('family F', 170), ('family M', 110),
                            ('family A', 110), ('family R', 110), ('family G', 170), ('exact', 150), ('possible', 60),
                            ('none', 300), ('negative bound', 300), ('small', 150)):
            self.assertGreaterEqual(tally[name], floor, (name, tally))

    def test_s1_catches_every_engine_plant(self):
        caught = Counter()
        for name in W17_ENGINE_PLANTS:
            with w17_plant(name):
                for (_, small, q, p), r in zip(self.cases, self.oracle):
                    try:
                        found, _ = negative_failures(q, p, small, oracle=r)
                    except Exception:  # noqa: BLE001 (a plant may also break the engine outright)
                        found = ['error']
                    if found:
                        caught[name] += 1
                        if caught[name] >= 30:
                            break
        # at development size (1,500 cases) at least 5 each, as W6's; the ruled job's 30,000 must give 30 (STOP 1)
        self.assertEqual({n for n in W17_ENGINE_PLANTS if caught[n] < 5}, set(), caught)

    def test_the_worlds_check_finds_no_violation(self):
        checked = Counter()
        for (family, small, q, p), e in zip(self.cases, self.engine):
            if family not in 'NBFA' or worlds.count_worlds(p, worlds._horizon(q, p)) > 20_000:
                continue
            self.assertEqual(worlds.check(e, q, p), [], (q, p, e))
            checked[family] += 1
            if not undecided(e) and not incomplete(e) and not small:
                self.assertEqual(worlds.result_key(e), worlds.truth(q, p), (q, p, e))
        self.assertGreaterEqual(sum(checked.values()), 200, checked)

    def test_the_meaning_on_hand_cases(self):
        n1, n2 = neg('n1', 'reg', (10, 10)), neg('n2', 'reg', (40, 40))
        p1 = event('p1', 'reg', (20, 30))
        bracket = query([nstep('N', 'reg'), {'id': 'P', 'concept': 'reg'}],
                        [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'P', 'min': 1}])
        # absent, then present: the bracket binds the statement and the later record
        self.assertEqual(nmatch(bracket, patient([n1, p1]))['binding'], {'N': 'n1', 'P': 'p1'})
        # present, then absent: no statement precedes a record
        self.assertEqual(nmatch(bracket, patient([p1, n2]))['status'], 'none')
        # a positive step never binds a negative record, and a negative step never a positive one
        self.assertEqual(nmatch(query([{'id': 'P', 'concept': 'reg'}]), patient([n1]))['status'], 'none')
        self.assertEqual(nmatch(query([nstep('N', 'reg')]), patient([p1]))['status'], 'none')
        # `first` and `last` range over the negative records only
        first = query([nstep('N', 'reg', 'first')])
        self.assertEqual(nmatch(first, patient([event('p0', 'reg', (1, 1)), n2, n1]))['binding'], {'N': 'n1'})
        last = query([nstep('N', 'reg', 'last')])
        self.assertEqual(nmatch(last, patient([n1, n2, event('p9', 'reg', (90, 90))]))['binding'], {'N': 'n2'})
        # a negative record is never a record of X for a W6 absence
        absence = query([{'id': 'A', 'concept': 'seizure'}],
                        [{'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'reg'}])
        p = patient([n1, event('s', 'seizure', (50, 50))])
        self.assertEqual(nmatch(absence, p)['status'], 'exact')
        with w17_plant('negative_counted_as_x'):
            self.assertEqual(nmatch(absence, p)['status'], 'none')
        with w17_plant('polarity_ignored'):
            self.assertEqual(nmatch(query([nstep('N', 'reg')]), patient([p1]))['status'], 'exact')
        # a record listing two concepts: a negative one documents both absent
        two = {'id': 'n3', 'concepts': ['reg', 'macule'], 'start': [5, 5], 'polarity': 'absent'}
        self.assertEqual(nmatch(query([nstep('N', 'macule')]), patient([two]))['binding'], {'N': 'n3'})

    def test_refusals_by_name(self):
        base = lambda *rel, **extra: query([nstep('N', 'x'), {'id': 'A', 'concept': 'y'}], list(rel), **extra)  # noqa: E731
        cases = {
            'NEGATIVE_STEP_HAS_NO_END': [
                base({'id': 'r', 'kind': 'after', 'from': 'N', 'from_point': 'end', 'to': 'A'}),
                base({'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'N', 'to_point': 'end'}),
                base({'id': 'r', 'kind': 'during', 'from': 'N', 'to': 'A'}),
                query([{**nstep('N', 'x'), 'duration': {'min': 1}}]),
                base({'id': 'no', 'kind': 'absent', 'from': 'N', 'from_point': 'end', 'to': 'END', 'concept': 'z'})],
            'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED': [query([nstep('N', ['x', 'y'])])],
            'NEGATIVE_STEP_WIDEN_UNSUPPORTED': [
                base(relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': '1', 'step': 'N', 'concept': 'z'}], budget=1)],
            'RESERVED_CONCEPT_PREFIX': [
                query([nstep('N', 'x'), {'id': 'A', 'concept': 'documented-absent:x'}]),
                query([nstep('N', 'documented-absent:x')]),
                base({'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'N', 'concept': 'documented-absent:y'}),
                base(relaxations=[{'id': 'w', 'kind': 'widen_concept', 'cost': '1', 'step': 'A',
                                   'concept': 'documented-absent:y'}], budget=1)],
            'INVALID_STEP': [query([{'id': 'N', 'concept': 'x', 'polarity': 'negative'}]),
                             query([{'id': 'N', 'concept': 'x', 'polarity': None}])],
        }
        with tg.negatives_loaded():
            for code, qs in cases.items():
                for q in qs:
                    with self.subTest(code=code, q=q):
                        with self.assertRaisesRegex(tg.TrajectoryError, code):
                            tg.validate_query(q)
        # the unit-only plants each let one through
        for name, code in (('negative_end_read_allowed', 'NEGATIVE_STEP_HAS_NO_END'),
                           ('negative_widen_allowed', 'NEGATIVE_STEP_WIDEN_UNSUPPORTED'),
                           ('prefix_ungated', 'RESERVED_CONCEPT_PREFIX')):
            with self.subTest(plant=name), tg.negatives_loaded(), w17_plant(name):
                for q in cases[code]:
                    tg.validate_query(q)
        # a step whose start lies inside a positive course reads no negative end: accepted
        with tg.negatives_loaded():
            tg.validate_query(base({'id': 'r', 'kind': 'during', 'from': 'A', 'to': 'N'}))

    def test_negative_records_are_points_and_refused_otherwise(self):
        q = query([nstep('N', 'x')])
        for bad in ({**neg('n', 'x', (1, 1)), 'end': [2, 3]}, {**neg('n', 'x', (1, 1)), 'end_var': 'v'},
                    {**neg('n', 'x', (1, 1)), 'proper': False}, {**neg('n', 'x', (1, 1)), 'polarity': 'negative'},
                    {**neg('n', 'x', (1, 1)), 'polarity': None}):
            with self.subTest(bad=bad), self.assertRaisesRegex(tg.TrajectoryError, 'INVALID_EVENT_POLARITY'):
                nmatch(q, patient([bad]))
        for bad in ({**neg('n', 'x', (1, 1)), 'concepts': []}, {**neg('n', 'x', (1, 1)), 'concepts': 'x'}):
            with self.subTest(bad=bad), self.assertRaisesRegex(tg.TrajectoryError, 'INVALID_EVENT_CONCEPTS'):
                nmatch(q, patient([bad]))
        # `polarity: "present"` on an event is the default, stripped, as on a step: a positive record
        present = {**event('p', 'x', (1, 1)), 'polarity': 'present'}
        self.assertEqual(tg.match(query([{'id': 'A', 'concept': 'x'}]), patient([present]))['status'], 'exact')
        self.assertEqual(nmatch(q, patient([present]))['status'], 'none')

    def test_the_trusted_path_renames_negative_records_too(self):
        """Review S-1: a store calls `match_prepared` trusted; negative records it loads must still bind only negative
        steps (plant `negatives_not_renamed` skips the rename there)."""
        q = query([nstep('N', 'x'), {'id': 'A', 'concept': 'x'}], [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'A', 'min': 0}])
        only_neg = patient([neg('n', 'x', (1, 1)), neg('m', 'x', (5, 5))])
        with tg.negatives_loaded():
            pq = tg.PreparedQuery(q)
            self.assertEqual(tg.match_prepared(pq, only_neg, trusted=True)['status'], 'none')
            both = patient([neg('n', 'x', (1, 1)), event('p', 'x', (5, 5))])
            self.assertEqual(tg.match_prepared(pq, both, trusted=True)['status'], 'exact')
            with w17_plant('negatives_not_renamed'):
                self.assertEqual(tg.match_prepared(pq, both, trusted=True)['status'], 'none')
        # a request without a negative step: the trusted path does not scan the events (the same object reaches it)
        plain = tg.PreparedQuery(query([{'id': 'A', 'concept': 'x'}]))
        with mock.patch.object(tg, 'with_polarity', side_effect=AssertionError('scanned')):
            tg.match_prepared(plain, patient([event('p', 'x', (5, 5))]), trusted=True)

    def test_the_prefix_is_gated_on_a_negative_step_or_a_negative_record(self):
        # R4: a positive step named `documented-absent:x` over negative records would bind them: refused
        sneaky = query([{'id': 'A', 'concept': 'documented-absent:x'}])
        with self.assertRaisesRegex(tg.TrajectoryError, 'RESERVED_CONCEPT_PREFIX'):
            tg.match(sneaky, patient([neg('n', 'x', (1, 1))]))
        # a positive record named so, beside a negative record, or for a request with a negative step: refused
        with self.assertRaisesRegex(tg.TrajectoryError, 'RESERVED_CONCEPT_PREFIX'):
            tg.match(query([{'id': 'A', 'concept': 'y'}]),
                     patient([neg('n', 'x', (1, 1)), event('p', 'documented-absent:x', (2, 2))]))
        with self.assertRaisesRegex(tg.TrajectoryError, 'RESERVED_CONCEPT_PREFIX'):
            nmatch(query([nstep('N', 'x')]), patient([event('p', 'documented-absent:x', (2, 2))]))
        # neither: answered as today (the name is an ordinary concept)
        self.assertEqual(tg.match(sneaky, patient([event('p', 'documented-absent:x', (2, 2))]))['status'], 'exact')
        with w17_plant('prefix_ungated'):
            self.assertEqual(tg.match(sneaky, patient([neg('n', 'x', (1, 1))]))['status'], 'exact')

    def test_a_negative_step_needs_the_loaded_negatives_context(self):
        q = query([nstep('N', 'x')])
        with self.assertRaisesRegex(tg.TrajectoryError, 'NEGATIVE_STEP_UNSUPPORTED'):
            tg.validate_query(q)
        with self.assertRaisesRegex(tg.TrajectoryError, 'NEGATIVE_STEP_UNSUPPORTED'):
            tg.PreparedQuery(q)
        with tg.negatives_loaded():
            tg.PreparedQuery(q)
        with self.assertRaisesRegex(tg.TrajectoryError, 'NEGATIVE_STEP_UNSUPPORTED'):
            tg.validate_query(q)  # and the context is closed after it
        # R3: per thread. A thread inside the context never opens it for another running at the same time.
        import threading
        inside, outside, go = threading.Event(), [], threading.Event()
        def holder():
            with tg.negatives_loaded():
                inside.set()
                go.wait(5)
        def other():
            inside.wait(5)
            try:
                tg.validate_query(q)
                outside.append('accepted')
            except tg.TrajectoryError as error:
                outside.append(str(error))
            go.set()
        threads = [threading.Thread(target=holder), threading.Thread(target=other)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(10)
        self.assertEqual(outside, ['NEGATIVE_STEP_UNSUPPORTED'])

    def test_api_match_events_loads_negatives(self):
        from . import api
        q = query([nstep('N', 'x')])
        out = api.match_events(q, [patient([neg('n', 'x', (3, 3))])])
        self.assertEqual(out['results'][0]['binding'], {'N': 'n'})
        with self.assertRaisesRegex(tg.TrajectoryError, 'NEGATIVE_STEP_UNSUPPORTED'):
            tg.run(q, [patient([neg('n', 'x', (3, 3))])])

    def test_a_request_without_a_negative_step_takes_none_of_the_w17_paths(self):
        rng = random.Random('w17-untouched')
        for _ in range(60):
            q, p = random_case(rng, rng.choice(['chain', 'tree', 'graph']), True)
            pq = tg.PreparedQuery(q)
            self.assertIs(pq.query, q)
            self.assertFalse(pq.negative)
            self.assertIs(tg.with_polarity(p), p)
            self.assertIs(tg.internal_query(q), q)
            with mock.patch.object(tg, 'with_polarity', wraps=tg.with_polarity) as seen:
                tg.match(q, p)
            self.assertTrue(seen.call_args_list)
            self.assertTrue(all(c.args[0] is p for c in seen.call_args_list))

    def test_the_engine_decides_the_internal_query(self):
        q = query([nstep('N', 'x', 'first'), {'id': 'A', 'concept': 'y'}],
                  [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'A', 'min': 0}])
        with tg.negatives_loaded():
            pq = tg.PreparedQuery(q)
        self.assertEqual(pq.query['steps'][0], {'id': 'N', 'concept': 'documented-absent:x', 'occurrence': 'first'})
        self.assertEqual(q['steps'][0]['polarity'], 'absent')  # the request is not changed


if __name__ == '__main__':
    unittest.main()
