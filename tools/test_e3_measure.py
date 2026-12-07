"""E3b's tool (`tools/e3_measure.py`): the seed lists, the ladder with its `linking` stage, the oracle's premise relations, the
page-against-linker comparison, the structural check, and a one-cohort arms run on the page's cohort. Synthetic data only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_evaluate as ev  # noqa: E402
import e3_measure as em  # noqa: E402

NAME = em.STATED[3]
NODE = os.environ.get('NODE', 'node')


def result(status, **kw):
    return {'status': status, 'complete': True, **kw}


def fake_runs(by_arm):
    """One seed, one case, one patient: `by_arm` maps an arm to its result (arms not given copy G's)."""
    arms = {}
    for arm in em.ARMS:
        r = by_arm.get(arm, by_arm['G'])
        arms[arm] = {NAME: {'results': {'P': r}, 'with_candidate': ['P'], 'seconds': 0.0, 'digest': 'd'}}
    return {1: {'arms': arms, 'keys': {'P': 'C002'}}}


class SeedTests(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual(em.ARM_SEEDS[0], 6761)
        self.assertEqual(em.ARM_SEEDS[-1] + 1, em.ARM_EXTEND[0])
        self.assertEqual(em.ARM_EXTEND[-1], 6830)
        self.assertEqual(em.seeds_of('page,6761-6762'), (e0.COMMITTED, 6761, 6762))

    def test_seeds_are_not_spent(self):
        mine = set(em.ARM_SEEDS) | set(em.ARM_EXTEND)
        for spent in (set(e0.SOUNDNESS_SEEDS), set(em1.ARM_SEEDS) | set(em1.ARM_EXTEND), set(ev.RULED_SEEDS),
                      set(ev.PROBE_SEEDS) - {e0.COMMITTED}):
            self.assertFalse(mine & spent)


class LadderTests(unittest.TestCase):
    def test_every_path_ends_at_its_arm_and_uses_known_stages(self):
        for arm in em.AGAINST_G:
            nodes = em.stage_nodes(arm)
            self.assertEqual(nodes[-1][1], arm)
            self.assertTrue({s for s, _ in nodes} <= set(em.STAGES))
            self.assertIn(nodes[-1][0], em.STAGES)
        self.assertEqual([s for s, _ in em.stage_nodes('XTK')], list(em.STAGES))
        self.assertEqual([s for s, _ in em.stage_nodes('GTK')], ['timing', 'linking'])
        self.assertEqual([s for s, _ in em.stage_nodes('GK')], ['linking'])
        self.assertEqual([s for s, _ in em.stage_nodes('XK')], ['concepts', 'assertion_experiencer', 'linking'])

    def test_every_arm_has_a_spec_and_the_linked_ones_are_flagged(self):
        self.assertEqual({a for a, s in em.ARM_SPEC.items() if s and s[2]}, {'GK', 'GTK', 'XK', 'XTK'})
        self.assertEqual({a for a, s in em.ARM_SPEC.items() if s is None}, {'G', 'GT', 'T'})
        self.assertTrue(set(em.SHOWN) <= set(em.ARMS))

    def test_a_move_is_attributed_to_the_linking_stage(self):
        g, ex = result('possible'), result('exact')
        runs = fake_runs({'G': g, 'GT': g, 'GK': ex, 'GTK': ex, 'T': ex})
        got = em.localise_moves(runs, NAME, 'GK')
        self.assertEqual((got['moved'], got['by_stage']['linking'], got['unlocalised']), (1, 1, 0))
        got = em.localise_moves(runs, NAME, 'GTK')                       # timing leaves it, linking moves it
        self.assertEqual((got['by_stage']['timing'], got['by_stage']['linking']), (0, 1))
        runs = fake_runs({'G': g, 'GT': ex, 'GTK': ex, 'T': ex})
        got = em.localise_moves(runs, NAME, 'GTK')
        self.assertEqual((got['by_stage']['timing'], got['by_stage']['linking']), (1, 0))
        self.assertEqual(em.localise_moves(runs, NAME, 'GTK', 'GT')['moved'], 0)          # nothing past GT
        runs = fake_runs({'G': g, 'X1': g, 'X': g, 'XT': ex, 'XTK': ex, 'T': ex})
        got = em.localise_moves(runs, NAME, 'XTK')
        self.assertEqual(got['by_stage'], {'concepts': 0, 'assertion_experiencer': 0, 'timing': 1, 'linking': 0})

    def test_a_move_undone_by_linking_is_counted_apart(self):
        g, ex = result('possible'), result('exact')
        runs = fake_runs({'G': g, 'GT': ex, 'GTK': g, 'T': g})
        got = em.localise_moves(runs, NAME, 'GTK')
        self.assertEqual((got['moved'], got['moves_undone']['timing']), (0, 1))

    def test_not_borne_out_is_localised_and_gold_arms_are_clean_by_agreement(self):
        exact, none, possible = result('exact'), result('none'), result('possible')
        runs = fake_runs({'G': possible, 'GT': possible, 'GK': possible, 'GTK': exact, 'T': none})
        got = em.not_borne_out(runs, NAME, 'GTK')
        self.assertEqual((got['not_borne_out'], got['by_stage'], got['by_kind']), (1, {'linking': 1}, {'exact': 1}))
        self.assertEqual(em.not_borne_out(runs, NAME, 'G')['not_borne_out'], 0)
        runs = fake_runs({'G': exact, 'T': exact})
        for arm in em.CONTRADICTORS:
            self.assertEqual(em.not_borne_out(runs, NAME, arm)['not_borne_out'], 0)

    def test_a_linked_gold_result_more_decided_than_t_is_world_classified(self):
        exact, possible = result('exact'), result('possible')
        runs = fake_runs({'G': possible, 'GT': possible, 'GK': possible, 'GTK': exact, 'T': possible})
        runs[1]['world'] = {'GTK': {NAME: {'P': 'false_in_world'}}}
        got = em.not_borne_out(runs, NAME, 'GTK')
        self.assertEqual((got['against_the_world'], got['against_the_world_by_stage']),
                         ({'false_in_world': 1}, {'linking: false_in_world': 1}))
        self.assertEqual(em.not_borne_out(runs, NAME, 'GT')['against_the_world'], {})
        self.assertEqual(em.LINKED_GOLD, ('GK', 'GTK'))

    def test_t_to_arm_directions_use_the_linking_stage(self):
        none, possible = result('none'), result('possible')
        runs = fake_runs({'G': none, 'X1': none, 'X': none, 'XT': none, 'XK': possible, 'XTK': possible, 'T': none})
        got = em.against_T(runs, NAME, 'XTK')
        self.assertEqual(got['t_none_x_possible'], {'total': 1, 'by_stage': {'linking': 1}})


class PremiseTests(unittest.TestCase):
    def test_relation_of_the_oracle_to_an_arm(self):
        self.assertEqual(em.relation([5, 6], [0, 9]), 'T_inside_arm')
        self.assertEqual(em.relation([0, 9], [0, 9]), 'T_inside_arm')
        self.assertEqual(em.relation([0, 9], [3, 4]), 'arm_inside_T')
        self.assertEqual(em.relation([0, 5], [3, 9]), 'overlap')
        self.assertEqual(em.relation([0, 2], [3, 9]), 'disjoint')


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e3b-test-')
        cls.path = Path(cls.tmp.name) / 'page.json'
        cls.cohort = e0.generate(e0.COMMITTED, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class ContainmentTests(Fixture):
    def test_nesting_and_soundness_hold_on_the_pages_cohort(self):
        linked = {}
        for arm in em.GOLD_ARMS:
            spec = em.ARM_SPEC[arm]
            if spec:
                linked[arm] = em.linked_patients(self.cohort, None, spec[1])[0]
        counts, violations = em.containment(self.cohort, linked)
        self.assertEqual(violations, [])
        self.assertGreater(counts['narrowed_by_linking'], 0)
        self.assertEqual(counts['G_T_inside_arm'], counts['mentions'])
        self.assertEqual(counts['GT_T_inside_arm'], counts['mentions'])
        for arm in em.GOLD_ARMS:
            self.assertEqual(sum(counts.get(f'{arm}_{r}', 0) for r in ('T_inside_arm', 'arm_inside_T', 'overlap'))
                             + counts.get('oracle_refused_kept', 0), counts['mentions'])


class PageLinkingTests(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            cls.tmp.cleanup()
            raise unittest.SkipTest('node is not available')

    def test_page_and_linker_agree_mostly_and_the_timed_links_are_right(self):
        got = em.page_linking(self.cohort, self.path, NODE)
        self.assertEqual(got['joined'], got.get('refused', 0) + sum(
            got.get(k, 0) for k in ('agree_both_linked_same_happening', 'differ_both_linked_different_happening',
                                    'differ_e3a_linked_page_spoken', 'agree_both_unlinked_e3a_nil',
                                    'agree_both_unlinked_e3a_ambiguous', 'agree_both_unlinked_e3a_unsupported')
            + tuple(k for k in got if k.startswith('differ_page_linked_e3a_'))))
        self.assertEqual(got.get('only_e3a', 0), 0)
        self.assertGreater(got['agree_both_linked_same_happening'], got['joined'] // 2)
        self.assertEqual(got.get('e3a_timed_partial', 0) + got.get('e3a_timed_wrong', 0), 0)    # E3a: 0 wrong timed links
        self.assertGreater(got['e3a_timed_pure'], 0)


class GapTests(unittest.TestCase):
    def test_a_mention_class_follows_the_linker_decision(self):
        self.assertEqual(em.gap_class({'status': 'nil', 'kind': 'phenotype'}), 'nil_or_ambiguous')
        self.assertEqual(em.gap_class({'status': 'ambiguous', 'kind': 'medication'}), 'nil_or_ambiguous')
        self.assertEqual(em.gap_class({'status': 'linked', 'kind': 'phenotype'}), 'phenotype')
        self.assertEqual(em.gap_class({'status': 'linked', 'kind': 'gene'}), 'gene')
        self.assertEqual(em.gap_class({'status': 'linked', 'kind': 'medication'}), 'medication_diagnosis')


class StructureTests(unittest.TestCase):
    def test_no_module_outside_the_e3_tools_imports_the_linker_or_these_tools(self):
        # E5a's tool imports E3b's by design (decision log, E5a); no other module does.
        self.assertEqual(sorted(set(em.importers()) - {'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                           'demos/mockups/store_served.py', 'tools/e3d_measure.py',
                                                           'tools/e0c_measure.py'}), [])

    def test_artifacts_exist_and_bind_the_linker_the_extractor_and_the_page_script(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        for needed in ('patterns/mention_link.py', 'tools/e3_measure.py', 'tools/e3_evaluate.py', 'tools/e1_measure.py',
                       'demos/mockups/d47_page.cjs', 'tools/extraction/data/medspacy/en_section_patterns.json',
                       'tools/extraction/lexicon.py', 'tools/extraction/data/lexicon.json',
                       'tools/extraction2/data/blind_additions_2.json', 'tools/extract_mentions2.py',
                       'patterns/mention_layer.py'):
            self.assertIn(needed, em.ARTIFACTS)
        found = {f.relative_to(ROOT).as_posix() for d in ('tools/extraction', 'tools/extraction2')
                 for f in (ROOT / d).rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix != '.pyc'}
        self.assertTrue(found <= set(em.ARTIFACTS))

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        # Against the merge base with origin/main, so the check describes only the branch's own changes and never goes
        # stale after the merge (E1c's and E3a's gates both did).
        base, reason = em.merge_base()
        if base is None:
            self.skipTest(reason)
        # A branch-scope check describes its own increment's branch: once the increment's report is in the merge base's tree it is
        # merged and the check skips (the convention for every later increment; decision log, E5a).
        # Both the tool and the report must be there: a record-only merge (the report without the tool, as with E1b) must not silence it.
        merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                     for f in ('tools/e3_measure.py', 'verification/e3b-arms-report.json'))
        if merged:
            self.skipTest('E3b is merged: its tool and its report are in the merge base')
        stray = [f for f in em.changed_since(base) if f not in em.ALLOWED_CHANGES]
        self.assertEqual(stray, [])

    def test_the_structure_report_is_not_met_without_a_base(self):
        saved = em.merge_base
        em.merge_base = lambda: (None, 'origin/main is not available in this clone')
        try:
            got = em.structure_report()
        finally:
            em.merge_base = saved
        self.assertEqual((got['base'], got['skipped'], got['met']), (None, 'origin/main is not available in this clone', False))

    def test_the_tool_imports_the_earlier_modules_and_edits_none(self):
        text = (ROOT / 'tools/e3_measure.py').read_text(encoding='utf-8')
        for line in ('import e0_measure as e0', 'import e1_measure as em', 'import e3_evaluate as ev',
                     'from patterns import mention_link as lk'):
            self.assertIn(line, text)
        for earlier in ('tools/e1_measure.py', 'tools/e3_evaluate.py', 'tools/e0_measure.py', 'patterns/mention_link.py'):
            self.assertNotIn(earlier, em.ALLOWED_CHANGES)


class ArmsRunTests(Fixture):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        try:
            import duckdb  # noqa: F401
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (ImportError, OSError, subprocess.CalledProcessError):
            cls.tmp.cleanup()
            raise unittest.SkipTest('DuckDB or node is not available')

    def test_a_small_arms_run_on_the_pages_cohort(self):
        out = Path(self.tmp.name) / 'report.json'
        args = ['--seeds', 'page', '--extend', 'none', '--node', NODE]
        em.main(['arms'] + args + ['--output', str(out)])
        report = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(report['profile'], em.PROFILE)
        for key, value in report['ruled'].items():
            self.assertTrue(value['met'], key)
        self.assertTrue(report['met_ruled_items'])
        self.assertTrue(report['consistency']['met'])
        self.assertTrue(report['ruled']['lower_bounds']['timed_links_per_cohort_above_0']['GTK'])
        self.assertEqual(report['result_sha256'], em.result_digest(report))
        self.assertEqual(report['seeds_used'], [e0.COMMITTED])
        shown = report['reported']
        self.assertEqual(set(shown['not_borne_out_against_the_world']), set(em.WORLD_ARMS))
        diagnostic = report['reported']['linked_arms_world_diagnostic']
        self.assertTrue(diagnostic['every_failure_classified'])
        self.assertNotIn('linked_arms_not_false_in_world', report['ruled'])
        self.assertIn('closed_by_phenotype_counterfactual', report['reported']['gap_T_exact_GTK_not'][NAME])
        self.assertEqual(set(shown['T_to_arm_matrices'][NAME]), set(em.EXTRACTED))
        self.assertIn('page_rule5_against_linked_v1', shown)
        gap = shown['gap_T_exact_GTK_not'][NAME]
        self.assertEqual(sum(gap['by_combination'].values()), gap['results'])
        self.assertEqual(set(gap['by_class']), set(em.GAP_CLASSES))
        self.assertGreater(shown['page_rule5_against_linked_v1']['agreement_share'], 0.5)
        self.assertEqual(set(shown['usefulness']), set(em.STATED))
        for n in em.STATED:
            self.assertEqual(set(shown['usefulness'][n]), set(em.SHOWN))
            for arm in em.RULED_CLEAN:
                self.assertEqual(shown['not_borne_out_by_T'][n][arm]['not_borne_out'], 0)
        self.assertGreater(shown['link_counts']['GTK']['timed_medication'], 0)
        for f in em.ARTIFACTS:
            self.assertIn(f, report['artifacts'])
        again = Path(self.tmp.name) / 'again.json'
        em.main(['arms'] + args + ['--output', str(again)])
        self.assertEqual(em.main(['same', str(out), str(again)]), 0)


if __name__ == '__main__':
    unittest.main()
