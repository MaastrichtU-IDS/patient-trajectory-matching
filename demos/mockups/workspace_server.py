"""The mockups' server with W8's terminology search: `server.py`, unchanged, plus two GET routes in front of its handler.

    python demos/mockups/workspace_server.py [the same arguments as server.py]

`server.py` is bound by digest in 45 committed reports, so W8 leaves it byte-identical (plan D-W8-1, S2). This module
adds the routes by subclassing the handler `server.serve` configures, and then runs `server.main()`. Every other
request goes to `server.py`'s own `do_GET`, `do_POST` and `do_HEAD` unchanged. The image runs this module.

Routes (profile `ptm-concept-search-1.0`, `concept_search.py`):
- `GET /api/datasets/<id>/concepts?q=..[&kinds=..][&limit=..]`;
- `GET /api/trajectory-store/concepts?...`, the alias for the first synthetic-trajectory dataset the caller may use.

Order in the route:
1. `refused_early`;
2. the target cap;
3. the caller;
4. the dataset's policy (unknown and forbidden alike: 404 `DATASET_NOT_FOUND`);
5. a kind-only check (any kind but `synthetic-trajectory`: 404 `NOT_FOUND`);
6. readiness, never blocking (503 `STORE_BUILDING`, `INDEX_BUILDING`, `INDEX_BUILD_FAILED`, or the store's error);
7. the cached index;
8. parsing and caps (400);
9. the search semaphore (503 `BUSY`);
10. the search.

An unexpected failure answers 500 `INTERNAL_ERROR`. No request opens the cohort file, reads a manifest or touches
DuckDB: each synthetic-trajectory dataset's index is built once, on a thread, when its store is ready. That thread
also decides whether counts are given (`concept_search.counts_allowed`).
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import threading
import time
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import access  # noqa: E402
import concept_search as cs  # noqa: E402
import server  # noqa: E402

ALIAS = '/api/trajectory-store/concepts'
PREFIX, SUFFIX = '/api/datasets/', '/concepts'
DATASET_TEMPLATE = '/api/datasets/{id}/concepts'


class Indexes:
    """The built indexes, keyed by (dataset id, snapshot id), and each key's build state."""

    def __init__(self):
        self._lock = threading.Lock()
        self._built = {}      # key -> Index
        self._failed = set()  # keys whose build failed
        self.builds = 0       # how many indexes were built (tests)

    def has(self, key):
        with self._lock:
            return key in self._built

    def put(self, key, index):
        with self._lock:
            self._built[key] = index
            self.builds += 1

    def fail(self, key):
        with self._lock:
            self._failed.add(key)

    def get(self, key):
        """(index, None), or (None, the 503 code)."""
        with self._lock:
            if key in self._built:
                return self._built[key], None
            return None, 'INDEX_BUILD_FAILED' if key in self._failed else 'INDEX_BUILDING'


def build_for(dataset, indexes, on_event=None):
    """Build `dataset`'s index once its store is ready (run on a thread). Reads the cohort's bytes and the manifest
    once, decides counts, then reads the closure (and the postings counts only when counts are allowed) under the
    store's lock."""
    service = dataset.service
    service._ready.wait()
    store = service._store
    if store is None:
        return  # the route answers with the store's own error
    key = (dataset.id, store.snapshot_id)
    if indexes.has(key):
        return  # built once per (dataset, snapshot)
    started = time.perf_counter()
    try:
        # Read after the store was built from the same path: a file swapped in between would be the one checked. The
        # image's read-only root filesystem rules that out; a digest taken at store build would need store_trajectory.py.
        cohort_bytes = Path(service.cohort_path).read_bytes()
        cohort = json.loads(cohort_bytes)
        counts = cs.counts_allowed(dataset.kind, store.manifest.get('dataset_id'), cohort_bytes)
        with service._lock:
            closure = store.query('SELECT concept, ancestor FROM concept_closure')
            postings = (store.query('SELECT concept, count(DISTINCT patient_idx) FROM concept_postings GROUP BY concept')
                        if counts else None)
        index = cs.build_index(cohort['concepts'], closure, postings, counts)
    except Exception:  # noqa: BLE001 - the route names the failure; no detail leaves the server
        indexes.fail(key)
        if on_event:
            on_event('concept_index', dataset=dataset.id, ok=False)
        return
    if on_event:  # logged before the index is offered, so the event precedes the first answer it serves
        on_event('concept_index', dataset=dataset.id, ok=True, concepts=len(index.entries), counts=counts,
                 ms=round((time.perf_counter() - started) * 1000, 1))
    indexes.put(key, index)


class ConceptRoutes:
    """The W8 routes. Only `do_GET` overrides a handler attribute; every helper is named `_ws_*` (plan T-B5)."""

    def do_GET(self):
        path = getattr(self, 'path', '')
        route = urlsplit(path).path if path.startswith('/api/') else ''
        if route == ALIAS or (route.startswith(PREFIX) and route.endswith(SUFFIX)
                              and route.count('/') == 4 and len(route) > len(PREFIX) + len(SUFFIX)):
            return self._ws_route(path, route)
        return super().do_GET()

    def _ws_route(self, path, route):
        if self.refused_early():
            return
        self.begin(ALIAS if route == ALIAS else DATASET_TEMPLATE)
        try:
            return self._ws_answer(path, route)
        except ConnectionError:
            return None  # the client went away mid-answer: no second answer on a closed socket
        except Exception:  # noqa: BLE001 - a named failure, never a traceback or a dropped connection
            return self.send_json(500, {'error': 'INTERNAL_ERROR'})

    def _ws_answer(self, path, route):
        if len(path.encode('utf-8', 'surrogateescape')) > cs.MAX_TARGET:
            return self.send_json(400, {'error': 'REQUEST_TARGET_TOO_LONG'})
        try:
            principal = self.caller()
        except access.AuthError as error:
            return self.refuse(error)
        if route == ALIAS:
            dataset = next((d for d in self.registry.visible(principal) if d.kind == 'synthetic-trajectory'), None)
            if dataset is None:
                return self.send_json(503, {'error': 'STORE_NOT_CONFIGURED'})
        else:
            dataset = self.registry.get(route[len(PREFIX):-len(SUFFIX)])
            if dataset is None or not dataset.policy.permits(principal):
                return self.not_found('DATASET_NOT_FOUND')
            if dataset.kind != 'synthetic-trajectory':
                return self.not_found()
        self.log_dataset = dataset.id
        service = dataset.service
        if not service._ready.is_set():
            return self.send_json(503, {'error': 'STORE_BUILDING'})
        store = service._store
        if store is None:
            return self.send_json(503, {'error': service._error or 'STORE_CLOSED'})
        indexes = getattr(self.server, '_ws_indexes', None)
        if indexes is None:
            return self.send_json(503, {'error': 'INDEX_BUILDING'})
        index, waiting = indexes.get((dataset.id, store.snapshot_id))
        if index is None:
            return self.send_json(503, {'error': waiting})
        try:
            q, kinds, limit = cs.parse_request(urlsplit(path).query)
        except cs.SearchError as error:
            return self.send_json(error.status, {'error': error.code})
        gate = self.server._ws_gate
        if not gate.acquire(blocking=False):
            return self.send_json(503, {'error': 'BUSY'}, (('Retry-After', '1'),))
        try:
            value = cs.answer(dataset.id, store.snapshot_id, index, q, kinds, limit)
        finally:
            gate.release()
        return self.send_json(200, value)


def install(httpd, on_event=None):
    """Put the W8 routes in front of `httpd`'s configured handler and start the index builds. Returns `httpd`."""
    base = httpd.RequestHandlerClass
    handler = type('WorkspaceHandler', (ConceptRoutes, base.func), {})
    httpd.RequestHandlerClass = type(base)(handler, *base.args, **base.keywords)
    httpd._ws_gate = threading.BoundedSemaphore(cs.SEARCH_CONCURRENCY)
    httpd._ws_indexes = Indexes()
    for dataset in httpd.registry.datasets:
        if dataset.kind == 'synthetic-trajectory':
            threading.Thread(target=build_for, args=(dataset, httpd._ws_indexes, on_event),
                             name=f'concept-index-{dataset.id}', daemon=True).start()
    return httpd


_ORIGINAL_SERVE = server.serve


def serve(*args, **kwargs):
    """`server.serve`, then `install`: what `main()` runs."""
    httpd = _ORIGINAL_SERVE(*args, **kwargs)
    log = server.log_event if httpd.RequestHandlerClass.func.log_json else None
    return install(httpd, on_event=log)


def main():
    """`server.main()`, with `serve` replaced by this module's. Importing the module changes nothing."""
    server.serve = serve
    server.main()


if __name__ == '__main__':
    main()
