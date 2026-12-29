# Roadmap

Status: proposed 2026-12-19, at main 447f7ae. This page orders the remaining work and replaces the roadmap table in the [design document](design.md) §11. Each step is recorded in the [engine increment log](decisions/engine-increment-log.md), and each log entry names the roadmap item it implements.

## In short

1. Next comes one written-down query surface and a small, versioned engine API, followed by four additions to the trajectory language: "A or B" within a step, timing measured from when an event ends, "no X recorded between A and B", and (only if needed) "two different events".
2. After that come the trajectory workspace (index windows and terminology search), a study estimating how much the sources fail to record, bridges from the older interval profiles, and time normalization.
3. The full MIMIC-IV study, clinical mapping review, the usability study, the ADNI/FHIR adapter and SULO adoption wait on partners or data.
4. The coordinator runs the work in order under the owner's delegation. The owner is asked four things, each when its item comes up:
   - the OK for each change to answers on the hosted site;
   - the wording of "not recorded" answers;
   - which page is the trajectory workspace;
   - whether and how to publish the package.
5. Hosting phase 2, the stricter coverage rule and the phenotype timer stay parked. Each has a stated condition that would reopen it.

## Glossary

| Term | Meaning here |
|---|---|
| Agent-day | A rough unit of implementation effort by one coding agent, including review rounds |
| Bench | The one measurement machine. A timed or seeded run takes it exclusively (the bench lock) |
| Ruled measurement | A measurement whose pass/fail rules are fixed and reviewed before it runs, on seeds never used before |
| Stale report | A committed report that binds a file the change modifies. It must be rerun in the same pull request, or CI fails |
| Gate | What must happen before an item can start: nothing, an owner decision, a partner, or data |
| Ship | Merge to main, then an image release, then a pull request to the services repository that the owner merges. Only then does the hosted site change |
| Served answer | What the hosted trajectory page shows for a query |
| Coded records only | The page's default evidence setting: clinical-note mentions are left out of every step |
| Facade | One small module that other code calls, in place of reaching into the engine's internals |

Ids: W1 to W16 are this roadmap's items. D, E and C numbers are entries in the engine increment log. T, O, S, A, E, R and C numbers with an issue meaning are in [issues](issues.md). FR, NFR, UI, TRP, TIME, CLIN and UC are requirement ids from [completion](completion.md). Where the log's C1 (the coverage-rule study) and the issues page's C1 (patient-level quality) could be confused, this page writes "the coverage rule (log C1)".

## Where things stand

- **Hosting is decided.** Phase 1, the public synthetic demo on ids3, is live as 0.2.7. Phase 2 (sign-in, and the MIMIC-IV demo for approved users) was deferred by the owner on 2026-12-19.
- **Execution store stage 2 is done.** The MIMIC-IV demo goes through the SULO adapter into the store, with inputevents and chartevents.
- **How the hosted trajectory page answers.** Through the execution store and the trajectory-graph engine, and through its own in-browser matcher when the server cannot answer. The served path does not answer queries with the point-anchor oracle, the exact-interval, interval-cohort or bounded-interval profiles, or the Rust semantic support. The server process loads several of these as MIMIC ingest data types, and nothing on this roadmap changes them.
- **Recently merged, with nothing pending:**
  - partial matches ("matches k of n steps", D61 to D61c);
  - reports binding all the code their producer loads (D62 to D62b).

## Decisions taken (the coordinator's, 2026-12-19, revisable by the owner)

1. The served request form is the project's one query surface. The older profiles are bridged to it, not extended.
2. The API exposes the request and answer form, not the graph. Answers carry evidence identifiers that lead back into the graph. `schemas/openapi.json` (OpenAPI 3.1.0, contract version 2.0.0, describing 14 paths nothing serves) is kept byte-for-byte and marked historical in `docs/architecture.md` §8 and in `docs/api.md`. Closing issue A1 or A2 is left to the owner: A1 stays open while that contract is unserved.
3. "Two different events" is built only when a real template needs it.
4. `addenda/` stays at the root.

## The plan

| Id | Item | Needs the owner? | Hosted? | Size (agent-days) |
|---|---|---|---|---:|
| W1 | Roadmap and documentation refresh | no | yes (roadmap page) | 0.5–1 |
| W2a | Composition table and request schema | no | no | 1–1.5 |
| W2b | The served form declared the query surface | no (decision taken) | no | 0.5 |
| W3 | Public engine API 1.0 | no | no | 2–3 |
| W4 | "A or B" within a step | ship OK | yes | 5–7 |
| W5 | Timing from an event's end, and durations | ship OK | yes | 4–6 |
| W6 | "No X recorded between A and B" | wording decision, ship OK | yes | 8–11 |
| W7 | Two different events | only on a real need, ship OK | yes | 4–6 |
| W8 | Trajectory workspace: index windows and terminology search: **implemented 2026-12-28 on the hosted pages**, 0 reports staled (`workspace_server.py`, `concept_search.py`, `trajectory/workspace.js`; log W8) | which page (hosted pages, recommended and taken), ship OK | yes | 5–10 |
| W9 | Estimating what the sources do not record (MIMIC-IV demo): **done 2026-12-28**, evidence only (`verification/w9-capture-report.json`; log W9). A drug rerun, W9b, was not run: its outcomes follow from W9's published counts (log W9b) | a heads-up (given) | no | 5–8 |
| W10 | Bridges from the older interval profiles: **done 2026-12-28**, tests only (`docs/interval-bridges.md`; log W10) | no | no | 4–6 |
| W11 | Time normalizer and calendar age: **done 2026-12-28**, tests only (`docs/time-normalizer.md`; log W11) | no | no | 4–6 |
| W12 | Full MIMIC-IV study | partner and data | no | — |
| W13 | Clinical mapping acceptance | partner | no | — |
| W14 | Usability study | partner | no | — |
| W15 | ADNI and FHIR adapter | partner and data | no | — |
| W16 | SULO adoption | partner | no | — |

**Cost and checking**, for the items the coordinator runs:

| Id | Bench time | Reports staled | Checked by |
|---|---|---:|---|
| W1 | none | 0 | review |
| W2a, W2b | none | 0 | tests |
| W3 | none | 0 | tests (the test-count report and status are updated) |
| W4 to W7 | 1–1.5 h ruled job plus 3–5 h regeneration, each | 44 | ruled measurement on fresh seeds |
| W8 | none | 0 (new modules and a new page script; see W8) | tests, page parity and byte identity with the merge base; ruled only if served answers change |
| W9 | 1–2 h | 0, if kept out of the served store | an analysis plan fixed and reviewed before it runs |
| W10 | none | 0, as new modules | differential tests |
| W11 | none | 0 as a new module; 39 to 47 if the bounded profile changes | conformance tests |

The 44 are the reports bound by the store, engine, served route and page files: D46, D47, D49, D52d, D60, D61, D61c, E0b to E3d, and the store's MIMIC-demo and scaling reports. Some of their reruns read the letter sets kept outside the repository. Seed ranges 7601–7660 and 7901–7960 were released unused.

## Rules for every item

- **Ship.** A change to served answers merges only with the owner's OK. It reaches the hosted site only through an image release and a services pull request that the owner merges.
- **Before the bench is spent.** For W4 to W8, the coordinator shows the owner the item's scope before its ruled job. Otherwise bench time may be spent on a feature the owner later declines.
- **Existing answers do not move.** For W4 to W7, every request that does not use the new feature gets a byte-identical answer, and every regenerated report equals its committed figures. D61 reproduced 27 of 27 this way. Any difference is a finding.
- **Three places to build each feature.** Each language feature is built in the engine, in the store, and in the page's own in-browser matcher (`trajectory/app.js` `search` and `matchPatient`, with `shared/core.js`), or refused there by name. The page parity tests (`test_engine_parity.cjs`, `test_store_parity.cjs`) decide. The in-browser matcher answers on the static image, when the store refuses a request, and on a hosted cap or time-limit refusal. A refusal there means no answer, so the page must say so.
- **One regeneration for two features.** W4 and W5 may be built on one branch and regenerated once, if the owner OKs both together.

## Items

### W1. Roadmap and documentation refresh
- This page and design §11 and §12.
- Pointers from `README.md`, `docs/README.md` and `docs/status.md`.
- Corrections:
  - status's D61c line;
  - design §10.4's hosting paragraph;
  - issue T2's text, which omits `extended-interval-query-1.0` (all 13 Allen relations over bounded times).
- The mockups' roadmap page (`demos/mockups/roadmap/index.html`) is rewritten. It is copied into the hosted image, so it changes the site with the next image release.
- Any other cleanup that stales no report goes here. No CI flake is known today; a flake that appears gets its own fix that stales nothing.

### W2a. Composition table and request schema
- **Goal:** know, before adding anything, how each feature combines with each way the store answers.
- **Scope:**
  - `docs/query-surface.md` with a table: each request feature against the store's four route modules (base, rises and falls, coded only, gene steps with and without coded only), the counts pass, partial matches, the index-window rewrite, and the page's in-browser matcher;
  - each cell marked answered or refused by name;
  - a JSON schema for the request `{query, conditions, windows, index, index_anchor, partial}`;
  - a test that the schema accepts every page template and census request, and that every cell is exercised.
- **If the schema goes under `schemas/`,** it is added to the wheel's contract files and to `.github/scripts/expected-wheel-files.json`.
- **Not in scope:** changing any route.
- **Risk:** the table may expose a combination that is answered wrongly today. That would be a finding, fixed under its own item.

### W2b. The served form declared the query surface
- Records the coordinator's decision 1 in `docs/query-surface.md`, design §2 and issue T1.
- The point-anchor oracle and robust relaxation keep their own priced semantics, described side by side with the surface's.

### W3. Public engine API 1.0
- **Goal:** a small, stable way for other code to run a query and read results and evidence.
- **The facade:** `patterns/api.py`, with `API_VERSION`. It matches events with the trajectory-graph engine, opens a store, matches a surface request through `store_conditions.match`, and reads the evidence.
- **Internal marking:** done by declaration in `docs/api.md` and checked by a test that pins the facade's names.
- **Changelog:** `docs/api-changelog.md`.
- **REST:** an OpenAPI 3.1 description of the endpoints the mockup server actually serves, checked against its routes by a test.
- **Constraints:**
  - `patterns/__init__.py` is not edited. It alone stales 66 reports, plus 9 that CI reproduces.
  - Modules are not renamed and gain no `__all__`.
  - The facade imports modules and calls `module.function` at call time. It never imports a function, or `mention_layer`, by name. Three measurement tools scan the tree for exactly that: the count and coded-default benchmarks, and the E1 tools.
- **Not in scope:**
  - switching `server.py` over to the facade, which is done in W4 and costs nothing extra there;
  - moving the index-window rewrite out of `demos/mockups/`;
  - publishing.
- **Check:** the facade gives byte-identical answers to direct calls on the fixtures and the census.

### W4. "A or B" within a step
- **Goal:** "valproate or levetiracetam" as one step, which the terminology search can produce from several selected codes.
- **Scope:**
  - a step lists alternatives, and "first" and "last" range over all of them;
  - the store's candidate filter, time pruning and coverage take the union;
  - base and coded-only requests answer; gene steps, rises and falls, and counts refuse by name at first;
  - the in-browser matcher takes the union of candidates, or refuses;
  - the page's step editor.
- **Separate commits in the same branch:**
  - **The hosted step cap (I2).** It counts the hidden index steps against the stated limit of 6. So a Graph with a sixth user step, or with an event-placed end, is refused hosted (with a visible "in-browser fallback" label) although it looks within the limit. It is kept separable so that it can ship alone if W4 stalls.
  - `server.py` switched over to the facade.
  - `match_worker.py`'s docstring, which still says the store reads its snapshot through views. It has the same 18 binders as `server.py`.
  - **The `e0c_measure` `fidelity_case` correction** ruled in the E0c entry. The conjunct `record_ids_and_dates_equal` is restricted to the kept records, plus a check that the dropped records are exactly the non-visit notes. On rerun this flips E0c's committed `met: false` fields; record it.
  - The engine per-snapshot memo, only if W4's latency rule needs the margin.
- **The deferred runtime recorder (D62b)** is reconsidered in W4's plan, because W4's regeneration reruns the families that made it costly.
- **Not in scope:** alternatives between sub-trajectories, and value conditions on alternatives.
- **Risks:**
  - coverage stays as lenient as the coverage rule (log C1) is today: some source of either concept must cover the period. Say so; do not reopen it;
  - a hosted request with alternatives that hits a cap falls back to the in-browser matcher.

### W5. Timing from an event's end, and durations
- **Goal:** "a seizure within 7 days after valproate was stopped", plus before, meets and bounded durations.
- **Scope:**
  - relation endpoints may name an event's end;
  - duration bounds;
  - time pruning on the stored end summaries (only the upper end is stored, so it is weaker but still sound);
  - the page's relation editor and the in-browser matcher, or a refusal there.
- **Not in scope:** disjunctions between steps.
- **Risk:** a step related through both its start and its end, with nested exposures, is the "while taking" class, which is not polynomial. It adds no harder class than `during` already brings, and uses the same budgeted search. Expect more `unresolved` results on exposure-heavy patients.
- **The ruled rules include a bar on the `unresolved` rate.**

### W6. "No X recorded between A and B"
- **Goal:** "no anti-seizure medicine recorded between the first seizure and status epilepticus".
- **Owner decision, asked before the page part:**
  - the wording;
  - the case where no source that records X observed the period. Recommended: answer as usual, flagged "no source recording X observed this period".
- **Scope:**
  - possible and exact over uncertain times;
  - a budgeted search that reports `unresolved` when spent, never `none`;
  - excluded records of X inside the period leave the result undecided;
  - the evidence setting decides whether a note mention counts as X;
  - partial matches drop an absence together with its endpoints;
  - the small-case checker defines absence in every world;
  - the in-browser matcher builds it or refuses it.
- **Not in scope:** any claim that X did not happen, and changing the coverage rule (log C1).
- **Risk:** this is the largest language item. Expect latency and more `unresolved` results on wide periods.

### W7. Two different events
- **Goal:** two steps that must bind different events (unordered, same concept).
- **Gate:** only when a template needs it; most such questions are already answered by counts and Nth occurrences.
- **Risk:** the problem is NP-hard, so it needs a budgeted search.

### W8. Trajectory workspace with index windows and terminology search
- **Owner decision:** which page is the workspace for trajectory questions.
  - The hosted mockup pages are recommended. They already have two-ended index windows and in-browser terminology search, and they match through the store.
  - The research workspace in `app/` still answers trajectories with the fixed three-step oracle.
- **If the hosted pages:**
  - terminology search on the server over the store's concept closure;
  - the pairwise shared and unique view;
  - data-quality evidence on each event.

  The server endpoint needs hosted caps and a security review in the style of D50 and D50d.
- **Reports staled:**
  - 45 if the server part changes `server.py` (45 committed reports bind it by digest, as they bind `store_trajectory.py` and `match_worker.py`; this row said 18 before W8 counted them);
  - 61 if the page code changes `app.js` or `core.js` (61 bind each, and `store_request.js`);
  - 0 if the server part goes into new modules and the page work into a new script file loaded from `index.html`.
- **Done 2026-12-28 (hosted pages), 0 reports staled:** `server.py` unchanged; the routes in a new `workspace_server.py` (the image's entry point) over a new `concept_search.py`; the page work in a new `trajectory/workspace.js`, one line in `index.html`. Every existing answer is byte-identical to the merge base's (T-B1). Engine increment log, "W8".
- **If `app/`:** its trajectory route moves to the facade (W3).
- **Risk:** scope creep. Hold to the three named features.

### W9. Estimating what the sources do not record
- **Goal:** evidence, and only evidence, for the owner's "estimating unrecorded data". Does a source that observes a period record what happens in it? The coverage rule and "not comparable" rest on that assumption.
- **Scope:**
  - two-source agreement (capture-recapture) on overlapping sources of the open MIMIC-IV demo, such as charted creatinine against `hosp/labevents` and infusions against `hosp/emar`;
  - estimated capture per concept and source, with intervals and the independence caveat;
  - aggregate counts only.
- **Constraints:**
  - the new pins stay out of `mimic_store_ingest.py` (16 reports) and out of the served snapshot;
  - labevents is read for agreement counts only, not ingested as claims (issue C1, patient-level quality).
- **Not in scope:** changing any rule or answer. The owner's 2026-12-13 ruling said no further work on the coverage rule.
- **Gate:** a heads-up to the owner first. A chart-review arm needs a clinical partner.

### W10. Bridges from the older interval profiles
- **Done 2026-12-28:** [`interval_bridge`](interval-bridges.md), tests only, 0 reports staled; T1 addressed. The one declared difference is DD1 (scopes whose source constraints the minimal bounds do not imply are refused). Engine increment log, "W10".
- Translators, as new modules, from bounded-interval and extended-interval queries into the surface. Whatever cannot be expressed is refused by name.
- Differential tests against those engines on their committed fixtures.
- Closes T1 as "one surface, documented bridges".
- Not in scope: changing the older engines.

### W11. Time normalizer and calendar age
- **Done 2026-12-28:** [`time_normalizer`](time-normalizer.md), tests only, 0 reports staled; T3 and T4 addressed. All 16 cases run; no existing profile changed. Engine increment log, "W11".
- The 16 declarative normalization cases (T3).
- Calendar ages that are not a fixed number of seconds, and MIMIC-IV's top-coded age 91 as a category (T4, TIME-002, TIME-003).
- As a new module. Changing the bounded profile's offsets would stale 39 to 47 reports and needs its own plan.
- Prepares W12.

### W12 to W16. Partner- and data-gated work
- **W12, the full MIMIC-IV study (CLIN-001, CLIN-002, UC-001):** needs the authorized release, extraction code and population manifest (D-DATA); clinical review (D-CLINICAL); and the study's index, outcomes and held-out split (D-STUDY). The storage and backup review comes first, and only aggregates are committed.
  - *Prerequisite from W11:* the served surface counts minutes from birth, but a MIMIC birth is uncertain by about 2 years (unbounded below when top-coded). W12 chooses another per-patient clock origin, such as the index admission, and decides how age reaches a query: a W11 `age_condition`, or a schema slot for birth or age.
  - *Follow-up from W11:* `tools/build_demo_cohort.py` bands age as `anchor_age` plus the year difference, ignoring birthdays and the top-code rule. It is replaced by `age_condition`.
- **W13, clinical mapping acceptance:** a qualified reviewer decides the four pending items in `data/clinical-terminology-review.json` (221906, 220052, 225312, 220181).
- **W14, the usability study (UI-013):** six to eight target researchers and two domain reviewers, after W8.
- **W15, the ADNI and FHIR adapter:** authorized releases and approved mappings, through the SULO adapter into the store.
- **W16, SULO adoption:** the maintainers' decision on temporal relation meanings; review of the 0.2.14 pin (O3); publishing the extension (O5).

## Parked

"Whose" says who set each reopen condition. Conditions marked *proposed* are this roadmap's additions, for the owner to confirm.

| Item | Reopens when | Whose |
|---|---|---|
| Hosting phase 2 (sign-in, MIMIC-IV demo for approved users) | The owner resumes it and names the backup admin. *Proposed:* or W12 needs results shown to approved users | the owner; proposed |
| The coverage rule (log C1), made stricter | A model that could surface a possibly missing data point exists, such as a longitudinal prediction tool. *Proposed:* or W9 shows capture well below complete in observed periods. After W9 the owner kept it parked (2026-12-28) | the owner; proposed |
| E5, a phenotype timer | The served time layer changes so that the phenotype ceiling again reaches the floor on development cohorts, or a real-data study shows anchored templates missing answers that phenotype timing would supply | the owner (E5c entry) |
| The runtime recorder of loaded modules | Ledger stalings become recurring rebind or freeze work, or a fresh run in those families is planned anyway (evaluated in W4) | the coordinator (D62b) |
| An engine per-snapshot memo | A hosted deadline is at risk | the coordinator (D61c) |
| Retiring the in-browser matcher | The static image and an unreachable server no longer need a fallback | the hosting plan |
| R5, reading digests as bytes everywhere | A runner whose locale is not UTF-8 appears, or a mass regeneration happens anyway | the coordinator (issues R5) |
| Product hardening (see the appendix) | Hosting phase 2 and a deployment setup (D-DEPLOY) | the design document |
| Selection "as known at" a date; bitemporal replay (T5, T6) | A source owner's availability semantics (D-HISTORY). A synthetic-only version could follow W6 | the design document |
| A Rust matcher; embeddings | Python misses the latency target, or recall at full scale needs them | the coordinator (D7, D21) |

## Appendix A. Why this order

- **The language additions are built in one engine, one store and the page's in-browser matcher.** None of the older profiles is involved, so building the surface first costs nothing in rework.
- **The real combination risk is inside the store,** whose four route modules, counts pass, partial matches and index-window rewrite must each answer or refuse every feature. W2a writes that down once.
- **The API is a new module, so it stales nothing.** All four additions extend the request form without breaking it, so a 1.0 facade absorbs them as 1.1, 1.2 and so on.
- **The order of the additions:**
  - "A or B" within a step only enlarges a step's candidates (polynomial), and the store already takes unions per step.
  - Timing from an event's end adds no harder class than `during` already brings.
  - Absence is NP-hard in general, and touches excluded records, the evidence setting and partial matches.
  - Two different events is NP-hard and mostly covered already.
- **Disjunctions between steps ("B before or after A") stay out.**

The evidence, with file and line references, is in the planning notes kept with the coordinator.

## Appendix B. Every open issue and requirement

| Id | Where it goes |
|---|---|
| T1 | W2a, W2b, W10 |
| T2 | W5 (served surface), W10 (bridge); both done |
| T2b | Parked: broader RDF mappings, dense time and general disjunction in the bounded profile. Reopen if W10's bridges need them |
| T2c | Parked: no adapter mints boundary individuals. Reopen when one does |
| T3, T4, TIME-002, TIME-003 | W11; done (a module, not yet served) |
| T5, T6 | Parked (D-HISTORY) |
| O1 | Parked: no served answer reasons over OWL; CI's consistency check covers the committed fixtures. Reopen if a served route needs entailment beyond the store's concept closure |
| O2 | W13 (reviewed mappings), W8 (terminology search); real SNOMED, RxNorm or LOINC mappings need D-CLINICAL |
| O3, O5 | W16 |
| O4 | Parked: the store reads typed columns, not RDF literals. Reopen when an adapter admits value-equal literals written differently (likely W15) |
| C1 (issues: patient-level quality) | Parked: no specimen-based laboratory adapter exists. W9 reads labevents for counts only. Reopen with a laboratory ingest in W12 |
| C2 | Out of scope: a standing statement that the exemplar is not a phenotype; W12 is where phenotypes are validated |
| C3 | W12 |
| S1 | W13 (D-CLINICAL); the two source-owner blockers are parked with T5 (D-HISTORY) |
| S2 | W9 supplies evidence; the coverage rule (log C1) stays parked |
| S3 | W11 for calendar age (done); deriving age from graph data is parked until a source needs it |
| S4 | Parked: a model for not-given, planned and refused records. Reopen with W15 (FHIR medication statuses) or W12 |
| S5 | W12 |
| A1 | W3 describes what is served; A1 stays open while the 14-path contract is unserved (the owner's call) |
| A2 | W3, under the coordinator's decision 2 |
| A3 | W8 and W14 in part; the rest is parked with product hardening |
| A4 | W8 (data-quality evidence on each event) in part; the rest is parked with product hardening |
| A5 | Parked: approximate nearest neighbours, general selectors, optional steps. Reopen on a user request (with embeddings) |
| A6 | Parked: partial today. The trajectory over recorded projections goes with W8 if `app/` is chosen |
| E1, TRP-010 | Out of scope: a planned comparison protocol with no plan to run it. Reopen if the owner wants a Graphiti comparison |
| E2 | Out of scope: a standing statement that fixture reports are not readiness evidence |
| R1 | Parked: a CI notice only. Fix when its producer next changes |
| R2 | Parked: nothing loads `ontology/legacy-2.3/`. Reopen when a loader accepts user-supplied ontology paths |
| R5 | Parked (see above) |
| FR-012, FR-040 to FR-043, NFR-004 | Parked with product hardening (neighbour graphs and scale) |
| FR-060, FR-061, FR-074, FR-081, FR-082, NFR-005, NFR-006, NFR-014 | Parked with product hardening |
| UI-003 | W8 for the features it adds; the rest with W14 (accessibility verification) |
| UI-006 | W11 (calendar and age clocks; done as a module), displayed in W8 |
| UI-010 | Parked: outcomes with censoring need D-STUDY (W12) |
| UI-013 | W14 |
| UI-014 | Parked: autosave, annotations and exports need accounts (hosting phase 2) |
| NFR-011 | W8 measures the pages it changes; the rest is parked |
| TRP-007, TRP-008, TRP-009, TRP-011 | Parked with T5 (replay needs D-HISTORY) |
| CLIN-001, CLIN-002, UC-001 | W12 |
