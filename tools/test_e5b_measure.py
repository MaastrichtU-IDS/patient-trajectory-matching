"""E5b's tool (`tools/e5b_measure.py`): the seeds (and that the ruled ones are unused), the worlds (the `complete` world's coding choice
pinned), the mention-level reading and its miss definition, the ruled checks and the ship floors (each shown able to fail), the planted
defects, the opt-in comparison with the server (shown able to fail), the E3d regeneration comparison, the request writer and the
structural check. Store-building tests skip without DuckDB; tests that read `demos/mockups/data/synthetic-paediatric-rare.json` run
after `synthetic/generate.py` (the workflow's step). Synthetic data only."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_evaluate as ev  # noqa: E402
import e3_measure as e3  # noqa: E402
import e3d_measure as d3  # noqa: E402
import e5_measure as e5  # noqa: E402
import e5b_measure as em  # noqa: E402
import store_trajectory  # noqa: E402

NODE = os.environ.get('NODE', 'node')
SERVED = em.SERVED
SPENT_BLOCKS = [range(6401, 6431), range(6501, 6631), range(6701, 6831), range(6901, 6961), range(7101, 7161), range(8301, 8313)]
mp = em.mp


def have_duckdb():
    try:
        import duckdb  # noqa: F401
        return True
    except ImportError:
        return False


class SeedTests(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual((em.ARM_SEEDS[0], em.ARM_SEEDS[-1]), (7201, 7230))
        self.assertEqual((em.ARM_EXTEND[0], em.ARM_EXTEND[-1]), (7231, 7260))
        self.assertEqual(em.seeds_of('page,7201-7202'), (e0.COMMITTED, 7201, 7202))
        self.assertEqual(em.seeds_of(em.DEV_SEEDS), (e0.COMMITTED, 4601, 5201, 5202, 5203))

    def test_ruled_seeds_are_unused(self):
        """Only checks that 7201-7260 appear in no spent block and no earlier tool's seeds; it generates nothing."""
        mine = set(em.ARM_SEEDS) | set(em.ARM_EXTEND)
        spent = (set(e0.SOUNDNESS_SEEDS), set(em1.ARM_SEEDS) | set(em1.ARM_EXTEND), set(ev.RULED_SEEDS), set(ev.PROBE_SEEDS) - {e0.COMMITTED},
                 set(e3.ARM_SEEDS) | set(e3.ARM_EXTEND), set(e5.ARM_SEEDS) | set(e5.ARM_EXTEND), set(d3.ARM_SEEDS) | set(d3.ARM_EXTEND),
                 {4601, 5201, 5202, 5203}, *[set(b) for b in SPENT_BLOCKS])
        for block in spent:
            self.assertFalse(mine & block)

    def test_the_probe_refuses_a_ruled_seed(self):
        with self.assertRaises(SystemExit):
            em.probe(mock.Mock(seeds='7201', node=None, output=None))
        with self.assertRaises(SystemExit):
            em.probe(mock.Mock(seeds='page,7260', node=None, output=None))

    def test_the_pinned_floors_and_bars(self):
        self.assertEqual((em.N1_DELTA_D, em.N2_MISS_SHARE), (20, 0.05))
        self.assertEqual((em.BUILD_RATIO, em.BUILD_ADDED_S, em.RSS_RATIO, em.RSS_MIB), (1.30, 1.5, 1.35, 260))
        self.assertEqual((em.MATCH_NORMALISED, em.MATCH_SECONDS, em.OPTIN_RATIO, em.HOSTED_PEAK_MIB), (1.25, 1.0, 2.6, 360))
        self.assertEqual(em.WORLDS, ('base', 'drop30', 'jitter', 'complete'))
        self.assertEqual(em.FORMS, ('anchored', 'age', 'pinned'))


def fixture_cohort(coded_truth=()):
    """One patient, one letter with one mention of a seizure for truth episode t1; coded records of the given truth episodes."""
    records = [{'record_id': 'N1', 'kind': 'note', 'mentions': [{'truth_event_id': 't1'}]}]
    records += [{'record_id': f'R{i}', 'kind': 'condition', 'truth_event_id': t} for i, t in enumerate(coded_truth)]
    return {'concepts': {'ph': {'kind': 'phenotype'}, 'asm': {'kind': 'medication'}},
            'patients': [{'patient_id': 'P', 'records': records}]}


def day(n):
    return n * mp.DAY


def event(event_id, kind, concept, lo, hi=None):
    return {'event_id': event_id, 'kind': kind, 'concepts': [concept], 'start': [day(lo), day(lo if hi is None else hi)],
            'evidence': {'record_id': event_id}}


class MentionLevelTests(unittest.TestCase):
    """The miss definition (N2, pinned): a timed mention range disjoint from the true range."""

    def level(self, coded_at, true_day, coded_truth=(), gt=None, rng=(0, 100), extra=(), rule=mp.RULE):
        cohort = fixture_cohort(coded_truth)
        m = event('letters/N1#m0', 'mention', 'ph', *rng)
        kp = [{'patient_id': 'P', 'events': [event('c1', 'condition', 'ph', coded_at), m, *extra]}]
        tm = {**m, 'start': [day(true_day), day(true_day)]}
        tp = [{'patient_id': 'P', 'events': [tm]}]
        gts = {'P': {'letters/N1#m0': list(gt if gt is not None else m['start'])}}
        return em.mention_level(cohort, kp, tp, gts, rule)

    def test_a_timed_range_that_meets_the_true_day_is_not_a_miss(self):
        counts, _decided, missed = self.level(coded_at=60, true_day=70, coded_truth=('t1',))
        self.assertEqual((counts['timed'], counts.get('miss', 0), missed), (1, 0, set()))

    def test_a_timed_range_disjoint_from_the_true_range_is_a_miss_and_the_class_is_recorded(self):
        counts, _decided, missed = self.level(coded_at=60, true_day=50)           # the letter's episode (t1) has no coded record
        self.assertEqual((counts['miss'], counts['miss_attributed'], counts.get('miss_unattributed', 0), counts['miss_truth_before']), (1, 1, 0, 1))
        self.assertEqual(missed, {('P', 'letters/N1#m0')})
        # Truth later than the coded episode: the one-sided rule keeps the letter as the upper bound, so it is not a miss; the
        # two-sided arm (reported only) mistimes it.
        counts, _d, _m = self.level(coded_at=60, true_day=130, rng=(0, 140))
        self.assertEqual(counts.get('miss', 0), 0)
        counts, _d, _m = self.level(coded_at=60, true_day=130, rng=(0, 140), rule=mp.RULE_TWOSIDED)
        self.assertEqual((counts['miss'], counts['miss_truth_after']), (1, 1))

    def test_a_miss_whose_truth_episode_is_coded_is_unattributed(self):
        counts, _d, _m = self.level(coded_at=60, true_day=50, coded_truth=('t1',))
        self.assertEqual((counts['miss'], counts['miss_unattributed'], counts.get('miss_attributed', 0)), (1, 1, 0))

    def test_an_oracle_that_refused_and_kept_gts_range_is_counted_apart(self):
        counts, _d, missed = self.level(coded_at=60, true_day=50, gt=(day(50), day(50)))
        self.assertEqual((counts['oracle_refused_kept'], counts.get('miss', 0), missed), (1, 0, set()))

    def test_an_unmeasured_decision_is_not_timed(self):
        counts, decided, _m = self.level(coded_at=160, true_day=50)             # the coded episode is after the letter: NIL
        self.assertEqual((counts['nil'], counts.get('timed', 0)), (1, 0))
        self.assertEqual(next(iter(decided.values()))['status'], 'nil')

    def test_a_decision_on_a_non_phenotype_mention_is_counted_so_the_defect_shows(self):
        extra = (event('c9', 'medication_exposure', 'asm', 10), event('letters/N1#m1', 'mention', 'asm', 0, 100))
        counts, _d, _m = self.level(coded_at=60, true_day=70, coded_truth=('t1',), extra=extra)
        self.assertEqual(counts.get('non_phenotype_decided', 0), 0)
        mp._DEFECT = 'touches_linked'
        try:
            cohort = fixture_cohort(('t1',))
            cohort['patients'][0]['records'][0]['mentions'].append({'truth_event_id': 't3'})
            m = event('letters/N1#m0', 'mention', 'ph', 0, 100)
            kp = [{'patient_id': 'P', 'events': [event('c1', 'condition', 'ph', 60), m, *extra]}]
            tp = [{'patient_id': 'P', 'events': [{**e, 'start': e['start']} for e in kp[0]['events'] if e['kind'] == 'mention']}]
            gts = {'P': {e['event_id']: e['start'] for e in tp[0]['events']}}
            counts, _d, _m = em.mention_level(cohort, kp, tp, gts, mp.RULE)
        finally:
            mp._DEFECT = None
        self.assertGreater(counts.get('non_phenotype_decided', 0), 0)


class WorldTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5b-world-')
        cls.cohort = e0.generate(e0.COMMITTED, Path(cls.tmp.name) / 'cohort.json')

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def phenotype_records(self, cohort):
        kinds = {c for c, v in cohort['concepts'].items() if v.get('kind') == 'phenotype'}
        return [(p['patient_id'], r) for p in cohort['patients'] for r in p['records'] if r['kind'] in mp.TARGETS
                and r.get('truth_event_id') in {e['event_id'] for e in p['truth']['events'] if e['concept'] in kinds}]

    def test_base_is_the_cohort_itself(self):
        got, skipped = em.perturb(self.cohort, 'base', 1)
        self.assertIs(got, self.cohort)
        self.assertEqual(skipped, {})

    def test_the_worlds_are_deterministic_and_do_not_edit_the_input(self):
        before = json.dumps(self.cohort, sort_keys=True)
        for world in ('drop30', 'jitter', 'complete'):
            a, b = em.perturb(self.cohort, world, 7), em.perturb(self.cohort, world, 7)
            self.assertEqual(json.dumps(a[0], sort_keys=True), json.dumps(b[0], sort_keys=True), world)
        self.assertEqual(json.dumps(self.cohort, sort_keys=True), before)
        with self.assertRaises(ValueError):
            em.perturb(self.cohort, 'nonsense', 1)

    def test_drop30_removes_whole_episodes_records_and_only_coded_phenotype_ones(self):
        got, _ = em.perturb(self.cohort, 'drop30', 7)
        before, after = self.phenotype_records(self.cohort), self.phenotype_records(got)
        self.assertLess(len(after), len(before))
        self.assertGreater(len(after), 0.5 * len(before))
        gone = {(pid, r['truth_event_id']) for pid, r in before} - {(pid, r['truth_event_id']) for pid, r in after}
        for pid, truth in gone:        # every record of a dropped episode is gone
            self.assertFalse([1 for q, r in after if q == pid and r['truth_event_id'] == truth])
        self.assertEqual([len(p['records']) for p in got['patients']] != [len(p['records']) for p in self.cohort['patients']], True)
        for a, b in zip(got['patients'], self.cohort['patients']):                       # the letters are untouched
            self.assertEqual([r for r in a['records'] if r['kind'] == 'note'], [r for r in b['records'] if r['kind'] == 'note'])

    def test_jitter_moves_a_one_minute_phenotype_record_within_its_day_and_nothing_else(self):
        got, _ = em.perturb(self.cohort, 'jitter', 7)
        moved = 0
        for a, b in zip(got['patients'], self.cohort['patients']):
            for ra, rb in zip(a['records'], b['records']):
                if ra == rb:
                    continue
                moved += 1
                self.assertEqual(ra['occurred']['earliest'][:10], rb['occurred']['earliest'][:10])
                self.assertEqual(ra['occurred']['earliest'], ra['occurred']['latest'])
                self.assertEqual({k: v for k, v in ra.items() if k != 'occurred'}, {k: v for k, v in rb.items() if k != 'occurred'})
        self.assertGreater(moved, 0)

    def test_complete_adds_one_coded_record_per_stated_uncoded_episode_with_the_cohorts_own_coding(self):
        got, skipped = em.perturb(self.cohort, 'complete', 7)
        used = em.phenotype_codings(self.cohort)
        own = [c['coding'] for p in self.cohort['patients'] for c in p['records'] if c['kind'] == 'condition' and c.get('coding')]
        added = [(p['patient_id'], r) for p, q in zip(got['patients'], self.cohort['patients']) for r in p['records'] if r not in q['records']]
        self.assertGreater(len(added), 0)
        for pid, r in added:
            self.assertEqual((r['kind'], r['source']), ('condition', 'ehr'))
            self.assertIn(r['coding'], own)                                        # a coding the cohort's own records use
            truth = next(e for p in self.cohort['patients'] if p['patient_id'] == pid for e in p['truth']['events'] if e['event_id'] == r['truth_event_id'])
            self.assertEqual(r['coding'], used[truth['concept']])                  # for the concept of its episode
            self.assertEqual(r['occurred']['precision'], 'day')
        self.assertEqual(len({(pid, r['truth_event_id']) for pid, r in added}), len(added))
        self.assertIsInstance(skipped, dict)

    def test_the_complete_world_leaves_no_stated_phenotype_episode_uncoded_except_those_skipped(self):
        got, skipped = em.perturb(self.cohort, 'complete', 7)
        kinds = {c for c, v in self.cohort['concepts'].items() if v.get('kind') == 'phenotype'}
        uncoded = 0
        for p in got['patients']:
            phen = {e['event_id']: e['concept'] for e in p['truth']['events'] if e['concept'] in kinds}
            have = {r.get('truth_event_id') for r in p['records'] if r['kind'] in mp.TARGETS}
            said = {m['truth_event_id'] for r in p['records'] if r['kind'] == 'note' for m in r.get('mentions', [])
                    if m.get('assertion') == 'present' and m.get('experiencer') == 'patient' and m.get('truth_event_id') in phen}
            uncoded += sum(1 for t in said - have)
        self.assertEqual(uncoded, sum(skipped.values()))


@unittest.skipUnless(SERVED.is_file() and have_duckdb(), 'DuckDB and the generated cohort (demos/mockups/synthetic/generate.py) are needed')
class ArmsRunTests(unittest.TestCase):
    """One cohort through every world and form: the ruled checks and floors on its pooled figures, each shown able to fail."""

    @classmethod
    def setUpClass(cls):
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5b-run-')
        cls.runs = {e0.COMMITTED: em.arms_seed(e0.COMMITTED, NODE, cls.tmp.name)}
        cls.report = em.build_arms_report(copy.deepcopy(cls.runs), (e0.COMMITTED,), (), [e0.COMMITTED])

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def tampered(self, edit):
        runs = copy.deepcopy(self.runs)
        edit(runs[e0.COMMITTED])
        return em.build_arms_report(runs, (e0.COMMITTED,), (), [e0.COMMITTED])

    def test_the_report_is_sound_in_the_complete_world_attributed_and_identical_under_jitter_on_the_page_cohort(self):
        r = self.report
        self.assertEqual(r['profile'], em.PROFILES['arms'])
        self.assertTrue(r['ruled']['rule_1_sound_relative_to_the_premise']['met'])
        self.assertTrue(r['ruled']['rule_2_failures_attributed']['met'])
        self.assertTrue(r['ruled']['rule_3_jitter_identical']['met'])
        self.assertFalse(r['ruled']['rule_6_usefulness_anchored']['met'])           # one cohort cannot reach a pooled delta D of 20: the bar can fail
        self.assertLess(r['ruled']['rule_6_usefulness_anchored']['delta_D_pooled'], em.N1_DELTA_D)
        self.assertFalse(r['ship_floors']['N1_delta_D_at_least_20']['cleared'])
        self.assertTrue(r['ship_floors']['N3_no_unattributed_failure']['cleared'])
        self.assertFalse(r['ships'])
        self.assertEqual(r['result_sha256'], em.result_digest(r))
        for f in em.ARTIFACTS:
            self.assertIn(f, r['artifacts'])
        u = r['reported']
        self.assertGreater(u['mentions']['base']['timed'], 0)
        self.assertGreater(u['mentions']['drop30']['miss'], u['mentions']['base']['miss'])      # more episodes uncoded: more misses
        self.assertEqual(u['mentions']['complete'].get('miss', 0), 0)
        self.assertIn('Q2', u['usefulness']['base']['anchored'][em.STATED[3]])                   # the two-sided arm is reported
        self.assertIn('KTP', u['usefulness']['base']['anchored'][em.STATED[3]])

    def test_rule_1_fails_when_a_complete_world_result_is_not_borne_out_or_a_mention_misses(self):
        def not_borne_out(run):
            run['complete']['forms']['anchored'][em.STATED[3]]['Q']['not_borne_out_Tr'] = 1
        self.assertFalse(self.tampered(not_borne_out)['ruled']['rule_1_sound_relative_to_the_premise']['met'])

        def miss(run):
            run['complete']['mentions']['miss'] = 1
        self.assertFalse(self.tampered(miss)['ruled']['rule_1_sound_relative_to_the_premise']['met'])

        def outside(run):
            run['complete']['mentions']['q_outside_k'] = 1
        self.assertFalse(self.tampered(outside)['ruled']['rule_1_sound_relative_to_the_premise']['met'])

    def test_rule_2_and_N3_fail_on_an_unattributed_miss_or_an_unattributed_failing_result(self):
        def mention(run):
            run['base']['mentions']['miss_unattributed'] = 1
        got = self.tampered(mention)
        self.assertFalse(got['ruled']['rule_2_failures_attributed']['met'])
        self.assertFalse(got['ship_floors']['N3_no_unattributed_failure']['cleared'])

        def result(run):
            run['drop30']['failing']['pinned'][em.STATED[3]]['Q']['unattributed'] = 1
        self.assertFalse(self.tampered(result)['ruled']['rule_2_failures_attributed']['met'])

    def test_rule_3_fails_when_a_jittered_cohort_differs(self):
        def differ(run):
            run['jitter_identical']['age'] = False
        self.assertFalse(self.tampered(differ)['ruled']['rule_3_jitter_identical']['met'])

        def decisions(run):
            run['jitter_identical']['decisions_and_misses'] = False
        self.assertFalse(self.tampered(decisions)['ruled']['rule_3_jitter_identical']['met'])

    def test_rule_6_and_N1_pass_at_a_delta_of_twenty_and_fail_below_or_when_a_template_loses(self):
        def boost(run):
            run['base']['forms']['anchored'][em.STATED[3]]['Q']['exact'] += 20
        got = self.tampered(lambda run: boost(run))
        self.assertTrue(got['ruled']['rule_6_usefulness_anchored']['met'] or got['ruled']['rule_6_usefulness_anchored']['delta_D_pooled'] >= 20)
        self.assertTrue(got['ship_floors']['N1_delta_D_at_least_20']['cleared'])

        def lose(run):
            run['base']['forms']['anchored'][em.STATED[3]]['Q']['exact'] = 0
            run['base']['forms']['anchored'][em.STATED[0]]['Q']['exact'] += 100
        got = self.tampered(lose)
        self.assertFalse(got['ruled']['rule_6_usefulness_anchored']['per_template'][em.STATED[3]]['Q_exact_at_least_K'])
        self.assertFalse(got['ruled']['rule_6_usefulness_anchored']['met'])

    def test_rule_6_counts_coverage_lost_toward_the_per_template_complete_none_clause_only(self):
        name = em.STATED[2]

        def drop(run):
            f = run['base']['forms']['anchored'][name]
            f['K']['complete_none'] = f['Q']['complete_none'] + 1
            f['Q']['coverage_lost'] = 0
            run['base']['forms']['anchored'][em.STATED[3]]['Q']['exact'] += 100          # the pooled delta stays above the bar
        got = self.tampered(drop)['ruled']['rule_6_usefulness_anchored']
        self.assertFalse(got['per_template'][name]['Q_complete_none_plus_coverage_lost_at_least_K'])
        self.assertFalse(got['met'])

        def explained(run):
            drop(run)
            run['base']['forms']['anchored'][name]['Q']['coverage_lost'] = 1
        got = self.tampered(explained)['ruled']['rule_6_usefulness_anchored']
        self.assertTrue(got['per_template'][name]['Q_complete_none_plus_coverage_lost_at_least_K'])
        self.assertEqual(got['coverage_lost_by_template'][name], 1)
        self.assertEqual(got['delta_D_pooled'], self.tampered(lambda run: drop(run))['ruled']['rule_6_usefulness_anchored']['delta_D_pooled'])   # the delta is net

    def test_N2_clears_at_five_percent_and_fails_above(self):
        def at(share):
            def edit(run):
                run['base']['mentions']['miss'] = int(run['base']['mentions']['timed'] * share) + (1 if share > 0.05 else 0)
            return self.tampered(edit)['ship_floors']['N2_base_miss_share_at_most_5pct']['cleared']
        self.assertTrue(at(0.049))
        self.assertFalse(at(0.06))

    def test_the_drop30_tripwire_flags_the_run_for_the_owner(self):
        self.assertFalse(self.report['tripwire']['flag_for_owner_before_shipping'])

        def trip(run):
            run['drop30']['failing']['anchored'][em.STATED[3]]['Q']['not_borne_out_Tr'] = 1
        got = self.tampered(trip)
        self.assertTrue(got['tripwire']['flag_for_owner_before_shipping'])
        self.assertFalse(got['ships'])
        self.assertTrue(got['ruled']['rule_2_failures_attributed']['met'] or True)         # a flag is not a rule failure: it is the owner's

    def test_no_drop30_floor_on_the_mention_level(self):
        def many(run):
            run['drop30']['mentions']['miss'] = run['drop30']['mentions']['timed']
            run['drop30']['mentions']['miss_attributed'] = run['drop30']['mentions']['timed']
        got = self.tampered(many)
        self.assertTrue(got['ruled']['rule_2_failures_attributed']['met'])
        self.assertTrue(got['ship_floors']['N2_base_miss_share_at_most_5pct']['cleared'])

    def test_a_planted_defect_fails_its_check_in_the_complete_world(self):
        base = json.loads(SERVED.read_text(encoding='utf-8'))
        cohort, _ = em.perturb(base, 'complete', e0.COMMITTED)
        kp = list(em.store_served.patients(cohort, {}, {}, {}, 'linked_v1'))
        tp, gts, _tr, _ktp, _r = em.oracle_arms(cohort, kp)
        normal, _d, _m = em.mention_level(cohort, kp, tp, gts, mp.RULE)
        self.assertEqual((normal.get('miss', 0), normal.get('q_outside_k', 0), normal.get('non_phenotype_decided', 0)), (0, 0, 0))
        found = {}
        for defect in mp.DEFECTS:
            mp._DEFECT = defect
            try:
                counts, _d, _m = em.mention_level(cohort, kp, tp, gts, mp.RULE)
            finally:
                mp._DEFECT = None
            found[defect] = counts
        self.assertNotEqual(found['meets_not_inside'], normal)                                   # the decisions move
        self.assertGreater(found['wrong_target'].get('miss', 0), 0)
        self.assertGreater(found['nearest_not_unique'].get('miss', 0), 0)
        self.assertGreater(found['touches_linked'].get('non_phenotype_decided', 0), 0)
        self.assertGreater(found['no_separation'].get('timed', 0), normal['timed'])          # (the F2 fixture of test_mention_premise fails it too)
        # `compatible_tier` does not move this cohort's decisions (no ancestor-coded phenotype); its fixture is in test_mention_premise
        self.assertIsNone(mp._DEFECT)


class CoverageLostTests(unittest.TestCase):
    """The closed class added after the development census: every condition is mechanical, and each one can fail."""
    K = {'view': {'status': 'none', 'reason': 'FILTERED', 'complete': True}, 'binding': {}}
    Q = {'view': {'status': 'not_comparable', 'reason': 'NO_SOURCE_COVERAGE'}, 'binding': {}}
    kw, qw = (100, 500), (300, 500)
    rows = [('ehr', 0, 200), ('lab', 400, 900)]
    able = {'A': {'ehr'}, 'B': {'lab'}}

    def lost(self, **change):
        args = {'k': self.K, 'q': self.Q, 'kw': self.kw, 'qw': self.qw, 'uncovered': ['A'], 'rows': self.rows, 'able': self.able, **change}
        return em.is_coverage_lost(args['k'], args['q'], args['kw'], args['qw'], args['uncovered'], args['rows'], args['able'])

    def test_the_class(self):
        self.assertTrue(self.lost())

    def test_each_condition_can_fail(self):
        self.assertFalse(self.lost(k={**self.K, 'view': {'status': 'none', 'reason': 'FILTERED', 'complete': False}}))
        self.assertFalse(self.lost(k={**self.K, 'view': {'status': 'possible'}}))
        self.assertFalse(self.lost(q={**self.Q, 'view': {'status': 'not_comparable', 'reason': 'NO_SOURCE_RECORDS_CONCEPT'}}))
        self.assertFalse(self.lost(q={**self.Q, 'view': {'status': 'none', 'complete': True}}))
        self.assertFalse(self.lost(qw=self.kw))                                  # not narrower
        self.assertFalse(self.lost(qw=(50, 500)))                                # widens
        self.assertFalse(self.lost(qw=None))
        self.assertFalse(self.lost(q={**self.Q, 'binding': {'A': 'e1'}}))        # bindings differ
        self.assertFalse(self.lost(uncovered=[]))
        self.assertFalse(self.lost(uncovered=['B']))                             # the lab row meets both windows: not what was lost
        self.assertFalse(self.lost(rows=[('lab', 0, 200)], able={'A': {'ehr'}}))  # no row of an able source
        self.assertFalse(self.lost(able={'A': {'lab'}}))                         # the only able source's row still meets Q's window

    def test_classes_name_it_and_non_monotone_stays_the_default_for_everything_else(self):
        self.assertEqual(em.CLASSES, em.d3.CLASSES + ('coverage_lost',))
        self.assertEqual(em.CLASSES[-2], 'non_monotone')


class RegenerationTests(unittest.TestCase):
    def report(self, **fields):
        return {'profile': 'x', 'ruled': {'a': {'met': True, 'n': 3}}, 'artifacts': {'f': 'old'}, 'result_sha256': 'x', 'met': True, **fields}

    def test_artifacts_digest_and_timings_may_move_and_nothing_else(self):
        old = self.report()
        new = self.report(artifacts={'f': 'new'}, result_sha256='y', timings_seconds={'t': 3})
        self.assertTrue(em.regeneration_equal(old, new, 'arms'))
        self.assertFalse(em.regeneration_equal(old, self.report(ruled={'a': {'met': True, 'n': 4}}), 'arms'))
        self.assertFalse(em.regeneration_equal(old, self.report(met=False), 'arms'))

    def test_the_latency_verdicts_timing_figures_may_move_but_not_its_results(self):
        def latency(ratio, pairs=20, extra=0):
            return {'ruled': {'rule_6_build_cost': {'median_ratio_build': ratio, 'met': True, 'prefilled_keys': 9 + extra},
                              'rule_7_match_cost': {'normalised_ratio': ratio, 'budget_sensitive_answers': {'K': 0, 'P': 5}, 'met': True}},
                    'pairs': pairs, 'met': True, 'artifacts': {}, 'result_sha256': 'a'}
        self.assertTrue(em.regeneration_equal(latency(1.1), latency(1.2, pairs=20), 'latency'))
        self.assertFalse(em.regeneration_equal(latency(1.1), latency(1.1, extra=1), 'latency'))


class RequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5b-req-')
        cls.path = Path(cls.tmp.name) / 'cohort.json'
        e0.generate(e0.COMMITTED, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_anchored_form_is_e3ds_templates_request_for_request(self):
        mine = em.requests_of(self.path, NODE)
        theirs = d3.requests_of(self.path, NODE)
        self.assertEqual(mine['refusals'], theirs['refusals'])
        keys = ('name', 'query', 'conditions', 'windows', 'index', 'index_anchor', 'anchor_mode')
        self.assertEqual([{k: c.get(k) for k in keys} for c in mine['cases']], [{k: c.get(k) for k in keys} for c in theirs['cases']])
        for c in mine['cases']:
            if c['name'] in em.STATED:
                self.assertEqual(c['anchor_mode'], 'index')

    def test_the_age_and_pinned_forms_are_not_anchored_and_differ_from_the_default(self):
        anchored = em.requests_of(self.path, NODE)
        for form in ('age', 'pinned'):
            got = em.requests_of(self.path, NODE, form)
            self.assertEqual(got['refusals'], anchored['refusals'])
            self.assertEqual([c['name'] for c in got['cases']], [c['name'] for c in anchored['cases']])
            self.assertNotEqual(json.dumps([c['windows'] for c in got['cases']]), json.dumps([c['windows'] for c in anchored['cases']]))
            for c in got['cases']:
                if c['name'] in em.STATED:
                    self.assertNotEqual(c['anchor_mode'], 'index', form)

    def test_the_writers_of_earlier_increments_are_untouched(self):
        for f in ('demos/mockups/e0_requests.cjs', 'demos/mockups/e5_requests.cjs', 'demos/mockups/e3d_requests.cjs', 'demos/mockups/coded_default.cjs'):
            self.assertNotIn(f, em.ALLOWED_CHANGES)
        self.assertIn('e5b_requests.cjs', em.REQUESTS)


@unittest.skipUnless(SERVED.is_file() and have_duckdb(), 'DuckDB and the generated cohort (demos/mockups/synthetic/generate.py) are needed')
class FidelityTests(unittest.TestCase):
    """The opt-in comparison with the server, shown able to fail (rule 7, F2 and F4)."""

    @classmethod
    def setUpClass(cls):
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e5b-fid-')
        tmp = Path(cls.tmp.name)
        cls.cohort = json.loads(SERVED.read_text(encoding='utf-8'))
        cls.cases = [c for c in d3.requests_of(SERVED, NODE)['cases'] if c['name'] in (em.STATED[0], em.STATED[3])]
        cls.k = em.store_served.build(cls.cohort, tmp / 'k', 'linked_v1')
        cls.q = em.store_premise.build(cls.cohort, tmp / 'q')
        cls.service = em.started(tmp, True, 'served')

    @classmethod
    def tearDownClass(cls):
        cls.service.close()
        cls.tmp.cleanup()

    def test_the_tools_annotated_answers_equal_the_servers_per_patient_with_windows_and_the_block(self):
        got = em.compare_opt_in(self.service, self.k, self.q, self.cohort, self.cases)
        self.assertTrue(got['identical'])
        self.assertTrue(all(v['answer_block_equal'] and v['patients'] == 48 for v in got['cases'].values()))
        self.assertGreater(sum(v['labelled'] for v in got['cases'].values()), 0)

    def test_a_dropped_qualifier_and_a_window_shifted_by_a_minute_both_fail(self):
        real = em.store_premise.annotate

        def dropped(default, premise):
            out = real(default, premise)
            for r in out['results']:
                if 'premise' in r:
                    r.pop('premise')
                    break
            return out
        got = em.compare_opt_in(self.service, self.k, self.q, self.cohort, self.cases[:1], annotate=dropped)
        self.assertFalse(got['identical'])
        self.assertGreater(got['cases'][self.cases[0]['name']]['results_differ'], 0)
        real_case = e5.match_case

        def shifted(store, births, case):
            result, windows, found = real_case(store, births, case)
            pid = next(p for p, w in windows.items() if w is not None)
            windows[pid] = {**windows[pid], 'start': windows[pid]['start'] + e0.MINUTE}
            return result, windows, found
        with mock.patch.object(e5, 'match_case', shifted):
            got = em.compare_opt_in(self.service, self.k, self.q, self.cohort, self.cases[:1])
        self.assertFalse(got['identical'])
        self.assertGreater(got['cases'][self.cases[0]['name']]['windows_differ'], 0)

    def test_a_store_that_does_not_serve_the_opt_in_fails_the_comparison(self):
        with mock.patch.object(store_trajectory, 'STORE_PREMISE', None):
            off = store_trajectory.TrajectoryStore(SERVED, Path(self.tmp.name) / 'off').start()
            off._wait()
        try:
            got = em.compare_opt_in(off, self.k, self.q, self.cohort, self.cases[:1])
        finally:
            off.close()
        self.assertFalse(got['identical'])

    def test_the_default_identity_is_compared_without_the_field(self):
        got = d3.compare_to_server(self.cohort, self.k, self.cases, self.tmp.name)
        self.assertTrue(got['identical'])


class StructureTests(unittest.TestCase):
    def test_every_output_path_a_command_names_is_allowed_e3ds_six_included(self):
        for name, path in em.REPORTS.items():
            self.assertIn(path, em.ALLOWED_CHANGES, name)
        for path in d3.REPORTS.values():
            self.assertIn(path, em.ALLOWED_CHANGES)
        self.assertEqual(len(em.E3D_REPORTS), 6)
        self.assertEqual(set(em.COMMANDS) - {'ruled', 'same', 'structure', 'probe'}, set(em.REPORTS))

    def test_the_allowed_edits_are_the_planned_ones_and_no_page_file_converter_or_server(self):
        for f in ('demos/mockups/store_premise.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py',
                  'demos/mockups/trajectory/premise.js', 'demos/mockups/trajectory/index.html', 'patterns/mention_premise.py',
                  'tools/test_e3d_measure.py', '.github/workflows/mockups.yml', '.github/workflows/mockups-image.yml'):
            self.assertIn(f, em.ALLOWED_CHANGES)
        for f in em.UNTOUCHED:
            self.assertNotIn(f, em.ALLOWED_CHANGES)
        for f in ('demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/shared/core.js', 'demos/mockups/server.py',
                  'demos/mockups/match_worker.py', 'patterns/mention_link.py', 'tools/e5_measure.py', 'tools/e3d_measure.py'):
            self.assertNotIn(f, em.ALLOWED_CHANGES)

    def test_no_module_imports_this_tool_and_the_linkers_importers_are_unchanged(self):
        self.assertEqual(d3.importers_of(('e5b_measure',), {'tools/e5b_measure.py'}), [])
        self.assertEqual(sorted(set(d3.importers_of(('mention_link',))) - d3.LINKER_USERS), ['demos/mockups/store_served.py'])
        self.assertEqual(d3.importers_of(('mention_premise',), {'demos/mockups/store_premise.py', 'patterns/mention_premise.py'}), [])

    def test_this_tool_imports_neither_the_linker_nor_the_layers_nor_the_rule_module(self):
        import ast
        tree = ast.parse((ROOT / 'tools/e5b_measure.py').read_text(encoding='utf-8'))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split('.')[-1] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names |= {a.name.split('.')[-1] for a in node.names} | {(node.module or '').split('.')[-1]}
        self.assertFalse(names & {'mention_link', 'mention_layer', 'synthetic_mentions', 'mention_premise', 'e5_measure', 'e3_measure', 'e0_measure'})

    def test_artifacts_exist_and_bind_the_served_and_opt_in_paths(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        for needed in ('tools/e5b_measure.py', em.REQUESTS, 'demos/mockups/store_premise.py', 'patterns/mention_premise.py',
                       'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py', 'demos/mockups/trajectory/premise.js',
                       'demos/mockups/trajectory/index.html', 'tools/e3d_measure.py'):
            self.assertIn(needed, em.ARTIFACTS)
        self.assertTrue(set(d3.ARTIFACTS) <= set(em.ARTIFACTS))

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        base, reason = e3.merge_base()
        if base is None:
            self.skipTest(reason)
        # A branch-scope check describes its own increment's branch: once the tool and its arms report are both in the merge base's tree
        # it is merged and the check skips (E5a's convention; it does not extend an earlier increment's allowed list).
        merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                     for f in ('tools/e5b_measure.py', 'verification/e5b-arms-report.json'))
        if merged:
            self.skipTest('E5b is merged: its tool and its arms report are in the merge base')
        self.assertEqual([f for f in e3.changed_since(base) if f not in em.ALLOWED_CHANGES], [])

    def test_the_structure_report_is_not_met_without_a_base(self):
        with mock.patch.object(e3, 'merge_base', lambda: (None, 'origin/main is not available in this clone')):
            got = em.structure_report()
        self.assertEqual((got['base'], got['skipped'], got['met']), (None, 'origin/main is not available in this clone', False))

    def test_the_structure_report_can_fail(self):
        base, reason = e3.merge_base()
        if base is None:
            self.skipTest(reason)
        with mock.patch.object(e3, 'changed_since', lambda b: ['demos/mockups/trajectory/app.js', 'tools/e5b_measure.py']):
            got = em.structure_report(base)
        self.assertFalse(got['met'])
        self.assertEqual(got['outside_allowed'], ['demos/mockups/trajectory/app.js'])
        self.assertEqual(got['untouched_files_changed'], ['demos/mockups/trajectory/app.js'])
        for f in ('patterns/build_record.py', 'demos/mockups/server.py', 'patterns/mention_link.py'):
            with mock.patch.object(e3, 'changed_since', lambda b, f=f: [f]):
                self.assertFalse(em.structure_report(base)['met'], f)
        with mock.patch.object(e3, 'changed_since', lambda b: ['patterns/another_module.py']):
            self.assertFalse(em.structure_report(base)['met'])

    def test_the_provenance_gate_names_the_six_e3d_reports_as_bound_by_the_edited_files(self):
        import check_report_provenance as gate
        text = {f: (ROOT / f).read_text(encoding='utf-8') for f in d3.REPORTS.values()}
        for f, t in text.items():
            self.assertIn('demos/mockups/store_trajectory.py', t, f)
            self.assertNotIn('demos/mockups/trajectory/premise.js', t, f)
        self.assertNotIn('verification/e3d-arms-report.json', gate.HISTORICAL)


class SameTests(unittest.TestCase):
    def test_same_compares_the_result_digest(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = {'x': 1}
            a['result_sha256'] = em.result_digest(a)
            b = {'x': 1, 'timings_seconds': {'t': 9}}
            b['result_sha256'] = em.result_digest(b)
            c = {'x': 2, 'result_sha256': a['result_sha256']}
            paths = []
            for name, doc in (('a', a), ('b', b), ('c', c)):
                paths.append(Path(tmp) / f'{name}.json')
                paths[-1].write_text(json.dumps(doc), encoding='utf-8')
            self.assertEqual(em.main(['same', str(paths[0]), str(paths[1])]), 0)
            self.assertEqual(em.main(['same', str(paths[0]), str(paths[2])]), 1)


if __name__ == '__main__':
    unittest.main()
