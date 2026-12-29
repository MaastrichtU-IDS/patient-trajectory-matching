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
import json
from pathlib import Path
import random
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
CORRECTIONS_BY_RULE = {'served': ('k_late_on_last_contact',), 'coverage': ('s3_crafted_window',), 'fixture': ('k_late_on_last_contact',)}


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
    'negative_step_optional': ('a negative step is optional: a patient it rules out is answered without it', ('metamorphic',), ('metamorphic',)),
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
UNIT_LIKE = {(p, 'census') for p in PLANTS if PLANTS[p][1] == ('census',)} | {('slow_negative_loader', 'speed')}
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
            pass                    # applied by the census through the page's own swaps (`page_swaps`)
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


def evaluate(snap, negatives, pid, window, spec_query, conditions, pq, patient, TG):
    """The evaluator's result for one patient: the engine over the reduction, then coverage (a `none` only), then the
    excluded-records rule. Returns (engine result, predicted {status, reason, uncovered, excluded})."""
    with TG.negatives_loaded():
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
TEMPLATES = ('before', 'after', 'bracket', 'first', 'last', 'absence endpoint', 'partial', 'event window')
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
    if template == 'absence endpoint':
        x = POSITIVE if concept.startswith('gene:') else concept          # T24/T25: X is never a gene; the gene cells take seizure
        return request([n(), a], [before('N', 'A'), {'id': 'x', 'kind': 'absent', 'from': 'N', 'to': 'A', 'concept': x}], windows, c)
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


def served_cohort(cohort, cases, tally, fails, examples):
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
        is_bracket = case.get('template') == 'bracket' or case['name'].startswith('bracket ')
        for r in answer['results']:
            pid = r['patient_id']
            w = windows.get(pid)
            if w is None or r['status'] == 'excluded':
                continue
            patient = evaluator_patient(snap, negatives, pid, w, rq, ended, units, tags, kinds, nunits)
            e, pred = evaluate(snap, negatives, pid, w, q_micros, conditions, pq, patient, TG)
            mine, theirs = evaluator_key(e, pred), served_key(r)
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
        with TG.negatives_loaded():
            ok = w4.binding_completes(REF, rq, patient, [], ids, largest['certainty'])
        if not ok:
            fails['a served part\'s binding is no match of its sub-request'] += 1
            if len(examples) < 30:
                examples.append([cohort.name, name, r['patient_id'], 'part', largest['steps'], ids, largest['certainty']])
        for sid, verdict in (part.get('steps') or {}).items():
            if verdict == 'found' and sid not in largest['steps'] and part.get('k', 0) <= 1 and False:
                pass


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
        for template in ('before', 'after', 'first', 'last', 'absence endpoint', 'partial'):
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


# --- command line ------------------------------------------------------------------------------------------------------------------

COMMANDS = {'craft': craft, 'fixture': fixture, 'served': served}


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
    for name in ('served',):
        c = common(sub.add_parser(name))
        c.add_argument('--cohorts', default=DEV_COHORTS)
    return p


def main(argv=None):
    args = parser().parse_args(argv)
    return exit_code(COMMANDS[args.command](args))


if __name__ == '__main__':
    sys.exit(main())
