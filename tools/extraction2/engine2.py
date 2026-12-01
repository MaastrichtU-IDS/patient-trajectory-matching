"""E1b2's extractor: the ruled E1b extractor plus a second blind list, of test-name noun phrases.

`Extractor2` is `engine.Extractor` (unchanged; this package is a sibling of `tools/extraction/` so that E1b's own code digest, which
hashes that package's files, does not move) with the triggers of `data/blind_additions_2.json` (in this package) added: noun phrases that name a test whose subject is a gene or disease
("<gene> sequencing", "<disease> testing", imaging, biopsy, generic test heads; en, nl, fr), written by a blind agent from a
recorded brief and installed frozen as delivered (its provenance block names the brief, the addendum and both deliveries).

**Terminators.** The file's terminators (result verbs such as "showed" and "revealed", and contrast words) end the scope of
*this file's triggers only*. The triggers and terminators are put in their own scope group (`HYPOTHETICAL#2`), which is read as
`HYPOTHETICAL` when the assertion is set. A terminator of the second list therefore does not end a medspaCy rule's scope, nor
the first blind list's. Why: the second author designed its terminators for its own test phrases ("which showed ..." cuts "<gene>
sequencing which showed <finding>" before the finding); letting them cut medspaCy's `if` or the first list's order contexts would
change E1b's behaviour in ways nobody reviewed, and keeping the groups apart means every difference from the E1b figures comes from
this list and its own terminators. (The first list's terminators, `HYPOTHETICAL`, do not end this list's scopes either.)

Nothing here reads a truth field or an annotation.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from extraction import context as cx
from extraction import engine
from extraction.textproc import fold_token, sentence_ids, tokens

HERE2 = Path(__file__).resolve().parent
BLIND_FILE_2 = HERE2 / 'data/blind_additions_2.json'
GROUP = 'HYPOTHETICAL#2'
VERSION = '2.0'
NAMES = {False: 'ptm-rule-extractor-2', True: 'ptm-rule-extractor-2+informed'}


def code_sha256():
    """The digest of this package's Python files and of E1b's package (`engine.code_sha256()`, which this package never
    changes: E1b's own header must not move)."""
    h = hashlib.sha256(engine.code_sha256().encode() + b'\0')
    for path in sorted(HERE2.glob('*.py')):
        h.update(path.name.encode() + b'\0' + path.read_bytes() + b'\0')
    return h.hexdigest()


def lexicon_sha256(informed=False):
    """The digest of every data file the extractor reads: E1b's files, and the second blind list."""
    h = hashlib.sha256()
    for rel in engine.DATA_FILES + ((engine.INFORMED_FILE,) if informed else ()):
        h.update(rel.encode() + b'\0' + engine._sha(engine.HERE / rel).encode() + b'\0')
    h.update(b'extraction2/data/blind_additions_2.json\0' + engine._sha(BLIND_FILE_2).encode() + b'\0')
    return h.hexdigest()


def header(informed=False):
    return {'name': NAMES[informed], 'version': VERSION, 'code_sha256': code_sha256(),
            'lexicon_sha256': lexicon_sha256(informed)}


class Extractor2(engine.Extractor):
    def __init__(self, lexicon=None, operational=None, informed=None, blind=True, blind2=True):
        super().__init__(lexicon, operational, informed, blind)
        blind2 = json.loads(BLIND_FILE_2.read_text(encoding='utf-8')) if blind2 is True else (blind2 or None)
        self.blind2 = bool(blind2)
        for t in (blind2 or {}).get('triggers', []):
            rule = cx.compile_rule({'literal': t['literal'], 'category': GROUP, 'direction': t['direction']},
                                   t['language'], 'blind_additions_2')
            self.rules.setdefault(t['language'], []).append(rule)
        for t in (blind2 or {}).get('terminators', []):
            rule = cx.compile_rule({'literal': t['literal'], 'category': GROUP, 'direction': 'TERMINATE'},
                                   t['language'], 'blind_additions_2')
            self.rules.setdefault(t['language'], []).append(rule)

    def extract_note(self, note):
        """As `engine.Extractor.extract_note`, with the second list's scope group read as `HYPOTHETICAL`."""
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
            cats = {'HYPOTHETICAL' if c == GROUP else c for (lo, hi), c, _ in scoped if lo <= a and b <= hi}
            cats |= {cx.SECTION_CATEGORY[c] for (lo, hi), c, _ in sectioned if lo <= a and b <= hi
                     and c in cx.SECTION_CATEGORY}
            assertion, experiencer, historical = cx.modifiers(cats)
            span = [toks[a][0], toks[b - 1][1]]
            out.append({'span': span, 'text': text[span[0]:span[1]], 'concept': concept, 'assertion': assertion,
                        'experiencer': experiencer, 'historical': historical})
        return out
