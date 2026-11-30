#!/usr/bin/env python3
"""E1b's evaluator: an extracted mention layer against the gold annotations, per stage and per case type.

    python tools/e1_evaluate.py probe [--page] [--seeds 4601,5201-5203] [--output FILE]     # development probe
    python tools/e1_evaluate.py layer --cohort COHORT.json --layer LAYER.json              # score a layer file

This is the only tool of E1b that reads the generator's truth and gold annotations (the extractor never does). Per cohort
it extracts a layer (`tools/extract_mentions.py`), checks it with `mention_layer.check_layer`, and scores, against each
note's own `mentions`:

- **Concept** (span overlap and equal concept, one to one): precision, recall, F1. An emitted mention with no gold
  counterpart is *unannotated by design* (the committed patterns, `tools/e1_unannotated_by_design.json`: matched by
  pattern on the mention's sentence and the concept's kind), an *ancestor-only* match (overlapping a gold mention of a
  concept that is its ancestor or descendant), a *concept error* (overlapping a gold mention of an unrelated concept) or
  *spurious*. Precision is reported with and without the unannotated bucket, and with ancestor-only as wrong (strict) and
  as right (lenient).
- **Assertion and experiencer**: a confusion matrix on matched mentions, and the ruled errors: an emitted
  *present-about-the-patient* mention that no gold present-patient mention supports (rule 4): matched to a gold mention
  that is absent, hypothetical, possible or about family (an assertion error), or with no gold counterpart of its concept
  (invented). Unannotated-by-design mentions are not counted as false; they stay in the denominator.
- **Temporal**, on matched present-patient mentions: the normaliser (`patterns/mention_time.py`) run on the gold span
  (arm **GT**) and on the extracted span (arm **XT**), clamped as `normalised_v1` clamps, against the mention's true day
  (`e0_measure.truth_event`): soundness, and the median and 90th-percentile width beside D30's.
- **Recall of present-patient findings** (rule 5): gold present-patient mentions emitted as present-patient with the same
  concept.
- **Per case type** (gold-defined; a mention counts in every type it has): misspelling (a data-quality case of that kind
  on the note and the mention's truth event), nl, fr, uncertain (possible), negated (absent), hypothetical, family,
  historical, plain.
- **Overlap** of the gold surface forms with (a) the external-only lexicon, (b) the catalogue and (c) the project's
  additions.

**Recall on generator letters is an upper bound**: every seed shares the generator's 74 surface forms, so figures here
cannot show generalisation; only the challenge set (E1d) can. Every report says so (`caveat`).

Synthetic data only; a report carries counts and identifiers of generated cohorts, no patient data.
"""
from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import re
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
from extraction import engine  # noqa: E402
from extraction.textproc import fold_plural, fold_token, sentence_ids, term_key, tokens  # noqa: E402
import extract_mentions as xm  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import mention_time as mt  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

UNANNOTATED = ROOT / 'tools/e1_unannotated_by_design.json'
CAVEAT = ('Recall on generator letters is an UPPER BOUND: every seed uses the generator\'s same 74 surface forms, so these '
          'figures do not show generalisation. The challenge set (E1d) is the real test.')
# Study 3.3, fixed before any measurement.
BARS = {'rule4_false_present_patient_share_max': 0.01, 'rule4_class_read_as_present_max': 0.01, 'rule5_present_patient_recall_min': 0.90,
        'rule3_xt_misses_max': 0}
CASE_TYPES = ('misspelling', 'nl', 'fr', 'uncertain', 'negated', 'hypothetical', 'family', 'historical', 'plain')
DEVELOPMENT_DEFAULT = '4601,5201-5203'


def unannotated_patterns():
    doc = json.loads(UNANNOTATED.read_text(encoding='utf-8'))
    return [{**p, 'regex': re.compile(p['sentence_regex']) if p.get('sentence_regex') else None}
            for p in doc['patterns']]


def sentence_of(text, span):
    """The text of the sentence holding `span` (same sentence rule as the extractor)."""
    toks = tokens(text)
    sids = sentence_ids(text, toks)
    inside = [i for i, t in enumerate(toks) if t[0] < span[1] and span[0] < t[1]] or [0]
    sid = sids[inside[0]]
    members = [toks[i] for i in range(len(toks)) if sids[i] == sid]
    return text[members[0][0]:members[-1][1]] if members else text


def unannotated_rule(patterns, concepts, text, mention):
    for p in patterns:
        if p.get('concept_kinds') and concepts[mention['concept']]['kind'] not in p['concept_kinds']:
            continue
        if p['regex'] and not p['regex'].search(sentence_of(text, mention['span'])):
            continue
        if p.get('concept_kinds') or p['regex']:
            return p['id']
    return None


def overlap(a, b):
    return min(a[1], b[1]) - max(a[0], b[0])


def is_pp(m):
    return m['assertion'] == 'present' and m['experiencer'] == 'patient'


def label(m):
    return f"{m['assertion']}/{m['experiencer']}"


def gold_types(record, g, misspelled):
    out = []
    if (record['record_id'], g.get('truth_event_id')) in misspelled:
        out.append('misspelling')
    if record['language'] in ('nl', 'fr'):
        out.append(record['language'])
    out += [t for t, ok in (('uncertain', g['assertion'] == 'possible'), ('negated', g['assertion'] == 'absent'),
                            ('hypothetical', g['assertion'] == 'hypothetical'), ('family', g['experiencer'] == 'family'),
                            ('historical', bool(g.get('historical')))) if ok]
    return out or ['plain']


def match_note(gold, ext, ancestors):
    """(pairs {gold index: ext index}, ancestor {gold index: ext index}, ext_ancestor {ext index: gold index}): exact-concept
    one-to-one matches by overlap, then ancestor-only relations among what is left."""
    pairs, taken = {}, set()
    for gi, g in enumerate(gold):
        best = None
        for ei, e in enumerate(ext):
            ov = overlap(g['span'], e['span'])
            if ei not in taken and ov > 0 and e['concept'] == g['concept'] and (best is None or ov > best[0]):
                best = (ov, ei)
        if best:
            pairs[gi] = best[1]
            taken.add(best[1])
    related = lambda a, b: a != b and (b in ancestors.get(a, ()) or a in ancestors.get(b, ()))  # noqa: E731
    anc, ext_anc = {}, {}
    for gi, g in enumerate(gold):
        for ei, e in enumerate(ext):
            if gi not in pairs and ei not in taken and overlap(g['span'], e['span']) > 0 and related(g['concept'], e['concept']):
                anc.setdefault(gi, ei)
                ext_anc.setdefault(ei, gi)
    return pairs, anc, ext_anc


def temporal_arm(patient, record, previous, span):
    """(start range or None, rule or reason) for a span under `normalised_v1`'s clamp."""
    got = mt.normalise(record['text'], span, record['occurred'], patient['birth_date'], previous)
    floor, top = si.earliest(patient), si.micros(record['occurred']['latest'])
    if 'reason' in got:
        return None, got['reason']
    lo, hi = max(floor, si.micros(got['earliest'])), min(top, si.micros(got['latest']))
    return ([lo, hi], got['rule']) if lo <= hi else (None, 'outside_d30')


def evaluate(cohort, layer):
    """Every count for one cohort and its extracted layer (raises `LayerRefused` if the layer does not check)."""
    ml.check_layer(cohort, layer)
    concepts = cohort['concepts']
    ancestors = si.ancestor_closure(concepts)
    patterns = unannotated_patterns()
    extracted = {(n['patient_id'], n['source'], n['record_id']): n['annotations'] for n in layer['notes']}
    c = Counter()
    types = {t: Counter() for t in CASE_TYPES}
    emitted_types = {}
    confusion = Counter()
    widths = {'gt': [], 'xt': [], 'd30': []}
    misses = []
    for patient in sorted(cohort['patients'], key=lambda p: p['patient_id']):
        previous = sm.previous_letters(patient)
        misspelled = {(rid, q['truth_event_id']) for q in patient['quality'] if q['kind'] == 'misspelling'
                      for rid in q['record_ids']}
        for record in patient['records']:
            if record['kind'] not in si.MENTION_KINDS:
                continue
            gold = record.get('mentions', [])
            ext = extracted[(patient['patient_id'], record['source'], record['record_id'])]
            pairs, anc, ext_anc = match_note(gold, ext, ancestors)
            matched_ext = set(pairs.values())
            c['notes'] += 1
            c['gold'] += len(gold)
            c['emitted'] += len(ext)
            c['tp'] += len(pairs)
            c['gold_pp'] += sum(is_pp(g) for g in gold)
            # recall side, per gold mention
            for gi, g in enumerate(gold):
                gt = gold_types(record, g, misspelled)
                hit = gi in pairs
                ok_pp = hit and is_pp(g) and is_pp(ext[pairs[gi]])
                for t in gt:
                    types[t]['gold'] += 1
                    types[t]['matched'] += hit
                    if is_pp(g):
                        types[t]['gold_pp'] += 1
                        types[t]['pp_recalled'] += ok_pp
                    if hit:
                        e = ext[pairs[gi]]
                        types[t]['assertion_exact'] += (label(e) == label(g))
                        types[t]['false_present_patient'] += (is_pp(e) and not is_pp(g))
                if not is_pp(g):
                    klass = label(g).replace('/', '_')
                    c[f'class_{klass}'] += 1
                    c[f'readpp_{klass}'] += hit and is_pp(ext[pairs[gi]])
                if is_pp(g):
                    c['pp_recalled'] += ok_pp
                    c['pp_recalled_lenient'] += ok_pp or (gi in anc and is_pp(ext[anc[gi]]))
                if hit:
                    e = ext[pairs[gi]]
                    confusion[f'{label(g)} -> {label(e)}'] += 1
                    c['matched_assertion_exact'] += label(e) == label(g)
                    if is_pp(g) and is_pp(e):
                        c['temporal_candidates'] += 1
                        try:
                            lo, hi = e0.truth_day(patient, record, gi, ancestors)
                        except e0.Refused:
                            c['temporal_truth_refused'] += 1
                            continue
                        d30 = [si.earliest(patient), si.micros(record['occurred']['latest'])]
                        arms = {name: temporal_arm(patient, record, previous[(record['source'], record['record_id'])], sp)
                                for name, sp in (('gt', g['span']), ('xt', e['span']))}
                        c['temporal_scored'] += 1
                        c['xt_range_differs_from_gt'] += arms['gt'][0] != arms['xt'][0]
                        widths['d30'].append(e0.days_covered(d30))
                        for name, (start, why) in arms.items():
                            c[f'{name}_narrowed'] += start is not None
                            c[f'{name}_fallback'] += start is None
                            widths[name].append(e0.days_covered(start or d30))
                            if start is not None and not (start[0] <= hi and lo <= start[1]):
                                c[f'{name}_misses'] += 1
                                if name == 'xt':
                                    misses.append({'record_id': record['record_id'], 'rule': why,
                                                   'text': record['text'][e['span'][0]:e['span'][1]]})
            # precision side, per emitted mention
            for ei, e in enumerate(ext):
                lang = record['language']
                kinds = [f'lang_{lang}', f"assertion_{e['assertion']}", f"experiencer_{e['experiencer']}"]
                if e.get('historical'):
                    kinds.append('historical')
                if ei in matched_ext:
                    status = 'tp'
                else:
                    rule = unannotated_rule(patterns, concepts, record['text'], e)
                    if rule:
                        status = 'unannotated'
                        c[f'unannotated_{rule}'] += 1
                    elif ei in ext_anc:
                        status = 'ancestor_only'
                    elif any(overlap(g['span'], e['span']) > 0 for g in gold):
                        status = 'concept_error'
                    else:
                        status = 'spurious'
                c[f'emitted_{status}'] += 1
                for k in kinds:
                    emitted_types.setdefault(k, Counter())[status] += 1
                    emitted_types[k]['emitted'] += 1
                if is_pp(e):
                    c['emitted_pp'] += 1
                    if status == 'tp':
                        g = gold[[gi for gi, v in pairs.items() if v == ei][0]]
                        if not is_pp(g):
                            c[f'false_pp_assertion_error_gold_{label(g).replace("/", "_")}'] += 1
                    elif status == 'ancestor_only':
                        g = gold[ext_anc[ei]]
                        if not is_pp(g):
                            c[f'false_pp_assertion_error_gold_{label(g).replace("/", "_")}'] += 1
                        else:
                            c['pp_ancestor_only_supported'] += 1
                    elif status in ('concept_error', 'spurious'):
                        c[f'false_pp_{status}'] += 1
    false_pp = sum(v for k, v in c.items() if k.startswith('false_pp_'))
    c['false_pp'] = false_pp
    out = summarise(c, types, emitted_types, confusion, widths, misses)
    out['_widths'] = widths
    return out


def ratio(a, b):
    return round(a / b, 4) if b else None


def quantile(values, q):
    return e0._quantile(values, q)


def summarise(c, types, emitted_types, confusion, widths, misses):
    tp, emitted, gold = c['tp'], c['emitted'], c['gold']
    unann = c['emitted_unannotated']
    out = {
        'counts': dict(sorted(c.items())),
        'concept': {
            'precision_including_unannotated': ratio(tp, emitted),
            'precision_excluding_unannotated_strict': ratio(tp, emitted - unann),
            'precision_excluding_unannotated_lenient': ratio(tp + c['emitted_ancestor_only'], emitted - unann),
            'recall': ratio(tp, gold),
            'f1_excluding_unannotated': (round(2 * (tp / (emitted - unann)) * (tp / gold) /
                                               ((tp / (emitted - unann)) + (tp / gold)), 4)
                                         if tp and emitted - unann and gold else None)},
        'assertion': {'matched': tp, 'exact_assertion_and_experiencer': ratio(c['matched_assertion_exact'], tp),
                      'confusion_gold_to_extracted': dict(sorted(confusion.items()))},
        'rule4': {'emitted_present_patient': c['emitted_pp'], 'false_present_patient': c['false_pp'],
                  'share': ratio(c['false_pp'], c['emitted_pp']),
                  'by_kind': {k: v for k, v in sorted(c.items()) if k.startswith('false_pp_')},
                  'ancestor_only_supported_not_counted': c['pp_ancestor_only_supported'],
                  'per_gold_class_read_as_present_patient': {
                      k[len('class_'):]: {'gold': v, 'read_as_present_patient': c['readpp_' + k[len('class_'):]],
                                         'share': ratio(c['readpp_' + k[len('class_'):]], v)}
                      for k, v in sorted(c.items()) if k.startswith('class_')}},
        'rule5': {'gold_present_patient': c['gold_pp'], 'recalled': c['pp_recalled'],
                  'recall': ratio(c['pp_recalled'], c['gold_pp']),
                  'recall_lenient_ancestor_counts': ratio(c['pp_recalled_lenient'], c['gold_pp'])},
        'temporal': {'matched_present_patient': c['temporal_candidates'], 'scored': c['temporal_scored'],
                     'truth_refused': c['temporal_truth_refused'],
                     'xt_range_differs_from_gt': c['xt_range_differs_from_gt'],
                     **{name: {'narrowed': c[f'{name}_narrowed'], 'fallback': c[f'{name}_fallback'],
                               'misses': c[f'{name}_misses'],
                               'median_days': quantile(widths[name], 0.5), 'p90_days': quantile(widths[name], 0.9)}
                        for name in ('gt', 'xt')},
                     'd30': {'median_days': quantile(widths['d30'], 0.5), 'p90_days': quantile(widths['d30'], 0.9)},
                     'xt_miss_list': misses},
        'per_case_type': {t: {**dict(v), 'recall': ratio(v['matched'], v['gold']),
                              'pp_recall': ratio(v['pp_recalled'], v['gold_pp']),
                              'assertion_exact_of_matched': ratio(v['assertion_exact'], v['matched'])}
                          for t, v in types.items()},
        'emitted_by_kind': {k: dict(v) for k, v in sorted(emitted_types.items())},
    }
    return out


def merge(runs):
    """Pooled summary from per-cohort raw summaries is not additive for ratios: recompute from counts."""
    pooled = Counter()
    types = {t: Counter() for t in CASE_TYPES}
    emitted_types, confusion = {}, Counter()
    widths = {'gt': [], 'xt': [], 'd30': []}
    misses = []
    for r in runs:
        pooled.update(r['counts'])
        for t, v in r['per_case_type'].items():
            types[t].update({k: x for k, x in v.items() if isinstance(x, int)})
        for k, v in r['emitted_by_kind'].items():
            emitted_types.setdefault(k, Counter()).update(v)
        confusion.update(r['assertion']['confusion_gold_to_extracted'])
        for k in widths:
            widths[k] += r['_widths'][k]
        misses += r['temporal']['xt_miss_list']
    return summarise(pooled, types, emitted_types, confusion, widths, misses)


def overlap_figures(cohorts):
    """The share of gold surface forms (distinct text, concept) and of gold mentions a lexicon tier covers: a form is
    covered when a term of its concept is a run of its folded tokens. Tiers: (a) the external-only lexicon (pinned
    releases), (b) a + the catalogue, (c) b + the project's additions. A form no tier covers needs the fuzzy pass or is
    missed."""
    lexicon = json.loads((engine.HERE / 'data/lexicon.json').read_text(encoding='utf-8'))
    additions = json.loads((engine.HERE / 'data/project_additions.json').read_text(encoding='utf-8'))
    tiers = {'external': [t for t in lexicon['terms'] if t['source'] != 'catalogue'],
             'catalogue': [t for t in lexicon['terms'] if t['source'] == 'catalogue'],
             'additions': additions['terms']}

    def covers(terms, text, concept):
        raws = [t[2] for t in tokens(text)]
        keys = [fold_token(r) for r in raws]
        for t in terms:
            if t['concept'] != concept:
                continue
            if t.get('case_sensitive'):
                want = [x[2] for x in tokens(t['surface'])]
                if any(raws[i:i + len(want)] == want for i in range(len(raws))):
                    return True
            else:
                want = list(term_key(t['surface']))
                n = len(want)
                for i in range(len(keys) - n + 1):
                    window = keys[i:i + n]
                    window[-1] = fold_plural(window[-1])
                    if window == want:
                        return True
        return False

    forms = Counter()
    for cohort in cohorts:
        for p in cohort['patients']:
            for r in p['records']:
                for g in r.get('mentions', []):
                    forms[(g['text'], g['concept'])] += 1
    out = {'distinct_forms': len(forms), 'mentions': sum(forms.values())}
    cumulative = []
    for name in ('external', 'catalogue', 'additions'):
        cumulative += tiers[name]
        alone = [f for f in forms if covers(tiers[name], *f)]
        upto = [f for f in forms if covers(cumulative, *f)]
        out[name] = {'terms': len(tiers[name]), 'forms_covered_alone': len(alone),
                     'mentions_covered_alone': sum(forms[f] for f in alone),
                     'forms_covered_cumulative': len(upto), 'forms_share_cumulative': ratio(len(upto), len(forms)),
                     'mentions_covered_cumulative': sum(forms[f] for f in upto),
                     'mentions_share_cumulative': ratio(sum(forms[f] for f in upto), sum(forms.values()))}
    out['uncovered_forms_need_fuzzy_or_are_missed'] = sorted(f'{t} -> {c}' for (t, c) in forms
                                                              if not covers(cumulative, t, c))
    return out


def load_cohort(seed, tmp):
    return e0.generate(seed, Path(tmp) / f'cohort-{seed}.json')


def run_cohort(cohort):
    layer = xm.extract_layer(cohort)
    result = evaluate(cohort, layer)
    return layer, result


def probe(args):
    seeds = [] if args.no_seeds else list(e0.seeds_of(args.seeds))
    names = (['page'] if args.page else []) + [str(s) for s in seeds]
    runs, cohorts, per = [], [], {}
    with tempfile.TemporaryDirectory(prefix='e1b-probe-') as tmp:
        for name in names:
            cohort = load_cohort(e0.COMMITTED if name == 'page' else int(name), tmp)
            layer, result = run_cohort(cohort)
            cohorts.append(cohort)
            per[name] = {k: v for k, v in result.items() if k != '_widths'}
            runs.append(result)
    pooled = merge(runs)
    report = {'kind': 'development_probe', 'caveat': CAVEAT, 'bars_fixed_in_advance': BARS,
              'extractor': engine.header(), 'cohorts': names, 'pooled': {k: v for k, v in pooled.items()},
              'per_cohort': per, 'overlap': overlap_figures(cohorts), 'contains_patient_level_data': False}
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + '\n',
                                     encoding='utf-8')
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    p = sub.add_parser('probe')
    p.add_argument('--page', action='store_true')
    p.add_argument('--seeds', default=DEVELOPMENT_DEFAULT)
    p.add_argument('--no-seeds', action='store_true')
    p.add_argument('--output')
    q = sub.add_parser('layer')
    q.add_argument('--cohort', required=True)
    q.add_argument('--layer', required=True)
    args = ap.parse_args(argv)
    if args.command == 'probe':
        report = probe(args)
        print(json.dumps({k: report['pooled'][k] for k in ('concept', 'rule4', 'rule5', 'assertion')}, indent=1))
        print(json.dumps(report['pooled']['temporal'] | {'xt_miss_list': report['pooled']['temporal']['xt_miss_list'][:5]}, indent=1))
        print(json.dumps(report['overlap'], indent=1))
        print(CAVEAT)
    else:
        cohort = json.loads(Path(args.cohort).read_text(encoding='utf-8'))
        layer = json.loads(Path(args.layer).read_text(encoding='utf-8'))
        print(json.dumps(evaluate(cohort, layer), indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
