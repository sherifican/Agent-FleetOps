"""A child that prints a byte that is not UTF-8 ends no guard with a traceback, and the byte makes no pass.

A traceback ends with 1, which many of these programs use for a violation.
"""
import ast
import importlib.util
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "guard"))
import mutation_harness  # noqa: E402
import negative_control  # noqa: E402

REJECTED = b"check-config: PROBLEMS\n  verification command 'nonexistent-verifier-9f3a' does not resolve\n"
CRASH = "Traceback (most recent call last)"


# ---- negative_control: it compares lines -------------------------------------------------------------------------
def control(tmp_path, monkeypatch, capsys, stdout, stderr, status):
    gate = tmp_path / "gate.py"
    gate.write_text("import sys\nsys.stdout.buffer.write(%r)\nsys.stderr.buffer.write(%r)\nsys.exit(%d)\n" % (stdout, stderr, status))
    monkeypatch.setattr(negative_control.run, "__defaults__", (str(gate),))
    rc = negative_control.main([])
    return rc, capsys.readouterr().out


@pytest.mark.parametrize("stdout, stderr, status, shown", [
    (REJECTED + b"\xff\n", b"", 1, "   | \\xff\n"), (REJECTED, b"a \xc3(\n", 1, "   | a \\xc3(\n"),
    (REJECTED.replace(b"MS", b"MS\xff"), b"", 1, "   | check-config: PROBLEMS\\xff\n"), (b"check-config: OK\n\xff", b"", 0, "   | \\xff\n"),
    (REJECTED + b"##[error]\xff\n", b"", 1, "   | ##\\x5berror]\\xff\n")],
    ids=["a rejection", "on stderr", "in the marker", "a clean verdict", "a command for a CI log"])
def test_the_negative_control_does_not_judge_such_output(tmp_path, monkeypatch, capsys, stdout, stderr, status, shown):
    rc, out = control(tmp_path, monkeypatch, capsys, stdout, stderr, status)
    assert rc == 2 and out.startswith("2 UNMEASURED \u2014 the control could not be run: exit %d, and the output holds bytes that are not UTF-8" % status), out
    assert shown in out and "##[" not in out


def test_control_text_that_is_utf8_is_judged_as_before(tmp_path, monkeypatch, capsys):
    for extra in ("é 漢\n", "\\xff \\udcff\n", "\ufffd\n"):                     # the last is a replaced byte that somebody else wrote
        rc, out = control(tmp_path, monkeypatch, capsys, REJECTED + extra.encode(), b"", 1)
        assert rc == 0 and out.startswith("   broken fixture detected for its own named reason"), out
    rc, out = control(tmp_path, monkeypatch, capsys, "check-config: OK\né\n".encode(), b"", 0)
    assert rc == 1 and "   | é\n" in out


def test_the_program_itself_ends_without_a_traceback(tmp_path):
    (tmp_path / "guard").mkdir()
    (tmp_path / "guard/negative_control.py").write_bytes((REPO / "guard/negative_control.py").read_bytes())
    (tmp_path / "guard/honesty_stop_gate.py").write_text("import sys\nsys.stdout.buffer.write(%r)\nsys.exit(1)\n" % (REJECTED + b"\xff"))
    p = subprocess.run([sys.executable, "-B", str(tmp_path / "guard/negative_control.py")], capture_output=True, timeout=60)
    assert (p.returncode, p.stderr) == (2, b"") and b"   | \\xff" in p.stdout


# ---- mutation_harness: what git says -------------------------------------------------------------------------------
def test_a_message_of_git_about_a_path_with_such_a_byte(tmp_path, git_says):
    """Once what the real git says here, in a tree whose .git names a folder that is not UTF-8. Its versions word that differently
    and some leave the folder out, so the second time a planted git says it with the byte. Both runs end there, before any guard starts."""
    (tmp_path / "guard").mkdir()
    for name in ("mutation_harness.py", "verdict_file.py"):
        (tmp_path / "guard" / name).write_bytes((REPO / "guard" / name).read_bytes())
    (tmp_path / ".git").write_bytes(b"gitdir: /nowhere/\xff\n")

    def ends():
        p = subprocess.run([sys.executable, "-B", str(tmp_path / "guard/mutation_harness.py")], capture_output=True, timeout=60,
                           env={**os.environ, "PYTHONIOENCODING": "utf-8"})
        assert (p.returncode, p.stderr) == (2, b""), p.stderr
        return p.stdout
    start = b"UNMEASURED: initial Git status observation unavailable (exit 128)\n"
    git = subprocess.run(["git", "status"], cwd=tmp_path, capture_output=True, timeout=60,
                         env={k: v for k, v in os.environ.items() if not k.startswith("GIT_")})
    assert git.returncode == 128 and git.stderr.strip()
    assert ends() == start + git.stderr.decode("utf-8", "surrogateescape").encode("utf-8", "backslashreplace")
    git_says(" status ", b"", b"fatal: not a git repository: /nowhere/\xff\n", 128)
    assert ends() == start + b"fatal: not a git repository: /nowhere/\\udcff\n"


def test_two_observations_that_differ_in_one_such_byte_stay_two(tmp_path):
    seen = {mutation_harness.sh(["printf", "?? \\%o\n" % byte]).stdout for byte in (0xfe, 0xff)}
    assert seen == {"?? \udcfe\n", "?? \udcff\n"}


@pytest.mark.parametrize("stream", ["stdout", "stderr"])
def test_control_a_guard_with_such_output_is_no_verdict_on_the_mutation(tmp_path, stream):
    """Not new: run_guard reads bytes, and names the stream and the place."""
    guard = tmp_path / mutation_harness.GUARDS["cap"][0]
    guard.parent.mkdir()
    for status in (0, 1):
        guard.write_text("import sys\nprint('ALL CHECKS PASSED' if not %d else 'x', flush=True)\nsys.%s.buffer.write(b'\\xff')\nsys.exit(%d)\n" % (status, stream, status))
        rc, out = mutation_harness.run_guard(str(tmp_path), "cap")
        assert rc == status and "not UTF-8: %s, byte offset" % stream in out
        assert mutation_harness.classify("cap", rc, out)[0] == "ERROR" and not mutation_harness.guard_green("cap", rc, out)


# ---- a git that answers with such a byte ----------------------------------------------------------------------------
@pytest.fixture
def git_says(tmp_path, monkeypatch):
    """Put a git first on the PATH that answers one question by itself and hands every other one to the real git."""
    real = subprocess.run(["sh", "-c", "command -v git"], capture_output=True, text=True).stdout.strip()

    def install(question, stdout, stderr, status):
        box = tmp_path / "bin"
        box.mkdir()
        (box / "out").write_bytes(stdout)
        (box / "err").write_bytes(stderr)
        (box / "git").write_text('#!/bin/sh\ncase " $* " in *"%s"*) cat "%s/out"; cat "%s/err" >&2; exit %d;; esac\nexec "%s" "$@"\n'
                                 % (question, box, box, status, real))
        (box / "git").chmod(0o755)
        monkeypatch.setenv("PATH", "%s:%s" % (box, os.environ["PATH"]))
    return install


@pytest.mark.parametrize("question, answer, says", [
    (" --batch-check", b"\xff blob\n", "ref_gate: "), (" --batch ", b"\xff tree 3\nabc\n", "ref_gate: unexpected batch header ")])
def test_the_ref_gate_refuses_a_verdict(tmp_path, git_says, question, answer, says):
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "a.md").write_text("x")
    who = ["-c", "user.name=a", "-c", "user.email=a@example.invalid"]
    for args in (["init", "-q", "-b", "main"], ["add", "a.md"], [*who, "commit", "-q", "--no-verify", "-m", "x"]):
        subprocess.run(["git", "-C", str(tree), *args], check=True)
    git_says(question, answer, b"", 0)
    p = subprocess.run([sys.executable, "-B", str(REPO / "_tools/ref_gate.py"), str(tree)], capture_output=True, text=True, timeout=60)
    assert p.returncode == 2 and p.stderr.startswith(says) and "refusing to emit a verdict" in p.stderr, p.stdout + p.stderr


def test_the_selftest_of_the_one_writer_gate(git_says):
    git_says(" mv ", b"", b"\xff\n", 1)
    p = subprocess.run([sys.executable, "-B", str(REPO / "guard/one_writer_gate.py"), "--selftest"], capture_output=True, text=True, timeout=120)
    assert p.returncode == 1 and CRASH not in p.stderr and "a rename must be named by both its paths" in p.stdout, p.stdout + p.stderr


def test_the_self_test_of_the_publication_scanner(tmp_path, monkeypatch, capsys):
    (tmp_path / "scan_gate.py").write_bytes((REPO / "_tools/scan_gate.py").read_bytes())
    (tmp_path / "identity_terms.txt").write_text("quagga\n")
    for name in ("scan_allow.tsv", "owner_banned.hashes"):
        (tmp_path / name).write_bytes((REPO / "_tools" / name).read_bytes())
    spec = importlib.util.spec_from_file_location("a_copy_of_the_scanner", tmp_path / "scan_gate.py")
    scanner = importlib.util.module_from_spec(spec)
    monkeypatch.setitem(sys.modules, spec.name, scanner)
    spec.loader.exec_module(scanner)
    child = tmp_path / "child"
    child.write_text("#!/bin/sh\nprintf 'owner-phrase \\377\\n'\nexit 1\n")
    child.chmod(0o755)
    monkeypatch.setattr(sys, "executable", str(child))
    assert scanner.self_test() == 1
    assert "banned_arm=False banned_refuses=False" in capsys.readouterr().out


# ---- no other place ----------------------------------------------------------------------------------------------------
def test_no_program_reads_the_output_of_a_child_as_strict_text():
    """A call with text=True or encoding= has to say what a wrong byte becomes. Two may stop at one: they catch the error.
    "replace" and "ignore" are no answer: two outputs that differ in such a byte become the same text."""
    found, lossy = set(), []
    for path in [*REPO.glob("guard/*.py"), *REPO.glob("_tools/*.py")]:
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call) and ast.unparse(node.func) in ("subprocess.run", "subprocess.Popen", "subprocess.check_output", "run_group"):
                given = {k.arg for k in node.keywords}
                lossy += ["%s: %s" % (path.name, ast.unparse(k.value)) for k in node.keywords
                          if k.arg == "errors" and ast.unparse(k.value) not in ("'surrogateescape'", "'backslashreplace'")]
                if given & {"text", "encoding", "universal_newlines"} and "errors" not in given:
                    found.add(path.relative_to(REPO).as_posix())
    assert found == {"guard/leg_canary.py", "guard/passback_send_check.py"} and lossy == []
