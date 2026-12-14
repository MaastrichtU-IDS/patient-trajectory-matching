"""D61: `store_partial`, the partial match (induced sub-patterns), on small worlds with a scripted store.

The scripted store answers each sub-request from a table {patient: {set of counted steps: (status, extra)}}; a set not in
the table answers a complete `none`. So every case here states what the engine says of every set, and the test reads what the
module makes of it. Run as a module: `python -m unittest patterns.test_store_partial`."""
import copy
import unittest

from patterns import store_conditions as sc
from patterns import store_partial as sp

COUNTED = ('A', 'B', 'C')
NONE = ('none', {'complete': True})
FOUND = ('exact', {})
POSSIBLE = ('possible', {})
UNDECIDED = ('unresolved', {'reason': 'OCCURRENCE_TIME_COUPLED'})
UNCOVERED = ('not_comparable', {'reason': 'NO_SOURCE_COVERAGE', 'uncovered_steps': ['B']})


def query(counted=COUNTED, anchor=None):
    """A request: the hidden `@h` (first seizure), the counted steps, optionally a user step identical to `@h`, and the
    relations edge:0 (A to B), edge:1 (B to C), an anchor relation and the index relations, with a relaxation and a budget."""
    steps = [{'id': 'X', 'concept': 'seizure', 'occurrence': 'first'}] if anchor else []
    steps += [{'id': s, 'concept': f'c_{s.lower()}', 'occurrence': 'any'} for s in counted]
    steps.append({'id': '@h', 'concept': 'seizure', 'occurrence': 'first'})
    rel = lambda i, a, b: {'id': i, 'kind': 'after', 'from': a, 'to': b, 'min': 0}  # noqa: E731
    relations = [rel('edge:0', 'A', 'B'), rel('edge:1', 'B', 'C')]
    if anchor:
        relations.append(rel('edge:x', 'X', 'A'))
    relations += [rel(f'index:scope:{s}', 'START', s) for s in counted] + [rel(f'index:scope-start:{s}', '@h', s) for s in counted]
    relations.append(rel('index:followed', '@h', 'END'))
    return {'profile': 'trajectory-graph-1.0', 'scope': 'any', 'steps': steps, 'relations': relations,
            'relaxations': [{'id': 'edge:0', 'kind': 'extend_max', 'cost': '0.25', 'relation': 'edge:0', 'max': 9}],
            'budget': '1', 'search_budget': 40000}


class Scripted:
    """The store as the module sees it: `run(query, conditions, pids)`; it records every call."""

    def __init__(self, table, counted=COUNTED):
        self.table, self.counted, self.calls = table, set(counted), []

    def run(self, q, conditions, pids):
        keep = frozenset(s['id'] for s in q['steps'] if s['id'] in self.counted)
        self.calls.append((keep, list(pids)))
        out = []
        for pid in pids:
            status, extra = self.table.get(pid, {}).get(keep, FOUND if not keep else NONE)   # the period's own event is found by default
            r = {'patient_id': pid, 'status': status, **extra}
            if status in ('exact', 'possible'):
                r['binding'] = {s: f'{pid}/{s}' for s in sorted(keep)}
            out.append(r)
        return out

    def sets(self):
        return [sorted(k) for k, _ in self.calls]


def answer(statuses):
    """The main answer: {patient: status} -> results (a `none` is complete unless named incomplete)."""
    out = []
    for pid, st in statuses.items():
        r = {'patient_id': pid, 'status': st if isinstance(st, str) else st[0]}
        if not isinstance(st, str):
            r.update(st[1])
        elif st == 'none':
            r['complete'] = True
        out.append(r)
    return {'results': out}


def S(*steps):
    return frozenset(steps)


def run_parts(table, statuses, q=None, conditions=None, hidden=('@h',), counted=COUNTED, **kw):
    world = Scripted(table, counted)
    ans = answer(statuses)
    before = copy.deepcopy((q or query(counted), conditions, ans))
    kw.setdefault('started', 0.0)
    kw.setdefault('clock', lambda: 0.0)
    out = sp.parts(world.run, q or query(counted), conditions, ans, list(hidden), **kw)
    assert before == (q or query(counted), conditions, ans), 'parts changed what it was given'
    return out, world


class AnchorIdentical(unittest.TestCase):
    def test_a_user_step_identical_to_the_first_hidden_step(self):
        q = query(anchor=True)
        self.assertEqual(sp.anchor_identical(q, None, ['@h']), ['X'])
        self.assertEqual(sp.counted_steps(q, None, ['@h']), ['A', 'B', 'C'])

    def test_a_condition_on_the_step_or_the_hidden_step_stops_it(self):
        q = query(anchor=True)
        self.assertEqual(sp.anchor_identical(q, {'steps': {'X': {'occurrence': {'nth': 2}}}}, ['@h']), [])
        self.assertEqual(sp.anchor_identical(q, {'steps': {'@h': {'occurrence': {'nth': 3}}}}, ['@h']), [])

    def test_a_relaxation_naming_the_step_stops_it(self):
        q = query(anchor=True)
        q['relaxations'].append({'id': 'node:X', 'kind': 'widen_concept', 'cost': '0.5', 'step': 'X', 'concept': 'seizure'})
        self.assertEqual(sp.anchor_identical(q, None, ['@h']), [])
        self.assertEqual(sp.anchor_identical(query(anchor=True), {'relaxations': [{'id': 'n', 'step': 'X'}]}, ['@h']), [])

    def test_only_first_and_last_hidden_steps_count(self):
        q = query(anchor=True)
        q['steps'][-1]['occurrence'] = 'any'
        self.assertEqual(sp.anchor_identical(q, None, ['@h']), [])

    def test_the_concept_and_occurrence_must_both_agree(self):
        q = query(anchor=True)
        q['steps'][0]['occurrence'] = 'last'
        self.assertEqual(sp.anchor_identical(q, None, ['@h']), [])
        q = query(anchor=True)
        q['steps'][0]['concept'] = 'fever'
        self.assertEqual(sp.anchor_identical(q, None, ['@h']), [])

    def test_no_hidden_step_no_anchor(self):
        self.assertEqual(sp.anchor_identical(query(anchor=True), None, []), [])


class Restrict(unittest.TestCase):
    def test_the_keep_relaxations_defect_keeps_only_relaxations_the_sub_request_can_answer(self):
        from unittest.mock import patch
        q = query(anchor=True)
        sub, _ = sp.restrict(q, None, ['A', 'B'], ['@h'])
        self.assertEqual((sub['relaxations'], sub['budget']), ([], '0'))
        with patch.object(sp, '_DEFECT', 'keep_relaxations'):
            kept, _ = sp.restrict(q, None, ['A', 'B'], ['@h'])
            self.assertEqual([x['id'] for x in kept['relaxations']], ['edge:0'])        # a valid sub-request, so the store answers
            self.assertEqual(kept['budget'], '1')
            dropped, _ = sp.restrict(q, None, ['A', 'C'], ['@h'])
            self.assertEqual(dropped['relaxations'], [])                                 # edge:0 is no longer in the sub-request

    def test_relations_among_the_kept_steps_the_fixed_ones_and_the_anchors(self):
        q = query(anchor=True)
        sub, _ = sp.restrict(q, None, ['A', 'C'], ['@h', 'X'])
        ids = {r['id'] for r in sub['relations']}
        self.assertIn('edge:x', ids)                  # a relation to the anchor-identical step is kept with A
        self.assertNotIn('edge:0', ids)               # A to B: B is not kept
        self.assertNotIn('edge:1', ids)
        self.assertIn('index:scope:A', ids)           # START is an end that is always kept
        self.assertIn('index:scope-start:C', ids)
        self.assertIn('index:followed', ids)          # hidden to END
        self.assertNotIn('index:scope:B', ids)
        self.assertEqual([s['id'] for s in sub['steps']], ['X', 'A', 'C', '@h'])

    def test_a_relation_between_two_kept_steps_is_kept_whole(self):
        sub, _ = sp.restrict(query(), None, ['A', 'B'], ['@h'])
        self.assertEqual([r for r in sub['relations'] if r['id'] == 'edge:0'], [r for r in query()['relations'] if r['id'] == 'edge:0'])

    def test_no_relaxations_budget_zero_and_the_search_budget_kept(self):
        sub, _ = sp.restrict(query(), None, ['A'], ['@h'])
        self.assertEqual(sub['relaxations'], [])
        self.assertEqual(sub['budget'], '0')
        self.assertEqual(sub['search_budget'], 40000)

    def test_the_fixed_steps_alone(self):
        sub, _ = sp.restrict(query(), None, [], ['@h'])
        self.assertEqual([s['id'] for s in sub['steps']], ['@h'])
        self.assertEqual({r['id'] for r in sub['relations']}, {'index:followed'})

    def test_nothing_given_is_changed(self):
        q = query(anchor=True)
        c = {'profile': sc.GENE_PROFILE, 'steps': {'B': {'gene': {}}}, 'relaxations': [{'id': 'n', 'step': 'B'}]}
        before = copy.deepcopy((q, c))
        sp.restrict(q, c, ['A'], ['@h'])
        self.assertEqual((q, c), before)

    def test_conditions_follow_the_kept_steps(self):
        c = {'profile': 'execution-store-conditions-1.1', 'steps': {'A': {'unit': 'kg'}, 'B': {'unit': 'g'}},
             'relaxations': [{'id': 'node:A', 'kind': 'widen_value', 'step': 'A'}]}
        _, sub = sp.restrict(query(), c, ['A'], ['@h'])
        self.assertEqual(sub, {'profile': 'execution-store-conditions-1.1', 'steps': {'A': {'unit': 'kg'}}})

    def test_a_stated_request_with_no_condition_left_sends_none(self):
        c = {'profile': 'execution-store-conditions-1.1', 'steps': {'B': {'unit': 'g'}}}
        self.assertIsNone(sp.restrict(query(), c, ['A'], ['@h'])[1])

    def test_a_condition_on_a_fixed_step_is_kept(self):
        c = {'profile': 'execution-store-conditions-1.1', 'steps': {'@h': {'occurrence': {'nth': 3}}}}
        self.assertEqual(sp.restrict(query(), c, ['A'], ['@h'])[1]['steps'], {'@h': {'occurrence': {'nth': 3}}})

    def test_the_gene_profile_without_its_gene_step(self):
        rel = {'relative': {'kind': 'rise'}}
        gene = {'profile': sc.GENE_PROFILE, 'steps': {'B': {'gene': {}}, 'C': rel}}
        self.assertEqual(sp.restrict(query(), gene, ['A', 'C'], ['@h'])[1]['profile'], 'execution-store-conditions-1.2')
        self.assertEqual(sp.restrict(query(), {**gene, 'steps': {'B': {'gene': {}}, 'C': {'unit': 'x'}}}, ['A', 'C'], ['@h'])[1]['profile'],
                         'execution-store-conditions-1.1')
        self.assertEqual(sp.restrict(query(), gene, ['A', 'B'], ['@h'])[1]['profile'], sc.GENE_PROFILE)

    def test_coded_only_stays_coded_only(self):
        coded = {'profile': sc.GENE_CODED_PROFILE, 'exclude_kinds': ['mention'], 'steps': {'B': {'gene': {}}}}
        sub = sp.restrict(query(), coded, ['A'], ['@h'])[1]
        self.assertEqual(sub['profile'], sc.CODED_PROFILE)
        self.assertEqual(sub['exclude_kinds'], ['mention'])
        self.assertEqual(sub['steps'], {})          # coded only keeps its conditions (the exclusion) with no step left
        self.assertEqual(sp.restrict(query(), coded, ['B'], ['@h'])[1]['profile'], sc.GENE_CODED_PROFILE)


class Lattice(unittest.TestCase):
    def test_the_largest_part_and_its_class(self):
        table = {'p': {S('A'): FOUND, S('B'): FOUND, S('C'): FOUND, S('A', 'B'): FOUND, S('A', 'C'): NONE, S('B', 'C'): NONE}}
        out, world = run_parts(table, {'p': 'none'})
        p = out['patients']['p']
        self.assertEqual((p['k'], p['class'], p['n']), (2, 'part', 3))
        self.assertEqual(p['largest']['steps'], ['A', 'B'])
        self.assertEqual(p['steps'], {'A': 'found', 'B': 'found', 'C': 'found'})
        self.assertTrue(p['complete'])          # the full set is the main request's complete none
        self.assertEqual(p['relations'], {'edge:0': 'holds'})
        self.assertNotIn([ 'A', 'B', 'C'], world.sets())      # the full set is never asked
        self.assertEqual(out['counts'], {'part': 1, 'nothing': 0, 'nothing_not_comparable': 0, 'undecided': 0, 'stopped': 0})

    def test_each_set_is_asked_only_where_every_smaller_subset_was_found(self):
        table = {'p': {S('A'): FOUND, S('B'): NONE, S('C'): FOUND}, 'q': {S('A'): FOUND, S('B'): FOUND, S('C'): FOUND}}
        out, world = run_parts(table, {'p': 'none', 'q': 'none'})
        asked = {tuple(sorted(k)): pids for k, pids in world.calls}
        self.assertEqual(asked[('A', 'B')], ['q'])
        self.assertEqual(asked[('A', 'C')], ['p', 'q'])
        self.assertEqual(asked[('B', 'C')], ['q'])

    def test_unrelated_pairs_are_named(self):
        table = {'p': {S('A'): FOUND, S('C'): FOUND, S('A', 'C'): FOUND}}
        out, _ = run_parts(table, {'p': 'none'})
        p = out['patients']['p']
        self.assertEqual((p['k'], p['largest']['steps'], p['relations']), (2, ['A', 'C'], {'A+C': 'unrelated'}))

    def test_exact_beats_possible_then_more_relations_then_the_earlier_steps(self):
        base = {S('A'): FOUND, S('B'): FOUND, S('C'): FOUND}
        # all three pairs found: A+B and B+C hold a relation, A+C none; ties on relations go to the earlier steps
        table = {'p': {**base, S('A', 'B'): FOUND, S('A', 'C'): FOUND, S('B', 'C'): FOUND}}
        self.assertEqual(run_parts(table, {'p': 'none'})[0]['patients']['p']['largest']['steps'], ['A', 'B'])
        table = {'p': {**base, S('A', 'B'): POSSIBLE, S('B', 'C'): FOUND}}
        self.assertEqual(run_parts(table, {'p': 'none'})[0]['patients']['p']['largest']['steps'], ['B', 'C'])
        table = {'p': {**base, S('A', 'B'): POSSIBLE, S('A', 'C'): FOUND}}
        out = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual((out['largest']['steps'], out['largest']['certainty']), (['A', 'C'], 'exact'))   # exact first, though no relation
        table = {'p': {**base, S('A', 'C'): FOUND, S('B', 'C'): FOUND}}
        self.assertEqual(run_parts(table, {'p': 'none'})[0]['patients']['p']['largest']['steps'], ['B', 'C'])   # a relation beats order

    def test_an_undecided_single_does_not_block_its_supersets(self):
        table = {'p': {S('A'): FOUND, S('B'): UNDECIDED, S('C'): NONE, S('A', 'B'): FOUND}}
        out, world = run_parts(table, {'p': 'none'})
        p = out['patients']['p']
        self.assertEqual((p['k'], p['largest']['steps']), (2, ['A', 'B']))
        self.assertEqual(p['steps']['B'], 'found')      # proven by the found superset
        self.assertIn(['A', 'B'], world.sets())

    def test_the_full_set_is_answered_by_the_main_answer_and_never_asked(self):
        table = {'p': {S('A'): FOUND, S('B'): FOUND, S('C'): FOUND, S('A', 'B'): FOUND, S('A', 'C'): FOUND, S('B', 'C'): FOUND}}
        out, world = run_parts(table, {'p': 'none'})
        self.assertTrue(out['patients']['p']['complete'])
        # an incomplete none is incomplete about the relaxations: the unrelaxed request still has no binding
        out, _ = run_parts(table, {'p': ('none', {'complete': False})})
        self.assertEqual(out['patients']['p']['k'], 2)
        self.assertTrue(out['patients']['p']['complete'])
        # a not_comparable rules nothing out
        out, _ = run_parts(table, {'p': ('not_comparable', {'reason': 'ADMISSION_EXCLUDED_RECORDS'})})
        self.assertFalse(out['patients']['p']['complete'])
        self.assertNotIn(['A', 'B', 'C'], world.sets())

    def test_the_full_set_is_tried_only_where_the_lattice_would_try_it(self):
        # B is not comparable alone, so no pair with B is tried and the full set is untried: the main none does not count
        table = {'p': {S('A'): FOUND, S('B'): UNCOVERED, S('C'): FOUND, S('A', 'C'): FOUND}}
        p = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual(p['k'], 2)
        self.assertFalse(p['complete'])

    def test_complete_needs_every_larger_set_ruled_out(self):
        # k = 1 (A found); the pairs: A+B absent, A+C absent; B+C is untried (B, C absent) but its subsets are absent: ruled out
        table = {'p': {S('A'): FOUND, S('A', 'B'): NONE, S('A', 'C'): NONE}}
        self.assertTrue(run_parts(table, {'p': 'none'})[0]['patients']['p']['complete'])
        # an incomplete none of a tried pair leaves it open
        table = {'p': {S('A'): FOUND, S('B'): FOUND, S('C'): NONE, S('A', 'B'): ('none', {'complete': False})}}
        out = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual(out['k'], 1)
        self.assertFalse(out['complete'])
        # a tried pair that is not comparable
        table = {'p': {S('A'): FOUND, S('B'): FOUND, S('C'): NONE, S('A', 'B'): UNCOVERED}}
        self.assertFalse(run_parts(table, {'p': 'none'})[0]['patients']['p']['complete'])

    def test_an_untried_larger_set_with_an_uncovered_single_leaves_complete_false(self):
        table = {'p': {S('A'): FOUND, S('B'): UNCOVERED, S('C'): NONE}}
        p = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual((p['k'], p['class']), (1, 'part'))
        self.assertFalse(p['complete'])
        self.assertEqual(p['steps'], {'A': 'found', 'B': 'not_comparable', 'C': 'absent'})
        self.assertEqual(p['not_comparable'], {'B': {'reason': 'NO_SOURCE_COVERAGE', 'uncovered_steps': ['B']}})

    def test_every_not_comparable_single_carries_its_own_reason_and_steps(self):
        excluded = ('not_comparable', {'reason': 'ADMISSION_EXCLUDED_RECORDS', 'excluded_steps': ['C']})
        table = {'p': {S('A'): FOUND, S('B'): UNCOVERED, S('C'): excluded}}
        p = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual(p['not_comparable']['C'], {'reason': 'ADMISSION_EXCLUDED_RECORDS', 'excluded_steps': ['C']})
        self.assertEqual(p['not_comparable']['B']['reason'], 'NO_SOURCE_COVERAGE')

    def test_a_none_with_no_part_is_nothing(self):
        out, _ = run_parts({}, {'p': 'none'})
        p = out['patients']['p']
        self.assertEqual((p['k'], p['class'], p['largest'], p['relations'], p['complete']), (0, 'nothing', None, {}, True))
        self.assertEqual(out['counts']['nothing'], 1)

    def test_nothing_not_comparable_and_undecided(self):
        table = {'p': {S('A'): UNCOVERED, S('B'): NONE, S('C'): UNCOVERED}, 'q': {S('A'): UNDECIDED, S('B'): NONE, S('C'): NONE},
                 'r': {S('A'): ('none', {'complete': False}), S('B'): NONE, S('C'): NONE}}
        out, _ = run_parts(table, {'p': 'none', 'q': 'none', 'r': 'none'})
        self.assertEqual([out['patients'][x]['class'] for x in 'pqr'], ['nothing (not comparable)', 'undecided', 'undecided'])
        self.assertEqual(out['counts'], {'part': 0, 'nothing': 0, 'nothing_not_comparable': 1, 'undecided': 2, 'stopped': 0})

    def test_the_class_comes_from_k_first(self):
        table = {'p': {S('A'): UNDECIDED, S('B'): FOUND, S('C'): UNCOVERED}}
        p = run_parts(table, {'p': 'none'})[0]['patients']['p']
        self.assertEqual(p['class'], 'part')

    def test_not_comparable_patients_are_examined_too(self):
        table = {'p': {S('A'): FOUND}}
        out, _ = run_parts(table, {'p': ('not_comparable', {'reason': 'NO_SOURCE_COVERAGE'})})
        self.assertEqual(out['patients']['p']['class'], 'part')

    def test_exact_possible_relaxed_unresolved_and_excluded_patients_have_no_partial(self):
        out, _ = run_parts({}, {'e': 'exact', 'p': 'possible', 'r': 'relaxed', 'u': 'unresolved', 'x': 'excluded', 'n': 'none'})
        self.assertEqual(list(out['patients']), ['n'])

    def test_a_patient_without_a_window_is_not_examined(self):
        out, world = run_parts({}, {'a': 'none', 'b': 'none'}, windowed={'a'})
        self.assertEqual(list(out['patients']), ['a'])
        self.assertTrue(all(pids == ['a'] for _, pids in world.calls))

    def test_the_period_check(self):
        table = {'p': {S(): FOUND}, 'q': {S(): NONE}, 'r': {S(): UNCOVERED}, 's': {S(): UNDECIDED}}
        out, world = run_parts(table, {x: 'none' for x in 'pqrs'})
        self.assertEqual([out['patients'][x]['period'] for x in 'pqrs'], ['found', 'absent', 'not_comparable', 'undecided'])
        self.assertEqual(sum(1 for k, _ in world.calls if k == S()), 1)      # asked once, over every patient
        self.assertTrue(out['patients']['q']['complete'])      # no set matches: every larger set is ruled out

    def test_no_fixed_step_no_period(self):
        q = query()
        q['steps'] = [s for s in q['steps'] if s['id'] != '@h']
        q['relations'] = [r for r in q['relations'] if '@h' not in (r['from'], r['to'])]
        out, world = run_parts({}, {'p': 'none'}, q=q, hidden=())
        self.assertNotIn('period', out['patients']['p'])
        self.assertNotIn(S(), [k for k, _ in world.calls])
        self.assertEqual(out['n'], 3)

    def test_one_counted_step_has_no_partial_but_counts(self):
        q = query(counted=('A',))
        out, _ = run_parts({'p': {S('A'): FOUND}}, {'p': 'none', 'e': 'exact'}, q=q, counted=('A',))
        self.assertEqual(out['patients'], {})
        self.assertEqual(out['step_counts'], {'A': 2})
        out, world = run_parts({}, {'p': 'none'}, q={**query(), 'steps': [s for s in query()['steps'] if s['id'] == '@h']}, hidden=('@h',))
        self.assertEqual((out['patients'], out['requests'], world.calls), ({}, 0, []))


class AnchorStep(unittest.TestCase):
    def test_the_anchor_identical_step_is_fixed_and_uncounted(self):
        q = query(anchor=True)
        table = {'p': {S('A'): FOUND, S('B'): NONE, S('C'): NONE}}
        out, world = run_parts(table, {'p': 'none'}, q=q)
        self.assertEqual((out['n'], out['steps'], out['anchor']), (3, ['A', 'B', 'C'], ['X']))
        self.assertEqual(out['patients']['p']['anchor'], ['X'])
        self.assertNotIn('X', out['patients']['p']['steps'])
        self.assertTrue(all(any(s['id'] == 'X' for s in [{'id': 'X'}]) for _ in world.calls))

    def test_the_sub_request_keeps_the_anchor_step_and_its_relations(self):
        seen = []
        q = query(anchor=True)

        def run(sub, conditions, pids):
            seen.append(sub)
            return [{'patient_id': p, 'status': 'none', 'complete': True} for p in pids]
        sp.parts(run, q, None, answer({'p': 'none'}), ['@h'], 0.0, clock=lambda: 0.0)
        self.assertTrue(seen)
        for sub in seen:
            ids = {s['id'] for s in sub['steps']}
            self.assertLessEqual({'X', '@h'}, ids)
            self.assertTrue(any(r['id'] == 'edge:x' for r in sub['relations']) == ('A' in ids))

    def test_the_anchor_count_is_the_fixed_only_found_count(self):
        table = {'p': {S(): FOUND}, 'q': {S(): NONE}, 'r': {S(): NONE}}
        out, _ = run_parts(table, {'e': 'exact', 'p': 'none', 'q': 'none', 'r': 'relaxed'}, q=query(anchor=True))
        # e is found by the full match; p's fixed steps match; q's do not; r (relaxed, no table entry) answers none
        self.assertEqual(out['anchor_counts'], {'X': 2})
        self.assertEqual(out['anchor_counts_undecided'], 0)


class StepCounts(unittest.TestCase):
    def test_full_found_plus_level_one_over_the_others(self):
        table = {'p': {S('A'): FOUND, S('B'): FOUND}, 'r': {S('A'): FOUND}, 'u': {S('A'): UNDECIDED, S('B'): FOUND}}
        statuses = {'e': 'exact', 'f': 'possible', 'p': 'none', 'r': 'relaxed', 'u': 'unresolved', 'x': 'excluded'}
        out, world = run_parts(table, statuses)
        self.assertEqual(out['step_counts'], {'A': 4, 'B': 4, 'C': 2})
        self.assertEqual(out['step_counts_undecided'], {'A': 1, 'B': 0, 'C': 0})
        self.assertFalse(out['step_counts_complete'])
        singles = {tuple(k): pids for k, pids in world.calls if len(k) == 1}
        self.assertEqual(sorted(singles[('A',)]), ['p', 'r', 'u'])      # relaxed and unresolved patients are asked, excluded not
        self.assertNotIn('e', singles[('A',)])

    def test_complete_when_nothing_is_undecided(self):
        out, _ = run_parts({'p': {S('A'): FOUND}}, {'p': 'none'})
        self.assertTrue(out['step_counts_complete'])
        self.assertEqual(out['step_counts'], {'A': 1, 'B': 0, 'C': 0})

    def test_an_uncovered_single_is_neither_counted_nor_undecided(self):
        out, _ = run_parts({'p': {S('A'): UNCOVERED}}, {'p': 'none'})
        self.assertEqual((out['step_counts']['A'], out['step_counts_undecided']['A']), (0, 0))


class Stopping(unittest.TestCase):
    class Clock:
        def __init__(self):
            self.t = 0.0

        def __call__(self):
            return self.t

    def test_the_deadline_is_counted_from_the_start_of_the_call(self):
        # the call started at 0 and the main match took 1.0 s: with a 1.2 s deadline and sub-requests of 0.3 s, one fits
        clock = self.Clock()

        def run(sub, conditions, pids):
            clock.t += 0.3
            return [{'patient_id': p, 'status': 'none', 'complete': True} for p in pids]
        clock.t = 1.0
        out = sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock, deadline_s=1.2)
        self.assertEqual(out['stopped'], 'DEADLINE')
        self.assertEqual(out['requests'], 1)      # the fixed-only request; the singles would end past the deadline (1.3 + 0.3)
        self.assertEqual(out['stopped_level'], 1)   # the first set not asked is a single

    def test_the_stopped_level_is_the_size_of_the_first_set_not_asked(self):
        for deadline, level in ((0.2, 0), (1.4, 2)):
            clock = self.Clock()

            def run(sub, conditions, pids):
                clock.t += 0.3
                keep = frozenset(s['id'] for s in sub['steps'] if s['id'] in COUNTED)
                return [{'patient_id': p, 'status': 'exact' if len(keep) <= 1 else 'none', 'complete': True, 'binding': {}}
                        for p in pids]
            clock.t = 0.2 if level == 0 else 0.0
            out = sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock, deadline_s=deadline)
            self.assertEqual(out['stopped'], 'DEADLINE', deadline)
            self.assertEqual(out['stopped_level'], level, deadline)
        table = {'p': {S('A'): FOUND}}
        out, _ = run_parts(table, {'p': 'none'})
        self.assertNotIn('stopped_level', out)

    def test_a_stopped_patient_is_never_nothing(self):
        clock = self.Clock()

        def run(sub, conditions, pids):
            clock.t += 0.5
            return [{'patient_id': p, 'status': 'none', 'complete': True} for p in pids]
        out = sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock, deadline_s=1.2)
        p = out['patients']['p']
        self.assertEqual(out['stopped'], 'DEADLINE')
        self.assertIn('not_asked', p['steps'].values())
        self.assertEqual((p['class'], p['stopped'], p['complete']), ('undecided', True, False))
        self.assertEqual(out['counts']['stopped'], 1)
        self.assertGreater(out['step_counts_undecided']['C'], 0)
        self.assertFalse(out['step_counts_complete'])

    def test_a_stopped_lattice_with_a_part_says_at_least_k(self):
        clock = self.Clock()
        found = {S(), S('A'), S('B'), S('C')}

        def run(sub, conditions, pids):
            clock.t += 0.3
            keep = frozenset(s['id'] for s in sub['steps'] if s['id'] in COUNTED)
            return [{'patient_id': p, 'status': 'exact' if keep in found else 'none', 'complete': True, 'binding': {}} for p in pids]
        out = sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock, deadline_s=1.4)
        p = out['patients']['p']
        self.assertEqual(out['requests'], 4)       # the fixed-only check and the three singles; no pair fits
        self.assertEqual((p['k'], p['class'], p['complete'], p['stopped']), (1, 'part', False, True))

    # D61b: the guard starts a sub-request when the clock plus the longest so far is under the deadline, but a sub-request can be longer
    # than the longest before it, and the first has no estimate. These two shapes, at the default deadline, end by the deadline and
    # inside the hosted kill (2.0 s, `server.HOSTED_MATCH_TIME_LIMIT`; a uniform plant would be predicted by the guard and could not fail).
    HOSTED_KILL_S = 2.0

    def planted(self, main_ends, duration):
        clock = self.Clock()

        def run(sub, conditions, pids):
            clock.t += duration(clock.t, len(sub['steps']))
            keep = frozenset(s['id'] for s in sub['steps'] if s['id'] in COUNTED)
            return [{'patient_id': p, 'status': 'exact' if len(keep) <= 1 else 'none', 'complete': True, 'binding': {}} for p in pids]
        clock.t = main_ends
        out = sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock)       # the default deadline
        return out, clock.t

    def test_fast_sub_requests_then_one_four_times_longer_just_under_the_deadline_end_by_the_deadline_inside_the_kill(self):
        deadline = sp.DEADLINE_S
        out, end = self.planted(deadline - 0.35, lambda t, n: 0.4 if t > deadline - 0.21 else 0.05)
        self.assertEqual(out['stopped'], 'DEADLINE')
        self.assertGreater(out['requests'], 3)                        # several fast ones ran, then the slow one
        self.assertGreater(end, deadline)                             # the slow sub-request did overshoot the deadline ...
        self.assertLess(end, self.HOSTED_KILL_S)                      # ... and the kill is not reached
        self.assertGreaterEqual(self.HOSTED_KILL_S - deadline, sp.PARTIAL_RESERVE_S)

    def test_a_main_match_just_under_the_deadline_then_an_unguarded_first_sub_request_ends_inside_the_kill(self):
        deadline = sp.DEADLINE_S
        out, end = self.planted(deadline - 0.05, lambda t, n: 0.4)   # the fixed-only check: `longest` is still 0, so it is asked
        self.assertEqual(out['stopped'], 'DEADLINE')
        self.assertEqual(out['requests'], 1)
        self.assertLess(end, self.HOSTED_KILL_S)

    def test_the_planted_shapes_would_cross_the_kill_at_a_deadline_without_a_reserve(self):
        # the tests above can fail: at a deadline of 1.9 s the same two shapes end past 2.0 s
        for main_ends, duration in ((1.9 - 0.35, lambda t, n: 0.4 if t > 1.9 - 0.21 else 0.05), (1.9 - 0.05, lambda t, n: 0.4)):
            clock = self.Clock()

            def run(sub, conditions, pids):
                clock.t += duration(clock.t, len(sub['steps']))
                keep = frozenset(s['id'] for s in sub['steps'] if s['id'] in COUNTED)
                return [{'patient_id': p, 'status': 'exact' if len(keep) <= 1 else 'none', 'complete': True, 'binding': {}} for p in pids]
            clock.t = main_ends
            sp.parts(run, query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=clock, deadline_s=1.9)
            self.assertGreaterEqual(clock.t, self.HOSTED_KILL_S)

    def test_the_cap_stops_the_lattice(self):
        table = {'p': {S('A'): FOUND, S('B'): FOUND, S('C'): FOUND}}
        out, world = run_parts(table, {'p': 'none'}, max_requests=4)
        self.assertEqual((out['requests'], out['stopped']), (4, 'MAX_REQUESTS'))
        self.assertFalse(out['patients']['p']['complete'])

    def test_an_unbounded_run_asks_at_most_two_to_the_n_minus_one(self):
        table = {'p': {S(c): FOUND for c in 'ABC'}}
        table['p'].update({S('A', 'B'): FOUND, S('A', 'C'): FOUND, S('B', 'C'): FOUND})
        out, _ = run_parts(table, {'p': 'none'})
        self.assertEqual(out['requests'], 7)
        self.assertNotIn('stopped', out)

    def test_a_missing_sub_result_is_an_error(self):
        with self.assertRaises(ValueError):
            sp.parts(lambda q, c, pids: [], query(), None, answer({'p': 'none'}), ['@h'], 0.0, clock=lambda: 0.0)


class Category(unittest.TestCase):
    def test_categories(self):
        c = sp.category
        self.assertEqual([c({'status': s}) for s in ('exact', 'possible')], ['found', 'found'])
        self.assertEqual(c({'status': 'none'}), 'absent')
        self.assertEqual(c({'status': 'none', 'complete': True}), 'absent')
        self.assertEqual(c({'status': 'none', 'complete': False}), 'undecided')
        self.assertEqual(c({'status': 'unresolved'}), 'undecided')
        self.assertEqual(c({'status': 'not_comparable'}), 'uncovered')
        self.assertEqual(c({'status': 'relaxed'}), 'undecided')      # cannot occur at budget 0; never read as found or absent


if __name__ == '__main__':
    unittest.main()
