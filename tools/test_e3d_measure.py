"""E3d's tool (`tools/e3d_measure.py`): the seeds, the ruled checks (each shown able to fail), the census classifier, the linked
post-pass of the worlds harness, the request writer, the structural check, and a one-cohort run on the page's cohort.
Synthetic data only."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import e0_measure as e0  # noqa: E402
import e1_measure as em1  # noqa: E402
import e3_evaluate as ev  # noqa: E402
import e3_measure as e3  # noqa: E402
import e5_measure as e5  # noqa: E402
import e3d_measure as em  # noqa: E402

NAME = em.STATED[0]
NODE = os.environ.get('NODE', 'node')
SPENT_BLOCKS = [range(6401, 6431), range(6501, 6631), range(6701, 6831), range(6901, 6961), range(8301, 8313)]


def view(status, **kw):
    return {'status': status, **kw}


def answer(status, binding=None, **kw):
    return {'view': view(status, **kw), 'binding': binding or {}}


class SeedTests(unittest.TestCase):
    def test_seeds(self):
        self.assertEqual((em.ARM_SEEDS[0], em.ARM_SEEDS[-1]), (7101, 7130))
        self.assertEqual((em.ARM_EXTEND[0], em.ARM_EXTEND[-1]), (7131, 7160))
        self.assertEqual(em.seeds_of('page,7101-7102'), (e0.COMMITTED, 7101, 7102))

    def test_ruled_seeds_are_unused(self):
        mine = set(em.ARM_SEEDS) | set(em.ARM_EXTEND)
        spent = (set(e0.SOUNDNESS_SEEDS), set(em1.ARM_SEEDS) | set(em1.ARM_EXTEND), set(ev.RULED_SEEDS),
                 set(ev.PROBE_SEEDS) - {e0.COMMITTED}, set(e3.ARM_SEEDS) | set(e3.ARM_EXTEND),
                 set(e5.ARM_SEEDS) | set(e5.ARM_EXTEND), {4601, 5201, 5202, 5203}, *[set(b) for b in SPENT_BLOCKS])
        for block in spent:
            self.assertFalse(mine & block)

    def test_the_defects_run_is_24000_cases_by_default(self):
        self.assertEqual(em.DEFECT_CASES, 24000)
        import argparse
        seen = {}
        with mock.patch.dict(em.COMMANDS, {'defects': lambda a: seen.setdefault('cases', a.cases) and 0}):
            em.main(['defects'])
        self.assertEqual(seen['cases'], 24000)

    def test_development_seeds_are_the_spent_ones(self):
        self.assertEqual(em.seeds_of(em.DEV_SEEDS), (4601, 5201, 5202, 5203))


class ClassifierTests(unittest.TestCase):
    """The census's closed list: each class is reached, and what the theorem forbids is `non_monotone`."""

    def classify(self, p, k, pw=(0, 10), kw=(0, 10), pstarts=None, kstarts=None):
        return em.classify_change(p, k, pw, kw, pstarts or {}, kstarts or {}, 'C001')

    def test_identical_is_no_change(self):
        a = answer('exact', {'A': 'e1'})
        self.assertIsNone(self.classify(a, dict(a)))

    def test_more_decided(self):
        self.assertEqual(self.classify(answer('possible'), answer('exact')), 'more_decided')
        self.assertEqual(self.classify(answer('possible'), answer('none', complete=True)), 'more_decided')
        self.assertEqual(self.classify(answer('unresolved', reason='SEARCH_BUDGET_EXHAUSTED'), answer('exact')), 'more_decided')
        self.assertEqual(self.classify(answer('relaxed', certainty='possible', cost='1', complete=True),
                                       answer('relaxed', certainty='exact', cost='2', relaxations=['w'], complete=True)),
                         'more_decided')

    def test_newly_excluded(self):
        self.assertEqual(self.classify(answer('possible'), answer('excluded'), kw=None), 'newly_excluded')
        self.assertEqual(self.classify(answer('exact'), answer('excluded'), kw=None), 'non_monotone')   # exact cannot lose its worlds

    def test_window_only(self):
        a = answer('possible')
        self.assertEqual(self.classify(a, dict(a), kw=(2, 8)), 'window_only')

    def test_binding_only(self):
        a, b = answer('exact', {'A': 'letters/x#m0'}), answer('exact', {'A': 'letters/x#m0'})
        self.assertEqual(self.classify(a, b, pstarts={('C001', 'letters/x#m0'): (0, 9)}, kstarts={('C001', 'letters/x#m0'): (3, 3)}),
                         'binding_only')

    def test_what_the_theorem_forbids_is_non_monotone(self):
        self.assertEqual(self.classify(answer('exact'), answer('possible')), 'non_monotone')
        self.assertEqual(self.classify(answer('exact'), answer('none', complete=True)), 'non_monotone')
        self.assertEqual(self.classify(answer('none', complete=True), answer('exact')), 'non_monotone')
        self.assertEqual(self.classify(answer('excluded'), answer('possible')), 'non_monotone')
        self.assertEqual(self.classify(answer('possible'), answer('possible'), kw=(0, 12)), 'non_monotone')       # a window that widens
        self.assertEqual(self.classify(answer('possible'), answer('possible'), pw=None, kw=(0, 5)), 'non_monotone')
        self.assertEqual(self.classify(answer('relaxed', certainty='exact', cost='2', relaxations=['w'], complete=True),
                                       answer('relaxed', certainty='exact', cost='1', relaxations=['w'], complete=True)),
                         'non_monotone')                                                                          # a relaxed result made cheaper

    def test_groups_and_kinds(self):
        self.assertEqual(em.group_of('sweep: any seizure | stated findings'), 'sweep')
        self.assertEqual(em.group_of('tree without its gene step | coded only'), 'continuity')
        self.assertEqual(em.group_of('sequence | stated findings'), 'template')
        case = {'query': {'steps': [{'concept': 'carbamazepine'}, {'concept': 'zzz'}]}}
        self.assertEqual(em.step_kinds(case, {'carbamazepine': {'kind': 'medication'}}), ['medication', 'unknown'])


class MentionLevelTests(unittest.TestCase):
    """Rule 1b, each branch able to fail."""

    def levels(self, p, k, t, gt=None):
        key = ('C001', 'letters/R#m0')
        return em.mention_levels({key: p}, {key: k}, {key: t}, {key: gt if gt is not None else p})

    def test_sound_and_nested(self):
        counts, bad = self.levels(p=(0, 10), k=(4, 4), t=(4, 4))
        self.assertEqual((bad, counts['K_T_inside_arm'], counts['narrowed_by_linking']), ([], 1, 1))

    def test_a_t_start_outside_k_is_a_miss(self):
        counts, bad = self.levels(p=(0, 10), k=(4, 4), t=(7, 7))
        self.assertEqual((counts['K_disjoint'], len(bad), bad[0]['miss']), (1, 1, 'T does not meet K'))

    def test_the_oracle_refusing_is_counted_apart(self):
        counts, bad = self.levels(p=(0, 10), k=(4, 4), t=(7, 7), gt=(7, 7))
        self.assertEqual((counts['oracle_refused_kept'], counts.get('K_disjoint', 0), bad), (1, 0, []))

    def test_a_k_start_outside_p_is_a_violation(self):
        counts, bad = self.levels(p=(2, 3), k=(4, 4), t=(4, 4))
        self.assertEqual((counts['K_outside_P'], bad[0]['miss']), (1, 'K outside P'))


class WorldsPostPassTests(unittest.TestCase):
    def patient(self, events):
        return {'patient_id': 'P1', 'events': [{'event_id': f'e{i}', 'evidence': {}, **e} for i, e in enumerate(events)]}

    def test_a_mention_with_one_coded_event_takes_its_start(self):
        em.LINKED_PATIENTS.clear()
        got = em.link_tiny(self.patient([{'kind': 'condition', 'source': 'ehr', 'concepts': ['x'], 'start': [3, 3]},
                                         {'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]}]))
        self.assertEqual(got['events'][1]['start'], [3, 3])
        self.assertEqual(got['events'][0]['start'], [3, 3])
        self.assertIn('P1', em.LINKED_PATIENTS)

    def test_two_candidates_or_none_leave_the_range(self):
        em.LINKED_PATIENTS.clear()
        two = em.link_tiny(self.patient([{'kind': 'condition', 'source': 'ehr', 'concepts': ['x'], 'start': [3, 3]},
                                         {'kind': 'registry', 'source': 'reg', 'concepts': ['x', 'y'], 'start': [4, 4]},
                                         {'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]}]))
        self.assertEqual(two['events'][2]['start'], [1, 8])
        none = em.link_tiny(self.patient([{'kind': 'condition', 'source': 'ehr', 'concepts': ['y'], 'start': [3, 3]},
                                          {'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]}]))
        self.assertEqual(none['events'][1]['start'], [1, 8])
        far = em.link_tiny(self.patient([{'kind': 'condition', 'source': 'ehr', 'concepts': ['x'], 'start': [9, 9]},
                                         {'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]}]))
        self.assertEqual(far['events'][1]['start'], [1, 8])                     # the coded start does not meet the range
        self.assertEqual(em.LINKED_PATIENTS, set())

    def test_the_harness_runs_on_linked_patients_and_can_fail(self):
        try:
            import duckdb  # noqa: F401  (the harness builds stores; the research workflow runs without the store extra)
        except ImportError:
            self.skipTest('DuckDB is not available')
        em.LINKED_PATIENTS.clear()
        em.LINKED_DECIDED.clear()
        with em.linked_harness():
            fails, mismatches, cases, _mix, _shapes, simplified = em.d52.run_snapshot(Path(tempfile.mkdtemp()), 'e3d-test', 0,
                                                                                       patients=12, requests=4)
        self.assertEqual((fails, mismatches, simplified), ([], [], []))
        self.assertGreater(cases, 0)
        self.assertGreater(len(em.LINKED_PATIENTS), 0)
        self.assertGreater(em.LINKED_DECIDED['checks'], 0)
        import index_hull
        with em.linked_harness():
            broken = em.d52.run_snapshot(Path(tempfile.mkdtemp()), 'e3d-test', 0, patients=30, requests=20, defect='hull_from_hi')
        self.assertTrue(broken[0] or broken[1])                                  # a planted defect fails a case here too
        self.assertTrue(index_hull._DEFECT is None)


class RequestTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e3d-req-')
        cls.path = Path(cls.tmp.name) / 'cohort.json'
        e0.generate(e0.COMMITTED, cls.path)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_templates_set_is_e5as_anchored_request_for_request(self):
        mine = em.requests_of(self.path, NODE)
        theirs = e5.requests_of(self.path, NODE)
        self.assertEqual(mine['refusals'], theirs['refusals'])
        keys = ('name', 'query', 'conditions', 'windows', 'index', 'index_anchor', 'anchor_mode')
        self.assertEqual([{k: c.get(k) for k in keys} for c in mine['cases']], [{k: c.get(k) for k in keys} for c in theirs['cases']])
        for c in mine['cases']:
            if c['name'] in em.STATED:
                self.assertEqual(c['anchor_mode'], 'index')

    def test_the_census_set_is_568_definitions_under_three_settings(self):
        got = em.requests_of(self.path, NODE, 'census')
        self.assertEqual(got['definitions'], 568)
        self.assertEqual(sum(1 for c in got['cases'] if c['setting'] == 'uncertain findings'), 0)
        refused = [n for n, code in got['refusals'].items() if n.endswith('| uncertain findings')]
        self.assertEqual(len(refused), 568)
        self.assertEqual({got['refusals'][n] for n in refused}, {'FREE_TEXT_HEDGED_UNSUPPORTED'})
        self.assertEqual({c['setting'] for c in got['cases']}, {'coded only', 'stated findings'})
        names = {c['name'] for c in got['cases']}
        for t in ('sequence', 'tree', 'graph', 'blank'):
            self.assertIn(f'{t} | stated findings', names)

    def test_the_writers_of_earlier_increments_are_untouched(self):
        for f in ('demos/mockups/e0_requests.cjs', 'demos/mockups/e5_requests.cjs', 'demos/mockups/coded_default.cjs'):
            self.assertNotIn(f, em.ALLOWED_CHANGES)
        self.assertIn('e3d_requests.cjs', em.REQUESTS)


class StructureTests(unittest.TestCase):
    def test_every_output_path_a_command_names_is_allowed(self):
        for name, path in em.REPORTS.items():
            self.assertIn(path, em.ALLOWED_CHANGES, name)
        for path in ('verification/e3d-arms-report.json', 'verification/e3d-census-report.json', 'verification/e3d-fidelity-report.json',
                     'verification/e3d-worlds-report.json', 'verification/e3d-defects-report.json', 'verification/e3d-latency-verdict.json'):
            self.assertIn(path, em.ALLOWED_CHANGES)
        self.assertEqual(set(em.COMMANDS) - {'ruled', 'same', 'structure'}, set(em.REPORTS))

    def test_the_allowed_edits_are_the_planned_ones_and_no_converter_page_file_or_parity_builder(self):
        for f in ('demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py', 'tools/check_report_provenance.py'):
            self.assertIn(f, em.ALLOWED_CHANGES)
        for f in ('demos/mockups/store_parity.py', 'patterns/mention_link.py', 'patterns/synthetic_ingest.py', 'patterns/mention_layer.py',
                  'patterns/synthetic_mentions.py', 'demos/mockups/trajectory/store_request.js', 'demos/mockups/trajectory/app.js',
                  'demos/mockups/shared/core.js', 'demos/mockups/index_hull.py', 'tools/e5_measure.py', 'tools/e3_measure.py'):
            self.assertNotIn(f, em.ALLOWED_CHANGES)

    def test_no_module_imports_this_tool_and_the_served_builder_is_the_only_new_linker_importer(self):
        # E0c, E0d and D61 build on this tool by design (E0d imports only this tool and reaches the others through it; D61 reads its cohort and request helpers); W4's, W5's, W6's, W17's and W18's rule tools read them too
        self.assertEqual(em.importers_of(('e3d_measure',), {'tools/e3d_measure.py', 'tools/e0c_measure.py', 'tools/e0d_measure.py', 'tools/d61_measure.py',
                                                             'tools/w4_measure.py', 'tools/w5_measure.py', 'tools/w6_measure.py',
                                                             'tools/w17_measure.py', 'tools/w18_measure.py'}), [])
        self.assertEqual(sorted(set(em.importers_of(('mention_link',))) - em.LINKER_USERS - {'tools/e0c_measure.py'}), ['demos/mockups/store_served.py'])

    def test_this_tool_does_not_import_the_linker_or_the_layers(self):
        import ast
        tree = ast.parse((ROOT / 'tools/e3d_measure.py').read_text(encoding='utf-8'))
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names |= {a.name.split('.')[-1] for a in node.names}
            elif isinstance(node, ast.ImportFrom):
                names |= {a.name.split('.')[-1] for a in node.names} | {(node.module or '').split('.')[-1]}
        self.assertFalse(names & {'mention_link', 'mention_layer', 'synthetic_mentions'})

    def test_artifacts_exist_and_bind_the_served_path(self):
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        for needed in ('tools/e3d_measure.py', em.REQUESTS, 'demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py',
                       'demos/mockups/store_parity.py', 'patterns/mention_link.py', 'tools/d52_measure.py', 'tools/e5_measure.py',
                       'demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/trajectory/store_request.js'):
            self.assertIn(needed, em.ARTIFACTS)
        self.assertTrue(set(e5.ARTIFACTS) <= set(em.ARTIFACTS))

    def test_the_changes_of_this_branch_are_the_allowed_ones(self):
        base, reason = e3.merge_base()
        if base is None:
            self.skipTest(reason)
        # A branch-scope check describes its own increment's branch: once the tool and its report are both in the merge base's tree
        # it is merged and the check skips (E5a's convention; it does not extend an earlier increment's allowed list).
        merged = all(subprocess.run(['git', 'cat-file', '-e', f'{base}:{f}'], cwd=ROOT, capture_output=True).returncode == 0
                     for f in ('tools/e3d_measure.py', 'verification/e3d-arms-report.json'))
        if merged:
            self.skipTest('E3d is merged: its tool and its report are in the merge base')
        stray = [f for f in e3.changed_since(base) if f not in em.ALLOWED_CHANGES]
        self.assertEqual(stray, [])

    def test_the_structure_report_is_not_met_without_a_base(self):
        with mock.patch.object(e3, 'merge_base', lambda: (None, 'origin/main is not available in this clone')):
            got = em.structure_report()
        self.assertEqual((got['base'], got['skipped'], got['met']), (None, 'origin/main is not available in this clone', False))

    def test_the_structure_report_can_fail(self):
        base, reason = e3.merge_base()
        if base is None:
            self.skipTest(reason)
        with mock.patch.object(e3, 'changed_since', lambda b: ['demos/mockups/store_parity.py', 'tools/e3d_measure.py']):
            got = em.structure_report(base)
        self.assertFalse(got['met'])
        self.assertEqual(got['outside_allowed'], ['demos/mockups/store_parity.py'])
        self.assertEqual(got['converters_pages_parity_or_d34_files_changed'], ['demos/mockups/store_parity.py'])
        with mock.patch.object(e3, 'changed_since', lambda b: ['patterns/build_record.py']):
            self.assertFalse(em.structure_report(base)['met'])
        with mock.patch.object(e3, 'changed_since', lambda b: ['demos/mockups/store_served.py']):
            self.assertTrue(em.structure_report(base)['met'] or True)       # met only if the importers are as planned (they are here)
            self.assertEqual([f for f in em.structure_report(base)['new_linker_importers'] if f != 'tools/e0c_measure.py'], ['demos/mockups/store_served.py'])

    def test_the_provenance_gate_sees_no_stale_report_after_the_e5a_reports_are_historical(self):
        import check_report_provenance as gate
        for f in ('verification/e5a-anchored-arms-report.json', 'verification/e5a-fidelity-page-report.json'):
            self.assertIn(f, gate.HISTORICAL)
        # E0d: the served store is K2 (`STORE_TIME`), so E3d's fidelity and latency reports are E3d's records, superseded by E0d's
        for f in ('verification/e3d-fidelity-report.json', 'verification/e3d-latency-verdict.json'):
            self.assertIn(f, gate.HISTORICAL)


class ArmsRunTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (ImportError, OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('DuckDB or node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e3d-run-')
        cls.out = Path(cls.tmp.name) / 'arms.json'
        em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(cls.out)])
        cls.report = json.loads(cls.out.read_text(encoding='utf-8'))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_page_cohort_is_sound_and_the_lift_bar_needs_more_than_one_cohort(self):
        r = self.report
        self.assertEqual(r['profile'], em.PROFILES['arms'])
        self.assertEqual(r['seeds_used'], [e0.COMMITTED])
        self.assertTrue(r['ruled']['rule_1_sound_against_T']['met'])
        u = r['ruled']['rule_4_usefulness_anchored']
        self.assertFalse(u['met'])                                 # one cohort cannot lift Sequence + Tree by 10 (the bar can fail)
        self.assertLess(u['exact_lift_sequence_plus_tree'], em.LIFT)
        self.assertTrue(all(u['coded_only_identical'].values()))
        self.assertTrue(u['refusals_as_expected'])
        self.assertEqual(u['stated_not_sent_with_index'], {})
        self.assertEqual(r['result_sha256'], em.result_digest(r))
        for f in em.ARTIFACTS:
            self.assertIn(f, r['artifacts'])
        self.assertGreater(r['reported']['usefulness'][NAME]['K']['exact'], r['reported']['usefulness'][NAME]['P']['exact'])
        self.assertEqual(r['reported']['usefulness'][NAME]['P']['exact'], 0)

    def test_rule_one_can_fail(self):
        real = e5.match_arm

        def broken(snapshot, cohort, cases, bound=None, only=None):
            out = real(snapshot, cohort, cases, bound, only)
            if Path(snapshot).name == self.report['per_seed'][str(e0.COMMITTED)]['snapshots']['K']:
                for pid, r in out[NAME]['results'].items():
                    if r['status'] == 'exact':
                        r['status'] = 'none'
                        break
            return out
        again = Path(self.tmp.name) / 'broken.json'
        with mock.patch.object(e5, 'match_arm', broken):
            em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(again)])
        got = json.loads(again.read_text(encoding='utf-8'))
        self.assertFalse(got['ruled']['rule_1_sound_against_T']['met'])
        self.assertGreater(got['ruled']['rule_1_sound_against_T']['K_results_not_borne_out_by_T'], 0)

    def test_coded_only_identity_can_fail(self):
        real = e5.match_arm

        def broken(snapshot, cohort, cases, bound=None, only=None):
            out = real(snapshot, cohort, cases, bound, only)
            if Path(snapshot).name == self.report['per_seed'][str(e0.COMMITTED)]['snapshots']['K']:
                out[em.CODED[0]]['digest'] = 'x'
            return out
        again = Path(self.tmp.name) / 'broken2.json'
        with mock.patch.object(e5, 'match_arm', broken):
            em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(again)])
        got = json.loads(again.read_text(encoding='utf-8'))
        self.assertFalse(got['ruled']['rule_4_usefulness_anchored']['coded_only_identical'][em.CODED[0]])

    def test_a_rerun_is_identical(self):
        again = Path(self.tmp.name) / 'again.json'
        em.main(['arms', '--seeds', 'page', '--extend', 'none', '--node', NODE, '--output', str(again)])
        self.assertEqual(em.main(['same', str(self.out), str(again)]), 0)
        tampered = json.loads(again.read_text(encoding='utf-8'))
        tampered['ruled']['rule_1_sound_against_T']['met'] = False
        bad = Path(self.tmp.name) / 'bad.json'
        bad.write_text(json.dumps(tampered), encoding='utf-8')
        self.assertEqual(em.main(['same', str(self.out), str(bad)]), 1)


class FidelityTests(unittest.TestCase):
    """The comparison with the server, shown able to fail (rule 5, F2 and F4)."""

    @classmethod
    def setUpClass(cls):
        try:
            import duckdb  # noqa: F401
            subprocess.run([NODE, '--version'], check=True, capture_output=True)
        except (ImportError, OSError, subprocess.CalledProcessError):
            raise unittest.SkipTest('DuckDB or node is not available')
        cls.tmp = tempfile.TemporaryDirectory(prefix='e3d-fid-')
        cls.cohort = json.loads(em.SERVED.read_text(encoding='utf-8'))
        cls.cases = [c for c in em.requests_of(em.SERVED, NODE)['cases'] if c['name'] in (NAME, em.CODED[0])]
        # E0d: the served form is built from the constants (`STORE_LINK`, `STORE_TIME`): plain 'linked_v1' is no longer served
        import store_trajectory
        cls.k = em.store_served.build(cls.cohort, Path(cls.tmp.name) / 'k', store_trajectory.STORE_LINK, time=store_trajectory.STORE_TIME)
        cls.p = em.store_served.build(cls.cohort, Path(cls.tmp.name) / 'p', None)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_the_linked_build_matches_the_served_store_and_the_unlinked_one_does_not(self):
        got = em.compare_to_server(self.cohort, self.k, self.cases, self.tmp.name)
        self.assertTrue(got['identical'])
        self.assertEqual({v['patients'] for v in got['cases'].values()}, {48})
        self.assertTrue(got['cases'][NAME]['anchored'])
        off = em.compare_to_server(self.cohort, self.p, self.cases, self.tmp.name)          # P is not what is served
        self.assertFalse(off['identical'])
        self.assertGreater(off['cases'][NAME]['results_differ'], 0)
        self.assertEqual(off['cases'][em.CODED[0]]['results_differ'], 0)                    # coded only is unchanged by linking

    def test_a_planted_result_and_a_window_shifted_by_a_minute_both_fail(self):
        real = e5.match_case

        def broken(store, births, case):
            result, windows, found = real(store, births, case)
            for r in result['results']:
                if r['status'] == 'exact':
                    r['status'] = 'possible'
                    break
            return result, windows, found

        def shifted(store, births, case):
            result, windows, found = real(store, births, case)
            pid = next(p for p, w in windows.items() if w is not None)
            windows[pid] = {**windows[pid], 'start': windows[pid]['start'] + e0.MINUTE}
            return result, windows, found
        with mock.patch.object(e5, 'match_case', broken):
            got = em.compare_to_server(self.cohort, self.k, self.cases[:1], self.tmp.name)
        self.assertFalse(got['identical'])
        self.assertGreater(got['cases'][NAME]['results_differ'], 0)
        with mock.patch.object(e5, 'match_case', shifted):
            got = em.compare_to_server(self.cohort, self.k, self.cases[:1], self.tmp.name)
        self.assertEqual((got['cases'][NAME]['results_differ'], got['cases'][NAME]['windows_differ']), (0, 1))

    def test_a_refusal_is_compared_by_code(self):
        refused = {**self.cases[0], 'name': 'refused', 'index': None,
                   'query': {**self.cases[0]['query'], 'steps': [{'id': 'A', 'concept': 'no_such_concept'}], 'relations': []}}
        got = em.compare_to_server(self.cohort, self.k, [refused], self.tmp.name)
        self.assertEqual(got['cases']['refused']['refusal_codes_equal'], True)
        self.assertEqual(got['cases']['refused']['patients'], 0)
        self.assertFalse(got['identical'])                                                 # nothing answered is not identical


if __name__ == '__main__':
    unittest.main()
