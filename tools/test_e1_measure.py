"""E1c's tool (`tools/e1_measure.py`): the seed lists, the localisation ladder, the contradiction counts against the oracle, the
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
    def test_contradictions_by_kind_and_stage(self):
        exact, none, possible = result('exact'), result('none'), result('possible')
        runs = fake_runs({'G': possible, 'X1': possible, 'X': exact, 'XT': exact, 'T': none})
        got = em.contradictions(runs, NAME, 'XT')
        self.assertEqual((got['contradictions'], got['by_kind'], got['by_stage']),
                         (1, {'exact': 1}, {'assertion_experiencer': 1}))
        self.assertEqual(got['by_status_pair'], {'exact vs T none': 1})
        runs = fake_runs({'G': none, 'X1': none, 'X': none, 'XT': none, 'T': exact})
        got = em.contradictions(runs, NAME, 'X')
        self.assertEqual((got['by_kind'], got['by_stage']), ({'complete_none': 1}, {'concepts': 1}))
        self.assertEqual(em.contradictions(runs, NAME, 'G')['by_stage'], {'gold': 1})

    def test_agreement_is_no_contradiction(self):
        runs = fake_runs({'G': result('exact'), 'T': result('exact')})
        for arm in em.CONTRADICTORS:
            self.assertEqual(em.contradictions(runs, NAME, arm)['contradictions'], 0)
        runs = fake_runs({'G': result('unresolved'), 'T': result('none')})   # an arm that decides nothing
        self.assertEqual(em.contradictions(runs, NAME, 'XT')['contradictions'], 0)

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
        self.assertEqual(em.importers(), [])

    def test_artifacts_exist(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        if subprocess.run(['git', 'cat-file', '-e', em.BASE], cwd=ROOT, capture_output=True).returncode:
            self.skipTest('the base commit is not in this clone')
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
        self.assertEqual(report['result_sha256'], em.result_digest(report))
        self.assertEqual(report['seeds_used'], [e0.COMMITTED])
        self.assertEqual(set(report['reported']['usefulness']), set(em.STATED))
        for n in em.STATED:
            self.assertEqual(set(report['reported']['usefulness'][n]), set(em.SHOWN))
            for arm in em.RULED_CLEAN:
                self.assertEqual(report['reported']['contradictions_against_T'][n][arm]['contradictions'], 0)
        self.assertGreater(report['reported']['concepts_stage']['matched'], 0)
        again = Path(self.tmp.name) / 'again.json'
        em.main(['arms'] + args + ['--output', str(again)])
        self.assertEqual(em.main(['same', str(out), str(again)]), 0)


if __name__ == '__main__':
    unittest.main()
