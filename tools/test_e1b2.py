"""E1b2 tests: the second blind list (frozen, pinned, its terminators scoped to its own triggers), the pooled rare-defect controls,
the E1b2 ruled tool, and that no E1b file was edited."""
import ast
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_lexicon as bl  # noqa: E402
import e0_measure as e0  # noqa: E402
import e1_evaluate as ev  # noqa: E402
import e1b2_evaluate as ev2  # noqa: E402
import extract_mentions2 as xm2  # noqa: E402
from e1_truth_strip import strip  # noqa: E402
from extraction import engine  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402

BLIND2_SHA256 = '04b015864989aee0350bd0f9b59f048e3db54a3b7f83bfde824c5190a51bc917'
E1B_CODE_SHA256 = 'e56e3981b113a3e50ae003bb22f8c02f6cfac61c43ee97930af396fad4c0a83e'   # E1b's header, recorded in its report
_STATE = {}


def setUpModule():
    tmp = tempfile.mkdtemp(prefix='e1b2-test-')
    _STATE['page'] = e0.generate(e0.COMMITTED, Path(tmp) / 'page.json')


def blind2():
    return json.loads(engine2.BLIND_FILE_2.read_text(encoding='utf-8'))


def custom(blind2):
    return engine2.Extractor2(blind2=blind2)


def read(extractor, text):
    return {m['concept']: m['assertion'] for m in extractor.extract_note({'text': text, 'language': 'en'})}


class SecondBlindListTests(unittest.TestCase):
    def test_the_list_is_pinned_by_digest_so_any_edit_fails(self):
        self.assertEqual(bl.sha256_file(engine2.BLIND_FILE_2), BLIND2_SHA256)

    def test_the_provenance_names_the_brief_the_addendum_and_both_deliveries(self):
        prov = blind2()['provenance']
        self.assertEqual(prov['brief_sha256'][:8], '23fa4cf8')
        self.assertEqual(prov['addendum_sha256'][:8], '19762e54')
        self.assertEqual(prov['first_delivery_sha256'][:8], '09490939')
        self.assertEqual(prov['source_file_sha256'][:8], '3ab5badf')
        self.assertEqual(prov['removed_by_the_project'][:4], 'none')
        self.assertEqual(len(prov['removed_by_the_author_before_any_figure']), 44)
        for key in ('author', 'date', 'method', 'revision', 'frozen'):
            self.assertTrue(prov[key], key)

    def test_the_list_has_the_delivered_counts_and_only_hypothetical_triggers(self):
        blind = blind2()
        self.assertEqual((len(blind['triggers']), len(blind['terminators'])), (269, 42))
        self.assertTrue(all(t['category'] == 'HYPOTHETICAL' for t in blind['triggers']))
        self.assertEqual({t['language'] for t in blind['triggers']}, {'en', 'nl', 'fr'})

    def test_the_ruled_configuration_reads_it_and_the_header_has_its_digest(self):
        self.assertTrue(engine2.Extractor2().blind2)
        self.assertTrue(engine2.Extractor2().blind)
        self.assertFalse(engine2.Extractor2(blind2=False).blind2)
        self.assertNotEqual(engine2.lexicon_sha256(), engine.lexicon_sha256())
        header = engine2.header()
        self.assertEqual(header['name'], 'ptm-rule-extractor-2')
        self.assertNotEqual(header, engine.header())
        layer = xm2.extract_layer(_STATE['page'])
        self.assertEqual(layer['header']['extractor'], header)
        ml.check_layer(_STATE['page'], layer)

    def test_its_terminators_end_its_own_scopes_only(self):
        mine = {'triggers': [{'language': 'en', 'literal': 'sequencing', 'category': 'HYPOTHETICAL', 'direction': 'BACKWARD'},
                             {'language': 'en', 'literal': 'testing of', 'category': 'HYPOTHETICAL', 'direction': 'FORWARD'}],
                'terminators': [{'language': 'en', 'literal': 'showed'}]}
        x = custom(mine)
        # its own terminator ends its own backward scope
        self.assertEqual(read(x, 'Dravet syndrome showed SCN1A sequencing.'), {'dravet': 'present', 'gene:SCN1A': 'hypothetical'})
        # its terminator does not end a medspaCy scope ("if" reaches past "showed")
        got = read(x, 'Plan: if she showed seizures, consider clobazam.')
        self.assertEqual(got, {'seizure': 'hypothetical', 'clobazam': 'hypothetical'})
        # the first blind list's terminator ("but") does not end this list's forward scope
        self.assertEqual(read(x, 'Testing of SCN1A but MECP2 variant.'), {'gene:SCN1A': 'hypothetical', 'gene:MECP2': 'hypothetical'})

    def test_the_overlap_with_the_generators_text_is_reported_not_forbidden(self):
        overlap = ev2.blind2_in_generator()
        everything = {f"{t['language']}: {t['literal']}" for t in
                      blind2()['triggers'] + blind2()['terminators']}
        self.assertEqual(len(overlap), len(set(overlap)))
        self.assertTrue({o.split(' (')[0] for o in overlap} <= everything)
        self.assertIn('en: genetic test', {o.split(' (')[0] for o in overlap})   # the inclusive scan: an exact-equal label counts

    def test_the_new_files_pass_the_truth_free_tripwire(self):
        banned = ('truth', 'truth_event_id', 'quality', 'time_expression', 'mentions', 'label_as_recorded', 'available_at')
        for rel in ('tools/extraction2/engine2.py', 'tools/extraction2/__init__.py', 'tools/extract_mentions2.py'):
            tree = ast.parse((ROOT / rel).read_text(encoding='utf-8'))
            names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
                    {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
                    {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                     and len(n.value) < 40 and ' ' not in n.value}
            for word in banned + ('getattr', 'eval', 'exec', '__import__', 'importlib', 'compile'):
                self.assertNotIn(word, names, f'{rel} names {word}')

    def test_the_layer_is_unchanged_without_the_truth_and_a_rerun_is_byte_identical(self):
        a = ml.canonical(xm2.extract_layer(_STATE['page']))
        self.assertEqual(a, ml.canonical(xm2.extract_layer(_STATE['page'], engine2.Extractor2())))
        self.assertEqual(a, ml.canonical(xm2.extract_layer(strip(_STATE['page']))))


class SiblingPackageTests(unittest.TestCase):
    def test_e1bs_header_and_code_digest_did_not_move(self):
        """E1b2's modules live in `tools/extraction2/`, a sibling package, because `engine.code_sha256()` hashes every
        `*.py` of `tools/extraction/` and E1b's recorded header must stay valid."""
        self.assertEqual(engine.code_sha256(), E1B_CODE_SHA256)
        report = json.loads((ROOT / 'verification/e1b-extraction-report.json').read_text(encoding='utf-8'))
        self.assertEqual(report['extractor']['code_sha256'], E1B_CODE_SHA256)
        self.assertEqual(report['extractor']['lexicon_sha256'], engine.lexicon_sha256())
        self.assertEqual(engine.header(), report['extractor'])
        self.assertEqual(sorted(p.name for p in (ROOT / 'tools/extraction').glob('*.py')),
                         ['__init__.py', 'context.py', 'engine.py', 'lexicon.py', 'textproc.py'])

    def test_e1b2s_code_digest_covers_both_packages_and_differs(self):
        self.assertNotEqual(engine2.code_sha256(), engine.code_sha256())
        self.assertNotEqual(engine2.lexicon_sha256(), engine.lexicon_sha256())

    def test_the_isolation_audit_is_in_the_provenance(self):
        audit = blind2()['provenance']['isolation_audit']
        self.assertEqual(audit['transcript_sha256'][:8], '8f791fa8')
        self.assertIn('0 calls touch', audit['audit'])

    def test_the_new_package_never_opens_or_imports_the_generator(self):
        for rel in ('tools/extraction2/engine2.py', 'tools/extract_mentions2.py'):
            tree = ast.parse((ROOT / rel).read_text(encoding='utf-8'))
            for n in ast.walk(tree):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    self.assertNotIn('generate', ast.unparse(n))
                    self.assertNotIn('synthetic', ast.unparse(n))


class PooledControlTests(unittest.TestCase):
    @staticmethod
    def controls(naive, other=True):
        def cohort(n):
            return {'negation_blind': {'works': other}, 'empty': {'works': True},
                    'naive_years': {'works': n > 0, 'gt_misses': n, 'xt_misses': n}}
        return {f'c{i}': cohort(n) for i, n in enumerate(naive)}

    def test_a_rare_defect_control_works_if_it_produces_misses_pooled(self):
        controls = self.controls([0, 0, 5])   # E1b's case: 1 of 3 cohorts, 5 misses pooled
        self.assertTrue(ev2.controls_work(controls))
        self.assertEqual(ev2.pooled_controls(controls)['naive_years']['gt_misses'], 5)
        self.assertIn('rare defect', ev2.pooled_controls(controls)['naive_years']['reason'])

    def test_a_rare_defect_control_with_no_misses_pooled_fails(self):
        self.assertFalse(ev2.controls_work(self.controls([0, 0, 0])))

    def test_every_other_control_keeps_its_per_cohort_requirement(self):
        bad = self.controls([3, 3, 3])
        bad['c1']['negation_blind']['works'] = False
        self.assertFalse(ev2.controls_work(bad))
        self.assertTrue(ev2.controls_work(self.controls([3, 3, 3])))

    def test_no_controls_is_not_working(self):
        self.assertFalse(ev2.controls_work({}))


class RuledToolTests(unittest.TestCase):
    def test_the_seeds_the_report_and_the_artifacts(self):
        self.assertEqual(ev2.RULED_SEEDS, '6601-6630')
        self.assertEqual(ev2.REPORT, 'verification/e1b2-extraction-report.json')
        for rel in ev2.ARTIFACTS:
            self.assertTrue((ROOT / rel).exists(), rel)
        self.assertTrue({'tools/extraction2/engine2.py', 'tools/extraction2/data/blind_additions_2.json'} <= set(ev2.ARTIFACTS))

    def test_the_report_has_the_named_fields_on_a_development_cohort(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'ruled.json'
            code = ev2.ruled(ev2.argparse.Namespace(page=True, seeds='', output=str(out),
                                                    releases=str(Path.home() / 'ptm-local/lexicons')))
            report = json.loads(out.read_text(encoding='utf-8'))
        self.assertEqual(code, 1)   # one development cohort cannot meet the class floors
        for key in ('caveat', 'base', 'cohorts_ruled', 'extractor', 'extractor_plus_informed', 'pooled', 'overlap',
                    'blind_additions_sha256', 'blind_additions_in_generator_constants', 'blind_additions_2_sha256',
                    'blind_additions_2_in_generator_constants', 'negative_controls', 'negative_controls_pooled',
                    'rules_met', 'met', 'artifacts', 'contains_patient_level_data'):
            self.assertIn(key, report)
        self.assertEqual(report['extractor'], engine2.header())
        self.assertEqual(report['blind_additions_2_sha256'], BLIND2_SHA256)
        self.assertEqual(set(report['negative_controls_pooled']), {'naive_years'})
        self.assertEqual(set(report['negative_controls']['page']),
                         {'negation_blind', 'hypothetical_blind', 'possible_blind', 'experiencer_blind',
                          'pinned_releases_only', 'empty', 'naive_years'})
        self.assertFalse(report['contains_patient_level_data'])
        self.assertTrue(report['rules_met']['rule1_no_truth'] and report['rules_met']['rule7_provenance_rerun'])


class E1bFilesUntouchedTests(unittest.TestCase):
    def test_every_digest_the_e1b_report_binds_is_unchanged(self):
        report = json.loads((ROOT / 'verification/e1b-extraction-report.json').read_text(encoding='utf-8'))
        for rel, digest in report['artifacts'].items():
            self.assertEqual(bl.sha256_file(ROOT / rel), digest, rel)


if __name__ == '__main__':
    unittest.main()
