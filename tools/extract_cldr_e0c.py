#!/usr/bin/env python3
"""Extract E0c's CLDR data from the pinned cldr-json archive.

    python -I tools/extract_cldr_e0c.py ARCHIVE.zip [--output-dir patterns/data/mention_time2]

Reads, from the archive's members only (nothing is unpacked): `cldr-dates-full/main/<lang>/ca-gregorian.json` (month names,
wide and abbreviated, format and stand-alone) and `cldr-rbnf/rbnf/<lang>-SpelloutRules.txt` (spellout cardinals and
ordinals), for en, nl and fr. Writes `cldr-<release>.json`, `LICENSE-CLDR` (the archive's LICENSE) and `cldr-pin.json`
(release, archive URL, archive sha256). The spellout rules are evaluated by a small RBNF reader that covers what the numbers
1 to 31 use (rules `base[/divisor]: text`, `[optional|alternative]`, `<<`, `>>`, `=%rule=`, `<%rule<`, `>%rule>`); it fails
loudly on anything else.

Exact steps: download https://github.com/unicode-org/cldr-json/releases/download/49.0.0/cldr-49.0.0-json-full.zip into an
empty directory, check its sha256 against `cldr-pin.json`, and run this script on it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import zipfile

LANGS = ('en', 'nl', 'fr')
RELEASE = '49.0.0'
URL = f'https://github.com/unicode-org/cldr-json/releases/download/{RELEASE}/cldr-{RELEASE}-json-full.zip'
# the rule sets that spell out numbers (cardinals, ordinals), per language
RULESETS = {'en': {'cardinal': ['spellout-cardinal'], 'ordinal': ['spellout-ordinal']},
            'nl': {'cardinal': ['spellout-cardinal', 'spellout-cardinal-stressed'], 'ordinal': ['spellout-ordinal']},
            'fr': {'cardinal': ['spellout-cardinal-masculine', 'spellout-cardinal-feminine'],
                   'ordinal': ['spellout-ordinal-masculine', 'spellout-ordinal-feminine']}}


def parse_rules(text):
    """{rule set name: [(base, divisor or None, text)]} from an RBNF rules file (special `-x`, `x.x`, `Inf`, `NaN` rules are
    dropped; they do not apply to the numbers read here)."""
    sets, current = {}, None
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith('#'):
            continue
        if line.startswith('%'):
            current = line.rstrip(':').lstrip('%')
            sets[current] = []
            continue
        key, _, body = line.partition(':')
        body = body.strip().rstrip(';').strip()
        if body.startswith("'"):
            body = body[1:]
        m = re.fullmatch(r'(\d+)(?:/(\d+))?', key.strip())
        if m:
            sets[current].append((int(m[1]), int(m[2]) if m[2] else None, body))
    return sets


def render(sets, name, n, depth=0):
    if depth > 20:
        raise ValueError('RBNF_RECURSION')
    rules = [r for r in sets[name] if r[0] <= n]
    if not rules:
        raise ValueError(f'RBNF_NO_RULE:{name}:{n}')
    base, divisor, body = rules[-1]
    if divisor is None:
        divisor = 10 ** (len(str(base)) - 1) if base else 1
    rest, quotient = n % divisor, n // divisor

    def optional(match):
        first, _, second = match.group(1).partition('|')
        return first if rest else second

    body = re.sub(r'\[([^\]]*)\]', optional, body)

    def sub(match):
        kind, rule = match.group(1), match.group(2)
        value = {'<': quotient, '>': rest, '=': n}[kind]
        return render(sets, (rule or name).lstrip('%'), value, depth + 1)

    out = re.sub(r'([<>=])(%{0,2}[\w-]*)\1', sub, body)
    if re.search(r'[<>$#]', out):
        raise ValueError(f'RBNF_UNSUPPORTED:{name}:{n}:{body}')
    return out.replace('­', '').strip()


def months(archive, lang):
    data = json.loads(archive.read(f'cldr-dates-full/main/{lang}/ca-gregorian.json'))
    cal = data['main'][lang]['dates']['calendars']['gregorian']['months']
    out = {}
    for width in ('wide', 'abbreviated'):
        forms = [[] for _ in range(12)]
        for context in ('format', 'stand-alone'):
            for i in range(12):
                value = cal[context][width][str(i + 1)]
                if value not in forms[i]:
                    forms[i].append(value)
        out[width] = forms
    return out


def spellout(archive, lang):
    text = archive.read(f'cldr-rbnf/rbnf/{lang}-SpelloutRules.txt').decode('utf-8')
    sets = parse_rules(text)
    out = {}
    for kind, names in RULESETS[lang].items():
        out[kind] = {}
        for n in range(1, 32):
            forms = []
            for name in names:
                form = render(sets, name, n)
                if form not in forms:
                    forms.append(form)
            out[kind][str(n)] = forms
    return out


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument('archive')
    parser.add_argument('--output-dir', default=str(Path(__file__).resolve().parents[1] / 'patterns/data/mention_time2'))
    args = parser.parse_args(argv)
    raw = Path(args.archive).read_bytes()
    with zipfile.ZipFile(args.archive) as archive:
        data = {'release': RELEASE, 'source': 'Unicode CLDR (cldr-json), Unicode License v3 (see LICENSE-CLDR)',
                'months': {lang: months(archive, lang) for lang in LANGS},
                'spellout': {lang: spellout(archive, lang) for lang in LANGS}}
        license_text = archive.read('LICENSE')
    out = Path(args.output_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / f'cldr-{RELEASE}.json').write_text(json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True) + '\n',
                                             encoding='utf-8')
    (out / 'LICENSE-CLDR').write_bytes(license_text)
    pin = {'release': RELEASE, 'archive_url': URL, 'archive_sha256': hashlib.sha256(raw).hexdigest(),
           'archive_members_read': ['LICENSE', 'cldr-dates-full/main/{en,nl,fr}/ca-gregorian.json',
                                    'cldr-rbnf/rbnf/{en,nl,fr}-SpelloutRules.txt'],
           'extraction': 'tools/extract_cldr_e0c.py'}
    (out / 'cldr-pin.json').write_text(json.dumps(pin, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(json.dumps(pin))


if __name__ == '__main__':
    main()
