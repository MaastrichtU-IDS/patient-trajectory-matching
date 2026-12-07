"""A letter mention's time, normalised from the letter's own text: the rule `normalised_v2` (E0c), for how clinic letters
write times in English, Dutch and French.

`normalised_v1` (E0, `mention_time.py`, untouched) reads the generator's wording. This module reads what real letters write,
and its design is a refusal discipline more than a parser: the date forms are the easy part, and the two hazards are
*attribution* (which mention does an expression time?) and *role* (what does the date bound: the reference day, or a stop, a
dose change, a result, a "known" diagnosis?). It is deterministic, truth-free and language-agnostic: the lexicons are the union
of en, nl and fr, never keyed by the record's language (a test checks that no word has two roles). It reads nothing but the
letter's text, the mention's span and kind, the other mentions' spans and kinds, the letter's date, the birth date and the
same source's previous letter.

**Data** (`patterns/data/mention_time2/`, pinned by `LEXICON_DIGESTS`): Unicode CLDR (month names, spelled-out numbers),
the cue lists a blind agent wrote (`blind-r1.json`, interpreted here: placeholders `{N} {M} {X} {T} {MONTH} {YEAR} {SEASON}`
and `{visit}`) and `dev-refusals.json` (refusals learned from development misses; they can only lower what is narrowed).

**Attribution (A1).** An expression times a mention only if the mention's clause yields exactly one range and the mention is
the clause's only *time-taking* mention (one the role table below would give a range; the same concept counts once).

**Role.** The nearest cue governs the mention: a start cue pins a medication, "diagnosed" pins a diagnosis, a sample cue pins a
genetic test; a stop, taper, switch or dose-change cue gives a medication an upper bound (the course began on or before the
change), as do "on X since T", "known" and a result cue; anything uncued, suspected or about a measurement is refused.

**Widening.** Every range is widened to the writer's rounding and truncation (and, for a yearless date, the stated
convention Y1: the latest such day on or before the letter, refused if a different year is named nearby).

**Refused:** durations, vague words, plans, everything relative to another event ("two weeks later", "the next day"), numeric
dates the letter's own other dates make ambiguous, and any clause with a time-like token no expression covers (the half-parse
guard).

A narrowed range is a dict with `earliest`, `latest` (ISO minute times), `rule` (a key of `RULES`), `anchor`, `expression` and
`bound` (`pin`, `upper` or `lower`); an upper bound's earliest is `OPEN` (the caller clamps it to its own floor), a lower
bound's latest is the letter's. A refusal is a dict with only `reason` (one of `REASONS`).
"""
from __future__ import annotations

from collections import namedtuple
from datetime import date, timedelta
import functools
import hashlib
import json
import math
from pathlib import Path
import re

RULE = 'normalised_v2'
MONTH = 30.44  # the fixed reading's month, in days
OPEN = '0001-01-01T00:00'  # the open end of an upper bound: the caller clamps it to its floor (si.micros reads it as 0)
DATA = Path(__file__).resolve().parent / 'data' / 'mention_time2'
CLDR_FILE = 'cldr-49.0.0.json'
R2_FILE = 'blind-r2.json'  # round 2 of the blind lists: refusal categories and unit words only; read when present
LEXICON_FILES = (CLDR_FILE, 'blind-r1.json', R2_FILE, 'dev-refusals.json')
LEXICON_DIGESTS = {
    'cldr-49.0.0.json': '76e85c2e25accd0ba9231b6b7690a1fb5892ade8aac47c39c10d4e1c401f9bfd',
    'blind-r1.json': '6ad4346331815c8e5be5e8803ad030fb75488efbd79fc3b91a7c1b89925a17a3',  # = the blind delivery's sha256
    'blind-r2.json': '145ee9197e358e742510f961a780a7f3696a277980b2e4fc285f71ad9477d9e2',  # = the second blind delivery's sha256
    'dev-refusals.json': '37517e5f3dc66819f61f5a7bb8ace1921282415f10551d2defa5c3eb0985b570',
}

RULES = {
    'date': 'a full date with a month name in any order, or a numeric date (day first unless the letter shows month-first '
            'dates; 2-digit years 20yy): that day',
    'date_yearless': 'a day and month without a year: the latest such day on or before the letter (Y1), refused if the '
                     'clause or the previous clause names another year',
    'month': 'a month, early, mid or late alike, with its year: the whole month',
    'month_yearless': 'a month without a year: the latest such month starting on or before the letter, the whole month (the '
                      'hull with the year before when it is the letter\'s own month); refused if another year is named nearby',
    'year': 'a year, or early or late in it: the whole year; two years: their hull',
    'last_year': 'last year (and the past year): from the 1st of January of the year before (or 370 days before the letter) '
                 'to the letter',
    'this_year': 'this year: from the 1st of January to the letter',
    'season': 'a season with a year, or last or this season: the widened season window (winter 1 Nov to 31 Mar, spring 15 Feb '
              'to 30 Jun, summer 15 May to 30 Sep, autumn 15 Aug to 15 Dec; the hull of both readings where the year is '
              'ambiguous)',
    'days_ago': 'N days ago: the letter minus N+1 to N-1 days',
    'weeks_ago': 'N weeks ago: the letter minus 7N+7 to 7N-4 days (rounding and truncation)',
    'months_ago': 'N months ago: the letter minus N+1 months to minus N months plus 16 days, under both month readings',
    'years_ago': 'N years ago: the letter minus N+1 years to minus N years plus 183 days',
    'last_week': 'last week: the letter minus 13 days to the letter',
    'this_week': 'this week: the letter minus 6 days to the letter',
    'last_month': 'last month: the earlier of the 1st of the previous month and the letter minus 45 days, to the letter',
    'this_month': 'this month: the 1st of the month to the letter',
    'yesterday': 'yesterday (also last night, the day before yesterday): the letter minus 2 days to the letter',
    'today': 'today, this morning: the letter minus 1 day to the letter',
    'since_previous_visit': 'since the last visit: from the start of the same source\'s previous letter to the letter',
           'age_days': 'at N days: day N of life, plus or minus 1 day',
    'age_weeks': 'at N weeks: N-1/2 up to (not including) N+1 weeks of age',
    'age_months': 'at N months: N-1/2 up to (not including) N+1 months of age, under both month readings',
    'age_years_months': 'at N years M months: M-1/2 up to M+1 months after N years of age, under both readings',
    'age_years': 'at N years: N-1/2 up to (not including) N+1 years of age, under both readings',
    'at_birth': 'at birth: birth plus 2 days',
    'neonatal': 'neonatal: birth plus 31 days',
    'before_age': 'before the age of N: no earlier than the floor, no later than N+1 units of age (upper bound)',
    'since_age': 'since the age of N: from N-1/2 units of age to the letter (lower bound)',
    'since_n_units': 'since N units, for the past N units: as N units ago, a state that has lasted since then',
    'since': 'since a date: a state that has lasted since it',
}
REASONS = ('several_expressions', 'several_mentions', 'role_refused', 'no_expression', 'no_previous_letter', 'invalid_date',
           'ambiguous_numeric_date', 'event_relative', 'duration', 'vague', 'unparsed_time_token', 'kind_unsupported',
           # added by the implementer (reported): a plan or a condition; Y0 (every yearless date); a limit word before a time
           # ("before March 2024", "more than 2 years ago"); a number that is not the age at the finding ("at 6 months on
           # valproate", a current age, a decimal age)
           'planned_future', 'yearless', 'limit_word', 'not_an_age', 'not_a_date')

# Planted defects (E0c rule 4, each must be caught on a fixture); None in every real run.
_DEFECT = None
DEFECTS = ('whole_clause', 'role_blind', 'yearless_previous_year', 'month_first', 'event_relative_as_letter',
           'rounding_only', 'season_narrow', 'since_previous_cue', 'naive_years', 'month_off_by_one',
           # checkpoint 2: reported (the phenotype refusals off: v2 as checkpoint 1 read a phenotype) and ruled on letters (every
           # narrowed range shifted back 365 days)
           'phenotype_role_blind', 'year_back')

KINDS = ('phenotype', 'procedure', 'medication', 'diagnosis', 'gene', 'genetic')
CAP = 200  # the largest N the relative and age forms read

Expr = namedtuple('Expr', 'start end rule lo hi anchor kind since text')


LEXICON_DIR = 'patterns/data/mention_time2'


def lexicon_digests():
    """sha256 of each lexicon file, keyed by its repository path (so a provenance check finds the file)."""
    return {f'{LEXICON_DIR}/{f}': hashlib.sha256((DATA / f).read_bytes()).hexdigest() for f in LEXICON_FILES}


# --------------------------------------------------------------------------------------------------------------------
# The lexicon: CLDR, the blind lists, the development refusals.

def _lower(text):
    return ''.join(c.lower() if len(c.lower()) == 1 else c for c in text)


_SLOT = re.compile(r'(\{(?:[A-Z][A-Za-z]*|visit)\})')


def _norm(text):
    """Lower case, same length: a character whose lower case is longer stays; curly apostrophes and no-break spaces become
    plain. A slot such as `{N}` keeps its case."""
    text = text.replace('’', "'").replace('\xa0', ' ')
    return ''.join(t if _SLOT.fullmatch(t) else _lower(t) for t in _SLOT.split(text))


def _load():
    cldr = json.loads((DATA / CLDR_FILE).read_text(encoding='utf-8'))
    blind = json.loads((DATA / 'blind-r1.json').read_text(encoding='utf-8'))
    refusals = json.loads((DATA / 'dev-refusals.json').read_text(encoding='utf-8'))
    return cldr, blind, refusals


_CLDR, _BLIND, _DEV = _load()
_CATS = _BLIND['categories']
LANGS = ('en', 'nl', 'fr')

# months: the CLDR names, wide and abbreviated, without the abbreviation's full stop
MONTH_OF = {}
for _lang in LANGS:
    for _width in ('wide', 'abbreviated'):
        for _i, _forms in enumerate(_CLDR['months'][_lang][_width]):
            for _f in _forms:
                MONTH_OF.setdefault(_norm(_f).rstrip('.'), _i + 1)

# numerals: the CLDR spellout cardinals 1-31 (and the articles that mean one)
NUM_OF = {'a': 1, 'an': 1, 'een': 1, 'un': 1, 'une': 1}
for _lang in LANGS:
    for _n, _forms in _CLDR['spellout'][_lang]['cardinal'].items():
        for _f in _forms:
            NUM_OF.setdefault(_norm(_f), int(_n))
ORDINAL_OF = {}
for _lang in LANGS:
    for _n, _forms in _CLDR['spellout'][_lang]['ordinal'].items():
        for _f in _forms:
            ORDINAL_OF.setdefault(_norm(_f), int(_n))
# a month form that is also a numeral ("sept", French seven) is a month only with its full stop: no word has two roles
for _k in [k for k in MONTH_OF if k in NUM_OF or k in ORDINAL_OF]:
    MONTH_OF[_k + '.'] = MONTH_OF.pop(_k)


def _r2_cats():
    path = DATA / R2_FILE
    return json.loads(path.read_text(encoding='utf-8'))['categories'] if path.exists() else {}


_R2 = _r2_cats()


def _r2_unsure():
    path = DATA / R2_FILE
    return {e['form'].lower() for e in json.loads(path.read_text(encoding='utf-8')).get('unsure', [])} if path.exists() else set()


def _r2_entries(cat):
    """The round-2 blind entries of a category (empty until `blind-r2.json` is delivered)."""
    return [_norm(e).strip() for lang in LANGS for e in _R2.get(cat, {}).get(lang, []) if e.strip()]


def _alt(words):
    return '|'.join(re.escape(w).replace('\\ ', r'\s+') for w in sorted(set(words), key=lambda w: (-len(w), w)))


_MONTH_RE = r'(?:' + _alt(MONTH_OF) + r')'
_NUM_RE = r'(?:\d+|' + _alt(NUM_OF) + r')'
_NUM_TOKEN = re.compile(r'(?<![\w.,;/])' + _NUM_RE + r'(?!\w)')


def _loose(entry):
    """The regex of a round-2 entry: `{N}` is a number, any other slot a few words; used only to refuse or to read a unit."""
    parts = []
    for token in re.split(r'(\{[A-Za-z]+\})', entry):
        if token == '{N}':
            parts.append(_NUM_RE)
        elif token.startswith('{'):
            parts.append(r'\S+(?:\s+\S+){0,3}?')
        elif token.strip():
            parts.append(r'\s+'.join(re.escape(w) for w in token.split()))
    body = ''.join(parts)
    return (r'(?<!\w)' if entry[:1].isalnum() or entry[:1] == '{' else '') + body + \
        (r'(?!\w)' if entry[-1:].isalnum() or entry[-1:] == '}' else '')


def _words(stems, cats=()):
    """A regex over whole words: `stems` are regex fragments (`worsen\\w*`), `cats` round-2 categories added as loose phrases."""
    parts = list(stems) + [_loose(e) for c in cats for e in _r2_entries(c)]
    if not parts:
        return re.compile(r'(?!)')
    return re.compile('|'.join(f'(?<!\\w)(?:{p})(?!\\w)' if not p.startswith('(?<') else p for p in parts))


_DAY_WORDS = _alt(ORDINAL_OF)

_SEASONS = _CATS['season_names']
SEASON_OF = {}
for _season in ('winter', 'spring', 'summer', 'autumn'):
    for _lang in LANGS:
        for _w in _SEASONS[_season][_lang]:
            SEASON_OF.setdefault(_norm(_w), _season)
_SEASON_RE = r'(?:' + _alt(SEASON_OF) + r')'
_VISIT_RE = r'(?:' + _alt(w for lang in LANGS for w in _CATS['visit_nouns'][lang]) + r')'

# forms the blind agent itself marked ambiguous or unsure are never read as expressions
EXCLUDED = {_norm(a['form']) for a in _BLIND['ambiguous']} | {_norm(a['form']) for a in _BLIND['unsure']}
SINCE_WORDS = ('since', 'sinds', 'sedert', 'depuis', 'dès', 'vanaf', 'from')
# words that approximate a number and do not change its range ("at around 8 months"); those of the blind `date_glue` list
_APPROX = {'around', 'about', 'approximately', 'approx', 'approx.', 'circa', 'roughly', 'rond', 'rondom', 'omstreeks', 'ongeveer',
           'plusminus', "zo'n", 'vers', 'environ', 'approximativement', 'ca', 'ca.', 'env.'}
_APPROX &= {_norm(w) for lang in LANGS for w in _CATS['date_glue'][lang]}
_APPROX_RE = r'(?:(?:' + _alt(_APPROX) + r')\s+)?'
_PLACE = {'{N}': _APPROX_RE + _NUM_RE, '{M}': _NUM_RE, '{YEAR}': r'\d{4}', '{MONTH}': _MONTH_RE, '{SEASON}': _SEASON_RE,
          '{visit}': _VISIT_RE}


def _entries(cat):
    return [_norm(e) for lang in LANGS for e in _CATS[cat][lang]]


def _phrase(entry, exact=True):
    """The regex of one blind entry, or None if it holds a slot this reader does not fill ({X}, {T})."""
    out = []
    for token in re.split(r'(\{[A-Za-z]+\})', entry):
        if token in _PLACE:
            out.append(_PLACE[token])
        elif token.startswith('{'):
            return None
        else:
            out.append(r'\s+'.join(re.escape(w) for w in token.split(' ')))
    body = ''.join(out)
    first, last = entry[:1], entry[-1:]
    return (r'(?<!\w)' if first.isalnum() or first == '{' else '') + body + (r'(?!\w)' if last.isalnum() or last == '}' else '')


def _combined(entries):
    parts = [p for p in (_phrase(e) for e in sorted(set(entries), key=lambda e: (-len(e), e))) if p]
    return re.compile('|'.join(parts)) if parts else None


# which entries each narrowing category reads: the rest of the list is refused when found (it is time-like)
_AGO_ANCHOR = re.compile(r"\b(?:ago|back|geleden|terug)\b|en arrière|il y a|(?:before|prior to|voor|voorafgaand aan|avant) "
                         r"(?:this|dit|deze|ce|cette|today)\b")
_AGO_DROP = re.compile(r"\{N\}\s?[a-z]\b|\{N\}[/,-]|/\d|aine\b|-tal\b|half|anderhalf|fortnight|decade|decenni|décenn|"
                       r"semestre|quinz|huit|veertien|cela fait|ça fait|voilà|since|sinds|and a half|et demi|en een half|"
                       r"\ba (?:year|month|week|day) and\b")
_REL_DROP = re.compile(r"\b(?:before|ervoor|voordien|daarvoor|tevoren|previous|d'avant|précédent\w*|précédente?)\b")
_TODAY_KEEP = re.compile(r"today|this (?:morning|afternoon|evening)|vandaag|vanochtend|vanmorgen|vanmiddag|vanavond|"
                         r"aujourd'hui|ce matin|cet après-midi|ce soir")
RELATIVE = ('days_ago', 'weeks_ago', 'months_ago', 'years_ago', 'last_week', 'this_week', 'last_month', 'this_month',
            'last_year', 'this_year', 'yesterday', 'today')
AGES = ('age_days', 'age_months', 'age_years', 'age_years_months', 'age_generic', 'at_birth', 'neonatal', 'before_age',
        'since_age', 'since_n_units')
CALENDAR = ('season_of_year', 'season_last', 'season_this', 'part_early', 'part_mid', 'part_late', 'since_previous_visit')
NARROWING = RELATIVE + AGES + CALENDAR


_SEASON_QUALIFIER = re.compile(r"last|past|previous|afgelopen|vorig|voorbije|verleden|dernier|passé|précédent|\bcet\b|\bce\b|\bcette\b|this|"
                               r"\byear\b|\bjaar\b|\bannée\b")


def _keep(cat, e):
    if e in EXCLUDED:
        return False
    if '{X}' in e or '{T}' in e:
        return False
    if ' ' not in e and '{' not in e and len(e) < 3:
        return False
    if cat in ('days_ago', 'weeks_ago', 'months_ago', 'years_ago'):
        return bool(_AGO_ANCHOR.search(e)) and not _AGO_DROP.search(e)
    if cat in RELATIVE:
        if cat == 'today':
            return bool(_TODAY_KEEP.search(e))
        if e == 'hier':
            return False  # Dutch "hier" is "here"
        return not _REL_DROP.search(e)
    if cat in ('age_generic',):
        return e != 'à {N}'
    if cat == 'season_last' and not _SEASON_QUALIFIER.search(e):
        return False  # "in the summer", "during the winter", "the winter before": no year, no anchor (Y0, review N1)
    return True


_NARROW_RE, _REFUSE_UNPARSED = {}, []
for _cat in NARROWING:
    _all = _entries(_cat)
    _NARROW_RE[_cat] = _combined([e for e in _all if _keep(_cat, e)])
    _REFUSE_UNPARSED += [e for e in _all if not _keep(_cat, e) and (' ' in e or '{' in e) and '{X}' not in e
                         and '{T}' not in e and e not in ('hier',) and not (_cat == 'today' and not _TODAY_KEEP.search(e))]
# the ambiguous multi-word forms of any category that no narrowing category kept
for _a in _BLIND['ambiguous'] + _BLIND['unsure']:
    _f = _norm(_a['form'])
    if (' ' in _f or '{' in _f) and '{X}' not in _f and '{T}' not in _f and not _f.startswith('{'):
        _REFUSE_UNPARSED.append(_f)
_UNPARSED_RE = _combined([e for e in _REFUSE_UNPARSED if len(e) > 3])

_NEUTRAL_VAGUE = set()  # checkpoint 2 (R6): the words checkpoint 1 took off the refusal list are refusals again
# quantifiers are vague only of a time ("several months ago", "enkele weken"), not of a thing ("several macules at 6 months")
_QUANTIFIERS = {'few', 'several', 'many', 'numerous', 'various', 'some', 'enkele', 'paar', 'meerdere', 'verschillende', 'diverse',
                'veel', 'vele', 'enige', 'sommige', 'quelques', 'plusieurs', 'divers', 'diverses', 'certains', 'certaines',
                'nombreux', 'nombreuses'}
_NEUTRAL_EVENT = {'since', 'sinds', 'depuis'}  # the since words are read by their own rule


# how long an event lasted ("lasting about 20 minutes") dates nothing: only a span of days or more is a duration here
_SHORT = re.compile(r'(?<!\w)(?:mins?|minutes?|minuten|minuut|secs?|seconds?|seconden|secondes?|hours?|uur|uren|heures?|h)(?!\w)')


def _loose_slots(entry):
    """The regex of an entry holding {X} or {T}: the slot is a few words (checkpoint 3, review H1: such entries are refusals, not
    dropped). A since word opening the entry is left to the since rules."""
    out = []
    for token in re.split(r'(\{[A-Za-z]+\})', entry):
        if token in _PLACE and token != '{N}' and token not in ('{M}',):
            out.append(_PLACE[token])
        elif token == '{N}':
            out.append(_APPROX_RE + _NUM_RE)
        elif token.startswith('{'):
            out.append(r'\S+(?:\s+\S+){0,4}?')
        elif token.strip():
            out.append(r'\s+'.join(re.escape(w) for w in token.split()))
    body = ''.join(out)
    return (r'(?<!\w)' if entry[:1].isalnum() or entry[:1] == '{' else '') + body + \
        (r'(?!\w)' if entry[-1:].isalnum() or entry[-1:] == '}' else '')


def _refusal_re(cat, neutral):
    entries = [e for e in _entries(cat) if e not in EXCLUDED and e not in neutral and '{X}' not in e and '{T}' not in e
               and e not in SINCE_WORDS and not (cat == 'duration' and _SHORT.search(e))]
    if cat == 'duration':
        entries = [e for e in entries if not ('{N}' in e and re.search(_DAY_UNIT, e) and not re.search(_LONGER_UNIT, e))]
    plain = _combined(entries)
    slotted = [_loose_slots(e) for e in sorted(set(_entries(cat)), key=lambda e: (-len(e), e))
               if ('{X}' in e or '{T}' in e) and e not in EXCLUDED and e not in neutral and e.split(' ')[0] not in SINCE_WORDS
               and not (cat == 'duration' and _SHORT.search(e))]
    parts = ([plain.pattern] if plain else []) + slotted
    return re.compile('|'.join(parts)) if parts else None


_EVENT_RE = _refusal_re('event_relative', _NEUTRAL_EVENT)
_DAY_UNIT = r'(?<!\w)(?:days?|dagen|dag|jours?)(?!\w)'
_LONGER_UNIT = r'week|month|year|weken|maand|jaar|jaren|semaine|mois|\bans?\b|\{M\}'
# a duration of days that describes an event ("a cluster over two days") widens the date's range by its length (up to 14 days);
# any other duration is refused
_DURATION_DAYS_RE = _combined([e for e in _entries('duration') if '{N}' in e and e not in EXCLUDED and not _SHORT.search(e)
                               and re.search(_DAY_UNIT, e) and not re.search(_LONGER_UNIT, e)])
_DURATION_RE = _refusal_re('duration', set())
_VAGUE_RE = _refusal_re('vague', _NEUTRAL_VAGUE | _QUANTIFIERS)
_VAGUE_QUANTITY = re.compile(r'(?<!\w)(?:' + _alt(_QUANTIFIERS & {_norm(e) for e in _entries('vague')}) + r')(?!\w)\s+(?:\w+\s+){0,2}?'
                             r'(?:days?|weeks?|months?|years?|dagen|weken|maanden|jaar|jaren|jours?|semaines?|mois|ans|années?)(?!\w)')
_PLANNED_RE = _refusal_re('planned_future', set())
# development refusals (`dev-refusals.json`): a `phrase` entry refuses a clause that holds the phrase, a `guard` entry switches a
# named guard on; each names the development letter and the category of the miss it was learned from. They can only lower what
# is narrowed.
_DEV_RE = _combined([_norm(r['phrase']) for r in _DEV if 'phrase' in r]) if any('phrase' in r for r in _DEV) else None
_GUARDS = {r['guard'] for r in _DEV if 'guard' in r}

# event-relative entries read as "N units ago" by the planted defect
_EVENT_AGO = re.compile(r'(' + _NUM_RE + r')\s+(days?|dagen|dag|jours?|weeks?|weken|week|semaines?|months?|maanden|maand|mois|'
                        r'years?|jaar|jaren|ans?|années?)\s+(?:later|after|na|plus tard|après)(?!\w)')

# --------------------------------------------------------------------------------------------------------------------
# Reviewer-derived refusals (checkpoint 2). Each is a refusal only: none narrows anything. The round-2 blind lists
# (`blind-r2.json`, when delivered) are added to the matching ones.

# a limit or comparative right before a time: it bounds the time, it is not the time ("before March 2024", "more than 2 years ago")
_LIMIT_WORDS = ['before', 'after', 'until', 'till', 'by', 'from', 'as of', 'as from', 'prior to', 'up to', 'no later than',
                'no earlier than', 'not before', 'not until', 'at least', 'at most', 'at the latest', 'more than', 'less than',
                'over', 'under', 'above', 'below', 'beyond', 'within', 'upwards of', 'nearly', 'almost', 'just over',
                'just under', 'already', 'voor', 'vóór', 'na', 'tot', 'tot en met', 't/m', 'vanaf', 'per', 'tegen', 'uiterlijk',
                'minstens', 'ten minste', 'minimaal', 'maximaal', 'hooguit', 'meer dan', 'minder dan', 'langer dan',
                'korter dan', 'al', 'bijna', 'ruim', 'binnen', 'boven', 'onder', 'avant', 'après', "jusqu'en", "jusqu'à",
                "jusqu'au", "d'ici", 'à partir de', 'à partir du', 'au moins', 'au plus', 'moins de', "moins d'", 'plus de',
                "plus d'", 'près de', 'presque', 'déjà', 'dès']
_LIMIT_WORDS += _r2_entries('limit_before_time') + _r2_entries('comparative_number')
_LIMIT_BEFORE = re.compile(r'(?:(?<![\w])(?:' + _alt(_LIMIT_WORDS) + r')|[<>≤≥]=?|~)\s*(?:(?:the|de|het|le|la|les|l\'|an?|een|early|mid|'
                           r'late|end|eind|begin|fin|début|of|in|op|en|au|aux|du|des|d\'|approximately|about|around|circa|'
                           r'ongeveer|environ)\s*)*$')

# a word that anchors what follows to another event ("after the infection in March 2023", "since the move in 2020"): the date is then
# that event's, not the mention's (checkpoint 3, review H1). Adjacent limit and since words are the other rules'.
_EVENT_ANCHOR = re.compile(r"(?<![\w])(?:after|following|since|before|prior to|in the wake of|in the aftermath of|as a result of|due to|"
                           r"because of|owing to|upon|when|once|whenever|while|during|at the time of|around the time of|na|nadat|"
                           r"sinds|volgend op|volgende op|naar aanleiding van|in de nasleep van|vóór|voordat|voorafgaand aan|"
                           r"tijdens|toen|wanneer|als gevolg van|door|après|suite à|suite au|à la suite de|à la suite du|depuis|"
                           r"suivant|avant|lors de|lors du|lorsque|quand|pendant|durant|au moment de|dans les suites de|"
                           r"dans les semaines suivant|dans les mois suivant)(?![\w])")
_ANCHOR_GLUE = re.compile(r"\s*(?:(?:the|de|het|le|la|les|about|around|approximately|circa|ca|ongeveer|omstreeks|environ|in|op|en|au|"
                          r"mid|early|late|begin|eind|début|fin|of|du|des|d'|l'|an?|een)\s*)*")


# words that anchor to an event even right before the date ("in the wake of the March 2023 infection", "dans les semaines suivant mars")
_EVENT_ALWAYS = re.compile(r"(?<![\w])(?:in the wake of|in the aftermath of|as a result of|due to|because of|owing to|following|"
                           r"naar aanleiding van|in de nasleep van|volgend op|volgende op|als gevolg van|suite à|suite au|"
                           r"à la suite de|à la suite du|à la suite des|suivant|suivants|dans les suites de|au moment de|lors de|lors du|"
                           r"at the time of|around the time of|because|as|that|which|who|whose|omdat|aangezien|doordat|want|die|dat|waarin|waarbij|"
                           r"car|parce que|puisque|comme|vu que|qui|que|dont|apparu\w*|survenu\w*|ontstane?|ontstaan)(?![\w])")


def _event_anchored(low, start):
    """True when an anchoring word stands before the expression with other words between them, or a causal one stands there at all."""
    if _EVENT_ALWAYS.search(low[:start]):
        return True
    for m in _EVENT_ANCHOR.finditer(low[:start]):
        if not _ANCHOR_GLUE.fullmatch(low[m.end():start]):
            return True
    return False


# a range or an open end around an expression ("two or three weeks ago", "three weeks ago or more", "maybe four"), checkpoint 3 H2
_NUMWORD = r'(?:\d+|' + _alt(NUM_OF) + r')'
_RANGE_BEFORE = re.compile(r'(?<!\w)' + _NUMWORD + r'\s*(?:-|–|—|to|or|and|tot|of|en|ou|à|et|,)\s*$|(?<!\w)(?:between|tussen|entre)\s+$')
_OPEN_AFTER = re.compile(r"\s*[,;(]?\s*(?:voire|sinon\s+avant|ou\s+même\s+avant|of\s+zelfs\s+eerder|or\s+(?:more|earlier|before|so|later|longer|older|less|fewer|thereabouts|even)|of\s+(?:meer|eerder|langer|"
                         r"ouder|minder|zo)|ou\s+(?:plus|avant|moins|davantage)|maybe|perhaps|possibly|misschien|mogelijk|peut-être|"
                         r"éventuellement|and\s+(?:more|earlier)|en\s+meer|et\s+plus)(?!\w)")

# classification and edition names: a year next to one is the edition's, not a date (H9)
_EDITION_CASE = re.compile(r"\b(?:ILAE|ACMG|AMP|DSM(?:-[\w]+)?|ICD(?:-\d+\w*)?|WHO|NICE|HGVS|GRCh\d+|hg\d+|SNOMED|HPO|OMIM|MIM|ORPHA|"
                           r"ASD|CTCAE)\b")
_EDITION_WORD = re.compile(r"(?<!\w)(?:classification|classificatie|criteria|criterion|critères|critère|guideline\w*|richtlijn\w*|"
                           r"recommandations?|definition|definitie|définition|consensus|edition|editie|édition|nomenclature|"
                           r"revision|revisie|révision|version|versie|taxonomy|standard|protocol\w*)(?!\w)")

# idiomatic day counts that are loose ("quinze jours" is about two weeks) and holidays that cross a year (H10)
_IDIOM_DAYS = re.compile(r"(?<!\w)(?:quinze|15|huit|8)\s+jours|(?<!\w)(?:veertien|14|acht|8)\s+dagen|fortnight|quinzaine|"
                         r"(?<!\w)(?:veertien\s+dagen|acht\s+dagen)")
_HOLIDAY = re.compile(r"(?<!\w)(?:christmas|xmas|new\s+year\w*|easter|holiday\w*|kerst\w*|nieuwjaar\w*|oud\s+en\s+nieuw|vakantie\w*|"
                      r"pasen|noël|nouvel\s+an|vacances|pâques|réveillon|festive|turn\s+of\s+the\s+year|jaarwisseling\w*|tournant\s+de\s+l'année)(?!\w)")

# a phenotype is the finding's onset only when the clause says nothing of now, of change or of control (checkpoint-1 hazard 3)
_PHENO_DEIXIS = _words([r'now', r'currently', r'at present', r'nowadays', r'on (?:examination|exam)', r'today', r'nu',
                        r'momenteel', r'vandaag', r'bij onderzoek', r'tegenwoordig', r'actuellement',
                        r"à l'heure actuelle", r"à l'examen", r'ce jour', r"aujourd'hui", r'en ce moment', r'thans'],
                       ('present_deixis',))
_PHENO_CHANGE = _words([r'worsen\w*', r'worse', r'improv\w*', r'increas\w*', r'decreas\w*', r'reduc\w*', r'recur\w*',
                        r'relaps\w*', r'resolv\w*', r'persist\w*', r'ongoing', r'continu\w*', r'ceas\w*', r'stopp?\w*',
                        r'remission', r'controll?\w*', r'free', r'further', r'another', r'again', r'still', r'frequen\w*',
                        r'last (?:seizure|episode|attack|event)', r'most recent', r'already', r'no more', r'no longer',
                        r'verergerd\w*', r'verslecht\w*', r'verbeterd\w*', r'toegenomen', r'toenemen\w*', r'namen toe',
                        r'afgenomen', r'teruggekeerd', r'opgelost', r'aanhoud\w*', r'blijv\w*', r'nog steeds', r'opnieuw',
                        r'laatste (?:aanval|insult|episode)', r'vrij van', r'aanvalsvrij', r'gecontroleerd', r'frequent\w*',
                        r'aggrav\w*', r"s'est aggrav\w*", r'se sont aggrav\w*', r'amélior\w*', r'augment\w*', r'diminu\w*',
                        r'récidiv\w*', r'résolu\w*', r'persist\w*', r'toujours', r'encore', r'de nouveau',
                        r'dernière crise', r'dernier épisode', r'libre de', r'sans crise', r'contrôl\w*', r'fréquen\w*',
                        r'plus de', r'n\'a plus', r'plus jamais', r'déjà'],
                       ('change_or_state',))
# referral, presentation, a first visit, documentation, an ongoing state or a frequency: a date near these is the visit's, the
# document's or a moment in the course, not the onset (checkpoint 3, review H7)
_PHENO_OTHER = _words([r'referr\w*', r'presented', r'presents', r'presenting', r'presentation', r'seen', r'saw', r'visit\w*',
                       r'letter\w*', r'report\w*', r'consult\w*', r'admi(?:tted|ssion)', r'described', r'describ\w*', r'mention\w*',
                       r'document\w*', r'recorded', r'noted', r'assess\w*', r'measured', r'evaluat\w*', r'diagnos\w*', r'confirm\w*',
                       r'was having', r'were having', r'having', r'keeps?', r'kept', r'usual', r'usually', r'typical', r'as before',
                       r'more', r'daily', r'weekly', r'monthly', r'yearly', r'every', r'most days', r'a day(?! ago)', r'per day', r'a week(?! ago)',
                       r'a month(?! ago)', r'drug-resistant', r'refractory', r'despite', r'intractable', r'pharmacoresistant',
                       r'treat\w*', r'respond\w*', r'managed', r'hospitali[sz]\w*', r'reviewed', r'review', r'followed up', r'follow-up',
                       r'attended', r'clinic', r'investigat\w*', r'work-?up', r'captured', r'known', r'behandel\w*', r'controle',
                       r'poli', r'vastgelegd', r'bekende', r'onder', r'trait\w*', r'revu\w*', r'suivi\w*', r'enregistr\w*', r'connu\w*',
                       r'sous', r'hospitalis\w*', r'opgenomen',
                       r'verwezen', r'doorverwezen', r'gezien', r'bezoek\w*', r'brief\w*', r'verslag\w*', r'opname', r'opgenomen',
                       r'beschreven', r'beschrijf\w*', r'vermeld\w*', r'gedocumenteerd', r'genoteerd', r'beoordeeld', r'gemeten',
                       r'vastgesteld', r'gediagnosticeerd', r'bevestigd', r'wekelijks\w*', r'dagelijks\w*', r'maandelijks\w*',
                       r'elke', r'iedere', r'meer', r'gebruikelijk\w*', r'typisch\w*', r'ondanks', r'therapieresistent\w*',
                       r'adressé\w*', r'vu', r'vue', r'vus', r'vues', r'consultation\w*', r'courrier\w*', r'rapport\w*',
                       r'hospitalisé\w*', r'décrit\w*', r'mentionné\w*', r'documenté\w*', r'noté\w*', r'évalué\w*', r'mesuré\w*',
                       r'diagnostiqu\w*', r'confirmé\w*', r'hebdomadaires?', r'quotidien\w*', r'mensuel\w*', r'chaque', r'faisait',
                       r'avait des', r'habituel\w*', r'typique\w*', r'malgré', r'pharmacorésistant\w*', r'réfractaire\w*'])
# a procedure is the day it was performed, not the day it was requested, booked, repeated, reviewed, discussed or reported (N3)
_PROC_OTHER = _words([r'request\w*', r'order\w*', r'arrang\w*', r'book\w*', r'referr\w*', r'plan\w*', r'waiting list', r'repeat\w*',
                      r'review\w*', r'discuss\w*', r'mdt', r'report\w*', r'result\w*', r'letter\w*', r'dated', r'scheduled', r'awaiting',
                      r'aangevraagd', r'aanvraag', r'aanvragen', r'verwezen', r'gepland', r'herhaald', r'besproken', r'verslag\w*',
                      r'uitslag\w*', r'gedateerd', r'brief\w*', r'wachtlijst', r'demandé\w*', r'prescrit\w*', r'programmé\w*',
                      r'adressé\w*', r'répété\w*', r'revu\w*', r'discuté\w*', r'compte rendu', r'rapport\w*', r'résultat\w*',
                      r'daté\w*', r'courrier\w*', r'lettre'])
# the date of a document, not of a drug's start (N3)
_DOC_WORDS = _words([r'letter\w*', r'report\w*', r'dated', r'mdt', r'brief\w*', r'verslag\w*', r'rapport\w*', r'gedateerd', r'courrier\w*',
                     r'compte rendu', r'lettre', r'daté\w*'])
# a birth word before the date: the date of birth, not an onset (N4)
_BIRTH_BEFORE = re.compile(r"(?<![\w])(?:born|birth|dob|d\.o\.b\.?|geboren|geb\.|geboorte\w*|né|née|nés|naissance)(?![\w])[^.;]{0,30}$")
# a clause that starts right after a title abbreviation was cut there by the clause rule (N5)
_TITLE_BEFORE = re.compile(r"(?<![\w])(?:Dr|Prof|Pr|St|Mr|Mrs|Ms|Mme|Mlle|dhr|mevr|mw|drs|ir|dr|prof|pr|st|mr|geb|d\.o\.b)\.\s*$")
# a drug the phenotype is "on", "under" or "sous": the date is within the course (N6)
_ON_DRUG = re.compile(r"(?<![\w])(?:on|under|onder|sous|op)\s+(?:(?:the|de|het|le|la)\s+)?$")
# a drug's course restarted: the date is the second start (H10)
_MED_AGAIN = _words([r'again', r'second time', r're-?start\w*', r're-?introduc\w*', r're-?commenc\w*', r're-?initiat\w*',
                     r'opnieuw', r'tweede keer', r'hervat\w*', r'à nouveau', r'de nouveau', r'deuxième fois', r'repris\w*',
                     r'réintrodui\w*'])
# the date of another verb in a diagnosis clause, or a diagnosis made elsewhere (H4)
_DX_OTHER_VERB = _words([r'referr\w*', r'seen', r'saw', r'moved', r'came', r'transferred', r'reviewed', r'admitted', r'presented',
                         r'visited', r'arrived', r'registered', r'started', r'treated', r'followed', r'kwam', r'gezien',
                         r'verwezen', r'verhuisd', r'doorverwezen', r'opgenomen', r'gestart', r'behandeld', r'adressé\w*', r'vu',
                         r'vue', r'venu\w*', r'suivi\w*', r'consulté\w*', r'arrivé\w*', r'hospitalisé\w*', r'transféré\w*',
                         r'débuté', r'traité\w*', r'revu\w*', r'review\w*'])
_DX_ELSEWHERE = _words([r'elsewhere', r'abroad', r'another (?:hospital|centre|center|clinic|country)', r'other (?:hospital|centre|center)',
                        r'elders', r'buitenland', r'ander(?:e|) (?:ziekenhuis|centrum|kliniek)', r'ailleurs', r'étranger',
                        r'autre (?:hôpital|centre|clinique)'])
# a sample pin for a variant-named mention, or for parental, segregation or confirmation testing, is not the patient's first (H6)
_GEN_FAMILY = _words([r'parent\w*', r'segregat\w*', r'confirm\w*', r'sanger', r'carrier\w*', r'cascade', r'mother', r'father',
                      r'sibling\w*', r'brother', r'sister', r'family', r'relative\w*', r'maternal', r'paternal', r'ouder\w*',
                      r'moeder', r'vader', r'broer', r'zus', r'familie\w*', r'segregatie', r'bevestig\w*', r'drager\w*',
                      r'new', r'second', r'another', r'repeat\w*', r'nieuw\w*', r'tweede', r'nouveau', r'nouvelle', r'deuxième',
                      r'mère', r'père', r'frère', r'sœur', r'famille', r'ségrégation', r'confirmation', r'porteur\w*', r'apparentés?'])
_VARIANT_NAMED = re.compile(r"(?<!\w)(?:variants?|mutations?|mutatie\w*|pathogenic|likely pathogenic|deletion|duplication|"
                            r"c\.\d|p\.\w|variante?s?|mutation\w*|délétion|duplication|vus)(?!\w)|\bc\.|\bp\.|\bchr\d", re.IGNORECASE)
# "started" followed by a to-infinitive or an -ing form is not a start ("started to cause", "started causing", H8)
_START_VERB_AFTER = re.compile(r"\s+(?:(?:to|te|à|de)\s+[a-zà-ÿ]+|d'[a-zà-ÿ]+)|\s+[a-z]+ing(?!\w)|\s+en\s+[a-zà-ÿ]+ant(?!\w)")
_MED_START_WORDS = _words([r'start\w*', r'commenc\w*', r'begun', r'began', r'introduc\w*', r'initiat\w*', r'gestart',
                           r'opgestart', r'begonnen', r'débuté\w*', r'commencé\w*', r'instauré\w*', r'démarré\w*',
                           r'added', r'toegevoegd', r'ajouté\w*', r'mis sous', r'put on', r'placed on'])
_MED_STOP_WORDS = _words([r'stopp?\w*', r'discontinu\w*', r'wean\w*', r'taper\w*', r'ceas\w*', r'withdr\w*', r'switch\w*',
                          r'chang\w*', r'increas\w*', r'decreas\w*', r'reduc\w*', r'titrat\w*', r'adjust\w*', r'replac\w*',
                          r'gestopt', r'gestaakt', r'afgebouwd', r'afbouw\w*', r'verhoogd', r'verlaagd', r'opgehoogd',
                          r'vervangen', r'aangepast', r'arrêt\w*', r'sevr\w*', r'interrompu\w*', r'diminu\w*', r'augment\w*',
                          r'remplac\w*', r'no longer', r'niet meer', r'ne prend plus'])
_MED_NOT_STARTED = _words([r'not (?:been )?(?:started|begun|commenced|done|initiated)', r'discuss\w*', r'consider\w*', r'planned',
                           r'proposed', r'recommend\w*', r'advised', r'suggest\w*', r'declined', r'niet gestart', r'niet gedaan',
                           r'overwogen', r'besproken', r'gepland', r'voorgesteld', r'aanbevolen', r'geweigerd', r'pas commencé',
                           r'pas débuté', r'envisagé\w*', r'discuté\w*', r'prévu\w*', r'proposé\w*', r'refusé\w*',
                           r'recommandé\w*', r'pas fait'], ('med_not_started',))
_DX_MADE_WORDS = _words([r'diagnos\w*', r'confirm\w*', r'establish\w*', r'gediagnosticeerd', r'vastgesteld', r'bevestigd',
                         r'gesteld', r'aangetoond', r'diagnostiqu\w*', r'établi\w*', r'posé', r'retenu', r'found to have',
                         r'identified as'])
_DX_CONFIRM = _words([r'confirm\w*', r'bevestig\w*', r'bevestigd', r'confirmé\w*', r'confirmation'])
_DX_NOUN = _words([], ('diagnosis_noun',))
_NON_AGE = _words([], ('non_age_at_n',))  # "at {N} months on ...", read from the start of an age
_CUR_AGE = _words([], ('current_age_descriptor',))
# "in March 3 seizures": a number after a month name that is not a day or a year (the writer's list of words that open the phrase)
_COUNT_AFTER_MONTH = (re.compile(r"(?<!\w)(?:" + _alt(_r2_entries('count_after_month')) + r")\s*-?\s*" + _MONTH_RE
                                 + r"\s+\d{1,2}(?![\d/.:-])(?!\s*,?\s*\d{4})(?!\s*(?:st|nd|rd|th)\b)")
                      if _r2_entries('count_after_month') else re.compile(r'(?!)'))
_DX_KNOWN_WORDS = _words([r'known', r'bekend\w*', r'connu\w*', r'history', r'voorgeschiedenis', r'antécédent\w*', r'atcd\w*',
                          r'pmh', r'longstanding', r'pre-existing', r'previously', r'eerder', r'reeds', r'préexistant\w*',
                          r'ancien\w*'])
_DX_PROVISIONAL_WORDS = _words([r'suspect\w*', r'possible', r'possibly', r'probable', r'probably', r'likely', r'vermoed\w*',
                                r'verdenking', r'mogelijk\w*', r'waarschijnlijk\w*', r'vraisemblabl\w*', r'suspicion',
                                r'présumé\w*', r'query', r'working diagnosis', r'provisional', r'differential'])
_DX_REVISED = _words([r'revis\w*', r'chang\w*', r'reclassif\w*', r'herzien', r'gewijzigd', r'révis\w*', r'modifié\w*',
                      r'changé\w*', r'replaced', r'vervangen', r'remplacé\w*', r'retracted', r'ruled out', r'excluded',
                      r'uitgesloten', r'exclu\w*'])
_GENETIC_TESTING = _words([r'genetic\s+(?:test\w*|analys\w*)', r'genetisch\w*\s+(?:onderzoek|test\w*)', r'test génétique',
                           r'analyse génétique', r'sequenc\w*', r'exome', r'panel', r'gentest', r'sample\w*', r'dna', r'afname',
                           r'afgenomen', r'prélèvement\w*', r'requested', r'ordered', r'sent'])
_GEN_SAMPLE_WORDS = _words([r'sample\w*', r'sent', r'taken', r'drawn', r'blood', r'bloed', r'dna', r'swab', r'saliva',
                            r'speeksel', r'afgenomen', r'ingestuurd', r'opgestuurd', r'verstuurd', r'bloedafname',
                            r'prélev\w*', r'envoy\w*'])
_GEN_RESULT_WORDS = _words([r'result\w*', r'came back', r'returned', r'revealed', r'showed', r'found', r'identified', r'detected',
                            r'demonstrated', r'uitslag\w*', r'toonde', r'gevonden', r'résultat\w*', r'revenu\w*', r'montré',
                            r'révélé', r'identifié', r'retrouvé', r'reclassif\w*', r'reported', r'rapport', r'report'])
_GEN_NOT_SAMPLE = _words([r'request\w*', r'order\w*', r'referr\w*', r'consent\w*', r'aangevraagd', r'aanvraag', r'verwezen',
                          r'toestemming', r'demandé\w*', r'demande', r'prescri\w*', r'adressé\w*', r'consentement', r'arranged',
                          r'planned', r'perform\w*', r'done', r'carried out', r'uitgevoerd', r'verricht', r'gedaan',
                          r'réalisé\w*', r'effectué\w*'], ('gen_request', 'gen_performed'))

# cues: (prefix regex, suffix regex) around the mention's slot {X}, or a clause-level cue
_DOSE = r''
_SLOT_T = r'[^.;:]{1,60}?'


def _cue_part(text):
    out = []
    for token in re.split(r'(\{[A-Za-z]+\})', text):
        if token == '{T}':
            out.append(_SLOT_T)
        elif token in _PLACE:
            out.append(_PLACE[token])
        elif token.startswith('{'):
            out.append(r'\S+')
        else:
            out.append(r'\s+'.join(re.escape(w) for w in token.split(' ')) if token.strip() else r'\s*')
    return ''.join(out)


# blind cue entries this reader does not take as the cue the list names (reviewer-derived refusals, checkpoint 2): a noun
# "diagnosis of X" is not "diagnosed"; a request, referral or performance is not the day the sample was taken; "prescribed" is
# not the day a drug was started
_VERBAL = re.compile(r"\b(?:was|werd|is|a été|made|gesteld|posé|établi|confirm|establish|retenu|stelden|stellen|hebben|kreeg|given|"
                     r"received|reçu|nous avons|we)\b")
_NOUN_DX = re.compile(r"\b(?:diagnosis|diagnose|diagnostic|dx)\b")
_NOT_SAMPLE = re.compile(r"request|order|referr|consent|aangevraagd|aanvraag|vroegen|vragen|demand|prescri|adress|toestemming|"
                         r"consentement|perform|done|carried out|uitgevoerd|verricht|gedaan|réalis|effectu|arranged|initiated|"
                         r"lancé|programm|ingezet|in gang|geprikt|geprikt|ingezet")
_NOT_START = re.compile(r"prescri|voorgeschreven|trial|proefbehandeling|essai")


def _cue_kept(cat, e):
    if cat == 'dx_made' and _NOUN_DX.search(e) and not _VERBAL.search(e):
        return False
    if cat == 'gen_sample' and _NOT_SAMPLE.search(e):
        return False
    if cat == 'med_start' and _NOT_START.search(e):
        return False
    return True


def _compile_cues(cat):
    """(prefix-only, suffix-only, both, clause-level) matchers of a cue category."""
    prefix, suffix, both, clause_level = [], [], [], []
    for e in sorted(set(_entries(cat)), key=lambda e: (-len(e), e)):
        if e in SINCE_WORDS or not _cue_kept(cat, e):
            continue
        if '{X}' not in e:
            clause_level.append(e)
            continue
        pre, _, post = e.partition('{X}')
        post = post.replace('{X}', '')
        pre, post = pre.lstrip(), post.rstrip()
        if not pre.strip() and not post.strip():
            continue
        if pre.strip() and not post.strip():
            prefix.append(pre.strip())
        elif post.strip() and not pre.strip():
            suffix.append(post.strip())
        else:
            both.append((pre.strip(), post.strip()))
    pre_re = re.compile(r'(?<!\w)(?:' + '|'.join(_cue_part(p) for p in prefix) + r')\s*$') if prefix else None
    suf_re = (re.compile(r'^' + _DOSE + r'\s*(?:' + '|'.join(_cue_part(p) for p in suffix) + r')(?!\w)')
              if suffix else None)
    both_re = [(re.compile(r'(?<!\w)' + _cue_part(a) + r'\s*$'), re.compile(r'^' + _DOSE + r'\s*' + _cue_part(b) + r'(?!\w)'))
               for a, b in both]
    clause_re = (re.compile('|'.join(r'(?<!\w)' + _cue_part(e) + r'(?!\w)' for e in clause_level))
                 if clause_level else None)
    return pre_re, suf_re, both_re, clause_re


CUES = {c: _compile_cues(c) for c in ('med_start', 'med_stop_or_change', 'med_ongoing_since', 'dx_made', 'dx_known',
                                       'dx_provisional', 'gen_sample', 'gen_result')}
CUES_BY_GROUP = {'phenotype': ('med_stop_or_change',), 'procedure': ('med_stop_or_change',),
                 'medication': ('med_start', 'med_stop_or_change', 'med_ongoing_since'),
                 'diagnosis': ('dx_made', 'dx_known', 'dx_provisional'),
                 'gene': ('gen_sample', 'gen_result'), 'genetic': ('gen_sample', 'gen_result')}

# the half-parse guard's time-like tokens
_UNITS = {'min', 'mins', 'minute', 'minutes', 'minuten', 'minuut', 'sec', 'secs', 'seconds', 'second', 'seconden', 'uur', 'uren',
          'hours', 'hour', 'heures', 'heure', 'h'} | {u for lang in LANGS for u in (_norm(x) for x in _CATS['units_measure'][lang])
          if '{' not in u and (len(u) >= 2 or u in ('g', 'l', 'm', 'u', '%')) and u not in ('on', 'om', 'od', 'st', 'sa')}
_UNIT_AFTER = re.compile(r'\s*(?:' + _alt(_UNITS) + r')(?!\w)')
_WEEKDAY_RE = re.compile(r'(?<!\w)(?:' + _alt(w for lang in LANGS for w in (_norm(x) for x in _CATS['weekday_names'][lang])
                                              if len(w.rstrip('.')) >= 5) + r')(?!\w)')  # not "vrij" (free), "zon", "ma"
_TIMEWORD_RE = re.compile(r"(?<!\w)(?:ago|geleden|yesterday|gisteren|vandaag|today|aujourd'hui|hier)(?!\w)")  # "hier": French yesterday, Dutch here
_AUXILIARY = re.compile(r"(?<!\w)(?:a|ont|avait|avaient|ait|aient|ayant|aurait|auraient|eu|avoir|n'a|n'ont)\s+$")
_NUMBER_RE = re.compile(r'(?<![\w.,:/-])\d+(?:[.,:/]\d+)*(?![\w])')

# --------------------------------------------------------------------------------------------------------------------
# Dates and the clause.

_BOUNDARY = re.compile(r'[.;:](?=\s|$)')
_YEAR_RE = re.compile(r'(?<![\w.,:/+-])(?:19|20)\d{2}(?![\w/]|[.,]\d|-\d)')


def day_of(text):
    return date.fromisoformat(text[:10])


def add_months(day, n):
    y, m = divmod(day.month - 1 + n, 12)
    year, month = day.year + y, m + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(day.day, last))


def clause(text, span):
    """(start, end) of the clause holding the span (v1's rule: a full stop, semicolon or colon before white space)."""
    s, e = span
    ends = list(_BOUNDARY.finditer(text))
    lo = max([m.end() for m in ends if m.end() <= s] or [0])
    after = next((m for m in ends if m.start() >= e), None)
    return lo, after.start() if after else len(text)


def _days(lo, hi, rule, anchor, start, end, kind='point', since=False, text=''):
    return Expr(start, end, rule, lo, hi, anchor, kind, since, text)


def _valid_date(y, m, d):
    try:
        return date(y, m, d)
    except ValueError:
        return None


def _month_span(y, m):
    return date(y, m, 1), add_months(date(y, m, 1), 1) - timedelta(days=1)


# --------------------------------------------------------------------------------------------------------------------
# Scanning one clause: every expression with its range, and the refusals.

_DMY = re.compile(r'(?<![\d.\-/])(\d{1,2})([-/.])(\d{1,2})\2(\d{4}|\d{2})(?![\d\-/]|\.\d)')
_ISO = re.compile(r'(?<![\d.\-/])(\d{4})-(\d{2})-(\d{2})(?![\d\-/]|\.\d)')
_DAYTOK = r'(?:\d{1,2}(?:st|nd|rd|th|ste|de|er|ème|è|e)?|' + _DAY_WORDS + r')'
_DAY_MONTH = re.compile(r'(?<![\w/.\-])(?P<d>' + _DAYTOK + r')\.?\s*(?:of\s+|de\s+|d\')?(?P<mon>' + _MONTH_RE +
                        r')\.?(?:,?\s*(?P<y>\d{4})(?!\d))?(?![\w])')
_MONTH_DAY = re.compile(r'(?<![\w])(?P<mon>' + _MONTH_RE + r')\.?\s+(?P<d>\d{1,2})(?:st|nd|rd|th)?(?!\d)(?:,?\s*(?P<y>\d{4})(?!\d))?')
_MONTH_YEAR = re.compile(r'(?<![\w])(?P<mon>' + _MONTH_RE + r')\.?,?\s+(?P<y>\d{4})(?!\d)')
_MONTH_ONLY = re.compile(r'(?<![\w])(?P<mon>' + _MONTH_RE + r')(?![\w])\.?')
_YEAR_RANGE = re.compile(r'(?<![\w.,:/+-])((?:19|20)\d{2})\s*[-–/]\s*((?:19|20)\d{2})(?![\w/])')
_SINCE_BEFORE = re.compile(r'(?<!\w)(?:since|sinds|sedert|depuis|dès)\s+(?:(?:the|de|het|le|la|les|about|around|approximately|'
                           r'circa|ca|ongeveer|omstreeks|environ|in|op|en|au|mid|early|late|begin|eind|début|fin)\s+)*$')
_UNIT_STEMS = (r'days?|dag(?:en)?|jours?|d\b|j\b|weeks?|wks?\b|weken|wkn|semaines?|sem\b|months?|mos?\b|mths?\b|mnds?\b|mnd\.|maanden?|maandse|mois|m\b|'
               r'years?|yrs?\b|y\b|jaar|jaren|jarige|jr\b|ans?\b|années?')
# Round 2's unit words are used to READ a unit, never to narrow otherwise. Dropped (so the number stays uncovered and the half-parse
# guard refuses): the writer's unsure forms, single letters and "mon" (Monday), French "sa" (gestational weeks), UK fractions, and
# any word two units claim ("jr" is Dutch years and French days).
_R2_SEEN, _R2_UNITS = {}, {}
_R2_UNSURE = _r2_unsure()
for _cat, _unit in (('unit_days', 'day'), ('unit_weeks', 'week'), ('unit_months', 'month'), ('unit_years', 'year')):
    for _w in _r2_entries(_cat):
        _k = _w.rstrip('.').lower()
        if re.fullmatch(r"[^\W\d_][\w'-]*\.?", _w):
            _R2_SEEN.setdefault(_k, set()).add(_unit)
            if len(_k) > 1 and _k not in ('mon', 'sa') and _k not in _R2_UNSURE and _w.lower() not in _R2_UNSURE:
                _R2_UNITS[_k] = _unit
_R2_UNITS = {k: u for k, u in _R2_UNITS.items() if len(_R2_SEEN[k]) == 1}
if _R2_UNITS:
    _UNIT_STEMS += r'|(?:' + _alt(sorted(_R2_UNITS)) + r')(?!\w)'
_UNIT_WORD = re.compile(r'(?<![\w.,;/])(?P<n>' + _NUM_RE + r')\s*-?\s*(?P<u>' + _UNIT_STEMS + r')', re.IGNORECASE)
_AGE_UNIT = r'(?:' + _UNIT_STEMS + r')'
_AGE_TAIL = re.compile(r'\s*-?\s*(?P<n>' + _NUM_RE + r')?\s*(?P<u>' + _AGE_UNIT + r')(?:\s*(?:and|en|et)?\s*(?P<m>' + _NUM_RE +
                       r')\s*(?P<u2>months?|maanden?|mois))?(?!\w)')
# an age followed by these is a duration of something else ("at 6 months on valproate", "at 3 months' follow-up")
_AGE_BAD_AFTER = re.compile(r"\s*(?:on|post|after|follow-?up|review|into|of(?!\s+(?:age|life|vie|leven))|op|na|sous|sur|après|"
                            r"tijdens|during|with|met|bij)(?!\w)|\s*'s?\s+(?:follow|review)|[.,;/]\d|½")
# a written age that is the child's age now ("a 6-year-old girl", "fillette de 6 ans", "aged 6") or a decimal one is not an age at
# the finding; one that counts from birth ("3 days after birth") is
_DESCRIPTOR = re.compile(r"(?:\d|(?:" + _alt(NUM_OF) + r")(?!\w)|aged\b|age\b|leeftijd\b|âgé|âgée|enfant|garçon|fille|fillette|"
                         r"patient|patiente|jeune|nourrisson|bébé|nouveau-né)")
_CORRECTED = re.compile(r"corrected|gecorrigeerd|corrig|kalenderleeftijd\w*\s+gecorr")  # an age offset by prematurity: refused
_GESTATIONAL = re.compile(r"gestation|zwangerschap|amenorr|aménorrh|\bsa\b|\bad\b|\bga\b|\bgw\b|\bpma\b|postmenstru|conceptional")
_FRACTIONAL = re.compile(r"\d\s*[.,;/½]\s*\d|½|half|demi|anderhalf|halve")
_APOS_YEAR = re.compile(r"(?<!\w)['’]\d{2}(?!\d)")


def _unit_of(word):
    w = word.lower()
    if w.rstrip('.') in _R2_UNITS:  # a unit the second blind round names
        return _R2_UNITS[w.rstrip('.')]
    if w.startswith(('day', 'dag', 'jour')) or w in ('j', 'd'):
        return 'day'
    if w.startswith(('week', 'weken', 'wk', 'semaine')) or w == 'sem':
        return 'week'
    if w.startswith(('month', 'mo', 'mth', 'mnd', 'maand', 'mois')) or w == 'm':
        return 'month'
    return 'year'


def _pairs(raw):
    """[(n, unit)] of the number-and-unit pairs in a matched phrase; a one-letter unit ("d", "m", "y") counts only after digits."""
    return [(_n(p['n']), _unit_of(p['u'])) for p in _UNIT_WORD.finditer(raw)
            if len(p['u']) > 1 or p['n'].isdigit()]


def _n(token):
    token = token.lower()
    return int(token) if token.isdigit() else NUM_OF.get(token)


def _months_range(letter, n):
    lo = min(add_months(letter, -(n + 1)), letter - timedelta(days=math.ceil((n + 1) * MONTH)))
    hi = max(add_months(letter, -n) + timedelta(days=16), letter - timedelta(days=math.floor(n * MONTH)) + timedelta(days=16))
    return lo, hi


def _years_range(letter, n):
    return add_months(letter, -12 * (n + 1)) - timedelta(days=1), add_months(letter, -12 * n) + timedelta(days=183)


def _ago(unit, n, letter):
    """The range of "N <unit> ago" (rule name, first day, last day), widened to rounding and truncation."""
    if _DEFECT == 'rounding_only':
        if unit == 'day':
            return 'days_ago', letter - timedelta(days=n + 1), letter - timedelta(days=n - 1)
        if unit == 'week':
            return 'weeks_ago', letter - timedelta(days=7 * n + 4), letter - timedelta(days=7 * n - 4)
        if unit == 'month':
            c = add_months(letter, -n)
            return 'months_ago', c - timedelta(days=16), c + timedelta(days=16)
        c = add_months(letter, -12 * n)
        return 'years_ago', c - timedelta(days=16), c + timedelta(days=16)
    if unit == 'day':
        return 'days_ago', letter - timedelta(days=n + 1), letter - timedelta(days=n - 1)
    if unit == 'week':
        return 'weeks_ago', letter - timedelta(days=7 * n + 7), letter - timedelta(days=7 * n - 4)
    if unit == 'month':
        return ('months_ago',) + _months_range(letter, n)
    return ('years_ago',) + _years_range(letter, n)


def _age_span(birth, years, months, days, extra_months=None):
    """(first day, last day) of an age written as `years`, `months` or `days` (one of them, or years with months): N-1/2 up to,
    not including, N+1 of the written unit, under both readings of a month and a year."""
    defect = _DEFECT
    if days is not None:
        return birth + timedelta(days=days - 1), birth + timedelta(days=days + 1)
    if months is not None:
        base_years = years or 0
        m = months + (1 if defect == 'month_off_by_one' else 0)
        total = 12 * base_years + m
        if defect == 'rounding_only':  # widened to rounding (half a unit either side) but not to truncation
            return (birth + timedelta(days=365 * base_years + math.floor((m - 0.5) * MONTH)),
                    birth + timedelta(days=365 * base_years + math.ceil((m + 0.5) * MONTH)))
        cal = add_months(birth, total)
        lo = min(birth + timedelta(days=365 * base_years + math.floor((m - 0.5) * MONTH)), cal - timedelta(days=16))
        hi = max(birth + timedelta(days=365 * base_years + math.ceil((m + 1) * MONTH) - 1),
                 add_months(birth, total + 1) - timedelta(days=1))
        return lo, hi
    n = years
    if defect == 'naive_years':
        return (birth + timedelta(days=365 * n), max(birth + timedelta(days=365 * n + 16),
                                                     add_months(birth, 12 * n) + timedelta(days=16)))
    if defect == 'rounding_only':
        return birth + timedelta(days=math.floor((n - 0.5) * 365)), birth + timedelta(days=math.ceil((n + 0.5) * 365))
    lo = min(birth + timedelta(days=math.floor((n - 0.5) * 365)), add_months(birth, 12 * n - 6))
    hi = max(birth + timedelta(days=365 * n + 364), add_months(birth, 12 * (n + 1)) - timedelta(days=1))
    return lo, hi


def _season_window(season, year):
    if _DEFECT == 'season_narrow':
        return {'winter': (date(year - 1, 12, 1), date(year, 2, 28)), 'spring': (date(year, 3, 1), date(year, 5, 31)),
                'summer': (date(year, 6, 1), date(year, 8, 31)), 'autumn': (date(year, 9, 1), date(year, 11, 30))}[season]
    return {'winter': (date(year - 1, 11, 1), date(year, 3, 31)), 'spring': (date(year, 2, 15), date(year, 6, 30)),
            'summer': (date(year, 5, 15), date(year, 9, 30)), 'autumn': (date(year, 8, 15), date(year, 12, 15))}[season]


def _hull(*ranges):
    return min(r[0] for r in ranges), max(r[1] for r in ranges)


def _recent_window(season, letter):
    """The latest window of `season` that started on or before the letter, as (window, the one before it)."""
    best = None
    for year in range(letter.year - 2, letter.year + 2):
        w = _season_window(season, year)
        if w[0] <= letter and (best is None or w[0] > best[0][0]):
            best = (w, _season_window(season, year - 1))
    return best


@functools.lru_cache(maxsize=2048)
def _numeric_evidence(text):
    """(day-first evidence, month-first evidence) of the letter's own numeric dates: a first field above 12, a second above
    12."""
    day_first = month_first = False
    for m in _DMY.finditer(text):
        a, b = int(m[1]), int(m[3])
        day_first |= a > 12 >= b
        month_first |= b > 12 >= a
    return day_first, month_first


def _year_in(text):
    return {int(m.group()) for m in _YEAR_RE.finditer(text)}


def _span_eq(a, b):
    return a.start == b.start and a.end == b.end


def _fail(reason, start, end):
    return Expr(start, end, 'fail', None, None, reason, 'fail', False, '')


def _age_of(birth, pairs):
    """(first day, last day, rule) of a written age: [(n, unit)], years with months, or one unit."""
    if len(pairs) == 2 and pairs[0][1] == 'year' and pairs[1][1] == 'month':
        lo, hi = _age_span(birth, pairs[0][0], pairs[1][0], None)
        return lo, hi, 'age_years_months'
    if len(pairs) != 1:
        return None
    n, unit = pairs[0]
    if unit == 'week':
        return birth + timedelta(days=7 * n - 4), birth + timedelta(days=7 * n + 6), 'age_weeks'
    lo, hi = _age_span(birth, n if unit == 'year' else None, n if unit == 'month' else None, n if unit == 'day' else None)
    return lo, hi, {'year': 'age_years', 'month': 'age_months', 'day': 'age_days'}[unit]


@functools.lru_cache(maxsize=200_000)
def _scan(text, before, letter, birth, evidence, previous, defect):
    """(expressions, refusal reason or None, uncovered time-like tokens, widening in days) of one clause. `text` is the
    clause, `before` the preceding clause (for the yearless guard), `letter` the letter's (first, last) day, `birth` its
    date, `evidence` the letter's numeric-date evidence (day first, month first), `previous` the previous letter's first day
    or None and `defect` the planted defect in force (part of the cache key). The uncovered tokens are (start, end) spans
    the caller checks against the mentions' own spans."""
    low = _norm(text)
    L = letter[1]
    found = []
    add = found.append

    def real_month(m, group='mon'):
        return True

    def yearless(day, month, whole_month=False):
        """Y0 refuses every yearless date; only the planted defect `yearless_previous_year` places one (in the year before the
        letter's): (date, year) or (None, None)."""
        if _DEFECT == 'yearless_previous_year':
            year = L.year - 1
            return (date(year, month, 1) if whole_month else _valid_date(year, month, day)), year
        return None, None  # Y0: no yearless date is ever placed

    # numeric dates
    for m in _DMY.finditer(low):
        a, b, y = int(m[1]), int(m[3]), m[4]
        if _DEFECT == 'month_first':
            d, mo = b, a
        elif a > 12 >= b or (a == b and a <= 12):
            d, mo = a, b
        elif b > 12 >= a:
            d, mo = b, a
        elif a > 12 and b > 12:
            add(_fail('invalid_date', m.start(), m.end()))
            continue
        elif evidence[1]:
            add(_fail('ambiguous_numeric_date', m.start(), m.end()))
            continue
        else:
            d, mo = a, b
        year = int(y)
        if len(y) == 2:
            year += 2000
            got = _valid_date(year, mo, d)
            if got is not None and got > L:
                add(_fail('invalid_date', m.start(), m.end()))
                continue
        got = _valid_date(year, mo, d)
        if got is None:
            add(_fail('invalid_date', m.start(), m.end()))
            continue
        add(_days(got, got, 'date', 'calendar', m.start(), m.end(), text=m[0]))
    for m in _ISO.finditer(low):
        got = _valid_date(int(m[1]), int(m[2]), int(m[3]))
        add(_days(got, got, 'date', 'calendar', m.start(), m.end(), text=m[0]) if got else
            _fail('invalid_date', m.start(), m.end()))

    # a day and a month, with or without a year
    for pattern in (_DAY_MONTH, _MONTH_DAY):
        for m in pattern.finditer(low):
            if not real_month(m):
                continue
            d = m.group('d')
            day = int(re.match(r'\d+', d).group()) if d[0].isdigit() else ORDINAL_OF.get(d)
            month = MONTH_OF[m.group('mon')]
            if day is None:
                continue
            if m.group('y'):
                got = _valid_date(int(m.group('y')), month, day)
                add(_days(got, got, 'date', 'calendar', m.start(), m.end(), text=m[0]) if got else
                    _fail('invalid_date', m.start(), m.end()))
                continue
            if _DEFECT != 'yearless_previous_year':  # Y0: a date without a year is refused, whatever else the letter says
                add(_fail('yearless', m.start(), m.end()))
                continue
            picked, year = yearless(day, month)
            if picked is None:
                add(_fail('invalid_date', m.start(), m.end()))
            else:
                add(_days(picked, picked, 'date_yearless', 'calendar', m.start(), m.end(), text=m[0]))
    # a month, with a year or alone
    for m in _MONTH_YEAR.finditer(low):
        if real_month(m):
            lo, hi = _month_span(int(m.group('y')), MONTH_OF[m.group('mon')])
            add(_days(lo, hi, 'month', 'calendar', m.start(), m.end(), text=m[0]))
    for m in _MONTH_ONLY.finditer(low):
        if not real_month(m):
            continue
        month = MONTH_OF[m.group('mon')]
        if _DEFECT != 'yearless_previous_year':  # Y0
            add(_fail('yearless', m.start(), m.end()))
            continue
        picked, year = yearless(1, month, whole_month=True)
        if picked is None:
            continue
        lo, hi = _month_span(year, month)
        add(_days(lo, hi, 'month_yearless', 'calendar', m.start(), m.end(), text=m[0]))
    # years
    for m in _YEAR_RANGE.finditer(low):
        a, b = int(m[1]), int(m[2])
        if a < b:
            add(_days(date(a, 1, 1), date(b, 12, 31), 'year', 'calendar', m.start(), m.end(), text=m[0]))
    for m in _YEAR_RE.finditer(low):
        if not _UNIT_AFTER.match(low, m.end()):
            year = int(m.group())
            add(_days(date(year, 1, 1), date(year, 12, 31), 'year', 'calendar', m.start(), m.end(), text=m[0]))

    # the blind lists: relative to the letter
    def matches(cat):
        pattern = _NARROW_RE.get(cat)
        return list(pattern.finditer(low)) if pattern else []

    for unit, cat in (('day', 'days_ago'), ('week', 'weeks_ago'), ('month', 'months_ago'), ('year', 'years_ago')):
        for m in matches(cat):
            n = _n(list(_NUM_TOKEN.finditer(m[0]))[-1].group())
            if n is None or n > CAP:
                add(_fail('invalid_date', m.start(), m.end()))
                continue
            rule, lo, hi = _ago(unit, n, L)
            add(_days(lo, hi, rule, 'letter', m.start(), m.end(), text=m[0]))
    fixed = {'last_week': (L - timedelta(days=13), L), 'this_week': (L - timedelta(days=6), L),
             'last_month': (min(add_months(L.replace(day=1), -1), L - timedelta(days=45)), L),
             'this_month': (L.replace(day=1), L),
             'last_year': (min(date(L.year - 1, 1, 1), L - timedelta(days=370)), L), 'this_year': (date(L.year, 1, 1), L),
             'yesterday': (L - timedelta(days=2), L), 'today': (L - timedelta(days=1), L)}
    for cat, (lo, hi) in fixed.items():
        anchor = 'calendar' if cat in ('this_month', 'this_year', 'last_year') else 'letter'
        for m in matches(cat):
            add(_days(lo, hi, cat, anchor, m.start(), m.end(), text=m[0]))
    for m in matches('since_previous_visit'):
        if previous is None:
            add(_fail('no_previous_letter', m.start(), m.end()))
        else:
            add(_days(previous, L, 'since_previous_visit', 'previous_letter', m.start(), m.end(), since=True, text=m[0]))

    # seasons, and parts of a month or of a year
    for cat in ('season_of_year', 'season_last', 'season_this', 'part_early', 'part_mid', 'part_late'):
        for m in matches(cat):
            words = m[0]
            season = next((SEASON_OF[w] for w in sorted(SEASON_OF, key=len, reverse=True)
                           if re.search(r'(?<!\w)' + re.escape(w) + r'(?!\w)', words)), None)
            year = re.search(r'(?<!\d)(?:19|20)\d{2}(?!\d)', words)
            stop = m.end()
            if not year and cat.startswith('part_'):  # "early August 2020": the year after the part belongs to it
                tail = re.match(r'[ ,]*((?:19|20)\d{2})(?!\d)', low[stop:])
                if tail:
                    year, stop, words = tail, stop + tail.end(), words + tail[0]
                    year = re.search(r'(?:19|20)\d{2}', tail[0])
            mon = re.search(r'(?<!\w)(' + _MONTH_RE + r')(?!\w)', words)
            if season:
                if cat == 'season_of_year' and year:
                    y = int(year.group())
                    lo, hi = _hull(_season_window(season, y), *([_season_window(season, y + 1)] if season == 'winter' else []))
                elif cat == 'season_last':
                    best = _recent_window(season, L)
                    lo, hi = _hull(best[0], *([best[1]] if best[0][1] >= L else []))
                elif cat == 'season_this':
                    lo, hi = _recent_window(season, L)[0]
                else:
                    continue
                add(_days(lo, hi, 'season', 'calendar', m.start(), stop, text=words))
            elif mon:
                month = MONTH_OF[mon.group(1)]
                if year:
                    lo, hi = _month_span(int(year.group()), month)
                else:
                    if _DEFECT != 'yearless_previous_year':  # Y0
                        add(_fail('yearless', m.start(), stop))
                        continue
                    picked, y = yearless(1, month, whole_month=True)
                    if picked is None:
                        continue
                    lo, hi = _month_span(y, month)
                add(_days(lo, hi, 'month' if year else 'month_yearless', 'calendar', m.start(), stop, text=words))
            elif year:
                y = int(year.group())
                add(_days(date(y, 1, 1), date(y, 12, 31), 'year', 'calendar', m.start(), stop, text=words))

    # ages, and since-N-units
    for cat in ('age_days', 'age_months', 'age_years', 'age_years_months', 'age_generic', 'before_age', 'since_age'):
        for m in matches(cat):
            raw, end = m[0], m.end()
            pairs = _pairs(raw)
            if not pairs:
                numbers = list(_NUM_TOKEN.finditer(raw))
                if not numbers:
                    continue
                n = _n(numbers[-1].group())
                tail = _AGE_TAIL.match(low, end)
                if tail and not tail['n']:  # the unit stands after the cue's number ("at 6 wks"); no bare "at 6" is read (R11)
                    pairs, end = [(n, _unit_of(tail['u']))], tail.end()
                    if tail['m']:
                        pairs.append((_n(tail['m']), 'month'))
                else:
                    continue
            if any(n is None or n > CAP for n, _ in pairs):
                add(_fail('invalid_date', m.start(), end))
                continue
            written = low[m.start():end]
            if _DEFECT != 'phenotype_role_blind' and cat not in ('before_age', 'since_age') and (
                    _DESCRIPTOR.match(written)):
                add(_fail('not_an_age', m.start(), end))  # the child's age now ("a 6-year-old girl"), not an age at a finding
                continue
            if (_FRACTIONAL.search(written) or _AGE_BAD_AFTER.match(low, end)
                    or _CORRECTED.search(low[m.start():end + 24]) or _GESTATIONAL.search(low[max(0, m.start() - 24):end + 24])
                    or _NON_AGE.match(low, m.start()) or _CUR_AGE.match(low, m.start()) or len(pairs) > 2
                    or (len(pairs) == 2 and (pairs[0][1], pairs[1][1]) != ('year', 'month'))):
                add(_fail('not_an_age', m.start(), end))
                continue
            lo, hi, rule = _age_of(birth, pairs)
            if cat == 'before_age':
                add(_days(None, hi, 'before_age', 'birth', m.start(), end, 'upper', False, written))
            elif cat == 'since_age':
                add(_days(lo, None, 'since_age', 'birth', m.start(), end, 'lower', True, written))
            else:
                add(_days(lo, hi, rule, 'birth', m.start(), end, text=written))
    for m in matches('at_birth'):
        since = any(re.search(r'(?<!\w)' + w + r'(?!\w)', m[0]) for w in SINCE_WORDS)
        add(_days(birth, birth + timedelta(days=2), 'at_birth', 'birth', m.start(), m.end(), since=since, text=m[0]))
    for m in matches('neonatal'):
        add(_days(birth, birth + timedelta(days=31), 'neonatal', 'birth', m.start(), m.end(), text=m[0]))
    for m in matches('since_n_units'):
        pairs = _pairs(m[0])
        if not pairs or pairs[0][0] is None or pairs[0][0] > CAP:
            continue
        rule, lo, hi = _ago(pairs[0][1], pairs[0][0], L)
        add(_days(lo, hi, 'since_n_units', 'letter', m.start(), m.end(), since=True, text=m[0]))

    # the planted defect that reads an event-relative expression as "N units ago"
    if _DEFECT == 'event_relative_as_letter':
        for m in _EVENT_AGO.finditer(low):
            n = _n(m.group(1))
            if n is not None and n <= CAP:
                rule, lo, hi = _ago(_unit_of(m.group(2)), n, L)
                add(_days(lo, hi, rule, 'letter', m.start(), m.end(), text=m[0]))

    # overlaps: identical spans take the hull (a failure wins), then the longest wins
    spans = {}
    for e in found:
        k = (e.start, e.end)
        o = spans.get(k)
        if o is None:
            spans[k] = e
        elif 'fail' in (o.kind, e.kind):
            spans[k] = o if o.kind == 'fail' else e
        elif (o.kind, o.since) != (e.kind, e.since):
            spans[k] = _fail('unparsed_time_token', e.start, e.end)
        else:
            spans[k] = o._replace(lo=None if None in (o.lo, e.lo) else min(o.lo, e.lo),
                                  hi=None if None in (o.hi, e.hi) else max(o.hi, e.hi))
    chosen = []
    for e in sorted(spans.values(), key=lambda e: (-(e.end - e.start), e.start)):
        if not any(e.start < c.end and c.start < e.end for c in chosen):
            chosen.append(e)
    chosen.sort(key=lambda e: e.start)

    def covered(s, t):
        return any(e.start <= s and t <= e.end for e in chosen)

    expressions = []
    for e in chosen:
        if e.kind == 'fail':
            continue
        if not e.since and e.kind == 'point' and _SINCE_BEFORE.search(low[:e.start]):
            e = e._replace(since=True)
        expressions.append(e)

    reason = next((e.anchor for e in chosen if e.kind == 'fail'), None)

    def refusal(pattern, why):
        if pattern is not None and any(not covered(m.start(), m.end()) for m in pattern.finditer(low)):
            return why
        return None

    for pattern, why in ((_DEV_RE, 'dev_refusal'), (_COUNT_AFTER_MONTH, 'unparsed_time_token'), (_CUR_AGE, 'not_an_age'),
                         (_EVENT_RE, 'event_relative'), (_DURATION_RE, 'duration'),
                         (_VAGUE_RE, 'vague'), (_VAGUE_QUANTITY, 'vague'), (_PLANNED_RE, 'planned_future'),
                         (_UNPARSED_RE, 'unparsed_time_token')):
        reason = reason or refusal(pattern, why)
    if _IDIOM_DAYS.search(low):  # "quinze jours" is a loose fortnight, even as the written "il y a quinze jours"
        reason = reason or 'unparsed_time_token'
    # a duration of days that describes an event widens the range by its length
    widen, extra = 0, []
    for m in (_DURATION_DAYS_RE.finditer(low) if _DURATION_DAYS_RE else ()):
        if covered(m.start(), m.end()):
            continue
        n = _n(list(_NUM_TOKEN.finditer(m[0]))[-1].group())
        extra.append((m.start(), m.end()))
        if n is None or n > 14:
            reason = reason or 'duration'
        else:
            widen = max(widen, n)

    def seen(a, b):
        return covered(a, b) or any(x <= a and b <= y for x, y in extra)

    # the half-parse guard: time-like tokens no expression covers
    tokens = []
    for m in _NUMBER_RE.finditer(low):
        if not seen(m.start(), m.end()) and not _UNIT_AFTER.match(low, m.end()):
            tokens.append((m.start(), m.end()))
    for m in _APOS_YEAR.finditer(low):
        if not seen(m.start(), m.end()):
            tokens.append((m.start(), m.end()))
    for m in _UNIT_WORD.finditer(low):  # "one year", "three months": a number word and a unit is time-like like a digit and a unit
        if (len(m['u']) > 1 or m['n'].isdigit()) and not seen(m.start(), m.end()):
            tokens.append((m.start(), m.end()))
    for pattern in (_IDIOM_DAYS, _HOLIDAY):
        for m in pattern.finditer(low):
            if not seen(m.start(), m.end()):
                tokens.append((m.start(), m.end()))
    for pattern in (_MONTH_WORD, _WEEKDAY_RE, _TIMEWORD_RE, _SEASON_WORD):
        for m in pattern.finditer(low):
            if m.group() == 'été' and _AUXILIARY.search(low[:m.start()]):  # "a été arrêté": been, not summer
                continue
            if not seen(m.start(), m.end()):
                tokens.append((m.start(), m.end()))
    return tuple(expressions), reason, tuple(tokens), widen


# --------------------------------------------------------------------------------------------------------------------
# Roles.

_STARTED = re.compile(r'\s+was started\b', re.IGNORECASE)
_CUE_BEFORE = re.compile(r'\b(?:This confirms|Gestart met)\s+$', re.IGNORECASE)


def _group(kind):
    return 'genetic' if kind in ('gene', 'genetic') else kind


@functools.lru_cache(maxsize=400_000)
def _cues(clause_low, s, e, kind, others):
    """The cue categories that govern the mention at [s, e) of the clause: adjacent cues around the slot, and clause-level
    cues whose nearest same-kind mention it is. `others` is a tuple of (start, end, kind) of the other mentions."""
    before, after = clause_low[:s], clause_low[e:]
    found = set()
    same = [(s, e)] + [(a, b) for a, b, k in others if _group(k) == _group(kind)]
    for cat in CUES_BY_GROUP[kind]:
        pre_re, suf_re, both_re, clause_re = CUES[cat]
        if pre_re and pre_re.search(before):
            found.add(cat)
        if suf_re:
            hit = suf_re.match(after)
            if hit and not (cat == 'med_start' and _START_VERB_AFTER.match(after, hit.end())):
                found.add(cat)
        for pre, suf in both_re:
            hit = suf.match(after)
            if pre.search(before) and hit and not (cat == 'med_start' and _START_VERB_AFTER.match(after, hit.end())):
                found.add(cat)
        if clause_re:
            for m in clause_re.finditer(clause_low):
                ranked = sorted(same, key=lambda x: (max(0, x[0] - m.end(), m.start() - x[1]), x))
                gaps = [max(0, x[0] - m.end(), m.start() - x[1]) for x in ranked]
                if ranked[0] == (s, e) and (len(ranked) == 1 or gaps[0] < gaps[1]):
                    found.add(cat)
    return frozenset(found)


def _role(kind, cues):
    """('pin' | 'state', None) for a mention the cues leave time-taking, or (None, reason)."""
    if _DEFECT == 'role_blind':
        return 'pin', None
    if kind in ('phenotype', 'procedure'):
        return ('pin', None) if not cues else (None, 'role_refused')
    if kind == 'medication':
        start, stop, since = 'med_start' in cues, 'med_stop_or_change' in cues, 'med_ongoing_since' in cues
        if start + stop + since == 1:
            return ('pin', None) if start else ('state', None)
        return None, 'role_refused'
    if kind == 'diagnosis':
        made, known, provisional = 'dx_made' in cues, 'dx_known' in cues, 'dx_provisional' in cues
        if provisional or made + known != 1:
            return None, 'role_refused'
        return ('pin', None) if made else ('state', None)
    sample, result = 'gen_sample' in cues, 'gen_result' in cues
    if sample + result != 1:
        return None, 'role_refused'
    return ('pin', None) if sample else ('state', None)


def _refuses(kind, low, e):
    """True when the clause, not the mention's adjacent cue, makes the mention's role unreadable (checkpoint-2 refusals; none of
    them narrows anything): cue words of two roles anywhere in the clause, a request or a performance for a genetic test, a plan
    for a drug, a revised diagnosis, and, for a phenotype, now, change, control or a lasting state."""
    if _DEFECT == 'role_blind':
        return False
    if kind == 'medication':
        start, stop = bool(_MED_START_WORDS.search(low)), bool(_MED_STOP_WORDS.search(low))
        return bool(start and stop or _MED_NOT_STARTED.search(low) or _MED_AGAIN.search(low) or _DOC_WORDS.search(low))
    if kind == 'diagnosis':
        roles = sum(bool(w.search(low)) for w in (_DX_MADE_WORDS, _DX_KNOWN_WORDS, _DX_PROVISIONAL_WORDS))
        return bool(roles > 1 or _GENETIC_TESTING.search(low) or _DX_REVISED.search(low) or _DX_NOUN.search(low)
                    or _DX_OTHER_VERB.search(low) or _DX_ELSEWHERE.search(low))
    if kind in ('gene', 'genetic'):
        return bool(_GEN_NOT_SAMPLE.search(low) or (_GEN_SAMPLE_WORDS.search(low) and _GEN_RESULT_WORDS.search(low)))
    if kind == 'phenotype' and _DEFECT != 'phenotype_role_blind':
        return bool(_PHENO_DEIXIS.search(low) or _PHENO_CHANGE.search(low) or _PHENO_OTHER.search(low) or e.since
                    or e.kind == 'lower' or e.rule in ('today', 'this_week', 'this_month', 'this_year', 'last_year', 'yesterday',
                                                       'since_previous_visit', 'since_n_units', 'since_age', 'since'))
    if kind == 'procedure':
        return bool(e.since or e.kind == 'lower' or _PROC_OTHER.search(low))
    return False


def _combine(role, kind, e):
    """(first day or None, last day or None, bound) of a role and an expression, or None when they do not fit."""
    if _DEFECT == 'role_blind':
        return (e.lo, e.hi, {'point': 'pin', 'upper': 'upper', 'lower': 'lower'}[e.kind])
    if e.rule == 'since_previous_visit':
        return (e.lo, e.hi, 'pin') if role == 'pin' else None
    if role == 'pin':
        if e.kind == 'upper':
            return None, e.hi, 'upper'
        if e.kind == 'lower':
            return e.lo, None, 'lower'
        if e.since:
            return (e.lo, None, 'lower') if _DEFECT == 'phenotype_role_blind' and kind in ('phenotype', 'procedure') else None
        return e.lo, e.hi, 'pin'
    if e.kind == 'lower':
        return None
    return None, e.hi, 'upper'


def _out(lo, hi, rule, anchor, expression, bound, letter_last):
    if _DEFECT == 'year_back':  # every narrowed range shifted back 365 days
        lo = None if lo is None else lo - timedelta(days=365)
        hi = (letter_last if hi is None else hi) - timedelta(days=365)
    first = OPEN if lo is None else f'{lo.isoformat()}T00:00'
    last = f'{letter_last.isoformat()}T23:59' if hi is None else f'{hi.isoformat()}T23:59'
    return {'earliest': first, 'latest': last, 'rule': rule, 'anchor': anchor, 'expression': expression, 'bound': bound}


def _place_after_preposition(clause_text, own):
    """True when "in/at/te/à <Place>" (a capitalised word that is not a month, a season or a mention) stands in the clause: a
    diagnosis made elsewhere (H4)."""
    for m in re.finditer(r"(?<!\w)(?:in|at|op|bij|te|à|en|au|aux|from|uit|de)\s+([A-ZÉÈÀ][\w\-]+)", clause_text):
        word = _norm(m.group(1))
        if word in MONTH_OF or word in SEASON_OF or any(a <= m.start(1) and m.end(1) <= b for a, b in own):
            continue
        return True
    return False


def _previous_clause(text, lo):
    if lo <= 1:
        return ''
    a, _ = clause(text, [lo - 2, lo - 2])
    return text[a:lo]


def normalise(text, span, letter, birth_date, previous=None, *, kind=None, others=()):
    """The day range of the finding one mention states, or a refusal; see the module docstring. `text` is the letter's text
    and `span` the mention's [start, end) in it; `letter` and `previous` (the same source's previous letter, or None) are
    {'earliest', 'latest'} ISO times; `birth_date` is ISO; `kind` is the mention's concept kind and `others` the other
    mentions of the note as (start, end, kind)."""
    if kind not in KINDS:
        return {'reason': 'kind_unsupported'}
    birth = day_of(birth_date)
    letter_days = (day_of(letter['earliest']), day_of(letter['latest']))
    lo, hi = clause(text, span)
    s, e = span
    if _TITLE_BEFORE.search(text[:lo]):
        return {'reason': 'unparsed_time_token'}  # N5: the clause was cut after "Dr.", so its words before are lost
    prev_day = day_of(previous['earliest']) if previous is not None else None
    expressions, reason, tokens, widen = _scan(text[lo:hi], _previous_clause(text, lo), letter_days, birth,
                                        _numeric_evidence(text), prev_day, _DEFECT)
    # R11 and review H5: every other mention of the clause counts, whatever its words (no merging by text)
    inside = tuple((a - lo, b - lo, k) for a, b, k in others if lo <= a and b <= hi and (a, b) != (s, e))
    if reason is None:
        # a time-like token inside the mention's own words is the mention's, not a time (not other mentions': R11)
        own = (s - lo, e - lo)
        if any(not (own[0] <= x and y <= own[1]) for x, y in tokens):
            reason = 'unparsed_time_token'
    if reason is not None:
        return {'reason': reason}
    if not expressions:
        if _DEFECT == 'since_previous_cue':
            cue = _STARTED.match(text[e:hi]) or _CUE_BEFORE.search(text[lo:s])
            if cue and previous is not None:
                return _out(prev_day, letter_days[1], 'since_previous_visit', 'previous_letter', cue[0].strip(), 'pin',
                            letter_days[1])
        return {'reason': 'no_expression'}
    if len({(x.lo, x.hi, x.kind, x.since) for x in expressions}) > 1:
        return {'reason': 'several_expressions'}
    expr = expressions[0]
    low = _norm(text[lo:hi])
    if expr.rule not in ('before_age', 'since_age') and _LIMIT_BEFORE.search(low[:expr.start]):
        return {'reason': 'limit_word'}
    if _DEFECT != 'event_relative_as_letter' and _event_anchored(low, expr.start):
        return {'reason': 'event_relative'}
    if _RANGE_BEFORE.search(low[:expr.start]) or _OPEN_AFTER.match(low, expr.end):
        return {'reason': 'unparsed_time_token'}
    if expr.anchor == 'calendar' and _BIRTH_BEFORE.search(low[:expr.start]):
        return {'reason': 'not_a_date'}  # N4: the date of birth
    if expr.anchor == 'calendar' and expr.rule in ('year', 'month', 'date') and _APPROX_ABS.search(low[:expr.start]):
        return {'reason': 'vague'}  # R15
    if _SCHOOL_YEAR.search(low[max(0, expr.start - 30):expr.end]):
        return {'reason': 'not_a_date'}  # R15
    if '\n' in text[min(s, lo + expr.start):max(e, lo + expr.end)]:
        return {'reason': 'not_a_date'}  # N4: a header's date, a line apart from the mention
    near = text[lo:hi][max(0, expr.start - 40):expr.end + 40]
    if re.search(r'(?:19|20)\d{2}', expr.text or '') and (_EDITION_CASE.search(near) or _EDITION_WORD.search(_norm(near))):
        return {'reason': 'not_a_date'}
    role, why = _role(kind, _cues(low, s - lo, e - lo, kind, inside))
    if role is None:
        return {'reason': why}
    if _refuses(kind, low, expr):
        return {'reason': 'role_refused'}
    if kind == 'diagnosis' and role == 'pin' and _DX_CONFIRM.search(low):
        role = 'state'  # R13: a confirmation comes at or after the diagnosis, so the date is an upper bound
    if kind == 'phenotype' and any(k == 'medication' and _ON_DRUG.search(low[:a]) for a, b, k in inside):
        return {'reason': 'role_refused'}  # N6: "seizures on valproate in 2022"
    clause_text = text[lo:hi]
    if kind == 'diagnosis' and _place_after_preposition(clause_text, [(s - lo, e - lo)] + [(a, b) for a, b, _ in inside]):
        return {'reason': 'role_refused'}
    if kind in ('gene', 'genetic') and role == 'pin' and (_VARIANT_NAMED.search(text[s:e]) or _GEN_FAMILY.search(low)):
        return {'reason': 'role_refused'}
    got = _combine(role, kind, expr)
    if got is None:
        return {'reason': 'role_refused'}
    if kind == 'phenotype' and _DEFECT != 'whole_clause' and (inside or _PURPOSE_POSS.search(low[:s - lo])):
        return {'reason': 'several_mentions'}  # R15: any other mention, cued or not; or "for her <phenotype>"
    if _DEFECT != 'whole_clause':
        for a, b, k in inside:
            if k not in KINDS:
                continue
            if _group(k) == _group(kind):  # H3: another mention of the same group, cued or not
                return {'reason': 'several_mentions'}
            rest = tuple(x for x in inside if (x[0], x[1]) != (a, b)) + ((s - lo, e - lo, kind),)
            other_role = _role(k, _cues(low, a, b, k, rest))[0]
            # a phenotype or procedure competes even when its own change words refuse it (N2); an uncued drug, diagnosis or gene does not
            competes = k in ('phenotype', 'procedure') or not _refuses(k, low, expr)
            if other_role is not None and competes and _combine(other_role, k, expr) is not None:
                return {'reason': 'several_mentions'}
    first, last, bound = got
    if widen:
        first = None if first is None else first - timedelta(days=widen)
        last = None if last is None else last + timedelta(days=widen)
    return _out(first, last, expr.rule, expr.anchor, text[lo + expr.start:lo + expr.end], bound, letter_days[1])


# R15: an approximator right before an absolute year, month-year or full date ("around 2020"): the range is not the written one
_APPROX_ABS = re.compile(r"(?<![\w])(?:around|about|approximately|approx\.?|circa|c\.|ca\.?|roughly|rond|omstreeks|ongeveer|vers|environ|"
                         r"aux alentours de)\s*(?:(?:in|en|op|de|het|le|au)\s+)?$")
# R15: an academic or school year followed by one year ("academic year 2020") is the start of a span, not a date
_SCHOOL_YEAR = re.compile(r"(?<![\w])(?:academic year|school year|schooljaar|ann[ée]e scolaire)\s*(?:of|van|de|d'|in|:)?\s*\d{4}"
                          r"(?!\s*[-\u2013/]\s*\d)")
# R15: a phenotype introduced by a purpose preposition and a possessive ("for her developmental delay")
_PURPOSE_POSS = re.compile(r"(?<![\w])(?:for|voor|pour)\s+(?:her|his|their|its|zijn|haar|hun|son|sa|ses|leur|leurs|the child's|de)\s+$")


_MONTH_WORD = re.compile(r'(?<!\w)(?:' + _alt(w for w in MONTH_OF if len(w.rstrip('.')) >= 3) + r')(?!\w)')
_SEASON_WORD = re.compile(r'(?<!\w)(?:' + _alt(SEASON_OF) + r')(?!\w)')
