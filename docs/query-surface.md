# The query surface

*Status: implemented and checked. The served request form, its schema (`schemas/served-request.schema.json`, `x-api-version`
1.0.0) and the composition table below are checked by `demos/mockups/test_query_surface.py` (the schema, the page's requests,
the server's refusals and every cell in columns B to IX) and `demos/mockups/test_query_surface.cjs` (the page's own matcher,
column BR). Roadmap W2a and W2b.*

This page describes the request the trajectory store answers, what the server checks before it routes a request, which
module answers each feature, and where a feature is refused by name or answered wrongly today. Paths in the evidence are
abbreviated (§4.2). Times are whole minutes from the patient's birth throughout.

## 1. The surface

**Three request forms are served today.**

| Route | Body | Hosted |
|---|---|---|
| `POST /api/trajectory-store/match`, and `POST /api/datasets/{id}/match` for a `synthetic-trajectory` dataset | **the served request** (below) | yes |
| `POST /api/store/match`, and `POST /api/datasets/{id}/match` for a `mimic-demo-aggregate` dataset | the store-query page's form `{steps, relations, window, scope, budget}` (`store_query.py:388-389`) | yes |
| `POST /api/trajectory-graph/match` | `{query, patients}`: the engine on events the caller sends (`server.py:463`) | no: a 404 when hosted (`server.py:454-457`) |

The first form is the project's query surface (§10). The third, `/api/trajectory-graph/match`, takes the surface's own
query (`trajectory-graph-1.0`) on events the caller supplies: it is `api.match_events` over HTTP, not an older form. The
second, the store-query page's form, is an older form: it is not extended, and it stays outside roadmap W10, with no item.
The older interval profiles are bridged to the surface ([interval-bridges.md](interval-bridges.md), W10).

**The served request** is a JSON object with six keys (`store_trajectory.py:92`), of which `query` and `windows` are required
(`store_trajectory.py:149`):

| Key | Content |
|---|---|
| `query` | the engine's query (`trajectory-graph-1.0`): steps, relations, query relaxations, `budget`, `search_budget`, `scope` |
| `conditions` | null, or step conditions under one profile (`execution-store-conditions-1.0`, `-1.1`, `-1.2`, `-1.3`, `-gene-1.0`, `-gene-coded-1.0`), with their relaxations |
| `windows` | per patient, `{start, end}` in minutes from birth, or null (the patient is `excluded`, NO_INDEX_WINDOW) |
| `index` | null, or `{rule: "index_anchor_v1", start, end}`: the hidden steps that place each patient's period (D52) |
| `index_anchor` | null, or `{mode: "point", reason}`: a period kept as D49's point window; echoed in the answer |
| `partial` | a boolean: with `true`, the answer adds the partial matches (D61) |

**The schema.** `schemas/served-request.schema.json` (JSON Schema 2020-12) describes the request's structure. It is
structural only: it does not check that ids exist, that bounds are in order, that a concept is known, the one-relaxation-per-
step rule, or that a relaxation widens. The server refuses those by name. The query's `relations` key is required, because the
server cannot answer without it (F6). Its `x-api-version` (1.4.0 since W17's documented absences; 1.3.0 was W6's absences; 1.2.0 was W5's end points and durations; 1.1.0 was W4's step alternatives) moves with the facade's `API_VERSION` (roadmap W3), and W4 to
W7 bump both together. The wheel carries it under `patterns/_contracts/schemas/`; the server does not read it.

**The path.** The served routes (`server.py:386-399, 448-452`) reach `TrajectoryStore.match` (`store_trajectory.py:389-440`):
1. `check_request` (`store_trajectory.py:146-202`) checks the shape, with `by: server` on a refusal;
2. `store_parity.to_micros` converts to the store's clock;
3. with an `index` block, `index_hull.narrow` narrows each window and `index_simplify.simplify` rewrites the request
   (`store_trajectory.py:406-416`);
4. `store_conditions.match` routes by profile and runs the counts post-pass when a step has a count (`store_trajectory.py:417`);
5. the answer is mapped back to minutes (`store_trajectory.py:418-419`);
6. with `partial: true`, `store_partial.parts` runs each sub-request through the same simplify, match and apply path
   (`store_trajectory.py:442-473`).

A refusal by the store or the engine carries its own code with `by: store` (`store_trajectory.py:424-428`); a partial's
sub-request refusal is prefixed `PARTIAL_` (`store_trajectory.py:467-471`).

## 2. Server checks before routing

| Check | Code | Where |
|---|---|---|
| Steps above 12 (6 hosted) | TOO_MANY_STEPS | `server.py:575-578` |
| Non-index relations above 40 (8 hosted) | TOO_MANY_RELATIONS | `server.py:579-582` |
| `index:` relations above 3·steps−1 | TOO_MANY_INDEX_RELATIONS | `server.py:583-584` |
| Relaxations above 40 (6 hosted) | TOO_MANY_RELAXATIONS | `server.py:585-586` |
| A step's `duration` bound that is not a whole number of minutes (W5) | TIME_MUST_BE_WHOLE_MINUTES | `store_trajectory.py:164-169` |
| Hosted only: more than 2 absences (`kind: absent`, W6) | TOO_MANY_ABSENCES | `server.py` `check_size` |
| An absence with a `START` or `END` end in a request with an `index` block (W6) | INDEX_WINDOW_ABSENCE_UNSUPPORTED | `store_trajectory.py` `check_request` |
| A negative step (`polarity: "absent"`, W17) in a request with an `index` block | INDEX_WINDOW_NEGATIVE_UNSUPPORTED | `store_trajectory.py` `check_request` |
| Hosted only: a step listing more than 8 alternatives, or a request more than 16 in all (W4) | TOO_MANY_ALTERNATIVES | `server.py:619-623` |
| Hosted only: cost budget above 1 (and `search_budget` clamped to 1,000); a negative cost no longer buys past it, the engine refuses it (INVALID_COST, F5) | RELAXATION_BUDGET_ABOVE_HOSTED_MAX | `server.py:616-633` |
| Query without a `relations` key | RELATIONS_REQUIRED | `store_trajectory.py:152` |
| A value key (`unit`, `eq`, `gt`, `ge`, `lt`, `le`) on a step the `index` block names | INDEX_STEP_VALUE_CONDITION_UNSUPPORTED | `store_trajectory.py:194-197` |
| A `widen_concept` or `conditions.relaxations` entry naming a step the `index` block names | INDEX_STEP_RELAXATION_UNSUPPORTED | `store_trajectory.py:202-204` |
| `count.within: "window"` in a request with an `index` block | INDEX_WINDOW_COUNT_UNSUPPORTED | `store_trajectory.py:198-200` |
| `index_anchor` with a non-null `index` | INDEX_ANCHOR_AND_INDEX_TOGETHER | `store_trajectory.py:194` |
| Request shape: keys, times in whole minutes within ±10⁹, `partial` a boolean, the index block's sides | REQUEST_FIELDS, TIME_MUST_BE_WHOLE_MINUTES, TIME_OUT_OF_RANGE, PARTIAL_MUST_BE_BOOLEAN, INDEX_MUST_NAME_ITS_RULE_AND_SIDES, INDEX_SIDE_MUST_NAME_A_STEP and others | `store_trajectory.py:146-202` |
| Body too big, wrong type, bad JSON | BODY_TOO_LARGE, JSON_REQUIRED, LENGTH_REQUIRED, MALFORMED_REQUEST | `server.py:417-430` |
| Sign-in: no or invalid token, auth not configured | 401 LOGIN_REQUIRED, TOKEN_INVALID, AUTH_NOT_CONFIGURED | `access.py:123, 244-267, 327`; refused at `server.py:186-195` |
| Sign-in: not approved, or role missing | 403 NOT_APPROVED, ROLE_REQUIRED | `access.py:125-127` |
| Sign-in: key set unavailable | 503 AUTH_UNAVAILABLE | `access.py:220` |
| No store for a synthetic dataset | 503 STORE_NOT_CONFIGURED | `server.py:365` |
| Hosted match killed after 2 s | 503 MATCH_TIME_LIMIT | `match_worker.py:409-439`; the 2 s at `server.py:101` |
| No free slot | 503 BUSY | `server.py:482-494` |

Two request shapes were answered 500 INTERNAL_ERROR (`server.py:522-523`) and are now refused by name: a query with no
`relations` key (F6, RELATIONS_REQUIRED, below) and a cost spelled with a non-ASCII digit such as `"²"` (F7; the engine's
INVALID_COST, as for a negative cost, F5). Both are in §5.

## 3. Routing by profile

| Id | Column | What answers | Entry |
|---|---|---|---|
| B | base: no conditions, or profiles 1.0 and 1.1 | `store_conditions_relative.match` hands it to `execution_store.match` unchanged | `store_conditions.py:42-43`; `store_conditions_relative.py:833-834`; `execution_store.py:3132` |
| RF | rises and falls, profile 1.2 | `store_conditions_relative` | `store_conditions_relative.py:827ff` |
| C | coded only, profile 1.3 | `store_conditions_coded`, which compiles as 1.2 without `exclude_kinds` | `store_conditions.py:39-41`; `store_conditions_coded.py:83-108` |
| G | gene steps, `…-gene-1.0` | `store_conditions_gene`, whose other steps compile as 1.2 | `store_conditions.py:36-38`; `store_conditions_gene.py:292-383` |
| GC | gene steps under coded only, `…-gene-coded-1.0` | `store_conditions_gene` with D39's hooks | `store_conditions_gene.py:303-315` |
| CNT | the counts post-pass | `store_conditions_counts.post_pass`, after any route, when a step has a count | `store_conditions.py:52-67`; `store_conditions_counts.py:93-97, 599ff` |
| PT | partial matches | `store_partial.parts` on the served path | `store_trajectory.py:442-473`; `store_partial.py:152ff` |
| IX | the index-window rewrite | `index_hull.narrow` and `index_simplify` | `store_trajectory.py:406-419`; `index_hull.py:269-317`; `index_simplify.py:141-251` |
| BR | the page's own matcher | `trajectory/app.js` `matchPatient` and `search`, with `shared/core.js`, on the page's definition | `app.js:349-391, 299-327, 177-222` |

## 4. The composition table

### 4.1 Grid

| Token | Meaning |
|---|---|
| `A` | answered, and the answer depends on the feature: removing it changes the answer for some patient (checked in B to GC and IX for rows Q2, Q6 and Q8 to Q17, and wherever the test has the request without the feature) |
| `A↑` | answered exactly as the routed module answers: the column reads the feature only through that module |
| `R:CODE` | refused by name |
| `S` | stands aside: the routed module's answer is returned unchanged |
| `D` | dropped by rule: a part carries no relaxation |
| `NC` | not computed, and the page says so |
| `NO` | not offered by the page's editor (`NO:CODE`: the page's `analyse` refuses it, by that name) |
| `—` | the column never reads the feature |
| `F1` to `F7` | answered wrongly (§5); all seven are fixed by W4, so the grid holds none |

`X@case` names a sub-case, and ` · ` separates the verdicts of one cell. The grid between the markers is parsed by the
tests; edit it only together with the evidence and the tests.

<!-- composition:start -->
| # | Feature | B | RF | C | G | GC | CNT | PT | IX | BR |
|---|---|---|---|---|---|---|---|---|---|---|
| Q1 | step, occurrence `any` | A | A | A | A | A | A↑ | A | A | A |
| Q2 | occurrence `first`/`last` | A · R:OCCURRENCE_ON_DERIVED_STEP@with-count | A · R:OCCURRENCE_ON_DERIVED_STEP@with-count | A · R:OCCURRENCE_ON_DERIVED_STEP@with-count | A · R:OCCURRENCE_ON_DERIVED_STEP@with-count · R:OCCURRENCE_ON_GENE_STEP@gene-step | A · R:OCCURRENCE_ON_DERIVED_STEP@with-count · R:OCCURRENCE_ON_GENE_STEP@gene-step | A↑ | A | A | A |
| Q3 | relation `after` (min, max, START/END) | A | A | A | A | A | A↑ | A | A | A |
| Q4 | relation `during` (grace) | A · R:NTH_STEP_HAS_NO_END@from-nth | A · R:NTH_STEP_HAS_NO_END@from-nth | A · R:NTH_STEP_HAS_NO_END@from-nth | A · R:NTH_STEP_HAS_NO_END@from-nth | A · R:NTH_STEP_HAS_NO_END@from-nth | A↑ | A | A | A · NO@from-non-medicine |
| Q5 | scope (`from_start`, `within`, `after`) | A | A | A | A | A | A↑ | A | A | A |
| Q6 | query relaxations (`widen_concept`, `extend_max`, `extend_grace`) and `budget` | A · R:INVALID_COST@negative-cost | A · R:INVALID_COST@negative-cost | A · R:INVALID_COST@negative-cost | A · R:GENE_STEP_RELAXATION_UNSUPPORTED@gene-step · R:INVALID_COST@negative-cost | A · R:GENE_STEP_RELAXATION_UNSUPPORTED@gene-step · R:INVALID_COST@negative-cost | A↑ | D | A · R:INDEX_STEP_RELAXATION_UNSUPPORTED@hidden-step-merged · R:INDEX_STEP_RELAXATION_UNSUPPORTED@hidden-step-widened · R:INVALID_COST@negative-cost | A |
| Q7 | `search_budget` | A | A | A | A | A | A↑ | A | A | — |
| Q8 | value condition (`unit` with `eq`/`gt`/`ge`/`lt`/`le`) | A | A · R:RELATIVE_WITH_ABSOLUTE@with-relative | A | A · R:GENE_WITH_OTHER_CONDITION@gene-step | A · R:GENE_WITH_OTHER_CONDITION@gene-step | A↑ | A | A · R:INDEX_STEP_VALUE_CONDITION_UNSUPPORTED@hidden-step | A · NO@eq-gt-lt |
| Q9 | `widen_value` | A | A | A | A | A | A↑ | D | A | A |
| Q10 | Nth / Nth-from-last occurrence (derived) | A · R:INVALID_CONDITION@profile-1.0 | A | A | A | A | A↑ | A | A | A |
| Q11 | count within a span | A · R:INVALID_CONDITION@profile-1.0 | A | A | A | A | A | A | A · R:INDEX_OCCURRENCE_UNSUPPORTED@hidden-any · R:OCCURRENCE_ON_DERIVED_STEP@hidden-first | A |
| Q12 | count within the window | A · R:INVALID_CONDITION@profile-1.0 | A | A | A | A | A | A | R:INDEX_WINDOW_COUNT_UNSUPPORTED | A |
| Q13 | `widen_count` (optionally to a wider concept) | A · R:INVALID_VALUE_RELAXATION@profile-1.0 | A | A | A | A | A | D | A | A |
| Q14 | rise or fall (relative condition) | R:INVALID_CONDITION | A | A | A | A | S | A | A · R:INDEX_OCCURRENCE_UNSUPPORTED@hidden-any · R:OCCURRENCE_ON_DERIVED_STEP@hidden-first | A |
| Q15 | `widen_factor` | R:INVALID_CONDITION · R:INVALID_VALUE_RELAXATION@no-relative-step | A · R:FACTOR_RELAXATION_MUST_WIDEN@larger-factor | A | A | A | S | D | A | A |
| Q16 | gene step | R:INVALID_CONDITION | R:INVALID_CONDITION | R:INVALID_CONDITION | A | A · R:GENE_STEP_REQUIRED@no-gene-step | A | A | A · R:INDEX_OCCURRENCE_UNSUPPORTED@hidden-any · R:OCCURRENCE_ON_GENE_STEP@hidden-first | A |
| Q17 | `exclude_kinds: ["mention"]` | R:INVALID_CONDITIONS | R:INVALID_CONDITIONS | A · R:EXCLUDE_KIND_UNSUPPORTED@other-kind | R:INVALID_CONDITIONS | A | A | A | A | A |
| Q18 | windows (per patient `{start, end}` or null) | A | A | A | A | A | A↑ | A | A | — |
| Q19 | `index` block (hidden steps, `index_anchor_v1`) | A | A | A | A | A | A | A | A · R:INDEX_CONCEPT_UNKNOWN@unknown-concept · R:INDEX_OCCURRENCE_UNSUPPORTED@any-hidden | — |
| Q20 | `index_anchor` (point-window marker) | — | — | — | — | — | — | — | — | — |
| Q21 | `partial: true` | A | A | A | A | A | A↑ | A | A | NC |
| Q22 | step alternatives (`concept` a list) | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A · R:ALTERNATIVES_WITH_CONDITION@condition-on-step | A | A · R:INDEX_ALTERNATIVES_UNSUPPORTED@hidden-step | A · NO@gene-or-measure · NO@count-or-nth |
| Q23 | relation end points (`from_point`, `to_point`) | A · R:END_ON_CONDITIONED_STEP@condition-on-step · R:NTH_STEP_HAS_NO_END@nth-step | A · R:END_ON_CONDITIONED_STEP@condition-on-step | A · R:END_ON_CONDITIONED_STEP@condition-on-step | A · R:END_ON_CONDITIONED_STEP@gene-step | A · R:END_ON_CONDITIONED_STEP@gene-step | A · R:END_ON_CONDITIONED_STEP@count-step | A | A · R:INDEX_END_UNSUPPORTED@hidden-step | A · NO@non-medicine · NO@count-step |
| Q24 | step duration | A · R:END_ON_CONDITIONED_STEP@condition-on-step | A · R:END_ON_CONDITIONED_STEP@condition-on-step | A · R:END_ON_CONDITIONED_STEP@condition-on-step | A · R:END_ON_CONDITIONED_STEP@gene-step | A · R:END_ON_CONDITIONED_STEP@gene-step | A · R:END_ON_CONDITIONED_STEP@count-step | A | A · R:INDEX_END_UNSUPPORTED@hidden-step | A · NO@non-medicine · NO@count-step |
| Q25 | absence (`kind: absent`) | A · R:ABSENCE_ON_CONDITIONED_STEP@condition-on-endpoint | A · R:ABSENCE_ON_CONDITIONED_STEP@condition-on-endpoint | A · R:ABSENCE_ON_CONDITIONED_STEP@condition-on-endpoint | A · R:ABSENCE_ON_CONDITIONED_STEP@gene-endpoint | A · R:ABSENCE_ON_CONDITIONED_STEP@gene-endpoint | A · R:ABSENCE_ON_CONDITIONED_STEP@count-endpoint | A | A · R:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint | A · NO:INDEX_WINDOW_ABSENCE_UNSUPPORTED@anchor-endpoint-under-index · NO@conditioned-endpoint |
| Q26 | documented absence (step `polarity: "absent"`) | A · R:NEGATIVE_STEP_CONDITIONED@condition-on-step · R:NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED@condition-elsewhere · R:NEGATIVE_STEP_HAS_NO_END@end-read · R:NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED@alternatives · R:NEGATIVE_STEP_WIDEN_UNSUPPORTED@widen | R:NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED | A | R:NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED | R:NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED | R:NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED | A | R:INDEX_WINDOW_NEGATIVE_UNSUPPORTED | A · NO:NEGATIVE_STEP_CONDITIONED@condition-on-step · NO:NEGATIVE_STEP_HAS_NO_END@end-read · NO:NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED@alternatives · NO:INDEX_WINDOW_NEGATIVE_UNSUPPORTED@event-window |
<!-- composition:end -->

<!-- composition-counts:start -->
Parsed by `test_query_surface.py`: 26 rows, 234 cells, 324 verdicts (90 sub-cases beyond each cell's first): 189 `A`, 12 `A↑`, 90 `R:CODE`, 2 `S`, 4 `D`, 1 `NC`, 14 `NO`, 12 `—`, 0 findings.
<!-- composition-counts:end -->

**How the cells are run** (`test_query_surface.py`, item 4). Every triple in columns B to IX has a request, run in process
through `TrajectoryStore.match` on the page cohort:
- the routed columns (B to GC) use the column's profile; G and GC add the gene step SCN1A; RF carries a height condition
  that every patient meets when it has no other condition, since the profile refuses an empty `steps`;
- CNT adds a counted step (at least two Dravet diagnoses within the window) to a request without a count of its own, and
  checks that switching the post-pass off changes some patient;
- PT asks with `partial: true` and checks that some sub-request was asked;
- IX adds an `index` block whose hidden step (the first seizure, unless the cell says otherwise) places the period's start.

An `A` cell of rows Q2, Q6 and Q8 to Q17 in B to GC and IX differs on some patient from the same request with the feature
removed; so does every other `A` cell in those columns except rows Q1, Q19 and Q21, whose feature cannot be removed without
making another row's request (a step, the index block, the partial). No cell needed an exception for a cohort that cannot
show the difference.

### 4.2 Evidence, per cell

Paths: `es` = `patterns/execution_store.py`, `tg` = `patterns/trajectory_graph.py`, `rc` =
`patterns/store_conditions_relative.py`, `cc` = `patterns/store_conditions_coded.py`, `gc` =
`patterns/store_conditions_gene.py`, `cnt` = `patterns/store_conditions_counts.py`, `sp` = `patterns/store_partial.py`, `st` =
`demos/mockups/store_trajectory.py`, `hull` = `demos/mockups/index_hull.py`, `simp` = `demos/mockups/index_simplify.py`, `sr` =
`demos/mockups/trajectory/store_request.js`, `app` = `demos/mockups/trajectory/app.js`, `core` = `demos/mockups/shared/core.js`,
`par` = `demos/mockups/test_store_parity.cjs`. Each row's bullets name the columns they cover; the test checks that every
column of every row is named.

<!-- evidence:start -->
**Q1, steps.**
- B to GC: `tg:89-97` (step shape), `es:1469-1476` (each step's concepts), compiled by `rc:116`, `cc:83-99` and `gc:292-383`.
- CNT: A↑. The post-pass runs only when some step has a count (`cnt:93-97`); for each result `unresolved` with
  STEP_CONDITION_UNCERTAIN (`cnt:611-612`) it reruns the narrowed pass over the whole query, so every other step is read
  through it, as Q3's `after` is.
- PT: a part is a set of counted steps (`sp:79-82, 85-128`).
- IX: user steps are untouched; the translator writes the scope per step (`sr:329-345`).
- BR: `app:177-222` (candidates), `app:299-327` (search).

**Q2, first and last.**
- B to GC: `tg:68, 95` (OCCURRENCES); with a count on the same step, OCCURRENCE_ON_DERIVED_STEP (`es:1760-1764`).
- G and GC: a gene step's occurrence is refused, OCCURRENCE_ON_GENE_STEP (`gc:340-341`).
- CNT: A↑, as Q1: a `first` step beside a counted one.
- PT: a user step identical to a hidden first or last step is fixed and not counted (`sp:56-72`).
- IX: hidden first and last ranges (`hull:108-111`), and rewrites c1, c2 and c3 (`simp:156-251`).
- BR: `core:526` (pickOccurrence), `app:221-222`; declared difference "order-uncertain" (`par:240-242`).

**Q3, after.**
- B to GC: `tg:100-114`.
- CNT: A↑; pass two runs the same query (`cnt:9-28`, `refine` at `cnt:353ff`).
- PT: a relation is kept exactly when both its ends are kept (`sp:92-94`).
- IX: START and END relations are rewritten onto the hidden steps by the translator (`sr:318-325`); c1 drops implied order
  (`simp:156-174`).
- BR: `app:250-265` (compile).

**Q4, during.**
- B to GC: `tg:101-103, 115-116`; from an Nth step, NTH_STEP_HAS_NO_END (`es:1772-1773`).
- CNT: A↑, as Q3.
- PT: as for Q3.
- IX: c3 does not fire when a non-`after` relation touches the hidden step (`simp:212-213`).
- BR: `app:265`; NO for a non-medicine first step: an `analyse` error (`app:98`), so the page does not run (`app:556`).

**Q5, scope.**
- B to GC: `tg:67, 87`.
- CNT: A↑, as Q1.
- PT: the sub-request keeps the query's scope (`sp:101`, `{**query, …}`).
- IX: the translator sets scope `any` and writes per-step relations (`sr:329-345`); c3 requires `any` (`simp:204-205`).
- BR: `app:253-255`.

**Q6, query relaxations.**
- B to GC: `tg:118-138` (each relaxation's shape) and `tg:1796-1809` (sets in cost order within the budget, at most one per
  step or relation). A negative integer cost is refused, INVALID_COST (`tg:73-75`, F5 fixed in W4).
- G and GC: a relaxation on the gene step is refused, GENE_STEP_RELAXATION_UNSUPPORTED (`gc:346-348`).
- CNT: A↑; pass two is run with the tried sets (`cnt:20-28`).
- PT: D, budget `'0'` and no relaxations (`sp:101-102`).
- IX: `extend_max` is shifted with its relation (`sr:353`); a relaxation on a hidden step is refused, R:INDEX_STEP_RELAXATION_UNSUPPORTED (F3 and F4, fixed); a negative cost is refused as on the other routes (F5, fixed).
- BR: singles and pairs at a cost up to 1 only (`app:333-347, 365-369`); sets of three or four are not tried
  (`docs/trajectory-graph-profile.md:11`).

**Q7, search_budget.**
- B to GC: `tg:137-138`; hosted, clamped to 1,000 (`server.py:616-633`).
- CNT: A↑, as Q1.
- PT: the sub-request keeps it (`sp:101`, `{**query, …}`).
- IX: the rewritten query is a copy of the request's, `search_budget` with it (`simp:149`).
- BR: —, the page uses its own fixed search budget, 40,000 attempts (`app:39-40, 302-325`), and reports "search stopped" (`app:381-384`).

**Q8, value condition.**
- B: `es:1532-1552` (1.0), `es:1631-1641` (1.1); with no series, NO_SERIES_IN_SNAPSHOT (`es:2323-2328`).
- RF: `rc:132-144`; with a relative condition on the same step, RELATIVE_WITH_ABSOLUTE (`rc:321-322`).
- C: compiled as 1.2 (`cc:99`).
- G and GC: on the gene step, GENE_WITH_OTHER_CONDITION (`gc:336-337`).
- CNT: A↑, as Q1.
- PT: kept whole (`sp:111`; the planted defect `drop_value_condition` at `sp:112-114`).
- IX: on a user step, c1 accepts value keys (`simp:167-168`); on a hidden step, R:INDEX_STEP_VALUE_CONDITION_UNSUPPORTED (F1, fixed: `hull:87-123` reads only the occurrence).
- BR: `core:600-619`; the page writes only `ge`/`le` (`sr:144`).

**Q9, widen_value.**
- B: `es:1679-1692`.
- RF to GC: `rc:208-221`.
- CNT: A↑, as Q1.
- PT: D (`sp:101-102`). The relaxation's cost is read as Q6's (INVALID_COST on a negative one, F5 fixed).
- IX: the conditions and their relaxations reach the store unchanged (`st:417`).
- BR: the relaxed threshold (`app:340`, `sr:162-164`).

**Q10, Nth occurrence.**
- B: `es:1765-1774` (1.1); under profile 1.0, INVALID_CONDITION (`es:1532-1537`).
- RF to GC: `rc:145-146`.
- CNT: A↑, as Q1 (Nth points stay as pass 1's, `cnt:150-151`, inside a request the post-pass re-runs).
- PT: a counted step with its condition (`sp:111`).
- IX: on a user step, c1 leaves Nth targets alone (`simp:167`); a hidden Nth step (`hull:112-120`) ranks coded records only
  (`hull:159-166`).
- BR: `core:526` over reconciled happenings; declared difference "occurrence-envelope" (`par:243-245`). The translator refuses
  it under stated findings (FREE_TEXT_COUNT_UNSUPPORTED, `sr:105-106`), and then the page answers.

**Q11, count within a span.**
- B: `es:1775-1786`; under profile 1.0, INVALID_CONDITION (`es:1532-1537`).
- RF to GC: `rc:145-146`, as 1.1's derived count.
- CNT: decides STEP_CONDITION_UNCERTAIN where `count_narrowed_v1` can (`cnt:1-48, 599ff`).
- PT: a counted step with its condition (`sp:111`).
- IX: A on a user step. On a hidden step, the sub-case depends on its occurrence: with `any`, INDEX_OCCURRENCE_UNSUPPORTED
  (`hull:112-116`); with `first`, the hull accepts it and the store refuses OCCURRENCE_ON_DERIVED_STEP (`es:1763-1764`).
- BR: runs of N happenings (`app:187-199`); declared difference "count-timing" (`par:246-248`).

**Q12, count within the window.**
- B: `es:1775-1786`; under profile 1.0, INVALID_CONDITION (`es:1532-1537`).
- RF to GC: `rc:145-146`, as 1.1's derived count.
- CNT: narrows inside the window (`cnt:13-15`).
- PT: a counted step with its condition (`sp:111`).
- IX: R:INDEX_WINDOW_COUNT_UNSUPPORTED (F2, fixed: `check_request` refuses it; the store would have counted on the hull's
  narrowed window, `hull:269-317`, `st:409-417`). The page never sends this shape: it keeps
  D49's point window (INDEX_PERIOD_COUNT_UNSUPPORTED, `sr:259`).
- BR: counts inside the page's period (`app:190-191`).

**Q13, widen_count.**
- B: `es:1663-1678`; under 1.0 the check falls through to the value check, INVALID_VALUE_RELAXATION (`es:1663, 1679-1681`).
- RF to GC: `rc:193-207`.
- CNT: the widened count is a count tag the post-pass decides (`cnt:9-28`).
- PT: D. The relaxation's cost is read as Q6's (INVALID_COST on a negative one, F5 fixed).
- IX: the conditions and their relaxations reach the store unchanged (`st:417`).
- BR: `app:338, 189`; the translator writes the parent-and-one-fewer pair as one `widen_count` (`sr:165-171`).

**Q14, rise or fall.**
- B: INVALID_CONDITION (`es:1635-1636`).
- RF: `rc:317-345`.
- C: as 1.2 (`cc:99, 171`).
- G and GC: the other steps compile as 1.2 (`gc:349-352`).
- CNT: S, D32's answer stands when a tried tag is a rise or fall (`cnt:150-153`).
- PT: the part keeps 1.2 while a relative step remains (`sp:117-119`).
- IX: c1 skips relative targets (`simp:167`). On a hidden step with `any`, INDEX_OCCURRENCE_UNSUPPORTED (`hull:112-116`); with
  `first`, OCCURRENCE_ON_DERIVED_STEP (`rc:324-325`).
- BR: `core:603-619`; declared differences "relative-baseline" and "measurement-observability" (`par:249-255`, `app:316-319`).

**Q15, widen_factor.**
- B: the relative step is refused first (INVALID_CONDITION); without one, INVALID_VALUE_RELAXATION (`es:1679-1681`).
- RF: `rc:176-191`; a factor that does not widen, FACTOR_RELAXATION_MUST_WIDEN (`rc:189-190`).
- C, G and GC: compiled as 1.2 (`cc:99`, `gc:349-352`).
- CNT: S, as Q14.
- PT: D. The relaxation's cost is read as Q6's (INVALID_COST on a negative one, F5 fixed).
- IX: the conditions and their relaxations reach the store unchanged (`st:417`).
- BR: `sr:159-161`, `app:340`.

**Q16, gene step.**
- B, RF and C: INVALID_CONDITION (`es:1635-1636`, `rc:137-138`).
- G: `gc:325-342`.
- GC: with no gene step, GENE_STEP_REQUIRED (`gc:310-311`).
- CNT: gene points stay, and coverage goes by gene sources (`cnt:425-446`).
- PT: a part with no gene step left falls to 1.3, 1.2 or 1.1 (`sp:117-119`).
- IX: on a user step, A. On a hidden step with `any`, INDEX_OCCURRENCE_UNSUPPORTED (`hull:112-116`); with `first`,
  OCCURRENCE_ON_GENE_STEP (`gc:340-341`). The page keeps D49's point window there (INDEX_ANCHOR_GENE_UNSUPPORTED, `sr:256`).
- BR: `app:209-214`. A gene step's points are expected to equal the store's: a difference has no declared cause and fails the parity test (`par:316-318`, the closed list at `par:922-924`).

**Q17, exclude_kinds.**
- B: INVALID_CONDITIONS (`es:1618-1620`).
- RF: INVALID_CONDITIONS (`rc:118-120`).
- G: INVALID_CONDITIONS (`gc:322-323`).
- C: `cc:70-80, 90-99`; any kind but `mention` is EXCLUDE_KIND_UNSUPPORTED (`cc:78-79`, `cc:54`).
- GC: `gc:305-315`.
- CNT: `cnt:421-448`.
- PT: kept (`sp:111-128`).
- IX: the hull's candidates leave the kinds out (`hull:152-166, 172-173`).
- BR: "Coded records only" (`core:202-204`, `app:178-180`).

**Q18, windows.**
- B to GC: `es:3106` (`_check_window`); a null window gives `excluded` NO_INDEX_WINDOW (`tg:1826-1827`); whole minutes and known
  patients (`st:195-201`).
- CNT: `cnt:629`.
- PT: only windowed patients are examined (`sp:185-188`, `st:450`).
- IX: narrowed (`hull:269-317`).
- BR: —, the page places its own windows (`core:556-579`).

**Q19, index block.**
- B to GC: once narrowed, the matched request is routed like any other (`st:406-417`).
- CNT: runs on the narrowed windows (a count within the window is refused with an index block, F2).
- PT: the hidden steps are fixed in every part, and each sub-request is simplified (`sp:170-172`, `st:449-463`).
- IX: refusals by name: INDEX_MUST_NAME_ITS_RULE_AND_SIDES and INDEX_SIDE_MUST_NAME_A_STEP (`st:179-189`), INDEX_STEP_MALFORMED
  and INDEX_OCCURRENCE_UNSUPPORTED (`hull:87-123`), INDEX_CONCEPT_UNKNOWN and INDEX_EXCLUDE_KINDS_UNKNOWN (`hull:135-149`).
- BR: —, the page places the period with `windowFor` (`core:556-579`).

**Q20, index_anchor.**
- Every column: `—`. In B to IX, the server only echoes `index_anchor` (`st:190-194, 436-437`); no route reads it. Sent with
  an `index` block it is refused, INDEX_ANCHOR_AND_INDEX_TOGETHER (`st:194`), in the server checks (§2). In BR, the in-browser
  matcher never reads it; the page only shows the reason the store echoes (`app:610-617, 1185`).

**Q21, partial.**
- B to GC: on the served path; a sub-request's refusal is PARTIAL_<code> (`st:465-471`).
- CNT: sub-requests go through `sc.match` with the post-pass (`st:460`).
- PT: needs at least two counted steps (`sp:184-188`); MAX_REQUESTS 31 and DEADLINE_S 1.5 give `partial_stopped`
  (`sp:40-42, 206-214`, `st:489-491`).
- IX: the hidden steps are fixed in every part, and each sub-request is simplified (`sp:170-172`, `st:449-463`).
- BR: NC, the rows read "part not computed" (`app:767-769`); the page asks only with two counted steps (`app:727-736`).

**Q22, step alternatives (W4).**
- B to GC: the list is compiled to one name in every `Request` (`es:1641-1650`, `rc:158`, `cc:105`, `gc:359`), or by
  `engine_query` without conditions (`es:1652-1662`); the loader adds the name to each event carrying an alternative
  (`es:1665-1676`, `es:2677, 2722`), and both prunes take the union of the alternatives' summaries (`es:1679-1696, 2620`,
  `gc:526`). A condition entry on the step, or a gene alternative, is ALTERNATIVES_WITH_CONDITION (`es:1618-1625`, run
  by `rc:130`, `cc:103` and `gc:329`); a concept beginning `any-of:` in a request with a list is RESERVED_CONCEPT_PREFIX
  (`sc:63-87`).
- CNT: the post-pass builds the routed module's `Request` (`cnt:416-427`), so it reads the compiled query; a count on
  the step itself is refused as in B.
- PT: a part keeps each step as given (`sp:70` compares a list with no hidden step's concept), so sub-requests carry the
  list and the store answers them.
- IX: a hidden step's concept may not be a list, INDEX_ALTERNATIVES_UNSUPPORTED (`hull:106-107`); user steps are read
  through `_concepts_of`, which flattens a list (`simp:123-129`), and c2 never merges one (`simp:183`).
- BR: A. The editor's "or" control adds alternatives to a finding, diagnosis or medicine step (`n.or` beside `n.concept`;
  up to 64, or the hosted caps from `/api/limits`), the page's own search takes the union (`app:candidates`), and only the
  translator writes the sorted list. NO for a gene or a measurement step, and for a count or an Nth beyond the first on an
  "or" step: `analyse` refuses them, as the store does (ALTERNATIVES_WITH_CONDITION). There is no `node:` relaxation on an
  "or" step.

**Q23, relation end points (W5).**
- B to GC: `from_point` and `to_point` are read by `tg:432` (`compile_constraints`: the constraint's terms take the step's
  start or end) and `tg:109` (`ended_steps`, the one predicate for "this request reads an end"). A step whose end is read
  binds only events that have an end (an exposure, stopped or ongoing; never a point record): the store compiles the
  restriction to a name, `with-end:<concept>` for the concept and for each widening, in W4's `alternatives` map
  (`es:1672-1726`, `es:1469`), tags the loaded events that have an end (`es:1728`), and marks the compiled query a
  `tg.CompiledQuery` (`tg:126`), which only the store makes; a public query naming `with-end:` is RESERVED_CONCEPT_PREFIX
  (`tg:214-224`, `sc:63`), and an event the engine is given that carries one is ENDED_NAME_COLLISION (`tg:2329-2334`). A
  condition entry on the step (a value, a count, a rise or fall, a gene) is END_ON_CONDITIONED_STEP (`es:1641`, run by
  `rc:131`, `cc:104`, `gc:330` and `es:1797`); an Nth step keeps NTH_STEP_HAS_NO_END (`es:1943`). `"end"` on `START` or
  `END` is POINT_ON_ANCHOR, any other point INVALID_RELATION_POINT (`tg:182-183`). Pruning reads the end summaries only where
  both ends are stored (`es:2543`), so it rarely prunes; it is sound either way.
- CNT: the post-pass builds the routed module's `Request` from the compiled query; a count on the step itself is refused as
  in B.
- PT: a part keeps a relation only when both its ends are kept, and `restrict` marks a kept step that the whole request
  end-reads and the part does not (`sp:98-121`), so it still binds courses only; `anchor_identical` never fixes an end-read
  step as the period's own event (`sp:66-81`).
- IX: a hidden step may not be end-read, INDEX_END_UNSUPPORTED (`hull:87-116`); the simplifier's rewrites do not fire on an
  end-read user step or on a relation that names an end (`simp:122-130, 184, 204, 235`).
- BR: A. A medicine step's relation can read the stop (`fromPoint`, `toPoint` on the edge; the editor's "starts / stops"
  choice and its "meets (same day)" and "before" presets, `app:1175`), compiled by `app:314` (`compile`) as the end term of
  the step's candidate, and the page's medicine candidates are courses (`app:252`), so the restriction to events with an
  end holds by construction. An ongoing course ends at the last contact or later here, where the store allows any end after
  the start: the declared `medication-records` cause (§6; the result's drawer says "the stop is not recorded",
  `app:1358`). NO for a step that is not a medicine or an anchor (`analyse`, `app:121`: "only a medicine has a stop"), and
  for a count step: `analyse` refuses it, as the store does (END_ON_CONDITIONED_STEP). The translator refuses an end-read Nth
  step by name, NTH_STEP_HAS_NO_END (`sr:116`), and writes "meets (same day)" as `[0, 1439]` minutes (`sr:160-173`).

**Q24, step duration (W5).**
- B to GC: a duration is one constraint from the step's start to its end (`tg:432`); the step is end-read as in Q23, with
  the same refusals (INVALID_DURATION, `tg:161-163`). `check_request` takes the bounds in whole minutes (`st:164-169`) and
  `store_parity.to_micros` converts them (`demos/mockups/store_parity.py:95-111`). A duration is not
  relaxed. An ongoing course has an end anywhere after its start in the store, so "lasting at most N days" is `possible`
  for it however long it has run, and a stopped course shorter than the bound is `exact`.
- CNT, PT and IX: as Q23.
- BR: A. A medicine node's `lasts` ("lasting … to …" in the editor) is one constraint from the course's start to its end
  (`app:314`), sent as the step's `duration` in grid minutes (`app:495`, `sr:160`). NO for a step that is not a medicine and
  for a count step (`analyse`). No relaxation widens a duration.

**Q25, absence (W6): "no X recorded between A and B".**
- B to GC: the relation `kind: absent` (`{from, to, concept, from_point?, to_point?}`) is validated by `tg.validate_query` (`tg:153`, the cap at `tg:203`) and
  compiled by `tg.compile_absences` (`tg:549`, with `tg.forced_empty`, `tg:537`), not into a constraint: exact is one joint network check per record of X (`tg:638`), possible the
  empty-period branch and then a staircase over independent records, with branching over records linked to the binding or to
  each other, each check one step of the search budget (`tg:706`; a spent budget is `unresolved`, never `none`). The store loads the
  records of X beside the steps' events (`es.load_concepts`, `es:3116`), never as candidates, coverage or pruning terms, and Option F's
  derived loaders do the same. An end of the absence that is a step with a condition entry (a value, a count, a rise or fall,
  a gene, an Nth occurrence) is ABSENCE_ON_CONDITIONED_STEP, refused where END_ON_CONDITIONED_STEP is (`es:1659-1666`, `es.refuse_absences`, run beside `es.refuse_end_points`, `es:1645`). A record of X left out of the source that could lie in the period withdraws a decided
  answer to `unresolved`, reason ABSENCE_EXCLUDED_RECORDS (`es.apply_absence_rules`, `es:3274`), and every result with an absence
  lists in `absence_unobserved` (`es:3348`) the absences whose period no source recording X observed. The reference store, the prepared
  reference and the SULO route refuse an absence, ABSENCE_UNSUPPORTED (`execution_store_reference.py:439-445`, `trajectory_graph_sulo.py:397-401`).
- CNT: the post-pass builds the routed module's `Request` from the compiled query; a count on an end of the absence is
  refused as in B (the count step is an endpoint with a condition entry).
- PT: a part keeps a relation only when both its ends are kept (`store_partial.restrict`, `sp:98`, the filter at `sp:115`), the rule that keeps an absence too.
- IX: an absence that names steps only (user steps or the hidden steps) is answered. An absence with a `START` or `END` end is
  refused by `check_request` (`st:214`, `simp:159`, `simp:199`), INDEX_WINDOW_ABSENCE_UNSUPPORTED (`by: server`): the index rewrite shifts only the `min` and
  `max` of a relation and rewrites only its `from`, so it would lose the anchor's offset. The refusal is the same code the
  page's `analyse` gives; the cell has the request answered (no case name) and the request refused (`@anchor-endpoint`).
- BR: A. An edge `rel: 'absent'` (`{from, to, concept, or?, fromPoint?, toPoint?}`; `from` and `to` are steps or the anchors) is
  read by the page's own search (`app:479` `absenceDecision`, called from `search`, `app:565`, at a full binding; the drops `app:466` and `app:471`). The records of X are the page's candidates for
  X (`candidates`, so "Coded records only" leaves mentions out, and a medicine's courses end at the last contact or later); a
  record that is also a bound step is one record with shared variables. Exact: no record can lie inside in any world the
  recorded ranges allow. Possible: the empty period, or a staircase over the records that share no variable with the binding or
  another record of X (the engine's independence rule, B2), branching over the others, after dropping every record no world
  puts inside; each possible-phase check spends one step of the page's search budget, so a spent budget is "search stopped",
  never "no match". The page picks one candidate for a `first` or `last` step before it matches
  (`pickOccurrence`, by the best estimate of the start) and sends the engine `any` steps over those candidates, so it has no D30
  order rule and no D35 split: the engine's coupling (`_ABSENT_COUPLES`), end-read (B1, `during_from`) and split-gate rules have
  no counterpart in it, and a `first` step's candidate is a real event with its own end range, never an envelope point (the
  declared `occurrence-envelope` cause). The one drop that is an identity everywhere is on the page: an absence from P to Q
  beside an `after` from Q to P at the same points, a least gap of 0 or more (`forcedEmpty`); an absence with no record in the
  patient is left out. The first-own drop is not, since the page's `first` is a best estimate and a later record may start
  before it. `analyse` leaves an absence out of the cycle test, the shape
  and the order. The same candidates go to the engine as events named for the absence, and the translator
  (`sr:109-114`, `sr:132-141`, the index guard `sr:176`, the concept rewrite `sr:199`) writes the relation with X itself, the engine route (`app:686`) with the records named `absent:<k>`. NO for an endpoint that is a count, an Nth beyond the first, a
  measurement or a gene (`analyse`, named ABSENCE_ON_CONDITIONED_STEP as the store's), for an absence of a gene or a
  measurement (`analyse`), and `NO:INDEX_WINDOW_ABSENCE_UNSUPPORTED` for an anchor end beside an index window (`analyse`, by the
  same name as the server: the page's translator never sends it, so `indexRewrite` never meets an absence anchor). The page
  says "no X recorded between A and B"; a store result flagged `absence_unobserved` reads "no source recording X observed this
  period" (the page's own search has no coverage notion, the declared `coverage` cause); it never says "X did not happen".
**Q26, documented absence (W17): "X documented absent".**
- B: a step with `polarity: "absent"` binds only negative records: a letter's mention asserted absent of the patient, of a
  concept that is not a gene, in a performed, unsuperseded note, at its own date; a genetic report of no relevant variant,
  benign or likely benign before the record's first finding or unclassified report. The dispatcher (`store_conditions`)
  sends the request to `store_negatives`, which reads them from the sidecar beside the snapshot (`<snapshot>.negatives/`)
  and answers inside `tg.negatives_loaded()`; a `none` stands only where a source documenting absences of X covers the
  window (`not_comparable` otherwise). The engine refuses a condition entry on the negative step
  (NEGATIVE_STEP_CONDITIONED), its end read by a point, a duration or `during` (NEGATIVE_STEP_HAS_NO_END), a list
  (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED) and a widening of it (NEGATIVE_STEP_WIDEN_UNSUPPORTED); any step condition entry
  elsewhere is NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED (Q6). A request without a negative step takes none of this.
- RF, G, GC and CNT: each route's request carries a step condition entry (the keeper, the gene step's condition, the counted
  companion), so it is refused NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED.
- C: profile 1.3 without step entries is answered; under `exclude_kinds: ["mention"]` the letter negatives are left out
  (letters document nothing), gene negatives stay.
- PT: a part keeps the negative step's polarity (`store_partial.restrict` copies the steps whole), and each sub-request with
  the negative step goes through the dispatcher as the full request does. In `partial.steps`, "absent" means not found.
- IX: refused by `check_request`, INDEX_WINDOW_NEGATIVE_UNSUPPORTED (`by: server`), before `index_hull.narrow`, and by
  `index_simplify.simplify` for a caller that bypasses the server: the narrowing reads only the main postings, which hold no
  negative record.
- BR: the step editor's "documented absent" (W17 commit 5): the page's own search binds only the patient's negative items
  (`core.js` `negativeItems`, the store's rule: letter negations at their note's date, gene reports before the record's first
  finding), of the step's concept or a concept under it, letters left out under "Coded records only"; the engine route sends
  them as events with `polarity: "absent"`, the translator writes `polarity: "absent"` on the step and nothing on a positive
  one. NO, by the store's codes, in `analyse` and in the translator before sending: an occurrence beyond first or last, or a
  count, on the step (NEGATIVE_STEP_CONDITIONED), its stop or duration read, or "while taking" from it
  (NEGATIVE_STEP_HAS_NO_END), alternatives (NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED; the editor offers no "or"), and a window
  set from an event (INDEX_WINDOW_NEGATIVE_UNSUPPORTED). The page offers no widening of the step. It says "X documented
  absent", what a source wrote, never that X did not happen; differences from the store are the declared `coverage`,
  `excluded-records`, `order-uncertain` and the positive steps' own (`test_negatives_page.cjs`).
<!-- evidence:end -->

## 5. Findings: answered wrongly today

Each finding was pinned by a test that asserts the behaviour; its failure message reads "Fn fixed? Update
docs/query-surface.md §5 and the grid." All seven were deferred to roadmap W4, which fixes them one commit each by refusing the
shape by name; a fixed finding is marked so and its test asserts the refusal. F1 to F5 returned wrong statuses; F6 and F7 were
answered 500 INTERNAL_ERROR instead of a named refusal.

All seven could only be reached by shapes the page's translator never writes. F1 to F4 need an `index` block shaped in a way
`store_request.js` never writes: across every census and template case, the only conditions on a hidden step carry the key
`occurrence`, no relaxation names a hidden step, and no count within the window comes with an `index` block. F5 needs a
negative cost, F6 a query without `relations` and F7 a cost with a non-ASCII digit, none of which the page sends. The hosted
`/api/trajectory-store/match` is anonymous and public, so any caller could send them; the data are synthetic, so the impact is
low.

- **F1. A value condition on a hidden index step is ignored by the narrowing. Fixed in W4: refused INDEX_STEP_VALUE_CONDITION_UNSUPPORTED.**
  - `index_hull.hidden_steps` (`hull:87-123`) reads only the hidden step's occurrence, so the range of a `first`, `last` or Nth
    step is taken over every event of its concept, not only over the events that meet the condition. The narrowed side can
    then exclude every world in which the conditioned event places the period.
  - Unsound on the END side for every occurrence, and on the START side for `last`. Sound for `first` or Nth on the START
    side, because the hull's earliest candidate is no later than the conditioned one.
  - `index_simplify` does not simplify a conditioned hidden step (`simp:155`), so the narrowing is the only cause.
  - Honouring it needs narrowing over the conditioned events only, per Nth rank, and the page never sends it. So
    `check_request` refuses a request whose `conditions.steps` gives a step the `index` block names any value key (`unit`,
    `eq`, `gt`, `ge`, `lt`, `le`), Nth hidden steps included: INDEX_STEP_VALUE_CONDITION_UNSUPPORTED, `by: server`. A hidden
    step's `occurrence` alone is unchanged, and a count, relative or gene condition on one keeps its own refusal.
  - Pinned (Q8 × IX @hidden-step): the period's end at the first weight of at least 15 kg, a seizure before it, is refused (it
    went `exact` without the block to `none` with it). A second pin: an Nth-2 hidden END step with a value condition.
  - The hull's docstring says the request then "matches exactly what it matches over the base window" (`hull:17-19`).
- **F2. A count "within the window" reads the narrowed hull. Fixed in W4: refused INDEX_WINDOW_COUNT_UNSUPPORTED.**
  - With an `index` block, the store gets the narrowed window (`st:409-417`), so the count runs from the hull's start.
  - The right reading counts within each world's period, which is W6-sized; so `check_request` refuses a request with an
    `index` block and any `count.within: "window"`, INDEX_WINDOW_COUNT_UNSUPPORTED, `by: server` (not the page's
    INDEX_PERIOD_COUNT_UNSUPPORTED, `sr:259`, which names a different shape).
  - Pinned (Q12 × IX): at least three seizures within the window, the start at the first Dravet diagnosis, coded only, is
    refused; it was `exact` without the block and `none` or `possible` with it. Without the block it is answered, and a count
    within a span beside the block is unchanged.
- **F3. A relaxation on a hidden step that c2 merges is refused INVALID_RELAXATION_FIELDS. Fixed in W4 with F4: refused INDEX_STEP_RELAXATION_UNSUPPORTED.**
  - c2 (`simp:176-199`) checks that the user step is not named by a relaxation, but not the hidden step. After the merge, the
    relaxation names a step that no longer exists, and the engine refused the rewritten request (`tg:125`), `by: store`.
  - Now `check_request` refuses it earlier and under the right name (see F4). Pinned (Q6 × IX @hidden-step-merged): refused,
    `by: server`; without `index`, the same request is answered.
- **F4. A `widen_concept` on a hidden step is ignored by the narrowing. Fixed in W4 with F3: refused INDEX_STEP_RELAXATION_UNSUPPORTED.**
  - The hull's range key (`hull:156-172`) uses the step's own concept only; c3 (`simp:201-251`) checks relaxations on relations,
    not on steps. With F1: the hull read neither a widened concept nor the step's conditions. The hull and c1/c3 would have to
    range over every tried concept, and the page never sends it.
  - Now `check_request` refuses any `widen_concept` (query) or `conditions.relaxations` entry whose `step` is a step the
    `index` block names: INDEX_STEP_RELAXATION_UNSUPPORTED, `by: server`. A relaxation on a user step, and the `extend_max` of
    a relation (shifted with it, `sr:353`), are unchanged.
  - Pinned (Q6 × IX @hidden-step-widened): the hidden first Dravet diagnosis widened to DEE (cost 0.5, budget 1), a seizure
    after it, is refused (it went `relaxed` without the block to `excluded`, INDEX_ANCHOR_NOT_RECORDED, with it).
- **F5. A negative integer cost is accepted, and buys relaxations above the budget. Fixed in W4: refused INVALID_COST.**
  - `trajectory_graph._cost` accepted any `int` (`tg:73-75`), for `budget` and for every relaxation's cost, the condition
    relaxations' included (they reach the engine as relaxations, `es:1690, 1726`). Sets are kept when their total is within
    the budget (`tg:1806-1807`), so a relaxation of cost −1 paid for one of cost 1. It also got past the hosted budget cap,
    which the server checks only against `budget` (`server.py:616-633`).
  - Now `_cost` takes an `int` only when it is not negative, so every route and the engine refuse it, `INVALID_COST`, `by:
    store`. Pinned (Q6 × B, RF, C, G, GC and IX @negative-cost): an `extend_max` of cost 1 at budget `'0'` beside a
    `widen_concept` of cost −1 is refused; without the `widen_concept` it is answered and not tried. The agreement test pins a
    `widen_value` of cost −1 and a budget of −1 as refused.
- **F6. A query without `relations` is answered 500 INTERNAL_ERROR. Fixed in W4: refused RELATIONS_REQUIRED.**
  - `store_parity.to_micros` reads `query['relations']` (`store_parity.py:97`); the engine and `check_request` allowed the key
    to be absent. The KeyError was not a refusal, and the server answered 500 INTERNAL_ERROR (`server.py:522-523`).
  - Now `check_request` refuses it first, RELATIONS_REQUIRED, `by: server` (`store_trajectory.py:152`). The schema requires
    the key. Pinned by the agreement test.
- **F7. A cost with a non-ASCII digit. Fixed in W4: refused INVALID_COST.**
  - `trajectory_graph._cost` tested `str.isdigit()` (`tg:73-75`), which admits non-ASCII digits: `"²"` then failed in `Fraction`
    with a ValueError that carries no code, answered 500 INTERNAL_ERROR, and `"١"` (Arabic-Indic one) was read as 1.
  - Now `_cost` also requires `value.isascii()`, so both are refused, INVALID_COST, `by: store`; `"1."`, `".5"` and `"0.5"` are
    unchanged. The schema rejects both. Pinned by the agreement test.

**Where the fixes were made** (roadmap W4, a commit each): F5 and F7 in the engine's `_cost` (`trajectory_graph.py:73-75`);
F1 to F4 and F6 in `store_trajectory.check_request`, which refuses each shape by name (`by: server`). The bound reports the W4
plan names are regenerated.

## 6. The in-browser matcher's role

The page matches in the browser (`app.js` `matchPatient` and `search`, with `core.js`) when the store is not chosen, and it
uses the same definitions the translator turns into served requests (`trajectory/store_request.js`). Column BR records what
that matcher does with each feature. It is not a route of the store: where it answers differently from the store, the cause
is named in `test_store_parity.cjs` (`EXPECTED`), and `test_query_surface.cjs` checks the column against the page's code. The
matcher tries relaxation sets of one or two at a total cost up to 1, with a fixed search budget, so a served request can
reach answers the page alone does not.

**Ongoing courses (W5).** A medicine course with no recorded stop is read differently by the two routes. The store gives an
ongoing course an end at any time after its start, so "after it was stopped" and "lasting at most N days" are `possible` at
best for it. The page's own matcher ends an ongoing course at the last contact or later, so only events at or after the last
contact can match "after it stopped". The same question can then give different answers depending on which route answers; the
page says "the stop is not recorded" where a result rests on an ongoing course. This is the declared `medication-records`
cause in `test_store_parity.cjs`. "Meets" is the same instant on the server (`min = max = 0` from an end) and the same day on
the page, which writes `[0, 1439]` minutes for it ([api.md](api.md)).

**Absences (W6).** Two declared causes. `medication-records`: as for ongoing courses above, an ongoing course overlaps any
period that starts after its start, so the store gives at best `possible` where the page, which ends an ongoing course at the
last contact or later, can say `none`. `absence-dispensings`: the store reads each dispensing as a point record of X, while
the page folds dispensings into courses, so a dispensing outside any course can lie in a period on one route and not the
other.

The page also refuses an absence of a gene or a measurement (`ABSENCE_CONCEPT_UNSUPPORTED`, a translator and page code, not a
server code): neither has a period to lie in, and the server would read a concept with no records as "nothing recorded". It is
a refusal, not a cause: no patient gets two answers. `REFUSALS` in `test_store_parity.cjs` holds both rows.

## 7. Other profiles, side by side

| Profile | Relaxation semantics |
|---|---|
| The surface | Named relaxations (`widen_concept`, `extend_max`, `extend_grace`, `widen_value`, `widen_count`, `widen_factor`), each with a non-negative cost. Sets are tried in order of total cost, then size, then id, with at most one relaxation per step or relation, up to `budget`. The first set admitting a binding is reported with its certainty (`docs/trajectory-graph-profile.md:64, 69`) |
| The point-anchor oracle (`reference_oracle.py`, specification 2.4) | A relaxation-count budget (0 to 2) and a total-cost budget (`reference_oracle.py:35-39`). Temporal relaxation is priced continuously (`reference_oracle.py:60-72`). Reviewed concept alternatives carry a semantic cost (`addenda/specification-2.4.md:85-92`) |
| Robust relaxation (`robust-temporal-relaxation-1.0`) | Catalogue options that are complete modifications, not combined, up to 16, with a cost budget and a changed-target budget. Only certain bindings qualify: there exist an option and a binding that hold for all feasible timelines (`docs/robust-temporal-relaxation.md:22-55`) |

The two profiles above keep their semantics. The two older interval profiles have no relaxation. They answer with
fixed-witness certainty, exactly as the surface engine does, and are translated into the surface by
[`interval_bridge`](interval-bridges.md) (W10):

| Profile | Relaxation semantics |
|---|---|
| Bounded interval (`bounded-interval-query-1.0`) | None. Certain: some binding of distinct events holds in every feasible source timeline; possible: in some. Bridged, except scopes whose source constraints the minimal bounds do not imply (DD1) |
| Extended interval (`extended-interval-query-1.0`) | None, with the bounded profile's certainty. Bridged, with the same exception |

## 8. Known lenience

**The server answers what the schema rejects** in two places. The agreement test pins each as "the schema rejects, the
server answers", and checks that the server reads each spelling exactly:
1. the cost spelling `"1."` (a trailing point), in `budget` and in any relaxation's `cost` (`tg:73-75`);
2. decimal spellings in value conditions beyond the schema's plain form, such as `".5"`, `"1e3"` and `"+1"`, which the
   measurement decimal rule admits (`patterns/series_values.py:21`).

A negative integer cost was not a lenience but a defect (F5, fixed in W4: INVALID_COST), and so was a non-ASCII digit in a cost (F7, fixed in W4: INVALID_COST).

**The schema accepts what the server refuses by name.** This is the allowed direction, since the schema is structural. The
agreement test pins each:
- a JSON number with a zero fraction, such as `1.0`, for a time, an offset or `search_budget` (JSON Schema counts it as an
  integer; the server refuses TIME_MUST_BE_WHOLE_MINUTES or INVALID_SEARCH_BUDGET);
- `eq` with another bound, or two lower bounds, and a unit with surrounding spaces (INVALID_CONDITION);
- a decimal longer than 64 characters (INVALID_CONDITION_VALUE);
- the semantic checks: a condition or a relaxation on an unknown step (UNKNOWN_CONDITION_STEP, INVALID_RELAXATION_FIELDS), a
  hidden step with occurrence `any` (INDEX_OCCURRENCE_UNSUPPORTED), a relative factor of 0 (INVALID_FACTOR), and the other
  named refusals of §4.2.

The agreement test also holds 17 malformed bodies, each rejected by the schema and refused by name with its code and `by`.

## 9. How the table is kept true

- `demos/mockups/test_query_surface.py` (CI: the mockups workflow, through `unittest discover`):
  1. the schema is valid 2020-12, with its `$id`, its `x-api-version` and its line in the wheel's file list;
  2. every request the page sends (`e3d_requests.cjs`, the census and the templates) fits the schema, with and without
     `partial`, and the census holds every feature the schema describes;
  3. the agreement test (§8) and the refusals that fixed F5, F6 and F7;
  4. every triple of the grid in columns B to IX has a request and gives its verdict; the triples are exactly the requests
     plus the ones not run (`—`); every row's evidence names every column; the counts line above is the parser's.
- `demos/mockups/test_query_surface.cjs` (CI: the mockups workflow) reads column BR from the grid and checks it against the
  page's code.
- A change to a route, to the schema or to the page's translator that moves a verdict fails one of them. Change the grid, the
  evidence and the test together.

## 10. The decision

Decision (the coordinator's, 2026-12-19; roadmap decision 1, revisable by the owner): the served request form is the
project's one query surface. Language features are added to it, as minor versions of the API (W4 to W7). Two other request
forms are served today:
- the local engine route (`POST /api/trajectory-graph/match`, `{query, patients}`, not hosted) takes the surface's query on
  events the caller supplies (`api.match_events`), so it is the surface, not an older form (W10 decision D2);
- the store-query page's form (`POST /api/store/match`, hosted) is an older form, not extended, outside W10 and with no item.

The older interval profiles (`bounded-interval-query-1.0`, `extended-interval-query-1.0`) are bridged to the surface under
W10 by a translator that refuses by name what it cannot express ([interval-bridges.md](interval-bridges.md)).
