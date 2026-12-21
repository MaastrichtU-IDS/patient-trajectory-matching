"""Hosted: the synthetic store's matches in a child process with a hard time limit (D50, security re-check of M1).

The store's cost per request is not bounded by its search budget alone. Measured on the synthetic cohort at one
worker, a 6-step chain of `seizure` steps with first, last and any occurrences, tight `after` windows and 4
relaxations costs about 6.5 s even at a search budget of 500, because each of its 16 relaxation sets does work
(the occurrence and order checks) that the budget does not count. The page's own graph template has the same
structure (5 steps, 4 relaxations, 16 sets) and costs 0.07 s only because its concepts are sparse, so no cap on
structure separates the two. The bound is therefore on time: each match runs in a child process, and one that has
not answered within the time limit is killed (503 MATCH_TIME_LIMIT).

A spare child is kept started and waiting, so after a kill the next match goes to it at once and the replacement is
started off the request path (about 0.3 s on a development Mac). No start ever runs on a request's path: if a flood has
used the spare before its replacement is ready, a match is refused at once (503 BUSY). A match waits at most
`lock_wait` seconds for the child (503 BUSY), and every kill is reported to `on_event` (the server logs
`match_killed`, with no body or address).

**The children open the server's snapshot; none builds (D50c).** The server's own `TrajectoryStore` builds and checks
the snapshot once; `IsolatedMatcher` waits for it, makes its files read-only, and hands each child its path and
snapshot id. The child is this file run as its own program (`python -I match_worker.py COHORT SCRATCH SNAPSHOT
SNAPSHOT_ID`), so nothing of the parent's main module is imported again. It runs `store_trajectory.TrajectoryStore`'s
own start, unchanged but for its one build step (`open_parents_snapshot`): `store_served.build` returns the server's
snapshot, so nothing is built and the build's modules (E0d's normaliser among them) are never imported, and every open
is pinned to the snapshot id (`execution_store.open_store(..., expected_snapshot_id=...)`, which also checks every
Parquet file against the manifest's sha256). Every check `TrajectoryStore` runs after its build (the rule labels, the
dataset id, the patients equal to the cohort's), its description of the events and its pre-fill therefore run in the
child as in the server, so the child's answers, content check and refusals are the in-process store's; an open the
store refuses is named in the start's error (`SNAPSHOT_ID_NOT_EXPECTED`, `SNAPSHOT_FILE_MISMATCH`, ...). The store
copies the snapshot's views into in-memory tables once after open (D61c, `STORE_MEMORY`), and never writes to it; many
children may read it at once. The child never removes it: its own scratch directory under the server's store root
(the start's log, an empty build directory and, through TMPDIR, the store's DuckDB spill directory) is removed when
the child is killed or the server closes, and the
server closes its children before its store removes the snapshot. If the snapshot goes while a child runs, the child
answers `internal` and is killed, and no new child starts (`STORE_CLOSED`).

The protocol (one JSON request per line, one JSON answer per line) uses a duplicate of the child's original stdout;
its fd 1 and `sys.stdout` are pointed at stderr, which is discarded, so nothing the store or a library prints can
corrupt an answer and no traceback leaves the child. The child limits its own address space (RLIMIT_AS, `memory_mib`;
glibc malloc arenas capped at 2). Locally (no time limit) the server matches in-process as before.

The MIMIC-IV demo's matches are bounded the same way when hosted (security review of phase 2, M3):
`IsolatedStoreQuery` runs `store_query.StoreService` in children of its own (`python -I match_worker.py --store-query
CONFIG SCRATCH`), with the same content gate, snapshot pin and the hosted search budget, once the server's own
service has opened and checked the store. Its children only read the store; nothing is built.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import select
import shutil
import subprocess
import sys
import tempfile
import threading

HERE = Path(__file__).resolve().parent
START_WAIT = 120  # seconds to wait for a child to open its store (after the parent's build, waited for first)
ERROR_CLASS = re.compile(r'^([A-Za-z_][A-Za-z0-9_.]*(?:Error|Exception|Exit|Interrupt))\b', re.M)


def confine_duckdb():
    """Every DuckDB database this process opens uses one worker thread and one async (I/O) thread. The store already
    asks for `threads=1`, but DuckDB 2.0 also starts `async_threads` = 4 per CPU it sees (24 on six CPUs, each with
    its own stack), so the worker's address space grew with the host's CPU count and passed its RLIMIT_AS on larger
    machines. Set here, in the worker only, by defaulting the connection's config; the answers do not depend on it."""
    import duckdb
    original = duckdb.connect

    def connect(database=':memory:', read_only=False, config=None, **kwargs):
        config = dict(config or {})
        config.setdefault('threads', 1)
        config.setdefault('async_threads', 1)
        return original(database, read_only=read_only, config=config, **kwargs)
    duckdb.connect = connect


def _child_setup():
    """The protocol stream with fd 1 pointed at stderr, the address-space limit, and DuckDB confined. Returns `send`,
    or None after reporting a limit that could not be set."""
    proto = os.fdopen(os.dup(1), 'w', buffering=1)
    os.dup2(2, 1)
    sys.stdout = sys.stderr

    def send(value):
        proto.write(json.dumps(value) + '\n')
        proto.flush()
    limit = int(os.environ.get('PTM_MATCH_WORKER_MAX_MIB') or 0)
    if limit and sys.platform.startswith('linux'):  # hosting is Linux; macOS does not enforce RLIMIT_AS
        try:
            import resource
            resource.setrlimit(resource.RLIMIT_AS, (limit << 20, limit << 20))
        except (ImportError, ValueError, OSError):
            send({'ready': False, 'error': 'WORKER_MEMORY_LIMIT_FAILED'})
            return None
    sys.path.insert(0, str(HERE.parents[1]))
    sys.path.insert(0, str(HERE))
    confine_duckdb()
    return send


def _quiet():
    """Started: from here on nothing the child writes to fd 1 or 2 is kept (the start's stderr file is for a failed
    start only, which the parent reads for the exception's class name)."""
    null = os.open(os.devnull, os.O_WRONLY)
    os.dup2(null, 1)
    os.dup2(null, 2)


def store_query_child_main(config):
    """The MIMIC demo's child: open the store through store_query.StoreService (every check of the server's own),
    report, then answer one aggregate match per line until stdin closes."""
    send = _child_setup()
    if send is None:
        return
    import store_query
    try:
        config = json.loads(config)
        pin = tuple(config['pin']) if config.get('pin') else (store_query.DEMO_PATIENTS, store_query.DEMO_SUBJECTS_SHA256)
        service = store_query.StoreService(config['store'], config.get('d_items'), pin=pin,
                                           expected_snapshot_id=config.get('expected_snapshot_id'),
                                           search_budget=int(config['search_budget']))
        status = service.status()
    except MemoryError:
        send({'ready': False, 'error': 'WORKER_OUT_OF_MEMORY'})
        return
    _quiet()
    send({'ready': bool(status.get('available')), 'error': status.get('error')})
    for line in sys.stdin:
        try:
            send({'ok': service.match(json.loads(line))})
        except store_query.QueryError as error:
            send({'refused': str(error)})
        except store_query.Unavailable as error:
            send({'unavailable': str(error)})
        except store_query.AggregateRuleViolation:
            send({'violation': True})
        except Exception:  # noqa: BLE001 - named in the parent, with no detail
            send({'internal': True})
    if service.store is not None:
        service.store.close()


def open_parents_snapshot(cohort, root, snapshot, snapshot_id):
    """`TrajectoryStore`'s own start in the child (`_build`: every check after the build, the description of the events
    and the pre-fill), with its one build step replaced: `store_served.build` returns the parent's snapshot, so nothing
    is built (nor the builder's normaliser imported), and every open is pinned to the parent's snapshot id. Returns the
    started store and a list that receives the code of an open the store refused (named in the start's error)."""
    import store_served
    import store_trajectory
    from patterns import execution_store as es
    refused, opener = [], es.open_store

    def parents_snapshot(cohort, root, link, **options):  # in place of the build, which this process never runs
        return Path(snapshot)

    def pinned(path, *args, **kwargs):
        try:
            return opener(path, *args, **{**kwargs, 'expected_snapshot_id': snapshot_id})
        except es.StoreError as error:
            refused.append(error.code)
            raise
    store_served.build, es.open_store = parents_snapshot, pinned
    return store_trajectory.TrajectoryStore(cohort, root).start(), refused


def child_main(cohort, root, snapshot, snapshot_id):
    """The child's loop: open the parent's snapshot, report, then answer one request per line until stdin closes."""
    send = _child_setup()
    if send is None:
        return
    import store_trajectory
    try:
        store, refused = open_parents_snapshot(cohort, root, snapshot, snapshot_id)
        status = store.status()
    except MemoryError:
        send({'ready': False, 'error': 'WORKER_OUT_OF_MEMORY'})
        return
    _quiet()
    error = status.get('error')
    if error == 'STORE_BUILD_FAILED' and refused:  # the store's code for any failure in its start: name the refusal
        error = refused[-1]
    send({'ready': bool(status.get('available')), 'error': error})
    for line in sys.stdin:
        try:
            send({'ok': store.match(json.loads(line))})
        except store_trajectory.RequestError as error:
            send({'refused': str(error), 'by': error.by})
        except store_trajectory.Unavailable as error:
            send({'unavailable': str(error)})
        except Exception:  # noqa: BLE001 - named in the parent, with no detail
            send({'internal': True})
    store.close()  # the child's own (empty) build directory only: the snapshot is the parent's


class _Child:
    """A started child whose store is open: its process, its scratch directory, and a timed line reader."""

    def __init__(self, process, scratch):
        self.process, self.scratch = process, scratch

    def read(self, timeout):
        """One answer within `timeout` seconds; None on timeout; EOFError on a closed pipe or a line that is not one."""
        ready, _, _ = select.select([self.process.stdout], [], [], timeout)
        if not ready:
            return None
        line = self.process.stdout.readline()
        if not line:
            raise EOFError('worker closed its output')
        value = json.loads(line)  # ValueError on garbage
        if not isinstance(value, dict):
            raise ValueError('not an answer')
        return value

    def alive(self):
        return self.process.poll() is None

    def kill(self):
        self.process.kill()
        try:
            self.process.wait(5)
        except subprocess.TimeoutExpired:
            pass
        for stream in (self.process.stdin, self.process.stdout):
            try:
                stream.close()
            except OSError:
                pass
        shutil.rmtree(self.scratch, ignore_errors=True)


class IsolatedMatcher:
    """`match(spec)` with the in-process store's answers, refusals and errors, each bounded by `time_limit` seconds."""

    def __init__(self, store, root=None, time_limit=2.0, memory_mib=0, lock_wait=3.0, on_event=None):
        self.store = store  # the parent's TrajectoryStore, started: each child opens its snapshot; never closed here
        self.root = Path(root) if root else Path(tempfile.gettempdir())
        self.time_limit, self.memory_mib, self.lock_wait = time_limit, memory_mib, lock_wait
        self.on_event = on_event or (lambda event, **fields: None)
        self._lock = threading.Lock()        # the active child: one match at a time
        self._spare_lock = threading.Lock()  # the spare slot and its builder
        self._active = self._spare = None
        self._building = False
        self._closed = False
        self._started_once = False
        self._spare_ready_once = False
        self._last_error = None
        self._read_only = False
        self.kills = 0

    # ---------------------------------------------------------------- children

    # What differs between the synthetic store's children and the MIMIC demo's (IsolatedStoreQuery).
    ANSWERS = frozenset({'ok', 'refused', 'unavailable'})  # a child that gave one of these is reused

    def _snapshot(self):
        """The parent's built and checked snapshot, (path, snapshot id), once its build is done (waited for, at most
        store_trajectory.BUILD_WAIT); else Unavailable with the parent's own code. Its files are made read-only here,
        once, so a stray write fails (not a boundary: the same uid could change the mode back). Best effort: on a file
        system that refuses the mode, it is logged once and the children still start, since each checks every file
        against the manifest when it opens. Only the parent's store removes the snapshot, when it closes."""
        status = self.store.status()
        opened = self.store._store  # read directly, as datasets.py does: store_trajectory.py is bound by digest (D45)
        if not status.get('available') or opened is None:
            raise self._unavailable(status.get('error') or 'STORE_CLOSED')
        if not self._read_only:
            self._read_only = True
            try:
                for path in Path(opened.path).rglob('*'):
                    if path.is_file():
                        path.chmod(0o444)
            except OSError:
                self.on_event('match_worker_snapshot_not_read_only', reason='SNAPSHOT_CHMOD_FAILED')
        return opened.path, opened.snapshot_id

    def _command(self, scratch):
        snapshot, snapshot_id = self._snapshot()
        return [sys.executable, '-I', str(Path(__file__).resolve()), str(self.store.cohort_path), str(scratch),
                str(snapshot), snapshot_id]

    def _unavailable(self, code):
        import store_trajectory
        return store_trajectory.Unavailable(code)

    def _result(self, answer):
        """The child's answer as the in-process store's result or exception."""
        import store_trajectory
        if 'ok' in answer:
            return answer['ok']
        if 'refused' in answer:
            error = (store_trajectory.StoreRefused if answer.get('by') == 'store' else store_trajectory.RequestError)
            raise error(answer['refused'])
        if 'unavailable' in answer:
            raise store_trajectory.Unavailable(answer['unavailable'])
        raise RuntimeError('INTERNAL_ERROR')

    def _launch(self):
        """A new child with its store opened, or Unavailable('MATCH_WORKER_FAILED'), its reason a fixed code."""
        try:
            self.root.mkdir(parents=True, exist_ok=True)
            scratch = Path(tempfile.mkdtemp(prefix='ptm-match-worker-', dir=self.root))
        except OSError:
            raise self._start_failed('WORKER_SPAWN_FAILED') from None
        try:
            command = self._command(scratch)
        except Exception as error:  # noqa: BLE001 - the parent has no store to hand over (its code), or anything else
            shutil.rmtree(scratch, ignore_errors=True)
            unavailable = isinstance(error, type(self._unavailable('')))
            raise self._start_failed(str(error) if unavailable else 'WORKER_SNAPSHOT_FAILED') from None
        # TMPDIR: the child's temporary files (the store's DuckDB spill directory among them) go into its own scratch,
        # which a kill removes; `python -I` ignores only PYTHON* variables.
        env = {**os.environ, 'MALLOC_ARENA_MAX': '2', 'PTM_MATCH_WORKER_MAX_MIB': str(self.memory_mib or 0),
               'TMPDIR': str(scratch)}
        start_log = scratch / 'start.stderr'
        try:
            with open(start_log, 'wb') as log:
                process = subprocess.Popen(
                    command,
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, text=True, bufsize=1, env=env)
        except OSError:  # no process (fork, file descriptors, disk): named, and the next refill tries again
            shutil.rmtree(scratch, ignore_errors=True)
            raise self._start_failed('WORKER_SPAWN_FAILED') from None
        child = _Child(process, scratch)
        try:
            hello = child.read(START_WAIT)
        except (EOFError, ValueError):
            hello = None
        if not hello or not hello.get('ready'):
            reason = (hello or {}).get('error')
            if not reason:  # the child died before saying why: the last exception class in its stderr, if any
                try:
                    found = ERROR_CLASS.findall(start_log.read_text(errors='replace')[-4000:])
                except OSError:
                    found = []
                reason = 'WORKER_START_CRASHED' + (f': {found[-1]}' if found else '')
            child.kill()
            raise self._start_failed(reason)
        self._started_once, self._last_error = True, None
        return child

    def _start_failed(self, reason):
        """Record and log a failed start (not while closing: a start racing the close is expected to fail); return
        the Unavailable to raise."""
        self._last_error = reason
        if not self._closed:
            self.on_event('match_worker_start_failed', reason=reason)
        return self._unavailable('MATCH_WORKER_FAILED')

    def _refill(self):
        """Build a spare child on a background thread, unless one exists or is being built."""
        with self._spare_lock:
            if self._closed or self._spare is not None or self._building:
                return
            self._building = True

        def build():
            child = None
            try:
                child = self._launch()
            except RuntimeError:  # Unavailable, of either store: named by _launch
                pass
            except Exception:  # noqa: BLE001 - anything else: named, and a later refill tries again
                self._start_failed('WORKER_SPAWN_FAILED')
            finally:
                with self._spare_lock:
                    self._building = False
                    if child is not None and (self._closed or self._spare is not None):
                        child.kill()
                    elif child is not None:
                        self._spare = child
                        self._spare_ready_once = True
        threading.Thread(target=build, name='ptm-match-worker-spare', daemon=True).start()

    def _take_spare(self):
        with self._spare_lock:
            child, self._spare = self._spare, None
        return child if child is not None and child.alive() else None

    def start(self):
        """Build the first child and a spare now, in the background, so no match waits for a build."""
        def first():
            try:
                with self._lock:
                    if self._active is None and not self._closed:
                        try:
                            self._active = self._launch()
                        except RuntimeError:  # Unavailable, of either store: named by _launch
                            pass
            except Exception:  # noqa: BLE001 - anything else: named; the refill below still runs
                self._start_failed('WORKER_SPAWN_FAILED')
            finally:
                self._refill()
        threading.Thread(target=first, name='ptm-match-worker-start', daemon=True).start()
        return self

    def state(self):
        """'ready' once the first child and its spare have both started (so the first kill already has a spare to
        hand over to), and while any child is available after that; 'failed' if the last start failed and none is
        available; else 'pending'."""
        if self._spare_ready_once and (self._active is not None or self._spare is not None):
            return 'ready'
        if self._last_error is not None and self._active is None and self._spare is None:
            return 'failed'
        return 'pending'

    # ---------------------------------------------------------------- matching

    def match(self, spec, wait=None):
        """The child's answer to `spec`. Waits for the child at most `wait` seconds (default `lock_wait`), then raises
        Unavailable('BUSY'); a match still running after `time_limit` seconds is killed (MATCH_TIME_LIMIT)."""
        if not self._lock.acquire(timeout=self.lock_wait if wait is None else wait):
            raise self._unavailable('BUSY')  # 503: the child is held by earlier matches
        try:
            if self._active is None or not self._active.alive():
                if self._active is not None:
                    self._active.kill()
                self._active = self._take_spare()
                self._refill()
                if self._active is None:
                    # No worker is built yet (a flood outran the spare's rebuild): refuse now rather than build one
                    # on this request's path, so a match is answered or refused within its wait plus the time limit.
                    raise self._unavailable('BUSY')
            child, answer, failure = self._active, None, 'MATCH_TIME_LIMIT'
            try:
                child.process.stdin.write(json.dumps(spec) + '\n')
                child.process.stdin.flush()
                answer = child.read(self.time_limit)
            except Exception:  # noqa: BLE001 - a dead child, a broken pipe, or something that is not an answer
                failure = 'MATCH_WORKER_FAILED'
            finally:
                if answer is None:  # timed out or failed after the write: the child is never reused
                    child.kill()
                    self._active = self._take_spare()
                    self.kills += 1
                    self.on_event('match_killed', reason=failure)
                    self._refill()
            if answer is None:
                raise self._unavailable(failure)
            if not (self.ANSWERS & set(answer)):
                # An internal failure in the child (MemoryError included) may have left it broken: kill it and
                # never reuse it, as after a time limit; the request is still answered as an internal error
                # (D52b's review; the fix re-applied after D52b's code was reverted).
                child.kill()
                self._active = self._take_spare()
                self.kills += 1
                self.on_event('match_killed', reason='MATCH_WORKER_INTERNAL')
                self._refill()
        finally:
            self._lock.release()
        return self._result(answer)

    def close(self):
        with self._spare_lock:
            self._closed = True
            spare, self._spare = self._spare, None
        if spare is not None:
            spare.kill()
        with self._lock:
            if self._active is not None:
                self._active.kill()
                self._active = None


class IsolatedStoreQuery(IsolatedMatcher):
    """The MIMIC demo's aggregate matches (store_query.StoreService), each bounded by `time_limit` seconds, in children
    of their own. `config`: {"store", "d_items", "pin", "expected_snapshot_id", "search_budget"}."""

    ANSWERS = frozenset({'ok', 'refused', 'unavailable', 'violation'})

    def __init__(self, config, root=None, time_limit=2.0, memory_mib=0, lock_wait=3.0, on_event=None):
        super().__init__(None, root, time_limit, memory_mib, lock_wait, on_event)
        self.config = json.dumps(config)

    def _command(self, scratch):
        return [sys.executable, '-I', str(Path(__file__).resolve()), '--store-query', self.config, str(scratch)]

    def _unavailable(self, code):
        import store_query
        return store_query.Unavailable(code)

    def _result(self, answer):
        import store_query
        if 'ok' in answer:
            return answer['ok']
        if 'refused' in answer:
            raise store_query.QueryError(answer['refused'])
        if 'unavailable' in answer:
            raise store_query.Unavailable(answer['unavailable'])
        if 'violation' in answer:
            raise store_query.AggregateRuleViolation()
        raise RuntimeError('INTERNAL_ERROR')


if __name__ == '__main__':
    if sys.argv[1] == '--store-query':
        store_query_child_main(sys.argv[2])
    else:
        child_main(*sys.argv[1:5])
