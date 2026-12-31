"""A KILLED mutation says which check caught it, and a kill by some other check proves no claim."""
import ast
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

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
    def execute(guards, mutations, looks=("", ""), forms=None):
        monkeypatch.setattr(m.tempfile, "tempdir", str(tmp_path))
        (tmp_path / "guard").mkdir()
        for name, (says, status) in guards.items():
            (tmp_path / ("guard/%s.py" % name)).write_text(GUARD % (says, status))
        looks = iter(looks)
        monkeypatch.setattr(m, "sh", lambda *a, **k: subprocess.CompletedProcess([], 0, next(looks), ""))
        monkeypatch.setattr(m, "REPO", str(tmp_path))
        monkeypatch.setattr(m, "GUARDS", {name: ("guard/%s.py" % name, "TINY OK") for name in guards})
        monkeypatch.setattr(m, "FILES", ["guard/%s.py" % name for name in guards])
        monkeypatch.setattr(m, "FAILED_CHECK", dict.fromkeys(guards, FORM) if forms is None else forms)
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
    if expect == ("alpha", "beta"):
        assert "also failed" not in out


def test_a_named_kill_lists_every_extra_failure(run):
    says = "".join("  FAIL  %s\n" % n for n in ("a", "b", "c", "d", "e", "##[f]"))
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", "b")])
    assert rc == 0 and counts(1, 0, 0) in out, out
    assert "T1  [tiny]  also failed: a | c | d | e | ##\\x5bf]\n" in out, out
    assert "##[" not in out


@pytest.mark.parametrize("says,expect,missed,failed", [
    ("  FAIL  beta", "alpha", "alpha", "beta"),
    ("  FAIL  beta  — alpha did not fail", "alpha", "alpha", "beta"),
    ("  PASS  alpha\n  FAIL  beta", "alpha", "alpha", "beta"),
    ("  FAIL  beta\nFAILED (2): alpha, beta\nalpha\n   FAIL  alpha\nx  FAIL  alpha", "alpha", "alpha", "beta"),
    ("  FAIL  alpha and more", "alpha", "alpha", "alpha and more"),
    ("  FAIL  not alpha", "alpha", "alpha", "not alpha"),
    ("  FAIL  alpha", "alpha and more", "alpha and more", "alpha"),
], ids=["another", "in-the-detail", "it-passed", "in-other-lines", "longer-name", "longer-name-at-its-end",
        "shorter-name"])
def test_caught_only_by_another_check_is_a_finding(run, says, expect, missed, failed):
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == 1 and "1 KILLED · 0 SURVIVED\n" + counts(0, 1, 0) in out, out
    assert ("\n  CAUGHT ONLY BY ANOTHER CHECK  T1  [tiny]  d\n"
            "            guard property it leaves unproven: the claim of T1\n"
            "            named, failed: none\n"
            "            named, did not fail: %s\n"
            "            other checks that failed: %s\n" % (missed, failed)) in out, out
    assert "killed     T1    [tiny] d  · ONLY BY ANOTHER CHECK ⚠\n" in out
    assert "caught by the named check: " not in out


@pytest.mark.parametrize("says,expect,hit,missed,others", [
    ("  FAIL  alpha", ("alpha", "beta"), "alpha", "beta", "none"),
    ("  FAIL  gamma\n  FAIL  beta", ("alpha", "beta", "delta"), "beta", "alpha | delta", "gamma"),
], ids=["one-of-two", "one-of-three-and-another"])
def test_some_of_the_named_checks_is_the_same_finding_with_a_label_of_its_own(run, says, expect, hit, missed, others):
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == 1 and "1 KILLED · 0 SURVIVED\n" + counts(0, 1, 0) in out, out
    assert ("\n  CAUGHT BY ONLY SOME OF THE NAMED CHECKS  T1  [tiny]  d\n"
            "            guard property it leaves unproven: the claim of T1\n"
            "            named, failed: %s\n"
            "            named, did not fail: %s\n"
            "            other checks that failed: %s\n" % (hit, missed, others)) in out, out
    assert "killed     T1    [tiny] d  · BY ONLY SOME OF THE NAMED CHECKS ⚠\n" in out
    assert "ONLY BY ANOTHER CHECK" not in out and "caught by the named check: " not in out


@pytest.mark.parametrize("says,expect,why,status", [
    ("  FAIL  alpha", (), "no `expect`; failed: alpha", 0),
    ("  FAIL  a\n  FAIL  b\n  FAIL  c\n  FAIL  d\n  FAIL  e", (), "no `expect`; failed: a | b | c | and 2 more", 0),
    ("FAIL", (), "no failed check was recognised in the expected form", 0),
    ("FAIL", "alpha", "no failed check was recognised in the expected form", 1),
    ("FAILED (1): alpha", "alpha", "no failed check was recognised in the expected form", 1),
    ("", "alpha", "no failed check was recognised in the expected form", 1),
], ids=["no-expect", "no-expect-many", "no-expect-other-form", "other-form", "summary-only", "silent"])
def test_check_not_named_is_shown_and_is_a_finding_for_a_named_check(run, says, expect, why, status):
    """A mutation that names no check claims none. One that names a check has not shown that it failed."""
    rc, out = run({"tiny": (says, 1)}, [("T1", "tiny", expect)])
    assert rc == status and "1 KILLED · 0 SURVIVED\n" + counts(0, 0, 1) in out, out
    assert "killed     T1    [tiny] d  · check not named\n" in out
    assert "    T1  [tiny]  %s\n" % why in out
    assert "caught by the named check: " not in out


@pytest.mark.parametrize("expect,status", [("alpha", 1), ((), 0)], ids=["expect", "no-expect"])
def test_a_guard_without_a_form_is_the_reason_that_is_given(run, expect, status):
    """The line said that the guard printed no failed check, and it had printed one. --verify-anchors knew."""
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", expect)], forms={})
    assert rc == status and counts(0, 0, 1) in out, out
    assert "    T1  [tiny]  guard tiny has no form in failed_checks(), so no name can match\n" in out, out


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


@pytest.mark.parametrize("caught", [False, True])
def test_cross_sweep_names_guards_without_a_result(run, monkeypatch, caught):
    answers = {"broken": (127, ""), "prefilter": (2, "UNMEASURED"), "silent": (0, "")}
    if caught:
        answers["other"] = (1, "FAIL")
    real = m.run_guard

    def guard(sandbox, key):
        if key in answers and "value = 2" in Path(sandbox, "guard/tiny.py").read_text():
            return answers[key]
        return real(sandbox, key)

    monkeypatch.setattr(m, "run_guard", guard)
    rc, out = run(dict.fromkeys(["tiny", *answers], ("TINY OK", 0)), [("T1", "tiny", "alpha")])
    assert rc == 1 and "NO guard" not in out, out
    sweep, board = out.split("SCOREBOARD")
    gaps = " · no result: broken (ERROR), prefilter (ABSTAINED), silent (ANOMALY)\n"
    assert ("  T1    " + ("caught by other guard(s): other" if caught else "inconclusive") + gaps) in sweep, out
    assert ("            caught elsewhere: " + ("other" if caught else "unknown") + gaps) in board, out


@pytest.mark.parametrize("caught", [False, True])
def test_a_sweep_that_a_failed_clean_up_ends_keeps_what_it_saw(run, monkeypatch, caught):
    """The answers of the guards before it were dropped, and the report said "not measured"."""
    answers = {"broken": (127, ""), **({"other": (1, "FAIL")} if caught else {})}
    asked, after, real, remove = [], [], m.run_guard, m.shutil.rmtree

    def removed(sandbox, **how):
        after.append(Path(sandbox, "guard/tiny.py").read_text() == (Path(m.REPO) / "guard/tiny.py").read_text())
        remove(sandbox, **how)

    def guard(sandbox, key):
        if "stuck" in asked:
            after.append(key)
        if key != "tiny" and "value = 2" in Path(sandbox, "guard/tiny.py").read_text():
            asked.append(key)
            if key == "stuck":
                raise m.CleanupFailed("clean-up after guard stuck failed")
            return answers[key]
        return real(sandbox, key)

    monkeypatch.setattr(m, "run_guard", guard)
    monkeypatch.setattr(m.shutil, "rmtree", removed)
    rc, out = run(dict.fromkeys(["tiny", *answers, "stuck", "late", "last"], ("TINY OK", 0)),
                  [("T1", "tiny", "alpha"), ("T2", "tiny", "alpha")])
    assert rc == 2 and asked == [*answers, "stuck"] and "NO guard" not in out, out
    assert after == [True]                                             # no further guard, and the fault was out again
    sweep, board = out.split("SCOREBOARD")
    gaps = " · no result: broken (ERROR), stuck (clean-up failed), late (not run), last (not run)\n"
    assert ("  T1    " + ("caught by other guard(s): other" if caught else "inconclusive") + gaps) in sweep, out
    assert ("            caught elsewhere: " + ("other" if caught else "unknown") + gaps) in board, out
    assert board.count("caught elsewhere: not measured\n") == 1        # T2 was not swept
    assert "clean-up after guard stuck failed. The sandbox may still change, so the run stopped there; " \
           "2 of 2 mutations were judged before it" in board, out


@pytest.fixture
def unstartable(monkeypatch):
    """The run of a guard whose name fits `when(name, mutated)` cannot be started."""
    def plan(when):
        real = m.run_group

        def run_group(cmd, timeout, **popen):
            mutated = any("value = 2" in p.read_text() for p in Path(popen["cwd"], "guard").glob("*.py"))
            if when(Path(cmd[-1]).stem, mutated):
                raise BlockingIOError(11, "Resource temporarily unavailable")
            return real(cmd, timeout, **popen)
        monkeypatch.setattr(m, "run_group", run_group)
    return plan


COULD_NOT = "guard could not be run (BlockingIOError: [Errno 11] Resource temporarily unavailable)"


def test_a_guard_that_cannot_be_started_is_an_error_of_that_mutation(run, unstartable):
    """The run ended in a traceback with exit 1, the status of a surviving fault, and without a scoreboard."""
    unstartable(lambda name, mutated: mutated and name == "tiny")
    rc, out = run({"other": ("  FAIL  alpha", 1), "tiny": ("  FAIL  alpha", 1)},
                  [("T1", "other", "alpha"), ("T2", "tiny", "alpha"), ("T3", "other", "alpha")])
    assert "SCOREBOARD  3 mutations · 2 KILLED · 0 SURVIVED · 1 abstained/anomaly/error" in out, out
    assert "ERROR  T2  [tiny]  d  — " + COULD_NOT in out.split("SCOREBOARD")[1], out
    assert rc == 1 and "caught by the named check: T1, T3" in out, out


def test_a_guard_that_cannot_be_started_again_after_the_restore_is_an_integrity_error(run, unstartable):
    seen = []
    unstartable(lambda name, mutated: seen.append(mutated) or (not mutated and True in seen))
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", "alpha")])
    assert rc == 2 and "0 KILLED" in out and "INTEGRITY ERRORS:" in out, out
    assert "T1: guard NOT green after restore — " + COULD_NOT in out and "rc=" not in out.split("SCOREBOARD")[1], out


def test_a_guard_that_cannot_be_started_in_the_sweep_is_named_there(run, unstartable):
    unstartable(lambda name, mutated: mutated and name == "stuck")
    rc, out = run(dict.fromkeys(["tiny", "stuck", "late"], ("TINY OK", 0)), [("T1", "tiny", "alpha")])
    assert rc == 1 and "caught elsewhere: unknown · no result: stuck (ERROR: " + COULD_NOT + ")\n" in out, out
    assert "NO guard" not in out, out


def test_a_guard_that_cannot_be_started_at_first_stops_the_run(run, unstartable):
    unstartable(lambda name, mutated: True)
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", "alpha")])
    assert rc == 2 and "  ?     tiny: " + COULD_NOT + "\n" in out and "SCOREBOARD" not in out, out
    assert "does not reproduce the clean tree" not in out and "UNMEASURED" in out, out


def test_the_reason_for_no_answer_on_the_mutant_outlives_a_failed_restore(run, monkeypatch):
    real, runs = m.run_group, []

    def run_group(cmd, timeout, **popen):
        runs.append(cmd)
        if len(runs) == 2:                                                   # the mutant of T1
            raise BlockingIOError(11, "Resource temporarily unavailable")
        if len(runs) == 3:                                                   # the restored file
            raise PermissionError(13, "Permission denied")
        return real(cmd, timeout, **popen)
    monkeypatch.setattr(m, "run_group", run_group)
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", "alpha")])
    assert rc == 2 and ("ERROR  T1  [tiny]  d  — clean re-verify failed — guard could not be run "
                        "(PermissionError: [Errno 13] Permission denied); on the mutant: " + COULD_NOT + "\n") in out, out


def test_a_guard_that_cannot_be_started_in_the_last_sweep_is_an_integrity_error(run, unstartable):
    runs = []
    unstartable(lambda name, mutated: runs.append(name) or len(runs) > 3)    # baseline, mutant, restore
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", "alpha")])
    assert "caught by the named check: T1" in out and len(runs) == 4, out
    assert rc == 2 and "final sweep: tiny not green on pristine sandbox — " + COULD_NOT in out, out


def test_a_guard_whose_run_fails_after_its_start_stops_the_harness(run, monkeypatch):
    """What it started may still be there, so it is not a guard that could not be run."""
    real, runs = m._stop_group, []

    def stop(proc):
        real(proc)
        runs.append(proc)
        if len(runs) == 2:                                                   # the mutant of T1
            raise OSError(5, "Input/output\n::error error")
        return ""
    monkeypatch.setattr(m, "_stop_group", stop)
    rc, out = run({"tiny": ("  FAIL  alpha", 1)}, [("T1", "tiny", "alpha"), ("T2", "tiny", "alpha")])
    assert rc == 2 and len(runs) == 2 and "could not be run" not in out, out
    assert ("guard tiny was started, but its run did not end as it should "
            "(OSError: [Errno 5] Input/output\\n::error error)") in out and "0 of 2 mutations were judged" in out, out


@pytest.mark.parametrize("says,expect,others", [
    ("alpha w x y z", ("alpha", "beta"), "w | x | y | z"), ("v w x y z", "alpha", "v | w | x | y | z")], ids=["partly", "other"])
def test_a_kill_that_leaves_a_named_check_open_lists_every_other_failure(run, says, expect, others):
    rc, out = run({"tiny": ("\n".join("  FAIL  " + n for n in says.split()), 1)}, [("T1", "tiny", expect)])
    assert rc == 1 and "            other checks that failed: %s\n" % others in out, out


def test_survivor_reports_the_declaration_and_the_observed_pass(run):
    rc, out = run({"tiny": ("TINY OK", 0), "other": ("TINY OK", 0)}, [("T1", "tiny", "alpha")])
    assert rc == 1 and "caught by NO guard at all" in out and "caught elsewhere: NO guard" in out, out
    assert "declared target: the claim of T1\n            observed: tiny passed on the mutant\n" in out, out
    assert "vacuous" not in out and "no result" not in out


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

# Guards that print failed checks in the same form share their examples: (output, the names in it).
EXAMPLES = [
    (["cascade"], [
        ("  FAIL  score_p == gate (>=, not >)   got=(False, 5) want=(True, 9)\n\nFAILED 1: x", ["score_p == gate (>=, not >)"])]),
    (["cap", "motion", "semantic"], [
        ("[3] FAIL-OPEN — zoom\n  FAIL  zoom -> STATIC (fail-open)\n  PASS  b  — c", ["zoom -> STATIC (fail-open)"]),
        ("  FAIL  a, b — c  — got [1]\n  FAIL  d  — e  — f\n", ["a, b — c", "d"])]),
    (["spread", "prefilter"], [
        ("  FAIL a (10 outranks 9s) — span 25%\n  OK   b\n\nFAIL: c, d", ["a (10 outranks 9s)"]),
        ("  FAIL TEETH: a == 0 — kept=8\n  ✗ TEETH: b — kept=8", ["TEETH: a == 0"])]),
    (["fetch_gate"], [
        ("  FAIL test_a: AssertionError: x\n  branch 1: test_b: y\n  FAIL fails CLOSED (verdict=scan-error:X)\n"
         "  FAIL a payload\n  ok   test_c", ["test_a", "fails CLOSED", "a payload"])]),
    (["honesty_stop_gate"], [
        ("SELF-TEST FAIL: a — BLOCK — expected BLOCK, got PASS\nSELF-TEST FAIL: b: # <<EOF\nc — expected PASS, "
         "got BLOCK\nSELF-TEST FAIL: d — predicate false\nSELF-TEST PASS: 3/3 cases", ["a — BLOCK", "b: # <<EOF\nc", "d"]),
        ("SELF-TEST FAIL: incomplete diagnostic\nSELF-TEST FAIL: a — expected BLOCK, got PASS", ["a"]),
        ("SELF-TEST FAIL: incomplete — BLOCK\nmore\nSELF-TEST FAIL: b: # <<EOF\nc — BLOCK — expected BLOCK, got PASS\n"
         "SELF-TEST FAIL: cut off", ["b: # <<EOF\nc — BLOCK"])]),
    (["txn_mode", "scrub", "pid_bind", "population", "one_writer", "reader", "reconcile", "brief", "curation",
      "org_lint", "roster", "leg_failure", "leg_refusal", "pseudo", "hook_allow", "omission", "target", "outcome", "disclosure"], [
        ("  FAIL  test_a: selftest red:\n  FAIL  a stray must be named (rc=0)\n  ok    test_b\nRESULT: 1 check(s) RED", ["test_a"]),
        ("  FAIL  test_a:   FAIL  [x/y] did not flag its plant\n  FAIL  [x/z] test_b: c\n  FAIL  test_a_longer: ",
         ["test_a", "test_a_longer"]),
        ("  FAIL  test_a[square bracket]: x\n  FAIL  test_a: y\n  FAIL  test_a: z", ["test_a[square bracket]", "test_a"])]),
]


@pytest.mark.parametrize("guard,out,names", [
    pytest.param(guard, out, names, id="%s-%d" % (guard, number))
    for guards, examples in EXAMPLES for guard in guards for number, (out, names) in enumerate(examples, 1)])
def test_each_guards_own_form(guard, out, names):
    assert m.failed_checks(guard, out) == names


# Lines that are almost in the form: the right words, one blank too few or too many. None of them names a check.
ALMOST = [
    (["cascade"], ["  FAIL a   got=1 want=2", " FAIL  a   got=1 want=2", "   FAIL  a   got=1 want=2",
                   "  FAIL   a   got=1 want=2", "  FAIL  a  got=1 want=2", "  FAIL  a   got=1want=2"]),
    (["cap", "motion", "semantic"], ["  FAIL a", " FAIL  a", "   FAIL  a", "  FAIL   a", "  FAIL a  — b"]),
    (["spread", "prefilter"], ["  FAIL  a", " FAIL a", "   FAIL a", "  FAILa", "  FAIL  a — b"]),
    (["fetch_gate"], ["  FAIL  a", " FAIL a", "   FAIL a", "  FAILa", "  FAIL  a: b", "  FAIL  a (verdict=b)"]),
    (["honesty_stop_gate"], ["SELF-TEST  FAIL: a — predicate false", " SELF-TEST FAIL: a — predicate false",
                             "SELF-TEST FAIL:a — predicate false", "SELF-TEST FAIL: a —  predicate false",
                             "SELF-TEST FAIL: a— predicate false", "SELF-TEST FAIL: a — expected BLOCK,got PASS",
                             # Each of its three forms without one of its blanks, whichever it is.
                             *(form[:at] + form[at + 1:] for end in (
                                 "predicate false", "expected BLOCK, got PASS", "expected PASS, got BLOCK")
                               for form in ["SELF-TEST FAIL: a — " + end] for at, char in enumerate(form) if char == " ")]),
    (["txn_mode", "scrub", "pid_bind", "population", "one_writer", "reader", "reconcile", "brief", "curation",
      "org_lint", "roster", "leg_failure", "leg_refusal", "pseudo", "hook_allow", "omission", "target", "outcome", "disclosure"],
     ["  FAIL test_a: b", " FAIL  test_a: b", "   FAIL  test_a: b", "  FAIL   test_a: b", "  FAIL  test_a:b",
      "  FAIL  test_a : b"]),
]


@pytest.mark.parametrize("guard,line", [pytest.param(guard, line, id="%s-%d" % (guard, number))
                                        for guards, lines in ALMOST for guard in guards
                                        for number, line in enumerate(lines, 1)])
def test_a_line_that_is_almost_in_the_form_names_no_check(guard, line):
    assert m.failed_checks(guard, line) == []


@pytest.mark.parametrize("guard,name", [
    *((guard, name) for guard in ("cap", "motion", "semantic") for name in ("a — b", "a  —b")),
    *((guard, name) for guard in ("spread", "prefilter") for name in ("a— b", "a —b")),
    ("fetch_gate", "a:b"), ("fetch_gate", "a(verdict=b)")])
def test_a_detail_that_is_almost_in_the_form_stays_in_the_name(guard, name):
    """A blank is missing before or after the sign that ends the name, so the line does not name the check a."""
    start = "  FAIL  " if guard in ("cap", "motion", "semantic") else "  FAIL "
    assert m.failed_checks(guard, start + name) == [name]


def test_every_guard_of_the_harness_has_a_form_and_an_example():
    assert sorted(guard for guards, _lines in ALMOST for guard in guards) == sorted(m.GUARDS)
    shown = [guard for guards, _examples in EXAMPLES for guard in guards]
    assert sorted(shown) == sorted(m.GUARDS) and set(m.FAILED_CHECK) == set(m.GUARDS)


def test_a_guard_without_a_form_has_no_names():
    assert m.failed_checks("a guard without a form", "  FAIL  test_a: x") == []


# --- --verify-anchors ----------------------------------------------------------------------------

SCRIPT = '''# only a comment: gone
def test_function(): pass
check("in one piece", True)
check("in two "
      "pieces", True)
check(f"at the limit ({3 + 1}) is dropped", True)
print(f"{1} — {2}")
check(f"{3}items", True)
print(f"{4}boxes {'full' if 5 else 'empty'} {6:>width}")
'''


@pytest.fixture
def anchors(monkeypatch, tmp_path, capsys):
    def execute(expect, script=SCRIPT, form=True, code=b"value = 1\n"):
        (tmp_path / "code.py").write_bytes(code)
        if script is not None:
            (tmp_path / "tiny.py").write_bytes(script if isinstance(script, bytes) else script.encode())
        monkeypatch.setattr(m, "REPO", str(tmp_path))
        monkeypatch.setattr(m, "GUARDS", {"tiny": ("tiny.py", "TINY OK")})
        monkeypatch.setattr(m, "FAILED_CHECK", {"tiny": FORM} if form else {})
        monkeypatch.setattr(m, "MUTATIONS", [m.M("T1", "tiny", "code.py", "d", "c", "value = 1", "value = 2", expect)])
        return m.verify_anchors(), capsys.readouterr().out
    return execute


@pytest.mark.parametrize("name", ["test_function", "in one piece", "in two pieces", "at the limit (4) is dropped",
                                  "at the limit (5) is dropped", "3items"])     # a value is not compared
def test_a_name_that_is_written_in_the_script(anchors, name):
    rc, out = anchors(name)
    assert rc == 0 and "all anchors bind exactly once\n  all 1 named check(s) are written" in out, out


@pytest.mark.parametrize("name", ["gone", "test_func", "one piece", "in one piece or two", "at the limit (4) is kept",
                                  "at the limit (4) is dropped twice", "3 — 4", "items", "boxes ", "full", ">width",
                                  ") is dropped"])
def test_a_name_that_is_not_there_is_reported(anchors, name):
    rc, out = anchors(("in one piece", name))
    assert rc == 1 and "T1     named check is not written in tiny.py: %s\n" % name in out, out
    assert "1 named check(s) not found" in out and "all anchors bind" not in out


@pytest.mark.parametrize("name", ["any name", ""], ids=["any-name", "empty-name"])
@pytest.mark.parametrize("call", ['check(f"{7}", True)', 'check(f"{8} {9}", True)', 'check(f"", True)'])
def test_an_f_string_without_fixed_text_is_no_name(anchors, call, name):
    rc, out = anchors(name, script=call + "\n")
    assert rc == 1 and "named check is not written in tiny.py: %s\n" % name in out, out


def test_a_name_for_a_guard_without_a_form_is_reported(anchors):
    rc, out = anchors("in one piece", form=False)
    assert rc == 1 and "guard tiny has no form in failed_checks()" in out, out


@pytest.mark.parametrize("script", [None, "def broken(:\n", b"check('in one piece \xe9', True)\n", b"x = 1\0\n"],
                         ids=["missing", "not-python", "not-utf-8", "nul-byte"])
def test_a_script_that_cannot_be_read_is_unmeasured(anchors, script):
    rc, out = anchors("in one piece", script=script)
    assert rc == 2 and "tiny.py: UNREADABLE" in out and "UNMEASURED" in out, out


def test_a_script_that_python_refuses_with_a_value_error_is_unmeasured(anchors, monkeypatch):
    """What some versions of ast.parse raise for a NUL byte; others raise SyntaxError."""
    def refuse(_source):
        raise ValueError("source code string cannot contain null bytes")
    monkeypatch.setattr(m, "ast", SimpleNamespace(parse=refuse, walk=None))
    rc, out = anchors("in one piece")
    assert rc == 2 and "tiny.py: UNREADABLE — source code string cannot contain null bytes\n" in out, out


@pytest.mark.parametrize("expect", [(), "in one piece"], ids=["no-expect", "expect"])
def test_a_mutated_file_that_is_not_utf_8_is_unmeasured(anchors, expect):
    rc, out = anchors(expect, code=b"value = 1  # \xe9\n")
    assert rc == 2 and "code.py: UNREADABLE" in out and "2 UNMEASURED" in out, out


@pytest.mark.parametrize("spoil", [lambda path: path.write_bytes(b"value = 1  # \xe9\n"), Path.unlink],
                         ids=["not-utf-8", "missing"])
def test_a_full_run_names_a_file_that_it_cannot_read(run, monkeypatch, tmp_path, spoil):
    """As --verify-anchors does, and it runs no guard."""
    monkeypatch.setattr(m, "run_guard", lambda *a, **k: pytest.fail("a guard was run"))

    def sandbox(prefix):                         # the last call before the files are copied
        spoil(tmp_path / "guard/tiny.py")
        (tmp_path / "box").mkdir()
        return str(tmp_path / "box")
    monkeypatch.setattr(m.tempfile, "mkdtemp", sandbox)
    rc, out = run({"tiny": ("", 1), "other": ("", 1)}, [("T1", "tiny", ())])
    assert rc == 2 and "  ? guard/tiny.py: UNREADABLE — " in out, out
    assert "guard/other.py" not in out and "\n2 UNMEASURED — a file could not be read, so no mutation was run\n" in out
    assert not (tmp_path / "box").exists()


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


def test_no_check_name_of_the_prefilter_guard_holds_a_value():
    """A measured number in a name makes another name of it with another image library, and `expect` misses it."""
    tree = ast.parse(Path(m.REPO, m.GUARDS["prefilter"][0]).read_text(encoding="utf-8"))
    names = [node.args[0] for node in ast.walk(tree)
             if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "check"]
    assert len(names) > 10 and all(isinstance(name, ast.Constant) for name in names), [ast.unparse(n) for n in names]
    # The exact names of the checks whose detail gives the distance measured at the limit: it stands nowhere else.
    limit = [node.args[0].value for node in ast.walk(tree)
             if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "check"
             and any(isinstance(part, ast.Name) and part.id == "d_exact" for arg in node.args[2:] for part in ast.walk(arg))]
    assert limit == ["distance EXACTLY at the threshold is DROPPED (<= is inclusive)", "one below the threshold is KEPT",
                     "boundary fixture is usable (needs a pair at distance >= 1)"]


# --- the sandbox ---------------------------------------------------------------------------------

def test_the_brief_guard_is_green_in_the_sandbox(tmp_path):
    """It reads guard/README.md. Without that file no full run got past the baseline."""
    for rel in m.FILES:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(Path(m.REPO, rel).read_text(encoding="utf-8"), encoding="utf-8")
    rc, out = m.run_guard(str(tmp_path), "brief")
    assert m.guard_green("brief", rc, out), out[-1500:]
