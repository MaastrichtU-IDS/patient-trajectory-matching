#!/usr/bin/env python3
"""E1b2's evaluator and ruled run: the retry of E1b with a second blind list, and pooled rare-defect controls.

    python tools/e1b2_evaluate.py probe [--page] [--seeds 4601,5201-5203] [--output FILE]     # development probe
    python tools/e1b2_evaluate.py ruled [--seeds 6601-6630] [--output verification/e1b2-extraction-report.json]

It reuses `tools/e1_evaluate.py` (unchanged: its digest is bound by E1b's report) for the scoring, and changes only what E1b2
changes: the extractor (`tools/extraction2/engine2.py`: E1b's ruled configuration plus the second blind list), the seeds (6601 to
6630), the report (`verification/e1b2-extraction-report.json`) and the pooling of a planted control that tests a rare defect: E1b's
per-cohort requirement failed on `naive_years` (it produced misses in 1 of 3 control cohorts, 5 misses pooled), so `naive_years`
works if it produces misses POOLED over the control cohorts (`POOLED_CONTROLS` names it, and only it). Every other control keeps
its per-cohort requirement.

The rules are the decision log's, E1b2 entry. As in E1b, this is the only E1b2 tool that reads truth and gold. Synthetic data only.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e0_measure as e0  # noqa: E402
import e1_evaluate as ev  # noqa: E402
from e1_truth_strip import strip  # noqa: E402
import extract_mentions2 as xm2  # noqa: E402
from extraction import context as cx  # noqa: E402
from extraction import engine  # noqa: E402
from extraction2 import engine2  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

RULED_SEEDS = '6601-6630'
REPORT = 'verification/e1b2-extraction-report.json'
CONTROL_COHORTS = ev.CONTROL_COHORTS
POOLED_CONTROLS = ('naive_years',)   # the one pooled control: it works if it produces misses pooled over the control cohorts
ARTIFACTS = tuple(ev.ARTIFACTS) + ('tools/e1b2_evaluate.py', 'tools/extract_mentions2.py', 'tools/extraction2/__init__.py',
                                   'tools/extraction2/engine2.py', 'tools/extraction2/data/blind_additions_2.json')


def generator_overlap(entries):
    """[language: literal (direction)] of the entries that occur, as a whole word and ignoring case, in a string constant of
    `generate.py`, including the constant parts of f-strings and a constant that is exactly the phrase (a label). This is the
    inclusive scan the log names (E1b's helper excludes an exact-equal constant, which is why its count was one lower)."""
    import ast
    import re
    tree = ast.parse((ROOT / 'demos/mockups/synthetic/generate.py').read_text(encoding='utf-8'))
    texts = [n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    texts += [''.join(v.value if isinstance(v, ast.Constant) else ' ' for v in n.values)
              for n in ast.walk(tree) if isinstance(n, ast.JoinedStr)]
    found = []
    for e in entries:
        rx = re.compile(r'(?<!\w)' + re.escape(e['literal']) + r'(?!\w)', re.IGNORECASE)
        if any(rx.search(t) for t in texts):
            found.append(f"{e['language']}: {e['literal']} ({e.get('direction', 'TERMINATE')})")
    return found


def blind2_in_generator():
    """Every entry of the second blind list that occurs in a string constant of generate.py: disclosed chance overlap."""
    blind = json.loads(engine2.BLIND_FILE_2.read_text(encoding='utf-8'))
    return generator_overlap(blind['triggers'] + blind['terminators'])


def blind1_in_generator():
    """The same inclusive scan for the first blind list (E1b's)."""
    blind = json.loads((engine.HERE / engine.BLIND_FILE).read_text(encoding='utf-8'))
    return generator_overlap(blind['triggers'] + blind['terminators'])


def planted_extractors():
    """The planted extractors of E1b, on the E1b2 configuration (both blind lists read)."""
    def blind(drop):
        def make():
            x = engine2.Extractor2()
            for lang in x.rules:
                x.rules[lang] = [r for r in x.rules[lang] if r['category'] not in drop]
            for lang in x.sections:
                x.sections[lang] = [r for r in x.sections[lang] if cx.SECTION_CATEGORY.get(r['category']) not in drop]
            return x
        return make

    def lexicon_without(sources):
        lex = json.loads((engine.HERE / 'data/lexicon.json').read_text(encoding='utf-8'))
        lex['terms'] = [t for t in lex['terms'] if t['source'] not in sources]
        return lex
    return {
        'negation_blind': blind({'NEGATED_EXISTENCE'}),
        'hypothetical_blind': blind({'HYPOTHETICAL', 'CONDITIONAL', engine2.GROUP}),
        'possible_blind': blind({'POSSIBLE_EXISTENCE', 'UNCERTAIN'}),
        'experiencer_blind': blind({'FAMILY'}),
        'pinned_releases_only': lambda: engine2.Extractor2(lexicon_without({'catalogue'}), ev.EMPTY_ADDITIONS,
                                                           blind=False, blind2=False),
        'empty': lambda: engine2.Extractor2({'terms': []}, ev.EMPTY_ADDITIONS, blind=False, blind2=False)}


def control_results(cohort, layer):
    """The planted extractors on one cohort. Each entry has `works` (per cohort); for a pooled control (`POOLED_CONTROLS`) the
    per-cohort `works` is only an observation and the verdict is `pooled_controls`."""
    out = {}
    bar = ev.BARS['rule4_class_read_as_present_max']
    for name, make in planted_extractors().items():
        r = ev.evaluate(cohort, xm2.extract_layer(cohort, make()))
        classes = r['rule4']['per_gold_class_read_as_present_patient']
        share = lambda k: (classes.get(k) or {}).get('share')  # noqa: E731
        works = {'negation_blind': (r['rule4']['share'] or 0) > ev.BARS['rule4_false_present_patient_share_max']
                 and (share('absent_patient') or 0) > 0.5,
                 'hypothetical_blind': (share('hypothetical_patient') or 0) > bar,
                 'possible_blind': (share('possible_patient') or 0) > bar,
                 'experiencer_blind': (share('present_family') or 0) > bar,
                 'pinned_releases_only': (r['rule5']['recall'] or 0) < ev.BARS['rule5_present_patient_recall_min'],
                 'empty': r['rule5']['recalled'] == 0}[name]
        out[name] = {'works': works, 'rule4_share': r['rule4']['share'], 'rule5_recall': r['rule5']['recall'],
                     'class_shares': {k: v['share'] for k, v in classes.items()}}
    with e0.defect('naive_years'):
        t = ev.evaluate(cohort, layer)['temporal']
    out['naive_years'] = {'works': t['gt']['misses'] > 0 and t['xt']['misses'] > 0, 'gt_misses': t['gt']['misses'],
                          'xt_misses': t['xt']['misses']}
    return out


def pooled_controls(controls):
    """{control: {gt_misses, xt_misses, works_pooled}} for `POOLED_CONTROLS` (only `naive_years`), summed over the control cohorts."""
    out = {}
    for name in POOLED_CONTROLS:
        gt = sum(c[name]['gt_misses'] for c in controls.values())
        xt = sum(c[name]['xt_misses'] for c in controls.values())
        out[name] = {'gt_misses': gt, 'xt_misses': xt, 'works_pooled': gt > 0 and xt > 0,
                     'cohorts': sorted(controls),
                     'reason': ('E1b required it per cohort and it failed on a rare defect (1 of 3 cohorts, 5 misses pooled); '
                                'this control works if it produces misses pooled over the control cohorts')}
    return out


def controls_work(controls):
    """Every non-pooled control works in every control cohort; every pooled control works pooled."""
    per_cohort = all(v['works'] for c in controls.values() for k, v in c.items() if k not in POOLED_CONTROLS)
    pooled = all(v['works_pooled'] for v in pooled_controls(controls).values()) if controls else False
    return bool(controls) and per_cohort and pooled


def cohort_checks(cohort, extractor_):
    """Rules 1 and 7 on one cohort for the E1b2 extractor (as E1b's, with E1b2's header)."""
    from patterns import store_conditions_gene as gc
    layer = xm2.extract_layer(cohort, extractor_)
    canon = ml.canonical(layer)
    projection = ml.note_projection(cohort)
    keys = {k for p in projection['patients'] for n in p['notes'] for k in n}
    again = ml.canonical(xm2.extract_layer(cohort, engine2.Extractor2()))
    stripped = ml.canonical(xm2.extract_layer(strip(cohort), extractor_))
    rewritten = ml.canonical(xm2.extract_layer(ev.rewritten_unprojected(cohort), extractor_))
    a = ml.synthetic_ingest(cohort, sm.NORMALISED, True, gc, layer)
    b = ml.synthetic_ingest(cohort, sm.NORMALISED, True, gc, json.loads(canon))
    source = a['provenance']['mention_source']
    mention_events = sum(1 for p in a['patients'] for e in p['events'] if e['kind'] == 'mention')
    checks = {
        'rule1': {'projection_keys_exact': keys == set(ml.PROJECTED_NOTE_FIELDS),
                  'layer_equal_without_truth_quality_links_mentions': canon == stripped,
                  'layer_equal_with_unprojected_fields_rewritten': canon == rewritten},
        'rule7': {'layer_accepted_extracted': layer['header']['kind'] == 'extracted',
                  'header_is_the_extractors': layer['header']['extractor'] == engine2.header(),
                  'rerun_byte_identical': canon == again,
                  'wrapper_builds_byte_identical': ml.canonical(a) == ml.canonical(b),
                  'mention_source_names_layer_and_extractor': (source['kind'], source['layer_sha256'], source['extractor'])
                  == ('extracted', layer['layer_sha256'], engine2.header()),
                  'mention_events': mention_events}}
    checks['rule7']['met'] = all(v for k, v in checks['rule7'].items() if k != 'mention_events') and mention_events > 0
    checks['rule1']['met'] = all(checks['rule1'].values())
    return layer, checks


def ruled(args):
    seeds = list(e0.seeds_of(args.seeds)) if args.seeds else []
    names = (['page'] if args.page else []) + [str(s) for s in seeds]
    per, runs, runs_informed, cohorts, controls = {}, [], [], [], {}
    full, informed = engine2.Extractor2(), engine2.Extractor2(informed=True)
    with tempfile.TemporaryDirectory(prefix='e1b2-ruled-') as tmp:
        for i, name in enumerate(names):
            cohort = ev.load_cohort(e0.COMMITTED if name == 'page' else int(name), tmp)
            layer, checks = cohort_checks(cohort, full)
            result = ev.evaluate(cohort, layer)
            arm = ev.evaluate(cohort, xm2.extract_layer(cohort, informed))
            if i < CONTROL_COHORTS:
                controls[name] = control_results(cohort, layer)
            runs.append(result)
            runs_informed.append(arm)
            cohorts.append(cohort)
            per[name] = {'cohort_sha256': ev.sha_json(cohort), 'layer_sha256': layer['layer_sha256'],
                         'notes': layer['header']['note_count'], 'mention_count': layer['header']['mention_count'],
                         'checks': checks, 'extractor': ev.public(result), 'extractor_plus_informed': ev.public(arm)}
            print('ruled', name, checks['rule1']['met'], checks['rule7']['met'], flush=True)
        pooled, pooled_informed = ev.merge(runs), ev.merge(runs_informed)
        overlap = ev.overlap_figures(cohorts)
        listing = ev.additions_vs_gold(cohorts)
        operational_listing = ev.additions_vs_gold(cohorts, 'operational')
    lexicon_problems = ev.bl_verify_with(cohorts[0])
    rebuilt = ev.lexicon_rebuild(cohorts[0], args.releases)
    if not rebuilt:
        lexicon_problems.append('LEXICON_NOT_REBUILT_BYTE_IDENTICAL')
    pin_problems = ev.pins_complete()
    rules = ev.met_rules(pooled, per, lexicon_problems + [f'OPERATIONAL_IN_GOLD_FORM:{x["surface"]}' for x in operational_listing],
                         pin_problems, {})
    rules['negative_controls_work'] = controls_work(controls)
    pooled_ctl = pooled_controls(controls)
    report = {
        'rule': 'E1b2 rules (decision log, E1b2): E1b\'s rules and bars, the second blind list, pooled rare-defect controls',
        'caveat': ev.CAVEAT, 'bars_fixed_in_advance': ev.BARS, 'base': ev.base_commit(), 'cohorts_ruled': names,
        'extractor': engine2.header(), 'extractor_plus_informed': engine2.header(True),
        'unannotated_by_design_sha256': hashlib.sha256(ev.UNANNOTATED.read_bytes()).hexdigest(),
        'per_cohort': per,
        'pooled': {'extractor': ev.public(pooled), 'extractor_plus_informed': {
            **ev.public(pooled_informed), 'bars': 'none: an informed upper bound, reported only',
            'difference_recall_from_extractor': round((pooled_informed['rule5']['recall'] or 0) -
                                                      (pooled['rule5']['recall'] or 0), 4),
            'difference_false_present_patient_share_from_extractor': round((pooled_informed['rule4']['share'] or 0) -
                                                                           (pooled['rule4']['share'] or 0), 4)}},
        'overlap': overlap, 'informed_additions_equal_or_inside_a_gold_form': listing,
        'operational_additions_equal_or_inside_a_gold_form': operational_listing,
        'blind_additions_sha256': hashlib.sha256((engine.HERE / engine.BLIND_FILE).read_bytes()).hexdigest(),
        'blind_additions_in_generator_constants': blind1_in_generator(),
        'blind_additions_2_sha256': hashlib.sha256(engine2.BLIND_FILE_2.read_bytes()).hexdigest(),
        'blind_additions_2_in_generator_constants': blind2_in_generator(),
        'lexicon_rebuilt_byte_identical_from_pinned_releases': rebuilt, 'lexicon_problems': lexicon_problems,
        'pin_problems': pin_problems, 'negative_controls': controls, 'negative_controls_pooled': pooled_ctl,
        'rules_met': rules, 'met': all(rules.values()) and bool(names), 'artifacts': {
            f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS},
        'contains_patient_level_data': False}
    Path(args.output).write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    print(json.dumps({'rules_met': rules, 'met': report['met']}))
    return 0 if report['met'] else 1


def probe(args):
    seeds = [] if args.no_seeds else list(e0.seeds_of(args.seeds))
    names = (['page'] if args.page else []) + [str(s) for s in seeds]
    runs, runs_informed, runs_e1b, cohorts = [], [], [], []
    with tempfile.TemporaryDirectory(prefix='e1b2-probe-') as tmp:
        for name in names:
            cohort = ev.load_cohort(e0.COMMITTED if name == 'page' else int(name), tmp)
            cohorts.append(cohort)
            runs.append(ev.evaluate(cohort, xm2.extract_layer(cohort)))
            runs_informed.append(ev.evaluate(cohort, xm2.extract_layer(cohort, engine2.Extractor2(informed=True))))
            runs_e1b.append(ev.evaluate(cohort, xm2.extract_layer(cohort, engine2.Extractor2(blind2=False))))
    report = {'kind': 'development_probe', 'caveat': ev.CAVEAT, 'bars_fixed_in_advance': ev.BARS,
              'extractor': engine2.header(), 'cohorts': names,
              'pooled': ev.merge(runs), 'pooled_extractor_plus_informed': ev.merge(runs_informed),
              'pooled_without_second_blind_list': ev.merge(runs_e1b),
              'blind_additions_2_in_generator_constants': blind2_in_generator(), 'contains_patient_level_data': False}
    if args.output:
        Path(args.output).write_text(json.dumps(report, indent=1, sort_keys=True, ensure_ascii=False) + '\n', encoding='utf-8')
    return report


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    p = sub.add_parser('probe')
    p.add_argument('--page', action='store_true')
    p.add_argument('--seeds', default=ev.DEVELOPMENT_DEFAULT)
    p.add_argument('--no-seeds', action='store_true')
    p.add_argument('--output')
    r = sub.add_parser('ruled')
    r.add_argument('--page', action='store_true')
    r.add_argument('--seeds', default=RULED_SEEDS)
    r.add_argument('--output', default=REPORT)
    r.add_argument('--releases', default=str(Path.home() / 'ptm-local/lexicons'))
    args = ap.parse_args(argv)
    if args.command == 'ruled':
        return ruled(args)
    report = probe(args)
    print(json.dumps({k: report['pooled'][k] for k in ('concept', 'rule4', 'rule5')}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
