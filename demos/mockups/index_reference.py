"""D46: an independent reference for the trajectory page's index periods, placed without the generator's truth.

The page groups records into events by rule reconcile_v2 (`reconcile` in shared/core.js; the rule's text is there and in
the decision log, D46): since D46 for index periods, since D47 for its whole view (`evidenceFor`). This module implements
the same rule, the page's period resolution and (D47) its view again, in Python, so that the page's windows and its view
can be compared with it patient by patient (D46 rule 3, D47 rule 3):

    python demos/mockups/index_reference.py compare COHORT.json WINDOWS.json    # prints a JSON summary; exit 1 on a mismatch
    python demos/mockups/index_reference.py compare-view COHORT.json VIEW.json  # D47: items, series, letters, unplaced, cases

WINDOWS.json is `d46_windows.cjs windows`'s output: {"rules": {name: window}, "windows": {rule: {free_text: {patient_id:
{"start", "end"} | {"reason"}}}}}, times in whole minutes from birth (the page's engine grid), as the store request
carries them. A placed window must equal the reference's to the minute; an unplaced one must be unplaced here too.

Written separately from core.js, not translated from it line by line; what it shares with the page is the rule's text,
the page's item rules it restates (how an item is kinded, conceptualised and timed: `makeItem`, `timeOf`, `textSpan`)
and its period rules (`usable`, `eventTimes`, `pickOccurrence`, `windowFor`; since D53, under "Coded records only", each item
as its coded records alone make it, `codedOf`). It mirrors core.js step by step, so it
catches a divergence between the two implementations, not a flaw in the rule itself. It reads no `truth_event_id` or
`truth`: `strip` removes them (and, for windows, every data-quality case) before anything else runs. Synthetic data only.

W18 (page time uncertainty; plan §2, rows T1-T16) is the default (`Patient(..., w18=True)`), so `compare` and
`compare-view` follow the W18 page (T5); `w18=False` keeps D46/D47/D60's rule for the tests of that rule. Under W18, written
from the plan's text by an author who had not seen W18's page code:
- readings (§2.2, T1): a bare "N years" is E0's whole year of age; no expression reads D30's range, [min(birth, the
  earliest record's start), the letter's latest time]; "about a week ago" is [letter - 11, letter - 3]; every reading's
  last day runs to 23:59 and is clamped to D30's range, falling back to it when it does not meet it;
- joins (§2.4): a record of rules 1, 2 and 4 joins only when exactly one happening meets it (a refused coded finding or
  gene record is its own item, a refused diary entry no item); letter mentions never join, each is its own item;
- possibly-same pairs and their clusters (§2.4), the order-statistic range of an event (§2.3, §2.5, T7) and windows with
  `startHi`, `endHi` and `sure` (§2.5):

    python demos/mockups/index_reference.py compare-w18 COHORT.json PAGE.json   # R5: items, joins, pairs, clusters, events, windows

PAGE.json (agreed with R5's caller, tools/w18_measure.py): {"rules", "settings", "patients": {pid: {setting: {"items",
"joins", "pairs", "clusters"}}}, "events": {setting: {pid: {"concept|which|n": {lo, hi, sure} | null}}}, "windows": {rule:
{setting: {pid: {start, end, startLo, startHi, endLo, endHi, sure} | {reason}}}}}; keys and shapes as `w18_setting` and
`w18_cohort` write them, times in grid minutes (null for an open end). Exit 0 with no mismatch, 1 with any, 2 on bad input.

Points the plan's text leaves open are marked `AMBIGUITY` where they are decided.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
import json
import math
import re
import sys

DAY = 86400
MONTH = 30.44
UNITS = {'second': 1 / 86400, 'minute': 1 / 1440, 'hour': 1 / 24, 'day': 1, 'week': 7, 'month': MONTH, 'year': 365.25}
PRECISION = {'minute': 0, 'day': 1, 'approximate': 2, 'month': 3}
GRID = 1440
LAST_MINUTE = 1439 / 1440  # a day's 23:59, in days
INF = math.inf
MEASURED = {'measurement', 'diary_summary'}
MEDICATION = {'medication_order', 'dispensing'}
GENETIC = {'test_order', 'genetic_result', 'screening_result'}


def strip(cohort, keep_quality=False):
    """The cohort without the generator's truth: no `truth`, no `truth_event_id` on records, mentions or data-quality
    cases, and no `quality` at all unless `keep_quality` (D47: the page shows the injected cases, per record)."""
    out = json.loads(json.dumps(cohort))
    for p in out['patients']:
        p.pop('truth', None)
        if keep_quality:
            for q in p.get('quality', []):
                q.pop('truth_event_id', None)
        else:
            p.pop('quality', None)
        for r in p['records']:
            r.pop('truth_event_id', None)
            for m in r.get('mentions') or []:
                m.pop('truth_event_id', None)
    return out


def to_days(amount, unit):
    return float(amount or 0) * UNITS.get(unit, 1)


def add_months(d, n):
    """The calendar date n months after `d`, its day of the month clamped to the month's last (as E0 counts months)."""
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    last = (date(year + month // 12, month % 12 + 1, 1) - timedelta(days=1)).day
    return date(year, month, min(d.day, last))


def js_round(x):
    return math.floor(x + 0.5)


def to_grid(d):
    return js_round(d * GRID)


class Cohort:
    def __init__(self, data):
        self.concepts = data['concepts']
        self.codes = {(c['system'], c['code']): cid for cid, k in self.concepts.items() for c in k['codings']}
        self._up = {}

    def up(self, cid):
        """The concept and its ancestors by `parents` (the page's `ancestors`; drug classes are separate)."""
        if cid not in self._up:
            out, stack = set(), [cid]
            while stack:
                c = stack.pop()
                if c not in out:
                    out.add(c)
                    stack.extend(self.concepts.get(c, {}).get('parents', []))
            self._up[cid] = out
        return self._up[cid]

    def is_a(self, cid, target):
        return bool(cid) and target in self.up(cid)

    def compatible(self, a, b):
        return bool(a) and bool(b) and (self.is_a(a, b) or self.is_a(b, a))

    def concept_of(self, coding):
        return self.codes.get((coding['system'], coding['code'])) if coding else None

    def kind_of(self, cid):
        return self.concepts.get(cid, {}).get('kind')

    def most_specific(self, cids):
        best = None
        for c in cids:
            if best is None or len(self.up(c)) > len(self.up(best)):
                best = c
        return best


def uniq(xs):
    out = []
    for x in xs:
        if x not in out:
            out.append(x)
    return out


class Patient:
    def __init__(self, cohort, p, w18=True):
        self.c, self.p, self.w18 = cohort, p, w18
        self.birth = datetime.fromisoformat(p['birth_date'] + 'T00:00')
        self.last_contact = self.day(p['follow_up']['last_contact'])
        # W18 §2.2 (2): D30's floor, min(birth, the earliest record's start) (synthetic_ingest.earliest: every record)
        self.floor = min([0.0] + [self.day(r['occurred']['earliest']) for r in p['records'] if r.get('occurred')])
        self._built = None

    def day(self, iso):
        at = datetime.fromisoformat(iso[:16]) if len(iso) > 10 else datetime.fromisoformat(iso[:10] + 'T00:00')
        delta = at - self.birth
        return (delta.days * DAY + delta.seconds) / DAY

    def span(self, r):
        o = r['occurred']
        return {'e': self.day(o['earliest']), 'l': self.day(o['latest']), 'precision': o['precision']}

    def text_span(self, note, m):
        if self.w18:
            return self.text_span_w18(note, m)
        nd, t = self.day(note['occurred']['earliest']), m.get('time_expression') or ''

        def out(e, l):
            return {'e': e, 'l': l, 'precision': 'approximate'}
        if 'this week' in t:
            return out(nd - 7, nd)
        if 'a week ago' in t:
            return out(nd - 10, nd - 4)
        g = re.search(r'about (\d+) weeks ago', t)
        if g:
            return out(nd - (int(g[1]) + 1) * 7, nd - max(0, int(g[1]) - 1) * 7)
        g = re.search(r'(\d{2})-(\d{2})-(\d{4})', t)
        if g:
            d = self.day(f'{g[3]}-{g[2]}-{g[1]}')
            return {'e': d, 'l': d, 'precision': 'day'}
        g = re.search(r'(\d+) (days?|months?|years?)(?: (\d+) months?)?', t)
        if g:
            n, unit = int(g[1]), g[2][0]
            d = n if unit == 'd' else n * MONTH if unit == 'm' else n * 365.25 + int(g[3] or 0) * MONTH
            spread = 45 if unit == 'y' else 30
            return out(js_round(d - spread), js_round(d + spread))
        return out(nd - 120, nd)

    # W18 §2.2 and T1: the page's readings (limits (i) and (ii)), written from the plan's text.
    def age_year_range(self, n):
        """E0's whole year of age `at N years` (mention_time._age_range, no months): the hull of [365N, 365N + 364] and
        the calendar years N to N + 1 less a day, from birth; (first day, last day) in days from birth."""
        b = self.birth.date()
        lo = min(b + timedelta(days=365 * n), add_months(b, 12 * n))
        hi = max(b + timedelta(days=365 * n + 364), add_months(b, 12 * (n + 1)) - timedelta(days=1))
        return (lo - b).days, (hi - b).days

    def d30(self, note):
        """D30's range for a mention of `note`: [min(birth, the earliest record's start), the letter's latest time]."""
        return self.floor, self.day(note['occurred']['latest'])

    def text_span_w18(self, note, m):
        nd, t = self.day(note['occurred']['earliest']), m.get('time_expression') or ''
        lo30, hi30 = self.d30(note)
        precision = 'approximate'

        def whole(l):  # T1: a mention's last day runs to 23:59
            return math.floor(l) + LAST_MINUTE
        # T1, T17 (1): a reading covers whole days at both ends, its first day from 00:00 (floored) and its last to 23:59.
        # AMBIGUITY: the days are widened before the clamp, so a clamped reading stays inside D30's range (R1 (c)) and the
        # fallback is exactly D30's range (R1 (d)), even when D30's floor is an earlier record's minute time.
        rng = None
        g = None
        if 'this week' in t:
            rng = (nd - 7, whole(nd))
        elif 'a week ago' in t:
            rng = (nd - 11, whole(nd - 3))  # E0's [letter - 11, letter - 3] (§2.2)
        elif (g := re.search(r'about (\d+) weeks ago', t)):
            rng = (nd - (int(g[1]) + 1) * 7, whole(nd - max(0, int(g[1]) - 1) * 7))
        elif (g := re.search(r'(\d{2})-(\d{2})-(\d{4})', t)):
            d = self.day(f'{g[3]}-{g[2]}-{g[1]}')
            rng, precision = (d, whole(d)), 'day'
        elif (g := re.search(r'(\d+) (days?|months?|years?)(?: (\d+) months?)?', t)):
            n, unit = int(g[1]), g[2][0]
            if unit == 'y' and g[3] is None:
                a, b = self.age_year_range(n)  # §2.2 (1): bare "N years", the whole year of age
                rng = (a, whole(b))
            else:
                d = n if unit == 'd' else n * MONTH if unit == 'm' else n * 365.25 + int(g[3] or 0) * MONTH
                spread = 45 if unit == 'y' else 30  # every other form keeps its old reading ("N years M months": ± 45)
                rng = (js_round(d - spread), whole(js_round(d + spread)))
        # AMBIGUITY: §2.2 (2) "no expression" is read as every case no form matches (an empty expression, or wording the
        # page does not read), as the old page's fall-through to its 120 days was.
        if rng is None:
            return {'e': lo30, 'l': hi30, 'precision': 'approximate'}
        # §2.2 (3): clamped to D30's range as the store clamps it; a reading that does not meet it falls back to it
        e, l = max(lo30, math.floor(rng[0])), min(hi30, rng[1])
        if e > l:
            return {'e': lo30, 'l': hi30, 'precision': 'approximate'}
        return {'e': e, 'l': l, 'precision': precision}

    # Rule reconcile_v2 (v1 from D46; v2 from D60: step 3's v1 pass, then every stop re-paired as the store pairs it).
    def happenings(self):
        """The happenings of rule reconcile_v2 (D46/D47/D60) or, with `w18`, of W18's §2.4. Under W18 this also fills
        `self.joins` (per record of rules 1, 2 and 4: the happenings that met it and what became of it) and
        `self.refused_pairs` (a refused record's happening with each happening that met it)."""
        c, day, w18 = self.c, self.day, self.w18
        self.joins, self.refused_pairs = [], []
        rng = lambda r: (day(r['occurred']['earliest']), day(r['occurred']['latest']))  # noqa: E731
        meets = lambda a, b: a[0] <= b[1] and a[1] >= b[0]  # noqa: E731
        mid = lambda a: (a[0] + a[1]) / 2  # noqa: E731

        def nearest(cands, x):
            best = None
            for h in cands:  # strictly nearer replaces, so a tie keeps the happening made first
                if best is None or abs(mid(h['range']) - mid(x)) < abs(mid(best['range']) - mid(x)):
                    best = h
            return best

        def grow(h, x):
            h['range'] = (min(h['range'][0], x[0]), max(h['range'][1], x[1]))

        alone, findings, diary, genetic, notes, meds = [], [], [], [], [], {}
        for r in self.p['records']:
            k = r['kind']
            if k == 'note':
                notes.append(r)
            elif k in MEASURED:
                continue
            elif not r.get('occurred'):
                alone.append({'recs': [r], 'ms': [], 'concept': None})
            elif k in MEDICATION and c.concept_of(r.get('coding')):
                meds.setdefault(c.concept_of(r['coding']), []).append(r)
            elif k in GENETIC:
                genetic.append(r)
            elif k not in MEDICATION and c.concept_of(r.get('coding')):
                findings.append(r)
            elif r['source'] == 'diary' and k == 'diary_entry':
                diary.append(r)
            else:
                alone.append({'recs': [r], 'ms': [], 'concept': None})
        # 1. coded findings, diagnoses, procedures
        coded = []
        findings.sort(key=lambda r: (PRECISION[r['occurred']['precision']], day(r['occurred']['earliest']), r['record_id']))
        for r in findings:
            cid, x = c.concept_of(r['coding']), rng(r)
            met = [k for k in coded if c.compatible(k['concept'], cid) and meets(k['head'], x)]
            if w18:
                # §2.4: joins only when exactly one happening meets it; with two or more it stays its own item, marked
                # possibly the same as each of them.
                # AMBIGUITY: a refused record "stays its own item" as a record that meets none does, so it starts a
                # happening (its own head) that later records of rule 1 (and diary entries) can meet and join.
                own = {'recs': [r], 'ms': [], 'concept': cid, 'head': x, 'range': x}
                self.joins.append({'rule': 1, 'record': r, 'met': list(met), 'joined': met[0] if len(met) == 1 else None,
                                   'own': None if len(met) == 1 else own})
                if len(met) == 1:
                    met[0]['recs'].append(r)
                    grow(met[0], x)
                else:
                    coded.append(own)
                    self.refused_pairs.extend((own, k) for k in met)
                continue
            h = nearest(met, x)
            if h:
                h['recs'].append(r)
                grow(h, x)
            else:
                coded.append({'recs': [r], 'ms': [], 'concept': cid, 'head': x, 'range': x})
        # 2. uncoded seizure-diary entries, in order of earliest time and record id
        diary.sort(key=lambda r: (day(r['occurred']['earliest']), r['record_id']))
        for r in diary:
            x = rng(r)
            met = [k for k in coded if c.is_a(k['concept'], 'seizure') and meets(k['head'], x)]
            if w18:
                # §2.4, V14: joins only when exactly one seizure happening meets it; otherwise it stands alone (no item)
                self.joins.append({'rule': 2, 'record': r, 'met': list(met), 'joined': met[0] if len(met) == 1 else None,
                                   'own': None})
                h = met[0] if len(met) == 1 else None
            else:
                h = nearest(met, x)
            if h:
                h['recs'].append(r)
                grow(h, x)
            else:
                alone.append({'recs': [r], 'ms': [], 'concept': None})
        # 3. medication courses
        courses = []

        def rank(r):
            return 1 if r['kind'] == 'dispensing' else 0 if r.get('status') == 'active' else 2

        def supply(r):
            return (r.get('attributes') or {}).get('supply_days') or 30
        for cid, recs in meds.items():
            recs.sort(key=lambda r: (day(r['occurred']['earliest']), rank(r), r['record_id']))
            open_ = None
            for r in recs:
                at = day(r['occurred']['earliest'])
                reach = INF if open_ is None or open_['last'] is None else day(open_['last']['occurred']['earliest']) + supply(open_['last']) + 45
                if r['kind'] == 'dispensing':
                    if open_ is not None and at <= reach:
                        open_['recs'].append(r)
                        open_['last'] = r
                    else:
                        open_ = {'recs': [r], 'ms': [], 'concept': cid, 'ordered': False, 'last': r}
                        courses.append(open_)
                elif r.get('status') == 'active':
                    if open_ is not None and not open_['ordered'] and at <= reach:
                        open_['recs'].append(r)
                        open_['ordered'] = True
                    else:
                        open_ = {'recs': [r], 'ms': [], 'concept': cid, 'ordered': True, 'last': None}
                        courses.append(open_)
                elif open_ is not None:
                    open_['recs'].append(r)
                    open_ = None
                else:
                    courses.append({'recs': [r], 'ms': [], 'concept': cid, 'ordered': False, 'last': None})
            # v2 (D60): every stop is paired with an order by the store's algorithm (synthetic_ingest.convert_patient), after
            # v1's pass, and joins that order's course
            mine = [k for k in courses if k['concept'] == cid]
            where = {id(r): k for k in mine for r in k['recs']}

            def bounds_key(r):
                return (day(r['occurred']['earliest']), day(r['occurred']['latest']), r['record_id'])
            orders = sorted((r for r in recs if r['kind'] == 'medication_order' and r.get('status') == 'active'), key=bounds_key)
            stops = sorted((r for r in recs if r['kind'] == 'medication_order' and r.get('status') != 'active'), key=bounds_key)
            closing, paired_with = set(), {}
            for stop in stops:
                open_orders = [o for o in orders if id(o) not in closing and day(o['occurred']['earliest']) <= day(stop['occurred']['latest'])]
                if not open_orders:
                    continue  # the store skips this stop; it stays where v1 put it
                order = open_orders[-1]
                closing.add(id(order))
                paired_with[id(order)] = stop
                to, frm = where[id(order)], where[id(stop)]
                if to is frm:
                    continue
                frm['recs'] = [r for r in frm['recs'] if r is not stop]
                to['recs'].append(stop)
                where[id(stop)] = to
                if not frm['recs']:
                    courses[:] = [k for k in courses if k is not frm]
            # a course with an active order holds exactly the stop the store pairs with that order, or none: any other stop v1
            # put there leaves it and stands alone (a stop in a dispensing-only course stays)
            for k in [k for k in courses if k['concept'] == cid]:
                order = next((r for r in k['recs'] if r['kind'] == 'medication_order' and r.get('status') == 'active'), None)
                if order is None:
                    continue
                for stop in [r for r in k['recs'] if r['kind'] == 'medication_order' and r.get('status') != 'active' and r is not paired_with.get(id(order))]:
                    k['recs'] = [r for r in k['recs'] if r is not stop]
                    courses.append({'recs': [stop], 'ms': [], 'concept': cid, 'ordered': False, 'last': None})
        for k in courses:
            disp = [r for r in k['recs'] if r['kind'] == 'dispensing']
            stopped = any(r['kind'] == 'medication_order' and r.get('status') != 'active' for r in k['recs'])
            ends = [rng(r)[1] for r in k['recs']] + [day(r['occurred']['earliest']) + supply(r) for r in disp]
            if not disp and not stopped:
                ends.append(self.last_contact)
            # v2: a stop's earliest bound does not pull the start back (a course of a stop alone starts at the stop)
            starts = [rng(r)[0] for r in k['recs'] if rank(r) != 2] or [rng(r)[0] for r in k['recs']]
            k['range'] = (min(starts), max(ends))
        # 4. genetic tests
        tests = []
        genetic.sort(key=lambda r: (day(r['occurred']['earliest']), r['record_id']))
        for r in genetic:
            a = r.get('attributes') or {}
            g, x = a.get('gene') or a.get('gene_requested'), rng(r)
            met = [k for k in tests if k['gene'] == g and meets(k['head'], x)] if g else []
            own = {'recs': [r], 'ms': [], 'gene': g, 'concept': f'gene:{g}' if g else None, 'head': x, 'range': x}
            if w18:
                # §2.4: joins only when exactly one group of its gene meets it; with two or more it is its own group,
                # marked possibly the same as each of them
                h = met[0] if len(met) == 1 else None
                self.joins.append({'rule': 4, 'record': r, 'met': list(met), 'joined': h, 'own': None if h else own})
                if len(met) > 1:
                    self.refused_pairs.extend((own, k) for k in met)
            else:
                h = nearest(met, x)
            if h:
                h['recs'].append(r)
                grow(h, x)
            else:
                tests.append(own)
        # 5. letter mentions
        mentions = []
        for n in notes:
            for i, m in enumerate(n.get('mentions') or []):
                if m['experiencer'] == 'patient' and m['assertion'] in ('present', 'possible'):
                    t = self.text_span(n, m)
                    mentions.append((n, i, m, (t['e'], t['l'])))
        mentions.sort(key=lambda y: (y[3][1] - y[3][0], y[3][0], y[0]['record_id'], y[1]))
        if w18:
            # §2.4: letter mentions never join another item; each stated or hedged mention about the patient is its own
            spoken = [{'recs': [], 'ms': [(n, m)], 'concept': m['concept'], 'head': x, 'range': x} for n, i, m, x in mentions]
            return coded + courses + tests + spoken + alone
        targets = [k for k in coded + courses + tests if k['concept']]
        spoken = []
        for n, i, m, x in mentions:
            h = nearest([k for k in targets if c.compatible(k['concept'], m['concept']) and meets(k['range'], x)], x)
            if h:
                h['ms'].append((n, m))
                continue
            s = nearest([k for k in spoken if c.compatible(k['concept'], m['concept']) and meets(k['head'], x)], x)
            if s:
                s['ms'].append((n, m))
            else:
                spoken.append({'recs': [], 'ms': [(n, m)], 'concept': m['concept'], 'head': x, 'range': x})
        return coded + courses + tests + spoken + alone

    # The page's items (restated from makeItem and its provisional split), with only the fields periods read.
    def items(self):
        """The page's items, built once per patient (the list and its dicts are reused, so W18's marks can name them)."""
        if self._built is None:
            self._built = self._items()
        return self._built

    def _items(self):
        out = []
        for k in self.happenings():
            recs, ms = k['recs'], k['ms']
            coded_days = [self.day(r['occurred']['earliest']) for r in recs if r.get('coding') and r.get('occurred')]
            first = min(coded_days) if coded_days else None
            early = [] if first is None else [x for x in ms if x[1]['assertion'] == 'possible' and self.day(x[0]['occurred']['earliest']) < first]
            if early:
                it = self.item([], early)
                if it:
                    out.append({**it, 'provisional': True, 'records': [], 'mentions': early, '_h': None})
            rest = [x for x in ms if not any(x is y for y in early)]
            it = self.item(recs, rest)
            if it:
                # D53: under "Coded records only" the page searches each item as its coded records alone make it
                # (the item without its mentions; none for an item with no coded record).
                coded = self.item(recs, []) if rest and not it['free_text_only'] else None
                out.append({**it, 'provisional': False, 'records': recs, 'mentions': rest, 'coded': coded, '_h': k})
        return out

    # W18 §2.4: possibly-same marks and clusters.
    def marks(self):
        """The possibly-same pairs, as (item, item) with the first item made first (§2.4, "Possibly the same"):
        - one of them is a mention's item, their concepts are compatible, and their ranges meet;
        - one of them is the item of a coded finding or gene record whose join was refused because two or more happenings
          met it, and the other is one of those happenings' items.
        "Concept" and "range" are the happening's, as rule 5 read them before W18 (T17 (3)): a records' happening's
        concept is its head record's, its range its records' hull; a mention's is its reading; a course's range is the
        hull of rule 5's and its matching range in the search (T18, `mark_range`)."""
        if not self.w18:
            return []
        items = self.items()
        order = {id(it): i for i, it in enumerate(items)}
        of = {id(it['_h']): it for it in items if it['_h'] is not None}
        meets = lambda a, b: a[0] <= b[1] and a[1] >= b[0]  # noqa: E731
        pairs = set()

        def add(a, b):
            if a is not None and b is not None and a is not b:
                pairs.add(tuple(sorted((order[id(a)], order[id(b)]))))
        for a, b in self.refused_pairs:
            add(of.get(id(a)), of.get(id(b)))
        for m in items:
            h = m['_h']
            if h is None or h['recs'] or not h['ms']:
                continue
            for x in items:
                k = x['_h']
                if k is None or x is m or not k.get('concept') or k.get('range') is None:
                    continue
                if self.c.compatible(h['concept'], k['concept']) and meets(self.mark_range(m), self.mark_range(x)):
                    add(m, x)
        return [(items[a], items[b]) for a, b in sorted(pairs)]

    def mark_range(self, it):
        """The range an item's possibly-same marks read (T17 (3), T18, T30): the happening's range as rule 5 read it; for a
        medication item (a course, or a medicine mention's item), the hull of that and its matching range in the search,
        from its start's low end to its end's high end (when ongoing, to max(last contact, its start's high end)), so a
        mark never reads a range narrower than the search binds the item over."""
        h = it['_h']
        if h is None or h.get('range') is None:
            return None
        lo, hi = h['range']
        if self.w18 and it['kind'] == 'medication' and it.get('start') is not None:
            lo, hi = min(lo, it['start']['e']), max(hi, it['end_hi'])
        return (lo, hi)

    def searchable(self, items, free_text):
        """The items a search reads under a free-text setting (D53): under "Coded records only" each as its coded
        records alone make it (paired with the item it stands for), otherwise the admissible items."""
        out = []
        for i in items:
            if free_text == 'off':
                x = None if i['free_text_only'] else i.get('coded') if i['mentions'] else i
                if x:
                    out.append((i, x))
            elif not (i['possible_only'] and free_text != 'possible'):
                out.append((i, i))
        return out

    def clusters(self, free_text):
        """{id(item): cluster number} over the items the setting reads: the connected groups of the possibly-same
        relation (§2.4), each unmarked item a cluster of its own.
        AMBIGUITY: clusters are formed per free-text setting, over the items that setting reads (a mention item left out
        under "Coded records only", or a hedged one under stated findings, links nothing), not once over every item."""
        read = [i for i, _ in self.searchable(self.items(), free_text)]
        ids = {id(i) for i in read}
        parent = {id(i): id(i) for i in read}

        def find(x):
            while parent[x] != x:
                parent[x] = parent[parent[x]]
                x = parent[x]
            return x
        for a, b in self.marks():
            if id(a) in ids and id(b) in ids:
                ra, rb = find(id(a)), find(id(b))
                if ra != rb:
                    parent[max(ra, rb)] = min(ra, rb)
        roots, out = {}, {}
        for i in read:
            out[id(i)] = roots.setdefault(find(id(i)), len(roots))
        return out

    # The page's whole view (D47): items, series readings, letters and the data-quality cases each holds, per record.
    def view(self):
        by_record = {}
        for q in self.p.get('quality', []):
            for rid in q['record_ids']:
                by_record.setdefault(rid, []).append(q['case_id'])

        def cases(recs):
            return sorted({c for r in recs for c in by_record.get(r['record_id'], [])})

        def key(n, m):
            return n['record_id'] + '#' + str(next(i for i, y in enumerate(n['mentions']) if y is m))

        def grid(span):
            return None if span is None else [to_grid(span['e']), to_grid(span['l'])]
        items = []
        for it in self.items():
            items.append({'records': sorted(r['record_id'] for r in it['records']), 'mentions': sorted(key(n, m) for n, m in it['mentions']),
                          'kind': it['kind'], 'concept': it['concept'], 'text_concept': it.get('text_concept'),
                          'provisional': it['provisional'], 'free_text_only': it['free_text_only'], 'possible_only': it['possible_only'],
                          'best': grid(it.get('best')), 'start': grid(it.get('start')),
                          'history': [to_grid(h) for h in it['history']] if it['kind'] == 'genetic' else None,
                          'cases': [] if it['provisional'] else cases(it['records'])})
        series = {k: [] for k in ('weight', 'height', 'head_circ', 'seizure_frequency')}
        attached = {c for it in items for c in it['cases']}
        for r in self.p['records']:
            if r['kind'] in MEASURED and r.get('occurred'):
                cid = self.c.concept_of(r.get('coding'))
                if cid in series:
                    series[cid].append(r['record_id'])
                    attached.update(cases([r]))
        letters = {}
        for r in self.p['records']:
            if r['kind'] == 'note':
                letters[r['record_id']] = cases([r])
                attached.update(letters[r['record_id']])
        # Records the rule could not place (D47 review, M1): held by no item, series reading or letter.
        held = {rid for it in items for rid in it['records']} | {rid for v in series.values() for rid in v} | set(letters)
        unplaced = {r['record_id']: cases([r]) for r in self.p['records'] if r['record_id'] not in held}
        for c in unplaced.values():
            attached.update(c)
        return {'items': sorted(items, key=lambda x: json.dumps(x, sort_keys=True)), 'series': {k: sorted(v) for k, v in series.items()},
                'letters': letters, 'unplaced': unplaced,
                'unattached': sorted(q['case_id'] for q in self.p.get('quality', []) if q['case_id'] not in attached)}

    def item(self, recs, ms):
        c = self.c
        kinds = {r['kind'] for r in recs}
        structured = [r for r in recs if r.get('coding')]
        coded = uniq([x for x in (c.concept_of(r['coding']) for r in structured) if x])
        texted = uniq([m['concept'] for _, m in ms])
        every = uniq(coded + texted)
        it = {'free_text_only': not structured,
              'possible_only': not structured and len(ms) > 0 and all(m['assertion'] == 'possible' for _, m in ms)}
        if kinds & GENETIC or (not recs and any(x.startswith('gene:') for x in every)):
            order = next((r for r in recs if r['kind'] == 'test_order'), None)
            results = sorted((r for r in recs if r['kind'] == 'genetic_result'), key=lambda r: r['recorded_at'])
            gene = (results[0]['attributes'].get('gene') if results else None) or ((order.get('attributes') or {}).get('gene_requested') if order else None) \
                or next((x for x in texted if x.startswith('gene:')), '')[5:]
            return {**it, 'kind': 'genetic', 'concept': f'gene:{gene}', 'history': [self.day(r['recorded_at']) for r in results]}
        if kinds & MEDICATION or any(c.kind_of(x) == 'medication' for x in every):
            cid = c.most_specific([x for x in every if c.kind_of(x) == 'medication'])
            if not cid:
                return None
            active = next((r for r in recs if r['kind'] == 'medication_order' and r.get('status') == 'active'), None)
            disp = sorted((r for r in recs if r['kind'] == 'dispensing'), key=lambda r: r['occurred']['earliest'])
            start = self.span(active) if active else self.span(disp[0]) if disp else self.text_span(*ms[0]) if ms else None
            # The course's end as the page's item gives it (D60): a stop's [max(e, start e), ...]'s high end; else the last
            # dispensing's supply run out plus 45 days when that is before last contact; otherwise ongoing (open, inf).
            stop = next((r for r in recs if r['kind'] == 'medication_order' and r.get('status') == 'stopped'), None)
            if stop:
                end = self.span(stop)
                end_hi = max(end['l'], max(end['e'], start['e'])) if active else end['l']
            elif disp:
                run_out = self.day(disp[-1]['occurred']['earliest']) + ((disp[-1].get('attributes') or {}).get('supply_days') or 30)
                end_hi = run_out + 45 if run_out + 45 < self.last_contact else None
            else:
                end_hi = None
            if end_hi is None and start is not None:
                # ongoing (T30 (2), (3)): to last contact, and never before its start's high end (a mention's reading)
                end_hi = max(self.last_contact, start['l'])
            return {**it, 'kind': 'medication', 'concept': cid, 'start': start, 'end_hi': end_hi}
        if 'procedure' in kinds:
            kind = 'procedure'
        elif any(c.kind_of(x) == 'diagnosis' for x in every):
            kind = 'diagnosis'
        else:
            kind = 'phenotype'
        concept = c.most_specific([x for x in (coded if coded else texted) if c.kind_of(x) == kind])
        if not concept:
            return None
        text = next((x for x in texted if x != concept and c.is_a(x, concept)), None)
        spans = [self.span(r) for r in recs if r.get('occurred')] or [self.text_span(*x) for x in ms]
        best = sorted(spans, key=lambda s: (PRECISION[s['precision']], s['e']))[0] if spans else None
        return {**it, 'kind': kind, 'concept': concept, 'text_concept': text, 'best': best}

    # The page's period rules (restated from usable, eventTimes, pickOccurrence and windowFor).
    def event_items(self, items, free_text, eid):
        """[(item, (e, l))] for every usable item matching the event `eid`, `item` being the view's item (under "Coded
        records only" the range is its coded view's). The range is W18's (§2.5): the best span's [e, l], a course's start
        range, a gene's first recorded result as a point; before W18 only `e` was read."""
        def usable(i):
            if not i['concept']:
                return False
            if i['kind'] == 'genetic':
                return bool(i['history'])
            if i['kind'] == 'medication':
                return i['start'] is not None
            return i['best'] is not None
        # D53: under "Coded records only" each item as its coded records alone make it; one with no coded record is not read
        read = [(i, x) for i, x in self.searchable(items, free_text) if usable(x)]

        def concept_for(x):
            return x['text_concept'] if free_text != 'off' and x.get('text_concept') else x['concept']

        def best(x):
            return (x['best']['e'], x['best']['l'])

        def gene(x):
            return (x['history'][0], x['history'][0])
        if eid == '@any_diagnosis':
            out = [(i, best(x)) for i, x in read if x['kind'] == 'diagnosis']
        elif eid == '@any_genetic':
            out = [(i, gene(x)) for i, x in read if x['kind'] == 'genetic']
        else:
            kind = self.c.kind_of(eid)
            if kind in ('medication', 'drug_class'):
                out = [(i, (x['start']['e'], x['start']['l'])) for i, x in read if x['kind'] == 'medication'
                       and (x['concept'] == eid or eid in self.c.concepts.get(x['concept'], {}).get('classes', []))]
            elif kind == 'gene':
                out = [(i, gene(x)) for i, x in read if x['kind'] == 'genetic' and x['concept'] == eid]
            else:
                out = [(i, best(x)) for i, x in read if x['kind'] in ('phenotype', 'diagnosis') and self.c.is_a(concept_for(x), eid)]
        return out

    def event_times(self, items, free_text, eid):
        return sorted(r[0] for _, r in self.event_items(items, free_text, eid))

    def event_range(self, items, free_text, eid, which='first', n=1):
        """W18 §2.5 `eventRange`: the order-statistic range of §2.3 over the matching items, as {'lo', 'hi', 'sure'}, or
        None when there is no such occurrence (fewer than N matching items).
        - first: [least e, least l]; last: [greatest e, greatest l] (first and last are the Nth with N = 1);
        - Nth, with N or more possibly-same clusters among the matching items: [the Nth least e over items, the Nth least
          over clusters of each cluster's least l]; Nth from last is its mirror image: [the Nth greatest over clusters of
          each cluster's greatest e, the Nth greatest l over items];
        - Nth with fewer than N clusters (T7): not sure, over [the Nth least e over items, the greatest l over items];
          Nth from last over [the least e over items, the Nth greatest l over items] (T17 (2); the N items with least l may
          be fewer than N events, so the Nth least l is no sound high end). It needs N matching items.
        (T17 (3) confirmed the next two readings.) A cluster here is the setting's cluster (see `clusters`) restricted to the matching items: matching
        items in one cluster count once, even when they are linked only through an item the step does not match.
        An occurrence other than first, last, nth or nth_last (such as "any") is read as first, as the
        page's eventDay took the first of pickOccurrence's list."""
        got = self.event_items(items, free_text, eid)
        n = max(1, int(n or 1))
        if which == 'last':
            which, n = 'nth_last', 1
        elif which not in ('nth', 'nth_last'):
            which, n = 'nth', 1
        if len(got) < n:
            return None
        cl = self.clusters(free_text)
        groups = {}
        for i, r in got:
            groups.setdefault(cl[id(i)], []).append(r)
        es, ls = sorted(r[0] for _, r in got), sorted(r[1] for _, r in got)
        if which == 'nth':
            if len(groups) >= n:
                return {'lo': es[n - 1], 'hi': sorted(min(r[1] for r in g) for g in groups.values())[n - 1], 'sure': True}
            return {'lo': es[n - 1], 'hi': ls[-1], 'sure': False}
        if len(groups) >= n:
            return {'lo': sorted((max(r[0] for r in g) for g in groups.values()), reverse=True)[n - 1],
                    'hi': ls[len(ls) - n], 'sure': True}
        return {'lo': es[0], 'hi': ls[len(ls) - n], 'sure': False}

    def event_day(self, items, free_text, eid, which, n):
        times = self.event_times(items, free_text, eid)
        n = max(1, int(n or 1))
        if which == 'first':
            pick = times[:1]
        elif which == 'last':
            pick = times[-1:]
        elif which == 'nth':
            pick = times[n - 1:n]
        elif which == 'nth_last':
            pick = [times[len(times) - n]] if len(times) >= n else []
        else:
            pick = times
        return pick[0] if pick else None

    def window(self, items, free_text, w):
        if self.w18:
            return self.window_w18(items, free_text, w)
        got = self.window_points(items, free_text, w)
        if got is None:
            return {'reason': 'no anchor'}
        s, e = got
        if e < 0:
            return {'reason': 'born after the window ends'}
        if e <= s:
            return {'reason': 'the window ends before it starts'}
        if e > self.last_contact:
            return {'reason': 'not followed to the end of the window'}
        return {'start': to_grid(max(0, s)), 'end': to_grid(e)}

    def window_points(self, items, free_text, w):
        """The window's bounds as D46 placed them, (start, end) in days, or None with no anchor: an event bound at its
        occurrence's earliest time in sort order (`event_day`). Under W18 these are the index views' points, which D-8 keeps
        (T30 (1)), over W18's items."""
        def resolve(b):
            if b['kind'] == 'birth':
                return 0
            if b['kind'] == 'age':
                return to_days(b['amount'], b['unit'])
            if b['kind'] == 'date':
                return self.day(b['date'])
            if b['kind'] == 'event':
                d = self.event_day(items, free_text, b['event'], b.get('which', 'first'), b.get('n'))
                return None if d is None else d + to_days(b.get('offset'), b.get('unit'))
            return 'span'
        s, e = resolve(w['start']), resolve(w['end'])
        if s is None or e is None:
            return None
        if s == 'span':
            s = e - to_days(w['start']['amount'], w['start']['unit'])
        if e == 'span':
            e = s + to_days(w['end']['amount'], w['end']['unit'])
        return s, e

    def window_ranges(self, items, free_text, w):
        """W18 §2.5 `windowFor`: each bound as a range [lo, hi] (an event bound over `event_range`, plus its offset; a
        fixed bound a point; a span from the other bound's range), in days, with `sure` false when an event bound's range
        is not sure (T7); or {'reason'}. Nothing is rounded or cut here."""
        def resolve(b):
            if b['kind'] == 'birth':
                return (0, 0, True)
            if b['kind'] == 'age':
                d = to_days(b['amount'], b['unit'])
                return (d, d, True)
            if b['kind'] == 'date':
                d = self.day(b['date'])
                return (d, d, True)
            if b['kind'] == 'event':
                r = self.event_range(items, free_text, b['event'], b.get('which', 'first'), b.get('n'))
                off = to_days(b.get('offset'), b.get('unit'))
                return None if r is None else (r['lo'] + off, r['hi'] + off, r['sure'])
            return 'span'
        s, e = resolve(w['start']), resolve(w['end'])
        if s is None or e is None:
            return {'reason': 'no anchor'}
        if s == 'span':
            a = to_days(w['start']['amount'], w['start']['unit'])
            s = (e[0] - a, e[1] - a, e[2])
        if e == 'span':
            a = to_days(w['end']['amount'], w['end']['unit'])
            e = (s[0] + a, s[1] + a, s[2])
        # §2.5: START and END are linked by their exact difference when both bounds come from the same event, or the
        # window is a span. AMBIGUITY: "the same event" is the same event id, occurrence and N (offsets may differ); two
        # fixed bounds (birth, age, date) carry no link, as they are points.
        same = w['start']['kind'] == 'event' and w['end']['kind'] == 'event' and anchor_key(w['start']) == anchor_key(w['end'])
        # T30 (4): a span links only when it is anchored on an event; with no bound from an event nothing has a range
        span = 'span' in (w['start']['kind'], w['end']['kind']) and 'event' in (w['start']['kind'], w['end']['kind'])
        return {'s': s, 'e': e, 'sure': s[2] and e[2], 'link': e[0] - s[0] if same or span else None}

    def window_w18(self, items, free_text, w):
        """The page's window under W18 (§2.5): `start` and `end` at the ranges' low ends, plus `startHi` and `endHi`, in
        grid minutes, `sure` (T7) and `link` (the exact END - START, or null). `start` and `startHi` are clamped at birth;
        `endHi` is the search's END high end, cut at last contact (D52's semantics, ruled with T18).
        T24: a patient is excluded only when no placement is possible:
        - "born after the window ends": endHi < 0;
        - "ends before it starts": endHi <= startLo, or link <= 0 when linked;
        - "not followed to the end": endLo > last contact (certainly not followed).
        link is null when START is cut at birth (startLo < 0), as END - START is then no longer fixed.
        AMBIGUITY: T24's endHi and startLo are read as the window reports them (endHi cut at last contact, startLo clamped
        at birth), and "link <= 0" as the uncut difference of a linked window (T18's sense), tested in T24's order.
        Reasons are compared by presence only, so only whether a patient is excluded matters."""
        got = self.window_ranges(items, free_text, w)
        if 'reason' in got:
            return got
        s, e = got['s'], got['e']
        start_lo, start_hi, end_lo, end_hi = max(0, s[0]), max(0, s[1]), e[0], min(e[1], self.last_contact)
        link = got['link']
        if end_hi < 0:
            return {'reason': 'born after the window ends'}
        if end_hi <= start_lo or (link is not None and link <= 0):
            return {'reason': 'the window ends before it starts'}
        if end_lo > self.last_contact:
            return {'reason': 'not followed to the end of the window'}
        if s[0] < 0:
            link = None
        # T30 (1): `start` and `end` are the index views' points (D46's placement over W18's items, kept by D-8); the
        # ranges are startLo/startHi/endLo/endHi. They differ for occurrences counted from the end.
        ps, pe = self.window_points(items, free_text, w)
        return {'start': to_grid(max(0, ps)), 'end': to_grid(pe), 'startLo': to_grid(start_lo), 'startHi': to_grid(start_hi),
                'endLo': to_grid(end_lo), 'endHi': to_grid(end_hi), 'sure': got['sure'], 'link': None if link is None else to_grid(link)}

def windows(data, rules, settings, w18=True):
    cohort = Cohort(data)
    out = {}
    for p in data['patients']:
        pat = Patient(cohort, p, w18)
        items = pat.items()
        for name, w in rules.items():
            for f in settings:
                out.setdefault(name, {}).setdefault(f, {})[p['patient_id']] = pat.window(items, f, w)
    return out


def mention_key(n, m):
    """A letter mention's name in W18's output: `<note record_id>#m<i>`, i its index in the note's `mentions`."""
    return n['record_id'] + '#m' + str(next(i for i, y in enumerate(n['mentions']) if y is m))


def happening_key(h):
    """An item's (or a happening's) name in W18's output: its record ids and mention keys, sorted, joined by '|'."""
    return '|'.join(sorted([r['record_id'] for r in h['recs']] + [mention_key(n, m) for n, m in h['ms']]))


def anchor_key(b):
    """An event bound's name in W18's output: `event|which|n`, the event id and occurrence as the rule writes them
    ("first" when none is written) and n as written (1 when none is)."""
    return f"{b['event']}|{b.get('which') or 'first'}|{int(b.get('n') or 1)}"


def grid_or_null(d):
    return None if d is None or not math.isfinite(d) else to_grid(d)


def w18_setting(pat, f):
    """One patient's W18 view under one free-text setting (R5, §6 and T10), canonical and in grid minutes:
    - items: each item the setting reads (under "Coded records only" as its coded records make it): key, records,
      mentions, kind, concept, flags, its happening's range (the one marks read), best span, course start, gene history;
    - joins: every record in one of those items: `joined` when its item holds another record or a mention, else `alone`,
      and the item's key; `mirror` adds, for records of rules 1, 2 and 4, the rule, the happenings that met it and the
      three-valued outcome (`joined`, `refused`, `none`), for diagnosis only;
    - pairs: the possibly-same pairs among those items (sorted key pairs); clusters: those of two or more items."""
    g = grid_or_null
    items = pat.items()
    read = pat.searchable(items, f)
    key = {id(i): happening_key(i['_h']) for i, _ in read}
    log = {j['record']['record_id']: j for j in pat.joins}
    out_items, joins, detail = [], {}, {}
    for i, x in read:
        h, k = i['_h'], key[id(i)]
        out_items.append({'key': k, 'records': sorted(r['record_id'] for r in i['records']),
                          'mentions': sorted(mention_key(n, m) for n, m in x['mentions']) if x is i else [],
                          'kind': x['kind'], 'concept': x['concept'], 'free_text_only': x['free_text_only'],
                          'possible_only': x['possible_only'],
                          'range': (lambda r: None if r is None else [g(r[0]), g(r[1])])(pat.mark_range(i)),
                          'best': [g(x['best']['e']), g(x['best']['l'])] if x.get('best') and x['kind'] not in ('genetic', 'medication') else None,
                          'start': [g(x['start']['e']), g(x['start']['l'])] if x['kind'] == 'medication' and x.get('start') else None,
                          'history': [g(t) for t in x['history']] if x['kind'] == 'genetic' else None})
        members = len(i['records']) + (len(i['mentions']) if x is i else 0)
        for r in i['records']:
            rid = r['record_id']
            joins[rid] = {'outcome': 'joined' if members > 1 else 'alone', 'item': k}
            j = log.get(rid)
            if j is not None:
                detail[rid] = {'rule': j['rule'], 'met': sorted(happening_key(m) for m in j['met']),
                               'outcome': 'joined' if j['joined'] is not None else 'refused' if len(j['met']) > 1 else 'none'}
    ids = set(key)
    pairs = sorted(sorted([key[id(a)], key[id(b)]]) for a, b in pat.marks() if id(a) in ids and id(b) in ids)
    cl, groups = pat.clusters(f), {}
    for i, _ in read:
        groups.setdefault(cl[id(i)], []).append(key[id(i)])
    return {'items': sorted(out_items, key=lambda y: y['key']), 'joins': joins, 'pairs': pairs,
            'clusters': sorted(sorted(y) for y in groups.values() if len(y) > 1), '_detail': detail}


def w18_window(pat, items, f, w):
    """compare-w18's window, the search's: start = startLo and end = endLo (the ranges' low ends, startLo clamped at
    birth), startHi, endHi, sure and link; or {reason}. T30 (1)'s points (D-8) are the legacy `compare`'s only."""
    got = pat.window(items, f, w)
    if 'reason' in got:
        return got
    return {**got, 'start': got['startLo'], 'end': got['endLo']}


def w18_cohort(data, rules, settings):
    """R5's view of a cohort already stripped of its truth, in PAGE.json's shape: {"patients": {pid: {setting: P}},
    "events": {setting: {pid: {concept|which|n: {lo, hi, sure} | null}}}, "windows": {rule: {setting: {pid: window}}}},
    plus `by_outcome` (this reference's three-valued join outcomes, over every patient)."""
    cohort = Cohort(data)
    anchors = {anchor_key(b): b for w in rules.values() for b in (w['start'], w['end']) if b['kind'] == 'event'}
    out = {'patients': {}, 'events': {f: {} for f in settings}, 'windows': {r: {f: {} for f in settings} for r in rules},
           'by_outcome': {'joined': 0, 'refused': 0, 'none': 0}}
    for p in data['patients']:
        pid, pat = p['patient_id'], Patient(cohort, p)
        items = pat.items()
        out['patients'][pid] = {f: w18_setting(pat, f) for f in settings}
        for j in pat.joins:
            out['by_outcome']['joined' if j['joined'] is not None else 'refused' if len(j['met']) > 1 else 'none'] += 1
        for f in settings:
            ev = {}
            for k, b in sorted(anchors.items()):
                r = pat.event_range(items, f, b['event'], b.get('which', 'first'), b.get('n'))
                ev[k] = None if r is None else {'lo': grid_or_null(r['lo']), 'hi': grid_or_null(r['hi']), 'sure': r['sure']}
            out['events'][f][pid] = ev
            for name, w in rules.items():
                out['windows'][name][f][pid] = w18_window(pat, items, f, w)
    return out


W18_PARTS = ('items', 'joins', 'pairs', 'clusters', 'events', 'windows')
# The page's window fields (it writes no `sure`: T7's flag is compared on the events; `link` is §2.5's exact END - START)
WINDOW_FIELDS = ('start', 'end', 'startLo', 'startHi', 'endLo', 'endHi', 'link')


class BadInput(ValueError):
    pass


def compare_w18(cohort_path, page_path):
    """R5 (W18 §6, T10): the page's W18 view (PAGE.json, `w18_cohort`'s shape without `by_outcome`) against this
    reference's, element by element: an item by its key (history compared only where both sides give one, the rest
    counted in `history_skipped`), a record's join by its id (outcome and item), a pair, a cluster, an event range by
    setting, patient and anchor, a window by rule, setting and patient (a reason by presence only, as `compare`)."""
    try:
        with open(cohort_path) as f:
            data = strip(json.load(f))
        with open(page_path) as f:
            page = json.load(f)
        rules, settings = page['rules'], page['settings']
        page_patients, page_events, page_windows = page['patients'], page['events'], page['windows']
    except (OSError, ValueError, KeyError, TypeError) as e:
        raise BadInput(f'{type(e).__name__}: {e}') from e
    mine = w18_cohort(data, rules, settings)
    by_part = {k: 0 for k in W18_PARTS}
    mismatches, history_skipped, items = [], 0, 0

    def miss(pid, part, key, mirror, got):
        by_part[part] += 1
        mismatches.append({'patient': pid, 'part': part, 'key': key, 'mirror': mirror, 'page': got})
    for pid in sorted(set(mine['patients']) | set(page_patients)):
        for f in settings:
            want = mine['patients'].get(pid, {}).get(f)
            got = (page_patients.get(pid) or {}).get(f)
            if want is None or got is None:
                miss(pid, 'items', f'{f}:patient', want is not None, got is not None)
                continue
            items += len(want['items'])
            w_items, g_items = {x['key']: x for x in want['items']}, {x['key']: x for x in got.get('items') or []}
            for k in sorted(set(w_items) | set(g_items)):
                a, b = w_items.get(k), g_items.get(k)
                if a is not None and b is not None:
                    a, b = dict(a), dict(b)
                    if a.get('history') is None or b.get('history') is None:
                        history_skipped += a.get('history') is not None or b.get('history') is not None
                        a.pop('history', None)
                        b.pop('history', None)
                if json.dumps(a, sort_keys=True) != json.dumps(b, sort_keys=True):
                    miss(pid, 'items', f'{f}:{k}', a, b)
            w_joins, g_joins = want['joins'], got.get('joins') or {}
            for rid in sorted(set(w_joins) | set(g_joins)):
                a, b = w_joins.get(rid), g_joins.get(rid)
                same = a is not None and b is not None and (a['outcome'], a['item']) == (b.get('outcome'), b.get('item'))
                if not same:
                    miss(pid, 'joins', f'{f}:{rid}', None if a is None else {**a, **want['_detail'].get(rid, {}), 'page_outcome': a['outcome']}, b)
            for part in ('pairs', 'clusters'):
                w_set = {json.dumps(x) for x in want[part]}
                g_set = {json.dumps(sorted(x)) for x in got.get(part) or []}
                for x in sorted(w_set ^ g_set):
                    miss(pid, part, f'{f}:{x}', x in w_set, x in g_set)
    for f in settings:
        for pid in sorted(set(mine['events'][f]) | set((page_events.get(f) or {}))):
            a, b = mine['events'][f].get(pid), (page_events.get(f) or {}).get(pid)
            for k in sorted(set(a or {}) | set(b or {})):
                x, y = (a or {}).get(k, 'missing'), (b or {}).get(k, 'missing')
                if json.dumps(x, sort_keys=True) != json.dumps(y, sort_keys=True):
                    miss(pid, 'events', f'{f}:{k}', x, y)
    for name in rules:
        for f in settings:
            a_all, b_all = mine['windows'][name][f], ((page_windows.get(name) or {}).get(f) or {})
            for pid in sorted(set(a_all) | set(b_all)):
                a, b = a_all.get(pid), b_all.get(pid)
                if a is None or b is None or ('reason' in a) != ('reason' in b) or \
                        ('reason' not in a and any(a.get(k) != b.get(k) for k in WINDOW_FIELDS)):
                    miss(pid, 'windows', f'{name}:{f}', a, b)
    return {'compared': True, 'patients': len(mine['patients']), 'items': items, 'mismatches': len(mismatches),
            'by_part': by_part, 'by_outcome': mine['by_outcome'], 'history_skipped': history_skipped,
            'first_mismatches': mismatches[:20]}


def compare_view(cohort_path, view_path):
    """D47 rule 3: the page's whole view (`d47_page.cjs view`) against this reference's, patient by patient."""
    with open(cohort_path) as f:
        data = strip(json.load(f), keep_quality=True)
    with open(view_path) as f:
        page = json.load(f)
    cohort = Cohort(data)
    compared, items, mismatches = 0, 0, []
    for p in data['patients']:
        want = Patient(cohort, p).view()
        items += len(want['items'])
        got = page[p['patient_id']]
        got = {**got, 'items': sorted(got['items'], key=lambda x: json.dumps(x, sort_keys=True))}
        for part in ('items', 'series', 'letters', 'unplaced', 'unattached'):
            compared += 1
            if json.dumps(got[part], sort_keys=True) != json.dumps(want[part], sort_keys=True):
                mismatches.append({'patient_id': p['patient_id'], 'part': part,
                                   'page_only': [x for x in got[part] if x not in want[part]][:3] if isinstance(got[part], list) else None,
                                   'reference_only': [x for x in want[part] if x not in got[part]][:3] if isinstance(want[part], list) else None})
    return {'compared': compared, 'items': items, 'mismatches': len(mismatches), 'first_mismatches': mismatches[:20]}


def compare(cohort_path, windows_path):
    with open(cohort_path) as f:
        data = strip(json.load(f))
    with open(windows_path) as f:
        page = json.load(f)
    settings = sorted({f for per in page['windows'].values() for f in per})
    ref = windows(data, page['rules'], settings)
    compared, placed, mismatches = 0, 0, []
    for name, per in page['windows'].items():
        for f, by in per.items():
            for pid, got in by.items():
                want = ref[name][f][pid]
                compared += 1
                placed += 'start' in want
                # W18 (§4.2): the page's startHi, endHi and sure are compared too, when its output carries them
                fields = ['start', 'end'] + [k for k in ('startLo', 'startHi', 'endLo', 'endHi', 'sure', 'link') if k in got]
                same = ('reason' in got) == ('reason' in want) and ('reason' in got or all(got[k] == want.get(k) for k in fields))
                if not same:
                    mismatches.append({'rule': name, 'free_text': f, 'patient_id': pid, 'page': got, 'reference': want})
    return {'compared': compared, 'placed': placed, 'mismatches': len(mismatches), 'first_mismatches': mismatches[:20]}


COMMANDS = {'compare': compare, 'compare-view': compare_view, 'compare-w18': compare_w18}

if __name__ == '__main__':
    if len(sys.argv) != 4 or sys.argv[1] not in COMMANDS:
        print('usage: python demos/mockups/index_reference.py compare|compare-view|compare-w18 COHORT.json WINDOWS.json|VIEW.json|PAGE.json', file=sys.stderr)
        sys.exit(2)
    try:
        summary = COMMANDS[sys.argv[1]](sys.argv[2], sys.argv[3])
    except BadInput as e:  # compare-w18's bad input (exit 2, as a usage error)
        print(f'bad input: {e}', file=sys.stderr)
        sys.exit(2)
    print(json.dumps(summary))
    sys.exit(1 if summary['mismatches'] else 0)
