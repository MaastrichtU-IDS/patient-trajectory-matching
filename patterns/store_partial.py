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
DEADLINE_S = 1.2       # counted from the start of the served call, the main match included (plan 4.3)
MAX_REQUESTS = 31      # 2^5 - 1: five user steps hosted when anchored; a hard cap
ANCHORS = ('START', 'END')
NONMATCH = ('none', 'not_comparable')
FOUND = ('exact', 'possible')
# the keys of a sub-result that say why a not_comparable answer is one, and which steps
REASON_KEYS = ('uncovered_steps', 'unrecorded_steps', 'excluded_steps')
CLASSES = ('part', 'nothing', 'nothing (not comparable)', 'undecided')


def anchor_identical(query, conditions, hidden):
    """The user steps identical to a hidden step, by `index_simplify`'s c2 eligibility without its relation test: the hidden
    step is `first` or `last` with no condition, and the user step has its concept and occurrence, no condition and no
    relaxation naming it. Such a step is the period's own event: fixed in every sub-request, counted in neither k nor n."""
    steps = {s['id']: s for s in query['steps']}
    cond = (conditions or {}).get('steps') or {}
    named = {x.get('step') for x in query.get('relaxations', [])} | {x.get('step') for x in (conditions or {}).get('relaxations', [])}
    named.discard(None)
    hs = [steps[h] for h in dict.fromkeys(hidden) if h in steps and steps[h].get('occurrence') in ('first', 'last') and h not in cond]
    out = []
    for s in query['steps']:
        sid = s['id']
        if sid in hidden or sid in cond or sid in named:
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
    changed."""
    kept = set(keep) | set(fixed)
    ok = lambda end: end in kept or end in ANCHORS  # noqa: E731
    sub = {**query, 'steps': [s for s in query['steps'] if s['id'] in kept],
           'relations': [r for r in query.get('relations', []) if ok(r['from']) and ok(r['to'])],
           'relaxations': [], 'budget': '0'}
    if not conditions:
        return sub, None
    steps = {k: v for k, v in (conditions.get('steps') or {}).items() if k in kept}
    coded = 'exclude_kinds' in conditions
    profile = conditions['profile']
    if profile in (sc.GENE_PROFILE, sc.GENE_CODED_PROFILE) and not any('gene' in v for v in steps.values()):
        profile = sc.CODED_PROFILE if coded else ('execution-store-conditions-1.2' if any('relative' in v for v in steps.values())
                                                  else 'execution-store-conditions-1.1')
    if not coded and not steps:
        return sub, None
    out = {k: v for k, v in conditions.items() if k not in ('steps', 'relaxations', 'profile')}
    out['profile'], out['steps'] = profile, steps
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
        return 'uncovered'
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
    steps = counted_steps(query, conditions, hidden)
    n = len(steps)
    out = {'rule': PARTIAL_RULE, 'n': n, 'steps': steps, 'anchor': anchor, 'patients': {}, 'requests': 0,
           'counts': {'part': 0, 'nothing': 0, 'nothing_not_comparable': 0, 'undecided': 0, 'stopped': 0}}
    if n < 1:
        return out
    results = {r['patient_id']: r for r in answer['results']}
    ok_window = (lambda pid: True) if windowed is None else (lambda pid: pid in windowed)
    examined = [pid for pid, r in results.items() if r['status'] in NONMATCH and ok_window(pid)] if n >= 2 else []
    level1 = [pid for pid, r in results.items() if ok_window(pid) and r['status'] in (*NONMATCH, 'relaxed', 'unresolved')]
    full_found = [pid for pid, r in results.items() if r['status'] in FOUND]
    deadline = started + deadline_s
    longest = 0.0
    state = {'stopped': None}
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
                carry[pid].add(s)
            elif cat == 'absent':
                absent[pid].add(s)
            else:
                uncovered[pid][s] = r
    # Levels 2 to n - 1, over the examined patients, each set only where every subset one smaller was found or undecided.
    for size in range(2, n):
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
    relations = [r for r in query.get('relations', []) if r['from'] in steps and r['to'] in steps]
    order = {x: i for i, x in enumerate(steps)}
    for pid in examined:
        sets = found[pid]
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
        if k >= n:
            complete = True
        else:
            complete = not stopped and all(any(a <= frozenset(c) for a in absent[pid]) for c in combinations(steps, k + 1))
        largest, held = None, {}
        if k:
            best = min((s for s in sets if len(s) == k),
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
