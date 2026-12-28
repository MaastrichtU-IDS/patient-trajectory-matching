"""D61's measuring tool (`tools/d61_measure.py`): every check shown able to fail, on scripted stores, and one run on the served
page cohort. Run as a module: `python -m unittest tools.test_d61_measure`. The integration class needs the generated page cohort
(`python demos/mockups/synthetic/generate.py`), DuckDB and node (`NODE=...`), and skips without them."""
import ast
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import types
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups')]
import d61_measure as m  # noqa: E402
from patterns import store_partial as sp  # noqa: E402
from patterns import test_store_partial as ts  # noqa: E402

S = ts.S
NODE = os.environ.get('NODE')
COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'


def spec_of_world(anchor=False):
    q = ts.query(anchor=anchor)
    return {'query': q, 'conditions': None, 'windows': {}, 'index': {'rule': 'index_anchor_v1', 'start': {'step': '@h', 'offset': 0}, 'end': None}}


class World:
    """A scripted store behind both sides of the check: the served partial (built by `store_partial.parts`) and the
    evaluator's own sub-requests."""

    def __init__(self, table, statuses, anchor=False, **kw):
        self.spec = spec_of_world(anchor)
        self.statuses = statuses
        self.table = table
        self.world = ts.Scripted(table)
        self.main = ts.answer(statuses)
        out = sp.parts(self.world.run, self.spec['query'], None, self.main, ['@h'], 0.0, clock=kw.pop('clock', lambda: 0.0), **kw)
        self.served = {'results': [dict(r, **({'partial': out['patients'][r['patient_id']]} if r['patient_id'] in out['patients'] else {}))
                                   for r in self.main['results']],
                       'partial_counts': out['counts'], 'partial_steps': out['steps'],
                       **({'partial_stopped': out['stopped'], 'partial_stopped_level': out['stopped_level']} if 'stopped' in out else {}),
                       **{k: out[k] for k in ('step_counts', 'step_counts_undecided', 'step_counts_complete', 'anchor_counts',
                                              'anchor_counts_undecided') if k in out}}
        self.out = out
        self.pids = [r['patient_id'] for r in self.main['results']]

    def ask(self, keep):
        return {r['patient_id']: r for r in ts.Scripted(self.table).run(
            {'steps': [{'id': s} for s in sorted(keep)]}, None, self.pids)}

    def check(self, served=None, **kw):
        return m.check_structure(self.spec, self.main, served or self.served, self.ask, **kw)

    def mutated(self, pid, **changes):
        served = copy.deepcopy(self.served)
        for r in served['results']:
            if r['patient_id'] == pid:
                r['partial'].update(changes)
        return served


TABLE = {
    'p': {S('A'): ts.FOUND, S('B'): ts.FOUND, S('C'): ts.FOUND, S('A', 'B'): ts.FOUND, S('A', 'C'): ts.NONE, S('B', 'C'): ts.NONE},
    'q': {S('A'): ts.UNCOVERED, S('B'): ts.FOUND, S('C'): ts.NONE, S(): ts.FOUND},
    'r': {S('A'): ts.UNDECIDED, S('B'): ts.NONE, S('C'): ts.NONE},
    'u': {S('A'): ts.POSSIBLE, S('B'): ts.NONE, S('C'): ts.NONE},
    'v': {S('A'): ts.UNCOVERED, S('B'): ts.NONE, S('C'): ts.NONE},
    'w': {S('A'): ts.UNDECIDED, S('B'): ts.FOUND, S('C'): ts.FOUND, S('A', 'B'): ts.FOUND, S('B', 'C'): ts.FOUND, S('A', 'C'): ts.NONE},
}
STATUSES = {pid: 'none' for pid in 'pqruvw'}
STATUSES['e'] = 'exact'


class NoStorePartialImport(unittest.TestCase):
    def test_the_evaluator_does_not_import_the_code_under_test(self):
        tree = ast.parse((ROOT / 'tools/d61_measure.py').read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {a.name for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {f'{node.module}.{a.name}' for a in node.names} | {node.module}
        self.assertFalse({i for i in imported if 'store_partial' in i}, imported)

    def test_check_part_is_its_own_restriction(self):
        # the evaluator's restriction and the module's agree on the shapes the page sends, yet are separate code
        q = ts.query(anchor=True)
        for conditions in (None, {'profile': 'execution-store-conditions-gene-1.0', 'steps': {'B': {'gene': {}}, 'C': {'relative': {}}}},
                           {'profile': 'execution-store-conditions-gene-coded-1.0', 'exclude_kinds': ['mention'], 'steps': {'B': {'gene': {}}},
                            'relaxations': [{'id': 'n', 'step': 'B'}]}):
            for keep in ([], ['A'], ['B'], ['A', 'C'], ['A', 'B', 'C']):
                fixed = ['@h', *m.anchor_steps(q, conditions, ['@h'])]
                self.assertEqual(m.check_part(q, conditions, keep, ['@h']), sp.restrict(q, conditions, keep, fixed), (conditions, keep))
        self.assertEqual(m.anchor_steps(q, None, ['@h']), sp.anchor_identical(q, None, ['@h']))


class Seeds(unittest.TestCase):
    def test_the_ruled_seeds_and_labels_need_the_ruled_flag(self):
        for seed in (7701, 7730, 7731, 7760):
            with self.assertRaises(SystemExit):
                m.check_cohorts([seed])
        for label in m.RULED_LABELS:
            with self.assertRaises(SystemExit):
                m.check_label(label)
        self.assertEqual(m.check_cohorts([7701], ruled=True), [7701])
        self.assertEqual(m.check_cohorts(['page', 4601, 5201, 5202, 5203]), ['page', 4601, 5201, 5202, 5203])
        self.assertEqual(m.check_label('d61-dev'), 'd61-dev')

    def test_the_ruled_defaults_are_written_and_not_run(self):
        self.assertEqual((m.ARM_SEEDS[0], m.ARM_SEEDS[-1], m.ARM_EXTEND[0], m.ARM_EXTEND[-1]), (7701, 7730, 7731, 7760))
        self.assertEqual(m.RULED_LABELS, ('d61-rule', 'd61-defects-rule'))
        self.assertEqual(m.cohorts_of('page,4601,5201-5203'), ['page', 4601, 5201, 5202, 5203])

    def test_output_goes_to_verification_only_when_ruled(self):
        class A:
            output, ruled = None, False
        with self.assertRaises(SystemExit):
            m.output_for(A, 'census')
        A.output = '/tmp/x.json'
        self.assertEqual(m.output_for(A, 'census'), '/tmp/x.json')
        A.output, A.ruled = None, True
        self.assertTrue(m.output_for(A, 'census').endswith('verification/d61-census-report.json'))


class Structure(unittest.TestCase):
    def setUp(self):
        self.w = World(TABLE, STATUSES)

    def test_the_served_partial_passes(self):
        fails, examined = self.w.check()
        self.assertEqual((fails, examined), ([], 6))
        self.assertEqual({p: self.w.out['patients'][p]['class'] for p in 'pqruvw'},
                         {'p': 'part', 'q': 'part', 'r': 'undecided', 'u': 'part', 'v': 'nothing (not comparable)', 'w': 'part'})

    def fails(self, pid, **changes):
        return {c for c, _, _ in self.w.check(self.w.mutated(pid, **changes))[0]}

    def test_each_field_is_checked(self):
        p = self.w.out['patients']
        self.assertIn('k', self.fails('p', k=1))
        self.assertIn('class', self.fails('p', **{'class': 'nothing'}))
        self.assertIn('class', self.fails('r', **{'class': 'nothing'}))     # an undecided patient served as nothing
        self.assertIn('complete', self.fails('p', complete=False))
        self.assertIn('complete', self.fails('q', complete=True))
        self.assertIn('steps', self.fails('p', steps={**p['p']['steps'], 'C': 'absent'}))
        self.assertIn('steps', self.fails('w', steps={**p['w']['steps'], 'A': 'undecided'}))    # proven by the found superset: found
        self.assertIn('not_comparable', self.fails('q', not_comparable={}))
        self.assertIn('not_comparable', self.fails('q', not_comparable={'A': {'reason': 'OTHER'}}))
        self.assertIn('period', self.fails('q', period='absent'))
        self.assertIn('anchor', self.fails('p', anchor=['X']))
        self.assertIn('n', self.fails('p', n=4))
        self.assertIn('relations', self.fails('p', relations={'edge:0': 'fails'}))
        self.assertIn('relations', self.fails('p', relations={}))
        self.assertIn('largest', self.fails('p', largest=None))
        self.assertIn('largest', self.fails('p', largest={**p['p']['largest'], 'steps': ['B', 'C']}))
        self.assertIn('largest', self.fails('u', largest={**p['u']['largest'], 'certainty': 'exact'}))
        self.assertIn('largest', self.fails('p', largest={**p['p']['largest'], 'binding': {}}))
        self.assertIn('k >= 1 iff part', self.fails('r', k=1))

    def test_a_partial_on_the_wrong_results_fails(self):
        served = copy.deepcopy(self.w.served)
        for r in served['results']:
            if r['patient_id'] == 'e':
                r['partial'] = copy.deepcopy(self.w.out['patients']['p'])
        self.assertIn('partial on exactly the examined results', {c for c, _, _ in self.w.check(served)[0]})
        served = copy.deepcopy(self.w.served)
        for r in served['results']:
            r.pop('partial', None) if r['patient_id'] == 'p' else None
        self.assertIn('partial on exactly the examined results', {c for c, _, _ in self.w.check(served)[0]})

    def test_the_counts_must_sum(self):
        served = copy.deepcopy(self.w.served)
        served['partial_counts']['part'] += 1
        self.assertIn('partial_counts sums to the examined results', {c for c, _, _ in self.w.check(served)[0]})

    def test_a_relation_key_outside_largest_fails(self):
        self.assertIn('relations only on pairs of largest', self.fails('p', relations={'edge:1': 'holds'}))

    def test_a_step_of_largest_that_is_not_found_fails(self):
        steps = dict(self.w.out['patients']['p']['steps'], A='absent')
        self.assertIn('every step of largest is found', self.fails('p', steps=steps))

    def test_an_exhaustive_lattice_that_forgets_the_undecided_carry_is_caught(self):
        # the evaluator's reading with undecided sets carried (the plan's) against a served found-only lattice
        fails, _ = m.check_structure(self.w.spec, self.w.main, self.w.served, self.w.ask, carry_undecided=False)
        self.assertTrue({c for c, _, _ in fails} & {'k', 'class', 'steps', 'largest'})

    def test_not_asked_steps_only_in_stopped_partials(self):
        steps = dict(self.w.out['patients']['p']['steps'], C='not_asked')
        self.assertIn('not_asked only in stopped partials', self.fails('p', steps=steps))

    def test_a_stopped_patient_with_a_not_asked_step_is_never_nothing(self):
        steps = {'A': 'absent', 'B': 'absent', 'C': 'not_asked'}
        self.assertIn('a not_asked step is never nothing', self.fails('v', steps=steps, stopped=True, **{'class': 'nothing'}))

    def test_no_fixed_step_no_period(self):
        spec = spec_of_world()
        spec['index'] = None
        world = ts.Scripted(TABLE)
        main = ts.answer({'p': 'none'})
        out = sp.parts(world.run, spec['query'], None, main, [], 0.0, clock=lambda: 0.0)
        self.assertNotIn('period', out['patients']['p'])


class Stopped(unittest.TestCase):
    class Clock:
        t = 0.0

        def __call__(self):
            return self.t

    def stopped_world(self, deadline_s=1.3, step=0.4):
        clock = self.Clock()
        base = ts.Scripted(TABLE)

        def run(q, c, pids):
            clock.t += step
            return base.run(q, c, pids)
        w = World.__new__(World)
        w.spec, w.table, w.statuses = spec_of_world(), TABLE, STATUSES
        w.main = ts.answer(STATUSES)
        w.pids = [r['patient_id'] for r in w.main['results']]
        out = sp.parts(run, w.spec['query'], None, w.main, ['@h'], 0.0, clock=clock, deadline_s=deadline_s)
        w.out = out
        w.served = {'results': [dict(r, **({'partial': out['patients'][r['patient_id']]} if r['patient_id'] in out['patients'] else {}))
                                for r in w.main['results']], 'partial_counts': out['counts'], 'partial_steps': out['steps'],
                    'partial_stopped': out['stopped'], 'partial_stopped_level': out['stopped_level']}
        return w

    def test_a_stopped_patient_is_checked_on_what_a_stop_cannot_excuse(self):
        # probe P4: a stopped patient served k = 2, class nothing, every step absent: the stop excuses none of it
        w = self.stopped_world()
        stats = m.Counter()
        self.assertEqual(w.check(stats=stats)[0], [])
        self.assertGreater(stats['stopped_patients'], 0)          # a vacuous pass is visible in the count
        self.assertEqual(stats['stopped_requests'], 1)
        stopped = next(r for r in w.served['results'] if r.get('partial', {}).get('stopped'))['patient_id']
        served = w.mutated(stopped, k=2, steps={'A': 'absent', 'B': 'absent', 'C': 'absent'}, **{'class': 'nothing'})
        fails = {c for c, _, _ in w.check(served)[0]}
        self.assertTrue(fails, fails)
        self.assertTrue(fails & {"a stopped patient's k exceeds the evaluator's", "a stopped patient is served nothing"})
        served = w.mutated(stopped, complete=True)
        self.assertIn('a stopped patient is complete', {c for c, _, _ in w.check(served)[0]})
        served = w.mutated(stopped, largest={'steps': ['A', 'B', 'C'], 'certainty': 'exact', 'binding': {}}, k=3, **{'class': 'part'})
        self.assertTrue({c for c, _, _ in w.check(served)[0]} & {"a stopped patient's k exceeds the evaluator's",
                                                                  "a stopped patient's largest is not a found set"})

    def test_a_stopped_patient_may_leave_steps_not_asked_and_nothing_else(self):
        w = self.stopped_world()
        patient = next(r for r in w.served['results'] if r.get('partial', {}).get('stopped'))
        self.assertIn('not_asked', patient['partial']['steps'].values())
        self.assertEqual(w.check()[0], [])
        steps = dict(patient['partial']['steps'])
        x = next(k for k, v in steps.items() if v != 'not_asked')
        steps[x] = 'absent' if steps[x] == 'found' else 'found'
        served = w.mutated(patient['patient_id'], steps=steps)
        self.assertIn("a stopped patient's decided step differs", {c for c, _, _ in w.check(served)[0]})

    def test_a_stopped_lattice_is_never_complete_and_the_check_passes_it(self):
        class Clock:
            t = 0.0

            def __call__(self):
                return self.t
        clock = Clock()
        base = ts.Scripted(TABLE)

        def run(q, c, pids):
            clock.t += 0.4
            return base.run(q, c, pids)
        w = World.__new__(World)
        w.spec, w.table, w.statuses = spec_of_world(), TABLE, STATUSES
        w.main = ts.answer(STATUSES)
        w.pids = [r['patient_id'] for r in w.main['results']]
        out = sp.parts(run, w.spec['query'], None, w.main, ['@h'], 0.0, clock=clock, deadline_s=1.3)
        self.assertEqual(out['stopped'], 'DEADLINE')
        w.served = {'results': [dict(r, **({'partial': out['patients'][r['patient_id']]} if r['patient_id'] in out['patients'] else {}))
                                for r in w.main['results']], 'partial_counts': out['counts'], 'partial_steps': out['steps'],
                    'partial_stopped': out['stopped']}
        self.assertEqual(w.check()[0], [])
        served = copy.deepcopy(w.served)
        next(r for r in served['results'] if 'partial' in r)['partial']['complete'] = True
        self.assertTrue({c for c, _, _ in w.check(served)[0]} & {'a stopped lattice is never complete', 'a stopped patient is complete'})


class StepCounts(unittest.TestCase):
    def setUp(self):
        self.statuses = {'e': 'exact', 'p': 'none', 'r': 'relaxed', 'u': 'unresolved', 'x': 'excluded'}
        self.table = {'p': {S('A'): ts.FOUND}, 'r': {S('A'): ts.FOUND, S('B'): ts.FOUND},
                      'u': {S('A'): ts.UNDECIDED}, 'e': {S('A'): ts.FOUND, S('B'): ts.FOUND, S('C'): ts.FOUND}}
        self.w = World(self.table, self.statuses)

    def run_check(self, served=None):
        return m.check_step_counts(self.w.spec, self.w.main, served or self.w.served, self.w.ask)

    def test_the_served_counts_pass(self):
        fails, steps, allowed, per = self.run_check()
        self.assertEqual((fails, steps, allowed), ([], 3, 0))
        self.assertEqual(self.w.served['step_counts'], {'A': 3, 'B': 2, 'C': 1})

    def test_a_wrong_count_a_wrong_undecided_count_or_a_wrong_flag_fails(self):
        for key, change in (('step_counts', {'A': 2, 'B': 2, 'C': 1}), ('step_counts_undecided', {'A': 0, 'B': 0, 'C': 0}),
                            ('step_counts_complete', True)):
            served = copy.deepcopy(self.w.served)
            served[key] = change if not isinstance(change, dict) else {**served[key], **change}
            self.assertIn(key, {c for c, _, _ in self.run_check(served)[0]})

    def test_a_count_without_the_full_found_patients_fails(self):
        # the planted `drop_full_found`: level one only
        served = copy.deepcopy(self.w.served)
        served['step_counts'] = {x: v - 1 for x, v in served['step_counts'].items()}
        self.assertIn('step_counts', {c for c, _, _ in self.run_check(served)[0]})

    def test_the_coupled_case_is_the_only_difference_tolerated(self):
        table = {**self.table, 'e': {S('A'): ts.UNDECIDED, S('B'): ts.FOUND, S('C'): ts.FOUND}}
        w = World(table, self.statuses)
        fails, _, allowed, per = m.check_step_counts(w.spec, w.main, w.served, w.ask)
        self.assertEqual((fails, allowed, per['A']['coupled']), ([], 1, 1))
        # an absent single of a full-found patient is never tolerated
        bad = World({**self.table, 'e': {S('A'): ts.NONE, S('B'): ts.FOUND, S('C'): ts.FOUND}}, self.statuses)
        fails, _, _, _ = m.check_step_counts(bad.spec, bad.main, bad.served, bad.ask)
        self.assertIn('a full-found patient whose single is absent or not comparable', {c for c, _, _ in fails})


class Unchanged(unittest.TestCase):
    def setUp(self):
        self.w = World(TABLE, STATUSES)
        self.plain = {'results': [{k: v for k, v in r.items()} for r in self.w.main['results']], 'counts': {'none': 6}, 'context_id': 'c',
                      'index': {'windows': {}}, 'elapsed_ms': 3}
        self.flagged = {**copy.deepcopy(self.plain), 'elapsed_ms': 9, **{k: self.w.served[k] for k in ('partial_counts', 'partial_steps')},
                        'partial_rule': 'x', 'partial_requests': 5, 'partial_ms': 4}
        self.flagged['results'] = self.w.served['results']

    def test_equal_answers_pass(self):
        self.assertEqual(m.check_unchanged(self.w.spec, self.plain, self.flagged), [])
        self.assertEqual(m.check_unchanged(self.w.spec, self.plain, self.flagged, m.result_sha256(self.plain)), [])

    def test_each_difference_is_caught(self):
        fails = lambda flagged, sha=None: {c for c, _ in m.check_unchanged(self.w.spec, self.plain, flagged, sha)}  # noqa: E731
        moved = copy.deepcopy(self.flagged)
        moved['results'][0]['status'] = 'relaxed'
        self.assertIn('the answer with the flag, minus the partial, differs from the answer without it', fails(moved))
        moved = copy.deepcopy(self.flagged)
        moved['context_id'] = 'd'
        self.assertTrue(fails(moved))
        moved = copy.deepcopy(self.flagged)
        moved['extra'] = 1
        self.assertIn('a field other than the result digest differs with the flag', fails(moved))
        self.assertIn("the answer differs from the merge base's", fails(self.flagged, 'not the digest'))

    def test_misplaced_and_missing_partials_and_the_counts(self):
        fails = lambda flagged: {c for c, _ in m.check_unchanged(self.w.spec, self.plain, flagged)}  # noqa: E731
        misplaced = copy.deepcopy(self.flagged)
        next(r for r in misplaced['results'] if r['status'] == 'exact')['partial'] = {}
        self.assertIn('partial on a result that is not an examined one', fails(misplaced))
        missing = copy.deepcopy(self.flagged)
        next(r for r in missing['results'] if 'partial' in r).pop('partial')
        self.assertIn('an examined result without a partial', fails(missing))
        counts = copy.deepcopy(self.flagged)
        counts['partial_counts']['part'] += 1
        self.assertIn('partial_counts does not sum to the examined results', fails(counts))

    def test_the_digest_ignores_time_and_the_partial_only(self):
        a = m.result_sha256(self.plain)
        self.assertEqual(a, m.result_sha256({**self.plain, 'elapsed_ms': 99}))
        self.assertNotEqual(a, m.result_sha256({**self.plain, 'counts': {'none': 5}}))
        self.assertEqual(m.result_sha256(m.strip_partial(self.flagged)), a)


class Census(unittest.TestCase):
    def test_the_split_counts_the_served_classes_by_group_and_setting(self):
        w = World(TABLE, STATUSES)

        class Fake:
            class module:
                class RequestError(Exception):
                    pass
            RequestError = module.RequestError

            def match(self, spec):
                return {**w.served, 'partial_ms': 1} if spec.get('partial') else w.main

        case = {'name': 'sweep: a', 'query': w.spec['query'], 'conditions': None, 'windows': {}, 'index': w.spec['index']}
        out = m.census_of([('page', m.Served(None, None, Fake()), [case, {**case, 'name': 'tree | coded only', 'conditions': {'exclude_kinds': ['mention']}}])])
        self.assertEqual(out['totals']['stated'], {'part': 4, 'nothing': 0, 'nothing_not_comparable': 1, 'undecided': 1})
        self.assertEqual(out['split']['sweep | stated'], out['totals']['stated'])
        self.assertEqual(out['totals']['coded only'], out['totals']['stated'])
        self.assertEqual(out['answered_with_an_examined_patient'], 2)


class Lattices(unittest.TestCase):
    def test_the_coupled_case_separates_carry_from_found_only(self):
        w = World(TABLE, STATUSES)
        differ = {p: v for p, v in m.lattices_differ(w.spec, w.main, w.ask).items() if v[0] != v[1]}
        self.assertIn('w', differ)         # A is undecided, A+B is found: the found-only lattice never tries it
        self.assertEqual((differ['w'][0][0], differ['w'][1][0]), (2, 2))
        self.assertEqual((differ['w'][0][1], differ['w'][1][1]), (True, False))   # same k; the found-only lattice leaves complete open
        self.assertNotIn('p', differ)

    def test_without_an_undecided_single_the_lattices_agree(self):
        w = World({'p': TABLE['p']}, {'p': 'none'})
        self.assertEqual({p: v for p, v in m.lattices_differ(w.spec, w.main, w.ask).items() if v[0] != v[1]}, {})


class StepCountsStops(unittest.TestCase):
    """Rule 15's completeness follows "the lattice stopped at level 1" (checkpoint-1 review, required fix 2)."""

    def setUp(self):
        self.statuses = {'e': 'exact', 'p': 'none'}
        self.table = {'p': {S('A'): ts.FOUND}, 'e': {S('A'): ts.FOUND, S('B'): ts.FOUND, S('C'): ts.FOUND}}
        self.w = World(self.table, self.statuses)

    def test_a_stop_above_level_one_does_not_make_the_counts_incomplete(self):
        served = copy.deepcopy(self.w.served)
        served['partial_stopped'], served['partial_stopped_level'] = 'DEADLINE', 2      # probe P5: level 1 completed
        stats = m.Counter()
        fails, steps, _, _ = m.check_step_counts(self.w.spec, self.w.main, served, self.w.ask, stats)
        self.assertEqual((fails, steps, stats['stopped_at_level_1']), ([], 3, 0))
        served['step_counts_complete'] = False            # a served false with nothing undecided is the failure now
        self.assertIn('step_counts_complete', {c for c, _, _ in m.check_step_counts(self.w.spec, self.w.main, served, self.w.ask)[0]})

    def test_a_stop_at_level_one_is_counted_and_not_compared(self):
        for level in (0, 1):
            served = copy.deepcopy(self.w.served)
            served.update(partial_stopped='DEADLINE', partial_stopped_level=level, step_counts={'A': 0, 'B': 0, 'C': 0})
            stats = m.Counter()
            self.assertEqual(m.check_step_counts(self.w.spec, self.w.main, served, self.w.ask, stats), ([], 0, 0, {}))
            self.assertEqual(stats['stopped_at_level_1'], 1)

    def test_the_served_lattice_reports_where_it_stopped(self):
        out = Stopped().stopped_world().out
        self.assertEqual(out['stopped_level'], 1)          # no fixed-only request fits; the first single is the first not asked

    def test_the_anchor_counts_are_checked_as_reported(self):
        w = World({'p': {S(): ts.FOUND}, 'q': {S(): ts.NONE}}, {'e': 'exact', 'p': 'none', 'q': 'none'}, anchor=True)
        stats = m.Counter()
        m.check_step_counts(w.spec, w.main, w.served, w.ask, stats)
        self.assertEqual((stats['anchor_counts_checked'], stats['anchor_counts_differences']), (1, 0))
        served = copy.deepcopy(w.served)
        served['anchor_counts'] = {'X': 99}
        stats = m.Counter()
        m.check_step_counts(w.spec, w.main, served, w.ask, stats)
        self.assertEqual(stats['anchor_counts_differences'], 1)


class Refusals(unittest.TestCase):
    """A refusal of only the flagged request is a failure in every command (review, required fix 3)."""

    def setUp(self):
        import store_trajectory
        self.module = store_trajectory
        self.w = World(TABLE, STATUSES)
        outer = self

        class Store:
            def __init__(self, plain, flagged):
                self.plain, self.flagged = plain, flagged

            def match(self, spec):
                refusal = self.flagged if spec.get('partial') else self.plain
                if refusal:
                    raise outer.module.StoreRefused(refusal)
                return outer.w.served if spec.get('partial') else outer.w.main
        self.Store = Store
        self.case = {'name': 'tree | stated', 'query': self.w.spec['query'], 'conditions': None, 'windows': {}, 'index': self.w.spec['index']}

    def served(self, plain=None, flagged=None):
        return m.Served(None, None, self.Store(plain, flagged))

    def test_pair(self):
        self.assertEqual(self.served().pair(self.w.spec)[2:], (None, None))
        self.assertEqual(self.served('A_CODE', 'A_CODE').pair(self.w.spec)[2:], (None, 'A_CODE'))        # equal by code
        self.assertEqual(self.served('A_CODE', 'B_CODE').pair(self.w.spec)[2][0], 'the refusal codes differ with the flag')
        self.assertEqual(self.served(None, 'PARTIAL_X').pair(self.w.spec)[2], ('refused only with the flag', 'PARTIAL_X'))
        self.assertEqual(self.served('X', None).pair(self.w.spec)[2][0], 'refused only without the flag')

    def test_every_command_fails_on_a_refusal_of_only_the_flagged_request(self):
        for name, run in (('census', lambda c: m.census_of(c)), ('structure', m.structure_of), ('step_counts', m.step_counts_of),
                          ('unchanged', m.unchanged_of)):
            with self.subTest(name):
                refused_alone = [('page', self.served(None, 'PARTIAL_INVALID_CONDITIONS'), [self.case])]
                report = run(refused_alone)
                self.assertEqual(report['failure_total'], 1, report)
                self.assertEqual(report['refused'], {})
                both = [('page', self.served('INVALID_FACTOR', 'INVALID_FACTOR'), [self.case])]
                report = run(both)
                self.assertEqual((report['failure_total'], report['refused']), (0, {'INVALID_FACTOR': 1}))

    def test_a_partial_refusal_has_a_code_of_its_own(self):
        import store_trajectory
        self.assertTrue(store_trajectory.PARTIAL_KEYS)
        # the served wrapper's code is PARTIAL_ plus the sub-request's (demos/mockups/test_store_trajectory.py runs it for real)


class R1AndClosure(unittest.TestCase):
    def test_a_difference_the_served_patient_set_explains_is_reported_as_r1_not_a_failure(self):
        w = World(TABLE, STATUSES)

        def disagreeing(keep):        # over all patients the evaluator's sub-request says p's single A is absent
            out = w.ask(keep)
            if keep == S('C'):
                out = {**out, 'q': {'patient_id': 'q', 'status': 'exact', 'binding': {}}}
            return out
        stats = m.Counter()
        fails, _ = m.check_structure(w.spec, w.main, w.served, disagreeing, stats=stats)
        self.assertTrue(fails)                                   # without the recheck it is a rule-4 failure
        stats = m.Counter()
        fails, _ = m.check_structure(w.spec, w.main, w.served, disagreeing, stats=stats, recheck=lambda keep, pids: w.ask(keep))
        self.assertEqual(fails, [])
        self.assertGreaterEqual(stats['r1_patient_set_differences'], 1)

    def test_a_difference_the_recheck_does_not_explain_stays_a_failure(self):
        w = World(TABLE, STATUSES)
        served = w.mutated('p', k=1)
        stats = m.Counter()
        fails, _ = m.check_structure(w.spec, w.main, served, w.ask, stats=stats, recheck=lambda keep, pids: w.ask(keep))
        self.assertIn('k', {c for c, _, _ in fails})
        self.assertEqual(stats['r1_patient_set_differences'], 0)

    def test_downward_closure(self):
        # a set found while a subset is absent: the evaluator's own raw reading is inconsistent
        w = World({'p': {S('A'): ts.NONE, S('B'): ts.FOUND, S('A', 'B'): ts.FOUND}}, {'p': 'none'})
        self.assertIn('downward closure', {c for c, _, _ in w.check()[0]})
        w = World({'p': {S('A'): ts.FOUND, S('B'): ts.FOUND, S(): ts.NONE}}, {'p': 'none'})
        self.assertIn('downward closure', {c for c, _, _ in w.check()[0]})       # found while the period is absent
        w = World(TABLE, STATUSES)
        self.assertNotIn('downward closure', {c for c, _, _ in w.check()[0]})
        self.assertIn('downward closure', {c for c, _, _ in w.check(w.mutated('v', period='absent', k=1, **{'class': 'part'}))[0]})


class Floor(unittest.TestCase):
    def test_the_fixture_with_no_coupled_full_match_fails(self):
        request = {'vacuous': False, 'structure_failures': 0, 'step_count_failures': 0, 'coupled_full_matches': 0}
        report = m.finish_coupled({'requests': {'two-step': request}})
        self.assertFalse(report['coupled_floor_met'])
        self.assertEqual(m.exit_code(report), 1)
        report = m.finish_coupled({'requests': {'two-step': {**request, 'coupled_full_matches': 4}}})
        self.assertEqual((report['coupled_floor_met'], m.exit_code(report)), (True, 0))


class Exit(unittest.TestCase):
    def test_a_failure_or_a_vacuous_fixture_is_a_non_zero_exit(self):
        self.assertEqual(m.exit_code({'failure_total': 0, 'vacuous': False}), 0)
        self.assertEqual(m.exit_code({'failure_total': 1}), 1)
        self.assertEqual(m.exit_code({'failure_total': 0, 'vacuous': True}), 1)


@unittest.skipUnless(NODE and COHORT.is_file(), 'NODE and the generated cohort are needed')
class Coupled(unittest.TestCase):
    """The 432-patient fixture of nine D54 pool cohorts: built here (a few seconds), asserted as the plan states."""

    def test_the_fixture_is_not_vacuous_and_the_counts_are_the_plan_s(self):
        import tempfile
        with tempfile.TemporaryDirectory(prefix='d61-fixture-') as tmp:
            snapshot, patients = m.build_fixture(Path(tmp) / 'store')
            self.assertEqual(patients, 432)
            specs = m.coupled_requests(snapshot, NODE, tmp)
            served = m.Served(None, None, m.served_over(snapshot))
            try:
                report = {label: m.coupled_check(spec, served) for label, spec in specs.items()}
            finally:
                served.close()
        self.assertEqual({k: v['lattice_differences'] for k, v in report.items()}, {'two-step': 4, 'three-step': 5})
        self.assertEqual({k: v['structure_failures'] + v['step_count_failures'] for k, v in report.items()}, {'two-step': 0, 'three-step': 0})
        for v in report.values():
            self.assertEqual((v['step_counts']['A'], v['per_step']['A']['direct'], v['coupled_full_matches']), (149, 145, 4))
            self.assertFalse(v['vacuous'])


class Served(unittest.TestCase):
    """The page cohort, through the served path: a few requests, each check passing on the served partial and failing on a
    tampered one."""

    @classmethod
    def setUpClass(cls):
        if not NODE or not COHORT.is_file():
            raise unittest.SkipTest('the generated page cohort and NODE are needed')
        import tempfile
        cls.tmp = tempfile.TemporaryDirectory(prefix='d61-test-')
        cls.cohorts = m.Cohorts(['page'], NODE, 'templates', cls.tmp.name)
        cls.name, cls.served, cls.cases = cls.cohorts.items[0]

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, 'cohorts'):
            cls.cohorts.close()
            cls.tmp.cleanup()

    def graph(self, setting='stated'):
        return next(c for c in self.cases if c['name'].startswith('graph') and m.setting_of(c) == setting and 'without' not in c['name'])

    def test_the_served_partial_agrees_with_the_evaluator_and_nothing_else_moves(self):
        for case in (self.graph('stated'), self.graph('coded only')):
            spec = m.spec_of(case)
            main, part = self.served.match(spec), self.served.match(spec, partial=True)
            self.assertEqual(m.check_structure(spec, main, part, self.served.asker(spec))[0], [], case['name'])
            self.assertEqual(m.check_step_counts(spec, main, part, self.served.asker(spec))[0], [], case['name'])
            self.assertEqual(m.check_unchanged(spec, main, part), [], case['name'])
            self.assertEqual(part['partial_steps'], ['B', 'C', 'E', 'D'])
            self.assertEqual(part['partial_anchor'], ['A'])
            self.assertGreater(part['partial_counts']['part'], 0)

    def test_a_tampered_served_partial_is_caught(self):
        spec = m.spec_of(self.graph('stated'))
        main, part = self.served.match(spec), self.served.match(spec, partial=True)
        ask = self.served.asker(spec)
        hit = next(r for r in part['results'] if r.get('partial', {}).get('class') == 'part')
        for field, value in (('k', hit['partial']['k'] + 1), ('complete', not hit['partial']['complete']), ('class', 'nothing'),
                             ('largest', None)):
            tampered = copy.deepcopy(part)
            next(r for r in tampered['results'] if r['patient_id'] == hit['patient_id'])['partial'][field] = value
            self.assertTrue(m.check_structure(spec, main, tampered, ask)[0], field)

    def test_w4_the_captured_context_belongs_to_the_requests_main_match(self):
        # W4 (plan 2.7): the context `pair` captures for the plain answer is the main match's, of the index-simplified query
        import index_simplify
        from patterns import execution_store as es
        simplified, real = [], index_simplify.simplify

        def recording(*args, **kwargs):
            out = real(*args, **kwargs)
            simplified.append(out)
            return out
        for case in (self.graph('stated'), self.graph('coded only')):
            simplified.clear()
            spec = m.spec_of(case)
            with patch.object(index_simplify, 'simplify', recording):
                plain, flagged, failure, _ = self.served.pair(spec)
            seen = self.served.plain_seen
            self.assertIsNone(failure)
            self.assertGreater(len(simplified), 2, 'the flagged answer asked sub-requests after the plain one')
            self.assertIs(seen['query'], simplified[0]['query'])
            self.assertEqual(seen['context']['query_digest'], es._digest(simplified[0]['query']), case['name'])
            self.assertEqual(seen['context']['snapshot_id'], plain['snapshot_id'])
            self.assertEqual(es._digest(seen['context']), plain['context_id'])
            self.assertEqual(seen['identity'], m.builder_free_identity(self.served.store._store.manifest))
            self.assertEqual(m.check_unchanged(spec, plain, flagged, m.captured_sha256(plain, seen), seen), [])

    def test_the_flag_is_a_boolean(self):
        import store_trajectory
        spec = m.spec_of(self.graph('stated'))
        with self.assertRaises(store_trajectory.RequestError):
            self.served.store.match({**spec, 'partial': 1})


def have_duckdb():
    try:
        import duckdb  # noqa: F401
        return True
    except ImportError:
        return False


class Rest(unittest.TestCase):
    """The commands that follow checkpoint 1: worlds, defects, latency, budget, scope, regeneration and the ruled job."""

    def test_the_planted_defects_and_their_catchers_are_the_code_under_tests(self):
        self.assertEqual(set(m.CATCHERS), set(sp.DEFECTS))
        self.assertEqual(set(m.CATCHERS.values()), {'worlds', 'structure', 'step_counts', 'coupled'})

    @unittest.skipUnless(have_duckdb(), 'DuckDB is not available (the worlds harness builds stores)')
    def test_the_worlds_check_passes_the_code_and_catches_planted_defects(self):
        clean = m.worlds_of(240, 'd61-test')
        self.assertEqual(clean['failing_cases'], 0, clean['examples'])
        self.assertGreater(clean['claims']['found single'], 0)
        self.assertTrue(any('index period' in f for f in clean['features_not_covered']))
        self.assertGreater(clean['features']['a value condition'], 0)
        self.assertGreater(clean['features']['a derived user step'], 0)
        self.assertGreater(clean['features']['during'], 0)
        self.assertGreater(clean['claims']['holds verdict'], 0)
        # the harness drawing the plan names catches these on a small run; the others are shown by `defects`
        for defect in ('drop_scope', 'drop_anchor_step', 'drop_hidden_step', 'coded_dropped', 'drop_value_condition'):
            caught = m.worlds_of(900, 'd61-test', defect=defect)
            self.assertGreater(caught['failing_cases'], 0, defect)

    @unittest.skipUnless(have_duckdb(), 'DuckDB is not available (the worlds harness builds stores)')
    def test_the_worlds_report_is_vacuous_below_its_floors(self):
        report = m.worlds_of(30, 'd61-test')
        self.assertTrue(report['vacuous'])
        self.assertEqual(m.exit_code(report), 1)

    def test_a_ruled_label_is_refused_without_the_flag(self):
        with self.assertRaises(SystemExit):
            m.check_label(m.WORLDS_SEED)
        self.assertEqual(m.check_label(m.WORLDS_SEED, ruled=True), m.WORLDS_SEED)

    def test_a_check_claims_failure_names_the_claim(self):
        class Q:
            def __init__(self, possible, exact=False):
                self._p, self._e = possible, exact

            def possible(self):
                return self._p

            def exact(self):
                return self._e
        ask = lambda keep: Q(False)
        wrong, seen = m.check_claims({'steps': {'A': 'found'}, 'class': 'part', 'k': 0, 'complete': False}, ['A'], ask)
        self.assertEqual(len(wrong), 1)
        wrong, _ = m.check_claims({'steps': {'A': 'absent'}, 'class': 'nothing', 'k': 0, 'complete': True}, ['A'], lambda keep: Q(True))
        self.assertTrue(wrong)
        wrong, seen = m.check_claims({'steps': {'A': 'absent'}, 'class': 'nothing', 'k': 0, 'complete': True}, ['A'], ask)
        self.assertEqual((wrong, seen['absent single'], seen['complete k+1 set']), ([], 1, 1))

    def test_a_claim_counts_toward_a_feature_only_when_its_own_set_carries_it(self):
        query = {'steps': [{'id': 'A'}, {'id': 'B'}, {'id': 'C'}, {'id': 'P'}],
                 'relations': [{'id': 'r1', 'kind': 'during', 'from': 'A', 'to': 'B'}, {'id': 'r2', 'kind': 'before', 'from': 'P', 'to': 'C'}]}
        conditions = {'steps': {'A': {'unit': 'x'}, 'B': {'count': 2}}}
        f = lambda keep, applied=(): m.claim_features(keep, query, conditions, ['P'], [], False, applied)
        self.assertIn('a value condition', f(('A',)))
        self.assertNotIn('a value condition', f(('B', 'C')))
        self.assertNotIn('a derived user step', f(('A', 'C')))
        self.assertIn('a derived user step', f(('B',)))
        self.assertIn('during', f(('A', 'B')))
        self.assertNotIn('during', f(('A', 'C')))
        self.assertIn('a relation between an anchor-identical step and a counted step', f(('C',)))
        self.assertNotIn('a relation between an anchor-identical step and a counted step', f(('A', 'B')))
        self.assertNotIn('k >= 3', f(('A', 'B')))
        self.assertIn('k >= 3', f(('A', 'B', 'C')))
        self.assertNotIn('c2 or c3 inside a sub-request', f(('A',)))
        self.assertIn('c2 or c3 inside a sub-request', f(('A',), {'c2'}))

    def test_check_claims_lists_each_decided_claims_own_set(self):
        class Q:
            def possible(self):
                return False

            def exact(self):
                return False
        claims = []
        m.check_claims({'steps': {'A': 'absent', 'B': 'undecided'}, 'class': 'nothing', 'k': 0, 'complete': True}, ['A', 'B'],
                       lambda keep: Q(), (), claims)
        self.assertEqual(claims, [('A',), ('A',), ('B',)])

    def test_the_arms_extension_adds_seeds_in_order_while_a_stated_template_is_short(self):
        per = {7701: {'sequence': 20, 'tree': 40, 'graph': 40}, 7702: {'sequence': 5, 'tree': 0, 'graph': 0},
               7731: {'sequence': 4, 'tree': 0, 'graph': 0}, 7732: {'sequence': 8, 'tree': 0, 'graph': 0},
               7733: {'sequence': 50, 'tree': 0, 'graph': 0}}
        asked = []

        def counts(seed):
            asked.append(seed)
            return m.Counter(per[seed])
        used, extended, pooled = m.pool_seeds([7701, 7702], [7731, 7732, 7733], counts)
        self.assertEqual((used, extended, asked), ([7701, 7702, 7731, 7732], [7731, 7732], [7701, 7702, 7731, 7732]))
        self.assertEqual(pooled, {'sequence': 37, 'tree': 40, 'graph': 40})       # 37 is still short: 7733 is next
        used, extended, _ = m.pool_seeds([7701, 7702], [7731, 7732, 7733], counts, minimum=26)
        self.assertEqual((used, extended), ([7701, 7702, 7731], [7731]))
        used, extended, _ = m.pool_seeds([7701], [7731], counts, minimum=10)      # nothing short: the extension is unused
        self.assertEqual((used, extended), ([7701], []))

    def test_budget_differences_split_toward_undecided_from_the_rest(self):
        small = {'results': [{'patient_id': 'a', 'partial': {'class': 'undecided', 'steps': {'A': 'undecided'}}},
                             {'patient_id': 'b', 'partial': {'class': 'part', 'steps': {'A': 'found'}}},
                             {'patient_id': 'c', 'partial': {'class': 'part', 'steps': {'A': 'found'}}}]}
        large = {'results': [{'patient_id': 'a', 'partial': {'class': 'part', 'steps': {'A': 'found'}}},
                             {'patient_id': 'b', 'partial': {'class': 'nothing', 'steps': {'A': 'absent'}}},
                             {'patient_id': 'c', 'partial': {'class': 'part', 'steps': {'A': 'found'}}}]}
        self.assertEqual(m.budget_differences(small, large), {'a': 'toward undecided', 'b': 'other'})

    def test_scope_names_an_untouched_file_and_a_stray_one(self):
        ok = m.scope_of(['tools/d61_measure.py', 'verification/d61-census-report.json', 'verification/e3d-arms-report.json'])
        self.assertEqual(ok['failure_total'], 0)
        bad = m.scope_of(['patterns/execution_store.py', 'tools/unrelated.py', 'demos/mockups/shared/core.js'])
        self.assertEqual(bad['untouched_changed'], ['patterns/execution_store.py', 'demos/mockups/shared/core.js'])
        self.assertEqual(bad['not_allowed'], ['tools/unrelated.py'])
        self.assertEqual(bad['failure_total'], 3)

    def test_regeneration_equal_ignores_timings_and_digests_and_names_the_rest(self):
        old = {'a': 1, 'seconds': 3, 'artifacts': {'x': 'y'}, 'result_sha256': 'p', 'b': {'c': [1, 2]}}
        new = {'a': 1, 'seconds': 9, 'artifacts': {'x': 'z'}, 'result_sha256': 'q', 'b': {'c': [1, 2]}}
        self.assertEqual(m.regeneration_equal(old, new), (True, []))
        self.assertEqual(m.regeneration_equal(old, {**new, 'b': {'c': [1, 3]}}), (False, ['/b/c/1']))

    def test_only_the_named_volatile_paths_are_ignored(self):
        old = {'base': 'a', 'elapsed_s': 1, 'view_cost': {'x': {'median_ms_all_patients': 5, 'n': 2}}, 'n': 1}
        new = {'base': 'b', 'elapsed_s': 9, 'view_cost': {'x': {'median_ms_all_patients': 8, 'n': 2}}, 'n': 1}
        self.assertEqual(m.regeneration_equal(old, new, 'd47-page-census'), (True, []))
        self.assertEqual(m.regeneration_equal(old, new, 'd52d-anchor-census')[1], ['/elapsed_s', '/view_cost/x/median_ms_all_patients'])
        self.assertEqual(m.regeneration_equal(old, {**new, 'view_cost': {'x': {'median_ms_all_patients': 8, 'n': 3}}}, 'd47-page-census'),
                         (False, ['/view_cost/x/n']))
        census = {'ruled': {'rule_3_1_requests_identical': {'base': 'a', 'met': True}}}
        other = {'ruled': {'rule_3_1_requests_identical': {'base': 'b', 'met': True}}}
        self.assertEqual(m.regeneration_equal(census, other, 'e3d-census'), (True, []))
        self.assertEqual(m.regeneration_equal(census, other, 'e1c-arms')[0], False)

    def test_an_e0d_report_needs_its_result_sha256_to_equal_the_committed_one(self):
        old = {'a': 1, 'result_sha256': 'x', 'seconds': 1}
        self.assertEqual(m.regeneration_equal(old, {'a': 1, 'result_sha256': 'x', 'seconds': 2}, 'e0d-arms'), (True, []))
        self.assertEqual(m.regeneration_equal(old, {'a': 1, 'result_sha256': 'y', 'seconds': 2}, 'e0d-arms'), (False, ['/result_sha256']))
        self.assertEqual(m.regeneration_equal(old, {'a': 1, 'result_sha256': 'y'}, 'e3d-arms'), (True, []))     # not an E0d report
        a = {'ruled': {'rule_3_1_requests_identical': {'base': 'p'}}, 'k': 1}
        b = {'ruled': {'rule_3_1_requests_identical': {'base': 'q'}}, 'k': 1}
        self.assertTrue(m.regeneration_equal({**a, 'result_sha256': '1'}, {**b, 'result_sha256': '2'}, 'e0d-census')[0])
        self.assertFalse(m.regeneration_equal({**a, 'result_sha256': '1'}, {**b, 'k': 2, 'result_sha256': '2'}, 'e0d-census')[0])

    def test_every_regenerated_command_writes_its_report_to_the_path_given(self):
        """With the tools stubbed: a stub writes only where `--output` points, like the real tools; a command with no
        `--output {path}` prints to stdout and leaves no report, which `regenerate` records as a miss."""
        from unittest.mock import patch
        import tempfile
        node = '/opt/node-resolved'
        launched = []
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'verification').mkdir()
            committed = {'a': 1, 'result_sha256': 'x', 'seconds': 1}

            def fake_run(cmd, **kwargs):
                if cmd[0] == 'git':
                    return types.SimpleNamespace(returncode=0, stdout=json.dumps(committed), stderr='')
                launched.append(cmd[0])
                if '--output' in cmd:
                    Path(cmd[cmd.index('--output') + 1]).write_text(json.dumps(committed))
                return types.SimpleNamespace(returncode=m.EXPECTED_EXIT.get(next(n for n, v in m.REGENERATED.items()
                                                                                   if str(root / v[2]) in cmd), 0))
            with patch.object(m, 'ROOT', root), patch.object(m.subprocess, 'run', fake_run), \
                    patch.object(m, 'merge_base', return_value=('abc', None)):
                report = m.regenerate(types.SimpleNamespace(node=node, only=None, output=str(root / 'out.json')))
        self.assertEqual({n: v['report_written'] for n, v in report['reports'].items() if not v['report_written']}, {})
        self.assertEqual(report['failure_total'], 0, [n for n, v in report['reports'].items() if not v['met']])
        self.assertIn(node, launched)                                  # node by its resolved path, never by name
        self.assertNotIn('node', launched)

    def test_the_regenerated_set_is_the_plans_27_and_two_are_frozen(self):
        self.assertEqual(len(m.REGENERATED), 27)
        self.assertEqual(len(m.FROZEN), 2)
        self.assertFalse({p for _, _, p in m.REGENERATED.values()} & set(m.FROZEN))

    def test_ruled_and_regenerate_are_not_run_by_accident(self):
        with self.assertRaises(SystemExit):
            m.main(['ruled'])
        with self.assertRaises(SystemExit):
            m.main(['regenerate'])      # needs --output
        for argv in (['worlds', '--label', m.WORLDS_SEED], ['defects', '--label', m.DEFECTS_SEED, '--cohorts', 'page'],
                     ['latency', '--cohorts', '7701']):
            with self.assertRaises(SystemExit) as caught:
                m.main([*argv, '--output', '/tmp/x'])
            self.assertIn('ruled', str(caught.exception), argv)

    def test_ruled_runs_every_rule_and_records_each_in_a_report(self):
        import contextlib
        from unittest.mock import patch
        calls, written = [], {}

        def stub(name, failures=0):
            def command(args):
                calls.append((name, args.cohorts if hasattr(args, 'cohorts') else None, getattr(args, 'snapshot', None), args.base))
                report = {'failure_total': failures}
                if name == 'arms':
                    report['seeds'] = {'used': ['7701', '7731']}
                return report
            return command
        table = {n: stub(n) for n in ('census', 'structure', 'step_counts', 'unchanged', 'coupled', 'worlds', 'defects', 'latency',
                                      'arms', 'budget', 'scope')}
        table['scope'] = stub('scope', failures=2)
        with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'build_fixture', return_value=('/fx', 432)), \
                patch.object(m, 'base_checkout', lambda base: contextlib.nullcontext(Path('/base'))), \
                patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)):
            code = m.ruled(types.SimpleNamespace(node='node'), commands=table)
        self.assertEqual(code, 1)
        names = [c[0] for c in calls]
        for rule in ('census', 'structure', 'step_counts', 'unchanged', 'coupled', 'worlds', 'defects', 'latency', 'arms', 'budget', 'scope'):
            self.assertIn(rule, names)
        self.assertEqual([c for c in calls if c[0] == 'defects'][0][2], '/fx')          # found_only_lattice gets its fixture
        self.assertEqual([c[1] for c in calls if c[0] in ('unchanged', 'step_counts')], ['page', 'page', '7701,7731', '7701,7731'])
        self.assertEqual([c[3] for c in calls if c[0] == 'unchanged'], ['/base', '/base'])
        census = written[str(m.ROOT / m.REPORTS['census'])]
        self.assertEqual(sorted(k for k in census if k.startswith('rule_') or k == 'coupled_fixture'),
                         ['coupled_fixture', 'rule_11_budget', 'rule_13_scope', 'rule_15_step_counts', 'rule_1_unchanged', 'rule_4_structure'])
        self.assertEqual(census['failure_total'], 2)                                          # the nested scope failures count
        arms = written[str(m.ROOT / m.REPORTS['arms'])]
        self.assertIn('rule_1_unchanged_on_ruled_templates', arms)
        self.assertIn('rule_15_step_counts_on_ruled_templates', arms)
        self.assertEqual(sorted(Path(k).name for k in written), sorted(Path(v).name for v in (m.REPORTS[n] for n in
                         ('census', 'arms', 'worlds', 'defects', 'latency'))))

    def test_a_defect_that_was_not_run_counts_as_a_failure(self):
        from unittest.mock import patch
        rows = {'a': {'caught_by': 'x', 'caught': True}, 'b': {'caught_by': 'coupled', 'caught': None}}
        with patch.object(m, 'defects_of', return_value=rows), patch.object(m, 'Cohorts') as cohorts, patch.object(m, 'write'):
            cohorts.return_value.items = []
            report = m.defects(types.SimpleNamespace(label='x', ruled=False, cohorts='page', node=None, set='census', requests=None,
                                                     only=None, snapshot=None, cases=1, output='/dev/null'))
        self.assertEqual((report['not_run'], report['not_caught'], report['failure_total']), (['b'], [], 1))

    def test_the_digest_of_a_partial_answer_ignores_timings_and_sees_a_partial_change(self):
        a = {'results': [{'patient_id': 'p', 'partial': {'k': 1}}, {'patient_id': 'q'}], 'step_counts': {'A': 2}, 'partial_ms': 5,
             'elapsed_ms': 9, 'partial_requests': 7}
        b = {**a, 'partial_ms': 50, 'elapsed_ms': 1, 'partial_requests': 8}
        self.assertEqual(m.partial_digest(a), m.partial_digest(b))
        self.assertNotEqual(m.partial_digest(a), m.partial_digest({**a, 'results': [{'patient_id': 'p', 'partial': {'k': 2}}]}))
        self.assertNotEqual(m.partial_digest(a), m.partial_digest({**a, 'step_counts': {'A': 3}}))

    def test_the_hosted_digests_ask_each_stated_template_at_the_hosted_budget(self):
        asked = []

        class Fake:
            def match(self, spec, partial=False):
                asked.append((spec['query']['search_budget'], partial))
                return {'results': [{'patient_id': 'p', 'partial': {'k': 1}}], 'partial_stopped': None}
        cases = [{'name': f'{n}, stated findings', 'query': {'steps': [], 'search_budget': 40000}} for n in ('sequence', 'tree')]
        cases.append({'name': 'sequence, coded only', 'query': {'steps': []}})
        out = m.hosted_digests([('page', Fake(), cases)])
        self.assertEqual(sorted(out), ['sequence, stated findings', 'tree, stated findings'])
        self.assertEqual(asked, [(1000, True), (1000, True)])
        self.assertEqual(out['tree, stated findings']['stopped'], None)

    def test_the_image_step_compares_the_hosted_partials_with_the_recorded_digests_and_names_a_missing_vmpeak(self):
        text = (m.ROOT / '.github/workflows/mockups-image.yml').read_text()
        block = text.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0]
        import textwrap
        code = textwrap.dedent(block)
        compile(code, 'mockups-image.yml', 'exec')
        self.assertIn("verification/d61-latency-report.json", code)
        self.assertIn("hosted_digests", code)
        self.assertIn("from d61_measure import partial_digest", code)
        self.assertIn("partial_digest(answer) == recorded[name_]['digest']", code)
        self.assertIn("if answer.get('partial_stopped')", code)                        # a stopped hosted answer is not compared
        self.assertIn("D61: VmPeak was not read for the match worker(s)", code)

    def test_percentile(self):
        self.assertEqual(m.percentile([5, 1, 3, 2, 4], 0.5), 3)
        self.assertIsNone(m.percentile([], 0.5))


class D61b(unittest.TestCase):
    """D61b: the deadline at 1.5 s in both copies, the reports' bindings, the comparison with the committed reports, the scope rule and
    the ruled job's second form. The ruled job itself is never run here."""

    def source_constant(self, path, name):
        import re
        found = re.search(rf'^{name} = ([0-9.]+)\b', (ROOT / path).read_text(), re.M)
        self.assertTrue(found, f'{name} in {path}')
        return float(found.group(1))

    def test_the_two_deadlines_are_one_value_1_5(self):
        # the evaluator must not import store_partial, so the module's constant is read from its source text
        self.assertEqual(self.source_constant('patterns/store_partial.py', 'DEADLINE_S'), m.DEADLINE_S)
        self.assertEqual(m.DEADLINE_S, 1.5)
        self.assertEqual(sp.DEADLINE_S, 1.5)
        self.assertEqual(self.source_constant('patterns/store_partial.py', 'PARTIAL_RESERVE_S'), sp.PARTIAL_RESERVE_S)

    def test_the_artifact_set_is_e0ds_without_its_own_tool_plus_d61s_files(self):
        import e0d_measure
        files = set(m.artifact_files())
        self.assertNotIn('tools/e0d_measure.py', files)
        self.assertTrue(set(e0d_measure.ARTIFACTS) - {'tools/e0d_measure.py'} <= files)
        self.assertTrue(set(m.D61_FILES) <= files)
        for f in ('patterns/store_partial.py', 'tools/d61_measure.py', 'tools/d61_arms.py', 'patterns/series_values.py',
                  'patterns/store_conditions_relative.py', 'tools/e1_truth_strip.py', 'tools/benchmark_index_anchor.py',
                  'tools/scaling_build_worker.py', 'patterns/_resources.py', 'patterns/__init__.py', 'demos/mockups/option_sweep.js'):
            self.assertIn(f, files)
        for f in files:
            self.assertTrue((ROOT / f).is_file(), f)
        self.assertEqual(set(m.artifacts()), files)

    @unittest.skipUnless(NODE and COHORT.is_file() and have_duckdb(), 'the generated page cohort, DuckDB and NODE are needed')
    def test_every_repository_module_a_census_worlds_and_arms_run_loads_is_in_the_artifact_set(self):
        """E0d's "holds E0c's" made concrete: a module loaded by a small dev run that the set does not list would leave the report
        reading current after a change to it."""
        code = (
            "import json, os, sys, tempfile\n"
            "from pathlib import Path\n"
            "root = Path(sys.argv[1])\n"
            "sys.path[:0] = [str(root), str(root / 'tools'), str(root / 'demos/mockups')]\n"
            "import d61_measure as m\n"
            "tmp = tempfile.mkdtemp()\n"
            "for argv in (['census', '--cohorts', 'page', '--set', 'templates', '--output', tmp + '/c.json'],\n"
            "             ['worlds', '--cases', '30', '--label', 'd61-dev', '--output', tmp + '/w.json'],\n"
            "             ['arms', '--cohorts', 'page', '--set', 'templates', '--output', tmp + '/a.json']):\n"
            "    m.main(argv)\n"
            "real = os.path.realpath(str(root))\n"
            "print(json.dumps(sorted({os.path.relpath(os.path.realpath(x.__file__), real) for x in list(sys.modules.values())\n"
            "      if getattr(x, '__file__', None) and os.path.realpath(x.__file__).startswith(real + os.sep)})))\n")
        import tempfile
        with tempfile.TemporaryDirectory(prefix='d61-probe-') as tmp:
            script = Path(tmp) / 'probe.py'
            script.write_text(code)
            done = subprocess.run([sys.executable, str(script), str(ROOT)], capture_output=True, text=True, env={**os.environ, 'NODE': NODE},
                                  cwd=tmp, timeout=900)
        self.assertEqual(done.returncode, 0, done.stderr[-2000:])
        loaded = set(json.loads(done.stdout.strip().splitlines()[-1]))
        # `tools/e0d_measure.py` is loaded by computing the set itself (the set is E0d's, minus its tool): not a dependency of a result
        missing = loaded - set(m.artifact_files()) - {'tools/e0d_measure.py'}
        self.assertEqual(sorted(missing), [])

    def test_a_bound_report_carries_artifacts_and_a_digest_that_ignores_what_a_rerun_does_not_reproduce(self):
        report = {'profile': 'x', 'requests': 3, 'partial_ms_median': {'template': 4}, 'rule_13_scope': {'base': 'a'}}
        bound = m.bind(dict(report), 'census')
        self.assertEqual(set(bound['artifacts']), set(m.artifact_files()))
        self.assertEqual(bound['artifacts']['patterns/store_partial.py'],
                         __import__('hashlib').sha256((ROOT / 'patterns/store_partial.py').read_bytes()).hexdigest())
        rerun = m.bind({**report, 'partial_ms_median': {'template': 9}, 'rule_13_scope': {'base': 'b'}}, 'census')
        self.assertEqual(bound['result_sha256'], rerun['result_sha256'])
        self.assertNotEqual(bound['result_sha256'], m.bind({**report, 'requests': 4}, 'census')['result_sha256'])
        self.assertEqual(m.bind({'worlds': 1, 'seconds': 3}, 'worlds')['result_sha256'], m.bind({'worlds': 1, 'seconds': 8}, 'worlds')['result_sha256'])

    def reports(self):
        census = {'cohorts': ['page'], 'requests': 5, 'partial_ms_median': {'t': 3}, 'rule_13_scope': {'base': 'a', 'failure_total': 0},
                  'stopped_requests': {}, 'rule_1_unchanged': {'failures': {}, 'partial_digests_compared': 9,
                                                               'partial_digests_excluded_stopped': []}}
        arms = {'seeds': {'used': ['7701']}, 'rule_1_unchanged_on_ruled_templates': {'failures': {}, 'partial_digests_compared': 4,
                                                                                    'partial_digests_excluded_stopped': []}}
        worlds = {'cases': 12000, 'seconds': 70}
        defects = {'cases': 12000, 'seconds': 80, 'defects': {'a': {'caught': True}}}
        latency = {'requests': 2, 'bars': {'a': True}, 'failure_total': 0, 'stopped_templates': [], 'stopped_partials': {},
                   'hosted_digests': {'templates': {'x': {'digest': 'd', 'stopped': None}}}, 'partial_ms': {'p95': 9}}
        committed = {'census': census, 'arms': arms, 'worlds': worlds, 'defects': defects, 'latency': latency}
        current = {}
        for name, report in copy.deepcopy(committed).items():
            report['partial_ms_median'] = {'t': 99} if name == 'census' else None
            if report['partial_ms_median'] is None:
                del report['partial_ms_median']
            if name == 'census':
                report['rule_13_scope'] = {'base': 'b', 'failure_total': 0, 'changed': 14}
            if 'seconds' in report:
                report['seconds'] = 1
            current[name] = m.bind(report, name)
        return committed, current

    def test_the_comparison_is_equal_but_for_the_named_paths_and_prints_the_keys_it_adds(self):
        committed, current = self.reports()
        current['census']['rule_1_unchanged']['partial_digests_compared'] = 9
        current['census']['added_by_d61b'] = 1
        current['census'] = m.bind(current['census'], 'census')
        out = m.compare_d61(committed, current)
        self.assertEqual(out['failure_total'], 0, out['reports'])
        self.assertEqual(out['reports']['census']['added_keys'], ['/added_by_d61b'])     # artifacts and the digest are excluded by name
        self.assertEqual(out['reports']['census']['differences'], [])
        self.assertEqual(out['excluded']['census']['/rule_13_scope'][:7], 'records')

    def test_the_comparison_fails_on_a_difference_a_missing_report_or_a_missing_binding(self):
        committed, current = self.reports()
        moved = copy.deepcopy(current)
        moved['census']['requests'] = 6
        moved['arms']['seeds']['used'] = ['7701', '7702']
        moved['worlds']['cases'] = 11999
        moved['latency']['hosted_digests']['templates']['x']['digest'] = 'e'
        out = m.compare_d61(committed, {k: m.bind(v, k) for k, v in moved.items()})
        for name in ('census', 'arms', 'worlds', 'latency'):
            self.assertTrue(out['reports'][name]['differences'], name)
        self.assertEqual(out['reports']['defects']['differences'], [])
        self.assertTrue(out['failure_total'] >= 4)
        gone = copy.deepcopy(current)
        del gone['defects']['defects']
        self.assertTrue(m.compare_d61(committed, {k: m.bind(v, k) for k, v in gone.items()})['reports']['defects']['differences'])
        missing = m.compare_d61(committed, {k: v for k, v in current.items() if k != 'worlds'})
        self.assertTrue(missing['reports']['worlds']['problems'])
        unbound = copy.deepcopy(current)
        del unbound['arms']['artifacts']
        self.assertIn('the rerun carries no `artifacts`', m.compare_d61(committed, unbound)['reports']['arms']['problems'])
        forged = copy.deepcopy(current)
        forged['arms']['result_sha256'] = '0' * 64
        self.assertTrue(m.compare_d61(committed, forged)['reports']['arms']['problems'])

    def test_the_comparison_needs_the_per_request_partial_digests_and_the_latency_bars(self):
        committed, current = self.reports()
        none = copy.deepcopy(current)
        none['census']['rule_1_unchanged']['partial_digests_compared'] = 0
        out = m.compare_d61(committed, {k: m.bind(v, k) for k, v in none.items()})
        self.assertTrue(any('no per-request partial digest' in p for p in out['reports']['census']['problems']))
        bad = copy.deepcopy(current)
        bad['latency']['bars']['a'] = False
        bad['latency']['failure_total'] = 1
        out = m.compare_d61(committed, {k: m.bind(v, k) for k, v in bad.items()})
        self.assertTrue(any('latency bars' in p for p in out['reports']['latency']['problems']))
        stop = copy.deepcopy(current)
        stop['census']['stopped_requests'] = {'DEADLINE': 2}
        stop['census']['rule_1_unchanged']['partial_digests_excluded_stopped'] = [['page', 'graph', None, 'DEADLINE']]
        stop['census']['stopped_requests'] = {'DEADLINE': 2}
        out = m.compare_d61(committed, {k: m.bind(v, k) for k, v in stop.items()})
        self.assertEqual(out['stops']['census'], {'DEADLINE': 2})                 # a stop is reported, and attributes a difference
        self.assertEqual(out['stops']['excluded_from_the_partial_digest_comparison']['census'], [['page', 'graph', None, 'DEADLINE']])

    def test_the_partial_digest_against_the_merge_base_is_compared_request_by_request(self):
        w = World(TABLE, STATUSES)
        plain = {'results': [dict(r) for r in w.main['results']], 'counts': {'none': 6}, 'context_id': 'c', 'index': {'windows': {}}, 'elapsed_ms': 3}
        flagged = {**copy.deepcopy(plain), 'elapsed_ms': 9, **{k: w.served[k] for k in ('partial_counts', 'partial_steps', 'step_counts')},
                   'results': w.served['results']}

        class Fake:
            def pair(self, spec):
                return plain, flagged, None, None
        case = {'name': 'graph, stated findings', **w.spec}
        key = 'page|graph, stated findings'
        then = {'sha': m.result_sha256(plain), 'partial': {'digest': m.partial_digest(flagged), 'stopped': None}}
        same = m.unchanged_of([('page', Fake(), [case])], {key: then})
        self.assertEqual((same['failure_total'], same['partial_digests_compared'], same['partial_digests_excluded_stopped']), (0, 1, []))
        moved = m.unchanged_of([('page', Fake(), [case])], {key: {**then, 'partial': {'digest': 'x' * 64, 'stopped': None}}})
        self.assertEqual(moved['failures'], {"the partial differs from the merge base's": 1})
        # D61c (rule 1 (i)): a request is left out only when the merge base stopped; a stop on this side alone is a failure
        stopped_here = type('F', (), {'pair': lambda self, s: (plain, {**flagged, 'partial_stopped': 'DEADLINE'}, None, None)})()
        for before, served, failures, excluded in ((None, stopped_here, {'stopped here, not at the merge base': 1}, 0),
                                                   ('DEADLINE', Fake(), {}, 1), ('DEADLINE', stopped_here, {}, 1)):
            stopped = m.unchanged_of([('page', served, [case])], {key: {**then, 'partial': {'digest': 'x' * 64, 'stopped': before}}})
            self.assertEqual((stopped['failures'], stopped['partial_digests_compared']), (failures, 0), before)
            self.assertEqual(len(stopped['partial_digests_excluded_stopped']), excluded, before)
        before_d61 = m.unchanged_of([('page', Fake(), [case])], {key: {'sha': m.result_sha256(plain)}})      # a merge base with no partial
        self.assertEqual((before_d61['failure_total'], before_d61['partial_digests_compared']), (0, 0))

    def test_the_arms_report_counts_the_stops(self):
        class Served:
            class module:
                class RequestError(Exception):
                    pass

            def match(self, spec, partial=False):
                if spec['query'] == 'refused':
                    raise self.module.RequestError('X')
                return {'partial_stopped': 'DEADLINE' if spec['query'] == 'slow' else None}
        cases = [{'name': 'a', 'query': 'slow'}, {'name': 'b', 'query': 'fast'}, {'name': 'c', 'query': 'refused'}]
        self.assertEqual(m.stops_of([('page', Served(), cases)]), {'requests': 2, 'stopped': {'DEADLINE': 1}, 'stopped_total': 1})

    def test_d61bs_own_scope_names_what_may_change_and_what_may_not(self):
        ok = m.scope_b_of(['patterns/store_partial.py', 'tools/d61_measure.py', 'tools/check_report_provenance.py', 'docs/execution-store.md',
                           'verification/d61-census-report.json', 'verification/d61b-compare-report.json', 'verification/test-count-report.json',
                           '.github/workflows/mockups-image.yml', 'demos/mockups/test_server_access.py', 'demos/mockups/d61b_planted_worker.py'])
        self.assertEqual(ok['failure_total'], 0, ok)
        bad = m.scope_b_of(['demos/mockups/server.py', 'demos/mockups/match_worker.py', 'demos/mockups/store_trajectory.py',
                            'demos/mockups/trajectory/app.js', 'tools/unrelated.py', 'verification/e3d-arms-report.json'])
        self.assertEqual(sorted(bad['untouched_changed']), ['demos/mockups/match_worker.py', 'demos/mockups/server.py',
                                                          'demos/mockups/store_trajectory.py', 'demos/mockups/trajectory/app.js'])
        self.assertEqual(bad['not_allowed'], ['tools/unrelated.py', 'verification/e3d-arms-report.json'])
        self.assertEqual(bad['failure_total'], 6)
        self.assertTrue({'demos/mockups/server.py', 'demos/mockups/match_worker.py', 'demos/mockups/store_trajectory.py',
                         'demos/mockups/trajectory/app.js'} <= set(m.UNTOUCHED_B))
        self.assertFalse(set(m.UNTOUCHED_B) & set(m.ALLOWED_CHANGES_B))

    def test_ruled_b_reruns_the_ruled_job_with_its_own_scope_and_then_compares(self):
        import contextlib
        from unittest.mock import patch
        committed, current = self.reports()
        written, seen = {}, {}

        def fake_ruled(args, commands=None):
            seen['scope'] = commands['scope']
            for name, report in current.items():
                written[str(m.ROOT / m.REPORTS[name])] = report
            return 0
        text = {m.REPORTS[k]: json.dumps(v) for k, v in current.items()}
        with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'committed_reports', return_value=committed), \
                patch.object(m, 'ruled', fake_ruled), patch.object(m, 'changed_paths', return_value=['tools/d61_measure.py']), \
                patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)), \
                patch.object(Path, 'read_text', lambda self, *a, **k: json.dumps(written[str(self)])):
            code = m.ruled_b(types.SimpleNamespace(node='node'))
        self.assertIs(seen['scope'], m.scope_b)                      # D61b's scope stands in for D61's rule 13
        self.assertEqual(code, 0)
        report = written[str(m.ROOT / 'verification/d61b-compare-report.json')]
        self.assertEqual((report['failure_total'], report['base'], report['ruled_exit_code']), (0, 'abc', 0))
        self.assertTrue(report['artifacts'] and report['result_sha256'])
        # a difference makes it exit non-zero, and a stray path in the branch too
        current['census']['requests'] = 99
        with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'committed_reports', return_value=committed), \
                patch.object(m, 'ruled', fake_ruled), patch.object(m, 'changed_paths', return_value=['tools/d61_measure.py']), \
                patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)), \
                patch.object(Path, 'read_text', lambda self, *a, **k: json.dumps(written[str(self)])):
            self.assertEqual(m.ruled_b(types.SimpleNamespace(node='node')), 1)
        current['census']['requests'] = 5
        current['census'] = m.bind(current['census'], 'census')
        with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'committed_reports', return_value=committed), \
                patch.object(m, 'ruled', fake_ruled), patch.object(m, 'changed_paths', return_value=['demos/mockups/server.py']), \
                patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)), \
                patch.object(Path, 'read_text', lambda self, *a, **k: json.dumps(written[str(self)])):
            self.assertEqual(m.ruled_b(types.SimpleNamespace(node='node')), 1)

    def test_the_throttled_image_step_reads_without_masking_and_names_the_revert_trigger(self):
        import textwrap
        text = (m.ROOT / '.github/workflows/mockups-image.yml').read_text()
        step = text.split('- name: Start it throttled', 1)[1].split('- uses: actions/upload-artifact', 1)[0]
        block = step.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0]
        code = textwrap.dedent(block)
        compile(code, 'mockups-image.yml (throttled)', 'exec')
        self.assertIn('--cpus=0.3', step)
        self.assertNotIn('|| true', step)
        self.assertIn('MATCH_TIME_LIMIT', code)
        self.assertIn('REPEATS = 10', code)
        self.assertIn("answer['partial_stopped_level'] < 2", code)           # Graph's singles complete: level absent or at least 2
        self.assertIn("c['name'].startswith('graph')", code)

    def test_ruled_b_is_not_run_by_accident(self):
        with self.assertRaises(SystemExit):
            m.main(['ruled_b'])
        self.assertIn('ruled_b', m.COMMANDS)


class D61c(unittest.TestCase):
    """D61c: rule 1's tightened merge-base exclusion and the hosted-budget clamp (through the merge-base child too), the copy in force,
    `compare_d61c`'s exact counts, rule 5's set check, rule 6's scope, rule 2's replay, bars, equal work and load refusal, and the
    image check's 3a/3b/3c. `ruled_c` and `speed_c` are never run here for real."""

    def test_the_clamp_is_the_hosted_servers(self):
        sys.path.insert(0, str(ROOT / 'demos/mockups'))
        import server
        for query in ({'search_budget': 40000}, {'search_budget': 500}, {'search_budget': 1000}, {}, {'search_budget': '7'}):
            spec = {'query': {'steps': [], 'budget': '1', **query}, 'windows': {}}
            self.assertEqual(m.clamp_budget(spec, 1000), server.hosted_request(spec), query)
        spec = {'query': {'search_budget': 40000}}
        self.assertIs(m.clamp_budget(spec, None), spec)

    def test_unchanged_clamps_every_request_before_both_asks_and_records_the_graph_compared(self):
        w = World(TABLE, STATUSES)
        plain = {'results': [dict(r) for r in w.main['results']], 'counts': {'none': 6}, 'context_id': 'c', 'index': {'windows': {}}, 'elapsed_ms': 3}
        flagged = {**copy.deepcopy(plain), 'elapsed_ms': 9, **{k: w.served[k] for k in ('partial_counts', 'partial_steps', 'step_counts')},
                   'results': w.served['results']}
        seen = []

        class Fake:
            def pair(self, spec):
                seen.append(spec['query']['search_budget'])
                return plain, flagged, None, None
        spec = copy.deepcopy(w.spec)
        spec['query']['search_budget'] = 40000
        cases = [{'name': n, **spec} for n in ('graph | stated findings', 'tree | stated findings')]
        then = {'sha': m.result_sha256(plain), 'partial': {'digest': m.partial_digest(flagged), 'stopped': None}}
        out = m.unchanged_of([('page', Fake(), cases)], {f'page|{c["name"]}': then for c in cases}, budget=1000)
        self.assertEqual(seen, [1000, 1000])
        self.assertEqual((out['failure_total'], out['partial_digests_compared'], out['graph_stated_compared'], out['search_budget_clamp']),
                         (0, 2, ['page'], 1000))
        seen.clear()
        m.unchanged_of([('page', Fake(), cases)], {f'page|{c["name"]}': then for c in cases})
        self.assertEqual(seen, [40000, 40000])

    def test_the_merge_base_child_clamps_the_spec_before_both_of_its_matches_and_imports_the_base(self):
        import tempfile
        stub = ("class RequestError(ValueError):\n    pass\n\n\n"
                "class TrajectoryStore:\n"
                "    def __init__(self, cohort=None, root=None):\n        pass\n\n"
                "    def start(self):\n        return self\n\n"
                "    def status(self):\n        return {'available': True}\n\n"
                "    def match(self, spec):\n"
                "        b = spec['query'].get('search_budget')\n"
                "        out = {'results': [], 'counts': {'budget': b}, 'context_id': 'c'}\n"
                "        if spec.get('partial'):\n"
                "            out.update({'partial_counts': {'budget': b}, 'partial_steps': []})\n"
                "        return out\n\n"
                "    def close(self):\n        pass\n")

        def answer(b, partial=False):
            out = {'results': [], 'counts': {'budget': b}, 'context_id': 'c'}
            if partial:
                out.update({'partial_counts': {'budget': b}, 'partial_steps': []})
            return out
        with tempfile.TemporaryDirectory(prefix='d61c-stub-') as tmp:
            (Path(tmp) / 'demos/mockups').mkdir(parents=True)
            (Path(tmp) / 'demos/mockups/store_trajectory.py').write_text(stub)
            cases = {'page': [{'name': 'graph, stated findings', 'query': {'search_budget': 40000}, 'windows': {}}]}
            for budget, want in ((1000, 1000), (None, 40000)):
                got = m.base_digests(Path(tmp), cases, {'page': '/nowhere.json'}, budget)
                self.assertEqual(got['page|graph, stated findings'], {'sha': m.result_sha256(answer(want)),
                                 'partial': {'digest': m.partial_digest(answer(want, True)), 'stopped': None}}, budget)

    def test_every_store_served_starts_records_its_copy_and_the_fixtures_does_not(self):
        from unittest.mock import patch
        import store_trajectory

        class Fake:
            def __init__(self, cohort=None, root=None):
                pass

            def start(self):
                return self

            def status(self):
                return {'available': True, 'memory_tables': 10}
        before = list(m.MEMORY_TABLES_SEEN)
        with patch.object(store_trajectory, 'TrajectoryStore', Fake):
            m.Served('/c.json', '/r')
        self.assertEqual(m.MEMORY_TABLES_SEEN, before + [10])
        m.Served(None, None, store=object())        # the fixture's store, wrapped unstarted by `served_over`: not counted
        self.assertEqual(m.MEMORY_TABLES_SEEN, before + [10])
        del m.MEMORY_TABLES_SEEN[len(before):]

    def complete(self):
        committed, current = D61b.reports(self)
        rule = lambda n, graphs: {'failures': {}, 'partial_digests_compared': n, 'partial_digests_excluded_stopped': [],  # noqa: E731
                                  'graph_stated_compared': graphs}
        for reports in (committed, current):
            reports['census']['rule_1_unchanged'] = {**rule(934, ['page']), 'search_budget_clamp': None}
            reports['arms']['rule_1_unchanged_on_ruled_templates'] = {**rule(270, ['7701']), 'search_budget_clamp': None}
        current['census']['rule_1_unchanged_hosted_budget'] = {**rule(934, ['page']), 'search_budget_clamp': 1000}
        current = {k: m.bind(v, k) for k, v in current.items()}
        return committed, current

    def test_compare_d61c_passes_a_complete_record(self):
        committed, current = self.complete()
        out = m.compare_d61c(committed, current, [10, 10, 10])
        self.assertEqual(out['failure_total'], 0, (out['rule_1_d61c'], out['memory_tables_seen'], out['reports']))
        self.assertEqual(out['profile'], 'd61c-compare-1.0')
        self.assertEqual({k: v['expected'] for k, v in out['rule_1_d61c'].items()},
                         {'rule_1_unchanged': 934, 'rule_1_unchanged_hosted_budget': 934, 'rule_1_unchanged_on_ruled_templates': 270})
        self.assertEqual(m.D61C_DIGESTS, (('census', 'rule_1_unchanged', 934), ('census', 'rule_1_unchanged_hosted_budget', 934),
                                          ('arms', 'rule_1_unchanged_on_ruled_templates', 270)))

    def test_compare_d61c_fails_a_missing_hosted_budget_pass(self):
        committed, current = self.complete()
        del current['census']['rule_1_unchanged_hosted_budget']
        out = m.compare_d61c(committed, {k: m.bind(v, k) for k, v in current.items()}, [10])
        self.assertTrue(out['failure_total'])
        self.assertTrue(any('missing' in p for p in out['rule_1_d61c']['rule_1_unchanged_hosted_budget']['problems']))

    def test_compare_d61c_fails_wrong_counts_failures_stops_and_an_uncompared_graph(self):
        for key, field, value in (('rule_1_unchanged_hosted_budget', 'partial_digests_compared', 933),
                                  ('rule_1_unchanged_hosted_budget', 'partial_digests_compared', 935),
                                  ('rule_1_unchanged_hosted_budget', 'failures', {'x': 1}),
                                  ('rule_1_unchanged_hosted_budget', 'partial_digests_excluded_stopped', [['page', 'g', 'DEADLINE', None]]),
                                  ('rule_1_unchanged_hosted_budget', 'graph_stated_compared', []),
                                  ('rule_1_unchanged_on_ruled_templates', 'partial_digests_compared', 269),
                                  ('rule_1_unchanged_on_ruled_templates', 'graph_stated_compared', ['7702'])):
            committed, current = self.complete()
            report = 'arms' if 'ruled' in key else 'census'
            current[report][key][field] = value
            out = m.compare_d61c(committed, {k: m.bind(v, k) for k, v in current.items()}, [10])
            self.assertTrue(out['rule_1_d61c'][key]['problems'], (key, field, value))
            self.assertTrue(out['failure_total'], (key, field, value))

    def test_compare_d61c_needs_the_hosted_clamp_on_its_pass_and_none_on_the_other_two(self):
        # code review, F3: the hosted-budget pass is the one clamped to 1,000; the other two are not clamped at all
        self.assertEqual(m.D61C_CLAMPS, {'rule_1_unchanged': None, 'rule_1_unchanged_hosted_budget': 1000,
                                         'rule_1_unchanged_on_ruled_templates': None})
        committed, current = self.complete()
        out = m.compare_d61c(committed, current, [10])
        self.assertEqual({k: (v['search_budget_clamp'], v['expected_clamp']) for k, v in out['rule_1_d61c'].items()},
                         {'rule_1_unchanged': (None, None), 'rule_1_unchanged_hosted_budget': (1000, 1000),
                          'rule_1_unchanged_on_ruled_templates': (None, None)})
        for key, value in (('rule_1_unchanged_hosted_budget', None), ('rule_1_unchanged_hosted_budget', 999),
                           ('rule_1_unchanged_hosted_budget', 1001), ('rule_1_unchanged_hosted_budget', 'missing'),
                           ('rule_1_unchanged', 1000), ('rule_1_unchanged', 'missing'),
                           ('rule_1_unchanged_on_ruled_templates', 1000), ('rule_1_unchanged_on_ruled_templates', 'missing')):
            committed, current = self.complete()
            report = current['arms' if 'ruled' in key else 'census'][key]
            if value == 'missing':
                del report['search_budget_clamp']
            else:
                report['search_budget_clamp'] = value
            out = m.compare_d61c(committed, {k: m.bind(v, k) for k, v in current.items()}, [10])
            self.assertTrue(any('clamp' in x for x in out['rule_1_d61c'][key]['problems']), (key, value))
            self.assertTrue(out['failure_total'], (key, value))

    def test_compare_d61c_needs_the_copy_in_force_on_every_served_store(self):
        committed, current = self.complete()
        for seen in ([10, 0], [], [10, None], [9]):
            out = m.compare_d61c(committed, current, seen)
            self.assertTrue(out['memory_tables_seen']['problems'], seen)
            self.assertEqual(out['failure_total'], 1, seen)

    def gate_text(self, reports=None, files=None, problems=22, counted=85):
        reports = list(reports if reports is not None else m.STALE_BEFORE_C)
        lines = [f'::error::{r}: demos/mockups/store_trajectory.py no longer matches its recorded digest' for r in reports]
        lines += [f'::error::{r}: tools/d61_measure.py no longer matches its recorded digest' for r in reports if 'd61-' in r]
        lines += [f'::error::{r}: {f} no longer matches its recorded digest' for r, f in (files or [])]
        return '\n'.join(lines + [f'report provenance: {counted} reports, 4354 bindings, {problems} stale'])

    def test_rule_5_before_the_regeneration_is_the_17_reports_through_the_two_files(self):
        self.assertEqual(len(m.STALE_BEFORE_C), 17)
        self.assertEqual(self.gate_text().count('::error::'), 22)
        self.assertEqual(m.rule_5_before(self.gate_text())['failure_total'], 0)
        self.assertEqual(m.rule_5_before(self.gate_text(counted=84))['reports_counted'], 84)   # recorded; the floor of 85 holds once
        self.assertEqual(m.rule_5_before(self.gate_text(counted=84))['failure_total'], 0)      # d61c-compare is committed
        for text in (self.gate_text([*m.STALE_BEFORE_C, 'verification/d61b-compare-report.json']),
                     self.gate_text(m.STALE_BEFORE_C[:-1], problems=21),
                     self.gate_text(files=[('verification/e3d-arms-report.json', 'demos/mockups/server.py')]),
                     self.gate_text(problems=23), self.gate_text().replace('report provenance:', 'provenance:'),
                     self.gate_text() + '\n::error::verification/x.json: binds no artifact and is not listed in UNBOUND'):
            self.assertTrue(m.rule_5_before(text)['failure_total'], text[-200:])

    def after(self):
        """The state rule 5 needs after the ruled job and the regeneration: a clean gate counting 85, and the six reports bound with
        the served file's current digest."""
        reports = {}
        for path, name in m.BOUND_AFTER_C.items():
            report = {'profile': name, 'value': path, 'artifacts': {m.SERVED_CHANGE: 'new', 'other.py': 'x'}}
            report['result_sha256'] = m.result_digest(report, name)
            reports[path] = report
        text = 'report provenance: 85 reports, 4300 bindings, 0 stale\n'
        return text, reports, set(reports) | {'verification/other.json'}, {'verification/d61b-compare-report.json'}, 'new', 'old'

    def test_rule_5_after_passes_the_regenerated_state_and_fails_each_planted_miss(self):
        # code review, F2
        self.assertEqual(set(m.BOUND_AFTER_C), {*m.REPORTS.values(), 'verification/d61c-compare-report.json'})
        self.assertEqual(len(m.BOUND_AFTER_C), 6)
        out = m.rule_5_after_of(*self.after())
        self.assertEqual(out['failure_total'], 0, out['failures'])
        self.assertEqual(out['reports_counted'], 85)
        census, compare = m.REPORTS['census'], 'verification/d61c-compare-report.json'

        def planted(change):
            text, reports, tracked, skipped, served, base = self.after()
            reports = json.loads(json.dumps(reports))
            text, reports, tracked, skipped, served, base = change(text, reports, tracked, skipped, served, base) or \
                (text, reports, tracked, skipped, served, base)
            return m.rule_5_after_of(text, reports, tracked, skipped, served, base)

        def binds_old(t, r, *rest):
            r[census]['artifacts'][m.SERVED_CHANGE] = 'old'
            r[census]['result_sha256'] = m.result_digest(r[census], 'census')
        plants = {
            'stale': lambda t, *rest: ('report provenance: 85 reports, 4300 bindings, 1 stale\n', *rest),
            'an error line': lambda t, *rest: ('::error::verification/x.json: a.py no longer matches its recorded digest\n' + t, *rest),
            'no count': lambda t, *rest: ('', *rest),
            '84 reports': lambda t, *rest: ('report provenance: 84 reports, 4300 bindings, 0 stale\n', *rest),
            'compare not tracked': lambda t, r, tr, *rest: (t, r, tr - {compare}, *rest),
            'census skipped': lambda t, r, tr, sk, *rest: (t, r, tr, sk | {census}, *rest),
            'compare missing': lambda t, r, *rest: r.update({compare: None}),
            'census binds the old digest': binds_old,
            'census not bound to the file': lambda t, r, *rest: r[census]['artifacts'].pop(m.SERVED_CHANGE) and None,
            'result digest off': lambda t, r, *rest: r[compare].update(value='changed'),
            'served file unchanged': lambda t, r, tr, sk, served, base: (t, r, tr, sk, served, served)}
        for what, change in plants.items():
            out = planted(change)
            self.assertTrue(out['failure_total'], what)
        self.assertTrue(any('compare-report' in x and 'not tracked' in x for x in planted(plants['compare not tracked'])['failures']))
        self.assertEqual(m.exit_code(planted(plants['stale'])), 1)
        self.assertEqual(m.exit_code(out := m.rule_5_after_of(*self.after())), 0, out)

    def run_rule_5_after(self, untracked=()):
        """`rule_5_after` with the gate stubbed clean (85 reports, 0 stale) and, optionally, `untracked` left out of the gate's
        tracked-file listing; (report, the commands run)."""
        import tempfile
        from unittest.mock import patch
        gate = types.SimpleNamespace(stdout='report provenance: 85 reports, 4300 bindings, 0 stale\n', stderr='', returncode=0)
        real = subprocess.run
        ran = []

        def run(argv, **kw):
            ran.append(argv)
            if argv[-1].endswith('check_report_provenance.py'):
                return gate
            done = real(argv, **kw)
            if argv[:2] == ['git', 'ls-files']:
                done.stdout = ''.join(f'{line}\n' for line in done.stdout.split() if line not in untracked)
            return done
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'merge_base', return_value=('d0c38ac', None)), \
                patch.object(m.subprocess, 'run', run):
            out = Path(tmp) / 'after.json'
            report = m.rule_5_after(types.SimpleNamespace(output=str(out)))
            self.assertEqual(json.loads(out.read_text())['profile'], 'd61c-rule-5-after-1.0')
        return report, ran

    def test_rule_5_after_runs_the_gate_and_reads_the_committed_reports(self):
        compare = 'verification/d61c-compare-report.json'
        # the committed state (the ruled reports are in the repository): nothing fails
        report, ran = self.run_rule_5_after()
        self.assertTrue(any(a[-1].endswith('check_report_provenance.py') for a in ran))
        self.assertTrue(any(a[:2] == ['git', 'ls-files'] for a in ran))
        self.assertTrue(any(a[:2] == ['git', 'show'] and a[2] == f'd0c38ac:{m.SERVED_CHANGE}' for a in ran))
        self.assertEqual(report['reports_counted'], 85)
        self.assertEqual(set(report['reports']), set(m.BOUND_AFTER_C))
        # W4 froze d61c-compare (HISTORICAL; plan 3.4): D61c's own rule now names it as skipped (and its historical digests
        # as old), and no other report fails
        self.assertIn(f'{compare}: skipped by the gate (HISTORICAL or UNBOUND)', report['failures'])
        self.assertTrue(all(f.startswith(f'{compare}: ') for f in report['failures']), report['failures'])
        # d61c-compare not tracked (as before the reports' commit): the check fails by name, and on nothing else
        report, _ = self.run_rule_5_after(untracked={compare})
        self.assertIn(f'{compare}: not tracked', report['failures'])
        self.assertTrue(all(f.startswith(f'{compare}: ') for f in report['failures']), report['failures'])
        self.assertEqual(m.exit_code(report), 1)

    def test_d61cs_scope_names_every_path_and_needs_the_served_change(self):
        ok_paths = [*m.ALLOWED_CHANGES_C]
        self.assertEqual(m.scope_c_of(ok_paths)['failure_total'], 0, m.scope_c_of(ok_paths))
        self.assertEqual(len(m.REGENERATED_C), 12)
        only = ('e0c-soundness,e0c-defects,e0c-arms,e3d-arms,e3d-census,e3d-worlds,e3d-defects,e0d-arms,e0d-census,e0d-worlds,'
                'e0d-defects,e0d-fidelity').split(',')
        self.assertEqual(set(m.REGENERATED_C), {m.REGENERATED[n][2] for n in only})       # the reports `regenerate --only` writes
        self.assertEqual(len([p for p in m.ALLOWED_CHANGES_C if p.startswith('verification/')]), 19)  # the 18 reports and the test count
        bad = m.scope_c_of(['demos/mockups/store_trajectory.py', 'patterns/store_partial.py', 'patterns/a_new_module.py',
                            'demos/mockups/synthetic/generate.py', 'demos/mockups/match_worker.py', 'demos/mockups/test_server_access.py',
                            'demos/mockups/trajectory/app.js', 'tools/unrelated.py', 'verification/e1c-arms-report.json'])
        self.assertEqual(sorted(bad['untouched_changed']), ['demos/mockups/match_worker.py', 'demos/mockups/synthetic/generate.py',
                                                          'demos/mockups/test_server_access.py', 'demos/mockups/trajectory/app.js',
                                                          'patterns/a_new_module.py', 'patterns/store_partial.py'])
        self.assertEqual(bad['not_allowed'], ['tools/unrelated.py', 'verification/e1c-arms-report.json'])
        self.assertEqual(bad['verification_changed'], ['verification/e1c-arms-report.json'])
        self.assertEqual(bad['failure_total'], 8)
        vacuous = m.scope_c_of(['tools/d61_measure.py'])
        self.assertEqual((vacuous['served_change_present'], vacuous['failure_total']), (False, 1))

    def test_the_replay_follows_the_guard_on_a_hand_computed_sequence(self):
        # x2: clock 0.2; 0.2+0 < 1.5 -> 0.3 (longest 0.1); 0.3+0.1 -> 0.7 (0.4); 0.7+0.4 -> 0.8; 0.8+0.4 = 1.2 -> 1.4: complete
        self.assertEqual(m.replay(0.1, [0.05, 0.2, 0.05, 0.3], 2), {'complete': True, 'asked': 4, 'stopped_after': None, 'finish': 1.4})
        # x3: 0.3 -> 0.45 (0.15) -> 1.05 (0.6); 1.05+0.6 = 1.65 >= 1.5: stops after 2
        self.assertEqual(m.replay(0.1, [0.05, 0.2, 0.05, 0.3], 3), {'complete': False, 'asked': 2, 'stopped_after': 2, 'finish': 1.05})
        # the guard's own comparison: clock plus longest equal to the deadline does not start the sub-request
        self.assertEqual(m.replay(0.5, [0.5, 0.5], 1)['stopped_after'], 1)
        self.assertEqual(m.replay(0.0, [], 9)['complete'], True)
        self.assertEqual(m.replay(0.0, [2.0, 0.1], 1, deadline=1.5)['stopped_after'], 1)   # the first sub-request is unguarded

    def test_the_replay_in_order_puts_the_gaps_between_sub_requests_and_the_time_after_the_last_outside_the_guard(self):
        # code review, F6. x2, before 0.1, gaps 0.025, after 0.1: clock 0.2 -> 0.3 (longest 0.1) -> gap 0.35; 0.35+0.1 -> 0.75 (0.4)
        # -> 0.8; 0.8+0.4 -> 0.9 -> 0.95; 0.95+0.4 = 1.35 -> 1.55; complete, finish 1.55 + 0.2 = 1.75
        subs, gaps = [0.05, 0.2, 0.05, 0.3], [0.025, 0.025, 0.025]
        self.assertEqual(m.replay(0.1, subs, 2, gaps_s=gaps, after_s=0.1), {'complete': True, 'asked': 4, 'stopped_after': None, 'finish': 1.75})
        # x3: 0.3 -> 0.45 -> 0.525; 0.525+0.15 -> 1.125 (0.6) -> 1.2; 1.2+0.6 = 1.8 >= 1.5: stops after 2, finish 1.2 + 0.3
        self.assertEqual(m.replay(0.1, subs, 3, gaps_s=gaps, after_s=0.1), {'complete': False, 'asked': 2, 'stopped_after': 2, 'finish': 1.5})
        # the time after the last sub-request never stops one; no gap follows the last
        self.assertEqual(m.replay(0.0, [0.1], 1, gaps_s=[9.0], after_s=5.0), {'complete': True, 'asked': 1, 'stopped_after': None, 'finish': 5.1})
        # with no gaps and nothing after, the replay in order is the conservative one
        self.assertEqual(m.replay(0.068, subs, 7, gaps_s=[0.0] * 3), m.replay(0.068, subs, 7))

    def sides(self, base_ms=200, branch_ms=90, stopped=None, requests=10, digest='d'):
        base_subs = [0.0140, 0.0130, 0.0441, 0.0231, 0.0144, 0.0203, 0.0108, 0.0267, 0.0230, 0.0216]   # the plan's finding 1
        branch_subs = [x / 2 for x in base_subs]

        def process(ms, subs, outside, label):
            calls = {}
            for name in ('graph, stated findings', 'sequence, stated findings', 'tree, stated findings', 'blank, stated findings'):
                n = requests if name.startswith('graph') else 5
                calls[name] = [{'wall_s': 0.2, 'partial_ms': ms if not name.startswith('blank') else 0, 'elapsed_ms': 30,
                                'partial_requests': n, 'partial_stopped': stopped if (label == 'branch' and name.startswith('graph')) else None,
                                'digest': digest if (label == 'branch' and name.startswith('graph')) else 'd'} for _ in range(21)]
            wrapped = [{'wall_s': outside + sum(subs), 'partial_ms': ms + 3, 'partial_requests': 10, 'partial_stopped': None, 'digest': 'd',
                        'subs_s': list(subs), 'outside_s': outside, 'before_s': outside - 0.002, 'gaps_s': [0.0] * (len(subs) - 1),
                        'after_s': 0.002} for _ in range(21)]
            # the copy is in force on the branch (all ten tables) and absent at the merge base, whose status has no such key
            return {'calls': calls, 'wrapped_graph': wrapped, 'status_memory_tables': 10 if label == 'branch' else None}
        base = lambda: ('base', process(base_ms, base_subs, 0.068, 'base'))  # noqa: E731
        branch = lambda: ('branch', process(branch_ms, branch_subs, 0.0388, 'branch'))  # noqa: E731
        return [base(), branch(), branch(), base()]

    def test_speed_meets_its_bars_on_the_plans_figures_and_each_bar_can_fail(self):
        graph = 'graph, stated findings'
        out = m.speed_of(self.sides(), graph)
        self.assertEqual(out['equal_work_failures'], [])
        self.assertTrue(all(out['bars'].values()), out['bars'])
        self.assertEqual(out['ratios_branch_over_base'][graph], 0.45)
        self.assertFalse(out['wrapped_graph']['base']['replay_in_order']['x7']['complete'])   # the merge base stops at x7 (2d)
        self.assertTrue(out['wrapped_graph']['branch']['replay']['x8']['complete'])     # the branch completes at x8 (2c)
        self.assertEqual(set(out['reported']), {'2e_graph_partial_ms_median_branch', 'replay_branch_x9', 'replay_branch_x10'})
        self.assertFalse(m.speed_of(self.sides(branch_ms=130), graph)['bars']['2a_graph_partial_ms_ratio_at_most_0.60'])
        for plant in ({'stopped': 'DEADLINE'}, {'digest': 'other'}, {'requests': 9}):
            planted = m.speed_of(self.sides(**plant), graph)
            self.assertTrue(planted['equal_work_failures'], plant)
            self.assertTrue(planted['failure_total'], plant)
        self.assertTrue(m.speed_of(self.sides(), 'no such template')['equal_work_failures'])

    def test_speed_reads_2d_from_the_replay_in_order_and_2c_from_the_conservative_one(self):
        # code review, F6: a merge base whose time outside the lattice all falls after the last sub-request, with sub-requests at 85%,
        # stops at x7 in the conservative replay but completes in order: 2d fails
        graph, sides = 'graph, stated findings', self.sides()
        for label, result in sides:
            if label == 'base':
                for call in result['wrapped_graph']:
                    call.update(subs_s=[x * 0.85 for x in call['subs_s']], before_s=0.0, after_s=call['outside_s'])
        out = m.speed_of(sides, graph)
        self.assertFalse(out['wrapped_graph']['base']['replay']['x7']['complete'])
        self.assertTrue(out['wrapped_graph']['base']['replay_in_order']['x7']['complete'])
        self.assertFalse(out['bars']['2d_base_replay_stops_at_x7'])
        self.assertTrue(out['failure_total'])
        # a branch that completes at x8 only in order fails 2c, which reads the conservative replay
        sides = self.sides()
        for label, result in sides:
            if label == 'branch':
                for call in result['wrapped_graph']:
                    call.update(outside_s=0.09, before_s=0.0, after_s=0.09)
        out = m.speed_of(sides, graph)
        self.assertFalse(out['wrapped_graph']['branch']['replay']['x8']['complete'])
        self.assertTrue(out['wrapped_graph']['branch']['replay_in_order']['x8']['complete'])
        self.assertFalse(out['bars']['2c_branch_replay_complete_at_x8'])

    def test_speed_fails_a_side_without_the_copy_on_the_branch_or_with_it_at_the_merge_base(self):
        # code review, F4
        graph = 'graph, stated findings'
        self.assertEqual(m.speed_of(self.sides(), graph)['failure_total'], 0)
        for i, value in ((1, 0), (2, 9), (1, None), (0, 10), (3, 1)):
            sides = self.sides()
            sides[i][1]['status_memory_tables'] = value
            out = m.speed_of(sides, graph)
            self.assertTrue(any(f'process {i + 1}' in x and 'memory_tables' in x for x in out['equal_work_failures']), (i, value))
            self.assertTrue(out['failure_total'], (i, value))
        sides = self.sides()
        sides[0][1]['status_memory_tables'] = 0             # a merge base with the key at 0 is the copy not in force too
        self.assertEqual(m.speed_of(sides, graph)['failure_total'], 0)

    def test_speed_c_refuses_a_loaded_machine_before_any_process_and_writes_no_report(self):
        import contextlib
        import io
        import tempfile
        from unittest.mock import patch
        import e3d_measure
        templates = {'cases': [{'name': 'graph, stated findings'}]}
        for loads, ran in (([3.5], 0), ([2.0, 2.9, 3.1], 2)):
            calls, values = [], iter(loads)
            with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'merge_base', return_value=('abc', None)), \
                    patch.object(m, 'base_checkout', lambda base: contextlib.nullcontext(Path('/base'))), \
                    patch.object(e3d_measure, 'requests_of', return_value=templates), \
                    contextlib.redirect_stderr(io.StringIO()) as err:
                out = Path(tmp) / 'speed.json'
                code = m.speed_c(types.SimpleNamespace(output=str(out), ruled=False, node='node'),
                                 side=lambda *a: calls.append(a[-1]) or {}, load=lambda: next(values))
                self.assertEqual(code, 3, loads)
                self.assertFalse(out.exists(), loads)
            self.assertIn('SPEED_LOAD_TOO_HIGH', err.getvalue())
            self.assertEqual(len(calls), ran, loads)
        self.assertEqual(m.SPEED_ORDER, ('base', 'branch', 'branch', 'base'))
        self.assertEqual(m.SPEED_LOAD_MAX, 3.0)

    def test_speed_c_runs_the_four_processes_in_abba_order_from_the_right_code(self):
        import contextlib
        import io
        import tempfile
        from unittest.mock import patch
        import e3d_measure
        sides = dict(enumerate(self.sides()))
        roots = []

        def side(root, cases, cohort, tmp, graph, label):
            roots.append((str(root), label))
            return sides[len(roots) - 1][1]
        with tempfile.TemporaryDirectory() as tmp, patch.object(m, 'merge_base', return_value=('abc', None)), \
                patch.object(m, 'base_checkout', lambda base: contextlib.nullcontext(Path('/base'))), \
                patch.object(e3d_measure, 'requests_of', return_value={'cases': []}), contextlib.redirect_stderr(io.StringIO()):
            out = Path(tmp) / 'speed.json'
            code = m.speed_c(types.SimpleNamespace(output=str(out), ruled=False, node='node'), side=side, load=lambda: 1.0)
            report = json.loads(out.read_text())
        self.assertEqual(code, 0, report['bars'])
        self.assertEqual(roots, [('/base', '1-base'), (str(m.ROOT), '2-branch'), (str(m.ROOT), '3-branch'), ('/base', '4-base')])
        self.assertEqual(report['loads_1min'], [1.0] * 4)
        with self.assertRaises(SystemExit):
            m.speed_c(types.SimpleNamespace(output=str(m.ROOT / 'verification/x.json'), ruled=False, node='node'))

    def test_the_new_commands_are_not_run_by_accident(self):
        for argv in (['ruled_c'], ['speed_c'], ['scope_c'], ['rule_5_after']):
            with self.assertRaises(SystemExit):
                m.main(argv)
        for name in ('ruled_c', 'scope_c', 'speed_c', 'rule_5_after'):
            self.assertIn(name, m.COMMANDS)

    def test_ruled_with_the_hosted_budget_adds_the_clamped_census_pass(self):
        import contextlib
        from unittest.mock import patch
        calls, written = [], {}

        def stub(name):
            def command(args):
                calls.append((name, getattr(args, 'cohorts', None), args.base, args.budget))
                return {'failure_total': 0, **({'seeds': {'used': ['7701']}} if name == 'arms' else {})}
            return command
        table = {n: stub(n) for n in ('census', 'structure', 'step_counts', 'unchanged', 'coupled', 'worlds', 'defects', 'latency',
                                      'arms', 'budget', 'scope')}
        with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'build_fixture', return_value=('/fx', 432)), \
                patch.object(m, 'base_checkout', lambda base: contextlib.nullcontext(Path('/base'))), \
                patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)):
            self.assertEqual(m.ruled(types.SimpleNamespace(node='node'), commands=table, hosted_budget=True), 0)
        self.assertEqual([c[1:] for c in calls if c[0] == 'unchanged'],
                         [('page', '/base', None), ('page', '/base', 1000), ('7701', '/base', None)])
        self.assertIn('rule_1_unchanged_hosted_budget', written[str(m.ROOT / m.REPORTS['census'])])

    def test_ruled_c_reads_rule_5_first_reruns_with_its_scope_and_the_hosted_pass_and_then_compares(self):
        from unittest.mock import patch
        committed, current = self.complete()
        written, seen = {}, {}

        def fake_ruled(args, commands=None, hosted_budget=False):
            seen['scope'], seen['hosted_budget'] = commands['scope'], hosted_budget
            m.MEMORY_TABLES_SEEN.extend([10, 10])
            for name, report in current.items():
                written[str(m.ROOT / m.REPORTS[name])] = report
            return 0

        def run(gate_text, changed):
            done = types.SimpleNamespace(stdout=gate_text, stderr='', returncode=1)
            with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'committed_reports', return_value=committed), \
                    patch.object(m, 'ruled', fake_ruled), patch.object(m, 'changed_paths', return_value=changed), \
                    patch.object(m.subprocess, 'run', return_value=done), \
                    patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)), \
                    patch.object(Path, 'read_text', lambda self, *a, **k: json.dumps(written[str(self)])):
                return m.ruled_c(types.SimpleNamespace(node='node'))
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run(self.gate_text(), ['demos/mockups/store_trajectory.py']), 0)
            report = written[str(m.ROOT / m.D61C_COMPARE_REPORT)]
            self.assertIs(seen['scope'], m.scope_c)
            self.assertTrue(seen['hosted_budget'])
            self.assertEqual((report['failure_total'], report['base'], report['ruled_exit_code']), (0, 'abc', 0))
            self.assertEqual(report['memory_tables_seen']['seen'], [10, 10])
            self.assertEqual(report['rule_5_before_regeneration']['failure_total'], 0)
            self.assertTrue(report['artifacts'] and report['result_sha256'])
            self.assertEqual(run(self.gate_text([*m.STALE_BEFORE_C, 'verification/d61b-compare-report.json']),
                                 ['demos/mockups/store_trajectory.py']), 1)
            self.assertEqual(run(self.gate_text(), ['tools/d61_measure.py']), 1)          # no served change: vacuous scope
            self.assertEqual(run(self.gate_text(), ['demos/mockups/store_trajectory.py', 'demos/mockups/server.py']), 1)

    def test_the_image_check_records_3a_asserts_3b_3c_and_the_wall(self):
        import textwrap
        text = (m.ROOT / '.github/workflows/mockups-image.yml').read_text()
        first = textwrap.dedent(text.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
        self.assertIn("assert not hosted[graph_name].get('partial_stopped')", first)          # 3c: Graph must not stop
        self.assertIn("assert graph_name in compared", first)                                  # 3c: and is digest-compared
        step = text.split('- name: Start it throttled', 1)[1].split('- uses: actions/upload-artifact', 1)[0]
        code = textwrap.dedent(step.split("python3 - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
        self.assertNotIn('|| true', step)
        self.assertIn("if partial_digest(answer) != recorded[c['name']]['digest']", code)      # 3b on every answer that did not stop
        self.assertIn('assert not differing', code)
        self.assertIn("assert not slow", code)                                                 # rule 4: every wall under 2.0 s
        self.assertIn('Graph answered with no partial_stopped in %d of %d repeats', code)      # 3a: printed
        asserts = [line for line in code.splitlines() if line.strip().startswith('assert')]
        self.assertFalse([a for a in asserts if 'complete' in a or 'short' in a], asserts)     # 3a and the singles rate: never asserted

class W4Amendment(unittest.TestCase):
    """W4's amendment (a) of rule 1 (plan 2.7): the digest takes the captured context without `artifacts` and `snapshot_id`, and
    the snapshot's builder-free identity; `ruled_w4` and `scope_w4` (group B and G1). Nothing here spends a ruled seed."""

    MANIFEST = {'profile': 'execution-store-1.0', 'input_digest': 'i' * 64, 'closure_version': 'c1',
                'builder': {'artifacts': {'patterns/execution_store.py': 'a' * 64, 'schemas/execution-store-manifest.schema.json': 'b' * 64}},
                'tables': {'events': {'rows': 10, 'content_digest': 'e' * 64, 'buckets': {}},
                           'patients': {'rows': 2, 'content_digest': 'p' * 64, 'buckets': {}}}}
    CONTEXT = {'snapshot_id': 's' * 64, 'query_digest': 'q' * 64, 'windows_digest': 'w' * 64,
               'artifacts': {'patterns/trajectory_graph.py': '1' * 64, 'patterns/execution_store.py': '2' * 64},
               'coverage_rule': 'r', 'exclusion_rule': 'x', 'verified': 'full', 'files_digest': 'f' * 64, 'labels': None}
    ANSWER = {'results': [{'patient_id': 'p1', 'status': 'exact'}], 'counts': {'exact': 1}, 'context_id': 'c' * 64,
              'snapshot_id': 's' * 64, 'index': None, 'elapsed_ms': 4}

    def test_the_one_argument_form_is_results_counts_and_index(self):
        a = m.result_sha256(self.ANSWER)
        self.assertEqual(a, m.result_sha256({**self.ANSWER, 'context_id': 'd' * 64, 'snapshot_id': 't' * 64, 'elapsed_ms': 9}))
        self.assertNotEqual(a, m.result_sha256({**self.ANSWER, 'index': {'windows': {}}}))
        self.assertNotEqual(a, m.result_sha256(self.ANSWER, self.CONTEXT), 'a captured digest is never the one-argument one')
        self.assertEqual(m.CONTEXT_EXCLUDE, ('artifacts', 'snapshot_id'))

    def test_answers_differing_only_in_artifact_digests_and_builder_digest_equal(self):
        moved_manifest = copy.deepcopy(self.MANIFEST)
        moved_manifest['builder']['artifacts']['patterns/execution_store.py'] = 'z' * 64
        moved_context = {**self.CONTEXT, 'snapshot_id': 'n' * 64,
                         'artifacts': {'patterns/trajectory_graph.py': '3' * 64, 'patterns/execution_store.py': '4' * 64}}
        moved_answer = {**self.ANSWER, 'context_id': 'k' * 64, 'snapshot_id': 'n' * 64}
        one = m.result_sha256(self.ANSWER, self.CONTEXT, m.builder_free_identity(self.MANIFEST))
        two = m.result_sha256(moved_answer, moved_context, m.builder_free_identity(moved_manifest))
        self.assertEqual(one, two)
        # the identity is `snapshot_identity`'s inputs bar the builder's artifacts
        from patterns import execution_store as es
        self.assertNotEqual(es.snapshot_identity(self.MANIFEST), es.snapshot_identity(moved_manifest))
        self.assertEqual(set(m.builder_free_identity(self.MANIFEST)), {'profile', 'input_digest', 'closure_version', 'tables'})

    def test_a_table_content_or_any_other_context_key_moves_the_digest(self):
        one = m.result_sha256(self.ANSWER, self.CONTEXT, m.builder_free_identity(self.MANIFEST))
        for table, key, value in (('events', 'content_digest', 'E' * 64), ('patients', 'rows', 3)):
            moved = copy.deepcopy(self.MANIFEST)
            moved['tables'][table][key] = value
            self.assertNotEqual(one, m.result_sha256(self.ANSWER, self.CONTEXT, m.builder_free_identity(moved)), (table, key))
        for key in ('input_digest', 'closure_version', 'profile'):
            self.assertNotEqual(one, m.result_sha256(self.ANSWER, self.CONTEXT, m.builder_free_identity({**self.MANIFEST, key: 'other'})))
        for key in ('query_digest', 'windows_digest', 'files_digest', 'verified', 'labels', 'coverage_rule'):
            self.assertNotEqual(one, m.result_sha256(self.ANSWER, {**self.CONTEXT, key: 'other'}, m.builder_free_identity(self.MANIFEST)), key)
        self.assertNotEqual(one, m.result_sha256(self.ANSWER, {**self.CONTEXT, 'conditions_digest': 'd'}, m.builder_free_identity(self.MANIFEST)))

    FLAGGED = {**ANSWER, 'partial_counts': {'part': 0, 'nothing': 0, 'nothing_not_comparable': 0, 'undecided': 0}, 'partial_steps': []}

    def fake(self, context, manifest):
        """A served stand-in whose `pair` records what `capture_main` would (the real wrap is tested on the page cohort)."""
        answer, flagged = self.ANSWER, self.FLAGGED

        class Fake:
            def pair(self, spec):
                self.plain_seen = {'context': context, 'identity': m.builder_free_identity(manifest), 'query': spec['query']}
                return copy.deepcopy(answer), copy.deepcopy(flagged), None, None
        return Fake()

    def test_rule_1_compares_the_merge_base_by_the_captured_digest(self):
        case = {'name': 'x', 'query': {'steps': [], 'relations': []}, 'windows': {}}
        moved_manifest = copy.deepcopy(self.MANIFEST)
        moved_manifest['builder']['artifacts']['patterns/execution_store.py'] = 'z' * 64
        base = {'page|x': {'sha': m.result_sha256(self.ANSWER, {**self.CONTEXT, 'snapshot_id': 'o' * 64, 'artifacts': {}},
                                                  m.builder_free_identity(moved_manifest))}}
        with patch.object(m, 'check_unchanged', wraps=m.check_unchanged) as check:
            out = m.unchanged_of([('page', self.fake(self.CONTEXT, self.MANIFEST), [case])], base)
        self.assertEqual(out['failure_total'], 0, out)
        self.assertEqual(check.call_args.args[4]['context'], self.CONTEXT)
        moved = copy.deepcopy(self.MANIFEST)
        moved['tables']['events']['content_digest'] = 'E' * 64
        out = m.unchanged_of([('page', self.fake(self.CONTEXT, moved), [case])], base)
        self.assertEqual(out['failures'], {"the answer differs from the merge base's": 1})
        # a served side that captured nothing is digested by the one-argument form, which never equals a captured digest
        class Bare:
            def pair(self, spec):
                return copy.deepcopy(W4Amendment.ANSWER), copy.deepcopy(W4Amendment.FLAGGED), None, None
        self.assertEqual(m.unchanged_of([('page', Bare(), [case])], base)['failures'], {"the answer differs from the merge base's": 1})

    def test_the_merge_base_child_wraps_the_merge_bases_own_entry(self):
        import tempfile
        entry = ("def match(store, query, windows, *args, **kwargs):\n"
                 "    return {'context': {'snapshot_id': 'base', 'artifacts': {}, 'query_digest': repr(query)}, 'results': []}\n")
        stub = ("class RequestError(ValueError):\n    pass\n\n\n"
                "class TrajectoryStore:\n"
                "    manifest = %r\n\n"
                "    def __init__(self, cohort=None, root=None):\n        pass\n\n"
                "    def start(self):\n        return self\n\n"
                "    def status(self):\n        return {'available': True}\n\n"
                "    def match(self, spec):\n"
                "        from patterns import store_conditions as sc\n"
                "        sc.match(self, spec['query'], {})\n"
                "        sc.match(self, 'a sub-request', {})\n"
                "        return {'results': [], 'counts': {}, 'context_id': 'c'}\n\n"
                "    def close(self):\n        pass\n") % (self.MANIFEST,)
        with tempfile.TemporaryDirectory(prefix='w4-stub-') as tmp:
            (Path(tmp) / 'demos/mockups').mkdir(parents=True)
            (Path(tmp) / 'patterns').mkdir()
            (Path(tmp) / 'patterns/__init__.py').write_text('')
            (Path(tmp) / 'patterns/store_conditions.py').write_text(entry)
            (Path(tmp) / 'demos/mockups/store_trajectory.py').write_text(stub)
            cases = {'page': [{'name': 'g', 'query': {'search_budget': 5}, 'windows': {}}]}
            got = m.base_digests(Path(tmp), cases, {'page': '/nowhere.json'})
        context = {'snapshot_id': 'base', 'artifacts': {}, 'query_digest': repr({'search_budget': 5})}
        want = m.result_sha256({'results': [], 'counts': {}}, context, m.builder_free_identity(self.MANIFEST))
        self.assertEqual(got['page|g'], {'sha': want})      # the main call's context, not the sub-request's

    def test_the_capture_unwraps_and_keeps_the_first_call(self):
        from patterns import store_conditions as sc
        original = sc.match
        store = types.SimpleNamespace(manifest=self.MANIFEST)
        calls = []
        with patch.object(sc, 'match', lambda store, query, windows, *a, **k: calls.append(query) or {'context': {'q': query}}):
            replaced = sc.match
            with m.capture_main() as seen:
                sc.match(store, 'main', {})
                sc.match(store, 'sub', {}, conditions=None)
            self.assertIs(sc.match, replaced)
        self.assertIs(sc.match, original)
        self.assertEqual(calls, ['main', 'sub'])
        self.assertEqual((seen['context'], seen['query'], seen['identity']), ({'q': 'main'}, 'main', m.builder_free_identity(self.MANIFEST)))

    def test_w4s_scope_names_every_path_and_needs_the_engine_and_the_store(self):
        ok = [*m.ALLOWED_CHANGES_W4, *m.PATTERNS_W4, *m.W4_REPORTS, *m.RERUN_W4, *m.REPORTS.values(),
              *(v[2] for v in m.REGENERATED.values()), 'patterns/test_store_alternatives.py', 'tools/test_w4_measure.py',
              'demos/mockups/test_query_surface.cjs']
        self.assertEqual(m.scope_w4_of(ok)['failure_total'], 0, m.scope_w4_of(ok))
        self.assertEqual(len(m.RERUN_W4) + len(m.REGENERATED) + len(m.REPORTS), 41)      # plan 3.1: 27 + 5 + 9
        bad = m.scope_w4_of(['patterns/trajectory_graph.py', 'patterns/execution_store.py', 'patterns/trajectory_times.py',
                             'patterns/store_partial.py', 'patterns/a_new_module.py', 'demos/mockups/synthetic/generate.py',
                             'demos/mockups/e3d_requests.cjs', 'demos/mockups/option_sweep.js', 'tools/e3d_measure.py',
                             'verification/e1d-challenge-report.json', 'verification/d61c-compare-report.json',
                             'patterns/sub/test_x.py'])
        self.assertEqual(sorted(bad['untouched_changed']), ['demos/mockups/e3d_requests.cjs', 'demos/mockups/option_sweep.js',
                                                          'demos/mockups/synthetic/generate.py', 'patterns/a_new_module.py',
                                                          'patterns/store_partial.py', 'patterns/sub/test_x.py',
                                                          'patterns/trajectory_times.py'])
        self.assertEqual(bad['not_allowed'], ['tools/e3d_measure.py', 'verification/e1d-challenge-report.json',
                                              'verification/d61c-compare-report.json'])
        self.assertEqual(bad['failure_total'], 10)
        vacuous = m.scope_w4_of(['tools/d61_measure.py', 'patterns/trajectory_graph.py'])
        self.assertEqual((vacuous['served_changes_missing'], vacuous['failure_total']), (['patterns/execution_store.py'], 1))

    def test_ruled_w4_reruns_with_its_scope_and_the_hosted_pass_compares_and_runs_no_gate(self):
        committed, current = D61c.complete(self)
        written, seen = {}, {}

        def fake_ruled(args, commands=None, hosted_budget=False):
            seen['scope'], seen['hosted_budget'] = commands['scope'], hosted_budget
            m.MEMORY_TABLES_SEEN.extend([10, 10])
            for name, report in current.items():
                written[str(m.ROOT / m.REPORTS[name])] = report
            return seen.get('code', 0)

        def no_gate(*a, **k):
            raise AssertionError(f'ruled_w4 ran a subprocess: {a}')

        def run(code=0, memory_tables=10):
            seen['code'] = code
            from patterns import execution_store as es
            with patch.object(m, 'merge_base', return_value=('abc', None)), patch.object(m, 'committed_reports', return_value=committed), \
                    patch.object(m, 'ruled', fake_ruled), patch.object(m.subprocess, 'run', no_gate), \
                    patch.object(es, 'TABLES', tuple(range(memory_tables))), \
                    patch.object(m, 'write', lambda output, report: written.__setitem__(output, report)), \
                    patch.object(Path, 'read_text', lambda self, *a, **k: json.dumps(written[str(self)])):
                return m.ruled_w4(types.SimpleNamespace(node='node', output='/tmp/w4-d61.json'))
        import contextlib
        import io
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(run(), 0)
            report = written['/tmp/w4-d61.json']
            self.assertIs(seen['scope'], m.scope_w4)
            self.assertTrue(seen['hosted_budget'])
            self.assertEqual((report['profile'], report['failure_total'], report['base'], report['ruled_exit_code']),
                             ('w4-d61-compare-1.0', 0, 'abc', 0))
            self.assertNotIn('artifacts', report)          # not a bound report
            self.assertEqual(set(report['rule_1_d61c']), {'rule_1_unchanged', 'rule_1_unchanged_hosted_budget',
                                                          'rule_1_unchanged_on_ruled_templates'})
            self.assertEqual(run(code=1), 1)
            self.assertEqual(written['/tmp/w4-d61.json']['ruled_exit_code'], 1)
            self.assertEqual(run(memory_tables=11), 1)     # the copy into memory not in force: a miss, recorded
            self.assertTrue(written['/tmp/w4-d61.json']['memory_tables_seen']['problems'])
            current['census'] = m.bind({**current['census'], 'requests': current['census'].get('requests', 0) + 1}, 'census')
            self.assertEqual(run(), 1)
            self.assertTrue(written['/tmp/w4-d61.json']['reports']['census']['differences'])

    def test_ruled_w4_and_scope_w4_are_not_run_by_accident(self):
        for argv in (['ruled_w4'], ['ruled_w4', '--ruled'], ['ruled_w4', '--ruled', '--output', str(m.ROOT / 'verification/x.json')],
                     ['scope_w4']):
            with self.assertRaises(SystemExit):
                m.main(argv)
        self.assertIs(m.COMMANDS['ruled_w4'], m.ruled_w4)
        self.assertIs(m.COMMANDS['scope_w4'], m.scope_w4)


class W5GroupB(unittest.TestCase):
    """W5's group B and G1 (W5 plan 3.2.1): `ruled_w5` is `ruled_w4` with `scope_w5` and its own profile; `scope_w5_of` names
    every path W5 may change. Nothing here spends a ruled seed."""

    def test_w5s_scope_names_every_path_and_needs_the_engine_and_the_store(self):
        ok = [*m.ALLOWED_CHANGES_W5, *m.PATTERNS_W5, *m.W5_REPORTS, *m.RERUN_W5, *m.RERUN_W4, *m.REPORTS.values(),
              *(v[2] for v in m.REGENERATED.values()), 'patterns/test_trajectory_graph.py', 'tools/test_w5_measure.py',
              'demos/mockups/test_store_parity.cjs']
        self.assertEqual(m.scope_w5_of(ok)['failure_total'], 0, m.scope_w5_of(ok))
        # W5 plan 3.2: 27 + 5 + 9 (W4's groups C-H) + 7 (group W) = 48 reruns; the four frozen W4 records are not among them
        self.assertEqual(len(m.REGENERATED) + len(m.REPORTS) + len(m.RERUN_W4) + len(m.RERUN_W5), 48)
        self.assertFalse(set(m.FROZEN_W5) & set(m.RERUN_W5))
        self.assertIn('verification/w4-unchanged-report.json', m.RERUN_W5)
        bad = m.scope_w5_of(['patterns/trajectory_graph.py', 'patterns/execution_store.py', 'patterns/trajectory_times.py',
                             'patterns/temporal_stn.py', 'patterns/a_new_module.py', 'patterns/store_conditions_counts.py',
                             'demos/mockups/server.py', 'demos/mockups/match_worker.py', 'tools/w4_measure.py',
                             'demos/mockups/w4_requests.cjs', 'demos/mockups/alternatives_sweep.js', 'tools/e3d_measure.py',
                             *m.FROZEN_W5])
        self.assertEqual(sorted(bad['untouched_changed']), ['demos/mockups/alternatives_sweep.js', 'demos/mockups/match_worker.py',
                                                          'demos/mockups/server.py', 'demos/mockups/w4_requests.cjs',
                                                          'patterns/a_new_module.py', 'patterns/store_conditions_counts.py',
                                                          'patterns/temporal_stn.py', 'patterns/trajectory_times.py',
                                                          'tools/w4_measure.py'])
        self.assertEqual(bad['not_allowed'], ['tools/e3d_measure.py', *m.FROZEN_W5])
        self.assertEqual(bad['failure_total'], 14)
        vacuous = m.scope_w5_of(['tools/d61_measure.py', 'patterns/trajectory_graph.py'])
        self.assertEqual((vacuous['served_changes_missing'], vacuous['failure_total']), (['patterns/execution_store.py'], 1))

    def test_ruled_w5_is_ruled_w4_with_its_scope_and_profile(self):
        seen = {}

        def fake_ruled_w4(args, commands=None, profile='w4-d61-compare-1.0'):
            seen.update(args=args, commands=commands, profile=profile)
            return 0
        args = types.SimpleNamespace(node='node', output='/tmp/w5-d61.json')
        with patch.object(m, 'ruled_w4', fake_ruled_w4):
            self.assertEqual(m.ruled_w5(args), 0)
        self.assertIs(seen['args'], args)
        self.assertIs(seen['commands']['scope'], m.scope_w5)
        self.assertEqual(seen['profile'], 'w5-d61-compare-1.0')
        self.assertEqual({k: v for k, v in seen['commands'].items() if k != 'scope'},
                         {k: v for k, v in m.COMMANDS.items() if k != 'scope'})
        import inspect
        self.assertEqual(inspect.signature(m.ruled_w4).parameters['profile'].default, 'w4-d61-compare-1.0')   # W4's unchanged

    def test_ruled_w5_and_scope_w5_are_not_run_by_accident(self):
        for argv in (['ruled_w5'], ['ruled_w5', '--ruled'], ['ruled_w5', '--ruled', '--output', str(m.ROOT / 'verification/x.json')],
                     ['scope_w5']):
            with self.assertRaises(SystemExit):
                m.main(argv)
        self.assertIs(m.COMMANDS['ruled_w5'], m.ruled_w5)
        self.assertIs(m.COMMANDS['scope_w5'], m.scope_w5)



class W6GroupB(unittest.TestCase):
    """W6's group B and G1 (W6 plan v1 3.2.1): `ruled_w6` is `ruled_w4` with `scope_w6` and its own profile; `scope_w6_of` names
    every path W6 may change. Nothing here spends a ruled seed."""

    def test_w6s_scope_names_every_path_and_needs_the_engine_and_the_store(self):
        ok = [*m.ALLOWED_CHANGES_W6, *m.PATTERNS_W6, *m.W6_REPORTS, *m.RERUN_W6, *m.RERUN_W5, *m.RERUN_W4, *m.REPORTS.values(),
              *(v[2] for v in m.REGENERATED.values()), 'patterns/test_trajectory_graph.py', 'tools/test_w6_measure.py',
              'demos/mockups/test_relation_kinds.cjs']
        self.assertEqual(m.scope_w6_of(ok)['failure_total'], 0, m.scope_w6_of(ok))
        # W6 plan 3.2: 27 + 5 + 9 (W4's groups C-H) + 7 (group W) + 9 (group V) = 57 reruns; the eight frozen records are not among them
        self.assertEqual(len(m.REGENERATED) + len(m.REPORTS) + len(m.RERUN_W4) + len(m.RERUN_W5) + len(m.RERUN_W6), 57)
        self.assertFalse(set(m.FROZEN_W6) & set(m.RERUN_W6))
        self.assertFalse(set(m.FROZEN_W5) & set(m.RERUN_W6))
        self.assertIn('verification/w5-unchanged-report.json', m.RERUN_W6)
        untouched = ['demos/mockups/endpoint_sweep.js', 'demos/mockups/match_worker.py', 'demos/mockups/synthetic/generate.py',
                     'demos/mockups/w5_requests.cjs', 'patterns/__init__.py', 'patterns/a_new_module.py', 'patterns/temporal_stn.py',
                     'patterns/trajectory_times.py', 'tools/w4_measure.py', 'tools/w5_measure.py']
        bad = m.scope_w6_of(['patterns/trajectory_graph.py', 'patterns/execution_store.py', *untouched, 'tools/e3d_measure.py',
                             *m.FROZEN_W6, *m.FROZEN_W5])
        self.assertEqual(sorted(bad['untouched_changed']), untouched)
        self.assertEqual(bad['not_allowed'], ['tools/e3d_measure.py', *m.FROZEN_W6, *m.FROZEN_W5])
        self.assertEqual(bad['failure_total'], len(untouched) + 1 + len(m.FROZEN_W6) + len(m.FROZEN_W5))
        vacuous = m.scope_w6_of(['tools/d61_measure.py', 'patterns/trajectory_graph.py'])
        self.assertEqual((vacuous['served_changes_missing'], vacuous['failure_total']), (['patterns/execution_store.py'], 1))
        for f in m.UNTOUCHED_W6:
            self.assertNotIn(f, m.ALLOWED_CHANGES_W6)
            self.assertNotIn(f, m.PATTERNS_W6)

    def test_the_branchs_own_diff_passes_w6s_scope(self):
        """G1 on the branch itself, not on a made-up list (STOP 6 rule review, finding 1: W5's G1 miss in a new form). Skipped
        where there is no merge base, or where the tree holds no W6 change against it (main after the merge)."""
        base, why = m.merge_base()
        if base is None:
            self.skipTest(f'no merge base: {why}')
        paths = m.changed_paths(base)
        if 'tools/w6_measure.py' not in paths:
            self.skipTest('no W6 change against the merge base')
        scope = m.scope_w6_of(paths)
        self.assertEqual(scope['failure_total'], 0, scope)

    def test_ruled_w6_is_ruled_w4_with_its_scope_and_profile(self):
        seen = {}

        def fake_ruled_w4(args, commands=None, profile='w4-d61-compare-1.0'):
            seen.update(args=args, commands=commands, profile=profile)
            return 0
        args = types.SimpleNamespace(node='node', output='/tmp/w6-d61.json')
        with patch.object(m, 'ruled_w4', fake_ruled_w4):
            self.assertEqual(m.ruled_w6(args), 0)
        self.assertIs(seen['args'], args)
        self.assertIs(seen['commands']['scope'], m.scope_w6)
        self.assertEqual(seen['profile'], 'w6-d61-compare-1.0')
        self.assertEqual({k: v for k, v in seen['commands'].items() if k != 'scope'},
                         {k: v for k, v in m.COMMANDS.items() if k != 'scope'})

    def test_ruled_w6_and_scope_w6_are_not_run_by_accident(self):
        for argv in (['ruled_w6'], ['ruled_w6', '--ruled'], ['ruled_w6', '--ruled', '--output', str(m.ROOT / 'verification/x.json')],
                     ['scope_w6']):
            with self.assertRaises(SystemExit):
                m.main(argv)
        self.assertIs(m.COMMANDS['ruled_w6'], m.ruled_w6)
        self.assertIs(m.COMMANDS['scope_w6'], m.scope_w6)


class W6AnchoredAbsence(unittest.TestCase):
    """W6 plan v3, N4: the anchored harness reads an absence over the open period between its endpoints' starts, every record of X
    counted with both its variables, and refuses an absence that reads an end by name."""

    def question(self, relations, events):
        Q = m.derived_question()
        q = object.__new__(Q)
        bound = {'A': {'id': 'a', 'sv': 'a.s', 'fv': 'a.f'}, 'B': {'id': 'b', 'sv': 'b.s', 'fv': 'b.f'}}
        q.anch = types.SimpleNamespace(period=lambda t: (0, 1000))
        q.steps, q.derived, q.scope = ['A', 'B'], {}, 'all'
        q.occurrence = {'A': 'first', 'B': 'first'}
        q.target = lambda st, t: bound[st]
        q.relations, q.events = relations, events
        return q

    def x(self, s, f, concept='x'):
        return {'id': f'x{s}', 'concepts': [concept], 'sv': f'x{s}.s', 'fv': f'x{s}.f'}

    def t(self, **extra):
        return {'a.s': 10, 'a.f': 10, 'b.s': 50, 'b.f': 50, **extra}

    def test_a_record_inside_the_open_period_breaks_the_absence(self):
        no = {'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'}
        rec = self.x(1, 1)
        for (s, f), holds in (((20, 20), False), ((10, 10), True), ((50, 50), True), ((0, 11), False), ((0, 10), True),
                              ((49, 70), False), ((50, 70), True), ((0, 100), False)):
            with self.subTest(s=s, f=f):
                q = self.question([no], [rec])
                self.assertEqual(q.holds(self.t(**{'x1.s': s, 'x1.f': f}), {}), holds)
        q = self.question([no], [self.x(1, 1, concept='y')])
        self.assertTrue(q.holds(self.t(**{'x1.s': 20, 'x1.f': 20}), {}))           # another concept never counts
        q = self.question([{**no, 'concept': ['y', 'x']}], [rec])
        self.assertFalse(q.holds(self.t(**{'x1.s': 20, 'x1.f': 20}), {}))          # W4's list: any of its concepts
        q = self.question([{**no, 'from': 'B', 'to': 'A'}], [rec])
        self.assertTrue(q.holds(self.t(**{'x1.s': 20, 'x1.f': 20}), {}))           # an empty period (f at or after t) holds
        q = self.question([{**no, 'from': 'START', 'to': 'A'}], [rec])
        self.assertFalse(q.holds(self.t(**{'x1.s': 5, 'x1.f': 5}), {}))            # from START (the period's start) to A

    def test_an_absence_reading_an_end_is_refused_by_name(self):
        Q = m.derived_question()
        query = {'steps': [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                 'relations': [{'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x', 'to_point': 'end'}]}
        with self.assertRaises(ValueError) as refused:
            Q(query, None, [], [], {}, {})
        self.assertEqual(str(refused.exception), 'ABSENCE_END_POINT_UNSUPPORTED_IN_ANCHORED_HARNESS')

class RegenerateTable(unittest.TestCase):
    """Every command of `regenerate`'s table parses against its own tool, without running a measurement."""

    class Parsed(Exception):
        pass

    def parse_python(self, tool, argv):
        import argparse
        import importlib.util
        spec = importlib.util.spec_from_file_location('regen_' + Path(tool).stem, m.ROOT / tool)
        module = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = module
        spec.loader.exec_module(module)
        original, got = argparse.ArgumentParser.parse_args, {}

        def capture(parser, args=None, namespace=None):
            got['args'] = original(parser, args, namespace)
            raise self.Parsed()
        argparse.ArgumentParser.parse_args = capture
        try:
            with self.assertRaises(self.Parsed):
                module.main(argv)
        finally:
            argparse.ArgumentParser.parse_args = original
            sys.modules.pop(spec.name, None)
        return got['args'], (m.ROOT / tool).read_text()

    def test_every_command_parses_against_its_tool(self):
        for name, (tool, argv, path) in m.REGENERATED.items():
            line = [a.format(node='node', path='/tmp/out.json') for a in argv]
            if tool == 'node':
                script = line[0]
                source = (m.ROOT / script).read_text()
                self.assertIn(f'{script.split("/")[-1]} {line[1]}', source, name)      # the usage text names the command
                self.assertIn('--output', source, name)
                self.assertEqual(line[2], '--output', name)
                continue
            parsed, source = self.parse_python(line[0], line[1:])
            self.assertEqual(parsed.command, line[1], name)
            if '--output' not in line:       # the tool writes its own report: to the path the table names
                self.assertIn(path, source, name)

    def test_the_table_is_the_stale_set_the_provenance_check_reports(self):
        import re
        out = subprocess.run([sys.executable, str(m.ROOT / 'tools/check_report_provenance.py')], capture_output=True, text=True,
                             cwd=m.ROOT).stdout
        stale = {re.match(r'::error::(verification/[^:]*):', l).group(1) for l in out.splitlines() if l.startswith('::error::')}
        in_table = {p for _, _, p in m.REGENERATED.values()}
        # after the ruled job's regeneration nothing is stale; before it, the stale set is the table
        self.assertTrue(not stale or stale == in_table, sorted(stale ^ in_table))
        for p in in_table:
            self.assertTrue((m.ROOT / p).is_file(), p)


if __name__ == '__main__':
    unittest.main()
