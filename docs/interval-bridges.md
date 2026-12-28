# Bridges from the interval profiles to the query surface

**Profile:** `interval-bridge-1.0` · **Code:** [`patterns/interval_bridge.py`](../patterns/interval_bridge.py) · **Tests:** `python -m unittest patterns.test_interval_bridge` · Roadmap W10, issue [T1](issues.md#t1-the-four-profiles-are-not-unified-addressed)

The project has one query surface: the served request form ([query-surface.md](query-surface.md)), whose `query` key is a
`trajectory-graph-1.0` query. This page describes how a query of the two older interval profiles is translated into that
query and answered by the surface engine, what is refused, and the one place where the answers differ:
- [`bounded-interval-query-1.0`](bounded-temporal-uncertainty.md): before, meets, overlaps and bounded gap, with
  possible and certain answers over bounded times;
- [`extended-interval-query-1.0`](extended-interval-query.md): the 13 Allen relations, signed gaps, minimum overlap and
  durations, over the same source.

```sh
python -m patterns.interval_bridge --source examples/bounded-interval/source.json --query examples/bounded-interval/query.json
```

## What runs

The source stays a `bounded-interval-1.0` snapshot. The bridge translates the query, builds one engine patient per bounded
scope (patient, episode), and calls `api.match_events` (the public engine API). It runs on the bounded profile's own grid:
integer microseconds from each clock's origin. It does not emit the served request's minutes from birth; that is
roadmap W11. The older engines are not changed. The bridge is not part of the facade, so `API_VERSION` stays 1.3.0.

## Data

| Bounded source | Engine patient |
|---|---|
| scope (patient, episode) | One engine patient per scope (`<patient>/<episode>`), so no binding crosses episodes |
| event | an event with `proper: true` (start + 1 ≤ end, as the bounded profile requires), naming its source variables as `start_var` and `end_var`. Events that share a source variable share one engine time |
| variable bounds | the minimal bounds in the scope's source network |
| a source constraint that these bounds already imply | dropped; it changes nothing |
| a source constraint they do **not** imply (for example, offsets from a shared uncertain anchor) | the scope is refused: `SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE` (DD1, below). Other scopes, including other episodes of the same patient, are answered |
| slot selection by class (the named subclass closure) | each event carries the tag `slot:<id>` of every slot that selects it. An event with no tag in a run carries the placeholder `bridge:untagged`, which no step names. It is still sent, because it may link other events through shared variables |

## Query

Each slot is a step `{id, concept: "slot:<id>", occurrence: "any"}`. A slot named `START` or `END` becomes the step
`slot:START` or `slot:END`. A slot a is (s, e) and b is (u, v). A surface relation `after X → Y [min, max]` reads
value(Y) − value(X) ∈ [min, max]. Strict is `min` 1 on the microsecond grid, as in the older engines.

| Older constraint | Surface |
|---|---|
| `before(a,b)` e < u | `after a.end → b.start, min 1` |
| `meets` e = u | `after a.end → b.start, [0,0]` |
| `overlaps` s < u < e < v | `a.start → b.start min 1`; `b.start → a.end min 1`; `a.end → b.end min 1` |
| `gap(lo, hi)` | `after a.end → b.start, [lo, hi]` |
| `starts` s = u, e < v | `a.start → b.start [0,0]`; `a.end → b.end min 1` |
| `during` u < s, e < v | `b.start → a.start min 1`; `a.end → b.end min 1` |
| `finishes` u < s, e = v | `b.start → a.start min 1`; `a.end → b.end [0,0]` |
| `equals` | `a.start → b.start [0,0]`; `a.end → b.end [0,0]` |
| `after`, `met_by`, `overlapped_by`, `started_by`, `contains`, `finished_by` | the forward relation, with a and b swapped |
| `minimum_overlap(d)` | `a.start → b.end min d`; `b.start → a.end min d`; step durations `{min: d}` on a and on b |
| `duration(min, max)` | step `duration {min, max}`. Several bounds on one step are intersected. An empty intersection means no binding can match: the run answers NO_RECORDED_MATCH without calling the engine |

The query has `scope: any`, `budget: 0` and `search_budget: 40000`, and no relaxations. The bridge never emits `first`,
`last`, alternatives, conditions or absences: the older profiles have no counterpart for any of them.

## Two parts the surface does not offer

**Distinct events.** The older engines require each slot to bind a different event. The surface lets two steps share an
event (engine design §7.3). When the engine's binding reuses an event x for slots a and b, the bridge asks again on two
branches: x removed from a, and x removed from b. Every binding of distinct events survives in some branch. At a leaf
(`none`, or a binding of distinct events), the engine's own rule applies: it reports `exact` whenever any binding it
considers is exact. So exact gives CERTAIN, possible gives POSSIBLE and none gives NONE. Explored branches are memoized.
A run stops at the first CERTAIN. More than 64 engine calls in one run is `unresolved` (`DISTINCT_EVENTS_BRANCH_LIMIT`).

**Clocks.** A constraint between events on different clocks is not evaluated by the older engines. The binding is
INCOMPARABLE unless the rest of the query is already impossible. The bridge gives each slot, in turn, one of the clocks
that carry its candidates; more than 256 assignments is refused (`CLOCK_ASSIGNMENT_LIMIT`). For each assignment it drops
every constraint between slots on different clocks, with all of that constraint's parts (including a minimum overlap's
two durations), and tags each event only for slots assigned its clock. With nothing dropped, the run's answer stands.
With something dropped, a binding found is INCOMPARABLE and none is NO_RECORDED_MATCH. The scope's answer is the best
over runs, in the older engines' order CERTAIN > POSSIBLE > INCOMPARABLE > NO_RECORDED_MATCH. No time is moved from one
clock to another.

## Answers

Per scope the answer is in the older profile's vocabulary: `CERTAIN_MATCH`, `POSSIBLE_MATCH`, `INCOMPARABLE` or
`NO_RECORDED_MATCH`. Both sides read "certain" the same way: some binding holds in every feasible timeline (fixed
witness). Otherwise the scope is:
- `refused`: `SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE`, `CLOCK_ASSIGNMENT_LIMIT`, or an engine refusal of the scope's
  times (`SHARED_VARIABLE_COMPONENT_LIMIT`, `EMPTY_SHARED_VARIABLE`, `EMPTY_PROPER_EVENT`);
- `unresolved`: `EXACT_SEARCH_STOPPED` (the engine found a binding but stopped looking for an exact one),
  `SEARCH_BUDGET_EXHAUSTED` or another engine reason, or `DISTINCT_EVENTS_BRANCH_LIMIT`.

An undecided run leaves the scope undecided unless another run is CERTAIN. At patient level the answer has
`certain_patient_ids`, `possible_patient_ids` (which include the certain ones, as in the older engines) and
`undecided_patient_ids`. Proof certificates (entailment paths, counterexamples) are not translated
(`certificates: "not_produced"`). The answer carries the engine's binding and, for a possible one, its witness.

## Refusals

| Code | When |
|---|---|
| `UNSUPPORTED_SOURCE_QUERY_PROFILE` | the query is in neither profile |
| the older profile's own codes | the query fails that profile's validation. The codes are identical, with one exception: the extended profile reports a schema failure as a bare `jsonschema` error with no code, and the bridge names it `INVALID_QUERY_SCHEMA` |
| `UNSUPPORTED_SNAPSHOT_PROFILE` | the snapshot is not `bounded-interval-1.0`. Each profile keeps its own check order: bounded checks the snapshot first, extended the query first |
| `INCONSISTENT_SOURCE` | raised when the source is prepared, unchanged |
| the scope codes above | per scope |

Not bridged: the semantic-support route (rustDL-entailed classes), and sources of other time domains, such as
patient-local clocks.

## Where the answers differ: DD1

| | |
|---|---|
| Condition | a source constraint of the scope is not implied by the minimal bounds (computed with the proper-interval edges) |
| Older engines | decide it over the full source network, possibly CERTAIN |
| Bridge | `refused`, `SOURCE_CONSTRAINTS_NOT_BOX_REPRESENTABLE` |

The engine has shared variables, which are equalities, but no offset edges between events. A shared uncertain anchor
with fixed offsets is therefore refused rather than approximated. Patient P1 of `examples/bounded-interval`, that
example's only certain patient, is such a case. Closing this gap needs the engine to take source edges between events.

This difference was fixed before the bridge was run. It is the only one: two others in the first plan (clocks, distinct
events) were removed by deciding them exactly, as described above.

## The differential test

`patterns/test_interval_bridge.py` runs both sides on a corpus fixed in advance and compares every scope:
- the status;
- the binding behind it, which must be one of the older engine's bindings with that status;
- for a possible answer, that the engine's witness (start times) completes to a feasible timeline: source network, plus
  the older engine's own compiled query, plus the witness.

DD1 must be taken **if and only if** the test's own box test holds. That test is rebuilt from the source JSON, with one
proper edge per event, without the bridge's code. Its count is the test's own. Any other difference fails the test as a
finding, and the test also asserts that no scope is `unresolved`, no scope is refused for any other reason, and no cap is
reached.

The corpus:
1. **C1, C2:** `examples/bounded-interval` and `examples/extended-interval-query`.
2. **C3:** the named scenarios of `test_bounded_intervals` and `test_extended_interval_query`, rebuilt by name in this
   test (only `fixture()` is shared), plus new cases:
   - two episodes, one of them refused;
   - several clocks;
   - a minimum overlap across clocks;
   - the distinct-event probes;
   - a constraint implied only through the proper edges;
   - the mutants' minimal cases.
3. **C4:** every predicate of both profiles on every two-event source with exact times in 0..4, plus 60 seeded uncertain
   sources, batched as one snapshot per predicate.
4. **C5:** 200 seeded random three-slot queries (seeds 1001–1200), with repeated classes, shared variables, a second
   clock and source constraints. Single-clock bounded cases are also checked against the finite-world oracle.

Seven mutants must each be caught, by a named minimal case and by the named corpus:
- strictness written `min 0`;
- inverses not swapped;
- a minimum overlap's durations dropped;
- one of its cross pairs dropped;
- no clock handling;
- distinctness disabled;
- the box check disabled.

Counts, checked by the test:

<!-- bridge-counts:start -->
cases 284, scopes 4435: CERTAIN_MATCH 511, DD1 18, INCOMPARABLE 46, NO_RECORDED_MATCH 3272, POSSIBLE_MATCH 588; DD1 conditions 18; engine calls 5049; largest run 19 calls
<!-- bridge-counts:end -->

The suite took about 11 s on a developer Mac (M-series) on 2026-12-28. It runs in CI in the extended-interval-query
workflow.

## The other profiles

- `exact-interval-1.0` and `interval-cohort-1.0` are the bounded profile with exact (single-point) times.
  `test_bounded_intervals.test_singleton_domains_agree_with_exact_evaluator` holds that equivalence. Their bridge is
  therefore "write the times as single-point bounds, then this bridge"; there is no separate translator (W10 decision D1).
- The point-anchor oracle and robust relaxation keep their own priced relaxation semantics, side by side with the
  surface's ([query-surface.md](query-surface.md) §7).
