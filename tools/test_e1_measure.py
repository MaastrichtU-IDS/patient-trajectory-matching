"""E1c's tool (`tools/e1_measure.py`): the seed lists, the localisation ladder, the results not borne out by the oracle, the
concept stage's layer, the structural latency check, and a small arms run on the page's cohort. Synthetic data only."""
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
import e1_measure as em  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402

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
        self.assertEqual(em.seeds_of('page,6501-6503,6510'), (e0.COMMITTED, 6501, 6502, 6503, 6510))
        self.assertEqual(em.ARM_SEEDS[0], 6501)
        self.assertEqual(em.ARM_SEEDS[-1] + 1, em.ARM_EXTEND[0])
        self.assertEqual(em.ARM_EXTEND[-1], 6570)

    def test_seeds_are_not_E0bs(self):
        spent = set(em.ARM_SEEDS) | set(em.ARM_EXTEND)
        self.assertFalse(spent & set(e0.SOUNDNESS_SEEDS))


class LadderTests(unittest.TestCase):
    def test_stage_nodes_end_at_the_arm(self):
        for arm in em.AGAINST_G:
            self.assertEqual(em.stage_nodes(arm)[-1][1], arm)
        self.assertEqual([s for s, _ in em.stage_nodes('XT')], list(em.STAGES))
        self.assertEqual([s for s, _ in em.stage_nodes('X1T')], ['concepts', 'timing'])

    def test_a_move_is_attributed_to_the_first_stage_that_moves_it(self):
        g, ex = result('possible'), result('exact')
        for arm in ('X1', 'X', 'XT'):                           # moved at the first node and stays
            runs = fake_runs({'G': g, 'X1': ex, 'X': ex, 'X1T': ex, 'XT': ex, 'T': ex, 'GT': g})
            got = em.localise_moves(runs, NAME, arm)
            self.assertEqual((got['moved'], got['by_stage']['concepts'], got['unlocalised']), (1, 1, 0), arm)
        runs = fake_runs({'G': g, 'XT': ex, 'T': ex})           # only the last stage moves it
        got = em.localise_moves(runs, NAME, 'XT')
        self.assertEqual(got['by_stage'], {'concepts': 0, 'assertion_experiencer': 0, 'timing': 1})
        runs = fake_runs({'G': g, 'X1': g, 'X': ex, 'XT': ex, 'T': ex})
        self.assertEqual(em.localise_moves(runs, NAME, 'XT')['by_stage']['assertion_experiencer'], 1)
        runs = fake_runs({'G': g, 'GT': ex, 'T': ex})
        self.assertEqual(em.localise_moves(runs, NAME, 'GT')['by_stage']['timing'], 1)

    def test_a_result_that_does_not_move_is_not_counted(self):
        runs = fake_runs({'G': result('possible')})
        for arm in em.AGAINST_G:
            self.assertEqual(em.localise_moves(runs, NAME, arm)['moved'], 0)


class OracleTests(unittest.TestCase):
    def test_not_borne_out_by_kind_and_stage(self):
        exact, none, possible = result('exact'), result('none'), result('possible')
        runs = fake_runs({'G': possible, 'X1': possible, 'X': exact, 'XT': exact, 'T': none})
        got = em.not_borne_out(runs, NAME, 'XT')
        self.assertEqual((got['not_borne_out'], got['by_kind'], got['by_stage']),
                         (1, {'exact': 1}, {'assertion_experiencer': 1}))
        self.assertEqual(got['by_status_pair'], {'exact vs T none': 1})
        runs = fake_runs({'G': none, 'X1': none, 'X': none, 'XT': none, 'T': exact})
        got = em.not_borne_out(runs, NAME, 'X')
        self.assertEqual((got['by_kind'], got['by_stage']), ({'complete_none': 1}, {'concepts': 1}))
        self.assertEqual(em.not_borne_out(runs, NAME, 'G')['by_stage'], {'gold': 1})

    def test_agreement_is_borne_out(self):
        runs = fake_runs({'G': result('exact'), 'T': result('exact')})
        for arm in em.CONTRADICTORS:
            self.assertEqual(em.not_borne_out(runs, NAME, arm)['not_borne_out'], 0)
        runs = fake_runs({'G': result('unresolved'), 'T': result('none')})   # an arm that decides nothing
        self.assertEqual(em.not_borne_out(runs, NAME, 'XT')['not_borne_out'], 0)

    def test_the_full_matrix_and_the_undercount_directions(self):
        none, possible, exact = result('none'), result('possible'), result('exact')
        runs = fake_runs({'G': none, 'X1': none, 'X': possible, 'XT': possible, 'T': none})
        got = em.against_T(runs, NAME, 'XT')
        self.assertEqual(got['all_matrix_T_to_arm'], {'none -> possible': 1})
        self.assertEqual(got['t_none_x_possible'], {'total': 1, 'by_stage': {'assertion_experiencer': 1}})
        self.assertEqual(got['t_decided_x_undecided']['total'], 1)
        self.assertEqual(got['t_none_x_exact']['total'], 0)
        runs = fake_runs({'G': exact, 'X1': exact, 'X': exact, 'XT': none, 'T': exact})
        got = em.against_T(runs, NAME, 'XT')
        self.assertEqual(got['t_exact_x_none'], {'total': 1, 'by_stage': {'timing': 1}})

    def test_world_classes_join_the_stages(self):
        exact, none, possible = result('exact'), result('none'), result('possible')
        runs = fake_runs({'G': possible, 'X1': exact, 'X': exact, 'XT': exact, 'T': possible})
        runs[1]['world'] = {'XT': {NAME: {'P': 'concept_true_somewhere'}}}
        got = em.not_borne_out(runs, NAME, 'XT')
        self.assertEqual(got['against_the_world'], {'concept_true_somewhere': 1})
        self.assertEqual(got['against_the_world_by_stage'], {'concepts: concept_true_somewhere': 1})
        self.assertEqual(em.not_borne_out(runs, NAME, 'G')['against_the_world'], {})

    def test_a_move_undone_later_is_counted_apart(self):
        g, ex = result('possible'), result('exact')
        runs = fake_runs({'G': g, 'X1': ex, 'X': g, 'XT': g, 'T': g})
        got = em.localise_moves(runs, NAME, 'XT')
        self.assertEqual((got['moved'], got['moves_undone']), (0, {'concepts': 1, 'assertion_experiencer': 0}))

    def test_identity_and_digests(self):
        runs = fake_runs({'G': result('exact')})
        self.assertTrue(em.identity(runs, [NAME], 'G', 'GL'))
        runs[1]['arms']['GL'][NAME]['digest'] = 'other'
        self.assertFalse(em.identity(runs, [NAME], 'G', 'GL'))

    def test_the_result_digest_leaves_timings_out(self):
        a = {'x': 1, 'timings_seconds': {'by_arm': {'G': 1.0}}}
        b = {'x': 1, 'timings_seconds': {'by_arm': {'G': 9.0}}}
        self.assertEqual(em.result_digest(a), em.result_digest(b))
        self.assertNotEqual(em.result_digest(a), em.result_digest({'x': 2}))


class WorldTests(unittest.TestCase):
    ANCESTORS = {'seizure': ['symptom']}
    TRUTH = [{'concept': 'seizure', 'kind': 'phenotype', 'day': 1}]

    def classify(self, mention, gold):
        return em.classify_mention('P', self.TRUTH, self.ANCESTORS, mention, gold)

    def test_mentions_are_classified_against_gold_and_the_truth(self):
        m = {'concept': 'seizure', 'span': [10, 20]}
        present = {'concept': 'seizure', 'span': [12, 18], 'assertion': 'present', 'experiencer': 'patient'}
        family = {**present, 'experiencer': 'family'}
        self.assertEqual(self.classify(m, [present]), 'gold_supported')
        self.assertEqual(self.classify(m, [family]), 'false_in_world')
        self.assertEqual(self.classify(m, []), 'concept_true_somewhere')               # a truth event carries the concept
        self.assertEqual(self.classify({'concept': 'ataxia', 'span': [1, 2]}, []), 'false_in_world')
        self.assertEqual(self.classify(m, [{**present, 'span': [30, 40]}]), 'concept_true_somewhere')  # no overlap

    def test_results_take_the_worst_of_their_bound_mentions(self):
        notes = {('P', 'R1'): [{'concept': 'seizure', 'span': [0, 5]}, {'concept': 'ataxia', 'span': [6, 9]}]}
        gold = {('P', 'R1'): []}
        run = lambda binding, claim='exact': em.classify_result('P', self.TRUTH, self.ANCESTORS, claim, binding, 'possible',
                                                                notes, gold)
        self.assertEqual(run({'A': 'letters/R1#m0'}), 'concept_true_somewhere')
        self.assertEqual(run({'A': 'letters/R1#m0', 'B': 'letters/R1#m1'}), 'false_in_world')
        self.assertEqual(run({'A': 'coded/E1'}), 'dropped_event')
        self.assertEqual(run({}, 'complete_none'), 'missed_by_extractor')
        self.assertEqual(em.classify_result('P', self.TRUTH, self.ANCESTORS, None, {}, 'none', notes, gold, 'excluded'),
                         'excluded_differs')
        self.assertEqual(em.classify_result('P', self.TRUTH, self.ANCESTORS, None, {}, 'excluded', notes, gold, 'excluded'),
                         'relaxed_unclassified')


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e1c-test-')
        cls.cohort = e0.generate(e0.COMMITTED, Path(cls.tmp.name) / 'page.json')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class ConceptStageTests(Fixture):
    def test_concepts_stage_takes_gold_readings_and_keeps_the_extracted_mentions(self):
        layers, counts = em.layers_of(self.cohort)
        gold, full, staged = layers['gold'], layers['full'], layers['ext_concepts']
        self.assertEqual(counts['mentions'], full['header']['mention_count'])
        self.assertEqual(counts['matched'] + counts['unmatched'], counts['mentions'])
        self.assertGreater(counts['matched'], 0)
        for a, b in zip(full['notes'], staged['notes']):        # the same mentions, concepts and spans
            self.assertEqual([(m['span'], m['concept']) for m in a['annotations']],
                             [(m['span'], m['concept']) for m in b['annotations']])
        gold_of = {(e['patient_id'], e['source'], e['record_id']): e['annotations'] for e in gold['notes']}
        changed = 0
        for a, b in zip(full['notes'], staged['notes']):
            for m, s in zip(a['annotations'], b['annotations']):
                same = [g for g in gold_of[(b['patient_id'], b['source'], b['record_id'])] if g['concept'] == s['concept']
                        and em.overlap(g['span'], s['span']) > 0]
                if same:
                    self.assertIn((s['assertion'], s['experiencer']), [(g['assertion'], g['experiencer']) for g in same])
                else:
                    self.assertEqual((s['assertion'], s['experiencer']), (m['assertion'], m['experiencer']))
                changed += (m['assertion'], m['experiencer']) != (s['assertion'], s['experiencer'])
        self.assertGreater(changed, 0)
        ml.check_layer(self.cohort, staged)
        self.assertEqual(staged['header']['kind'], 'extracted')

    def test_the_gold_layer_arm_converts_as_the_cohort_itself(self):
        layers, _ = em.layers_of(self.cohort)
        for timing in (em.D30, em.NORM):
            a = ml.synthetic_ingest(self.cohort, timing, True, em.gc, layers['gold'])
            b = em.sm.synthetic_ingest(self.cohort, timing, True, em.gc)
            self.assertEqual(ml.canonical(a['patients']), ml.canonical(b['patients']))


class StructureTests(unittest.TestCase):
    def test_no_module_outside_the_e1_tools_imports_the_layer_path_or_this_tool(self):
        # Later increments that build on the layer by design are named here, not in e1_measure.py (which E1c's report binds):
        # E3a's linker post-processes the layer's output (decision log, E3a); E1d's evaluator reads the layer path.
        later = {'patterns/mention_link.py', 'tools/e3_measure.py', 'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                 'tools/e3d_measure.py', 'tools/e0c_measure.py'}
        self.assertEqual(sorted(set(em.importers()) - later), [])

    def test_artifacts_exist(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)

    def test_the_report_binds_every_file_of_the_extractor(self):
        found = {f.relative_to(ROOT).as_posix() for d in ('tools/extraction', 'tools/extraction2')
                 for f in (ROOT / d).rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix != '.pyc'}
        self.assertTrue(found <= set(em.ARTIFACTS))
        for needed in ('tools/extraction/lexicon.py', 'tools/extraction/data/lexicon.json', 'tools/extraction/context.py',
                       'tools/extraction/textproc.py', 'tools/extraction2/data/blind_additions_2.json',
                       'tools/extraction/data/blind_additions.json', 'tools/extract_mentions2.py'):
            self.assertIn(needed, em.ARTIFACTS)

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        if subprocess.run(['git', 'cat-file', '-e', em.BASE], cwd=ROOT, capture_output=True).returncode:
            self.skipTest('the base commit is not in this clone')
        # A branch-scope gate for E1c's own PR: once E1c is merged (82816e9), every later increment changes files E1c
        # never listed, so the check no longer describes E1c's branch (found when E3a's CI ran it).
        if not subprocess.run(['git', 'merge-base', '--is-ancestor', '82816e9', 'HEAD'], cwd=ROOT,
                              capture_output=True).returncode:
            self.skipTest('E1c is merged (82816e9); its branch-scope check applied to its own PR')
        stray = [f for f in em.changed_since(em.BASE) if f not in em.ALLOWED_CHANGES]
        self.assertEqual(stray, [])

    def test_the_tool_imports_the_earlier_modules_and_edits_none(self):
        text = (ROOT / 'tools/e1_measure.py').read_text(encoding='utf-8')
        for name in ('e0_measure', 'e1_gold_layer', 'extract_mentions2'):
            self.assertIn(f'import {name} as', text)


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
        self.assertNotIn('moves_localised', report['ruled'])
        self.assertTrue(report['ruled']['coded_only_identical']['coded_only_candidates_per_cohort_above_0'])
        self.assertTrue(report['ruled']['gold_layer_equals_gold']['stated_candidates_per_cohort_above_0'])
        shown = report['reported']
        self.assertEqual(set(shown['not_borne_out_against_the_world']), set(em.EXTRACTED))
        self.assertEqual(set(shown['T_to_arm_matrices'][em.STATED[3]]), set(em.EXTRACTED))
        self.assertIn('moves_undone_at_a_later_stage', shown)
        self.assertEqual(report['result_sha256'], em.result_digest(report))
        self.assertEqual(report['seeds_used'], [e0.COMMITTED])
        self.assertEqual(set(report['reported']['usefulness']), set(em.STATED))
        for n in em.STATED:
            self.assertEqual(set(report['reported']['usefulness'][n]), set(em.SHOWN))
            for arm in em.RULED_CLEAN:
                self.assertEqual(report['reported']['not_borne_out_by_T'][n][arm]['not_borne_out'], 0)
        self.assertGreater(report['reported']['concepts_stage']['matched'], 0)
        again = Path(self.tmp.name) / 'again.json'
        em.main(['arms'] + args + ['--output', str(again)])
        self.assertEqual(em.main(['same', str(out), str(again)]), 0)


if __name__ == '__main__':
    unittest.main()
