"""An opt-in timer for letter mentions of findings, resting on the coding-completeness premise: `phenotype_contained_v1` (E5b).

**The premise, stated, and what the rule is.** `linked_v1` (E3a) leaves a phenotype mention (a seizure, say) at D30's range,
from birth to the letter, because phenotypes recur: a letter's finding may be an episode no record holds. This wrapper times
such a mention from the patient's coded records, and so rests on a premise that the data cannot check:

    coding completeness (`coding_completeness_v1`): no episode of the finding that the letter may state, before the
    earliest coded episode of it in the letter's range, went uncoded.

**Rule `phenotype_contained_v1` is one-sided: "no earlier than the coded episode".** For each mention event of a phenotype
concept c with range M (D30's, which `linked_v1` leaves alone for a phenotype):

1. *Candidates.* The coded events (`TARGETS`) of the *same* concept c (no ancestor or descendant tier) whose start lies
   inside M (`M.lo <= s.lo and s.hi <= M.hi`).
2. *NIL.* No candidate: M is kept.
3. *One happening.* The candidates' starts must meet pairwise; otherwise M is kept (*ambiguous*).
4. *Separation.* Let H be the hull of the candidates' starts. M is kept if some other same-concept coded event has a start
   that meets M without lying inside it (*straddling*: an episode that may fall in M), or one that meets H widened by seven
   days on each side (*not separated*: a coded cluster).
5. *Timing.* M' = `[max(M.lo, H.lo), M.hi]`: no earlier than the coded episode, and no later than the letter. The mention's
   evidence gains `premise` (rule, premise, targets, candidates).

The two-sided form, `phenotype_contained_twosided_v1` (M' = M intersect H, which also says "no later than the coded episode"),
is a reported arm of the measurement only, never served: it rests on the stronger premise that every episode was coded.

Nothing else changes: medication, diagnosis and gene mentions keep `linked_v1`'s result, no event is added or removed, and an
ambiguous, NIL or unseparated mention is counted, never guessed. A mention's range only narrows.

**Why a wrapper.** It applies after `linked_v1` on converted events, edits no converter, wrapper or linker, and does not import
the linker (a test pins `TARGETS` equal to `mention_link.TARGETS['phenotype']`). It reads converted events and the concept
catalogue's kind, nothing else: not a record, a note, the truth or an annotation. A test checks the source (an AST tripwire)
and the behaviour.
"""
from __future__ import annotations

import hashlib
from pathlib import Path

RULE = 'phenotype_contained_v1'
RULE_TWOSIDED = 'phenotype_contained_twosided_v1'
RULES = (RULE, RULE_TWOSIDED)
PREMISE = 'coding_completeness_v1'
TARGETS = ('condition', 'registry_entry', 'interpretation', 'procedure')
DAY = 86_400_000_000
SEPARATION = 7 * DAY
MODULE = 'patterns/mention_premise.py'
STATUSES = ('timed', 'nil', 'ambiguous', 'straddling', 'not_separated', 'unsupported')
RULE_TEXT = ('phenotype_contained_v1 (one-sided: no earlier than the coded episode): a letter mention of a finding whose range '
             'holds exactly one coded episode of the same concept (starts inside the range, meeting pairwise, with no other '
             'coded episode of the concept meeting the range or within seven days of it) is timed to its range from that '
             'episode\'s start to the letter: no earlier than the coded episode; every other mention keeps its range')
RULE_TEXT_TWOSIDED = ('phenotype_contained_twosided_v1 (reported arm, never served): as phenotype_contained_v1, and also no '
                      'later than the coded episode (the range intersected with the episode\'s start)')
PREMISE_TEXT = ('coding_completeness_v1: no episode of the finding that the letter may state, before the earliest coded '
                'episode of it in the letter\'s range, went uncoded; if an episode a letter describes has no coded record, '
                'the mention is given the wrong time')
# Planted defects for the measurement's checks (None in every real run). `meets_not_inside`: a candidate need only meet the
# range; `no_separation`: step 4 dropped; `compatible_tier`: ancestor and descendant concepts are candidates too;
# `nearest_not_unique`: an ambiguous mention takes the nearest candidate; `wrong_target`: another phenotype concept's record;
# `touches_linked`: medication and diagnosis mentions are narrowed too.
_DEFECT = None
DEFECTS = ('meets_not_inside', 'no_separation', 'compatible_tier', 'nearest_not_unique', 'wrong_target', 'touches_linked')
_OTHER_TARGETS = {'medication': ('medication_exposure',), 'diagnosis': ('condition', 'registry_entry', 'interpretation')}
_HERE = Path(__file__).resolve().parent


def module_sha256():
    return hashlib.sha256((_HERE / Path(MODULE).name).read_bytes()).hexdigest()


def meets(a, b):
    return a[0] <= b[1] and b[0] <= a[1]


def inside(a, b):
    return b[0] <= a[0] and a[1] <= b[1]


def _compatible(a, b, ancestors):
    return a == b or a in ancestors.get(b, ()) or b in ancestors.get(a, ())


def decide(event, events, catalogue, rule=RULE, ancestors=None):
    """The decision for one mention event: a dict with `status` (`STATUSES`), `kind` (the concept's catalogue kind), `start`
    (the range after timing), `before` (M), `timed`, `targets` (event ids) and `candidates`. Reads the event, the patient's
    other converted events and the catalogue."""
    concept = event['concepts'][0]
    ckind = catalogue.get(concept, {}).get('kind')
    rng = event['start']
    base = {'event_id': event['event_id'], 'kind': ckind, 'before': rng, 'start': rng, 'timed': False, 'targets': [],
            'candidates': 0}
    if ckind != 'phenotype' and not (_DEFECT == 'touches_linked' and ckind in _OTHER_TARGETS):
        return {**base, 'status': 'unsupported'}
    targets = TARGETS if ckind == 'phenotype' else _OTHER_TARGETS[ckind]
    placed = meets if _DEFECT == 'meets_not_inside' else inside
    coded = [e for e in events if e['kind'] in targets]
    if _DEFECT == 'compatible_tier':
        same = [e for e in coded if _compatible(e['concepts'][0], concept, ancestors or {})]
    elif _DEFECT == 'wrong_target':
        same = [e for e in coded if e['concepts'][0] != concept and catalogue.get(e['concepts'][0], {}).get('kind') == ckind]
    else:
        same = [e for e in coded if e['concepts'][0] == concept]
    cands = [e for e in same if placed(e['start'], rng)]
    if not cands:
        return {**base, 'status': 'nil'}
    inside_ids = {e['event_id'] for e in cands}
    if not all(meets(a['start'], b['start']) for a in cands for b in cands):
        if _DEFECT != 'nearest_not_unique':
            return {**base, 'status': 'ambiguous', 'candidates': len(cands)}
        mid = (rng[0] + rng[1]) / 2
        cands = [min(cands, key=lambda e: (abs((e['start'][0] + e['start'][1]) / 2 - mid), e['event_id']))]
    hull = [min(e['start'][0] for e in cands), max(e['start'][1] for e in cands)]
    if _DEFECT != 'no_separation':
        others = [e for e in same if e['event_id'] not in inside_ids]
        if any(meets(e['start'], rng) for e in others):
            return {**base, 'status': 'straddling', 'candidates': len(cands)}
        if any(meets(e['start'], [hull[0] - SEPARATION, hull[1] + SEPARATION]) for e in others):
            return {**base, 'status': 'not_separated', 'candidates': len(cands)}
    lo = max(rng[0], hull[0])
    hi = rng[1] if rule == RULE else min(rng[1], hull[1])
    if lo > hi:
        return {**base, 'status': 'nil', 'candidates': len(cands)}   # a candidate that only meets M and ends before it
    return {**base, 'status': 'timed', 'timed': True, 'start': [lo, hi], 'targets': [e['event_id'] for e in cands],
            'candidates': len(cands)}


def premise_patient(converted, catalogue, counts=None, rule=RULE):
    """The converted patient (already linked) with each timed mention's start narrowed and its evidence gaining `premise`.
    `counts` accumulates `<status>` and `<status>_<concept>` per phenotype mention."""
    if rule not in RULES:
        raise ValueError(f'UNKNOWN_PREMISE_RULE:{rule}')
    counts = {} if counts is None else counts
    ancestors = None
    if _DEFECT == 'compatible_tier':
        from . import synthetic_ingest as si
        ancestors = si.ancestor_closure(catalogue)
    events = []
    for event in converted['events']:
        if event['kind'] != 'mention':
            events.append(event)
            continue
        d = decide(event, converted['events'], catalogue, rule, ancestors)
        if d['status'] == 'unsupported':
            events.append(event)
            continue
        counts[d['status']] = counts.get(d['status'], 0) + 1
        key = f"{d['status']}_{event['concepts'][0]}"
        counts[key] = counts.get(key, 0) + 1
        if not d['timed']:
            events.append(event)
            continue
        premise = {'rule': rule, 'premise': PREMISE, 'targets': d['targets'], 'candidates': d['candidates']}
        events.append({**event, 'start': d['start'], 'evidence': {**event['evidence'], 'premise': premise}})
    return {**converted, 'events': events}


def mention_premise(counts, rule=RULE):
    """The provenance entry of a premise build: the rule and premise texts, the module's digest, the separation, the counts."""
    return {'rule': RULE_TEXT if rule == RULE else RULE_TEXT_TWOSIDED, 'premise': PREMISE_TEXT, 'name': PREMISE,
            'module': {MODULE: module_sha256()}, 'separation_days': SEPARATION // DAY,
            'counts': dict(sorted((counts or {}).items()))}
