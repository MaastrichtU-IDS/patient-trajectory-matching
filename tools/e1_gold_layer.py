#!/usr/bin/env python3
"""E1a: export a cohort's gold mention annotations as a mention layer (`patterns/mention_layer.py`), and measure E1a.

    python tools/e1_gold_layer.py export --cohort COHORT.json --output LAYER.json
    python tools/e1_gold_layer.py identity [--seeds 6401-6403] [--page]
    python tools/e1_gold_layer.py ruled [--page] [--seeds 6405-6430] [--development-seeds 6401-6404] [--no-store]
                                        [--output verification/e1a-mention-layer-report.json]

`identity` is a development probe: rule 2's converter-level identity and rule 1's default equality, counts only.

`ruled` is E1a's ruled run (decision log, E1a). Run it under the bench lock (it generates the cohorts). Per cohort it
measures, and the report (`verification/e1a-mention-layer-report.json`) holds, field by field:
- `rule1`: for every no-layer function (`convert_patient`, `iter_patients`, `synthetic_provenance`,
  `synthetic_ingest`) equal to `synthetic_mentions`' (canonical JSON), both timings, both bases, series on and off;
- `rule2`: for G (D30 timing) and GT (`normalised_v1`) through the gold layer, `differing_patients` (0), the header
  and the provenance equal but for `mention_source`; the lower bounds `g_mention_events` > 0 and
  `gold_mention_count_equals_cohort`; and, with DuckDB, `store`: G and GT built both ways, every table's
  `content_digest` equal and only `input_digest` and `snapshot_id` differing;
- `rule3`: (a) `empty_layer_mention_events` (0) and `empty_layer_other_events_equal_g`; (b) `mention_events` (> 0) and
  `rotated_changed_concepts` (equal to it); (c) the output unchanged with the cohort's own mentions, truth links,
  truth and data-quality cases deleted, both timings; (d) the output unchanged under `normalised_v1` and the layer
  digest moved when `time_expression` is rewritten and `historical` flipped (`flipped_historical` > 0);
- `rule4`: the code each of the eight planted defects was refused by, and that the unperturbed layer is accepted;
- `met`, `base` (the commit E1a branches from), the cohorts' sha256, the artifact digests (bound by
  `tools/check_report_provenance.py`), `contains_patient_level_data: false`.
The cohorts are the page's (used in development) and the `--seeds`; `--development-seeds` are measured apart and do
not enter `met`.

The gold layer holds, for every note, the cohort's own mentions: the five fields the converter reads and the optional
fields the schema lists (for evaluation), in the cohort's order. It carries no link to the generator's truth. This is
a tool: it may read a record's `mentions`, as the converter does. The layer is synthetic data and stays in
`~/ptm-local`; only digests and counts are committed.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from e1_truth_strip import strip  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

try:
    from patterns import execution_store as es  # noqa: E402
    import duckdb  # noqa: E402,F401
except ImportError:  # pragma: no cover - the store extra is optional
    es = None

GENERATOR = ROOT / 'demos/mockups/synthetic/generate.py'
D30, NORMALISED = 'at_or_before_letter', sm.NORMALISED
ARTIFACTS = ('tools/e1_gold_layer.py', 'patterns/mention_layer.py', 'schemas/mention-layer-1.0.schema.json',
             'patterns/synthetic_mentions.py', 'patterns/mention_time.py', 'patterns/synthetic_ingest.py',
             'patterns/store_conditions_gene.py', 'patterns/execution_store.py', 'demos/mockups/store_parity.py',
             'demos/mockups/synthetic/generate.py')
REPORT = 'verification/e1a-mention-layer-report.json'
FLIPPED = 'on 01-01-1990'


def gold_layer(cohort):
    """The sealed gold layer of `cohort`."""
    keep = list(ml.CONVERTER_FIELDS) + sorted(ml.optional_mention_fields())
    annotations = {key: [ml.pick(m, keep, strict=False) for m in record.get('mentions', [])]
                   for key, record in ml.cohort_notes(cohort).items()}
    return ml.build_layer(cohort, annotations, 'gold')


def own_mention_count(cohort):
    """How many mentions the cohort's own annotations hold (a tool, so it reads them)."""
    return sum(len(record.get('mentions', [])) for record in ml.cohort_notes(cohort).values())


def _seeds(text):
    out = []
    for part in text.split(','):
        lo, _, hi = part.partition('-')
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def _generate(seed):
    """(cohort, sha256 of its file); the page's cohort is the generator's default seed (`seed` None)."""
    with tempfile.TemporaryDirectory(prefix='e1a-') as tmp:
        args = [sys.executable, str(GENERATOR), '--output', f'{tmp}/cohort.json'] + ([] if seed is None else ['--seed', str(seed)])
        subprocess.run(args, check=True, capture_output=True, cwd=ROOT)
        data = Path(f'{tmp}/cohort.json').read_bytes()
    return json.loads(data.decode('utf-8')), hashlib.sha256(data).hexdigest()


def _same(a, b):
    return ml.canonical(a) == ml.canonical(b)


def _copy(value):
    return json.loads(json.dumps(value))


def _events(ingest, kind=None):
    return [e for p in ingest['patients'] for e in p['events'] if kind is None or e['kind'] == kind]


# Planting each named defect once (the refusal rule's tests and the ruled run share these).

def plant(cohort, layer, other, code):
    """(cohort, layer) with `code`'s defect planted once; `other` is another cohort's (cohort, layer)."""
    cohort, layer = _copy(cohort), _copy(layer)
    entry = next(e for e in layer['notes'] if e['annotations'])
    if code == 'MENTION_LAYER_TEXT_MISMATCH':
        patient = next(p for p in cohort['patients'] if p['patient_id'] == entry['patient_id'])
        note = next(r for r in patient['records'] if r['record_id'] == entry['record_id'] and r['source'] == entry['source'])
        note['text'] = note['text'][:-1] + ('!' if note['text'][-1] != '!' else '?')
    elif code == 'MENTION_LAYER_INCOMPLETE':
        layer['notes'].remove(entry)
        layer['header']['note_count'] -= 1
        layer['header']['mention_count'] -= len(entry['annotations'])
        layer['header']['duplicate_mentions'] -= ml.duplicates(entry['annotations'])
        layer = ml.seal(layer)
    elif code == 'MENTION_LAYER_EXTRA_NOTE':
        layer['notes'].append({**entry, 'record_id': 'NOT-A-NOTE', 'annotations': []})
        layer['header']['note_count'] += 1
        layer = ml.seal(layer)
    elif code == 'MENTION_LAYER_COHORT_MISMATCH':
        return other[0], layer
    elif code == 'MENTION_LAYER_DIGEST':
        entry['annotations'][0]['assertion'] = 'absent' if entry['annotations'][0]['assertion'] != 'absent' else 'present'
    elif code == 'MENTION_LAYER_SPAN_MISMATCH':
        lo, hi = entry['annotations'][0]['span']
        entry['annotations'][0]['span'] = [lo + 1, hi + 1]
        layer = ml.seal(layer)
    elif code == 'MENTION_LAYER_UNKNOWN_CONCEPT':
        entry['annotations'][0]['concept'] = 'no_such_concept'
        layer = ml.seal(layer)
    elif code == 'MENTION_LAYER_BAD_FIELD':
        entry['annotations'][0]['assertion'] = 'maybe'
        layer = ml.seal(layer)
    else:
        raise ValueError(code)
    return cohort, layer


def refusal_of(cohort, layer):
    try:
        ml.check_layer(cohort, layer)
    except ml.LayerRefused as err:
        return err.code
    return None


# The measurements, one cohort at a time.

def rule1(cohort):
    """Every no-layer function equal to `synthetic_mentions`'."""
    flags = {}
    for base_name, base in (('synthetic_ingest', si), ('store_conditions_gene', gc)):
        for timing in (D30, NORMALISED):
            for series in (False, True):
                flags[f'synthetic_ingest/{base_name}/{timing}/series={series}'] = _same(
                    ml.synthetic_ingest(cohort, timing, series, base), sm.synthetic_ingest(cohort, timing, series, base))
    codes = si._codes(cohort)
    for timing in (D30, NORMALISED):
        a_skipped, b_skipped, a_counts, b_counts = {}, {}, {}, {}
        a = list(ml.iter_patients(cohort, a_skipped, timing, True, gc, a_counts))
        b = list(sm.iter_patients(cohort, b_skipped, timing, True, gc, b_counts))
        flags[f'iter_patients/{timing}'] = _same([a, a_skipped, a_counts], [b, b_skipped, b_counts])
        flags[f'synthetic_provenance/{timing}'] = _same(
            ml.synthetic_provenance(cohort, a_skipped, timing, True, gc, a_counts),
            sm.synthetic_provenance(cohort, b_skipped, timing, True, gc, b_counts))
        flags[f'convert_patient/{timing}'] = all(
            _same(ml.convert_patient(p, codes, timing, True, gc, {}), sm.convert_patient(p, codes, timing, True, gc, {}))
            for p in cohort['patients'])
    flags['default_equals_converters_own'] = _same(ml.synthetic_ingest(cohort), si.synthetic_ingest(cohort)) and _same(
        ml.synthetic_ingest(cohort, series=True, base=gc), gc.synthetic_ingest(cohort, series=True))
    return {'equal': flags, 'all_equal': all(flags.values())}


def store_identity(plain, through, tmp):
    """Build both ingests with DuckDB: every table's `content_digest` equal; only `input_digest` and `snapshot_id` may
    differ (the provenance differs by `mention_source`)."""
    a = json.loads((Path(es.build(plain, Path(tmp) / 'a')) / 'manifest.json').read_text(encoding='utf-8'))
    b = json.loads((Path(es.build(through, Path(tmp) / 'b')) / 'manifest.json').read_text(encoding='utf-8'))
    tables = {name: (t['rows'], t['content_digest']) for name, t in a['tables'].items()}
    return {'tables': len(tables), 'content_digests_equal': tables == {n: (t['rows'], t['content_digest']) for n, t in b['tables'].items()},
            'input_digest_differs': a['input_digest'] != b['input_digest'],
            'snapshot_id_differs': a['snapshot_id'] != b['snapshot_id']}


def rule2(cohort, layer, store):
    out = {}
    for name, timing in (('G', D30), ('GT', NORMALISED)):
        plain = sm.synthetic_ingest(cohort, timing, True, gc)
        through = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
        by = {p['patient_id']: p for p in plain['patients']}
        differing = sum(not _same(p, by[p['patient_id']]) for p in through['patients'])
        out[name] = {
            'patients': len(through['patients']), 'differing_patients': differing,
            'header_equal': _same({k: v for k, v in through.items() if k not in ('provenance', 'patients')},
                                  {k: v for k, v in plain.items() if k not in ('provenance', 'patients')}),
            'provenance_differs_only_by_mention_source': _same(
                {k: v for k, v in through['provenance'].items() if k != 'mention_source'}, plain['provenance'])
            and 'mention_source' in through['provenance'],
            'mention_events': len(_events(plain, 'mention'))}
        if store and es is not None:
            with tempfile.TemporaryDirectory(prefix='e1a-store-') as tmp:
                out[name]['store'] = store_identity(plain, through, tmp)
    out['g_is_converters_own'] = _same(gc.synthetic_ingest(cohort, series=True)['patients'],
                                       ml.synthetic_ingest(cohort, series=True, base=gc, layer=layer)['patients'])
    out['g_mention_events'] = out['G']['mention_events']
    out['gold_mention_count'] = layer['header']['mention_count']
    out['gold_mention_count_equals_cohort'] = layer['header']['mention_count'] == own_mention_count(cohort)
    out['gold_duplicate_mentions'] = layer['header']['duplicate_mentions']
    return out


def rule3(cohort, layer):
    out = {}
    plain = sm.synthetic_ingest(cohort, D30, True, gc)
    empty = _copy(layer)
    for e in empty['notes']:
        e['annotations'] = []
    empty['header']['mention_count'] = 0
    empty['header']['duplicate_mentions'] = 0
    got = ml.synthetic_ingest(cohort, D30, True, gc, layer=ml.seal(empty))
    out['empty_layer_mention_events'] = len(_events(got, 'mention'))
    out['empty_layer_other_events_equal_g'] = all(
        _same(a['events'], [e for e in b['events'] if e['kind'] != 'mention']) and _same(a['coverage'], b['coverage'])
        for a, b in zip(got['patients'], plain['patients']))
    ids = sorted(cohort['concepts'])
    rotated = _copy(layer)
    for e in rotated['notes']:
        for m in e['annotations']:
            m['concept'] = ids[(ids.index(m['concept']) + 1) % len(ids)]
    got = ml.synthetic_ingest(cohort, D30, True, gc, layer=ml.seal(rotated))
    x = {e['event_id']: e for p in got['patients'] for e in p['events'] if e['kind'] == 'mention'}
    y = {e['event_id']: e for p in plain['patients'] for e in p['events'] if e['kind'] == 'mention'}
    out['mention_events'] = len(y)
    out['rotated_same_events'] = set(x) == set(y)
    out['rotated_changed_concepts'] = sum(x[k]['concepts'] != y[k]['concepts'] for k in x.keys() & y.keys())
    stripped = strip(cohort)
    out['output_unchanged_without_own_annotations_or_truth'] = all(
        _same(ml.synthetic_ingest(stripped, t, True, gc, layer=layer), ml.synthetic_ingest(cohort, t, True, gc, layer=layer))
        for t in (D30, NORMALISED))
    edited, flipped, rewritten = _copy(layer), 0, 0
    optional = ml.optional_mention_fields()
    for e in edited['notes']:
        for m in e['annotations']:
            for key, kind in optional.items():
                if key in m and kind == 'boolean':
                    m[key], flipped = not m[key], flipped + 1
                elif key in m and kind == 'string':
                    m[key], rewritten = FLIPPED, rewritten + 1
    edited = ml.seal(edited)
    base = ml.synthetic_ingest(cohort, NORMALISED, True, gc, layer=layer)
    moved = ml.synthetic_ingest(cohort, NORMALISED, True, gc, layer=edited)
    out['flipped_historical'] = flipped
    out['rewritten_time_expression'] = rewritten
    out['evaluation_fields_leave_patients_unchanged'] = _same(base['patients'], moved['patients'])
    out['evaluation_fields_move_layer_digest'] = layer['layer_sha256'] != edited['layer_sha256']
    return out


def rule4(cohort, layer, other):
    refused = {code: refusal_of(*plant(cohort, layer, other, code)) for code in ml.CODES}
    return {'unperturbed_accepted': refusal_of(cohort, layer) is None, 'refused_by': refused,
            'each_by_its_own_code': all(code == got for code, got in refused.items())}


def met(entry):
    r1, r2, r3, r4 = entry['rule1'], entry['rule2'], entry['rule3'], entry['rule4']
    stores = [r2[a].get('store') for a in ('G', 'GT') if r2[a].get('store')]
    return {
        'rule1': r1['all_equal'],
        'rule2': all(r2[a]['differing_patients'] == 0 and r2[a]['header_equal']
                     and r2[a]['provenance_differs_only_by_mention_source'] for a in ('G', 'GT'))
        and r2['g_is_converters_own'] and r2['g_mention_events'] > 0 and r2['gold_mention_count_equals_cohort']
        and len(stores) == 2  # both stores must have been built: no DuckDB, or --no-store, means the rule is not met
        and all(s['content_digests_equal'] and s['input_digest_differs'] and s['snapshot_id_differs'] for s in stores),
        'rule3': r3['empty_layer_mention_events'] == 0 and r3['empty_layer_other_events_equal_g']
        and r3['mention_events'] > 0 and r3['rotated_same_events'] and r3['rotated_changed_concepts'] == r3['mention_events']
        and r3['output_unchanged_without_own_annotations_or_truth'] and r3['flipped_historical'] > 0
        and r3['rewritten_time_expression'] > 0 and r3['evaluation_fields_leave_patients_unchanged'] and r3['evaluation_fields_move_layer_digest'],
        'rule4': r4['unperturbed_accepted'] and r4['each_by_its_own_code']}


FOREIGN = (6401, 6402)  # development seeds: the other cohort `MENTION_LAYER_COHORT_MISMATCH` is planted with


def foreign_seed(seed):
    """The development seed whose cohort and layer stand in as "another cohort": 6401, or 6402 for 6401 itself."""
    return FOREIGN[1] if seed == FOREIGN[0] else FOREIGN[0]


def measure(seed, other_seed, store):
    cohort, sha = _generate(seed)
    layer = gold_layer(cohort)
    other = _generate(other_seed)[0]
    entry = {'cohort_sha256': sha, 'layer_sha256': layer['layer_sha256'], 'notes': layer['header']['note_count'],
             'rule1': rule1(cohort), 'rule2': rule2(cohort, layer, store), 'rule3': rule3(cohort, layer),
             'rule4': rule4(cohort, layer, (other, gold_layer(other)))}
    entry['met'] = met(entry)
    return entry


def identity(cohort):
    """The converter-level identity (rule 2) and the default equality (rule 1) on one cohort; counts only."""
    layer = gold_layer(cohort)
    out = rule2(cohort, layer, store=False)
    out['layer_sha256'] = layer['layer_sha256']
    out['default_equals_synthetic_mentions'] = rule1(cohort)['equal']
    return out


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def base_commit():
    """The commit E1a branches from: the merge base of HEAD and main."""
    done = subprocess.run(['git', 'merge-base', 'HEAD', 'main'], capture_output=True, text=True, cwd=ROOT)
    return done.stdout.strip() or None


def ruled(args):
    ruled_seeds = ([None] if args.page else []) + (_seeds(args.seeds) if args.seeds else [])
    development = _seeds(args.development_seeds) if args.development_seeds else []
    store = not args.no_store and es is not None
    cohorts = {}
    for i, seed in enumerate(ruled_seeds):
        cohorts['page' if seed is None else str(seed)] = measure(seed, foreign_seed(seed), store)
        print('measured', 'page' if seed is None else seed, cohorts['page' if seed is None else str(seed)]['met'], flush=True)
    apart = {str(s): measure(s, foreign_seed(s), store) for s in development}
    rules = {name: all(c['met'][name] for c in cohorts.values()) for name in ('rule1', 'rule2', 'rule3', 'rule4')}
    report = {
        'rule': ('E1a rules 1 to 4 (decision log, E1a): the mention layer through patterns/mention_layer.py: the default '
                 'unchanged, the gold layer identical to arms G and GT (and, with DuckDB, equal table content digests), '
                 'the layer read, and each named refusal planted once per cohort'),
        'base': base_commit(), 'cohorts_ruled': list(cohorts), 'page_used_in_development': True,
        'store_level_identity': store, 'store_checked': store, 'rules_met': rules, 'met': all(rules.values()) and bool(cohorts),
        'cohorts': cohorts, 'development_cohorts_reported_apart': apart,
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    Path(args.output).write_text(json.dumps(report, indent=1) + '\n', encoding='utf-8')
    print(json.dumps({'rules_met': rules, 'met': report['met']}))
    return 0 if report['met'] else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    e = sub.add_parser('export', help='write a cohort\'s gold layer')
    e.add_argument('--cohort', required=True, help='the cohort JSON (demos/mockups/synthetic/generate.py)')
    e.add_argument('--output', required=True, help='where to write the layer')
    i = sub.add_parser('identity', help='a development probe')
    i.add_argument('--seeds', default='', help="e.g. '6401-6403'")
    i.add_argument('--page', action='store_true', help="also the page's cohort (the generator's default seed)")
    r = sub.add_parser('ruled', help="E1a's ruled run (bench lock)")
    r.add_argument('--page', action='store_true')
    r.add_argument('--seeds', default='')
    r.add_argument('--development-seeds', default='')
    r.add_argument('--no-store', action='store_true', help='development only: skip the DuckDB store-level identity (then rule 2, and `met`, are false)')
    r.add_argument('--output', default=str(ROOT / REPORT))
    args = ap.parse_args(argv)
    if args.command == 'ruled':
        return ruled(args)
    if args.command == 'identity':
        results = {}
        for seed in ([None] if args.page else []) + (_seeds(args.seeds) if args.seeds else []):
            results['page' if seed is None else seed] = identity(_generate(seed)[0])
        print(json.dumps(results, indent=1))
        ok = all(r[a]['differing_patients'] == 0 and r[a]['header_equal'] and r[a]['provenance_differs_only_by_mention_source']
                 for r in results.values() for a in ('G', 'GT')) and all(
            r['g_is_converters_own'] and all(r['default_equals_synthetic_mentions'].values()) for r in results.values())
        print('identity holds on every cohort' if ok else 'IDENTITY FAILS')
        return 0 if ok else 1
    cohort = json.loads(Path(args.cohort).read_text(encoding='utf-8'))
    layer = gold_layer(cohort)
    ml.check_layer(cohort, layer)
    Path(args.output).write_text(json.dumps(layer, ensure_ascii=False, indent=1) + '\n', encoding='utf-8')
    print(f"{layer['header']['note_count']} notes, {layer['header']['mention_count']} mentions, "
          f"layer_sha256 {layer['layer_sha256']}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
