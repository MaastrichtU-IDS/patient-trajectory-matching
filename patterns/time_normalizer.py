"""Typed time normalization: elapsed units, instants and zones, local dates, calendar arithmetic, calendar ages,
MIMIC-IV anchor ages (91 as a top-coded category) and relative anchors (roadmap W11; issues T3, T4; TIME-001 to TIME-004).

    from patterns import time_normalizer as tn
    tn.normalize_case({"duration": "90", "unit": "min"})        # the 16 cases of examples/time-normalization-cases-2.1.json
    tn.mimic_anchor_age(60, 2150)                                # birth bounds on the patient's shifted calendar
    tn.age_condition(birth, "2151-01-02", "ge", 90, clock_kind="mimic-shifted-patient-local")

The contract is `docs/time-normalizer.md`. This module is standalone (stdlib only, no `patterns` import), changes no
existing profile and is loaded by no producer, so it binds no report. Malformed input raises `NormalizationError`
(a ValueError whose message is the code); a well-formed input that cannot be normalized returns an envelope whose
`normalization_status` is UNRESOLVED, INVALID or UNSUPPORTED, with a `reason`.
"""
from __future__ import annotations

import calendar as _calendar
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import functools
import importlib.metadata as importlib_metadata
from pathlib import Path
import re
import zoneinfo

POLICY = 'time-normalizer-1.0'
MIMIC_POLICY = 'mimic-iv-anchor-age-v1'
D = 86_400_000_000                     # one elapsed day in microseconds
MAX_US = 2**63 - 1
POLICIES = ('clamp_last_day', 'roll_to_next_month_first')
POLICY_ALIASES = {'march_first': 'roll_to_next_month_first'}
SHIFTED = 'mimic-shifted-patient-local'
NAIVE_KINDS = ('patient-local', SHIFTED)

# Fixed elapsed units (2.1 section 6), and the versioned dictionary of source labels mapped onto them.
_FIXED_UNITS = {'us': 1, 'ms': 1_000, 's': 1_000_000, 'min': 60_000_000, 'h': 3_600_000_000, 'd': D, 'wk': 7 * D}
UNIT_LABELS = {'microsecond': 'us', 'microseconds': 'us', 'millisecond': 'ms', 'milliseconds': 'ms',
               'second': 's', 'seconds': 's', 'sec': 's', 'minute': 'min', 'minutes': 'min',
               'hour': 'h', 'hours': 'h', 'hr': 'h', 'day': 'd', 'days': 'd', 'week': 'wk', 'weeks': 'wk'}
_CALENDAR_UNITS = {'year', 'years', 'yr', 'a', 'month', 'months', 'mo'}
REQUIRES_YEAR = 'elapsed convention or anchored calendar/age interpretation'

# MIMIC-IV anchor_age: 18 to 89 are released as ages; older patients are released as 91 (a category).
_RELEASED_AGES = frozenset(range(18, 90))
_TOP_CODED_VALUES = frozenset({91})
_TOP_CODED_MIN_AGE = 90

_UPPER_INCLUSIVE_STEP_US = 1           # a half-open upper end becomes an inclusive integer bound by this step
_DECIMAL = re.compile(r'[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)')
_OFFSET_DT = re.compile(r'(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2})(?:\.(\d+))?(Z|[+-]\d{2}:\d{2})')
_LOCAL_DT = re.compile(r'(\d{4}-\d{2}-\d{2})[T ](\d{2}:\d{2}:\d{2})(?:\.(\d+))?')
_DATE = re.compile(r'\d{4}-\d{2}-\d{2}')


class NormalizationError(ValueError):
    """Malformed input; the message is a stable code."""


def _require(condition, code):
    if not condition:
        raise NormalizationError(code)


def _checked_us(value):
    _require(isinstance(value, int) and -MAX_US - 1 <= value <= MAX_US, 'INTEGER_MICROSECONDS_REQUIRED')
    return value


def _env(status, **fields):
    return {**fields, 'normalization_status': status, 'policy': POLICY}


def _number(value):
    """A decimal string as an exact Fraction; floats are refused (their binary value is not the source's)."""
    _require(isinstance(value, str) and bool(_DECIMAL.fullmatch(value.strip())), 'DECIMAL_STRING_REQUIRED')
    try:
        return Fraction(Decimal(value.strip()))
    except (InvalidOperation, ValueError) as error:
        raise NormalizationError('DECIMAL_STRING_REQUIRED') from error


def _plain(fraction):
    return str(fraction.numerator) if fraction.denominator == 1 else str(Decimal(fraction.numerator) / Decimal(fraction.denominator))


def _policy(policy):
    policy = POLICY_ALIASES.get(policy, policy)
    _require(policy in POLICIES, 'UNKNOWN_CALENDAR_POLICY')
    return policy


# ---------------------------------------------------------------- elapsed durations and quantities

def elapsed_us(value, unit):
    """An elapsed duration as exact integer microseconds. Negative values are not durations (2.4 section 5)."""
    unit = UNIT_LABELS.get(unit, unit)
    if unit in _CALENDAR_UNITS and unit not in _FIXED_UNITS:
        raise NormalizationError('AMBIGUOUS_CALENDAR_UNIT')
    _require(unit in _FIXED_UNITS, 'UNKNOWN_UNIT')
    amount = _number(value)
    _require(amount >= 0, 'NEGATIVE_DURATION')
    scaled = amount * _FIXED_UNITS[unit]
    _require(scaled.denominator == 1, 'UNSUPPORTED_PRECISION')
    return _checked_us(scaled.numerator)


def duration(value, unit):
    """Cases T01 to T03."""
    return _env('EXACT', microseconds=str(elapsed_us(value, unit)), semantic_kind='elapsed_duration',
                raw_value=value, source_unit=unit)


def quantity(value, unit, semantic_kind='unspecified'):
    """A quantity whose unit may be calendar-dependent (case T14). A year or month has no fixed length until a
    convention or an anchor is named, so it stays unresolved."""
    canonical = UNIT_LABELS.get(unit, unit)
    if canonical in _FIXED_UNITS:
        amount = _number(value) * _FIXED_UNITS[canonical]
        _require(amount.denominator == 1, 'UNSUPPORTED_PRECISION')
        return _env('EXACT', microseconds=str(_checked_us(amount.numerator)), semantic_kind='elapsed_duration',
                    raw_value=value, source_unit=unit)
    if canonical in _CALENDAR_UNITS:
        return _env('UNRESOLVED', requires=REQUIRES_YEAR, reason='AMBIGUOUS_CALENDAR_UNIT')
    return _env('UNRESOLVED', reason='UNKNOWN_UNIT')


# ---------------------------------------------------------------- the tz database

def tzdb_version():
    """The IANA tz database version zoneinfo reads, or None. Never an empty string."""
    for folder in zoneinfo.TZPATH:
        path = Path(folder) / 'tzdata.zi'
        try:
            with path.open(encoding='utf-8') as handle:
                found = re.match(r'# version (\S+)', handle.readline())
        except OSError:
            continue
        if found:
            return found.group(1)
    try:
        return importlib_metadata.version('tzdata') or None
    except importlib_metadata.PackageNotFoundError:
        return None


def _zone(name):
    try:
        return zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError) as error:
        raise NormalizationError('UNKNOWN_ZONE') from error


def _utc_text(moment):
    moment = moment.astimezone(timezone.utc)
    text = moment.strftime('%Y-%m-%dT%H:%M:%S')
    return text + ('.%06d' % moment.microsecond if moment.microsecond else '') + 'Z'


def _local_text(moment):
    text = moment.strftime('%Y-%m-%dT%H:%M:%S')
    return text + ('.%06d' % moment.microsecond if moment.microsecond else '')


def _fraction_us(digits):
    if digits is None:
        return 0
    _require(digits.isdigit(), 'INVALID_DATETIME')
    if len(digits) > 6:
        raise _Unsupported('UNSUPPORTED_PRECISION')
    return int(digits.ljust(6, '0'))


class _Unsupported(Exception):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


def _parse_local(text):
    """A naive local datetime label; a leap second or sub-microsecond digits are unsupported, never truncated."""
    _require(isinstance(text, str), 'INVALID_LOCAL_DATETIME')
    found = _LOCAL_DT.fullmatch(text)
    _require(bool(found), 'INVALID_LOCAL_DATETIME')
    day, clock, digits = found.groups()
    if clock.endswith(':60'):
        raise _Unsupported('LEAP_SECOND_UNSUPPORTED')
    try:
        return datetime.fromisoformat(day + 'T' + clock).replace(microsecond=_fraction_us(digits))
    except ValueError as error:
        raise NormalizationError('INVALID_LOCAL_DATETIME') from error


def _resolve_local(naive, zone):
    """Every UTC instant whose local time in `zone` is `naive`, in fold order (0, then 1). Empty when the local time
    does not exist; two instants when it is repeated."""
    found = []
    for fold in (0, 1):
        moment = naive.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc)
        if moment.astimezone(zone).replace(tzinfo=None) == naive and moment not in found:
            found.append(moment)
    return found


def instant(text, zone=None):
    """Cases T04, T06, T07: an instant from a timestamp with an offset, or from a local time in a named zone."""
    _require(isinstance(text, str), 'INVALID_DATETIME')
    try:
        offset_match = _OFFSET_DT.fullmatch(text)
        if offset_match:
            base, digits, offset = offset_match.groups()
            if base.endswith(':60'):
                raise _Unsupported('LEAP_SECOND_UNSUPPORTED')
            micro = _fraction_us(digits)
            if offset == '-00:00':
                return _env('UNRESOLVED', reason='UNKNOWN_TIMEZONE_OFFSET', raw_value=text)
            if offset != 'Z':
                hours, minutes = int(offset[1:3]), int(offset[4:6])
                _require(minutes < 60 and (hours < 14 or (hours == 14 and minutes == 0)), 'INVALID_TIMEZONE_OFFSET')
            try:
                moment = datetime.fromisoformat(base + ('+00:00' if offset == 'Z' else offset)).replace(microsecond=micro)
            except ValueError as error:
                raise NormalizationError('INVALID_DATETIME') from error
            fields = {'utc': _utc_text(moment), 'raw_value': text, 'offset': '+00:00' if offset == 'Z' else offset}
            if zone is not None:
                version = tzdb_version()
                if version is None:
                    return _env('UNSUPPORTED', reason='TZDB_VERSION_UNKNOWN')
                if moment.astimezone(_zone(zone)).utcoffset() != moment.utcoffset():
                    return _env('INVALID', reason='INCONSISTENT_ZONE_OFFSET', raw_value=text, zone=zone, tzdb_version=version)
                fields.update(zone=zone, tzdb_version=version)
            return _env('EXACT', **fields)
        naive = _parse_local(text)
    except _Unsupported as unsupported:
        return _env('UNSUPPORTED', reason=unsupported.reason, raw_value=text)
    if zone is None:
        return _env('UNRESOLVED', reason='MISSING_ZONE_OR_OFFSET', raw_value=text)
    version = tzdb_version()
    if version is None:
        return _env('UNSUPPORTED', reason='TZDB_VERSION_UNKNOWN')
    found = _resolve_local(naive, _zone(zone))
    if not found:
        return _env('INVALID', reason='NONEXISTENT_LOCAL_TIME', tzdb_version=version)
    if len(found) > 1:
        return _env('UNRESOLVED', reason='AMBIGUOUS_LOCAL_TIME', possible_utc=[_utc_text(m) for m in found],
                    tzdb_version=version)
    return _env('EXACT', utc=_utc_text(found[0]), raw_value=text, zone=zone, tzdb_version=version)


def _unique_instant(text, zone):
    result = instant(text, zone)
    if result['normalization_status'] != 'EXACT':
        return None, result
    return datetime.fromisoformat(result['utc'].replace('Z', '+00:00')), result


def _us_between(start, end):
    delta = end - start
    return _checked_us((delta.days * 86400 + delta.seconds) * 1_000_000 + delta.microseconds)


def local_span(start, end, zone):
    """Case T05: the calendar-day and elapsed differences between two local times in one zone (distinct operators)."""
    begin, first = _unique_instant(start, zone)
    if begin is None:
        return first
    finish, second = _unique_instant(end, zone)
    if finish is None:
        return second
    elapsed = _us_between(begin, finish)
    hours = Fraction(elapsed, 3_600_000_000)
    calendar_days = (_parse_local(end).date() - _parse_local(start).date()).days
    return _env('EXACT', calendar_days=calendar_days,
                elapsed_hours=hours.numerator if hours.denominator == 1 else _plain(hours),
                elapsed_microseconds=str(elapsed), tzdb_version=first['tzdb_version'])


def _first_instant_on(day, zone):
    """The first UTC instant whose local date in `zone` is `day` (fold 0 for a repeated midnight), or None if the
    zone skipped that date."""
    midnight = datetime.combine(day, time())
    found = _resolve_local(midnight, zone)
    if found:
        return found[0]
    guess = midnight.replace(tzinfo=zone, fold=0).astimezone(timezone.utc)
    low, high = guess - timedelta(hours=30), guess + timedelta(hours=30)
    on_or_after = lambda moment: moment.astimezone(zone).date() >= day
    if on_or_after(low) or not on_or_after(high):
        return None
    while high - low > timedelta(microseconds=1):
        middle = low + (high - low) // 2
        if on_or_after(middle):
            high = middle
        else:
            low = middle
    return high if high.astimezone(zone).date() == day else None


def day_span(day, zone):
    """A local date in a named zone as the half-open UTC span [first instant on `day`, first instant on the next day)."""
    day = _date(day)
    version = tzdb_version()
    if version is None:
        return _env('UNSUPPORTED', reason='TZDB_VERSION_UNKNOWN')
    tz = _zone(zone)
    start, end = _first_instant_on(day, tz), _first_instant_on(day + timedelta(days=1), tz)
    if start is None or end is None:
        return _env('INVALID', reason='NONEXISTENT_LOCAL_DATE', tzdb_version=version)
    return _env('BOUNDED', local_date=day.isoformat(), lower_utc=_utc_text(start), upper_utc=_utc_text(end),
                lower_inclusive=True, upper_inclusive=False, elapsed_microseconds=str(_us_between(start, end)),
                zone=zone, tzdb_version=version)


def _support(day, clock):
    return {'local_date': day.isoformat(), 'lower_local': day.isoformat() + 'T00:00:00',
            'upper_local': (day + timedelta(days=1)).isoformat() + 'T00:00:00',
            'lower_inclusive': True, 'upper_inclusive': False, 'clock': clock}


def date_support(day, role, clock):
    """Case T11: a source date is bounded support on its declared clock, never an invented midnight event."""
    day = _date(day)
    return _env('BOUNDED', support=_support(day, clock), utc_instant=None, invent_midnight_event=False)


def ordinal_day(ordinal, label, origin, admission_local):
    """Case T09: an ordinal day label (hospital day N) is a local calendar date, not an elapsed offset."""
    if origin != 'one_based_local_calendar':
        return _env('UNRESOLVED', reason='UNSPECIFIED_COUNTING_ORIGIN')
    count = _number(ordinal)
    _require(count.denominator == 1 and count >= 1, 'INVALID_ORDINAL')
    try:
        admission = _parse_local(admission_local)
    except _Unsupported as unsupported:
        return _env('UNSUPPORTED', reason=unsupported.reason)
    day = admission.date() + timedelta(days=int(count) - 1)
    return _env('BOUNDED', local_date=day.isoformat(), is_elapsed_72_hours=False, support=_support(day, 'patient-local'))


def offset_from_anchor(offset, unit, semantics, anchor):
    """Case T10: a signed relative offset from an identified anchor. It is a relative offset, never a duration."""
    text = offset.strip() if isinstance(offset, str) else offset
    _require(isinstance(text, str), 'DECIMAL_STRING_REQUIRED')
    sign = '-' if text.startswith('-') else '+'
    magnitude = text.lstrip('+-')
    if semantics == 'calendar':
        _require(isinstance(anchor, str) and bool(_DATE.fullmatch(anchor)), 'CALENDAR_OFFSET_NEEDS_DATE_ANCHOR')
        canonical = UNIT_LABELS.get(unit, unit)
        count = _number(magnitude)
        _require(count.denominator == 1, 'INVALID_CALENDAR_COUNT')
        steps = {'year': 12, 'years': 12, 'month': 1, 'months': 1, 'mo': 1}.get(canonical)
        if steps is None:
            return _env('UNSUPPORTED', reason='UNKNOWN_UNIT')
        result = calendar_add(anchor, 'add_calendar_months', (-1 if sign == '-' else 1) * int(count) * steps)
        return {**result, 'semantic_kind': 'relative_offset', 'sign': sign}
    if semantics != 'elapsed':
        return _env('UNRESOLVED', reason='UNSPECIFIED_OFFSET_SEMANTICS')
    amount = elapsed_us(magnitude, unit) * (-1 if sign == '-' else 1)
    base = instant(anchor)
    if base['normalization_status'] != 'EXACT':
        return _env('UNRESOLVED', reason='MISSING_ANCHOR')
    moment = datetime.fromisoformat(base['utc'].replace('Z', '+00:00')) + timedelta(microseconds=amount)
    return _env('EXACT', instant=_utc_text(moment), offset_microseconds=str(amount),
                semantic_kind='relative_offset', sign=sign)


def epoch(value, epoch, unit):
    """Case T12: a numeric timestamp needs its epoch and unit from metadata; neither is guessed from digit counts."""
    reasons = [code for code, missing in (('UNKNOWN_EPOCH', epoch is None), ('UNKNOWN_UNIT', unit is None)) if missing]
    if reasons:
        return _env('UNRESOLVED', reasons=reasons)
    if epoch != 'unix' or UNIT_LABELS.get(unit, unit) not in ('s', 'ms', 'us'):
        return _env('UNSUPPORTED', reason='UNSUPPORTED_EPOCH_OR_UNIT')
    amount = _number(value) * _FIXED_UNITS[UNIT_LABELS.get(unit, unit)]
    _require(amount.denominator == 1, 'UNSUPPORTED_PRECISION')
    moment = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=_checked_us(amount.numerator))
    return _env('EXACT', utc=_utc_text(moment), raw_value=value)


def clock_difference(clock_a, label_a, clock_b, label_b):
    """Elapsed difference of two labels; patient-shifted clocks of different patients have no common timeline."""
    if clock_a['clock_id'] != clock_b['clock_id']:
        if SHIFTED in (clock_a.get('kind'), clock_b.get('kind')) or clock_a.get('scope') != clock_b.get('scope'):
            return _env('UNRESOLVED', reason='INCOMPARABLE_CLOCKS')
        return _env('UNSUPPORTED', reason='CLOCK_CONVERSION_NOT_DECLARED')
    return _env('EXACT', microseconds=str(_us_between(_parse_local(label_a), _parse_local(label_b))))


# ---------------------------------------------------------------- calendar arithmetic and ages

def _date(value):
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    _require(isinstance(value, str) and bool(_DATE.fullmatch(value)), 'INVALID_DATE')
    try:
        return date.fromisoformat(value)
    except ValueError as error:
        raise NormalizationError('INVALID_DATE') from error


def _add_months(day, months, policy):
    """(target date, adjusted). An invalid target day is clamped to the month's last day, or rolled to day 1 of the
    next month, as the policy names; `adjusted` records that it happened."""
    index = day.year * 12 + (day.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    _require(1 <= year <= 9999, 'DATE_RANGE')
    last = _calendar.monthrange(year, month)[1]
    if day.day <= last:
        return date(year, month, day.day), False
    if policy == 'clamp_last_day':
        return date(year, month, last), True
    _require(not (year == 9999 and month == 12), 'DATE_RANGE')
    return date(year, month, last) + timedelta(days=1), True


def _add_years(day, years, policy):
    return _add_months(day, 12 * years, policy)


def calendar_add(calendar_date, operation, value, policy='clamp_last_day'):
    """Case T16: calendar addition, with its end-of-month policy named and the adjustment recorded."""
    policy = _policy(policy)
    _require(type(value) is int, 'INTEGER_CALENDAR_COUNT_REQUIRED')
    months = {'add_calendar_years': 12, 'add_calendar_months': 1}.get(operation)
    _require(months is not None, 'UNKNOWN_CALENDAR_OPERATION')
    result, adjusted = _add_months(_date(calendar_date), months * value, policy)
    flag = 'clamped' if policy == 'clamp_last_day' else 'rolled'
    return _env('EXACT', calendar_date=result.isoformat(), convert_to_fixed_seconds=False, **{flag: adjusted})


def completed_age(birth, reference, policy='clamp_last_day', unit='calendar_year'):
    """The largest n with add(birth, n units) <= reference."""
    birth, reference, policy = _date(birth), _date(reference), _policy(policy)
    _require(birth <= reference, 'REFERENCE_BEFORE_BIRTH')
    step = 12 if unit == 'calendar_year' else 1
    count = (reference.year - birth.year) * 12 // step + 1
    while _add_units(birth, count, step, policy) > reference:
        count -= 1
    return count


def _add_units(day, count, step, policy):
    """`count` calendar years (step 12) or months (step 1)."""
    return (_add_years(day, count, policy) if step == 12 else _add_months(day, count, policy))[0]


def _birth_extremes(count, reference, step, policy):
    """[lowest, highest] birth date b with add(b, count) <= reference < add(b, count + 1), units of `step` months."""
    high = _add_units(reference, -count, step, policy)
    while _add_units(high + timedelta(days=1), count, step, policy) <= reference:
        high += timedelta(days=1)
    while _add_units(high, count, step, policy) > reference:
        high -= timedelta(days=1)
    low = _add_units(reference, -(count + 1), step, policy)
    while _add_units(low, count + 1, step, policy) > reference:
        low -= timedelta(days=1)
    while _add_units(low, count + 1, step, policy) <= reference:
        low += timedelta(days=1)
    return low, high


def age_domain(age, unit, convention, reference, policy='clamp_last_day'):
    """Case T08: an age in completed calendar units at a reference date is a range of birth dates, never an exact
    birth date and never a fixed number of seconds."""
    policy = _policy(policy)
    if convention != 'completed':
        return _env('UNRESOLVED', reason='UNSUPPORTED_AGE_CONVENTION')
    step = {'calendar_year': 12, 'calendar_month': 1}.get(unit)
    if step is None:
        return _env('UNRESOLVED', reason='AMBIGUOUS_CALENDAR_UNIT')
    count = _number(age)
    _require(count.denominator == 1 and count >= 0, 'INVALID_AGE')
    reference_day = _date(reference)
    low, high = _birth_extremes(int(count), reference_day, step, policy)
    word = 'years' if step == 12 else 'months'
    return _env('BOUNDED',
                age_domain={word + '_min': int(count), word + '_min_inclusive': True, word + '_max': int(count) + 1,
                            word + '_max_inclusive': False, 'convention': convention, 'unit': unit,
                            'reference': reference_day.isoformat()},
                birth_date_bounds={'lower': low.isoformat(), 'upper': high.isoformat(), 'inclusive': 'both',
                                   'granularity': 'day',
                                   'half_open': [low.isoformat(), (high + timedelta(days=1)).isoformat()]},
                exact_birth_date=None, leap_day_policy=policy)


def _envelope_starts():
    """One start date per class: in every year of the cycle, 1 January (spans that cover that year's February),
    1 March (spans that start after it) and 29 February where it exists. Any other start date differs from its
    class representative only in month and day, never in the leap days its span covers, so it spans the same number
    of days (`test_time_normalizer` checks this against every start date of the cycle)."""
    for year in range(2000, 2400):
        yield date(year, 1, 1)
        yield date(year, 3, 1)
        if _calendar.isleap(year):
            yield date(year, 2, 29)


@functools.lru_cache(maxsize=None)
def year_envelope(years, policy='clamp_last_day'):
    """(E_min, E_max): the fewest and most days in `years` calendar years, over every start date of a 400-year
    Gregorian cycle. A whole-day shift preserves elapsed days, so these bound real ages on a shifted calendar."""
    policy = _policy(policy)
    _require(type(years) is int and 0 <= years <= 400, 'ENVELOPE_RANGE')
    spans = [_add_years(start, years, policy)[0].toordinal() - start.toordinal() for start in _envelope_starts()]
    return min(spans), max(spans)


def _mimic_birth_bounds(anchor_age, anchor_year, policy):
    """Birth-date bounds on the shifted calendar for completed real age `anchor_age` at some date in `anchor_year`
    (assumption A1): b in [Y-01-01 - (E_max(A+1) - 1), Y-12-31 - E_min(A)]."""
    first, last = date(anchor_year, 1, 1), date(anchor_year, 12, 31)
    lower = first - timedelta(days=year_envelope(anchor_age + 1, policy)[1] - 1)
    upper = last - timedelta(days=year_envelope(anchor_age, policy)[0])
    return lower, upper


def mimic_anchor_age(anchor_age, anchor_year, policy='clamp_last_day', max_age_years=None):
    """Case T13 and ordinary MIMIC-IV ages: `anchor_age` in `anchor_year` (policy mimic-iv-anchor-age-v1). 91 is a
    de-identification category (older than 89), never age 91; no birthday is ever created."""
    policy = _policy(policy)
    _require(type(anchor_age) is int and type(anchor_year) is int and 1 <= anchor_year <= 9999, 'INVALID_ANCHOR')
    common = {'exact_age': None, 'birthday': None, 'clock_kind': SHIFTED, 'policy_detail': MIMIC_POLICY}
    if anchor_age in _TOP_CODED_VALUES:
        upper = date(anchor_year, 12, 31) - timedelta(days=year_envelope(_TOP_CODED_MIN_AGE, policy)[0])
        bounds = {'lower': None, 'upper': upper.isoformat(), 'inclusive': 'upper', 'granularity': 'day'}
        result = _env('BOUNDED', top_coded=True, age_category='MIMIC_IV_OVER_89',
                      age_at_anchor={'years_min': _TOP_CODED_MIN_AGE, 'years_min_inclusive': True, 'years_max': None,
                                     'holds_at': 'some date in anchor_year'},
                      birth_date_bounds=bounds, **common)
        if max_age_years is not None:
            _require(type(max_age_years) is int and max_age_years >= _TOP_CODED_MIN_AGE, 'INVALID_AGE_CAP')
            lower = date(anchor_year, 1, 1) - timedelta(days=year_envelope(max_age_years + 1, policy)[1] - 1)
            result['birth_date_bounds'] = {**bounds, 'lower': lower.isoformat(), 'inclusive': 'both'}
            result['assumption'] = {'max_age_years': max_age_years, 'kind': 'declared cap, not data'}
        return result
    if anchor_age not in _RELEASED_AGES:
        return _env('INVALID', reason='MIMIC_ANCHOR_AGE_NOT_RELEASED')
    lower, upper = _mimic_birth_bounds(anchor_age, anchor_year, policy)
    return _env('BOUNDED', top_coded=False, age_category=None,
                age_at_anchor={'years_min': anchor_age, 'years_min_inclusive': True, 'years_max': anchor_age + 1,
                               'years_max_inclusive': False, 'holds_at': 'some date in anchor_year'},
                birth_date_bounds={'lower': lower.isoformat(), 'upper': upper.isoformat(), 'inclusive': 'both',
                                   'granularity': 'day'}, **common)


_INFINITY = float('inf')


def _max_years(days, column):
    """max{n >= 0 : days >= E(n)[column]}, or -1 when even n = 0 fails."""
    if days < 0:
        return -1
    count = days // 366
    while year_envelope(count + 1)[column] <= days:
        count += 1
    while count >= 0 and year_envelope(count)[column] > days:
        count -= 1
    return count


def age_range(birth, at, *, clock_kind, policy='clamp_last_day'):
    """(m, M): the age that is certain and the highest age that is possible at local date(s) `at`, for birth-date
    bounds `birth` ({lower, upper}; lower may be null, then M is infinite)."""
    policy = _policy(policy)
    lower = None if birth.get('lower') is None else _date(birth['lower'])
    upper = _date(birth['upper'])
    first, last = (at, at) if not isinstance(at, (list, tuple)) else at
    first, last = _date(first), _date(last)
    _require(first <= last and (lower is None or lower <= upper), 'REVERSED_BOUNDS')
    if clock_kind == SHIFTED:
        certain = _max_years((first - upper).days, 1)
        possible = _INFINITY if lower is None else _max_years((last - lower).days, 0)
    else:
        certain = completed_age(upper, first, policy) if upper <= first else -1
        possible = _INFINITY if lower is None else (completed_age(lower, last, policy) if lower <= last else -1)
    return certain, possible


def age_condition(birth, at, op, years, *, clock_kind, policy='clamp_last_day', age_zone=None):
    """`certain`, `possible` or `impossible` for an age condition at local date(s) `at` (2.1 section 6: definite means
    true for every feasible assignment). `op` is ge, gt, lt, le, eq or in_band (`years` = [a, b], b may be None)."""
    if clock_kind == 'utc' and age_zone != 'UTC':
        return _env('UNRESOLVED', reason='MISSING_AGE_ZONE', result=None)
    if not (clock_kind in ('utc',) + NAIVE_KINDS or clock_kind.startswith(('offset:', 'zone:'))):
        return _env('UNSUPPORTED', reason='UNSUPPORTED_CLOCK_KIND', result=None)
    m, big = age_range(birth, at, clock_kind=clock_kind, policy=policy)
    if op in ('gt', 'le'):
        op, years = {'gt': 'ge', 'le': 'lt'}[op], years + 1
    if op == 'ge':
        result = 'certain' if years <= m else 'impossible' if years > big else 'possible'
    elif op == 'lt':
        result = 'certain' if years > big else 'impossible' if years <= m else 'possible'
    elif op == 'eq':
        result = 'certain' if m == big == years else 'impossible' if (years < m or years > big) else 'possible'
    elif op == 'in_band':
        low, high = years
        open_ended = high is None
        high = _INFINITY if open_ended else high
        result = ('certain' if low <= m and (open_ended or big < high) else
                  'impossible' if big < low or m >= high else 'possible')
    else:
        raise NormalizationError('UNKNOWN_AGE_OPERATOR')
    return _env('BOUNDED' if result == 'possible' else 'EXACT', result=result, age_certain=m,
                age_possible_max=None if big == _INFINITY else big)


def _possible_min_us(e_min):
    """A date difference of e_min days implies an instant difference above (e_min - 1) days (N1)."""
    return (e_min - 1) * D + 1


def age_gap_bounds(years, clock_kind, policy='clamp_last_day', age_zone=None):
    """Instant-difference bounds (X - birth) for "age >= years at X": at least `certain_min_us` makes it certain,
    below `possible_min_us` makes it impossible. Only on clocks where a day is always 86,400 s."""
    if clock_kind.startswith('zone:'):
        return _env('UNSUPPORTED', reason='AGE_GAP_ZONE_CLOCK')
    if clock_kind == 'utc' and age_zone != 'UTC':
        return _env('UNRESOLVED', reason='MISSING_AGE_ZONE')
    if not (clock_kind in ('utc',) + NAIVE_KINDS or clock_kind.startswith('offset:')):
        return _env('UNSUPPORTED', reason='UNSUPPORTED_CLOCK_KIND')
    e_min, e_max = year_envelope(years, _policy(policy))
    return _env('BOUNDED', years=years, certain_min_us=_checked_us(e_max * D),
                possible_min_us=_checked_us(_possible_min_us(e_min)))


# ---------------------------------------------------------------- bounds on the microsecond grids

def _bounds_labels(bounds):
    """(lower label, exclusive upper label) from a support dict or inclusive date bounds."""
    if 'lower_local' in bounds:
        _require(bounds.get('lower_inclusive', True) and not bounds.get('upper_inclusive', False), 'UNSUPPORTED_INCLUSIVITY')
        return bounds['lower_local'], bounds['upper_local']
    if bounds.get('lower') is None:
        return None, None
    lower, upper = _date(bounds['lower']), _date(bounds['upper'])
    return lower.isoformat() + 'T00:00:00', (upper + timedelta(days=1)).isoformat() + 'T00:00:00'


def to_variable(bounds, clock, *, id, patient_id, episode_id, source_key):
    """A variable of an unchanged profile for half-open local bounds. utc and offset clocks give a
    bounded-interval-1.0 variable; naive (patient-local, MIMIC-shifted) clocks a patient-local-interval-1.0 one.
    The exclusive upper end becomes the inclusive integer bound minus 1 microsecond."""
    kind = clock['kind']
    if bounds.get('lower') is None and 'lower_local' not in bounds:
        return _env('UNSUPPORTED', reason='TOP_CODED_UNBOUNDED')
    low_text, high_text = _bounds_labels(bounds)
    try:
        low, high = _parse_local(low_text), _parse_local(high_text)
    except _Unsupported as unsupported:
        return _env('UNSUPPORTED', reason=unsupported.reason)
    _require(low < high, 'EMPTY_BOUNDS')
    step = timedelta(microseconds=_UPPER_INCLUSIVE_STEP_US)
    if kind in NAIVE_KINDS:
        origin = _parse_local(clock['origin'])
        variable = {'id': id, 'patient_id': patient_id, 'episode_id': episode_id, 'clock_id': clock['clock_id'],
                    'source_key': source_key, 'local_lower': _local_text(low), 'local_upper': _local_text(high - step)}
        return _env('BOUNDED', profile='patient-local-interval-1.0', variable=variable,
                    clock={'clock_id': clock['clock_id'], 'origin': clock['origin'], 'scope': 'patient:' + patient_id,
                           'policy': 'patient-local-calendar-microseconds-v1',
                           'origin_source_key': clock['origin_source_key']},
                    lower_us=_us_between(origin, low), upper_us=_us_between(origin, high - step))
    if kind == 'utc' or kind.startswith('offset:'):
        offset = '+00:00' if kind == 'utc' else kind.split(':', 1)[1]
        _require(re.fullmatch(r'[+-]\d{2}:\d{2}', offset) is not None and offset != '-00:00', 'INVALID_TIMEZONE_OFFSET')
        origin = datetime.fromisoformat(clock['origin'].replace('Z', '+00:00'))
        _require(origin.tzinfo is not None, 'UNSUPPORTED_OR_UNZONED_TIME')
        tz = datetime.fromisoformat('2000-01-01T00:00:00' + offset).tzinfo
        lower_us = _us_between(origin, low.replace(tzinfo=tz))
        upper_us = _us_between(origin, (high - step).replace(tzinfo=tz))
        variable = {'id': id, 'patient_id': patient_id, 'episode_id': episode_id, 'clock_id': clock['clock_id'],
                    'lower_us': lower_us, 'upper_us': upper_us, 'source_key': source_key}
        return _env('BOUNDED', profile='bounded-interval-1.0', variable=variable,
                    clock={'clock_id': clock['clock_id'], 'origin': clock['origin'],
                           'scope': clock.get('scope', 'patient:' + patient_id),
                           'policy': 'offset-datetime-microseconds-v1'},
                    lower_us=lower_us, upper_us=upper_us)
    return _env('UNSUPPORTED', reason='UNSUPPORTED_CLOCK_KIND')


# ---------------------------------------------------------------- relative anchors

def resolve_relative(expressions, anchors):
    """Signed relative offsets from identified anchors (TIME-003). Anchors may be other expressions; the graph must be
    acyclic. Each expression gets its anchor's bounds shifted by its offset, and every pair of expressions with the
    same root anchor gets two exact difference constraints, so a shared anchor never adds independent uncertainty."""
    table = {}
    for item in expressions:
        _require(isinstance(item.get('id'), str) and item['id'] not in table and item['id'] not in anchors, 'DUPLICATE_IDENTIFIER')
        if item.get('semantics', 'elapsed') != 'elapsed':
            return _env('UNSUPPORTED', reason='CALENDAR_OFFSET_NEEDS_DATE_ANCHOR')
        sign = item.get('sign', '+')
        _require(sign in ('+', '-'), 'INVALID_SIGN')
        table[item['id']] = (item['anchor'], (-1 if sign == '-' else 1) * elapsed_us(item['offset'], item['unit']))
    resolved = {}

    def resolve(name, trail):
        if name in resolved:
            return resolved[name]
        if name in anchors:
            return name, 0
        if name in trail:
            raise _Unsupported('CYCLIC_ANCHOR')
        if name not in table:
            raise _Unsupported('MISSING_ANCHOR')
        parent, offset = table[name]
        root, total = resolve(parent, trail | {name})
        resolved[name] = (root, _checked_us(total + offset))
        return resolved[name]

    try:
        for name in table:
            resolve(name, frozenset())
    except _Unsupported as failure:
        return _env('UNRESOLVED', reason=failure.reason)
    variables, constraints = [], []
    order = [item['id'] for item in expressions]
    for name in order:
        root, total = resolved[name]
        bound = anchors[root]
        entry = {'id': name, 'anchor': root, 'offset_us': total, 'semantic_kind': 'relative_offset',
                 'sign': '-' if total < 0 else '+'}
        if bound is not None:
            entry.update(lower_us=_checked_us(bound['lower_us'] + total), upper_us=_checked_us(bound['upper_us'] + total))
        variables.append(entry)
    for j, later in enumerate(order):
        for earlier in order[:j]:
            (root_a, a), (root_b, b) = resolved[later], resolved[earlier]
            if root_a != root_b:
                continue
            key = 'resolve_relative:%s:%s-%s' % (root_a, later, earlier)
            constraints.append({'id': '%s-%s-%s-upper' % (root_a, later, earlier), 'left_var': later,
                                'right_var': earlier, 'upper_us': a - b, 'source_key': key})
            constraints.append({'id': '%s-%s-%s-lower' % (root_a, later, earlier), 'left_var': earlier,
                                'right_var': later, 'upper_us': b - a, 'source_key': key})
    return _env('BOUNDED' if any(anchors[v['anchor']] for v in variables) else 'EXACT',
                variables=variables, constraints=constraints)


def shared_anchor_difference(two_offsets_hours, shared_uncertain_anchor):
    """Case T15: two offsets from one uncertain anchor differ exactly; the dependency is preserved."""
    _require(isinstance(two_offsets_hours, list) and len(two_offsets_hours) == 2, 'TWO_OFFSETS_REQUIRED')
    anchor = shared_uncertain_anchor
    expressions = [{'id': 'x%d' % i, 'anchor': anchor, 'offset': value.lstrip('+-'), 'unit': 'h',
                    'sign': '-' if value.strip().startswith('-') else '+', 'semantics': 'elapsed'}
                   for i, value in enumerate(two_offsets_hours)]
    resolved = resolve_relative(expressions, {anchor: None})
    if resolved['normalization_status'] in ('UNRESOLVED', 'UNSUPPORTED'):
        return resolved
    constraints = resolved['constraints']
    (_, first), (_, second) = [(v['id'], v['offset_us']) for v in resolved['variables']]
    difference = second - first
    hours = Fraction(difference, 3_600_000_000)
    dependent = bool(constraints)
    return _env('EXACT' if dependent else 'BOUNDED', difference_hours=_plain(hours) if dependent else None,
                difference_microseconds=str(difference) if dependent else None,
                preserve_shared_anchor_dependency=dependent, anchor=anchor, semantic_kind='relative_offset',
                constraints=constraints)


# ---------------------------------------------------------------- the declarative cases

_CASES = [
    (frozenset({'duration', 'unit'}), lambda c: duration(c['duration'], c['unit'])),
    (frozenset({'timestamp'}), lambda c: instant(c['timestamp'])),
    (frozenset({'start', 'end', 'zone'}), lambda c: local_span(c['start'], c['end'], c['zone'])),
    (frozenset({'datetime', 'zone'}), lambda c: instant(c['datetime'], c['zone'])),
    (frozenset({'age', 'unit', 'convention', 'reference'}),
     lambda c: age_domain(c['age'], c['unit'], c['convention'], c['reference'])),
    (frozenset({'ordinal', 'label', 'origin', 'admission_local'}),
     lambda c: ordinal_day(c['ordinal'], c['label'], c['origin'], c['admission_local'])),
    (frozenset({'offset', 'unit', 'semantics', 'anchor'}),
     lambda c: offset_from_anchor(c['offset'], c['unit'], c['semantics'], c['anchor'])),
    (frozenset({'date', 'role', 'clock'}), lambda c: date_support(c['date'], c['role'], c['clock'])),
    (frozenset({'numeric_timestamp', 'epoch', 'unit'}), lambda c: epoch(c['numeric_timestamp'], c['epoch'], c['unit'])),
    (frozenset({'source', 'anchor_age', 'anchor_year'}), lambda c: _mimic_case(c)),
    (frozenset({'quantity', 'unit', 'semantic_kind'}), lambda c: quantity(c['quantity'], c['unit'], c['semantic_kind'])),
    (frozenset({'two_offsets_hours', 'shared_uncertain_anchor'}),
     lambda c: shared_anchor_difference(c['two_offsets_hours'], c['shared_uncertain_anchor'])),
    (frozenset({'calendar_date', 'operation', 'value', 'policy'}),
     lambda c: calendar_add(c['calendar_date'], c['operation'], c['value'], c['policy'])),
]


def _mimic_case(case):
    _require(case['source'] == 'MIMIC-IV', 'UNSUPPORTED_SOURCE')
    return mimic_anchor_age(case['anchor_age'], case['anchor_year'])


def normalize_case(case):
    """One declarative case's input (examples/time-normalization-cases-2.1.json), dispatched on its key set."""
    _require(isinstance(case, dict), 'UNSUPPORTED_CASE_SHAPE')
    keys = frozenset(case)
    for shape, handler in _CASES:
        if keys == shape:
            return handler(case)
    raise NormalizationError('UNSUPPORTED_CASE_SHAPE')
