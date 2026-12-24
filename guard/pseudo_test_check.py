#!/usr/bin/env python3
"""pseudo_test_check.py — list the tests that read a source file as text and run nothing.

    def test_retries():
        assert "retry" in Path("client.py").read_text()

This test is green when the word stands in a comment, and it stays green when the retry is broken.
The check parses test files and lists each test function that

  - reads a file with .read_text(), .read_bytes() or open(), and the file is not one that the test
    made (from tmp_path or tempfile, or written before by the same name) and not an absolute path,
  - asserts on that text, and
  - neither starts a process nor calls anything of another module, nor hands it over to be called.

A helper, a fixture and a constant of the same file are followed. It is a REPORT: the status is 0 with a
printed list, unless --strict is given. Many such tests are right: one that pins a sentence of a document
has nothing to run. It says so in a comment, directly above the test or inside it:

    # FLEETOPS-DOC-PIN: adopters copy this sentence

Directly above means at the indentation of the test. The marker needs a reason; without one it does not count.

This check is easy to get round, and an empty list proves nothing. One idle call of another module, a
helper in another file, inspect.getsource, a grep in a subprocess or a name put together at run time are
all enough. The proof that a test tests is to break the program and see the test fail: that is
guard/mutation_harness.py. See guard/specs/SPEC_pseudo_test_check.md.

Usage: python3 guard/pseudo_test_check.py [--strict] PATH...
PATH is a file, or a directory that is searched for test_*.py and *_test.py.
Exit: 0 the list was printed (it may be empty) · 1 only with --strict: a listed test has no marker with a
reason · 2 NOT MEASURED: a file or directory could not be read or parsed, or there was no test file.
2 comes before 1. No file is imported or run.
Gate: guard/tests/test_pseudo_test_check.py. Red demos: mutations PT1 to PT6.
"""
import argparse
import ast
import fnmatch
import io
import os
import re
import sys
import tokenize
import warnings

MARKER = re.compile(r"#\s*FLEETOPS-DOC-PIN:(.*)")
MADE = {"tmp_path", "tmp_path_factory", "tmpdir", "tmpdir_factory", "mkdtemp", "mkstemp", "TemporaryDirectory",
        "NamedTemporaryFile"}
READS = {"read_text", "read_bytes"}
WRITES = {"write_text", "write_bytes"}
# A call of these runs something. Of the standard library nothing else does; every other module counts as
# a module of the program, except the ones that only help to write a test.
RUNNERS = {"subprocess", "runpy", "importlib", "multiprocessing"}
RUN_NAMES = {"exec", "eval", "__import__"}
RUN_METHODS = {"system", "popen", "Popen", "execv", "execve", "exec_module", "import_module", "run_path", "run_module",
               "create_subprocess_exec", "create_subprocess_shell", "runpytest"}
TEST_TOOLS = {"pytest", "_pytest", "hypothesis", "yaml"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def _names(node):
    """The names in an expression, and its attributes as they are written: `self.text`."""
    return {n.id if isinstance(n, ast.Name) else ast.unparse(n) for n in ast.walk(node)
            if isinstance(n, (ast.Name, ast.Attribute))}


def _targets(node):
    """The names that an assignment to this target binds: `box` for box[i], `self.text` for self.text."""
    if isinstance(node, (ast.Tuple, ast.List)):
        return set().union(*map(_targets, node.elts))
    if isinstance(node, (ast.Subscript, ast.Starred)):
        return _targets(node.value)
    return {ast.unparse(node)} if isinstance(node, (ast.Name, ast.Attribute)) else set()


def _leaves(value):
    """The single values of a list, a tuple or a pytest.param(...), else the value itself."""
    param = isinstance(value, ast.Call) and getattr(value.func, "attr", "") == "param"
    inner = value.args if param else value.elts if isinstance(value, (ast.List, ast.Tuple)) else None
    return [value] if inner is None else [leaf for v in inner for leaf in _leaves(v)]


def _root(node):
    """The name an expression starts with: `a` for a.b(c).d, None when it starts with no name."""
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _parameters(function):
    a = function.args
    return [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]


def _opened(call):
    """(the path expression of a call that opens a file, whether it writes), or (None, False)."""
    f = call.func
    if isinstance(f, ast.Attribute) and f.attr in READS | WRITES:
        return f.value, f.attr in WRITES
    if isinstance(f, ast.Name) and f.id == "open" or isinstance(f, ast.Attribute) and f.attr == "open" and _root(f) == "io":
        path = (call.args[:1] or [k.value for k in call.keywords if k.arg == "file"] or [None])[0]
        mode = call.args[1:2]
    elif isinstance(f, ast.Attribute) and f.attr == "open" and _root(f) != "os":
        path, mode = f.value, call.args[:1]
    else:
        return None, False
    mode = mode or [k.value for k in call.keywords if k.arg == "mode"]
    return path, bool(mode and isinstance(mode[0], ast.Constant) and re.search("[wax]", str(mode[0].value)))


def _bindings(function):
    """name -> the expressions it is bound to in this function: assignments, loops, with, parametrize.
    "write <name>" -> the calls that write the file of this name."""
    out = {}

    def bind(target, value, prefix=""):
        for name in _targets(target):
            out.setdefault(prefix + name, []).append(value)
    for d in function.decorator_list:
        if isinstance(d, ast.Call) and getattr(d.func, "attr", "") == "parametrize" and len(d.args) > 1:
            for text in (n.value for n in ast.walk(d.args[0]) if isinstance(n, ast.Constant)):
                for name in str(text).split(","):
                    out.setdefault(name.strip(), []).append(d.args[1])
    for n in ast.walk(function):
        if isinstance(n, ast.Assign):
            for target in n.targets:
                bind(target, n.value)
        elif isinstance(n, (ast.AnnAssign, ast.AugAssign, ast.NamedExpr)) and n.value is not None:
            bind(n.target, n.value)
        elif isinstance(n, (ast.For, ast.AsyncFor, ast.comprehension)):
            bind(n.target, n.iter)
        elif isinstance(n, ast.withitem) and n.optional_vars is not None:
            bind(n.optional_vars, n.context_expr)
        elif isinstance(n, ast.Call) and getattr(n.func, "attr", "") in ("append", "extend", "add", "update"):
            for value in n.args:
                bind(n.func.value, value)
        elif isinstance(n, ast.Call) and _opened(n)[1]:
            bind(_opened(n)[0], n, "write ")
    return out


class _Script:
    """One parsed test file. `running` and `giving` hold what the functions of the file do: which of them
    run something, and from where the text comes that they return."""

    def __init__(self, tree):
        self.functions, self.methods, self.constants, self.tests = {}, set(), {}, []
        self.program, self.runners, self.modules = set(), set(), set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    self._imported(a.name, a.asname or a.name.split(".")[0])
                    self.modules.add(a.asname or a.name)
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    self._imported("." if n.level else n.module, a.asname or a.name)
                    if a.name in RUN_METHODS:
                        self.runners.add(a.asname or a.name)
        self._collect(tree.body)
        self.scopes = {name: _bindings(f) for name, f in self.functions.items()}
        self.running, self.giving = set(), {}
        before = None
        while before != (len(self.running), len(self.program)):
            before = len(self.running), len(self.program)
            self.running |= {name for name, f in self.functions.items() if self.runs(f, self.scopes[name])}
            self.program |= {name for name, values in self.constants.items()
                             if any(self._runs_in(v, {}) for v in values)}
        before, self.judging = None, {}
        while before != self.giving:
            before = dict(self.giving)
            for name, f in self.functions.items():
                texts = self.texts(f, self.scopes[name], {})
                given = set()
                for n in ast.walk(f):
                    if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                        given |= self.text_in(n.value, self.scopes[name], texts)
                self.giving[name] = given
        before = None
        while before != self.judging:
            before = dict(self.judging)
            for name, f in self.functions.items():
                texts = self.texts(f, self.scopes[name], {p: {"argument"} for p in _parameters(f)})
                self.judging[name] = self.judged(f, self.scopes[name], texts)

    def _imported(self, module, name):
        top = module.split(".")[0]
        if top in RUNNERS:
            self.runners.add(name)
        elif top not in TEST_TOOLS and top not in sys.stdlib_module_names:
            self.program.add(name)

    def _collect(self, body, prefix=""):
        for n in body:
            if isinstance(n, FUNCTION):
                self.functions[n.name] = n
                if prefix:
                    self.methods.add(n.name)
                if n.name.startswith("test"):
                    self.tests.append((prefix + n.name, n))
            elif isinstance(n, ast.ClassDef):
                self._collect(n.body, prefix + n.name + "::")
            elif isinstance(n, ast.Match):
                for case in n.cases:
                    self._collect(case.body, prefix)
            elif isinstance(n, (ast.If, ast.Try, ast.With, ast.For)):
                for part in (n.body, getattr(n, "orelse", []), getattr(n, "finalbody", [])):
                    self._collect(part, prefix)
                for handler in getattr(n, "handlers", []):
                    self._collect(handler.body, prefix)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    for name in _targets(target):
                        self.constants.setdefault(name, []).append(n.value)

    def _callee(self, call):
        """The function of this file that a call reaches, by name; a method by its name alone."""
        f = call.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        return name if name in self.functions and (isinstance(f, ast.Name) or name in self.methods) else None

    def _path_read(self, call):
        """The path expression of a call that reads a file, or None. prog.read_text(...) on an imported module is
        a call of that module; prog.PATH.read_text() is a read."""
        path, writes = _opened(call)
        module = isinstance(call.func, ast.Attribute) and ast.unparse(call.func.value) in self.modules
        return None if writes or module and _root(call.func) in self.program else path

    # --- does it run anything
    def _starts(self, node):
        """Does this name or attribute, when it is called, run something?"""
        return (_root(node) in self.program | self.runners
                or isinstance(node, ast.Attribute) and node.attr in RUN_METHODS)

    def _runs_in(self, node, scope):
        for c in ast.walk(node):
            if not isinstance(c, ast.Call) or self._path_read(c) is not None:
                continue
            root = _root(c.func)
            if root in RUN_NAMES or self._callee(c) in self.running or self._starts(c.func):
                return True
            # `call = module.function` or a parametrized module, then call(...) or module.function(...)
            if any(self._starts(v) for value in scope.get(root) or self.constants.get(root, []) for v in _leaves(value)
                   if isinstance(v, ast.Name if isinstance(c.func, ast.Attribute) else (ast.Name, ast.Attribute))):
                return True
            # map(module.function, ...): handed over, so it can be called. A module, a CONSTANT and __file__ cannot.
            for a in c.args + [k.value for k in c.keywords]:
                if isinstance(a, ast.Name) and a.id in self.running:
                    return True
                if (isinstance(a, (ast.Name, ast.Attribute)) and self._starts(a)
                        and ast.unparse(a) not in self.modules | set(self.constants)
                        and not re.search(r"(^|\.)(__\w+__|[A-Z\d_]+)$", ast.unparse(a))):
                    return True
        return False

    def runs(self, function, scope):
        return (any(self._runs_in(n, scope) for n in function.body)
                or any(p in self.running for p in _parameters(function)))

    # --- where does the text come from: "file", or "made" when the test made the file
    def _origin(self, path, scope, seen=frozenset()):
        words = _names(path) | {n.attr for n in ast.walk(path) if isinstance(n, ast.Attribute)}
        if words & MADE:
            return "made"
        if (isinstance(path, (ast.Name, ast.Attribute))
                and any(write.lineno < path.lineno for write in scope.get("write " + ast.unparse(path), []))):
            return "made"
        first = path                                 # "/proc/%d/stat" % pid, Path("/proc") / "x", f"/proc/{pid}/stat"
        while not isinstance(first, ast.Constant):
            if isinstance(first, ast.BinOp):
                first = first.left
            elif isinstance(first, ast.JoinedStr) and first.values:
                first = first.values[0]
            elif isinstance(first, ast.Call) and first.args and getattr(
                    first.func, "attr", getattr(first.func, "id", "")) in ("Path", "join"):
                first = first.args[0]
            else:
                break
        if isinstance(first, ast.Constant) and str(first.value).startswith("/"):
            return "made"
        for name in _names(path) - seen:
            values = [(v, scope) for v in scope.get(name, []) or self.constants.get(name, [])]
            if name in self.functions and name not in scope:
                f = self.functions[name]
                if set(_parameters(f)) & MADE:
                    return "made"
                values += [(n.value, self.scopes[name]) for n in ast.walk(f)
                           if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None]
            if any(self._origin(v, s, seen | {name}) == "made" for v, s in values):
                return "made"
        return "file"

    def _by_caller(self, origins, call, scope):
        """helper(tmp_path / "x"): the caller says which file."""
        handed = call.args + [k.value for k in call.keywords]
        return {"made"} if "file" in origins and any(self._origin(a, scope) == "made" for a in handed) else origins

    def text_in(self, node, scope, texts):
        """The origins of the read text in an expression."""
        found = set()
        for name in _names(node):
            found |= texts.get(name, set())
            for value in self.constants.get(name, []) if name not in scope else []:
                for c in ast.walk(value):
                    if isinstance(c, ast.Call):
                        path = self._path_read(c)
                        found |= self.giving.get(self._callee(c), set()) if path is None else {self._origin(path, {})}
        for c in ast.walk(node):
            if isinstance(c, ast.Call):
                path = self._path_read(c)
                if path is not None:
                    found.add(self._origin(path, scope))
                found |= self._by_caller(self.giving.get(self._callee(c), set()), c, scope)
        return found

    def texts(self, function, scope, parameters):
        """name -> origins, for each name of the function that holds read text or something made from it."""
        texts = {p: self.giving.get(p, set()) | parameters.get(p, set()) for p in _parameters(function)}
        before = None
        while before != texts:
            before = dict(texts)
            for name, values in scope.items():
                found = set().union(*(self.text_in(v, scope, texts) for v in values))
                if found:
                    texts[name] = texts.get(name, set()) | found
        return texts

    def judged(self, function, scope, texts):
        """The origins of the text that this function asserts on, itself or in a helper that it calls."""
        found = set()
        for n in ast.walk(function):
            if isinstance(n, ast.Assert):
                found |= self.text_in(n.test, scope, texts)
            elif isinstance(n, ast.If) and any(isinstance(s, ast.Raise) or getattr(getattr(
                    getattr(s, "value", None), "func", None), "attr", "") == "fail" for s in n.body):
                found |= self.text_in(n.test, scope, texts)
            elif isinstance(n, ast.Call):
                inner = self.judging.get(self._callee(n), set())
                found |= self._by_caller(inner - {"argument"}, n, scope)
                if "argument" in inner or getattr(n.func, "attr", "").startswith("assert"):
                    # `msg=` of an assert... call is what a failure prints. A helper of this file may judge its own `msg`.
                    for a in n.args + ([k.value for k in n.keywords] if inner else _without_msg(n.keywords)):
                        found |= self.text_in(a, scope, texts)
        return found

    def reads_only(self, function):
        """True when this test asserts on the text of a file and runs nothing."""
        scope = _bindings(function)
        return not self.runs(function, scope) and "file" in self.judged(function, scope, self.texts(function, scope, {}))


def _without_msg(keywords):
    """The values of the keyword arguments except `msg`, also where `**{"msg": ...}` gives it. Any other `**` counts whole."""
    values = []
    for k in keywords:
        if k.arg is None and isinstance(k.value, ast.Dict):
            for key, value in zip(k.value.keys, k.value.values):
                if not isinstance(key, ast.Constant) or not isinstance(key.value, str):
                    values += [value] if key is None else [key, value]
                elif key.value != "msg":
                    values.append(value)
        elif k.arg != "msg":
            values.append(k.value)
    return values


def _markers(data):
    """line -> reason, for each comment that is a marker; line -> column, for each line that holds only a comment;
    and the lines that hold code."""
    reasons, comments, code = {}, {}, set()
    for token in tokenize.tokenize(io.BytesIO(data).readline):
        if token.type == tokenize.COMMENT:
            if not token.line[:token.start[1]].strip():
                comments[token.start[0]] = token.start[1]
            m = MARKER.match(token.string)
            if m:
                reasons[token.start[0]] = m.group(1).strip()
        elif token.string.strip():
            code.add(token.start[0])
    return reasons, comments, code


def _lines_of(function, comments, code):
    """The lines where a marker belongs to this test: its own, the comments directly above it at its own
    indentation, and the comments after its last statement that are still indented like its body."""
    first, last = min([function.lineno] + [d.lineno for d in function.decorator_list]), function.end_lineno
    while comments.get(first - 1) == function.col_offset:
        first -= 1
    for line in range(last + 1, max(comments, default=0) + 1):
        if line in code or comments.get(line, function.col_offset + 1) <= function.col_offset:
            break
        last = line
    return range(first, last + 1)


def scan(data):
    """[(line, test name, reason)] for each listed test in the bytes of one test file. reason is None without
    a marker, and "" for a marker that gives none. Raises what ast and tokenize raise."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        script = _Script(ast.parse(data))
    reasons, comments, code = _markers(data)
    rows = []
    for name, function in script.tests:
        if not script.reads_only(function):
            continue
        given = [reasons[n] for n in _lines_of(function, comments, code) if n in reasons]
        said = [r for r in given if any(c.isalnum() for c in r)]
        rows.append((function.lineno, name, said[0] if said else "" if given else None))
    return rows


def find(paths):
    """(test files, [(place, why it was not read)])."""
    files, unread = [], []
    for path in paths:
        if not os.path.isdir(path):
            files.append(path)
            continue
        for base, dirs, names in os.walk(path, onerror=lambda e: unread.append((e.filename, e.strerror))):
            dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__")
                             and not os.path.exists(os.path.join(base, d, "pyvenv.cfg")))
            unread += [(os.path.join(base, d), "a link to a directory is not followed")
                       for d in dirs if os.path.islink(os.path.join(base, d))]
            files += [os.path.join(base, n) for n in sorted(names)
                      if fnmatch.fnmatch(n, "test_*.py") or fnmatch.fnmatch(n, "*_test.py")]
    return files, unread


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def main(argv=None):
    ap = Parser(description="List the tests that read a source file as text and run nothing.")
    ap.add_argument("paths", nargs="+", metavar="PATH")
    ap.add_argument("--strict", action="store_true", help="status 1 when a listed test has no marker with a reason")
    args = ap.parse_args(argv)
    files, unread = find(args.paths)
    unmarked = pinned = 0
    for path in files:
        try:
            if not os.path.isfile(path):
                raise OSError("not a regular file" if os.path.lexists(path) else "no such file")
            with open(path, "rb") as fh:
                rows = scan(fh.read())
        except (OSError, SyntaxError, ValueError, tokenize.TokenError, RecursionError, MemoryError) as exc:
            unread.append((path, "%s: %s" % (type(exc).__name__, exc)))
            continue
        for line, name, reason in rows:
            place = "%s:%d %s" % (display_value(path), line, display_value(name))
            if reason:
                pinned += 1
                print("PIN        %s — %s" % (place, display_value(reason)))
            else:
                unmarked += 1
                print("TEXT ONLY  %s%s" % (place, "" if reason is None else " — the marker gives no reason"))
    for place, why in unread:
        print("NOT MEASURED  %s — %s" % (display_value(str(place)), display_value(str(why))))
    if not files:
        print("NOT MEASURED  no test file was found")
    print("pseudo test check — %d test file(s) read · %d test(s) read text and run nothing · %d more are marked as "
          "pins · %d place(s) not measured" % (len(files) - sum(p in files for p, _ in unread), unmarked, pinned, len(unread)))
    if unread or not files:
        return 2
    return 1 if args.strict and unmarked else 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
