"""The synthetic store the server serves, and the rule that times its letter mentions (E3d).

    python demos/mockups/store_served.py build COHORT.json ROOT [--link linked_v1]    # prints the snapshot directory

`build(cohort, root, link)` has two forms, and `LINKS` names them:

- `link=None` is `store_parity.build(cohort, root)` called through, byte for byte: the converter emitting series
  (D32) through the gene wrapper (D38), mentions timed by D30's `at_or_before_letter`. It is the control and the off
  switch; `store_parity.py` is not edited.
- `link='linked_v1'` is E3b's and E5a's GK arm: the same build with every letter mention linked to the one coded
  event it restates, and a linked medication or diagnosis timed to that event's start (`patterns/mention_link.py`, E3a).
  Linking only narrows a mention's start; no event is added or removed. Phenotype and gene links are recorded and not
  timed.

**The rule is in the build's provenance.** `mention_link.synthetic_provenance` adds the rule text, the linker's digest
and the section patterns' to the provenance, so they enter the snapshot id (E3a rule 7): two rules never share a
snapshot. The manifest copies only the provenance's `labels`, so the build also writes the label `mention_link`
(`LABEL`), the rule's name, which is how a snapshot says which rule built it (`rule_of`). A build with `link=None`
carries no such label, so its provenance and snapshot id are `store_parity.build`'s own.

This module reads no generator truth: it composes existing converters and wrappers and edits none of them.
"""
from __future__ import annotations

from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from patterns import execution_store as es  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
import store_parity  # noqa: E402

LINKS = lk.LINKS            # (None, 'linked_v1')
LABEL = 'mention_link'      # the manifest label naming the rule
MENTION_TIME = 'at_or_before_letter'


def provenance(cohort, skipped, counts, link_counts, link):
    """The build's provenance: the linker's under `link`, with the manifest label naming the rule."""
    out = lk.synthetic_provenance(cohort, skipped, MENTION_TIME, True, gc, counts, None, link, link_counts)
    return {**out, 'labels': {**(out.get('labels') or {}), LABEL: link}}


def patients(cohort, skipped, counts, link_counts, link):
    """The cohort's converted patients under `link` (`linked_v1`: each letter mention linked), as `build` adds them to the store.
    Factored out of `build` (E5b) so that the opt-in premise build (`store_premise.py`) starts from exactly the served patients
    without importing the linker."""
    return lk.iter_patients(cohort, skipped, MENTION_TIME, True, gc, counts, None, link, link_counts)


def build(cohort, root, link=None, link_counts=None):
    """The snapshot directory of `cohort` built under `link` (`None` or 'linked_v1'). `link_counts`, when given, receives
    the linker's counts."""
    if link not in LINKS:
        raise ValueError(f'UNKNOWN_MENTION_LINK: {link!r}')
    if link is None:
        return store_parity.build(cohort, root)
    skipped, counts = {}, {}
    link_counts = {} if link_counts is None else link_counts
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for patient in patients(cohort, skipped, counts, link_counts, link):
            builder.add(patient)
        return builder.finish(provenance(cohort, skipped, counts, link_counts, link))


def rule_of(store):
    """The rule that built an open store, from its own manifest (its label), or None."""
    return (store.manifest.get('labels') or {}).get(LABEL)


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('build')
    p.add_argument('cohort')
    p.add_argument('root')
    p.add_argument('--link', choices=[x for x in LINKS if x])
    args = parser.parse_args(argv)
    print(build(json.loads(Path(args.cohort).read_text()), Path(args.root), args.link))
    return 0


if __name__ == '__main__':
    sys.exit(main())
