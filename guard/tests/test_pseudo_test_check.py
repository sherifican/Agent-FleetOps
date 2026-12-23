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
    "in-an-else": "if os.name == 'nt':\n    pass\nelse:\n    def test_x():\n        assert 'retry' in (HERE / 'prog.py').read_text()\n",
    "in-an-except": "try:\n    pass\nexcept OSError:\n    def test_x():\n        assert 'retry' in (HERE / 'prog.py').read_text()\n",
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
    "parametrized-module": "import pytest\n@pytest.mark.parametrize('m', [prog])\ndef test_x(m):\n    m.main()\n"
                           "    assert (HERE / 'log').read_text() == ''\n",
    "file-of-the-test": "def test_x(tmp_path):\n    (tmp_path / 'a').write_text('x')\n    assert (tmp_path / 'a').read_text() == 'x'\n",
    "file-of-the-test-by-io-open": "import io\ndef test_x(tmp_path):\n    (tmp_path / 'a').write_text('x')\n"
                                   "    assert io.open(tmp_path / 'a').read() == 'x'\n",
    "file-of-the-test-by-a-helper": "def text(path):\n    return path.read_text()\ndef test_x(tmp_path):\n"
                                    "    (tmp_path / 'a').write_text('x')\n    assert text(tmp_path / 'a') == 'x'\n",
    "file-of-the-system": "def test_x():\n    assert open('/proc/%d/stat' % os.getpid()).read()\n",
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
    """FILE:<line of the def> <name>"""
    lines = (HEAD + body).splitlines()
    at = [n for n, line in enumerate(lines, 1) if "def %s(" % name in line]
    return "FILE:%d %s" % (at[0], name)


def test_a_test_that_only_reads_text_is_listed():
    for label, body in LISTED.items():
        want = place(body).replace("test_x", "T::test_x") if label == "unittest" else place(body)
        assert case(body) == (0, ["TEXT ONLY  " + want]), (label, case(body))
        assert case(body, "--strict") == (1, ["TEXT ONLY  " + want]), (label, case(body, "--strict"))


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
                 FAKE.replace(":\n", ":\n    '''%s'''\n" % PIN.strip(), 1),       # a string, not a comment
                 FAKE.replace(":\n", ":\n    # FLEETOPS-DOC-PINS: a reason\n", 1)):
        assert case(body, "--strict") == (1, ["TEXT ONLY  " + place(body)]), (body, case(body))
    body = other + FAKE
    assert case(body, "--strict") == (1, ["PIN        %s — adopters copy this sentence" % place(body, "test_y"),
                                          "TEXT ONLY  " + place(body)])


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
