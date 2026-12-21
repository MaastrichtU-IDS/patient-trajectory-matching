# API changelog

Changes to the public engine API ([api.md](api.md), `patterns/api.py`). The version is `API_VERSION`; the `x-api-version` of
`schemas/served-request.schema.json` equals it.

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
