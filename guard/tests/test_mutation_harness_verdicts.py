"""Thin verdict contract: crashes and marker contradictions are not kills."""
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m
TB = "Traceback (most recent call last):\nRuntimeError: planted"
MARKER = m.GUARDS["scrub"][1]

@pytest.mark.parametrize("key,rc,out", [
    ("scrub",1,TB), ("scrub",127,"plain"), ("scrub",-9,"plain"),
    ("scrub",126,"plain"), ("scrub",128,"plain"), ("scrub",137,"plain"),
    ("scrub",2,"plain"), ("scrub",1,MARKER), ("scrub",0,TB),
    ("scrub",0,TB+MARKER), ("prefilter",2,TB),
], ids=["crash","not-found","signal","cannot-exec","128","137","2","marker-1","crash-0","crash-marker-0","prefilter-crash"])
def test_red_error(key,rc,out):
    assert m.classify(key,rc,out)[0] == "ERROR"

@pytest.mark.parametrize("key,rc,out,want", [
    ("prefilter",2,"UNMEASURED","ABSTAINED"), ("scrub",-1,"","ERROR"),
    ("scrub",0,MARKER,"SURVIVED"), ("scrub",0,"plain","ANOMALY"),
    ("scrub",1,"FAIL","KILLED"),
])
def test_green_control(key,rc,out,want):
    assert m.classify(key,rc,out)[0] == want


def test_red_clean_marker_with_traceback():
    assert m.guard_green("scrub", 0, MARKER + "\n" + TB) is False
    assert m.classify("scrub", 0, MARKER + "\n" + TB)[0] == "ERROR"


@pytest.fixture
def tiny_main(monkeypatch, tmp_path, capsys):
    """Exercise the real main while checking each phase's actual sandbox bytes."""
    from subprocess import CompletedProcess

    source = tmp_path / "source"
    (source / "guard").mkdir(parents=True)
    (source / "guard/tiny.py").write_text("value = 1\n")
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    calls, statuses, cleanups = [], [], []
    monkeypatch.setattr(m, "REPO", str(source))
    monkeypatch.setattr(m, "FILES", ["guard/tiny.py"])
    monkeypatch.setattr(m, "GUARDS", {"tiny": ("guard/tiny.py", "TINY OK")})
    monkeypatch.setattr(m, "MUTATIONS", [dict(id="T1", guard="tiny", file="guard/tiny.py",
        old="value = 1", new="value = 2", desc="tiny control", claims="tiny predicate")])
    monkeypatch.setattr(sys, "argv", ["mutation_harness.py"])

    def status(args, cwd):
        assert args == ["git", "status", "--porcelain"]
        assert cwd == str(source)
        statuses.append((args, cwd, ""))
        return CompletedProcess(args, 0, stdout="", stderr="")

    def mkdtemp(*, prefix):
        assert prefix == "mutation_harness_"
        assert not list(sandbox.iterdir())
        return str(sandbox)

    def cleanup(path, *, ignore_errors):
        assert path == str(sandbox)
        assert ignore_errors is True
        cleanups.append(path)

    monkeypatch.setattr(m, "sh", status)
    monkeypatch.setattr(m.tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setattr(m.shutil, "rmtree", cleanup)

    def execute(inject=None):
        def guard(path, key):
            assert path == str(sandbox)
            assert key == "tiny"
            number = len(calls) + 1
            assert number <= 4
            content = (sandbox / "guard/tiny.py").read_text()
            assert content == ("value = 2\n" if number == 2 else "value = 1\n")
            calls.append((number, key, content))
            if number == 2:
                return 1, "FAIL"
            return 0, "TINY OK" + ("\n" + TB if number == inject else "")

        monkeypatch.setattr(m, "run_guard", guard)
        rc = m.main()
        printed = capsys.readouterr().out
        assert len(cleanups) == 1
        assert (sandbox / "guard/tiny.py").read_text() == "value = 1\n"
        return rc, printed, calls, statuses

    return execute


def test_red_main_baseline_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(1)
    assert rc == 2
    assert "BASELINE FAILED" in out
    assert "TINY OK\n" + TB in out
    assert "running 1 mutations:" not in out
    assert calls == [(1, "tiny", "value = 1\n")]
    assert len(statuses) == 1


def test_red_main_restore_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(3)
    assert rc == 2
    assert [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "INTEGRITY ERRORS:" in out
    assert "guard NOT green after restore" in out
    assert "final sweep:" not in out
    assert len(statuses) == 2 and statuses[0] == statuses[1]


def test_red_main_final_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(4)
    assert rc == 2
    assert [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "INTEGRITY ERRORS:" in out
    assert "final sweep: tiny not green on pristine sandbox" in out
    assert "guard NOT green after restore" not in out
    assert len(statuses) == 2 and statuses[0] == statuses[1]


def test_control_clean_marker_and_main(tiny_main):
    assert m.guard_green("tiny", 0, "TINY OK") is True
    assert m.guard_green("tiny", 1, "TINY OK") is False
    assert m.guard_green("tiny", 0, "plain") is False
    rc, out, calls, statuses = tiny_main()
    assert rc == 0
    assert "1 KILLED" in out
    assert calls == [(1, "tiny", "value = 1\n"), (2, "tiny", "value = 2\n"),
                     (3, "tiny", "value = 1\n"), (4, "tiny", "value = 1\n")]
    assert len(statuses) == 2 and statuses[0] == statuses[1]
    assert "INTEGRITY ERRORS:" not in out
