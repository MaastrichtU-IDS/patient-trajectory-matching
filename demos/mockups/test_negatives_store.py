"""W17: documented absences on the store (plan v2.2, 4.2 and S7): the sidecar beside the snapshot, built only by the
process that built the snapshot and opened, pinned, by a hosted child; the dispatcher's routing; the answers of negative
requests; the refusals; the re-implemented letter filter and the pinned constants. Run after `synthetic/generate.py`, with
DuckDB installed.
"""
import copy
import json
from pathlib import Path
import shutil
import sys
import tempfile
import threading
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import store_served  # noqa: E402
import store_trajectory  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import store_conditions as sc  # noqa: E402
from patterns import store_conditions_coded as cc  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import store_negatives as sn  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402
from patterns import trajectory_graph as tg  # noqa: E402

COHORT = store_trajectory.COHORT
DAY = 1440
YEARS20 = 20 * 365 * DAY
CODED = {'profile': 'execution-store-conditions-1.3', 'steps': {}, 'exclude_kinds': ['mention']}


def q(steps, relations=(), **extra):
    return {'profile': 'trajectory-graph-1.0', 'steps': list(steps), 'relations': list(relations), **extra}


def nstep(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'polarity': 'absent', 'occurrence': occurrence}


class SidecarStoreTests(unittest.TestCase):
    """One served store (the page cohort), its sidecar, and the requests that read it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.tmp.name)
        cls.cohort = json.loads(COHORT.read_text())
        cls.pids = sorted(p['patient_id'] for p in cls.cohort['patients'])
        cls.windows = {pid: {'start': 0, 'end': YEARS20} for pid in cls.pids}
        before = len(store_trajectory.SIDECAR_BUILDS)
        cls.served = store_trajectory.TrajectoryStore(COHORT, cls.root / 'served').start()
        cls.served._wait()
        cls.builds = len(store_trajectory.SIDECAR_BUILDS) - before

    @classmethod
    def tearDownClass(cls):
        cls.served.close()
        cls.tmp.cleanup()

    def match(self, query, conditions=None, **extra):
        return self.served.match({'query': query, 'conditions': conditions, 'windows': self.windows, **extra})

    def test_the_sidecar_sits_beside_the_snapshot_never_in_it(self):
        store = self.served._store
        side = sn.sidecar_path(store.path)
        self.assertEqual(self.builds, 1)
        self.assertEqual(side.parent, store.path.parent)
        self.assertTrue((side / sn.MANIFEST).is_file() and (side / sn.PARQUET).is_file())
        self.assertFalse(any(p.name == sn.PARQUET or 'negatives' in p.name for p in store.path.rglob('*')))
        self.assertFalse(any('negatives' in f for f in store.manifest['files']))
        # the store's default open checks its files, the sidecar's beside it changing nothing
        with es.open_store(store.path) as again:
            self.assertEqual(again.snapshot_id, store.snapshot_id)
            self.assertEqual(again.verified, 'files')
        self.assertEqual(self.served.status()['negatives_id'], self.served.negatives.id)

    def test_dev_regression_documented_absent(self):
        out = self.match(q([nstep('N', 'dev_regression')]))
        found = [r for r in out['results'] if r['status'] in ('exact', 'possible')]
        with_negations = {p['patient_id'] for p in self.cohort['patients'] for r in p['records']
                          if r['kind'] == 'note' and any(m['assertion'] == 'absent' and m['experiencer'] == 'patient'
                                                         and m['concept'] == 'dev_regression' for m in r.get('mentions', []))}
        self.assertEqual({r['patient_id'] for r in found}, with_negations)
        r = found[0]['binding']['N']
        self.assertEqual((r['polarity'], r['kind'], r['concept']), ('absent', 'mention', 'dev_regression'))
        self.assertTrue(r['display'] and r['span'] and r['start'][0] <= r['start'][1])
        self.assertEqual(self.direct(q([nstep('N', 'dev_regression')]))['context']['negatives_id'], self.served.negatives.id)
        # review S-1: the store's trusted engine call renames negative rows; skipped (plant), none binds the negative step
        with mock.patch.object(tg, '_W17_DEFECT', 'negatives_not_renamed'):
            planted = self.direct(q([nstep('N', 'dev_regression')]))
        self.assertFalse([r for r in planted['results'] if r['status'] in ('exact', 'possible')])

    def direct(self, query, conditions=None):
        import store_parity
        micros = {pid: {'start': self.served.births[pid] + w['start'] * store_trajectory.MINUTE,
                        'end': self.served.births[pid] + w['end'] * store_trajectory.MINUTE}
                  for pid, w in self.windows.items()}
        return sc.match(self.served._store, store_parity.to_micros(query), micros, conditions=conditions)

    def test_partial_keeps_polarity_and_its_plant(self):
        """D61 partial (S5 iv, plan v2.3 T2): a part without the negative step is asked as R-N; the plant
        `partial_keeps_negative` keeps N in every part, so k falls where R-N is found."""
        spec_q = q([nstep('N', 'dev_regression'), {'id': 'A', 'concept': 'seizure', 'occurrence': 'any'}],
                   [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'A', 'min': 0}])
        from patterns import store_partial
        with mock.patch.object(store_partial, 'DEADLINE_S', 1e9):
            out = self.match(spec_q, partial=True)
            with mock.patch.object(store_trajectory, '_W17_DEFECT', 'partial_keeps_negative'):
                planted = self.match(spec_q, partial=True)
        k = lambda o: {r['patient_id']: r['partial']['k'] for r in o['results'] if r.get('partial')}  # noqa: E731
        got, bad = k(out), k(planted)
        self.assertTrue(got)
        self.assertTrue(any(v == 1 for v in got.values()))
        self.assertTrue(any(bad[p] < got[p] for p in got), 'the plant moves no k')
        # a patient whose part without N is found: N not found, and that part is R-N (A alone)
        without = [r for r in out['results'] if r.get('partial') and r['partial']['steps']['N'] != 'found']
        self.assertTrue(without)
        self.assertTrue(all(r['partial']['k'] == 1 and r['partial']['largest']['steps'] == ['A'] for r in without))

    def test_gene_negatives_and_coverage(self):
        out = self.direct(q([nstep('N', 'gene:SCN1A')]))
        found = {r['patient_id']: r for r in out['results'] if r['status'] == 'exact'}
        nrv = {p['patient_id'] for p in self.cohort['patients'] for r in p['records'] if r['kind'] == 'genetic_result'
               and (r.get('attributes') or {}).get('gene') == 'SCN1A'
               and (r.get('attributes') or {}).get('classification') in sn.NEGATIVE}
        self.assertEqual(set(found), nrv)
        self.assertEqual(out['context']['negatives_id'], self.served.negatives.id)
        # C7: a bound gene negative is described with its method, classification and report (served, W17 S2 finding)
        served = self.match(q([nstep('N', 'gene:SCN1A')]))
        bound = [r['binding']['N'] for r in served['results'] if r['status'] == 'exact']
        self.assertTrue(bound)
        for b in bound:
            self.assertTrue(b['method'] and b['classification'] in sn.NEGATIVE and b['report_record_id'] and b['start'])
        # a concept no source documents absent: not comparable, NO_SOURCE_RECORDS_CONCEPT, for every windowed patient
        none = self.direct(q([nstep('N', 'febrile_seizure')]))
        self.assertEqual({(r['status'], r.get('reason')) for r in none['results']},
                         {('not_comparable', 'NO_SOURCE_RECORDS_CONCEPT')})
        # coded only: letter negatives left out (dev_regression documented by no source), gene negatives kept
        coded = self.direct(q([nstep('N', 'dev_regression')]), CODED)
        self.assertEqual({r['status'] for r in coded['results']}, {'not_comparable'})
        self.assertEqual({r['patient_id'] for r in self.direct(q([nstep('N', 'gene:SCN1A')]), CODED)['results']
                          if r['status'] == 'exact'}, nrv)

    def test_a_request_without_a_negative_step_is_unchanged(self):
        """A smoke test on this branch (the dispatcher's answer equals the routed module's own). Byte identity with the
        merge base is carried by S5 (i) only (tools/w17_measure.py), not here."""
        import store_parity
        micros = {pid: {'start': self.served.births[pid], 'end': self.served.births[pid] + YEARS20 * store_trajectory.MINUTE}
                  for pid in self.pids}
        for query, conditions in ((q([{'id': 'A', 'concept': 'febrile_seizure'}]), None),
                                  (q([{'id': 'A', 'concept': 'dev_regression'}]), None),
                                  (q([{'id': 'A', 'concept': 'febrile_seizure'}]), CODED)):
            routed = sc.match(self.served._store, query, micros, conditions=conditions)
            module = cc if conditions else __import__('patterns.store_conditions_relative', fromlist=['x'])
            self.assertEqual(routed, module.match(self.served._store, query, micros, conditions=conditions))
            self.assertNotIn('negatives_id', routed['context'])
            with mock.patch.object(sc, '_NEGATIVES_DEFECT', 'context_negatives_id_always'):
                self.assertIn('negatives_id', sc.match(self.served._store, query, micros, conditions=conditions)['context'])
        del store_parity

    def test_refusals_by_name(self):
        store = self.served._store
        micros = {pid: {'start': self.served.births[pid], 'end': self.served.births[pid] + YEARS20 * store_trajectory.MINUTE}
                  for pid in self.pids}
        neg = q([nstep('N', 'dev_regression'), {'id': 'A', 'concept': 'febrile_seizure'}],
                [{'id': 'r', 'kind': 'after', 'from': 'N', 'to': 'A', 'min': 0}])
        # any store entry other than the negatives module: the engine refuses
        for call in (lambda: es.match(store, neg, micros), lambda: es.candidates(store, neg)):
            with self.assertRaisesRegex(ValueError, 'NEGATIVE_STEP_UNSUPPORTED'):
                call()
        cases = {
            'NEGATIVE_STEP_CONDITIONED': {'profile': 'execution-store-conditions-1.1', 'steps': {'N': {'unit': 'kg', 'le': '9'}}},
            'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED': {'profile': 'execution-store-conditions-1.1',
                                                          'steps': {'A': {'occurrence': {'nth': 2}}}},
        }
        for code, conditions in cases.items():
            with self.subTest(code=code), self.assertRaisesRegex(ValueError, code):
                sc.match(store, neg, micros, conditions=conditions)
        with self.assertRaisesRegex(ValueError, 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED'):
            sc.match(store, neg, micros, conditions={'profile': 'execution-store-conditions-gene-1.0',
                                                    'steps': {'A': {'gene': gc.GENE_SPEC}}})
        # an index window: refused by the server before the narrowing, and by the facade for a caller that bypasses it
        index = {'rule': 'index_anchor_v1', 'start': {'step': 'A', 'offset': 0}, 'end': None}
        with self.assertRaises(store_trajectory.RequestError) as caught, \
                mock.patch('index_hull.narrow', side_effect=AssertionError('narrowed')):
            self.match(neg, index=index)
        self.assertEqual(str(caught.exception), 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED')
        import index_simplify
        with self.assertRaisesRegex(es.StoreError, 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED'):
            index_simplify.simplify(store, neg, None, index, micros, {})
        # the engine's own refusals reach the page through the store
        for query, code in ((q([{**nstep('N', 'dev_regression'), 'duration': {'min': 1}}]), 'NEGATIVE_STEP_HAS_NO_END'),
                            (q([nstep('N', ['dev_regression', 'hypomelanotic_macule'])]),
                             'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED')):
            with self.subTest(code=code), self.assertRaises(store_trajectory.StoreRefused) as caught:
                self.match(query)
            self.assertEqual(str(caught.exception), code)

    def test_sidecar_refusals(self):
        store = self.served._store
        side = sn.sidecar_path(store.path)
        tmp = Path(tempfile.mkdtemp(dir=self.root))
        try:
            fake = mock.Mock(path=tmp / 'snap', snapshot_id=store.snapshot_id, files_digest='x')
            with self.assertRaisesRegex(es.StoreError, 'NEGATIVES_NOT_BUILT'):
                sn.open_sidecar(fake)
            copy_ = sn.sidecar_path(fake.path)
            shutil.copytree(side, copy_)
            self.assertEqual(sn.open_sidecar(fake).id, self.served.negatives.id)
            manifest = json.loads((copy_ / sn.MANIFEST).read_text())
            other = mock.Mock(path=fake.path, snapshot_id='0' * 64, files_digest='y')
            with self.assertRaisesRegex(es.StoreError, 'NEGATIVES_SNAPSHOT_MISMATCH'):
                sn.open_sidecar(other)
            (copy_ / sn.PARQUET).write_bytes((copy_ / sn.PARQUET).read_bytes() + b'x')
            with self.assertRaisesRegex(es.StoreError, 'NEGATIVES_SNAPSHOT_MISMATCH'):
                sn.open_sidecar(mock.Mock(path=fake.path, snapshot_id=store.snapshot_id, files_digest='z'))
            del manifest
        finally:
            shutil.rmtree(tmp)
        other = copy.deepcopy(self.cohort)
        other['patients'][0]['records'] = other['patients'][0]['records'][:-1]
        with self.assertRaisesRegex(es.StoreError, 'NEGATIVES_SNAPSHOT_MISMATCH'):
            sn.check_cohort(store, other)
        with mock.patch.object(sn, 'cohort_digest', return_value=self.served.negatives.manifest['cohort_sha256']), \
                self.assertRaisesRegex(es.StoreError, 'NEGATIVES_NOT_THE_SERVED_COHORT'):
            sn.check_cohort(store, {**self.cohort, 'patients': self.cohort['patients'][1:]})

    def test_a_hosted_child_opens_the_parents_sidecar_and_never_builds(self):
        store = self.served._store
        specs = [{'query': q([nstep('N', 'dev_regression', 'last'), {'id': 'A', 'concept': 'febrile_seizure'}],
                             [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'N', 'min': 0}]), 'windows': self.windows},
                 {'query': q([nstep('N', 'gene:SCN1A')]), 'windows': self.windows},
                 {'query': q([nstep('N', 'hypomelanotic_macule', 'first')]), 'windows': self.windows, 'partial': True}]
        before = len(store_trajectory.SIDECAR_BUILDS)
        child = self.child(store)
        try:
            self.assertEqual(len(store_trajectory.SIDECAR_BUILDS), before)
            self.assertEqual(child.negatives.id, self.served.negatives.id)
            for spec in specs:
                mine, theirs = self.served.match(spec), child.match(spec)
                for out in (mine, theirs):
                    out.pop('elapsed_ms'), out.pop('partial_ms', None)
                self.assertEqual(mine, theirs)
        finally:
            child.close()
        with mock.patch.object(store_trajectory, '_W17_DEFECT', 'child_builds_sidecar'):
            planted = self.child(store)
            planted.close()
        self.assertGreater(len(store_trajectory.SIDECAR_BUILDS), before)

    def child(self, store):
        """`match_worker.open_parents_snapshot`, in this process, with its two replacements undone afterwards."""
        snapshot, snapshot_id, opener = store.path, store.snapshot_id, es.open_store
        def pinned(path, *args, **kwargs):
            return opener(path, *args, **{**kwargs, 'expected_snapshot_id': snapshot_id})
        with mock.patch.object(store_served, 'build', lambda *a, **k: Path(snapshot)), \
                mock.patch.object(es, 'open_store', pinned):
            child = store_trajectory.TrajectoryStore(COHORT, self.root / 'child').start()
            child._ready.wait(300)
        return child

    def test_the_loaded_negatives_context_is_per_thread_on_the_store(self):
        store = self.served._store
        micros = {pid: {'start': self.served.births[pid], 'end': self.served.births[pid] + YEARS20 * store_trajectory.MINUTE}
                  for pid in self.pids}
        neg = q([nstep('N', 'dev_regression')])
        inside, done, seen = threading.Event(), threading.Event(), []
        real = sn._negative_events
        def slow(*args, **kwargs):
            inside.set()
            done.wait(10)
            return real(*args, **kwargs)
        def other():
            inside.wait(10)
            try:
                tg.PreparedQuery(neg)  # what `es.match` does first
                seen.append('accepted')
            except tg.TrajectoryError as error:
                seen.append(str(error))
            done.set()
        with mock.patch.object(sn, '_negative_events', slow):
            t = threading.Thread(target=other)
            t.start()
            sc.match(store, neg, micros)
            t.join(10)
        self.assertEqual(seen, ['NEGATIVE_STEP_UNSUPPORTED'])


class FilterAndConstantsTests(unittest.TestCase):
    """The letter filter written again equals the converter's; the constants copied are the store's."""

    def test_constants_are_the_stores(self):
        self.assertEqual(sn.PERFORMED, si.PERFORMED)
        self.assertEqual(sn.NOTE_KINDS, si.MENTION_KINDS)
        self.assertEqual((sn.NEGATIVE, sn.NOT_NEGATIVE), (gc.NEGATIVE, gc.NOT_NEGATIVE))
        self.assertEqual(sn.GENE_PREFIX, es.GENE_CONCEPT_PREFIX)
        self.assertEqual(sn.LETTER_KIND, es.MENTION_KIND)
        self.assertEqual(sn.GENE_KIND, gc.GENE_KINDS[0])
        # C12: the context texts a request without a negative step reads are the store's own, unedited
        self.assertEqual(es.COVERAGE_RULE, 'window_overlap_source_concepts_v1')

    def cohorts(self):
        out = [json.loads(COHORT.read_text())]
        for seed in (4601, 5201):
            path = Path(f'/tmp/w17dev/c{seed}.json')
            if path.is_file():
                out.append(json.loads(path.read_text()))
        return out

    def test_the_letter_filter_equals_the_converters(self):
        """Record level (STOP 2 review): the mentions the converter reaches and skips as `mention_absent_patient` (in a
        performed, unsuperseded note) are, by id, the letter negatives plus the gene concepts' (left out by name)."""

        class Seen(dict):
            """A mention that logs when the converter reads its assertion: it reached the mention."""
            log = None

            def __getitem__(self, key):
                if key == 'assertion':
                    Seen.log.append(self.ident)
                return super().__getitem__(key)

        compared = 0
        for cohort in self.cohorts():
            codes = si._codes(cohort)
            rows = sn.letter_negatives(cohort)
            for patient in cohort['patients']:
                compared += len(rows[patient['patient_id']])
                traced = copy.deepcopy(patient)
                for r in traced['records']:
                    if 'mentions' in r:
                        r['mentions'] = [Seen(m) for m in r['mentions']]
                        for i, m in enumerate(r['mentions']):
                            m.ident = (f"{r['source']}/{r['record_id']}#n{i}", dict.get(m, 'concept'))
                Seen.log = []
                _, skipped = si.convert_patient(traced, codes)
                skipped_ids = {ident for ident in Seen.log
                               for r in [next(x for x in traced['records'] if ident[0].startswith(f"{x['source']}/{x['record_id']}#"))]
                               for m in [r['mentions'][int(ident[0].rsplit('#n', 1)[1])]]
                               if dict.get(m, 'assertion') == 'absent' and dict.get(m, 'experiencer') == 'patient'}
                mine = {(row['negative_id'], row['concept']) for row in rows[patient['patient_id']]}
                gene = {x for x in skipped_ids if x[1].startswith('gene:')}
                with self.subTest(cohort=cohort.get('seed'), patient=patient['patient_id']):
                    self.assertEqual(len(skipped_ids), skipped.get('mention_absent_patient', 0))
                    self.assertEqual(mine, skipped_ids - gene)
        # The page cohort alone (as in CI) gives 512; the local development cohorts, when present, add more.
        self.assertGreater(compared, 1000 if len(self.cohorts()) > 1 else 400)

    def test_report_negatives_follow_d38s_order(self):
        r = lambda t, c: {'recorded_at': t, 'classification': c}  # noqa: E731
        self.assertEqual([i for i, _ in sn.report_negatives([r(1, 'no relevant variant'), r(2, 'pathogenic'),
                                                             r(3, 'no relevant variant')])], [0])
        self.assertEqual([i for i, _ in sn.report_negatives([r(1, 'benign'), r(2, 'likely benign')])], [0, 1])
        self.assertEqual(sn.report_negatives([r(1, None), r(2, 'benign')]), [])
        self.assertEqual([i for i, _ in sn.report_negatives([r(5, 'benign'), r(1, 'no relevant variant')])], [1, 0])
        with mock.patch.object(sn, '_DEFECT', 'gene_negative_after_finding'):
            self.assertEqual([i for i, _ in sn.report_negatives([r(1, 'no relevant variant'), r(2, 'pathogenic'),
                                                                 r(3, 'no relevant variant')])], [0, 2])
        with mock.patch.object(sn, '_DEFECT', 'gene_benign_not_negative'):
            self.assertEqual(sn.report_negatives([r(1, 'benign')]), [])


class GateTests(unittest.TestCase):
    """Plan 4.1 (A1): one gate predicate, `trajectory_graph.negative_steps`, at every W17 branch (checked on the source);
    and `random_case`'s stream, which W17 must leave as it is (plan 5)."""

    W17_MODULES = (ROOT / 'patterns/trajectory_graph.py', ROOT / 'patterns/store_conditions.py',
                   ROOT / 'patterns/store_negatives.py', HERE / 'store_trajectory.py', HERE / 'index_simplify.py')
    # the functions that may read a `polarity` against "absent" themselves: the predicate on steps, and the engine's
    # reading of negative records (an event's polarity, which no request gate stands for)
    READERS = {('trajectory_graph.py', 'negative_steps'), ('trajectory_graph.py', 'with_polarity')}

    @staticmethod
    def _functions(tree):
        import ast
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                yield node

    @staticmethod
    def _calls(node, name):
        import ast
        return any(isinstance(n, ast.Call) and (getattr(n.func, 'attr', None) == name or getattr(n.func, 'id', None) == name)
                   for n in ast.walk(node))

    def test_only_the_predicate_reads_a_steps_polarity(self):
        import ast
        found = set()
        for path in self.W17_MODULES:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for f in self._functions(tree):
                for n in ast.walk(f):
                    if isinstance(n, ast.Compare) and any(isinstance(c, ast.Constant) and c.value == 'absent'
                                                          for c in [n.left, *n.comparators]):
                        text = ast.unparse(n)
                        if 'polarity' in text:
                            found.add((path.name, f.name))
        self.assertTrue(found)
        # nested functions are walked by their parents too: keep the innermost names only
        self.assertLessEqual(found, self.READERS, found - self.READERS)

    def test_every_w17_branch_tests_the_predicate(self):
        import ast
        tree = ast.parse((ROOT / 'patterns/store_conditions.py').read_text(encoding='utf-8'))
        functions = {f.name: f for f in self._functions(tree)}
        self.assertTrue(self._calls(functions['_negative'], 'negative_steps'))
        # the module is reached only under `if ... _negative(query)`
        imports = [n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom) and any(a.name == 'store_negatives' for a in n.names)]
        self.assertEqual(len(imports), 1)
        guarded = [n for n in ast.walk(functions['_module']) if isinstance(n, ast.If) and self._calls(n.test, '_negative')
                   and any(imports[0] is m for m in ast.walk(n))]
        self.assertEqual(len(guarded), 1)
        for name in ('match', 'match_context'):  # the count hook is skipped by the same predicate
            self.assertTrue(self._calls(functions[name], '_negative'), name)
        for path, name in ((ROOT / 'patterns/store_negatives.py', 'is_negative_request'),
                           (ROOT / 'patterns/store_negatives.py', '_kinds'),
                           (ROOT / 'patterns/store_negatives.py', '_wanted'),
                           (HERE / 'index_simplify.py', 'index_negative')):
            functions = {f.name: f for f in self._functions(ast.parse(path.read_text(encoding='utf-8')))}
            with self.subTest(name=name):
                self.assertTrue(self._calls(functions[name], 'negative_steps'))
        tree = ast.parse((ROOT / 'patterns/trajectory_graph.py').read_text(encoding='utf-8'))
        functions = {f.name: f for f in self._functions(tree)}
        for name in ('internal_query', 'validate_query'):
            with self.subTest(name=name):
                self.assertTrue(self._calls(functions[name], 'negative_steps'))

    def test_random_case_stream_unchanged(self):
        """The digest of 2,400 cases of `random_case`, computed at the base commit (2c7f61b)."""
        import hashlib
        import random
        from patterns import test_trajectory_graph as t
        h = hashlib.sha256()
        for seed in range(400):
            for shape in ('chain', 'tree', 'graph'):
                for intervals in (False, True):
                    q, p = t.random_case(random.Random(f'w17-stream-{shape}-{intervals}-{seed}'), shape, intervals)
                    h.update(json.dumps([q, p], sort_keys=True, default=str).encode())
        self.assertEqual(h.hexdigest(), '3c45649bceaf87237982c075adc4a080a1fa73c2cea9bb08c297e3e6f1e573a3')


if __name__ == '__main__':
    unittest.main()
