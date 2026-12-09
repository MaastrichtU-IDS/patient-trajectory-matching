"""The synthetic store the server serves, and the rules that time its letter mentions (E3d, E0d).

    python demos/mockups/store_served.py build COHORT.json ROOT [--link linked_v1] [--time normalised_v2]   # prints the snapshot directory

`build(cohort, root, link, link_counts=None, time=None)` has three forms; `LINKS` and `TIMES` name the rules:

- `link=None` is `store_parity.build(cohort, root)` called through, byte for byte: the converter emitting series
  (D32) through the gene wrapper (D38), mentions timed by D30's `at_or_before_letter`. It is the control and the off
  switch; `store_parity.py` is not edited.
- `link='linked_v1'` is E3b's and E5a's GK arm: the same build with every letter mention linked to the one coded
  event it restates, and a linked medication or diagnosis timed to that event's start (`patterns/mention_link.py`, E3a).
  Linking only narrows a mention's start; no event is added or removed. Phenotype and gene links are recorded and not
  timed.
- `link='linked_v1', time='normalised_v2'` (E0d) first times each mention from its letter's wording
  (`patterns/synthetic_mentions2.NormalisedBase` around the gene wrapper: `patterns/mention_time2.py`'s range, clamped
  to D30's) and then links it. It is E0c's GTK2 arm on the cohort's own annotations. `time` without `link` is refused
  (`MENTION_TIME_NEEDS_LINK`), so only these three forms exist. The normaliser is imported only when `time` is set
  (its import costs about 1.75 s and 70 MiB), so the other two forms do not pay for it.

**The rules are in the build's provenance.** `mention_link.synthetic_provenance` adds the rule text, the linker's digest
and the section patterns' to the provenance; under `time`, `NormalisedBase.synthetic_provenance` adds v2's rule text
(`mention_time`) and `mention_normaliser` (the modules' and lexicons' digests and the counts, read from the same base
instance after the patients were converted). So they enter the snapshot id (E3a rule 7): two rules never share a
snapshot. The manifest copies only the provenance's `labels`, so the build also writes the label `mention_link`
(`LABEL`), and under `time` the label `mention_time` (`LABEL_TIME`), the rules' names, which is how a snapshot says
which rules built it (`rule_of`, `time_of`). A build with `link=None` carries no such label, so its provenance and
snapshot id are `store_parity.build`'s own; a build with `time=None` carries no `mention_time` label, so it is E3d's
linked build byte for byte.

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

LINKS = lk.LINKS                    # (None, 'linked_v1')
TIMES = (None, 'normalised_v2')     # E0d: None is D30's range under the link; 'normalised_v2' is E0c's normaliser first
LABEL = 'mention_link'              # the manifest label naming the link rule
LABEL_TIME = 'mention_time'         # E0d: the manifest label naming the timing rule (written only when `time` is set)
MENTION_TIME = 'at_or_before_letter'


def provenance(cohort, skipped, counts, link_counts, link, time=None, base=None):
    """The build's provenance: the linker's under `link` (and the normaliser's under `time`, read from `base`, the
    `NormalisedBase` instance the patients were converted with), with the manifest labels naming the rules."""
    mention_time = MENTION_TIME if time is None else time
    out = lk.synthetic_provenance(cohort, skipped, mention_time, True, gc if base is None else base, counts, None, link,
                                  link_counts)
    labels = {**(out.get('labels') or {}), LABEL: link}
    if time is not None:
        labels[LABEL_TIME] = time
    return {**out, 'labels': labels}


def build(cohort, root, link=None, link_counts=None, time=None):
    """The snapshot directory of `cohort` built under `link` (`None` or 'linked_v1') and `time` (`None` or
    'normalised_v2', only with a link). `link_counts`, when given, receives the linker's counts."""
    if link not in LINKS:
        raise ValueError(f'UNKNOWN_MENTION_LINK: {link!r}')
    if time not in TIMES:
        raise ValueError(f'UNKNOWN_MENTION_TIME: {time!r}')
    if time is not None and link is None:
        raise ValueError(f'MENTION_TIME_NEEDS_LINK: {time!r}')
    if link is None:
        return store_parity.build(cohort, root)
    skipped, counts = {}, {}
    link_counts = {} if link_counts is None else link_counts
    base, mention_time = gc, MENTION_TIME
    if time is not None:
        from patterns import synthetic_mentions2 as sm2   # E0d: imported only when a build needs it
        base, mention_time = sm2.NormalisedBase(gc, cohort['concepts']), time
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for patient in lk.iter_patients(cohort, skipped, mention_time, True, base, counts, None, link, link_counts):
            builder.add(patient)
        # The same `base` instance: the normaliser's counts live on it and are complete only after every patient.
        return builder.finish(provenance(cohort, skipped, counts, link_counts, link, time, None if time is None else base))


def rule_of(store):
    """The link rule that built an open store, from its own manifest (its label), or None."""
    return (store.manifest.get('labels') or {}).get(LABEL)


def time_of(store):
    """The timing rule that built an open store, from its own manifest (its label), or None (D30's range)."""
    return (store.manifest.get('labels') or {}).get(LABEL_TIME)


def main(argv=None):
    import argparse
    import json
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('build')
    p.add_argument('cohort')
    p.add_argument('root')
    p.add_argument('--link', choices=[x for x in LINKS if x])
    p.add_argument('--time', choices=[x for x in TIMES if x])
    args = parser.parse_args(argv)
    print(build(json.loads(Path(args.cohort).read_text()), Path(args.root), args.link, time=args.time))
    return 0


if __name__ == '__main__':
    sys.exit(main())
