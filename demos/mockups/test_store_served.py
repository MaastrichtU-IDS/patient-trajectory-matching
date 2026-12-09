"""E3d and E0d: the served store's letter-mention rules (`store_served.py`, `store_trajectory.STORE_LINK` and `STORE_TIME`).

E0d's tests read the normaliser's provenance through `store_served` itself (wrapping its `provenance`), so this file imports
neither `synthetic_mentions2` nor `mention_time2` (the option's importer check, `patterns/test_mention_time2.py`, admits
`store_served.py` only).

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
        cls.k2 = store_served.build(cls.cohort, t / 'k2', 'linked_v1', time='normalised_v2')   # E0d: what is served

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

    # E0d: `normalised_v2` before `linked_v1`.

    def test_time_none_is_e3ds_linked_build_byte_for_byte(self):
        explicit = store_served.build(self.cohort, Path(self.tmp.name) / 'k-none', 'linked_v1', None, None)
        labelled = gk_build(self.cohort, Path(self.tmp.name) / 'gkl-none', label=True)
        self.assertEqual(Path(explicit).name, Path(self.k).name)
        self.assertEqual(Path(explicit).name, Path(labelled).name)
        with es.open_store(explicit) as a, es.open_store(self.k) as b:
            self.assertEqual(a.manifest, b.manifest)
            self.assertIsNone(store_served.time_of(a))
            self.assertNotIn(store_served.LABEL_TIME, a.manifest['labels'])

    def test_k2_is_the_gold_layer_chain(self):
        """E0c's GTK2 arm (gold layer, v2, linked) and the served K2 (own annotations, v2, linked) hold the same events."""
        sys.path.insert(0, str(ROOT / 'tools'))
        import e1_gold_layer as gl
        from patterns import mention_layer as ml
        gtk2 = store_served.build(ml.with_layer(self.cohort, gl.gold_layer(self.cohort)), Path(self.tmp.name) / 'gtk2',
                                  'linked_v1', time='normalised_v2')
        self.assertEqual(rows(self.k2, EVENTS), rows(gtk2, EVENTS))
        self.assertEqual(rows(self.k2, MENTIONS), rows(gtk2, MENTIONS))

    def test_k2_names_both_rules_and_its_snapshot_differs(self):
        with es.open_store(self.k2) as store:
            self.assertEqual((store_served.rule_of(store), store_served.time_of(store)), ('linked_v1', 'normalised_v2'))
            self.assertEqual(store.manifest['labels'][store_served.LABEL_TIME], 'normalised_v2')
        self.assertNotEqual(Path(self.k2).name, Path(self.k).name)

    def test_the_provenance_reads_the_same_normaliser_instance_after_every_patient(self):
        """The normaliser's counts live on its `NormalisedBase` instance, so the provenance must be computed from the instance the
        patients went through, after the last one: its counts are then one per mention event (a narrowing counts its rule and
        its bound, a fallback its reason)."""
        seen = {}
        real_provenance, real_iter = store_served.provenance, lk.iter_patients

        def provenance(*args):
            out = real_provenance(*args)
            seen['provenance_base'], seen['provenance'] = args[6], out
            seen['counts_then'] = dict(args[6].counts)
            return out

        def iter_patients(*args):
            seen['iter_base'] = args[4]
            yield from real_iter(*args)
        with mock.patch.object(store_served, 'provenance', provenance), mock.patch.object(store_served.lk, 'iter_patients', iter_patients):
            snap = store_served.build(self.cohort, Path(self.tmp.name) / 'k2-prov', 'linked_v1', time='normalised_v2')
        self.assertEqual(Path(snap).name, Path(self.k2).name)                        # the wrappers change nothing
        base, out = seen['provenance_base'], seen['provenance']
        self.assertIs(base, seen['iter_base'])
        self.assertEqual(type(base).__name__, 'NormalisedBase')
        counts = out['mention_normaliser']['counts']
        self.assertTrue(counts)
        self.assertEqual(counts, dict(sorted(base.counts.items())))
        self.assertEqual(counts, dict(sorted(seen['counts_then'].items())))
        mentions = len(rows(self.k2, MENTIONS))
        self.assertEqual(sum(v for k, v in counts.items() if k.startswith(('bound_', 'fallback_'))), mentions)
        self.assertTrue(out['mention_time'].startswith('normalised_v2:'))
        self.assertEqual(set(out['mention_normaliser']), {'modules', 'lexicons', 'counts'})
        self.assertEqual(out['labels'][store_served.LABEL], 'linked_v1')
        self.assertEqual(out['labels'][store_served.LABEL_TIME], 'normalised_v2')
        self.assertEqual(out['mention_link']['rule'], lk.RULE_TEXT)

    def test_k2_only_narrows_mention_starts_inside_k(self):
        before, after = rows(self.k, EVENTS), rows(self.k2, EVENTS)
        self.assertEqual([r[:3] for r in before], [r[:3] for r in after])           # the same events, ids and kinds
        self.assertEqual([r[5:] for r in before], [r[5:] for r in after])           # no end moves
        narrowed = 0
        for (pid, eid, kind, lo0, hi0, *_), (_, _, _, lo1, hi1, *_) in zip(before, after):
            if kind != 'mention':
                self.assertEqual((lo0, hi0), (lo1, hi1))
            else:
                self.assertTrue(lo0 <= lo1 <= hi1 <= hi0, (pid, eid))
                narrowed += (lo0, hi0) != (lo1, hi1)
        self.assertGreater(narrowed, 0)

    def test_coded_only_requests_answer_identically_on_k_and_k2(self):
        from patterns import store_conditions_coded as scc
        from patterns import trajectory_graph as tg
        concept = next(c for c, v in self.cohort['concepts'].items() if v.get('kind') == 'medication')
        query = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': concept}], 'relations': []}
        births = store_parity.birth_micros(self.cohort)
        windows = {pid: {'start': b, 'end': b + 20000 * store_parity.MINUTE} for pid, b in births.items()}
        coded = {'profile': scc.CONDITIONS_PROFILE_1_3, 'exclude_kinds': ['mention'], 'steps': {}}
        got = {}
        for name, snap in (('k', self.k), ('k2', self.k2)):
            with es.open_store(snap) as store:
                got[name] = sorted((x['patient_id'], x['status'], x.get('certainty'), json.dumps(x.get('binding'), sort_keys=True))
                                   for x in sc.match(store, query, windows, conditions=coded)['results'])
        self.assertEqual(got['k'], got['k2'])
        self.assertTrue(got['k'])

    def test_a_time_without_a_link_and_an_unknown_time_are_refused(self):
        with self.assertRaisesRegex(ValueError, 'MENTION_TIME_NEEDS_LINK'):
            store_served.build(self.cohort, Path(self.tmp.name) / 'y', None, time='normalised_v2')
        with self.assertRaisesRegex(ValueError, 'UNKNOWN_MENTION_TIME'):
            store_served.build(self.cohort, Path(self.tmp.name) / 'z', 'linked_v1', time='normalised_v1')
        self.assertEqual(store_served.TIMES, (None, 'normalised_v2'))

    def test_the_cli_takes_the_time(self):
        import contextlib
        import io
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            store_served.main(['build', str(COHORT), str(Path(self.tmp.name) / 'cli'), '--link', 'linked_v1', '--time', 'normalised_v2'])
        self.assertEqual(Path(out.getvalue().strip()).name, Path(self.k2).name)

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
        self.assertEqual(store_trajectory.STORE_TIME, 'normalised_v2')

    def test_status_names_the_rule_from_the_manifest_and_the_snapshot_moves(self):
        service = self.serve()
        try:
            status = service.status()
        finally:
            service.close()
        self.assertEqual((status['available'], status['mention_link'], status['mention_time']), (True, 'linked_v1', 'normalised_v2'))
        with tempfile.TemporaryDirectory() as tmp:
            cohort = json.loads(COHORT.read_text())
            off = store_served.build(cohort, Path(tmp) / 's', None)
            k = store_served.build(cohort, Path(tmp) / 'k', 'linked_v1')
            k2 = store_served.build(cohort, Path(tmp) / 'k2', 'linked_v1', time='normalised_v2')
        self.assertNotEqual(status['snapshot_id'], Path(off).name)
        self.assertNotEqual(status['snapshot_id'], Path(k).name)
        self.assertEqual(status['snapshot_id'], Path(k2).name)

    def test_a_mismatch_between_the_constant_and_the_manifest_fails_closed_at_build(self):
        real = store_served.build
        with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, counts=None, time=None: real(cohort, root, None)):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_LINK_MISMATCH'))

    def test_a_time_mismatch_fails_closed_at_build(self):
        """E0d: a snapshot built without the timing rule served (here E3d's K) is not served."""
        real = store_served.build
        with mock.patch.object(store_served, 'build', lambda cohort, root, link=None, counts=None, time=None: real(cohort, root, link)):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_TIME_MISMATCH'))

    def test_a_time_mismatch_fails_closed_in_the_status_too(self):
        service = self.serve()
        try:
            self.assertTrue(service.status()['available'])
            with mock.patch.object(store_trajectory, 'STORE_TIME', None):
                status = service.status()
            self.assertEqual((status['available'], status['error']), (False, 'STORE_TIME_MISMATCH'))
        finally:
            service.close()

    def test_a_time_without_a_link_is_not_served(self):
        """`STORE_LINK = None` alone (E3d's off switch) now names a time without a link, which the build refuses: both
        constants must be turned off together."""
        with mock.patch.object(store_trajectory, 'STORE_LINK', None):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['error']), (False, 'STORE_BUILD_FAILED'))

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
        with mock.patch.object(store_trajectory, 'STORE_LINK', None), mock.patch.object(store_trajectory, 'STORE_TIME', None):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['mention_link'], status['mention_time']), (True, None, None))
        with tempfile.TemporaryDirectory() as tmp:
            p = store_parity.build(json.loads(COHORT.read_text()), Path(tmp) / 's')
            self.assertEqual(status['snapshot_id'], Path(p).name)

    def test_the_time_off_switch_serves_e3ds_linked_store(self):
        with mock.patch.object(store_trajectory, 'STORE_TIME', None):
            service = self.serve()
            status = service.status()
            service.close()
        self.assertEqual((status['available'], status['mention_link'], status['mention_time']), (True, 'linked_v1', None))
        with tempfile.TemporaryDirectory() as tmp:
            k = store_served.build(json.loads(COHORT.read_text()), Path(tmp) / 's', 'linked_v1')
            self.assertEqual(status['snapshot_id'], Path(k).name)

    def test_a_hosted_child_builds_the_same_snapshot_as_the_parent(self):
        """The match worker's child runs the same class's start (`match_worker.child_main`, `open_parents_snapshot`) with its one
        build step replaced (D50c): it opens the parent's snapshot, pinned by id, and builds nothing, so it serves the parent's
        snapshot and both rules, read from that snapshot's manifest. Here two services started from the constants agree on
        the snapshot and the rules, which is what the parent hands its children. (The name predates D50c.)"""
        import match_worker
        text = (HERE / 'match_worker.py').read_text(encoding='utf-8')
        self.assertIn('store_trajectory.TrajectoryStore(', text)
        self.assertNotIn('store_parity.build', text)
        a, b = self.serve(), self.serve()
        try:
            sa, sb = a.status(), b.status()
            self.assertEqual(sa['snapshot_id'], sb['snapshot_id'])
            self.assertEqual((sa['mention_link'], sa['mention_time']), (sb['mention_link'], sb['mention_time']))
            self.assertEqual(sa['mention_time'], store_trajectory.STORE_TIME)
        finally:
            a.close()
            b.close()
        self.assertTrue(hasattr(match_worker, 'child_main'))


if __name__ == '__main__':
    unittest.main()
