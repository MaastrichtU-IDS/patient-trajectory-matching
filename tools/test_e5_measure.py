"""E5a's tool (`tools/e5_measure.py`): the seeds, the decision rule and the ruled checks (each shown able to fail), the anchored
request writer, the fidelity check against the server, the structural check, and a one-cohort arms run on the page's cohort.
Synthetic data only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_evaluate as ev  # noqa: E402
import e3_measure as e3  # noqa: E402
import e5_measure as em  # noqa: E402

NAME = em.STATED[3]
NODE = os.environ.get('NODE', 'node')


def gap_run(g, candidates, gap=None, templates=1):
    """A fake cohort whose stated templates carry `g` closable gap results in all and `candidates` GTK candidates in all."""
    names = list(em.STATED)[:templates]
    run = {'gap': {n: {'g': 0, 'g_exact': 0, 'g_none': 0, 'g_relaxed': 0, 'g_among_candidates': 0, 'g_vs_GT': 0, 'results': 0} for n in em.STATED},
           'arms': {'GTK': {n: {'with_candidate': []} for n in em.STATED}}}
    run['gap'][names[0]] = {'g': g, 'g_exact': g, 'g_none': 0, 'g_relaxed': 0, 'g_among_candidates': g, 'g_vs_GT': g, 'results': g if gap is None else gap}
    run['arms']['GTK'][names[0]]['with_candidate'] = [f'P{i}' for i in range(candidates)]
    return {1: run}


class SeedTests(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual(em.ARM_SEEDS[0], 6901)
        self.assertEqual(em.ARM_SEEDS[-1] + 1, em.ARM_EXTEND[0])
        self.assertEqual(em.ARM_EXTEND[-1], 6960)
        self.assertEqual(em.seeds_of('page,6901-6902'), (e0.COMMITTED, 6901, 6902))

    def test_seeds_are_not_spent(self):
        mine = set(em.ARM_SEEDS) | set(em.ARM_EXTEND)
        for spent in (set(e0.SOUNDNESS_SEEDS), set(em1.ARM_SEEDS) | set(em1.ARM_EXTEND), set(ev.RULED_SEEDS),
                      set(ev.PROBE_SEEDS) - {e0.COMMITTED}, set(e3.ARM_SEEDS) | set(e3.ARM_EXTEND), {4601, 5201, 5202, 5203}):
            self.assertFalse(mine & spent)


class DecisionRuleTests(unittest.TestCase):
    """The pre-registered rule: g <= 5 and g <= 1% of the stated candidates -> no phenotype timer for the page's templates."""

    def outcome(self, g, candidates):
        return em.decision_rule(gap_run(g, candidates))['outcome']

    def test_the_thresholds_are_the_registered_ones(self):
        self.assertEqual((em.MAX_G, em.MAX_SHARE), (5, 0.01))

    def test_not_needed_at_and_under_both_thresholds(self):
        self.assertEqual(self.outcome(0, 1000), 'phenotype_timer_not_needed_for_the_pages_templates')
        self.assertEqual(self.outcome(5, 500), 'phenotype_timer_not_needed_for_the_pages_templates')      # 5 <= 5 and 1.0%

    def test_needed_when_either_threshold_is_exceeded(self):
        self.assertEqual(self.outcome(6, 100000), 'phenotype_timer_needed_E5b_proceeds')                 # over 5, tiny share
        self.assertEqual(self.outcome(5, 499), 'phenotype_timer_needed_E5b_proceeds')                    # 5 but over 1%
        self.assertEqual(self.outcome(1, 99), 'phenotype_timer_needed_E5b_proceeds')                     # share over 1%

    def test_no_candidates_never_reads_as_not_needed(self):
        self.assertEqual(self.outcome(0, 0), 'phenotype_timer_needed_E5b_proceeds')

    def test_g_is_pooled_over_every_stated_template_and_cohort(self):
        a, b = gap_run(3, 600)[1], gap_run(3, 600)[1]
        got = em.decision_rule({1: a, 2: b})
        self.assertEqual((got['g'], got['stated_candidates'], got['gap_not_closable_by_GTKP']), (6, 1200, 0))
        self.assertEqual(got['outcome'], 'phenotype_timer_needed_E5b_proceeds')
        got = em.decision_rule(gap_run(4, 600, gap=9))
        self.assertEqual((got['g'], got['gap_T_exact_GTK_not'], got['gap_not_closable_by_GTKP']), (4, 9, 5))

    def test_g_counts_every_kind_of_decision_gain(self):
        run = gap_run(2, 1000)
        run[1]['gap'][em.STATED[0]].update({'g': 5, 'g_none': 2, 'g_relaxed': 1})      # 2 exact + 2 none + 1 relaxed
        got = em.decision_rule(run)
        self.assertEqual((got['g'], got['g_exact'], got['g_none'], got['g_relaxed']), (5, 2, 2, 1))
        self.assertEqual(got['outcome'], 'phenotype_timer_not_needed_for_the_pages_templates')
        run[1]['gap'][em.STATED[0]].update({'g': 6, 'g_none': 3})                       # one more none tips it over 5
        self.assertEqual(em.decision_rule(run)['outcome'], 'phenotype_timer_needed_E5b_proceeds')

    def test_components_separate_exact_none_and_relaxed_gains(self):
        def r(status, **kw):
            return {'status': status, 'complete': True, **kw}
        relaxed = r('relaxed', certainty='exact', relaxations=['x'])
        arms = {'T': {NAME: {'results': {'E': r('exact'), 'N': r('none'), 'R': relaxed, 'S': r('exact')}}},
                'GTK': {NAME: {'results': {'E': r('possible'), 'N': r('possible'), 'R': r('possible'), 'S': r('exact')}}},
                'GT': {NAME: {'results': {p: r('possible') for p in 'ENRS'}}},
                'GTKP': {NAME: {'results': {'E': r('exact'), 'N': r('none'), 'R': relaxed, 'S': r('exact')}}}}
        got = em.components(arms, NAME, 'GTK')
        self.assertEqual({k: v for k, v in got.items()}, {'exact': ['E'], 'none': ['N'], 'relaxed': ['R']})
        self.assertEqual(sorted(sum(em.components(arms, NAME, 'GT').values(), [])), ['E', 'N', 'R', 'S'])
        arms['GTKP'][NAME]['results']['N'] = r('possible')                                # GTKP does not decide it: not a gain
        self.assertEqual(em.components(arms, NAME, 'GTK')['none'], [])


class RuledCheckTests(unittest.TestCase):
    """Each added ruled item can fail."""

    def test_stated_requests_must_be_anchored(self):
        ok = {1: {'anchor_modes': {n: 'index' for n in em.STATED}}}
        self.assertTrue(em.anchored_check(ok)['met'])
        point = {1: {'anchor_modes': {**{n: 'index' for n in em.STATED}, em.STATED[0]: 'point'}}}
        self.assertFalse(em.anchored_check(point)['met'])
        self.assertEqual(em.anchored_check(point)['not_anchored'], {'1': {em.STATED[0]: 'point'}})
        none = {1: {'anchor_modes': {n: 'none' for n in em.STATED}}}                  # E0b's pinned form is not the anchored form
        self.assertFalse(em.anchored_check(none)['met'])
        self.assertFalse(em.anchored_check({1: {'anchor_modes': {}}})['met'])         # nothing compared is not met
        self.assertFalse(em.anchored_check({1: {'anchor_modes': {n: 'index' for n in em.STATED[1:]}}})['met'])   # one template missing

    def test_the_negative_control_needs_a_closable_pinned_gap(self):
        def run(closable):
            return {'pinned': {n: {'candidates': 5, 'gap': closable, 'closable_by_GTKP': closable,
                                   'exact': {a: 0 for a in em.PINNED_ARMS}} for n in em.STATED}}
        self.assertTrue(em.negative_control({1: run(1)})['met'])
        self.assertFalse(em.negative_control({1: run(0)})['met'])

    def test_fidelity_is_not_met_without_the_pages_cohort(self):
        self.assertFalse(em.fidelity_check({6901: {}})['met'])
        self.assertTrue(em.fidelity_check({e0.COMMITTED: {'fidelity': {'cases': {}, 'identical': True}}})['met'])
        self.assertFalse(em.fidelity_check({e0.COMMITTED: {'fidelity': {'cases': {}, 'identical': False}}})['met'])


class RequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5a-test-')
        cls.path = Path(cls.tmp.name) / 'page.json'
        cls.cohort = e0.generate(e0.COMMITTED, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_page_default_is_anchored_and_the_pinned_form_is_not(self):
        anchored = em.requests_of(self.path, NODE)
        pinned = em.requests_of(self.path, NODE, 'pinned')
        self.assertEqual({c['name'] for c in anchored['cases']}, {c['name'] for c in pinned['cases']})
        for c in anchored['cases']:
            if c['name'] in em.STATED:
                self.assertEqual(c['anchor_mode'], 'index', c['name'])
                self.assertTrue(c['index'])
        for c in pinned['cases']:
            self.assertEqual(c['anchor_mode'], 'none', c['name'])
            self.assertNotIn('index', c)
        self.assertEqual(anchored['refusals'], e0.EXPECTED_REFUSALS)
        self.assertEqual(pinned['refusals'], e0.EXPECTED_REFUSALS)

    def test_the_anchored_windows_are_the_pages_base_windows_and_differ_from_the_pinned_ones(self):
        anchored = {c['name']: c for c in em.requests_of(self.path, NODE)['cases']}
        pinned = {c['name']: c for c in em.requests_of(self.path, NODE, 'pinned')['cases']}
        self.assertNotEqual(anchored[NAME]['windows'], pinned[NAME]['windows'])
        self.assertNotEqual(anchored[NAME]['query'], pinned[NAME]['query'])         # the hidden step is in the query

    def test_the_e0_writer_is_untouched_and_still_pins_the_point_windows(self):
        text = (ROOT / 'demos/mockups/e0_requests.cjs').read_text(encoding='utf-8')
        self.assertIn('indexAnchor: false', text)
        self.assertNotIn('--form', text)
        mine = (ROOT / em.REQUESTS).read_text(encoding='utf-8')
        self.assertIn("PINNED ? {indexAnchor: false} : {}", mine)

    def test_the_server_spec_carries_only_the_request_keys(self):
        import store_trajectory
        for c in em.requests_of(self.path, NODE)['cases']:
            self.assertTrue(set(em.server_spec(c)) <= store_trajectory.REQUEST_KEYS)
            self.assertIn('windows', em.server_spec(c))


class StructureTests(unittest.TestCase):
    def test_no_module_imports_this_tool_and_no_earlier_importer_check_is_tripped(self):
        # E3d's tool builds on this one by design (and on E3b's and E1c's), as E5a's does on E3b's; the served builder imports the linker.
        self.assertEqual(sorted(set(em.importers()) - {'tools/e3d_measure.py', 'tools/e0c_measure.py'}), [])
        self.assertEqual(sorted((set(em1.importers()) | set(e3.importers())) - em.IMPORTERS_OF_EARLIER
                                - {'tools/e1d_evaluate.py', 'demos/mockups/store_served.py', 'tools/e3d_measure.py',
                                   'tools/e0c_measure.py'}), [])

    def test_artifacts_exist_and_bind_the_anchored_path(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        for needed in ('tools/e5_measure.py', 'demos/mockups/e5_requests.cjs', 'demos/mockups/trajectory/store_request.js',
                       'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/store_trajectory.py',
                       'demos/mockups/e0_requests.cjs', 'tools/e3_measure.py', 'patterns/mention_link.py',
                       'tools/extraction/lexicon.py', 'tools/extraction2/data/blind_additions_2.json'):
            self.assertIn(needed, em.ARTIFACTS)
        self.assertTrue(set(e3.ARTIFACTS) <= set(em.ARTIFACTS))

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        base, reason = e3.merge_base()
        if base is None:
            self.skipTest(reason)
        # A branch-scope check describes its own increment's branch: once the increment's report is in the merge base's tree it is
        # merged and the check skips (the convention for every later increment; decision log, E5a).
        # Both the tool and the report must be there: a record-only merge (the report without the tool, as with E1b) must not silence it.
        merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                     for f in ('tools/e5_measure.py', 'verification/e5a-anchored-arms-report.json'))
        if merged:
            self.skipTest('E5a is merged: its tool and its report are in the merge base')
        stray = [f for f in e3.changed_since(base) if f not in em.ALLOWED_CHANGES]
        self.assertEqual(stray, [])

    def test_the_structure_report_is_not_met_without_a_base(self):
        saved = e3.merge_base
        e3.merge_base = lambda: (None, 'origin/main is not available in this clone')
        try:
            got = em.structure_report()
        finally:
            e3.merge_base = saved
        self.assertEqual((got['base'], got['skipped'], got['met']), (None, 'origin/main is not available in this clone', False))

    def test_the_tool_imports_the_earlier_modules_and_edits_none(self):
        text = (ROOT / 'tools/e5_measure.py').read_text(encoding='utf-8')
        for line in ('import e0_measure as e0', 'import e1_measure as em1', 'import e3_measure as e3',
                     'from patterns import store_conditions as sc'):
            self.assertIn(line, text)
        for earlier in ('tools/e1_measure.py', 'tools/e3_measure.py', 'tools/e3_evaluate.py', 'tools/e0_measure.py',
                        'patterns/mention_link.py', 'demos/mockups/e0_requests.cjs', 'demos/mockups/index_hull.py',
                        'demos/mockups/index_simplify.py', 'demos/mockups/store_trajectory.py',
                        'demos/mockups/trajectory/store_request.js'):
            self.assertNotIn(earlier, em.ALLOWED_CHANGES)

    def test_the_allowed_edits_to_earlier_tests_are_the_listed_ones(self):
        for f in ('patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'tools/test_e1_measure.py',
                  'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py'):
            self.assertIn(f, em.ALLOWED_CHANGES)


class ArmsRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (ImportError, OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('DuckDB or node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5a-run-')
        cls.out = Path(cls.tmp.name) / 'report.json'
        em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(cls.out)])
        cls.report = json.loads(cls.out.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_every_ruled_item_holds_on_the_pages_cohort(self):
        r = self.report
        self.assertEqual(r['profile'], em.PROFILE)
        self.assertEqual(set(r['ruled']), {'oracle_sound_for_gold_and_linked', 'coded_only_identical', 'templates_answered',
                                           'lower_bounds', 'anchored_requests', 'fidelity_to_the_server',
                                           'negative_control_pinned'})
        # E3d: the server now serves GK (`store_trajectory.STORE_LINK`), so E5a's fidelity rule, which compares its G arm with the
        # server, no longer holds on this tree; `verification/e3d-fidelity-report.json` supersedes it, and the two E5a reports
        # are HISTORICAL. Every other ruled item is as before.
        for key, value in r['ruled'].items():
            self.assertEqual(value['met'], key != 'fidelity_to_the_server', key)
        self.assertFalse(r['met_ruled_items'])
        self.assertTrue(r['consistency']['met'])
        self.assertEqual(r['result_sha256'], em.result_digest(r))
        self.assertEqual(r['seeds_used'], [e0.COMMITTED])
        for f in em.ARTIFACTS:
            self.assertIn(f, r['artifacts'])

    def test_the_anchored_arms_and_the_decision_rule_on_the_pages_cohort(self):
        u = self.report['reported']
        self.assertEqual(set(u['usefulness']), set(em.STATED))
        for n in em.STATED:
            self.assertEqual(set(u['usefulness'][n]), set(em.SHOWN))
            for arm in e3.RULED_CLEAN:
                self.assertEqual(u['not_borne_out_by_T'][n][arm]['not_borne_out'], 0)
        d = u['decision_rule']
        self.assertEqual(d['g'], d['g_exact'] + d['g_none'] + d['g_relaxed'])
        self.assertEqual(d['g_exact'], 0)
        self.assertLessEqual(d['g'], em.MAX_G)
        # One small cohort can sit over the 1% share (here 1 of 57); the outcome must simply follow the rule as written.
        self.assertGreater(d['stated_candidates'], 0)
        self.assertEqual(d['outcome'] == 'phenotype_timer_not_needed_for_the_pages_templates',
                         d['g'] <= em.MAX_G and d['g'] <= em.MAX_SHARE * d['stated_candidates'])
        self.assertEqual(set(u['residual_gaps_not_closable_by_GTKP']), set(em.STATED))
        self.assertGreater(u['pinned_form_comparison'][NAME]['closable_by_GTKP'], 0)   # E3b's pinned gap is still there
        self.assertEqual(set(self.report['ruled']['fidelity_to_the_server']['cases']), {
            n for n in em.STATED + em.CODED})

    def test_the_anchored_blank_template_reproduces_the_studys_page_figures(self):
        blank = self.report['reported']['usefulness'][NAME]
        self.assertEqual((blank['GT']['exact'], blank['GTK']['exact'], blank['T']['exact']), (39, 39, 39))

    @mock.patch('store_trajectory.STORE_TIME', None)
    def test_fidelity_can_fail(self):
        # A defect in the tool's own path (a narrowed window shifted by a minute) must show as a difference from the server.
        # E0d: the server now times mentions from their wording (`STORE_TIME`), which narrows this template's windows, so the
        # premise (the G arm answers it as the server does) holds only on E3d's served store: the test serves that one.
        cases = [c for c in em.requests_of(RequestTests_path(self.tmp), NODE)['cases'] if c['name'] == NAME]
        cohort_path = RequestTests_path(self.tmp)
        cohort = json.loads(cohort_path.read_text(encoding='utf-8'))
        snapshot = e0.build_arm(cohort, Path(self.tmp.name) / 'g-store', 'G')
        self.assertTrue(em.fidelity(cohort_path, cohort, snapshot, cases, self.tmp.name)['identical'])
        real = em.match_case

        def broken(store, births, case):
            result, windows, found = real(store, births, case)
            for r in result['results']:
                if r['status'] == 'exact':
                    r['status'] = 'possible'
                    break
            return result, windows, found
        em.match_case = broken
        try:
            got = em.fidelity(cohort_path, cohort, snapshot, cases, self.tmp.name)
        finally:
            em.match_case = real
        self.assertFalse(got['identical'])
        self.assertGreater(got['cases'][NAME]['results_differ'], 0)

        def shifted(store, births, case):
            result, windows, found = real(store, births, case)
            pid = next(p for p, w in windows.items() if w is not None)
            windows[pid] = {**windows[pid], 'start': windows[pid]['start'] + e0.MINUTE}
            return result, windows, found
        em.match_case = shifted
        try:
            got = em.fidelity(cohort_path, cohort, snapshot, cases, self.tmp.name)
        finally:
            em.match_case = real
        self.assertFalse(got['identical'])
        self.assertEqual((got['cases'][NAME]['results_differ'], got['cases'][NAME]['windows_differ']), (0, 1))

    def test_a_rerun_is_identical(self):
        again = Path(self.tmp.name) / 'again.json'
        em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(again)])
        self.assertEqual(em.main(['same', str(self.out), str(again)]), 0)


def RequestTests_path(tmp):
    path = Path(tmp.name) / 'page-cohort.json'
    if not path.exists():
        e0.generate(e0.COMMITTED, path)
    return path


if __name__ == '__main__':
    unittest.main()
