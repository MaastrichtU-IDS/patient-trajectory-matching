#!/usr/bin/env python3
"""D61 rules 5, 6, 7 and 8 (plan section 5): the partial against the truth arms and the generator's truth.

    arms_of            rule 5: every decided K2 sub-result against T's answer to the same sub-request (`e0.transition_ok`)
    truth_links        rule 6 (and R4): every found single's bound record names a generator truth event of its concept
    usefulness         rule 7: mean k of non-matching Dravet patients minus that of the others, per template and setting
    nothing_against_u  rule 8 (reported) and R2: `nothing` and `part` against U, K2 plus the truth no record names

The evaluator's reading of a request is `d61_measure`'s (`anchor_steps`, `check_part` through `sub_spec`); the sub-requests
are asked through the served path (`TrajectoryStore.match`, flag off). Nothing here imports `patterns.store_partial` or
`e0d_measure` (an import check in `test_d61_arms`). Development data only: the page cohort and seeds 4601, 5201-5203;
the ruled seeds run only through `d61_measure`'s `--ruled`.
"""
from __future__ import annotations

from collections import Counter, defaultdict
from datetime import date
from itertools import combinations
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

MINUTE = 60_000_000
NONMATCH = ('none', 'not_comparable')
FOUND = ('exact', 'possible')
ALLOWED_QUALITY = ('wrong-code', 'misattributed-record', 'copy-forward', 'duplicate-record')   # rule 6's declared classes
TEMPLATES = ('sequence', 'tree', 'graph')                                                    # rule 7
STATED = 'stated findings'
BAR_USEFUL = 0.5
FLOOR_STATED = 2000


def _m():
    import d61_measure
    return d61_measure


def setting_name(case):
    return 'coded only' if 'exclude_kinds' in (case.get('conditions') or {}) else 'stated'


def template_of(case):
    """'sequence', 'tree' or 'graph' for a template request, else None."""
    key = case['name'].split(' | ')[0].split(',')[0].strip()      # the census names it 'sequence | ...', the templates 'sequence, ...'
    return key if key in TEMPLATES else None


def counted_of(spec):
    """The counted steps of a request, by the evaluator's own `anchor_steps` (hidden and anchor-identical steps left out)."""
    m = _m()
    query, hidden = spec['query'], m.hidden_of(spec)
    anchors = set(m.anchor_steps(query, spec.get('conditions'), hidden))
    return [s['id'] for s in query['steps'] if s['id'] not in hidden and s['id'] not in anchors]


def windowed_of(main):
    """The patients with an index window in the main answer (all of them when the request has no index block)."""
    windows = (main.get('index') or {}).get('windows')
    if windows is None:
        return {r['patient_id'] for r in main['results']}
    return {pid for pid, w in windows.items() if w is not None}


def examined_of(main):
    """The examined patients: a `none` or `not_comparable` main result and a window (the partial's own definition)."""
    wins = windowed_of(main)
    return [r['patient_id'] for r in main['results'] if r['status'] in NONMATCH and r['patient_id'] in wins]


MINIMUM_DRAVET = 30      # pooled non-matching Dravet patients per stated template before the extension stops (plan 6.1)


def dravet_nonmatches(item):
    """{template: the non-matching Dravet patients (examined: a `none` or `not_comparable` main result with a window) of the
    stated requests of that template} for one cohort: the count the arms extension reads."""
    m = _m()
    out = Counter()
    for case in item.cases:
        template = template_of(case)
        if template is None or setting_name(case) != 'stated':
            continue
        try:
            main = item.served.match(m.spec_of(case))
        except item.served.module.RequestError:
            continue
        out[template] += sum(1 for pid in examined_of(main) if item.archetype[pid] == 'dravet')
    return out


def served_over_births(snapshot, births):
    """A `TrajectoryStore` over a built snapshot (T or U) with the cohort's own births: the same `match` as the served one."""
    import store_trajectory
    from patterns import execution_store as es
    store = es.open_store(snapshot)
    ts = store_trajectory.TrajectoryStore()
    ts._store = store
    ts.births = dict(births)
    ts.events = {}
    ts.patients = len(ts.births)
    ts._ready.set()
    return ts


class Item:
    """One cohort of a run: its name, K2 served store, requests, and the cohort file and data."""

    def __init__(self, name, served, cases, path):
        self.name, self.served, self.cases, self.path = name, served, cases, Path(path)
        self.cohort = json.loads(self.path.read_text(encoding='utf-8'))
        self.archetype = {p['patient_id']: p['truth']['condition_group'] for p in self.cohort['patients']}


def load_items(names, node, which, tmp, requests=None):
    """`(items, cohorts)`: `Item`s for the named cohorts ('page' or seeds) and the `d61_measure.Cohorts` to close."""
    m = _m()
    cohorts = m.Cohorts(names, node, which, tmp, requests)
    items = []
    for name, served, cases in cohorts.items:
        path = cohorts.e3d.SERVED if name == 'page' else Path(tmp) / f'cohort-{name}.json'
        items.append(Item(name, served, cases, path))
    return items, cohorts


def _ask(served, spec, cache):
    """`ask(keep)` -> {pid: sub-result} through the served path for the counted steps `keep` (cached)."""
    m = _m()

    def ask(keep):
        key = frozenset(keep)
        if key not in cache:
            cache[key] = {r['patient_id']: r for r in served.match(m.sub_spec(spec, key))['results']}
        return cache[key]
    return ask


def claim_kind(r):
    """The decided claim of a K2 sub-result: 'exact', 'complete_none', or None (it claims nothing)."""
    if r['status'] == 'exact':
        return 'exact'
    if r['status'] == 'none' and r.get('complete', True):
        return 'complete_none'
    return None


# --- rule 5: soundness against T --------------------------------------------------------------------------------------

def arm_case(spec, k2, t, stats, fails, label, name='', outside=None):
    """One request: each set the level-wise lattice asks (a single, or a set whose every smaller subset is found or undecided,
    over the patient's own raw statuses), K2's sub-result against T's for the same patient, the sets built by the evaluator's
    restriction. Counts decided claims by kind and setting; a disagreement is appended to `fails`."""
    import e0_measure as e0
    m = _m()
    main = k2.match(spec)
    pids = examined_of(main)
    steps = counted_of(spec)
    if len(steps) < 2 or not pids:
        return
    setting = setting_name({'conditions': spec.get('conditions')})
    ask_k, ask_t = _ask(k2, spec, {}), _ask(t, spec, {})
    wins = windowed_of(main)
    level1 = [r['patient_id'] for r in main['results'] if r['status'] in (*NONMATCH, 'relaxed', 'unresolved') and r['patient_id'] in wins]
    cats = {pid: {} for pid in level1}      # the singles run over every such patient (the partial's per-step counts), larger sets over the examined
    for size in range(1, len(steps)):
        for combo in combinations(steps, size):
            s = frozenset(combo)
            every = level1 if size == 1 else pids
            live = [pid for pid in every if size == 1 or all(cats[pid].get(s - {x}) in ('found', 'undecided') for x in s)]
            if not every:
                continue
            a, b = ask_k(s), ask_t(s)
            for pid in every:
                kr, tr = a[pid], b[pid]
                lattice = pid in live
                if lattice:
                    cats[pid][s] = m.category(kr)
                else:       # a set the lattice does not ask: checked and counted apart (the reading without the lattice)
                    if (kr['status'] == 'excluded') != (tr['status'] == 'excluded'):
                        stats['excluded in one arm only (set the lattice does not ask)'] += 1
                        continue
                    kind = claim_kind(kr)
                    if kind:
                        stats[f'{setting}: {kind} (set the lattice does not ask)'] += 1
                        if not e0.transition_ok(kr, tr) and outside is not None:     # reported, outside rule 5's bar
                            outside.append({'cohort': label, 'request': name, 'patient': pid, 'steps': sorted(s), 'K2': kr, 'T': tr})
                    continue
                if (kr['status'] == 'excluded') != (tr['status'] == 'excluded'):
                    stats['excluded in one arm only'] += 1
                    continue
                kind = claim_kind(kr)
                if kind is None:
                    stats[f'{setting}: no claim'] += 1
                    continue
                stats[f'{setting}: {kind}'] += 1
                if not e0.transition_ok(kr, tr):
                    fails.append({'cohort': label, 'request': name, 'patient': pid, 'steps': sorted(s), 'K2': kr, 'T': tr})


def arms_of(items, tmp, setting=None, floor=FLOOR_STATED, enforce_floor=False):
    """Rule 5 over `items`: builds each cohort's T arm (`e0.build_arm`), serves it over the cohort's births, and checks every
    decided K2 sub-result of every non-matching patient. `setting` ('stated' or 'coded only') restricts the requests."""
    import e0_measure as e0
    import store_parity
    m = _m()
    stats, fails, refused, outside = Counter(), [], Counter(), []
    for item in items:
        snapshot = e0.build_arm(item.cohort, Path(tmp) / f'T-{item.name}', 'T')
        t = m.Served(None, None, served_over_births(snapshot, store_parity.birth_micros(item.cohort)))
        try:
            for case in item.cases:
                if setting and setting_name(case) != setting:
                    continue
                spec = m.spec_of(case)
                try:
                    arm_case(spec, item.served, t, stats, fails, item.name, case['name'], outside)
                except item.served.module.RequestError as error:
                    refused[m.refusal(error)] += 1
        finally:
            t.close()
    stated = stats['stated: exact'] + stats['stated: complete_none']
    report = {'rule': 5, 'cohorts': [i.name for i in items], 'claims': dict(sorted(stats.items())),
              'stated_decided': stated, 'stated_exact': stats['stated: exact'], 'stated_complete_none': stats['stated: complete_none'],
              'coded_decided': stats['coded only: exact'] + stats['coded only: complete_none'],
              'stated_decided_every_subset': stated + stats['stated: exact (set the lattice does not ask)']
              + stats['stated: complete_none (set the lattice does not ask)'],
              'projection': {'seeds': len([i for i in items if i.name != 'page']),
                             'stated_decided_per_seed': round(stated / max(1, len([i for i in items if i.name != 'page'])), 1),
                             'on_30_ruled_seeds': round(30 * stated / max(1, len([i for i in items if i.name != 'page']))),
                             'floor': floor},
              'excluded_in_one_arm_only': stats['excluded in one arm only'], 'refused': dict(refused),
              'not_borne_out': len(fails), 'examples': fails[:10],
              'unasked_sets_disagreements': len(outside), 'unasked_sets_examples': outside[:10],
              'judged_on': 'the sub-results the lattice asks (a clarification of the rule text, coordinator, 2026-12-13); disagreements on other sets are reported, not counted', 'floor': {'stated_decided': stated, 'bar': floor},
              'floor_met': stated >= floor}
    report['vacuous'] = bool(enforce_floor and not report['floor_met'])
    report['failure_total'] = len(fails)
    return report


# --- rule 6 (and R4): truth links ---------------------------------------------------------------------------------------

def truth_index(cohort):
    """{pid: {record_id: record}}, {pid: {truth event id: event}}, {pid: {record id: quality kinds}}."""
    recs, truth, quality = {}, {}, {}
    for p in cohort['patients']:
        pid = p['patient_id']
        recs[pid] = {r['record_id']: r for r in p['records']}
        truth[pid] = {e['event_id']: e for e in p['truth']['events']}
        q = defaultdict(set)
        for case in p.get('quality', ()):
            for rid in case.get('record_ids', ()):
                q[rid].add(case['kind'])
        quality[pid] = q
    return recs, truth, quality


def event_record(eid):
    """(record id, mention index or None, derived-with-no-source) of a bound event id; a derived point names its source event
    after '@', or none."""
    if eid.startswith('derived-step:'):
        if '@' not in eid:
            return None, None, True
        eid = eid.split('@', 1)[1]
    rid = eid.split('/', 1)[1] if '/' in eid else eid
    mention = None
    if '#m' in rid:
        rid, mention = rid.split('#m')
    return rid, mention, False


def truth_of(pid, eid, recs, truth):
    """(truth event or None, record id, tag): the truth event the bound record (or mention) names. tag: 'derived' (a derived
    point with no source event), 'unknown' (no such record), 'no_truth', or 'named'."""
    rid, mention, derived = event_record(eid)
    if derived:
        return None, None, 'derived'
    rec = recs[pid].get(rid)
    if rec is None:
        return None, rid, 'unknown'
    if mention is not None:
        try:
            tid = (rec.get('mentions') or [])[int(mention)].get('truth_event_id')
        except (IndexError, ValueError):
            tid = None
    else:
        tid = rec.get('truth_event_id')
    event = truth[pid].get(tid) if tid else None
    return event, rid, ('named' if event is not None else 'no_truth')


def bound_truth(pid, eid, recs, truth, ancestors, concept):
    """(verdict, record id): 'real' if the bound event's record (or mention) names a truth event of the step's concept or a
    descendant (a gene step: a genetic event of its gene), 'other_concept', 'no_truth', 'unknown', or 'derived'."""
    event, rid, tag = truth_of(pid, eid, recs, truth)
    if tag != 'named':
        return tag, rid
    if concept is not None and concept.startswith('gene:'):
        return ('real' if event.get('kind') == 'genetic' and event.get('gene') == concept[5:] else 'other_concept'), rid
    if concept is None or event['concept'] == concept or concept in ancestors.get(event['concept'], ()):
        return 'real', rid
    return 'other_concept', rid


def window_starts(spec, answer):
    """{pid: the window's start in minutes from birth}: the narrowed window when the answer has an index block, else the
    request's own window."""
    narrowed = (answer.get('index') or {}).get('windows')
    if narrowed is not None:
        return {pid: w[0] for pid, w in narrowed.items() if w is not None}
    return {pid: w['start'] for pid, w in spec['windows'].items() if w is not None}


def scope_bound(query, step):
    """Whether a scope relation puts the step at or after the window's start (every page scope but `any`, or an `index:scope*`
    relation to the step)."""
    return query.get('scope') in ('from_start', 'within', 'after') or any(
        r['id'].startswith('index:scope') and r['to'] == step for r in query.get('relations', ()))


def binding_id(binding, step):
    b = (binding or {}).get(step)
    return b.get('id') if isinstance(b, dict) else b


def truth_links(items, allowed=ALLOWED_QUALITY):
    """Rule 6 over `items` (the flagged answers of every request): each found single's bound event's record names a truth
    event of the step's concept (or a descendant). A miss the record's own data-quality case (of an allowed kind) explains is
    counted apart; any other miss is a failure. R4: the same on `largest`'s bindings, and the found singles with a scope
    relation whose truth day ends before the narrowed window's start."""
    from patterns import synthetic_ingest as si
    import e0_measure as e0
    m = _m()
    out, r4, largest, examples = Counter(), Counter(), Counter(), []
    for item in items:
        recs, truth, quality = truth_index(item.cohort)
        patients = {p['patient_id']: p for p in item.cohort['patients']}
        ancestors = si.ancestor_closure(item.cohort['concepts'])
        births = item.served.store.births
        for case in item.cases:
            spec = m.spec_of(case)
            setting = setting_name(case)
            try:
                main = item.served.match(spec)
                part = item.served.match(spec, partial=True)
            except item.served.module.RequestError:
                continue
            concept = {s['id']: s['concept'] for s in case['query']['steps']}
            ask = item.served.asker(spec)
            windows = window_starts(spec, part)
            for r in part['results']:
                p = r.get('partial')
                if not p:
                    continue
                pid = r['patient_id']

                def link(step, eid, tally):
                    verdict, rid = bound_truth(pid, eid, recs, truth, ancestors, concept.get(step))
                    kinds = quality[pid].get(rid, set()) if rid else set()
                    if verdict not in ('real', 'derived') and kinds & set(allowed):
                        tally[f'{setting}: explained by a data-quality case'] += 1
                        return verdict
                    tally[f'{setting}: {verdict}'] += 1
                    if verdict not in ('real', 'derived'):
                        tally['failures'] += 1
                        if len(examples) < 20:
                            examples.append({'cohort': item.name, 'request': case['name'], 'patient': pid, 'step': step,
                                             'event': eid, 'verdict': verdict})
                    return verdict
                for step, verdict in p['steps'].items():
                    if verdict != 'found':
                        continue
                    sub = ask({step}).get(pid)
                    eid = binding_id((sub or {}).get('binding'), step)
                    if eid is None:
                        out['no binding id'] += 1
                        continue
                    v = link(step, eid, out)
                    event, _, _ = truth_of(pid, eid, recs, truth) if v != 'derived' else (None, None, None)
                    w = windows.get(pid)      # the narrowed window's start (a request with no index block: its own window's)
                    if event is not None and event.get('day') is not None and w is not None and scope_bound(case['query'], step):
                        hi = e0.day_bounds(patients[pid], event['day'])[1]
                        start = births[pid] + w * MINUTE
                        r4[f'{setting}: scope-bound found singles'] += 1
                        if hi < start:
                            r4[f'{setting}: truth event before the window'] += 1
                big = p.get('largest')
                if big:
                    for step in big['steps']:
                        eid = binding_id(big.get('binding'), step)
                        if eid is not None:
                            link(step, eid, largest)
    real = sum(v for k, v in out.items() if k.endswith(': real'))
    derived = sum(v for k, v in out.items() if k.endswith(': derived'))
    singles = sum(v for k, v in out.items() if ': ' in k)
    before = sum(v for k, v in r4.items() if k.endswith('before the window'))
    bound = sum(v for k, v in r4.items() if k.endswith('scope-bound found singles'))
    return {'rule': 6, 'cohorts': [i.name for i in items], 'singles': dict(sorted(out.items())), 'singles_checked': singles - derived,
            'real': real, 'derived_skipped': derived, 'failure_total': out['failures'], 'examples': examples,
            'R4': {'largest_bindings': dict(sorted(largest.items())), 'scope_bound_found_singles': bound,
                   'truth_event_before_the_window': before, 'by_setting': dict(sorted(r4.items()))}}


# --- rule 7: usefulness against truth ---------------------------------------------------------------------------------

def usefulness(items, bar=BAR_USEFUL):
    """Rule 7: per template (Sequence, Tree, Graph) and setting, pooled over `items`, the mean served k of non-matching Dravet
    patients minus that of the other non-matching patients (counted steps only: `excluded` and n <= 1 have no partial)."""
    m = _m()
    pooled = defaultdict(lambda: {'dravet': [], 'other': []})
    for item in items:
        for case in item.cases:
            template = template_of(case)
            if template is None:
                continue
            try:
                part = item.served.match(m.spec_of(case), partial=True)
            except item.served.module.RequestError:
                continue
            for r in part['results']:
                p = r.get('partial')
                if p:
                    pooled[(template, setting_name(case))]['dravet' if item.archetype[r['patient_id']] == 'dravet' else 'other'].append(p['k'])
    rows, fails = {}, 0
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    for (template, setting), v in sorted(pooled.items()):
        d, o = mean(v['dravet']), mean(v['other'])
        diff = None if d is None or o is None else d - o
        ok = diff is not None and diff >= bar
        fails += not ok
        rows[f'{template} | {setting}'] = {'dravet_n': len(v['dravet']), 'other_n': len(v['other']),
                                           'dravet_mean_k': d, 'other_mean_k': o, 'difference': diff, 'bar': bar, 'ok': ok}
    expected = len(TEMPLATES) * 2
    return {'rule': 7, 'cohorts': [i.name for i in items], 'rows': rows, 'failure_total': fails + max(0, expected - len(rows)),
            'rows_missing': max(0, expected - len(rows))}


# --- rule 8 and R2: against U --------------------------------------------------------------------------------------------

def build_u(cohort, root, coded):
    """C1's truth-complete arm U: K2 plus every truth event no record (with `coded`: no coded record) names, at its true day,
    up to the last contact, genetic events excepted (C1's `build_u`, rebuilt)."""
    import e0_measure as e0
    import store_served
    import store_trajectory
    from patterns import execution_store as es
    from patterns import synthetic_ingest as si

    def named_by(record):
        ids = {record.get('truth_event_id')}
        for mention in record.get('mentions', []) or []:
            ids.add(mention.get('truth_event_id'))
        return ids - {None}
    extra = {}
    for p in cohort['patients']:
        named = set()
        for r in p['records']:
            if coded and not r.get('coding'):
                continue
            named |= {r.get('truth_event_id')} - {None} if coded else named_by(r)
        birth = date.fromisoformat(p['birth_date'][:10])
        last = (date.fromisoformat(p['follow_up']['last_contact'][:10]) - birth).days
        extra[p['patient_id']] = [e for e in p['truth']['events']
                                  if e['event_id'] not in named and e['day'] <= last and e['kind'] != 'genetic']
    by = {p['patient_id']: p for p in cohort['patients']}
    original = es.StoreBuilder.add

    def add(self, patient):
        pid = patient['patient_id']
        events, series = list(patient['events']), list(patient.get('series', []))
        for t in extra.get(pid, []):
            lo, hi = e0.day_bounds(by[pid], t['day'])
            ev = {'event_id': f"U/{t['event_id']}", 'kind': 'truth_unrecorded', 'source': 'truth', 'concepts': [t['concept']],
                  'start': [lo, hi], 'evidence': {}}
            if t['kind'] == 'medication':
                ev['end'] = list(e0.day_bounds(by[pid], t['end_day'])) if t.get('end_day') is not None else [lo, None]
            if t['kind'] == 'measurement' and t.get('unit') is not None:
                text = si.value_spelling(t.get('value'))
                if text is not None:
                    decimal, micro = si.series_values.columns(text)
                    series.append({'event_id': ev['event_id'], 'item_class': t['concept'], 'value_lexical': text,
                                   'value_decimal': decimal, 'value_micro': micro, 'unit': t['unit']})
            events.append(ev)
        patient = {**patient, 'events': events}
        if series:
            patient['series'] = sorted(series, key=lambda r: r['event_id'])
        return original(self, patient)
    es.StoreBuilder.add = add
    try:
        return store_served.build(cohort, root, store_trajectory.STORE_LINK, time=store_trajectory.STORE_TIME)
    finally:
        es.StoreBuilder.add = original


def nothing_against_u(items, tmp):
    """Rule 8 (reported, not a bar) and R2, per setting. `nothing` is falsified when U finds one counted step alone `exact`
    (C1's reading); the default store's complete `none` is falsified when U answers the same request `exact`. R2: of the
    examined patients for whom U finds a counted step alone (`exact` or `possible`), the share K2 classes `part`."""
    import store_parity
    m = _m()
    tally, r2, r2_examples = defaultdict(Counter), defaultdict(Counter), []
    for item in items:
        births = store_parity.birth_micros(item.cohort)
        served_u = {}
        for coded in (False, True):
            snapshot = build_u(item.cohort, Path(tmp) / f'U-{item.name}-{"c" if coded else "s"}', coded)
            served_u[coded] = m.Served(None, None, served_over_births(snapshot, births))
        try:
            for case in item.cases:
                spec = m.spec_of(case)
                setting = setting_name(case)
                u = served_u[setting == 'coded only']
                try:
                    part = item.served.match(spec, partial=True)
                    steps = counted_of(spec)
                    asks = _ask(u, spec, {})
                    singles = {s: asks({s}) for s in steps}
                    full = {r['patient_id']: r for r in u.match(spec)['results']} if steps else {}
                except item.served.module.RequestError:
                    continue
                for r in part['results']:
                    pid = r['patient_id']
                    p = r.get('partial')
                    if r['status'] == 'none' and r.get('complete', True) and r.get('reason') != 'FILTERED' and pid in full:
                        tally[setting]['complete none results'] += 1
                        tally[setting]['complete none falsified by U'] += full[pid]['status'] == 'exact'
                    if not p:
                        continue
                    if p['class'] == 'nothing':
                        tally[setting]['nothing'] += 1
                        tally[setting]['nothing falsified by U'] += any(singles[s][pid]['status'] == 'exact' for s in steps)
                    if any(singles[s][pid]['status'] in FOUND for s in steps):
                        r2[setting]['U finds a counted step'] += 1
                        r2[setting][f"K2 class {p['class']}"] += 1
                        if p['class'] != 'part' and len(r2_examples) < 20:     # R2's misses, named: the case, the patient, U's verdicts
                            r2_examples.append({'cohort': item.name, 'request': case['name'], 'setting': setting, 'patient_id': pid,
                                                'k2_class': p['class'], 'k2_steps': p['steps'],
                                                'u_singles': {s: singles[s][pid]['status'] for s in steps}})
        finally:
            for served in served_u.values():
                served.close()
    out = {'rule': 8, 'reported_not_a_bar': True, 'cohorts': [i.name for i in items], 'failure_total': 0, 'by_setting': {}, 'R2': {},
           'R2_misses': r2_examples}
    for setting, t in sorted(tally.items()):
        out['by_setting'][setting] = {
            **dict(t), 'nothing_falsification_rate': (t['nothing falsified by U'] / t['nothing']) if t['nothing'] else None,
            'complete_none_falsification_rate': (t['complete none falsified by U'] / t['complete none results'])
            if t['complete none results'] else None}
    for setting, t in sorted(r2.items()):
        total = t['U finds a counted step']
        out['R2'][setting] = {**dict(t), 'share_part': (t['K2 class part'] / total) if total else None}
    return out
