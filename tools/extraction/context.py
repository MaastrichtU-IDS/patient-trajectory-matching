"""ConText (Harkema et al. 2009) and a sentence-scoped sectionizer over medspaCy's published rule data (E1b).

The rule files are medspaCy 1.3.1's `context_rules.json` (English; Dutch from `mi-erasmusmc/medspacy_dutch`, MIT) and
`section_patterns.json` (English), MIT-licensed, pinned by sha256 (`tools/extraction/pins/medspacy.json`) and
read here as data. They are spaCy token patterns; this module reads the subset they use (`LOWER` as a string or `IN` a
list, `is_digit`, `OP: '?'`). French rules are not taken from medspaCy (their upstream, FastConText, declares no
licence); French and any other trigger the project adds are in `operational_additions.json` (or, if informed, `informed_additions.json`), each with a reason.

An algorithm in the ConText manner:
- a trigger has a category and a direction: FORWARD (its scope runs from the trigger to the sentence's end), BACKWARD
  (from the sentence's start to the trigger), BIDIRECTIONAL (both), TERMINATE (ends the scope of triggers of its own
  category) and PSEUDO (a phrase that looks like a trigger and is not: any trigger it overlaps is dropped);
- among the matches of one category and direction the longest wins at an overlap;
- a target in the scope of a trigger takes its category; a sentence is the scope's limit (see `textproc.sentence_ids`);
- a section header (a literal from the section rules) applies, as a category, to the rest of its own sentence only.

Categories to the layer's fields: NEGATED_EXISTENCE is `absent`; HYPOTHETICAL and CONDITIONAL are `hypothetical`;
POSSIBLE_EXISTENCE and UNCERTAIN are `possible`; FAMILY is experiencer `family`; HISTORICAL sets `historical`. If
several apply, absent wins over hypothetical over possible.

Nothing here reads a concept, the generator's truth or a record's annotations.
"""
from __future__ import annotations

from .textproc import fold_token, tokens

ASSERTION_OF = {'NEGATED_EXISTENCE': 'absent', 'HYPOTHETICAL': 'hypothetical', 'CONDITIONAL': 'hypothetical',
                'POSSIBLE_EXISTENCE': 'possible', 'UNCERTAIN': 'possible'}
ASSERTION_ORDER = ('absent', 'hypothetical', 'possible')
SECTION_CATEGORY = {'family_history': 'FAMILY', 'past_medical_history': 'HISTORICAL'}
DIRECTIONS = ('FORWARD', 'BACKWARD', 'BIDIRECTIONAL', 'TERMINATE', 'PSEUDO')


class UnsupportedPattern(ValueError):
    pass


def _spec(tok):
    """One spaCy token pattern as (set of folded strings or None, digit flag, optional)."""
    lower = tok.get('LOWER')
    if isinstance(lower, dict) and set(lower) != {'IN'}:
        raise UnsupportedPattern(f'REGEX_OR_OTHER:{sorted(lower)}')
    if isinstance(lower, dict):
        allowed = frozenset(fold_token(x) for x in lower['IN'])
    elif lower is not None:
        allowed = frozenset([fold_token(lower)])
    else:
        allowed = None
    unknown = set(tok) - {'LOWER', 'OP', 'is_digit'}
    if unknown or tok.get('OP', '?') != '?':
        raise UnsupportedPattern(f'UNSUPPORTED_PATTERN:{sorted(unknown)}:{tok.get("OP")}')
    return allowed, tok.get('is_digit'), tok.get('OP') == '?'


def compile_rule(rule, lang, source):
    """{'spec', 'category', 'direction', 'lang', 'source', 'literal'} for a medspaCy-style rule (`literal`, optional
    `pattern`, `category`, `direction`)."""
    if rule['direction'] not in DIRECTIONS:
        raise ValueError(f"UNKNOWN_DIRECTION:{rule['direction']}")
    if rule.get('pattern'):
        spec = [_spec(t) for t in rule['pattern']]
    else:
        spec = [(frozenset([fold_token(raw)]), None, False) for _, _, raw in tokens(rule['literal'])]
    return {'spec': spec, 'category': rule['category'], 'direction': rule['direction'], 'lang': lang, 'source': source,
            'literal': rule['literal']}


def _ends(spec, keys, i, j=0):
    """Every end position (exclusive) a spec from index `j` can match from token `i`, longest first."""
    if j == len(spec):
        return [i]
    allowed, digit, optional = spec[j]
    out = []
    if i < len(keys) and (allowed is None or keys[i] in allowed) and (digit is None or keys[i].isdigit() == digit):
        out += _ends(spec, keys, i + 1, j + 1)
    if optional:
        out += _ends(spec, keys, i, j + 1)
    return sorted(set(out), reverse=True)


def find_triggers(rules, keys, sids):
    """[(start, end, rule)] of the rules' matches over folded token keys: one sentence at a time, the longest match at
    each start, then per category the longest at any overlap, and pseudo matches removing what they overlap."""
    found = []
    for rule in rules:
        for i in range(len(keys)):
            for end in _ends(rule['spec'], keys, i):
                if end > i and sids[end - 1] == sids[i]:
                    found.append((i, end, rule))
                    break
    pseudo = [(a, b) for a, b, r in found if r['direction'] == 'PSEUDO']
    live = [f for f in found if f[2]['direction'] != 'PSEUDO'
            and not any(a < f[1] and f[0] < b for a, b in pseudo)]
    live.sort(key=lambda f: (-(f[1] - f[0]), f[0], f[2]['literal']))
    kept = []
    for a, b, r in live:
        if not any((r['category'], r['direction']) == (k[2]['category'], k[2]['direction']) and a < k[1] and k[0] < b
                   for k in kept):
            kept.append((a, b, r))
    return sorted(kept, key=lambda f: (f[0], f[1], f[2]['literal']))


def scopes(triggers, sids, n):
    """[(token range, category, trigger)] for every non-terminating trigger: the tokens its direction reaches in its
    sentence, cut at the nearest terminating trigger of the same category."""
    terms = [t for t in triggers if t[2]['direction'] == 'TERMINATE']
    out = []
    for a, b, r in triggers:
        if r['direction'] == 'TERMINATE':
            continue
        sid = sids[a]
        cat = r['category']
        stops = [(x, y) for x, y, t in terms if t['category'] == cat and sids[x] == sid]
        if r['direction'] in ('FORWARD', 'BIDIRECTIONAL'):
            hi = b
            while hi < n and sids[hi] == sid and not any(x == hi for x, _ in stops):
                hi += 1
            out.append(((b, hi), cat, r))
        if r['direction'] in ('BACKWARD', 'BIDIRECTIONAL'):
            lo = a
            while lo > 0 and sids[lo - 1] == sid and not any(y == lo for _, y in stops):
                lo -= 1
            out.append(((lo, a), cat, r))
    return out


def sections(section_rules, keys, sids):
    """[(token range, category, rule)]: a header's category, applied to the rest of its sentence."""
    out = []
    for a, b, r in find_triggers(section_rules, keys, sids):
        hi = b
        while hi < len(keys) and sids[hi] == sids[a]:
            hi += 1
        out.append(((b, hi), r['category'], r))
    return out


def modifiers(categories):
    """(assertion, experiencer, historical) for a set of ConText categories."""
    cats = set(categories)
    found = {ASSERTION_OF[c] for c in cats if c in ASSERTION_OF}
    assertion = next((a for a in ASSERTION_ORDER if a in found), 'present')
    return assertion, 'family' if 'FAMILY' in cats else 'patient', 'HISTORICAL' in cats
