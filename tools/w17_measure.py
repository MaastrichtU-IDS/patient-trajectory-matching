#!/usr/bin/env python3
"""W17: "X documented absent", measured. The rule tool of plan v2.3 section 6 (commit 6), the census, the crafted pass and the
reruns of section 7.

    craft         the crafted cohort (6.2): the page cohort's 48 patients with the crafted inputs, and group K's 48 conflict clones;
                  written with its manifest (deterministic; no draw)
    fixture       6.2's fixture: every crafted placement strictly inside its interval, and the 18 letter bracket requests on group K
                  through the store, exactly 648 results with N and P both bound
    reference     S1: the engine against `trajectory_graph_reference`, families N, B, F, M, A, R, G, 15% at small budgets
    served        S2: the served answer against the evaluator (negatives from the cohort file by its own code, the engine over the
                  evaluator's reduction, its own coverage and excluded-records rules), on the seeds and the crafted pass
    coverage      S3: per step, a negative step uncovered iff no negative-recording source has coverage meeting the window (own SQL)
    worlds        S4: every world (`trajectory_graph_worlds`), families N, B, F, A
    metamorphic   S5: (i) merge-base byte identity of every request without a negative step, (ii) a negative step never improves,
                  (iii) a concept no source documents absent, (iv) D61 partial against R-N
    unresolved    U1: budget-unresolved at the hosted 1,000
    census        C: `w17_requests.cjs` through the page translator; predicted refusals; page parity (`causes()`); the cells
    speed         L1, L2, L3
    scope         G: changed files within plan 4.5's list; section 5's files untouched
    defects       every ruled pair of 6.1, each rule unplanted and planted on its reduced input, at least 30 failing items (a
                  unit-like pair: at least 1 per cell or class)
    floors        6.3's floors, read from development reports
    regenerate    B2: the 64 reruns of 7.3 under W17's VOLATILE

Independence (the brief): the rules are built from the plan, not from the code under test. The evaluators never call the code they
check: negatives are derived from the cohort file by this tool's own letter filter, gene rule and downward closure (never the
sidecar); coverage and excluded records by its own SQL over the snapshot's tables; S1's reference is `trajectory_graph_reference`
and S4's truth `trajectory_graph_worlds`. The engine is used, as W6's S2 used it, only to match the evaluator's own reduction (its
semantics are S1's subject). Code under test is loaded by name at run time (`importlib`), never imported by statement here. W4's,
W5's and W6's tools are imported for their helpers.

Data. Development: the page cohort, the crafted pass (built on the page cohort, in its own store), seeds 4601, 5201-5203 and
7601-7610, the labels `w17-dev` and `w17-defects-dev`. Ruled (the coordinator's job, never the implementer's): seeds 8501-8530,
extended in order through 8560 while a floor is unmet, and the labels `w17-rule`, `w17-defects-rule` and `w17-stress-rule`; refused
without `--ruled`, and only `--ruled` writes under `verification/`. Every earlier ruled block and label is refused in every mode.
"""
from __future__ import annotations

import argparse
import contextlib
from collections import Counter, defaultdict
import copy
import datetime as dt
import hashlib
import importlib
import importlib.util
import itertools
import json
import os
from pathlib import Path
import random
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import w4_measure as w4  # noqa: E402  (W4's helpers; it imports no code under test by statement)
import w5_measure as w5  # noqa: E402  (W5's helpers; likewise)
import w6_measure as w6  # noqa: E402  (W6's helpers; likewise)

MINUTE = 60_000_000
DAY_MINUTES = 1440
DAY_MICROS = 86_400_000_000
NAMES = ('reference', 'served', 'coverage', 'worlds', 'metamorphic', 'unresolved', 'census', 'speed', 'defects', 'scope',
         'regeneration')
REPORTS = {k: f'verification/w17-{k}-report.json' for k in NAMES}
PROFILES = {k: f'w17-{k}-1.0' for k in (*NAMES, 'floors', 'fixture')}
RULED_SEEDS = tuple(range(8501, 8531))
RULED_EXTENSION = tuple(range(8531, 8561))
RESERVED_SEEDS = tuple(range(8561, 8621))
RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL = 'w17-rule', 'w17-defects-rule', 'w17-stress-rule'
RULED_LABELS = (RULED_LABEL, DEFECTS_LABEL, STRESS_LABEL)
DEV_LABEL, DEV_DEFECTS_LABEL = 'w17-dev', 'w17-defects-dev'
DEV_SEEDS = (4601, 5201, 5202, 5203, *range(7601, 7611))
DEV_COHORTS = 'page,4601,5201-5203'
NODE_DEFAULT = w4.NODE_DEFAULT
HOSTED_SEARCH_BUDGET = 1000
DECIDED = ('exact', 'possible', 'relaxed', 'none')
FOUND = ('exact', 'possible')
SKIPPED = ('unresolved', 'not_comparable', 'excluded')
RANK = {'exact': 3, 'possible': 2, 'relaxed': 1, 'none': 0}     # S5 (ii): exact > possible > relaxed (by cost) > none
SCHEMA_VERSION = '1.4.0'
ABSENT = 'absent'
NEGATIVE_CLASSES = ('no relevant variant', 'benign', 'likely benign')           # 2.7: counted
COVERAGE_REASONS = ('NO_SOURCE_COVERAGE', 'NO_SOURCE_RECORDS_CONCEPT')
EXCLUDED_REASON = 'ADMISSION_EXCLUDED_RECORDS'
PERFORMED = (None, 'active', 'final', 'amended', 'stopped')     # the converter's performed statuses, read from the plan (2.1, F1)


def code(name):
    """A module of the code under test, loaded by name at run time."""
    return importlib.import_module(name)


def page_cohort():
    return ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'


# --- seeds and labels ---------------------------------------------------------------------------------------------------------------

def _spent():
    """The ruled blocks and labels of earlier increments, refused in every mode: W6's own list (D61's, the reserve, W4's, W5's),
    W6's block and labels, and W17's reserve (8561-8620); read from their tools, so no earlier number or label is written here."""
    blocks, labels = w6._spent()
    blocks = [*blocks, (w6.RULED_SEEDS[0], w6.RULED_EXTENSION[-1]), (RESERVED_SEEDS[0], RESERVED_SEEDS[-1])]
    return blocks, (*labels, *w6.RULED_LABELS)


def is_ruled_seed(seed):
    return isinstance(seed, int) and RULED_SEEDS[0] <= seed <= RULED_EXTENSION[-1]


def is_spent_seed(seed):
    return isinstance(seed, int) and any(a <= seed <= b for a, b in _spent()[0])


def cohorts_of(text):
    """'page,4601,5201-5203' -> ['page', 4601, 5201, 5202, 5203] ('crafted' is the crafted pass)."""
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
            raise SystemExit(f'seed {c} is a W17 ruled seed: only the coordinator\'s --ruled run uses it')
        if not is_ruled_seed(c) and c not in DEV_SEEDS:
            raise SystemExit(f'seed {c} is neither a W17 development seed ({DEV_SEEDS}) nor a ruled one')
        if ruled and not is_ruled_seed(c):
            raise SystemExit(f'--ruled runs the ruled seeds only (got {c})')
    return cohorts


def check_label(label, ruled=False, allowed=None):
    """A ruled label needs --ruled, and --ruled takes only the ruled labels the command may take (`allowed`); an earlier
    increment's ruled label, or any other label ending `-rule`, is refused in every mode."""
    if label in _spent()[1]:
        raise SystemExit(f'{label} is an earlier increment\'s ruled label; W17 never draws from it')
    if label.endswith('-rule') and label not in RULED_LABELS:
        raise SystemExit(f'{label} ends in -rule but is not one of W17\'s ruled labels; refused')
    if label in RULED_LABELS and not ruled:
        raise SystemExit(f'{label} is a ruled label; it runs only with --ruled')
    if ruled and label not in (allowed or RULED_LABELS):
        raise SystemExit(f'--ruled takes the label {" or ".join(allowed or RULED_LABELS)}, not {label}')
    return label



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


# Every repository file W17's rule reports depend on (the code under test, the served path, the page code the census comes from,
# the request writers, the references, the earlier tools imported for their helpers, and this tool).
W17_FILES = (
    'tools/w17_measure.py', 'tools/w6_measure.py', 'tools/w5_measure.py', 'tools/w4_measure.py', 'tools/d61_measure.py',
    'tools/d52_measure.py', 'tools/e3d_measure.py', 'tools/e0_measure.py',
    'demos/mockups/w17_requests.cjs', 'demos/mockups/trajectory/app.js', 'demos/mockups/trajectory/store_request.js',
    'demos/mockups/trajectory/workspace.js', 'demos/mockups/shared/core.js', 'demos/mockups/test_store_parity.cjs',
    'demos/mockups/store_trajectory.py', 'demos/mockups/store_served.py', 'demos/mockups/store_parity.py',
    'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/server.py', 'demos/mockups/match_worker.py',
    'demos/mockups/synthetic/generate.py',
    'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
    'patterns/trajectory_times.py', 'patterns/temporal_stn.py', 'patterns/execution_store.py', 'patterns/store_conditions.py',
    'patterns/store_negatives.py', 'patterns/store_conditions_relative.py', 'patterns/store_conditions_coded.py',
    'patterns/store_conditions_gene.py', 'patterns/store_conditions_counts.py', 'patterns/store_partial.py', 'patterns/api.py',
    'patterns/_resources.py', 'patterns/__init__.py', 'patterns/synthetic_ingest.py', 'patterns/test_trajectory_graph.py',
    'schemas/served-request.schema.json', 'schemas/execution-store-manifest.schema.json')
RESULT_EXCLUDE = {'speed': ('/l1', '/l2', '/l3', '/loads_1min', '/processes'), 'metamorphic': ('/base',),
                  'regeneration': ('/base', '/reports/*/seconds'), 'defects': ('/table/*/*/seconds', '/unplanted/*/seconds')}
PLAN_CORRECTIONS = {
    'k_late_on_last_contact': 'Group K\'s late positive goes strictly after the patient\'s last negation of the concept and before '
                              'last contact (6.2). C007\'s last dev_regression negation is the day before its last contact, so no whole '
                              'day lies strictly between: its late positive is on the last-contact day itself, still strictly after the '
                              'negation and inside its window (which runs to the end of the last-contact day). The fixture accepts '
                              'exactly this case.',
    's3_crafted_window': 'T13 asks for letters coverage that starts after the request window\'s end, with ehr covering. Coverage is the '
                         'span of each source\'s records, so it cannot be trimmed after birth: S3\'s crafted requests take their own '
                         'window, [birth, the day before the first letters record] (about 29 days on the crafted 48, whose first '
                         'letters record is the crafted family/hypothetical letter at birth + 30 days), covered by ehr through a '
                         'crafted ehr dev_regression record at birth + 10 days. Every other crafted request keeps [birth, last '
                         'contact] (6.2).',
}
PLAN_CORRECTIONS['optional_negative_to_s2'] = (
    'Plan 6.1 rules (S5 ii, negative_step_optional). The plant answers R as R−N, so R never ranks above R−N and (ii) cannot '
    'fire; the plan\'s own rule forbids ruling such a pair. S2 catches it (served differs from the evaluator).')
CORRECTIONS_BY_RULE = {'served': ('k_late_on_last_contact', 'optional_negative_to_s2'), 'coverage': ('s3_crafted_window',), 'fixture': ('k_late_on_last_contact',)}


def artifacts():
    return {f: hashlib.sha256((ROOT / f).read_bytes()).hexdigest() for f in W17_FILES if (ROOT / f).is_file()}


def result_digest(report, name):
    import d61_measure as d61
    body = d61.drop_paths({k: v for k, v in report.items() if k not in ('artifacts', 'timings_seconds', 'result_sha256', 'seconds')},
                          RESULT_EXCLUDE.get(name, ()))
    return hashlib.sha256(json.dumps(body, sort_keys=True, default=str).encode()).hexdigest()


def bind(report, name):
    report['artifacts'] = artifacts()
    report['result_sha256'] = result_digest(report, name)
    return report


def finish(args, name, report, started):
    """Records the profile, the plant, the run's seconds and the exit code's inputs, binds the report and writes it."""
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

# name -> (what it plants, the rules it runs under, the rules that must catch it). The ruled pairs are 6.1's; the census and L2's
# criteria are unit-like (at least 1 per cell or class: `UNIT_LIKE`). The engine's and the store's plants are the switches the code
# under test declares (`trajectory_graph.W17_DEFECTS`, `store_negatives.DEFECTS`, `store_conditions._NEGATIVES_DEFECT`,
# `store_trajectory._W17_DEFECT`); the others are patched from here on a named seam (`planted`); the page's are w8's swaps.
PLANTS = {
    # S1, S4: the engine
    'polarity_ignored': ('a negative step matches positive records of its concept', ('reference', 'worlds'), ('reference', 'worlds')),
    'negative_counted_as_x': ('a negative record counts as a record of X for a W6 absence', ('reference', 'worlds'), ('reference', 'worlds')),
    # S2: the store
    'negatives_not_loaded': ('the store loads no negative row', ('served',), ('served',)),
    'negative_time_d30': ('a letter negation timed by D30\'s backward range', ('served',), ('served',)),
    'coded_only_keeps_letter_negatives': ('coded only keeps the letter negatives', ('served',), ('served',)),
    'prune_drops_negative_patients': ('the candidates keep only patients with a positive record of the concept', ('served',), ('served',)),
    'negative_description_missing': ('a bound negative is described without its date and evidence', ('served',), ('served',)),
    'negatives_not_renamed': ('the trusted path skips the rename: negative rows bind no negative step', ('served',), ('served',)),
    'gene_letter_negation_counted': ('a letter negation of a gene counts', ('served',), ('served',)),
    'negative_closure_upward': ('descendants\' negations document a concept absent', ('served',), ('served',)),
    'hypothetical_or_family_kept': ('hypothetical and family mentions count as negations', ('served',), ('served',)),
    'superseded_note_negation_kept': ('a superseded note\'s negation counts', ('served',), ('served',)),
    'gene_negative_after_finding': ('a negative report after a finding counts', ('served',), ('served',)),
    'gene_benign_not_negative': ('benign and likely benign are not negatives', ('served',), ('served',)),
    'exclusions_applied_to_negative': ('D18 applied to a negative step', ('served',), ('served',)),
    'undetermined_ignored_for_negative_gene': ('an undetermined record is no excluded record of a negative gene step', ('served',), ('served',)),
    # S3
    'coverage_by_positive_sources': ('a negative step recorded by its concept\'s positive sources', ('coverage',), ('coverage',)),
    'negative_coverage_ignored': ('a negative step\'s coverage is not checked', ('coverage',), ('coverage',)),
    # S5
    'context_negatives_id_always': ('a request without a negative step carries `negatives_id`', ('metamorphic',), ('metamorphic',)),
    'translator_writes_present': ('the translator writes `polarity: "present"` on positive steps', ('metamorphic',), ('metamorphic',)),
    # plan 6.1 rules it under S5 (ii); it answers R as R−N, never better, so (ii) cannot fire on it: moved to S2 (pending the
    # coordinator's ruling; plan correction `optional_negative_to_s2`)
    'negative_step_optional': ('a negative step is optional: a patient it rules out is answered without it', ('served', 'metamorphic'), ('served',)),
    'negative_concept_falls_back_positive': ('a negative step on a concept no source documents absent binds positive records',
                                             ('metamorphic',), ('metamorphic',)),
    'partial_keeps_negative': ('every D61 sub-request keeps the negative steps', ('metamorphic',), ('metamorphic',)),
    # U1
    'search_budget_one': ('a negative request searches with a budget of one', ('unresolved',), ('unresolved',)),
    # C: the page (unit-like)
    'page_negative_as_positive': ('the page matches a negative step on positive items', ('census',), ('census',)),
    'translator_drops_polarity': ('the translator drops `polarity`', ('census',), ('census',)),
    'page_gene_nrv_only': ('the page\'s negative builder takes NRV only', ('census',), ('census',)),
    'page_event_window_answers': ('the page answers an event-placed window with a negative step', ('census',), ('census',)),
    'page_negative_counted_as_x': ('the page counts a negative item as X for a W6 absence', ('census',), ('census',)),
    # L2 (unit-like)
    'slow_negative_loader': ('the negative rows load slowly', ('speed',), ('speed',)),
}
# T28 (4): page_negative_counted_as_x stays a counted pair (development: about 43 items per cohort on the N-first absence
# variant, projected about 1,375 on the ruled cohorts), so it needs 30 items like any other
UNIT_LIKE = {(p, 'census') for p in PLANTS if PLANTS[p][1] == ('census',) and p != 'page_negative_counted_as_x'} | \
    {('slow_negative_loader', 'speed'), ('search_budget_one', 'unresolved')}
# (search_budget_one, unresolved) is unit-like (team-lead's ruling, 2026-12-29): U1 fails per request, so a request gives at most one
# item, and only the crafted pass's absence-endpoint requests need more than one search node (8 failing requests, all crafted, on D's
# reduced input; 0 on the page and the seeds). Its catch is `test_w17_measure.UnresolvedTests` (a hand fixture), and D needs >= 1.
ENGINE_PLANTS = ('polarity_ignored', 'negative_counted_as_x', 'negatives_not_renamed')
STORE_PLANTS = ('negatives_not_loaded', 'negative_time_d30', 'hypothetical_or_family_kept', 'gene_letter_negation_counted',
                'gene_negative_after_finding', 'gene_benign_not_negative', 'coded_only_keeps_letter_negatives',
                'negative_closure_upward', 'prune_drops_negative_patients', 'exclusions_applied_to_negative',
                'undetermined_ignored_for_negative_gene', 'superseded_note_negation_kept', 'negative_description_missing',
                'coverage_by_positive_sources', 'negative_coverage_ignored')
PAGE_PLANTS = ('page_negative_as_positive', 'translator_drops_polarity', 'page_gene_nrv_only', 'page_event_window_answers',
               'page_negative_counted_as_x', 'translator_writes_present')


def unbound(name, why):
    raise SystemExit(f'plant {name} is not bound: {why} (bind the plant; a plant never passes by silence)')


@contextlib.contextmanager
def planted(name):
    """Plants `name` for the block (None: nothing). Each switch is checked to exist first."""
    if name is None:
        yield
        return
    undo = []

    def patch(module, attr, value):
        if not hasattr(module, attr):
            unbound(name, f'{module.__name__} has no {attr}')
        undo.append((module, attr, getattr(module, attr)))
        setattr(module, attr, value)
    try:
        if name in ENGINE_PLANTS:
            TG = code('patterns.trajectory_graph')
            if name not in TG.W17_DEFECTS:
                unbound(name, 'trajectory_graph.W17_DEFECTS does not list it')
            patch(TG, '_W17_DEFECT', name)
        elif name in STORE_PLANTS:
            SN = code('patterns.store_negatives')
            if name not in SN.DEFECTS:
                unbound(name, 'store_negatives.DEFECTS does not list it')
            patch(SN, '_DEFECT', name)
        elif name == 'context_negatives_id_always':
            patch(code('patterns.store_conditions'), '_NEGATIVES_DEFECT', name)
        elif name == 'partial_keeps_negative':
            patch(code('store_trajectory'), '_W17_DEFECT', name)
        elif name in ('negative_step_optional', 'negative_concept_falls_back_positive', 'search_budget_one', 'slow_negative_loader'):
            _plant_from_here(name, patch)
        elif name in PAGE_PLANTS:
            pass                    # applied by the node processes' preload (`page_planted`), entered by the rule that runs it
        else:
            unbound(name, 'no seam')
        yield
    finally:
        for module, attr, value in reversed(undo):
            setattr(module, attr, value)


def _plant_from_here(name, patch):
    """The plants the code under test declares no switch for, patched on a named seam of the dispatcher's negative path
    (`store_negatives.match`):
    - `negative_step_optional`: a patient the answer rules out (`none`) is answered by the request without its negative steps;
    - `negative_concept_falls_back_positive`: a negative step whose concept no source documents absent is asked as a positive one;
    - `search_budget_one`: the search budget is 1;
    - `slow_negative_loader`: each negative request waits 5 ms per candidate patient before answering (L2's class demonstration)."""
    SN = code('patterns.store_negatives')
    real = SN.match

    def drop_negatives(query):
        neg = negative_ids(query)
        q = {**query, 'steps': [s for s in query['steps'] if s['id'] not in neg],
             'relations': [r for r in query.get('relations', []) if r['from'] not in neg and r['to'] not in neg],
             'relaxations': [x for x in query.get('relaxations', []) if x.get('step') not in neg]}
        return q

    def match(store, query, windows, detail='full', chunk=None, workers=1, conditions=None):
        args = (detail,) if chunk is None else (detail, chunk)
        if name == 'search_budget_one':
            return real(store, {**query, 'search_budget': 1}, windows, *args, workers=workers, conditions=conditions)
        if name == 'slow_negative_loader':
            time.sleep(0.005 * sum(1 for w in windows.values() if w is not None))
            return real(store, query, windows, *args, workers=workers, conditions=conditions)
        if name == 'negative_concept_falls_back_positive':
            side = SN.open_sidecar(store)
            documented = {r['concept'] for rows in side.rows.values() for r in rows} if hasattr(side, 'rows') else set()
            steps = [({k: v for k, v in s.items() if k != 'polarity'} if s.get('polarity') == ABSENT and s['concept'] not in documented
                      else s) for s in query['steps']]
            query = {**query, 'steps': steps}
            if not negative_ids(query):
                return code('patterns.store_conditions').match(store, query, windows, detail, workers=workers, conditions=conditions)
            return real(store, query, windows, *args, workers=workers, conditions=conditions)
        out = real(store, query, windows, *args, workers=workers, conditions=conditions)
        nones = {r['patient_id'] for r in out['results'] if r['status'] == 'none'}
        if not nones:
            return out
        other = code('patterns.store_conditions').match(store, drop_negatives(query),
                                                         {pid: (w if pid in nones else None) for pid, w in windows.items()},
                                                         detail, workers=workers, conditions=conditions)
        by = {r['patient_id']: r for r in other['results']}
        return {**out, 'results': [by.get(r['patient_id'], r) if r['patient_id'] in nones else r for r in out['results']]}
    patch(SN, 'match', match)


def plant_of(args, rule):
    """The plant a rule runs under (None: none); a plant must list the rule unless --any-rule."""
    name = getattr(args, 'plant', None)
    if name is None:
        return None
    if name not in PLANTS:
        raise SystemExit(f'unknown plant {name}')
    if rule not in PLANTS[name][1] and not getattr(args, 'any_rule', False):
        raise SystemExit(f'plant {name} runs under {PLANTS[name][1]}, not {rule} (pass --any-rule to try it)')
    return name


# --- dates (the cohort file's own clock: ISO days and minutes) ------------------------------------------------------------------------

def day_of(text):
    return dt.date.fromisoformat(text[:10])


def iso(day, hhmm='00:00'):
    return f'{day.isoformat()}T{hhmm}'


def mid(a, b):
    """The day halfway between two days (rounded down)."""
    return a + (b - a) // 2


def frac(a, b, f):
    return a + dt.timedelta(days=int((b - a).days * f))


# --- the crafted pass (6.2) ---------------------------------------------------------------------------------------------------------

CRAFTED_SOURCE_LETTERS = 'letters'
CRAFTED_SOURCE_EHR = 'ehr'
CRAFTED_SOURCE_GENETICS = 'genetics'
PARENT = 'developmental_concern'          # the hierarchy: the parent of dev_regression (6.2), cohort-wide
LETTER_CONCEPTS = ('dev_regression', 'hypomelanotic_macule', PARENT)     # group K's three letter concepts
CHAIN_GENE = 'CDKL5'                       # NRV -> pathogenic -> NRV, linked by `supersedes` (T10)
BENIGN_GENE = 'SCN1A'                      # benign and likely benign results (the census's gene cells, `page_gene_nrv_only`)
UNDETERMINED_GENE = 'SCN1A'                # an unclassified record per patient (C9)
OVERLAP_GENE = 'SMN1'                      # two NRV records of one gene with overlapping ranges (the gene unit)
LETTER_GENE = 'PCDH19'                     # a letter negation of a gene, with no structured negative
EXCLUDED_CONCEPT = 'dev_regression'        # excluded records (as W6's `craft_excluded`), in the pass's own store
CRAFTED_REASON = 'w17_crafted'
K_SUFFIX = '-k'
K_BRACKET_NAME = re.compile(r'^bracket \S+ N (any|first|last) P (any|first)$')   # `bracket_requests`' names
K_BOUND = 648                              # T4: 3 x (24 AP x 6 + 24 PAP x 3)
AP_PER_K = 24
CRAFTED_INPUTS = ('family_hypothetical', 'superseded_negation', 'hierarchy', 'letter_gene_negation', 'chain_nrv_path_nrv',
                  'benign', 'likely_benign', 'undetermined_early', 'undetermined_late', 'two_nrv_overlapping',
                  'excluded_dev_regression', 'ehr_positive_early')
HGNC = {'CDKL5': 'CDKL5', 'SCN1A': 'SCN1A', 'SMN1': 'SMN1', 'PCDH19': 'PCDH19'}


def _codes(concepts):
    """{concept: (system, code)} of each concept's first coding (the converter maps a record's coding back to its concept)."""
    return {cid: (c['codings'][0]['system'], c['codings'][0]['code']) for cid, c in concepts.items() if c.get('codings')}


def _note(pid, rid, day, mentions, label='Clinic letter (W17 crafted)', supersedes=None, status=None, recorded_days=0):
    """A crafted letter in the generator's record shape: its text is the mentions' texts joined, each span its own."""
    text, spans = '', []
    for m in mentions:
        if text:
            text += ' '
        spans.append([len(text), len(text) + len(m['text'])])
        text += m['text']
    rec_day = day + dt.timedelta(days=recorded_days)
    out = {'record_id': rid, 'source': CRAFTED_SOURCE_LETTERS, 'kind': 'note', 'truth_event_id': None, 'label_as_recorded': label,
           'occurred': {'earliest': iso(day), 'latest': iso(day, '23:59'), 'precision': 'day', 'as_written': day.isoformat()},
           'recorded_at': iso(rec_day, '20:00'), 'available_at': iso(rec_day, '21:00'), 'text': text, 'language': 'en',
           'mentions': [{'span': s, 'text': m['text'], 'concept': m['concept'], 'assertion': m['assertion'],
                         'experiencer': m['experiencer'], 'truth_event_id': None} for s, m in zip(spans, mentions)]}
    if supersedes is not None:
        out['supersedes'] = supersedes
    if status is not None:
        out['status'] = status
    return out


def _gene_record(rid, gene, occurred, recorded, classification, supersedes=None, status='final', occurred_to=None):
    """A crafted genetic result: `occurred` the specimen day (or a range to `occurred_to`), `recorded` its report's day."""
    to = occurred_to or occurred
    out = {'record_id': rid, 'source': CRAFTED_SOURCE_GENETICS, 'kind': 'genetic_result', 'truth_event_id': None,
           'coding': {'system': 'HGNC', 'code': HGNC[gene], 'display': gene},
           'label_as_recorded': f'{gene}: {classification or "unclassified"} (W17 crafted)',
           'occurred': {'earliest': iso(occurred), 'latest': iso(to, '23:59'), 'precision': 'day' if to == occurred else 'approximate',
                        'as_written': occurred.isoformat()},
           'recorded_at': iso(recorded, '10:00'), 'available_at': iso(recorded, '11:00'), 'status': status,
           'attributes': {'gene': gene, 'classification': classification, 'method': 'W17 crafted panel',
                          'specimen_collected': occurred.isoformat()}}
    if supersedes is not None:
        out['supersedes'] = supersedes
    return out


def _positive(rid, concept, day, codes, source=CRAFTED_SOURCE_EHR):
    system, value = codes[concept]
    return {'record_id': rid, 'source': source, 'kind': 'condition', 'truth_event_id': None,
            'coding': {'system': system, 'code': value, 'display': concept}, 'label_as_recorded': f'{concept} (W17 crafted)',
            'occurred': {'earliest': iso(day), 'latest': iso(day, '23:59'), 'precision': 'day', 'as_written': day.isoformat()},
            'recorded_at': iso(day, '12:00'), 'available_at': iso(day, '13:00'), 'status': 'active'}


def _negations(patient, concepts):
    """The days of the patient's letter negations a negative step on any of `concepts` binds (the evaluator's own filter)."""
    records = patient['records']
    gone = {(r['source'], r['supersedes']) for r in records if r.get('supersedes')}
    days = []
    for r in records:
        if r['kind'] != 'note' or (r['source'], r['record_id']) in gone or r.get('status') not in PERFORMED:
            continue
        if any(m.get('assertion') == ABSENT and m.get('experiencer') == 'patient' and m.get('concept') in concepts
               for m in r.get('mentions', [])):
            days.append(day_of(r['occurred']['latest']))
    return sorted(days)


def _positives(patient, concepts, codes):
    """The days of the patient's positive records of `concepts` (present patient mentions, coded records), any source."""
    by_code = {v: k for k, v in codes.items()}
    days = []
    for r in patient['records']:
        if r['kind'] == 'note':
            days += [day_of(r['occurred']['earliest']) for m in r.get('mentions', [])
                     if m.get('assertion') == 'present' and m.get('experiencer') == 'patient' and m.get('concept') in concepts]
        elif r['kind'] != 'genetic_result':
            c = by_code.get(((r.get('coding') or {}).get('system'), (r.get('coding') or {}).get('code')))
            if c in concepts:
                days.append(day_of(r['occurred']['earliest']))
    return sorted(days)


def _clone(patient):
    """A group-K clone: a new id (`<id>-k`), every record id (and `supersedes`) suffixed likewise; no other change."""
    out = copy.deepcopy(patient)
    out['patient_id'] = patient['patient_id'] + K_SUFFIX
    for r in out['records']:
        r['record_id'] = r['record_id'] + K_SUFFIX
        if r.get('supersedes'):
            r['supersedes'] = r['supersedes'] + K_SUFFIX
        r['truth_event_id'] = None
    out['truth'] = {'condition_group': (patient.get('truth') or {}).get('condition_group'), 'events': []}
    return out


def crafted_cohort(page):
    """(cohort, manifest): the crafted cohort of plan 6.2 built from the page cohort `page` (a dict), deterministic.

    The original 48 keep their ids and carry every crafted input except group K's; group K is the 48 clones (`<id>-k`) carrying
    only group K's inputs. The hierarchy (`developmental_concern`, the parent of dev_regression) is the cohort's, so it holds for
    both. The excluded dev_regression records live in the pass's own store (`craft_store`), listed in the manifest."""
    cohort = copy.deepcopy(page)
    concepts = cohort['concepts']
    concepts[PARENT] = {'label': 'Developmental concern (W17 crafted)', 'kind': 'phenotype', 'parents': [], 'classes': [],
                        'codings': [{'system': 'local', 'code': 'W17-DEVCONCERN', 'display': 'Developmental concern'}]}
    concepts['dev_regression'] = {**concepts['dev_regression'], 'parents': [PARENT]}
    codes = _codes(concepts)
    originals = sorted(cohort['patients'], key=lambda p: p['patient_id'])
    manifest = {'rule': 'w17_crafted_v1', 'page_sha256': hashlib.sha256(json.dumps(page, sort_keys=True).encode()).hexdigest(),
                'patients': {}, 'excluded_rows': [], 'k': {}, 'k_bound': K_BOUND, 'inputs': list(CRAFTED_INPUTS)}
    clones = [_clone(p) for p in originals]           # before the original 48 gain their inputs
    for i, p in enumerate(originals):
        pid = p['patient_id']
        birth, lc = day_of(p['birth_date']), day_of(p['follow_up']['last_contact'])
        notes = sorted(day_of(r['occurred']['latest']) for r in p['records'] if r['kind'] == 'note')
        first, span = notes[0], (lc - notes[0]).days
        rid = lambda k: f'{pid}-W{k:02d}'        # noqa: E731
        add, inputs = [], {}
        # family and hypothetical mentions of dev_regression at birth + 30 days (they move the `first` negative if kept)
        d_fh = birth + dt.timedelta(days=30)
        add.append(_note(pid, rid(1), d_fh, [
            {'text': 'Family history: no developmental regression in the father.', 'concept': 'dev_regression',
             'assertion': ABSENT, 'experiencer': 'family'},
            {'text': 'Watch for any regression of skills.', 'concept': 'dev_regression', 'assertion': 'hypothetical',
             'experiencer': 'patient'}]))
        inputs['family_hypothetical'] = {'day': d_fh.isoformat(), 'record': rid(1)}
        # a negation superseded by an amendment without it, at birth + 45 days
        d_sup = birth + dt.timedelta(days=45)
        add.append(_note(pid, rid(2), d_sup, [{'text': 'No regression of motor or language skills.', 'concept': 'dev_regression',
                                               'assertion': ABSENT, 'experiencer': 'patient'}]))
        add.append(_note(pid, rid(3), d_sup, [{'text': 'Amended: review deferred.', 'concept': 'feeding_difficulty',
                                               'assertion': 'possible', 'experiencer': 'patient'}],
                         label='Clinic letter, amended (W17 crafted)', supersedes=rid(2), status='amended', recorded_days=2))
        inputs['superseded_negation'] = {'day': d_sup.isoformat(), 'record': rid(2), 'amendment': rid(3)}
        # the hierarchy's negation, late (after every dev_regression negation): "no developmental concerns"
        d_h = lc - dt.timedelta(days=7)
        add.append(_note(pid, rid(4), d_h, [{'text': 'No developmental concerns.', 'concept': PARENT, 'assertion': ABSENT,
                                             'experiencer': 'patient'}]))
        inputs['hierarchy'] = {'day': d_h.isoformat(), 'record': rid(4)}
        # a letter negation of a gene, with no structured negative of it
        d_lg = frac(first, lc, 0.5)
        add.append(_note(pid, rid(5), d_lg, [{'text': 'No relevant variant in PCDH19.', 'concept': 'gene:' + LETTER_GENE,
                                              'assertion': ABSENT, 'experiencer': 'patient'}]))
        inputs['letter_gene_negation'] = {'day': d_lg.isoformat(), 'record': rid(5)}
        # NRV -> pathogenic -> NRV, linked by `supersedes`: only the first report is a negative
        t0 = frac(first, lc, 0.30)
        t1, t2, t3 = frac(first, lc, 0.33), frac(first, lc, 0.40), frac(first, lc, 0.47)
        add.append(_gene_record(rid(6), CHAIN_GENE, t0, t1, 'no relevant variant'))
        add.append(_gene_record(rid(7), CHAIN_GENE, t0, t2, 'pathogenic', supersedes=rid(6), status='amended'))
        add.append(_gene_record(rid(8), CHAIN_GENE, t0, t3, 'no relevant variant', supersedes=rid(7), status='amended'))
        inputs['chain_nrv_path_nrv'] = {'reports': [t1.isoformat(), t2.isoformat(), t3.isoformat()], 'records': [rid(6), rid(7), rid(8)]}
        # a benign (even) or likely benign (odd) SCN1A result
        d_b = frac(first, lc, 0.45)
        klass = 'benign' if i % 2 == 0 else 'likely benign'
        add.append(_gene_record(rid(9), BENIGN_GENE, d_b, d_b, klass))
        inputs['benign' if i % 2 == 0 else 'likely_benign'] = {'day': d_b.isoformat(), 'record': rid(9)}
        # an unclassified SCN1A record: early on even patients (it can displace a `first`), late on odd ones (a `last`)
        d_u = frac(first, lc, 0.10 if i % 2 == 0 else 0.90)
        add.append(_gene_record(rid(10), UNDETERMINED_GENE, d_u, d_u, None))
        inputs['undetermined_early' if i % 2 == 0 else 'undetermined_late'] = {'day': d_u.isoformat(), 'record': rid(10)}
        # two NRV records of one gene with overlapping ranges (the gene unit is the record)
        d_o = frac(first, lc, 0.60)
        add.append(_gene_record(rid(11), OVERLAP_GENE, d_o, d_o + dt.timedelta(days=4), 'no relevant variant',
                                occurred_to=d_o + dt.timedelta(days=10)))
        add.append(_gene_record(rid(12), OVERLAP_GENE, d_o + dt.timedelta(days=5), d_o + dt.timedelta(days=20), 'no relevant variant',
                                occurred_to=d_o + dt.timedelta(days=15)))
        inputs['two_nrv_overlapping'] = {'records': [rid(11), rid(12)]}
        # a positive dev_regression record in ehr at birth + 10 days (ehr then records dev_regression; S3's window below)
        d_e = birth + dt.timedelta(days=10)
        add.append(_positive(rid(13), 'dev_regression', d_e, codes))
        inputs['ehr_positive_early'] = {'day': d_e.isoformat(), 'record': rid(13)}
        # excluded dev_regression records: in the pass's own store (`craft_store`), one row per patient
        d_x = frac(first, lc, 0.65)
        manifest['excluded_rows'].append({'patient_id': pid, 'concept': EXCLUDED_CONCEPT, 'day': d_x.isoformat()})
        inputs['excluded_dev_regression'] = {'day': d_x.isoformat()}
        p['records'] = p['records'] + add
        # S3 (T13): the window that ends before the letters' coverage starts (the letters' first record), with ehr covering
        letters_first = min(day_of(r['occurred']['earliest']) for r in p['records'] if r['source'] == CRAFTED_SOURCE_LETTERS)
        manifest['patients'][pid] = {'group': 'original', 'birth': birth.isoformat(), 'last_contact': lc.isoformat(),
                                     'inputs': inputs, 's3_window_end': (letters_first - dt.timedelta(days=1)).isoformat()}
    # group K: AP on the first 24 clean clones in id order, PAP on the rest (T4)
    clean = [c for c in clones if not _positives(c, ('dev_regression', 'hypomelanotic_macule'), codes)]
    ap = {c['patient_id'] for c in clean[:AP_PER_K]}
    for c in clones:
        pid = c['patient_id']
        birth, lc = day_of(c['birth_date']), day_of(c['follow_up']['last_contact'])
        notes = sorted(day_of(r['occurred']['latest']) for r in c['records'] if r['kind'] == 'note')
        d_k = mid(notes[0], lc)
        rid = lambda k: f'{pid}-W{k:02d}'        # noqa: E731
        add = [_note(pid, rid(1), d_k, [
            {'text': 'No regression of motor or language skills.', 'concept': 'dev_regression', 'assertion': ABSENT, 'experiencer': 'patient'},
            {'text': 'Skin examination: no hypomelanotic macules.', 'concept': 'hypomelanotic_macule', 'assertion': ABSENT,
             'experiencer': 'patient'},
            {'text': 'No developmental concerns.', 'concept': PARENT, 'assertion': ABSENT, 'experiencer': 'patient'}])]
        c['records'] = c['records'] + add
        entry = {'group': 'K', 'clone_of': pid[:-len(K_SUFFIX)], 'birth': birth.isoformat(), 'last_contact': lc.isoformat(),
                 'd_k': d_k.isoformat(), 'assignment': 'AP' if pid in ap else 'PAP', 'placements': {}}
        k = 2
        for concept in LETTER_CONCEPTS:
            binds = {concept} | ({PARENT} if concept == 'dev_regression' else set())   # the closure: an ancestor's negation binds
            negs = _negations(c, binds)
            late = mid(negs[-1], lc)
            if late <= negs[-1]:       # no whole day between (C007): the last-contact day, inside the window (K_LATE_ON_LAST_CONTACT)
                late = lc
            placements = {'last_negation': negs[-1].isoformat(), 'late_positive': late.isoformat(),
                          'late_interval': [negs[-1].isoformat(), lc.isoformat()]}
            c['records'].append(_positive(rid(k), concept, late, codes))
            k += 1
            if entry['assignment'] == 'PAP':
                early = mid(birth, negs[0])
                placements.update(first_negation=negs[0].isoformat(), early_positive=early.isoformat(),
                                  early_interval=[birth.isoformat(), negs[0].isoformat()])
                c['records'].append(_positive(rid(k), concept, early, codes))
                k += 1
            entry['placements'][concept] = placements
        manifest['k'][pid] = entry
        manifest['patients'][pid] = entry
    cohort['patients'] = originals + clones
    manifest['ap'] = sorted(ap)
    manifest['clean'] = [c['patient_id'] for c in clean]
    return cohort, manifest


def placements_fit(manifest):
    """6.2's fixture, first half: every K placement strictly inside its interval (a day apart from each end), and D_K inside
    [first letter, last contact]. Returns the misfits (empty: all fit)."""
    bad = []
    for pid, e in manifest['k'].items():
        lc = day_of(e['last_contact'])
        if not day_of(e['d_k']) < lc:
            bad.append([pid, 'd_k', e['d_k']])
        for concept, pl in e['placements'].items():
            for which in ('late', 'early'):
                if f'{which}_positive' not in pl:
                    continue
                lo, hi = (day_of(x) for x in pl[f'{which}_interval'])
                at = day_of(pl[f'{which}_positive'])
                # strictly inside; the late positive may sit on the last-contact day when no whole day is between
                # (K_LATE_ON_LAST_CONTACT: C007's last negation is the day before its last contact)
                if not (lo < at < hi or (which == 'late' and lo < at == hi)):
                    bad.append([pid, concept, which, pl[f'{which}_interval'], pl[f'{which}_positive']])
    # T27: S3's crafted window, [birth, the day before the first letters record] (ends inclusive), holds the ehr record at
    # birth + 10 days, so ehr covers it while letters do not
    for pid, e in manifest['patients'].items():
        if 's3_window_end' not in e:
            continue
        ehr = e['inputs']['ehr_positive_early']['day']
        if not day_of(e['birth']) <= day_of(ehr) <= day_of(e['s3_window_end']):
            bad.append([pid, 's3 window', ehr, e['s3_window_end']])
    return bad


def crafted_bytes(page_path=None):
    """The crafted cohort and manifest as written (sorted keys, two-space indent): byte-stable."""
    page = json.loads(Path(page_path or page_cohort()).read_text())
    cohort, manifest = crafted_cohort(page)
    return (json.dumps(cohort, indent=1, ensure_ascii=False) + '\n').encode(), \
        (json.dumps(manifest, indent=1, sort_keys=True, ensure_ascii=False) + '\n').encode()


def craft(args):
    cohort_bytes, manifest_bytes = crafted_bytes(getattr(args, 'page', None))
    Path(args.output).write_bytes(cohort_bytes)
    if getattr(args, 'manifest', None):
        Path(args.manifest).write_bytes(manifest_bytes)
    manifest = json.loads(manifest_bytes)
    print(json.dumps({'cohort': args.output, 'cohort_sha256': hashlib.sha256(cohort_bytes).hexdigest(),
                      'manifest_sha256': hashlib.sha256(manifest_bytes).hexdigest(), 'patients': len(manifest['patients']),
                      'ap': len(manifest['ap']), 'misfits': placements_fit(manifest)}))
    return 0


def window_of(entry):
    """A crafted patient's own window, [birth, the end of the last-contact day], in minutes from birth (the served clock)."""
    return {'start': 0, 'end': (day_of(entry['last_contact']) - day_of(entry['birth'])).days * DAY_MINUTES + DAY_MINUTES - 1}


def craft_store(tmp, name='crafted'):
    """The crafted pass's own store: the crafted cohort written under `tmp`, built (with its sidecar) in its own root, and its
    `excluded_records` extended by the manifest's rows (one day long, reason `w17_crafted`), as W6's `craft_excluded` did. Never
    the served store, never a ruled seed. Returns a `w4.Cohort` with `.manifest`."""
    si = code('patterns.synthetic_ingest')
    cohort_bytes, manifest_bytes = crafted_bytes()
    path = Path(tmp) / f'cohort-{name}.json'
    path.write_bytes(cohort_bytes)
    cohort = w4.Cohort(name, path, Path(tmp) / f'root-{name}', [], {}, {})
    cohort.manifest = json.loads(manifest_bytes)
    idx = dict((pid, i) for i, pid in cohort.store.query('SELECT patient_idx, patient_id FROM patients'))
    rows = [(idx[r['patient_id']], CRAFTED_REASON, r['concept'], si.micros(iso(day_of(r['day']))),
             si.micros(iso(day_of(r['day']), '23:59')), CRAFTED_REASON, 1) for r in cohort.manifest['excluded_rows']]
    cohort.store.db.executemany('INSERT INTO excluded_records (patient_idx, source, concept, start_lo, start_hi, reason, n) '
                                'VALUES (?, ?, ?, ?, ?, ?, ?)', rows)
    cohort.crafted_rows = len(rows)
    return cohort


def neg_step(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'occurrence': occurrence, 'polarity': ABSENT}


def pos_step(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'occurrence': occurrence}


def request(steps, relations=(), windows=None, conditions=None, scope='within', budget='0', relaxations=(),
            search_budget=HOSTED_SEARCH_BUDGET, **extra):
    """A served request body (minutes from birth), as the page's translator writes one."""
    return {'query': {'profile': 'trajectory-graph-1.0', 'scope': scope, 'budget': budget, 'steps': list(steps),
                      'relations': list(relations), 'relaxations': list(relaxations), 'search_budget': search_budget},
            'conditions': conditions, 'windows': windows or {}, **extra}


def before(a, b, rid='r'):
    """`a` before `b` (an `after` relation from a to b, no maximum)."""
    return {'id': rid, 'kind': 'after', 'from': a, 'to': b, 'min': 0}


def bracket_requests(windows):
    """Group K's 18 letter bracket requests (6.3): 3 letter concepts x N any/first/last x P any/first, "X documented absent (N),
    then X (P), N before P", under stated findings."""
    out = []
    for concept in LETTER_CONCEPTS:
        for n_occ in ('any', 'first', 'last'):
            for p_occ in ('any', 'first'):
                out.append((f'bracket {concept} N {n_occ} P {p_occ}',
                            request([neg_step('N', concept, n_occ), pos_step('P', concept, p_occ)], [before('N', 'P')], windows)))
    return out


def both_bound(r):
    """A result with N and P both bound: exact or possible, its binding naming both."""
    return r['status'] in FOUND and {'N', 'P'} <= set((r.get('binding') or {}).keys())


def fixture_check(cohort):
    """6.2's fixture on the crafted store: the placements (`placements_fit`), and the 18 letter bracket requests on group K
    (each K patient's own window), exactly K_BOUND results with N and P both bound (AP 6, PAP 3 per patient and concept)."""
    man = cohort.manifest
    windows = {pid: window_of(e) for pid, e in man['patients'].items()}
    out = {'misfits': placements_fit(man), 'bound': 0, 'per_request': {}, 'unexpected': []}
    expected = {'AP': {'any': 2, 'first': 2, 'last': 2}, 'PAP': {'any': 1, 'first': 1, 'last': 1}}
    for name, spec in bracket_requests(windows):
        answer, refused = cohort.served(copy.deepcopy(spec))
        if answer is None:
            out['unexpected'].append([name, 'refused', refused])
            continue
        n_occ, p_occ = name.split(' N ')[1].split(' P ')
        got = 0
        for r in answer['results']:
            e = man['k'].get(r['patient_id'])
            if e is None:
                continue
            bound = both_bound(r)
            got += bound
            want = e['assignment'] == 'AP' or p_occ == 'any'
            if bound != want:
                out['unexpected'].append([name, r['patient_id'], e['assignment'], r['status'], r.get('reason')])
        out['per_request'][name] = got
        out['bound'] += got
    out['ok'] = not out['misfits'] and out['bound'] == K_BOUND and not out['unexpected']
    del expected
    return out


def fixture(args):
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix='w17-fixture-') as tmp:
        cohort = craft_store(tmp)
        try:
            report = fixture_check(cohort)
            report['crafted_rows'] = cohort.crafted_rows
        finally:
            cohort.close()
    report['seconds'] = round(time.perf_counter() - started)
    report['k_bound'] = K_BOUND
    print(json.dumps({k: report[k] for k in ('ok', 'bound', 'k_bound', 'misfits', 'seconds')}))
    if getattr(args, 'output', None):
        w4.write(args.output, report)
    return 0 if report['ok'] else 1



# --- the evaluator's negatives: from the cohort file, by this tool's own code (2.1, 2.2, 2.7) ------------------------------------------

_ORIGIN = dt.datetime(1, 1, 1)


def micros(text):
    """Microseconds from 0001-01-01T00:00 to a patient-local ISO time (the store's clock, written again here)."""
    delta = dt.datetime.fromisoformat(text) - _ORIGIN
    return (delta.days * 86_400 + delta.seconds) * 1_000_000 + delta.microseconds


def flat(concept):
    return list(concept) if isinstance(concept, (list, tuple)) else [concept]


class Negatives:
    """Every negative record of a cohort file, by the plan's definition (2.1, 2.2, 2.7) and this tool's own code:
    - (L) a note's mention with assertion `absent` and experiencer `patient`, of a concept that is not a gene, in a performed note
      no record of the same source supersedes; a point within the note's `occurred` range; id `<source>/<record_id>#n<i>`, i the
      mention's position;
    - (G) per coded genetic result (a record no other supersedes, with every record it supersedes): its reports in order of
      `recorded_at`, then supersession order (oldest first); each report classified NRV, benign or likely benign before the first
      other report is a negative, a point at its `recorded_at`; id `<source>/<record_id>#g<k>`, k its position in that order.
      The first other report: a finding (one of D38's four classes) ends the negatives; a missing or unknown classification makes
      the record undetermined, an excluded record of a negative gene step from its earliest to its latest report (C9).
    `rows[pid]`: [{id, source, kind, concept, lo, hi, evidence}]; `undetermined[pid]`: [{concept, lo, hi, record}]."""

    FINDINGS = ('pathogenic', 'likely pathogenic', 'uncertain significance', 'homozygous deletion')

    def __init__(self, cohort):
        self.rows, self.undetermined, self._recorders = defaultdict(list), defaultdict(list), {}
        codes = {}
        for cid, c in cohort['concepts'].items():
            for coding in c.get('codings', []):
                codes[(coding['system'], coding['code'])] = cid
        for patient in cohort['patients']:
            pid, records = patient['patient_id'], patient['records']
            gone = {(r['source'], r['supersedes']) for r in records if r.get('supersedes')}
            by_id = {(r['source'], r['record_id']): r for r in records}
            for r in records:
                if r['kind'] != 'note' or (r['source'], r['record_id']) in gone or r.get('status') not in PERFORMED:
                    continue
                lo, hi = micros(r['occurred']['earliest']), micros(r['occurred']['latest'])
                for i, m in enumerate(r.get('mentions') or []):
                    if m.get('assertion') == ABSENT and m.get('experiencer') == 'patient' and not m['concept'].startswith('gene:'):
                        self.rows[pid].append({'id': f"{r['source']}/{r['record_id']}#n{i}", 'source': r['source'], 'kind': 'mention',
                                               'concept': m['concept'], 'lo': lo, 'hi': hi,
                                               'evidence': {'record_id': r['record_id'], 'source': r['source'],
                                                            'span': m.get('span'), 'text': m.get('text')}})
            for r in records:
                if r['kind'] != 'genetic_result' or (r['source'], r['record_id']) in gone or r.get('status') not in PERFORMED:
                    continue
                concept = codes.get(((r.get('coding') or {}).get('system'), (r.get('coding') or {}).get('code')))
                if concept is None:
                    continue
                chain, at = [], r
                while at is not None:
                    chain.append(at)
                    at = by_id.get((at['source'], at['supersedes'])) if at.get('supersedes') else None
                chain.reverse()                       # oldest first
                order = sorted(range(len(chain)), key=lambda i: (micros(chain[i]['recorded_at']), i))
                eid = f"{r['source']}/{r['record_id']}"
                for k, i in enumerate(order):
                    rep = chain[i]
                    klass = (rep.get('attributes') or {}).get('classification')
                    if klass in NEGATIVE_CLASSES:
                        t = micros(rep['recorded_at'])
                        self.rows[pid].append({'id': f'{eid}#g{k}', 'source': r['source'], 'kind': 'genetic_result', 'concept': concept,
                                               'lo': t, 'hi': t, 'evidence': {'record_id': rep['record_id'], 'event_id': eid,
                                                                              'classification': klass,
                                                                              'method': (rep.get('attributes') or {}).get('method')}})
                        continue
                    if klass not in self.FINDINGS:
                        times = [micros(c['recorded_at']) for c in chain]
                        self.undetermined[pid].append({'concept': concept, 'lo': min(times), 'hi': max(times), 'record': eid})
                    break

    def recorders(self, concept, ancestors, kinds=()):
        """The sources documenting absences of `concept` (2.6): those holding, for any patient, a negative row a step on it can bind
        (after left-out kinds). Cohort-wide, as the store's `source_concepts` is."""
        key = (concept, tuple(kinds))
        if key not in self._recorders:
            self._recorders[key] = {r['source'] for pid in self.rows for r in self.binding(pid, concept, ancestors, kinds)}
        return self._recorders[key]

    def binding(self, pid, concept, ancestors, kinds=()):
        """The rows a negative step on `concept` can bind: of the concept or of an ancestor of it (downward), not of a left-out kind."""
        up = {concept} | set(ancestors.get(concept, ()))
        return [r for r in self.rows.get(pid, ()) if r['concept'] in up and r['kind'] not in kinds]


# --- S2's reduction and evaluator -------------------------------------------------------------------------------------------------

def negative_ids(query):
    """The evaluator's own reading of which steps are negative."""
    return {s['id'] for s in query.get('steps', ()) if s.get('polarity') == ABSENT}


def reduce_w17(query, conditions):
    """S2's reduction: each negative step's concept becomes a fresh unit `w17:N/<id>` (carried by the negative rows it binds), its
    polarity kept; then W6's reduction of the positive part (absences' X units, W4's lists and tags, W5's ended units)."""
    q = copy.deepcopy(query)
    nunits = {}
    for s in q['steps']:
        if s.get('polarity') == ABSENT:
            u = f'w17:N/{s["id"]}'
            nunits[u] = s['concept']
            s['concept'] = u
    rq, ended, units, tags, kinds = w6.reduce_w6(q, conditions)
    for u in nunits:
        units.pop(u, None)
    return rq, ended, units, tags, kinds, nunits


def evaluator_patient(snap, negatives, pid, window, rq, ended, units, tags, kinds, nunits):
    """The patient as the engine reads the reduced request: W6's positive part (the snapshot's events by the evaluator's own SQL),
    plus each negative row a negative step binds, as a point event with `polarity: "absent"` listing the units of the steps it
    binds (its own variable: no shared one)."""
    patient = w6.engine_patient(snap, pid, window, rq, ended, units, tags, kinds)
    patient['events'] = [e for e in patient['events'] if not any(c in nunits for c in e['concepts'])]
    own = {}
    for u, concept in nunits.items():
        for row in negatives.binding(pid, concept, snap.ancestors, kinds):
            own.setdefault(row['id'], {'id': row['id'], 'concepts': [], 'start': [row['lo'], row['hi']], 'polarity': ABSENT})
            own[row['id']]['concepts'].append(u)
    patient['events'] = patient['events'] + [own[k] for k in sorted(own)]
    return patient


def step_concepts(query, sid, units):
    """A positive step's concepts as the comparability rule reads them: its concept (a list's alternatives) and its widenings."""
    step = next(s for s in query['steps'] if s['id'] == sid)
    out = set()
    for c in flat(step['concept']):
        out |= set(units.get(c, {c}))
    for x in query.get('relaxations', ()):
        if x.get('kind') == 'widen_concept' and x.get('step') == sid:
            for c in flat(x['concept']):
                out |= set(units.get(c, {c}))
    return out


def evaluator_coverage(snap, negatives, pid, window, query, kinds):
    """(reason, uncovered, unrecorded) for a `none` (None: it stands), by the plan's rule (2.6) and the evaluator's own rows: a
    positive step recorded by the sources holding a kept event carrying one of its concepts; a negative step by the sources holding
    a negative row it binds (after left-out kinds); a step is covered when one of its recorders has a coverage period meeting the
    window. The reason: NO_SOURCE_RECORDS_CONCEPT when some step is recorded by no source, else NO_SOURCE_COVERAGE."""
    idx = snap.idx[pid]
    periods = snap.coverage.get(idx, ())
    negative = negative_ids(query)
    uncovered, unrecorded = [], []
    for s in query['steps']:
        if s['id'] in negative:
            sources = negatives.recorders(s['concept'], snap.ancestors, kinds)
        else:
            sources = set()
            for c in step_concepts(query, s['id'], {}):
                sources |= snap.sources(c, kinds)
        if not sources:
            unrecorded.append(s['id'])
        if not any(src in sources and lo <= window['end'] and hi >= window['start'] for src, lo, hi in periods):
            uncovered.append(s['id'])
    if not uncovered:
        return None
    return ('NO_SOURCE_RECORDS_CONCEPT' if unrecorded else 'NO_SOURCE_COVERAGE'), uncovered, unrecorded


def admits(scope, window, lo, hi):
    return w4.admits_start(scope, window, lo, hi)


def evaluator_excluded(snap, negatives, pid, window, query, result):
    """The excluded records each step can see (docs/execution-store.md, "Excluded records", and plan 2.5's C9): a positive step's
    are the snapshot's excluded records of its concepts (through the closure); a negative step's none, except that a negative
    gene step's are the undetermined genetic records of its gene (or an ancestor, as the binding reads). Returns
    {step: [(lo, hi)]} of every such record (unfiltered by scope)."""
    idx = snap.idx[pid]
    negative = negative_ids(query)
    out = {}
    for s in query['steps']:
        if s['id'] in negative:
            if s['concept'].startswith('gene:'):
                up = {s['concept']} | set(snap.ancestors.get(s['concept'], ()))
                out[s['id']] = [(u['lo'], u['hi']) for u in negatives.undetermined.get(pid, ()) if u['concept'] in up]
            continue
        cs = step_concepts(query, s['id'], {})
        out[s['id']] = [(lo, hi) for concepts, lo, hi in snap.excluded.get(idx, ()) if concepts & cs]
    return {k: v for k, v in out.items() if v}


def apply_excluded(query, result, window, records, bound_times):
    """The excluded-records rule on an engine result (after coverage): displacement of a `first`/`last` target (every record, no
    scope filter) -> `not_comparable`; else, where some step reaches a record (its scope admits the start): `none` ->
    `not_comparable`, `relaxed` -> `unresolved` (`complete: false`), `possible` -> `complete: false`; `exact` stands. Returns
    (status, reason, excluded_steps) as the evaluator predicts them (None: unchanged)."""
    if not records:
        return None
    steps = {s['id']: s for s in query['steps']}
    scope = query.get('scope', 'any')
    binding = result.get('binding') or next((result[k].get('binding') for k in ('relaxed_match', 'unverified_match')
                                            if isinstance(result.get(k), dict)), None) or {}
    displaced = []
    for sid, recs in sorted(records.items()):
        occ = steps[sid].get('occurrence', 'any')
        if occ not in ('first', 'last') or sid not in binding or sid not in bound_times:
            continue
        lo, hi = bound_times[sid]
        if any((rlo <= hi) if occ == 'first' else (rhi >= lo) for rlo, rhi in recs):
            displaced.append(sid)
    if displaced:
        return 'not_comparable', EXCLUDED_REASON, displaced
    reach = sorted(sid for sid, recs in records.items() if any(admits(scope, window, lo, hi) for lo, hi in recs))
    if not reach:
        return None
    status = result['status']
    if status == 'none':
        return 'not_comparable', EXCLUDED_REASON, reach
    if status == 'relaxed':
        return 'unresolved', EXCLUDED_REASON, reach
    if status == 'possible':
        return 'possible', EXCLUDED_REASON, reach
    return None


@contextlib.contextmanager
def evaluator_engine(TG):
    """The evaluator's engine: negatives loaded, and any engine plant switched off for the evaluator's own call, so a plant in
    the code under test (`negatives_not_renamed` on the trusted path) reaches the served side only."""
    held = TG._W17_DEFECT
    TG._W17_DEFECT = None
    try:
        with TG.negatives_loaded():
            yield
    finally:
        TG._W17_DEFECT = held


def evaluate(snap, negatives, pid, window, spec_query, conditions, pq, patient, TG):
    """The evaluator's result for one patient: the engine over the reduction, then coverage (a `none` only), then the
    excluded-records rule. Returns (engine result, predicted {status, reason, uncovered, excluded})."""
    with evaluator_engine(TG):
        e = TG.match_prepared(pq, patient, trusted=True)
    kinds = tuple((conditions or {}).get('exclude_kinds') or ())
    out = {'status': e['status'], 'reason': e.get('reason'), 'uncovered': None, 'excluded': None}
    if e['status'] == 'none':
        cov = evaluator_coverage(snap, negatives, pid, window, spec_query, kinds)
        if cov is not None:
            out.update(status='not_comparable', reason=cov[0], uncovered=sorted(cov[1]))
            return e, out
    records = evaluator_excluded(snap, negatives, pid, window, spec_query, e)
    times = {}
    for sid, eid in w4.binding_ids(e.get('binding') or next((e[k].get('binding') for k in ('relaxed_match', 'unverified_match')
                                                              if isinstance(e.get(k), dict)), None) or {}).items():
        ev = next((x for x in patient['events'] if x['id'] == eid), None)
        if ev is not None:
            times[sid] = tuple(ev['start'])
    changed = apply_excluded(spec_query, e, window, records, times)
    if changed is not None:
        out.update(status=changed[0], reason=changed[1], excluded=sorted(changed[2]))
    return e, out



# --- the requests: the census templates (C), mirrored here until `w17_requests.cjs` writes them through the page translator --------

POSITIVE = 'seizure'                   # the plain positive step beside a negative one (a negative gene step beside a seizure, T3)
MEDICINE = 'valproate'                 # the census's medicine (no source documents it absent)
EXTRA_CONCEPTS = ('febrile_seizure', MEDICINE)
TEMPLATES = ('before', 'after', 'bracket', 'first', 'last', 'absence endpoint', 'absence endpoint first', 'partial',
             'event window')
CODED = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}
SETTINGS = {'stated findings': None, 'coded only': CODED}


def cohort_windows(cohort_json):
    """Each patient's own window, [birth, the end of the last-contact day], minutes from birth."""
    out = {}
    for p in cohort_json['patients']:
        lc = (p.get('follow_up') or {}).get('last_contact')
        end = (day_of(lc) - day_of(p['birth_date'])).days if lc else 100 * 365
        out[p['patient_id']] = {'start': 0, 'end': end * DAY_MINUTES + DAY_MINUTES - 1}
    return out


def negated_concepts(negatives):
    return sorted({r['concept'] for rows in negatives.rows.values() for r in rows})


def template_request(template, concept, windows, conditions):
    """One census template on one concept (the census's shapes): N is the negative step on `concept`, A the plain positive step
    (`seizure`), P a positive step on `concept` (the bracket)."""
    n = lambda occ='any': neg_step('N', concept, occ)      # noqa: E731
    a = pos_step('A', POSITIVE)
    c = copy.deepcopy(conditions)
    if template == 'before':
        return request([n(), a], [before('N', 'A')], windows, c)
    if template == 'after':
        return request([a, n()], [before('A', 'N')], windows, c)
    if template == 'bracket':
        return request([n(), pos_step('P', concept)], [before('N', 'P')], windows, c)
    if template in ('first', 'last'):
        return request([n(template)], [], windows, c)
    if template in ('absence endpoint', 'absence endpoint first'):
        # the page's template: N, then no X from N to the window's end; X is N's own concept, or seizure for a gene (T23-T25);
        # with N `first`, later negatives of X lie inside the period (T28 (4))
        x = POSITIVE if concept.startswith('gene:') else concept
        occ = 'first' if template.endswith('first') else 'any'
        return request([n(occ)], [{'id': 'x', 'kind': 'absent', 'from': 'N', 'to': 'END', 'concept': x}], windows, c)
    if template == 'partial':
        return request([n(), a], [before('N', 'A')], windows, c, partial=True)
    if template == 'event window':
        # The store's shape of an event-placed window (D52): a hidden step that places the period's start; the page sends its
        # own shape through the translator. Refused with a negative step (2.5, C3).
        spec = request([pos_step('@index_start', POSITIVE, 'first'), n(), a], [before('N', 'A')], windows, c)
        spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': '@index_start', 'offset': 0}, 'end': None}
        spec['refusal'] = 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED'
        return spec
    raise ValueError(template)


def python_census(cohort_json, negatives):
    """The census's requests as named cases (the cohort's negated concepts plus febrile_seizure and a medicine, x the 8 templates,
    x the 2 settings)."""
    windows = cohort_windows(cohort_json)
    out = []
    for concept in [*negated_concepts(negatives), *EXTRA_CONCEPTS]:
        for template in TEMPLATES:
            for setting, conditions in SETTINGS.items():
                spec = template_request(template, concept, windows, conditions)
                out.append({'name': f'{template} / {concept} / {setting}', 'template': template, 'concept': concept,
                            'setting': setting, **spec})
    return out


# --- S2 (`served`): the served answer against the evaluator ---------------------------------------------------------------------

S2_FLOORS = {'decided negative-step patient-results': 20_000, 'gene-negative exact or possible patient-results': 300,
             'bracket results with N and P bound (group K, stated)': 291}


def served_key(r):
    """What S2 compares of a served result: status; an `unresolved` or `not_comparable` reason; the uncovered and excluded steps;
    a relaxed result's relaxations and certainty; the binding's ids (exact, possible, relaxed)."""
    out = {'status': r['status']}
    if r['status'] in ('unresolved', 'not_comparable'):
        out['reason'] = r.get('reason')
    if r['status'] == 'not_comparable':
        out['uncovered'] = sorted(r.get('uncovered_steps') or ()) or None
        out['excluded'] = sorted(r.get('excluded_steps') or ()) or None
    if r['status'] in ('exact', 'possible', 'relaxed'):
        out['binding'] = w4.binding_ids(r.get('binding'))
    if r['status'] == 'relaxed':
        out['relaxations'] = list(r.get('relaxations') or ())
        out['certainty'] = r.get('certainty')
    return out


def evaluator_key(e, pred):
    out = {'status': pred['status']}
    if pred['status'] in ('unresolved', 'not_comparable'):
        out['reason'] = pred['reason'] if pred['status'] == 'not_comparable' or pred['excluded'] else e.get('reason')
    if pred['status'] == 'not_comparable':
        out['uncovered'] = pred['uncovered']
        out['excluded'] = pred['excluded']
    if pred['status'] in ('exact', 'possible', 'relaxed'):
        out['binding'] = w4.binding_ids(e.get('binding'))
    if pred['status'] == 'relaxed':
        out['relaxations'] = list(e.get('relaxations') or ())
        out['certainty'] = e.get('certainty')
    return out


def description_ok(desc, row, birth):
    """A bound negative's served description (2.3, C7): its id, `polarity: "absent"`, its time (minutes from birth) and its
    evidence: a letter's record id, span and text; a gene negative's classification and method (its report date is its time)."""
    if not isinstance(desc, dict) or desc.get('id') != row['id'] or desc.get('polarity') != ABSENT:
        return False
    start = desc.get('start')
    want = [(row['lo'] - birth) // MINUTE, (row['hi'] - birth) // MINUTE]
    if not isinstance(start, list) or [round(x) for x in start] != want:
        return False
    # The evidence may sit flat on the description or under `evidence` / `gene_report`; a letter's text may be its `display`.
    ev = {**desc, **(desc.get('evidence') or {}), **(desc.get('gene_report') or {})}
    if row['kind'] == 'mention':
        return ev.get('record_id') == row['evidence']['record_id'] and list(ev.get('span') or []) == list(row['evidence']['span']) \
            and ev.get('text', ev.get('display')) == row['evidence']['text'] and bool(ev.get('as_written') or ev.get('date'))
    return ev.get('classification') == row['evidence']['classification'] and bool(ev.get('method'))


def served_cohort(cohort, cases, tally, fails, examples, hook=None):
    """S2 on one cohort: each request with a negative step, each windowed patient's served result against the evaluator (the
    engine over the evaluator's reduction, its coverage and excluded-records rules); each bound negative's description; with
    `partial: true`, each examined patient's largest part against the evaluator's own sub-request (the reference)."""
    TG = code('patterns.trajectory_graph')
    REF = code('patterns.trajectory_graph_reference')
    snap = cohort.snap
    negatives = cohort.negatives
    k_entries = (getattr(cohort, 'manifest', None) or {}).get('k', {})
    for case in cases:
        spec = {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'partial') if k in case}
        if not negative_ids(spec['query']):
            tally['requests without a negative step (S5 i)'] += 1
            continue
        answer, got = w5.served_safely(cohort, copy.deepcopy(spec), fails, examples, case['name'])
        if got == 'internal':
            continue
        if answer is None or case.get('refusal'):
            if got != case.get('refusal'):
                fails['a request refused, or answered, against its predicted refusal'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], 'predicted', case.get('refusal'), 'got', got])
            tally[f'requests refused ({got})'] += 1
            continue
        tally['requests compared'] += 1
        conditions = spec.get('conditions')
        kinds = tuple((conditions or {}).get('exclude_kinds') or ())
        q_micros = w4.query_micros(spec['query'])
        rq, ended, units, tags, _, nunits = reduce_w17(q_micros, w4.conditions_micros(conditions))
        with TG.negatives_loaded():
            pq = TG.PreparedQuery(rq)
        windows = w4.windows_micros(cohort, spec['windows'])
        gene = any(spec['query']['steps'][i]['concept'].startswith('gene:') for i in range(len(spec['query']['steps']))
                   if spec['query']['steps'][i].get('polarity') == ABSENT)
        is_bracket = bool(K_BRACKET_NAME.match(case['name']))    # the plan's 18 (6.3) only, not the census's 'bracket / ...' cells
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            patient = evaluator_patient(snap, negatives, pid, w, rq, ended, units, tags, kinds, nunits)
            e, pred = evaluate(snap, negatives, pid, w, q_micros, conditions, pq, patient, TG)
            mine, theirs = evaluator_key(e, pred), served_key(r)
            if hook is not None:
                hook(case, spec, pid, w, e, r)
            tally['patient-results compared'] += 1
            if r['status'] in DECIDED:
                tally['decided negative-step patient-results'] += 1
                tally[f'status {r["status"]}'] += 1
                if gene and r['status'] in FOUND:
                    tally['gene-negative exact or possible patient-results'] += 1
            if r['status'] == 'not_comparable':
                tally[f'not_comparable {r.get("reason")}'] += 1
            if is_bracket and pid in k_entries and conditions is None and both_bound(r):
                tally['bracket results with N and P bound (group K, stated)'] += 1
            if mine != theirs:
                fails['served differs from the evaluator'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], pid, 'served', theirs, 'evaluator', mine])
            # each bound negative's description: its date and evidence (2.3)
            binding = r.get('binding') or {}
            birth = cohort.births[pid]
            for sid in negative_ids(spec['query']):
                desc = binding.get(sid)
                if desc is None:
                    continue
                eid = desc['id'] if isinstance(desc, dict) else desc
                row = next((x for x in negatives.rows.get(pid, ()) if x['id'] == eid), None)
                tally['bound negatives described'] += 1
                if row is None:
                    fails['a bound negative is no negative record of the cohort file'] += 1
                    if len(examples) < 30:
                        examples.append([cohort.name, case['name'], pid, 'unknown negative', eid])
                elif not description_ok(desc, row, birth):
                    fails['a bound negative\'s description lacks its date or evidence'] += 1
                    if len(examples) < 30:
                        examples.append([cohort.name, case['name'], pid, 'description', desc, row])
        if spec.get('partial'):
            served_parts(cohort, spec, answer, tally, fails, examples, case['name'], REF, TG)


def check_part(query, keep):
    """The evaluator's own sub-request for a part: the kept steps, every relation between two kept steps (or a kept step and an
    anchor), no relaxation; polarity kept."""
    keep = set(keep) | {'START', 'END'}
    q = copy.deepcopy(query)
    q['steps'] = [s for s in q['steps'] if s['id'] in keep]
    q['relations'] = [r for r in q.get('relations', []) if r['from'] in keep and r['to'] in keep]
    q['relaxations'] = []
    q['budget'] = '0'
    return q


def served_parts(cohort, spec, answer, tally, fails, examples, name, REF, TG):
    """S2's partial check (T20): each examined patient's largest part reached by the evaluator's sub-request over the reduction,
    with its certainty (the reference: `binding_reaches`); a part's step `found` only when it is in some found part."""
    snap, negatives = cohort.snap, cohort.negatives
    windows = w4.windows_micros(cohort, spec['windows'])
    kinds = tuple((spec.get('conditions') or {}).get('exclude_kinds') or ())
    for r in answer['results']:
        part = r.get('partial')
        w = windows.get(r['patient_id'])
        if not part or w is None:
            continue
        tally['partial patients examined'] += 1
        largest = part.get('largest')
        if not largest:
            continue
        sub = check_part(spec['query'], largest['steps'])
        rq, ended, units, tags, _, nunits = reduce_w17(w4.query_micros(sub), w4.conditions_micros(spec.get('conditions')))
        patient = evaluator_patient(snap, negatives, r['patient_id'], w, rq, ended, units, tags, kinds, nunits)
        ids = w4.binding_ids(largest.get('binding'))
        tally['parts checked'] += 1
        tally['parts that kept a negative step'] += bool(negative_ids(sub))
        with evaluator_engine(TG):
            ok = w4.binding_completes(REF, rq, patient, [], ids, largest['certainty'])
        if not ok:
            fails['a served part\'s binding is no match of its sub-request'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, name, r['patient_id'], 'part', largest['steps'], ids, largest['certainty']])


def open_cohort(name, tmp):
    """A cohort with its served store (own root) and the evaluator's negatives: the page, a development seed, or the crafted pass."""
    if name == 'crafted':
        cohort = craft_store(tmp)
    else:
        if name == 'page':
            path = page_cohort()
        else:
            path = Path(tmp) / f'cohort-{name}.json'
            code('e0_measure').generate(int(name), path)
        cohort = w4.Cohort(name, path, Path(tmp) / f'root-{name}', [], {}, {})
    cohort.cohort_json = json.loads(Path(cohort.path).read_text())
    cohort.negatives = Negatives(cohort.cohort_json)
    return cohort


def crafted_cases(cohort):
    """The crafted pass's own requests (6.1, 6.3): for each crafted concept, the census templates (at least 4 requests per
    concept), each patient's own window; group K's 18 letter brackets; S3's coverage requests on the crafted window (T13)."""
    windows = {pid: window_of(e) for pid, e in cohort.manifest['patients'].items()}
    out = []
    for concept in ('dev_regression', PARENT, 'hypomelanotic_macule', 'gene:' + BENIGN_GENE, 'gene:' + CHAIN_GENE,
                    'gene:' + OVERLAP_GENE, 'gene:' + LETTER_GENE):
        for template in ('before', 'after', 'first', 'last', 'absence endpoint', 'absence endpoint first', 'partial'):
            for setting, conditions in SETTINGS.items():
                out.append({'name': f'crafted {template} / {concept} / {setting}', 'template': template, 'concept': concept,
                            'setting': setting, **template_request(template, concept, windows, conditions)})
    out += [{'name': n, 'template': 'bracket', **spec} for n, spec in bracket_requests(windows)]
    return out


def cases_of(cohort):
    if cohort.name == 'crafted':
        return python_census(cohort.cohort_json, cohort.negatives) + crafted_cases(cohort)
    return python_census(cohort.cohort_json, cohort.negatives)


def served(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, fails, examples = Counter(), Counter(), []
    with planted(plant_of(args, 'served')), tempfile.TemporaryDirectory(prefix='w17-s2-') as tmp:
        for name in names:
            cohort = open_cohort(name, tmp)
            try:
                served_cohort(cohort, cases_of(cohort), tally, fails, examples)
            finally:
                cohort.close()
    floors = {f: {'got': tally.get(f, 0), 'bar': bar} for f, bar in S2_FLOORS.items()}
    report = {'cohorts': [str(n) for n in names], 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:30]}
    return finish(args, 'served', report, started)


# --- S3 (`coverage`): N uncovered iff no negative-recording source of its concept covers the window ---------------------------

S3_FLOORS = {'none results with a negative step judged': 2000, 'crafted: N uncovered on the crafted window': 96}


def own_coverage(cohort_json):
    """Each patient's coverage periods by this tool's own reading of the cohort file (docs/execution-store.md, Coverage): per
    source, the earliest `occurred` to the latest over every record the source holds. {pid: [(source, lo, hi)]}."""
    out = {}
    for p in cohort_json['patients']:
        spans = {}
        for r in p['records']:
            lo, hi = micros(r['occurred']['earliest']), micros(r['occurred']['latest'])
            a, b = spans.get(r['source'], (lo, hi))
            spans[r['source']] = (min(a, lo), max(b, hi))
        out[p['patient_id']] = sorted((s, lo, hi) for s, (lo, hi) in spans.items())
    return out


def s3_cases(cohort):
    """The crafted pass's S3 requests (T13, plan correction `s3_crafted_window`): each crafted patient's window is [birth, the
    day before the first letters record], where the letters source, the only one documenting dev_regression and the letter
    concepts absent, has no coverage, and `ehr` covers (its crafted dev_regression record); a negative step alone, `first`, and
    before a seizure, under stated findings."""
    windows = {}
    for pid, e in cohort.manifest['patients'].items():
        if 's3_window_end' not in e:            # group K's clones: no S3 input (6.2)
            windows[pid] = None
            continue
        end = (dt.date.fromisoformat(e['s3_window_end']) - dt.date.fromisoformat(e['birth'])).days
        windows[pid] = {'start': 0, 'end': end * DAY_MINUTES + DAY_MINUTES - 1}
    out = []
    for concept in ('dev_regression', PARENT, 'hypomelanotic_macule'):
        out.append({'name': f's3 alone / {concept}', 'concept': concept, **request([neg_step('N', concept)], [], windows)})
        out.append({'name': f's3 first / {concept}', 'concept': concept,
                    **request([neg_step('N', concept, 'first')], [], windows)})
        out.append({'name': f's3 before / {concept}', 'concept': concept,
                    **request([neg_step('N', concept), pos_step('A', POSITIVE)], [before('N', 'A')], windows)})
    return out


def s3_check(cohort, cov, tally, fails, examples):
    """The S3 hook for `served_cohort`: for a patient whose evaluator result is `none` before comparability, each negative step N
    is in the served `uncovered_steps` iff none of N's recorders (the sources holding a negative row that binds N, cohort-wide,
    the tool's own rows) has an own coverage period meeting the window; in `unrecorded_steps` iff it has no recorder."""
    def hook(case, spec, pid, window, engine, served):
        if engine['status'] != 'none':
            return
        kinds = tuple((spec.get('conditions') or {}).get('exclude_kinds') or ())
        tally['none results with a negative step judged'] += 1
        lo_w, hi_w = window['start'], window['end']          # the store's clock (`w4.windows_micros`)
        for sid in sorted(negative_ids(spec['query'])):
            step = next(s for s in spec['query']['steps'] if s['id'] == sid)
            sources = cohort.negatives.recorders(step['concept'], cohort.snap.ancestors, kinds)
            covered = any(src in sources and lo <= hi_w and hi >= lo_w for src, lo, hi in cov.get(pid, ()))
            listed = sid in (served.get('uncovered_steps') or ())
            unrec = sid in (served.get('unrecorded_steps') or ())
            tally['N uncovered' if not covered else 'N covered'] += 1
            if case['name'].startswith('s3 ') and not covered:
                tally['crafted: N uncovered on the crafted window'] += 1
            if listed == covered or unrec != (not sources):
                fails['S3: N listed uncovered (or unrecorded) against its coverage'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], pid, sid, {'covered': covered, 'recorders': sorted(sources),
                                     'served': {k: served.get(k) for k in ('status', 'reason', 'uncovered_steps',
                                                                           'unrecorded_steps')}}])
    return hook


def coverage_cross_check(cohort, cov, tally, fails, examples):
    """W6's S3 lesson: the evaluator's coverage periods equal the store's (`coverage` table, read by W4's own SQL) on every patient
    of the cohort, before they are used."""
    by_pid = {pid: idx for pid, idx in cohort.snap.idx.items()}
    for pid, periods in cov.items():
        theirs = sorted(cohort.snap.coverage.get(by_pid[pid], ()))
        tally['coverage cross-checked patients'] += 1
        if [tuple(x) for x in theirs] != [tuple(x) for x in periods]:
            fails['S3: the evaluator\'s coverage periods differ from the store\'s'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, pid, 'own', periods[:4], 'store', theirs[:4]])


def coverage(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, fails, examples = Counter(), Counter(), []
    with planted(plant_of(args, 'coverage')), tempfile.TemporaryDirectory(prefix='w17-s3-') as tmp:
        for name in names:
            cohort = open_cohort(name, tmp)
            try:
                cov = own_coverage(cohort.cohort_json)
                coverage_cross_check(cohort, cov, tally, fails, examples)
                cases = cases_of(cohort) + (s3_cases(cohort) if name == 'crafted' else [])
                served_cohort(cohort, cases, Counter(), Counter(), [], hook=s3_check(cohort, cov, tally, fails, examples))
            finally:
                cohort.close()
    floors = {f: {'got': tally.get(f, 0), 'bar': bar} for f, bar in S3_FLOORS.items()}
    report = {'cohorts': [str(n) for n in names], 'tally': dict(sorted(tally.items())), 'floors': floors,
              'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:30]}
    return finish(args, 'coverage', report, started)


# --- S5 (`metamorphic`) --------------------------------------------------------------------------------------------------------

def has_negative(query):
    """The evaluator's own split (S5 i): a request has a negative step when one of its steps carries `polarity: "absent"`."""
    return any(isinstance(s, dict) and s.get('polarity') == ABSENT for s in (query or {}).get('steps', ()))


def polarity_keys(query):
    """V2: the steps of a translated body that carry a `polarity` key at all."""
    return [s.get('id') for s in (query or {}).get('steps', ()) if isinstance(s, dict) and 'polarity' in s]


def s5_unchanged(names, node, tmp, stack, base_root=None, reduced=False):
    """S5 (i), T21: every request without a negative step is byte-identical to the merge base's (D61's rule 1, W4's amended digest
    with identity, F7): the page census and the templates, W4's alternatives census, W5's end-point census and W6's census, partial
    off and on, at each request's own search budget and at the hosted 1,000, on the page cohort and each seed. The merge base is
    `git merge-base HEAD origin/main`, checked out detached and removed afterwards; its answers come from a child that imports its
    code. Each compared request's translated body has no `polarity` key on any step (V2). `reduced` (defects): the page census,
    own budget."""
    import d61_measure as d61
    base = 'given'
    if base_root is None:
        base, why = d61.merge_base()
        if base is None:
            raise SystemExit(f'metamorphic (i): {why}')
        base_root = stack.enter_context(d61.base_checkout(base))
    if reduced:
        names = ['page']
    census = d61.Cohorts(names, node, 'census', Path(tmp) / 'census')
    stack.callback(census.close)
    items = list(census.items)
    if 'page' in names and not reduced:
        templates = d61.Cohorts(['page'], node, 'templates', Path(tmp) / 'templates')
        stack.callback(templates.close)
        items += [('page templates', served, cases) for _, served, cases in templates.items]
    if not reduced:
        for name, served, _ in census.items:
            path = served.store.cohort_path
            items.append((f'{name} w4 alternatives', served, w4.alternatives_requests(path, node, 'census')['cases']))
            items.append((f'{name} w5 end points', served, w5.requests_of(path, node, 'census')['cases']))
            items.append((f'{name} w6 census', served, [c for c in w6.requests_of(path, node, 'census')['cases']
                                                         if not c.get('probe')]))
    kept, with_negative, polarity = [], [], []
    for name, served, cases in items:
        kept.append((name, served, [c for c in cases if not has_negative(c['query'])]))
        with_negative += [[name, c['name']] for c in cases if has_negative(c['query'])]
        polarity += [[name, c['name'], polarity_keys(c['query'])] for c in cases
                     if not has_negative(c['query']) and polarity_keys(c['query'])]
    report = {'cohorts': [str(n) for n in names], 'base': {'commit': base, 'root': str(base_root)},
              'requests_by_set': {name: len(cases) for name, _, cases in kept},
              'with_a_negative_step': {'count': len(with_negative), 'examples': with_negative[:10]},
              'polarity_keys': {'count': len(polarity), 'examples': polarity[:10]}}
    paths = {name: str(served.store.cohort_path) for name, served, _ in kept}
    budgets = (('own_budget', None),) if reduced else (('own_budget', None), ('hosted_budget', HOSTED_SEARCH_BUDGET))
    total = len(polarity)
    from unittest import mock
    real_anchor = d61.anchor_steps

    def anchor_steps(query, conditions, hidden):
        steps = [{**st, 'concept': tuple(st['concept'])} if type(st['concept']) is list else st for st in query['steps']]
        return real_anchor({**query, 'steps': steps}, conditions, hidden)
    for key, budget in budgets:
        digests = d61.base_digests(base_root, {name: cases for name, _, cases in kept}, paths, budget)
        with mock.patch.object(d61, 'anchor_steps', anchor_steps):
            report[key] = d61.unchanged_of(kept, digests, budget)
        total += report[key]['failure_total']
    report['failures'] = {k: report[k]['failures'] for k, _ in budgets}
    if polarity:
        report['failures']['V2: a translated body without a negative step carries a polarity key'] = len(polarity)
    report['failure_total'] = total
    return report


S5_FLOORS = {'(ii) pairs compared': 2000, '(iii) patients judged': 1000, '(iv) patients read': 100}
PARTIAL_THIRD = 'febrile_seizure'        # S5 (iv)'s third step (n = 3), so the T25 lattice reading is exercised


def without_negative(spec):
    """R−N: R with its negative steps and every relation touching one removed, partial off, no relaxations, budget '0' (the same
    windows and search budget)."""
    neg = negative_ids(spec['query'])
    q = copy.deepcopy(spec['query'])
    q['steps'] = [s for s in q['steps'] if s['id'] not in neg]
    q['relations'] = [r for r in q.get('relations', []) if r['from'] not in neg and r['to'] not in neg]
    q['relaxations'] = []
    q['budget'] = '0'
    out = {k: copy.deepcopy(v) for k, v in spec.items() if k in ('conditions', 'windows')}
    return {**out, 'query': q}


def sub_request(spec, keep):
    q = copy.deepcopy(spec['query'])
    q['steps'] = [s for s in q['steps'] if s['id'] in keep]
    q['relations'] = [r for r in q.get('relations', []) if r['from'] in keep | {'START', 'END'} and r['to'] in keep | {'START', 'END'}]
    q['relaxations'] = []
    q['budget'] = '0'
    return {**{k: copy.deepcopy(v) for k, v in spec.items() if k in ('conditions', 'windows')}, 'query': q}


def rank_of(r):
    return w6.rank_of(r)


def s5_cases(cohort):
    """S5's requests on a cohort: the census (and the crafted pass's own on the crafted cohort), plus for (iv) a three-step
    partial per negated concept (N before a seizure before a febrile seizure)."""
    cases = [c for c in cases_of(cohort) if not c.get('refusal')]
    windows = cohort_windows(cohort.cohort_json) if cohort.name != 'crafted' else \
        {pid: window_of(e) for pid, e in cohort.manifest['patients'].items()}
    for concept in negated_concepts(cohort.negatives):
        for setting, conditions in SETTINGS.items():
            spec = request([neg_step('N', concept), pos_step('A', POSITIVE), pos_step('B', PARTIAL_THIRD)],
                           [before('N', 'A'), {**before('A', 'B'), 'id': 'ab'}], windows, copy.deepcopy(conditions),
                           partial=True)
            cases.append({'name': f'partial three / {concept} / {setting}', 'template': 'partial three', 'concept': concept,
                          'setting': setting, **spec})
    return cases


def s5_two(cohort, case, spec, answer, tally, fails, examples):
    """(ii): adding a negative step never improves a result (exact > possible > relaxed by cost > none); a pair where either
    side is not_comparable, unresolved or excluded is skipped and counted."""
    rmn = without_negative(spec)
    if not rmn['query']['steps']:
        tally['(ii) requests skipped: no step without the negative one'] += 1
        return
    other, got = w5.served_safely(cohort, copy.deepcopy(rmn), fails, examples, case['name'] + ' (R−N)')
    if other is None:
        tally[f'(ii) R−N refused ({got})'] += 1
        return
    by = {r['patient_id']: r for r in other['results']}
    for r in answer['results']:
        d = by.get(r['patient_id'])
        if d is None:
            continue
        if r['status'] in SKIPPED or d['status'] in SKIPPED:
            tally['(ii) pairs skipped (not_comparable, unresolved or excluded)'] += 1
            continue
        tally['(ii) pairs compared'] += 1
        if rank_of(r) > rank_of(d):
            fails['(ii) a negative step improved a result'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, case['name'], r['patient_id'], 'with', served_key(r), 'without', served_key(d)])


def s5_three(cohort, case, spec, answer, tally, fails, examples):
    """(iii): a request without relaxations whose negative step names a concept no source documents absent (by the tool's own
    rows, under the request's left-out kinds): every windowed patient not `unresolved` is not_comparable NO_SOURCE_RECORDS_CONCEPT."""
    if spec['query'].get('relaxations'):
        return
    kinds = tuple((spec.get('conditions') or {}).get('exclude_kinds') or ())
    neg = negative_ids(spec['query'])
    dead = [s for s in spec['query']['steps'] if s['id'] in neg
            and not cohort.negatives.recorders(s['concept'], cohort.snap.ancestors, kinds)]
    if not dead:
        return
    tally['(iii) requests'] += 1
    for r in answer['results']:
        if (spec['windows'].get(r['patient_id']) is None) or r['status'] in ('unresolved', 'excluded'):
            tally['(iii) patients skipped (no window, unresolved or excluded)'] += 1
            continue
        tally['(iii) patients judged'] += 1
        if (r['status'], r.get('reason')) != ('not_comparable', 'NO_SOURCE_RECORDS_CONCEPT'):
            fails['(iii) an undocumented negative concept answered'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, case['name'], r['patient_id'], served_key(r)])


def _reached(cohort, spec, rmn_steps, cache, case, tally, fails, examples):
    """T25 (V3-1): {pid: reached} for n ≥ 3: every proper non-empty subset of R−N, asked directly at budget '0', is exact,
    possible, unresolved, or none with complete:false, for the patient."""
    out = None
    for size in range(1, len(rmn_steps)):
        for subset in itertools.combinations(rmn_steps, size):
            key = (case['name'], subset)
            if key not in cache:
                ans, got = w5.served_safely(cohort, sub_request(spec, set(subset)), fails, examples, f'{case["name"]} {subset}')
                cache[key] = {r['patient_id']: r for r in ans['results']} if ans is not None else {}
            ok = {pid for pid, r in cache[key].items()
                  if r['status'] in ('exact', 'possible', 'unresolved') or (r['status'] == 'none' and r.get('complete') is False)}
            out = ok if out is None else out & ok
    return out or set()


def s5_four(cohort, case, spec, answer, tally, fails, examples, cache):
    """(iv), T1, T2, T25: over D61 partial, R with a negative step N, no relaxations, `partial: true`; R−N asked directly."""
    if not spec.get('partial') or spec['query'].get('relaxations'):
        return
    neg = sorted(negative_ids(spec['query']))
    if len(neg) != 1:
        return
    nid = neg[0]
    rmn = without_negative(spec)
    other, got = w5.served_safely(cohort, copy.deepcopy(rmn), fails, examples, case['name'] + ' (R−N)')
    if other is None:
        tally[f'(iv) R−N refused ({got})'] += 1
        return
    by = {r['patient_id']: r for r in other['results']}
    rmn_steps = tuple(s['id'] for s in rmn['query']['steps'])
    reached = None
    for r in answer['results']:
        pid = r['patient_id']
        if spec['windows'].get(pid) is None:
            continue
        part = r.get('partial')
        if part is None:
            tally['(iv) skipped: R not examined'] += 1
            continue
        if answer.get('partial_stopped') or part.get('stopped'):
            tally['(iv) skipped: stopped'] += 1
            continue
        n, k, steps = part['n'], part['k'], part.get('steps') or {}
        if n < 2:
            tally['(iv) skipped: n < 2'] += 1
            continue
        d = by.get(pid)
        if d is None or d['status'] in ('unresolved', 'not_comparable', 'excluded'):
            tally['(iv) skipped: R−N unresolved or not_comparable'] += 1
            continue
        if part.get('not_comparable'):
            tally['(iv) skipped: a part not_comparable'] += 1
            continue
        tally['(iv) patients read'] += 1
        # (a) k = n−1 and N not found: R−N is exact or possible; a largest part without N equals the direct ask
        if k == n - 1 and steps.get(nid) != 'found':
            tally['(iv a) read'] += 1
            largest = part.get('largest') or {}
            if d['status'] not in FOUND:
                fails['(iv a) k = n−1 without N, but R−N is not exact or possible'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], pid, 'a', part, served_key(d)])
            elif nid not in (largest.get('steps') or ()) and \
                    (largest.get('certainty'), w4.binding_ids(largest.get('binding'))) != (d['status'], w4.binding_ids(d.get('binding'))):
                fails['(iv a) the largest part without N differs from the direct R−N ask'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], pid, 'a=', largest, served_key(d)])
        # (b) R−N exact or possible: k ≥ n−1, read where the lattice reached R−N
        if d['status'] in FOUND:
            if n >= 3:
                if reached is None:
                    reached = _reached(cohort, spec, rmn_steps, cache, case, tally, fails, examples)
                if pid not in reached:
                    tally['(iv b) skipped: not reached'] += 1
                    continue
            tally['(iv b) read'] += 1
            if k < n - 1:
                fails['(iv b) R−N is exact or possible, but k < n−1'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], pid, 'b', {'n': n, 'k': k, 'steps': steps}, served_key(d)])


def metamorphic(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    parts = set(args.parts.split(','))
    report, tally, fails, examples = {}, Counter(), Counter(), []
    SP = code('patterns.store_partial')
    with planted(plant_of(args, 'metamorphic')), tempfile.TemporaryDirectory(prefix='w17-s5-') as tmp, \
            contextlib.ExitStack() as stack:
        stack.enter_context(page_planted(plant_of(args, 'metamorphic'), tmp))      # V2's translator plant, if any
        if 'i' in parts:
            report['i'] = s5_unchanged([n for n in names if n != 'crafted'], node_of(args), Path(tmp) / 'i', stack,
                                       Path(args.base) if args.base else None, reduced=getattr(args, '_reduced', False))
        held = SP.DEADLINE_S
        SP.DEADLINE_S = 10 ** 6          # T25: the runner lifts the partial's deadline
        try:
            for name in names:
                if not parts & {'ii', 'iii', 'iv'}:
                    break
                cohort = open_cohort(name, tmp)
                cache = {}
                try:
                    for case in s5_cases(cohort):
                        spec = {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'partial') if k in case}
                        if not negative_ids(spec['query']):
                            continue
                        answer, got = w5.served_safely(cohort, copy.deepcopy(spec), fails, examples, case['name'])
                        if answer is None:
                            tally[f'requests refused ({got})'] += 1
                            continue
                        if 'ii' in parts and not spec.get('partial'):
                            s5_two(cohort, case, spec, answer, tally, fails, examples)
                        if 'iii' in parts:
                            s5_three(cohort, case, spec, answer, tally, fails, examples)
                        if 'iv' in parts:
                            s5_four(cohort, case, spec, answer, tally, fails, examples, cache)
                finally:
                    cohort.close()
        finally:
            SP.DEADLINE_S = held
    floors = {f: {'got': tally.get(f, 0), 'bar': bar} for f, bar in S5_FLOORS.items()
              if f.split(')')[0].strip('(') in parts}
    report.update({'cohorts': [str(n) for n in names], 'parts': sorted(parts), 'tally': dict(sorted(tally.items())),
                   'floors': floors, 'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']],
                   'failures': dict(fails), 'examples': examples[:30]})
    report['failure_total'] = sum(fails.values()) + (report['i']['failure_total'] if 'i' in report else 0)
    return finish(args, 'metamorphic', report, started)


def node_of(args):
    return getattr(args, 'node', None) or os.environ.get('NODE') or w4.NODE_DEFAULT


# --- U1 (`unresolved`): budget-unresolved at the hosted 1,000 ------------------------------------------------------------------

U1_POOLED = 0.01
U1_PER_REQUEST = 0.05
U1_FLOORS = {'windowed patient-results': 5000}


def unresolved_of(cohort, tally, rows, fails, examples, cases=None):
    """U1 on one cohort: each request with a negative step at the hosted search budget; a patient counts as budget-unresolved
    when its result is `unresolved` `SEARCH_BUDGET_EXHAUSTED` and the request without its negative step (R−N, the same budget)
    did not also exhaust it. `cases` (S5's requests by default) lets the unit test ask its own."""
    for case in (s5_cases(cohort) if cases is None else cases):
        spec = {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'partial') if k in case}
        if not negative_ids(spec['query']):
            continue
        spec['query'] = {**spec['query'], 'search_budget': HOSTED_SEARCH_BUDGET}
        answer, got = w5.served_safely(cohort, copy.deepcopy(spec), fails, examples, case['name'])
        if answer is None:
            continue
        windowed = [r for r in answer['results'] if spec['windows'].get(r['patient_id']) is not None]
        out = [r['patient_id'] for r in windowed if r['status'] == 'unresolved' and r.get('reason') == 'SEARCH_BUDGET_EXHAUSTED']
        if out:
            rmn = without_negative(spec)
            if rmn['query']['steps']:
                rmn['query']['search_budget'] = HOSTED_SEARCH_BUDGET
                other, _ = w5.served_safely(cohort, rmn, fails, examples, case['name'] + ' (R−N)')
                also = {r['patient_id'] for r in (other or {}).get('results', ())
                        if r['status'] == 'unresolved' and r.get('reason') == 'SEARCH_BUDGET_EXHAUSTED'}
                tally['budget-unresolved also without the negative step (not counted)'] += sum(1 for p in out if p in also)
                out = [p for p in out if p not in also]
        tally['windowed patient-results'] += len(windowed)
        tally['budget-unresolved'] += len(out)
        if windowed:
            bar = max(U1_PER_REQUEST * len(windowed), 1)
            rows.append([cohort.name, case['name'], len(out), len(windowed)])
            if len(out) > bar:
                fails['U1: a request above max(5%, 1 patient) budget-unresolved'] += 1
                if len(examples) < 30:
                    examples.append([cohort.name, case['name'], len(out), len(windowed), out[:5]])


def unresolved(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    tally, fails, examples, rows = Counter(), Counter(), [], []
    with planted(plant_of(args, 'unresolved')), tempfile.TemporaryDirectory(prefix='w17-u1-') as tmp:
        for name in names:
            cohort = open_cohort(name, tmp)
            try:
                unresolved_of(cohort, tally, rows, fails, examples)
            finally:
                cohort.close()
    pooled = tally['budget-unresolved'] / tally['windowed patient-results'] if tally['windowed patient-results'] else 0.0
    if pooled > U1_POOLED:
        fails['U1: pooled budget-unresolved above 1%'] += 1
    floors = {f: {'got': tally.get(f, 0), 'bar': bar} for f, bar in U1_FLOORS.items()}
    report = {'cohorts': [str(n) for n in names], 'search_budget': HOSTED_SEARCH_BUDGET, 'pooled': round(pooled, 6),
              'tally': dict(sorted(tally.items())), 'worst': sorted(rows, key=lambda r: -r[2] / r[3])[:10], 'floors': floors,
              'floors_short': [f for f, v in floors.items() if v['got'] < v['bar']], 'failures': dict(fails),
              'failure_total': sum(fails.values()), 'examples': examples[:30]}
    return finish(args, 'unresolved', report, started)


# --- L1, L2, L3 (`speed`): timed, under the bench lock (the caller's) ------------------------------------------------------------

L1_BAR, L2_BAR_MS, LOAD_MAX, SPEED_REFUSED = w5.L1_BAR, w5.L2_BAR_MS, w5.LOAD_MAX, w5.SPEED_REFUSED
SPEED_ORDER = ('base', 'branch', 'branch', 'base')
SPEED_WARMUP = 1
L2_CLASSES = tuple(t for t in TEMPLATES if t != 'event window')     # by census template (the event-placed window is refused)
# Frozen (the owner's go, 2026-12-31; T37 (d)): K_G = 1.5 x each class's largest branch/twin ratio over both quiet development L2
# fits on the frozen store code, batch A (cfa048b, 12-29 19:05-20:08) and the development defects run's slow_negative_loader
# demonstration (e3473bf, 12-29 22:04-22:23); L3_DEV = batch A's medians of 3 runs, each L3 measure bounded at 1.5 x it.
K_G = {'before': 2.601, 'after': 2.800, 'bracket': 1.531, 'first': 2.241, 'last': 1.978,       # defects, defects, A, A, defects
       'absence endpoint': 2.160, 'absence endpoint first': 2.311, 'partial': 1.971}            # defects, defects, defects
K_G_FACTOR = 1.5
L3_DEV = {'sidecar_build_s': 0.0932, 'parent_peak_rss_mib': 274.2, 'child_start_s': 0.2619, 'child_peak_rss_mib': 146.9}
L3_FACTOR = 1.5
L3_REPEATS = 3


def positive_twin(spec):
    """An L2 request's twin: the same request with each negative step made positive (both trees answer it)."""
    q = copy.deepcopy(spec['query'])
    q['steps'] = [{k: v for k, v in s.items() if k != 'polarity'} for s in q['steps']]
    return {**copy.deepcopy(spec), 'query': q}


def l2_entries():
    """L2's requests: the census's negative-step requests on the page cohort predicted answered, at the hosted 1,000, each with
    its class (its template); `partial: true` on the partial template."""
    cohort_json = json.loads(Path(page_cohort()).read_text())
    out = []
    for c in python_census(cohort_json, Negatives(cohort_json)):
        if c.get('refusal'):
            continue
        spec = {k: c[k] for k in ('query', 'conditions', 'windows', 'partial') if k in c}
        spec['query'] = {**spec['query'], 'search_budget': HOSTED_SEARCH_BUDGET}
        out.append({'name': c['name'], 'class': c['template'], 'spec': spec, 'partial': bool(spec.get('partial'))})
    return out


def l2_digest(entries):
    return hashlib.sha256(json.dumps([[e['name'], e['spec']] for e in entries], sort_keys=True).encode()).hexdigest()


def _speed(inp, out):
    """A child of `speed`: one fresh process over the page cohort importing the code at `root` (asserted). `l1`: each request
    without a negative step, warm, at its own budget and at 1,000, with `partial`, `repeats` times; `twins`: each L2 request's
    positive twin; `l2` (the branch only): each L2 request and its twin interleaved, `repeats` times, with `plant` in force."""
    import d61_measure as d61
    data = json.loads(Path(inp).read_text())
    root = Path(data['root']).resolve()
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import store_trajectory
    assert Path(store_trajectory.__file__).resolve().is_relative_to(root), 'the code at root was not the code imported'
    store = store_trajectory.TrajectoryStore(cohort=data['cohort'], root=Path(data['tmp'])).start()
    assert store.status().get('available'), store.status()

    def call(spec):
        try:
            return store.match(copy.deepcopy(spec))
        except store_trajectory.RequestError:
            return None

    def timed(spec):
        t0 = time.perf_counter()
        answer = call(spec)
        return w5._timed(answer, (time.perf_counter() - t0) * 1000)
    specs = {(c['name'], b): {**d61.clamp_budget(d61.spec_of(c), b), 'partial': True} for c in data['l1']
             for b in (None, HOSTED_SEARCH_BUDGET)}
    for _ in range(data['warmup']):
        for spec in specs.values():
            call(spec)
    l1 = {}
    for _ in range(data['repeats']):
        for (name, b), spec in specs.items():
            answer = call(spec)
            if answer is not None:
                l1.setdefault(f'{name} @ {b or "own"}', []).append([answer['elapsed_ms'], answer.get('partial_ms')])
    result = {'root': str(root), 'l1': l1}
    if data.get('twins'):
        for e in data['twins']:
            call(positive_twin(e['spec']))
        twins = {}
        for _ in range(data['repeats']):
            for e in data['twins']:
                twins.setdefault(e['name'], []).append(timed(positive_twin(e['spec'])))
        result['twins'] = twins
    if data.get('l2'):
        with planted(data.get('plant')):
            for e in data['l2']:
                call(e['spec'])
                call(positive_twin(e['spec']))
            l2, twins = {}, {}
            for _ in range(data['repeats']):
                for e in data['l2']:
                    l2.setdefault(e['name'], []).append(timed(e['spec']))
                    twins.setdefault(e['name'], []).append(timed(positive_twin(e['spec'])))
        result.update(l2=l2, l2_twins_same_process=twins)
    store.close()
    Path(out).write_text(json.dumps(result))


def _l3(inp, out):
    """A child of `speed` (L3): on the page cohort, in a fresh process of the branch's code: the sidecar's build time
    (`store_negatives.build` into a directory of its own) and this process's peak RSS after the store and the build; then a
    `match_worker` child under HOSTED_STORE_WORKER_MAX_MIB: its start time (launch to ready), one negative request through it, and
    its peak RSS (RUSAGE_CHILDREN once it is killed)."""
    import resource
    data = json.loads(Path(inp).read_text())
    root = Path(data['root']).resolve()
    sys.path[:0] = [str(root), str(root / 'demos/mockups')]
    import store_trajectory
    import match_worker
    import server
    from patterns import store_negatives
    store = store_trajectory.TrajectoryStore(cohort=data['cohort'], root=Path(data['tmp']) / 'store').start()
    assert store.status().get('available'), store.status()
    cohort_json = json.loads(Path(data['cohort']).read_text())
    t0 = time.perf_counter()
    store_negatives.build(cohort_json, store._store if hasattr(store, '_store') else store.store,
                          directory=Path(data['tmp']) / 'sidecar')
    build_s = time.perf_counter() - t0
    to_mib = (lambda v: v / 1024) if sys.platform.startswith('linux') else (lambda v: v / (1 << 20))   # ru_maxrss: KiB on Linux, bytes on macOS
    parent_mib = to_mib(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss)
    matcher = match_worker.IsolatedMatcher(store, Path(data['tmp']) / 'workers', 30.0, memory_mib=server.HOSTED_STORE_WORKER_MAX_MIB)
    t0 = time.perf_counter()
    child = matcher._launch()
    start_s = time.perf_counter() - t0
    matcher._active = child
    answer = matcher.match(data['request'], wait=30)
    child.kill()
    matcher._active = None
    matcher.close()
    child_mib = to_mib(resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss)
    store.close()
    Path(out).write_text(json.dumps({'sidecar_build_s': round(build_s, 4), 'parent_peak_rss_mib': round(parent_mib, 1),
                                     'child_start_s': round(start_s, 4), 'child_peak_rss_mib': round(child_mib, 1),
                                     'child_limit_mib': server.HOSTED_STORE_WORKER_MAX_MIB,
                                     'answered': answer is not None and 'results' in answer}))


CHILD_TIMEOUT_S = 3 * 3600    # a timed child that hangs fails loudly instead of holding the bench lock


def speed_child(code_root, payload, tmp, label, command='_speed'):
    work = Path(tmp) / label
    work.mkdir()
    inp, out = work / 'in.json', work / 'out.json'
    inp.write_text(json.dumps({**payload, 'root': str(code_root), 'tmp': str(work / 'root')}))
    env = {**os.environ, 'PYTHONPATH': str(Path(__file__).resolve().parent)}
    subprocess.run([sys.executable, str(Path(__file__).resolve()), command, str(inp), str(out)], check=True, cwd=work, env=env,
                   stdin=subprocess.DEVNULL, timeout=CHILD_TIMEOUT_S)
    return json.loads(out.read_text())


def l2_of(entries, extra, yardstick, k_g=None):
    """L2 per request: (a) the median main elapsed_ms at most 190 ms; (b) the median timed value at most k_g x its twin's
    min(merge base, branch) median, k_g by class (without a frozen K_G, each class's proposed k_g = 1.5 x its largest ratio)."""
    rows, by_class = {}, {g: [] for g in L2_CLASSES}
    for e in entries:
        values = extra['l2'].get(e['name'])
        med_main, med = w5._median(values, 0), w5._median(values, 1)
        y = yardstick.get(e['name']) or {}
        ratio = round(med / y['min'], 3) if med is not None and y.get('min') else None
        rows[e['name']] = {'class': e['class'], 'median_ms': med_main, 'timed_median_ms': med, 'twin_min_median_ms': y.get('min'),
                           'ratio_to_twin': ratio}
        by_class[e['class']].append(e['name'])
    proposed = {g: (round(K_G_FACTOR * max(r), 3) if r else None)
                for g, r in ((g, [rows[n]['ratio_to_twin'] for n in names if rows[n]['ratio_to_twin'] is not None])
                             for g, names in by_class.items())}
    bars = k_g if k_g is not None else proposed
    for row in rows.values():
        k = bars.get(row['class'])
        row['k_g'] = k
        row['a_passes'] = row['median_ms'] is not None and row['median_ms'] <= L2_BAR_MS
        row['b_passes'] = row['ratio_to_twin'] is not None and k is not None and row['ratio_to_twin'] <= k
    classes = {g: {'requests': len(names), 'largest_ratio': max((rows[n]['ratio_to_twin'] for n in names
                                                                  if rows[n]['ratio_to_twin'] is not None), default=None),
                   'proposed_k_g': proposed[g], 'k_g': (k_g or {}).get(g)} for g, names in by_class.items()}
    return {'requests': len(rows), 'bar_ms': L2_BAR_MS, 'k_g_frozen': k_g is not None, 'classes': classes,
            'over_190_ms': [[n, r['median_ms']] for n, r in rows.items() if not r['a_passes']],
            'over_k_g_times_twin': [[n, r['ratio_to_twin'], r['k_g']] for n, r in rows.items() if not r['b_passes']] if k_g else [],
            'refused_untimed': sorted(n for n, r in rows.items() if r['median_ms'] is None), 'rows': rows}


def plant_demonstration(plain, slowed, k_g=None):
    """Unit-like per class (6): a class is caught when some member passes unplanted and fails planted, by (a) or (b)."""
    bars = k_g or {g: c['proposed_k_g'] for g, c in plain['classes'].items()}
    out = {}
    for g in L2_CLASSES:
        names = [n for n, r in plain['rows'].items() if r['class'] == g]
        k = bars.get(g)

        def ok(r):
            return r['median_ms'] is not None and r['median_ms'] <= L2_BAR_MS and r['ratio_to_twin'] is not None \
                and k is not None and r['ratio_to_twin'] <= k
        passing = [n for n in names if ok(plain['rows'][n])]
        shown = [n for n in passing if n in slowed['rows'] and not ok(slowed['rows'][n])]
        out[g] = {'requests': len(names), 'passing_unplanted': len(passing), 'k_g': k, 'count': len(shown),
                  'status': 'empty' if not names else 'not demonstrable' if not passing else 'caught' if shown else 'not caught'}
    return out


def speed(args, child=None, load=None):
    """L1 (ABBA by process: merge base, branch, branch, merge base; the census, W4's alternatives census, W5's end-point census and
    W6's census without a negative step, and every L2 request's twin), then L2 in a fifth process on the branch, then L3 in
    fresh processes (`L3_REPEATS`). Under the bench lock (the caller's); refused (exit 3) when the one-minute load is above 3.0
    before any process. With `--plant slow_negative_loader`: the twins, then L2 unplanted and planted, and the demonstration."""
    import d61_measure as d61
    import e3d_measure as e3d
    started = time.perf_counter()
    if args.ruled and K_G is None:
        raise SystemExit('speed: K_G is not frozen (fitted quietly before the ruled run): no ruled run without it')
    child = child or speed_child
    load = load or (lambda: os.getloadavg()[0])
    node = node_of(args)
    plant = plant_of(args, 'speed')
    page = page_cohort()
    l1_cases = [c for c in (e3d.requests_of(e3d.SERVED, node, 'census')['cases']
                            + w4.alternatives_requests(page, node, 'census')['cases'] + w5.requests_of(page, node, 'census')['cases']
                            + [c for c in w6.requests_of(page, node, 'census')['cases'] if not c.get('probe')])
                if not has_negative(c['query'])]
    entries = l2_entries()
    payload = {'cohort': str(page), 'l1': l1_cases, 'warmup': SPEED_WARMUP, 'repeats': args.repeats, 'twins': entries}
    l2_payload = {**payload, 'l1': [], 'twins': [], 'l2': entries}
    order = ['base-twins', 'branch-twins', 'branch-l2', 'branch-l2-planted'] if plant else [*SPEED_ORDER, 'branch-l2']
    loads, sides, extras, l3 = [], [], {}, []
    with contextlib.ExitStack() as stack:
        tmp = stack.enter_context(tempfile.TemporaryDirectory(prefix='w17-speed-'))
        if args.base:
            base, base_root = 'given', Path(args.base)
        else:
            base, why = d61.merge_base()
            if base is None:
                raise SystemExit(f'speed: {why}')
            base_root = stack.enter_context(d61.base_checkout(base))
        for i, label in enumerate(order):
            now = load()
            loads.append(round(now, 2))
            if now > LOAD_MAX:
                print(f'SPEED_LOAD_TOO_HIGH: one-minute load {now:.2f} > {LOAD_MAX} before process {i + 1} ({label}); loads so far '
                      f'{loads}; no report written', file=sys.stderr)
                return SPEED_REFUSED
            if label.startswith('branch-l2'):
                extras[label] = child(ROOT, {**l2_payload, 'plant': plant if label.endswith('-planted') else None}, tmp,
                                      f'{i + 1}-{label}')
            elif label.endswith('-twins'):
                side = label.split('-')[0]
                sides.append((side, child(base_root if side == 'base' else ROOT, {**payload, 'l1': []}, tmp, f'{i + 1}-{label}')))
            else:
                sides.append((label, child(base_root if label == 'base' else ROOT, payload, tmp, f'{i + 1}-{label}')))
        if not plant:
            request = next(e['spec'] for e in entries if e['class'] == 'before')
            for j in range(L3_REPEATS):
                l3.append(child(ROOT, {'cohort': str(page), 'request': request}, tmp, f'l3-{j}', command='_l3'))
    yardstick = w5.twin_yardstick(sides)
    if plant:
        plain = l2_of(entries, extras['branch-l2'], yardstick, K_G)
        slowed = l2_of(entries, extras['branch-l2-planted'], yardstick, K_G)
        shown = plant_demonstration(plain, slowed, K_G)
        report = {'base': base, 'loads_1min': loads, 'repeats': args.repeats, 'l2_list_sha256': l2_digest(entries),
                  'unplanted': plain['classes'], 'planted': slowed['classes'], 'demonstration': shown,
                  'caught_on_every_class_with_members': w5.plant_caught(shown)}
        report['failure_total'] = sum(1 for g in shown.values() if g['status'] == 'caught')
        return finish(args, 'speed', report, started)
    l1 = w5.l1_of(sides)
    l2 = l2_of(entries, extras['branch-l2'], yardstick, K_G)
    l3_med = {k: w5._median([[r[k]] for r in l3], 0) for k in ('sidecar_build_s', 'parent_peak_rss_mib', 'child_start_s',
                                                               'child_peak_rss_mib')}
    l3_bars = {k: (None if L3_DEV is None else v is not None and v <= L3_FACTOR * L3_DEV[k]) for k, v in l3_med.items()}
    bars = {'L1_elapsed_ratio_at_most_1.05': l1['elapsed_ratio'] is not None and l1['elapsed_ratio'] <= L1_BAR,
            'L1_partial_ratio_at_most_1.05': l1['partial_ratio'] is None or l1['partial_ratio'] <= L1_BAR,
            'L2_a_median_at_most_190_ms': not l2['over_190_ms'],
            'L2_b_median_at_most_k_g_times_twin': (not l2['over_k_g_times_twin']) if K_G else None,
            'L2_every_request_timed': not l2['refused_untimed'],
            'L3_child_under_the_hosted_limit': all(r['child_peak_rss_mib'] <= r['child_limit_mib'] and r['answered'] for r in l3),
            **{f'L3_{k}_at_most_1.5x_development': v for k, v in l3_bars.items()}}
    report = {'base': base, 'order': list(SPEED_ORDER), 'loads_1min': loads, 'load_max': LOAD_MAX, 'repeats': args.repeats,
              'l2_list_sha256': l2_digest(entries), 'l1': l1, 'l2': l2, 'l3': {'runs': l3, 'medians': l3_med,
              'development': L3_DEV, 'proposed_development': l3_med if L3_DEV is None else None}, 'bars': bars}
    report['failure_total'] = sum(1 for ok in bars.values() if ok is False)
    return finish(args, 'speed', report, started)


# --- S1 (`reference`) and S4 (`worlds`): the engine on the tool's own families ------------------------------------------------

S1_FAMILIES = (('N', 0.25), ('B', 0.40), ('F', 0.55), ('M', 0.65), ('A', 0.75), ('R', 0.85), ('G', 1.0))
S1_FLOORS = {'cases': 30_000, 'family N': 2000, 'family B': 2000, 'family F': 2000, 'family A': 2000}
S4_FAMILIES = ('N', 'B', 'F', 'A')
S4_FLOORS = {'cases': 5000}
SMALL_SHARE = 0.15
WORLDS_MAX = 200_000


def case_rng(label, rule, k, extended=False):
    """6 "Common": case k of rule R is drawn from `random.Random(f'{label}-{R}-{8501 + k % 30}-{k // 30}')` for a ruled label
    (k % 60 over 8501-8560 when extended); a development label draws the same form over 0-29, never a ruled seed's number."""
    n = 60 if extended else 30
    base = RULED_SEEDS[0] if label in RULED_LABELS else 0
    return random.Random(f'{label}-{rule}-{base + k % n}-{k // n}')


def _nrec(eid, concepts, start):
    return {'id': eid, 'concepts': list(concepts), 'start': list(start), 'polarity': ABSENT}


def _prec(eid, concepts, start, end=None):
    e = {'id': eid, 'concepts': list(concepts), 'start': list(start)}
    if end is not None:
        e['end'] = list(end)
    return e


def _span(rng, lo, hi, widths=(0, 0, 1, 4, 9)):
    s = rng.randint(lo, hi)
    return (s, s + rng.choice(widths))


def _after(rng, rid, a, b):
    lo = rng.choice([None, 0, 0, 1, 2, -3])
    hi = rng.choice([None, None, 12, 30]) if lo is None or lo < 12 else None
    r = {'id': rid, 'kind': 'after', 'from': a, 'to': b}
    if lo is not None:
        r['min'] = lo
    if hi is not None:
        r['max'] = hi
    return r


def _q(steps, relations, rng=None, scope='any', relaxations=(), budget=0):
    return {'profile': code('patterns.trajectory_graph').PROFILE_ID, 'steps': steps, 'relations': list(relations),
            'scope': scope, 'relaxations': list(relaxations), 'budget': budget, 'search_budget': 10 ** 7}


def _p(events, window):
    return {'patient_id': 'P1', 'window': {'start': window[0], 'end': window[1]}, 'events': events}


def _mixed(rng, concepts, k, share=0.5):
    out = []
    for i in range(k):
        c = rng.choice(concepts)
        if rng.random() < share:
            out.append(_nrec(f'n{i}', [c], _span(rng, 0, 85, (0, 0, 3, 8))))
        else:
            s = _span(rng, 0, 85)
            end = None
            if rng.random() < 0.25:
                e0 = s[1] + rng.randint(0, 12)
                end = [e0, rng.choice([e0, e0 + 6, None])]
            out.append(_prec(f'p{i}', [c], s, end))
    return out


def s1_family_n(rng):
    """N: a negative step with one or two positive steps (either side), mixed records of its concept and others."""
    c = rng.choice('xy')
    steps = [{'id': 'N', 'concept': c, 'polarity': ABSENT, 'occurrence': rng.choice(['any', 'any', 'first', 'last'])}]
    rel = []
    for i, sid in enumerate('AB'[:rng.choice([1, 1, 2])]):
        steps.append({'id': sid, 'concept': rng.choice('xyz'), 'occurrence': rng.choice(['any', 'any', 'first', 'last'])})
        rel.append(_after(rng, f'r{i}', *(('N', sid) if rng.random() < 0.5 else (sid, 'N'))))
    return _q(steps, rel, scope=rng.choice(['any', 'any', 'within', 'from_start'])), \
        _p(_mixed(rng, ['x', 'y', 'z'], rng.randint(3, 9)), (5, 80))


def s1_family_b(rng):
    """B: negative and positive records of one concept, in conflict both ways (absent then present, present then absent), with
    the bracket request (N before P) or its reverse; N any/first/last, P any/first."""
    ev = []
    for i in range(rng.randint(1, 3)):
        ev.append(_nrec(f'n{i}', ['x'], _span(rng, 5, 70, (0, 0, 2))))
    for i in range(rng.randint(1, 3)):
        s = _span(rng, 0, 80, (0, 2, 6, 12))
        ev.append(_prec(f'p{i}', ['x'], s, [s[1] + 1, None] if rng.random() < 0.2 else None))
    a, b = ('N', 'P') if rng.random() < 0.7 else ('P', 'N')
    q = _q([{'id': 'N', 'concept': 'x', 'polarity': ABSENT, 'occurrence': rng.choice(['any', 'first', 'last'])},
            {'id': 'P', 'concept': 'x', 'occurrence': rng.choice(['any', 'first'])}],
           [{'id': 'r', 'kind': 'after', 'from': a, 'to': b, 'min': rng.choice([0, 1])}])
    return q, _p(ev, (0, 85))


def s1_family_f(rng):
    """F: a `first` or `last` negative step over 2-5 overlapping negative records with day-range times (a letter's day), beside
    a positive step on either side."""
    which = rng.choice(['first', 'last'])
    r0, ev = rng.randint(20, 55), []
    for i in range(rng.randint(2, 5)):
        lo = r0 + rng.randint(-6, 6)
        ev.append(_nrec(f'n{i}', ['x'], (lo, lo + rng.choice([0, 2, 5, 10]))))
    for i in range(rng.randint(1, 3)):
        ev.append(_prec(f'y{i}', ['y'], _span(rng, 5, 80)))
    a, b = ('N', 'A') if rng.random() < 0.5 else ('A', 'N')
    q = _q([{'id': 'N', 'concept': 'x', 'polarity': ABSENT, 'occurrence': which}, {'id': 'A', 'concept': 'y'}],
           [_after(rng, 'r', a, b)], scope=rng.choice(['any', 'within', 'from_start']))
    return q, _p(ev, (10, 75))


def s1_family_m(rng):
    """M: records listing several concepts, mixed polarities; two or three steps of either polarity on either concept."""
    ev = []
    for i in range(rng.randint(3, 8)):
        cs = rng.choice([['x'], ['y'], ['x', 'y'], ['y', 'x'], ['x', 'z']])
        ev.append(_nrec(f'n{i}', cs, _span(rng, 0, 85)) if rng.random() < 0.5 else _prec(f'p{i}', cs, _span(rng, 0, 85)))
    steps = [{'id': 'N', 'concept': rng.choice('xy'), 'polarity': ABSENT, 'occurrence': rng.choice(['any', 'first', 'last'])},
             {'id': 'A', 'concept': rng.choice('xyz')}]
    if rng.random() < 0.4:
        steps.append({'id': 'M', 'concept': rng.choice('xy'), 'polarity': ABSENT})
    ids = [s['id'] for s in steps]
    rel = [_after(rng, f'r{i}', *rng.sample(ids, 2)) for i in range(len(steps) - 1)]
    return _q(steps, rel), _p(ev, (0, 90))


def s1_family_a(rng):
    """A (T16): a negative step as an endpoint of a W6 absence; records of X near its ends and negative records of X inside the
    period (a negative record is never a record of X)."""
    x = rng.choice(['x', 'z'])
    steps = [{'id': 'N', 'concept': 'x', 'polarity': ABSENT, 'occurrence': rng.choice(['any', 'any', 'first', 'last'])}]
    ev = [_nrec(f'n{i}', ['x'], _span(rng, 15, 45, (0, 0, 2))) for i in range(rng.randint(1, 3))]
    shape = rng.choice(['start', 'end', 'pair', 'pair'])
    rel = []
    if shape == 'pair':
        steps.append({'id': 'A', 'concept': 'y'})
        ev += [_prec(f'y{i}', ['y'], _span(rng, 40, 80)) for i in range(rng.randint(1, 2))]
        a, b = ('N', 'A') if rng.random() < 0.7 else ('A', 'N')
        rel += [{'id': 'r', 'kind': 'after', 'from': a, 'to': b, 'min': 0},
                {'id': 'no', 'kind': 'absent', 'from': a, 'to': b, 'concept': x}]
        inside = (46, 60)
    elif shape == 'start':
        rel.append({'id': 'no', 'kind': 'absent', 'from': 'START', 'to': 'N', 'concept': x})
        inside = (5, 14)
    else:
        rel.append({'id': 'no', 'kind': 'absent', 'from': 'N', 'to': 'END', 'concept': x})
        inside = (50, 75)
    for i in range(rng.randint(1, 3)):                 # negative records of X inside the period
        ev.append(_nrec(f'm{i}', [x], _span(rng, *inside, (0, 0, 1))))
    for i in range(rng.randint(0, 2)):                 # records of X near the ends
        ev.append(_prec(f'q{i}', [x], _span(rng, 0, 85, (0, 1, 3))))
    return _q(steps, rel), _p(ev, (0, 85))


def s1_family_r(rng):
    """R (T24, T1): relation relaxations (`extend_max`, `extend_grace`) around N, `during` with N as the `to` side (N's start
    inside a positive course; N as `from` would read its end), `widen_concept` on positive steps only."""
    q, p = s1_family_n(rng)
    relax = []
    bounded = [r for r in q['relations'] if r['kind'] == 'after' and r.get('max') is not None]
    if bounded:
        r = bounded[0]
        relax.append({'id': 'longer', 'kind': 'extend_max', 'cost': '0.25', 'relation': r['id'], 'max': r['max'] + 25})
    positive = [s for s in q['steps'] if s.get('polarity') != ABSENT]
    if rng.random() < 0.6:
        host = positive[0]['id']
        q['relations'].append({'id': 'in', 'kind': 'during', 'from': host, 'to': 'N', 'grace': rng.choice([0, 0, 2])})
        relax.append({'id': 'grace', 'kind': 'extend_grace', 'cost': '0.5', 'relation': 'in', 'grace': 12})
        for e in p['events']:
            if e.get('polarity') is None and rng.random() < 0.5:
                e0 = e['start'][1] + rng.randint(3, 25)
                e['end'] = [e0, e0 + rng.choice([0, 4])]
    if rng.random() < 0.4:
        relax.append({'id': 'widen', 'kind': 'widen_concept', 'cost': '0.5', 'step': rng.choice(positive)['id'],
                      'concept': 'w'})
        for e in p['events']:
            if e.get('polarity') is None and rng.random() < 0.5:
                e['concepts'] = [*e['concepts'], 'w']
    q['relaxations'] = relax
    q['budget'] = rng.choice([1, 1, '0.5'])
    return q, p


def s1_family_g(rng):
    """G: `random_case` unchanged, then one negative step after or before a random step, and 1-4 negative records."""
    q, p = code('patterns.test_trajectory_graph').random_case(rng, rng.choice(('chain', 'tree', 'graph')), True)
    c = rng.choice('xy')
    other = rng.choice([s['id'] for s in q['steps']])
    q['steps'].append({'id': 'N', 'concept': c, 'polarity': ABSENT, 'occurrence': rng.choice(['any', 'first', 'last'])})
    q['relations'].append(_after(rng, 'rn', *(('N', other) if rng.random() < 0.5 else (other, 'N'))))
    for i in range(rng.randint(1, 4)):
        p['events'].append(_nrec(f'neg{i}', [rng.choice('xxy')], _span(rng, 0, 80, (0, 0, 3))))
    return q, p


S1_MAKERS = {'N': s1_family_n, 'B': s1_family_b, 'F': s1_family_f, 'M': s1_family_m, 'A': s1_family_a, 'R': s1_family_r,
             'G': s1_family_g}


def _small(rng, q):
    if rng.random() < SMALL_SHARE:
        q['search_budget'] = rng.choice([rng.randint(1, 5), rng.randint(5, 40), rng.randint(40, 200)])
        return True
    return False


def s1_case(rng):
    u = rng.random()
    fam = next(f for f, top in S1_FAMILIES if u < top)
    q, p = S1_MAKERS[fam](rng)
    return fam, _small(rng, q), q, p


def s1_failures(T, ref, q, p, engine, oracle, small):
    """W6's S1 must-hold (`w6.s1_failures`), with the relaxed `small_exact_stopped` skip from the start (W6's case 1230): a
    relaxed `possible`, `complete: false` at a small budget where the reference's relaxed match on the same set is exact."""
    if small and engine['status'] == 'relaxed' and engine.get('certainty') == 'possible' and engine.get('complete') is False \
            and oracle['status'] == 'relaxed' and (oracle.get('relaxations'), oracle.get('certainty')) == \
            (engine.get('relaxations'), 'exact'):
        return [], 'small_exact_stopped (relaxed)'
    return w6.s1_failures(T, ref, q, p, engine, oracle, small)


def reference_of(cases, label, quiet=True, extended=False):
    """S1 (6): per case, the engine (inside `negatives_loaded`) against `trajectory_graph_reference.match`; the facade
    (`api.match_events`, which loads negatives itself) against the reference's view on full-budget cases."""
    T, ref, api, TG = code('patterns.test_trajectory_graph'), code('patterns.trajectory_graph_reference'), code('patterns.api'), \
        code('patterns.trajectory_graph')
    features, statuses, skipped, fails, facade = Counter(), Counter(), Counter(), [], []
    for k in range(cases):
        fam, small, q, p = s1_case(case_rng(label, 'S1', k, extended))
        features[f'family {fam}'] += 1
        features['small budget (reported)'] += small
        try:
            with TG.negatives_loaded():
                engine = TG.match(q, p)
        except ValueError as error:
            fails.append({'case': k, 'family': fam, 'wrong': [f'a valid request refused: {w6.refusal_of(error)}'], 'query': q})
            continue
        oracle = ref.match(q, p)
        try:
            wrong, skip = s1_failures(T, ref, q, p, engine, oracle, small)
        except Exception as error:      # noqa: BLE001 (a plant may break a binding's shape)
            wrong, skip = [f'the check raised {type(error).__name__}: {error}'], None
        if skip:
            skipped[skip] += 1
        else:
            statuses[engine['status']] += 1
            features['decided (reported)'] += 1
            features['a negative step bound (reported)'] += engine['status'] in ('exact', 'possible') and \
                'N' in (engine.get('binding') or {})
        if wrong:
            fails.append({'case': k, 'family': fam, 'wrong': wrong, 'query': q, 'patient': p} if len(fails) < 5
                         else {'case': k, 'family': fam, 'wrong': wrong})
        if not small and not skip:
            got = api.match_events(q, [p])['results'][0]
            if T.differential_view(got) != T.differential_view(oracle, reference=True):
                facade.append(k)
        if not quiet and (k + 1) % 5000 == 0:
            print(f'reference: {k + 1} cases, {len(fails)} failing', file=sys.stderr, flush=True)
    features['cases'] = cases
    floors, short = w6.floors_of(features, S1_FLOORS)
    return {'label': label, 'cases': cases, 'extended': extended, 'skipped': dict(sorted(skipped.items())),
            'statuses': dict(sorted(statuses.items())), 'features': dict(sorted(features.items())), 'floors': floors,
            'floors_short': short, 's1_failing_cases': len(fails), 'examples': fails[:5],
            'facade_failing_cases': len(facade), 'facade_examples': facade[:10], 'failure_total': len(fails) + len(facade)}


def reference(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    with planted(plant_of(args, 'reference')):
        report = reference_of(args.cases or (S1_FLOORS['cases'] * (2 if args.extend else 1) if args.ruled else 2000), label,
                              quiet=False, extended=args.extend)
    if not args.ruled:
        report['floors_note'] = 'development size: the floors are the ruled ones, read at the cases drawn'
    return finish(args, 'reference', report, started)


def s4_case(rng):
    fam = rng.choice(S4_FAMILIES)
    q, p = S1_MAKERS[fam](rng)
    return fam, _small(rng, q), q, p


def worlds_of(cases, label, extended=False):
    """S4 (6): families N, B, F and A at equal shares, 15% at small budgets; each result's claims checked against every world by
    `trajectory_graph_worlds.check` (a draw with more than WORLDS_MAX worlds is replaced, named and counted)."""
    W, TG = code('patterns.trajectory_graph_worlds'), code('patterns.trajectory_graph')
    fails, features, statuses, skipped = [], Counter(), Counter(), Counter()
    k, judged = -1, 0
    while judged < cases and k < 3 * cases:
        k += 1
        fam, small, q, p = s4_case(case_rng(label, 'S4', k, extended))
        horizon = W._horizon(q, p)
        if W.count_worlds(p, horizon) > WORLDS_MAX:
            skipped[f'more than {WORLDS_MAX} worlds'] += 1
            continue
        judged += 1
        try:
            with TG.negatives_loaded():
                result = TG.match(q, p)
        except ValueError as error:
            fails.append({'case': k, 'family': fam, 'wrong': [f'a valid request refused: {w6.refusal_of(error)}']})
            continue
        statuses[result['status']] += 1
        features[f'family {fam}'] += 1
        features['small budget (reported)'] += small
        features['decided claims (reported)'] += result['status'] in ('exact', 'possible', 'relaxed') or \
            (result['status'] == 'none' and result.get('complete', True))
        try:
            wrong = W.check(result, q, p, horizon)
        except Exception as error:      # noqa: BLE001
            wrong = [f'the check raised {type(error).__name__}: {error}']
        if wrong:
            fails.append({'case': k, 'family': fam, 'small': small, 'wrong': wrong, 'query': q, 'patient': p} if len(fails) < 5
                         else {'case': k, 'family': fam, 'small': small, 'wrong': wrong})
    features['cases'] = judged
    floors, short = w6.floors_of(features, S4_FLOORS)
    return {'label': label, 'cases': judged, 'drawn': k + 1, 'skipped': dict(skipped), 'statuses': dict(sorted(statuses.items())),
            'features': dict(sorted(features.items())), 'floors': floors, 'floors_short': short,
            's4_failing_cases': len(fails), 'examples': fails[:5], 'failure_total': len(fails)}


def worlds(args):
    started = time.perf_counter()
    label = check_label(args.label, args.ruled, (RULED_LABEL, DEFECTS_LABEL))
    with planted(plant_of(args, 'worlds')):
        report = worlds_of(args.cases or (S4_FLOORS['cases'] * (2 if args.extend else 1) if args.ruled else 2000), label,
                           extended=args.extend)
    if not args.ruled:
        report['floors_note'] = 'development size: the floors are the ruled ones, read at the cases drawn'
    return finish(args, 'worlds', report, started)


# --- C (`census`): the census through the page translator; the predicted refusals; page parity ------------------------------------

CENSUS_PLANT_MARKER = 'W17_PLANT_MARKER'
PAGE_PRELOAD = r"""
// w17_measure: a planted page (C): the page's source rewritten as it is read (W6's method). Writes the marker once every swap
// applied, so that a swap no longer matching is a crash of the plant (not caught), never a catch by an error.
const fs = require('fs');
const read = fs.readFileSync;
const swaps = SWAPS;
const done = new Set();
fs.readFileSync = function (file, ...rest) {
  const out = read.call(this, file, ...rest);
  if (typeof file !== 'string' || typeof out !== 'string') return out;
  let text = out;
  swaps.forEach(([suffix, a, b], i) => {
    if (!file.endsWith(suffix)) return;
    if (!text.includes(a)) throw new Error('w17 page plant: ' + suffix + ' no longer holds ' + JSON.stringify(a));
    text = text.split(a).join(b);
    done.add(i);
  });
  if (done.size === swaps.length && process.env.W17_PLANT_MARKER) fs.writeFileSync(process.env.W17_PLANT_MARKER, String(done.size));
  return text;
};
"""
PAGE_SWAPS = {       # w8-planner's sites at feature/w17-page 9fdccf5 (plants.json): each `from` occurs once
    'page_negative_as_positive': [('trajectory/app.js', '  if (isNegative(n)) return negativeCandidates(view, n);\n', '  if (false) return negativeCandidates(view, n);\n')],
    'translator_drops_polarity': [('trajectory/store_request.js', "concept: alts.length >= 2 ? alts : n.concept, ...(storeNegative(n) ? {polarity: 'absent'} : {}), occurrence", 'concept: alts.length >= 2 ? alts : n.concept, occurrence')],
    'page_gene_nrv_only': [('shared/core.js', '      if (!GENE_NEGATIVE.includes(c)) break;\n', "      if (c !== 'no relevant variant') break;\n")],
    'page_event_window_answers': [('trajectory/app.js', '  if (def.nodes.some(isNegative) && eventPlaced(def.window))\n', '  if (false && def.nodes.some(isNegative) && eventPlaced(def.window))\n')],
    'page_negative_counted_as_x': [('trajectory/app.js', '  if (isNegative(n)) return negativeCandidates(view, n);\n', "  if (isNegative(n)) return negativeCandidates(view, n);\n  if (n.id === '@absence') return [...candidates(view, {...n, id: '@x'}, relax, win), ...negativeCandidates(view, n)].sort((a, b) => a.e - b.e);\n")],
    'translator_writes_present': [('trajectory/store_request.js', "...(storeNegative(n) ? {polarity: 'absent'} : {}), occurrence", "polarity: storeNegative(n) ? 'absent' : 'present', occurrence")],
}


@contextlib.contextmanager
def page_planted(name, tmp):
    """Every node process started inside the block reads the planted page (NODE_OPTIONS --require), so the census, the S5 (i)
    censuses and the parity run all see it. Yields the marker path (written once every swap applied)."""
    if name not in PAGE_PLANTS:
        yield None
        return
    if not PAGE_SWAPS.get(name):
        unbound(name, 'its page swaps are not written yet (w8\'s sites)')
    preload = Path(tmp) / f'{name}.cjs'
    preload.write_text(PAGE_PRELOAD.replace('SWAPS', json.dumps(PAGE_SWAPS[name])))
    marker = Path(tmp) / f'{name}.applied'
    held = {k: os.environ.get(k) for k in ('NODE_OPTIONS', CENSUS_PLANT_MARKER)}
    os.environ['NODE_OPTIONS'] = f'{held["NODE_OPTIONS"] or ""} --require {preload}'.strip()
    os.environ[CENSUS_PLANT_MARKER] = str(marker)
    try:
        yield marker
    finally:
        for k, v in held.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


CENSUS_TIMEOUT_S = 1800      # one cohort's parity takes under 2 minutes on dev; 15 h of silence was a hang (2026-12-29)


def census_requests(path, node, which='census', label=None):
    """`w17_requests.cjs` on one cohort: `census` (the cases as the page translates them, or its refusals, with the predicted code)
    or `parity` (the exported page/store parity, each difference classified by the exported `causes`)."""
    argv = [node, str(ROOT / 'demos/mockups/w17_requests.cjs'), '--cohort', str(path), '--set', which]
    if label:
        argv += ['--label', label]
    try:
        out = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=CENSUS_TIMEOUT_S,
                             env={**os.environ, 'PYTHON': os.environ.get('PYTHON') or sys.executable})
    except subprocess.TimeoutExpired as error:     # a hang fails loudly (a crash of the rule, never a catch)
        raise RuntimeError(f'w17_requests.cjs --set {which} on {Path(path).name} did not finish in {CENSUS_TIMEOUT_S} s: '
                           f'{(error.stderr or b"")[-400:]!r}') from None
    if out.returncode:
        raise SystemExit(f'w17_requests.cjs --set {which} failed: {out.stderr[-600:]}')
    return json.loads(out.stdout)


def predicted_w17(spec):
    """The refusal a census request should get, read from the request alone, in the engine's refusal order (T18): an index window
    with a negative step (INDEX_WINDOW_NEGATIVE_UNSUPPORTED, the store's check before the engine's); a negative step beside a
    conditioned step (a gene step, a count, an Nth, a value: NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED); else answered."""
    q, conditions = spec['query'], spec.get('conditions') or {}
    if not has_negative(q):
        return None
    if spec.get('index') is not None:
        return 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED'
    neg = negative_ids(q)
    for s in q['steps']:
        if s['id'] in neg:
            continue
        concept = s['concept'] if isinstance(s['concept'], str) else ''
        if concept.startswith('gene:') or s['id'] in (conditions.get('steps') or {}) or \
                s.get('occurrence') not in (None, 'any', 'first', 'last'):
            return 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED'
    return None


def census_cell(case):
    """A census cell: the template, the concept's class (a negated concept, a gene, febrile_seizure, the medicine), the setting."""
    c = case['concept']
    return (case['template'], c if c in EXTRA_CONCEPTS else 'a gene' if c.startswith('gene:') else 'a negated concept',
            case['setting'])


EVENT_TEMPLATE = 'an event-placed window'
ABSENCE_FIRST_TEMPLATE = 'the first statement as an endpoint of an absence'
COUNTED_X_CONCEPTS = {'dev_regression': None, 'hypomelanotic_macule': None, 'developmental_concern': 'crafted'}   # T28 (4)


def _cell_parts(cell):
    template, concept, setting = cell.split(' / ')
    return template, concept, setting


PLANT_CELLS = {    # 6.1's triggering cells per census plant, from each cohort's per-cell rows ({cell: {why, predicted, outcome}})
    'page_negative_as_positive': lambda cohort, cell, row: row['predicted'] is None,                  # every negative cell answered
    'translator_drops_polarity': lambda cohort, cell, row: row['predicted'] is None,                  # every such cell
    'page_gene_nrv_only': lambda cohort, cell, row: cohort == 'crafted' and _cell_parts(cell)[1] == 'gene:SCN1A'
    and row['predicted'] is None,                                                                       # T5's 12 crafted gene cells
    'page_event_window_answers': lambda cohort, cell, row: _cell_parts(cell)[0] == EVENT_TEMPLATE,
    'page_negative_counted_as_x': lambda cohort, cell, row: _cell_parts(cell)[0] == ABSENCE_FIRST_TEMPLATE
    and _cell_parts(cell)[2] == 'stated findings' and _cell_parts(cell)[1] in COUNTED_X_CONCEPTS
    and COUNTED_X_CONCEPTS[_cell_parts(cell)[1]] in (None, cohort),
}


EQUIVALENCE_PLANTS = ('page_negative_as_positive', 'page_negative_counted_as_x')   # answer-level plants (#103 B, #104); any other
# uncaught cell is missed


def equivalence_reason(cell, rows):
    """An equivalent cell's data reason, from the unplanted rows of every cohort that plans it: how many patients have a usable
    negative of the concept in their own window, how many matched, how many bound a negative."""
    template, concept, setting = _cell_parts(cell)
    usable = sum(r.get('usable') or 0 for r in rows.values())
    matched = sum(r.get('matched') or 0 for r in rows.values())
    described = sum(r.get('described') or 0 for r in rows.values())
    later = sum(r.get('later') or 0 for r in rows.values())
    head = f'{setting} {concept}: ' + ('no usable negatives in any cohort' if not usable else
                                        f'{usable} patients with a usable negative over {len(rows)} cohorts')
    tail = 'no patient has a later negative of X inside the period' if template == ABSENCE_FIRST_TEMPLATE and not later else \
        f'{later} patients with two usable negatives or more'
    return f'{head}; {tail}; {matched} matched, {described} bound negatives (unplanted)'


def plant_cells(plant, per_cell, base=None):
    """A census plant's planned cells (6.1), judged per cell pooled over every census cohort run (ruling #103): caught when C fails
    the cell on some cohort (the cohorts that caught it named); equivalent when, on every cohort that plans it, the planted run's
    answers (page and store, per patient, or its refusal) equal the unplanted run's (`base`, compared by digest) and nothing
    fires; otherwise missed. Without `base` an uncaught cell is missed."""
    pooled = {}
    for cohort, rows in per_cell.items():
        for cell, row in rows.items():
            if not PLANT_CELLS[plant](cohort, cell, row):
                continue
            mine = pooled.setdefault(cell, {'caught_on': [], 'equal_on': [], 'differs_on': []})
            if row['why']:
                mine['caught_on'].append(cohort)
            elif plant in EQUIVALENCE_PLANTS and base is not None and \
                    (base.get(cohort) or {}).get(cell, {}).get('answers') == row.get('answers') is not None:
                mine['equal_on'].append(cohort)
            else:
                mine['differs_on'].append(cohort)
    caught = {c: v['caught_on'] for c, v in sorted(pooled.items()) if v['caught_on']}
    equivalent = sorted(c for c, v in pooled.items() if not v['caught_on'] and not v['differs_on'])
    missed = {c: v['differs_on'] for c, v in sorted(pooled.items()) if not v['caught_on'] and v['differs_on']}
    reasons = {c: equivalence_reason(c, {co: base[co][c] for co in pooled[c]['equal_on']}) for c in equivalent}
    return {'planned': len(pooled), 'caught': len(caught), 'equivalent': len(equivalent), 'missed': sorted(missed),
            'caught_on': caught, 'equivalent_cells': reasons, 'missed_on': missed,
            'planned_per_cohort': dict(Counter(co for cohort, rows in per_cell.items() for co in [cohort]
                                               for cell, row in rows.items() if PLANT_CELLS[plant](cohort, cell, row)))}


PAGE_CELL_COMPARED = ('patients', 'equal', 'matched', 'described')


def cell_fails(row):
    """Why one per-cell row (`w17_requests.cjs --set cells`) fails C: [] when it passes."""
    out = []
    if row['outcome'] in ('engine refused', 'store refused', 'unasked'):
        out.append(row['outcome'] + (f' ({row["engineRefused"]})' if row.get('engineRefused') else ''))
    if row['outcome'] == 'answered' and row.get('predicted'):
        out.append(f'answered where {row["predicted"]} was predicted')
    out += [f'page check: {m}' for m in row['checks']]
    if row['unexplained']:
        out.append(f'UNEXPLAINED x{len(row["unexplained"])}')
    if row['descriptionDiffs']:
        out.append(f'description differs x{len(row["descriptionDiffs"])}')
    if row.get('bindingFailures'):
        out.append(f'page binding of a negative step not a negative item x{len(row["bindingFailures"])}')
    if row.get('browserDiffs'):
        out.append(f'page own search differs from its engine path x{len(row["browserDiffs"])}')
    return out


def census_cohort(cohort, node, tally, cells, fails, examples, per_cell=None):
    """C on one cohort: each translated case answered, or refused with exactly its predicted code (by the translator, the page's
    own refusal; or by the server); the tool's own prediction equal to the page's; the page/store parity, failing only on
    UNEXPLAINED (and on the page's own checks). Then the same comparison cell by cell (`--set cells`, the census plants being
    unit-like per cell): `per_cell['cells'][cohort][cell]` lists why each cell fails ([] when it passes); unplanted, its totals must equal
    the exported parity's."""
    got = census_requests(cohort.path, node)
    case_fails = {}
    for case in got['cases']:
        before = Counter(fails)
        census_case(cohort, case, tally, cells, fails, examples)
        grown = [k for k in fails if fails[k] > before[k]]
        if grown:
            case_fails[case['name']] = 'census: ' + grown[0]
    parity = census_parity(cohort, node, tally, fails, examples)
    if per_cell is not None:
        per_cell.setdefault('by_cohort', {})[str(cohort.name)] = cohort_summary(parity)
    rows = census_requests(cohort.path, node, 'cells', str(cohort.name))
    per_cell = per_cell if per_cell is not None else {'cells': {}, 'doubles': []}
    mine = per_cell['cells'].setdefault(str(cohort.name), {})
    totals, causes = Counter(), Counter()
    for row in rows['cells']:
        why = cell_fails(row) + ([case_fails[row['cell']]] if row['cell'] in case_fails else [])
        mine[row['cell']] = {'why': why, 'predicted': row['predicted'], 'outcome': row['outcome'], 'answers': row['answers'],
                             'patients': row['patients'], 'matched': row['matched'], 'described': row['described'],
                             'usable': row.get('usable'), 'later': row.get('later')}
        tally['cells compared one by one'] += 1
        tally['cells failing'] += bool(why)
        for k in PAGE_CELL_COMPARED:
            totals[k] += row[k]
        totals['bindingFailures'] += len(row.get('bindingFailures') or ())
        causes.update(row['causes'])
        for d in row['doubles']:
            tally['parity results with two causes or more'] += 1
            tally[f'parity results with causes {" + ".join(d["causes"])}'] += 1
            per_cell['doubles'].append([str(cohort.name), row['cell'], d['patient'], d['causes'], d['page'], d['store']])
    if not rows.get('sidecar'):
        fails['C: the store holds no sidecar'] += 1
    clean = parity is not None and not parity.get('failures') and not parity.get('engineRefused')
    if clean:
        theirs = {k: parity.get(k) or 0 for k in PAGE_CELL_COMPARED}
        theirs['bindingFailures'] = len(parity.get('bindingFailures') or ())
        totals['bindingFailures'] += 0
        if dict(totals) != theirs or dict(causes) != (parity.get('causes') or {}):
            fails['C: the per-cell comparison differs from the exported parity'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, 'cells', dict(totals), dict(causes), 'parity', theirs, parity.get('causes')])
        if any(v['why'] for v in mine.values()):
            fails['C: a cell fails one by one where the exported parity passed'] += sum(1 for v in mine.values() if v['why'])


def census_case(cohort, case, tally, cells, fails, examples):
    """One census case (C): answered, or refused with exactly its predicted code; the tool's prediction equal to the page's."""
    cell = census_cell(case)
    cells.setdefault(cell, 0)
    want = case.get('predicted')
    if case.get('refused'):
        tally['refused by the translator'] += 1
        if case['refused'] == want:
            cells[cell] += 1
        else:
            fails['C: a translator refusal other than predicted'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, case['name'], 'translator', case['refused'], 'predicted', want])
        return
    spec = {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'partial') if case.get(k) is not None}
    mine = predicted_w17(spec)
    if mine != want:
        fails['C: the page\'s prediction differs from the tool\'s'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, case['name'], 'page', want, 'tool', mine])
    answer, code_ = w5.served_safely(cohort, copy.deepcopy(spec), fails, examples, case['name'])
    if answer is None:
        tally['refused by the server'] += 1
        if code_ == want:
            cells[cell] += 1
        else:
            fails['C: refused other than predicted'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, case['name'], 'served', code_, 'predicted', want])
        return
    tally['answered'] += 1
    if want is not None:
        fails['C: answered where a refusal was predicted'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, case['name'], 'answered', 'predicted', want])
        return
    cells[cell] += 1


def cohort_summary(parity):
    """One cohort's parity as reported (reporting only, no judgment): its causes by label, patients, equal, answered and refused
    by both."""
    return {'causes': dict(sorted((parity.get('causes') or {}).items())),
            **{k: parity.get(k) or 0 for k in ('patients', 'equal', 'answered', 'refusedBoth')}}


def census_parity(cohort, node, tally, fails, examples):
    parity = census_requests(cohort.path, node, 'parity', str(cohort.name))
    for cause, n in (parity.get('causes') or {}).items():
        tally[f'parity cause: {cause}'] += n
    for k in ('answered', 'refusedBoth', 'patients', 'equal', 'matched', 'described'):
        tally[f'parity {k}'] += parity.get(k) or 0
    tally['page engine requests asked one by one'] += parity.get('engineAsked') or 0
    for r in parity.get('engineRefused') or ():          # a mismatch against PREDICTED (team-lead's ruling), never a crash
        fails['C: the page\'s engine request refused against its prediction'] += 1
        tally[f'catches by refusal ({r["code"]})'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, r['name'], 'engine refused', r['code'], 'predicted', r['predicted']])
    tally['catches by answer difference (UNEXPLAINED)'] += len(parity.get('unexplained') or ())
    for item in parity.get('unexplained') or ():
        fails['C: a page/store difference with no named cause (UNEXPLAINED)'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, 'UNEXPLAINED', item])
    for item in parity.get('bindingFailures') or ():      # ledger #104 B: a negative step the page bound to a non-negative item
        fails['C: a negative step the page bound to a non-negative item'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, 'binding', item])
    for item in parity.get('descriptionDiffs') or ():
        fails['C: a bound negative described otherwise than the page\'s own item'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, 'description', item])
    for what, detail in parity.get('failures') or ():
        fails[f'C: {what}'] += 1
        if len(examples) < 30:
            examples.append([cohort.name, what, detail])
    return parity


def census(args):
    started = time.perf_counter()
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    node = node_of(args)
    plant = plant_of(args, 'census')
    tally, cells, fails, examples = Counter(), {}, Counter(), []
    per_cell = {'cells': {}, 'doubles': [], 'by_cohort': {}}
    SP = code('patterns.store_partial')
    held = SP.DEADLINE_S
    SP.DEADLINE_S = 10 ** 6            # T25: the census runner lifts the hosted deadline, as the unit test does
    try:
        with tempfile.TemporaryDirectory(prefix='w17-census-') as tmp, page_planted(plant, tmp) as marker:
            for name in names:
                cohort = open_cohort(name, tmp)
                try:
                    census_cohort(cohort, node, tally, cells, fails, examples, per_cell)
                finally:
                    cohort.close()
            if marker is not None and not marker.is_file():
                raise SystemExit(f'{plant}: the preload never applied its swaps: not a planted run')
    finally:
        SP.DEADLINE_S = held
    empty = sorted(' | '.join(c) for c, n in cells.items() if n < 1)
    report = {'cohorts': [str(n) for n in names], 'tally': dict(sorted(tally.items())),
              'cells': {' | '.join(c): n for c, n in sorted(cells.items())}, 'empty_cells': empty, 'floors_short': empty,
              'per_cell': per_cell['cells'], 'doubles': per_cell['doubles'], 'by_cohort': per_cell['by_cohort'],
              'failures': dict(fails), 'failure_total': sum(fails.values()), 'examples': examples[:30]}
    if plant in PAGE_PLANTS and plant in PLANT_CELLS:
        report['plant_cells'] = plant_cells(plant, per_cell['cells'])
    return finish(args, 'census', report, started)


# --- G (`scope`): changed files within 4.5's list; section 5's untouched -------------------------------------------------------

ALLOWED_W17 = (
    'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
    'patterns/api.py', 'schemas/served-request.schema.json', 'patterns/store_conditions.py', 'patterns/store_negatives.py',
    'demos/mockups/store_trajectory.py', 'demos/mockups/index_simplify.py', 'demos/mockups/trajectory/app.js',
    'demos/mockups/shared/core.js', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/trajectory/workspace.js',
    'tools/d61_measure.py', 'tools/w17_measure.py', 'demos/mockups/w17_requests.cjs', 'demos/mockups/negatives_parity.py',
    '.github/workflows/mockups.yml', 'docs/query-surface.md', 'docs/trajectory-graph-profile.md', 'docs/execution-store.md',
    'docs/api.md', 'docs/api-changelog.md', 'patterns/test_trajectory_graph.py', 'patterns/test_api.py',
    'demos/mockups/test_relation_kinds.cjs', 'verification/closure-bindings.json',
    # T39 (ledger #105): `ruled_w17` enters the five D61 reports' producer rows; the ship steps W6 took (9ac034d, febf5ee,
    # 8b23c88): route 4's freezes in the gate and its tests, and the log entry. Each binds no report.
    'tools/check_report_closure.py', 'tools/check_report_provenance.py', 'tools/test_report_closure.py',
    'tools/test_report_provenance.py', 'docs/decisions/engine-increment-log.md',
    # the contract-check totals (`tools/check_test_counts.py --write`, CI's contracts job): the engine tests W17 adds
    'docs/status.md', 'verification/test-count-report.json')
# 4.4: the 1.4.0 schema's changelog entry (`docs/api-changelog.md`) beside api.md (the plan names api.md; the changelog is the
# version bump's own record)
UNTOUCHED_W17 = (
    'patterns/execution_store.py', 'patterns/synthetic_ingest.py', 'demos/mockups/store_served.py', 'patterns/store_conditions_gene.py',
    'demos/mockups/match_worker.py', 'demos/mockups/index_hull.py', 'demos/mockups/server.py', 'patterns/__init__.py',
    'patterns/temporal_stn.py', 'patterns/trajectory_times.py',
    'tools/w4_measure.py', 'tools/w5_measure.py', 'tools/w6_measure.py', 'demos/mockups/w4_requests.cjs',
    'demos/mockups/alternatives_sweep.js', 'demos/mockups/w5_requests.cjs', 'demos/mockups/endpoint_sweep.js',
    'demos/mockups/w6_requests.cjs', 'demos/mockups/absence_sweep.js', 'demos/mockups/e3d_requests.cjs',
    'demos/mockups/option_sweep.js', 'patterns/test_api_census.py')
UNTOUCHED_PREFIXES_W17 = ('demos/mockups/synthetic/',)          # the generator
SERVED_CHANGES_W17 = ('patterns/trajectory_graph.py', 'patterns/store_negatives.py', 'demos/mockups/store_trajectory.py')


def is_test_w17(path):
    """T26: new or edited tests, binding no report (never `test_api_census.py`, T27)."""
    name = path.rsplit('/', 1)[-1]
    return path != 'patterns/test_api_census.py' and (
        (path.startswith('tools/') and name.startswith('test_w17_') and name.endswith('.py'))
        or (path.startswith('demos/mockups/') and name.startswith('test_') and name.endswith(('.cjs', '.py'))))


def rerun_paths():
    """The reports W17's reruns write (7.3): the stale union less the five frozen (7.2), and W17's own."""
    frozen = {f'verification/{n}-report.json' for n in FROZEN_W17}
    stale = [p for p in stale_union() if p not in frozen]
    return (*stale, *REPORTS.values(), 'verification/w17-regeneration-report.json')


def scope_of(paths):
    allowed = {*ALLOWED_W17, *rerun_paths()}
    untouched = [p for p in paths if p in UNTOUCHED_W17 or p.startswith(UNTOUCHED_PREFIXES_W17)]
    stray = [p for p in paths if p not in untouched and p not in allowed and not is_test_w17(p)]
    missing = [p for p in SERVED_CHANGES_W17 if p not in paths]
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


# --- D (`defects`): each ruled pair, its rule unplanted and planted on the same reduced input, in one run ----------------------

MIN_ITEMS = 30
DEFECT_CASES = {'reference': 15000, 'worlds': 5000}


def reduced_args(args, rule, label, names):
    """D's reduced inputs: S1 15,000 cases, S4 5,000; S2, S3 and U1 the page, the first three seeds and the crafted pass; S5 (i) the
    page census at its own budget, (ii)-(iv) the page and the first three seeds; C every cohort given; L2 3 repeats."""
    seeds = [n for n in names if n not in ('page', 'crafted')][:3]
    crafted = ['crafted'] if 'crafted' in names else []
    cohorts = {'served': ['page', *seeds, *crafted], 'coverage': ['page', *seeds, *crafted], 'unresolved': ['page', *seeds, *crafted],
               'metamorphic': ['page', *seeds]}.get(rule, names)     # C: every cohort given (its plants judged per cell, pooled; #103)
    return argparse.Namespace(**{
        'node': getattr(args, 'node', None), 'ruled': args.ruled, 'any_rule': False, 'output': None, '_nowrite': True,
        '_reduced': True, 'label': label, 'cases': DEFECT_CASES.get(rule), 'extend': False,
        'cohorts': ','.join(map(str, cohorts)), 'base': getattr(args, 'base', None), 'repeats': 3, 'parts': 'i,ii,iii,iv'})


def defects(args):
    """Every planted miss (`PLANTS`, or `--only`) under each rule that must catch it: each rule once unplanted on its reduced input,
    then each plant planted on the same input. A rule catches a plant iff it passes unplanted and fails planted by at least 30
    items (a unit-like pair by one; L2 by the demonstration per class)."""
    started = time.perf_counter()
    label = args.label or (DEFECTS_LABEL if args.ruled else DEV_DEFECTS_LABEL)
    check_label(label, args.ruled, (DEFECTS_LABEL,))
    names = check_cohorts(cohorts_of(args.cohorts), args.ruled)
    only = [p for p in (args.only or '').split(',') if p] or list(PLANTS)
    unknown = [p for p in only if p not in PLANTS]
    if unknown:
        raise SystemExit(f'unknown plants {unknown}')
    plain, table, missed = {}, {}, []
    base_cells = None

    def run(rule, plant):
        sub = reduced_args(args, rule, label, names)
        sub.plant = plant
        t0 = time.perf_counter()
        try:
            report = COMMANDS[rule](sub)
            if isinstance(report, int):
                raise RuntimeError(f'{rule} exited {report} and wrote nothing')
            return report, round(time.perf_counter() - t0)
        except (Exception, SystemExit) as error:
            return {'error': f'{type(error).__name__}: {str(error)[:200]}'}, round(time.perf_counter() - t0)
    rules = list(dict.fromkeys(r for p in only for r in PLANTS[p][2] if r != 'speed'))
    for rule in rules:
        report, seconds = run(rule, None)
        plain[rule] = {'failure_total': report.get('failure_total'), 'error': report.get('error'), 'seconds': seconds,
                       'failures': report.get('failures')}
        if rule == 'census':
            base_cells = report.get('per_cell')
        print(f'defects: {rule} unplanted: failure_total {report.get("failure_total")} {report.get("error") or ""}',
              file=sys.stderr, flush=True)
    for plant in only:
        table[plant] = {}
        for rule in PLANTS[plant][2]:
            report, seconds = run(rule, plant)
            if rule == 'speed':
                table[plant][rule] = {'caught': bool(report.get('caught_on_every_class_with_members')), 'unit_like': True,
                                      'seconds': seconds, 'error': report.get('error'), 'demonstration': report.get('demonstration')}
            else:
                unit = (plant, rule) in UNIT_LIKE
                passes = plain[rule]['error'] is None and plain[rule]['failure_total'] == 0
                items = (report.get('failure_total') or 0) if report.get('error') is None else 0
                caught = passes and items >= (1 if unit else MIN_ITEMS)
                cells = plant_cells(plant, report['per_cell'], base_cells) \
                    if rule == 'census' and plant in PLANT_CELLS and report.get('per_cell') else None
                if rule == 'census' and plant in PLANT_CELLS:      # C's plants are unit-like PER CELL (6 C, 6.1; ruling #101)
                    caught = caught and bool(cells) and cells['planned'] > 0 and not cells['missed']
                table[plant][rule] = {'caught': caught, 'unit_like': unit,
                                      'passes_unplanted': passes, 'failing_items': items, 'seconds': seconds,
                                      'error': report.get('error'), 'failures': report.get('failures'), 'cells': cells}
            print(f'defects: {plant} under {rule}: caught {table[plant][rule]["caught"]} '
                  f'({table[plant][rule].get("failing_items")})'
                  + (f' cells caught {table[plant][rule]["cells"]["caught"]}, equivalent {table[plant][rule]["cells"]["equivalent"]}, '
                     f'missed {len(table[plant][rule]["cells"]["missed"])} of {table[plant][rule]["cells"]["planned"]}'
                     if table[plant][rule].get('cells') else ''), file=sys.stderr, flush=True)
        if not all(table[plant][r]['caught'] for r in PLANTS[plant][2]):
            missed.append([plant, [r for r in PLANTS[plant][2] if not table[plant][r]['caught']]])
    report = {'label': label, 'cohorts': [str(n) for n in names], 'min_items': MIN_ITEMS,
              'unit_like': sorted([list(x) for x in UNIT_LIKE]),
              'plants': {p: {'what': PLANTS[p][0], 'rules': list(PLANTS[p][1]), 'must_catch': list(PLANTS[p][2])} for p in only},
              'pairs': sum(len(PLANTS[p][2]) for p in only), 'unplanted': plain, 'table': table, 'missed': missed,
              'failure_total': len(missed)}
    return finish(args, 'defects', report, started)


# --- the floors table (6.3) --------------------------------------------------------------------------------------------------------

FLOOR_RULES = {'reference': S1_FLOORS, 'served': S2_FLOORS, 'coverage': S3_FLOORS, 'worlds': S4_FLOORS, 'metamorphic': S5_FLOORS,
               'unresolved': U1_FLOORS}


def floors(args):
    """For each development report in `--reports` (`<rule>.json`), each floor's development count, the count at the ruled size
    (x `--scale`, per rule) and its bar; the census's empty cells."""
    started = time.perf_counter()
    root = Path(args.reports)
    scale = json.loads(args.scale) if args.scale else {}
    table, short = {}, []
    for rule, bars in FLOOR_RULES.items():
        path = root / f'{rule}.json'
        if not path.is_file():
            table[rule] = {'report': None}
            short.append(f'{rule}: no development report')
            continue
        rep = json.loads(path.read_text())
        got = {k: (v.get('got') if isinstance(v, dict) else v) for k, v in (rep.get('floors') or {}).items()}
        k = scale.get(rule, 1)
        rows = {f: {'development': got.get(f, 0), 'scaled': round(got.get(f, 0) * k), 'bar': bar,
                    'reaches': round(got.get(f, 0) * k) >= bar} for f, bar in bars.items()}
        table[rule] = {'report': str(path), 'scale': k, 'floors': rows}
        short += [f'{rule}: {f}' for f, row in rows.items() if not row['reaches']]
    census_rep = root / 'census.json'
    if census_rep.is_file():
        empty = json.loads(census_rep.read_text()).get('empty_cells') or []
        table['census'] = {'empty_cells': empty}
        short += [f'census: empty cell {c}' for c in empty]
    report = {'reports': str(root), 'table': table, 'floors_short': short}
    return finish(args, 'floors', report, started)


# --- B2 (`regenerate`): W6's table (groups A, C-H, W, V), W6's own 7 by W6's tool, the frozen five ---------------------------------

FROZEN_W17 = ('w6-speed', 'w6-defects', 'w6-census', 'w6-regeneration', 'w6-exclusions')     # 7.2


def stale_union():
    """The 69 reports W17 stales (7.1), from the repository (`d61_measure.STALE_UNION_W17`: W6's reruns and W6's own reports),
    never from a local file (T39: G must reproduce off the bench)."""
    import d61_measure as d61
    return d61.STALE_UNION_W17


def _group_x():
    """W6's 7 reruns (7.3) by W6's own tool with W6's ruled job's argv (`w6-job.sh`): W6's seeds and labels read from W6's tool."""
    seeds = f'{w6.RULED_SEEDS[0]}-{w6.RULED_SEEDS[-1]}'
    ext = f'{w6.RULED_EXTENSION[0]}-{w6.RULED_EXTENSION[-1]}'
    coh, c30 = ['--cohorts', f'page,{seeds}', '--extension', ext], ['--cohorts', f'page,{seeds}']
    T = 'tools/w6_measure.py'
    argv = {'reference': ['reference', '--ruled', '--label', w6.RULED_LABEL], 'served': ['served', '--ruled', *coh],
            'worlds': ['worlds', '--ruled', '--label', w6.RULED_LABEL],
            'metamorphic': ['metamorphic', '--ruled', '--label', w6.RULED_LABEL, *coh],
            'derived': ['derived', '--ruled', '--cohorts', f'page,{w6.RULED_SEEDS[0]}-{w6.RULED_EXTENSION[-1]}'],
            'stress': ['stress', '--ruled', '--label', w6.STRESS_LABEL], 'unchanged': ['unchanged', '--ruled', *c30]}
    return {f'w6-{k}': ('X', w4.PY, [T, *v, '--node', '{node}'], w6.REPORTS[k]) for k, v in argv.items()}


GROUP_X = _group_x()
GROUPS = 'ACDEGHWVX'


def _expected_exit():
    """W6's, plus w6-reference at 1 (7.4: `met: false`, case 1230; the rerun must equal its figures at exit 1)."""
    return {**w6._expected_exit(), 'w6-reference': 1}


def _frozen():
    return tuple(dict.fromkeys((*w6._frozen(), *(w6.REPORTS[n.split('-', 1)[1]] if n.split('-', 1)[1] in w6.REPORTS
                                                 else f'verification/{n}-report.json' for n in FROZEN_W17))))


def _w17_volatile():
    """W6's VOLATILE, plus T17's four for W6's 7 reruns, and d61-census's `/failure_total` (7.4: the scope cause)."""
    out = {name: list(paths) for name, paths in w6.W6_VOLATILE.items()}
    for name in GROUP_X:
        for key, why in (('/artifacts', 'the artifact digests move with W17\'s changed files'), ('/seconds', 'wall time'),
                         ('/profile', 'the tool\'s profile string'), ('/result_sha256', 'the binding digest over the above')):
            out.setdefault(name, []).append((key, why))
    out.setdefault('w6-unchanged', []).append(('/base', 'the merge base the run was made against and its worktree path'))
    out.setdefault('d61-census', []).append(('/failure_total', '7.4: the scope rule\'s count moves with W17\'s changed files'))
    return out


W17_VOLATILE = _w17_volatile()


def classify(name, path):
    for pattern, reason in W17_VOLATILE.get(name, ()):
        if w4.matches(pattern, path):
            return 'volatile', reason
    return w6.classify(name, path)


def regeneration_equal(old, new, name):
    if name not in GROUP_X:
        return w6.w6_regeneration_equal(old, new, name)
    diff = [p for p in w4.leaves(old, new) if classify(name, p)[0] == 'not in the table']
    return not diff, diff, {}


def reruns(groups):
    out = w6.reruns([g for g in groups if g != 'X'])
    if 'X' in groups:
        out.update(GROUP_X)
    return out


def regenerate(args):
    """B2: each report of the groups asked regenerated by its own tool into its own path and compared with the merge base's copy
    under W17's VOLATILE, with the expected exit codes; group B's `ruled_w17` record folded in under `/d61_reports`; the frozen
    reports checked unchanged. Under the bench lock; the coordinator's rerun only (--ruled)."""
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
    if 'G' in groups:
        if not args.mimic_input:
            raise SystemExit('regenerate: group G needs --mimic-input (the local copy\'s icu/ folder of the pinned open-access demo)')
        mimic = Path(args.mimic_input).resolve()
        if mimic.is_relative_to((ROOT / 'data/local-mimic').resolve()):
            raise SystemExit('regenerate: never data/local-mimic/')
        problems = w4.pin_problems(args.mimic_input)
        if problems:
            raise SystemExit(f'regenerate: the demo copy does not match the pin: {problems}')
    expected = _expected_exit()
    out = {}
    with tempfile.TemporaryDirectory(prefix='w17-regenerate-') as tmp:
        for name, (group, tool, argv, path) in reruns(groups).items():
            if args.only and name not in args.only.split(','):
                continue
            old = w4.committed_of(base, path)
            target = ROOT / path
            saved = Path(tmp) / f'{name}.saved.json'
            if target.exists():
                saved.write_bytes(target.read_bytes())
            fields = {'path': str(target), 'work': str(Path(tmp) / f'work-{name}'), 'mimic': str(args.mimic_input or ''),
                      'lexicons': str(Path.home() / 'ptm-local/lexicons'), 'saved': str(saved)}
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
            if name == 'e3a-linker' and written and saved.exists():
                same, _ = w4.run_command(w4.E3A_SAME[0], w4.E3A_SAME[1:], {}, ROOT, node, fields)
                row['e3a_same_exit_code'] = same
                equal = equal and same == 0
            row['met'] = code_ == row['expected_exit_code'] and written and equal
            out[name] = row
            print(f'{name}: exit {code_}, written {written}, equal {equal}', file=sys.stderr, flush=True)
    frozen = {}
    for path in _frozen():
        then = w4.committed_of(base, path)
        frozen[path] = then is not None and (ROOT / path).is_file() and json.loads((ROOT / path).read_text(encoding='utf-8')) == then
    report = {'base': base, 'groups': groups, 'reports': out, 'frozen_unchanged': frozen, 'expected_exit': expected,
              'volatile': {name: [list(x) for x in paths] for name, paths in W17_VOLATILE.items()}}
    failures = sum(1 for v in out.values() if not v['met']) + sum(1 for ok in frozen.values() if not ok)
    if args.d61_record:
        record = json.loads(Path(args.d61_record).read_text())
        report['d61_reports'] = record
        failures += 1 if record.get('failure_total') or record.get('ruled_exit_code') else 0
    report['failure_total'] = failures
    return finish(args, 'regeneration', report, started)


# --- command line ------------------------------------------------------------------------------------------------------------------

COMMANDS = {'craft': craft, 'fixture': fixture, 'served': served, 'reference': reference, 'worlds': worlds, 'coverage': coverage, 'metamorphic': metamorphic, 'unresolved': unresolved, 'speed': speed, 'scope': scope, 'defects': defects, 'floors': floors, 'regenerate': regenerate, 'census': census}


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
    c = sub.add_parser('fixture')
    c.add_argument('--output')

    def common(c):
        c.add_argument('--output')
        c.add_argument('--node')
        c.add_argument('--ruled', action='store_true')
        c.add_argument('--plant', choices=sorted(PLANTS))
        c.add_argument('--any-rule', dest='any_rule', action='store_true')
        return c
    for name in ('served', 'coverage', 'unresolved', 'census'):
        c = common(sub.add_parser(name))
        c.add_argument('--cohorts', default=DEV_COHORTS)
    c = common(sub.add_parser('metamorphic'))
    c.add_argument('--cohorts', default=DEV_COHORTS)
    c.add_argument('--parts', default='i,ii,iii,iv')
    c.add_argument('--base', help='a checkout of the merge base (default: `git merge-base HEAD origin/main`, checked out)')
    c = common(sub.add_parser('speed'))
    c.add_argument('--repeats', type=int, default=3)
    c.add_argument('--base')
    c = common(sub.add_parser('scope'))
    c = common(sub.add_parser('defects'))
    c.add_argument('--cohorts', default=DEV_COHORTS + ',crafted')
    c.add_argument('--label')
    c.add_argument('--only')
    c.add_argument('--base')
    c = common(sub.add_parser('floors'))
    c.add_argument('--reports', required=True)
    c.add_argument('--scale', help='JSON {rule: factor}')
    c = common(sub.add_parser('regenerate'))
    c.add_argument('--group', required=True)
    c.add_argument('--only')
    c.add_argument('--mimic-input', dest='mimic_input')
    c.add_argument('--d61-record', dest='d61_record')
    for name in ('reference', 'worlds'):
        c = common(sub.add_parser(name))
        c.add_argument('--label', default=DEV_LABEL)
        c.add_argument('--cases', type=int)
        c.add_argument('--extend', action='store_true')
    return p


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if argv and argv[0] in ('_speed', '_l3'):       # the speed children
        return {'_speed': _speed, '_l3': _l3}[argv[0]](*argv[1:3]) or 0
    args = parser().parse_args(argv)
    return exit_code(COMMANDS[args.command](args))


if __name__ == '__main__':
    sys.exit(main())
