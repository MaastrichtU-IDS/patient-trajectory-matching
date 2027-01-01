"""W18's rule tool (`tools/w18_measure.py`): the ruled seeds and labels refused in development mode (and the spent blocks and
labels of earlier increments refused in every mode), case k's seed, every ruled pair of 6.1 registered with a trigger, 2.1's judge
on its table, the reading oracle and the record-join oracle on hand fixtures, the truth cohort, the O1 translator against the
engine on a hand view, the crafted pass (deterministic; every hand truth inside its reading; the old page's hand-derived answers
checked through the harness, and the new and planted pages' once the page has its switches), G and its drift test against
d61_measure's inline sets, group B, the rerun table against W17's own argparse and committed reports, and the tool's independence.
Synthetic data only; nothing here runs a ruled seed or label, a timed run or `regenerate`, and nothing reads a path outside the
repository or a temporary directory it makes (sweep 10 (c))."""
import argparse
import ast
import copy
from collections import Counter
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import w17_measure as w17  # noqa: E402
import w18_measure as m  # noqa: E402

COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'
needs_cohort = unittest.skipUnless(COHORT.is_file(), 'the generated cohort is needed (python demos/mockups/synthetic/generate.py)')
NODE = os.environ.get('NODE') or shutil.which('node')


def _has_base():
    r = subprocess.run(['git', 'cat-file', '-e', f'{m.BASE}:demos/mockups/shared/core.js'], cwd=ROOT, capture_output=True)
    return r.returncode == 0


needs_page = unittest.skipUnless(NODE and COHORT.is_file() and _has_base(),
                                 'node, the generated cohort and the base commit (fetch-depth 0) are needed')


class SeedTests(unittest.TestCase):
    def test_the_ruled_block_and_extension(self):
        self.assertEqual((m.RULED_SEEDS[0], m.RULED_SEEDS[-1], len(m.RULED_SEEDS)), (8701, 8730, 30))
        self.assertEqual((m.RULED_EXTENSION[0], m.RULED_EXTENSION[-1]), (8731, 8760))
        self.assertEqual(m.RULED_LABELS, ('w18-rule', 'w18-defects-rule'))
        self.assertEqual(m.DEV_SEEDS, tuple(range(5201, 5211)))

    def test_development_never_names_a_ruled_seed_or_label(self):
        for c in m.cohorts_of(m.DEV_COHORTS):
            self.assertFalse(m.is_ruled_seed(c) or m.is_spent_seed(c), c)
        self.assertEqual(m.check_cohorts(m.cohorts_of('page,5201-5210,crafted')), ['page', *range(5201, 5211), 'crafted'])
        self.assertEqual(m.check_label(m.DEV_LABEL), m.DEV_LABEL)

    def test_a_ruled_seed_or_label_needs_the_ruled_flag(self):
        for bad in ([8701], [8760]):
            with self.assertRaises(SystemExit):
                m.check_cohorts(bad)
        with self.assertRaises(SystemExit):
            m.check_label('w18-rule')
        self.assertEqual(m.check_label('w18-rule', ruled=True), 'w18-rule')
        with self.assertRaises(SystemExit):
            m.check_cohorts([5201], ruled=True)

    def test_earlier_increments_spent_blocks_and_labels_are_refused_in_every_mode(self):
        for seed in (7701, 7760, 7801, 7860, 7901, 7960, 8001, 8060, 8101, 8160, 8501, 8560, 8561, 8620):
            for ruled in (False, True):
                with self.assertRaises(SystemExit, msg=seed):
                    m.check_cohorts([seed], ruled=ruled)
        for label in ('d61-rule', 'w4-rule', 'w5-rule', 'w6-rule', 'w6-defects-rule', 'w17-rule', 'w17-defects-rule',
                      'w17-stress-rule', 'other-rule'):
            for ruled in (False, True):
                with self.assertRaises(SystemExit, msg=label):
                    m.check_label(label, ruled=ruled)
        with self.assertRaises(SystemExit):
            m.check_cohorts([4601])          # neither a W18 development seed nor a ruled one

    def test_case_k_maps_to_its_seed_and_a_development_label_never_names_a_ruled_number(self):
        import random
        self.assertEqual(m.case_rng('w18-rule', 'R3', 31).random(), random.Random('w18-rule-R3-8702-1').random())
        self.assertEqual(m.case_rng('w18-rule', 'R3', 31, extended=True).random(), random.Random('w18-rule-R3-8732-0').random())
        self.assertEqual(m.case_rng('w18-dev', 'R3', 31).random(), random.Random('w18-dev-R3-1-1').random())


class OutputTests(unittest.TestCase):
    def test_only_the_ruled_run_writes_under_verification(self):
        with self.assertRaises(SystemExit):
            m.output_for(argparse.Namespace(output=str(ROOT / 'verification/w18-soundness-report.json'), ruled=False), 'soundness')
        with self.assertRaises(SystemExit):
            m.output_for(argparse.Namespace(output=str(ROOT / 'verification/w18-order-report.json'), ruled=True), 'soundness')
        self.assertEqual(m.output_for(argparse.Namespace(output=None, ruled=True), 'joins'), str(ROOT / m.REPORTS['joins']))
        with self.assertRaises(SystemExit):
            m.output_for(argparse.Namespace(output=None, ruled=False), 'joins')

    def test_eleven_reports_and_their_profiles(self):
        self.assertEqual(len(m.REPORTS), 11)
        for k, path in m.REPORTS.items():
            self.assertEqual(path, f'verification/w18-{k}-report.json')
            self.assertEqual(m.PROFILES[k], f'w18-{k}-1.0')


class PlantTests(unittest.TestCase):
    # Plan 6.1's ruled pairs, written from the plan's table (R1 readings, R2 joins, R3 soundness, R4 order, R5 views).
    PAIRS_61 = {
        'years_naive': {'readings', 'soundness', 'views'}, 'noexpr_120': {'readings', 'soundness', 'views'},
        'clamp_early': {'readings', 'views'}, 'order_certain': {'order', 'soundness'}, 'envelope_unsafe': {'order'},
        'nth_items': {'soundness'}, 'nth_env_items': {'soundness'}, 'window_point': {'soundness', 'views'},
        'link_wrong': {'soundness'}, 'cut_early': {'soundness'}, 'pool_partial': {'soundness'},
        'merge_nearest': {'joins', 'soundness', 'views'}, 'merge_single': {'joins', 'soundness', 'views'}, 'dup_sure': {'soundness'},
        'count_favourable': {'soundness'}, 'run_time_last': {'soundness'}, 'abs_tol_off': {'order'},
        'nth_anchor_sure': {'soundness'},                            # plan row T7
        'coded_marks_lost': {'soundness', 'views'}}                  # plan rows T24, T27

    def test_every_plant_the_page_names_is_registered(self):
        """The page's own plant names (TIME_PLANT.name compared with a literal in core.js and app.js) are PLANTS' names."""
        import re
        named = set()
        for f in ('demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js'):
            named |= set(re.findall(r"TIME_PLANT\.name [!=]== '([a-z_0-9]+)'", (ROOT / f).read_text()))
        if not named:
            self.skipTest('the page has no plants yet')
        self.assertEqual(named, set(m.PLANTS))

    def test_every_ruled_pair_is_registered(self):
        self.assertEqual({p: set(v[2]) for p, v in m.PLANTS.items()}, self.PAIRS_61)

    def test_views_catches_core_plants_only_and_each_has_another_rule(self):
        for p, (where, _, rules, triggers) in m.PLANTS.items():
            self.assertIn(where, ('core', 'app'), p)
            self.assertTrue(triggers, p)                      # lesson 8: no ruled pair without a triggering input
            self.assertLessEqual(set(rules), set(m.RULES), p)
            if where == 'app':
                self.assertNotIn('views', rules, p)
            if 'views' in rules:
                self.assertTrue(set(rules) - {'views'}, p)

    def test_each_crafted_trigger_is_a_hand_case_once_built(self):
        named = {t[1] for v in m.PLANTS.values() for t in v[3] if t[0] == 'crafted'}
        self.assertLessEqual(set(m.CRAFTED) - set(m.COVERAGE_CASES), named)
        self.assertFalse(set(m.COVERAGE_CASES) & named)          # a coverage case has no plant (K7b, T9)
        # every named trigger is built (K4 withdrawn, T29: dup_sure rests on its unit tests)
        self.assertEqual(named - set(m.CRAFTED) - set(m.CRAFTED_COPIES), set())
        for (plant, rule), (path, export, want) in m.UNIT_PAIRS.items():
            self.assertIn(rule, m.PLANTS[plant][2])
            self.assertTrue((ROOT / path).exists(), path)
            self.assertIn(plant, (ROOT / path).read_text(), path)      # the test file exercises the plant by name
            self.assertTrue(want)

    def test_a_unit_pair_is_caught_only_when_its_named_checks_flip(self):
        """T29, team-lead: a missing export, a missing check or a check that does not flip reads "not caught"."""
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            good, bad, none = (Path(tmp) / n for n in ('good.cjs', 'bad.cjs', 'none.cjs'))
            good.write_text("module.exports.c = () => ({a: {clean: true, planted: false}, b: {clean: 'possible', planted: 'exact'}});")
            bad.write_text("module.exports.c = () => ({a: {clean: true, planted: true}});")
            none.write_text("module.exports = {};")
            want = {'a': {'clean': True, 'planted': False}, 'b': {'clean': 'possible', 'planted': 'exact'}}
            with mock.patch.object(m, 'ROOT', Path(tmp)):
                self.assertTrue(m.unit_pair(NODE, 'good.cjs', 'c', want)['caught'])
                got = m.unit_pair(NODE, 'bad.cjs', 'c', want)
                self.assertFalse(got['caught'])
                self.assertEqual({k: v['flips'] for k, v in got['checks'].items()}, {'a': False, 'b': False})
                got = m.unit_pair(NODE, 'none.cjs', 'c', want)
                self.assertFalse(got['caught'])
                self.assertIn('no export', got['error'])

    def test_a_plant_runs_only_under_a_rule_that_must_catch_it(self):
        with self.assertRaises(SystemExit):
            m.check_plant(argparse.Namespace(plant='nth_items', any_rule=False), 'order')
        self.assertEqual(m.check_plant(argparse.Namespace(plant='nth_items', any_rule=True), 'order'), 'nth_items')
        self.assertIsNone(m.check_plant(argparse.Namespace(plant=None), 'order'))
        with self.assertRaises(SystemExit):
            m.check_plant(argparse.Namespace(plant='no_such', any_rule=True), 'order')


class JudgeTests(unittest.TestCase):
    """2.1's table."""
    E, P, N = {'status': 'exact'}, {'status': 'possible'}, {'status': 'none'}
    RE, RP = {'status': 'relaxed', 'certainty': 'exact', 'cost': 0.5}, {'status': 'relaxed', 'certainty': 'possible', 'cost': 0.5}

    def j(self, page, truth):
        return m.judge(m.claims(page), m.claims(truth))

    def test_claims(self):
        from fractions import Fraction as F
        self.assertEqual(m.claims(self.E), (F(0), F(0), None))
        self.assertEqual(m.claims(self.P), (F(0), None, F(0)))
        self.assertEqual(m.claims(self.RE), (F(1, 2), F(1, 2), None))
        self.assertEqual(m.claims(self.RP), (F(1, 2), None, F(1, 2)))
        self.assertEqual(m.claims(self.N), (m.INF, None, None))
        for s in ('unresolved', 'excluded', 'not_comparable'):
            self.assertIsNone(m.claims({'status': s}))

    def test_the_table(self):
        self.assertEqual(self.j(self.E, self.N), 'contradicted')          # exact: the truth has no match at 0
        self.assertEqual(self.j(self.E, self.RE), 'contradicted')
        self.assertEqual(self.j(self.E, self.E), 'confirmed')
        self.assertEqual(self.j(self.P, self.N), 'confirmed')             # possible claims nothing
        self.assertEqual(self.j(self.N, self.E), 'contradicted')          # none: the truth matches
        self.assertEqual(self.j(self.N, self.RE), 'contradicted')
        self.assertEqual(self.j(self.N, self.N), 'confirmed')
        self.assertEqual(self.j(self.RE, self.E), 'contradicted')         # relaxed: the truth matches below c
        self.assertEqual(self.j(self.RE, self.N), 'contradicted')         # relaxed exact: no match at c
        self.assertEqual(self.j(self.RP, self.N), 'confirmed')            # relaxed possible claims no match below c only
        self.assertEqual(self.j(self.RP, self.E), 'contradicted')
        self.assertEqual(self.j(self.RE, self.RE), 'confirmed')

    def test_undetermined(self):
        self.assertEqual(self.j(self.E, self.P), 'undetermined')          # the truth is only possible (same day)
        self.assertEqual(self.j(self.N, self.P), 'undetermined')
        self.assertEqual(self.j(self.RP, self.P), 'undetermined')

    def test_newly_contradicted_is_a_differential(self):
        c = m.claims
        self.assertEqual(m.newly_contradicted(c(self.P), c(self.N), c(self.E)), {'L'})
        self.assertEqual(m.newly_contradicted(c(self.N), c(self.N), c(self.E)), set())     # residual: the old answer claimed it
        self.assertEqual(m.newly_contradicted(c(self.RE), c(self.E), c(self.N)), {'M'})
        self.assertEqual(m.newly_contradicted(c(self.E), c(self.E), c(self.N)), set())
        self.assertEqual(m.newly_contradicted(c(self.RP), c(self.N), c(self.RE)), {'L'})   # claims more than the old one

    def test_weaker(self):
        c = m.claims
        self.assertTrue(m.weaker(c(self.E), c(self.P)))
        self.assertTrue(m.weaker(c(self.N), c(self.RP)))
        self.assertFalse(m.weaker(c(self.P), c(self.E)))
        self.assertTrue(m.weaker(c(self.E), None))


def _patient(records, birth='2019-01-01', last='2024-12-31'):
    return {'patient_id': 'X1', 'birth_date': birth, 'follow_up': {'last_contact': last}, 'records': records,
            'truth': {'events': []}, 'quality': []}


def _letter(rid, day_iso, phrase, words, expression, concept='ataxia', assertion='present', tid=None):
    lead = phrase[0].upper() + phrase[1:]
    text = f'Clinic letter. {lead}' + (f' {words}' if words else '') + '.'
    s = len('Clinic letter. ')
    return {'record_id': rid, 'source': 'letters', 'kind': 'note', 'text': text,
            'occurred': {'earliest': f'{day_iso}T00:00', 'latest': f'{day_iso}T23:59', 'precision': 'day', 'as_written': day_iso},
            'recorded_at': f'{day_iso}T12:00', 'mentions': [{'span': [s, s + len(phrase)], 'text': phrase, 'concept': concept,
                                                             'assertion': assertion, 'experiencer': 'patient',
                                                             'truth_event_id': tid, 'time_expression': expression}]}


def _coded(rid, day_iso, code, kind='condition', system='HPO', precision='day', latest=None, tid=None):
    return {'record_id': rid, 'source': 'ehr', 'kind': kind, 'coding': {'system': system, 'code': code},
            'occurred': {'earliest': f'{day_iso}T00:00', 'latest': f'{latest or day_iso}T23:59', 'precision': precision,
                         'as_written': day_iso},
            'recorded_at': f'{day_iso}T12:00', 'status': 'active', 'truth_event_id': tid}


class ReadingOracleTests(unittest.TestCase):
    """The reading oracle (E0 clamped to D30) and R1 (a)-(d) on hand patients."""

    def test_bare_years_are_the_whole_year_of_age_and_no_expression_is_d30(self):
        p = _patient([_letter('L1', '2023-06-01', 'ataxia', 'began at around 3 years', 'at around 3 years'),
                      _letter('L2', '2023-06-01', 'ataxia', None, None)])
        (key, note, mention), (_, note2, mention2) = m.read_mentions(p)
        e0, rule = m.e0_reading(p, note, mention)
        self.assertEqual(rule, 'age_years')
        self.assertAlmostEqual(e0[0], 365 * 3 + 1, delta=1.01)     # 2022-01-01 from 2019-01-01 (1,096 days: one leap day)
        self.assertAlmostEqual(e0[1] - e0[0], 364 + m.LAST_MINUTE, delta=1.01)
        self.assertEqual(m.e0_reading(p, note2, mention2), (None, 'no_expression'))
        d30 = m.d30_range(p, note2)
        self.assertEqual(d30[0], 0.0)
        self.assertAlmostEqual(d30[1], m.days(p, '2023-06-01T23:59'))

    def test_r1_catches_each_part(self):
        p = _patient([_letter('L1', '2023-06-01', 'ataxia', 'began at around 3 years', 'at around 3 years', tid='T1'),
                      _letter('L2', '2023-06-01', 'ataxia', None, None)])
        p['truth']['events'] = [{'event_id': 'T1', 'day': 1096 + 200}]
        (k1, n1, m1), (k2, n2, m2) = m.read_mentions(p)
        e0 = m.e0_reading(p, n1, m1)[0]
        d30 = m.d30_range(p, n2)
        good = {'items': [{'id': 'a', 'recs': [], 'mentions': [k1], 'e': e0[0], 'l': e0[1]},
                          {'id': 'b', 'recs': [], 'mentions': [k2], 'e': d30[0], 'l': d30[1]}]}
        fails, _, tally = m.reading_failures(p, good)
        self.assertEqual(dict(fails), {})
        self.assertEqual((tally['(a) judged'], tally['(b) judged'], tally['(d) judged']), (1, 1, 1))
        naive = copy.deepcopy(good)                                  # years_naive: 3 x 365.25 +/- 45
        naive['items'][0].update(e=1051, l=1141)
        self.assertEqual(set(m.reading_failures(p, naive)[0]), {'(a) true day outside', '(b) E0 not contained'})
        n120 = copy.deepcopy(good)                                   # noexpr_120: 120 days before the letter
        n120['items'][1].update(e=d30[1] - 120 - m.LAST_MINUTE, l=d30[1])
        self.assertEqual(set(m.reading_failures(p, n120)[0]), {'(d) not D30'})
        wide = copy.deepcopy(good)                                   # past the letter: outside D30
        wide['items'][1].update(l=d30[1] + 5)
        self.assertIn('(c) outside D30', m.reading_failures(p, wide)[0])
        lost = {'items': good['items'][:1]}
        self.assertEqual(m.reading_failures(p, lost)[0]['no own item'], 1)


class ProvisionalDayTests(unittest.TestCase):
    """Plan rows T4 (R1 (a)) and T12 (the truth cohort): a hedged mention of a provisional diagnosis, written before the
    confirmation, is judged against the provisional day, and a diagnosis evidenced only so is placed there."""
    CONCEPTS = {'concepts': {'dravet': {'kind': 'diagnosis', 'parents': [], 'codings': [{'system': 'OMIM', 'code': '607208'}]}}}

    def patient(self, letter_iso):
        p = _patient([_letter('L1', letter_iso, 'possible Dravet syndrome', None, None, concept='dravet', assertion='possible',
                              tid='T1')])
        p['truth']['events'] = [{'event_id': 'T1', 'concept': 'dravet', 'kind': 'diagnosis', 'day': 760, 'provisional_day': 466}]
        return p

    def test_r1_judges_the_provisional_day_before_the_confirmation_only(self):
        early, late = self.patient('2020-06-01'), self.patient('2021-06-01')       # days 517 and 882 from 2019-01-01
        for p, want in ((early, 466), (late, 760)):
            (_, note, mention), = m.read_mentions(p)
            self.assertEqual(m.judged_day(p['truth']['events'][0], mention, note, p), want)
        (_, note, mention), = m.read_mentions(early)
        self.assertEqual(m.judged_day(early['truth']['events'][0], dict(mention, assertion='present'), note, early), 760)

    def test_the_truth_cohort_places_a_hedged_only_diagnosis_on_its_provisional_day(self):
        c = m.Concepts(self.CONCEPTS)
        tp, counts = m.truth_patient(self.patient('2020-06-01'), c, 'possible')
        (r,) = [r for r in tp['records'] if r.get('truth_event_id') == 'T1']
        self.assertEqual(m.days(tp, r['occurred']['earliest']), 466)
        self.assertEqual(counts['provisional day (T12)'], 1)
        tp, _ = m.truth_patient(self.patient('2021-06-01'), c, 'possible')
        (r,) = [r for r in tp['records'] if r.get('truth_event_id') == 'T1']
        self.assertEqual(m.days(tp, r['occurred']['earliest']), 760)
        tp, _ = m.truth_patient(self.patient('2020-06-01'), c, 'present')          # not evidenced under "stated"
        self.assertFalse([r for r in tp['records'] if r.get('truth_event_id') == 'T1'])


class NoAnchorTests(unittest.TestCase):
    """Plan rows T7 and T16."""

    def test_the_anchor_check_counts_evidenced_true_events(self):
        c = m.Concepts(CONCEPTS)
        p = _patient([_coded('R1', '2020-01-10', HPO['ataxia'], tid='T1')])
        p['truth']['events'] = [{'event_id': 'T1', 'concept': 'ataxia', 'kind': 'phenotype', 'day': 374}]
        tp, _ = m.truth_patient(p, c, 'off')
        w = lambda which, n: {'def': {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': which, 'n': n, 'offset': 0,
                                                          'unit': 'day'}, 'end': {'kind': 'span', 'amount': 1, 'unit': 'year'}}}}
        self.assertFalse(m.anchor_missing(tp, w('first', 1), c))
        self.assertTrue(m.anchor_missing(tp, w('nth', 2), c))
        self.assertFalse(m.anchor_missing(tp, {'def': {'window': None}}, c))

    def test_only_a_claimed_match_is_judged(self):
        cl = m.claims
        self.assertEqual(m.judge_no_anchor(None, cl({'status': 'exact'})), ('contradicted', True))
        self.assertEqual(m.judge_no_anchor(cl({'status': 'exact'}), cl({'status': 'exact'})), ('contradicted', False))
        self.assertEqual(m.judge_no_anchor(None, cl({'status': 'relaxed', 'certainty': 'exact', 'cost': 0.5})),
                         ('contradicted', True))                                    # T16
        for s in ('possible', 'none'):
            self.assertIsNone(m.judge_no_anchor(None, cl({'status': s}))[0])
        self.assertEqual(m.truth_claims({'status': 'excluded', 'w18_no_anchor': True}), 'no anchor')
        self.assertEqual(m.truth_claims({'status': 'excluded'}), 'excluded')


HPO = {'ataxia': 'HP:0001251', 'hypotonia': 'HP:0001252', 'seizure': 'HP:0001250', 'febrile_seizure': 'HP:0002373'}
CONCEPTS = {'concepts': {
    'seizure': {'kind': 'phenotype', 'parents': [], 'codings': [{'system': 'HPO', 'code': HPO['seizure']}]},
    'febrile_seizure': {'kind': 'phenotype', 'parents': ['seizure'], 'codings': [{'system': 'HPO', 'code': HPO['febrile_seizure']}]},
    'ataxia': {'kind': 'phenotype', 'parents': [], 'codings': [{'system': 'HPO', 'code': HPO['ataxia']}]},
    'hypotonia': {'kind': 'phenotype', 'parents': [], 'codings': [{'system': 'HPO', 'code': HPO['hypotonia']}]}}}


class JoinOracleTests(unittest.TestCase):
    """2.4's record joins and marks, from the plan's text, on hand patients."""

    def setUp(self):
        self.c = m.Concepts(CONCEPTS)

    def test_a_record_meeting_two_happenings_stays_apart_and_is_marked_with_each(self):
        p = _patient([_coded('R1', '2020-01-10', HPO['seizure']), _coded('R2', '2020-01-20', HPO['seizure']),
                      _coded('R3', '2020-01-01', HPO['febrile_seizure'], precision='month', latest='2020-01-31'),
                      _coded('R4', '2020-01-10', HPO['febrile_seizure'])])
        groups, refused, _ = m.record_joins(p, self.c)
        self.assertEqual(refused, {'R3': ['R1', 'R2']})
        self.assertIn(frozenset({'R1', 'R4'}), groups)              # exactly one happening meets R4: it joins
        self.assertIn(frozenset({'R3'}), groups)

    def test_a_diary_entry_meeting_two_seizures_is_no_item(self):
        diary = {'record_id': 'D1', 'source': 'diary', 'kind': 'diary_entry', 'occurred': {
            'earliest': '2020-01-01T00:00', 'latest': '2020-01-31T23:59', 'precision': 'approximate'}}
        p = _patient([_coded('R1', '2020-01-10', HPO['seizure']), _coded('R2', '2020-01-20', HPO['seizure']), diary])
        self.assertEqual(m.record_joins(p, self.c)[2], {'D1'})

    def test_r2_catches_a_joined_mention_a_refused_join_and_wrong_marks(self):
        p = _patient([_coded('R1', '2020-01-10', HPO['seizure']), _coded('R2', '2020-01-20', HPO['seizure']),
                      _coded('R3', '2020-01-01', HPO['febrile_seizure'], precision='month', latest='2020-01-31'),
                      _letter('L1', '2020-02-01', 'ataxia', None, None), _coded('R5', '2020-01-15', HPO['ataxia'])])
        d = lambda s: m.days(p, s)
        items = [{'id': 'i1', 'concept': 'seizure', 'recs': ['R1'], 'mentions': [], 'e': d('2020-01-10T00:00'),
                  'l': d('2020-01-10T23:59'), 'env': None, 'med': None},
                 {'id': 'i2', 'concept': 'seizure', 'recs': ['R2'], 'mentions': [], 'e': d('2020-01-20T00:00'),
                  'l': d('2020-01-20T23:59'), 'env': None, 'med': None},
                 {'id': 'i3', 'concept': 'febrile_seizure', 'recs': ['R3'], 'mentions': [], 'e': d('2020-01-01T00:00'),
                  'l': d('2020-01-31T23:59'), 'env': None, 'med': None},
                 {'id': 'i4', 'concept': 'ataxia', 'recs': [], 'mentions': ['L1#m0'], 'e': 0.0, 'l': d('2020-02-01T23:59'),
                  'env': None, 'med': None},
                 {'id': 'i5', 'concept': 'ataxia', 'recs': ['R5'], 'mentions': [], 'e': d('2020-01-15T00:00'),
                  'l': d('2020-01-15T23:59'), 'env': None, 'med': None}]
        want = {'i3': ['i1', 'i2'], 'i1': ['i3'], 'i2': ['i3'], 'i4': ['i5'], 'i5': ['i4']}
        view = {'items': items, 'marks': want, 'lastContact': d('2024-12-31T00:00')}
        self.assertEqual(dict(m.join_failures(p, view, self.c)[0]), {})
        merged = copy.deepcopy(view)                                 # merge_nearest / merge_single: the mention joins R5
        merged['items'][4]['mentions'] = ['L1#m0']
        self.assertIn('(a) mention joined', m.join_failures(p, merged, self.c)[0])
        nearest = copy.deepcopy(view)                                # R3 joined to one of the two it met
        nearest['items'][0]['recs'] = ['R1', 'R3']
        del nearest['items'][2]
        self.assertIn('(b) record joined with two or more meeting', m.join_failures(p, nearest, self.c)[0])
        unmarked = copy.deepcopy(view)
        unmarked['marks'] = {'i3': ['i1', 'i2'], 'i1': ['i3'], 'i2': ['i3']}
        self.assertEqual(m.join_failures(p, unmarked, self.c)[0]['(c) pair not marked'], 1)
        extra = copy.deepcopy(view)
        extra['marks'] = {**want, 'i1': ['i2', 'i3'], 'i2': ['i1', 'i3']}
        self.assertEqual(m.join_failures(p, extra, self.c)[0]['(c) pair marked outside 2.4'], 1)


@needs_cohort
class TruthCohortTests(unittest.TestCase):
    """The truth cohort (plan 6) on the page cohort."""

    @classmethod
    def setUpClass(cls):
        cls.cohort = json.loads(COHORT.read_text())
        cls.concepts = m.Concepts(cls.cohort)

    def test_settings_nest_and_each_evidenced_event_is_one_record_on_its_day(self):
        sizes = {}
        for setting in m.SETTINGS:
            tc, counts = m.truth_cohort(self.cohort, setting)
            sizes[setting] = sum(1 for p in tc['patients'] for r in p['records'] if r.get('truth_event_id'))
            for p, q in zip(self.cohort['patients'], tc['patients']):
                self.assertEqual((p['patient_id'], p['birth_date'], p['follow_up']), (q['patient_id'], q['birth_date'], q['follow_up']))
                days = {e['event_id']: e['day'] for e in p['truth']['events']}
                for r in q['records']:
                    if r['kind'] == 'condition' and r.get('truth_event_id'):
                        self.assertEqual(m.days(q, r['occurred']['earliest']), days[r['truth_event_id']])
        self.assertLessEqual(sizes['off'], sizes['present'])
        self.assertLessEqual(sizes['present'], sizes['possible'])
        self.assertLess(sizes['off'], sizes['present'])

    def test_coverage_floor_and_negations_are_the_real_cohort_s(self):
        si = m.code('patterns.synthetic_ingest')
        tc, _ = m.truth_cohort(self.cohort, 'present')
        codes = si._codes(self.cohort)
        for p, q in list(zip(self.cohort['patients'], tc['patients']))[:12]:
            self.assertEqual(si.earliest(p), si.earliest(q))
            a, _ = si.convert_patient(p, codes)
            b, _ = si.convert_patient(q, codes)
            self.assertEqual(a['coverage'], [c for c in b['coverage'] if c['source'] != m.TRUTH_SOURCE], p['patient_id'])
            neg = lambda x: sorted((r['record_id'], mm['concept']) for r in x['records'] for mm in r.get('mentions') or ()
                                   if mm['assertion'] == 'absent')
            self.assertEqual(neg(p), neg(q))
            self.assertFalse(any(mm['assertion'] != 'absent' for r in q['records'] for mm in r.get('mentions') or ()))
            self.assertEqual(sum(1 for r in p['records'] if r['kind'] in m.MEASURED),
                             sum(1 for r in q['records'] if r['kind'] in m.MEASURED))
            mentions = [e for e in b['events'] if e['kind'] == 'mention']
            self.assertEqual(mentions, [])


class O1TranslatorTests(unittest.TestCase):
    """O1's translator (2's text, not the page's `candidates`) and the engine on a hand view."""

    def setUp(self):
        self.c = m.Concepts(CONCEPTS)

    def view(self, items):
        base = {'kind': 'phenotype', 'recs': ['r'], 'mentions': [], 'possibleOnly': False, 'med': None, 'env': None}
        return {'patient_id': 'X1', 'items': [{**base, **i} for i in items], 'lastContact': 2000.0}

    def test_first_over_uncertain_items_is_possible_and_certain_items_exact(self):
        tg = m.code('patterns.trajectory_graph')
        d = {'setting': 'present', 'def': {'scope': 'any', 'nodes': [{'id': 'A', 'concept': 'seizure', 'occ': 'first'},
                                                                      {'id': 'B', 'concept': 'ataxia', 'occ': 'any'}],
                                           'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 0, 'max': 10, 'unit': 'day'}]}}
        win = {'start': 0.0, 'end': 2000.0}
        wide = self.view([{'id': 'a', 'concept': 'seizure', 'recs': [], 'mentions': ['L#m0'], 'e': 0.0, 'l': 500.0 + m.LAST_MINUTE},
                          {'id': 'b', 'concept': 'febrile_seizure', 'e': 495.0, 'l': 495.0 + m.LAST_MINUTE},
                          {'id': 'c', 'concept': 'ataxia', 'e': 500.0, 'l': 500.0 + m.LAST_MINUTE}])
        q, pt = m.o1_request(wide, d, win, self.c)
        self.assertEqual([s['occurrence'] for s in q['steps']], ['first', 'any'])
        self.assertEqual(sorted(e['id'] for e in pt['events']), ['a~step:A', 'b~step:A', 'c~step:B'])
        self.assertEqual(tg.match(q, pt)['status'], 'possible')
        sure = self.view([{'id': 'b', 'concept': 'febrile_seizure', 'e': 495.0, 'l': 495.0 + m.LAST_MINUTE},
                          {'id': 'c', 'concept': 'ataxia', 'e': 500.0, 'l': 500.0 + m.LAST_MINUTE}])
        self.assertEqual(tg.match(*m.o1_request(sure, d, win, self.c))['status'], 'exact')
        off = dict(d, setting='off')                                 # coded only: the mention's item is left out
        self.assertEqual(sorted(e['id'] for e in m.o1_request(wide, off, win, self.c)[1]['events']), ['b~step:A', 'c~step:B'])

    def test_a_page_stronger_than_the_engine(self):
        self.assertIsNotNone(m.o1_stronger({'status': 'exact'}, {'status': 'possible'}))
        self.assertIsNotNone(m.o1_stronger({'status': 'none'}, {'status': 'possible'}))
        self.assertIsNone(m.o1_stronger({'status': 'possible'}, {'status': 'exact'}))
        self.assertIsNone(m.o1_stronger({'status': 'exact'}, {'status': 'unresolved'}))

    def test_nth_and_counts_are_not_asked(self):
        nth = {'def': {'nodes': [{'id': 'A', 'concept': 'seizure', 'occ': 'nth', 'n': 2}], 'edges': []}}
        self.assertTrue(m.o1_eligible(nth))
        self.assertFalse(m.o1_translatable(nth)[0])


@needs_cohort
class CraftTests(unittest.TestCase):
    """The crafted pass (6.2)."""

    @classmethod
    def setUpClass(cls):
        cls.page = json.loads(COHORT.read_text())
        cls.cohort, cls.manifest = m.crafted_cohort(cls.page)

    def test_deterministic_and_added_beside_the_page_cohort(self):
        again = m.crafted_cohort(copy.deepcopy(self.page))
        self.assertEqual(json.dumps(again, sort_keys=True), json.dumps((self.cohort, self.manifest), sort_keys=True))
        self.assertEqual(len(self.cohort['patients']), len(self.page['patients']) + len(m.CRAFTED) + len(m.CRAFTED_COPIES))
        self.assertEqual(set(self.manifest['cases']), set(m.CRAFTED) | set(m.CRAFTED_COPIES))
        ids = [r['record_id'] for p in self.cohort['patients'] for r in p['records']]
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_hand_truth_lies_inside_its_readings_and_before_last_contact(self):
        pats = {p['patient_id']: p for p in self.cohort['patients']}
        for name, case in self.manifest['cases'].items():
            p = pats[case['patient']]
            truth = {e['event_id']: e['day'] for e in case['truth']}
            lc = m.days(p, p['follow_up']['last_contact'])
            self.assertTrue(all(0 <= d < lc for d in truth.values()), name)
            prev = m.previous_letters(p)
            for key, note, mention in m.read_mentions(p):
                if mention.get('truth_event_id') not in truth:
                    continue
                day = truth[mention['truth_event_id']]
                d30 = m.d30_range(p, note)
                self.assertTrue(m.contains(d30, (day, day + m.LAST_MINUTE)), (name, key))
                e0, why = m.e0_reading(p, note, mention, prev.get(note['record_id']))
                if mention.get('time_expression'):
                    self.assertIsNotNone(e0, (name, key, why))
                    self.assertTrue(m.contains(e0, (day, day + m.LAST_MINUTE)), (name, key, e0, day))
                else:
                    self.assertEqual(why, 'no_expression', (name, key))

    def test_the_ruled_pair_column_agrees_with_the_cases(self):
        """RULED_PAIRS: each named rule is one the plant must catch, its case is a trigger, and the case's definition says it is
        caught by that rule (K10: R3; K6: R5; K7: R4)."""
        for plant, pairs in m.RULED_PAIRS.items():
            for rule, (kind, case) in pairs.items():
                self.assertIn(rule, m.PLANTS[plant][2], (plant, rule))
                self.assertIn((kind, case), m.PLANTS[plant][3], (plant, case))
                if kind == 'unit':
                    self.assertIn((plant, rule), m.UNIT_PAIRS)
                    continue
                defs = self.manifest['cases'][case]['definitions']
                self.assertTrue(any(plant in d['planted'] and rule in d.get('rules', ('soundness',)) for d in defs),
                                (plant, rule, case))

    def test_each_case_names_its_plant_and_a_false_claim_the_old_page_does_not_make(self):
        for name, case in self.manifest['cases'].items():
            for d in case['definitions']:
                truth = {'status': d['truth'], 'certainty': 'exact', 'cost': 0.5}
                old = m.claims({'status': d['old'], 'certainty': 'exact', 'cost': 0.5})
                new = m.claims({'status': d['new']})
                for plant, got in d['planted'].items():
                    self.assertIn(('crafted', name), m.PLANTS[plant][3], (name, plant))
                    planted = m.claims({'status': got})
                    if 'soundness' not in d.get('rules', ('soundness',)):     # K6 (R5), K7 (R4): no truth-contradicted claim
                        self.assertLessEqual(set(d['rules']), set(m.PLANTS[plant][2]), (name, plant))
                        continue
                    if d['truth'] == 'no anchor':             # T7/T16
                        self.assertEqual(m.judge_no_anchor(old, planted), ('contradicted', True), (name, plant))
                        self.assertIsNone(m.judge_no_anchor(old, new)[0], name)
                        continue
                    self.assertTrue(m.newly_contradicted(old, planted, m.claims(truth)), (name, plant))
                    self.assertNotEqual(m.judge(new, m.claims(truth)), 'contradicted', name)

    def answers(self, page, plant=None):
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            path = Path(tmp) / 'crafted.json'
            path.write_text(json.dumps(self.cohort))
            defs = [{k: d[k] for k in ('name', 'setting', 'def')} for d in m.crafted_definitions(self.manifest)]
            pats = sorted({d['patient'] for d in m.crafted_definitions(self.manifest)})
            return m.harness(NODE, page, path, 'answers', tmp, defs=defs, plant=plant, patients=pats, timeout=600)

    @needs_page
    def test_the_old_page_answers_as_derived(self):
        got = self.answers('old')
        for d in m.crafted_definitions(self.manifest):
            case = next(c for c in self.manifest['cases'].values() if c['patient'] == d['patient'])
            want = next(x for x in case['definitions'] if x['name'] == d['name'])['old']
            self.assertIsNotNone(want, f"{d['name']}: the old answer is still to be read from 905ef31")
            self.assertEqual(got[d['name']]['rows'][d['patient']]['status'], want, d['name'])

    def test_the_reading_cases_readings_are_sound_by_the_oracle(self):
        """K1, K2, K11 (R1): the hand truth day lies in the new reading and outside the planted one or the old one (the plant's
        false claim); the new reading lies in D30's and holds E0's; a mention with no expression reads D30's exactly."""
        cases = {n: c for n, c in self.manifest['cases'].items() if c['readings']}
        self.assertEqual(sorted(cases), ['K1', 'K11', 'K2'])
        pats = {p['patient_id']: p for p in self.cohort['patients']}
        for name, case in cases.items():
            p = pats[case['patient']]
            for r in case['readings']:
                rid, i = r['mention'].split('#m')
                note = next(x for x in p['records'] if x['record_id'] == rid)
                mention = note['mentions'][int(i)]
                day = (r['truth_day'], r['truth_day'] + m.LAST_MINUTE)
                self.assertTrue(m.contains(r['new'], day), name)
                self.assertTrue(m.contains(m.d30_range(p, note), r['new']), name)
                e0, why = m.e0_reading(p, note, mention)
                if mention.get('time_expression'):
                    self.assertTrue(m.contains(r['new'], e0), (name, e0, why))
                else:
                    self.assertEqual(why, 'no_expression', name)
                    self.assertEqual(list(m.d30_range(p, note)), r['new'], name)
                for plant, got in r['planted'].items():
                    self.assertIn(('crafted', name), m.PLANTS[plant][3], (name, plant))
                    self.assertFalse(m.contains(got, r['new']), (name, plant))
                    self.assertTrue(name == 'K11' or not m.contains(got, day), (name, plant))

    @needs_page
    def test_the_old_page_reads_the_reading_cases_as_derived(self):
        pats = sorted(c['patient'] for c in self.manifest['cases'].values() if c['readings'])
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            path = Path(tmp) / 'crafted.json'
            path.write_text(json.dumps(self.cohort))
            views = m.harness(NODE, 'old', path, 'views', tmp, patients=pats, timeout=600)
        for name, case in self.manifest['cases'].items():
            for r in case['readings']:
                it = next(x for x in views[case['patient']]['items'] if r['mention'] in x['mentions'])
                self.assertEqual(it['recs'], [], name)
                self.assertAlmostEqual(it['e'], r['old'][0], places=3, msg=name)
                self.assertAlmostEqual(it['l'], r['old'][1], places=3, msg=name)

    @needs_page
    def test_the_truth_store_answers_the_hand_truths(self):
        """The truth oracle against each case's hand truth (lesson 4): the truth cohort's store, asked with the old page's
        translation, under each case's setting."""
        defs = m.crafted_definitions(self.manifest)
        want = {d['name']: d['truth'] for c in self.manifest['cases'].values() for d in c['definitions']}
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            for setting in sorted({d['setting'] for d in defs}):
                ts = m.TruthStore('crafted', self.cohort, setting, tmp, NODE)
                try:
                    got = ts.answers([{k: d[k] for k in ('name', 'setting', 'def')} for d in defs if d['setting'] == setting])
                finally:
                    ts.close()
                for d in defs:
                    if d['setting'] == setting:
                        self.assertEqual(m.truth_claims(got[d['name']][d['patient']]) == 'no anchor' and 'no anchor'
                                         or got[d['name']][d['patient']]['status'], want[d['name']], d['name'])

    @needs_page
    def test_the_new_and_planted_pages_answer_as_derived(self):
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            if not m.page_is_w18(NODE, tmp):
                self.skipTest('the page has no W18 switches yet')
        got, wrong, planted = self.answers('new'), [], {}
        for d in m.crafted_definitions(self.manifest):
            case = next(c for c in self.manifest['cases'].values() if c['patient'] == d['patient'])
            spec = next(x for x in case['definitions'] if x['name'] == d['name'])
            status = got[d['name']]['rows'][d['patient']]['status']
            if status != spec['new']:
                wrong.append((d['name'], 'new', status, spec['new']))
            for plant, want in spec['planted'].items():
                if plant not in planted:
                    planted[plant] = self.answers('new', plant)
                status = planted[plant][d['name']]['rows'][d['patient']]['status']
                if status != want:
                    wrong.append((d['name'], plant, status, want))
        self.assertEqual(wrong, [])


class ScopeTests(unittest.TestCase):
    def test_the_scope_rule_can_fail(self):
        ok = m.scope_of([*m.SERVED_CHANGES_W18, 'tools/test_w18_measure.py', 'demos/mockups/test_page_time.cjs',
                         'demos/mockups/test_negatives_page.cjs', 'verification/w18-soundness-report.json'])
        self.assertEqual(ok['failure_total'], 0, ok)
        bad = m.scope_of(['patterns/trajectory_graph.py', 'demos/mockups/trajectory/store_request.js', 'tools/w17_measure.py',
                          'demos/mockups/synthetic/generate.py', 'schemas/served-request.schema.json', 'README.md',
                          'tools/test_d61_measure.py', 'demos/mockups/synthetic/test_x.py'])
        self.assertEqual(sorted(bad['untouched_changed']), sorted([
            'patterns/trajectory_graph.py', 'demos/mockups/trajectory/store_request.js', 'tools/w17_measure.py',
            'demos/mockups/synthetic/generate.py', 'schemas/served-request.schema.json', 'demos/mockups/synthetic/test_x.py']))
        self.assertEqual(bad['not_allowed'], ['README.md', 'tools/test_d61_measure.py'])
        self.assertEqual(len(bad['served_changes_missing']), 2)

    def test_a_frozen_report_is_not_allowed_to_change(self):
        got = m.scope_of(['verification/w17-speed-report.json', 'verification/w17-census-report.json', *m.SERVED_CHANGES_W18])
        self.assertEqual(got['not_allowed'], ['verification/w17-speed-report.json'])

    def test_the_stale_union_is_67_by_structure(self):
        """7.1, derived in code (never read from a local file): W17's 69 less the 13 engine-only, plus W17's 11; the four frozen
        are W17's own."""
        import d61_measure as d61
        su = m.stale_union()
        self.assertEqual(len(su), 67)
        self.assertEqual(len(d61.STALE_UNION_W17), 69)
        engine_only = {f'verification/{n}-report.json' for n in m.ENGINE_ONLY}
        self.assertEqual(len(engine_only), 13)
        self.assertLessEqual(engine_only, set(d61.STALE_UNION_W17))
        self.assertLessEqual(set(w17.REPORTS.values()), set(su))
        self.assertFalse(engine_only & set(su))
        self.assertEqual(len(m.rerun_paths()), 63 + 11)

    def test_d61s_inline_w18_scope_equals_this_tools(self):
        """The drift test (plan 4.3, V12): `d61_measure.scope_w18` holds W18's sets inline, so that `ruled_w18`'s closure stays in
        d61_measure; they must be this tool's, and the two rules must agree on every path either names."""
        import d61_measure as d61
        self.assertEqual(d61.ALLOWED_W18, m.ALLOWED_W18)
        self.assertEqual(d61.UNTOUCHED_W18, m.UNTOUCHED_W18)
        self.assertEqual(d61.UNTOUCHED_PREFIXES_W18, m.UNTOUCHED_PREFIXES_W18)
        self.assertEqual(d61.SERVED_CHANGES_W18, m.SERVED_CHANGES_W18)
        self.assertEqual(set(d61.FROZEN_W18), {f'verification/{n}-report.json' for n in m.FROZEN_W18})
        self.assertEqual(set(d61.W18_REPORTS), set(m.REPORTS.values()))
        self.assertEqual(d61.STALE_UNION_W18, m.stale_union())
        self.assertEqual(set(d61.ENGINE_ONLY_W18), {f'verification/{n}-report.json' for n in m.ENGINE_ONLY})
        paths = [*m.ALLOWED_W18, *m.UNTOUCHED_W18, *m.stale_union(), *m.REPORTS.values(), 'README.md',
                 'demos/mockups/synthetic/generate.py', 'tools/test_w18_measure.py', 'demos/mockups/test_page_time.cjs',
                 'patterns/mention_time.py', 'tools/test_d61_measure.py', 'data/local-mimic/x']
        self.assertEqual(d61.scope_w18_of(paths), m.scope_of(paths))
        for p in paths:
            self.assertEqual(d61.scope_w18_of([p]), m.scope_of([p]), p)

    def test_4_5_s_ship_files_are_allowed_from_the_first_freeze(self):
        for f in ('tools/report_closure.py', '.github/workflows/execution-store.yml', 'tools/test_e3d_measure.py',
                  '.github/workflows/mockups.yml', 'tools/check_report_closure.py', 'tools/check_report_provenance.py',
                  'tools/test_report_closure.py', 'tools/test_report_provenance.py', 'verification/closure-bindings.json'):
            self.assertIn(f, m.ALLOWED_W18, f)

    def test_the_branchs_own_diff_passes_both_scopes(self):
        """G on the branch itself (W6's STOP 6 lesson), less the page requirement before the page lands; skipped without a merge
        base or without W18's tool in the diff."""
        import d61_measure as d61
        base, why = d61.merge_base()
        if base is None:
            self.skipTest(f'no merge base: {why}')
        paths = d61.changed_paths(base)
        if 'tools/w18_measure.py' not in paths:
            self.skipTest('no W18 change against the merge base')
        got = m.scope_of(paths)
        self.assertEqual((got['untouched_changed'], got['not_allowed']), ([], []), got)
        self.assertEqual(d61.scope_w18_of(paths), got)


class D61GroupBTests(unittest.TestCase):
    """W18's group B (7.3), in d61_measure on W17's pattern: `ruled_w18` is `ruled_w4` with `scope_w18` and its own profile. Here,
    not in `test_d61_measure.py`, which W18's G does not allow (T26, V12). Nothing here spends a ruled seed."""

    def test_w18s_d61_scope_can_fail_and_holds_no_frozen_report(self):
        import d61_measure as d61
        ok = d61.scope_w18_of([*d61.SERVED_CHANGES_W18, 'tools/check_report_closure.py', 'tools/test_w18_measure.py',
                               *d61.W18_REPORTS, *(p for p in d61.STALE_UNION_W18 if p not in d61.FROZEN_W18)])
        self.assertEqual(ok['failure_total'], 0, ok)
        self.assertLessEqual(set(d61.FROZEN_W18), set(d61.STALE_UNION_W18))
        bad = d61.scope_w18_of(['patterns/execution_store.py', 'README.md', *d61.FROZEN_W18])
        self.assertEqual(bad['untouched_changed'], ['patterns/execution_store.py'])
        self.assertEqual(bad['not_allowed'], ['README.md', *d61.FROZEN_W18])

    def test_ruled_w18_is_ruled_w4_with_its_scope_and_profile(self):
        import types
        from unittest.mock import patch
        import d61_measure as d61
        seen = {}

        def fake_ruled_w4(args, commands=None, profile='w4-d61-compare-1.0'):
            seen.update(args=args, commands=commands, profile=profile)
            return 0
        args = types.SimpleNamespace(node='node', output='w18-d61.json')
        with patch.object(d61, 'ruled_w4', fake_ruled_w4):
            self.assertEqual(d61.ruled_w18(args), 0)
        self.assertIs(seen['args'], args)
        self.assertIs(seen['commands']['scope'], d61.scope_w18)
        self.assertEqual(seen['profile'], 'w18-d61-compare-1.0')
        self.assertEqual({k: v for k, v in seen['commands'].items() if k != 'scope'},
                         {k: v for k, v in d61.COMMANDS.items() if k != 'scope'})

    def test_ruled_w18_and_scope_w18_are_not_run_by_accident(self):
        import contextlib
        import io
        import d61_measure as d61
        for argv in (['ruled_w18'], ['ruled_w18', '--ruled'],
                     ['ruled_w18', '--ruled', '--output', str(d61.ROOT / 'verification/x.json')], ['scope_w18']):
            with self.assertRaises(SystemExit), contextlib.redirect_stderr(io.StringIO()):
                d61.main(argv)
        self.assertIs(d61.COMMANDS['ruled_w18'], d61.ruled_w18)
        self.assertIs(d61.COMMANDS['scope_w18'], d61.scope_w18)

    def _closure_gate(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location('check_report_closure', ROOT / 'tools/check_report_closure.py')
        crc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(crc)
        return crc

    def test_the_five_d61_reports_name_ruled_w18_as_a_producer(self):
        import d61_measure as d61
        crc = self._closure_gate()
        for path in d61.REPORTS.values():
            self.assertIn('tools/d61_measure.py::ruled_w18', crc.PRODUCERS[path]['entries'], path)

    def test_w18s_reports_have_producer_rows_and_the_frozen_four_none(self):
        crc = self._closure_gate()
        for k, path in m.REPORTS.items():
            row = crc.PRODUCERS[path]
            self.assertEqual(row['entries'], ['tools/w18_measure.py'], path)
            self.assertEqual(row['profile_template'].format(k=k), m.PROFILES[k])
        for n in m.FROZEN_W18:
            self.assertNotIn(f'verification/{n}-report.json', crc.PRODUCERS)

    def test_the_dynamic_load_site_is_resolved(self):
        import report_closure as rc
        line = next(i for i, text in enumerate((ROOT / 'tools/w18_measure.py').read_text().splitlines(), 1)
                    if 'importlib.import_module(' in text)
        self.assertIn(f'tools/w18_measure.py:{line}', rc.DYNAMIC)
        names = set()
        for node in ast.walk(ast.parse((ROOT / 'tools/w18_measure.py').read_text())):
            if isinstance(node, ast.Call) and getattr(node.func, 'id', None) == 'code' and node.args \
                    and isinstance(node.args[0], ast.Constant):
                names.add(node.args[0].value)
        files = {(n.replace('.', '/') + '.py') if n.startswith('patterns.') else f'tools/{n}.py' for n in names}
        self.assertEqual(files, set(rc.DYNAMIC[f'tools/w18_measure.py:{line}']))


class RerunTests(unittest.TestCase):
    def test_w17_s_seven_reruns_parse_with_w17_s_own_argparse_and_match_its_committed_reports(self):
        self.assertEqual(sorted(m.GROUP_Y), sorted(f'w17-{k}' for k in ('census', 'coverage', 'metamorphic', 'reference', 'served',
                                                                         'unresolved', 'worlds')))
        for name, (group, _, argv, path) in m.GROUP_Y.items():
            self.assertEqual(group, 'Y')
            args = w17.parser().parse_args([a.replace('{node}', 'node') for a in argv[1:]])
            self.assertTrue(args.ruled)
            self.assertEqual(path, w17.REPORTS[name.split('-', 1)[1]])
            committed = json.loads((ROOT / path).read_text())
            if getattr(args, 'cohorts', None):
                self.assertEqual([str(c) for c in w17.cohorts_of(args.cohorts)], committed['cohorts'], name)
            if getattr(args, 'label', None):
                self.assertEqual(args.label, committed['label'], name)

    def test_the_table_is_w17_s_less_the_engine_only_reports(self):
        table = m.reruns(list(m.GROUPS))
        self.assertEqual(m.reruns(list('ACDEGHWVXY')), table)        # C, E, G, H held only engine-only reports
        self.assertEqual(len(table), 51 + 7)                 # with group B's 5 (`d61_measure ruled_w18`): 63
        engine_only = {f'verification/{n}-report.json' for n in m.ENGINE_ONLY}
        self.assertFalse(engine_only & {v[3] for v in table.values()})
        self.assertEqual({v[3] for v in table.values()} | {f'verification/d61-{k}-report.json' for k in
                                                           ('arms', 'census', 'defects', 'latency', 'worlds')},
                         set(m.stale_union()) - {f'verification/{n}-report.json' for n in m.FROZEN_W18})

    def test_volatile_expected_exit_and_the_frozen(self):
        self.assertEqual(m._expected_exit()['w6-reference'], 1)
        self.assertEqual(m._expected_exit(), w17._expected_exit())
        for name in m.GROUP_Y:
            self.assertLessEqual({'/artifacts', '/seconds', '/profile', '/result_sha256'}, {k for k, _ in m.W18_VOLATILE[name]})
        self.assertIn('/cells/*/ms_per_patient', {k for k, _ in m.W18_VOLATILE['w6-stress']})
        for name, paths in w17.W17_VOLATILE.items():
            self.assertLessEqual(set(map(tuple, paths)), set(map(tuple, m.W18_VOLATILE[name])), name)
        self.assertEqual(m.classify('w6-stress', '/cells/x/ms_per_patient')[0], 'volatile')
        frozen = set(m._frozen())
        for n in m.FROZEN_W18:
            self.assertIn(f'verification/{n}-report.json', frozen)
            self.assertNotIn(f'verification/{n}-report.json', m.rerun_paths())

    def test_regenerate_needs_the_ruled_flag(self):
        with self.assertRaises(SystemExit):
            m.regenerate(argparse.Namespace(ruled=False, group='A'))


class MirrorInterfaceTests(unittest.TestCase):
    def test_the_harness_period_rules_are_d46s_twelve(self):
        """R5's PAGE.json names D46's twelve period rules (d46_windows.cjs), the same names; the first is the page's default."""
        out = subprocess.run([NODE, '-e', 'console.log(JSON.stringify(require(process.argv[1]).PERIOD_RULES))',
                              str(ROOT / m.HARNESS)], capture_output=True, text=True, timeout=60, check=True)
        rules = json.loads(out.stdout)
        self.assertEqual(len(rules), 12)
        d46 = (ROOT / 'demos/mockups/d46_windows.cjs').read_text()

        def js(x):          # the rule as d46 writes it: bare keys, single-quoted strings
            if isinstance(x, dict):
                return '{' + ', '.join(f'{k}: {js(v)}' for k, v in x.items()) + '}'
            return f"'{x}'" if isinstance(x, str) else json.dumps(x)
        for name, w in rules.items():
            literal = "'" + name.replace("'", "\\\\'") + "': " + ('defaultDef().window' if w == 'default' else js(w))
            self.assertIn(literal, d46, name)
        self.assertEqual(next(iter(rules.values())), 'default')


class SweepTests(unittest.TestCase):
    @needs_page
    def test_the_sweep_families_are_t22s_and_one_list_for_both_pages(self):
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            defs = m.harness(NODE, 'old', COHORT, 'definitions', tmp, defs='sweep', timeout=900)
        fams = Counter(d['family'] for d in defs)
        self.assertEqual(set(fams), {'option', 'endpoint', 'absence', 'alternatives', 'w17 negative'})
        self.assertTrue(all(n > 0 for n in fams.values()), fams)
        self.assertEqual(len({d['name'] for d in defs}), len(defs))
        self.assertLessEqual({d['setting'] for d in defs}, set(m.SETTINGS))
        self.assertIn('absence / no seizure after febrile_seizure (first) to the end / present', {d['name'] for d in defs})

    def test_r7_is_per_family_in_both_modes_and_a_miss_fails(self):
        """T22/T25: per family, cold and warm, the median and p95 of per-definition ratios; no floor."""
        calls = []

        def fake(node, page, cohort, which, tmp, defs=None, plant=None, timeout=None, warm=None, **kw):
            calls.append((page, which, defs, warm))
            slow = 3.0 if page == 'new' else 1.0
            return {'a1': {'family': 'option', 'cold': 10.0, 'warm': [5.0, 5.0, 5.0]},
                    'b1': {'family': 'absence', 'cold': 2.0 * slow, 'warm': [1.0, 1.0, 1.0]}}
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp, \
                mock.patch.object(m, 'harness', fake), mock.patch.object(m, 'require_w18_page', lambda *a: None):
            got = m.speed(argparse.Namespace(plant=None, any_rule=False, node=NODE, repeats=1, output=str(Path(tmp) / 's.json'),
                                             ruled=False))
        self.assertEqual([c[0] for c in calls], ['old', 'new', 'new', 'old'])
        self.assertTrue(all(c[1:] == ('timing', 'sweep', m.R7_WARM) for c in calls))
        self.assertTrue(got['families']['option']['cold']['met'] and got['families']['option']['warm']['met'])
        self.assertFalse(got['families']['absence']['cold']['met'])
        self.assertTrue(got['families']['absence']['warm']['met'])
        self.assertEqual(got['failures'], {'absence cold': 1})


class RulesEntryTests(unittest.TestCase):
    def test_rules_runs_every_rule_and_fails_when_one_does(self):
        """`w18_measure rules` (the plan's name; lesson 10): each rule once, with no plant, and its exit 1 on any failure."""
        seen = []
        fake = {n: (lambda a, n=n: seen.append((n, a.plant, a.output)) or {'failure_total': int(n == 'order')})
                for n in m.ALL_RULES}
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp, mock.patch.dict(m.COMMANDS, fake):
            code = m.main(['rules', '--output', tmp, '--plant', 'link_wrong'])
        self.assertEqual(code, 1)
        self.assertEqual([x[0] for x in seen], list(m.ALL_RULES))
        self.assertTrue(all(x[1] is None for x in seen))
        self.assertEqual(len({x[2] for x in seen}), len(m.ALL_RULES))
        self.assertIn('scope', m.ALL_RULES)
        self.assertLessEqual({'readings', 'joins', 'soundness', 'order', 'views', 'unresolved', 'speed', 'parity'}, set(m.ALL_RULES))


class HarnessTests(unittest.TestCase):
    @needs_page
    def test_the_old_page_refuses_switches_and_gives_views(self):
        with tempfile.TemporaryDirectory(prefix='w18-test-') as tmp:
            with self.assertRaises(RuntimeError):
                m.harness(NODE, 'old', COHORT, 'views', tmp, off=('years',), patients=['C001'])
            v = m.harness(NODE, 'old', COHORT, 'views', tmp, patients=['C029'])
            self.assertEqual(set(v), {'C029'})
            self.assertIsNone(v['C029']['marks'])
            self.assertTrue(v['C029']['items'])
            with self.assertRaises(RuntimeError):
                m.harness(NODE, 'new', COHORT, 'specs', tmp, defs='builtin')      # the truth side never runs the new page


class IndependenceTests(unittest.TestCase):
    def test_no_top_level_import_of_the_code_under_test_or_an_oracle(self):
        tree = ast.parse((ROOT / 'tools/w18_measure.py').read_text())
        under_test = ('patterns', 'store_trajectory', 'trajectory_graph', 'mention_time', 'synthetic_ingest', 'index_reference')
        for node in tree.body:
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else \
                [node.module or ''] if isinstance(node, ast.ImportFrom) else []
            for name in names:
                self.assertFalse(name.split('.')[0] in under_test, name)

    def test_no_line_reads_a_path_outside_the_repository(self):
        """Sweep 10 (c): no test or gate W18 adds names a temporary or local path."""
        local = 'ptm' + '-local'
        for f in ('tools/w18_measure.py', 'tools/test_w18_measure.py', 'demos/mockups/w18_page.cjs'):
            text = (ROOT / f).read_text()
            self.assertFalse(('/' + 'tmp/') in text, f)
            self.assertFalse(local in text, f)


if __name__ == '__main__':
    unittest.main()
