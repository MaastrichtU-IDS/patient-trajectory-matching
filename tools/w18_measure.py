#!/usr/bin/env python3
"""W18: page time uncertainty, measured. The rule tool of plan v2.1 section 6 (commit 6), the crafted pass and the reruns of
section 7.

    craft         the crafted pass (6.2): the page cohort with each named hand case added as a patient of its own, each with its
                  hand truth and its hand-derived answers (old page, new page, each plant it triggers); deterministic
    readings      R1: every present or hedged mention's page range against its true day (a), E0 clamped to D30 (b), D30 (c, d)
    joins         R2: no mention joins another item (a); no record joins when two or more happenings meet it (b); the marks are
                  exactly 2.4's pairs (c); the audit (reported, not ruled)
    soundness     R3: the old page (905ef31) against the new one, each against the truth store (2.1's judge); every changed answer
                  attributed by one switch off at a time; residual, undetermined and truth-excluded answers counted; lost exacts
    order         R4 (O1): the page's answer never stronger than the engine's on the page's own items (this tool's translator)
    views         R5: core.js against index_reference.py (items, ranges, joins, marks, clusters, event and window ranges)
    unresolved    R6: the page's budget-unresolved results, new against old
    speed         R7: the page's own search, new against old, on the page cohort (the bench)
    parity        R8: every page/store difference on the page cohort carries a declared cause
    defects       every ruled pair of 6.1, each rule unplanted and planted on its reduced input
    scope         G: changed files within 4.5's list; section 5's files untouched
    floors        6.3's floors, read from development reports
    regenerate    H: the 63 reruns of 7.3 under W18's VOLATILE (the coordinator's job only)

Independence (lesson 9): no oracle shares the code under test (`core.js`, `app.js`). The truth store is the served store on a truth
cohort built here from the generator's truth, asked through `store_request.js` loaded with 905ef31's `core.js` (V7). O1 is the
engine (`trajectory_graph`, in process) fed the page's items through this tool's own translator. The reading oracle is
`mention_time.normalise` on the letter's text with D30's clamp (`synthetic_ingest.earliest`). The record-join oracle (R2) is
written here from 2.4's text. The view oracle is `index_reference.py`. Code under test is loaded by name at run time (`importlib`)
or run in the node harness (`demos/mockups/w18_page.cjs`), never imported by statement here. W4's, W6's and W17's tools are
imported for their helpers (W17's is frozen: its reruns use it with W17's own argv).

Data. Development: the page cohort, seeds 5201-5210, the crafted pass, the labels `w18-dev` and `w18-defects-dev`. Ruled (the
coordinator's job, never the implementer's): seeds 8701-8730, extended in order through 8760 while a floor is unmet, and the labels
`w18-rule` and `w18-defects-rule`; refused without `--ruled`, and only `--ruled` writes under `verification/`. Every earlier ruled
block and label is refused in every mode.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import datetime as dt
from fractions import Fraction
import hashlib
import importlib
import json
import os
from pathlib import Path
import random
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import w4_measure as w4  # noqa: E402  (W4's helpers; it imports no code under test by statement)
import w6_measure as w6  # noqa: E402  (W6's helpers; likewise)
import w17_measure as w17  # noqa: E402  (W17's frozen tool: its seeds, labels, rerun table and VOLATILE)

DAY_MICROS = 86_400_000_000
LAST_MINUTE = 1439 / 1440        # a whole day's last minute: day d covered whole is [d, d + 1439/1440]
EPS = 1e-6                       # days: every page time is a whole minute (1/1440 = 6.9e-4), so this only absorbs float noise
NAMES = ('readings', 'joins', 'soundness', 'order', 'views', 'unresolved', 'speed', 'parity', 'defects', 'scope', 'regeneration')
REPORTS = {k: f'verification/w18-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w18-{k}-1.0' for k in (*NAMES, 'floors', 'craft')}
RULED_SEEDS = tuple(range(8701, 8731))
RULED_EXTENSION = tuple(range(8731, 8761))
RULED_LABEL, DEFECTS_LABEL = 'w18-rule', 'w18-defects-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL)
DEV_LABEL, DEV_DEFECTS_LABEL = 'w18-dev', 'w18-defects-dev'
DEV_SEEDS = tuple(range(5201, 5211))
DEV_COHORTS = 'page,5201-5203,crafted'
BASE = '905ef312d16907389849d5078e57d8f6e86fbeaf'     # W18's base: origin/main at the plan's approval (the old page)
SETTINGS = ('off', 'present', 'possible')             # the page's free-text settings: coded only, stated, possible
SWITCHES = ('years', 'noexpr', 'clamp', 'order', 'window', 'merge', 'dup', 'count')     # plan 3, core.js's TIME_FIX
HARNESS = 'demos/mockups/w18_page.cjs'
CHILD_TIMEOUT_S = 3 * 3600       # every child under a timeout: a hang fails loudly instead of holding the bench lock
PAGE_TIMEOUT_S = 1800


def code(name):
    """A module of the code under test (or an oracle module), loaded by name at run time."""
    return importlib.import_module(name)


def page_cohort():
    return ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'


# --- seeds and labels ---------------------------------------------------------------------------------------------------------------

def _spent():
    """The ruled blocks and labels of earlier increments, refused in every mode: W17's own list (D61's, W4's, W5's, W6's and W17's
    reserve), W17's block with its extension, and W17's labels; read from W17's tool, so no earlier number or label is written here."""
    blocks, labels = w17._spent()
    return [*blocks, (w17.RULED_SEEDS[0], w17.RULED_EXTENSION[-1])], (*labels, *w17.RULED_LABELS)


def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def is_spent_seed(seed):
    return isinstance(seed, int) and any(a <= seed <= b for a, b in _spent()[0])


def cohorts_of(text):
    """'page,5201-5203,crafted' -> ['page', 5201, 5202, 5203, 'crafted']."""
    out = []
    for part in (text or '').split(','):
        part = part.strip()
        if not part:
            continue
        if part in ('page', 'crafted'):
            out.append(part)
        elif '-' in part:
            a, b = part.split('-')
            out += list(range(int(a), int(b) + 1))
        else:
            out.append(int(part))
    return out


def check_cohorts(cohorts, ruled=False):
    for c in cohorts:
        if c in ('page', 'crafted'):
            continue
        if is_spent_seed(c):
            raise SystemExit(f'seed {c} is a spent or reserved ruled seed: refused')
        if is_ruled_seed(c) and not ruled:
            raise SystemExit(f'seed {c} is a W18 ruled seed: only the coordinator\'s --ruled run uses it')
        if not is_ruled_seed(c) and c not in DEV_SEEDS:
            raise SystemExit(f'seed {c} is neither a W18 development seed ({DEV_SEEDS[0]}-{DEV_SEEDS[-1]}) nor a ruled one')
        if ruled and not is_ruled_seed(c):
            raise SystemExit(f'--ruled runs the ruled seeds only (got {c})')
    return cohorts


def check_label(label, ruled=False, allowed=None):
    """A ruled label needs --ruled, and --ruled takes only the ruled labels the command may take (`allowed`); an earlier
    increment's ruled label, or any other label ending `-rule`, is refused in every mode."""
    if label in _spent()[1]:
        raise SystemExit(f'{label} is an earlier increment\'s ruled label; W18 never draws from it')
    if label.endswith('-rule') and label not in RULED_LABELS:
        raise SystemExit(f'{label} ends in -rule but is not one of W18\'s ruled labels; refused')
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    if ruled and label not in (allowed or RULED_LABELS):
        raise SystemExit(f'--ruled takes the label {" or ".join(allowed or RULED_LABELS)}, not {label}')
    return label


def case_rng(label, rule, k, extended=False):
    """Plan 6: case k of rule R draws from `random.Random(f'{label}-{R}-{8701 + k % 30}-{k // 30}')` under a ruled label (k % 60
    over 8701-8760 when extended); a development label draws the same form over 0-29, never a ruled seed's number."""
    n = 60 if extended else 30
    base = RULED_SEEDS[0] if label in RULED_LABELS else 0
    return random.Random(f'{label}-{rule}-{base + k % n}-{k // n}')


# --- reports: outputs, artifacts, binding ---------------------------------------------------------------------------------------------

def output_for(args, name):
    """Only the ruled run writes under `verification/` (its own report's path); otherwise --output, outside `verification/`."""
    out = getattr(args, 'output', None)
    ruled = getattr(args, 'ruled', False)
    if out:
        inside = Path(out).resolve().is_relative_to((ROOT / 'verification').resolve())
        if inside and not ruled:
            raise SystemExit(f'{name}: writing under verification/ needs --ruled')
        if inside and (name not in REPORTS or Path(out).resolve() != (ROOT / REPORTS[name]).resolve()):
            raise SystemExit(f'{name}: under verification/ a ruled run writes {REPORTS.get(name)} only')
        return out
    if ruled and name in REPORTS:
        return str(ROOT / REPORTS[name])
    raise SystemExit(f'{name}: pass --output FILE (development) or --ruled (writes {REPORTS.get(name)})')


# Every repository file W18's rule reports depend on: the page (both sides: the old one is read from git at BASE), the harness, the
# oracles (the truth store's served path, the engine, the normaliser, the mirror), the earlier tools imported for their helpers, and
# this tool.
W18_FILES = (
    'tools/w18_measure.py', 'demos/mockups/w18_page.cjs', 'tools/w17_measure.py', 'tools/w6_measure.py', 'tools/w5_measure.py',
    'tools/w4_measure.py', 'tools/d61_measure.py', 'tools/e0_measure.py',
    'demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
    'demos/mockups/trajectory/workspace.js', 'demos/mockups/index_reference.py', 'demos/mockups/d46_windows.cjs',
    'demos/mockups/d47_page.cjs', 'demos/mockups/test_negatives_page.cjs', 'demos/mockups/test_store_parity.cjs',
    'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py', 'demos/mockups/store_parity.py',
    'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/negatives_parity.py',
    'demos/mockups/synthetic/generate.py',
    'patterns/trajectory_graph.py', 'patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/execution_store.py',
    'patterns/store_conditions.py', 'patterns/store_negatives.py', 'patterns/store_conditions_relative.py',
    'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py', 'patterns/store_conditions_counts.py',
    'patterns/store_partial.py', 'patterns/mention_time.py', 'patterns/synthetic_ingest.py', 'patterns/synthetic_mentions.py',
    'patterns/_resources.py', 'patterns/__init__.py', 'schemas/served-request.schema.json')
RESULT_EXCLUDE = {'speed': ('/runs', '/loads_1min', '/processes'), 'regeneration': ('/base', '/reports/*/seconds'),
                  'defects': ('/table/*/*/seconds', '/unplanted/*/seconds')}
PLAN_CORRECTIONS = {}            # plan 13's rows, as the rules they touch need them (T1 is in the readings themselves)
CORRECTIONS_BY_RULE = {}


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in W18_FILES if (ROOT / f).is_file()}


def result_digest(report, name):
    import d61_measure as d61
    body = d61.drop_paths({k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256', 'seconds')},
                          RESULT_EXCLUDE.get(name, ()))
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def bind(report, name):
    report['artifacts'] = artifacts()
    report['base'] = report.get('base', BASE)
    report['result_sha256'] = result_digest(report, name)
    return report


def finish(args, name, report, started):
    """Records the profile, the plant, the switches off, the run's seconds and the exit code's inputs, binds the report and
    writes it."""
    report['profile'] = PROFILES[name]
    if name in CORRECTIONS_BY_RULE:
        report['plan_corrections'] = {k: PLAN_CORRECTIONS[k] for k in CORRECTIONS_BY_RULE[name]}
    report['plant'] = getattr(args, 'plant', None)
    report['seconds'] = round(time.perf_counter() - started)
    report['failure_total'] = report.get('failure_total', 0)
    report['met'] = not report['failure_total'] and not report.get('floors_short')
    if not getattr(args, '_nowrite', False):       # `defects` runs the rules for their failures only
        w4.write(output_for(args, name), bind(report, name))
    return report


# --- planted misses (6.1) -------------------------------------------------------------------------------------------------------------

# name -> (file, what it plants, the ruled rules that must catch it, its triggering inputs). Every plant is a harness-only setting
# of the new page (core.js's `TIME_PLANT.name`), never set in a real run. `index_reference.py` is not switched, so R5 ('views')
# catches core.js plants only, and each of them has a rule other than R5 (6.1). The triggers name the cohort and patient, or the
# crafted case (`K*`, in `CRAFTED`); a trigger "fires" (V15) when the planted page makes a claim the truth contradicts and the
# old page does not make (R3), or the rule's own exception appears (R1, R2, R4, R5). STOP 1 confirms each.
PLANTS = {
    'years_naive': ('core', 'bare years read as +/- 45 days again', ('readings', 'soundness', 'views'),
                    (('page', 'C014'), ('page', 'C033'), ('page', 'C040'), ('crafted', 'K1'))),
    'noexpr_120': ('core', 'a mention with no time expression read as the 120 days before its letter', ('readings', 'soundness', 'views'),
                   ((5201, 'C003'), ('crafted', 'K2'))),
    'clamp_early': ('core', 'the clamp to the letter\'s earliest minute', ('readings', 'views'), (('any', 'this week'), ('crafted', 'K11'))),
    'order_certain': ('app', 'an uncertain pick treated as sure', ('order', 'soundness'), (('crafted', 'K3'),)),     # T6
    'envelope_unsafe': ('app', 'the envelope used although another step can bind a possible target', ('order',), (('crafted', 'K7'),)),
    'nth_items': ('app', 'the Nth certain side counts items, not clusters', ('soundness',), (('crafted', 'K9'),)),
    'nth_env_items': ('core', 'the Nth envelope\'s high end is the Nth least l over items, not over clusters', ('soundness',),
                      (('crafted', 'K9b'),)),
    'window_point': ('core', 'eventRange gives hi = lo (anchors as points again)', ('soundness', 'views'),
                     (('crafted', 'K6'), ('crafted', 'K10'))),
    'link_wrong': ('core', 'START and END of one anchor linked by the start offset alone', ('soundness',), (('crafted', 'K10b'),)),
    'cut_early': ('core', 'END cut at the last contact less 30 days', ('soundness',), (('crafted', 'K15'),)),
    'pool_partial': ('app', 'an item partly in the index period counted as certainly in it', ('soundness',), (('crafted', 'K14'),)),
    'merge_nearest': ('core', 'D47\'s nearest join again, for records and mentions', ('joins', 'soundness', 'views'),
                      (('page', 'C038'), (5202, 'C002'), (5202, 'C039'))),
    'merge_single': ('core', 'a mention joins the single happening it meets', ('joins', 'soundness', 'views'), (('crafted', 'K13'),)),
    # T29 (provisional): no page cell depends on the cap alone (w8-planner: the 561 option-sweep definitions on every page patient
    # moved none; C001 came from switch dup off, not the plant), so K4 is withdrawn and the pair rests on the unit tests.
    'dup_sure': ('app', 'possibly-same pairs ignored by the cap', ('soundness',),
                 (('unit', 'demos/mockups/test_page_time.cjs: Part F; patient X'),)),
    'count_favourable': ('app', 'a run sure when only its closest gap fits', ('soundness',), (('crafted', 'K8'),)),
    'run_time_last': ('app', 'a run timed by its last item alone', ('soundness',), (('crafted', 'K8b'),)),
    'abs_tol_off': ('app', 'W17\'s T29 lines reverted', ('order',), (('crafted', 'K12'),)),
    # T7: the Nth anchor's fallback range (fewer than N clusters) keeps sure: false through windowRanges; the plant drops it.
    'nth_anchor_sure': ('core', 'the Nth anchor\'s fallback range treated as sure (fewer than N clusters)', ('soundness',),
                        (('crafted', 'K16'),)),
    # T24, T27: under coded records only, a refused join's possibly-same marks kept (T17 (3)); the plant drops them, as 5e3f8b5 did.
    'coded_marks_lost': ('core', 'coded-only copies carry no possibly-same marks (5e3f8b5)', ('soundness', 'views'),
                         (('crafted', 'K17'),)),
}
# The craft table's ruled-pair column where a plant's rules rest on different hand cases (team-lead's ruling, 2027-01-01): the
# rule -> the case whose planted answer it catches. window_point: R3 on K10 (the old page answers none, the planted exact is
# truth-contradicted), R5 on K6 (the old page anchors on the point too, so R3 cannot catch K6). envelope_unsafe: R4 on K7 alone (the
# truth is exact). K7b is a coverage case (T9): no plant; its checks are the new page's hand answer and R4's agreement.
RULED_PAIRS = {'window_point': {'soundness': ('crafted', 'K10'), 'views': ('crafted', 'K6')},
               'envelope_unsafe': {'order': ('crafted', 'K7')},
               'coded_marks_lost': {'soundness': ('crafted', 'K17'), 'views': ('crafted', 'K17')},     # T27
               'dup_sure': {'soundness': ('unit', 'demos/mockups/test_page_time.cjs: Part F; patient X')}}  # T29
# Ruled pairs that rest on a unit test, not a rule's run (T29). The defects run requires the test file (it runs nothing when
# required), calls its named export and counts the pair caught only when each named check observes the plant's flip: the file
# passing is not enough (team-lead), and a page edit that removed the checks reads "not caught".
UNIT_PAIRS = {('dup_sure', 'soundness'): ('demos/mockups/test_page_time.cjs', 'dupSureChecks',
                                          {'partF': {'clean': True, 'planted': False},
                                           'patientX': {'clean': 'possible', 'planted': 'exact'}})}
# Disclosures for the log (team-lead, 2027-01-01).
RULED_PAIR_NOTES = {'dup_sure': 'T29 (provisional): a trigger, not a soundness witness; no page cell depends on the cap alone; '
                                'the unit tests (test_page_time.cjs Part F, patient X) carry the pair',
                    'envelope_unsafe': 'R4 trigger; no layout found where the plant gives a truth-contradicted exact (w8-planner\'s '
                                       'argument: the first event is never later than the envelope\'s high end)'}
COVERAGE_CASES = {'K7b': 'T9: withEnvelope\'s shared test counts sameAs partners (an "or" step; a mention\'s mark)',
                  'K7c': 'T9, T26: the D53 part: under coded records only, a refused coded record\'s mark reaches a happening '
                         'only the "or" step binds'}
RULES = ('readings', 'joins', 'soundness', 'order', 'views', 'unresolved', 'speed', 'parity')


def check_plant(args, rule):
    """A plant runs only under a rule that must catch it (or with --any-rule, for STOP 1's trigger check)."""
    plant = getattr(args, 'plant', None)
    if plant is None:
        return None
    if plant not in PLANTS:
        raise SystemExit(f'unknown plant {plant}')
    if rule not in PLANTS[plant][2] and not getattr(args, 'any_rule', False):
        raise SystemExit(f'{plant} is ruled under {", ".join(PLANTS[plant][2])}, not {rule} (pass --any-rule to run it anyway)')
    return plant


# --- the node harness -------------------------------------------------------------------------------------------------------------------

def node_of(args):
    return getattr(args, 'node', None) or os.environ.get('NODE') or w4.NODE_DEFAULT


def harness(node, page, cohort, which, tmp, defs=None, off=(), plant=None, patients=None, timeout=PAGE_TIMEOUT_S, warm=None):
    """`w18_page.cjs` on one cohort file: the page's `views`, `answers` (to `defs`: a list, 'builtin' (the development set) or
    'sweep' (the sweep families, plan 6 and T22)), `specs` (old page only), `mirror`, `timing` or `definitions`. Files in and out
    (W17's lesson); a timeout on the child."""
    tmp = Path(tmp)
    tag = hashlib.sha256(json.dumps([page, str(cohort), which, defs, off, plant, patients], default=str).encode()).hexdigest()[:12]
    out = tmp / f'harness-{which}-{page}-{tag}.json'
    argv = [node, str(ROOT / HARNESS), '--page', page, '--cohort', str(cohort), '--set', which, '--output', str(out)]
    if defs is not None:
        if defs in ('builtin', 'sweep'):
            argv += ['--defs', defs]
        else:
            dpath = tmp / f'defs-{tag}.json'
            dpath.write_text(json.dumps(defs))
            argv += ['--defs', str(dpath)]
    if off:
        argv += ['--off', ','.join(off)]
    if plant:
        argv += ['--plant', plant]
    if patients:
        argv += ['--patients', ','.join(patients)]
    if warm is not None:
        argv += ['--warm', str(int(warm))]
    try:
        run = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=timeout)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'w18_page.cjs --set {which} on {Path(cohort).name} did not finish in {timeout} s: '
                           f'{(error.stderr or b"")[-400:]!r}') from None
    if run.returncode:
        raise RuntimeError(f'w18_page.cjs --page {page} --set {which} failed: {run.stderr[-800:]}')
    return json.loads(out.read_text())['result']


def page_is_w18(node, tmp):
    """Whether the working tree's page has W18's switches (core.js's TIME_FIX and TIME_PLANT): the rules that compare the new
    page refuse until it does."""
    probe = Path(tmp) / 'probe.cjs'
    probe.write_text("const h = require(process.argv[2]); const c = h.load('new', process.argv[3]);\n"
                     "process.stdout.write(String(h.inPage(c, 'typeof TIME_FIX !== \"undefined\" && typeof TIME_PLANT !== \"undefined\"')));\n")
    run = subprocess.run([node, str(probe), str(ROOT / HARNESS), str(page_cohort())], cwd=ROOT, capture_output=True, text=True,
                         stdin=subprocess.DEVNULL, timeout=600)
    return run.returncode == 0 and run.stdout.strip() == 'true'


def require_w18_page(node, tmp, rule):
    if not page_is_w18(node, tmp):
        raise SystemExit(f'{rule}: the working tree\'s page has no W18 switches (core.js TIME_FIX/TIME_PLANT) yet; this rule compares '
                         'the new page and runs after the page commits (plan 9)')


# --- cohorts -----------------------------------------------------------------------------------------------------------------------------

def cohort_file(name, tmp):
    """The cohort file of `name`: the page cohort, a generated seed (in `tmp`), or the crafted pass (built in `tmp`)."""
    if name == 'page':
        return page_cohort()
    if name == 'crafted':
        path = Path(tmp) / 'cohort-crafted.json'
        if not path.exists():
            path.write_text(json.dumps(crafted_cohort(json.loads(page_cohort().read_text()))[0]))
        return path
    path = Path(tmp) / f'cohort-{name}.json'
    if not path.exists():
        code('e0_measure').generate(int(name), path)
    return path


# --- days -------------------------------------------------------------------------------------------------------------------------------

def micros(iso):
    return code('patterns.synthetic_ingest').micros(iso)


def days(patient, iso):
    """Days from birth (00:00) of a patient-local ISO time, as the page counts them (whole minutes, fractional days)."""
    return (micros(iso) - micros(patient['birth_date'][:10] + 'T00:00')) / DAY_MICROS


def iso_of(patient, day, hhmm='00:00'):
    birth = dt.date.fromisoformat(patient['birth_date'][:10])
    return f'{(birth + dt.timedelta(days=int(day))).isoformat()}T{hhmm}'


def meets(a, b):
    return a[0] <= b[1] + EPS and b[0] <= a[1] + EPS


def contains(outer, inner):
    return outer[0] <= inner[0] + EPS and inner[1] <= outer[1] + EPS


# --- the reading oracle (R1) ----------------------------------------------------------------------------------------------------------

def d30_range(patient, note):
    """D30's range for a mention of `note`: [min(0, the earliest record's start), the letter's latest time], in days
    (`synthetic_ingest.earliest`, the store's floor)."""
    si = code('patterns.synthetic_ingest')
    floor = (si.earliest(patient) - micros(patient['birth_date'][:10] + 'T00:00')) / DAY_MICROS
    return (min(0.0, floor), days(patient, note['occurred']['latest']))


def previous_letters(patient):
    """{record_id: the same source's previous letter's `occurred`, or None} (E0's cue reads it)."""
    si = code('patterns.synthetic_ingest')
    notes = sorted((r for r in patient['records'] if r['kind'] in si.MENTION_KINDS),
                   key=lambda r: (r['source'], micros(r['occurred']['earliest']), r['record_id']))
    out = {}
    for r in notes:
        start = micros(r['occurred']['earliest'])
        earlier = [n for n in notes if n['source'] == r['source'] and micros(n['occurred']['earliest']) < start]
        out[r['record_id']] = earlier[-1]['occurred'] if earlier else None
    return out


def e0_reading(patient, note, mention, previous=None):
    """E0's range for one mention (`mention_time.normalise` on the letter's text), clamped to D30's range, in days; with the
    normaliser's rule. None (with its reason) where E0 gives no range or one that does not meet D30's (the store then falls back
    to D30 itself)."""
    mt = code('patterns.mention_time')
    got = mt.normalise(note['text'], mention['span'], note['occurred'], patient['birth_date'], previous)
    if 'reason' in got:
        return None, got['reason']
    lo, hi = days(patient, got['earliest']), days(patient, got['latest'])
    f, t = d30_range(patient, note)
    lo, hi = max(lo, f), min(hi, t)
    if lo > hi + EPS:
        return None, 'outside_d30'
    return (lo, hi), got['rule']


def read_mentions(patient):
    """Every present or hedged mention about the patient, in a performed note: (key '<record_id>#m<i>', note, mention)."""
    si = code('patterns.synthetic_ingest')
    out = []
    for r in patient['records']:
        if r['kind'] not in si.MENTION_KINDS or r.get('status') not in si.PERFORMED:
            continue
        for i, m in enumerate(r.get('mentions') or ()):
            if m.get('experiencer') == 'patient' and m.get('assertion') in ('present', 'possible'):
                out.append((f"{r['record_id']}#m{i}", r, m))
    return out


def judged_day(event, mention, note, patient):
    """The true day a mention is judged against (R1 (a)): the truth event's day; plan row T4: a hedged mention of an event
    with a `provisional_day`, in a letter written before the confirmation day, is judged against the provisional day."""
    if mention.get('assertion') == 'possible' and event.get('provisional_day') is not None \
            and days(patient, note['occurred']['earliest']) < event['day']:
        return event['provisional_day']
    return event['day']


def reading_failures(patient, view, truth_days=None):
    """R1's exceptions on one patient: for each present or hedged mention, the page's own item for it (the new page: one item per
    mention, no records), checked (a) the true day inside the page's range (where a truth day is known), (b) the page's range
    containing E0's clamped to D30 wherever E0 gives one, (c) the page's range inside D30's, (d) a mention with no time expression
    reading exactly D30's range. Returns ({part: count}, examples, tallies)."""
    fails, examples, tally = Counter(), [], Counter()
    items = {}
    for it in view['items']:
        if not it['recs'] and len(it['mentions']) == 1:
            items[it['mentions'][0]] = it
    prev = previous_letters(patient)
    events = {e['event_id']: e for e in patient.get('truth', {}).get('events', ())}
    for key, note, m in read_mentions(patient):
        tally['mentions'] += 1
        it = items.get(key)
        if it is None or it['e'] is None:
            fails['no own item'] += 1
            examples.append([patient['patient_id'], key, 'no own item for the mention'])
            continue
        page = (it['e'], it['l'])
        d30 = d30_range(patient, note)
        day = (truth_days or {}).get(key)
        if day is None and m.get('truth_event_id') in events:
            day = judged_day(events[m['truth_event_id']], m, note, patient)
        if day is not None:
            tally['(a) judged'] += 1
            if not contains(page, (day, day + LAST_MINUTE)):
                fails['(a) true day outside'] += 1
                examples.append([patient['patient_id'], key, '(a)', page, day])
        e0, why = e0_reading(patient, note, m, prev.get(note['record_id']))
        tally[f'E0 {why}'] += 1
        if e0 is not None:
            tally['(b) judged'] += 1
            if not contains(page, e0):
                fails['(b) E0 not contained'] += 1
                examples.append([patient['patient_id'], key, '(b)', page, e0, why])
        if not contains(d30, page):
            fails['(c) outside D30'] += 1
            examples.append([patient['patient_id'], key, '(c)', page, d30])
        if not m.get('time_expression'):
            tally['(d) judged'] += 1
            if abs(page[0] - d30[0]) > EPS or abs(page[1] - d30[1]) > EPS:
                fails['(d) not D30'] += 1
                examples.append([patient['patient_id'], key, '(d)', page, d30])
            if why != 'no_expression':
                tally['(d) annotation empty but E0 reads an expression'] += 1
    return fails, examples, tally


# --- the record-join oracle (R2), written from 2.4's text ---------------------------------------------------------------------------

PRECISION = {'minute': 0, 'day': 1, 'approximate': 2, 'month': 3}
MEASURED = {'measurement', 'diary_summary'}
MEDICATION = {'medication_order', 'dispensing'}
GENETIC = {'test_order', 'genetic_result', 'screening_result'}


class Concepts:
    """The page's concept relation (a concept is-a its ancestors through `parents`; D47 rule 1's "compatible": either is-a the
    other) and its coding index, from the cohort file."""

    def __init__(self, cohort):
        self.concepts = cohort['concepts']
        self.codes = {(c['system'], c['code']): cid for cid, x in self.concepts.items() for c in x['codings']}
        self._anc = {}

    def ancestors(self, cid):
        if cid not in self._anc:
            out, stack = set(), [cid]
            while stack:
                c = stack.pop()
                if c in out:
                    continue
                out.add(c)
                stack += list(self.concepts.get(c, {}).get('parents', ()))
            self._anc[cid] = out
        return self._anc[cid]

    def is_a(self, a, b):
        return bool(a) and b in self.ancestors(a)

    def compatible(self, a, b):
        return bool(a) and bool(b) and (self.is_a(a, b) or self.is_a(b, a))

    def of(self, coding):
        return self.codes.get((coding['system'], coding['code'])) if coding else None


def record_joins(patient, concepts):
    """2.4's record joins (rules 1, 2 and 4; medication courses are untouched and not checked here): a coded finding, diagnosis
    or procedure joins a happening whose head has a compatible concept and meets its range only when exactly one does; with two
    or more it stays its own happening, marked possibly the same as each; a seizure-diary entry joins only when exactly one
    seizure head meets it, and with two or more stands alone as no item; a gene record likewise by its gene. Returns
    (groups: [frozenset(record ids)], refused: {record id: [the record ids heading each happening it met]}, diary_alone: set)."""
    rng = lambda r: (days(patient, r['occurred']['earliest']), days(patient, r['occurred']['latest']))
    findings, diary, genetic = [], [], []
    for r in patient['records']:
        if r['kind'] == 'note' or r['kind'] in MEASURED or not r.get('occurred'):
            continue
        if r['kind'] in MEDICATION and concepts.of(r.get('coding')):
            continue
        if r['kind'] in GENETIC:
            genetic.append(r)
        elif r['kind'] not in MEDICATION and concepts.of(r.get('coding')):
            findings.append(r)
        elif r['source'] == 'diary' and r['kind'] == 'diary_entry':
            diary.append(r)
    findings.sort(key=lambda r: (PRECISION[r['occurred']['precision']], rng(r)[0], r['record_id']))
    heads, refused, diary_alone = [], {}, set()       # head: {head range, concept, records}
    for r in findings:
        c, x = concepts.of(r['coding']), rng(r)
        met = [h for h in heads if concepts.compatible(h['concept'], c) and meets(h['head'], x)]
        if len(met) == 1:
            met[0]['recs'].append(r['record_id'])
        else:
            heads.append({'head': x, 'concept': c, 'recs': [r['record_id']]})
            if len(met) > 1:
                refused[r['record_id']] = [h['recs'][0] for h in met]
    for r in sorted(diary, key=lambda r: (rng(r)[0], r['record_id'])):
        x = rng(r)
        met = [h for h in heads if concepts.is_a(h['concept'], 'seizure') and meets(h['head'], x)]
        if len(met) == 1:
            met[0]['recs'].append(r['record_id'])
        elif len(met) > 1:
            diary_alone.add(r['record_id'])
    tests = []
    gene_of = lambda r: (r.get('attributes') or {}).get('gene') or (r.get('attributes') or {}).get('gene_requested')
    for r in sorted(genetic, key=lambda r: (rng(r)[0], r['record_id'])):
        g, x = gene_of(r), rng(r)
        met = [h for h in tests if g and h['gene'] == g and meets(h['head'], x)]
        if len(met) == 1:
            met[0]['recs'].append(r['record_id'])
        else:
            tests.append({'head': x, 'gene': g, 'recs': [r['record_id']]})
            if len(met) > 1:
                refused[r['record_id']] = [h['recs'][0] for h in met]
    groups = [frozenset(h['recs']) for h in heads + tests]
    return groups, refused, diary_alone


def item_range(patient, item, view):
    """An item's range for 2.4's "meets": a record item's hull over its records, a course's start to its end (or to the later of
    the last contact and its start's latest time when ongoing), a mention's item its own reading."""
    if item.get('med'):
        s, e = item['med']['start'], item['med']['end']
        return (s[0], e[1] if e else max(view['lastContact'], s[1]))
    if item['env']:
        return tuple(item['env'])
    return None if item['e'] is None else (item['e'], item['l'])


def expected_marks(patient, view, concepts):
    """2.4's possibly-same pairs on the page's own items: a mention's item and any other item with a compatible concept whose
    range meets its own; and a refused record's item with each item heading a happening it met (from `record_joins`)."""
    items = view['items']
    by_rec = {r: it['id'] for it in items for r in it['recs']}
    ranges = {it['id']: item_range(patient, it, view) for it in items}
    pairs = set()
    for m in items:
        if m['recs'] or not m['mentions']:
            continue
        for j in items:
            if j['id'] != m['id'] and ranges[m['id']] and ranges[j['id']] and concepts.compatible(m['concept'], j['concept']) \
                    and meets(ranges[m['id']], ranges[j['id']]):
                pairs.add(frozenset((m['id'], j['id'])))
    _, refused, _ = record_joins(patient, concepts)
    for r, heads in refused.items():
        for h in heads:
            if r in by_rec and h in by_rec and by_rec[r] != by_rec[h]:
                pairs.add(frozenset((by_rec[r], by_rec[h])))
    return pairs


def join_failures(patient, view, concepts):
    """R2 (a)-(c) on one patient's new-page view. (a) a mention's item holds that mention alone and no record; (b) no record
    joined where two or more happenings met it (and no diary entry joined where two or more seizures met it); (c) the page's marks
    are exactly `expected_marks`."""
    fails, examples = Counter(), []
    pid = patient['patient_id']
    for it in view['items']:
        if it['mentions'] and (it['recs'] or len(it['mentions']) > 1):
            fails['(a) mention joined'] += 1
            examples.append([pid, it['id'], '(a)', it['recs'], it['mentions']])
    groups, refused, alone = record_joins(patient, concepts)
    page_groups = {frozenset(it['recs']) for it in view['items'] if it['recs'] and not it.get('med')}
    for r in refused:
        holder = [g for g in page_groups if r in g]
        if holder and len(holder[0]) > 1 and not any(g == holder[0] for g in groups):
            fails['(b) record joined with two or more meeting'] += 1
            examples.append([pid, r, '(b)', sorted(holder[0])])
    for r in alone:
        if any(r in g for g in page_groups):
            fails['(b) diary entry joined with two or more meeting'] += 1
            examples.append([pid, r, '(b) diary'])
    if view.get('marks') is None:
        fails['(c) the page gives no marks'] += 1
        return fails, examples
    got = {frozenset((a, b)) for a, bs in view['marks'].items() for b in bs}
    want = expected_marks(patient, view, concepts)
    for p in sorted(want - got, key=sorted):
        fails['(c) pair not marked'] += 1
        examples.append([pid, sorted(p), '(c) missing'])
    for p in sorted(got - want, key=sorted):
        fails['(c) pair marked outside 2.4'] += 1
        examples.append([pid, sorted(p), '(c) extra'])
    return fails, examples


def join_audit(patient, view, concepts):
    """R2's audit (reported at STOP 1, not ruled): each mention that meets exactly one compatible record happening (the merge v1
    would have made), and whether its truth link equals that happening's. The page never reads truth; this tool does, here only."""
    out = Counter()
    recs = {r['record_id']: r for r in patient['records']}
    ranges = {it['id']: item_range(patient, it, view) for it in view['items']}
    happenings = [it for it in view['items'] if it['recs']]
    for m in view['items']:
        if m['recs'] or len(m['mentions']) != 1 or not ranges[m['id']]:
            continue
        met = [h for h in happenings if ranges[h['id']] and concepts.compatible(m['concept'], h['concept'])
               and meets(ranges[m['id']], ranges[h['id']])]
        if len(met) != 1:
            continue
        rid, i = m['mentions'][0].split('#m')
        link = recs[rid]['mentions'][int(i)].get('truth_event_id')
        theirs = {recs[r].get('truth_event_id') for r in met[0]['recs']}
        out['single meeting'] += 1
        out['same true event' if link in theirs else 'different true event'] += 1
    return out


# --- the truth oracle (2.1, plan 6) ---------------------------------------------------------------------------------------------------

CODED_KINDS = {'phenotype': ('condition', 'active'), 'diagnosis': ('condition', 'active'), 'procedure': ('procedure', 'final')}
NEGATIVE_CLASSES = ('no relevant variant', 'benign', 'likely benign')
# The truth records' own source: every other source keeps exactly its real record span (coverage is the record span, W17's coverage
# rules read the negative-recording sources' spans), and this one records no negative.
TRUTH_SOURCE = 'w18_truth'


def evidence_of(patient, concepts, hedged_days=None):
    """{true event id: {'coded', 'present', 'possible'}}: the evidence the patient's records hold for each true event (a coded
    record the converter reads; a present or hedged mention about the patient in a note). `hedged_days`, if given, collects each
    event's hedged mentions' letter days (plan row T12)."""
    si = code('patterns.synthetic_ingest')
    out = defaultdict(set)
    for r in patient['records']:
        if r.get('status') not in si.PERFORMED:
            continue
        if r['kind'] in si.MENTION_KINDS:
            for m in r.get('mentions') or ():
                if m.get('experiencer') == 'patient' and m.get('truth_event_id') and m.get('assertion') in ('present', 'possible'):
                    out[m['truth_event_id']].add(m['assertion'])
                    if m['assertion'] == 'possible' and hedged_days is not None:
                        hedged_days[m['truth_event_id']].append(days(patient, r['occurred']['earliest']))
        elif r.get('truth_event_id') and concepts.of(r.get('coding')):
            out[r['truth_event_id']].add('coded')
    return out


def evidenced(kinds, setting):
    """2.1: under "coded records only" a coded record; under "stated" a coded record or a present mention; under "possible" also a
    hedged one."""
    return {'off': {'coded'}, 'present': {'coded', 'present'}, 'possible': {'coded', 'present', 'possible'}}[setting] & kinds


def _coding(concepts, cid):
    codings = concepts.concepts.get(cid, {}).get('codings') or ()
    return dict(codings[0]) if codings else None


def _day_record(patient, rid, kind, day, coding, status=None, tid=None, **extra):
    last, precision = extra.pop('last_day', day), extra.pop('precision', 'day')
    r = {'record_id': rid, 'source': extra.pop('source', 'ehr'), 'kind': kind, 'truth_event_id': tid, 'coding': coding,
         'label_as_recorded': (coding or {}).get('display', kind),
         'occurred': {'earliest': iso_of(patient, day), 'latest': iso_of(patient, last, '23:59'), 'precision': precision,
                      'as_written': iso_of(patient, day)[:10]},
         'recorded_at': iso_of(patient, day, '12:00'), 'available_at': iso_of(patient, day, '12:00')}
    if status is not None:
        r['status'] = status
    r.update(extra)
    return r


def truth_patient(patient, concepts, setting):
    """One patient of the truth cohort (plan 6): each evidenced true event as one coded record on its true day; medicine courses
    as an active order at the true start and a stopped order at the true end (none when ongoing); gene results as the true result
    on the reported day (and its reclassification on that day); W17's negative documentation copied as recorded (letters keep
    their absent mentions only; negative gene reports as they are); measurement records copied; the real birth date and last
    contact. The generated records are in their own source (`TRUTH_SOURCE`); each original source's record span is kept by an empty
    note (no mentions) at each end (coverage is the record span, and D30's
    floor the earliest record), so coverage and floors are the real cohort's. Returns (patient, counts)."""
    si = code('patterns.synthetic_ingest')
    hedged = defaultdict(list)
    ev = evidence_of(patient, concepts, hedged)
    counts = Counter()
    pid = patient['patient_id']
    records = []
    n = iter(range(1, 10 ** 6))
    rid = lambda: f'{pid}-W18T{next(n):04d}'
    for e in patient.get('truth', {}).get('events', ()):
        kinds = evidenced(ev.get(e['event_id'], set()), setting)
        if e['kind'] == 'measurement':
            continue
        if not kinds:
            counts['not evidenced'] += 1
            continue
        coding = _coding(concepts, e['concept'])
        if e['kind'] in CODED_KINDS and coding:
            kind, status = CODED_KINDS[e['kind']]
            day = e['day']
            # T12 (with T4): evidenced only by hedged mentions, all written before the confirmation: the provisional day.
            if kinds == {'possible'} and e.get('provisional_day') is not None and all(d < e['day'] for d in hedged[e['event_id']]):
                day = e['provisional_day']
                counts['provisional day (T12)'] += 1
            records.append(_day_record(patient, rid(), kind, day, coding, status, e['event_id'], source=TRUTH_SOURCE))
            counts[f"{e['kind']}"] += 1
        elif e['kind'] == 'medication' and coding:
            records.append(_day_record(patient, rid(), 'medication_order', e['day'], coding, 'active', e['event_id'], source=TRUTH_SOURCE))
            if e.get('end_day') is not None:
                records.append(_day_record(patient, rid(), 'medication_order', e['end_day'], coding, 'stopped', e['event_id'],
                                            source=TRUTH_SOURCE))
            counts['medication'] += 1
        elif e['kind'] == 'genetic' and e.get('gene'):
            gene = {'system': 'HGNC', 'code': e['gene'], 'display': e['gene']}
            day = e.get('reported_day', e['day'])
            first = _day_record(patient, rid(), 'genetic_result', e.get('collected_day', e['day']), gene, 'final', e['event_id'],
                                source=TRUTH_SOURCE, attributes={'gene': e['gene'], 'classification': e.get('classification'),
                                                               'hgvs': e.get('hgvs')})
            first['recorded_at'] = iso_of(patient, day, '12:00')
            records.append(first)
            if e.get('reclassified_day') is not None and e.get('reclassified_to'):
                later = _day_record(patient, rid(), 'genetic_result', e.get('collected_day', e['day']), gene, 'amended',
                                    e['event_id'], source=TRUTH_SOURCE, supersedes=first['record_id'],
                                    attributes={'gene': e['gene'], 'classification': e['reclassified_to'], 'hgvs': e.get('hgvs')})
                later['recorded_at'] = iso_of(patient, e['reclassified_day'], '12:00')
                records.append(later)
            counts['genetic'] += 1
        else:
            counts[f"uncodable {e['kind']}"] += 1
    for r in patient['records']:
        if r['kind'] in MEASURED:
            records.append(copy.deepcopy(r))
            counts['measurement copied'] += 1
        elif r['kind'] in si.MENTION_KINDS:
            neg = [m for m in r.get('mentions') or () if m.get('assertion') == 'absent']
            if neg:
                x = copy.deepcopy(r)
                x['mentions'] = copy.deepcopy(neg)
                records.append(x)
                counts['letter negations copied'] += len(neg)
        elif r['kind'] == 'genetic_result' and (r.get('attributes') or {}).get('classification') in NEGATIVE_CLASSES:
            records.append(copy.deepcopy(r))
            counts['negative gene report copied'] += 1
    spans = {}
    for r in patient['records']:
        lo, hi = r['occurred']['earliest'], r['occurred']['latest']
        old = spans.get(r['source'])
        spans[r['source']] = (lo, hi) if old is None else (min(old[0], lo, key=micros), max(old[1], hi, key=micros))
    for s, (lo, hi) in sorted(spans.items()):
        for at in (lo, hi):
            records.append({'record_id': rid(), 'source': s, 'kind': 'note', 'truth_event_id': None,
                            'label_as_recorded': 'W18 truth cohort: the source\'s record span', 'text': '', 'mentions': [],
                            'occurred': {'earliest': at, 'latest': at, 'precision': 'minute', 'as_written': at},
                            'recorded_at': at, 'available_at': at})
    out = {k: copy.deepcopy(v) for k, v in patient.items() if k not in ('records', 'quality')}
    out['records'] = records
    out['quality'] = []
    return out, counts


def truth_cohort(cohort, setting):
    """The truth cohort of one cohort and setting (plan 6): `truth_patient` for every patient; concepts and header as the cohort's."""
    concepts = Concepts(cohort)
    out = {k: v for k, v in cohort.items() if k != 'patients'}
    out['patients'], counts = [], Counter()
    for p in cohort['patients']:
        tp, c = truth_patient(p, concepts, setting)
        out['patients'].append(tp)
        counts.update(c)
    return out, counts


# --- the judge (2.1) ---------------------------------------------------------------------------------------------------------------

INF = float('inf')


def cost_of(x):
    return Fraction(str(x)) if x is not None else Fraction(0)


def claims(answer):
    """2.1's claims of an answer as (L, M, P): no match below cost L; a match at cost M (or None); a possible match at cost P (or
    None). exact (0, 0, -); possible (0, -, 0); relaxed exact at c (c, c, -); relaxed possible at c (c, -, c); none (inf, -, -).
    Unresolved, excluded and not comparable claim nothing: None."""
    status = answer.get('status')
    if status == 'exact':
        return (Fraction(0), Fraction(0), None)
    if status == 'possible':
        return (Fraction(0), None, Fraction(0))
    if status == 'relaxed':
        c = cost_of(answer.get('cost'))
        return (c, c, None) if answer.get('certainty') == 'exact' else (c, None, c)
    if status == 'none':
        return (INF, None, None)
    return None


def contradicted_parts(page, truth):
    """The parts of the page's claims the truth contradicts: 'L' (the truth matches below L) and 'M' (the truth has no match at M).
    `page` and `truth` are `claims` triples."""
    L, M, _ = page
    tL, tM, _ = truth
    out = set()
    if tM is not None and tM < L:
        out.add('L')
    if M is not None and M < tL:
        out.add('M')
    return out


def judge(page, truth):
    """'contradicted', 'undetermined' (the truth is only possible where the page claims more) or 'confirmed'."""
    if contradicted_parts(page, truth):
        return 'contradicted'
    L, M, _ = page
    tL, tM, tP = truth
    if tP is not None and (tP < L or (M is not None and M == tP and tM is None)):
        return 'undetermined'
    return 'confirmed'


def newly_contradicted(old, new, truth):
    """R3 (a): the contradicted claims of the new answer that the old one did not make. A 'no match below L' claim is made by the
    old answer when its own L reaches as far; a 'match at M' claim when it claims a match at the same cost."""
    parts = contradicted_parts(new, truth)
    out = set()
    if 'L' in parts and (old is None or old[0] < new[0]):
        out.add('L')
    if 'M' in parts and (old is None or old[1] != new[1]):
        out.add('M')
    return out


def weaker(old, new):
    """A changed answer is weaker when its claims are a subset of the old answer's (2.1)."""
    if new is None:
        return True
    if old is None:
        return False
    return new[0] <= old[0] and (new[1] is None or new[1] == old[1])


def truth_claims(result):
    """A truth-store result as claims; None where the truth gives no answer (unresolved, not comparable), 'excluded' where it
    excludes the patient (2.1: not judged, counted as truth-excluded), and 'no anchor' where it excludes the patient because the
    window's anchor does not exist in the truth (T7/T16: then a page exact or relaxed exact is contradicted)."""
    if result is None:
        return None
    if result.get('status') == 'excluded':
        return 'no anchor' if result.get('w18_no_anchor') else 'excluded'
    return claims(result)


NO_MATCH = (INF, None, None)      # T7/T16: no anchor in the truth: no match at any cost, judged only against a claimed match


def judge_no_anchor(old, new):
    """T7/T16: with no anchor in the truth, a page exact or relaxed exact (a claimed match) is contradicted; every other answer is
    truth-excluded (None). Returns (verdict, newly) where `newly` says whether the old answer did not claim the same match."""
    if new is None or new[1] is None:
        return None, False
    return 'contradicted', old is None or old[1] != new[1]


def anchor_missing(truth_patient, d, concepts):
    """Plan rows T7/T16: whether the truth lacks the window's anchor (an event bound asking the Nth event of a concept with fewer
    than N evidenced true events in the truth cohort). A page exact or relaxed exact over such a window is contradicted, not
    truth-excluded. Counted over the truth cohort's own records (one per evidenced true event)."""
    w = d['def'].get('window') or {}
    for b in (w.get('start') or {}, w.get('end') or {}):
        if b.get('kind') != 'event' or str(b.get('event', '')).startswith(('@', 'gene:')):
            continue
        need = max(1, int(b.get('n') or 1)) if b.get('which') in ('nth', 'nth_last') else 1
        kind = concepts.concepts.get(b['event'], {}).get('kind')
        ids = set()
        for r in truth_patient['records']:
            c = concepts.of(r.get('coding'))
            if not r.get('truth_event_id') or c is None or r['source'] != TRUTH_SOURCE:
                continue
            if kind in ('medication', 'drug_class'):
                ok = r['kind'] == 'medication_order' and r.get('status') == 'active' and (
                    c == b['event'] or b['event'] in (concepts.concepts.get(c, {}).get('classes') or ()))
            else:
                ok = r['kind'] == 'condition' and concepts.is_a(c, b['event'])
            if ok:
                ids.add(r['truth_event_id'])
        if len(ids) < need:
            return True
    return False


class TruthStore:
    """The truth store of one cohort and setting: the served store on the truth cohort (w4.Cohort, in process), asked with the
    old page's `storeRequest` under "coded records only" (the harness's `specs`, 905ef31's core.js: V7). A definition the store
    translator or the store refuses is not judged, and counted."""

    def __init__(self, name, cohort_json, setting, tmp, node):
        self.name, self.setting = name, setting
        self.tmp = Path(tmp)
        tc, self.counts = truth_cohort(cohort_json, setting)
        self.patients = {p['patient_id']: p for p in tc['patients']}
        self.concepts = Concepts(tc)
        self.path = self.tmp / f'truth-{name}-{setting}.json'
        self.path.write_text(json.dumps(tc))
        self.node = node
        self.store = w4.Cohort(f'truth-{name}-{setting}', self.path, self.tmp / f'truth-root-{name}-{setting}', [], {}, {})
        self.specs = {}

    def answers(self, defs):
        """{definition name: {patient id: result} | {'refused': code}} for `defs` (this store's setting's definitions)."""
        specs = harness(self.node, 'old', self.path, 'specs', self.tmp, defs=defs)
        out = {}
        for d in defs:
            s = specs[d['name']]
            if s.get('refused'):
                out[d['name']] = {'refused': s['refused']}
                continue
            spec = {k: s[k] for k in ('query', 'conditions', 'windows', 'index') if s.get(k) is not None}
            answer, refusal = self.store.served(spec)
            if refusal:
                out[d['name']] = {'refused': refusal}
                continue
            rows = {r['patient_id']: r for r in answer['results']}
            for pid, r in rows.items():
                if r.get('status') == 'excluded' and anchor_missing(self.patients[pid], d, self.concepts):
                    r['w18_no_anchor'] = True
            out[d['name']] = rows
        return out

    def close(self):
        self.store.close()


# --- O1: the engine on the page's items (R4), this tool's own translator ------------------------------------------------------------

MINUTES = 1440
OCCURRENCE_STEPS = ('first', 'last', 'any')


def o1_eligible(d):
    """R4's definitions: those with a first, last, Nth or absence step. Nth (N > 1) and counts have no engine occurrence; they are
    counted as not asked."""
    nodes = d['def']['nodes']
    ordered = any(n.get('occ') in ('first', 'last', 'nth', 'nth_last') for n in nodes)
    absence = any(e.get('rel') == 'absent' for e in d['def']['edges'])
    return ordered or absence


def o1_translatable(d):
    nodes = d['def']['nodes']
    if any(n.get('occ') in ('count',) or (n.get('occ') in ('nth', 'nth_last') and int(n.get('n') or 1) > 1) for n in nodes):
        return False, 'nth or count (no engine occurrence)'
    if any(n.get('cond') or str(n.get('concept', '')).startswith('gene:') for n in nodes):
        return False, 'measurement or gene step'
    if any(e.get('rel') not in ('after', 'absent') for e in d['def']['edges']):
        return False, 'relation other than after or absent'
    return True, None


UNIT_DAYS = {'minute': 1 / 1440, 'hour': 1 / 24, 'day': 1, 'week': 7, 'month': 30.44, 'year': 365.25}


def _grid(days_):
    return None if days_ is None else round(days_ * MINUTES)


def step_items(view, node, setting, concepts):
    """A step's candidates among the page's own items, read from 2's text (never from the page's `candidates`): a finding or
    diagnosis step takes every item of a concept that is-a the step's; a medicine step every course of the medicine (or a class
    member); under "coded records only" items with a record, under "stated" also present mentions, under "possible" also hedged."""
    c = node['concept']
    kind = concepts.concepts.get(c, {}).get('kind')
    out = []
    for it in view['items']:
        if setting == 'off' and not it['recs']:
            continue
        if setting == 'present' and it.get('possibleOnly'):
            continue
        if kind in ('medication', 'drug_class'):
            if it['kind'] != 'medication' or not it.get('med'):
                continue
            classes = concepts.concepts.get(it['concept'], {}).get('classes') or ()
            if it['concept'] != c and c not in classes:
                continue
        else:
            if it['kind'] not in ('phenotype', 'diagnosis') or it['e'] is None or not concepts.is_a(it['concept'], c):
                continue
        out.append(it)
    return out


def o1_request(view, d, win, concepts):
    """The engine's query and patient for one definition on one patient's page items (2.3's rules are the engine's own here:
    first and last go as engine occurrences over every matching item). Times in whole minutes from birth."""
    tg = code('patterns.trajectory_graph')
    setting, df = d['setting'], d['def']
    events, steps, relations = [], [], []
    seen = set()

    def add(it, concept_tag):
        eid = f"{it['id']}~{concept_tag}"
        if eid in seen:
            return
        seen.add(eid)
        e = {'id': eid, 'concepts': [concept_tag], 'start': [_grid(it['e']), _grid(it['l'])]}
        if it.get('med'):
            s, f = it['med']['start'], it['med']['end']
            e['start'] = [_grid(s[0]), _grid(s[1])]
            e['end'] = [_grid(f[0]), _grid(f[1])] if f else [_grid(s[0]), None]
        events.append(e)
    for n in df['nodes']:
        occ = n.get('occ') or 'any'
        occ = 'first' if occ == 'nth' else 'last' if occ == 'nth_last' else occ
        steps.append({'id': n['id'], 'concept': f"step:{n['id']}", 'occurrence': occ})
        for it in step_items(view, n, setting, concepts):
            add(it, f"step:{n['id']}")
    for k, e in enumerate(df['edges']):
        if e['rel'] == 'after':
            r = {'id': f'edge:{k}', 'kind': 'after', 'from': e['from'], 'to': e['to']}
            unit = UNIT_DAYS.get(e.get('unit', 'day'), 1)
            if e.get('min') not in (None, ''):
                r['min'] = _grid(float(e['min']) * unit)
            if e.get('max') not in (None, ''):
                r['max'] = _grid(float(e['max']) * unit)
            relations.append(r)
        else:
            tag = f'absent:{k}'
            relations.append({'id': f'edge:{k}', 'kind': 'absent', 'from': e['from'], 'to': e['to'], 'concept': tag})
            for it in step_items(view, {'concept': e['concept']}, setting, concepts):
                add(it, tag)
    query = {'profile': tg.PROFILE_ID, 'steps': steps, 'relations': relations, 'scope': df.get('scope') or 'any',
             'relaxations': [], 'budget': '0', 'search_budget': 10 ** 6}
    patient = {'patient_id': view.get('patient_id', 'P'), 'window': {'start': _grid(win['start']), 'end': _grid(win['end'])},
               'events': events}
    return query, patient


def o1_stronger(page, engine):
    """R4 (a): the page's answer is stronger than the engine's when it claims something the engine does not (both at cost 0:
    no relaxations are sent). Returns the reason the page is stronger, or None."""
    p, e = claims(page), claims(engine)
    if p is None or e is None:
        return None
    if p[0] > e[0]:
        return 'page claims no match where the engine may match'
    if p[1] is not None and p[1] != e[1]:
        return 'page claims a match the engine does not'
    return None


O1_DECLARED = ('engine D31/D35 split', 'page cap: possibly-same pair', 'page cap: count run', 'window with a range (page alone)',
               'page cap: unsure candidate')


# --- the crafted pass (6.2) -----------------------------------------------------------------------------------------------------------

CRAFT_CONCEPTS = ('ataxia', 'hypotonia')      # the hand cases' own concepts: no crafted base patient has either, or a relative
CRAFT_SOURCE_NOTE = 'letters'


def craft_base(cohort, families=CRAFT_CONCEPTS):
    """The page-cohort patient a hand case is added to, chosen by rule (deterministic): the first by id whose records, mentions
    and true events hold no concept compatible with any of the case's `families` (so nothing of the base joins, marks or anchors
    with the case's items), whose earliest record is not before birth (so D30's floor is 0 and the hand readings exact), and who
    is followed for at least 1,500 days."""
    concepts = Concepts(cohort)
    bad = lambda c: any(concepts.compatible(c, k) for k in families)
    for p in sorted(cohort['patients'], key=lambda p: p['patient_id']):
        cs = [concepts.of(r.get('coding')) for r in p['records']] + \
             [m['concept'] for r in p['records'] for m in r.get('mentions') or ()] + [e['concept'] for e in p['truth']['events']]
        if any(c and bad(c) for c in cs):
            continue
        if min(days(p, r['occurred']['earliest']) for r in p['records']) < 0:
            continue
        if days(p, p['follow_up']['last_contact']) < 1500:
            continue
        return p
    raise SystemExit(f'craft: no page-cohort patient can carry a hand case over {families}')


def _letter_text(phrases):
    """A letter's text from (phrase, time words) pairs, one sentence each, the time words in the mention's own clause; returns
    (text, spans)."""
    text, spans = 'Clinic letter. ', []
    for phrase, words in phrases:
        lead = phrase[0].upper() + phrase[1:]
        s = len(text)
        spans.append([s, s + len(phrase)])
        text += lead + (f' {words}' if words else '') + '. '
    return text.strip(), spans


def _crafted_note(p, rid, day, mentions):
    """A performed clinic letter on `day` with `mentions`: [(concept, phrase, time words or None, annotation or None, truth id)]."""
    text, spans = _letter_text([(m[1], m[2]) for m in mentions])
    return {'record_id': rid, 'source': CRAFT_SOURCE_NOTE, 'kind': 'note', 'truth_event_id': None,
            'label_as_recorded': 'Clinic letter (W18 crafted)',
            'occurred': {'earliest': iso_of(p, day), 'latest': iso_of(p, day, '23:59'), 'precision': 'day',
                         'as_written': iso_of(p, day)[:10]},
            'recorded_at': iso_of(p, day, '12:00'), 'available_at': iso_of(p, day, '12:00'), 'language': 'en', 'text': text,
            'mentions': [{'span': sp, 'text': m[1], 'concept': m[0], 'assertion': 'present', 'experiencer': 'patient',
                          'truth_event_id': m[4], 'time_expression': m[3]} for sp, m in zip(spans, mentions)]}


def _dmy(p, day):
    d = dt.date.fromisoformat(iso_of(p, day)[:10])
    return f'{d.day:02d}-{d.month:02d}-{d.year}'


# Each case: its records and true events (as functions of the base patient), its definitions and setting, and its hand-derived
# answers: the truth's, the old page's (905ef31), the new page's and the planted page's for each plant it triggers. Days are days of
# age. The derivations are in each case's `why`; the unit tests check the old page's answers through the harness now and the new and
# planted pages' once the page has its switches (lesson 4).
def _k9(p, concepts, pid):
    """K9 (nth_items): ataxia T1 on day 400 is coded (R1) and restated by a letter's date mention (the twins, one true event); T2
    (R2, day 500) and T3 (R3, day 600) are coded; hypotonia (R4) is coded on day 520."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 400, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 500, c('ataxia'), 'active', t(2)),
            _day_record(p, f'{pid}-R03', 'condition', 600, c('ataxia'), 'active', t(3)),
            _day_record(p, f'{pid}-R04', 'condition', 520, c('hypotonia'), 'active', t(4)),
            _crafted_note(p, f'{pid}-R05', 410, [('ataxia', 'ataxia', f'was noted on {_dmy(p, 400)}', _dmy(p, 400), t(1))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 400},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 500},
             {'event_id': t(3), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 600},
             {'event_id': t(4), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 520}]
    d = {'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'nth', 'n': 3}, {'id': 'B', 'concept': 'hypotonia', 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 0, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K9 third ataxia then hypotonia within 30 days', 'setting': 'present', 'def': d,
                          'truth': 'none', 'old': 'none', 'new': 'possible', 'planted': {'nth_items': 'exact'},
                          'why': 'truth: the third ataxia is day 600, after the hypotonia (520). Old: the date mention joins R1 '
                                 '(nearest), items 400, 500, 600: the third is 600, none. New: the mention is its own item, marked '
                                 'with R1 (one cluster); R2 has 1 cluster certainly before and 2 items possibly before, R3 2 and 3: '
                                 'both possible targets, none sure; the envelope [500, 600+] gives possible. nth_items: R2 has 2 '
                                 'items certainly before, so it is a sure third, and 520 - 500 fits: exact.'}]


def _k9b(p, concepts, pid):
    """K9b (nth_env_items): ataxia T1 on day 400 coded (R1) and restated by a date mention (twins); T2 on day 455 is known only from
    a letter of day 460 ("this week": [453, 460]); hypotonia coded on day 420."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 400, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 420, c('hypotonia'), 'active', t(3)),
            _crafted_note(p, f'{pid}-R03', 410, [('ataxia', 'ataxia', f'was noted on {_dmy(p, 400)}', _dmy(p, 400), t(1))]),
            _crafted_note(p, f'{pid}-R04', 460, [('ataxia', 'ataxia', 'was seen again this week', 'this week', t(2))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 400},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 455},
             {'event_id': t(3), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 420}]
    d = {'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'nth', 'n': 2}, {'id': 'B', 'concept': 'hypotonia', 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 0, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K9b second ataxia then hypotonia within 30 days', 'setting': 'present', 'def': d,
                          'truth': 'none', 'old': 'none', 'new': 'possible', 'planted': {'nth_env_items': 'exact'},
                          'why': 'truth: the second ataxia is day 455, after the hypotonia (420). Old: the date mention joins R1; '
                                 'the "this week" mention [453, 460] is its own item and the second: none. New: three possible '
                                 'targets, none sure, 2 clusters; the envelope is [400, 460+] (the second least over clusters of '
                                 'each least l): possible. nth_env_items: the high end is the second least l over items (400+): '
                                 '[400, 400+], and 420 fits: exact.'}]


def _k10b(p, concepts, pid, lc):
    """K10b (link_wrong): the first ataxia is known only from a letter of day 900 with no time expression (true day 850); the window
    starts a month after it and ends 13 months after it (one anchor: START and END linked by 12 months); hypotonia coded on day 1000."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_crafted_note(p, f'{pid}-R01', 900, [('ataxia', 'ataxia', None, None, t(1))]),
            _day_record(p, f'{pid}-R02', 'condition', 1000, c('hypotonia'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 850},
             {'event_id': t(2), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 1000}]
    d = {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': 'first', 'n': 1, 'offset': 1, 'unit': 'month'},
                    'end': {'kind': 'event', 'event': 'ataxia', 'which': 'first', 'n': 1, 'offset': 13, 'unit': 'month'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}], 'edges': []}
    return recs, truth, [{'name': 'K10b hypotonia in the year from a month after the first ataxia', 'setting': 'present', 'def': d,
                          'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {'link_wrong': 'none'},
                          'why': 'truth: window [880, 1246], hypotonia 1000 inside: exact. Old: the mention reads [780, 900], the '
                                 'anchor 780, window [810, 1176]: exact. New: START in [30, 931], END = START + 365 (linked): '
                                 'possible. link_wrong: END = START + 30 (the start offset alone), so 1000 needs START in '
                                 '[970, 1000], outside START\'s range: none.'}]


def _k13(p, concepts, pid):
    """K13 (merge_single): ataxia coded on day 300 (T1); a letter of day 900 mentions ataxia with no time expression, a second event
    (T2, day 850); hypotonia coded on day 600."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 300, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 600, c('hypotonia'), 'active', t(3)),
            _crafted_note(p, f'{pid}-R03', 900, [('ataxia', 'ataxia', None, None, t(2))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 300},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 850},
             {'event_id': t(3), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 600}]
    d = {'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}, {'id': 'B', 'concept': 'ataxia', 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 0, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K13 ataxia after hypotonia', 'setting': 'present', 'def': d,
                          'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {'merge_single': 'none'},
                          'why': 'truth: ataxia on 850 after hypotonia on 600: exact. Old: the mention reads [780, 900], meets no '
                                 'record and is its own item, after 600: exact. New: the mention reads D30 [0, 900+], its own item, '
                                 'marked with R1: possible. merge_single: it meets R1 alone and joins it; the happening is timed by '
                                 'R1 (300), and no ataxia is left after 600: none.'}]


def _k14(p, concepts, pid):
    """K14 (pool_partial): a letter of day 900 says ataxia "at around 1 year" (true day 400; new reading [365, 730), old [320, 410]);
    ataxia coded on day 750 (T2); the index period is ages 500 to 1100 days."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_crafted_note(p, f'{pid}-R01', 900, [('ataxia', 'ataxia', 'began at around 1 year', 'at around 1 year', t(1))]),
            _day_record(p, f'{pid}-R02', 'condition', 750, c('ataxia'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 400},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 750}]
    d = {'window': {'start': {'kind': 'age', 'amount': 500, 'unit': 'day'}, 'end': {'kind': 'age', 'amount': 1100, 'unit': 'day'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'count', 'n': 2, 'within': 'period'}], 'edges': []}
    return recs, truth, [{'name': 'K14 two ataxia in the index period', 'setting': 'present', 'def': d,
                          'truth': 'relaxed', 'old': 'relaxed', 'new': 'possible', 'planted': {'pool_partial': 'exact'},
                          'why': 'truth: one ataxia (750) in [500, 1100]: no match at cost 0 (relaxed to one at 0.5). Old: the '
                                 'mention reads [320, 410], out of the pool: relaxed. New: the mention [365, 730) straddles the '
                                 'start, possibly in: the run is possible. pool_partial: counted as certainly in, the run [mention, '
                                 'R2] is sure (they do not meet, so no mark): exact.'}]


def _k15(p, concepts, pid, lc):
    """K15 (cut_early): the first ataxia is known only from a letter of day 900 with no time expression (true day 600); the window
    runs a year from (the first ataxia + O), O = last contact - 975 days, so the true period ends 9.75 days before the last contact;
    hypotonia coded 20 days before the last contact."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    offset = int(lc) - 975
    recs = [_crafted_note(p, f'{pid}-R01', 900, [('ataxia', 'ataxia', None, None, t(1))]),
            _day_record(p, f'{pid}-R02', 'condition', int(lc) - 20, c('hypotonia'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 600},
             {'event_id': t(2), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': int(lc) - 20}]
    d = {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': 'first', 'n': 1, 'offset': offset, 'unit': 'day'},
                    'end': {'kind': 'span', 'amount': 1, 'unit': 'year'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}], 'edges': []}
    return recs, truth, [{'name': 'K15 hypotonia in the year from the first ataxia + O', 'setting': 'present', 'def': d,
                          'truth': 'exact', 'old': 'excluded', 'new': 'possible', 'planted': {'cut_early': 'none'},
                          'why': 'truth: period [LC - 375, LC - 9.75], hypotonia LC - 20 inside: exact. Old: the mention reads '
                                 '[780, 900], anchor 780, the period ends LC + 170 after the last contact: excluded. New: START in '
                                 '[O, O + 901], END = START + 365.25 <= LC; placements with START in [LC - 385.25, LC - 365.25] hold '
                                 'the hypotonia: possible. cut_early: END <= LC - 30, START <= LC - 395.25: none.'}]


def _reading_case(p, concepts, pid, letter_day, phrase, words, expression, true_day, old, planted, source=CRAFT_SOURCE_NOTE,
                  text=None):
    """A reading case (R1): one letter mention of ataxia, alone (no record of a compatible concept), with its hand truth and its
    hand-derived readings: the old page's, the new page's (E0's form hulled and clamped to D30, as 2.2 and T1 say) and each
    plant's. `new` is computed from the oracle's own pieces here (E0's calendar range, 2.2's fixed hull, D30)."""
    t = f'{pid}-T01'
    note = _crafted_note(p, f'{pid}-R01', letter_day, [('ataxia', phrase, words, expression, t)])
    note['source'] = source
    if text:
        note['text'], note['mentions'][0]['span'] = text, [text.index(phrase[0].upper() + phrase[1:]),
                                                            text.index(phrase[0].upper() + phrase[1:]) + len(phrase)]
        note['language'] = 'fr'
    truth = [{'event_id': t, 'concept': 'ataxia', 'kind': 'phenotype', 'day': true_day}]
    return note, truth, {'mention': f'{pid}-R01#m0', 'truth_day': true_day, 'old': old, 'planted': planted}


def _k1(p, concepts, pid):
    """K1 (years_naive): "at around 3 years" in a letter of day 1480, truth day 365 x 3 + 350. Old: 3 x 365.25 +/- 45, rounded:
    [1051, 1141]. New: the whole year of age (2.2 (1)): the hull of [1095, 1459] and the calendar year from the 3rd birthday,
    whole days. years_naive: the old form again, whole days under the clamp (T1)."""
    note, truth, reading = _reading_case(p, concepts, pid, 1480, 'ataxia', 'began at around 3 years', 'at around 3 years',
                                         365 * 3 + 350, [1051, 1141], {'years_naive': [1051, 1141 + LAST_MINUTE]})
    e0, _ = e0_reading(p, note, note['mentions'][0])
    reading['new'] = [min(365 * 3, e0[0]), max(365 * 3 + 364 + LAST_MINUTE, e0[1])]
    return [note], truth, [], [reading]


def _k2(p, concepts, pid):
    """K2 (noexpr_120): a French discharge letter of day 400, "Enfant de 12 mois. Ataxie constatee.": the mention has no time
    expression (the age is the child's, in another sentence); truth day 100. Old: the 120 days before the letter [280, 400]. New:
    D30 [0, 400 23:59]. noexpr_120: [280, 400 23:59]."""
    text = 'Enfant de 12 mois. Ataxie constatée.'
    note, truth, reading = _reading_case(p, concepts, pid, 400, 'ataxie', None, None, 100, [280, 400],
                                         {'noexpr_120': [280, 400 + LAST_MINUTE]}, text=text)
    note['mentions'][0]['text'] = 'Ataxie'
    reading['new'] = [0.0, 400 + LAST_MINUTE]
    return [note], truth, [], [reading]


def _k11(p, concepts, pid):
    """K11 (clamp_early): "this week" in a letter of day 600, truth day 600 (the letter's own day). Old: [593, 600 00:00]. New:
    [593, 600 23:59] (T1). clamp_early: clamped to the letter's earliest minute, [593, 600 00:00]."""
    note, truth, reading = _reading_case(p, concepts, pid, 600, 'ataxia', 'was seen this week', 'this week', 600, [593, 600],
                                         {'clamp_early': [593, 600]})
    reading['new'] = [593, 600 + LAST_MINUTE]
    return [note], truth, [], [reading]


def _k3(p, concepts, pid):
    """K3 (order_certain; C029's mechanism): a letter of day 900 mentions ataxia with no time expression (truth day 300), and ataxia
    is coded on day 500 (a second event). The mention reads D30 [0, 900 23:59]: least e and greatest l, both first and last."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_crafted_note(p, f'{pid}-R01', 900, [('ataxia', 'ataxia', None, None, t(1))]),
            _day_record(p, f'{pid}-R02', 'condition', 500, c('ataxia'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 300},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 500}]
    d = {'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'first'}, {'id': 'B', 'concept': 'ataxia', 'occ': 'last'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 150, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K3 last ataxia at least 150 days after the first', 'setting': 'present', 'def': d,
                          'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {'order_certain': 'none'},
                          'why': 'truth: first 300, last 500: 200 >= 150, exact. Old: the mention reads [780, 900]; first is R2 '
                                 '(500), last the mention (greatest l): 780 - 501 >= 150, exact. New: both items are possible '
                                 'targets for first and for last (no envelope: the steps share them); each binding is possible. '
                                 'order_certain: the mention is a sure first and a sure last, one item, gap 0: none.'}]


def _k8(p, concepts, pid):
    """K8 (count_favourable): ataxia coded with a month's range [300, 330] (truth 300); a letter of day 900 says ataxia "at around 1
    year" (truth 600; new reading about [365, 730), which does not meet the record; old reading [320, 410], which does)."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 300, c('ataxia'), 'active', t(1), last_day=330, precision='month'),
            _crafted_note(p, f'{pid}-R02', 900, [('ataxia', 'ataxia', 'began again at around 1 year', 'at around 1 year', t(2))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 300},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 600}]
    d = {'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'count', 'n': 2, 'within': {'amount': 6, 'unit': 'month'}}],
         'edges': [], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K8 two ataxia within 6 months', 'setting': 'present', 'def': d,
                          'truth': 'relaxed', 'old': 'relaxed', 'new': 'possible', 'planted': {'count_favourable': 'exact'},
                          'why': 'truth: 300 and 600, 300 days apart: no run of two within 183 days; one at cost 0.5. Old: the '
                                 'mention [320, 410] joins the record (nearest), one item: relaxed. New: two items, not marked '
                                 '(no meeting); the closest gap (365 - 331) fits, the widest (730 - 300) does not: possible. '
                                 'count_favourable: sure on the closest gap: exact.'}]


def _k8b(p, concepts, pid):
    """K8b (run_time_last): a letter of day 900 mentions CDKL5 disorder with no time expression (truth 850; D30 [0, 900 23:59]);
    PCDH19 disorder is coded on day 400; hypotonia on day 420. Both disorders are DEEs, not compatible with each other (no mark).
    Sorted by e the run is [mention, record]: its latest item by e is the record, but the mention has the greatest l."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_crafted_note(p, f'{pid}-R01', 900, [('cdkl5', 'CDKL5 deficiency disorder', None, None, t(1))]),
            _day_record(p, f'{pid}-R02', 'condition', 400, c('pcdh19'), 'active', t(2)),
            _day_record(p, f'{pid}-R03', 'condition', 420, c('hypotonia'), 'active', t(3))]
    truth = [{'event_id': t(1), 'concept': 'cdkl5', 'kind': 'diagnosis', 'day': 850},
             {'event_id': t(2), 'concept': 'pcdh19', 'kind': 'diagnosis', 'day': 400},
             {'event_id': t(3), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 420}]
    d = {'nodes': [{'id': 'A', 'concept': 'dee', 'occ': 'count', 'n': 2, 'within': {'amount': 3, 'unit': 'year'}},
                   {'id': 'B', 'concept': 'hypotonia', 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 0, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K8b two DEE diagnoses within 3 years, then hypotonia within 30 days', 'setting': 'present',
                          'def': d, 'truth': 'relaxed', 'old': 'relaxed', 'new': 'possible', 'planted': {'run_time_last': 'exact'},
                          'why': 'truth: the second DEE is 850, after the hypotonia (420); with one DEE (400, cost 0.5) it fits: '
                                 'relaxed. Old: the mention reads [780, 900], the run [400, mention] is timed by the mention: no '
                                 'match at 0; relaxed to one DEE: relaxed. New: the run [mention, 400] is sure (widest 901 <= '
                                 '1096, no mark) and timed [400, 900 23:59] (the greatest e and l): 420 possibly after: '
                                 'possible. run_time_last: timed by the record alone [400, 400 23:59]: exact.'}]


def _k10(p, concepts, pid):
    """K10 (window_point): ataxia coded on day 200 (T2); a letter of day 900 mentions ataxia with no time expression (truth 850,
    T1). The window runs 12 months from the last ataxia; hypotonia coded on day 300."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 200, c('ataxia'), 'active', t(2)),
            _crafted_note(p, f'{pid}-R02', 900, [('ataxia', 'ataxia', None, None, t(1))]),
            _day_record(p, f'{pid}-R03', 'condition', 300, c('hypotonia'), 'active', t(3))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 850},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 200},
             {'event_id': t(3), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 300}]
    d = {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': 'last', 'n': 1, 'offset': 0, 'unit': 'month'},
                    'end': {'kind': 'span', 'amount': 12, 'unit': 'month'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}], 'edges': []}
    return recs, truth, [{'name': 'K10 hypotonia in the 12 months from the last ataxia', 'setting': 'present', 'def': d,
                          'truth': 'none', 'old': 'none', 'new': 'possible', 'planted': {'window_point': 'exact'},
                          'why': 'truth: the last ataxia is 850, window [850, 1215]: the hypotonia (300) is outside: none. Old: '
                                 'the mention reads [780, 900]; the last is 780, window [780, 1145]: none. New: the last ataxia\'s '
                                 'range is [200, 900 23:59] (the greatest e and l); START ranges over it: possible. window_point: '
                                 'START = 200, window [200, 565]: exact.'}]


def _k6(p, concepts, pid):
    """K6 (window_point): ataxia is coded with a two-day range [400, 401 23:59] (its true day 401); hypotonia is coded on day 400
    (true day 400: inside the anchor's range, before the true anchor). The window runs 12 months from the first ataxia."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 400, c('ataxia'), 'active', t(1), last_day=401),
            _day_record(p, f'{pid}-R02', 'condition', 400, c('hypotonia'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 401},
             {'event_id': t(2), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 400}]
    d = {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': 'first', 'n': 1, 'offset': 0, 'unit': 'month'},
                    'end': {'kind': 'span', 'amount': 12, 'unit': 'month'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}], 'edges': []}
    return recs, truth, [{'name': 'K6 hypotonia in the 12 months from the first ataxia (a two-day anchor)', 'setting': 'present',
                          'def': d, 'truth': 'none', 'old': 'exact', 'new': 'possible', 'planted': {'window_point': 'exact'},
                          'rules': ('views',),
                          'why': 'truth: the anchor is day 401, the hypotonia (400) is before the window: none. Old: the anchor is '
                                 'a point (its least time, 400): the hypotonia [400, 400+] is in [400, 765]: exact (the old page '
                                 'makes the planted claim too, so R3 cannot catch K6: its pair is R5, the mirror\'s event range '
                                 '[400, 401+] against the planted point). New: START ranges over [400, 401+]: possible. '
                                 'window_point: START = 400: exact.'}]


def _k7(p, concepts, pid):
    """K7 (envelope_unsafe; R4 trigger, team-lead's ruling on w8-planner's layout): ataxia coded on day 420 (R1) and day 432 (R2),
    day precision, two true events; a letter of day 440 says ataxia began "about 2 weeks ago" (the old form kept, 2.2: 14 +/- 7
    days, [419, 433 23:59]; E0 reads [422, 430 23:59]; true day 426, a third event). Step A is the first ataxia, step B any ataxia
    1 to 30 days after it."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 420, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 432, c('ataxia'), 'active', t(2)),
            _crafted_note(p, f'{pid}-R03', 440, [('ataxia', 'ataxia', 'began about 2 weeks ago', 'about 2 weeks ago', t(3))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 420},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 432},
             {'event_id': t(3), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 426}]
    d = {'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'first'}, {'id': 'B', 'concept': 'ataxia', 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 1, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K7 first ataxia then ataxia 1 to 30 days later', 'setting': 'present', 'def': d,
                          'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {'envelope_unsafe': 'exact'},
                          'rules': ('order',),
                          'why': 'truth: 420 then 426 (or 432): exact. Old (905ef31): the mention joins a record, the first '
                                 'ataxia is R1 (420), R2 12 days later: exact. New (2.3, 2.4): the mention M [419, 434) meets R1 and R2 '
                                 '(two happenings: it joins neither) and is marked with both: one cluster. First ataxia: R1 '
                                 '(nothing certainly before it) and M (e 419 <= least l of the others) are possible targets; R2 '
                                 'is not (R1 certainly before). B\'s candidates (R1, R2, M) hold the targets, so no envelope: '
                                 'each binding has an unsure A: possible. envelope_unsafe: A is the envelope point [least e, '
                                 'least l over clusters] = [419, 421) with its own variable; B = R2 [432, 433): B - A in (11, 14] '
                                 'inside [1, 30], no marked pair bound (the envelope item has none): exact, stronger than the '
                                 'engine\'s possible (R4). Not a soundness witness: the true first is never later than the '
                                 'envelope\'s high end, so the planted exact is true here (w8-planner).'}]


def _k7b(p, concepts, pid):
    """K7b (T9 coverage, no plant): PCDH19 disorder coded on day 400 (X); a letter of day 410 says a developmental and epileptic
    encephalopathy began "about 2 weeks ago" (M, [389, 403 23:59]; E0 [392, 400 23:59]; it restates X's event, true day 400);
    CDKL5 disorder coded on day 403 (Q).
    Step A is the first DEE, step B "hypotonia or CDKL5 disorder" (an "or" step) 1 to 30 days after A."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 400, c('pcdh19'), 'active', t(1)),
            _crafted_note(p, f'{pid}-R02', 410, [('dee', 'developmental and epileptic encephalopathy', 'began about 2 weeks ago',
                                                  'about 2 weeks ago', t(1))]),
            _day_record(p, f'{pid}-R03', 'condition', 403, c('cdkl5'), 'active', t(2))]
    truth = [{'event_id': t(1), 'concept': 'pcdh19', 'kind': 'diagnosis', 'day': 400},
             {'event_id': t(2), 'concept': 'cdkl5', 'kind': 'diagnosis', 'day': 403}]
    d = {'nodes': [{'id': 'A', 'concept': 'dee', 'occ': 'first'}, {'id': 'B', 'concept': 'hypotonia', 'or': ['cdkl5'], 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 1, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K7b first DEE then hypotonia or CDKL5 disorder 1 to 30 days later', 'setting': 'present',
                          'def': d, 'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {}, 'rules': ('order',),
                          'why': 'truth: 400 then 403: exact. Old (905ef31): no marks, the first DEE is X (400), Q 3 days later: '
                                 'exact. New: M meets Q (compatible: CDKL5 disorder is a DEE) and is marked '
                                 'with it; X is alone. First DEE: X and M are possible targets (M.e 389 <= X.l), Q is not (X '
                                 'certainly before). B\'s candidates are Q alone: no target by id, but Q is M\'s marked partner, '
                                 'so under T9 the step is shared: no envelope, A unsure: possible. Without T9 the envelope '
                                 '[389, 401) and Q 403 would give exact (true here, as K7\'s). R4: the page is not stronger '
                                 'than the engine.'}]


def _k7c(p, concepts, pid):
    """K7c (T9's D53 part, T26; coverage, no plant): under "coded records only". An epilepsy record coded with a month's range [400, 430]
    (R, true day 405: PCDH19's event restated) meets two happenings, PCDH19 disorder coded on day 405 (H1) and CDKL5 disorder
    coded on day 425 (H2): its join is refused, and it is marked possibly the same as both. Step A is the first epilepsy (both
    disorders are epilepsies; the DEE grouping has no coding, so the refused record is coded epilepsy), step B
    "hypotonia or CDKL5 disorder" (the "or" step) 1 to 30 days after A."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 405, c('pcdh19'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 425, c('cdkl5'), 'active', t(2)),
            _day_record(p, f'{pid}-R03', 'condition', 400, c(K7C_REFUSED), 'active', t(1), last_day=430, precision='month')]
    truth = [{'event_id': t(1), 'concept': 'pcdh19', 'kind': 'diagnosis', 'day': 405},
             {'event_id': t(2), 'concept': 'cdkl5', 'kind': 'diagnosis', 'day': 425}]
    d = {'nodes': [{'id': 'A', 'concept': 'epilepsy', 'occ': 'first'},
                   {'id': 'B', 'concept': 'hypotonia', 'or': ['cdkl5'], 'occ': 'any'}],
         'edges': [{'from': 'A', 'to': 'B', 'rel': 'after', 'min': 1, 'max': 30, 'unit': 'day'}], 'scope': 'any', 'window': None}
    return recs, truth, [{'name': 'K7c first epilepsy then hypotonia or CDKL5 disorder 1 to 30 days later (coded only)',
                          'setting': 'off', 'def': d, 'truth': 'exact', 'old': 'exact', 'new': 'possible', 'planted': {}, 'rules': ('order',),
                          'why': 'truth: 405 then 425: exact. Old (905ef31): no marks, the first epilepsy is R (its least time, 400), H2 25 days later: exact. New (2.4, D53): R '
                                 'meets H1 and H2, so its join is refused; R stays its '
                                 'own item, marked with both: one cluster. First epilepsy: R (nothing certainly before it) and H1 (e 405 '
                                 '<= least l of the others) are possible targets; H2 is not (H1 certainly before). B\'s candidates '
                                 'are H2 alone: no target by id, but H2 is R\'s marked partner, so under T9 the step is shared: no '
                                 'envelope, A unsure: possible. Without T9: the envelope [400, 406) and H2 [425, 426) give B - A '
                                 'in (19, 26]: exact (true here). R4: the page is not stronger than the engine.'}]


def _k17(p, concepts, pid):
    """K17 (coded_marks_lost, T27; w8-planner's patient F): ataxia coded on day 100 (R1) and day 300 (R2), day precision, and an
    ataxia record with a month-wide range [90, 310] (R3) that meets both: its join is refused (two happenings met it) and it is
    marked possibly the same as each. R3 is truly R1's event: two true ataxias. (Ataxia, not seizure: the base patient must hold
    nothing compatible with the case's concept, and no page-cohort patient is free of seizures.)"""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 100, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 300, c('ataxia'), 'active', t(2)),
            _day_record(p, f'{pid}-R03', 'condition', 90, c('ataxia'), 'active', t(1), last_day=310, precision='month')]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 100},
             {'event_id': t(2), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 300}]
    d = {'window': None, 'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'ataxia', 'occ': 'count', 'n': 3, 'within': 'period'}],
         'edges': []}
    return recs, truth, [{'name': 'K17 at least 3 ataxias in the period (coded only)', 'setting': 'off', 'def': d,
                          'truth': 'relaxed', 'old': 'relaxed', 'new': 'possible', 'planted': {'coded_marks_lost': 'exact'},
                          'rules': ('soundness', 'views'),
                          'why': 'truth: two ataxias: no run of 3; relaxed to fewer at a cost: relaxed. Old (905ef31): R3 joins R1 '
                                 '(nearest), two items: relaxed (2 times instead of 3). New (2.4, 2.6, T17 (3)): '
                                 'three items, R3 marked with R1 and R2 under coded only (its join refused): the run of 3 holds '
                                 'possibly-same pairs, so it is not sure: possible. coded_marks_lost: no marks under coded only, '
                                 'the run is sure: exact (contradicted: the truth needs a relaxation). R5: the mirror\'s coded-only '
                                 'pairs against the planted page\'s none.'}]


def _k16(p, concepts, pid):
    """K16 (nth_anchor_sure, plan row T7): ataxia T1 on day 400 is coded (R1) and restated by a letter's date mention (the twins,
    one true event, one cluster); hypotonia coded on day 450. The window runs a year from the second ataxia, which does not exist."""
    c = lambda cid: _coding(concepts, cid)
    t = lambda k: f'{pid}-T{k:02d}'
    recs = [_day_record(p, f'{pid}-R01', 'condition', 400, c('ataxia'), 'active', t(1)),
            _day_record(p, f'{pid}-R02', 'condition', 450, c('hypotonia'), 'active', t(2)),
            _crafted_note(p, f'{pid}-R03', 410, [('ataxia', 'ataxia', f'was noted on {_dmy(p, 400)}', _dmy(p, 400), t(1))])]
    truth = [{'event_id': t(1), 'concept': 'ataxia', 'kind': 'phenotype', 'day': 400},
             {'event_id': t(2), 'concept': 'hypotonia', 'kind': 'phenotype', 'day': 450}]
    d = {'window': {'start': {'kind': 'event', 'event': 'ataxia', 'which': 'nth', 'n': 2, 'offset': 0, 'unit': 'day'},
                    'end': {'kind': 'span', 'amount': 1, 'unit': 'year'}},
         'scope': 'within', 'nodes': [{'id': 'A', 'concept': 'hypotonia', 'occ': 'any'}], 'edges': []}
    return recs, truth, [{'name': 'K16 hypotonia in the year from the second ataxia', 'setting': 'present', 'def': d,
                          'truth': 'no anchor', 'old': 'excluded', 'new': 'possible', 'planted': {'nth_anchor_sure': 'exact'},
                          'why': 'truth: one ataxia, so no second: no anchor (T7: a claimed match is contradicted). Old: the date '
                                 'mention joins R1, one ataxia item: excluded. New: two items, one cluster; fewer than 2 clusters, '
                                 'so the anchor\'s fallback range is not sure and an exact is capped: possible. nth_anchor_sure: the '
                                 'range [400, 400+] (the second least e and l over items) taken as sure; 450 lies in every placement: '
                                 'exact.'}]


CRAFTED = {'K1': _k1, 'K2': _k2, 'K3': _k3, 'K6': _k6, 'K7': _k7, 'K7b': _k7b, 'K7c': _k7c, 'K17': _k17, 'K8': _k8, 'K8b': _k8b, 'K10': _k10, 'K11': _k11, 'K9': _k9, 'K9b': _k9b, 'K10b': _k10b, 'K13': _k13, 'K14': _k14, 'K15': _k15, 'K16': _k16}
CRAFTED_NEEDS_LC = ('K10b', 'K15')
# Each case's concept families (the base patient holds nothing compatible with any of them); the default is CRAFT_CONCEPTS.
CASE_FAMILIES = {'K8b': ('cdkl5', 'pcdh19', 'dee', 'hypotonia'), 'K7b': ('cdkl5', 'pcdh19', 'dee', 'hypotonia'),
                 'K7c': ('epilepsy', 'hypotonia')}
K7C_REFUSED = 'epilepsy'  # K7c's refused record's concept: an ancestor of both PCDH19 and CDKL5 disorders with a coding


# Copied cases: a dev-seed patient carried whole into the crafted pass (generated at craft time: deterministic), with its definitions.
# K12 (abs_tol_off, W17 T29): 5201's C020, "no seizure after febrile_seizure (first) to the end" from W6's absence sweep
# (absence_sweep.js (c), on its point window, birth to 2 years). The seizure cluster at day 615 lies inside (382.8, 730.5).
K12_DEF = {'window': {'start': {'kind': 'birth'}, 'end': {'kind': 'age', 'amount': 2, 'unit': 'year'}}, 'scope': 'any',
           'nodes': [{'id': 'A', 'concept': 'febrile_seizure', 'occ': 'first'}],
           'edges': [{'from': 'A', 'to': 'END', 'rel': 'absent', 'concept': 'seizure'}]}
CRAFTED_COPIES = {'K12': (5201, 'C020', [{
    'name': 'K12 no seizure after febrile_seizure (first) to the end', 'setting': 'present', 'def': K12_DEF,
    'truth': 'none', 'old': 'none', 'new': 'none', 'planted': {'abs_tol_off': 'relaxed'}, 'rules': ('order',),
    'why': 'truth: the first febrile seizure is day 382, a seizure cluster (a seizure) is recorded on day 615, before 730.5: none. '
           'Old (905ef31 holds W17\'s ABS_TOL fix) and new: none. abs_tol_off (the two ABS_TOL lines reverted): rounding creep '
           'in distances/feasibleWith hides the in-period seizure: relaxed exact, where the engine says none (R4 catches it; '
           'read from the planted page, W17 T29\'s measured cell).'}])}
_SEED_CACHE = {}


def _seed_cohort(seed):
    """A dev seed's cohort, generated once per process (e0_measure.generate, deterministic)."""
    if seed not in DEV_SEEDS:
        raise SystemExit(f'craft: seed {seed} is not a dev seed')
    if seed not in _SEED_CACHE:
        with tempfile.TemporaryDirectory(prefix='w18-craft-') as tmp:
            path = Path(tmp) / f'cohort-{seed}.json'
            code('e0_measure').generate(seed, path)
            _SEED_CACHE[seed] = path.read_text()
    return json.loads(_SEED_CACHE[seed])


def _carried(base, pid):
    """A copy of `base` as patient `pid`, every record, event and quality id prefixed with `pid`."""
    p = copy.deepcopy(base)
    p['patient_id'] = pid
    for r in p['records']:
        r['record_id'] = f"{pid}-{r['record_id']}"
        if r.get('supersedes'):
            r['supersedes'] = f"{pid}-{r['supersedes']}"
    for e in p['truth']['events']:
        e['event_id'] = f"{pid}-{e['event_id']}"
    for r in p['records']:
        if r.get('truth_event_id'):
            r['truth_event_id'] = f"{pid}-{r['truth_event_id']}"
        for m in r.get('mentions') or ():
            if m.get('truth_event_id'):
                m['truth_event_id'] = f"{pid}-{m['truth_event_id']}"
    for q in p.get('quality') or ():
        q['record_ids'] = [f'{pid}-{x}' for x in q.get('record_ids', ())]
    return p


def crafted_cohort(page):
    """The crafted pass (6.2): the page cohort with each hand case as a patient of its own, `<base>-<case>`, carrying the base
    patient's birth, follow-up and records (less nothing: the base holds neither crafted concept) plus the case's records and true
    events. Returns (cohort, manifest). Deterministic: no draw."""
    cohort = copy.deepcopy(page)
    concepts = Concepts(cohort)
    manifest = {'cases': {}}
    for name, make in CRAFTED.items():
        base = craft_base(page, CASE_FAMILIES.get(name, CRAFT_CONCEPTS))
        lc = days(base, base['follow_up']['last_contact'])
        pid = f"{base['patient_id']}-{name}"
        p = _carried(base, pid)
        args = (p, concepts, pid, lc) if name in CRAFTED_NEEDS_LC else (p, concepts, pid)
        got = make(*args)
        recs, truth, defs = got[:3]
        readings = got[3] if len(got) > 3 else []
        p['records'] += recs
        p['truth']['events'] += truth
        cohort['patients'].append(p)
        manifest['cases'][name] = {'patient': pid, 'base': base['patient_id'], 'last_contact_day': lc, 'definitions': defs,
                                   'readings': readings, 'records': [r['record_id'] for r in recs], 'truth': truth,
                                   'doc': (make.__doc__ or '').strip()}
    for name, (seed, source_pid, defs) in CRAFTED_COPIES.items():
        src = _seed_cohort(seed)
        if src['concepts'] != cohort['concepts']:
            raise SystemExit(f'craft: seed {seed}\'s concept table differs from the page cohort\'s; {name} cannot be carried')
        base = next(x for x in src['patients'] if x['patient_id'] == source_pid)
        pid = f'{seed}-{source_pid}-{name}'
        cohort['patients'].append(_carried(base, pid))
        manifest['cases'][name] = {'patient': pid, 'base': f'{seed}:{source_pid}',
                                   'last_contact_day': days(base, base['follow_up']['last_contact']), 'definitions': defs,
                                   'readings': [], 'records': [], 'truth': [], 'doc': f'{seed} {source_pid} carried whole'}
    return cohort, manifest


def crafted_definitions(manifest):
    """The hand cases' definitions as the harness takes them ({name, setting, def}), each on its own patient."""
    out = []
    for case in manifest['cases'].values():
        for d in case['definitions']:
            out.append({'name': d['name'], 'setting': d['setting'], 'def': d['def'], 'patient': case['patient']})
    return out


def craft(args):
    """Writes the crafted cohort (and its manifest: the hand truth and the hand-derived answers)."""
    cohort, manifest = crafted_cohort(json.loads(Path(args.page or page_cohort()).read_text()))
    Path(args.output).write_text(json.dumps(cohort))
    if args.manifest:
        Path(args.manifest).write_text(json.dumps(manifest, indent=1, sort_keys=True))
    print(f"craft: {len(manifest['cases'])} hand cases on {sorted({c['base'] for c in manifest['cases'].values()})}", file=sys.stderr)
    return 0


# --- rules -------------------------------------------------------------------------------------------------------------------------------

def _patients(cohort_json):
    return {p['patient_id']: p for p in cohort_json['patients']}


def readings(args):
    """R1 on every cohort given: the new page's view, each present or hedged mention's own item, checked against the reading
    oracle and the truth (zero exceptions). Under a plant, on the planted page."""
    started = time.perf_counter()
    plant = check_plant(args, 'readings')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    fails, tally, examples, per = Counter(), Counter(), [], {}
    with tempfile.TemporaryDirectory(prefix='w18-readings-') as tmp:
        require_w18_page(node, tmp, 'readings')
        for name in names:
            path = cohort_file(name, tmp)
            cj = json.loads(Path(path).read_text())
            views = harness(node, 'new', path, 'views', tmp, plant=plant)
            f, t = Counter(), Counter()
            for pid, p in _patients(cj).items():
                a, ex, b = reading_failures(p, views[pid])
                f.update(a)
                t.update(b)
                examples += ex[:5]
            per[str(name)] = {'failures': dict(f), 'tally': dict(t)}
            fails.update(f)
            tally.update(t)
    report = {'cohorts': [str(n) for n in names], 'per_cohort': per, 'failures': dict(fails), 'tally': dict(tally),
              'examples': examples[:200], 'failure_total': sum(fails.values())}
    return finish(args, 'readings', report, started)


def joins(args):
    """R2 (a)-(c) on every cohort given, with the audit (reported, not ruled)."""
    started = time.perf_counter()
    plant = check_plant(args, 'joins')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    fails, audit, examples, per = Counter(), Counter(), [], {}
    with tempfile.TemporaryDirectory(prefix='w18-joins-') as tmp:
        require_w18_page(node, tmp, 'joins')
        for name in names:
            path = cohort_file(name, tmp)
            cj = json.loads(Path(path).read_text())
            concepts = Concepts(cj)
            views = harness(node, 'new', path, 'views', tmp, plant=plant)
            f, a = Counter(), Counter()
            for pid, p in _patients(cj).items():
                x, ex = join_failures(p, views[pid], concepts)
                f.update(x)
                examples += ex[:5]
                a.update(join_audit(p, views[pid], concepts))
            per[str(name)] = {'failures': dict(f), 'audit': dict(a)}
            fails.update(f)
            audit.update(a)
    report = {'cohorts': [str(n) for n in names], 'per_cohort': per, 'failures': dict(fails), 'audit': dict(audit),
              'examples': examples[:200], 'failure_total': sum(fails.values())}
    return finish(args, 'joins', report, started)


def _answers(node, page, path, tmp, defs, off=(), plant=None):
    return harness(node, page, path, 'answers', tmp, defs=defs, off=off, plant=plant)


def _all_defs(node, tmp, name, manifest):
    """The definitions (with names, settings and families) this cohort is asked: the sweep families (plan 6, T22), listed by the
    harness on the cohort (W17's negative census reads its negated concepts), plus the hand cases' on the crafted pass."""
    defs = harness(node, 'old', cohort_file(name, tmp), 'definitions', tmp, defs='sweep', timeout=CHILD_TIMEOUT_S)
    if name == 'crafted' and manifest:
        defs += [{**{k: d[k] for k in ('name', 'setting', 'def')}, 'family': 'crafted'} for d in crafted_definitions(manifest)]
    return defs


def soundness(args):
    """R3: for every patient, definition and setting, the old page's answer, the new page's and the truth store's. (a) no changed
    answer newly contradicted; (b) every changed answer attributed by turning off one switch at a time; (c) residual, undetermined
    and truth-excluded counted; (d) lost exacts per switch and definition, with the share the truth confirms (reported)."""
    started = time.perf_counter()
    plant = check_plant(args, 'soundness')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    fails, tally, examples = Counter(), Counter(), []
    credited, lost = Counter(), defaultdict(Counter)
    per = {}
    with tempfile.TemporaryDirectory(prefix='w18-soundness-') as tmp:
        require_w18_page(node, tmp, 'soundness')
        for name in names:
            path = cohort_file(name, tmp)
            cj = json.loads(Path(path).read_text())
            manifest = crafted_cohort(json.loads(page_cohort().read_text()))[1] if name == 'crafted' else None
            defs = _all_defs(node, tmp, name, manifest)
            old = _answers(node, 'old', path, tmp, defs)
            new = _answers(node, 'new', path, tmp, defs, plant=plant)
            offs = {} if plant else {s: _answers(node, 'new', path, tmp, defs, off=(s,)) for s in SWITCHES}
            truth = {}
            for setting in SETTINGS:
                ts = TruthStore(str(name), cj, setting, tmp, node)
                try:
                    truth.update(ts.answers([d for d in defs if d['setting'] == setting]))
                finally:
                    ts.close()
            t = Counter()
            for d in defs:
                dn = d['name']
                if 'errors' in new.get(dn, {}) or 'errors' in old.get(dn, {}):
                    t['definition refused by the page'] += 1
                    continue
                tr = truth.get(dn, {})
                if 'refused' in tr:
                    t['definition the truth store refuses'] += 1
                    continue
                for pid, nr in new[dn]['rows'].items():
                    orr = old[dn]['rows'].get(pid)
                    o, n = claims(orr or {}), claims(nr)
                    tc = truth_claims(tr.get(pid))
                    changed = (orr or {}).get('status') != nr.get('status') or o != n
                    if tc == 'excluded':
                        t['truth-excluded'] += 1
                        continue
                    if tc == 'no anchor':
                        verdict, newly = judge_no_anchor(o, n)
                        if verdict is None:
                            t['truth-excluded (no anchor)'] += 1
                            continue
                        t['no anchor: page claims a match'] += 1
                        if changed and newly:
                            fails['(a) newly contradicted'] += 1
                            examples.append([str(name), dn, pid, 'old', orr, 'new', nr, 'truth', 'no anchor'])
                        elif not changed:
                            t['residual'] += 1
                        continue
                    if tc is None:
                        t['no truth answer'] += 1
                        continue
                    if n is not None:
                        verdict = judge(n, tc)
                        t[f'new {verdict}'] += 1
                    if not changed:
                        if n is not None and judge(n, tc) == 'contradicted':
                            t['residual'] += 1
                        continue
                    t['changed'] += 1
                    t['changed weaker' if weaker(o, n) else 'changed stronger'] += 1
                    if n is not None and newly_contradicted(o, n, tc):
                        fails['(a) newly contradicted'] += 1
                        examples.append([str(name), dn, pid, 'old', orr, 'new', nr, 'truth', tr.get(pid, {}).get('status')])
                    if not plant:
                        back = [s for s in SWITCHES if offs[s].get(dn, {}).get('rows', {}).get(pid, {}).get('status') == (orr or {}).get('status')
                                and claims(offs[s][dn]['rows'][pid]) == o]
                        cause = back[0] if len(back) == 1 else 'joint' if not back else '+'.join(back)
                        credited[cause] += 1
                        if o is not None and o[1] is not None and (n is None or n[1] is None):
                            lost[cause][dn] += 1
                            t['lost exact'] += 1
                            if judge(o, tc) == 'confirmed':
                                t['lost exact the truth confirms'] += 1
            per[str(name)] = dict(t)
            tally.update(t)
    report = {'cohorts': [str(n) for n in names], 'per_cohort': per, 'tally': dict(tally), 'credited': dict(credited),
              'lost_exacts': {k: dict(v) for k, v in lost.items()}, 'failures': dict(fails), 'examples': examples[:200],
              'failure_total': sum(fails.values())}
    return finish(args, 'soundness', report, started)


def order(args):
    """R4 (O1): on every cohort given and every definition with a first, last, Nth or absence step, the page's own answer against
    the engine's on the page's items through this tool's translator; a window with a range is answered by the page alone (declared).
    (a) the page never stronger (results the engine leaves unresolved left out); (b) where the engine is stronger, the reason."""
    started = time.perf_counter()
    plant = check_plant(args, 'order')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    tg = code('patterns.trajectory_graph')
    fails, tally, reasons, examples = Counter(), Counter(), Counter(), []
    with tempfile.TemporaryDirectory(prefix='w18-order-') as tmp:
        require_w18_page(node, tmp, 'order')
        for name in names:
            path = cohort_file(name, tmp)
            cj = json.loads(Path(path).read_text())
            concepts = Concepts(cj)
            manifest = crafted_cohort(json.loads(page_cohort().read_text()))[1] if name == 'crafted' else None
            defs = [d for d in _all_defs(node, tmp, name, manifest) if o1_eligible(d)]
            views = harness(node, 'new', path, 'views', tmp, plant=plant)
            page = _answers(node, 'new', path, tmp, defs, plant=plant)
            for d in defs:
                ok, why = o1_translatable(d)
                if not ok:
                    tally[f'not asked: {why}'] += 1
                    continue
                rows = page.get(d['name'], {}).get('rows', {})
                for pid, pr in rows.items():
                    win = pr.get('win')
                    if not win:
                        tally['page: no window'] += 1
                        continue
                    if (win.get('startHi') or win['start']) - (win.get('startLo') or win['start']) > EPS or \
                            (win.get('endHi') or win['end']) - (win.get('endLo') or win['end']) > EPS:
                        reasons['window with a range (page alone)'] += 1
                        continue
                    view = dict(views[pid], patient_id=pid)
                    q, pt = o1_request(view, d, win, concepts)
                    er = tg.match(q, pt)
                    if er['status'] == 'unresolved':
                        tally['engine unresolved (left out)'] += 1
                        continue
                    tally['compared'] += 1
                    why = o1_stronger(pr, er)
                    if why:
                        fails['(a) page stronger'] += 1
                        examples.append([str(name), d['name'], pid, pr.get('status'), er['status'], why])
                    elif claims(pr) != claims(er):
                        r = 'page cap: unsure candidate' if any(b.get('sure') is False for b in pr['bound'].values()) \
                            else 'page cap: possibly-same pair' if pr.get('cap') else 'engine D31/D35 split'
                        reasons[r] += 1
    report = {'cohorts': [str(n) for n in names], 'tally': dict(tally), 'engine_stronger_reasons': dict(reasons),
              'declared_reasons': list(O1_DECLARED), 'failures': dict(fails), 'examples': examples[:200],
              'failure_total': sum(fails.values())}
    return finish(args, 'order', report, started)


MIRROR = 'demos/mockups/index_reference.py'


def views(args):
    """R5: core.js against index_reference.py on every cohort given: D47's view comparison (items, ranges, joins), D46's windows,
    and W18's marks, clusters, event ranges and window ranges (the mirror's `compare-w18`, against the harness's views). Zero
    mismatches."""
    started = time.perf_counter()
    plant = check_plant(args, 'views')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    fails, examples, per, tally_refused_none = Counter(), [], {}, []
    py = os.environ.get('PYTHON') or sys.executable
    with tempfile.TemporaryDirectory(prefix='w18-views-') as tmp:
        require_w18_page(node, tmp, 'views')
        help_ = subprocess.run([py, str(ROOT / MIRROR)], cwd=ROOT, capture_output=True, text=True, timeout=120)
        if 'compare-w18' not in (help_.stdout + help_.stderr):
            raise SystemExit('views: index_reference.py has no `compare-w18` yet (the mirror\'s W18 comparison, plan 4.2)')
        for name in names:
            path = cohort_file(name, tmp)
            v = harness(node, 'new', path, 'mirror', tmp, plant=plant)       # the compare-w18 interface (PAGE.json)
            vpath = Path(tmp) / f'w18-views-{name}.json'
            vpath.write_text(json.dumps(v))
            run = subprocess.run([py, str(ROOT / MIRROR), 'compare-w18', str(path), str(vpath)], cwd=ROOT, capture_output=True,
                                 text=True, timeout=CHILD_TIMEOUT_S)
            try:
                out = json.loads(run.stdout)
            except ValueError:
                out = {'mismatches': None, 'error': run.stderr[-400:]}
            m = out.get('mismatches')
            per[str(name)] = out
            if m is None or run.returncode not in (0, 1):
                fails['mirror error'] += 1
            else:
                fails['mismatch'] += m if isinstance(m, int) else len(m)
                examples += (out.get('first_mismatches') or [])[:10]
                if not (out.get('by_outcome') or {}).get('refused'):
                    tally_refused_none.append(str(name))
    report = {'cohorts': [str(n) for n in names], 'per_cohort': per, 'failures': dict(fails), 'examples': examples[:200],
              'cohorts_with_no_refusal': tally_refused_none,      # T10: stated, so a comparison that never met a refusal shows
              'failure_total': sum(fails.values())}
    return finish(args, 'views', report, started)


R6_POOLED = 0.01
R6_PER_DEFINITION = 0.05


def unresolved(args):
    """R6: the page's budget-unresolved results, new against old: at most +1% pooled, and per definition at most
    max(5%, 1 patient) (W17's U1)."""
    started = time.perf_counter()
    plant = check_plant(args, 'unresolved')
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    old_n, new_n, total, rows, fails = 0, 0, 0, {}, Counter()
    with tempfile.TemporaryDirectory(prefix='w18-unresolved-') as tmp:
        require_w18_page(node, tmp, 'unresolved')
        for name in names:
            path = cohort_file(name, tmp)
            defs = _all_defs(node, tmp, name, None)
            old = _answers(node, 'old', path, tmp, defs)
            new = _answers(node, 'new', path, tmp, defs, plant=plant)
            for d in defs:
                o = sum(1 for r in old.get(d['name'], {}).get('rows', {}).values() if r['status'] == 'unresolved')
                n = sum(1 for r in new.get(d['name'], {}).get('rows', {}).values() if r['status'] == 'unresolved')
                k = len(new.get(d['name'], {}).get('rows', {}))
                row = rows.setdefault(d['name'], {'old': 0, 'new': 0, 'patients': 0})
                row['old'] += o
                row['new'] += n
                row['patients'] += k
                old_n, new_n, total = old_n + o, new_n + n, total + k
    for dn, r in rows.items():
        if r['new'] - r['old'] > max(R6_PER_DEFINITION * r['patients'], 1):
            fails['per definition'] += 1
    if total and (new_n - old_n) / total > R6_POOLED:
        fails['pooled'] += 1
    report = {'cohorts': [str(n) for n in names], 'pooled': {'old': old_n, 'new': new_n, 'patients': total},
              'per_definition': rows, 'failures': dict(fails), 'failure_total': sum(fails.values())}
    return finish(args, 'unresolved', report, started)


R7_MEDIAN, R7_P95 = 1.5, 2.0


R7_WARM = 3          # warm runs per definition in each process


def _quantile(xs, q):
    xs = sorted(xs)
    return xs[min(len(xs) - 1, int(round(q * (len(xs) - 1))))] if xs else None


def speed(args):
    """R7 (the bench, under the lock; T22, T25): the page's own search on the page cohort, new against old, the same node, in
    fresh processes alternating old/new/new/old per repeat. Each definition is timed cold (its first run in the process, views
    rebuilt) and warm (R7_WARM repeat runs, views kept). Per definition the ratio of the new page's median time to the old
    page's, per mode; per sweep family (T22: fixed before measuring) the median and p95 of those ratios; both bars apply to every
    family in both modes (T25: no absolute floor). A miss is a miss."""
    started = time.perf_counter()
    plant = check_plant(args, 'speed')
    node = node_of(args)
    times = defaultdict(lambda: {'old': {'cold': [], 'warm': []}, 'new': {'cold': [], 'warm': []}})
    family, runs = {}, []
    with tempfile.TemporaryDirectory(prefix='w18-speed-') as tmp:
        require_w18_page(node, tmp, 'speed')
        for k in range(args.repeats):
            for page in ('old', 'new', 'new', 'old'):
                t0 = time.perf_counter()
                got = harness(node, page, page_cohort(), 'timing', tmp, defs='sweep', warm=R7_WARM,
                              plant=plant if page == 'new' else None, timeout=CHILD_TIMEOUT_S)
                runs.append({'repeat': k, 'page': page, 'seconds': round(time.perf_counter() - t0, 1)})
                for name, t in got.items():
                    family[name] = t['family']
                    times[name][page]['cold'].append(t['cold'])
                    times[name][page]['warm'].append(statistics.median(t['warm']) if t['warm'] else t['cold'])
    ratios = defaultdict(lambda: {'cold': [], 'warm': []})
    for name, t in times.items():
        for mode in ('cold', 'warm'):
            o, n = statistics.median(t['old'][mode]), statistics.median(t['new'][mode])
            ratios[family[name]][mode].append(n / o if o > 0 else (1.0 if n <= 0 else float('inf')))
    fails, table = Counter(), {}
    for fam in sorted(ratios, key=str):
        row = table[str(fam)] = {}
        for mode in ('cold', 'warm'):
            rs = ratios[fam][mode]
            med, p95 = (statistics.median(rs) if rs else None), _quantile(rs, 0.95)
            row[mode] = {'definitions': len(rs), 'median_ratio': med, 'p95_ratio': p95,
                         'met': med is not None and med <= R7_MEDIAN and p95 <= R7_P95}
            if not row[mode]['met']:
                fails[f'{fam} {mode}'] += 1
    report = {'families': table, 'runs': runs, 'bars': {'median': R7_MEDIAN, 'p95': R7_P95}, 'warm_runs': R7_WARM,
              'repeats': args.repeats, 'definitions': len(times),
              'classes': 'the sweep families (T22): option, endpoint, absence, alternatives, w17 negative',
              'failures': dict(fails), 'failure_total': sum(fails.values())}
    return finish(args, 'speed', report, started)


def parity(args):
    """R8: on the page cohort, every difference between the page and the store carries a declared cause: W17's parity with its
    `causes()` (test_negatives_page.cjs, exported), on the new page. Zero unexplained."""
    started = time.perf_counter()
    check_plant(args, 'parity')
    node = node_of(args)
    with tempfile.TemporaryDirectory(prefix='w18-parity-') as tmp:
        require_w18_page(node, tmp, 'parity')
        run = subprocess.run([node, str(ROOT / 'demos/mockups/w17_requests.cjs'), '--cohort', str(page_cohort()), '--set', 'parity'],
                             cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=CHILD_TIMEOUT_S,
                             env={**os.environ, 'PYTHON': os.environ.get('PYTHON') or sys.executable})
    if run.returncode:
        raise SystemExit(f'parity: w17_requests.cjs --set parity failed: {run.stderr[-600:]}')
    tallyp = json.loads(run.stdout)
    unexplained = tallyp.get('unexplained')
    n = (unexplained if isinstance(unexplained, int) else len(unexplained or ())) + len(tallyp.get('failures') or ())
    report = {'parity': tallyp, 'failure_total': n}
    return finish(args, 'parity', report, started)


# --- G (`scope`): the changed files against 4.5 and 5 ------------------------------------------------------------------------------

# 4.5's files, allowed from the first freeze (W17's ship exceptions T41 and T43, and D-7's image workflow, included). Written here
# from the plan; `d61_measure` carries the same sets inline (so `ruled_w18` binds no new file), and the drift test checks them equal.
ALLOWED_W18 = (
    'demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/workspace.js',
    'demos/mockups/index_reference.py', 'demos/mockups/test_store_parity.cjs', 'demos/mockups/test_relation_kinds.cjs',
    'tools/w18_measure.py', 'demos/mockups/w18_page.cjs', 'tools/d61_measure.py', 'tools/check_report_provenance.py',
    'tools/check_report_closure.py', 'tools/report_closure.py', 'tools/test_report_closure.py', 'tools/test_report_provenance.py',
    'tools/test_e3d_measure.py',
    '.github/workflows/execution-store.yml', '.github/workflows/mockups.yml', '.github/workflows/mockups-image.yml',
    'docs/decisions/engine-increment-log.md', 'docs/status.md', 'docs/api-changelog.md', 'demos/mockups/README.md',
    'docs/query-surface.md', 'verification/closure-bindings.json',
    # plan rows T2 and T5: two page tests W18's behaviour moves, and the D46/D47 tools' re-pointed defect texts (T13)
    'demos/mockups/test_query_surface.cjs', 'demos/mockups/test_workspace_page.cjs', 'demos/mockups/d46_windows.cjs',
    'demos/mockups/d47_page.cjs')
UNTOUCHED_W18 = (
    'demos/mockups/trajectory/store_request.js', 'demos/mockups/store_trajectory.py', 'demos/mockups/index_hull.py',
    'demos/mockups/index_simplify.py', 'demos/mockups/patient-first/app.js', 'tools/w17_measure.py')
UNTOUCHED_PREFIXES_W18 = ('patterns/', 'schemas/', 'demos/mockups/synthetic/', 'data/local-mimic/')
SERVED_CHANGES_W18 = ('demos/mockups/shared/core.js', 'demos/mockups/trajectory/app.js')
FROZEN_W18 = ('w17-speed', 'w17-defects', 'w17-regeneration', 'w17-scope')          # 7.2
ENGINE_ONLY = ('d52d-anchor-defects', 'd52d-anchor-worlds', 'e1a-mention-layer', 'e1b-extraction', 'e1b2-extraction', 'e3a-linker',
               'execution-store-mimic-demo', 'execution-store-scaling', 'w6-census', 'w6-defects', 'w6-exclusions',
               'w6-regeneration', 'w6-speed')                                          # 7.1: W17's 69 that W18 does not touch


def is_test_w18(path):
    """T26's pattern for W18: new or edited `tools/test_w18_*.py`, and `demos/mockups/test_*.cjs` or `test_*.py` (binding no report)."""
    name = path.rsplit('/', 1)[-1]
    return ((path.startswith('tools/') and name.startswith('test_w18_') and name.endswith('.py'))
            or (path.startswith('demos/mockups/') and path.count('/') == 2 and name.startswith('test_')
                and name.endswith(('.cjs', '.py'))))


def stale_union():
    """The 67 (7.1), derived: W17's 69 (`d61_measure.STALE_UNION_W17`) less the 13 engine-only reports, plus W17's own 11; never
    read from a local file (sweep 10 (c))."""
    import d61_measure as d61
    engine_only = {f'verification/{n}-report.json' for n in ENGINE_ONLY}
    return tuple(sorted({*(p for p in d61.STALE_UNION_W17 if p not in engine_only), *w17.REPORTS.values()}))


def rerun_paths():
    """The reports W18's reruns write (7.3): the stale union less the four frozen (7.2), and W18's own."""
    frozen = {f'verification/{n}-report.json' for n in FROZEN_W18}
    return (*(p for p in stale_union() if p not in frozen), *REPORTS.values())


def scope_of(paths):
    allowed = {*ALLOWED_W18, *rerun_paths()}
    untouched = [p for p in paths if p in UNTOUCHED_W18 or p.startswith(UNTOUCHED_PREFIXES_W18)]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w18(p)]
    missing = [p for p in SERVED_CHANGES_W18 if p not in paths]
    return {'changed': len(paths), 'untouched_changed': untouched, 'not_allowed': stray,
            'verification_changed': [p for p in paths if p.startswith('verification/')], 'served_changes_missing': missing,
            'failure_total': len(untouched) + len(stray) + len(missing)}


def scope(args):
    import d61_measure as d61
    started = time.perf_counter()
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'scope: {why}')
    report = {'base': base, **scope_of(d61.changed_paths(base))}
    return finish(args, 'scope', report, started)


# --- D (`defects`): each ruled pair, its rule unplanted and planted on the same reduced input ------------------------------------------

MIN_ITEMS = 1        # every W18 pair is caught on its named trigger (6.1, V15): one failing item on the trigger is a catch
DEFECT_RULES = ('readings', 'joins', 'soundness', 'order', 'views')


def reduced_args(args, rule, label, names):
    """D's reduced inputs: each rule on the page cohort, the first three seeds given and the crafted pass."""
    seeds = [n for n in names if n not in ('page', 'crafted')][:3]
    cohorts = ['page', *seeds, *(['crafted'] if 'crafted' in names else [])]
    return argparse.Namespace(node=getattr(args, 'node', None), ruled=args.ruled, any_rule=False, output=None, _nowrite=True,
                              _reduced=True, label=label, cohorts=','.join(map(str, cohorts)), repeats=1)


REPOINTED = {'demos/mockups/d46_windows.cjs': ('truth',), 'demos/mockups/d47_page.cjs': ('truth', 'mention_truth')}   # T5, T13


def repointed_defects(node, tmp):
    """Plan rows T5 and T13: D46's and D47's re-pointed defect texts, each caught on W18's page. Each tool's own `reference`
    (its own development cohorts, written outside verification/), every ruled defect caught, the re-pointed ones named."""
    out, failures = {}, 0
    for tool, names in REPOINTED.items():
        path = Path(tmp) / f'{Path(tool).stem}-reference.json'
        try:
            run = subprocess.run([node, str(ROOT / tool), 'reference', '--output', str(path)], cwd=ROOT, capture_output=True,
                                 text=True, stdin=subprocess.DEVNULL, timeout=CHILD_TIMEOUT_S,
                                 env={**os.environ, 'PYTHON': os.environ.get('PYTHON') or sys.executable})
            rep_ = json.loads(path.read_text()) if path.is_file() else {}
        except subprocess.TimeoutExpired:
            run, rep_ = None, {}
        found = rep_.get('defects') or {}
        ruled = rep_.get('ruled_defects') or [k for k, v in found.items() if v.get('ruled', True)]
        missed = [k for k in ruled if not (found.get(k) or {}).get('caught')]
        named = {k: bool((found.get(k) or {}).get('caught')) for k in names}
        ok = bool(found) and not missed and all(named.values())
        failures += 0 if ok else 1
        out[tool] = {'exit_code': None if run is None else run.returncode, 'repointed_caught': named, 'ruled_missed': missed,
                     'caught_all': ok}
    return out, failures


def unit_pair(node, path, export, want):
    """A unit-test ruled pair (T29): require `path`, call its export `export` (each check's clean and planted observations), and
    compare with `want`. Caught only when every wanted check is there and flips as wanted."""
    t0 = time.perf_counter()
    js = ("const m = require(process.argv[1]); const f = m[process.argv[2]];"
          "process.stdout.write(JSON.stringify(typeof f === 'function' ? f() : null));")
    try:
        got = subprocess.run([node, '-e', js, str(ROOT / path), export], cwd=ROOT, capture_output=True, text=True,
                             stdin=subprocess.DEVNULL, timeout=CHILD_TIMEOUT_S)
        seen = json.loads(got.stdout) if got.returncode == 0 and got.stdout.strip() else None
        err = None if got.returncode == 0 else got.stderr[-400:]
    except (subprocess.TimeoutExpired, ValueError) as error:
        seen, err = None, f'{type(error).__name__}'
    checks = {k: {'want': w, 'seen': (seen or {}).get(k), 'flips': (seen or {}).get(k) == w} for k, w in want.items()}
    return {'caught': seen is not None and all(c['flips'] for c in checks.values()), 'unit_test': path, 'export': export,
            'checks': checks, 'error': err if seen is not None or err else f'{path} has no export {export}',
            'seconds': round(time.perf_counter() - t0)}


def defects(args):
    """Every planted miss (`PLANTS`, or `--only`) under each rule that must catch it: each rule once unplanted on its reduced input,
    then each plant planted on the same input. A rule catches a plant iff it passes unplanted and fails planted."""
    started = time.perf_counter()
    label = args.label or (DEFECTS_LABEL if args.ruled else DEV_DEFECTS_LABEL)
    check_label(label, args.ruled, (DEFECTS_LABEL,))
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    only = [p for p in (args.only or '').split(',') if p] or list(PLANTS)
    unknown = [p for p in only if p not in PLANTS]
    if unknown:
        raise SystemExit(f'unknown plants {unknown}')
    plain, table, missed = {}, {}, []

    def run(rule, plant):
        sub = reduced_args(args, rule, label, names)
        sub.plant = plant
        t0 = time.perf_counter()
        try:
            return COMMANDS[rule](sub), round(time.perf_counter() - t0)
        except (Exception, SystemExit) as error:
            return {'error': f'{type(error).__name__}: {str(error)[:200]}'}, round(time.perf_counter() - t0)
    def unit(spec):
        return unit_pair(node_of(args), *spec)
    for rule in dict.fromkeys(r for p in only for r in PLANTS[p][2] if (p, r) not in UNIT_PAIRS):
        report, seconds = run(rule, None)
        plain[rule] = {'failure_total': report.get('failure_total'), 'error': report.get('error'), 'seconds': seconds}
        print(f'defects: {rule} unplanted: {report.get("failure_total")} {report.get("error") or ""}', file=sys.stderr, flush=True)
    for plant in only:
        table[plant] = {}
        for rule in PLANTS[plant][2]:
            if (plant, rule) in UNIT_PAIRS:            # T29: the pair rests on its unit test's named checks
                got = unit(UNIT_PAIRS[(plant, rule)])
                table[plant][rule] = {**got, 'declared': RULED_PAIR_NOTES[plant]}
                print(f'defects: {plant} under {rule}: unit checks caught {got["caught"]}', file=sys.stderr, flush=True)
                continue
            report, seconds = run(rule, plant)
            passes = plain[rule]['error'] is None and plain[rule]['failure_total'] == 0
            items = (report.get('failure_total') or 0) if report.get('error') is None else 0
            table[plant][rule] = {'caught': passes and items >= MIN_ITEMS, 'passes_unplanted': passes, 'failing_items': items,
                                  'seconds': seconds, 'error': report.get('error'), 'failures': report.get('failures')}
            print(f'defects: {plant} under {rule}: caught {table[plant][rule]["caught"]} ({items})', file=sys.stderr, flush=True)
        if not all(table[plant][r]['caught'] for r in PLANTS[plant][2]):
            missed.append([plant, [r for r in PLANTS[plant][2] if not table[plant][r]['caught']]])
    repointed, rfail = ({}, 0)
    if not args.only:
        with tempfile.TemporaryDirectory(prefix='w18-repointed-') as tmp:
            repointed, rfail = repointed_defects(node_of(args), tmp)
    report = {'label': label, 'cohorts': [str(n) for n in names], 'min_items': MIN_ITEMS, 'repointed': repointed,
              'plants': {p: {'file': PLANTS[p][0], 'what': PLANTS[p][1], 'must_catch': list(PLANTS[p][2]),
                             'triggers': [list(map(str, t)) for t in PLANTS[p][3]]} for p in only},
              'pairs': sum(len(PLANTS[p][2]) for p in only), 'unplanted': plain, 'table': table, 'missed': missed,
              'failure_total': len(missed) + rfail}
    return finish(args, 'defects', report, started)


# --- the floors table (6.3) --------------------------------------------------------------------------------------------------------

FLOORS = {'soundness': {'judged changed answers credited to years': 20, 'judged changed answers credited to noexpr': 20,
                        'judged changed answers credited to order': 20, 'judged changed answers credited to merge': 20,
                        'judged changed answers credited to dup': 20, 'judged changed answers credited to window': 5,
                        'judged changed answers credited to count': 5},
          'order': {'results with an uncertain order': 200, 'absence results with fractional bounds': 100}}


def floors(args):
    """For each development report in `--reports` (`<rule>.json`), each floor's development count, scaled by `--scale`, and its
    bar (6.3)."""
    started = time.perf_counter()
    root = Path(args.reports)
    scale = json.loads(args.scale) if args.scale else {}
    table, short = {}, []
    for rule, bars in FLOORS.items():
        path = root / f'{rule}.json'
        if not path.is_file():
            table[rule] = {'report': None}
            short.append(f'{rule}: no development report')
            continue
        rep = json.loads(path.read_text())
        got = {f'judged changed answers credited to {k}': v for k, v in (rep.get('credited') or {}).items()}
        got.update(rep.get('floors') or {})
        k = scale.get(rule, 1)
        rows = {f: {'development': got.get(f, 0), 'scaled': round(got.get(f, 0) * k), 'bar': bar,
                    'reaches': round(got.get(f, 0) * k) >= bar} for f, bar in bars.items()}
        table[rule] = {'report': str(path), 'scale': k, 'floors': rows}
        short += [f'{rule}: {f}' for f, row in rows.items() if not row['reaches']]
    report = {'reports': str(root), 'table': table, 'floors_short': short}
    return finish(args, 'floors', report, started)


# --- H (`regenerate`): W17's table less its engine-only rows, W17's 7 by W17's tool, group B, the frozen four ---------------------------

def _group_y():
    """W17's 7 reruns (7.3) by W17's own tool with W17's ruled job's argv (the ruled job of 7b4c5cb): W17's seeds and labels read
    from W17's tool. The coordinator's job only."""
    seeds = f'page,{w17.RULED_SEEDS[0]}-{w17.RULED_SEEDS[-1]},crafted'
    T = 'tools/w17_measure.py'
    argv = {'reference': ['reference', '--ruled', '--label', w17.RULED_LABEL],
            'worlds': ['worlds', '--ruled', '--label', w17.RULED_LABEL],
            'served': ['served', '--ruled', '--cohorts', seeds], 'coverage': ['coverage', '--ruled', '--cohorts', seeds],
            'unresolved': ['unresolved', '--ruled', '--cohorts', seeds], 'census': ['census', '--ruled', '--cohorts', seeds],
            'metamorphic': ['metamorphic', '--ruled', '--parts', 'i,ii,iii,iv', '--cohorts', seeds]}
    return {f'w17-{k}': ('Y', w4.PY, [T, *v, '--node', '{node}'], w17.REPORTS[k]) for k, v in argv.items()}


GROUP_Y = _group_y()
# W17's groups that keep a report once the engine-only ones leave (C, E, G and H held only engine-only reports: 7.1), and Y.
GROUPS = 'ADVWXY'


def _w17_table(groups):
    """W17's rerun table (its groups), less the engine-only reports (7.1)."""
    engine_only = {f'verification/{n}-report.json' for n in ENGINE_ONLY}
    return {k: v for k, v in w17.reruns([g for g in groups if g != 'Y']).items() if v[3] not in engine_only}


def reruns(groups):
    out = _w17_table(groups)
    if 'Y' in groups:
        out.update(GROUP_Y)
    return out


def _expected_exit():
    """W17's, unchanged (7.4: w6-reference at 1, case 1230)."""
    return dict(w17._expected_exit())


def _frozen():
    """W17's frozen reports (W6's five and W6's own frozen) and W18's four."""
    return tuple(dict.fromkeys((*w17._frozen(), *(f'verification/{n}-report.json' for n in FROZEN_W18))))


def _w18_volatile():
    """W18's VOLATILE (7.4), written before the freeze: W17's; `w6-stress` `/cells/*/ms_per_patient` (T42, as `w5-stress`); T17's
    four for W17's 7 reruns."""
    out = {name: list(paths) for name, paths in w17.W17_VOLATILE.items()}
    out.setdefault('w6-stress', []).append(('/cells/*/ms_per_patient', 'per-patient wall time (T42: as w5-stress)'))
    for name in GROUP_Y:
        for key, why in (('/artifacts', 'the artifact digests move with W18\'s changed files'), ('/seconds', 'wall time'),
                         ('/profile', 'the tool\'s profile string'), ('/result_sha256', 'the binding digest over the above')):
            out.setdefault(name, []).append((key, why))
    return out


W18_VOLATILE = _w18_volatile()
LEAF_LISTS = {}      # 7.4: report name -> [(JSON pointer, reason)], the readings stated before the run (filled at STOP 3)


def classify(name, path):
    for pattern, reason in (*W18_VOLATILE.get(name, ()), *LEAF_LISTS.get(name, ())):
        if w4.matches(pattern, path):
            return 'volatile', reason
    return w17.classify(name, path)


def regeneration_equal(old, new, name):
    if name not in GROUP_Y and name not in LEAF_LISTS:
        return w17.regeneration_equal(old, new, name)
    diff = [p for p in w4.leaves(old, new) if classify(name, p)[0] == 'not in the table']
    return not diff, diff, {}


def regenerate(args):
    """H: each report of the groups asked regenerated by its own tool into its own path and compared with the merge base's copy
    under W18's VOLATILE and the stated leaf lists, with the expected exit codes; group B's `ruled_w18` record folded in under
    `/d61_reports`; the frozen reports checked unchanged. Under the bench lock; the coordinator's rerun only (--ruled)."""
    import d61_measure as d61
    started = time.perf_counter()
    if not args.ruled:
        raise SystemExit('regenerate writes the reports under verification/: pass --ruled (the coordinator\'s rerun only)')
    groups = [g.strip() for g in args.group.split(',')]
    if not set(groups) <= set(GROUPS):
        raise SystemExit(f'regenerate: unknown group in {args.group} ({", ".join(GROUPS)})')
    base, why = d61.merge_base()
    if base is None:
        raise SystemExit(f'regenerate: {why}')
    node = node_of(args)
    expected = _expected_exit()
    out = {}
    with tempfile.TemporaryDirectory(prefix='w18-regenerate-') as tmp:
        for name, (group, tool, argv, path) in reruns(groups).items():
            if args.only and name not in args.only.split(','):
                continue
            old = w4.committed_of(base, path)
            target = ROOT / path
            saved = Path(tmp) / f'{name}.saved.json'
            if target.exists():
                saved.write_bytes(target.read_bytes())
            fields = {'path': str(target), 'work': str(Path(tmp) / f'work-{name}'), 'saved': str(saved)}
            code_, seconds = w4.run_command(tool, argv, {}, ROOT, node, fields)
            written = target.is_file()
            new = json.loads(target.read_text(encoding='utf-8')) if written else None
            if not written and saved.exists():
                target.write_bytes(saved.read_bytes())
            equal, diff, memory = (False, ['no report'], {}) if old is None or new is None else regeneration_equal(old, new, name)
            row = {'group': group, 'exit_code': code_, 'expected_exit_code': expected.get(name, 0), 'report_written': written,
                   'results_equal': equal, 'differences': diff[:50], 'difference_count': len(diff), 'seconds': seconds}
            if memory:
                row['memory_reported'] = memory
            row['met'] = code_ == row['expected_exit_code'] and written and equal
            out[name] = row
            print(f'{name}: exit {code_}, written {written}, equal {equal}', file=sys.stderr, flush=True)
    frozen = {}
    for path in _frozen():
        then = w4.committed_of(base, path)
        frozen[path] = then is not None and (ROOT / path).is_file() and json.loads((ROOT / path).read_text(encoding='utf-8')) == then
    report = {'base': base, 'groups': groups, 'reports': out, 'frozen_unchanged': [p for p, ok in frozen.items() if not ok],
              'expected_exit': expected, 'volatile': {name: [list(x) for x in paths] for name, paths in W18_VOLATILE.items()},
              'leaf_lists': {name: [list(x) for x in paths] for name, paths in LEAF_LISTS.items()}}
    failures = sum(1 for v in out.values() if not v['met']) + len(report['frozen_unchanged'])
    if args.d61_record:
        record = json.loads(Path(args.d61_record).read_text())
        report['d61_reports'] = record
        failures += 1 if record.get('failure_total') or record.get('ruled_exit_code') else 0
    report['failure_total'] = failures
    return finish(args, 'regeneration', report, started)


# --- command line ------------------------------------------------------------------------------------------------------------------

ALL_RULES = (*RULES, 'scope')         # `rules`: R1-R8 and the scope rule G


def rules(args):
    """Every rule (R1-R8 and the scope rule G) in one call, the plan's `w18_measure rules`: each rule as its own command would run it,
    writing its own report (ruled: its path under verification/; otherwise `--output DIR`/<rule>.json). The defects (D), floors and
    regeneration (H) jobs stay their own commands. Returns {rule: met} and the failure total; a rule that raises counts as failed."""
    started, out = time.perf_counter(), {}
    if args.output and not args.ruled:
        Path(args.output).mkdir(parents=True, exist_ok=True)
    for name in ALL_RULES:
        sub = argparse.Namespace(**{**vars(args), 'command': name, 'plant': None, 'any_rule': False,
                                     'output': str(Path(args.output) / f'{name}.json') if args.output and not args.ruled else None})
        try:
            got = COMMANDS[name](sub)
            out[name] = exit_code(got) == 0
        except SystemExit as e:
            out[name] = False
            print(f'rules: {name} stopped: {e}', file=sys.stderr)
    failed = sorted(k for k, v in out.items() if not v)
    print(json.dumps({'rules': out, 'failed': failed, 'seconds': round(time.perf_counter() - started)}), file=sys.stderr)
    return 1 if failed else 0


COMMANDS = {'rules': rules, 'craft': craft, 'readings': readings, 'joins': joins, 'soundness': soundness, 'order': order, 'views': views,
            'unresolved': unresolved, 'speed': speed, 'parity': parity, 'defects': defects, 'scope': scope, 'floors': floors,
            'regenerate': regenerate}


def exit_code(report):
    if isinstance(report, int):
        return report
    return 1 if report.get('failure_total') or report.get('floors_short') else 0


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest='command', required=True)
    c = sub.add_parser('craft')
    c.add_argument('--output', required=True)
    c.add_argument('--manifest')
    c.add_argument('--page', help='the page cohort file (default: the served one)')

    def common(c):
        c.add_argument('--output')
        c.add_argument('--node')
        c.add_argument('--ruled', action='store_true')
        c.add_argument('--plant', choices=sorted(PLANTS))
        c.add_argument('--any-rule', dest='any_rule', action='store_true')
        return c
    for name in ('readings', 'joins', 'soundness', 'order', 'views', 'unresolved'):
        c = common(sub.add_parser(name))
        c.add_argument('--cohorts', default=DEV_COHORTS)
    c = common(sub.add_parser('rules'))
    c.add_argument('--cohorts', default=DEV_COHORTS)
    c.add_argument('--repeats', type=int, default=3)
    c = common(sub.add_parser('speed'))
    c.add_argument('--repeats', type=int, default=3)
    common(sub.add_parser('parity'))
    common(sub.add_parser('scope'))
    c = common(sub.add_parser('defects'))
    c.add_argument('--cohorts', default=DEV_COHORTS)
    c.add_argument('--label')
    c.add_argument('--only')
    c = common(sub.add_parser('floors'))
    c.add_argument('--reports', required=True)
    c.add_argument('--scale', help='JSON {rule: factor}')
    c = common(sub.add_parser('regenerate'))
    c.add_argument('--group', required=True)
    c.add_argument('--only')
    c.add_argument('--d61-record', dest='d61_record')
    return p


def main(argv=None):
    args = parser().parse_args(sys.argv[1:] if argv is None else argv)
    return exit_code(COMMANDS[args.command](args))


if __name__ == '__main__':
    sys.exit(main())
