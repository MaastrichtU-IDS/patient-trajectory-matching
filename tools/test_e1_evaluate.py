"""E1b tests for the evaluator: matching, the unannotated-by-design patterns, case types, the temporal arms and the
sanity of its own scoring (the gold layer scores perfectly; a planted temporal defect is caught)."""
import copy
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1_evaluate as ev  # noqa: E402
from e1_gold_layer import gold_layer  # noqa: E402
import extract_mentions as xm  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402

_STATE = {}


def setUpModule():
    tmp = tempfile.mkdtemp(prefix='e1b-eval-test-')
    _STATE['page'] = e0.generate(e0.COMMITTED, Path(tmp) / 'page.json')
    _STATE['6401'] = e0.generate(6401, Path(tmp) / '6401.json')


def m(span, concept, assertion='present', experiencer='patient', **extra):
    return {'span': list(span), 'text': '', 'concept': concept, 'assertion': assertion, 'experiencer': experiencer, **extra}


class MatchingTests(unittest.TestCase):
    ANCESTORS = {'febrile_seizure': {'seizure'}}

    def test_exact_concept_and_overlap_match_one_to_one(self):
        pairs, anc, ext_anc = ev.match_note([m((0, 10), 'a'), m((0, 10), 'a')], [m((2, 8), 'a')], {})
        self.assertEqual(pairs, {0: 0})
        self.assertEqual((anc, ext_anc), ({}, {}))

    def test_an_ancestor_is_reported_apart_not_matched(self):
        pairs, anc, ext_anc = ev.match_note([m((0, 10), 'febrile_seizure')], [m((3, 10), 'seizure')], self.ANCESTORS)
        self.assertEqual((pairs, anc, ext_anc), ({}, {0: 0}, {0: 0}))

    def test_no_overlap_no_match(self):
        pairs, anc, _ = ev.match_note([m((0, 5), 'a')], [m((5, 9), 'a')], {})
        self.assertEqual((pairs, anc), ({}, {}))

    def test_case_types_derive_from_the_gold_mention_the_note_and_the_quality_cases(self):
        record = {'record_id': 'R1', 'language': 'nl'}
        g = m((0, 1), 'a', 'absent', 'family', historical=True, truth_event_id='T1')
        self.assertEqual(ev.gold_types(record, g, {('R1', 'T1')}), ['misspelling', 'nl', 'negated', 'family', 'historical'])
        self.assertEqual(ev.gold_types({'record_id': 'R', 'language': 'en'}, m((0, 1), 'a'), set()), ['plain'])


class UnannotatedTests(unittest.TestCase):
    def test_a_pattern_matches_the_sentence_or_the_concept_kind_never_both_missing(self):
        patterns = ev.unannotated_patterns()
        concepts = _STATE['page']['concepts']
        text = 'Review. Epilepsy gene panel sent (SCN1A). Plan: if seizures continue, consider clobazam.'
        a = text.index('SCN1A')
        self.assertEqual(ev.unannotated_rule(patterns, concepts, text, m((a, a + 5), 'gene:SCN1A')), 'test_order_or_result')
        b = text.index('clobazam')
        self.assertEqual(ev.unannotated_rule(patterns, concepts, text, m((b, b + 8), 'clobazam')), 'plan_conditional')
        c = text.index('Review')
        self.assertIsNone(ev.unannotated_rule(patterns, concepts, text, m((c, c + 6), 'clobazam')))
        self.assertEqual(ev.unannotated_rule(patterns, concepts, 'Scan.', m((0, 4), 'eeg')), 'procedure_or_result')
        for p in patterns:
            self.assertTrue(p.get('regex') or p.get('concept_kinds'), p['id'])
            self.assertTrue(p['reason'])


class ScoringSanityTests(unittest.TestCase):
    def test_the_gold_layer_scores_perfectly_and_the_extracted_arm_equals_the_gold_arm(self):
        for key in ('page', '6401'):
            cohort = _STATE[key]
            r = ev.evaluate(cohort, gold_layer(cohort))
            self.assertEqual(r['concept']['recall'], 1.0)
            self.assertEqual(r['concept']['precision_including_unannotated'], 1.0)
            self.assertEqual(r['rule4']['false_present_patient'], 0)
            self.assertEqual(r['rule5']['recall'], 1.0)
            self.assertEqual(r['assertion']['exact_assertion_and_experiencer'], 1.0)
            t = r['temporal']
            self.assertEqual((t['gt']['misses'], t['xt']['misses'], t['xt_range_differs_from_gt']), (0, 0, 0))
            self.assertGreater(t['gt']['narrowed'], 100)
            self.assertLess(t['gt']['median_days'], t['d30']['median_days'])

    def test_a_planted_temporal_defect_is_caught_in_both_arms(self):
        cohort = _STATE['page']
        layer = gold_layer(cohort)
        with e0.defect('naive_years'):
            t = ev.evaluate(cohort, layer)['temporal']
        self.assertGreater(t['gt']['misses'], 0)
        self.assertGreater(t['xt']['misses'], 0)
        self.assertTrue(t['xt_miss_list'])

    def test_a_layer_for_another_cohort_is_refused_by_name(self):
        with self.assertRaises(ml.LayerRefused) as raised:
            ev.evaluate(_STATE['page'], gold_layer(_STATE['6401']))
        self.assertEqual(raised.exception.code, 'MENTION_LAYER_COHORT_MISMATCH')

    def test_rotating_the_extracted_concepts_drops_recall_to_zero_and_invents_findings(self):
        cohort = _STATE['page']
        layer = xm.extract_layer(cohort)
        ids = sorted(cohort['concepts'])
        for n in layer['notes']:
            for a in n['annotations']:
                a['concept'] = ids[(ids.index(a['concept']) + 1) % len(ids)]
        layer = ml.seal(layer)
        r = ev.evaluate(cohort, layer)
        self.assertLess(r['rule5']['recall'], 0.1)
        self.assertGreater(r['rule4']['share'], ev.BARS['rule4_false_present_patient_share_max'])

    def test_the_unannotated_bucket_is_not_counted_false_but_stays_in_the_denominator(self):
        r = ev.evaluate(_STATE['page'], xm.extract_layer(_STATE['page']))
        c = r['counts']
        self.assertGreater(c['emitted_unannotated'], 0)
        self.assertEqual(c['emitted'], sum(c.get(f'emitted_{k}', 0) for k in
                                           ('tp', 'unannotated', 'ancestor_only', 'concept_error', 'spurious')))
        self.assertEqual(r['rule4']['emitted_present_patient'], c['emitted_pp'])
        self.assertLess(r['concept']['precision_including_unannotated'],
                        r['concept']['precision_excluding_unannotated_strict'])


class RuledToolTests(unittest.TestCase):
    """The ruled tool, on the page's cohort only (a development cohort); no ruled seed is generated."""

    def test_the_default_ruled_seeds_are_6571_to_6600_and_the_report_path_is_named(self):
        self.assertEqual(ev.RULED_SEEDS, '6571-6600')
        self.assertEqual(ev.REPORT, 'verification/e1b-extraction-report.json')

    def test_the_report_has_the_named_fields_the_no_additions_arm_and_the_controls(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'ruled.json'
            code = ev.ruled(ev.argparse.Namespace(page=True, seeds='', output=str(out),
                                                  releases=str(Path.home() / 'ptm-local/lexicons')))
            report = json.loads(out.read_text(encoding='utf-8'))
        # one development cohort cannot meet rule 4 (strict, with a class floor of 20 matched mentions): the flags are
        # checked one by one
        self.assertEqual(code, 1)
        self.assertFalse(report['met'])
        flags = report['rules_met']
        for rule in ('rule1_no_truth', 'rule3_temporal', 'rule7_provenance_rerun', 'negative_controls_work'):
            self.assertTrue(flags[rule], rule)
        self.assertFalse(flags['rule4_no_invented_findings'])
        self.assertIn('lexicon_rebuilt_byte_identical_from_pinned_releases', report)
        self.assertEqual(set(report['rules_met']), {'rule1_no_truth', 'rule2_provenance_and_leakage', 'rule3_temporal',
                                                   'rule4_no_invented_findings', 'rule5_recall', 'negative_controls_work',
                                                   'rule7_provenance_rerun'})
        for key in ('caveat', 'base', 'cohorts_ruled', 'extractor', 'extractor_plus_informed',
                    'unannotated_by_design_sha256', 'pooled', 'overlap', 'informed_additions_equal_or_inside_a_gold_form',
                    'operational_additions_equal_or_inside_a_gold_form', 'negative_controls', 'artifacts',
                    'contains_patient_level_data'):
            self.assertIn(key, report)
        self.assertEqual(report['cohorts_ruled'], ['page'])
        self.assertIn('UPPER BOUND', report['caveat'])
        self.assertFalse(report['contains_patient_level_data'])
        page = report['per_cohort']['page']
        for key in ('cohort_sha256', 'layer_sha256', 'checks', 'extractor', 'extractor_plus_informed'):
            self.assertIn(key, page)
        self.assertEqual(set(report['negative_controls']['page']),
                         {'negation_blind', 'hypothetical_blind', 'possible_blind', 'experiencer_blind',
                          'pinned_releases_only', 'empty', 'naive_years'})
        self.assertTrue(all(v['works'] for v in report['negative_controls']['page'].values()))
        pooled = report['pooled']
        self.assertEqual(set(pooled), {'extractor', 'extractor_plus_informed'})
        self.assertLess(pooled['extractor']['rule5']['recall'], pooled['extractor_plus_informed']['rule5']['recall'])
        self.assertIn('none', pooled['extractor_plus_informed']['bars'])
        self.assertEqual(report['operational_additions_equal_or_inside_a_gold_form'], [])
        self.assertNotEqual(report['extractor']['lexicon_sha256'], report['extractor_plus_informed']['lexicon_sha256'])
        for path, digest in report['artifacts'].items():
            self.assertRegex(digest, '^[0-9a-f]{64}$', path)

    def test_the_additions_inside_gold_forms_are_listed_with_their_relation(self):
        listing = ev.additions_vs_gold([_STATE['page']])
        self.assertTrue(listing)
        self.assertTrue(all(x['relation'] in ('equal', 'substring') and x['gold_forms'] for x in listing))
        self.assertIn('koortsstuip', {x['surface'] for x in listing})


class ProbeTests(unittest.TestCase):
    def test_the_probe_report_carries_the_upper_bound_caveat_the_bars_and_no_patient_data(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'probe.json'
            args = ev.argparse.Namespace(page=True, seeds='', no_seeds=True, output=str(out))
            report = ev.probe(args)
            self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['caveat'], ev.CAVEAT)
        self.assertIn('UPPER BOUND', report['caveat'])
        self.assertEqual(report['bars_fixed_in_advance'], ev.BARS)
        self.assertFalse(report['contains_patient_level_data'])
        self.assertNotIn('_widths', json.dumps(report))
        o = report['overlap']
        self.assertLessEqual(o['external']['forms_covered_cumulative'], o['catalogue']['forms_covered_cumulative'])
        self.assertLessEqual(o['catalogue']['forms_covered_cumulative'], o['informed']['forms_covered_cumulative'])
        self.assertEqual(report['extractor'], __import__('extraction.engine', fromlist=['x']).header())

    def test_pooling_recomputes_ratios_from_counts(self):
        cohorts = [_STATE['page'], _STATE['6401']]
        runs = [ev.evaluate(c, xm.extract_layer(c)) for c in cohorts]
        pooled = ev.merge(runs)
        self.assertEqual(pooled['counts']['gold'], sum(r['counts']['gold'] for r in runs))
        self.assertEqual(pooled['counts']['tp'], sum(r['counts']['tp'] for r in runs))
        self.assertEqual(pooled['concept']['recall'], round(pooled['counts']['tp'] / pooled['counts']['gold'], 4))
        self.assertEqual(pooled['temporal']['scored'], sum(r['temporal']['scored'] for r in runs))


if __name__ == '__main__':
    unittest.main()
