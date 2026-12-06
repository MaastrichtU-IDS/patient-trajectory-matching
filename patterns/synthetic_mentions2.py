"""Letter mentions timed from their letter's text under `normalised_v2` (E0c): a base object for the converter chain.

`synthetic_mentions.py` (E0) is untouched and still does `normalised_v1`; this module adds `normalised_v2` beside it without
editing it, `mention_layer.py` or `mention_link.py`. The chain passes any `mention_time` other than `normalised_v1` straight to
its `base`'s `convert_patient` and `synthetic_provenance`, so a `NormalisedBase` handed in as `base=` is reached unchanged:

    lk.iter_patients(cohort, skipped, 'normalised_v2', series, base=NormalisedBase(gc, concepts), layer=gold)

`NormalisedBase(inner, concepts)` wraps an inner base (the converter `synthetic_ingest`, or a wrapper of it with the same
signature such as `store_conditions_gene`). Under `normalised_v2` it calls the inner base with `at_or_before_letter` (D30's
range) and then narrows the start of each mention event (`#m<i>`):

- the range `mention_time2.normalise` reads from the letter's text, the mention's span and its concept's kind (from the
  catalogue), the note's other mentions' spans and kinds, the letter's date, the birth date and the date of the same source's
  previous letter, clamped to D30's range: start = [max(floor, earliest), min(letter's latest, latest)]. An upper bound's
  earliest is open, so its start begins at the floor; a lower bound's latest is the letter's;
- if the normaliser refuses, or gives a range that does not meet D30's, D30's range, counted by reason.

So a mention is never timed wider than under D30, nor after its letter. Nothing else changes. With any other `mention_time`
the base object is the inner base's output byte for byte. The counts live on the instance (the chain passes none to a base).
The provenance names the rule (`mention_time`) and adds `mention_normaliser`: the two modules' and the lexicons' sha256 and the
counts, by rule, bound and fallback reason.

Nothing here reads the generator's truth, its data-quality cases, a record's or mention's truth link or the mentions'
time-expression annotations: it reads the layer's mentions' span and concept only. A test checks the source and the behaviour.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

from . import mention_time2 as mt2
from . import synthetic_ingest as si
from . import synthetic_mentions as sm

NORMALISED2 = 'normalised_v2'
RULE_TEXT = ('normalised_v2: each letter mention\'s start is the day range its letter\'s text gives it '
             '(patterns/mention_time2.py: the mention\'s clause, the only-time-taking-mention rule, the cue that gives the '
             'date its role, ranges widened to the writer\'s rounding; a pin, or an upper or lower bound), clamped to '
             'at_or_before_letter_v1\'s range (from birth, or an earlier record, to the letter); with no range, or one '
             'outside that range, at_or_before_letter_v1')
MODULES = ('patterns/mention_time2.py', 'patterns/synthetic_mentions2.py')
_HERE = Path(__file__).resolve().parent


def module_digests():
    return {m: hashlib.sha256((_HERE / Path(m).name).read_bytes()).hexdigest() for m in MODULES}


def mention_inputs(record, i, concepts):
    """(span, kind, others) of the record's i-th mention: its [start, end), its concept's kind, and every other mention's
    (start, end, kind). Read from the layer's mentions, which carry a span and a concept."""
    mentions = record.get('mentions', [])
    kinds = [concepts[m['concept']]['kind'] if m['concept'] in concepts else None for m in mentions]
    others = tuple((m['span'][0], m['span'][1], kinds[j]) for j, m in enumerate(mentions) if j != i)
    return mentions[i]['span'], kinds[i], others


class NormalisedBase:
    """A converter base whose `convert_patient` and `synthetic_provenance` also know `normalised_v2`."""

    def __init__(self, inner=si, concepts=None):
        self.inner = inner
        self.concepts = concepts if concepts is not None else {}
        self.counts = {}

    def __getattr__(self, name):
        # anything else the chain reads from a base is the inner base's
        if name in ('inner', 'concepts', 'counts'):
            raise AttributeError(name)
        return getattr(self.inner, name)

    def narrow(self, patient, converted):
        """The converted patient with each mention event's start narrowed under `normalised_v2`."""
        records = {(r['source'], r['record_id']): r for r in patient['records']}
        previous = sm.previous_letters(patient)
        events = []
        for event in converted['events']:
            if event['kind'] != 'mention':
                events.append(event)
                continue
            ev = event['evidence']
            key = (ev['source'], ev['record_id'])
            record = records[key]
            i = int(event['event_id'].rsplit('#m', 1)[1])
            span, kind, others = mention_inputs(record, i, self.concepts)
            got = mt2.normalise(record['text'], span, record['occurred'], patient['birth_date'], previous[key],
                                kind=kind, others=others)
            floor, top = event['start']
            if 'reason' in got:
                reason = got['reason']
            else:
                lo, hi = max(floor, si.micros(got['earliest'])), min(top, si.micros(got['latest']))
                if lo <= hi:
                    for name in (f"normalised_{got['rule']}", f"bound_{got['bound']}"):
                        self.counts[name] = self.counts.get(name, 0) + 1
                    timing = {k: got[k] for k in ('rule', 'anchor', 'expression', 'bound')}
                    events.append({**event, 'start': [lo, hi], 'evidence': {**ev, 'mention_time': timing}})
                    continue
                reason = 'outside_d30'
            self.counts[f'fallback_{reason}'] = self.counts.get(f'fallback_{reason}', 0) + 1
            events.append(event)
        return {**converted, 'events': events}

    def convert_patient(self, patient, codes, mention_time='at_or_before_letter', series=False):
        if mention_time != NORMALISED2:
            return self.inner.convert_patient(patient, codes, mention_time, series)
        out, skipped = self.inner.convert_patient(patient, codes, 'at_or_before_letter', series)
        return self.narrow(patient, out), skipped

    def synthetic_provenance(self, cohort, skipped, mention_time='at_or_before_letter', series=False):
        if mention_time != NORMALISED2:
            return self.inner.synthetic_provenance(cohort, skipped, mention_time, series)
        out = self.inner.synthetic_provenance(cohort, skipped, 'at_or_before_letter', series)
        out['mention_time'] = RULE_TEXT
        out['mention_normaliser'] = {'modules': module_digests(), 'lexicons': mt2.lexicon_digests(),
                                     'counts': dict(sorted(self.counts.items()))}
        return out
