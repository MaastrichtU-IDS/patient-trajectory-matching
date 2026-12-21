"""E0d's tool (`tools/e0d_measure.py`): the seeds and labels (the ruled ones untouched), each ruled check shown able to fail on
fixtures or on the page's cohort, E5b's `coverage_lost` copied verbatim, the v2-shaped worlds post-pass, the regeneration comparison,
the structure check and the workflows' new steps. Synthetic data only; nothing here runs a ruled seed or label, `ruled` or
`regenerate` (their subprocesses are replaced)."""
import argparse
import ast
import copy
import io
import json
import os
from pathlib import Path
import random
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

import e0d_measure as em  # noqa: E402

e0, e3d = em.e0, em.e3d
NODE = os.environ.get('NODE') or em.NODE_DEFAULT
SEQ = 'sequence | stated findings'
COD = 'sequence | coded only'


def have_duckdb():
    try:
        import duckdb  # noqa: F401
        return True
    except ImportError:
        return False


def have_node():
    try:
        subprocess.run([NODE, '--version'], check=True, capture_output=True)
        return True
    except (OSError, subprocess.CalledProcessError):
        return False


def answer(status, binding=None, uncovered=None, **kw):
    return {'view': {'status': status, **kw}, 'binding': binding or {}, 'uncovered': uncovered}


class SeedTests(unittest.TestCase):
    def test_the_ruled_seeds_and_labels(self):
        self.assertEqual((em.ARM_SEEDS[0], em.ARM_SEEDS[-1], len(em.ARM_SEEDS)), (7501, 7530, 30))
        self.assertEqual((em.ARM_EXTEND[0], em.ARM_EXTEND[-1]), (7531, 7560))
        self.assertEqual(em.RULED_LABELS, ('e0d-rule', 'e0d-defects-rule'))
        self.assertEqual((em.WORLDS_CASES, em.DEFECT_CASES), (20000, 24000))
        self.assertEqual(e3d.seeds_of(em.DEV_SEEDS), (e0.COMMITTED, 4601, 5201, 5202, 5203))

    def test_ruled_seeds_are_unused(self):
        """7501-7560 are disjoint from every spent or reserved block (the plan's list, the earlier tools' constants), and neither they
        (beside the word seed) nor the two ruled labels occur in `verification/`, `docs/`, `tools/`, `patterns/` or `demos/` outside
        this tool, its test, the decision log and E0d's own reports (written by the ruled run only)."""
        import e0c_measure as e0c
        import e3_evaluate as ev
        mine = set(em.RULED_SEEDS)
        spent = [{4601}, set(range(5001, 5401)), set(range(5501, 5621)), set(range(6303, 6331)), set(range(6401, 6431)),
                 set(range(6501, 6631)), set(range(6701, 6831)), set(range(6901, 6961)), set(range(7001, 7031)),
                 set(e3d.ARM_SEEDS) | set(e3d.ARM_EXTEND), set(range(7201, 7261)), *[set(r) for r in e0c.RULED_RANGES],
                 set(range(8301, 8313)), set(e0.SOUNDNESS_SEEDS), set(e3d.em1.ARM_SEEDS) | set(e3d.em1.ARM_EXTEND),
                 set(ev.RULED_SEEDS), set(e3d.e3.ARM_SEEDS) | set(e3d.e3.ARM_EXTEND), set(e3d.e5.ARM_SEEDS) | set(e3d.e5.ARM_EXTEND)]
        for block in spent:
            self.assertFalse(mine & block)
        self.assertFalse(any(em.is_ruled_seed(s) for s in e3d.seeds_of(em.DEV_SEEDS)))
        pattern = re.compile(r'(?<![0-9A-Za-z])(75[0-5]\d|7560)(?![0-9A-Za-z])')
        allowed = {'tools/e0d_measure.py', 'tools/test_e0d_measure.py', 'docs/decisions/engine-increment-log.md', *em.REPORTS.values()}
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
                    if (re.search('seed', line, re.I) and pattern.search(line)) or any(label in line for label in em.RULED_LABELS):
                        found.setdefault(rel, []).append(line.strip()[:80])
        self.assertEqual(found, {})

    def test_a_ruled_seed_label_or_output_needs_the_ruled_flag(self):
        never = mock.Mock(side_effect=AssertionError('nothing may run'))
        with mock.patch.object(em, 'arms_seed', never), mock.patch.object(em.d52, 'worlds', never), \
                mock.patch.object(em.e3d, 'requests_of', never), mock.patch('sys.stderr', io.StringIO()):
            for argv in (['arms'], ['arms', '--seeds', '7501', '--output', 'x'], ['arms', '--seeds', '5201,7560', '--output', 'x'],
                         ['arms', '--seeds', 'page', '--extend', '7531-7532', '--output', 'x'], ['arms', '--seeds', 'page'],
                         ['worlds', '--output', 'x'], ['worlds', '--seed', 'e0d-rule', '--output', 'x'],
                         ['defects', '--seed', 'e0d-defects-rule', '--output', 'x'], ['defects', '--output', 'x'],
                         ['worlds', '--seed', 'e0d-dev'], ['census'], ['fidelity'], ['latency']):
                with self.assertRaises(SystemExit, msg=argv):
                    em.main(argv)
        ruled = argparse.Namespace(seeds=None, extend=None, ruled=True)
        self.assertEqual(em.seeds_for(ruled), (em.ARM_SEEDS, em.ARM_EXTEND))
        dev = argparse.Namespace(seeds='page,4601', extend=None, ruled=False)
        self.assertEqual(em.seeds_for(dev), ((e0.COMMITTED, 4601), ()))
        self.assertEqual(em.label_for(argparse.Namespace(seed=None, ruled=True), em.WORLDS_SEED), 'e0d-rule')
        self.assertEqual(em.output_for(argparse.Namespace(output=None, ruled=True), 'census'), str(ROOT / em.REPORTS['census']))

    def test_the_ruled_job_runs_the_ruled_seeds_labels_and_outputs(self):
        seen = {}

        def capture(name):
            def run(args):
                seen[name] = args
                return 0
            return run
        commands = {n: capture(n) for n in ('arms', 'census', 'worlds', 'defects', 'fidelity', 'latency')}
        with mock.patch.dict(em.COMMANDS, commands), mock.patch.object(em, 'rerun', lambda *a: None), \
                mock.patch.object(em, 'same', lambda a: 0), mock.patch.object(em, 'structure', lambda a: 0), \
                mock.patch('sys.stderr', io.StringIO()):
            self.assertEqual(em.main(['ruled', '--node', 'node']), 0)
        self.assertEqual(set(seen), set(commands))
        self.assertTrue(all(a.ruled for a in seen.values()))
        self.assertEqual(em.seeds_for(seen['arms']), (em.ARM_SEEDS, em.ARM_EXTEND))
        self.assertEqual(em.label_for(seen['worlds'], em.WORLDS_SEED), 'e0d-rule')
        self.assertEqual(em.label_for(seen['defects'], em.DEFECTS_SEED), 'e0d-defects-rule')
        self.assertEqual(em.output_for(seen['fidelity'], 'fidelity'), str(ROOT / em.REPORTS['fidelity']))
        self.assertEqual((seen['latency'].pairs, seen['latency'].runs), (10, 5))


class CoverageLostTests(unittest.TestCase):
    """Rule 3.4's `coverage_lost`: E5b's conditions, each able to fail, and only ever a relabelled `non_monotone`."""

    def args(self, **kw):
        base = {'k': answer('none', complete=True), 'q': answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=['A']),
                'kw': (0, 100), 'qw': (50, 100), 'rows': [('ehr', 10, 20)], 'able': {'A': {'ehr'}}}
        base.update(kw)
        return base

    def lost(self, **kw):
        a = self.args(**kw)
        return em.is_coverage_lost(a['k'], a['q'], a['kw'], a['qw'], a['q']['uncovered'] or [], a['rows'], a['able'])

    def classify(self, **kw):
        a = self.args(**kw)
        return em.classify(a['k'], a['q'], a['kw'], a['qw'], {}, {}, 'C1', a['q']['uncovered'], a['rows'], a['able'])

    def test_the_planted_case_is_coverage_lost(self):
        self.assertTrue(self.lost())
        self.assertEqual(self.classify(), 'coverage_lost')

    def test_false_when_uncovered_steps_is_absent(self):
        q = answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=None)
        self.assertFalse(self.lost(q=q))
        self.assertEqual(self.classify(q=q), 'non_monotone')
        self.assertFalse(self.lost(q=answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=[])))

    def test_each_condition_can_fail(self):
        self.assertFalse(self.lost(k=answer('none', complete=False)))
        self.assertFalse(self.lost(k=answer('possible')))
        self.assertFalse(self.lost(q=answer('not_comparable', reason='OTHER', uncovered=['A'])))
        self.assertFalse(self.lost(qw=(0, 100)))                                   # not strictly narrower
        self.assertFalse(self.lost(qw=(-1, 100)))                                  # not inside
        self.assertFalse(self.lost(qw=None))
        self.assertFalse(self.lost(q=answer('not_comparable', {'A': 'e1'}, ['A'], reason='NO_SOURCE_COVERAGE')))   # bindings differ
        self.assertFalse(self.lost(rows=[('ehr', 60, 70)]))                        # the row meets K2's window too
        self.assertFalse(self.lost(rows=[('letters', 10, 20)]))                    # a source not able to record the step
        self.assertFalse(self.lost(q=answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=['A', 'B'])))   # B has no row

    def test_it_relabels_only_non_monotone(self):
        with mock.patch.object(em.e3d, 'classify_change', lambda *a: 'window_only'):
            self.assertEqual(self.classify(), 'window_only')
        self.assertIsNone(em.classify(answer('exact'), answer('exact'), (0, 1), (0, 1), {}, {}, 'C1', None, [], {}))

    def test_the_copies_are_verbatim_from_e5b_at_0862923(self):
        import inspect
        done = subprocess.run(['git', 'show', '0862923:tools/e5b_measure.py'], cwd=ROOT, capture_output=True, text=True)
        if done.returncode:
            self.skipTest('commit 0862923 is not in this clone')
        theirs = {n.name: ast.get_source_segment(done.stdout, n) for n in ast.parse(done.stdout).body if isinstance(n, ast.FunctionDef)}
        for name in ('is_coverage_lost', 'coverage_facts', 'able_sources'):
            self.assertEqual(inspect.getsource(getattr(em, name)).rstrip(), theirs[name].rstrip(), name)
        self.assertIn('0862923', inspect.getsource(em))

    def test_sub_counts_and_labels(self):
        self.assertEqual(em.more_decided_kind({'status': 'possible'}, {'status': 'exact'}), 'to_decided')
        self.assertEqual(em.more_decided_kind({'status': 'possible'}, {'status': 'unresolved'}), 'to_other_undecided')
        self.assertEqual(em.more_decided_kind({'status': 'possible'}, {'status': 'relaxed', 'certainty': 'possible'}), 'to_undecided_relaxed')
        self.assertEqual(em.more_decided_kind({'status': 'possible'}, {'status': 'relaxed', 'certainty': 'exact', 'complete': True}),
                         'to_decided')
        self.assertEqual(em.more_decided_kind({'status': 'relaxed', 'cost': '1'}, {'status': 'relaxed', 'cost': '2'}), 'relaxed_costlier')
        self.assertEqual(em.labelled({'status': 'none', 'complete': False}), 'none (incomplete)')
        self.assertEqual(em.labelled({'status': 'relaxed', 'certainty': 'exact'}), 'relaxed/exact')


def census_fixture():
    """A page-shaped census in miniature: one stated and one coded-only request over C1 (a K complete none that K2 makes
    coverage_lost) and C2 (possible to exact), and the uncertain refusal."""
    query = {'steps': [{'id': 'A', 'concept': 'x'}], 'relations': []}
    asked = {'cases': [{'name': SEQ, 'setting': 'stated findings', 'query': query},
                       {'name': COD, 'setting': 'coded only', 'query': query}],
             'refusals': {'sequence | uncertain findings': 'FREE_TEXT_HEDGED_UNSUPPORTED'}, 'definitions': 1}
    windows = {'K': {'C1': (0, 100), 'C2': (0, 100)}, 'K2': {'C1': (50, 100), 'C2': (0, 100)}, 'T': {'C1': (50, 100), 'C2': (0, 100)}}
    stated = {'K': {'C1': answer('none', complete=True), 'C2': answer('possible')},
              'K2': {'C1': answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=['A']), 'C2': answer('exact')},
              'T': {'C1': answer('not_comparable', reason='NO_SOURCE_COVERAGE', uncovered=['A']), 'C2': answer('exact')}}
    answered = {arm: {SEQ: {'results': stated[arm], 'windows': dict(windows[arm])},
                      COD: {'results': {'C1': answer('none', complete=True), 'C2': answer('exact')},
                            'windows': {'C1': (0, 100), 'C2': (0, 100)}}} for arm in ('K', 'K2', 'T')}
    table = [('C1', 'ehr', 10, 20, 'declared')]
    facts = {arm: ({'C1': [('ehr', 10, 20)]}, {'x': ['ehr']}, list(table)) for arm in ('K', 'K2')}
    mentions = {'K': {('C1', 'm0'): (0, 10)}, 'K2': {('C1', 'm0'): (2, 3)}, 'T': {('C1', 'm0'): (2, 2)}}
    return {'asked': asked, 'answered': answered, 'starts': {'K': {}, 'K2': {}}, 'mentions': mentions, 'facts': facts,
            'same_requests': {'met': True}, 'catalogue': {'x': {'kind': 'phenotype'}}}


class CensusRuleTests(unittest.TestCase):
    """Rules 3.1-3.7 (`census_rules`), each shown able to fail on the fixture."""

    def rules(self, change=None):
        f = census_fixture()
        if change:
            change(f)
        return em.census_rules(f['asked'], f['answered'], f['starts'], f['mentions'], f['facts'], f['same_requests'], f['catalogue'])

    def test_the_fixture_meets_every_rule(self):
        ruled, reported = self.rules()
        self.assertTrue(all(v['met'] for v in ruled.values()), {k: v['met'] for k, v in ruled.items()})
        r = ruled['rule_3_4_stated_classified']
        self.assertEqual((r['classes']['coverage_lost'], r['classes']['more_decided'], r['non_monotone']), (1, 1, 0))
        self.assertEqual(r['more_decided_sub_counts']['to_decided'], 1)
        self.assertEqual(ruled['rule_3_5_changes_borne_out_by_T']['coverage_lost_T_status_and_reason_equal'], 1)
        self.assertEqual(reported['coverage_lost_by_request'], {SEQ: 1})
        self.assertEqual(reported['newly_not_comparable']['count'], 1)
        self.assertEqual(reported['page_templates_stated_findings']['sequence']['K2'], {'exact': 1, 'not_comparable': 1})

    def test_3_1_follows_the_request_comparison(self):
        ruled, _ = self.rules(lambda f: f.update(same_requests={'met': False}))
        self.assertFalse(ruled['rule_3_1_requests_identical']['met'])

    def test_3_2_a_coded_only_difference_fails(self):
        ruled, _ = self.rules(lambda f: f['answered']['K2'][COD]['results'].update(C2=answer('possible')))
        self.assertFalse(ruled['rule_3_2_coded_only_identical']['met'])

    def test_3_3_a_missing_uncertain_refusal_fails(self):
        ruled, _ = self.rules(lambda f: f['asked'].update(refusals={}))
        self.assertFalse(ruled['rule_3_3_uncertain_refused']['met'])
        ruled, _ = self.rules(lambda f: f['asked']['refusals'].update({'sequence | uncertain findings': 'OTHER'}))
        self.assertFalse(ruled['rule_3_3_uncertain_refused']['met'])

    def test_3_4_without_uncovered_steps_the_row_is_non_monotone(self):
        ruled, _ = self.rules(lambda f: f['answered']['K2'][SEQ]['results']['C1'].update(uncovered=None))
        r = ruled['rule_3_4_stated_classified']
        self.assertEqual((r['non_monotone'], r['classes']['coverage_lost'], r['met']), (1, 0, False))

    def test_3_4_a_coverage_lost_row_from_another_class_fails(self):
        """cp1 S4: the relabelling is checked, not asserted: a classifier that took a more_decided row as coverage_lost fails."""
        ruled, _ = self.rules()
        r = ruled['rule_3_4_stated_classified']
        self.assertEqual((r['coverage_lost_rows_whose_classify_change_was_not_non_monotone'], r['coverage_lost_relabels_only_non_monotone']),
                         (0, True))
        real = em.classify

        def wrong(*a):
            cls = real(*a)
            return 'coverage_lost' if cls == 'more_decided' else cls
        with mock.patch.object(em, 'classify', wrong):
            ruled, _ = self.rules()
        r = ruled['rule_3_4_stated_classified']
        self.assertEqual(r['coverage_lost_rows_whose_classify_change_was_not_non_monotone'], 1)
        self.assertFalse(r['coverage_lost_relabels_only_non_monotone'])
        self.assertFalse(r['met'])

    def test_3_5_vacuous_rows_are_reported(self):
        _, reported = self.rules()
        self.assertEqual(reported['rule_3_5_rows_where_transition_ok_is_vacuous']['rows'], 0)
        _, reported = self.rules(lambda f: f['answered']['K2'][SEQ]['results'].update(C2=answer('unresolved')))
        self.assertEqual(reported['rule_3_5_rows_where_transition_ok_is_vacuous']['rows'], 1)

    def test_3_4_coverage_tables_that_differ_fail(self):
        def change(f):
            f['facts']['K2'] = (f['facts']['K2'][0], f['facts']['K2'][1], [('C1', 'ehr', 10, 21, 'declared')])
        ruled, _ = self.rules(change)
        self.assertFalse(ruled['rule_3_4_stated_classified']['met'])

    def test_3_4_a_different_refusal_is_non_monotone_and_the_same_one_is_reported(self):
        def same(f):
            for arm in ('K', 'K2', 'T'):
                f['answered'][arm][SEQ] = {'refused': 'INVALID_FACTOR'}
        ruled, reported = self.rules(same)
        self.assertEqual(ruled['rule_3_4_stated_classified']['classes']['store_refusal_same_code'], 1)
        self.assertEqual(reported['same_code_refusals_skipped'], {'stated findings: INVALID_FACTOR': 1})

        def other(f):
            f['answered']['K'][SEQ] = {'refused': 'INVALID_FACTOR'}
        ruled, _ = self.rules(other)
        self.assertFalse(ruled['rule_3_4_stated_classified']['met'])

    def test_3_4_the_undecided_to_undecided_breakdown(self):
        ruled, _ = self.rules(lambda f: (f['answered']['K2'][SEQ]['results'].update(
            C2=answer('unresolved', reason='ADMISSION_EXCLUDED_RECORDS')), f['answered']['T'][SEQ]['results'].update(
            C2=answer('unresolved', reason='ADMISSION_EXCLUDED_RECORDS'))))
        r = ruled['rule_3_4_stated_classified']
        self.assertEqual(r['more_decided_sub_counts']['to_other_undecided'], 1)
        self.assertEqual(r['to_other_undecided_breakdown'],
                         {'possible/None -> unresolved/ADMISSION_EXCLUDED_RECORDS; T unresolved/ADMISSION_EXCLUDED_RECORDS': 1})

    def test_3_5_a_coverage_lost_row_t_disagrees_with_fails(self):
        ruled, _ = self.rules(lambda f: f['answered']['T'][SEQ]['results'].update(C1=answer('none', complete=True)))
        r = ruled['rule_3_5_changes_borne_out_by_T']
        self.assertEqual((r['coverage_lost_T_differs'], r['met']), (1, False))

    def test_3_5_a_change_not_borne_out_fails(self):
        ruled, _ = self.rules(lambda f: f['answered']['T'][SEQ]['results'].update(C2=answer('none', complete=True)))
        r = ruled['rule_3_5_changes_borne_out_by_T']
        self.assertEqual((r['not_borne_out'], r['met']), (1, False))

    def test_3_6_mentions_can_fail(self):
        ruled, _ = self.rules(lambda f: f['mentions']['K2'].update({('C1', 'm0'): (0, 11)}))
        self.assertEqual(ruled['rule_3_6_mention_level']['K2_outside_K'], 1)
        self.assertFalse(ruled['rule_3_6_mention_level']['met'])
        ruled, _ = self.rules(lambda f: f['mentions']['T'].update({('C1', 'm0'): (5, 5)}))
        self.assertEqual((ruled['rule_3_6_mention_level']['T_disjoint_K2'], ruled['rule_3_6_mention_level']['met']), (1, False))

    def test_3_7_unequal_patient_sets_fail(self):
        def change(f):
            del f['answered']['K2'][SEQ]['results']['C2']
        ruled, _ = self.rules(change)
        self.assertEqual((ruled['rule_3_7_equal_patient_sets']['mismatches'], ruled['rule_3_7_equal_patient_sets']['met']), (1, False))


class MentionLevelTests(unittest.TestCase):
    def test_k2_inside_k(self):
        k = {('C1', 'm0'): (0, 10), ('C1', 'm1'): (0, 10), ('C1', 'm2'): (3, 3)}
        k2 = {('C1', 'm0'): (2, 2), ('C1', 'm1'): (0, 10), ('C1', 'm2'): (2, 3)}
        counts, bad = em.inside_k(k, k2)
        self.assertEqual(counts, {'K2_narrower_than_K': 1, 'K2_equal_K': 1, 'K2_outside_K': 1})
        self.assertEqual([b['event_id'] for b in bad], ['m2'])


class V2TinyTests(unittest.TestCase):
    def patient(self, events):
        return {'patient_id': 'P1', 'events': [{'event_id': f'e{i}', 'evidence': {}, **e} for i, e in enumerate(events)]}

    def test_every_shape_is_nested_and_strictly_narrower(self):
        before = self.patient([{'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]}])
        seen = set()
        for k in range(200):
            shaped, shapes = em.v2_tiny(before, before, random.Random(k), share=1.0)
            lo, hi = shaped['events'][0]['start']
            self.assertTrue(1 <= lo <= hi <= 8 and [lo, hi] != [1, 8])
            shape = next(s for s in ('pin', 'upper', 'lower') if shapes[s])
            seen.add(shape)
            self.assertEqual(shapes['ends_before_letter'], int(hi < 8))
            if shape == 'upper':
                self.assertEqual(lo, 1)
                self.assertLess(hi, 8)
            if shape == 'lower':
                self.assertEqual(hi, 8)
                self.assertGreater(lo, 1)
            if shape == 'pin':
                self.assertEqual(lo, hi)
        self.assertEqual(seen, {'pin', 'upper', 'lower'})

    def test_linked_one_day_and_coded_events_are_left_alone(self):
        before = self.patient([{'kind': 'condition', 'source': 'ehr', 'concepts': ['x'], 'start': [3, 3]},
                               {'kind': 'mention', 'source': 'letters', 'concepts': ['x'], 'start': [1, 8]},
                               {'kind': 'mention', 'source': 'letters', 'concepts': ['y'], 'start': [4, 4]}])
        linked = e3d.link_tiny(before)
        self.assertEqual(linked['events'][1]['start'], [3, 3])
        shaped, shapes = em.v2_tiny(linked, before, random.Random(1), share=1.0)
        self.assertEqual([e['start'] for e in shaped['events']], [[3, 3], [3, 3], [4, 4]])
        self.assertEqual(sum(shapes.values()), 0)
        _, none = em.v2_tiny(before, before, random.Random(1), share=0.0)
        self.assertEqual(sum(none.values()), 0)

    def test_the_floor_counts_only_a_shaped_mention_in_the_patient_as_checked(self):
        """cp1 R2: a decided check counts only if a shaped mention is among the checked patient's events; a coded-only check
        (its patient has no mention), an undecided result and a whole-source check never count."""
        em.V2_DECIDED.clear()
        em.V2_SHAPED_IDS.clear()
        em.V2_SHAPED_IDS['P1'] = {'m1'}
        q = {'steps': [{'id': 'S', 'concept': 'x'}]}
        seen = {'patient_id': 'P1', 'events': [{'id': 'm1', 'concepts': ['x', 'top']}, {'id': 'c1', 'concepts': ['x']}]}
        coded = {'patient_id': 'P1', 'events': [{'id': 'c1', 'concepts': ['x']}]}
        other = {'patient_id': 'P1', 'events': [{'id': 'm1', 'concepts': ['y']}]}
        with mock.patch.object(em.d52, 'check', lambda *a, **k: []), em.v2_harness():
            for p in (seen, coded, other):
                em.d52.check({'status': 'exact'}, q, p, None, None, None, None)
            em.d52.check({'status': 'unresolved'}, q, seen, None, None, None, None)
            em.d52.check({'status': 'none'}, q, seen, None, None, None, None, whole=True)
            em.d52.check({'status': 'none'}, q, {'patient_id': 'P2', 'events': seen['events']}, None, None, None, None)
        self.assertEqual(em.V2_DECIDED['checks'], 2)
        self.assertEqual(em.V2_DECIDED['checks_shaped_concept_is_a_step'], 1)
        self.assertEqual(em.V2_DECIDED['checks_of_a_shaped_patient_visible_or_not'], 3)
        em.V2_SHAPED_IDS.clear()
        em.V2_DECIDED.clear()

    @unittest.skipUnless(have_duckdb(), 'DuckDB is not available')
    def test_the_harness_runs_on_v2_shaped_patients_and_can_fail(self):
        em.V2_SHAPED.clear()
        em.V2_SHAPED_IDS.clear()
        em.V2_DECIDED.clear()
        with em.v2_harness():
            fails, mismatches, cases, _mix, _shapes, simplified = em.d52.run_snapshot(Path(tempfile.mkdtemp()), 'e0d-test', 0,
                                                                                       patients=16, requests=6)
        self.assertEqual((fails, mismatches, simplified), ([], [], []))
        self.assertGreater(cases, 0)
        shapes, patients = em.v2_shape_counts()
        self.assertGreater(patients, 0)
        self.assertGreater(sum(shapes[s] for s in ('pin', 'upper', 'lower')), 0)
        self.assertGreater(em.V2_DECIDED['checks'], 0)
        self.assertLessEqual(em.V2_DECIDED['checks_shaped_concept_is_a_step'], em.V2_DECIDED['checks'])
        self.assertLess(em.V2_DECIDED['checks'], em.V2_DECIDED['checks_of_a_shaped_patient_visible_or_not'])  # coded-only drops
        import index_hull
        with em.v2_harness():
            broken = em.d52.run_snapshot(Path(tempfile.mkdtemp()), 'e0d-test', 0, patients=30, requests=20, defect='hull_from_hi')
        self.assertTrue(broken[0] or broken[1])
        self.assertIsNone(index_hull._DEFECT)
        self.assertIs(em.d52.tiny_patient.__module__, 'd52_measure')          # the harness is restored


class LatencyRuleTests(unittest.TestCase):
    """Rules 6 and 7's verdicts, each bar shown able to fail on planted figures."""

    def child(self, ready, rss, sid='s', prefill=0.01):
        return {'ready_s': ready, 'peak_rss_mib': rss, 'built_s': ready - 0.1, 'prefill_s': prefill, 'prefill_error': None,
                'snapshot_id': sid, 'wall_s': ready + 0.1}

    def startup(self, a, b, expected=None):
        with mock.patch.object(em, 'startup_child', lambda rule, tmp: b if rule else a):
            return em.startup_rule(2, Path(tempfile.gettempdir()), expected or {'A': 'K', 'B': 'K2'})

    def test_6a_bars(self):
        ok = self.startup(self.child(1.0, 150, 'K'), self.child(6.0, 230, 'K2'))
        self.assertTrue(ok['met'])
        self.assertTrue(ok['sides_built_the_expected_stores'])
        self.assertEqual(ok['order'], ['AB', 'BA'])
        self.assertFalse(self.startup(self.child(1.0, 150, 'K'), self.child(10.5, 230, 'K2'))['met'])     # time to ready
        self.assertFalse(self.startup(self.child(1.0, 200, 'K'), self.child(6.0, 261, 'K2'))['met'])      # absolute RSS
        self.assertFalse(self.startup(self.child(1.0, 140, 'K'), self.child(6.0, 230, 'K2'))['met'])      # ratio 1.64
        # cp1 S1: a patch that did not take (both sides build K) passes every bar trivially, and must fail.
        same = self.startup(self.child(1.0, 150, 'K'), self.child(1.0, 150, 'K'))
        self.assertFalse(same['met'])
        self.assertFalse(same['sides_built_the_expected_stores'])
        self.assertFalse(self.startup(self.child(1.0, 150, 'K'), self.child(6.0, 230, 'other'))['met'])   # B is not K2
        self.assertFalse(self.startup(self.child(1.0, 150, 'other'), self.child(6.0, 230, 'K2'))['met'])  # A is not K

    @unittest.skipUnless(have_duckdb(), 'DuckDB is not available')
    def test_6b_prefill_ratio(self):
        def timed(ratio):
            def build(cohort, root, rule, timer=None):
                return 1.0, 0.010 * (ratio if rule else 1.0), {'k': [1]}, 'id'
            return build
        with mock.patch.object(em, 'timed_build', timed(1.1)):
            self.assertTrue(em.warm_rule({}, 2, Path(tempfile.gettempdir()))['met'])
        with mock.patch.object(em, 'timed_build', timed(1.4)):
            self.assertFalse(em.warm_rule({}, 2, Path(tempfile.gettempdir()))['met'])

    def test_7_verdict(self):
        stated, coded = em.STATED[0], em.CODED[0]
        seconds = {stated: {'A': 0.1, 'B': 0.1}, coded: {'A': 0.1, 'B': 0.1}}
        sensitive = {'K': {('sweep: x | stated findings', 'C1')}, 'K2': set()}
        self.assertTrue(em.match_verdict(seconds, sensitive, 10, True)['met'])
        self.assertFalse(em.match_verdict(seconds, {'K': set(), 'K2': {('sweep: x | stated findings', 'C1')}}, 10, True)['met'])
        both = {('tree | stated findings', 'C1')}
        self.assertFalse(em.match_verdict(seconds, {'K': both, 'K2': both}, 10, True)['met'])               # a page template
        self.assertFalse(em.match_verdict({stated: {'A': 0.1, 'B': 0.13}, coded: {'A': 0.1, 'B': 0.1}}, sensitive, 10, True)['met'])
        self.assertFalse(em.match_verdict({stated: {'A': 0.1, 'B': 1.1}, coded: {'A': 1.0, 'B': 1.1}}, sensitive, 10, True)['met'])
        self.assertFalse(em.match_verdict(seconds, sensitive, 10, False)['met'])

    @unittest.skipUnless(have_duckdb(), 'DuckDB is not available')
    def test_the_startup_child_starts_the_served_store(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = em.startup_child(None, tmp)
        self.assertGreater(out['ready_s'], 0)
        self.assertGreater(out['peak_rss_mib'], 0)
        self.assertEqual(len(out['snapshot_id']), 64)
        self.assertIsNone(out['prefill_error'])


class RegenerationTests(unittest.TestCase):
    def test_e3d_comparison_ignores_only_the_named_fields(self):
        old = {'a': 1, 'artifacts': {'x': '1'}, 'result_sha256': 'a', 'timings_seconds': {'w': 1},
               'ruled': {'rule_3_1_requests_identical': {'base': 'b1', 'met': True}}}
        new = copy.deepcopy(old)
        new.update(artifacts={'x': '2'}, result_sha256='b', timings_seconds={'w': 2})
        new['ruled']['rule_3_1_requests_identical']['base'] = 'b2'
        self.assertTrue(em.regeneration_equal(old, new, 'e3d-census')[0])
        self.assertFalse(em.regeneration_equal(old, new, 'e3d-arms')[0])                # the base is excused for the census only
        new['a'] = 2
        equal, diff = em.regeneration_equal(old, new, 'e3d-census')
        self.assertEqual((equal, diff), (False, ['/a']))

    def test_e0c_comparison_needs_the_digest_equal(self):
        old = {'a': 1, 'artifacts': {'x': '1'}, 'result_sha256': 'a'}
        self.assertTrue(em.regeneration_equal(old, {**old, 'artifacts': {'x': '2'}}, 'e0c-arms')[0])
        self.assertFalse(em.regeneration_equal(old, {**old, 'result_sha256': 'b'}, 'e0c-arms')[0])
        self.assertFalse(em.regeneration_equal(old, {**old, 'a': 2}, 'e0c-arms')[0])

    def test_the_regenerated_reports_are_named_and_their_commands_name_no_seed(self):
        self.assertEqual(set(em.REGENERATED), {'e3d-arms', 'e3d-census', 'e3d-worlds', 'e3d-defects', 'e0c-soundness', 'e0c-defects',
                                               'e0c-arms'})
        for name, (tool, argv, path) in em.REGENERATED.items():
            self.assertNotIn('.json', name)
            self.assertTrue((ROOT / tool).is_file() and (ROOT / path).is_file(), name)
            self.assertFalse([a for a in argv if re.fullmatch(r'\d{4,}.*', a)], name)
            self.assertNotIn('--seeds', argv)
            self.assertNotIn('--seed', argv)
        self.assertFalse(set(em.FROZEN) & {v[2] for v in em.REGENERATED.values()})

    def test_regenerate_compares_and_can_fail_without_running_anything(self):
        """Run in a scratch root holding copies of the seven committed reports; the mocked tool rewrites its report (as the real
        one would), writes nothing, or exits 1 (cp1 R1: the last two must fail even though the committed copy is unchanged)."""
        calls, mode = [], {'write': True, 'wrong_code': False}
        order = [path for _, _, path in em.REGENERATED.values()]          # `regenerate` runs them in this order
        names = list(em.REGENERATED)
        committed = {path: (ROOT / path).read_text(encoding='utf-8') for path in order}

        def run(argv, cwd=None, **kw):
            path = order[len(calls) % len(order)]
            calls.append(argv)
            self.assertFalse((Path(cwd) / path).exists(), 'the committed copy is moved aside before the tool runs')
            if mode['write']:
                (Path(cwd) / path).write_text(committed[path], encoding='utf-8')
            expected = em.EXPECTED_EXIT.get(names[(len(calls) - 1) % len(order)], 0)
            return subprocess.CompletedProcess(argv, (1 - expected) if mode['wrong_code'] else expected)
        current = lambda path, base: json.loads(committed[path])  # noqa: E731
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(em.subprocess, 'run', run), \
                mock.patch.object(em, 'committed_report', current), mock.patch.object(em.e3, 'merge_base', lambda: ('b' * 40, None)), \
                mock.patch.object(em, 'artifacts', lambda: {}), mock.patch('sys.stderr', io.StringIO()):
            root = Path(tmp) / 'root'
            for path, text in committed.items():
                (root / path).parent.mkdir(parents=True, exist_ok=True)
                (root / path).write_text(text, encoding='utf-8')
            out = Path(tmp) / 'regen.json'
            with mock.patch.object(em, 'ROOT', root):
                self.assertEqual(em.regenerate(argparse.Namespace(node='node', output=str(out))), 0)
                report = json.loads(out.read_text(encoding='utf-8'))
                self.assertTrue(report['met'])
                self.assertTrue(all(v['report_written'] and v['met'] for v in report['reports'].values()))
                self.assertEqual(set(report['reports']), set(em.REGENERATED))
                self.assertEqual(report['result_sha256'], em.result_digest(report))
                self.assertFalse(list(root.rglob('*.before-regenerate')))

                def changed(path, base):
                    r = current(path, base)
                    r['met'] = not r.get('met')
                    return r
                with mock.patch.object(em, 'committed_report', changed):
                    self.assertEqual(em.regenerate(argparse.Namespace(node='node', output=str(out))), 1)
                self.assertFalse(json.loads(out.read_text(encoding='utf-8'))['met'])
                # A tool that writes nothing: the committed copy is put back, and the rule fails.
                mode.update(write=False, wrong_code=False)
                self.assertEqual(em.regenerate(argparse.Namespace(node='node', output=str(out))), 1)
                silent = json.loads(out.read_text(encoding='utf-8'))
                self.assertFalse(silent['met'])
                self.assertTrue(all(not v['report_written'] and not v['met'] for v in silent['reports'].values()))
                self.assertEqual({p: (root / p).read_text(encoding='utf-8') for p in committed}, committed)
                self.assertFalse(list(root.rglob('*.before-regenerate')))
                # A tool that exits other than its success status (1 where 0 is success; 0 for E0c's defects, whose success is 1),
                # even having written an equal report: the rule fails.
                mode.update(write=True, wrong_code=True)
                self.assertEqual(em.regenerate(argparse.Namespace(node='node', output=str(out))), 1)
                crashed = json.loads(out.read_text(encoding='utf-8'))
                self.assertFalse(crashed['met'])
                self.assertTrue(all(v['results_equal'] and not v['met'] for v in crashed['reports'].values()))
        self.assertEqual(len(calls), 4 * len(em.REGENERATED))
        self.assertTrue(all(c[1] in ('tools/e3d_measure.py', 'tools/e0c_measure.py') for c in calls))
        import check_report_provenance as gate
        self.assertEqual(gate.artifact_maps(report, [])[:0], [])
        self.assertFalse([k for k in report['reports'] if gate.repository_path(k)])     # keys are names, never paths


    def test_e0c_defects_cli_exits_1_on_success_as_expected_exit_says(self):
        """cp1 R3: E0c's CLI returns `defects`' report dict from `main`, so it exits 1 on success; every other regenerated command
        exits 0. Shown on E0c's unchanged `main` with the commands stubbed to return what the real ones return."""
        code = ('import sys\nsys.path[:0] = [sys.argv[1] + "/tools", sys.argv[1]]\nimport e0c_measure as m\n'
                'm.defects = lambda args: {"met": True}\nm.soundness = lambda args: None\nm.arms = lambda args: {"met": True}\n'
                'sys.exit(m.main([sys.argv[2], "--ruled", "--output", "/dev/null"]))\n')
        for name in ('e0c-defects', 'e0c-soundness', 'e0c-arms'):
            command = em.REGENERATED[name][1][0]
            done = subprocess.run([sys.executable, '-c', code, str(ROOT), command], capture_output=True, text=True)
            self.assertEqual(done.returncode, em.EXPECTED_EXIT.get(name, 0), name)
        self.assertEqual(em.EXPECTED_EXIT, {'e0c-defects': 1})


@unittest.skipUnless(have_duckdb() and e3d.SERVED.is_file(), 'needs DuckDB and the generated page cohort')
class GoldLayerIdentityTests(unittest.TestCase):
    def test_k2_is_the_gold_layer_chain(self):
        """E0c's GTK2 arm (gold layer, v2, linked) and the served K2 (own annotations, v2, linked) hold the same events and starts
        on the page cohort, built exactly as the tool's rule 1(c) builds them (moved from test_store_served.py: a page-directory
        test may not import the layer, patterns/test_mention_layer.py; the tool reaches it through e3d_measure)."""
        cohort = json.loads(e3d.SERVED.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            k2 = e3d.store_served.build(cohort, Path(tmp) / 'k2', 'linked_v1', time='normalised_v2')
            gtk2 = e3d.store_served.build(e3d.em1.ml.with_layer(cohort, e3d.em1.gl.gold_layer(cohort)), Path(tmp) / 'gtk2',
                                          'linked_v1', time='normalised_v2')
            starts = e3d.all_starts(k2)
            self.assertTrue(starts)
            self.assertEqual(starts, e3d.all_starts(gtk2))


class ImportAndStructureTests(unittest.TestCase):
    SERVED_MODULES = {'store_trajectory', 'server', 'store_query', 'index_hull', 'index_simplify', 'index_anchor_reference'}

    def test_it_imports_only_e3d_measure_and_the_standard_library(self):
        tree = ast.parse((ROOT / 'tools/e0d_measure.py').read_text(encoding='utf-8'))
        top, inner = set(), set()
        for node in tree.body:
            if isinstance(node, ast.Import):
                top |= {a.name.split('.')[0] for a in node.names}
            elif isinstance(node, ast.ImportFrom) and node.module != '__future__':
                top.add(node.module.split('.')[0])
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef,)):
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Import):
                        inner |= {a.name.split('.')[0] for a in sub.names}
                    elif isinstance(sub, ast.ImportFrom):
                        inner.add(sub.module.split('.')[0])
        repository = {n for n in top | inner if (ROOT / 'tools' / f'{n}.py').is_file() or (ROOT / 'demos/mockups' / f'{n}.py').is_file()
                      or (ROOT / n).is_dir()}
        self.assertEqual(repository - self.SERVED_MODULES, {'e3d_measure'})
        self.assertTrue(top - {'e3d_measure'} <= set(sys.stdlib_module_names), top)
        self.assertFalse(inner & {'mention_link', 'mention_layer', 'synthetic_mentions', 'synthetic_mentions2', 'mention_time2',
                                  'e0c_measure', 'e5_measure', 'e0_measure', 'e1_measure', 'e3_measure', 'd52_measure', 'patterns'})

    def test_no_module_imports_this_tool(self):
        self.assertEqual(e3d.importers_of(('e0d_measure',), {'tools/e0d_measure.py'}), [])

    def test_every_output_path_is_allowed_and_every_command_has_its_report(self):
        for path in (*em.REPORTS.values(), *(v[2] for v in em.REGENERATED.values())):
            self.assertIn(path, em.ALLOWED_CHANGES)
        self.assertEqual(set(em.COMMANDS) - {'ruled', 'same', 'structure'}, set(em.REPORTS))
        for f in em.UNTOUCHED:
            self.assertNotIn(f, em.ALLOWED_CHANGES)

    def test_the_artifacts_bind_e0cs_set_and_the_served_path(self):
        import e0c_measure as e0c
        self.assertTrue(set(e0c.ARTIFACTS) <= set(em.ARTIFACTS), sorted(set(e0c.ARTIFACTS) - set(em.ARTIFACTS)))
        for f in em.ARTIFACTS:
            self.assertTrue((ROOT / f).is_file(), f)
        for needed in ('tools/e0d_measure.py', 'demos/mockups/store_served.py', 'demos/mockups/store_trajectory.py',
                       'patterns/data/mention_time2/LICENSE-CLDR', 'patterns/mention_time2.py', 'patterns/synthetic_mentions2.py'):
            self.assertIn(needed, em.ARTIFACTS)
        import check_report_provenance as gate
        self.assertTrue(all(gate.repository_path(f) for f in em.ARTIFACTS))       # the gate reads every binding (#219)

    def test_d50cs_files_are_allowed(self):
        # D50c rides as the PR's first two commits; rule 12 compares with main's merge base, so its files are allowed.
        for f in ('demos/mockups/match_worker.py', 'demos/mockups/server.py', 'demos/mockups/test_server_access.py',
                  'demos/mockups/README.md', 'deploy/ids3/ptm/dev/README.md', 'deploy/ids3/ptm/dev/app.yaml',
                  'docs/decisions/engine-increment-log.md'):
            self.assertIn(f, em.ALLOWED_CHANGES)
            self.assertNotIn(f, em.UNTOUCHED)

    def test_the_five_frozen_reports_are_historical(self):
        import check_report_provenance as gate
        for f in em.FROZEN:
            self.assertIn(f, gate.HISTORICAL)
        for _tool, _argv, path in em.REGENERATED.values():
            self.assertNotIn(path, gate.HISTORICAL)

    def test_the_structure_report(self):
        base, reason = em.e3.merge_base()
        if base is None:
            self.skipTest(reason)
        got = em.structure_report(base)
        if 'skipped' in got:
            self.skipTest(got['skipped'])
        self.assertTrue(got['met'], json.dumps(got, indent=1))
        with mock.patch.object(em.e3, 'changed_since', lambda b: ['demos/mockups/store_parity.py', 'tools/e0d_measure.py']):
            bad = em.structure_report(base)
        self.assertFalse(bad['met'])
        self.assertEqual((bad['outside_allowed'], bad['untouched_files_changed']),
                         (['demos/mockups/store_parity.py'], ['demos/mockups/store_parity.py']))
        with mock.patch.object(em.e3, 'changed_since', lambda b: ['demos/mockups/trajectory/index.html', 'tools/e0d_measure.py']):
            self.assertEqual(em.structure_report(base)['outside_allowed'], ['demos/mockups/trajectory/index.html'])
        with mock.patch.object(em, 'normaliser_digests_at', lambda b: {'patterns/mention_time2.py': '0' * 64}):
            self.assertFalse(em.structure_report(base)['met'])
        with mock.patch.object(em.e3d, 'importers_of', lambda names, allowed=(), root=ROOT: ['tools/x.py']):
            self.assertFalse(em.structure_report(base)['met'])
        with mock.patch.object(em.e3, 'merge_base', lambda: (None, 'origin/main is not available in this clone')):
            self.assertEqual(em.structure_report()['met'], False)

    def test_the_workflows(self):
        image = (ROOT / '.github/workflows/mockups-image.yml').read_text(encoding='utf-8')
        start = image.index("# E0d rule 8")
        step = image[start:image.index('docker exec "$name" env', start)]
        self.assertNotIn('|| true', step)
        for needed in ('e3d_requests.cjs', '--set templates', 'verification/e0d-fidelity-report.json', 'k2_snapshot_id',
                       "mention_time", 'match_worker', 'VmPeak', 'VmHWM', 'built_s', 'VmPeak or VmHWM not read'):
            self.assertIn(needed, step)
        store = (ROOT / '.github/workflows/execution-store.yml').read_text(encoding='utf-8')
        self.assertGreater(store.index('tools.test_e0d_measure'), store.index('Generate the synthetic cohort the server serves'))


@unittest.skipUnless(have_duckdb() and have_node() and e3d.SERVED.is_file(), 'needs DuckDB, node and the generated page cohort')
class ArmsOnThePageCohortTests(unittest.TestCase):
    """One `arms_seed` on the page's cohort (development data), then rules 1 and 4 shown able to fail on planted copies of it."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(prefix='e0d-arms-test-')
        cls.seed_run = em.arms_seed(e0.COMMITTED, NODE, cls.tmp.name)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def report(self, change=None):
        run = copy.deepcopy(self.seed_run)
        if change:
            change(run)
        return em.build_arms_report({e0.COMMITTED: run}, [e0.COMMITTED], [], [e0.COMMITTED])

    def test_the_page_cohort(self):
        r = self.report()
        sound, useful = r['ruled']['rule_1_soundness_and_identity'], r['ruled']['rule_4_usefulness_floor']
        self.assertTrue(sound['met'], json.dumps(sound))
        self.assertEqual(sound['b_mention_level']['mentions_K2_against_K']['K2_outside_K'], 0)
        self.assertGreater(sound['b_mention_level']['mentions_K2_against_K']['K2_narrower_than_K'], 0)
        self.assertFalse(useful['met'])                                       # one cohort cannot lift Sequence + Tree by 10
        self.assertLess(useful['a_exact_lift_sequence_plus_tree_K2_minus_K'], em.LIFT)
        self.assertTrue(all(useful['d_coded_only_identical'].values()))
        self.assertTrue(useful['e_refusals_as_expected'])
        self.assertEqual(useful['f_stated_not_sent_with_index'], {})
        self.assertGreater(useful['c_cohorts'][e0.COMMITTED]['v2_narrowed_mentions'], 0)
        self.assertEqual(r['result_sha256'], em.result_digest(r))
        self.assertGreater(r['reported']['blank_gain']['exact_K2_minus_K'], 0)
        self.assertNotEqual(r['per_seed'][e0.COMMITTED]['snapshots']['K'], r['per_seed'][e0.COMMITTED]['snapshots']['K2'])

    def flip(self, run, arm, frm, to, name=em.SEQUENCE):
        results = run['arms'][arm][name]['results']
        pid = next(p for p in run['arms'][arm][name]['with_candidate'] if results[p]['status'] == frm)
        results[pid] = {'status': to, **({'complete': True} if to == 'none' else {})}
        return pid

    def test_1a_a_k2_result_not_borne_out_fails(self):
        r = self.report(lambda run: self.flip(run, 'T', 'exact', 'none'))
        a = r['ruled']['rule_1_soundness_and_identity']['a_K2_sound_against_T']
        self.assertEqual((a['K2_results_not_borne_out_by_T'], a['met']), (1, False))

    def test_1b_a_k2_start_outside_k_fails(self):
        def change(run):
            run['inside_K']['K2_outside_K'] = 1
            run['containment_violations'].append({'miss': 'K2 outside K'})
        self.assertFalse(self.report(change)['ruled']['rule_1_soundness_and_identity']['b_mention_level']['met'])

    def test_1c_k2_not_gtk2_fails(self):
        self.assertFalse(self.report(lambda run: run.update(K2_equals_GTK2=False))['ruled']['rule_1_soundness_and_identity']['met'])

    def test_4b_complete_none_lost_fails_unless_it_is_coverage_lost(self):
        holder = {}

        def lose(run):
            holder['pid'] = self.flip(run, 'K2', 'none', 'not_comparable')
        b = self.report(lose)['ruled']['rule_4_usefulness_floor']['b_per_template'][em.SEQUENCE]
        self.assertFalse(b['K2_complete_none_plus_coverage_lost_at_least_K_complete_none'])

        def lost(run):
            pid = self.flip(run, 'K2', 'none', 'not_comparable')
            run['coverage_lost'][em.SEQUENCE] = [pid]
        b = self.report(lost)['ruled']['rule_4_usefulness_floor']['b_per_template'][em.SEQUENCE]
        self.assertTrue(b['K2_complete_none_plus_coverage_lost_at_least_K_complete_none'])
        self.assertFalse(self.report(lambda run: self.flip(run, 'K2', 'exact', 'possible'))[
            'ruled']['rule_4_usefulness_floor']['b_per_template'][em.SEQUENCE]['K2_exact_at_least_K'])

    def test_4b_to_4f_each_can_fail(self):
        for change in (lambda run: run.update(coverage_tables_identical=False),
                       lambda run: run['v2'].update(narrowed=0),
                       lambda run: run['arms']['K2'][em.CODED[0]].update(digest='x'),
                       lambda run: run.update(refusals={}),
                       lambda run: run['anchor_modes'].update({em.SEQUENCE: 'point'})):
            useful = self.report(change)['ruled']['rule_4_usefulness_floor']
            useful_ok = copy.deepcopy(useful)
            self.assertFalse(useful['met'])
            self.assertIsNotNone(useful_ok)
        with mock.patch.object(em, 'LIFT', -100):                              # with the lift bar out of the way the cohort meets 4
            self.assertTrue(self.report()['ruled']['rule_4_usefulness_floor']['met'])
            for change in (lambda run: run.update(coverage_tables_identical=False), lambda run: run['v2'].update(narrowed=0),
                           lambda run: run['arms']['K2'][em.CODED[0]].update(digest='x'), lambda run: run.update(refusals={}),
                           lambda run: run['anchor_modes'].update({em.SEQUENCE: 'point'})):
                self.assertFalse(self.report(change)['ruled']['rule_4_usefulness_floor']['met'])

    def test_the_runner_keeps_what_match_arm_drops_and_agrees_with_it(self):
        cohort_path = Path(self.tmp.name) / f'cohort-{e0.COMMITTED}.json'
        cohort = json.loads(cohort_path.read_text(encoding='utf-8'))
        cases = [c for c in e3d.requests_of(cohort_path, NODE)['cases'] if c['name'] in em.STATED]
        snapshot = em.store_served.build(cohort, Path(self.tmp.name) / 'runner-k2', em.LINK, time=em.TIME)
        extras = {}
        mine = em.match_arm2(snapshot, cohort, cases, extras=extras)
        theirs = em.e5.match_arm(snapshot, cohort, cases)
        for name in mine:
            for key in ('results', 'digest', 'with_candidate'):
                self.assertEqual(mine[name][key], theirs[name][key])
        uncovered = [r['uncovered'] for x in extras.values() for r in x['results'].values() if r['view']['status'] == 'not_comparable']
        self.assertTrue(uncovered and all(u for u in uncovered))               # every not_comparable result names its uncovered steps
        self.assertEqual(em.run_cases2(snapshot, cohort, cases)[em.SEQUENCE], extras[em.SEQUENCE])


@unittest.skipUnless(have_duckdb() and have_node() and e3d.SERVED.is_file(), 'needs DuckDB, node and the generated page cohort')
class FidelityTests(unittest.TestCase):
    """Rule 5 on the page's cohort with the census set cut to two requests (F2's comparison is E3d's, tested there); F4 is the rule's
    own demonstration that it can fail."""

    def test_fidelity_on_a_small_request_set(self):
        real = e3d.requests_of

        def fewer(path, node, which='templates', root=None):
            got = real(path, node, which) if root is None else real(path, node, which, root)
            if which == 'census':
                got = {**got, 'cases': [c for c in got['cases'] if c['name'].startswith(('tree |', 'graph |'))][:3]}
            return got
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(e3d, 'requests_of', fewer), mock.patch('sys.stderr', io.StringIO()):
            out = Path(tmp) / 'fidelity.json'
            code = em.main(['fidelity', '--node', NODE, '--output', str(out)])
            report = json.loads(out.read_text(encoding='utf-8'))
        r = report['ruled']
        self.assertEqual(code, 0, json.dumps(r, indent=1)[:3000])
        self.assertEqual(r['F1_served_snapshot_is_K2']['served_snapshot_id'], report['k2_snapshot_id'])
        self.assertTrue(r['F1_served_snapshot_is_K2']['served_events_equal_GTK2'])
        # W4, option (b′): F3 holds by the fresh K's identity with E3d's builder artifacts, which a builder edit does not move
        self.assertTrue(r['F3_the_off_switches']['met'])
        self.assertEqual(r['F3_the_off_switches']['store_served_linked_v1_with_e3d_builder'], em.e3d_recorded_k())
        self.assertEqual(r['F3_the_off_switches']['e3d_builder_artifacts'], em.E3D_BUILDER)
        self.assertTrue(all(v for k, v in r['F4_shown_able_to_fail'].items() if k != 'patients_differing_when_off'))
        self.assertEqual(report['result_sha256'], em.result_digest(report))



@unittest.skipUnless(have_duckdb() and e3d.SERVED.is_file(), 'needs DuckDB and the generated page cohort')
class FidelityF3BuilderTests(unittest.TestCase):
    """W4, option (b′) of F3 (plan 3.2): on the page's cohort built by an edited builder (W4 edits `execution_store.py`, so every
    snapshot id moves with the same tables), F3 recomputed with E3d's builder artifacts still finds E3d's recorded K; recomputed
    with the branch's own artifacts (the planted miss) it does not."""

    def test_f3_finds_e3ds_k_through_e3ds_builder_and_misses_it_through_the_branchs_own(self):
        cohort = json.loads(em.SERVED.read_text(encoding='utf-8'))
        recorded = em.e3d_recorded_k()
        self.assertIsNotNone(recorded)
        self.assertEqual(em.es.builder_artifacts().keys(), em.E3D_BUILDER.keys())
        edited = {**em.E3D_BUILDER, 'patterns/execution_store.py': '0' * 64}      # the builder's source as an edit leaves it
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(em.es, 'builder_artifacts', lambda: dict(edited)):
            tmp = Path(tmp)
            k = em.store_served.build(cohort, tmp / 'k', em.LINK)
            p = em.store_served.build(cohort, tmp / 'p', None)
            gk, provenance, _ = em.e3.linked_patients(cohort, None, em.e3.D30)
            provenance = {**provenance, 'labels': {**provenance['labels'], em.store_served.LABEL: em.LINK}}
            gk_path = em.e3.build_from(cohort, tmp / 'gk', gk, provenance)
            parity_id = Path(em.store_parity.build(cohort, tmp / 'parity')).name
            self.assertNotEqual(Path(k).name, recorded, 'the edited builder renamed K')
            f3 = em.f3_of(k, gk_path, p, parity_id, recorded)
            self.assertTrue(f3['met'], f3)
            self.assertEqual(f3['store_served_linked_v1_with_e3d_builder'], recorded)
            planted = em.f3_of(k, gk_path, p, parity_id, recorded, builder=edited)      # the branch's own artifacts
            self.assertFalse(planted['met'])
            self.assertEqual(planted['store_served_linked_v1_with_e3d_builder'], Path(k).name)
            self.assertFalse(em.f3_of(k, gk_path, p, parity_id, None)['met'])          # no E3d record: never met
            self.assertFalse(em.f3_of(k, gk_path, k, parity_id, recorded)['met'])      # the no-link build is not store_parity's


if __name__ == '__main__':
    unittest.main()
