"""Tests for tools/d61_arms.py: the rules 5 to 8 evaluators, on scripted fakes, and one run on a development seed."""
from __future__ import annotations

import ast
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import d61_arms as a  # noqa: E402

NODE = Path.home() / 'ptm-local/bin/node'


def spec(steps=('A', 'B', 'C'), anchor=False, conditions=None):
    q = {'scope': 'any', 'relations': [], 'relaxations': [], 'budget': '0',
         'steps': [{'id': s, 'concept': s.lower(), 'occurrence': 'any'} for s in steps]}
    if anchor:
        q['steps'] += [{'id': '@s', 'concept': 'z', 'occurrence': 'first'}, {'id': 'P', 'concept': 'z', 'occurrence': 'first'}]
    out = {'query': q, 'windows': {'p': {'start': 0, 'end': 10}, 'q': {'start': 0, 'end': 10}}}
    if anchor:
        out['index'] = {'start': {'step': '@s', 'offset': 0}, 'end': None}
    if conditions:
        out['conditions'] = conditions
    return out


class Fake:
    """A served store whose answer to a request is scripted from the steps the request holds: `table[frozenset(steps)][pid]`
    is a status (default `none`)."""

    class module:
        class RequestError(Exception):
            pass

    def __init__(self, table, pids=('p', 'q')):
        self.table, self.pids = table, pids

    def match(self, request, partial=False):
        steps = frozenset(s['id'] for s in request['query']['steps'] if s['id'] not in ('@s', 'P'))
        out = []
        for pid in self.pids:
            status = self.table.get(steps, {}).get(pid, 'none')
            r = {'patient_id': pid, 'status': status}
            if status == 'none':
                r['complete'] = True
            out.append(r)
        return {'results': out}


class Basics(unittest.TestCase):
    def test_the_module_imports_neither_the_code_under_test_nor_e0d(self):
        tree = ast.parse((ROOT / 'tools/d61_arms.py').read_text())
        imported = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported |= {n.name for n in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported |= {f'{node.module}.{n.name}' for n in node.names} | {node.module}
        self.assertFalse({i for i in imported if 'store_partial' in i or 'e0d_measure' in i}, imported)

    def test_claim_kind(self):
        self.assertEqual(a.claim_kind({'status': 'exact'}), 'exact')
        self.assertEqual(a.claim_kind({'status': 'none', 'complete': True}), 'complete_none')
        self.assertIsNone(a.claim_kind({'status': 'none', 'complete': False}))
        self.assertIsNone(a.claim_kind({'status': 'possible'}))
        self.assertIsNone(a.claim_kind({'status': 'not_comparable'}))

    def test_counted_steps_leave_out_hidden_and_anchor_identical_ones(self):
        self.assertEqual(a.counted_of(spec()), ['A', 'B', 'C'])
        self.assertEqual(a.counted_of(spec(anchor=True)), ['A', 'B', 'C'])      # '@s' is hidden, 'P' is anchor-identical

    def test_template_and_setting_names(self):
        self.assertEqual(a.template_of({'name': 'sequence | coded only'}), 'sequence')
        self.assertEqual(a.template_of({'name': 'tree, stated findings | stated findings'}), 'tree')
        self.assertIsNone(a.template_of({'name': 'blank | coded only'}))
        self.assertEqual(a.setting_name({'conditions': {'exclude_kinds': ['mention']}}), 'coded only')
        self.assertEqual(a.setting_name({'conditions': None}), 'stated')

    def test_windows_and_examined(self):
        main = {'results': [{'patient_id': 'p', 'status': 'none'}, {'patient_id': 'q', 'status': 'none'},
                            {'patient_id': 'r', 'status': 'exact'}], 'index': {'windows': {'p': [1, 2], 'q': None, 'r': [0, 1]}}}
        self.assertEqual(a.examined_of(main), ['p'])
        self.assertEqual(a.window_starts({}, main), {'p': 1, 'r': 0})
        plain = {'results': []}
        self.assertEqual(a.window_starts({'windows': {'p': {'start': 3, 'end': 4}, 'q': None}}, plain), {'p': 3})

    def test_scope_bound(self):
        self.assertTrue(a.scope_bound({'scope': 'after'}, 'A'))
        self.assertFalse(a.scope_bound({'scope': 'any', 'relations': []}, 'A'))
        self.assertTrue(a.scope_bound({'scope': 'any', 'relations': [{'id': 'index:scope0', 'to': 'A'}]}, 'A'))
        self.assertFalse(a.scope_bound({'scope': 'any', 'relations': [{'id': 'index:scope0', 'to': 'B'}]}, 'A'))


class Rule5(unittest.TestCase):
    def run_case(self, k2_table, t_table):
        stats, fails = a.Counter(), []
        a.arm_case(spec(('A', 'B')), Fake(k2_table), Fake(t_table), stats, fails, 'x', 'case')
        return stats, fails

    def test_an_agreeing_arm_passes_and_the_claims_are_counted(self):
        stats, fails = self.run_case({frozenset('A'): {'p': 'exact'}}, {frozenset('A'): {'p': 'exact'}})
        self.assertEqual(fails, [])
        self.assertEqual(stats['stated: exact'], 1)           # p's A
        self.assertEqual(stats['stated: complete_none'], 3)   # p's B, q's A and B

    def test_a_k2_exact_that_t_does_not_bear_out_is_caught(self):
        stats, fails = self.run_case({frozenset('A'): {'p': 'exact'}}, {frozenset('A'): {'p': 'none'}})
        self.assertEqual(len(fails), 1)
        self.assertEqual((fails[0]['patient'], fails[0]['steps']), ('p', ['A']))

    def test_a_complete_none_that_t_finds_is_caught(self):
        _, fails = self.run_case({}, {frozenset('B'): {'q': 'exact'}})
        self.assertEqual([(f['patient'], f['steps']) for f in fails], [('q', ['B'])])

    def test_a_k2_possible_claims_nothing(self):
        stats, fails = self.run_case({frozenset('A'): {'p': 'possible'}}, {frozenset('A'): {'p': 'none'}})
        self.assertEqual(fails, [])

    def test_sets_the_lattice_does_not_ask_are_counted_apart(self):
        stats = a.Counter()
        a.arm_case(spec(('A', 'B', 'C')), Fake({frozenset('A'): {'p': 'exact'}, frozenset('B'): {'p': 'exact'}}),
                   Fake({frozenset('A'): {'p': 'exact'}, frozenset('B'): {'p': 'exact'}}), stats, [], 'x', 'case')
        # the lattice asks p's singles, AB (both found) and no set with C; the sets it does not ask are counted under their own key
        self.assertGreater(stats['stated: complete_none (set the lattice does not ask)'], 0)
        self.assertEqual(stats['stated: exact'], 2 + (0))      # p's A and B only: AB is none for p (a complete none counts below)
        lattice = stats['stated: exact'] + stats['stated: complete_none']
        every = lattice + stats['stated: exact (set the lattice does not ask)'] + stats['stated: complete_none (set the lattice does not ask)']
        self.assertGreater(every, lattice)


    def test_a_disagreement_on_a_set_the_lattice_does_not_ask_is_reported_not_counted(self):
        stats, fails, outside = a.Counter(), [], []
        a.arm_case(spec(('A', 'B', 'C')), Fake({frozenset('A'): {'p': 'exact'}}), Fake({frozenset('A'): {'p': 'exact'}, frozenset('AC'): {'p': 'exact'}}),
                   stats, fails, 'x', 'case', outside)
        self.assertEqual(fails, [])
        self.assertEqual([o['steps'] for o in outside], [['A', 'C']])
        report_free = a.Counter(stats)
        self.assertGreater(report_free['stated: complete_none (set the lattice does not ask)'], 0)


class Rule6(unittest.TestCase):
    recs = {'p': {'R1': {'record_id': 'R1', 'truth_event_id': 'T1'},
                  'R2': {'record_id': 'R2', 'truth_event_id': None, 'mentions': [{'truth_event_id': 'T2'}, {}]}}}
    truth = {'p': {'T1': {'event_id': 'T1', 'concept': 'focal', 'day': 5},
                   'T2': {'event_id': 'T2', 'concept': 'gene', 'kind': 'genetic', 'gene': 'SCN1A', 'day': 9}}}
    ancestors = {'focal': ['seizure']}

    def verdict(self, eid, concept):
        return a.bound_truth('p', eid, self.recs, self.truth, self.ancestors, concept)

    def test_real_when_the_record_names_a_truth_event_of_the_concept_or_a_descendant(self):
        self.assertEqual(self.verdict('cond/R1', 'focal'), ('real', 'R1'))
        self.assertEqual(self.verdict('cond/R1', 'seizure'), ('real', 'R1'))

    def test_other_concept_and_no_truth(self):
        self.assertEqual(self.verdict('cond/R1', 'valproate')[0], 'other_concept')
        self.assertEqual(self.verdict('mention/R2#m1', 'focal')[0], 'no_truth')
        self.assertEqual(self.verdict('cond/R9', 'focal')[0], 'unknown')

    def test_a_gene_step_wants_a_genetic_event_of_its_gene(self):
        self.assertEqual(self.verdict('mention/R2#m0', 'gene:SCN1A')[0], 'real')
        self.assertEqual(self.verdict('mention/R2#m0', 'gene:CDKL5')[0], 'other_concept')

    def test_derived_points_name_their_source_or_are_skipped(self):
        self.assertEqual(self.verdict('derived-step:nth', 'focal')[0], 'derived')
        self.assertEqual(self.verdict('derived-step:nth@cond/R1', 'focal')[0], 'real')

    def test_binding_ids(self):
        self.assertEqual(a.binding_id({'A': {'id': 'e1'}}, 'A'), 'e1')
        self.assertEqual(a.binding_id({'A': 'e2'}, 'A'), 'e2')
        self.assertIsNone(a.binding_id({}, 'A'))


class Rule7(unittest.TestCase):
    def item(self, ks):
        """A fake cohort: one template request, `ks` = {pid: (archetype, k)}."""
        results = [{'patient_id': pid, 'status': 'none', 'partial': {'k': k}} for pid, (arch, k) in ks.items()]

        class Served:
            module = Fake.module

            def match(self, spec, partial=False):
                return {'results': results}
        case = {'name': 'sequence | stated findings', 'setting': 'stated findings', 'query': spec()['query'], 'windows': {},
                'conditions': None}
        return SimpleNamespace(name='fake', served=Served(), cases=[case], archetype={pid: v[0] for pid, v in ks.items()})

    def test_the_difference_of_the_means_against_the_bar(self):
        item = self.item({'d1': ('dravet', 2), 'd2': ('dravet', 1), 'o1': ('other', 0), 'o2': ('other', 1)})
        out = a.usefulness([item])
        row = out['rows']['sequence | stated']
        self.assertAlmostEqual(row['difference'], 1.0)
        self.assertTrue(row['ok'])
        self.assertEqual(out['rows_missing'], 5)             # the other five template-setting rows were never asked: a failure
        self.assertEqual(out['failure_total'], 5)

    def test_below_the_bar_fails(self):
        item = self.item({'d1': ('dravet', 1), 'o1': ('other', 1)})
        out = a.usefulness([item])
        self.assertFalse(out['rows']['sequence | stated']['ok'])


@unittest.skipUnless(NODE.exists(), 'node is not installed here')
class Integration(unittest.TestCase):
    def test_a_development_seed_through_rules_5_to_7(self):
        import d61_measure as m
        with tempfile.TemporaryDirectory(prefix='d61arms-test-') as tmp:
            items, cohorts = a.load_items(m.cohorts_of('4601'), str(NODE), 'templates', tmp)
            try:
                truth = a.truth_links(items)
                self.assertEqual(truth['failure_total'], 0)
                self.assertGreater(truth['real'], 0)
                arms = a.arms_of(items, tmp)
                self.assertEqual(arms['not_borne_out'], 0)
                self.assertGreater(arms['stated_decided'], 0)
                self.assertEqual(set(a.usefulness(items)['rows']), {f'{t} | {s}' for t in a.TEMPLATES for s in ('stated', 'coded only')})
            finally:
                cohorts.close()


if __name__ == '__main__':
    unittest.main()
