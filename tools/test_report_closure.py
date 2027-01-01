"""D62: the closure helper finds what a producer loads, and the check fails on every planted miss.

History tests build temporary git repositories (fixed author and date); none reads this repository's history, since CI's
tools-tests step checks it out at depth 1. Tests over the real tree read only its working files: tables, closures, reports.
"""
import contextlib
import copy
import datetime
import hashlib
import io
import json
import os
import pathlib
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

from tools import bind_closure
from tools import check_report_closure as check
from tools import check_report_provenance as gate
from tools import report_closure

GIT_ENV = {'GIT_AUTHOR_NAME': 'D62 Test', 'GIT_AUTHOR_EMAIL': 'd62@example.invalid', 'GIT_COMMITTER_NAME': 'D62 Test',
           'GIT_COMMITTER_EMAIL': 'd62@example.invalid', 'GIT_AUTHOR_DATE': '2026-12-17T12:00:00+00:00',
           'GIT_COMMITTER_DATE': '2026-12-17T12:00:00+00:00', 'GIT_CONFIG_NOSYSTEM': '1'}


def run_git(root, *args):
    env = {**os.environ, **GIT_ENV}
    return subprocess.run(['git', '-c', 'commit.gpgsign=false', '-c', 'core.hooksPath=/dev/null', *args], cwd=root,
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def write(root, files):
    for path, text in files.items():
        target = pathlib.Path(root) / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)


def commit(root, message, files=None, remove=()):
    """Write files, remove paths, commit everything; the new commit id."""
    write(root, files or {})
    for path in remove:
        run_git(root, 'rm', '-q', path)
    run_git(root, 'add', '-A')
    run_git(root, 'commit', '-q', '--allow-empty', '-m', message)
    return run_git(root, 'rev-parse', 'HEAD')


def new_repo(folder, files):
    root = pathlib.Path(folder)
    run_git(root, 'init', '-q', '-b', 'main')
    commit(root, 'initial', files)
    return root


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


class FixtureTree:
    """A temporary git tree for closure fixtures."""

    def __init__(self, testcase, files):
        self.folder = tempfile.TemporaryDirectory()
        testcase.addCleanup(self.folder.cleanup)
        self.root = new_repo(self.folder.name, files)

    def closure(self, *specs, dynamic=None):
        return report_closure.Repo(self.root, (), {} if dynamic is None else dynamic).closure(list(specs), specs[0])


# ---- rule 1 ----------------------------------------------------------------------------------------------------------
class ClosureEdgeTests(unittest.TestCase):
    """Rule 1(b): one fixture per edge kind, each putting its target into the closure."""

    def assertReaches(self, files, spec, target):
        tree = FixtureTree(self, files)
        got = tree.closure(spec)[0]
        self.assertIn(target, got, f'{spec} should reach {target}; closure {sorted(got)}')
        self.assertIn(spec.split('::')[0], got)

    def test_a_function_level_import(self):
        self.assertReaches({'tools/p.py': 'def f():\n    import helper_a\n    return helper_a\n', 'tools/helper_a.py': 'X = 1\n'},
                           'tools/p.py', 'tools/helper_a.py')

    def test_a_relative_import(self):
        self.assertReaches({'pkg/__init__.py': '', 'pkg/main.py': 'from . import sib\n', 'pkg/sib.py': 'X = 1\n'},
                           'pkg/main.py', 'pkg/sib.py')

    def test_import_module_with_a_literal(self):
        self.assertReaches({'tools/p.py': 'import importlib\nM = importlib.import_module("patterns.target")\n',
                            'patterns/__init__.py': '', 'patterns/target.py': 'X = 1\n'}, 'tools/p.py', 'patterns/target.py')

    def test_spec_from_file_location_with_a_literal_path(self):
        self.assertReaches({'tools/p.py': 'import importlib.util\n'
                                          'S = importlib.util.spec_from_file_location("t", "tools/lit_target.py")\n',
                            'tools/lit_target.py': 'X = 1\n'}, 'tools/p.py', 'tools/lit_target.py')

    def test_spec_from_file_location_with_a_module_constant(self):
        self.assertReaches({'tools/p.py': 'import importlib.util\nTARGET = "tools/const_target.py"\n'
                                          'def load():\n    return importlib.util.spec_from_file_location("t", TARGET)\n',
                            'tools/const_target.py': 'X = 1\n'}, 'tools/p.py', 'tools/const_target.py')

    def test_a_module_constant_path_passed_to_subprocess_run(self):
        self.assertReaches({'tools/p.py': 'import subprocess, sys\nSCRIPT = "tools/sub_target.py"\n'
                                          'def go():\n    subprocess.run([sys.executable, SCRIPT], check=True)\n',
                            'tools/sub_target.py': 'print(1)\n'}, 'tools/p.py', 'tools/sub_target.py')

    def test_dash_m_pkg_mod(self):
        self.assertReaches({'tools/p.py': 'import subprocess, sys\n'
                                          'def go():\n    subprocess.run([sys.executable, "-m", "pkg2.mod"], check=True)\n',
                            'pkg2/__init__.py': '', 'pkg2/mod.py': 'print(1)\n'}, 'tools/p.py', 'pkg2/mod.py')

    def test_python_dash_c_import(self):
        self.assertReaches({'tools/p.py': 'import subprocess, sys\n'
                                          'def go():\n    subprocess.run([sys.executable, "-c", "import cmod"], check=True)\n',
                            'cmod.py': 'print(1)\n'}, 'tools/p.py', 'cmod.py')

    def test_a_js_require(self):
        self.assertReaches({'demos/x/main.cjs': "const lib = require('./lib');\nlib.go();\n", 'demos/x/lib.js': 'exports.go = () => 1;\n'},
                           'demos/x/main.cjs', 'demos/x/lib.js')

    def test_a_js_run_of_a_python_file(self):
        self.assertReaches({'demos/x/main.cjs': "function run(args) { return args; }\nrun(['tools/x.py', '--fast']);\n",
                            'tools/x.py': 'print(1)\n'}, 'demos/x/main.cjs', 'tools/x.py')

    def test_a_js_object_property_naming_page_code_read_through_a_wrapper(self):
        """F1: d60 ran trajectory/app.js in `vm` through `read('app')` over a FILES object, which the call-site rule missed."""
        self.assertReaches({'demos/x/main.cjs': "const fs = require('fs');\nconst vm = require('vm');\n"
                                                "const FILES = { app: 'demos/x/app.js', style: 'demos/x/style.css' };\n"
                                                "function read(key) { return fs.readFileSync(FILES[key], 'utf8'); }\n"
                                                "vm.runInNewContext(read('app'), {});\n",
                            'demos/x/app.js': 'var page = 1;\n', 'demos/x/style.css': 'p {}\n'},
                           'demos/x/main.cjs', 'demos/x/app.js')

    def test_a_python_literal_in_js_outside_a_run_call_is_not_an_edge(self):
        """The JS literal rule: only .js/.cjs/.mjs literals count anywhere; a .py literal only inside a run-like call (otherwise
        d49_flip.cjs's `git diff` path list would pull in store_trajectory.py)."""
        tree = FixtureTree(self, {'demos/x/main.cjs': "const SCOPE = ['tools/listed.py'];\nconsole.log(SCOPE);\n",
                                  'tools/listed.py': 'print(1)\n'})
        self.assertNotIn('tools/listed.py', tree.closure('demos/x/main.cjs')[0])

    def test_a_handler_reaches_dispatch_dicts_classes_and_functions_called_at_import(self):
        tree = FixtureTree(self, {
            'tools/multi.py': 'import argparse\n'
                              'def setup():\n    import at_import\n'
                              'setup()\n'
                              'class Runner:\n    def go(self):\n        import via_method\n'
                              'def one(args):\n    COMMANDS["two"]\n    Runner().go()\n'
                              'def two(args):\n    import via_dict\n'
                              'def three(args):\n    import not_reached\n'
                              'COMMANDS = {"one": one, "two": two, "three": three}\n'
                              'if __name__ == "__main__":\n    import main_only\n',
            'tools/at_import.py': '', 'tools/via_method.py': '', 'tools/via_dict.py': '', 'tools/not_reached.py': '',
            'tools/main_only.py': ''})
        got = tree.closure('tools/multi.py::one')[0]
        for reached in ('tools/at_import.py', 'tools/via_method.py', 'tools/via_dict.py'):
            self.assertIn(reached, got)
        self.assertIn('tools/not_reached.py', got, 'COMMANDS is referenced, so every handler it names is reached')
        self.assertNotIn('tools/main_only.py', got, 'the __main__ guard is not part of a handler\'s reach')
        got3 = tree.closure('tools/multi.py::three')[0]
        self.assertNotIn('tools/via_method.py', got3)
        self.assertIn('tools/at_import.py', got3)

    def test_edge_kinds(self):
        tree = FixtureTree(self, {'tools/p.py': 'import top_mod\nimport subprocess\n'
                                                'def f():\n    import fn_mod\n    subprocess.run(["python", "tools/run_mod.py"])\n',
                                  'tools/top_mod.py': '', 'tools/fn_mod.py': '', 'tools/run_mod.py': '', 'tools/none.py': ''})
        repo = report_closure.Repo(tree.root, (), {})
        self.assertEqual(repo.edge_kind('tools/p.py', 'tools/top_mod.py'), 'top')
        self.assertEqual(repo.edge_kind('tools/p.py', 'tools/fn_mod.py'), 'function')
        self.assertEqual(repo.edge_kind('tools/p.py', 'tools/run_mod.py'), 'run')
        self.assertIsNone(repo.edge_kind('tools/p.py', 'tools/none.py'))
        self.assertEqual(repo.toplevel('tools/p.py'), {'tools/p.py', 'tools/top_mod.py'})


class CodeReadTests(unittest.TestCase):
    """D62b rule 1: a tracked code file whose bytes a statement reads (read_bytes, read_text, open) is required, not followed."""

    files = {'patterns/__init__.py': '', 'patterns/ref.py': 'import refdep\n', 'patterns/refdep.py': 'X = 1\n',
             'patterns/data.json': '{}\n'}

    def closure(self, src):
        tree = FixtureTree(self, {**self.files, 'patterns/p.py': src})
        return tree.closure('patterns/p.py')[0], report_closure.Repo(tree.root, (), {})

    def test_a_hashed_code_file_is_required_and_not_followed(self):
        got, repo = self.closure('import hashlib, pathlib\nROOT = pathlib.Path(__file__).parents[1]\n'
                                 'def cid():\n    return {p: hashlib.sha256((ROOT / p).read_bytes()).hexdigest()\n'
                                 '            for p in ("patterns/ref.py",)}\n')
        self.assertIn('patterns/ref.py', got)
        self.assertNotIn('patterns/refdep.py', got, 'a read runs none of the file\'s imports')
        self.assertEqual(repo.edge_kind('patterns/p.py', 'patterns/ref.py'), 'read')

    def test_open_path_open_and_read_text_count(self):
        for src in ('def f():\n    with open("patterns/ref.py") as fh:\n        return fh.read()\n',
                    'import pathlib\ndef f():\n    with pathlib.Path("patterns/ref.py").open("rb") as fh:\n        return fh.read()\n',
                    'import pathlib\nS = pathlib.Path("patterns/ref.py").read_text()\n'):
            self.assertIn('patterns/ref.py', self.closure(src)[0], src)

    def test_a_data_read_or_a_code_path_not_read_is_not_required(self):
        got = self.closure('import pathlib\nD = pathlib.Path("patterns/data.json").read_text()\n'
                           'NAMES = ["patterns/ref.py"]\nprint(NAMES)\n')[0]
        self.assertNotIn('patterns/data.json', got)
        self.assertNotIn('patterns/ref.py', got)

    def test_an_exempt_cut_applies_to_a_read(self):
        tree = FixtureTree(self, {**self.files, 'patterns/p.py': 'import pathlib\nS = pathlib.Path("patterns/ref.py").read_bytes()\n'})
        cut = [{'from': 'patterns/p.py', 'to': 'patterns/ref.py', 'producer': '*'}]
        files, _, _, used = report_closure.Repo(tree.root, cut, {}).closure(['patterns/p.py'], 'patterns/p.py')
        self.assertNotIn('patterns/ref.py', files)
        self.assertEqual(used, {('patterns/p.py', 'patterns/ref.py')})

    def test_the_real_bounded_reference_reads_are_required(self):
        repo = report_closure.Repo(check.ROOT, (), {})
        for src in ('patterns/evidence_selection.py', 'patterns/bounded_cohort.py'):
            self.assertEqual(repo.edge_kind(src, 'patterns/bounded_reference.py'), 'read', src)


class UnresolvedLoadTests(unittest.TestCase):
    """Rule 1(c): `import_module(name)` outside DYNAMIC surfaces as unresolved, and the check fails."""

    def test_a_non_literal_import_module_is_unresolved_and_fails_the_check(self):
        files = {'tools/dyn.py': 'import importlib, sys\n# dyn-report\ndef load(name):\n    return importlib.import_module(name)\n'}
        report = {'profile': 'dyn-report-1', 'artifacts': {'tools/dyn.py': sha(files['tools/dyn.py'])}}
        files['verification/dyn-report.json'] = json.dumps(report)
        with tempfile.TemporaryDirectory() as folder:
            root = new_repo(folder, files)
            repo = report_closure.Repo(root, (), {})
            _, _, unresolved, _ = repo.closure(['tools/dyn.py'], 'tools/dyn.py')
            self.assertEqual(unresolved, ['tools/dyn.py:4: import_module(<non-literal>)'])
            resolved = report_closure.Repo(root, (), {'tools/dyn.py:4': []}).closure(['tools/dyn.py'], 'tools/dyn.py')[2]
            self.assertEqual(resolved, [], 'a DYNAMIC entry resolves the site')
            with patch.object(gate, 'ROOT', root):
                st = mini_state(root, {'verification/dyn-report.json': {'entries': ['tools/dyn.py']}})
                problems = check.coverage_problems(st)
            self.assertTrue(any('unresolved dynamic load tools/dyn.py:4' in p for p in problems), problems)


class RealClosureTests(unittest.TestCase):
    """Rule 1(d) over the real tree's working files."""

    def test_every_producer_closure_is_non_empty_and_holds_its_entry_files(self):
        st = check.State()
        for name, entry in check.PRODUCERS.items():
            files = st.closure(name)[0]
            self.assertTrue(files, name)
            for spec in entry['entries']:
                self.assertIn(spec.split('::')[0], files, name)

    def test_a_handler_that_does_not_exist_fails(self):
        producers = copy.deepcopy(check.PRODUCERS)
        victim = 'verification/e0c-arms-report.json'
        producers[victim]['entries'] = ['tools/e0c_measure.py::no_such_handler']
        st = check.State(producers=producers)
        self.assertTrue(any(p.startswith(victim) and 'no_such_handler' in p for p in check.producer_problems(st)))
        self.assertTrue(any(p.startswith(victim) and 'no_such_handler' in p for p in check.coverage_problems(st)))

    def test_no_closure_has_an_unresolved_site(self):
        st = check.State()
        for name in check.PRODUCERS:
            self.assertEqual(st.closure(name)[2], [], name)


# ---- rule 2 ----------------------------------------------------------------------------------------------------------
class ProducerTests(unittest.TestCase):
    def test_the_real_tables_hold(self):
        self.assertEqual(check.producer_problems(check.State()), [])

    def test_the_audited_count_is_118(self):
        # 79 at D62b; W4 froze 3 (e1d-challenge, e1d-fidelity, d61c-compare) and added its 11 rule reports (87); W5 froze 4 of
        # W4's (speed, defects, census, regeneration) and added its 13 rule reports (96); W6 froze 4 of W5's (the same four) and
        # added its 12 rule reports (104); W9 added its capture report (105); W17 froze 5 of W6's (speed, defects, census,
        # regeneration, exclusions) and added its 11 rule reports (111); W18 froze 4 of W17's (speed, defects, regeneration,
        # scope) and added its 11 rule reports (audited once they are committed by the ruled job, as W6's were).
        st = check.State()
        self.assertEqual(len(st.audited()), 118)
        self.assertEqual(len(check.PRODUCERS), 118)

    def test_a_path_template_is_plausible_only_with_its_quoted_name(self):
        """W4: w4_measure builds its report paths as f'verification/w4-{k}-report.json' over NAMES, so neither profile nor
        stem occurs literally. The template must occur as that f-string and the report's name as a quoted literal."""
        victim = 'verification/w4-served-report.json'
        self.assertFalse(any(p.startswith(victim) for p in check.producer_problems(check.State())))
        wrong_producer = {**check.PRODUCERS[victim], 'entries': ['tools/d61_measure.py']}   # review C1: d61 has the path f-string too
        for bad in ({**check.PRODUCERS[victim], 'path_template': 'verification/w4x-{k}-report.json'},
                    {k: v for k, v in check.PRODUCERS[victim].items() if k != 'path_template'},
                    {**check.PRODUCERS[victim], 'profile_template': 'w4-{k}-2.0'}, wrong_producer):
            producers = {**check.PRODUCERS, victim: bad}
            problems = check.producer_problems(check.State(producers=producers))
            self.assertTrue(any(p.startswith(victim) and 'implausible' in p for p in problems), problems)

    def test_w4_tool_calls_no_gate_running_d61_function(self):
        """Review C2: `_W4_D61_GATE` cuts d61_measure -> the gate for W4's tool on the claim that it calls none of d61's
        gate-running functions; the from_blob pins only d61, so pin the claim on W4's side."""
        text = (check.ROOT / 'tools/w4_measure.py').read_text()
        used = set(check.re.findall(r'\bd61\.([A-Za-z_][A-Za-z_0-9]*)', text))
        self.assertTrue(used, 'W4 uses d61 helpers')
        self.assertFalse(used & {'ruled_c', 'rule_5_after', 'rule_5_before', 'rule_5_after_of', 'scope_c', 'speed_c'}, used)
        self.assertNotIn('getattr(d61', text)

    def test_dropping_an_entry_fails_naming_that_report(self):
        victim = 'verification/d46-window-census-report.json'
        producers = {k: v for k, v in check.PRODUCERS.items() if k != victim}
        problems = check.producer_problems(check.State(producers=producers))
        self.assertTrue(any(p.startswith(victim) and 'no PRODUCERS entry' in p for p in problems), problems)

    def test_a_changed_profile_in_a_copy_fails(self):
        """d54-generator-census is plausible only through its profile (its stem does not occur in its tool)."""
        victim = 'verification/d54-generator-census-report.json'
        st = check.State()
        real = st.report

        def report(name):
            got = real(name)
            return {**got, 'profile': 'not-the-d54-profile-1.0'} if name == victim else got

        self.assertFalse(any(p.startswith(victim) for p in check.producer_problems(st)))
        st.report = report
        problems = check.producer_problems(st)
        self.assertTrue(any(p.startswith(victim) and 'implausible' in p for p in problems), problems)

    def test_a_writer_without_the_needle_fails(self):
        # D62b: no real entry uses `writer` any more; plant the D62 shape (the verifier as entry) to keep the mechanism tested.
        victim = 'verification/source-record-catalogue-demo-report.json'
        producers = copy.deepcopy(check.PRODUCERS)
        producers[victim] = {'entries': ['patterns/verify_source_record_catalogue.py'], 'how': 'profile',
                             'writer': 'patterns/__init__.py'}
        problems = check.producer_problems(check.State(producers=producers))
        self.assertTrue(any(p.startswith(victim) and 'implausible' in p for p in problems), problems)
        producers[victim]['writer'] = 'patterns/source_record_catalogue.py'
        problems = check.producer_problems(check.State(producers=producers))
        self.assertFalse(any(p.startswith(victim) and 'implausible' in p for p in problems), 'the writer is what makes it plausible')
        self.assertFalse(any('writer' in e for e in check.PRODUCERS.values()), 'D62b: no real entry names a writer')

    def test_regenerated_agrees_with_producers(self):
        st = check.State()
        self.assertEqual(len(st.regenerated), 27)
        self.assertFalse([p for p in check.producer_problems(st) if 'REGENERATED' in p])
        producers = copy.deepcopy(check.PRODUCERS)
        producers['verification/e0c-arms-report.json']['entries'] = ['tools/e0c_measure.py::defects']
        problems = check.producer_problems(check.State(producers=producers))
        self.assertTrue(any('REGENERATED runs tools/e0c_measure.py arms' in p for p in problems), problems)
        producers = copy.deepcopy(check.PRODUCERS)
        producers['verification/e1c-arms-report.json']['entries'] = ['tools/e3_measure.py']
        problems = check.producer_problems(check.State(producers=producers))
        self.assertTrue(any('REGENERATED runs tools/e1_measure.py' in p for p in problems), problems)

    def test_an_entry_for_a_report_that_is_not_bound_is_stale(self):
        producers = {**check.PRODUCERS, 'verification/d61-regeneration-report.json': {'entries': ['tools/d61_measure.py'], 'how': 'x'}}
        problems = check.producer_problems(check.State(producers=producers))
        self.assertTrue(any(p.startswith('verification/d61-regeneration-report.json') and 'stale' in p for p in problems))

    def test_no_producer_is_exactly_the_manifest_and_the_ledger(self):
        self.assertEqual(set(check.NO_PRODUCER), {'verification/v26-release-manifest.json', check.LEDGER})
        problems = check.producer_problems(check.State(no_producer={**check.NO_PRODUCER, 'verification/e1c-arms-report.json': 'x'}))
        self.assertTrue(any(p.startswith('NO_PRODUCER is') for p in problems))


# ---- rule 3 ----------------------------------------------------------------------------------------------------------
class ExemptTests(unittest.TestCase):
    def test_the_six_exemptions_hold(self):
        self.assertEqual(len(check.EXEMPT), 6)
        self.assertEqual(check.exempt_problems(check.State()), [])

    def test_an_exemption_on_a_module_level_import_fails(self):
        st = check.State()
        src = 'tools/e1_evaluate.py'
        top = sorted(st.repo.py(src)['top']['top_imports'])[0]
        extra = {'producer': src, 'from': src, 'to': top, 'from_blob': st.repo.blob(src), 'reason': 'planted'}
        problems = check.exempt_problems(check.State(exempt=[*check.EXEMPT, extra]))
        self.assertIn(f'EXEMPT {src} -> {top} (producer {src}): a module-level import, which is never exemptable', problems)

    def test_an_exemption_on_an_edge_that_does_not_exist_fails(self):
        st = check.State()
        src = 'tools/e1_evaluate.py'
        self.assertIsNone(st.repo.edge_kind(src, 'reference_oracle.py'))
        extra = {'producer': src, 'from': src, 'to': 'reference_oracle.py', 'from_blob': st.repo.blob(src), 'reason': 'planted'}
        problems = check.exempt_problems(check.State(exempt=[*check.EXEMPT, extra]))
        self.assertIn(f'EXEMPT {src} -> reference_oracle.py (producer {src}): no such edge', problems)

    def test_an_exemption_with_a_wrong_from_blob_fails(self):
        exempt = copy.deepcopy(check.EXEMPT)
        exempt[4]['from_blob'] = '0' * 40
        problems = check.exempt_problems(check.State(exempt=exempt))
        self.assertEqual(len(problems), 1, problems)
        self.assertIn('from_blob 0000000000000000000000000000000000000000', problems[0])

    def test_an_exemption_not_reachable_from_its_producer_fails(self):
        exempt = copy.deepcopy(check.EXEMPT)
        exempt[0]['producer'] = 'tools/d52_measure.py'
        problems = check.exempt_problems(check.State(exempt=exempt))
        self.assertTrue(any('not reachable from its producer' in p for p in problems), problems)


# ---- rule 4 ----------------------------------------------------------------------------------------------------------
def mini_state(root, producers, **kw):
    """A State over a temporary tree with no real tables (NO_PRODUCER kept, since rule 2 requires it exactly)."""
    args = dict(root=root, producers=producers, no_producer=check.NO_PRODUCER, verified={}, exempt=[], pending={},
                pending_keys=frozenset(), regenerated={}, dynamic={})
    args.update(kw)
    return check.State(**args)


class CoverageTests(unittest.TestCase):
    D46 = 'verification/d46-window-census-report.json'

    def test_the_real_tree_is_covered(self):
        self.assertEqual(check.coverage_problems(check.State()), [])

    def test_planted_series_values_removed_from_d46_census_gives_exactly_one_problem(self):
        ledger = copy.deepcopy(check.load_ledger(check.ROOT))
        self.assertIn(self.D46, ledger)
        self.assertIn('patterns/series_values.py', ledger[self.D46]['artifacts'])
        del ledger[self.D46]['artifacts']['patterns/series_values.py']
        problems = check.coverage_problems(check.State(ledger=ledger))
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith(f'{self.D46}: patterns/series_values.py is in its producer\'s closure'))

    def test_a_producer_that_gains_a_function_level_import_fails(self):
        prod = '# grow-report\nimport helper\n'
        files = {'tools/prod.py': prod, 'tools/helper.py': 'X = 1\n'}
        files['verification/grow-report.json'] = json.dumps(
            {'profile': 'grow-report-1', 'artifacts': {'tools/prod.py': sha(prod), 'tools/helper.py': sha('X = 1\n')}})
        producers = {'verification/grow-report.json': {'entries': ['tools/prod.py']}}
        with tempfile.TemporaryDirectory() as folder:
            root = new_repo(folder, files)
            with patch.object(gate, 'ROOT', root):
                self.assertEqual(check.coverage_problems(mini_state(root, producers)), [])
                commit(root, 'grow', {'tools/extra.py': 'Y = 2\n'})
                (root / 'tools/prod.py').write_text(prod + 'def later():\n    import extra\n')
                problems = check.coverage_problems(mini_state(root, producers))
        self.assertEqual(len(problems), 1, problems)
        self.assertTrue(problems[0].startswith('verification/grow-report.json: tools/extra.py is in its producer\'s closure'))

    def test_a_pending_set_too_large_or_too_small_fails(self):
        """Planted on its own pending entry (D62a: the real CLOSURE_PENDING may be empty): a ledger-bound report is dropped
        from the ledger and made pending with its exact missing set, which passes; one file more or one fewer fails."""
        victim = 'verification/d46-window-census-report.json'
        ledger = {k: v for k, v in check.load_ledger(check.ROOT).items() if k != victim}
        probe = check.State(ledger=ledger, pending={})
        missing = sorted(probe.closure(victim)[0] - check.own_bound(probe.report(victim)))
        self.assertTrue(missing)
        exact = {victim: {'missing': missing, 'until': '2027-01-14', 'reason': 'planted'}}
        self.assertEqual([p for p in check.coverage_problems(check.State(ledger=ledger, pending=exact)) if p.startswith(victim)], [])
        large = copy.deepcopy(exact)
        large[victim]['missing'].append('demos/mockups/trajectory/not_there.js')
        problems = check.coverage_problems(check.State(ledger=ledger, pending=large))
        self.assertTrue(any(p.startswith(victim) and 'too large' in p for p in problems), problems)
        small = copy.deepcopy(exact)
        dropped = small[victim]['missing'].pop()
        problems = check.coverage_problems(check.State(ledger=ledger, pending=small))
        self.assertTrue(any(p.startswith(f'{victim}: {dropped}') and 'not in its CLOSURE_PENDING set' in p for p in problems),
                        problems)

    def test_a_pending_entry_with_nothing_missing_is_stale(self):
        victim = 'verification/d47-page-census-report.json'
        pending = {**check.CLOSURE_PENDING, victim: {'missing': ['x.py'], 'until': '2027-01-14', 'reason': 'planted'}}
        problems = check.coverage_problems(check.State(pending=pending))
        self.assertTrue(any(p.startswith(victim) and 'stale' in p for p in problems), problems)

    def test_reports_checked_equal_the_gates_bound_count_minus_no_producer(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            gate.main()
        gate_count = int(re.search(r'report provenance: (\d+) reports', out.getvalue()).group(1))
        st = check.State()
        check.coverage_problems(st)
        no_producer_bound = len(set(st.bound()) & set(check.NO_PRODUCER))
        self.assertEqual(st.stats['reports_checked'], gate_count - no_producer_bound)
        self.assertEqual(no_producer_bound, 2)


class PendingTests(unittest.TestCase):
    """Rule 4's burn-down, against a stub merge base in a temporary repository."""

    KEY = 'verification/a-report.json'

    def stub(self, pending, keys):
        return (f'D62_PENDING_KEYS = frozenset({sorted(keys)!r})\n'
                f'CLOSURE_PENDING = {pending!r}\n')

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.base_pending = {self.KEY: {'missing': ['a.py', 'b.py'], 'until': '2027-01-14', 'reason': 'r'}}
        self.root = new_repo(folder.name, {'README.md': 'x\n'})
        self.base = commit(self.root, 'base', {check.THIS: self.stub(self.base_pending, {self.KEY})})
        self.head = commit(self.root, 'branch', {'README.md': 'y\n'})

    def problems(self, pending, keys=None, today=datetime.date(2026, 12, 17), base=None):
        st = mini_state(self.root, {}, pending=pending, pending_keys=frozenset({self.KEY}) if keys is None else keys, today=today)
        return check.pending_problems(base or self.base, st)

    def test_the_base_entry_unchanged_or_shrunk_passes(self):
        self.assertEqual(self.problems(self.base_pending), [])
        self.assertEqual(self.problems({self.KEY: {**self.base_pending[self.KEY], 'missing': ['a.py']}}), [])
        self.assertEqual(self.problems({}), [])

    def test_until_in_the_past_fails(self):
        problems = self.problems(self.base_pending, today=datetime.date(2027, 1, 14))
        self.assertEqual(problems, [f'{self.KEY}: pending until 2027-01-14, which has passed (today 2027-01-14)'])
        problems = self.problems({self.KEY: {**self.base_pending[self.KEY], 'until': '2026-01-01'}})
        self.assertTrue(any('has passed' in p for p in problems), problems)

    def test_a_missing_until_fails(self):
        entry = {k: v for k, v in self.base_pending[self.KEY].items() if k != 'until'}
        self.assertTrue(any('without a valid `until`' in p for p in self.problems({self.KEY: entry})))

    def test_a_pending_set_grown_against_the_base_fails(self):
        grown = {self.KEY: {**self.base_pending[self.KEY], 'missing': ['a.py', 'b.py', 'c.py']}}
        self.assertEqual(self.problems(grown),
                         [f'{self.KEY}: its pending set gains c.py against the merge base {self.base[:12]} (it may only shrink)'])

    def test_an_until_later_than_the_bases_fails(self):
        later = {self.KEY: {**self.base_pending[self.KEY], 'until': '2027-01-20'}}
        self.assertTrue(any('later than the merge base' in p for p in self.problems(later)))

    def test_a_new_key_without_an_owner_ruling_fails(self):
        new = 'verification/b-report.json'
        pending = {**self.base_pending, new: {'missing': ['x.py'], 'until': '2027-01-14', 'reason': 'r'}}
        problems = self.problems(pending)
        self.assertEqual(problems, [f'{new}: a new pending key (not in D62_PENDING_KEYS) without owner_ruling {{commit, quote}}'])

    def test_a_new_key_whose_ruling_quote_is_not_in_the_commit_fails_and_with_it_passes(self):
        new = 'verification/b-report.json'
        ruling_commit = commit(self.root, 'Owner: b-report may stay pending until its rerun')
        absent = {**self.base_pending, new: {'missing': ['x.py'], 'until': '2027-01-14', 'reason': 'r',
                                             'owner_ruling': {'commit': ruling_commit, 'quote': 'b-report may be frozen'}}}
        self.assertEqual(self.problems(absent),
                         [f'{new}: its owner_ruling quote does not occur in the message of {ruling_commit[:12]}'])
        present = copy.deepcopy(absent)
        present[new]['owner_ruling']['quote'] = 'b-report may stay pending'
        self.assertEqual(self.problems(present), [])

    def test_a_new_key_admitted_by_a_ruling_may_be_pending_at_most_28_days_after_it(self):
        """The coordinator's clarification: the ruling commit is dated 2026-12-17 (fixed), so 2027-01-14 (+28 days) passes and
        2027-01-15 (+29) fails."""
        new = 'verification/b-report.json'
        ruling_commit = commit(self.root, 'Owner: b-report may stay pending until its rerun')
        ruled = {**self.base_pending, new: {'missing': ['x.py'], 'until': '2027-01-14', 'reason': 'r',
                                            'owner_ruling': {'commit': ruling_commit, 'quote': 'b-report may stay pending'}}}
        self.assertEqual(self.problems(ruled), [])
        ruled[new]['until'] = '2027-01-15'
        # today 2026-12-19, so the today + 28 bound (2027-01-16) holds and only the ruling's bound speaks (review F7, D62a)
        self.assertEqual(self.problems(ruled, today=datetime.date(2026, 12, 19)), [f'{new}: its `until` 2027-01-15 is more than 28 days after its owner ruling '
                                                f'({ruling_commit[:12]}, 2026-12-17)'])

    def test_a_key_re_entering_the_pending_map_may_be_pending_at_most_28_days(self):
        other = 'verification/b-report.json'
        base = commit(self.root, 'base with two keys', {check.THIS: self.stub(self.base_pending, {self.KEY, other})})
        keys = frozenset({self.KEY, other})
        today = datetime.date(2026, 12, 17)
        far = {**self.base_pending, other: {'missing': ['x.py'], 'until': str(today + datetime.timedelta(days=29)), 'reason': 'r'}}
        self.assertEqual(self.problems(far, keys=keys, today=today, base=base),
                         [f'{other}: a pending entry new against the merge base has `until` 2027-01-15, more than 28 days after '
                          f'today ({today})'])
        near = {**self.base_pending, other: {**far[other], 'until': str(today + datetime.timedelta(days=28))}}
        self.assertEqual(self.problems(near, keys=keys, today=today, base=base), [])

    def test_re_adding_d60_with_a_far_until_fails(self):
        d60 = 'verification/d60-stop-grouping-census-report.json'
        base = commit(self.root, 'base as main', {check.THIS: self.stub(check.CLOSURE_PENDING, check.D62_PENDING_KEYS)})
        pending = {**check.CLOSURE_PENDING, d60: {'missing': ['demos/mockups/trajectory/app.js'], 'until': '2099-12-31',
                                                  'reason': 'planted'}}
        problems = self.problems(pending, keys=check.D62_PENDING_KEYS, base=base)
        self.assertTrue(any(p.startswith(f'{d60}: a pending entry new against the merge base') for p in problems), problems)

    def test_d62_pending_keys_may_not_grow_against_the_base(self):
        problems = self.problems(self.base_pending, keys=frozenset({self.KEY, 'verification/b-report.json'}))
        self.assertTrue(any(p.startswith('D62_PENDING_KEYS grows') for p in problems), problems)

    def test_on_the_introducing_branch_the_literal_keys_are_the_allowed_ones(self):
        """The base has no check file: its pending map is empty, and the allowed keys are this file's D62_PENDING_KEYS."""
        first = run_git(self.root, 'rev-list', '--max-parents=0', 'HEAD')
        self.assertEqual(self.problems(self.base_pending, base=first), [])
        new = 'verification/b-report.json'
        pending = {**self.base_pending, new: {'missing': ['x.py'], 'until': '2027-01-14', 'reason': 'r'}}
        self.assertTrue(any(p.startswith(new) for p in self.problems(pending, base=first)))

    def test_the_real_tables_pass_on_the_introducing_branch_and_print_the_pending_line(self):
        """The real CLOSURE_PENDING, against a base without the check file."""
        first = run_git(self.root, 'rev-list', '--max-parents=0', 'HEAD')
        st = mini_state(self.root, {}, pending=check.CLOSURE_PENDING, pending_keys=check.D62_PENDING_KEYS,
                        today=datetime.date(2026, 12, 17))
        self.assertEqual(check.pending_problems(first, st), [])
        self.assertEqual(set(check.CLOSURE_PENDING) <= check.D62_PENDING_KEYS, True)
        self.assertEqual(len(check.D62_PENDING_KEYS), 23)
        # D62a: the map may be empty once every rerun is bound; then the line reads "earliest until -".
        self.assertRegex(check.pending_line(st), r'^closure pending: \d+ reports, \d+ files, earliest until (\d{4}-\d\d-\d\d|-)$')


# ---- rule 5 ----------------------------------------------------------------------------------------------------------
REPORT = 'verification/r-report.json'
PROD = '# r-report producer\nimport helper\nimport extra\n'


def report_text(prod=PROD, value=1):
    return json.dumps({'profile': 'r-report-1', 'value': value, 'artifacts': {'tools/prod.py': sha(prod)}}, indent=1)


def entry(root, p, evidence, files=('tools/extra.py', 'tools/helper.py')):
    """A ledger entry as `tools/bind_closure.py` writes it."""
    artifacts = {REPORT: hashlib.sha256((root / REPORT).read_bytes()).hexdigest()}
    blobs = {}
    for f in files:
        artifacts[f] = hashlib.sha256((root / f).read_bytes()).hexdigest()
        blobs[f] = run_git(root, 'rev-parse', f'{p}:{f}')
    return {'producer': 'tools/prod.py', 'producing_commit': p, 'evidence': evidence, 'artifacts': artifacts,
            'blobs_at_producing_commit': blobs}


class LedgerTests(unittest.TestCase):
    """Rule 5: ten temporary-repository tests, each failing for its own named reason, and one positive test per evidence."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = new_repo(folder.name, {'README.md': 'start\n'})
        self.p = commit(self.root, 'D99: the r report', {'tools/prod.py': PROD, 'tools/helper.py': 'H = 1\n',
                                                          'tools/extra.py': 'E = 1\n', REPORT: report_text()})
        self.after = commit(self.root, 'docs', {'README.md': 'later\n'})
        patcher = patch.object(gate, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

    def problems(self, ledger):
        return check.ledger_problems(mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}}, ledger=ledger))

    def assertFailsWith(self, ledger, fragment):
        problems = self.problems(ledger)
        self.assertTrue(any(fragment in p for p in problems), f'expected {fragment!r} in {problems}')

    def test_content_rule_passes(self):
        self.assertEqual(self.problems({REPORT: entry(self.root, self.p, {'kind': 'content_rule'})}), [])

    def test_1_a_file_touched_in_p_head_fails_even_when_changed_back(self):
        commit(self.root, 'touch', {'tools/helper.py': 'H = 2\n'})
        commit(self.root, 'untouch', {'tools/helper.py': 'H = 1\n'})
        self.assertFailsWith({REPORT: entry(self.root, self.p, {'kind': 'content_rule'})},
                             'tools/helper.py is touched by a commit in P..HEAD')

    def test_2_a_file_absent_at_p_fails(self):
        commit(self.root, 'late helper', {'tools/late.py': 'L = 1\n', 'tools/helper.py': 'H = 1\nimport late\n'})
        ledger = {REPORT: entry(self.root, self.p, {'kind': 'content_rule'}, files=('tools/extra.py', 'tools/helper.py'))}
        ledger[REPORT]['artifacts']['tools/late.py'] = hashlib.sha256(b'L = 1\n').hexdigest()
        ledger[REPORT]['blobs_at_producing_commit']['tools/late.py'] = run_git(self.root, 'rev-parse', 'HEAD:tools/late.py')
        self.assertFailsWith(ledger, 'tools/late.py does not exist at P')

    def test_3_p_not_an_ancestor_fails(self):
        """A squash: main is rebuilt as one commit with the branch's tree, so P is no longer in its history."""
        ledger = {REPORT: entry(self.root, self.p, {'kind': 'content_rule'})}
        tree = run_git(self.root, 'rev-parse', 'HEAD^{tree}')
        first = run_git(self.root, 'rev-list', '--max-parents=0', 'HEAD')
        squash = subprocess.run(['git', 'commit-tree', tree, '-p', first, '-m', 'squashed'], cwd=self.root, capture_output=True,
                                text=True, check=True, env={**os.environ, **GIT_ENV}).stdout.strip()
        run_git(self.root, 'reset', '-q', '--hard', squash)
        self.assertFailsWith(ledger, 'is not an ancestor of HEAD')

    def test_4_the_report_rewritten_after_binding_fails(self):
        ledger = {REPORT: entry(self.root, self.p, {'kind': 'content_rule'})}
        (self.root / REPORT).write_text(report_text(value=2))
        self.assertFailsWith(ledger, 'rewritten after binding')

    def test_5_a_wrong_content_rule_p_fails(self):
        p2 = commit(self.root, 'rerun with a new value', {REPORT: report_text(value=2)})
        self.assertEqual(check.content_rule(self.root, REPORT), p2)
        self.assertFailsWith({REPORT: entry(self.root, self.p, {'kind': 'content_rule'})},
                             f'content_rule gives P {p2[:12]}, not {self.p[:12]}')

    def test_stated_passes(self):
        stated = commit(self.root, f'D99b: record. The ruled job at {self.after[:7]} wrote it', {REPORT: report_text() + '\n'})
        ledger = {REPORT: entry(self.root, self.after, {'kind': 'stated', 'commit': stated,
                                                        'quote': f'The ruled job at {self.after[:7]}'})}
        self.assertEqual(self.problems(ledger), [])

    def test_6_a_stated_commit_that_does_not_change_the_report_fails(self):
        stated = commit(self.root, f'The ruled job at {self.after[:7]}', {'README.md': 'more\n'})
        ledger = {REPORT: entry(self.root, self.after, {'kind': 'stated', 'commit': stated,
                                                        'quote': f'The ruled job at {self.after[:7]}'})}
        self.assertFailsWith(ledger, 'does not change the report')

    def test_7_a_quote_missing_from_the_stated_commit_fails(self):
        stated = commit(self.root, 'D99b: record', {REPORT: report_text() + '\n'})
        ledger = {REPORT: entry(self.root, self.after, {'kind': 'stated', 'commit': stated,
                                                        'quote': f'The ruled job at {self.after[:7]}'})}
        self.assertFailsWith(ledger, 'the stated quote does not occur in the message')

    def test_8_a_witness_mismatch_fails(self):
        """The report as recorded at P binds a digest of tools/prod.py that is not the file at P (an uncommitted edit)."""
        bad = json.dumps({'profile': 'r-report-1', 'value': 1, 'artifacts': {'tools/prod.py': sha(PROD + '# edited\n')}}, indent=1)
        p2 = commit(self.root, 'a run on an edited tree', {REPORT: bad})
        self.assertFailsWith({REPORT: entry(self.root, p2, {'kind': 'content_rule'})}, 'witness mismatch: tools/prod.py')

    def test_rerun_passes(self):
        ledger = {'rule': check.LEDGER_RULE, 'reports': {REPORT: entry(self.root, self.after, {'kind': 'rerun'})}}
        commit(self.root, 'bind the rerun', {check.LEDGER: json.dumps(ledger, indent=1)})
        self.assertEqual(check.ledger_problems(mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}})), [])

    def test_9_a_rerun_p_that_is_not_the_first_parent_of_the_introducing_commit_fails(self):
        ledger = {'rule': check.LEDGER_RULE, 'reports': {REPORT: entry(self.root, self.p, {'kind': 'rerun'})}}
        introducing = commit(self.root, 'bind the rerun', {check.LEDGER: json.dumps(ledger, indent=1)})
        problems = check.ledger_problems(mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}}))
        self.assertTrue(any(f'no commit in P..HEAD with first parent P {self.p[:12]} introduces this entry' in p
                            for p in problems), problems)
        self.assertNotIn(introducing, ' '.join(problems))

    def test_10_a_shallow_clone_exits_2_with_history_required(self):
        with tempfile.TemporaryDirectory() as folder:
            clone = pathlib.Path(folder) / 'shallow'
            subprocess.run(['git', 'clone', '-q', '--depth', '1', f'file://{self.root}', str(clone)], check=True,
                           capture_output=True)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = check.main([], root=clone)
        self.assertEqual(code, 2)
        self.assertIn(check.HISTORY_REQUIRED, out.getvalue())
        self.assertNotIn('report closure:', out.getvalue(), 'no verdict line')

    def test_an_entry_that_is_partly_redundant_or_partly_short_fails(self):
        short = {REPORT: entry(self.root, self.p, {'kind': 'content_rule'}, files=('tools/helper.py',))}
        self.assertFailsWith(short, 'does not bind tools/extra.py')
        redundant = {REPORT: entry(self.root, self.p, {'kind': 'content_rule'},
                                   files=('tools/extra.py', 'tools/helper.py', 'README.md'))}
        self.assertFailsWith(redundant, 'binds README.md, which is not required')


class SecondRerunTests(unittest.TestCase):
    """A report can be rebound by a later rerun: `introducing_commit` is the commit that wrote its current entry (review F6,
    D62a)."""

    prods = {REPORT: {'entries': ['tools/prod.py']}}

    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.root = new_repo(folder.name, {'README.md': 'start\n'})
        self.p = commit(self.root, 'D99: the r report', {'tools/prod.py': PROD, 'tools/helper.py': 'H = 1\n',
                                                          'tools/extra.py': 'E = 1\n', REPORT: report_text()})
        p = patch.object(gate, 'ROOT', self.root); p.start(); self.addCleanup(p.stop)
        self.said = []
    def bind(self, ev):
        self.said.clear()
        return bind_closure.bind(REPORT, ev, st=mini_state(self.root, self.prods), out=self.said.append)
    def problems(self):
        return check.ledger_problems(mini_state(self.root, self.prods))
    def first_binding(self):
        r1 = commit(self.root, 'rerun 1', {REPORT: report_text(value=3)})
        self.assertEqual(self.bind(f'rerun:{r1}'), 0, self.said)
        return r1, commit(self.root, 'bind rerun 1')

    def test_a_second_rerun_binds_and_holds(self):
        self.first_binding()
        commit(self.root, 'shared module changes', {'tools/helper.py': 'H = 2\n'})
        self.assertTrue(self.problems())                      # stale, correctly
        r2 = commit(self.root, 'rerun 2', {REPORT: report_text(value=4)})
        self.assertEqual(self.bind(f'rerun:{r2}'), 0, self.said)
        commit(self.root, 'bind rerun 2')
        self.assertEqual(self.problems(), [])

    def test_a_later_unrelated_ledger_change_listing_the_report_does_not_move_it(self):
        self.first_binding()
        led = json.loads((self.root / check.LEDGER).read_text())
        led['reports']['verification/other.json'] = {'artifacts': {REPORT: 'x'}}   # another entry naming the report
        commit(self.root, 'other binding', {check.LEDGER: json.dumps(led, indent=1)})
        st = mini_state(self.root, self.prods, ledger={REPORT: led['reports'][REPORT]})
        self.assertEqual(check.ledger_problems(st), [])

    def test_merged_with_a_merge_commit_over_a_concurrent_ledger_change(self):
        base = run_git(self.root, 'rev-parse', 'HEAD')
        run_git(self.root, 'checkout', '-q', '-b', 'feature')
        self.first_binding()
        run_git(self.root, 'checkout', '-q', 'main')
        commit(self.root, 'concurrent', {'README.md': 'main moved\n'})
        run_git(self.root, 'merge', '-q', '--no-ff', '--no-edit', 'feature')
        self.assertEqual(self.problems(), [])

    def test_entry_committed_together_with_the_report_is_refused(self):
        after = commit(self.root, 'docs', {'README.md': 'later\n'})
        (self.root / REPORT).write_text(report_text(value=5))
        led = {'rule': check.LEDGER_RULE, 'reports': {REPORT: entry(self.root, after, {'kind': 'rerun'})}}
        commit(self.root, 'report and entry together', {check.LEDGER: json.dumps(led, indent=1)})
        self.assertTrue(any('is not the report at P' in p for p in self.problems()), self.problems())

    def test_an_entry_edited_after_its_introducing_commit_is_refused(self):
        self.first_binding()
        led = json.loads((self.root / check.LEDGER).read_text())
        led['reports'][REPORT]['producing_commit'] = self.p
        commit(self.root, 'repoint by hand', {check.LEDGER: json.dumps(led, indent=1)})
        self.assertTrue(self.problems())


class AmendmentTests(unittest.TestCase):
    """D62b rule 2: a later commit may amend a rerun entry's bound files (a closure-rule or PRODUCERS change), keeping its P,
    evidence and report digest; every file it binds is still proved at P, so a file that changed after the run never binds."""

    prods = {REPORT: {'entries': ['tools/prod.py']}}
    grown = {REPORT: {'entries': ['tools/prod.py', 'tools/more.py']}}
    cut = [{'from': 'tools/prod.py', 'to': 'tools/extra.py', 'producer': '*', 'why': 'planted'}]

    def setUp(self):
        folder = tempfile.TemporaryDirectory(); self.addCleanup(folder.cleanup)
        self.root = new_repo(folder.name, {'README.md': 'start\n'})
        self.p = commit(self.root, 'D99: the r report', {'tools/prod.py': PROD, 'tools/helper.py': 'H = 1\n',
                                                          'tools/extra.py': 'E = 1\n', 'tools/more.py': 'M = 1\n',
                                                          REPORT: report_text()})
        p = patch.object(gate, 'ROOT', self.root); p.start(); self.addCleanup(p.stop)
        self.said = []
        self.r1 = commit(self.root, 'rerun 1', {REPORT: report_text(value=3)})
        self.assertEqual(self.bind(f'rerun:{self.r1}'), 0, self.said)
        self.x = commit(self.root, 'bind rerun 1')

    def st(self, producers=None, **kw):
        return mini_state(self.root, producers or self.prods, **kw)

    def bind(self, ev, **kw):
        self.said.clear()
        return bind_closure.bind(REPORT, ev, st=self.st(**kw), out=self.said.append)

    def problems(self, **kw):
        return check.ledger_problems(self.st(**kw))

    def bound(self):
        return set(json.loads((self.root / check.LEDGER).read_text())['reports'][REPORT]['artifacts']) - {REPORT}

    def test_b1_an_amendment_that_drops_a_file_passes(self):
        commit(self.root, 'docs', {'README.md': 'later\n'})
        self.assertEqual(self.bind(f'rerun:{self.r1}', exempt=self.cut), 0, self.said)
        commit(self.root, 'amend: extra.py cut')
        self.assertEqual(self.bound(), {'tools/helper.py'})
        self.assertEqual(self.problems(exempt=self.cut), [])

    def test_b2_an_amendment_that_adds_a_file_untouched_since_p_passes(self):
        commit(self.root, 'docs', {'README.md': 'later\n'})
        self.assertEqual(self.bind(f'rerun:{self.r1}', producers=self.grown), 0, self.said)
        commit(self.root, 'amend: more.py bound')
        self.assertEqual(self.bound(), {'tools/extra.py', 'tools/helper.py', 'tools/more.py'})
        self.assertEqual(self.problems(producers=self.grown), [])

    def test_b3_an_amendment_that_adds_a_file_touched_after_p_fails(self):
        commit(self.root, 'more.py changes after the run', {'tools/more.py': 'M = 2\n'})
        self.assertEqual(self.bind(f'rerun:{self.r1}', producers=self.grown), 1)
        self.assertTrue(any('tools/more.py is touched by a commit in P..HEAD' in s for s in self.said), self.said)
        led = json.loads((self.root / check.LEDGER).read_text())           # the same entry written by hand
        led['reports'][REPORT] = entry(self.root, self.r1, {'kind': 'rerun'},
                                       files=('tools/extra.py', 'tools/helper.py', 'tools/more.py'))
        led['reports'][REPORT]['producer'] = 'tools/prod.py tools/more.py'
        led['reports'][REPORT]['blobs_at_producing_commit']['tools/more.py'] = run_git(self.root, 'rev-parse', 'HEAD:tools/more.py')
        commit(self.root, 'amend by hand', {check.LEDGER: json.dumps(led, indent=1)})
        problems = self.problems(producers=self.grown)
        self.assertTrue(any('tools/more.py is touched by a commit in P..HEAD' in p for p in problems), problems)

    def test_b4_an_amendment_with_a_changed_report_digest_fails(self):
        commit(self.root, 'report rewritten after the run', {REPORT: report_text(value=9)})
        self.assertEqual(self.bind(f'rerun:{self.r1}', exempt=self.cut), 1, self.said)
        led = json.loads((self.root / check.LEDGER).read_text())
        led['reports'][REPORT] = entry(self.root, self.r1, {'kind': 'rerun'}, files=('tools/helper.py',))
        commit(self.root, 'amend by hand', {check.LEDGER: json.dumps(led, indent=1)})
        problems = self.problems(exempt=self.cut)
        self.assertTrue(any('introduces this entry' in p for p in problems), problems)

    def test_b5_an_amendment_naming_another_p_fails(self):
        """The amendment keeps X's report digest but names P0 (the original run), so no commit with first parent P0 wrote
        that run. (An entry committed directly on top of a P is D62a's ordinary rerun binding, not an amendment.)"""
        commit(self.root, 'docs', {'README.md': 'later\n'})
        self.assertEqual(self.bind(f'rerun:{self.p}', exempt=self.cut), 1)
        led = json.loads((self.root / check.LEDGER).read_text())
        led['reports'][REPORT] = entry(self.root, self.p, {'kind': 'rerun'}, files=('tools/helper.py',))
        commit(self.root, 'amend by hand to another P', {check.LEDGER: json.dumps(led, indent=1)})
        problems = self.problems(exempt=self.cut)
        self.assertTrue(any(f'no commit in P..HEAD with first parent P {self.p[:12]} introduces this entry' in p
                            for p in problems), problems)

    def test_b6_a_forged_rerun_entry_with_no_introducing_commit_fails(self):
        led = json.loads((self.root / check.LEDGER).read_text())
        other = 'verification/other.json'
        led['reports'] = {other: led['reports'][REPORT]}                    # X holds only another report's entry
        q = commit(self.root, 'a commit whose ledger lacks the report', {'README.md': 'q\n'})
        commit(self.root, 'ledger without it', {check.LEDGER: json.dumps(led, indent=1)})
        (self.root / REPORT).write_text(report_text(value=3))
        forged = {'rule': check.LEDGER_RULE, 'reports': {REPORT: entry(self.root, q, {'kind': 'rerun'})}}
        commit(self.root, 'forged', {check.LEDGER: json.dumps(forged, indent=1)})
        problems = self.problems()
        self.assertTrue(any(f'first parent P {q[:12]} introduces this entry' in p for p in problems), problems)

    def test_b8_a_file_changed_only_by_a_merge_commits_own_resolution_fails(self):
        """`git log --name-only` shows no diff for a merge, so `touched` misses a file a merge's resolution rewrote (review
        finding 1). A hand-written amendment pairing P's blob with today's digest must still fail, on HEAD's blob."""
        run_git(self.root, 'checkout', '-q', '-b', 'side')
        commit(self.root, 'side', {'README.md': 'side\n'})
        run_git(self.root, 'checkout', '-q', 'main')
        commit(self.root, 'main', {'tools/unrelated.txt': 'u\n'})
        run_git(self.root, 'merge', '-q', '--no-ff', '--no-commit', 'side')
        (self.root / 'tools/more.py').write_text('CHANGED = 2\n')
        run_git(self.root, 'add', 'tools/more.py')
        run_git(self.root, 'commit', '-q', '-m', 'evil merge')
        self.assertNotIn('tools/more.py', run_git(self.root, 'log', '--name-only', '--format=', f'{self.r1}..HEAD').split())
        self.assertEqual(self.bind(f'rerun:{self.r1}', producers=self.grown), 1)
        led = json.loads((self.root / check.LEDGER).read_text())
        e = entry(self.root, self.r1, {'kind': 'rerun'}, files=('tools/extra.py', 'tools/helper.py', 'tools/more.py'))
        e['producer'] = 'tools/prod.py tools/more.py'
        led['reports'][REPORT] = e                      # digest of today's file (the gate agrees), blob of P's
        commit(self.root, 'amend by hand', {check.LEDGER: json.dumps(led, indent=1)})
        problems = self.problems(producers=self.grown)
        self.assertTrue(any('tools/more.py at HEAD is not its blob at P' in p for p in problems), problems)
        self.assertTrue(any("tools/more.py's recorded digest is not the digest of its content at P" in p for p in problems),
                        problems)

    def test_b9_a_recorded_digest_that_is_not_the_content_at_p_fails(self):
        """The file is unchanged at HEAD, but the entry pairs P's blob with another digest."""
        led = json.loads((self.root / check.LEDGER).read_text())
        led['reports'][REPORT]['artifacts']['tools/helper.py'] = sha('H = 99\n')
        commit(self.root, 'digest edited by hand', {check.LEDGER: json.dumps(led, indent=1)})
        problems = self.problems()
        self.assertTrue(any("tools/helper.py's recorded digest is not the digest of its content at P" in p for p in problems),
                        problems)

    def test_b7_same_run_compares_p_evidence_and_report_digest_only(self):
        e = json.loads((self.root / check.LEDGER).read_text())['reports'][REPORT]
        amended = dict(e, artifacts={REPORT: e['artifacts'][REPORT]}, blobs_at_producing_commit={})
        self.assertTrue(check.same_run(e, amended, REPORT))
        for key, value in (('producing_commit', self.p), ('evidence', {'kind': 'content_rule'})):
            self.assertFalse(check.same_run(e, dict(e, **{key: value}), REPORT), key)
        self.assertFalse(check.same_run(e, dict(e, artifacts={REPORT: '0' * 64}), REPORT))
        self.assertFalse(check.same_run({'producing_commit': e['producing_commit'], 'evidence': e['evidence']},
                                        dict(e, artifacts={}), REPORT), 'two missing digests are not the same run')


class BindTests(unittest.TestCase):
    """`tools/bind_closure.py` writes an entry only when every rule 5 check passes, one positive case per evidence kind."""

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = new_repo(folder.name, {'README.md': 'start\n'})
        self.p = commit(self.root, 'D99: the r report', {'tools/prod.py': PROD, 'tools/helper.py': 'H = 1\n',
                                                          'tools/extra.py': 'E = 1\n', REPORT: report_text()})
        patcher = patch.object(gate, 'ROOT', self.root)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.said = []

    def bind(self, evidence):
        st = mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}})
        return bind_closure.bind(REPORT, evidence, st=st, out=self.said.append)

    def ledger(self):
        return check.load_ledger(self.root)

    def test_content_rule_binds_the_missing_files_at_p(self):
        commit(self.root, 'docs', {'README.md': 'later\n'})
        self.assertEqual(self.bind('content_rule'), 0, self.said)
        got = self.ledger()[REPORT]
        self.assertEqual(got['producing_commit'], self.p)
        self.assertEqual(set(got['artifacts']), {REPORT, 'tools/helper.py', 'tools/extra.py'})
        self.assertEqual(got['evidence'], {'kind': 'content_rule'})
        self.assertEqual(check.ledger_problems(mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}})), [])

    def test_stated_binds_and_a_bad_quote_is_refused(self):
        after = commit(self.root, 'docs', {'README.md': 'later\n'})
        stated = commit(self.root, f'D99b. The ruled job at {after[:7]} wrote it', {REPORT: report_text() + '\n'})
        self.assertEqual(self.bind(f'stated:{stated[:7]}:"The ruled job at {after[:7]}"'), 0, self.said)
        self.assertEqual(self.ledger()[REPORT]['evidence'], {'kind': 'stated', 'commit': stated,
                                                             'quote': f'The ruled job at {after[:7]}'})
        (self.root / check.LEDGER).unlink()
        self.assertEqual(self.bind(f'stated:{stated[:7]}:"The ruled job at 0000000"'), 1)
        self.assertFalse((self.root / check.LEDGER).exists(), 'a refusal writes nothing')

    def test_rerun_on_head_binds_and_elsewhere_is_refused_with_the_order_to_follow(self):
        rerun = commit(self.root, 'rerun the r report', {REPORT: report_text(value=3)})
        self.assertEqual(self.bind(f'rerun:{self.p}'), 1)
        self.assertTrue(any('commit the rerun report first, then bind' in line for line in self.said), self.said)
        self.assertEqual(self.bind(f'rerun:{rerun}'), 0, self.said)
        commit(self.root, 'bind the rerun')
        self.assertEqual(check.ledger_problems(mini_state(self.root, {REPORT: {'entries': ['tools/prod.py']}})), [])

    def test_a_file_touched_since_p_is_refused(self):
        commit(self.root, 'touch', {'tools/helper.py': 'H = 2\n'})
        self.assertEqual(self.bind('content_rule'), 1)
        self.assertTrue(any('tools/helper.py is touched by a commit in P..HEAD' in line for line in self.said), self.said)


# ---- rule 6 ----------------------------------------------------------------------------------------------------------
class GateReadsTheLedgerTests(unittest.TestCase):
    def test_planted_a_one_byte_change_to_series_values_makes_the_gate_name_the_ledger(self):
        """D61b's instance closed: in a temporary copy of the tree (the tracked files, as they are in the working tree), a
        one-byte change to patterns/series_values.py makes the gate name verification/closure-bindings.json and that file."""
        tracked = subprocess.run(['git', 'ls-files', '-z'], cwd=check.ROOT, capture_output=True, text=True,
                                 check=True).stdout.split('\0')
        self.assertIn(check.LEDGER, tracked)
        with tempfile.TemporaryDirectory() as folder:
            root = pathlib.Path(folder)
            for path in filter(None, tracked):
                source = check.ROOT / path
                if source.is_file():
                    (root / path).parent.mkdir(parents=True, exist_ok=True)
                    (root / path).write_bytes(source.read_bytes())
            run_git(root, 'init', '-q')
            run_git(root, 'add', '-A')
            victim = root / 'patterns/series_values.py'
            victim.write_bytes(victim.read_bytes() + b' ')
            out = io.StringIO()
            with patch.object(gate, 'ROOT', root), contextlib.redirect_stdout(out):
                code = gate.main()
        self.assertEqual(code, 1)
        self.assertIn(f'::error::{check.LEDGER}: patterns/series_values.py no longer matches its recorded digest', out.getvalue())


# ---- rule 7 ----------------------------------------------------------------------------------------------------------
class CiTests(unittest.TestCase):
    def contracts(self):
        return (check.ROOT / check.CONTRACTS).read_text()

    def test_the_real_workflows_hold(self):
        self.assertEqual(check.ci_problems(check.State()), [])

    JOURNEY = 'verification/research-prototype-journey.json'
    RESEARCH = '.github/workflows/research-prototype.yml'

    def journey_problems(self, workflow_text=None, producer_text=None):
        workflows = {self.RESEARCH: workflow_text} if workflow_text is not None else None
        files = {'app/test_server.py': producer_text} if producer_text is not None else None
        return [p for p in check.ci_problems(check.State(), workflows=workflows, files=files) if p.startswith(self.JOURNEY)]

    def test_the_journey_step_discovers_its_producer_which_compares_the_whole_report(self):
        """The coordinator's amendment to rule 7: the journey's step is a discover with -s app -p 'test_*.py', and
        app/test_server.py compares the rebuilt report with the committed one."""
        self.assertEqual(self.journey_problems(), [])
        self.assertTrue(check._discovers("python -m unittest discover -s app -p 'test_*.py'", 'app/test_server.py'))
        self.assertFalse(check._discovers('python -m unittest discover -s app', 'app/test_server.py'))

    def test_the_journey_step_with_another_start_directory_fails(self):
        text = (check.ROOT / self.RESEARCH).read_text()
        self.assertIn("discover -s app -p 'test_*.py'", text)
        problems = self.journey_problems(text.replace("discover -s app -p 'test_*.py'", "discover -s tools -p 'test_*.py'"))
        self.assertTrue(any('does not discover its producer' in p for p in problems), problems)

    def test_the_journey_step_with_a_pattern_that_misses_the_producer_fails(self):
        text = (check.ROOT / self.RESEARCH).read_text()
        problems = self.journey_problems(text.replace("discover -s app -p 'test_*.py'", "discover -s app -p 'test_ui*.py'"))
        self.assertTrue(any('does not discover its producer' in p for p in problems), problems)

    def test_a_journey_producer_that_stops_comparing_the_report_fails(self):
        text = (check.ROOT / 'app/test_server.py').read_text()
        self.assertIn(self.JOURNEY, text)
        problems = self.journey_problems(producer_text=text.replace(self.JOURNEY, 'verification/other.json'))
        self.assertEqual(problems, [f'{self.JOURNEY}: its producer app/test_server.py does not name the report, so it does not '
                                    'compare it'])

    def test_renaming_a_verified_step_fails(self):
        for workflow, step in {(w['workflow'], w['step']) for w in check.VERIFIED_BY_CI.values()}:
            with self.subTest(step=step):
                text = (check.ROOT / workflow).read_text()
                self.assertEqual(text.count(step), 1)
                renamed = text.replace(step, f'{step} (renamed)')
                problems = check.ci_problems(check.State(), workflows={workflow: renamed})
                self.assertTrue(any(f'step "{step}"' in p and 'does not exist' in p for p in problems), problems)

    def test_dropping_fetch_depth_from_the_profile_job_fails(self):
        text = self.contracts()
        self.assertIn('fetch-depth: 0', text)
        dropped = re.sub(r'\n +fetch-depth: 0 *(?=\n)', '', text, count=1)
        self.assertNotIn('fetch-depth: 0', dropped)
        problems = check.ci_problems(check.State(), workflows={check.CONTRACTS: dropped})
        self.assertIn(f'{check.CONTRACTS}: job profile\'s actions/checkout lacks fetch-depth: 0 (the check needs history)', problems)

    def test_the_workflow_parser_reads_steps(self):
        text = ('name: x\non:\n  push:\n    branches: [main]\njobs:\n  a-job:\n    runs-on: ubuntu-latest\n    steps:\n'
                '      - uses: actions/checkout@v4\n        with:\n          fetch-depth: 0\n'
                '      - name: One\n        run: python one.py  # trailing\n'
                '      - name: "Two: quoted"\n        run: |\n          first\n\n          second\n'
                '  b:\n    steps:\n    - name: Three\n      run: three\n')
        jobs = check.parse_workflow(text)['jobs']
        steps = jobs['a-job']['steps']
        self.assertEqual(steps[0], {'uses': 'actions/checkout@v4', 'with': {'fetch-depth': '0'}})
        self.assertEqual(steps[1], {'name': 'One', 'run': 'python one.py'})
        self.assertEqual(steps[2], {'name': 'Two: quoted', 'run': 'first\n\nsecond'})
        self.assertEqual(jobs['b']['steps'], [{'name': 'Three', 'run': 'three'}])


if __name__ == '__main__':
    unittest.main()
