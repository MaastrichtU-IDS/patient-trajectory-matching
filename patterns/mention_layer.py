"""A mention layer as the synthetic converter's source of letter mentions (E1a), as a wrapper.

The synthetic converter (`synthetic_ingest.py`) reads each letter's mentions from the cohort's own annotations. This
wrapper lets a *layer* supply them instead: a document with one entry per note, holding the mentions found in that
note's text (by an extractor, or, for the identity test, the cohort's own annotations exported as a layer by
`tools/e1_gold_layer.py`). With a layer, the wrapper

1. checks the layer against the cohort and refuses by name (`LayerRefused`, codes below) before anything is converted;
2. puts the layer's mentions in place of each note's own, keeping only the five fields the converter reads (`span`,
   `text`, `concept`, `assertion`, `experiencer`), in the layer's order (the converter names events `#m<i>` by list
   index); notes are matched by (patient_id, source, record_id), never by (source, record_id) alone;
3. calls `synthetic_mentions` (D30 timing, or `normalised_v1`, which recomputes the day range from the note's text and
   the mention's span: the layer carries no range the store trusts);
4. adds `mention_source` to the provenance, so the snapshot's input digest and identity move if and only if the layer
   does.

With no layer every function is `synthetic_mentions`' own, byte for byte.

The layer, `schemas/mention-layer-1.0.schema.json`: `schema`, `header` (`kind` gold or extracted, `extractor` (name,
version, code and lexicon sha256; null for gold), `notes_sha256` (the digest of the cohort's notes it was made for),
`note_count`, `mention_count`, `duplicate_mentions`), `notes` (one per note of the cohort: `patient_id`, `source`,
`record_id`, `text_sha256`, `annotations`) and `layer_sha256` (the digest of everything else). Offsets are Unicode code
points (Python `str` indices). A mention may also carry fields the schema lists as optional (for evaluation, today
`time_expression` and `historical`); they are type-checked and carried in the layer and its digest, and never reach the
converter. `duplicate_mentions` counts a mention that repeats an earlier one of the same note in all five converter
fields (reported, not refused: E1b decides).

Canonical JSON, for every digest here: `json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False,
allow_nan=False)` encoded as UTF-8. That is Python's own form, not RFC 8785 (JCS): integers and strings only appear in a
layer, so the two differ in no layer this module accepts, but a producer in another language has to match this form.
`layer_sha256` is the sha256 of the canonical JSON of the document without that field. NaN and infinities are refused.

Refusals (`LayerRefused.code`), in the order checked; the first to fail names the refusal:
  MENTION_LAYER_BAD_FIELD         1. the layer is not an object, or its `layer_sha256` is not a string, or it is not JSON
                                  (NaN); then, after the digest, 3. a shape failure: a schema failure, a field outside
                                  its enum, a span that is not [start, end) with start < end, a repeated note, counts
                                  (`note_count`, `mention_count`, `duplicate_mentions`) that are not integers equal to
                                  the notes', a non-hex digest
  MENTION_LAYER_DIGEST            2. the body does not hash to `layer_sha256`
  MENTION_LAYER_TEXT_MISMATCH     4. exactly one note differs, and it is one whose text is not the text the layer was
                                  made from
  MENTION_LAYER_INCOMPLETE        4. exactly one note differs, and it is a note of the cohort with no entry
  MENTION_LAYER_EXTRA_NOTE        4. exactly one note differs, and it is an entry that is not a note of the cohort
  MENTION_LAYER_COHORT_MISMATCH   4. more than one note differs, or the notes digest does (counts are in the detail)
  MENTION_LAYER_SPAN_MISMATCH     5. a mention's `text` is not `note_text[span]`
  MENTION_LAYER_UNKNOWN_CONCEPT   5. a mention's concept is not in the cohort's catalogue
Which of these a JSON-schema validator can also express is listed in the schema's description (span order, repeated
notes and the counts are module-only).

What a cohort gives this module: the notes' patient id, source, record id, text, language, dates, and the concept
catalogue's ids (to refuse an unknown concept), and the patient's birth date. `note_projection` is exactly what an
extractor may see (the catalogue is not in it; an extractor takes the concept catalogue as a separate input). It does
not read the generator's truth, its data-quality cases, a record's or mention's truth link, or a record's own mentions.
The source test (an AST tripwire) and the behavioural tests (the output is unchanged when those are deleted) check this;
the behavioural ones are the guarantee. No build, benchmark or page module imports this module.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import synthetic_ingest as si
from . import synthetic_mentions as sm
from ._resources import ROOT

SCHEMA_ID = 'mention-layer-1.0'
SCHEMA_FILE = 'schemas/mention-layer-1.0.schema.json'
KINDS = ('gold', 'extracted')
ASSERTIONS = ('present', 'absent', 'hypothetical', 'possible')
EXPERIENCERS = ('patient', 'family')
CONVERTER_FIELDS = ('span', 'text', 'concept', 'assertion', 'experiencer')
EXTRACTOR_FIELDS = ('name', 'version', 'code_sha256', 'lexicon_sha256')
EXTRACTOR_DIGESTS = ('code_sha256', 'lexicon_sha256')
HEADER_FIELDS = ('kind', 'extractor', 'notes_sha256', 'note_count', 'mention_count', 'duplicate_mentions')
NOTE_FIELDS = ('patient_id', 'source', 'record_id', 'text_sha256', 'annotations')
TOP_FIELDS = ('schema', 'header', 'notes', 'layer_sha256')
PROJECTED_NOTE_FIELDS = ('record_id', 'source', 'language', 'text', 'occurred', 'recorded_at')
MODULE = 'patterns/mention_layer.py'
CODES = ('MENTION_LAYER_BAD_FIELD', 'MENTION_LAYER_DIGEST', 'MENTION_LAYER_TEXT_MISMATCH', 'MENTION_LAYER_INCOMPLETE',
         'MENTION_LAYER_EXTRA_NOTE', 'MENTION_LAYER_COHORT_MISMATCH', 'MENTION_LAYER_SPAN_MISMATCH',
         'MENTION_LAYER_UNKNOWN_CONCEPT')
_HERE = Path(__file__).resolve().parent
_JSON_TYPES = {'string': str, 'boolean': bool}


class LayerRefused(ValueError):
    """A layer refused by name: `code` is one of `CODES`; the message is `code:detail`."""

    def __init__(self, code, detail):
        super().__init__(f'{code}:{detail}')
        self.code = code


def _bad(detail):
    return LayerRefused('MENTION_LAYER_BAD_FIELD', detail)


def canonical(value):
    """Canonical JSON bytes (see the module docstring): sorted keys, no spaces, non-ASCII kept, NaN refused."""
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=False, allow_nan=False).encode('utf-8')


def sha256(data):
    return hashlib.sha256(data).hexdigest()


def module_sha256():
    return sha256((_HERE / Path(MODULE).name).read_bytes())


def pick(obj, fields, strict=True):
    """{field: obj[field]} for each field, in order; with `strict` a missing one is a `KeyError`, else it is left out.
    The one place the module copies named fields out of a record or a mention."""
    return {k: obj[k] for k in fields if strict or k in obj}


# The cohort's notes, as far as the layer may know them.

def cohort_notes(cohort):
    """{(patient_id, source, record_id): the note} for every note of the cohort (the converter's mention kinds). Two notes
    with the same key are refused (`ValueError`, `DUPLICATE_NOTE_KEY:...`: a cohort problem, not a layer's, so it is not
    a `LayerRefused` code): a layer could not say which one it meant."""
    out = {}
    for patient in cohort['patients']:
        for record in patient['records']:
            if record['kind'] in si.MENTION_KINDS:
                key = (patient['patient_id'], record['source'], record['record_id'])
                if key in out:
                    raise ValueError(f"DUPLICATE_NOTE_KEY:{'/'.join(key)}")
                out[key] = record
    return out


def notes_digest(keys_and_text_hashes):
    """The digest of sorted (patient_id, source, record_id, sha256(text)) rows."""
    return sha256(canonical(sorted(list(k) + [h] for k, h in keys_and_text_hashes)))


def cohort_notes_sha256(cohort):
    return notes_digest((k, sha256(r['text'].encode('utf-8'))) for k, r in cohort_notes(cohort).items())


def note_projection(cohort):
    """The only input an extractor may take from a cohort: for each patient (in id order) the birth date and each note
    (by source and record id) as `PROJECTED_NOTE_FIELDS`. Nothing else of a record, no annotation, no truth."""
    patients = []
    for patient in sorted(cohort['patients'], key=lambda p: p['patient_id']):
        notes = sorted((r for r in patient['records'] if r['kind'] in si.MENTION_KINDS),
                       key=lambda r: (r['source'], r['record_id']))
        patients.append({'patient_id': patient['patient_id'], 'birth_date': patient['birth_date'],
                         'notes': [pick(r, PROJECTED_NOTE_FIELDS) for r in notes]})
    return {'notes_sha256': cohort_notes_sha256(cohort), 'patients': patients}


# Building and sealing a layer.

def duplicates(annotations):
    """How many mentions of one note repeat an earlier one in all five converter fields."""
    seen, count = set(), 0
    for m in annotations:
        row = canonical(pick(m, CONVERTER_FIELDS, strict=False))
        count += row in seen
        seen.add(row)
    return count


def layer_digest(layer):
    return sha256(canonical({k: layer[k] for k in layer if k != 'layer_sha256'}))


def seal(layer):
    """`layer` with its `layer_sha256` set to the digest of the rest."""
    body = {k: v for k, v in layer.items() if k != 'layer_sha256'}
    return {**body, 'layer_sha256': layer_digest(body)}


def build_layer(cohort, annotations, kind, extractor=None):
    """A sealed layer for `cohort`: `annotations` is {(patient_id, source, record_id): [mention, ...]} for every note.
    A note missing from it is a `KeyError`; the layer is not checked here (`check_layer` does that)."""
    notes, total, repeated = [], 0, 0
    for key, record in sorted(cohort_notes(cohort).items()):
        found = annotations[key]
        total += len(found)
        repeated += duplicates(found)
        notes.append({'patient_id': key[0], 'source': key[1], 'record_id': key[2],
                      'text_sha256': sha256(record['text'].encode('utf-8')), 'annotations': found})
    header = {'kind': kind, 'extractor': extractor, 'notes_sha256': cohort_notes_sha256(cohort),
              'note_count': len(notes), 'mention_count': total, 'duplicate_mentions': repeated}
    return seal({'schema': SCHEMA_ID, 'header': header, 'notes': notes})


# Checking a layer.

def _schema():
    return json.loads((ROOT / SCHEMA_FILE).read_text(encoding='utf-8'))


def optional_mention_fields():
    """{field: JSON type} of the mention fields the schema allows beyond the converter's five (evaluation only)."""
    props = _schema()['$defs']['mention']['properties']
    return {k: v['type'] for k, v in props.items() if k not in CONVERTER_FIELDS}


def _exact(obj, fields, where):
    if not isinstance(obj, dict):
        raise _bad(f'{where} is not an object')
    if set(obj) != set(fields):
        raise _bad(f'{where} has fields {sorted(obj)}, expected {sorted(fields)}')


def _is_sha256(v):
    return isinstance(v, str) and len(v) == 64 and set(v) <= set('0123456789abcdef')


def _is_int(v):
    return isinstance(v, int) and not isinstance(v, bool)


def _check_mention(m, where, optional):
    if not isinstance(m, dict):
        raise _bad(f'{where} is not an object')
    extra = set(m) - set(CONVERTER_FIELDS) - set(optional)
    missing = set(CONVERTER_FIELDS) - set(m)
    if extra or missing:
        raise _bad(f'{where} fields: extra {sorted(extra)}, missing {sorted(missing)}')
    span = m['span']
    if not (isinstance(span, list) and len(span) == 2 and all(_is_int(x) for x in span) and 0 <= span[0] < span[1]):
        raise _bad(f'{where} span {span!r} is not [start, end) with 0 <= start < end')
    for key in ('text', 'concept'):
        if not isinstance(m[key], str) or not m[key]:
            raise _bad(f'{where} {key} is not a non-empty string')
    if m['assertion'] not in ASSERTIONS:
        raise _bad(f"{where} assertion {m['assertion']!r} not in {list(ASSERTIONS)}")
    if m['experiencer'] not in EXPERIENCERS:
        raise _bad(f"{where} experiencer {m['experiencer']!r} not in {list(EXPERIENCERS)}")
    for key, value in pick(m, optional, strict=False).items():
        if not isinstance(value, _JSON_TYPES[optional[key]]):
            raise _bad(f'{where} {key} is not a {optional[key]}')


def check_structure(layer):
    """Refuse (`MENTION_LAYER_BAD_FIELD`) a layer that is not the schema's shape. Returns the layer."""
    _exact(layer, TOP_FIELDS, 'layer')
    if layer['schema'] != SCHEMA_ID:
        raise _bad(f"schema {layer['schema']!r} is not {SCHEMA_ID}")
    header = layer['header']
    _exact(header, HEADER_FIELDS, 'header')
    if header['kind'] not in KINDS:
        raise _bad(f"header kind {header['kind']!r} not in {list(KINDS)}")
    extractor = header['extractor']
    if (header['kind'] == 'gold') != (extractor is None):
        raise _bad('header extractor must be null for a gold layer and an object otherwise')
    if extractor is not None:
        _exact(extractor, EXTRACTOR_FIELDS, 'extractor')
        for k in ('name', 'version'):
            if not isinstance(extractor[k], str) or not extractor[k]:
                raise _bad(f'extractor {k} is not a non-empty string')
        for k, text in pick(extractor, EXTRACTOR_DIGESTS).items():
            if not _is_sha256(text):
                raise _bad(f'extractor {k} is not a lowercase hex sha256')
    for k, text in (('notes_sha256', header['notes_sha256']), ('layer_sha256', layer['layer_sha256'])):
        if not _is_sha256(text):
            raise _bad(f'{k} is not a lowercase hex sha256')
    notes = layer['notes']
    if not isinstance(notes, list):
        raise _bad('notes is not a list')
    optional = optional_mention_fields()
    seen, total, repeated = set(), 0, 0
    for i, entry in enumerate(notes):
        where = f'notes[{i}]'
        _exact(entry, NOTE_FIELDS, where)
        for k in ('patient_id', 'source', 'record_id'):
            if not isinstance(entry[k], str) or not entry[k]:
                raise _bad(f'{where} {k} is not a non-empty string')
        if not _is_sha256(entry['text_sha256']):
            raise _bad(f'{where} text_sha256 is not a lowercase hex sha256')
        key = (entry['patient_id'], entry['source'], entry['record_id'])
        if key in seen:
            raise _bad(f'{where} repeats note {"/".join(key)}')
        seen.add(key)
        if not isinstance(entry['annotations'], list):
            raise _bad(f'{where} annotations is not a list')
        for j, m in enumerate(entry['annotations']):
            _check_mention(m, f'{where}.annotations[{j}]', optional)
        total += len(entry['annotations'])
        repeated += duplicates(entry['annotations'])
    for name, value in (('note_count', len(notes)), ('mention_count', total), ('duplicate_mentions', repeated)):
        if not _is_int(header[name]) or header[name] != value:
            raise _bad(f'header {name} {header[name]!r} is not the integer {value}')
    return layer


def check_layer(cohort, layer):
    """Refuse a layer that is not valid for `cohort`, by name; return it unchanged otherwise. The order is the module
    docstring's: object and digest string, digest, shape, the notes (one differing note is named), the cohort binding,
    then each mention."""
    if not isinstance(layer, dict) or not isinstance(layer.get('layer_sha256'), str):
        raise _bad('layer is not an object with a layer_sha256 string')
    try:
        digest = layer_digest(layer)
    except (TypeError, ValueError) as err:
        raise _bad(f'layer is not canonical JSON: {err}')
    if digest != layer['layer_sha256']:
        raise LayerRefused('MENTION_LAYER_DIGEST', f"body hashes to {digest}, layer_sha256 is {layer['layer_sha256']}")
    check_structure(layer)
    notes = cohort_notes(cohort)
    entries = {(e['patient_id'], e['source'], e['record_id']): e for e in layer['notes']}
    changed = sorted(k for k in entries.keys() & notes.keys()
                     if entries[k]['text_sha256'] != sha256(notes[k]['text'].encode('utf-8')))
    missing, extra = sorted(notes.keys() - entries.keys()), sorted(entries.keys() - notes.keys())
    if len(changed) + len(missing) + len(extra) == 1:
        label = lambda k: '/'.join(k)  # noqa: E731
        if changed:
            raise LayerRefused('MENTION_LAYER_TEXT_MISMATCH', f'note {label(changed[0])} is not the text the layer was made from')
        if missing:
            raise LayerRefused('MENTION_LAYER_INCOMPLETE', f'note {label(missing[0])} has no entry')
        raise LayerRefused('MENTION_LAYER_EXTRA_NOTE', f'entry {label(extra[0])} is not a note of the cohort')
    if len(changed) + len(missing) + len(extra) or layer['header']['notes_sha256'] != cohort_notes_sha256(cohort) \
            or layer['header']['notes_sha256'] != notes_digest((k, e['text_sha256']) for k, e in entries.items()):
        raise LayerRefused('MENTION_LAYER_COHORT_MISMATCH',
                           f'{len(changed)} notes changed, {len(missing)} without an entry, {len(extra)} not in the '
                           'cohort, or the notes digest differs')
    concepts = cohort['concepts']
    for key in sorted(entries):
        text = notes[key]['text']
        for i, m in enumerate(entries[key]['annotations']):
            where = f'{"/".join(key)}#{i}'
            lo, hi = m['span']
            if hi > len(text) or text[lo:hi] != m['text']:
                raise LayerRefused('MENTION_LAYER_SPAN_MISMATCH', f'{where}: {m["text"]!r} is not the note text at {m["span"]}')
            if m['concept'] not in concepts:
                raise LayerRefused('MENTION_LAYER_UNKNOWN_CONCEPT', f'{where}: {m["concept"]!r} is not in the catalogue')
    return layer


def _no_constant(name):
    raise ValueError(f'{name} is not allowed in a layer')


def load_layer(path):
    """The layer file as a dict (`MENTION_LAYER_BAD_FIELD` if it is not JSON, or holds NaN or an infinity); not yet
    checked against a cohort."""
    try:
        return json.loads(Path(path).read_text(encoding='utf-8'), parse_constant=_no_constant)
    except (OSError, ValueError) as err:
        raise _bad(f'{path} is not a readable JSON file: {err}')


def layer_mentions(cohort, layer):
    """{(patient_id, source, record_id): the converter's five fields for each mention}, after `check_layer`."""
    check_layer(cohort, layer)
    return {(e['patient_id'], e['source'], e['record_id']): [pick(m, CONVERTER_FIELDS) for m in e['annotations']]
            for e in layer['notes']}


def with_layer(cohort, layer):
    """A copy of the cohort's patients (the cohort itself is not changed) whose notes hold the layer's mentions."""
    found = layer_mentions(cohort, layer)
    patients = []
    for patient in cohort['patients']:
        records = [{**r, 'mentions': found[(patient['patient_id'], r['source'], r['record_id'])]}
                   if r['kind'] in si.MENTION_KINDS else r for r in patient['records']]
        patients.append({**patient, 'records': records})
    return {**cohort, 'patients': patients}


# The converter's functions, with an optional layer.

def convert_patient(patient, codes, mention_time='at_or_before_letter', series=False, base=si, counts=None):
    """`synthetic_mentions.convert_patient`, unchanged. A layer applies to a whole cohort (`with_layer`), so a single
    patient is converted from the cohort it was substituted into."""
    return sm.convert_patient(patient, codes, mention_time, series, base, counts)


def iter_patients(cohort, skipped=None, mention_time='at_or_before_letter', series=False, base=si, counts=None,
                  layer=None):
    """`synthetic_mentions.iter_patients`, over the cohort whose notes hold the layer's mentions when there is a layer."""
    if layer is None:
        return sm.iter_patients(cohort, skipped, mention_time, series, base, counts)
    return sm.iter_patients(with_layer(cohort, layer), skipped, mention_time, series, base, counts)


def mention_source(layer):
    """The provenance entry that names where the mentions came from."""
    header = layer['header']
    return {'kind': header['kind'], 'layer_sha256': layer['layer_sha256'], 'notes_sha256': header['notes_sha256'],
            'extractor': header['extractor'], 'module': {MODULE: module_sha256()}}


def synthetic_provenance(cohort, skipped, mention_time='at_or_before_letter', series=False, base=si, counts=None,
                         layer=None):
    """`synthetic_mentions.synthetic_provenance`, and with a layer a `mention_source` entry. The layer is checked
    against the cohort again here, so a provenance never names a layer that was not valid for it."""
    out = sm.synthetic_provenance(cohort, skipped, mention_time, series, base, counts)
    if layer is None:
        return out
    check_layer(cohort, layer)
    return {**out, 'mention_source': mention_source(layer)}


def synthetic_ingest(cohort, mention_time='at_or_before_letter', series=False, base=si, layer=None):
    """The whole cohort as an ingest document (profile execution-store-ingest-2.0)."""
    if layer is None:
        return sm.synthetic_ingest(cohort, mention_time, series, base)
    header = si.synthetic_header(cohort)
    skipped, counts = {}, {}
    patients = list(iter_patients(cohort, skipped, mention_time, series, base, counts, layer))
    return {**header, 'provenance': synthetic_provenance(cohort, skipped, mention_time, series, base, counts, layer),
            'patients': patients}
