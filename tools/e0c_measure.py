#!/usr/bin/env python3
"""E0c's measurements: `normalised_v2` (`patterns/mention_time2.py`, through `patterns/synthetic_mentions2.py`) scored against
the truth, on generator cohorts and on AI-written letters.

    python tools/e0c_measure.py soundness [--committed] [--seeds A-B] [--defect NAME] [--output FILE]   # generator cohorts
    python tools/e0c_measure.py defects [--committed] [--seeds A-B] [--output FILE]                      # each planted defect
    python tools/e0c_measure.py probe [--letters DIR] [--output FILE]    # development letters only (Claude r4, GPT G01 and G04)
    python tools/e0c_measure.py letters [--letters DIR] [--output FILE]  # the ruled letter set `gpt-h` (NOT run before the ruled run)
    python tools/e0c_measure.py structure [--base REF]                   # the branch's scope, structurally
    python tools/e0c_measure.py same A B                                 # two reports, one result_sha256
    python tools/e0c_measure.py arms | fidelity | ruled                  # stubs at checkpoint 1

This tool scores; it is the only E0c code that reads the generator's truth and the letters' keys. The normaliser and the wrapper
never do.

**Firewall.** `probe` loads only the development letters, through `e1d_evaluate.load_set` with an explicit allow-list: the whole
Claude r4 set and GPT patients G01 and G04 (`DEVELOPMENT_GPT`). It prints aggregates, and for each soundness miss the
annotation's time phrase and its span cut to 60 characters (E1d's report style), never a letter. `letters` is the only command
that reads `gpt-h`, through its own loader (`load_set_h`); no other command calls it, and a test checks that `probe` never
asks for any other patient.

**Scoring** (E1d's conventions): the reference day is the truth event's `day` for every `which`; excluded are `anaphor`,
`routine`, `not_in_timeline`, family rows and mentions that are not present about the patient. A *pin* narrows: a two-sided
range strictly inside D30's. An *upper* or *lower* bound is reported apart. Every narrowed range, of any bound, must meet the
reference day.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1d_evaluate as e1d  # noqa: E402
import e3_evaluate as e3  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import mention_time2 as mt2  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402
from patterns import synthetic_mentions2 as sm2  # noqa: E402

LETTERS = Path.home() / 'ptm-local/letters'
DEVELOPMENT_GPT = e1d.DEVELOPMENT_GPT           # ('G01', 'G04'): the only GPT patients `probe` may load
DEVELOPMENT_SETS = {'gpt': list(DEVELOPMENT_GPT), 'claude': None}
SETS = {'gpt-h': {'dir': 'frozen/gpt-h-r1', 'key': 'key-gpt-h.json', 'list': 'frozen/gpt-h-r1.sha256'}}
LANGUAGES = ('en', 'nl', 'fr')
LIST_REASONS = ('event_relative', 'duration', 'vague', 'planned_future', 'unparsed_time_token')
SPAN_SHOWN = e1d.SPAN_SHOWN
SOUNDNESS_SEEDS = tuple(range(7301, 7401))   # ruled seeds: never run before the ruled run
DEFECT_SEEDS = tuple(range(7301, 7331))
MAX_EXCLUDED_SHARE = e0.MAX_EXCLUDED_SHARE
MIN_PINS_PER_LANGUAGE = 30
REPORTS = {'soundness': 'verification/e0c-soundness-report.json', 'defects': 'verification/e0c-defects-report.json',
           'letters': 'verification/e0c-letters-report.json', 'arms': 'verification/e0c-arms-report.json',
           'fidelity': 'verification/e0c-fidelity-report.json'}
ARTIFACTS = tuple(sorted({
    'tools/e0c_measure.py', 'patterns/mention_time2.py', 'patterns/synthetic_mentions2.py',
    'patterns/data/mention_time2/blind-r1.json', 'patterns/data/mention_time2/cldr-49.0.0.json',
    'patterns/data/mention_time2/cldr-pin.json', 'patterns/data/mention_time2/dev-refusals.json',
    'patterns/data/mention_time2/LICENSE-CLDR', 'tools/extract_cldr_e0c.py', 'tools/e0_measure.py',
    'tools/e1d_evaluate.py', 'tools/e3d_measure.py', 'patterns/mention_link.py', 'patterns/mention_layer.py',
    'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py', 'patterns/store_conditions_gene.py',
    'demos/mockups/synthetic/generate.py'}))
# Latency is structural: from the merge base with origin/main this branch may change only these paths.
ALLOWED_CHANGES = (
    'tools/e0c_measure.py', 'tools/test_e0c_measure.py', 'tools/extract_cldr_e0c.py', *REPORTS.values(),
    'patterns/mention_time2.py', 'patterns/test_mention_time2.py', 'patterns/synthetic_mentions2.py',
    'patterns/data/mention_time2/blind-r1.json', 'patterns/data/mention_time2/cldr-49.0.0.json',
    'patterns/data/mention_time2/cldr-pin.json', 'patterns/data/mention_time2/dev-refusals.json',
    'patterns/data/mention_time2/LICENSE-CLDR',
    # import allow-lists and importer checks of earlier increments (bound by no report; additions only)
    'patterns/test_synthetic_mentions.py', 'patterns/test_mention_layer.py', 'patterns/test_mention_link.py',
    'tools/test_e1_measure.py', 'tools/test_e3_evaluate.py', 'tools/test_e3_measure.py', 'tools/test_e5_measure.py',
    'tools/test_e3d_measure.py', 'tools/test_e1d_evaluate.py', 'tools/check_test_counts.py', 'docs/status.md',
    'verification/test-count-report.json', '.github/workflows/execution-store.yml',
    'docs/decisions/engine-increment-log.md')


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def artifacts():
    return {f: sha256_bytes((ROOT / f).read_bytes()) for f in ARTIFACTS if (ROOT / f).exists()}


def quantile(values, q):
    return e0._quantile(values, q)


# --------------------------------------------------------------------------------------------------------------------
# The generator: rule 1 (soundness) and the planted defects.

def defect(name):
    """Context manager: the planted defect `name` in force in the normaliser."""
    from contextlib import contextmanager

    @contextmanager
    def ctx():
        before = mt2._DEFECT
        mt2._DEFECT = name
        try:
            yield
        finally:
            mt2._DEFECT = before
    return ctx()


def narrowed_by(cohort, version):
    """{event_id: start} of the narrowed mention events of a cohort under v1 or v2, and the fallback counts."""
    skipped, counts = {}, {}
    if version == 'v1':
        out = list(sm.iter_patients(cohort, skipped, sm.NORMALISED, counts=counts))
    else:
        base = sm2.NormalisedBase(si, cohort['concepts'])
        out = list(sm.iter_patients(cohort, skipped, sm2.NORMALISED2, base=base))
        counts = base.counts
    narrowed = {e['event_id']: (e['start'], e['evidence']['mention_time']) for p in out for e in p['events']
                if e['kind'] == 'mention' and 'mention_time' in e['evidence']}
    return out, narrowed, counts


def score_cohort(cohort, name, compare_v1=True):
    """Rule 1 on one cohort under v2 (the own-annotations layer through `NormalisedBase`): (summary, misses, widths, excluded)."""
    out = Counter()
    misses, excluded = [], []
    widths = {'d30': [], 'v2': [], 'd30_of_narrowed': [], 'narrowed': []}
    rules, bounds = Counter(), Counter()
    ancestors = si.ancestor_closure(cohort['concepts'])
    converted, narrowed, counts = narrowed_by(cohort, 'v2')
    classes = Counter()
    v1 = narrowed_by(cohort, 'v1')[1] if compare_v1 else {}
    for patient, conv in zip(sorted(cohort['patients'], key=lambda p: p['patient_id']), converted):
        records = {r['record_id']: r for r in patient['records']}
        floor = si.earliest(patient)
        for event in conv['events']:
            if event['kind'] != 'mention':
                continue
            record_id, i = event['event_id'].split('/', 1)[1].split('#m')
            record, i = records[record_id], int(i)
            d30 = [floor, si.micros(record['occurred']['latest'])]
            start = event['start']
            timing = event['evidence'].get('mention_time')
            out['mentions'] += 1
            try:
                lo, hi = e0.truth_day(patient, record, i, ancestors)
            except e0.Refused as refused:
                out[f'refused_{refused.code}'] += 1
                lo = hi = None
                if timing:
                    out['excluded_narrowed'] += 1
                    excluded.append({'cohort': name, 'event_id': event['event_id'], 'refusal': refused.code,
                                     'rule': timing['rule'], 'bound': timing['bound']})
            widths['d30'].append(e0.days_covered(d30))
            widths['v2'].append(e0.days_covered(start))
            old = v1.get(event['event_id'])
            if timing:
                out['narrowed'] += 1
                rules[timing['rule']] += 1
                bounds[timing['bound']] += 1
                widths['narrowed'].append(e0.days_covered(start))
                widths['d30_of_narrowed'].append(e0.days_covered(d30))
                if lo is not None and not (start[0] <= hi and lo <= start[1]):
                    out['misses'] += 1
                    misses.append({'cohort': name, 'event_id': event['event_id'], 'rule': timing['rule'],
                                   'bound': timing['bound'], 'expression': timing['expression'],
                                   'days_outside': round(((start[0] - hi) if start[0] > hi else (lo - start[1])) / e0.DAY, 2)})
            if compare_v1:
                if old and timing:
                    a, b = e0.days_covered(old[0]), e0.days_covered(start)
                    classes['both_v2_narrower' if b < a else 'both_v2_wider' if b > a else 'both_same'] += 1
                elif old:
                    classes['v1_only'] += 1
                    classes[f"v1_only_rule_{old[1]['rule']}"] += 1
                elif timing:
                    classes['v2_only'] += 1
            if lo is not None and not (d30[0] <= hi and lo <= d30[1]):
                out['d30_misses'] += 1
    out['v1_narrowed'] = len(v1)
    summary = {**dict(out), 'narrowed_by_rule': dict(sorted(rules.items())), 'narrowed_by_bound': dict(sorted(bounds.items())),
               'wrapper_counts': dict(sorted(counts.items())), 'versus_v1': dict(sorted(classes.items()))}
    return summary, misses, widths, excluded


def soundness_run(cohorts, defect_name=None, compare_v1=True):
    pooled, per, all_misses, all_excluded = Counter(), {}, [], []
    widths = {'d30': [], 'v2': [], 'd30_of_narrowed': [], 'narrowed': []}
    rules, bounds, wrapper, versus = Counter(), Counter(), Counter(), Counter()
    with tempfile.TemporaryDirectory(prefix='e0c-soundness-') as tmp, defect(defect_name):
        for name in cohorts:
            cohort = e0.generate(name, Path(tmp) / 'cohort.json')
            summary, misses, w, excluded = score_cohort(cohort, str(name), compare_v1)
            per[str(name)] = {k: v for k, v in summary.items() if k in ('mentions', 'narrowed', 'misses', 'v1_narrowed')}
            for k, v in summary.items():
                if isinstance(v, int):
                    pooled[k] += v
            rules.update(summary['narrowed_by_rule'])
            bounds.update(summary['narrowed_by_bound'])
            wrapper.update(summary['wrapper_counts'])
            versus.update(summary['versus_v1'])
            all_misses.extend(misses)
            all_excluded.extend(excluded)
            for k in widths:
                widths[k].extend(w[k])
    stats = {k: {'median_days': statistics.median(v) if v else None, 'p90_days': quantile(v, 0.9), 'n': len(v)}
             for k, v in widths.items()}
    return {'cohorts': [str(c) for c in cohorts], 'defect': defect_name, 'pooled': dict(pooled),
            'narrowed_share': pooled['narrowed'] / pooled['mentions'] if pooled['mentions'] else None,
            'narrowed_by_rule': dict(sorted(rules.items())), 'narrowed_by_bound': dict(sorted(bounds.items())),
            'wrapper_counts': dict(sorted(wrapper.items())), 'versus_v1': dict(sorted(versus.items())),
            'widths': stats, 'misses': all_misses[:200], 'misses_total': len(all_misses),
            'refusals': {k[len('refused_'):]: v for k, v in sorted(pooled.items()) if k.startswith('refused_')},
            'excluded': all_excluded, 'excluded_total': len(all_excluded),
            'excluded_bound': MAX_EXCLUDED_SHARE * pooled['narrowed'],
            'd30_misses': pooled['d30_misses'],
            'met': (pooled['misses'] == 0 and pooled['d30_misses'] == 0
                    and len(all_excluded) <= MAX_EXCLUDED_SHARE * pooled['narrowed']),
            'per_cohort': per}


def cohorts_of(args, default):
    """The cohorts to run: `--committed` (the page's cohort) and `--seeds`; the ruled seeds (`default`) only with `--ruled`, so a
    development run can never fall back to them."""
    out = [e0.COMMITTED] if args.committed else []
    out += list(e0.seeds_of(args.seeds)) if args.seeds else []
    if args.ruled:
        out += [s for s in default if s not in out]
    if not out:
        raise SystemExit('name the cohorts: --committed, --seeds A-B, or --ruled (the ruled seeds, once)')
    return out


def soundness(args):
    report = soundness_run(cohorts_of(args, SOUNDNESS_SEEDS), args.defect)
    report.update(profile='e0c-mention-time-soundness-1.0', artifacts=artifacts(), contains_patient_level_data=False,
                  rule=('E0c rule 1: every present letter mention about the patient converted under normalised_v2 through '
                        'NormalisedBase (own-annotations layer); a narrowed range of any bound that does not meet its truth '
                        'event\'s day is a miss (0 allowed); D30 fallbacks 0 misses; a narrowed mention the scorer refuses is '
                        'listed and left out, at most 0.1%'),
                  lexicons=mt2.lexicon_digests())
    report['result_sha256'] = digest({k: report[k] for k in ('pooled', 'narrowed_by_rule', 'misses', 'widths', 'versus_v1')})
    write(args.output, report)
    p = report['pooled']
    print(f"mentions {p.get('mentions')}, narrowed {p.get('narrowed')} (v1 {p.get('v1_narrowed')}), by bound "
          f"{report['narrowed_by_bound']}, misses {report['misses_total']}, excluded {report['excluded_total']}, "
          f"d30 misses {report['d30_misses']}; median days D30 {report['widths']['d30']['median_days']} -> "
          f"{report['widths']['v2']['median_days']}", file=sys.stderr)


def defects(args):
    cohorts = cohorts_of(args, DEFECT_SEEDS)
    found = {}
    for name in mt2.DEFECTS:
        r = soundness_run(cohorts, name, compare_v1=False)
        found[name] = {'misses': r['misses_total'], 'caught': r['misses_total'] > 0, 'example': r['misses'][:3]}
        print(f'{name}: {r["misses_total"]} misses', file=sys.stderr)
    write(args.output, {'profile': 'e0c-mention-time-defects-1.0', 'cohorts': [str(c) for c in cohorts],
                        'rule': 'E0c rule 4: on the generator cohorts naive_years, month_off_by_one and rounding_only each '
                                'give at least one miss; every defect is reported', 'defects': found,
                        'met': all(found[n]['caught'] for n in ('naive_years', 'month_off_by_one', 'rounding_only')),
                        'artifacts': artifacts(), 'contains_patient_level_data': False})


# --------------------------------------------------------------------------------------------------------------------
# Letters.

def load_set_h(root, patients=None):
    """(key, {(label, visit): letter}, {file: sha256}) of the ruled set `gpt-h` (E1d's loader, with this tool's SETS). Only
    `letters` and `fidelity` call it; every file's digest is checked against the frozen list."""
    root = Path(root)
    spec = SETS['gpt-h']
    key = json.loads((root / spec['key']).read_bytes())
    frozen = {}
    for line in (root / spec['list']).read_text(encoding='utf-8').splitlines():
        if line.strip():
            digest_, _, file = line.partition('  ')
            frozen[file.strip()] = digest_.strip()
    letters, digests = {}, {}
    for label in sorted(key['patients']):
        if patients is not None and label not in patients:
            continue
        for visit in sorted(key['patients'][label]['visits']):
            file = f'{key["set"]}-{label}-{visit}.json'
            data = (root / spec['dir'] / file).read_bytes()
            digests[file] = sha256_bytes(data)
            if frozen.get(file) != digests[file]:
                raise ValueError(f'LETTER_DIGEST:{file}')
            letters[(label, visit)] = json.loads(data.decode('utf-8'))
    return key, letters, digests


def build_cases_h(root, tmp):
    key, letters, _ = load_set_h(root)
    generated, cases = {}, []
    for label in sorted(key['patients']):
        kp = key['patients'][label]
        if kp['seed'] not in generated:
            generated[kp['seed']] = e0.generate(kp['seed'], Path(tmp) / f'cohort-{kp["seed"]}.json')
        cohort, meta = e1d.substitute(generated[kp['seed']], label, kp, {v: letters[(label, v)] for v in kp['visits']})
        cases.append(e1d.Case('gpt-h', label, kp['language'], cohort, meta, set(meta)))
    return cases


def arm(patient, record, previous, span, kind, others, d30):
    """(start range or None, rule or reason, bound or None) under `normalised_v2`, clamped to D30's."""
    got = mt2.normalise(record['text'], span, record['occurred'], patient['birth_date'], previous, kind=kind, others=others)
    if 'reason' in got:
        return None, got['reason'], None
    lo, hi = max(d30[0], si.micros(got['earliest'])), min(d30[1], si.micros(got['latest']))
    return ([lo, hi], got['rule'], got['bound']) if lo <= hi else (None, 'outside_d30', None)


def time_rows(case):
    """One row per gold mention that has a truth day and is present about the patient (arm GT, gold mentions, v2)."""
    cohort = case.cohort
    patient = cohort['patients'][0]
    previous = sm.previous_letters(patient)
    rows = []
    for record in patient['records']:
        if record['kind'] not in si.MENTION_KINDS or record['record_id'] not in case.meta:
            continue
        meta = case.meta[record['record_id']]
        prev = previous[(record['source'], record['record_id'])]
        d30 = [si.earliest(patient), si.micros(record['occurred']['latest'])]
        for gi, g in enumerate(record['mentions']):
            m = meta['mentions'][gi]
            if not e1d.eligible_for_timing(m):
                continue
            lo, hi = e0.day_bounds(patient, m['day'])
            span, kind, others = sm2.mention_inputs(record, gi, cohort['concepts'])
            start, why, bound = arm(patient, record, prev, span, kind, others, d30)
            trig = mt2.trigger(record['text'], span) if start is None and why in LIST_REASONS else None
            miss = start is not None and not (start[0] <= hi and lo <= start[1])
            strict = start is not None and bound == 'pin' and (start[0] > d30[0] or start[1] < d30[1])
            rows.append({'set': case.set_name, 'patient': case.label, 'visit': meta['visit'], 'language': meta['language'],
                         'concept_kind': kind, 'which': m['which'], 'narrowed': start is not None, 'rule': why,
                         'bound': bound, 'pin': strict, 'miss': miss, 'has_phrase': bool(m['time_phrase']),
                         'width_days': e0.days_covered(start or d30), 'd30_days': e0.days_covered(d30),
                         'time_phrase': m['time_phrase'], 'span': m['text'][:SPAN_SHOWN], 'trigger': trig})
    return rows


def summarise(rows):
    """The figures for a list of rows."""
    out = {}
    for name, part in [('all', rows)] + [(lang, [r for r in rows if r['language'] == lang]) for lang in LANGUAGES]:
        if not part:
            continue
        narrowed = [r for r in part if r['narrowed']]
        pins = [r for r in part if r['pin']]
        misses = [r for r in part if r['miss']]
        phrase_untimed = [r for r in part if r['has_phrase'] and not r['narrowed']]
        out[name] = {
            'scored': len(part), 'with_time_phrase': sum(r['has_phrase'] for r in part), 'pins': len(pins),
            'pin_rate': round(len(pins) / len(part), 4), 'narrowed_any_bound': len(narrowed),
            'upper': sum(r['bound'] == 'upper' for r in narrowed), 'lower': sum(r['bound'] == 'lower' for r in narrowed),
            'pin_bound_not_strict': sum(r['bound'] == 'pin' and not r['pin'] for r in narrowed),
            'misses': len(misses),
            'refusals_by_reason': dict(sorted(Counter(r['rule'] for r in part if not r['narrowed']).items())),
            'phrase_gold_untimed_by_reason': dict(sorted(Counter(r['rule'] for r in phrase_untimed).items())),
            'refusal_triggers': dict(sorted(Counter(r['trigger'] for r in part if r.get('trigger')).items())),
            'pins_by_rule': dict(sorted(Counter(r['rule'] for r in pins).items())),
            'pins_by_kind': dict(sorted(Counter(r['concept_kind'] for r in pins).items())),
            'width_median_days': quantile([r['width_days'] for r in part], 0.5),
            'd30_median_days': quantile([r['d30_days'] for r in part], 0.5),
            'miss_list': [{k: r[k] for k in ('set', 'patient', 'visit', 'language', 'which', 'concept_kind', 'rule', 'bound',
                                             'time_phrase', 'span')} for r in misses]}
    return out


def wilson_upper(k, n, z=1.96):
    """One-sided-style upper end of the Wilson interval for k of n (a pin rate's plausible ceiling)."""
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return round(min(1.0, centre + half), 4)


def wilson_lower(k, n, z=1.96):
    if n == 0:
        return None
    p = k / n
    centre = (p + z * z / (2 * n)) / (1 + z * z / n)
    half = z * ((p * (1 - p) / n + z * z / (4 * n * n)) ** 0.5) / (1 + z * z / n)
    return round(max(0.0, centre - half), 4)


def probe_rows(root):
    """The rows of the development letters: the Claude r4 set and GPT G01, G04 (explicit allow-list), under v2. The list is
    fixed here; nothing else is loaded."""
    rows = []
    with tempfile.TemporaryDirectory(prefix='e0c-probe-') as tmp:
        for set_name, patients in DEVELOPMENT_SETS.items():
            assert set_name in ('gpt', 'claude') and (patients is None or set(patients) == {'G01', 'G04'})
            for case in e1d.build_cases(root, set_name, patients, tmp):
                rows.extend(time_rows(case))
    return rows


def probe(args):
    """Development probe: v2's pinned rate per scored mention by language on the development letters, soundness, and each
    planted defect's misses on them."""
    root = Path(args.letters)
    rows = probe_rows(root)
    by_set = {s: summarise([r for r in rows if r['set'] == s]) for s in DEVELOPMENT_SETS}
    pooled = summarise(rows)
    for lang, f in pooled.items():
        f['pin_rate_wilson_95'] = [wilson_lower(f['pins'], f['scored']), wilson_upper(f['pins'], f['scored'])]
        f['expected_pins_on_240_per_language'] = round(f['pin_rate'] * 240, 1) if lang != 'all' else None
    defect_misses = {}
    for name in mt2.DEFECTS:
        with defect(name):
            drows = probe_rows(root)
        defect_misses[name] = {'misses': sum(r['miss'] for r in drows),
                               'by_language': dict(sorted(Counter(r['language'] for r in drows if r['miss']).items()))}
    out = {'kind': 'development_probe', 'development_patients': {'gpt': list(DEVELOPMENT_GPT), 'claude': 'all'},
           'pooled': pooled, 'by_set': by_set, 'defects_on_development_letters': defect_misses,
           'lexicons': mt2.lexicon_digests()}
    if args.output:
        Path(args.output).write_text(json.dumps(out, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    brief = {n: {k: v for k, v in f.items() if k != 'miss_list'} for n, f in pooled.items()}
    print(json.dumps({'pooled': brief, 'defects': defect_misses}, sort_keys=True, ensure_ascii=False, indent=1))
    for r in pooled['all']['miss_list']:
        print('MISS', json.dumps(r, ensure_ascii=False, sort_keys=True))
    return out


def letters(args):
    """Rules 2 to 4 on the ruled set (arm GT, v2). NOT run before the ruled run."""
    root = Path(args.letters)
    with tempfile.TemporaryDirectory(prefix='e0c-letters-') as tmp:
        rows = [r for case in build_cases_h(root, tmp) for r in time_rows(case)]
    summary = summarise(rows)
    defect_misses = {}
    for name in mt2.DEFECTS:
        with defect(name):
            with tempfile.TemporaryDirectory(prefix='e0c-letters-') as tmp:
                defect_misses[name] = sum(r['miss'] for case in build_cases_h(root, tmp) for r in time_rows(case))
    _, _, digests = load_set_h(root)
    report = {'profile': 'e0c-letters-1.0', 'results': summary, 'defects': defect_misses,
              'letters_sha256': {Path(f).stem: d for f, d in digests.items()},
              'rules': {'soundness': summary['all']['misses'] == 0 and all(summary[l]['misses'] == 0 for l in LANGUAGES),
                        'non_vacuity': all(summary[l]['pins'] >= MIN_PINS_PER_LANGUAGE for l in LANGUAGES),
                        'scorer_sees_misses': defect_misses['whole_clause'] >= 1 and defect_misses['role_blind'] >= 1},
              'lexicons': mt2.lexicon_digests(), 'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(report['rules'].values())
    report['result_sha256'] = digest({k: report[k] for k in ('results', 'defects', 'letters_sha256')})
    write(args.output or REPORTS['letters'], report)
    return 0 if report['met'] else 1


# --------------------------------------------------------------------------------------------------------------------
# Structure, reproducibility and the later commands.

def digest(value):
    return sha256_bytes(json.dumps(value, sort_keys=True, ensure_ascii=False).encode('utf-8'))


def write(output, report):
    text = json.dumps(report, indent=1, sort_keys=False, ensure_ascii=False) + '\n'
    if output:
        Path(output).write_text(text, encoding='utf-8')
    else:
        sys.stdout.write(text)


def importers(module, root=ROOT):
    """The files outside tests that import `module` (its last name segment)."""
    import ast
    found = []
    for path in sorted(list((root / 'patterns').rglob('*.py')) + list((root / 'tools').rglob('*.py'))
                       + list((root / 'demos').rglob('*.py'))):
        rel = path.relative_to(root).as_posix()
        if Path(rel).name.startswith('test_') or 'node_modules' in rel:
            continue
        try:
            tree = ast.parse(path.read_text(encoding='utf-8'))
        except (SyntaxError, UnicodeDecodeError):
            continue
        for node in ast.walk(tree):
            mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                    else [node.module or ''] + [a.name for a in node.names] if isinstance(node, ast.ImportFrom) else [])
            if any(m.split('.')[-1] == module for m in mods):
                found.append(rel)
                break
    return found


def merge_base():
    run = subprocess.run(['git', 'merge-base', 'HEAD', 'origin/main'], cwd=ROOT, capture_output=True, text=True)
    if run.returncode or not run.stdout.strip():
        return None, 'origin/main is not available in this clone'
    return run.stdout.strip(), None


def structure_report(base=None):
    """The merge base with origin/main is required (without it the result is `met: false`). The branch may change only
    `ALLOWED_CHANGES`; no module imports this tool; the only importers of `mention_time2` are `synthetic_mentions2` and this
    tool."""
    reason = None
    if base is None:
        base, reason = merge_base()
    importing_tool = importers('e0c_measure')
    importing_time2 = importers('mention_time2')
    allowed_importers = {'patterns/synthetic_mentions2.py', 'tools/e0c_measure.py'}
    stray_importers = sorted(set(importing_time2) - allowed_importers)
    if base is None:
        return {'base': None, 'skipped': reason, 'importers_of_tool': importing_tool,
                'importers_of_mention_time2': importing_time2, 'met': False}
    changed = e3.changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers_of_tool': importing_tool,
            'importers_of_mention_time2': importing_time2, 'stray_importers_of_mention_time2': stray_importers,
            'met': not stray and not importing_tool and not stray_importers}


def structure(args):
    report = structure_report(args.base)
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = a.get('result_sha256') is not None and a.get('result_sha256') == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


def not_yet(name):
    def run(args):
        raise SystemExit(f'e0c_measure {name}: not implemented at checkpoint 1')
    return run


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('soundness', 'defects'):
        p = sub.add_parser(name)
        p.add_argument('--seeds')
        p.add_argument('--output')
        p.add_argument('--committed', action='store_true', help='also the generator\'s default seed (the page\'s cohort)')
        p.add_argument('--ruled', action='store_true', help='the ruled seeds (the ruled run only)')
        if name == 'soundness':
            p.add_argument('--defect', choices=mt2.DEFECTS)
    for name in ('probe', 'letters'):
        p = sub.add_parser(name)
        p.add_argument('--letters', default=str(LETTERS))
        p.add_argument('--output')
    for name in ('arms', 'fidelity', 'ruled'):
        sub.add_parser(name)
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return {'soundness': lambda a: soundness(a) or 0, 'defects': lambda a: defects(a) or 0, 'probe': lambda a: probe(a) and 0,
            'letters': letters, 'structure': structure, 'same': same, 'arms': not_yet('arms'),
            'fidelity': not_yet('fidelity'), 'ruled': not_yet('ruled')}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
