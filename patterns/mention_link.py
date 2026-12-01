"""Letter mentions linked to the patient's coded records, and timed by the link: the option `linked_v1` (E3a), as a wrapper.

A letter mention is one point event (`#m<i>`) whose start is a range (D30's, or `normalised_v1`'s). The patient's coded
records say more about the same happening: a medication order carries the day the course started, a diagnosis record
the day of diagnosis. The store's contract for a mention is that its start holds the day of its truth event, which for a
medication is the course's start and for a diagnosis the day of diagnosis (D30, E0b). So a mention linked to the one
coded event it restates can be narrowed to that event's start, and stays sound if the link is right.

This wrapper applies after the converter, `synthetic_mentions` (D30 or `normalised_v1`) and `mention_layer` (a layer or
none), and edits none of them. With `link=None` every function is `mention_layer`'s own, byte for byte.

**Rule `linked_v1`.** For each present mention about the patient (an event of kind `mention`) with concept c, converted
range M and letter L:

1. *Candidates.* Coded events of the concept's catalogue kind (`TARGETS`) whose start meets M. A medication or diagnosis
   needs the *same* concept. A phenotype or gene takes the same concept if there is one, else a concept that is an
   ancestor or a descendant. A mention in a *medication section* (below) also needs an exposure open at L: no end, or
   an end whose latest bound is not before L's earliest.
2. *One happening.* A medication links if exactly one exposure remains. Any other kind links if the candidates' starts
   meet pairwise and their concepts are compatible (the generator's EHR, registry and OMIM records of one diagnosis do).
   More than one happening is *ambiguous*, none is *NIL*; both keep M and are counted, never guessed.
3. *Timing.* Only a medication or a diagnosis is timed: M' = M intersect the hull of the candidates' starts, or M when
   that is empty (`fallback_disjoint`). A phenotype or gene link is recorded and not timed: phenotypes recur (a free-text
   episode beside a coded one of the same concept), and a genetic result is timed by its sample, which is not always the
   day of its test. A linked mention's evidence gains `link` (rule, target event ids, candidate count, concept tier,
   timed); no event is added or removed. Dispensings are not targets.

**Medication sections** are recognised only by the `medications` section rules of medspaCy's pinned English section
patterns (`tools/extraction/data/medspacy/en_section_patterns.json`, MIT, read here by path, not edited): a header
literal, matched case-insensitively as whole words, in the mention's sentence before the span. This project adds no cue
of its own. Which header literals match, and how many mentions they mark, is counted (`section_<literal>`), because the
generator's own wording ("Current medication:") may or may not be among them.

Why a wrapper (D38's, E0b's and E1a's precedent): the converter and its wrappers stay byte-identical, so no committed
report that binds them goes stale and the kept builds stay reusable (D34). No build loads this module.

Nothing here reads the generator's truth, its data-quality cases, a record's or mention's truth link or the mention
annotations. It reads the converted events, the note texts (the projection a source gives) and the concept catalogue's
kind and closure. A test checks the source (an AST tripwire) and the behaviour (the output is unchanged when those are
deleted and the records are shuffled).
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import re

from . import mention_layer as ml
from . import synthetic_ingest as si
from ._resources import ROOT

LINKED = 'linked_v1'
LINKS = (None, LINKED)
RULE_TEXT = ('linked_v1: a letter mention is linked to the one coded event of the same concept whose start meets its '
             'range (a medication: exactly one order, open at the letter if it stands in a medspaCy medication section; '
             'a diagnosis: records whose starts meet pairwise); a linked medication or diagnosis is timed to its range '
             'intersected with the hull of the linked starts, a phenotype or gene link is recorded and not timed; '
             'ambiguous and unlinked mentions keep their range')
MODULE = 'patterns/mention_link.py'
SECTION_FILE = 'tools/extraction/data/medspacy/en_section_patterns.json'
SECTION_CATEGORY = 'medications'
TARGETS = {'medication': ('medication_exposure',),
           'diagnosis': ('condition', 'registry_entry', 'interpretation'),
           'phenotype': ('condition', 'registry_entry', 'interpretation', 'procedure'),
           'gene': ('genetic_result',)}
TIMED = ('medication', 'diagnosis')
EQUAL_ONLY = ('medication', 'diagnosis')
STATUSES = ('linked', 'ambiguous', 'nil', 'unsupported')
# Planted defects for E3a's rule 6 (None in every real run). `wrong_target`: each linked mention takes the first event of
# the same catalogue kind but another concept whose start meets its range (the negative control); `gene_timed`: gene
# links are timed too; `all_kinds`: phenotype links are timed; `no_open_filter`: a medication section's open-at-the-letter
# filter is not applied; `nearest_not_unique`: an ambiguous mention takes the nearest candidate (the page's tie rule);
# `ancestor_tier_timed`: a medication or diagnosis may link and be timed through an ancestor or descendant concept.
_DEFECT = None
DEFECTS = ('wrong_target', 'gene_timed', 'all_kinds', 'no_open_filter', 'nearest_not_unique', 'ancestor_tier_timed')
RULED_DEFECTS = ('wrong_target', 'gene_timed')
_HERE = Path(__file__).resolve().parent
_SENTENCE_END = re.compile(r'[.!?](?=\s)|\n')


def module_sha256():
    return hashlib.sha256((_HERE / Path(MODULE).name).read_bytes()).hexdigest()


def section_literals():
    """The header literals of the `medications` rules of medspaCy's pinned section patterns, in file order, each once."""
    rules = json.loads((ROOT / SECTION_FILE).read_text(encoding='utf-8'))['section_rules']
    out = []
    for rule in rules:
        if rule['category'] == SECTION_CATEGORY and rule['literal'] not in out:
            out.append(rule['literal'])
    return out


def _header_patterns():
    return [(lit, re.compile(r'(?<!\w)' + r'\s+'.join(re.escape(w) for w in lit.split()) + r'(?!\w)', re.IGNORECASE))
            for lit in section_literals()]


_PATTERNS = _header_patterns()


def section_headers(text, start):
    """The medication-section literals that stand in the sentence of position `start`, before it."""
    ends = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    head = text[(ends[-1] if ends else 0):start]
    return [lit for lit, pattern in _PATTERNS if pattern.search(head)]


def section_provenance():
    path = ROOT / SECTION_FILE
    return {'file': SECTION_FILE, 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(), 'category': SECTION_CATEGORY,
            'literals': section_literals()}


def meets(a, b):
    return a[0] <= b[1] and b[0] <= a[1]


def note_texts(patient):
    """{(source, record_id): text} for the patient's letters: the one thing read from a record."""
    return {(r['source'], r['record_id']): r['text'] for r in patient['records'] if r['kind'] in si.MENTION_KINDS}


def _compatible(a, b, ancestors):
    return a == b or a in ancestors.get(b, ()) or b in ancestors.get(a, ())


def _open_at(event, letter_lo):
    end = event.get('end')
    return end is None or end[1] is None or end[1] >= letter_lo


def _one_happening(kind, tier, ancestors):
    if kind == 'medication':
        return len(tier) == 1
    return all(meets(a['start'], b['start']) and _compatible(a['concepts'][0], b['concepts'][0], ancestors)
               for a in tier for b in tier)


def _wrong_target(event, ckind, concept, events, catalogue):
    """The planted `wrong_target`: the first event of the catalogue kind's target kinds whose concept is another concept
    of the same catalogue kind and whose start meets the mention's range."""
    other = sorted((e for e in events if e['kind'] in TARGETS[ckind] and e['concepts'][0] != concept
                    and catalogue.get(e['concepts'][0], {}).get('kind') == ckind and meets(e['start'], event['start'])),
                   key=lambda e: (e['concepts'][0], e['event_id']))
    return other[:1]


def decide(event, texts, events, catalogue, ancestors):
    """The linker's decision for one mention event: a dict with `status` (`STATUSES`), `kind` (the concept's catalogue
    kind), `reason` for a non-link, `targets` (event ids), `tier`, `timed`, `start` (the range after timing), `before`
    (M) and `section` (header literals found). Reads the event, the letter's text, the patient's coded events and the
    catalogue."""
    concept = event['concepts'][0]
    ckind = catalogue.get(concept, {}).get('kind')
    base = {'event_id': event['event_id'], 'kind': ckind, 'before': event['start'], 'start': event['start'],
            'targets': [], 'tier': None, 'timed': False, 'section': []}
    if ckind not in TARGETS:
        return {**base, 'status': 'unsupported', 'reason': 'concept_kind'}
    ev = event['evidence']
    rng = event['start']
    candidates = [e for e in events if e['kind'] in TARGETS[ckind] and meets(e['start'], rng)
                  and (e['concepts'][0] == concept or _compatible(e['concepts'][0], concept, ancestors))]
    section = []
    if ckind == 'medication':
        section = section_headers(texts[(ev['source'], ev['record_id'])], ev['mention']['span'][0])
        if section and _DEFECT != 'no_open_filter':
            letter_lo = si.micros(ev['occurred']['earliest'])
            candidates = [e for e in candidates if _open_at(e, letter_lo)]
    base['section'] = section
    equal = [e for e in candidates if e['concepts'][0] == concept]
    wide = ckind not in EQUAL_ONLY or _DEFECT == 'ancestor_tier_timed'
    tier = equal if equal or not wide else candidates
    if not tier:
        reason = 'compatible_only' if candidates else 'no_candidate'
        return {**base, 'status': 'nil', 'reason': reason}
    base['tier'] = 'equal' if equal else 'compatible'
    if not _one_happening(ckind, tier, ancestors):
        if _DEFECT != 'nearest_not_unique':
            return {**base, 'status': 'ambiguous', 'reason': 'several_happenings', 'candidates': len(tier),
                    'candidate_ids': [e['event_id'] for e in tier]}
        mid = (rng[0] + rng[1]) / 2
        tier = [min(tier, key=lambda e: (abs((e['start'][0] + e['start'][1]) / 2 - mid), e['event_id']))]
    if _DEFECT == 'wrong_target' and ckind in TIMED:
        tier = _wrong_target(event, ckind, concept, events, catalogue) or tier
    out = {**base, 'status': 'linked', 'targets': [e['event_id'] for e in tier], 'candidates': len(tier)}
    timed = ckind in TIMED or (ckind == 'gene' and _DEFECT == 'gene_timed') or (
        ckind == 'phenotype' and _DEFECT == 'all_kinds')
    if timed:
        lo = max(rng[0], min(e['start'][0] for e in tier))
        hi = min(rng[1], max(e['start'][1] for e in tier))
        if lo <= hi:
            out.update(timed=True, start=[lo, hi])
        else:
            out['reason'] = 'fallback_disjoint'
    return out


def decisions(patient, converted, catalogue, ancestors):
    """`decide` for each mention event of a converted patient, in event order."""
    texts = note_texts(patient)
    return [decide(e, texts, converted['events'], catalogue, ancestors) for e in converted['events']
            if e['kind'] == 'mention']


def link_patient(patient, converted, catalogue, ancestors, rule=LINKED, counts=None):
    """The converted patient with each linked mention's evidence gaining `link` and, for a medication or a diagnosis,
    its start narrowed. `counts` accumulates, per mention, `<status>_<catalogue kind>`, `timed_<kind>`,
    `<reason>` for a non-link or a disjoint fallback, `tier_compatible_<kind>` and `section_<literal>`."""
    if rule != LINKED:
        raise ValueError(f'UNKNOWN_LINK_RULE:{rule}')
    counts = {} if counts is None else counts

    def count(key):
        counts[key] = counts.get(key, 0) + 1
    found = {d['event_id']: d for d in decisions(patient, converted, catalogue, ancestors)}
    events = []
    for event in converted['events']:
        d = found.get(event['event_id']) if event['kind'] == 'mention' else None
        if d is None:
            events.append(event)
            continue
        count(f"{d['status']}_{d['kind']}")
        for lit in d['section']:
            count(f'section_{lit}')
        if d['status'] != 'linked':
            count(f"{d['status']}_{d['reason']}")
            events.append(event)
            continue
        if d.get('reason'):
            count(d['reason'])
        if d['tier'] == 'compatible':
            count(f"tier_compatible_{d['kind']}")
        if d['timed']:
            count(f"timed_{d['kind']}")
        link = {'rule': rule, 'targets': d['targets'], 'candidates': d['candidates'], 'tier': d['tier'],
                'timed': d['timed']}
        events.append({**event, 'start': d['start'], 'evidence': {**event['evidence'], 'link': link}})
    return {**converted, 'events': events}


def convert_patient(patient, codes, mention_time='at_or_before_letter', series=False, base=si, counts=None,
                    link=None, link_counts=None, catalogue=None, ancestors=None):
    """`mention_layer.convert_patient`, with each mention linked under `link='linked_v1'` (it needs the concept
    `catalogue` and its `ancestors`); with `link=None` its output, unchanged."""
    out, skipped = ml.convert_patient(patient, codes, mention_time, series, base, counts)
    if link is None:
        return out, skipped
    if catalogue is None or ancestors is None:
        raise ValueError('LINK_NEEDS_CATALOGUE')
    return link_patient(patient, out, catalogue, ancestors, link, link_counts), skipped


def iter_patients(cohort, skipped=None, mention_time='at_or_before_letter', series=False, base=si, counts=None,
                  layer=None, link=None, link_counts=None):
    """`mention_layer.iter_patients`, each patient's mentions then linked under `link`."""
    if link is None:
        yield from ml.iter_patients(cohort, skipped, mention_time, series, base, counts, layer)
        return
    catalogue = cohort['concepts']
    ancestors = si.ancestor_closure(catalogue)
    patients = sorted(cohort['patients'], key=lambda p: p['patient_id'])
    for patient, converted in zip(patients, ml.iter_patients(cohort, skipped, mention_time, series, base, counts, layer)):
        yield link_patient(patient, converted, catalogue, ancestors, link, link_counts)


def mention_link(link_counts):
    """The provenance entry for a linked build: the rule, the module and the section rules' digests, the counts."""
    return {'rule': RULE_TEXT, 'module': {MODULE: module_sha256()}, 'section_patterns': section_provenance(),
            'counts': dict(sorted((link_counts or {}).items()))}


def synthetic_provenance(cohort, skipped, mention_time='at_or_before_letter', series=False, base=si, counts=None,
                         layer=None, link=None, link_counts=None):
    """`mention_layer.synthetic_provenance`, and under `link` a `mention_link` entry."""
    out = ml.synthetic_provenance(cohort, skipped, mention_time, series, base, counts, layer)
    if link is None:
        return out
    return {**out, 'mention_link': mention_link(link_counts)}


def synthetic_ingest(cohort, mention_time='at_or_before_letter', series=False, base=si, layer=None, link=None):
    """The whole cohort as an ingest document (profile execution-store-ingest-2.0)."""
    if link is None:
        return ml.synthetic_ingest(cohort, mention_time, series, base, layer)
    header = si.synthetic_header(cohort)
    skipped, counts, link_counts = {}, {}, {}
    patients = list(iter_patients(cohort, skipped, mention_time, series, base, counts, layer, link, link_counts))
    return {**header, 'provenance': synthetic_provenance(cohort, skipped, mention_time, series, base, counts, layer,
                                                         link, link_counts),
            'patients': patients}
