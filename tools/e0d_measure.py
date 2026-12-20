#!/usr/bin/env python3
"""E0d's measurement: `normalised_v2` before `linked_v1` as the way the served store times letter mentions (decision log, E0d).

    python tools/e0d_measure.py arms     --seeds A[,B-C] [--extend none|A-B] --output FILE [--node NODE]  # rules 1, 4 (development)
    python tools/e0d_measure.py arms     --ruled [--node NODE]          # the ruled seeds 7501-7530, extended through 7560
    python tools/e0d_measure.py census   (--output FILE | --ruled) [--node NODE]                          # rule 3
    python tools/e0d_measure.py fidelity (--output FILE | --ruled) [--node NODE]                          # rule 5
    python tools/e0d_measure.py worlds   --seed LABEL [--cases N] --output FILE      # rule 2 (development: a label of your own)
    python tools/e0d_measure.py worlds   --ruled                        # 20,000 cases at the ruled label e0d-rule
    python tools/e0d_measure.py defects  --seed LABEL [--cases N] --output FILE
    python tools/e0d_measure.py defects  --ruled                        # 24,000 cases per defect at e0d-defects-rule
    python tools/e0d_measure.py latency  (--output FILE | --ruled) [--pairs 10] [--runs 5] [--node NODE]  # rules 6, 7 (bench lock)
    python tools/e0d_measure.py ruled    [--node NODE]     # rules 1-7, 9 and 12 in order, each to its report (bench lock)
    python tools/e0d_measure.py regenerate [--node NODE]   # rule 10: E3d's and E0c's seven bound reports (bench lock; coordinator)
    python tools/e0d_measure.py same A.json B.json         # rule 9: two reports' results are identical
    python tools/e0d_measure.py structure [--base REF]     # rule 12; default base: git merge-base HEAD origin/main

**Arms.** All are built through `store_served.build`, the exact served path: **P** = `build(c, r, None)`; **K** =
`build(c, r, 'linked_v1')` (served before E0d); **K2** = `build(c, r, 'linked_v1', time='normalised_v2')` (served by E0d);
**GTK2** = `build(with_layer(c, gold), r, 'linked_v1', time='normalised_v2')`, E0c's measured arm (rule 1c); **T** = E0b's oracle.
Every case goes through `e5_measure.match_case` (narrow, simplify, match, apply) with the requests of `e3d_requests.cjs`.

**Seeds and outputs.** A run names its cohorts: the ruled seeds (7501-7560) and the ruled labels (`e0d-rule`,
`e0d-defects-rule`) are refused without `--ruled`, and a command writes to `verification/` only with `--ruled` (otherwise
`--output` is required). Development data: the page's cohort (`page`), 4601 and 5201-5203, and labels of your own.

**Imports.** Of the measurement tools this one imports only `e3d_measure` (and the standard library); it reaches `e0`, `em1`, `e3`,
`e5`, `d52`, `store_served`, `store_parity` and `es` through it, so only E3d's importer check names it. Inside functions it imports
the served modules E3d's tool imports the same way (`store_trajectory`, `server`, `store_query`, `index_hull`, `index_simplify`,
`index_anchor_reference`), which no importer check covers. It imports neither the linker, nor the layer, nor
`synthetic_mentions2`: the served builder does. It reads the generator's truth only through E0b's
oracle for T, and only to judge. Synthetic data only; the reports hold counts and identifiers of generated cohorts.

**`coverage_lost`** (rule 3.4) is E5b's class; `is_coverage_lost`, `coverage_facts` and `able_sources` are copied verbatim from
`tools/e5b_measure.py` at commit 0862923 (branch `feature/e5b-premise-optin`, E5b), with E5b's K/Q read here as K/K2.
"""
from __future__ import annotations

import argparse
from collections import Counter
import hashlib
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tarfile
import tempfile
import time
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import e3d_measure as e3d  # noqa: E402

e0, em1, e3, e5, d52 = e3d.e0, e3d.em1, e3d.e3, e3d.e5, e3d.d52
es, store_parity, store_served = e3d.es, e3d.store_parity, e3d.store_served

LINK, TIME = 'linked_v1', 'normalised_v2'
PROFILES = {'arms': 'e0d-arms-1.0', 'census': 'e0d-census-1.0', 'worlds': 'e0d-worlds-1.0', 'defects': 'e0d-defects-1.0',
            'fidelity': 'e0d-fidelity-1.0', 'latency': 'e0d-latency-1.0', 'regenerate': 'e0d-regeneration-1.0'}
REPORTS = {'arms': 'verification/e0d-arms-report.json', 'census': 'verification/e0d-census-report.json',
           'worlds': 'verification/e0d-worlds-report.json', 'defects': 'verification/e0d-defects-report.json',
           'fidelity': 'verification/e0d-fidelity-report.json', 'latency': 'verification/e0d-latency-verdict.json',
           'regenerate': 'verification/e0d-regeneration-report.json'}
# Ruled (never run before the ruled run): arms on 7501-7530, extended in order through 7560 while a stated template has fewer than
# 30 candidates pooled; worlds and defects at two labels of their own. Development (spent): the page's cohort, 4601, 5201-5203.
ARM_SEEDS = tuple(range(7501, 7531))
ARM_EXTEND = tuple(range(7531, 7561))
RULED_SEEDS = ARM_SEEDS + ARM_EXTEND
WORLDS_SEED, DEFECTS_SEED = 'e0d-rule', 'e0d-defects-rule'
RULED_LABELS = (WORLDS_SEED, DEFECTS_SEED)
WORLDS_CASES, DEFECT_CASES = 20000, e3d.DEFECT_CASES     # rule 2: E3d's case counts
DEV_SEEDS = 'page,4601,5201-5203'
SERVED = e3d.SERVED
STATED, CODED, SEQUENCE, TREE = e3d.STATED, e3d.CODED, e3d.SEQUENCE, e3d.TREE
BLANK = STATED[3]
ARMS = ('P', 'K', 'K2', 'GTK2', 'T')
LIFT = e3d.LIFT                                             # rule 4a: K2's exact, Sequence + Tree, at least K's + 10
STARTUP_S, STARTUP_RSS_MIB, STARTUP_RSS_RATIO = 10.0, 260.0, 1.60   # rule 6a
PREFILL_RATIO = 1.30                                        # rule 6b
MATCH_RATIO, MATCH_SECONDS = 1.25, 1.0                      # rule 7b, 7c
DECIDED_FLOOR = 1000                                        # rule 2a
V2_SHARE = 1.0     # rule 2: the share of the remaining harness mentions v2_tiny narrows (cp1 R2: 1.0, was 0.5)
CLASSES = e3d.CLASSES + ('coverage_lost',)
DATA_DIR = 'patterns/data/mention_time2'
NODE_DEFAULT = str(Path.home() / 'ptm-local/bin/node')


def data_files():
    """Every file of the normaliser's data folder (lexicons, pin, licence), by glob, as E0c binds them."""
    return sorted(f.relative_to(ROOT).as_posix() for f in (ROOT / DATA_DIR).glob('*') if f.is_file())


# E0c's artifact set (E3d's, the data folder, the normaliser, its wrapper and E0c's tools; computed as `e0c_measure.ARTIFACTS` is,
# without importing it), and this tool. A test checks it holds E0c's.
E0C_FILES = ('tools/e0c_measure.py', 'tools/e0c_audit.py', 'patterns/mention_time2.py', 'patterns/synthetic_mentions2.py',
             'tools/extract_cldr_e0c.py', 'tools/e0_measure.py', 'tools/e1d_evaluate.py', 'tools/e3d_measure.py',
             'patterns/mention_link.py', 'patterns/mention_layer.py', 'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py',
             'patterns/store_conditions_gene.py', 'demos/mockups/synthetic/generate.py')
ARTIFACTS = tuple(sorted(set(e3d.ARTIFACTS) | set(data_files()) | set(E0C_FILES) | {'tools/e0d_measure.py'}))
# The seven reports rule 10 regenerates, by name, each by its own tool on its own seeds (argument lists without seeds: each tool's
# own defaults, or E0c's `--ruled`).
REGENERATED = {
    'e3d-arms': ('tools/e3d_measure.py', ['arms', '--node', '{node}'], 'verification/e3d-arms-report.json'),
    'e3d-census': ('tools/e3d_measure.py', ['census', '--node', '{node}'], 'verification/e3d-census-report.json'),
    'e3d-worlds': ('tools/e3d_measure.py', ['worlds'], 'verification/e3d-worlds-report.json'),
    'e3d-defects': ('tools/e3d_measure.py', ['defects'], 'verification/e3d-defects-report.json'),
    'e0c-soundness': ('tools/e0c_measure.py', ['soundness', '--committed', '--ruled', '--output', '{path}'],
                      'verification/e0c-soundness-report.json'),
    'e0c-defects': ('tools/e0c_measure.py', ['defects', '--ruled', '--output', '{path}'], 'verification/e0c-defects-report.json'),
    'e0c-arms': ('tools/e0c_measure.py', ['arms', '--ruled', '--node', '{node}', '--output', '{path}'],
                 'verification/e0c-arms-report.json')}
# Each tool's exit status on success (verification cp1 R3): 0, except E0c's `defects`, whose CLI returns the report dict from
# `main` (`'defects': lambda a: defects(a) or 0`), so `sys.exit(dict)` prints it and exits 1 even when it succeeds. E0c's committed
# report came from its in-process `ruled`, so that CLI path was never exercised; `tools/e0c_measure.py` is not edited here. A crash
# there is still caught by R1's fresh-file check (writing the report is the command's last step) and by the field comparison.
EXPECTED_EXIT = {'e0c-defects': 1}
# The five reports frozen as HISTORICAL (plan 4.2), and the seven regenerated: rule 11's stale set before resolution.
FROZEN = ('verification/e3d-fidelity-report.json', 'verification/e3d-latency-verdict.json', 'verification/e0c-letters-report.json',
          'verification/e0c-fidelity-report.json', 'verification/e0c-ruled-verdict.json')
# From the merge base with origin/main this branch may change only these paths: every output path a command names (the D48b
# lesson), the regenerated reports, the files the plan lists, the importer checks it changes and the test-count files.
ALLOWED_CHANGES = (
    'demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py', 'demos/mockups/test_store_served.py',
    'demos/mockups/test_store_trajectory.py', 'patterns/test_mention_time2.py', 'tools/test_e3d_measure.py',
    'tools/test_e5_measure.py',     # not in the plan's list: its fidelity test's premise needs E3d's served store (disclosed)
    'demos/mockups/test_server_access.py',  # not in the plan's list: D50's costly shape is cheap on K2; a direct matcher waits
                                            # for readiness (the build is ~6 s); disclosed
    'tools/e0d_measure.py', 'tools/test_e0d_measure.py', 'tools/check_report_provenance.py', 'tools/check_test_counts.py',
    'docs/status.md', 'verification/test-count-report.json', '.github/workflows/execution-store.yml',
    '.github/workflows/mockups-image.yml', 'deploy/ids3/mockups.Dockerfile', 'deploy/ids3/mockups.Dockerfile.dockerignore', 'demos/mockups/README.md', 'README.md',
    'docs/decisions/engine-increment-log.md', *REPORTS.values(), *(v[2] for v in REGENERATED.values()),
    # D50c (hosted workers open the server's snapshot) rides as the first two commits of the E0d PR (coordinator's ruling), so
    # rule 12, against the merge base with main, sees its files as changed: `git diff --name-only e928342 cf0d804`.
    'demos/mockups/match_worker.py', 'demos/mockups/server.py', 'deploy/ids3/ptm/dev/README.md', 'deploy/ids3/ptm/dev/app.yaml')
# Files no part of E0d may change (rule 12): the converters and wrappers, the normaliser, the parity builder, the page files,
# the earlier tools, the generator and the D34 runtime record. `server.py` and `match_worker.py` are no longer listed: they
# change in D50c (the PR's first two commits), not in E0d's own commits.
UNTOUCHED = ('patterns/mention_time2.py', 'patterns/synthetic_mentions2.py', 'patterns/mention_link.py', 'patterns/mention_layer.py',
             'patterns/synthetic_mentions.py', 'patterns/synthetic_ingest.py', 'patterns/store_conditions_gene.py',
             'demos/mockups/store_parity.py',
             'demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
             'demos/mockups/patient-first/app.js', 'tools/e3d_measure.py', 'tools/e0c_measure.py',
             'demos/mockups/synthetic/generate.py', 'patterns/build_record.py', 'patterns/scaling_build_worker.py')


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in ARTIFACTS}


def result_digest(report):
    """The sha256 of everything a rerun or a regeneration must reproduce: the report without its artifact digests, its timings and
    its own digest (E0c's convention)."""
    body = {k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256')}
    return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()


def write(output, report):
    e3d.write(str(output), report)


# Seeds, labels and outputs: the ruled ones only with --ruled.

def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_SEEDS[-1]


def seeds_for(args):
    """(declared, extension) of an `arms` run. A run names its cohorts; the ruled seeds come only with --ruled."""
    ruled = getattr(args, 'ruled', False)
    declared = e3d.seeds_of(args.seeds) if args.seeds else (ARM_SEEDS if ruled else None)
    if declared is None:
        raise SystemExit('arms: name the cohorts (--seeds page,4601,5201-5203) or pass --ruled for the ruled seeds')
    extend = getattr(args, 'extend', None)
    extension = () if extend == 'none' else e3d.seeds_of(extend) if extend else (ARM_EXTEND if ruled and not args.seeds else ())
    if not ruled and any(is_ruled_seed(s) for s in (*declared, *extension)):
        raise SystemExit('arms: seeds 7501-7560 are the ruled seeds; they run only with --ruled')
    return declared, extension


def label_for(args, ruled_label):
    """The worlds harness label: the ruled one only with --ruled, otherwise one the caller names."""
    ruled = getattr(args, 'ruled', False)
    label = args.seed or (ruled_label if ruled else None)
    if label is None:
        raise SystemExit('name a development label (--seed e0d-dev) or pass --ruled for the ruled label')
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    return label


def output_for(args, name):
    """A command writes to `verification/` only in the ruled run; otherwise it needs --output."""
    if getattr(args, 'output', None):
        return args.output
    if getattr(args, 'ruled', False):
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS[name]})')


def node_of(args):
    return getattr(args, 'node', None) or os.environ.get('NODE') or NODE_DEFAULT


# E5b's `coverage_lost` (rule 3.4). Copied verbatim from tools/e5b_measure.py at commit 0862923 (E5b, branch
# feature/e5b-premise-optin, `git show 0862923:tools/e5b_measure.py`, lines 745-784); E5b's Q is K2 here.

def coverage_facts(snapshot):
    """({patient_id: [(source, lo, hi)]}, {concept: sorted sources recording it}, the coverage table as sorted rows) of a snapshot."""
    with es.open_store(snapshot) as store:
        table = [tuple(r) for r in store.query('''SELECT p.patient_id, c.source, c.lo, c.hi, c.basis FROM coverage c
                                                   JOIN patients p USING (patient_idx) ORDER BY 1, 2, 3, 4, 5''')]
        recorded = {}
        for source, concept in store.query('SELECT source, concept FROM source_concepts'):
            recorded.setdefault(concept, set()).add(source)
    by_patient = {}
    for pid, source, lo, hi, _basis in table:
        by_patient.setdefault(pid, []).append((source, lo, hi))
    return by_patient, {c: sorted(s) for c, s in recorded.items()}, table


def able_sources(query, recorded):
    """{step: the sources that record any concept the step may bind by}: `COVERAGE_RULE`'s able sources."""
    try:
        per_step = es._step_concepts(query)
    except Exception:  # noqa: BLE001 - a query the engine cannot read has no able sources: nothing is classed coverage_lost
        return {}
    return {step: set().union(*(set(recorded.get(c, ())) for c in concepts)) for step, concepts in per_step.items()}


def is_coverage_lost(k, q, kw, qw, uncovered, rows, able):
    """The closed class `coverage_lost` (E5b, decided after the development census), every condition mechanical: K is `none` and
    complete; Q is `not_comparable` for NO_SOURCE_COVERAGE; Q's window lies inside K's and differs (strictly narrower); the bindings
    are equal; Q names at least one uncovered step and each has a coverage row, of a source that records the step, that meets K's
    window and not Q's (`rows` are the patient's (source, lo, hi), identical in K and Q, asserted by the caller)."""
    kv, qv = k['view'], q['view']
    if not (kv.get('status') == 'none' and kv.get('complete') and qv.get('status') == 'not_comparable'
            and qv.get('reason') == 'NO_SOURCE_COVERAGE'):
        return False
    if kw is None or qw is None or not (kw[0] <= qw[0] and qw[1] <= kw[1] and tuple(kw) != tuple(qw)):
        return False
    if k.get('binding', {}) != q.get('binding', {}) or not uncovered:
        return False
    meets = lambda row, w: row[1] <= w[1] and row[2] >= w[0]
    return all(any(row[0] in able.get(step, ()) and meets(row, kw) and not meets(row, qw) for row in rows) for step in uncovered)


# (End of the copy.)

def coverage_identical(a, b):
    """E5b's assertion, as a value: the two snapshots' coverage tables and recording sources are identical."""
    return a[2] == b[2] and a[1] == b[1]


def classify(k, k2, kw, k2w, kstarts, k2starts, pid, uncovered, rows, able):
    """Rule 3.4's class of one patient's K to K2 difference, or None: `e3d.classify_change`, with a `non_monotone` row relabelled
    `coverage_lost` when E5b's conditions hold on K2's own `uncovered_steps`. No other class is ever relabelled."""
    cls = e3d.classify_change(k, k2, kw, k2w, kstarts, k2starts, pid)
    if cls == 'non_monotone' and is_coverage_lost(k, k2, kw, k2w, uncovered or [], rows, able):
        return 'coverage_lost'
    return cls


def more_decided_kind(k, k2):
    """The sub-count of a `more_decided` row (rule 3.4): `relaxed_costlier` (a relaxed result made costlier), `to_decided` (K2
    decides), `to_other_undecided` (K was undecided and K2 is `possible`, `unresolved` or `not_comparable` with another status, which
    E3d's rule text does not name but `classify_change` counts as more decided: the plan's 71), or `to_undecided_relaxed` (K2 is a
    relaxed result that decides nothing, from a non-relaxed undecided K; the plan's list counts these under "to relaxed")."""
    if k['status'] == k2['status'] == 'relaxed':
        return 'relaxed_costlier'
    if e0.decided(k2) is not None:
        return 'to_decided'
    return 'to_undecided_relaxed' if k2['status'] == 'relaxed' else 'to_other_undecided'


def labelled(view):
    """A result's status as the census tables show it: the status, a relaxed certainty, and an incomplete `none` marked."""
    status = e0.status_of(view)
    return f'{status} (incomplete)' if view['status'] == 'none' and not view.get('complete', True) else status


# The runner: e5's anchored path, keeping what `e3d.result_view` and `e5.match_arm` drop.

def answer_of(r):
    return {'view': e3d.result_view(r), 'binding': r.get('binding', {}), 'uncovered': r.get('uncovered_steps')}


def match_arm2(snapshot, cohort, cases, bound=None, extras=None):
    """`e5.match_arm`'s output (results, seconds, digest, candidates), and in `extras` {case: {'results': {pid: {'view', 'binding',
    'uncovered'}}, 'windows': {pid: (lo, hi) | None}}}: each result's own `uncovered_steps`, binding and narrowed window, which
    `e5.match_arm` and `e3d.result_view` drop and rule 3.4's `coverage_lost` needs. `e5.match_case` is read through its module."""
    births = store_parity.birth_micros(cohort)
    out = {}
    with es.open_store(snapshot) as store:
        ids = dict(store.query('SELECT patient_idx, patient_id FROM patients'))
        for case in cases:
            started = time.perf_counter()
            result, windows, found = e5.match_case(store, births, case)
            seconds = time.perf_counter() - started
            results = {}
            for r in result['results']:
                keep = {k: r[k] for k in e0.KEEP if k in r}
                if 'relaxed_match' in r:
                    keep['relaxed_match'] = {k: r['relaxed_match'][k] for k in ('relaxations', 'certainty')}
                results[r['patient_id']] = keep
            if bound is not None:
                bound[case['name']] = {r['patient_id']: r.get('binding', {}) for r in result['results'] if r['status'] == 'exact'}
            if extras is not None:
                extras[case['name']] = {'results': {r['patient_id']: answer_of(r) for r in result['results']},
                                        'windows': {pid: None if w is None else (w['start'], w['end']) for pid, w in windows.items()}}
            out[case['name']] = {'results': results, 'seconds': seconds, 'digest': hashlib.sha256(
                                     json.dumps(result['results'], sort_keys=True).encode()).hexdigest(),
                                 'with_candidate': sorted(ids[i] for i in found['patient_idx'] if windows.get(ids[i]))}
    return out


def run_cases2(snapshot, cohort, cases):
    """`e3d.run_cases`, each result also keeping its own `uncovered_steps`: {case: {'refused': code} or {'results': {pid: {'view',
    'binding', 'uncovered'}}, 'windows': {pid: (lo, hi) | None}}}."""
    births = store_parity.birth_micros(cohort)
    out = {}
    with es.open_store(snapshot) as store:
        for case in cases:
            try:
                result, windows, _found = e5.match_case(store, births, case)
            except es.StoreError as error:
                out[case['name']] = {'refused': getattr(error, 'code', None) or str(error).split(':')[0]}
                continue
            out[case['name']] = {'results': {r['patient_id']: answer_of(r) for r in result['results']},
                                 'windows': {pid: None if w is None else (w['start'], w['end']) for pid, w in windows.items()}}
    return out


# Mention level (rules 1b, 3.6).

def inside_k(k, k2):
    """Rule 1b's new check: each mention's K2 start against its K start. Returns (counts, violations)."""
    out, violations = Counter(), []
    for key, k2start in sorted(k2.items()):
        if not e3.inside(k2start, k[key]):
            out['K2_outside_K'] += 1
            violations.append({'patient_id': key[0], 'event_id': key[1], 'miss': 'K2 outside K'})
        elif tuple(k2start) == tuple(k[key]):
            out['K2_equal_K'] += 1
        else:
            out['K2_narrower_than_K'] += 1
    out['K2_outside_K'] += 0
    return dict(out), violations


def v2_timed(snapshot, k_starts, p_starts):
    """(timed by v2, narrowed by v2, by bound) from a snapshot's own rows: a mention event whose evidence carries `mention_time`
    (the normaliser's timing, written by `NormalisedBase`) and, for `narrowed`, whose start differs from K's (the same build
    without v2; cp1 S3: compared with P's, a mention the link alone narrowed would count). `differs_from_P` is reported."""
    timed, narrowed, from_p, by_bound = 0, 0, 0, Counter()
    with es.open_store(snapshot) as store:
        for pid, eid, lo, hi, evidence in store.query(
                "SELECT p.patient_id, e.event_id, e.start_lo, e.start_hi, ev.evidence FROM events e JOIN patients p USING (patient_idx) "
                "LEFT JOIN event_evidence ev USING (patient_idx, event_id) WHERE e.kind = 'mention'"):
            timing = (json.loads(evidence) if evidence else {}).get('mention_time')
            if not timing:
                continue
            timed += 1
            by_bound[timing.get('bound')] += 1
            narrowed += (lo, hi) != tuple(k_starts[(pid, eid)])
            from_p += (lo, hi) != tuple(p_starts[(pid, eid)])
    return {'timed': timed, 'narrowed': narrowed, 'differs_from_P': from_p, 'by_bound': dict(sorted(by_bound.items()))}


# Arms (rules 1 and 4).

def arms_seed(seed, node, tmp):
    cohort_path = Path(tmp) / f'cohort-{seed}.json'
    cohort = e0.generate(seed, cohort_path)
    asked = e3d.requests_of(cohort_path, node)
    stated_cases = [c for c in asked['cases'] if c['name'] in STATED]
    out = {'refusals': asked['refusals'], 'keys': e0.plan_keys(em1.plan_seed(seed)), 'arms': {}, 'snapshots': {},
           'oracle_refusals': {}, 'link_counts': {}, 'link_counts_K2': {},
           'anchor_modes': {c['name']: c['anchor_mode'] for c in asked['cases']}}
    snapshots, bound, extras = {}, {'K2': {}}, {'K': {}, 'K2': {}}
    snapshots['P'] = store_served.build(cohort, Path(tmp) / f'store-{seed}-P', None)
    snapshots['K'] = store_served.build(cohort, Path(tmp) / f'store-{seed}-K', LINK, out['link_counts'])
    snapshots['K2'] = store_served.build(cohort, Path(tmp) / f'store-{seed}-K2', LINK, out['link_counts_K2'], time=TIME)
    gold = em1.gl.gold_layer(cohort)
    snapshots['GTK2'] = store_served.build(em1.ml.with_layer(cohort, gold), Path(tmp) / f'store-{seed}-GTK2', LINK, time=TIME)
    snapshots['GT'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-GT', 'GT')
    snapshots['T'] = e0.build_arm(cohort, Path(tmp) / f'store-{seed}-T', 'T', out['oracle_refusals'])
    for arm in ARMS:
        out['snapshots'][arm] = Path(snapshots[arm]).name
        if arm in ('K', 'K2'):
            out['arms'][arm] = match_arm2(snapshots[arm], cohort, asked['cases'], bound.get(arm), extras[arm])
        else:
            out['arms'][arm] = e5.match_arm(snapshots[arm], cohort, asked['cases'])
    starts = {a: e3d.mention_starts(snapshots[a]) for a in ('P', 'K', 'K2', 'T', 'GT')}
    # Rule 1b: T against K2 and K2 inside P (E3d's `mention_levels`, its K being K2 here), and K2 inside K.
    out['containment'], out['containment_violations'] = e3d.mention_levels(starts['P'], starts['K2'], starts['T'], starts['GT'])
    out['inside_K'], inside_violations = inside_k(starts['K'], starts['K2'])
    out['containment_violations'] += inside_violations
    # Rule 1c: K2's events and starts equal GTK2's.
    out['K2_equals_GTK2'] = e3d.all_starts(snapshots['K2']) == e3d.all_starts(snapshots['GTK2'])
    out['v2'] = v2_timed(snapshots['K2'], starts['K'], starts['P'])
    arms_run = {'K': out['arms']['K2'], 'T': out['arms']['T']}
    out['misses'] = e3d.misses_of(cohort, gold, asked['cases'], arms_run, {'K': bound['K2']})   # world-classified, diagnostic only
    # Rule 4b: K2's coverage_lost among its candidates, by rule 3.4's function, with the identical-tables assertion per seed.
    facts = {a: coverage_facts(snapshots[a]) for a in ('K', 'K2')}
    out['coverage_tables_identical'] = coverage_identical(facts['K'], facts['K2'])
    all_starts = {a: e3d.all_starts(snapshots[a]) for a in ('K', 'K2')}
    out['coverage_lost'] = {}
    for case in stated_cases:
        name = case['name']
        able = able_sources(case['query'], facts['K'][1])
        k, k2 = extras['K'][name], extras['K2'][name]
        lost = []
        for pid in out['arms']['K2'][name]['with_candidate']:
            if pid not in k['results']:
                continue
            cls = classify(k['results'][pid], k2['results'][pid], k['windows'].get(pid), k2['windows'].get(pid), all_starts['K'],
                           all_starts['K2'], pid, k2['results'][pid]['uncovered'], facts['K'][0].get(pid, []), able)
            if cls == 'coverage_lost':
                lost.append(pid)
        out['coverage_lost'][name] = sorted(lost)
    out['cohort_sha256'] = hashlib.sha256(cohort_path.read_bytes()).hexdigest()
    return out


def build_arms_report(runs, declared, extension, used):
    names = STATED + CODED
    usefulness = {n: {a: e3d.tally(runs, n, a) for a in ARMS} for n in names}
    for n in STATED:
        usefulness[n]['K2']['coverage_lost'] = sum(len(r['coverage_lost'][n]) for r in runs.values())
    pooled = lambda arm, ns: sum(usefulness[n][arm]['exact'] for n in ns)  # noqa: E731
    # Rule 1a: K2 against T, over every stated result (a miss is world-classified, diagnostically).
    not_borne, claims, worlds, examples = 0, Counter(), Counter(), []
    for seed, run in runs.items():
        for n in STATED:
            for pid, r in run['arms']['K2'][n]['results'].items():
                kind = e0.claim_type(r)
                if kind:
                    claims[kind] += 1
                if em1.unconfirmed(r, run['arms']['T'][n]['results'][pid]):
                    not_borne += 1
                    world = run['misses'].get(n, {}).get(pid, 'unclassified')
                    worlds[world] += 1
                    if len(examples) < 8:
                        examples.append({'seed': str(seed), 'case': n, 'patient_id': pid, 'K2': r,
                                         'T': run['arms']['T'][n]['results'][pid], 'world': world})
    levels, inside = Counter(), Counter()
    for run in runs.values():
        levels.update(run['containment'])
        inside.update(run['inside_K'])
    violations = sum(len(r['containment_violations']) for r in runs.values())
    rule_1a = {'K2_results_not_borne_out_by_T': not_borne, 'claims_checked': dict(sorted(claims.items())),
               'against_the_world_diagnostic_only': dict(sorted(worlds.items())),
               'met': not_borne == 0 and sum(claims.values()) > 0}
    rule_1b = {'mentions_T_against_K2_and_K2_inside_P': dict(sorted(levels.items())),
               'names': 'E3d\'s mention_levels with its K read as K2: K_<relation> is T against K2, K_outside_P is K2 outside P, '
                        'narrowed_by_linking counts K2 narrower than P (a name kept from E3d)',
               'mentions_K2_against_K': {k: inside.get(k, 0) for k in ('K2_narrower_than_K', 'K2_equal_K', 'K2_outside_K')},
               'mention_level_violations': violations,
               'met': violations == 0 and levels.get('mentions', 0) > 0 and levels.get('K_disjoint', 0) == 0
               and levels.get('K_outside_P', 0) == 0 and inside.get('K2_outside_K', 0) == 0}
    rule_1c = {'cohorts_K2_equals_GTK2': {str(s): r['K2_equals_GTK2'] for s, r in runs.items()},
               'compares': 'event ids and starts of every event (all_starts), not evidence',
               'met': bool(runs) and all(r['K2_equals_GTK2'] for r in runs.values())}
    sound = {'a_K2_sound_against_T': rule_1a, 'b_mention_level': rule_1b, 'c_K2_is_GTK2': rule_1c}
    sound['met'] = all(v['met'] for v in (rule_1a, rule_1b, rule_1c))
    # Rule 4: usefulness.
    lift = pooled('K2', (SEQUENCE, TREE)) - pooled('K', (SEQUENCE, TREE))
    per_template = {n: {'K2_exact_at_least_K': usefulness[n]['K2']['exact'] >= usefulness[n]['K']['exact'],
                        'K2_complete_none_plus_coverage_lost_at_least_K_complete_none':
                        usefulness[n]['K2']['complete_none'] + usefulness[n]['K2']['coverage_lost'] >= usefulness[n]['K']['complete_none']}
                    for n in STATED}
    tables = {str(s): r['coverage_tables_identical'] for s, r in runs.items()}
    cohorts = {str(s): {'stated_candidates': sum(len(r['arms']['K2'][n]['with_candidate']) for n in STATED),
                        'v2_narrowed_mentions': r['v2']['narrowed']} for s, r in runs.items()}
    coded_same = {n: all(r['arms']['K2'][n]['digest'] == r['arms']['K'][n]['digest']
                         and r['arms']['K2'][n]['with_candidate'] == r['arms']['K'][n]['with_candidate'] for r in runs.values())
                  for n in CODED}
    refused_ok = all(r['refusals'] == e0.EXPECTED_REFUSALS for r in runs.values())
    unanchored = {str(s): [n for n in STATED if r['anchor_modes'].get(n) != 'index'] for s, r in runs.items()}
    unanchored = {s: v for s, v in unanchored.items() if v}
    useful = {'a_exact_lift_sequence_plus_tree_K2_minus_K': lift, 'a_bar': f'K2 exact >= K exact + {LIFT}',
              'b_per_template': per_template, 'b_coverage_tables_identical_per_seed': tables,
              'c_cohorts': cohorts, 'd_coded_only_identical': coded_same,
              'e_refusals_as_expected': refused_ok, 'f_stated_not_sent_with_index': unanchored,
              'met': lift >= LIFT and all(all(v.values()) for v in per_template.values()) and all(tables.values())
              and all(c['stated_candidates'] > 0 and c['v2_narrowed_mentions'] > 0 for c in cohorts.values())
              and all(coded_same.values()) and refused_ok and not unanchored}
    share = {n: (usefulness[n]['K2']['exact'] / usefulness[n]['T']['exact'] if usefulness[n]['T']['exact'] else None)
             for n in (SEQUENCE, TREE, BLANK)}
    blank = {'exact_K2_minus_K': usefulness[BLANK]['K2']['exact'] - usefulness[BLANK]['K']['exact'],
             'complete_none_K2_minus_K': usefulness[BLANK]['K2']['complete_none'] - usefulness[BLANK]['K']['complete_none']}
    v2 = Counter()
    for r in runs.values():
        v2.update({'timed': r['v2']['timed'], 'narrowed': r['v2']['narrowed']})
        v2.update({f'bound_{k}': n for k, n in r['v2']['by_bound'].items()})
    for run in runs.values():  # the per-patient results served the figures above; the report keeps the digests
        for arm in ARMS:
            for n in names:
                for key in ('results', 'with_candidate', 'seconds'):
                    run['arms'][arm][n].pop(key)
    report = {
        'profile': PROFILES['arms'], 'declared_seeds': list(declared), 'extension_seeds': list(extension), 'seeds_used': list(used),
        'ruled': {'rule_1_soundness_and_identity': sound, 'rule_4_usefulness_floor': useful},
        'reported': {'usefulness': usefulness, 'blank_gain': blank, 'share_of_T_exact_reached_by_K2': share,
                     'v2_mentions': dict(sorted(v2.items())),
                     'link_counts_K': dict(sorted(sum((Counter(r['link_counts']) for r in runs.values()), Counter()).items())),
                     'link_counts_K2': dict(sorted(sum((Counter(r['link_counts_K2']) for r in runs.values()), Counter()).items())),
                     'oracle_refusals': dict(sorted(sum((Counter(r['oracle_refusals']) for r in runs.values()), Counter()).items())),
                     'misses_examples': examples},
        'per_seed': {str(s): {k: r[k] for k in ('cohort_sha256', 'snapshots', 'link_counts', 'link_counts_K2', 'containment', 'inside_K',
                                                'K2_equals_GTK2', 'v2', 'coverage_tables_identical', 'arms', 'anchor_modes')}
                     | {'coverage_lost': {n: len(v) for n, v in r['coverage_lost'].items()}}
                     for s, r in runs.items()},
        'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(v['met'] for v in report['ruled'].values())
    report['result_sha256'] = result_digest(report)
    return report


def arms(args):
    declared, extension = seeds_for(args)
    output = output_for(args, 'arms')
    node = node_of(args)
    runs, used, extended = {}, [], []
    with tempfile.TemporaryDirectory(prefix='e0d-arms-') as tmp:
        def measure(seed):
            runs[seed] = arms_seed(seed, node, tmp)
            used.append(seed)
            exact = lambda a, n: sum(runs[seed]['arms'][a][n]['results'][p]['status'] == 'exact'  # noqa: E731
                                     for p in runs[seed]['arms'][a][n]['with_candidate'])
            print(f'seed {seed}: ' + ', '.join(f'{a} {exact(a, SEQUENCE)}/{exact(a, TREE)}/{exact(a, BLANK)}' for a in ARMS)
                  + ' exact (sequence/tree/blank)', file=sys.stderr, flush=True)
        for seed in declared:
            measure(seed)
        count = lambda n: sum(len(runs[s]['arms']['P'][n]['with_candidate']) for s in used)  # noqa: E731
        for seed in extension:
            if not any(count(n) < e0.MINIMUM for n in STATED):
                break
            measure(seed)
            extended.append(seed)
        report = build_arms_report(runs, declared, extended, used)
    write(output, report)
    r, u = report['ruled'], report['reported']
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in r.items()), file=sys.stderr)
    for n in STATED:
        print(f"{n.split(',')[0]}: candidates {u['usefulness'][n]['K']['candidates']}; exact " + ', '.join(
            f"{a} {u['usefulness'][n][a]['exact']}" for a in ARMS) + '; complete none ' + ', '.join(
            f"{a} {u['usefulness'][n][a]['complete_none']}" for a in ARMS) + f"; K2 coverage_lost {u['usefulness'][n]['K2']['coverage_lost']}",
            file=sys.stderr)
    print('soundness: ' + json.dumps(r['rule_1_soundness_and_identity']), file=sys.stderr)
    print('usefulness: ' + json.dumps({k: v for k, v in r['rule_4_usefulness_floor'].items() if k != 'c_cohorts'}), file=sys.stderr)
    return 0 if report['met'] else 1


# Census (rule 3).

def census(args):
    output = output_for(args, 'census')
    node = node_of(args)
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    catalogue = cohort['concepts']
    base, why = e3.merge_base()
    with tempfile.TemporaryDirectory(prefix='e0d-census-') as tmp:
        asked = e3d.requests_of(SERVED, node, 'census')
        if base is None:
            same_requests = {'compared': False, 'reason': why, 'met': False}
        else:
            before = e3d.base_requests(node, base, tmp)
            same_requests = {'compared': True, 'base': base, 'requests': len(asked['cases']),
                             'identical': json.dumps(before, sort_keys=True) == json.dumps(asked, sort_keys=True)}
            same_requests['met'] = same_requests['identical'] and len(asked['cases']) > 0
        stores = {'K': store_served.build(cohort, Path(tmp) / 'K', LINK),
                  'K2': store_served.build(cohort, Path(tmp) / 'K2', LINK, time=TIME),
                  'T': e0.build_arm(cohort, Path(tmp) / 'T', 'T')}
        answered = {arm: run_cases2(snap, cohort, asked['cases']) for arm, snap in stores.items()}
        starts = {arm: e3d.all_starts(stores[arm]) for arm in ('K', 'K2')}
        mentions = {arm: e3d.mention_starts(stores[arm]) for arm in ('K', 'K2', 'T')}
        facts = {arm: coverage_facts(stores[arm]) for arm in ('K', 'K2')}
    ruled, reported = census_rules(asked, answered, starts, mentions, facts, same_requests, catalogue)
    reported['snapshots'] = {a: Path(s).name for a, s in stores.items()}
    generated = e0.generate(e0.COMMITTED, Path(tempfile.gettempdir()) / f'e0d-census-cohort-{os.getpid()}.json')
    report = {'profile': PROFILES['census'], 'cohort': 'the served cohort (demos/mockups/data/synthetic-paediatric-rare.json)',
              'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(), 'generator_reproduces_the_served_cohort': generated == cohort,
              'definitions': asked['definitions'], 'requests_answered': len(asked['cases']),
              'refusal_codes': dict(sorted(Counter(asked['refusals'].values()).items())), 'ruled': ruled, 'reported': reported,
              'artifacts': artifacts(), 'contains_patient_level_data': False}
    report['met'] = all(v['met'] for v in ruled.values())
    report['result_sha256'] = result_digest(report)
    write(output, report)
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in ruled.items()), file=sys.stderr)
    print('stated: ' + json.dumps(ruled['rule_3_4_stated_classified']), file=sys.stderr)
    print('T: ' + json.dumps(ruled['rule_3_5_changes_borne_out_by_T']), file=sys.stderr)
    return 0 if report['met'] else 1


def census_rules(asked, answered, starts, mentions, facts, same_requests, catalogue):
    """Rules 3.1-3.7 and the reported figures from the census's inputs: the requests (`asked`: cases, refusals, definitions), each arm's
    answers (`run_cases2`: K, K2, T), the K and K2 starts of every event, the K, K2 and T mention starts, the K and K2 coverage facts,
    and rule 3.1's comparison. Returns (ruled, reported)."""
    tables_identical = coverage_identical(facts['K'], facts['K2'])
    cases = {c['name']: c for c in asked['cases']}
    uncertain = {n: c for n, c in asked['refusals'].items() if n.endswith('| uncertain findings')}
    coded = Counter()
    stated = {'classes': Counter(), 'by_group': {}, 'by_template': {}, 'by_step_kind': {}, 'compared_results': 0, 'changed_results': 0,
              'requests_that_change': 0, 'more_decided_sub': Counter(), 'more_decided_transitions': Counter(),
              'to_other_undecided': Counter(), 'to_undecided_relaxed': Counter(), 'window_only_strictly_narrower': 0, 'window_only_same_window_view_differs': 0,
              'binding_only_witness_changed': 0, 'binding_only_view_differs': 0, 'coverage_lost_by_request': Counter(),
              'checked_against_T': 0, 'not_borne_out_by_T': 0, 'coverage_lost_T_equal': 0, 'coverage_lost_T_differs': 0,
              'coverage_lost_from_another_class': 0, 'vacuous_T': Counter(),
              'not_borne_out_examples': [], 'non_monotone_examples': [], 'newly_not_comparable': [],
              'newly_excluded_patients': []}
    same_code_refusals, refusals_differ, patient_set_mismatches = Counter(), Counter(), []
    page_tables = {}
    for name, case in cases.items():
        k, k2, t = answered['K'][name], answered['K2'][name], answered['T'][name]
        setting = case['setting']
        if 'refused' in k or 'refused' in k2:
            code = (k.get('refused'), k2.get('refused'))
            if code[0] == code[1]:
                same_code_refusals[f'{setting}: {code[0]}'] += 1
                if setting == 'stated findings':
                    stated['classes']['store_refusal_same_code'] += 1
            else:
                refusals_differ[f'{setting}: {code[0]} / {code[1]}'] += 1
                if setting == 'stated findings':
                    stated['classes']['non_monotone'] += 1
            continue
        if set(k['results']) != set(k2['results']) or set(k['windows']) != set(k2['windows']):   # rule 3.7
            patient_set_mismatches.append(name)
            continue
        if group_of(name) == 'template' and setting == 'stated findings':
            page_tables[name.split(' | ')[0]] = {arm: dict(sorted(Counter(labelled(r['view']) for r in ans['results'].values()).items()))
                                                 for arm, ans in (('K', k), ('K2', k2), ('T', t))}
        able = able_sources(case['query'], facts['K'][1])
        changed_here = 0
        for pid, kr in k['results'].items():
            q = k2['results'][pid]
            kw, k2w = k['windows'].get(pid), k2['windows'].get(pid)
            cls = classify(kr, q, kw, k2w, starts['K'], starts['K2'], pid, q['uncovered'], facts['K'][0].get(pid, []), able)
            if setting == 'coded only':
                coded['compared'] += 1
                coded['differs'] += cls is not None
                continue
            stated['compared_results'] += 1
            if cls is None:
                continue
            changed_here += 1
            stated['changed_results'] += 1
            stated['classes'][cls] += 1
            for table, key in ((stated['by_group'], group_of(name)),
                               (stated['by_template'], name.split(' | ')[0] if group_of(name) != 'sweep' else 'sweep')):
                table.setdefault(key, Counter())[cls] += 1
            for kind in e3d.step_kinds(case, catalogue):
                stated['by_step_kind'].setdefault(kind, Counter())[cls] += 1
            kv, qv, tv = kr['view'], q['view'], t['results'][pid]['view']
            if cls == 'more_decided':
                sub = more_decided_kind(kv, qv)
                stated['more_decided_sub'][sub] += 1
                stated['more_decided_transitions'][f"{labelled(kv)} -> {labelled(qv)}"] += 1
                if sub in ('to_other_undecided', 'to_undecided_relaxed'):
                    stated[sub][f"{kv['status']}/{kv.get('reason')} -> {qv['status']}/{qv.get('reason')}; "
                                f"T {tv['status']}/{tv.get('reason')}"] += 1
            elif cls == 'window_only':
                if kw != k2w:
                    stated['window_only_strictly_narrower'] += 1
                if kw == k2w and kv != qv:
                    stated['window_only_same_window_view_differs'] += 1
            elif cls == 'binding_only':
                stated['binding_only_witness_changed'] += set(kr['binding'].values()) != set(q['binding'].values())
                stated['binding_only_view_differs'] += kv != qv
            elif cls == 'newly_excluded':
                stated['newly_excluded_patients'].append(f'{name}: {pid}')
            if qv['status'] == 'not_comparable' and kv['status'] != 'not_comparable':
                stated['newly_not_comparable'].append(f'{name}: {pid}')
            if cls == 'coverage_lost':   # rule 3.5: `transition_ok` is vacuous on not_comparable, so T's status and reason must equal
                stated['coverage_lost_by_request'][name] += 1
                # cp1 S4: computed, not asserted: the row's own `classify_change` class must have been non_monotone.
                stated['coverage_lost_from_another_class'] += (
                    e3d.classify_change(kr, q, kw, k2w, starts['K'], starts['K2'], pid) != 'non_monotone')
                same = (tv['status'], tv.get('reason')) == (qv['status'], qv.get('reason'))
                stated['coverage_lost_T_equal' if same else 'coverage_lost_T_differs'] += 1
                continue
            stated['checked_against_T'] += 1
            if qv['status'] in e0.NO_CLAIM:   # cp1 S5: K2 claims nothing here, so `transition_ok` passes whatever T says (reported)
                same = (tv['status'], tv.get('reason')) == (qv['status'], qv.get('reason'))
                stated['vacuous_T'][f"K2 {qv['status']}/{qv.get('reason')}; T {'equal' if same else 'differs'}"] += 1
            if not e0.transition_ok(qv, tv):
                stated['not_borne_out_by_T'] += 1
                if len(stated['not_borne_out_examples']) < 5:
                    stated['not_borne_out_examples'].append({'case': name, 'patient_id': pid, 'K2': qv, 'T': tv})
            if cls == 'non_monotone' and len(stated['non_monotone_examples']) < 10:
                stated['non_monotone_examples'].append({'case': name, 'patient_id': pid, 'K': kv, 'K2': qv, 'window_K': kw,
                                                        'window_K2': k2w, 'binding_K': kr['binding'], 'binding_K2': q['binding'],
                                                        'uncovered_K2': q['uncovered']})
        stated['requests_that_change'] += bool(changed_here)
    for table in (stated['by_group'], stated['by_template'], stated['by_step_kind']):
        for key in list(table):
            table[key] = {c: table[key].get(c, 0) for c in CLASSES}
    classes = {c: stated['classes'].get(c, 0) for c in CLASSES}
    # Rule 3.6: on the page cohort, every mention's K2 start inside K's and meeting T's.
    k2_outside_k = sum(not e3.inside(mentions['K2'][x], mentions['K'][x]) for x in mentions['K2'])
    t_disjoint = sum(e3.relation(mentions['T'][x], mentions['K2'][x]) == 'disjoint' for x in mentions['T'])
    n_defs = asked['definitions']
    lost = classes['coverage_lost']
    ruled = {
        'rule_3_1_requests_identical': same_requests,
        'rule_3_2_coded_only_identical': {'definitions': n_defs, 'compared_results': coded['compared'], 'differ': coded['differs'],
                                          'refusals_differ': sum(v for k, v in refusals_differ.items() if k.startswith('coded only')),
                                          'met': coded['compared'] > 0 and coded['differs'] == 0
                                          and not any(k.startswith('coded only') for k in refusals_differ)},
        'rule_3_3_uncertain_refused': {'refused': len(uncertain), 'codes': sorted(set(uncertain.values())), 'definitions': n_defs,
                                       'no_uncertain_request_sent': not any(c['setting'] == 'uncertain findings' for c in asked['cases']),
                                       'met': len(uncertain) == n_defs and set(uncertain.values()) == {'FREE_TEXT_HEDGED_UNSUPPORTED'}
                                       and not any(c['setting'] == 'uncertain findings' for c in asked['cases'])},
        'rule_3_4_stated_classified': {'classes': classes, 'non_monotone': classes['non_monotone'],
                                       'changed_results': stated['changed_results'], 'compared_results': stated['compared_results'],
                                       'more_decided_sub_counts': {k: stated['more_decided_sub'].get(k, 0) for k in (
                                           'to_decided', 'to_other_undecided', 'to_undecided_relaxed', 'relaxed_costlier')},
                                       'to_other_undecided_breakdown': dict(stated['to_other_undecided'].most_common()),
                                       'to_undecided_relaxed_breakdown': dict(stated['to_undecided_relaxed'].most_common()),
                                       'window_only_strictly_narrower': stated['window_only_strictly_narrower'],
                                       'window_only_same_window_view_differs': stated['window_only_same_window_view_differs'],
                                       'binding_only_witness_changed': stated['binding_only_witness_changed'],
                                       'binding_only_view_differs': stated['binding_only_view_differs'],
                                       'coverage_lost_rows_whose_classify_change_was_not_non_monotone':
                                           stated['coverage_lost_from_another_class'],
                                       'coverage_lost_relabels_only_non_monotone': stated['coverage_lost_from_another_class'] == 0,
                                       'coverage_tables_identical': tables_identical,
                                       'met': classes['non_monotone'] == 0 and stated['compared_results'] > 0
                                       and stated['changed_results'] > 0 and tables_identical
                                       and stated['coverage_lost_from_another_class'] == 0},
        'rule_3_5_changes_borne_out_by_T': {'checked': stated['checked_against_T'], 'not_borne_out': stated['not_borne_out_by_T'],
                                            'coverage_lost': lost, 'coverage_lost_T_status_and_reason_equal': stated['coverage_lost_T_equal'],
                                            'coverage_lost_T_differs': stated['coverage_lost_T_differs'],
                                            'met': stated['checked_against_T'] > 0 and stated['not_borne_out_by_T'] == 0
                                            and stated['coverage_lost_T_differs'] == 0 and stated['coverage_lost_T_equal'] == lost},
        'rule_3_6_mention_level': {'mentions': len(mentions['K2']), 'K2_outside_K': k2_outside_k, 'T_disjoint_K2': t_disjoint,
                                   'met': len(mentions['K2']) > 0 and k2_outside_k == 0 and t_disjoint == 0},
        'rule_3_7_equal_patient_sets': {'requests_compared': len(cases) - sum(same_code_refusals.values()) - sum(refusals_differ.values()),
                                        'requests_with_other_patients': sorted(patient_set_mismatches)[:20],
                                        'mismatches': len(patient_set_mismatches), 'met': not patient_set_mismatches}}
    reported = {
        'same_code_refusals_skipped': dict(sorted(same_code_refusals.items())), 'refusals_that_differ': dict(sorted(refusals_differ.items())),
        'by_group': stated['by_group'], 'by_template': stated['by_template'], 'by_step_kind': stated['by_step_kind'],
        'requests_that_change': stated['requests_that_change'],
        'more_decided_transitions': dict(stated['more_decided_transitions'].most_common()),
        'coverage_lost_by_request': dict(sorted(stated['coverage_lost_by_request'].items())),
        'page_templates_stated_findings': page_tables,
        'newly_not_comparable': {'count': len(stated['newly_not_comparable']), 'first_50': sorted(stated['newly_not_comparable'])[:50]},
        'newly_excluded': sorted(stated['newly_excluded_patients'])[:50],
        'not_borne_out_examples': stated['not_borne_out_examples'], 'non_monotone_examples': stated['non_monotone_examples'],
        'rule_3_5_rows_where_transition_ok_is_vacuous': {
            'rows': sum(stated['vacuous_T'].values()), 'by_K2_status_and_T': dict(stated['vacuous_T'].most_common()),
            'note': 'changed rows (coverage_lost aside) whose K2 is unresolved or not_comparable: K2 claims nothing, so the T check '
                    'cannot fail on them; T\'s status and reason compared, reported with no bar (cp1 S5)'},
        'coverage_lost_cause': 'the default store\'s COVERAGE_RULE (a source covers a step if any period merely meets the window), E5b\'s '
                               'open finding; reported per request with no bar'}
    return ruled, reported


group_of = e3d.group_of


# Fidelity (rule 5), its own command and report.

STARTS_SQL = 'SELECT p.patient_id, e.event_id, e.start_lo, e.start_hi FROM events e JOIN patients p USING (patient_idx)'


# W4, option (b′) of F3 (plan 3.2): E3d's builder artifacts, `execution_store.builder_artifacts()` as E3d's snapshots were built.
# These are the merge base 835e975's (W3): `patterns/execution_store.py` last changed in bd337c9 (2026-11-18) and the manifest
# schema in dcbcceb (2026-11-10), and E3d was measured on 2026-12-03, so no builder edit lies between E3d and W4, which is the first
# builder edit since. A builder edit renames every snapshot with the same tables (`snapshot_identity` digests the builder's
# artifacts), so F3 compares E3d's recorded K with the fresh K's identity recomputed with these in place of its own.
E3D_BUILDER = {'patterns/execution_store.py': 'f0d4f571a84c813f2bcbec93252c2120d791bcf8da5fecae1f076a078cb1abff',
               'schemas/execution-store-manifest.schema.json': '70c85f458538863fb1ffe4601ee866c28b362a393e8d01b0351ff2f9a0299f12'}


def with_builder(snapshot, builder):
    """The snapshot's identity (`snapshot_identity`) recomputed from its manifest with `builder` as its builder's artifacts."""
    m = json.loads((Path(snapshot) / 'manifest.json').read_text(encoding='utf-8'))
    return es.snapshot_identity({**m, 'builder': {**m['builder'], 'artifacts': builder}})


def f3_of(k, gk, p, parity_id, recorded, builder=None):
    """F3, the off switches: the fresh K (`store_served.build` with `STORE_LINK`, no time rule) and E3d's GK build with its label,
    each recomputed with E3d's builder artifacts (`builder`, `E3D_BUILDER` when None), equal E3d's recorded K; and the build with
    no link equals `store_parity`'s (both fresh, on one side). `k`, `gk` and `p` are snapshot paths."""
    builder = E3D_BUILDER if builder is None else builder
    f3 = {'store_served_linked_v1': Path(k).name, 'e3d_recorded_K': recorded, 'e3d_gk_build_with_its_label': Path(gk).name,
          'store_served_none': Path(p).name, 'store_parity_build': parity_id, 'e3d_builder_artifacts': builder,
          'store_served_linked_v1_with_e3d_builder': with_builder(k, builder)}
    f3['met'] = (recorded is not None and f3['store_served_linked_v1_with_e3d_builder'] == recorded == with_builder(gk, builder)
                 and Path(p).name == parity_id)
    return f3


def e3d_recorded_k():
    """E3d's recorded K snapshot id (its fidelity report, F1), or None."""
    path = ROOT / 'verification/e3d-fidelity-report.json'
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding='utf-8'))['ruled']['F1_served_snapshot_is_the_linked_build']['store_served_linked_v1']


def served(tmp, tag, time_rule):
    """A started `TrajectoryStore` with `STORE_TIME` set to `time_rule` (and `STORE_LINK` as shipped), built and waited for."""
    import store_trajectory
    with mock.patch.object(store_trajectory, 'STORE_TIME', time_rule):
        service = store_trajectory.TrajectoryStore(SERVED, Path(tmp) / tag).start()
        service._wait()
    return service


def fidelity(args):
    import store_trajectory
    output = output_for(args, 'fidelity')
    node = node_of(args)
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    with tempfile.TemporaryDirectory(prefix='e0d-fidelity-') as tmp:
        tmp = Path(tmp)
        asked = e3d.requests_of(SERVED, node, 'templates')
        every = asked['cases'] + [c for c in e3d.requests_of(SERVED, node, 'census')['cases'] if c['setting'] != 'uncertain findings']
        k2 = store_served.build(cohort, tmp / 'k2', LINK, time=TIME)
        k = store_served.build(cohort, tmp / 'k', LINK)
        p = store_served.build(cohort, tmp / 'p', None)
        gtk2 = store_served.build(em1.ml.with_layer(cohort, em1.gl.gold_layer(cohort)), tmp / 'gtk2', LINK, time=TIME)
        gk, provenance, _ = e3.linked_patients(cohort, None, e3.D30)     # E3d's GK build with its label (E3d's F1)
        provenance = {**provenance, 'labels': {**provenance['labels'], store_served.LABEL: LINK}}
        gk_path = e3.build_from(cohort, tmp / 'gk', gk, provenance)
        parity_id = Path(store_parity.build(cohort, tmp / 'parity')).name
        # F1: the started store as shipped.
        service = served(tmp, 'served', store_trajectory.STORE_TIME)
        try:
            status = service.status()
            with service._lock:
                served_starts = {(pid, eid): (lo, hi) for pid, eid, lo, hi in service._store.query(STARTS_SQL)}
        finally:
            service.close()
        f1 = {'served_snapshot_id': status.get('snapshot_id'), 'store_served_linked_v1_normalised_v2': Path(k2).name,
              'status_mention_link': status.get('mention_link'), 'status_mention_time': status.get('mention_time'),
              'STORE_LINK': store_trajectory.STORE_LINK, 'STORE_TIME': store_trajectory.STORE_TIME,
              'served_events_equal_GTK2': served_starts == e3d.all_starts(gtk2), 'events': len(served_starts)}
        f1['met'] = (f1['served_snapshot_id'] == Path(k2).name and status.get('mention_link') == LINK and status.get('mention_time') == TIME
                     and store_trajectory.STORE_LINK == LINK and store_trajectory.STORE_TIME == TIME and f1['served_events_equal_GTK2']
                     and len(served_starts) > 0)
        # F2: every page request, the tool's match on K2 against the server's.
        comparison = e3d.compare_to_server(cohort, k2, every, tmp)
        f2 = {'requests': len(every), 'answered': sum('refused' not in v for v in comparison['cases'].values()),
              'refused_with_the_same_code': sum('refused' in v for v in comparison['cases'].values()),
              'anchored_requests_with_windows_compared': sum(v.get('anchored', False) for v in comparison['cases'].values()),
              'patients_compared': sum(v['patients'] for v in comparison['cases'].values()),
              'results_differ': sum(v['results_differ'] for v in comparison['cases'].values()),
              'windows_differ': sum(v['windows_differ'] for v in comparison['cases'].values()),
              'identical': comparison['identical'], 'met': comparison['identical']}
        # F3: the off switches, by the identity with E3d's builder artifacts (W4, option (b′)).
        f3 = f3_of(k, gk_path, p, parity_id, e3d_recorded_k())
        # F4: shown able to fail.
        off = served(tmp, 'served-off', None)
        try:
            off_id = off._store.snapshot_id          # from the store itself: `status()` compares with the unpatched constant
            off_differs = 0
            births = store_parity.birth_micros(cohort)
            with es.open_store(k2) as store:
                for case in asked['cases']:
                    result, _windows, _found = e5.match_case(store, births, case)
                    theirs = {r['patient_id']: r for r in off.match(e5.server_spec(case))['results']}
                    off_differs += sum(json.dumps(off._patient(r), sort_keys=True) != json.dumps(theirs[r['patient_id']], sort_keys=True)
                                       for r in result['results'])
        finally:
            off.close()
        real = e5.match_case

        def shifted(store, births, case):
            result, windows, found = real(store, births, case)
            return result, {pid: None if w is None else {'start': w['start'] + e3d.MINUTE, 'end': w['end']}
                            for pid, w in windows.items()}, found
        with mock.patch.object(e5, 'match_case', shifted):
            moved = e3d.compare_to_server(cohort, k2, [c for c in asked['cases'] if c['name'] == SEQUENCE], tmp)
        real_build = store_served.build
        with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, link_counts=None, time=None: real_build(cohort, root, link)):
            stale = store_trajectory.TrajectoryStore(SERVED, tmp / 'served-mismatch').start()
            mismatch = stale.status()
            stale.close()
        f4 = {'STORE_TIME_none_fails_F1': off_id != Path(k2).name, 'STORE_TIME_none_fails_F2': off_differs > 0,
              'a_window_shifted_by_a_minute_fails_F2': not moved['identical'] and sum(v['windows_differ'] for v in moved['cases'].values()) > 0,
              'a_manifest_without_the_time_gives_STORE_TIME_MISMATCH': mismatch.get('error') == 'STORE_TIME_MISMATCH'}
        f4['met'] = all(f4.values())
        f4['patients_differing_when_off'] = off_differs
    out = {'F1_served_snapshot_is_K2': f1, 'F2_page_requests_match_the_server': f2, 'F3_the_off_switches': f3,
           'F4_shown_able_to_fail': f4}
    report = {'profile': PROFILES['fidelity'], 'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(),
              'k2_snapshot_id': Path(k2).name, 'ruled': out, 'met': all(v['met'] for v in out.values()), 'artifacts': artifacts(),
              'contains_patient_level_data': False}
    report['result_sha256'] = result_digest(report)
    write(output, report)
    print('ruled: ' + ', '.join(f"{k} {'met' if v['met'] else 'MISSED'}" for k, v in out.items()), file=sys.stderr)
    print(json.dumps({'k2': Path(k2).name, 'F2': f2, 'F4': f4}), file=sys.stderr)
    return 0 if report['met'] else 1


# Worlds and defects (rule 2): D52d's harness, E3d's linked post-pass, then v2's shapes.

V2_SHAPED = {}       # patient id -> Counter of the shapes v2_tiny gave its mentions (the last draw of that id, the one kept)
V2_SHAPED_IDS = {}   # patient id -> the event ids v2_tiny shaped (the same last draw)
V2_DECIDED = Counter()


def v2_tiny(patient, before, rng, share=V2_SHARE):
    """The harness patient with v2's three shapes on a seeded share of the mentions `link_tiny` left alone (their range equal to the
    drawn one in `before`), each nested in the mention's range [lo, hi] (hi is its letter) and strictly narrower: a **pin** [x, x]
    (any day of the range, possibly well before the letter), an **upper bound** [lo, x] with x < hi, or a **lower bound** [x, hi]
    with x > lo. A mention whose range is one day has no narrower shape. Returns (patient, Counter of shapes; `ends_before_letter`
    counts the shaped mentions whose range ends before the letter)."""
    drawn = {e['event_id']: e['start'] for e in before['events']}
    events, shapes = [], Counter()
    for e in patient['events']:
        if e['kind'] == 'mention' and e['start'] == drawn[e['event_id']] and e['start'][1] > e['start'][0] and rng.random() < share:
            lo, hi = e['start']
            shape = rng.choice(('pin', 'upper', 'lower'))
            if shape == 'pin':
                x = rng.randint(lo, hi)
                start = [x, x]
            elif shape == 'upper':
                start = [lo, rng.randint(lo, hi - 1)]
            else:
                start = [rng.randint(lo + 1, hi), hi]
            shapes[shape] += 1
            shapes['ends_before_letter'] += start[1] < hi
            e = {**e, 'start': start}
        events.append(e)
    return {**patient, 'events': events}, shapes


def v2_harness():
    """D52d's harness with each tiny patient linked (`e3d.link_tiny`) and then given v2's shapes (`v2_tiny`, from a generator seeded
    by one draw of the harness's own), and `check` counting the decided checks that can exercise a shape (cp1 R2): a shaped
    mention is **among the events of the patient the checker checks** (a coded-only request's checked patient,
    `d52.engine_patient(p, coded=True)`, has no mention, and its store excludes mentions too, so it never counts). Reported beside
    it: the checks whose shaped mention also carries a query step's concept, and the earlier count (any decided check of a patient
    with a shaped mention, visible or not), named for what it is."""
    real_patient, real_check = d52.tiny_patient, d52.check

    def tiny_patient(rng, pid, stress=False):
        p, statics = real_patient(rng, pid, stress)
        local = random.Random(rng.getrandbits(64))
        linked = e3d.link_tiny(p)
        shaped, shapes = v2_tiny(linked, p, local)
        V2_SHAPED[pid] = shapes
        V2_SHAPED_IDS[pid] = {e['event_id'] for e, f in zip(shaped['events'], linked['events']) if e['start'] != f['start']}
        return shaped, statics

    def check(result, query, patient, spec, statics, Anchored, horizon, mentions=frozenset(), whole=False):
        if not whole and result['status'] in ('exact', 'possible', 'relaxed', 'none'):
            shaped_ids = V2_SHAPED_IDS.get(patient['patient_id'], set())
            if shaped_ids:
                V2_DECIDED['checks_of_a_shaped_patient_visible_or_not'] += 1
            visible = [e for e in patient['events'] if e['id'] in shaped_ids]
            if visible:
                V2_DECIDED['checks'] += 1
                concepts = {s.get('concept') for s in query.get('steps', [])}
                if any(concepts & set(e['concepts']) for e in visible):
                    V2_DECIDED['checks_shaped_concept_is_a_step'] += 1
        return real_check(result, query, patient, spec, statics, Anchored, horizon, mentions, whole)

    return mock.patch.multiple(d52, tiny_patient=tiny_patient, check=check)


def v2_shape_counts():
    total = Counter()
    for shapes in V2_SHAPED.values():
        total.update(shapes)
    patients = sum(1 for s in V2_SHAPED.values() if sum(s[x] for x in ('pin', 'upper', 'lower')))
    return {k: total.get(k, 0) for k in ('pin', 'upper', 'lower', 'ends_before_letter')}, patients


def worlds(args):
    label = label_for(args, WORLDS_SEED)
    output = output_for(args, 'worlds')
    cases = args.cases or WORLDS_CASES
    V2_SHAPED.clear()
    V2_SHAPED_IDS.clear()
    V2_DECIDED.clear()
    e3d.LINKED_PATIENTS.clear()
    with v2_harness():
        report = d52.worlds(cases, label)
    forms = 3                                                   # H1, H3 and H3s each check a case
    decided = V2_DECIDED['checks'] // forms
    shapes, patients = v2_shape_counts()
    report.update(profile=PROFILES['worlds'], v2_shaped_patients=patients, v2_shapes=shapes, v2_decided_cases=decided, v2_share=V2_SHARE,
                  v2_decided_cases_shaped_concept_is_a_query_step=V2_DECIDED['checks_shaped_concept_is_a_step'] // forms,
                  v2_decided_cases_of_a_shaped_patient_visible_or_not=V2_DECIDED['checks_of_a_shaped_patient_visible_or_not'] // forms,
                  rule=('E3d rule 2 with the shape replaced: D52d\'s harness, linked (E3d\'s post-pass) and then v2-shaped (pins, upper and '
                        'lower bounds nested in the mention\'s range, on every mention left unlinked and wider than a day): 0 failing cases, '
                        'H1 = H3 and H3 = H3s wherever both are decided, and '
                        f'at least {DECIDED_FLOOR:,} decided cases in which a v2-shaped mention is among the events of the patient as '
                        'checked (so no coded-only case counts)'),
                  met=report['failing_cases'] == 0 and report['h1_h3_mismatches'] == 0 and report['h3_h3s_mismatches'] == 0
                  and decided >= DECIDED_FLOOR, artifacts=artifacts(), contains_patient_level_data=False)
    report['timings_seconds'] = {'worlds': report.pop('seconds')}
    report['result_sha256'] = result_digest(report)
    write(output, report)
    print(f"worlds: {report['cases']} cases, {report['failing_cases']} failing, {report['h1_h3_mismatches']} H1/H3 and "
          f"{report['h3_h3s_mismatches']} H3/H3s mismatches, v2 decided cases {decided} (concept a step "
          f"{report['v2_decided_cases_shaped_concept_is_a_query_step']}; any decided check of a shaped patient "
          f"{report['v2_decided_cases_of_a_shaped_patient_visible_or_not']}), shapes {shapes}; met {report['met']}",
          file=sys.stderr)
    return 0 if report['met'] else 1


def defects(args):
    import index_anchor_reference as ref
    label = label_for(args, DEFECTS_SEED)
    output = output_for(args, 'defects')
    cases = args.cases or DEFECT_CASES
    V2_SHAPED.clear()
    V2_SHAPED_IDS.clear()
    e3d.LINKED_PATIENTS.clear()
    runs = {}
    with v2_harness():
        for defect in ref.DEFECTS + d52.HULL_DEFECTS + d52.SIMPLIFY_DEFECTS:
            res = d52.worlds(cases, f'{label}/{defect}', defect=defect, quiet=True)
            runs[defect] = {'cases': res['cases'], 'failing_cases': res['failing_cases'], 'h1_h3_mismatches': res['h1_h3_mismatches'],
                            'example': res['examples'][:1]}
            print(f'{defect}: {res["failing_cases"]} failing of {res["cases"]}', file=sys.stderr, flush=True)
    report = {'profile': PROFILES['defects'], 'seed': label, 'cases_per_defect': cases, 'defects': runs,
              'rule': 'each of D52d\'s planted defects still fails at least one case on the v2-shaped harness',
              'met': bool(runs) and all(v['failing_cases'] > 0 for v in runs.values()), 'artifacts': artifacts(),
              'contains_patient_level_data': False}
    report['result_sha256'] = result_digest(report)
    write(output, report)
    return 0 if report['met'] else 1


# Latency (rules 6 and 7).

# Rule 6's child: a fresh `python -I` process that starts the served `TrajectoryStore` (imports, build, `_describe_all`, prefill)
# with `STORE_TIME` set as asked, and prints its time to ready (from its first line), its own figures and its peak RSS.
STARTUP_CHILD = '''import json, resource, sys, time
t0 = time.perf_counter()
root, rule, scratch = sys.argv[1], sys.argv[2], sys.argv[3]
sys.path[:0] = [root, root + '/demos/mockups']
from unittest import mock
import store_trajectory
with mock.patch.object(store_trajectory, 'STORE_TIME', None if rule == 'none' else rule):
    service = store_trajectory.TrajectoryStore(store_trajectory.COHORT, scratch).start()
    store = service._wait()
ready = time.perf_counter() - t0
peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / (1024 * 1024 if sys.platform == 'darwin' else 1024)
out = {'ready_s': ready, 'built_s': service.built_s, 'prefill_s': service.prefill_s, 'prefill_error': service.prefill_error,
       'snapshot_id': store.snapshot_id, 'peak_rss_mib': peak}
service.close()
print(json.dumps(out))
'''


def startup_child(time_rule, tmp):
    """One fresh process starting the served store with `STORE_TIME = time_rule`: its figures and the parent's wall time."""
    scratch = Path(tempfile.mkdtemp(prefix='e0d-start-', dir=tmp))
    started = time.perf_counter()
    done = subprocess.run([sys.executable, '-I', '-c', STARTUP_CHILD, str(ROOT), time_rule or 'none', str(scratch)], check=True,
                          capture_output=True, text=True)
    out = json.loads(done.stdout.strip().splitlines()[-1])
    out['wall_s'] = time.perf_counter() - started
    return out


def timed_build(cohort, root, time_rule, narrow_timer=None):
    """(build seconds, prefill seconds, the prefilled ranges, the snapshot's name) of one K or K2 build (`STORE_LINK` as served)
    and the store's own prefill (caches cleared): E3d's warm in-process method, the normaliser's time collected by `narrow_timer`."""
    import index_hull
    import index_simplify
    started = time.perf_counter()
    module = sys.modules.get('patterns.synthetic_mentions2')
    ctx = (mock.patch.object(module.NormalisedBase, 'narrow', narrow_timer) if narrow_timer and module
           else mock.patch.object(store_served, 'LABEL', store_served.LABEL))
    with ctx:
        snapshot = store_served.build(cohort, root, LINK, time=time_rule)
    built = time.perf_counter() - started
    with es.open_store(snapshot) as store:
        index_hull.clear_cache()
        index_simplify.clear_cache()
        started = time.perf_counter()
        index_hull.prefill(store, threads=1)
        index_simplify.prefill(store, sorted({k[0] for k in index_hull.PREFILL}))
        filled = time.perf_counter() - started
        ranges = {repr(key): value for key, value in index_hull._CACHE['ranges'].items()}
    return built, filled, ranges, Path(snapshot).name


def median(values):
    return statistics.median(values)


def expected_ids(cohort, tmp):
    """{'A': K's snapshot id, 'B': K2's}, built in this process (rule 6a checks that each side's children built its store)."""
    return {'A': Path(store_served.build(cohort, tmp / 'id-a', LINK)).name,
            'B': Path(store_served.build(cohort, tmp / 'id-b', LINK, time=TIME)).name}


def startup_rule(pairs, tmp, expected):
    """Rule 6a: `pairs` ABBA pairs of fresh processes, A = `STORE_TIME=None` (K), B = 'normalised_v2' (K2). `expected` is
    {'A': K's id, 'B': K2's id}; `met` needs every child of a side to have built that side's store, and the two to differ (cp1
    S1: a patch that did not take would build K on both sides and pass every bar trivially)."""
    got, order = {'A': [], 'B': []}, []
    for i in range(pairs):
        sides = ('A', 'B') if i % 2 == 0 else ('B', 'A')
        order.append(''.join(sides))
        for side in sides:
            got[side].append(startup_child(None if side == 'A' else TIME, tmp))
    ready = {s: [x['ready_s'] for x in v] for s, v in got.items()}
    rss = {s: [x['peak_rss_mib'] for x in v] for s, v in got.items()}
    out = {'pairs': pairs, 'order': order,
           'median_ready_s': {s: round(median(v), 3) for s, v in ready.items()},
           'median_peak_rss_mib': {s: round(median(v), 1) for s, v in rss.items()},
           'median_pair_ratio_peak_rss_B_over_A': round(median([b / a for a, b in zip(rss['A'], rss['B'])]), 3),
           'median_built_s': {s: round(median([x['built_s'] for x in v]), 3) for s, v in got.items()},
           'median_prefill_s': {s: round(median([x['prefill_s'] for x in v]), 4) for s, v in got.items()},
           'median_wall_s': {s: round(median([x['wall_s'] for x in v]), 3) for s, v in got.items()},
           'prefill_errors': sorted({x['prefill_error'] for v in got.values() for x in v if x['prefill_error']}),
           'snapshot_ids': {s: sorted({x['snapshot_id'] for x in v}) for s, v in got.items()},
           'expected_snapshot_ids': dict(expected),
           'bars': {'median_ready_s_B': STARTUP_S, 'median_peak_rss_mib_B': STARTUP_RSS_MIB, 'peak_rss_ratio_B_over_A': STARTUP_RSS_RATIO}}
    out['sides_built_the_expected_stores'] = (expected['A'] != expected['B']
                                              and out['snapshot_ids'] == {'A': [expected['A']], 'B': [expected['B']]})
    out['met'] = (out['median_ready_s']['B'] <= STARTUP_S and out['median_peak_rss_mib']['B'] <= STARTUP_RSS_MIB
                  and out['median_pair_ratio_peak_rss_B_over_A'] <= STARTUP_RSS_RATIO and not out['prefill_errors']
                  and out['sides_built_the_expected_stores'])
    return out


def warm_rule(cohort, pairs, tmp):
    """Rule 6b (the prefill pair ratio) and the reported warm build figures: E3d's in-process ABBA method, A = K, B = K2."""
    a_build, b_build, a_fill, b_fill, order, narrow_seconds = [], [], [], [], [], []
    ranges = {}
    timed_build(cohort, tmp / 'warm-a', None)          # a warm-up pair, discarded (it also imports the normaliser)
    timed_build(cohort, tmp / 'warm-b', TIME)
    module = sys.modules.get('patterns.synthetic_mentions2')      # imported by the K2 warm-up build (store_served imports it)
    real_narrow = module.NormalisedBase.narrow if module else None
    timer = {'seconds': 0.0}

    def timed_narrow(self, *a, **k):
        started = time.perf_counter()
        try:
            return real_narrow(self, *a, **k)
        finally:
            timer['seconds'] += time.perf_counter() - started
    for i in range(pairs):
        sides = ('A', 'B') if i % 2 == 0 else ('B', 'A')
        order.append(''.join(sides))
        got = {}
        for side in sides:
            timer['seconds'] = 0.0
            got[side] = timed_build(cohort, tmp / f'w{i}{side}', None if side == 'A' else TIME,
                                    timed_narrow if side == 'B' and real_narrow else None)
            if side == 'B':
                narrow_seconds.append(timer['seconds'])
            ranges[side] = got[side][2]
        a_build.append(got['A'][0]); b_build.append(got['B'][0]); a_fill.append(got['A'][1]); b_fill.append(got['B'][1])  # noqa: E702
    median_b = median(b_build)
    out = {'pairs': pairs, 'order': order,
           'median_ratio_prefill': round(median([b / a for a, b in zip(a_fill, b_fill)]), 3),
           'median_prefill_s': {'A': round(median(a_fill), 4), 'B': round(median(b_fill), 4)},
           'prefilled_keys_equal': sorted(ranges['A']) == sorted(ranges['B']), 'prefilled_keys': len(ranges['A']),
           'prefilled_ranges_equal': sum(ranges['A'].get(key) == ranges['B'].get(key) for key in ranges['A']),
           'reported_warm_build': {'median_ratio_build': round(median([b / a for a, b in zip(a_build, b_build)]), 3),
                                   'median_added_s': round(median([b - a for a, b in zip(a_build, b_build)]), 3),
                                   'median_build_s': {'A': round(median(a_build), 3), 'B': round(median_b, 3)},
                                   'normaliser_share_of_B_build': round(median(narrow_seconds) / median_b, 4)},
           'bar': f'median prefill pair ratio B/A <= {PREFILL_RATIO}'}
    out['met'] = out['median_ratio_prefill'] <= PREFILL_RATIO and out['prefilled_keys_equal']
    return out


def match_rule(cohort, node, runs, tmp):
    """Rule 7: budget sensitivity on K and K2, and template match times through `TrajectoryStore` (prefilled), ABBA."""
    import server
    import store_query
    import store_trajectory
    services = {}
    for side, time_rule in (('A', None), ('B', TIME)):
        services[side] = served(tmp, f'svc{side}', time_rule)
    try:
        asked = e3d.requests_of(SERVED, node, 'templates')
        seconds = {}
        for case in asked['cases']:
            spec = e5.server_spec(case)
            times = {'A': [], 'B': []}
            for i in range(runs):
                for side in (('A', 'B') if i % 2 == 0 else ('B', 'A')):
                    started = time.perf_counter()
                    services[side].match(spec)
                    times[side].append(time.perf_counter() - started)
            seconds[case['name']] = {s: median(v) for s, v in times.items()}
        # each side's timing rule from its own manifest (`status()` would compare it with the unpatched constant)
        sides_ok = tuple(store_served.time_of(services[s]._store) for s in ('A', 'B')) == (None, TIME)
    finally:
        for service in services.values():
            service.close()
    hosted_budget, local_budget = server.HOSTED_SEARCH_BUDGET, store_query.SEARCH_BUDGET
    census_cases = [c for c in e3d.requests_of(SERVED, node, 'census')['cases'] if c['setting'] == 'stated findings'] + [
        c for c in asked['cases'] if c['name'] in STATED]
    births = store_parity.birth_micros(cohort)
    sensitive = {'K': set(), 'K2': set()}
    for side, time_rule in (('K', None), ('K2', TIME)):
        with es.open_store(store_served.build(cohort, tmp / f'budget-{side}', LINK, time=time_rule)) as store:
            for case in census_cases:
                answers = []
                for budget in (hosted_budget, local_budget):
                    c = {**case, 'query': {**case['query'], 'search_budget': budget}}
                    try:
                        result, windows, _ = e5.match_case(store, births, c)
                        answers.append({r['patient_id']: json.dumps(r, sort_keys=True, default=str) for r in result['results']}
                                       | {'windows': json.dumps(sorted((k, v) for k, v in windows.items()), default=str)})
                    except es.StoreError as error:
                        answers.append({'refused': str(error)})
                sensitive[side] |= {(case['name'], pid) for pid in set(answers[0]) | set(answers[1]) if answers[0].get(pid) != answers[1].get(pid)}
    out = match_verdict(seconds, sensitive, len(census_cases), sides_ok)
    out.update(a_budgets={'hosted': hosted_budget, 'local': local_budget}, STORE_LINK=store_trajectory.STORE_LINK)
    return out


def match_verdict(seconds, sensitive, compared, sides_ok):
    """Rule 7 from its measurements: (a) the (request, patient) answers that differ between the hosted and the local search budget on
    K2 are a subset of K's, and no page template (a request of the template group, under any of its names) is among K2's; (b) K2 over
    K on the stated templates, normalised by K2 over K on the coded-only templates, at most 1.25; (c) the slowest page template on K2
    at most 1.0 s. `seconds` is {template case: {'A': K, 'B': K2}} (medians); `sensitive` is {'K': set, 'K2': set}."""
    stated = [n for n in seconds if n in STATED]
    coded = [n for n in seconds if n in CODED]
    ratio = lambda ns: sum(seconds[n]['B'] for n in ns) / sum(seconds[n]['A'] for n in ns)  # noqa: E731
    template_sensitive = sorted({n for n, _ in sensitive['K2'] if group_of(n) == 'template'})
    only_k2 = len(sensitive['K2'] - sensitive['K'])
    out = {'a_requests_compared': compared,
           'a_budget_sensitive_answers': {'K': len(sensitive['K']), 'K2': len(sensitive['K2'])},
           'a_budget_sensitive_answers_only_on_K2': only_k2, 'a_budget_sensitive_answers_only_on_K': len(sensitive['K'] - sensitive['K2']),
           'a_budget_sensitive_page_templates_on_K2': template_sensitive,
           'b_stated_ratio_K2_over_K': round(ratio(stated), 3), 'b_coded_only_ratio_K2_over_K': round(ratio(coded), 3),
           'b_normalised_ratio': round(ratio(stated) / ratio(coded), 3), 'b_bar': MATCH_RATIO,
           'c_slowest_K2_template_s': round(max(v['B'] for v in seconds.values()), 3), 'c_bar_s': MATCH_SECONDS,
           'seconds_per_request_median': {n: {s: round(t, 4) for s, t in v.items()} for n, v in seconds.items()},
           'services_name_their_time_rule': sides_ok}
    out['met'] = (only_k2 == 0 and not template_sensitive and out['b_normalised_ratio'] <= MATCH_RATIO
                  and out['c_slowest_K2_template_s'] <= MATCH_SECONDS and compared > 0 and sides_ok)
    return out


def latency(args):
    output = output_for(args, 'latency')
    node = node_of(args)
    cohort = json.loads(SERVED.read_text(encoding='utf-8'))
    report = {'profile': PROFILES['latency'], 'cohort_sha256': hashlib.sha256(SERVED.read_bytes()).hexdigest(), 'pairs': args.pairs,
              'runs': args.runs}
    with tempfile.TemporaryDirectory(prefix='e0d-latency-') as tmp:
        tmp = Path(tmp)
        startup = startup_rule(args.pairs, tmp, expected_ids(cohort, tmp))
        warm = warm_rule(cohort, args.pairs, tmp)
        match = match_rule(cohort, node, args.runs, tmp)
    report['ruled'] = {'rule_6a_startup': startup, 'rule_6b_prefill': warm, 'rule_7_match_cost': match}
    report['met'] = all(v['met'] for v in report['ruled'].values())
    report['artifacts'] = artifacts()
    report['contains_patient_level_data'] = False
    report['timings_seconds'] = {'note': 'every figure of rules 6 and 7 is a timing; the verdict is `met`'}
    report['result_sha256'] = result_digest(report)
    write(output, report)
    print(json.dumps({'startup': {k: v for k, v in startup.items() if k != 'order'}, 'prefill': {k: v for k, v in warm.items() if k != 'order'},
                      'match': {k: v for k, v in match.items() if k != 'seconds_per_request_median'}}), file=sys.stderr)
    return 0 if report['met'] else 1


# Rule 10: the seven bound reports, regenerated by their own tools, results unchanged.

def strip(value, keys):
    """`value` without the keys in `keys`, at any depth."""
    if isinstance(value, dict):
        return {k: strip(v, keys) for k, v in value.items() if k not in keys}
    if isinstance(value, list):
        return [strip(v, keys) for v in value]
    return value


def differences(a, b, path='', out=None, limit=20):
    """The paths at which two JSON values differ (at most `limit`)."""
    out = [] if out is None else out
    if len(out) >= limit:
        return out
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                out.append(f'{path}/{k}')
            else:
                differences(a[k], b[k], f'{path}/{k}', out, limit)
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            differences(x, y, f'{path}/{i}', out, limit)
    elif a != b:
        out.append(path or '/')
    return out[:limit]


def regeneration_equal(old, new, name):
    """Rule 10's comparison. E3d's: every field equal except artifacts, result_sha256 (E3d's digest includes the artifacts), timings
    and the census's merge base (`ruled.rule_3_1_requests_identical.base`, E5b's D48b finding). E0c's: result_sha256 equal (its
    digest excludes the artifacts) and every field equal except the artifacts. Returns (equal, the differing paths)."""
    if name.startswith('e3d-'):
        skip = {'artifacts', 'result_sha256', 'timings_seconds', 'seconds', 'elapsed_ms'}
        a, b = strip(old, skip), strip(new, skip)
        if name == 'e3d-census':
            for r in (a, b):
                r.get('ruled', {}).get('rule_3_1_requests_identical', {}).pop('base', None)
        diff = differences(a, b)
        return not diff, diff
    a, b = strip(old, {'artifacts'}), strip(new, {'artifacts'})
    diff = differences(a, b)
    same_digest = old.get('result_sha256') is not None and old.get('result_sha256') == new.get('result_sha256')
    return same_digest and not diff, diff + ([] if same_digest else ['/result_sha256'])


def committed_report(path, base):
    """A report as committed at `base` (the merge base: the report as on main), or None."""
    done = subprocess.run(['git', 'show', f'{base}:{path}'], cwd=ROOT, capture_output=True, text=True)
    return json.loads(done.stdout) if done.returncode == 0 else None


def regenerate(args):
    """Rule 10: each of the seven reports regenerated by its own tool on its own seeds, into its own path, and compared with the
    copy at the merge base. Spends no new seed: it re-runs E3d's and E0c's spent ruled seeds as a reproduction (E5b's rule 11).
    Under the bench lock; the coordinator runs it. The report is keyed by report name."""
    node = node_of(args)
    base, why = e3.merge_base()
    if base is None:
        raise SystemExit(f'regenerate: {why}')
    out = {}
    for name, (tool, argv, path) in REGENERATED.items():
        old = committed_report(path, base)
        target = ROOT / path
        aside = target.with_name(target.name + '.before-regenerate')   # cp1 R1: the old file is never read as the new one
        if target.exists():
            target.replace(aside)
        started = time.perf_counter()
        done = subprocess.run([sys.executable, tool, *[a.format(node=node, path=str(target)) for a in argv]], cwd=ROOT)
        seconds = round(time.perf_counter() - started)
        written = target.is_file()
        new = json.loads(target.read_text(encoding='utf-8')) if written else None
        if aside.exists():
            if written:
                aside.unlink()
            else:
                aside.replace(target)      # put the committed copy back; the rule still fails (no report written)
        equal, diff = (False, ['no report']) if old is None or new is None else regeneration_equal(old, new, name)
        out[name] = {'exit_code': done.returncode, 'expected_exit_code': EXPECTED_EXIT.get(name, 0), 'report_written': written, 'results_equal': equal, 'differences': diff,
                     'committed_result_sha256': (old or {}).get('result_sha256'), 'regenerated_result_sha256': (new or {}).get('result_sha256'),
                     'regenerated_met': (new or {}).get('met')}
        out[name]['met'] = done.returncode == EXPECTED_EXIT.get(name, 0) and written and equal
        print(f'{name}: exit {done.returncode}, written {written}, results equal {equal} ({seconds} s)', file=sys.stderr, flush=True)
        out[name]['seconds'] = seconds
    report = {'profile': PROFILES['regenerate'], 'base': base,
              'rule': 'each report regenerated by its own tool on its own seeds, the tool exiting with its success status (0; 1 for E0c\'s defects, '
                      'whose CLI exits 1 on success) and writing the report anew (the '
                      'committed copy is moved aside first): E3d\'s every field equal except artifacts, result_sha256, timings and the '
                      'census merge base; E0c\'s result_sha256 equal and every field equal except artifacts',
              'reports': out, 'met': bool(out) and all(v['met'] for v in out.values()), 'artifacts': artifacts(),
              'contains_patient_level_data': False}
    report['timings_seconds'] = {n: v.pop('seconds') for n, v in out.items()}
    report['result_sha256'] = result_digest(report)
    write(args.output or str(ROOT / REPORTS['regenerate']), report)
    return 0 if report['met'] else 1


# The ruled job, reproducibility, structure.

def ruled_namespace(args, **kw):
    base = {'seeds': None, 'extend': None, 'output': None, 'node': node_of(args), 'ruled': True, 'seed': None, 'cases': None,
            'pairs': 10, 'runs': 5}
    base.update(kw)
    return argparse.Namespace(**base)


def rerun(command, node, out):
    """A command rerun in a fresh process with another hash seed into `out` (rule 9)."""
    subprocess.run([sys.executable, str(ROOT / 'tools/e0d_measure.py'), command, '--ruled', '--node', node, '--output', str(out)], cwd=ROOT,
                   env={**os.environ, 'PYTHONHASHSEED': '12345'})


def ruled(args):
    """Rules 1-7 to their reports (`verification/`), rule 9 (`arms` and `census` rerun in fresh processes, compared by `same`) and rule
    12 (`structure`). Under the bench lock (`mkdir ~/ptm-local/bench.lock`). Rule 10 is `regenerate`, rule 8 the image check and rule 11
    the provenance gate after `git add`: each run after this, by the coordinator."""
    codes = {}
    for name in ('arms', 'census', 'worlds', 'defects', 'fidelity', 'latency'):
        codes[name] = COMMANDS[name](ruled_namespace(args)) or 0
    node = node_of(args)
    with tempfile.TemporaryDirectory(prefix='e0d-rerun-') as tmp:
        for name in ('arms', 'census'):
            again = Path(tmp) / f'{name}.json'
            rerun(name, node, again)
            codes[f'same_{name}'] = same(argparse.Namespace(a=str(ROOT / REPORTS[name]), b=str(again)))
    codes['structure'] = structure(argparse.Namespace(base=None))
    print(json.dumps(codes), file=sys.stderr)
    return max(codes.values())


def same(args):
    a, b = (json.loads(Path(p).read_text(encoding='utf-8')) for p in (args.a, args.b))
    ok = a.get('result_sha256') is not None and result_digest(a) == a['result_sha256'] == result_digest(b) == b.get('result_sha256')
    print(json.dumps({'identical': ok, 'a': a.get('result_sha256'), 'b': b.get('result_sha256')}))
    return 0 if ok else 1


def importers_at(base, names):
    """`e3d.importers_of(names)` over the tree at `base` (extracted to a temporary directory)."""
    with tempfile.TemporaryDirectory(prefix='e0d-base-') as tmp:
        archive = Path(tmp) / 'base.tar'
        subprocess.run(['git', 'archive', '--format=tar', '-o', str(archive), base, 'patterns', 'tools', 'demos'], cwd=ROOT, check=True)
        with tarfile.open(archive) as tar:
            tar.extractall(Path(tmp) / 'tree', filter='data')
        return e3d.importers_of(names, root=Path(tmp) / 'tree')


def normaliser_digests_at(base):
    """The normaliser's, its wrapper's and its data folder's digests as E0c's arms report records them at `base`."""
    done = subprocess.run(['git', 'show', f'{base}:verification/e0c-arms-report.json'], cwd=ROOT, capture_output=True, text=True)
    if done.returncode:
        return None
    recorded = json.loads(done.stdout)['artifacts']
    return {f: d for f, d in recorded.items() if f in ('patterns/mention_time2.py', 'patterns/synthetic_mentions2.py')
            or f.startswith(DATA_DIR + '/')}


def structure_report(base=None):
    """Rule 12. The merge base with origin/main is required: without it `met: false`. The branch changes only `ALLOWED_CHANGES`; no
    module imports this tool; the only new importer of `synthetic_mentions2` is `demos/mockups/store_served.py`, and the importers of
    `mention_time2` and of the linker are those at the base; the normaliser, its wrapper and its data folder are byte-identical to the
    digests E0c's reports record; none of `UNTOUCHED` changes. Skipped once this tool and its arms report are both in the base."""
    reason = None
    if base is None:
        base, reason = e3.merge_base()
    importing_tool = e3d.importers_of(('e0d_measure',), {'tools/e0d_measure.py'})
    if base is None:
        return {'base': None, 'skipped': reason, 'importers_of_this_tool': importing_tool, 'met': False}
    merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                 for f in ('tools/e0d_measure.py', REPORTS['arms']))
    if merged:
        return {'base': base, 'skipped': 'E0d is merged: its tool and its arms report are in the merge base', 'met': True}
    changed = e3.changed_since(base)
    stray = [f for f in changed if f not in ALLOWED_CHANGES]
    touched = [f for f in changed if f in UNTOUCHED]
    importers = {}
    for module in ('synthetic_mentions2', 'mention_time2', 'mention_link'):
        now, then = set(e3d.importers_of((module,))), set(importers_at(base, (module,)))
        importers[module] = {'added': sorted(now - then), 'removed': sorted(then - now)}
    recorded = normaliser_digests_at(base)
    current = {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in (recorded or {}) if (ROOT / f).is_file()}
    files_now = sorted(['patterns/mention_time2.py', 'patterns/synthetic_mentions2.py'] + data_files())
    normaliser_same = recorded is not None and current == recorded and sorted(recorded) == files_now
    return {'base': base, 'changed': changed, 'outside_allowed': stray, 'importers_of_this_tool': importing_tool,
            'importers_changed': importers, 'normaliser_byte_identical_to_e0c': normaliser_same, 'untouched_files_changed': touched,
            'met': not stray and not importing_tool and not touched and normaliser_same
            and importers['synthetic_mentions2'] == {'added': ['demos/mockups/store_served.py'], 'removed': []}
            and importers['mention_time2'] == {'added': [], 'removed': []} and importers['mention_link'] == {'added': [], 'removed': []}}


def structure(args):
    report = structure_report(args.base)
    print(json.dumps(report, indent=1))
    return 0 if report['met'] else 1


COMMANDS = {'arms': arms, 'census': census, 'worlds': worlds, 'defects': defects, 'fidelity': fidelity, 'latency': latency,
            'regenerate': regenerate, 'ruled': ruled, 'same': same, 'structure': structure}


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__.split('\n\n')[0])
    sub = parser.add_subparsers(dest='command', required=True)
    for name in ('arms', 'census', 'worlds', 'defects', 'fidelity', 'latency', 'regenerate', 'ruled'):
        p = sub.add_parser(name)
        p.add_argument('--node')
        if name != 'ruled':
            p.add_argument('--output')
        if name not in ('ruled', 'regenerate'):
            p.add_argument('--ruled', action='store_true', help='the ruled seeds or label, writing to verification/ (the ruled run only)')
        if name == 'arms':
            p.add_argument('--seeds')
            p.add_argument('--extend')
        if name in ('worlds', 'defects'):
            p.add_argument('--cases', type=int)
            p.add_argument('--seed')
        if name == 'latency':
            p.add_argument('--pairs', type=int, default=10)
            p.add_argument('--runs', type=int, default=5)
    p = sub.add_parser('same')
    p.add_argument('a')
    p.add_argument('b')
    p = sub.add_parser('structure')
    p.add_argument('--base')
    args = parser.parse_args(argv)
    return COMMANDS[args.command](args) or 0


if __name__ == '__main__':
    sys.exit(main())
