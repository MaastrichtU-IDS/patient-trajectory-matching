#!/usr/bin/env python3
"""E1a: export a cohort's gold mention annotations as a mention layer (`patterns/mention_layer.py`).

    python tools/e1_gold_layer.py export --cohort COHORT.json --output LAYER.json
    python tools/e1_gold_layer.py identity [--seeds 6401-6430] [--page]

`identity` is E1a's rule 2 as a development probe: for each seed (and the page's cohort with `--page`) the gold layer
through the wrapper, with base `store_conditions_gene` and `series`, against `store_parity.build`'s input (G, D30 timing)
and E0b's GT (`normalised_v1`): the number of differing patients (rule: 0), whether the provenance differs only by
`mention_source`, and, with no layer, whether the wrapper equals `synthetic_mentions` for both timings and both bases.
It prints counts and digests only. It takes no lock and builds no store (the converter's output is the store's input).

The gold layer holds, for every note, the cohort's own mentions: the five fields the converter reads and the optional
fields the schema lists (`schemas/mention-layer-1.0.schema.json`, for evaluation), in the cohort's order. It carries no
link to the generator's truth. Through the wrapper it must reproduce the converter's own output byte for byte (E1a
rule 2); it is also the layer a later extractor's output is scored against.

This is a tool: it may read a record's `mentions`, as the converter does. It names nothing of the truth, the
data-quality cases or a truth link (a test checks the source). The layer is synthetic data and stays in `~/ptm-local`;
only digests and counts are committed.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from patterns import mention_layer as ml  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import synthetic_mentions as sm  # noqa: E402

GENERATOR = ROOT / 'demos/mockups/synthetic/generate.py'


def gold_layer(cohort):
    """The sealed gold layer of `cohort`."""
    keep = list(ml.CONVERTER_FIELDS) + sorted(ml.optional_mention_fields())
    annotations = {key: [{k: m[k] for k in keep if k in m} for m in record.get('mentions', [])]
                   for key, record in ml.cohort_notes(cohort).items()}
    return ml.build_layer(cohort, annotations, 'gold')


def _seeds(text):
    out = []
    for part in text.split(','):
        lo, _, hi = part.partition('-')
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def _generate(seed):
    with tempfile.TemporaryDirectory(prefix='e1a-') as tmp:
        args = [sys.executable, str(GENERATOR), '--output', f'{tmp}/cohort.json'] + ([] if seed is None else ['--seed', str(seed)])
        subprocess.run(args, check=True, capture_output=True, cwd=ROOT)
        return json.loads(Path(f'{tmp}/cohort.json').read_text(encoding='utf-8'))


def _same(a, b):
    return ml.canonical(a) == ml.canonical(b)


def identity(cohort):
    """E1a rule 2 (and the first half of rule 1) on one cohort; counts only."""
    layer = gold_layer(cohort)
    out = {'layer_sha256': layer['layer_sha256'], 'notes': layer['header']['note_count'],
           'mentions': layer['header']['mention_count']}
    for name, timing in (('G', 'at_or_before_letter'), ('GT', sm.NORMALISED)):
        plain = sm.synthetic_ingest(cohort, timing, True, gc)
        through = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
        by = {p['patient_id']: p for p in plain['patients']}
        differing = sum(not _same(p, by[p['patient_id']]) for p in through['patients'])
        prov = {k: v for k, v in through['provenance'].items() if k != 'mention_source'}
        out[name] = {'patients': len(through['patients']), 'differing_patients': differing,
                     'header_equal': _same({k: v for k, v in through.items() if k not in ('provenance', 'patients')},
                                           {k: v for k, v in plain.items() if k not in ('provenance', 'patients')}),
                     'provenance_differs_only_by_mention_source': _same(prov, plain['provenance'])
                     and 'mention_source' in through['provenance']}
    out['G_is_converters_own'] = _same(gc.synthetic_ingest(cohort, series=True)['patients'],
                                       ml.synthetic_ingest(cohort, series=True, base=gc, layer=layer)['patients'])
    default = {}
    for base_name, base in (('synthetic_ingest', si), ('store_conditions_gene', gc)):
        for timing in ('at_or_before_letter', sm.NORMALISED):
            for series in (False, True):
                default[f'{base_name}/{timing}/series={series}'] = _same(
                    ml.synthetic_ingest(cohort, timing, series, base), sm.synthetic_ingest(cohort, timing, series, base))
    out['default_equals_synthetic_mentions'] = default
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    sub = ap.add_subparsers(dest='command', required=True)
    e = sub.add_parser('export', help='write a cohort\'s gold layer')
    e.add_argument('--cohort', required=True, help='the cohort JSON (demos/mockups/synthetic/generate.py)')
    e.add_argument('--output', required=True, help='where to write the layer')
    i = sub.add_parser('identity', help='rule 2 as a probe')
    i.add_argument('--seeds', default='', help="e.g. '6401-6403'")
    i.add_argument('--page', action='store_true', help="also the page's cohort (the generator's default seed)")
    args = ap.parse_args(argv)
    if args.command == 'identity':
        results = {}
        for seed in ([None] if args.page else []) + (_seeds(args.seeds) if args.seeds else []):
            results['page' if seed is None else seed] = identity(_generate(seed))
        print(json.dumps(results, indent=1))
        ok = all(r[a]['differing_patients'] == 0 and r[a]['header_equal'] and r[a]['provenance_differs_only_by_mention_source']
                 for r in results.values() for a in ('G', 'GT')) and all(
            r['G_is_converters_own'] and all(r['default_equals_synthetic_mentions'].values()) for r in results.values())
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
