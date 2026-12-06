"""Letter mentions timed from their letter's text, `normalised_v2` (E0c): the normaliser (`mention_time2`), its data and the
converter base (`synthetic_mentions2`).

- The rules on constructed letters, in English, Dutch and French; every refusal by name; the roles a cue gives a mention and
  the attribution rule; every age and relative time the generator can print holds the day written about (the brute-force
  check); the planted defects each fail on a fixture.
- The data: the CLDR pin and licence, the blind lists' and the other files' digests, no word in two roles.
- Truth-free: neither module names the generator's truth, its cases, a truth link or the time-expression annotation (on the
  AST); the converter base's output is the same with all of those removed.
- The base: it composes with the layer and linker chain without editing it; with any other timing it is the inner base's
  output byte for byte; no build, benchmark or page module imports it.
- On the generator's cohort: every narrowed range lies within D30's and meets the true day (this test reads the truth, to
  score; the modules never do).
"""
import ast
from datetime import date, datetime, timedelta
import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import mention_layer as ml
from . import mention_link as lk
from . import mention_time2 as mt2
from . import store_conditions_gene as gc
from . import synthetic_ingest as si
from . import synthetic_mentions as sm
from . import synthetic_mentions2 as sm2

try:
    import duckdb  # noqa: F401
except ImportError:  # pragma: no cover - the store extra is optional
    duckdb = None

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / 'patterns/data/mention_time2'
DAY = 86_400_000_000
BANNED = ('truth', 'truth_event_id', 'quality', 'time_expression')


def letter(day_text):
    return {'earliest': f'{day_text}T00:00', 'latest': f'{day_text}T23:59'}


def read(text, mention, kind='phenotype', on='2021-06-15', birth='2019-03-10', previous=None, others=(), occurrence=0):
    """The normaliser on `text` for the `occurrence`-th match of `mention`; `others` is [(text, kind)]."""
    s = -1
    for _ in range(occurrence + 1):
        s = text.index(mention, s + 1)
    spans = []
    for other, k in others:
        o = text.index(other)
        spans.append((o, o + len(other), k))
    return mt2.normalise(text, [s, s + len(mention)], letter(on), birth, previous and letter(previous), kind=kind,
                         others=tuple(spans))


def days(got, birth='2019-03-10'):
    b = date.fromisoformat(birth)
    return (date.fromisoformat(got['earliest'][:10]) - b).days, (date.fromisoformat(got['latest'][:10]) - b).days


def span_of(got):
    return got['earliest'][:10], got['latest'][:10]


def generator():
    sys.path.insert(0, str(ROOT / 'demos/mockups/synthetic'))
    try:
        import generate
    finally:
        sys.path.pop(0)
    return generate


class DateTests(unittest.TestCase):
    def test_full_dates_in_every_order_and_language(self):
        for text in ('Een koortsstuip op 12 mei 2021.', 'A seizure on 12 May 2021.', 'A seizure on May 12, 2021.',
                     'A seizure on the 12th of May 2021.', 'A seizure on 12th May 2021.', 'Une crise le 12 mai 2021.',
                     'Une crise le 12 mei 2021.', 'A seizure on 12-05-2021.', 'A seizure on 12/05/2021.',
                     'A seizure on 12.05.2021.', 'A seizure on 2021-05-12.', 'A seizure on 12-05-21.',
                     'A seizure on the twelfth of May 2021.'):
            word = 'koortsstuip' if 'koortsstuip' in text else 'crise' if 'crise' in text else 'seizure'
            got = read(text, word)
            self.assertEqual((span_of(got), got['rule'], got['bound']), (('2021-05-12', '2021-05-12'), 'date', 'pin'), text)
        for text in ('Une crise le 1er mai 2021.', 'A seizure on 1st May 2021.', 'A seizure on 1 May 2021.'):
            self.assertEqual(span_of(read(text, 'crise' if 'crise' in text else 'seizure')), ('2021-05-01', '2021-05-01'), text)

    def test_month_abbreviations_with_and_without_a_full_stop(self):
        for text, word in (('Une crise le 12 janv. 2021.', 'crise'), ('Une crise le 12 janv 2021.', 'crise'),
                           ('Een aanval op 12 okt 2020.', 'aanval'), ('A seizure on 12 Sep 2020.', 'seizure'),
                           ('Une crise le 12 sept. 2020.', 'crise'), ('Une crise le 12 févr. 2020.', 'crise')):
            self.assertEqual(read(text, word)['rule'], 'date', text)
        # a full stop after an abbreviation does not end the clause
        got = read('Une crise le 12 janv. 2021. Autre.', 'crise')
        self.assertEqual(got['expression'], '12 janv. 2021')

    def test_invalid_dates_are_refused_and_two_digit_years_are_not_the_future(self):
        self.assertEqual(read('A seizure on 31-02-2021.', 'seizure'), {'reason': 'invalid_date'})
        self.assertEqual(read('A seizure on 12-05-30.', 'seizure'), {'reason': 'invalid_date'})
        self.assertEqual(read('A seizure on 30 February 2021.', 'seizure'), {'reason': 'invalid_date'})

    def test_numeric_dates_are_day_first_unless_the_letter_shows_month_first_dates(self):
        got = read('A seizure on 03-04-2021.', 'seizure')
        self.assertEqual(span_of(got), ('2021-04-03', '2021-04-03'))
        month_first = 'Seen on 04/20/2021. A seizure on 03/04/2021.'
        self.assertEqual(read(month_first, 'seizure'), {'reason': 'ambiguous_numeric_date'})
        self.assertEqual(span_of(read('A seizure on 04/20/2021. Seen on 03/04/2021.', 'seizure')), ('2021-04-20', '2021-04-20'))
        # equal fields are not ambiguous; a first field above 12 is day first
        self.assertEqual(span_of(read(month_first.replace('03/04', '05/05'), 'seizure')), ('2021-05-05', '2021-05-05'))
        self.assertEqual(span_of(read(month_first.replace('03/04', '23/04'), 'seizure')), ('2021-04-23', '2021-04-23'))

    def test_a_day_and_month_without_a_year_is_the_latest_such_day_on_or_before_the_letter(self):
        self.assertEqual(span_of(read('A seizure on 12 May.', 'seizure')), ('2021-05-12', '2021-05-12'))
        self.assertEqual(span_of(read('A seizure on 12 July.', 'seizure')), ('2020-07-12', '2020-07-12'))
        self.assertEqual(span_of(read('Een aanval op 12 juli.', 'aanval')), ('2020-07-12', '2020-07-12'))
        self.assertEqual(span_of(read('Une crise le 15 juin.', 'crise')), ('2021-06-15', '2021-06-15'))
        self.assertEqual(span_of(read('A seizure on 29 February.', 'seizure')), ('2020-02-29', '2020-02-29'))
        self.assertEqual(read('A seizure on 12 July.', 'seizure')['rule'], 'date_yearless')

    def test_yearless_dates_are_refused_when_another_year_is_named_nearby(self):
        self.assertEqual(read('A seizure on 12 May, as in 2019.', 'seizure'), {'reason': 'yearless_conflict'})
        self.assertEqual(read('Seen in 2019. A seizure on 12 May.', 'seizure'), {'reason': 'yearless_conflict'})
        self.assertEqual(span_of(read('Seen in 2021. A seizure on 12 May.', 'seizure')), ('2021-05-12', '2021-05-12'))

    def test_months_with_a_year_and_their_parts(self):
        for text, word in (('A seizure in August 2020.', 'seizure'), ('A seizure in early August 2020.', 'seizure'),
                           ('A seizure in mid-August 2020.', 'seizure'), ('A seizure in late August 2020.', 'seizure'),
                           ('Een aanval begin augustus 2020.', 'aanval'), ('Een aanval eind augustus 2020.', 'aanval'),
                           ('Une crise début août 2020.', 'crise'), ('Une crise fin août 2020.', 'crise'),
                           ('Une crise à la mi-août 2020.', 'crise'), ('Een aanval in augustus 2020.', 'aanval')):
            got = read(text, word)
            self.assertEqual((span_of(got), got['rule']), (('2020-08-01', '2020-08-31'), 'month'), text)

    def test_a_month_without_a_year_follows_the_stated_convention_when_the_guard_is_off(self):
        self.addCleanup(mt2._scan.cache_clear)
        mt2._scan.cache_clear()
        # the development refusals switch the yearless month off (dev-refusals.json); with the guard off the rule reads
        with patch.object(mt2, '_GUARDS', set()):
            self.assertEqual(span_of(read('A seizure in March.', 'seizure')), ('2021-03-01', '2021-03-31'))
            self.assertEqual(span_of(read('A seizure in August.', 'seizure')), ('2020-08-01', '2020-08-31'))
            # the letter's own month: the hull with a year before
            self.assertEqual(span_of(read('A seizure in June.', 'seizure')), ('2020-06-01', '2021-06-30'))
            self.assertEqual(read('A seizure in August.', 'seizure')['rule'], 'month_yearless')
            self.assertEqual(read('A seizure in 2019, then in August.', 'seizure'), {'reason': 'yearless_conflict'})
        mt2._scan.cache_clear()
        self.assertEqual(read('A seizure in March.', 'seizure'), {'reason': 'dev_refusal'})

    def test_years_and_calendar_periods(self):
        self.assertEqual(span_of(read('A seizure in 2020.', 'seizure')), ('2020-01-01', '2020-12-31'))
        self.assertEqual(span_of(read('A seizure in early 2020.', 'seizure')), ('2020-01-01', '2020-12-31'))
        self.assertEqual(span_of(read('Een aanval begin 2020.', 'aanval')), ('2020-01-01', '2020-12-31'))
        self.assertEqual(span_of(read('Une crise fin 2020.', 'crise')), ('2020-01-01', '2020-12-31'))
        self.assertEqual(span_of(read('A seizure in 2019-2020.', 'seizure')), ('2019-01-01', '2020-12-31'))
        got = read('A seizure last year.', 'seizure')
        self.assertEqual((span_of(got)[0] <= '2020-01-01', span_of(got)[1]), (True, '2021-06-15'))
        self.assertEqual(span_of(read('A seizure this year.', 'seizure')), ('2021-01-01', '2021-06-15'))
        for text, word in (('Een aanval vorig jaar.', 'aanval'), ('Une crise l\'an dernier.', 'crise'),
                           ('Een aanval dit jaar.', 'aanval'), ('Une crise cette année.', 'crise')):
            self.assertIn(read(text, word)['rule'], ('last_year', 'this_year'))

    def test_a_dose_or_a_measurement_is_not_a_time(self):
        got = read('A seizure on 12 May 2021 with 20 mg/kg valproate, weight 12 kg, 38.5 °C.', 'seizure')
        self.assertEqual(span_of(got), ('2021-05-12', '2021-05-12'))
        self.assertEqual(read('A seizure of 5 minutes (about 3 weeks ago).', 'seizure')['rule'], 'weeks_ago')
        self.assertEqual(read('A seizure and 12 other things.', 'seizure'), {'reason': 'unparsed_time_token'})
        self.assertEqual(read('A seizure, SCN1A c.2021, 15q11.2 deletion, type 1.', 'seizure'), {'reason': 'unparsed_time_token'})
        # a digit inside a mention's own words is the mention's
        self.assertEqual(span_of(read('Trisomy 21 diagnosed on 12 May 2021.', 'Trisomy 21', 'diagnosis')), ('2021-05-12', '2021-05-12'))

    def test_a_duration_of_days_widens_the_range_and_a_longer_one_is_refused(self):
        got = read('A cluster of seizures over two days (about 3 weeks ago).', 'A cluster of seizures')
        plain = read('A cluster of seizures (about 3 weeks ago).', 'A cluster of seizures')
        self.assertEqual(date.fromisoformat(plain['earliest'][:10]) - date.fromisoformat(got['earliest'][:10]), timedelta(days=2))
        self.assertEqual(read('A cluster of seizures over three weeks (about 3 weeks ago).', 'A cluster of seizures'),
                         {'reason': 'duration'})


class RelativeTests(unittest.TestCase):
    L = date(2021, 6, 15)

    def rng(self, text, word='seizure', **kw):
        got = read(text, word, **kw)
        return (date.fromisoformat(got['earliest'][:10]) - self.L).days, (date.fromisoformat(got['latest'][:10]) - self.L).days

    def test_days_weeks_months_and_years_ago_in_three_languages(self):
        for text, word in (('A seizure 3 days ago.', 'seizure'), ('Een aanval 3 dagen geleden.', 'aanval'),
                           ('Une crise il y a 3 jours.', 'crise'), ('A seizure three days ago.', 'seizure'),
                           ('Een aanval drie dagen geleden.', 'aanval'), ('Une crise il y a trois jours.', 'crise')):
            self.assertEqual(self.rng(text, word), (-4, -2), text)
        for text, word in (('A seizure 3 weeks ago.', 'seizure'), ('Een aanval 3 weken geleden.', 'aanval'),
                           ('Une crise il y a 3 semaines.', 'crise'), ('A seizure about three weeks ago.', 'seizure')):
            self.assertEqual(self.rng(text, word), (-28, -17), text)
        lo, hi = self.rng('A seizure 3 months ago.')
        self.assertTrue(lo <= -(4 * 30) and hi >= -(3 * 30) + 16 - 2, (lo, hi))
        self.assertEqual(self.rng('Une crise il y a 3 mois.', 'crise'), self.rng('A seizure 3 months ago.'))
        self.assertEqual(self.rng('Een aanval 3 maanden geleden.', 'aanval'), self.rng('A seizure 3 months ago.'))
        lo, hi = self.rng('A seizure 2 years ago.')
        self.assertTrue(lo <= -3 * 365 and hi >= -731 + 183, (lo, hi))
        self.assertEqual(self.rng('Een aanval 2 jaar geleden.', 'aanval'), (lo, hi))
        self.assertEqual(self.rng('Une crise il y a 2 ans.', 'crise'), (lo, hi))

    def test_last_this_yesterday_today(self):
        self.assertEqual(self.rng('A seizure last week.'), (-13, 0))
        self.assertEqual(self.rng('Een aanval vorige week.', 'aanval'), (-13, 0))
        self.assertEqual(self.rng('Une crise la semaine dernière.', 'crise'), (-13, 0))
        self.assertEqual(self.rng('A seizure this week.'), (-6, 0))
        self.assertEqual(self.rng('Une crise cette semaine.', 'crise'), (-6, 0))
        self.assertEqual(self.rng('A seizure yesterday.'), (-2, 0))
        self.assertEqual(self.rng('Een aanval gisteren.', 'aanval'), (-2, 0))
        self.assertEqual(self.rng('A seizure today.'), (-1, 0))
        self.assertEqual(self.rng('Une crise ce matin.', 'crise'), (-1, 0))
        lo, hi = self.rng('A seizure last month.')
        self.assertTrue(lo <= -45 and hi == 0)
        self.assertEqual(self.rng('A seizure this month.'), (-14, 0))
        self.assertEqual(self.rng('Een aanval deze maand.', 'aanval'), (-14, 0))

    def test_seasons_are_widened_windows(self):
        got = read('A seizure in the winter of 2020.', 'seizure')
        self.assertEqual((got['rule'], span_of(got)), ('season', ('2019-11-01', '2021-03-31')))
        got = read('A seizure in the summer of 2020.', 'seizure')
        self.assertEqual(span_of(got), ('2020-05-15', '2020-09-30'))
        got = read('A seizure last winter.', 'seizure')
        self.assertEqual(span_of(got), ('2020-11-01', '2021-03-31'))
        got = read('A seizure last summer.', 'seizure')  # in June "last summer" may be the one that has begun: the hull
        self.assertEqual(span_of(got), ('2020-05-15', '2021-09-30'))
        self.assertEqual(span_of(read('A seizure last summer.', 'seizure', on='2021-11-15')), ('2021-05-15', '2021-09-30'))
        got = read('Een aanval vorige zomer.', 'aanval')
        self.assertEqual(got['rule'], 'season')
        got = read('Une crise l\'hiver dernier.', 'crise')
        self.assertEqual(got['rule'], 'season')
        self.assertEqual(read('A seizure in the summer.', 'seizure'), {'reason': 'unparsed_time_token'})

    def test_since_the_previous_visit(self):
        for text, word in (('A seizure since the last visit.', 'seizure'), ('Een aanval sinds het vorige consult.', 'aanval'),
                           ('Une crise depuis la dernière consultation.', 'crise')):
            got = read(text, word, previous='2021-01-04')
            self.assertEqual((span_of(got), got['rule'], got['anchor']),
                             (('2021-01-04', '2021-06-15'), 'since_previous_visit', 'previous_letter'), text)
            self.assertEqual(read(text, word), {'reason': 'no_previous_letter'}, text)

    def test_event_relative_expressions_are_refused(self):
        for text, word in (('A seizure two weeks later.', 'seizure'), ('Een aanval na vier weken.', 'aanval'), ('Une crise après deux semaines.', 'crise'),
                           ('A seizure the next day.', 'seizure'), ('Een aanval de volgende dag.', 'aanval'),
                           ('Une crise le lendemain.', 'crise'), ('A seizure, then 3 weeks ago.', 'seizure')):
            self.assertEqual(read(text, word), {'reason': 'event_relative'}, text)

    def test_vague_words_and_durations_and_plans_are_refused(self):
        for text, word in (('A seizure recently.', 'seizure'), ('Een aanval onlangs.', 'aanval'), ('Une crise récemment.', 'crise'),
                           ('A seizure a few weeks ago.', 'seizure'), ('Seizures several months ago.', 'Seizures'),
                           ('Een aanval enkele weken geleden.', 'aanval'), ('Une crise il y a quelques mois.', 'crise'),
                           ('A seizure in infancy.', 'seizure')):
            self.assertEqual(read(text, word), {'reason': 'vague'}, text)
        for text, word in (('A seizure for three months.', 'seizure'), ('Een aanval gedurende drie maanden.', 'aanval'),
                           ('Une crise pendant trois mois.', 'crise')):
            self.assertIn(read(text, word)['reason'], ('duration', 'unparsed_time_token'), text)
        self.assertEqual(read('If a seizure occurs in 2 weeks, call.', 'seizure'), {'reason': 'planned_future'})
        # a quantity of things is not a vague time
        self.assertEqual(read('Several macules at 6 months.', 'macules')['rule'], 'age_months')


class AgeTests(unittest.TestCase):
    def test_ages_in_three_languages(self):
        for text, word, rule in (('A seizure at 45 days.', 'seizure', 'age_days'), ('Een aanval op 45 dagen.', 'aanval', 'age_days'),
                                 ('Une crise à 45 jours.', 'crise', 'age_days'), ('A seizure at 8 months.', 'seizure', 'age_months'),
                                 ('A seizure at around 8 months.', 'seizure', 'age_months'),
                                 ('Een aanval op 8 maanden.', 'aanval', 'age_months'),
                                 ('Une crise à 8 mois.', 'crise', 'age_months'), ('A seizure at 4 years.', 'seizure', 'age_years'),
                                 ('Een aanval op 4 jaar.', 'aanval', 'age_years'), ('Une crise à 4 ans.', 'crise', 'age_years'),
                                 ('A seizure at the age of 4.', 'seizure', 'age_years'),
                                 ('A seizure at the age of 8 months.', 'seizure', 'age_months'),
                                 ('Een aanval op de leeftijd van 4 jaar.', 'aanval', 'age_years'),
                                 ('Une crise à l\'âge de 4 ans.', 'crise', 'age_years'),
                                 ('A seizure at 2 years 3 months.', 'seizure', 'age_years_months'),
                                 ('A seizure at 2 years and 3 months.', 'seizure', 'age_years_months'),
                                 ('Een aanval op 2 jaar en 3 maanden.', 'aanval', 'age_years_months'),
                                 ('Une crise à 2 ans et 3 mois.', 'crise', 'age_years_months')):
            self.assertEqual(read(text, word)['rule'], rule, text)

    def test_the_age_ranges_cover_rounding_and_truncation(self):
        birth = date(2019, 3, 10)
        got = read('A seizure at 8 months.', 'seizure')
        lo, hi = days(got)
        self.assertLessEqual(lo, (date(2019, 11, 10) - birth).days - 15)
        self.assertGreaterEqual(hi, (date(2019, 12, 10) - birth).days - 1)
        self.assertLess(hi - lo, 50)
        lo, hi = days(read('A seizure at 4 years.', 'seizure'))
        self.assertLessEqual(lo, round(3.5 * 365))
        self.assertGreaterEqual(hi, 5 * 365 - 1)
        lo, hi = days(read('A seizure at 2 years 3 months.', 'seizure'))
        self.assertLessEqual(lo, 730 + int(2.5 * 30.44))
        self.assertGreaterEqual(hi, 730 + int(4 * 30.44) - 1)
        self.assertEqual(days(read('A seizure at 45 days.', 'seizure')), (44, 46))

    def test_at_birth_neonatal_before_and_since_an_age(self):
        got = read('A seizure at birth.', 'seizure')
        self.assertEqual((days(got), got['rule']), ((0, 2), 'at_birth'))
        for text, word in (('Een aanval bij de geboorte.', 'aanval'), ('Une crise à la naissance.', 'crise')):
            self.assertEqual(days(read(text, word)), (0, 2))
        for text, word in (('Neonatal seizures.', 'seizures'), ('Des crises néonatales.', 'crises')):
            got = read(text, word)
            self.assertEqual((days(got), got['rule']), ((0, 31), 'neonatal'), text)
        got = read('A seizure before the age of 2.', 'seizure')
        self.assertEqual((got['bound'], got['earliest'], got['rule']), ('upper', mt2.OPEN, 'before_age'))
        self.assertGreaterEqual(days(got)[1], 3 * 365 - 1)
        got = read('A seizure since the age of 2.', 'seizure')
        self.assertEqual((got['bound'], got['latest'][:10], got['rule']), ('lower', '2021-06-15', 'since_age'))
        self.assertLessEqual(days(got)[0], 1.5 * 365)

    def test_a_since_construction_is_a_state_that_began_then(self):
        got = read('Seizures for the past 3 months.', 'Seizures')
        self.assertEqual((got['bound'], got['rule']), ('lower', 'since_n_units'))
        for text, word in (('Aanvallen sinds 3 maanden.', 'Aanvallen'), ('Des crises depuis 3 mois.', 'crises')):
            self.assertEqual(read(text, word)['bound'], 'lower', text)
        got = read('Valproate for the past 3 months.', 'Valproate', 'medication')
        self.assertEqual(got, {'reason': 'role_refused'})
        got = read('Seizures since 12 May 2021.', 'Seizures')
        self.assertEqual((got['bound'], got['earliest'][:10]), ('lower', '2021-05-12'))


class WriterTests(unittest.TestCase):
    """Every age and relative time the generator prints holds the day it was printed for (the brute-force check)."""
    BIRTHS = ('2019-03-10', '2016-02-29', '2018-12-31', '2020-01-31')

    def ages_missed(self):
        g = generator()
        missed = []
        for birth in self.BIRTHS:
            b = date.fromisoformat(birth)
            on = (b + timedelta(days=8000)).isoformat()
            for day in range(0, 7300):
                for text in (f'Background: a seizure at {g.age_text(day)}. ', f'Also a seizure (at around {g.age_text(day)}). '):
                    got = read(text, 'a seizure', on=on, birth=birth)
                    if 'reason' in got:
                        missed.append((birth, day, text, got['reason']))
                        continue
                    lo, hi = days(got, birth)
                    if not lo <= day <= hi:
                        missed.append((birth, day, g.age_text(day)))
        return missed

    def test_every_age_the_generator_prints_holds_its_day(self):
        self.assertEqual(self.ages_missed(), [])

    def test_every_relative_time_the_generator_prints_holds_its_day(self):
        g = generator()
        visit = 2000
        for birth in self.BIRTHS:
            on = (date.fromisoformat(birth) + timedelta(days=visit)).isoformat()
            for gap in range(0, 400):
                text = f'Also a seizure ({g.when_text(None, {"day": visit - gap}, visit)}). '
                got = read(text, 'a seizure', on=on, birth=birth)
                self.assertNotIn('reason', got, text)
                lo, hi = days(got, birth)
                self.assertTrue(lo <= visit - gap <= hi, (birth, gap, text))

    def test_the_planted_age_defects_miss(self):
        for name in ('naive_years', 'month_off_by_one', 'rounding_only'):
            with patch.object(mt2, '_DEFECT', name):
                self.assertTrue(self.ages_missed(), name)


class RoleTests(unittest.TestCase):
    """What the date bounds: the cue that governs the mention gives it a pin, an upper bound or a refusal."""

    def test_medications(self):
        got = read('Valproate was started on 12 May 2021.', 'Valproate', 'medication')
        self.assertEqual((got['bound'], span_of(got)), ('pin', ('2021-05-12', '2021-05-12')))
        for text, word in (('Gestart met valproaat op 12 mei 2021.', 'valproaat'),
                           ('Valproate débuté le 12 mai 2021.', 'Valproate'),
                           ('Clobazam was commenced on 12 May 2021.', 'Clobazam'),
                           ('We started clobazam on 12 May 2021.', 'clobazam')):
            self.assertEqual(read(text, word, 'medication')['bound'], 'pin', text)
        for text, word in (('Valproate was stopped on 12 May 2021.', 'Valproate'), ('Valproate stopped on 12 May 2021.', 'Valproate'),
                           ('Valproaat werd gestopt op 12 mei 2021.', 'Valproaat'),
                           ('Valproate a été arrêté le 12 mai 2021.', 'Valproate'),
                           ('Clobazam was weaned off on 12 May 2021.', 'Clobazam'),
                           ('Clobazam was increased on 12 May 2021.', 'Clobazam')):
            got = read(text, word, 'medication')
            self.assertEqual((got['bound'], got['earliest'], got['latest'][:10]), ('upper', mt2.OPEN, '2021-05-12'), text)
        got = read('On valproate since 12 May 2021.', 'valproate', 'medication')
        self.assertEqual((got['bound'], got['latest'][:10]), ('upper', '2021-05-12'))
        self.assertEqual(read('Valproate on 12 May 2021.', 'Valproate', 'medication'), {'reason': 'role_refused'})

    def test_diagnoses(self):
        got = read('Dravet syndrome was diagnosed on 12 May 2021.', 'Dravet syndrome', 'diagnosis')
        self.assertEqual(got['bound'], 'pin')
        for text, word in (('Gediagnosticeerd met Dravet syndroom op 12 mei 2021.', 'Dravet syndroom'),
                           ('Syndrome de Dravet diagnostiqué le 12 mai 2021.', 'Syndrome de Dravet')):
            self.assertEqual(read(text, word, 'diagnosis')['bound'], 'pin', text)
        got = read('Known with Dravet syndrome since 12 May 2021.', 'Dravet syndrome', 'diagnosis')
        self.assertEqual((got['bound'], got['latest'][:10]), ('upper', '2021-05-12'))
        for text in ('Suspected Dravet syndrome on 12 May 2021.', 'Dravet syndrome on 12 May 2021.'):
            self.assertEqual(read(text, 'Dravet syndrome', 'diagnosis'), {'reason': 'role_refused'}, text)

    def test_genetic_tests(self):
        got = read('The exome sample was sent on 12 May 2021, with SCN1A variant.', 'SCN1A variant', 'gene')
        self.assertEqual(got['bound'], 'pin')
        self.assertEqual(read('Valproate a été arrêté le 12 mai 2021.', 'Valproate', 'medication')['bound'], 'upper')
        got = read('The SCN1A variant result was received on 12 May 2021.', 'SCN1A variant', 'gene')
        self.assertEqual((got['bound'], got['latest'][:10]), ('upper', '2021-05-12'))
        self.assertEqual(read('SCN1A variant on 12 May 2021.', 'SCN1A variant', 'gene'), {'reason': 'role_refused'})

    def test_phenotypes_and_procedures_are_the_event_and_a_stop_is_refused(self):
        for kind in ('phenotype', 'procedure'):
            self.assertEqual(read('An EEG on 12 May 2021.', 'An EEG', kind)['bound'], 'pin')
        self.assertEqual(read('Seizures stopped on 12 May 2021.', 'Seizures'), {'reason': 'role_refused'})

    def test_measurements_and_drug_classes_and_unknown_kinds_are_refused(self):
        for kind in ('measurement', 'drug_class', None, 'unknown'):
            self.assertEqual(read('Weight on 12 May 2021.', 'Weight', kind), {'reason': 'kind_unsupported'})

    def test_attribution_an_expression_times_only_the_only_time_taking_mention(self):
        text = 'On 12 May she had a seizure despite valproate.'
        got = read(text, 'a seizure', others=[('valproate', 'medication')])
        self.assertEqual(span_of(got), ('2021-05-12', '2021-05-12'))
        self.assertEqual(read(text, 'valproate', 'medication', others=[('a seizure', 'phenotype')]), {'reason': 'role_refused'})
        text = 'On 12 May she had a seizure and ataxia.'
        self.assertEqual(read(text, 'a seizure', others=[('ataxia', 'phenotype')]), {'reason': 'several_mentions'})
        # the same concept twice is one
        text = 'A seizure on 12 May 2021, and again a seizure.'
        self.assertEqual(span_of(read(text, 'A seizure', others=[('a seizure', 'phenotype')])), ('2021-05-12', '2021-05-12'))
        # a mention in another clause does not share
        text = 'A seizure on 12 May 2021. Also ataxia.'
        self.assertEqual(span_of(read(text, 'A seizure', others=[('ataxia', 'phenotype')])), ('2021-05-12', '2021-05-12'))
        # a mention the role table gives no range does not count
        text = 'Valproate was started on 12 May 2021 for dravet syndrome.'
        self.assertEqual(read(text, 'Valproate', 'medication', others=[('dravet syndrome', 'diagnosis')])['bound'], 'pin')
        text = 'Valproate was started and clobazam was started on 12 May 2021.'
        self.assertEqual(read(text, 'Valproate', 'medication', others=[('clobazam', 'medication')]), {'reason': 'several_mentions'})

    def test_one_clause_with_two_expressions_is_refused(self):
        self.assertEqual(read('A seizure at 8 months and again at 2 years.', 'A seizure'), {'reason': 'several_expressions'})
        self.assertEqual(read('A seizure (this week), this week.', 'A seizure')['rule'], 'this_week')
        self.assertEqual(read('A seizure on 12 May 2021 or 14 May 2021.', 'A seizure'), {'reason': 'several_expressions'})

    def test_no_expression_and_the_old_cues_are_dropped(self):
        self.assertEqual(read('Also a seizure, lasting about 20 minutes. ', 'a seizure'), {'reason': 'no_expression'})
        for text, word, kind in (('Valproate was started by the regional hospital. ', 'Valproate', 'medication'),
                                 ('This confirms Dravet syndrome. ', 'Dravet syndrome', 'diagnosis'),
                                 ('Gestart met valproïnezuur. ', 'valproïnezuur', 'medication')):
            self.assertEqual(read(text, word, kind, previous='2021-01-04'), {'reason': 'no_expression'}, text)

    def test_every_refusal_reason_is_reached(self):
        self.addCleanup(mt2._scan.cache_clear)
        reached = set()
        cases = [('A seizure on 12 May 2021 and 14 May 2021.', 'A seizure'),
                 ('Valproate on 12 May 2021.', 'Valproate'), ('A seizure.', 'A seizure'),
                 ('A seizure since the last visit.', 'A seizure'), ('A seizure on 31-02-2021.', 'A seizure'),
                 ('Seen on 04/20/2021. A seizure on 03/04/2021.', 'A seizure'),
                 ('A seizure on 12 May, as in 2019.', 'A seizure'), ('A seizure two weeks later.', 'A seizure'),
                 ('A seizure over three weeks (3 weeks ago).', 'A seizure'), ('A seizure recently.', 'A seizure'),
                 ('A seizure and 12 other things.', 'A seizure'), ('Weight on 12 May 2021.', 'Weight'),
                 ('If a seizure occurs in 2 weeks.', 'a seizure'), ('A seizure in March.', 'A seizure')]
        for text, word in cases:
            kind = 'measurement' if word == 'Weight' else 'medication' if word == 'Valproate' else 'phenotype'
            reached.add(read(text, word, kind).get('reason'))
        reached.add(read('On 12 May she had a seizure and ataxia.', 'a seizure', others=[('ataxia', 'phenotype')]).get('reason'))
        self.assertEqual(set(mt2.REASONS) - reached, set())
        self.assertEqual(reached - set(mt2.REASONS), set())


class DefectTests(unittest.TestCase):
    """Each planted defect misses on a fixture: a range that does not hold the day the text means."""
    FIXTURES = {
        # (text, mention, kind, truth day or (first, last), on, birth, previous)
        'whole_clause': ('A seizure and ataxia on 12 May 2021.', 'ataxia', 'phenotype', ('2021-05-11', '2021-05-11'), {}),
        'role_blind': ('Valproate was stopped on 12 May 2021.', 'Valproate', 'medication', ('2021-01-01', '2021-01-01'), {}),
        'yearless_previous_year': ('A seizure on 12 May.', 'seizure', 'phenotype', ('2021-05-12', '2021-05-12'), {}),
        'month_first': ('A seizure on 03-04-2021.', 'seizure', 'phenotype', ('2021-04-03', '2021-04-03'), {}),
        'event_relative_as_letter': ('A seizure two weeks later.', 'seizure', 'phenotype', ('2021-06-10', '2021-06-10'), {}),
        'rounding_only': ('A seizure about 3 weeks ago.', 'seizure', 'phenotype', ('2021-05-20', '2021-05-20'), {}),
        'season_narrow': ('A seizure in the winter of 2020.', 'seizure', 'phenotype', ('2019-11-10', '2019-11-10'), {}),
        'since_previous_cue': ('Valproate was started by the regional hospital. ', 'Valproate', 'medication',
                               ('2020-06-01', '2020-06-01'), {'previous': '2021-01-04'}),
        'naive_years': ('A seizure at 4 years.', 'seizure', 'phenotype', ('2022-12-01', '2022-12-01'), {}),
        'month_off_by_one': ('A seizure at 8 months.', 'seizure', 'phenotype', ('2019-11-01', '2019-11-01'), {}),
    }

    def meets(self, got, truth):
        if 'reason' in got:
            return None
        first, last = got['earliest'][:10], got['latest'][:10]
        return first <= truth[1] and truth[0] <= last

    def test_the_fixture_list_is_the_defect_list(self):
        self.assertEqual(set(self.FIXTURES), set(mt2.DEFECTS))

    def test_each_defect_misses_on_its_fixture_and_the_rule_does_not(self):
        for name, (text, word, kind, truth, extra) in self.FIXTURES.items():
            others = [('ataxia', 'phenotype')] if name == 'whole_clause' and word == 'ataxia' else []
            if name == 'whole_clause':
                others = [('A seizure', 'phenotype')]
            kw = dict(others=others, **extra)
            self.assertIn(self.meets(read(text, word, kind, **kw), truth), (None, True), f'{name}: the rule itself')
            with patch.object(mt2, '_DEFECT', name):
                got = read(text, word, kind, **kw)
            self.assertIs(self.meets(got, truth), False, f'{name}: {got}')

    def test_the_defect_is_part_of_the_cache_key(self):
        with patch.object(mt2, '_DEFECT', 'rounding_only'):
            a = read('A seizure about 3 weeks ago.', 'seizure')
        b = read('A seizure about 3 weeks ago.', 'seizure')
        self.assertNotEqual(a, b)


class DataTests(unittest.TestCase):
    def test_the_lexicon_digests_pin_each_file(self):
        self.assertEqual(mt2.lexicon_digests(), mt2.LEXICON_DIGESTS)
        self.assertEqual(set(mt2.LEXICON_DIGESTS), set(mt2.LEXICON_FILES))

    def test_the_cldr_pin_licence_and_extract(self):
        pin = json.loads((DATA / 'cldr-pin.json').read_text(encoding='utf-8'))
        self.assertEqual(pin['release'], '49.0.0')
        self.assertTrue(pin['archive_url'].endswith('cldr-49.0.0-json-full.zip'))
        self.assertRegex(pin['archive_sha256'], r'^[0-9a-f]{64}$')
        self.assertIn('UNICODE LICENSE V3', (DATA / 'LICENSE-CLDR').read_text(encoding='utf-8'))
        cldr = json.loads((DATA / mt2.CLDR_FILE).read_text(encoding='utf-8'))
        self.assertEqual(cldr['release'], pin['release'])
        for lang in ('en', 'nl', 'fr'):
            self.assertEqual(len(cldr['months'][lang]['wide']), 12)
            self.assertEqual(len(cldr['months'][lang]['abbreviated']), 12)
            for kind in ('cardinal', 'ordinal'):
                self.assertEqual(set(cldr['spellout'][lang][kind]), {str(n) for n in range(1, 32)})
        self.assertEqual(cldr['spellout']['en']['cardinal']['21'], ['twenty-one'])
        self.assertEqual(cldr['spellout']['nl']['ordinal']['3'], ['derde'])
        self.assertIn('vingt-et-un', cldr['spellout']['fr']['cardinal']['21'])

    def test_the_blind_lists_are_the_deliveries_schema_and_cover_every_language(self):
        blind = json.loads((DATA / 'blind-r1.json').read_text(encoding='utf-8'))
        self.assertEqual(blind['schema'], 'e0c-blind-r1')
        self.assertEqual(len(blind['categories']), 46)
        for name, cat in blind['categories'].items():
            if name == 'season_names':
                continue
            for lang in ('en', 'nl', 'fr'):
                self.assertTrue(cat[lang], (name, lang))
        for name in ('ambiguous', 'unsure'):
            self.assertTrue(blind[name])

    def test_the_development_refusals_name_their_letter_and_miss_category(self):
        for entry in json.loads((DATA / 'dev-refusals.json').read_text(encoding='utf-8')):
            self.assertTrue(entry.get('letter') and entry.get('miss_category'), entry)
            self.assertTrue(('phrase' in entry) != ('guard' in entry), entry)

    def test_no_word_has_two_roles(self):
        roles = {'month': set(mt2.MONTH_OF), 'numeral': set(mt2.NUM_OF), 'ordinal': set(mt2.ORDINAL_OF),
                 'season': set(mt2.SEASON_OF) - {'fall'}, 'unit': set(mt2._UNITS), 'approximator': set(mt2._APPROX),
                 'quantifier': set(mt2._QUANTIFIERS)}
        weekday = {w.rstrip('.') for lang in ('en', 'nl', 'fr') for w in mt2._CATS['weekday_names'][lang] if len(w.rstrip('.')) >= 5}
        roles['weekday'] = weekday
        names = sorted(roles)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                # "second" is an ordinal before a month and a unit after a numeral; position tells them apart, and a
                # duration of seconds is not a time at all
                self.assertEqual(roles[a] & roles[b] - {'second'}, set(), (a, b))
        # a month form that is also a numeral is a month only with its full stop
        self.assertNotIn('sept', mt2.MONTH_OF)
        self.assertIn('sept.', mt2.MONTH_OF)
        self.assertEqual(read('Une crise le 12 sept. 2020.', 'crise')['rule'], 'date')
        self.assertEqual(read('Une crise il y a sept jours.', 'crise')['rule'], 'days_ago')

    def test_every_blind_phrase_with_a_numeral_reads_the_same_for_digits_and_words(self):
        for digits, word in (('3 weeks ago', 'three weeks ago'), ('3 weken geleden', 'drie weken geleden'),
                             ('il y a 3 mois', 'il y a trois mois'), ('13 days ago', 'thirteen days ago'),
                             ('21 days ago', 'twenty-one days ago'), ('21 dagen geleden', 'eenentwintig dagen geleden'),
                             ('il y a 21 jours', 'il y a vingt-et-un jours')):
            self.assertEqual(read(f'A seizure {digits}.', 'seizure')['earliest'], read(f'A seizure {word}.', 'seizure')['earliest'])

    def test_the_cldr_extractor_reads_the_rules_it_claims_to(self):
        sys.path.insert(0, str(ROOT / 'tools'))
        try:
            import extract_cldr_e0c as x
        finally:
            sys.path.pop(0)
        sets = x.parse_rules('%spellout-cardinal:\n0: zero;\n1: one;\n2: two;\n20: twenty[->>];\n%%x:\n1: a;\n')
        self.assertEqual(x.render(sets, 'spellout-cardinal', 22), 'twenty-two')
        self.assertEqual(x.render(sets, 'spellout-cardinal', 20), 'twenty')
        with self.assertRaises((ValueError, KeyError)):
            x.render({'s': [(0, None, 'a <b<')]}, 's', 1)


class TruthFreeTests(unittest.TestCase):
    def test_the_modules_name_no_truth_case_link_or_annotation(self):
        for module, extra in ((mt2, ('mentions',)), (sm2, ())):
            tree = ast.parse(Path(module.__file__).read_text(encoding='utf-8'))
            names = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
            names |= {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
            names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
            names |= {a.arg for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) for a in n.args.args}
            for word in BANNED + extra:
                self.assertNotIn(word, names, f'{module.__name__} names {word}')
            imports = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            self.assertNotIn('generate', imports)

    def test_the_normaliser_reads_only_its_arguments(self):
        # the same call, whatever else is in the process: the result depends on the arguments alone
        a = read('Valproate was started on 12 May 2021.', 'Valproate', 'medication')
        mt2._scan.cache_clear()
        mt2._cues.cache_clear()
        self.assertEqual(a, read('Valproate was started on 12 May 2021.', 'Valproate', 'medication'))

    def test_the_output_is_the_same_without_the_truth(self):
        cohort = _STATE['cohort']
        stripped = json.loads(json.dumps(cohort))
        for p in stripped['patients']:
            p.pop('truth')
            p['quality'] = []
            for r in p['records']:
                r.pop('truth_event_id', None)
                for m in r.get('mentions', []):
                    m.pop('truth_event_id', None)
                    m.pop('time_expression', None)
        base = sm2.NormalisedBase(si, stripped['concepts'])
        self.assertEqual(json.dumps(sm.synthetic_ingest(stripped, sm2.NORMALISED2, base=base), sort_keys=True),
                         json.dumps(_STATE['v2'], sort_keys=True))


class BaseTests(unittest.TestCase):
    def test_any_other_timing_is_the_inner_bases_output_byte_for_byte(self):
        cohort = _STATE['cohort']
        base = sm2.NormalisedBase(si, cohort['concepts'])
        for timing in ('at_or_before_letter', 'letter'):
            self.assertEqual(json.dumps(sm.synthetic_ingest(cohort, timing, base=base)),
                             json.dumps(si.synthetic_ingest(cohort, timing)))
        gbase = sm2.NormalisedBase(gc, cohort['concepts'])
        self.assertEqual(json.dumps(sm.synthetic_ingest(cohort, series=True, base=gbase)),
                         json.dumps(gc.synthetic_ingest(cohort, series=True)))
        self.assertEqual(json.dumps(sm.synthetic_ingest(cohort, sm.NORMALISED, base=base)),
                         json.dumps(sm.synthetic_ingest(cohort, sm.NORMALISED)))

    def test_it_composes_with_the_layer_and_linker_chain_unchanged(self):
        cohort = _STATE['cohort']
        layer = _gold_layer(cohort)
        base = sm2.NormalisedBase(si, cohort['concepts'])
        chained = list(lk.iter_patients(cohort, {}, sm2.NORMALISED2, False, base, None, layer))
        direct = sm.synthetic_ingest(cohort, sm2.NORMALISED2, base=sm2.NormalisedBase(si, cohort['concepts']))['patients']
        self.assertEqual(json.dumps(chained, sort_keys=True), json.dumps(direct, sort_keys=True))
        # through the linker too: the same events, the narrowed ranges reach the linker unchanged
        linked = lk.synthetic_ingest(cohort, sm2.NORMALISED2, False, sm2.NormalisedBase(si, cohort['concepts']), layer, lk.LINKED)
        self.assertEqual(linked['provenance']['mention_time'], sm2.RULE_TEXT)
        self.assertIn('mention_link', linked['provenance'])
        ids = [e['event_id'] for p in linked['patients'] for e in p['events']]
        self.assertEqual(ids, [e['event_id'] for p in direct for e in p['events']])

    def test_the_provenance_names_the_rule_and_counts_every_mention(self):
        prov = _STATE['v2']['provenance']
        self.assertEqual(prov['mention_time'], sm2.RULE_TEXT)
        self.assertEqual(prov['converter_sha256'], si.synthetic_provenance(_STATE['cohort'], {})['converter_sha256'])
        norm = prov['mention_normaliser']
        self.assertEqual(set(norm['modules']), set(sm2.MODULES))
        self.assertEqual(norm['lexicons'], mt2.LEXICON_DIGESTS)
        counts = norm['counts']
        self.assertEqual(sum(v for k, v in counts.items() if k.startswith(('normalised_', 'fallback_'))), 2444)
        self.assertEqual(sum(v for k, v in counts.items() if k.startswith('bound_')),
                         sum(v for k, v in counts.items() if k.startswith('normalised_')))
        self.assertEqual(prov['skipped'], si.synthetic_ingest(_STATE['cohort'])['provenance']['skipped'])

    def test_only_mention_starts_change_and_never_wider_than_d30(self):
        plain = si.synthetic_ingest(_STATE['cohort'])
        for a, b in zip(plain['patients'], _STATE['v2']['patients']):
            self.assertEqual([e['event_id'] for e in a['events']], [e['event_id'] for e in b['events']])
            self.assertEqual(a['coverage'], b['coverage'])
            for x, y in zip(a['events'], b['events']):
                if x['kind'] != 'mention':
                    self.assertEqual(x, y)
                    continue
                self.assertLessEqual(x['start'][0], y['start'][0])
                self.assertLessEqual(y['start'][0], y['start'][1])
                self.assertLessEqual(y['start'][1], x['start'][1])
                y = {**y, 'evidence': {k: v for k, v in y['evidence'].items() if k != 'mention_time'}}
                self.assertEqual({**x, 'start': None}, {**y, 'start': None})

    def test_an_upper_bound_starts_at_the_floor_and_a_lower_bound_ends_at_the_letter(self):
        cohort = json.loads(json.dumps(_STATE['cohort']))
        p = cohort['patients'][0]
        note = next(r for r in p['records'] if r['kind'] == 'note' and r['mentions'])
        concepts = cohort['concepts']
        med = next((i for i, m in enumerate(note['mentions']) if concepts[m['concept']]['kind'] == 'medication'), None)
        if med is None:
            self.skipTest('no medication mention in the first note')
        m = note['mentions'][med]
        note['text'] = note['text'][:m['span'][0]] + 'x' * (m['span'][1] - m['span'][0]) + note['text'][m['span'][1]:]
        base = sm2.NormalisedBase(si, concepts)
        letter_day = note['occurred']['earliest'][:10]
        got = mt2.normalise(f'{m["text"]} was stopped on {letter_day}.', [0, len(m['text'])], note['occurred'],
                            p['birth_date'], None, kind='medication')
        self.assertEqual(got['bound'], 'upper')
        out, _ = base.convert_patient(p, si._codes(cohort), sm2.NORMALISED2)
        floor = si.earliest(p)
        for e in out['events']:
            self.assertGreaterEqual(e['start'][0], floor)

    def test_no_build_benchmark_or_page_module_imports_the_option(self):
        allowed = {'patterns/synthetic_mentions2.py', 'patterns/test_mention_time2.py', 'tools/e0c_measure.py',
                   'tools/test_e0c_measure.py'}
        for path in sorted([*ROOT.glob('patterns/*.py'), *ROOT.glob('tools/*.py'), *ROOT.glob('demos/mockups/*.py')]):
            rel = path.relative_to(ROOT).as_posix()
            tree = ast.parse(path.read_text(encoding='utf-8'))
            names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            names |= {n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            if rel not in allowed:
                self.assertFalse({x for x in names if x.split('.')[-1] in ('synthetic_mentions2', 'mention_time2')}, rel)

    def test_the_v1_modules_are_untouched(self):
        # 22 committed reports bind each of them; their digests at the merge base
        for name, digest in (('mention_time.py', _V1['mention_time.py']), ('synthetic_mentions.py', _V1['synthetic_mentions.py'])):
            self.assertEqual(hashlib.sha256((ROOT / 'patterns' / name).read_bytes()).hexdigest(), digest)


@unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
class StoreTests(unittest.TestCase):
    def test_the_default_build_is_the_converters_and_the_v2_one_differs(self):
        from . import execution_store as es
        cohort = _STATE['cohort']
        base = sm2.NormalisedBase(si, cohort['concepts'])
        with tempfile.TemporaryDirectory(prefix='e0c-store-') as tmp:
            plain = Path(es.build(si.synthetic_ingest(cohort), Path(tmp) / 'a')).name
            same = Path(es.build(sm.synthetic_ingest(cohort, base=base), Path(tmp) / 'b')).name
            narrowed = es.build(_STATE['v2'], Path(tmp) / 'c')
            self.assertEqual(plain, same)
            self.assertNotEqual(plain, Path(narrowed).name)
            event = next(e for p in _STATE['v2']['patients'] for e in p['events'] if 'mention_time' in e['evidence'])
            with es.open_store(narrowed) as store:
                got = store.query('SELECT start_lo, start_hi FROM events WHERE event_id = ?', [event['event_id']])
            self.assertEqual([list(r) for r in got], [event['start']])


class CohortTests(unittest.TestCase):
    def test_narrowed_ranges_lie_within_d30_and_meet_the_true_day(self):
        """E0c rule 1 on the page's cohort. This test reads the truth, to score."""
        misses, counts = score(_STATE['cohort'], _STATE['v2'])
        self.assertEqual(misses, [])
        self.assertEqual(counts['mentions'], 2444)
        v1 = sm.synthetic_ingest(_STATE['cohort'], sm.NORMALISED)
        v1_narrowed = sum('mention_time' in e['evidence'] for p in v1['patients'] for e in p['events'])
        self.assertGreater(counts['narrowed'], 0.8 * (v1_narrowed - 129))

    def test_each_planted_defect_misses_on_the_generators_wording_or_is_ruled_reported(self):
        missed = {}
        for name in ('naive_years', 'month_off_by_one', 'rounding_only'):
            with patch.object(mt2, '_DEFECT', name):
                base = sm2.NormalisedBase(si, _STATE['cohort']['concepts'])
                misses, _ = score(_STATE['cohort'], sm.synthetic_ingest(_STATE['cohort'], sm2.NORMALISED2, base=base))
            missed[name] = len(misses)
        self.assertTrue(all(missed.values()), missed)


def score(cohort, ingest):
    """(misses, counts): narrowed mentions whose range misses the truth day (D30's test of the bound)."""
    misses, counts = [], {'mentions': 0, 'narrowed': 0}
    for p, converted in zip(sorted(cohort['patients'], key=lambda p: p['patient_id']), ingest['patients']):
        events = {}
        for x in p['truth']['events']:
            events.setdefault(x['event_id'], []).append(x)
        records = {r['record_id']: r for r in p['records']}
        birth = datetime.fromisoformat(p['birth_date'][:10] + 'T00:00')
        for e in converted['events']:
            if e['kind'] != 'mention':
                continue
            counts['mentions'] += 1
            if 'mention_time' not in e['evidence']:
                continue
            counts['narrowed'] += 1
            record_id, i = e['event_id'].split('/', 1)[1].split('#m')
            m = records[record_id]['mentions'][int(i)]
            same = events[m['truth_event_id']]
            assert len(same) == 1, (e['event_id'], same)
            lo = si.micros((birth + timedelta(days=same[0]['day'])).isoformat(timespec='minutes'))
            if not (e['start'][0] <= lo + DAY - 1 and lo <= e['start'][1]):
                misses.append(e['event_id'])
    return misses, counts


def _gold_layer(cohort):
    annotations = {(p['patient_id'], r['source'], r['record_id']): [ml.pick(m, ml.CONVERTER_FIELDS) for m in r['mentions']]
                   for p in cohort['patients'] for r in p['records'] if r['kind'] in si.MENTION_KINDS}
    layer = ml.build_layer(cohort, annotations, 'gold')
    ml.check_layer(cohort, layer)
    return layer


# the v1 modules' digests: 22 committed reports bind each, so v2 lives in new modules and these must not move
_V1 = {'mention_time.py': 'bb779fdf0559560fed0fd33113fada4bdb52d495520c011986b2c3932cc9c982', 'synthetic_mentions.py': '6231d82f9992367b1846b0a17ce81330cc6b3f2a7272fbeb78319a8b9c4f844e'}
_STATE = {}


def setUpModule():
    with tempfile.TemporaryDirectory(prefix='e0c-cohort-') as tmp:
        subprocess.run([sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', f'{tmp}/cohort.json'],
                       check=True, capture_output=True, cwd=ROOT)
        _STATE['cohort'] = json.loads(Path(f'{tmp}/cohort.json').read_text(encoding='utf-8'))
    base = sm2.NormalisedBase(si, _STATE['cohort']['concepts'])
    _STATE['v2'] = sm.synthetic_ingest(_STATE['cohort'], sm2.NORMALISED2, base=base)


if __name__ == '__main__':
    unittest.main()
