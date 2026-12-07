"""E1d's tool (`tools/e1d_evaluate.py`): the substitution, the exclusions, the scoring of the extractor, the normaliser and the
linker against the key, the set-aside rule, the decisions and rules, the behavioural truth-free check (shown able to fail),
that a development run never opens a held-out letter, the digests, the structure and the artifacts.

The fixtures are INVENTED: a generated cohort (seed 6401, the generator's synthetic patients) and five short letters per
patient written here, with a key built from the cohort's own truth events. No challenge letter, annotation or key is used."""
from __future__ import annotations

import copy
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1d_evaluate as d  # noqa: E402
import e3_evaluate as e3  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402

SEED = 6401
PATIENT = 'C003'


def dmy(day):
    return day.strftime('%d-%m-%Y')


def build_fixture(cohort, label='G01', language='en', set_name='gpt'):
    """(key patient, {visit: letter}) for one patient of the cohort: invented English letters whose dates come from the
    patient's own truth events (an explicit date, which `normalised_v1` reads)."""
    patient = [p for p in cohort['patients'] if p['patient_id'] == PATIENT][0]
    birth = dt.date.fromisoformat(patient['birth_date'][:10])
    events = {e['event_id']: e for e in patient['truth']['events']}
    meds = [e for e in patient['truth']['events'] if e['kind'] == 'medication']
    start, stopped = meds[0], [e for e in meds if e.get('end_day') is not None][0]
    pheno = sorted((e for e in patient['truth']['events'] if e['kind'] == 'phenotype'), key=lambda e: e['day'])[0]
    notes = sorted((r for r in patient['records'] if r['kind'] == 'note'), key=lambda r: r['occurred']['earliest'])[-5:]
    label_of = lambda e: cohort['concepts'][e['concept']]['label']  # noqa: E731
    on = lambda e, field='day': birth + dt.timedelta(days=e[field])  # noqa: E731
    key_events = {
        'E01': {'truth_event_id': None, 'which': 'family', 'date': birth.isoformat(), 'family': True,
                'label': 'Maternal aunt has epilepsy'},
        'E02': {'truth_event_id': pheno['event_id'], 'which': 'event', 'date': on(pheno).isoformat(), 'family': False,
                'label': 'x'},
        'E03': {'truth_event_id': start['event_id'], 'which': 'start', 'date': on(start).isoformat(), 'family': False,
                'label': 'x'},
        'E04': {'truth_event_id': stopped['event_id'], 'which': 'stop', 'date': on(stopped, 'end_day').isoformat(),
                'family': False, 'label': 'x'}}
    visits, letters = {}, {}
    for i, note in enumerate(notes, 1):
        date = dt.date.fromisoformat(note['occurred']['earliest'][:10])
        assert (date - birth).days > max(stopped['end_day'], start['day'], pheno['day'])
        visits[f'V{i}'] = {'date': date.isoformat(), 'note_record_id': note['record_id']}
        s1 = f"{label_of(start)} was started on {dmy(on(start))}."
        s2 = f"She had a {label_of(pheno).lower()} on {dmy(on(pheno))}."
        s3 = f"{label_of(stopped)} was stopped on {dmy(on(stopped, 'end_day'))}."
        text = (f"{dmy(date)}\nDear GP,\nI saw this girl today. {s1} {s2} {s3} Her maternal aunt has epilepsy. "
                f"She is alert and cheerful. No regression was noted. Another seizure is possible.\nYours sincerely")

        def at(span, occurrence=1, **kw):
            return {'span': span, 'occurrence': occurrence, 'event_id': kw.pop('event_id'), 'assertion': kw.pop('assertion', 'present'),
                    'experiencer': kw.pop('experiencer', 'patient'), 'time_phrase': kw.pop('time_phrase', None), **kw}
        letters[f'V{i}'] = {
            'set': set_name, 'patient': label, 'visit': f'V{i}', 'visit_date': date.isoformat(), 'language': language,
            'letter_text': text, 'annotations': [
                at(label_of(start), event_id='E03', time_phrase=f'on {dmy(on(start))}'),
                at(label_of(pheno).lower(), event_id='E02', time_phrase=f'on {dmy(on(pheno))}'),
                at(label_of(stopped), event_id='E04', time_phrase=f"on {dmy(on(stopped, 'end_day'))}"),
                at('maternal aunt has epilepsy', event_id='E01', experiencer='family'),
                at('alert and cheerful', event_id='routine'),
                at('No regression', event_id='not_in_timeline', assertion='absent'),
                at('Another seizure is possible', event_id='not_in_timeline', assertion='possible')]}
    return {'seed': SEED, 'patient_id': PATIENT, 'language': language, 'birth_date': birth.isoformat(), 'events': key_events,
            'visits': visits}, letters


def write_set(root, name, key_patients, letters_by_label, only=None):
    """Lay a fixture set out as the real one is (key, frozen letters, frozen list). `only` limits the letter files written."""
    spec = d.SETS[name]
    (root / spec['dir']).mkdir(parents=True, exist_ok=True)
    key = {'set': name, 'seeds': [SEED], 'patients': key_patients}
    (root / spec['key']).write_text(json.dumps(key), encoding='utf-8')
    lines = []
    for label, letters in letters_by_label.items():
        for visit, letter in letters.items():
            data = json.dumps(letter).encode('utf-8')
            file = f'{name}-{label}-{visit}.json'
            if only is None or label in only:
                (root / spec['dir'] / file).write_bytes(data)
            lines.append(f'{hashlib.sha256(data).hexdigest()}  {file}')
    (root / spec['list']).write_text('\n'.join(lines) + '\n', encoding='utf-8')


class Fixture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e1d-test-')
        cls.cohort = e0.generate(SEED, Path(cls.tmp.name) / 'c.json')
        cls.kp, cls.letters = build_fixture(cls.cohort)
        cls.root = Path(cls.tmp.name) / 'letters'
        write_set(cls.root, 'gpt', {'G01': cls.kp}, {'G01': cls.letters})
        cls.case = d.build_cases(cls.root, 'gpt', ['G01'], cls.tmp.name)[0]
        cls.result = d.run_case(cls.case)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()


class SubstitutionTests(Fixture):
    def test_the_five_letters_replace_the_notes_and_nothing_else_of_the_records_changes(self):
        patient = self.case.cohort['patients'][0]
        original = {r['record_id']: r for p in self.cohort['patients'] if p['patient_id'] == PATIENT for r in p['records']}
        notes = [r for r in patient['records'] if r['kind'] == 'note']
        self.assertEqual(sorted(r['record_id'] for r in notes), sorted(v['note_record_id'] for v in self.kp['visits'].values()))
        for r in patient['records']:
            if r['kind'] != 'note':
                self.assertEqual(r, original[r['record_id']])
        for visit, vis in self.kp['visits'].items():
            r = [x for x in notes if x['record_id'] == vis['note_record_id']][0]
            self.assertEqual(r['text'], self.letters[visit]['letter_text'])
            self.assertNotEqual(r['text'], original[r['record_id']]['text'])
            self.assertEqual(r['occurred'], original[r['record_id']]['occurred'])
        self.assertEqual(len(self.case.cohort['patients']), 1)
        self.assertEqual(patient['quality'], [])

    def test_keeping_the_other_notes_is_an_option_and_the_default_drops_them(self):
        kept, _ = d.substitute(self.cohort, 'G01', self.kp, self.letters, keep_other_notes=True)
        count = lambda c: sum(1 for r in c['patients'][0]['records'] if r['kind'] == 'note')  # noqa: E731
        self.assertGreater(count(kept), 5)
        self.assertEqual(count(self.case.cohort), 5)

    def test_the_generated_cohort_is_not_changed(self):
        before = e0.generate(SEED, Path(self.tmp.name) / 'again.json')
        self.assertEqual(json.dumps(before, sort_keys=True), json.dumps(self.cohort, sort_keys=True))

    def test_gold_mentions_take_the_truth_events_concepts_and_the_family_rows_label_concept(self):
        meta = next(iter(self.case.meta.values()))
        concepts = [m['concept'] for m in meta['mentions']]
        truth = {e['event_id']: e for e in self.case.cohort['patients'][0]['truth']['events']}
        self.assertEqual(sorted(concepts), sorted([truth[self.kp['events'][e]['truth_event_id']]['concept']
                                                   for e in ('E02', 'E03', 'E04')] + ['epilepsy']))
        family = [m for m in meta['mentions'] if m['family_row']]
        self.assertEqual([(m['concept'], m['experiencer'], m['day'], m['truth_event_id']) for m in family],
                         [('epilepsy', 'family', None, None)])
        self.assertEqual({m['which'] for m in meta['mentions'] if not m['family_row']}, {'event', 'start', 'stop'})

    def test_routine_and_not_in_timeline_annotations_are_unconcepted_and_not_in_the_layer(self):
        meta = next(iter(self.case.meta.values()))
        self.assertEqual(sorted(u['category'] for u in meta['unconcepted']), ['not_in_timeline', 'not_in_timeline', 'routine'])
        gold = d.gold_layer(self.case.cohort)
        self.assertEqual(gold['header']['kind'], 'gold')
        self.assertEqual(gold['header']['mention_count'], 5 * 4)
        ml.check_layer(self.case.cohort, gold)

    def test_an_anaphor_annotation_is_set_aside_and_a_plural_one_is_kept_flagged(self):
        letters = copy.deepcopy(self.letters)
        letters['V1']['annotations'].append({'span': 'She is', 'occurrence': 1, 'event_id': 'E03', 'assertion': 'present',
                                             'experiencer': 'patient', 'time_phrase': None, 'anaphor': True})
        letters['V2']['annotations'][1]['plural'] = True
        cohort, meta = d.substitute(self.cohort, 'G01', self.kp, letters)
        first, second = (meta[self.kp['visits'][v]['note_record_id']] for v in ('V1', 'V2'))
        self.assertEqual([a['category'] for a in first['anaphor']], ['anaphor'])
        self.assertEqual(len(first['mentions']), 4)
        self.assertEqual(sum(m['plural'] for m in second['mentions']), 1)

    def test_disagreements_are_refused_by_name(self):
        def refused(code, kp=None, letters=None, cohort=None):
            with self.assertRaises(ValueError) as caught:
                d.substitute(cohort or self.cohort, 'G01', kp or self.kp, letters or self.letters)
            self.assertTrue(str(caught.exception).startswith(code), str(caught.exception))
        kp = copy.deepcopy(self.kp)
        kp['birth_date'] = '2001-01-01'
        refused('BIRTH_DATE', kp=kp)
        kp = copy.deepcopy(self.kp)
        kp['visits']['V1']['date'] = '2001-01-01'
        refused('VISIT_DATE', kp=kp)
        kp = copy.deepcopy(self.kp)
        kp['visits']['V1']['note_record_id'] = 'nope'
        refused('NOTE_MISSING', kp=kp)
        kp = copy.deepcopy(self.kp)
        kp['events']['E02']['truth_event_id'] = 'nope'
        refused('TRUTH_EVENT_MISSING', kp=kp)
        kp = copy.deepcopy(self.kp)
        kp['events']['E01']['label'] = 'Uncle has a rare thing'
        refused('UNMAPPED_FAMILY_LABEL', kp=kp)
        letters = copy.deepcopy(self.letters)
        letters['V1']['annotations'][0]['span'] = 'not in the letter'
        refused('SPAN_NOT_FOUND', letters=letters)
        letters = copy.deepcopy(self.letters)
        letters['V1']['visit'] = 'V2'
        refused('LETTER_IDENTITY', letters=letters)
        refused('PATIENT_MISSING', kp={**self.kp, 'patient_id': 'C999'})

    def test_every_family_label_of_the_table_names_a_catalogue_concept_or_none(self):
        for label, concept in d.FAMILY_CONCEPT.items():
            self.assertTrue(concept is None or concept in self.cohort['concepts'], label)

    def test_the_family_table_follows_from_its_stated_rule(self):
        derived = {label: d.derive_family_concept(label, self.cohort['concepts']) for label in d.FAMILY_CONCEPT}
        self.assertEqual(derived, d.FAMILY_CONCEPT)
        self.assertIsNone(d.derive_family_concept('Maternal cousin had epilepsy with febrile seizures', self.cohort['concepts']))

    def test_every_family_label_of_both_keys_is_in_the_table(self):
        found = False
        for name, spec in d.SETS.items():
            path = d.LETTERS / spec['key']
            if not path.is_file():
                continue
            found = True
            key = json.loads(path.read_text(encoding='utf-8'))
            labels = {e['label'] for p in key['patients'].values() for e in p['events'].values() if e['truth_event_id'] is None}
            self.assertTrue(labels and labels <= set(d.FAMILY_CONCEPT), (name, sorted(labels - set(d.FAMILY_CONCEPT))))
        if not found:
            self.skipTest('the keys are outside the repository and not present here')

    def test_the_reference_day_is_the_truth_events_day_for_every_which(self):
        meta = next(iter(self.case.meta.values()))
        truth = {e['event_id']: e for e in self.case.cohort['patients'][0]['truth']['events']}
        for m in meta['mentions']:
            if not m['family_row']:
                self.assertEqual(m['day'], truth[m['truth_event_id']]['day'])
        stop = [m for m in meta['mentions'] if m['which'] == 'stop'][0]
        self.assertEqual(stop['alt_day'], truth[stop['truth_event_id']]['end_day'])
        self.assertNotEqual(stop['alt_day'], stop['day'])
        self.assertEqual(set(d.REFERENCE_FIELD.values()), {'day'})


class LoadingTests(Fixture):
    def test_a_letter_that_is_not_the_frozen_one_is_refused(self):
        root = Path(self.tmp.name) / 'tampered'
        write_set(root, 'gpt', {'G01': self.kp}, {'G01': self.letters})
        file = root / d.SETS['gpt']['dir'] / 'gpt-G01-V2.json'
        file.write_bytes(file.read_bytes() + b' ')
        with self.assertRaises(ValueError) as caught:
            d.load_set(root, 'gpt')
        self.assertEqual(str(caught.exception), 'LETTER_DIGEST:gpt-G01-V2.json')

    def test_the_set_digests_record_the_key_the_list_and_every_letter(self):
        got = d.set_digests(self.root, 'gpt')
        self.assertEqual(sorted(got['letters_sha256']), [f'gpt-G01-V{i}' for i in range(1, 6)])
        self.assertTrue(got['matches_frozen_list'])
        # the letters live outside the repository: no key of the digest map may read as a repository binding to the
        # provenance gate (bare `gpt-G01-V1.json` keys did, 90 stale once the report was tracked)
        import check_report_provenance as crp
        self.assertEqual(crp.artifact_maps(got, []), [])
        self.assertFalse(any(crp.repository_path(k) for k in got['letters_sha256']))
        self.assertEqual(got['key_sha256'], hashlib.sha256((self.root / 'key-gpt.json').read_bytes()).hexdigest())

    def test_find_nth_counts_non_overlapping_occurrences(self):
        self.assertEqual(d.find_nth('aaaa', 'aa', 2), 2)
        self.assertEqual(d.find_nth('aaaa', 'aa', 3), -1)
        self.assertEqual(d.find_nth('abc abc', 'abc', 2), 4)


class ExtractorTests(Fixture):
    def test_the_extractor_reads_the_invented_letters(self):
        x = self.result['extraction']
        self.assertGreater(x['counts']['gold'], 0)
        self.assertGreater(x['counts']['tp'], 0)
        self.assertEqual(x['counts']['notes'], 5)

    def test_a_mention_that_sits_only_on_an_unconcepted_span_is_set_aside_and_counted(self):
        letters = copy.deepcopy(self.letters)
        text = letters['V1']['letter_text']
        # An extracted mention (the extractor reads the medicine's name) that the annotation calls routine, with a
        # contradicting assertion: it is set aside from the scoring and counted against the annotation.
        name = d.find_nth(text, self.cohort['concepts'][self.case.meta[self.kp['visits']['V1']['note_record_id']]
                                                        ['mentions'][0]['concept']]['label'], 1)
        self.assertGreaterEqual(name, 0)
        letters['V1']['annotations'][0] = {'span': text[name:name + 8], 'occurrence': 1, 'event_id': 'routine',
                                           'assertion': 'hypothetical', 'experiencer': 'patient', 'time_phrase': None}
        cohort, meta = d.substitute(self.cohort, 'G01', self.kp, letters)
        case = d.Case('gpt', 'G01', 'en', cohort, meta, set(meta))
        _, scoring, aside = d.extractor_layer(case)
        self.assertGreaterEqual(aside['set_aside_routine'], 1)
        self.assertGreaterEqual(aside['set_aside_present_patient_against_annotation'], 1)
        self.assertGreaterEqual(aside['against_routine_hypothetical_patient'], 1)
        result = d.extraction_figures(case, _, scoring, aside)
        self.assertEqual(result['set_aside'], dict(sorted(aside.items())))
        figures = d.combined_rule4(result)
        self.assertGreater(figures['share_counting_the_set_aside'], figures['e1b2_definition_share'] or 0)

    def test_the_scoring_layer_is_a_checked_extracted_layer_of_the_same_cohort(self):
        layer, scoring, _ = d.extractor_layer(self.case)
        ml.check_layer(self.case.cohort, scoring)
        self.assertEqual(scoring['header']['kind'], 'extracted')
        self.assertEqual(scoring['header']['extractor'], layer['header']['extractor'])


class NormaliserTests(Fixture):
    def rows(self, case=None):
        case = case or self.case
        _, scoring, _ = d.extractor_layer(case)
        return d.time_rows(case, scoring)

    def test_explicit_dates_are_read_and_the_keys_day_falls_inside_and_a_stop_is_left_to_the_clause_cue(self):
        rows = [r for r in self.rows() if r['arm'] == 'gt']
        self.assertEqual(len(rows), 5 * 3)
        timed = [r for r in rows if r['which'] != 'stop']
        self.assertTrue(all(r['narrowed'] and r['rule'] == 'date' and not r['miss'] and r['width_days'] <= 1 for r in timed))
        # `normalised_v1` does not time a mention followed by "was stopped" (the clause's date is the stop, not the finding)
        stops = [r for r in rows if r['which'] == 'stop']
        self.assertTrue(all(not r['narrowed'] and r['rule'] == 'stop_cue' and not r['miss'] for r in stops))
        self.assertGreater(len([r for r in self.rows() if r['arm'] == 'xt']), 0)

    def test_a_wrong_day_in_the_key_is_a_listed_miss_with_its_attribution(self):
        case = copy.deepcopy(self.case)
        meta = next(iter(case.meta.values()))
        target = [m for m in meta['mentions'] if m['which'] == 'start'][0]
        target['day'] += 40
        rows = [r for r in self.rows(case) if r['arm'] == 'gt' and r['miss']]
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]['which'], rows[0]['rule'], rows[0]['language']), ('start', 'date', 'en'))
        self.assertAlmostEqual(abs(rows[0]['days_outside']), 40, delta=1)
        summary = d.summarise_time(rows and self.rows(case))
        self.assertEqual(summary['gt']['misses'], 1)
        self.assertEqual(summary['gt']['misses_by_rule'], {'date': 1})
        self.assertEqual(summary['gt']['miss_list'][0]['time_phrase'], target['time_phrase'])
        self.assertLessEqual(len(summary['gt']['miss_list'][0]['span']), d.SPAN_SHOWN)

    def with_month_names(self, cue):
        import re
        letters = copy.deepcopy(self.letters)
        months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October',
                  'November', 'December']
        for letter in letters.values():
            # A month name is not one of `normalised_v1`'s formats; `cue` keeps or drops the "was started" wording.
            letter['letter_text'] = re.sub(r'on (\d\d)-(\d\d)-(\d{4})', lambda m: f'in {months[int(m[2]) - 1]} {m[3]}',
                                           letter['letter_text'])
            if not cue:
                letter['letter_text'] = letter['letter_text'].replace(' was started ', ' began ')
        cohort, meta = d.substitute(self.cohort, 'G01', self.kp, letters)
        return d.Case('gpt', 'G01', 'en', cohort, meta, set(meta))

    def test_a_date_the_normaliser_does_not_read_is_a_fallback_and_not_a_miss(self):
        rows = [r for r in self.rows(self.with_month_names(cue=False)) if r['arm'] == 'gt' and r['which'] != 'stop']
        self.assertTrue(rows and not any(r['narrowed'] or r['miss'] for r in rows))
        self.assertEqual({r['rule'] for r in rows}, {'no_expression'})

    def test_a_start_cue_beside_a_date_the_reader_does_not_parse_is_a_listed_miss_of_its_rule(self):
        # The pre-registered danger: "was started in <month year>" has a cue and no readable expression, so the normaliser
        # says "since the previous letter", which excludes a start that was earlier.
        rows = [r for r in self.rows(self.with_month_names(cue=True)) if r['arm'] == 'gt' and r['which'] == 'start']
        misses = [r for r in rows if r['miss']]
        self.assertEqual({r['visit'] for r in misses}, {'V2', 'V3', 'V4', 'V5'})
        self.assertEqual({r['rule'] for r in misses}, {'since_previous_letter'})
        self.assertEqual([r['rule'] for r in rows if r['visit'] == 'V1'], ['no_previous_letter'])
        summary = d.summarise_time(rows)
        self.assertEqual(summary['gt']['misses_by_rule'], {'since_previous_letter': 4})

    def test_only_present_patient_mentions_with_a_truth_day_are_timed(self):
        meta = next(iter(self.case.meta.values()))
        self.assertEqual([m['concept'] for m in meta['mentions'] if not d.eligible_for_timing(m)], ['epilepsy'])


class LinkerTests(Fixture):
    def test_gold_mentions_with_exact_dates_link_to_their_orders_and_are_timed_soundly(self):
        for timing in d.TIMINGS:
            out, lists, _ = self.result['links'][timing]
            self.assertGreater(out['mentions'], 0)
            # Ruled reference (S1): the truth event's `day`, so a stop mention timed to its order's start is sound.
            self.assertEqual(out['misses'], 0, lists['misses'])
            self.assertEqual(out['wrong_timed'], 0)
            # the alternative reading (the stop's end day) is a diagnostic: every stop is a miss under it
            self.assertEqual((out['alt_timed_stop'], out['alt_misses_stop']), (5, 5))
            self.assertEqual(out['timed_pure'], out['timed'])
        out = self.result['links'][d.TIMINGS[0]][0]
        self.assertGreater(out['timed_medication'], 0)

    def test_a_wrong_truth_event_makes_a_timed_link_wrong_and_a_wrong_day_a_timing_miss(self):
        case = copy.deepcopy(self.case)
        meta = next(iter(case.meta.values()))
        med = [m for m in meta['mentions'] if m['which'] == 'start'][0]
        other = [m for m in meta['mentions'] if m['which'] == 'stop'][0]['truth_event_id']
        med['truth_event_id'] = other
        gold = d.gold_layer(case.cohort)
        out, lists, _ = d.link_scores(case, sm_norm(), gold)
        self.assertGreaterEqual(out['wrong_timed'], 1)
        self.assertEqual(lists['wrong_timed'][0]['which'], 'start')
        case = copy.deepcopy(self.case)
        meta = next(iter(case.meta.values()))
        [m for m in meta['mentions'] if m['which'] == 'start'][0]['day'] += 60
        out, lists, _ = d.link_scores(case, sm_norm(), d.gold_layer(case.cohort))
        self.assertGreaterEqual(out['misses'], 1)
        self.assertEqual(lists['misses'][0]['which'], 'start')

    def test_plural_and_family_and_unscorable_mentions_are_left_out_by_name(self):
        case = copy.deepcopy(self.case)
        next(iter(case.meta.values()))['mentions'][0]['plural'] = True
        out, _, _ = d.link_scores(case, sm_norm(), d.gold_layer(case.cohort))
        self.assertEqual(out['excluded_plural'], 1)

    def test_the_summary_reads_e3as_counter_keys(self):
        summary = d.link_summary([self.result['links'][sm_norm()]])
        self.assertEqual(summary['timed_link_accuracy'], 1.0)
        self.assertEqual(summary['accuracy']['medication']['wrong'], 0)
        self.assertEqual(summary['timing_misses'], 0)
        self.assertEqual(summary['pooled']['alt_misses_stop'], 5)


def sm_norm():
    return d.sm.NORMALISED


class TruthFreeTests(Fixture):
    def test_the_deletion_test_passes_for_the_extractor_and_the_linker(self):
        checks = self.result['checks']['truth_free']
        self.assertEqual(checks['checked'], 1)
        self.assertEqual(checks['differs'], {'extractor': 0, 'linker_normalised_v1': 0, 'linker_at_or_before_letter': 0})

    def test_a_planted_reader_of_the_truth_is_caught(self):
        real = d.xm2.extract_layer

        def leaky(cohort, extractor=None):
            layer = real(cohort, extractor)
            if 'truth' in cohort['patients'][0]:      # a planted dependence on the generator's truth
                layer = {**layer, 'layer_sha256': '0' * 64}
            return layer
        d.xm2.extract_layer = leaky
        try:
            checks = d.truth_free_checks(self.case, leaky(self.case.cohort), d.gold_layer(self.case.cohort))
        finally:
            d.xm2.extract_layer = real
        self.assertEqual(checks['differs']['extractor'], 1)

    def test_the_layer_is_the_source_of_the_mentions(self):
        got = self.result['checks']['layer_is_read']
        self.assertGreater(got['gold_mention_events'], 0)
        self.assertEqual(got['empty_layer_mention_events'], 0)

    def test_the_tool_reads_mentions_only_through_the_layer_path(self):
        text = (ROOT / 'tools/e1d_evaluate.py').read_text(encoding='utf-8')
        for forbidden in ('sm.convert_patient', 'si.convert_patient', 'sm.iter_patients', 'e3.score_cohort', 'si.iter_patients'):
            self.assertNotIn(forbidden, text)
        self.assertIn('ml.iter_patients(cohort, {}, timing, False, si, {}, layer)', text)


class PartTests(Fixture):
    def test_a_part_pools_cases_and_languages_and_records_the_checks(self):
        part = d.part([self.result])
        self.assertEqual(set(part) - {'all', 'en', 'per_patient', 'checks'}, set())
        self.assertEqual(part['all']['cases'], ['G01'])
        self.assertEqual(part['checks']['truth_free_differs'], 0)
        a = part['all']
        self.assertEqual(a['normaliser']['gt']['scored'], 15)
        self.assertEqual(a['normaliser']['gt']['misses'], 0)
        self.assertEqual(a['gold_mentions'], 20)
        self.assertEqual(a['unconcepted'], {'not_in_timeline': 10, 'routine': 5})
        self.assertIn('rule4_combined', a['extractor'])
        self.assertEqual(d.rules_met({'x': part})['x']['met'], True)

    def test_the_lower_bounds_fail_when_nothing_is_scored(self):
        part = copy.deepcopy(d.part([self.result]))
        part['all']['normaliser']['gt']['scored'] = 0
        self.assertFalse(d.rules_met({'x': part})['x']['lower_bounds'])
        part = copy.deepcopy(d.part([self.result]))
        part['en']['gold_mentions'] = 0
        self.assertFalse(d.rules_met({'x': part})['x']['met'])

    def test_the_decisions_are_the_pre_registered_ones(self):
        part = d.part([self.result])
        got = d.decisions({'all': part['all']})
        self.assertEqual(got['D-norm']['gt_misses'], 0)
        # every gold mention here carries an explicit date, so the non-vacuity floor is the only thing that can fail
        self.assertEqual(got['D-norm']['eligible_for_a_default_switch_increment'],
                         got['D-norm']['gt_narrowed'] >= d.D_NORM_MIN_NARROWED)
        for t in d.TIMINGS:
            self.assertIn('holds', got['D-link'][t])
        self.assertEqual(got['D-extract']['bar_recall'], 0.90)
        self.assertEqual(got['D-extract']['bar_false_present_patient_share'], 0.01)
        broken = copy.deepcopy(part['all'])
        broken['normaliser']['gt']['misses'] = 1
        self.assertFalse(d.decisions({'all': broken})['D-norm']['eligible_for_a_default_switch_increment'])
        broken = copy.deepcopy(part['all'])
        broken['linker'][d.TIMINGS[0]]['timing_misses'] = 1
        self.assertFalse(d.decisions({'all': broken})['D-link']['eligible_for_a_default_switch_increment'])
        broken = copy.deepcopy(part['all'])
        broken['linker'][d.TIMINGS[0]]['timed_link_accuracy'] = 0.98
        self.assertFalse(d.decisions({'all': broken})['D-link'][d.TIMINGS[0]]['holds'])


class DevelopmentRunTests(unittest.TestCase):
    """The held-out patients' letters are never opened by a development run (here: their files do not exist)."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e1d-dev-')
        cls.cohort = e0.generate(SEED, Path(cls.tmp.name) / 'c.json')
        cls.root = Path(cls.tmp.name) / 'letters'
        kps, lets = {}, {}
        for label in ('G01', 'G02', 'G04'):
            kps[label], lets[label] = build_fixture(cls.cohort, label)
        write_set(cls.root, 'gpt', kps, lets, only=set(d.DEVELOPMENT_GPT))
        kp, letters = build_fixture(cls.cohort, 'K01', set_name='claude')
        write_set(cls.root, 'claude', {'K01': kp}, {'K01': letters})

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def args(self, **kw):
        class A:
            pass
        a = A()
        a.letters, a.only, a.output = str(self.root), 'development', str(Path(self.tmp.name) / 'out.json')
        a.__dict__.update(kw)
        return a

    def test_a_development_run_never_opens_a_held_out_letter_and_is_reproducible(self):
        self.assertFalse((self.root / d.SETS['gpt']['dir'] / 'gpt-G02-V1.json').exists())
        self.assertEqual(d.ruled(self.args()), 1)      # no ruled part: not met
        first = json.loads(Path(self.args().output).read_text())
        out2 = str(Path(self.tmp.name) / 'out2.json')
        d.ruled(self.args(output=out2))
        self.assertEqual(d.same(type('B', (), {'a': self.args().output, 'b': out2})), 0)
        self.assertEqual(first['only'], 'development')
        self.assertEqual(set(first['results']['development_reported_apart']), {'gpt_development', 'claude_all_development'})
        self.assertEqual(first['results']['ruled'], {})
        self.assertEqual(sorted(first['letter_sets']['gpt']), ['key_sha256'])
        self.assertEqual(sorted(first['letter_sets']['claude']), ['frozen_list_sha256', 'key_sha256', 'letters_sha256',
                                                                  'matches_frozen_list'])
        self.assertFalse(first['met'])
        self.assertEqual(first['development_patients'], {'gpt': ['G01', 'G04'], 'claude': 'all'})

    def test_the_report_holds_no_letter_text(self):
        d.ruled(self.args())
        text = Path(self.args().output).read_text()
        fixture = build_fixture(self.cohort, 'G01')[1]['V1']['letter_text']
        for sentence in fixture.split('. '):
            if len(sentence) > 25:
                self.assertNotIn(sentence, text)
        self.assertEqual(json.loads(text)['contains_patient_level_data'], False)

    def test_the_held_out_labels_are_the_ones_not_in_development(self):
        self.assertEqual(d.heldout_labels(self.root), ['G02'])


class StructureTests(unittest.TestCase):
    def test_no_module_imports_this_tool(self):
        self.assertEqual(sorted(set(d.importers()) - {'tools/e0c_measure.py'}), [])

    def test_the_earlier_importer_checks_are_tripped_only_by_this_tool(self):
        import e1_measure
        import e3_measure
        self.assertEqual(sorted(set(e1_measure.importers()) - {'patterns/mention_link.py', 'tools/e3_measure.py',
                                                                'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                                'tools/e3d_measure.py', 'tools/e0c_measure.py'}), [])
        self.assertEqual(sorted(set(e3_measure.importers()) - {'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                                      'demos/mockups/store_served.py', 'tools/e3d_measure.py',
                                                                      'tools/e0c_measure.py'}), [])
        self.assertEqual(sorted(set(e3.importers()) - {'tools/e3_measure.py', 'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                       'demos/mockups/store_served.py', 'tools/e3d_measure.py',
                                                       'tools/e0c_measure.py'}), [])

    def test_artifacts_exist_and_bind_every_file_of_the_extractor_and_the_linker(self):
        for f in d.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        found = {f.relative_to(ROOT).as_posix() for dirname in ('tools/extraction', 'tools/extraction2')
                 for f in (ROOT / dirname).rglob('*') if f.is_file() and '__pycache__' not in f.parts and f.suffix != '.pyc'}
        self.assertTrue(found <= set(d.ARTIFACTS), sorted(found - set(d.ARTIFACTS)))
        for needed in ('tools/e1d_evaluate.py', 'tools/e1b2_evaluate.py', 'tools/e3_evaluate.py', 'patterns/mention_link.py',
                       'patterns/mention_layer.py', 'patterns/mention_time.py', 'patterns/synthetic_mentions.py',
                       'tools/extraction2/engine2.py', 'tools/extraction2/data/blind_additions_2.json',
                       'tools/extract_mentions2.py', 'tools/e1_truth_strip.py', 'demos/mockups/synthetic/generate.py',
                       'tools/extraction/data/lexicon.json', d.lk.SECTION_FILE):
            self.assertIn(needed, d.ARTIFACTS)

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        base, reason = d.merge_base()
        if base is None:
            self.skipTest(reason)
        # A branch-scope check describes its own increment's branch: once E1d's tool and report are both in the merge base's tree
        # it is merged and the check skips (the convention of E3b and E5a; a record-only merge must not silence it).
        merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                     for f in ('tools/e1d_evaluate.py', d.REPORT))
        if merged:
            self.skipTest('E1d is merged: its tool and its report are in the merge base')
        stray = [f for f in e3.changed_since(base) if f not in d.ALLOWED_CHANGES]
        self.assertEqual(stray, [])

    def test_the_structure_report_is_not_met_without_a_base(self):
        saved = d.merge_base
        d.merge_base = lambda: (None, 'origin/main is not available in this clone')
        try:
            got = d.structure_report()
        finally:
            d.merge_base = saved
        self.assertEqual((got['base'], got['skipped'], got['met']), (None, 'origin/main is not available in this clone', False))

    def test_the_tool_edits_no_earlier_module_and_no_earlier_report_binds_it(self):
        for earlier in ('tools/e1_evaluate.py', 'tools/e1b2_evaluate.py', 'tools/e3_evaluate.py', 'tools/e3_measure.py',
                        'tools/e1_measure.py', 'tools/e5_measure.py', 'patterns/mention_link.py', 'patterns/mention_layer.py',
                        'patterns/mention_time.py', 'tools/extraction/engine.py', 'tools/extraction2/engine2.py'):
            self.assertNotIn(earlier, d.ALLOWED_CHANGES)
        for f in ('patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'tools/test_e1_measure.py',
                  'patterns/test_mention_link.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py',
                  'tools/test_e5_measure.py', 'tools/test_extraction.py'):
            self.assertIn(f, d.ALLOWED_CHANGES)
        # both reports the rules name (the ruled report and the fidelity command's) are allowed changes
        self.assertIn('verification/e1d-challenge-report.json', d.ALLOWED_CHANGES)
        self.assertIn('verification/e1d-fidelity-report.json', d.ALLOWED_CHANGES)

    def test_the_letters_are_not_in_the_repository(self):
        listing = subprocess.run(['git', 'ls-files'], cwd=ROOT, capture_output=True, text=True).stdout.split()
        self.assertEqual([f for f in listing if f.startswith(('frozen/', 'ptm-local')) or 'gpt-G0' in f or 'key-gpt' in f], [])


if __name__ == '__main__':
    os.environ.setdefault('PYTHONHASHSEED', '0')
    unittest.main()
