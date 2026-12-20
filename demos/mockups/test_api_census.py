"""The public engine API on every request the page sends (roadmap W3): `patterns.api.match` against `store_conditions.match`.

Each case of the census and the templates (`e3d_requests.cjs`, run by node over the page cohort) is formed into the matched
request as `TrajectoryStore.match` forms it (the converter to the store's clock, the index narrowing and simplification where
the case has an `index`), and the facade and the dispatcher each answer it. The two answers are compared as JSON text, byte
for byte; a refusal is compared by type, message and code, and `api.refusal_code(e)` must equal `store_trajectory.refusal_code(e)`.

Needs node (`NODE`, as `test_store_trajectory.py`), DuckDB and the synthetic cohort (`synthetic/generate.py`); skipped
without them. Synthetic data only.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import store_trajectory as st  # noqa: E402

NODE = os.environ.get('NODE', 'node')
_CASES = []


def page_cases():
    if not _CASES:
        for name in ('census', 'templates'):
            try:
                out = subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(st.COHORT), '--set', name],
                                     check=True, capture_output=True, text=True, cwd=ROOT).stdout
            except OSError:
                raise unittest.SkipTest('node is not available')
            _CASES.extend(json.loads(out)['cases'])
    return _CASES


def outcome(call):
    """('answer', JSON text, None) or ('refused', (type, message, server's code), the error)."""
    try:
        return 'answer', json.dumps(call()), None
    except ValueError as error:
        return 'refused', (type(error).__name__, str(error), st.refusal_code(error)), error


@unittest.skipUnless(st.COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class CensusIdentityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
        except ImportError:
            raise unittest.SkipTest('needs DuckDB')
        cls.cases = page_cases()
        cls.served = st.TrajectoryStore(st.COHORT).start()
        cls.store = cls.served._wait()

    @classmethod
    def tearDownClass(cls):
        cls.served.close()

    def formed(self, case):
        """(matched query, windows in micros, conditions in micros), as `TrajectoryStore.match` forms them."""
        import index_hull
        import index_simplify
        import store_parity
        spec = {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor') if k in case}
        query, conditions, windows = st.check_request(spec, self.served.births)
        micros = {pid: None if w is None else {'start': self.served.births[pid] + w['start'] * st.MINUTE,
                                               'end': self.served.births[pid] + w['end'] * st.MINUTE}
                  for pid, w in windows.items()}
        sent = store_parity.to_micros(query)
        matched, index = sent, spec.get('index')
        if index is not None:
            micros, _, found = index_hull.narrow(self.store, sent, conditions, index, micros, st.MINUTE, threads=st.WORKERS)
            matched = index_simplify.simplify(self.store, sent, conditions, index, micros, found)['query']
        return matched, micros, store_parity.conditions_micros(conditions)

    def test_every_page_request_is_answered_alike_by_the_facade_and_the_dispatcher(self):
        from patterns import api
        from patterns import store_conditions as sc
        answered = refused = unformed = 0
        for n, case in enumerate(self.cases):
            label = (case.get('name'), case.get('setting'))
            try:
                with self.served._lock:
                    matched, micros, conditions = self.formed(case)
            except (st.RequestError, ValueError) as error:   # refused before the match: the server's, not the facade's
                unformed += 1
                if isinstance(error, ValueError):
                    self.assertEqual(api.refusal_code(error), st.refusal_code(error), label)
                continue
            direct_call = lambda: sc.match(self.store, matched, micros, workers=st.WORKERS, conditions=conditions)  # noqa: E731
            facade_call = lambda: api.match(self.store, matched, micros, conditions, workers=st.WORKERS)  # noqa: E731
            with self.served._lock:
                if n % 2 == 0:   # alternate which side runs first
                    direct = outcome(direct_call)
                    facade = outcome(facade_call)
                else:
                    facade = outcome(facade_call)
                    direct = outcome(direct_call)
            self.assertEqual(direct[:2], facade[:2], label)
            if direct[0] == 'answer':
                answered += 1
            else:
                refused += 1
                self.assertEqual(api.refusal_code(facade[2]), st.refusal_code(direct[2]), label)
        self.assertEqual(answered + refused + unformed, len(self.cases))
        self.assertGreater(answered, 200)
        self.assertGreater(refused, 20)
        print(f'\ncensus identity: {len(self.cases)} cases, {answered} answers identical, {refused} refusals with the same '
              f'code, {unformed} refused before the match')


if __name__ == '__main__':
    unittest.main()
