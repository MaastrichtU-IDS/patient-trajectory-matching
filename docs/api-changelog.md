# API changelog

Changes to the public engine API ([api.md](api.md), `patterns/api.py`). The version is `API_VERSION`; the `x-api-version` of
`schemas/served-request.schema.json` equals it.

## 1.4.0

Documented absences, "X documented absent (as of t)" (roadmap W17). No name is added, removed or renamed; what
`match_events` and `match` accept grows, and one context key is added.

- A step may carry `polarity`: `"present"` (the default) or `"absent"`. A negative step binds only negative records, of its
  concept or of a broader one (the closure runs downward); a positive step never binds one, and a negative record is never
  a record of X for a W6 absence.
- An event given to `match_events` may carry `polarity`: `"present"` (the default, stripped) or `"absent"`. A negative
  event is a point (`INVALID_EVENT_POLARITY` otherwise, and for any other value). An event that carried a `polarity` key
  before 1.4.0 was refused by validation's code; it is now accepted (`"present"`) or refused `INVALID_EVENT_POLARITY`. `match_events` accepts negative steps; `trajectory_graph.run` and `match`, the reference store, the prepared
  reference, the SULO route and a direct `execution_store.match` refuse them (`NEGATIVE_STEP_UNSUPPORTED`).
- On the store, the negative records are a letter's mention with assertion `absent` and experiencer `patient` of a concept
  that is not a gene (a performed, unsuperseded note, at its own date), and each genetic report classified no relevant
  variant, benign or likely benign before the record's first finding or unclassified report (at its `recorded_at`). They
  are read from a sidecar beside the snapshot, built by the process that built the snapshot.
- The meaning: someone wrote, on that date, that X was absent. It is never "X did not happen", and a patient without such a
  statement is not counted as free of X. A `none` stands only where a source that documents absences of X covers the
  window, otherwise `not_comparable` (`NO_SOURCE_COVERAGE`, `NO_SOURCE_RECORDS_CONCEPT`).
- New refusal codes: `NEGATIVE_STEP_HAS_NO_END`, `NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED`, `NEGATIVE_STEP_WIDEN_UNSUPPORTED`,
  `NEGATIVE_STEP_CONDITIONED`, `NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED`, `NEGATIVE_STEP_UNSUPPORTED`,
  `INVALID_EVENT_POLARITY`, `NEGATIVES_NOT_BUILT`, `NEGATIVES_SNAPSHOT_MISMATCH`, `NEGATIVES_NOT_THE_SERVED_COHORT` and,
  on the mockup server, `INDEX_WINDOW_NEGATIVE_UNSUPPORTED`.
- Refusal order: the request's own checks (`NEGATIVE_STEP_HAS_NO_END`, `NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED`,
  `NEGATIVE_STEP_WIDEN_UNSUPPORTED`, `RESERVED_CONCEPT_PREFIX`) come before `NEGATIVE_STEP_UNSUPPORTED`, so a route that
  does not load negatives names a malformed negative request by its own fault first.
- Codes with a new trigger: `INVALID_STEP` (a `polarity` other than the two) and `RESERVED_CONCEPT_PREFIX` (a concept
  beginning `documented-absent:` in a request with a negative step).
- The context of a request with a negative step gains `negatives_id` (the sidecar's identity) and `negatives_rule`. A
  request without a negative step is answered as in 1.3.0, byte for byte, context included.
- The served request's schema says so (`x-api-version` 1.4.0). The engine profile stays `trajectory-graph-1.0`.

## 1.3.0

Absences, "no X recorded between A and B" (roadmap W6). No name is added, removed or renamed; what `match_events` and `match`
accept grows, and two result fields are added.

- A third relation kind, `absent`: `{id, kind: "absent", from, to, concept, from_point?, to_point?}`. `from` and `to` are steps
  or the anchors `START` and `END` (both anchors are allowed: "no X in the window"); `concept` is one concept or a W4 list;
  the W5 points read a step's start or end. It takes no `min`, `max` or `grace`, and no relaxation names it
  (`UNKNOWN_RELAXATION_RELATION`).
- The meaning, in one world: a record of X **lies inside** the period when it overlaps the open period, that is when the
  period is not empty and the record starts before its end and ends after its start. The absence holds when no record of X
  lies inside. A course that started earlier and is still running overlaps the period. The wording is "no X recorded between
  A and B", never "X did not happen": a record the source does not hold is not seen (api.md).
- An absence only removes bindings: the answer for a request is the answer without it, less the bindings some record of X
  breaks. A request without an absence is answered as in 1.2.0, byte for byte.
- New refusal codes: `ABSENCE_ON_CONDITIONED_STEP` (an end of the absence is a step with a condition entry),
  `ABSENCE_UNSUPPORTED` (the reference store, the prepared reference and the SULO route), `TOO_MANY_ABSENCES` (the mockup
  server, hosted: more than 2) and `INDEX_WINDOW_ABSENCE_UNSUPPORTED` (the mockup server: an absence with a `START` or `END`
  end beside an index block).
- Codes with a new trigger: `INVALID_RELATION_FIELDS` (an absence with a key other than `id`, `kind`, `from`, `to`, `concept`,
  `from_point`, `to_point`), `DEGENERATE_RELATION` (`from` equals `to`), `RESERVED_CONCEPT_PREFIX` (an absence's concept
  begins `any-of:` or `with-end:`) and `POINT_ON_ANCHOR` (an `"end"` point on an anchor of an absence).
- The result gains `absence_unobserved`, the ids of the absences for which no source that records X observed the period (the
  answer is given as usual, and flagged); a new reason `ABSENCE_EXCLUDED_RECORDS` with `excluded_absences` and, beside it,
  `absence_match` or `relaxed_match`, when records of X left out of the source could lie in the period; and the note
  `EXCLUDED_RECORDS_MAY_BREAK_ABSENCE`. The result's `exclusion_rule` is `excluded_records_scope_v3` for a request with an
  absence and is unchanged for every other.
- The served request's schema says so (`x-api-version` 1.3.0). The engine profile stays `trajectory-graph-1.0`.

## 1.2.0

Timing from an event's end, and durations (roadmap W5). No name is added, removed or renamed; what `match_events` and `match`
accept grows.

- An `after` relation may carry `from_point` and `to_point`, each `"start"` (the default) or `"end"`: it reads
  value(`to`, `to_point`) − value(`from`, `from_point`) ∈ [`min`, `max`]. "Before", "meets" and "after it stopped" are
  spellings of `after`, not new relation kinds. An explicit `"start"` gives the answer of leaving the key out.
- A step may carry `duration: {min?, max?}`: whole grid units, `min` ≥ 0, `min` ≤ `max`, at least one bound; the step's end
  minus its start lies in the range. In the served request the unit is minutes; through `match` it is the store's clock
  (api.md).
- A step whose end is read (an end point or a duration) binds only events that have an end of their own: an exposure,
  stopped or ongoing. A point record (a dispensing, a mention in a letter) never binds it.
- A step that reads an end may not carry a condition entry, and an Nth step may not read an end.
- New refusal codes: `INVALID_RELATION_POINT`, `POINT_ON_ANCHOR`, `INVALID_DURATION`, `END_ON_CONDITIONED_STEP`,
  `INDEX_END_UNSUPPORTED` (the index block's hidden step) and `END_POINT_UNSUPPORTED` (the reference store).
- `ENDED_NAME_COLLISION`: a patient event the engine is given already carries a `with-end:` name (`match_events`, the public path).
- Codes with a new trigger: `RESERVED_CONCEPT_PREFIX` (a concept beginning `with-end:`, in a request that reads an end) and
  `NTH_STEP_HAS_NO_END` (an Nth step whose end is read, not only one a `during` starts from).
- The served request's schema says so (`x-api-version` 1.2.0). A request without these keys is answered as in 1.1.0, byte for
  byte.

## 1.1.0

Step alternatives (roadmap W4). No name is added, removed or renamed; what `match_events` and `match` accept grows.

- `query.steps[i].concept` may be a list of 2 to 64 distinct concepts: the step matches an event carrying any of them.
  The served request's schema says so (`x-api-version` 1.1.0). A request without a list is answered as in 1.0.0.
- New refusal codes: `ALTERNATIVES_WITH_CONDITION`, `RESERVED_CONCEPT_PREFIX` and `ALTERNATIVES_NAME_COLLISION` (the
  facade's), and the mockup server's `TOO_MANY_ALTERNATIVES` (hosted) and `INDEX_ALTERNATIVES_UNSUPPORTED`.
- `GET /api/limits` gains `max_alternatives_per_step` and `max_alternatives` (hosted).

## 1.0.0

The first version. Nine public names: `API_VERSION`, `engine_profile`, `conditions_profiles`, `match_events`, `open_store`,
`match`, `evidence`, `close_pools` and `refusal_code`.

- `match` takes the store's clock (microseconds on the patient-local clock), not the served request's minutes from birth;
  `docs/api.md` gives the conversion.
- `match_request` is not in 1.0.
- `index`, `index_anchor` and `partial` have no facade form.
