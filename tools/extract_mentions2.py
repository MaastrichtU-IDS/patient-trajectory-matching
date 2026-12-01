#!/usr/bin/env python3
"""E1b2: extract a mention layer with the E1b2 extractor (`tools/extraction2/engine2.py`): the E1b ruled extractor plus the
second blind list. The CLI of E1b (`tools/extract_mentions.py`) is unchanged.

    python tools/extract_mentions2.py --cohort COHORT.json --output LAYER.json [--plus-informed]

As `extract_mentions.py`: the extractor sees only `note_projection(cohort)`; the layer is `kind: extracted`, sealed and checked;
output stays outside the repository. This is the default of E1b2 and the extractor E1c uses as arm X.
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

from extraction2 import engine2  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402


def extract_layer(cohort, extractor=None):
    """The sealed extracted layer for `cohort` by the E1b2 extractor (default: ruled), checked against it."""
    extractor = engine2.Extractor2() if extractor is None else extractor
    annotations = engine2.engine.extract_projection(ml.note_projection(cohort), extractor)
    layer = ml.build_layer(cohort, annotations, 'extracted', engine2.header(extractor.informed))
    ml.check_layer(cohort, layer)
    return layer


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--cohort', required=True)
    ap.add_argument('--output', required=True)
    ap.add_argument('--plus-informed', action='store_true')
    args = ap.parse_args(argv)
    cohort = json.loads(Path(args.cohort).read_text(encoding='utf-8'))
    layer = extract_layer(cohort, engine2.Extractor2(informed=args.plus_informed))
    Path(args.output).write_bytes(ml.canonical(layer) + b'\n')
    print(json.dumps({'layer_sha256': layer['layer_sha256'], 'extractor': layer['header']['extractor'],
                      'notes': layer['header']['note_count'], 'mention_count': layer['header']['mention_count']}, indent=1))
    return 0


if __name__ == '__main__':
    sys.exit(main())
