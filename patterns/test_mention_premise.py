"""The opt-in phenotype timer (E5b): `patterns/mention_premise.py`, rule `phenotype_contained_v1`.

- The rule on small fixtures, in the E5 study's F1 to F5 recast on D30 ranges: a unique coded episode inside the range times the
  mention, ONE-SIDED ("no earlier than the coded episode": `[max(M.lo, H.lo), M.hi]`); a free-text-only episode before the coded one
  is the documented premise violation (F1); two coded episodes close together are not separated (F2); a range holding two
  episodes is ambiguous (F4); no coded record is NIL (F5). The two-sided arm is reported, never served.
- Nothing else changes: other kinds keep `linked_v1`'s result, no event is added or removed, a start only narrows, the evidence
  gains `premise`.
- Planted defects each change a result.
- Truth-free: an AST tripwire (no truth, data-quality or annotation name; no dynamic access; the only inputs are converted events
  and the catalogue), and behaviour (the output is unchanged when the truth is deleted and the records are shuffled).
- `TARGETS` equals the linker's phenotype targets (the linker is not imported by the module); the provenance entry names the rule
  as one-sided and the premise.
Cohort: the generator's default (the page's), generated for the run.
"""
import ast
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from . import mention_layer as ml
from . import mention_link as lk
from . import mention_premise as mp
from . import store_conditions_gene as gc
from . import synthetic_ingest as si

ROOT = Path(__file__).resolve().parents[1]
DAY = mp.DAY
_STATE = {}
BANNED = ('truth', 'truth_event_id', 'quality', 'mentions', 'time_expression', 'historical', 'records')
BANNED_NAMES = {'getattr', 'setattr', 'eval', 'exec', '__import__', 'importlib', 'globals', 'locals', 'vars', 'compile', 'operator',
                'itemgetter', 'attrgetter', 'import_module'}
CATALOGUE = {'ph': {'kind': 'phenotype'}, 'ph2': {'kind': 'phenotype'}, 'ph_child': {'kind': 'phenotype'}, 'asm': {'kind': 'medication'},
             'dx': {'kind': 'diagnosis'}, 'gene:G': {'kind': 'gene'}}


def day(n):
    return n * DAY


def coded(event_id, concept, lo, hi=None, kind='condition'):
    return {'event_id': event_id, 'kind': kind, 'concepts': [concept], 'start': [day(lo), day(lo if hi is None else hi)],
            'evidence': {'source': 'ehr', 'record_id': event_id}}


def mention(concept='ph', lo=0, hi=100, event_id='letters/N1#m0'):
    return {'event_id': event_id, 'kind': 'mention', 'concepts': [concept], 'start': [day(lo), day(hi)],
            'evidence': {'source': 'letters', 'record_id': 'N1', 'mention': {'span': [0, 1]}}}


def decide(events, m=None, rule=mp.RULE):
    m = m or mention()
    return mp.decide(m, [*events, m], CATALOGUE, rule)


class RuleTests(unittest.TestCase):
    def test_a_unique_coded_episode_times_the_mention_one_sided(self):
        d = decide([coded('c1', 'ph', 60)])
        self.assertEqual((d['status'], d['timed']), ('timed', True))
        self.assertEqual(d['start'], [day(60), day(100)])       # no earlier than the coded episode; no later than the letter
        self.assertEqual(d['targets'], ['c1'])

    def test_the_two_sided_arm_also_bounds_the_episode_from_above(self):
        d = decide([coded('c1', 'ph', 60, 62)], rule=mp.RULE_TWOSIDED)
        self.assertEqual(d['start'], [day(60), day(62)])
        self.assertEqual(decide([coded('c1', 'ph', 60, 62)])['start'], [day(60), day(100)])

    def test_the_rule_name_and_text_say_one_sided(self):
        self.assertEqual(mp.RULE, 'phenotype_contained_v1')
        self.assertEqual(mp.RULE_TWOSIDED, 'phenotype_contained_twosided_v1')
        self.assertIn('one-sided', mp.RULE_TEXT)
        self.assertIn('no earlier than the coded episode', mp.RULE_TEXT)
        self.assertIn('never served', mp.RULE_TEXT_TWOSIDED)
        self.assertIn('no earlier than', mp.__doc__)

    def test_f5_no_coded_record_is_nil_and_keeps_the_range(self):
        d = decide([])
        self.assertEqual((d['status'], d['start']), ('nil', [day(0), day(100)]))
        self.assertEqual(decide([coded('c1', 'ph', 130)])['status'], 'nil')                 # after the letter: not inside

    def test_f4_a_range_holding_two_episodes_is_ambiguous(self):
        d = decide([coded('c1', 'ph', 40), coded('c2', 'ph', 70)])
        self.assertEqual((d['status'], d['candidates'], d['timed']), ('ambiguous', 2, False))

    def test_candidates_whose_starts_meet_are_one_happening(self):
        d = decide([coded('c1', 'ph', 60, 62), coded('c2', 'ph', 61, 61)])
        self.assertEqual((d['status'], d['start']), ('timed', [day(60), day(100)]))
        self.assertEqual(decide([coded('c1', 'ph', 60, 62), coded('c2', 'ph', 61, 61)], rule=mp.RULE_TWOSIDED)['start'], [day(60), day(62)])

    def test_f2_a_coded_cluster_is_not_separated(self):
        """The coded episode inside the range has a second coded record a few days before the range, outside it: a cluster."""
        m = mention(lo=40, hi=100)
        self.assertEqual(mp.decide(m, [m, coded('c1', 'ph', 42), coded('c2', 'ph', 36)], CATALOGUE)['status'], 'not_separated')
        self.assertEqual(mp.decide(m, [m, coded('c1', 'ph', 42), coded('c2', 'ph', 20)], CATALOGUE)['status'], 'timed')

    def test_straddling_an_episode_that_may_fall_in_the_range_keeps_it(self):
        d = decide([coded('c1', 'ph', 50), coded('c2', 'ph', 95, 120)])
        self.assertEqual(d['status'], 'straddling')

    def test_separation_reaches_seven_days_beyond_the_hull_and_no_further(self):
        m = mention(lo=40, hi=100)
        near = lambda n: mp.decide(m, [m, coded('c1', 'ph', 42), coded('c2', 'ph', n)], CATALOGUE)['status']  # noqa: E731
        self.assertEqual((near(35), near(34)), ('not_separated', 'timed'))                 # 7 days from the hull, and 8

    def test_f1_a_free_text_only_episode_before_the_coded_one_is_the_documented_violation(self):
        """The letter's finding is an episode no record holds, ten days before a coded one. The rule links it to the coded
        episode (wrongly): the premise (every episode coded) is false, and the label says so. The mistiming is real and counted by
        the measurement (an attributed miss), never hidden."""
        d = decide([coded('c1', 'ph', 60)])
        true_day = day(50)
        self.assertEqual(d['status'], 'timed')
        self.assertFalse(d['start'][0] <= true_day <= d['start'][1])      # the timed range excludes the true episode: a miss

    def test_equal_concept_only_no_ancestor_or_descendant_tier(self):
        self.assertEqual(decide([coded('c1', 'ph_child', 60)])['status'], 'nil')
        self.assertEqual(decide([coded('c1', 'ph2', 60)])['status'], 'nil')

    def test_the_four_target_kinds_and_nothing_else(self):
        for kind in mp.TARGETS:
            self.assertEqual(decide([coded('c1', 'ph', 60, kind=kind)])['status'], 'timed', kind)
        for kind in ('medication_exposure', 'measurement', 'genetic_result', 'mention'):
            self.assertEqual(decide([coded('c1', 'ph', 60, kind=kind)])['status'], 'nil', kind)

    def test_other_kinds_are_not_supported_and_untouched(self):
        for concept in ('asm', 'dx', 'gene:G'):
            m = mention(concept)
            d = mp.decide(m, [m, coded('c1', concept, 60)], CATALOGUE)
            self.assertEqual((d['status'], d['timed']), ('unsupported', False), concept)

    def test_targets_equal_the_linkers_phenotype_targets(self):
        self.assertEqual(mp.TARGETS, lk.TARGETS['phenotype'])
        self.assertEqual(mp.SEPARATION, 7 * DAY)

    def test_the_mention_is_given_its_own_evidence_and_only_narrows(self):
        m = mention()
        patient = {'patient_id': 'P1', 'events': [coded('c1', 'ph', 60), m, coded('c9', 'asm', 10, kind='medication_exposure'),
                                                   mention('asm', 0, 100, 'letters/N1#m1')]}
        counts = {}
        out = mp.premise_patient(patient, CATALOGUE, counts)
        self.assertEqual([e['event_id'] for e in out['events']], [e['event_id'] for e in patient['events']])
        got = out['events'][1]
        self.assertEqual(got['start'], [day(60), day(100)])
        self.assertTrue(mp.inside(got['start'], m['start']))
        self.assertEqual(got['evidence']['premise'], {'rule': mp.RULE, 'premise': mp.PREMISE, 'targets': ['c1'], 'candidates': 1})
        self.assertEqual(got['evidence']['record_id'], 'N1')
        self.assertEqual(out['events'][0], patient['events'][0])
        self.assertEqual(out['events'][3], patient['events'][3])                  # a medication mention: unchanged
        self.assertEqual(counts, {'timed': 1, 'timed_ph': 1})
        self.assertEqual(patient['events'][1]['start'], [day(0), day(100)])       # the input is not edited

    def test_an_unknown_rule_is_refused(self):
        with self.assertRaises(ValueError):
            mp.premise_patient({'events': []}, CATALOGUE, None, 'phenotype_contained_lower_v1')

    def test_the_provenance_entry_names_the_rule_the_premise_and_its_digest(self):
        entry = mp.mention_premise({'timed': 3})
        self.assertEqual(entry['name'], 'coding_completeness_v1')
        self.assertIn('no earlier than the coded episode', entry['rule'])
        self.assertIn('coding_completeness_v1', entry['premise'])
        self.assertEqual(entry['module'], {'patterns/mention_premise.py': mp.module_sha256()})
        self.assertEqual((entry['separation_days'], entry['counts']), (7, {'timed': 3}))
        self.assertNotEqual(mp.mention_premise({}, mp.RULE_TWOSIDED)['rule'], entry['rule'])


class DefectTests(unittest.TestCase):
    """Each planted defect changes a result, and `_DEFECT` is None in a real run."""

    def run_with(self, defect, events, concept='ph', rng=(40, 100)):
        m = mention(concept, *rng)
        mp._DEFECT = defect
        try:
            return mp.premise_patient({'events': [*events, m]}, CATALOGUE)['events'][-1]['start']
        finally:
            mp._DEFECT = None

    def normal(self, events, concept='ph', rng=(40, 100)):
        m = mention(concept, *rng)
        return mp.premise_patient({'events': [*events, m]}, CATALOGUE)['events'][-1]['start']

    def test_each_defect_moves_a_result(self):
        cases = {
            'meets_not_inside': [coded('c1', 'ph', 95, 120)],
            'no_separation': [coded('c1', 'ph', 42), coded('c2', 'ph', 36)],
            'compatible_tier': [coded('c1', 'ph_child', 60)],
            'nearest_not_unique': [coded('c1', 'ph', 40), coded('c2', 'ph', 70)],
            'wrong_target': [coded('c1', 'ph2', 60)],
            'touches_linked': [coded('c1', 'asm', 60, kind='medication_exposure')],
        }
        self.assertEqual(set(cases), set(mp.DEFECTS))
        for defect, events in cases.items():
            concept = 'asm' if defect == 'touches_linked' else 'ph'
            with mock.patch.object(si, 'ancestor_closure', lambda c: {'ph_child': ['ph']}):
                moved = self.run_with(defect, events, concept)
            self.assertNotEqual(moved, self.normal(events, concept), defect)
        self.assertIsNone(mp._DEFECT)


class TruthFreeTests(unittest.TestCase):
    @staticmethod
    def names(path):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        out = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        out |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        out |= {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)}
        out |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and len(n.value) < 40 and ' ' not in n.value}
        return tree, out

    def test_the_module_names_no_truth_or_annotation_field_and_imports_no_linker_or_layer(self):
        tree, names = self.names(ROOT / 'patterns/mention_premise.py')
        for word in BANNED:
            self.assertNotIn(word, names, f'mention_premise.py names {word}')
        self.assertFalse(names & (BANNED_NAMES - {'compile'}))
        imported = {a.name.split('.')[-1] for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names}
        imported |= {(n.module or '').split('.')[-1] for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
        imported |= {a.name for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) for a in n.names}
        self.assertFalse(imported & {'mention_link', 'mention_layer', 'synthetic_mentions', 'e0_measure', 'tools'})

    def test_the_only_keys_it_reads_from_an_event_are_converted_event_fields(self):
        tree = ast.parse((ROOT / 'patterns/mention_premise.py').read_text(encoding='utf-8'))
        keys = {n.slice.value for n in ast.walk(tree) if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)
                and isinstance(n.slice.value, str) and isinstance(n.value, ast.Name) and n.value.id in ('event', 'e', 'a', 'b', 'converted')}
        self.assertLessEqual(keys, {'kind', 'concepts', 'start', 'event_id', 'evidence', 'events'})
        self.assertIn('start', keys)

    def test_the_output_is_unchanged_when_the_truth_is_deleted_and_the_records_shuffled(self):
        cohort = _STATE['cohort']
        stripped = json.loads(json.dumps(cohort))
        for patient in stripped['patients']:
            patient.pop('truth', None)
            patient['quality'] = []
            for record in patient['records']:
                record.pop('truth_event_id', None)
                for m in record.get('mentions', []):
                    for key in ('truth_event_id', 'time_expression', 'historical'):
                        m.pop(key, None)
        shuffled = json.loads(json.dumps(stripped))
        rng = random.Random(7)
        for patient in shuffled['patients']:
            rng.shuffle(patient['records'])

        def run(c):
            linked = lk.iter_patients(c, {}, 'at_or_before_letter', True, gc, {}, None, 'linked_v1', {})
            out = [mp.premise_patient(p, c['concepts']) for p in linked]
            return ml.canonical([[p['patient_id'], sorted(json.dumps(e, sort_keys=True) for e in p['events'])] for p in out])   # the events as a set
        base = run(cohort)
        self.assertEqual(base, run(stripped))
        self.assertEqual(base, run(shuffled))

    def test_on_a_cohort_it_times_mentions_only_narrows_and_leaves_other_kinds(self):
        cohort = _STATE['cohort']
        catalogue = cohort['concepts']
        counts = {}
        changed = 0
        for linked in lk.iter_patients(cohort, {}, 'at_or_before_letter', True, gc, {}, None, 'linked_v1', {}):
            out = mp.premise_patient(linked, catalogue, counts)
            self.assertEqual([e['event_id'] for e in out['events']], [e['event_id'] for e in linked['events']])
            for before, after in zip(linked['events'], out['events']):
                if before == after:
                    continue
                changed += 1
                self.assertEqual(before['kind'], 'mention')
                self.assertEqual(catalogue[before['concepts'][0]]['kind'], 'phenotype')
                self.assertTrue(mp.inside(after['start'], before['start']))
                self.assertEqual(after['start'][1], before['start'][1])           # one-sided: the letter stays the upper bound
                self.assertIn('premise', after['evidence'])
        self.assertGreater(changed, 50)
        self.assertEqual(counts['timed'], changed)
        for status in ('nil', 'ambiguous'):
            self.assertGreater(counts[status], 0)


def setUpModule():
    with tempfile.TemporaryDirectory(prefix='e5b-cohort-') as tmp:
        subprocess.run([sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', f'{tmp}/cohort.json'], check=True,
                       capture_output=True, cwd=ROOT)
        _STATE['cohort'] = json.loads(Path(f'{tmp}/cohort.json').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
