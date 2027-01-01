"""Trajectory-graph matching: sequence, tree and graph trajectories over uncertain event times.

A trajectory is a set of steps, each bound to one of a patient's events, and relations
between them. An event has a start time known only to lie in a range and, if it is not a
point, an end time in another range. `after` constrains the gap between two points, each a
step's start (the default) or its end (W5: `from_point`, `to_point`); a step's `duration`
constrains its end minus its start; `during` puts a start inside another step's exposure,
up to a grace period after it ends. A step whose end is read by a point or a duration binds
only events with an end of their own (`ended_steps`, the synthetic `with-end:` name). An
`absent` relation (W6) says that no record of a concept overlaps the open period between its
two ends; it is tested per record for exactness and jointly for possibility, never compiled
into the kernel's constraints (`compile_absences`).
Times are variables named by the events. An event's start and end variables default to
its own, and two events that name the same variable, or one event bound to two steps,
share one time. A patient's times form one simple temporal network: each variable lies in
every range that names it, and each event ends at or after it starts (a `proper` event
strictly after, by at least one grid step). A binding is
*possible* when some choice of those times satisfies every constraint jointly, and *exact*
when every choice does. Times are integers on one declared grid (days, microseconds); the
profile does not fix the unit.

The decision procedure (docs/trajectory-graph-profile.md):

- Exact. Certainty of a constraint depends only on its two variables, through the
  patient's own network, so exactness is a binary constraint problem over each step's
  candidate events. Arc consistency decides it with no search when the relations form a
  forest (Freuder 1982).
- Possible. When the relations form a forest and every step is a point event, dynamic
  programming over unions of time intervals decides it, leaves to root, and a top-down
  pass picks the binding and a witness time for each step. The programme treats steps as
  independent, so a binding whose steps share a variable is checked against the joint
  network, and searched for instead if that check fails.
- Otherwise: backtracking over arc-consistent domains with an explicit step budget. An
  exhausted budget is reported as unresolved, never as a non-match. A joint search that
  reaches `HULL_AFTER` steps checks once a network over its steps' hulls (D48,
  `_hull_refutes`); no solution there means no binding, and the search ends complete.
- Relaxation: a cost-ordered search over declared relaxation sets, stopping at the first
  that matches.
- `first` and `last` (D30): the earliest event by start range, and the latest by latest
  start. When the patient's facts leave it uncertain which event is first or last, the step
  is decided on a point over the range the true first (last) start can take, where that is
  exact, and the result is otherwise unresolved (`decide_ordered`). Since D31 a step another
  step can bind is decided by one envelope search that over-approximates the true semantics,
  so its exact and none results stand and a binding it finds leaves the result unresolved.
  Since D35 a set either rule leaves undecided is decided exactly by a split over the possible
  targets of its uncertain steps (`_target_split`), where a gate admits it.

`patterns/trajectory_graph_reference.py` enumerates every binding instead, and the tests
compare the two on seeded random trajectories of every shape.
"""
from __future__ import annotations

from bisect import bisect_left
import contextlib
import contextvars
from dataclasses import dataclass
from decimal import Decimal
from fractions import Fraction
import hashlib
from itertools import combinations
from operator import attrgetter
import json
import math
from pathlib import Path
import sys

from .temporal_stn import ZERO, Edge, Network
# D34: validation and the patient's times live in their own module, which the store's build loads without
# this one; every name is imported back, so these are the same objects. Their globals live there too: patching
# `tg.MAX_LINKED_VARIABLES` (or another moved constant) here changes nothing; patch `trajectory_times` instead.
from .trajectory_times import (ANCHORS, INF, MAX_LINKED_VARIABLES, Event, Times, TrajectoryError,  # noqa: F401
                               _EVENT, _FHI, _FLO, _int, _KEYS, _SHI, _SLO, events_of, patient_times,
                               require, validate_patient)

PROFILE_ID = 'trajectory-graph-1.0'
SCOPES = ('any', 'from_start', 'within', 'after')
OCCURRENCES = ('any', 'first', 'last')
RELAXATION_KINDS = {'widen_concept': 'step', 'extend_max': 'after', 'extend_grace': 'during'}
MAX_SEARCH_BUDGET = 10_000_000


def _cost(value):
    require((type(value) is int and value >= 0) or (type(value) is str and value.isascii() and value.replace('.', '', 1).isdigit()), 'INVALID_COST')
    return Fraction(value)


# W4: a step's concept may be a list of 2 to MAX_ALTERNATIVES distinct concepts, its alternatives. A patient matches the
# step when any alternative occurs: an event is a candidate when it carries any of them (through the closure its concept list
# holds), and `first` and `last` range over the union. The engine matches the list as one concept, `alternatives_name`, which
# `match_prepared` adds to every event carrying an alternative (`with_alternatives`); every helper reads event concepts
# directly, so it needs no other change. A query without a list is untouched. In a query with a list, a string concept with
# the name's prefix is refused (`RESERVED_CONCEPT_PREFIX`), so no step, widening or alternative can stand for a union by name.
MAX_ALTERNATIVES = 64
ALTERNATIVES_PREFIX = 'any-of:'


def alternatives_name(concepts):
    """The concept a list of alternatives is matched as: the prefix and the sha256 of the sorted list, so the order of the
    alternatives does not change it."""
    return ALTERNATIVES_PREFIX + hashlib.sha256(json.dumps(sorted(concepts)).encode()).hexdigest()


def concept_key(concept):
    """The concept the engine matches a step by: its concept, or the name of its alternatives."""
    return concept if type(concept) is str else alternatives_name(concept)


# W5: a step whose end a relation point or a duration reads binds only the events of its concept that have an end of their own
# (an exposure, stopped or ongoing), never a point record. The restriction is a synthetic name, `with-end:<key>`, added to such
# events: by `match_prepared` for a public query, by the store at load for its own `CompiledQuery`.
ENDED_PREFIX = 'with-end:'


def ended_steps(query):
    """W5: the end-read steps, whose end an `after` point (`from_point`/`to_point` `"end"`) or a `duration` reads. A `during`
    from a step does not make it end-read (its meaning is unchanged), and an explicit `"start"` reads no end. The one gate
    predicate: a request reads an end iff this is non-empty, and every W5 branch tests that and nothing else."""
    out = {s['id'] for s in query['steps'] if 'duration' in s}
    for r in query.get('relations', []):
        for side in ('from', 'to'):
            if r.get(side + '_point') == 'end':
                out.add(r[side])
    return out


def ended_key(key):
    """The synthetic name an end-read step matches by (idempotent, so the store's compiled names stay as they are)."""
    return key if key.startswith(ENDED_PREFIX) else ENDED_PREFIX + key


# W17: a step with `polarity: "absent"` binds only negative records, statements that its concept was documented absent. The
# engine matches a negative step, and each concept of a negative record (an event with `polarity: "absent"`), by a synthetic
# name, `documented-absent:<concept>`, so positive and negative families never meet: a positive step never binds a negative
# record, and a negative record is never a record of X for a W6 absence. The one gate predicate is `negative_steps` (on the
# request) or a negative record (on the patients); a request with neither is untouched. A negative step is accepted only
# where negatives are loaded (`negatives_loaded`): the public engine on caller-supplied patients (`api.match_events`) and
# the store's negatives module; every other store entry calls `validate_query` outside it and refuses the step
# `NEGATIVE_STEP_UNSUPPORTED`, so a route that holds no negatives can never answer `none` for want of them.
NEGATIVE_PREFIX = 'documented-absent:'
POLARITIES = ('present', 'absent')
_NEGATIVES_LOADED = contextvars.ContextVar('trajectory_graph_negatives_loaded', default=False)


@contextlib.contextmanager
def negatives_loaded():
    """W17: within this context (per thread and per task: a ContextVar, so a `ThreadingHTTPServer` thread entering it never
    opens it for another), `validate_query` accepts a negative step. Entered by `api.match_events` (the caller supplies the
    records, polarity included) and by `store_negatives` around its own engine calls."""
    token = _NEGATIVES_LOADED.set(True)
    try:
        yield
    finally:
        _NEGATIVES_LOADED.reset(token)


def negative_steps(query):
    """W17: the ids of the steps with `polarity: "absent"`. The one gate predicate on a request: every W17 branch tests this
    (or a negative record, on the patients) and nothing else."""
    return {s['id'] for s in query.get('steps', []) if isinstance(s, dict) and s.get('polarity') == 'absent'}


def negative_key(concept):
    """The synthetic name a negative step, and each concept of a negative record, is matched by."""
    return NEGATIVE_PREFIX + concept


def internal_query(query):
    """W17: the query the engine decides: each negative step's concept replaced by its `documented-absent:` name and its
    `polarity` removed (the type kept, so a CompiledQuery stays one); the query itself without a negative step."""
    negative = negative_steps(query)
    if not negative:
        return query
    out = {**query, 'steps': [({k: v for k, v in s.items() if k != 'polarity'} |
                               {'concept': s['concept'] if _W17_DEFECT == 'polarity_ignored' else negative_key(s['concept'])})
                              if s['id'] in negative else {k: v for k, v in s.items() if k != 'polarity'}
                              for s in query['steps']]}
    return type(query)(out) if isinstance(query, CompiledQuery) else out


def with_polarity(patient, strict=False):
    """W17: the patient with each negative record (`polarity: "absent"`) carrying its concepts' `documented-absent:` names
    in their place, without the `polarity` key; the patient itself when no event has a `polarity`. `polarity: "present"`
    is the default, stripped, as a step's is. A negative record is a point: an `end`, `end_var` or `proper` on one, or a
    polarity other than the two, is `INVALID_EVENT_POLARITY`. A positive
    event naming the prefix is `RESERVED_CONCEPT_PREFIX`, in a patient with a negative record or, `strict`, for a request
    with a negative step (it would bind the step)."""
    events = patient.get('events') if isinstance(patient, dict) else None
    if not isinstance(events, list) or not (strict or any(isinstance(e, dict) and 'polarity' in e for e in events)):
        return patient
    out = []
    for e in events:
        if isinstance(e, dict) and e.get('polarity', 0) == 'present':  # the default, as on a step
            e = {k: v for k, v in e.items() if k != 'polarity'}
        if not (isinstance(e, dict) and 'polarity' in e):
            if isinstance(e, dict) and isinstance(e.get('concepts'), list) and _W17_DEFECT != 'prefix_ungated':
                require(not any(type(c) is str and c.startswith(NEGATIVE_PREFIX) for c in e['concepts']),
                        'RESERVED_CONCEPT_PREFIX')
            out.append(e)
            continue
        require(e['polarity'] == 'absent' and not ({'end', 'end_var', 'proper'} & set(e)), 'INVALID_EVENT_POLARITY')
        cs = e.get('concepts')
        require(isinstance(cs, list) and cs and all(type(c) is str and c for c in cs), 'INVALID_EVENT_CONCEPTS')
        require(_W17_DEFECT == 'prefix_ungated' or not any(c.startswith(NEGATIVE_PREFIX) for c in cs), 'RESERVED_CONCEPT_PREFIX')
        out.append({**{k: v for k, v in e.items() if k != 'polarity'}, 'concepts': [negative_key(c) for c in cs]})
    return {**patient, 'events': out}


def _query_concepts(query):
    """Every concept a validated query names: its steps' (a list's members), its widenings' and its absences'."""
    named = [c for s in query['steps'] for c in ([s['concept']] if type(s['concept']) is str else s['concept'])]
    named += [x['concept'] for x in query.get('relaxations', []) if x['kind'] == 'widen_concept']
    named += [c for r in absences(query) for c in ([r['concept']] if type(r['concept']) is str else r['concept'])]
    return named


class CompiledQuery(dict):
    """W5 (review finding 3): a query the store compiled (`es.compile_alternatives`, through `compiled_copy` and
    `engine_query`). Its `with-end:` names are the store's own, on end-read steps and their widenings, and the store tags the
    events at load, so `PreparedQuery` adds none. In a public query (a plain dict) that reads an end, the prefix is refused
    everywhere (`RESERVED_CONCEPT_PREFIX`); in a CompiledQuery every end-read step and every widening on one must name it
    (the same code), so a query given the type without being compiled is refused, not left to bind nothing. JSON never produces it; a copy that drops the type (`{**q}`, a JSON round trip)
    is refused, never matched against points."""


def _valid_concept(concept):
    """A non-empty string, or a list of 2 to MAX_ALTERNATIVES distinct non-empty strings (a one-element list is refused, so a
    step without alternatives has one spelling)."""
    if type(concept) is str:
        return bool(concept)
    return (type(concept) is list and 2 <= len(concept) <= MAX_ALTERNATIVES and all(type(c) is str and c for c in concept)
            and len(set(concept)) == len(concept))


def decimal_text(value):
    """A cost as a plain decimal string: '0.75', '1'."""
    d = Decimal(value.numerator) / Decimal(value.denominator)
    return format(d.normalize(), 'f') if d else '0'


def validate_query(query):
    require(isinstance(query, dict) and query.get('profile') == PROFILE_ID, 'UNSUPPORTED_PROFILE')
    require(set(query) <= {'profile', 'scope', 'steps', 'relations', 'relaxations', 'budget', 'search_budget'}, 'UNKNOWN_QUERY_FIELD')
    require(query.get('scope', 'any') in SCOPES, 'UNSUPPORTED_SCOPE')
    steps = query.get('steps')
    require(isinstance(steps, list) and steps, 'NO_STEPS')
    ids = []
    for step in steps:
        require(isinstance(step, dict) and set(step) <= {'id', 'concept', 'occurrence', 'duration', 'polarity'}
                and {'id', 'concept'} <= set(step), 'INVALID_STEP')
        require(step.get('polarity', 'present') in POLARITIES, 'INVALID_STEP')  # W17
        if 'duration' in step:  # W5: whole grid units, min >= 0, min <= max, at least one bound
            d = step['duration']
            require(isinstance(d, dict) and d and set(d) <= {'min', 'max'}, 'INVALID_DURATION')
            require(all(type(v) is int and v >= 0 for v in d.values()), 'INVALID_DURATION')
            require(d.get('min', 0) <= d.get('max', d.get('min', 0)), 'INVALID_DURATION')
        require(type(step['id']) is str and step['id'] and step['id'] not in ANCHORS, 'INVALID_STEP_ID')
        require(_valid_concept(step['concept']), 'INVALID_CONCEPT')
        require(step.get('occurrence', 'any') in OCCURRENCES, 'UNSUPPORTED_OCCURRENCE')
        ids.append(step['id'])
    require(len(ids) == len(set(ids)), 'DUPLICATE_STEP')
    relations = query.get('relations', [])
    require(isinstance(relations, list), 'INVALID_RELATIONS')
    relation_ids = []
    for r in relations:
        require(isinstance(r, dict) and r.get('kind') in ('after', 'during', 'absent'), 'UNSUPPORTED_RELATION')
        allowed = ({'id', 'kind', 'from', 'to', 'min', 'max', 'from_point', 'to_point'} if r['kind'] == 'after' else
                   {'id', 'kind', 'from', 'to', 'concept', 'from_point', 'to_point'} if r['kind'] == 'absent' else
                   {'id', 'kind', 'from', 'to', 'grace'})
        require(set(r) <= allowed and {'id', 'from', 'to'} <= set(r), 'INVALID_RELATION_FIELDS')
        require(type(r['id']) is str and r['id'], 'INVALID_RELATION_ID')
        anchored = r['kind'] in ('after', 'absent')  # W6: an absence's period may start or end at an anchor, or both
        require(r['from'] in ids or (anchored and r['from'] in ANCHORS), 'UNKNOWN_RELATION_STEP')
        require(r['to'] in ids or (anchored and r['to'] in ANCHORS), 'UNKNOWN_RELATION_STEP')
        require(r['from'] != r['to'] and not (r['kind'] != 'absent' and r['from'] in ANCHORS and r['to'] in ANCHORS),
                'DEGENERATE_RELATION')
        if r['kind'] == 'absent':  # W6: the concept (or W4 list) whose records may not overlap the period
            require('concept' in r and _valid_concept(r['concept']), 'INVALID_CONCEPT')
        for side in ('from', 'to'):  # W5: a point is 'start' (the default) or 'end'; an anchor has no end
            if side + '_point' in r:
                require(r[side + '_point'] in ('start', 'end'), 'INVALID_RELATION_POINT')
                require(r[side] not in ANCHORS or r[side + '_point'] == 'start', 'POINT_ON_ANCHOR')
        if r['kind'] == 'after':
            lo, hi = r.get('min'), r.get('max')
            require(lo is None or type(lo) is int, 'INTEGER_BOUND_REQUIRED')
            require(hi is None or type(hi) is int, 'INTEGER_BOUND_REQUIRED')
            require(lo is None or hi is None or lo <= hi, 'INVALID_BOUNDS')
        elif r['kind'] == 'during':
            require(type(r.get('grace', 0)) is int and r.get('grace', 0) >= 0, 'INVALID_GRACE')
        relation_ids.append(r['id'])
    require(len(relation_ids) == len(set(relation_ids)), 'DUPLICATE_RELATION')
    absent = absences(query)
    require(len(absent) <= MAX_ABSENCES, 'TOO_MANY_ABSENCES')
    # W6: the concepts the absences name (no relaxation names an absence: `RELAXATION_KINDS` has none for it)
    absent_named = [c for r in absent for c in ([r['concept']] if type(r['concept']) is str else r['concept'])]
    by_relation = {r['id']: r for r in relations}
    relaxation_ids = []
    for x in query.get('relaxations', []):
        require(isinstance(x, dict) and x.get('kind') in RELAXATION_KINDS, 'UNSUPPORTED_RELAXATION')
        require(type(x.get('id')) is str and x['id'], 'INVALID_RELAXATION_ID')
        _cost(x.get('cost'))
        if x['kind'] == 'widen_concept':
            require(set(x) == {'id', 'kind', 'cost', 'step', 'concept'} and x['step'] in ids, 'INVALID_RELAXATION_FIELDS')
            require(type(x['concept']) is str and x['concept'], 'INVALID_CONCEPT')
        else:
            field = 'max' if x['kind'] == 'extend_max' else 'grace'
            require(set(x) == {'id', 'kind', 'cost', 'relation', field}, 'INVALID_RELAXATION_FIELDS')
            r = by_relation.get(x['relation'])
            require(r is not None and r['kind'] == RELAXATION_KINDS[x['kind']], 'UNKNOWN_RELAXATION_RELATION')
            original = r.get(field, 0 if field == 'grace' else None)
            require(type(x[field]) is int and original is not None and x[field] >= original, 'RELAXATION_MUST_WIDEN')
        relaxation_ids.append(x['id'])
    require(len(relaxation_ids) == len(set(relaxation_ids)), 'DUPLICATE_RELAXATION')
    if any(type(s['concept']) is list for s in steps) or any(type(r['concept']) is list for r in absent):
        # W4: no string concept may stand for a union by name (W6: an absence's concept, or a list on one, included)
        named = [c for s in steps for c in ([s['concept']] if type(s['concept']) is str else s['concept'])]
        named += [x['concept'] for x in query.get('relaxations', []) if x['kind'] == 'widen_concept']
        require(not any(c.startswith(ALTERNATIVES_PREFIX) for c in named + absent_named), 'RESERVED_CONCEPT_PREFIX')
    ends = ended_steps(query)
    if ends:  # W5: `with-end:` is the store's alone (a CompiledQuery), and there only on an end-read step or its widening
        mine = isinstance(query, CompiledQuery)
        named = [(s['id'], c) for s in steps for c in ([s['concept']] if type(s['concept']) is str else s['concept'])]
        named += [(x['step'], x['concept']) for x in query.get('relaxations', []) if x['kind'] == 'widen_concept']
        require(all(not c.startswith(ENDED_PREFIX) or (mine and sid in ends) for sid, c in named), 'RESERVED_CONCEPT_PREFIX')
        # W6: never in an absence's concept, compiled or not (the store names no `with-end:` for X)
        require(not any(c.startswith(ENDED_PREFIX) for c in absent_named), 'RESERVED_CONCEPT_PREFIX')
        # and a CompiledQuery names them on every end-read step and widening on one: one never compiled would bind nothing,
        # since `PreparedQuery` adds no name for the type (review-core-1, nit 6)
        require(not mine or all(c.startswith(ENDED_PREFIX) for sid, c in named if sid in ends) and
                all(type(s['concept']) is str for s in steps if s['id'] in ends), 'RESERVED_CONCEPT_PREFIX')
    negative = negative_steps(query)
    if negative:  # W17: a negative step is a point, never widened, never a list, and accepted only where negatives are loaded
        require(all(type(s['concept']) is str for s in steps if s['id'] in negative), 'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED')
        if _W17_DEFECT != 'negative_end_read_allowed':
            require(not (negative & ends), 'NEGATIVE_STEP_HAS_NO_END')
            require(not any(r['kind'] == 'during' and r['from'] in negative for r in relations), 'NEGATIVE_STEP_HAS_NO_END')
        if _W17_DEFECT != 'negative_widen_allowed':
            require(not any(x['kind'] == 'widen_concept' and x['step'] in negative for x in query.get('relaxations', [])),
                    'NEGATIVE_STEP_WIDEN_UNSUPPORTED')
        if _W17_DEFECT != 'prefix_ungated':
            require(not any(c.startswith(NEGATIVE_PREFIX) for c in _query_concepts(query)), 'RESERVED_CONCEPT_PREFIX')
        require(_NEGATIVES_LOADED.get(), 'NEGATIVE_STEP_UNSUPPORTED')
    _cost(query.get('budget', 0))
    budget = query.get('search_budget', 40_000)
    require(type(budget) is int and 1 <= budget <= MAX_SEARCH_BUDGET, 'INVALID_SEARCH_BUDGET')
    return query


def applied(query, relaxations):
    """The query with a relaxation set applied: wider concepts, wider bounds; then each end-read step's concept is its
    `with-end:` name (W5)."""
    concepts = {s['id']: concept_key(s['concept']) for s in query['steps']}
    relations = {r['id']: dict(r) for r in query.get('relations', [])}
    for x in relaxations:
        if x['kind'] == 'widen_concept':
            concepts[x['step']] = x['concept']
        elif x['kind'] == 'extend_max':
            relations[x['relation']]['max'] = x['max']
        else:
            relations[x['relation']]['grace'] = x['grace']
    for sid in ended_steps(query):  # W5: after the relaxations, so a widening on an end-read step is restricted too
        concepts[sid] = ended_key(concepts[sid])
    return concepts, [relations[r['id']] for r in query.get('relations', [])]


def candidates(step, concept, events):
    """A step's candidate events, in the order `decide` tries them (`Times.candidate_records` gives the
    same, as kernel records)."""
    matching = sorted((e for e in events if concept in e.concepts), key=lambda e: (e.s, e.f, e.id))
    occurrence = step.get('occurrence', 'any')
    if occurrence == 'first':
        return matching[:1]
    if occurrence == 'last':
        return [max(matching, key=lambda e: _LAST_KEY(e))] if matching else []
    return matching


def last_key(e):
    """The order `last` takes the greatest of (D30): latest start, then earliest start, then end range, then
    identifier. `first` takes the least of (start range, end range, identifier). Before D30 `last` took the
    greatest of `first`'s order, the largest *earliest* start, so an event known only to lie in [60, 365] lost
    to one exactly at 69, though it may well be the later. On exact times the two orders are the same."""
    return (e.s[1], e.s[0], e.f, e.id)


# The order `last` takes the greatest of; a switch, so that the tests can show what the D30 fix moves. This and
# the other switches here (`_ORDER_RULE`, `_LEVERS`) are module globals for tests and attribution runs in one
# process; worker processes (execution_store's pool) import the module afresh and never see them changed.
_LAST_KEY = last_key
_LAST_KEY_BEFORE_D30 = attrgetter('s', 'f', 'id')
# D30 review: levers that change no output, only cost (the sweep in `_Arc.revise`, the second search of an unsafe
# step without its exact phase, the direct certainty test in `_Occurrence`). A switch, so that tests can show that
# every output is byte-identical with them on and off.
_LEVERS = True


class _Occurrence:
    """A `first` or `last` step's target in one patient, and whether the patient's facts make it certain (D30).

    `record` is the kernel record the order picks. It is *certain* when every other event carrying the concept
    starts strictly after it (before it, for `last`) under every choice of times, or certainly at the same time
    (the order then breaks the tie). Otherwise the step's true target may be another event:
    - the true first start lies in the *envelope* [least earliest start, least latest start] of the concept's
      events (for `last`, [greatest earliest, greatest latest]), over the patient's ranges (`Times.dom`); when
      the events are independent, every time in it is the first start in some choice of times;
    - `possible` lists the events that can be first (last) in some choice of times, tested pair by pair, in
      candidate order: a superset of the true targets.
    `unlinked` says no event of the concept names a variable another event names, `points` that every one is a
    point, so its end is its start."""

    __slots__ = ('times', 'records', 'which', 'record', 'certain', 'unlinked', 'points', 'envelope',
                 '_possible', '_synthetic', '_points')

    def __init__(self, times, records, which):
        self.times, self.records, self.which = times, records, which
        self.record = records[0] if which == 'first' else max(records, key=lambda r: _LAST_KEY(r[_EVENT]))
        self.unlinked = all(r[_KEYS] is None for r in records)
        self.points = all(r[_EVENT].point for r in records)
        if which == 'first':
            self.envelope = (min(r[_SLO] for r in records), min(r[_SHI] for r in records))
        else:
            self.envelope = (max(r[_SLO] for r in records), max(r[_SHI] for r in records))
        gap, a = times.gap, self.record[_EVENT].sv
        def settled(y):
            # first: y certainly after a, or certainly at a's time; last: y certainly before a, or at its time
            g = gap(y, a) if which == 'first' else gap(a, y)
            return g <= -1 or (g == 0 and (gap(a, y) if which == 'first' else gap(y, a)) == 0)
        if self.unlinked and _LEVERS:
            # D30 review, lever 4. With no shared variable, gap(x, y) is y's latest minus x's earliest, so y is
            # settled when it starts after a ends its range (before it starts, for last), or when both are one
            # identical point. The same verdict as `settled`, without gap calls.
            r0 = self.record
            alo, ahi = r0[_SLO], r0[_SHI]
            if which == 'first':
                far = lambda r: r[_SLO] > ahi
            else:
                far = lambda r: r[_SHI] < alo
            self.certain = all(far(r) or (r[_SLO] == r[_SHI] == alo == ahi) for r in records if r is not r0)
        else:
            self.certain = all(settled(r[_EVENT].sv) for r in records if r is not self.record)
        self._possible = self._synthetic = self._points = None

    def possible(self):
        """The records that can be first (last) in some choice of times, in candidate order: each can start at
        or before (after) every other event of the concept, pair by pair."""
        if self._possible is None:
            records, gap = self.records, self.times.gap
            if self.unlinked:
                # gap(x, y) is y's latest minus x's earliest: x can precede every other event when its earliest
                # start is at most the least latest start of the others (greatest earliest, for last).
                if self.which == 'first':
                    his = sorted(r[_SHI] for r in records)
                    keep = lambda r: r[_SLO] <= (his[1] if len(his) > 1 and r[_SHI] == his[0] else his[0])
                else:
                    los = sorted((r[_SLO] for r in records), reverse=True)
                    keep = lambda r: r[_SHI] >= (los[1] if len(los) > 1 and r[_SLO] == los[0] else los[0])
                self._possible = [r for r in records if len(records) == 1 or keep(r)]
            else:
                if self.which == 'first':
                    can = lambda x, y: gap(x[_EVENT].sv, y[_EVENT].sv) >= 0
                else:
                    can = lambda x, y: gap(y[_EVENT].sv, x[_EVENT].sv) >= 0
                self._possible = [x for x in records if all(can(x, y) for y in records if y is not x)]
        return self._possible

    def synthetic(self):
        """A point record standing for the step's true target's start: the picked event, with its own variable
        ranging over the envelope, linked to nothing. Used only where that is exact (`_order_plan`)."""
        if self._synthetic is None:
            self._synthetic = self._point(*self.envelope, f'\x00{self.which}\x00{self.record[_EVENT].id}')
        return self._synthetic

    def _point(self, lo, hi, name):
        """A point record named after the picked event, with a variable of its own over [lo, hi], linked to nothing."""
        times, e = self.times, self.record[_EVENT]
        while name in times.dom:
            name += '\x00'
        times.dom[name], times.component[name] = (lo, hi), name
        times.synthetic.add(name)
        event = object.__new__(Event)
        d = event.__dict__
        d['id'], d['concepts'], d['s'], d['f'], d['point'], d['sv'], d['fv'], d['proper'] = (
            e.id, e.concepts, (lo, hi), (lo, hi), True, name, name, False)
        return (lo, hi, lo, hi, None, event)

    def split(self, blocked, others):
        """D31: the step's candidates for the possible phase of the envelope search (`decide_ordered`), when no event
        of the concept names a variable another event names and no relation reads the step's end (or every event is
        a point). `blocked` holds the possible targets (`possible`) some other step can bind, and `others` counts
        those steps. For `first`, with the possible targets ordered by earliest start: λ is the least earliest start
        at which the targets starting no later include one no other step can bind, or more than `others` that one
        can; the candidates are a point over [λ, least latest start] and, as themselves, the blocked targets whose
        earliest start is below λ (for `last`, mirrored: latest starts, from the greatest down, and a point over
        [greatest earliest start, λ]). No λ: the blocked targets alone. The point comes first, then the targets in
        candidate order.

        Why this is sound: the true target is a possible target. If its earliest start is at least λ, its start
        lies in [λ, least latest start] (no event's latest start is below that bound), so the point can take it;
        otherwise it is blocked (an unblocked target's earliest start is at least λ, by λ's choice), and it is a
        candidate itself. Why it refutes whatever the second search of D30 refutes: a binding on the point at
        time v can be moved to a target that starts no later than λ, ends its range no earlier than v, and that no
        other step binds (there are more such targets than steps that can bind one), timed at v; its variable is
        its own and its end is not read, so every constraint still holds."""
        possible = self.possible()
        key = (frozenset(id(r) for r in blocked), others)
        if self._points is None:
            self._points = {}
        if key not in self._points:
            ids = {id(r) for r in blocked}
            first = self.which == 'first'
            end = _SLO if first else _SHI
            order = sorted(possible, key=lambda r: r[end], reverse=not first)
            lam, seen, k = None, 0, 0
            while k < len(order):
                v = order[k][end]
                group = []
                while k < len(order) and order[k][end] == v:
                    group.append(order[k])
                    k += 1
                if any(id(r) not in ids for r in group):
                    lam = v
                    break
                seen += len(group)
                if seen > others:
                    lam = v
                    break
            if lam is None:
                kept = [r for r in possible if id(r) in ids]
                out = kept
            else:
                kept = [r for r in possible if id(r) in ids and (r[end] < lam if first else r[end] > lam)]
                lo, hi = (lam, self.envelope[1]) if first else (self.envelope[0], lam)
                name = f'\x00{self.which}\x00{self.record[_EVENT].id}\x00{lo}\x00{hi}'
                out = [self._point(lo, hi, name)] + kept
            self._points[key] = out
        return self._points[key]


@dataclass(frozen=True)
class Constraint:
    """value(y) - value(x) lies in [lo, hi]. A term is (step, 's' or 'f') or (anchor, None);
    under a binding it names a time variable."""
    x: tuple
    y: tuple
    lo: float
    hi: float
    source: str


def compile_constraints(query, relations):
    out = []
    scope = query.get('scope', 'any')
    for step in query['steps']:
        s = (step['id'], 's')
        if scope in ('from_start', 'within'):
            out.append(Constraint(('START', None), s, 0, INF, 'scope'))
        if scope == 'within':
            out.append(Constraint(s, ('END', None), 0, INF, 'scope'))
        if scope == 'after':
            out.append(Constraint(('END', None), s, 0, INF, 'scope'))
    for step in query['steps']:  # W5: a duration, end(step) - start(step) in [min, max]
        if 'duration' in step:
            d = step['duration']
            out.append(Constraint((step['id'], 's'), (step['id'], 'f'), d.get('min', 0), d.get('max', INF), 'duration:' + step['id']))
    for r in relations:
        term = lambda name, part: (name, None) if name in ANCHORS else (name, part)
        if r['kind'] == 'after':
            lo = -INF if r.get('min') is None else r['min']
            hi = INF if r.get('max') is None else r['max']
            part = lambda side: 'f' if r.get(side + '_point') == 'end' else 's'
            out.append(Constraint(term(r['from'], part('from')), term(r['to'], part('to')), lo, hi, r['id']))
        elif r['kind'] == 'during' or (r['kind'] == 'absent' and _DEFECT == 'absence_read_as_during'):  # W6: by name
            out.append(Constraint((r['from'], 's'), (r['to'], 's'), 0, INF, r['id']))
            out.append(Constraint((r['from'], 'f'), (r['to'], 's'), -INF, r.get('grace', 0), r['id']))
    return out


def absences(query):
    """W6: the absent relations. The one gate predicate: a request reads an absence iff this is non-empty, and every W6
    branch tests that (or the plan's compiled absences, empty exactly then) and nothing else."""
    return [r for r in query.get('relations', []) if r.get('kind') == 'absent']


# W6: an absence (`kind: absent`) says that no record of its concept X lies inside the open period between its two ends,
# f = value(from, from_point) and t = value(to, to_point): a record [s, e] (a point has e = s) lies inside when f < t, s < t
# and e > f. Every record of X counts, the endpoints' own included. Absences are not `Constraint`s: pruning, the forest
# test, the hull and the point programme never see them (each over-approximates, and an absence only removes bindings).
# The exact phase tests them per record (`_absence_certain`), the possible phase jointly (`_absence_feasible`).
#
# Switches, True in every real run (False only to plant a reviewed miss, or for the tests and profiles that show what each
# moves); as the others here, module globals that worker processes never see changed.
_ABSENCE_END_READ = True      # B1: an absence's end point puts its step in `during_from` (D30's safety and D31's cover)
_ABSENT_COUPLES = True        # an ordered step whose family holds a record of X is coupled (not safe)
_STAIRCASE_COMPONENTS = True  # B2: a record is independent only if its component holds no binding variable or other record
_SHARED_LINKED = True         # S1 case 10708: ... and only if no other live absence's period can hold it (else branched)
_ABSENCE_SPLIT_GATE = True    # D35's split is refused when a split step's family holds a record of X
_DROP_DEAD = True             # S5 (i): an absence whose X has no record in the patient (and reads no end) is dropped for it
_UNARY_FILTER = True          # S4: records outside the endpoints' domains are dropped before any check
_PER_ABSENCE_BOXES = True     # S4: with several absences, each one's ways to hold are checked alone before the product
_UNARY_BOXES = True           # STOP 2: a way to hold whose bounds f's and t's own ranges cannot meet is left out unchecked
_CERTAIN_CLOSED = True        # L2: the plain exact phase decides a record over unlinked variables without a network
_CERTAIN_FILTER = True        # L2: the exact test skips a record of X (or a period) that the domains alone keep out, unchecked
_PAIRS_REFUTE = True          # L2: the pair pass refutes a pair by the domains alone when a record of X is inside in every world
_ABSENCE_PAIRS = True         # U1: before the possible search, an absence's endpoint candidates with no partner that passes
                              # the pair's own check are dropped (`_absence_pairs`)
_DROP_VACUOUS = True          # S5 (iv): an absence an `after` of the request forces empty is dropped
_DROP_FIRST_OWN = True        # an absence of a plain `first` step's own concept from START to it is dropped
_FIRST_OWN_GUARD = True       # ... only when the step's family is every record of X (no duration, no end read)
_WITNESS_FROM_ABSENCE = True  # S3: the served witness comes from the network that proved the absences
_STOPPED_AS_NONE = False      # plant only: the absence search spends a private copy of the budget left and reads its stop
                              # as "no world"
# W6: at most this many absences in one query (the mockup server allows fewer hosted).
MAX_ABSENCES = 8

# W6's planted misses of the meaning that have no switch above, as the repo's other modules carry them: a measuring tool
# sets `_DEFECT` to one of `DEFECTS`; None (every real run) changes nothing.
#   closed_period            the period is closed: a record at an endpoint's instant is inside
#   starts_only              a record's end is not read (it is a point at its start)
#   empty_period_violates    an empty period (t <= f) violates the absence
#   endpoint_records_exempt  the records bound to the period's own endpoints do not count
#   possible_per_record      each record of X is placed alone, not jointly with the others
#   absence_read_as_during   `compile_constraints` compiles an absence as a `during`
#   unary_boxes_overprune    each unary box test is one unit too eager
#   absence_pairs_overprune  `_absence_pairs` keeps a candidate only with a partner the absence holds with for certain
#   certain_filter_overprune `_absence_certain`'s domain tests are each one unit too eager
#   certain_closed_strict    `_absence_certain`'s closed form asks one unit more of a record to be inside
#   pairs_refute_overeager   `_absence_pairs`' refutation by domains is one unit too eager
DEFECTS = ('closed_period', 'starts_only', 'empty_period_violates', 'endpoint_records_exempt', 'possible_per_record',
           'absence_read_as_during', 'unary_boxes_overprune', 'absence_pairs_overprune',
           'certain_filter_overprune', 'certain_closed_strict', 'pairs_refute_overeager')
_DEFECT = None

# W17's planted misses (tools/w17_measure.py and the tests only; None in every real run), kept apart from W6's `DEFECTS`:
#   polarity_ignored           a negative step is matched by its own concept: it binds positive records of X
#   negative_counted_as_x      a negative record of X counts as a record of X for a W6 absence
#   negative_end_read_allowed  a negative step's end may be read (S7, unit only)
#   negative_widen_allowed     a negative step may be widened (S7, unit only)
#   prefix_ungated             `documented-absent:` is accepted in a request with a negative step, or over negative records
#                              (S7, unit only)
#   negatives_not_renamed      on the trusted (store) path, negative records keep their own concepts: they bind positive
#                              steps of X and never the negative step (S2, the store path; plan v2.3, review S-1)
W17_DEFECTS = ('polarity_ignored', 'negative_counted_as_x', 'negative_end_read_allowed', 'negative_widen_allowed',
               'prefix_ungated', 'negatives_not_renamed')
_W17_DEFECT = None


def _point(r, side):
    """A relation side's point: 'start' (the default) or 'end' on a step, None on an anchor."""
    return r.get(side + '_point', 'start') if r[side] not in ANCHORS else None


def forced_empty(query):
    """W6 (S5 iv): the ids of the absences that an `after` of the request forces empty: an absence from P to Q, and an
    `after` from Q to P with the same points and `min` >= 0. In every world where the request holds, t <= f, so the absence
    holds nothing and dropping it is an identity. No relaxation lowers a `min`, and a part keeps both relations or neither
    (they share their ends). The store applies the same test before `index_simplify` (N6)."""
    relations = query.get('relations', [])
    forced = {(r['to'], _point(r, 'to'), r['from'], _point(r, 'from')) for r in relations
              if r.get('kind') == 'after' and r.get('min') is not None and r['min'] >= 0}
    return {r['id'] for r in absences(query)
            if (r['from'], _point(r, 'from'), r['to'], _point(r, 'to')) in forced}


def compile_absences(query):
    """W6: (f term, t term, concept key, id) per absence, a term as in `compile_constraints`, after two drops, each an
    identity: an absence the request forces empty (`forced_empty`), and the first-own absence: from START to a `first` step
    A at A's start, of A's own concept. In every world where A is the first, every record of X starts no earlier than A, and
    A's own record does not meet (START, A.start), so the absence holds; but only when A's family is every record of X: no
    duration on A and no relation reading A's end (W5's restriction would narrow the family to courses)."""
    relations = query.get('relations', [])
    vacuous = forced_empty(query) if _DROP_VACUOUS else set()
    ends_read = {r[side] for r in relations for side in ('from', 'to') if _point(r, side) == 'end'}
    first_plain = {st['id']: concept_key(st['concept']) for st in query['steps']
                   if st.get('occurrence') == 'first'
                   and (not _FIRST_OWN_GUARD or ('duration' not in st and st['id'] not in ends_read))}
    out = []
    for r in absences(query):
        if r['id'] in vacuous:
            continue
        if _DROP_FIRST_OWN and r['from'] == 'START' and r['to'] in first_plain and _point(r, 'to') == 'start' \
                and concept_key(r['concept']) == first_plain[r['to']]:
            continue
        term = lambda side: (r[side], None) if r[side] in ANCHORS else (r[side], 'f' if _point(r, side) == 'end' else 's')
        out.append((term('from'), term('to'), concept_key(r['concept']), r['id']))
    return out


def _x_records(times, key):
    """W6: the records of X, the patient's own events only (kernel records never include `Times.synthetic` points, so an
    envelope point carrying a step's concepts is never a record of X)."""
    if _W17_DEFECT == 'negative_counted_as_x':
        return [r[_EVENT] for r in times.candidate_records(key)] + [r[_EVENT] for r in times.candidate_records(negative_key(key))]
    return [r[_EVENT] for r in times.candidate_records(key)]


def _period_records(times, key, binding, f, t):
    """The records of X an absence from f to t reads under a binding: every one, the endpoints' own included."""
    records = _x_records(times, key)
    if _DEFECT != 'endpoint_records_exempt':
        return records
    own = {binding[x[0]].id for x in (f, t) if x[0] in binding}
    return [e for e in records if e.id not in own]


def _x_index(times, keys, end_var, given=None):
    """The records of X of each live absence (by concept key, in candidate order), the same sorted by earliest end, each
    record's components, and whether its components hold no other record of X of any live absence (B2). Patient-level,
    so kept on `times` per list of keys (`given`, the records already chosen per absence, is never kept)."""
    cache = {}
    if given is None:  # a scenario view (D35) copies the patient's __dict__ with its own `dom`: never share the cache
        owner = times.__dict__.get('_w6_index')
        if owner is None or owner[0] is not times.dom:
            owner = times._w6_index = (times.dom, {})
        cache = owner[1]
    tag = (tuple(keys), end_var(_ENDS_PROBE))
    if tag not in cache:
        comp = times.component
        recs = given if given is not None else [_x_records(times, key) for key in keys]
        holders, cs_of = {}, {}
        for group in recs:
            for e in group:
                cs_of[e.id] = cs = frozenset((comp[e.sv], comp[e.fv]))
                for c in cs:
                    holders.setdefault(c, set()).add(e.id)
        alone = {i: all(holders[c] == {i} for c in cs) for i, cs in cs_of.items()}
        by_end = [sorted(group, key=lambda e: times.dom[end_var(e)][0]) for group in recs]
        cache[tag] = (recs, by_end, cs_of, alone)
    return cache[tag]


class _EndsProbe:
    sv, fv = 's', 'f'


_ENDS_PROBE = _EndsProbe()


def _pseudo(binding, e, k):
    """The binding with record e under a name of its own, so a network over it names e's variables."""
    name = '\x00x' + str(k)
    b = dict(binding)
    b[name] = e
    return b, name


def _gap():
    """1 for the open period (f < t, s < t, e > f on the integer grid); 0 for the closed one (a planted miss)."""
    return 0 if _DEFECT == 'closed_period' else 1


def _end_term(name):
    return (name, 's') if _DEFECT == 'starts_only' else (name, 'f')


def _absence_certain(binding, plan, times, facts=(), plain=False):
    """W6: every choice of times the patient's facts (and the order facts the binding meets) allow puts no record of X
    inside any absence's period whose ends the binding binds: per record, f < t, s < t and e > f is infeasible. One network
    check over the record's own variables with the binding's, so any bound the patient puts on e - s is respected. No search:
    it spends no budget.

    L2 (`_CERTAIN_FILTER`): a check the patient's own domains already refute is not made. When t's latest value is less
    than g after f's earliest, no world has a non-empty period; a record whose latest end is less than g after f's earliest
    value, or whose earliest start is less than g before t's latest, is inside in no world. Each such network is infeasible
    (the domains bound every variable of it), so the verdict is the same, with fewer networks built.

    L2 (`_CERTAIN_CLOSED`, `plain`: the plain exact phase, over the patient's own `Times`, with no order facts): when f's
    variable, t's variable and the record's two variables lie in three distinct components (shared variables), and no other
    bound variable lies in one of them, the record's network is the four variables' domains, the patient's bound on the
    record's e - s, and the three inside constraints; the rest of the network is the patient's own components, satisfiable
    alone. Its feasibility is then exact interval arithmetic: f at its earliest and t at its latest is best for every
    constraint, so the record fits iff t's latest is at least g after f's earliest and some s <= hi(t) - g and e >= lo(f) + g
    in their domains have e - s within the patient's bound. The same verdict as the network's, without building it."""
    g = _gap()
    m = 1 if _DEFECT == 'certain_filter_overprune' else 0  # the plant: each test one unit too eager
    end_var = (lambda e: e.sv) if _DEFECT == 'starts_only' else (lambda e: e.fv)
    applying = _applying(facts, binding, times) if facts else []
    closed = plain and not facts and _CERTAIN_CLOSED
    dom, comp = times.dom, times.component
    for f, t, key, _ in plan.absences:
        if not all(x[0] in ANCHORS or x[0] in binding for x in (f, t)):
            continue
        if _DEFECT == 'empty_period_violates' and \
                feasible(binding, [Constraint(f, t, -INF, g - 1, 'w6')] + applying, times).feasible:
            return False
        fv, tv = _var(f, binding), _var(t, binding)
        flo, thi = dom[fv][0], dom[tv][1]
        if _CERTAIN_FILTER and thi - flo < g + m:
            continue  # the period is empty in every world
        if closed:
            cf, ct = comp.get(fv, fv), comp.get(tv, tv)
            busy = {comp.get(v, v) for s_, ev in binding.items() if s_ not in (f[0], t[0]) for v in (ev.sv, ev.fv)}
            if f[0] in binding and t[0] in binding and f[0] != t[0]:
                busy |= {comp.get(v, v) for v in (binding[f[0]].sv, binding[f[0]].fv) if v != fv and comp.get(v, v) != cf}
                busy |= {comp.get(v, v) for v in (binding[t[0]].sv, binding[t[0]].fv) if v != tv and comp.get(v, v) != ct}
            apart = cf != ct and not ({cf, ct} & busy)
        for i, e in enumerate(_period_records(times, key, binding, f, t)):
            ev_ = end_var(e)
            if _CERTAIN_FILTER and (dom[ev_][1] - flo < g + m or thi - dom[e.sv][0] < g + m):
                continue  # inside in no world
            if closed and apart:
                cs, ce = comp.get(e.sv, e.sv), comp.get(ev_, ev_)
                if not ({cs, ce} & ({cf, ct} | busy)):
                    gc = g + (1 if _DEFECT == 'certain_closed_strict' else 0)  # the plant: one unit more asked
                    s1, s2 = dom[e.sv][0], min(dom[e.sv][1], thi - gc)
                    e1, e2 = max(dom[ev_][0], flo + gc), dom[ev_][1]
                    if ev_ == e.sv:
                        lo_d, hi_d = 0, 0
                    elif times.linked(e.sv, ev_):
                        lo_d, hi_d = -times.gap(ev_, e.sv), times.gap(e.sv, ev_)
                    else:
                        lo_d, hi_d = -INF, INF
                    if thi - flo >= gc and s1 <= s2 and e1 <= e2 and max(e1 - s2, lo_d) <= min(e2 - s1, hi_d):
                        return False
                    continue
            b, n = _pseudo(binding, e, i)
            inside = [Constraint(f, t, g, INF, 'w6'), Constraint(t, (n, 's'), -INF, -g, 'w6'),
                      Constraint(f, _end_term(n), g, INF, 'w6')]
            if feasible(b, inside + applying, times).feasible:
                return False
    return True


def _absence_feasible(binding, base, plan, times, meter):
    """W6: a network over the binding, the positive constraints `base` and, for each absence whose ends the binding binds, a
    way for it to hold: an empty period, or every record of X placed before the period (e <= f) or after it (s >= t); or
    None when there is none, or 'stopped' when the meter is spent. Each network check spends one step of the search's meter.

    - A record that every world puts before f's earliest value or after t's latest is dropped first, at no cost.
    - A record is independent when the components (through shared variables) of its start and end hold no variable of the
      binding and no other record of X (of any live absence, B2). For independent records the records before the period are
      a prefix when sorted by earliest end, so they give at most k + 1 boxes on (f, t), each two unary bounds.
    - A record that the periods of two or more live absences can hold (the same record of X, read by each) is never
      independent: each box places a record at its own extreme, so two absences' boxes could place it twice, at
      different times (S1 case 10708). It is branched on in each, under one name, so it is placed once, jointly.
    - The other records are branched on, before or after, depth-first.
    - With several absences, each absence's ways to hold (its empty period and its boxes) are first checked alone with the
      binding, and only those that survive enter the product across absences (S4).
    The network returned is the one that proved the absences, so the witness read from it satisfies them (S3)."""
    live = [a for a in plan.absences if all(x[0] in ANCHORS or x[0] in binding for x in a[:2])]
    if not live:
        return feasible(binding, base, times)
    g = _gap()
    bvars = {v for e in binding.values() for v in (e.sv, e.fv)}
    comp = times.component
    bcomps = {comp[v] for v in bvars if v in comp}
    end_var = (lambda e: e.sv) if _DEFECT == 'starts_only' else (lambda e: e.fv)
    index = _x_index(times, [a[2] for a in live], end_var, None if _DEFECT != 'endpoint_records_exempt' else
                     [_period_records(times, a[2], binding, *a[:2]) for a in live])
    per = [(f, t, index[0][j], index[1][j]) for j, (f, t, _, _) in enumerate(live)]
    cs_of, alone = index[2], index[3]
    ws = times.dom[('anchor', 'START')][0]

    def kept_by(j):
        """Absence j's test that some world puts the record inside its period's reach (`_UNARY_FILTER`)."""
        f, t = per[j][:2]
        flo, thi = times.dom[_var(f, binding)][0], times.dom[_var(t, binding)][1]
        if not _UNARY_FILTER:
            return lambda e: True
        return lambda e: not (times.dom[end_var(e)][1] <= flo - (1 - g) or times.dom[e.sv][0] >= thi + (1 - g))
    shared = set()
    if _SHARED_LINKED and len(per) > 1:
        seen_in = {}
        for j in range(len(per)):
            test = kept_by(j)
            for e in per[j][2]:
                if test(e):
                    seen_in[e.id] = seen_in.get(e.id, 0) + 1
        shared = {i for i, k in seen_in.items() if k > 1}

    def independent(e):
        if e.id in shared:
            return False
        if not _STAIRCASE_COMPONENTS:
            return not any(times.linked(v, w) for v in (e.sv, e.fv) for w in bvars)
        return alone[e.id] and not (cs_of[e.id] & bcomps)
    stopped = [False]
    if _STOPPED_AS_NONE:  # the plant: a private copy of what is left, never charged back, its stop read as no world
        meter = Budget(max(0, meter.limit - meter.steps))

    def check(b, cons):
        if not meter.spend():
            stopped[0] = True
            return None
        n = feasible(b, cons, times)
        return n if n.feasible else None

    def empty(f, t):
        return Constraint(f, t, -INF, g - 1, 'w6:empty')

    def before(f, n):
        return Constraint(f, _end_term(n), -INF, g - 1, 'w6:before')

    def after(t, n):
        return Constraint(t, (n, 's'), 1 - g, INF, 'w6:after')

    def ways(j):
        """Absence j's ways to hold, in order: (constraints, linked records still to place). A way whose unary bounds
        f's and t's own ranges cannot meet is left out at no cost (`_UNARY_BOXES`): its network check could only fail."""
        f, t, recs, by_end = per[j]
        (flo, fhi), (tlo, thi) = times.dom[_var(f, binding)], times.dom[_var(t, binding)]
        out = []
        m = 1 if _DEFECT == 'unary_boxes_overprune' else 0  # the plant: each test one minute too eager
        if _DEFECT != 'empty_period_violates' and not (_UNARY_BOXES and tlo + m > fhi + g - 1):
            out.append(([empty(f, t)], []))
        if _UNARY_BOXES and flo + g + m > thi:
            return out  # no non-empty period in any world
        nonempty = Constraint(f, t, g, INF, 'w6:nonempty')
        kept = kept_by(j)  # S4: a record every world puts before f or after t costs nothing
        ind = [e for e in by_end if kept(e) and independent(e)]   # sorted by earliest end (`_x_index`)
        linked = [e for e in recs if kept(e) and not independent(e)]
        suffix = [INF] * (len(ind) + 1)
        for i in range(len(ind) - 1, -1, -1):
            suffix[i] = min(times.dom[ind[i].sv][1], suffix[i + 1])
        seen = set()
        for cut in range(len(ind) + 1):
            lo_f = times.dom[end_var(ind[cut - 1])][0] + (1 - g) if cut else -INF
            hi_t = suffix[cut] - (1 - g)
            if (lo_f, hi_t) in seen:
                continue
            seen.add((lo_f, hi_t))
            if _UNARY_BOXES and (lo_f + m > fhi or hi_t < tlo + m or max(lo_f, flo) + g + m > min(hi_t, thi)):
                continue
            box = [nonempty]
            if lo_f != -INF:
                box.append(Constraint(('START', None), f, lo_f - ws, INF, 'w6:before'))
            if hi_t != INF:
                box.append(Constraint(('START', None), t, -INF, hi_t - ws, 'w6:after'))
            out.append((box, linked))
        return out

    if _DEFECT == 'possible_per_record':  # the plant: each record placed alone, never jointly with the others
        for j, (f, t, recs, _) in enumerate(per):
            if _DEFECT != 'empty_period_violates' and check(binding, base + [empty(f, t)]) is not None:
                continue
            nonempty = Constraint(f, t, g, INF, 'w6:nonempty')
            for i, e in enumerate(recs):
                b, n = _pseudo(binding, e, f'{j}.{i}')
                if check(b, base + [nonempty, before(f, n)]) is None and check(b, base + [nonempty, after(t, n)]) is None:
                    return 'stopped' if stopped[0] else None
        return feasible(binding, base, times)

    options = [[(cons, linked, None) for cons, linked in ways(j)] for j in range(len(per))]
    if _PER_ABSENCE_BOXES and len(per) > 1:
        for j in range(len(per)):
            kept = []
            for cons, linked, _ in options[j]:
                n = check(binding, base + cons)
                if n is not None:
                    kept.append((cons, linked, n if j == 0 else None))
                elif stopped[0]:
                    break
            if stopped[0] or not kept:
                options = None
                break
            options[j] = kept

    def walk(j, b, cons):
        for extra, linked, known in options[j]:
            r = branch(j, linked, 0, b, cons + extra, known)
            if r is not None or stopped[0]:
                return r
        return None

    def branch(j, linked, i, b, cons, known=None):
        n = known if known is not None else check(b, cons)
        if n is None:
            return None
        if i == len(linked):
            return n if j + 1 == len(per) else walk(j + 1, b, cons)
        e = linked[i]
        b2, name = _pseudo(b, e, f'{j}.{i}')
        for c in (before(per[j][0], name), after(per[j][1], name)):
            r = branch(j, linked, i + 1, b2, cons + [c])
            if r is not None or stopped[0]:
                return r
        return None
    found = None if options is None else walk(0, dict(binding), list(base))
    if found is None and stopped[0]:
        return None if _STOPPED_AS_NONE else 'stopped'
    return found


def _var(term, binding):
    """The time variable a term names under a binding: the bound event's, or an anchor."""
    name, part = term
    if name in ANCHORS:
        return ('anchor', name)
    event = binding[name]
    return event.sv if part == 's' else event.fv


def certain(c, binding, times):
    """Every choice of the patient's times satisfies the constraint. Two terms on one
    variable differ by exactly zero."""
    x, y = _var(c.x, binding), _var(c.y, binding)
    return -times.gap(y, x) >= c.lo and times.gap(x, y) <= c.hi


def plausible(c, binding, times):
    """Necessary for possibility: some choice of the patient's times satisfies this
    constraint alone. The patient's network is minimal, so the two variables' difference
    can take any value in [-gap(y, x), gap(x, y)]."""
    x, y = _var(c.x, binding), _var(c.y, binding)
    return max(c.lo, -times.gap(y, x)) <= min(c.hi, times.gap(x, y))


def _node(v):
    return f'anchor:{v[1]}' if isinstance(v, tuple) else f'var:{v}'


def feasible(binding, constraints, times):
    """Joint satisfiability of a (partial) binding: a simple temporal network over the
    variables its events name. The patient's network is minimal, so its distances between
    those variables carry every fact about them; the rest of the patient can be left out."""
    edges = []
    def edge(left, right, upper):
        if upper != INF:
            edges.append(Edge(f'e{len(edges)}', left, right, upper))
    variables = sorted({v for e in binding.values() for v in (e.sv, e.fv)}) + [('anchor', a) for a in ANCHORS]
    for v in variables:
        lo, hi = times.dom[v]
        edge(_node(v), ZERO, hi); edge(ZERO, _node(v), -lo)
    for u, v in combinations(variables, 2):
        if times.linked(u, v):
            edge(_node(v), _node(u), times.gap(u, v)); edge(_node(u), _node(v), times.gap(v, u))
    for c in constraints:
        if all(t[0] in ANCHORS or t[0] in binding for t in (c.x, c.y)):
            x, y = _node(_var(c.x, binding)), _node(_var(c.y, binding))
            edge(y, x, c.hi)
            edge(x, y, -c.lo)
    return Network({_node(v) for v in variables}, edges)


class Budget:
    def __init__(self, limit):
        self.limit, self.steps = limit, 0

    def spend(self):
        self.steps += 1
        return self.steps <= self.limit


# D48: a joint search that has spent `HULL_AFTER` steps without deciding checks once whether its steps' hulls admit any
# choice of times (`_hull_refutes`). A switch, for the tests that show what it moves; as the others here, module
# globals that worker processes never see changed. Searches with a budget of at most `HULL_AFTER` never check.
_HULL = True
HULL_AFTER = 1_000


def _hull_refutes(step_ids, domains, constraints, facts, times):
    """D48 (D40's bounds network, as a refutation): whether the network over each step's hull has no solution. Each step
    has a start and an end variable over the union hull of its events' ranges (`Times.dom`), its end minus its start
    within the least and greatest its events allow; with every constraint between the steps and anchors, and every
    order fact whose condition each event of its conditioned step meets. Floyd–Warshall over 1 + 2n nodes, node 0 time
    zero, d[i][j] bounding value(j) - value(i); an anchor is a constant.

    Why True means no binding: a binding's times lie in its steps' hulls and meet each step's end-minus-start bound,
    every constraint holds, and an included fact holds whichever event of its step is bound; leaving out the patient's
    links between the events of different steps (shared variables) only widens the network. So every binding's times
    solve it, and with no solution there is no binding."""
    dom = times.dom
    node = {}
    for k, s in enumerate(step_ids):
        node[(s, 's')], node[(s, 'f')] = 1 + 2 * k, 2 + 2 * k
    n = 1 + 2 * len(step_ids)
    d = [[0 if i == j else INF for j in range(n)] for i in range(n)]
    for s in step_ids:
        es, ef = node[(s, 's')], node[(s, 'f')]
        events = domains[s]
        d[0][es] = max(dom[e.sv][1] for e in events)
        d[es][0] = -min(dom[e.sv][0] for e in events)
        d[0][ef] = max(dom[e.fv][1] for e in events)
        d[ef][0] = -min(dom[e.fv][0] for e in events)
        d[es][ef] = max(times.gap(e.sv, e.fv) for e in events)
        d[ef][es] = max(times.gap(e.fv, e.sv) for e in events)

    def term(t):
        return (0, dom[('anchor', t[0])][0]) if t[0] in ANCHORS else (node[t], 0)
    for c in list(constraints) + [c for c in facts if all(c.applies_to(e, times) for e in domains[c.y[0]])]:
        (x, ox), (y, oy) = term(c.x), term(c.y)
        # value(y) - value(x) in [lo, hi], with value = node + offset
        if c.hi != INF:
            d[x][y] = min(d[x][y], c.hi - oy + ox)
        if c.lo != -INF:
            d[y][x] = min(d[y][x], -c.lo + oy - ox)
    for k in range(n):
        dk = d[k]
        for i in range(n):
            dik = d[i][k]
            if dik == INF:
                continue
            di = d[i]
            for j in range(n):
                w = dik + dk[j]
                if w < di[j]:
                    di[j] = w
        if any(d[i][i] < 0 for i in range(n)):
            return True
    return False


class _HullBudget(Budget):
    """D48: a search budget that, when the search reaches `HULL_AFTER` steps, asks `refute` (a `_hull_refutes` of the
    search's model) once. If it refutes, every later `spend` fails without counting, so `_backtrack` unwinds with no
    binding and `steps` stays at `HULL_AFTER`, within the limit: the caller reads a search that completed empty.
    `_backtrack` is unchanged, so before and without a refutation the search takes exactly the steps it took."""

    def __init__(self, limit, refute):
        super().__init__(limit)
        self.refute, self.refuted = refute, False

    def spend(self):
        if self.refuted:
            return False
        self.steps += 1
        if self.steps == HULL_AFTER and self.refute():
            self.refuted = True
            return False
        return self.steps <= self.limit


def _meter(limit, refute):
    """The budget of a joint search (D48): `_HullBudget` when the switch is on and the limit exceeds `HULL_AFTER`, so that
    the check can come before the search stops; otherwise the plain `Budget`."""
    return _HullBudget(limit, refute) if _HULL and limit > HULL_AFTER else Budget(limit)


def _components(step_ids, pairs):
    """Undirected step graph; returns whether it is a forest and the adjacency."""
    parent = {s: s for s in step_ids}
    def find(s):
        while parent[s] != s:
            parent[s] = parent[parent[s]]
            s = parent[s]
        return s
    forest = True
    for a, b in pairs:
        ra, rb = find(a), find(b)
        if ra == rb:
            forest = False
        else:
            parent[ra] = rb
    adjacency = {s: set() for s in step_ids}
    for a, b in pairs:
        adjacency[a].add(b); adjacency[b].add(a)
    return forest, adjacency


def _split(constraints, step_ids):
    """Unary constraints (one step, possibly an anchor) and binary ones grouped by step pair."""
    unary, binary = {s: [] for s in step_ids}, {}
    for c in constraints:
        steps = sorted({t[0] for t in (c.x, c.y) if t[0] not in ANCHORS})
        if len(steps) == 1:
            unary[steps[0]].append(c)
        else:
            binary.setdefault(tuple(steps), []).append(c)
    return unary, binary


# The pairwise kernel. `certain` and `plausible` decide a constraint through `Times.gap`, one call per
# constraint and pair of events. Arc consistency asks the same question of every pair of candidate
# events of two related steps, so it works on records instead (`Times.candidate_records`: the four range
# ends of an event's variables, its keys, the event) and decides each pair by a closed form of the same
# test.
#
# Why the closed form is the same test. Take a constraint value(y) - value(x) in [lo, hi] between steps
# a and b, with a's event ra and b's event rb, u the variable a's term names and v b's. When u and v are
# not linked, `Times.gap(x, y)` is dom[y].hi - dom[x].lo, so with (ulo, uhi) and (vlo, vhi) their ranges:
#   x is a's term:  certain   = -(uhi - vlo) >= lo  and  vhi - ulo <= hi
#                   plausible = max(lo, -(uhi - vlo)) <= min(hi, vhi - ulo)
#   x is b's term:  certain   = -(vhi - ulo) >= lo  and  uhi - vlo <= hi
#                   plausible = max(lo, -(vhi - ulo)) <= min(hi, uhi - vlo)
# Times and bounds are integers (the profile validates them), and only an upper end (uhi, vhi) or a
# bound can be infinite: a variable's lower end is always finite (a range's start is), lo is never +inf
# and hi never -inf (`_arc_spec` refuses the closed form otherwise). So integer arithmetic is exact, no inf - inf arises, and each comparison
# can move ra's term to the other side with its value unchanged:
#   certain, x a's:  vlo >= uhi + lo  (always true if lo = -inf),  vhi <= ulo + hi  (always true if hi = inf)
#   certain, x b's:  vhi <= ulo - lo  (always true if lo = -inf),  vlo >= uhi - hi  (always true if hi = inf)
# An infinite uhi gives vlo >= inf, false, as -(inf - vlo) >= lo is; an infinite vhi fails vhi <= t as
# inf - ulo <= hi does. `max(p, q) <= min(r, s)` holds exactly when p <= r, p <= s, q <= r and q <= s,
# and one of the four, -(uhi - vlo) <= vhi - ulo (or its mirror), holds for any two ranges, so
#   plausible, x a's:  lo <= hi,  vhi >= ulo + lo  (if lo > -inf),  vlo <= uhi + hi  (if hi < inf)
#   plausible, x b's:  lo <= hi,  vlo <= uhi - lo  (if lo > -inf),  vhi >= ulo - hi  (if hi < inf)
# with the same treatment of infinite ends. Every test is a bound on one end of rb's ranges set by ra;
# several lower bounds on one end are their maximum, several upper bounds their minimum.
#
# A proper event's start - end <= -1 changes nothing here: it links only the event's own two variables,
# so it narrows that event's ranges (`dom`, solved with the -1 edge) and its own start-to-end distance,
# never the joint range of two unlinked variables, which stays the product of their ranges.
#
# A pair whose variables can be linked (one event bound to both steps, or events with variables in one
# component) is decided by the original `certain` or `plausible`, and never by the closed form. So every
# pair is decided exactly as before. A revision filters a domain, so domains keep their order; the
# queue is the one AC-3 always used; the tree assignment takes the same first supporting event.



def _arc_spec(a, constraints, kind):
    """The closed form of `kind` ('certain' or 'plausible') for every constraint between step a (or an
    anchor) and one other step b: (lowers, uppers), each ((b end, ((a end, k), ...)), ...), meaning
    rb[b end] >= max(ra[a end] + k) and rb[b end] <= min(ra[a end] + k); ends index a record. None where
    the closed form is not used (a pair the constraints contradict under `plausible`, or a bound that is
    +inf as a minimum or -inf as a maximum): every pair then takes the original test."""
    lowers, uppers = {}, {}
    for c in constraints:
        lo, hi = c.lo, c.hi
        if lo == INF or hi == -INF or (kind == 'plausible' and lo > hi):
            return None
        x_is_a = c.x[0] == a
        a_part, b_part = (c.x[1], c.y[1]) if x_is_a else (c.y[1], c.x[1])
        alo, ahi = (_FLO, _FHI) if a_part == 'f' else (_SLO, _SHI)
        blo, bhi = (_FLO, _FHI) if b_part == 'f' else (_SLO, _SHI)
        terms = []
        if kind == 'certain' and x_is_a:
            terms += [(lowers, blo, ahi, lo)] if lo != -INF else []
            terms += [(uppers, bhi, alo, hi)] if hi != INF else []
        elif kind == 'certain':
            terms += [(uppers, bhi, alo, -lo)] if lo != -INF else []
            terms += [(lowers, blo, ahi, -hi)] if hi != INF else []
        elif x_is_a:
            terms += [(lowers, bhi, alo, lo)] if lo != -INF else []
            terms += [(uppers, blo, ahi, hi)] if hi != INF else []
        else:
            terms += [(uppers, blo, ahi, -lo)] if lo != -INF else []
            terms += [(lowers, bhi, alo, -hi)] if hi != INF else []
        for side, b_end, a_end, k in terms:
            side.setdefault(b_end, []).append((a_end, k))
    freeze = lambda side: tuple((end, tuple(terms)) for end, terms in sorted(side.items()))
    return freeze(lowers), freeze(uppers)


def _bounds(spec, ra):
    """The lower and upper bounds `spec` puts on rb's range ends, given ra."""
    lowers, uppers = spec
    return ([(end, max(ra[i] + k for i, k in terms)) for end, terms in lowers],
            [(end, min(ra[i] + k for i, k in terms)) for end, terms in uppers])


def _holds(lows, highs, rb):
    for end, t in lows:
        if rb[end] < t:
            return False
    for end, t in highs:
        if rb[end] > t:
            return False
    return True


class _Arc:
    """One direction (a, b) of a related step pair under one test: which events of a some event of b
    supports."""

    __slots__ = ('a', 'b', 'constraints', 'test', 'spec')

    def __init__(self, a, b, constraints, test):
        self.a, self.b, self.constraints, self.test = a, b, constraints, test
        self.spec = _arc_spec(a, constraints, test.__name__)

    def original(self, ra, rb, times):
        """The test as `certain` or `plausible` decides it, constraint by constraint."""
        a, b, test = self.a, self.b, self.test
        binding = {a: ra[_EVENT], b: rb[_EVENT]}
        return all(test(c, binding, times) for c in self.constraints)

    def holds(self, ra, rb, times):
        """`original`, by the closed form when the two events' variables cannot be linked."""
        if self.spec is None or rb is ra or (ra[_KEYS] is not None and rb[_KEYS] is not None
                                             and not ra[_KEYS].isdisjoint(rb[_KEYS])):
            return self.original(ra, rb, times)
        return _holds(*_bounds(self.spec, ra), rb)

    def revise(self, da, db, times):
        """The events of da that some event of db supports, in da's order."""
        spec = self.spec
        if spec is None:
            return [ra for ra in da if any(self.original(ra, rb, times) for rb in db)]
        lowers, uppers = spec
        in_db = {id(rb) for rb in db}
        shared = [rb for rb in db if rb[_KEYS] is not None]
        kept = []
        if len(lowers) == 1 and len(uppers) == 1 and len(lowers[0][1]) == 1 and len(uppers[0][1]) == 1:
            # The common case, one bound on each side, each from one constraint, scanned as pairs.
            (bl, ((al, kl),)), = lowers
            (bu, ((au, ku),)), = uppers
            if _LEVERS and len(db) >= SWEEP_MIN:
                return _sweep(self, da, db, times, bl, al, kl, bu, au, ku, in_db, shared)
            pairs = [(rb[bl], rb[bu], rb) for rb in db]
            for ra in da:
                low, high = ra[al] + kl, ra[au] + ku
                if ra[_KEYS] is None and id(ra) not in in_db:
                    ok = any(x >= low and y <= high for x, y, _ in pairs)
                else:
                    linked = _linked(ra, shared, in_db)
                    ok = any(self.original(ra, rb, times) for rb in linked.values()) or \
                        any(x >= low and y <= high for x, y, rb in pairs if id(rb) not in linked)
                if ok:
                    kept.append(ra)
            return kept
        for ra in da:
            lows, highs = _bounds(spec, ra)
            if ra[_KEYS] is None and id(ra) not in in_db:
                ok = any(_holds(lows, highs, rb) for rb in db)
            else:
                linked = _linked(ra, shared, in_db)
                ok = any(self.original(ra, rb, times) for rb in linked.values()) or \
                    any(_holds(lows, highs, rb) for rb in db if id(rb) not in linked)
            if ok:
                kept.append(ra)
        return kept


SWEEP_MIN = 8  # below this many events in the other domain, the scan is as cheap as the sort


def _sweep(arc, da, db, times, bl, al, kl, bu, au, ku, in_db, shared):
    """`_Arc.revise`'s common case (one lower and one upper bound) by a sorted sweep, O((n + m) log m) instead of
    O(n * m) (D30 review, lever 2). ra is supported by an unlinked rb when rb[bl] >= low and rb[bu] <= high: so db
    is sorted by rb[bl], and from each position on the two least rb[bu] are kept (two, so that ra itself can be set
    aside when it is also in db). Linked pairs take the original test, as in the scan. The same events are kept,
    in da's order."""
    pairs = sorted(((rb[bl], rb[bu], rb) for rb in db), key=lambda p: p[0])
    xs = [p[0] for p in pairs]
    n = len(pairs)
    least = [(INF, None)] * (n + 1)
    second = [(INF, None)] * (n + 1)
    for k in range(n - 1, -1, -1):
        y, rb = pairs[k][1], pairs[k][2]
        a, b = least[k + 1], second[k + 1]
        if y < a[0]:
            least[k], second[k] = (y, rb), a
        elif y < b[0]:
            least[k], second[k] = a, (y, rb)
        else:
            least[k], second[k] = a, b
    kept = []
    for ra in da:
        low, high = ra[al] + kl, ra[au] + ku
        k = bisect_left(xs, low)
        if ra[_KEYS] is None and id(ra) not in in_db:
            ok = least[k][0] <= high
        elif ra[_KEYS] is None:
            # ra is in db and linked to nothing else: ra with itself by the original test, the rest by the sweep
            ok = arc.original(ra, ra, times) or (least[k][0] <= high if least[k][1] is not ra else second[k][0] <= high)
        else:
            linked = _linked(ra, shared, in_db)
            ok = any(arc.original(ra, rb, times) for rb in linked.values()) or \
                any(x >= low and y <= high for x, y, rb in pairs if id(rb) not in linked)
        if ok:
            kept.append(ra)
    return kept


def _linked(ra, shared, in_db):
    """The events of the other domain whose variables can be linked to ra's, by id: ra itself if that domain
    holds it, and the events with keys (`shared`) that have a variable in a component of ra's."""
    keys = ra[_KEYS]
    if keys is None:
        return {id(ra): ra} if id(ra) in in_db else {}
    return {id(rb): rb for rb in shared if not keys.isdisjoint(rb[_KEYS])}


def _arcs(binary, test):
    """Both directions of every related step pair, in the order AC-3 has always queued them."""
    pairs = [(a, b) for a, b in binary] + [(b, a) for a, b in binary]
    return [_Arc(a, b, binary[(a, b) if (a, b) in binary else (b, a)], test) for a, b in pairs]


@dataclass(frozen=True)
class OrderFact(Constraint):
    """D31: an order fact of the envelope search, value(y) - value(x) in [lo, hi] on two steps' starts, true in every
    choice of times. With `concept` set it holds only when the step `y` names is bound to one of the patient's own
    events carrying `concept` (never to a point `_Occurrence` adds: `Times.synthetic`)."""
    concept: str = None

    def applies(self, binding, times):
        if self.concept is None:
            return True
        e = binding[self.y[0]]
        return e.sv not in times.synthetic and self.concept in e.concepts

    def applies_to(self, e, times):
        """`applies`, given the event the step `y` names is bound to."""
        return self.concept is None or (e.sv not in times.synthetic and self.concept in e.concepts)


@dataclass(frozen=True)
class TargetFact(OrderFact):
    """D35: a conditional fact of the target split, value(y) - value(x) in [lo, hi] on two steps' starts, that holds
    when the step `y` names is bound to one of the patient's own events listed in `ids` (never to a point
    `_Occurrence` adds). Its `concept` is None, so the possible phase's arcs scan its pairs one by one."""
    ids: frozenset = frozenset()

    def applies(self, binding, times):
        return self.applies_to(binding[self.y[0]], times)

    def applies_to(self, e, times):
        return e.sv not in times.synthetic and e.id in self.ids


def _applying(facts, binding, times):
    """The facts whose two steps `binding` binds and whose condition it meets."""
    return [c for c in facts if c.x[0] in binding and c.y[0] in binding and c.applies(binding, times)]


class _FactArc(_Arc):
    """An arc of the envelope search's possible phase (always `plausible`) whose pair carries order facts: a pair of
    events passes when the plan's own arc passes it (`base`, None if the pair has no constraint of its own) and each
    fact that applies is plausible. Ordered steps have few candidates, so the pairs are scanned."""

    __slots__ = ('base', 'facts')

    def __init__(self, a, b, base, facts):
        self.a, self.b, self.test, self.spec = a, b, plausible, None
        self.base, self.facts = base, facts
        self.constraints = (base.constraints if base is not None else []) + facts

    def original(self, ra, rb, times):
        return self.holds(ra, rb, times)

    def holds(self, ra, rb, times):
        if self.base is not None and not self.base.holds(ra, rb, times):
            return False
        a = self.a
        for c in self.facts:
            rx, ry = (ra, rb) if c.x[0] == a else (rb, ra)
            e = ry[_EVENT]
            if not c.applies_to(e, times):
                continue
            if rx is ry or (rx[_KEYS] is not None and ry[_KEYS] is not None and not rx[_KEYS].isdisjoint(ry[_KEYS])):
                if not plausible(c, {c.x[0]: rx[_EVENT], c.y[0]: e}, times):
                    return False
            # Unlinked: value(y) - value(x) takes every value in [y's earliest - x's latest, y's latest - x's earliest].
            elif max(c.lo, ry[_SLO] - rx[_SHI]) > min(c.hi, ry[_SHI] - rx[_SLO]):
                return False
        return True

    def revise(self, da, db, times):
        """The events of da that some event of db supports, in da's order. When every fact is conditioned on the
        same side's event, the events it does not apply to are revised by the plan's own arc (its sweep), and only
        the rest are scanned pair by pair."""
        holds, a = self.holds, self.a
        sides = {None if c.concept is None else c.y[0] for c in self.facts}
        if len(sides) != 1 or None in sides:
            return [ra for ra in da if any(holds(ra, rb, times) for rb in db)]
        concept = {c.concept for c in self.facts}
        if len(concept) != 1:
            return [ra for ra in da if any(holds(ra, rb, times) for rb in db)]
        concept, = concept
        synthetic = times.synthetic
        applies = lambda r: r[_EVENT].sv not in synthetic and concept in r[_EVENT].concepts
        base = self.base
        if sides == {a}:  # the condition reads da's events
            plain = [ra for ra in da if not applies(ra)]
            kept = set(map(id, base.revise(plain, db, times) if base is not None else (plain if db else [])))
            return [ra for ra in da if id(ra) in kept or (applies(ra) and any(holds(ra, rb, times) for rb in db))]
        tested = [rb for rb in db if applies(rb)]
        plain = [rb for rb in db if not applies(rb)]
        if base is not None:
            kept = set(map(id, base.revise(da, plain, times))) if plain else set()
        else:
            kept = set(map(id, da)) if plain else set()
        return [ra for ra in da if id(ra) in kept or any(holds(ra, rb, times) for rb in tested)]


def _fact_arcs(plan, facts):
    """The possible phase's arcs with the order facts: the plan's own arcs where a pair has none, in AC-3's order,
    then the pairs only facts relate."""
    by_pair = {}
    for c in facts:
        a, b = c.x[0], c.y[0]
        key = (a, b) if (a, b) in plan.binary else (b, a) if (b, a) in plan.binary else tuple(sorted((a, b)))
        by_pair.setdefault(key, []).append(c)
    out = []
    for arc in plan.arcs[plausible]:
        key = (arc.a, arc.b) if (arc.a, arc.b) in by_pair else (arc.b, arc.a)
        extra = by_pair.get(key)
        out.append(arc if extra is None else _FactArc(arc.a, arc.b, arc, extra))
    for (a, b), cs in by_pair.items():
        if (a, b) not in plan.binary and (b, a) not in plan.binary:
            out += [_FactArc(a, b, None, cs), _FactArc(b, a, None, cs)]
    return out


def _arc_consistency(domains, arcs, times):
    """AC-3 over step domains of records; each arc decides its pairs as its test does."""
    queue = list(arcs)
    while queue:
        arc = queue.pop(0)
        a, b = arc.a, arc.b
        kept = arc.revise(domains[a], domains[b], times)
        if len(kept) != len(domains[a]):
            domains[a] = kept
            if not kept:
                return False
            queue.extend(other for other in arcs if other.b == a and other.a != b)
    return True


def _unary_spec(constraints, kind):
    """The closed form of a step's unary constraints: (low end, ((anchor, anchor end, k), ...), high end,
    (...)), meaning r[low end] >= max(value + k) and r[high end] <= min(value + k), from one `_arc_spec`
    per anchor with (value, value) as the anchor's range. A unary constraint names only the step's
    start, so under either test its lower bounds fall on one end of the start's range and its upper
    bounds on the other; None (the original test) if they did not, or if `_arc_spec` refuses."""
    by_anchor, lows, highs = {}, {}, {}
    if any(c.x[0] not in ANCHORS and c.y[0] not in ANCHORS for c in constraints):  # W5: a duration names no anchor
        return None
    for c in constraints:
        by_anchor.setdefault(c.x[0] if c.x[0] in ANCHORS else c.y[0], []).append(c)
    for anchor, cs in by_anchor.items():
        spec = _arc_spec(anchor, cs, kind)
        if spec is None:
            return None
        for side, bounds in zip((lows, highs), spec):
            for end, terms in bounds:
                side.setdefault(end, []).extend((anchor, i, k) for i, k in terms)
    if len(lows) > 1 or len(highs) > 1:
        return None
    (low_end, low_terms), = lows.items() or [(_SLO, [])]
    (high_end, high_terms), = highs.items() or [(_SHI, [])]
    return low_end, tuple(low_terms), high_end, tuple(high_terms)


def _unary_filter(records, step, constraints, spec, test, times):
    """The records whose event passes `test` on every unary constraint of the step, in order. An anchor is a
    constant, never linked to an event's variable, so the closed form applies to every record; a missing
    bound is -inf or inf, which every range end passes."""
    if not constraints:
        return list(records)
    if spec is None:
        return [r for r in records if all(test(c, {step: r[_EVENT]}, times) for c in constraints)]
    low_end, low_terms, high_end, high_terms = spec
    dom = times.dom
    # (value, value) is the anchor's range: ends 0 and 2 of a record are lower ends, 1 and 3 upper.
    low = max((dom[('anchor', a)][i % 2] + k for a, i, k in low_terms), default=-INF)
    high = min((dom[('anchor', a)][i % 2] + k for a, i, k in high_terms), default=INF)
    return [r for r in records if r[low_end] >= low and r[high_end] <= high]


def _tree_assign(step_ids, adjacency, domains, arcs, times):
    """Backtrack-free assignment of an arc-consistent forest: each child takes the first
    event supporting its parent's."""
    by_pair = {(arc.a, arc.b): arc for arc in arcs}
    binding, seen = {}, set()
    for root in step_ids:
        if root in seen:
            continue
        binding[root] = domains[root][0]
        seen.add(root)
        stack = [root]
        while stack:
            p = stack.pop()
            for c in sorted(adjacency[p]):
                if c in seen:
                    continue
                arc = by_pair[(p, c)]
                binding[c] = next(r for r in domains[c] if arc.holds(binding[p], r, times))
                seen.add(c)
                stack.append(c)
    return {s: r[_EVENT] for s, r in binding.items()}


def _backtrack(order, domains, accept, budget, survivors=None):
    """First binding in candidate order that `accept` admits at every prefix; or None. `survivors(binding, step,
    candidates)`, if given, may give the positions of the last step's candidates outside which `accept` admits none (or
    None, for no such knowledge): the others are then passed over, each spending its step as before, so the search, its
    steps and its binding are unchanged."""
    binding = {}
    def walk(k):
        if k == len(order):
            return True
        step = order[k]
        alive = survivors(binding, step, domains[step]) if survivors is not None and k == len(order) - 1 else None
        if alive is not None:
            for i, event in enumerate(domains[step]):
                if not budget.spend():
                    return False
                if i in alive:
                    binding[step] = event
                    if accept(binding):
                        return True
                    del binding[step]
                if budget.steps > budget.limit:
                    return False
            return False
        for event in domains[step]:
            if not budget.spend():
                return False
            binding[step] = event
            if accept(binding) and walk(k + 1):
                return True
            del binding[step]
            if budget.steps > budget.limit:
                return False
        return False
    return dict(binding) if walk(0) else None


def _shift(intervals, lo, hi):
    """{t - d : t in intervals, d in [lo, hi]} as merged intervals."""
    out = sorted((a - hi, b - lo) for a, b in intervals)
    merged = []
    for a, b in out:
        if merged and a <= merged[-1][1] + 1:
            merged[-1] = (merged[-1][0], max(merged[-1][1], b))
        else:
            merged.append((a, b))
    return merged


def _intersect(tagged, intervals):
    out = []
    for lo, hi, event in tagged:
        for a, b in intervals:
            l, h = max(lo, a), min(hi, b)
            if l <= h:
                out.append((l, h, event))
    return out


def _point_forest(step_ids, adjacency, domains, unary, binary, times):
    """Possible on a forest of point steps, each step's time chosen independently. Each
    step's domain is a set of times tagged by event, inside the event's variable's range;
    leaves restrict parents (t_p must reach some child time), then a top-down pass takes the
    latest admissible time at each step.

    Steps whose events share a variable, or are linked through the patient's own facts,
    are coupled in fact, so this is a relaxation of the problem: None is a sound refutation,
    but a binding is a solution only if its steps' variables are unlinked (`decide` checks)."""
    tagged = {}
    for s in step_ids:
        out = []
        for e in domains[s]:
            lo, hi = times.dom[e.sv]
            for c in unary[s]:
                if c.x[0] not in ANCHORS and c.y[0] not in ANCHORS:
                    # W5: a duration (a one-step constraint naming no anchor). Unreachable while the restriction holds: its step
                    # is end-read, so it binds only events with an end of their own, and this programme runs only when every
                    # candidate is a point. A skip, not an assert, so that a broken restriction (S1's `points_kept` plant)
                    # gives a wrong answer for the differential and the worlds check to catch, not a crash.
                    continue
                if c.x[0] in ANCHORS:  # t - anchor in [lo, hi]
                    a = times.window['start'] if c.x[0] == 'START' else times.window['end']
                    lo, hi = max(lo, a + c.lo), min(hi, a + c.hi)
                else:  # anchor - t in [lo, hi]
                    a = times.window['start'] if c.y[0] == 'START' else times.window['end']
                    lo, hi = max(lo, a - c.hi), min(hi, a - c.lo)
            if lo <= hi:
                out.append((lo, hi, e))
        tagged[s] = out
    def gap(p, c):
        """Bounds on t_c - t_p from every constraint between the two steps."""
        key = (p, c) if (p, c) in binary else (c, p)
        lo, hi = -INF, INF
        for x in binary[key]:
            if x.x[0] == p:
                lo, hi = max(lo, x.lo), min(hi, x.hi)
            else:
                lo, hi = max(lo, -x.hi), min(hi, -x.lo)
        return lo, hi
    order, parent, seen = [], {}, set()
    for root in step_ids:
        if root in seen:
            continue
        seen.add(root); parent[root] = None
        stack = [root]
        while stack:
            p = stack.pop()
            order.append(p)
            for c in sorted(adjacency[p]):
                if c not in seen:
                    seen.add(c); parent[c] = p; stack.append(c)
    for c in reversed(order):
        if not tagged[c]:
            return None
        p = parent[c]
        if p is not None:
            lo, hi = gap(p, c)
            if lo > hi:
                # The pair's constraints contradict each other: t_c - t_p has no value,
                # whatever events are bound.
                return None
            tagged[p] = _intersect(tagged[p], _shift([(a, b) for a, b, _ in tagged[c]], lo, hi))
    at, binding = {}, {}
    for s in order:
        p = parent[s]
        options = tagged[s]
        if p is not None:
            lo, hi = gap(p, s)
            options = _intersect(options, [(at[p] + lo, at[p] + hi)])
        lo, hi, event = max(options, key=lambda o: (o[1], o[2].id))
        at[s], binding[s] = hi, event
    return binding, at


class _Plan:
    """What `decide` derives from a query and one relaxation set before it sees any patient."""

    __slots__ = ('concepts', 'constraints', 'unary', 'binary', 'forest', 'adjacency', 'occurrence',
                 'arcs', 'unary_spec', 'ordered', 'during_from', 'absences')

    def __init__(self, query, relaxations):
        step_ids = [s['id'] for s in query['steps']]
        self.concepts, relations = applied(query, relaxations)
        self.constraints = compile_constraints(query, relations)
        self.unary, self.binary = _split(self.constraints, step_ids)
        self.forest, self.adjacency = _components(step_ids, list(self.binary))
        self.occurrence = {s['id']: s.get('occurrence', 'any') for s in query['steps']}
        # D30: the `first` and `last` steps, and the steps whose end a constraint reads: a `during` from them and, since W5,
        # an end point or a duration (for a request that reads no end, exactly the `during` sources).
        self.ordered = [s for s in step_ids if self.occurrence[s] != 'any']
        self.during_from = {t[0] for c in self.constraints for t in (c.x, c.y) if t[1] == 'f'}
        self.absences = compile_absences(query)  # W6: never `Constraint`s, so the kernel's pruning never reads them
        if _ABSENCE_END_READ:  # W6 (B1): an absence that reads a step's end reads it as a constraint does
            self.during_from |= {t[0] for a in self.absences for t in a[:2] if t[1] == 'f'}
        # The pairwise kernel's compiled tests, per test: the arcs, and each step's unary closed form.
        self.arcs = {test: _arcs(self.binary, test) for test in (certain, plausible)}
        self.unary_spec = {test: {s: _unary_spec(self.unary[s], test.__name__) for s in step_ids}
                           for test in (certain, plausible)}

    def candidates(self, step, times):
        """`candidates` of the step under this set's concept, as kernel records."""
        occurrence = self.occurrence[step]
        if occurrence == 'any':
            return times.candidate_records(self.concepts[step])
        target = times.occurrence(self.concepts[step], occurrence)
        return [] if target is None else [target.record]

    def domains(self, base, test, times):
        """Each step's candidates that pass `test` on its unary constraints."""
        spec = self.unary_spec[test]
        return {s: _unary_filter(records, s, self.unary[s], spec[s], test, times) for s, records in base.items()}


class PreparedQuery:
    """A validated query with everything patient-independent computed once: the declared relaxation
    sets in search order, and for each set (and the unrelaxed query) its applied concepts,
    compiled constraints, unary/binary split and step graph. `match_prepared` reads them for
    every patient. The query must not be changed after it is prepared."""

    def __init__(self, query):
        validate_query(query)
        # W17: whether the request has a negative step (the gate), and the query the engine decides (`internal_query`)
        self.negative = bool(negative_steps(query))
        self.query = query = internal_query(query)
        self.step_ids = [s['id'] for s in query['steps']]
        self.budget = query.get('search_budget', 40_000)
        self.sets = relaxation_sets(query)
        self._plans = {}
        # W6: whether the query reads an absence (the gate), and its twins without some, prepared once (`live_prepared`)
        self.absent, self._without = bool(absences(query)), {}
        # W4: {name: the alternatives} for each step listing alternatives; empty for a query without a list.
        self.alternatives = {alternatives_name(s['concept']): frozenset(s['concept'])
                             for s in query['steps'] if type(s['concept']) is list}
        self.alternatives.update({alternatives_name(r['concept']): frozenset(r['concept'])
                                  for r in absences(query) if type(r['concept']) is list})  # W6: an absence's list
        # W5: {with-end name: its base key} for each end-read step's concept and each widening on it, which `match_prepared`
        # adds to the events with an end; empty for a CompiledQuery, whose events the store tagged at load.
        ends = ended_steps(query)
        bases = [concept_key(s['concept']) for s in query['steps'] if s['id'] in ends]
        bases += [x['concept'] for x in query.get('relaxations', []) if x['kind'] == 'widen_concept' and x['step'] in ends]
        self.ended = {} if isinstance(query, CompiledQuery) else {ended_key(b): b for b in bases}

    def without(self, ids):
        """W6: this query with the absences `ids` removed, prepared once (`match_prepared`'s per-patient drop).

        W17: it is prepared from the *internal* query (negative steps already renamed), so its `negative` is False. Only
        `live_prepared` uses it, which never re-enters `match_prepared`; do not match it untrusted over negative records,
        where the prefix gate would refuse the internal names."""
        if ids not in self._without:
            q = {**self.query, 'relations': [r for r in self.query.get('relations', []) if r['id'] not in ids]}
            if isinstance(self.query, CompiledQuery):
                q = type(self.query)(q)
            self._without[ids] = PreparedQuery(q)
        return self._without[ids]

    def plan(self, relaxations=()):
        key = tuple(x['id'] for x in relaxations)
        if key not in self._plans:
            self._plans[key] = _Plan(self.query, relaxations)
        return self._plans[key]


# W4 (A1): the possible phase's search passes over the last step's candidates that are infeasible without the step
# before it (`_dead_ends`), and stops testing once a search's tests admit `_DEAD_ENDS_SLACK` candidates more than they
# refuse. A switch, for the tests that show it changes no search; module globals that worker processes never see changed.
_DEAD_ENDS = True
_DEAD_ENDS_SLACK = 8


class _Alive:
    """W4 (A1): the candidates of one last step that survive `_dead_ends`'s test, asked one at a time as `_backtrack`
    reaches them and remembered: a lazy set, so a search that accepts an early candidate tests no more."""
    __slots__ = ('test', 'known')

    def __init__(self, test):
        self.test, self.known = test, {}

    def __contains__(self, i):
        alive = self.known.get(i)
        if alive is None:
            alive = self.known[i] = self.test(i)
        return alive


def _dead_ends(order, domains, ok):
    """W4 (L2, A1): `survivors` for `_backtrack` in the possible phase, whose `ok` (the joint test: one network over the
    bound steps' variables, the constraints and facts among them) is monotone: a binding's network contains each
    sub-binding's, so a sub-binding that is infeasible stays infeasible however it is extended. A candidate of the last
    step refused with the binding less the step before it (which the search varies fastest) is refused with the whole
    binding, and `_backtrack` passes it over. Each candidate is tested so when the search first reaches it under the
    other steps' events, and the answer is memoised by those events (`_Alive`), so the step before can take each of
    its further candidates for the cost of testing the candidates left. A search whose tests admit more than `SLACK`
    candidates beyond those they refuse stops testing: its candidates not yet tested count as left (which only means
    the whole binding is tested), so a search the test does not help pays at most `SLACK` + 1 more. None (no hook) with
    fewer than three steps or a single candidate before the last."""
    if len(order) < 3 or len(domains[order[-2]]) < 2:
        return None
    before, memo, seen = order[-2], {}, [0, 0]
    def survivors(binding, step, candidates):
        key = tuple(id(binding[s]) for s in order[:-2])
        out = memo.get(key)
        if out is None:
            rest = {s: e for s, e in binding.items() if s != before}
            def test(i):
                if seen[True] > seen[False] + _DEAD_ENDS_SLACK:
                    return True
                alive = ok({**rest, step: candidates[i]})
                seen[alive] += 1
                return alive
            out = memo[key] = _Alive(test)
        return out
    return survivors


def decide(query, times, relaxations, budget, plan=None, override=None, exact=True, possible=None, facts=(),
           possible_phase=True):
    """Exact and possible decisions for one relaxation set over one patient's `Times`.
    `plan` is the set's `_Plan` when the caller has prepared it. `override` replaces some steps' candidate
    records (D30: `decide_ordered` passes a `first` or `last` step's envelope or its possible targets). With
    `exact=False` the exact phase is skipped, for a caller that asks only whether any binding exists (an exact
    binding is a possible one). `possible` replaces some steps' candidates in the possible phase only, and `facts`
    are order facts (`OrderFact`) that phase adds to the constraints where they apply; with `possible_phase=False`
    only the exact phase runs (D31: the envelope search of `decide_ordered`)."""
    steps = query['steps']
    step_ids = [s['id'] for s in steps]
    plan = plan or _Plan(query, relaxations)
    constraints, unary, binary = plan.constraints, plan.unary, plan.binary
    forest, adjacency = plan.forest, plan.adjacency
    base = {s: plan.candidates(s, times) for s in step_ids}
    if override:
        base.update(override)
    result = {'forest': forest}
    events = lambda domains: {s: [r[_EVENT] for r in domains[s]] for s in step_ids}

    # Exact: unary certainty, then arc consistency on the pairwise certainty relation.
    if not exact:
        result['exact'] = {'found': False, 'complete': True, 'method': 'skipped'}
    else:
        domains = plan.domains(base, certain, times)
        arcs = plan.arcs[certain]
        if not all(domains.values()) or not _arc_consistency(domains, arcs, times):
            result['exact'] = {'found': False, 'complete': True, 'method': 'arc_consistency'}
        elif forest and not plan.absences:  # W6: the tree assignment reads no absence
            result['exact'] = {'found': True, 'complete': True, 'method': 'forest_arc_consistency',
                               'binding': _tree_assign(step_ids, adjacency, domains, arcs, times)}
        else:
            def accept(b):
                return all(certain(c, b, times) for c in constraints
                           if all(t[0] in ANCHORS or t[0] in b for t in (c.x, c.y))) and \
                    (not plan.absences or _absence_certain(b, plan, times, plain=True))
            meter = Budget(budget)
            order = sorted(step_ids, key=lambda s: len(domains[s]))
            found = _backtrack(order, events(domains), accept, meter)
            result['exact'] = {'found': found is not None, 'complete': found is not None or meter.steps <= meter.limit,
                               'method': 'bounded_backtracking', 'search_steps': meter.steps}
            if found is not None:
                result['exact']['binding'] = found
    if result['exact']['found']:
        return result
    if not possible_phase:
        result['possible'] = {'found': False, 'complete': True, 'method': 'skipped'}
        return result

    # Possible: pairwise plausibility prunes soundly (every witness of a binding satisfies
    # each constraint alone, with the patient's facts); the joint test is a temporal network.
    if possible:
        base = {**base, **possible}
    # D31: the order facts join the pairwise tests where they apply, and the joint test always.
    joint = (lambda b: constraints + _applying(facts, b, times)) if facts else (lambda b: constraints)
    domains = plan.domains(base, plausible, times)
    pruned = all(domains.values()) and _arc_consistency(domains, _fact_arcs(plan, facts) if facts else plan.arcs[plausible],
                                                        times)
    if not pruned:
        result['possible'] = {'found': False, 'complete': True, 'method': 'arc_consistency'}
        return result
    domains = events(domains)
    points = all(e.point for s in step_ids for e in domains[s])
    if forest and points and not plan.absences:  # W6: nor does the point programme
        # Without the order facts, which the programme does not see: a refutation stands, a binding is checked.
        solved = _point_forest(step_ids, adjacency, domains, unary, binary, times)
        if solved is None:
            result['possible'] = {'found': False, 'complete': True, 'method': 'point_forest_intervals'}
            return result
        binding, at = solved
        if not facts and not any(times.linked(binding[a].sv, binding[b].sv) for a, b in combinations(step_ids, 2)):
            result['possible'] = {'found': True, 'complete': True, 'method': 'point_forest_intervals',
                                  'binding': binding, 'witness': at}
            return result
        # Steps share a variable: the independent times may disagree, so check the binding
        # jointly, and search if it fails.
        network = feasible(binding, joint(binding), times)
        if network.feasible:
            witness = network.witness()
            result['possible'] = {'found': True, 'complete': True, 'method': 'point_forest_intervals_checked',
                                  'binding': binding, 'witness': {s: witness[_node(e.sv)] for s, e in binding.items()}}
            return result
    meter = _meter(budget, lambda: _hull_refutes(step_ids, domains, constraints, facts, times))
    order = sorted(step_ids, key=lambda s: len(domains[s]))
    if plan.absences:  # W6: the absences are tested jointly once their ends are bound; no dead-end pass (it reads none)
        proved = {}
        def ok(b):
            n = feasible(b, joint(b), times)
            if not n.feasible:
                return False
            if any(all(x[0] in ANCHORS or x[0] in b for x in a[:2]) for a in plan.absences):
                n = _absence_feasible(b, joint(b), plan, times, meter)
            if n == 'stopped' or n is None:
                return False
            proved[tuple(sorted((k, id(v)) for k, v in b.items()))] = n
            return True
        if _ABSENCE_PAIRS:
            domains = _absence_pairs(plan, domains, order, joint, times, budget)
        found = _backtrack(order, domains, ok, meter, None)
    else:
        ok = lambda b: feasible(b, joint(b), times).feasible
        found = _backtrack(order, domains, ok, meter, _dead_ends(order, domains, ok) if _DEAD_ENDS else None)
    result['possible'] = {'found': found is not None, 'complete': found is not None or meter.steps <= meter.limit,
                          'method': 'bounded_backtracking', 'search_steps': meter.steps}
    if getattr(meter, 'refuted', False):
        result['possible']['hull_refuted'] = True
    if found is not None:
        # W6 (S3): with absences, the witness comes from the network that proved them
        network = proved.get(tuple(sorted((k, id(v)) for k, v in found.items()))) if plan.absences and _WITNESS_FROM_ABSENCE else None
        witness = (network or feasible(found, joint(found), times)).witness()
        result['possible'].update(binding=found, witness={s: witness[_node(e.sv)] for s, e in found.items()})
    return result


def _absence_pairs(plan, domains, order, joint, times, budget):
    """U1: `domains` without the candidates of an absence's endpoint steps that no binding can hold. For each absence whose
    two ends are distinct steps, when some other step comes before one of them in the search `order` (so the search would
    try every pair again under each of that step's candidates), a candidate of either end is kept only if some candidate of
    the other end passes the pair's own test: the joint network and `_absence_feasible` over the two-step binding, which
    read only the constraints, facts and absences whose terms it binds. A binding of every step holds those and more, so
    it fails wherever its pair fails: a dropped candidate is in no binding, and the search finds the same first binding.

    The tests spend a meter of their own (`budget` network checks for the whole pass), never the search's; a test the
    meter stops keeps its candidate. So the search walks a subtree of the tree it walked before: never more steps, the
    same binding, and complete wherever it was before. Planted: `absence_pairs_overprune` keeps a candidate only with a
    partner the absence holds with for certain (`_absence_certain`), which drops candidates a binding can still use,
    within the pass's own scope."""
    pairs = []
    for f, t, _, _ in plan.absences:
        a, b = f[0], t[0]
        if a in ANCHORS or b in ANCHORS or a == b or (a, b) in pairs:
            continue
        if any(s not in (a, b) for s in order[:max(order.index(a), order.index(b))]):
            pairs.append((a, b))
    if not pairs:
        return domains
    meter = Budget(budget)
    memo = {}

    g = _gap()
    end_var = (lambda e: e.sv) if _DEFECT == 'starts_only' else (lambda e: e.fv)
    dom = times.dom

    def refuted(pair):
        # L2 (`_PAIRS_REFUTE`): some record of X is inside the period in every world the domains allow (t's earliest at
        # least g after f's latest and after the record's latest start; its earliest end at least g after f's latest), so
        # no world holds the absence: the network test could only fail. No check, no step of the pass's meter.
        gr = g - (1 if _DEFECT == 'pairs_refute_overeager' else 0)  # the plant: one unit too eager
        for f, t, key, _ in plan.absences:
            if not all(x[0] in ANCHORS or x[0] in pair for x in (f, t)):
                continue
            fhi, tlo = dom[_var(f, pair)][1], dom[_var(t, pair)][0]
            if tlo - fhi < gr:
                continue
            if any(tlo - dom[e.sv][1] >= gr and dom[end_var(e)][0] - fhi >= gr for e in _period_records(times, key, pair, f, t)):
                return True
        return False

    def holds(a, ea, b, eb):
        key = (a, id(ea), b, id(eb))
        if key not in memo:
            pair = {a: ea, b: eb}
            if _DEFECT == 'absence_pairs_overprune':
                memo[key] = feasible(pair, joint(pair), times).feasible and _absence_certain(pair, plan, times)
            elif _PAIRS_REFUTE and refuted(pair):
                memo[key] = False
            elif not meter.spend():
                memo[key] = True  # unknown: kept
            elif not feasible(pair, joint(pair), times).feasible:
                memo[key] = False
            else:
                n = _absence_feasible(pair, joint(pair), plan, times, meter)
                memo[key] = n == 'stopped' or n is not None
        return memo[key]
    out = dict(domains)
    changed = True
    while changed:
        changed = False
        for a, b in pairs:
            keep_a = [ea for ea in out[a] if any(holds(a, ea, b, eb) for eb in out[b])]
            keep_b = [eb for eb in out[b] if any(holds(a, ea, b, eb) for ea in keep_a)]
            if len(keep_a) < len(out[a]) or len(keep_b) < len(out[b]):
                out[a], out[b], changed = keep_a, keep_b, True
    return out


# D30: the order rule for `first` and `last` steps. Switch, for the tests that show what each fix moves.
_ORDER_RULE = True


def _coupled(plan, s, targets, step_ids):
    """Whether another step can bind an event of step s's concept: an `any` step whose concept such an event
    carries, or a `first` or `last` step whose possible targets include one (its picked event if that is certain,
    else every event that can be its target: D30 review, M1)."""
    concept, records = plan.concepts[s], targets[s].records
    if _ABSENT_COUPLES and any(a[2] in r[_EVENT].concepts for a in plan.absences for r in records):
        return True  # W6: a record of X in the family ties the target's time to the absence's records
    for t in step_ids:
        if t == s:
            continue
        if plan.occurrence[t] == 'any':
            if any(plan.concepts[t] in r[_EVENT].concepts for r in records):
                return True
        elif targets[t] is not None:
            other = targets[t]
            pool = (other.record,) if other.certain else other.possible()
            if any(concept in r[_EVENT].concepts for r in pool):
                return True
    return False


def _reads_end(plan, s, targets):
    """Whether a constraint reads step s's end (a `during` from it, or since W5 an end point or a duration) and its concept
    has an event with an end of its own."""
    return s in plan.during_from and not targets[s].points


def _safe(plan, s, targets, step_ids):
    return targets[s].unlinked and not _reads_end(plan, s, targets) and not _coupled(plan, s, targets, step_ids)


# D31: lever 1, one envelope search in place of D30's two searches where its argument covers the unsafe steps
# (`_envelope_search`). A switch, for the tests and the attribution that show what it moves; as the others here, a
# module global that worker processes never see changed.
_ENVELOPE = True


def _covered(plan, s, targets):
    """Whether the envelope search's argument covers an unsafe step (D31): no event of its concept names a variable
    another event names, and no constraint reads its end unless every such event is a point."""
    return targets[s].unlinked and not _reads_end(plan, s, targets)


def _blocked(plan, s, targets, step_ids, unsafe):
    """The possible targets of step s that another step's candidates in the envelope search's possible phase include,
    and how many steps those are: an `any` step whose concept the target carries, a certain `first` or `last` step
    whose event it is, or an unsafe one among whose possible targets it is (a safe step's candidate is its envelope
    point, an event of no one)."""
    possible, blocked, others = targets[s].possible(), {}, 0
    for t in step_ids:
        if t == s or (plan.occurrence[t] != 'any' and (targets[t] is None or (not targets[t].certain and t not in unsafe))):
            continue
        if plan.occurrence[t] == 'any':
            concept = plan.concepts[t]
            hits = [r for r in possible if concept in r[_EVENT].concepts]
        elif targets[t].certain:
            hits = [r for r in possible if r is targets[t].record]
        else:
            theirs = {id(r) for r in targets[t].possible()}
            hits = [r for r in possible if id(r) in theirs]
        if hits:
            others += 1
            blocked.update((id(r), r) for r in hits)
    return list(blocked.values()), others


def _order_facts(plan, targets, unsafe, step_ids, times):
    """The order facts of the envelope search's possible phase (D31), each true in every choice of times, whatever
    stands for a step (its target's event, its envelope point, or one of its possible targets as itself):
    - for an unsafe step s on concept K, and any other step t: s starts at or before t when t is bound to one of the
      patient's events carrying K (at or after, for `last`): the first K starts at or before every K;
    - for two ordered steps s and u: s starts at or before u when s is `first` and u `last` and some event carries
      both concepts, or both are `first` and every event of u's concept carries s's; s starts at or after u when both
      are `last` and every event of u's concept carries s's.
    A fact is left out where it can never apply (no candidate of t carries K)."""
    out = []
    for s in unsafe:
        concept, first = plan.concepts[s], plan.occurrence[s] == 'first'
        lo, hi = (0, INF) if first else (-INF, 0)
        for t in step_ids:
            if t == s:
                continue
            if plan.occurrence[t] == 'any':
                can = times.concepts_meet(concept, plan.concepts[t])
            elif targets[t] is None or (not targets[t].certain and t not in unsafe):
                can = False
            else:
                pool = (targets[t].record,) if targets[t].certain else targets[t].possible()
                can = any(concept in r[_EVENT].concepts for r in pool)
            if can:
                out.append(OrderFact((s, 's'), (t, 's'), lo, hi, 'order', concept))
    ordered = [s for s in plan.ordered if targets[s] is not None]
    for s in ordered:
        for u in ordered:
            if u == s:
                continue
            ws, wu, ks, ku = plan.occurrence[s], plan.occurrence[u], plan.concepts[s], plan.concepts[u]
            if ws == 'first' and ((wu == 'last' and times.concepts_meet(ks, ku))
                                  or (wu == 'first' and times.concept_within(ku, ks))):
                out.append(OrderFact((s, 's'), (u, 's'), 0, INF, 'order'))
            elif ws == 'last' and wu == 'last' and times.concept_within(ku, ks):
                out.append(OrderFact((u, 's'), (s, 's'), 0, INF, 'order'))
    return out


def _envelope_search(query, times, relaxations, budget, plan, targets, safe, unsafe, uncertain, step_ids):
    """D31, lever 1: `decide_ordered` for unsafe steps the argument covers (`_covered`), in one search. Each unsafe
    step's true target is replaced by a model that every choice of times maps into, so the model over-approximates
    the true semantics: what it rules out is impossible, what holds in every choice of its times holds in every
    true one, and a binding it finds proves nothing.
    - Exact phase: the step is a point of its own over its envelope (the range the true first, or last, start takes),
      as a safe step is. A true choice of times maps to the model by giving the point the target's start, so an
      exact binding here is exact. The envelope is not exact for the step (another step may bind its target), so a
      binding that is not exact here may still be exact truly: nothing is concluded from its absence.
    - Possible phase: the step's candidates are `_Occurrence.split` (a point over part of the envelope, and the
      targets other steps can bind as themselves), with the order facts (`_order_facts`). No binding: none. A
      binding: the set is undecided ('possible'), as D30's searches leave it.
    A stopped search is a stopped search, as before. The possible phase runs first and the exact phase only if it
    found a binding or stopped; the decisions are the same as with the exact phase first, since a true exact binding
    is a true possible one, which the possible phase's model cannot miss. Each phase has the query's search budget.
    The argument, and why no `none` of D30's is lost, is in the decision log (D31) and the profile."""
    wide = dict(safe)
    for s in unsafe:
        wide[s] = targets[s].split(*_blocked(plan, s, targets, step_ids, unsafe))
    # The possible phase first: where it finds nothing (most sets, on the synthetic store), the exact phase is moot.
    # The decisions are those of the exact phase first, since an exact binding implies a possible one.
    facts = _order_facts(plan, targets, unsafe, step_ids, times)
    p = decide(query, times, relaxations, budget, plan, wide, exact=False, facts=facts)
    if not p['possible']['found'] and p['possible']['complete']:
        return p, None
    exact_base = dict(safe)
    exact_base.update({s: [targets[s].synthetic()] for s in unsafe})
    e = decide(query, times, relaxations, budget, plan, exact_base, possible_phase=False)
    if e['exact']['found']:
        return e, None
    # D31, second attempt: the exact phase again, with the order facts that can apply to its candidates, each binding's
    # certainty decided jointly (`_exact_with_facts`). Facts of an unsafe step's own concept on another step on a point
    # never apply here (a point is an event of no one), so they are left out.
    if _EXACT_FACTS:
        here = [c for c in facts if c.concept is None or plan.occurrence[c.y[0]] == 'any'
                or (targets[c.y[0]] is not None and targets[c.y[0]].certain)]
        if here:
            found = _exact_with_facts(times, plan, exact_base, here, budget, step_ids)
            if found['found']:
                return {'forest': p['forest'], 'exact': found}, None
    r = {'forest': p['forest'], 'exact': e['exact'], 'possible': p['possible']}
    return r, (('possible', uncertain) if p['possible']['found'] else None)


# D31, second attempt: the order facts in the exact phase too. A switch, for the tests and the attribution that show
# what it moves; a module global that worker processes never see changed.
_EXACT_FACTS = True


def _certain_jointly(binding, constraints, facts, times):
    """Whether every choice of times that the patient's facts, the points' ranges and the order facts `binding` meets
    allow satisfies every constraint (D31, second attempt). The patient's network is minimal, so the network over the
    binding's variables (`feasible`: their ranges and the distances between linked ones) carries every fact about
    them; the order facts link only those variables, so its shortest paths with the facts added are the exact bounds
    of each difference in the model. A constraint value(y) - value(x) in [lo, hi] is certain when the greatest
    y - x is at most hi and the greatest x - y at most -lo. Unlike the pairwise `certain`, a fact can bear here on a
    pair it does not name, through a third variable."""
    network = feasible(binding, _applying(facts, binding, times), times)
    if not network.feasible:  # no choice of times at all: cannot arise (every true choice maps into the model)
        return False
    for c in constraints:
        x, y = _node(_var(c.x, binding)), _node(_var(c.y, binding))
        if c.hi != INF:
            up = network.bound(y, x)[0]
            if up is None or up > c.hi:
                return False
        if c.lo != -INF:
            down = network.bound(x, y)[0]
            if down is None or -down < c.lo:
                return False
    return True


# W4 (L2): complete bindings of the exact phases with facts (`_exact_with_facts`, `_split_exact`) meet `_refused` before the
# whole test, after the model's bounds and from the `late`-th binding on (`_ModelBounds.late_for`). A switch, for the test
# that shows it changes no answer; a module global that worker processes never see changed.
_SCOPED = True


def _scopes(constraints, facts, step_ids):
    """W4 (L2): the constraints grouped by scope, smallest first: a constraint's scope is the steps it names and every
    step a fact names, in `step_ids` order. A group whose scope is every step is left out (`_refused` would only repeat
    `_certain_jointly`)."""
    named = {t[0] for c in facts for t in (c.x, c.y) if t[0] not in ANCHORS}
    groups = {}
    for c in constraints:
        scope = tuple(s for s in step_ids if s in named or s in (c.x[0], c.y[0]))
        if len(scope) < len(step_ids):
            groups.setdefault(scope, []).append(c)
    return sorted(groups.items(), key=lambda g: len(g[0]))


def _refused(scopes, memo, tag, binding, facts, times):
    """W4 (L2): whether some group of `_scopes` is not certain jointly (`_certain_jointly`) over its scope's part of a
    complete binding; each answer memoised by `tag` (what else the network depends on: the scenario, whose view and
    facts differ), the scope and its steps' events. Exactly when that holds, `_certain_jointly` over the whole binding
    is False for the group, by segment replacement: every fact edge lies inside the scope (every step a fact names is
    in every scope; the constraints are not edges), so the whole network adds to the scope's only variables joined by
    the times' own edges (ranges, linked distances). A path between scope nodes splits into excursions through them,
    each at least the times' distance between its ends, since the times network is closed (`Times._solve` per
    component, with zero; components meet only at zero; a scenario view re-solves its unlinked targets); that
    distance is already in the scope's network (a linked edge, else the two ranges through zero). So feasibility and
    every bound inside the scope are the same. A fact over a step outside a scope would break this. A refusal
    therefore refuses no binding the whole test accepts, and a binding no group refuses goes on to that test
    unchanged."""
    for scope, group in scopes:
        key = (tag, scope, tuple(id(binding[s]) for s in scope))
        ok = memo.get(key)
        if ok is None:
            ok = memo[key] = _certain_jointly({s: binding[s] for s in scope}, group, facts, times)
        if not ok:
            return True
    return False


# W4 (L2): the exact phase with order facts refuses complete bindings by the bounds of one network over every candidate
# at once (`_ModelBounds`), and skips a last step none of whose candidates survives them. A switch, for the test that
# shows it changes no answer; a module global that worker processes never see changed.
_MODEL = True


class _ModelBounds:
    """W4 (L2): bounds that every complete binding's certainty network obeys, for the exact phase with order facts.

    The network M has the time zero, the anchors and the variables of every candidate of every step; the times' own
    distances between each pair (`Times.gap`: the times network is closed, so these are its shortest paths, and its
    ranges are the distances to and from zero); and every fact over every pair of candidates it applies to. Soundness
    needs M to contain every binding's certainty network B (`_certain_jointly`: its variables' ranges and linked
    distances, and the facts it meets), nodes and edges: then each distance of B is at least M's. An edge M has and no
    B has only makes M refute less; an edge some B has and M lacks would make M refute wrongly. It also needs M's
    matrix to be exactly its shortest paths: a matrix above them would refute wrongly. Where M is feasible, a
    constraint whose bound in M already exceeds the constraint's is certain in no binding: the binding is refused, as
    `_certain_jointly` refuses it. Nothing is concluded where M is not feasible, and a binding M does not refuse meets
    the whole test as before.

    The facts' edges are added by head: every edge into one variable at once, then the paths through it, which is
    the shortest paths of the network with them when the network before is closed (a shortest path enters the head
    once). The model is built only after `late` complete bindings have been tested (at least `LATE`, more for more
    variables: a build costs about as much as n * n / 128 tests, so that a search that ends early pays nothing for
    it); not at all when the facts have more than `HEADS` heads, when the candidates have more than `MAX_VARIABLES`
    variables, or when its n * n cells exceed what is left of `cells`, a budget shared by one search's models (a
    target split's scenarios each have one) and starting at `CELLS`."""

    HEADS = 4
    LATE = 8
    MAX_VARIABLES = 512
    CELLS = 1 << 20

    def __init__(self, times, step_ids, domains, constraints, facts, cells=None):
        self.times, self.step_ids, self.domains, self.facts = times, step_ids, domains, facts
        self.constraints = [c for c in constraints if c.hi != INF or c.lo != -INF]
        self.index, self.distance, self.tested, self.passing = None, None, 0, {}
        self.cells = [self.CELLS] if cells is None else cells
        self.size = len({v for s in step_ids for e in domains[s] for v in (e.sv, e.fv)})
        self.late = self.late_for(self.size)

    @classmethod
    def late_for(cls, size):
        """The complete bindings tested before a model of `size` variables is built, and before `_refused` is asked."""
        return max(cls.LATE, size ** 2 // 128)

    def _build(self):
        times = self.times
        nodes = sorted({v for s in self.step_ids for e in self.domains[s] for v in (e.sv, e.fv)})
        nodes += [('anchor', a) for a in ANCHORS]
        n = len(nodes) + 1
        if self.size > self.MAX_VARIABLES or n * n > self.cells[0]:
            return False
        self.cells[0] -= n * n
        index = {v: k + 1 for k, v in enumerate(nodes)}  # 0 is the time zero
        # d[i][j] bounds value(j) - value(i): `Times.gap`, the latest of j less the earliest of i unless the two are
        # linked; 0 on the diagonal; row and column 0 the ranges.
        his = [0] + [times.dom[v][1] for v in nodes]
        los = [0] + [times.dom[v][0] for v in nodes]
        d = [[h - lo for h in his] for lo in los]
        components = {}
        for v, k in index.items():
            if times.component[v] in times.distance:  # linked to the others of its component (`Times.linked`)
                components.setdefault(times.component[v], []).append((v, k))
        for members in components.values():
            for u, i in members:
                for v, j in members:
                    d[i][j] = times.gap(u, v)
        for k in range(n):
            d[k][k] = 0
        heads = {}
        for c in self.facts:
            for ex in self.domains[c.x[0]]:
                x = index[_var(c.x, {c.x[0]: ex})]
                for ey in self.domains[c.y[0]]:
                    if not c.applies_to(ey, times):
                        continue
                    y = index[_var(c.y, {c.y[0]: ey})]
                    if c.hi != INF:
                        heads.setdefault(y, []).append((x, c.hi))
                    if c.lo != -INF:
                        heads.setdefault(x, []).append((y, -c.lo))
        if len(heads) > self.HEADS:
            return False
        for h, arcs in heads.items():
            column = [min([row[h]] + [row[t] + w for t, w in arcs]) for row in d]
            for i in range(n):
                d[i][h] = column[i]
            if d[h][h] < 0:
                return False
            dh = d[h]
            for i in range(n):
                dih = d[i][h]
                if dih != INF:
                    d[i] = [a if a <= dih + b else dih + b for a, b in zip(d[i], dh)]
        if any(d[k][k] < 0 for k in range(n)):
            return False
        self.index, self.distance = index, d
        return True

    def _ready(self):
        if self.distance is None and self.index is None:
            self.tested += 1
            if self.tested < self.late:
                return False
            if not self._build():
                self.index = False
                return False
        return self.distance is not None

    def _exceeds(self, c, binding):
        i, j = self.index[_var(c.x, binding)], self.index[_var(c.y, binding)]
        return (c.hi != INF and self.distance[i][j] > c.hi) or (c.lo != -INF and self.distance[j][i] > -c.lo)

    def refutes(self, binding):
        """Whether the model shows the complete binding certain in no choice of its times (`_certain_jointly` False)."""
        return self._ready() and any(self._exceeds(c, binding) for c in self.constraints)

    def survivors(self, binding, step, candidates):
        """The positions of the `candidates` of `step` (the search's last step; `binding` binds every other step) that
        `refutes` leaves, or None before the model is built. The constraints not naming `step` are read once; those
        naming it give the candidates they leave, memoised by the event of the other step they name."""
        if self.distance is None:
            return None
        if any(self._exceeds(c, binding) for c in self.constraints if step not in (c.x[0], c.y[0])):
            return frozenset()
        alive = frozenset(range(len(candidates)))
        for k, c in enumerate(self.constraints):
            if step not in (c.x[0], c.y[0]):
                continue
            other = c.y[0] if c.x[0] == step else c.x[0]
            key = (k, id(binding[other]) if other in binding else None)
            left = self.passing.get(key)
            if left is None:
                left = self.passing[key] = frozenset(
                    i for i, e in enumerate(candidates) if not self._exceeds(c, {**binding, step: e}))
            alive &= left
            if not alive:
                break
        return alive


def _exact_with_facts(times, plan, base, facts, budget, step_ids):
    """The exact phase of the envelope search with order facts (D31, second attempt): the first binding of `base`
    (each covered unsafe step on its envelope point, safe ones on theirs) whose every constraint is certain over the
    choices of times the patient's facts, the points and the order facts it meets allow (`_certain_jointly`). Every
    true choice of times maps into those choices (the point takes the true target's start, and every fact holds
    there), so such a binding holds in every true choice: `exact` is sound. Pruning keeps every binding that can be
    certain: a certain binding holds in some allowed choice (the allowed choices are never empty), so it passes the
    pairwise plausibility tests with the facts (`_fact_arcs`) and every prefix is jointly feasible with them. The
    search has the query's budget; a stopped search concludes nothing."""
    constraints = plan.constraints
    domains = plan.domains({s: base[s] if s in base else plan.candidates(s, times) for s in step_ids}, plausible, times)
    if not all(domains.values()) or not _arc_consistency(domains, _fact_arcs(plan, facts), times):
        return {'found': False, 'complete': True, 'method': 'arc_consistency_with_order_facts'}
    domains = {s: [r[_EVENT] for r in domains[s]] for s in step_ids}
    n = len(step_ids)
    # W4 (L2): a complete binding first meets the model's bounds (`_ModelBounds`) and, from the `late`-th one on (as the
    # model is built), `_refused`; then its certainty, then its feasibility with the constraints: each refusal is one
    # the test as it stood gives (both must hold).
    scopes, memo, tested = _scopes(constraints, facts, step_ids), {}, [0]
    model = _ModelBounds(times, step_ids, domains, constraints, facts) if _MODEL else None
    late = _ModelBounds.late_for(len({v for s in step_ids for e in domains[s] for v in (e.sv, e.fv)}))
    def accept(b):
        if len(b) < n:
            return feasible(b, constraints + _applying(facts, b, times), times).feasible
        tested[0] += 1
        if model is not None and model.refutes(b):
            return False
        if _SCOPED and tested[0] >= late and _refused(scopes, memo, None, b, facts, times):
            return False
        if not _certain_jointly(b, constraints, facts, times):
            return False
        if plan.absences and not _absence_certain(b, plan, times, facts):  # W6: with the order facts that apply
            return False
        return feasible(b, constraints + _applying(facts, b, times), times).feasible
    meter = _meter(budget, lambda: _hull_refutes(step_ids, domains, constraints, facts, times))
    order = sorted(step_ids, key=lambda s: len(domains[s]))
    found = _backtrack(order, domains, accept, meter, None if model is None else model.survivors)
    out = {'found': found is not None, 'complete': found is not None or meter.steps <= meter.limit,
           'method': 'bounded_backtracking_with_order_facts', 'search_steps': meter.steps}
    if getattr(meter, 'refuted', False):
        out['hull_refuted'] = True
    if found is not None:
        out['binding'] = found
    return out


# D35: the target split, a third stage of `decide_ordered` for the sets D30 and D31 leave undecided. A switch, for the
# tests and the movement fixture that show what it moves; as the others here, a module global that worker processes
# never see changed. `SPLIT_LIMIT` is the gate's K, fixed by the calibration in the decision log (D35).
_SPLIT = True
SPLIT_LIMIT = 64


def _split_delta(which, t, y):
    """0 when target t wins a tie with y in the profile's order (for `first`: (start range, end range, id), the least
    wins; for `last`: (latest start, earliest start, end range, id), the greatest wins), else 1: in a choice of times
    t is the target exactly when every other event y of its family starts at least this much after t (before, for
    `last`)."""
    if which == 'first':
        return 0 if (t.s, t.f, t.id) < (y.s, y.f, y.id) else 1
    return 0 if last_key(y) < last_key(t) else 1


def _split_bounds(which, target, family):
    """(lo, hi): the bounds on the start of `target` (a record) that the other events of its family give it as the
    step's target, each of them eliminated (D35): for `first`, start <= hi(y) - delta for every other y; for `last`,
    start >= lo(y) + delta. hi(y) and lo(y) are y's tightened start range (`Times.dom`, which reflects its own end), and
    the family is unlinked, so each bound is exactly what eliminating y leaves on the target."""
    t = target[_EVENT]
    lo, hi = -INF, INF
    for r in family:
        if r is target:
            continue
        d = _split_delta(which, t, r[_EVENT])
        if which == 'first':
            hi = min(hi, r[_SHI] - d)
        else:
            lo = max(lo, r[_SLO] + d)
    return lo, hi


def _split_record(view, s, target, occurrence):
    """The candidate record of split step s in one scenario: its target's record over the scenario's view (the target's
    own start and end variables, with the narrowed ranges)."""
    return _view_record(view, target)


def _view_record(view, record):
    """A kernel record over a view's ranges: the same event and keys (a view keeps the patient's components)."""
    e, dom = record[_EVENT], view.dom
    return (*dom[e.sv], *dom[e.fv], record[_KEYS], e)


def _scenario_view(times, ranges):
    """The patient's times in one scenario (D35): a copy whose split targets' starts lie in `ranges` ({event: (lo, hi)},
    each an unlinked event's narrowed start), each target's end re-solved from its start in its own two-variable
    component. Every other variable, component and distance is the patient's own: the targets are unlinked, so a bound
    on one of them changes nothing else. Kernel records are rebuilt from the copy's ranges; ordered steps are given
    their records by the caller."""
    view = object.__new__(Times)
    view.__dict__.update(times.__dict__)
    view.dom, view.distance = dict(times.dom), dict(times.distance)
    view._records, view._by_concept = None, {}
    for e, (lo, hi) in ranges.items():
        root = times.component[e.sv]
        if e.sv == e.fv or root not in times.distance:
            view.dom[e.sv] = (lo, hi)
            continue
        index, _ = times.distance[root]
        members = sorted(index, key=index.get)
        bounds = {v: times.dom[v] for v in members}
        bounds[e.sv] = (lo, hi)
        view._solve(root, members, bounds, [(e.sv, e.fv)], {(e.sv, e.fv)} if e.proper else ())
    return view


def _split_scenarios(plan, targets, split):
    """The scenarios of the split steps that are feasible (D35's Σ*), in candidate order, each as (targets, ranges,
    facts): the target record of each split step; the narrowed start range of each target event (the unary bounds of
    its family's other events, then tightened by the facts between targets); and the fixed facts between split steps:
    - a target in another split step's family keeps its variable: value(u) - value(s) >= delta (s `first`), or
      value(s) - value(u) >= delta (s `last`), on their starts;
    - an event in a `first` family (target T_u) and a `last` one (target T_v), the target of neither, eliminated:
      value(v) - value(u) >= delta_u + delta_v.
    Feasibility is that of the targets' starts under these (the families are unlinked, so each target's own start
    range carries its end), decided by shortest paths over them."""
    pools = [targets[s].possible() for s in split]
    which = {s: plan.occurrence[s] for s in split}
    family = {s: targets[s].records for s in split}
    members = {s: {id(r) for r in family[s]} for s in split}
    out = []
    for combo in _product(pools):
        chosen = dict(zip(split, combo))
        nodes = {}
        for s in split:
            nodes.setdefault(id(chosen[s]), chosen[s])
        bound = {k: (r[_SLO], r[_SHI]) for k, r in nodes.items()}
        for s in split:
            lo, hi = _split_bounds(which[s], chosen[s], family[s])
            a, b = bound[id(chosen[s])]
            bound[id(chosen[s])] = (max(a, lo), min(b, hi))
        facts, edges = [], []  # edges: (u, v, w) for value(v) - value(u) >= w, between target nodes
        for s in split:
            ts = chosen[s]
            for u in split:
                tu = chosen[u]
                if u == s or tu is ts or id(tu) not in members[s]:
                    continue
                d = _split_delta(which[s], ts[_EVENT], tu[_EVENT])
                if which[s] == 'first':
                    facts.append(OrderFact((s, 's'), (u, 's'), d, INF, 'split'))
                    edges.append((id(ts), id(tu), d))
                else:
                    facts.append(OrderFact((s, 's'), (u, 's'), -INF, -d, 'split'))
                    edges.append((id(tu), id(ts), d))
        ok = True
        for u in split:
            if which[u] != 'first':
                continue
            for v in split:
                if which[v] != 'last':
                    continue
                tu, tv = chosen[u], chosen[v]
                w = None
                for r in family[u]:
                    if r is tu or r is tv or id(r) not in members[v]:
                        continue
                    x = _split_delta('first', tu[_EVENT], r[_EVENT]) + _split_delta('last', tv[_EVENT], r[_EVENT])
                    w = x if w is None else max(w, x)
                if w is None:
                    continue
                if tu is tv:
                    ok = ok and w <= 0
                    continue
                facts.append(OrderFact((u, 's'), (v, 's'), w, INF, 'split'))
                edges.append((id(tu), id(tv), w))
        if not ok:
            continue
        ranges = _target_ranges(bound, edges)
        if ranges is None:
            continue
        out.append(({s: chosen[s] for s in split}, {nodes[k][_EVENT]: ranges[k] for k in nodes}, facts))
    return out


def _product(pools):
    if not pools:
        yield ()
        return
    for head in pools[0]:
        for rest in _product(pools[1:]):
            yield (head, *rest)


def _target_ranges(bound, edges):
    """The tightest start range of each target under its unary bounds and the edges (value(v) - value(u) >= w), or None
    when they leave no time: shortest paths over the targets and a zero node."""
    keys = list(bound)
    n = len(keys) + 1
    at = {k: i + 1 for i, k in enumerate(keys)}
    d = [[0 if i == j else INF for j in range(n)] for i in range(n)]
    for k, (lo, hi) in bound.items():
        if lo > hi:
            return None
        d[0][at[k]] = min(d[0][at[k]], hi)    # value(k) - zero <= hi
        d[at[k]][0] = min(d[at[k]][0], -lo)   # zero - value(k) <= -lo
    for u, v, w in edges:
        d[at[v]][at[u]] = min(d[at[v]][at[u]], -w)  # value(u) - value(v) <= -w
    for k in range(n):
        dk = d[k]
        for i in range(n):
            dik = d[i][k]
            if dik != INF:
                d[i] = [a if a <= dik + b else dik + b for a, b in zip(d[i], dk)]
    if any(d[i][i] < 0 for i in range(n)):
        return None
    return {k: (-d[at[k]][0], d[0][at[k]]) for k in keys}


def _split_facts(plan, targets, split, chosen, step_ids):
    """The conditional facts of one scenario between a split step s (target T, family F) and another step t that can
    bind an event of F other than T (D35): an `any` step whose concept such an event carries, or a certain `first` or
    `last` step whose event it is. value(t) - value(s) >= delta(T, y) (s `first`), or value(s) - value(t) >= delta(T, y)
    (s `last`), when t is bound to y, grouped by delta. A safe step outside the split binds no such event."""
    out = []
    for s in split:
        which, ts = plan.occurrence[s], chosen[s]
        for t in step_ids:
            if t in split or t == s:
                continue
            if plan.occurrence[t] == 'any':
                concept = plan.concepts[t]
                pool = [r for r in targets[s].records if r is not ts and concept in r[_EVENT].concepts]
            elif targets[t] is not None and targets[t].certain:
                pool = [r for r in targets[s].records if r is not ts and r is targets[t].record]
            else:
                continue
            groups = {}
            for r in pool:
                groups.setdefault(_split_delta(which, ts[_EVENT], r[_EVENT]), set()).add(r[_EVENT].id)
            for d, ids in sorted(groups.items()):
                lo, hi = (d, INF) if which == 'first' else (-INF, -d)
                out.append(TargetFact((s, 's'), (t, 's'), lo, hi, 'split', None, frozenset(ids)))
    return out


def _target_split(query, times, relaxations, budget, plan, targets, safe, unsafe, uncertain, step_ids):
    """D35: decide a set D30 or D31 left undecided exactly, by splitting over the possible targets of its uncertain
    steps, or return None (the undecided result stands).

    In a choice of times the target of a `first` step is T exactly when every other event y of its family starts at
    least delta(T, y) after T (`_split_delta`; before T, for `last`): difference constraints. A scenario gives each split
    step one possible target; the choices of times whose targets are that scenario form a simple temporal network, the
    scenarios partition the choices of times, and in a scenario each split step reads its own target's start and end.
    The split steps are the unsafe ones, closed under sharing an event of their families with an uncertain step; the
    gate asks that their families name no shared variable and that the product of their possible targets is at most
    `SPLIT_LIMIT`. Every unbound event of a split family is eliminated exactly (`_split_bounds`, the pair facts of
    `_split_scenarios`); a bound one keeps its variable, with a conditional fact (`_split_facts`). Then:
    - possible phase: per feasible scenario, in order, `decide` without its exact phase, each split step on its target
      over the scenario's view (`_scenario_view`), with the facts; the scenarios share the query's search budget. The
      first binding found holds in some choice of times;
    - exact phase, if a binding was found: one search over the other steps, a binding accepted only if every constraint
      is certain in every feasible scenario (`_split_exact`);
    - none, if every scenario's search completed empty. A stopped possible phase decides nothing (None).
    The argument is in the decision log (D35) and the profile."""
    split = [s for s in uncertain if s in unsafe]
    family = {s: {id(r) for r in targets[s].records} for s in uncertain}
    grew = True
    while grew:
        grew = False
        for s in uncertain:
            if s not in split and any(not family[s].isdisjoint(family[t]) for t in split):
                split.append(s)
                grew = True
    split = [s for s in uncertain if s in split]
    if not all(targets[s].unlinked for s in split):
        return None
    if _ABSENCE_SPLIT_GATE and plan.absences and any(a[2] in r[_EVENT].concepts for a in plan.absences
                                                     for s in split for r in targets[s].records):
        return None  # W6: a split family holds a record of X; its view would not carry the records' order
    if math.prod(len(targets[s].possible()) for s in split) > SPLIT_LIMIT:
        return None
    scenarios = []
    for chosen, ranges, fixed in _split_scenarios(plan, targets, split):
        view = _scenario_view(times, ranges)
        override = {s: v for s, v in safe.items() if s not in split}
        for s in split:
            override[s] = [_split_record(view, s, chosen[s], targets[s])]
        for t in plan.ordered:
            if t not in override and targets[t] is not None:
                override[t] = [_view_record(view, targets[t].record)]
        scenarios.append((chosen, view, override, fixed + _split_facts(plan, targets, split, chosen, step_ids)))
    remaining, found = budget, None
    for chosen, view, override, facts in scenarios:
        p = decide(query, view, relaxations, remaining, plan, override, exact=False, facts=facts)
        if p['possible']['found']:
            found = p
            break
        if not p['possible']['complete']:
            return None
        remaining -= p['possible'].get('search_steps', 0)
    result = {'forest': plan.forest}
    if found is None:
        result['exact'] = {'found': False, 'complete': True, 'method': 'target_split'}
        result['possible'] = {'found': False, 'complete': True, 'method': 'target_split'}
        return result
    exact = _split_exact(times, plan, budget, step_ids, split, safe, targets, scenarios)
    if exact['found']:
        result['exact'] = exact
        return result
    result['exact'] = exact
    result['possible'] = {'found': True, 'complete': True, 'method': 'target_split_' + found['possible']['method'],
                          'binding': found['possible']['binding'], 'witness': found['possible']['witness']}
    return result


def _split_exact(times, plan, budget, step_ids, split, safe, targets, scenarios):
    """The target split's exact phase (D35): the first binding of the steps outside the split (`any` steps on their
    candidates, safe ones on their envelope points, certain ones on their events) under which every constraint is
    certain in every feasible scenario (`_certain_jointly` over the scenario's view and facts, each split step on its
    target). A constraint among those steps reads the same variables in every scenario, and the scenarios' choices of
    times are all the patient's, so it is certain in every scenario exactly when it is certain over the patient: unary
    and pairwise certainty prune exactly. The search has the query's budget; a split step's binding names its picked
    event."""
    rest = [s for s in step_ids if s not in split]
    base = {}
    for s in rest:
        if s in safe:
            base[s] = safe[s]
        else:
            base[s] = plan.candidates(s, times)
    domains = plan.domains(base, certain, times)
    constraints = plan.constraints
    picked = {s: targets[s].record[_EVENT] for s in split}
    if not all(domains.values()) or not _arc_consistency(
            domains, [a for a in plan.arcs[certain] if a.a in base and a.b in base], times):
        return {'found': False, 'complete': True, 'method': 'target_split_exact'}
    domains = {s: [r[_EVENT] for r in domains[s]] for s in rest}
    n = len(rest)

    # W4 (L2): per scenario, the model's bounds (`_ModelBounds`, each split step on its target) and, from the `late`-th
    # complete binding on, `_refused` first.
    scopes = [_scopes(constraints, facts, step_ids) for _, _, _, facts in scenarios]
    memo, tested = {}, [0] * len(scenarios)
    points = [{s: override[s][0][_EVENT] for s in split} for _, _, override, _ in scenarios]
    cells = [_ModelBounds.CELLS]  # one budget for the scenarios' models
    models = [_ModelBounds(view, step_ids, {**domains, **{s: [e] for s, e in points[k].items()}}, constraints, facts,
                           cells) for k, (_, view, _, facts) in enumerate(scenarios)] if _MODEL else []

    variables = {v for s in rest for e in domains[s] for v in (e.sv, e.fv)}
    late = [_ModelBounds.late_for(len(variables | {v for e in p.values() for v in (e.sv, e.fv)})) for p in points]

    def every(b):
        for k, (chosen, view, override, facts) in enumerate(scenarios):
            full = {**b, **points[k]}
            tested[k] += 1
            if models and models[k].refutes(full):
                return False
            if _SCOPED and tested[k] >= late[k] and _refused(scopes[k], memo, k, full, facts, view):
                return False
            if not _certain_jointly(full, constraints, facts, view):
                return False
            if plan.absences and not _absence_certain(full, plan, view, facts):  # W6: in every kept scenario
                return False
        return True

    def survivors(b, step, candidates):
        """The last step's candidates no scenario's model refutes (`every` refuses the others), or None before any is
        built."""
        alive = None
        for k, model in enumerate(models):
            left = model.survivors({**b, **points[k]}, step, candidates)
            if left is not None:
                alive = left if alive is None else alive & left
            if alive is not None and not alive:
                break
        return alive

    def accept(b):
        if not all(certain(c, b, times) for c in constraints if all(t[0] in ANCHORS or t[0] in b for t in (c.x, c.y))):
            return False
        return len(b) < n or every(b)
    meter = Budget(budget)
    if n:
        found = _backtrack(sorted(rest, key=lambda s: len(domains[s])), domains, accept, meter,
                           survivors if models else None)
    else:
        found = {} if every({}) else None
    out = {'found': found is not None, 'complete': found is not None or meter.steps <= meter.limit,
           'method': 'target_split_exact', 'search_steps': meter.steps}
    if found is not None:
        out['binding'] = {s: (found[s] if s in found else picked[s]) for s in step_ids}
    return out


def decide_ordered(query, times, relaxations, budget, plan=None):
    """`decide`, made sound for `first` and `last` steps whose target the patient's facts leave uncertain (D30).

    Returns (decision, undecided). `undecided` is None when the decision stands, else (kind, steps): kind is
    the certainty a binding reached ('exact' or 'possible', reported beside an unresolved status) or 'none'
    (no binding was found, but one may exist), and steps lists the uncertain `first` or `last` steps.

    A step's target is *certain* when no other event of its concept can start before it (after it, for
    `last`); then the step binds that event and nothing changes. An uncertain step is *safe* when its
    concept's events name no shared variable, no constraint reads the step's end (a `during` from it, an end point or a
    duration) unless
    every such event is a point, and no other step can bind one of those events. A safe step's time is then
    the true first (last) start, which ranges exactly over the envelope (`_Occurrence`), independently of
    every other step: the step is decided on a point ranging over the envelope, and exact, possible and none
    are all sound. Otherwise the true target may be another event, with another end, or an event another step
    binds, so:
    - where every unsafe step is covered (`_covered`: no shared variable among its events, and no end read unless
      they are points), one envelope search decides it (D31, `_envelope_search`): exact and none are sound by
      over-approximation, and a binding found leaves the set undecided ('possible');
    - otherwise (D30) a binding found on the picked event proves nothing either way: undecided, with the binding
      beside it; and when none is found the search is repeated with every event that can be first (last) as the
      step's candidates, a superset of the true targets, so a none there is sound; anything else is undecided.
    A set either path leaves undecided (not a stopped search) goes to the target split (D35, `_target_split`), which
    decides it exactly where its gate admits it and its searches complete; otherwise the undecided result stands."""
    step_ids = [s['id'] for s in query['steps']]
    plan = plan or _Plan(query, relaxations)
    if not plan.ordered or not _ORDER_RULE:
        return decide(query, times, relaxations, budget, plan), None
    targets = {s: times.occurrence(plan.concepts[s], plan.occurrence[s]) for s in plan.ordered}
    uncertain = [s for s in plan.ordered if targets[s] is not None and not targets[s].certain]
    if not uncertain:
        return decide(query, times, relaxations, budget, plan), None
    safe, unsafe = {}, []
    for s in uncertain:
        if _safe(plan, s, targets, step_ids):
            safe[s] = [targets[s].synthetic()]
        else:
            unsafe.append(s)

    def undecided(r, why):
        # D35: a set left undecided goes to the target split, which decides it where its gate admits it and its searches
        # complete; otherwise the undecided result stands.
        if _SPLIT:
            split = _target_split(query, times, relaxations, budget, plan, targets, safe, unsafe, uncertain, step_ids)
            if split is not None:
                return split, None
        return r, why

    if unsafe and _ENVELOPE and all(_covered(plan, s, targets) for s in unsafe):
        r, why = _envelope_search(query, times, relaxations, budget, plan, targets, safe, unsafe, uncertain, step_ids)
        return (r, None) if why is None else undecided(r, why)
    r = decide(query, times, relaxations, budget, plan, safe)
    if not unsafe:
        return r, None
    if r['exact']['found']:
        return undecided(r, ('exact', uncertain))
    if r['possible']['found']:
        return undecided(r, ('possible', uncertain))
    if not r['possible']['complete']:
        return r, None  # a stopped search: unresolved already
    wide = dict(safe)
    wide.update({s: targets[s].possible() for s in unsafe})
    # Only whether any binding exists matters here, so the exact phase is skipped (D30 review, lever 3).
    again = decide(query, times, relaxations, budget, plan, wide, exact=not _LEVERS)
    if again['exact']['found'] or again['possible']['found'] or not again['possible']['complete']:
        return undecided(r, ('none', uncertain))
    return r, None


def relaxation_sets(query):
    """Every declared relaxation set within the budget, at most one per target, cheapest first."""
    options = query.get('relaxations', [])
    limit = _cost(query.get('budget', 0))
    target = lambda x: (x['kind'], x.get('step') or x.get('relation'))
    sets = []
    for k in range(1, len(options) + 1):
        for chosen in combinations(options, k):
            if len({target(x) for x in chosen}) < k:
                continue
            cost = sum((_cost(x['cost']) for x in chosen), Fraction(0))
            if cost <= limit:
                sets.append((cost, k, tuple(x['id'] for x in chosen), chosen))
    return [(cost, chosen) for cost, _, _, chosen in sorted(sets, key=lambda s: s[:3])]


def _binding_ids(binding):
    return {s: e.id for s, e in sorted(binding.items())}


def match(query, patient):
    """One patient's result. Statuses: exact, possible, relaxed, unresolved, none, excluded."""
    return match_prepared(PreparedQuery(query), patient)


def live_prepared(pq, times):
    """W6 (S5 i, N1): `pq` without the absences that read no end and whose X has no record in this patient (each holds in
    every world), so the patient takes exactly its twin's path. Every path that decides a patient from a PreparedQuery
    calls it: `match_prepared` and the store's `_coupled_match` (D32), which bypasses `match_prepared`."""
    if not (_DROP_DEAD and pq.absent):
        return pq
    dead = frozenset(r['id'] for r in absences(pq.query) if 'end' not in (r.get('from_point'), r.get('to_point'))
                     and not times.candidate_records(concept_key(r['concept']))
                     and not (_W17_DEFECT == 'negative_counted_as_x'
                              and times.candidate_records(negative_key(concept_key(r['concept'])))))
    return pq.without(dead) if dead else pq


def match_prepared(pq, patient, trusted=False):
    """`match` for a `PreparedQuery`; `trusted` skips the patient record's checks (see `patient_times`).

    W4: with alternatives, an untrusted record is checked first (a malformed patient is refused by the same code with and
    without them), and the record is matched with each event carrying an alternative also carrying its name. W5: likewise
    for a public query that reads an end, each event with an end of its own that carries an end-read step's base also
    carrying its `with-end:` name (`with_ended`), after the alternatives' names."""
    query = pq.query
    # W17: negative records carry their `documented-absent:` names; a patient without one is the same object. Untrusted, the
    # records are checked too. Trusted (the store's calls), the rename still runs for a request with a negative step (the
    # gate), so negative rows a store loads can never bind a positive step; a request without one skips it, at no cost.
    if not trusted or (pq.negative and _W17_DEFECT != 'negatives_not_renamed'):
        given = patient
        patient = with_polarity(patient, strict=not trusted and pq.negative and _W17_DEFECT != 'prefix_ungated')
        if not trusted and (patient is not given or pq.negative) and _W17_DEFECT != 'prefix_ungated':
            # a positive step (or widening, or absence) named `documented-absent:` over negative records would bind them
            require(pq.negative or not any(c.startswith(NEGATIVE_PREFIX) for c in _query_concepts(query)),
                    'RESERVED_CONCEPT_PREFIX')
    if pq.alternatives:
        if not trusted:
            validate_patient(patient)
        patient, trusted = with_alternatives(pq.alternatives, patient), True
    if pq.ended:
        if not trusted:
            validate_patient(patient)
        patient, trusted = with_ended(pq.ended, patient), True
    times = patient_times(patient, trusted)
    pq = live_prepared(pq, times)  # W6: the absences that hold in every world for this patient are dropped
    query = pq.query
    pid, window = patient['patient_id'], patient.get('window')
    if window is None:
        return {'patient_id': pid, 'status': 'excluded', 'reason': 'NO_INDEX_WINDOW'}
    budget = pq.budget
    first, undecided = decide_ordered(query, times, (), budget, pq.plan())
    if undecided is not None and undecided[0] != 'none':
        # D30: a binding on a first or last step whose target is uncertain is reported beside the status.
        kind = undecided[0]
        return {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN',
                'uncertain_steps': undecided[1],
                'unverified_match': {'certainty': kind, 'binding': _binding_ids(first[kind]['binding']),
                                     'method': first[kind]['method']}, 'complete': False}
    if first['exact']['found']:
        return {'patient_id': pid, 'status': 'exact', 'binding': _binding_ids(first['exact']['binding']),
                'method': first['exact']['method'], 'complete': True}
    if first['possible']['found']:
        out = {'patient_id': pid, 'status': 'possible', 'binding': _binding_ids(first['possible']['binding']),
               'witness': dict(sorted(first['possible']['witness'].items())), 'method': first['possible']['method'],
               'complete': first['exact']['complete']}
        if not first['exact']['complete']:
            out['note'] = 'EXACT_SEARCH_STOPPED'
        return out
    # A stopped unrelaxed search ruled nothing out: unresolved, whatever a relaxation finds. So does one whose
    # first or last target is uncertain (D30).
    stopped = not first['possible']['complete']
    unsure = undecided[1] if undecided is not None else None
    def unresolved(**extra):
        if stopped:
            return {'patient_id': pid, 'status': 'unresolved', 'reason': 'SEARCH_BUDGET_EXHAUSTED', **extra,
                    'complete': False}
        return {'patient_id': pid, 'status': 'unresolved', 'reason': 'OCCURRENCE_ORDER_UNCERTAIN',
                'uncertain_steps': unsure, **extra, 'complete': False}
    skipped = order_skipped = False
    for cost, chosen in pq.sets:
        r, open_ = decide_ordered(query, times, chosen, budget, pq.plan(chosen))
        if open_ is not None:
            order_skipped = True  # this set's answer is undecided: like a stopped search, it rules nothing out
            continue
        winner = 'exact' if r['exact']['found'] else 'possible' if r['possible']['found'] else None
        if winner is None:
            skipped = skipped or not r['possible']['complete']
            continue
        relaxed = {'relaxations': [x['id'] for x in chosen], 'cost': decimal_text(cost), 'certainty': winner,
                   'binding': _binding_ids(r[winner]['binding']), 'method': r[winner]['method']}
        if stopped or unsure is not None:
            return unresolved(relaxed_match=relaxed)
        out = {'patient_id': pid, 'status': 'relaxed', **relaxed,
               'complete': not skipped and not order_skipped and (winner == 'exact' or r['exact']['complete'])}
        if skipped:
            out['note'] = 'CHEAPER_RELAXATION_SEARCH_STOPPED'
        elif order_skipped:
            out['note'] = 'CHEAPER_RELAXATION_ORDER_UNCERTAIN'
        return out
    if stopped or unsure is not None:
        return unresolved()
    out = {'patient_id': pid, 'status': 'none', 'complete': not skipped and not order_skipped}
    if skipped:
        out['note'] = 'RELAXATION_SEARCH_STOPPED'
    elif order_skipped:
        out['note'] = 'RELAXATION_ORDER_UNCERTAIN'
    return out


def with_alternatives(alternatives, patient):
    """The patient with each event that carries any alternative of a name ({name: alternatives}) also carrying the name, the
    names in sorted order; events without one are the same objects. An event already carrying a name is refused
    (`ALTERNATIVES_NAME_COLLISION`): a name would then stand for something other than its alternatives."""
    names = sorted(alternatives.items())
    events = []
    for e in patient.get('events', []):
        cs = e['concepts']
        require(not any(name in cs for name, _ in names), 'ALTERNATIVES_NAME_COLLISION')
        extra = [name for name, alts in names if not alts.isdisjoint(cs)]
        events.append({**e, 'concepts': [*cs, *extra]} if extra else e)
    return {**patient, 'events': events}


def with_ended(ended, patient):
    """W5: the patient with each event that has an end of its own (an `end` field) and carries the base of a with-end name
    ({name: base key}) also carrying the name, in sorted order; other events are the same objects. An event already carrying
    a with-end name is refused (`ENDED_NAME_COLLISION`): a point would otherwise bind an end-read step by naming it."""
    names = sorted(ended.items())
    events = []
    for e in patient.get('events', []):
        cs = e['concepts']
        require(not any(name in cs for name, _ in names), 'ENDED_NAME_COLLISION')
        extra = [name for name, base in names if 'end' in e and base in cs]
        events.append({**e, 'concepts': [*cs, *extra]} if extra else e)
    return {**patient, 'events': events}


def run(query, patients):
    pq = PreparedQuery(query)
    return {'profile': PROFILE_ID, 'results': [match_prepared(pq, p) for p in patients]}


def main(argv=None):
    """`python -m patterns.trajectory_graph QUERY.json PATIENTS.json` prints the results."""
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 2:
        print(main.__doc__, file=sys.stderr)
        return 2
    with open(argv[0]) as q, open(argv[1]) as p:
        print(json.dumps(run(json.load(q), json.load(p)), indent=2, sort_keys=True))
    return 0


if __name__ == '__main__':
    sys.exit(main())
