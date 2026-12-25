# API changelog

Changes to the public engine API ([api.md](api.md), `patterns/api.py`). The version is `API_VERSION`; the `x-api-version` of
`schemas/served-request.schema.json` equals it.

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
