# API changelog

Changes to the public engine API ([api.md](api.md), `patterns/api.py`). The version is `API_VERSION`; the `x-api-version` of
`schemas/served-request.schema.json` equals it.

## 1.0.0

The first version. Nine public names: `API_VERSION`, `engine_profile`, `conditions_profiles`, `match_events`, `open_store`,
`match`, `evidence`, `close_pools` and `refusal_code`.

- `match` takes the store's clock (microseconds on the patient-local clock), not the served request's minutes from birth;
  `docs/api.md` gives the conversion.
- `match_request` is not in 1.0.
- `index`, `index_anchor` and `partial` have no facade form.
