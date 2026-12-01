#!/usr/bin/env python3
"""E3a's evaluator: letter mentions linked to coded records (`linked_v1`, `patterns/mention_link.py`), scored against the
truth.

    python tools/e3_evaluate.py probe [--seeds page,4601,5201-5203] [--output FILE]       # development probe, not ruled
    python tools/e3_evaluate.py ruled [--output verification/e3a-linker-report.json]      # E3a's ruled run (bench lock not needed)
    python tools/e3_evaluate.py same A B                                                  # two reports, one result_sha256
    python tools/e3_evaluate.py structure [--base 82816e9]                                # staleness and latency, structurally

This is the only E3a code that reads the generator's truth (the linker never does). Per cohort and composition
(`at_or_before_letter` + `linked_v1`, `normalised_v1` + `linked_v1`) every present mention about the patient is linked, and
scored against its truth event (`e0_measure.truth_event`; a mention whose truth event the scorer refuses by name is listed
and left out, as E0b):

- **Soundness** (rule 3): a linked-timed mention's range must meet its truth event's day. Also reported: every mention's
  final range.
- **Link accuracy** (rule 4): a link is *pure* if every linked record carries the mention's truth event, *partial* if
  some do, *wrong* if none. A timed link must be pure; partial and wrong timed links count as wrong. NIL is correct if no
  record of a target kind carries the truth event; an ambiguous mention is checked for whether the truth is among its
  candidates.
- **Coverage** (rule 5): the share of the mentions `normalised_v1` leaves at D30's range (its fallbacks) that are
  linked-timed; widths (median, 90th percentile) before and after, by kind.
- **Medication sections** (decision 3): the header literals of medspaCy's pinned section rules that matched, and, as the
  gap, the mentions in a "Current medication:" sentence (the generator's wording; matched here by this evaluator alone,
  never by the linker) that the pinned rules did not mark.
- **Planted defects** (rule 6, `mention_link.DEFECTS`): the run again under each, on the defect seeds.

Synthetic data only; the report holds counts and, for a miss or a wrong timed link, event identifiers of generated cohorts.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

PAGE = e0.COMMITTED
RULED_SEEDS = tuple(range(6701, 6761))
DEFECT_SEEDS = tuple(range(6701, 6731))
PROBE_SEEDS = (PAGE, 4601, 5201, 5202, 5203)
TIMINGS = ('at_or_before_letter', sm.NORMALISED)
MAX_WRONG_TIMED_SHARE = 0.002
MIN_FALLBACK_COVERAGE = 0.5
MAX_EXCLUDED_SHARE = e0.MAX_EXCLUDED_SHARE
REPORT = 'verification/e3a-linker-report.json'
BASE = '82816e9'
ARTIFACTS = ('tools/e3_evaluate.py', 'tools/e0_measure.py', 'patterns/mention_link.py', 'patterns/mention_layer.py',
             'patterns/mention_time.py', 'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py',
             lk.SECTION_FILE, 'tools/extraction/pins/medspacy.json', 'demos/mockups/synthetic/generate.py')
# Latency is structural (rule 9): E3a may change only these paths from its base.
ALLOWED_CHANGES = ('patterns/mention_link.py', 'patterns/test_mention_link.py', 'tools/e3_evaluate.py',
                   'tools/test_e3_evaluate.py', 'patterns/test_mention_layer.py', 'patterns/test_synthetic_mentions.py',
                   'tools/check_test_counts.py', 'docs/status.md', 'verification/test-count-report.json',
                   '.github/workflows/execution-store.yml', 'docs/decisions/engine-increment-log.md', REPORT,
                   # E1c's importer and branch-scope tests learn about this linker (E1c's report binds e1_measure.py, not its test)
                   'tools/test_e1_measure.py')
_CURRENT_MEDICATION = re.compile(r'current\s+medication', re.IGNORECASE)
_SENTENCE_END = re.compile(r'[.!?](?=\s)|\n')


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def seeds_of(text):
    out = []
    for part in text.split(','):
        if part == 'page':
            out.append(PAGE)
            continue
        lo, _, hi = part.partition('-')
        out.extend(range(int(lo), int(hi or lo) + 1))
    return tuple(out)


def _quantile(values, q):
    return e0._quantile(values, q)


def width_stats(values):
    return {'n': len(values), 'median_days': statistics.median(values) if values else None,
            'p90_days': _quantile(values, 0.9)}


def sentence_head(text, start):
    ends = [m.end() for m in _SENTENCE_END.finditer(text, 0, start)]
    return text[(ends[-1] if ends else 0):start]


def strip_truth(cohort):
    """A copy without the truth, the data-quality cases, every truth link and the annotations' extras (the annotations'
    spans, concepts and assertions stay: the converter needs them)."""
    out = json.loads(json.dumps(cohort))
    for patient in out['patients']:
        patient.pop('truth', None)
        patient['quality'] = []
        for record in patient['records']:
            record.pop('truth_event_id', None)
            for m in record.get('mentions', []):
                for key in ('truth_event_id', 'time_expression', 'historical'):
                    m.pop(key, None)
    return out


def truth_free_check(cohort, timing):
    """Rule 1, behaviour: the linked ingest is byte-identical on the cohort, on its truth-stripped copy and on that copy
    with every patient's records shuffled."""
    import random
    stripped = strip_truth(cohort)
    shuffled = json.loads(json.dumps(stripped))
    rng = random.Random(7)
    for patient in shuffled['patients']:
        rng.shuffle(patient['records'])
    digest = lambda c: hashlib.sha256(json.dumps(lk.synthetic_ingest(c, timing, link=lk.LINKED),  # noqa: E731
                                                   sort_keys=True).encode()).hexdigest()
    base = digest(cohort)
    return {'truth_free_checked': 1, 'truth_free_differs': int(digest(stripped) != base) + int(digest(shuffled) != base)}


def score_cohort(cohort, name, timing):
    """One cohort under one composition, linked with the module's current defect (None in a real run)."""
    out = Counter()
    lists = {'misses': [], 'wrong_timed': [], 'excluded': [], 'misses_all': []}
    widths = {'before': [], 'after': [], 'before_by_kind': {}, 'after_by_kind': {}}
    codes = si._codes(cohort)
    catalogue = cohort['concepts']
    ancestors = si.ancestor_closure(catalogue)
    for patient in sorted(cohort['patients'], key=lambda p: p['patient_id']):
        converted, _ = sm.convert_patient(patient, codes, timing, False, si, {})
        linked = lk.link_patient(patient, converted, catalogue, ancestors, lk.LINKED, None)
        found = {d['event_id']: d for d in lk.decisions(patient, converted, catalogue, ancestors)}
        after = {e['event_id']: e for e in linked['events'] if e['kind'] == 'mention'}
        before_ev = {e['event_id']: e for e in converted['events'] if e['kind'] == 'mention'}
        records = {(r['source'], r['record_id']): r for r in patient['records']}
        by_id = {e['event_id']: e for e in converted['events']}
        quality = sorted({q['kind'] for q in patient['quality']})

        def truth_id(event):
            rec = records[(event['evidence']['source'], event['evidence']['record_id'])]
            return rec.get('truth_event_id')
        for event_id, d in sorted(found.items()):
            ev = before_ev[event_id]
            note = records[(ev['evidence']['source'], ev['evidence']['record_id'])]
            i = int(event_id.rsplit('#m', 1)[1])
            kind = d['kind']
            out['mentions'] += 1
            out[f'mentions_{kind}'] += 1
            narrowed = 'mention_time' in ev['evidence']
            if timing == sm.NORMALISED and not narrowed:
                out['gt_fallbacks'] += 1
            head = sentence_head(note['text'], ev['evidence']['mention']['span'][0])
            if kind == 'medication' and _CURRENT_MEDICATION.search(head):
                out['current_medication_sentence'] += 1
                out['current_medication_marked'] += bool(d['section'])
            if kind == 'medication' and d['section']:
                out['medication_in_section'] += 1
            out[f"lang_{note.get('language')}"] += 1
            new = after[event_id]['start']
            widths['before'].append(e0.days_covered(ev['start']))
            widths['after'].append(e0.days_covered(new))
            widths['before_by_kind'].setdefault(kind, []).append(e0.days_covered(ev['start']))
            widths['after_by_kind'].setdefault(kind, []).append(e0.days_covered(new))
            out[f"status_{d['status']}"] += 1
            if d['status'] == 'unsupported':
                continue
            try:
                truth = e0.truth_event(patient, note, i, ancestors)
                lo, hi = e0.day_bounds(patient, truth['day'])
                tid = truth['event_id']
            except e0.Refused as refused:
                out[f'refused_{refused.code}'] += 1
                if d['timed']:
                    out['excluded_timed'] += 1
                    lists['excluded'].append({'cohort': name, 'event_id': event_id, 'refusal': refused.code})
                continue
            if not (new[0] <= hi and lo <= new[1]):
                out['misses_all'] += 1
                lists['misses_all'].append({'cohort': name, 'event_id': event_id, 'kind': kind, 'status': d['status']})
            if d['status'] == 'linked':
                out[f'linked_{kind}'] += 1
                tids = {truth_id(by_id[t]) for t in d['targets']}
                acc = 'pure' if tids == {tid} else ('partial' if tid in tids else 'wrong')
                out[f'link_{kind}_{acc}'] += 1
                if d.get('tier') == 'compatible':
                    out[f'tier_compatible_{kind}'] += 1
                if d['timed']:
                    out['timed'] += 1
                    out[f'timed_{kind}'] += 1
                    out[f'timed_{acc}'] += 1
                    if acc != 'pure':
                        out['wrong_timed'] += 1
                        lists['wrong_timed'].append({'cohort': name, 'event_id': event_id, 'kind': kind, 'class': acc,
                                                     'targets': d['targets']})
                    if timing == sm.NORMALISED and not narrowed:
                        out['gt_fallbacks_timed'] += 1
                    if not (new[0] <= hi and lo <= new[1]):
                        out['misses'] += 1
                        lists['misses'].append({'cohort': name, 'event_id': event_id, 'kind': kind, 'class': acc,
                                                'quality_cases': quality,
                                                'days_outside': round(((new[0] - hi) if new[0] > hi else (lo - new[1]))
                                                                      / e0.DAY, 2)})
                elif d.get('reason') == 'fallback_disjoint':
                    out['fallback_disjoint'] += 1
            elif d['status'] == 'nil':
                has = any(truth_id(e) == tid for e in converted['events'] if e['kind'] in lk.TARGETS[kind])
                out['nil_correct' if not has else 'nil_record_exists'] += 1
                out[f"nil_{d['reason']}"] += 1
            elif d['status'] == 'ambiguous':
                out[f'ambiguous_{kind}'] += 1
                among = any(truth_id(by_id[c]) == tid for c in d['candidate_ids'])
                out['ambiguous_truth_among' if among else 'ambiguous_truth_not_among'] += 1
            if d['status'] != 'linked':
                no_record = not any(truth_id(e) == tid for e in converted['events'] if e['kind'] in lk.TARGETS[kind])
                out['no_record_mentions'] += no_record
                out['no_record_nil'] += no_record and d['status'] == 'nil'
            for lit in d['section']:
                out[f'section_{lit}'] += 1
    return out, lists, widths


def run(cohorts, timing, defect_name=None):
    """Pooled scoring of cohorts [name] under one composition and one planted defect."""
    pooled = Counter()
    lists = {'misses': [], 'wrong_timed': [], 'excluded': [], 'misses_all': []}
    widths = {'before': [], 'after': [], 'before_by_kind': {}, 'after_by_kind': {}}
    per = {}
    before = lk._DEFECT
    lk._DEFECT = defect_name
    try:
        with tempfile.TemporaryDirectory(prefix='e3a-') as tmp:
            for name in cohorts:
                cohort = e0.generate(name, Path(tmp) / 'cohort.json')
                out, found, w = score_cohort(cohort, str(name), timing)
                if defect_name is None and (name == PAGE or name in DEFECT_SEEDS or name in PROBE_SEEDS):
                    out.update(truth_free_check(cohort, timing))
                per[str(name)] = {k: out[k] for k in ('mentions', 'timed', 'misses', 'wrong_timed', 'gt_fallbacks',
                                                      'gt_fallbacks_timed')}
                pooled.update(out)
                for k in lists:
                    lists[k].extend(found[k])
                widths['before'].extend(w['before'])
                widths['after'].extend(w['after'])
                for side in ('before_by_kind', 'after_by_kind'):
                    for kind, values in w[side].items():
                        widths[side].setdefault(kind, []).extend(values)
    finally:
        lk._DEFECT = before
    p = dict(sorted(pooled.items()))
    timed = pooled['timed']
    kinds = sorted(widths['before_by_kind'])
    result = {
        'timing': timing, 'defect': defect_name, 'cohorts': [str(c) for c in cohorts], 'pooled': p,
        'timed_share_of_mentions': timed / pooled['mentions'] if pooled['mentions'] else None,
        'wrong_timed_share': pooled['wrong_timed'] / timed if timed else None,
        'misses_total': len(lists['misses']), 'misses': lists['misses'][:200],
        'wrong_timed': lists['wrong_timed'][:200], 'wrong_timed_total': len(lists['wrong_timed']),
        'excluded': lists['excluded'], 'excluded_total': len(lists['excluded']),
        'misses_all_total': len(lists['misses_all']), 'misses_all': lists['misses_all'][:100],
        'widths': {'before': width_stats(widths['before']), 'after': width_stats(widths['after']),
                   'by_kind': {k: {'before': width_stats(widths['before_by_kind'][k]),
                                   'after': width_stats(widths['after_by_kind'][k])} for k in kinds}},
        'fallback_coverage': (pooled['gt_fallbacks_timed'] / pooled['gt_fallbacks']
                              if pooled['gt_fallbacks'] else None),
        'per_cohort': per}
    return result


def accuracy_block(r):
    """Reported figures from a run's pooled counts: per kind accuracy, NIL and ambiguity."""
    p = r['pooled']
    out = {}
    for kind in lk.TARGETS:
        n = p.get(f'linked_{kind}', 0)
        out[kind] = {'mentions': p.get(f'mentions_{kind}', 0), 'linked': n, 'timed': p.get(f'timed_{kind}', 0),
                     'pure': p.get(f'link_{kind}_pure', 0), 'partial': p.get(f'link_{kind}_partial', 0),
                     'wrong': p.get(f'link_{kind}_wrong', 0), 'ambiguous': p.get(f'ambiguous_{kind}', 0),
                     'tier_compatible': p.get(f'tier_compatible_{kind}', 0),
                     'accuracy': p.get(f'link_{kind}_pure', 0) / n if n else None}
    nil = p.get('nil_correct', 0) + p.get('nil_record_exists', 0)
    out['nil'] = {'n': nil, 'precision': p.get('nil_correct', 0) / nil if nil else None,
                  'recall': p.get('no_record_nil', 0) / p['no_record_mentions'] if p.get('no_record_mentions') else None,
                  'by_reason': {k[4:]: v for k, v in p.items() if k.startswith('nil_') and k not in (
                      'nil_correct', 'nil_record_exists')}}
    out['ambiguous'] = {'n': p.get('status_ambiguous', 0), 'truth_among_candidates': p.get('ambiguous_truth_among', 0),
                        'truth_not_among': p.get('ambiguous_truth_not_among', 0)}
    out['status'] = {k[7:]: v for k, v in p.items() if k.startswith('status_')}
    return out


def section_block(r):
    p = r['pooled']
    return {'literals_in_pinned_rules': lk.section_literals(), 'matched': {k[8:]: v for k, v in p.items()
                                                                          if k.startswith('section_')},
            'medication_mentions_in_a_marked_sentence': p.get('medication_in_section', 0),
            'mentions_in_a_current_medication_sentence': p.get('current_medication_sentence', 0),
            'of_those_marked_by_the_pinned_rules': p.get('current_medication_marked', 0)}


def rules_of(results, defects):
    """Rules 3 to 6 judged on the ruled run's results (a dict timing -> run) and defect runs."""
    r3 = {t: {'misses': r['misses_total'], 'excluded': r['excluded_total'],
              'excluded_bound': MAX_EXCLUDED_SHARE * r['pooled'].get('timed', 0),
              'timed': r['pooled'].get('timed', 0),
              'met': r['misses_total'] == 0 and r['excluded_total'] <= MAX_EXCLUDED_SHARE * r['pooled'].get('timed', 0)}
          for t, r in results.items()}
    r4 = {t: {'timed': r['pooled'].get('timed', 0), 'wrong_timed': r['wrong_timed_total'],
              'share': r['wrong_timed_share'],
              'met': (r['wrong_timed_share'] or 0) <= MAX_WRONG_TIMED_SHARE} for t, r in results.items()}
    r5 = {'every_cohort_has_timed': all(c['timed'] > 0 for r in results.values() for c in r['per_cohort'].values()),
          'fallback_coverage': results[sm.NORMALISED]['fallback_coverage']}
    r5['met'] = r5['every_cohort_has_timed'] and (r5['fallback_coverage'] or 0) >= MIN_FALLBACK_COVERAGE
    r6 = {}
    for name in lk.RULED_DEFECTS:
        runs = defects[name]
        r6[name] = {t: {'misses': d['misses_total'], 'wrong_timed_share': d['wrong_timed_share']} for t, d in runs.items()}
        if name == 'wrong_target':
            r6[name]['caught'] = all(d['misses_total'] >= 1 and (d['wrong_timed_share'] or 0) > MAX_WRONG_TIMED_SHARE
                                     for d in runs.values())
        else:
            r6[name]['caught'] = any(d['misses_total'] >= 1 for d in runs.values())
    r6['met'] = all(r6[n]['caught'] for n in lk.RULED_DEFECTS)
    r1 = {t: {'checked': r['pooled'].get('truth_free_checked', 0), 'differs': r['pooled'].get('truth_free_differs', 0),
              'met': r['pooled'].get('truth_free_checked', 0) > 0 and r['pooled'].get('truth_free_differs', 0) == 0}
          for t, r in results.items()}
    return {'rule1_truth_free_behaviour': r1, 'rule3_soundness': r3, 'rule4_wrong_timed': r4, 'rule5_coverage': r5, 'rule6_defects': r6}


def result_digest(report):
    body = {k: v for k, v in report.items() if k not in ('result_sha256',)}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def build_report(cohorts, defect_cohorts, ruled):
    results = {t: run(cohorts, t) for t in TIMINGS}
    defects = {}
    for name in lk.DEFECTS:
        defects[name] = {t: run(defect_cohorts, t, name) for t in TIMINGS}
        print(f"{name}: misses {[defects[name][t]['misses_total'] for t in TIMINGS]}, wrong share "
              f"{[round(defects[name][t]['wrong_timed_share'] or 0, 4) for t in TIMINGS]}", file=sys.stderr)
    judged = rules_of(results, defects)
    report = {
        'profile': 'e3a-linker-1.0', 'ruled': ruled, 'rule': lk.RULE_TEXT,
        'cohorts': [str(c) for c in cohorts], 'defect_cohorts': [str(c) for c in defect_cohorts],
        'judged': judged,
        'met': (all(v['met'] for v in judged['rule1_truth_free_behaviour'].values())
                and all(v['met'] for v in judged['rule3_soundness'].values())
                and all(v['met'] for v in judged['rule4_wrong_timed'].values())
                and judged['rule5_coverage']['met'] and judged['rule6_defects']['met']),
        'results': {t: {k: v for k, v in r.items()} for t, r in results.items()},
        'accuracy': {t: accuracy_block(r) for t, r in results.items()},
        'medication_sections': {t: section_block(r) for t, r in results.items()},
        'defects': {n: {t: {k: d[k] for k in ('misses_total', 'wrong_timed_total', 'wrong_timed_share',
                                              'timed_share_of_mentions', 'misses', 'fallback_coverage')}
                        | {'timed': d['pooled'].get('timed', 0), 'mentions': d['pooled'].get('mentions', 0),
                           'ambiguous': d['pooled'].get('status_ambiguous', 0),
                           'linked': sum(d['pooled'].get(f'linked_{k}', 0) for k in lk.TARGETS)}
                        for t, d in runs.items()} for n, runs in defects.items()},
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    for n, runs in report['defects'].items():
        for t in runs:
            runs[t]['misses'] = runs[t]['misses'][:3]
    report['result_sha256'] = result_digest(report)
    return report


def write(output, report):
    text = json.dumps(report, indent=1) + '\n'
    if output:
        Path(output).write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)


def summary(report):
    j = report['judged']
    lines = []
    for t in TIMINGS:
        r = report['results'][t]
        p = r['pooled']
        lines.append(f"{t}: mentions {p.get('mentions')}, timed {p.get('timed', 0)}, wrong timed {r['wrong_timed_total']}, "
                     f"misses {r['misses_total']}, width median {r['widths']['before']['median_days']} -> "
                     f"{r['widths']['after']['median_days']}, p90 {r['widths']['before']['p90_days']} -> "
                     f"{r['widths']['after']['p90_days']}")
    lines.append(f"fallback coverage {j['rule5_coverage']['fallback_coverage']}; met {report['met']}")
    print('\n'.join(lines), file=sys.stderr)


def probe(args):
    cohorts = seeds_of(args.seeds) if args.seeds else PROBE_SEEDS
    report = build_report(cohorts, cohorts, ruled=False)
    write(args.output, report)
    summary(report)


def ruled(args):
    report = build_report(((PAGE,) + RULED_SEEDS), DEFECT_SEEDS, ruled=True)
    write(args.output or str(ROOT / REPORT), report)
    summary(report)


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = result_digest(a) == a.get('result_sha256') == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


def importers(root=ROOT):
    """The files outside tests and E3a's own that import `mention_link` or `e3_evaluate` (rule 8, structurally)."""
    import ast
    names = ('mention_link', 'e3_evaluate')
    allowed = {'tools/e3_evaluate.py', 'patterns/mention_link.py'}
    found = []
    for path in sorted(list((root / 'patterns').rglob('*.py')) + list((root / 'tools').rglob('*.py'))
                       + list((root / 'demos').rglob('*.py'))):
        rel = path.relative_to(root).as_posix()
        if rel in allowed or Path(rel).name.startswith('test_') or 'node_modules' in rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ''] + [a.name for a in node.names] if isinstance(node, ast.ImportFrom) else [])
            if any(m.split('.')[-1] in names for m in mods):
                found.append(rel)
                break
    return found


def changed_since(base):
    run_git = lambda *a: subprocess.run(['git', *a], cwd=ROOT, check=True, capture_output=True, text=True).stdout  # noqa: E731
    return sorted(set(run_git('diff', '--name-only', base).split())
                  | set(run_git('ls-files', '--others', '--exclude-standard').split()))


def structure(args):
    changed = changed_since(args.base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    report = {'base': args.base, 'changed': changed, 'outside_allowed': stray, 'importers': importers(),
              'met': not stray and not importers()}
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('probe')
    p.add_argument('--seeds')
    p.add_argument('--output')
    p = sub.add_parser('ruled')
    p.add_argument('--output')
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base', default=BASE)
    args = parser.parse_args(argv)
    return {'probe': probe, 'ruled': ruled, 'same': same, 'structure': structure}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
