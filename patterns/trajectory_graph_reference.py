"""Exhaustive reference for trajectory-graph matching. No engine code is reused.

Every binding of steps to candidate events is enumerated. Candidate selection, the
constraint semantics and the time model are written here again from
docs/trajectory-graph-profile.md, so a defect in the engine's arc consistency, interval
propagation, search or variable sharing does not reappear in the oracle it is compared
with. Each test runs Bellman-Ford over the whole patient's times: one node per named
variable, so events and steps that name one variable share it, and an edge from each
event's end to its start, of weight -1 for a proper event and 0 otherwise.

W5: an `after` relation reads each side's start or end (`from_point`, `to_point`); a step's
`duration` bounds its end minus its start; and a step whose end either reads binds only
events with an end of their own (`Ended`), natively, with no synthetic name.

W6: an `absent` relation (`Absent`) says that no event carrying its concept overlaps the open
period between its two ends; exactness is tested per record, possibility by branching every
record before or after the period (or an empty period), exhaustively.

W17: a step with `polarity: "absent"` binds only the events with `polarity: "absent"` that list its concept
(`Negative`), natively, with no synthetic name; every other step, and every absence, reads only the other events.
"""
from decimal import Decimal
from fractions import Fraction
from itertools import combinations, product
import math

INF = math.inf


def _events(patient):
    """Each event with its ranges and the variables its start and end name."""
    out = []
    for e in patient.get('events', []):
        start = (e['start'][0], e['start'][1])
        s_name = e.get('start_var', e['id'] + '.s')
        if 'end' in e:
            end = (e['end'][0], INF if e['end'][1] is None else e['end'][1])
            names = {'s': s_name, 'f': e.get('end_var', e['id'] + '.f')}
            out.append({'id': e['id'], 'concepts': set(e['concepts']), 's': start, 'f': end, 'point': False, 'var': names,
                        'proper': e.get('proper') is True, 'negative': e.get('polarity') == 'absent'})
        else:
            out.append({'id': e['id'], 'concepts': set(e['concepts']), 's': start, 'f': start, 'point': True,
                        'var': {'s': s_name, 'f': s_name}, 'proper': False, 'negative': e.get('polarity') == 'absent'})
    return out


def _facts(events, window):
    """What every choice of the patient's times satisfies, as (u, v, w): value(v) - value(u) <= w.
    Every range naming a variable bounds it; every event ends at or after it starts, and a proper
    event at least one grid step after: value(start) - value(end) <= -1."""
    out = []
    for anchor, value in (('START', window['start']), ('END', window['end'])):
        out += [('ZERO', anchor, value), (anchor, 'ZERO', -value)]
    for e in events:
        for part in 'sf':
            node = ('time', e['var'][part])
            lo, hi = e[part]
            out.append((node, 'ZERO', -lo))
            if hi != INF:
                out.append(('ZERO', node, hi))
        if not e['point']:
            out.append((('time', e['var']['f']), ('time', e['var']['s']), -1 if e['proper'] else 0))
    return out


def _satisfiable(edges):
    """Bellman-Ford from a virtual source; a negative cycle means no choice of times."""
    distance = {}
    for u, v, _ in edges:
        distance[u] = distance[v] = 0
    for _ in range(len(distance) + 1):
        changed = False
        for u, v, w in edges:
            if distance[u] + w < distance[v]:
                distance[v] = distance[u] + w
                changed = True
        if not changed:
            return True
    return False


class Ended(tuple):
    """W5: the concept of a step whose end a relation point or a duration reads: `Ended((concept,))` binds only the events
    carrying `concept` that have an end of their own (not points)."""


def carries(e, concept):
    """W4: whether an event can bind a step by `concept`: it lists the concept, or, for a step's list of alternatives, any of
    them. The union is taken here natively, with no synthetic name. W5: an `Ended` concept needs an event with an end."""
    if isinstance(concept, Ended):
        return not e['point'] and carries(e, concept[0])
    if isinstance(concept, Negative):  # W17: a negative step reads negative records only
        return e.get('negative', False) and concept[0] in e['concepts']
    if e.get('negative', False):  # W17: no positive step and no absence reads a negative record
        return False
    return concept in e['concepts'] if isinstance(concept, str) else any(c in e['concepts'] for c in concept)


def _same(concept):
    """A concept as a key: a list of alternatives by its set, so two steps listing one set share a target."""
    if isinstance(concept, Ended):
        return ('with end', _same(concept[0]))
    if isinstance(concept, Negative):
        return ('negative', concept[0])
    return concept if isinstance(concept, str) else ('any of', tuple(sorted(concept)))


def _candidates(step, concept, events):
    """A step's candidates. `first` is the least by (start range, end range, id); `last` the greatest by
    (latest start, earliest start, end range, id) (D30)."""
    found = [e for e in events if carries(e, concept)]
    occurrence = step.get('occurrence', 'any')
    if not found or occurrence == 'any':
        return sorted(found, key=lambda e: (e['s'], e['f'], e['id']))
    if occurrence == 'first':
        return [min(found, key=lambda e: (e['s'], e['f'], e['id']))]
    return [max(found, key=lambda e: (e['s'][1], e['s'][0], e['f'], e['id']))]


def _shortest(edges, source):
    """Bellman-Ford distances from `source` over (u, v, w) edges, value(v) - value(u) <= w; the patient's
    facts are satisfiable, so there is no negative cycle."""
    distance = {source: 0}
    nodes = {u for u, _, _ in edges} | {v for _, v, _ in edges}
    for _ in range(len(nodes) + 1):
        changed = False
        for u, v, w in edges:
            if u in distance and distance[u] + w < distance.get(v, INF):
                distance[v] = distance[u] + w
                changed = True
        if not changed:
            break
    return distance


def _range(facts, name):
    """The least and greatest value the facts allow a time variable."""
    node = ('time', name)
    up = _shortest(facts, 'ZERO').get(node, INF)
    down = _shortest([(v, u, w) for u, v, w in facts], 'ZERO').get(node, INF)
    return -down, up


def _shared(events):
    """The ids of events with a variable in a component (variables joined by an exposure's start and end)
    that another event also names a variable of."""
    parent = {}
    def root(v):
        parent.setdefault(v, v)
        while parent[v] != v:
            v = parent[v]
        return v
    for e in events:
        a, b = root(e['var']['s']), root(e['var']['f'])
        if a != b:
            parent[a] = b
    namers = {}
    for e in events:
        for r in {root(e['var']['s']), root(e['var']['f'])}:
            namers[r] = namers.get(r, 0) + 1
    return {e['id'] for e in events if any(namers[root(e['var'][p])] > 1 for p in 'sf')}


def _ordered_pools(query, concept, constraints, events, facts):
    """D30, written again from docs/trajectory-graph-profile.md. Each step's candidate pool, with every safe
    uncertain `first` or `last` step on a point of its own ranging over its envelope; the uncertain steps; the
    unsafe ones; their possible targets, for the second search; and the envelope points."""
    steps = query['steps']
    occurrence = {s['id']: s.get('occurrence', 'any') for s in steps}
    pools = {s['id']: _candidates(s, concept[s['id']], events) for s in steps}
    during_from = {t[0] for c in constraints if not isinstance(c, Absent) for t in c[:2] if isinstance(t, tuple) and t[1] == 'f'}  # W5: either side of any constraint
    if ABSENCE_END_READ:  # W6 (B1): an absence that reads a step's end reads it as a constraint does
        during_from |= {t[0] for c in constraints if isinstance(c, Absent) for t in c[:2] if isinstance(t, tuple) and t[1] == 'f'}
    absent_concepts = [x for c in constraints if isinstance(c, Absent) for x in c[2]]  # W6
    shared = _shared(events)
    # First, every ordered step's picked event, whether it is certain, its family and its possible targets.
    info = {}
    for s in steps:
        sid, which = s['id'], occurrence[s['id']]
        if which == 'any' or not pools[sid]:
            continue
        a = pools[sid][0]
        family = [e for e in events if carries(e, concept[sid])]
        def settled(y, a=a, which=which):
            u, v = ('time', a['var']['s']), ('time', y['var']['s'])
            # first: y cannot start at or before a; last: at or after a; or the two always start together
            if not _satisfiable(facts + [(u, v, 0)] if which == 'first' else facts + [(v, u, 0)]):
                return True
            return not _satisfiable(facts + [(u, v, -1)]) and not _satisfiable(facts + [(v, u, -1)])
        def can(x, y, which=which):  # x can start at or before y (at or after, for last), the two alone
            u, v = ('time', x['var']['s']), ('time', y['var']['s'])
            return _satisfiable(facts + ([(v, u, 0)] if which == 'first' else [(u, v, 0)]))
        certain = all(settled(y) for y in family if y is not a)
        ordered = sorted(family, key=lambda e: (e['s'], e['f'], e['id']))
        possible = [a] if certain else [x for x in ordered if all(can(x, y) for y in family if y is not x)]
        info[sid] = {'picked': a, 'family': family, 'certain': certain, 'possible': possible, 'which': which}
    uncertain, safe, unsafe, wide = [], {}, [], {}
    for s in steps:
        sid = s['id']
        if sid not in info or info[sid]['certain']:
            continue
        a, family, which = info[sid]['picked'], info[sid]['family'], info[sid]['which']
        uncertain.append(sid)
        # Another step couples if it can bind an event of this family: an `any` step whose concept one carries, or
        # an ordered step one of whose possible targets carries this step's concept (D30 review, M1).
        coupled = False
        for t in steps:
            tid = t['id']
            if tid == sid:
                continue
            if occurrence[tid] == 'any':
                coupled = coupled or any(carries(e, concept[tid]) for e in family)
            elif tid in info:
                coupled = coupled or any(carries(e, concept[sid]) for e in info[tid]['possible'])
        # W6: a family holding a record some absence reads couples the step to that absence.
        coupled = coupled or (_ABSENT_COUPLES and any(carries(e, x) for e in family for x in absent_concepts))
        reads_end = sid in during_from and not all(e['point'] for e in family)
        linked = any(e['id'] in shared for e in family)
        info[sid]['covered'] = not reads_end and not linked  # D31: the envelope search's argument covers it
        if not coupled and not reads_end and not linked:
            starts = [_range(facts, e['var']['s']) for e in family]
            pick = min if which == 'first' else max
            lo, hi = pick(x for x, _ in starts), pick(y for _, y in starts)
            name = ('occurrence', which, sid)
            safe[sid] = {'id': a['id'], 'concepts': set(), 's': (lo, hi), 'f': (lo, hi), 'point': True,
                         'var': {'s': name, 'f': name}, 'proper': False}
        else:
            unsafe.append(sid)
            wide[sid] = info[sid]['possible']
    for sid, e in safe.items():
        pools[sid] = [e]
    return pools, uncertain, unsafe, wide, list(safe.values()), info


def _constraints(query, relaxations):
    """(x, y, lo, hi): value(y) - value(x) in [lo, hi]; terms are 'START', 'END' or (step, part)."""
    concept = {s['id']: s['concept'] for s in query['steps']}
    relations = {r['id']: dict(r) for r in query.get('relations', [])}
    for x in relaxations:
        if x['kind'] == 'widen_concept':
            concept[x['step']] = x['concept']
        elif x['kind'] == 'extend_max':
            relations[x['relation']]['max'] = x['max']
        else:
            relations[x['relation']]['grace'] = x['grace']
    ended = {s['id'] for s in query['steps'] if 'duration' in s} | {r[side] for r in query.get('relations', [])
                                                                    for side in ('from', 'to') if r.get(side + '_point') == 'end'}
    for sid in ended:
        concept[sid] = Ended((concept[sid],))
    for s in query['steps']:  # W17: never end-read and never widened (the engine refuses both)
        if s.get('polarity') == 'absent':
            concept[s['id']] = Negative((concept[s['id']],))
    out = []
    scope = query.get('scope', 'any')
    for s in query['steps']:
        if scope in ('from_start', 'within'):
            out.append(('START', (s['id'], 's'), 0, INF))
        if scope == 'within':
            out.append(((s['id'], 's'), 'END', 0, INF))
        if scope == 'after':
            out.append(('END', (s['id'], 's'), 0, INF))
    for s in query['steps']:  # W5: end(s) - start(s) in [min, max]
        if 'duration' in s:
            out.append(((s['id'], 's'), (s['id'], 'f'), s['duration'].get('min', 0), s['duration'].get('max', INF)))
    for r in relations.values():
        a = r['from'] if r['from'] in ('START', 'END') else (r['from'], 'f' if r.get('from_point') == 'end' else 's')
        b = r['to'] if r['to'] in ('START', 'END') else (r['to'], 'f' if r.get('to_point') == 'end' else 's')
        if r['kind'] == 'after':
            out.append((a, b, -INF if r.get('min') is None else r['min'], INF if r.get('max') is None else r['max']))
        elif r['kind'] == 'absent':
            pt = lambda side: r.get(side + '_point', 'start') if r[side] not in ('START', 'END') else None
            if DROP_VACUOUS and any(o.get('kind') == 'after' and o.get('min') is not None and o['min'] >= 0
                                    and o['from'] == r['to'] and o['to'] == r['from']
                                    and (o.get('from_point', 'start') if o['from'] not in ('START', 'END') else None) == pt('to')
                                    and (o.get('to_point', 'start') if o['to'] not in ('START', 'END') else None) == pt('from')
                                    for o in relations.values()):
                continue  # W6 (S5 iv): forced empty by an `after` of the request, so vacuous
            step = next((s for s in query['steps'] if s['id'] == r['to']), None)
            if DROP_FIRST_OWN and r['from'] == 'START' and step is not None and step.get('occurrence') == 'first' \
                    and step.get('polarity') != 'absent' \
                    and r['to'] not in ended and pt('to') == 'start' and _as_set(r['concept']) == _as_set(step['concept']):
                # (W17: never for a negative step, whose family is negative records, not the records of X)
                continue  # W6: a plain `first` step's own concept before it holds nothing where it is the first
            out.append(Absent((a, b, tuple(sorted(_as_set(r['concept']))))))
        elif r['kind'] == 'during':
            out.append((a, b, 0, INF))
            out.append(((r['from'], 'f'), b, -INF, r.get('grace', 0)))
    return concept, out


class Negative(tuple):
    """W17: (concept,): a negative step's concept, carried only by negative records (`polarity: "absent"`)."""


class Absent(tuple):
    """W6: (from term, to term, concepts), then once `_with_events` binds the patient, the records' (start, end) nodes. No
    event carrying one of the concepts overlaps the open period between the two terms' values: an event [s, f] (a point
    has f = s) lies inside when from < to, s < to and f > from. The events are the patient's own, the endpoints' bound
    events included; never the order rule's envelope points."""


# W6 switches, True in every real run.
_ABSENT_COUPLES = True  # False only for the planted miss `no_couple`
ABSENCE_END_READ = True  # B1: False only for the planted miss `absence_end_not_read`
DROP_VACUOUS = True  # S5 (iv): an absence an `after` of the request forces empty is dropped
DROP_FIRST_OWN = True  # a plain `first` step's own concept from START to it is dropped
ABSENCE_SPLIT_GATE = True  # B4: the split is refused where the engine refuses it (a split family holds a record of X)


def _as_set(concept):
    return set(concept) if isinstance(concept, list) else {concept}


def _with_events(constraints, events):
    """The constraints with each absence bound to the records it reads: the patient's own events carrying one of its
    concepts, as (start node, end node)."""
    return [Absent(c[:3] + (tuple((('time', e['var']['s']), ('time', e['var']['f'])) for e in events
                                  if any(carries(e, x) for x in c[2])),)) if isinstance(c, Absent) else c
            for c in constraints]


def _node(term, binding):
    if term in ('START', 'END'):
        return term
    return ('time', binding[term[0]]['var'][term[1]])


def is_exact(binding, constraints, facts, memo=None):
    """No choice of the patient's times violates any constraint. On an integer grid, value(y)
    - value(x) > hi is value(x) - value(y) <= -(hi + 1), and < lo is value(y) - value(x) <= lo - 1."""
    memo = {} if memo is None else memo
    for c in constraints:
        if isinstance(c, Absent):
            # Certain when no choice of times puts any record inside: from < to, s < to and f > from is infeasible.
            f, t = _node(c[0], binding), _node(c[1], binding)
            for s_, e_ in c[3]:
                key = ('absent', f, t, s_, e_)
                if key not in memo:
                    memo[key] = not _satisfiable(facts + [(t, f, -1), (t, s_, -1), (e_, f, -1)])
                if not memo[key]:
                    return False
            continue
        x, y, lo, hi = c
        key = (_node(x, binding), _node(y, binding), lo, hi)
        if key not in memo:
            u, v = key[:2]
            memo[key] = not ((hi != INF and _satisfiable(facts + [(v, u, -(hi + 1))]))
                             or (lo != -INF and _satisfiable(facts + [(u, v, lo - 1)])))
        if not memo[key]:
            return False
    return True


def is_possible(binding, constraints, facts):
    """Some choice of the patient's times satisfies every constraint at once."""
    edges = list(facts)
    absent = []
    for c in constraints:
        if isinstance(c, Absent):
            absent.append(c)
            continue
        x, y, lo, hi = c
        u, v = _node(x, binding), _node(y, binding)
        if hi != INF:
            edges.append((u, v, hi))
        if lo != -INF:
            edges.append((v, u, -lo))
    if not absent:
        return _satisfiable(edges)
    # W6: each absence is the disjunction "to <= from", or, for every record, "s >= to or f <= from".
    # Branch on it exhaustively, pruning on the network so far.
    options = []
    for c in absent:
        f, t = _node(c[0], binding), _node(c[1], binding)
        options.append([[(f, t, 0)], ('nonempty', f, t, c[3])])
    def walk(k, edges):
        if not _satisfiable(edges):
            return False
        if k == len(options):
            return True
        empty, (_, f, t, xs) = options[k]
        if walk(k + 1, edges + empty):
            return True
        def each(j, edges):
            if not _satisfiable(edges):
                return False
            if j == len(xs):
                return walk(k + 1, edges)
            s_, e_ = xs[j]
            return each(j + 1, edges + [(s_, t, 0)]) or each(j + 1, edges + [(f, e_, 0)])
        return each(0, edges + [(t, f, -1)])
    return walk(0, edges)


def _best(names, pools, constraints, facts):
    best, memo = None, {}
    for chosen in product(*[pools[n] for n in names]):
        binding = dict(zip(names, chosen))
        if is_exact(binding, constraints, facts, memo):
            return 'exact'
        if best is None and is_possible(binding, constraints, facts):
            best = 'possible'
    return best


# D31: the envelope search (lever 1), switched as the engine's `_ENVELOPE` is, so that the tests can compare both; and
# (D31, second attempt) the order facts in its exact phase, switched as the engine's `_EXACT_FACTS` is.
ENVELOPE = True
EXACT_FACTS = True


def _envelope_models(query, concept, events, window, facts, pools, unsafe, info):
    """D31, written again from docs/trajectory-graph-profile.md. For a set whose unsafe uncertain steps the envelope
    search covers: the exact phase's pools (each unsafe step on a point of its own over its envelope), the possible
    phase's pools (each unsafe step on its split), the points both add, and a function giving the order facts that
    apply to a binding of the possible phase, as edges."""
    steps = [s['id'] for s in query['steps']]
    occurrence = {s['id']: s.get('occurrence', 'any') for s in query['steps']}
    start = lambda e: _range(facts, e['var']['s'])
    exact_pools, possible_pools, points = dict(pools), dict(pools), []
    def point(sid, lo, hi, tag):
        # Two steps with one concept and one occurrence have one target in every choice of times, so one point.
        name = ('envelope', tag, _same(concept[sid]), info[sid]['which'], lo, hi)
        e = {'id': info[sid]['picked']['id'], 'concepts': set(), 's': (lo, hi), 'f': (lo, hi), 'point': True,
             'var': {'s': name, 'f': name}, 'proper': False}
        points.append(e)
        return e
    for sid in unsafe:
        which, family, possible = info[sid]['which'], info[sid]['family'], info[sid]['possible']
        first = which == 'first'
        ranges = [start(e) for e in family]
        lo = min(r[0] for r in ranges) if first else max(r[0] for r in ranges)
        hi = min(r[1] for r in ranges) if first else max(r[1] for r in ranges)
        exact_pools[sid] = [point(sid, lo, hi, 'exact')]
        # The possible targets another step can bind in this phase, and how many steps can.
        blocked, others = set(), 0
        for tid in steps:
            if tid == sid:
                continue
            if occurrence[tid] == 'any':
                hits = {e['id'] for e in possible if carries(e, concept[tid])}
            elif tid not in info:
                hits = set()
            elif info[tid]['certain']:
                hits = {e['id'] for e in possible if e['id'] == info[tid]['picked']['id']}
            elif tid in unsafe:
                theirs = {e['id'] for e in info[tid]['possible']}
                hits = {e['id'] for e in possible if e['id'] in theirs}
            else:
                hits = set()
            if hits:
                others += 1
                blocked |= hits
        key = (lambda e: start(e)[0]) if first else (lambda e: -start(e)[1])
        lam = None
        for v in sorted({key(e) for e in possible}):
            upto = [e for e in possible if key(e) <= v]
            if any(e['id'] not in blocked for e in upto) or sum(e['id'] in blocked for e in upto) > others:
                lam = v
                break
        ordered = sorted(possible, key=lambda e: (e['s'], e['f'], e['id']))
        if lam is None:
            possible_pools[sid] = [e for e in ordered if e['id'] in blocked]
        else:
            real = [e for e in ordered if e['id'] in blocked and key(e) < lam]
            span = (lam, hi) if first else (lo, -lam)
            possible_pools[sid] = [point(sid, *span, 'possible')] + real
    def order_edges(binding):
        """(u, v, w): value(v) - value(u) <= w, for each order fact the binding meets."""
        out = []
        node = lambda sid: ('time', binding[sid]['var']['s'])
        for sid in unsafe:
            first = info[sid]['which'] == 'first'
            for tid in steps:
                if tid != sid and carries(binding[tid], concept[sid]):  # a point carries no concept
                    out.append((node(tid), node(sid), 0) if first else (node(sid), node(tid), 0))
        for sid in info:
            for uid in info:
                if sid == uid:
                    continue
                ws, wu = info[sid]['which'], info[uid]['which']
                mine = {e['id'] for e in info[sid]['family']}
                theirs = {e['id'] for e in info[uid]['family']}
                if ws == 'first' and ((wu == 'last' and mine & theirs) or (wu == 'first' and theirs <= mine)):
                    out.append((node(uid), node(sid), 0))  # start(s) - start(u) <= 0
                elif ws == 'last' and wu == 'last' and theirs <= mine:
                    out.append((node(sid), node(uid), 0))  # start(u) - start(s) <= 0
        return out
    return exact_pools, possible_pools, points, order_edges


def _envelope_classify(query, concept, constraints, events, window, facts, pools, extra, unsafe, info):
    """D31: the envelope search. Exact over the exact phase's pools; otherwise any binding of the possible phase's
    pools that the patient's facts, the points, the constraints and the order facts it meets allow."""
    exact_pools, possible_pools, points, order_edges = _envelope_models(query, concept, events, window, facts, pools,
                                                                        unsafe, info)
    names = [s['id'] for s in query['steps']]
    every = _facts(events + extra + points, window)
    memos = {}
    for chosen in product(*[exact_pools[n] for n in names]):
        binding = dict(zip(names, chosen))
        # D31, second attempt: the order facts the binding meets join the patient's facts, so that each constraint is
        # decided against all of them at once (a point carries no concept, so a fact conditioned on one never applies
        # to a point).
        edges = order_edges(binding) if EXACT_FACTS else []
        if is_exact(binding, constraints, every + edges, memos.setdefault(frozenset(edges), {})):
            return 'exact', None
    for chosen in product(*[possible_pools[n] for n in names]):
        binding = dict(zip(names, chosen))
        if is_possible(binding, constraints, every + order_edges(binding)):
            return 'possible', 'possible'
    return None, None


# D35: the target split, switched as the engine's `_SPLIT` is. Its gate's K, written again here (a test checks that the
# two agree).
SPLIT = True
SPLIT_LIMIT = 64


def _tie(which, t, y):
    """0 when t is the target over y at an equal start (t first in `first`'s order, or last in `last`'s), else 1."""
    if which == 'first':
        return 0 if (t['s'], t['f'], t['id']) < (y['s'], y['f'], y['id']) else 1
    return 0 if (y['s'][1], y['s'][0], y['f'], y['id']) < (t['s'][1], t['s'][0], t['f'], t['id']) else 1


def _split_model(query, patient, relaxations):
    """D35, written again from docs/trajectory-graph-profile.md, for a set the order rule leaves undecided: the split
    steps, the pools of the other steps, and every feasible scenario with its region; or None when the gate refuses.
    A scenario gives each split step one of its possible targets; its region says, for every other event y of the
    step's family, that y starts at least tie(T, y) after the target T (before it, for `last`), as explicit edges on the
    whole patient's times. A scenario is feasible when the patient's facts and its region have a choice of times."""
    concept, constraints = _constraints(query, relaxations)
    events = _events(patient)
    constraints = _with_events(constraints, events)  # W6: the records each absence reads
    facts = _facts(events, patient['window'])
    pools, uncertain, unsafe, _, extra, info = _ordered_pools(query, concept, constraints, events, facts)
    if not unsafe:  # the order rule decided the set: nothing to split
        return None
    split = set(unsafe)
    ids = {sid: {e['id'] for e in info[sid]['family']} for sid in uncertain}
    while True:
        more = {sid for sid in uncertain if sid not in split and any(ids[sid] & ids[t] for t in split)}
        if not more:
            break
        split |= more
    shared = _shared(events)
    if any(e['id'] in shared for sid in split for e in info[sid]['family']):
        return None
    absent_concepts = [x for c in constraints if isinstance(c, Absent) for x in c[2]]
    if ABSENCE_SPLIT_GATE and any(carries(e, x) for sid in split for e in info[sid]['family'] for x in absent_concepts):
        return None  # W6 (B4): followed from the engine's gate, switched as it is
    count = 1
    for sid in split:
        count *= len(info[sid]['possible'])
    if count > SPLIT_LIMIT:
        return None
    names = [s['id'] for s in query['steps']]
    order = [sid for sid in names if sid in split]
    every = _facts(events + extra, patient['window'])
    scenarios = []
    for chosen in product(*[info[sid]['possible'] for sid in order]):
        targets = dict(zip(order, chosen))
        region = []
        for sid, t in targets.items():
            which = info[sid]['which']
            for y in info[sid]['family']:
                if y['id'] == t['id']:
                    continue
                d = _tie(which, t, y)
                ty, yy = ('time', t['var']['s']), ('time', y['var']['s'])
                region.append((yy, ty, -d) if which == 'first' else (ty, yy, -d))
        if _satisfiable(every + region):
            scenarios.append((targets, region))
    return {'names': names, 'split': order, 'constraints': constraints, 'facts': every, 'scenarios': scenarios,
            'pools': {n: pools[n] for n in names if n not in split}}


def _split_classify(model):
    """The best certainty under the split: a binding of the other steps exact in every feasible scenario, else one
    possible in some scenario, else None."""
    rest = [n for n in model['names'] if n not in model['split']]
    constraints, facts, scenarios = model['constraints'], model['facts'], model['scenarios']
    best = None
    for chosen in product(*[model['pools'][n] for n in rest]):
        base = dict(zip(rest, chosen))
        if scenarios and all(is_exact({**base, **targets}, constraints, facts + region) for targets, region in scenarios):
            return 'exact'
        if best is None and any(is_possible({**base, **targets}, constraints, facts + region)
                                for targets, region in scenarios):
            best = 'possible'
    return best


def classify_ordered(query, patient, relaxations=()):
    """The best certainty any binding reaches under a relaxation set ('exact', 'possible' or None), and
    whether the order rule leaves the set undecided (D30): None, the certainty found, or 'none'. Where the envelope
    search covers every unsafe step (D31), it decides instead of the two searches. A set left undecided is decided by
    the target split where its gate admits it (D35)."""
    best, open_ = _classify_ordered(query, patient, relaxations)
    if open_ is None or not SPLIT:
        return best, open_
    model = _split_model(query, patient, relaxations)
    if model is None:
        return best, open_
    return _split_classify(model), None


def _classify_ordered(query, patient, relaxations=()):
    concept, constraints = _constraints(query, relaxations)
    events = _events(patient)
    constraints = _with_events(constraints, events)  # W6: the records each absence reads
    facts = _facts(events, patient['window'])
    pools, _, unsafe, wide, extra, info = _ordered_pools(query, concept, constraints, events, facts)
    if unsafe and ENVELOPE and all(info[s]['covered'] for s in unsafe):
        return _envelope_classify(query, concept, constraints, events, patient['window'], facts, pools, extra, unsafe,
                                  info)
    facts = _facts(events + extra, patient['window'])
    names = [s['id'] for s in query['steps']]
    best = _best(names, pools, constraints, facts)
    if not unsafe:
        return best, None
    if best:
        return best, best
    if _best(names, {**pools, **wide}, constraints, facts):
        return None, 'none'
    return None, None


def classify(query, patient, relaxations=()):
    """The best certainty any binding reaches under a relaxation set: 'exact', 'possible' or None."""
    return classify_ordered(query, patient, relaxations)[0]


def binding_reaches(query, patient, relaxations, binding_ids, certainty):
    """Whether a reported binding really has the reported certainty; a safe uncertain `first` or `last` step
    is checked on its envelope (D30). Where the target split decides the set (D35), an exact binding's other steps must
    be exact in every feasible scenario (a split step names its picked event), and a possible binding must hold in the
    scenario its split steps name."""
    if SPLIT:
        model = _split_model(query, patient, relaxations)
        if model is not None and _classify_ordered(query, patient, relaxations)[1] is not None:
            return _split_reaches(model, binding_ids, certainty)
    concept, constraints = _constraints(query, relaxations)
    events = _events(patient)
    constraints = _with_events(constraints, events)  # W6: the records each absence reads
    facts = _facts(events, patient['window'])
    pools, _, unsafe, _, extra, info = _ordered_pools(query, concept, constraints, events, facts)
    order_edges, every = (lambda binding: []), _facts(events + extra, patient['window'])
    if unsafe and ENVELOPE and all(info[s]['covered'] for s in unsafe):
        # D31: an exact binding on the exact phase's points; a binding beside `unresolved` on the possible phase's
        # split, where a point and a target may share an identifier.
        exact_pools, possible_pools, points, order_edges = _envelope_models(query, concept, events, patient['window'],
                                                                            facts, pools, unsafe, info)
        pools = exact_pools if certainty == 'exact' else possible_pools
        every = _facts(events + extra + points, patient['window'])
    names = [s['id'] for s in query['steps']]
    options = [[e for e in pools[n] if e['id'] == binding_ids[n]] for n in names]
    for chosen in product(*options):
        binding = dict(zip(names, chosen))
        if certainty == 'exact' and is_exact(binding, constraints, every + (order_edges(binding) if EXACT_FACTS else [])):
            return True
        if certainty != 'exact' and is_possible(binding, constraints, every + order_edges(binding)):
            return True
    return False


def _split_reaches(model, binding_ids, certainty):
    rest = [n for n in model['names'] if n not in model['split']]
    constraints, facts, scenarios = model['constraints'], model['facts'], model['scenarios']
    options = [[e for e in model['pools'][n] if e['id'] == binding_ids[n]] for n in rest]
    for chosen in product(*options):
        base = dict(zip(rest, chosen))
        if certainty == 'exact':
            if scenarios and all(is_exact({**base, **targets}, constraints, facts + region) for targets, region in scenarios):
                return True
            continue
        for targets, region in scenarios:
            if all(targets[s]['id'] == binding_ids[s] for s in model['split']) and \
                    is_possible({**base, **targets}, constraints, facts + region):
                return True
    return False


def relaxation_sets(query):
    options = query.get('relaxations', [])
    budget = Fraction(query.get('budget', 0))
    out = []
    for k in range(1, len(options) + 1):
        for chosen in combinations(options, k):
            targets = {(x['kind'], x.get('step', x.get('relation'))) for x in chosen}
            cost = sum(Fraction(x['cost']) for x in chosen)
            if len(targets) == k and cost <= budget:
                out.append((cost, k, [x['id'] for x in chosen], chosen))
    out.sort(key=lambda t: (t[0], t[1], t[2]))
    return [(cost, chosen) for cost, _, _, chosen in out]


def match(query, patient):
    """Status, certainty and relaxation set, with no search budget. A `first` or `last` step whose target is
    uncertain can leave a set undecided (D30). An undecided unrelaxed query is `unresolved` (reason
    OCCURRENCE_ORDER_UNCERTAIN), with the certainty its binding reached (`unverified`) or else the first relaxed
    match (`relaxed`) beside it; an undecided relaxation set is passed over, and `passed` says so."""
    pid = patient['patient_id']
    if patient.get('window') is None:
        return {'patient_id': pid, 'status': 'excluded'}
    first, open_ = classify_ordered(query, patient)
    if open_ in ('exact', 'possible'):
        return {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN', 'unverified': open_}
    if first:
        return {'patient_id': pid, 'status': first}
    passed = False
    for cost, chosen in relaxation_sets(query):
        found, undecided = classify_ordered(query, patient, chosen)
        if undecided:
            passed = True
            continue
        if found:
            relaxed = {'certainty': found, 'relaxations': [x['id'] for x in chosen],
                       'cost': format((Decimal(cost.numerator) / Decimal(cost.denominator)).normalize(), 'f') if cost else '0'}
            if open_:
                return {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN', 'relaxed': relaxed}
            return {'patient_id': pid, 'status': 'relaxed', **relaxed, 'passed': passed}
    if open_:
        return {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN'}
    return {'patient_id': pid, 'status': 'none', 'passed': passed}
