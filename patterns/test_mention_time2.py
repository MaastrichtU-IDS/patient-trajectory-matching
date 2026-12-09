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


def read(text, mention, kind='procedure', on='2021-06-15', birth='2019-03-10', previous=None, others=(), occurrence=0):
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
        for text, word in (('Une crise le 12 janv 2021.', 'crise'),
                           ('Een aanval op 12 okt 2020.', 'aanval'), ('A seizure on 12 Sep 2020.', 'seizure'),
                           ('Une crise le 12 févr 2020.', 'crise')):
            self.assertEqual(read(text, word)['rule'], 'date', text)
        # R11: a full stop after an abbreviation ends the clause as in v1, so "12 janv. 2021" is not read (refused)
        for text, word in (('Une crise le 12 janv. 2021.', 'crise'), ('Une crise le 12 sept. 2020.', 'crise')):
            self.assertIn('reason', read(text, word), text)
        got = read('Une crise le 12 janv. 2021. Autre.', 'crise')
        self.assertIn('reason', got)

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

    def test_every_yearless_date_is_refused_whatever_else_the_letter_says(self):
        """Y0: a day and month, or a month, without a year is never placed (the checkpoint-1 Y1 convention is superseded)."""
        for text, word in (('A seizure on 12 May.', 'seizure'), ('A seizure on 12 July.', 'seizure'),
                           ('Een aanval op 12 juli.', 'aanval'), ('Une crise le 15 juin.', 'crise'),
                           ('A seizure on 29 February.', 'seizure'), ('A seizure in March.', 'seizure'),
                           ('A seizure in August.', 'seizure'), ('A seizure in early August.', 'seizure'),
                           ('Een aanval in augustus.', 'aanval'), ('Une crise en mars.', 'crise'),
                           ('Seen in 2021. A seizure on 12 May.', 'seizure'), ('A seizure on 12 May, as in 2019.', 'seizure'),
                           ('A seizure on May 12.', 'seizure'), ('A seizure in 2019, then in August.', 'seizure')):
            self.assertEqual(read(text, word), {'reason': 'yearless'}, text)
        self.assertEqual(span_of(read('A seizure on 12 May 2021.', 'seizure')), ('2021-05-12', '2021-05-12'))

    def test_the_planted_yearless_defect_places_the_date_in_the_year_before_the_letter(self):
        self.addCleanup(mt2._scan.cache_clear)
        with patch.object(mt2, '_DEFECT', 'yearless_previous_year'):
            got = read('A seizure on 12 May.', 'seizure')
        self.assertEqual((span_of(got), got['rule']), (('2020-05-12', '2020-05-12'), 'date_yearless'))

    def test_months_with_a_year_and_their_parts(self):
        for text, word in (('A seizure in August 2020.', 'seizure'), ('A seizure in early August 2020.', 'seizure'),
                           ('A seizure in mid-August 2020.', 'seizure'), ('A seizure in late August 2020.', 'seizure'),
                           ('Een aanval begin augustus 2020.', 'aanval'), ('Een aanval eind augustus 2020.', 'aanval'),
                           ('Une crise début août 2020.', 'crise'), ('Une crise fin août 2020.', 'crise'),
                           ('Une crise à la mi-août 2020.', 'crise'), ('Een aanval in augustus 2020.', 'aanval')):
            got = read(text, word)
            self.assertEqual((span_of(got), got['rule']), (('2020-08-01', '2020-08-31'), 'month'), text)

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
        self.assertEqual(read('A seizure in the summer.', 'seizure'), {'reason': 'unparsed_time_token'})

    def test_since_the_previous_visit(self):
        for text, word in (('Valproate was started since the last visit.', 'Valproate'),
                           ('Valproaat werd gestart sinds het vorige consult.', 'Valproaat'),
                           ('Valproate a été débuté depuis la dernière consultation.', 'Valproate')):
            got = read(text, word, 'medication', previous='2021-01-04')
            self.assertEqual((span_of(got), got['rule'], got['anchor']),
                             (('2021-01-04', '2021-06-15'), 'since_previous_visit', 'previous_letter'), text)
            self.assertEqual(read(text, word, 'medication'), {'reason': 'no_previous_letter'}, text)
        # a phenotype or procedure never reads it: "since the last visit" is a state, not an onset
        for kind in ('phenotype', 'procedure'):
            self.assertEqual(read('A seizure since the last visit.', 'seizure', kind, previous='2021-01-04'),
                             {'reason': 'role_refused'})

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
        got = read('A seizure before the age of 2 years.', 'seizure')
        self.assertEqual((got['bound'], got['earliest'], got['rule']), ('upper', mt2.OPEN, 'before_age'))
        for text, word in (('A seizure at the age of 4.', 'seizure'), ('Een aanval op de leeftijd van 4.', 'aanval'),
                           ('Une crise à l\'âge de 4.', 'crise'), ('A seizure before the age of 2.', 'seizure')):
            self.assertIn('reason', read(text, word), text)   # R11: a number without a written unit is no age
        self.assertGreaterEqual(days(got)[1], 3 * 365 - 1)
        got = read('Valproate started since the age of 2 years.', 'Valproate', 'medication')
        self.assertEqual((got['bound'], got['latest'][:10], got['rule']), ('lower', '2021-06-15', 'since_age'))
        self.assertLessEqual(days(got)[0], 1.5 * 365)

    def test_a_since_construction_is_a_state_that_began_then_so_a_phenotype_or_procedure_refuses_it(self):
        for kind in ('phenotype', 'procedure'):
            for text, word in (('Seizures for the past 3 months.', 'Seizures'), ('Aanvallen sinds 3 maanden.', 'Aanvallen'),
                               ('Des crises depuis 3 mois.', 'crises'), ('Seizures since 12 May 2021.', 'Seizures'),
                               ('A seizure since the age of 2 years.', 'seizure')):
                self.assertEqual(read(text, word, kind), {'reason': 'role_refused'}, (kind, text))
        got = read('Valproate for the past 3 months.', 'Valproate', 'medication')
        self.assertEqual(got, {'reason': 'role_refused'})
        got = read('Valproate started since the age of 2 years.', 'Valproate', 'medication')
        self.assertEqual((got['bound'], got['latest'][:10], got['rule']), ('lower', '2021-06-15', 'since_age'))
        with patch.object(mt2, '_DEFECT', 'phenotype_role_blind'):
            got = read('Seizures since 12 May 2021.', 'Seizures', 'phenotype')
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
        got = read('Dravet syndrome since 12 May 2021.', 'Dravet syndrome', 'diagnosis')
        self.assertEqual((got['bound'], got['latest'][:10]), ('upper', '2021-05-12'))
        for text in ('Suspected Dravet syndrome on 12 May 2021.', 'Dravet syndrome on 12 May 2021.'):
            self.assertEqual(read(text, 'Dravet syndrome', 'diagnosis'), {'reason': 'role_refused'}, text)

    def test_genetic_tests(self):
        got = read('The exome sample was sent on 12 May 2021, for SCN1A.', 'SCN1A', 'gene')
        self.assertEqual(got['bound'], 'pin')
        self.assertEqual(read('Valproate a été arrêté le 12 mai 2021.', 'Valproate', 'medication')['bound'], 'upper')
        # round 2's gen_performed words ("result", "result received") and diagnosis_noun forms ("known with") refuse
        self.assertEqual(read('The SCN1A variant result was received on 12 May 2021.', 'SCN1A variant', 'gene'),
                         {'reason': 'role_refused'})
        self.assertEqual(read('Known with Dravet syndrome since 12 May 2021.', 'Dravet syndrome', 'diagnosis'),
                         {'reason': 'role_refused'})
        self.assertEqual(read('SCN1A variant on 12 May 2021.', 'SCN1A variant', 'gene'), {'reason': 'role_refused'})

    def test_phenotypes_and_procedures_are_the_event_and_a_stop_is_refused(self):
        for kind in ('phenotype', 'procedure'):
            self.assertEqual(read('An EEG on 12 May 2021.', 'An EEG', kind)['bound'], 'pin')
        self.assertEqual(read('Seizures stopped on 12 May 2021.', 'Seizures'), {'reason': 'role_refused'})

    def test_measurements_and_drug_classes_and_unknown_kinds_are_refused(self):
        for kind in ('measurement', 'drug_class', None, 'unknown'):
            self.assertEqual(read('Weight on 12 May 2021.', 'Weight', kind), {'reason': 'kind_unsupported'})

    def test_attribution_an_expression_times_only_the_only_time_taking_mention(self):
        text = 'On 12 May 2021 she had a seizure and valproate.'
        got = read(text, 'a seizure', others=[('valproate', 'medication')])
        self.assertEqual(span_of(got), ('2021-05-12', '2021-05-12'))
        self.assertEqual(read(text, 'valproate', 'medication', others=[('a seizure', 'phenotype')]), {'reason': 'role_refused'})
        text = 'On 12 May 2021 she had a seizure and ataxia.'
        self.assertEqual(read(text, 'a seizure', others=[('ataxia', 'phenotype')]), {'reason': 'several_mentions'})
        # checkpoint 3 (H3, H5): a second mention of the same group refuses, whatever its words
        text = 'A seizure on 12 May 2021, and a seizure.'
        self.assertEqual(read(text, 'A seizure', others=[('a seizure', 'phenotype')]), {'reason': 'several_mentions'})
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
                 ('A seizure before March 2024.', 'A seizure'), ('A seizure at 6 months on valproate.', 'A seizure'),
                 ('A seizure over three weeks (3 weeks ago).', 'A seizure'), ('A seizure recently.', 'A seizure'),
                 ('A seizure and 12 other things.', 'A seizure'), ('Weight on 12 May 2021.', 'Weight'),
                 ('If a seizure occurs in 2 weeks.', 'a seizure'), ('A seizure in March.', 'A seizure'),
                 ('Seizures classified according to ILAE 2017.', 'Seizures'),
                 ('Two weeks after the infection in March 2023 she developed ataxia.', 'ataxia')]
        for text, word in cases:
            kind = 'measurement' if word == 'Weight' else 'medication' if word == 'Valproate' else 'phenotype'
            reached.add(read(text, word, kind).get('reason'))
        reached.add(read('On 12 May 2021 she had a seizure and ataxia.', 'a seizure', others=[('ataxia', 'phenotype')]).get('reason'))
        self.assertEqual(set(mt2.REASONS) - reached, set())
        self.assertEqual(reached - set(mt2.REASONS), set())


class ReviewRegressionTests(unittest.TestCase):
    """The independent review's reproducers (checkpoint 1, hazards 1-11), each with Dutch and French counterparts: every one of
    them was a miss or a coverage hazard, and each is now a refusal or, for the controls, still a pin. L = 2024-06-15,
    B = 2018-03-10, P = 2023-12-01."""
    L, B, P = '2024-06-15', '2018-03-10', '2023-12-01'

    def go(self, text, word, kind='phenotype', on=None, **kw):
        return read(text, word, kind, on=on or self.L, birth=self.B, previous=kw.pop('previous', self.P), **kw)

    def refused(self, cases, kind='phenotype', on=None):
        for text, word in cases:
            self.assertIn('reason', self.go(text, word, kind, on), text)

    def test_1_age_units_are_read_as_their_unit_or_refused_never_as_years(self):
        on = '2028-06-15'
        for text, word in (('Seizures began at 6 weeks.', 'Seizures'), ('Seizures began at 6 weeks of age.', 'Seizures'),
                           ('Seizures began at the age of 6 weeks.', 'Seizures'), ('Seizures began at 6 wks.', 'Seizures'),
                           ('CDKL5-related seizures began at 3 weeks of age.', 'seizures'),
                           ('Infantiele spasmen begonnen op de leeftijd van 6 weken.', 'spasmen'),
                           ('De aanvallen begonnen op 6 weken.', 'aanvallen')):
            got = self.go(text, word, on=on)
            self.assertEqual(got['rule'], 'age_weeks', text)
            self.assertLess(days(got, self.B)[1], 80, text)
        for text, word in (('Seizures began at 6 mo.', 'Seizures'), ('Seizures began at 6 mths.', 'Seizures'),
                           ('Seizures began at 6 m.', 'Seizures'), ('De aanvallen begonnen op 6 mnd.', 'aanvallen'),
                           ('Les crises ont débuté à 6 mois.', 'crises')):
            got = self.go(text, word, on=on)
            self.assertEqual(got['rule'], 'age_months', text)
            self.assertLess(days(got, self.B)[1], 300, text)
        # a decimal, a range, a year;month form, a number with a word after it: refused, not read as years
        self.refused([('Seizures began at 6-9 months.', 'Seizures'), ('Seizures began at 2.5 years.', 'Seizures'),
                      ('Seizures began at 1.5 years.', 'Seizures'), ('Seizures began at 2;3 years.', 'Seizures'),
                      ('De aanvallen begonnen op 2,5 jaar.', 'aanvallen'), ('De aanvallen begonnen op 2;3.', 'aanvallen'),
                      ('Les crises ont débuté à 2,5 ans.', 'crises'), ('Les crises ont débuté à 6 semaines.', 'crises'),
                      ('At the age of 2 she was admitted.', 'admitted')], on=on)
        self.assertEqual(self.go('Seizures began at 4 years.', 'Seizures', on=on)['rule'], 'age_years')

    def test_1_every_week_age_holds_its_day_under_truncation_and_rounding(self):
        for day in range(7, 300):
            for n in {day // 7, round(day / 7)}:
                got = self.go(f'Seizures began at {n} weeks.', 'Seizures', on='2024-06-15')
                lo, hi = days(got, self.B)
                self.assertTrue(lo <= day <= hi, (day, n, lo, hi))

    def test_2_a_limit_word_before_a_time_refuses(self):
        for text, word in (('Ataxia appeared before March 2024.', 'Ataxia'), ('Ataxia appeared after 2021.', 'Ataxia'),
                           ('Ataxia was seen until March 2024.', 'Ataxia'), ('By March 2024 she had developed ataxia.', 'ataxia'),
                           ('Ataxia present from March 2024.', 'Ataxia'), ('Ataxia present as of March 2024.', 'Ataxia'),
                           ('Ataxia since at least March 2024.', 'Ataxia'), ('Ataxie voor maart 2024.', 'Ataxie'),
                           ('Ataxie vóór maart 2024.', 'Ataxie'), ('Ataxie na maart 2024.', 'Ataxie'),
                           ('Ataxie tot maart 2024.', 'Ataxie'), ('Ataxie vanaf maart 2024.', 'Ataxie'),
                           ('Ataxie avant mars 2024.', 'Ataxie'), ('Ataxie après mars 2024.', 'Ataxie'),
                           ("Ataxie jusqu'en mars 2024.", 'Ataxie'), ('Ataxia before the 12th of March 2024.', 'Ataxia')):
            for kind in ('phenotype', 'procedure'):
                self.assertEqual(self.go(text, word, kind), {'reason': 'limit_word'}, (kind, text))
        self.assertEqual(self.go('Ataxia in March 2024.', 'Ataxia', 'procedure')['rule'], 'month')

    def test_5_a_comparative_before_an_ago_refuses(self):
        for text, word in (('Ataxia more than 2 years ago.', 'Ataxia'), ('Ataxia at least 2 years ago.', 'Ataxia'),
                           ('Ataxia upwards of 2 years ago.', 'Ataxia'), ('Ataxia > 2 years ago.', 'Ataxia'),
                           ('Ataxia less than 3 weeks ago.', 'Ataxia'), ('Ataxia up to 3 weeks ago.', 'Ataxia'),
                           ('Ataxia < 3 weeks ago.', 'Ataxia'), ('Ataxia under a year ago.', 'Ataxia'),
                           ('Ataxia over a year ago.', 'Ataxia'), ('Ataxie meer dan 2 jaar geleden.', 'Ataxie'),
                           ('Ataxie minstens 2 jaar geleden.', 'Ataxie'), ('Ataxie ten minste 2 jaar geleden.', 'Ataxie'),
                           ('Ataxie langer dan 2 jaar geleden.', 'Ataxie'), ('Ataxie al 2 jaar geleden.', 'Ataxie'),
                           ('Ataxie minder dan 3 weken geleden.', 'Ataxie'), ('Ataxie il y a plus de 2 ans.', 'Ataxie'),
                           ('Ataxie il y a moins de 3 semaines.', 'Ataxie'), ('Ataxie il y a au moins 2 ans.', 'Ataxie')):
            self.assertIn('reason', self.go(text, word, 'procedure'), text)
        self.assertEqual(self.go('Ataxia 3 weeks ago.', 'Ataxia', 'procedure')['rule'], 'weeks_ago')

    def test_3_a_phenotype_is_pinned_only_where_the_clause_says_nothing_of_now_change_or_a_lasting_state(self):
        self.refused([('She is a 6-year-old girl with Dravet syndrome and developmental delay.', 'developmental delay'),
                      ('Une fillette de 6 ans avec un retard de développement.', 'retard de développement'),
                      ('Een meisje van 6 jaar oud met een ontwikkelingsachterstand.', 'ontwikkelingsachterstand'),
                      ('On examination today she has hypotonia.', 'hypotonia'), ('This year she has had hypotonia.', 'hypotonia'),
                      ('Bij onderzoek vandaag heeft zij hypotonie.', 'hypotonie'),
                      ("À l'examen aujourd'hui elle présente une hypotonie.", 'hypotonie'),
                      ('Her seizures worsened in May 2024.', 'seizures'), ('Seizure frequency increased in March 2024', 'Seizure'),
                      ('The seizures recurred in April 2024.', 'seizures'), ('Her last seizure was on 12 May 2024.', 'seizure'),
                      ('He had a further seizure on 12 May 2024.', 'seizure'), ('Seizures resolved in 2023.', 'Seizures'),
                      ('Hypotonia already present in March 2024.', 'Hypotonia'),
                      ('Ses crises se sont aggravées en mai 2024.', 'crises'), ('De aanvallen namen toe in mei 2024.', 'aanvallen'),
                      ('Since the last visit her seizures have improved.', 'seizures'),
                      ('Seizures well controlled since March 2024.', 'Seizures'),
                      ('In the last 2 weeks she has had daily seizures.', 'seizures'),
                      ('Seizures more frequent for 3 months now.', 'Seizures'), ('Sinds 3 maanden dagelijks aanvallen.', 'aanvallen'),
                      ('No further seizures since the age of 4.', 'seizures'), ('Seizure-free since January 2024.', 'Seizure'),
                      ('Depuis 3 mois, des crises quotidiennes.', 'crises')])
        # controls: an onset stays a pin
        for text, word, rule in (('Seizures began in March 2024.', 'Seizures', 'month'),
                                 ('Seizures began on 12 May 2024.', 'Seizures', 'date'),
                                 ('De aanvallen begonnen in mei 2023.', 'aanvallen', 'month'),
                                 ('Les crises ont débuté en mai 2023.', 'crises', 'month'),
                                 ('Seizures began at 8 months.', 'Seizures', 'age_months')):
            self.assertEqual(self.go(text, word)['rule'], rule, text)

    def test_3_the_phenotype_refusals_are_the_planted_defect_phenotype_role_blind(self):
        self.addCleanup(mt2._scan.cache_clear)
        text, word = 'Her seizures worsened in May 2024.', 'seizures'
        self.assertIn('reason', self.go(text, word))
        with patch.object(mt2, '_DEFECT', 'phenotype_role_blind'):
            got = self.go(text, word)
            self.assertEqual((got['rule'], got['bound']), ('month', 'pin'))
            self.assertEqual(self.go('She is a 6-year-old girl with ataxia.', 'ataxia')['rule'], 'age_years')

    def test_4_a_noun_diagnosis_is_not_the_day_it_was_made(self):
        for text, word in (('She is a 6-year-old girl with a diagnosis of Dravet syndrome.', 'Dravet syndrome'),
                           ('Referred in March 2024 with a diagnosis of Dravet syndrome.', 'Dravet syndrome'),
                           ('The diagnosis of Dravet syndrome was revised to GEFS+ in March 2024.', 'Dravet syndrome'),
                           ('We discussed the diagnosis of Dravet syndrome on 3 June 2024.', 'Dravet syndrome'),
                           ('Dravet syndrome was confirmed on genetic testing sent in March 2024.', 'Dravet syndrome'),
                           ('Diagnose Dravet-syndroom in maart 2024.', 'Dravet-syndroom'),
                           ('Diagnostic de syndrome de Dravet en mars 2024.', 'syndrome de Dravet'),
                           ('Het syndroom van Dravet werd herzien in maart 2024.', 'syndroom van Dravet')):
            self.assertIn('reason', self.go(text, word, 'diagnosis'), text)
        for text, word in (('Dravet syndrome was diagnosed in March 2024.', 'Dravet syndrome'),
                           ('Dravet-syndroom werd gediagnosticeerd in maart 2024.', 'Dravet-syndroom'),
                           ('Syndrome de Dravet diagnostiqué en mars 2024.', 'Syndrome de Dravet')):
            self.assertEqual(self.go(text, word, 'diagnosis')['bound'], 'pin', text)

    def test_6_two_roles_in_one_clause_refuse_whatever_stands_between_the_cues(self):
        for text in ('Valproate started at another hospital was stopped in March 2024.',
                     'Valproate started by her GP was stopped in March 2024.',
                     'Valproate was started elsewhere and has now been weaned in March 2024.',
                     'Valproate was started and stopped on 12 May 2024.',
                     'Valproaat gestart door de huisarts werd gestopt in maart 2024.',
                     'Valproaat werd elders gestart en is nu afgebouwd in maart 2024.',
                     'Valproate débuté ailleurs a été arrêté en mars 2024.',
                     'Valproate a été débuté puis arrêté le 12 mai 2024.'):
            self.assertIn('reason', self.go(text, 'Valproate' if text.startswith('Valproate') else 'Valproaat', 'medication'), text)
        self.assertEqual(self.go('Valproate was started in March 2024.', 'Valproate', 'medication')['bound'], 'pin')
        self.assertEqual(self.go('Valproate was stopped in March 2024.', 'Valproate', 'medication')['bound'], 'upper')
        self.assertEqual(self.go('Valproaat werd gestopt in maart 2024.', 'Valproaat', 'medication')['bound'], 'upper')
        # diagnoses and genetic tests too
        self.assertEqual(self.go('Known with Dravet syndrome, diagnosed in March 2024.', 'Dravet syndrome', 'diagnosis'),
                         {'reason': 'role_refused'})
        self.assertEqual(self.go('SCN1A sample sent in March 2024, result came back.', 'SCN1A', 'gene'), {'reason': 'role_refused'})

    def test_7_a_request_or_a_performance_is_not_the_sample_day(self):
        for text, word in (('Genetic testing for SCN1A was requested in March 2024.', 'SCN1A'),
                           ('SCN1A was ordered in March 2024.', 'SCN1A'), ('Referred for SCN1A testing in March 2024.', 'SCN1A'),
                           ('Consented for SCN1A in March 2024.', 'SCN1A'), ('SCN1A werd aangevraagd in maart 2024.', 'SCN1A'),
                           ('SCN1A testing was performed in March 2024.', 'SCN1A'),
                           ('SCN1A testing was done in March 2024.', 'SCN1A'), ('SCN1A a été réalisé en mars 2024.', 'SCN1A'),
                           ('SCN1A werd uitgevoerd in maart 2024.', 'SCN1A'), ('SCN1A a été demandé en mars 2024.', 'SCN1A')):
            self.assertIn('reason', self.go(text, word, 'gene'), text)
        self.assertEqual(self.go('The SCN1A sample was sent in March 2024.', 'SCN1A', 'gene')['bound'], 'pin')

    def test_8_a_number_that_is_not_the_age_at_the_finding_refuses(self):
        self.refused([('At 6 months on valproate seizures persisted.', 'seizures'), ("Seizures began at 3 months' follow-up.", 'Seizures'),
                      ('Seizures began at 3 months of follow-up.', 'Seizures'), ('Seizures began at 6 months post-op.', 'Seizures'),
                      ('Seizures began at 6 months after surgery.', 'Seizures'), ('Seizures began at 6 months into treatment.', 'Seizures'),
                      ('Aanvallen begonnen op 6 maanden na operatie.', 'Aanvallen'),
                      ('Crises débutées à 6 mois sous valproate.', 'Crises'), ('Crises débutées à 6 mois après la chirurgie.', 'Crises')])
        self.assertEqual(self.go('Seizures began at 6 months of age.', 'Seizures')['rule'], 'age_months')
        self.assertEqual(self.go('Seizures began at 6 months of life.', 'Seizures')['rule'], 'age_months')

    def test_9_a_month_followed_by_a_count_is_not_a_date(self):
        self.refused([('In March 3 seizures occurred.', 'seizures'), ('In June 4 seizures were recorded.', 'seizures'),
                      ('In mei 2 aanvallen.', 'aanvallen'), ('En mai 2 crises.', 'crises'),
                      ('Since March 2 seizures have occurred.', 'seizures'), ('In March 2024 3 seizures occurred.', 'seizures')],
                     'procedure')

    def test_10_the_yearless_gaps_close_under_y0(self):
        self.refused([('She was seen in clinic on 03/04/2019. On 12 May she had her first seizure.', 'seizure'),
                      ('She was seen in clinic on 2019-04-03. On 12 May she had her first seizure.', 'seizure'),
                      ("She had a seizure in '19.", 'seizure'), ('She had a seizure in ’19.', 'seizure')], 'procedure')
        self.assertEqual(self.go('She was admitted 3 years ago.', 'admitted', 'procedure')['rule'], 'years_ago')

    def test_11_a_prescription_or_a_plan_is_not_a_start(self):
        for text in ('Valproate was prescribed in March 2024; she started it in May.', 'Valproate was prescribed in March 2024.',
                     'Starting valproate in March 2024 was discussed but not done.', 'Valproate was considered in March 2024.',
                     'Valproaat werd voorgeschreven in maart 2024.', 'Valproate a été prescrit en mars 2024.',
                     'Valproaat werd besproken in maart 2024.', 'Le démarrage du valproate a été discuté en mars 2024.'):
            self.assertIn('reason', self.go(text, 'Valproate' if 'Valproate' in text else 'valproate' if 'valproate' in text
                                            else 'Valproaat', 'medication'), text)

    def test_the_refusals_come_before_any_narrowing_so_the_other_lists_stay_empty_of_additions(self):
        # a round-2 list can only refuse or identify a unit: the loose reader fills a number and wildcards, nothing else
        self.assertTrue(mt2._loose('more than {N}').startswith('(?<!\\w)more'))
        self.assertIsNotNone(mt2._words([r'never'], ()).search('she never did'))


class RoundTwoTests(unittest.TestCase):
    """The second blind round (`blind-r2.json`, digest-pinned): its lists only refuse or identify a unit, never narrow otherwise."""

    def test_the_file_is_pinned_and_read(self):
        self.assertIn('blind-r2.json', mt2.LEXICON_DIGESTS)
        self.assertIn('patterns/data/mention_time2/blind-r2.json', mt2.lexicon_digests())
        self.assertEqual(mt2._R2['unit_days']['en'][0], 'day')
        self.assertTrue(mt2._R2_UNITS)

    def test_unit_words_it_names_are_read_as_units_and_the_risky_ones_are_not(self):
        for text, word in (('A seizure at 6 wks.', 'seizure'), ('Een aanval op 6 wkn.', 'aanval'), ('Een aanval op 6 weken.', 'aanval')):
            got = read(text, word)
            self.assertEqual((got['rule'], got['earliest'][:10], got['latest'][:10]), ('age_weeks', '2019-04-17', '2019-04-27'), text)
        self.assertEqual(read('A seizure at 6 mnd.', 'seizure')['rule'], 'age_months')
        # single letters, "mon" (Monday), French "sa" and UK fractions are not units here: the number stays uncovered and refuses
        for text, word in (('A seizure at 6 w.', 'seizure'), ('Une crise à 32 SA.', 'crise'), ('A seizure at 6/52.', 'seizure'),
                           ('A seizure at 3/12.', 'seizure')):
            self.assertIn('reason', read(text, word), text)
        # a word two units claim ("jr": Dutch years, French days) is not read in either
        self.assertNotIn('jr', mt2._R2_UNITS)
        self.assertNotIn('sa', mt2._R2_UNITS)
        self.assertNotIn('m', mt2._R2_UNITS)

    def test_gestational_and_corrected_ages_are_never_a_postnatal_age(self):
        for text, word in (('A seizure at 32 weeks gestation.', 'seizure'), ('A seizure at 38 weken AD.', 'aanval'),
                           ('Een aanval bij 38 weken zwangerschapsduur.', 'aanval'), ('Une crise à 32 SA.', 'crise'),
                           ('A seizure at 6 weeks corrected age.', 'seizure'), ('A seizure at 6 months corrected.', 'seizure'),
                           ('Een aanval op 6 maanden gecorrigeerd.', 'aanval'), ('Une crise à 6 mois corrigés.', 'crise')):
            word = 'seizure' if 'seizure' in text else 'aanval' if 'aanval' in text else 'crise'
            self.assertIn('reason', read(text, word), text)
        got = read('A seizure at 6 months of age.', 'seizure')
        self.assertEqual(got['rule'], 'age_months')

    def test_a_number_after_a_month_name_that_is_neither_a_day_nor_a_year_refuses(self):
        for text, word in (('A seizure in March 3 times.', 'seizure'), ('Een aanval in maart 3 keer.', 'aanval'),
                           ('Une crise en mars 3 fois.', 'crise')):
            self.assertIn('reason', read(text, word), text)
        self.assertEqual(read('A seizure in March 2021.', 'seizure')['rule'], 'month')

    def test_hedged_since_and_present_state_words_refuse(self):
        for text, word, kind in (('Ataxia since at least March 2021.', 'Ataxia', 'phenotype'),
                                 ('Ataxia momenteel sinds maart 2021.', 'Ataxia', 'phenotype'),
                                 ('Ataxie actuellement, depuis mars 2021.', 'Ataxie', 'phenotype')):
            self.assertIn('reason', read(text, word, kind), text)


# Checkpoint 3: every reproducer of the second review (review-cp2, H1-H10), with Dutch and French counterparts. Each must refuse.
F, M, D, G = 'phenotype', 'medication', 'diagnosis', 'gene'
REVIEW_CP2_CASES = [
 # H1
 ('Two weeks after the infection in March 2023 she developed ataxia.', 'ataxia', F, ()),
 ('Two weeks after the infection in March 2023 valproate was started.', 'valproate', M, ()),
 ('Months after the infection in March 2022 she developed ataxia.', 'ataxia', F, ()),
 ('Weeks after the infection in March 2023 she developed ataxia.', 'ataxia', F, ()),
 ('Drie weken na de infectie in maart 2023 ontstond ataxie.', 'ataxie', F, ()),
 ('Drie weken na de infectie van maart 2023 werd valproaat gestart.', 'valproaat', M, ()),
 ('Ataxia appeared, two weeks after the infection in March 2023.', 'Ataxia', F, ()),
 ('Ataxia appeared in the months after her March 2023 infection.', 'Ataxia', F, ()),
 ('Ataxia appeared in the wake of the March 2023 infection.', 'Ataxia', F, ()),
 ('Ataxia appeared in the aftermath of the March 2023 infection.', 'Ataxia', F, ()),
 ('Ataxia appeared as a result of the March 2023 infection.', 'Ataxia', F, ()),
 ('Ataxia appeared due to the March 2023 infection.', 'Ataxia', F, ()),
 ("L'ataxie est apparue dans les semaines suivant mars 2023.", 'ataxie', F, ()),
 ("L'ataxie est apparue à la suite de l'infection de mars 2023.", 'ataxie', F, ()),
 ("L'ataxie est apparue suite à l'infection de mars 2023.", 'ataxie', F, ()),
 ("L'ataxie est apparue depuis l'infection de mars 2023.", 'ataxie', F, ()),
 ('Ataxie ontstond na de infectie in maart 2023.', 'Ataxie', F, ()),
 ('Ataxie ontstond sinds de infectie in maart 2023.', 'Ataxie', F, ()),
 ('Ataxie ontstond volgend op de infectie van maart 2023.', 'Ataxie', F, ()),
 ('Ataxie ontstond naar aanleiding van de infectie in maart 2023.', 'Ataxie', F, ()),
 ('Ataxie ontstond in de nasleep van de infectie in maart 2023.', 'Ataxie', F, ()),
 ('After the MMR vaccination in March 2021 she developed febrile seizures.', 'febrile seizures', F, ()),
 ('Since the MMR vaccination in March 2021 she has had febrile seizures.', 'febrile seizures', F, ()),
 ('Na de vaccinatie in maart 2021 ontwikkelde zij koortsstuipen.', 'koortsstuipen', F, ()),
 ('Après la vaccination en mars 2021 elle a présenté des convulsions fébriles.', 'convulsions fébriles', F, ()),
 ('Following a fever in December 2021, she developed seizures.', 'seizures', F, ()),
 ('Since moving to the Netherlands in 2020 she has had absences.', 'absences', F, ()),
 ('Since starting school in 2020 she has had absences.', 'absences', F, ()),
 ('Absences have occurred since the move in 2020.', 'Absences', F, ()),
 ('Sinds de verhuizing in 2020 heeft zij absences.', 'absences', F, ()),
 ('Depuis le déménagement en 2020 elle présente des absences.', 'absences', F, ()),
 ('She had absences before the MRI in 2020.', 'absences', F, ()),
 ('She was put on valproate after a seizure in March 2021.', 'valproate', M, ()),
 ('Valproate was started after the EEG in March 2021.', 'Valproate', M, ()),
 ('Valproate was started following her admission in March 2021.', 'Valproate', M, ()),
 ('Valproate was started when she was admitted in March 2021.', 'Valproate', M, ()),
 ('Valproate was started before the MRI in March 2021.', 'Valproate', M, ()),
 ('Valproate was started in the weeks after her hospital admission in December 2021.', 'Valproate', M, ()),
 ("Le valproate a été débuté après l'hospitalisation de décembre 2021.", 'valproate', M, ()),
 # H2
 ('Valproate was started one year and three months ago.', 'Valproate', M, ()),
 ('Valproate was started two years and six months ago.', 'Valproate', M, ()),
 ('Valproate was started a year and three months ago.', 'Valproate', M, ()),
 ('Valproate was started two years three months ago.', 'Valproate', M, ()),
 ('Valproate was started two months and one week ago.', 'Valproate', M, ()),
 ('Valproate was started three weeks and two days ago.', 'Valproate', M, ()),
 ('The seizures began three weeks and two days ago.', 'seizures', F, ()),
 ('The seizures began two or three weeks ago.', 'seizures', F, ()),
 ('The seizures began two-three weeks ago.', 'seizures', F, ()),
 ('The seizures began two, three weeks ago.', 'seizures', F, ()),
 ('The seizures began between two and three weeks ago.', 'seizures', F, ()),
 ('The seizures began about two or three weeks ago.', 'seizures', F, ()),
 ('The seizures began six to eight weeks ago.', 'seizures', F, ()),
 ('The seizures began one or two months ago.', 'seizures', F, ()),
 ('The seizures began three or four months ago.', 'seizures', F, ()),
 ('The seizures began two to three years ago.', 'seizures', F, ()),
 ('The seizures began two or three days ago.', 'seizures', F, ()),
 ('De aanvallen begonnen twee of drie weken geleden.', 'aanvallen', F, ()),
 ('De aanvallen begonnen een of twee maanden geleden.', 'aanvallen', F, ()),
 ('The seizures began three weeks ago or more.', 'seizures', F, ()),
 ('Les crises ont débuté il y a trois semaines ou plus.', 'crises', F, ()),
 ('The seizures began three weeks ago, maybe four.', 'seizures', F, ()),
 ('Seizures began at 4 months or before.', 'Seizures', F, ()),
 # H3
 ('She was started on valproate and, in 2021, on clobazam.', 'valproate', M, (('clobazam', M),)),
 ('Valproate was started, followed by clobazam in 2021.', 'Valproate', M, (('clobazam', M),)),
 ('Valproate was started and in 2021 levetiracetam too.', 'Valproate', M, (('levetiracetam', M),)),
 ('Valproaat werd gestart en in 2021 ook levetiracetam.', 'Valproaat', M, (('levetiracetam', M),)),
 ('Le valproate a été débuté et, en 2021, le lévétiracétam.', 'valproate', M, (('lévétiracétam', M),)),
 ('She was diagnosed with epilepsy and, in 2020, with Dravet syndrome.', 'epilepsy', D, (('Dravet syndrome', D),)),
 ('She was diagnosed with epilepsy, Dravet syndrome being confirmed in 2020.', 'epilepsy', D, (('Dravet syndrome', D),)),
 # H4
 ('She was diagnosed with epilepsy at another hospital and referred to us in 2020.', 'epilepsy', D, ()),
 ('She was diagnosed with Dravet syndrome, and we first saw her in 2020.', 'Dravet syndrome', D, ()),
 ('Diagnosed with Dravet syndrome elsewhere, she moved to Utrecht in 2020.', 'Dravet syndrome', D, ()),
 ('Zij werd elders gediagnosticeerd met Dravet syndroom en kwam in 2020 bij ons.', 'Dravet syndroom', D, ()),
 ('In 2022 we reviewed her Dravet syndrome, diagnosed in Belgium.', 'Dravet syndrome', D, ()),
 ('In 2022 she was seen with Dravet syndrome diagnosed in Belgium.', 'Dravet syndrome', D, ()),
 # H6
 ('Parental testing for the SCN1A variant was sent in March 2022.', 'SCN1A variant', G, ()),
 ('Segregation testing of the SCN1A variant was sent in 2022.', 'SCN1A variant', G, ()),
 ('Sanger confirmation of the SCN1A variant was sent in 2021.', 'SCN1A variant', G, ()),
 ('Confirmation of the SCN1A variant in a new sample was sent in 2021.', 'SCN1A variant', G, ()),
 ('The SCN1A variant was sent to the GP in 2023.', 'SCN1A variant', G, ()),
 # H7
 ('She was referred to our clinic in March 2021 because of seizures.', 'seizures', F, ()),
 ('Zij werd in maart 2021 verwezen vanwege absences.', 'absences', F, ()),
 ('Elle a été adressée en mars 2021 pour des absences.', 'absences', F, ()),
 ('She was first seen here in 2020 with absences.', 'absences', F, ()),
 ('When we first saw her in 2020 she had absences.', 'absences', F, ()),
 ('She presented in 2020 with developmental delay.', 'developmental delay', F, ()),
 ('At the first visit in 2020 she had hypotonia.', 'hypotonia', F, ()),
 ('Zij werd in 2020 gezien met een ontwikkelingsachterstand.', 'ontwikkelingsachterstand', F, ()),
 ('Hypotonia was described in the 2021 letter.', 'Hypotonia', F, ()),
 ('Her hypotonia was mentioned in the 2021 report.', 'hypotonia', F, ()),
 ('Her hypotonia was documented in 2021.', 'hypotonia', F, ()),
 ('Her ataxia was recorded at the 2021 visit.', 'ataxia', F, ()),
 ('Her intellectual disability was noted in 2021.', 'intellectual disability', F, ()),
 ('Her intellectual disability was formally assessed in 2021.', 'intellectual disability', F, ()),
 ('Her intellectual disability was confirmed in 2021.', 'intellectual disability', F, ()),
 ('Microcephaly was first measured in 2021.', 'Microcephaly', F, ()),
 ('Her developmental delay was assessed with the Bayley in 2021.', 'developmental delay', F, ()),
 ('In 2022 she was having seizures.', 'seizures', F, ()),
 ('In 2022 she kept having seizures.', 'seizures', F, ()),
 ('In 2022 she had weekly seizures.', 'seizures', F, ()),
 ('In 2022 she had seizures every week.', 'seizures', F, ()),
 ('In 2022 she had seizures most days.', 'seizures', F, ()),
 ('In 2022 she had up to ten seizures a day.', 'seizures', F, ()),
 ('In 2022 she had more seizures.', 'seizures', F, ()),
 ('She had her usual seizures in 2022.', 'seizures', F, ()),
 ('She had typical seizures in 2022.', 'seizures', F, ()),
 ('In 2022 she had seizures as before.', 'seizures', F, ()),
 ('In 2022 her seizures were drug-resistant.', 'seizures', F, ()),
 ('Seizures were daily in 2022.', 'Seizures', F, ()),
 ('In 2021 she had daily seizures.', 'seizures', F, ()),
 ('One more febrile seizure occurred in March 2022.', 'febrile seizure', F, ()),
 ('In 2022 had zij wekelijks aanvallen.', 'aanvallen', F, ()),
 ('En 2022 elle avait des crises hebdomadaires.', 'crises', F, ()),
 ('En 2022 elle faisait des crises.', 'crises', F, ()),
 ('In 2021 she had seizures despite valproate.', 'seizures', F, ()),
 ('Elle a eu des crises en 2021 malgré le valproate.', 'crises', F, ()),
 ('In the past year she has had seizures.', 'seizures', F, ()),
 ('During the past year she had seizures.', 'seizures', F, ()),
 ('Vorig jaar had zij aanvallen.', 'aanvallen', F, ()),
 ('Her autism was diagnosed in 2021.', 'autism', F, ()),
 # H8
 ('Valproate started causing tremor in 2022.', 'Valproate', M, ()),
 ('Valproate started to cause weight gain in 2022.', 'Valproate', M, ()),
 ('Valproaat begon te veroorzaken tremor in 2022.', 'Valproaat', M, ()),
 ('Le valproate a commencé à causer un tremblement en 2022.', 'valproate', M, ()),
 # H9
 ('Her seizures are classified according to ILAE 2017 as focal.', 'seizures', F, ()),
 ('According to the 2017 ILAE classification, her seizures are focal.', 'seizures', F, ()),
 ('Focal seizures (ILAE 2017).', 'seizures', F, ()),
 ('Volgens de ILAE-classificatie van 2017 zijn haar aanvallen focaal.', 'aanvallen', F, ()),
 ('Selon la classification ILAE 2017, ses crises sont focales.', 'crises', F, ()),
 # H10
 ('Clobazam was started during the Christmas holidays of 2022.', 'Clobazam', M, ()),
 ('Clobazam was started around New Year 2023.', 'Clobazam', M, ()),
 ('Le clobazam a été débuté il y a quinze jours.', 'clobazam', M, ()),
 ('Le clobazam a été débuté il y a huit jours.', 'clobazam', M, ()),
 ('Valproate was started again in 2023.', 'Valproate', M, ()),
 ('Valproate was started for the second time in 2023.', 'Valproate', M, ()),
]


class ReviewCp2RegressionTests(unittest.TestCase):
    def test_every_reproducer_of_the_second_review_refuses(self):
        for text, word, kind, others in REVIEW_CP2_CASES:
            got = read(text, word, kind, on='2023-06-15', birth='2015-03-10', previous='2022-12-01', others=list(others))
            self.assertIn('reason', got, text)

    def test_the_controls_still_pin(self):
        for text, word, kind, expected in (
                ('Valproate was started on 12 May 2022.', 'Valproate', M, ('2022-05-12', '2022-05-12')),
                ('Valproaat werd gestart op 12 mei 2022.', 'Valproaat', M, ('2022-05-12', '2022-05-12')),
                ('Le valproate a été débuté le 12 mai 2022.', 'valproate', M, ('2022-05-12', '2022-05-12')),
                ('Ataxia appeared on 12 May 2022.', 'Ataxia', F, ('2022-05-12', '2022-05-12')),
                ('Ataxie ontstond op 12 mei 2022.', 'Ataxie', F, ('2022-05-12', '2022-05-12')),
                ('Dravet syndrome was diagnosed in March 2022.', 'Dravet syndrome', D, ('2022-03-01', '2022-03-31')),
                ('The exome sample was sent in March 2022 for SCN1A.', 'SCN1A', G, ('2022-03-01', '2022-03-31'))):
            got = read(text, word, kind, on='2023-06-15', birth='2015-03-10')
            self.assertEqual((got.get('bound'), span_of(got)), ('pin', expected), text)

    def test_h1_the_event_slot_entries_are_refusals_and_a_plain_since_still_reads(self):
        self.assertEqual(read('Seizures on valproate since 12 May 2021.', 'valproate', M)['bound'], 'upper')
        for text, word in (('Valproate was started after the EEG.', 'Valproate'), ('Valproaat werd gestart na de EEG.', 'Valproaat')):
            self.assertIn('reason', read(text, word, M), text)

    def test_h3_h5_a_same_group_mention_refuses_cued_or_not_and_other_groups_keep_the_plan_example(self):
        text = 'Her mother had febrile seizures at 2 years, and she had febrile seizures too.'
        got = read(text, 'febrile seizures', F, occurrence=1, others=[('febrile seizures', F)])
        self.assertIn('reason', got)
        # R15 supersedes the plan example: a phenotype with any other mention in its clause refuses
        self.assertIn('reason', read('On 12 May 2021 she had a seizure and valproate.', 'a seizure', F, others=[('valproate', M)]))
        # H7: "despite" says the seizures were already going on, so a phenotype with it refuses
        self.assertIn('reason', read('On 12 May 2021 she had a seizure despite valproate.', 'a seizure', F, others=[('valproate', M)]))

    def test_h2_a_number_word_and_a_unit_is_time_like_even_alone(self):
        self.assertIn('reason', read('The seizures began once a year.', 'seizures', F))
        self.assertEqual(read('The seizures began three weeks ago.', 'seizures', F)['rule'], 'weeks_ago')

    def test_r13_a_confirmation_is_an_upper_bound_and_a_diagnosis_made_is_a_pin(self):
        for text, word in (('Dravet syndrome was genetically confirmed in March 2022.', 'Dravet syndrome'),
                           ('Dravet syndroom werd bevestigd in maart 2022.', 'Dravet syndroom'),
                           ('Syndrome de Dravet confirmé en mars 2022.', 'Syndrome de Dravet')):
            got = read(text, word, D)
            self.assertEqual((got['bound'], got['earliest'], got['latest'][:10]), ('upper', mt2.OPEN, '2022-03-31'), text)
        for text, word in (('Dravet syndrome was diagnosed in March 2022.', 'Dravet syndrome'),
                           ('Gediagnosticeerd met Dravet syndroom in maart 2022.', 'Dravet syndroom'),
                           ('Syndrome de Dravet diagnostiqué en mars 2022.', 'Syndrome de Dravet')):
            self.assertEqual(read(text, word, D)['bound'], 'pin', text)

    def test_h8_start_with_a_real_start_still_pins(self):
        self.assertEqual(read('Valproate started on 12 May 2022.', 'Valproate', M)['bound'], 'pin')


# Checkpoint 4: every reproducer of the third review (review-cp3, N1-N6 and S1-S3), the missing nl/fr H5 and H6 cases and cp1's
# "consented", with Dutch and French counterparts. Each must refuse.
PR = 'procedure'
REVIEW_CP3_CASES = [
 # N1 bare seasons
 ('Zij is geboren in 2015. In de zomer kreeg zij haar eerste koortsstuip.', 'koortsstuip', F, ()),
 ('In de winter ontstond ataxie.', 'ataxie', F, ()),
 ('In het voorjaar ontstond ataxie.', 'ataxie', F, ()),
 ('In de zomer werd valproaat gestart.', 'valproaat', M, ()),
 ('During the summer valproate was started.', 'valproate', M, ()),
 ('Over the winter she developed ataxia.', 'ataxia', F, ()),
 ('Valproate was started the winter before.', 'Valproate', M, ()),
 ("Pendant l'été le valproate a été débuté.", 'valproate', M, ()),
 ("Earlier in the summer she developed ataxia.", 'ataxia', F, ()),
 # N2
 ('Valproate was started because her seizures worsened in March 2021.', 'Valproate', M, (('seizures', F),)),
 ('Valproate was started because her seizures became more frequent in March 2021.', 'Valproate', M, (('seizures', F),)),
 ('Valproate was started as her absences became daily in March 2021.', 'Valproate', M, (('absences', F),)),
 ('Valproaat werd gestart omdat de aanvallen in maart 2021 toenamen.', 'Valproaat', M, (('aanvallen', F),)),
 ('Levetiracetam werd toegevoegd omdat de aanvallen in mei 2022 toenamen.', 'Levetiracetam', M, (('aanvallen', F),)),
 ('Le valproate a été débuté car les crises se sont aggravées en mars 2021.', 'valproate', M, (('crises', F),)),
 ('Valproate was started for episodes that began in March 2021.', 'Valproate', M, ()),
 ('Le valproate a été débuté pour des épisodes apparus en mars 2021.', 'valproate', M, ()),
 ('Valproaat werd gestart voor episodes die in maart 2021 begonnen.', 'Valproaat', M, ()),
 # N3
 ('An EEG was requested in March 2023.', 'EEG', PR, ()),
 ('An MRI brain was requested in March 2023.', 'MRI brain', PR, ()),
 ('An MRI was arranged in March 2023.', 'MRI', PR, ()),
 ('We ordered an echocardiogram in March 2023.', 'echocardiogram', PR, ()),
 ('She was referred for an EEG in March 2023.', 'EEG', PR, ()),
 ('She was on the waiting list for an MRI in March 2023.', 'MRI', PR, ()),
 ('Een EEG werd in maart 2023 aangevraagd.', 'EEG', PR, ()),
 ('Une IRM a été demandée en mars 2023.', 'IRM', PR, ()),
 ('Un EEG a été prescrit en mars 2023.', 'EEG', PR, ()),
 ('The EEG was repeated in March 2023.', 'EEG', PR, ()),
 ('The EEG was reviewed in March 2023.', 'EEG', PR, ()),
 ('The MRI was discussed at the March 2023 MDT.', 'MRI', PR, ()),
 ('The MRI report was received in March 2023.', 'MRI', PR, ()),
 ('The EEG report dated 12 April 2021 was normal.', 'EEG', PR, ()),
 ('The MRI was reported on 12 April 2021.', 'MRI', PR, ()),
 ('Het MRI-verslag van 12 april 2021 was normaal.', 'MRI', PR, ()),
 ("Le compte rendu de l'IRM du 12 avril 2021 était normal.", 'IRM', PR, ()),
 ('Valproate was started by the GP in a letter dated 12 April 2021.', 'Valproate', M, ()),
 ('Valproate was started as per the letter of 12 April 2021.', 'Valproate', M, ()),
 ('Valproate was started (see letter of 12 April 2021).', 'Valproate', M, ()),
 ('As described in my letter of 12 April 2021, valproate was started.', 'valproate', M, ()),
 ('Valproaat werd gestart volgens de brief van 12 april 2021.', 'Valproaat', M, ()),
 ('Le valproate a été débuté selon le courrier du 12 avril 2021.', 'valproate', M, ()),
 # N4
 ('Emma, born on 10 March 2015, has hypotonia.', 'hypotonia', F, ()),
 ('Emma (born 10/03/2015) has developmental delay.', 'developmental delay', F, ()),
 ('Emma (DOB 10/03/2015) has developmental delay.', 'developmental delay', F, ()),
 ('Emma, geboren op 10 maart 2015, heeft hypotonie.', 'hypotonie', F, ()),
 ('Emma (geb. 10-03-2015) heeft een ontwikkelingsachterstand.', 'ontwikkelingsachterstand', F, ()),
 ('Emma, née le 10 mars 2015, présente une hypotonie.', 'hypotonie', F, ()),
 ('Emma, born in 2015, was started on valproate.', 'valproate', M, ()),
 ('Date of birth: 10/03/2015\nHypotonia and developmental delay are her main problems.', 'Hypotonia', F, ()),
 ('Emma, geboren in 2015, kreeg valproaat.', 'valproaat', M, ()),
 # N5
 ('She was referred by Dr. Smith in March 2021 because of seizures.', 'seizures', F, ()),
 ('She was referred by Dr. Smith in March 2021 with absences.', 'absences', F, ()),
 ("She was admitted to St. Mary's in March 2021 with seizures.", 'seizures', F, ()),
 ('She was seen by Prof. Jansen in 2020 for developmental delay.', 'developmental delay', F, ()),
 ('Zij werd verwezen door dr. Jansen in maart 2021 vanwege absences.', 'absences', F, ()),
 ('Elle a été adressée par le Dr. Martin en mars 2021 pour des absences.', 'absences', F, ()),
 # N6
 ('Infantile spasms were treated with vigabatrin in March 2022.', 'Infantile spasms', F, (('vigabatrin', M),)),
 ('Infantile spasms were treated with ACTH in March 2022.', 'Infantile spasms', F, ()),
 ('Her seizures were treated with valproate in 2021.', 'seizures', F, (('valproate', M),)),
 ('Her seizures responded to valproate in 2021.', 'seizures', F, (('valproate', M),)),
 ('De infantiele spasmen werden in maart 2022 behandeld met vigabatrine.', 'spasmen', F, (('vigabatrine', M),)),
 ('Haar aanvallen werden in 2021 behandeld met valproaat.', 'aanvallen', F, (('valproaat', M),)),
 ('Les spasmes infantiles ont été traités par vigabatrin en mars 2022.', 'spasmes', F, (('vigabatrin', M),)),
 ('Ses crises ont été traitées par valproate en 2021.', 'crises', F, (('valproate', M),)),
 ('She was hospitalised for her seizures in March 2022.', 'seizures', F, ()),
 ('She was hospitalized with seizures in March 2022.', 'seizures', F, ()),
 ('She was reviewed in March 2022 for her known developmental delay.', 'developmental delay', F, ()),
 ('She was followed up in March 2022 for developmental delay.', 'developmental delay', F, ()),
 ('She attended clinic in March 2022 with developmental delay.', 'developmental delay', F, ()),
 ('She came to clinic in March 2022 because of ataxia.', 'ataxia', F, ()),
 ('Elle a été revue en mars 2022 pour son retard de développement.', 'retard de développement', F, ()),
 ('Elle a été suivie en 2022 pour un retard de développement.', 'retard de développement', F, ()),
 ('Her seizures were investigated in 2021.', 'seizures', F, ()),
 ('She was investigated for ataxia in 2022.', 'ataxia', F, ()),
 ('She had seizures on valproate in 2022.', 'seizures', F, (('valproate', M),)),
 ('Elle a eu des crises sous valproate en 2022.', 'crises', F, (('valproate', M),)),
 ('Zij had aanvallen onder valproaat in 2022.', 'aanvallen', F, (('valproaat', M),)),
 ('Absences were captured on EEG in March 2021.', 'Absences', F, (('EEG', PR),)),
 ('Absences werden in maart 2021 op het EEG vastgelegd.', 'Absences', F, (('EEG', PR),)),
 ('Des absences ont été enregistrées à l\'EEG en mars 2021.', 'absences', F, (('EEG', PR),)),
 # S1-S3
 ('A new sample for SCN1A was sent in 2022.', 'SCN1A', G, ()),
 ('A second sample for SCN1A was sent in 2022.', 'SCN1A', G, ()),
 ('Les crises ont débuté en 2021, voire avant.', 'crises', F, ()),
 ('Valproate was started at the turn of the year 2021.', 'Valproate', M, ()),
 ('Rond de jaarwisseling van 2021 werd valproaat gestart.', 'valproaat', M, ()),
 ('Le valproate a été débuté au tournant de l\'année 2021.', 'valproate', M, ()),
 # nl/fr H5/H6, consented, transferred
 ('Haar moeder had koortsstuipen op de leeftijd van 2 jaar, en zij had ook koortsstuipen.', 'koortsstuipen', F, (('koortsstuipen', F),)),
 ("Sa mère a eu des convulsions fébriles à l'âge de 2 ans, et elle a aussi eu des convulsions fébriles.", 'convulsions fébriles', F, (('convulsions fébriles', F),)),
 ('Oudertesten voor de SCN1A-variant werden in maart 2022 verstuurd.', 'SCN1A-variant', G, ()),
 ('Le prélèvement des parents pour le variant SCN1A a été envoyé en mars 2022.', 'variant SCN1A', G, ()),
 ("L'analyse de ségrégation du variant SCN1A a été envoyée en 2022.", 'variant SCN1A', G, ()),
 ('Her parents consented for SCN1A testing in March 2024.', 'SCN1A', G, ()),
 ('Haar ouders gaven toestemming voor SCN1A-onderzoek in maart 2024.', 'SCN1A', G, ()),
 ('Ses parents ont consenti au test SCN1A en mars 2024.', 'SCN1A', G, ()),
 ('In 2022 she was transferred to us with Dravet syndrome diagnosed in Belgium.', 'Dravet syndrome', D, ()),
]


class ReviewCp3RegressionTests(unittest.TestCase):
    def test_every_reproducer_of_the_third_review_refuses(self):
        for text, word, kind, others in REVIEW_CP3_CASES:
            occurrence = 1 if ('koortsstuipen op' in text or 'convulsions fébriles à' in text) else 0
            got = read(text, word, kind, on='2023-06-15', birth='2015-03-10', previous='2022-12-01', others=list(others),
                       occurrence=occurrence)
            self.assertIn('reason', got, text)

    def test_the_controls_still_read(self):
        for text, word, kind in (('An EEG was performed in March 2023.', 'EEG', PR), ('Her 2021 EEG was normal.', 'EEG', PR),
                                 ('Valproate was started on 12 May 2022.', 'Valproate', M),
                                 ('Seizures began in the winter of 2021.', 'Seizures', F)):
            got = read(text, word, kind, on='2023-06-15', birth='2015-03-10')
            self.assertEqual(got['bound'], 'pin', text)

    def test_n1_only_qualified_seasons_are_read(self):
        for text, word in (('Seizures began last winter.', 'Seizures'), ("Les crises ont débuté l'hiver dernier.", 'crises'),
                           ('De aanvallen begonnen de afgelopen zomer.', 'aanvallen')):
            self.assertNotEqual(read(text, word, PR).get('reason'), 'unparsed_time_token', text)
        for text, word in (('In de zomer ontstond ataxie.', 'ataxie'), ("L'été, elle a présenté des crises.", 'crises'),
                           ('In the summer she developed ataxia.', 'ataxia')):
            self.assertIn('reason', read(text, word, F), text)

    def test_n4_n5_the_birth_date_and_a_cut_clause_never_time_a_mention(self):
        self.assertEqual(read('Valproate was started on 10 March 2016.', 'Valproate', M, birth='2015-03-10')['bound'], 'pin')
        self.assertIn('reason', read('Valproate was started, born 10 March 2015.', 'Valproate', M))
        self.assertIn('reason', read('Date of birth: 10/03/2015\nHypotonia is her main problem.', 'Hypotonia', F))

    def test_t_a_the_lexicon_digests_are_keyed_by_repository_path(self):
        for key in mt2.lexicon_digests():
            self.assertTrue(key.startswith('patterns/data/mention_time2/'), key)
            self.assertTrue((ROOT / key).is_file(), key)


# Ruling R15: a phenotype with any other mention in its clause, or after "for her", refuses; an approximator before an absolute date
# refuses; an academic or school year with one year refuses. Dutch and French counterparts included.
REVIEW_R15_CASES = [
 ('Genetic testing for her developmental delay was sent in 2021.', 'developmental delay', F, (('Genetic testing', G),)),
 ('Genetische testen voor haar ontwikkelingsachterstand werden in 2021 verstuurd.', 'ontwikkelingsachterstand', F, (('Genetische testen', G),)),
 ('Un test génétique pour son retard de développement a été envoyé en 2021.', 'retard de développement', F, (('test génétique', G),)),
 ('An MRI for her ataxia was done in 2021.', 'ataxia', F, (('MRI', PR),)),
 ('Valproate for her seizures was started in March 2021.', 'seizures', F, (('Valproate', M),)),
 ('She was seen for her developmental delay in 2021.', 'developmental delay', F, ()),
 ('Zij werd gezien voor haar ontwikkelingsachterstand in 2021.', 'ontwikkelingsachterstand', F, ()),
 ('Elle a été vue pour son retard de développement en 2021.', 'retard de développement', F, ()),
 ('Valproate was started around 2020.', 'Valproate', M, ()),
 ('Seizures began around 2020.', 'Seizures', F, ()),
 ('Valproate was started around March 2020.', 'Valproate', M, ()),
 ('Valproate was started approximately in 2020.', 'Valproate', M, ()),
 ('Valproate was started circa 2020.', 'Valproate', M, ()),
 ('Valproate was started about 12 March 2020.', 'Valproate', M, ()),
 ('Valproaat werd rond 2020 gestart.', 'Valproaat', M, ()),
 ('Valproaat werd ongeveer in maart 2020 gestart.', 'Valproaat', M, ()),
 ('Valproaat werd omstreeks 2020 gestart.', 'Valproaat', M, ()),
 ('Le valproate a été débuté vers 2020.', 'valproate', M, ()),
 ('Le valproate a été débuté environ en mars 2020.', 'valproate', M, ()),
 ("Le valproate a été débuté aux alentours de 2020.", 'valproate', M, ()),
 ('Valproate was started in the academic year 2020.', 'Valproate', M, ()),
 ('Valproate was started in the school year 2020.', 'Valproate', M, ()),
 ('Valproaat werd gestart in het schooljaar 2020.', 'Valproaat', M, ()),
 ("Le valproate a été débuté pendant l'année scolaire 2020.", 'valproate', M, ()),
]


class R15RegressionTests(unittest.TestCase):
    def test_every_r15_reproducer_refuses(self):
        for text, word, kind, others in REVIEW_R15_CASES:
            got = read(text, word, kind, on='2023-06-15', birth='2015-03-10', previous='2022-12-01', others=list(others))
            self.assertIn('reason', got, text)

    def test_the_written_hull_and_the_relative_approximation_still_read(self):
        for text, word, kind in (('Valproate was started in the academic year 2020-2021.', 'Valproate', M),
                                 ('Valproate was started in 2020.', 'Valproate', M),
                                 ('Seizures began about 3 weeks ago.', 'Seizures', F)):
            self.assertNotIn('reason', read(text, word, kind, on='2023-06-15', birth='2015-03-10'), text)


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
        'phenotype_role_blind': ('Her seizures worsened in May 2021.', 'seizures', 'phenotype', ('2020-01-01', '2020-01-01'), {}),
        'year_back': ('A seizure on 12 May 2021.', 'seizure', 'procedure', ('2021-05-12', '2021-05-12'), {}),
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
        self.assertEqual(mt2.lexicon_digests(), {f'patterns/data/mention_time2/{k}': v for k, v in mt2.LEXICON_DIGESTS.items()})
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
        self.assertIn('reason', read('Une crise le 12 sept. 2020.', 'crise'))   # R11: the abbreviation's full stop ends the clause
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
        self.assertEqual(norm['lexicons'], {f'patterns/data/mention_time2/{k}': v for k, v in mt2.LEXICON_DIGESTS.items()})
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
        # E0d (a logic change; the name is now a point-in-time claim of E0c's branch): the served builder imports the wrapper,
        # inside `build` when `time` is set, so the served store can time mentions under `normalised_v2`. No other module does.
        allowed = {'patterns/synthetic_mentions2.py', 'patterns/test_mention_time2.py', 'tools/e0c_measure.py',
                   'tools/test_e0c_measure.py', 'demos/mockups/store_served.py'}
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
