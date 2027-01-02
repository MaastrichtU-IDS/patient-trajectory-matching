"""D46: the reference for index periods placed without the generator's truth (index_reference.py), on small cohorts.

The page's own windows are compared with this reference on the page's cohort by test_engine_parity.cjs, and on ten more
seeds by `d46_windows.cjs reference` (D46 rule 3)."""
import copy
import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))
import index_reference as ir  # noqa: E402

GRID = 1440
CONCEPTS = {
    'seizure': {'kind': 'phenotype', 'parents': [], 'classes': [], 'codings': [{'system': 'ICD-10', 'code': 'R56.8'}]},
    'febrile_seizure': {'kind': 'phenotype', 'parents': ['seizure'], 'classes': [],
                        'codings': [{'system': 'ICD-10', 'code': 'R56.0'}, {'system': 'HPO', 'code': 'HP:0002373'}]},
    'valproate': {'kind': 'medication', 'parents': [], 'classes': ['antiseizure'], 'codings': [{'system': 'ATC', 'code': 'N03AG01'}]},
    'antiseizure': {'kind': 'drug_class', 'parents': [], 'classes': [], 'codings': []},
    'dravet': {'kind': 'diagnosis', 'parents': [], 'classes': [], 'codings': [{'system': 'ORPHA', 'code': '33069'}]},
}
CODE = {'seizure': ('ICD-10', 'R56.8'), 'febrile_seizure': ('ICD-10', 'R56.0'), 'febrile_registry': ('HPO', 'HP:0002373'),
        'valproate': ('ATC', 'N03AG01'), 'dravet': ('ORPHA', '33069')}
FIRST_FEBRILE = {'start': {'kind': 'event', 'event': 'febrile_seizure', 'which': 'first', 'n': 1, 'offset': 0, 'unit': 'month'},
                 'end': {'kind': 'span', 'amount': 24, 'unit': 'month'}}
SECOND_SEIZURE = {'start': {'kind': 'event', 'event': 'seizure', 'which': 'nth', 'n': 2, 'offset': 0, 'unit': 'month'},
                  'end': {'kind': 'span', 'amount': 1, 'unit': 'month'}}
SECOND_VALPROATE = {'start': {'kind': 'event', 'event': 'valproate', 'which': 'nth', 'n': 2, 'offset': 0, 'unit': 'month'},
                    'end': {'kind': 'span', 'amount': 1, 'unit': 'month'}}


def record(rid, kind, code, earliest, latest, precision, source='ehr', **extra):
    system, value = CODE[code]
    return {'record_id': rid, 'source': source, 'kind': kind, 'coding': {'system': system, 'code': value},
            'occurred': {'earliest': earliest, 'latest': latest, 'precision': precision},
            'recorded_at': latest, 'available_at': latest, **extra}


def note(rid, day, mentions):
    return {'record_id': rid, 'source': 'letters', 'kind': 'note',
            'occurred': {'earliest': f'{day}T00:00', 'latest': f'{day}T23:59', 'precision': 'day'},
            'recorded_at': f'{day}T12:00', 'available_at': f'{day}T12:00', 'mentions': mentions}


def cohort(records):
    return {'concepts': CONCEPTS, 'patients': [{'patient_id': 'P1', 'birth_date': '2019-01-01',
                                                'follow_up': {'last_contact': '2026-01-01'}, 'records': records}]}


def view(records, quality=(), w18=False):
    data = cohort(records)
    data['patients'][0]['quality'] = list(quality)
    data = ir.strip(data, keep_quality=True)
    return ir.Patient(ir.Cohort(data), data['patients'][0], w18).view()


def window(records, rule, free_text='present', w18=False):
    """The window of rule reconcile_v2 before W18 (D46's tests below), or under W18 with `w18`."""
    return ir.windows(ir.strip(cohort(records)), {'r': rule}, [free_text], w18)['r'][free_text]['P1']


def day_of(iso):
    return ir.Patient(ir.Cohort(cohort([])), cohort([])['patients'][0]).day(iso)


class ReconcileTests(unittest.TestCase):
    def test_a_registry_month_and_the_ehr_day_are_one_happening_timed_by_the_ehr(self):
        recs = [record('R1', 'registry_entry', 'febrile_registry', '2019-10-01T00:00', '2019-10-31T23:59', 'month', source='registry'),
                record('R2', 'condition', 'febrile_seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')]
        self.assertEqual(window(recs, FIRST_FEBRILE)['start'], round(day_of('2019-10-19T00:00') * GRID))

    def test_ranges_that_do_not_meet_stay_apart(self):
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-10-21T00:00', '2019-10-21T23:59', 'day')]
        self.assertEqual(window(recs, SECOND_SEIZURE)['start'], round(day_of('2019-10-21T00:00') * GRID))

    def test_a_less_specific_record_of_the_same_day_is_the_same_happening(self):
        recs = [record('R1', 'condition', 'febrile_seizure', '2019-10-19T08:10', '2019-10-19T08:10', 'minute'),
                record('R2', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')]
        self.assertIn('reason', window(recs, SECOND_SEIZURE))

    def test_a_mention_attaches_by_concept_and_wording_time(self):
        coded = record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')
        near = note('N1', '2019-11-01', [{'concept': 'seizure', 'assertion': 'present', 'experiencer': 'patient',
                                          'time_expression': 'about 2 weeks ago'}])
        self.assertIn('reason', window([coded, near], SECOND_SEIZURE))
        far = note('N2', '2019-11-01', [{'concept': 'seizure', 'assertion': 'present', 'experiencer': 'patient',
                                         'time_expression': 'this week'}])
        self.assertNotIn('reason', window([coded, far], SECOND_SEIZURE))
        self.assertIn('reason', window([coded, far], SECOND_SEIZURE, 'off'))  # coded only: a mention-only happening does not count

    def test_a_hedged_or_negated_mention_alone_places_no_period_under_stated_findings(self):
        coded = record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')
        hedged = note('N1', '2019-11-01', [{'concept': 'seizure', 'assertion': 'possible', 'experiencer': 'patient', 'time_expression': 'this week'},
                                           {'concept': 'seizure', 'assertion': 'absent', 'experiencer': 'patient', 'time_expression': 'this week'}])
        self.assertIn('reason', window([coded, hedged], SECOND_SEIZURE))
        self.assertNotIn('reason', window([coded, hedged], SECOND_SEIZURE, 'possible'))

    def test_dispensings_within_supply_and_45_days_are_one_course(self):
        disp = lambda rid, day: record(rid, 'dispensing', 'valproate', f'{day}T00:00', f'{day}T23:59', 'day', source='pharmacy',  # noqa: E731
                                       attributes={'supply_days': 30})
        one = [disp('D1', '2020-01-01'), disp('D2', '2020-02-10'), disp('D3', '2020-04-25')]  # 40 and 75 days apart
        self.assertIn('reason', window(one, SECOND_VALPROATE))
        two = one + [disp('D4', '2020-08-01')]  # 98 days after D3: a second course
        self.assertEqual(window(two, SECOND_VALPROATE)['start'], round(day_of('2020-08-01T00:00') * GRID))

    def test_an_order_joins_the_course_its_dispensings_opened_and_times_it(self):
        recs = [record('D1', 'dispensing', 'valproate', '2020-01-01T00:00', '2020-01-01T23:59', 'day', source='pharmacy'),
                record('O1', 'medication_order', 'valproate', '2020-01-10T00:00', '2020-01-10T23:59', 'day', status='active')]
        first = {**SECOND_VALPROATE, 'start': {**SECOND_VALPROATE['start'], 'which': 'first'}}
        self.assertEqual(window(recs, first)['start'], round(day_of('2020-01-10T00:00') * GRID))
        self.assertIn('reason', window(recs, SECOND_VALPROATE))

    def test_a_course_with_only_a_stop_has_no_start_under_coded_only(self):
        # D53: a letter dates the course under stated findings; under coded only no note is read, so it is no anchor,
        # and an item's other fields come from its records alone.
        stop = record('O1', 'medication_order', 'valproate', '2020-03-01T00:00', '2020-03-01T23:59', 'day', status='stopped')
        letter = note('N1', '2020-03-05', [{'concept': 'valproate', 'assertion': 'present', 'experiencer': 'patient',
                                            'time_expression': 'this week'}])
        first = {**SECOND_VALPROATE, 'start': {**SECOND_VALPROATE['start'], 'which': 'first'}}
        self.assertNotIn('reason', window([stop, letter], first))
        self.assertIn('reason', window([stop, letter], first, 'off'))
        self.assertIn('reason', window([stop], first))
        order = record('O0', 'medication_order', 'valproate', '2020-01-10T00:00', '2020-01-10T23:59', 'day', status='active')
        self.assertEqual(window([order, stop, letter], first, 'off')['start'], round(day_of('2020-01-10T00:00') * GRID))

    def test_an_approximate_stop_closes_the_order_it_overlaps_and_does_not_pull_its_start_back(self):
        # D60 (reconcile_v2): a stop left alone closes the latest order that starts by the stop's latest time, so a stop whose
        # window began before an order's day, and ended after it, closes that order (as the store does). The course starts at the order, not at the stop's earliest bound.
        order = record('O1', 'medication_order', 'valproate', '2021-01-02T00:00', '2021-01-02T23:59', 'day', status='active')
        stop = record('O2', 'medication_order', 'valproate', '2021-01-01T00:00', '2021-02-28T23:59', 'approximate', status='stopped')
        first = {**SECOND_VALPROATE, 'start': {**SECOND_VALPROATE['start'], 'which': 'first'}}
        last = {**SECOND_VALPROATE, 'start': {**SECOND_VALPROATE['start'], 'which': 'last'}}
        self.assertEqual(window([order, stop], first)['start'], round(day_of('2021-01-02T00:00') * GRID))
        self.assertIn('reason', window([order, stop], SECOND_VALPROATE))  # one course, not two: no second occurrence
        self.assertEqual(window([order, stop], last)['start'], round(day_of('2021-01-02T00:00') * GRID))

    def test_the_truth_link_is_never_read(self):
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day', truth_event_id='T1'),
                record('R2', 'condition', 'seizure', '2019-12-01T00:00', '2019-12-01T23:59', 'day', truth_event_id='T1')]
        data = cohort(recs)
        data['patients'][0]['truth'] = {'events': []}
        data['patients'][0]['quality'] = [{'truth_event_id': 'T1'}]
        stripped = ir.strip(data)
        self.assertNotIn('truth', stripped['patients'][0])
        self.assertTrue(all('truth_event_id' not in r for r in stripped['patients'][0]['records']))
        self.assertEqual(data['patients'][0]['records'][0]['truth_event_id'], 'T1')  # the input is not changed
        self.assertNotIn('reason', ir.windows(stripped, {'r': SECOND_SEIZURE}, ['present'], False)['r']['present']['P1'])

    def test_compare_reports_a_moved_window(self):
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-12-01T00:00', '2019-12-01T23:59', 'day')]
        want = window(recs, SECOND_SEIZURE)
        page = {'rules': {'r': SECOND_SEIZURE}, 'windows': {'r': {'present': {'P1': copy.deepcopy(want)}}}}
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            c, w = pathlib.Path(d, 'c.json'), pathlib.Path(d, 'w.json')
            c.write_text(json.dumps(cohort(recs)))
            w.write_text(json.dumps(page))
            self.assertEqual(ir.compare(c, w)['mismatches'], 0)
            page['windows']['r']['present']['P1']['start'] += 1
            w.write_text(json.dumps(page))
            self.assertEqual(ir.compare(c, w)['mismatches'], 1)


class PageViewTests(unittest.TestCase):
    """D47: the page's whole view, with data-quality cases attached per record."""

    def test_a_case_attaches_to_each_event_holding_its_records_and_never_through_its_truth_link(self):
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-12-01T00:00', '2019-12-01T23:59', 'day'),
                note('N1', '2019-12-10', [{'concept': 'seizure', 'assertion': 'present', 'experiencer': 'patient', 'time_expression': 'this week'}])]
        quality = [{'case_id': 'Q1', 'kind': 'duplicate-record', 'record_ids': ['R1', 'R2'], 'truth_event_id': 'T1'},
                   {'case_id': 'Q2', 'kind': 'free-text-only', 'record_ids': ['N1'], 'truth_event_id': 'T2'},
                   {'case_id': 'Q3', 'kind': 'missing-measurement', 'record_ids': [], 'truth_event_id': 'T3'}]
        v = view(recs, quality)
        coded = [i for i in v['items'] if i['records']]
        self.assertEqual([i['cases'] for i in coded], [['Q1'], ['Q1']])
        self.assertEqual([i['cases'] for i in v['items'] if not i['records']], [[]])  # the mention's own event: the case stays with the letter
        self.assertEqual(v['letters'], {'N1': ['Q2']})
        self.assertEqual(v['unattached'], ['Q3'])

    def test_a_record_the_rule_cannot_place_is_listed_with_its_case(self):
        local = {'record_id': 'R9', 'source': 'ehr', 'kind': 'condition', 'coding': {'system': 'local', 'code': 'OBS-X'},
                 'occurred': {'earliest': '2020-01-01T00:00', 'latest': '2020-01-01T23:59', 'precision': 'day'}}
        v = view([local], [{'case_id': 'Q9', 'kind': 'local-code', 'record_ids': ['R9']}])
        self.assertEqual(v['items'], [])
        self.assertEqual(v['unplaced'], {'R9': ['Q9']})
        self.assertEqual(v['unattached'], [])

    def test_each_measured_record_is_its_own_series_reading(self):
        recs = [{'record_id': f'M{i}', 'source': 'ehr', 'kind': 'measurement', 'coding': {'system': 'LOINC', 'code': '29463-7'},
                 'occurred': {'earliest': '2020-01-0%dT10:00' % i, 'latest': '2020-01-0%dT10:00' % i, 'precision': 'minute'},
                 'value': 10 + i, 'unit': 'kg'} for i in (1, 2)]
        cohort_concepts = dict(CONCEPTS, weight={'kind': 'measurement', 'parents': [], 'classes': [], 'codings': [{'system': 'LOINC', 'code': '29463-7'}]})
        data = {'concepts': cohort_concepts, 'patients': [{'patient_id': 'P1', 'birth_date': '2019-01-01', 'follow_up': {'last_contact': '2026-01-01'},
                                                           'records': recs, 'quality': []}]}
        v = ir.Patient(ir.Cohort(data), data['patients'][0], False).view()
        self.assertEqual(v['series']['weight'], ['M1', 'M2'])
        self.assertEqual(v['items'], [])

    def test_strip_keeps_the_cases_without_their_truth_links(self):
        data = cohort([])
        data['patients'][0]['quality'] = [{'case_id': 'Q1', 'record_ids': [], 'truth_event_id': 'T1'}]
        self.assertEqual(ir.strip(data, keep_quality=True)['patients'][0]['quality'], [{'case_id': 'Q1', 'record_ids': []}])
        self.assertNotIn('quality', ir.strip(data)['patients'][0])


# W18: hand-made patients only, built here.
LAST = 1439 / 1440


def mention(concept, expression=None, assertion='present'):
    m = {'concept': concept, 'assertion': assertion, 'experiencer': 'patient'}
    if expression is not None:
        m['time_expression'] = expression
    return m


def gene_record(rid, kind, day, gene='SCN1A'):
    attrs = {'gene': gene} if kind == 'genetic_result' else {'gene_requested': gene}
    return {'record_id': rid, 'source': 'lab', 'kind': kind, 'occurred': {'earliest': f'{day}T00:00', 'latest': f'{day}T23:59', 'precision': 'day'},
            'recorded_at': f'{day}T12:00', 'available_at': f'{day}T12:00', 'attributes': attrs, 'status': 'final'}


def patient(records):
    data = ir.strip(cohort(records))
    data['concepts'] = dict(data['concepts'], **{'gene:SCN1A': {'kind': 'gene', 'parents': [], 'classes': [], 'codings': []}})
    return ir.Patient(ir.Cohort(data), data['patients'][0])


def w18(records, settings=('off', 'present', 'possible')):
    """The W18 view of one hand-made patient: items and pairs under "possible" (every item read), clusters and the page-
    side joins per setting, and this reference's own join log (rule, met, three-valued outcome, item)."""
    pat = patient(records)
    per = {f: ir.w18_setting(pat, f) for f in settings}
    log = {}
    for j in pat.joins:
        into = j['joined'] if j['joined'] is not None else j['own']
        log[j['record']['record_id']] = {'rule': j['rule'], 'met': sorted(ir.happening_key(h) for h in j['met']),
                                         'outcome': 'joined' if j['joined'] is not None else 'refused' if len(j['met']) > 1 else 'none',
                                         'item': None if into is None else ir.happening_key(into)}
    return {'items': per['possible']['items'], 'pairs': per['possible']['pairs'], 'joins': log,
            'clusters': {f: per[f]['clusters'] for f in settings}, 'view_joins': {f: per[f]['joins'] for f in settings}}


def reading(records, note_id, pos=0):
    pat = patient(records)
    n = next(r for r in records if r['record_id'] == note_id)
    t = pat.text_span(n, n['mentions'][pos])
    return t['e'], t['l']


class W18ReadingTests(unittest.TestCase):
    """§2.2 and T1: the readings, clamped to D30's range."""

    def test_bare_years_read_the_whole_year_of_age(self):
        # Born 2019-01-01: 365 * 3 = day 1095 (2021-12-31), calendar 3 years = day 1096; the year ends at the later of
        # 1095 + 364 and the day before the 4th birthday (2022-12-31, day 1460), at 23:59.
        letter = note('N1', '2024-06-01', [mention('seizure', 'at around 3 years')])
        self.assertEqual(reading([letter], 'N1'), (1095, 1460 + LAST))

    def test_years_and_months_keep_the_old_reading_to_the_end_of_its_last_day(self):
        letter = note('N1', '2024-06-01', [mention('seizure', 'at around 3 years 2 months')])
        d = 3 * 365.25 + 2 * 30.44
        self.assertEqual(reading([letter], 'N1'), (ir.js_round(d - 45), ir.js_round(d + 45) + LAST))

    def test_no_expression_reads_d30_from_the_earliest_record(self):
        letter = note('N1', '2020-03-01', [mention('seizure')])
        nd = day_of('2020-03-01T00:00')
        self.assertEqual(reading([letter], 'N1'), (0, nd + LAST))
        scan = record('S1', 'condition', 'seizure', '2018-12-01T00:00', '2018-12-01T23:59', 'day')  # before birth
        self.assertEqual(reading([scan, letter], 'N1'), (day_of('2018-12-01T00:00'), nd + LAST))
        odd = note('N2', '2020-03-01', [mention('seizure', 'in the spring')])  # wording no form reads
        self.assertEqual(reading([odd], 'N2'), (0, nd + LAST))

    def test_week_readings_cover_whole_days(self):
        nd = day_of('2020-03-01T00:00')
        letter = note('N1', '2020-03-01', [mention('seizure', 'this week'), mention('seizure', 'about a week ago'),
                                           mention('seizure', 'about 3 weeks ago'), mention('seizure', '12-02-2020')])
        self.assertEqual(reading([letter], 'N1', 0), (nd - 7, nd + LAST))
        self.assertEqual(reading([letter], 'N1', 1), (nd - 11, nd - 3 + LAST))
        self.assertEqual(reading([letter], 'N1', 2), (nd - 28, nd - 14 + LAST))
        d = day_of('2020-02-12T00:00')
        self.assertEqual(reading([letter], 'N1', 3), (d, d + LAST))

    def test_readings_start_at_the_first_days_midnight(self):
        # T17 (1): a letter timed at 10:30 reads "this week" from 00:00 of its 7th day back, to 23:59 of its own day
        letter = note('N1', '2020-03-01', [mention('seizure', 'this week')])
        letter['occurred'] = {'earliest': '2020-03-01T10:30', 'latest': '2020-03-01T23:59', 'precision': 'minute'}
        nd = day_of('2020-03-01T00:00')
        self.assertEqual(reading([letter], 'N1'), (nd - 7, nd + LAST))
        # D30's fallback stays exactly D30's, from an earlier record's minute time
        scan = record('S1', 'condition', 'seizure', '2018-12-01T10:30', '2018-12-01T23:59', 'minute')
        bare = note('N2', '2020-03-01', [mention('seizure')])
        self.assertEqual(reading([scan, bare], 'N2'), (day_of('2018-12-01T10:30'), nd + LAST))

    def test_readings_are_clamped_to_d30_and_fall_back_to_it_outside(self):
        nd = day_of('2022-02-01T00:00')  # about 3 years 1 month: the year of age runs past the letter
        letter = note('N1', '2022-02-01', [mention('seizure', 'at around 3 years'), mention('seizure', '12-02-2023')])
        self.assertEqual(reading([letter], 'N1', 0), (1095, nd + LAST))  # the letter's latest minute, not its earliest
        self.assertEqual(reading([letter], 'N1', 1), (0, nd + LAST))  # a date after the letter: D30's range


class W18JoinTests(unittest.TestCase):
    """§2.4: records join only when exactly one happening meets them; mentions never join."""

    def test_a_record_met_by_one_happening_joins(self):
        recs = [record('R1', 'condition', 'febrile_seizure', '2019-10-19T08:10', '2019-10-19T08:10', 'minute'),
                record('R2', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')]
        v = w18(recs)
        self.assertEqual([i['key'] for i in v['items']], ['R1|R2'])
        self.assertEqual(v['joins']['R2'], {'rule': 1, 'met': ['R1|R2'], 'outcome': 'joined', 'item': 'R1|R2'})
        self.assertEqual(v['joins']['R1'], {'rule': 1, 'met': [], 'outcome': 'none', 'item': 'R1|R2'})
        self.assertEqual(v['view_joins']['present'], {'R1': {'outcome': 'joined', 'item': 'R1|R2'}, 'R2': {'outcome': 'joined', 'item': 'R1|R2'}})
        self.assertEqual(v['pairs'], [])

    def test_a_record_met_by_two_happenings_stays_apart_marked_with_each(self):
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-10-21T00:00', '2019-10-21T23:59', 'day'),
                record('R3', 'condition', 'seizure', '2019-10-18T00:00', '2019-10-22T23:59', 'approximate')]
        v = w18(recs)
        self.assertEqual([i['key'] for i in v['items']], ['R1', 'R2', 'R3'])
        self.assertEqual(v['joins']['R3'], {'rule': 1, 'met': ['R1', 'R2'], 'outcome': 'refused', 'item': 'R3'})
        self.assertEqual(v['pairs'], [['R1', 'R3'], ['R2', 'R3']])
        self.assertEqual(v['clusters']['off'], [['R1', 'R2', 'R3']])
        self.assertEqual(v['view_joins']['off']['R3'], {'outcome': 'alone', 'item': 'R3'})  # refused: alone, plus its pairs

    def test_a_refused_record_is_a_head_later_records_can_join(self):
        # R5 (approximate, sorted after R3) meets R3's head alone, so it joins the refused record's happening.
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T08:00', '2019-10-19T08:00', 'minute'),
                record('R2', 'condition', 'seizure', '2019-10-21T08:00', '2019-10-21T08:00', 'minute'),
                record('R3', 'condition', 'seizure', '2019-10-18T00:00', '2019-10-22T23:59', 'approximate'),
                record('R5', 'condition', 'seizure', '2019-10-22T00:00', '2019-10-23T23:59', 'approximate')]
        v = w18(recs)
        self.assertEqual(v['joins']['R5'], {'rule': 1, 'met': ['R3|R5'], 'outcome': 'joined', 'item': 'R3|R5'})
        self.assertEqual(v['joins']['R3']['outcome'], 'refused')
        self.assertEqual(v['pairs'], [['R1', 'R3|R5'], ['R2', 'R3|R5']])

    def test_a_diary_entry_met_by_two_seizures_is_no_item(self):
        diary = {'record_id': 'D1', 'source': 'diary', 'kind': 'diary_entry',
                 'occurred': {'earliest': '2019-10-18T00:00', 'latest': '2019-10-22T23:59', 'precision': 'approximate'},
                 'recorded_at': '2019-10-23T00:00', 'available_at': '2019-10-23T00:00'}
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-10-21T00:00', '2019-10-21T23:59', 'day'), diary]
        v = w18(recs)
        self.assertEqual([i['key'] for i in v['items']], ['R1', 'R2'])
        self.assertEqual(v['joins']['D1'], {'rule': 2, 'met': ['R1', 'R2'], 'outcome': 'refused', 'item': None})
        self.assertEqual(v['pairs'], [])
        one = w18(recs[:1] + [diary])
        self.assertEqual(one['joins']['D1'], {'rule': 2, 'met': ['D1|R1'], 'outcome': 'joined', 'item': 'D1|R1'})
        self.assertIn('D1', patient(recs).view()['unplaced'])

    def test_a_gene_record_joins_the_one_group_of_its_gene_that_meets_it(self):
        # Rule 4 takes records by earliest time, so two groups that do not meet each other cannot both meet a later
        # record: on heads of single records a refusal cannot arise there (the branch is kept as §2.4 states it).
        recs = [gene_record('G1', 'test_order', '2020-01-01'), gene_record('G2', 'genetic_result', '2020-01-01'),
                gene_record('G3', 'genetic_result', '2020-03-01')]
        v = w18(recs)
        self.assertEqual(v['joins']['G2'], {'rule': 4, 'met': ['G1|G2'], 'outcome': 'joined', 'item': 'G1|G2'})
        self.assertEqual(v['joins']['G3'], {'rule': 4, 'met': [], 'outcome': 'none', 'item': 'G3'})
        self.assertEqual(v['pairs'], [])

    def test_mentions_never_join_and_are_marked_with_what_they_meet(self):
        coded = record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')
        letter = note('N1', '2019-11-01', [mention('febrile_seizure', 'about 2 weeks ago'), mention('seizure', 'this week'),
                                           mention('dravet', 'this week'), mention('seizure', 'this week', 'absent')])
        v = w18([coded, letter])
        self.assertEqual([i['key'] for i in v['items']], ['N1#m0', 'N1#m1', 'N1#m2', 'R1'])
        # N1#0 ([nd - 21, nd - 7 23:59]) meets R1; N1#1 ("this week", [nd - 7, nd 23:59]) is after R1 but meets N1#0 on
        # day nd - 7; N1#2 (a diagnosis) is compatible with nothing; the negated mention is no item.
        self.assertEqual(v['pairs'], [['N1#m0', 'N1#m1'], ['N1#m0', 'R1']])
        self.assertEqual(v['clusters']['present'], [['N1#m0', 'N1#m1', 'R1']])
        self.assertEqual(v['clusters']['off'], [])  # mention items are not read under "Coded records only"
        self.assertEqual(v['view_joins']['present']['R1'], {'outcome': 'alone', 'item': 'R1'})  # mentions never join
        self.assertEqual(patient([coded, letter]).view()['items'][0]['mentions'], ['N1#0'])  # D47's view keeps its key form
        self.assertEqual(patient([coded, letter]).view()['items'][0]['provisional'], False)

    def test_a_course_marks_over_the_hull_of_its_happening_and_matching_ranges(self):
        # T18: a dispensing's course reaches its supply (30 days) in rule 5's range, but the search binds it to its run out
        # plus 45 days, so a mention dated on day 71 is marked with it; an order-only course is open (ongoing).
        disp = record('D1', 'dispensing', 'valproate', '2020-01-01T00:00', '2020-01-01T23:59', 'day', source='pharmacy',
                      attributes={'supply_days': 30})
        letter = note('N1', '2020-04-01', [mention('valproate', '12-03-2020')])
        v = w18([disp, letter])
        d = day_of('2020-01-01T00:00')
        course = next(i for i in v['items'] if i['key'] == 'D1')
        self.assertEqual(course['range'], [ir.to_grid(d), ir.to_grid(d + 75)])
        self.assertEqual(v['pairs'], [['D1', 'N1#m0']])
        late = note('N2', '2020-04-01', [mention('valproate', '20-03-2020')])  # day 79: after the hull
        self.assertEqual(w18([disp, late])['pairs'], [])
        order = record('O1', 'medication_order', 'valproate', '2020-01-10T00:00', '2020-01-10T23:59', 'day', status='active')
        lc = ir.to_grid(day_of('2026-01-01T00:00'))
        self.assertEqual(next(i for i in w18([order])['items'] if i['key'] == 'O1')['range'], [ir.to_grid(day_of('2020-01-10T00:00')), lc])  # T30 (3)

    def test_a_medicine_mention_is_a_medication_item_ongoing_to_last_contact(self):
        # T30 (2): from its reading's low end, ongoing to max(last contact, its start's high end); it marks over that
        letter = note('N1', '2020-04-01', [mention('valproate', '12-03-2020')])
        d, lc = day_of('2020-03-12T00:00'), day_of('2026-01-01T00:00')
        item = w18([letter])['items'][0]
        self.assertEqual((item['kind'], item['start'], item['range']), ('medication', [ir.to_grid(d), ir.to_grid(d + LAST)], [ir.to_grid(d), ir.to_grid(lc)]))
        disp = record('D1', 'dispensing', 'valproate', '2021-01-01T00:00', '2021-01-01T23:59', 'day', source='pharmacy')
        self.assertEqual(w18([letter, disp])['pairs'], [['D1', 'N1#m0']])  # the course starts after the reading, within its range

    def test_a_hedged_mention_links_only_under_possible(self):
        a = record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')
        b = record('R2', 'condition', 'seizure', '2019-10-25T00:00', '2019-10-25T23:59', 'day')
        letter = note('N1', '2019-11-01', [mention('seizure', 'about 2 weeks ago', 'possible')])
        v = w18([a, b, letter])
        self.assertEqual(v['pairs'], [['N1#m0', 'R1'], ['N1#m0', 'R2']])
        self.assertEqual(v['clusters']['present'], [])
        self.assertEqual(v['clusters']['possible'], [['N1#m0', 'R1', 'R2']])


def w18_window_link(records, rule):
    return ir.windows(ir.strip(cohort(records)), {'r': rule}, ['present'])['r']['present']['P1'].get('link')


def event(which, n=1, concept='seizure', offset=0):
    return {'kind': 'event', 'event': concept, 'which': which, 'n': n, 'offset': offset, 'unit': 'month'}


class W18RangeTests(unittest.TestCase):
    """§2.3, §2.5 and T7: event ranges and windows."""

    def setUp(self):
        self.d = {k: day_of(f'2019-10-{k}T00:00') for k in (10, 12, 14, 19, 21)}

    def rng(self, records, which, n=1, free_text='present'):
        pat = patient(records)
        r = pat.event_range(pat.items(), free_text, 'seizure', which, n)
        return None if r is None else (r['lo'], r['hi'], r['sure'])

    def test_first_and_last_are_envelopes(self):
        wide = note('N1', '2019-10-21', [mention('seizure', 'about a week ago')])  # [10-10, 10-18 23:59]
        point = record('R2', 'condition', 'seizure', '2019-10-12T00:00', '2019-10-12T23:59', 'day')
        d = self.d
        self.assertEqual(self.rng([wide, point], 'first'), (d[10], d[12] + LAST, True))
        self.assertEqual(self.rng([wide, point], 'last'), (d[12], d[19] - 1 + LAST, True))
        self.assertEqual(self.rng([point], 'first'), (d[12], d[12] + LAST, True))
        self.assertEqual(self.rng([wide, point], 'first', free_text='off'), (d[12], d[12] + LAST, True))
        self.assertIsNone(self.rng([], 'first'))

    def test_nth_counts_clusters_on_the_high_end_and_items_on_the_low(self):
        d = self.d
        a = record('R1', 'condition', 'seizure', '2019-10-10T00:00', '2019-10-10T23:59', 'day')
        b = record('R2', 'condition', 'seizure', '2019-10-21T00:00', '2019-10-21T23:59', 'day')
        twin = note('N1', '2019-10-12', [mention('seizure', 'this week')])  # meets R1 only: one cluster with it
        self.assertEqual(self.rng([a, b, twin], 'nth', 2), (d[10], d[21] + LAST, True))
        self.assertEqual(self.rng([a, b, twin], 'nth', 2, 'off'), (d[21], d[21] + LAST, True))
        self.assertEqual(self.rng([a, b, twin], 'nth_last', 2), (d[10], d[12] + LAST, True))
        self.assertIsNone(self.rng([a, b, twin], 'nth', 4))

    def test_nth_with_fewer_clusters_than_n_is_not_sure(self):
        # K16's shape: a record and its twin mention, "from the 2nd seizure"
        d = self.d
        a = record('R1', 'condition', 'seizure', '2019-10-10T00:00', '2019-10-10T23:59', 'day')
        twin = note('N1', '2019-10-12', [mention('seizure', 'this week')])
        # not sure, over items alone: the 2nd least e and l; the 2nd greatest e and l
        self.assertEqual(self.rng([a, twin], 'nth', 2), (d[10], d[12] + LAST, False))
        self.assertEqual(self.rng([a, twin], 'nth_last', 2), (d[12] - 7, d[10] + LAST, False))
        self.assertIsNone(self.rng([a, twin], 'nth', 2, 'off'))
        # T17 (2): the high end is the greatest l over items (the Nth from last's low end the least e), not the Nth
        third = note('N2', '2019-10-13', [mention('seizure', 'this week')])  # [10-06, 10-13 23:59]: one cluster of three
        self.assertEqual(self.rng([a, twin, third], 'nth', 2), (d[12] - 6, d[12] + 1 + LAST, False))
        self.assertEqual(self.rng([a, twin, third], 'nth_last', 2), (d[12] - 7, d[12] + LAST, False))
        w = window([a, twin], SECOND_SEIZURE, w18=True)
        self.assertEqual((w['start'], w['startHi'], w['sure']), (ir.to_grid(d[10]), ir.to_grid(d[12] + LAST), False))
        self.assertEqual(w['endHi'] - w['startHi'], w['end'] - w['start'])
        self.assertEqual(w['link'], ir.to_grid(30.44))  # a span window: END - START is exact
        self.assertIn('reason', window([a, twin], SECOND_SEIZURE, 'off', w18=True))

    def test_window_ranges_carry_offsets_spans_and_birth(self):
        wide = record('R1', 'condition', 'seizure', '2019-10-10T00:00', '2019-10-14T23:59', 'approximate')
        rule = {'start': {'kind': 'span', 'amount': 2, 'unit': 'month'}, 'end': event('first', offset=1)}
        w = window([wide], rule, w18=True)
        lo, hi = self.d[10] + 30.44, self.d[14] + LAST + 30.44
        self.assertEqual(w, {'start': ir.to_grid(lo - 60.88), 'end': ir.to_grid(lo), 'startLo': ir.to_grid(lo - 60.88), 'startHi': ir.to_grid(hi - 60.88),
                             'endLo': ir.to_grid(lo), 'endHi': ir.to_grid(hi), 'sure': True, 'link': ir.to_grid(60.88)})
        # T30 (4): a span from a fixed date has nothing uncertain, so no link
        fixed = window([wide], {'start': {'kind': 'date', 'date': '2020-01-01'}, 'end': {'kind': 'span', 'amount': 3, 'unit': 'year'}}, w18=True)
        self.assertIsNone(fixed['link'])
        self.assertEqual(w18_window_link([wide], {'start': event('first'), 'end': event('first', offset=3)}), ir.to_grid(3 * 30.44))
        self.assertIsNone(w18_window_link([wide], {'start': event('first'), 'end': event('last', offset=3)}))
        self.assertIsNone(w18_window_link([wide], {'start': {'kind': 'birth'}, 'end': {'kind': 'age', 'amount': 5, 'unit': 'year'}}))
        self.assertEqual(ir.anchor_key({'kind': 'event', 'event': '@any_diagnosis'}), '@any_diagnosis|first|1')
        self.assertEqual(ir.anchor_key(event('nth', 3)), 'seizure|nth|3')
        early = {'start': {'kind': 'span', 'amount': 24, 'unit': 'month'}, 'end': event('first')}
        w = window([wide], early, w18=True)
        self.assertEqual((w['start'], w['startHi']), (0, 0))  # both clamped at birth

    def test_start_and_end_are_the_index_points_and_the_ranges_are_apart(self):
        # T30 (1): counted from the end, the point (the Nth greatest e over items) and the range's low end (the Nth
        # greatest over clusters of each cluster's greatest e) differ when the last cluster holds two items.
        a = record('R1', 'condition', 'seizure', '2019-10-10T00:00', '2019-10-10T23:59', 'day')
        b = record('R2', 'condition', 'seizure', '2019-10-25T00:00', '2019-10-25T23:59', 'day')
        twin = note('N1', '2019-10-31', [mention('seizure', 'about a week ago')])  # [10-20, 10-28 23:59]: meets R2 only
        rule = {'start': event('nth_last', 2), 'end': {'kind': 'span', 'amount': 1, 'unit': 'month'}}
        w = window([a, b, twin], rule, w18=True)
        p, lo = day_of('2019-10-20T00:00'), day_of('2019-10-10T00:00')
        self.assertEqual((w['start'], w['startLo'], w['end'], w['endLo']), (ir.to_grid(p), ir.to_grid(lo), ir.to_grid(p + 30.44), ir.to_grid(lo + 30.44)))
        self.assertEqual(window([a, b, twin], rule, w18=False)['start'], ir.to_grid(day_of('2019-10-10T00:00')))  # D46's own items
        # compare-w18's windows are the search's: start and end are the low ends there
        data = ir.strip(cohort([a, b, twin]))
        got = ir.w18_cohort(data, {'r': rule}, ['present'])['windows']['r']['present']['P1']
        self.assertEqual((got['start'], got['end']), (w['startLo'], w['endLo']))

    def test_end_hi_is_cut_at_last_contact(self):
        # The first seizure's range [2023-10-01, 2024-06-30]: END over 24 months reaches past last contact (2026-01-01);
        # the low end is placed and the high end is cut there, as the page's search cuts END.
        wide = record('R1', 'condition', 'seizure', '2023-10-01T00:00', '2024-06-30T23:59', 'approximate')
        rule = {'start': event('first'), 'end': {'kind': 'span', 'amount': 24, 'unit': 'month'}}
        w = window([wide], rule, w18=True)
        self.assertEqual((w['end'], w['endHi']), (ir.to_grid(day_of('2023-10-01T00:00') + 730.56), ir.to_grid(day_of('2026-01-01T00:00'))))
        self.assertEqual(w['link'], ir.to_grid(730.56))

    def test_a_window_is_excluded_only_when_no_placement_is_possible(self):
        # T24: the reasons read the ranges' far ends, not their low ends.
        wide = record('R1', 'condition', 'seizure', '2020-01-01T00:00', '2022-06-30T23:59', 'approximate')
        age2 = {'kind': 'age', 'amount': 2, 'unit': 'year'}
        w = window([wide], {'start': age2, 'end': event('first')}, w18=True)  # END may fall after START: placed
        self.assertEqual((w['start'], w['end'], w['link']), (ir.to_grid(730.5), ir.to_grid(day_of('2020-01-01T00:00')), None))
        early = record('R2', 'condition', 'seizure', '2019-03-01T00:00', '2019-03-01T23:59', 'day')
        self.assertEqual(window([early], {'start': {'kind': 'birth'}, 'end': event('first', offset=-3)}, w18=True),
                         {'reason': 'born after the window ends'})  # endHi < 0
        spring = record('R3', 'condition', 'seizure', '2019-01-01T00:00', '2019-06-30T23:59', 'approximate')
        w = window([spring], {'start': {'kind': 'birth'}, 'end': event('first', offset=-3)}, w18=True)  # endLo < 0 <= endHi
        self.assertEqual((w['start'], w['end'], w['endHi']), (0, ir.to_grid(-3 * 30.44), ir.to_grid(day_of('2019-06-30T23:59') - 3 * 30.44)))
        self.assertIn('reason', window([wide], {'start': age2, 'end': {'kind': 'age', 'amount': 1, 'unit': 'year'}}, w18=True))
        # linked by one event: END - START <= 0 excludes, whatever the ranges
        self.assertEqual(window([wide], {'start': event('first'), 'end': event('first', offset=-1)}, w18=True),
                         {'reason': 'the window ends before it starts'})
        # certainly not followed: endLo after last contact (2026-01-01); possibly followed is placed
        late = record('R4', 'condition', 'seizure', '2025-06-01T00:00', '2025-12-31T23:59', 'approximate')
        self.assertEqual(window([late], {'start': event('first'), 'end': {'kind': 'span', 'amount': 8, 'unit': 'month'}}, w18=True),
                         {'reason': 'not followed to the end of the window'})
        w = window([late], {'start': event('first'), 'end': {'kind': 'span', 'amount': 6, 'unit': 'month'}}, w18=True)
        self.assertEqual((w['endHi'], w['link']), (ir.to_grid(day_of('2026-01-01T00:00')), ir.to_grid(6 * 30.44)))

    def test_link_is_null_when_start_is_cut_at_birth(self):
        wide = record('R1', 'condition', 'seizure', '2020-06-01T00:00', '2021-06-01T23:59', 'approximate')
        back = {'start': {'kind': 'span', 'amount': 24, 'unit': 'month'}, 'end': event('first')}
        w = window([wide], back, w18=True)
        self.assertEqual((w['start'], w['link']), (0, None))
        later = record('R2', 'condition', 'seizure', '2022-06-01T00:00', '2022-06-01T23:59', 'day')
        self.assertEqual(window([later], back, w18=True)['link'], ir.to_grid(24 * 30.44))

    def test_a_mention_with_no_expression_moves_an_anchor_to_birth(self):
        coded = record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day')
        letter = note('N1', '2019-11-01', [mention('seizure')])
        first = {**SECOND_SEIZURE, 'start': event('first')}
        w = window([coded, letter], first, w18=True)
        self.assertEqual((w['start'], w['startHi']), (0, ir.to_grid(self.d[19] + LAST)))
        self.assertEqual(window([coded, letter], first, 'off', w18=True)['start'], ir.to_grid(self.d[19]))


class W18CompareTests(unittest.TestCase):
    def test_compare_w18_reports_each_part_that_moves(self):
        import json
        import subprocess
        import tempfile
        recs = [record('R1', 'condition', 'seizure', '2019-10-19T00:00', '2019-10-19T23:59', 'day'),
                record('R2', 'condition', 'seizure', '2019-10-21T00:00', '2019-10-21T23:59', 'day'),
                record('R3', 'condition', 'seizure', '2019-10-18T00:00', '2019-10-22T23:59', 'approximate'),
                note('N1', '2019-11-01', [mention('seizure', 'about 2 weeks ago')])]
        settings, rules = ['off', 'present', 'possible'], {'r': SECOND_SEIZURE}
        data = cohort(recs)
        data['patients'][0]['truth'] = {'events': []}
        want = ir.w18_cohort(ir.strip(data), rules, settings)
        windows = {r: {f: {pid: {k: v for k, v in x.items() if k != 'sure'} for pid, x in by.items()} for f, by in per.items()}
                   for r, per in want['windows'].items()}  # the page writes no `sure` on a window
        page = {'rules': rules, 'settings': settings, 'events': want['events'], 'windows': windows,
                'patients': {pid: {f: {k: v for k, v in per.items() if k != '_detail'} for f, per in by.items()}
                             for pid, by in want['patients'].items()}}
        self.assertEqual(want['by_outcome'], {'joined': 0, 'refused': 1, 'none': 2})
        with tempfile.TemporaryDirectory() as d:
            c, w = pathlib.Path(d, 'c.json'), pathlib.Path(d, 'p.json')
            c.write_text(json.dumps(data))

            def run(view):
                w.write_text(json.dumps(view))
                return ir.compare_w18(c, w)
            got = run(page)
            self.assertEqual((got['mismatches'], got['by_outcome']['refused'], got['history_skipped']), (0, 1, 0))
            for part, change in (('pairs', lambda v: v['patients']['P1']['present']['pairs'].pop()),
                                 ('joins', lambda v: v['patients']['P1']['off']['joins']['R3'].update(outcome='joined')),
                                 ('items', lambda v: v['patients']['P1']['present']['items'][0]['range'].__setitem__(0, 1)),
                                 ('clusters', lambda v: v['patients']['P1']['off']['clusters'].clear()),
                                 ('events', lambda v: v['events']['present']['P1']['seizure|nth|2'].update(sure=True)),
                                 ('windows', lambda v: v['windows']['r']['present']['P1'].update(link=1))):
                view = copy.deepcopy(page)
                change(view)
                got = run(view)
                self.assertEqual((got['mismatches'], got['by_part'][part]), (1, 1), part)
                self.assertEqual(set(got['first_mismatches'][0]), {'patient', 'part', 'key', 'mirror', 'page'})
            view = copy.deepcopy(page)
            del view['patients']['P1']['off']['joins']['R3']  # a record on one side only
            got = run(view)
            self.assertEqual(got['by_part']['joins'], 1)
            self.assertEqual(got['first_mismatches'][0]['mirror']['outcome'], 'refused')  # the mirror's own outcome, shown
            view = copy.deepcopy(page)
            for x in view['patients']['P1']['present']['items']:
                x['history'] = [1] if x['kind'] == 'genetic' else None
            self.assertEqual(run(view)['mismatches'], 0)  # history compared only where both sides give one
            script = pathlib.Path(ir.__file__)
            w.write_text('{not json')
            self.assertEqual(subprocess.run([sys.executable, str(script), 'compare-w18', str(c), str(w)], capture_output=True, timeout=60).returncode, 2)
            w.write_text(json.dumps(page))
            self.assertEqual(subprocess.run([sys.executable, str(script), 'compare-w18', str(c), str(w)], capture_output=True, timeout=60).returncode, 0)


if __name__ == '__main__':
    unittest.main()
