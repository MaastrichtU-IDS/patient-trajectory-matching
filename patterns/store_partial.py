"""Partial matches (D61): for a patient who does not match a trajectory expression, the largest part of it that they do.

A *part* is an induced sub-pattern (`induced_subpattern_v1`): a set S of the request's counted steps, with the fixed steps
(the hidden index steps, and any user step identical to one of them, the period's own event), every relation whose two ends
lie in S, the fixed steps or {START, END}, each kept step's own conditions whole, and no relaxation. S *matches* when the
served path answers `exact` or `possible` for that sub-request. The report is, per non-matching patient, k (the size of the
largest matching S), the class (`part` iff k >= 1), the steps found, absent, not comparable or undecided, the largest part
with its binding, and whether k is complete (no set of size k + 1 matches). It also gives, per counted step, the number of
patients for whom that step alone has a binding in the period (`step_counts`).

This module only asks questions and aggregates the answers. It never changes a status, a count or a field of the answer it
is given: the caller adds what it returns beside the answer. `run(query, conditions, pids)` is the caller's own path (the
server's: simplify, match, apply, over the full request's narrowed windows restricted to `pids`); it returns the answer's
`results` for those patients. Nothing here parses an `index:*` id: the caller names the hidden steps.

The lattice is level-wise and carries the sets that were found **or undecided** to the next level: the engine's
decidedness is not monotone (a single can be `unresolved` while a pair is `possible`), so an undecided subset must not
block its supersets. The set of all counted steps is never asked: for an examined patient it is the main request itself,
whose answer is known.
"""
from __future__ import annotations

from itertools import combinations
import time

from patterns import store_conditions as sc

PARTIAL_RULE = 'induced_subpattern_v1'
RULE_TEXT = ('A part is some of the request\'s steps with every constraint among them (and the period\'s own events), no '
             'relaxation; an order implied only through a missing step is not part of it. A patient\'s k is the size of '
             'the largest part that has a binding.')
# Counted from the start of the served call, the main match included (plan 4.3). D61b: 1.5, the ceiling for the hosted kill at 2.0 s
# (`server.HOSTED_MATCH_TIME_LIMIT`), not a value with room to spare. The guard below starts a sub-request when the clock plus the
# longest sub-request so far is under the deadline, but a sub-request can be several times longer than the longest before it (5.2x
# measured over the page's census) and the first one has no estimate; so the real bound is the deadline plus the largest overshoot
# times the cluster's slowness (about 8x the development Mac on ids3: 0.30 to 0.42 s). `PARTIAL_RESERVE_S` is the room that must
# remain between the kill and the deadline; a test holds `HOSTED_MATCH_TIME_LIMIT - DEADLINE_S >= PARTIAL_RESERVE_S`. The kill's
# clock starts once the request line is written to the worker and stops at the first byte of its answer; the gate and lock wait of
# the server are outside it (and outside this deadline).
DEADLINE_S = 1.5
PARTIAL_RESERVE_S = 0.5
MAX_REQUESTS = 31      # 2^5 - 1: five user steps hosted when anchored; a hard cap
ANCHORS = ('START', 'END')
NONMATCH = ('none', 'not_comparable')
FOUND = ('exact', 'possible')
# the keys of a sub-result that say why a not_comparable answer is one, and which steps
REASON_KEYS = ('uncovered_steps', 'unrecorded_steps', 'excluded_steps')
CLASSES = ('part', 'nothing', 'nothing (not comparable)', 'undecided')
# Planted defects (rule 3), set only by `tools/d61_measure.py defects` and its tests; None in every served run.
_DEFECT = None
DEFECTS = ('keep_relaxations', 'drop_scope', 'drop_hidden_step', 'drop_anchor_step', 'drop_induced_relation', 'undecided_as_found',
           'uncovered_as_absent', 'coded_dropped', 'stop_at_singles', 'k_from_singles', 'found_only_lattice', 'drop_full_found',
           'skip_relaxed_unresolved', 'uncovered_complete', 'largest_unordered', 'anchor_counted', 'drop_value_condition')
# W5's planted defects (tools/w5_measure.py only), kept out of `DEFECTS`, which D61's evaluator pins one catcher each:
# an end-read step fixed as the period's own event (review finding 2), and a part that drops the restriction with an end
# relation.
W5_DEFECTS = ('anchor_identical_ended', 'partial_drops_restriction')


def _ended_steps(query):
    """W5: the end-read steps (`trajectory_graph.ended_steps`), which bind only events with an end of their own."""
    from patterns import trajectory_graph as tg
    return tg.ended_steps(query)


def anchor_identical(query, conditions, hidden):
    """The user steps identical to a hidden step, by `index_simplify`'s c2 eligibility without its relation test: the hidden
    step is `first` or `last` with no condition, and the user step has its concept and occurrence, no condition and no
    relaxation naming it. Such a step is the period's own event: fixed in every sub-request, counted in neither k nor n.
    W5 (review finding 2): an end-read step is never anchor-identical: it binds only courses, so when the index is a
    dispensing or a mention it is not the period's own event."""
    steps = {s['id']: s for s in query['steps']}
    cond = (conditions or {}).get('steps') or {}
    named = {x.get('step') for x in query.get('relaxations', [])} | {x.get('step') for x in (conditions or {}).get('relaxations', [])}
    named.discard(None)
    hs = [steps[h] for h in dict.fromkeys(hidden) if h in steps and steps[h].get('occurrence') in ('first', 'last') and h not in cond]
    ended = _ended_steps(query) if _DEFECT != 'anchor_identical_ended' else set()
    out = []
    for s in query['steps']:
        sid = s['id']
        if sid in hidden or sid in cond or sid in named or sid in ended:
            continue
        if any(h['concept'] == s['concept'] and h.get('occurrence') == s.get('occurrence') for h in hs):
            out.append(sid)
    return out


def user_steps(query, hidden):
    return [s['id'] for s in query['steps'] if s['id'] not in hidden]


def counted_steps(query, conditions, hidden):
    """The steps a part is made of: the user steps but the anchor-identical ones, in the user's order."""
    fixed = set(anchor_identical(query, conditions, hidden))
    return [s for s in user_steps(query, hidden) if s not in fixed]


def restrict(query, conditions, keep, fixed):
    """The sub-request (query, conditions) for the counted steps `keep`: the steps `keep` and `fixed` (the hidden steps and
    the anchor-identical ones), a relation iff both its ends lie in keep, fixed or {START, END}, no relaxation, budget '0'
    and the request's own `search_budget`. The conditions are restricted to the kept steps with the profile rule: a gene or
    gene-coded request with no gene step left takes 1.3 under coded only, otherwise 1.2 if a relative condition remains,
    else 1.1; a stated sub-request with no condition left carries no conditions; `exclude_kinds` is kept. Nothing given is
    changed.

    W5: a kept step that the full request end-reads but the part no longer does (its end relation dropped) gets
    `duration: {"min": 0}`, which changes no time constraint but keeps it end-read, so it still binds only events with an
    end of their own."""
    kept = set(keep) | set(fixed)
    ok = lambda end: end in kept or end in ANCHORS  # noqa: E731
    relations = [r for r in query.get('relations', []) if ok(r['from']) and ok(r['to'])]
    if _DEFECT == 'drop_scope':
        relations = [r for r in relations if not r['id'].startswith('index:scope')]
    if _DEFECT == 'drop_induced_relation':
        among = [r for r in relations if r['from'] in keep and r['to'] in keep]
        if among:
            relations = [r for r in relations if r is not among[0]]
    sub = {**query, 'steps': [s for s in query['steps'] if s['id'] in kept], 'relations': relations,
           'relaxations': [], 'budget': '0'}
    ended = _ended_steps(query)
    if ended and _DEFECT != 'partial_drops_restriction':
        lost = ended - _ended_steps(sub)
        sub['steps'] = [{**s, 'duration': {'min': 0}} if s['id'] in lost else s for s in sub['steps']]
    if _DEFECT == 'keep_relaxations':
        # only the relaxations whose step or relation the sub-request still has, so that the store answers (a refusal would
        # catch the defect by its code, not by the recount the plan names)
        ids = {s['id'] for s in sub['steps']} | {r['id'] for r in relations}
        sub['relaxations'] = [x for x in query.get('relaxations', []) if x.get('step', x.get('relation')) in ids]
        sub['budget'] = query.get('budget', '0')
    if not conditions:
        return sub, None
    steps = {k: v for k, v in (conditions.get('steps') or {}).items() if k in kept}
    if _DEFECT == 'drop_value_condition':      # the value bounds of each kept step lost (its unit with them)
        stripped = {k: {a: b for a, b in v.items() if a not in ('unit', 'eq', 'gt', 'ge', 'lt', 'le')} for k, v in steps.items()}
        steps = {k: v for k, v in stripped.items() if v}
    coded = 'exclude_kinds' in conditions and _DEFECT != 'coded_dropped'
    profile = conditions['profile']
    if profile in (sc.GENE_PROFILE, sc.GENE_CODED_PROFILE) and not any('gene' in v for v in steps.values()):
        profile = sc.CODED_PROFILE if coded else ('execution-store-conditions-1.2' if any('relative' in v for v in steps.values())
                                                  else 'execution-store-conditions-1.1')
    if not coded and not steps:
        return sub, None
    out = {k: v for k, v in conditions.items() if k not in ('steps', 'relaxations', 'profile') and
           not (k == 'exclude_kinds' and _DEFECT == 'coded_dropped')}
    out['profile'], out['steps'] = profile, steps
    if _DEFECT == 'keep_relaxations' and conditions.get('relaxations'):
        out['relaxations'] = [x for x in conditions['relaxations'] if x.get('step') in kept]
    return sub, out


def category(result):
    """found | absent | undecided | uncovered, from a sub-result's own status: `exact` and `possible` are found, a complete
    `none` is absent, an incomplete `none` and an `unresolved` are undecided, a `not_comparable` is uncovered (it claims
    nothing). Any other status (a relaxation cannot occur at budget 0) is undecided, never absent."""
    status = result['status']
    if status in FOUND:
        return 'found'
    if status == 'none':
        return 'absent' if result.get('complete', True) else 'undecided'
    if status == 'not_comparable':
        return 'absent' if _DEFECT == 'uncovered_as_absent' else 'uncovered'
    if (status == 'unresolved' and _DEFECT == 'undecided_as_found') or (status == 'relaxed' and _DEFECT == 'keep_relaxations'):
        return 'found'
    return 'undecided'


def _why(result):
    out = {'reason': result.get('reason')}
    out.update({k: result[k] for k in REASON_KEYS if k in result})
    return out


def parts(run, query, conditions, answer, hidden, started, windowed=None, deadline_s=None, max_requests=None,
          clock=time.perf_counter):
    """The partial answer for `answer` (the main request's, `results` in patient order), as a dict:

    `rule`, `n`, `steps` (the counted steps), `anchor` (the anchor-identical ones), `patients` ({patient id: the partial of
    each examined patient}), `counts` (part, nothing, nothing_not_comparable, undecided, stopped), `requests` (sub-requests
    asked) and `stopped` (DEADLINE or MAX_REQUESTS, only when the lattice stopped); and the per-step counts `step_counts`,
    `step_counts_undecided`, `step_counts_complete`, with `anchor_counts` and `anchor_counts_undecided` for the anchor-identical
    steps (the fixed-only found count).

    An *examined* patient has a window and a `none` or `not_comparable` result, in a request with at least two counted
    steps (with one counted step a non-match always has k = 0, so no patient has a `partial`; the per-step count is still
    given, as the page's rule 15 checks it for every request with a counted step). Level 1 (each step alone) and the fixed-only check also run over the windowed patients whose result is `relaxed` or
    `unresolved`, which only enter the counts. `windowed` (a set of patient ids, default every result's) names the patients
    with an index window. The deadline is counted from `started` (the clock's reading at the start of the served call): a
    sub-request starts only when the elapsed time plus the longest sub-request so far is under `deadline_s` (default `DEADLINE_S`)."""
    deadline_s = DEADLINE_S if deadline_s is None else deadline_s       # read at the call, so a test can set the constants
    max_requests = MAX_REQUESTS if max_requests is None else max_requests
    hidden = list(dict.fromkeys(hidden))
    anchor = anchor_identical(query, conditions, hidden)
    fixed = [*hidden, *anchor]
    if _DEFECT == 'drop_hidden_step':
        fixed = list(anchor)
    if _DEFECT == 'drop_anchor_step':
        fixed = list(hidden)
    steps = counted_steps(query, conditions, hidden)
    if _DEFECT == 'anchor_counted':
        steps, anchor = user_steps(query, hidden), []
        fixed = list(hidden)
    n = len(steps)
    out = {'rule': PARTIAL_RULE, 'n': n, 'steps': steps, 'anchor': anchor, 'patients': {}, 'requests': 0,
           'counts': {'part': 0, 'nothing': 0, 'nothing_not_comparable': 0, 'undecided': 0, 'stopped': 0}}
    if n < 1:
        return out
    results = {r['patient_id']: r for r in answer['results']}
    ok_window = (lambda pid: True) if windowed is None else (lambda pid: pid in windowed)
    examined = [pid for pid, r in results.items() if r['status'] in NONMATCH and ok_window(pid)] if n >= 2 else []
    level1 = [pid for pid, r in results.items() if ok_window(pid) and r['status'] in (*NONMATCH, 'relaxed', 'unresolved')]
    if _DEFECT == 'skip_relaxed_unresolved':
        level1 = [pid for pid in level1 if results[pid]['status'] in NONMATCH]
    full_found = [pid for pid, r in results.items() if r['status'] in FOUND]
    if _DEFECT == 'drop_full_found':
        full_found = []
    deadline = started + deadline_s
    longest = 0.0
    state = {'stopped': None, 'level': None}
    skipped = set()       # patients a wanted sub-request was not started for

    def ask(keep, pids):
        """{pid: sub-result} for the counted steps `keep` (empty: the fixed steps alone) over `pids`, or None when the
        deadline or the cap stops the request."""
        nonlocal longest
        if not pids:
            return {}
        if out['requests'] >= max_requests:
            state['stopped'] = state['stopped'] or 'MAX_REQUESTS'
        elif clock() + longest >= deadline:
            state['stopped'] = state['stopped'] or 'DEADLINE'
        if state['stopped']:
            skipped.update(pids)
            if state['level'] is None:
                state['level'] = len(keep)
            return None
        sub_query, sub_conditions = restrict(query, conditions, keep, fixed)
        t0 = clock()
        got = run(sub_query, sub_conditions, list(pids))
        longest = max(longest, clock() - t0)
        out['requests'] += 1
        wanted = set(pids)
        by = {r['patient_id']: r for r in got if r['patient_id'] in wanted}
        missing = [pid for pid in pids if pid not in by]
        if missing:
            raise ValueError('PARTIAL_SUB_RESULT_MISSING')
        return by

    # The fixed steps alone (S = empty), once, over the level-1 patients: where it fails every set fails.
    period = None
    if fixed and level1 and (examined or anchor):
        got = ask((), level1)
        period = None if got is None else {pid: category(r) for pid, r in got.items()}
    # Level 1: each counted step alone, over the examined patients and the relaxed and unresolved ones.
    single = {}           # step -> {pid: result} (None: not asked)
    for x in steps:
        single[x] = ask([x], level1) if level1 else {}
    found = {pid: {} for pid in examined}      # frozenset -> result
    absent = {pid: set() for pid in examined}
    carry = {pid: set() for pid in examined}   # found or undecided sets
    uncovered = {pid: {} for pid in examined}  # frozenset -> result
    for pid in examined:
        if period is not None and period.get(pid) == 'absent':
            absent[pid].add(frozenset())
        for x in steps:
            got = single[x]
            if got is None:
                continue
            r, cat, s = got[pid], category(got[pid]), frozenset([x])
            if cat == 'found':
                found[pid][s] = r
                carry[pid].add(s)
            elif cat == 'undecided':
                if _DEFECT != 'found_only_lattice':
                    carry[pid].add(s)
            elif cat == 'absent':
                absent[pid].add(s)
            else:
                uncovered[pid][s] = r
    # Levels 2 to n - 1, over the examined patients, each set only where every subset one smaller was found or undecided.
    for size in range(2, 1 if _DEFECT == 'stop_at_singles' else n):
        tried = False
        for combo in combinations(steps, size):
            s = frozenset(combo)
            pids = [pid for pid in examined if all(s - {x} in carry[pid] for x in s)]
            if not pids:
                continue
            tried = True
            got = ask(combo, pids)
            if got is None:
                continue
            for pid in pids:
                r, cat = got[pid], category(got[pid])
                if cat == 'found':
                    found[pid][s] = r
                    carry[pid].add(s)
                elif cat == 'undecided':
                    if _DEFECT != 'found_only_lattice':
                        carry[pid].add(s)
                elif cat == 'absent':
                    absent[pid].add(s)
                else:
                    uncovered[pid][s] = r
        if not tried:
            break
    # The set of all counted steps is the main request itself, unrelaxed: tried where the lattice would try it (every subset
    # one smaller found or undecided), answered by the main answer, never asked again. A main `none` says that the unrelaxed
    # request has no binding whether or not it is complete (an incomplete one is incomplete about the relaxations, which a
    # sub-request has none of), so it rules the set out; a `not_comparable` rules nothing out.
    everything = frozenset(steps)
    for pid in examined:
        if all(everything - {x} in carry[pid] for x in steps):
            if results[pid]['status'] == 'none':
                absent[pid].add(everything)
            else:
                uncovered[pid][everything] = results[pid]
    stopped = state['stopped']
    if stopped:
        out['stopped'] = stopped
        out['stopped_level'] = state['level']   # the size of the first set not asked (0: the fixed-only check)
    relations = [r for r in query.get('relations', []) if r['from'] in steps and r['to'] in steps]
    order = {x: i for i, x in enumerate(steps)}
    for pid in examined:
        sets = found[pid]
        if _DEFECT == 'k_from_singles':      # k = the number of singles found, as if the steps matched jointly
            singles = [s for s in sets if len(s) == 1]
            if len(singles) > 1:
                sets = {**sets, frozenset().union(*singles): sets[singles[0]]}
        k = max((len(s) for s in sets), default=0)
        proven = set().union(*sets) if sets else set()
        step_map, not_comparable = {}, {}
        for x in steps:
            s = frozenset([x])
            if x in proven:
                step_map[x] = 'found'
            elif single[x] is None:
                step_map[x] = 'not_asked'
            elif s in absent[pid]:
                step_map[x] = 'absent'
            elif s in uncovered[pid]:
                step_map[x] = 'not_comparable'
                not_comparable[x] = _why(uncovered[pid][s])
            else:
                step_map[x] = 'undecided'
        if k:
            klass = 'part'
        elif all(v == 'absent' for v in step_map.values()):
            klass = 'nothing'
        elif all(v in ('absent', 'not_comparable') for v in step_map.values()):
            klass = 'nothing (not comparable)'
        else:
            klass = 'undecided'
        ruled_by = absent[pid] | (set(uncovered[pid]) if _DEFECT == 'uncovered_complete' else set())
        if k >= n or _DEFECT == 'stop_at_singles':
            complete = True
        else:
            complete = not stopped and all(any(a <= frozenset(c) for a in ruled_by) for c in combinations(steps, k + 1))
        largest, held = None, {}
        if k:
            pick = max if _DEFECT == 'largest_unordered' else min
            best = pick((s for s in sets if len(s) == k),
                        key=lambda s: (0 if sets[s]['status'] == 'exact' else 1,
                                       -sum(1 for r in relations if r['from'] in s and r['to'] in s),
                                       tuple(sorted(order[x] for x in s))))
            r = sets[best]
            largest = {'steps': [x for x in steps if x in best], 'certainty': r['status'], 'binding': r.get('binding', {})}
            if 'witness' in r:
                largest['witness'] = r['witness']
            for rel in relations:
                if rel['from'] in best and rel['to'] in best:
                    held[rel['id']] = 'holds'
            related = {frozenset((rel['from'], rel['to'])) for rel in relations}
            for a, b in combinations(largest['steps'], 2):
                if frozenset((a, b)) not in related:
                    held[f'{a}+{b}'] = 'unrelated'
        entry = {'rule': PARTIAL_RULE, 'n': n, 'k': k, 'complete': complete, 'class': klass, 'anchor': anchor,
                 'steps': step_map, 'not_comparable': not_comparable, 'largest': largest, 'relations': held,
                 'stopped': pid in skipped}
        if fixed:
            entry['period'] = {'found': 'found', 'absent': 'absent', 'uncovered': 'not_comparable'}.get(
                (period or {}).get(pid), 'undecided')
        out['patients'][pid] = entry
        out['counts'][{'part': 'part', 'nothing': 'nothing', 'nothing (not comparable)': 'nothing_not_comparable',
                       'undecided': 'undecided'}[klass]] += 1
        out['counts']['stopped'] += entry['stopped']
    # Per-step counts: the full match's found patients plus level 1's among the others (a found patient is found for every
    # step: downward closure); a single that was undecided or not asked is counted as neither.
    out['step_counts'] = {x: len(full_found) + sum(1 for pid in level1 if single[x] is not None and category(single[x][pid]) == 'found')
                          for x in steps}
    out['step_counts_undecided'] = {x: sum(1 for pid in level1 if single[x] is None or category(single[x][pid]) == 'undecided')
                                    for x in steps}
    out['step_counts_complete'] = not any(out['step_counts_undecided'].values())
    if anchor:
        have = period or {}
        count = len(full_found) + sum(1 for pid in level1 if have.get(pid) == 'found')
        out['anchor_counts'] = {x: count for x in anchor}
        out['anchor_counts_undecided'] = sum(1 for pid in level1 if have.get(pid, 'undecided') == 'undecided')
    return out
