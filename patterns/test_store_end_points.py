"""Timing from an event's end, and durations, in the store (roadmap W5, Option W on W4's machinery): an end-read step
(`trajectory_graph.ended_steps`) binds only events with an end of their own. Every `Request` constructor (or
`execution_store.engine_query` for a request without conditions) compiles each end-read step's concept, and each widening on
it, to its `with-end:` name, mapped in `request.alternatives` to `Ended(base's concepts)`; the loader adds the name only to
events with an end (`with_alternative_names`); the compiled query is a `tg.CompiledQuery`, for which the engine adds no names.

- The requests (S7): each route's `Request` holds the names and `Ended` entries for an end-read step, and none without;
  `_step_concepts` maps a widening through the map (review finding 1); the loader tags only events with an end.
- The answers, on the committed cohort built by the gene wrapper: every query the engine is prepared with is a
  `CompiledQuery` exactly when it reads an end, on all five worker routes; 2 workers answer as 1, and pruning on as off; a
  widened end-read step is answered, equal to the engine tagging the events itself; the restriction moves some answer.
- Refusals: END_ON_CONDITIONED_STEP on each route that has conditions, NTH_STEP_HAS_NO_END, RESERVED_CONCEPT_PREFIX for
  `with-end:` through `store_conditions.match` on B, coded and gene and through the facade; the store reference's refusal is
  in `test_execution_store`.
- Partials (review finding 2): `store_partial.anchor_identical` never fixes an end-read step; `restrict` keeps a part's
  end-read steps restricted when it drops their end relation.
- The gate predicate (plan assumption 9): every W5 branch in the store's modules reads `ended_steps`, by an AST check.

Needs DuckDB (`patterns/requirements-store.lock.txt`); importing this module does not.
"""
import ast
import copy
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import api
from . import execution_store as es
from . import store_conditions as sc
from . import store_conditions_coded as cc
from . import store_conditions_gene as gc
from . import store_conditions_relative as rc
from . import store_partial as sp
from . import trajectory_graph as tg

ROOT = Path(__file__).resolve().parents[1]
DAY = 86_400_000_000
YEAR = 365 * DAY
GENE = {'gene': dict(gc.GENE_SPEC)}
# Medicines with stopped courses on the cohort (carbamazepine, lamotrigine, phenytoin, prednisolone), ongoing ones
# (valproate), and their classes; every one is also carried by dispensings and letter mentions.
DRUGS = ['carbamazepine', 'lamotrigine', 'phenytoin', 'prednisolone', 'valproate', 'antiseizure', 'sodium_channel_blocker']
CLASSES = ['antiseizure', 'sodium_channel_blocker']
ROUTES = ('B', 'B1.1', 'RF', 'C', 'G', 'GC', 'CNT')

_STATE = {}


def setUpModule():
    _STATE['tmp'] = tempfile.TemporaryDirectory(prefix='store-end-points-')
    tmp = Path(_STATE['tmp'].name)
    subprocess.run([sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', str(tmp / 'cohort.json')],
                   check=True, capture_output=True, cwd=ROOT)
    cohort = json.loads((tmp / 'cohort.json').read_text(encoding='utf-8'))
    ingest = gc.synthetic_ingest(cohort, series=True)
    _STATE['cohort'] = (ingest, es.open_store(es.build(ingest, tmp / 'cohort'), verify='content'))
    windows = {}
    for p in ingest['patients']:
        first = min(e['start'][0] for e in p['events'])
        windows[p['patient_id']] = {'start': first - DAY, 'end': first + 20 * YEAR}
    _STATE['windows'] = windows


def tearDownModule():
    if 'cohort' in _STATE:
        _STATE['cohort'][1].close()
    es.close_pools()
    _STATE['tmp'].cleanup()


def after(rid, a, b, lo=None, hi=None, fp=None, tp=None):
    r = {'id': rid, 'kind': 'after', 'from': a, 'to': b}
    r.update({k: v for k, v in (('min', lo), ('max', hi), ('from_point', fp), ('to_point', tp)) if v is not None})
    return r


def request(rng, route):
    """(query, conditions): an end-read step A (an end point from it or onto it, a duration, or both; a medicine or a list of
    two; any, first or last; sometimes widened to a class), a seizure step B, and what the route needs, as W4's test does: a
    value condition (B1.1), a rise (RF), `exclude_kinds` (C, GC), a gene step (G, GC) or a counted step (CNT)."""
    a = {'id': 'A', 'concept': rng.choice(DRUGS) if rng.random() < 0.85 else ['carbamazepine', 'phenytoin'],
         'occurrence': rng.choice(('any', 'any', 'first', 'last'))}
    steps = [a, {'id': 'B', 'concept': 'seizure', 'occurrence': rng.choice(('any', 'any', 'first'))}]
    kind = rng.choice(('from_end', 'from_end', 'to_end', 'duration', 'while_taking'))
    k = rng.choice((7, 30, 90, 365)) * DAY
    if kind == 'from_end':
        relations = [after('r', 'A', 'B', rng.choice((0, None)), k, fp='end')]
    elif kind == 'to_end':
        relations = [after('r', 'B', 'A', 0, None, tp='end')]
    elif kind == 'duration':
        a['duration'] = rng.choice(({'min': 30 * DAY}, {'max': 90 * DAY}, {'min': 7 * DAY, 'max': 400 * DAY}))
        relations = [after('r', 'A', 'B', 0, None)]
    else:
        relations = [after('r1', 'A', 'B', 0), after('r2', 'A', 'B', None, k, fp='end')]
    if rng.random() < 0.25:
        a.setdefault('duration', {'min': 0})
    relaxations = []
    if rng.random() < 0.4:
        relaxations.append({'id': 'wA', 'kind': 'widen_concept', 'step': 'A', 'concept': rng.choice(CLASSES), 'cost': '0.5'})
    conds, profile = {}, None
    if route == 'B1.1':
        steps.append({'id': 'M', 'concept': 'weight'})
        conds['M'] = {'unit': 'kg', 'ge': rng.choice(('10', '15', '25'))}
        profile = es.CONDITIONS_PROFILE_1_1
    elif route == 'RF':
        steps.append({'id': 'M', 'concept': 'seizure_frequency'})
        conds['M'] = {'relative': {'kind': rng.choice(('rise', 'fall')), 'factor': rng.choice(('1.5', '2')), 'unit': '/month',
                                   'floor': '1', 'baseline': {'previous': rng.randint(1, 2), 'within': 75 * DAY}}}
        profile = rc.CONDITIONS_PROFILE_1_2
    elif route == 'C':
        profile = cc.CONDITIONS_PROFILE_1_3
    elif route in ('G', 'GC'):
        steps.append({'id': 'G', 'concept': rng.choice(('gene:SCN1A', 'gene:CDKL5'))})
        conds['G'] = copy.deepcopy(GENE)
        profile = gc.GENE_PROFILE if route == 'G' else gc.GENE_CODED_PROFILE
    elif route == 'CNT':
        steps.append({'id': 'N', 'concept': 'dravet', 'occurrence': 'any'})
        conds['N'] = {'count': {'at_least': rng.choice((2, 3)), 'within': 'window'}}
        profile = es.CONDITIONS_PROFILE_1_1
    if len(steps) > 2:
        relations.append(after('rM', 'A', steps[2]['id'], -20 * YEAR, 20 * YEAR))
    query = {'profile': tg.PROFILE_ID, 'scope': 'any', 'steps': steps, 'relations': relations, 'relaxations': relaxations,
             'budget': rng.choice((0, '0.5', '1')), 'search_budget': 1000}
    conditions = None
    if profile is not None:
        conditions = {'profile': profile, 'steps': conds}
        if route in ('C', 'GC'):
            conditions['exclude_kinds'] = ['mention']
    return query, conditions


def cases(route, n):
    rng, out = random.Random(f'w5/end-points/{route}'), []
    while len(out) < n:
        query, conditions = request(rng, route)
        try:
            request_class(conditions)(query, conditions) if conditions else es.engine_query(query, None)
        except ValueError:
            continue
        out.append((query, conditions))
    return out


def request_class(conditions):
    return es.Request if conditions['profile'] in es.CONDITIONS_PROFILES else sc._module(conditions).Request


def match(query, conditions, **options):
    return sc.match(_STATE['cohort'][1], query, _STATE['windows'], conditions=conditions, **options)


def answer(query, conditions, **options):
    return json.dumps(match(query, conditions, **options), sort_keys=True)


def refused(query, conditions):
    try:
        sc.match(_STATE['cohort'][1], query, {}, conditions=conditions)
    except ValueError as error:
        return api.refusal_code(error)
    return None


# --- the code: one gate predicate ------------------------------------------------------------------------------------------

# Every W5 branch outside the engine, by module and function: each must read `ended_steps` (the engine's, through a module
# alias or a local helper that returns it), and nothing else decides whether a request reads an end (plan assumption 9).
W5_BRANCHES = {
    'patterns/execution_store.py': ('refuse_end_points', '_needs_compiling', 'compile_alternatives', '_derived_spec'),
    'patterns/store_conditions.py': ('reserved_concepts',),
    'patterns/store_partial.py': ('_ended_steps', 'anchor_identical', 'restrict'),
    'patterns/execution_store_reference.py': ('refuse_end_points', 'exhaustive_match'),
    'patterns/prepared_reference.py': ('match',),
    'patterns/trajectory_graph_sulo.py': ('validate_request',),
    'demos/mockups/index_hull.py': ('hidden_steps',),
    'demos/mockups/index_simplify.py': ('_ended', 'simplify'),
}
LOCAL_HELPERS = ('_ended_steps', '_ended', '_starts_only', '_needs_compiling', 'refuse_end_points', 'ref.refuse_end_points')


class GatePredicateTests(unittest.TestCase):

    def test_every_w5_branch_reads_ended_steps(self):
        for path, names in W5_BRANCHES.items():
            tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
            functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
            for name in names:
                with self.subTest(path=path, function=name):
                    calls = {ast.unparse(n.func) for n in ast.walk(functions[name]) if isinstance(n, ast.Call)}
                    self.assertTrue({'tg.ended_steps', *LOCAL_HELPERS} & calls, calls)

    def test_no_store_module_reads_an_end_point_by_another_test(self):
        """Outside the engine, `from_point` and `to_point` are read only by `index_simplify`'s relation gate (`_starts_only`),
        which reads a relation, not the request; `duration` only by the clock conversion and the request check."""
        allowed = {'demos/mockups/index_simplify.py': {'_starts_only'}, 'demos/mockups/store_parity.py': {'to_micros'},
                   'demos/mockups/store_trajectory.py': {'check_request'}}
        for path in ('patterns/execution_store.py', 'patterns/store_conditions.py', 'patterns/store_conditions_relative.py',
                     'patterns/store_conditions_coded.py', 'patterns/store_conditions_gene.py', 'patterns/store_conditions_counts.py',
                     'patterns/store_partial.py', 'demos/mockups/index_hull.py', *allowed):
            tree = ast.parse((ROOT / path).read_text(encoding='utf-8'))
            for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
                strings = {n.value for n in ast.walk(fn) if isinstance(n, ast.Constant) and isinstance(n.value, str)}
                reads = strings & {'from_point', 'to_point', 'duration'}
                if 'duration' in reads and path == 'patterns/store_partial.py' and fn.name == 'restrict':
                    reads = reads - {'duration'}      # it writes the carry, `duration: {"min": 0}`
                with self.subTest(path=path, function=fn.name):
                    self.assertTrue(not reads or fn.name in allowed.get(path, ()), reads)


# --- the requests ---------------------------------------------------------------------------------------------------------

class RequestTests(unittest.TestCase):
    """Each route's `Request` compiles an end-read step and its widening to `with-end:` names, `Ended` entries in the map,
    loads and checks the base concepts, and is a `CompiledQuery`; without an end read nothing changes."""

    QUERY = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'weight'},
                                                {'id': 'G', 'concept': 'gene:SCN1A'}],
             'relations': [after('r', 'A', 'B', 0, 30 * DAY, fp='end')], 'budget': '1',
             'relaxations': [{'id': 'w', 'kind': 'widen_concept', 'step': 'A', 'concept': 'sodium_channel_blocker', 'cost': '1'}]}
    CONDITIONS = {
        'es': (es.Request, {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'B': {'unit': 'kg', 'ge': '1'}}}),
        'rc': (rc.Request, {'profile': rc.CONDITIONS_PROFILE_1_2, 'steps': {'B': {'unit': 'kg', 'ge': '1'}}}),
        'cc with a condition': (cc.Request, {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {'B': {'unit': 'kg', 'ge': '1'}},
                                             'exclude_kinds': ['mention']}),
        'cc without': (cc.Request, {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}),
        'gc gene only': (gc.Request, {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE}}),
        'gc with a condition': (gc.Request, {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE, 'B': {'unit': 'kg', 'ge': '1'}}}),
        'gc joint': (gc.Request, {'profile': gc.GENE_CODED_PROFILE, 'steps': {'G': GENE}, 'exclude_kinds': ['mention']}),
    }

    def query_for(self, conditions):
        query = copy.deepcopy(self.QUERY)
        if 'G' not in conditions['steps']:
            query['steps'] = query['steps'][:2]
        return query

    def test_each_route_compiles_the_end_read_step_and_its_widening(self):
        for label, (cls, conditions) in self.CONDITIONS.items():
            query = self.query_for(conditions)
            with self.subTest(label):
                given = copy.deepcopy(query)
                r = cls(query, copy.deepcopy(conditions))
                self.assertEqual(query, given)  # the request as sent is untouched
                self.assertIsInstance(r.query, tg.CompiledQuery)
                self.assertEqual(r.alternatives, {'with-end:carbamazepine': ('carbamazepine',),
                                                  'with-end:sodium_channel_blocker': ('sodium_channel_blocker',)})
                self.assertTrue(all(type(v) is es.Ended for v in r.alternatives.values()))
                self.assertEqual({s['id']: s['concept'] for s in r.query['steps']}['A'], 'with-end:carbamazepine')
                self.assertEqual([x['concept'] for x in r.query['relaxations'] if x['step'] == 'A'],
                                 ['with-end:sodium_channel_blocker'])
                self.assertEqual(r.load['A'], ['carbamazepine', 'sodium_channel_blocker'])
                self.assertEqual(r.base['A'], ['carbamazepine', 'sodium_channel_blocker'])
                self.assertIs(tg.validate_query(r.query), r.query)
                self.assertEqual(tg.PreparedQuery(r.query).ended, {})

    def test_a_list_on_an_end_read_step_compiles_through_its_name(self):
        query = {**copy.deepcopy(self.QUERY), 'steps': [{'id': 'A', 'concept': ['phenytoin', 'carbamazepine']},
                                                       {'id': 'B', 'concept': 'weight'}]}
        r = es.Request(query, self.CONDITIONS['es'][1])
        name = tg.alternatives_name(['carbamazepine', 'phenytoin'])
        self.assertEqual(r.alternatives[name], ('carbamazepine', 'phenytoin'))
        self.assertEqual(r.alternatives['with-end:' + name], ('carbamazepine', 'phenytoin'))
        self.assertIs(type(r.alternatives['with-end:' + name]), es.Ended)
        self.assertEqual(r.query['steps'][0]['concept'], 'with-end:' + name)
        self.assertEqual(r.load['A'], ['carbamazepine', 'phenytoin', 'sodium_channel_blocker'])

    def test_without_an_end_read_nothing_is_compiled(self):
        for label, (cls, conditions) in self.CONDITIONS.items():
            query = self.query_for(conditions)
            query['relations'] = [after('r', 'A', 'B', 0, 30 * DAY, fp='start', tp='start')]   # explicit starts read no end
            with self.subTest(label):
                r = cls(query, copy.deepcopy(conditions))
                self.assertEqual(r.alternatives, {})
                self.assertNotIsInstance(r.query, tg.CompiledQuery)
                self.assertEqual(r.load['A'], ['carbamazepine', 'sodium_channel_blocker'])
        plain = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'x'}], 'relations': []}
        self.assertEqual(es.engine_query(plain, None), (plain, {}))

    def test_engine_query_compiles_a_request_without_conditions(self):
        query = copy.deepcopy(self.QUERY)
        query['steps'] = [{'id': 'A', 'concept': 'carbamazepine', 'duration': {'min': DAY}}, query['steps'][1]]
        compiled, alts = es.engine_query(query, None)
        self.assertIsInstance(compiled, tg.CompiledQuery)
        self.assertEqual(compiled['steps'][0]['concept'], 'with-end:carbamazepine')
        self.assertEqual(set(alts), {'with-end:carbamazepine', 'with-end:sodium_channel_blocker'})
        self.assertEqual(query['steps'][0]['concept'], 'carbamazepine')

    def test_engine_query_passes_a_malformed_query_through_as_before(self):
        """The gate reads the query as sent: a malformed one is not compiled and reaches validation as it did at 41eb70b."""
        for query in ({'steps': 5}, {'steps': ['x']}, [], {'steps': [{'id': 'A', 'concept': 'c'}], 'relations': 3},
                      {'steps': [{'id': 'A', 'concept': 'c'}], 'relations': ['r']}):
            with self.subTest(query=query):
                compiled, alts = es.engine_query(query, None)
                self.assertIs(compiled, query)
                self.assertEqual(alts, {})

    def test_step_concepts_maps_a_widening_through_the_map(self):
        compiled, alts = es.engine_query(copy.deepcopy(self.QUERY), None)
        self.assertEqual(es._step_concepts(compiled, alternatives=alts)['A'], ['carbamazepine', 'sodium_channel_blocker'])
        # 41eb70b's: the widening's name appended raw, which `_known` would refuse (review finding 1)
        self.assertIn('with-end:sodium_channel_blocker', es._step_concepts(compiled, alternatives={})['A'])
        plain = {**copy.deepcopy(self.QUERY), 'relations': []}
        self.assertEqual(es._step_concepts(plain, alternatives={})['A'], ['carbamazepine', 'sodium_channel_blocker'])

    def test_the_loader_tags_only_events_with_an_end(self):
        loaded = {1: [{'id': 'course', 'concepts': ['carbamazepine'], 'end': [5, 9]},
                      {'id': 'ongoing', 'concepts': ['carbamazepine'], 'end': [5, None]},
                      {'id': 'dispensing', 'concepts': ['carbamazepine']}, {'id': 'other', 'concepts': ['weight'], 'end': [1, 2]}]}
        out = es.with_alternative_names(copy.deepcopy(loaded), {'with-end:carbamazepine': es.Ended(('carbamazepine',))})
        self.assertEqual([e['concepts'] for e in out[1]], [['carbamazepine', 'with-end:carbamazepine'],
                                                            ['carbamazepine', 'with-end:carbamazepine'], ['carbamazepine'], ['weight']])
        # a W4 entry (a plain tuple) still tags every event carrying an alternative
        out = es.with_alternative_names(copy.deepcopy(loaded), {'any-of:x': ('carbamazepine',)})
        self.assertEqual(sum('any-of:x' in e['concepts'] for e in out[1]), 3)


# --- the answers ----------------------------------------------------------------------------------------------------------

class AnswerTests(unittest.TestCase):
    """Through `store_conditions.match` on the cohort, every route."""

    N = 6

    def test_the_engine_gets_a_compiled_query_exactly_when_it_reads_an_end_on_every_route(self):
        seen, original = [], tg.PreparedQuery.__init__

        def recording(self, query, *args, **kwargs):
            seen.append((isinstance(query, tg.CompiledQuery), bool(tg.ended_steps(query))))
            return original(self, query, *args, **kwargs)
        with patch.object(tg.PreparedQuery, '__init__', recording):
            for route in ROUTES:
                for query, conditions in cases(route, 3):
                    seen.clear()
                    with self.subTest(route=route):
                        match(query, conditions)
                        self.assertTrue(seen)
                        self.assertEqual([c for c, e in seen], [e for c, e in seen])
                        self.assertTrue(any(c for c, _ in seen))
                    plain = copy.deepcopy(query)
                    for s in plain['steps']:
                        s.pop('duration', None)
                    for r in plain['relations']:
                        r.pop('from_point', None)
                        r.pop('to_point', None)
                    seen.clear()
                    match(plain, conditions)
                    self.assertFalse(any(c for c, _ in seen), route)

    def test_two_workers_answer_as_one_on_every_route(self):
        for route in ROUTES:
            for i, (query, conditions) in enumerate(cases(route, self.N)):
                with self.subTest(route=route, case=i):
                    self.assertEqual(answer(query, conditions, workers=2, chunk=7), answer(query, conditions))
        es.close_pools()

    def test_pruning_on_and_off_answer_alike_on_every_route(self):
        for route in ROUTES:
            for i, (query, conditions) in enumerate(cases(route, self.N)):
                with self.subTest(route=route, case=i):
                    on = answer(query, conditions)
                    with patch.object(es, '_PRUNE', False):
                        self.assertEqual(answer(query, conditions), on)
                    with patch.object(es, '_PRUNE_ENDS', False):
                        self.assertEqual(answer(query, conditions), on)

    def test_the_restriction_moves_some_answer_on_every_route(self):
        """Not vacuous: the same requests with the restriction left out (the engine handed the base concept) differ on some
        patient on every route; points are carried by every medicine here."""
        real = tg.applied

        def points_kept(query, relaxations):
            concepts, relations = real(query, relaxations)
            return {k: v[len(tg.ENDED_PREFIX):] if v.startswith(tg.ENDED_PREFIX) else v for k, v in concepts.items()}, relations
        for route in ROUTES:
            changed = 0
            for query, conditions in cases(route, 10):
                on = json.dumps(match(query, conditions)['results'])
                with patch.object(tg, 'applied', points_kept), patch.object(es, '_PRUNE', False):
                    changed += json.dumps(match(query, conditions)['results']) != on
            with self.subTest(route=route):
                self.assertGreater(changed, 0)

    WIDENED = {'profile': tg.PROFILE_ID, 'scope': 'any', 'search_budget': 1000, 'budget': '1',
               'steps': [{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'seizure'}],
               'relations': [after('r', 'A', 'B', 0, 30 * DAY, fp='end')],
               'relaxations': [{'id': 'w', 'kind': 'widen_concept', 'step': 'A', 'concept': 'antiseizure', 'cost': '0.5'}]}

    def test_a_widened_end_read_step_is_answered_as_the_engine_tagging_it_itself(self):
        """Review finding 1: answered, the widening used for some patient, and equal patient by patient to the engine tagging
        the events itself (the store compiling lists only, pruning off: the engine's names have no summaries)."""
        for conditions in (None, {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}):
            with self.subTest(coded=conditions is not None):
                served = match(copy.deepcopy(self.WIDENED), conditions)
                self.assertTrue(any(r.get('relaxations') == ['w'] for r in served['results']))
                with patch.object(es, '_needs_compiling', es.has_alternatives), patch.object(es, '_PRUNE', False):
                    engine_tagged = match(copy.deepcopy(self.WIDENED), conditions)
                self.assertEqual(json.dumps(served['results'], sort_keys=True), json.dumps(engine_tagged['results'], sort_keys=True))

        def raw(query, alternatives=None):      # 41eb70b's `_step_concepts`: a widening appended raw
            alternatives = alternatives or {}
            out = {s['id']: (list(alternatives[s['concept']]) if s['concept'] in alternatives else [s['concept']])
                   for s in query['steps']}
            for _, chosen in tg.relaxation_sets(query):
                for x in chosen:
                    if x['kind'] == 'widen_concept' and x['concept'] not in out[x['step']]:
                        out[x['step']].append(x['concept'])
            return out
        with patch.object(es, '_step_concepts', raw):
            self.assertEqual(refused(copy.deepcopy(self.WIDENED), None), 'UNKNOWN_QUERY_CONCEPT')


# --- refusals -------------------------------------------------------------------------------------------------------------

class RefusalTests(unittest.TestCase):

    def ended_query(self, *steps, **extra):
        return {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'carbamazepine', 'duration': {'min': 0}}, *steps],
                'relations': [], **extra}

    def test_an_end_read_step_with_a_condition_is_refused_on_every_route(self):
        value = {'unit': 'kg', 'ge': '1'}
        q = lambda *steps: self.ended_query(*steps)  # noqa: E731
        cases_ = {
            'B 1.0 value': (q(), {'profile': es.CONDITIONS_PROFILE, 'steps': {'A': value}}),
            'B 1.1 value': (q(), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': value}}),
            'B 1.1 count': (q(), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': {'count': {'at_least': 2, 'within': 'window'}}}}),
            'B 1.1 nth and value': (q(), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': {'occurrence': {'nth': 2}, **value}}}),
            'RF rise': (q(), {'profile': rc.CONDITIONS_PROFILE_1_2, 'steps': {'A': {'relative': {
                'kind': 'rise', 'factor': '2', 'unit': '/month', 'floor': '1', 'baseline': {'previous': 1, 'within': 75 * DAY}}}}}),
            'C value': (q(), {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {'A': value}, 'exclude_kinds': ['mention']}),
            'G gene step': ({**q(), 'steps': [{'id': 'A', 'concept': 'gene:SCN1A', 'duration': {'min': 0}}]},
                            {'profile': gc.GENE_PROFILE, 'steps': {'A': GENE}}),
            'G value': (q({'id': 'G', 'concept': 'gene:SCN1A'}), {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE, 'A': value}}),
            'GC gene step': ({**q(), 'steps': [{'id': 'A', 'concept': 'gene:SCN1A', 'duration': {'min': 0}}]},
                             {'profile': gc.GENE_CODED_PROFILE, 'steps': {'A': GENE}, 'exclude_kinds': ['mention']}),
        }
        for label, (query, conditions) in cases_.items():
            with self.subTest(label):
                self.assertEqual(refused(query, conditions), 'END_ON_CONDITIONED_STEP')

    def test_an_end_read_nth_step_has_no_end(self):
        nth = {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': {'occurrence': {'nth': 2}}}}
        for query in (self.ended_query(),
                      {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'seizure'}],
                       'relations': [after('r', 'A', 'B', 0, None, fp='end')]},
                      {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'seizure'}],
                       'relations': [after('r', 'B', 'A', 0, None, tp='end')]}):
            with self.subTest(query=query['relations']):
                self.assertEqual(refused(query, nth), 'NTH_STEP_HAS_NO_END')
        # an Nth step elsewhere, and an Nth step whose start an end-read step's end bounds, are answered
        other = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'carbamazepine'}, {'id': 'B', 'concept': 'seizure'}],
                 'relations': [after('r', 'A', 'B', 0, None, fp='end')]}
        self.assertIsNone(refused(other, {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'B': {'occurrence': {'nth': 2}}}}))

    def test_the_reserved_prefix_is_refused_through_the_dispatcher_on_every_route(self):
        reserved = tg.ENDED_PREFIX + 'x'
        for label, conditions in (('B', None),
                                  ('C', {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}),
                                  ('G', {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE}})):
            gene = [{'id': 'G', 'concept': 'gene:SCN1A'}] if label == 'G' else []
            for where, query in (
                    ('end-read step', {**self.ended_query(*gene), 'steps': [{'id': 'A', 'concept': reserved, 'duration': {'min': 0}}, *gene]}),
                    ('another step', self.ended_query({'id': 'B', 'concept': reserved}, *gene)),
                    ('alternative', self.ended_query({'id': 'B', 'concept': ['seizure', reserved]}, *gene)),
                    ('widening', self.ended_query(*gene, budget='1', relaxations=[
                        {'id': 'w', 'kind': 'widen_concept', 'step': 'A', 'concept': reserved, 'cost': '1'}]))):
                with self.subTest(route=label, where=where):
                    self.assertEqual(refused(query, conditions), 'RESERVED_CONCEPT_PREFIX')
        # without an end read the prefix is a concept like any other, as before W5 (here, unknown)
        plain = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': reserved}], 'relations': []}
        self.assertEqual(refused(plain, None), 'UNKNOWN_QUERY_CONCEPT')
        # the facade: the reviewer's probe (finding 3) through `api.match`
        probe = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'with-end:X'}, {'id': 'B', 'concept': 'Y'}],
                 'relations': [after('r', 'A', 'B', 0, 5, fp='end')]}
        with self.assertRaises(ValueError) as caught:
            api.match(_STATE['cohort'][1], probe, {})
        self.assertEqual(api.refusal_code(caught.exception), 'RESERVED_CONCEPT_PREFIX')
        self.assertIsNone(sc.reserved_concepts({'steps': 'malformed', 'relations': [3]}))      # left for the route to refuse

    def test_the_dispatcher_refuses_the_prefix_before_routing(self):
        """`store_conditions.reserved_concepts` itself (every route's constructor also validates the request as sent, so the
        dispatcher's check is the first of two): a step, an alternative, a widening, or a concept in the conditions'
        relaxations, in a request that reads an end; nothing without an end read."""
        reserved = tg.ENDED_PREFIX + 'x'
        for query, conditions in (
                (self.ended_query({'id': 'B', 'concept': reserved}), None),
                (self.ended_query({'id': 'B', 'concept': ['y', reserved]}), None),
                (self.ended_query(relaxations=[{'id': 'w', 'kind': 'widen_concept', 'step': 'A', 'concept': reserved, 'cost': '1'}]), None),
                (self.ended_query(), {'relaxations': [{'id': 'c', 'kind': 'widen_count', 'step': 'A', 'concept': reserved}]})):
            with self.assertRaises(es.StoreError) as caught:
                sc.reserved_concepts(query, conditions)
            self.assertEqual((caught.exception.code, str(caught.exception).split(': ', 1)[-1]), ('RESERVED_CONCEPT_PREFIX', tg.ENDED_PREFIX))
        self.assertIsNone(sc.reserved_concepts({'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': reserved}], 'relations': []}))


# --- partials -------------------------------------------------------------------------------------------------------------

class PartialTests(unittest.TestCase):
    HIDDEN = '@index_start'

    def query(self, **a):
        return {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'valproate', 'occurrence': 'first', **a},
                                                   {'id': 'B', 'concept': 'seizure'},
                                                   {'id': self.HIDDEN, 'concept': 'valproate', 'occurrence': 'first'}],
                'relations': [after('index:scope-start:A', self.HIDDEN, 'A', 0), after('index:scope-start:B', self.HIDDEN, 'B', 0)]}

    def test_anchor_identical_never_fixes_an_end_read_step(self):
        plain = self.query()
        self.assertEqual(sp.anchor_identical(plain, None, [self.HIDDEN]), ['A'])
        for q in (self.query(duration={'min': 0}),
                  {**self.query(), 'relations': [*self.query()['relations'], after('r', 'A', 'B', 0, 7 * DAY, fp='end')]},
                  {**self.query(), 'relations': [*self.query()['relations'], after('r', 'B', 'A', 0, None, tp='end')]}):
            with self.subTest(q=q):
                self.assertEqual(sp.anchor_identical(q, None, [self.HIDDEN]), [])
                with patch.object(sp, '_DEFECT', 'anchor_identical_ended'):
                    self.assertEqual(sp.anchor_identical(q, None, [self.HIDDEN]), ['A'])

    def test_restrict_keeps_a_part_s_end_read_steps_restricted(self):
        q = {**self.query(), 'relations': [*self.query()['relations'], after('r', 'A', 'B', 0, 7 * DAY, fp='end')]}
        sub, _ = sp.restrict(q, None, ['A'], [self.HIDDEN])
        a = next(s for s in sub['steps'] if s['id'] == 'A')
        self.assertEqual(a['duration'], {'min': 0})
        self.assertEqual(tg.ended_steps(sub), {'A'})
        self.assertNotIn('duration', q['steps'][0])                     # nothing given is changed
        both, _ = sp.restrict(q, None, ['A', 'B'], [self.HIDDEN])
        self.assertNotIn('duration', next(s for s in both['steps'] if s['id'] == 'A'))    # the relation is kept: no carry
        self.assertEqual(sp.restrict(self.query(), None, ['A'], [self.HIDDEN])[0]['steps'][0], self.query()['steps'][0])
        with patch.object(sp, '_DEFECT', 'partial_drops_restriction'):
            self.assertEqual(tg.ended_steps(sp.restrict(q, None, ['A'], [self.HIDDEN])[0]), set())


if __name__ == '__main__':
    unittest.main()
