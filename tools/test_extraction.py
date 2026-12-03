"""E1b tests: the rule engine, the lexicon builder and its pins, the extractor's truth-free and leakage checks, the layer
rerun, and the negative controls of rules 3 to 5. The evaluator's own tests are in `tools/test_e1_evaluate.py`."""
import ast
import copy
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
for _p in (str(ROOT), str(ROOT / 'tools'), str(ROOT / 'demos/mockups'), str(ROOT / 'demos/mockups/synthetic')):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import build_lexicon as bl  # noqa: E402
import e0_measure as e0  # noqa: E402
import e1_evaluate as ev  # noqa: E402
import extract_mentions as xm  # noqa: E402
from e1_truth_strip import strip  # noqa: E402
from extraction import context as cx  # noqa: E402
from extraction import engine  # noqa: E402
from extraction.lexicon import Matcher  # noqa: E402
from extraction.textproc import edit_distance_le1, sentence_ids, term_key, tokens  # noqa: E402
from patterns import mention_layer as ml  # noqa: E402

PACKAGE = sorted((ROOT / 'tools/extraction').glob('*.py'))
STAGE_FILES = PACKAGE + [ROOT / 'tools/extract_mentions.py']
BANNED_FIELDS = ('truth', 'truth_event_id', 'quality', 'time_expression', 'mentions', 'label_as_recorded', 'available_at')
BANNED_NAMES = {'getattr', 'setattr', 'eval', 'exec', '__import__', 'importlib', 'globals', 'locals', 'vars', 'compile',
                'operator', 'itemgetter', 'attrgetter', 'import_module'}
ALLOWED_LICENCES = ('https://creativecommons.org/publicdomain/zero/1.0/', 'https://creativecommons.org/licenses/by/4.0/',
                    'https://opensource.org/license/mit')
_STATE = {}


def setUpModule():
    tmp = tempfile.mkdtemp(prefix='e1b-test-')
    _STATE['tmp'] = tmp
    _STATE['page'] = e0.generate(e0.COMMITTED, Path(tmp) / 'page.json')
    _STATE['page_path'] = Path(tmp) / 'page.json'
    _STATE['6401'] = e0.generate(6401, Path(tmp) / '6401.json')
    _STATE['extractor'] = engine.Extractor()


def extractor():
    return _STATE['extractor']


def note(text, lang='en'):
    return extractor().extract_note({'text': text, 'language': lang})


def one(text, lang='en'):
    found = note(text, lang)
    assert len(found) == 1, found
    return found[0]


class TokeniserTests(unittest.TestCase):
    def test_offsets_are_code_points_and_apostrophes_split(self):
        text = "pas d'épilepsie à 6 mois."
        toks = tokens(text)
        self.assertEqual([text[a:b] for a, b, _ in toks], [t[2] for t in toks])
        self.assertIn('épilepsie', [t[2] for t in toks])

    def test_sentences_end_at_period_semicolon_and_break_not_colon(self):
        text = 'Family history: mother had X. EEG: normal; no Y.\nZ'
        toks = tokens(text)
        sids = sentence_ids(text, toks)
        by = {t[2]: s for t, s in zip(toks, sids)}
        self.assertEqual(by['Family'], by['mother'])
        self.assertNotEqual(by['mother'], by['EEG'])
        self.assertNotEqual(by['normal'], by['no'])
        self.assertNotEqual(by['Y'], by['Z'])

    def test_edit_distance_one(self):
        self.assertTrue(edit_distance_le1('stirapentol', 'stiripentol'))
        self.assertTrue(edit_distance_le1('clobazm', 'clobazam'))
        self.assertTrue(edit_distance_le1('clobzaam', 'clobazam'))   # a transposition
        self.assertFalse(edit_distance_le1('clobazam', 'clobazam'))
        self.assertFalse(edit_distance_le1('clobxzxm', 'clobazam'))

    def test_a_plural_and_an_accent_meet_their_term(self):
        self.assertEqual(term_key('Valproïnezuur'), term_key('valproinezuur'))
        self.assertEqual(term_key('febrile seizure'), term_key('Febrile seizures'))


class MatcherTests(unittest.TestCase):
    TERMS = [{'surface': 'stiripentol', 'concept': 'stiripentol'}, {'surface': 'SCN1A', 'concept': 'gene:SCN1A',
                                                                    'case_sensitive': True},
             {'surface': 'seizure', 'concept': 'seizure', 'role': 'label'},
             {'surface': 'febrile seizure', 'concept': 'febrile_seizure', 'role': 'label'},
             {'surface': 'febrile seizures', 'concept': 'simple', 'role': 'display'},
             {'surface': 'tone', 'concept': 'a'}, {'surface': 'tone', 'concept': 'b'}]

    def match(self, text):
        return [(text[tokens(text)[a][0]:tokens(text)[b - 1][1]], c, how) for a, b, c, how in
                Matcher(self.TERMS).match(tokens(text))]

    def test_the_longest_match_and_the_label_rule(self):
        self.assertEqual(self.match('a febrile seizure'), [('febrile seizure', 'febrile_seizure', 'exact')])

    def test_fuzzy_reads_one_misspelling_of_a_long_word(self):
        self.assertEqual(self.match('Stirapentol was started'), [('Stirapentol', 'stiripentol', 'fuzzy')])

    def test_fuzzy_never_applies_to_a_case_sensitive_term_or_a_short_word(self):
        self.assertEqual(self.match('SCN1B'), [])
        self.assertEqual(self.match('scn1a'), [])
        self.assertEqual(self.match('seizu'), [])   # five letters: below the fuzzy minimum

    def test_a_key_two_concepts_share_without_a_label_is_not_matched(self):
        self.assertEqual(self.match('low tone'), [])
        self.assertIn('tone', Matcher(self.TERMS).ambiguous)

    def test_adjacent_matches_of_one_concept_are_one_mention(self):
        m = Matcher([{'surface': 'hand wringing', 'concept': 'x'}, {'surface': 'stereotypies', 'concept': 'x'}])
        found = m.match(tokens('hand-wringing stereotypies'))
        self.assertEqual(len(found), 1)


class ContextTests(unittest.TestCase):
    def test_negation_scope_ends_at_the_sentence_and_at_a_terminator(self):
        self.assertEqual(one('No hypomelanotic macules.')['assertion'], 'absent')
        found = note('No clobazam but valproic acid was started. Levetiracetam was started.')
        self.assertEqual({m['concept']: m['assertion'] for m in found},
                         {'clobazam': 'absent', 'valproate': 'present', 'levetiracetam': 'present'})

    def test_hypothetical_possible_and_family(self):
        self.assertEqual(note('Plan: if seizures continue, consider clobazam.')[0]['assertion'], 'hypothetical')
        self.assertEqual(one('Possible Dravet syndrome.')['assertion'], 'possible')
        f = one('Family history: maternal cousin had febrile seizures.')
        self.assertEqual((f['assertion'], f['experiencer']), ('present', 'family'))

    def test_historical_flag_does_not_change_the_assertion(self):
        m = one('Past medical history: febrile seizures.')
        self.assertEqual((m['assertion'], m['historical']), ('present', True))

    def test_dutch_and_french(self):
        self.assertEqual(one('Geen syndroom van Dravet bekend.', 'nl')['assertion'], 'absent')
        self.assertEqual(one('Pas de syndrome de Dravet connu.', 'fr')['assertion'], 'absent')
        text = 'Diagnostic retenu : syndrome de Dravet (diagnostic clinique, analyse SCN1A négative).'
        self.assertEqual({x['concept']: x['assertion'] for x in note(text, 'fr')},
                         {'dravet': 'present', 'gene:SCN1A': 'present'})   # the French negative forms are informed only
        self.assertEqual({x['concept']: x['assertion'] for x in
                          engine.Extractor(informed=True).extract_note({'text': text, 'language': 'fr'})},
                         {'dravet': 'present', 'gene:SCN1A': 'absent'})
        self.assertEqual(one('Syndroom van Dravet.', 'nl')['concept'], 'dravet')

    def test_pseudo_triggers_cancel_a_trigger(self):
        rules = [cx.compile_rule({'literal': 'no', 'category': 'NEGATED_EXISTENCE', 'direction': 'FORWARD'}, 'en', 't'),
                 cx.compile_rule({'literal': 'no increase', 'category': 'NEGATED_EXISTENCE', 'direction': 'PSEUDO'}, 'en', 't')]
        text = 'no increase in seizures'
        toks = tokens(text)
        found = cx.find_triggers(rules, [t[2] for t in toks], sentence_ids(text, toks))
        self.assertEqual(found, [])

    def test_unsupported_spacy_features_are_named_not_guessed(self):
        with self.assertRaises(cx.UnsupportedPattern):
            cx.compile_rule({'literal': 'x', 'category': 'FAMILY', 'direction': 'FORWARD',
                             'pattern': [{'LOWER': {'REGEX': 'a+'}}]}, 'en', 't')
        self.assertTrue(extractor().skipped_rules)   # the Dutch date rules, by name

    def test_mentions_carry_exactly_the_layer_fields_and_valid_enums(self):
        for m in note('Valproic acid was started. No clobazam.'):
            self.assertEqual(set(m), set(engine.MENTION_FIELDS))
            self.assertIn(m['assertion'], ml.ASSERTIONS)
            self.assertIn(m['experiencer'], ml.EXPERIENCERS)


class LayerTests(unittest.TestCase):
    def test_the_extracted_layer_is_accepted_and_names_the_extractor(self):
        for key in ('page', '6401'):
            cohort = _STATE[key]
            layer = xm.extract_layer(cohort)
            self.assertEqual(layer['header']['kind'], 'extracted')
            self.assertEqual(layer['header']['extractor'], engine.header())
            ml.check_layer(cohort, layer)
            self.assertGreater(layer['header']['mention_count'], 1000)

    def test_a_rerun_is_byte_identical(self):
        """Study rule 7: the rule-based stage rerun gives a byte-identical layer, also from a fresh extractor."""
        a = ml.canonical(xm.extract_layer(_STATE['page']))
        b = ml.canonical(xm.extract_layer(_STATE['page'], engine.Extractor()))
        self.assertEqual(a, b)
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / 'layer.json'
            xm.write_layer(xm.extract_layer(_STATE['page']), out)
            self.assertEqual(out.read_bytes(), a + b'\n')

    def test_the_wrapper_converts_an_extracted_layer_and_names_the_extractor(self):
        from patterns import store_conditions_gene as gc
        cohort = _STATE['page']
        layer = xm.extract_layer(cohort, extractor())
        a = ml.synthetic_ingest(cohort, 'normalised_v1', True, gc, layer)
        b = ml.synthetic_ingest(cohort, 'normalised_v1', True, gc, xm.extract_layer(cohort, engine.Extractor()))
        self.assertEqual(ml.canonical(a), ml.canonical(b))
        source = a['provenance']['mention_source']
        self.assertEqual((source['kind'], source['layer_sha256']), ('extracted', layer['layer_sha256']))
        self.assertEqual(source['extractor'], engine.header())
        events = [e for p in a['patients'] for e in p['events'] if e['kind'] == 'mention']
        self.assertGreater(len(events), 1000)

    def test_the_header_digests_move_with_the_data(self):
        before = engine.lexicon_sha256()
        self.assertRegex(before, '^[0-9a-f]{64}$')
        self.assertRegex(engine.code_sha256(), '^[0-9a-f]{64}$')
        self.assertNotEqual(engine.lexicon_sha256(True), before)   # the informed file is not in the ruled digest
        self.assertNotEqual(engine.header(True)['name'], engine.header()['name'])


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

    def test_the_stage_names_no_truth_or_annotation_field(self):
        """An AST tripwire, not a proof (the guarantee is the deletion test below)."""
        for path in STAGE_FILES:
            _, names = self.names(path)
            for word in BANNED_FIELDS:
                self.assertNotIn(word, names, f'{path.name} names {word}')

    def test_no_dynamic_access_in_the_stage(self):
        for path in STAGE_FILES:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            found = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)} | \
                    {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)} | \
                    {a.name.split('.')[0] for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))
                     for a in n.names} | {(n.module or '').split('.')[0] for n in ast.walk(tree)
                                          if isinstance(n, ast.ImportFrom)}
            self.assertFalse(found & BANNED_NAMES, f'{path.name}: {found & BANNED_NAMES}')

    def test_the_tripwire_catches_a_planted_field_name(self):
        for planted in ("x['truth']", 'x.truth_event_id', "x.get('quality')", 'y = x.mentions'):
            with tempfile.TemporaryDirectory() as tmp:
                path = Path(tmp) / 'planted.py'
                path.write_text(planted + '\n', encoding='utf-8')
                _, names = self.names(path)
                self.assertTrue(names & set(BANNED_FIELDS), planted)

    def test_the_extractor_takes_the_note_projection_only(self):
        projection = ml.note_projection(_STATE['page'])
        keys = {k for p in projection['patients'] for n in p['notes'] for k in n}
        self.assertEqual(keys, set(ml.PROJECTED_NOTE_FIELDS))
        direct = engine.extract_projection(projection, extractor())
        layer = xm.extract_layer(_STATE['page'], extractor())
        self.assertEqual({(n['patient_id'], n['source'], n['record_id']): n['annotations'] for n in layer['notes']}, direct)

    def test_the_layer_is_unchanged_when_the_truth_and_the_annotations_are_deleted(self):
        """The behavioural guarantee: the cohort's truth, quality cases, truth links and own mentions removed."""
        for key in ('page', '6401'):
            plain = ml.canonical(xm.extract_layer(_STATE[key], extractor()))
            stripped = ml.canonical(xm.extract_layer(strip(_STATE[key]), extractor()))
            self.assertEqual(plain, stripped)

    def test_the_extraction_does_not_depend_on_unprojected_fields(self):
        cohort = copy.deepcopy(_STATE['page'])
        for p in cohort['patients']:
            for r in p['records']:
                if r['kind'] == 'note':
                    r['label_as_recorded'] = 'x'
                    r['available_at'] = '2099-01-01T00:00'
        self.assertEqual(ml.canonical(xm.extract_layer(cohort, extractor())),
                         ml.canonical(xm.extract_layer(_STATE['page'], extractor())))


class LeakageTests(unittest.TestCase):
    def test_no_operational_literal_or_pattern_occurs_in_the_generators_text(self):
        """A test may read the generator; the stage may not. An earlier gold-form check could not see leakage from the
        generator's templates (an audit found nine entries in them). Whole-word, case-insensitive; a constant that is
        exactly the phrase is a bare code label (an assertion value), not template text, and is not counted."""
        operational = engine._load('data/operational_additions.json')
        found = ev.generator_overlap(operational['triggers'] + operational['sections'])
        self.assertEqual(found, [])
        moved = {e['literal'] for e in engine._load(engine.INFORMED_FILE)['triggers']}
        for literal in ('wonder whether', 'relative had', 'seizure-free for', 'négatif', 'négative', 'négatifs',
                        'négatives', '('):
            self.assertIn(literal, moved)
        self.assertIn('Background:', {e['literal'] for e in engine._load(engine.INFORMED_FILE)['sections']})

    def test_the_blind_list_is_frozen_exempt_from_the_generator_test_and_its_overlap_is_reported(self):
        blind = engine._load(engine.BLIND_FILE)
        prov = blind['provenance']
        for key in ('author', 'date', 'method', 'source_file_sha256', 'removed_before_any_measurement', 'frozen'):
            self.assertTrue(prov[key], key)
        self.assertEqual({(x['language'], x['literal']) for x in prov['removed_before_any_measurement']},
                         {('en', 'awaiting'), ('en', 'to investigate'), ('en', 'is pending'), ('nl', 'in onderzoek'),
                          ('nl', 'wordt verricht'), ('nl', 'controle op'), ('fr', 'en cours'), ('fr', 'bilan de')})
        have = {(t['language'], t['literal']) for t in blind['triggers']}
        self.assertFalse(have & {(x['language'], x['literal']) for x in prov['removed_before_any_measurement']})
        self.assertIn(('en', 'awaiting results of'), have)   # only the bare `awaiting` was removed
        self.assertTrue(all(t['category'] == 'HYPOTHETICAL' for t in blind['triggers']))
        overlap = ev.blind_in_generator()
        self.assertIsInstance(overlap, list)
        everything = {f"{t['language']}: {t['literal']}" for t in blind['triggers'] + blind['terminators']}
        self.assertTrue(set(overlap) <= everything)

    BLIND_SHA256 = '42fa21b896b47192c96d7f300c766040830397f710b9581fa9374d5bb88449ab'

    def test_the_blind_list_is_pinned_by_digest_so_any_edit_fails(self):
        """The list is frozen (log, E1b rule 2): editing it, even by one character, changes this digest. A deliberate
        change needs a logged amendment and a new constant here."""
        self.assertEqual(bl.sha256_file(engine.HERE / engine.BLIND_FILE), self.BLIND_SHA256)
        prov = engine._load(engine.BLIND_FILE)['provenance']
        self.assertRegex(prov['source_file_sha256'], '^814d682b')
        self.assertRegex(prov['brief_sha256'], '^7e68b5f1')
        self.assertIn('blind-delivered.json', prov['source_file'])

    def test_the_ruled_extractor_reads_the_blind_list_and_its_digest_is_in_the_header(self):
        self.assertTrue(engine.Extractor().blind)
        self.assertFalse(engine.Extractor(blind=False).blind)
        self.assertIn('data/blind_additions.json', engine.DATA_FILES)
        self.assertNotEqual(engine.lexicon_sha256(), engine.header()['code_sha256'])
        sources = {r['source'] for rules in engine.Extractor().rules.values() for r in rules}
        self.assertIn('blind_additions', sources)
        self.assertNotIn('blind_additions', {r['source'] for rules in engine.Extractor(blind=False).rules.values()
                                             for r in rules})

    @unittest.skipUnless((Path.home() / 'ptm-local/lexicons/hgnc').exists(), 'needs the pinned releases outside the repository')
    def test_the_committed_lexicon_is_the_byte_identical_rebuild_from_the_pinned_releases(self):
        self.assertTrue(ev.lexicon_rebuild(_STATE['page'], str(Path.home() / 'ptm-local/lexicons')))

    def test_the_rebuild_check_is_false_without_the_releases(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertFalse(ev.lexicon_rebuild(_STATE['page'], tmp))

    def test_nothing_opens_or_imports_the_generator(self):
        for path in [ROOT / 'tools/build_lexicon.py'] + STAGE_FILES:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            docstrings = {id(n.body[0].value) for n in ast.walk(tree)
                          if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                          and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
            for n in ast.walk(tree):
                if isinstance(n, (ast.Import, ast.ImportFrom)):
                    text = ast.unparse(n)
                    self.assertNotIn('generate', text, f'{path.name}: {text}')
                    self.assertNotIn('synthetic', text, f'{path.name}: {text}')
                if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings:
                    for word in ('generate', 'PHRASES', 'synthetic/'):
                        self.assertNotIn(word, n.value, f'{path.name}: {n.value[:60]!r}')

    def test_the_package_imports_nothing_of_the_repository(self):
        for path in PACKAGE:
            tree = ast.parse(path.read_text(encoding='utf-8'))
            for n in ast.walk(tree):
                if isinstance(n, ast.ImportFrom):
                    self.assertTrue((n.level == 1) or (n.module or '').split('.')[0] in
                                    ('__future__', 'hashlib', 'json', 'pathlib', 're', 'unicodedata'), ast.unparse(n))

    def test_no_repository_module_but_the_tools_and_their_tests_imports_the_extractor(self):
        allowed = {'tools/extract_mentions.py', 'tools/e1_evaluate.py', 'tools/test_extraction.py',
                   'tools/test_e1_evaluate.py', 'tools/build_lexicon.py', 'tools/extract_mentions2.py',
                   'tools/e1b2_evaluate.py', 'tools/test_e1b2.py', 'tools/e1d_evaluate.py', 'tools/test_e1d_evaluate.py'}
        seen = 0
        for path in sorted(ROOT.rglob('*.py')):
            rel = path.relative_to(ROOT)
            if any(part.startswith('.') or part in ('node_modules', 'build', 'dist') for part in rel.parts):
                continue
            seen += 1
            tree = ast.parse(path.read_text(encoding='utf-8'))
            names = {a.name for n in ast.walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom)) for a in n.names}
            names |= {n.module or '' for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
            hit = {x for x in names if x.split('.')[0] in ('extraction', 'extract_mentions', 'e1_evaluate', 'build_lexicon')}
            if (rel.as_posix() not in allowed and not rel.as_posix().startswith('tools/extraction/')
                    and not rel.as_posix().startswith('tools/extraction2/')):
                self.assertFalse(hit, rel.as_posix())
        self.assertGreater(seen, 100)

    def test_the_committed_lexicon_lists_only_pinned_sources_and_the_catalogue(self):
        self.assertEqual(bl.verify(bl.LEXICON, _STATE['page_path']), [])
        lexicon = json.loads(bl.LEXICON.read_text(encoding='utf-8'))
        self.assertEqual({s['id'] for s in lexicon['sources']}, set(bl.SOURCES) | {'catalogue'})
        self.assertEqual({t['source'] for t in lexicon['terms']} - {'catalogue'} - set(bl.SOURCES), set())
        self.assertNotIn('hpo', json.dumps(lexicon['sources']).lower().replace('hpo excluded', ''))

    def test_verify_names_an_unpinned_source_a_changed_catalogue_and_an_unknown_concept(self):
        lexicon = json.loads(bl.LEXICON.read_text(encoding='utf-8'))
        with tempfile.TemporaryDirectory() as tmp:
            bad = copy.deepcopy(lexicon)
            bad['sources'].append({'id': 'hpo', 'term_count': 1})
            bad['terms'].append({'surface': 'seizure', 'lang': 'en', 'concept': 'nope', 'source': 'generator'})
            path = Path(tmp) / 'lexicon.json'
            path.write_text(json.dumps(bad), encoding='utf-8')
            problems = bl.verify(path, _STATE['page_path'])
            self.assertIn('UNPINNED_SOURCE:hpo', problems)
            self.assertIn('TERM_SOURCE:generator', problems)
            self.assertIn('UNKNOWN_CONCEPT:nope', problems)
            cohort = json.loads(_STATE['page_path'].read_text(encoding='utf-8'))
            cohort['concepts']['seizure']['label'] = 'Fit'
            changed = Path(tmp) / 'cohort.json'
            changed.write_text(json.dumps(cohort), encoding='utf-8')
            self.assertIn('CATALOGUE_CHANGED', bl.verify(bl.LEXICON, changed))

    def test_every_pin_is_complete_and_its_licence_is_cc0_cc_by_or_mit(self):
        for source in list(bl.SOURCES) + list(bl.ATTRIBUTION_ONLY):
            pin = json.loads(bl.pin_path(source).read_text(encoding='utf-8'))
            for field in ('version', 'retrieved_from', 'retrieved_date', 'license', 'attribution', 'files'):
                self.assertTrue(pin[field], f'{source}.{field}')
            self.assertIn(pin['license'], ALLOWED_LICENCES)
            for meta in pin['files'].values():
                self.assertRegex(meta['sha256'], '^[0-9a-f]{64}$')

    def test_a_release_whose_digest_differs_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            pin = json.loads(bl.pin_path('hgnc').read_text(encoding='utf-8'))
            for rel in pin['files']:
                path = Path(tmp) / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text('tampered', encoding='utf-8')
            with self.assertRaises(bl.PinMismatch) as raised:
                bl.load_pinned('hgnc', tmp)
            self.assertEqual(raised.exception.code, 'LEXICON_PIN_MISMATCH')
            with self.assertRaises(bl.PinMismatch):
                bl.load_pinned('hgnc', Path(tmp) / 'absent')

    def test_hpo_has_no_reader_and_no_term(self):
        self.assertIsNone(bl.HPO_SLOT)
        lexicon = json.loads(bl.LEXICON.read_text(encoding='utf-8'))
        self.assertFalse([t for t in lexicon['terms'] if 'hpo' in t['source'].lower()])

    def test_the_committed_medspacy_data_matches_its_pin(self):
        pin = json.loads(bl.pin_path('medspacy').read_text(encoding='utf-8'))
        for rel, meta in pin['files'].items():
            self.assertEqual(bl.sha256_file(ROOT / rel), meta['sha256'], rel)

    def test_every_addition_has_a_reason_and_the_two_files_are_split_by_kind(self):
        operational = engine._load('data/operational_additions.json')
        informed = engine._load(engine.INFORMED_FILE)
        self.assertNotIn('terms', operational)   # no lexical term in the ruled extractor's additions
        self.assertTrue(operational['triggers'] and operational['sections'])
        self.assertIn('NEVER USED BY THE RULED EXTRACTOR', informed['about'])
        self.assertIn('WRITTEN AFTER SEEING', informed['about'])
        for doc, kinds in ((operational, ('triggers', 'sections')), (informed, ('terms', 'triggers'))):
            for kind in kinds:
                for entry in doc[kind]:
                    self.assertTrue(entry['reason'].strip(), entry)
                    self.assertIn(entry['lang'], ('en', 'nl', 'fr', 'any'))
        self.assertTrue(all(t['concept'] in _STATE['page']['concepts'] for t in informed['terms']))

    def test_no_operational_addition_equals_or_sits_inside_a_gold_form(self):
        self.assertEqual(ev.additions_vs_gold([_STATE['page'], _STATE['6401']], 'operational'), [])

    def test_the_ruled_extractor_never_reads_the_informed_additions(self):
        informed = engine._load(engine.INFORMED_FILE)
        ruled_terms = {' '.join(k) for k in engine.Extractor().matcher.folded}
        plus_terms = {' '.join(k) for k in engine.Extractor(informed=True).matcher.folded}
        self.assertNotIn('koortsstuip', ruled_terms)
        self.assertIn('koortsstuip', plus_terms)
        self.assertFalse(engine.Extractor().informed)
        self.assertTrue(informed['terms'])
        layer = xm.extract_layer(_STATE['page'])   # the default is the ruled extractor
        self.assertEqual(layer['header']['extractor'], engine.header())
        plus = xm.extract_layer(_STATE['page'], engine.Extractor(informed=True))
        self.assertEqual(plus['header']['extractor'], engine.header(True))
        self.assertGreater(plus['header']['mention_count'], layer['header']['mention_count'])

    def test_the_lexicon_build_is_deterministic_from_the_catalogue(self):
        concepts = bl.catalogue_of(_STATE['page_path'])
        self.assertEqual(bl.catalogue_terms(concepts), bl.catalogue_terms(concepts))
        self.assertTrue(all(t['concept'] in concepts for t in bl.catalogue_terms(concepts)))


class NegativeControlTests(unittest.TestCase):
    """Planted extractors must fail the bars the rules fix (study 3.3 rules 4 and 5)."""

    def run_with(self, make):
        cohort = _STATE['page']
        layer = xm.extract_layer(cohort, make())
        return ev.evaluate(cohort, layer)

    def blind(self, drop):
        def make():
            x = engine.Extractor()
            for lang in x.rules:
                x.rules[lang] = [r for r in x.rules[lang] if r['category'] not in drop]
            for lang in x.sections:
                x.sections[lang] = [r for r in x.sections[lang] if cx.SECTION_CATEGORY.get(r['category']) not in drop]
            return x
        return make

    def test_the_ruled_extractor_on_the_pages_cohort(self):
        """Recall and the class shares hold; rule 4 holds only with the exemptions, and the strict reading (the bar) does
        not: a gene named as a test's subject is read as a present finding (a known, pre-registered miss)."""
        r = self.run_with(engine.Extractor)
        self.assertGreaterEqual(r['rule5']['recall'], ev.BARS['rule5_present_patient_recall_min'])
        for klass, v in r['rule4']['per_gold_class_read_as_present_patient'].items():
            self.assertLessEqual(v['share'] or 0, ev.BARS['rule4_class_read_as_present_max'], klass)
        self.assertLessEqual(r['rule4']['share_with_exemptions'], ev.BARS['rule4_false_present_patient_share_max'])
        self.assertGreater(r['rule4']['share'], ev.BARS['rule4_false_present_patient_share_max'])

    def test_strict_rule_4_counts_an_exempt_reading_false_unless_true_by_the_text(self):
        r = self.run_with(engine.Extractor)['rule4']
        exempt, false = r['exempt_present_patient_by_pattern'], r['exempt_counted_false_by_pattern']
        self.assertEqual(exempt['test_order_or_result'], false['test_order_or_result'])
        self.assertGreater(false['test_order_or_result'], 0)
        for pattern in ('procedure_or_result', 'rescue_dose_inside_event', 'stop_reason', 'procedure_result_sentence'):
            self.assertNotIn(pattern, false)
        self.assertEqual(r['false_present_patient'] - r['false_present_patient_with_exemptions'], sum(false.values()))
        flags = ev.true_by_text(ev.unannotated_patterns())
        self.assertEqual({k for k, v in flags.items() if not v}, {'test_order_or_result', 'plan_conditional',
                                                                   'copy_forward_seizure_free'})

    def test_the_class_floor_needs_all_four_classes_with_twenty_matched(self):
        full = {k: {'matched': 20} for k in ev.CLASSES}
        self.assertTrue(ev.class_floor_met(full))
        self.assertFalse(ev.class_floor_met({**full, 'possible_patient': {'matched': 19}}))
        self.assertFalse(ev.class_floor_met({k: v for k, v in full.items() if k != 'present_family'}))

    def test_a_cohort_set_with_nothing_scored_does_not_meet_rule_3(self):
        zero = {'scored': 0, 'truth_refused': 0, 'matched_present_patient': 0, 'gt': {'misses': 0}, 'xt': {'misses': 0}}
        pooled = {'temporal': zero, 'rule4': {'share': 0, 'per_gold_class_read_as_present_patient': {}},
                  'rule5': {'recall': 1.0}}
        self.assertFalse(ev.met_rules(pooled, {}, [], [], {})['rule3_temporal'])

    def test_a_possible_blind_extractor_fails_the_possible_class_bar(self):
        r = self.run_with(self.blind({'POSSIBLE_EXISTENCE', 'UNCERTAIN'}))
        possible = r['rule4']['per_gold_class_read_as_present_patient']['possible_patient']
        self.assertGreater(possible['matched'], 0)
        self.assertGreater(possible['share'], ev.BARS['rule4_class_read_as_present_max'])

    def test_the_possible_confusion_is_reported(self):
        r = self.run_with(engine.Extractor)
        self.assertIn('gold_possible_read_as', r['assertion'])

    def test_a_negation_blind_extractor_fails_rule_4(self):
        r = self.run_with(self.blind({'NEGATED_EXISTENCE'}))
        self.assertGreater(r['rule4']['share'], ev.BARS['rule4_false_present_patient_share_max'])
        self.assertGreater(r['rule4']['per_gold_class_read_as_present_patient']['absent_patient']['share'], 0.5)

    def test_a_hypothetical_blind_extractor_fails_the_class_bar(self):
        r = self.run_with(self.blind({'HYPOTHETICAL', 'CONDITIONAL'}))
        self.assertGreater(r['rule4']['per_gold_class_read_as_present_patient']['hypothetical_patient']['share'],
                           ev.BARS['rule4_class_read_as_present_max'])

    def test_an_experiencer_blind_extractor_fails_the_family_class_bar(self):
        """The family share of all emitted mentions is small, so the pooled 1% bar alone would not catch this; the
        per-class bar does."""
        r = self.run_with(self.blind({'FAMILY'}))
        family = r['rule4']['per_gold_class_read_as_present_patient']['present_family']
        self.assertGreater(family['share'], ev.BARS['rule4_class_read_as_present_max'])

    def test_a_lexicon_from_the_pinned_releases_alone_fails_the_recall_bar(self):
        def make():
            lexicon = json.loads(bl.LEXICON.read_text(encoding='utf-8'))
            lexicon['terms'] = [t for t in lexicon['terms'] if t['source'] != 'catalogue']
            return engine.Extractor(lexicon, {'terms': [], 'triggers': [], 'sections': []})
        r = self.run_with(make)
        self.assertLess(r['rule5']['recall'], ev.BARS['rule5_present_patient_recall_min'])

    def test_an_empty_extractor_has_zero_recall(self):
        def make():
            return engine.Extractor({'terms': []}, {'terms': [], 'triggers': [], 'sections': []})
        r = self.run_with(make)
        self.assertEqual(r['rule5']['recalled'], 0)


if __name__ == '__main__':
    unittest.main()
