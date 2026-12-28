"""Conformance tests for the time normalizer (roadmap W11; plan v2.1, frozen 2026-12-28).

Every expected value here was fixed in the plan before the module ran: the 16 declarative cases of
`examples/time-normalization-cases-2.1.json` (C1), the spec table (C2), independent oracles (C3), named refusals (C4),
idempotence (C5), interop with the unchanged bounded and patient-local profiles (C6) and negative controls, each caught
by its own frozen witness (C7). A failure is a finding; the expected values are never edited to make a run pass.
"""
import calendar
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import random
import unittest
from unittest import mock
import zoneinfo

from . import bounded_cohort as cohort
from . import bounded_intervals as bt
from . import patient_local as local
from . import time_normalizer as tn
from .exact_intervals import ROOT
from .temporal_stn import Edge

CASES = ROOT / 'examples/time-normalization-cases-2.1.json'
CASES_SHA256 = '0fb69762fcc28c0ee24df778a260f545d941fea212597ada00f191e402419a5b'
D = 86_400_000_000
P = 'time-normalizer-1.0'
RECORDED = object()          # the tz database version: a non-empty string, never frozen

PROSE = {('T08', 'age_domain'): 'at least 65 and less than 66 completed-calendar-year boundary',
         ('T11', 'support'): 'that local date with explicit half-open bounds'}

FULL = {
    'T01': {'microseconds': '5400000000', 'normalization_status': 'EXACT', 'semantic_kind': 'elapsed_duration',
            'raw_value': '90', 'source_unit': 'min', 'policy': P},
    'T02': {'microseconds': '5400000000', 'normalization_status': 'EXACT', 'semantic_kind': 'elapsed_duration',
            'raw_value': '5400000', 'source_unit': 'ms', 'policy': P},
    'T03': {'microseconds': '604800000000', 'normalization_status': 'EXACT', 'semantic_kind': 'elapsed_duration',
            'raw_value': '1', 'source_unit': 'wk', 'policy': P},
    'T04': {'utc': '2026-09-14T08:00:00Z', 'normalization_status': 'EXACT', 'raw_value': '2026-09-14T10:00:00+02:00',
            'offset': '+02:00', 'policy': P},
    'T05': {'calendar_days': 1, 'elapsed_hours': 23, 'elapsed_microseconds': '82800000000',
            'normalization_status': 'EXACT', 'tzdb_version': RECORDED, 'policy': P},
    'T06': {'normalization_status': 'UNRESOLVED', 'reason': 'AMBIGUOUS_LOCAL_TIME',
            'possible_utc': ['2026-10-25T00:30:00Z', '2026-10-25T01:30:00Z'], 'tzdb_version': RECORDED, 'policy': P},
    'T07': {'normalization_status': 'INVALID', 'reason': 'NONEXISTENT_LOCAL_TIME', 'tzdb_version': RECORDED,
            'policy': P},
    'T08': {'age_domain': {'years_min': 65, 'years_min_inclusive': True, 'years_max': 66, 'years_max_inclusive': False,
                           'convention': 'completed', 'unit': 'calendar_year', 'reference': '2026-09-14'},
            'birth_date_bounds': {'lower': '1960-09-15', 'upper': '1961-09-14', 'inclusive': 'both',
                                  'granularity': 'day', 'half_open': ['1960-09-15', '1961-09-15']},
            'exact_birth_date': None, 'normalization_status': 'BOUNDED', 'leap_day_policy': 'clamp_last_day',
            'policy': P},
    'T09': {'local_date': '2026-09-16', 'is_elapsed_72_hours': False,
            'support': {'local_date': '2026-09-16', 'lower_local': '2026-09-16T00:00:00',
                        'upper_local': '2026-09-17T00:00:00', 'lower_inclusive': True, 'upper_inclusive': False,
                        'clock': 'patient-local'},
            'normalization_status': 'BOUNDED', 'policy': P},
    'T10': {'instant': '2026-09-17T18:00:00Z', 'offset_microseconds': '259200000000',
            'semantic_kind': 'relative_offset', 'sign': '+', 'normalization_status': 'EXACT', 'policy': P},
    'T11': {'support': {'local_date': '2026-09-14', 'lower_local': '2026-09-14T00:00:00',
                        'upper_local': '2026-09-15T00:00:00', 'lower_inclusive': True, 'upper_inclusive': False,
                        'clock': 'source-local-unknown-offset'},
            'utc_instant': None, 'invent_midnight_event': False, 'normalization_status': 'BOUNDED', 'policy': P},
    'T12': {'normalization_status': 'UNRESOLVED', 'reasons': ['UNKNOWN_EPOCH', 'UNKNOWN_UNIT'], 'policy': P},
    'T13': {'top_coded': True, 'exact_age': None, 'birthday': None, 'age_category': 'MIMIC_IV_OVER_89',
            'age_at_anchor': {'years_min': 90, 'years_min_inclusive': True, 'years_max': None,
                              'holds_at': 'some date in anchor_year'},
            'birth_date_bounds': {'lower': None, 'upper': '2060-12-31', 'inclusive': 'upper', 'granularity': 'day'},
            'clock_kind': 'mimic-shifted-patient-local', 'normalization_status': 'BOUNDED',
            'policy_detail': 'mimic-iv-anchor-age-v1', 'policy': P},
    'T14': {'normalization_status': 'UNRESOLVED',
            'requires': 'elapsed convention or anchored calendar/age interpretation',
            'reason': 'AMBIGUOUS_CALENDAR_UNIT', 'policy': P},
    'T15': {'difference_hours': '3', 'difference_microseconds': '10800000000',
            'preserve_shared_anchor_dependency': True, 'anchor': 'A', 'semantic_kind': 'relative_offset',
            'normalization_status': 'EXACT',
            'constraints': [{'id': 'A-x1-x0-upper', 'left_var': 'x1', 'right_var': 'x0', 'upper_us': 10800000000,
                             'source_key': 'resolve_relative:A:x1-x0'},
                            {'id': 'A-x1-x0-lower', 'left_var': 'x0', 'right_var': 'x1', 'upper_us': -10800000000,
                             'source_key': 'resolve_relative:A:x1-x0'}],
            'policy': P},
    'T16': {'calendar_date': '2025-02-28', 'convert_to_fixed_seconds': False, 'clamped': True,
            'normalization_status': 'EXACT', 'policy': P},
}

# Frozen literals of plan v2.1 (sections 2 to 5).
E_TABLE = {1: (365, 366), 60: (21914, 21915), 61: (22279, 22281), 65: (23740, 23742), 89: (32506, 32508),
           90: (32871, 32873), 104: (37984, 37986), 105: (38349, 38352), 111: (40540, 40543)}
A60_Y2150 = {'lower': '2088-12-31', 'upper': '2090-12-31'}
TOP_ROWS = {  # Y = 2150, U = 2060-12-31: (>= 89, >= 90, "90+", [80, 90))
    '2150-01-01': ('possible', 'possible', 'possible', 'possible'),
    '2150-01-02': ('certain', 'possible', 'possible', 'possible'),
    '2150-06-01': ('certain', 'possible', 'possible', 'possible'),
    '2151-01-01': ('certain', 'possible', 'possible', 'possible'),
    '2151-01-02': ('certain', 'certain', 'certain', 'impossible'),
}
CAP_110_LOWER = '2039-01-01'
GAP_65 = (2_051_308_800_000_000, 2_051_049_600_000_001)
LEAP_AGE_1 = ('2023-03-01', '2024-02-29')          # age 1 at 2025-02-28 under clamp
MONTHS_780 = ('1961-08-15', '1961-09-14')          # age 780 months at 2026-09-14
PL1_US = (31_536_000_000_000, 31_622_399_999_999)
PL1_X_US = 2_082_931_199_999_999
SANTIAGO = ('2026-09-06T04:00:00Z', '2026-09-07T03:00:00Z')
SHIFT_WITNESS = {'real_birth': date(1952, 2, 1), 'real_reference': date(2013, 1, 31), 'shift_days': 50_008,
                 'shifted_birth': date(2088, 12, 31), 'shifted_reference': date(2150, 1, 1)}


def cases():
    return {case['id']: case for case in json.loads(CASES.read_text())['cases']}


def check_full(test, case_id, out):
    expected = FULL[case_id]
    test.assertEqual(set(out), set(expected), case_id)
    for key, value in expected.items():
        if value is RECORDED:
            test.assertIsInstance(out[key], str, case_id)
            test.assertTrue(out[key], case_id)
        else:
            test.assertEqual(out[key], value, (case_id, key))


def matches_full(case_id, out):
    expected = FULL[case_id]
    if set(out) != set(expected):
        return False
    return all(value is RECORDED or out[key] == value for key, value in expected.items())


# ---------------------------------------------------------------- independent oracles

MONTH_DAYS = (31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31)


def o_leap(year):
    return year % 4 == 0 and (year % 100 != 0 or year % 400 == 0)


def o_month_length(year, month):
    return 29 if month == 2 and o_leap(year) else MONTH_DAYS[month - 1]


def o_add_months(day, months, policy):
    """Oracle: explicit month-length table and leap rule."""
    total = day.year * 12 + day.month - 1 + months
    year, month = total // 12, total % 12 + 1
    length = o_month_length(year, month)
    if day.day <= length:
        return date(year, month, day.day)
    if policy == 'clamp_last_day':
        return date(year, month, length)
    return date(year + (month == 12), month % 12 + 1, 1)


def walk_add_months(day, months, policy):
    """Oracle by walking day by day through the calendar (only for small month counts)."""
    step = 1 if months >= 0 else -1
    cursor, crossed = day, 0
    while crossed != months:
        cursor += timedelta(days=step)
        if (step > 0 and cursor.day == 1) or (step < 0 and (cursor + timedelta(days=1)).day == 1):
            crossed += step
    # cursor is now in the target month (on its first day going forward, its last day going back)
    first = cursor.replace(day=1)
    length = 0
    probe = first
    while probe.month == first.month:
        length += 1
        probe += timedelta(days=1)
    if day.day <= length:
        return first.replace(day=day.day)
    return first.replace(day=length) if policy == 'clamp_last_day' else probe


def o_age(birth, reference, policy, step=12):
    count = 0
    while o_add_months(birth, (count + 1) * step, policy) <= reference:
        count += 1
    return count


def o_age_fast(birth, reference, policy):
    """Completed years by the oracle add, starting near the answer."""
    count = max(reference.year - birth.year - 1, 0)
    while count > 0 and o_add_months(birth, count * 12, policy) > reference:
        count -= 1
    while o_add_months(birth, (count + 1) * 12, policy) <= reference:
        count += 1
    return count


def o_span(start, years, policy):
    return o_add_months(start, 12 * years, policy).toordinal() - start.toordinal()


CYCLE = [date.fromordinal(date(2000, 1, 1).toordinal() + i) for i in range(146_097)]


class Declarative(unittest.TestCase):
    """C1: the 16 cases, as the file gives them and as the plan froze them."""

    def test_cases_file_is_pinned(self):
        self.assertEqual(hashlib.sha256(CASES.read_bytes()).hexdigest(), CASES_SHA256)
        self.assertEqual(sorted(cases()), ['T%02d' % i for i in range(1, 17)])

    def test_file_expected_keys(self):
        for case_id, case in cases().items():
            out = tn.normalize_case(case['input'])
            for key, value in case['expected'].items():
                if (case_id, key) in PROSE:
                    self.assertEqual(value, PROSE[(case_id, key)], (case_id, key))
                else:
                    self.assertIn(key, out, (case_id, key))
                    self.assertEqual(out[key], value, (case_id, key))

    def test_prose_set_is_exact(self):
        prose = {(cid, key) for cid, case in cases().items() for key, value in case['expected'].items()
                 if isinstance(value, str) and ' ' in value and key not in ('requires',)}
        self.assertEqual(prose, set(PROSE))

    def test_full_frozen_outputs(self):
        for case_id, case in cases().items():
            check_full(self, case_id, tn.normalize_case(case['input']))

    def test_unknown_shape(self):
        with self.assertRaisesRegex(tn.NormalizationError, 'UNSUPPORTED_CASE_SHAPE'):
            tn.normalize_case({'duration': '1'})


class SpecTable(unittest.TestCase):
    """C2: the pairs of 2.1 section 6."""

    def test_equal_durations(self):
        self.assertEqual(tn.elapsed_us('90', 'min'), tn.elapsed_us('5400000', 'ms'))
        self.assertEqual(tn.elapsed_us('1', 'wk'), tn.elapsed_us('168', 'h'))
        self.assertEqual(tn.elapsed_us('1', 'weeks'), 604_800_000_000)

    def test_same_instant_distinct_sources(self):
        a, b = tn.instant('2026-09-14T10:00:00+02:00'), tn.instant('2026-09-14T08:00:00Z')
        self.assertEqual(a['utc'], b['utc'])
        self.assertNotEqual(a['raw_value'], b['raw_value'])

    def test_years_and_months_are_distinct_conventions(self):
        years = tn.age_domain('65', 'calendar_year', 'completed', '2026-09-14')['birth_date_bounds']
        months = tn.age_domain('780', 'calendar_month', 'completed', '2026-09-14')['birth_date_bounds']
        self.assertEqual((months['lower'], months['upper']), MONTHS_780)
        self.assertNotEqual((years['lower'], years['upper']), (months['lower'], months['upper']))
        self.assertTrue(years['lower'] <= months['lower'] and months['upper'] <= years['upper'])
        self.assertTrue(years['lower'] < months['lower'])

    def test_hospital_day_is_not_elapsed(self):
        day = tn.ordinal_day('3', 'hospital day', 'one_based_local_calendar', '2026-09-14T18:00:00')
        elapsed = tn.offset_from_anchor('72', 'h', 'elapsed', '2026-09-14T18:00:00Z')
        self.assertFalse(day['is_elapsed_72_hours'])
        self.assertEqual(elapsed['instant'], '2026-09-17T18:00:00Z')
        self.assertNotEqual(day['support']['lower_local'][:10], elapsed['instant'][:10])

    def test_shifted_clocks_and_epochs_are_not_aligned(self):
        a = {'clock_id': 'p1', 'kind': tn.SHIFTED, 'scope': 'patient:p1'}
        b = {'clock_id': 'p2', 'kind': tn.SHIFTED, 'scope': 'patient:p2'}
        result = tn.clock_difference(a, '2150-01-01T00:00:00', b, '2150-01-01T00:00:00')
        self.assertEqual((result['normalization_status'], result['reason']), ('UNRESOLVED', 'INCOMPARABLE_CLOCKS'))
        self.assertEqual(tn.epoch('1789392000000', None, None)['reasons'], ['UNKNOWN_EPOCH', 'UNKNOWN_UNIT'])
        self.assertEqual(tn.epoch('1789392000000', 'unix', 'ms')['utc'], '2026-09-14T13:20:00Z')

    def test_source_date_is_not_a_midnight_event(self):
        out = tn.date_support('2026-09-14', 'measurement occurrence', 'patient-local')
        self.assertIsNone(out['utc_instant'])
        self.assertFalse(out['invent_midnight_event'])


class Oracles(unittest.TestCase):
    """C3: independent oracles (S1, S3, R-S1, R-S2)."""

    def test_calendar_add_every_start_date(self):
        deltas = (1, -1, 12, -12, 48, -48, 1200, -1200)
        for policy in tn.POLICIES:
            add = tn._add_months
            for day in CYCLE:
                for delta in deltas:
                    got = add(day, delta, policy)[0]
                    if got != o_add_months(day, delta, policy):
                        self.fail((policy, day, delta, got))
        self.assertEqual(tn.calendar_add('2024-01-31', 'add_calendar_months', 1, 'march_first')['calendar_date'],
                         '2024-03-01')
        self.assertEqual(tn.calendar_add('2024-03-31', 'add_calendar_months', 1, 'roll_to_next_month_first')['calendar_date'],
                         '2024-05-01')

    def test_calendar_add_by_walking(self):
        rng = random.Random()
        for seed in range(1001, 1101):
            rng.seed(seed)
            for _ in range(20):
                day = CYCLE[rng.randrange(len(CYCLE))]
                for policy in tn.POLICIES:
                    for delta in (1, -1, 12, -12):
                        self.assertEqual(tn._add_months(day, delta, policy)[0], walk_add_months(day, delta, policy),
                                         (seed, day, delta, policy))

    def test_envelope_table(self):
        for n, pair in E_TABLE.items():
            for policy in tn.POLICIES:
                self.assertEqual(tn.year_envelope(n, policy), pair, (n, policy))
        # every start date of the cycle, for the frozen n and a few more
        for n in sorted(set(E_TABLE) | {0, 2, 3, 4, 8, 91, 130}):
            for policy in tn.POLICIES:
                spans = [o_span(day, n, policy) for day in CYCLE]
                self.assertEqual(tn.year_envelope(n, policy), (min(spans), max(spans)), (n, policy))
        # every n up to 130, over the first and last day of every month and every 29 February of the cycle
        sample = [d for d in CYCLE if d.day == 1 or (d + timedelta(days=1)).day == 1 or (d.month, d.day) == (2, 29)]
        widths = {}
        for n in range(131):
            spans = [o_span(day, n, 'clamp_last_day') for day in sample]
            self.assertEqual(tn.year_envelope(n), (min(spans), max(spans)), n)
            low, high = tn.year_envelope(n)
            widths[n] = high - low
        self.assertEqual(max(widths[n] for n in range(105)), 2)
        self.assertEqual(max(widths[n] for n in range(105, 131)), 3)
        self.assertEqual(widths[105], 3)

    def test_age_domain_against_enumeration(self):
        # Birth dates are enumerated over the bounds widened by 400 days on each side; the age is monotone in the
        # birth date (test_age_is_monotone), so no date further out can have the age.
        rng = random.Random()
        for seed in range(1101, 1301):
            rng.seed(seed)
            n = rng.randrange(0, 120)
            reference = date(1900, 1, 1) + timedelta(days=rng.randrange(0, 200 * 365))
            if (seed % 7) == 0:
                reference = date(rng.randrange(1904, 2096, 4), 2, rng.choice((28, 29)))
            for policy in tn.POLICIES:
                out = tn.age_domain(str(n), 'calendar_year', 'completed', reference.isoformat(), policy)
                low = date.fromisoformat(out['birth_date_bounds']['lower'])
                high = date.fromisoformat(out['birth_date_bounds']['upper'])
                day = low - timedelta(days=400)
                while day <= min(high + timedelta(days=400), reference):
                    inside = low <= day <= high
                    self.assertEqual(o_age_fast(day, reference, policy) == n, inside, (seed, policy, day))
                    day += timedelta(days=1)
        out = tn.age_domain('1', 'calendar_year', 'completed', '2025-02-28')['birth_date_bounds']
        self.assertEqual((out['lower'], out['upper']), LEAP_AGE_1)

    def test_age_is_monotone(self):
        rng = random.Random(4242)
        for _ in range(3000):
            birth = CYCLE[rng.randrange(len(CYCLE))] - timedelta(days=rng.randrange(0, 40000))
            reference = birth + timedelta(days=rng.randrange(0, 40000))
            for policy in tn.POLICIES:
                age = tn.completed_age(birth, reference, policy)
                self.assertEqual(age, o_age_fast(birth, reference, policy))
                self.assertGreaterEqual(age, tn.completed_age(min(birth + timedelta(days=1), reference), reference, policy))
                self.assertLessEqual(age, tn.completed_age(birth, reference + timedelta(days=1), policy))

    def test_mimic_window_and_witness(self):
        out = tn.mimic_anchor_age(60, 2150)['birth_date_bounds']
        self.assertEqual({k: out[k] for k in ('lower', 'upper')}, A60_Y2150)
        w = SHIFT_WITNESS
        self.assertEqual(o_span(w['real_birth'], 61, 'clamp_last_day'), E_TABLE[61][1])
        self.assertEqual(o_age_fast(w['real_birth'], w['real_reference'], 'clamp_last_day'), 60)
        shift = timedelta(days=w['shift_days'])
        self.assertEqual(w['real_birth'] + shift, w['shifted_birth'])
        self.assertEqual(w['real_reference'] + shift, w['shifted_reference'])
        self.assertTrue(out['lower'] <= w['shifted_birth'].isoformat() <= out['upper'])

    def test_mimic_soundness(self):
        rng = random.Random()
        for seed in range(1601, 1801):
            rng.seed(seed)
            age, year = rng.randrange(18, 90), rng.randrange(2110, 2211)
            shifted_reference = date(year, 1, 1) + timedelta(days=rng.randrange(0, 365 + calendar.isleap(year)))
            real_reference = date(rng.randrange(2008, 2020), 1, 1) + timedelta(days=rng.randrange(0, 365))
            shift = (shifted_reference - real_reference).days
            low = o_add_months(real_reference, -12 * (age + 1), 'clamp_last_day')
            births = [low + timedelta(days=i) for i in range(-3, 372)]
            births = [b for b in births if o_age_fast(b, real_reference, 'clamp_last_day') == age]
            birth = rng.choice(births)
            bounds = tn.mimic_anchor_age(age, year)['birth_date_bounds']
            shifted = (birth + timedelta(days=shift)).isoformat()
            self.assertTrue(bounds['lower'] <= shifted <= bounds['upper'], (seed, age, year, shifted, bounds))

    def test_mimic_extremes(self):
        triples = [(18, 2110, 2008), (25, 2120, 2009), (33, 2131, 2010), (40, 2140, 2011), (47, 2149, 2012),
                   (55, 2153, 2013), (60, 2150, 2013), (61, 2160, 2014), (66, 2166, 2015), (70, 2170, 2016),
                   (72, 2177, 2017), (75, 2181, 2018), (78, 2188, 2019), (80, 2190, 2008), (82, 2195, 2009),
                   (84, 2199, 2010), (86, 2201, 2011), (87, 2204, 2012), (88, 2207, 2013), (89, 2210, 2019)]
        for age, year, real_year in triples:
            shift = date(year, 1, 1).toordinal() - date(real_year, 1, 1).toordinal() + (age % 5)
            lows, highs = [], []
            day = date(year, 1, 1)
            while day.year == year:
                real = day - timedelta(days=shift)
                low = o_add_months(real, -12 * (age + 1), 'clamp_last_day') - timedelta(days=3)
                ages = [(low + timedelta(days=i)) for i in range(0, 375)]
                born = [b for b in ages if date(1901, 1, 1) <= b <= date(2099, 12, 31)
                        and o_age_fast(b, real, 'clamp_last_day') == age]
                if born:
                    lows.append(born[0] + timedelta(days=shift))
                    highs.append(born[-1] + timedelta(days=shift))
                day += timedelta(days=1)
            bounds = tn.mimic_anchor_age(age, year)['birth_date_bounds']
            lower, upper = date.fromisoformat(bounds['lower']), date.fromisoformat(bounds['upper'])
            reach_low, reach_high = min(lows), max(highs)
            self.assertTrue(lower <= reach_low and reach_high <= upper, (age, year))
            slack_low = E_slack(age + 1)
            slack_high = E_slack(age)
            self.assertLessEqual((reach_low - lower).days, slack_low, (age, year, reach_low, lower))
            self.assertLessEqual((upper - reach_high).days, slack_high, (age, year, reach_high, upper))

    def test_age_condition_against_oracle(self):
        rng = random.Random()
        for seed in range(1301, 1601):
            rng.seed(seed)
            self.check_condition_case(rng, seed)

    def check_condition_case(self, rng, seed):
        top = seed % 10 == 0
        n = rng.randrange(18, 100)
        upper = date(2050, 1, 1) + timedelta(days=rng.randrange(0, 365 * 20))
        lower = None if top else upper - timedelta(days=rng.randrange(0, 40))
        at_lo = upper + timedelta(days=year_days(n) + rng.randrange(-20, 20))
        at_hi = at_lo + timedelta(days=rng.randrange(0, 10))
        birth = {'lower': None if lower is None else lower.isoformat(), 'upper': upper.isoformat()}
        kind = tn.SHIFTED if seed % 3 else 'patient-local'
        got = tn.age_condition(birth, [at_lo.isoformat(), at_hi.isoformat()], 'ge', n, clock_kind=kind)['result']
        floor = upper - timedelta(days=365 * 50) if lower is None else lower
        if kind == 'patient-local':
            ages = [o_age_fast(b, t, 'clamp_last_day') for b in days(floor, upper) if lower is not None or b in (floor, upper)
                    for t in days(at_lo, at_hi)]
            certain, possible = min(ages) >= n, max(ages) >= n
            if lower is None:
                possible = True
            expected = 'certain' if certain else 'possible' if possible else 'impossible'
            self.assertEqual(got, expected, (seed, kind))
            return
        # Shifted clock: the real calendar is the shifted one moved by a whole number of days k.
        e_min_start, e_max_start = extreme_starts(n)
        alignments = {k * 3653 + 17 * k for k in range(-20, 20)}
        alignments |= {(floor - e_min_start).days, (upper - e_min_start).days,
                       (floor - e_max_start).days, (upper - e_max_start).days}
        outcomes = set()
        for k in alignments:
            shift = timedelta(days=k)
            for b in ((floor, upper) if lower is None else days(lower, upper)):
                for t in (at_lo, at_hi):
                    outcomes.add(o_age_fast(b - shift, t - shift, 'clamp_last_day') >= n)
        if got == 'certain':
            self.assertEqual(outcomes, {True}, seed)
        elif got == 'impossible':
            self.assertEqual(outcomes, {False}, seed)
        else:
            self.assertEqual(outcomes, {True, False}, ('tightness', seed))
        if lower is None:
            self.assertIsNone(tn.age_condition(birth, at_lo.isoformat(), 'ge', n, clock_kind=kind)['age_possible_max'])

    def test_amsterdam_2026_day_lengths(self):
        day = date(2026, 1, 1)
        while day.year == 2026:
            span = tn.day_span(day, 'Europe/Amsterdam')
            hours = int(span['elapsed_microseconds']) // 3_600_000_000
            expected = {date(2026, 3, 29): 23, date(2026, 10, 25): 25}.get(day, 24)
            self.assertEqual(hours, expected, day)
            day += timedelta(days=1)


_EXTREMES = {}


def extreme_starts(n):
    """Start dates whose n-year span (by the oracle) attains E_min(n) and E_max(n)."""
    if n not in _EXTREMES:
        starts = [d for d in CYCLE if (d.month, d.day) in ((1, 1), (3, 1), (2, 29))]
        spans = {d: o_span(d, n, 'clamp_last_day') for d in starts}
        low, high = tn.year_envelope(n)
        _EXTREMES[n] = (next(d for d in starts if spans[d] == low), next(d for d in starts if spans[d] == high))
    return _EXTREMES[n]


def days(first, last):
    out, day = [], first
    while day <= last:
        out.append(day)
        day += timedelta(days=1)
    return out


def year_days(n):
    return tn.year_envelope(n)[0]


def E_slack(n):
    low, high = tn.year_envelope(n)
    return high - low


class Refusals(unittest.TestCase):
    """C4: named refusals and edges."""

    def code(self, call, code):
        with self.assertRaisesRegex(tn.NormalizationError, '^' + code + '$'):
            call()

    def test_units_and_precision(self):
        self.code(lambda: tn.elapsed_us('1', 'fortnight'), 'UNKNOWN_UNIT')
        self.code(lambda: tn.elapsed_us('0.0000001', 's'), 'UNSUPPORTED_PRECISION')
        self.code(lambda: tn.elapsed_us('-2', 'h'), 'NEGATIVE_DURATION')
        self.code(lambda: tn.elapsed_us('1', 'year'), 'AMBIGUOUS_CALENDAR_UNIT')
        self.code(lambda: tn.elapsed_us('9' * 30, 'wk'), 'INTEGER_MICROSECONDS_REQUIRED')
        out = tn.instant('2026-09-14T10:00:00.1234567+02:00')
        self.assertEqual((out['normalization_status'], out['reason']), ('UNSUPPORTED', 'UNSUPPORTED_PRECISION'))

    def test_leap_second_and_unknown_offset(self):
        out = tn.instant('2016-12-31T23:59:60Z')
        self.assertEqual((out['normalization_status'], out['reason']), ('UNSUPPORTED', 'LEAP_SECOND_UNSUPPORTED'))
        out = tn.instant('2026-09-14T10:00:00-00:00')
        self.assertEqual((out['normalization_status'], out['reason']), ('UNRESOLVED', 'UNKNOWN_TIMEZONE_OFFSET'))
        out = tn.instant('2026-09-14T10:00:00+05:00', 'Europe/Amsterdam')
        self.assertEqual((out['normalization_status'], out['reason']), ('INVALID', 'INCONSISTENT_ZONE_OFFSET'))
        self.assertEqual(tn.instant('2026-09-14T10:00:00+02:00', 'Europe/Amsterdam')['normalization_status'], 'EXACT')

    def test_anchors(self):
        missing = tn.resolve_relative([{'id': 'x', 'anchor': 'B', 'offset': '1', 'unit': 'h'}], {'A': None})
        self.assertEqual(missing['reason'], 'MISSING_ANCHOR')
        cyclic = tn.resolve_relative([{'id': 'x', 'anchor': 'y', 'offset': '1', 'unit': 'h'},
                                      {'id': 'y', 'anchor': 'x', 'offset': '1', 'unit': 'h'}], {'A': None})
        self.assertEqual(cyclic['reason'], 'CYCLIC_ANCHOR')
        negative = tn.offset_from_anchor('-2', 'h', 'elapsed', '2026-09-14T18:00:00Z')
        self.assertEqual((negative['semantic_kind'], negative['sign'], negative['instant']),
                         ('relative_offset', '-', '2026-09-14T16:00:00Z'))
        chained = tn.resolve_relative([{'id': 'x', 'anchor': 'A', 'offset': '2', 'unit': 'h'},
                                       {'id': 'y', 'anchor': 'x', 'offset': '30', 'unit': 'min', 'sign': '-'}],
                                      {'A': {'lower_us': 0, 'upper_us': 10}})
        self.assertEqual([(v['id'], v['lower_us'], v['upper_us']) for v in chained['variables']],
                         [('x', 7_200_000_000, 7_200_000_010), ('y', 5_400_000_000, 5_400_000_010)])
        self.assertEqual(chained['constraints'][0]['upper_us'], -1_800_000_000)

    def test_ages(self):
        birth = {'lower': '1960-01-01', 'upper': '1960-01-01'}
        self.assertEqual(tn.age_condition(birth, '2026-01-01', 'ge', 65, clock_kind='utc')['reason'], 'MISSING_AGE_ZONE')
        self.assertEqual(tn.age_condition(birth, '2026-01-01', 'ge', 65, clock_kind='utc', age_zone='UTC')['result'],
                         'certain')
        top = tn.mimic_anchor_age(91, 2150)
        clock = {'clock_id': 'c', 'kind': tn.SHIFTED, 'origin': '2060-01-01T00:00:00', 'origin_source_key': 'k'}
        out = tn.to_variable(top['birth_date_bounds'], clock, id='b', patient_id='p', episode_id='e', source_key='s')
        self.assertEqual((out['normalization_status'], out['reason']), ('UNSUPPORTED', 'TOP_CODED_UNBOUNDED'))
        capped = tn.mimic_anchor_age(91, 2150, max_age_years=110)
        self.assertEqual(capped['birth_date_bounds']['lower'], CAP_110_LOWER)
        self.assertEqual(capped['assumption']['max_age_years'], 110)
        for value in (17, 90, 92):
            out = tn.mimic_anchor_age(value, 2150)
            self.assertEqual((out['normalization_status'], out['reason']), ('INVALID', 'MIMIC_ANCHOR_AGE_NOT_RELEASED'))
        self.assertEqual(tn.age_gap_bounds(65, 'zone:Europe/Amsterdam')['reason'], 'AGE_GAP_ZONE_CLOCK')
        self.assertEqual(tn.age_gap_bounds(65, 'utc')['reason'], 'MISSING_AGE_ZONE')
        gap = tn.age_gap_bounds(65, 'utc', age_zone='UTC')
        self.assertEqual((gap['certain_min_us'], gap['possible_min_us']), GAP_65)
        gap = tn.age_gap_bounds(65, tn.SHIFTED)
        self.assertEqual((gap['certain_min_us'], gap['possible_min_us']), GAP_65)

    def test_top_coded_dated_rows(self):
        birth = tn.mimic_anchor_age(91, 2150)['birth_date_bounds']
        for day, row in TOP_ROWS.items():
            got = tuple(tn.age_condition(birth, day, op, years, clock_kind=tn.SHIFTED)['result']
                        for op, years in (('ge', 89), ('ge', 90), ('in_band', [90, None]), ('in_band', [80, 90])))
            self.assertEqual(got, row, day)
        later = tn.age_condition(birth, '2151-01-02', 'eq', 91, clock_kind=tn.SHIFTED)
        self.assertEqual(later['result'], 'possible')
        self.assertEqual(tn.age_condition(birth, '2151-01-02', 'lt', 90, clock_kind=tn.SHIFTED)['result'], 'impossible')

    def test_missing_midnight(self):
        span = tn.day_span('2026-09-06', 'America/Santiago')
        self.assertEqual((span['lower_utc'], span['upper_utc']), SANTIAGO)
        self.assertEqual(span['elapsed_microseconds'], '82800000000')

    def test_tzdb_version_unknown(self):
        def missing(name):
            raise tn.importlib_metadata.PackageNotFoundError(name)
        with mock.patch.object(zoneinfo, 'TZPATH', ()), mock.patch.object(tn.importlib_metadata, 'version', missing):
            self.assertIsNone(tn.tzdb_version())
            out = tn.normalize_case(cases()['T05']['input'])
            self.assertEqual((out['normalization_status'], out['reason']), ('UNSUPPORTED', 'TZDB_VERSION_UNKNOWN'))
        self.assertTrue(tn.tzdb_version())


class Idempotence(unittest.TestCase):
    """C5."""

    def test_renormalizing_and_display(self):
        first = tn.instant('2026-09-14T10:00:00+02:00')
        again = tn.instant(first['utc'])
        self.assertEqual(first['utc'], again['utc'])
        shown = datetime.fromisoformat(first['utc'].replace('Z', '+00:00')).astimezone(zoneinfo.ZoneInfo('Europe/Amsterdam'))
        self.assertEqual(tn.instant(shown.isoformat())['utc'], first['utc'])
        bounds = tn.age_domain('65', 'calendar_year', 'completed', '2026-09-14')['birth_date_bounds']
        support = tn.date_support(bounds['lower'], 'birth', 'patient-local')['support']
        self.assertEqual(support['lower_local'][:10], bounds['lower'])
        clock = {'clock_id': 'c', 'kind': 'patient-local', 'origin': '1960-01-01T00:00:00', 'origin_source_key': 'k'}
        one = tn.to_variable(bounds, clock, id='b', patient_id='p', episode_id='e', source_key='s')
        two = tn.to_variable({'lower_local': one['variable']['local_lower'], 'upper_local': bounds['half_open'][1] + 'T00:00:00'},
                             clock, id='b', patient_id='p', episode_id='e', source_key='s')
        self.assertEqual((one['lower_us'], one['upper_us']), (two['lower_us'], two['upper_us']))


# ---------------------------------------------------------------- C6: unchanged profiles

ORIGIN = '2060-01-01T00:00:00'
NAIVE_CLOCK = {'clock_id': 'c', 'kind': 'patient-local', 'origin': ORIGIN, 'origin_source_key': 'fixture'}


def birth_day(day='2060-12-31', clock=NAIVE_CLOCK, patient='p'):
    return tn.to_variable({'lower': day, 'upper': day}, clock, id='birth', patient_id=patient, episode_id='e',
                          source_key='fixture:birth')


def local_source(birth, x_label, patient='p'):
    xe = (datetime.fromisoformat(x_label) + timedelta(microseconds=1)).isoformat(timespec='microseconds')
    variables = [birth['variable'],
                 {'id': 'X', 'patient_id': patient, 'episode_id': 'e', 'clock_id': 'c', 'source_key': 'fixture:X',
                  'local_lower': x_label, 'local_upper': x_label},
                 {'id': 'Xe', 'patient_id': patient, 'episode_id': 'e', 'clock_id': 'c', 'source_key': 'fixture:Xe',
                  'local_lower': xe, 'local_upper': xe}]
    return {'profile': 'patient-local-interval-1.0', 'dataset_id': 'w11-fixture', 'snapshot_id': 'w11',
            'clocks': [birth['clock']], 'variables': variables,
            'events': [{'id': 'x', 'record_id': 'R-x', 'patient_id': patient, 'episode_id': 'e',
                        'event_kind': 'specimen_collection', 'status': 'performed', 'start_var': 'X',
                        'end_var': 'Xe', 'source_key': 'fixture:x'}],
            'constraints': []}


def classify(source, compile_source, minimum):
    network = compile_source(source)[3][('p', 'e')]
    return cohort.classify(network, [Edge('q', 'birth', 'X', -minimum)], [])['status']


def age_status(source, compile_source, years=65):
    gap = tn.age_gap_bounds(years, 'patient-local')
    if classify(source, compile_source, gap['certain_min_us']) == 'CERTAIN':
        return 'certain'
    if classify(source, compile_source, gap['possible_min_us']) == 'IMPOSSIBLE':
        return 'impossible'
    return 'possible'


class Interop(unittest.TestCase):

    def test_pl1_boundary(self):
        birth = birth_day()
        self.assertEqual((birth['variable']['local_lower'], birth['variable']['local_upper']),
                         ('2060-12-31T00:00:00', '2060-12-31T23:59:59.999999'))
        source = local_source(birth, '2126-01-02T23:59:59.999999')
        derived = local.normalize(source)
        found = {v['id']: v for v in derived['variables']}
        self.assertEqual((found['birth']['lower_us'], found['birth']['upper_us']), PL1_US)
        self.assertEqual((birth['lower_us'], birth['upper_us']), PL1_US)
        self.assertEqual(found['X']['lower_us'], PL1_X_US)
        self.assertEqual(PL1_X_US - PL1_US[1], E_TABLE[65][1] * D)
        self.assertEqual(classify(source, local.compile_source, GAP_65[0]), 'CERTAIN')

    def test_three_patients_at_both_bounds(self):
        expected = {'2126-01-02T23:59:59.999999': 'certain', '2125-12-31T12:00:00': 'possible',
                    '2125-12-29T00:00:00': 'impossible'}
        for label, status in expected.items():
            source = local_source(birth_day(), label)
            self.assertEqual(age_status(source, local.compile_source), status, label)
            by_date = tn.age_condition({'lower': '2060-12-31', 'upper': '2060-12-31'}, label[:10], 'ge', 65,
                                       clock_kind=tn.SHIFTED)['result']
            self.assertEqual(by_date, status, label)

    def test_utc_fixture_in_bounded_profile(self):
        clock = {'clock_id': 'c', 'kind': 'utc', 'origin': ORIGIN + 'Z'}
        birth = birth_day(clock=clock)
        self.assertEqual(birth['profile'], 'bounded-interval-1.0')
        self.assertEqual((birth['lower_us'], birth['upper_us']), PL1_US)
        x = {'id': 'X', 'patient_id': 'p', 'episode_id': 'e', 'clock_id': 'c', 'lower_us': PL1_X_US,
             'upper_us': PL1_X_US, 'source_key': 'fixture:X'}
        xe = {**x, 'id': 'Xe', 'lower_us': PL1_X_US + 1, 'upper_us': PL1_X_US + 1, 'source_key': 'fixture:Xe'}
        source = {'profile': 'bounded-interval-1.0', 'dataset_id': 'w11-fixture', 'snapshot_id': 'w11',
                  'clocks': [birth['clock']], 'variables': [birth['variable'], x, xe],
                  'events': [{'id': 'x', 'record_id': 'R-x', 'patient_id': 'p', 'episode_id': 'e',
                              'event_kind': 'specimen_collection', 'status': 'performed', 'start_var': 'X',
                              'end_var': 'Xe', 'source_key': 'fixture:x'}],
                  'constraints': []}
        self.assertEqual(classify(source, bt.compile_source, GAP_65[0]), 'CERTAIN')

    def test_t15_constraints_compile_in_both_profiles(self):
        constraints = FULL['T15']['constraints']
        hour = 3_600_000_000
        bounded = {'profile': 'bounded-interval-1.0', 'dataset_id': 'w11', 'snapshot_id': 'w11',
                   'clocks': [{'clock_id': 'c', 'origin': ORIGIN + 'Z', 'scope': 'patient:p',
                               'policy': 'offset-datetime-microseconds-v1'}],
                   'variables': [{'id': 'x0', 'patient_id': 'p', 'episode_id': 'e', 'clock_id': 'c',
                                  'lower_us': 2 * hour, 'upper_us': 3 * hour, 'source_key': 'k'},
                                 {'id': 'x1', 'patient_id': 'p', 'episode_id': 'e', 'clock_id': 'c',
                                  'lower_us': 5 * hour, 'upper_us': 6 * hour, 'source_key': 'k'}],
                   'events': [{'id': 'v', 'record_id': 'R', 'patient_id': 'p', 'episode_id': 'e',
                               'event_kind': 'infusion', 'status': 'performed', 'start_var': 'x0', 'end_var': 'x1',
                               'source_key': 'k'}],
                   'constraints': constraints}
        local_version = json.loads(json.dumps(bounded))
        local_version['profile'] = 'patient-local-interval-1.0'
        local_version['clocks'] = [{'clock_id': 'c', 'origin': ORIGIN, 'scope': 'patient:p',
                                    'policy': 'patient-local-calendar-microseconds-v1', 'origin_source_key': 'k'}]
        for variable, (low, high) in zip(local_version['variables'], ((2, 3), (5, 6))):
            del variable['lower_us'], variable['upper_us']
            variable['local_lower'] = '2060-01-01T%02d:00:00' % low
            variable['local_upper'] = '2060-01-01T%02d:00:00' % high
        for source, compile_source in ((bounded, bt.compile_source), (local_version, local.compile_source)):
            network = compile_source(source)[3][('p', 'e')]
            self.assertEqual(network.bound('x1', 'x0')[0], 3 * hour)
            self.assertEqual(network.bound('x0', 'x1')[0], -3 * hour)
            self.assertEqual(cohort.classify(network, [Edge('q', 'x0', 'x1', -3 * hour)], [])['status'], 'CERTAIN')
            self.assertEqual(compile_source(source)[0]['constraints'], constraints)


# ---------------------------------------------------------------- C7: negative controls

def mutant_365_25(day, years, policy):
    return day + timedelta(days=round(365.25 * years)), False


def mutant_forward(naive, zone):
    return [naive.replace(tzinfo=zone, fold=0).astimezone(timezone.utc)]


REAL_RESOLVE = tn._resolve_local
REAL_EPOCH = tn.epoch


def mutant_fold(naive, zone):
    return list(reversed(REAL_RESOLVE(naive, zone)))


def mutant_epoch(value, epoch, unit):
    if epoch is None and unit is None and len(value) == 13:
        return REAL_EPOCH(value, 'unix', 'ms')
    return REAL_EPOCH(value, epoch, unit)


def mutant_shifted_calendar(anchor_age, anchor_year, policy):
    return date(anchor_year - anchor_age - 1, 1, 2), date(anchor_year - anchor_age, 12, 31)


REAL_RELATIVE = tn.resolve_relative


def mutant_independent(expressions, anchors):
    out = REAL_RELATIVE(expressions, anchors)
    return {**out, 'constraints': []}


class NegativeControls(unittest.TestCase):

    def assert_killed(self, patch, witness):
        self.assertTrue(witness(), 'witness must hold on the real module')
        with patch:
            self.assertFalse(witness(), 'mutant survived')

    def case(self, case_id):
        return tn.normalize_case(cases()[case_id]['input'])

    def test_year_as_365_25_days(self):
        def witness():
            out = tn.age_domain('1', 'calendar_year', 'completed', '2025-02-28')['birth_date_bounds']
            return (out['lower'], out['upper']) == LEAP_AGE_1
        self.assert_killed(mock.patch.object(tn, '_add_years', mutant_365_25), witness)

    def test_quantity_year_as_fixed(self):
        self.assert_killed(mock.patch.dict(tn._FIXED_UNITS, {'year': 31_557_600_000_000}),
                           lambda: matches_full('T14', self.case('T14')))

    def test_nonexistent_time_shifted_forward(self):
        self.assert_killed(mock.patch.object(tn, '_resolve_local', mutant_forward),
                           lambda: matches_full('T07', self.case('T07')))

    def test_fold_order_swapped(self):
        self.assert_killed(mock.patch.object(tn, '_resolve_local', mutant_fold),
                           lambda: matches_full('T06', self.case('T06')))

    def test_epoch_inferred_from_digits(self):
        self.assert_killed(mock.patch.object(tn, 'epoch', mutant_epoch), lambda: matches_full('T12', self.case('T12')))

    def test_clamp_disabled(self):
        real = tn._add_months

        def rolled(day, months, policy):
            return real(day, months, 'roll_to_next_month_first')
        self.assert_killed(mock.patch.object(tn, '_add_months', rolled), lambda: matches_full('T16', self.case('T16')))

    def test_91_as_exact(self):
        def witness():
            birth = tn.mimic_anchor_age(91, 2150)
            if not matches_full('T13', self.case('T13')) or birth.get('birth_date_bounds', {}).get('lower') is not None:
                return False
            got = tuple(tn.age_condition(birth['birth_date_bounds'], '2151-01-02', op, years,
                                         clock_kind=tn.SHIFTED)['result']
                        for op, years in (('ge', 89), ('ge', 90), ('in_band', [90, None]), ('in_band', [80, 90])))
            return got == TOP_ROWS['2151-01-02']
        self.assert_killed(mock.patch.multiple(tn, _TOP_CODED_VALUES=frozenset(), _RELEASED_AGES=frozenset(range(18, 92))),
                           witness)

    def test_anchors_made_independent(self):
        self.assert_killed(mock.patch.object(tn, 'resolve_relative', mutant_independent),
                           lambda: matches_full('T15', self.case('T15')))

    def test_shifted_calendar_ages(self):
        def witness():
            out = tn.mimic_anchor_age(60, 2150)['birth_date_bounds']
            return ({k: out[k] for k in ('lower', 'upper')} == A60_Y2150
                    and out['lower'] <= SHIFT_WITNESS['shifted_birth'].isoformat() <= out['upper'])
        self.assert_killed(mock.patch.object(tn, '_mimic_birth_bounds', mutant_shifted_calendar), witness)

    def test_upper_minus_one_omitted(self):
        def witness():
            birth = birth_day()
            source = local_source(birth, '2126-01-02T23:59:59.999999')
            return (birth['upper_us'] == PL1_US[1]
                    and classify(source, local.compile_source, GAP_65[0]) == 'CERTAIN')
        self.assert_killed(mock.patch.object(tn, '_UPPER_INCLUSIVE_STEP_US', 0), witness)
        with mock.patch.object(tn, '_UPPER_INCLUSIVE_STEP_US', 0):
            source = local_source(birth_day(), '2126-01-02T23:59:59.999999')
            self.assertEqual(classify(source, local.compile_source, GAP_65[0]), 'POSSIBLE')

    def test_possible_decided_on_instants(self):
        def witness():
            birth = {'variable': {'id': 'birth', 'patient_id': 'p', 'episode_id': 'e', 'clock_id': 'c',
                                  'source_key': 'fixture:birth', 'local_lower': '2060-12-31T23:00:00',
                                  'local_upper': '2060-12-31T23:00:00'},
                     'clock': birth_day()['clock']}
            source = local_source(birth, '2125-12-31T00:30:00')
            gap = tn.age_gap_bounds(65, 'patient-local')
            return classify(source, local.compile_source, gap['possible_min_us']) != 'IMPOSSIBLE'
        self.assertEqual((date(2125, 12, 31) - date(2060, 12, 31)).days, E_TABLE[65][0])
        self.assert_killed(mock.patch.object(tn, '_possible_min_us', lambda e_min: e_min * D), witness)


if __name__ == '__main__':
    unittest.main()
