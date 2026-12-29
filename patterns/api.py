"""The public engine API, version 1.0 (roadmap W3): one small module that other code calls, in place of reaching into the
engine's internals.

    from patterns import api
    api.match_events(query, patients)                  # the trajectory-graph engine on events you supply
    with api.open_store(path) as store:                # an execution-store snapshot
        answer = api.match(store, query, windows, conditions)   # on the store's clock (docs/api.md)
        api.evidence(store, patient_id, event_ids)     # what a binding's event ids lead back to

What is public is exactly the names listed in `docs/api.md` and pinned by `patterns/test_api.py`; everything else in
`patterns/` is internal, whatever its name. Requests and answers are the forms of `docs/query-surface.md` and the profiles
it names; the answers are those of the modules called, byte for byte (`test_api.py` and
`demos/mockups/test_api_census.py` hold it). Changes are recorded in `docs/api-changelog.md`.

How this module is written (roadmap W3, constraints). It imports modules only, never a function, constant or
`mention_layer` by name, and looks each function up on its module when called. Three measurement tools scan `patterns/`
for by-name imports (`tools/benchmark_count_requests.py` `by_name_imports`, `tools/benchmark_coded_default.py`
`bypasses`, `tools/e1_measure.py` `importers`), and their counters patch module attributes; a name bound here at import
would bypass them, and `patterns/test_api.py` rejects one. No producer loads this module, so it binds no report and
stales none.
"""
import re as _re

from . import execution_store as _es
from . import store_conditions as _sc
from . import trajectory_graph as _tg

API_VERSION = '1.3.0'

_CODE = _re.compile(r'[A-Z][A-Z0-9_]*')   # the mockup server's refusal-code pattern (store_trajectory.CODE)


def engine_profile():
    """The trajectory-graph engine's profile id (`trajectory-graph-1.0`)."""
    return _tg.PROFILE_ID


def conditions_profiles():
    """Every conditions profile a store request may carry, in the store's order."""
    return _sc.profiles()


def match_events(query, patients):
    """The engine's answer to `query` over `patients` (`{patient_id, window, events}`), as `trajectory_graph.run`
    gives it; a query or record outside the profile raises a ValueError whose message is its code. W17: the caller supplies
    the records, negative records (`polarity: "absent"`) included, so a negative step is accepted here
    (`trajectory_graph.negatives_loaded`)."""
    with _tg.negatives_loaded():
        return _tg.run(query, patients)


def open_store(path, *, threads=1, verify='files', memory_limit=None, expected_snapshot_id=None):
    """An execution-store snapshot opened for matching (a context manager), as `execution_store.open_store` opens it."""
    return _es.open_store(path, threads=threads, verify=verify, memory_limit=memory_limit,
                          expected_snapshot_id=expected_snapshot_id)


def match(store, query, windows, conditions=None, *, workers=1, detail='full'):
    """The store's answer to a surface request on the store's clock (microseconds): `store_conditions.match`, routed
    by the conditions' profile, with the counts post-pass. `windows` maps each patient id to {start, end} or None."""
    return _sc.match(store, query, windows, detail=detail, workers=workers, conditions=conditions)


def evidence(store, patient_id, event_ids=None):
    """{event id: evidence} for one patient, as the ingest gave it (`Store.evidence`), all of the patient's events or
    those named; an id the store does not hold is left out. A derived step's id (`derived-step:...`) names no record."""
    found = store.evidence(patient_id)
    if event_ids is None:
        return found
    wanted = set(event_ids)
    return {eid: ev for eid, ev in found.items() if eid in wanted}


def close_pools():
    """Stop the worker pools `match(..., workers > 1)` started (`execution_store.close_pools`)."""
    return _es.close_pools()


def refusal_code(error):
    """The stable code of a refusal raised by any call above, or None. A refusal is a ValueError (a StoreError, or the
    engine's error) whose `code`, or else the first `:`-separated part of its message, matches `[A-Z][A-Z0-9_]*`; this is
    the mockup server's rule (`demos/mockups/store_trajectory.refusal_code`), applied, as the server applies it, only to
    ValueErrors."""
    if not isinstance(error, ValueError):
        return None
    code = getattr(error, 'code', None) or str(error).split(':')[0].strip()
    return code if _CODE.fullmatch(code or '') else None
