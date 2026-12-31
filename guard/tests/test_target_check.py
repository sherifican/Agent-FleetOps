"""Gate for guard/target_check.py — a result that only repeats the target does not pass.

Each case writes a target, a result and an artifact to a temporary directory and runs the real command on them. The planted
faults are a result that repeats the threshold, one for another metric or unit, and one whose number stands in no file. The
clean controls are a target that was met and one that was not. Without a usable target nothing is evaluated (2).

Runnable two ways: `pytest guard/tests/test_target_check.py`, and standalone
`python3 guard/tests/test_target_check.py` — printing the all-pass marker the mutation harness keys on.
"""
import json
import os
import subprocess
import sys
import tempfile

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SCRIPT = os.path.join(REPO, "guard", "target_check.py")
ALL_PASS = "TARGET CHECK HAS TEETH - ALL CHECKS PASSED"

TARGET = {"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": 100}
RESULT = {"name": "decode speed", "unit": "tok/s", "value": 101.5, "artifact": "run.json", "field": "/runs/0/decode"}
RUN = {"runs": [{"decode": 101.5, "prompt": 100}]}


def text(value):
    return value if isinstance(value, (str, bytes)) else json.dumps(value)


def check(target=TARGET, result=RESULT, run=RUN, before=None):
    """Write the three files and run the command; (status, its one line). `None` leaves a file out."""
    with tempfile.TemporaryDirectory() as d:
        for name, value in (("target.json", target), ("result.json", result), ("run.json", run)):
            if value is not None:
                value = text(value)
                with open(os.path.join(d, name), "wb") as fh:
                    fh.write(value if isinstance(value, bytes) else value.encode())
        if before:
            before(d)
        p = subprocess.run([sys.executable, SCRIPT, os.path.join(d, "target.json"), os.path.join(d, "result.json")],
                           capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert not p.stderr, p.stderr[-600:]
        assert len(p.stdout.splitlines()) == 1, p.stdout
        return p.returncode, p.stdout.rstrip("\n")


def but(base, **changes):
    """BASE with some fields changed; `...` takes a field away."""
    found = dict(base, **changes)
    return {name: value for name, value in found.items() if value is not ...}


def test_a_target_that_was_met_and_shown_passes():
    rc, line = check()
    assert rc == 0 and line.startswith("MET  "), line
    for part in ("decode speed", "101.5 >= 100", "tok/s", "run.json", "/runs/0/decode"):
        assert part in line, (part, line)


def test_a_target_that_was_missed_is_a_finding():
    rc, line = check(result=but(RESULT, value=99.9), run={"runs": [{"decode": 99.9}]})
    assert rc == 1 and line.startswith("NOT MET  ") and "99.9 >= 100" in line, line


def test_every_comparison_at_its_edge():
    holds = {">=": (0, 1, 0), ">": (1, 1, 0), "<=": (0, 0, 1), "<": (1, 0, 1), "==": (0, 1, 1)}     # the exit at 100, at 99, at 101
    for compare, expected in holds.items():
        for value, status in zip((100, 99, 101), expected):
            rc, line = check(but(TARGET, compare=compare), but(RESULT, value=value), {"runs": [{"decode": value}]})
            assert (rc, line.startswith("MET  "), line.startswith("NOT MET  ")) == (status, not status, bool(status)), (compare, value, line)


def test_a_result_that_only_repeats_the_target_is_not_shown():
    for repeated in (but(RESULT, value=...), but(RESULT, value=None), but(RESULT, value=..., threshold=100, met=True),
                     but(RESULT, value=">= 100"), but(RESULT, value="100"), but(RESULT, value=True),
                     but(TARGET, met=True), but(RESULT, value=100)):            # the last: the artifact holds 101.5
        rc, line = check(result=repeated)
        assert rc == 1 and line.startswith("NOT SHOWN  "), (repeated, line)


def test_another_metric_or_unit_is_not_shown():
    for other in (but(RESULT, name="prompt speed"), but(RESULT, unit="tok/min"), but(RESULT, name=...), but(RESULT, unit=...),
                  but(RESULT, name="Decode speed"), but(RESULT, unit=None), but(RESULT, name=["decode speed"])):
        rc, line = check(result=other)
        assert rc == 1 and line.startswith("NOT SHOWN  "), (other, line)


def test_a_value_that_the_artifact_does_not_hold_is_not_shown():
    for result, run in ((but(RESULT, value=101), RUN), (but(RESULT, field="/runs/0/prompt"), RUN), (but(RESULT, field="/runs/1/decode"), RUN),
                        (but(RESULT, field="/runs/-1/decode"), RUN), (but(RESULT, field="/runs/00/decode"), RUN), (but(RESULT, field="/runs/-/decode"), RUN),
                        (but(RESULT, field="/runs/\u0660/decode"), RUN), (but(RESULT, field="runs/0/decode"), RUN), (but(RESULT, field="/runs"), RUN),
                        (but(RESULT, field=""), RUN), (but(RESULT, field=...), RUN), (but(RESULT, field=3), RUN), (but(RESULT, field="/runs/0/decode/x"), RUN),
                        (RESULT, {"runs": [{"decode": "101.5"}]}), (RESULT, {"runs": [{"decode": None}]}),
                        (but(RESULT, value=1), {"runs": [{"decode": True}]}), (but(RESULT, field="/runs/0/~2"), {"runs": [{"~2": 101.5}]})):
        rc, line = check(result=result, run=run)
        assert rc == 1 and line.startswith("NOT SHOWN  "), (result, run, line)


def test_an_artifact_that_cannot_be_read_is_not_shown():
    deep = '{"runs": ' + "[" * 100000 + "]" * 100000 + "}"
    for run in (None, "", "no json", "101.5 101.5", b"\xff", deep, '{"runs": [{"decode": NaN}]}', '{"runs": [{"decode": 1, "decode": 101.5}]}',
                '{"runs": [{"decode": ' + "9" * 5000 + "}]}"):
        rc, line = check(run=run)
        assert rc == 1 and line.startswith("NOT SHOWN  ") and "0xff" not in line, (str(run)[:40], line)
    for artifact in (..., None, "", 3, "no\0name", "."):
        rc, line = check(result=but(RESULT, artifact=artifact))
        assert rc == 1 and line.startswith("NOT SHOWN  "), (artifact, line)
    if hasattr(os, "mkfifo"):                                   # it has no end: opening it would wait for ever
        rc, line = check(run=None, before=lambda d: os.mkfifo(os.path.join(d, "run.json")))
        assert rc == 1 and line.startswith("NOT SHOWN  "), line


def test_a_pipe_is_no_artifact_and_does_not_hold_the_check_up():
    if not hasattr(os, "mkfifo"):
        return
    rc, line = check(run=None, before=lambda d: os.mkfifo(os.path.join(d, "run.json")))
    assert rc == 1 and line.startswith("NOT SHOWN  ") and "not a regular file" in line, line


def test_the_target_or_the_result_is_no_artifact():
    """Each holds the number, so only the rule about the file itself can catch it."""
    rc, line = check(but(TARGET, threshold=101.5), but(RESULT, artifact="target.json", field="/threshold"))
    assert rc == 1 and line.startswith("NOT SHOWN  "), line
    rc, line = check(result=but(RESULT, artifact="result.json", field="/value"))
    assert rc == 1 and line.startswith("NOT SHOWN  "), line
    for link in (os.symlink, os.link):
        rc, line = check(result=but(RESULT, field="/value"), run=None,
                         before=lambda d: link(os.path.join(d, "result.json"), os.path.join(d, "run.json")))
        assert rc == 1 and line.startswith("NOT SHOWN  "), (link, line)


def test_without_a_usable_target_nothing_is_evaluated():
    for target in (None, "", "no json", b"\xff", [], 100, {}, but(TARGET, threshold=...), but(TARGET, compare=...), but(TARGET, name=...), but(TARGET, unit=...),
                   but(TARGET, name=""), but(TARGET, name=" "), but(TARGET, unit=1), but(TARGET, compare="=>"), but(TARGET, compare=[">="]),
                   but(TARGET, threshold="100"), but(TARGET, threshold=True), but(TARGET, threshold=None), but(TARGET, treshold=100),
                   '{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": NaN}',
                   '{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": -Infinity}',
                   '{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": 200, "threshold": 100}'):
        rc, line = check(target)
        assert rc == 2 and line.startswith("NOT EVALUATED  ") and "0xff" not in line, (target, line)


def test_a_result_that_cannot_be_read_is_not_evaluated():
    for result in (None, "", "no json", b"\xff", [], '{"value": 1, "value": 2}', '{"value": Infinity}'):
        rc, line = check(result=result)
        assert rc == 2 and line.startswith("NOT EVALUATED  "), (result, line)


def test_numbers_are_compared_as_they_are_written():
    # As machine numbers the first pair is equal, and 0.1 + 0.2 is the known case beside it.
    long, longer = "100.00000000000000000001", "100.00000000000000000002"
    target = '{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": %s}'
    result = '{"name": "decode speed", "unit": "tok/s", "value": %s, "artifact": "run.json", "field": "/runs/0/decode"}'
    run = '{"runs": [{"decode": %s}]}'
    assert check(target % longer, result % long, run % long)[0] == 1
    assert check(target % long, result % longer, run % longer)[0] == 0
    rc, line = check(target % "1", result % long, run % longer)
    assert rc == 1 and line.startswith("NOT SHOWN  "), line
    assert check(target % "100", result % "101.50", run % "1.015e2")[0] == 0        # one number, written in two ways


def test_big_whole_numbers_are_not_rounded():
    low, high = "9007199254740992", "9007199254740993"                    # one and the same as machine numbers
    target = '{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": %s}'
    result = '{"name": "decode speed", "unit": "tok/s", "value": %s, "artifact": "run.json", "field": ""}'
    assert check(target % "1", result % low, high)[1].startswith("NOT SHOWN  ")
    assert check(target % high, result % low, low)[1].startswith("NOT MET  ")
    assert check(target % high, result % high, high)[1].startswith("MET  ")     # the whole artifact is the number


def test_a_number_that_cannot_be_held_matters_only_where_it_is_used():
    huge = "1e" + "9" * 21
    result = '{"name": "decode speed", "unit": "tok/s", "value": %s, "artifact": "run.json", "field": "/v", "extra": ' + huge + "}"
    assert check(result=result % "101.5", run='{"x": %s, "v": 101.5}' % huge)[0] == 0
    for value, held in ((huge, "101.5"), ("101.5", huge), (huge, huge)):
        rc, line = check(result=result % value, run='{"v": %s}' % held)
        assert rc == 1 and line.startswith("NOT SHOWN  "), line
    rc, line = check(target='{"name": "decode speed", "unit": "tok/s", "compare": ">=", "threshold": %s}' % huge)
    assert rc == 2 and line.startswith("NOT EVALUATED  "), line


def test_a_target_can_say_where_the_number_has_to_stand():
    prompt = but(RESULT, value=100, field="/runs/0/prompt")
    slow = {"runs": [{"decode": 90, "prompt": 100}]}
    assert check(result=prompt, run=slow)[0] == 0                         # the named limit: the line shows the field
    rc, line = check(but(TARGET, field="/runs/0/decode"), prompt, slow)
    assert rc == 1 and line.startswith("NOT SHOWN  ") and "/runs/0/prompt" in line, line
    assert check(but(TARGET, field="/runs/0/decode"))[0] == 0
    assert check(but(TARGET, field=""), but(RESULT, field=""), "101.5")[0] == 0
    rc, line = check(but(TARGET, field=""))
    assert rc == 1 and line.startswith("NOT SHOWN  "), line
    for field in (None, 3, "runs/0/decode", "/runs/0~", "/a~2b"):
        rc, line = check(but(TARGET, field=field))
        assert rc == 2 and line.startswith("NOT EVALUATED  "), (field, line)


def test_a_pointer_with_escapes_and_an_absolute_path():
    rc, line = check(result=but(RESULT, field="/a~1b/~0c/"), run={"a/b": {"~c": {"": 101.5}}})
    assert rc == 0, line
    with tempfile.TemporaryDirectory() as d:
        away = os.path.join(d, "away.json")
        with open(away, "w", encoding="utf-8") as fh:
            json.dump(RUN, fh)
        rc, line = check(result=but(RESULT, artifact=away), run=None)
        assert rc == 0, line


def test_a_name_cannot_write_a_line_or_a_command_for_a_ci_log():
    for name in ("speed\n::error::x", "speed\n##vso[task.x]y", "##[error]speed"):
        rc, line = check(but(TARGET, name=name), but(RESULT, name=name))
        assert rc == 0 and "##[" not in line and "##vso[" not in line, line
        rc, line = check(result=but(RESULT, name=name))
        assert rc == 1 and "##[" not in line and "##vso[" not in line, line


SPEED = dict(TARGET, field="/runs/0/decode", run="/runs/0/id")
HEAT = {"name": "peak heat", "unit": "C", "compare": "<=", "threshold": 80, "field": "/runs/0/heat", "run": "/runs/0/id"}
HOT = {"name": "peak heat", "unit": "C", "value": 71, "artifact": "run.json", "field": "/runs/0/heat"}
ONE = {"runs": [{"id": "2026-12-30T18:00:01Z", "decode": 101.5, "heat": 71}]}
OTHER = {"runs": [{"id": "2026-12-29T09:00:00Z", "decode": 88, "heat": 71}]}


def together(*pairs, options=("--one-run",), **files):
    """Write each (target, result) pair and the artifacts, run the command on all pairs; (status, its lines)."""
    with tempfile.TemporaryDirectory() as d:
        names = []
        for i, pair in enumerate(pairs):
            for kind, value in zip(("target", "result"), pair):
                names.append(os.path.join(d, "%s%d.json" % (kind, i)))
                with open(names[-1], "w", encoding="utf-8") as fh:
                    fh.write(text(value))
        for name, value in files.items():
            with open(os.path.join(d, name + ".json"), "w", encoding="utf-8") as fh:
                fh.write(text(value))
        p = subprocess.run([sys.executable, SCRIPT, *options, *names], capture_output=True, text=True, timeout=60,
                           stdin=subprocess.DEVNULL)
        assert not p.stderr, p.stderr[-600:]
        return p.returncode, p.stdout.splitlines()


def test_two_values_of_one_run_pass():
    rc, lines = together((SPEED, RESULT), (HEAT, HOT), run=ONE)
    assert rc == 0 and [line.split("  ")[0] for line in lines] == ["MET", "MET", "ONE RUN"], lines
    assert "2026-12-30T18:00:01Z" in lines[2], lines


def test_two_files_that_name_the_same_run_pass():
    rc, lines = together((SPEED, RESULT), (HEAT, but(HOT, artifact="power.json")), run=ONE, power=ONE)
    assert rc == 0 and lines[2].startswith("ONE RUN  "), lines


def test_two_true_values_from_different_runs_are_a_finding():
    """Each value stands in its file and meets its target. The event that they are told as never happened."""
    rc, lines = together((SPEED, RESULT), (HEAT, but(HOT, artifact="old.json")), run=ONE, old=OTHER)
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["MET", "MET", "NOT ONE RUN"], lines
    assert "2026-12-30T18:00:01Z" in lines[2] and "2026-12-29T09:00:00Z" in lines[2], lines


def test_the_last_of_three_values_counts_too():
    third = (dict(HEAT, name="last heat"), but(HOT, name="last heat", artifact="old.json"))
    rc, lines = together((SPEED, RESULT), (HEAT, HOT), third, run=ONE, old=OTHER)
    assert rc == 1 and lines[3].startswith("NOT ONE RUN  "), lines


def test_two_runs_in_one_file_are_two_runs():
    both = {"runs": ONE["runs"] + OTHER["runs"]}
    second = (dict(HEAT, field="/runs/1/heat", run="/runs/1/id"), but(HOT, field="/runs/1/heat"))
    rc, lines = together((SPEED, RESULT), second, run=both)
    assert rc == 1 and lines[2].startswith("NOT ONE RUN  "), lines


def test_a_run_name_that_stands_beside_another_number_does_not_cover_this_one():
    """The number is read from the second run, the name from the first."""
    both = {"runs": OTHER["runs"] + ONE["runs"]}
    target = but(SPEED, field=...)
    rc, lines = together((target, but(RESULT, field="/runs/1/decode")), (HEAT, HOT), run=both)
    assert rc == 1 and lines[0].startswith("NOT SHOWN  "), lines
    twelve = {"runs": [dict(OTHER["runs"][0], id="x%d" % i, decode=101.5) for i in range(12)]}
    rc, lines = together((dict(target, run="/runs/1/id"), but(RESULT, field="/runs/10/decode")), (HEAT, HOT), run=twelve)
    assert rc == 1 and lines[0].startswith("NOT SHOWN  "), lines            # /runs/1 is no part of /runs/10


def test_a_name_at_the_top_covers_the_whole_file():
    whole = {"id": "a", "runs": [{"decode": 101.5, "heat": 71}]}
    rc, lines = together((dict(SPEED, run="/id"), RESULT), (dict(HEAT, run="/id"), HOT), run=whole)
    assert rc == 0 and lines[2].startswith("ONE RUN  "), lines


def test_a_run_inside_the_named_part_keeps_its_own_name():
    """One id for the session at the top, and two runs in it with ids of their own."""
    session = {"id": "session", "runs": [{"id": "a", "decode": 101.5}, {"id": "b", "heat": 71}], "more": {"x": {"decode": 101.5}}}
    second = (dict(HEAT, field="/runs/1/heat", run="/id"), but(HOT, field="/runs/1/heat"))
    rc, lines = together((dict(SPEED, run="/id"), RESULT), second, run=session)
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["NOT SHOWN", "NOT SHOWN", "RUNS NOT COMPARED"], lines
    deep = (dict(SPEED, field="/more/x/decode", run="/id"), but(RESULT, field="/more/x/decode"))
    rc, lines = together(deep, deep, run=session)
    assert rc == 0, lines                                   # nothing on the way to it has an id
    pair = (dict(SPEED, field="/runs/0/decode", run="/runs/0/a~1b"), RESULT)
    rc, lines = together(pair, pair, run={"runs": [{"a/b": "a", "decode": 101.5}]})
    assert rc == 0 and lines[2].startswith("ONE RUN  a:"), lines
    escaped = {"a/b": "session", "runs": [{"a/b": "a", "decode": 101.5}]}
    pair = (dict(SPEED, run="/a~1b"), RESULT)
    rc, lines = together(pair, pair, run=escaped)
    assert rc == 1 and lines[0].startswith("NOT SHOWN  "), lines
    plain = {"id": "session", "values": ["id", 101.5]}      # a word in a list is no name
    pair = (dict(SPEED, field="/values/1", run="/id"), but(RESULT, field="/values/1"))
    rc, lines = together(pair, pair, run=plain)
    assert rc == 0, lines


def test_a_place_in_a_list_is_no_run_name():
    """Otherwise the first word of the outer list would cover the two runs in it, each with a name in the same place."""
    session = ["session", ["a", 101.5], ["b", 71]]
    first = (dict(SPEED, field="/1/1", run="/0"), but(RESULT, field="/1/1"))
    second = (dict(HEAT, field="/2/1", run="/0"), but(HOT, field="/2/1"))
    rc, lines = together(first, second, run=session)
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["NOT SHOWN", "NOT SHOWN", "RUNS NOT COMPARED"], lines


def test_run_names_are_compared_letter_for_letter():
    second = (HEAT, but(HOT, artifact="power.json"))
    for name, status in (("Run 7", 0), ("run 7", 1), ("Run 7 ", 1), (" Run 7", 1), ("Run  7", 1), ("R\u0443n 7", 1), ("Run 07", 1)):
        rc, lines = together((SPEED, RESULT), second, run={"runs": [{"id": "Run 7", "decode": 101.5}]}, power={"runs": [{"id": name, "heat": 71}]})
        assert rc == status, (name, lines)


def test_the_results_are_no_evidence_for_each_other():
    speed = dict(RESULT, artifact="result1.json", field="/copy/decode", copy={"id": "x", "heat": 71})
    heat = dict(HOT, artifact="result0.json", field="/copy/heat", copy={"id": "x", "decode": 101.5})
    rc, lines = together((dict(SPEED, field="/copy/decode", run="/copy/id"), speed), (dict(HEAT, field="/copy/heat", run="/copy/id"), heat))
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["NOT SHOWN", "NOT SHOWN", "RUNS NOT COMPARED"], lines


def test_a_file_that_is_not_there_is_a_verdict_among_several_pairs():
    p = subprocess.run([sys.executable, SCRIPT, "--one-run", "no1", "no2", "no3", "no4"], capture_output=True, text=True,
                       timeout=60, stdin=subprocess.DEVNULL)
    assert p.returncode == 2 and not p.stderr, p
    assert [line.split("  ")[0] for line in p.stdout.splitlines()] == ["NOT EVALUATED", "NOT EVALUATED", "RUNS NOT COMPARED"], p


def test_the_result_has_no_say_in_where_the_run_is_named():
    both = {"box": "same", "runs": ONE["runs"] + OTHER["runs"]}
    second = (dict(HEAT, field="/runs/1/heat", run="/runs/1/id"), dict(HOT, field="/runs/1/heat", run="/box"))
    rc, lines = together((SPEED, dict(RESULT, run="/box")), second, run=both)
    assert rc == 1 and lines[2].startswith("NOT ONE RUN  "), lines


def test_a_run_without_a_usable_name_is_not_shown():
    for name in (..., "", "  ", None, 7, True, ["a"], {"a": 1}):
        run = {"runs": [but(ONE["runs"][0], id=name)]}
        rc, lines = together((SPEED, RESULT), (HEAT, HOT), run=run)
        assert rc == 1 and lines[0].startswith("NOT SHOWN  ") and not any(x.startswith("ONE RUN") for x in lines), (name, lines)


def test_no_word_about_the_run_when_a_value_is_not_shown():
    rc, lines = together((SPEED, but(RESULT, value=102)), (HEAT, HOT), run=ONE)
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["NOT SHOWN", "MET", "RUNS NOT COMPARED"], lines


def test_a_missed_target_stays_a_finding_in_one_run():
    rc, lines = together((SPEED, RESULT), (dict(HEAT, threshold=70), HOT), run=ONE)
    assert rc == 1 and [line.split("  ")[0] for line in lines] == ["MET", "NOT MET", "ONE RUN"], lines


def test_every_target_has_to_say_where_the_run_is_named():
    """If the one who did the work could choose the place, the name of the box or of the model would do."""
    for order in ((0, 1), (1, 0)):
        pairs = [(SPEED, RESULT), (but(HEAT, run=...), dict(HOT, run="/runs/0/id"))]
        rc, lines = together(*[pairs[i] for i in order], run=ONE)
        assert rc == 2 and any(x.startswith("NOT EVALUATED  ") for x in lines), lines
        assert lines[-1].startswith("RUNS NOT COMPARED  "), lines
    for bad in ("runs/0/id", 3, None, "/runs/0/~2", ""):
        rc, lines = together((dict(SPEED, run=bad), RESULT), (HEAT, HOT), run=ONE)
        assert rc == 2 and lines[0].startswith("NOT EVALUATED  "), (bad, lines)


def test_nothing_evaluated_wins_over_a_finding():
    rc, lines = together((SPEED, but(RESULT, value=102)), ("{", HOT), run=ONE)
    assert rc == 2 and [line.split("  ")[0] for line in lines] == ["NOT SHOWN", "NOT EVALUATED", "RUNS NOT COMPARED"], lines


def test_a_single_result_is_held_to_the_run_of_its_target():
    rc, line = check(target=SPEED, run=ONE)
    assert rc == 0 and line.startswith("MET  ") and "2026-12-30T18:00:01Z" in line, line
    rc, line = check(target=SPEED, run=RUN)
    assert rc == 1 and line.startswith("NOT SHOWN  "), line


def test_a_run_name_cannot_write_a_command_for_a_ci_log():
    evil = {"runs": [dict(ONE["runs"][0], id="a\n::error::b ##[error]c")]}
    for heat, status in ((HOT, 0), (but(HOT, artifact="old.json"), 1)):
        rc, lines = together((SPEED, RESULT), (HEAT, heat), run=evil, old=OTHER)
        assert rc == status and len(lines) == 3, lines
        assert not any("##[error]" in line or line.startswith("::") for line in lines), lines


def test_a_wrong_number_of_files_is_an_error_and_no_verdict():
    for args in (["--one-run", "a", "b"], ["--one-run", "a", "b", "c"], ["--one-run", "a", "b", "c", "d", "e"],
                 ["a", "b", "c", "d"], ["a", "b", "c"], ["a"], ["--one-run"]):
        p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
        assert p.returncode == 2 and not p.stdout and "usage" in p.stderr, (args, p.stdout, p.stderr)


def test_a_wrong_call_is_an_error_and_no_verdict():
    for args in ((), ("one",), ("one", "two", "three")):
        p = subprocess.run([sys.executable, SCRIPT, *args], capture_output=True, text=True, timeout=60)
        assert p.returncode == 2 and not p.stdout and "usage" in p.stderr, p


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
