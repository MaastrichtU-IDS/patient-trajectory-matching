"""W5's rule tool (`tools/w5_measure.py`): the ruled seeds and labels untouched and refused in development mode (and the spent blocks
and labels of D61, the reserve and W4 refused in every mode), every planted miss registered and restored, `random_case`'s stream
pinned (group W reproduces only if it is unchanged), `EXPECTED_EXIT` pinned against W4's regeneration rows, W5's VOLATILE (W4's
plus group W) and the B2 comparison shown able to fail, the rerun and development command tables checked against each tool's own
argparse, the C1 predictions and hand-made refusals, U3's bar arithmetic, the speed rule's load refusal, classes and paired
demonstration, the M1 block, and the evaluator's independence (it imports none of the code under test by statement). Synthetic
data only; nothing here runs a ruled seed or label, `regenerate` against `verification/`, or a timed run (their subprocesses are
replaced). Tests that need W5's engine (`trajectory_graph.ended_steps`) skip before it exists; those that read the generated
cohort skip without it, and CI runs them after generating it."""
import argparse
from collections import Counter
import hashlib
import io
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import w4_measure as w4  # noqa: E402
import w5_measure as wm  # noqa: E402

NODE = os.environ.get('NODE') or wm.NODE_DEFAULT
COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'     # generated, not committed (execution-store.yml makes it)
needs_cohort = unittest.skipUnless(COHORT.is_file(), 'the generated cohort is needed (python demos/mockups/synthetic/generate.py)')


def w5_engine():
    from patterns import trajectory_graph as tg
    return hasattr(tg, 'ended_steps')


needs_w5 = unittest.skipUnless(w5_engine(), 'needs W5\'s engine (trajectory_graph.ended_steps)')


def have_node():
    try:
        subprocess.run([NODE, '--version'], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def page_has_w5():
    text = (ROOT / 'demos/mockups/trajectory/app.js').read_text(encoding='utf-8')
    return 'fromPoint' in text and 'lasts' in text


needs_w5_page = unittest.skipUnless(page_has_w5(), 'needs W5\'s page (edges with fromPoint, medicine steps with lasts)')


class SeedTests(unittest.TestCase):
    def test_the_ruled_seeds_and_labels(self):
        self.assertEqual((wm.RULED_SEEDS[0], wm.RULED_SEEDS[-1], len(wm.RULED_SEEDS)), (8001, 8030, 30))
        self.assertEqual((wm.RULED_EXTENSION[0], wm.RULED_EXTENSION[-1]), (8031, 8060))
        self.assertEqual(wm.RULED_LABELS, ('w5-rule', 'w5-defects-rule', 'w5-stress-rule'))
        self.assertEqual((wm.DEV_LABEL, wm.DEV_STRESS_LABEL), ('w5-dev', 'w5-stress-dev'))
        self.assertEqual(wm.cohorts_of(wm.DEV_COHORTS), ['page', 4601, 5201, 5202, 5203])
        self.assertFalse(any(wm.is_ruled_seed(c) or wm.is_spent_seed(c) for c in wm.cohorts_of(wm.DEV_COHORTS)))

    def test_ruled_seeds_are_unused(self):
        """8001-8060 are disjoint from every spent or reserved block (the earlier tools' constants and W4's list), and neither they
        (beside the word seed) nor the three ruled labels occur in `verification/`, `docs/`, `tools/`, `patterns/`, `demos/` or
        `.github/` outside this tool, its test, the two lines that record the range (the decision log and the roadmap) and W5's own
        reports (written by the ruled run only)."""
        import d61_measure as d61
        import e0c_measure as e0c
        import e0d_measure as e0d
        import e3d_measure as e3d
        mine = set(range(8001, 8061))
        spent = [{4601}, set(range(5001, 5401)), set(range(5501, 5621)), set(range(6303, 6331)), set(range(6401, 6431)),
                 set(range(6501, 6631)), set(range(6701, 6831)), set(range(6901, 6961)), set(range(7001, 7031)),
                 set(e3d.ARM_SEEDS) | set(e3d.ARM_EXTEND), set(range(7201, 7261)), *[set(r) for r in e0c.RULED_RANGES],
                 set(e0d.ARM_SEEDS) | set(e0d.ARM_EXTEND), set(d61.RULED_SEEDS), set(range(7601, 7661)), set(range(7801, 7861)),
                 set(w4.RULED_SEEDS) | set(w4.RULED_EXTENSION), set(range(8301, 8313))]
        for block in spent:
            self.assertFalse(mine & block)
        pattern = re.compile(r'(?<![0-9A-Za-z])(80[0-5]\d|8060)(?![0-9A-Za-z])')
        allowed = {'tools/w5_measure.py', 'tools/test_w5_measure.py', 'docs/decisions/engine-increment-log.md', 'docs/roadmap.md',
                   *wm.REPORTS.values()}
        found = {}
        for folder in ('verification', 'docs', 'tools', 'patterns', 'demos', '.github'):
            for path in sorted((ROOT / folder).rglob('*')):
                rel = path.relative_to(ROOT).as_posix()
                if (not path.is_file() or rel in allowed or 'node_modules' in path.parts or '__pycache__' in path.parts
                        or path.suffix not in ('.py', '.json', '.md', '.cjs', '.js', '.txt', '.html', '.sh', '.yml', '.yaml')):
                    continue
                try:
                    text = path.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    continue
                for line in text.splitlines():
                    if (re.search('seed', line, re.I) and pattern.search(line)) or any(label in line for label in wm.RULED_LABELS):
                        found.setdefault(rel, []).append(line.strip()[:80])
        self.assertEqual(found, {})

    def test_the_spent_blocks_and_labels_are_refused_in_every_mode(self):
        import d61_measure as d61
        blocks, labels = wm._spent()
        for seed in (d61.RULED_SEEDS[0], d61.RULED_SEEDS[-1], 7801, 7860, w4.RULED_SEEDS[0], w4.RULED_EXTENSION[-1]):
            for ruled in (False, True):
                with self.subTest(seed=seed, ruled=ruled), self.assertRaises(SystemExit):
                    wm.check_cohorts([seed], ruled)
        for label in (*d61.RULED_LABELS, *w4.RULED_LABELS):
            for ruled in (False, True):
                with self.subTest(label=label, ruled=ruled), self.assertRaises(SystemExit):
                    wm.check_label(label, ruled)
        self.assertEqual(wm.check_cohorts([8001], True), [8001])
        self.assertEqual(wm.check_label('w5-stress-rule', True, ('w5-stress-rule',)), 'w5-stress-rule')
        with self.assertRaises(SystemExit):
            wm.check_label('w5-rule', True, ('w5-stress-rule',))
        with self.assertRaises(SystemExit):
            wm.check_label('w5-dev', True)

    def test_a_ruled_seed_label_or_output_needs_the_ruled_flag(self):
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'load_cohorts', never), mock.patch.object(wm, 'worlds_of', never), \
                mock.patch.object(wm, 'reference_of', never), mock.patch.object(wm, 'differential_cohort', never), \
                mock.patch.object(wm, 'stress_of', never), mock.patch.object(wm, 'during_pairs', never), \
                mock.patch.object(wm, 'extend_while_short', never), mock.patch('sys.stderr', io.StringIO()):
            for argv in (['served', '--cohorts', '8001', '--output', 'x'], ['served', '--cohorts', 'page,8060', '--output', 'x'],
                         ['pruning', '--cohorts', '8010', '--output', 'x'],
                         ['coverage', '--cohorts', 'page', '--extension', '8031-8032', '--output', 'x'],
                         ['metamorphic', '--cohorts', '8030', '--output', 'x'], ['differential', '--cohorts', '8005', '--output', 'x'],
                         ['census', '--cohorts', '8001', '--output', 'x'], ['unchanged', '--cohorts', '8001', '--output', 'x'],
                         ['unresolved', '--cohorts', '8001', '--output', 'x'], ['unresolved', '--ruled', '--output', 'x'],
                         ['worlds', '--label', 'w5-rule', '--output', 'x'], ['reference', '--label', 'w5-defects-rule', '--output', 'x'],
                         ['stress', '--label', 'w5-stress-rule', '--output', 'x'], ['stress', '--ruled', '--label', 'w5-rule', '--output', 'x'],
                         ['metamorphic', '--label', 'w5-rule', '--output', 'x'],
                         ['defects', '--label', 'w5-defects-rule', '--output', 'x'], ['defects', '--cohorts', '8050', '--output', 'x'],
                         ['defects', '--ruled', '--label', 'w5-rule', '--output', 'x'],
                         ['worlds', '--ruled', '--label', 'w5-dev', '--output', 'x'],
                         ['regenerate', '--group', 'A', '--output', 'x'], ['regenerate', '--ruled', '--group', 'B', '--output', 'x']):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    wm.main(argv)

    def test_the_values_fixed_at_stop_2_and_stop_5_are_needed_for_a_ruled_run(self):
        """U3's development counts and L2's k_g are frozen before measuring; until then the ruled stress and speed runs refuse."""
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'stress_of', never), mock.patch.object(wm, 'U3_DEV_COUNTS', None), \
                mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            wm.main(['stress', '--ruled', '--label', 'w5-stress-rule', '--output', 'x'])
        with mock.patch.object(wm, 'l2_entries', never), mock.patch.object(wm, 'K_G', None), \
                mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            wm.main(['speed', '--ruled'])

    def test_u3_s_frozen_counts_are_stop_2_s(self):
        # review-rules 7: the 48 barred cells of ~/ptm-local/w5/core/stop2_u3.json, keys converted (the values pinned here too, so
        # that the test runs in CI without the file)
        barred = [f'{n} | n={k} | budget {b}' for n in wm.STRESS_SHAPES if n.startswith('W5 ') for k in wm.STRESS_NS
                  for b in wm.STRESS_BUDGETS]
        self.assertEqual(sorted(wm.U3_DEV_COUNTS), sorted(barred))
        cyclic = 'W5 cycle: B while A, C starts after A stops and before B+60'
        self.assertEqual({k: v for k, v in wm.U3_DEV_COUNTS.items() if v},
                         {f'{cyclic} | n=40 | budget 1000': 14, f'{cyclic} | n=80 | budget 1000': 12})
        stop2 = Path.home() / 'ptm-local/w5/core/stop2_u3.json'
        if stop2.is_file():
            cells = json.loads(stop2.read_text())['cells']
            for key, v in cells.items():
                if v.get('barred'):
                    n, shape, budget = [x.strip() for x in key.split('|')]
                    mine = f'{shape} | {n} | {budget}'
                    self.assertEqual(wm.U3_DEV_COUNTS[mine], v['budget_unresolved'], key)
                    self.assertEqual(wm.cell_bar(v['budget_unresolved'])[1], v['fails_at'], key)

    def test_a_ruled_run_takes_the_ruled_cohorts_and_writes_its_own_path_only(self):
        # review-rules 10
        with self.assertRaises(SystemExit):
            wm.check_cohorts(wm.cohorts_of('page,4601,5201-5203'), ruled=True)
        self.assertEqual(wm.check_cohorts(wm.cohorts_of('page,8001-8030'), ruled=True)[-1], 8030)
        with self.assertRaises(SystemExit):
            wm.check_extension(wm.cohorts_of('8021-8030'), ruled=True)
        self.assertEqual(len(wm.check_extension(wm.cohorts_of('8031-8060'), ruled=True)), 30)
        args = argparse.Namespace(output=str(ROOT / 'verification/w5-census-report.json'), ruled=True)
        with self.assertRaises(SystemExit):
            wm.output_for(args, 'served')
        self.assertTrue(wm.output_for(argparse.Namespace(output=str(ROOT / wm.REPORTS['served']), ruled=True), 'served'))
        with self.assertRaises(SystemExit):
            wm.main(['served', '--ruled', '--output', str(ROOT / wm.REPORTS['served'])])      # the development cohorts by default

    def test_only_the_ruled_run_writes_under_verification(self):
        args = argparse.Namespace(output=str(ROOT / 'verification/w5-served-report.json'), ruled=False)
        with self.assertRaises(SystemExit):
            wm.output_for(args, 'served')
        with self.assertRaises(SystemExit):
            wm.output_for(argparse.Namespace(output=None, ruled=False), 'served')
        self.assertEqual(wm.output_for(argparse.Namespace(output=None, ruled=True), 'served'), str(ROOT / wm.REPORTS['served']))
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            wm.main(['dev_run', '--code-root', tmp, '--out-dir', str(ROOT / 'verification/x'), '--group', 'D'])

    def test_the_reports_are_the_thirteen_the_scope_allows(self):
        import d61_measure as d61
        self.assertEqual(len(wm.REPORTS), 13)
        self.assertNotIn('unresolved', wm.REPORTS)       # U1 and U2 are in the census report
        if hasattr(d61, 'W5_REPORTS'):
            self.assertEqual(sorted(wm.REPORTS.values()), sorted(d61.W5_REPORTS))


class StreamTests(unittest.TestCase):
    RANDOM_CASE_DIGEST = 'b71f943e8e7ba7e0b072c228d9497d0cc842c0b5d5f39cd458e51e440d6ab17e'    # computed at 41eb70b

    def test_the_coupled_shape_is_drawn_and_recognised(self):
        # Review-core-1 finding 3: an ordered plain step beside an `any` end-read step of its concept, their starts overlapping.
        q = {'steps': [{'id': 'A', 'concept': 'y', 'occurrence': 'first'}, {'id': 'B', 'concept': 'y', 'occurrence': 'any'}],
             'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'to_point': 'end'}], 'relaxations': []}
        self.assertTrue(wm.coupled_shape(q))
        self.assertFalse(wm.coupled_shape({**q, 'steps': [q['steps'][0], {**q['steps'][1], 'concept': 'x'}]}))
        p = {'events': [{'id': 'e0', 'concepts': ['y', 'any'], 'start': [1, 1]}, {'id': 'e1', 'concepts': ['y', 'any'], 'start': [50, 52]}]}
        out = wm.overlap_starts(random.Random(1), p, 'y')
        (a, b) = sorted(out['events'], key=lambda e: 'end' not in e)
        self.assertLessEqual(b['start'][0], a['start'][1])
        self.assertGreater(a['end'][0], max(a['start'][1], b['start'][1]))
        self.assertNotIn('end', p['events'][0])                                    # the patient given is not changed
        shared = {'events': [{**p['events'][0], 'start_var': 'e1.s'}, p['events'][1]]}
        self.assertEqual(wm.overlap_starts(random.Random(1), shared, 'y'), shared)
        drawn = Counter(wm.coupled_shape(wm.s1_case(random.Random(f'w5-dev-shape-{k}'))[0]) for k in range(400))
        self.assertGreater(drawn[True], 40)

    def test_random_case_stream_unchanged(self):
        """Plan 3.2 (finding 9): group W's w4-reference and w4-worlds reproduce only if `random_case`'s output and stream use are
        unchanged; W5 draws after it (`with_w5`). 50 fixed seeds x the three shapes, each case and the next draw digested."""
        from patterns import test_trajectory_graph as T
        h = hashlib.sha256()
        for seed in range(50):
            for shape in ('chain', 'tree', 'graph'):
                rng = random.Random(f'w5-stream-{seed}')
                q, p = T.random_case(rng, shape, True)
                h.update(json.dumps([q, p, rng.random()], sort_keys=True, default=str).encode())
        self.assertEqual(h.hexdigest(), self.RANDOM_CASE_DIGEST)

    def test_s1_draws_random_case_first_and_w5_after_from_the_same_stream(self):
        from patterns import test_trajectory_graph as T
        seen = []
        real = T.random_case

        def spy(rng, shape, intervals):
            seen.append(rng.getstate())
            return real(rng, shape, intervals)
        rng = random.Random('w5-s1-order')
        with mock.patch.object(T, 'random_case', spy):
            q, p = wm.s1_case(rng)
        want = random.Random('w5-s1-order')
        shape = want.choice(('chain', 'tree', 'graph'))           # the shape, as W4's S1 draws it, then `random_case` unchanged
        self.assertEqual(seen, [want.getstate()])
        q0, p0 = real(want, shape, True)
        self.assertEqual([s['id'] for s in q['steps']], [s['id'] for s in q0['steps']])
        self.assertEqual([r['id'] for r in q['relations']][:len(q0['relations'])], [r['id'] for r in q0['relations']])


class PlantTests(unittest.TestCase):
    def test_every_plant_names_rules_that_exist_and_restores_what_it_patched(self):
        from patterns import execution_store as es
        from patterns import trajectory_graph as tg
        from patterns import store_conditions as sc
        from patterns import store_partial as sp
        import index_simplify
        watched = [(es, n) for n in ('with_alternative_names', 'engine_query', '_load_events', '_comparability', '_excluded_starts',
                                     'match_context', 'compile_alternatives', '_prune', '_prune_plan', '_SUMMARY', '_step_concepts',
                                     'derive_patient')] + \
                  [(tg, n) for n in ('compile_constraints', 'ended_steps', 'certain', 'applied', 'PreparedQuery', 'match_prepared')] + \
                  [(index_simplify, n) for n in ('simplify', '_ended')] + [(sc, 'match')] + \
                  [(sp, n) for n in ('anchor_identical', 'restrict', '_DEFECT')]
        before = [getattr(m, n, None) for m, n in watched]
        rules = set(wm.COMMANDS)
        unavailable = {}
        for name, (what, running, must) in wm.PLANTS.items():
            with self.subTest(plant=name):
                self.assertTrue(what)
                self.assertTrue(set(running) <= rules, running)
                self.assertTrue(set(must) <= set(running), (must, running))
                if name != 'page_stop_as_start':        # the page plant is a node preload, put in force by `census`
                    try:
                        with wm.planted(name):
                            pass
                    except (SystemExit, AttributeError) as error:
                        unavailable[name] = str(error)[:120]
                self.assertEqual([getattr(m, n, None) for m, n in watched], before)
        if w5_engine():
            self.assertEqual(unavailable, {})        # every plant patches a name W5's code has

    def test_a_plant_runs_only_under_a_rule_that_runs_it(self):
        ns = argparse.Namespace(plant='coverage_by_name', any_rule=False)
        self.assertEqual(wm.plant_of(ns, 'coverage'), 'coverage_by_name')
        with self.assertRaises(SystemExit):
            wm.plant_of(ns, 'served')
        self.assertEqual(wm.plant_of(argparse.Namespace(plant='coverage_by_name', any_rule=True), 'served'), 'coverage_by_name')

    def test_the_plan_s_planted_misses_are_all_registered(self):
        plan = {'reference': ('end_as_start', 'points_kept', 'duration_ignored', 'end_low_from_start', 'coupled_ignores_ended'),
                'served': ('ended_name_on_points', 'ended_name_not_loaded', 'prune_name_unmapped', 'widening_name_unmapped',
                           'simplify_drops_end_relation', 'merge_into_ended', 'partial_drops_restriction'),
                'pruning': ('end_gap_sense_flipped', 'end_low_from_end_high'), 'coverage': ('coverage_by_name', 'exclusions_by_name'),
                'worlds': ('anchor_identical_ended', 'simplify_drops_end_relation', 'merge_into_ended'),
                'metamorphic': ('explicit_start_as_end', 'duration_max_open', 'min_zero_strict', 'during_twin_off_by_grace'),
                'differential': ('coupling_without_ended_name', 'witness_family_unnamed'),
                'unresolved': ('search_budget_one', 'order_certain_never'), 'stress': ('search_budget_tenth',),
                'unchanged': ('ended_always', 'during_reads_as_ended', 'context_key_always'),
                'census': ('ended_name_on_points', 'page_stop_as_start'), 'speed': ('end_path_slowed',)}
        pairs = 0
        for rule, names in plan.items():
            for name in names:
                with self.subTest(rule=rule, plant=name):
                    self.assertIn(rule, wm.PLANTS[name][1])
                    pairs += 1
        self.assertEqual(pairs, 34)                        # plan 5.D's 34, review-core-1 finding 3's S1 one, less C1's simplify run
        self.assertIn('census', wm.PLANTS['ended_name_on_points'][2])        # review-rules 9: C1 must catch it
        self.assertEqual(wm.PLANTS['coupled_ignores_ended'][1:], (('reference',), ('reference',)))   # S4 not relied on (1 in 8,000)
        self.assertIn('worlds', wm.PLANTS['anchor_identical_ended'][2])       # "must fail S4"
        self.assertEqual(set(wm.PLANTS), {n for names in plan.values() for n in names})

    def test_end_path_slowed_runs_the_match_three_times_and_only_when_a_request_reads_an_end(self):
        import importlib
        sc = importlib.import_module('patterns.store_conditions')
        calls = []
        with mock.patch.object(sc, 'match', lambda store, query, *a, **k: calls.append(1) or 'answer'):
            with wm.planted('end_path_slowed'):
                self.assertEqual(sc.match(None, {'steps': [{'id': 'A', 'concept': 'a', 'duration': {'min': 0}}], 'relations': []}),
                                 'answer')
                self.assertEqual(len(calls), 3)
                calls.clear()
                sc.match(None, {'steps': [{'id': 'A', 'concept': 'a'}], 'relations': []})
                self.assertEqual(len(calls), 1)

    def test_the_page_plant_needs_its_swaps_and_proves_it_applied(self):
        self.assertIn('W5_PLANT_MARKER', wm.PAGE_STOP_AS_START)
        if not page_has_w5():
            return
        text = (ROOT / 'demos/mockups/trajectory/app.js').read_text(encoding='utf-8')
        self.assertTrue(wm.PAGE_STOP_AS_START_SWAPS, 'page_stop_as_start: write its swaps against the page\'s compile')
        for a, _ in wm.PAGE_STOP_AS_START_SWAPS:
            self.assertGreaterEqual(text.count(a), 1, a)


class EvaluatorReadingTests(unittest.TestCase):
    def q(self, steps, relations):
        return {'profile': 'trajectory-graph-1.0', 'steps': steps, 'relations': relations}

    def test_end_read_steps_as_the_evaluator_reads_them(self):
        steps = [{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}, {'id': 'C', 'concept': 'z', 'duration': {'min': 0}}]
        q = self.q(steps, [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'from_point': 'end', 'to_point': 'start'},
                           {'id': 'd', 'kind': 'during', 'from': 'B', 'to': 'C'},
                           {'id': 's', 'kind': 'after', 'from': 'START', 'to': 'B', 'from_point': 'start'}])
        self.assertEqual(wm.ended_of(q), {'A', 'C'})            # explicit start reads no end; during makes none end-read
        self.assertEqual(wm.ended_of(self.q(steps[:2], [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B'}])), set())
        self.assertTrue(wm.has_end_point(q) and wm.has_duration(q))
        twin = wm.start_twin(q)
        self.assertEqual(wm.ended_of(twin), set())
        self.assertFalse(wm.has_duration(twin))
        wt = self.q(steps[:2], [{'id': 'a', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                                {'id': 'b', 'kind': 'after', 'from': 'A', 'to': 'B', 'max': 0, 'from_point': 'end'}])
        self.assertEqual(wm.while_taking_pairs(wt), {frozenset('AB')})
        explicit = wm.with_explicit_starts(self.q(steps[:2], [{'id': 'a', 'kind': 'after', 'from': 'START', 'to': 'A', 'min': 0}]))
        self.assertEqual(explicit['relations'][0], {'id': 'a', 'kind': 'after', 'from': 'START', 'to': 'A', 'min': 0,
                                                    'from_point': 'start', 'to_point': 'start'})

    def test_l2_classes_by_precedence(self):
        A = {'id': 'A', 'concept': 'x'}
        end = {'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, 'from_point': 'end'}
        spec = lambda steps, rels, **k: {'query': self.q(steps, rels), **k}      # noqa: E731
        B = {'id': 'B', 'concept': 'y'}
        self.assertEqual(wm.class_of({'spec': spec([A, B], [end]), 'partial': False}), 'plain end point')
        self.assertEqual(wm.class_of({'spec': spec([{**A, 'duration': {'max': 5}}, B], []), 'partial': False}), 'duration')
        self.assertEqual(wm.class_of({'spec': spec([A, B], [end, {**end, 'id': 's', 'from_point': 'start'}]), 'partial': False}),
                         'while taking via ends')
        self.assertEqual(wm.class_of({'spec': spec([{**A, 'occurrence': 'first'}, B], [end]), 'partial': False}), 'first/last end-read')
        self.assertEqual(wm.class_of({'spec': spec([A, B], [end], index={'start': None}), 'partial': False}), 'index window')
        self.assertEqual(wm.class_of({'spec': spec([A, B], [end], index={'start': None}), 'partial': True}), 'partial: true')


class VolatileTests(unittest.TestCase):
    def test_w5_volatile_keeps_w4_s_entries_and_adds_group_w(self):
        for name, paths in w4.W4_VOLATILE.items():
            for path in paths:
                self.assertIn(tuple(path), [tuple(x) for x in wm.W5_VOLATILE[name]])
        self.assertEqual(wm.classify('w4-unchanged', '/base/commit')[0], 'volatile')
        self.assertEqual(wm.classify('w4-unchanged', '/base/root')[0], 'volatile')
        self.assertEqual(wm.classify('w4-served', '/seconds')[0], 'volatile')
        self.assertEqual(wm.classify('w4-served', '/artifacts/patterns/trajectory_graph.py')[0], 'timing')
        self.assertEqual(wm.classify('w4-served', '/tally/decided patient-results')[0], 'not in the table')
        self.assertEqual(wm.classify('w4-unchanged', '/own_budget/requests')[0], 'not in the table')
        self.assertEqual(wm.classify('e3d-arms', '/per_seed/5201/snapshots/K')[0], 'volatile')
        self.assertEqual(wm.classify('e1a-mention-layer', '/base')[0], 'volatile')

    def test_one_changed_leaf_of_a_group_w_report_fails(self):
        old = {'tally': {'decided': 5}, 'base': {'commit': 'a', 'root': '/x'}, 'seconds': 3, 'artifacts': {'f': '1'}}
        new = {'tally': {'decided': 5}, 'base': {'commit': 'b', 'root': '/y'}, 'seconds': 9, 'artifacts': {'f': '2'}}
        self.assertEqual(wm.w5_regeneration_equal(old, new, 'w4-unchanged')[:2], (True, []))
        moved = json.loads(json.dumps(new))
        moved['tally']['decided'] = 6
        self.assertEqual(wm.w5_regeneration_equal(old, moved, 'w4-unchanged')[:2], (False, ['/tally/decided']))
        self.assertEqual(wm.w5_regeneration_equal(old, new, 'w4-served')[:2], (False, ['/base/commit', '/base/root']))

    def test_expected_exit_is_pinned_against_w4_s_regeneration_rows(self):
        """Plan 3.2 (finding 7): every row of W4's regeneration report with `results_equal` true expects that row's exit code (its
        `met` is not read), but for execution-store-mimic-demo: W4's rerun exited 2 in 0 s on a wrong --mimic-input (the copy's
        parent, not its icu/ folder) and wrote nothing, so its exit is no figure of the tool; W5 expects 0 there and checks the
        folder first."""
        rows = json.loads((ROOT / 'verification/w4-regeneration-report.json').read_text())['reports']
        expected = wm._expected_exit()
        for name, row in rows.items():
            if not row['results_equal'] or name == 'execution-store-mimic-demo':
                continue
            with self.subTest(name=name):
                self.assertEqual(expected.get(name, 0), row['exit_code'])
        self.assertEqual(rows['execution-store-mimic-demo']['seconds'], 0)
        self.assertEqual(expected.get('execution-store-mimic-demo', 0), 0)
        self.assertEqual({k: v for k, v in expected.items() if v}, {'e0c-defects': 1, 'e1b-extraction': 1, 'e1b2-extraction': 1})

    def test_the_frozen_reports(self):
        frozen = wm._frozen()
        for k in ('speed', 'defects', 'census', 'regeneration'):
            self.assertIn(f'verification/w4-{k}-report.json', frozen)
        for path in frozen:
            self.assertTrue((ROOT / path).is_file(), path)

    def test_a_stub_tool_writing_one_changed_leaf_fails_b2(self):
        """B2's planted miss: `regenerate` with its command table replaced by a stub that writes the committed report with one leaf
        changed reports the report unmet, and the run fails (no origin/main needed: the merge base is replaced)."""
        committed = {'tally': {'exact': 3}, 'seconds': 1}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'stub-report.json'

            def stub(tool, argv, env, cwd, node, fields):
                Path(fields['path']).write_text(json.dumps({'tally': {'exact': 4}, 'seconds': 2}))
                return 0, 0
            table = {'w4-served': ('W', 'python', [], str(target))}
            args = wm.parser().parse_args(['regenerate', '--group', 'W', '--ruled', '--output', str(Path(tmp) / 'b2.json')])
            import d61_measure as d61
            with mock.patch.object(wm, 'reruns', lambda groups: table), mock.patch.object(w4, 'run_command', stub), \
                    mock.patch.object(w4, 'committed_of', lambda base, path: committed if path == str(target) else None), \
                    mock.patch.object(wm, 'ROOT', Path(tmp)), mock.patch('sys.stderr', io.StringIO()), \
                    mock.patch.object(d61, 'merge_base', lambda: ('0' * 40, None)):
                report = wm.regenerate(args)
            row = report['reports']['w4-served']
            self.assertEqual((row['met'], row['differences']), (False, ['/tally/exact']))
            self.assertGreater(report['failure_total'], 0)

    def test_group_g_takes_the_copy_s_icu_folder_and_never_local_mimic(self):
        import d61_measure as d61
        with mock.patch.object(d61, 'merge_base', lambda: ('0' * 40, None)), mock.patch('sys.stderr', io.StringIO()):
            for folder in ('/tmp/mimic-demo', str(ROOT / 'data/local-mimic/icu')):
                args = wm.parser().parse_args(['regenerate', '--group', 'G', '--ruled', '--mimic-input', folder, '--output', '/tmp/x.json'])
                with self.subTest(folder=folder), self.assertRaises(SystemExit):
                    wm.regenerate(args)

    def test_volatile_diff_lists_every_leaf_and_names_the_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            a.mkdir()
            b.mkdir()
            (a / 'w4-unchanged.json').write_text(json.dumps({'base': {'commit': 'x'}, 'requests': 1, 'seconds': 1}))
            (b / 'w4-unchanged.json').write_text(json.dumps({'base': {'commit': 'y'}, 'requests': 2, 'seconds': 2}))
            with mock.patch('sys.stdout', io.StringIO()):
                report = wm.volatile_diff(argparse.Namespace(a=str(a), b=str(b), name=None, output=None))
            rows = report['reports']['w4-unchanged']
            self.assertEqual(rows['not in the table'], ['/requests'])
            self.assertEqual([r[0] for r in rows['volatile']], ['/base/commit', '/seconds'])
            self.assertEqual(report['not_in_the_table'], 1)


def argparse_accepts(module_main, argv):
    """Whether a tool's own argparse accepts `argv` (parsed, then stopped before the tool runs)."""
    class Parsed(Exception):
        pass
    real = argparse.ArgumentParser.parse_args

    def parse(self, args=None, namespace=None):
        real(self, args, namespace)
        raise Parsed
    with mock.patch.object(argparse.ArgumentParser, 'parse_args', parse), mock.patch('sys.stderr', io.StringIO()):
        try:
            module_main(argv)
        except Parsed:
            return True
        except SystemExit:
            return False
    return False


class CommandTableTests(unittest.TestCase):
    FIELDS = {'path': '/tmp/x.json', 'work': '/tmp/w', 'mimic': '/tmp/m', 'lexicons': '/tmp/l', 'saved': '/tmp/s', 'node': 'node',
              'python': sys.executable}

    def check(self, argv):
        import importlib
        argv = [a.format(**self.FIELDS) for a in argv]
        main = importlib.import_module(Path(argv[0]).stem).main
        self.assertTrue(argparse_accepts(main, argv[1:]), argv)

    def test_group_w_is_w4_s_job_argv_against_w4_s_argparse(self):
        seeds = f'{w4.RULED_SEEDS[0]}-{w4.RULED_SEEDS[-1]}'
        extension = f'{w4.RULED_EXTENSION[0]}-{w4.RULED_EXTENSION[-1]}'
        self.assertEqual(sorted(wm.GROUP_W), sorted(f'w4-{k}' for k in ('reference', 'served', 'coverage', 'metamorphic',
                                                                         'differential', 'worlds', 'unchanged')))
        for name, (group, tool, argv, path) in wm.GROUP_W.items():
            with self.subTest(name=name):
                self.assertEqual((group, tool, argv[0], path), ('W', wm.PY, 'tools/w4_measure.py', w4.REPORTS[name[3:]]))
                self.assertIn('--ruled', argv)
                self.check(argv)
        self.assertEqual(wm.GROUP_W['w4-reference'][2][1:7], ['reference', '--ruled', '--label', w4.RULED_LABEL, '--cases', '20000'])
        self.assertEqual(wm.GROUP_W['w4-served'][2][1:7], ['served', '--ruled', '--cohorts', f'page,{seeds}', '--extension', extension])
        self.assertEqual(wm.GROUP_W['w4-worlds'][2][1:7], ['worlds', '--ruled', '--label', w4.RULED_LABEL, '--cases', '12000'])
        self.assertNotIn('--extension', wm.GROUP_W['w4-metamorphic'][2])
        self.assertNotIn('--extension', wm.GROUP_W['w4-unchanged'][2])

    def test_group_w_development_commands_against_w4_s_argparse(self):
        for name, (group, tool, argv, env) in wm.DEV_COMMANDS.items():
            if group == 'W':
                with self.subTest(name=name):
                    self.check(argv)
        self.assertEqual({n for n, v in wm.DEV_COMMANDS.items() if v[0] == 'W'}, set(wm.GROUP_W))

    def test_the_groups_cover_the_reruns(self):
        everything = wm.reruns(wm.GROUPS)
        self.assertEqual(len(everything), 27 + 2 + 1 + 4 + 1 + 1 + 7)     # plan 3.2: 48 reruns less group B's five
        for name in everything:
            self.assertIn(name, set(wm.DEV_COMMANDS) | {'execution-store-mimic-demo'})

    def test_this_tool_s_commands_parse(self):
        p = wm.parser()
        for argv in (['reference', '--ruled', '--label', 'w5-rule', '--cases', '60000'],
                     ['served', '--ruled', '--cohorts', 'page,8001-8030', '--extension', '8031-8060'],
                     ['pruning', '--ruled', '--cohorts', 'page,8001-8010'], ['worlds', '--ruled', '--label', 'w5-rule', '--partial-cases', '200'],
                     ['stress', '--ruled', '--label', 'w5-stress-rule'], ['defects', '--ruled', '--label', 'w5-defects-rule',
                                                                          '--cohorts', 'page,8001-8003'],
                     ['speed', '--ruled'], ['census', '--ruled', '--cohorts', 'page,8001-8030'], ['scope', '--output', 'x'],
                     ['regenerate', '--ruled', '--group', 'A,C,D,E,H,W']):
            with self.subTest(argv=argv):
                self.assertEqual(p.parse_args(argv).command, argv[0])
        self.assertEqual(set(wm.COMMANDS), {'reference', 'served', 'pruning', 'coverage', 'worlds', 'metamorphic', 'differential',
                                            'unresolved', 'stress', 'unchanged', 'census', 'speed', 'regenerate', 'dev_run',
                                            'volatile_diff', 'scope', 'defects'})


class CensusTests(unittest.TestCase):
    W = {'P1': {'start': 0, 'end': 100}}

    def spec(self, steps, relations=(), conditions=None, index=None):
        out = {'query': {'profile': 'trajectory-graph-1.0', 'steps': steps, 'relations': list(relations), 'relaxations': []},
               'windows': self.W}
        if conditions is not None:
            out['conditions'] = conditions
        if index is not None:
            out['index'] = index
        return out

    def test_predicted(self):
        A, M = {'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': 'carbamazepine'}
        end = {'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0, 'from_point': 'end'}
        self.assertIsNone(wm.predicted(self.spec([A, M], [end])))
        self.assertIsNone(wm.predicted(self.spec([A, {**M, 'duration': {'min': 0}}])))
        self.assertEqual(wm.predicted(self.spec([A, M], [{**end, 'from_point': 'middle'}])), 'INVALID_RELATION_POINT')
        self.assertEqual(wm.predicted(self.spec([A, M], [{**end, 'from': 'START'}])), 'POINT_ON_ANCHOR')
        self.assertIsNone(wm.predicted(self.spec([A, M], [{**end, 'from': 'START', 'from_point': 'start'}])))
        self.assertEqual(wm.predicted(self.spec([A, M], [{'id': 'd', 'kind': 'during', 'from': 'M', 'to': 'A', 'from_point': 'end'}])),
                         'INVALID_RELATION_FIELDS')
        for bad in ({}, {'min': 5, 'max': 2}, {'min': -1}, {'low': 1}):
            self.assertEqual(wm.predicted(self.spec([A, {**M, 'duration': bad}])), 'INVALID_DURATION', bad)
        self.assertEqual(wm.predicted(self.spec([A, {**M, 'duration': {'min': 1.5}}])), 'TIME_MUST_BE_WHOLE_MINUTES')
        cond = lambda raw: {'profile': 'execution-store-conditions-1.1', 'steps': {'M': raw}}     # noqa: E731
        self.assertEqual(wm.predicted(self.spec([A, M], [end], cond({'unit': 'kg', 'ge': '1'}))), 'END_ON_CONDITIONED_STEP')
        self.assertEqual(wm.predicted(self.spec([A, M], [end], cond({'occurrence': {'nth': 2}}))), 'NTH_STEP_HAS_NO_END')
        self.assertIsNone(wm.predicted(self.spec([A, M], [end], {'profile': 'execution-store-conditions-1.1',
                                                                 'steps': {'A': {'unit': 'kg', 'ge': '1'}}})))
        self.assertEqual(wm.predicted(self.spec([{'id': 'A', 'concept': 'with-end:seizure'}, M], [end])), 'RESERVED_CONCEPT_PREFIX')
        self.assertIsNone(wm.predicted(self.spec([{'id': 'A', 'concept': 'with-end:seizure'}, M])))     # no end read: W4's reading
        ix = {'rule': 'index_anchor_v1', 'start': {'step': 'M', 'offset': 0}, 'end': None}
        self.assertEqual(wm.predicted(self.spec([A, M], [end], index=ix)), 'INDEX_END_UNSUPPORTED')

    def test_the_hand_made_requests_cover_each_code_and_every_r_cell(self):
        made = wm.handmade({'windows': self.W})
        codes = {want for _, _, _, want in made}
        self.assertEqual(codes, set(wm.REFUSAL_BY))
        cells = {cell for _, cell, _, _ in made if cell}
        want = {(row, col, v) for row in wm.GRID_ROWS for col, vs in wm.GRID_CELLS.items() for v in vs if v.startswith('R:')}
        self.assertEqual(cells, want)
        for name, cell, spec, code in made:
            with self.subTest(name=name):
                self.assertEqual(wm.predicted(spec), code)       # the evaluator's prediction agrees with its own hand-made refusal
        self.assertEqual(set(wm.m1_refusals(self.W)), set(wm.REFUSAL_BY) - {'INVALID_RELATION_FIELDS', 'TIME_MUST_BE_WHOLE_MINUTES'})

    def test_the_feature_removed_twins(self):
        q = {'steps': [{'id': 'A', 'concept': 'x', 'duration': {'min': 0}}, {'id': 'B', 'concept': 'y'}],
             'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'from_point': 'end'}]}
        self.assertEqual(wm.without_points(q)['relations'][0], {'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B'})
        self.assertIn('duration', wm.without_points(q)['steps'][0])
        self.assertNotIn('duration', wm.without_durations(q)['steps'][0])
        self.assertEqual(wm.without_durations(q)['relations'][0]['from_point'], 'end')

    def test_an_unexercised_cell_fails_and_a_cell_needs_its_dependence(self):
        from collections import Counter
        cells, dep = Counter(), Counter()
        for row in wm.GRID_ROWS:
            for col, vs in wm.GRID_CELLS.items():
                for v in vs:
                    cells[(row, col, v)] = 1
                dep[(row, col)] = 1
        grid, unexercised = wm.grid_of(cells, dep, ['page'], True)
        self.assertEqual(unexercised, [])
        dep[('Q23', 'C')] = 0
        cells[('Q24', 'IX', 'R:INDEX_END_UNSUPPORTED@hidden-step')] = 0
        _, unexercised = wm.grid_of(cells, dep, ['page'], False)
        self.assertEqual(unexercised, ['Q23 C A', 'Q23 BR NO@count-step: the page\'s census holds no "count step with an end point" '
                                       'refusal', 'Q24 IX R:INDEX_END_UNSUPPORTED@hidden-step',
                                       'Q24 BR NO@count-step: the page\'s census holds no "count step with an end point" refusal'])

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    @needs_w5_page
    def test_the_census_reads_an_end_in_every_case_and_holds_its_shapes(self):
        got = wm.requests_of(COHORT, NODE, 'census')
        names = [c['name'] for c in got['cases']]
        for t in wm.TEMPLATES_W5:
            self.assertTrue(any(n.startswith(f'{t} template with an end point') for n in names), t)
        for shape in ('blank chain of 6 steps', 'allen meets (preset: same day)', 'allen before', 'switch from', 'lasting at least',
                      'a relation to its stop'):
            self.assertTrue(any(shape in n for n in names), shape)
        self.assertTrue(any(c['index'] for c in got['cases']))
        self.assertTrue(any(n.startswith(wm.COUNT_STEP_REFUSAL) for n in got['rejected']))

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    @needs_w5_page
    def test_the_hosted_shapes_fit_the_hosted_caps_and_the_point_set_has_no_index(self):
        import d61_measure as d61
        hosted = wm.requests_of(COHORT, NODE, 'hosted')['cases']
        self.assertEqual(sorted(c['name'] for c in hosted), sorted(wm.HOSTED_W5))
        for c in hosted:
            self.assertIsNone(w4.hosted_refusal(d61.clamp_budget(d61.spec_of(c), wm.HOSTED_SEARCH_BUDGET)), c['name'])
            self.assertIsNone(wm.predicted(d61.spec_of(c)), c['name'])
        switch = next(c for c in hosted if 'switch' in c['name'])
        concepts = [s['concept'] for s in switch['query']['steps'] if not s['id'].startswith('@')]
        self.assertEqual(len(set(concepts)), len(concepts))      # M1's switch: two different medicines
        point = wm.requests_of(COHORT, NODE, 'point')['cases']
        self.assertTrue(point and not any(c.get('index') for c in point))
        slow = wm.requests_of(COHORT, NODE, 'slow')['cases']
        self.assertTrue(all(wm.while_taking_pairs(c['query']) for c in slow))
        # review-rules 4: every point and slow case has a window its patients are followed to
        for c in point + slow:
            self.assertTrue(any((c.get('windows') or {}).values()), c['name'])
        # review-rules 2: the point set gives every non-partial L2 class real members without an index block
        classes = Counter(wm.class_of({'spec': d61.spec_of(c), 'partial': False}) for c in point)
        for g in ('plain end point', 'duration', 'while taking via ends', 'first/last end-read'):
            self.assertGreaterEqual(classes[g], wm.L2_POINT_PER_CLASS, g)


class StressTests(unittest.TestCase):
    def test_the_plan_s_bar_figures(self):
        """Plan 5 U3: a cell at 0 of 200 fails at 10 or more; the cyclic cells at 14 of 200 fail at 37 or more."""
        self.assertEqual(wm.cell_bar(0)[1], 10)
        self.assertEqual(wm.cell_bar(14)[1], 37)
        p_u, b = wm.cell_bar(0)
        self.assertLessEqual(wm.binomial_tail(200, p_u, b), 0.001)
        self.assertGreater(wm.binomial_tail(200, p_u, b - 1), 0.001)
        self.assertAlmostEqual(wm.clopper_pearson_upper(0, 200), 1 - 0.05 ** (1 / 200), places=6)

    def test_the_shapes_six_barred_and_four_twins(self):
        barred = [n for n in wm.STRESS_SHAPES if n.startswith('W5 ')]
        self.assertEqual((len(barred), len(wm.STRESS_SHAPES) - len(barred)), (6, 4))
        self.assertEqual(len(barred) * len(wm.STRESS_NS) * len(wm.STRESS_BUDGETS), 48)


class SpeedTests(unittest.TestCase):
    @needs_cohort
    def test_a_loaded_machine_refuses_the_run_and_writes_nothing(self):
        never = mock.Mock(side_effect=AssertionError('no child may start'))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'speed.json'
            args = wm.parser().parse_args(['speed', '--output', str(out), '--base', tmp])
            with mock.patch.object(w4, 'alternatives_requests', lambda *a: {'cases': []}), \
                    mock.patch.object(wm, 'l2_entries', lambda node: ([], [], {})), \
                    mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch('sys.stderr', io.StringIO()):
                self.assertEqual(wm.speed(args, child=never, load=lambda: 3.5), wm.SPEED_REFUSED)
            self.assertFalse(out.exists())

    E = [{'name': 'p', 'spec': {'query': {'steps': [{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}],
                                          'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'from_point': 'end'}]}},
          'partial': False},
         {'name': 'd', 'spec': {'query': {'steps': [{'id': 'A', 'concept': 'x', 'duration': {'min': 0}}], 'relations': []}},
          'partial': False}]

    @staticmethod
    def times(ms, partial=0):
        return [[ms, ms + partial]] * 3

    def test_l2_takes_the_twin_s_minimum_of_the_two_sides_and_reports_empty_classes(self):
        sides = [('base', {'twins': {'p': self.times(10), 'd': self.times(100)}}),
                 ('branch', {'twins': {'p': self.times(20), 'd': self.times(50)}})]
        yard = wm.twin_yardstick(sides)
        self.assertEqual(yard['p'], {'base': 10, 'branch': 20, 'min': 10})
        self.assertEqual(yard['d']['min'], 50)
        l2 = wm.l2_of(self.E, {'l2': {'p': self.times(30), 'd': self.times(200)}}, yard, {'plain end point': 2.0, 'duration': 5.0})
        self.assertEqual(l2['rows']['p']['ratio_to_twin'], 3.0)
        self.assertEqual(l2['over_k_g_times_twin'], [['p', 3.0, 2.0]])
        self.assertEqual(l2['over_190_ms'], [['d', 200]])
        self.assertTrue(l2['classes']['while taking via ends']['empty'])
        self.assertEqual(wm.l2_bars(l2), {'L2_a_median_at_most_190_ms': False, 'L2_b_median_at_most_k_g_times_twin': False,
                                          'L2_every_request_timed': True})
        dev = wm.l2_of(self.E, {'l2': {'p': self.times(30), 'd': self.times(100)}}, yard)        # before STOP 5: proposed, not barred
        self.assertEqual(dev['classes']['plain end point']['proposed_k_g'], 4.5)
        self.assertIsNone(wm.l2_bars(dev)['L2_b_median_at_most_k_g_times_twin'])

    def test_the_partial_class_is_timed_with_its_partial_ms(self):
        e = [{'name': 'g | partial', 'spec': self.E[0]['spec'], 'partial': True}]
        yard = {'g | partial': {'base': 100, 'branch': 120, 'min': 100}}
        l2 = wm.l2_of(e, {'l2': {'g | partial': self.times(40, partial=160)}}, yard, {'partial: true': 3.0})
        row = l2['rows']['g | partial']
        self.assertEqual((row['class'], row['median_ms'], row['timed_median_ms'], row['ratio_to_twin'], row['partial_ms_median']),
                         ('partial: true', 40, 200, 2.0, 160))
        self.assertTrue(row['passes'])

    def test_k_g_is_the_coordinators_re_ruling(self):
        # 2026-12-24: 1.5 x each class's largest ratio in speed-b2.json (result_sha256 7cbadc7b...), every class, all under 5.
        self.assertEqual(wm.K_G, {'plain end point': 1.74, 'duration': 1.675, 'while taking via ends': 1.567,
                                  'first/last end-read': 1.70, 'index window': 2.325, 'partial: true': 2.103})
        self.assertEqual(set(wm.K_G), set(wm.L2_CLASSES))
        self.assertTrue(all(v <= wm.K_G_ASK_ABOVE for v in wm.K_G.values()))
        self.assertIn('7cbadc7b74837f55c758ab7ba8f62754767255c5181860fc8244c9821328dade', wm.__doc__)

    def test_l2_b_is_timed_below_the_millisecond_against_the_frozen_k_g(self):
        # The coordinator's ruling on STOP 5: the call's perf_counter wall time decides (b), never the whole-ms elapsed_ms.
        K = wm.K_G
        self.assertEqual(wm._timed({'elapsed_ms': 12, 'partial_ms': None}, 8.4567891), [12, 8.457, None])
        self.assertIsNone(wm._timed(None, 3.0))
        yard = {'p': {'min': 8.2}}
        l2 = wm.l2_of(self.E[:1], {'l2': {'p': [[12, 9.1, None]] * 3}}, yard, K)
        self.assertEqual((l2['rows']['p']['median_ms'], l2['rows']['p']['ratio_to_twin']), (12, 1.11))
        self.assertTrue(l2['rows']['p']['passes'])
        e = [{'name': 'g | partial', 'spec': self.E[0]['spec'], 'partial': True}]
        l2 = wm.l2_of(e, {'l2': {'g | partial': [[40, 201.5, 160]] * 3}}, {'g | partial': {'min': 100}}, K)
        self.assertEqual(l2['rows']['g | partial']['partial_ms_median'], 160)

    def test_s5_writes_an_absent_min_and_builds_a_grace_boundary_twin(self):
        q = {'steps': [{'id': 'A', 'concept': 'x', 'duration': {'max': 90}}, {'id': 'B', 'concept': 'y'}], 'relations': []}
        self.assertEqual(wm.with_zero_duration(q)['steps'][0]['duration'], {'min': 0, 'max': 90})
        p = {'events': [{'id': 'a', 'concepts': ['x'], 'start': [1, 3], 'end': [10, 20]}, {'id': 'b', 'concepts': ['y'], 'start': [50, 50]}]}
        out = wm.grace_edge(random.Random(3), p, {'x'}, {'y'}, 5)
        a, b = out['events']
        self.assertEqual(a['end'], [10, 10])
        self.assertIn(b['start'][0] - 10, (5, 6))
        self.assertEqual(p['events'][0]['end'], [10, 20])                     # the patient given is not changed
        self.assertIsNone(wm.grace_edge(random.Random(3), {'events': [p['events'][0]]}, {'x'}, {'y'}, 5))

    def test_a_request_refused_like_its_start_twin_is_listed_not_barred(self):
        K = {g: 2.0 for g in wm.L2_CLASSES}
        yard = {'p': {'base': None, 'branch': None, 'min': None}, 'd': {'base': 50, 'branch': 50, 'min': 50}}
        l2 = wm.l2_of(self.E, {'l2': {'p': [None] * 3, 'd': [None] * 3}}, yard, K)
        self.assertEqual(l2['refused_as_their_start_twin (not barred)'], ['p'])
        self.assertEqual(l2['refused_untimed'], ['d'])                 # its twin answered: W5's refusal, a failure
        self.assertFalse(wm.l2_bars(l2)['L2_every_request_timed'])
        ok = wm.l2_of(self.E[:1], {'l2': {'p': [None] * 3}}, yard, K)
        self.assertEqual((ok['requests'], ok['refused_untimed']), (0, []))
        self.assertTrue(all(v is not False for v in wm.l2_bars(ok).values()))

    def test_the_plant_is_shown_per_class_only_by_a_member_passing_unplanted_and_failing_planted(self):
        yard = {'p': {'min': 10}, 'd': {'min': 50}}
        plain = wm.l2_of(self.E, {'l2': {'p': self.times(12), 'd': self.times(60)}}, yard)
        slowed = wm.l2_of(self.E, {'l2': {'p': self.times(36), 'd': self.times(180)}}, yard)
        shown = wm.plant_demonstration(plain, slowed)          # k_g not frozen: the unplanted run's proposed k_g (1.5 x its max)
        self.assertEqual(shown['plain end point']['status'], 'caught')
        self.assertEqual(shown['duration']['status'], 'caught')
        self.assertEqual(shown['index window']['status'], 'empty')
        self.assertTrue(wm.plant_caught(shown))
        self.assertFalse(wm.plant_caught(wm.plant_demonstration(plain, plain)))
        failing = wm.l2_of(self.E, {'l2': {'p': self.times(12), 'd': self.times(400)}}, yard, {'plain end point': 2, 'duration': 2})
        self.assertEqual(wm.plant_demonstration(failing, slowed, {'plain end point': 2, 'duration': 2})['duration']['status'],
                         'not demonstrable')
        self.assertFalse(wm.plant_caught({g: {'status': 'empty'} for g in wm.L2_CLASSES}))

    @needs_cohort
    def test_speed_under_the_plant_pairs_an_unplanted_and_a_planted_l2_run_on_both_sides_twins(self):
        seen = []

        def child(root, payload, tmp, label):
            seen.append((label, payload.get('plant'), bool(payload.get('l2')), bool(payload.get('twins')), bool(payload.get('l1'))))
            if label.endswith('-twins'):
                return {'l1': {}, 'twins': {'p': self.times(10 if 'base' in label else 12), 'd': self.times(50)}}
            scale = 3 if payload.get('plant') else 1
            return {'l2': {'p': self.times(12 * scale), 'd': self.times(60 * scale)}, 'hosted_digests': {}}
        with tempfile.TemporaryDirectory() as tmp:
            args = wm.parser().parse_args(['speed', '--plant', 'end_path_slowed', '--output', str(Path(tmp) / 's.json'), '--base', tmp])
            with mock.patch.object(w4, 'alternatives_requests', lambda *a: {'cases': []}), \
                    mock.patch.object(wm, 'l2_entries', lambda node: (self.E, [], {})), \
                    mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch('sys.stderr', io.StringIO()):
                report = wm.speed(args, child=child, load=lambda: 1.0)
        self.assertEqual(seen, [('1-base-twins', None, False, True, False), ('2-branch-twins', None, False, True, False),
                                ('3-branch-l2', None, True, False, False), ('4-branch-l2-planted', 'end_path_slowed', True, False, False)])
        self.assertEqual(report['yardstick']['p']['min'], 10)
        self.assertTrue(report['caught_on_every_class_with_members'])


class ImageCheckTests(unittest.TestCase):
    def block(self):
        text = (ROOT / '.github/workflows/mockups-image.yml').read_text(encoding='utf-8')
        block = text[text.index('# W5 M1 (plan 5)'):]
        code = block[block.index("python3 - <<'PY'\n") + len("python3 - <<'PY'\n"):]
        code = code[:code.index('\n          PY\n')]
        return block, '\n'.join(line[10:] for line in code.splitlines())

    def test_the_w5_m1_block_compiles_and_holds_each_check(self):
        block, code = self.block()
        compile(code, 'mockups-image.yml (W5 M1)', 'exec')
        for check in ('M1 (1)', 'M1 (3)', 'M1 (4)', 'M1 (5)', 'M1 (6)'):
            self.assertIn(check, code)
        self.assertIn('w5_rule_requests.cjs --cohort cohort.json --set hosted', block[:block.index("python3 - <<'PY'")])
        self.assertIn('verification/w5-speed-report.json', code)
        self.assertIn('adversarial_request(windows, steps=6, relaxations=5)', code)     # W4's 6-step kill shape stays

    @needs_cohort
    @needs_w5
    def test_each_new_store_refusal_is_refused_with_its_code_and_by(self):
        import server
        import store_trajectory as st
        cohort = json.loads(wm.page_cohort().read_text())
        windows = {p['patient_id']: {'start': 0, 'end': 3653 * 10 * 1440} for p in cohort['patients']}
        with tempfile.TemporaryDirectory() as tmp:
            ts = st.TrajectoryStore(cohort=wm.page_cohort(), root=Path(tmp)).start()
            try:
                ts._wait()
                for code_, (body, code, by) in wm.m1_refusals(windows).items():
                    with self.subTest(code=code):
                        server.check_size(body, hosted=True)
                        with self.assertRaises(st.RequestError) as refused:
                            ts.match(body)
                        self.assertEqual((str(refused.exception.args[0]).split(':')[0], refused.exception.by), (code, by))
            finally:
                ts.close()


class IndependenceTests(unittest.TestCase):
    UNDER_TEST = ('patterns.trajectory_graph', 'patterns.execution_store', 'patterns.store_conditions', 'patterns.store_conditions_gene',
                  'patterns.store_conditions_relative', 'patterns.store_conditions_coded', 'patterns.store_conditions_counts',
                  'patterns.store_partial', 'store_trajectory', 'index_simplify', 'index_hull', 'server',
                  'patterns.trajectory_graph_reference', 'patterns.trajectory_graph_worlds')

    def test_the_tool_imports_none_of_the_code_under_test_by_statement(self):
        code = ('import sys; sys.path[:0] = [sys.argv[1] + "/tools"]; import w5_measure; '
                'print([m for m in ' + repr(list(self.UNDER_TEST)) + ' if m in sys.modules])')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        self.assertEqual(out.strip(), '[]')

    def test_the_evaluator_never_reads_ended_steps_or_the_store_s_loaders(self):
        """Plan 10: the evaluators read which steps are end-read themselves, and load the snapshot with their own SQL; the names of
        the code under test appear only in `planted` (the plants patch them)."""
        source = (ROOT / 'tools/w5_measure.py').read_text(encoding='utf-8')
        start, end = source.index('\ndef planted('), source.index('\ndef plant_of(')
        outside = source[:start] + source[end:]
        for name in ('.ended_steps(', '._step_concepts(', '._load_events(', '._comparability(', '._prune(', '.ended_key('):
            self.assertNotIn(name, outside, name)

    @needs_cohort
    @needs_w5
    def test_the_artifacts_cover_every_repository_module_a_small_run_loads(self):
        code = ('import sys, json; sys.path[:0] = [sys.argv[1] + "/tools"]; import w5_measure as wm; '
                'wm.reference_of(30, "w5-dev"); '
                'from pathlib import Path; root = Path(sys.argv[1]).resolve(); '
                'print(json.dumps(sorted({Path(m.__file__).resolve().relative_to(root).as_posix() for m in list(sys.modules.values()) '
                'if getattr(m, "__file__", None) and Path(m.__file__).resolve().is_relative_to(root)})))')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        loaded = json.loads(out.strip().splitlines()[-1])
        missing = [m for m in loaded if m not in wm.W5_FILES and Path(m).name != '__init__.py']
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()
