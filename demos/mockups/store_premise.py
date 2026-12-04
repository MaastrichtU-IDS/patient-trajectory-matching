"""The opt-in second snapshot of the served trajectory store, and the labelled answer built from two (E5b).

    python demos/mockups/store_premise.py build COHORT.json ROOT      # prints the snapshot directory

**Off by default, never a default.** The served store is E3d's (`store_served.build(..., 'linked_v1')`). `build(cohort, root)`
here is the same build with each phenotype mention then timed by `phenotype_contained_v1` (`patterns/mention_premise.py`), a
rule that rests on the coding-completeness premise: it is one-sided, "no earlier than the coded episode". The premise is named
in the snapshot's provenance (`mention_premise`, which enters the snapshot id) and as the manifest label `mention_premise`
(`LABEL`), which is how a snapshot says it holds the rule (`rule_of`). The default snapshot never carries the label: a store
whose default snapshot does is not served (`store_trajectory`, `STORE_PREMISE_IN_DEFAULT`).

The only way to ask for it is the request field `mention_premise: coding_completeness_v1` (`FIELD`, `PREMISE`). This module
reads no environment variable, setting or storage key.

**Labelled in every answer that relies on it.** `annotate(default, premise)` takes the store's answers to one request on the
default snapshot and on the premise snapshot and returns the premise answer, with a `premise` block on every per-patient result
that differs from the default (status, certainty, relaxations, cost, reason, note, completeness, binding, witness, a relaxed or
unverified match, the patient's narrowed window or index reason) naming what the default answered, and an answer-level `premise`
block counting them. A result equal to the default holds without the premise: the premise snapshot's ranges lie inside the
default's, so its answer is the default's whenever the premise changes nothing.

This module reads no generator truth and does not import the linker: it composes `store_served` and `mention_premise`.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[1]))
sys.path.insert(0, str(HERE))
from patterns import mention_premise as mp  # noqa: E402

PREMISE = mp.PREMISE            # the request field's one value
RULE = mp.RULE                  # the rule served under it
FIELD = 'mention_premise'       # the request field
LABEL = 'mention_premise'       # the manifest label naming the rule
STATEMENT = ('A letter mention of a finding whose time range holds exactly one coded episode of that finding is taken to have '
             'happened no earlier than that episode (and no later than the letter). That is right only if every episode of the '
             'finding was coded.')


def build(cohort, root, counts=None, link_counts=None, rule=RULE):
    """The snapshot directory of `cohort` built as the served store is, with each phenotype mention then timed under `rule`
    (`phenotype_contained_v1`; the two-sided arm is the measurement's). `counts` receives the rule's counts."""
    from patterns import execution_store as es
    from patterns import synthetic_ingest as si
    import store_served
    skipped, base_counts = {}, {}
    counts = {} if counts is None else counts
    link_counts = {} if link_counts is None else link_counts
    catalogue = cohort['concepts']
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for patient in store_served.patients(cohort, skipped, base_counts, link_counts, 'linked_v1'):
            builder.add(mp.premise_patient(patient, catalogue, counts, rule))
        out = store_served.provenance(cohort, skipped, base_counts, link_counts, 'linked_v1')
        out = {**out, 'mention_premise': mp.mention_premise(counts, rule), 'labels': {**out['labels'], LABEL: rule}}
        return builder.finish(out)


def rule_of(store):
    """The premise rule an open store was built under, from its own manifest (its label), or None."""
    return (store.manifest.get('labels') or {}).get(LABEL)


def _canon(value):
    return json.dumps(value, sort_keys=True)


def annotate(default, premise):
    """The premise answer with each relying result qualified, and an answer-level `premise` block. Both answers are
    `TrajectoryStore` answers to the same request (default snapshot, premise snapshot)."""
    theirs = {r['patient_id']: r for r in default['results']}
    windows = {k: (answer.get('index') or {}) for k, answer in (('d', default), ('p', premise))}
    results, relying = [], 0
    for r in premise['results']:
        pid = r['patient_id']
        d = theirs.get(pid)
        differs = sorted(k for k in (set(r) | set(d or {})) if k != 'premise' and _canon(r.get(k)) != _canon((d or {}).get(k)))
        if _canon(windows['d'].get('windows', {}).get(pid)) != _canon(windows['p'].get('windows', {}).get(pid)):
            differs.append('window')
        if _canon(windows['d'].get('reasons', {}).get(pid)) != _canon(windows['p'].get('reasons', {}).get(pid)):
            differs.append('index_reason')
        if d is None:
            differs = sorted(set(differs) | {'result'})
        if not differs:
            results.append(r)
            continue
        relying += 1
        without = ({'status': d['status'], 'certainty': d.get('certainty'), **({'complete': d['complete']} if 'complete' in d else {})}
                   if d is not None else None)
        results.append({**r, 'premise': {'name': PREMISE, 'without': without, 'differs': differs}})
    return {**premise, 'results': results,
            'premise': {'name': PREMISE, 'rule': RULE, 'statement': STATEMENT, 'default_snapshot_id': default['snapshot_id'],
                        'results_relying': relying, 'results': len(results)}}


def main(argv=None):
    import argparse
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    p = sub.add_parser('build')
    p.add_argument('cohort')
    p.add_argument('root')
    args = parser.parse_args(argv)
    print(build(json.loads(Path(args.cohort).read_text()), Path(args.root)))
    return 0


if __name__ == '__main__':
    sys.exit(main())
