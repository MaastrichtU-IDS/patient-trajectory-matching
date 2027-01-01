# Public engine API

What other code may call, in place of reaching into the engine's internals. It is one module, `patterns/api.py`, version
**1.4.0** (roadmap W3; 1.1.0 adds step alternatives, W4; 1.2.0 adds end points and durations, W5; 1.3.0 adds absences, W6; 1.4.0 adds documented absences, W17). Changes are recorded in [api-changelog.md](api-changelog.md).

```python
from patterns import api
```

**Stability.** The names below are the public API. Everything else in `patterns/` is internal, whatever its name, and may
change without notice. `patterns/test_api.py` pins the names: adding, removing or renaming one fails it, and the change is
then made together with `API_VERSION` and the changelog.

## The names

<!-- api-names:start -->
- `API_VERSION`
- `engine_profile`
- `conditions_profiles`
- `match_events`
- `open_store`
- `match`
- `evidence`
- `close_pools`
- `refusal_code`
<!-- api-names:end -->

| Name | Signature | Calls, at call time |
|---|---|---|
| `API_VERSION` | `'1.4.0'` | none. Semver; equal to the `x-api-version` of `schemas/served-request.schema.json` |
| `engine_profile()` | | `trajectory_graph.PROFILE_ID` |
| `conditions_profiles()` | | `store_conditions.profiles()` |
| `match_events(query, patients)` | | `trajectory_graph.run`. The engine's form: each patient is `{patient_id, window, events}` |
| `open_store(path, *, threads=1, verify='files', memory_limit=None, expected_snapshot_id=None)` | | `execution_store.open_store`. The store is a context manager |
| `match(store, query, windows, conditions=None, *, workers=1, detail='full')` | | `store_conditions.match`, routed by the conditions' profile, with the counts post-pass. **On the store's clock** (next section) |
| `evidence(store, patient_id, event_ids=None)` | | `Store.evidence`, filtered to `event_ids` when given. An id the store does not hold is left out. A derived step's id (`derived-step:...`) names no record |
| `close_pools()` | | `execution_store.close_pools`. Stops the worker pools that `match(..., workers > 1)` started |
| `refusal_code(error)` | | none (see Errors) |

The answers are those of the modules called, byte for byte. `patterns/test_api.py` checks it on fixtures, and
`demos/mockups/test_api_census.py` on every request the page sends. The requests and answers are the forms of
[query-surface.md](query-surface.md).

`match_request` (a function taking the served request itself) is **not** part of 1.0. It would have looked like the served
request but taken the store's clock, so a schema-valid request in minutes would have been silently misread.

## Step alternatives (1.1.0)

A step's `concept` may be a list of 2 to 64 distinct concepts (roadmap W4): an event carrying any of them, through the
closure, is a candidate for the step, and one carrying two is one candidate. `first` and `last` are taken over the union.
The order of the list does not change a result; `context_id` digests the request as sent. `match_events` and `match` both
accept it. A request without a list is unchanged, byte for byte.

- `ALTERNATIVES_WITH_CONDITION`: the step has a condition entry (a value, an Nth occurrence, a count, a rise or fall, or a
  gene), or an alternative is a gene concept.
- `RESERVED_CONCEPT_PREFIX`: in a request with a list, a concept (a step's, an alternative or a widening) begins
  `any-of:`, the prefix of the name the engine matches a list by.
- `ALTERNATIVES_NAME_COLLISION`: an event the engine is given already carries a list's name (`match_events` only).
- `INVALID_CONCEPT`: a one-element list, a repeated or empty alternative, or more than 64.

The mockup server adds `TOO_MANY_ALTERNATIVES` hosted (at most 8 per step and 16 per request, `GET /api/limits`) and
`INDEX_ALTERNATIVES_UNSUPPORTED` for a step an index block names.

## End points and durations (1.2.0)

An `after` relation may read a step's end (roadmap W5), and a step may carry a duration. Both are in the engine's query, so
`match_events` and `match` accept them; a request without them is unchanged, byte for byte.

- **Points.** `from_point` and `to_point` are each `"start"` (default) or `"end"`. The relation holds when
  value(`to`, `to_point`) − value(`from`, `from_point`) ∈ [`min`, `max`]. `"end"` on the anchors `START` and `END` is
  `POINT_ON_ANCHOR`; any other value is `INVALID_RELATION_POINT`; a point on `during` is refused by the existing
  allowed-key check (`INVALID_RELATION_FIELDS`). `"start"` is accepted anywhere, including on an anchor.
- **Durations.** A step's `duration: {min?, max?}` reads end − start ∈ [`min`, `max`] ("lasting at least 180 days"). Anything
  malformed, or `min` above `max`, is `INVALID_DURATION`. A duration is not relaxed; `extend_max` still widens any `after`,
  end points included.
- **Only events with an end bind a step whose end is read.** An exposure (stopped or ongoing) can; a point record cannot,
  because a point's end is its start. So "a seizure within 7 days after valproate was stopped" does not match a seizure after a
  valproate dispensing or a mention. A `widen_concept` on that step binds the wider concept's exposures only.
- **Refusals.** `END_ON_CONDITIONED_STEP`: a step that reads an end has a condition entry (a value, a count, a rise or
  fall, a gene). An Nth step that reads an end is `NTH_STEP_HAS_NO_END`. `INDEX_END_UNSUPPORTED`: a hidden
  index step reads an end (mockup server). `END_POINT_UNSUPPORTED`: the reference store does not answer them. A concept
  beginning `with-end:` in a request that reads an end is `RESERVED_CONCEPT_PREFIX`, and an event the engine is given that already carries a `with-end:` name is `ENDED_NAME_COLLISION` (`match_events` only).
- **"Meets" is the same instant.** `min = max = 0` from an end asks end(A) = start(B) exactly. Day-precision records are
  ranges, so the store gives at best `possible` unless the two share a variable; minute-stamped data gives no match for a
  same-day switch. The trajectory page's "meets (same day)" is a different, coarser question: it writes `[0, 1439]` minutes,
  the same calendar day as the page's day grid reads it. "Before" is `min` 1 from an end.
- **Ongoing courses.** The store gives an ongoing exposure an end at any time after its start, so "after it was stopped" and
  "lasting at most N days" are at best `possible` for a course still going, however long it has run. The page's own matcher
  ends an ongoing course at the last contact or later, so the two routes can differ on the same question.

**Allen's thirteen relations** are conjunctions of such constraints. Write them all from one step to the other, so that the
relation graph has no cycle (the page refuses two relations of one pair in opposite directions). With `A.s`, `A.f` the start
and end of A, all constraints from A to B (or all from B to A):

| Allen | `after` constraints |
|---|---|
| A before B | A.f → B.s, `min` 1 |
| A meets B | A.f → B.s, [0, 0] |
| A overlaps B | A.s → B.s, `min` 1; A.f → B.s, `max` −1; A.f → B.f, `min` 1 |
| A starts B | A.s → B.s, [0, 0]; A.f → B.f, `min` 1 |
| A during B (strict) | B.s → A.s, `min` 1; B.f → A.f, `max` −1 |
| A finishes B | B.s → A.s, `min` 1; B.f → A.f, [0, 0] |
| A equals B | A.s → B.s, [0, 0]; A.f → B.f, [0, 0] |

The six inverses swap A and B, and "after" is "before" inverted. The relation kind `during` keeps its own meaning (the start
inside the exposure, plus a grace) and is not Allen's. A minimum overlap is not a convex constraint and is not expressible.

**A switch between two steps of one concept can bind one course twice.** Two steps may bind the same event, and an ongoing
course's end can be at its start, so "A meets C" with A and C both "an anti-seizure drug" is `possible` for every patient with
one ongoing course. Use two different medicines for a switch.

## Absences (1.3.0)

A request may say that no record of a concept lies between two moments (roadmap W6): "no anti-seizure medicine recorded
between the first seizure and status epilepticus". `match_events` and `match` accept it; a request without one is unchanged,
byte for byte.

- **The relation.** `{"id": "n", "kind": "absent", "from": "A", "to": "B", "concept": "antiseizure"}`. `from` and `to` are
  steps or the anchors `START` and `END`, both anchors allowed ("none in the window"). `concept` is one concept or a list
  (W4). `from_point` and `to_point` are W5's: `"end"` reads a step's stop, so that step binds only events that have an end.
  An absence takes no `min`, `max` or `grace`, and no relaxation names it.
- **The meaning, in one world.** Let f and t be the values of the period's two ends. A record of X with start s and end e (a
  point has e = s) **lies inside** when f < t, s < t and e > f: it overlaps the open period. The absence **holds** when no
  record of X lies inside.
  - Every record of X counts, including the records bound to the period's own ends.
  - A point record exactly at an end of the period is not inside. On a day grid a same-day record makes the absence `possible`,
    not `exact`.
  - A course that started before the period and is still running overlaps it. On the store an ongoing course ends anywhere
    after its start, so it makes the absence at best `possible`.
  - An empty period (t at or before f) holds nothing, and the absence orders nothing: the request's `after` relations order
    the ends.
- **The results keep their meaning.** `exact` means the absence holds in every world the records allow, `possible` that it
  holds in some, `none` that it holds in none. A spent search budget is `unresolved` (`SEARCH_BUDGET_EXHAUSTED`), never `none`. An absence only removes
  bindings.
- **The wording.** The answer says "no X recorded between A and B", never "X did not happen". The records are what the source
  holds: under "coded records only" a letter's mention of X is not a record of X.
- **The flag.** A result carries `absence_unobserved: [ids]` for each absence whose period no source that records X
  observed (no coverage period of such a source meets the period). The answer is given as usual and the page says "no source
  recording X observed this period". The status is unchanged.
- **Records left out.** When records of X that the source left out (`exclude_kinds`, unit-less measurements) could lie in the
  period, a decided answer is withdrawn to `unresolved` with the reason `ABSENCE_EXCLUDED_RECORDS`, `excluded_absences`, and
  the withdrawn result beside it as `absence_match` (or `relaxed_match`). A result that was already `unresolved` keeps its
  reason and gains `excluded_absences`; its match beside gains the note `EXCLUDED_RECORDS_MAY_BREAK_ABSENCE`.
  `exclusion_rule` is `excluded_records_scope_v3` for a request with an absence.
- **Refusals.** `ABSENCE_ON_CONDITIONED_STEP`: an end of the absence is a step with a condition entry (a value, a count, a rise
  or fall, a gene, an Nth occurrence). `ABSENCE_UNSUPPORTED`: the reference store, the prepared reference and the SULO route
  do not answer absences. `INVALID_RELATION_FIELDS`, `DEGENERATE_RELATION`, `RESERVED_CONCEPT_PREFIX`, `POINT_ON_ANCHOR` and
  `UNKNOWN_RELAXATION_RELATION` apply as to other relations.
- **Index windows and partial matches.** Under an `index` block an absence with a `START` or `END` end is refused by the
  mockup server, `INDEX_WINDOW_ABSENCE_UNSUPPORTED` (`by: server`): the rewrite that places the window at an event cannot
  carry the anchor's offset. An absence that names steps only is answered. A partial answer keeps an absence in a part when
  both its ends are kept.
- **Hosted caps.** At most 2 absences (`TOO_MANY_ABSENCES`); an absence's alternatives count toward the caps of
  `TOO_MANY_ALTERNATIVES`, and an absence counts as a relation toward `TOO_MANY_RELATIONS`.

## Documented absences (1.4.0)

A step may ask for an explicitly recorded negative finding (roadmap W17): "developmental regression documented absent",
"no relevant SCN1A variant documented". It matches a statement, written at a known time, that *X* is absent. A request
without a negative step is unchanged, byte for byte.

- **The step.** `{"id": "N", "concept": "dev_regression", "polarity": "absent"}`, with `occurrence` as for any step.
  `polarity` is `"present"` by default. A negative step binds only negative records of its concept or of a broader one
  (the closure runs downward), and a positive step never binds a negative record.
- **What is a negative record, on the store.** Two kinds, and nothing else:
  - a letter's mention with assertion `absent` and experiencer `patient`, of a concept that is not a gene, in a note that
    is performed and not superseded, at the letter's own date. A possible, hypothetical or family mention is not one;
  - for a coded genetic result, each report classified no relevant variant, benign or likely benign before the record's
    first finding or unclassified report, at that report's `recorded_at`.
  Under coded only (`exclude_kinds`), negatives of a left-out kind are left out.
- **The meaning.** A documented absence is what a clinician or laboratory wrote on that date. It does not mean *X* never
  happened, and a patient without such a statement is not counted as free of *X*. `none` means no documented absence of
  *X* fits. Against W6: "no *X* recorded between A and B" says no record of *X* is found in that period; "*X* documented
  absent" says someone wrote that *X* was absent.
- **Conflicts.** A negative record and a positive record of one concept both stand, and nothing is reconciled. "*X*
  documented absent on t_N; *X* recorded by t_P" states two records, with the result's own certainty, and makes no claim
  about when *X* began.
- **Coverage.** A `none` for a negative step stands only where a source that documents absences of *X* (one holding a
  negative record of *X* or of a broader concept) covers the window; otherwise the result is `not_comparable`
  (`NO_SOURCE_COVERAGE`, or `NO_SOURCE_RECORDS_CONCEPT` when no source documents absences of *X*). An unclassified
  genetic record of the gene is an excluded record of a negative gene step, as it is of a positive one.
- **Refusals.** `NEGATIVE_STEP_HAS_NO_END` (its end read by a point, a duration or `during`),
  `NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED`, `NEGATIVE_STEP_WIDEN_UNSUPPORTED`, `NEGATIVE_STEP_CONDITIONED` (a condition
  entry on it), `NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED` (a step condition entry elsewhere in the request),
  `INDEX_WINDOW_NEGATIVE_UNSUPPORTED` (an index window), `NEGATIVE_STEP_UNSUPPORTED` (a store route that does not load
  negatives), `NEGATIVES_NOT_BUILT`, `NEGATIVES_SNAPSHOT_MISMATCH` and `NEGATIVES_NOT_THE_SERVED_COHORT` (the store's
  sidecar is missing or not the snapshot's), and `RESERVED_CONCEPT_PREFIX` for `documented-absent:` in a request with a
  negative step.
- **Records given to `match_events`.** An event may carry `polarity`: `"present"` (the default, stripped) or
  `"absent"`, a negative record, which must be a point (`INVALID_EVENT_POLARITY` otherwise, and for any other value).
- **Refusal order.** The request's own checks come before `NEGATIVE_STEP_UNSUPPORTED`.
- **Partial matches.** A part keeps a negative step's polarity. In `partial.steps`, `"absent"` means *not found*: no part
  bound that step. It is unrelated to a step's polarity.
- **Hosted caps.** A negative step counts toward the 6 steps; there is no cap of its own.

## The store's clock

The converter (`demos/mockups/store_parity.py`) is not public, so `match` takes this form:

- A time is **microseconds on the store's clock**: patient-local wall-clock time counted from `0001-01-01T00:00`
  (`store_parity.py:25-27`).
- The served request's minute `m` from birth is `micros(birth_date + 'T00:00') + m × 60,000,000` (`store_parity.py:53, 91,
  127-128`). So `windows[pid] = {start, end}` take that form, or are null.
- Durations are scaled by 60,000,000 with no offset:
  - relation `min`, `max` and `grace` (`to_micros`, `store_parity.py:94-105`);
  - relaxation `max` and `grace`;
  - a count's `within.span`;
  - a relative condition's `baseline.within` (`conditions_micros`, `store_parity.py:108-120`);
  - a step's `duration` bounds (`min`, `max`; 1.2.0).
- Everything else is unchanged.
- `index`, `index_anchor` and `partial` belong to the mockup server and have no facade form in 1.0.

## Errors

A refusal is a `ValueError`: a `StoreError` (from the store and its dispatcher) or the engine's error. Its `code`, or else the
first `:`-separated part of its message, is a stable name.

`refusal_code(error)` returns that name, or `None`. The rule is the mockup server's
(`demos/mockups/store_trajectory.refusal_code`): the code must match `[A-Z][A-Z0-9_]*` in full (`re.fullmatch`, so `É_CODE`,
`A²`, lower case, the empty string and a leading digit give `None`). It returns `None` for anything that is not a
`ValueError`, as the server calls its own only on caught `ValueError`s. `test_api.py` checks the two against each other, and
`test_api_census.py` on every refusal the page's requests raise.

## Versioning

`API_VERSION` is a semantic version. The `x-api-version` of `schemas/served-request.schema.json` equals it, and a test holds
that. Every change to the names, to a signature or to what a call accepts has a heading in the changelog.

## REST

The routes of the mockup server (`demos/mockups/server.py`) are described in `schemas/mockup-server.openapi.json`, OpenAPI
3.1: the 14 operations the server routes, each with its own request body and the statuses it can return.
`demos/mockups/test_openapi.py` checks it against the server, statically and live. A caller who is not allowed a dataset gets 404 DATASET_NOT_FOUND, by design, so a dataset's existence is not revealed; the server never returns 403. `POST /api/trajectory-graph/match` is
marked `x-hosted: false`: it is served only by a local server.

`schemas/openapi.json` (2.0.0) is **historical**: nothing serves it. It is kept byte for byte, and
[architecture.md](architecture.md) §8 says so.
