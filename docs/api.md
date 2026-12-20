# Public engine API

What other code may call, in place of reaching into the engine's internals. It is one module, `patterns/api.py`, version
**1.1.0** (roadmap W3; 1.1.0 adds step alternatives, W4). Changes are recorded in [api-changelog.md](api-changelog.md).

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
| `API_VERSION` | `'1.1.0'` | none. Semver; equal to the `x-api-version` of `schemas/served-request.schema.json` |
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
  - a relative condition's `baseline.within` (`conditions_micros`, `store_parity.py:108-120`).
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
