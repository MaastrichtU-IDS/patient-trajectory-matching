"""W6's rule tool (`tools/w6_measure.py`): the ruled seeds and labels untouched and refused in development mode (and the spent blocks
and labels of D61, the reserve, W4 and W5 refused in every mode), every planted miss registered (the 63 ruled (plant, rule) pairs of plan 5
D) and restored, `random_case`'s stream pinned (groups W and V reproduce only if it is unchanged) and S1 drawing after it,
`EXPECTED_EXIT` pinned against W5's regeneration rows, W6's VOLATILE (W5's plus group V's) and the B2 comparison shown able to fail,
the rerun and development command tables checked against each tool's own argparse (52 reruns here, group B's five by `ruled_w6`),
the evaluator's own reading of the request form (absences, end-read steps, twins, forced-empty absences, the C1 predictions and the
hand-made refusals), U3's shapes, the speed rule's load refusal, classes and frozen-value checks, the M1 block, and the evaluator's
independence (it imports none of the code under test by statement). Synthetic data only; nothing here runs a ruled seed or label,
`regenerate` against `verification/`, or a timed run (their subprocesses are replaced). Tests that need W6's engine (the gate
predicate `trajectory_graph.absences`) skip before it exists; those that read the generated cohort skip without it, and CI runs them
after generating it."""
import argparse
from collections import Counter, defaultdict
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
import w5_measure as w5  # noqa: E402
import w6_measure as wm  # noqa: E402

NODE = os.environ.get('NODE') or wm.NODE_DEFAULT
COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'     # generated, not committed (execution-store.yml makes it)
needs_cohort = unittest.skipUnless(COHORT.is_file(), 'the generated cohort is needed (python demos/mockups/synthetic/generate.py)')
needs_w6 = unittest.skipUnless(wm.engine_has_absences(), 'needs W6\'s engine (trajectory_graph.absences)')


def have_node():
    try:
        subprocess.run([NODE, '--version'], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def page_has_w6():
    text = (ROOT / 'demos/mockups/trajectory/app.js').read_text(encoding='utf-8')
    return re.search(r"(rel|kind)\W{1,8}'absent'", text) is not None     # the page's own 'absent' period label is not it


needs_w6_page = unittest.skipUnless(page_has_w6(), 'needs W6\'s page (an edge with rel \'absent\')')


def absent(rid, a, b, concept='x', **k):
    return {'id': rid, 'kind': 'absent', 'from': a, 'to': b, 'concept': concept, **k}


class SeedTests(unittest.TestCase):
    def test_the_ruled_seeds_and_labels(self):
        self.assertEqual((wm.RULED_SEEDS[0], wm.RULED_SEEDS[-1], len(wm.RULED_SEEDS)), (8101, 8130, 30))
        self.assertEqual((wm.RULED_EXTENSION[0], wm.RULED_EXTENSION[-1]), (8131, 8160))
        self.assertEqual(wm.RULED_LABELS, ('w6-rule', 'w6-defects-rule', 'w6-stress-rule'))
        self.assertEqual((wm.DEV_LABEL, wm.DEV_STRESS_LABEL), ('w6-dev', 'w6-stress-dev'))
        self.assertEqual(wm.cohorts_of(wm.DEV_COHORTS), ['page', 4601, 5201, 5202, 5203])
        self.assertFalse(any(wm.is_ruled_seed(c) or wm.is_spent_seed(c) for c in wm.cohorts_of(wm.DEV_COHORTS)))

    def test_ruled_seeds_are_unused(self):
        """8101-8160 are disjoint from every spent or reserved block (the earlier tools' constants), and neither they (beside the word
        seed) nor the three ruled labels occur in `verification/`, `docs/`, `tools/`, `patterns/`, `demos/` or `.github/` outside this
        tool, its test, the two lines that record the range (the decision log and the roadmap) and W6's own reports (written by the
        ruled run only)."""
        import d61_measure as d61
        import e0c_measure as e0c
        import e0d_measure as e0d
        import e3d_measure as e3d
        mine = set(range(8101, 8161))
        spent = [{4601}, set(range(5001, 5401)), set(range(5501, 5621)), set(range(6303, 6331)), set(range(6401, 6431)),
                 set(range(6501, 6631)), set(range(6701, 6831)), set(range(6901, 6961)), set(range(7001, 7031)),
                 set(e3d.ARM_SEEDS) | set(e3d.ARM_EXTEND), set(range(7201, 7261)), *[set(r) for r in e0c.RULED_RANGES],
                 set(e0d.ARM_SEEDS) | set(e0d.ARM_EXTEND), set(d61.RULED_SEEDS), set(range(7601, 7661)), set(range(7801, 7861)),
                 set(w4.RULED_SEEDS) | set(w4.RULED_EXTENSION), set(w5.RULED_SEEDS) | set(w5.RULED_EXTENSION),
                 set(range(8301, 8313))]
        for block in spent:
            self.assertFalse(mine & block)
        pattern = re.compile(r'(?<![0-9A-Za-z])(810[1-9]|81[1-5]\d|8160)(?![0-9A-Za-z])')
        allowed = {'tools/w6_measure.py', 'tools/test_w6_measure.py', 'docs/decisions/engine-increment-log.md', 'docs/roadmap.md',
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
        for seed in (d61.RULED_SEEDS[0], d61.RULED_SEEDS[-1], 7801, 7860, w4.RULED_SEEDS[0], w4.RULED_EXTENSION[-1],
                     w5.RULED_SEEDS[0], w5.RULED_EXTENSION[-1]):
            for ruled in (False, True):
                with self.subTest(seed=seed, ruled=ruled), self.assertRaises(SystemExit):
                    wm.check_cohorts([seed], ruled)
        for label in (*d61.RULED_LABELS, *w4.RULED_LABELS, *w5.RULED_LABELS, 'anything-rule'):
            for ruled in (False, True):
                with self.subTest(label=label, ruled=ruled), self.assertRaises(SystemExit):
                    wm.check_label(label, ruled)
        self.assertEqual(wm.check_cohorts([8101], True), [8101])
        self.assertEqual(wm.check_label('w6-stress-rule', True, ('w6-stress-rule',)), 'w6-stress-rule')
        with self.assertRaises(SystemExit):
            wm.check_label('w6-rule', True, ('w6-stress-rule',))
        with self.assertRaises(SystemExit):
            wm.check_label('w6-dev', True)

    def test_a_ruled_seed_label_or_output_needs_the_ruled_flag(self):
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'load_cohorts', never), mock.patch.object(wm, 'worlds_of', never), \
                mock.patch.object(wm, 'reference_of', never), mock.patch.object(wm, 'stress_of', never), \
                mock.patch.object(wm, 'extend_while_short', never), mock.patch('sys.stderr', io.StringIO()):
            for argv in (['served', '--cohorts', '8101', '--output', 'x'], ['served', '--cohorts', 'page,8160', '--output', 'x'],
                         ['exclusions', '--cohorts', '8110', '--output', 'x'],
                         ['served', '--cohorts', 'page', '--extension', '8131-8132', '--output', 'x'],
                         ['metamorphic', '--cohorts', '8130', '--output', 'x'], ['derived', '--cohorts', '8105', '--output', 'x'],
                         ['census', '--cohorts', '8101', '--output', 'x'], ['unchanged', '--cohorts', '8101', '--output', 'x'],
                         ['unresolved', '--cohorts', '8101', '--output', 'x'], ['unresolved', '--ruled', '--output', 'x'],
                         ['worlds', '--label', 'w6-rule', '--output', 'x'], ['reference', '--label', 'w6-defects-rule', '--output', 'x'],
                         ['stress', '--label', 'w6-stress-rule', '--output', 'x'], ['stress', '--ruled', '--label', 'w6-rule', '--output', 'x'],
                         ['reference', '--label', w5.RULED_LABEL, '--output', 'x'], ['served', '--cohorts', str(w5.RULED_SEEDS[0]), '--output', 'x'],
                         ['defects', '--label', 'w6-defects-rule', '--output', 'x'], ['defects', '--cohorts', '8150', '--output', 'x'],
                         ['defects', '--ruled', '--label', 'w6-rule', '--output', 'x'],
                         ['worlds', '--ruled', '--label', 'w6-dev', '--output', 'x'],
                         ['regenerate', '--group', 'A', '--output', 'x'], ['regenerate', '--ruled', '--group', 'B', '--output', 'x']):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    wm.main(argv)

    def test_u2b_s_development_rates_are_needed_for_a_ruled_census(self):
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'load_cohorts', never), mock.patch.object(wm, 'U2B_DEV_RATES', None), \
                mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            wm.main(['census', '--ruled', '--cohorts', 'page', '--output', str(ROOT / wm.REPORTS['census'])])

    def test_the_values_fixed_at_stop_5_are_needed_for_a_ruled_run(self):
        """U3's development counts and L2's k_g (with the digest of the list it was fitted on) are frozen before measuring; until then
        the ruled stress and speed runs refuse."""
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'stress_of', never), mock.patch.object(wm, 'U3_DEV_COUNTS', None), \
                mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            wm.main(['stress', '--ruled', '--label', 'w6-stress-rule', '--output', str(ROOT / wm.REPORTS['stress'])])
        with mock.patch.object(wm, 'l2_entries', never), mock.patch.object(wm, 'K_G', None), \
                mock.patch('sys.stderr', io.StringIO()), self.assertRaises(SystemExit):
            wm.main(['speed', '--ruled'])

    def test_a_ruled_run_takes_the_ruled_cohorts_and_writes_its_own_path_only(self):
        with self.assertRaises(SystemExit):
            wm.check_cohorts(wm.cohorts_of('page,4601,5201-5203'), ruled=True)
        self.assertEqual(wm.check_cohorts(wm.cohorts_of('page,8101-8130'), ruled=True)[-1], 8130)
        with self.assertRaises(SystemExit):
            wm.check_extension(wm.cohorts_of('8121-8130'), ruled=True)
        self.assertEqual(len(wm.check_extension(wm.cohorts_of('8131-8160'), ruled=True)), 30)
        args = argparse.Namespace(output=str(ROOT / 'verification/w6-census-report.json'), ruled=True)
        with self.assertRaises(SystemExit):
            wm.output_for(args, 'served')
        self.assertTrue(wm.output_for(argparse.Namespace(output=str(ROOT / wm.REPORTS['served']), ruled=True), 'served'))

    def test_only_the_ruled_run_writes_under_verification(self):
        args = argparse.Namespace(output=str(ROOT / 'verification/w6-served-report.json'), ruled=False)
        with self.assertRaises(SystemExit):
            wm.output_for(args, 'served')
        with self.assertRaises(SystemExit):
            wm.output_for(argparse.Namespace(output=None, ruled=False), 'served')
        self.assertEqual(wm.output_for(argparse.Namespace(output=None, ruled=True), 'served'), str(ROOT / wm.REPORTS['served']))
        with self.assertRaises(SystemExit):        # `unresolved` and `floors` write to --output only
            wm.output_for(argparse.Namespace(output=None, ruled=True), 'unresolved')

    def test_the_reports_are_the_twelve_the_scope_allows(self):
        import d61_measure as d61
        self.assertEqual(len(wm.REPORTS), 12)
        self.assertNotIn('unresolved', wm.REPORTS)       # U1 and U2 are in the census report
        self.assertEqual(sorted(wm.REPORTS.values()), sorted(d61.W6_REPORTS))

    def test_case_k_maps_to_its_seed_and_a_development_label_never_names_a_ruled_number(self):
        self.assertEqual(wm.case_rng('w6-rule', 'S1', 31).random(), random.Random('w6-rule-S1-8102-1').random())
        self.assertEqual(wm.case_rng('w6-rule', 'S1', 31, extended=True).random(), random.Random('w6-rule-S1-8132-0').random())
        self.assertEqual(wm.case_rng('w6-dev', 'S1', 31).random(), random.Random('w6-dev-S1-1-1').random())


class StreamTests(unittest.TestCase):
    RANDOM_CASE_DIGEST = 'b71f943e8e7ba7e0b072c228d9497d0cc842c0b5d5f39cd458e51e440d6ab17e'    # W5's, computed at 41eb70b

    def test_random_case_stream_unchanged(self):
        """Plan 3.2: groups W and V reproduce only if `random_case`'s output and stream use are unchanged; W6 draws after it. W5's
        own pin (the same 50 seeds x three shapes, each case and the next draw digested): equal to W5's constant."""
        from patterns import test_trajectory_graph as T
        h = hashlib.sha256()
        for seed in range(50):
            for shape in ('chain', 'tree', 'graph'):
                rng = random.Random(f'w5-stream-{seed}')
                q, p = T.random_case(rng, shape, True)
                h.update(json.dumps([q, p, rng.random()], sort_keys=True, default=str).encode())
        self.assertEqual(h.hexdigest(), self.RANDOM_CASE_DIGEST)

    def test_s1_draws_random_case_first_from_the_same_stream(self):
        from patterns import test_trajectory_graph as T
        seen = []
        real = T.random_case

        def spy(rng, shape, intervals):
            seen.append(rng.getstate())
            return real(rng, shape, intervals)
        rng = random.Random('w6-s1-order')
        with mock.patch.object(T, 'random_case', spy):
            wm.s1_case(rng)
        want = random.Random('w6-s1-order')
        want.choice(('chain', 'tree', 'graph'))
        self.assertEqual(seen, [want.getstate()])

    def test_the_families_are_drawn_and_every_case_has_an_absence(self):
        fams, small = Counter(), 0
        for k in range(600):
            fam, sm, q, p = wm.s1_case(random.Random(f'w6-dev-families-{k}'))
            fams[fam] += 1
            small += sm
            with self.subTest(k=k):
                self.assertTrue(wm.has_absence(q), fam)
                for r in wm.absences_of(q):
                    self.assertLessEqual(set(r), wm.ABSENT_KEYS)
                    self.assertNotEqual(r['from'], r['to'])
        self.assertEqual(set(fams), {'O', 'R', 'L', 'W', 'V', 'E', 'S', 'G'})
        self.assertTrue(40 < small < 150, small)


    def test_a_stopped_exact_search_at_a_small_budget_claims_nothing(self):
        engine = {'patient_id': 'p', 'status': 'possible', 'note': 'EXACT_SEARCH_STOPPED'}
        self.assertEqual(wm.s1_failures(None, None, {}, {}, engine, {'status': 'exact'}, True), ([], 'small_exact_stopped'))
        never = mock.Mock(side_effect=AssertionError('compared'))
        T = type('T', (), {'differential_view': staticmethod(lambda r, reference=False: r['status']),
                           'reported_bindings': staticmethod(lambda r: [])})
        wrong, skip = wm.s1_failures(T, never, {}, {}, engine, {'status': 'exact'}, False)      # not at a small budget: compared
        self.assertEqual((skip, len(wrong)), (None, 1))

    def test_family_w_draws_a_small_budget_far_more_often(self):
        small = Counter()
        for k in range(1500):
            fam, sm, q, p = wm.s1_case(random.Random(f'w6-dev-small-{k}'))
            small[fam, sm] += 1
        w = small['W', True] / max(1, small['W', True] + small['W', False])
        rest = sum(v for (f, sm), v in small.items() if f != 'W' and sm) / sum(v for (f, _), v in small.items() if f != 'W')
        self.assertGreater(w, 0.65)
        self.assertLess(rest, 0.22)


class PlantTests(unittest.TestCase):
    def test_the_plan_s_63_ruled_pairs_are_all_registered(self):
        # plan 5 D's 57, with absence_ignored_in_relaxed_sets moved to S1, excluded_course_start_only under S3 (rulings on item 9)
        # and unary_boxes_overprune under S1 (w6-core's STOP 2)
        pairs = [(plant, rule) for rule, names in wm.PAIRS.items() for plant in names]
        self.assertEqual(len(pairs), 63)
        self.assertEqual(len(set(pairs)), 63)
        self.assertNotIn(('derived_absence_uncoupled', 'worlds'), pairs)     # a unit-test plant only (the coordinator's ruling)
        self.assertEqual(wm.PLANTS['derived_absence_uncoupled'][2], ())
        self.assertIn(('partial_keeps_absence', 'worlds'), pairs)
        self.assertNotIn(('partial_keeps_absence', 'served'), pairs)     # S2 cannot catch it (STOP 6 review, finding 3)
        self.assertIn(('absence_pairs_overprune', 'reference'), pairs)
        self.assertIn(('unary_boxes_overprune', 'reference'), pairs)
        self.assertIn(('absence_ignored_in_relaxed_sets', 'reference'), pairs)
        self.assertNotIn(('absence_ignored_in_relaxed_sets', 'metamorphic'), pairs)
        self.assertIn(('excluded_course_start_only', 'exclusions'), pairs)
        self.assertEqual({p for p, _ in pairs}, set(wm.PLANTS) - set(wm.UNIT_ONLY))
        for plant, rule in pairs:
            with self.subTest(plant=plant, rule=rule):
                self.assertIn(rule, wm.PLANTS[plant][1])
        for name, (what, running, must) in wm.PLANTS.items():
            with self.subTest(plant=name):
                self.assertTrue(what)
                self.assertTrue(set(running) <= set(wm.COMMANDS), running)
                self.assertTrue(set(must) <= set(running), (must, running))
                self.assertTrue(set(must) <= {r for r, names in wm.PAIRS.items() if name in names}, must)
        self.assertEqual({u for u in wm.UNIT_LIKE} - set(pairs), set())

    def test_every_plant_has_one_binding(self):
        bound = set(wm.SWITCHES) | set(wm.BY_DEFECT) | set(wm.PAGE_SWAPS) | set(wm.PENDING_BINDINGS)
        self.assertFalse(set(wm.PENDING_BINDINGS) & (set(wm.SWITCHES) | set(wm.BY_DEFECT)))
        self.assertFalse(set(wm.SWITCHES) & set(wm.BY_DEFECT))
        source = (ROOT / 'tools/w6_measure.py').read_text(encoding='utf-8')
        body = source[source.index('\ndef planted('):source.index('\ndef plant_of(')]
        for name in set(wm.PLANTS) - bound:
            with self.subTest(plant=name):
                self.assertIn(f"'{name}'", body)

    def test_every_plant_restores_what_it_patched(self):
        from patterns import execution_store as es
        from patterns import trajectory_graph as tg
        from patterns import store_conditions as sc
        from patterns import store_partial as sp
        import index_simplify
        watched = [(es, n) for n in ('_prune_plan', 'match_context', 'EXCLUSION_RULE', '_DEFECT', 'tg', 'derive_patient',
                                     '_LIVE_PREPARED')] + \
                  [(tg, n) for n in ('PreparedQuery', 'match_prepared', 'absences', '_DEFECT', *(a for m, a, _ in wm.SWITCHES.values()
                                                                                                 if m == 'patterns.trajectory_graph'))] + \
                  [(index_simplify, n) for n in ('simplify', '_DEFECT')] + [(sc, 'match')] + [(sp, n) for n in ('restrict',)]
        before = [getattr(m, n, None) for m, n in watched]
        unavailable = {}
        for name in wm.PLANTS:
            with self.subTest(plant=name):
                try:
                    with wm.planted(name):
                        pass
                except (SystemExit, AttributeError) as error:
                    unavailable[name] = str(error)[:120]
                self.assertEqual([getattr(m, n, None) for m, n in watched], before)
        if wm.engine_has_absences():
            self.assertEqual(sorted(unavailable), sorted([n for n in wm.PAGE_SWAPS if not wm.PAGE_SWAPS[n]] +
                                                         list(wm.PENDING_BINDINGS)))

    def test_an_unbound_plant_refuses_to_run(self):
        for name in wm.PAGE_SWAPS:
            if not wm.PAGE_SWAPS[name]:
                with self.subTest(plant=name), self.assertRaises(SystemExit):
                    with wm.planted(name):
                        pass
        with mock.patch.dict(wm.SWITCHES, {'no_couple': ('patterns.trajectory_graph', '_NO_SUCH_SWITCH', False)}), \
                self.assertRaises(SystemExit):
            with wm.planted('no_couple'):
                pass
        with self.assertRaises(SystemExit):
            with wm.planted('not_a_plant'):
                pass
        for name in wm.PENDING_BINDINGS:
            with self.subTest(plant=name), self.assertRaises(SystemExit):
                with wm.planted(name):
                    pass

    def test_a_plant_runs_only_under_a_rule_that_runs_it(self):
        ns = argparse.Namespace(plant='flag_never', any_rule=False)
        self.assertEqual(wm.plant_of(ns, 'exclusions'), 'flag_never')
        with self.assertRaises(SystemExit):
            wm.plant_of(ns, 'served')
        self.assertEqual(wm.plant_of(argparse.Namespace(plant='flag_never', any_rule=True), 'served'), 'flag_never')
        self.assertIsNone(wm.plant_of(argparse.Namespace(plant=None, any_rule=False), 'served'))

    def test_absence_path_slowed_runs_the_match_three_times_and_only_with_an_absence(self):
        import importlib
        sc = importlib.import_module('patterns.store_conditions')
        calls = []
        with mock.patch.object(sc, 'match', lambda store, query, *a, **k: calls.append(1) or 'answer'):
            with wm.planted('absence_path_slowed'):
                q = {'steps': [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}], 'relations': [absent('n', 'A', 'B')]}
                self.assertEqual(sc.match(None, q), 'answer')
                self.assertEqual(len(calls), 3)
                calls.clear()
                sc.match(None, wm.twin(q))
                self.assertEqual(len(calls), 1)

    def test_the_page_changed_floor_exempts_only_unit_like_page_plants(self):
        for name in wm.PAGE_CHANGED_EXEMPT:
            self.assertIn(name, wm.PAGE_SWAPS)
            self.assertIn((name, 'census'), wm.UNIT_LIKE)

    def test_the_page_plants_need_their_swaps(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(wm.page_preload(None, tmp), (None, {}))
            for name, swaps in wm.PAGE_SWAPS.items():
                with self.subTest(plant=name):
                    if not swaps:
                        with self.assertRaises(SystemExit):
                            wm.page_preload(name, tmp)
                        continue
                    preload, env = wm.page_preload(name, tmp)
                    self.assertIn('W6_PLANT_MARKER', env)
                    self.assertTrue(preload.is_file())
        if not page_has_w6():
            return
        for name, swaps in wm.PAGE_SWAPS.items():
            self.assertTrue(swaps, f'{name}: write its swaps against the page')
            for suffix, a, _ in swaps:
                text = next((ROOT / 'demos/mockups').rglob(f'*{suffix}')).read_text(encoding='utf-8')
                self.assertGreaterEqual(text.count(a), 1, (name, a))


class EvaluatorReadingTests(unittest.TestCase):
    A, B, M = {'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}, {'id': 'M', 'concept': 'm'}

    def q(self, steps, relations):
        return {'steps': steps, 'relations': relations, 'relaxations': []}

    def test_the_reduction_leaves_out_the_identity_drops(self):
        # renamed to `w6:X/<id>`, a first-own absence would no longer name its step's concept: the reduction drops it first
        first = {'id': 'A', 'concept': 'a', 'occurrence': 'first'}
        own, other = absent('own', 'START', 'A', 'a'), absent('other', 'START', 'A', 'b')
        rq = wm.reduce_w6(self.q([first], [own, other]), None)[0]
        self.assertEqual([r['id'] for r in rq['relations'] if r['kind'] == 'absent'], ['other'])
        forced = [{'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': 0}, absent('n', 'A', 'B')]
        self.assertEqual([r['id'] for r in wm.reduce_w6(self.q([self.A, self.B], forced), None)[0]['relations']], ['r'])

    def test_a_relaxed_result_ranks_by_cost_then_certainty(self):
        cheap_possible = {'status': 'relaxed', 'certainty': 'possible', 'cost': '0.25'}
        dear_exact = {'status': 'relaxed', 'certainty': 'exact', 'cost': '0.5'}
        cheap_exact = {'status': 'relaxed', 'certainty': 'exact', 'cost': '0.25'}
        self.assertGreater(wm.rank_of(cheap_possible), wm.rank_of(dear_exact))
        self.assertGreater(wm.rank_of(cheap_exact), wm.rank_of(cheap_possible))
        self.assertGreater(wm.rank_of({'status': 'possible'}), wm.rank_of(cheap_exact))

    def test_every_withdrawn_match_carries_the_note(self):
        e = {'status': 'exact', 'binding': {'A': {'id': 'a1'}}}
        self.assertEqual(wm.expected_shape(e, {'n'})[3][0::3], ('absence_match', True))
        r = {'status': 'relaxed', 'certainty': 'exact', 'binding': {'A': {'id': 'a1'}}}
        self.assertEqual(wm.expected_shape(r, {'n'})[3][0::3], ('relaxed_match', True))
        self.assertEqual(wm.expected_shape(e, set()), ('exact', None, (), None))

    def test_absences_twins_and_end_read_steps(self):
        order = {'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}
        q = self.q([self.A, self.B], [order, absent('n', 'A', 'B', to_point='end')])
        self.assertEqual([r['id'] for r in wm.absences_of(q)], ['n'])
        self.assertEqual(wm.twin(q)['relations'], [order])
        self.assertEqual(len(q['relations']), 2)                           # the request given is not changed
        self.assertEqual(wm.ended_of(q), {'B'})
        self.assertEqual(wm.ended_of(self.q([self.A, self.B], [absent('n', 'START', 'B', from_point='start')])), set())
        self.assertEqual(wm.ended_of(self.q([self.A, {**self.B, 'duration': {'min': 0}}],
                                            [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B'}])), {'B'})
        self.assertTrue(wm.end_point_on_absence(q))
        self.assertFalse(wm.anchor_endpoint(q))
        self.assertTrue(wm.anchor_endpoint(self.q([self.A], [absent('n', 'A', 'END')])))
        self.assertTrue(wm.alternatives_on_x(self.q([self.A, self.B], [absent('n', 'A', 'B', ['x', 'y'])])))
        self.assertEqual(wm.absence_concepts(absent('n', 'A', 'B', ['x', 'y'])), ['x', 'y'])
        self.assertTrue(wm.ordered_endpoint(self.q([{**self.A, 'occurrence': 'first'}, self.B], [absent('n', 'A', 'B')])))
        self.assertFalse(wm.ordered_endpoint(self.q([{**self.A, 'occurrence': 'first'}, self.B, self.M], [absent('n', 'M', 'B')])))

    def test_forced_empty(self):
        n = absent('n', 'A', 'B')
        self.assertTrue(wm.forced_empty(self.q([self.A, self.B], [{'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': 0}, n]), n))
        self.assertFalse(wm.forced_empty(self.q([self.A, self.B], [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}, n]), n))
        self.assertFalse(wm.forced_empty(self.q([self.A, self.B], [{'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': -5}, n]), n))
        self.assertFalse(wm.forced_empty(self.q([self.A, self.B], [{'id': 'r', 'kind': 'after', 'from': 'B', 'to': 'A', 'min': 0,
                                                                     'from_point': 'end'}, n]), n))

    def test_x_coupled_splits_where_the_engine_couples(self):
        carried = {frozenset({'febrile_seizure', 'seizure'}), frozenset({'status_epilepticus', 'seizure'}),
                   frozenset({'carbamazepine', 'sodium_channel_blocker'}), frozenset({'valproate'}), frozenset({'midazolam'})}
        q = lambda occ, a, x, frm='START': self.q([{'id': 'A', 'concept': a, 'occurrence': occ}], [absent('n', frm, 'A', x)])   # noqa: E731
        self.assertFalse(wm.x_coupled(q('first', 'seizure', 'seizure'), carried))                # first-own: the engine drops it
        self.assertTrue(wm.x_coupled(q('last', 'seizure', 'seizure'), carried))
        self.assertTrue(wm.x_coupled(q('first', 'seizure', 'status_epilepticus'), carried))      # X below the step's concept
        self.assertTrue(wm.x_coupled(q('last', 'carbamazepine', 'sodium_channel_blocker'), carried))  # X above it
        self.assertFalse(wm.x_coupled(q('first', 'febrile_seizure', 'status_epilepticus'), carried))  # no event carries both
        self.assertTrue(wm.x_coupled({**q('first', 'febrile_seizure', 'status_epilepticus'), 'steps': [
            {'id': 'A', 'concept': 'febrile_seizure', 'occurrence': 'first'}]},
            carried | {frozenset({'febrile_seizure', 'status_epilepticus', 'seizure'})}))       # one event carrying both
        self.assertFalse(wm.x_coupled(q('any', 'seizure', 'seizure'), carried))                  # no first/last step
        self.assertTrue(wm.x_coupled(q('first', 'valproate', ['midazolam', 'valproate'], 'END'), carried))   # a list as X
        # an ordered step that is not the absence's endpoint couples too (the engine's rule)
        two = self.q([{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'B', 'concept': 'valproate'}],
                     [absent('n', 'B', 'END', 'status_epilepticus')])
        self.assertTrue(wm.x_coupled(two, carried))
        self.assertFalse(wm.x_coupled_by_endpoint(two, {'status_epilepticus': {'seizure'}}))

    def test_u2_splits_the_x_coupled_class_per_setting(self):
        tally = Counter({'U2: windowed patient-results': 100, 'U2: OCCURRENCE_ORDER_UNCERTAIN': 4,
                         'U2: twin windowed patient-results': 100, 'U2: twin OCCURRENCE_ORDER_UNCERTAIN': 0,
                         'U2: decided patient-results on requests with a first or last endpoint': 300,
                         'U2(b) coded: requests': 12, 'U2(b) coded: windowed patient-results': 100,
                         'U2(b) coded: OCCURRENCE_ORDER_UNCERTAIN': 20,
                         'U2(b) stated: requests': 12, 'U2(b) stated: windowed patient-results': 100,
                         'U2(b) stated: OCCURRENCE_ORDER_UNCERTAIN': 70,
                         'U2(b) uncertain: requests': 4, 'U2(b) uncertain: windowed patient-results': 30,
                         'U2(b) uncertain: OCCURRENCE_ORDER_UNCERTAIN': 9})
        fails = Counter()
        with mock.patch.object(wm, 'U2B_DEV_RATES', {'coded': 0.16, 'stated': 0.52}):
            out = wm.unresolved_section(tally, {}, fails)
        self.assertEqual(out['u2b']['coded']['rate'], 0.2)
        self.assertEqual(out['u2b']['coded']['bar'], 0.21)                  # + 5 points (STOP 6)
        self.assertEqual(sorted(fails), ['U2(b) stated: the X-coupled rate more than 5 points above its development rate'])
        fails = Counter()
        with mock.patch.object(wm, 'U2B_DEV_RATES', None):
            out = wm.unresolved_section(Counter({**tally, 'U2: OCCURRENCE_ORDER_UNCERTAIN': 10, 'U2(b) coded: requests': 3}), {}, fails)
        self.assertFalse(out['u2b_frozen'])
        self.assertEqual(sorted(fails), ['U2(a): pooled OCCURRENCE_ORDER_UNCERTAIN more than 5 points above the twins\' (not X-coupled)',
                                         'U2(b) coded: fewer than 10 X-coupled requests',
                                         'U2(b) uncertain: fewer than 10 X-coupled requests'])    # before the freeze all three have a bar
        self.assertEqual(out['u2b']['uncertain']['rate'], 0.3)

    def test_strip_volatile_drops_only_the_named_fields(self):
        answer = {'exclusion_rule': 'v3', 'context_id': 'c', 'elapsed_ms': 3, 'partial_ms': 1, 'counts': {'exact': 1},
                  'results': [{'patient_id': 'p', 'status': 'exact', 'absence_unobserved': True, 'binding': {'A': 'e1'}}]}
        self.assertEqual(wm.strip_volatile(answer), {'counts': {'exact': 1},
                                                     'results': [{'patient_id': 'p', 'status': 'exact', 'binding': {'A': 'e1'}}]})

    def snap(self):
        # events: (event_id, kind, source, start_lo, start_hi, end_lo, end_hi, ...)
        return type('Snap', (), {
            'idx': {'P1': 0}, 'ancestors': defaultdict(set, {'carbamazepine': {'medicine'}, 'valproate': {'medicine'}}),
            'carried': {(0, 'e1'): {'carbamazepine', 'medicine'}, (0, 'e2'): {'weight'}, (0, 'e3'): {'valproate', 'medicine'},
                        (0, 'e4'): {'rash'}},
            'events': {0: [('e1', 'medication_exposure', 's', 0, 0, None, None), ('e2', 'measurement', 's', 5, 5, None, None),
                           ('e3', 'finding', 's', 0, 0, 10, 20), ('e4', 'finding', 's', 1, 1, None, None)]}})()

    def test_course_capable_is_the_three_snapshot_tests(self):
        snap = self.snap()
        self.assertTrue(wm.course_capable(snap, 'carbamazepine'))    # a medicine event kind carries it
        self.assertTrue(wm.course_capable(snap, 'valproate'))        # an event with an end carries it
        self.assertTrue(wm.course_capable(snap, 'medicine'))         # through the closure
        self.assertTrue(wm.course_capable(snap, 'head_circumference'))   # no event carries it at all
        self.assertFalse(wm.course_capable(snap, 'weight'))           # points only
        self.assertFalse(wm.course_capable(snap, 'rash'))

    def test_s3_reads_an_excluded_course_as_open_ended_and_a_point_by_its_start_range(self):
        class Store:
            def query(self, sql):
                return [(0, 'carbamazepine', 0, 5), (0, 'weight', 0, 5)]
        snap = self.snap()
        periods = wm.excluded_periods(Store(), snap)
        meets = lambda x, span: wm.excluded_meeting(periods, snap, 'P1', absent('n', 'A', 'B', x), span)   # noqa: E731
        self.assertTrue(meets('carbamazepine', (20, 50)))         # a course started before the hull: its end unknown, it meets
        self.assertTrue(meets('medicine', (20, 50)))              # through the closure
        self.assertFalse(meets('carbamazepine', (-50, 0)))        # started at or after hi: never inside
        self.assertFalse(meets('weight', (20, 50)))               # a point before the hull
        self.assertTrue(meets('weight', (3, 50)))                 # a point whose start range meets the hull
        self.assertFalse(meets('height', (3, 50)))
        self.assertEqual(wm.kind_check(periods, {'carbamazepine': 'medication', 'weight': 'measurement'}), {})
        self.assertEqual(wm.kind_check(periods, {'carbamazepine': 'phenotype', 'weight': 'measurement'}),
                         {'carbamazepine': ['phenotype', True]})

    @needs_cohort
    def test_the_page_cohort_s_medicine_kinds_are_course_capable(self):
        kinds = wm.concept_kinds(COHORT)
        self.assertIn(kinds.get('valproate'), wm.MEDICINE_KINDS)
        self.assertNotIn(kinds.get('weight'), wm.MEDICINE_KINDS)

    def test_conditioned_steps(self):
        spec = {'query': self.q([self.A, {'id': 'G', 'concept': 'gene:SCN1A'}], []),
                'conditions': {'steps': {'A': {'unit': 'kg', 'ge': '1'}}}}
        self.assertEqual(wm.conditioned_steps(spec), {'A', 'G'})

    def test_class_of_precedence(self):
        def entry(relations, steps=None, partial=False, index=None):
            spec = {'query': self.q(steps or [self.A, self.B], relations)}
            if index is not None:
                spec['index'] = index
            return {'spec': spec, 'partial': partial}
        n = absent('n', 'A', 'B')
        self.assertEqual(wm.class_of(entry([n])), 'one absence on two steps')
        self.assertEqual(wm.class_of(entry([absent('n', 'START', 'B')])), 'an anchor endpoint')
        self.assertEqual(wm.class_of(entry([n], [{**self.A, 'occurrence': 'last'}, self.B])), 'a first/last endpoint')
        self.assertEqual(wm.class_of(entry([absent('n', 'A', 'B', ['x', 'y'])], [{**self.A, 'occurrence': 'last'}, self.B])),
                         'alternatives on X')
        self.assertEqual(wm.class_of(entry([absent('n', 'A', 'B', ['x', 'y'], from_point='end')])), 'a W5 end point')
        self.assertEqual(wm.class_of(entry([n, absent('m', 'A', 'B', 'y', from_point='end')])), 'two absences')
        self.assertEqual(wm.class_of(entry([n, absent('m', 'A', 'B', from_point='end')])), 'two absences of one X')
        self.assertEqual(wm.class_of(entry([absent('n', 'A', 'B', ['x', 'y']), absent('m', 'B', 'C', ['y', 'x'])])), 'two absences of one X')
        self.assertEqual(wm.class_of(entry([n, absent('m', 'A', 'B')], index={'rule': 'index_anchor_v1'})), 'index window')
        self.assertEqual(wm.class_of(entry([n], index={'rule': 'index_anchor_v1'}, partial=True)), 'partial: true')
        self.assertEqual(set(wm.L2_CLASSES), {'one absence on two steps', 'a first/last endpoint', 'an anchor endpoint', 'two absences',
                                              'index window', 'a W5 end point', 'alternatives on X', 'partial: true',
                                              'two absences of one X'})


class VolatileTests(unittest.TestCase):
    def test_w6_volatile_keeps_w5_s_entries_and_adds_group_v(self):
        for name, paths in w5.W5_VOLATILE.items():
            for path in paths:
                self.assertIn(tuple(path), [tuple(x) for x in wm.W6_VOLATILE[name]])
        for name in wm.GROUP_V:
            self.assertEqual(wm.classify(name, '/seconds')[0], 'volatile', name)
        self.assertEqual(wm.classify('w5-unchanged', '/base/commit')[0], 'volatile')
        self.assertEqual(wm.classify('d61-census', '/failure_total')[0], 'volatile')
        self.assertEqual(wm.classify('d61-census', '/rule_13_scope/changed')[0], 'volatile')
        self.assertEqual(wm.classify('w5-served', '/tally/decided patient-results')[0], 'not in the table')
        self.assertEqual(wm.classify('w4-unchanged', '/base/commit')[0], 'volatile')          # W4's and W5's entries kept
        self.assertEqual(wm.classify('e3d-arms', '/per_seed/5201/snapshots/K')[0], 'volatile')

    def test_one_changed_leaf_of_a_group_v_report_fails(self):
        old = {'tally': {'decided': 5}, 'seconds': 3}
        new = {'tally': {'decided': 5}, 'seconds': 9}
        self.assertEqual(wm.w6_regeneration_equal(old, new, 'w5-served')[:2], (True, []))
        moved = json.loads(json.dumps(new))
        moved['tally']['decided'] = 6
        self.assertEqual(wm.w6_regeneration_equal(old, moved, 'w5-served')[:2], (False, ['/tally/decided']))
        self.assertEqual(wm.w6_regeneration_equal(old, moved, 'w4-unchanged')[:2],
                         w5.w5_regeneration_equal(old, moved, 'w4-unchanged')[:2])

    def test_expected_exit_is_pinned_against_w5_s_regeneration_rows(self):
        rows = json.loads((ROOT / 'verification/w5-regeneration-report.json').read_text())['reports']
        expected = wm._expected_exit()
        for name, row in rows.items():
            if not row['results_equal'] or name == 'execution-store-mimic-demo':
                continue
            with self.subTest(name=name):
                self.assertEqual(expected.get(name, 0), row['exit_code'])
        for name in wm.GROUP_V:
            self.assertEqual(expected.get(name, 0), 0)
        self.assertEqual({k: v for k, v in expected.items() if v}, {'e0c-defects': 1, 'e1b-extraction': 1, 'e1b2-extraction': 1})

    def test_the_frozen_reports(self):
        import d61_measure as d61
        frozen = wm._frozen()
        for k in ('speed', 'defects', 'census', 'regeneration'):
            self.assertIn(f'verification/w4-{k}-report.json', frozen)
            self.assertIn(f'verification/w5-{k}-report.json', frozen)
        for path in frozen:
            self.assertTrue((ROOT / path).is_file(), path)
        reruns = {v[3] for v in wm.reruns(wm.GROUPS).values()}
        self.assertFalse(set(frozen) & reruns)
        self.assertEqual(sorted(v[3] for v in wm.GROUP_V.values()), sorted(d61.RERUN_W6))

    def test_a_stub_tool_writing_one_changed_leaf_fails_b2(self):
        committed = {'tally': {'exact': 3}, 'seconds': 1}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'stub-report.json'

            def stub(tool, argv, env, cwd, node, fields):
                Path(fields['path']).write_text(json.dumps({'tally': {'exact': 4}, 'seconds': 2}))
                return 0, 0
            table = {'w5-served': ('V', 'python', [], str(target))}
            args = wm.parser().parse_args(['regenerate', '--group', 'V', '--ruled', '--output', str(Path(tmp) / 'b2.json')])
            import d61_measure as d61
            with mock.patch.object(wm, 'reruns', lambda groups: table), mock.patch.object(w4, 'run_command', stub), \
                    mock.patch.object(w4, 'committed_of', lambda base, path: committed if path == str(target) else None), \
                    mock.patch.object(wm, 'ROOT', Path(tmp)), mock.patch('sys.stderr', io.StringIO()), \
                    mock.patch.object(d61, 'merge_base', lambda: ('0' * 40, None)):
                report = wm.regenerate(args)
            row = report['reports']['w5-served']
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
            (a / 'w5-served.json').write_text(json.dumps({'tally': 1, 'requests': 1, 'seconds': 1}))
            (b / 'w5-served.json').write_text(json.dumps({'tally': 1, 'requests': 2, 'seconds': 2}))
            with mock.patch('sys.stdout', io.StringIO()):
                report = wm.volatile_diff(argparse.Namespace(a=str(a), b=str(b), name=None, output=None))
            rows = report['reports']['w5-served']
            self.assertEqual(rows['not in the table'], ['/requests'])
            self.assertEqual([r[0] for r in rows['volatile']], ['/seconds'])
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

    def test_group_v_is_w5_s_job_argv_against_w5_s_argparse(self):
        seeds = f'{w5.RULED_SEEDS[0]}-{w5.RULED_SEEDS[-1]}'
        extension = f'{w5.RULED_EXTENSION[0]}-{w5.RULED_EXTENSION[-1]}'
        self.assertEqual(sorted(wm.GROUP_V), sorted(f'w5-{k}' for k in ('reference', 'served', 'pruning', 'coverage', 'worlds',
                                                                         'metamorphic', 'differential', 'stress', 'unchanged')))
        for name, (group, tool, argv, path) in wm.GROUP_V.items():
            with self.subTest(name=name):
                self.assertEqual((group, tool, argv[0], path), ('V', wm.PY, 'tools/w5_measure.py', w5.REPORTS[name[3:]]))
                self.assertIn('--ruled', argv)
                self.check(argv)
        self.assertEqual(wm.GROUP_V['w5-served'][2][1:7], ['served', '--ruled', '--cohorts', f'page,{seeds}', '--extension', extension])
        self.assertEqual(wm.GROUP_V['w5-reference'][2][1:5], ['reference', '--ruled', '--label', w5.RULED_LABEL])
        self.assertEqual(wm.GROUP_V['w5-stress'][2][1:5], ['stress', '--ruled', '--label', w5.STRESS_LABEL])
        self.assertNotIn('--extension', wm.GROUP_V['w5-metamorphic'][2])
        self.assertNotIn('--extension', wm.GROUP_V['w5-unchanged'][2])

    def test_group_v_development_commands_against_w5_s_argparse(self):
        for name, (group, tool, argv, env) in wm.DEV_COMMANDS.items():
            if group == 'V':
                with self.subTest(name=name):
                    self.check(argv)
                    self.assertFalse(any(a.endswith('-rule') for a in argv))
                    self.assertNotIn('--ruled', argv)
        self.assertEqual({n for n, v in wm.DEV_COMMANDS.items() if v[0] == 'V'}, set(wm.GROUP_V))

    def test_the_groups_cover_the_reruns(self):
        everything = wm.reruns(wm.GROUPS)
        self.assertEqual(len(everything), 52)        # plan 3.2: 57 reruns less group B's five (`ruled_w6`)
        self.assertEqual(len(everything) + 5, 57)
        for name in everything:
            self.assertIn(name, set(wm.DEV_COMMANDS) | {'execution-store-mimic-demo'})

    def test_this_tool_s_commands_parse(self):
        p = wm.parser()
        for argv in (['reference', '--ruled', '--label', 'w6-rule', '--extend'],
                     ['served', '--ruled', '--cohorts', 'page,8101-8130', '--extension', '8131-8160'],
                     ['exclusions', '--ruled', '--cohorts', 'page,8101-8130'], ['worlds', '--ruled', '--label', 'w6-rule'],
                     ['metamorphic', '--ruled', '--cohorts', 'page,8101-8130'], ['derived', '--ruled', '--cohorts', '8101-8130'],
                     ['unresolved', '--ruled', '--cohorts', 'page,8101-8130', '--output', 'x'],
                     ['stress', '--ruled', '--label', 'w6-stress-rule'],
                     ['defects', '--ruled', '--label', 'w6-defects-rule', '--cohorts', 'page,8101-8103'],
                     ['speed', '--ruled'], ['census', '--ruled', '--cohorts', 'page,8101-8130'], ['scope', '--output', 'x'],
                     ['floors', '--reports', 'd', '--output', 'x'], ['regenerate', '--ruled', '--group', 'A,C,D,E,H,W,V']):
            with self.subTest(argv=argv):
                self.assertEqual(p.parse_args(argv).command, argv[0])
        self.assertEqual(set(wm.COMMANDS), {'reference', 'served', 'exclusions', 'worlds', 'metamorphic', 'derived', 'unresolved',
                                            'stress', 'unchanged', 'census', 'speed', 'defects', 'floors', 'regenerate', 'dev_run',
                                            'volatile_diff', 'scope'})
        for plant, rule in wm.UNIT_LIKE:
            self.assertIn(plant, wm.PAIRS[rule])

    def test_the_reduced_inputs_of_defects(self):
        args = argparse.Namespace(node=None, ruled=False, base=None, cases=None)
        names = ['page', 4601, 5201, 5202, 5203]
        self.assertEqual(wm.reduced_args(args, 'reference', 'w6-dev', names).cases, 15000)
        self.assertEqual(wm.reduced_args(args, 'worlds', 'w6-dev', names).cases, 10000)
        self.assertEqual(wm.reduced_args(args, 'served', 'w6-dev', names).cohorts, 'page,4601,5201,5202')
        self.assertEqual(wm.reduced_args(args, 'metamorphic', 'w6-dev', names).cohorts, 'page')
        self.assertEqual(wm.reduced_args(args, 'derived', 'w6-dev', names).cohorts, '4601,5201,5202')
        self.assertTrue(wm.reduced_args(args, 'served', 'w6-dev', names)._nowrite)


class CensusTests(unittest.TestCase):
    W = {'P1': {'start': 0, 'end': 100}}

    def spec(self, steps, relations=(), conditions=None, index=None, relaxations=()):
        out = {'query': {'profile': 'trajectory-graph-1.0', 'steps': steps, 'relations': list(relations),
                         'relaxations': list(relaxations)}, 'windows': self.W}
        if conditions is not None:
            out['conditions'] = conditions
        if index is not None:
            out['index'] = index
        return out

    def test_the_reserved_prefixes_are_refused_only_where_the_request_gates_them(self):
        A, M = {'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': 'carbamazepine'}
        order = {'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0}
        plain = self.spec([A, M], [order, absent('n', 'M', 'A', 'any-of:rash')])
        self.assertEqual(wm.prefix_gates(plain['query']), set())
        self.assertIsNone(wm.predicted(plain))                                              # neither gate: answered
        self.assertIsNone(wm.predicted(self.spec([A, M], [order, absent('n', 'M', 'A', 'with-end:rash')])))
        listed = self.spec([A, M], [order, absent('n', 'M', 'A', ['any-of:rash', 'itch'])])
        self.assertEqual(wm.prefix_gates(listed['query']), {'any-of:'})
        self.assertEqual(wm.predicted(listed), 'RESERVED_CONCEPT_PREFIX')
        self.assertEqual(wm.predicted(self.spec([A, {**M, 'concept': ['carbamazepine', 'valproate']}],
                                                [order, absent('n', 'M', 'A', 'any-of:rash')])), 'RESERVED_CONCEPT_PREFIX')
        ended = self.spec([A, M], [{**order, 'from_point': 'end'}, absent('n', 'M', 'A', 'with-end:rash')])
        self.assertEqual(wm.prefix_gates(ended['query']), {'with-end:'})
        self.assertEqual(wm.predicted(ended), 'RESERVED_CONCEPT_PREFIX')
        self.assertIsNone(wm.predicted(self.spec([A, M], [{**order, 'from_point': 'end'}, absent('n', 'M', 'A', 'any-of:rash')])))
        # a list on an absence gates W4's prefix on a step's concept
        self.assertEqual(wm.predicted(self.spec([{'id': 'A', 'concept': 'any-of:seizure'}, M],
                                                [order, absent('n', 'M', 'A', ['rash', 'itch'])])), 'RESERVED_CONCEPT_PREFIX')

    def test_b3_probes_are_aimed_at_the_gates_and_some_must_be_answered(self):
        q = {'steps': [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}], 'relations': [absent('n', 'A', 'B', ['x', 'y'])]}
        probe, want = wm.reserved_probe(q, 0)
        self.assertEqual((probe['relations'][0]['concept'], want), (['any-of:x', 'y'], 'RESERVED_CONCEPT_PREFIX'))
        plain = {**q, 'relations': [absent('n', 'A', 'B', 'x')]}
        self.assertIsNone(wm.reserved_probe(plain, 0)[1])
        self.assertIsNone(wm.reserved_probe(plain, 25)[1])
        wants = Counter(wm.reserved_probe(wm.s1_case(random.Random(f'w6-dev-b3-{k}'))[2], k * 25)[1] for k in range(300))
        self.assertGreater(wants['RESERVED_CONCEPT_PREFIX'], 60)
        self.assertGreater(wants[None], 30)

    def test_predicted(self):
        A, M = {'id': 'A', 'concept': 'seizure'}, {'id': 'M', 'concept': 'carbamazepine'}
        order = {'id': 'r', 'kind': 'after', 'from': 'M', 'to': 'A', 'min': 0}
        n = absent('n', 'M', 'A', 'rash')
        self.assertIsNone(wm.predicted(self.spec([A, M], [order, n])))
        self.assertIsNone(wm.predicted(self.spec([A, M], [order, {**n, 'from_point': 'end'}])))
        self.assertIsNone(wm.predicted(self.spec([A, M], [order, absent('n', 'START', 'END')])))
        self.assertIsNone(wm.predicted(self.spec([A, M], [order, {**n, 'concept': ['rash', 'itch']}])))
        self.assertEqual(wm.predicted(self.spec([A, M], [order, {**n, 'max': 3}])), 'INVALID_RELATION_FIELDS')
        self.assertEqual(wm.predicted(self.spec([A, M], [order, {**n, 'to': 'M'}])), 'DEGENERATE_RELATION')
        self.assertEqual(wm.predicted(self.spec([A, M], [order, {k: v for k, v in n.items() if k != 'concept'}])),
                         'INVALID_RELATION_FIELDS')
        self.assertEqual(wm.predicted(self.spec([A, M], [order, {**n, 'concept': ['rash', 'any-of:x']}])), 'RESERVED_CONCEPT_PREFIX')
        three = [order] + [{**n, 'id': f'n{i}'} for i in range(3)]
        self.assertIsNone(wm.predicted(self.spec([A, M], three)))
        self.assertEqual(wm.predicted(self.spec([A, M], three), hosted=True), 'TOO_MANY_ABSENCES')
        ix = {'rule': 'index_anchor_v1', 'start': {'step': 'M', 'offset': 0}, 'end': {'step': 'M', 'offset': 100}}
        self.assertEqual(wm.predicted(self.spec([A, M], [order, absent('n', 'START', 'A')], index=ix)),
                         'INDEX_WINDOW_ABSENCE_UNSUPPORTED')
        cond = {'profile': 'execution-store-conditions-1.1', 'steps': {'M': {'unit': 'kg', 'ge': '1'}}}
        self.assertEqual(wm.predicted(self.spec([A, M], [order, n], cond)), 'ABSENCE_ON_CONDITIONED_STEP')
        relax = [{'id': 'x', 'kind': 'extend_grace', 'relation': 'n', 'grace': 10, 'cost': '0.25'}]
        self.assertEqual(wm.predicted(self.spec([A, M], [order, n], relaxations=relax)), 'UNKNOWN_RELAXATION_RELATION')
        # without an absence: W5's prediction unchanged
        self.assertEqual(wm.predicted(self.spec([A, M], [{**order, 'from_point': 'middle'}])), w5.predicted(self.spec(
            [A, M], [{**order, 'from_point': 'middle'}])))

    def test_the_hand_made_requests_cover_each_code_and_every_r_cell(self):
        made = wm.handmade({'windows': self.W})
        self.assertEqual({want for _, _, _, want in made}, set(wm.REFUSAL_BY))
        cells = {cell for _, cell, _, _ in made if cell}
        want = {(wm.GRID_ROW, col, v) for col, vs in wm.GRID_CELLS.items() for v in vs if v.startswith('R:')}
        self.assertEqual(cells, want)
        for name, cell, spec, code in made:
            with self.subTest(name=name):
                self.assertEqual(wm.predicted(spec), code)

    def test_the_local_by_of_too_many_absences_is_read_not_assumed(self):
        self.assertEqual(wm.REFUSAL_BY['INDEX_WINDOW_ABSENCE_UNSUPPORTED'], 'server')
        self.assertEqual(wm.REFUSAL_BY['TOO_MANY_ABSENCES'], 'server')         # hosted, above 2
        self.assertEqual(wm.LOCAL_REFUSAL_BY['TOO_MANY_ABSENCES'], 'store')     # local, above 8: the engine's validate_query
        self.assertTrue(set(wm.LOCAL_REFUSAL_BY) <= set(wm.REFUSAL_BY))

    def test_the_m1_refusals(self):
        m1 = wm.m1_refusals(self.W)
        self.assertEqual(set(m1), set(wm.REFUSAL_BY))
        body, code, by = m1['TOO_MANY_ABSENCES']
        self.assertEqual((len(wm.absences_of(body['query'])), code, by), (3, 'TOO_MANY_ABSENCES', 'server'))
        self.assertIsNone(wm.predicted(body))                       # three absences are answered locally (8)
        self.assertEqual(wm.predicted(body, hosted=True), 'TOO_MANY_ABSENCES')
        for c, (body, code, by) in m1.items():
            with self.subTest(code=c):
                self.assertEqual(by, wm.REFUSAL_BY[c])
                self.assertEqual(wm.predicted(body, hosted=True), c)

    def test_an_unexercised_cell_fails_and_a_cell_needs_its_dependence(self):
        cells, dep = Counter(), Counter()
        for col, vs in wm.GRID_CELLS.items():
            for v in vs:
                cells[(wm.GRID_ROW, col, v)] = 1
            dep[col] = 1
        grid, unexercised = wm.grid_of(cells, dep, ['page'], 1)
        self.assertEqual(unexercised, [])
        dep['C'] = 0
        cells[(wm.GRID_ROW, 'IX', 'R:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint')] = 0
        _, unexercised = wm.grid_of(cells, dep, ['page'], 0)
        self.assertEqual(unexercised, ['Q25 C A', 'Q25 IX R:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint',
                                       'Q25 BR NO:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint-under-index: the page\'s census '
                                       'holds no INDEX_WINDOW_ABSENCE_UNSUPPORTED refusal of its own'])

    def test_c2_runs_the_relation_kinds_test(self):
        self.assertIn('test_relation_kinds.cjs', wm.C2_TESTS)
        for t in wm.C2_TESTS:
            self.assertTrue((ROOT / 'demos/mockups' / t).is_file(), t)

    @unittest.skipUnless(have_node(), 'needs node')
    def test_the_request_writer_loads(self):
        out = subprocess.run([NODE, '-e', 'require(process.argv[1])', str(ROOT / 'demos/mockups/w6_requests.cjs')],
                             capture_output=True, text=True, cwd=ROOT)
        self.assertEqual(out.returncode, 0, out.stderr[-2000:])

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    @needs_w6_page
    def test_the_census_holds_its_templates_and_the_hosted_shapes_fit_the_caps(self):
        import d61_measure as d61
        got = wm.requests_of(COHORT, NODE, 'census')
        names = [c['name'] for c in got['cases']]
        for t in wm.TEMPLATES_W6:
            self.assertTrue(any(n.startswith(f'{t} template with an absence') for n in names), t)
        self.assertTrue(all(wm.has_absence(c['query']) for c in got['cases'] if not c.get('probe')))
        hosted = wm.requests_of(COHORT, NODE, 'hosted')['cases']
        self.assertEqual(sorted(c['name'] for c in hosted), sorted(wm.HOSTED_W6))
        for c in hosted:
            spec = d61.clamp_budget(d61.spec_of(c), wm.HOSTED_SEARCH_BUDGET)
            self.assertIsNone(w4.hosted_refusal(spec), c['name'])
            self.assertIsNone(wm.predicted(spec, hosted=True), c['name'])
        two = next(c for c in hosted if c['name'] == wm.GRAPH_TWO)
        self.assertEqual(len(wm.absences_of(two['query'])), 2)


class StressTests(unittest.TestCase):
    def test_the_shapes_and_the_grid(self):
        self.assertEqual(len(wm.STRESS_SHAPES), 6)
        self.assertEqual(wm.STRESS_NS, (10, 40, 160, 640))
        for name, (steps, relations, linked) in wm.STRESS_SHAPES.items():
            with self.subTest(shape=name):
                self.assertTrue(wm.has_absence({'steps': steps, 'relations': relations}))
        self.assertEqual(sum(1 for _, (_, _, linked) in wm.STRESS_SHAPES.items() if linked), 1)

    def test_a_patient_holds_n_records_of_each_concept_and_links_when_asked(self):
        p = wm.stress_patient(random.Random('w6-stress-dev-x'), 40, 'P1')
        self.assertGreaterEqual(len(p['events']), 40)
        linked = wm.stress_patient(random.Random('w6-stress-dev-x'), 40, 'P1', linked=True)
        self.assertTrue(any('start_var' in e or 'end_var' in e for e in linked['events']))

    def test_the_bar_figures_are_w5_s(self):
        self.assertEqual(wm.cell_bar(0)[1], 10)
        self.assertEqual(wm.cell_bar(14)[1], 37)


class SpeedTests(unittest.TestCase):
    @needs_cohort
    def test_a_loaded_machine_refuses_the_run_and_writes_nothing(self):
        never = mock.Mock(side_effect=AssertionError('no child may start'))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'speed.json'
            args = wm.parser().parse_args(['speed', '--output', str(out), '--base', tmp])
            with mock.patch.object(w4, 'alternatives_requests', lambda *a: {'cases': []}), \
                    mock.patch.object(w5, 'requests_of', lambda *a: {'cases': []}), \
                    mock.patch.object(wm, 'l2_entries', lambda node: ([], [])), \
                    mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch('sys.stderr', io.StringIO()):
                self.assertEqual(wm.speed(args, child=never, load=lambda: 3.5), wm.SPEED_REFUSED)
            self.assertFalse(out.exists())

    def test_a_ruled_run_needs_the_list_k_g_was_fitted_on(self):
        never = mock.Mock(side_effect=AssertionError('no child may start'))
        entries = [{'name': 'a', 'spec': {'query': {'steps': [], 'relations': []}}, 'partial': False}]
        args = wm.parser().parse_args(['speed', '--ruled'])
        with mock.patch.object(wm, 'K_G', {g: 2.0 for g in wm.L2_CLASSES}), mock.patch.object(wm, 'L2_LIST_SHA256', '0' * 64), \
                mock.patch.object(w4, 'alternatives_requests', lambda *a: {'cases': []}), \
                mock.patch.object(w5, 'requests_of', lambda *a: {'cases': []}), \
                mock.patch.object(wm, 'l2_entries', lambda node: (entries, [])), \
                mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch('sys.stderr', io.StringIO()), \
                self.assertRaises(SystemExit):
            wm.speed(args, child=never, load=lambda: 0.1)
        self.assertNotEqual(wm.l2_digest(entries), wm.l2_digest([{**entries[0], 'partial': True}]))

    def test_the_hosted_shapes_are_named(self):
        self.assertEqual(len(wm.HOSTED_W6), 4)
        self.assertIn('graph with two absences', wm.GRAPH_TWO)


class ImageCheckTests(unittest.TestCase):
    def block(self):
        text = (ROOT / '.github/workflows/mockups-image.yml').read_text(encoding='utf-8')
        block = text[text.index('# W6 M1 (plan 5)'):]
        code = block[block.index("python3 - <<'PY'\n") + len("python3 - <<'PY'\n"):]
        code = code[:code.index('\n          PY\n')]
        return block, '\n'.join(line[10:] for line in code.splitlines())

    def test_the_w6_m1_block_compiles_and_holds_each_check(self):
        block, code = self.block()
        compile(code, 'mockups-image.yml (W6 M1)', 'exec')
        for check in ('M1 (1)', 'M1 (2)', 'M1 (3)'):
            self.assertIn(check, code)
        self.assertIn('TOO_MANY_ABSENCES', code)
        self.assertIn("r.get('kind') == 'absent'", code)
        self.assertIn('w6_requests.cjs --cohort cohort.json --set hosted', block[:block.index("python3 - <<'PY'")])
        self.assertIn('verification/w6-speed-report.json', code)
        self.assertIn('adversarial_request(windows, steps=6, relaxations=5)', code)     # W4's 6-step kill shape stays

    @needs_cohort
    @needs_w6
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
                        try:                    # the hosted cap of 2 absences is the server's; the rest reach the store
                            server.check_size(body, hosted=True)
                        except Exception as error:
                            self.assertEqual((code, by), ('TOO_MANY_ABSENCES', 'server'))
                            self.assertIn(code, str(error))
                            continue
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
        code = ('import sys; sys.path[:0] = [sys.argv[1] + "/tools"]; import w6_measure; '
                'print([m for m in ' + repr(list(self.UNDER_TEST)) + ' if m in sys.modules])')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        self.assertEqual(out.strip(), '[]')

    def test_the_evaluator_never_reads_the_engine_s_absence_reading(self):
        """Plan 10: the evaluators read absences, end-read steps and the excluded records themselves; the names of the code under
        test appear only in `planted` (the plants patch them)."""
        source = (ROOT / 'tools/w6_measure.py').read_text(encoding='utf-8')
        start, end = source.index('\ndef planted('), source.index('\ndef plant_of(')
        outside = source[:start] + source[end:]
        for name in ('.absences(', '.ended_steps(', '._step_concepts(', '._load_events(', '._comparability(', '._prune(',
                     '._prune_plan(', '._excluded_starts('):
            self.assertNotIn(name, outside, name)

    def test_the_artifacts_name_files_that_exist(self):
        for f in wm.W6_FILES:
            self.assertTrue((ROOT / f).is_file(), f)

    @needs_w6
    def test_the_artifacts_cover_every_repository_module_a_small_run_loads(self):
        code = ('import sys, json; sys.path[:0] = [sys.argv[1] + "/tools"]; import w6_measure as wm; '
                'wm.reference_of(30, "w6-dev"); '
                'from pathlib import Path; root = Path(sys.argv[1]).resolve(); '
                'print(json.dumps(sorted({Path(m.__file__).resolve().relative_to(root).as_posix() for m in list(sys.modules.values()) '
                'if getattr(m, "__file__", None) and Path(m.__file__).resolve().is_relative_to(root)})))')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        loaded = json.loads(out.strip().splitlines()[-1])
        missing = [m for m in loaded if m not in wm.W6_FILES and Path(m).name != '__init__.py']
        self.assertEqual(missing, [])


if __name__ == '__main__':
    unittest.main()


class Stop6Tests(unittest.TestCase):
    """The STOP 6 rule review's fixes: U1 per request beside the twin, the unit-like margins, the S5 coupled-path cases, S4's aimed
    draws and their reader, the slow set's disclosure."""

    def test_u1_per_request_counts_only_what_the_twin_does_not_exhaust(self):
        ex = {'status': 'unresolved', 'reason': 'SEARCH_BUDGET_EXHAUSTED'}
        answer = {'results': [{'patient_id': f'p{i}', **(ex if i < 3 else {'status': 'exact'})} for i in range(20)]}
        twin = {'results': [{'patient_id': f'p{i}', **(ex if i < 2 else {'status': 'exact'})} for i in range(20)]}
        q = {'profile': 'trajectory-graph-1.0', 'steps': [{'id': 'A', 'concept': 'x'}, {'id': 'B', 'concept': 'y'}],
             'relations': [{'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'z'}]}
        cohort = mock.Mock(cases=[{'name': 'r', 'query': q, 'conditions': None}])
        served = lambda coh, spec, f, e, name: (twin if name.endswith('(twin)') else answer, None)    # noqa: E731
        for twin_exhausts, fails_expected in ((2, False), (0, True)):
            twin['results'] = [{'patient_id': f'p{i}', **(ex if i < twin_exhausts else {'status': 'exact'})} for i in range(20)]
            tally, rows, fails = Counter(), {}, Counter()
            with mock.patch.object(wm, 'served_safely', served), mock.patch.object(wm, 'x_coupled', lambda *a: False), \
                    mock.patch.object(wm, 'ordered_endpoint', lambda q: False), \
                    mock.patch.object(wm, 'above_hosted_caps', lambda s: False):
                wm.unresolved_cohort(cohort, tally, rows, fails, [])
            row = rows['%s | r' % cohort.name]
            self.assertEqual(row['budget_unresolved'], 3)                     # the absolute count, reported
            self.assertEqual(row['budget_unresolved_not_on_twin'], 3 - twin_exhausts)
            self.assertEqual(bool(fails), fails_expected, (twin_exhausts, dict(fails)))      # allowance max(1, 5% of 20) = 1
            self.assertEqual(tally['U1: SEARCH_BUDGET_EXHAUSTED'], 3)          # the pooled count stays absolute

    def test_unit_margins_are_stated_in_slacks(self):
        stress = {'failing_cells': ['c'], 'cells': {'c': {'budget_unresolved': 20, 'fails_at': 8, 'dev_count': 2}}}
        self.assertEqual(wm.unit_margin('search_budget_tenth', 'stress', stress)['cells']['c']['margin_in_slacks'], 2.0)
        planted = {'u2_pooled_rate': 0.25, 'u2_twin_pooled_rate': 0.0, 'u1_pooled_rate': 0.0,
                   'u2b': {'coded': {'rate': 0.3, 'bar': 0.07}}}
        plain = {'u2_pooled_rate': 0.0, 'u1_pooled_rate': 0.0, 'u2b': {'coded': {'rate': 0.02}}}
        m = wm.unit_margin('order_certain_never', 'unresolved', planted, plain)
        self.assertEqual(m['U2(a)']['margin_in_slacks'], 4.0)
        self.assertEqual(m['U2(b) coded']['margin_in_slacks'], 4.6)
        self.assertFalse(m['U1 pooled']['fails'])
        census = {'c2_parity': {'test_absence_page.cjs': {'exit': 1, 'last_line': 'not ok'}, 'test_store_parity.cjs': {'exit': 0}}}
        self.assertEqual(wm.unit_margin('page_absence_as_presence', 'census', census)['c2_failing'], {'test_absence_page.cjs': 'not ok'})

    def test_the_coupled_path_cases_pass_unplanted_and_catch_the_bypass(self):
        for plant, caught in ((None, False), ('dead_drop_bypassed_coupled', True)):
            tally, fails = Counter(), Counter()
            with wm.planted(plant):
                wm.coupled_path_cases('w6-dev', 200, tally, fails, [])
            self.assertEqual(tally['(i) coupled-path cases'], 200)
            self.assertEqual(sum(fails.values()) >= 30, caught, (plant, dict(fails)))

    def test_s4_aims_an_absence_at_a_lone_hidden_first_step(self):
        hs = [{'id': '@index_start', 'concept': 'x', 'occurrence': 'first', 'derived': None}]
        seen = Counter()
        for k in range(200):
            q = {'steps': [{'id': 'A', 'concept': 'y', 'occurrence': 'any'}, {'id': 'B', 'concept': 'z', 'occurrence': 'last'}],
                 'relations': []}
            wm.with_w6_world(random.Random(f'w6-dev-aim-{k}'), q, None, hs, coded=True)
            h = wm.hidden_absences(q, {'@index_start'})
            seen['aimed'] += bool(h)
            seen['to an any step'] += any(r['to'] == 'A' for r in h)
            first = next((r for r in q['relations'] if r['kind'] == 'absent' and r['id'] != 'w6:noH'), None)
            seen['widened'] += first is not None and first['concept'] == ['x', 'y', 'z']
        self.assertGreater(seen['aimed'], 150)
        self.assertEqual(seen['to an any step'], seen['aimed'])
        self.assertGreater(seen['widened'], 150)
        q = {'steps': [{'id': 'A', 'concept': 'x', 'occurrence': 'first'}, {'id': 'B', 'concept': 'z', 'occurrence': 'any'}],
             'relations': []}
        wm.with_w6_world(random.Random('w6-dev-aim-merge'), q, None, hs)
        self.assertEqual(wm.hidden_absences(q, {'@index_start'}), [])      # c2 would merge it into A: c3 cannot apply

    def test_s4_puts_a_new_nth_step_inside_an_absence_of_its_own_concept(self):
        hs = [{'id': '@index_end', 'concept': 'x', 'occurrence': 'last', 'derived': None}]
        q = {'steps': [{'id': 'A', 'concept': 'z', 'occurrence': 'any'}, {'id': 'B', 'concept': 'y', 'occurrence': 'first'}],
             'relations': [absent('w6:no0', 'A', 'B', 'z')]}
        conditions = wm.aim_derived_on_x(random.Random('w6-dev-aim-nth'), q, None, hs)
        n = q['steps'][-1]
        self.assertEqual((n['id'], n['concept'], n['occurrence']), ('C', 'y', 'any'))
        self.assertEqual([s['concept'] for s in q['steps'][:2]], ['x', 'x'])
        self.assertIn(q['relations'][0]['concept'], ('y', ['x', 'y']))
        self.assertEqual(set(conditions['steps']['C']['occurrence']) <= {'nth', 'nth_last'}, True)
        inside = [(r['from'], r['to'], r['min']) for r in q['relations'] if r['kind'] == 'after']
        self.assertEqual(inside, [('A', 'C', 1), ('C', 'B', 1)])
        blocked = {'steps': [{'id': 'A', 'concept': 'x', 'occurrence': 'any'}], 'relations': [absent('w6:no0', 'A', 'START', 'x')]}
        self.assertIsNone(wm.aim_derived_on_x(random.Random('w6-dev-aim-nth'), blocked, None,
                                              [{'id': '@index_end', 'concept': 'z', 'occurrence': 'last'}]))

    def test_a_served_binding_is_read_beside_an_unresolved_status(self):
        self.assertEqual(wm.binding_of_served({'binding': {'A': 'e1'}}), {'A': 'e1'})
        self.assertEqual(wm.binding_of_served({'status': 'unresolved', 'unverified_match': {'binding': {'A': 'e2'}}}), {'A': 'e2'})
        self.assertIsNone(wm.binding_of_served({'status': 'none'}))

    def test_the_slow_set_is_disclosed_not_barred(self):
        spec = {'query': {'steps': [], 'relations': [{'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x'}]},
                'index': None}
        entries = [{'name': 'l2 slow: x', 'spec': spec, 'partial': False}, {'name': 'other', 'spec': spec, 'partial': False}]
        extra = {'l2': {'l2 slow: x': [[400, 400]] * 3, 'other': [[400, 400]] * 3}}
        yard = {'l2 slow: x': {'min': 100}, 'other': {'min': 100}}
        out = wm.l2_of(entries, extra, yard)
        self.assertEqual([n for n, _ in out['over_190_ms']], ['other'])
        self.assertEqual([n for n, _ in out['slow_set_over_190_ms (disclosed, no bar)']], ['l2 slow: x'])

    def test_every_correction_a_rule_names_exists(self):
        for rule, names in wm.CORRECTIONS_BY_RULE.items():
            self.assertIn(rule, wm.COMMANDS)
            for n in names:
                self.assertIn(n, wm.PLAN_CORRECTIONS, (rule, n))


class S1RelaxedReadingTests(unittest.TestCase):
    def test_the_relaxed_readings_are_named_and_banded(self):
        T = wm._T()
        none = {'status': 'none', 'complete': False, 'note': 'RELAXATION_ORDER_UNCERTAIN'}
        self.assertEqual(wm.s1_relaxed_readings(T, none, {'status': 'relaxed', 'certainty': 'possible', 'relaxations': ['w'],
                                                           'cost': '0.5', 'passed': False}, True),
                         ['an incomplete none, read as claiming nothing'])
        self.assertEqual(wm.s1_relaxed_readings(T, none, {'status': 'none', 'passed': False}, False), [])
        self.assertEqual(wm.s1_relaxed_readings(T, none, {'status': 'exact'}, True), [])      # narrowed (the reviewer's re-check)
        ref = mock.Mock(side_effect=AssertionError('compared'))
        V = type('V', (), {'differential_view': staticmethod(lambda r, reference=False: (r['status'],)),
                           'reported_bindings': staticmethod(lambda r: [])})
        for status, fails in (('exact', True), ('possible', True), ('relaxed', False), ('none', False)):
            with self.subTest(reference=status):
                wrong, skip = wm.s1_failures(V, ref, {}, {}, none, {'status': status}, True)
                self.assertEqual(bool(wrong), fails, wrong)
        poss = {'status': 'possible', 'complete': False, 'binding': {}, 'witness': {}}
        self.assertEqual(len(wm.s1_relaxed_readings(T, poss, {'status': 'possible'}, True)), 1)
        self.assertEqual(wm.s1_relaxed_readings(T, {**poss, 'complete': True}, {'status': 'possible'}, True), [])
        self.assertEqual([wm.budget_band({'search_budget': b}) for b in (1, 5, 6, 40, 41, 200)],
                         ['1-5', '1-5', '6-40', '6-40', '41-200', '41-200'])
