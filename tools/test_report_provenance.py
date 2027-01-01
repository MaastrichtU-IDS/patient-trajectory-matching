"""The provenance gate has to fail on staleness, and has to be checking something."""
import hashlib
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from tools import check_report_provenance as gate


def bindings():
    """Every binding the gate reads: artifact map entries and build fingerprint entries (D34)."""
    total = 0
    for name in gate.tracked_reports():
        if name in gate.HISTORICAL:
            continue
        report = gate.loaded(name) or {}
        total += sum(len(m) for m in gate.artifact_maps(report, []))  # a build record's maps among them
    return total


class ReportProvenanceTests(unittest.TestCase):
    def test_the_committed_reports_bind_their_current_implementations(self):
        self.assertEqual(gate.main(), 0)

    def test_the_gate_is_actually_reading_reports(self):
        """A scanner that finds nothing passes every time. These floors are deliberately
        far below the current counts: they catch a gate that has stopped walking, not a
        report that was legitimately removed.
        """
        reports = [name for name in gate.tracked_reports() if name not in gate.HISTORICAL]
        self.assertGreater(len(reports), 20, 'the listing has stopped finding reports')
        bound = sum(len(mapping)
                    for name in reports
                    for mapping in gate.artifact_maps(
                        json.loads((gate.ROOT / name).read_text()), []))
        self.assertGreater(bound, 1000, 'the walk has stopped finding artifact maps')

    def test_a_stale_digest_fails(self):
        """The property the gate exists for: three of these reports had no reader at
        all, so their bindings drifted through several releases undetected.
        """
        real = gate.digests
        victim = 'patterns/pro_solid.py'
        with patch.object(gate, 'digests',
                          lambda path: {'0' * 64} if path == victim else real(path)):
            self.assertEqual(gate.main(), 1)

    def test_a_report_recording_its_own_failure_is_not_accepted(self):
        """A failed run publishes a stub, and the stub's digests are freshly computed.

        Several producers deliberately overwrite a stale success with a failure record,
        so the report that is sitting there can be an account of a run that did not
        happen. Its bindings match, so a gate that only compares digests reports it as
        current -- and goes quiet about the very measurement that was replaced. The
        profiler's stub carries a full artifact map of 73 bindings, so this is not a
        report that merely escapes the walk: it is counted as healthy.
        """
        for stub in ({'status': 'FAILED'}, {'passed': False}, {'failure_code': 'LINUX_PROC_REQUIRED'},
                     {'failure': {'stage': 'cold', 'code': 'WORKLOAD_JOB_INCOMPLETE'}}):
            with self.subTest(stub=stub):
                self.assertTrue(gate.records_failure({**stub, 'artifacts': {}}))

    def test_a_successful_report_is_not_mistaken_for_a_failure(self):
        """The predicate must not fire on healthy reports, or the gate gets switched off."""
        for report in ({'status': 'VERIFIED'}, {'status': 'MEASURED'}, {'passed': True},
                       {'status': 'COMPLETED_RECORDED_QUERY'}, {'failure': None}, {'failure_code': None}):
            with self.subTest(report=report):
                self.assertFalse(gate.records_failure(report))
        for name in gate.tracked_reports():
            if name in gate.HISTORICAL:
                continue
            report = json.loads((gate.ROOT / name).read_text())
            self.assertFalse(gate.records_failure(report), f'{name} is committed and should be healthy')

    def test_a_published_failure_makes_the_gate_fail(self):
        real = gate.loaded
        victim = next(name for name in gate.tracked_reports() if name not in gate.HISTORICAL)
        with patch.object(gate, 'loaded',
                          lambda name: {'status': 'FAILED', 'artifacts': {}} if name == victim else real(name)):
            self.assertEqual(gate.main(), 1)

    def test_either_digest_convention_is_accepted(self):
        """Some producers hash bytes and some hash read_text(), which normalizes CRLF.
        Failing a report for choosing the other convention would be a false alarm, and a
        gate that cries wolf gets switched off.
        """
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / 'crlf.csv'
            path.write_bytes(b'a,b\r\n1,2\r\n')
            with patch.object(gate, 'ROOT', Path(folder)):
                answers = gate.digests('crlf.csv')
        self.assertEqual(len(answers), 2, 'a CRLF file must offer both readings')
        self.assertIn(hashlib.sha256(b'a,b\r\n1,2\r\n').hexdigest(), answers)
        self.assertIn(hashlib.sha256(b'a,b\n1,2\n').hexdigest(), answers)

    def test_an_unbound_report_that_is_not_listed_fails(self):
        """D61b: a report that binds nothing used to be skipped before it was counted. Unlisted, it now fails; listed in UNBOUND
        with a reason, it passes."""
        real_tracked, real_loaded = gate.tracked_reports, gate.loaded
        stray = 'verification/stray-report.json'
        with patch.object(gate, 'tracked_reports', lambda: [*real_tracked(), stray]), \
                patch.object(gate, 'loaded', lambda name: {'profile': 'x', 'failure_total': 0} if name == stray else real_loaded(name)):
            self.assertEqual(gate.main(), 1)
            with patch.dict(gate.UNBOUND, {stray: 'a test report that binds nothing'}):
                self.assertEqual(gate.main(), 0)

    def test_a_tracked_report_that_is_not_readable_fails(self):
        real_loaded = gate.loaded
        victim = next(name for name in gate.tracked_reports() if name not in gate.HISTORICAL)
        with patch.object(gate, 'loaded', lambda name: None if name == victim else real_loaded(name)):
            self.assertEqual(gate.main(), 1)

    def test_the_unbound_set_names_only_tracked_reports_that_bind_nothing(self):
        tracked = set(gate.tracked_reports())
        for name, reason in gate.UNBOUND.items():
            with self.subTest(name=name):
                self.assertIn(name, tracked)
                self.assertNotIn(name, gate.HISTORICAL)
                self.assertTrue(reason and len(reason) > 10, 'a reason for each')
                report = gate.loaded(name)
                self.assertFalse(gate.artifact_maps(report, []) or gate.build_records(report, []), f'{name} binds now; unlist it')
        self.assertEqual(len(gate.UNBOUND) - len(gate.PENDING), 14, 'the 14 reports that bind nothing; D61 is not among them')

    def test_a_report_listed_as_unbound_that_now_binds_fails(self):
        victim = next(name for name in gate.tracked_reports() if name not in gate.HISTORICAL and name not in gate.UNBOUND
                      and gate.artifact_maps(gate.loaded(name), []) and not gate.records_failure(gate.loaded(name)))
        with patch.dict(gate.UNBOUND, {victim: 'listed by mistake'}):
            self.assertEqual(gate.main(), 1)

    def test_d61s_five_reports_are_bound_and_its_regeneration_report_is_historical(self):
        """D61b: the census, arms, worlds, defects and latency reports bind `patterns/store_partial.py`, so a change to it would
        stale them; the regeneration report is a record of D61's own run (historical, with a reason in this file)."""
        self.assertIn('verification/d61-regeneration-report.json', gate.HISTORICAL)
        for kind in ('census', 'arms', 'worlds', 'defects', 'latency'):
            name = f'verification/d61-{kind}-report.json'
            if name in gate.PENDING:      # until the ruled_b run's reports are committed: the gate lists them, never silent
                self.assertFalse(gate.artifact_maps(gate.loaded(name), []), name)
                continue
            self.assertNotIn(name, gate.UNBOUND)
            report = gate.loaded(name)
            bound = [m for m in gate.artifact_maps(report, []) if 'patterns/store_partial.py' in m]
            self.assertTrue(bound, f'{name} binds patterns/store_partial.py')
            self.assertTrue(report.get('result_sha256'))
        if gate.PENDING:
            return
        real = gate.digests
        with patch.object(gate, 'digests', lambda path: {'0' * 64} if path == 'patterns/store_partial.py' else real(path)):
            self.assertEqual(gate.main(), 1, 'a changed store_partial.py stales the D61 reports')

    def test_d61c_and_d62_change_exactly_their_reports_in_the_set_the_gate_skips(self):
        """The reports the gate skips (`HISTORICAL` and `UNBOUND`), pinned as literals read from each merge base's
        `check_report_provenance.py`, since a shallow CI checkout has no merge base to `git show`:
        - D61c rule 5 (kept): over D61c's merge base d0c38ac, the set gained exactly `d61b-compare-report` and lost none, so
          a660444's set is d0c38ac's plus that report;
        - D62 rule 6: over D62's merge base a660444, the set gains exactly the five frozen reports and loses none, and each
          new HISTORICAL entry carries its reason in the gate's comments."""
        at_d0c38ac = {  # HISTORICAL | UNBOUND at d0c38ac (77 reports), D61c's merge base
            'verification/completion-register.json', 'verification/d30-attribution-report.json',
            'verification/d31-paired-verdict.json', 'verification/d32-paired-verdict.json',
            'verification/d36-paired-verdict.json', 'verification/d36-rise-usefulness-report.json',
            'verification/d38-gene-usefulness-report.json', 'verification/d38-paired-verdict.json',
            'verification/d39-coded-usefulness-report.json', 'verification/d39-paired-verdict.json',
            'verification/d42-gene-coded-usefulness-report.json', 'verification/d42-paired-verdict.json',
            'verification/d43-coded-usefulness-report.json', 'verification/d43-paired-verdict.json',
            'verification/d43b-coded-usefulness-report.json', 'verification/d43b-count-latency-verdict.json',
            'verification/d43c-coded-usefulness-report.json', 'verification/d43c-count-latency-verdict.json',
            'verification/d44-count-latency-verdict.json', 'verification/d44-exclusions-latency-verdict.json',
            'verification/d44b-count-latency-verdict.json', 'verification/d45-coded-default-latency-verdict.json',
            'verification/d45-coded-default-page-report.json', 'verification/d45-coded-default-usefulness-report.json',
            'verification/d49-flip-census-report.json', 'verification/d51-count-investigation.json',
            'verification/d52-anchor-census-report.json', 'verification/d52-anchor-defects-report.json',
            'verification/d52-anchor-latency-verdict.json', 'verification/d52-anchor-reference-report.json',
            'verification/d52-anchor-usefulness-report.json', 'verification/d52-anchor-worlds-report.json',
            'verification/d52b-anchor-census-report.json', 'verification/d52b-anchor-defects-report.json',
            'verification/d52b-anchor-latency-verdict.json', 'verification/d52b-anchor-reference-report.json',
            'verification/d52b-anchor-usefulness-report.json', 'verification/d52b-anchor-worlds-report.json',
            'verification/d52c-anchor-census-report.json', 'verification/d52c-anchor-defects-report.json',
            'verification/d52c-anchor-latency-verdict.json', 'verification/d52c-anchor-reference-report.json',
            'verification/d52c-anchor-usefulness-report.json', 'verification/d52c-anchor-worlds-report.json',
            'verification/d52d-anchor-latency-verdict.json', 'verification/d53-coded-start-census-report.json',
            'verification/d53-coded-start-trace-report.json', 'verification/d53-coded-start-usefulness-report.json',
            'verification/d54-figure-equality-report.json', 'verification/d61-regeneration-report.json',
            'verification/e0-mention-time-arms-report.json', 'verification/e0-mention-time-defects-report.json',
            'verification/e0-mention-time-soundness-report.json', 'verification/e0c-fidelity-report.json',
            'verification/e0c-letters-report.json', 'verification/e0c-ruled-verdict.json',
            'verification/e0d-latency-verdict.json', 'verification/e0d-regeneration-report.json',
            'verification/e3d-fidelity-report.json', 'verification/e3d-latency-verdict.json',
            'verification/e5a-anchored-arms-report.json', 'verification/e5a-fidelity-page-report.json',
            'verification/exact-interval-report.json', 'verification/mimic-demo-inputevents-report.json',
            'verification/pro-solid-run/evidence.json', 'verification/pro-solid-run/match.json',
            'verification/pro-solid-run/matcher-case.json', 'verification/reference-report.json',
            'verification/structural-report.json', 'verification/test-count-report.json',
            'verification/unique-claim-review-synthetic-report.json', 'verification/v21-additions-report.json',
            'verification/v22-additions-report.json', 'verification/v23-additions-report.json',
            'verification/v24-pro-solid-report.json', 'verification/v24-release-manifest.json',
            'verification/v25-release-manifest.json'}
        at_a660444 = {  # HISTORICAL | UNBOUND at a660444 (78 reports), D62's merge base
            'verification/completion-register.json', 'verification/d30-attribution-report.json',
            'verification/d31-paired-verdict.json', 'verification/d32-paired-verdict.json',
            'verification/d36-paired-verdict.json', 'verification/d36-rise-usefulness-report.json',
            'verification/d38-gene-usefulness-report.json', 'verification/d38-paired-verdict.json',
            'verification/d39-coded-usefulness-report.json', 'verification/d39-paired-verdict.json',
            'verification/d42-gene-coded-usefulness-report.json', 'verification/d42-paired-verdict.json',
            'verification/d43-coded-usefulness-report.json', 'verification/d43-paired-verdict.json',
            'verification/d43b-coded-usefulness-report.json', 'verification/d43b-count-latency-verdict.json',
            'verification/d43c-coded-usefulness-report.json', 'verification/d43c-count-latency-verdict.json',
            'verification/d44-count-latency-verdict.json', 'verification/d44-exclusions-latency-verdict.json',
            'verification/d44b-count-latency-verdict.json', 'verification/d45-coded-default-latency-verdict.json',
            'verification/d45-coded-default-page-report.json', 'verification/d45-coded-default-usefulness-report.json',
            'verification/d49-flip-census-report.json', 'verification/d51-count-investigation.json',
            'verification/d52-anchor-census-report.json', 'verification/d52-anchor-defects-report.json',
            'verification/d52-anchor-latency-verdict.json', 'verification/d52-anchor-reference-report.json',
            'verification/d52-anchor-usefulness-report.json', 'verification/d52-anchor-worlds-report.json',
            'verification/d52b-anchor-census-report.json', 'verification/d52b-anchor-defects-report.json',
            'verification/d52b-anchor-latency-verdict.json', 'verification/d52b-anchor-reference-report.json',
            'verification/d52b-anchor-usefulness-report.json', 'verification/d52b-anchor-worlds-report.json',
            'verification/d52c-anchor-census-report.json', 'verification/d52c-anchor-defects-report.json',
            'verification/d52c-anchor-latency-verdict.json', 'verification/d52c-anchor-reference-report.json',
            'verification/d52c-anchor-usefulness-report.json', 'verification/d52c-anchor-worlds-report.json',
            'verification/d52d-anchor-latency-verdict.json', 'verification/d53-coded-start-census-report.json',
            'verification/d53-coded-start-trace-report.json', 'verification/d53-coded-start-usefulness-report.json',
            'verification/d54-figure-equality-report.json', 'verification/d61-regeneration-report.json',
            'verification/d61b-compare-report.json', 'verification/e0-mention-time-arms-report.json',
            'verification/e0-mention-time-defects-report.json', 'verification/e0-mention-time-soundness-report.json',
            'verification/e0c-fidelity-report.json', 'verification/e0c-letters-report.json',
            'verification/e0c-ruled-verdict.json', 'verification/e0d-latency-verdict.json',
            'verification/e0d-regeneration-report.json', 'verification/e3d-fidelity-report.json',
            'verification/e3d-latency-verdict.json', 'verification/e5a-anchored-arms-report.json',
            'verification/e5a-fidelity-page-report.json', 'verification/exact-interval-report.json',
            'verification/mimic-demo-inputevents-report.json', 'verification/pro-solid-run/evidence.json',
            'verification/pro-solid-run/match.json', 'verification/pro-solid-run/matcher-case.json',
            'verification/reference-report.json', 'verification/structural-report.json',
            'verification/test-count-report.json', 'verification/unique-claim-review-synthetic-report.json',
            'verification/v21-additions-report.json', 'verification/v22-additions-report.json',
            'verification/v23-additions-report.json', 'verification/v24-pro-solid-report.json',
            'verification/v24-release-manifest.json', 'verification/v25-release-manifest.json'}
        self.assertEqual(at_a660444, at_d0c38ac | {'verification/d61b-compare-report.json'})
        self.assertNotIn('verification/d61b-compare-report.json', at_d0c38ac)
        frozen = {'verification/d44b-exclusions-latency-verdict.json':
                  'paired verdict against a reference commit (D48b era); D55 precedent; frozen by the coordinator as owner delegate, D62',
                  'verification/d48b-search-latency-verdict.json':
                  'paired verdict against a reference commit (D48b era); D55 precedent; frozen by the coordinator as owner delegate, D62',
                  'verification/matcher-comparison-report.json':
                  'paired verdict against a reference commit (D48b era); D55 precedent; frozen by the coordinator as owner delegate, D62',
                  'verification/claim-projection-report.json': 'no producer in the tree',
                  'verification/local-claim-projection-report.json': 'no producer in the tree'}
        # W4 (plan 3.4) froze three more, each with its reason in HISTORICAL's comments.
        w4_frozen = {'verification/e1d-challenge-report.json', 'verification/e1d-fidelity-report.json',
                     'verification/d61c-compare-report.json'}
        self.assertTrue(w4_frozen <= set(gate.HISTORICAL))
        # W5 (plan 3.3) froze four of W4's own records, which compare against W4's merge base.
        w5_frozen = {'verification/w4-speed-report.json', 'verification/w4-defects-report.json',
                     'verification/w4-census-report.json', 'verification/w4-regeneration-report.json'}
        self.assertTrue(w5_frozen <= set(gate.HISTORICAL))
        # W6 (plan 3.3) froze the same four of W5's own records, which compare against W5's merge base.
        w6_frozen = {'verification/w5-speed-report.json', 'verification/w5-defects-report.json',
                     'verification/w5-census-report.json', 'verification/w5-regeneration-report.json'}
        self.assertTrue(w6_frozen <= set(gate.HISTORICAL))
        # W17 (plan 7.2) froze five of W6's own records (the same four, and w6-exclusions by the coordinator's decision Q3).
        w17_frozen = {'verification/w6-speed-report.json', 'verification/w6-defects-report.json',
                      'verification/w6-census-report.json', 'verification/w6-regeneration-report.json',
                      'verification/w6-exclusions-report.json'}
        self.assertTrue(w17_frozen <= set(gate.HISTORICAL))
        # W18 (plan 7.2, D-6) froze four of W17's own records (speed, defects, regeneration and scope).
        w18_frozen = {'verification/w17-speed-report.json', 'verification/w17-defects-report.json',
                      'verification/w17-regeneration-report.json', 'verification/w17-scope-report.json'}
        self.assertTrue(w18_frozen <= set(gate.HISTORICAL))
        skipped = set(gate.HISTORICAL) | set(gate.UNBOUND)
        self.assertEqual(skipped - at_a660444, set(frozen) | w4_frozen | w5_frozen | w6_frozen | w17_frozen | w18_frozen)
        self.assertEqual(at_a660444 - skipped, set())
        comments = ' '.join(line.strip().lstrip('#').strip() for line in
                            (gate.ROOT / 'tools/check_report_provenance.py').read_text().splitlines() if line.strip().startswith('#'))
        for name, reason in frozen.items():
            self.assertIn(name, gate.HISTORICAL)
            self.assertIn(f'- {Path(name).stem}: {reason}', comments, name)

    def test_the_historical_manifest_is_exempt_and_still_stale(self):
        """It is exempt because it describes the tree at its own release, which is the
        point of keeping it -- not because it was convenient to skip.
        """
        self.assertIn('verification/v24-release-manifest.json', gate.HISTORICAL)
        manifest = json.loads(
            (gate.ROOT / 'verification/v24-release-manifest.json').read_text())
        drifted = [name for name, recorded in manifest['files'].items()
                   if recorded not in gate.digests(name)]
        self.assertTrue(drifted, 'if it still matched, the exemption would be untested')

    def test_artifact_maps_are_found_by_shape_not_by_name(self):
        """Producers name these artifacts, mapping_files, fixture_sha256 and more, so
        keying off a name would silently skip whichever one is added next.
        """
        digest = hashlib.sha256(b'x').hexdigest()
        real = 'patterns/pro_solid.py'
        found = gate.artifact_maps({'oddly_named_block': {real: digest}}, [])
        self.assertEqual(found, [{real: digest}])
        self.assertEqual(gate.artifact_maps({'not_a_map': {'nope': digest}}, []), [],
                         'a key without a file suffix is not a path')

    def test_only_a_pinned_reference_map_is_skipped(self):
        """W4: e0d-fidelity records E3d's builder artifacts at 835e975 on purpose (F3 (b')). Only that exact map is skipped;
        the same map with one digest changed, or with one more path, is an artifact map again."""
        report = gate.loaded('verification/e0d-fidelity-report.json')
        pinned = report['ruled']['F3_the_off_switches']['e3d_builder_artifacts']
        self.assertIn(gate.canonical_digest(pinned), gate.REFERENCE_MAPS)
        self.assertNotIn(pinned, gate.artifact_maps(report, []))
        self.assertTrue(gate.artifact_maps(report, []), 'the report still binds its own files')
        changed = dict(pinned)
        changed['patterns/execution_store.py'] = 'b' * 64
        self.assertEqual(gate.artifact_maps({'ruled': {'x': changed}}, []), [changed])
        grown = {**pinned, 'patterns/other.py': 'c' * 64}
        self.assertEqual(gate.artifact_maps({'x': grown}, []), [grown])
        self.assertEqual(len(gate.REFERENCE_MAPS), 1, 'a new reference map needs its own reason and test')

    def test_a_map_binding_a_licence_file_is_still_a_map(self):
        # A suffixless LICENSE among the paths once made the whole map invisible to the gate.
        digest = 'a' * 64
        mapping = {'tools/x.py': digest, 'tools/data/medspacy/LICENSE': digest}
        self.assertEqual(gate.artifact_maps({'artifacts': mapping}, []), [mapping])
        self.assertFalse(gate.repository_path('tools/data/README'))
        # ...and a dash-qualified licence (E0c's patterns/data/mention_time2/LICENSE-CLDR hid 76 bindings per report).
        qualified = {'patterns/x.py': digest, 'patterns/data/mention_time2/LICENSE-CLDR': digest}
        self.assertEqual(gate.artifact_maps({'artifacts': qualified}, []), [qualified])
        self.assertTrue(gate.repository_path('patterns/data/NOTICE-ICU'))
        self.assertFalse(gate.repository_path('patterns/data/README-old'))

    def test_a_map_naming_a_missing_file_is_still_a_map(self):
        """A moved file must not make its map invisible: that is how a gate passes with
        fewer bindings and nobody notices."""
        digest = hashlib.sha256(b'x').hexdigest()
        mapping = {'patterns/pro_solid.py': digest, 'patterns/moved_away.py': digest}
        self.assertEqual(gate.artifact_maps({'artifacts': mapping}, []), [mapping])
        self.assertEqual(gate.artifact_maps({'pins': {'icu/inputevents.csv.gz': digest}}, []), [],
                         'an external source keyed outside the tree is not a repository binding')

    def test_moving_a_bound_file_fails_the_gate(self):
        """Simulate moving one bound file: the gate must fail and name it, and the count
        of bindings it read must not drop."""
        before = bindings()
        target = 'services/pressure.py'
        real = Path.is_file
        with patch.object(Path, 'is_file', lambda self: False if str(self).endswith(target) else real(self)), \
             patch('builtins.print') as printed:
            self.assertEqual(gate.main(), 1)
        lines = ' '.join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn(f'{target} is bound but no longer in the repository', lines)
        self.assertIn(f'{before} bindings', lines, 'a moved file must not shrink the walk')

    def test_moving_a_module_bound_by_a_build_record_fails_the_gate_without_shrinking_the_walk(self):
        """D34 (the D33 review's must-fix 2): the count includes a build record's entries, and a module bound only by
        the record, once moved, fails by name."""
        before = bindings()
        recorded = [r for name in gate.tracked_reports() if name not in gate.HISTORICAL
                    for r in gate.build_records(gate.loaded(name) or {}, [])]
        self.assertTrue(recorded and all('patterns/build_record.py' in r['modules'] for r in recorded))
        target = 'patterns/build_record.py'
        real = Path.is_file
        with patch.object(Path, 'is_file', lambda self: False if str(self).endswith(target) else real(self)), \
             patch('builtins.print') as printed:
            self.assertEqual(gate.main(), 1)
        lines = ' '.join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn(target, lines)
        self.assertIn(f'{before} bindings', lines, 'a moved module must not shrink the walk')

    def test_a_folder_that_no_longer_exists_still_binds(self):
        """Moving a whole top-level folder removes its name from the tree. Its bindings
        must still be read, and fail, rather than stop looking like repository paths."""
        digest = hashlib.sha256(b'x').hexdigest()
        gone = {'demo.old/README.md': digest, 'no_such_folder/module.py': digest}
        self.assertEqual(gate.artifact_maps({'artifacts': gone}, []), [gone])
        with patch.object(gate, 'tracked_reports', return_value=['verification/fake.json']), \
             patch.object(gate, 'loaded', return_value={'artifacts': gone}), \
             patch('builtins.print') as printed:
            self.assertEqual(gate.main(), 1)
        lines = ' '.join(str(call.args[0]) for call in printed.call_args_list)
        self.assertIn('no_such_folder/module.py is bound but no longer in the repository', lines)

    def test_nested_maps_inside_lists_are_found(self):
        digest = hashlib.sha256(b'x').hexdigest()
        real = 'patterns/pro_solid.py'
        found = gate.artifact_maps({'runs': [{'artifacts': {real: digest}}]}, [])
        self.assertEqual(found, [{real: digest}])


class BuildRecordGateTests(unittest.TestCase):
    """D34: a report may bind its build phase by a runtime record; its maps are checked as artifact maps, its shape too."""

    def fake(self, report):
        with patch.object(gate, 'tracked_reports', return_value=['verification/fake.json']), \
             patch.object(gate, 'loaded', return_value=report), patch('builtins.print') as printed:
            code = gate.main()
        return code, ' '.join(str(call.args[0]) for call in printed.call_args_list)

    def record(self):
        return {'rule': 'runtime_record_v1',
                'modules': {p: hashlib.sha256((gate.ROOT / p).read_bytes()).hexdigest()
                            for p in ('patterns/execution_store.py', 'patterns/trajectory_times.py')},
                'files': {p: hashlib.sha256((gate.ROOT / p).read_bytes()).hexdigest()
                          for p in ('schemas/execution-store-manifest.schema.json',)},
                'versions': {'python': 'cpython 3.12'}, 'root': 'checkout', 'settings': {'staging': 'parquet'}}

    def test_a_current_record_passes_and_every_kind_of_staleness_fails(self):
        code, text = self.fake({'build_provenance': self.record()})
        self.assertEqual(code, 0, text)
        self.assertIn('3 bindings', text)
        cases = []
        stale = self.record()
        stale['modules']['patterns/execution_store.py'] = '0' * 64
        cases.append((stale, 'patterns/execution_store.py no longer matches its recorded digest'))
        gone = self.record()
        gone['modules']['patterns/no_such_module.py'] = '0' * 64
        cases.append((gone, 'patterns/no_such_module.py is bound but no longer in the repository'))
        cases.append(({**self.record(), 'rule': 'build_closure_v1'}, 'unknown rule'))
        cases.append(({**self.record(), 'reused_from': 'x'}, 'a build record has keys'))
        empty = self.record()
        empty['files'] = {}
        cases.append((empty, "files is not a map of repository paths to digests"))
        for record, expected in cases:
            code, text = self.fake({'build_provenance': record})
            self.assertEqual(code, 1, expected)
            self.assertIn(expected, text)

    def test_the_static_fingerprint_is_refused_as_an_unknown_rule(self):
        code, text = self.fake({'build_provenance': {'rule': 'build_closure_v1', 'entry_points': {},
                                                     'fingerprints': {}, 'files': {}}})
        self.assertEqual(code, 1)
        self.assertIn('unknown rule', text)

    def test_the_committed_scaling_report_binds_its_build_by_record(self):
        report = json.loads((gate.ROOT / 'verification/execution-store-scaling-report.json').read_text())
        records = gate.build_records(report, [])
        self.assertEqual(len(records), 1)
        self.assertIn('patterns/execution_store.py', records[0]['modules'])
        self.assertNotIn('patterns/trajectory_graph.py', records[0]['modules'])
        self.assertEqual(gate.record_problems(records[0]), [])


if __name__ == '__main__':
    unittest.main(verbosity=2)
