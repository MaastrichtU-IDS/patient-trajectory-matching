"""Text processing for the E1b extractor: a regex tokeniser, sentences, match keys and a bounded edit distance.

Offsets are Unicode code points (Python `str` indices), as the mention layer requires. Nothing here knows a concept, a
trigger or a lexicon; no module of `tools/extraction/` reads the generator's truth, a record's `mentions` or anything
else the note projection leaves out (a test checks the source and the behaviour).
"""
from __future__ import annotations

import re
import unicodedata

_TOKEN = r'\w+|[^\w\s]'
_SENTENCE_END = r'[.;!?](?=\s|$)|\n'


def tokens(text):
    """[(start, end, raw)] for every word or punctuation mark of `text`. An apostrophe or a hyphen is a token of its own,
    so `d'épilepsie` is `d`, `'`, `épilepsie`."""
    return [(m.start(), m.end(), m.group()) for m in re.finditer(_TOKEN, text)]


def sentence_ids(text, toks):
    """For each token its sentence number: a sentence ends after `.`, `;`, `!` or `?` followed by white space or the end,
    and at a line break. A colon does not end one (a header and its content stay together)."""
    ends = sorted(m.end() for m in re.finditer(_SENTENCE_END, text))
    out, k = [], 0
    for start, _, _ in toks:
        while k < len(ends) and ends[k] <= start:
            k += 1
        out.append(k)
    return out


def strip_accents(s):
    return ''.join(c for c in unicodedata.normalize('NFKD', s) if not unicodedata.combining(c))


def fold_token(raw):
    """A token's match key: lower case, accents removed."""
    return strip_accents(raw.lower())


def fold_plural(key):
    """The last token's key with a plural `s` removed (`seizures` and `seizure` meet); used on both sides."""
    return key[:-1] if len(key) > 3 and key.endswith('s') and not key.endswith('ss') else key


def term_key(surface):
    """The tuple of folded tokens of a lexicon term, its last token plural-folded."""
    ks = [fold_token(raw) for _, _, raw in tokens(surface) if raw.strip()]
    if ks:
        ks[-1] = fold_plural(ks[-1])
    return tuple(ks)


def exact_key(surface):
    """The tuple of raw tokens of a case-sensitive term."""
    return tuple(raw for _, _, raw in tokens(surface))


def edit_distance_le1(a, b):
    """Whether Damerau-Levenshtein (optimal string alignment) distance of `a` and `b` is exactly 1."""
    if a == b or abs(len(a) - len(b)) > 1:
        return False
    if len(a) == len(b):
        diff = [i for i in range(len(a)) if a[i] != b[i]]
        if len(diff) == 1:
            return True
        return len(diff) == 2 and diff[1] == diff[0] + 1 and a[diff[0]] == b[diff[1]] and a[diff[1]] == b[diff[0]]
    if len(a) > len(b):
        a, b = b, a
    i = 0
    while i < len(a) and a[i] == b[i]:
        i += 1
    return a[i:] == b[i + 1:]
