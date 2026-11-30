"""The rule-based mention extractor (E1b): concept matching, ConText assertion and experiencer, sections.

`extract_projection(projection)` takes what `patterns.mention_layer.note_projection(cohort)` returns and nothing else, and
returns `{(patient_id, source, record_id): [mention, ...]}` for `mention_layer.build_layer`. A mention is
`{span, text, concept, assertion, experiencer, historical}`: span as Unicode code points, `text` the note's text at the
span. The extractor does not read a time expression: `normalised_v1` recomputes timing from the text and span, so the
layer carries none.

Deterministic: no clock, no randomness, no network; sorted iteration. The same projection and data files give a
byte-identical layer. `header()` names the extractor for the layer: the sha256 of this package's code and of every data
file (lexicon, project additions, medspaCy rule files).

The data files:
- `data/lexicon.json`: terms from pinned external releases and the cohort's concept catalogue (`tools/build_lexicon.py`);
- `data/operational_additions.json`: the non-lexical pieces the engine needs (triggers, section headers), each with a reason;
- `data/blind_additions.json`: order, test and referral context triggers written by an agent with no access to the project's
  data, frozen before any figure; read by the ruled extractor (provenance block inside);
- `data/informed_additions.json`: lexical terms written after seeing the probe cohorts' gold surface forms; read only when
  `Extractor(informed=True)` (the reported arm `extractor_plus_informed`), never by the ruled extractor;
- `data/medspacy/`: medspaCy 1.3.1's English and Dutch ConText rules and English section patterns (MIT).

This package never opens or imports the generator, and reads no truth, quality case, truth link or annotation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from . import context as cx
from .lexicon import Matcher
from .textproc import fold_token, sentence_ids, tokens

HERE = Path(__file__).resolve().parent
DATA = HERE / 'data'
VERSION = '1.0'
DATA_FILES = ('data/lexicon.json', 'data/operational_additions.json', 'data/blind_additions.json',
              'data/medspacy/en_context_rules.json',
              'data/medspacy/nl_context_rules.json', 'data/medspacy/en_section_patterns.json')
INFORMED_FILE = 'data/informed_additions.json'
BLIND_FILE = 'data/blind_additions.json'
NAMES = {False: 'ptm-rule-extractor', True: 'ptm-rule-extractor+informed'}
MENTION_FIELDS = ('span', 'text', 'concept', 'assertion', 'experiencer', 'historical')


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def code_sha256():
    """The digest of this package's Python files (name and content, in name order)."""
    h = hashlib.sha256()
    for path in sorted(HERE.glob('*.py')):
        h.update(path.name.encode() + b'\0' + path.read_bytes() + b'\0')
    return h.hexdigest()


def lexicon_sha256(informed=False):
    """The digest of every data file the extractor reads (path and digest, in order); `informed` adds the informed
    additions, which the ruled extractor never reads."""
    h = hashlib.sha256()
    for rel in DATA_FILES + ((INFORMED_FILE,) if informed else ()):
        h.update(rel.encode() + b'\0' + _sha(HERE / rel).encode() + b'\0')
    return h.hexdigest()


def header(informed=False):
    return {'name': NAMES[informed], 'version': VERSION, 'code_sha256': code_sha256(),
            'lexicon_sha256': lexicon_sha256(informed)}


def _load(rel):
    return json.loads((HERE / rel).read_text(encoding='utf-8'))


class Extractor:
    def __init__(self, lexicon=None, operational=None, informed=None, blind=True):
        """The ruled extractor (no `informed`): the lexicon, the operational additions and medspaCy's rules. With
        `informed` (a loaded `informed_additions.json`, or True for the committed file) its terms, triggers and section
        headers are added: the arm `extractor_plus_informed`."""
        lexicon = _load('data/lexicon.json') if lexicon is None else lexicon
        additions = _load('data/operational_additions.json') if operational is None else operational
        if informed is True:
            informed = _load(INFORMED_FILE)
        self.informed = bool(informed)
        extra = informed or {}
        blind = _load(BLIND_FILE) if blind is True else (blind or None)
        additions = {'terms': list(additions.get('terms', [])) + list(extra.get('terms', [])),
                     'triggers': list(additions.get('triggers', [])) + list(extra.get('triggers', [])),
                     'sections': list(additions.get('sections', [])) + list(extra.get('sections', []))}
        self.matcher = Matcher(list(lexicon['terms']) + [{**t, 'source': 'project_additions'} for t in additions['terms']])
        self.rules = {}
        self.blind = bool(blind)
        self.skipped_rules = []  # medspaCy rules that use a spaCy feature this engine does not read (REGEX): named
        for lang, rel in (('en', 'data/medspacy/en_context_rules.json'), ('nl', 'data/medspacy/nl_context_rules.json')):
            self.rules[lang] = []
            for r in _load(rel)['context_rules']:
                try:
                    self.rules[lang].append(cx.compile_rule(r, lang, 'medspacy-1.3.1'))
                except cx.UnsupportedPattern:
                    self.skipped_rules.append(f"{lang}:{r['literal']}")
        # the blind order-context list (read by the ruled extractor): its triggers, and terminators of the same category
        for t in (blind or {}).get('triggers', []):
            rule = cx.compile_rule({k: t[k] for k in ('literal', 'category', 'direction')}, t['language'], 'blind_additions')
            self.rules.setdefault(t['language'], []).append(rule)
        for t in (blind or {}).get('terminators', []):
            rule = cx.compile_rule({'literal': t['literal'], 'category': 'HYPOTHETICAL', 'direction': 'TERMINATE'},
                                   t['language'], 'blind_additions')
            self.rules.setdefault(t['language'], []).append(rule)
        for t in additions['triggers']:
            rule = cx.compile_rule(t, t['lang'], 'project_additions')
            for lang in (['en', 'nl', 'fr'] if t['lang'] == 'any' else [t['lang']]):
                self.rules.setdefault(lang, []).append(rule)
        self.sections = {}
        base = [cx.compile_rule({**r, 'direction': 'FORWARD'}, 'en', 'medspacy-1.3.1')
                for r in _load('data/medspacy/en_section_patterns.json')['section_rules']]
        for lang in ('en', 'nl', 'fr'):
            self.sections[lang] = list(base) if lang == 'en' else []
        for s in additions['sections']:
            rule = cx.compile_rule({**s, 'direction': 'FORWARD'}, s['lang'], 'project_additions')
            for lang in (['en', 'nl', 'fr'] if s['lang'] == 'any' else [s['lang']]):
                self.sections[lang].append(rule)

    def extract_note(self, note):
        """The mentions of one projected note (`text`, `language`)."""
        text = note['text']
        toks = tokens(text)
        sids = sentence_ids(text, toks)
        keys = [fold_token(t[2]) for t in toks]
        lang = note['language'] if note['language'] in self.rules else 'en'
        triggers = cx.find_triggers(self.rules[lang], keys, sids)
        scoped = cx.scopes(triggers, sids, len(toks))
        sectioned = cx.sections(self.sections[lang], keys, sids)
        out = []
        for a, b, concept, how in self.matcher.match(toks):
            cats = {c for (lo, hi), c, _ in scoped if lo <= a and b <= hi}
            cats |= {cx.SECTION_CATEGORY[c] for (lo, hi), c, _ in sectioned if lo <= a and b <= hi
                     and c in cx.SECTION_CATEGORY}
            assertion, experiencer, historical = cx.modifiers(cats)
            span = [toks[a][0], toks[b - 1][1]]
            out.append({'span': span, 'text': text[span[0]:span[1]], 'concept': concept, 'assertion': assertion,
                        'experiencer': experiencer, 'historical': historical})
        return out


def extract_projection(projection, extractor=None):
    """{(patient_id, source, record_id): mentions} for every note of a note projection."""
    extractor = Extractor() if extractor is None else extractor
    out = {}
    for patient in projection['patients']:
        for note in patient['notes']:
            out[(patient['patient_id'], note['source'], note['record_id'])] = extractor.extract_note(note)
    return out
