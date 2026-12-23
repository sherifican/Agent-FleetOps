#!/usr/bin/env python3
"""pseudo_test_check.py — list the tests that read a source file as text and run nothing.

    def test_retries():
        assert "retry" in Path("client.py").read_text()

This test is green when the word stands in a comment, and it stays green when the retry is broken.
The check parses test files and lists each test function that

  - reads a file with .read_text(), .read_bytes() or open(), and the file is not one that the test
    made (its path does not come from tmp_path or tempfile) and not an absolute path in the script,
  - asserts on that text, and
  - neither starts a process nor calls anything of another module.

A helper, a fixture and a constant of the same file are followed. It is a REPORT: the status is 0 with a
printed list, unless --strict is given. Many such tests are right: one that pins a sentence of a document
has nothing to run. It says so in a comment, directly above the test or inside it:

    # FLEETOPS-DOC-PIN: adopters copy this sentence

The marker needs a reason; without one it does not count.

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
# A call of these runs something. Of the standard library nothing else does; every other module counts as
# a module of the program, except the ones that only help to write a test.
RUNNERS = {"subprocess", "runpy", "importlib", "multiprocessing"}
RUN_NAMES = {"exec", "eval", "__import__"}
RUN_METHODS = {"system", "popen", "Popen", "execv", "execve", "exec_module", "import_module", "run_path", "run_module",
               "create_subprocess_exec", "create_subprocess_shell", "runpytest"}
TEST_TOOLS = {"pytest", "_pytest", "hypothesis", "yaml"}
FUNCTION = (ast.FunctionDef, ast.AsyncFunctionDef)


def _names(node):
    return {n.id for n in ast.walk(node) if isinstance(n, ast.Name)}


def _root(node):
    """The name an expression starts with: `a` for a.b(c).d, None when it starts with no name."""
    while isinstance(node, (ast.Attribute, ast.Call, ast.Subscript)):
        node = node.func if isinstance(node, ast.Call) else node.value
    return node.id if isinstance(node, ast.Name) else None


def _parameters(function):
    a = function.args
    return [p.arg for p in a.posonlyargs + a.args + a.kwonlyargs]


def _path_read(call):
    """The path expression of a call that reads a file, or None."""
    f, first = call.func, call.args[0] if call.args else None
    if isinstance(f, ast.Attribute) and f.attr in READS:
        return f.value
    if isinstance(f, ast.Name) and f.id == "open" or isinstance(f, ast.Attribute) and f.attr == "open" and _root(f) == "io":
        path, mode = first, call.args[1:2]
    elif isinstance(f, ast.Attribute) and f.attr == "open" and _root(f) != "os":
        path, mode = f.value, call.args[:1]
    else:
        return None
    mode = mode or [k.value for k in call.keywords if k.arg == "mode"]
    written = mode and isinstance(mode[0], ast.Constant) and re.search("[wax]", str(mode[0].value))
    return None if written else path


def _bindings(function):
    """name -> the expressions it is bound to in this function: assignments, loops, with, parametrize."""
    out = {}

    def bind(target, value):
        for name in _names(target):
            out.setdefault(name, []).append(value)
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
        elif (isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and isinstance(n.func.value, ast.Name)
              and n.func.attr in ("append", "extend", "add", "update")):
            for value in n.args:
                bind(n.func.value, value)
    return out


class _Script:
    """One parsed test file. `running` and `giving` hold what the functions of the file do: which of them
    run something, and from where the text comes that they return."""

    def __init__(self, tree):
        self.functions, self.methods, self.constants, self.tests = {}, set(), {}, []
        self.program, self.runners = set(), set()
        for n in ast.walk(tree):
            if isinstance(n, ast.Import):
                for a in n.names:
                    self._imported(a.name, a.asname or a.name.split(".")[0])
            elif isinstance(n, ast.ImportFrom):
                for a in n.names:
                    self._imported("." if n.level else n.module, a.asname or a.name)
        self._collect(tree.body)
        self.scopes = {name: _bindings(f) for name, f in self.functions.items()}
        self.running, self.giving = set(), {}
        before = None
        while before != (len(self.running), len(self.program)):
            before = len(self.running), len(self.program)
            self.running |= {name for name, f in self.functions.items() if self.runs(f, self.scopes[name])}
            self.program |= {name for name, values in self.constants.items()
                             if any(self._runs_in(v, {}) for v in values)}
        before = None
        while before != self.giving:
            before = dict(self.giving)
            for name, f in self.functions.items():
                texts = self.texts(f, self.scopes[name])
                given = set()
                for n in ast.walk(f):
                    if isinstance(n, (ast.Return, ast.Yield)) and n.value is not None:
                        given |= self.text_in(n.value, self.scopes[name], texts)
                self.giving[name] = given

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
            elif isinstance(n, (ast.If, ast.Try, ast.With, ast.For)):
                for part in (n.body, getattr(n, "orelse", []), getattr(n, "finalbody", [])):
                    self._collect(part, prefix)
                for handler in getattr(n, "handlers", []):
                    self._collect(handler.body, prefix)
            elif isinstance(n, (ast.Assign, ast.AnnAssign)) and n.value is not None:
                for target in n.targets if isinstance(n, ast.Assign) else [n.target]:
                    for name in _names(target):
                        self.constants.setdefault(name, []).append(n.value)

    def _callee(self, call):
        """The function of this file that a call reaches, by name; a method by its name alone."""
        f = call.func
        name = f.id if isinstance(f, ast.Name) else f.attr if isinstance(f, ast.Attribute) else None
        return name if name in self.functions and (isinstance(f, ast.Name) or name in self.methods) else None

    # --- does it run anything
    def _runs_in(self, node, scope):
        for c in ast.walk(node):
            if not isinstance(c, ast.Call) or _path_read(c) is not None:
                continue
            root, callee = _root(c.func), self._callee(c)
            if root in self.program | self.runners | RUN_NAMES or callee in self.running:
                return True
            if isinstance(c.func, ast.Attribute) and c.func.attr in RUN_METHODS:
                return True
            # `call = module.function` or a parametrized module, then call(...) or module.function(...)
            if any(_root(v) in self.program for value in scope.get(root, [])
                   for v in (value.elts if isinstance(value, (ast.List, ast.Tuple)) else [value])
                   if isinstance(v, ast.Name if isinstance(c.func, ast.Attribute) else (ast.Name, ast.Attribute))):
                return True
            handed = [a for a in c.args + [k.value for k in c.keywords] if isinstance(a, (ast.Name, ast.Attribute))]
            if any(isinstance(a, ast.Name) and a.id in self.running for a in handed):
                return True
            if callee and any(_root(a) in self.program for a in handed):       # helper(module.function, ...)
                calls = {n.func.id for n in ast.walk(self.functions[callee])
                         if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)}
                if calls & set(_parameters(self.functions[callee])):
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
        first = path.left if isinstance(path, ast.BinOp) else path
        if isinstance(first, ast.Constant) and str(first.value).startswith("/"):       # "/proc/%d/stat" % pid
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

    def text_in(self, node, scope, texts):
        """The origins of the read text in an expression."""
        found = set()
        for n in ast.walk(node):
            if isinstance(n, ast.Name):
                found |= texts.get(n.id, set())
                if n.id not in scope:
                    for value in self.constants.get(n.id, []):
                        found |= {self._origin(_path_read(c), {}) for c in ast.walk(value)
                                  if isinstance(c, ast.Call) and _path_read(c) is not None}
                        for c in ast.walk(value):
                            if isinstance(c, ast.Call) and self._callee(c):
                                found |= self.giving.get(self._callee(c), set())
            elif isinstance(n, ast.Call):
                path = _path_read(n)
                if path is not None:
                    found.add(self._origin(path, scope))
                given = self.giving.get(self._callee(n), set())
                if "file" in given and any(self._origin(a, scope) == "made" for a in n.args):
                    given = {"made"}                    # helper(tmp_path / "x"): the caller says which file
                found |= given
        return found

    def texts(self, function, scope):
        """name -> origins, for each name of the function that holds read text or something made from it."""
        texts = {p: set(self.giving[p]) for p in _parameters(function) if self.giving.get(p)}
        before = None
        while before != texts:
            before = {name: set(origins) for name, origins in texts.items()}
            for name, values in scope.items():
                found = set().union(*(self.text_in(v, scope, texts) for v in values))
                if found:
                    texts[name] = texts.get(name, set()) | found
        return texts

    def reads_only(self, function):
        """True when this test asserts on the text of a file and runs nothing."""
        scope = _bindings(function)
        if self.runs(function, scope):
            return False
        texts, judged = self.texts(function, scope), []
        for n in ast.walk(function):
            if isinstance(n, ast.Assert):
                judged.append(n.test)
            elif isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr.startswith("assert"):
                judged += n.args
            elif isinstance(n, ast.If) and any(isinstance(s, ast.Raise) or getattr(getattr(
                    getattr(s, "value", None), "func", None), "attr", "") == "fail" for s in n.body):
                judged.append(n.test)
        return any("file" in self.text_in(j, scope, texts) for j in judged)


def _markers(data):
    """line -> reason, for each comment that is a marker; and the lines that hold a comment and nothing else."""
    reasons, comment_lines = {}, set()
    for token in tokenize.tokenize(io.BytesIO(data).readline):
        if token.type == tokenize.COMMENT:
            if not token.line[:token.start[1]].strip():
                comment_lines.add(token.start[0])
            m = MARKER.match(token.string)
            if m:
                reasons[token.start[0]] = m.group(1).strip()
    return reasons, comment_lines


def scan(data):
    """[(line, test name, reason)] for each listed test in the bytes of one test file. reason is None without
    a marker, and "" for a marker that gives none. Raises what ast and tokenize raise."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        script = _Script(ast.parse(data))
    reasons, comment_lines = _markers(data)
    rows = []
    for name, function in script.tests:
        if not script.reads_only(function):
            continue
        first = min([function.lineno] + [d.lineno for d in function.decorator_list])
        lines = set(range(first, function.end_lineno + 1))
        while first - 1 in comment_lines:
            first -= 1
            lines.add(first)
        given = [reasons[n] for n in sorted(lines) if n in reasons]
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
            for d in sorted(dirs):
                if os.path.islink(os.path.join(base, d)):
                    unread.append((os.path.join(base, d), "a link to a directory is not followed"))
            dirs[:] = sorted(d for d in dirs if d not in (".git", "__pycache__")
                             and not os.path.exists(os.path.join(base, d, "pyvenv.cfg")))
            files += [os.path.join(base, n) for n in sorted(names)
                      if fnmatch.fnmatch(n, "test_*.py") or fnmatch.fnmatch(n, "*_test.py")]
    return files, unread


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` wherever it stands. So a value with a character
    that does not print is shown by repr(), and `##[` never as such."""
    return (value if value.isprintable() else repr(value)).replace("##[", "##\\x5b")


def main(argv=None):
    ap = argparse.ArgumentParser(description="List the tests that read a source file as text and run nothing.")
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
    sys.exit(main())
