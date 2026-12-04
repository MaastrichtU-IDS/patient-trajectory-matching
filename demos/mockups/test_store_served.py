"""E3d: the served store's letter-mention rule (`store_served.py`, `store_trajectory.STORE_LINK`).

Run: python -m unittest demos/mockups/test_store_served.py   (needs the generated cohort and duckdb)
"""
from __future__ import annotations

import ast
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import store_parity  # noqa: E402
import store_served  # noqa: E402
import store_trajectory  # noqa: E402
from patterns import execution_store as es  # noqa: E402
from patterns import mention_link as lk  # noqa: E402
from patterns import store_conditions as sc  # noqa: E402
from patterns import store_conditions_gene as gc  # noqa: E402
from patterns import synthetic_ingest as si  # noqa: E402

COHORT = HERE / 'data' / 'synthetic-paediatric-rare.json'
MENTIONS = ('SELECT p.patient_id, e.event_id, e.start_lo, e.start_hi FROM events e JOIN patients p USING (patient_idx) '
            "WHERE e.kind = 'mention' ORDER BY 1, 2")
EVENTS = 'SELECT p.patient_id, e.event_id, e.kind, e.start_lo, e.start_hi, e.end_lo, e.end_hi FROM events e JOIN patients p USING (patient_idx) ORDER BY 1, 2'


def rows(snapshot, sql):
    with es.open_store(snapshot) as store:
        return store.query(sql)


def gk_build(cohort, root, label=False):
    """E3b's and E5a's GK arm, as `e3_measure.linked_patients` and `build_from` build it (the arm's own calls), optionally
    with the manifest label this module adds."""
    skipped, counts, link_counts = {}, {}, {}
    patients = list(lk.iter_patients(cohort, skipped, 'at_or_before_letter', True, gc, counts, None, lk.LINKED, link_counts))
    provenance = lk.synthetic_provenance(cohort, skipped, 'at_or_before_letter', True, gc, counts, None, lk.LINKED, link_counts)
    if label:
        provenance = {**provenance, 'labels': {**provenance['labels'], store_served.LABEL: lk.LINKED}}
    with es.StoreBuilder(root, si.synthetic_header(cohort)) as builder:
        for p in patients:
            builder.add(p)
        return builder.finish(provenance)


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class ServedStoreTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cohort = json.loads(COHORT.read_text())
        cls.tmp = tempfile.TemporaryDirectory()
        t = Path(cls.tmp.name)
        cls.counts = {}
        cls.p = store_parity.build(cls.cohort, t / 'p')
        cls.off = store_served.build(cls.cohort, t / 'off', None)
        cls.k = store_served.build(cls.cohort, t / 'k', 'linked_v1', cls.counts)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_off_is_the_parity_build_byte_for_byte(self):
        self.assertEqual(Path(self.off).name, Path(self.p).name)
        self.assertEqual(rows(self.off, EVENTS), rows(self.p, EVENTS))
        with es.open_store(self.off) as a, es.open_store(self.p) as b:
            self.assertEqual(a.manifest, b.manifest)
            self.assertIsNone(store_served.rule_of(a))

    def test_linked_is_the_gk_arm_with_the_rule_named(self):
        gk = gk_build(self.cohort, Path(self.tmp.name) / 'gk')
        labelled = gk_build(self.cohort, Path(self.tmp.name) / 'gkl', label=True)
        self.assertEqual(Path(self.k).name, Path(labelled).name)      # the same build, the label being the one addition
        self.assertNotEqual(Path(self.k).name, Path(gk).name)         # the label is in the provenance, hence in the id
        self.assertEqual(rows(self.k, EVENTS), rows(gk, EVENTS))      # and nothing else differs
        self.assertEqual(rows(self.k, MENTIONS), rows(gk, MENTIONS))
        with es.open_store(self.k) as store:
            self.assertEqual(store_served.rule_of(store), 'linked_v1')

    def test_the_snapshot_ids_differ_so_reuse_cannot_mix_rules(self):
        self.assertNotEqual(Path(self.k).name, Path(self.p).name)
        with es.open_store(self.k) as k, es.open_store(self.p) as p:
            self.assertNotEqual(k.manifest['input_digest'], p.manifest['input_digest'])
            self.assertEqual(k.manifest['dataset_id'], p.manifest['dataset_id'])

    def test_the_linker_and_its_rule_enter_the_provenance(self):
        skipped, counts, link_counts = {}, {}, {}
        list(lk.iter_patients(self.cohort, skipped, 'at_or_before_letter', True, gc, counts, None, 'linked_v1', link_counts))
        entry = store_served.provenance(self.cohort, skipped, counts, link_counts, 'linked_v1')['mention_link']
        self.assertEqual(entry['rule'], lk.RULE_TEXT)
        self.assertEqual(entry['module'], {lk.MODULE: lk.module_sha256()})
        self.assertTrue(entry['counts'])

    def test_linking_only_narrows_and_adds_or_removes_no_event(self):
        before, after = rows(self.p, EVENTS), rows(self.k, EVENTS)
        self.assertEqual([r[:3] for r in before], [r[:3] for r in after])           # the same events, ids and kinds
        self.assertEqual([r[5:] for r in before], [r[5:] for r in after])           # no end moves
        narrowed = 0
        for (pid, eid, kind, lo0, hi0, *_), (_, _, _, lo1, hi1, *_) in zip(before, after):
            if kind != 'mention':
                self.assertEqual((lo0, hi0), (lo1, hi1))
            else:
                self.assertTrue(lo0 <= lo1 <= hi1 <= hi0, (pid, eid))
                narrowed += (lo0, hi0) != (lo1, hi1)
        self.assertGreater(narrowed, 0)                                              # non-vacuous

    def test_coded_only_requests_answer_identically_on_both_builds(self):
        """A request that leaves the mention kind out reads no mention, so the linked start moves nothing."""
        from patterns import store_conditions_coded as scc
        from patterns import trajectory_graph as tg
        concept = next(c for c, v in self.cohort['concepts'].items() if v.get('kind') == 'medication')
        query = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': concept}], 'relations': []}
        births = store_parity.birth_micros(self.cohort)
        windows = {pid: {'start': b, 'end': b + 20000 * store_parity.MINUTE} for pid, b in births.items()}
        coded = {'profile': scc.CONDITIONS_PROFILE_1_3, 'exclude_kinds': ['mention'], 'steps': {}}
        got = {}
        for name, snap in (('p', self.p), ('k', self.k)):
            with es.open_store(snap) as store:
                got[name] = {label: sorted((x['patient_id'], x['status'], x.get('certainty')) for x in sc.match(
                    store, query, windows, conditions=cond)['results']) for label, cond in (('coded', coded), ('plain', None))}
        self.assertEqual(got['p']['coded'], got['k']['coded'])
        self.assertTrue(got['p']['coded'])

    def test_an_unknown_rule_is_refused(self):
        with self.assertRaises(ValueError):
            store_served.build(self.cohort, Path(self.tmp.name) / 'x', 'linked_v2')

    def test_the_only_importer_of_the_linker_is_this_module(self):
        found = []
        for path in sorted((ROOT / 'demos').rglob('*.py')):
            if path.name.startswith('test_') or 'node_modules' in path.parts:
                continue
            for node in ast.walk(ast.parse(path.read_text(encoding='utf-8'))):
                mods = ([a.name for a in node.names] if isinstance(node, ast.Import)
                        else [node.module or ''] + [a.name for a in node.names] if isinstance(node, ast.ImportFrom) else [])
                if any(m.split('.')[-1] == 'mention_link' for m in mods):
                    found.append(path.relative_to(ROOT).as_posix())
                    break
        self.assertEqual(found, ['demos/mockups/store_served.py'])

    def test_it_reads_no_generator_truth(self):
        text = (HERE / 'store_served.py').read_text(encoding='utf-8')
        tree = ast.parse(text)
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        strings = {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
        self.assertFalse({'truth', 'oracle_patients', 'data_quality'} & (names | strings))

    def test_ruled_seeds_are_unused(self):
        """E3d's ruled usefulness seeds 7101-7160 occur in no committed report or tool as a seed (they are for the ruled run)."""
        import re
        hits = []
        for folder in ('verification', 'tools', 'patterns', 'demos/mockups'):
            for path in (ROOT / folder).rglob('*'):
                if not path.is_file() or path.suffix not in ('.json', '.py', '.cjs', '.js') or 'node_modules' in path.parts:
                    continue
                if path.name in ('test_store_served.py',) or path.name.startswith('e3d_') or path.name == 'test_e3d_measure.py':
                    continue
                if path.name == 'synthetic-paediatric-rare.json':
                    continue
                text = path.read_text(encoding='utf-8', errors='ignore')
                if re.search(r'(?<![0-9a-f.\-])71(?:[0-5][0-9]|60)(?![0-9a-f])', text) and 'seed' in text and re.search(
                        r'seed[^\n]{0,40}\b71(?:[0-5][0-9]|60)\b', text):
                    hits.append(path.relative_to(ROOT).as_posix())
        self.assertEqual(hits, [])


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class ServedStatusTests(unittest.TestCase):
    def serve(self, root=None):
        return store_trajectory.TrajectoryStore(COHORT, root).start()

    def test_the_constant_is_the_rule_the_store_ships(self):
        self.assertEqual(store_trajectory.STORE_LINK, 'linked_v1')

    def test_status_names_the_rule_from_the_manifest_and_the_snapshot_moves(self):
        service = self.serve()
        try:
            status = service.status()
        finally:
            service.close()
        self.assertEqual((status['available'], status['mention_link']), (True, 'linked_v1'))
        with tempfile.TemporaryDirectory() as tmp:
            off = store_served.build(json.loads(COHORT.read_text()), Path(tmp) / 's', None)
        self.assertNotEqual(status['snapshot_id'], Path(off).name)

    def test_a_mismatch_between_the_constant_and_the_manifest_fails_closed_at_build(self):
        real = store_served.build
        with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, counts=None: real(cohort, root, None)):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_LINK_MISMATCH'))

    def test_a_mismatch_fails_closed_in_the_status_too(self):
        service = self.serve()
        try:
            self.assertTrue(service.status()['available'])
            with mock.patch.object(store_trajectory, 'STORE_LINK', None):
                status = service.status()
            self.assertEqual((status['available'], status['error']), (False, 'STORE_LINK_MISMATCH'))
        finally:
            service.close()

    def test_the_off_switch_serves_the_unlinked_store_with_no_rule_named(self):
        with mock.patch.object(store_trajectory, 'STORE_LINK', None):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['mention_link']), (True, None))
        with tempfile.TemporaryDirectory() as tmp:
            p = store_parity.build(json.loads(COHORT.read_text()), Path(tmp) / 's')
            self.assertEqual(status['snapshot_id'], Path(p).name)

    def test_a_hosted_child_builds_the_same_snapshot_as_the_parent(self):
        """The match worker's child constructs the same class (`match_worker.child_main`), so it serves the same rule and snapshot."""
        import match_worker
        text = (HERE / 'match_worker.py').read_text(encoding='utf-8')
        self.assertIn('store_trajectory.TrajectoryStore(', text)
        self.assertNotIn('store_parity.build', text)
        a, b = self.serve(), self.serve()
        try:
            self.assertEqual(a.status()['snapshot_id'], b.status()['snapshot_id'])
        finally:
            a.close()
            b.close()
        self.assertTrue(hasattr(match_worker, 'child_main'))


if __name__ == '__main__':
    unittest.main()
