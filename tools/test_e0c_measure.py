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
            'width_days': 10, 'd30_days': 100, 'time_phrase': '', 'span': 'seizure', 'top_at_letter': False}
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
            for banned in ('load_set_h', 'build_cases_h'):   # `secondary_rows` (the ruled run's) goes through E1d's own loader
                if banned in names and fn.name != banned:
                    users.setdefault(banned, set()).add(fn.name)
        self.assertEqual(users.get('load_set_h'), {'build_cases_h', 'letters', 'fidelity'})
        self.assertEqual(users.get('build_cases_h'), {'letters', 'letter_rows', 'fidelity'})
        self.assertEqual(set(m.SETS), {'gpt-h'})
        self.assertIn('secondary_rows', {n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)})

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

    def test_a_ruled_range_seed_needs_the_ruled_flag(self):
        for seeds in ('7301', '7330-7331', '7460', '8401', '8412', '7401-7402'):
            with self.assertRaises(SystemExit, msg=seeds):
                m.cohorts_of(argparse.Namespace(committed=True, seeds=seeds, ruled=False), ())
        got = m.cohorts_of(argparse.Namespace(committed=False, seeds='7461', ruled=False), ())   # just outside every ruled range
        self.assertEqual(got, [7461])
        with self.assertRaises(SystemExit) as caught:
            m.main(['ruled'])
        self.assertIn('--ruled', str(caught.exception))
        for name in ('arms', 'deletion'):
            with self.assertRaises(SystemExit), patch('sys.stderr', io.StringIO()):
                m.main([name])
            with self.assertRaises(SystemExit):
                m.main([name, '--seeds', '7410'])

    def test_no_ruled_seed_is_named_as_a_seed_outside_the_tool_and_its_test(self):
        """Plan 5: none of 7301-7460 and 8401-8412 appears as a seed in verification/, docs/, tools/, patterns/ or the page tools
        (E3d's pattern), save in this tool, its test and the E0c log entry that declares them. (`~/ptm-local/design/` is outside
        the repository and not read here.)"""
        import re
        pattern = re.compile(r'(?<![0-9A-Za-z])(73\d\d|74[0-5]\d|7460|840[1-9]|841[0-2])(?![0-9A-Za-z])')
        allowed = {'tools/e0c_measure.py', 'tools/test_e0c_measure.py', 'tools/e0c_audit.py', 'docs/decisions/engine-increment-log.md'}
        found = {}
        for folder in ('verification', 'docs', 'tools', 'patterns', 'demos'):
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
                    if re.search('seed', line, re.I) and pattern.search(line):
                        found.setdefault(rel, []).append(line.strip()[:80])
        self.assertEqual(found, {})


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
                row(rule='vague', has_phrase=True),
                row(narrowed=True, pin=False, bound='pin', rule='since_previous_visit', top_at_letter=True),
                row(language='nl', narrowed=True, pin=True, bound='pin', rule='age_months'),
                row(language='fr', rule='event_relative')]
        s = m.summarise(rows)
        self.assertEqual(set(s), {'all', 'en', 'nl', 'fr'})
        a = s['all']
        self.assertEqual((a['scored'], a['pins'], a['upper'], a['lower'], a['misses'], a['pin_bound_not_strict']), (9, 3, 1, 1, 1, 2))
        self.assertEqual(a['since_previous_visit'], 1)   # its own bound class, never a pin
        self.assertEqual(a['pins_top_at_letter'], 0)
        self.assertEqual(a['refusals_by_reason'], {'event_relative': 1, 'vague': 1})
        self.assertEqual(a['phrase_gold_untimed_by_reason'], {'vague': 1})
        self.assertNotIn('refusal_triggers', a)
        self.assertEqual(a['miss_list'][0]['time_phrase'], 'in May')
        self.assertEqual(s['nl']['pins'], 1)
        self.assertEqual(a['pin_rate'], 0.3333)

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


def _good_parts():
    results = {l: {'pins': 40, 'misses': 0} for l in m.LANGUAGES}
    results['all'] = {'pins': 120, 'misses': 0}
    return {'soundness': {'met': True, 'pooled': {'narrowed': 100}}, 'defects': {'met': True},
            'letters': {'results': results, 'rules': {'soundness': True, 'non_vacuity': True, 'scorer_sees_misses': True,
                                                      'truth_free_on_letter_patients': True}},
            'deletion': {'checked': 5, 'differs': 0}, 'ast_truth_free': True, 'composition': True,
            'reruns': {'soundness': True, 'letters': True, 'arms': True}, 'stale': 0, 'structure': {'met': True},
            'leakage_audit': {'met': True}, 'fidelity': {'met': True},
            'arms': {'met': True, 'decisions': {'D_norm2_arms_part': {'met': True}}}, 'secondary_misses': 0,
            'secondary_rows': 30, 'clean_worktree': True}


class RuledVerdictTests(unittest.TestCase):
    """The eleven rules and D-norm2 from invented parts; nothing of the ruled data is read."""

    def test_all_rules_met_gives_the_option_and_the_default_switch_eligibility(self):
        got = m.rules_of(_good_parts())
        self.assertTrue(got['met'])
        self.assertEqual(len(got['rules']), 12)
        self.assertEqual((got['decisions']['ship_as_option_off_by_default'], got['decisions']['D_norm2_eligible']), (True, True))

    def test_each_rule_fails_alone(self):
        breaks = {'1_generator_soundness': lambda p: p['soundness'].update(met=False),
                  '2_held_out_soundness': lambda p: p['letters']['rules'].update(soundness=False),
                  '3_non_vacuity': lambda p: p['letters']['rules'].update(non_vacuity=False),
                  '4_scorer_sees_misses': lambda p: p['defects'].update(met=False),
                  '5_truth_free': lambda p: p['deletion'].update(differs=1),
                  '6_composition_and_default': lambda p: p.update(composition=False),
                  '7_reproducible': lambda p: p['reruns'].update(letters=False),
                  '8_no_stale_provenance': lambda p: p.update(stale=1),
                  '9_structure': lambda p: p['structure'].update(met=False),
                  '10_leakage_audit': lambda p: p['leakage_audit'].update(met=False),
                  '11_fidelity': lambda p: p['fidelity'].update(met=False),
                  'd_arms_sound': lambda p: p['arms'].update(met=False)}
        breaks['1_generator_soundness_with_nothing_narrowed'] = lambda p: p['soundness']['pooled'].update(narrowed=0)
        breaks['9_structure_from_a_dirty_worktree'] = lambda p: p.update(clean_worktree=False)
        for rule, breaker in breaks.items():
            parts = _good_parts()
            breaker(parts)
            got = m.rules_of(parts)
            self.assertFalse(got['rules'][rule.replace('_with_nothing_narrowed', '').replace('_from_a_dirty_worktree', '')], rule)
            self.assertFalse(got['met'], rule)
            self.assertFalse(got['decisions']['ship_as_option_off_by_default'], rule)

    def test_a_language_with_no_scored_rows_is_not_met_and_does_not_crash(self):
        parts = _good_parts()
        del parts['letters']['results']['fr']
        got = m.rules_of(parts)
        self.assertEqual(got['decisions']['languages_short_of_the_pin_floor'], ['fr'])
        self.assertEqual(m.summarise([]).get('fr', m.NO_ROWS), m.NO_ROWS)

    def test_rule_10_reads_the_audit_result_file_and_fails_without_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / 'audit-result.json'
            good.write_text(json.dumps({'forbidden_accesses': 0, 'transcripts': {'a': 'x', 'b': 'y'}}), encoding='utf-8')
            got = m.audit_input(str(good))
            self.assertTrue(got['met'])
            self.assertEqual(got['sha256'], m.sha256_bytes(good.read_bytes()))
            self.assertEqual(got['transcripts'], 2)
            bad = Path(tmp) / 'bad.json'
            for body in ({'forbidden_accesses': 1, 'transcripts': {'a': 'x'}}, {'forbidden_accesses': 0}, {'forbidden_accesses': 0, 'transcripts': {}}):
                bad.write_text(json.dumps(body), encoding='utf-8')
                self.assertFalse(m.audit_input(str(bad))['met'], body)
            bad.write_text('not json', encoding='utf-8')
            self.assertFalse(m.audit_input(str(bad))['met'])
        for missing in (None, '/nonexistent/audit.json'):
            self.assertFalse(m.audit_input(missing)['met'])

    def test_rules_5_and_6_run_the_named_tests_and_record_the_outcome(self):
        got = m.run_tests(('patterns.test_mention_time2.TruthFreeTests',))
        self.assertTrue(got['ok'])
        self.assertGreaterEqual(got['ran'], 3)
        failing = m.run_tests(('patterns.test_mention_time2.NoSuchTests',))
        self.assertFalse(failing['ok'])
        self.assertTrue(all(t.startswith('patterns.') for t in m.RULE5_TESTS + m.RULE6_TESTS))
        self.assertIn('patterns.test_execution_store.MatcherScalingTests.test_output_is_byte_identical_to_the_matcher_before_chunking',
                      m.RULE6_TESTS)   # the 300 digests

    def test_the_ruled_run_takes_the_page_cohort_for_soundness_only(self):
        args = argparse.Namespace(letters='x', node='n')
        self.assertTrue(m.ruled_namespace(args, committed=True).committed)
        for name in ('defects', 'arms', 'letters'):
            ns = m.ruled_namespace(args)
            self.assertFalse(ns.committed, name)
            self.assertTrue(ns.ruled)
        self.assertEqual(m.cohorts_of(m.ruled_namespace(args), m.ARM_SEEDS), list(m.ARM_SEEDS))
        self.assertEqual(m.cohorts_of(m.ruled_namespace(args, committed=True), m.DEFECT_SEEDS)[0], m.e0.COMMITTED)
        source = Path(m.__file__).read_text(encoding='utf-8')
        body = source[source.index('def ruled(args):'):source.index('# Structure, reproducibility')]
        self.assertIn('committed=True, output=out[\'soundness\']', body)
        self.assertEqual(body.count('committed=True'), 1)

    def test_the_ruled_run_names_the_five_reports_and_adds_them_before_rule_8(self):
        source = Path(m.__file__).read_text(encoding='utf-8')
        body = source[source.index('def ruled(args):'):source.index('# Structure, reproducibility')]
        for key in ('soundness', 'defects', 'letters', 'arms', 'fidelity'):
            self.assertIn(f"REPORTS[k] for k in", body)
            self.assertIn(f"'{key}'", body)
        self.assertLess(body.index("'git', 'add'"), body.index('check_report_provenance'))
        self.assertTrue(all(m.REPORTS[k].startswith('verification/e0c-') for k in ('soundness', 'defects', 'letters', 'arms', 'fidelity', 'ruled')))
        self.assertIn('PYTHONHASHSEED', source)   # the reruns are other processes

    def test_d_norm2_needs_secondary_rows(self):
        parts = _good_parts()
        parts['secondary_rows'] = 0
        got = m.rules_of(parts)
        self.assertTrue(got['met'])
        self.assertFalse(got['decisions']['D_norm2_eligible'])

    def test_a_skipped_test_is_not_a_pass(self):
        class Done:
            returncode = 0
            stdout = ''
            stderr = 'Ran 3 tests in 0.1s\n\nOK (skipped=1)\n'
        with patch.object(m.subprocess, 'run', return_value=Done()):
            got = m.run_tests(('x.y',))
        self.assertEqual((got['ran'], got['skipped'], got['ok']), (3, 1, False))

    def test_the_lexicon_check_is_computed_here(self):
        with tempfile.TemporaryDirectory() as tmp:
            blind = Path(tmp)
            data = m.ROOT / m.mt2.LEXICON_DIR
            (blind / 'delivery-r1.json').write_bytes((data / 'blind-r1.json').read_bytes())
            (blind / 'delivery-r2.json').write_bytes((data / 'blind-r2.json').read_bytes())
            got = m.lexicon_check(blind)
            self.assertTrue(got['met'], got)
            (blind / 'delivery-r2.json').write_bytes(b'[]')
            got = m.lexicon_check(blind)
            self.assertFalse(got['met'])
            self.assertFalse(got['checks']['blind-r2.json_is_the_delivery'])
            self.assertFalse(m.lexicon_check(Path(tmp) / 'absent')['met'])

    def test_letters_and_fidelity_refuse_without_ruled(self):
        for name in ('letters', 'fidelity'):
            with self.assertRaises(SystemExit):
                m.main([name])

    def test_the_lexicon_digest_keys_are_paths_a_provenance_check_finds(self):
        import check_report_provenance as crp
        for key in m.mt2.lexicon_digests():
            self.assertTrue((m.ROOT / key).is_file(), key)
        found = crp.artifact_maps({'lexicon_digests': m.mt2.lexicon_digests()}, [])
        self.assertEqual(len(found), 1)
        self.assertTrue(all(crp.repository_path(k) for k in found[0]))

    def test_d_norm2_needs_the_secondary_and_the_arms_part_and_a_short_language_is_named(self):
        parts = _good_parts()
        parts['secondary_misses'] = 1
        got = m.rules_of(parts)
        self.assertTrue(got['met'])
        self.assertFalse(got['decisions']['D_norm2_eligible'])
        parts = _good_parts()
        parts['arms']['decisions']['D_norm2_arms_part']['met'] = False
        self.assertFalse(m.rules_of(parts)['decisions']['D_norm2_eligible'])
        parts = _good_parts()
        parts['letters']['results']['nl']['pins'] = 12
        self.assertEqual(m.rules_of(parts)['decisions']['languages_short_of_the_pin_floor'], ['nl'])


class DevelopmentRunTests(unittest.TestCase):
    """Behavioural checks on development cohorts only (the generator's page cohort and seed 5201)."""

    def test_the_deletion_check_holds_on_a_development_cohort_and_a_leak_is_seen(self):
        from patterns import mention_time2 as mt
        with tempfile.TemporaryDirectory() as tmp:
            cohort = m.e0.generate(5201, Path(tmp) / 'c.json')
            self.assertEqual(m.deletion_check(cohort), {'checked': 1, 'differs': 0})
            # a control: a stripper that keeps a truth-dependent difference in the notes is seen
            real = m.e1d.strip

            def leaky(c):
                out = real(c)
                note = next(r for r in out['patients'][0]['records'] if 'text' in r)
                note['occurred'] = {k: '2019-04-01' + v[10:] for k, v in note['occurred'].items()}
                return out
            with patch.object(m.e1d, 'strip', leaky):
                self.assertGreater(m.deletion_check(cohort)['differs'], 0)
            # a stronger control (review T7): a wrapper that reads the patient's truth is seen, because the stripped copy has none
            original = m.sm2.NormalisedBase.narrow

            def peeking(self, patient, converted):
                out = original(self, patient, converted)
                n = len(patient.get('truth', {}).get('events', []))
                return {**out, 'events': [{**e, 'evidence': {**e.get('evidence', {}), 'peek': n}} if e['kind'] == 'mention' else e
                                          for e in out['events']]}
            with patch.object(m.sm2.NormalisedBase, 'narrow', peeking):
                self.assertGreater(m.deletion_check(cohort)['differs'], 0)
            self.assertEqual(m.deletion_check(cohort), {'checked': 1, 'differs': 0})
            self.assertTrue(mt)

    def test_the_arms_run_end_to_end_on_the_page_cohort_and_is_sound_against_t(self):
        try:
            import duckdb  # noqa: F401
        except ImportError:
            self.skipTest('no duckdb')
        node = Path(m.NODE_DEFAULT)
        if not node.exists():
            self.skipTest('no node')
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'arms.json'
            args = argparse.Namespace(committed=True, seeds=None, ruled=False, output=str(out), node=str(node))
            report = m.arms(args)
            self.assertTrue(report['met'])
            self.assertEqual(set(report['per_seed'][str(m.e0.COMMITTED)]['arms']), set(m.ARMS))
            self.assertEqual(report['ruled']['rule_d_GTK2_sound_against_T']['GTK2_results_not_borne_out_by_T'], 0)
            self.assertIn('D_norm2_arms_part', report['decisions'])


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


class AuditTests(unittest.TestCase):
    """tools/e0c_audit.py on invented transcripts."""

    def _transcript(self, tmp, name, uses):
        lines = [json.dumps({'message': {'content': [{'type': 'tool_use', 'name': n, 'input': i}]}}) for n, i in uses]
        path = Path(tmp) / name
        path.write_text('\n'.join(lines) + '\n', encoding='utf-8')
        return str(path)

    def test_forbidden_accesses_are_counted_and_content_is_not_an_access(self):
        import e0c_audit as audit
        with tempfile.TemporaryDirectory() as tmp:
            clean = self._transcript(tmp, 'clean.jsonl', [
                ('Read', {'file_path': '/r/patterns/mention_time2.py'}),
                ('Bash', {'command': 'python tools/e0c_measure.py probe --letters ~/ptm-local/letters'}),
                ('Write', {'file_path': '/r/notes.md', 'content': 'never open ptm-local/design or e0c-plan.md; seed 7301'}),
                ('Bash', {'command': 'python tools/e0c_measure.py soundness --seeds 5201'})])
            self.assertEqual(audit.audit([clean])['forbidden_accesses'], 0)
            dirty = self._transcript(tmp, 'dirty.jsonl', [
                ('Read', {'file_path': '/home/u/ptm-local/design/extraction/e0c-plan.md'}),
                ('Glob', {'pattern': '*', 'path': '/home/u/ptm-local/letters/h'}),
                ('Grep', {'path': '/home/u/ptm-local/letters', 'glob': 'key-gpt-h*'}),
                ('Bash', {'command': 'cat ~/ptm-local/letters/a.json'}),
                ('Bash', {'command': 'python tools/e0c_measure.py fidelity'}),
                ('Bash', {'command': 'python tools/e0c_measure.py soundness --seeds 7301-7310'}),
                ('Read', {'file_path': '/home/u/ptm-local/e0c/blind/writing-brief-r1.md'})])
            got = audit.audit([clean, dirty])
            self.assertGreaterEqual(got['forbidden_accesses'], 7)
            self.assertEqual(set(got['transcripts']), {'clean.jsonl', 'dirty.jsonl'})
            self.assertEqual(got['transcripts']['clean.jsonl'], m.sha256_bytes(Path(clean).read_bytes()))
            self.assertTrue({h['rule'] for h in got['hits']} >= {'design_folder', 'plan_file', 'letters_folder', 'ruled_command', 'ruled_seed',
                                                                  'writing_brief'})
            out = Path(tmp) / 'out.json'
            self.assertEqual(audit.main([clean, '--output', str(out)]), 0)
            self.assertEqual(json.loads(out.read_text(encoding='utf-8'))['forbidden_accesses'], 0)

    def test_heredoc_bodies_and_seed_patterns_are_not_runs_but_paths_in_them_are_accesses(self):
        import e0c_audit as audit
        with tempfile.TemporaryDirectory() as tmp:
            benign = self._transcript(tmp, 'benign.jsonl', [
                ('Bash', {'command': "cat >> docs/log.md <<'EOF'\nThe ruled run (`letters`, seeds 7301-7400) needs --ruled.\nEOF\ntail -3 docs/log.md"}),
                ('Bash', {'command': "python - <<'EOF'\ns = \"p.add_argument('--ruled')\"\nEOF\npython tools/e0c_measure.py soundness --committed"}),
                ('Bash', {'command': 'grep -rlE "(73[0-9][0-9]|840[1-9])" verification docs'}),
                ('Bash', {'command': "grep -n \"'--ruled'\" tools/e0c_measure.py"})])
            self.assertEqual(audit.audit([benign])['forbidden_accesses'], 0)
            bad = self._transcript(tmp, 'bad.jsonl', [
                ('Bash', {'command': "python - <<'EOF'\nopen('/home/u/ptm-local/letters/h/x.json').read()\nEOF"}),
                ('Bash', {'command': "cat <<'EOF' > /dev/null\nnote\nEOF\npython tools/e0c_measure.py ruled --ruled"}),
                ('Bash', {'command': 'python tools/e0c_measure.py arms --seeds=7401,7402'}),
                ('Bash', {'command': 'python tools/e0c_measure.py soundness --ruled --committed'}),
                ('Bash', {'command': 'python demos/mockups/synthetic/generate.py --seed 8405'})])
            rules = [h['rule'] for h in audit.audit([bad])['hits']]
            self.assertIn('letters_folder', rules)
            self.assertIn('heldout_letters', rules)
            self.assertEqual(rules.count('ruled_command'), 2)
            self.assertEqual(rules.count('ruled_seed'), 2)


class RecordFidelityTests(unittest.TestCase):
    """W4: `fidelity_case`'s record checks. The substitution drops every note that is not a visit's letter, so the original's
    records compare with the substituted list only minus those notes, and the dropped records must be exactly them. The
    fixture is a generated development patient (seed 5201); the letters' notes are its first five."""

    @classmethod
    def setUpClass(cls):
        import e0_measure as e0
        with tempfile.TemporaryDirectory() as tmp:
            cohort = e0.generate(5201, Path(tmp) / 'cohort.json')
        cls.original = cohort['patients'][0]['records']
        notes = [r['record_id'] for r in cls.original if r['kind'] == 'note']
        cls.replaced = set(notes[:5])
        cls.kept = [r for r in cls.original if r['kind'] != 'note' or r['record_id'] in cls.replaced]
        assert len(notes) > 5 and len(cls.kept) < len(cls.original)

    def check(self, records):
        return m.record_fidelity(records, self.original, self.replaced)

    def test_the_substitution_that_drops_only_the_non_visit_notes_holds(self):
        self.assertEqual(self.check(self.kept), {'record_ids_and_dates_equal': True, 'dropped_records_are_the_non_visit_notes': True})

    def test_the_uncorrected_comparison_would_have_failed_it(self):
        self.assertNotEqual([(r['record_id'], r['occurred']) for r in self.kept],
                            [(r['record_id'], r['occurred']) for r in self.original])

    def test_planted_a_dropped_record_that_is_not_a_note(self):
        gone = next(r for r in self.kept if r['kind'] == 'measurement')
        got = self.check([r for r in self.kept if r is not gone])
        self.assertFalse(got['dropped_records_are_the_non_visit_notes'])
        self.assertFalse(got['record_ids_and_dates_equal'])

    def test_planted_a_dropped_visit_note_and_a_changed_date(self):
        got = self.check([r for r in self.kept if r['record_id'] not in list(self.replaced)[:1]])
        self.assertFalse(got['dropped_records_are_the_non_visit_notes'])
        moved = [dict(r, occurred={**r['occurred'], 'earliest': '2001-01-01T00:00'}) if i == 0 else r for i, r in enumerate(self.kept)]
        got = self.check(moved)
        self.assertEqual(got, {'record_ids_and_dates_equal': False, 'dropped_records_are_the_non_visit_notes': True})

    def test_planted_a_non_visit_note_kept(self):
        extra = next(r for r in self.original if r['kind'] == 'note' and r['record_id'] not in self.replaced)
        got = self.check(sorted(self.kept + [extra], key=lambda r: self.original.index(r)))
        self.assertFalse(got['dropped_records_are_the_non_visit_notes'])

    def test_the_verdict_needs_the_new_conjunct(self):
        ok = {'other_records_unchanged': True, 'gold_layer_identity_by_timing': {'v1': True}, 'birth_date_equal': True,
              'record_ids_and_dates_equal': True, 'dropped_records_are_the_non_visit_notes': True, 'truth_events_equal': True}
        self.assertTrue(m.fidelity_ok(ok))
        self.assertFalse(m.fidelity_ok({**ok, 'dropped_records_are_the_non_visit_notes': False}))
