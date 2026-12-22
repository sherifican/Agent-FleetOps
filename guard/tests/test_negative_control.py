"""Gate for guard/negative_control.py — the runner's proof that it can still fail.

The acceptance test this replaces was: exit != 0 AND the token appears anywhere in the combined
output. Every case below marked IMPOSTOR was measured passing that test. A control that any
crash can satisfy is a second way to pass, not a control.
"""
import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import negative_control as nc  # noqa: E402

REAL = ("check-config: PROBLEMS\n"
        "  ✗ verification command '%s' does not resolve on this box (stair to nowhere — it "
        "would read as coverage and verify nothing)\n"
        "Fix these before trusting the gate: drop unresolved commands, fill empty lists.\n"
        % nc.VERIFIER_NAME)


def test_the_real_rejection_is_accepted():
    accepted, why = nc.verdict(1, REAL)
    assert accepted, why


def test_impostor_that_only_echoes_the_token_is_rejected():
    accepted, why = nc.verdict(13, nc.VERIFIER_NAME + "\n")
    assert not accepted, "a bare echo of the token was accepted as proof of teeth: " + why


def test_impostor_that_prints_the_config_it_read_is_rejected():
    with open(nc.FIXTURE, encoding="utf-8") as fh:
        crash = "Traceback (most recent call last):\n" + fh.read() + "\nKeyError: 'subjects'\n"
    assert nc.VERIFIER_NAME in crash, "the fixture must carry the token for this case to mean anything"
    accepted, why = nc.verdict(9, crash)
    assert not accepted, "a crash that echoed the config was accepted: " + why


def test_a_rejection_for_some_other_reason_is_rejected():
    other = ("check-config: PROBLEMS\n"
             "  ✗ required list 'subjects' is empty — the gate would be disabled\n")
    accepted, why = nc.verdict(1, other)
    assert not accepted, "the documented exit code alone was treated as proof: " + why


def test_a_clean_read_of_the_broken_fixture_is_rejected():
    accepted, why = nc.verdict(0, REAL)
    assert not accepted, why


def test_the_committed_fixture_still_reads_as_broken_end_to_end():
    rc, out, _err = nc.run(nc.FIXTURE)
    accepted, why = nc.verdict(rc, out)
    assert accepted, "the standing negative control no longer fires:\n%s\n%s" % (why, out)


def test_the_fixture_parses_to_the_plain_token():
    """The fixture is read by a JSON parser, not by a regex engine.

    It used to carry a regex word-boundary escape on the end, so the value every surface talks
    about and the value the gate actually loads were different strings — a fixture that is not
    the thing it is named after is a control nobody can reason about.
    """
    with open(nc.FIXTURE, encoding="utf-8") as fh:
        cfg = json.load(fh)
    assert cfg["verification_commands"] == [nc.VERIFIER_NAME], cfg["verification_commands"]


import pytest

TB = "Traceback (most recent call last):\nRuntimeError: planted"

@pytest.mark.parametrize("rc,out", [(127,"not found"),(-9,"signal"),(137,"signal"),
    (1,TB),(1,"unexplained"),(1,REAL+TB)],
    ids=["not-found","signal","shell-signal","traceback","no-marker","real-plus-traceback"])
def test_red_unmeasured_main(monkeypatch,capsys,rc,out):
    monkeypatch.setattr(nc,"run",lambda cfg:(rc,out))
    result=nc.main([])
    printed=capsys.readouterr().out
    assert result == 2
    assert "UNMEASURED" in printed
    assert nc.verdict(rc,out)[0] is False


def test_red_real_crashing_child(monkeypatch,tmp_path,capsys):
    script=tmp_path/"crash.py"
    script.write_text("raise RuntimeError('sanctioned crashing child')\n")
    orig_run=nc.run
    monkeypatch.setattr(nc,"run",lambda cfg:orig_run(cfg,gate=str(script)))
    result=nc.main([])
    printed=capsys.readouterr().out
    assert "Traceback (most recent call last)" in printed
    assert result == 2
    assert "UNMEASURED" in printed


QUOTE = "  ✗ log.txt:3: Traceback (most recent call last):"
SAY = "import sys\nprint(%r)\n" % REAL


@pytest.mark.parametrize("body,want", [
    (SAY + "print(%r)\nsys.exit(1)\n" % QUOTE, 0),
    (SAY + "print(%r)\nsys.exit(1)\n" % QUOTE.split(": ", 1)[1], 0),
    (SAY + "print(%r, file=sys.stderr)\nsys.exit(1)\n" % (QUOTE + " is quoted"), 0),
    ("import sys\nprint('check-config: OK')\nprint(%r)\n" % QUOTE, 1),
    (SAY + "print(%r)\nraise RuntimeError('real')\n" % QUOTE, 2),
    (SAY + "print('checking ', end='')\nraise RuntimeError('real')\n", 2),
    (SAY + "sys.stderr.write('checking ')\nraise RuntimeError('real')\n", 2),
    (SAY + "raise ExceptionGroup('g', [ValueError('real')])\n", 2),
], ids=["quoted", "quoted-at-line-start", "quoted-on-stderr", "quoted-and-measured-wrong", "quoted-then-crashed",
        "crashed-in-a-stdout-line", "crashed-in-a-stderr-line", "crashed-with-a-group"])
def test_a_quoted_traceback_is_told_from_a_crash(monkeypatch, tmp_path, capsys, body, want):
    """A real gate program: one that quotes the sentence has answered, one that crashed has not."""
    script = tmp_path / "gate.py"
    script.write_text(body, encoding="utf-8")
    real = nc.run
    monkeypatch.setenv("PYTHONIOENCODING", "utf-8")
    monkeypatch.setattr(nc, "run", lambda config: real(config, gate=str(script)))
    assert nc.main([]) == want, capsys.readouterr().out
    assert ("UNMEASURED" in capsys.readouterr().out) == (want == 2)


@pytest.mark.parametrize("rc,out", [(1,"check-config: PROBLEMS\nother reason"),
    (0,"check-config: OK"),(0,REAL),(1,"check-config: OK"),
    (1,"check-config: OK — 9 verification command(s) resolve, 8 subject pattern(s), no empty required list, no refused narrowing")])
def test_green_measured_wrong_main(monkeypatch,capsys,rc,out):
    monkeypatch.setattr(nc,"run",lambda cfg:(rc,out))
    assert nc.main([]) == 1
    assert nc.verdict(rc,out)[0] is False
    assert "UNMEASURED" not in capsys.readouterr().out


@pytest.mark.parametrize("rc,out,want", [(1,REAL,0),(None,"OSError",2)])
def test_green_main_outcomes(monkeypatch,capsys,rc,out,want):
    monkeypatch.setattr(nc,"run",lambda cfg:(rc,out))
    assert nc.main([]) == want
    assert ("UNMEASURED" in capsys.readouterr().out) == (want==2)


@pytest.mark.parametrize("line", ['echo check-config: PROBLEMS', '"check-config: PROBLEMS"'])
def test_red_marker_echo_is_not_verdict(line):
    out=line+"\nverification command '%s' does not resolve" % nc.VERIFIER_NAME
    assert nc.verdict(1,out)[0] is False


@pytest.mark.parametrize("line", ['  check-config: PROBLEMS  ', '\tcheck-config: PROBLEMS'])
def test_green_stripped_rejection(line):
    assert nc.verdict(1,line+"\nverification command '%s' does not resolve" % nc.VERIFIER_NAME)[0]


@pytest.mark.parametrize("line", ["+ echo check-config: OK", "seen check-config: OK in the log"])
def test_red_ok_echo_is_not_verdict(monkeypatch,capsys,line):
    monkeypatch.setattr(nc,"run",lambda cfg:(1,line))
    assert nc.main([]) == 2
    assert "UNMEASURED" in capsys.readouterr().out


@pytest.mark.parametrize("ok_line", ["check-config: OK", 'check-config: OK — detail'])
@pytest.mark.parametrize("order", ["before", "after"])
def test_red_conflicting_config_verdicts(monkeypatch, capsys, ok_line, order):
    out = ok_line + "\n" + REAL if order == "before" else REAL + ok_line + "\n"
    reason = "conflicting config verdict lines: rejection and OK"
    assert nc.classify(1, out) == (1, reason)
    assert nc.verdict(1, out)[0] is False
    monkeypatch.setattr(nc, "run", lambda cfg: (1, out))
    assert nc.main([]) == 1
    printed = capsys.readouterr().out
    assert reason in printed
    assert "UNMEASURED" not in printed


@pytest.mark.parametrize("echo", ["+ echo check-config: OK", "seen check-config: OK in the log"])
def test_control_rejection_plus_ok_echo(monkeypatch, capsys, echo):
    out = REAL + echo
    assert nc.classify(1, out)[0] == 0
    assert nc.verdict(1, out)[0] is True
    monkeypatch.setattr(nc, "run", lambda cfg: (1, out))
    assert nc.main([]) == 0
    assert "UNMEASURED" not in capsys.readouterr().out


@pytest.mark.parametrize("rc,traceback", [(None, False), (-9, False), (127, False),
    (128, False), (137, False), (255, False), (1, True)])
def test_control_negative_status_precedence(monkeypatch, capsys, rc, traceback):
    out = REAL + "check-config: OK\n" + (TB if traceback else "")
    assert nc.classify(rc, out)[0] == 2
    assert nc.verdict(rc, out)[0] is False
    monkeypatch.setattr(nc, "run", lambda cfg: (rc, out))
    assert nc.main([]) == 2
    assert "UNMEASURED" in capsys.readouterr().out


@pytest.mark.parametrize("rc,out,want", [(126, REAL, 1),
    (126, REAL + "check-config: OK\n", 1), (1, REAL, 0)])
def test_control_measured_126(monkeypatch, capsys, rc, out, want):
    assert nc.classify(rc, out)[0] == want
    assert nc.verdict(rc, out)[0] is (want == 0)
    monkeypatch.setattr(nc, "run", lambda cfg: (rc, out))
    assert nc.main([]) == want
    assert "UNMEASURED" not in capsys.readouterr().out
