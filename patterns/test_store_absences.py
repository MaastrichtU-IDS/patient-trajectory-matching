"""Absences in the store (roadmap W6): "no X recorded between A and B", plan v3 §2.4 and §2.6.

- Loading: the records of an absence's concept are loaded beside the steps' (`load_concepts`), through the closure and not
  filtered by the window, and never enter `per_step`; the store's answer equals the engine's on the patient's full records,
  stated and coded only (where a letter mention is not a record of X), on a crafted store; an absence's list is compiled to
  its name.
- The excluded-records rule for absences (`apply_absence_rules`): §2.4's shapes (`absence_match`, `relaxed_match`, a kept
  reason, the note, `excluded_absences`), the open-ended rule for a record whose concept can be a course
  (`course_capable`), and the start-range test for any other.
- The flag `absence_unobserved`, the header's `exclusion_rule` (v3 with an absence, v2 without).
- Refusals: ABSENCE_ON_CONDITIONED_STEP on every route with conditions; RESERVED_CONCEPT_PREFIX in an absence; the index
  rules (INDEX_WINDOW_ABSENCE_UNSUPPORTED at the server and at `index_simplify`, the forced-empty drop before c1, c3 not
  firing); the hosted cap TOO_MANY_ABSENCES; ABSENCE_UNSUPPORTED on the store reference, the prepared reference, the SULO
  route and the two checkers.
- The gate (assumption 8): a request without an absence takes none of the W6 paths; each W6 plant moves some answer.

Needs DuckDB (`patterns/requirements-store.lock.txt`); importing this module does not.
"""
import copy
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from . import execution_store as es
from . import execution_store_reference as esr
from . import prepared_reference as pr
from . import store_conditions as sc
from . import store_conditions_coded as cc
from . import store_conditions_gene as gc
from . import store_conditions_relative as rc
from . import synthetic_ingest as si
from . import trajectory_graph as tg

ROOT = Path(__file__).resolve().parents[1]
MOCKUPS = ROOT / 'demos' / 'mockups'
DAY = 86_400_000_000
T0 = si.micros('2020-01-01T00:00')
CODED = {'profile': cc.CONDITIONS_PROFILE_1_3, 'steps': {}, 'exclude_kinds': ['mention']}

ANCESTORS = {'seizure': [], 'status_epilepticus': ['seizure'], 'antiseizure': [], 'valproate': ['antiseizure'],
             'carbamazepine': ['antiseizure'], 'rash': [], 'weight': []}


def day(n):
    return T0 + n * DAY


def ev(eid, concepts, start, end=None, source='ehr', kind='condition'):
    out = {'event_id': eid, 'kind': kind, 'source': source, 'concepts': list(concepts), 'start': list(start),
           'evidence': {'record': eid}}
    if end is not None:
        out['end'] = list(end)
    return out


def cover(source, lo, hi):
    return {'source': source, 'lo': lo, 'hi': hi, 'basis': 'declared'}


def point(eid, concept, d, source='pharmacy', kind='dispensing'):
    return ev(eid, [concept], (day(d), day(d)), source=source, kind=kind)


def weighed(patient):
    """The patient with a weight of 20 kg on day 10 (a point event with a series row, D27)."""
    from . import series_values as sv
    value = sv.decimal_of('20')
    patient['events'].append(ev('w', ['weight'], (day(10), day(10))))
    patient['series'] = [{'event_id': 'w', 'item_class': 'weight', 'value_lexical': '20', 'value_decimal': sv.decimal_text(value),
                          'value_micro': sv.micro_value(value), 'unit': 'kg'}]
    return patient


def ingest():
    """Patients each with a seizure A at day 100 and status epilepticus B at day 200 (P9: day 100 only), and what lies
    around them: P1 nothing in the period; P2 a valproate dispensing inside; P3 a valproate course through it; P4 an ongoing
    one from before it; P5 an excluded valproate record (a medicine: open-ended) starting before it; P6 excluded rash records
    (a point concept), one before and one inside; P7 pharmacy coverage that ends before the period; P8 a letter mention of
    valproate inside; P9 a valproate course from before the window into the period START..A; P10 a rash inside, beside an
    excluded carbamazepine record whose start lies after the period."""
    full = (day(-400), day(800))
    cov = [cover('ehr', *full), cover('pharmacy', *full), cover('letters', *full)]
    a, b = ev('a', ['seizure'], (day(100), day(100))), ev('b', ['status_epilepticus'], (day(200), day(200)))

    def patient(pid, events, coverage=cov, excluded=()):
        out = {'patient_id': pid, 'clock_id': f'patient_{pid}', 'events': [a, b, *events], 'coverage': coverage}
        if excluded:
            out['excluded'] = list(excluded)
        return out
    xrec = lambda concept, d, source='pharmacy': {'source': source, 'concept': concept, 'start': [day(d), day(d)],
                                                  'reason': 'NOT_ADMITTED'}
    return {'profile': es.INGEST_PROFILE, 'dataset_id': 'w6-absences', 'closure': {'version': 'w6-1', 'ancestors': ANCESTORS},
            'patients': [
                weighed(patient('P1', [point('v1', 'valproate', 50), point('v2', 'valproate', 300)])),
                weighed(patient('P2', [point('v1', 'valproate', 150)])),
                patient('P3', [ev('c', ['valproate'], (day(20), day(20)), (day(150), day(150)), 'pharmacy', 'medication_exposure')]),
                patient('P4', [ev('c', ['valproate'], (day(20), day(20)), (day(20), None), 'pharmacy', 'medication_exposure')]),
                patient('P5', [point('v1', 'valproate', 300)], excluded=[xrec('valproate', 50)]),
                patient('P6', [ev('r', ['rash'], (day(300), day(300)))], excluded=[xrec('rash', 50, 'ehr'), xrec('rash', 150, 'ehr')]),
                patient('P7', [point('v1', 'valproate', 30)], [cover('ehr', *full), cover('pharmacy', day(0), day(60))]),
                patient('P8', [ev('m', ['valproate'], (day(150), day(150)), source='letters', kind='mention')]),
                {'patient_id': 'P9', 'clock_id': 'patient_P9', 'coverage': cov,
                 'events': [a, ev('c', ['valproate'], (day(-10), day(-10)), (day(95), day(95)), 'pharmacy', 'medication_exposure')]},
                patient('P10', [ev('r', ['rash'], (day(150), day(150)))], excluded=[xrec('carbamazepine', 250)]),
            ]}


QUERY = {'profile': tg.PROFILE_ID, 'scope': 'any',
         'steps': [{'id': 'A', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'B', 'concept': 'status_epilepticus'}],
         'relations': [{'id': 'r', 'kind': 'after', 'from': 'A', 'to': 'B', 'min': 0},
                       {'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'antiseizure'}]}


def query(concept='antiseizure', **extra):
    q = copy.deepcopy(QUERY)
    q['relations'][1]['concept'] = concept
    q['relations'][1].update(extra)
    return q


def twin(q):
    return {**q, 'relations': [r for r in q['relations'] if r['kind'] != 'absent']}


_STATE = {}


def setUpModule():
    _STATE['tmp'] = tempfile.TemporaryDirectory(prefix='store-absences-')
    _STATE['ingest'] = ingest()
    _STATE['store'] = es.open_store(es.build(_STATE['ingest'], Path(_STATE['tmp'].name) / 'store'), verify='content')
    _STATE['windows'] = {p['patient_id']: {'start': day(90) if p['patient_id'] == 'P9' else day(0), 'end': day(400)}
                         for p in _STATE['ingest']['patients']}


def tearDownModule():
    if 'store' in _STATE:
        _STATE['store'].close()
    es.close_pools()
    _STATE['tmp'].cleanup()


def by_patient(out):
    return {r['patient_id']: r for r in out['results']}


def answer(q, conditions=None, **kw):
    return by_patient(sc.match(_STATE['store'], q, _STATE['windows'], conditions=conditions, **kw))


def engine(q, coded=False):
    """The engine on each patient's full records, concepts through the closure (coded: letter mentions left out)."""
    out = {}
    for p in _STATE['ingest']['patients']:
        events = []
        for e in p['events']:
            if coded and e['kind'] == 'mention':
                continue
            cs = sorted({c for d in e['concepts'] for c in [d, *ANCESTORS[d]]})
            x = {'id': e['event_id'], 'concepts': cs, 'start': e['start']}
            if 'end' in e:
                x['end'] = e['end']
            events.append(x)
        out[p['patient_id']] = tg.match(q, {'patient_id': p['patient_id'], 'window': _STATE['windows'][p['patient_id']],
                                            'events': events})
    return out


class LoadingTests(unittest.TestCase):
    def test_the_store_answers_as_the_engine_on_every_record(self):
        for q in (query(), query('valproate'), query(['valproate', 'carbamazepine']), query('rash'),
                  {**query(), 'relations': [QUERY['relations'][0],
                                            {'id': 'm', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'valproate'}]}):
            for coded in (False, True):
                got, want = answer(q, CODED if coded else None), engine(q, coded)
                for pid, r in got.items():
                    if r.get('reason') in ('ABSENCE_EXCLUDED_RECORDS', 'FILTERED') or r['status'] == 'not_comparable':
                        continue
                    with self.subTest(q=q['relations'][-1], coded=coded, pid=pid):
                        self.assertEqual((r['status'], r.get('binding')), (want[pid]['status'], want[pid].get('binding')))

    def test_records_of_x_decide_the_answer(self):
        got = answer(query())
        self.assertEqual(got['P1']['status'], 'exact')
        self.assertEqual(got['P2']['status'], 'none')  # a dispensing inside
        self.assertEqual(got['P3']['status'], 'none')  # a course through the period
        self.assertEqual(got['P4']['status'], 'possible')  # an ongoing course may have stopped before A
        self.assertEqual((got['P8']['status'], answer(query(), CODED)['P8']['status']), ('none', 'exact'))  # a mention
        # Not filtered by the window: a course from before the window's start overlaps START..A.
        before = {**query(), 'steps': QUERY['steps'][:1],
                  'relations': [{'id': 'm', 'kind': 'absent', 'from': 'START', 'to': 'A', 'concept': 'valproate'}]}
        self.assertEqual(answer(before)['P9']['status'], 'none')
        self.assertEqual(answer(twin(before))['P9']['status'], 'exact')

    def test_records_of_x_stay_out_of_coverage_candidates_and_pruning(self):
        compiled, alternatives = es.engine_query(query(), None)
        per_step = es._step_concepts(compiled, alternatives)
        self.assertEqual(per_step, {'A': ['seizure'], 'B': ['status_epilepticus']})
        self.assertEqual(es.load_concepts(compiled, per_step, alternatives),
                         {**per_step, es.ABSENT_LOAD: ['antiseizure']})
        self.assertIs(es.load_concepts(twin(compiled), per_step, alternatives), per_step)
        self.assertEqual(es.candidates(_STATE['store'], query())['patient_idx'],
                         es.candidates(_STATE['store'], twin(query()))['patient_idx'])

    def test_an_absence_list_is_compiled_to_its_name(self):
        q = query(['valproate', 'carbamazepine'])
        compiled, alternatives = es.engine_query(q, None)
        name = tg.alternatives_name(['valproate', 'carbamazepine'])
        self.assertEqual(compiled['relations'][1]['concept'], name)
        self.assertEqual(alternatives, {name: ('carbamazepine', 'valproate')})
        self.assertTrue(es.has_alternatives(q))
        self.assertFalse(es.has_alternatives(query()))
        self.assertEqual(es.load_concepts(compiled, {'A': ['seizure']}, alternatives)[es.ABSENT_LOAD],
                         ['carbamazepine', 'valproate'])

    def test_a_value_request_answers_an_absence(self):
        # A value condition on another step (Option F): the value request's loader (`_load_tagged`) loads X too.
        value = {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'W': {'unit': 'kg', 'ge': '1'}}}
        q = {**query(), 'steps': [*QUERY['steps'], {'id': 'W', 'concept': 'weight'}],
             'relations': [*QUERY['relations'], {'id': 'w', 'kind': 'after', 'from': 'START', 'to': 'W'}]}
        out = by_patient(sc.match(_STATE['store'], q, _STATE['windows'], conditions=value))
        self.assertEqual((out['P1']['status'], out['P2']['status']), ('exact', 'none'))  # P2: valproate in the period
        compiled = es.Request(q, value)
        self.assertEqual(es.load_concepts(compiled.query, {'A': ['seizure']}, compiled.alternatives)[es.ABSENT_LOAD],
                         ['antiseizure'])

    def test_two_workers_answer_as_one(self):
        for conditions in (None, CODED):
            self.assertEqual(sc.match(_STATE['store'], query(), _STATE['windows'], conditions=conditions, workers=2, chunk=3),
                             sc.match(_STATE['store'], query(), _STATE['windows'], conditions=conditions))


class ExcludedRecordTests(unittest.TestCase):
    def test_an_excluded_course_starting_before_the_period_withdraws_the_result(self):
        r = answer(query())['P5']
        self.assertEqual(r, {'patient_id': 'P5', 'status': 'unresolved', 'reason': 'ABSENCE_EXCLUDED_RECORDS',
                             'excluded_absences': ['n'],
                             'absence_match': {'certainty': 'exact', 'binding': {'A': 'a', 'B': 'b'}, 'method': r['absence_match']['method'],
                                               'note': 'EXCLUDED_RECORDS_MAY_BREAK_ABSENCE'},
                             'complete': False})
        self.assertIn('valproate', es.course_capable(_STATE['store'], ['valproate', 'rash', 'seizure']))
        self.assertEqual(es.course_capable(_STATE['store'], ['rash', 'seizure', 'weight']), set())
        with patch.object(es, '_DEFECT', 'excluded_course_start_only'):
            self.assertEqual(answer(query())['P5']['status'], 'exact')

    def test_an_excluded_record_of_a_concept_no_event_carries_is_open_ended(self):
        # Its kind is unknown to the store (no event carries it through the closure), so it may be a course: an excluded
        # record starting before the period, its end unknown, withdraws the result (the coordinator's ruling at STOP 3).
        ingest_ = ingest()
        ancestors = {**ANCESTORS, 'lamotrigine': ['antiseizure']}
        ingest_['closure']['ancestors'] = ancestors
        p1 = next(p for p in ingest_['patients'] if p['patient_id'] == 'P1')
        p1['excluded'] = [{'source': 'pharmacy', 'concept': 'lamotrigine', 'start': [day(60), day(60)], 'reason': 'NOT_ADMITTED'}]
        with tempfile.TemporaryDirectory() as tmp, es.open_store(es.build(ingest_, Path(tmp) / 's')) as store:
            self.assertEqual(es.course_capable(store, ['lamotrigine', 'rash']), {'lamotrigine'})
            r = by_patient(es.match(store, query(), _STATE['windows']))['P1']
            self.assertEqual((r['status'], r['reason'], r['excluded_absences']), ('unresolved', 'ABSENCE_EXCLUDED_RECORDS', ['n']))
            with patch.object(es, '_DEFECT', 'excluded_course_start_only'):
                self.assertEqual(by_patient(es.match(store, query(), _STATE['windows']))['P1']['status'], 'exact')

    def test_a_point_record_meets_the_period_only_by_its_start(self):
        r = answer(query('rash'))['P6']
        self.assertEqual((r['status'], r['reason'], r['excluded_absences']), ('unresolved', 'ABSENCE_EXCLUDED_RECORDS', ['n']))
        ingest_ = ingest()
        p6 = next(p for p in ingest_['patients'] if p['patient_id'] == 'P6')
        p6['excluded'] = p6['excluded'][:1]  # only the record before the period
        with tempfile.TemporaryDirectory() as tmp, es.open_store(es.build(ingest_, Path(tmp) / 's')) as store:
            self.assertEqual(by_patient(es.match(store, query('rash'), _STATE['windows']))['P6']['status'], 'exact')
            with patch.object(es, '_DEFECT', 'exclusions_by_window'):
                self.assertEqual(by_patient(es.match(store, query('rash'), _STATE['windows']))['P6']['status'], 'unresolved')

    def test_an_excluded_record_after_the_period_changes_nothing(self):
        self.assertEqual(answer(query('rash'))['P10']['status'], 'none')
        self.assertEqual(answer(query('carbamazepine'))['P10']['status'], 'exact')  # its start (day 250) is after B

    def test_the_shapes(self):
        note = es.MAY_BREAK_ABSENCE
        possible = {'patient_id': 'P', 'status': 'possible', 'binding': {'A': 'a'}, 'witness': {'A': 1}, 'method': 'm',
                    'complete': False, 'note': es.MAY_MAKE_EXACT, 'excluded_steps': ['A']}
        self.assertEqual(es._withdraw(possible, ['n']), {
            'patient_id': 'P', 'status': 'unresolved', 'reason': 'ABSENCE_EXCLUDED_RECORDS', 'excluded_absences': ['n'],
            'absence_match': {'certainty': 'possible', 'binding': {'A': 'a'}, 'witness': {'A': 1}, 'method': 'm',
                              'note': es.MAY_MAKE_EXACT + '; ' + note, 'excluded_steps': ['A']}, 'complete': False})
        relaxed = {'patient_id': 'P', 'status': 'relaxed', 'relaxations': ['x'], 'cost': '1', 'certainty': 'exact',
                   'binding': {'A': 'a'}, 'method': 'm', 'complete': True}
        self.assertEqual(es._withdraw(relaxed, ['n', 'm']), {
            'patient_id': 'P', 'status': 'unresolved', 'reason': 'ABSENCE_EXCLUDED_RECORDS', 'excluded_absences': ['n', 'm'],
            'relaxed_match': {'relaxations': ['x'], 'cost': '1', 'certainty': 'exact', 'binding': {'A': 'a'}, 'method': 'm',
                              'note': note}, 'complete': False})
        for reason, beside in (('SEARCH_BUDGET_EXHAUSTED', 'relaxed_match'), ('OCCURRENCE_ORDER_UNCERTAIN', 'unverified_match'),
                               ('ADMISSION_EXCLUDED_RECORDS', 'relaxed_match')):
            unresolved = {'patient_id': 'P', 'status': 'unresolved', 'reason': reason,
                          beside: {'certainty': 'possible', 'binding': {'A': 'a'}, 'method': 'm', 'note': 'X'}, 'complete': False}
            self.assertEqual(es._withdraw(unresolved, ['n']), {
                'patient_id': 'P', 'status': 'unresolved', 'reason': reason,
                beside: {'certainty': 'possible', 'binding': {'A': 'a'}, 'method': 'm', 'note': 'X; ' + note},
                'excluded_absences': ['n'], 'complete': False})

    def test_the_worlds_checker_withdraws_a_broken_binding_over_the_whole_source(self):
        from . import trajectory_graph_worlds as tw
        m = {'certainty': 'exact', 'binding': {'A': 'a'}, 'note': es.MAY_BREAK_ABSENCE}
        self.assertEqual((tw.claims_binding(m, False), tw.claims_binding(m, True)), (True, False))
        self.assertTrue(tw.claims_binding({'certainty': 'exact', 'binding': {}}, True))
        self.assertEqual(tw.MAY_BREAK_ABSENCE, es.MAY_BREAK_ABSENCE)

    def test_a_result_without_a_binding_is_untouched(self):
        self.assertEqual(answer(query('rash'))['P6'].get('absence_match', {}).get('binding'), {'A': 'a', 'B': 'b'})
        # none and not_comparable carry no binding; P2's none stays none though P2 has no excluded record either way
        self.assertEqual(answer(query())['P2'], engine(query())['P2'])


class FlagTests(unittest.TestCase):
    def test_a_period_no_recording_source_observed_is_flagged(self):
        got = answer(query())
        self.assertEqual(got['P7'].get('absence_unobserved'), ['n'])
        self.assertEqual(got['P7']['status'], 'exact')  # the status is unchanged
        self.assertNotIn('absence_unobserved', got['P1'])
        with patch.object(es, '_DEFECT', 'flag_by_window'):
            self.assertNotIn('absence_unobserved', answer(query())['P7'])
        with patch.object(es, '_DEFECT', 'flag_by_step_sources'):
            self.assertNotIn('absence_unobserved', answer(query())['P7'])  # ehr records the steps and covers the period

    def test_a_concept_no_source_records_is_flagged_on_every_bound_result(self):
        got = answer(query('carbamazepine'))  # only an excluded record carries it: no source records it
        for pid, r in got.items():
            if r.get('binding'):
                self.assertEqual(r['absence_unobserved'], ['n'], pid)

    def test_an_empty_period_is_never_flagged(self):
        q = {**query(), 'relations': [QUERY['relations'][0],
                                      {'id': 'n', 'kind': 'absent', 'from': 'B', 'to': 'A', 'concept': 'carbamazepine'}]}
        got = answer(q)  # forced empty: B -> A beside A -> B, min 0; the engine drops it, and so does the flag
        self.assertTrue(any(r.get('binding') for r in got.values()))
        self.assertFalse(any('absence_unobserved' in r for r in got.values()))

    def test_coded_only_reads_the_sources_of_kept_events(self):
        ingest_ = ingest()
        p1 = next(p for p in ingest_['patients'] if p['patient_id'] == 'P1')
        p1['events'].append(ev('m', ['carbamazepine'], (day(300), day(300)), source='letters', kind='mention'))
        with tempfile.TemporaryDirectory() as tmp, es.open_store(es.build(ingest_, Path(tmp) / 's')) as store:
            stated = by_patient(sc.match(store, query('carbamazepine'), _STATE['windows']))['P1']
            coded = by_patient(sc.match(store, query('carbamazepine'), _STATE['windows'], conditions=CODED))['P1']
        self.assertNotIn('absence_unobserved', stated)  # letters record carbamazepine and cover the period
        self.assertEqual(coded['absence_unobserved'], ['n'])  # under coded only no kept event records it


class HeaderAndGateTests(unittest.TestCase):
    def test_the_exclusion_rule(self):
        for conditions in (None, CODED):
            self.assertEqual(sc.match(_STATE['store'], query(), _STATE['windows'], conditions=conditions)['exclusion_rule'],
                             'excluded_records_scope_v3')
            out = sc.match(_STATE['store'], twin(query()), _STATE['windows'], conditions=conditions)
            self.assertEqual((out['exclusion_rule'], out['context']['exclusion_rule']), (es.EXCLUSION_RULE,) * 2)
        self.assertEqual(es.exclusion_rule({'relations': 'malformed'}), es.EXCLUSION_RULE)

    def test_a_request_without_an_absence_takes_none_of_the_w6_paths(self):
        with patch.object(es, 'apply_absence_rules', side_effect=AssertionError('called')), \
                patch.object(es, '_absence_excluded', side_effect=AssertionError('called')):
            for conditions in (None, CODED):
                sc.match(_STATE['store'], twin(query()), _STATE['windows'], conditions=conditions)

    def test_the_absence_changes_some_answer_against_its_twin(self):
        got, base = answer(query()), answer(twin(query()))
        self.assertTrue(any(got[p]['status'] != base[p]['status'] for p in got))
        rank = {'exact': 3, 'possible': 2, 'relaxed': 1, 'none': 0}
        for pid in got:  # never better than the twin (S5 ii), unresolved and not_comparable aside
            if got[pid]['status'] in rank and base[pid]['status'] in rank:
                self.assertLessEqual(rank[got[pid]['status']], rank[base[pid]['status']], pid)

    def test_the_loading_plants_move_an_answer(self):
        with patch.object(es, '_DEFECT', 'x_mentions_dropped_stated'):
            self.assertEqual(answer(query())['P8']['status'], 'exact')
        with patch.object(es, '_DEFECT', 'x_concept_exact_only'):
            self.assertEqual(answer(query())['P2']['status'], 'exact')  # valproate is antiseizure only through the closure
        with patch.object(cc, '_DEFECT', 'x_mentions_kept_coded'):
            self.assertEqual(answer(query(), CODED)['P8']['status'], 'none')
        self.assertEqual(set(es.DEFECTS), {'x_mentions_dropped_stated', 'x_concept_exact_only', 'exclusions_by_window',
                                           'excluded_course_start_only', 'flag_by_window', 'flag_by_step_sources',
                                           'derived_absence_uncoupled'})


def nth(q, profile=es.CONDITIONS_PROFILE_1_1, **extra):
    """`q` with a step C, the first seizure as an Nth occurrence (a derived step, D32), after which B lies; the request's
    conditions. C binds A's own event, so C is coupled (`_coupled_steps`) and is answered by `_coupled_match`."""
    out = {**q, 'steps': [*q['steps'], {'id': 'C', 'concept': 'seizure'}],
           'relations': [*q['relations'], {'id': 'c', 'kind': 'after', 'from': 'C', 'to': 'B', 'min': 0}]}
    return out, {'profile': profile, 'steps': {'C': {'occurrence': {'nth': 1}}}, **extra}


class DerivedTests(unittest.TestCase):
    """Option F: the derived routes (`_derived_chunk` of the store, the relative and the coded modules, and the coded
    module's `derived_inputs`, which the gene module shares) load the records of X, and `_coupled_match` takes the
    per-patient drop (`trajectory_graph.live_prepared`) as `match_prepared` does."""

    ROUTES = (('1.1', es.CONDITIONS_PROFILE_1_1, {}), ('1.2', rc.CONDITIONS_PROFILE_1_2, {}),
              ('1.3', cc.CONDITIONS_PROFILE_1_3, {'exclude_kinds': ['mention']}))

    def test_every_derived_route_answers_the_absence_as_the_plain_request(self):
        plain = {False: answer(query()), True: answer(query(), CODED)}
        for label, profile, extra in self.ROUTES:
            q, conditions = nth(query(), profile, **extra)
            got = answer(q, conditions)
            want = plain[bool(extra)]
            for pid in got:
                # D32: a coupled Nth step's `possible` is undecided (P4's ongoing course), as without an absence
                expected = (('unresolved', 'OCCURRENCE_TIME_COUPLED') if want[pid]['status'] == 'possible'
                            else (want[pid]['status'], want[pid].get('reason')))
                with self.subTest(route=label, pid=pid):
                    self.assertEqual((got[pid]['status'], got[pid].get('reason')), expected)
            self.assertEqual((got['P1']['status'], got['P2']['status'], got['P5']['reason']),
                             ('exact', 'none', 'ABSENCE_EXCLUDED_RECORDS'), label)
            self.assertEqual(got['P8']['status'], 'exact' if extra else 'none', label)  # a letter mention, coded only

    def test_without_the_derived_loads_records_of_x_go_unseen(self):
        # The bypass: the derived loaders read `request.load` alone (P2's valproate dispensing in the period unread).
        q, conditions = nth(query())
        with patch.object(es, 'load_concepts', side_effect=lambda query, per_step, alternatives=None: per_step):
            self.assertEqual(answer(q, conditions)['P2']['status'], 'exact')
        self.assertEqual(answer(q, conditions)['P2']['status'], 'none')

    def test_the_coupled_match_takes_the_per_patient_drop(self):
        calls = []
        live = tg.live_prepared

        def spy(pq, times):
            out = live(pq, times)
            calls.append((pq.absent, out.absent))
            return out
        q, conditions = nth(query('carbamazepine'))  # no patient has a record of carbamazepine: dead everywhere
        twin_q, _ = nth(twin(query('carbamazepine')))
        with patch.object(tg, 'live_prepared', spy), patch.object(tg, 'match_prepared',
                                                                  side_effect=AssertionError('not coupled')):
            got = sc.match(_STATE['store'], q, _STATE['windows'], conditions=conditions)
        self.assertTrue(calls)
        self.assertTrue(all(before and not after for before, after in calls))
        base = sc.match(_STATE['store'], twin_q, _STATE['windows'], conditions=conditions)
        for a, b in zip(got['results'], base['results']):
            if a['status'] in ('exact', 'possible', 'none'):
                self.assertEqual({k: v for k, v in a.items() if k != 'absence_unobserved'}, b, a['patient_id'])
        with patch.object(es, '_LIVE_PREPARED', False), patch.object(tg, 'live_prepared', spy):
            calls.clear()
            sc.match(_STATE['store'], q, _STATE['windows'], conditions=conditions)
            self.assertEqual(calls, [])

    def test_a_derived_step_counting_records_of_x_is_coupled(self):
        # w6-tool's S4 (w6-dev-S4a, snapshot 3, request 1, patient 3-028): P the first and A the last x, C the second y,
        # C 1 to 2 after P, no y between P and A. C's envelope point stands for the second y, a record of X, but the
        # engine's model holds it apart from the records the absence reads: it placed C at 11 and both y records before
        # P. In every world the second y lies at C, inside (P, A): no world. With the coupling, `possible` is undecided.
        events = [ev('x1', ['seizure'], (day(10), day(10))), ev('x2', ['seizure'], (day(50), day(50))),
                  ev('y1', ['rash'], (day(0), day(12))), ev('y2', ['rash'], (day(5), day(12)))]
        q = {'profile': tg.PROFILE_ID, 'scope': 'any',
             'steps': [{'id': 'P', 'concept': 'seizure', 'occurrence': 'first'},
                       {'id': 'A', 'concept': 'seizure', 'occurrence': 'last'}, {'id': 'C', 'concept': 'rash'}],
             'relations': [{'id': 'pc', 'kind': 'after', 'from': 'P', 'to': 'C', 'min': DAY, 'max': 2 * DAY},
                           {'id': 'n', 'kind': 'absent', 'from': 'P', 'to': 'A', 'concept': 'rash'}]}
        # The counts route (D43's two'): a copy of y2 stands for y2 apart from it, and the witness placed y1 in the period.
        counted = [ev('x1', ['seizure'], (day(10), day(10))), ev('x2', ['seizure'], (day(55), day(55))),
                   ev('y1', ['rash'], (day(5), day(54))), ev('y2', ['rash'], (day(56), day(57)))]
        q_count = {**q, 'relations': [{'id': 'ac', 'kind': 'after', 'from': 'A', 'to': 'C', 'min': DAY, 'max': DAY},
                                      q['relations'][1]]}
        nth2 = {'steps': {'C': {'occurrence': {'nth': 2}}}}
        cases = [(label, events, q, {'profile': profile, **nth2, **extra}, ('unresolved', 'OCCURRENCE_TIME_COUPLED'))
                 for label, profile, extra in self.ROUTES]
        cases.append(('count', counted, q_count, {'profile': es.CONDITIONS_PROFILE_1_1,
                                                  'steps': {'C': {'count': {'at_least': 2, 'within': {'span': 3 * DAY}}}}},
                      ('unresolved', 'STEP_CONDITION_UNCERTAIN')))
        windows = {'S': {'start': day(0), 'end': day(400)}}
        for label, evs, q_, conditions, want in cases:
            ingest_ = {**ingest(), 'patients': [{'patient_id': 'S', 'clock_id': 'patient_S', 'events': evs,
                                                 'coverage': [cover('ehr', day(-400), day(800))]}]}
            with self.subTest(label), tempfile.TemporaryDirectory() as tmp, \
                    es.open_store(es.build(ingest_, Path(tmp) / 's')) as store:
                r = sc.match(store, q_, windows, conditions=conditions)['results'][0]
                self.assertEqual((r['status'], r.get('reason')), want)
                twin_r = sc.match(store, twin(q_), windows, conditions=conditions)['results'][0]
                self.assertNotEqual(twin_r['status'], 'none')  # without the absence the request is not refuted
                with patch.object(es, '_DEFECT', 'derived_absence_uncoupled'):  # a unit-test plant (S4 seldom reaches it)
                    self.assertEqual(sc.match(store, q_, windows, conditions=conditions)['results'][0]['status'], 'possible')

    def test_the_counts_post_pass_strips_and_reapplies_the_absence_marks(self):
        from . import store_conditions_counts as counts
        v1 = {'patient_id': 'P5', 'status': 'unresolved', 'reason': 'STEP_CONDITION_UNCERTAIN',
              'relaxed_match': {'certainty': 'possible', 'binding': {'A': 'a'}}, 'complete': False}
        marked = {'patient_id': 'P5', 'status': 'unresolved', 'reason': 'STEP_CONDITION_UNCERTAIN',
                  'relaxed_match': {'certainty': 'possible', 'binding': {'A': 'a'}, 'note': es.MAY_BREAK_ABSENCE},
                  'excluded_absences': ['n'], 'complete': False, 'absence_unobserved': ['n']}
        self.assertEqual(json_of(counts.unmarked(marked, v1)), json_of(v1))
        both = {**marked, 'relaxed_match': {**marked['relaxed_match'], 'note': f'{es.MAY_MAKE_EXACT}; {es.MAY_BREAK_ABSENCE}'}}
        self.assertEqual(json_of(counts.unmarked(both, v1)), json_of(v1))
        # The re-application (`_Answering.exclusions`): a refined exact result for P5 is withdrawn as `match` withdraws it.
        q, conditions = query(), {'profile': es.CONDITIONS_PROFILE_1_1,
                                  'steps': {'C': {'count': {'at_least': 1, 'within': 'window'}}}}
        q = {**q, 'steps': [*q['steps'], {'id': 'C', 'concept': 'seizure'}],
             'relations': [*q['relations'], {'id': 'c', 'kind': 'after', 'from': 'C', 'to': 'B', 'min': 0}]}
        answering = counts._Answering(q, conditions)
        idx = next(i for i, pid in _STATE['store'].query('SELECT patient_idx, patient_id FROM patients') if pid == 'P5')
        windows_by_idx = {idx: _STATE['windows']['P5']}
        refined = {idx: {'patient_id': 'P5', 'status': 'exact', 'binding': {'A': 'a', 'B': 'b', 'C': 'a'},
                         'method': 'test', 'complete': True}}
        derived = {idx: type('D', (), {'points': {}})()}
        out = answering.exclusions(_STATE['store'], answering.request.query, refined, windows_by_idx, derived, None)
        self.assertEqual((out[idx]['status'], out[idx]['reason']), ('unresolved', 'ABSENCE_EXCLUDED_RECORDS'))
        with patch.object(counts, '_D43_DEFECT', 'counts_rerun_drops_absence'):
            out = answering.exclusions(_STATE['store'], answering.request.query, refined, windows_by_idx, derived, None)
        self.assertEqual(out[idx]['status'], 'exact')
        self.assertIn('counts_rerun_drops_absence', counts.DEFECTS)


def json_of(r):
    import json
    return json.dumps(r)


class RefusalTests(unittest.TestCase):
    def test_an_absence_on_a_conditioned_step_is_refused_on_every_route(self):
        q = query()
        for conditions in ({'profile': es.CONDITIONS_PROFILE, 'steps': {'A': {'unit': 'kg', 'ge': '1'}}},
                           {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'B': {'occurrence': {'nth': 2}}}},
                           {'profile': rc.CONDITIONS_PROFILE_1_2, 'steps': {'A': {'count': {'at_least': 2, 'within': 'window'}}}},
                           {**CODED, 'steps': {'B': {'occurrence': {'nth': 1}}}},
                           {'profile': gc.GENE_PROFILE, 'steps': {'A': {'gene': dict(gc.GENE_SPEC)}}}):
            with self.subTest(conditions['profile']), self.assertRaises(es.StoreError) as raised:
                sc.match(_STATE['store'], q, _STATE['windows'], conditions=conditions)
            self.assertEqual(raised.exception.code, 'ABSENCE_ON_CONDITIONED_STEP')
        # another step may carry a condition (Option F)
        q2 = {**q, 'steps': [*q['steps'], {'id': 'W', 'concept': 'weight'}]}
        sc.match(_STATE['store'], q2, _STATE['windows'],
                 conditions={'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {'W': {'unit': 'kg', 'ge': '1'}}})

    def test_a_reserved_name_in_an_absence_is_refused(self):
        for concept, other in ((tg.ALTERNATIVES_PREFIX + 'x', ['valproate', 'rash']), (tg.ENDED_PREFIX + 'x', None)):
            q = query(concept)
            if other is not None:
                q['steps'][1]['concept'] = ['status_epilepticus', 'rash']
            else:
                q['relations'][0]['from_point'] = 'end'
            with self.subTest(concept), self.assertRaises(es.StoreError) as raised:
                sc.reserved_concepts(q)
            self.assertEqual(raised.exception.code, 'RESERVED_CONCEPT_PREFIX')
        with self.assertRaises(es.StoreError):  # a list on the absence makes `any-of:` reserved in a step
            sc.reserved_concepts({**query(['valproate', 'rash']),
                                  'steps': [{'id': 'A', 'concept': tg.ALTERNATIVES_PREFIX + 'y'}, QUERY['steps'][1]]})

    def test_the_references_and_the_sulo_route_refuse_an_absence(self):
        ing = _STATE['ingest']
        windows = {p['patient_id']: _STATE['windows'][p['patient_id']] for p in ing['patients']}
        for call in (lambda: esr.exhaustive_match(ing, query(), windows),
                     lambda: esr.DerivedQuery(ing, query(), {'profile': es.CONDITIONS_PROFILE_1_1, 'steps': {}}),
                     lambda: pr.PreparedReference(ing).match(query(), windows)):
            with self.assertRaises(ValueError) as raised:
                call()
            self.assertEqual(str(raised.exception), 'ABSENCE_UNSUPPORTED')
        from . import trajectory_graph_sulo as sulo
        for call in (lambda: sulo.refuse_absences(query()),
                     lambda: sulo.binding_check(query(), [], {}, None, None, 'exact'),
                     lambda: sulo.full_network_check(None, None, None, query(), [], {}, None, 'exact')):
            with self.assertRaises(sulo.AdapterError) as raised:
                call()
            self.assertEqual(raised.exception.args[0], 'ABSENCE_UNSUPPORTED')
        sulo.refuse_absences(twin(query()))

    def test_the_two_checkers_refuse_an_absence_by_name(self):
        from . import count_narrowing_cases as cn
        with self.assertRaises(ValueError) as raised:
            cn._Question(None, query(), None, ())
        self.assertEqual(str(raised.exception), 'ABSENCE_UNSUPPORTED')
        sys.path.insert(0, str(MOCKUPS))
        import index_anchor_reference as iar
        with self.assertRaises(ValueError) as raised:
            iar.simplify(query(), None, {}, {}, {}, None)
        self.assertEqual(str(raised.exception), 'ABSENCE_UNSUPPORTED')


class IndexAndServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        sys.path.insert(0, str(MOCKUPS))
        import index_simplify
        import server
        import store_parity
        import store_trajectory
        cls.isp, cls.server, cls.parity, cls.st = index_simplify, server, store_parity, store_trajectory

    def spec(self, frm='A', to='B'):
        q = {'profile': tg.PROFILE_ID, 'steps': [{'id': '@index_start', 'concept': 'seizure', 'occurrence': 'first'},
                                                 {'id': 'A', 'concept': 'seizure'}, {'id': 'B', 'concept': 'status_epilepticus'}],
             'relations': [{'id': 'n', 'kind': 'absent', 'from': frm, 'to': to, 'concept': 'antiseizure'}]}
        return {'query': q, 'windows': {'P1': {'start': 0, 'end': 10}},
                'index': {'rule': 'index_anchor_v1', 'start': {'step': '@index_start', 'offset': 0}, 'end': None}}

    def test_an_anchor_endpoint_under_an_index_window_is_refused_by_the_server_and_the_store(self):
        for frm, to in (('START', 'A'), ('A', 'END'), ('START', 'END')):
            spec = self.spec(frm, to)
            with self.subTest((frm, to)), self.assertRaises(self.st.RequestError) as raised:
                self.st.check_request(spec, {'P1': 0})
            self.assertEqual((str(raised.exception), raised.exception.by), ('INDEX_WINDOW_ABSENCE_UNSUPPORTED', 'server'))
            with self.assertRaises(es.StoreError) as raised:
                self.isp.simplify(None, spec['query'], None, spec['index'], {}, {})
            self.assertEqual(raised.exception.code, 'INDEX_WINDOW_ABSENCE_UNSUPPORTED')
        self.st.check_request(self.spec('@index_start', 'B'), {'P1': 0})  # steps only: answered
        self.st.check_request({**self.spec('START', 'A'), 'index': None}, {'P1': 0})  # no index block: answered

    def test_a_forced_empty_absence_is_dropped_before_c1(self):
        q = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'H', 'concept': 'seizure', 'occurrence': 'first'},
                                                 {'id': 'X', 'concept': 'status_epilepticus'}],
             'relations': [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'X', 'min': 0},
                           {'id': 'n', 'kind': 'absent', 'from': 'X', 'to': 'H', 'concept': 'antiseizure'}]}
        self.assertEqual(self.isp._without_forced_empty(q)['relations'], [q['relations'][0]])
        plain = twin(q)
        self.assertIs(self.isp._without_forced_empty(plain), plain)

    def test_c3_does_not_fire_when_an_absence_touches_the_hidden_step(self):
        store = _STATE['store']
        q = {'profile': tg.PROFILE_ID, 'scope': 'any',
             'steps': [{'id': 'H', 'concept': 'seizure', 'occurrence': 'first'}, {'id': 'X', 'concept': 'status_epilepticus'}],
             'relations': [{'id': 'r', 'kind': 'after', 'from': 'H', 'to': 'X', 'min': 1},
                           {'id': 'n', 'kind': 'absent', 'from': 'H', 'to': 'X', 'concept': 'antiseizure'}]}
        index = {'rule': 'index_anchor_v1', 'start': {'step': 'H', 'offset': 0}, 'end': None}
        windows = {'P1': {'start': day(0), 'end': day(400)}}
        found = {'H': {'P1': (1, day(100), day(100))}}
        self.isp.clear_cache()
        self.assertIsNone(self.isp.simplify(store, q, None, index, windows, found)['record']['existential'])
        self.assertEqual(self.isp.simplify(store, twin(q), None, index, windows, found)['record']['existential'], 'H')
        with patch.object(self.isp, '_DEFECT', 'c3_with_absence'):
            self.assertEqual(self.isp.simplify(store, q, None, index, windows, found)['record']['existential'], 'H')
        self.assertIn('c3_with_absence', self.isp.DEFECTS)

    def test_the_hosted_caps(self):
        absent = lambda i, c='x': {'id': f'n{i}', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': c}
        base = {'query': {'steps': [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}], 'relations': []}}
        three = {'query': {**base['query'], 'relations': [absent(i) for i in range(3)]}}
        with self.assertRaises(self.server.SizeError) as raised:
            self.server.check_size(three, hosted=True)
        self.assertEqual(str(raised.exception), 'TOO_MANY_ABSENCES')
        self.server.check_size(three, hosted=False)  # locally the engine's cap of 8 holds
        two = {'query': {**base['query'], 'relations': [absent(0, [f'c{k}' for k in range(9)]), absent(1)]}}
        with self.assertRaises(self.server.SizeError) as raised:
            self.server.check_size(two, hosted=True)
        self.assertEqual(str(raised.exception), 'TOO_MANY_ALTERNATIVES')
        self.server.check_size({'query': {**base['query'], 'relations': [absent(0, ['p', 'q']), absent(1)]}}, hosted=True)
        nine = {'profile': tg.PROFILE_ID, 'steps': [{'id': 'A', 'concept': 'a'}, {'id': 'B', 'concept': 'b'}],
                'relations': [absent(i) for i in range(9)]}
        with self.assertRaises(tg.TrajectoryError) as raised:
            tg.validate_query(nine)
        self.assertEqual(str(raised.exception), 'TOO_MANY_ABSENCES')

    def test_the_clock_conversion_leaves_an_absence_unchanged(self):
        r = {'id': 'n', 'kind': 'absent', 'from': 'A', 'to': 'B', 'concept': 'x', 'from_point': 'end'}
        out = self.parity.to_micros({'profile': tg.PROFILE_ID, 'steps': [], 'relations': [r]})
        self.assertEqual(out['relations'], [r])

    def test_the_served_answer_converts_the_absence_match(self):
        class Facade(self.st.TrajectoryStore):
            def __init__(self):
                self.births, self.events = {'P': 0}, {('P', 'a'): {'id': 'a', 'start': [60_000_000, 60_000_000]}}
        r = {'patient_id': 'P', 'status': 'unresolved', 'reason': 'ABSENCE_EXCLUDED_RECORDS', 'excluded_absences': ['n'],
             'absence_match': {'certainty': 'possible', 'binding': {'A': 'a'}, 'witness': {'A': 120_000_000}, 'method': 'm'},
             'complete': False, 'absence_unobserved': ['n']}
        out = Facade()._patient(r)
        self.assertEqual(out['absence_match']['binding'], {'A': {'id': 'a', 'start': [1, 1]}})
        self.assertEqual(out['absence_match']['witness'], {'A': 2})
        self.assertEqual(out['absence_unobserved'], ['n'])


if __name__ == '__main__':
    unittest.main()
