"""W17: the trajectory page's translated requests answered as the server answers them: the store side of
`test_negatives_page.cjs` (plan v2.3, 4.3 and 6 C).

    python demos/mockups/negatives_parity.py match COHORT.json REQUESTS.json    # {"requests": [{"name", "spec"}]}
    python demos/mockups/negatives_parity.py match COHORT.json < REQUESTS.json    # the same, read from stdin

Each `spec` is what the page posts to `/api/trajectory-store/match` (trajectory/store_request.js `storeRequest`, plus
`"partial": true` for D61's second request). They are answered by `store_trajectory.TrajectoryStore` built on COHORT in
a scratch directory outside the repository: the converter's snapshot, its sidecar of documented absences beside it
(`patterns/store_negatives.py`), and the dispatcher (`store_conditions.match`), so a request with a negative step goes
through `store_negatives` as the server's would, and every other request as before. The answer is
`{name: answer}`, an answer being the store's JSON or `{"error": code, "by": who}` for a named refusal, as the server
sends it. A request may also name `candidates`, {key: {concept}}, and `left_out`, the kinds a coded-only request leaves
out: the answer then adds `<name>#candidates`, each patient's store events per key in minutes from birth
(`store_parity.candidates`), for naming a difference from the page. Nothing here reads `truth`, `quality` or a truth link; the cohort only needs the synthetic dataset id.
"""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parents[1]))
import store_parity  # noqa: E402
import store_trajectory  # noqa: E402


def answer_all(cohort, requests):
    with tempfile.TemporaryDirectory(prefix='ptm-w17-page-') as root:
        served = store_trajectory.TrajectoryStore(Path(cohort), Path(root) / 'served').start()
        try:
            served._wait()
            out = {'#status': {k: v for k, v in served.status().items() if k in ('negatives_id', 'snapshot_id', 'status')}}
            for r in requests:
                try:
                    out[r['name']] = served.match(r['spec'])
                except store_trajectory.RequestError as error:
                    out[r['name']] = {'error': str(error), 'by': error.by}
                if r.get('candidates'):
                    with served._lock:
                        out[r['name'] + '#candidates'] = store_parity.candidates(
                            served._store, r['candidates'], served.births, tuple(r.get('left_out', ())))
            return out
        finally:
            served.close()


def main(argv):
    if len(argv) not in (2, 3) or argv[0] != 'match':
        print(__doc__, file=sys.stderr)
        return 2
    if len(argv) == 3:  # the requests in a file (the test's way: a large stdin can deadlock against its writer)
        with open(argv[2], encoding='utf-8') as f:
            requests = json.load(f)['requests']
    else:
        requests = json.load(sys.stdin)['requests']
    print(json.dumps(answer_all(argv[1], requests)))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
