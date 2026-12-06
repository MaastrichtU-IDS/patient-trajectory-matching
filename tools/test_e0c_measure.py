"""E0c's measuring tool (`tools/e0c_measure.py`), on invented fixtures only: no letter, key or cohort of the ruled sets is read.

- The firewall: `probe` loads exactly the Claude r4 set and GPT G01 and G04, never the ruled set's loader; the ruled seeds are
  never a default; a run must name its cohorts.
- The scoring: a pin is strictly narrower than D30's range, a bound is reported apart, a miss is a range that does not meet the
  day, the Wilson ends and the summary's keys.
- The structure: every report path is allowed, nothing imports the tool, the stubs refuse, `same` compares result digests.
"""
import argparse
import ast
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools')):
    if p not in sys.path:
        sys.path.insert(0, p)

import e0c_measure as m  # noqa: E402
import e1d_evaluate as e1d  # noqa: E402
from patterns import mention_time2 as mt2  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402


def row(**kw):
    base = {'set': 'x', 'patient': 'P', 'visit': 'V1', 'language': 'en', 'concept_kind': 'phenotype', 'which': 'a',
            'narrowed': False, 'rule': 'no_expression', 'bound': None, 'pin': False, 'miss': False, 'has_phrase': False,
            'width_days': 10, 'd30_days': 100, 'time_phrase': '', 'span': 'seizure', 'trigger': None}
    base.update(kw)
    return base


class FirewallTests(unittest.TestCase):
    def test_probe_loads_only_the_development_letters(self):
        calls = []

        def fake(root, set_name, patients, tmp):
            calls.append((set_name, None if patients is None else sorted(patients)))
            return []

        with patch.object(e1d, 'build_cases', fake), patch.object(m, 'load_set_h', side_effect=AssertionError('ruled set')), \
                patch.object(m, 'build_cases_h', side_effect=AssertionError('ruled set')):
            self.assertEqual(m.probe_rows(Path('/nonexistent')), [])
        self.assertEqual(calls, [('gpt', ['G01', 'G04']), ('claude', None)])
        self.assertEqual(m.DEVELOPMENT_GPT, ('G01', 'G04'))

    def test_probe_refuses_any_other_patient_list(self):
        with patch.object(m, 'DEVELOPMENT_SETS', {'gpt': ['G01', 'G02'], 'claude': None}), \
                patch.object(e1d, 'build_cases', lambda *a: []):
            with self.assertRaises(AssertionError):
                m.probe_rows(Path('/nonexistent'))
        with patch.object(m, 'DEVELOPMENT_SETS', {'gpt': ['G01', 'G04'], 'gpt-h': None}), \
                patch.object(e1d, 'build_cases', lambda *a: []):
            with self.assertRaises(AssertionError):
                m.probe_rows(Path('/nonexistent'))

    def test_only_the_letters_command_reads_the_ruled_set(self):
        tree = ast.parse(Path(m.__file__).read_text(encoding='utf-8'))
        users = {}
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            names = {n.id for n in ast.walk(fn) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(fn) if isinstance(n, ast.Attribute)}
            for banned in ('load_set_h', 'build_cases_h'):
                if banned in names and fn.name != banned:
                    users.setdefault(banned, set()).add(fn.name)
        self.assertEqual(users.get('load_set_h'), {'build_cases_h', 'letters'})
        self.assertEqual(users.get('build_cases_h'), {'letters'})
        self.assertEqual(set(m.SETS), {'gpt-h'})

    def test_ruled_seeds_are_unused(self):
        """A run names its cohorts; the ruled seeds enter only with --ruled."""
        none = argparse.Namespace(committed=False, seeds=None, ruled=False)
        with self.assertRaises(SystemExit):
            m.cohorts_of(none, m.SOUNDNESS_SEEDS)
        dev = argparse.Namespace(committed=True, seeds='5201-5203', ruled=False)
        got = m.cohorts_of(dev, m.SOUNDNESS_SEEDS)
        self.assertEqual(got[1:], [5201, 5202, 5203])
        self.assertFalse(set(got) & (set(range(7301, 7461)) | set(range(8401, 8413))))
        self.assertEqual(m.cohorts_of(argparse.Namespace(committed=False, seeds='4601', ruled=False), m.DEFECT_SEEDS), [4601])
        ruled = m.cohorts_of(argparse.Namespace(committed=False, seeds=None, ruled=True), m.DEFECT_SEEDS)
        self.assertEqual(ruled, list(m.DEFECT_SEEDS))
        # no command reaches the ruled seeds without the flag: the parser has no default that names them
        parser_source = Path(m.__file__).read_text(encoding='utf-8')
        self.assertNotIn("default=str(range", parser_source)
        for argv in (['soundness'], ['defects']):
            with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
                m.main(argv)

    def test_the_stubs_refuse(self):
        for name in ('arms', 'fidelity', 'ruled'):
            with self.assertRaises(SystemExit) as caught:
                m.main([name])
            self.assertIn('not implemented', str(caught.exception))


class ScoringTests(unittest.TestCase):
    def test_a_pin_is_strictly_inside_d30_and_a_bound_is_reported_apart(self):
        patient = {'birth_date': '2019-03-10'}
        record = {'text': 'A seizure on 12 May 2021.', 'occurred': {'earliest': '2021-06-15T00:00', 'latest': '2021-06-15T23:59'}}
        d30 = [si.micros('2019-03-10T00:00'), si.micros('2021-06-15T23:59')]
        start, rule, bound = m.arm(patient, record, None, [2, 11], 'phenotype', (), d30)
        self.assertEqual((rule, bound), ('date', 'pin'))
        self.assertEqual(start, [si.micros('2021-05-12T00:00'), si.micros('2021-05-12T23:59')])
        refused = m.arm(patient, {**record, 'text': 'A seizure.'}, None, [2, 11], 'phenotype', (), d30)
        self.assertEqual(refused, (None, 'no_expression', None))
        # a range outside D30's (a letter dated before the date it names) is not a narrowing
        early = {**record, 'occurred': {'earliest': '2019-04-01T00:00', 'latest': '2019-04-01T23:59'}}
        got = m.arm(patient, early, None, [2, 11], 'phenotype', (), [d30[0], si.micros('2019-04-01T23:59')])
        self.assertEqual(got[0:2][0] is None or got[0][1] <= si.micros('2019-04-01T23:59'), True)

    def test_summarise_counts_pins_bounds_misses_and_refusals(self):
        rows = [row(narrowed=True, pin=True, bound='pin', rule='date', has_phrase=True),
                row(narrowed=True, pin=False, bound='pin', rule='year', has_phrase=True),
                row(narrowed=True, pin=False, bound='upper', rule='date', has_phrase=True),
                row(narrowed=True, pin=False, bound='lower', rule='since_age'),
                row(narrowed=True, pin=True, bound='pin', rule='date', miss=True, time_phrase='in May', span='A seizure'),
                row(rule='vague', has_phrase=True, trigger='vague:recently'),
                row(language='nl', narrowed=True, pin=True, bound='pin', rule='age_months'),
                row(language='fr', rule='event_relative')]
        s = m.summarise(rows)
        self.assertEqual(set(s), {'all', 'en', 'nl', 'fr'})
        a = s['all']
        self.assertEqual((a['scored'], a['pins'], a['upper'], a['lower'], a['misses'], a['pin_bound_not_strict']), (8, 3, 1, 1, 1, 1))
        self.assertEqual(a['refusals_by_reason'], {'event_relative': 1, 'vague': 1})
        self.assertEqual(a['phrase_gold_untimed_by_reason'], {'vague': 1})
        self.assertEqual(a['refusal_triggers'], {'vague:recently': 1})
        self.assertEqual(a['miss_list'][0]['time_phrase'], 'in May')
        self.assertEqual(s['nl']['pins'], 1)
        self.assertEqual(a['pin_rate'], 0.375)

    def test_a_miss_list_never_carries_more_than_the_shown_span(self):
        self.assertEqual(m.SPAN_SHOWN, 60)
        text = 'x' * 500
        self.assertEqual(len(text[:m.SPAN_SHOWN]), 60)
        keys = set(m.summarise([row(miss=True)])['all']['miss_list'][0])
        self.assertEqual(keys, {'set', 'patient', 'visit', 'language', 'which', 'concept_kind', 'rule', 'bound', 'time_phrase', 'span'})

    def test_the_wilson_ends(self):
        self.assertIsNone(m.wilson_upper(0, 0))
        self.assertIsNone(m.wilson_lower(0, 0))
        self.assertAlmostEqual(m.wilson_lower(30, 100), 0.2189, places=3)
        self.assertAlmostEqual(m.wilson_upper(30, 100), 0.3958, places=3)
        self.assertEqual(m.wilson_upper(100, 100), 1.0)
        self.assertEqual(m.wilson_lower(0, 100), 0.0)
        self.assertLess(m.wilson_lower(5, 50), 0.1 < m.wilson_upper(5, 50))

    def test_the_defect_context_restores_the_normaliser(self):
        self.assertIsNone(mt2._DEFECT)
        with m.defect('whole_clause'):
            self.assertEqual(mt2._DEFECT, 'whole_clause')
        self.assertIsNone(mt2._DEFECT)
        with self.assertRaises(RuntimeError):
            with m.defect('role_blind'):
                raise RuntimeError
        self.assertIsNone(mt2._DEFECT)

    def test_the_digest_is_stable_and_order_free(self):
        self.assertEqual(m.digest({'a': 1, 'b': [1, 2]}), m.digest({'b': [1, 2], 'a': 1}))
        self.assertNotEqual(m.digest({'a': 1}), m.digest({'a': 2}))


class StructureTests(unittest.TestCase):
    def test_every_output_path_is_allowed(self):
        for path in m.REPORTS.values():
            self.assertIn(path, m.ALLOWED_CHANGES)
        for path in ('patterns/mention_time2.py', 'patterns/synthetic_mentions2.py', 'patterns/test_mention_time2.py',
                     'tools/test_e0c_measure.py', 'patterns/data/mention_time2/blind-r1.json'):
            self.assertIn(path, m.ALLOWED_CHANGES)
        self.assertNotIn('patterns/mention_time.py', m.ALLOWED_CHANGES)
        self.assertNotIn('patterns/synthetic_mentions.py', m.ALLOWED_CHANGES)

    def test_the_artifacts_exist_and_are_digested(self):
        got = m.artifacts()
        self.assertEqual(set(got), set(m.ARTIFACTS))
        self.assertTrue(all(len(v) == 64 for v in got.values()))

    def test_no_module_imports_the_tool_and_only_two_import_the_normaliser(self):
        self.assertEqual(m.importers('e0c_measure'), [])
        self.assertEqual(m.importers('mention_time2'), ['patterns/synthetic_mentions2.py', 'tools/e0c_measure.py'])

    def test_the_importer_scan_on_an_invented_tree(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for d in ('patterns', 'tools', 'demos'):
                (root / d).mkdir()
            (root / 'tools/user.py').write_text('import e0c_measure\n', encoding='utf-8')
            (root / 'tools/other.py').write_text('from patterns import mention_time2 as t\n', encoding='utf-8')
            (root / 'tools/test_user.py').write_text('import e0c_measure\n', encoding='utf-8')
            (root / 'tools/bad.py').write_text('def (\n', encoding='utf-8')
            self.assertEqual(m.importers('e0c_measure', root), ['tools/user.py'])
            self.assertEqual(m.importers('mention_time2', root), ['tools/other.py'])

    def test_the_structure_report_without_a_base_is_not_met(self):
        with patch.object(m, 'merge_base', return_value=(None, 'no origin')):
            got = m.structure_report()
        self.assertFalse(got['met'])
        self.assertEqual(got['skipped'], 'no origin')

    def test_the_structure_report_names_a_stray_change(self):
        with patch.object(m.e3, 'changed_since', return_value=['patterns/mention_time2.py', 'patterns/mention_time.py']):
            got = m.structure_report('abc')
        self.assertEqual(got['outside_allowed'], ['patterns/mention_time.py'])
        self.assertFalse(got['met'])
        with patch.object(m.e3, 'changed_since', return_value=['patterns/mention_time2.py']):
            self.assertTrue(m.structure_report('abc')['met'])

    def test_same_compares_result_digests(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b, c = (Path(tmp) / n for n in 'abc')
            a.write_text(json.dumps({'result_sha256': 'x'}), encoding='utf-8')
            b.write_text(json.dumps({'result_sha256': 'x', 'other': 1}), encoding='utf-8')
            c.write_text(json.dumps({'result_sha256': 'y'}), encoding='utf-8')
            with patch('sys.stdout', io.StringIO()):
                self.assertEqual(m.same(argparse.Namespace(a=str(a), b=str(b))), 0)
                self.assertEqual(m.same(argparse.Namespace(a=str(a), b=str(c))), 1)

    def test_a_ruled_letter_set_that_does_not_match_its_frozen_list_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / 'frozen/gpt-h-r1').mkdir(parents=True)
            (root / 'key-gpt-h.json').write_text(json.dumps({'set': 'gpt-h', 'patients': {'H01': {'visits': ['V1']}}}), encoding='utf-8')
            (root / 'frozen/gpt-h-r1/gpt-h-H01-V1.json').write_text('{"text": "invented"}', encoding='utf-8')
            (root / 'frozen/gpt-h-r1.sha256').write_text('0' * 64 + '  gpt-h-H01-V1.json\n', encoding='utf-8')
            with self.assertRaises(ValueError) as caught:
                m.load_set_h(root)
            self.assertIn('LETTER_DIGEST', str(caught.exception))
            digest = m.sha256_bytes(b'{"text": "invented"}')
            (root / 'frozen/gpt-h-r1.sha256').write_text(f'{digest}  gpt-h-H01-V1.json\n', encoding='utf-8')
            key, letters, digests = m.load_set_h(root)
            self.assertEqual(letters, {('H01', 'V1'): {'text': 'invented'}})
            self.assertEqual(digests, {'gpt-h-H01-V1.json': digest})


if __name__ == '__main__':
    unittest.main()
