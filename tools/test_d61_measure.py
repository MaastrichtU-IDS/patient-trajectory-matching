"""D61's measuring tool (`tools/d61_measure.py`): every check shown able to fail, on scripted stores, and one run on the served
page cohort. Run as a module: `python -m unittest tools.test_d61_measure`. The integration class needs the generated page cohort
(`python demos/mockups/synthetic/generate.py`), DuckDB and node (`NODE=...`), and skips without them."""
import ast
import copy
import json
import os
from pathlib import Path
import sys
import unittest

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
                       **({'partial_stopped': out['stopped']} if 'stopped' in out else {}),
                       **{k: out[k] for k in ('step_counts', 'step_counts_undecided', 'step_counts_complete') if k in out}}
        self.out = out
        self.pids = [r['patient_id'] for r in self.main['results']]

    def ask(self, keep):
        return {r['patient_id']: r for r in ts.Scripted(self.table).run(
            {'steps': [{'id': s} for s in sorted(keep)]}, None, self.pids)}

    def check(self, served=None):
        return m.check_structure(self.spec, self.main, served or self.served, self.ask)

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
        self.assertIn('a stopped lattice is never complete', {c for c, _, _ in w.check(served)[0]})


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

            def match(self, spec, partial=False):
                return {**w.served, 'partial_ms': 1} if partial else w.main

        case = {'name': 'sweep: a', 'query': w.spec['query'], 'conditions': None, 'windows': {}, 'index': w.spec['index']}
        out = m.census_of([('page', Fake(), [case, {**case, 'name': 'tree | coded only', 'conditions': {'exclude_kinds': ['mention']}}])])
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

    def test_the_flag_is_a_boolean(self):
        import store_trajectory
        spec = m.spec_of(self.graph('stated'))
        with self.assertRaises(store_trajectory.RequestError):
            self.served.store.match({**spec, 'partial': 1})


if __name__ == '__main__':
    unittest.main()
