"""Letter mentions linked to coded records (E3a): `patterns/mention_link.py`.

- The default is unchanged: with `link=None` every function is `mention_layer`'s own, byte for byte, for both timings,
  both bases, with and without `series` and with and without the gold layer; no build, benchmark or page module imports
  the new module.
- The rule on small fixtures: a unique candidate links and (a medication or a diagnosis) is timed to its range
  intersected with the candidate's start; two happenings are ambiguous and no candidate is NIL, both leaving the range
  alone; phenotypes and genes are recorded and not timed; an empty intersection falls back to the range; a medication
  section (medspaCy's pinned rules, read by path) asks for an open exposure.
- On cohorts a linked ingest differs from the unlinked one only in mention starts and evidence, and a start only ever
  narrows.
- Truth-free: an AST tripwire (no truth, data-quality, mention-annotation or time-expression name; no dynamic access; the
  record keys read are pinned), and the behavioural tests, which are the guarantee (the output is unchanged when the truth,
  the truth links and the annotations' extras are deleted, the records shuffled, and the patient's own annotations removed
  from the linker's input).
- Planted defects change the result (`wrong_target`, `gene_timed`, `all_kinds`, `no_open_filter`, `nearest_not_unique`,
  `ancestor_tier_timed`); the soundness verdicts are the evaluator's (`tools/test_e3_evaluate.py`).
- Provenance: the entry exists only under the option, a rerun is identical, and (DuckDB) the snapshot moves if and only if
  the option is on, with the event count unchanged.
Cohorts: the page's and seed 4601 (development data; the ruled run is `tools/e3_evaluate.py ruled`).
"""
import ast
import json
from pathlib import Path
import random
import subprocess
import sys
import tempfile
import unittest

from . import mention_layer as ml
from . import mention_link as lk
from . import store_conditions_gene as gc
from . import synthetic_ingest as si
from . import synthetic_mentions as sm

try:
    import duckdb  # noqa: F401
except ImportError:  # pragma: no cover - the store extra is optional
    duckdb = None

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools')):
    if _p not in sys.path:
        sys.path.insert(0, _p)
import e1_gold_layer as gold  # noqa: E402

SEEDS = (None, 4601)
D30, NORMALISED, LINKED = 'at_or_before_letter', sm.NORMALISED, lk.LINKED
BANNED = ('truth', 'truth_event_id', 'quality', 'mentions', 'time_expression', 'historical')
_STATE = {}
BANNED_NAMES = {'getattr', 'setattr', 'eval', 'exec', '__import__', 'importlib', 'globals', 'locals', 'vars', 'compile',
                'operator', 'itemgetter', 'attrgetter', 'import_module'}
RECORD_KEYS = {'records', 'kind', 'source', 'record_id', 'text'}


def canon(value):
    return ml.canonical(value)


def copy(value):
    return json.loads(json.dumps(value))


def cohorts():
    for seed in SEEDS:
        yield seed, _STATE['cohort'][seed]


def day(n):
    return n * 86_400_000_000


# A fixture: one letter at day 100, mentions at the given spans, a catalogue and the coded events.
CATALOGUE = {'asm': {'kind': 'medication'}, 'asm2': {'kind': 'medication'}, 'dx': {'kind': 'diagnosis'},
             'dx_parent': {'kind': 'diagnosis'}, 'ph': {'kind': 'phenotype'}, 'ph_child': {'kind': 'phenotype'},
             'gene:G': {'kind': 'gene'}, 'cls': {'kind': 'drug_class'}}
ANCESTORS = {'ph_child': ['ph'], 'dx': ['dx_parent']}


def coded(event_id, kind, concept, lo, hi, end=None):
    out = {'event_id': event_id, 'kind': kind, 'concepts': [concept], 'start': [day(lo), day(hi)],
           'evidence': {'source': 'ehr', 'record_id': event_id}}
    if end is not None:
        out['end'] = end
    return out


def exposure(event_id, concept, lo, hi, stop=None):
    return coded(event_id, 'medication_exposure', concept, lo, hi, [day(lo), None] if stop is None else [day(stop), day(stop)])


def fixture(sentence, concept, rng, others):
    """(patient, converted) for a letter whose `sentence` holds the word 'X' as the mention, of `concept` with range `rng`."""
    a = sentence.index('X')
    text = sentence
    patient = {'records': [{'kind': 'note', 'source': 'ehr', 'record_id': 'N1', 'text': text}]}
    mention = {'event_id': 'ehr/N1#m0', 'kind': 'mention', 'concepts': [concept], 'start': [day(rng[0]), day(rng[1])],
               'evidence': {'source': 'ehr', 'record_id': 'N1', 'occurred': {'earliest': '0001-04-11T00:00'},
                            'mention': {'span': [a, a + 1]}}}
    return patient, {'events': [mention, *others]}


def link(patient, converted):
    return lk.link_patient(patient, converted, CATALOGUE, ANCESTORS)


def mention_of(out):
    return next(e for e in out['events'] if e['kind'] == 'mention')


class DefaultTests(unittest.TestCase):
    def test_with_no_link_it_is_the_layer_wrappers_own_output_byte_for_byte(self):
        for seed, cohort in cohorts():
            layer = _STATE['layer'][seed]
            for base in (si, gc):
                for timing in (D30, NORMALISED):
                    for series in (False, True):
                        for use in (None, layer):
                            self.assertEqual(
                                canon(lk.synthetic_ingest(cohort, timing, series, base, use)),
                                canon(ml.synthetic_ingest(cohort, timing, series, base, use)), (seed, base, timing, series))
            self.assertEqual(canon(lk.synthetic_ingest(cohort)), canon(si.synthetic_ingest(cohort)))
            self.assertNotIn('mention_link', lk.synthetic_ingest(cohort)['provenance'])

    def test_the_other_functions_with_no_link(self):
        cohort = _STATE['cohort'][None]
        skipped_a, skipped_b, counts_a, counts_b = {}, {}, {}, {}
        a = list(lk.iter_patients(cohort, skipped_a, NORMALISED, True, gc, counts_a))
        b = list(ml.iter_patients(cohort, skipped_b, NORMALISED, True, gc, counts_b))
        self.assertEqual((canon(a), skipped_a, counts_a), (canon(b), skipped_b, counts_b))
        patient, codes = cohort['patients'][3], si._codes(cohort)
        self.assertEqual(canon(lk.convert_patient(patient, codes, NORMALISED)), canon(ml.convert_patient(patient, codes, NORMALISED)))
        self.assertEqual(canon(lk.synthetic_provenance(cohort, skipped_a, NORMALISED, True, gc, counts_a)),
                         canon(ml.synthetic_provenance(cohort, skipped_a, NORMALISED, True, gc, counts_a)))

    def test_the_option_is_named_and_a_link_needs_the_catalogue(self):
        cohort = _STATE['cohort'][None]
        patient, codes = cohort['patients'][0], si._codes(cohort)
        with self.assertRaises(ValueError):
            lk.convert_patient(patient, codes, link=LINKED)
        with self.assertRaises(ValueError):
            lk.link_patient(patient, {'events': []}, CATALOGUE, ANCESTORS, 'linked_v2')

    def test_no_build_benchmark_or_page_module_imports_it(self):
        import e3_evaluate as ev
        # E3b's measuring tool builds on the linker by design (decision log, E3b); no build, benchmark or page module does.
        # E5a's tool builds on E3b's and so imports the linker's tools too.
        self.assertEqual(sorted(set(ev.importers()) - {'tools/e3_measure.py', 'tools/e5_measure.py', 'tools/e1d_evaluate.py',
                                                           'demos/mockups/store_served.py', 'tools/e0c_measure.py'}), [])
        for text in ((ROOT / 'tools/scaling_build_worker.py').read_text(), (ROOT / 'patterns/build_record.py').read_text()):
            self.assertNotIn('mention_link', text)

    @unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
    def test_the_default_build_has_the_converters_snapshot_and_the_option_moves_it(self):
        from . import execution_store as es
        cohort = _STATE['cohort'][None]
        with tempfile.TemporaryDirectory(prefix='e3a-store-') as tmp:
            plain = Path(es.build(si.synthetic_ingest(cohort), Path(tmp) / 'a')).name
            same = Path(es.build(lk.synthetic_ingest(cohort), Path(tmp) / 'b')).name
            doc = lk.synthetic_ingest(cohort, link=LINKED)
            linked = Path(es.build(doc, Path(tmp) / 'c')).name
            again = Path(es.build(lk.synthetic_ingest(cohort, link=LINKED), Path(tmp) / 'd')).name
        self.assertEqual(plain, same)
        self.assertNotEqual(plain, linked)
        self.assertEqual(linked, again)
        self.assertEqual(sum(len(p['events']) for p in doc['patients']),
                         sum(len(p['events']) for p in si.synthetic_ingest(cohort)['patients']))


class RuleTests(unittest.TestCase):
    def test_a_unique_medication_links_and_is_timed(self):
        patient, conv = fixture('X.', 'asm', (0, 100), [exposure('ehr/O1', 'asm', 40, 40)])
        m = mention_of(link(patient, conv))
        self.assertEqual(m['start'], [day(40), day(40)])
        self.assertEqual(m['evidence']['link'], {'rule': LINKED, 'targets': ['ehr/O1'], 'candidates': 1, 'tier': 'equal',
                                                 'timed': True})

    def test_two_courses_of_one_medicine_are_ambiguous_and_the_range_stays(self):
        patient, conv = fixture('X.', 'asm', (0, 100), [exposure('ehr/O1', 'asm', 40, 40), exposure('ehr/O2', 'asm', 60, 60)])
        out = link(patient, conv)
        self.assertEqual(mention_of(out), mention_of(conv))
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'ambiguous')

    def test_nearest_not_unique_links_the_nearer_course_and_the_timing_misses(self):
        """Two courses meet the range; the true one (day 20) is the farther from the range's middle (day 50). Unique-only
        leaves the range alone, so it holds day 20; the planted tie rule narrows it to day 60 and misses day 20."""
        patient, conv = fixture('X.', 'asm', (0, 100), [exposure('ehr/O1', 'asm', 20, 20), exposure('ehr/O2', 'asm', 60, 60)])
        self.assertEqual(mention_of(link(patient, conv))['start'], [day(0), day(100)])
        try:
            lk._DEFECT = 'nearest_not_unique'
            m = mention_of(link(patient, conv))
        finally:
            lk._DEFECT = None
        self.assertEqual(m['start'], [day(60), day(60)])
        self.assertFalse(m['start'][0] <= day(20) <= m['start'][1])

    def test_a_range_that_meets_one_course_only_links_it(self):
        patient, conv = fixture('X.', 'asm', (0, 50), [exposure('ehr/O1', 'asm', 40, 40), exposure('ehr/O2', 'asm', 60, 60)])
        self.assertEqual(mention_of(link(patient, conv))['evidence']['link']['targets'], ['ehr/O1'])

    def test_no_candidate_is_nil_and_another_concept_is_not_a_candidate(self):
        patient, conv = fixture('X.', 'asm', (0, 100), [exposure('ehr/O1', 'asm2', 40, 40)])
        out = link(patient, conv)
        self.assertEqual(mention_of(out), mention_of(conv))
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['reason'], 'no_candidate')

    def test_a_diagnosis_links_records_that_meet_and_is_ambiguous_otherwise(self):
        records = [coded('ehr/C1', 'condition', 'dx', 40, 40), coded('reg/R1', 'registry_entry', 'dx', 40, 41)]
        patient, conv = fixture('X.', 'dx', (0, 100), records)
        m = mention_of(link(patient, conv))
        self.assertEqual(m['start'], [day(40), day(41)])
        self.assertEqual(m['evidence']['link']['targets'], ['ehr/C1', 'reg/R1'])
        records[1] = coded('reg/R1', 'registry_entry', 'dx', 80, 80)
        patient, conv = fixture('X.', 'dx', (0, 100), records)
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'ambiguous')

    def test_a_diagnosis_does_not_link_through_an_ancestor_concept(self):
        patient, conv = fixture('X.', 'dx', (0, 100), [coded('ehr/C1', 'condition', 'dx_parent', 40, 40)])
        d = lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]
        self.assertEqual((d['status'], d['reason']), ('nil', 'compatible_only'))

    def test_phenotypes_and_genes_are_recorded_and_not_timed(self):
        patient, conv = fixture('X.', 'ph_child', (0, 100), [coded('ehr/C1', 'condition', 'ph', 40, 40)])
        m = mention_of(link(patient, conv))
        self.assertEqual(m['start'], [day(0), day(100)])
        self.assertEqual((m['evidence']['link']['tier'], m['evidence']['link']['timed']), ('compatible', False))
        patient, conv = fixture('X.', 'gene:G', (0, 100), [coded('lab/G1', 'genetic_result', 'gene:G', 40, 40)])
        m = mention_of(link(patient, conv))
        self.assertEqual((m['start'], m['evidence']['link']['timed']), ([day(0), day(100)], False))

    def test_a_start_outside_the_range_is_not_a_candidate_and_the_intersection_is_never_empty(self):
        patient, conv = fixture('X.', 'asm', (0, 30), [exposure('ehr/O1', 'asm', 40, 40)])
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'nil')
        counts = {}
        patient, conv = fixture('X.', 'dx', (0, 40), [coded('ehr/C1', 'condition', 'dx', 40, 50),
                                                       coded('reg/R1', 'registry_entry', 'dx', 40, 40)])
        lk.link_patient(patient, conv, CATALOGUE, ANCESTORS, counts=counts)
        # every candidate meets the range, so the hull meets it: `fallback_disjoint` is a guard that cannot fire
        self.assertEqual(mention_of(link(patient, conv))['start'], [day(40), day(40)])
        self.assertNotIn('fallback_disjoint', counts)

    def test_an_unsupported_concept_kind_is_left_alone(self):
        patient, conv = fixture('X.', 'cls', (0, 100), [exposure('ehr/O1', 'asm', 40, 40)])
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'unsupported')

    def test_counts_are_kept_by_status_kind_and_reason(self):
        patient, conv = fixture('X.', 'asm', (0, 100), [exposure('ehr/O1', 'asm', 40, 40)])
        counts = {}
        lk.link_patient(patient, conv, CATALOGUE, ANCESTORS, counts=counts)
        self.assertEqual(counts, {'linked_medication': 1, 'timed_medication': 1})


class SectionTests(unittest.TestCase):
    OPEN, CLOSED = exposure('ehr/O1', 'asm', 10, 10), exposure('ehr/O2', 'asm', 30, 30, stop=50)

    def test_the_headers_are_the_medication_rules_of_the_pinned_medspacy_patterns(self):
        rules = json.loads((ROOT / 'tools/extraction/data/medspacy/en_section_patterns.json').read_text())['section_rules']
        self.assertEqual(lk.section_literals(), list(dict.fromkeys(r['literal'] for r in rules if r['category'] == 'medications')))
        self.assertIn('CURRENT MEDICATIONS:', lk.section_literals())

    def test_a_pinned_header_asks_for_an_open_exposure(self):
        text = 'Plan. Current medications: X, y.'
        for header, expect in (('Current medications: X', ['ehr/O1']), ('Notes: X', None)):
            patient, conv = fixture('Plan. ' + header + '.', 'asm', (0, 100), [self.OPEN, self.CLOSED])
            status = lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]
            self.assertEqual(status['targets'] or None, expect, header)
        self.assertEqual(lk.section_headers(text, text.index('X')), ['CURRENT MEDICATIONS:', 'MEDICATIONS:'])

    def test_the_headers_stop_at_the_sentence(self):
        text = 'Medications: none. Seen X.'
        self.assertEqual(lk.section_headers(text, text.index('X')), [])

    def test_the_two_defects_the_cohorts_do_not_move_are_visible_on_fixtures(self):
        patient, conv = fixture('Plan. Current medications: X.', 'asm', (0, 100), [self.OPEN, self.CLOSED])
        patient2, conv2 = fixture('X.', 'dx', (0, 100), [coded('ehr/C1', 'condition', 'dx_parent', 40, 40)])
        try:
            lk._DEFECT = 'no_open_filter'
            self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'ambiguous')
            lk._DEFECT = 'ancestor_tier_timed'
            d = lk.decisions(patient2, conv2, CATALOGUE, ANCESTORS)[0]
            self.assertEqual((d['status'], d['timed'], d['tier']), ('linked', True, 'compatible'))
        finally:
            lk._DEFECT = None
        self.assertEqual(lk.decisions(patient, conv, CATALOGUE, ANCESTORS)[0]['status'], 'linked')

    def test_the_generators_own_wording_is_not_in_the_pinned_rules(self):
        """The gap, pinned: medspaCy's rules have the plural ('CURRENT MEDICATIONS:'); the generator writes
        'Current medication: '. This project adds no cue of its own, so the filter does not fire on generator letters."""
        text = 'Current medication: X.'
        self.assertEqual(lk.section_headers(text, text.index('X')), [])


class CohortTests(unittest.TestCase):
    def test_a_linked_ingest_differs_only_in_mention_starts_and_evidence_and_only_narrows(self):
        for seed, cohort in cohorts():
            for timing in (D30, NORMALISED):
                plain = lk.synthetic_ingest(cohort, timing)
                linked = lk.synthetic_ingest(cohort, timing, link=LINKED)
                changed = 0
                for a, b in zip(plain['patients'], linked['patients']):
                    self.assertEqual([e['event_id'] for e in a['events']], [e['event_id'] for e in b['events']])
                    self.assertEqual({k: v for k, v in a.items() if k != 'events'}, {k: v for k, v in b.items() if k != 'events'})
                    for x, y in zip(a['events'], b['events']):
                        if x == y:
                            continue
                        changed += 1
                        self.assertEqual(x['kind'], 'mention')
                        self.assertEqual({k: v for k, v in x.items() if k not in ('start', 'evidence')},
                                         {k: v for k, v in y.items() if k not in ('start', 'evidence')})
                        self.assertEqual({k: v for k, v in x['evidence'].items()},
                                         {k: v for k, v in y['evidence'].items() if k != 'link'})
                        self.assertTrue(x['start'][0] <= y['start'][0] <= y['start'][1] <= x['start'][1])
                self.assertGreater(changed, 100, (seed, timing))
                prov = linked['provenance']
                self.assertEqual({k: v for k, v in prov.items() if k != 'mention_link'}, plain['provenance'])
                entry = prov['mention_link']
                self.assertEqual(entry['module'], {lk.MODULE: lk.module_sha256()})
                self.assertEqual(entry['section_patterns']['sha256'], lk.section_provenance()['sha256'])
                self.assertGreater(entry['counts']['timed_medication'], 100)

    def test_a_rerun_is_identical(self):
        cohort = _STATE['cohort'][None]
        self.assertEqual(canon(lk.synthetic_ingest(cohort, NORMALISED, link=LINKED)),
                         canon(lk.synthetic_ingest(cohort, NORMALISED, link=LINKED)))

    def test_a_layer_is_linked_too(self):
        cohort, layer = _STATE['cohort'][None], _STATE['layer'][None]
        self.assertEqual(canon(lk.synthetic_ingest(cohort, NORMALISED, layer=layer, link=LINKED)['patients']),
                         canon(lk.synthetic_ingest(cohort, NORMALISED, link=LINKED)['patients']))
        doc = lk.synthetic_ingest(cohort, NORMALISED, layer=layer, link=LINKED)
        self.assertIn('mention_source', doc['provenance'])
        self.assertIn('mention_link', doc['provenance'])

    def test_a_defect_changes_the_result_and_is_off_again_after(self):
        cohort = _STATE['cohort'][None]
        normal = canon(lk.synthetic_ingest(cohort, D30, link=LINKED)['patients'])
        for name in ('wrong_target', 'gene_timed', 'all_kinds', 'nearest_not_unique'):
            lk._DEFECT = name
            try:
                moved = canon(lk.synthetic_ingest(cohort, D30, link=LINKED)['patients'])
            finally:
                lk._DEFECT = None
            self.assertNotEqual(moved, normal, name)
        self.assertEqual(canon(lk.synthetic_ingest(cohort, D30, link=LINKED)['patients']), normal)
        self.assertEqual(set(lk.RULED_DEFECTS), {'wrong_target', 'gene_timed'})
        self.assertLessEqual(set(lk.RULED_DEFECTS), set(lk.DEFECTS))


def strip_truth(cohort):
    """A copy without the truth, the data-quality cases, every truth link and the annotations' extras (the annotations'
    spans, concepts and assertions stay: the converter needs them)."""
    out = copy(cohort)
    for patient in out['patients']:
        patient.pop('truth', None)
        patient['quality'] = []
        for record in patient['records']:
            record.pop('truth_event_id', None)
            for m in record.get('mentions', []):
                for key in ('truth_event_id', 'time_expression', 'historical'):
                    m.pop(key, None)
    return out


class TruthFreeTests(unittest.TestCase):
    @staticmethod
    def names(path):
        tree = ast.parse(path.read_text(encoding='utf-8'))
        out = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        out |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        out |= {n.arg for n in ast.walk(tree) if isinstance(n, ast.arg)}
        out |= {n.value for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str)
                and len(n.value) < 40 and ' ' not in n.value}
        return tree, out

    def test_the_linker_names_no_truth_or_annotation_field(self):
        tree, names = self.names(ROOT / 'patterns/mention_link.py')
        for word in BANNED:
            self.assertNotIn(word, names, f'mention_link.py names {word}')
        self.assertFalse(names & (BANNED_NAMES - {'compile'}))  # `re.compile` is the regex module's
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                          and any(x in ast.unparse(n) for x in ('e1_truth_strip', 'e0_measure', 'tools'))])

    def test_the_record_keys_it_reads_are_pinned(self):
        """Every constant subscript key in `note_texts` (the one function that reads a patient's records) is one of the
        letter's own fields; nothing else reads a record."""
        tree = ast.parse((ROOT / 'patterns/mention_link.py').read_text(encoding='utf-8'))
        fn = next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == 'note_texts')
        keys = {n.slice.value for n in ast.walk(fn) if isinstance(n, ast.Subscript) and isinstance(n.slice, ast.Constant)}
        self.assertEqual(keys, RECORD_KEYS)
        self.assertEqual({n.name for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)
                          and any(isinstance(m, ast.Name) and m.id == 'patient' for m in ast.walk(n))},
                         {'note_texts', 'decisions', 'link_patient', 'convert_patient', 'iter_patients'})
        patient_uses = [ast.unparse(n) for n in ast.walk(tree) if isinstance(n, ast.Subscript)
                        and isinstance(n.value, ast.Name) and n.value.id == 'patient']
        self.assertEqual(patient_uses, ["patient['records']"])

    def test_the_output_is_unchanged_when_the_truth_is_deleted_and_the_records_shuffled(self):
        for seed, cohort in cohorts():
            stripped = strip_truth(cohort)
            shuffled = copy(stripped)
            rng = random.Random(7)
            for patient in shuffled['patients']:
                rng.shuffle(patient['records'])
            for timing in (D30, NORMALISED):
                base = canon(lk.synthetic_ingest(cohort, timing, link=LINKED))
                self.assertEqual(base, canon(lk.synthetic_ingest(stripped, timing, link=LINKED)), (seed, timing))
                self.assertEqual(base, canon(lk.synthetic_ingest(shuffled, timing, link=LINKED)), (seed, timing))

    def test_the_linker_does_not_read_the_patients_own_annotations(self):
        cohort = _STATE['cohort'][None]
        catalogue, ancestors, codes = cohort['concepts'], si.ancestor_closure(cohort['concepts']), si._codes(cohort)
        for patient in cohort['patients'][:25]:
            converted, _ = sm.convert_patient(patient, codes, NORMALISED)
            bare = {'records': [{k: v for k, v in r.items() if k not in ('mentions', 'truth_event_id')}
                                for r in patient['records']]}
            self.assertEqual(canon(lk.link_patient(patient, converted, catalogue, ancestors)),
                             canon(lk.link_patient(bare, converted, catalogue, ancestors)))


def setUpModule():
    _STATE['cohort'], _STATE['layer'] = {}, {}
    for seed in SEEDS:
        with tempfile.TemporaryDirectory(prefix='e3a-cohort-') as tmp:
            args = [sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', f'{tmp}/cohort.json']
            subprocess.run(args + ([] if seed is None else ['--seed', str(seed)]), check=True, capture_output=True, cwd=ROOT)
            _STATE['cohort'][seed] = json.loads(Path(f'{tmp}/cohort.json').read_text(encoding='utf-8'))
        _STATE['layer'][seed] = gold.gold_layer(_STATE['cohort'][seed])


if __name__ == '__main__':
    unittest.main()
