"""A KILLED mutation says which check caught it, and a kill by some other check proves no claim."""
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m  # noqa: E402

# One small guard: it passes while value is 1, else it prints SAYS and exits with STATUS.
GUARD = """import sys
value = 1
if value == 1:
    print('TINY OK')
else:
    print(%r)
    sys.exit(%d)
"""
FORM = m.FAILED_CHECK["cap"]                     # "  FAIL  <name>" with or without "  — <detail>"


@pytest.fixture
def run(monkeypatch, tmp_path, capsys):
    """The real main() over guards of its own. Each mutation is (id, guard, expect); guards is
    {name: (what it prints when it fails, its exit status)}."""
    def execute(guards, mutations, looks=("", "")):
        (tmp_path / "guard").mkdir()
        for name, (says, status) in guards.items():
            (tmp_path / ("guard/%s.py" % name)).write_text(GUARD % (says, status))
        looks = iter(looks)
        monkeypatch.setattr(m, "sh", lambda *a, **k: subprocess.CompletedProcess([], 0, next(looks), ""))
        monkeypatch.setattr(m, "REPO", str(tmp_path))
        monkeypatch.setattr(m, "GUARDS", {name: ("guard/%s.py" % name, "TINY OK") for name in guards})
        monkeypatch.setattr(m, "FILES", ["guard/%s.py" % name for name in guards])
        monkeypatch.setattr(m, "FAILED_CHECK", dict.fromkeys(guards, FORM))
        monkeypatch.setattr(m, "MUTATIONS", [
            m.M(mid, guard, "guard/%s.py" % guard, "d", "the claim of " + mid, "value = 1\n", "value = 2\n", expect)
            for mid, guard, expect in mutations])
        monkeypatch.setattr(sys, "argv", ["mutation_harness.py"])
        return m.main(), capsys.readouterr().out
    return execute


def counts(named, other, unnamed):
    return ("  of the KILLED: %d caught by the named check · %d only by another check"
            " · %d check not named (claim not proven)\n" % (named, other, unnamed))


@pytest.mark.parametrize("says,expect", [
    ("  FAIL  alpha", "alpha"),
    ("  FAIL  alpha  — got 3", "alpha"),
    ("  FAIL  beta\n  FAIL  alpha", "alpha"),
    ("  FAIL  beta\n  FAIL  alpha  — got 3", ("alpha", "beta")),
], ids=["bare", "with-detail", "one-of-two-that-failed", "both-named"])
def test_caught_by_the_named_check(run, says, expect):
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == 0 and counts(1, 0, 0) in out, out
    assert "killed     T1    [tiny] d  · by the named check\n" in out
    assert "caught by the named check: T1\n" in out
    assert "CAUGHT ONLY BY ANOTHER CHECK" not in out and "CHECK NOT NAMED" not in out


@pytest.mark.parametrize("says,expect,missed,failed", [
    ("  FAIL  beta", "alpha", "alpha", "beta"),
    ("  FAIL  beta  — alpha did not fail", "alpha", "alpha", "beta"),
    ("  PASS  alpha\n  FAIL  beta", "alpha", "alpha", "beta"),
    ("  FAIL  beta\nFAILED (2): alpha, beta\nalpha\n   FAIL  alpha\nx  FAIL  alpha", "alpha", "alpha", "beta"),
    ("  FAIL  alpha and more", "alpha", "alpha", "alpha and more"),
    ("  FAIL  not alpha", "alpha", "alpha", "not alpha"),
    ("  FAIL  alpha", "alpha and more", "alpha and more", "alpha"),
    ("  FAIL  alpha", ("alpha", "beta"), "beta", "alpha"),
], ids=["another", "in-the-detail", "it-passed", "in-other-lines", "longer-name", "longer-name-at-its-end",
        "shorter-name", "one-of-two-named"])
def test_caught_only_by_another_check_is_a_finding(run, says, expect, missed, failed):
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == 1 and "1 KILLED · 0 SURVIVED\n" + counts(0, 1, 0) in out, out
    assert ("\n  CAUGHT ONLY BY ANOTHER CHECK  T1  [tiny]  d\n"
            "            guard property it leaves unproven: the claim of T1\n"
            "            named, did not fail: %s\n"
            "            failed: %s\n" % (missed, failed)) in out, out
    assert "caught by the named check: " not in out


@pytest.mark.parametrize("says,expect,why", [
    ("  FAIL  alpha", (), "no `expect`; failed: alpha"),
    ("  FAIL  a\n  FAIL  b\n  FAIL  c\n  FAIL  d\n  FAIL  e", (), "no `expect`; failed: a | b | c | and 2 more"),
    ("FAIL", "alpha", "the guard printed no failed check"),
    ("FAILED (1): alpha", "alpha", "the guard printed no failed check"),
    ("", "alpha", "the guard printed no failed check"),
], ids=["no-expect", "no-expect-many", "other-form", "summary-only", "silent"])
def test_check_not_named_is_shown_and_leaves_the_status(run, says, expect, why):
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == 0 and "1 KILLED · 0 SURVIVED\n" + counts(0, 0, 1) in out, out
    assert "killed     T1    [tiny] d  · check not named\n" in out
    assert "    T1  [tiny]  %s\n" % why in out
    assert "caught by the named check: " not in out


@pytest.mark.parametrize("says,status", [
    ("  FAIL  alpha\nTraceback (most recent call last):", 1), ("  FAIL  alpha\nTINY OK", 1),
    ("  FAIL  alpha", 2), ("  FAIL  alpha", 0), ("  FAIL  alpha", 127),
], ids=["traceback", "marker", "exit-2", "exit-0", "exit-127"])
def test_a_run_that_is_no_kill_is_not_made_one_by_the_name(run, says, status):
    rc, out = run({"tiny": (says, status)}, [("T1", "tiny", "alpha")])
    assert rc == 1 and "0 KILLED · 0 SURVIVED · 1 abstained/anomaly/error\n" + counts(0, 0, 0) in out, out
    assert "named check\n" not in out and "check not named\n" not in out and "ANOTHER CHECK" not in out


def test_the_cross_sweep_credits_a_guard_and_no_named_check(run, monkeypatch):
    """T1 survives its own guard. The other guard goes red on it, in a check with the very name."""
    guards = {"tiny": ("TINY OK", 0), "other": ("  FAIL  alpha", 1)}
    real = m.run_guard

    def run_guard(sandbox, key):                 # the other guard reads the file that T1 changes
        if key == "other" and "value = 2" in Path(sandbox, "guard/tiny.py").read_text():
            return 1, "  FAIL  alpha\n"
        return real(sandbox, key)
    monkeypatch.setattr(m, "run_guard", run_guard)
    rc, out = run(guards, [("T1", "tiny", "alpha")])
    assert rc == 1 and "0 KILLED · 1 SURVIVED\n" + counts(0, 0, 0) in out, out
    assert "caught by other guard(s): other\n" in out and "caught elsewhere: other\n" in out


def test_the_statuses_2_and_3_win_over_the_finding(run, monkeypatch):
    guards, both = {"tiny": ("  FAIL  beta", 1)}, [("T1", "tiny", "alpha"), ("T2", "tiny", "alpha")]
    real = m.guard_green
    seen = []
    monkeypatch.setattr(m, "guard_green", lambda *a: real(*a) and (seen.append(a) or len(seen) != 3))
    rc, out = run(guards, both)                  # the third clean run is the control after T2
    assert rc == 2 and "INTEGRITY ERRORS:" in out and "1 KILLED" in out, out
    assert counts(0, 1, 0) in out and "CAUGHT ONLY BY ANOTHER CHECK  T1" in out


def test_a_changed_working_tree_still_wins(run):
    rc, out = run({"tiny": ("  FAIL  beta", 1)}, [("T1", "tiny", "alpha")], looks=("", "?? new\n"))
    assert rc == 3 and "SCOREBOARD" not in out, out


# --- the forms -----------------------------------------------------------------------------------

@pytest.mark.parametrize("guard,out,names", [
    ("cascade", "  FAIL  score_p == gate (>=, not >)   got=(False, 5) want=(True, 9)\n\nFAILED 1: x", ["score_p == gate (>=, not >)"]),
    ("motion", "[3] FAIL-OPEN — zoom\n  FAIL  zoom -> STATIC (fail-open)\n  PASS  b  — c", ["zoom -> STATIC (fail-open)"]),
    ("semantic", "  FAIL  a, b  — got [1]\n  FAIL  c  — d  — e\n", ["a, b", "c"]),
    ("spread", "  FAIL a (10 outranks 9s) — span 25%\n  OK   b\n\nFAIL: c, d", ["a (10 outranks 9s)"]),
    ("prefilter", "  FAIL TEETH: a == 0 — kept=8\n  ✗ TEETH: b — kept=8", ["TEETH: a == 0"]),
    ("fetch_gate", "  FAIL test_a: AssertionError: x\n  branch 1: test_b: y\n  FAIL fails CLOSED (verdict=scan-error:X)\n"
                   "  FAIL a payload\n  ok   test_c", ["test_a", "fails CLOSED", "a payload"]),
    ("honesty_stop_gate", "SELF-TEST FAIL: a — BLOCK — expected BLOCK, got PASS\nSELF-TEST FAIL: b: # <<EOF\nc — expected PASS, "
                          "got BLOCK\nSELF-TEST FAIL: d — predicate false\nSELF-TEST PASS: 3/3 cases",
     ["a — BLOCK", "b: # <<EOF\nc", "d"]),
    ("org_lint", "  FAIL  test_a: selftest red:\n  FAIL  a stray must be named (rc=0)\n  ok    test_b\nRESULT: 1 check(s) RED", ["test_a"]),
    ("scrub", "  FAIL  test_a:   FAIL  [x/y] did not flag its plant\n  FAIL  [x/z] test_b: c\n  FAIL  test_a_longer: ", ["test_a", "test_a_longer"]),
    ("brief", "  FAIL  test_a[square bracket]: x\n  FAIL  test_a: y\n  FAIL  test_a: z", ["test_a[square bracket]", "test_a"]),
    ("a guard without a form", "  FAIL  test_a: x", []),
], ids=lambda v: v if isinstance(v, str) and len(v) < 23 else "")
def test_each_guards_own_form(guard, out, names):
    assert m.failed_checks(guard, out) == names


def test_every_guard_of_the_harness_has_a_form():
    assert set(m.FAILED_CHECK) == set(m.GUARDS)


# --- --verify-anchors ----------------------------------------------------------------------------

SCRIPT = '''# only a comment: gone
def test_function(): pass
check("in one piece", True)
check("in two "
      "pieces", True)
check(f"at the limit ({3 + 1}) is dropped", True)
print(f"{1} — {2}")
'''


@pytest.fixture
def anchors(monkeypatch, tmp_path, capsys):
    def execute(expect, script=SCRIPT, form=True):
        (tmp_path / "code.py").write_text("value = 1\n")
        if script is not None:
            (tmp_path / "tiny.py").write_text(script)
        monkeypatch.setattr(m, "REPO", str(tmp_path))
        monkeypatch.setattr(m, "GUARDS", {"tiny": ("tiny.py", "TINY OK")})
        monkeypatch.setattr(m, "FAILED_CHECK", {"tiny": FORM} if form else {})
        monkeypatch.setattr(m, "MUTATIONS", [m.M("T1", "tiny", "code.py", "d", "c", "value = 1", "value = 2", expect)])
        return m.verify_anchors(), capsys.readouterr().out
    return execute


@pytest.mark.parametrize("name", ["test_function", "in one piece", "in two pieces", "at the limit (4) is dropped",
                                  "at the limit (5) is dropped"])     # the last: a value is not compared
def test_a_name_that_is_written_in_the_script(anchors, name):
    rc, out = anchors(name)
    assert rc == 0 and "all anchors bind exactly once\n  all 1 named check(s) are written" in out, out


@pytest.mark.parametrize("name", ["gone", "test_func", "one piece", "in one piece or two", "at the limit (4) is kept",
                                  "at the limit (4) is dropped twice", "3 — 4"])
def test_a_name_that_is_not_there_is_reported(anchors, name):
    rc, out = anchors(("in one piece", name))
    assert rc == 1 and "T1     named check is not written in tiny.py: %s\n" % name in out, out
    assert "1 named check(s) not found" in out and "all anchors bind" not in out


def test_a_name_for_a_guard_without_a_form_is_reported(anchors):
    rc, out = anchors("in one piece", form=False)
    assert rc == 1 and "guard tiny has no form in failed_checks()" in out, out


@pytest.mark.parametrize("script", [None, "def broken(:\n"], ids=["missing", "not-python"])
def test_a_script_that_cannot_be_read_is_unmeasured(anchors, script):
    rc, out = anchors("in one piece", script=script)
    assert rc == 2 and "tiny.py: UNREADABLE" in out and "UNMEASURED" in out, out


def test_control_without_expect_the_script_is_not_read(anchors):
    assert anchors((), script=None)[0] == 0


@pytest.mark.parametrize("guard", sorted({x["guard"] for x in m.MUTATIONS if m.expected(x)}))
def test_a_renamed_check_of_a_shipped_guard_is_found(monkeypatch, tmp_path, capsys, guard):
    """Each guard's script with one named check renamed, read the way --verify-anchors reads it."""
    mutation = next(x for x in m.MUTATIONS if x["guard"] == guard and m.expected(x))
    name = m.expected(mutation)[0]
    rel = m.NAMES_IN.get(guard, m.GUARDS[guard][0])
    source = Path(m.REPO, rel).read_text(encoding="utf-8")
    assert m.names_written_in(source)(name)
    renamed = source.replace(name, name + "_now")
    assert renamed != source and not m.names_written_in(renamed)(name)


# --- the sandbox ---------------------------------------------------------------------------------

def test_the_brief_guard_is_green_in_the_sandbox(tmp_path):
    """It reads guard/README.md. Without that file no full run got past the baseline."""
    for rel in m.FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(Path(m.REPO, rel).read_text(encoding="utf-8"), encoding="utf-8")
    rc, out = m.run_guard(str(tmp_path), "brief")
    assert m.guard_green("brief", rc, out), out[-1500:]
