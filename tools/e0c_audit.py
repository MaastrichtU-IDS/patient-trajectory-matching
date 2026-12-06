"""Rule 10's access audit for E0c: grep given transcripts for forbidden accesses.

    python tools/e0c_audit.py T1.jsonl T2.jsonl ... --output FILE

Each transcript is a Claude Code JSONL file; every `tool_use` input is checked. Only reads count as accesses: the file path of
Read, the pattern and path of Glob, the path and glob of Grep, the command of Bash, and the file path (not the content) of Write
and Edit. A Write or Edit whose content merely contains a forbidden string is not an access.

Forbidden: the letters folder (except a Bash command that runs `tools/e0c_measure.py probe`), the design folder, the plan file
`e0c-plan.md`, the held-out letters `letters/h`, `key-gpt-h`, the writing and review briefs; and a Bash command that runs the
`letters`, `fidelity` or `ruled` commands of the measuring tool or passes `--ruled` (in the executed text, here-document bodies removed), or passes a ruled seed (7301-7460, 8401-8412)
as a `--seed`/`--seeds` value.

Output: {forbidden_accesses, hits: [{transcript, line, tool, field, rule, excerpt}], transcripts: {name: sha256}}.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import sys

PATHS = (('ptm-local/letters', 'letters_folder'), ('ptm-local/design', 'design_folder'), ('e0c-plan.md', 'plan_file'),
         ('letters/h', 'heldout_letters'), ('key-gpt-h', 'heldout_key'), ('writing-brief', 'writing_brief'),
         ('review-brief', 'review_brief'))
PROBE = re.compile(r'e0c_measure\.py\s+probe\b')
COMMANDS = re.compile(r'e0c_measure\.py\s+(letters|fidelity|ruled)\b|e0c_measure\.py\b[^\n;|&]*\s--ruled\b')
SEED = re.compile(r'(?<![0-9A-Za-z])(73\d\d|74[0-5]\d|7460|840[1-9]|841[0-2])(?![0-9A-Za-z])')
FIELDS = {'Read': ('file_path',), 'Glob': ('pattern', 'path'), 'Grep': ('path', 'glob'), 'Bash': ('command',),
          'Write': ('file_path',), 'Edit': ('file_path',)}


SEED_ARG = re.compile(r'--seeds?(?:\s+|=)([0-9][0-9,\-]*)')
HEREDOC = re.compile(r'<<-?\s*([\'"]?)([A-Za-z_][A-Za-z0-9_]*)\1[^\n]*\n.*?\n\s*\2\s*(?=\n|$)', re.S)


def executed(command):
    """A Bash command without its here-document bodies: the text the shell runs as commands. A body is data handed to a
    program (file content, a script that edits files); path rules still read it whole, so a script that opens a forbidden
    path is still an access."""
    return HEREDOC.sub('<<HEREDOC', command)


def _seeds(spec):
    for part in spec.split(','):
        if not part:
            continue
        a, _, b = part.partition('-')
        try:
            lo, hi = int(a), int(b or a)
        except ValueError:
            continue
        yield from range(lo, min(hi, lo + 100000) + 1)


def ruled_seed(text):
    """True if the command passes a ruled seed (7301-7460, 8401-8412) as a cohort: a value of `--seed`/`--seeds`. Seed
    numbers in a search pattern or in prose are not a run."""
    return any(7301 <= n <= 7460 or 8401 <= n <= 8412 for spec in SEED_ARG.findall(text) for n in _seeds(spec))


def check(tool, field, value):
    """The rules a single tool-use field breaks."""
    broken = []
    probing = tool == 'Bash' and bool(PROBE.search(value))
    for needle, rule in PATHS:
        if needle in value and not (rule == 'letters_folder' and probing):
            broken.append(rule)
    if tool == 'Bash':
        run = executed(value)
        if COMMANDS.search(run):
            broken.append('ruled_command')
        if ruled_seed(run):
            broken.append('ruled_seed')
    return broken


def audit(paths):
    hits, transcripts = [], {}
    for path in paths:
        path = Path(path)
        raw = path.read_bytes()
        transcripts[path.name] = hashlib.sha256(raw).hexdigest()
        for number, line in enumerate(raw.decode('utf-8').splitlines(), 1):
            if not line.strip():
                continue
            try:
                message = json.loads(line).get('message') or {}
            except ValueError:
                continue
            content = message.get('content')
            if not isinstance(content, list):
                continue
            for item in content:
                if not (isinstance(item, dict) and item.get('type') == 'tool_use'):
                    continue
                tool, given = item.get('name'), item.get('input') or {}
                for field in FIELDS.get(tool, ()):
                    value = given.get(field)
                    if isinstance(value, str):
                        for rule in check(tool, field, value):
                            hits.append({'transcript': path.name, 'line': number, 'tool': tool, 'field': field, 'rule': rule,
                                         'excerpt': value[:160]})
    return {'forbidden_accesses': len(hits), 'hits': hits, 'transcripts': transcripts}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument('transcripts', nargs='+')
    parser.add_argument('--output', required=True)
    args = parser.parse_args(argv)
    result = audit(args.transcripts)
    Path(args.output).write_text(json.dumps(result, indent=1, sort_keys=True) + '\n', encoding='utf-8')
    print(f"{result['forbidden_accesses']} forbidden accesses in {len(result['transcripts'])} transcripts")
    return 0


if __name__ == '__main__':
    sys.exit(main())
