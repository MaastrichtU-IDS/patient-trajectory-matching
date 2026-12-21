"""Step alternatives in the store (roadmap W4, Option W): a step's `concept` given as a list is compiled, in every `Request`
constructor (or `execution_store.engine_query` for a request without conditions), to one synthetic name
(`trajectory_graph.alternatives_name`); the store loads the alternatives and adds the name to each event carrying one
(`_load_events`), prunes by the union of their posting summaries (both `_prune`s), and never sends the engine a list.

- The code: an AST scan of the store's modules pins every `_load_events`, `_prune` and `_step_concepts` call, each passing
  the request's alternatives, and no constructor copies the query itself.
- The requests: each route's `Request` compiles a list to its name and loads its alternatives.
- The answers, on the committed cohort built by the gene wrapper: no query the engine is prepared with holds a list, on
  every route; the answer is the same at 1 and 2 workers, and with pruning on and off, on every route (B with and without
  a value condition, rises, coded only, gene plain and joint, the counts refinement); a list holding a concept and one
  below it is answered as the concept alone; the order of a list changes no result.
- Refusals: ALTERNATIVES_WITH_CONDITION on each route that has conditions, and RESERVED_CONCEPT_PREFIX through
  `store_conditions.match` on B, coded and gene.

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
from . import test_gene_steps as tgs
from . import trajectory_graph as tg

ROOT = Path(__file__).resolve().parents[1]
DAY = 86_400_000_000
PLAIN = ['febrile_seizure', 'seizure', 'dravet', 'stiripentol', 'sodium_channel_blocker', 'weight']
GENE = {'gene': dict(gc.GENE_SPEC)}
ROUTES = ('B', 'B1.1', 'RF', 'C', 'G', 'GC', 'CNT')

_STATE = {}


def setUpModule():
    _STATE['tmp'] = tempfile.TemporaryDirectory(prefix='store-alternatives-')
    tmp = Path(_STATE['tmp'].name)
    subprocess.run([sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', str(tmp / 'cohort.json')],
                   check=True, capture_output=True, cwd=ROOT)
    cohort = json.loads((tmp / 'cohort.json').read_text(encoding='utf-8'))
    ingest = gc.synthetic_ingest(cohort, series=True)
    _STATE['cohort'] = (ingest, es.open_store(es.build(ingest, tmp / 'cohort'), verify='content'))


def tearDownModule():
    if 'cohort' in _STATE:
        _STATE['cohort'][1].close()
    es.close_pools()
    _STATE['tmp'].cleanup()


def alternatives(rng, k=None):
    return rng.sample(PLAIN, k or rng.choice((2, 2, 3)))


def request(rng, route):
    """(query, conditions, windows): an alternatives step A, up to two other steps (a concept or a list, under any, first or
    last; an Nth occurrence on one sometimes, where the profile allows it), relations between them, sometimes a widening of
    A, and what the route needs: a value condition (B1.1), a rise (RF), `exclude_kinds` (C, GC), a gene step (G, GC) or a
    counted step (CNT)."""
    ingest = _STATE['cohort'][0]
    steps = [{'id': 'A', 'concept': alternatives(rng), 'occurrence': rng.choice(('any', 'any', 'first', 'last'))}]
    conds, relaxations = {}, []
    for sid in 'BC'[:rng.randint(0, 2)]:
        concept = alternatives(rng) if rng.random() < 0.3 else rng.choice(PLAIN)
        steps.append({'id': sid, 'concept': concept, 'occurrence': rng.choice(('any', 'any', 'first', 'last'))})
        if route not in ('B',) and type(concept) is str and rng.random() < 0.25:
            steps[-1]['occurrence'] = 'any'
            conds[sid] = {'occurrence': {'nth': rng.choice((2, 3))}}
    if rng.random() < 0.3:
        relaxations.append({'id': 'wA', 'kind': 'widen_concept', 'step': 'A', 'concept': rng.choice(PLAIN),
                            'cost': rng.choice(('0.5', '1'))})
    profile = None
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
    elif conds:
        profile = es.CONDITIONS_PROFILE_1_1
    rng.shuffle(steps)
    relations = []
    for i in range(1, len(steps)):
        a, b = steps[rng.randrange(i)]['id'], steps[i]['id']
        if rng.random() < 0.5:
            a, b = b, a
        lo = rng.choice((-200, 0, 0, 30)) * DAY
        relations.append({'id': f'R{i}', 'kind': 'after', 'from': a, 'to': b, 'min': lo,
                          'max': lo + rng.choice((90, 365, 1500)) * DAY})
    query = {'profile': tg.PROFILE_ID, 'scope': rng.choice(tg.SCOPES), 'steps': steps, 'relations': relations,
             'relaxations': relaxations, 'budget': rng.choice((0, '0.5', '1'))}
    conditions = None
    if profile is not None:
        conditions = {'profile': profile, 'steps': conds}
        if route in ('C', 'GC'):
            conditions['exclude_kinds'] = ['mention']
    return query, conditions, tgs.windows_for(rng, ingest)


def cases(route, n):
    """`n` requests for `route` that its `Request` (or the engine, without conditions) accepts."""
    rng, out = random.Random(f'w4/alternatives/{route}'), []
    while len(out) < n:
        query, conditions, windows = request(rng, route)
        try:
            request_class(conditions)(query, conditions) if conditions else es.engine_query(query, None)
        except ValueError:
            continue
        out.append((query, conditions, windows))
    return out


def request_class(conditions):
    """The `Request` that compiles a request with these conditions on its route."""
    return es.Request if conditions['profile'] in es.CONDITIONS_PROFILES else sc._module(conditions).Request


def answer(query, conditions, windows, **options):
    return json.dumps(sc.match(_STATE['cohort'][1], query, windows, conditions=conditions, **options), sort_keys=True)


# --- the code -------------------------------------------------------------------------------------------------------------

MODULES = ('execution_store', 'store_conditions_relative', 'store_conditions_coded', 'store_conditions_gene',
           'store_conditions_counts', 'store_conditions', 'store_partial')
# {module: {function called: calls}}: every call of the three in the store's modules (the gene module's `_prune` is its own).
CALLS = {
    'execution_store': {'_load_events': 7, '_prune': 3, '_step_concepts': 4},
    'store_conditions_relative': {'_load_events': 6, '_prune': 3, '_step_concepts': 4},
    'store_conditions_coded': {'_load_events': 4, '_prune': 3, '_step_concepts': 4},
    'store_conditions_gene': {'_load_events': 0, '_prune': 1, '_step_concepts': 2},
    'store_conditions_counts': {'_load_events': 0, '_prune': 0, '_step_concepts': 0},
    'store_conditions': {'_load_events': 0, '_prune': 0, '_step_concepts': 0},
    'store_partial': {'_load_events': 0, '_prune': 0, '_step_concepts': 0},
}
CONSTRUCTORS = {'execution_store': ['Request.__init__'], 'store_conditions_relative': ['Request.__init__'],
                'store_conditions_coded': ['Request.__init__'], 'store_conditions_gene': ['Request._compile']}


def parsed(module):
    return ast.parse((ROOT / 'patterns' / f'{module}.py').read_text(encoding='utf-8'))


def called(node):
    f = node.func
    return f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None


def enclosing(tree):
    """{call node: the name of the function it is in}."""
    out = {}
    for fn in ast.walk(tree):
        if isinstance(fn, ast.FunctionDef):
            for node in ast.walk(fn):
                if isinstance(node, ast.Call):
                    out.setdefault(node, fn.name)
    return out


class CodeTests(unittest.TestCase):
    """The AST scan: every call that loads, prunes or lists a step's concepts passes the request's alternatives."""

    def test_every_call_is_pinned_and_passes_the_alternatives(self):
        for module in MODULES:
            tree = parsed(module)
            inside = enclosing(tree)
            counts = dict.fromkeys(CALLS[module], 0)
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call) or called(node) not in counts:
                    continue
                name = called(node)
                counts[name] += 1
                keywords = {k.arg for k in node.keywords}
                with self.subTest(module=module, line=node.lineno, call=name):
                    if module == 'store_conditions_gene' and name == '_prune':  # its own: reads `request.alternatives`
                        self.assertIsInstance(node.func, ast.Name)
                        self.assertGreaterEqual(len(node.args), 5)
                        self.assertEqual(ast.unparse(node.args[4]), 'request')
                    elif module == 'execution_store' and name == '_load_events' and inside.get(node) == '_load_tagged':
                        self.assertNotIn('alternatives', keywords)  # the name is added by the caller, after the filter
                    else:
                        self.assertIn('alternatives', keywords)
            self.assertEqual(counts, CALLS[module], module)
        self.assertEqual(sum(c['_step_concepts'] for c in CALLS.values()), 14)

    def test_no_constructor_copies_the_query_itself(self):
        for module, names in CONSTRUCTORS.items():
            tree = parsed(module)
            classes = {n.name: n for n in tree.body if isinstance(n, ast.ClassDef)}
            for name in names:
                cls, method = name.split('.')
                fn = next(n for n in classes[cls].body if isinstance(n, ast.FunctionDef) and n.name == method)
                calls = [ast.unparse(n) for n in ast.walk(fn) if isinstance(n, ast.Call)]
                with self.subTest(module=module, constructor=name):
                    self.assertFalse([c for c in calls if c.startswith('copy.deepcopy(query')], calls)
                    self.assertTrue([c for c in calls if 'compiled_copy(self, query)' in c])

    def test_the_five_worker_units_compile_through_a_request_or_engine_query(self):
        """es's no-conditions branch calls `engine_query`; rc, coded, counts and gene build their `Request` (counts by
        `_Answering`), whose constructor compiles."""
        for module, needle in (('execution_store', 'engine_query(query, request)'),
                               ('store_conditions_relative', 'Request(query, conditions)'),
                               ('store_conditions_coded', 'Request(query, conditions)'),
                               ('store_conditions_counts', '_Answering(query, conditions)'),
                               ('store_conditions_gene', 'Request(query, conditions)')):
            fn = next(n for n in parsed(module).body if isinstance(n, ast.FunctionDef) and n.name == '_worker_unit')
            with self.subTest(module):
                self.assertIn(needle, ast.unparse(fn))


# --- the requests ---------------------------------------------------------------------------------------------------------

class RequestTests(unittest.TestCase):
    """Each route's `Request` compiles a list to its name, maps the name to the sorted alternatives and loads them; a request
    without a list compiles as before (`alternatives` empty)."""

    QUERY = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': ['seizure', 'dravet']},
                                                {'id': 'B', 'concept': 'weight'}, {'id': 'G', 'concept': 'gene:SCN1A'}],
             'relations': []}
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

    def test_each_route_compiles_the_list_to_its_name(self):
        name = tg.alternatives_name(['seizure', 'dravet'])
        for label, (cls, conditions) in self.CONDITIONS.items():
            query = copy.deepcopy(self.QUERY)
            if 'G' not in conditions['steps']:
                query['steps'] = query['steps'][:2]
            with self.subTest(label):
                given = copy.deepcopy(query)
                r = cls(query, copy.deepcopy(conditions))
                self.assertEqual(query, given)  # the request as sent is untouched
                self.assertEqual(r.alternatives, {name: ('dravet', 'seizure')})
                compiled = {s['id']: s['concept'] for s in r.query['steps']}
                self.assertEqual(compiled['A'], name)
                self.assertFalse([s for s in r.query['steps'] if type(s['concept']) is list])
                self.assertEqual(sorted(r.load['A']), ['dravet', 'seizure'])
                self.assertEqual(sorted(r.base['A']), ['dravet', 'seizure'])
                self.assertEqual(es._step_concepts(r.query, alternatives=r.alternatives)['A'], ['dravet', 'seizure'])

    def test_without_a_list_nothing_is_compiled(self):
        for label, (cls, conditions) in self.CONDITIONS.items():
            query = copy.deepcopy(self.QUERY)
            query['steps'][0]['concept'] = 'seizure'
            if 'G' not in conditions['steps']:
                query['steps'] = query['steps'][:2]
            with self.subTest(label):
                r = cls(query, copy.deepcopy(conditions))
                self.assertEqual(r.alternatives, {})
                self.assertEqual(r.load['A'], ['seizure'])
        self.assertEqual(es.engine_query(self.QUERY | {'steps': [{'id': 'A', 'concept': 'x'}]}, None)[1], {})

    def test_engine_query_compiles_a_request_without_conditions(self):
        query = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': ['seizure', 'dravet']}], 'relations': []}
        compiled, alts = es.engine_query(query, None)
        name = tg.alternatives_name(['dravet', 'seizure'])
        self.assertEqual(compiled['steps'][0]['concept'], name)
        self.assertEqual(alts, {name: ('dravet', 'seizure')})
        self.assertEqual(query['steps'][0]['concept'], ['seizure', 'dravet'])

    def test_the_loader_adds_the_name_to_each_event_carrying_an_alternative(self):
        loaded = {1: [{'id': 'a', 'concepts': ['seizure']}, {'id': 'b', 'concepts': ['weight']},
                      {'id': 'c', 'concepts': ['dravet', 'seizure']}]}
        name = tg.alternatives_name(['dravet', 'seizure'])
        out = es.with_alternative_names(copy.deepcopy(loaded), {name: ('dravet', 'seizure')})
        self.assertEqual([e['concepts'] for e in out[1]], [sorted(['seizure', name]), ['weight'], sorted(['dravet', 'seizure', name])])
        self.assertIs(es.with_alternative_names(loaded, {}), loaded)

    def test_the_union_of_posting_summaries(self):
        rows = [{1: (5, 9, 12), 2: (1, 1, None)}, {1: (3, 7, 20), 3: (4, 4, 4)}]
        self.assertEqual(es.union_summaries(rows, True), {1: (3, 9, 20), 2: (1, 1, None), 3: (4, 4, 4)})
        self.assertEqual(es.union_summaries([{1: (5, 9)}, {1: (3, 7)}], False), {1: (3, 9)})
        self.assertEqual(es.union_summaries([{1: (5, 9, 12)}, {1: (3, 7, None)}], True), {1: (3, 9, None)})


# --- the answers ----------------------------------------------------------------------------------------------------------

class AnswerTests(unittest.TestCase):
    """Through `store_conditions.match` on the cohort, every route."""

    N = 8

    def test_no_prepared_query_holds_a_list(self):
        seen, original = [], tg.PreparedQuery.__init__

        def recording(self, query, *args, **kwargs):
            seen.append([type(s['concept']) is list for s in query['steps']])
            return original(self, query, *args, **kwargs)
        with patch.object(tg.PreparedQuery, '__init__', recording):
            for route in ROUTES:
                for query, conditions, windows in cases(route, 3):
                    seen.clear()
                    with self.subTest(route=route):
                        sc.match(_STATE['cohort'][1], query, windows, conditions=conditions)
                        self.assertTrue(seen)
                        self.assertFalse(any(any(x) for x in seen))

    def test_two_workers_answer_as_one_on_every_route(self):
        for route in ROUTES:
            for i, (query, conditions, windows) in enumerate(cases(route, self.N)):
                with self.subTest(route=route, case=i):
                    self.assertEqual(answer(query, conditions, windows, workers=2, chunk=7),
                                     answer(query, conditions, windows))
        es.close_pools()

    def test_pruning_on_and_off_answer_alike_on_every_route(self):
        for route in ROUTES:
            for i, (query, conditions, windows) in enumerate(cases(route, self.N)):
                with self.subTest(route=route, case=i):
                    on = answer(query, conditions, windows)
                    with patch.object(es, '_PRUNE', False):
                        self.assertEqual(answer(query, conditions, windows), on)

    def test_the_order_of_a_list_changes_no_result(self):
        for route in ROUTES:
            for i, (query, conditions, windows) in enumerate(cases(route, 3)):
                turned = copy.deepcopy(query)
                for s in turned['steps']:
                    if type(s['concept']) is list:
                        s['concept'] = s['concept'][::-1]
                with self.subTest(route=route, case=i):
                    store = _STATE['cohort'][1]
                    self.assertEqual(json.dumps(sc.match(store, turned, windows, conditions=conditions)['results']),
                                     json.dumps(sc.match(store, query, windows, conditions=conditions)['results']))

    def test_a_concept_with_one_below_it_is_the_concept_alone(self):
        """An event carrying the lower concept carries the upper one through the closure, so [upper, lower] has exactly
        upper's candidates: every result is upper's own, on every route."""
        store = _STATE['cohort'][1]
        pairs = sorted(store.query("SELECT concept, ancestor FROM concept_closure WHERE concept <> ancestor "
                                   "AND concept IN (SELECT concept FROM concept_postings) "
                                   "AND ancestor IN (SELECT concept FROM concept_postings)"))
        self.assertTrue(pairs, 'the cohort has no concept below another')
        lower, upper = pairs[0]
        for route in ROUTES:
            for i, (query, conditions, windows) in enumerate(cases(route, 3)):
                alone, both = copy.deepcopy(query), copy.deepcopy(query)
                a = next(s for s in alone['steps'] if s['id'] == 'A')
                a['concept'] = upper
                next(s for s in both['steps'] if s['id'] == 'A')['concept'] = [lower, upper]
                with self.subTest(route=route, case=i):
                    self.assertEqual(json.dumps(sc.match(store, both, windows, conditions=conditions)['results']),
                                     json.dumps(sc.match(store, alone, windows, conditions=conditions)['results']))

    def test_a_second_alternative_changes_some_answer(self):
        """Not vacuous: on the cohort, adding an alternative changes some patient's result on every route."""
        store = _STATE['cohort'][1]
        for route in ROUTES:
            changed = 0
            for query, conditions, windows in cases(route, 12):
                first = copy.deepcopy(query)
                a = next(s for s in first['steps'] if s['id'] == 'A')
                a['concept'] = a['concept'][0]
                changed += (json.dumps(sc.match(store, first, windows, conditions=conditions)['results'])
                            != json.dumps(sc.match(store, query, windows, conditions=conditions)['results']))
            with self.subTest(route=route):
                self.assertGreater(changed, 0)


# --- refusals -------------------------------------------------------------------------------------------------------------

def refused(query, conditions):
    store = _STATE['cohort'][1]
    try:
        sc.match(store, query, {}, conditions=conditions)
    except ValueError as error:
        return api.refusal_code(error)
    return None


class RefusalTests(unittest.TestCase):

    def step_query(self, *steps):
        return {'profile': tg.PROFILE_ID, 'steps': list(steps), 'relations': []}

    def test_an_alternatives_step_with_a_condition_is_refused_on_every_route(self):
        alts = {'id': 'A', 'concept': ['weight', 'seizure']}
        value = {'unit': 'kg', 'ge': '1'}
        cases_ = {
            'B 1.1 value': (self.step_query(alts), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': value}}),
            'B 1.1 nth': (self.step_query(alts), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'A': {'occurrence': {'nth': 2}}}}),
            'B 1.1 count': (self.step_query(alts), {'profile': es.CONDITIONS_PROFILE_1_1,
                                                    'steps': {'A': {'count': {'at_least': 2, 'within': 'window'}}}}),
            'RF rise': (self.step_query({'id': 'A', 'concept': ['seizure_frequency', 'weight']}),
                        {'profile': rc.CONDITIONS_PROFILE_1_2, 'steps': {'A': {'relative': {
                            'kind': 'rise', 'factor': '2', 'unit': '/month', 'floor': '1',
                            'baseline': {'previous': 1, 'within': 75 * DAY}}}}}),
            'C value': (self.step_query(alts), {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {'A': value},
                                                'exclude_kinds': ['mention']}),
            'G value': (self.step_query(alts, {'id': 'G', 'concept': 'gene:SCN1A'}),
                        {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE, 'A': value}}),
            'G gene on the list': (self.step_query({'id': 'G', 'concept': ['gene:SCN1A', 'gene:CDKL5']}),
                                   {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE}}),
            'GC value': (self.step_query(alts, {'id': 'G', 'concept': 'gene:SCN1A'}),
                         {'profile': gc.GENE_CODED_PROFILE, 'steps': {'G': GENE, 'A': value}, 'exclude_kinds': ['mention']}),
            'B a gene alternative': (self.step_query({'id': 'A', 'concept': ['gene:SCN1A', 'seizure']}), None),
            'C a gene alternative': (self.step_query({'id': 'A', 'concept': ['gene:SCN1A', 'seizure']}),
                                     {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}),
        }
        for label, (query, conditions) in cases_.items():
            with self.subTest(label):
                self.assertEqual(refused(query, conditions), 'ALTERNATIVES_WITH_CONDITION')

    def test_the_reserved_prefix_is_refused_through_the_dispatcher_on_every_route(self):
        reserved = tg.ALTERNATIVES_PREFIX + 'x'
        for label, conditions in (('B', None),
                                  ('C', {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}),
                                  ('G', {'profile': gc.GENE_PROFILE, 'steps': {'G': GENE}})):
            gene = [{'id': 'G', 'concept': 'gene:SCN1A'}] if label == 'G' else []
            for where, query in (
                    ('step', self.step_query({'id': 'A', 'concept': ['seizure', 'dravet']}, {'id': 'B', 'concept': reserved}, *gene)),
                    ('alternative', self.step_query({'id': 'A', 'concept': ['seizure', reserved]}, *gene)),
                    ('widening', {**self.step_query({'id': 'A', 'concept': ['seizure', 'dravet']}, *gene), 'budget': '1',
                                  'relaxations': [{'id': 'w', 'kind': 'widen_concept', 'step': 'A', 'concept': reserved,
                                                   'cost': '1'}]})):
                with self.subTest(route=label, where=where):
                    self.assertEqual(refused(query, conditions), 'RESERVED_CONCEPT_PREFIX')
        # Without a list the prefix is an unknown concept like any other, as before W4.
        plain = self.step_query({'id': 'A', 'concept': reserved})
        self.assertNotEqual(refused(plain, None), 'RESERVED_CONCEPT_PREFIX')


if __name__ == '__main__':
    unittest.main()
