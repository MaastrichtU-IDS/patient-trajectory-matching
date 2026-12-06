"""E3a's evaluator (`tools/e3_evaluate.py`): the figures on the page's cohort, the planted defects, the verdicts and the
reproducibility check. This suite reads the truth, to score (the linker never does: `patterns/test_mention_link.py`)."""
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e3_evaluate as ev  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

_STATE = {}
D30, NORMALISED = 'at_or_before_letter', sm.NORMALISED


def score(timing, defect=None):
    before = lk._DEFECT
    lk._DEFECT = defect
    try:
        out, lists, widths = ev.score_cohort(_STATE['cohort'], 'page', timing)
    finally:
        lk._DEFECT = before
    return out, lists, widths


class FigureTests(unittest.TestCase):
    def test_the_page_cohort_links_are_pure_and_sound_under_both_compositions(self):
        for timing in (D30, NORMALISED):
            out, lists, widths = score(timing)
            self.assertEqual(out['mentions'], 2444)
            self.assertEqual(out['timed'], 1662)
            self.assertEqual(out['misses'], 0)
            self.assertEqual(out['wrong_timed'], 0)
            self.assertEqual(out['misses_all'], 0)
            self.assertEqual(out['timed_pure'], 1662)
            self.assertEqual(out['link_medication_wrong'] + out['link_diagnosis_wrong'] + out['link_gene_wrong'], 0)
            self.assertEqual(out['nil_record_exists'], 0)
            self.assertEqual(out['status_unsupported'], 0)
            self.assertLess(sorted(widths['after'])[len(widths['after']) // 2], 2)

    def test_the_pinned_medspacy_headers_do_not_mark_the_generators_current_medication_lists(self):
        out, _, _ = score(NORMALISED)
        self.assertGreater(out['current_medication_sentence'], 1000)
        self.assertEqual(out['current_medication_marked'], 0)
        self.assertEqual(out['medication_in_section'], 0)

    def test_the_gt_fallbacks_are_mostly_linked_timed(self):
        out, _, _ = score(NORMALISED)
        self.assertGreater(out['gt_fallbacks_timed'] / out['gt_fallbacks'], 0.9)

    def test_the_two_ruled_defects_are_caught_and_the_negative_control_is_loud(self):
        out, lists, _ = score(D30, 'wrong_target')
        self.assertGreater(out['misses'], 100)
        self.assertGreater(out['wrong_timed'] / out['timed'], ev.MAX_WRONG_TIMED_SHARE)
        out, lists, _ = score(NORMALISED, 'gene_timed')
        self.assertGreaterEqual(out['misses'], 1)
        self.assertEqual(out['wrong_timed'], 0)
        self.assertEqual({m['kind'] for m in lists['misses']}, {'gene'})
        out, _, _ = score(D30, 'all_kinds')
        self.assertGreaterEqual(out['misses'], 1)
        self.assertEqual(lk._DEFECT, None)

    def test_a_rerun_is_identical(self):
        a, _, wa = score(NORMALISED)
        b, _, wb = score(NORMALISED)
        self.assertEqual((dict(a), wa), (dict(b), wb))

    def test_the_truth_free_check_passes_and_can_fail(self):
        cohort = _STATE['cohort']
        self.assertEqual(ev.truth_free_check(cohort, NORMALISED), {'truth_free_checked': 1, 'truth_free_differs': 0})
        # a linker that read the truth would differ: plant one by making the stripped copy keep a different annotation
        original = ev.strip_truth
        ev.strip_truth = lambda c: _drop_a_mention(original(c))
        try:
            self.assertGreater(ev.truth_free_check(cohort, NORMALISED)['truth_free_differs'], 0)
        finally:
            ev.strip_truth = original


def _drop_a_mention(cohort):
    for patient in cohort['patients']:
        for record in patient['records']:
            if record.get('mentions'):
                record['mentions'].pop()
                return cohort
    return cohort


class VerdictTests(unittest.TestCase):
    @staticmethod
    def fake(misses=0, wrong=0, timed=100, coverage=0.9, checked=1, differs=0):
        return {'misses_total': misses, 'excluded_total': 0, 'wrong_timed_total': wrong,
                'wrong_timed_share': wrong / timed, 'fallback_coverage': coverage,
                'pooled': {'timed': timed, 'truth_free_checked': checked, 'truth_free_differs': differs},
                'per_cohort': {'1': {'timed': timed}}}

    def defects(self, wrong_target=None, gene=None):
        w = wrong_target or self.fake(misses=5, wrong=50)
        g = gene or self.fake(misses=1)
        return {'wrong_target': {t: w for t in ev.TIMINGS}, 'gene_timed': {t: g for t in ev.TIMINGS}}

    def judge(self, results=None, **kw):
        results = results or {t: self.fake() for t in ev.TIMINGS}
        return ev.rules_of(results, self.defects(**kw))

    def test_a_clean_run_is_met(self):
        j = self.judge()
        self.assertTrue(all(v['met'] for k, v in j.items() if k != 'rule6_defects' and 'met' in v))
        self.assertTrue(j['rule6_defects']['met'])

    def test_each_rule_can_fail(self):
        clean = {t: self.fake() for t in ev.TIMINGS}
        self.assertFalse(self.judge({**clean, D30: self.fake(misses=1)})['rule3_soundness'][D30]['met'])
        self.assertFalse(self.judge({**clean, D30: self.fake(wrong=1, timed=100)})['rule4_wrong_timed'][D30]['met'])
        self.assertFalse(self.judge({**clean, NORMALISED: self.fake(coverage=0.4)})['rule5_coverage']['met'])
        self.assertFalse(self.judge({**clean, D30: self.fake(differs=1)})['rule1_truth_free_behaviour'][D30]['met'])
        self.assertFalse(self.judge(wrong_target=self.fake(misses=0, wrong=50))['rule6_defects']['met'])
        self.assertFalse(self.judge(wrong_target=self.fake(misses=5, wrong=0))['rule6_defects']['met'])
        self.assertFalse(self.judge(gene=self.fake(misses=0))['rule6_defects']['met'])


class ToolTests(unittest.TestCase):
    def test_same_compares_the_digests_and_the_digest_ignores_nothing_else(self):
        body = {'a': 1, 'timings': 2}
        report = {**body, 'result_sha256': ev.result_digest(body)}
        other = {**body, 'b': 3}
        other['result_sha256'] = ev.result_digest(other)
        with tempfile.TemporaryDirectory() as tmp:
            paths = []
            for i, r in enumerate((report, report, other)):
                paths.append(Path(tmp) / f'{i}.json')
                paths[-1].write_text(json.dumps(r))
            self.assertEqual(ev.main(['same', str(paths[0]), str(paths[1])]), 0)
            self.assertEqual(ev.main(['same', str(paths[0]), str(paths[2])]), 1)

    def test_no_build_benchmark_or_page_module_imports_the_linker_or_the_tool(self):
        # E3b's measuring tool builds on the linker by design (decision log, E3b); no build, benchmark or page module does.
        # E5a's tool builds on E3b's and so imports these tools too.
        self.assertEqual(sorted(set(ev.importers()) - {'tools/e3_measure.py', 'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                           'demos/mockups/store_served.py', 'tools/e0c_measure.py'}), [])

    def test_the_seeds_are_the_ruled_ones_and_unspent(self):
        self.assertEqual(ev.RULED_SEEDS, tuple(range(6701, 6761)))
        self.assertEqual(ev.DEFECT_SEEDS, tuple(range(6701, 6731)))
        self.assertEqual(ev.seeds_of('page,4601,5201-5203'), (e0.COMMITTED, 4601, 5201, 5202, 5203))


def setUpModule():
    with tempfile.TemporaryDirectory(prefix='e3a-page-') as tmp:
        _STATE['cohort'] = e0.generate(e0.COMMITTED, Path(tmp) / 'cohort.json')


if __name__ == '__main__':
    unittest.main()
