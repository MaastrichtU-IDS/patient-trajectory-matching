"""W4's rule tool (`tools/w4_measure.py`): the ruled seeds and labels untouched and refused in development mode, every planted miss
registered and restored, W4's VOLATILE (D61's plus plan 3.3) and the B2 comparison shown able to fail, the rerun command tables
checked against each tool's own argparse, the C1 predictions, the F-shape count, the speed rule's load refusal and arithmetic, and
the evaluator's independence (it imports none of the code under test by statement). Synthetic data only; nothing here runs a ruled
seed or label, `regenerate` against `verification/`, or a timed run (their subprocesses are replaced)."""
import argparse
import contextlib
import io
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
for p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if p not in sys.path:
        sys.path.insert(0, p)

import w4_measure as wm  # noqa: E402

NODE = os.environ.get('NODE') or wm.NODE_DEFAULT
COHORT = ROOT / 'demos/mockups/data/synthetic-paediatric-rare.json'     # generated, not committed (execution-store.yml makes it)
needs_cohort = unittest.skipUnless(COHORT.is_file(), 'the generated cohort is needed (python demos/mockups/synthetic/generate.py)')


def have_node():
    try:
        subprocess.run([NODE, '--version'], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


class SeedTests(unittest.TestCase):
    def test_the_ruled_seeds_and_labels(self):
        self.assertEqual((wm.RULED_SEEDS[0], wm.RULED_SEEDS[-1], len(wm.RULED_SEEDS)), (7901, 7930, 30))
        self.assertEqual((wm.RULED_EXTENSION[0], wm.RULED_EXTENSION[-1]), (7931, 7960))
        self.assertEqual(wm.RULED_LABELS, ('w4-rule', 'w4-defects-rule'))
        self.assertEqual(wm.cohorts_of(wm.DEV_COHORTS), ['page', 4601, 5201, 5202, 5203])
        self.assertFalse(any(wm.is_ruled_seed(c) for c in wm.cohorts_of(wm.DEV_COHORTS)))

    def test_ruled_seeds_are_unused(self):
        """7901-7960 are disjoint from every spent or reserved block (the plan's list, the earlier tools' constants), and neither they
        (beside the word seed) nor the two ruled labels occur in `verification/`, `docs/`, `tools/`, `patterns/` or `demos/` outside
        this tool, its test, the two lines that record the range as released unused (the decision log and the roadmap) and W4's
        own reports (written by the ruled run only)."""
        import d61_measure as d61
        import e0c_measure as e0c
        import e0d_measure as e0d
        import e3d_measure as e3d
        mine = set(range(7901, 7961))
        spent = [{4601}, set(range(5001, 5401)), set(range(5501, 5621)), set(range(6303, 6331)), set(range(6401, 6431)),
                 set(range(6501, 6631)), set(range(6701, 6831)), set(range(6901, 6961)), set(range(7001, 7031)),
                 set(e3d.ARM_SEEDS) | set(e3d.ARM_EXTEND), set(range(7201, 7261)), *[set(r) for r in e0c.RULED_RANGES],
                 set(e0d.ARM_SEEDS) | set(e0d.ARM_EXTEND), set(d61.RULED_SEEDS), set(range(7601, 7661)), set(range(7801, 7861)),
                 set(range(8301, 8313))]
        for block in spent:
            self.assertFalse(mine & block)
        pattern = re.compile(r'(?<![0-9A-Za-z])(79[0-5]\d|7960)(?![0-9A-Za-z])')
        allowed = {'tools/w4_measure.py', 'tools/test_w4_measure.py', 'docs/decisions/engine-increment-log.md', 'docs/roadmap.md',
                   *wm.REPORTS.values()}
        found = {}
        for folder in ('verification', 'docs', 'tools', 'patterns', 'demos'):
            for path in sorted((ROOT / folder).rglob('*')):
                rel = path.relative_to(ROOT).as_posix()
                if (not path.is_file() or rel in allowed or 'node_modules' in path.parts or '__pycache__' in path.parts
                        or path.suffix not in ('.py', '.json', '.md', '.cjs', '.js', '.txt', '.html', '.sh', '.yml', '.yaml')):
                    continue
                try:
                    text = path.read_text(encoding='utf-8')
                except UnicodeDecodeError:
                    continue
                for line in text.splitlines():
                    if (re.search('seed', line, re.I) and pattern.search(line)) or any(label in line for label in wm.RULED_LABELS):
                        found.setdefault(rel, []).append(line.strip()[:80])
        self.assertEqual(found, {})

    def test_a_ruled_seed_label_or_output_needs_the_ruled_flag(self):
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(wm, 'load_cohorts', never), mock.patch.object(wm, 'worlds_of', never), \
                mock.patch.object(wm, 'reference_of', never), mock.patch.object(wm, 'differential_cohort', never), \
                mock.patch('sys.stderr', io.StringIO()):
            for argv in (['served', '--cohorts', '7901', '--output', 'x'], ['served', '--cohorts', 'page,7960', '--output', 'x'],
                         ['coverage', '--cohorts', 'page', '--extension', '7931-7932', '--output', 'x'],
                         ['metamorphic', '--cohorts', '7930', '--output', 'x'], ['differential', '--cohorts', '7905', '--output', 'x'],
                         ['census', '--cohorts', '7901', '--output', 'x'], ['unchanged', '--cohorts', '7901', '--output', 'x'],
                         ['worlds', '--label', 'w4-rule', '--output', 'x'], ['reference', '--label', 'w4-defects-rule', '--output', 'x'],
                         ['defects', '--label', 'w4-defects-rule', '--output', 'x'], ['defects', '--cohorts', '7950', '--output', 'x'],
                         ['worlds', '--ruled', '--label', 'w4-dev', '--output', 'x'],
                         ['regenerate', '--group', 'A', '--output', 'x']):
                with self.subTest(argv=argv), self.assertRaises(SystemExit):
                    wm.main(argv)

    def test_only_the_ruled_run_writes_under_verification(self):
        args = argparse.Namespace(output=str(ROOT / 'verification/w4-served-report.json'), ruled=False)
        with self.assertRaises(SystemExit):
            wm.output_for(args, 'served')
        with self.assertRaises(SystemExit):
            wm.output_for(argparse.Namespace(output=None, ruled=False), 'served')
        self.assertEqual(wm.output_for(argparse.Namespace(output=None, ruled=True), 'served'), str(ROOT / wm.REPORTS['served']))
        with tempfile.TemporaryDirectory() as tmp, self.assertRaises(SystemExit):
            wm.main(['dev_run', '--code-root', tmp, '--out-dir', str(ROOT / 'verification/x'), '--group', 'D'])


class PlantTests(unittest.TestCase):
    def test_every_plant_names_rules_that_exist_and_restores_what_it_patched(self):
        from patterns import execution_store as es
        from patterns import trajectory_graph as tg
        import index_simplify
        watched = [(es, n) for n in ('with_alternative_names', 'union_summaries', 'engine_query', 'compiled_copy', '_load_events',
                                     '_comparability', '_excluded_starts', 'match_context', 'compile_alternatives', '_prune')] + \
                  [(tg, n) for n in ('with_alternatives', '_valid_concept')] + [(index_simplify, '_concepts_of')]
        before = [getattr(m, n, None) for m, n in watched]
        rules = set(wm.COMMANDS)
        for name, (what, catching) in wm.PLANTS.items():
            with self.subTest(plant=name):
                self.assertTrue(what)
                self.assertTrue(set(catching) <= rules, catching)
                if name != 'page_first_only':        # the page plant is a node preload, put in force by `census`
                    with wm.planted(name):
                        pass
                self.assertEqual([getattr(m, n, None) for m, n in watched], before)
        self.assertFalse(hasattr(index_simplify, 'all'))

    def test_a_plant_runs_only_under_a_rule_that_must_catch_it(self):
        ns = argparse.Namespace(plant='coverage_first_only', any_rule=False)
        self.assertEqual(wm.plant_of(ns, 'coverage'), 'coverage_first_only')
        with self.assertRaises(SystemExit):
            wm.plant_of(ns, 'served')
        self.assertEqual(wm.plant_of(argparse.Namespace(plant='coverage_first_only', any_rule=True), 'served'), 'coverage_first_only')

    def test_the_plan_s_planted_misses_are_all_registered(self):
        for name in ('prune_union_dropped', 'first_alternative_only', 'simplify_any_below', 'coded_union_unrefined',
                     'no_conditions_untagged', 'alternatives_as_tag', 'coverage_first_only', 'exclusions_first_only',
                     'coupling_without_name', 'all_alternatives', 'order_dependent_name', 'alternatives_without_closure',
                     'tagged_load_drops_name', 'gene_prune_union_dropped', 'colon_concepts_refused', 'context_key_always',
                     'simplify_unflattened', 'page_first_only'):
            self.assertIn(name, wm.PLANTS)

    def test_the_page_plant_rewrites_only_the_candidates(self):
        text = (ROOT / 'demos/mockups/trajectory/app.js').read_text(encoding='utf-8')
        for a, _ in re.findall(r'\["(.*?)", "(.*?)"\]', wm.PAGE_FIRST_ONLY.replace('\\n', '\n')):
            self.assertEqual(text.count(a), 1, a)


class VolatileTests(unittest.TestCase):
    def test_w4_volatile_keeps_d61_s_entries(self):
        import d61_measure as d61
        for name, paths in d61.VOLATILE.items():
            for path in paths:
                self.assertIn(tuple(path), [tuple(x) for x in wm.W4_VOLATILE[name]])

    def test_snapshot_ids_and_groups_c_to_h(self):
        self.assertEqual(wm.classify('e3d-arms', '/per_seed/5201/snapshots/K')[0], 'volatile')
        self.assertEqual(wm.classify('e0d-fidelity', '/ruled/F3_the_off_switches/store_parity_build')[0], 'volatile')
        self.assertEqual(wm.classify('e0d-fidelity', '/ruled/F3_the_off_switches/e3d_recorded_K')[0], 'not in the table')
        self.assertEqual(wm.classify('e0d-fidelity', '/ruled/F3_the_off_switches/met')[0], 'not in the table')
        self.assertEqual(wm.classify('e0d-fidelity', '/ruled/F3_the_off_switches/e3d_builder_artifacts')[0], 'added')
        self.assertEqual(wm.classify('e1a-mention-layer', '/base')[0], 'volatile')
        self.assertEqual(wm.classify('e1a-mention-layer', '/snapshot_id_differs')[0], 'not in the table')
        self.assertEqual(wm.classify('d52d-anchor-worlds', '/seconds')[0], 'volatile')
        self.assertEqual(wm.classify('d52d-anchor-worlds', '/snapshots')[0], 'not in the table')
        self.assertEqual(wm.classify('execution-store-scaling', '/sizes/3/build_phase/peak_rss_bytes')[0], 'memory')
        self.assertEqual(wm.classify('execution-store-scaling', '/sizes/3/build_stages/stages/2/statement_seconds/x')[0], 'volatile')
        self.assertEqual(wm.classify('execution-store-scaling', '/build_provenance/settings/environment/PATH')[0], 'volatile')
        self.assertEqual(wm.classify('execution-store-scaling', '/sizes/0/database_bytes')[0], 'not in the table')
        self.assertEqual(wm.classify('execution-store-scaling', '/sizes/0/queries/status_mix/exact')[0], 'not in the table')
        self.assertEqual(wm.classify('execution-store-mimic-demo', '/resources/peak')[0], 'volatile')
        self.assertEqual(wm.classify('e0c-arms', '/per_seed/5201/cases/1/elapsed_ms')[0], 'timing')

    def test_one_changed_leaf_fails_and_volatile_leaves_do_not(self):
        old = {'per_seed': {'1': {'snapshots': {'K': 'a' * 64}, 'digest': 'x'}}, 'met': True, 'seconds': 3}
        new = {'per_seed': {'1': {'snapshots': {'K': 'b' * 64}, 'digest': 'x'}}, 'met': True, 'seconds': 9}
        self.assertEqual(wm.w4_regeneration_equal(old, new, 'e3d-arms')[:2], (True, []))
        moved = json.loads(json.dumps(new))
        moved['per_seed']['1']['digest'] = 'y'
        self.assertEqual(wm.w4_regeneration_equal(old, moved, 'e3d-arms')[:2], (False, ['/per_seed/1/digest']))

    def test_e0d_digest_and_fidelity(self):
        import d61_measure as d61
        f3 = {'store_served_linked_v1': 'a', 'e3d_recorded_K': 'k', 'met': True}
        old = {'k2_snapshot_id': 'a', 'ruled': {'F3_the_off_switches': f3}, 'met': True}
        old['result_sha256'] = d61.e0d_digest(old)
        new = json.loads(json.dumps(old))
        new['k2_snapshot_id'] = 'b'
        new['ruled']['F3_the_off_switches'].update(store_served_linked_v1='b', e3d_builder_artifacts={'x': 'y'},
                                                   store_served_linked_v1_with_e3d_builder='k')
        new['result_sha256'] = d61.e0d_digest(new)
        self.assertEqual(wm.w4_regeneration_equal(old, new, 'e0d-fidelity')[:2], (True, []))
        wrong = json.loads(json.dumps(new))
        wrong['ruled']['F3_the_off_switches']['store_served_linked_v1_with_e3d_builder'] = 'other'
        self.assertFalse(wm.w4_regeneration_equal(old, wrong, 'e0d-fidelity')[0])

    def test_scaling_memory_is_reported_not_compared(self):
        old = {'sizes': [{'build_phase': {'peak_rss_bytes': 10}, 'snapshot_bytes': 5}]}
        new = {'sizes': [{'build_phase': {'peak_rss_bytes': 11}, 'snapshot_bytes': 5}]}
        equal, diff, memory = wm.w4_regeneration_equal(old, new, 'execution-store-scaling')
        self.assertEqual((equal, diff, memory), (True, [], {'/sizes/0/build_phase/peak_rss_bytes': [10, 11]}))

    @needs_cohort
    def test_a_stub_tool_writing_one_changed_leaf_fails_b2(self):
        """B2's planted miss: `regenerate` with its command table replaced by a stub that writes the committed report with one leaf
        changed reports the report unmet, and the run fails."""
        committed = {'status_mix': {'exact': 3}, 'per_seed': {'1': {'snapshot_id': 'a' * 64}}}
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / 'stub-report.json'

            def stub(tool, argv, env, cwd, node, fields):
                changed = {'status_mix': {'exact': 4}, 'per_seed': {'1': {'snapshot_id': 'b' * 64}}}
                Path(fields['path']).write_text(json.dumps(changed))
                return 0, 0
            table = {'d49-flip-usefulness': ('A', 'node', [], str(target))}
            args = wm.parser().parse_args(['regenerate', '--group', 'A', '--ruled', '--output', str(Path(tmp) / 'b2.json')])
            with mock.patch.object(wm, 'reruns', lambda groups: table), mock.patch.object(wm, 'run_command', stub), \
                    mock.patch.object(wm, 'committed_of', lambda base, path: committed if path == str(target) else None), \
                    mock.patch.object(wm, 'ROOT', Path(tmp)), mock.patch('sys.stderr', io.StringIO()), \
                    mock.patch.object(wm._d61(), 'merge_base', lambda: ('0' * 40, None)):     # CI's checkout has no origin/main
                report = wm.regenerate(args)
            row = report['reports']['d49-flip-usefulness']
            self.assertEqual((row['met'], row['differences']), (False, ['/status_mix/exact']))
            self.assertGreater(report['failure_total'], 0)

    def test_volatile_diff_lists_every_leaf_and_names_the_findings(self):
        with tempfile.TemporaryDirectory() as tmp:
            a, b = Path(tmp) / 'a', Path(tmp) / 'b'
            a.mkdir()
            b.mkdir()
            (a / 'e1b-extraction.json').write_text(json.dumps({'base': 'x', 'pooled': 1, 'seconds': 1}))
            (b / 'e1b-extraction.json').write_text(json.dumps({'base': 'y', 'pooled': 2, 'seconds': 2}))
            with mock.patch('sys.stdout', io.StringIO()):
                report = wm.volatile_diff(argparse.Namespace(a=str(a), b=str(b), name=None, output=None))
            rows = report['reports']['e1b-extraction']
            self.assertEqual(rows['not in the table'], ['/pooled'])
            self.assertEqual([r[0] for r in rows['volatile']], ['/base'])
            self.assertEqual(report['not_in_the_table'], 1)


def argparse_accepts(module_main, argv):
    """Whether a tool's own argparse accepts `argv` (parsed, then stopped before the tool runs)."""
    class Parsed(Exception):
        pass
    real = argparse.ArgumentParser.parse_args

    def parse(self, args=None, namespace=None):
        real(self, args, namespace)
        raise Parsed
    with mock.patch.object(argparse.ArgumentParser, 'parse_args', parse), mock.patch('sys.stderr', io.StringIO()):
        try:
            module_main(argv)
        except Parsed:
            return True
        except SystemExit:
            return False
    return False


class CommandTableTests(unittest.TestCase):
    FIELDS = {'path': '/tmp/x.json', 'work': '/tmp/w', 'mimic': '/tmp/m', 'lexicons': '/tmp/l', 'saved': '/tmp/s', 'node': 'node',
              'python': sys.executable}

    def check(self, tool, argv):
        argv = [a.format(**self.FIELDS) for a in argv]
        if tool == 'node':
            source = (ROOT / argv[0]).read_text(encoding='utf-8')
            for flag in [a for a in argv[2:] if a.startswith('--')]:
                self.assertIn(f"arg('{flag}'", source, (argv[0], flag))
            self.assertIn(f"'{argv[1]}'", source)
            return
        if argv[0] == '-m':
            module, rest = argv[1].replace('patterns.', ''), argv[2:]
            import importlib
            main = importlib.import_module(f'patterns.{module}').main
        else:
            import importlib
            main, rest = importlib.import_module(Path(argv[0]).stem).main, argv[1:]
        self.assertTrue(argparse_accepts(main, rest), argv)

    def test_groups_c_to_h_against_each_tool_s_argparse(self):
        for name, (group, tool, argv, path) in wm.RERUNS_CH.items():
            with self.subTest(name=name):
                self.assertTrue(path.startswith('verification/') and path.endswith('-report.json'))
                self.check(tool, argv)
        self.check(wm.E3A_SAME[0], wm.E3A_SAME[1:])

    def test_the_development_commands_against_each_tool_s_argparse(self):
        for name, (group, tool, argv, env) in wm.DEV_COMMANDS.items():
            with self.subTest(name=name):
                self.check(tool, argv)

    def test_the_groups_cover_the_reruns(self):
        import d61_measure as d61
        self.assertEqual(len(d61.REGENERATED), 27)
        everything = wm.reruns('ACDEGH')
        self.assertEqual(len(everything), 27 + 2 + 1 + 4 + 1 + 1)
        self.assertEqual(set(wm.DEV_COMMANDS) - {'execution-store-mimic-demo'}, set(everything) - {'execution-store-mimic-demo'})
        for name in everything:
            self.assertIn(name, set(wm.DEV_COMMANDS) | {'execution-store-mimic-demo'})


class CensusTests(unittest.TestCase):
    W = {'P1': {'start': 0, 'end': 100}}

    def spec(self, steps, conditions=None, index=None):
        out = {'query': {'profile': 'trajectory-graph-1.0', 'steps': steps, 'relations': [], 'relaxations': []}, 'windows': self.W}
        if conditions is not None:
            out['conditions'] = conditions
        if index is not None:
            out['index'] = index
        return out

    def test_predicted(self):
        plain = self.spec([{'id': 'A', 'concept': 'seizure'}])
        self.assertIsNone(wm.predicted(plain))
        alts = self.spec([{'id': 'A', 'concept': ['seizure', 'dravet']}])
        self.assertIsNone(wm.predicted(alts))
        self.assertEqual(wm.predicted(self.spec([{'id': 'A', 'concept': ['seizure', 'dravet']}],
                                                {'steps': {'A': {'count': {'at_least': 2}}}})), 'ALTERNATIVES_WITH_CONDITION')
        self.assertEqual(wm.predicted(self.spec([{'id': 'A', 'concept': ['gene:SCN1A', 'gene:CDKL5']}])), 'ALTERNATIVES_WITH_CONDITION')
        self.assertEqual(wm.predicted(self.spec([{'id': 'H', 'concept': ['seizure', 'dravet'], 'occurrence': 'first'}],
                                                index={'start': {'step': 'H', 'offset': 0}})), 'INDEX_ALTERNATIVES_UNSUPPORTED')
        self.assertEqual(wm.predicted(self.spec([{'id': 'A', 'concept': ['seizure', 'any-of:' + '0' * 64]}])), 'RESERVED_CONCEPT_PREFIX')
        self.assertIsNone(wm.predicted(self.spec([{'id': 'A', 'concept': 'any-of:' + '0' * 64}])))

    def test_the_hand_made_requests_cover_each_code_and_the_q22_columns(self):
        rows = wm.handmade({'windows': self.W})
        self.assertEqual({r[3] for r in rows}, set(wm.REFUSAL_BY))
        self.assertTrue({'B', 'RF', 'C', 'G', 'GC', 'CNT', 'IX'} <= {r[1] for r in rows})
        for name, col, spec, want in rows:
            if col == 'hosted':
                self.assertEqual(wm.hosted_refusal(spec), 'TOO_MANY_ALTERNATIVES', name)
            else:
                self.assertEqual(wm.predicted(spec), want, name)

    def test_f_shapes(self):
        self.assertEqual(wm.f_shapes(self.spec([{'id': 'A', 'concept': 'seizure'}])), [])
        hidden = self.spec([{'id': 'H', 'concept': 'weight', 'occurrence': 'first'}], {'steps': {'H': {'unit': 'kg', 'ge': '1'}}},
                           {'start': {'step': 'H', 'offset': 0}})
        self.assertEqual(wm.f_shapes(hidden), ['F1'])
        spec = self.spec([{'id': 'A', 'concept': 'seizure'}])
        spec['query']['relaxations'] = [{'id': 'r', 'kind': 'widen_concept', 'step': 'A', 'concept': 'x', 'cost': -1}]
        self.assertEqual(wm.f_shapes(spec), ['F5'])
        spec['query']['relaxations'][0]['cost'] = '\u0661'
        self.assertEqual(wm.f_shapes(spec), ['F7'])
        del spec['query']['relations']
        self.assertIn('F6', wm.f_shapes(spec))

    def test_earlier_start_variants(self):
        case = {'name': 'x', 'index': {'start': {'step': 'H', 'offset': 0}},
                'query': {'steps': [{'id': 'H', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'A', 'concept': ['a', 'b']}],
                          'relations': [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'A', 'min': 0}]}}
        out = wm.earlier_start_variants([case])
        self.assertEqual(out[0]['index']['start']['offset'], -wm.YEAR_MINUTES)
        self.assertEqual(case['index']['start']['offset'], 0)
        case['query']['steps'][1]['concept'] = 'a'
        self.assertEqual(wm.earlier_start_variants([case]), [])

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    def test_the_hosted_shapes_fit_the_hosted_caps(self):
        import d61_measure as d61
        cases = wm.alternatives_requests(wm.page_cohort(), NODE, 'hosted')['cases']
        names = [c['name'] for c in cases]
        self.assertIn(wm.GRAPH_OR, names)
        self.assertIn(wm.I2_GRAPH, names)
        self.assertEqual(len(cases), 4)
        for c in cases:
            self.assertIsNone(wm.hosted_refusal(d61.spec_of(c)), c['name'])
        i2 = next(c for c in cases if c['name'] == wm.I2_GRAPH)
        self.assertEqual(len(i2['query']['steps']), 8)
        self.assertNotEqual(i2['index']['start']['step'], i2['index']['end']['step'])

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    def test_the_point_set_has_no_index_block_and_every_case_lists(self):
        out = wm.alternatives_requests(wm.page_cohort(), NODE, 'point')
        self.assertGreater(len(out['cases']), 100)
        self.assertEqual({c['anchor_mode'] for c in out['cases']}, {'none'})
        self.assertTrue(all(c['name'].startswith('from birth to 18 years: ') for c in out['cases']))

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    def test_the_slow_set_is_inside_the_caps_and_predicted_answered(self):
        import d61_measure as d61
        cases = wm.alternatives_requests(wm.page_cohort(), NODE, 'slow')['cases']
        self.assertEqual(len(cases), 4)
        for c in cases:
            self.assertIsNone(wm.hosted_refusal(d61.spec_of(c)), c['name'])
            self.assertIsNone(wm.predicted(d61.spec_of(c)), c['name'])
            self.assertEqual(wm.list_width(d61.spec_of(c)), 2)

    def test_a_body_sent_twice_is_asked_once(self):
        case = {'name': 'x | coded only', 'query': {'steps': [{'id': 'A', 'concept': ['a', 'b']}]}, 'conditions': None,
                'windows': {}, 'index': None, 'index_anchor': None}
        twice = {'cases': [case, {**case, 'name': 'y | coded only'}], 'refusals': {'z': 'FREE_TEXT_HEDGED_UNSUPPORTED'}}
        with mock.patch.object(wm, 'alternatives_requests', lambda *a: twice), mock.patch.object(wm, 'Cohort') as made:
            made.side_effect = lambda *a: mock.Mock(cases=a[3], refusals=a[4])
            got = wm.load_cohorts(['page'], NODE, '/nonexistent')
        self.assertEqual([c['name'] for c in got[0].cases], ['x | coded only'])
        self.assertEqual(got[0].duplicates, 1)

    @unittest.skipUnless(have_node(), 'needs node')
    @needs_cohort
    def test_the_f_shapes_are_not_in_the_census(self):
        import d61_measure as d61
        import e3d_measure as e3d
        cases = e3d.requests_of(e3d.SERVED, NODE, 'census')['cases'] + e3d.requests_of(e3d.SERVED, NODE, 'templates')['cases']
        self.assertEqual(len(cases), 994 + 9)
        self.assertEqual([c['name'] for c in cases if wm.f_shapes(d61.spec_of(c))], [])


class ImageCheckTests(unittest.TestCase):
    def test_the_m1_block_compiles_and_holds_each_check(self):
        text = (ROOT / '.github/workflows/mockups-image.yml').read_text(encoding='utf-8')
        start = text.index('# W4 M1 (plan 10)')
        block = text[start:]
        code = block[block.index("python3 - <<'PY'\n") + len("python3 - <<'PY'\n"):]
        code = code[:code.index('\n          PY\n')]
        code = '\n'.join(line[10:] for line in code.splitlines())
        compile(code, 'mockups-image.yml (M1)', 'exec')
        for check in ('M1 (1)', 'M1 (2)', 'M1 (3)', 'M1 (4)', 'M1 (5)', 'M1 (6)', 'M1 (7)'):
            self.assertIn(check, code)
        self.assertIn('w4_rule_requests.cjs --cohort cohort.json --set hosted', block[:block.index("python3 - <<'PY'")])

    @needs_cohort
    def test_each_f_request_is_refused_with_its_code_and_by(self):
        import server
        import store_trajectory as st
        cohort = json.loads(wm.page_cohort().read_text())
        windows = {p['patient_id']: {'start': 0, 'end': 3653 * 10 * 1440} for p in cohort['patients']}
        with tempfile.TemporaryDirectory() as tmp:
            ts = st.TrajectoryStore(cohort=wm.page_cohort(), root=Path(tmp)).start()
            try:
                ts._wait()
                for f, (body, code, by) in wm.f_requests(windows).items():
                    with self.subTest(f=f):
                        server.check_size(body, hosted=True)
                        with self.assertRaises(st.RequestError) as refused:
                            ts.match(body)
                        self.assertEqual((str(refused.exception.args[0]).split(':')[0], refused.exception.by), (code, by))
            finally:
                ts.close()


class SpeedTests(unittest.TestCase):
    @needs_cohort
    def test_a_loaded_machine_refuses_the_run_and_writes_nothing(self):
        never = mock.Mock(side_effect=AssertionError('no child may start'))
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'speed.json'
            args = wm.parser().parse_args(['speed', '--output', str(out), '--base', tmp])
            with mock.patch.object(wm, 'alternatives_requests', lambda *a: {'cases': []}), \
                    mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch('sys.stderr', io.StringIO()):
                self.assertEqual(wm.speed(args, child=never, load=lambda: 3.5), wm.SPEED_REFUSED)
            self.assertFalse(out.exists())

    GRAPH = [{'elapsed_ms': 50, 'partial_ms': 400, 'partial_requests': 10, 'partial_stopped': False, 'subs_s': [0.01] * 10,
              'outside_s': 0.05}]

    @staticmethod
    def side(scale):
        return {'l1': {'a @ own': [[10 * scale, 20 * scale]] * 2, 'a @ 1000': [[10 * scale, 0]] * 2}, 'status_memory_tables': 9}

    def extra(self, l2, each):
        return {'l2': l2, 'each_single_alternative': each, 'single_alternative': {n: t[0] for n, t in each.items() if t},
                'graph_or_partial': self.GRAPH, 'adversarial': {'elapsed_ms': 1}, 'above_caps': []}

    def test_the_bars(self):
        side = self.side
        extra = self.extra({wm.I2_GRAPH: [100, 120, 110], 'x': [200, 210, 220]}, {'x': [[100] * 3, [90] * 3]})
        out = wm.speed_of([('base', side(1)), ('branch', side(1.04)), ('branch', side(1.04)), ('base', side(1))], extra)
        self.assertEqual(out['l1']['elapsed_ratio'], 1.04)
        self.assertTrue(out['bars']['L1_elapsed_ratio_at_most_1.05'])
        self.assertFalse(out['bars']['L2_median_at_most_190_ms_where_every_single_form_is'])
        self.assertTrue(out['bars']['L2_median_at_most_1.5x_the_single_forms_sum_where_one_is_over_190_ms'])
        self.assertEqual(out['l2']['over_bar'], [['x', 210]])
        self.assertEqual(out['l2']['rows']['x']['ratio_to_single'], 2.1)
        self.assertEqual(out['l2']['rows']['x']['ratio_to_slowest_single'], 2.1)
        self.assertEqual(out['l2']['over_bar_with_a_single_form_over_bar'], [])
        self.assertTrue(out['bars']['L3_i2_median_at_most_190_ms'])
        self.assertEqual(wm.first_alternative({'query': {'steps': [{'concept': ['a', 'b']}, {'concept': ['c']}]}}, 1)['query']['steps'],
                         [{'concept': 'b'}, {'concept': 'c'}])
        slow = wm.speed_of([('base', side(1)), ('branch', side(1.2)), ('branch', side(1.2)), ('base', side(1))], extra)
        self.assertFalse(slow['bars']['L1_elapsed_ratio_at_most_1.05'])

    def test_l2_takes_slow_set_groups_and_limits_from_the_merge_base(self):
        # y, z: slow set. y's base forms 300 and 100 (limit 600), median 590: inside. z's base forms 700 and None (limit 1050),
        # median 1100: over. The branch's own forms for z (900 + 200) would have given 1650; the base's are used.
        # v: slow set, base forms 20 and 30 (group 1), so its branch forms of 400 do not move it: 250 > 190 fails.
        # c: a census request whose branch form takes 250 ms: flagged and failed, held to 190.
        extra = self.extra({'y': [580, 590, 600], 'z': [1100] * 3, 'v': [250] * 3, 'c': [150] * 3, 'w': [150] * 3},
                           {'y': [[300] * 3, [100] * 3], 'z': [[900] * 3, [200] * 3], 'v': [[400] * 3, [30] * 3],
                            'c': [[250] * 3, [10] * 3], 'w': [[20] * 3, [30] * 3]})
        yard = {'y': {'base': [300, 100], 'branch': [310, 120]}, 'z': {'base': [700, None], 'branch': [800, None]},
                'v': {'base': [20, 30], 'branch': None}}
        l2 = wm.l2_of(extra, yard)
        self.assertEqual(l2['over_bar'], [['v', 250]])
        self.assertEqual(l2['over_bar_with_a_single_form_over_bar'], ['y', 'z'])
        self.assertEqual(l2['over_1.5x_the_sum_of_single_forms'], [['z', 1100, 1050.0]])
        self.assertEqual(l2['census_requests_with_a_single_form_over_the_bar'], [['c', 250]])
        self.assertEqual(l2['rows']['c']['group'], 'bar')
        self.assertTrue(l2['rows']['c']['passes'])
        self.assertEqual(l2['rows']['y']['limit_ms'], 600.0)
        self.assertEqual(l2['rows']['y']['min_single_median_ms'], [300, 100])
        self.assertEqual(l2['rows']['z']['sum_of_singles_ms'], 1100)
        self.assertEqual(l2['single_form_over_the_hosted_budget'], {'count': 2, 'requests': ['y', 'z']})
        self.assertEqual(wm.l2_bars(l2), {'L2_median_at_most_190_ms_where_every_single_form_is': False,
                                          'L2_median_at_most_1.5x_the_single_forms_sum_where_one_is_over_190_ms': False,
                                          'L2_no_census_request_with_a_single_form_over_190_ms': False})

    def test_the_yardstick_pools_the_merge_base_processes(self):
        sides = [('base', {'slow_forms': {'s': [[100, 110], [5, 5]]}}), ('branch', {'slow_forms': {'s': [[900, 900], [9, 9]]}}),
                 ('base', {'slow_forms': {'s': [[120, 130], [6, 6]]}})]
        self.assertEqual(wm.yardstick_of(sides), {'s': [115.0, 5.5]})
        abba = [(label, {**self.side(1), **r}) for label, r in sides] + [('branch', {**self.side(1), 'slow_forms': {'s': [[900, 900], [9, 9]]}})]
        out = wm.speed_of(abba, self.extra({'s': [1000] * 3}, {'s': [[900] * 3, [9] * 3]}))
        self.assertEqual(out['l2']['slow_set_single_forms_abba']['s']['branch_over_base'], [7.826, 1.636])
        self.assertEqual(out['l2']['slow_set_single_forms_abba']['s']['min_median_ms'], [115.0, 5.5])
        self.assertEqual(out['l2']['rows']['s']['group'], 'bar')     # the base's 115 ms decides, not the branch's 900
        self.assertFalse(out['bars']['L2_median_at_most_190_ms_where_every_single_form_is'])

    def test_the_plant_is_shown_only_by_a_request_passing_unplanted_and_failing_planted(self):
        yard = {'s': {'base': [300, 4], 'branch': [320, 5]}}
        each = {'f': [[20] * 3], 's': [[300] * 3, [4] * 3], 'g': [[30] * 3]}
        plain = wm.l2_of(self.extra({'f': [100] * 3, 's': [400] * 3, 'g': [250] * 3}, each), yard)
        slowed = wm.l2_of(self.extra({'f': [500] * 3, 's': [2000] * 3, 'g': [900] * 3}, each), yard)
        shown = wm.plant_demonstration(plain, slowed)
        self.assertEqual(shown['bar']['status'], 'caught')
        self.assertEqual(shown['bar']['passing_unplanted_failing_planted'], [['f', 100, 500, 190]])   # g fails unplanted: no proof
        self.assertEqual(shown['single form over the bar']['status'], 'caught')
        # a group whose every request already fails unplanted is not demonstrable, whatever the planted run shows
        plain2 = wm.l2_of(self.extra({'f': [300] * 3, 's': [400] * 3, 'g': [250] * 3}, each), yard)
        self.assertEqual(wm.plant_demonstration(plain2, slowed)['bar']['status'], 'not demonstrable')
        # a plant that slows nothing is not caught
        self.assertEqual(wm.plant_demonstration(plain, plain)['bar']['status'], 'not caught')
        self.assertTrue(wm.plant_caught(shown))
        self.assertFalse(wm.plant_caught(wm.plant_demonstration(plain2, slowed)))
        # a request the store refuses (no timing) is in neither group's count
        refused = wm.l2_of(self.extra({'f': [100] * 3, 'r': [None] * 3}, {'f': [[20] * 3], 'r': [[None] * 3]}), {})
        self.assertEqual(refused['refused_untimed'], ['r'])
        self.assertEqual(wm.plant_demonstration(refused, refused)['bar']['requests'], 1)

    def test_min_of_the_two_sides_fixes_the_group_so_a_w4_speed_up_tightens_the_bar(self):
        self.assertEqual(wm.form_minimum({'base': [600, 4, None], 'branch': [80, None, None]}), [80, 4, None])
        self.assertEqual(wm.form_minimum({'base': [600, 4], 'branch': None}), [600, 4])
        # the merge base's single form is slow (600) but W4 made it fast (80): the 190 ms bar applies, so 300 fails it
        each = {'s': [[80] * 3, [4] * 3]}
        l2 = wm.l2_of(self.extra({'s': [300] * 3}, each), {'s': {'base': [600, 4], 'branch': [80, 5]}})
        self.assertEqual(l2['rows']['s']['group'], 'bar')
        self.assertEqual(l2['over_bar'], [['s', 300]])
        self.assertEqual(l2['over_bar_with_a_single_form_over_bar'], [])
        # a branch slowdown cannot raise the bar: base 100, branch 900, the minimum (100) keeps it in the 190 ms group
        l2 = wm.l2_of(self.extra({'s': [300] * 3}, each), {'s': {'base': [100, 4], 'branch': [900, 4]}})
        self.assertEqual(l2['rows']['s']['group'], 'bar')

    def test_an_empty_group_is_neither_a_catch_nor_a_miss(self):
        each = {'f': [[20] * 3], 'g': [[30] * 3]}
        plain = wm.l2_of(self.extra({'f': [100] * 3, 'g': [120] * 3}, each), {})
        slowed = wm.l2_of(self.extra({'f': [500] * 3, 'g': [120] * 3}, each), {})
        shown = wm.plant_demonstration(plain, slowed)
        self.assertEqual(shown['single form over the bar'], {'requests': 0, 'passing_unplanted': 0, 'status': 'empty',
                                                             'passing_unplanted_failing_planted': [], 'count': 0})
        self.assertEqual(shown['bar']['status'], 'caught')
        self.assertTrue(wm.plant_caught(shown))
        # every group empty, or the only member group not caught: the plant is not caught
        self.assertFalse(wm.plant_caught({'bar': {'status': 'empty'}, 'single form over the bar': {'status': 'empty'}}))
        self.assertFalse(wm.plant_caught({'bar': {'status': 'not caught'}, 'single form over the bar': {'status': 'empty'}}))
        self.assertFalse(wm.plant_caught({'bar': {'status': 'caught'}, 'single form over the bar': {'status': 'not demonstrable'}}))

    def test_the_union_plant_runs_the_match_again_per_alternative_and_only_with_alternatives(self):
        import importlib
        sc = importlib.import_module('patterns.store_conditions')
        calls = []
        with mock.patch.object(sc, 'match', lambda store, query, *a, **k: calls.append(1) or 'answer'):
            with wm.planted('union_path_slowed'):
                self.assertEqual(sc.match(None, {'steps': [{'concept': ['a', 'b']}, {'concept': ['c', 'd', 'e']}]}), 'answer')
                self.assertEqual(len(calls), 1 + 2 * 5)
                calls.clear()
                sc.match(None, {'steps': [{'concept': 'a'}]})
                self.assertEqual(len(calls), 1)

    @needs_cohort
    def test_speed_under_the_plant_pairs_an_unplanted_and_a_planted_l2_run_on_the_merge_base_yardstick(self):
        seen = []

        def child(root, payload, tmp, label):
            seen.append((label, payload.get('plant'), bool(payload.get('l2')), [c['name'] for c in payload.get('slow') or []]))
            if label.endswith('base-slow'):
                return {'l1': {}, 'slow_forms': {'l2 slow: s': [[600] * 3, [4] * 3]}}
            if label.endswith('branch-slow'):
                return {'l1': {}, 'slow_forms': {'l2 slow: s': [[650] * 3, [3] * 3]}}
            scale = 5 if payload.get('plant') else 1
            return {**self.extra({'fast': [100 * scale] * 3, 'l2 slow: s': [600 * scale] * 3},
                                 {'fast': [[20] * 3], 'l2 slow: s': [[600] * 3, [4] * 3]}), 'hosted_digests': {}}
        slow_case = {'name': 'l2 slow: s', 'query': {'steps': [{'id': 'A', 'concept': ['a', 'b']}]}}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'speed.json'
            args = wm.parser().parse_args(['speed', '--plant', 'union_path_slowed', '--output', str(out), '--base', tmp])
            with mock.patch.object(wm, 'alternatives_requests', lambda p, n, which: {'cases': [slow_case] if which == 'slow' else []}), \
                    mock.patch('e3d_measure.requests_of', lambda *a: {'cases': []}), mock.patch.object(wm, 'code'), \
                    mock.patch.object(wm, 'hosted_refusal', lambda spec: None), mock.patch.object(wm, 'predicted', lambda spec: None):
                report = wm.speed(args, child=child, load=lambda: 1.0)
        self.assertEqual([x[:3] for x in seen], [('1-base-slow', None, False), ('2-branch-slow', None, False),
                                                 ('3-branch-l2', None, True), ('4-branch-l2-planted', 'union_path_slowed', True)])
        self.assertEqual(seen[0][3], ['l2 slow: s'])
        self.assertEqual(report['yardstick'], {'l2 slow: s': {'base': [600, 4], 'branch': [650, 3]}})
        self.assertEqual(report['medians']['l2 slow: s']['limit_ms'], 1.5 * (600 + 3))
        self.assertEqual(report['demonstration']['bar']['status'], 'caught')
        self.assertEqual(report['demonstration']['single form over the bar']['status'], 'caught')
        self.assertTrue(report['caught_on_every_group_with_members'])
        self.assertNotIn('l1', report)

class IndependenceTests(unittest.TestCase):
    UNDER_TEST = ('patterns.trajectory_graph', 'patterns.execution_store', 'patterns.store_conditions', 'patterns.store_conditions_gene',
                  'patterns.store_conditions_relative', 'patterns.store_conditions_coded', 'patterns.store_conditions_counts',
                  'store_trajectory', 'index_simplify', 'index_hull', 'server', 'patterns.trajectory_graph_reference')

    def test_the_tool_imports_none_of_the_code_under_test_by_statement(self):
        code = ('import sys; sys.path[:0] = [sys.argv[1] + "/tools"]; import w4_measure; '
                'print([m for m in ' + repr(list(self.UNDER_TEST)) + ' if m in sys.modules])')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        self.assertEqual(out.strip(), '[]')

    @needs_cohort
    def test_the_artifacts_cover_every_repository_module_a_small_run_loads(self):
        code = ('import sys, json; sys.path[:0] = [sys.argv[1] + "/tools"]; import w4_measure as wm; '
                'wm.reference_of(30, "w4-dev"); wm.worlds_of(10, "w4-dev", patients=5, requests=4); '
                'from pathlib import Path; root = Path(sys.argv[1]).resolve(); '
                'print(json.dumps(sorted({Path(m.__file__).resolve().relative_to(root).as_posix() for m in list(sys.modules.values()) '
                'if getattr(m, "__file__", None) and Path(m.__file__).resolve().is_relative_to(root)})))')
        out = subprocess.run([sys.executable, '-c', code, str(ROOT)], capture_output=True, text=True, check=True, cwd=ROOT).stdout
        loaded = json.loads(out.strip().splitlines()[-1])
        missing = [m for m in loaded if m not in wm.W4_FILES and Path(m).name != '__init__.py']
        self.assertEqual(missing, [])


# W5 (review-core-1, finding 1): the streams group W draws, digested at 41eb70b. `s1_case` (w4-reference) reaches
# `random_case` with intervals off 40% of the time and `proper_case` 30%; w4-worlds draws through d52's tiny patients and
# periods, d61's `worlds_base` and `with_alternatives_drawn`. A W5 edit that moves any of them fails here, not in B2.
GROUP_W_STREAMS_41EB70B = {
    's1_case': '36ea4a388ac730de353c6b2b44b933bd017c94dfcae5755600fbe3f05e36fd7d',
    'random_case_points': 'ea6e769246ff1384065892faffa8b8d17067f602de2b25efa9f57837f5046662',
    'proper_case': '2446d480b981678c8323af5fbb7cc09831b927dd670fa73345cecd7f176d7003',
    'worlds': '3ab8c03513e1134e2bacfc2cab12c8a553c4d16d4c164d68c7705e371e961d60',
}


def group_w_stream_digests(n=100):
    """{stream: sha256} over draws from non-ruled string seeds, each ending with the rng's next value."""
    import hashlib
    import random
    from patterns import test_trajectory_graph as T
    import d52_measure as d52
    import d61_measure as d61
    out = {}
    h = hashlib.sha256()
    rng = random.Random('w5/pin/s1_case')
    for _ in range(3 * n):
        h.update(json.dumps(wm.s1_case(rng), sort_keys=True).encode())
    h.update(repr(rng.random()).encode())
    out['s1_case'] = h.hexdigest()
    for name, draw in (('random_case_points', lambda rng, s: T.random_case(rng, s, False)), ('proper_case', T.proper_case)):
        h = hashlib.sha256()
        for shape in ('chain', 'tree', 'graph'):
            for seed in range(n // 2):
                rng = random.Random(f'w5/pin/{name}/{shape}/{seed}')
                h.update(json.dumps([draw(rng, shape), rng.random()], sort_keys=True).encode())
        out[name] = h.hexdigest()
    h = hashlib.sha256()
    for k in range(4):
        rng = random.Random(f'w5/pin/worlds/{k}')
        ingest, statics = d52.tiny_ingest(rng, f'{k}', 30, k % 4 == 3)
        d61.augment_measurements(random.Random(f'w5/pin/worlds-v/{k}'), ingest)
        h.update(json.dumps([ingest, statics], sort_keys=True, default=str).encode())
        for _ in range(20):
            shape, start, end, hsteps = d52.tiny_spec(rng, k % 4 == 3)
            query, conditions, _ = d61.worlds_base(rng, rng.random() < 0.5, hsteps)
            listed = wm.with_alternatives_drawn(rng, query, conditions)
            h.update(json.dumps([shape, start, end, hsteps, query, conditions, listed], sort_keys=True, default=str).encode())
        h.update(repr(rng.random()).encode())
    out['worlds'] = h.hexdigest()
    return out


class GroupWStreamTests(unittest.TestCase):
    def test_the_streams_group_w_draws_are_unchanged_since_41eb70b(self):
        self.assertEqual(group_w_stream_digests(), GROUP_W_STREAMS_41EB70B)


if __name__ == '__main__':
    unittest.main()
