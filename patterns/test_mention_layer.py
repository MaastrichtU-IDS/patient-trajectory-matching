"""The mention layer (E1a): `patterns/mention_layer.py`, `schemas/mention-layer-1.0.schema.json` and
`tools/e1_gold_layer.py`.

- The default is unchanged: with no layer the wrapper is `synthetic_mentions`' own, byte for byte, for both timings and
  both bases, with and without `series`; no build, benchmark or page module imports the new modules.
- The gold layer (every note's own annotations exported as a layer) through the wrapper reproduces the converter's
  output for arm G (D30 timing) and arm GT (`normalised_v1`): 0 differing patients; the provenance differs only by
  `mention_source`.
- The layer is read (negative controls): empty mentions give no mention events, rotated concepts change every mention
  event, and the output is unchanged when the cohort's own mentions, truth links, truth and data-quality cases are
  deleted.
- Each named refusal, planted once per cohort, is refused by its own code; the unperturbed layer is accepted. The
  planted shape failures the schema can express also fail the JSON schema; the module-only ones are pinned as such.
- Truth-free: an AST tripwire (the wrapper and the tool name no truth, data-quality or time-expression field, read no
  record's `mentions`, use no dynamic access), and the behavioural tests, which are the guarantee (the output is
  unchanged when the truth is deleted); `note_projection` returns exactly the fields an extractor may see.
- Provenance: two builds from the same layer are identical; the input digest (and the snapshot, with DuckDB) moves if
  and only if the layer's digest does.
Cohorts: the page's, and seeds 6401 and 6402 (development data; the ruled run is `tools/e1_gold_layer.py ruled`).
"""
import ast
from contextlib import redirect_stdout
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from . import mention_layer as ml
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
import e1_truth_strip as strip  # noqa: E402

SEEDS = (None, 6401, 6402)  # None: the page's cohort, the generator's default seed
BANNED = ('truth', 'truth_event_id', 'quality', 'time_expression')
_STATE = {}
D30, NORMALISED = 'at_or_before_letter', sm.NORMALISED


def canon(value):
    return ml.canonical(value)


def copy(value):
    return json.loads(json.dumps(value))


def cohorts():
    for seed in SEEDS:
        yield seed, _STATE['cohort'][seed], _STATE['layer'][seed]


def first_note_with_mentions(layer):
    return next(e for e in layer['notes'] if e['annotations'])


EXTRACTOR = {'name': 'x', 'version': '1', 'code_sha256': 'c' * 64, 'lexicon_sha256': 'e' * 64}


def reseal(layer):
    return ml.seal(layer)


refused, planted = gold.refusal_of, gold.plant


class DefaultTests(unittest.TestCase):
    def test_with_no_layer_it_is_synthetic_mentions_byte_for_byte(self):
        for seed, cohort, _ in cohorts():
            for base in (si, gc):
                for timing in (D30, NORMALISED):
                    for series in (False, True):
                        self.assertEqual(canon(ml.synthetic_ingest(cohort, timing, series, base)),
                                         canon(sm.synthetic_ingest(cohort, timing, series, base)), (seed, base, timing, series))
            self.assertEqual(canon(ml.synthetic_ingest(cohort)), canon(si.synthetic_ingest(cohort)))
            self.assertEqual(canon(ml.synthetic_ingest(cohort, series=True, base=gc)), canon(gc.synthetic_ingest(cohort, series=True)))
            self.assertNotIn('mention_source', ml.synthetic_ingest(cohort)['provenance'])

    def test_the_other_functions_with_no_layer(self):
        cohort = _STATE['cohort'][None]
        skipped_a, skipped_b = {}, {}
        a = list(ml.iter_patients(cohort, skipped_a, NORMALISED, True, gc))
        b = list(sm.iter_patients(cohort, skipped_b, NORMALISED, True, gc))
        self.assertEqual(canon(a), canon(b))
        self.assertEqual(skipped_a, skipped_b)
        patient = cohort['patients'][3]
        codes = si._codes(cohort)
        self.assertEqual(canon(ml.convert_patient(patient, codes, NORMALISED)), canon(sm.convert_patient(patient, codes, NORMALISED)))
        self.assertEqual(canon(ml.synthetic_provenance(cohort, skipped_a, NORMALISED, True, gc, {})),
                         canon(sm.synthetic_provenance(cohort, skipped_a, NORMALISED, True, gc, {})))

    def test_no_build_benchmark_or_page_module_imports_it(self):
        allowed = {'patterns/mention_layer.py', 'patterns/test_mention_layer.py', 'tools/e1_gold_layer.py',
                   # E1b's tools and tests read a layer or build one (they import nothing a build or a page loads)
                   'tools/extract_mentions.py', 'tools/e1_evaluate.py', 'tools/test_extraction.py',
                   'tools/test_e1_evaluate.py', 'tools/extract_mentions2.py', 'tools/e1b2_evaluate.py',
                   'tools/test_e1b2.py', 'tools/e1_measure.py', 'tools/test_e1_measure.py',
                   # E3a: the linker wraps this layer wrapper; its evaluator and tests read it
                   'patterns/mention_link.py', 'patterns/test_mention_link.py', 'tools/e3_evaluate.py',
                   'tools/test_e3_evaluate.py', 'tools/e3_measure.py', 'tools/test_e3_measure.py',
                   # E5a: the anchored arms' tool and its tests
                   'tools/e5_measure.py', 'tools/test_e5_measure.py',
                   # E1d: the challenge-set evaluator and its tests read the layer path and the generator's wrapper
                   'tools/e1d_evaluate.py', 'tools/test_e1d_evaluate.py',
                   # E0c: normalised_v2 composes with the layer and the converter's wrapper; its tool and tests read them
                   'patterns/synthetic_mentions2.py', 'patterns/test_mention_time2.py', 'tools/e0c_measure.py',
                   'tools/test_e0c_measure.py'}
        seen = 0
        for path in sorted(ROOT.rglob('*.py')):
            rel = path.relative_to(ROOT)
            if any(part.startswith('.') or part in ('node_modules', 'build', 'dist') for part in rel.parts):
                continue
            seen += 1
            tree = ast.parse(path.read_text(encoding='utf-8'))
            names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            names |= {n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            if rel.as_posix() not in allowed:
                self.assertFalse({x for x in names if x.split('.')[-1] in ('mention_layer', 'e1_gold_layer')}, rel.as_posix())
        self.assertGreater(seen, 100)
        # Neither the scaling build's file list nor the page server names it.
        for text in ((ROOT / 'tools/scaling_build_worker.py').read_text(), (ROOT / 'patterns/build_record.py').read_text()):
            self.assertNotIn('mention_layer', text)

    @unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
    def test_the_default_build_has_the_converters_snapshot(self):
        from . import execution_store as es
        cohort = _STATE['cohort'][None]
        with tempfile.TemporaryDirectory(prefix='e1a-store-') as tmp:
            plain = Path(es.build(si.synthetic_ingest(cohort), Path(tmp) / 'a')).name
            same = Path(es.build(ml.synthetic_ingest(cohort), Path(tmp) / 'b')).name
        self.assertEqual(plain, same)


class GoldIdentityTests(unittest.TestCase):
    def test_the_gold_layer_reproduces_arm_g_and_arm_gt(self):
        for seed, cohort, layer in cohorts():
            for timing in (D30, NORMALISED):
                plain = sm.synthetic_ingest(cohort, timing, True, gc)
                through = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
                self.assertEqual([p for p in through['patients'] if canon(p) != canon(next(
                    q for q in plain['patients'] if q['patient_id'] == p['patient_id']))], [], (seed, timing))
                self.assertEqual(canon(through['patients']), canon(plain['patients']))
                self.assertEqual(canon({k: v for k, v in through.items() if k != 'provenance'}),
                                 canon({k: v for k, v in plain.items() if k != 'provenance'}))
                self.assertEqual(canon({k: v for k, v in through['provenance'].items() if k != 'mention_source'}),
                                 canon(plain['provenance']))
                self.assertIn('mention_source', through['provenance'])

    def test_arm_g_is_what_store_parity_builds(self):
        """store_parity.build converts through `gc.iter_patients(series=True)`; the layer's patients are the same."""
        for seed, cohort, layer in cohorts():
            skipped = {}
            built = list(gc.iter_patients(cohort, skipped, series=True))
            through = ml.synthetic_ingest(cohort, D30, True, gc, layer=layer)
            self.assertEqual(canon(built), canon(through['patients']), seed)
            self.assertEqual(through['provenance']['skipped'], dict(sorted(skipped.items())))

    def test_the_gold_layer_has_every_note_and_every_mention(self):
        for seed, cohort, layer in cohorts():
            notes = ml.cohort_notes(cohort)
            self.assertEqual(layer['header']['note_count'], len(notes))
            self.assertEqual(layer['header']['mention_count'], sum(len(r['mentions']) for r in notes.values()))
            self.assertEqual(layer['header']['kind'], 'gold')
            self.assertIsNone(layer['header']['extractor'])
            self.assertEqual(layer['header']['notes_sha256'], ml.cohort_notes_sha256(cohort))
            self.assertIsNone(refused(cohort, layer))

    def test_the_gold_layer_carries_no_link_to_the_truth(self):
        for _, _, layer in cohorts():
            fields = {k for e in layer['notes'] for m in e['annotations'] for k in m}
            self.assertLessEqual(fields, set(ml.CONVERTER_FIELDS) | set(ml.optional_mention_fields()))
            self.assertEqual(set(ml.optional_mention_fields()), {'historical', 'time_expression'})

    def test_the_cli_export_writes_a_layer_that_checks(self):
        cohort = _STATE['cohort'][6401]
        with tempfile.TemporaryDirectory(prefix='e1a-cli-') as tmp:
            Path(f'{tmp}/c.json').write_text(json.dumps(cohort), encoding='utf-8')
            with redirect_stdout(io.StringIO()):
                self.assertEqual(gold.main(['export', '--cohort', f'{tmp}/c.json', '--output', f'{tmp}/l.json']), 0)
            loaded = ml.load_layer(f'{tmp}/l.json')
        self.assertEqual(loaded, _STATE['layer'][6401])
        self.assertIsNone(refused(cohort, loaded))
        with self.assertRaises(ml.LayerRefused) as ctx:
            ml.load_layer('/nonexistent/layer.json')
        self.assertEqual(ctx.exception.code, 'MENTION_LAYER_BAD_FIELD')

    def test_the_identity_probe_reports_zero(self):
        out = gold.identity(_STATE['cohort'][6401])
        self.assertEqual((out['G']['differing_patients'], out['GT']['differing_patients']), (0, 0))
        self.assertTrue(all(out['default_equals_synthetic_mentions'].values()))


class NegativeControlTests(unittest.TestCase):
    def test_a_layer_with_no_mentions_gives_no_mention_events(self):
        for seed, cohort, layer in cohorts():
            empty = copy(layer)
            for e in empty['notes']:
                e['annotations'] = []
            empty['header']['mention_count'] = 0
            empty = reseal(empty)
            out = ml.synthetic_ingest(cohort, D30, True, gc, layer=empty)
            plain = sm.synthetic_ingest(cohort, D30, True, gc)
            self.assertEqual(sum(1 for p in out['patients'] for e in p['events'] if e['kind'] == 'mention'), 0, seed)
            for a, b in zip(out['patients'], plain['patients']):
                self.assertEqual(canon(a['events']), canon([e for e in b['events'] if e['kind'] != 'mention']))
                self.assertEqual(canon(a['coverage']), canon(b['coverage']))

    def test_rotated_concepts_change_every_mention_event(self):
        for seed, cohort, layer in cohorts():
            ids = sorted(cohort['concepts'])
            rotated = copy(layer)
            for e in rotated['notes']:
                for m in e['annotations']:
                    m['concept'] = ids[(ids.index(m['concept']) + 1) % len(ids)]
            rotated = reseal(rotated)
            out = ml.synthetic_ingest(cohort, D30, True, gc, layer=rotated)
            plain = sm.synthetic_ingest(cohort, D30, True, gc)
            total = 0
            for a, b in zip(out['patients'], plain['patients']):
                x = {e['event_id']: e for e in a['events'] if e['kind'] == 'mention'}
                y = {e['event_id']: e for e in b['events'] if e['kind'] == 'mention'}
                self.assertEqual(set(x), set(y))
                for k in x:
                    total += 1
                    self.assertNotEqual(x[k]['concepts'], y[k]['concepts'], (seed, k))
            self.assertGreater(total, 1000)

    def test_a_dropped_mention_is_dropped_and_the_others_keep_their_index(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        cut = copy(layer)
        both = lambda m: (m['assertion'], m['experiencer']) == ('present', 'patient')  # noqa: E731
        entry = next(e for e in cut['notes'] if len(e['annotations']) >= 2 and both(e['annotations'][0]) and both(e['annotations'][-1]))
        n = len(entry['annotations'])
        entry['annotations'].pop(0)
        cut['header']['mention_count'] -= 1
        out = ml.synthetic_ingest(cohort, D30, True, gc, layer=reseal(cut))
        ids = {e['event_id'] for p in out['patients'] for e in p['events'] if e['kind'] == 'mention'}
        whole = {e['event_id'] for p in sm.synthetic_ingest(cohort, D30, True, gc)['patients'] for e in p['events']}
        key = f"{entry['source']}/{entry['record_id']}"
        self.assertIn(f'{key}#m{n - 1}', whole)
        self.assertNotIn(f'{key}#m{n - 1}', ids)
        self.assertEqual(f'{key}#m0' in ids, entry['annotations'][0]['assertion'] == 'present' and entry['annotations'][0]['experiencer'] == 'patient')

    def test_the_output_is_the_same_without_the_cohorts_own_annotations_or_truth(self):
        for seed, cohort, layer in cohorts():
            stripped = copy(cohort)
            for p in stripped['patients']:
                p.pop('truth')
                p['quality'] = []
                for r in p['records']:
                    r.pop('truth_event_id', None)
                    r.pop('mentions', None)
            for timing in (D30, NORMALISED):
                self.assertEqual(canon(ml.synthetic_ingest(stripped, timing, True, gc, layer=layer)),
                                 canon(ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)), (seed, timing))

    def test_normalised_v1_recomputes_the_timing_from_the_text_and_span(self):
        """The layer's evaluation-only fields are not read: rewriting `time_expression` and flipping `historical` moves
        the layer's digest and nothing else."""
        for seed, cohort, layer in cohorts():
            changed = copy(layer)
            flipped = 0
            for e in changed['notes']:
                for m in e['annotations']:
                    if 'time_expression' in m:
                        m['time_expression'] = 'on 01-01-1990'
                    if 'historical' in m:
                        m['historical'] = not m['historical']
                        flipped += 1
            self.assertGreater(flipped, 0, seed)
            changed = reseal(changed)
            for timing in (D30, NORMALISED):
                a = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
                b = ml.synthetic_ingest(cohort, timing, True, gc, layer=changed)
                self.assertEqual(canon(a['patients']), canon(b['patients']), (seed, timing))
            self.assertNotEqual(layer['layer_sha256'], changed['layer_sha256'])

    def test_notes_are_matched_by_patient_not_by_source_and_record_id_alone(self):
        """Two patients' notes with the same (source, record_id) must not swap mentions."""
        cohort = copy(_STATE['cohort'][None])
        a = next(p for p in cohort['patients'] if any(r['kind'] == 'note' and r['mentions'] and r['source'] == 'letters' for r in p['records']))
        note_a = next(r for r in a['records'] if r['kind'] == 'note' and r['mentions'] and r['source'] == 'letters')
        for b in cohort['patients']:
            note_b = next((r for r in b['records'] if r['kind'] == 'note' and r['mentions'] and r['source'] == note_a['source']
                           and r['text'] != note_a['text']), None)
            if b is not a and note_b is not None:
                break
        note_b['record_id'] = note_a['record_id']
        self.assertEqual((note_a['source'], note_a['record_id']), (note_b['source'], note_b['record_id']))
        layer = gold.gold_layer(cohort)
        self.assertIsNone(refused(cohort, layer))
        for timing in (D30, NORMALISED):
            through = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
            self.assertEqual(canon(through['patients']), canon(sm.synthetic_ingest(cohort, timing, True, gc)['patients']))
        found = ml.layer_mentions(cohort, layer)
        self.assertNotEqual(found[(a['patient_id'], note_a['source'], note_a['record_id'])],
                            found[(b['patient_id'], note_b['source'], note_b['record_id'])])
        # A layer that gives patient B's note patient A's mentions is refused (span text), never silently swapped in.
        swapped = copy(layer)
        entries = {(e['patient_id'], e['source'], e['record_id']): e for e in swapped['notes']}
        entries[(b['patient_id'], note_b['source'], note_b['record_id'])]['annotations'] = copy(
            entries[(a['patient_id'], note_a['source'], note_a['record_id'])]['annotations'])
        swapped['header']['mention_count'] = sum(len(e['annotations']) for e in swapped['notes'])
        swapped['header']['duplicate_mentions'] = sum(ml.duplicates(e['annotations']) for e in swapped['notes'])
        self.assertEqual(refused(cohort, reseal(swapped)), 'MENTION_LAYER_SPAN_MISMATCH')

    def test_lower_bounds(self):
        """The identity is not vacuous: G has mention events, and the gold layer holds every mention the cohort does."""
        for seed, cohort, layer in cohorts():
            g = sm.synthetic_ingest(cohort, D30, True, gc)
            self.assertGreater(sum(1 for p in g['patients'] for e in p['events'] if e['kind'] == 'mention'), 1000, seed)
            self.assertEqual(layer['header']['mention_count'], gold.own_mention_count(cohort))
            self.assertEqual(layer['header']['duplicate_mentions'], 0)

    @unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
    def test_store_level_identity_on_the_pages_cohort(self):
        """Arm G and the gold layer built as stores: every table's content digest equal; the input digest and the
        snapshot id differ (the provenance names the layer)."""
        cohort, layer = _STATE['cohort'][None], _STATE['layer'][None]
        for timing in (D30, NORMALISED):
            plain = sm.synthetic_ingest(cohort, timing, True, gc)
            through = ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)
            with tempfile.TemporaryDirectory(prefix='e1a-store-') as tmp:
                got = gold.store_identity(plain, through, tmp)
            self.assertTrue(got['content_digests_equal'], timing)
            self.assertTrue(got['input_digest_differs'] and got['snapshot_id_differs'], timing)
            self.assertGreater(got['tables'], 3)

    @unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
    def test_a_ruled_measurement_of_one_cohort_meets_every_rule(self):
        entry = gold.measure(6402, 6401, store=True)
        self.assertEqual(entry['met'], {'rule1': True, 'rule2': True, 'rule3': True, 'rule4': True})
        self.assertEqual(entry['rule4']['refused_by'], {c: c for c in ml.CODES})
        self.assertEqual(entry['rule3']['rewritten_time_expression'] > 0 and entry['rule3']['flipped_historical'] > 0, True)

    def test_without_the_store_level_check_rule_2_is_not_met(self):
        """Skipping the store (development only) must never read as met."""
        entry = gold.measure(6402, 6401, store=False)
        self.assertEqual(entry['met'], {'rule1': True, 'rule2': False, 'rule3': True, 'rule4': True})
        self.assertEqual({gold.foreign_seed(6401), gold.foreign_seed(6402), gold.foreign_seed(None), gold.foreign_seed(6410)},
                         {6401, 6402})
        self.assertEqual(gold.foreign_seed(6401), 6402)

    def test_a_cohort_with_two_notes_under_one_key_is_refused(self):
        cohort = copy(_STATE['cohort'][None])
        a = next(p for p in cohort['patients'] if sum(r['kind'] == 'note' for r in p['records']) >= 2)
        notes = [r for r in a['records'] if r['kind'] == 'note']
        notes[1]['record_id'], notes[1]['source'] = notes[0]['record_id'], notes[0]['source']
        with self.assertRaises(ValueError) as ctx:
            ml.cohort_notes(cohort)
        self.assertTrue(str(ctx.exception).startswith('DUPLICATE_NOTE_KEY:'))
        with self.assertRaises(ValueError):
            ml.note_projection(cohort) and ml.cohort_notes_sha256(cohort)


class RefusalTests(unittest.TestCase):
    def test_each_planted_defect_is_refused_by_its_own_code_in_every_cohort(self):
        self.assertEqual(set(ml.CODES), {
            'MENTION_LAYER_TEXT_MISMATCH', 'MENTION_LAYER_INCOMPLETE', 'MENTION_LAYER_EXTRA_NOTE',
            'MENTION_LAYER_COHORT_MISMATCH', 'MENTION_LAYER_DIGEST', 'MENTION_LAYER_SPAN_MISMATCH',
            'MENTION_LAYER_UNKNOWN_CONCEPT', 'MENTION_LAYER_BAD_FIELD'})
        for i, (seed, cohort, layer) in enumerate(cohorts()):
            self.assertIsNone(refused(cohort, layer), seed)
            nxt = list(cohorts())[(i + 1) % len(SEEDS)]
            for code in ml.CODES:
                c, l = planted(cohort, layer, (nxt[1], nxt[2]), code)
                self.assertEqual(refused(c, l), code, (seed, code))

    def test_the_wrapper_refuses_before_converting(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        c, l = planted(cohort, layer, None, 'MENTION_LAYER_SPAN_MISMATCH')
        for call in (lambda: list(ml.iter_patients(c, layer=l)), lambda: ml.synthetic_ingest(c, layer=l),
                     lambda: ml.synthetic_provenance(c, {}, layer=l), lambda: ml.with_layer(c, l)):
            with self.assertRaises(ml.LayerRefused) as ctx:
                call()
            self.assertEqual(ctx.exception.code, 'MENTION_LAYER_SPAN_MISMATCH')
            self.assertTrue(str(ctx.exception).startswith('MENTION_LAYER_SPAN_MISMATCH:'))
        self.assertIsInstance(ctx.exception, ValueError)

    def test_each_shape_failure_names_bad_field_and_fails_the_json_schema(self):
        from jsonschema import Draft202012Validator
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        validator = Draft202012Validator(json.loads((ROOT / ml.SCHEMA_FILE).read_text(encoding='utf-8')))
        self.assertEqual(list(validator.iter_errors(layer)), [])
        entry = lambda l: first_note_with_mentions(l)  # noqa: E731
        edits = {
            'assertion outside the enum': lambda l: entry(l)['annotations'][0].update(assertion='maybe'),
            'experiencer outside the enum': lambda l: entry(l)['annotations'][0].update(experiencer='sibling'),
            'unknown mention field': lambda l: entry(l)['annotations'][0].update(extra=1),
            'missing mention field': lambda l: entry(l)['annotations'][0].pop('concept'),
            'span not a pair': lambda l: entry(l)['annotations'][0].update(span=[3]),
            'unknown note field': lambda l: entry(l).update(extra=1),
            'wrong schema id': lambda l: l.update(schema='mention-layer-2.0'),
            'unknown kind': lambda l: l['header'].update(kind='silver'),
            'gold with an extractor': lambda l: l['header'].update(extractor=EXTRACTOR),
            'extracted without one': lambda l: l['header'].update(kind='extracted'),
            'extractor code digest not hex': lambda l: l['header'].update(kind='extracted', extractor={**EXTRACTOR, 'code_sha256': 'c'}),
            'extractor lexicon digest too short': lambda l: l['header'].update(kind='extracted', extractor={**EXTRACTOR, 'lexicon_sha256': 'ab' * 16}),
            'duplicate_mentions not an integer': lambda l: l['header'].update(duplicate_mentions='0'),
            'text hash not hex': lambda l: entry(l).update(text_sha256='xyz'),
            'historical not a boolean': lambda l: entry(l)['annotations'][0].update(historical='yes'),
        }
        for name, edit in edits.items():
            bad = copy(layer)
            edit(bad)
            bad = reseal(bad)
            self.assertEqual(refused(cohort, bad), 'MENTION_LAYER_BAD_FIELD', name)
            self.assertTrue(list(validator.iter_errors(bad)), name)

    def test_module_only_shape_failures_pass_the_schema(self):
        """What only the module checks (the schema's description says so): span order, repeated notes, counts equal to
        the notes', integer-valued floats."""
        from jsonschema import Draft202012Validator
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        validator = Draft202012Validator(json.loads((ROOT / ml.SCHEMA_FILE).read_text(encoding='utf-8')))
        for name, edit in {
            'span reversed': lambda l: first_note_with_mentions(l)['annotations'][0].update(span=[9, 4]),
            'a repeated note': lambda l: l['notes'].append(copy(l['notes'][0])),
            'note_count not the notes': lambda l: l['header'].update(note_count=1),
            'mention_count not the notes': lambda l: l['header'].update(mention_count=l['header']['mention_count'] + 1),
            'duplicate_mentions not the notes': lambda l: l['header'].update(duplicate_mentions=3),
            'mention_count as a float': lambda l: l['header'].update(mention_count=float(l['header']['mention_count'])),
            'note_count as a float': lambda l: l['header'].update(note_count=float(l['header']['note_count'])),
        }.items():
            bad = copy(layer)
            edit(bad)
            self.assertEqual(refused(cohort, reseal(bad)), 'MENTION_LAYER_BAD_FIELD', name)
            self.assertEqual(list(validator.iter_errors(reseal(bad))), [], name)

    def test_further_shape_failures(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        bad = copy(layer)
        first_note_with_mentions(bad)['annotations'][0].update(span=[True, 4])
        self.assertEqual(refused(cohort, reseal(bad)), 'MENTION_LAYER_BAD_FIELD')

    def test_the_order_of_refusals_for_junk_layers(self):
        """Not an object, or a non-string layer_sha256: BAD_FIELD; a string that is not the body's digest: DIGEST, before
        any shape check (so a layer that is both is DIGEST); a sealed layer that is the wrong shape: BAD_FIELD."""
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        for junk in (None, [], 'layer', {}, {'layer_sha256': 3}, {'layer_sha256': None}, {'layer_sha256': ['a']}):
            self.assertEqual(refused(cohort, junk), 'MENTION_LAYER_BAD_FIELD', repr(junk))
        for junk in ({'layer_sha256': 'a' * 64}, {'layer_sha256': ''}, {**layer, 'extra': 1}, {**layer, 'notes': []},
                     {**layer, 'layer_sha256': 'A' * 64}):
            self.assertEqual(refused(cohort, junk), 'MENTION_LAYER_DIGEST', repr(junk)[:60])
        self.assertEqual(refused(cohort, reseal({'x': 1})), 'MENTION_LAYER_BAD_FIELD')
        nan = copy(layer)
        first_note_with_mentions(nan)['annotations'][0]['time_expression'] = float('nan')
        self.assertEqual(refused(cohort, {**nan, 'layer_sha256': 'a' * 64}), 'MENTION_LAYER_BAD_FIELD')

    def test_a_layer_file_with_nan_is_refused(self):
        with tempfile.TemporaryDirectory(prefix='e1a-nan-') as tmp:
            Path(f'{tmp}/l.json').write_text('{"layer_sha256": NaN}', encoding='utf-8')
            with self.assertRaises(ml.LayerRefused) as ctx:
                ml.load_layer(f'{tmp}/l.json')
            self.assertEqual(ctx.exception.code, 'MENTION_LAYER_BAD_FIELD')
        with self.assertRaises(ValueError):
            ml.canonical({'x': float('inf')})

    def test_duplicates_are_counted_in_the_header_not_refused(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        dup = copy(layer)
        entry = first_note_with_mentions(dup)
        entry['annotations'].append(copy(entry['annotations'][0]))
        dup['header']['mention_count'] += 1
        self.assertEqual(refused(cohort, reseal(dup)), 'MENTION_LAYER_BAD_FIELD')  # the count is wrong
        dup['header']['duplicate_mentions'] = 1
        dup = reseal(dup)
        self.assertIsNone(refused(cohort, dup))
        self.assertEqual(ml.duplicates(entry['annotations']), 1)
        # A mention differing in any converter field is not a duplicate.
        other = {**entry['annotations'][0], 'assertion': 'absent' if entry['annotations'][0]['assertion'] != 'absent' else 'present'}
        self.assertEqual(ml.duplicates([entry['annotations'][0], other]), 0)

    def test_more_than_one_differing_note_is_another_cohort(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        two = copy(layer)
        gone = two['notes'][:2]
        two['notes'] = two['notes'][2:]
        two['header']['note_count'] -= 2
        two['header']['mention_count'] -= sum(len(e['annotations']) for e in gone)
        self.assertEqual(refused(cohort, reseal(two)), 'MENTION_LAYER_COHORT_MISMATCH')

    def test_the_schema_file_agrees_with_the_module(self):
        schema = json.loads((ROOT / ml.SCHEMA_FILE).read_text(encoding='utf-8'))
        mention = schema['$defs']['mention']
        self.assertEqual(set(mention['required']), set(ml.CONVERTER_FIELDS))
        self.assertEqual(tuple(mention['properties']['assertion']['enum']), ml.ASSERTIONS)
        self.assertEqual(tuple(mention['properties']['experiencer']['enum']), ml.EXPERIENCERS)
        self.assertEqual(tuple(schema['properties']['header']['properties']['kind']['enum']), ml.KINDS)
        self.assertEqual(set(schema['required']), set(ml.TOP_FIELDS))
        self.assertEqual(set(schema['properties']['header']['required']), set(ml.HEADER_FIELDS))
        self.assertEqual(set(schema['properties']['notes']['items']['required']), set(ml.NOTE_FIELDS))
        self.assertEqual(set(schema['properties']['header']['properties']['extractor']['oneOf'][1]['required']),
                         set(ml.EXTRACTOR_FIELDS))
        self.assertEqual(schema['properties']['schema']['const'], ml.SCHEMA_ID)
        self.assertFalse(schema['additionalProperties'])
        self.assertTrue((ROOT / '.github/scripts/expected-wheel-files.json').read_text().find(
            'patterns/_contracts/' + ml.SCHEMA_FILE) > 0)

    def test_every_assertion_and_experiencer_the_generator_writes_is_in_the_enums(self):
        for _, cohort, _ in cohorts():
            seen = {(m['assertion'], m['experiencer']) for r in ml.cohort_notes(cohort).values() for m in r['mentions']}
            self.assertLessEqual({a for a, _ in seen}, set(ml.ASSERTIONS))
            self.assertLessEqual({e for _, e in seen}, set(ml.EXPERIENCERS))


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

    def test_the_wrapper_and_the_tool_name_no_truth_field(self):
        for rel in ('patterns/mention_layer.py', 'tools/e1_gold_layer.py'):
            _, names = self.names(ROOT / rel)
            for word in BANNED:
                self.assertNotIn(word, names, f'{rel} names {word}')

    def test_the_wrapper_never_reads_a_records_mentions(self):
        """`mentions` appears only as a key the wrapper writes (a dict literal's key), never read."""
        tree = ast.parse((ROOT / 'patterns/mention_layer.py').read_text(encoding='utf-8'))
        written = {id(k) for n in ast.walk(tree) if isinstance(n, ast.Dict) for k in n.keys if k is not None}
        found = [n for n in ast.walk(tree) if isinstance(n, ast.Constant) and n.value == 'mentions']
        self.assertTrue(found)
        for n in found:
            self.assertIn(id(n), written)
        loose = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        self.assertNotIn('mentions', loose)

    # The exact accesses (function, source text) where a key is a variable, or a dict is iterated, in the stage modules, and
    # why each is not a way round the names check above. Pinned per access, so a new one in an allow-listed function is
    # caught, and a stale entry fails too. A tripwire, not a proof: it catches the obvious routes (a computed key, a
    # dynamic lookup, an iteration, an alternative accessor). The guarantee is behavioural (rule 3(c), the projection and
    # the gold layer are unchanged when the truth is deleted).
    DYNAMIC_ALLOWED = {
        'patterns/mention_layer.py': {
            # Every entry is a lookup keyed by a note's (patient_id, source, record_id) or by a field name drawn from the
            # module's own constant tuples or the schema file, or an iteration over layer objects, a note dict (whose keys are
            # note ids) or a cohort's note index; none iterates a patient or a record's own fields. `pick` is the one place
            # named fields are copied out of a record or a mention (its keys come from constant tuples).
            ('_check_mention', '_JSON_TYPES[optional[key]]'),
            ('_check_mention', 'm[key]'),
            ('_check_mention', 'optional[key]'),
            ('_check_mention', 'pick(m, optional, strict=False).items()'),
            ('build_layer', 'annotations[key]'),
            ('build_layer', 'cohort_notes(cohort).items()'),
            ('check_layer', 'entries.items()'),
            ('check_layer', 'entries.keys()'),
            ('check_layer', 'entries[k]'),
            ('check_layer', 'entries[key]'),
            ('check_layer', 'notes.keys()'),
            ('check_layer', 'notes[k]'),
            ('check_layer', 'notes[key]'),
            ('check_structure', 'entry[k]'),
            ('check_structure', 'extractor[k]'),
            ('check_structure', 'header[name]'),
            ('check_structure', 'pick(extractor, EXTRACTOR_DIGESTS).items()'),
            ('cohort_notes', 'out[key]'),
            ('cohort_notes_sha256', 'cohort_notes(cohort).items()'),
            ('layer_digest', 'layer[k]'),
            ('optional_mention_fields', 'props.items()'),
            ('pick', 'obj[k]'),
            ('seal', 'layer.items()'),
            ('with_layer', "found[patient['patient_id'], r['source'], r['record_id']]"),
        },
        'tools/e1_gold_layer.py': {
            # Bookkeeping over the tool's own result dicts, layers, ingest documents and manifests (flag dicts, `rN` results,
            # `through`/`plain` ingests, the layer's mentions, the store manifests), and iteration over the cohort's note index
            # (`gold_layer`, `own_mention_count`). None iterates a patient or a record's fields.
            ('gold_layer', 'ml.cohort_notes(cohort).items()'),
            ('main', "r['default_equals_synthetic_mentions'].values()"),
            ('main', 'r[a]'),
            ('main', 'results.values()'),
            ('main', "results['page' if seed is None else seed]"),
            ('met', 'r2[a]'),
            ('own_mention_count', 'ml.cohort_notes(cohort).values()'),
            ('rule1', 'flags.values()'),
            ('rule1', "flags[f'convert_patient/{timing}']"),
            ('rule1', "flags[f'iter_patients/{timing}']"),
            ('rule1', "flags[f'synthetic_ingest/{base_name}/{timing}/series={series}']"),
            ('rule1', "flags[f'synthetic_provenance/{timing}']"),
            ('rule2', "by[p['patient_id']]"),
            ('rule2', 'out[name]'),
            ('rule2', 'plain.items()'),
            ('rule2', 'through.items()'),
            ('rule2', "through['provenance'].items()"),
            ('rule3', "ids[(ids.index(m['concept']) + 1) % len(ids)]"),
            ('rule3', 'm[key]'),
            ('rule3', 'optional.items()'),
            ('rule3', 'x.keys()'),
            ('rule3', 'x[k]'),
            ('rule3', 'y.keys()'),
            ('rule3', 'y[k]'),
            ('rule4', 'refused.items()'),
            ('ruled', "c['met'][name]"),
            ('ruled', 'cohorts.values()'),
            ('ruled', "cohorts['page' if seed is None else str(seed)]"),
            ('ruled', 'rules.values()'),
            ('store_identity', "a['tables'].items()"),
            ('store_identity', "b['tables'].items()"),
        },
    }
    PICK = ('patterns/mention_layer.py', 'pick')  # the one place named fields are copied out of a record or a mention

    def test_no_dynamic_access_in_the_stage_modules(self):
        for rel, allowed in self.DYNAMIC_ALLOWED.items():
            sites = dynamic_sites((ROOT / rel).read_text(encoding='utf-8'))
            self.assertEqual(sites, allowed, rel)

    def test_the_check_catches_a_computed_key_and_the_other_routes(self):
        source = (ROOT / 'tools/e1_gold_layer.py').read_text(encoding='utf-8')
        known = dynamic_sites(source)
        for line in ("    p = cohort['patients'][0]['tru' + 'th']", "    p = cohort['patients'][0].get('tru' + 'th')",
                     "    p = cohort['patients'][0].pop('tru' + 'th')", "    p = cohort['patients'][0].setdefault(key, 1)",
                     "    p = list(cohort['patients'][0].items())", "    p = list(cohort['patients'][0].keys())",
                     "    p = list(cohort['patients'][0].values())"):
            planted_source = source.replace("def rule3(cohort, layer):\n", "def rule3(cohort, layer):\n" + line + "\n", 1)
            new = dynamic_sites(planted_source) - known
            self.assertTrue(new and {f for f, _ in new} == {'rule3'}, line)
        for line in ('    getattr(cohort, "x")', '    eval("1")', '    __import__("os")', '    import importlib',
                     '    from importlib import import_module', '    from operator import itemgetter', '    import operator',
                     '    attrgetter("x")', '    vars(cohort)'):
            planted_source = source.replace("def rule3(cohort, layer):\n", "def rule3(cohort, layer):\n" + line + "\n", 1)
            self.assertTrue(dynamic_sites(planted_source) - known, line)

    def test_the_stripping_module_is_used_only_by_the_gold_tool_in_rule3(self):
        layer_tree = ast.parse((ROOT / 'patterns/mention_layer.py').read_text(encoding='utf-8'))
        self.assertFalse([n for n in ast.walk(layer_tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                          and 'e1_truth_strip' in ast.unparse(n)])
        tree = ast.parse((ROOT / 'tools/e1_gold_layer.py').read_text(encoding='utf-8'))
        imports = [n for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) and 'e1_truth_strip' in ast.unparse(n)]
        self.assertEqual([ast.unparse(n) for n in imports], ['from e1_truth_strip import strip'])
        callers = set()
        for fn in [n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)]:
            for n in ast.walk(fn):
                if isinstance(n, ast.Name) and n.id == 'strip':
                    callers.add(fn.name)
        self.assertEqual(callers, {'rule3'})

    def test_the_stripping_helper_only_deletes(self):
        tree = ast.parse((ROOT / 'tools/e1_truth_strip.py').read_text(encoding='utf-8'))
        calls = [n.func.attr for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
        self.assertNotIn('get', calls)
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, ast.Subscript) and isinstance(n.ctx, ast.Load)
                          and not isinstance(n.slice, ast.Constant)])

    def test_the_projection_is_exactly_what_an_extractor_may_see(self):
        for seed, cohort, _ in cohorts():
            projection = ml.note_projection(cohort)
            self.assertEqual(set(projection), {'notes_sha256', 'patients'})
            count = 0
            for patient in projection['patients']:
                self.assertEqual(set(patient), {'patient_id', 'birth_date', 'notes'})
                for note in patient['notes']:
                    count += 1
                    self.assertEqual(set(note), set(ml.PROJECTED_NOTE_FIELDS), seed)
            self.assertEqual(count, len(ml.cohort_notes(cohort)))
            stripped = strip.strip(cohort)
            for p in stripped['patients']:
                for r in p['records']:
                    r.pop('label_as_recorded', None)
                    r.pop('available_at', None)
            self.assertEqual(canon(ml.note_projection(stripped)), canon(projection))

    def test_the_layer_is_the_same_with_the_truth_removed(self):
        cohort = copy(_STATE['cohort'][6401])
        for p in cohort['patients']:
            p.pop('truth')
            p['quality'] = []
            for r in p['records']:
                r.pop('truth_event_id', None)
        self.assertEqual(canon(gold.gold_layer(cohort)), canon(_STATE['layer'][6401]))

    def test_the_output_is_the_same_without_the_cohorts_own_annotations_or_truth_by_the_tool(self):
        cohort, layer = _STATE['cohort'][6402], _STATE['layer'][6402]
        for timing in (D30, NORMALISED):
            self.assertEqual(canon(ml.synthetic_ingest(strip.strip(cohort), timing, True, gc, layer=layer)),
                             canon(ml.synthetic_ingest(cohort, timing, True, gc, layer=layer)))


class ProvenanceTests(unittest.TestCase):
    def one_more_mention_layer(self, cohort, layer):
        other = copy(layer)
        entry = next(e for e in other['notes'] if e['annotations'])
        ids = sorted(cohort['concepts'])
        first = entry['annotations'][0]
        entry['annotations'].append({**first, 'concept': ids[(ids.index(first['concept']) + 1) % len(ids)]})
        other['header']['mention_count'] += 1
        return reseal(other)

    def test_two_builds_from_the_same_layer_are_identical(self):
        for seed, cohort, layer in cohorts():
            again = json.loads(json.dumps(layer, ensure_ascii=False))
            a = ml.synthetic_ingest(cohort, NORMALISED, True, gc, layer=layer)
            b = ml.synthetic_ingest(cohort, NORMALISED, True, gc, layer=again)
            self.assertEqual(canon(a), canon(b), seed)
            reordered = {k: layer[k] for k in sorted(layer, reverse=True)}
            self.assertEqual(ml.layer_digest(reordered), layer['layer_sha256'])

    def test_mention_source_records_the_layer_and_the_module(self):
        for _, cohort, layer in cohorts():
            source = ml.synthetic_ingest(cohort, layer=layer)['provenance']['mention_source']
            self.assertEqual(source, {'kind': 'gold', 'layer_sha256': layer['layer_sha256'],
                                      'notes_sha256': layer['header']['notes_sha256'], 'extractor': None,
                                      'module': {'patterns/mention_layer.py': ml.module_sha256()}})
        extracted = copy(_STATE['layer'][6401])
        extracted['header'].update(kind='extracted', extractor=EXTRACTOR)
        source = ml.synthetic_ingest(_STATE['cohort'][6401], layer=reseal(extracted))['provenance']['mention_source']
        self.assertEqual(source['extractor'], extracted['header']['extractor'])
        self.assertEqual(source['kind'], 'extracted')

    def test_the_input_digest_moves_if_and_only_if_the_layer_digest_moves(self):
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        digests = {}
        variants = {'same': layer, 'one more mention': self.one_more_mention_layer(cohort, layer)}
        wording = copy(layer)
        first_note_with_mentions(wording)['annotations'][0]['time_expression'] = 'changed wording'
        variants['evaluation-only field changed'] = reseal(wording)
        for name, variant in variants.items():
            digests[name] = (variant['layer_sha256'], sha(ml.synthetic_ingest(cohort, D30, True, gc, layer=variant)))
        self.assertEqual(digests['same'][0], layer['layer_sha256'])
        self.assertEqual(len({v[0] for v in digests.values()}), 3)
        self.assertEqual(len({v[1] for v in digests.values()}), 3)
        # The evaluation-only change leaves every event as it was: only the provenance moved.
        a = ml.synthetic_ingest(cohort, D30, True, gc, layer=layer)
        b = ml.synthetic_ingest(cohort, D30, True, gc, layer=variants['evaluation-only field changed'])
        self.assertEqual(canon(a['patients']), canon(b['patients']))

    @unittest.skipUnless(duckdb, 'needs DuckDB (patterns/requirements-store.lock.txt)')
    def test_the_snapshot_identity_moves_if_and_only_if_the_layer_does(self):
        from . import execution_store as es
        cohort, layer = _STATE['cohort'][6401], _STATE['layer'][6401]
        wording = copy(layer)
        first_note_with_mentions(wording)['annotations'][0]['time_expression'] = 'changed wording'
        wording = reseal(wording)
        names = []
        with tempfile.TemporaryDirectory(prefix='e1a-store-') as tmp:
            for i, variant in enumerate((layer, copy(layer), wording)):
                doc = ml.synthetic_ingest(cohort, D30, True, gc, layer=variant)
                names.append(Path(es.build(doc, Path(tmp) / str(i))).name)
            plain = Path(es.build(sm.synthetic_ingest(cohort, D30, True, gc), Path(tmp) / 'plain')).name
        self.assertEqual(names[0], names[1])
        self.assertNotEqual(names[0], names[2])
        self.assertNotEqual(names[0], plain)


BANNED_NAMES = {'getattr', 'setattr', 'eval', 'exec', '__import__', 'importlib', 'globals', 'locals', 'vars', 'compile',
                'operator', 'itemgetter', 'attrgetter', 'import_module'}


def dynamic_sites(source):
    """{(function, source text)} of every access in `source` that a name check cannot see: a name from BANNED_NAMES (these
    are returned as ('<banned>', name)), a subscript, `.get`, `.pop` or `.setdefault` with a non-constant key, and every
    `.items()`, `.keys()` and `.values()` call."""
    tree = ast.parse(source)
    out = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name) and node.id in BANNED_NAMES:
            out.add(('<banned>', node.id))
        elif isinstance(node, ast.Attribute) and node.attr in BANNED_NAMES:
            out.add(('<banned>', node.attr))
        elif isinstance(node, ast.ImportFrom) and (node.module or '').split('.')[0] in BANNED_NAMES:
            out.add(('<banned>', node.module))
        if isinstance(node, (ast.Import, ast.ImportFrom)):
            for a in node.names:
                if a.name.split('.')[0] in BANNED_NAMES:
                    out.add(('<banned>', a.name))

    def constant(node):
        return isinstance(node, ast.Constant) or (isinstance(node, ast.UnaryOp) and isinstance(node.operand, ast.Constant))

    def visit(node, fn):
        for child in ast.iter_child_nodes(node):
            f = child.name if isinstance(child, ast.FunctionDef) else fn
            if isinstance(child, ast.Subscript) and not (constant(child.slice) or isinstance(child.slice, ast.Slice)):
                out.add((f, ast.unparse(child)))
            if isinstance(child, ast.Call) and isinstance(child.func, ast.Attribute):
                name = child.func.attr
                if name in ('get', 'pop', 'setdefault') and child.args and not constant(child.args[0]):
                    out.add((f, ast.unparse(child)))
                if name in ('items', 'keys', 'values'):
                    out.add((f, ast.unparse(child)))
            visit(child, f)
    visit(tree, '<module>')
    return out


def sha(document):
    return ml.sha256(canon(document))


def setUpModule():
    _STATE['cohort'], _STATE['layer'] = {}, {}
    for seed in SEEDS:
        with tempfile.TemporaryDirectory(prefix='e1a-cohort-') as tmp:
            args = [sys.executable, str(ROOT / 'demos/mockups/synthetic/generate.py'), '--output', f'{tmp}/cohort.json']
            subprocess.run(args + ([] if seed is None else ['--seed', str(seed)]), check=True, capture_output=True, cwd=ROOT)
            _STATE['cohort'][seed] = json.loads(Path(f'{tmp}/cohort.json').read_text(encoding='utf-8'))
        _STATE['layer'][seed] = gold.gold_layer(_STATE['cohort'][seed])


if __name__ == '__main__':
    unittest.main()
