#!/usr/bin/env python3
"""E0c's measurements: `normalised_v2` (`patterns/mention_time2.py`, through `patterns/synthetic_mentions2.py`) scored against
the truth, on generator cohorts and on AI-written letters.

    python tools/e0c_measure.py soundness [--committed] [--seeds A-B] [--defect NAME] [--output FILE]   # generator cohorts
    python tools/e0c_measure.py defects [--committed] [--seeds A-B] [--output FILE]                      # each planted defect
    python tools/e0c_measure.py probe [--letters DIR] [--output FILE]    # development letters only (Claude r4, GPT G01 and G04)
    python tools/e0c_measure.py letters [--letters DIR] [--output FILE]  # the ruled letter set `gpt-h` (NOT run before the ruled run)
    python tools/e0c_measure.py arms [--committed] [--seeds A-B] [--node PATH] [--output FILE]  # end-to-end, anchored templates
    python tools/e0c_measure.py deletion [--committed] [--seeds A-B]     # rule 5: the output without truth, cases, links, annotations
    python tools/e0c_measure.py fidelity [--letters DIR] [--output FILE] # rule 11: the substitution of `gpt-h` (NOT run before)
    python tools/e0c_measure.py ruled --ruled [--letters DIR]            # rules 1-11 in order, once (NOT run before the ruled run)
    python tools/e0c_measure.py structure [--base REF]                   # the branch's scope, structurally
    python tools/e0c_measure.py same A B                                 # two reports, one result_sha256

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
import os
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
import e1_measure as em1  # noqa: E402
import e1d_evaluate as e1d  # noqa: E402
import e3_evaluate as e3  # noqa: E402
import e3_measure as e3m  # noqa: E402
import e3d_measure as e3d  # noqa: E402
import e5_measure as e5  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import mention_time2 as mt2  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402
from patterns import synthetic_mentions2 as sm2  # noqa: E402

LETTERS = Path.home() / 'ptm-local/letters'
DEVELOPMENT_GPT = e1d.DEVELOPMENT_GPT           # ('G01', 'G04'): the only GPT patients `probe` may load
DEVELOPMENT_SETS = {'gpt': list(DEVELOPMENT_GPT), 'claude': None}
SETS = {'gpt-h': {'dir': 'frozen/gpt-h-r1', 'key': 'key-gpt-h.json', 'list': 'frozen/gpt-h-r1.sha256'}}
LANGUAGES = ('en', 'nl', 'fr')
SPAN_SHOWN = e1d.SPAN_SHOWN
SOUNDNESS_SEEDS = tuple(range(7301, 7401))   # ruled seeds: never run before the ruled run
DEFECT_SEEDS = tuple(range(7301, 7331))
ARM_SEEDS = tuple(range(7401, 7431))         # ruled; extended in order through 7460 while a stated template has under 30 candidates
ARM_EXTEND = tuple(range(7431, 7461))
RULED_RANGES = (range(7301, 7461), range(8401, 8413))   # every seed the ruled run uses (letter timelines 8401-8412)
GENERATOR_RULED_DEFECTS = ('naive_years', 'month_off_by_one', 'rounding_only')   # rule 4: at least 1 miss on 7301-7330
LETTER_RULED_DEFECTS = ('year_back',)                                             # rule 4: at least 1 miss on gpt-h-r1
ARMS = ('P', 'K', 'GTK', 'GTK2', 'T')
NODE_DEFAULT = str(Path.home() / 'ptm-local/bin/node')
MAX_EXCLUDED_SHARE = e0.MAX_EXCLUDED_SHARE
MIN_PINS_PER_LANGUAGE = 30
NO_ROWS = {'pins': 0, 'misses': 0}   # a language with no scored rows has no pins (rule 3 fails), not a KeyError
REPORTS = {'soundness': 'verification/e0c-soundness-report.json', 'defects': 'verification/e0c-defects-report.json',
           'letters': 'verification/e0c-letters-report.json', 'arms': 'verification/e0c-arms-report.json',
           'fidelity': 'verification/e0c-fidelity-report.json', 'ruled': 'verification/e0c-ruled-verdict.json'}
DATA_DIR = 'patterns/data/mention_time2'


def data_files(root=None):
    """Every file of the data folder, by glob: the lexicons, the pin and the licence bind every report."""
    root = Path(root or Path(__file__).resolve().parents[1])
    return sorted(f.relative_to(root).as_posix() for f in (root / DATA_DIR).glob('*') if f.is_file())

# The data folder by glob, E3d's artifact set (E5a's and E3b's, the translator, the narrowing, the parity builder, the linker, the
# served builder and trajectory store, its request writer `e3d_requests.cjs`), the two new modules, the tool and the generator.
ARTIFACTS = tuple(sorted(set(e3d.ARTIFACTS) | set(data_files()) | {
    'tools/e0c_measure.py', 'tools/e0c_audit.py', 'patterns/mention_time2.py', 'patterns/synthetic_mentions2.py',
    'tools/extract_cldr_e0c.py',
    'tools/e0_measure.py', 'tools/e1d_evaluate.py', 'tools/e3d_measure.py', 'patterns/mention_link.py',
    'patterns/mention_layer.py', 'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py',
    'patterns/store_conditions_gene.py', 'demos/mockups/synthetic/generate.py'}))
# Latency is structural: from the merge base with origin/main this branch may change only these paths.
ALLOWED_CHANGES = (
    'tools/e0c_measure.py', 'tools/test_e0c_measure.py', 'tools/e0c_audit.py', 'tools/extract_cldr_e0c.py', *REPORTS.values(),
    'patterns/mention_time2.py', 'patterns/test_mention_time2.py', 'patterns/synthetic_mentions2.py',
    *data_files(), 'patterns/data/mention_time2/blind-r2.json',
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


def is_ruled_seed(seed):
    return any(seed in r for r in RULED_RANGES)


def cohorts_of(args, default):
    """The cohorts to run: `--committed` (the page's cohort) and `--seeds`; the ruled seeds (`default`) only with `--ruled`, so a
    development run can never fall back to them, and a seed in a ruled range is refused without it."""
    out = [e0.COMMITTED] if args.committed else []
    out += list(e0.seeds_of(args.seeds)) if args.seeds else []
    if not getattr(args, 'ruled', False) and any(is_ruled_seed(x) for x in out if x != e0.COMMITTED):
        raise SystemExit('a seed in a ruled range (7301-7460, 8401-8412) needs --ruled: the ruled run, once')
    if getattr(args, 'ruled', False):
        out += [s for s in default if s not in out]
    if not out:
        raise SystemExit('name the cohorts: --committed, --seeds A-B, or --ruled (the ruled seeds, once)')
    return out


def soundness(args):
    soundness_report(args)


def soundness_report(args):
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
    return report


def defects(args):
    cohorts = cohorts_of(args, DEFECT_SEEDS)
    found = {}
    for name in mt2.DEFECTS:
        r = soundness_run(cohorts, name, compare_v1=False)
        found[name] = {'misses': r['misses_total'], 'caught': r['misses_total'] > 0, 'example': r['misses'][:3]}
        print(f'{name}: {r["misses_total"]} misses', file=sys.stderr)
    report = {'profile': 'e0c-mention-time-defects-1.0', 'cohorts': [str(c) for c in cohorts],
              'rule': 'E0c rule 4 (generator side): naive_years, month_off_by_one and rounding_only each give at least one miss '
                      'on the generator cohorts; every other defect is reported (the generator prints only ages, "about N weeks '
                      'ago" and "this week", so most cannot miss on it)', 'defects': found,
              'met': all(found[n]['caught'] for n in GENERATOR_RULED_DEFECTS),
              'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['result_sha256'] = digest({'defects': {k: v['misses'] for k, v in found.items()}, 'cohorts': report['cohorts']})
    write(args.output, report)
    return report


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
            miss = start is not None and not (start[0] <= hi and lo <= start[1])
            # a pin is a two-sided range strictly inside D30's; "since the last visit" (its top is the letter) is not one
            strict = (start is not None and bound == 'pin' and why != 'since_previous_visit'
                      and (start[0] > d30[0] or start[1] < d30[1]))
            top = start is not None and start[1] >= d30[1]
            rows.append({'set': case.set_name, 'patient': case.label, 'visit': meta['visit'], 'language': meta['language'],
                         'concept_kind': kind, 'which': m['which'], 'narrowed': start is not None, 'rule': why,
                         'bound': bound, 'pin': strict, 'miss': miss, 'has_phrase': bool(m['time_phrase']),
                         'width_days': e0.days_covered(start or d30), 'd30_days': e0.days_covered(d30),
                         'time_phrase': m['time_phrase'], 'span': m['text'][:SPAN_SHOWN], 'top_at_letter': top})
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
            'since_previous_visit': sum(r['rule'] == 'since_previous_visit' and r['narrowed'] for r in part),
            'pins_top_at_letter': sum(r['top_at_letter'] for r in pins),
            'misses': len(misses),
            'refusals_by_reason': dict(sorted(Counter(r['rule'] for r in part if not r['narrowed']).items())),
            'phrase_gold_untimed_by_reason': dict(sorted(Counter(r['rule'] for r in phrase_untimed).items())),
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


def deletion_check(cohort):
    """Rule 5, behaviour: with the layer fixed, the wrapper's output (the converter alone, and through the linker) is
    byte-identical on the cohort and on its copy with the truth, the data-quality cases, every truth link and every own mention
    removed. {'checked': 1, 'differs': n}."""
    stripped = e1d.strip(cohort)
    gold = e1d.gold_layer(cohort)

    def outputs(c):
        direct = ml.synthetic_ingest(c, sm2.NORMALISED2, False, sm2.NormalisedBase(si, c['concepts']), gold)
        linked = lk.synthetic_ingest(c, sm2.NORMALISED2, False, sm2.NormalisedBase(si, c['concepts']), gold, lk.LINKED)
        return digest(direct), digest(linked)

    a, b = outputs(cohort), outputs(stripped)
    return {'checked': 1, 'differs': int(a[0] != b[0]) + int(a[1] != b[1])}


def letter_rows(root, tmp, defect_name=None):
    with defect(defect_name):
        return [r for case in build_cases_h(root, tmp) for r in time_rows(case)]


def need_ruled(args, what):
    if not getattr(args, 'ruled', False):
        raise SystemExit(f'{what} reads the ruled letter set, once, in the ruled run: pass --ruled')


def letters(args):
    """Rules 2 to 5 on the ruled set (arm GT, v2). NOT run before the ruled run."""
    need_ruled(args, 'letters')
    root = Path(args.letters)
    with tempfile.TemporaryDirectory(prefix='e0c-letters-') as tmp:
        cases = build_cases_h(root, tmp)
        rows = [r for case in cases for r in time_rows(case)]
        deletion = {'checked': 0, 'differs': 0}
        for case in cases:
            got = deletion_check(case.cohort)
            deletion = {k: deletion[k] + got[k] for k in deletion}
    summary = summarise(rows)
    defect_misses = {}
    for name in mt2.DEFECTS:
        with tempfile.TemporaryDirectory(prefix='e0c-letters-') as tmp:
            defect_misses[name] = sum(r['miss'] for r in letter_rows(root, tmp, name))
    _, _, digests = load_set_h(root)
    report = {'profile': 'e0c-letters-1.0', 'results': summary, 'defects': defect_misses, 'deletion': deletion,
              'letters_sha256': {Path(f).stem: d for f, d in digests.items()},
              'rules': {'soundness': (summary.get('all', NO_ROWS)['misses'] == 0 and 'all' in summary
                                      and all(summary.get(l, NO_ROWS)['misses'] == 0 for l in LANGUAGES)),
                        'non_vacuity': all(summary.get(l, NO_ROWS)['pins'] >= MIN_PINS_PER_LANGUAGE for l in LANGUAGES),
                        'scorer_sees_misses': all(defect_misses[n] >= 1 for n in LETTER_RULED_DEFECTS),
                        'truth_free_on_letter_patients': deletion['checked'] > 0 and deletion['differs'] == 0},
              'reported': {'defects_reported_not_ruled': {n: defect_misses[n] for n in mt2.DEFECTS if n not in LETTER_RULED_DEFECTS}},
              'lexicons': mt2.lexicon_digests(), 'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(report['rules'].values())
    report['result_sha256'] = digest({k: report[k] for k in ('results', 'defects', 'letters_sha256', 'deletion')})
    write(args.output or REPORTS['letters'], report)
    return 0 if report['met'] else 1


def secondary_rows(root, tmp):
    """(c) The E1d challenge set as a secondary, reported apart: the GPT held-out part and the development letters. Only the
    ruled run calls this."""
    out = {'gpt_heldout': [], 'development': []}
    for case in e1d.build_cases(root, 'gpt', e1d.heldout_labels(root), tmp):
        out['gpt_heldout'].extend(time_rows(case))
    for name, patients in DEVELOPMENT_SETS.items():
        for case in e1d.build_cases(root, name, patients, tmp):
            out['development'].extend(time_rows(case))
    return out


def deletion(args):
    """Rule 5 on generator cohorts (development seeds without --ruled)."""
    got = {'checked': 0, 'differs': 0}
    with tempfile.TemporaryDirectory(prefix='e0c-deletion-') as tmp:
        for name in cohorts_of(args, tuple(range(7301, 7306))):
            one = deletion_check(e0.generate(name, Path(tmp) / 'cohort.json'))
            got = {k: got[k] + one[k] for k in got}
    print(json.dumps(got))
    return 0 if got['differs'] == 0 and got['checked'] else 1


# --------------------------------------------------------------------------------------------------------------------
# Fidelity of the substitution (rule 11).

def record_fidelity(records, original_records, replaced):
    """The two record checks of one patient: `records` is the substituted patient's, `original_records` the generated one's,
    `replaced` the ids of the notes the letters replaced. The substitution drops every note that is not a visit's letter
    (E1d's `substitute`), so the ids and dates equal the original's minus those notes, and the dropped records are exactly the
    original's non-visit notes (none is a visit's note, a dated record or any other kind)."""
    dropped_expected = {r['record_id'] for r in original_records if r['kind'] == 'note' and r['record_id'] not in replaced}
    kept = [(r['record_id'], r['occurred']) for r in original_records if r['record_id'] not in dropped_expected]
    dropped = {r['record_id'] for r in original_records} - {r['record_id'] for r in records}
    return {'record_ids_and_dates_equal': [(r['record_id'], r['occurred']) for r in records] == kept,
            'dropped_records_are_the_non_visit_notes': dropped == dropped_expected}


def fidelity_case(case, generated):
    """E1d's checks on one `gpt-h` patient (birth date, visit dates, note ids, truth events, every non-note record byte for byte;
    the gold layer reproduces the own-annotations path under both v1 timings) and the same identity under `normalised_v2`."""
    got = e1d.fidelity_case(case, generated)
    patient = case.cohort['patients'][0]
    original = next(p for p in generated['patients'] if p['patient_id'] == patient['patient_id'])
    got['birth_date_equal'] = patient['birth_date'] == original['birth_date']
    got.update(record_fidelity(patient['records'], original['records'], set(case.meta)))
    got['truth_events_equal'] = patient['truth'] == original['truth']
    gold = e1d.gold_layer(case.cohort)
    a = ml.synthetic_ingest(case.cohort, sm2.NORMALISED2, False, sm2.NormalisedBase(si, case.cohort['concepts']), gold)
    b = sm.synthetic_ingest(case.cohort, sm2.NORMALISED2, False, sm2.NormalisedBase(si, case.cohort['concepts']))
    got['gold_layer_identity_by_timing'][sm2.NORMALISED2] = ml.canonical(a['patients']) == ml.canonical(b['patients'])
    return got


def fidelity_ok(row):
    return bool(row['other_records_unchanged'] and all(row['gold_layer_identity_by_timing'].values()) and row['birth_date_equal']
                and row['record_ids_and_dates_equal'] and row['dropped_records_are_the_non_visit_notes']
                and row['truth_events_equal'])


def fidelity(args):
    need_ruled(args, 'fidelity')
    root = Path(args.letters)
    key, _, digests = load_set_h(root)
    rows = []
    with tempfile.TemporaryDirectory(prefix='e0c-fidelity-') as tmp:
        for case in build_cases_h(root, tmp):
            generated = e0.generate(key['patients'][case.label]['seed'], Path(tmp) / 'gen.json')
            rows.append({'patient': case.label, **fidelity_case(case, generated)})
    report = {'profile': 'e0c-fidelity-1.0', 'rule': 'E0c rule 11: the substitution of gpt-h (E1d\'s checks, and the gold layer '
                                                     'under normalised_v2)',
              'cases': rows, 'met': bool(rows) and all(fidelity_ok(r) for r in rows),
              'letters_sha256': {Path(f).stem: d for f, d in digests.items()}, 'artifacts': artifacts(),
              'contains_patient_level_data': False}
    report['result_sha256'] = digest({'cases': rows, 'letters_sha256': report['letters_sha256']})
    write(args.output or REPORTS['fidelity'], report)
    return 0 if report['met'] else 1


# --------------------------------------------------------------------------------------------------------------------
# (d) End to end on the anchored page templates: P, K, GTK (E3d's), GTK2 (gold layer, v2, linked) and T.

def linked_patients2(cohort, layer):
    """(patients, provenance, link counts) of arm GTK2: the gold layer, `normalised_v2` through `NormalisedBase`, linked."""
    skipped, counts, link_counts = {}, {}, {}
    base = sm2.NormalisedBase(e3m.gc, cohort['concepts'])
    patients = list(lk.iter_patients(cohort, skipped, sm2.NORMALISED2, True, base, counts, layer, e3m.LINKED, link_counts))
    provenance = lk.synthetic_provenance(cohort, skipped, sm2.NORMALISED2, True, base, counts, layer, e3m.LINKED, link_counts)
    return patients, provenance, link_counts


def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = e3d.requests_of(cohort_path, node)
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(em1.plan_seed(seed)), 'arms': {}, 'snapshots': {}, 'oracle_refusals': {},
           'link_counts': {}, 'link_counts2': {},
           'anchor_modes': {c['name']: c['anchor_mode'] for c in asked['cases']}}
    snapshots = {}
    snapshots['P'] = e3d.store_served.build(cohort, Path(tmp) / f'store-{seed}-P', None)
    snapshots['K'] = e3d.store_served.build(cohort, Path(tmp) / f'store-{seed}-K', 'linked_v1', out['link_counts'])
    snapshots['GT'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-GT', 'GT')
    snapshots['T'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-T', 'T', out['oracle_refusals'])
    gold = em1.gl.gold_layer(cohort)
    patients, provenance, _ = e3m.linked_patients(cohort, gold, e3m.NORM)
    snapshots['GTK'] = e3m.build_from(cohort, Path(tmp) / f'store-{seed}-GTK', patients, provenance)
    patients, provenance, out['link_counts2'] = linked_patients2(cohort, gold)
    snapshots['GTK2'] = e3m.build_from(cohort, Path(tmp) / f'store-{seed}-GTK2', patients, provenance)
    for arm in ARMS:
        out['snapshots'][arm] = Path(snapshots[arm]).name
        out['arms'][arm] = e5.match_arm(snapshots[arm], cohort, asked['cases'])
    out['containment'], out['containment_violations'] = e3d.mention_levels(
        e3d.mention_starts(snapshots['P']), e3d.mention_starts(snapshots['GTK2']), e3d.mention_starts(snapshots['T']),
        e3d.mention_starts(snapshots['GT']))
    out['not_borne_out'] = {n: sorted(pid for pid, r in out['arms']['GTK2'][n]['results'].items()
                                      if em1.unconfirmed(r, out['arms']['T'][n]['results'][pid])) for n in e3d.STATED}
    out['cohort_sha256'] = sha256_bytes(cohort_path.read_bytes())
    return out


def build_arms_report(runs, declared, extension, used):
    names = e3d.STATED + e3d.CODED
    usefulness = {n: {a: e3d.tally(runs, n, a) for a in ARMS} for n in names}
    pooled = lambda arm, ns: sum(usefulness[n][arm]['exact'] for n in ns)  # noqa: E731
    seq_tree = (e3d.SEQUENCE, e3d.TREE)
    claims, not_borne = Counter(), 0
    for run in runs.values():
        for n in e3d.STATED:
            not_borne += len(run['not_borne_out'][n])
            for r in run['arms']['GTK2'][n]['results'].values():
                kind = e0.claim_type(r)
                if kind:
                    claims[kind] += 1
    levels = Counter()
    for run in runs.values():
        levels.update(run['containment'])
    violations = sum(len(r['containment_violations']) for r in runs.values())
    ruled = {'GTK2_results_not_borne_out_by_T': not_borne, 'claims_checked': dict(sorted(claims.items())),
             'mentions': dict(sorted(levels.items())), 'mention_level_violations': violations,
             'met': not_borne == 0 and sum(claims.values()) > 0 and violations == 0 and levels.get('mentions', 0) > 0}
    lift_k = pooled('GTK2', seq_tree) - pooled('K', seq_tree)
    none_ok = {n: usefulness[n]['GTK2']['complete_none'] >= usefulness[n]['K']['complete_none'] for n in e3d.STATED}
    decisions = {'D_norm2_arms_part': {'GTK2_exact_sequence_plus_tree_minus_K': lift_k, 'bar': f'>= {e3d.LIFT}',
                                       'complete_none_at_least_K_per_template': none_ok,
                                       'met': lift_k >= e3d.LIFT and not_borne == 0 and all(none_ok.values())}}
    for run in runs.values():
        for arm in ARMS:
            for n in names:
                for key in ('results', 'with_candidate', 'seconds'):
                    run['arms'][arm][n].pop(key)
    report = {'profile': 'e0c-arms-1.0', 'declared_seeds': list(declared), 'extension_seeds': list(extension), 'seeds_used': list(used),
              'ruled': {'rule_d_GTK2_sound_against_T': ruled},
              'reported': {'usefulness': usefulness,
                           'lift_GTK2_minus_K_sequence_plus_tree': lift_k,
                           'lift_GTK2_minus_GTK_sequence_plus_tree': pooled('GTK2', seq_tree) - pooled('GTK', seq_tree),
                           'link_counts_GTK2': dict(sorted(sum((Counter(r['link_counts2']) for r in runs.values()), Counter()).items())),
                           'oracle_refusals': dict(sorted(sum((Counter(r['oracle_refusals']) for r in runs.values()), Counter()).items()))},
              'decisions': decisions,
              'per_seed': {str(k): {x: r[x] for x in ('cohort_sha256', 'snapshots', 'containment', 'arms', 'anchor_modes')}
                           for k, r in runs.items()},
              'lexicons': mt2.lexicon_digests(), 'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(v['met'] for v in report['ruled'].values())
    report['result_sha256'] = digest({k: report[k] for k in ('ruled', 'reported', 'per_seed')})
    return report


def arms(args):
    node = args.node or os.environ.get('NODE') or NODE_DEFAULT
    declared = cohorts_of(args, ARM_SEEDS)
    extension = ARM_EXTEND if args.ruled else ()
    runs, used, extended = {}, [], []
    with tempfile.TemporaryDirectory(prefix='e0c-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            print(f'seed {seed}: ' + ', '.join(
                f"{a} " + '/'.join(str(sum(r['status'] == 'exact' for r in runs[seed]['arms'][a][n]['results'].values()))
                                   for n in (e3d.SEQUENCE, e3d.TREE)) for a in ARMS), file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        count = lambda n: sum(len(runs[x]['arms']['P'][n]['with_candidate']) for x in used)  # noqa: E731
        for seed in extension:
            if not any(count(n) < e0.MINIMUM for n in e3d.STATED):
                break
            measure(seed)
            extended.append(seed)
        report = build_arms_report(runs, declared, extended, used)
    write(args.output, report)
    return report


# --------------------------------------------------------------------------------------------------------------------
# The ruled run: rules 1-11 in order, once.

def rules_of(parts):
    """The eleven rules and D-norm2 from the reports a ruled run produced (a dict of name -> report or value). Pure: the tests
    feed it invented parts."""
    sound, defect, lett = parts['soundness'], parts['defects'], parts['letters']
    res = lett['results']
    rules = {
        '1_generator_soundness': bool(sound['met'] and sound.get('pooled', {}).get('narrowed', 0) > 0),
        '2_held_out_soundness': bool(lett['rules']['soundness']),
        '3_non_vacuity': bool(lett['rules']['non_vacuity']),
        '4_scorer_sees_misses': bool(lett['rules']['scorer_sees_misses'] and defect['met']),
        '5_truth_free': bool(lett['rules']['truth_free_on_letter_patients'] and parts['deletion']['differs'] == 0
                             and parts['deletion']['checked'] > 0 and parts['ast_truth_free']),
        '6_composition_and_default': bool(parts['composition']),
        '7_reproducible': all(parts['reruns'].get(k) for k in ('soundness', 'letters', 'arms')),
        '8_no_stale_provenance': parts['stale'] == 0,
        '9_structure': bool(parts['structure']['met'] and parts.get('clean_worktree', False)),
        '10_leakage_audit': bool(parts['leakage_audit']['met']),
        '11_fidelity': bool(parts['fidelity']['met']),
        'd_arms_sound': bool(parts['arms']['met'])}
    languages_short = [l for l in LANGUAGES if res.get(l, NO_ROWS)['pins'] < MIN_PINS_PER_LANGUAGE]
    met = all(rules.values())
    decisions = {'ship_as_option_off_by_default': met,
                 'D_norm2_eligible': bool(met and parts['secondary_misses'] == 0 and parts.get('secondary_rows', 0) > 0
                                          and parts['arms']['decisions']['D_norm2_arms_part']['met']),
                 'languages_short_of_the_pin_floor': languages_short,
                 'secondary_heldout_misses': parts['secondary_misses']}
    return {'rules': rules, 'met': met, 'decisions': decisions}


RULE5_TESTS = ('patterns.test_mention_time2.TruthFreeTests',)
RULE6_TESTS = ('patterns.test_mention_time2.BaseTests.test_it_composes_with_the_layer_and_linker_chain_unchanged',
               'patterns.test_mention_time2.BaseTests.test_any_other_timing_is_the_inner_bases_output_byte_for_byte',
               'patterns.test_mention_time2.StoreTests.test_the_default_build_is_the_converters_and_the_v2_one_differs',
               'patterns.test_execution_store.MatcherScalingTests.test_output_is_byte_identical_to_the_matcher_before_chunking')


def run_tests(names):
    """Run the named unittest targets in a subprocess: {'targets', 'ran', 'skipped', 'ok'}. The AST tests (rule 5) and the
    composition, default and 300-digest tests (rule 6) are run here, not assumed."""
    done = subprocess.run([sys.executable, '-m', 'unittest', *names], cwd=ROOT, capture_output=True, text=True)
    tail = done.stderr.strip().splitlines()[-4:]
    import re
    ran = next((int(m.group(1)) for line in tail for m in [re.match(r'Ran (\d+) tests?', line)] if m), 0)
    skipped = next((int(m.group(1)) for line in tail for m in [re.search(r'skipped=(\d+)', line)] if m), 0)
    # a skipped test (no DuckDB) is not a pass: rules 5 and 6 are unmet unless every target ran
    return {'targets': list(names), 'ran': ran, 'skipped': skipped, 'ok': done.returncode == 0 and ran > 0 and skipped == 0}


BLIND_DIR = Path.home() / 'ptm-local/e0c/blind'


def lexicon_check(blind_dir=None, root=None):
    """Rule 10's lexicon half, computed here: blind-r1.json and blind-r2.json are byte-identical to the deliveries, the CLDR extract
    is the pinned release, dev-refusals.json is empty, and the pins in `LEXICON_DIGESTS` are the files' sha256 values."""
    data = Path(root or ROOT) / mt2.LEXICON_DIR
    delivered = Path(blind_dir or BLIND_DIR)
    checks = {}
    for name, delivery in (('blind-r1.json', 'delivery-r1.json'), ('blind-r2.json', 'delivery-r2.json')):
        given = delivered / delivery
        checks[f'{name}_is_the_delivery'] = bool(given.is_file() and (data / name).is_file()
                                                 and sha256_bytes(given.read_bytes()) == sha256_bytes((data / name).read_bytes()))
    try:
        pin = json.loads((data / 'cldr-pin.json').read_text(encoding='utf-8'))
        extract = json.loads((data / mt2.CLDR_FILE).read_text(encoding='utf-8'))
        checks['cldr_is_the_pinned_release'] = extract.get('release') == pin.get('release') == '49.0.0'
        checks['dev_refusals_empty'] = json.loads((data / 'dev-refusals.json').read_text(encoding='utf-8')) == []
    except (OSError, ValueError):
        checks.setdefault('cldr_is_the_pinned_release', False)
        checks.setdefault('dev_refusals_empty', False)
    checks['pins_equal_the_files'] = (mt2.lexicon_digests()
                                      == {f'{mt2.LEXICON_DIR}/{k}': v for k, v in mt2.LEXICON_DIGESTS.items()})
    return {'checks': checks, 'met': all(checks.values())}


def leakage_input(path, blind_dir=None):
    """Rule 10: the audit result's 0 forbidden accesses, and the lexicon match computed by this tool."""
    audit = audit_input(path)
    lexicons = lexicon_check(blind_dir)
    return {**audit, 'lexicons': lexicons, 'met': bool(audit['met'] and lexicons['met'])}


def audit_input(path):
    """Rule 10's input: the audit script's result ({"forbidden_accesses": 0, "transcripts": [...], "lexicon_digests_match": true}).
    Its sha256 is recorded; a missing or unreadable file, or anything but 0 forbidden accesses and matching digests, fails."""
    if not path or not Path(path).is_file():
        return {'path': str(path) if path else None, 'sha256': None, 'forbidden_accesses': None, 'lexicon_digests_match': None,
                'met': False, 'why': 'the audit result is missing'}
    raw = Path(path).read_bytes()
    try:
        got = json.loads(raw.decode('utf-8'))
    except ValueError:
        return {'path': str(path), 'sha256': sha256_bytes(raw), 'met': False, 'why': 'the audit result is not JSON'}
    ok = got.get('forbidden_accesses') == 0 and isinstance(got.get('transcripts'), (dict, list)) and bool(got.get('transcripts'))
    return {'path': Path(path).name, 'sha256': sha256_bytes(raw), 'forbidden_accesses': got.get('forbidden_accesses'),
            'transcripts': len(got.get('transcripts', [])), 'met': ok}


def worktree_clean():
    """Rule 9 is computed from a clean worktree: no modified or untracked file (an untracked `.claude/` in the main checkout counts)."""
    done = subprocess.run(['git', 'status', '--porcelain'], cwd=ROOT, capture_output=True, text=True)
    return done.returncode == 0 and not done.stdout.strip()


def rerun_digest(argv):
    """result_sha256 of a command rerun in a fresh process with another hash seed (no warm caches, no shared ordering)."""
    import os
    with tempfile.TemporaryDirectory(prefix='e0c-rerun-') as tmp:
        out = Path(tmp) / 'report.json'
        done = subprocess.run([sys.executable, 'tools/e0c_measure.py', *argv, '--output', str(out)], cwd=ROOT, capture_output=True,
                              text=True, env={**os.environ, 'PYTHONHASHSEED': '12345'})
        if not out.is_file():
            return None
        return json.loads(out.read_text(encoding='utf-8')).get('result_sha256') if done.returncode in (0, 1) else None


def ruled_namespace(args, **kw):
    """The arguments of one command inside `ruled`: the ruled seeds only (`committed` is soundness's alone, review T3)."""
    base = {'committed': False, 'seeds': None, 'ruled': True, 'output': None, 'defect': None, 'letters': args.letters,
            'node': args.node}
    base.update(kw)
    return argparse.Namespace(**base)


def ruled(args):
    """Every ruled measurement, in order, once; the five reports are written to `verification/`, `git add`ed, and rule 8 is the
    provenance check over them. Refuses without --ruled; the bench lock is the caller's (mkdir ~/ptm-local/bench.lock)."""
    if not args.ruled:
        raise SystemExit('ruled runs the ruled seeds and the ruled letters, once: pass --ruled')
    out = {k: str(ROOT / REPORTS[k]) for k in ('soundness', 'defects', 'letters', 'arms', 'fidelity')}
    node = args.node or os.environ.get('NODE') or NODE_DEFAULT
    parts = {'leakage_audit': leakage_input(args.audit_result), 'clean_worktree': worktree_clean()}
    parts['soundness'] = soundness_report(ruled_namespace(args, committed=True, output=out['soundness']))   # plus the page cohort (rule 1)
    parts['defects'] = defects(ruled_namespace(args, output=out['defects']))
    letters(ruled_namespace(args, output=out['letters']))
    parts['letters'] = json.loads(Path(out['letters']).read_text(encoding='utf-8'))
    parts['deletion'] = {'checked': 0, 'differs': 0}
    with tempfile.TemporaryDirectory(prefix='e0c-ruled-') as tmp:
        for seed in range(7301, 7306):
            one = deletion_check(e0.generate(seed, Path(tmp) / 'cohort.json'))
            parts['deletion'] = {k: parts['deletion'][k] + one[k] for k in parts['deletion']}
    parts['rule5_tests'] = run_tests(RULE5_TESTS)
    parts['ast_truth_free'] = parts['rule5_tests']['ok']
    parts['rule6_tests'] = run_tests(RULE6_TESTS)
    parts['composition'] = parts['rule6_tests']['ok']
    parts['arms'] = arms(ruled_namespace(args, output=out['arms'], node=node))
    fidelity(ruled_namespace(args, output=out['fidelity']))
    parts['fidelity'] = json.loads(Path(out['fidelity']).read_text(encoding='utf-8'))
    parts['reruns'] = {
        'soundness': rerun_digest(['soundness', '--committed', '--ruled']) == parts['soundness']['result_sha256'],
        'letters': rerun_digest(['letters', '--ruled', '--letters', args.letters]) == parts['letters']['result_sha256'],
        'arms': rerun_digest(['arms', '--ruled', '--node', node]) == parts['arms']['result_sha256']}
    parts['structure'] = structure_report()
    subprocess.run(['git', 'add', *[REPORTS[k] for k in ('soundness', 'defects', 'letters', 'arms', 'fidelity')]], cwd=ROOT,
                   check=True)   # rule 8 runs after `git add`
    stale = subprocess.run([sys.executable, 'tools/check_report_provenance.py'], cwd=ROOT, capture_output=True, text=True)
    parts['stale'] = 0 if stale.returncode == 0 else 1
    with tempfile.TemporaryDirectory(prefix='e0c-ruled-') as tmp:
        secondary = secondary_rows(Path(args.letters), tmp)
    parts['secondary_misses'] = sum(r['miss'] for r in secondary['gpt_heldout'])
    parts['secondary_rows'] = len(secondary['gpt_heldout'])
    verdict = rules_of(parts)
    verdict.update(profile='e0c-ruled-verdict-1.0', lexicons=mt2.lexicon_digests(), artifacts=artifacts(),
                   evidence={'rule5_tests': parts['rule5_tests'], 'rule6_tests': parts['rule6_tests'], 'leakage_audit': parts['leakage_audit'],
                             'reruns': parts['reruns'], 'stale_reports': parts['stale']},
                   secondary={k: summarise(v) for k, v in secondary.items()}, contains_patient_level_data=False)
    verdict['result_sha256'] = digest({'rules': verdict['rules'], 'decisions': verdict['decisions']})
    write(args.output or str(ROOT / REPORTS['ruled']), verdict)
    return 0 if verdict['met'] else 1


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
    for name in ('probe', 'letters', 'fidelity', 'ruled'):
        p = sub.add_parser(name)
        p.add_argument('--letters', default=str(LETTERS))
        p.add_argument('--output')
        if name != 'probe':
            p.add_argument('--ruled', action='store_true', help='the ruled letter set (the ruled run only)')
        if name == 'ruled':
            p.add_argument('--node')
            p.add_argument('--audit-result', dest='audit_result', help='rule 10: the audit script\'s result JSON')
    for name in ('arms', 'deletion'):
        p = sub.add_parser(name)
        p.add_argument('--seeds')
        p.add_argument('--output')
        p.add_argument('--committed', action='store_true')
        p.add_argument('--ruled', action='store_true')
        p.add_argument('--node')
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return {'soundness': lambda a: soundness(a) or 0, 'defects': lambda a: defects(a) or 0, 'probe': lambda a: probe(a) and 0,
            'letters': letters, 'structure': structure, 'same': same, 'arms': lambda a: arms(a) and 0,
            'fidelity': fidelity, 'ruled': ruled, 'deletion': deletion}[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
