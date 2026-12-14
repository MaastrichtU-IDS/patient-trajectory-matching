#!/usr/bin/env python3
"""A match worker with planted slow sub-requests, for `test_server_access.HostedPartialDeadlineTests` only (D61b). Nothing in the
server or the worker reaches for it: the test's subclass of `match_worker.IsolatedMatcher` overrides `_command` to start this script
in place of `match_worker.py`, with the same arguments after a file that names the plant.

    d61b_planted_worker.py PLAN_FILE COHORT SCRATCH SNAPSHOT SNAPSHOT_ID

`PLAN_FILE` holds one word, read at every request: `none`, `a` or `b`. Only a request with `partial: true` is touched. The first
`store_conditions.match` call of a request is the main match; the rest are the partial's sub-requests (the fixed-only check first).
With D the partial's deadline (`store_partial.DEADLINE_S`, read here, so that the plant follows the constant):

- `a`: the main match is padded to end at D - 0.35 s from the call's start; a sub-request starting after D - 0.21 s takes 0.4 s
  more, the earlier ones 0.05 s more. So the guard (clock plus the longest sub-request so far under D) lets one 0.4 s sub-request
  start just under the deadline, about 5x the longest before it.
- `b`: the main match is padded to end at D - 0.05 s; the first sub-request (the fixed-only check, which the guard cannot
  estimate) takes 0.4 s more.

A uniform plant would be predicted exactly by the guard, so it could not show a deadline that is too late.
"""
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parents[1])]


def pause(seconds):
    """Wait `seconds` by spinning: a sleep in a child process can overshoot by 0.1 s or more (macOS timer coalescing), which would
    move the plant by as much as the margins it tests."""
    end = time.perf_counter() + seconds
    while time.perf_counter() < end:
        pass


def main(argv):
    plan_file, rest = Path(argv[1]), argv[2:]
    import match_worker
    import store_trajectory
    from patterns import store_conditions as sc
    from patterns import store_partial

    state = {'t0': 0.0, 'calls': 0, 'plan': 'none'}
    original_match, original_sc = store_trajectory.TrajectoryStore.match, sc.match

    def match(self, spec):
        state.update(t0=time.perf_counter(), calls=0, plan=plan_file.read_text().strip() if spec.get('partial') else 'none')
        return original_match(self, spec)

    def sc_match(*args, **kwargs):
        state['calls'] += 1
        call, plan, d = state['calls'], state['plan'], store_partial.DEADLINE_S
        elapsed = time.perf_counter() - state['t0']
        answer = original_sc(*args, **kwargs)
        if plan == 'none':
            return answer
        if call == 1:                       # the main match: padded to end at the planted time
            until = d - 0.35 if plan == 'a' else d - 0.05
            pause(state['t0'] + until - time.perf_counter())
        elif plan == 'a':
            pause(0.4 if elapsed > d - 0.21 else 0.05)
        elif plan == 'b' and call == 2:
            pause(0.4)
        return answer

    store_trajectory.TrajectoryStore.match, sc.match = match, sc_match
    match_worker.child_main(*rest)


if __name__ == '__main__':
    main(sys.argv)
