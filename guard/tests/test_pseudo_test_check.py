"""Gate for guard/pseudo_test_check.py — a test that only reads source text is listed, a test that runs something is not.

Each case is a small test file, written to a temporary directory and handed to the real command. The planted
fake must be listed; a call of the program, a file that the test made and a marker with a reason must not be;
a file that does not parse is "not measured" (2), never clean. The known ways round the check are cases too:
they are not listed, and the specification says so.

Runnable two ways: `pytest guard/tests/test_pseudo_test_check.py`, and standalone
`python3 guard/tests/test_pseudo_test_check.py` — printing the all-pass marker the mutation harness keys on.
"""
import contextlib
import io
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, REPO)

from guard import pseudo_test_check as check  # noqa: E402

ALL_PASS = "PSEUDO TEST CHECK HAS TEETH - ALL CHECKS PASSED"
HEAD = "import inspect, os, subprocess\nfrom pathlib import Path\nimport prog\nHERE = Path(__file__).parent\n"
FAKE = "def test_x():\n    assert 'retry' in (HERE / 'prog.py').read_text()\n"
PIN = "# FLEETOPS-DOC-PIN: adopters copy this sentence\n"

LISTED = {
    "read_text": FAKE,
    "read_bytes": "def test_x():\n    assert b'retry' in (HERE / 'prog.py').read_bytes()\n",
    "open": "def test_x():\n    with open(os.path.join(HERE, 'prog.py'), encoding='utf-8') as fh:\n        text = fh.read()\n"
            "    assert 'retry' in text\n",
    "io-open": "import io\ndef test_x():\n    assert 'retry' in io.open(HERE / 'prog.py').read()\n",
    "codecs-open": "import codecs\ndef test_x():\n    assert 'retry' in codecs.open(HERE / 'prog.py').read()\n",
    "path-open": "def test_x():\n    with (HERE / 'prog.py').open() as fh:\n        assert any('retry' in line for line in fh)\n",
    "through-names": "def test_x():\n    text = (HERE / 'prog.py').read_text()\n    body = text.split('def ')\n"
                     "    found = []\n    for part in body:\n        found.append(part[:5])\n    assert 'retry' in found\n",
    "helper": "def source(name):\n    return (HERE / name).read_text()\ndef test_x():\n    assert 'retry' in source('prog.py')\n",
    "helper-of-a-helper": "def source(name):\n    return (HERE / name).read_text()\ndef body():\n    return source('prog.py').strip()\n"
                          "def test_x():\n    assert 'retry' in body()\n",
    "fixture": "import pytest\n@pytest.fixture\ndef text():\n    return (HERE / 'prog.py').read_text()\n"
               "def test_x(text):\n    assert 'retry' in text\n",
    "constant": "TEXT = (HERE / 'prog.py').read_text()\ndef test_x():\n    assert 'retry' in TEXT\n",
    "path-of-the-module": "def test_x():\n    assert 'retry' in Path(prog.__file__).read_text()\n",
    "path-that-the-module-names": "def test_x():\n    assert 'retry' in prog.SOURCE.read_text()\n",
    "name-put-together": "def test_x():\n    assert 'retry' in (HERE / ''.join(['pr', 'og.py'])).read_text()\n",
    "pytest-fail": "import pytest\ndef test_x():\n    if 'retry' not in (HERE / 'prog.py').read_text():\n        pytest.fail('no')\n",
    "raise": "def test_x():\n    if 'retry' not in (HERE / 'prog.py').read_text():\n        raise AssertionError('no')\n",
    "unittest": "import unittest\nclass T(unittest.TestCase):\n    def test_x(self):\n"
                "        self.assertIn('retry', (HERE / 'prog.py').read_text())\n",
    "unittest-by-keyword": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n"
                           "        self.assertIn(member='retry', container=t)\n",
    "unittest-by-keywords-in-a-dict": "class T:\n    def test_x(self):\n"
                                      "        self.assertIn(**{'member': 'retry', 'container': (HERE / 'prog.py').read_text()})\n",
    "unittest-by-keyword-with-a-message": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n"
                                          "        self.assertIn(member='retry', container=t, msg='no retry')\n",
    "unittest-dict-with-a-text-and-a-message": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertIn(**{'member': 'retry', 'container': t, 'msg': 'no'})\n",
    "unittest-dict-with-a-name-for-a-key": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertIn('a', 'a', **{KEY: t})\n",
    "unittest-dict-in-a-dict": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertIn('a', 'a', **{**{'msg': t}})\n",
    "unittest-dict-with-the-text-as-a-key": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertIn('a', 'a', **{t: 1})\n",
    "unittest-dict-by-name": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        kw = {'msg': t}\n        self.assertIn('a', 'a', **kw)\n",
    "helper-that-judges-its-msg-from-a-dict": "def look(msg):\n    assert 'retry' in msg\ndef test_x():\n    look(**{'msg': (HERE / 'prog.py').read_text()})\n",
    "helper-that-judges-its-msg": "def look(msg):\n    assert 'retry' in msg\ndef test_x():\n    look(msg=(HERE / 'prog.py').read_text())\n",
    "in-an-else": "if os.name == 'nt':\n    pass\nelse:\n    def test_x():\n        assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "in-an-except": "try:\n    pass\nexcept OSError:\n    def test_x():\n        assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "helper-that-asserts": "def look():\n    assert 'retry' in (HERE / 'prog.py').read_text()\ndef again():\n    look()\n"
                           "def test_x():\n    again()\n",
    "helper-that-gets-the-text": "def look(text):\n    lines = text.split()\n    assert 'retry' in lines\n"
                                 "def test_x():\n    look(text=(HERE / 'prog.py').read_text())\n",
    "helper-that-gets-the-path": "def look(path):\n    assert 'retry' in path.read_text()\ndef test_x():\n    look(HERE / 'prog.py')\n",
    "attribute": "class T:\n    def test_x(self):\n        self.n = (HERE / 'prog.py').read_text()\n        assert 'retry' in self.n\n",
    "list-in-an-attribute": "class T:\n    def test_x(self):\n        self.n.append((HERE / 'prog.py').read_text())\n"
                            "        assert 'retry' in self.n\n",
    "entry": "def test_x():\n    box = {}\n    box['a'] = (HERE / 'prog.py').read_text()\n    assert 'retry' in box['a']\n",
    "open-by-keyword": "def test_x():\n    with open(file=HERE / 'prog.py') as fh:\n        assert 'retry' in fh.read()\n",
    "written-back-after-the-read": "def test_x():\n    p = HERE / 'prog.py'\n    text = p.read_text()\n    p.write_text(text)\n"
                                   "    assert 'retry' in text\n",
    "beside-a-file-that-the-test-wrote": "def test_x():\n    g = HERE / 'a'\n    g.write_text('x')\n"
                                         "    assert 'retry' in (g.parent / 'prog.py').read_text()\n",
    "module-as-an-argument": "def test_x():\n    assert vars(prog) and 'retry' in Path(prog.SOURCE).read_text()\n",
    "loaded-module-as-an-argument": "import importlib\n_mod = importlib.import_module('prog')\ndef test_x():\n"
                                    "    assert vars(_mod) and 'retry' in (HERE / 'prog.py').read_text()\n",
    "in-a-match": "match os.name:\n    case 'nt':\n        pass\n    case _:\n        def test_x():\n"
                  "            assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "name-without-a-line": "def testSource():\n    assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "async": "async def test_x():\n    assert 'retry' in (HERE / 'prog.py').read_text()\n",
}
NOT_LISTED = {
    "calls-the-module": "def test_x():\n    assert prog.retry(3) == 3 and 'retry' in (HERE / 'prog.py').read_text()\n",
    "starts-a-process": "def test_x():\n    out = subprocess.run(['python3', 'prog.py'])\n"
                        "    assert out.returncode == 0 and (HERE / 'log').read_text() == ''\n",
    "helper-that-runs": "def run():\n    return prog.main()\ndef test_x():\n    run()\n    assert (HERE / 'log').read_text() == ''\n",
    "method-that-runs": "class Box:\n    def start(self):\n        prog.main()\ndef test_x():\n    Box().start()\n"
                        "    assert (HERE / 'log').read_text() == ''\n",
    "fixture-that-runs": "import pytest\n@pytest.fixture\ndef box():\n    return prog.Box()\n"
                         "def test_x(box):\n    assert (HERE / 'log').read_text() == ''\n",
    "function-handed-over": "def call(f):\n    return f(1)\ndef test_x():\n    call(prog.main)\n    assert (HERE / 'log').read_text() == ''\n",
    "own-function-handed-over": "def go():\n    prog.main()\ndef test_x():\n    list(map(str, filter(go, [1])))\n    assert (HERE / 'log').read_text() == ''\n",
    "module-loaded-into-a-constant": "import importlib\nMOD = importlib.import_module('prog')\ndef test_x():\n    MOD.main()\n"
                                     "    assert (HERE / 'log').read_text() == ''\n",
    "module-of-the-same-package": "from . import near\ndef test_x():\n    near.main()\n    assert (HERE / 'log').read_text() == ''\n",
    "os-system": "def test_x():\n    os.system('python3 prog.py')\n    assert (HERE / 'log').read_text() == ''\n",
    "exec": "def test_x():\n    exec((HERE / 'prog.py').read_text())\n    assert (HERE / 'log').read_text() == ''\n",
    "read_text-of-the-module": "def test_x():\n    assert prog.read_text('prog.py') == 'retry'\n",
    "read_text-of-a-module-in-a-package": "import pkg.near\ndef test_x():\n    assert pkg.near.read_text('prog.py') == 'retry'\n",
    "system-by-name": "from os import system\ndef test_x():\n    system('python3 prog.py')\n    assert (HERE / 'log').read_text() == ''\n",
    "saved-runner": "def test_x():\n    go = subprocess.run\n    go(['python3', 'prog.py'])\n    assert (HERE / 'log').read_text() == ''\n",
    "saved-system": "GO = os.system\ndef test_x():\n    GO('python3 prog.py')\n    assert (HERE / 'log').read_text() == ''\n",
    "param-of-a-module": "import pytest\n@pytest.mark.parametrize('m', [pytest.param(prog)])\ndef test_x(m):\n"
                         "    m.main()\n    assert (HERE / 'log').read_text() == ''\n",
    "module-in-a-row": "import pytest\n@pytest.mark.parametrize('m, n', [(prog, 1)])\ndef test_x(m, n):\n"
                       "    m.main()\n    assert (HERE / 'log').read_text() == ''\n",
    "map": "def test_x():\n    list(map(prog.main, [1]))\n    assert (HERE / 'log').read_text() == ''\n",
    "sorted-key": "def test_x():\n    sorted([1], key=prog.score)\n    assert (HERE / 'log').read_text() == ''\n",
    "partial-of-a-runner": "import functools\ndef test_x():\n    functools.partial(subprocess.run, ['python3', 'prog.py'])()\n"
                           "    assert (HERE / 'log').read_text() == ''\n",
    "partial-of-os-system": "import functools\ndef test_x():\n    functools.partial(os.system, 'python3 prog.py')()\n"
                            "    assert (HERE / 'log').read_text() == ''\n",
    "parametrized-module": "import pytest\n@pytest.mark.parametrize('m', [prog])\ndef test_x(m):\n    m.main()\n"
                           "    assert (HERE / 'log').read_text() == ''\n",
    "file-of-the-test": "def test_x(tmp_path):\n    (tmp_path / 'a').write_text('x')\n    assert (tmp_path / 'a').read_text() == 'x'\n",
    "file-of-the-test-by-io-open": "import io\ndef test_x(tmp_path):\n    (tmp_path / 'a').write_text('x')\n"
                                   "    assert io.open(tmp_path / 'a').read() == 'x'\n",
    "file-of-the-test-by-a-helper": "def text(path):\n    return path.read_text()\ndef test_x(tmp_path):\n"
                                    "    (tmp_path / 'a').write_text('x')\n    assert text(tmp_path / 'a') == 'x'\n",
    "file-of-the-system": "def test_x():\n    assert open('/proc/%d/stat' % os.getpid()).read()\n",
    "file-of-the-system-by-Path": "def test_x():\n    assert Path('/proc/self/stat').read_text()\n",
    "file-of-the-system-by-a-name": "def test_x():\n    stat = Path('/proc') / str(os.getpid()) / 'stat'\n    assert stat.read_text()\n",
    "file-of-the-system-by-join": "def test_x():\n    assert open(os.path.join('/proc', 'self', 'stat')).read()\n",
    "file-of-the-system-by-an-f-string": "def test_x():\n    assert open(f'/proc/{os.getpid()}/stat').read()\n",
    "file-that-the-test-wrote": "def test_x():\n    g = Path('generated.py')\n    g.write_text('retry')\n    assert g.read_text() == 'retry'\n",
    "file-that-the-test-wrote-by-an-attribute": "class T:\n    def test_x(self):\n        self.g.write_bytes(b'x')\n"
                                                "        assert self.g.read_bytes() == b'x'\n",
    "file-that-the-test-wrote-by-open": "def test_x():\n    g = 'generated.py'\n    with open(g, 'w') as fh:\n        fh.write('retry')\n"
                                        "    assert open(g).read() == 'retry'\n",
    "file-of-the-test-in-an-attribute": "class T:\n    def test_x(self, tmp_path):\n        self.p = tmp_path / 'a'\n"
                                        "        self.p.write_text('x')\n        assert self.p.read_text() == 'x'\n",
    "file-of-the-test-in-a-helper-that-asserts": "def look(path):\n    assert path.read_text() == 'x'\ndef test_x(tmp_path):\n"
                                                 "    (tmp_path / 'a').write_text('x')\n    look(path=tmp_path / 'a')\n",
    "helper-that-asserts-on-something-else": "def look(rc):\n    assert rc == 0\ndef test_x():\n    text = (HERE / 'prog.py').read_text()\n"
                                             "    look(0)\n",
    "text-only-in-the-message": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n"
                                "        self.assertEqual(first=1 + 1, second=2, msg=t)\n",
    "text-only-in-the-message-of-a-dict": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertEqual(**{'first': 2, 'second': 2, 'msg': t})\n",
    "text-only-in-the-message-of-a-second-dict": "class T:\n    def test_x(self):\n        t = (HERE / 'prog.py').read_text()\n        self.assertEqual(2, **{'second': 2}, **{'msg': t})\n",
    "file-of-the-test-by-keyword": "class T:\n    def test_x(self, tmp_path):\n        (tmp_path / 'a').write_text('x')\n"
                                   "        self.assertEqual(first='x', second=(tmp_path / 'a').read_text())\n",
    "module-called-in-a-keyword": "class T:\n    def test_x(self):\n        t = (HERE / 'log').read_text()\n"
                                  "        self.assertEqual(first=prog.main(), second=t)\n",
    "another-attribute": "class T:\n    def test_x(self):\n        self.n = (HERE / 'prog.py').read_text()\n        assert self.ready\n",
    "key-of-the-entry": "def test_x():\n    box, i = {}, 0\n    box[i] = (HERE / 'prog.py').read_text()\n    assert i == 0\n",
    "reads-and-asserts-nothing-on-it": "def test_x():\n    text = (HERE / 'prog.py').read_text()\n    assert 1 + 1 == 2\n",
    "writes-only": "def test_x():\n    with open(HERE / 'a', 'w') as fh:\n        assert fh.write('x') == 1\n",
    "not-a-test": "def helper():\n    assert 'retry' in (HERE / 'prog.py').read_text()\n",
}
# Known ways round. If one of these begins to be listed, the specification has to say so.
WAYS_ROUND = {
    "helper-in-another-file": "from support import source\ndef test_x():\n    assert 'retry' in source('prog.py')\n",
    "fixture-in-another-file": "def test_x(program_text):\n    assert 'retry' in program_text\n",
    "getsource": "def test_x():\n    assert 'retry' in inspect.getsource(prog.main)\n",
    "grep-in-a-process": "def test_x():\n    assert subprocess.run(['grep', '-q', 'retry', 'prog.py']).returncode == 0\n",
    "method-name-put-together": "def test_x():\n    assert 'retry' in getattr(HERE / 'prog.py', 'read_' + 'text')()\n",
    "idle-call": "def test_x():\n    prog.retry(1)\n    assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "nested-function-that-is-never-called": "def test_x():\n    def unused():\n        prog.main()\n"
                                            "    assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "temporary-path-beside-the-source": "def source(log):\n    log.write_text('t')\n    return (HERE / 'prog.py').read_text()\n"
                                        "def test_x(tmp_path):\n    assert 'retry' in source(tmp_path / 't')\n",
    "class-of-the-program-as-an-argument": "def test_x():\n    assert not isinstance(1, prog.Client)\n"
                                           "    assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "module-imported-from-a-package-as-an-argument": "import ast\nfrom pkg import near\ndef test_x():\n"
                                                     "    assert ast.parse(inspect.getsource(near)) and 'retry' in (HERE / 'prog.py').read_text()\n",
    "attribute-from-setUp": "class T:\n    def setUp(self):\n        self.n = (HERE / 'prog.py').read_text()\n"
                            "    def test_x(self):\n        assert 'retry' in self.n\n",
    "copy-of-the-source": "import shutil\ndef test_x(tmp_path):\n    shutil.copy(HERE / 'prog.py', tmp_path / 'c')\n"
                          "    assert 'retry' in (tmp_path / 'c').read_text()\n",
}


def run(*args):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        rc = check.main([str(a) for a in args])
    return rc, out.getvalue().splitlines()


def case(body, *options, name="test_case.py"):
    """(status, the lines of the listing) for one test file; the path in a line is replaced by FILE."""
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, name)
        with open(path, "wb") as fh:
            fh.write(body if isinstance(body, bytes) else (HEAD + body).encode())
        rc, lines = run(path, *options)
    return rc, [line.replace(path, "FILE") for line in lines[:-1]]


def place(body, name="test_x"):
    """FILE:<line of the def> <name>, with the class T before the name of a method"""
    lines = (HEAD + body).splitlines()
    name = name if "def %s(" % name in body else "testSource"
    at = [n for n, line in enumerate(lines, 1) if "def %s(" % name in line]
    return "FILE:%d %s%s" % (at[0], "T::" if "class T" in body else "", name)


def test_a_test_that_only_reads_text_is_listed():
    for label, body in LISTED.items():
        want = ["TEXT ONLY  " + place(body)]
        assert case(body) == (0, want), (label, case(body))
        assert case(body, "--strict") == (1, want), (label, case(body, "--strict"))


def test_a_test_that_runs_something_is_not_listed():
    for label, body in NOT_LISTED.items():
        assert case(body, "--strict") == (0, []), (label, case(body, "--strict"))


def test_the_known_ways_round_are_not_listed():
    for label, body in WAYS_ROUND.items():
        assert case(body, "--strict") == (0, []), (label, case(body, "--strict"))


def test_a_marker_with_a_reason_makes_a_pin():
    inside = FAKE.replace(":\n", ":\n    " + PIN, 1)
    decorated = PIN + "@pytest.mark.slow\n" + FAKE
    for body in (PIN + FAKE, PIN + "# and one more line\n" + FAKE, inside, decorated, FAKE.rstrip() + "  " + PIN):
        rc, lines = case(body, "--strict")
        assert (rc, lines) == (0, ["PIN        %s — adopters copy this sentence" % place(body)]), (body, rc, lines)


def test_a_marker_without_a_reason_does_not_count():
    for marker in ("# FLEETOPS-DOC-PIN:\n", "# FLEETOPS-DOC-PIN:   \n", "# FLEETOPS-DOC-PIN: -\n"):
        body = marker + FAKE
        line = "TEXT ONLY  %s — the marker gives no reason" % place(body)
        assert case(body) == (0, [line]) and case(body, "--strict") == (1, [line]), (marker, case(body))


def test_a_marker_that_belongs_to_nothing_does_not_count():
    other = "def test_y():\n    %s    assert 'a' in (HERE / 'prog.py').read_text()\n" % PIN
    for body in (PIN + "\n" + FAKE,                                                # an empty line between them
                 "A = 1  " + PIN + FAKE,                                           # the comment of another statement
                 "class T:  " + PIN + "          def test_x(self):\n              assert 'a' in (HERE / 'b.py').read_text()\n",
                 FAKE.replace(":\n", ":\n    '''%s'''\n" % PIN.strip(), 1),       # a string, not a comment
                 FAKE.replace(":\n", ":\n    # FLEETOPS-DOC-PINS: a reason\n", 1)):
        assert case(body, "--strict") == (1, ["TEXT ONLY  " + place(body)]), (body, case(body))
    body = other + FAKE
    assert case(body, "--strict") == (1, ["PIN        %s — adopters copy this sentence" % place(body, "test_y"),
                                          "TEXT ONLY  " + place(body)])


def test_a_marker_at_the_end_of_a_test_belongs_to_that_test():
    second = "def test_y():\n    assert 'a' in (HERE / 'b.py').read_text()\n"
    for between in ("    " + PIN, "\n    # a remark\n    " + PIN + "\n"):
        body = FAKE + between + second
        assert case(body, "--strict") == (1, ["PIN        %s — adopters copy this sentence" % place(body),
                                              "TEXT ONLY  " + place(body, "test_y")]), (between, case(body, "--strict"))
    for between in ("# a remark\n    ", "A = 1\n    "):                     # the body has ended before the marker
        body = FAKE + between + PIN + second
        assert case(body, "--strict") == (1, ["TEXT ONLY  " + place(body), "TEXT ONLY  " + place(body, "test_y")]), body
    body = "class T:\n    def test_x(self):\n        assert 'a' in (HERE / 'b.py').read_text()\n    " + PIN
    assert case(body, "--strict") == (1, ["TEXT ONLY  " + place(body)]), "a comment of the class"
    body = "class T:\n    " + PIN + "    def test_x(self):\n        assert 'a' in (HERE / 'b.py').read_text()\n"
    assert case(body, "--strict") == (0, ["PIN        %s — adopters copy this sentence" % place(body)])


def test_a_file_that_cannot_be_parsed_is_not_measured():
    for label, body in {"syntax": b"def test_x(:\n    pass\n", "null byte": b"x = 1\0\n", "not utf-8": b"x = '\xff'\n",
                        "unknown coding": b"# coding: no-such-coding\nx = 1\n"}.items():
        for options in ((), ("--strict",)):
            rc, lines = case(body, *options)
            assert rc == 2 and len(lines) == 1 and lines[0].startswith("NOT MEASURED  FILE — "), (label, rc, lines)


def test_not_measured_comes_before_a_listed_test():
    with tempfile.TemporaryDirectory() as d:
        for name, text in (("test_a.py", HEAD + FAKE), ("test_b.py", "def test_x(:\n")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        rc, lines = run(d, "--strict")
        assert rc == 2 and lines[0].startswith("TEXT ONLY  ") and lines[1].startswith("NOT MEASURED  "), (rc, lines)
        assert lines[-1].startswith("pseudo test check — 1 test file(s) read · 1 test(s) read text"), lines


def test_a_place_that_was_not_read_is_named():
    with tempfile.TemporaryDirectory() as d:
        absent = os.path.join(d, "test_absent.py")
        assert run(absent)[0] == 2 and "NOT MEASURED  %s — OSError: no such file" % absent in run(absent)[1]
        assert run(d)[0] == 2 and "NOT MEASURED  no test file was found" in run(d)[1]
        with open(os.path.join(d, "test_a.py"), "w", encoding="utf-8") as fh:
            fh.write("x = 1\n")
        assert run(d)[0] == 0
        fifo = os.path.join(d, "test_fifo.py")
        os.mkfifo(fifo)
        assert run(d)[0] == 2 and "NOT MEASURED  %s — OSError: not a regular file" % fifo in run(d)[1]
        os.unlink(fifo)
        closed = os.path.join(d, "closed")
        os.mkdir(closed, 0)
        if os.geteuid() != 0:                                              # root can list it all the same
            assert run(d)[0] == 2 and "NOT MEASURED  %s — Permission denied" % closed in run(d)[1]
        os.rmdir(closed)
        link = os.path.join(d, "link")
        os.symlink(d, link)
        assert run(d)[0] == 2 and "NOT MEASURED  %s — a link to a directory is not followed" % link in run(d)[1]


def test_which_files_of_a_directory_are_read():
    with tempfile.TemporaryDirectory() as d:
        for name in ("a/test_one.py", "a/two_test.py", "a/three.py", "env/test_four.py", "env/pyvenv.cfg"):
            os.makedirs(os.path.dirname(os.path.join(d, name)), exist_ok=True)
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(HEAD + FAKE)
        rc, lines = run(d)
        assert rc == 0 and [line.split(":")[0] for line in lines[:-1]] == [
            "TEXT ONLY  " + os.path.join(d, name) for name in ("a/test_one.py", "a/two_test.py")], lines
        assert run(os.path.join(d, "a/three.py"))[1][0].startswith("TEXT ONLY  "), "a named file is always read"


def test_a_directory_that_is_left_out_is_not_named_when_it_is_a_link():
    with tempfile.TemporaryDirectory() as d, tempfile.TemporaryDirectory() as away:
        for name in ("pyvenv.cfg", "test_away.py"):
            open(os.path.join(away, name), "w", encoding="utf-8").close()
        with open(os.path.join(d, "test_a.py"), "w", encoding="utf-8") as fh:
            fh.write(HEAD + FAKE)
        for name in (".git", "__pycache__", "env"):
            os.symlink(away, os.path.join(d, name))
        rc, lines = run(d)
        assert rc == 0 and len(lines) == 2, (rc, lines)


def test_the_command_ends_with_its_status():
    command = [sys.executable, "-B", check.__file__]
    with tempfile.TemporaryDirectory() as d:
        for name, text in (("fake.py", HEAD + FAKE), ("broken.py", "def test_x(:\n")):
            with open(os.path.join(d, name), "w", encoding="utf-8") as fh:
                fh.write(text)
        for args, status, says in ((["fake.py"], 0, "TEXT ONLY  fake.py:5 test_x\n"),
                                   (["fake.py", "--strict"], 1, "TEXT ONLY  fake.py:5 test_x\n"),
                                   (["fake.py", "broken.py", "--strict"], 2, "NOT MEASURED  broken.py — SyntaxError")):
            p = subprocess.run(command + args, cwd=d, capture_output=True, text=True, timeout=60)
            assert (p.returncode, p.stderr) == (status, "") and says in p.stdout, (args, p.returncode, p.stdout, p.stderr)


def test_outside_text_starts_no_line_of_its_own():
    rc, lines = case("# FLEETOPS-DOC-PIN: a ##[error] b\n" + FAKE)
    assert rc == 0 and len(lines) == 1 and "##[" not in lines[0] and lines[0].startswith("PIN  "), lines
    rc, lines = case(b"def test_x(:\n", name="test_\n::error::x.py")
    assert rc == 2 and not any(line.startswith("::") for line in lines), lines


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except Exception as exc:                          # an error in one check is that check's failure
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, str(exc) or type(exc).__name__))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(ALL_PASS)
