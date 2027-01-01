"""D62: the repository code a producing tool loads, found statically (its closure).

`tools/check_report_closure.py` requires every bound report to bind its producer's closure, through its own artifact maps or
its entry in `verification/closure-bindings.json`. This module computes the closure; it never edits anything.

A producer is given as entry specs. A spec is a repository path (the whole file is the entry) or `path::handler`: a Python tool
entered through one subcommand handler, which reaches
- the file's module-level code outside `if __name__ == '__main__':`;
- the functions that code calls at import;
- what the handler reaches inside that file through Name references (calls or not), module-level assignments (a
  `COMMANDS = {...}` dispatch dict), classes (all their methods), and attribute names that are methods of a class in the file.
Every other file is taken whole: a per-subcommand entry cuts only inside its own tool.

Edges per file:
  import  Python import statements anywhere (module-level ones flagged), relative imports, `import_module('<literal>')`,
          `spec_from_file_location(_, <literal path or module constant>)`, `[..., '-m', 'mod']` in a call, `import X` inside
          string constants run with `python -c`; JS `require('./...')`.
  run     Python: a repository path literal, or a module-level constant holding one, in the arguments of a call that runs a
          file (subprocess-like names). JS: any string literal naming a tracked .js/.cjs/.mjs file (D62 review F1: page code
          reached through wrappers such as `read('app')` over a `FILES` object), and .py or data literals only inside a
          run/exec/spawn call (otherwise `d49_flip.cjs`'s `git diff` path list would pull in `store_trajectory.py`).
  read    a non-code repository file read through a literal. Advisory: reported, never required.

The closure follows import and run edges to code files, minus `EXEMPT` edges (`tools/check_report_closure.py`, each tied to
its from-file's git blob). A non-literal load (`import_module(name)`, `spec_from_file_location(_, computed)`) is resolved by
`DYNAMIC` (file:line -> targets) or reported as unresolved, which fails the check.

What it silently skips (D62 rule 1): libraries and node builtins; paths built at run time; Python embedded in JS strings
(`d46_windows.cjs`, `d47_page.cjs`, both importing `generate`, which both bind); data reads (advisory); reads at a ref
(`git show BASE:path`); and tree-state observations (`git diff --name-only BASE` scope checks, the gate's own output). The
closure over-approximates function-level reach; it under-approximates only through `EXEMPT` and those classes.

CLI (for inspection): `python tools/report_closure.py SPEC [SPEC ...]` prints the closure of one producer as JSON.
"""
import ast
import hashlib
import json
import pathlib
import re
import subprocess
import sys

ROOT = pathlib.Path(__file__).resolve().parents[1]

CODE_SUFFIXES = {'.py', '.js', '.cjs', '.mjs'}
JS_SUFFIXES = {'.js', '.cjs', '.mjs'}
SEARCH_ROOTS = ['', 'tools', 'demos/mockups', 'demos/mockups/synthetic', 'demos/presentation', 'patterns']
RUN_PY = re.compile(r'^(run|check_output|check_call|call|Popen|run_path|run_module|spawn\w*|exec\w*|node\w*|python\w*|_?run_\w+|\w*_run)$')
READ_CALLS = ('read_bytes', 'read_text', 'open')
READ_STATEMENTS = (ast.Assign, ast.AugAssign, ast.AnnAssign, ast.Expr, ast.Return)
RUN_JS = re.compile(r'\b(execFileSync|execSync|spawnSync|spawn|execFile|run|runPy|python|node)\s*\(')
EMBED_IMPORT = re.compile(r'(?:^|[;\n]\s*|\bsys\.path[^\n;]*;\s*)(?:from\s+([\w.]+)\s+import|import\s+([\w., ]+))')
JS_REQUIRE = re.compile(r"""require\(\s*(['"])([^'"]+)\1\s*\)""")
JS_STRING = re.compile(r"""(['"`])((?:(?!\1)[^\\\n]|\\.){1,200})\1""")

# Non-literal load sites, each resolved by hand (file:line -> the repository files it loads), with its reason. A site that is
# neither literal nor listed here is unresolved, and the check fails on it.
DYNAMIC = {
    # The counted modules are the request path's own `patterns/` modules, already in the closure through `store_conditions`,
    # and chosen at run time by `git diff` (a tree-state observation).
    'tools/benchmark_count_requests.py:407': [],
    'tools/benchmark_count_requests.py:423': [],
    # A read at a ref: `git show REF:patterns/execution_store.py` into a temporary file; D48b records the resolved `git_commit`.
    'tools/d44_measure.py:74': [],
    # The build worker loads the synthetic generator by its path.
    'tools/scaling_build_worker.py:73': ['demos/mockups/synthetic/generate.py'],
    # W4's rule tool loads the code under test by name at run time (`code(name)`, every call with a literal name).
    'tools/w4_measure.py:199': ['demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/server.py',
                                'demos/mockups/store_parity.py', 'demos/mockups/store_trajectory.py', 'patterns/api.py',
                                'patterns/execution_store.py', 'patterns/store_conditions.py', 'patterns/store_conditions_coded.py',
                                'patterns/store_conditions_gene.py', 'patterns/store_conditions_relative.py',
                                'patterns/test_gene_steps.py', 'patterns/test_trajectory_graph.py', 'patterns/trajectory_graph.py',
                                'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
                                'tools/e0_measure.py'],
    # W5's rule tool loads the code under test by name at run time (`code(name)`, every call with a literal name; the plants'
    # loop over three literal names included).
    'tools/w5_measure.py:255': ['demos/mockups/index_hull.py', 'demos/mockups/index_simplify.py', 'demos/mockups/store_parity.py',
                                'demos/mockups/store_trajectory.py', 'patterns/api.py', 'patterns/execution_store.py',
                                'patterns/store_conditions.py', 'patterns/store_conditions_coded.py', 'patterns/store_conditions_counts.py',
                                'patterns/store_conditions_gene.py', 'patterns/store_conditions_relative.py', 'patterns/store_partial.py',
                                'patterns/test_gene_steps.py', 'patterns/test_trajectory_graph.py', 'patterns/trajectory_graph.py',
                                'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py', 'tools/e0_measure.py'],
    # W6's rule tool loads the code under test by name at run time (`code(name)`, every call with a literal name; the plants'
    # module tables `SWITCHES`, `BY_DEFECT` and `STORE_ENGINE_HOLDERS` are literal names too).
    'tools/w6_measure.py:248': ['demos/mockups/index_simplify.py', 'demos/mockups/store_trajectory.py', 'patterns/api.py',
                                'patterns/execution_store.py', 'patterns/store_conditions.py', 'patterns/store_conditions_coded.py',
                                'patterns/store_conditions_counts.py', 'patterns/store_conditions_gene.py',
                                'patterns/store_conditions_relative.py', 'patterns/store_partial.py', 'patterns/test_trajectory_graph.py',
                                'patterns/trajectory_graph.py', 'patterns/trajectory_graph_reference.py',
                                'patterns/trajectory_graph_worlds.py'],
    # W17's rule tool loads the code under test by name at run time (`code(name)`, every call with a literal name; T41, ledger
    # #106: a ruled G deviation, this file being outside 4.5's list).
    'tools/w17_measure.py:98': ['demos/mockups/store_trajectory.py', 'patterns/api.py', 'patterns/store_conditions.py',
                                'patterns/store_negatives.py', 'patterns/store_partial.py', 'patterns/synthetic_ingest.py',
                                'patterns/test_trajectory_graph.py', 'patterns/trajectory_graph.py',
                                'patterns/trajectory_graph_reference.py', 'patterns/trajectory_graph_worlds.py',
                                'tools/e0_measure.py'],
    # W18's rule tool loads its oracles and the generator's wrapper by name at run time (`code(name)`, every call with a literal
    # name): the normaliser (the reading oracle), the converter's floor, the engine (O1) and the seed generator. The page itself
    # runs in the node harness (`w18_page.cjs`, a run edge), and the served store through W4's `Cohort`.
    'tools/w18_measure.py:86': ['patterns/mention_time.py', 'patterns/synthetic_ingest.py', 'patterns/trajectory_graph.py',
                                'tools/e0_measure.py'],
    # The trajectory-graph test loads its pre-kernel fixture by its path.
    'patterns/test_trajectory_graph.py:908': ['patterns/fixtures/trajectory_graph_before_kernel.py'],
}


def git_blob(data):
    """The git blob id of some bytes."""
    return hashlib.sha1(b'blob %d\0' % len(data) + data).hexdigest()


class Repo:
    """One checkout: its tracked files, the exempt edges and the resolved dynamic sites. Per-file edges are cached."""

    def __init__(self, root, exempt=(), dynamic=None):
        self.root = pathlib.Path(root).resolve()
        self.tracked = set(subprocess.run(['git', 'ls-files'], cwd=self.root, capture_output=True, text=True,
                                          check=True).stdout.split())
        self.exempt = list(exempt)
        self.dynamic = DYNAMIC if dynamic is None else dynamic
        self._py, self._js = {}, {}

    # ---- resolution --------------------------------------------------------------------------------------------------
    def module(self, dotted, here):
        """The tracked files importing `dotted` from folder `here` loads (its packages' `__init__.py` included)."""
        parts = dotted.split('.')
        for base in [here] + [b for b in SEARCH_ROOTS if b != here]:
            prefix = (base + '/') if base else ''
            inits = [prefix + '/'.join(parts[:i]) + '/__init__.py' for i in range(1, len(parts))]
            inits = [p for p in inits if p in self.tracked]
            mod = prefix + '/'.join(parts)
            if mod + '.py' in self.tracked:
                return inits + [mod + '.py']
            if mod + '/__init__.py' in self.tracked:
                return inits + [mod + '/__init__.py']
        return []

    def path(self, text, here):
        """The tracked file a string names, relative to the root, to `here` or to `demos/mockups`, or None."""
        if not isinstance(text, str) or len(text) > 200 or '\n' in text or not text.strip():
            return None
        text = text.strip()
        if text.startswith('./'):
            text = text[2:]
        for base in ([''] + ([here] if here else []) + ['demos/mockups']):
            parts = []
            for part in (pathlib.PurePosixPath(base) / text).parts if base else pathlib.PurePosixPath(text).parts:
                if part == '..':
                    if not parts:
                        break
                    parts.pop()
                elif part != '.':
                    parts.append(part)
            cand = '/'.join(parts)
            if cand in self.tracked:
                return cand
        return None

    # ---- Python -------------------------------------------------------------------------------------------------------
    def py(self, path):
        """Per-scope edges: {'top': scope, 'main_guard': scope, 'funcs': {name: scope}, 'assigns': {name: refs},
        'classes': {name: [methods]}, 'import_calls': names called at import time}. A scope is {'imports', 'top_imports',
        'runs', 'reads', 'refs', 'attrs', 'unresolved'}."""
        if path in self._py:
            return self._py[path]
        src = (self.root / path).read_text(encoding='utf-8', errors='replace')
        here = str(pathlib.PurePosixPath(path).parent)
        here = '' if here == '.' else here
        tree = ast.parse(src)
        consts = {}
        for node in tree.body:
            if isinstance(node, ast.Assign) and len(node.targets) == 1 and isinstance(node.targets[0], ast.Name):
                got = self._literal(node.value, here)
                if got:
                    consts[node.targets[0].id] = got

        def new():
            return {'imports': set(), 'top_imports': set(), 'runs': set(), 'reads': set(), 'code_reads': set(), 'refs': set(),
                    'attrs': set(), 'unresolved': []}

        out = {'top': new(), 'funcs': {}, 'assigns': {}, 'classes': {}, 'import_calls': set(), 'main_guard': new()}

        def visit(node, scope, top):
            self._node(node, scope, here, consts, path, top)
            for child in ast.iter_child_nodes(node):
                if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    continue        # handled as their own scope below
                visit(child, scope, top)

        def walk_funcs(body, prefix):
            for node in body:
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    scope = out['funcs'].setdefault(prefix + node.name, new())
                    for sub in ast.walk(node):          # nested defs and lambdas are attributed to the outer function
                        if sub is not node:
                            self._node(sub, scope, here, consts, path, False)
                    for dec in node.decorator_list:
                        visit(dec, out['top'], True)
                elif isinstance(node, ast.ClassDef):
                    out['classes'][node.name] = [m.name for m in node.body
                                                 if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef))]
                    for m in node.body:
                        if isinstance(m, (ast.FunctionDef, ast.AsyncFunctionDef)):
                            scope = out['funcs'].setdefault(m.name, new())   # methods by bare name (attribute calls)
                            for sub in ast.walk(m):
                                if sub is not m:
                                    self._node(sub, scope, here, consts, path, False)
                        else:
                            visit(m, out['top'], True)

        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                walk_funcs([node], '')
                continue
            guard = (isinstance(node, ast.If) and isinstance(node.test, ast.Compare)
                     and isinstance(node.test.left, ast.Name) and node.test.left.id == '__name__')
            scope = out['main_guard'] if guard else out['top']
            visit(node, scope, True)
            if not guard:
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                        out['import_calls'].add(sub.func.id)
                if isinstance(node, ast.Assign):
                    refs = {s.id for s in ast.walk(node.value) if isinstance(s, ast.Name)}
                    for t in node.targets:
                        if isinstance(t, ast.Name):
                            out['assigns'][t.id] = refs
        for scope in [out['top'], out['main_guard'], *out['funcs'].values()]:
            scope['runs'] -= scope['imports']
            scope['imports'].discard(path)
            scope['runs'].discard(path)
            scope['code_reads'] -= scope['imports'] | scope['runs'] | {path}
        self._py[path] = out
        return out

    def _literal(self, node, here):
        """The tracked file a string constant, or a chain of `/` joins of string constants, names."""
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            return self.path(node.value, here)
        if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Div):
            parts, n = [], node
            while isinstance(n, ast.BinOp) and isinstance(n.op, ast.Div):
                if isinstance(n.right, ast.Constant) and isinstance(n.right.value, str):
                    parts.insert(0, n.right.value)
                else:
                    return None
                n = n.left
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                parts.insert(0, n.value)
            return self.path('/'.join(parts), here)
        return None

    def _node(self, node, scope, here, consts, path, top):
        if isinstance(node, READ_STATEMENTS) or isinstance(node, ast.withitem):
            self._code_reads(node, scope, here)
        if isinstance(node, ast.Import):
            for a in node.names:
                got = self.module(a.name, here)
                scope['imports'].update(got)
                if top:
                    scope['top_imports'].update(got)
        elif isinstance(node, ast.ImportFrom):
            got = []
            if node.level:
                base = pathlib.PurePosixPath(here or '.')
                for _ in range(node.level - 1):
                    base = base.parent
                prefix = ('' if str(base) == '.' else str(base).replace('/', '.'))
                prefix = '.'.join(p for p in (prefix, node.module or '') if p)
                for a in node.names:
                    got += self.module(f'{prefix}.{a.name}' if prefix else a.name, '') or self.module(prefix, '')
            else:
                mod = self.module(node.module, here)
                got += mod
                if mod and mod[-1].endswith('__init__.py'):
                    for a in node.names:
                        got += self.module(f'{node.module}.{a.name}', here)
            scope['imports'].update(got)
            if top:
                scope['top_imports'].update(got)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            scope['refs'].add(node.id)
        elif isinstance(node, ast.Attribute):
            scope['attrs'].add(node.attr)
        if isinstance(node, ast.Call):
            fn = node.func
            name = fn.attr if isinstance(fn, ast.Attribute) else (fn.id if isinstance(fn, ast.Name) else '')
            if name in ('import_module', '__import__'):
                if node.args and isinstance(node.args[0], ast.Constant) and isinstance(node.args[0].value, str):
                    scope['imports'].update(self.module(node.args[0].value, here))
                else:
                    self._unresolved(scope, path, node, f'{name}(<non-literal>)')
            elif name == 'spec_from_file_location':
                arg = node.args[1] if len(node.args) > 1 else None
                got = self._literal(arg, here) if arg is not None else None
                if got is None and isinstance(arg, ast.Name):
                    got = consts.get(arg.id)
                if got:
                    scope['imports'].add(got)
                else:
                    self._unresolved(scope, path, node, 'spec_from_file_location(<non-literal>)')
            if RUN_PY.search(name or ''):
                for arg in list(node.args) + [k.value for k in node.keywords]:
                    seq = []
                    for sub in ast.walk(arg):
                        if isinstance(sub, ast.Constant) and isinstance(sub.value, str):
                            seq.append(sub.value)
                        got = consts.get(sub.id) if isinstance(sub, ast.Name) else (
                            self._literal(sub, here) if isinstance(sub, (ast.Constant, ast.BinOp)) else None)
                        if got:
                            (scope['runs'] if pathlib.PurePosixPath(got).suffix in CODE_SUFFIXES else scope['reads']).add(got)
                    for i, v in enumerate(seq[:-1]):
                        if v == '-m':
                            scope['runs'].update(self.module(seq[i + 1], ''))
                        elif v == '-c':           # `python -c 'import x'`, even a single statement
                            self._embedded(seq[i + 1], scope)
            if name in ('read_text', 'read_bytes', 'open') and isinstance(fn, ast.Attribute):
                got = self._literal(fn.value, here) or (consts.get(fn.value.id) if isinstance(fn.value, ast.Name) else None)
                if got:
                    (scope['runs'] if pathlib.PurePosixPath(got).suffix in CODE_SUFFIXES else scope['reads']).add(got)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and 'import ' in node.value and (
                'sys.path' in node.value or '\n' in node.value or ';' in node.value):
            self._embedded(node.value, scope)

    def _code_reads(self, node, scope, here):
        """D62b rule 1: a tracked code-file string literal in a simple statement (or a `with` item) that calls `read_bytes`,
        `read_text`, `open` or `.open` is a required read: its digest may be folded into the report's content (`evidence_selection.py:244` hashes
        `bounded_reference.py` into a context id). Required, never followed: reading a file runs none of its imports. Only
        literals in the statement count: a path held in a name (a module constant, an `ARTIFACTS` tuple) is not resolved."""
        calls = any(isinstance(n, ast.Call) and (
            (isinstance(n.func, ast.Attribute) and n.func.attr in READ_CALLS) or (isinstance(n.func, ast.Name) and n.func.id == 'open'))
            for n in ast.walk(node))
        if not calls:
            return
        for n in ast.walk(node):
            if isinstance(n, ast.Constant) and isinstance(n.value, str):
                got = self.path(n.value, here)
                if got and pathlib.PurePosixPath(got).suffix in CODE_SUFFIXES:
                    scope['code_reads'].add(got)

    def _embedded(self, code, scope):
        """Imports in Python source held in a string (run with `python -c`)."""
        if not isinstance(code, str) or 'import ' not in code:
            return
        for m in EMBED_IMPORT.finditer(code):
            names = [m.group(1)] if m.group(1) else [n.strip().split(' as ')[0] for n in m.group(2).split(',')]
            for n in names:
                if n and re.fullmatch(r'[\w.]+', n):
                    scope['imports'].update(self.module(n, ''))

    def _unresolved(self, scope, path, node, what):
        targets = self.dynamic.get(f'{path}:{node.lineno}')
        if targets is not None:
            scope['imports'].update(t for t in targets if t in self.tracked)
        else:
            scope['unresolved'].append(f'{path}:{node.lineno}: {what}')

    # ---- JS ---------------------------------------------------------------------------------------------------------
    def js(self, path):
        """{'imports', 'runs', 'reads', 'unresolved'} of one JS file."""
        if path in self._js:
            return self._js[path]
        src = (self.root / path).read_text(encoding='utf-8', errors='replace')
        here = str(pathlib.PurePosixPath(path).parent)
        imports, runs, reads, unresolved = set(), set(), set(), []
        for m in JS_REQUIRE.finditer(src):
            spec = m.group(2)
            if spec.startswith('.'):
                for cand in (spec, spec + '.js', spec + '.cjs', spec + '/index.js'):
                    got = self.path(cand, here)
                    if got:
                        imports.add(got)
                        break
                else:
                    unresolved.append(f'{path}: require({spec!r})')
        for m in JS_STRING.finditer(src):                 # F1: every literal naming a tracked JS file is a run edge
            s = m.group(2)
            if '${' in s:
                continue
            got = self.path(s, here)
            if got and pathlib.PurePosixPath(got).suffix in JS_SUFFIXES:
                runs.add(got)
        consts = {}
        for m in re.finditer(r"""\b(?:const|let|var)\s+(\w+)\s*=\s*(['"])([^'"\n]+)\2""", src):
            got = self.path(m.group(3), here)
            if got:
                consts[m.group(1)] = got
        for m in RUN_JS.finditer(src):                     # .py and data literals only inside a run-like call
            i, depth = m.end(), 1
            while i < len(src) and depth:
                depth += {'(': 1, ')': -1}.get(src[i], 0)
                i += 1
            body = src[m.end():i - 1]
            hits = {self.path(sm.group(2), here) for sm in JS_STRING.finditer(body) if '${' not in sm.group(2)}
            hits |= {consts[x] for x in re.findall(r'\b([A-Za-z_]\w*)\b', body) if x in consts}
            for got in hits - {None}:
                (runs if pathlib.PurePosixPath(got).suffix in CODE_SUFFIXES else reads).add(got)
        for m in re.finditer(r'readFileSync\(([^)]*)\)', src):
            for sm in JS_STRING.finditer(m.group(1)):
                got = self.path(sm.group(2), here)
                if got and pathlib.PurePosixPath(got).suffix not in CODE_SUFFIXES:
                    reads.add(got)
        imports.discard(path)
        runs -= imports | {path}
        self._js[path] = {'imports': imports, 'runs': runs, 'reads': reads, 'unresolved': unresolved}
        return self._js[path]

    # ---- closure ----------------------------------------------------------------------------------------------------
    def blob(self, path):
        """The git blob id of the working file."""
        return git_blob((self.root / path).read_bytes())

    def file_edges(self, path, handler=None):
        """(imports, runs, reads, unresolved, top_imports, code_reads) of one file: the whole file, or one handler's reach."""
        suffix = pathlib.PurePosixPath(path).suffix
        if suffix in JS_SUFFIXES:
            e = self.js(path)
            return e['imports'], e['runs'], e['reads'], e['unresolved'], e['imports'], set()
        if suffix != '.py':
            return set(), set(), set(), [], set(), set()
        a = self.py(path)
        if handler is None:
            scopes = [a['top'], a['main_guard'], *a['funcs'].values()]
        else:
            if handler not in a['funcs']:
                raise KeyError(f'{path}: no function {handler!r}')
            methods = {m for ms in a['classes'].values() for m in ms}
            reach, stack = set(), [handler, *a['import_calls']]
            while stack:
                name = stack.pop()
                if name in reach:
                    continue
                if name in a['funcs']:
                    reach.add(name)
                    scope = a['funcs'][name]
                    stack.extend(scope['refs'])
                    stack.extend(n for n in scope['attrs'] if n in methods)
                elif name in a['classes']:
                    reach.add(name)
                    stack.extend(a['classes'][name])
                elif name in a['assigns']:
                    reach.add(name)
                    stack.extend(a['assigns'][name])
            scopes = [a['top']] + [a['funcs'][n] for n in reach if n in a['funcs']]
        imports = set().union(*(s['imports'] for s in scopes))
        runs = set().union(*(s['runs'] for s in scopes))
        reads = set().union(*(s['reads'] for s in scopes))
        unresolved = [u for s in scopes for u in s['unresolved']]
        code_reads = set().union(*(s['code_reads'] for s in scopes)) - imports - runs
        return imports, runs, reads, unresolved, a['top']['top_imports'], code_reads

    def closure(self, specs, producer=None):
        """(code files, reads, unresolved, exempt edges used) for entry specs. `producer` selects the exempt edges that apply
        (an exemption's `producer` is a tool path, or '*'). A `path::handler` spec whose handler does not exist raises
        KeyError."""
        cut = {(e['from'], e['to']): e for e in self.exempt if e['producer'] in ('*', producer)}
        used = set()
        seen, reads, unresolved, code_reads = set(), set(), [], set()
        stack = []
        for spec in specs:
            path, _, handler = spec.partition('::')
            stack.append((path, handler or None))
        while stack:
            f, handler = stack.pop()
            key = (f, handler)
            if key in seen:
                continue
            seen.add(key)
            imports, runs, rd, unres, _, crd = self.file_edges(f, handler)
            reads |= rd
            unresolved += unres
            for n in crd:                                   # D62b: required, never followed
                if (f, n) in cut:
                    used.add((f, n))
                else:
                    code_reads.add(n)
            for n in imports | runs:
                if (f, n) in cut:
                    used.add((f, n))
                    continue
                if pathlib.PurePosixPath(n).suffix in CODE_SUFFIXES and (n, None) not in seen:
                    stack.append((n, None))
        files = {f for f, _ in seen} | code_reads
        return files, reads, sorted(set(unresolved)), used

    def toplevel(self, path):
        """The module-level import closure: what importing the file loads."""
        seen, stack = set(), [path]
        while stack:
            f = stack.pop()
            if f in seen:
                continue
            seen.add(f)
            if f.endswith('.py'):
                stack.extend(self.py(f)['top']['top_imports'] - seen)
        return seen

    def edge_kind(self, src, dst):
        """'top' (a module-level import: never exemptable), 'function', 'run', 'read' (a code file whose bytes a statement
        reads; D62b), or None (no such edge)."""
        if src.endswith('.py'):
            a = self.py(src)
            if dst in a['top']['top_imports']:
                return 'top'
            scopes = [a['top'], a['main_guard'], *a['funcs'].values()]
            if any(dst in s['imports'] for s in scopes):
                return 'function'
            if any(dst in s['runs'] for s in scopes):
                return 'run'
            if any(dst in s['code_reads'] for s in scopes):
                return 'read'
            return None
        e = self.js(src)
        return 'top' if dst in e['imports'] else ('run' if dst in e['runs'] else None)


def main(argv=None):
    specs = sys.argv[1:] if argv is None else argv
    if not specs:
        print(__doc__)
        return 2
    repo = Repo(ROOT)
    files, reads, unresolved, used = repo.closure(specs, specs[0].split('::')[0])
    print(json.dumps({'run': sorted(files), 'reads': sorted(reads), 'unresolved': unresolved,
                      'exempt_used': sorted(map(list, used))}, indent=1))
    return 1 if unresolved else 0


if __name__ == '__main__':
    sys.exit(main())
