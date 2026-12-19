"""D62: bind the files a report's producer loads, and its own maps omit, in `verification/closure-bindings.json`.

    python tools/bind_closure.py REPORT --evidence content_rule
    python tools/bind_closure.py REPORT --evidence 'stated:COMMIT:"quote"'
    python tools/bind_closure.py REPORT --evidence rerun:P

It computes the missing set (the producer's closure minus the report's own maps and build record) and the producing commit P,
runs every rule 5 check of `tools/check_report_closure.py` on the entry it would write, and writes or replaces that one entry.
It refuses (exit 1, with the reasons) on any failure, and writes nothing then.

Evidence (D62 rule 5):
  content_rule  P is the oldest commit of the leading run (`--topo-order`) of commits to the report whose content, with its
                maps stripped, equals the newest's: the run that wrote today's figures.
  stated        COMMIT's message quotes the run's commit (the quote contains P's short hash), COMMIT changes the report, the
                report's stripped content at COMMIT is today's, and P is COMMIT's first parent.
  rerun:P       the report was rerun on the clean commit P and committed there. Commit the rerun report first, then bind on
                that commit (P must be HEAD): the commit that introduces the entry then has P as its first parent, which the
                check verifies later. Merge PRs carrying entries with a merge commit, never a squash or a rebase, so that P
                stays an ancestor of main.
                Amending (D62b): when the closure rule or the PRODUCERS entry changes the files a rerun entry must bind, run
                `rerun:P` again with the entry's own P on any later commit. It writes the new file set under the same P,
                evidence and report digest, and holds only while the commit that introduced that run (first parent P) still
                exists and every file it binds is proved at P, exactly as for a new entry.

A file that changed after the report's run can never be bound: no digest refresh without a run (docs/design.md, principle 7).
When nothing is missing any more (an import removed), the report's entry is dropped.
"""
import argparse
import hashlib
import json
import pathlib
import re
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools import check_report_closure as check  # noqa: E402


def parse_evidence(text, root):
    """(evidence dict, P or None for content_rule) from the --evidence argument, or raises ValueError."""
    if text == 'content_rule':
        return {'kind': 'content_rule'}, None
    if text.startswith('rerun:'):
        p = check.rev(root, text[len('rerun:'):])
        if p is None:
            raise ValueError(f'rerun: {text[6:]!r} is not a commit')
        return {'kind': 'rerun'}, p
    m = re.fullmatch(r'stated:([0-9a-fA-F]{4,40}):(.+)', text, re.S)
    if m:
        commit = check.rev(root, m.group(1))
        if commit is None:
            raise ValueError(f'stated: {m.group(1)!r} is not a commit')
        quote = m.group(2)
        if len(quote) > 1 and quote[0] == quote[-1] == '"':
            quote = quote[1:-1]
        p = check.first_parent(root, commit)
        if p is None:
            raise ValueError(f'stated: {commit[:12]} has no first parent')
        return {'kind': 'stated', 'commit': commit, 'quote': quote}, p
    raise ValueError(f'unknown evidence {text!r}: use content_rule, stated:COMMIT:"quote" or rerun:P')


def entry_for(st, report, evidence, p):
    """(entry, missing) for a report; the entry is None when nothing is missing."""
    files = st.closure(report)[0] - check.own_bound(st.report(report) or {})
    if not files:
        return None, files
    artifacts = {report: hashlib.sha256((st.root / report).read_bytes()).hexdigest()}
    blobs = {}
    for f in sorted(files):
        artifacts[f] = hashlib.sha256((st.root / f).read_bytes()).hexdigest()
        blobs[f] = check.blob_at(st.root, p, f)
    return {'producer': ' '.join(st.producers[report]['entries']), 'producing_commit': p, 'evidence': evidence,
            'artifacts': artifacts, 'blobs_at_producing_commit': blobs}, files


def refusals(st, report, entry, files):
    """Why the entry may not be written: the report's eligibility, uncommitted edits, and every rule 5 check."""
    out = []
    if report not in st.audited() or report not in st.producers:
        return [f'{report} is not an audited bound report (no PRODUCERS entry, or not bound)']
    if report in st.verified:
        out.append(f'{report} is VERIFIED_BY_CI and needs no entry')
    if report in st.pending:
        out.append(f'{report} is pending in CLOSURE_PENDING: remove its entry there in the same change')
    dirty = check.git(st.root, 'status', '--porcelain', '--', report, *sorted(files)).strip()
    if dirty:
        out.append(f'uncommitted changes to the report or the files to bind (commit first):\n{dirty}')
    for f in sorted(files):
        data = check.at(st.root, entry['producing_commit'], f)
        if data is not None and entry['artifacts'][f] not in check.conventions(data):
            out.append(f'{f}: the working file is not the file at P {entry["producing_commit"][:12]}')
    st.ledger = {report: entry}
    out += check.ledger_problems(st, binding=True)
    return out


def write_ledger(root, report, entry):
    path = pathlib.Path(root) / check.LEDGER
    data = json.loads(path.read_text()) if path.exists() else {'rule': check.LEDGER_RULE, 'reports': {}}
    if entry is None:
        data['reports'].pop(report, None)
    else:
        data['reports'][report] = entry
    data['reports'] = dict(sorted(data['reports'].items()))
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + '\n')


def bind(report, evidence_text, st=None, out=print):
    """Bind one report; 0 when written (or dropped), 1 when refused. `st` is the check's State (tests pass a temporary tree)."""
    st = st or check.State()
    root = st.root
    try:
        evidence, p = parse_evidence(evidence_text, root)
    except ValueError as exc:
        out(f'refused: {exc}')
        return 1
    if report not in st.producers:
        out(f'refused: {report} has no PRODUCERS entry')
        return 1
    if evidence['kind'] == 'content_rule':
        p = check.content_rule(root, report)
        if p is None:
            out(f'refused: {report} has no commit in this history')
            return 1
    entry, files = entry_for(st, report, evidence, p)
    if entry is None:
        if report in check.load_ledger(root):
            write_ledger(root, report, None)
            out(f'{report}: nothing is missing any more; its entry is dropped')
            return 0
        out(f'refused: {report} misses nothing; no entry to write')
        return 1
    problems = refusals(st, report, entry, files)
    if problems:
        out(f'refused: {report}:')
        for problem in problems:
            out(f'  {problem}')
        return 1
    write_ledger(root, report, entry)
    out(f'{report}: bound {len(files)} files at P {p[:12]} ({evidence["kind"]})')
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('report', help='a report path, verification/....json')
    parser.add_argument('--evidence', required=True, help='content_rule | stated:COMMIT:"quote" | rerun:P')
    args = parser.parse_args(argv)
    if check.git(check.ROOT, 'rev-parse', '--is-shallow-repository').strip() == 'true':
        print(f'{check.HISTORY_REQUIRED}: a shallow clone cannot prove a producing commit')
        return 2
    return bind(args.report, args.evidence)


if __name__ == '__main__':
    sys.exit(main())
