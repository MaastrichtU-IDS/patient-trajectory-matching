#!/usr/bin/env python3
"""E1b: extract a mention layer from a cohort's letters with the rule-based extractor (`tools/extraction/`).

    python tools/extract_mentions.py --cohort COHORT.json --output LAYER.json

The extractor sees only `patterns.mention_layer.note_projection(cohort)`: each note's record id, source, language, text,
`occurred` and `recorded_at`, and each patient's birth date. The cohort is also handed to `build_layer`, which reads the
notes' keys and texts to bind the layer to the cohort (`notes_sha256`); this tool names no other field of it. The layer
(`kind: extracted`, sealed, accepted by `mention_layer.check_layer`) is synthetic-data output: keep it outside the
repository (`~/ptm-local`). Deterministic: the same cohort and data give a byte-identical file.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from extraction import engine  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402


def extract_layer(cohort, extractor=None):
    """The sealed extracted layer for `cohort`, checked against it. The default is the ruled extractor; one built with
    the informed additions names itself in the header."""
    extractor = engine.Extractor() if extractor is None else extractor
    annotations = engine.extract_projection(ml.note_projection(cohort), extractor)
    layer = ml.build_layer(cohort, annotations, 'extracted', engine.header(extractor.informed))
    ml.check_layer(cohort, layer)
    return layer


def write_layer(layer, path):
    Path(path).write_bytes(ml.canonical(layer) + b'\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--cohort', required=True)
    ap.add_argument('--output', required=True)
    ap.add_argument('--plus-informed', action='store_true',
                    help='the reported arm with the informed additions (never the ruled extractor)')
    args = ap.parse_args(argv)
    cohort = json.loads(Path(args.cohort).read_text(encoding='utf-8'))
    layer = extract_layer(cohort, engine.Extractor(informed=args.plus_informed))
    write_layer(layer, args.output)
    print(json.dumps({'layer_sha256': layer['layer_sha256'], 'extractor': layer['header']['extractor'],
                      'notes': layer['header']['note_count'], 'mention_count': layer['header']['mention_count']}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
