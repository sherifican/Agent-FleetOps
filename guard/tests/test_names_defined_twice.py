"""No Python file defines a name twice in one module or class, and no JSON file has a key twice.

Python keeps the last definition and says nothing. A test whose name comes again further down in its file is never
collected, and the run is green without it. A JSON reader keeps the last value the same way.

Compared are the definitions that stand directly in a module or in a class, wherever the class is. Not read: one that
stands in another block, such as an `if`, a loop or a function, a second setter, and a name that an assignment or an
import takes over."""
import ast
import json
import os
import subprocess
import warnings

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _files(ending):
    listed = subprocess.run(["git", "-C", ROOT, "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                            capture_output=True)
    if listed.returncode:
        pytest.skip("needs a Git checkout: %s" % listed.stderr.decode("utf-8", "replace").strip())
    names = [os.path.join(ROOT, os.fsdecode(name)) for name in listed.stdout.split(b"\0") if name.endswith(ending)]
    return [name for name in names if os.path.isfile(name)]


def _is_kept(earlier, node):
    """Does `earlier` still count when `node` takes its name? So do an overload, a property and a registered function."""
    def marks(of):
        return [mark.func if isinstance(mark, ast.Call) else mark for mark in of.decorator_list]

    if any(getattr(mark, "attr", getattr(mark, "id", "")) == "overload" for mark in marks(earlier)):
        return not isinstance(node, ast.ClassDef)
    for mark in marks(node):
        if isinstance(mark, ast.Attribute):
            owner = getattr(mark.value, "id", None)
            if mark.attr == "register" or mark.attr in {"setter", "getter", "deleter"} and owner == node.name:
                return True
    return False


def _defined_twice(source):
    """[(name, first line, second line)] of the module and of each class in it."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        tree = ast.parse(source)
    found = []
    for owner in ast.walk(tree):
        if not isinstance(owner, (ast.Module, ast.ClassDef)):
            continue
        first = {}
        for node in owner.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
                if node.name in first and not _is_kept(first[node.name], node):
                    found.append((node.name, first[node.name].lineno, node.lineno))
                first[node.name] = node
    return found


def _keys_twice(text):
    found = []

    def build(pairs):
        keys = [key for key, _ in pairs]
        found.extend(sorted({key for key in keys if keys.count(key) > 1}))
        return dict(pairs)

    json.loads(text, object_pairs_hook=build)
    return found


@pytest.mark.parametrize("source, twice", [
    ("def test_a(): pass\ndef test_b(): pass\ndef test_a(): pass\n", [("test_a", 1, 3)]),
    ("import pytest\ndef test_a(): pass\n@pytest.mark.slow\ndef test_a(): pass\n", [("test_a", 2, 4)]),
    ("class T:\n    def test_a(self): pass\n    async def test_a(self): pass\n", [("test_a", 2, 3)]),
    ("class T: pass\nclass T: pass\n", [("T", 1, 2)]),
    ("def test_a(): pass\nclass T:\n    def test_a(self): pass\n", []),
    ("class C:\n    @property\n    def x(self): pass\n    @x.setter\n    def x(self, v): pass\n", []),
    ("class C:\n    @property\n    def x(self): pass\n    @y.setter\n    def x(self, v): pass\n", [("x", 3, 5)]),
    ("@show.register(int)\ndef _(v): pass\n@show.register(str)\ndef _(v): pass\n", []),
    ("def f(): pass\n@register\ndef f(): pass\n", [("f", 1, 3)]),
    ("@overload\ndef f(a): pass\n@typing.overload\ndef f(b): pass\ndef f(c): pass\n", []),
    ("@overload\ndef f(a): pass\ndef f(b): pass\ndef f(c): pass\n", [("f", 3, 4)]),
    ("@overload\ndef f(a): pass\nclass f: pass\n", [("f", 2, 3)]),
    ("def f(): pass\n@overload\ndef f(a): pass\ndef f(b): pass\n", [("f", 1, 3)]),
    ("def f():\n    class T:\n        def a(self): pass\n        def a(self): pass\n", [("a", 3, 4)]),
])
def test_what_counts_as_twice(source, twice):
    assert _defined_twice(source) == twice


def test_a_key_that_comes_twice_is_found_at_any_depth():
    assert _keys_twice('{"a": 1, "b": [{"c": 1, "c": 2}], "a": 3}') == ["c", "a"]
    assert _keys_twice('{"a": {"c": 1}, "b": {"c": 1}}') == []


def test_no_name_is_defined_twice():
    files = _files(b".py")
    assert os.path.abspath(__file__) in files, "the list does not hold this file"
    bad = []
    for path in files:
        with open(path, "rb") as fh:
            bad += ["%s: %s in line %d and again in line %d" % ((os.path.relpath(path, ROOT),) + hit)
                    for hit in _defined_twice(fh.read())]
    assert not bad, "\n".join(bad)


def test_no_json_file_has_a_key_twice():
    files = _files(b".json")
    assert files, "no JSON file was found"
    bad = []
    for path in files:
        with open(path, encoding="utf-8") as fh:
            bad += ["%s: %s" % (os.path.relpath(path, ROOT), key) for key in _keys_twice(fh.read())]
    assert not bad, "\n".join(bad)
