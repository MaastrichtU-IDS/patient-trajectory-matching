"""W17's rule tool (`tools/w17_measure.py`): the ruled seeds and labels refused in development mode (and the spent blocks and labels
of earlier increments refused in every mode), case k's seed, every planted miss registered and restored, the crafted cohort
deterministic with every placement inside its interval, the evaluator's own negative rows on a hand fixture (letters filtered as the
plan says, gene reports per record before the first finding, undetermined records), the S5 helpers, S3's own coverage, the scope
rule able to fail, the rerun tables checked against W6's own argparse, and the evaluator's independence (no top-level import of the
code under test). Synthetic data only; nothing here runs a ruled seed or label, a timed run or `regenerate`."""
import argparse
import ast
import json
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import w6_measure as w6  # noqa: E402
import w17_measure as m  # noqa: E402

COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'
needs_cohort = unittest.skipUnless(COHORT.is_file(), 'the generated cohort is needed (python demos/mockups/synthetic/generate.py)')


class SeedTests(unittest.TestCase):
    def test_the_ruled_block_extension_and_reserve(self):
        self.assertEqual((m.RULED_SEEDS[0], m.RULED_SEEDS[-1], len(m.RULED_SEEDS)), (8501, 8530, 30))
        self.assertEqual((m.RULED_EXTENSION[0], m.RULED_EXTENSION[-1]), (8531, 8560))
        self.assertEqual(m.RULED_LABELS, ('w17-rule', 'w17-defects-rule', 'w17-stress-rule'))

    def test_development_never_names_a_ruled_seed_or_label(self):
        for seed in m.DEV_SEEDS:
            self.assertFalse(m.is_ruled_seed(seed), seed)
            self.assertFalse(m.is_spent_seed(seed), seed)
        self.assertNotIn(m.DEV_LABEL, m.RULED_LABELS)
        self.assertNotIn(m.DEV_DEFECTS_LABEL, m.RULED_LABELS)

    def test_a_ruled_seed_or_label_needs_the_ruled_flag(self):
        with self.assertRaises(SystemExit):
            m.check_cohorts(['page', 8501], ruled=False)
        with self.assertRaises(SystemExit):
            m.check_label('w17-rule', ruled=False)
        m.check_cohorts(['page', 4601, 'crafted'], ruled=False)

    def test_earlier_increments_spent_blocks_and_labels_are_refused_in_every_mode(self):
        for seed in (w6.RULED_SEEDS[0], w6.RULED_EXTENSION[-1]):
            for ruled in (False, True):
                with self.assertRaises(SystemExit):
                    m.check_cohorts([seed], ruled=ruled)
        for label in w6.RULED_LABELS:
            with self.assertRaises(SystemExit):
                m.check_label(label, ruled=True)

    def test_case_k_maps_to_its_seed_and_a_development_label_never_names_a_ruled_number(self):
        a = m.case_rng('w17-rule', 'S1', 31).random()
        self.assertEqual(a, __import__('random').Random('w17-rule-S1-8502-1').random())
        b = m.case_rng(m.DEV_LABEL, 'S1', 31).random()
        self.assertEqual(b, __import__('random').Random(f'{m.DEV_LABEL}-S1-1-1').random())

    def test_only_the_ruled_run_writes_under_verification(self):
        args = argparse.Namespace(output=str(ROOT / 'verification/w17-served-report.json'), ruled=False)
        with self.assertRaises(SystemExit):
            m.output_for(args, 'served')


class PlantTests(unittest.TestCase):
    PAIRS_61 = {
        ('polarity_ignored', 'reference'), ('polarity_ignored', 'worlds'), ('negative_counted_as_x', 'reference'),
        ('negative_counted_as_x', 'worlds'), ('negatives_not_loaded', 'served'), ('negative_time_d30', 'served'),
        ('coded_only_keeps_letter_negatives', 'served'), ('prune_drops_negative_patients', 'served'),
        ('negative_description_missing', 'served'), ('negatives_not_renamed', 'served'), ('gene_letter_negation_counted', 'served'),
        ('negative_closure_upward', 'served'), ('hypothetical_or_family_kept', 'served'), ('superseded_note_negation_kept', 'served'),
        ('gene_negative_after_finding', 'served'), ('gene_benign_not_negative', 'served'), ('exclusions_applied_to_negative', 'served'),
        ('undetermined_ignored_for_negative_gene', 'served'), ('coverage_by_positive_sources', 'coverage'),
        ('negative_coverage_ignored', 'coverage'), ('context_negatives_id_always', 'metamorphic'),
        ('translator_writes_present', 'metamorphic'), ('negative_concept_falls_back_positive', 'metamorphic'),
        ('partial_keeps_negative', 'metamorphic'), ('search_budget_one', 'unresolved'), ('page_negative_as_positive', 'census'),
        ('translator_drops_polarity', 'census'), ('page_gene_nrv_only', 'census'), ('page_event_window_answers', 'census'),
        ('page_negative_counted_as_x', 'census'), ('slow_negative_loader', 'speed'),
        # plan correction `optional_negative_to_s2`: S5 (ii) cannot fire on it (R answered as R−N, never better)
        ('negative_step_optional', 'served')}

    def test_every_ruled_pair_is_registered(self):
        got = {(p, r) for p, (_, _, must) in m.PLANTS.items() for r in must}
        self.assertEqual(got, self.PAIRS_61)
        self.assertIn('optional_negative_to_s2', m.CORRECTIONS_BY_RULE['served'])

    def test_each_plant_must_be_caught_only_by_a_rule_that_runs_it(self):
        for p, (_, rules, must) in m.PLANTS.items():
            self.assertLessEqual(set(must), set(rules), p)

    def test_every_engine_and_store_plant_is_bound_and_restored(self):
        TG, SN = m.code('patterns.trajectory_graph'), m.code('patterns.store_negatives')
        before = (TG._W17_DEFECT, SN._DEFECT, SN.match)
        for name in (*m.ENGINE_PLANTS, *m.STORE_PLANTS, 'negative_step_optional', 'search_budget_one'):
            with m.planted(name):
                self.assertTrue(TG._W17_DEFECT == name or SN._DEFECT == name or SN.match is not before[2], name)
            self.assertEqual((TG._W17_DEFECT, SN._DEFECT, SN.match), before, name)

    def test_an_unknown_plant_refuses_to_run(self):
        with self.assertRaises(SystemExit):
            with m.planted('no_such_plant'):
                pass

    def test_the_evaluator_s_engine_is_shielded_from_an_engine_plant(self):
        TG = m.code('patterns.trajectory_graph')
        with m.planted('negatives_not_renamed'):
            with m.evaluator_engine(TG):
                self.assertIsNone(TG._W17_DEFECT)
            self.assertEqual(TG._W17_DEFECT, 'negatives_not_renamed')


def _cohort(records, concepts=None):
    concepts = concepts or {
        'dev_regression': {'label': 'regression', 'kind': 'phenotype', 'parents': [], 'codings': [{'system': 'L', 'code': 'DR'}]},
        'gene:CDKL5': {'label': 'CDKL5', 'kind': 'gene', 'parents': [], 'codings': [{'system': 'HGNC', 'code': 'CDKL5'}]},
        'gene:SCN1A': {'label': 'SCN1A', 'kind': 'gene', 'parents': [], 'codings': [{'system': 'HGNC', 'code': 'SCN1A'}]}}
    return {'concepts': concepts, 'patients': [{'patient_id': 'X1', 'birth_date': '2015-01-01', 'records': records}]}


def _note(rid, day, mentions, **extra):
    return {'record_id': rid, 'source': 'letters', 'kind': 'note', 'occurred': {'earliest': f'{day}T00:00', 'latest': f'{day}T23:59'},
            'recorded_at': f'{day}T12:00', 'mentions': mentions, **extra}


def _mention(concept, assertion='absent', experiencer='patient', text='no regression'):
    return {'concept': concept, 'assertion': assertion, 'experiencer': experiencer, 'span': [0, len(text)], 'text': text}


def _gene(rid, gene, reported, klass, **extra):
    return {'record_id': rid, 'source': 'genetics', 'kind': 'genetic_result', 'coding': {'system': 'HGNC', 'code': gene},
            'occurred': {'earliest': '2016-01-01T00:00', 'latest': '2016-01-01T23:59'}, 'recorded_at': f'{reported}T09:00',
            'attributes': {'classification': klass, 'method': 'panel'}, **extra}


class EvaluatorRowsTests(unittest.TestCase):
    """The evaluator's own negative rows (2.1, 2.2, 2.7), from a hand fixture."""

    def rows(self, records):
        n = m.Negatives(_cohort(records))
        return sorted((r['id'], r['concept']) for r in n.rows['X1']), n.undetermined['X1']

    def test_letters_patient_absent_mentions_in_a_performed_not_superseded_note_only(self):
        rows, _ = self.rows([
            _note('L1', '2016-02-01', [_mention('dev_regression'), _mention('dev_regression', experiencer='family'),
                                       _mention('dev_regression', assertion='hypothetical'), _mention('gene:CDKL5')]),
            _note('L2', '2016-03-01', [_mention('dev_regression')]),
            _note('L3', '2016-03-02', [], supersedes='L2', status='amended'),
            _note('L4', '2016-04-01', [_mention('dev_regression')], status='cancelled')])
        self.assertEqual(rows, [('letters/L1#n0', 'dev_regression')])

    def test_gene_reports_per_record_before_the_first_finding(self):
        rows, und = self.rows([
            _gene('G1', 'CDKL5', '2017-02-01', 'no relevant variant'),
            _gene('G2', 'CDKL5', '2017-06-01', 'pathogenic', supersedes='G1', status='amended'),
            _gene('G3', 'CDKL5', '2017-09-01', 'no relevant variant', supersedes='G2', status='amended'),
            _gene('G4', 'SCN1A', '2018-02-01', 'benign'), _gene('G5', 'SCN1A', '2018-04-01', 'likely benign')])
        # G3's chain: G1 NRV (a negative), G2 a finding, G3 after it (not a negative)
        self.assertEqual(rows, [('genetics/G3#g0', 'gene:CDKL5'), ('genetics/G4#g0', 'gene:SCN1A'), ('genetics/G5#g0', 'gene:SCN1A')])
        self.assertEqual(und, [])

    def test_an_unclassified_report_before_any_finding_makes_the_record_undetermined(self):
        rows, und = self.rows([_gene('G7', 'SCN1A', '2018-08-01', None)])
        self.assertEqual(rows, [])
        self.assertEqual([(u['concept'], u['record']) for u in und], [('gene:SCN1A', 'genetics/G7')])

    def test_the_downward_closure_and_left_out_kinds(self):
        n = m.Negatives(_cohort([_note('L1', '2016-02-01', [_mention('dev_regression')])]))
        ancestors = {'febrile_regression': ['dev_regression']}
        self.assertEqual(len(n.binding('X1', 'febrile_regression', ancestors)), 1)     # the parent's negation covers the child
        self.assertEqual(n.binding('X1', 'dev_regression', {}, kinds=('mention',)), [])
        self.assertEqual(n.recorders('dev_regression', {}), {'letters'})


class HelperTests(unittest.TestCase):
    def spec(self):
        return {'query': {'steps': [{'id': 'N', 'concept': 'x', 'polarity': 'absent'}, {'id': 'A', 'concept': 'y'}],
                          'relations': [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'A'}], 'relaxations': [{'id': 'w'}],
                          'budget': '1'},
                'windows': {'P1': {'start': 0, 'end': 10}}, 'partial': True}

    def test_without_negative_drops_the_step_its_relations_and_relaxations(self):
        r = m.without_negative(self.spec())
        self.assertEqual([s['id'] for s in r['query']['steps']], ['A'])
        self.assertEqual((r['query']['relations'], r['query']['relaxations'], r['query']['budget']), ([], [], '0'))
        self.assertNotIn('partial', r)

    def test_has_negative_and_polarity_keys(self):
        self.assertTrue(m.has_negative(self.spec()['query']))
        self.assertEqual(m.polarity_keys({'steps': [{'id': 'A', 'polarity': 'present'}, {'id': 'B'}]}), ['A'])
        self.assertFalse(m.has_negative({'steps': [{'id': 'A', 'polarity': 'present'}]}))

    def test_k_g_and_l3_dev_are_frozen_for_every_class_and_measure(self):
        self.assertEqual(set(m.K_G), set(m.L2_CLASSES))
        self.assertEqual(set(m.L3_DEV), {'sidecar_build_s', 'parent_peak_rss_mib', 'child_start_s', 'child_peak_rss_mib'})
        self.assertAlmostEqual(round(m.L3_FACTOR * m.L3_DEV['sidecar_build_s'], 2), 0.14)
        self.assertTrue(all(k > 1 for k in m.K_G.values()))

    def test_the_census_reports_each_cohort_s_causes(self):
        got = m.cohort_summary({'causes': {'letter-mentions': 2, 'coverage': 2430}, 'patients': 3744, 'equal': 1310, 'answered': 78,
                                'refusedBoth': 12, 'unexplained': []})
        self.assertEqual(got, {'causes': {'coverage': 2430, 'letter-mentions': 2}, 'patients': 3744, 'equal': 1310, 'answered': 78,
                               'refusedBoth': 12})
        self.assertEqual(m.cohort_summary({'failures': [['a page check failed', '...']]})['causes'], {})

    def test_positive_twin(self):
        twin = m.positive_twin(self.spec())
        self.assertFalse(any('polarity' in s for s in twin['query']['steps']))

    def test_own_coverage_is_each_source_s_record_span(self):
        cohort = _cohort([_note('L1', '2016-02-01', []), _note('L2', '2016-05-01', []),
                          _gene('G1', 'SCN1A', '2017-01-01', 'benign')])
        cov = m.own_coverage(cohort)['X1']
        self.assertEqual([c[0] for c in cov], ['genetics', 'letters'])
        letters = cov[1]
        self.assertEqual((letters[1], letters[2]), (m.micros('2016-02-01T00:00'), m.micros('2016-05-01T23:59')))


@needs_cohort
class UnresolvedTests(unittest.TestCase):
    """The catch of (search_budget_one, unresolved), declared unit-like (team-lead's ruling, 2026-12-29). A hand fixture: two patients,
    each with two letters documenting regression absent, then a coded regression. "No regression from a documented absence to the window's
    end" must try each absence before it answers none, so it needs more than one search node: at the hosted 1,000 it resolves, with
    the plant bound it is unresolved SEARCH_BUDGET_EXHAUSTED for both, and U1's per-request check (more than max(5%, 1 patient)) fails."""

    def fixture(self, tmp):
        import w4_measure as w4
        page = json.loads(COHORT.read_text())
        text = 'No regression of motor or language skills.'

        def day(d):
            return {'earliest': f'{d}T00:00', 'latest': f'{d}T23:59', 'precision': 'day', 'as_written': d}

        def letter(pid, i, d):
            return {'record_id': f'{pid}-N{i}', 'source': 'letters', 'kind': 'note', 'occurred': day(d), 'recorded_at': f'{d}T12:00',
                    'available_at': f'{d}T13:00', 'text': text, 'language': 'en',
                    'mentions': [{'concept': 'dev_regression', 'assertion': 'absent', 'experiencer': 'patient',
                                  'span': [0, len(text)], 'text': 'regression'}]}
        def patient(pid):
            coded = {'record_id': f'{pid}-E1', 'source': 'ehr', 'kind': 'condition', 'occurred': day('2019-06-01'),
                     'coding': {'system': 'HPO', 'code': 'HP:0002376', 'display': 'Developmental regression'},
                     'recorded_at': '2019-06-01T12:00', 'available_at': '2019-06-01T13:00'}
            return {'patient_id': pid, 'sex': 'F', 'birth_date': '2015-01-01', 'records': [
                letter(pid, 1, '2016-01-15'), letter(pid, 2, '2016-02-15'), coded],
                'follow_up': {'last_contact': '2020-01-01', 'snapshot': '2020-01-31', 'gap': None}}
        path = Path(tmp) / 'fixture.json'
        path.write_text(json.dumps({**{k: v for k, v in page.items() if k != 'patients'}, 'reference_patient_id': 'X1',
                                    'patients': [patient('X1'), patient('X2')]}))
        cohort = w4.Cohort('fixture', path, Path(tmp) / 'root', [], {}, {})
        windows = {pid: {'start': 0, 'end': 5 * 365 * m.DAY_MINUTES} for pid in ('X1', 'X2')}
        case = {'name': 'absence endpoint / dev_regression / stated findings',
                **m.template_request('absence endpoint', 'dev_regression', windows, None)}
        return cohort, case

    def u1(self, plant):
        import tempfile
        from collections import Counter
        with tempfile.TemporaryDirectory() as tmp:
            cohort, case = self.fixture(tmp)
            try:
                tally, fails, rows, examples = Counter(), Counter(), [], []
                with m.planted(plant):
                    answer, refusal = cohort.served({k: v for k, v in case.items() if k != 'name'})
                    self.assertIsNone(refusal)
                    m.unresolved_of(cohort, tally, rows, fails, examples, cases=[case])
                return answer['results'], tally, fails
            finally:
                cohort.close()

    def test_the_hosted_budget_resolves_the_fixture(self):
        results, tally, fails = self.u1(None)
        self.assertEqual([(r['status'], r.get('reason')) for r in results], [('none', None)] * 2)
        self.assertEqual((tally['windowed patient-results'], tally['budget-unresolved']), (2, 0))
        self.assertEqual(dict(fails), {})

    def test_search_budget_one_is_caught_by_u1_s_per_request_check(self):
        results, tally, fails = self.u1('search_budget_one')
        self.assertEqual([(r['status'], r.get('reason')) for r in results], [('unresolved', 'SEARCH_BUDGET_EXHAUSTED')] * 2)
        self.assertEqual(tally['budget-unresolved'], 2)
        self.assertEqual(dict(fails), {'U1: a request above max(5%, 1 patient) budget-unresolved': 1})

    def test_the_pair_is_unit_like(self):
        self.assertIn(('search_budget_one', 'unresolved'), m.UNIT_LIKE)


@needs_cohort
class CraftedTests(unittest.TestCase):
    def test_the_crafted_cohort_is_deterministic_and_every_placement_fits(self):
        a, b = m.crafted_bytes(COHORT), m.crafted_bytes(COHORT)
        self.assertEqual(a, b)
        cohort, manifest = json.loads(a[0]), json.loads(a[1])
        self.assertEqual(len(cohort['patients']), 96)
        self.assertEqual(m.placements_fit(manifest), [])
        self.assertEqual(len(manifest['ap']), 24)


class ScopeTests(unittest.TestCase):
    def test_the_scope_rule_can_fail(self):
        ok = m.scope_of(['patterns/trajectory_graph.py', 'patterns/store_negatives.py', 'demos/mockups/store_trajectory.py',
                         'tools/test_w17_measure.py', 'demos/mockups/test_negatives_page.cjs'])
        self.assertEqual(ok['failure_total'], 0, ok)
        bad = m.scope_of(['patterns/execution_store.py', 'tools/w6_measure.py', 'README.md', 'patterns/test_api_census.py'])
        self.assertEqual(sorted(bad['untouched_changed']), ['patterns/execution_store.py', 'patterns/test_api_census.py',
                                                            'tools/w6_measure.py'])
        self.assertEqual(bad['not_allowed'], ['README.md'])
        self.assertEqual(len(bad['served_changes_missing']), 3)

    def test_a_frozen_report_is_not_allowed_to_change(self):
        got = m.scope_of(['verification/w6-speed-report.json', *m.SERVED_CHANGES_W17])
        self.assertEqual(got['not_allowed'], ['verification/w6-speed-report.json'])


    def test_d61s_inline_w17_scope_equals_this_tools(self):
        """T39 (ledger #105): `d61_measure.scope_w17` (group B's rule 13) holds W17's sets inline, so that `ruled_w17`'s closure
        stays in d61_measure; they must be this tool's, and the two rules must agree on every path either names."""
        import d61_measure as d61
        self.assertEqual(d61.ALLOWED_W17, m.ALLOWED_W17)
        self.assertEqual(d61.UNTOUCHED_W17, m.UNTOUCHED_W17)
        self.assertEqual(d61.UNTOUCHED_PREFIXES_W17, m.UNTOUCHED_PREFIXES_W17)
        self.assertEqual(d61.SERVED_CHANGES_W17, m.SERVED_CHANGES_W17)
        self.assertEqual(set(d61.FROZEN_W17), {f'verification/{n}-report.json' for n in m.FROZEN_W17})
        self.assertEqual(set(d61.W17_REPORTS), set(m.REPORTS.values()))
        self.assertEqual(len(d61.STALE_UNION_W17), 69)
        paths = [*m.ALLOWED_W17, *m.UNTOUCHED_W17, *d61.STALE_UNION_W17, *m.REPORTS.values(), 'README.md',
                 'demos/mockups/synthetic/generate.py', 'tools/test_w17_measure.py', 'patterns/test_api_census.py']
        self.assertEqual(d61.scope_w17_of(paths), m.scope_of(paths))
        for p in paths:
            self.assertEqual(d61.scope_w17_of([p]), m.scope_of([p]), p)

    def test_the_stale_union_is_the_reviewed_list(self):
        """7.1's 69, now from the repository; equal to the reviewer-confirmed list where that local copy exists."""
        local = Path.home() / 'ptm-local/w17/stale-union.txt'
        if not local.is_file():
            self.skipTest('no local copy of the reviewed list')
        self.assertEqual(sorted(m.stale_union()), sorted(local.read_text().split()))

    def test_the_branchs_own_diff_passes_both_scopes(self):
        """G on the branch itself (W6's STOP 6 lesson); skipped without a merge base or without W17's tool in the diff."""
        import d61_measure as d61
        base, why = d61.merge_base()
        if base is None:
            self.skipTest(f'no merge base: {why}')
        paths = d61.changed_paths(base)
        if 'tools/w17_measure.py' not in paths:
            self.skipTest('no W17 change against the merge base')
        g = m.scope_of(paths)
        # T41 (ledger #106): a ruled G deviation, two non-judged files W6 also changed, committed with the reruns (commit C):
        # report_closure.DYNAMIC for w17_measure's `code(name)`, and the tool's tests in CI. Nothing else may fall outside G.
        t41 = {'tools/report_closure.py', '.github/workflows/execution-store.yml', 'tools/test_e3d_measure.py'}  # T41, T43
        self.assertLessEqual(set(g['not_allowed']), t41, g)
        self.assertEqual((g['untouched_changed'], g['served_changes_missing']), ([], []), g)
        self.assertEqual(g['failure_total'], len(g['not_allowed']), g)
        self.assertEqual(d61.scope_w17_of(paths), g)


class D61GroupBTests(unittest.TestCase):
    """W17's group B (7.3; T39, ledger #105), in d61_measure on W6's pattern: `ruled_w17` is `ruled_w4` with `scope_w17` and its
    own profile. Here, not in `test_d61_measure.py`, which W17's G does not allow (T26). Nothing here spends a ruled seed."""

    def test_w17s_d61_scope_can_fail_and_holds_no_frozen_report(self):
        import d61_measure as d61
        ok = d61.scope_w17_of(['patterns/trajectory_graph.py', 'patterns/store_negatives.py', 'demos/mockups/store_trajectory.py',
                               'tools/check_report_closure.py', 'tools/test_w17_measure.py', *d61.W17_REPORTS,
                               *(p for p in d61.STALE_UNION_W17 if p not in d61.FROZEN_W17)])
        self.assertEqual(ok['failure_total'], 0, ok)
        self.assertLessEqual(set(d61.FROZEN_W17), set(d61.STALE_UNION_W17))
        bad = d61.scope_w17_of(['patterns/execution_store.py', 'demos/mockups/synthetic/generate.py', 'README.md', *d61.FROZEN_W17])
        self.assertEqual(sorted(bad['untouched_changed']), ['demos/mockups/synthetic/generate.py', 'patterns/execution_store.py'])
        self.assertEqual(bad['not_allowed'], ['README.md', *d61.FROZEN_W17])
        self.assertEqual(len(bad['served_changes_missing']), 3)

    def test_ruled_w17_is_ruled_w4_with_its_scope_and_profile(self):
        import types
        from unittest.mock import patch
        import d61_measure as d61
        seen = {}

        def fake_ruled_w4(args, commands=None, profile='w4-d61-compare-1.0'):
            seen.update(args=args, commands=commands, profile=profile)
            return 0
        args = types.SimpleNamespace(node='node', output='/tmp/w17-d61.json')
        with patch.object(d61, 'ruled_w4', fake_ruled_w4):
            self.assertEqual(d61.ruled_w17(args), 0)
        self.assertIs(seen['args'], args)
        self.assertIs(seen['commands']['scope'], d61.scope_w17)
        self.assertEqual(seen['profile'], 'w17-d61-compare-1.0')
        self.assertEqual({k: v for k, v in seen['commands'].items() if k != 'scope'},
                         {k: v for k, v in d61.COMMANDS.items() if k != 'scope'})

    def test_ruled_w17_and_scope_w17_are_not_run_by_accident(self):
        import contextlib
        import io
        import d61_measure as d61
        for argv in (['ruled_w17'], ['ruled_w17', '--ruled'],
                     ['ruled_w17', '--ruled', '--output', str(d61.ROOT / 'verification/x.json')], ['scope_w17']):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                d61.main(argv)
        self.assertIs(d61.COMMANDS['ruled_w17'], d61.ruled_w17)
        self.assertIs(d61.COMMANDS['scope_w17'], d61.scope_w17)

    def test_the_five_d61_reports_name_ruled_w17_as_a_producer(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('check_report_closure', ROOT / 'tools/check_report_closure.py')
        crc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(crc)
        import d61_measure as d61
        for path in d61.REPORTS.values():
            self.assertIn('tools/d61_measure.py::ruled_w17', crc.PRODUCERS[path]['entries'], path)


class RerunTests(unittest.TestCase):
    def test_w6_s_seven_reruns_parse_with_w6_s_own_argparse(self):
        self.assertEqual(sorted(m.GROUP_X), sorted(f'w6-{k}' for k in ('reference', 'served', 'worlds', 'metamorphic', 'derived',
                                                                        'stress', 'unchanged')))
        for name, (_, _, argv, path) in m.GROUP_X.items():
            args = [a.replace('{node}', 'node') for a in argv[1:]]
            w6.parser().parse_args(args)
            self.assertEqual(path, w6.REPORTS[name.split('-', 1)[1]])

    def test_expected_exit_and_t17_s_volatile_keys(self):
        self.assertEqual(m._expected_exit()['w6-reference'], 1)
        for name in m.GROUP_X:
            keys = {k for k, _ in m.W17_VOLATILE[name]}
            self.assertLessEqual({'/artifacts', '/seconds', '/profile', '/result_sha256'}, keys, name)
        self.assertEqual(m.classify('w6-served', '/seconds')[0], 'volatile')

    def test_the_five_freezes_are_frozen_and_not_rerun(self):
        frozen = set(m._frozen())
        for n in m.FROZEN_W17:
            self.assertIn(f'verification/{n}-report.json', frozen)
            self.assertNotIn(f'verification/{n}-report.json', m.rerun_paths())


class IndependenceTests(unittest.TestCase):
    def test_no_top_level_import_of_the_code_under_test(self):
        tree = ast.parse((ROOT / 'tools/w17_measure.py').read_text())
        under_test = ('patterns', 'store_trajectory', 'store_negatives', 'trajectory_graph', 'store_conditions', 'index_simplify')
        for node in tree.body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                self.assertFalse(name.split('.')[0] in under_test, name)


if __name__ == '__main__':
    unittest.main()
