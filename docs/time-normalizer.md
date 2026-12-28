# Time normalizer and calendar age (W11)

`patterns/time_normalizer.py` is the typed normalization layer that 2.1 §6 specifies (issues T3 and T4; requirements
TIME-001 to TIME-004). It covers:
- elapsed units;
- instants, offsets and IANA zones;
- local dates;
- calendar arithmetic;
- ages in completed calendar units;
- MIMIC-IV's `anchor_age`, with 91 handled as a top-coded category;
- relative anchors.

It runs all 16 declarative cases of `examples/time-normalization-cases-2.1.json`. That file is unchanged, and is still
pinned by the completion map and by the v22 and v23 reports.

The module stands alone. It uses the standard library only and imports no `patterns` module. **No existing profile,
offset or schema changes.** Its bounds are handed to the existing bounded and patient-local profiles as ordinary
variables. No producer loads it, so it binds no report. It is not part of the public API facade (`patterns/api.py`
stays at 1.3.0), and no served route calls it. It will be served once W8 shows clocks (UI-006) or W12 ingests MIMIC-IV.

`verification/v21-additions-report.json` still says `normalizer_implemented: false`. It is a pinned historical report of
the 2.1 addendum. This page and the issues list supersede it.

## Envelope and statuses

Every result is a dict:
- the fields that 2.1 §6 lists: `raw_value`, `semantic_kind`, `source_unit`, the clock, bounds with inclusivity,
  `normalization_status`, `reason` or `reasons`;
- `policy: "time-normalizer-1.0"`.

The statuses are EXACT, BOUNDED, UNRESOLVED, INVALID and UNSUPPORTED. They describe the conversion, not clinical truth.
Malformed input raises `NormalizationError`, a `ValueError` whose message is the code.

`semantic_kind` takes one of these values:
- `elapsed_duration`, which is never negative (`NEGATIVE_DURATION`);
- `relative_offset`, which is signed and carries `sign` (2.4 §5: a negative offset is not a duration);
- `instant`, `local_date`, `ordinal_day`, `age` and `calendar_period`.

| Code | Meaning |
|---|---|
| `UNKNOWN_UNIT`, `UNKNOWN_EPOCH` | the unit or the epoch is not declared; a unit is never guessed from the digit count (T12) |
| `AMBIGUOUS_CALENDAR_UNIT` | a year or month with no elapsed convention and no anchor (T14) |
| `AMBIGUOUS_LOCAL_TIME`, `NONEXISTENT_LOCAL_TIME`, `NONEXISTENT_LOCAL_DATE` | a repeated or skipped local time or date in a zone (T06, T07); never moved silently |
| `INCONSISTENT_ZONE_OFFSET`, `UNKNOWN_TIMEZONE_OFFSET`, `MISSING_ZONE_OR_OFFSET` | the zone and offset disagree; a `-00:00` offset; a naive time with no zone |
| `UNSUPPORTED_PRECISION`, `LEAP_SECOND_UNSUPPORTED` | more than 6 fractional digits, or `:60`; never truncated or collapsed |
| `MISSING_ANCHOR`, `CYCLIC_ANCHOR` | relative-anchor graph errors |
| `MISSING_AGE_ZONE` | an age on a UTC clock without `age_zone: "UTC"` |
| `TOP_CODED_UNBOUNDED` | a MIMIC 91 exported to a grid variable without a declared `max_age_years` |
| `MIMIC_ANCHOR_AGE_NOT_RELEASED` | `anchor_age` below 18, 90 or above 91: values that the release never contains |
| `AGE_GAP_ZONE_CLOCK` | `age_gap_bounds` on a zoned clock, where a day is not always 86,400 s |
| `INCOMPARABLE_CLOCKS` | two patients' shifted MIMIC clocks; there is no common timeline |
| `TZDB_VERSION_UNKNOWN` | no tz database version could be read, so zone-dependent results are refused |

**The tz database.** zoneinfo reads the system database. Its version is parsed as `# version (\S+)` from the first
`zoneinfo.TZPATH` entry that has `tzdata.zi`, or else taken from the `tzdata` package's version. That value is recorded
in every zone-dependent result. No `tzdata` pin is added to `patterns/requirements.lock.txt`, because that file is hashed
into every bounded snapshot's context.

## The 16 cases

| Id | Rule | Result |
|---|---|---|
| T01–T03 | Fixed elapsed units, exact decimal to integer µs (ms, s, min, h, d = 86,400 s, wk = 604,800 s) | 5,400,000,000 µs for 90 min and for 5,400,000 ms; 604,800,000,000 µs for 1 wk (equal to 168 h) |
| T04 | A known offset converts to UTC; the source string is kept | `2026-09-14T08:00:00Z` |
| T05 | Calendar difference and elapsed difference are distinct | Amsterdam, 29 March 2026: 1 calendar day, 23 elapsed hours |
| T06 | A repeated local time gives the set of instants (fold 0, then fold 1) | UNRESOLVED, `00:30Z` and `01:30Z` |
| T07 | A nonexistent local time is invalid, never shifted forward | INVALID |
| T08 | An age in completed calendar years is a range of birth dates | 65 at 2026-09-14 → born 1960-09-15 to 1961-09-14; no birth date |
| T09 | "Hospital day 3" is the third local date, not 72 h | 2026-09-16, as a half-open local-day support |
| T10 | An elapsed relative offset from an identified anchor | 3 d = 72 h → `2026-09-17T18:00:00Z`; `relative_offset`, sign + |
| T11 | A date is bounded support, never a midnight event; no Z suffix on an unknown clock | [2026-09-14, 2026-09-15) on `source-local-unknown-offset` |
| T12 | No epoch or unit is guessed | UNRESOLVED, `UNKNOWN_EPOCH`, `UNKNOWN_UNIT` |
| T13 | MIMIC-IV 91 is a category, not an age | top-coded, age ≥ 90 at some date in 2150, born on or before 2060-12-31, no lower bound |
| T14 | A year has no fixed length | UNRESOLVED, `AMBIGUOUS_CALENDAR_UNIT` |
| T15 | Two offsets from one uncertain anchor differ exactly | 3 h, as two difference constraints in the bounded profile's shape |
| T16 | Calendar addition names its end-of-month policy | 2024-02-29 + 1 year → 2025-02-28 (clamped) |

The frozen full outputs and the comparison rule are in `patterns/test_time_normalizer.py`. Two expectations in the cases
file are prose (T08 `age_domain`, T11 `support`). Their machine forms were fixed in the plan and confirmed by its review.

## Calendar policies and completed age

- **Completed age.** The age at reference date r for birth date b is the largest n with `add_years(b, n) ≤ r`.
- **`clamp_last_day`** (the default, as in 2.1 §6). An invalid target day becomes the last day of the month:
  - 29 Feb + 1 y → 28 Feb;
  - 31 Jan + 1 mo → 28 or 29 Feb;
  - a 29 February birthday counts on 28 February in common years.
- **`roll_to_next_month_first`** (alias `march_first`). An invalid target day becomes day 1 of the next month:
  - 29 Feb + 1 y → 1 Mar;
  - 31 Mar + 1 mo → 1 May.

Age is monotone in the birth date under both policies, so an age range over a birth interval is read at its two ends.

**Granularity.** A date known to the day, month or year is the half-open local span [first day, day after the last day).
On a zoned clock, a local day is [first instant whose local date is d, first instant whose local date is d+1). A repeated
midnight takes fold 0. For example, America/Santiago skipped midnight on 2026-09-06, so that day is
[04:00Z, next day 03:00Z), 23 h. Birthdays are local dates. Naive clocks, MIMIC included, have no zone and no DST.

## Shifted dates: the elapsed envelope

**Assumption A1.** This is not stated precisely in MIMIC-IV's documentation; it is the reading this module makes:
- MIMIC shifts each patient's dates by a whole number of days and keeps the time of day;
- `anchor_age` is the completed real age at some date that falls in the shifted `anchor_year` Y.

A shifted calendar is not the real calendar: a span that crosses 2100 has one leap day fewer than one that crosses 2000.
So ages on shifted clocks are not computed by calendar arithmetic. The module instead uses an envelope:
- E_min(n) and E_max(n) are the fewest and most days in n calendar years, over every start date of a 400-year Gregorian
  cycle.
- Real completed age n at real r implies that the elapsed days e = r − b lie in [E_min(n), E_max(n+1) − 1].
- A whole-day shift keeps e.

| n | 1 | 60 | 61 | 65 | 89 | 90 | 104 | 105 | 111 |
|---|---|---|---|---|---|---|---|---|---|
| E_min..E_max | 365..366 | 21914..21915 | 22279..22281 | 23740..23742 | 32506..32508 | 32871..32873 | 37984..37986 | 38349..38352 | 40540..40543 |

The envelope is at most 2 days wider per side than the real calendar for n ≤ 104, and 3 days at some n from 105 to 130.

**`anchor_age` A, in anchor year Y** (policy `mimic-iv-anchor-age-v1`). The birth date lies in
[Y-01-01 − (E_max(A+1) − 1), Y-12-31 − E_min(A)]. For example, A = 60 and Y = 2150 give [2088-12-31, 2090-12-31]. This
is a window of about 2 years, and it is never an exact birthday.

## Ages at other times

`age_condition(birth, at, op, years, clock_kind=...)` returns `certain`, `possible` or `impossible`. Ages are decided on
local dates:
- m is the age that is certain at the earliest date, read with E_max from the latest birth date;
- M is the highest possible age at the latest date, read with E_min from the earliest birth date, or ∞ when there is no
  lower birth bound.

On a real calendar, m and M come from the exact calendar rule instead.

| Condition | certain iff | impossible iff |
|---|---|---|
| age ≥ n | n ≤ m | n > M |
| age < n | n > M | n ≤ m |
| age = k | m = M = k | k < m or k > M |
| age in [a, b) | a ≤ m and M < b (b open: a ≤ m) | M < a or m ≥ b |

**The top-coded 91.**
- M = ∞. "Age = 91" is never certain, and every upper-bounded "less than" is at most possible.
- A top-coded patient is "90+" for certain only from **Y+1-01-02**. Early in Y they may still be 89, because the age holds
  at *some* date in Y.
- Dated rows for Y = 2150:

  | Date | ≥ 89 | ≥ 90 | 90+ | [80, 90) |
  |---|---|---|---|---|
  | 2150-01-01 | possible | possible | possible | possible |
  | 2150-01-02 | certain | possible | possible | possible |
  | 2150-06-01 | certain | possible | possible | possible |
  | 2151-01-01 | certain | possible | possible | possible |
  | 2151-01-02 | certain | certain | certain | impossible |

- With a declared `max_age_years` cap, the lower birth bound is Y-01-01 − (E_max(cap+1) − 1). A cap of 110 with Y = 2150
  gives 2039-01-01. The cap is recorded as an assumption, never as data.

The demo cohort's age band (`tools/build_demo_cohort.py`) still computes `anchor_age` plus the year difference. That is a
W12 follow-up.

## Bounds on the µs grids

`to_variable(bounds, clock, ...)` turns half-open local bounds into a variable of an unchanged profile:
- **`utc` or `offset:` clock:** a `bounded-interval-1.0` variable.
- **`patient-local` or MIMIC-shifted clock:** a `patient-local-interval-1.0` variable, written as local labels.
  `patient_local.normalize` derives the same µs as the module.
- **The upper end:** the exclusive upper end becomes the inclusive bound minus 1 µs, for example
  `2060-12-31T23:59:59.999999`.
- **Other clocks:** zoned and unknown-offset clocks are refused. No offset is invented.

`age_gap_bounds(n, clock_kind)` gives two instant-difference bounds for "age ≥ n at X":
- `certain_min_us` = E_max(n)·D: at least this makes the age certain;
- `possible_min_us` = (E_min(n) − 1)·D + 1 µs: below this the age is impossible.

The possible bound allows for a birth or an X that is constrained within its day. For n = 65 these are
2,051,308,800,000,000 and 2,051,049,600,000,001. Clocks accepted:
- naive clocks;
- `offset:` clocks, whose dates are read in that offset;
- UTC clocks, only with `age_zone: "UTC"`.

A caller decides the condition with `bounded_cohort.classify(network, [Edge('q', birth, X, -E)], [])`, once with each
bound. **Birth and age are not query slots:** the bounded query binds proper-interval events of four classes. Making
birth or age a slot needs a schema decision, which is a W12 prerequisite. W12 must also choose a per-patient clock origin
other than birth, because the served surface counts minutes from birth, and a MIMIC birth is uncertain by about 2 years.

## Relative anchors

`resolve_relative(expressions, anchors)` resolves signed elapsed offsets from anchors, which may themselves be
expressions:
- the anchor graph must be acyclic;
- each expression gets its root anchor's bounds shifted by its total offset;
- each pair of expressions with the same root gets two exact difference constraints in the bounded profile's shape
  `{id, left_var, right_var, upper_us, source_key}`.

So a shared anchor never adds independent uncertainty (T15).

## Tests

`python -m patterns.test_time_normalizer`, run by `contracts.yml`, takes about 8 s on the development machine.
- **C1:** the 16 cases, through the file's own keys and the frozen full outputs.
- **C2:** the spec table's pairs.
- **C3:** independent oracles:
  - a month-length-table calendar oracle over every start date of 2000–2399;
  - a day-walking oracle on 2,000 seeded dates;
  - the E table over every start date for the frozen n, and over every month's first and last day for n = 0..130;
  - age bounds by enumeration;
  - MIMIC soundness under random whole-day shifts, and the extremes built by enumeration;
  - age conditions against real-calendar alignments, for soundness and tightness;
  - every 2026 Amsterdam day length.
- **C4:** the named refusals.
- **C5:** idempotence and display invariance.
- **C6:** interop with the unchanged bounded and patient-local profiles, through `compile_source` and
  `bounded_cohort.classify`.
- **C7:** 11 negative controls, each killed by its frozen witness.
