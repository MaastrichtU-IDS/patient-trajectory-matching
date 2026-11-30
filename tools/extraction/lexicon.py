"""The extractor's concept matcher: a token-level dictionary with a bounded fuzzy pass (E1b).

Terms come from two files only: the derived lexicon (`data/lexicon.json`, built by `tools/build_lexicon.py` from pinned
external releases and the cohort's concept catalogue) and the project's disclosed additions (`data/operational_additions.json`, and `informed_additions.json` for the informed arm only).
Nothing is read from the generator.

Matching, over folded tokens (lower case, accents removed; the last token of a term and of a text window plural-folded):
- a case-sensitive term (gene symbols, short abbreviations) matches only its exact tokens;
- at each position the longest match wins; a text span is matched once;
- a key that two different concepts claim goes to the one whose own label it is (a term's `role` is `label`), else it is
  ambiguous and is not matched (named in `Matcher.ambiguous`);
- fuzzy pass, only for tokens no exact match covers: a text token of at least `FUZZY_MIN` letters, all letters, not a
  gene-like (upper-case or digit-bearing) token, within Damerau-Levenshtein distance 1 of a single-token term of at least
  `FUZZY_MIN` letters of exactly one concept, sharing its first letter. The thresholds are fixed here, before any
  measurement, and never apply to a case-sensitive term.
"""
from __future__ import annotations

from .textproc import edit_distance_le1, exact_key, fold_plural, fold_token, term_key

FUZZY_MIN = 6
SOURCE_PRIORITY = ('orphadata', 'hgnc', 'wikidata', 'mondo', 'catalogue', 'project_additions')


class Matcher:
    def __init__(self, terms):
        """`terms`: [{'surface', 'concept', 'lang', 'source', 'case_sensitive'?}]."""
        folded, exact = {}, {}
        for t in terms:
            rank = 0 if t.get('role') == 'label' else 1
            if t.get('case_sensitive'):
                exact.setdefault(exact_key(t['surface']), {}).setdefault(t['concept'], rank)
                exact[exact_key(t['surface'])][t['concept']] = min(rank, exact[exact_key(t['surface'])][t['concept']])
            else:
                key = term_key(t['surface'])
                if key:
                    folded.setdefault(key, {}).setdefault(t['concept'], rank)
                    folded[key][t['concept']] = min(rank, folded[key][t['concept']])
        folded, exact = ({k: self._resolve(v) for k, v in d.items()} for d in (folded, exact))
        self.ambiguous = sorted(' '.join(k) for d in (folded, exact) for k, v in d.items() if v is None)
        self.folded = {k: v for k, v in folded.items() if v is not None}
        self.exact = {k: v for k, v in exact.items() if v is not None}
        self.longest = max([len(k) for k in list(self.folded) + list(self.exact)] or [1])
        singles = {}
        for k, concept in self.folded.items():
            if len(k) == 1 and len(k[0]) >= FUZZY_MIN and k[0].isalpha():
                singles.setdefault(k[0], set()).add(concept)
        self.fuzzy_terms = {w: next(iter(c)) for w, c in singles.items() if len(c) == 1}

    @staticmethod
    def _resolve(ranks):
        """The one concept a key belongs to: the only one, or the only one whose own label it is; else None (ambiguous)."""
        best = min(ranks.values())
        top = [c for c, r in ranks.items() if r == best]
        return top[0] if len(top) == 1 else None

    def match(self, toks):
        """[(first token, last token + 1, concept, how)] over `toks` ([(start, end, raw)]), `how` being `exact`,
        `case_sensitive` or `fuzzy`; no two overlap."""
        raws = [t[2] for t in toks]
        keys = [fold_token(r) for r in raws]
        out, covered = [], [False] * len(toks)
        i = 0
        while i < len(toks):
            hit = None
            for n in range(min(self.longest, len(toks) - i), 0, -1):
                window = tuple(raws[i:i + n])
                if window in self.exact:
                    hit = (i, i + n, self.exact[window], 'case_sensitive')
                    break
                fk = tuple(keys[i:i + n - 1]) + (fold_plural(keys[i + n - 1]),)
                if fk in self.folded:
                    hit = (i, i + n, self.folded[fk], 'exact')
                    break
            if hit:
                out.append(hit)
                for j in range(hit[0], hit[1]):
                    covered[j] = True
                i = hit[1]
            else:
                i += 1
        for i, raw in enumerate(raws):
            key = keys[i]
            if covered[i] or len(key) < FUZZY_MIN or not raw.isalpha() or raw.isupper():
                continue
            folded = fold_plural(key)
            near = {c for w, c in self.fuzzy_terms.items() if w[0] == key[0] and edit_distance_le1(folded, w)}
            if len(near) == 1:
                out.append((i, i + 1, next(iter(near)), 'fuzzy'))
        merged = []
        for a, b, concept, how in sorted(out):
            if merged and merged[-1][2] == concept and merged[-1][1] == a:  # adjacent matches of one concept are one mention
                merged[-1] = (merged[-1][0], b, concept, merged[-1][3])
            else:
                merged.append((a, b, concept, how))
        return merged
