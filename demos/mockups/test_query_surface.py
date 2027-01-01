"""The query surface (roadmap W2a): the served request's schema and the composition table, checked against the served path.

`schemas/served-request.schema.json` describes the request `POST /api/trajectory-store/match` takes (`store_trajectory.
check_request`), and `docs/query-surface.md` holds the composition table: every request feature against every route of the
store, the counts pass, partial matches, the index rewrite and the page's own matcher. This test checks:

1. the schema itself: valid Draft 2020-12, its `$id` and `x-api-version`, and its line in the wheel's file list;
2. that every request the page sends (`e3d_requests.cjs`, the census and the templates, run by node) fits the schema, with and
   without `partial`, and that the census holds every feature the schema describes (skipped without node);
3. that the schema and the server agree on malformed bodies: each is rejected by the schema and refused by name by
   `TrajectoryStore.match`, with its code and `by`; the known leniences (the server answers what the schema rejects, and reads
   it exactly) and the refusals that fixed F5 to F7 are pinned, so a new disagreement shows up as a failure;
4. every cell of the table in columns B to IX, through `TrajectoryStore.match` in process, with the verdict the table gives
   (the `A` verdicts of the condition and relaxation rows also differ from the same request with the feature removed). The
   findings F1 to F7 (roadmap W4) are fixed: each is a refusal by name, pinned by its own test, and the grid holds no `Fn` token.

The BR column (the page's matcher) is `test_query_surface.cjs`. Synthetic data only; the store is built once, outside the
repository, and removed at the end. Run after `synthetic/generate.py`, with DuckDB and jsonschema installed.
"""
import collections
import contextlib
import copy
import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT))
import store_trajectory as st  # noqa: E402
from patterns import trajectory_graph as tg  # noqa: E402

SCHEMA = ROOT / 'schemas' / 'served-request.schema.json'
DOC = ROOT / 'docs' / 'query-surface.md'
WHEEL = ROOT / '.github' / 'scripts' / 'expected-wheel-files.json'
COHORT = st.COHORT
NODE = os.environ.get('NODE', 'node')
SCHEMA_ID = 'https://github.com/MaastrichtU-IDS/patient-trajectory-matching/schemas/served-request.schema.json'
API_VERSION = '1.4.0'  # equal to patterns.api.API_VERSION (roadmap W3)
DAY = 1440  # minutes
P = 'trajectory-graph-1.0'
# W5 (end points, durations): rows Q23 and Q24 and the W5 agreement tests need the engine of feature/w5-end-points. A tree
# without it (`ended_steps` is the engine's one gate predicate) does not run them; the coordinator runs them after the rebase.
W5_ENGINE = hasattr(tg, 'ended_steps')
W5_ROWS = ('Q23', 'Q24')
NEEDS_W5 = 'needs the W5 engine (feature/w5-end-points): run after the rebase'
# W6 (absences): row Q25 and the W6 agreement tests need the engine of feature/w6-absence (`absences` is its one gate
# predicate, plan 2.1). A tree without it does not run them; the coordinator runs them after the rebase.
W6_ENGINE = hasattr(tg, 'absences')
W6_ROWS = ('Q25',)
NEEDS_W6 = 'needs the W6 engine (feature/w6-absence): run after the rebase'


def validator():
    import jsonschema
    return jsonschema.Draft202012Validator(json.loads(SCHEMA.read_text()))


# --- the grid -------------------------------------------------------------------------------------------------------------

COLUMNS = ('B', 'RF', 'C', 'G', 'GC', 'CNT', 'PT', 'IX', 'BR')
RUN_COLUMNS = COLUMNS[:-1]  # BR is test_query_surface.cjs
GRID_START, GRID_END = '<!-- composition:start -->', '<!-- composition:end -->'
COUNTS_START, COUNTS_END = '<!-- composition-counts:start -->', '<!-- composition-counts:end -->'
VERDICT = re.compile(r'(A↑|A|S|D|NC|NO(?::[A-Z][A-Z0-9_]*)?|—|F[1-9]|R:[A-Z][A-Z0-9_]*)(?:@([a-z0-9.-]+))?')
KINDS = ('A', 'A↑', 'R', 'S', 'D', 'NC', 'NO', '—', 'F')


def between(text, start, end):
    assert text.count(start) == 1 and text.count(end) == 1, (start, end)
    return text.split(start, 1)[1].split(end, 1)[0]


def parse_grid(text):
    """({(row, column, case): verdict}, {row: feature}) from the doc's grid. `case` is '' for a cell's first verdict and the
    `@case` name for each other one; every verdict is a known token."""
    cells, features = {}, {}
    for line in between(text, GRID_START, GRID_END).splitlines():
        if not re.match(r'\| Q\d+ \|', line):
            continue
        parts = [p.strip() for p in line.strip().strip('|').split('|')]
        assert len(parts) == 2 + len(COLUMNS), line
        row, features[parts[0]] = parts[0], parts[1]
        for column, value in zip(COLUMNS, parts[2:]):
            for i, token in enumerate(x.strip() for x in value.split(' · ')):
                m = VERDICT.fullmatch(token)
                assert m and (m.group(2) is None) == (i == 0), (row, column, token)
                triple = (row, column, m.group(2) or '')
                assert triple not in cells, triple
                cells[triple] = m.group(1)
    return cells, features


def kind(verdict):
    return 'R' if verdict.startswith('R:') else 'NO' if verdict.startswith('NO:') else 'F' if re.fullmatch(r'F\d', verdict) else verdict


def grid_counts(cells):
    """The parser's counts: rows, cells, verdicts, sub-cases beyond each cell's first verdict, and each verdict kind."""
    kinds = collections.Counter(kind(v) for v in cells.values())
    assert set(kinds) <= set(KINDS), kinds
    n_cells = len({(r, c) for r, c, _ in cells})
    return {'rows': len({r for r, _, _ in cells}), 'cells': n_cells, 'verdicts': len(cells), 'sub-cases': len(cells) - n_cells,
            **{k: kinds[k] for k in KINDS}}


def counts_line(cells):
    """The doc's one line of counts, generated from the parser (the doc states no count by hand)."""
    c = grid_counts(cells)
    names = {'A': '`A`', 'A↑': '`A↑`', 'R': '`R:CODE`', 'S': '`S`', 'D': '`D`', 'NC': '`NC`', 'NO': '`NO`', '—': '`—`',
             'F': 'findings'}
    return (f"Parsed by `test_query_surface.py`: {c['rows']} rows, {c['cells']} cells, {c['verdicts']} verdicts "
            f"({c['sub-cases']} sub-cases beyond each cell's first): "
            + ', '.join(f'{c[k]} {v}' for k, v in names.items()) + '.')


def doc_grid():
    return parse_grid(DOC.read_text())


# --- the store ------------------------------------------------------------------------------------------------------------

_STORE = {}


def store():
    """The served store over the page cohort, started once for the module, outside the repository."""
    if 'ts' not in _STORE:
        _STORE['tmp'] = tempfile.mkdtemp(prefix='ptm-query-surface-')
        ts = st.TrajectoryStore(COHORT, _STORE['tmp']).start()
        status = ts.status()
        if not status.get('available'):
            raise AssertionError(f'the store did not start: {status}')
        _STORE['ts'] = ts
    return _STORE['ts']


def tearDownModule():
    if 'ts' in _STORE:
        _STORE.pop('ts').close()
    if 'tmp' in _STORE:
        shutil.rmtree(_STORE.pop('tmp'), ignore_errors=True)


def cohort_windows():
    """Every patient's window from birth to the last contact, in minutes."""
    out = {}
    for p in json.loads(COHORT.read_text())['patients']:
        birth = datetime.date.fromisoformat(p['birth_date'])
        last = datetime.date.fromisoformat(p['follow_up']['last_contact'])
        out[p['patient_id']] = {'start': 0, 'end': (last - birth).days * DAY}
    return out


def match(spec):
    return store().match(copy.deepcopy(spec))


def refusal(spec):
    """(code, by) of a refusal by name, or None for an answer."""
    try:
        match(spec)
    except st.RequestError as error:
        return str(error), error.by
    return None


def statuses(answer):
    return {r['patient_id']: r['status'] for r in answer['results']}


@contextlib.contextmanager
def post_pass(on):
    from patterns import store_conditions as sc
    with mock.patch.object(sc, 'COUNT_POST_PASS', on):
        yield


# --- item 2: the census ---------------------------------------------------------------------------------------------------

_CENSUS = {}


def page_cases():
    """The census and the template cases (`e3d_requests.cjs`, the page's translator run by node over the page cohort); the
    test is skipped without node."""
    if 'cases' not in _CENSUS:
        cases = []
        for name in ('census', 'templates'):
            try:
                out = subprocess.run([NODE, str(HERE / 'e3d_requests.cjs'), '--cohort', str(COHORT), '--set', name],
                                     check=True, capture_output=True, text=True, cwd=ROOT).stdout
            except OSError:
                raise unittest.SkipTest('node is not available')
            cases += json.loads(out)['cases']
        _CENSUS['cases'] = cases
    return _CENSUS['cases']


def body_of(case):
    return {k: case[k] for k in ('query', 'conditions', 'windows', 'index', 'index_anchor') if k in case}


def features_of(body):
    """The schema features a body uses, by name (the census's non-vacuity)."""
    out = set()
    conditions = body.get('conditions') or {}
    if conditions.get('profile'):
        out.add('profile:' + conditions['profile'].replace('execution-store-conditions-', ''))
    if body.get('index'):
        out.add('index')
    if body.get('index_anchor'):
        out.add('index_anchor')
    query = body['query']
    out |= {'relation:' + r['kind'] for r in query.get('relations', [])}
    out |= {'relaxation:' + x['kind'] for x in query.get('relaxations', []) + conditions.get('relaxations', [])}
    for raw in (conditions.get('steps') or {}).values():
        if 'count' in raw:
            out.add('count:window' if raw['count']['within'] == 'window' else 'count:span')
        out |= {name for name in ('occurrence', 'relative', 'gene', 'unit') if name in raw}
    return out


CENSUS_FEATURES = {'profile:1.1', 'profile:1.2', 'profile:1.3', 'profile:gene-1.0', 'profile:gene-coded-1.0', 'index',
                   'index_anchor', 'relation:after', 'relation:during', 'relaxation:widen_concept', 'relaxation:extend_max',
                   'relaxation:extend_grace', 'relaxation:widen_value', 'relaxation:widen_count', 'relaxation:widen_factor',
                   'count:window', 'count:span', 'occurrence', 'relative', 'gene', 'unit'}


class SchemaTests(unittest.TestCase):
    """Item 1: the schema is a valid Draft 2020-12 schema, named and versioned, and the wheel carries it."""

    def test_the_schema_is_valid_draft_2020_12(self):
        import jsonschema
        schema = json.loads(SCHEMA.read_text())
        jsonschema.Draft202012Validator.check_schema(schema)
        self.assertEqual(schema['$schema'], 'https://json-schema.org/draft/2020-12/schema')

    def test_its_id_and_api_version(self):
        schema = json.loads(SCHEMA.read_text())
        self.assertEqual(schema['$id'], SCHEMA_ID)
        self.assertEqual(schema['x-api-version'], API_VERSION)

    def test_the_wheel_lists_it(self):
        self.assertIn('patterns/_contracts/schemas/served-request.schema.json', json.loads(WHEEL.read_text())['files'])

    def test_its_top_level_keys_are_the_servers(self):
        schema = json.loads(SCHEMA.read_text())
        self.assertEqual(set(schema['properties']), st.REQUEST_KEYS)
        self.assertEqual(set(schema['required']), {'query', 'windows'})


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class CensusTests(unittest.TestCase):
    """Item 2: every request the page sends fits the schema, as sent and with `partial: true`; the census is not vacuous."""

    @staticmethod
    def check(cases):
        v = validator()
        bad, seen = [], set()
        for case in cases:
            body = body_of(case)
            seen |= features_of(body)
            for b in (body, {**body, 'partial': True}):
                errors = sorted(v.iter_errors(b), key=lambda e: len(list(e.absolute_path)))
                if errors:
                    bad.append((case['name'], case['setting'], list(errors[0].absolute_path), errors[0].message[:200]))
        return bad, seen

    def test_every_census_and_template_case_fits_the_schema(self):
        bad, seen = self.check(page_cases())
        self.assertEqual(bad, [])
        self.assertEqual(CENSUS_FEATURES - seen, set(), 'the census lost a feature the schema describes')

    def test_every_w4_census_case_fits_the_schema(self):
        """W4: the alternatives census (`w4_requests.cjs`: lists of 2, 3, 4 and 8, sibling variants, Blank chains) as sent and
        with `partial: true`; the list form is in it and the schema accepts every list."""
        try:
            out = subprocess.run([NODE, str(HERE / 'w4_requests.cjs'), '--cohort', str(COHORT)], check=True,
                                 capture_output=True, text=True, cwd=ROOT).stdout
        except OSError:
            self.skipTest('node is not available')
        cases = json.loads(out)['cases']
        self.assertGreater(len(cases), 600)
        bad, _ = self.check(cases)
        self.assertEqual(bad, [])
        sizes = {len(st['concept']) for c in cases for st in c['query']['steps'] if isinstance(st['concept'], list)}
        self.assertEqual(sizes, {2, 3, 4, 8}, 'the census lost a list size')


# --- item 3: agreement ----------------------------------------------------------------------------------------------------

def base_request():
    """A schema-valid request the server answers: two steps, an `after`, an Nth condition."""
    return {'query': {'profile': P, 'scope': 'any', 'budget': '1',
                      'steps': [{'id': 'A', 'concept': 'seizure', 'occurrence': 'any'}, {'id': 'B', 'concept': 'febrile_seizure'}],
                      'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0}], 'relaxations': []},
            'conditions': {'profile': 'execution-store-conditions-1.1', 'steps': {'B': {'occurrence': {'nth': 2}}}},
            'windows': cohort_windows()}


INDEX_A = {'rule': 'index_anchor_v1', 'start': {'step': 'A', 'offset': 0}, 'end': None}
REL_SHORT = {'relative': {'kind': 'rise', 'factor': '2', 'unit': '/month', 'floor': '1', 'baseline': {'previous': 2, 'within': 100}}}
GENE_COND = {'gene': {'report': 'first_not_negative', 'timed_by': 'recorded_at'}}


def put(path, value):
    """A change to a request: the value at `path` set."""
    def change(r):
        d = r
        for k in path[:-1]:
            d = d[k]
        d[path[-1]] = value
    return change


def add_relation(relation):
    return lambda r: r['query']['relations'].append(relation)


def widen_value(cost):
    return lambda r: r['conditions'].update(
        steps={'B': {'unit': 'kg', 'ge': '3'}},
        relaxations=[{'id': 'x', 'kind': 'widen_value', 'step': 'B', 'cost': cost, 'condition': {'unit': 'kg', 'ge': '2'}}])


# (change, code, by): rejected by the schema, refused by name by the server.
MALFORMED = {
    'a float time': (put(('windows', 'C001'), {'start': 0.5, 'end': 100}), 'TIME_MUST_BE_WHOLE_MINUTES', 'server'),
    'an extra top-level key': (put(('anchor_mode',), 'x'), 'REQUEST_FIELDS', 'server'),
    'both index sides null': (put(('index',), {'rule': 'index_anchor_v1', 'start': None, 'end': None}),
                              'INDEX_SIDE_MUST_NAME_A_STEP', 'server'),
    'index together with index_anchor': (lambda r: r.update(index=INDEX_A, index_anchor={'mode': 'point', 'reason': 'X'}),
                                         'INDEX_ANCHOR_AND_INDEX_TOGETHER', 'server'),
    'during from START': (add_relation({'id': 'd', 'kind': 'during', 'from': 'START', 'to': 'A'}), 'UNKNOWN_RELATION_STEP', 'store'),
    'a gene entry under 1.1': (put(('conditions', 'steps', 'A'), GENE_COND), 'INVALID_CONDITION', 'store'),
    'relative under 1.1': (put(('conditions', 'steps', 'A'), REL_SHORT), 'INVALID_CONDITION', 'store'),
    '1.3 without exclude_kinds': (put(('conditions', 'profile'), 'execution-store-conditions-1.3'), 'INVALID_CONDITIONS', 'store'),
    'a non-boolean partial': (put(('partial',), 1), 'PARTIAL_MUST_BE_BOOLEAN', 'server'),
    'an unknown scope': (put(('query', 'scope'), 'before'), 'UNSUPPORTED_SCOPE', 'store'),
    'an empty step list': (lambda r: r['query'].update(steps=[], relations=[]), 'NO_STEPS', 'store'),
    'a relation of unknown kind': (add_relation({'id': 'x', 'kind': 'before', 'from': 'A', 'to': 'B'}), 'UNSUPPORTED_RELATION', 'store'),
    'a non-string concept': (put(('query', 'steps', 0, 'concept'), 3), 'INVALID_CONCEPT', 'store'),
    'index.rule other than index_anchor_v1': (put(('index',), {**INDEX_A, 'rule': 'v2'}), 'INDEX_MUST_NAME_ITS_RULE_AND_SIDES',
                                              'server'),
    '{unit} alone': (put(('conditions', 'steps', 'B'), {'unit': 'kg'}), 'INVALID_CONDITION', 'store'),
    '{ge} alone': (put(('conditions', 'steps', 'B'), {'ge': '3'}), 'INVALID_CONDITION', 'store'),
    # Refused by the engine, by name (the coordinator's ruling at A1: not a lenience).
    'an extra key inside query': (put(('query', 'foo'), 1), 'UNKNOWN_QUERY_FIELD', 'store'),
}

# The known leniences (doc §8): the schema rejects, the server answers, and reads the spelling exactly.
LENIENCES = {
    'the cost spelling "1."': put(('query', 'budget'), '1.'),
    'a condition relaxation of cost "1."': widen_value('1.'),
    'the decimal spelling ".5"': put(('conditions', 'steps', 'B'), {'unit': 'kg', 'ge': '.5'}),
    'the decimal spelling "1e3"': put(('conditions', 'steps', 'B'), {'unit': 'kg', 'ge': '1e3'}),
    'the decimal spelling "+1"': put(('conditions', 'steps', 'B'), {'unit': 'kg', 'ge': '+1'}),
}

# The allowed direction (doc §8): the schema accepts, the server refuses by name.
SERVER_ONLY = {
    'a JSON number 1.0 as minutes': (put(('query', 'relations', 0, 'min'), 1.0), 'TIME_MUST_BE_WHOLE_MINUTES', 'server'),
    'a JSON number 1.0 as search_budget': (put(('query', 'search_budget'), 1.0), 'INVALID_SEARCH_BUDGET', 'store'),
    'eq with ge': (put(('conditions', 'steps', 'B'), {'unit': 'kg', 'eq': '3', 'ge': '1'}), 'INVALID_CONDITION', 'store'),
    'gt with ge': (put(('conditions', 'steps', 'B'), {'unit': 'kg', 'gt': '3', 'ge': '1'}), 'INVALID_CONDITION', 'store'),
    'a unit with a space': (put(('conditions', 'steps', 'B'), {'unit': ' kg', 'ge': '1'}), 'INVALID_CONDITION', 'store'),
    'a decimal of more than 64 characters': (put(('conditions', 'steps', 'B'), {'unit': 'kg', 'ge': '1' * 65}),
                                             'INVALID_CONDITION_VALUE', 'store'),
    'a condition on an unknown step': (put(('conditions', 'steps', 'Z'), {'occurrence': {'nth': 2}}), 'UNKNOWN_CONDITION_STEP', 'store'),
    'a relaxation on an unknown step': (lambda r: r['query']['relaxations'].append(
        {'id': 'w', 'kind': 'widen_concept', 'cost': '1', 'step': 'Z', 'concept': 'seizure'}), 'INVALID_RELAXATION_FIELDS', 'store'),
    'a hidden index step with occurrence any': (put(('index',), INDEX_A), 'INDEX_OCCURRENCE_UNSUPPORTED', 'store'),
    'a relative factor of 0': (put(('conditions',), {'profile': 'execution-store-conditions-1.2', 'steps': {
        'B': {'relative': {**REL_SHORT['relative'], 'factor': '0'}}}}), 'INVALID_FACTOR', 'store'),
}


def weight_request(ge):
    """The weights at or above `ge` kg: a value condition that splits the cohort."""
    return {'query': {'profile': P, 'scope': 'any', 'budget': '0', 'steps': [{'id': 'W', 'concept': 'weight', 'occurrence': 'any'}],
                      'relations': [], 'relaxations': []},
            'conditions': {'profile': 'execution-store-conditions-1.1', 'steps': {'W': {'unit': 'kg', 'ge': ge}}},
            'windows': cohort_windows()}


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class AgreementTests(unittest.TestCase):
    """Item 3: the schema and the server on malformed bodies; each refusal's code is the server's `refusal_code`."""

    def setUp(self):
        self.v = validator()

    @staticmethod
    def body(change):
        r = base_request()
        change(r)
        return r

    def test_the_base_request_is_valid_and_answered(self):
        r = base_request()
        self.assertTrue(self.v.is_valid(r))
        self.assertIsNone(refusal(r))

    def test_each_malformed_body_is_rejected_by_both_by_name(self):
        self.assertEqual(len(MALFORMED), 17)
        for name, (change, code, by) in MALFORMED.items():
            with self.subTest(name):
                r = self.body(change)
                self.assertFalse(self.v.is_valid(r), 'the schema accepts it')
                with self.assertRaises(st.RequestError) as caught:
                    match(r)
                self.assertEqual((str(caught.exception), caught.exception.by), (code, by))
                self.assertEqual(st.refusal_code(caught.exception), code)

    def test_the_known_leniences_the_schema_rejects_and_the_server_answers(self):
        for name, change in LENIENCES.items():
            with self.subTest(name):
                r = self.body(change)
                self.assertFalse(self.v.is_valid(r))
                self.assertIsNone(refusal(r), 'the server refuses it now: drop it from docs/query-surface.md §8')

    def test_the_lenient_spellings_are_read_exactly(self):
        for given, plain in (('1.5e1', '15'), ('+15', '15'), ('.5', '0.5')):
            with self.subTest(given):
                a, b = statuses(match(weight_request(given))), statuses(match(weight_request(plain)))
                self.assertEqual(a, b)
        split = statuses(match(weight_request('15')))
        self.assertGreater(len(set(split.values())), 1, 'the value condition does not split the cohort')
        cost = lambda c: statuses(match(self.body(put(('query', 'budget'), c))))  # noqa: E731
        self.assertEqual(cost('1.'), cost('1'))

    def test_what_only_the_server_refuses(self):
        for name, (change, code, by) in SERVER_ONLY.items():
            with self.subTest(name):
                r = self.body(change)
                self.assertTrue(self.v.is_valid(r), 'the schema rejects it now: move it to MALFORMED')
                self.assertEqual(refusal(r), (code, by))

    def test_f5_a_negative_cost_is_refused(self):
        """F5 (doc §5), fixed: `trajectory_graph._cost` refuses a negative integer cost, so a relaxation of cost -1 (a
        condition relaxation's included) or a budget of -1 is `INVALID_COST` (the grid's Q6 cells pin it on every route)."""
        for r in (self.body(widen_value(-1)), self.body(put(('query', 'budget'), -1))):
            self.assertFalse(self.v.is_valid(r))
            self.assertEqual(refusal(r), ('INVALID_COST', 'store'))

    def test_f6_a_query_without_relations_is_refused_by_name(self):
        """F6 (doc §5), fixed: `check_request` refuses a query without `relations`, `RELATIONS_REQUIRED` (`by: server`); it
        was a KeyError in `store_parity.to_micros`, answered 500 INTERNAL_ERROR. The schema requires the key."""
        r = base_request()
        del r['query']['relations']
        r['conditions'] = None
        self.assertFalse(self.v.is_valid(r))
        self.assertEqual(refusal(r), ('RELATIONS_REQUIRED', 'server'))
        with self.assertRaises(st.RequestError) as caught:
            match(r)
        self.assertEqual(st.refusal_code(caught.exception), 'RELATIONS_REQUIRED')

    def test_f7_non_ascii_digits_in_a_cost_are_refused(self):
        """F7 (doc §5), fixed: `trajectory_graph._cost` refuses a cost with a non-ASCII digit, `INVALID_COST` (`"²"` was a
        ValueError with no code, answered 500, and `"١"` was read as 1)."""
        for cost in ('²', '١'):
            r = self.body(put(('query', 'budget'), cost))
            self.assertFalse(self.v.is_valid(r))
            self.assertEqual(refusal(r), ('INVALID_COST', 'store'))
        r = self.body(widen_value('²'))
        self.assertEqual(refusal(r), ('INVALID_COST', 'store'))



# --- W5: end points and durations in the schema, and the server's refusals ------------------------------------------------

def w5_request(relation=None, duration=None, windows=None):
    """A request with no conditions: a carbamazepine course (A), then a seizure (B), with one relation and a duration on A."""
    a = {'id': 'A', 'concept': 'carbamazepine', 'occurrence': 'any'}
    if duration is not None:
        a['duration'] = duration
    return {'query': {'profile': P, 'scope': 'any', 'budget': '0', 'steps': [a, {'id': 'B', 'concept': 'seizure'}],
                      'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0, **(relation or {})}],
                      'relaxations': []},
            'conditions': None, 'windows': cohort_windows() if windows is None else windows}


# (relation keys or duration, schema accepts, refusal (code, by) or None): the schema is structural, the server semantic.
W5_RELATIONS = {
    'an end point read from A': ({'from_point': 'end'}, True, None),
    'an end point read to B': ({'to_point': 'end'}, True, None),
    'an explicit start': ({'from_point': 'start', 'to_point': 'start'}, True, None),
    'a point that is neither start nor end': ({'from_point': 'middle'}, False, ('INVALID_RELATION_POINT', 'store')),
    'a non-string point': ({'to_point': 1}, False, ('INVALID_RELATION_POINT', 'store')),
    'an end point on START': ({'from': 'START', 'from_point': 'end'}, True, ('POINT_ON_ANCHOR', 'store')),
    'an end point on END': ({'to': 'END', 'to_point': 'end'}, True, ('POINT_ON_ANCHOR', 'store')),
}
W5_DURATIONS = {
    'a maximum only': ({'max': 90 * DAY}, True, None),
    'a minimum only': ({'min': DAY}, True, None),
    'both bounds': ({'min': DAY, 'max': 90 * DAY}, True, None),
    'a minimum above the maximum': ({'min': 2 * DAY, 'max': DAY}, True, ('INVALID_DURATION', 'store')),
    'no bound': ({}, False, ('INVALID_DURATION', 'store')),
    'a negative minimum': ({'min': -1}, False, ('INVALID_DURATION', 'store')),
    'an unknown key': ({'max': DAY, 'exact': 1}, False, ('INVALID_DURATION', 'store')),
    'a non-integer bound as a JSON number': ({'max': 1.5}, False, ('TIME_MUST_BE_WHOLE_MINUTES', 'server')),
}


class W5SchemaTests(unittest.TestCase):
    """The schema at 1.2.0 (roadmap W5): `from_point` and `to_point` on `after`, `duration` on a step. No engine needed."""

    def setUp(self):
        self.v = validator()

    def test_the_new_keys_are_in_the_schema_and_only_where_they_belong(self):
        schema = json.loads(SCHEMA.read_text())
        after_branch = next(r for r in schema['$defs']['relation']['oneOf'] if r['properties']['kind'] == {'const': 'after'})
        during_branch = next(r for r in schema['$defs']['relation']['oneOf'] if r['properties']['kind'] == {'const': 'during'})
        for key in ('from_point', 'to_point'):
            self.assertEqual(after_branch['properties'][key]['enum'], ['start', 'end'])
            self.assertNotIn(key, during_branch['properties'])
        self.assertIn('duration', schema['$defs']['step']['properties'])

    def test_each_relation_form_as_the_schema_judges_it(self):
        for name, (relation, accepted, _) in W5_RELATIONS.items():
            with self.subTest(name):
                self.assertEqual(self.v.is_valid(w5_request(relation, windows={})), accepted)

    def test_each_duration_as_the_schema_judges_it(self):
        for name, (duration, accepted, _) in W5_DURATIONS.items():
            with self.subTest(name):
                self.assertEqual(self.v.is_valid(w5_request(duration=duration, windows={})), accepted)

    def test_a_point_on_a_during_relation_is_rejected(self):
        r = w5_request(windows={})
        r['query']['relations'] = [{'id': 'd', 'kind': 'during', 'from': 'A', 'to': 'B', 'from_point': 'end'}]
        self.assertFalse(self.v.is_valid(r))


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
@unittest.skipUnless(W5_ENGINE, NEEDS_W5)
class W5AgreementTests(unittest.TestCase):
    """The server's refusals of the W5 keys by name, where the schema accepts or rejects them (`W5_RELATIONS`,
    `W5_DURATIONS`); every other form is answered. Needs the W5 engine and store."""

    def test_each_relation_form_is_answered_or_refused_by_name(self):
        for name, (relation, _, expected) in W5_RELATIONS.items():
            with self.subTest(name):
                self.assertEqual(refusal(w5_request(relation)), expected)

    def test_each_duration_is_answered_or_refused_by_name(self):
        for name, (duration, _, expected) in W5_DURATIONS.items():
            with self.subTest(name):
                self.assertEqual(refusal(w5_request(duration=duration)), expected)

    def test_an_explicit_start_answers_as_leaving_it_out(self):
        plain = statuses(match(w5_request()))
        self.assertEqual(statuses(match(w5_request({'from_point': 'start', 'to_point': 'start'}))), plain)
        self.assertEqual(statuses(match(w5_request({'from': 'START', 'from_point': 'start'}))),
                         statuses(match(w5_request({'from': 'START'}))))

    def test_the_reserved_prefix_is_refused_on_the_served_path(self):
        r = w5_request({'from_point': 'end'})
        r['query']['steps'][0]['concept'] = 'with-end:carbamazepine'
        self.assertEqual(refusal(r), ('RESERVED_CONCEPT_PREFIX', 'store'))


# --- W6: absences in the schema, and the server's refusals ---------------------------------------------------------------

def absent(rid, a, b, concept, from_point=None, to_point=None):
    r = {'id': rid, 'kind': 'absent', 'from': a, 'to': b, 'concept': concept}
    if from_point is not None:
        r['from_point'] = from_point
    if to_point is not None:
        r['to_point'] = to_point
    return r


def w6_request(absence=None, relations=None, windows=None):
    """A request with no conditions: the first seizure (A), status epilepticus (B), A before B, and one absence of
    anti-seizure medicine from A to B (`absence` replaces keys of it; `relations` replaces the whole list)."""
    return {'query': {'profile': P, 'scope': 'any', 'budget': '0',
                      'steps': [{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'B', 'concept': 'status_epilepticus'}],
                      'relations': relations if relations is not None else
                      [after('r', 'A', 'B'), {**absent('n', 'A', 'B', 'antiseizure'), **(absence or {})}],
                      'relaxations': []},
            'conditions': None, 'windows': cohort_windows() if windows is None else windows}


# (keys of the absence, schema accepts, refusal (code, by) or None). The schema is structural, the server semantic.
W6_ABSENCES = {
    'a plain absence': ({}, True, None),
    'a list of alternatives': ({'concept': ['antiseizure', 'carbamazepine']}, True, None),
    'from START to END': ({'from': 'START', 'to': 'END'}, True, None),
    'an end point read from A': ({'from_point': 'end'}, True, None),
    'an explicit start': ({'from_point': 'start', 'to_point': 'start'}, True, None),
    'no concept': ({'concept': None}, False, None),
    'a one-element list': ({'concept': ['antiseizure']}, False, None),
    'a minimum': ({'min': 0}, False, ('INVALID_RELATION_FIELDS', 'store')),
    'a maximum': ({'max': DAY}, False, ('INVALID_RELATION_FIELDS', 'store')),
    'a grace': ({'grace': 0}, False, ('INVALID_RELATION_FIELDS', 'store')),
    'a point that is neither start nor end': ({'from_point': 'middle'}, False, ('INVALID_RELATION_POINT', 'store')),
    'an end point on START': ({'from': 'START', 'from_point': 'end'}, True, ('POINT_ON_ANCHOR', 'store')),
    'the same end twice': ({'to': 'A'}, True, ('DEGENERATE_RELATION', 'store')),
    'a reserved prefix': ({'concept': ['any-of:antiseizure', 'valproate']}, True, ('RESERVED_CONCEPT_PREFIX', 'store')),   # the list makes it a request with alternatives, where the prefix is reserved
}


def w6_absence_request(keys):
    r = w6_request()
    absence = r['query']['relations'][1]
    absence.update(keys)
    for k in [k for k, v in absence.items() if v is None]:
        del absence[k]
    return r


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class W6SchemaTests(unittest.TestCase):
    """The schema at 1.3.0 (roadmap W6): the relation kind `absent`. No engine needed."""

    def setUp(self):
        self.v = validator()

    def test_the_kind_is_a_third_relation_branch_with_its_own_keys(self):
        schema = json.loads(SCHEMA.read_text())
        branches = {r['properties']['kind']['const']: r for r in schema['$defs']['relation']['oneOf']}
        self.assertEqual(set(branches), {'after', 'during', 'absent'})
        absent_branch = branches['absent']
        self.assertEqual(set(absent_branch['properties']), {'id', 'kind', 'from', 'to', 'concept', 'from_point', 'to_point'})
        self.assertEqual(set(absent_branch['required']), {'id', 'kind', 'from', 'to', 'concept'})
        for key in ('min', 'max', 'grace'):
            self.assertNotIn(key, absent_branch['properties'])
        self.assertEqual(absent_branch['properties']['from_point']['enum'], ['start', 'end'])

    def test_each_absence_form_as_the_schema_judges_it(self):
        for name, (keys, accepted, _) in W6_ABSENCES.items():
            with self.subTest(name):
                self.assertEqual(self.v.is_valid(w6_absence_request(keys)), accepted)

    def test_an_absence_with_an_unknown_kind_or_field_is_rejected(self):
        r = w6_request()
        r['query']['relations'][1]['kind'] = 'absence'
        self.assertFalse(self.v.is_valid(r))
        r = w6_request()
        r['query']['relations'][1]['within'] = 5
        self.assertFalse(self.v.is_valid(r))

    def test_the_other_relations_are_judged_as_before(self):
        r = w6_request(relations=[after('r', 'A', 'B', 0, DAY), during('d', 'A', 'B')])
        self.assertTrue(self.v.is_valid(r))
        r = w6_request(relations=[{**during('d', 'A', 'B'), 'concept': 'antiseizure'}])
        self.assertFalse(self.v.is_valid(r))


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
@unittest.skipUnless(W6_ENGINE, NEEDS_W6)
class W6AgreementTests(unittest.TestCase):
    """The server's refusals of an absence by name, where the schema accepts or rejects it (`W6_ABSENCES`); every other form
    is answered. Needs the W6 engine and store."""

    def test_each_absence_form_is_answered_or_refused_by_name(self):
        for name, (keys, accepted, expected) in W6_ABSENCES.items():
            if expected is None and not accepted:
                continue  # the schema rejects it and the server names nothing for it
            with self.subTest(name):
                self.assertEqual(refusal(w6_absence_request(keys)), expected)

    def test_an_explicit_start_answers_as_leaving_it_out(self):
        self.assertEqual(statuses(match(w6_absence_request({'from_point': 'start', 'to_point': 'start'}))),
                         statuses(match(w6_request())))

    def test_an_absence_only_removes_bindings(self):
        """A patient the twin (the request without the absence) does not match as exact or possible does not match with it."""
        with_absence = statuses(match(w6_request()))
        twin = statuses(match(w6_request(relations=[after('r', 'A', 'B')])))
        for pid, status in with_absence.items():
            if twin[pid] == 'none':
                self.assertEqual(status, 'none', pid)
            if twin[pid] == 'possible':
                self.assertIn(status, ('possible', 'none', 'unresolved'), pid)

    def test_an_absence_with_an_anchor_end_beside_an_index_block_is_refused_by_the_server(self):
        spec = ask('IX', [s('A', 'seizure')], [absent('n', 'START', 'A', 'antiseizure')])
        self.assertEqual(refusal(spec), ('INDEX_WINDOW_ABSENCE_UNSUPPORTED', 'server'))
        self.assertNotEqual((refusal(without_index(spec)) or ('',))[0], 'INDEX_WINDOW_ABSENCE_UNSUPPORTED')
        steps_only = ask('IX', [s('A', 'seizure'), s('B', 'status_epilepticus')], [absent('n', 'A', 'B', 'antiseizure')])
        self.assertIsNone(refusal(steps_only))

    def test_an_absence_names_no_relaxation(self):
        r = w6_request()
        r['query']['relaxations'] = [extend('1', rid='n')]
        self.assertEqual(refusal(r), ('UNKNOWN_RELAXATION_RELATION', 'store'))

    def test_an_absence_refused_on_a_conditioned_endpoint(self):
        self.assertEqual(refusal(w6_conditioned('B')), ('ABSENCE_ON_CONDITIONED_STEP', 'store'))


# --- item 4: the table's cells --------------------------------------------------------------------------------------------
#
# Each routed column's request is built by `ask` from steps, relations, relaxations and step conditions:
#   B   no conditions, or profile 1.1 (1.0 where a cell says so)      RF  profile 1.2
#   C   profile 1.3, coded only                                       G   profile gene-1.0, with the gene step G
#   GC  profile gene-coded-1.0, coded only, with the gene step G      IX  as B, with an `index` block: the hidden step
#                                                                         @index_start (the first seizure by default)
#                                                                         placing the period's start
# RF and the gene profiles refuse an empty `steps`, so RF's request carries the keeper K (a height of at least 0 cm, which
# every patient has) when it has no other condition. The CNT column adds the counted companion N (at least two Dravet
# diagnoses within the window) to a B request without a count of its own: the post-pass decides some of its patients. PT
# asks with `partial: true`.

ROUTED = ('B', 'RF', 'C', 'G', 'GC')
PROFILES = {'B': 'execution-store-conditions-1.1', 'RF': 'execution-store-conditions-1.2', 'C': 'execution-store-conditions-1.3',
            'G': 'execution-store-conditions-gene-1.0', 'GC': 'execution-store-conditions-gene-coded-1.0'}
CODED = ('C', 'GC')
GENE_STEP = {'id': 'G', 'concept': 'gene:SCN1A', 'occurrence': 'any'}
KEEPER = ({'id': 'K', 'concept': 'height', 'occurrence': 'any'}, {'unit': 'cm', 'ge': '0'})
COMPANION = ({'id': 'N', 'concept': 'dravet', 'occurrence': 'any'}, {'count': {'at_least': 2, 'within': 'window'}})
HIDDEN = '@index_start'
# Diff rows (§6.3): their `A` cells in B to GC and IX differ from the request with the feature removed.
DIFF_ROWS = ('Q2', 'Q6', 'Q8', 'Q9', 'Q10', 'Q11', 'Q12', 'Q13', 'Q14', 'Q15', 'Q16', 'Q17', 'Q22', 'Q23', 'Q24', 'Q25', 'Q26')
DIFF_COLUMNS = ROUTED + ('IX',)
NONMATCH = ('none', 'not_comparable')


def s(sid, concept, occurrence='any'):
    return {'id': sid, 'concept': concept, 'occurrence': occurrence}


def after(rid, a, b, lo=0, hi=None, from_point=None, to_point=None):
    r = {'id': rid, 'kind': 'after', 'from': a, 'to': b, 'min': lo}
    if hi is not None:
        r['max'] = hi
    if from_point is not None:
        r['from_point'] = from_point
    if to_point is not None:
        r['to_point'] = to_point
    return r


def during(rid, a, b, grace=0):
    return {'id': rid, 'kind': 'during', 'from': a, 'to': b, 'grace': grace}


def ask(column, steps, relations=(), relaxations=(), conds=None, crelax=None, scope='any', budget='0', profile=None,
        windows=None, hidden=None, gene=None, **extra):
    """The served request for `column`: the route's profile, the gene step for G and GC, the keeper for RF, the companion for
    CNT, the index block for IX, `partial: true` for PT. `hidden` = (concept, occurrence, conditions) of the hidden step."""
    steps, relations, conds = list(steps), list(relations), dict(conds or {})
    route = {'CNT': 'B', 'PT': 'B', 'IX': 'B'}.get(column, column)
    gene = route in ('G', 'GC') if gene is None else gene
    if gene:
        steps.append(GENE_STEP)
        conds['G'] = GENE_COND
    if column == 'CNT' and not any('count' in x for x in conds.values()):  # a counted step of its own needs none
        steps.append(COMPANION[0])
        conds['N'] = COMPANION[1]
    if route == 'RF' and not conds:
        steps.append(KEEPER[0])
        conds['K'] = KEEPER[1]
    if column == 'IX':
        concept, occurrence, hidden_cond = hidden or ('seizure', 'first', None)
        users = [x['id'] for x in steps]
        steps.append(s(HIDDEN, concept, occurrence))
        relations += [after(f'index:scope-start:{u}', HIDDEN, u) for u in users]
        if hidden_cond:
            conds[HIDDEN] = hidden_cond
    if profile is None and column in ('CNT', 'PT', 'IX'):  # the profile a relative or gene condition needs
        if any('gene' in x for x in conds.values()):
            profile = PROFILES['G']
        elif any('relative' in x for x in conds.values()) or any(x['kind'] == 'widen_factor' for x in crelax or ()):
            profile = PROFILES['RF']
    profile = profile or PROFILES[route]
    conditions = None
    if conds or crelax or route in CODED or profile != PROFILES[route]:
        conditions = {'profile': profile, 'steps': conds}
        if route in CODED:
            conditions['exclude_kinds'] = ['mention']
        if crelax:
            conditions['relaxations'] = list(crelax)
    spec = {'query': {'profile': P, 'scope': scope, 'budget': budget, 'steps': steps, 'relations': relations,
                      'relaxations': list(relaxations)},
            'conditions': conditions, 'windows': cohort_windows() if windows is None else windows}
    if column == 'IX':
        spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': HIDDEN, 'offset': 0}, 'end': None}
    if column == 'PT':
        spec['partial'] = True
    spec.update(extra)
    return spec


def cell(spec, without=None, **more):
    return {'spec': spec, 'without': without, **more}


def refused(spec, code, by='store'):
    return {'spec': spec, 'code': code, 'by': by}


DRAVET = s('B', 'dravet')
FEBRILE = s('A', 'febrile_seizure')
SCB = s('B', 'sodium_channel_blocker')
ASM = s('B', 'antiseizure')
SEIZURE = s('A', 'seizure')
WEIGHT = s('M', 'weight')
FREQ = s('M', 'seizure_frequency')
RISE = {'relative': {'kind': 'rise', 'factor': '2', 'unit': '/month', 'floor': '1', 'baseline': {'previous': 2, 'within': 108000}}}
YEAR = 365 * DAY


def rise(factor):
    return {'relative': {**RISE['relative'], 'factor': factor}}


def extend(cost, rid='r', limit=3650 * DAY):
    return {'id': 'x', 'kind': 'extend_max', 'cost': cost, 'relation': rid, 'max': limit}


def widen(step, concept, cost, xid='w'):
    return {'id': xid, 'kind': 'widen_concept', 'cost': cost, 'step': step, 'concept': concept}


# One function per row: the request for a column, with the feature (`on`) or without it.
def q1(c, on=True):
    return ask(c, [SEIZURE])


def q2(c, on=True):
    return ask(c, [s('A', 'seizure', 'first' if on else 'any'), ASM], [after('r', 'A', 'B', 0, 30 * DAY)])


def q3(c, on=True):
    return ask(c, [FEBRILE, SCB], [after('r', 'A', 'B', 0, 30 * DAY)] if on else [])


def q4(c, on=True):
    return ask(c, [SCB, SEIZURE], [during('d', 'B', 'A')] if on else [])


def q5(c, on=True):
    windows = {pid: {'start': 0, 'end': 2 * YEAR} for pid in cohort_windows()}
    return ask(c, [SEIZURE, DRAVET], [after('r', 'A', 'B')], scope='within' if on else 'any', windows=windows)


def q6(c, on=True):
    return ask(c, [s('A', 'febrile_seizure', 'first'), DRAVET], [after('r', 'A', 'B', 0, 30 * DAY)],
               [extend('1')] if on else [], budget='1' if on else '0')


def q7(c, on=True):
    chain = [after('r1', 'A', 'B', DAY), after('r2', 'B', 'C', DAY)] + ([after('r3', 'C', 'G')] if c in ('G', 'GC') else [])
    spec = ask(c, [s('A', 'seizure'), s('B', 'seizure'), s('C', 'seizure')], chain)
    if on:
        spec['query']['search_budget'] = 5
    return spec


def q8(c, on=True):
    return ask(c, [SEIZURE, WEIGHT], [after('r', 'A', 'M')], conds={'M': {'unit': 'kg', 'ge': '15'}} if on else None)


def q9(c, on=True):
    return ask(c, [SEIZURE, WEIGHT], [after('r', 'A', 'M')], conds={'M': {'unit': 'kg', 'ge': '25'}},
               crelax=[{'id': 'v', 'kind': 'widen_value', 'step': 'M', 'cost': '0.5', 'condition': {'unit': 'kg', 'ge': '15'}}] if on else None,
               budget='1' if on else '0')


def q10(c, on=True):
    return ask(c, [SEIZURE, SCB], [after('r', 'A', 'B')], conds={'A': {'occurrence': {'nth': 3}}} if on else None)


def q11(c, on=True):
    return ask(c, [SEIZURE, SCB], [after('r', 'A', 'B')],
               conds={'A': {'count': {'at_least': 3, 'within': {'span': 30 * DAY}}}} if on else None)


def q12(c, on=True):
    return ask(c, [SEIZURE, SCB], [after('r', 'A', 'B')], conds={'A': {'count': {'at_least': 5, 'within': 'window'}}} if on else None)


def q13(c, on=True):
    # IX: a count within the window beside an index block is refused (F2), so IX counts within a span as long as the window
    within = {'span': 10 * YEAR} if c == 'IX' else 'window'
    return ask(c, [SEIZURE, SCB], [after('r', 'A', 'B')], conds={'A': {'count': {'at_least': 8, 'within': within}}},
               crelax=[{'id': 'n', 'kind': 'widen_count', 'step': 'A', 'cost': '0.5', 'at_least': 4}] if on else None,
               budget='1' if on else '0')


def q14(c, on=True):
    return ask(c, [ASM, FREQ], [after('r', 'B', 'M')], conds={'M': RISE} if on else None)


def q15(c, on=True):
    return ask(c, [ASM, FREQ], [after('r', 'B', 'M')], conds={'M': rise('3')},
               crelax=[{'id': 'f', 'kind': 'widen_factor', 'step': 'M', 'cost': '0.5', 'factor': '1.5'}] if on else None,
               budget='1' if on else '0')


def q16(c, on=True):
    """The gene step G with its gene condition; without it, G is a plain step of its concept under the profile without gene
    steps (1.1 for G, 1.3 for GC)."""
    if on:
        return ask(c, [s('A', 'seizure', 'first')], [after('r', 'A', 'G', 0, 5 * YEAR)], gene=True)
    plain = {'G': 'B', 'GC': 'C'}.get(c, c)
    return ask(plain, [s('A', 'seizure', 'first'), GENE_STEP], [after('r', 'A', 'G', 0, 5 * YEAR)], gene=False)


def q17(c, on=True):
    """`exclude_kinds: ["mention"]`: 1.3 (or gene-coded); without it, the same request with no conditions (or gene-1.0)."""
    if c == 'GC':
        return ask('GC' if on else 'G', [s('A', 'dravet', 'first'), s('B', 'seizure')], [after('r', 'A', 'B')])
    if c == 'C':
        return ask('C' if on else 'B', [s('A', 'dravet', 'first'), s('B', 'seizure')], [after('r', 'A', 'B')])
    spec = ask(c, [s('A', 'dravet', 'first'), s('B', 'seizure')], [after('r', 'A', 'B')], profile=PROFILES['C'] if on else None)
    if on:
        spec['conditions']['exclude_kinds'] = ['mention']
    return spec


def q18(c, on=True):
    windows = cohort_windows()
    if on:
        pids = sorted(windows)
        for pid in pids[::4]:
            windows[pid] = None
        for pid in pids[1::4]:
            windows[pid] = {'start': 0, 'end': 2 * YEAR}
    return ask(c, [FEBRILE, SCB], [after('r', 'A', 'B')], windows=windows)


def q19(c, on=True):
    """An index block on a routed column: the hidden first seizure placing the start (IX's own rewrite, routed as the column)."""
    spec = ask(c, [FEBRILE, SCB], [after('r', 'A', 'B')])
    if on:
        q = spec['query']
        q['steps'].append(s(HIDDEN, 'seizure', 'first'))
        q['relations'] += [after(f'index:scope-start:{u}', HIDDEN, u) for u in ('A', 'B')]
        spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': HIDDEN, 'offset': 0}, 'end': None}
        if c == 'CNT':   # the companion count may not be within the window beside an index block (F2)
            spec['conditions']['steps']['N'] = {'count': {**COMPANION[1]['count'], 'within': {'span': 10 * YEAR}}}
    return spec


def q21(c, on=True):
    spec = ask(c, [FEBRILE, SCB], [after('r', 'A', 'B', 0, YEAR)])
    if on:
        spec['partial'] = True
    return spec


def q22(c, on=True):
    """Step alternatives (W4): the first status epilepticus or febrile seizure, then a sodium channel blocker within 30 days;
    without the feature, the step's first alternative alone."""
    return ask(c, [s('A', ALTERNATIVES if on else ALTERNATIVES[0], 'first'), SCB], [after('r', 'A', 'B', 0, 30 * DAY)])


ALTERNATIVES = ['status_epilepticus', 'febrile_seizure']


def q23(c, on=True):
    """Relation end points (W5): a seizure 0 to 30 days after a carbamazepine course stopped; without the feature, after it
    started (the same relation read from the start)."""
    return ask(c, [s('A', 'carbamazepine'), s('B', 'seizure')],
               [after('r', 'A', 'B', 0, 30 * DAY, from_point='end' if on else None)])


def q24(c, on=True):
    """Step duration (W5): a seizure after a carbamazepine course that lasted at most 90 days; without it, any course."""
    a = s('A', 'carbamazepine')
    if on:
        a['duration'] = {'max': 90 * DAY}
    return ask(c, [a, s('B', 'seizure')], [after('r', 'A', 'B', 0)])


def q25(c, on=True):
    """Absence (W6): the first seizure, then status epilepticus, with no anti-seizure medicine recorded between them; without
    it, the same two steps in the same order."""
    relations = [after('r', 'A', 'B')] + ([absent('n', 'A', 'B', 'antiseizure')] if on else [])
    return ask(c, [s('A', 'seizure', 'first'), s('B', 'status_epilepticus')], relations)



def neg(sid, concept, occurrence='any'):
    return {**s(sid, concept, occurrence), 'polarity': 'absent'}


def q26(c, on=True):
    """Documented absence (W17): a febrile seizure, then developmental regression documented absent after it; without the
    feature, developmental regression recorded after it (the same step, positive)."""
    return ask(c, [FEBRILE, neg('D', 'dev_regression') if on else s('D', 'dev_regression')], [after('r', 'A', 'D')])


ROWS = {'Q1': q1, 'Q2': q2, 'Q3': q3, 'Q4': q4, 'Q5': q5, 'Q6': q6, 'Q7': q7, 'Q8': q8, 'Q9': q9, 'Q10': q10, 'Q11': q11,
        'Q12': q12, 'Q13': q13, 'Q14': q14, 'Q15': q15, 'Q16': q16, 'Q17': q17, 'Q18': q18, 'Q19': q19, 'Q21': q21, 'Q22': q22, 'Q23': q23, 'Q24': q24, 'Q25': q25, 'Q26': q26}
# Rows whose feature, once removed, leaves the request of another row or of none (§6.3): no `without`.
NO_WITHOUT = ('Q1', 'Q19', 'Q21')


def with_kinds(spec, kinds):
    spec['conditions']['exclude_kinds'] = kinds
    return spec


def f5_request(c, negative=True):
    """F5: an `extend_max` of cost 1 at budget 0, with (`negative`) or without a `widen_concept` of cost -1 beside it."""
    return ask(c, [s('A', 'febrile_seizure', 'first'), DRAVET], [after('r', 'A', 'B', 0, 30 * DAY)],
               [extend('1')] + ([widen('A', 'seizure', -1)] if negative else []), budget='0')


def hidden_request(concept, occurrence, conds=None, column='IX', profile=None):
    """A request whose hidden step @index_start (`concept`, `occurrence`) carries `conds`, before a user seizure."""
    return ask(column, [SEIZURE], hidden=(concept, occurrence, conds), profile=profile)


def f1_request():
    """F1 (probe A): the period's end at the first weight of at least 15 kg; a seizure before it."""
    spec = ask('B', [SEIZURE, s('@index_end', 'weight', 'first')],
               [after('r', 'A', '@index_end'), after('index:followed', '@index_end', 'END')],
               conds={'@index_end': {'unit': 'kg', 'ge': '15'}})
    spec['index'] = {'rule': 'index_anchor_v1', 'start': None, 'end': {'step': '@index_end', 'offset': 0}}
    return spec


def f2_request():
    """F2 (probe B): at least three seizures within the window, the period's start at the first Dravet diagnosis, coded only."""
    spec = ask('C', [s('X', 'seizure')], conds={'X': {'count': {'at_least': 3, 'within': 'window'}}})
    spec['query']['steps'].insert(0, s(HIDDEN, 'dravet', 'first'))
    spec['query']['relations'].append(after('index:scope-start:X', HIDDEN, 'X'))
    spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': HIDDEN, 'offset': 0}, 'end': None}
    return spec


def f3_request():
    """F3 (probe C): a user step identical to the hidden first febrile seizure (c2 merges them), and a `widen_concept` naming
    the hidden step."""
    spec = ask('B', [s('A', 'febrile_seizure', 'first'), DRAVET, s(HIDDEN, 'febrile_seizure', 'first')],
               [after('r', 'A', 'B'), after('index:scope-start:B', HIDDEN, 'B')], [widen(HIDDEN, 'seizure', '0.5')], budget='1')
    spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': HIDDEN, 'offset': 0}, 'end': None}
    return spec


def f4_request():
    """F4 (review probe S1): the hidden first Dravet diagnosis widened to DEE (cost 0.5, budget 1), a seizure after it."""
    spec = ask('B', [s(HIDDEN, 'dravet', 'first'), s('X', 'seizure')], [after('index:scope-start:X', HIDDEN, 'X')],
               [widen(HIDDEN, 'dee', '0.5', xid=f'node:{HIDDEN}')], budget='1')
    spec['index'] = {'rule': 'index_anchor_v1', 'start': {'step': HIDDEN, 'offset': 0}, 'end': None}
    return spec


def w5_conditioned(column, feature, count=False):
    """A step that reads its end (an end point out of A, or a duration on A) and carries a condition entry: a value
    condition on a medicine step, or (`count`) a count on it."""
    a = s('A', 'carbamazepine')
    if 'from_point' not in feature:
        a['duration'] = {'min': DAY}
    cond = {'count': {'at_least': 2, 'within': 'window'}} if count else {'unit': 'mg', 'ge': '1'}
    return ask(column, [a, s('B', 'seizure')], [after('r', 'A', 'B', 0, 30 * DAY, **feature)], conds={'A': cond})


def w5_gene_step(column, feature):
    """The gene step G (the route's own, with its gene condition) reads its end: an end point out of G, or G's duration."""
    spec = ask(column, [SEIZURE])
    if 'from_point' in feature:
        spec['query']['relations'].append(after('r', 'G', 'A', 0, 30 * DAY, **feature))
    else:
        steps = spec['query']['steps']
        steps[-1] = {**steps[-1], 'duration': {'min': DAY}}  # a copy: ask() appends the module's GENE_STEP itself
    return spec


def w5_hidden(feature):
    """The index block's hidden first seizure, whose end a relation reads (an end point) or which lasts (a duration)."""
    spec = ask('IX', [SEIZURE])
    hidden = next(x for x in spec['query']['steps'] if x['id'] == HIDDEN)
    if 'from_point' in feature:
        spec['query']['relations'].append(after('r', HIDDEN, 'A', 0, 30 * DAY, **feature))
    else:
        hidden['duration'] = {'min': DAY}
    return spec


def w6_conditioned(column, count=False):
    """An end of the absence is a step with a condition entry: a value condition on a medicine step, or (`count`) a count."""
    a = s('A', 'carbamazepine')
    cond = {'count': {'at_least': 2, 'within': 'window'}} if count else {'unit': 'mg', 'ge': '1'}
    return ask(column, [a, s('B', 'seizure')], [after('r', 'A', 'B', 0, 30 * DAY), absent('n', 'A', 'B', 'antiseizure')],
               conds={'A': cond})


def w6_gene_endpoint(column):
    """The gene step G (the route's own, with its gene condition) is an end of the absence."""
    return ask(column, [SEIZURE], [absent('n', 'A', 'G', 'antiseizure')])


def build_cells():
    """{(row, column, case): cell} for every triple in columns B to IX that is run."""
    out = {}
    for row, f in ROWS.items():
        for c in RUN_COLUMNS:
            if row == 'Q19' and c == 'IX':
                spec = ask('IX', [FEBRILE, SCB], [after('r', 'A', 'B')])
            else:
                spec = f(c)
            out[row, c, ''] = cell(spec, None if row in NO_WITHOUT or c in ('CNT', 'PT') else f(c, False))
    # Q2: a count on a first step; a gene step's occurrence.
    for c in ROUTED:
        out['Q2', c, 'with-count'] = refused(ask(c, [s('A', 'febrile_seizure', 'first'), SCB], [after('r', 'A', 'B')],
                                                 conds={'A': {'count': {'at_least': 2, 'within': 'window'}}}), 'OCCURRENCE_ON_DERIVED_STEP')
    for c in ('G', 'GC'):
        spec = ask(c, [SEIZURE], [after('r', 'A', 'G')])
        spec['query']['steps'][-1] = {**GENE_STEP, 'occurrence': 'first'}
        out['Q2', c, 'gene-step'] = refused(spec, 'OCCURRENCE_ON_GENE_STEP')
    # Q4: a `during` from an Nth step.
    for c in ROUTED:
        out['Q4', c, 'from-nth'] = refused(ask(c, [SCB, SEIZURE], [during('d', 'B', 'A')], conds={'B': {'occurrence': {'nth': 2}}}),
                                           'NTH_STEP_HAS_NO_END')
    # Q6: a relaxation on a gene step; a negative cost (F5, fixed) on every route and IX; a relaxation on a hidden step (F3 and F4, fixed) on IX.
    for c in ('G', 'GC'):
        out['Q6', c, 'gene-step'] = refused(ask(c, [SEIZURE], [after('r', 'A', 'G')], [widen('G', 'gene:PCDH19', '0.5')], budget='1'),
                                            'GENE_STEP_RELAXATION_UNSUPPORTED')
    for c in ROUTED + ('IX',):
        out['Q6', c, 'negative-cost'] = refused(f5_request(c), 'INVALID_COST')
    out['Q6', 'IX', 'hidden-step-merged'] = refused(f3_request(), 'INDEX_STEP_RELAXATION_UNSUPPORTED', 'server')
    out['Q6', 'IX', 'hidden-step-widened'] = refused(f4_request(), 'INDEX_STEP_RELAXATION_UNSUPPORTED', 'server')
    # Q8: a value condition with a relative one; on a gene step; on a hidden step (F1, fixed).
    out['Q8', 'RF', 'with-relative'] = refused(ask('RF', [SCB, FREQ], [after('r', 'B', 'M')], conds={'M': {'unit': '/month', 'ge': '4', **RISE}}),
                                               'RELATIVE_WITH_ABSOLUTE')
    for c in ('G', 'GC'):
        spec = ask(c, [SEIZURE], [after('r', 'A', 'G')])
        spec['conditions']['steps']['G'] = {**GENE_COND, 'unit': 'kg', 'ge': '1'}
        out['Q8', c, 'gene-step'] = refused(spec, 'GENE_WITH_OTHER_CONDITION')
    out['Q8', 'IX', 'hidden-step'] = refused(f1_request(), 'INDEX_STEP_VALUE_CONDITION_UNSUPPORTED', 'server')
    # Profile 1.0 on B: Nth, counts and widen_count.
    out['Q10', 'B', 'profile-1.0'] = refused(ask('B', [SEIZURE], conds={'A': {'occurrence': {'nth': 3}}},
                                                 profile='execution-store-conditions-1.0'), 'INVALID_CONDITION')
    out['Q11', 'B', 'profile-1.0'] = refused(ask('B', [SEIZURE], conds={'A': {'count': {'at_least': 3, 'within': {'span': 30 * DAY}}}},
                                                 profile='execution-store-conditions-1.0'), 'INVALID_CONDITION')
    out['Q12', 'B', 'profile-1.0'] = refused(ask('B', [SEIZURE], conds={'A': {'count': {'at_least': 5, 'within': 'window'}}},
                                                 profile='execution-store-conditions-1.0'), 'INVALID_CONDITION')
    out['Q13', 'B', 'profile-1.0'] = refused(ask('B', [WEIGHT], conds={'M': {'unit': 'kg', 'ge': '15'}}, budget='1',
                                                 crelax=[{'id': 'n', 'kind': 'widen_count', 'step': 'M', 'cost': '0.5', 'at_least': 2}],
                                                 profile='execution-store-conditions-1.0'), 'INVALID_VALUE_RELAXATION')
    # Hidden steps the hull refuses (any) or the route refuses (first).
    count = {'count': {'at_least': 2, 'within': {'span': YEAR}}}
    out['Q11', 'IX', 'hidden-any'] = refused(hidden_request('seizure', 'any', count), 'INDEX_OCCURRENCE_UNSUPPORTED')
    out['Q11', 'IX', 'hidden-first'] = refused(hidden_request('seizure', 'first', count), 'OCCURRENCE_ON_DERIVED_STEP')
    out['Q14', 'IX', 'hidden-any'] = refused(hidden_request('seizure_frequency', 'any', RISE, profile=PROFILES['RF']),
                                             'INDEX_OCCURRENCE_UNSUPPORTED')
    out['Q14', 'IX', 'hidden-first'] = refused(hidden_request('seizure_frequency', 'first', RISE, profile=PROFILES['RF']),
                                               'OCCURRENCE_ON_DERIVED_STEP')
    out['Q16', 'IX', 'hidden-any'] = refused(hidden_request('gene:SCN1A', 'any', GENE_COND, profile=PROFILES['G']),
                                             'INDEX_OCCURRENCE_UNSUPPORTED')
    out['Q16', 'IX', 'hidden-first'] = refused(hidden_request('gene:SCN1A', 'first', GENE_COND, profile=PROFILES['G']),
                                               'OCCURRENCE_ON_GENE_STEP')
    out['Q19', 'IX', 'unknown-concept'] = refused(hidden_request('no_such_concept', 'first'), 'INDEX_CONCEPT_UNKNOWN')
    out['Q19', 'IX', 'any-hidden'] = refused(hidden_request('seizure', 'any'), 'INDEX_OCCURRENCE_UNSUPPORTED')
    # Q12 on IX: a count within the window beside an index block (F2, fixed).
    out['Q12', 'IX', ''] = refused(f2_request(), 'INDEX_WINDOW_COUNT_UNSUPPORTED', 'server')
    # Q14, Q15: B refuses the relative condition; Q15's other sub-cases.
    out['Q14', 'B', ''] = refused(q14('B'), 'INVALID_CONDITION')
    out['Q15', 'B', ''] = refused(q15('B'), 'INVALID_CONDITION')
    out['Q15', 'B', 'no-relative-step'] = refused(
        ask('B', [WEIGHT], conds={'M': {'unit': 'kg', 'ge': '15'}}, budget='1',
            crelax=[{'id': 'f', 'kind': 'widen_factor', 'step': 'M', 'cost': '0.5', 'factor': '1.5'}]), 'INVALID_VALUE_RELAXATION')
    out['Q15', 'RF', 'larger-factor'] = refused(
        ask('RF', [SCB, FREQ], [after('r', 'B', 'M')], conds={'M': rise('3')}, budget='1',
            crelax=[{'id': 'f', 'kind': 'widen_factor', 'step': 'M', 'cost': '0.5', 'factor': '4'}]), 'FACTOR_RELAXATION_MUST_WIDEN')
    # Q16: a gene condition outside the gene profiles; gene-coded with no gene step.
    for c in ('B', 'RF', 'C'):
        out['Q16', c, ''] = refused(ask(c, [s('A', 'seizure', 'first')], [after('r', 'A', 'G')], gene=True), 'INVALID_CONDITION')
    out['Q16', 'GC', 'no-gene-step'] = refused(ask('C', [SEIZURE], conds={'A': {'occurrence': {'nth': 2}}}, profile=PROFILES['GC']),
                                               'GENE_STEP_REQUIRED')
    # Q17: `exclude_kinds` outside the coded profiles; a kind other than mention.
    for c in ('B', 'RF', 'G'):
        out['Q17', c, ''] = refused(with_kinds(ask(c, [s('A', 'dravet', 'first'), s('B', 'seizure')], [after('r', 'A', 'B')],
                                                   conds={'B': {'occurrence': {'nth': 1}}} if c == 'B' else None), ['mention']),
                                    'INVALID_CONDITIONS')
    out['Q17', 'C', 'other-kind'] = refused(with_kinds(q17('C'), ['note']), 'EXCLUDE_KIND_UNSUPPORTED')
    # CNT: S on the rises (Q14, Q15), each with its control (the same request without the rise).
    for row in ('Q14', 'Q15'):
        on = ask('CNT', [ASM, FREQ], [after('r', 'B', 'M')], conds={'M': RISE if row == 'Q14' else rise('3')},
                 crelax=[{'id': 'f', 'kind': 'widen_factor', 'step': 'M', 'cost': '0.5', 'factor': '1.5'}] if row == 'Q15' else None,
                 budget='1' if row == 'Q15' else '0', profile=PROFILES['RF'])
        out[row, 'CNT', ''] = cell(on, control=ask('CNT', [ASM, FREQ], [after('r', 'B', 'M')], profile=PROFILES['RF']))
    # Q22 (W4): a condition on an alternatives step, on every route that takes conditions; a hidden step with a list.
    weight_or_height = s('M', ['weight', 'height'])
    for c in ('B', 'RF', 'C', 'G', 'GC'):
        out['Q22', c, 'condition-on-step'] = refused(ask(c, [SEIZURE, weight_or_height], [after('r', 'A', 'M')],
                                                         conds={'M': {'unit': 'kg', 'ge': '15'}}), 'ALTERNATIVES_WITH_CONDITION')
    out['Q22', 'CNT', 'condition-on-step'] = refused(ask('CNT', [s('A', ALTERNATIVES), SCB], [after('r', 'A', 'B')],
                                                         conds={'A': {'count': {'at_least': 2, 'within': 'window'}}}),
                                                     'ALTERNATIVES_WITH_CONDITION')
    out['Q22', 'IX', 'hidden-step'] = refused(hidden_request(['seizure', 'febrile_seizure'], 'first'),
                                              'INDEX_ALTERNATIVES_UNSUPPORTED')
    # Q23, Q24 (W5): a condition entry on a step whose end is read; an Nth step (B); a hidden index step. Not run without the
    # W5 engine (W5_ENGINE); the refusal codes are the plan's (§2.4, §2.7).
    for row, feature in (('Q23', {'from_point': 'end'}), ('Q24', {})):
        for c in ('B', 'RF', 'C'):
            out[row, c, 'condition-on-step'] = refused(w5_conditioned(c, feature), 'END_ON_CONDITIONED_STEP')
        for c in ('G', 'GC'):
            out[row, c, 'gene-step'] = refused(w5_gene_step(c, feature), 'END_ON_CONDITIONED_STEP')
        out[row, 'CNT', 'count-step'] = refused(w5_conditioned('CNT', feature, count=True), 'END_ON_CONDITIONED_STEP')
        out[row, 'IX', 'hidden-step'] = refused(w5_hidden(feature), 'INDEX_END_UNSUPPORTED')
    out['Q23', 'B', 'nth-step'] = refused(ask('B', [s('A', 'carbamazepine'), s('B', 'seizure')],
                                              [after('r', 'A', 'B', 0, 30 * DAY, from_point='end')],
                                              conds={'A': {'occurrence': {'nth': 2}}}), 'NTH_STEP_HAS_NO_END')
    # Q25 (W6): an end of the absence carries a condition entry, on every route that takes conditions; an absence with an anchor
    # end beside an index block. Not run without the W6 engine (W6_ENGINE); the refusal codes are the plan's (2.4, 2.6).
    for c in ('B', 'RF', 'C'):
        out['Q25', c, 'condition-on-endpoint'] = refused(w6_conditioned(c), 'ABSENCE_ON_CONDITIONED_STEP')
    for c in ('G', 'GC'):
        out['Q25', c, 'gene-endpoint'] = refused(w6_gene_endpoint(c), 'ABSENCE_ON_CONDITIONED_STEP')
    out['Q25', 'CNT', 'count-endpoint'] = refused(w6_conditioned('CNT', count=True), 'ABSENCE_ON_CONDITIONED_STEP')
    out['Q25', 'IX', 'anchor-endpoint'] = refused(ask('IX', [SEIZURE, s('B', 'status_epilepticus')],
                                                      [absent('n', 'START', 'A', 'antiseizure')]),
                                                  'INDEX_WINDOW_ABSENCE_UNSUPPORTED', by='server')
    # Q26 (W17): the store answers a negative step on the plain profile and on profile 1.3 without step entries; every other
    # step condition entry is refused, so are the engine's own refusals and an index window (plan 2.5).
    for c in ('RF', 'G', 'GC', 'CNT'):
        out['Q26', c, ''] = refused(q26(c), 'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED')
    out['Q26', 'IX', ''] = refused(q26('IX'), 'INDEX_WINDOW_NEGATIVE_UNSUPPORTED', by='server')
    out['Q26', 'B', 'condition-on-step'] = refused(ask('B', [FEBRILE, neg('D', 'dev_regression')], [after('r', 'A', 'D')],
                                                       conds={'D': {'occurrence': {'nth': 2}}}), 'NEGATIVE_STEP_CONDITIONED')
    out['Q26', 'B', 'condition-elsewhere'] = refused(ask('B', [s('A', 'febrile_seizure'), neg('D', 'dev_regression')],
                                                         [after('r', 'A', 'D')], conds={'A': {'occurrence': {'nth': 2}}}),
                                                     'NEGATIVE_WITH_STEP_CONDITIONS_UNSUPPORTED')
    out['Q26', 'B', 'end-read'] = refused(ask('B', [s('A', 'carbamazepine'), neg('D', 'dev_regression')],
                                              [after('r', 'D', 'A', 0, None, from_point='end')]), 'NEGATIVE_STEP_HAS_NO_END')
    out['Q26', 'B', 'alternatives'] = refused(ask('B', [FEBRILE, neg('D', ['dev_regression', 'hypomelanotic_macule'])],
                                                  [after('r', 'A', 'D')]), 'NEGATIVE_STEP_ALTERNATIVES_UNSUPPORTED')
    out['Q26', 'B', 'widen'] = refused(ask('B', [FEBRILE, neg('D', 'dev_regression')], [after('r', 'A', 'D')],
                                           [widen('D', 'dev_delay', 1)], budget='1'), 'NEGATIVE_STEP_WIDEN_UNSUPPORTED')
    # CNT for the gene step and coded only: the routed profile, with the companion.
    out['Q16', 'CNT', ''] = cell(ask('CNT', [s('A', 'seizure', 'first')], [after('r', 'A', 'G', 0, 5 * YEAR)], gene=True,
                                     profile=PROFILES['G']))
    return out


# Triples the cohort cannot show a difference for, with the reason the doc repeats in that cell's evidence.
NO_EFFECT_ON_COHORT = {}

# Triples not run: the column never reads the feature.
NOT_RUN = {('Q20', c, ''): 'the server only echoes `index_anchor` (`st:190-194, 436-437`); no route reads it'
           for c in RUN_COLUMNS}


_CELLS = {}


def cells():
    if 'cells' not in _CELLS:
        _CELLS['cells'] = build_cells()
    return _CELLS['cells']


def answer(spec):
    """The served answer, with the partial's deadline lifted so that no load can stop a partial."""
    from patterns import store_partial
    with mock.patch.object(store_partial, 'DEADLINE_S', 1e9):
        return match(spec)


def changed(a, b):
    """{patient: (status in a, status in b)} where the two answers differ."""
    a, b = statuses(a), statuses(b)
    return {p: (a[p], b[p]) for p in a if a[p] != b[p]}


def without_index(spec):
    return {k: v for k, v in spec.items() if k != 'index'}


def evidence_blocks(text):
    """{row: the row's evidence text} from the doc's evidence section, one `**Qn, ...**` paragraph and its bullets per row."""
    body = between(text, '<!-- evidence:start -->', '<!-- evidence:end -->')
    out = {}
    for block in re.split(r'\n(?=\*\*Q\d+,)', '\n' + body):
        m = re.match(r'\*\*(Q\d+),', block.strip())
        if m:
            out[m.group(1)] = re.sub(r'[ \t]*\n[ \t]*(?!- )', ' ', block)  # a wrapped line read as one
    return out


def labelled_columns(block):
    """The columns the evidence bullets of one row name: `- B:`, `- G and GC:`, `- B to GC:`, `- B, RF and C:` or `- Every
    column:`."""
    out = set()
    for label in re.findall(r'^- ([^:\n]+):', block, flags=re.M):
        if label.strip() == 'Every column':
            out |= set(COLUMNS)
            continue
        for part in re.split(r', | and ', label.strip()):
            if ' to ' in part:
                a, b = part.split(' to ')
                out |= set(COLUMNS[COLUMNS.index(a):COLUMNS.index(b) + 1])
            else:
                assert part in COLUMNS, (label, part)
                out.add(part)
    return out


@unittest.skipUnless(COHORT.is_file(), 'run demos/mockups/synthetic/generate.py first')
class GridTests(unittest.TestCase):
    """Item 4: every triple of the doc's grid in columns B to IX, run through `TrajectoryStore.match` with its verdict."""

    @classmethod
    def setUpClass(cls):
        cls.grid, cls.features = doc_grid()
        cls.table = {k: v for k, v in cls.grid.items() if k[1] in RUN_COLUMNS}

    def triples(self, *verdicts):
        """The run triples whose verdict kind is one of `verdicts`, in grid order."""
        return [k for k, v in self.table.items()
                if (kind(v) in verdicts or v in verdicts) and (W5_ENGINE or k[0] not in W5_ROWS) and (W6_ENGINE or k[0] not in W6_ROWS)]

    @unittest.skipUnless(W5_ENGINE, NEEDS_W5)
    def test_w5_rows_are_run(self):
        """Q23 and Q24 are in the grid, and their answered and refused cells are among the triples the tests above run (they
        are left out of `triples` in a tree without the W5 engine)."""
        for verdict in ('A', 'R'):
            self.assertTrue({k[0] for k in self.triples(verdict)} >= set(W5_ROWS), verdict)

    @unittest.skipUnless(W6_ENGINE, NEEDS_W6)
    def test_w6_row_is_run(self):
        """Q25 is in the grid, and its answered and refused cells are among the triples the tests above run (they are left
        out of `triples` in a tree without the W6 engine)."""
        for verdict in ('A', 'R'):
            self.assertTrue({k[0] for k in self.triples(verdict)} >= set(W6_ROWS), verdict)

    # --- the table and the doc

    def test_the_triples_are_the_cells_and_the_ones_not_run(self):
        self.assertEqual(set(self.table), set(cells()) | set(NOT_RUN))
        self.assertEqual(set(cells()) & set(NOT_RUN), set())
        self.assertEqual({k for k, v in self.table.items() if v == '—'}, set(NOT_RUN))
        self.assertLessEqual(set(NO_EFFECT_ON_COHORT), set(cells()))

    def test_every_cell_has_evidence(self):
        blocks = evidence_blocks(DOC.read_text())
        self.assertEqual(set(blocks), {r for r, _, _ in self.grid})
        for row, block in blocks.items():
            with self.subTest(row):
                self.assertEqual(labelled_columns(block), set(COLUMNS))
        for (row, column, case), reason in NO_EFFECT_ON_COHORT.items():
            self.assertIn(reason, blocks[row], (row, column, case))
        for (row, column, case), reason in NOT_RUN.items():
            self.assertIn(reason, blocks[row], (row, column, case))

    def test_the_doc_states_the_parsers_counts(self):
        self.assertEqual(between(DOC.read_text(), COUNTS_START, COUNTS_END).strip(), counts_line(self.grid))

    # --- the verdicts

    def test_answered_cells(self):
        """`A`: an answer. A diff-row cell in B to GC or IX differs on some patient from the request with the feature removed
        (else it is in NO_EFFECT_ON_COHORT); every other cell with such a request does too. A PT cell asks some sub-request."""
        for k in self.triples('A'):
            row, column, case = k
            c = cells()[k]
            with self.subTest(k):
                try:
                    got = answer(c['spec'])
                except st.RequestError as error:
                    self.fail(f'the grid says A, the store refuses it: {error}')
                if column == 'PT' or c['spec'].get('partial'):
                    self.assertGreaterEqual(got.get('partial_requests', 0), 1, 'no sub-request')
                if column == 'CNT':
                    with post_pass(False):
                        off = answer(c['spec'])
                    self.assertTrue(changed(got, off), 'the post-pass changes nothing')
                if k in NO_EFFECT_ON_COHORT:
                    self.assertFalse(changed(got, answer(c['without'])), 'it differs now: drop it from NO_EFFECT_ON_COHORT')
                    continue
                if row in DIFF_ROWS and column in DIFF_COLUMNS:
                    self.assertIsNotNone(c['without'], 'a diff-row cell needs the request without its feature')
                if c['without'] is not None:
                    self.assertTrue(changed(got, answer(c['without'])), 'removing the feature changes nothing')

    def test_answered_as_the_routed_module_cells(self):
        """`A↑` (the counts pass): a request with a count step elsewhere, whose answer the post-pass changes."""
        triples = self.triples('A↑')
        self.assertTrue(triples)
        for k in triples:
            c = cells()[k]
            with self.subTest(k):
                self.assertEqual(k[1], 'CNT')
                steps = c['spec']['conditions']['steps']
                self.assertTrue(any('count' in x for x in steps.values()))
                got = answer(c['spec'])
                with post_pass(False):
                    off = answer(c['spec'])
                self.assertTrue(changed(got, off), 'the post-pass changes nothing')

    def test_refused_cells(self):
        for k in self.triples('R'):
            c = cells()[k]
            with self.subTest(k):
                self.assertEqual(self.table[k], 'R:' + c['code'])
                self.assertEqual(refusal(c['spec']), (c['code'], c['by']))

    def test_stands_aside_cells(self):
        """`S`: the post-pass returns the routed module's answer unchanged, and changes the same request without the rise."""
        triples = self.triples('S')
        self.assertTrue(triples)
        for k in triples:
            c = cells()[k]
            with self.subTest(k):
                got = answer(c['spec'])
                with post_pass(False):
                    off = answer(c['spec'])
                self.assertEqual(got['results'], off['results'])
                self.assertTrue(any('relative' in x for x in c['spec']['conditions']['steps'].values()), 'the cell has no rise')
                self.assertFalse(any('relative' in x for x in c['control']['conditions']['steps'].values()),
                                 'the control holds the rise: it is not the request without it')
                control = answer(c['control'])
                with post_pass(False):
                    control_off = answer(c['control'])
                self.assertTrue(changed(control, control_off), 'the control is not changed by the post-pass')

    def test_dropped_cells(self):
        """`D`: every sub-request of a partial carries no relaxation and budget '0' (`store_partial.restrict`), while the
        request itself has the row's relaxation."""
        from patterns import store_partial
        triples = self.triples('D')
        self.assertTrue(triples)
        for k in triples:
            c = cells()[k]
            with self.subTest(k):
                q, conditions = c['spec']['query'], c['spec']['conditions'] or {}
                self.assertTrue(q['relaxations'] or conditions.get('relaxations'))
                seen, real = [], store_partial.restrict

                def recording(*args, **kwargs):
                    sub = real(*args, **kwargs)
                    seen.append(copy.deepcopy(sub))
                    return sub
                with mock.patch.object(store_partial, 'restrict', recording):
                    got = answer(c['spec'])
                self.assertGreaterEqual(got['partial_requests'], 1)
                self.assertTrue(seen)
                for sub_query, sub_conditions in seen:
                    self.assertEqual((sub_query['relaxations'], sub_query['budget']), ([], '0'))
                    self.assertNotIn('relaxations', sub_conditions or {})

    def test_no_finding_is_left_in_the_grid(self):
        """W4 fixed F1 to F7: every one is now a refusal by name, so the grid holds no `Fn` token."""
        self.assertEqual({k: v for k, v in self.table.items() if kind(v) == 'F'}, {})

    # --- the findings, fixed by roadmap W4: each refusal is pinned

    def test_f1_a_value_condition_on_a_hidden_step_is_refused(self):
        """F1 (doc §5), fixed: `check_request` refuses a value condition on a step the index block names,
        INDEX_STEP_VALUE_CONDITION_UNSUPPORTED (`by: server`); the narrowing read only the step's occurrence. Without the
        block the same request is answered, and a condition that carries only `occurrence` on the hidden step is unchanged."""
        spec = cells()['Q8', 'IX', 'hidden-step']['spec']
        self.assertEqual(refusal(spec), ('INDEX_STEP_VALUE_CONDITION_UNSUPPORTED', 'server'))
        self.assertIsNone(refusal(without_index(spec)))
        for key, value in (('eq', '15'), ('gt', '15'), ('lt', '15'), ('le', '15'), ('unit', 'kg')):
            other = copy.deepcopy(spec)
            other['conditions']['steps']['@index_end'] = {'unit': 'kg', key: value}
            self.assertEqual(refusal(other), ('INDEX_STEP_VALUE_CONDITION_UNSUPPORTED', 'server'), key)
        plain = copy.deepcopy(spec)
        plain['conditions']['steps']['@index_end'] = {'occurrence': {'nth': 1}}
        self.assertNotEqual((refusal(plain) or ('',))[0], 'INDEX_STEP_VALUE_CONDITION_UNSUPPORTED')

    def test_f1_also_with_an_nth_hidden_end_step(self):
        """Review probe f1b: an Nth-2 hidden END step with a value condition."""
        spec = ask('B', [SEIZURE, s('@index_end', 'seizure_frequency')],
                   [after('r', 'A', '@index_end'), after('index:followed', '@index_end', 'END')],
                   conds={'@index_end': {'occurrence': {'nth': 2}, 'unit': '/month', 'ge': '6'}})
        spec['index'] = {'rule': 'index_anchor_v1', 'start': None, 'end': {'step': '@index_end', 'offset': 0}}
        self.assertEqual(refusal(spec), ('INDEX_STEP_VALUE_CONDITION_UNSUPPORTED', 'server'))
        self.assertIsNone(refusal(without_index(spec)))

    def test_f2_a_count_within_the_window_beside_an_index_block_is_refused(self):
        """F2 (doc §5), fixed: `check_request` refuses `count.within: "window"` with an `index` block,
        INDEX_WINDOW_COUNT_UNSUPPORTED (`by: server`); without the block the same request is answered, and a count within a
        span is still answered beside the block."""
        spec = cells()['Q12', 'IX', '']['spec']
        self.assertEqual(refusal(spec), ('INDEX_WINDOW_COUNT_UNSUPPORTED', 'server'))
        self.assertIsNone(refusal(without_index(spec)))

    def test_f3_a_relaxation_on_a_merged_hidden_step_is_refused_by_its_own_name(self):
        """F3 (doc §5), fixed: `check_request` refuses it, INDEX_STEP_RELAXATION_UNSUPPORTED (`by: server`), where the engine
        refused the rewritten request INVALID_RELAXATION_FIELDS (`by: store`); without the block it is answered."""
        spec = cells()['Q6', 'IX', 'hidden-step-merged']['spec']
        self.assertEqual(refusal(spec), ('INDEX_STEP_RELAXATION_UNSUPPORTED', 'server'))
        self.assertIsNone(refusal(without_index(spec)))

    def test_f4_a_widened_hidden_step_is_refused(self):
        """F4 (doc §5), fixed: the same refusal for a `widen_concept` the hull's range would ignore; without the block it is
        answered. A condition relaxation naming a hidden step is refused too, and a relaxation on a user step is not."""
        spec = cells()['Q6', 'IX', 'hidden-step-widened']['spec']
        self.assertEqual(refusal(spec), ('INDEX_STEP_RELAXATION_UNSUPPORTED', 'server'))
        self.assertIsNone(refusal(without_index(spec)))
        both = copy.deepcopy(spec)
        both['query']['relaxations'] = []
        both['conditions'] = {'profile': PROFILES['B'], 'steps': {},
                              'relaxations': [{'id': 'v', 'kind': 'widen_value', 'step': HIDDEN, 'cost': '0.5', 'unit': 'kg', 'ge': '1'}]}
        self.assertEqual(refusal(both), ('INDEX_STEP_RELAXATION_UNSUPPORTED', 'server'))
        user = copy.deepcopy(spec)
        user['query']['relaxations'][0]['step'] = 'X'
        self.assertNotEqual((refusal(user) or ('',))[0], 'INDEX_STEP_RELAXATION_UNSUPPORTED')

    def test_f5_a_negative_cost_no_longer_buys_a_relaxation_above_the_budget(self):
        """At budget '0', a `widen_concept` of cost -1 beside an `extend_max` of cost 1 is refused on every route; without it
        the `extend_max` is not tried, and the request is answered."""
        for c in ROUTED + ('IX',):
            with self.subTest(c):
                self.assertEqual(refusal(f5_request(c)), ('INVALID_COST', 'store'))
                alone = answer(f5_request(c, False))
                self.assertFalse([r for r in alone['results'] if r['status'] == 'relaxed'])
