"""The model trials in bench/: what make_charts.py refuses in `model_trials.csv`, and what chart 10 draws from it.

Each run test starts the real script on a copy of the shipped data. A stand-in replaces the renderer and keeps the
specifications in the order they are drawn. The expected marks are read from the CSV in the copy under test. The table LINES
says which runs belong to the chart; it is written here and not taken from the script.
"""
import ast
import csv
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "bench"
NAME = "model_trials.csv"
PICTURE = "10_model_trials.png"
GLIMMER, VENUS, ITERA = "Muse-Glimmer-1.5-30B", "Agent-Venus-35BA3B", "IteraCoder-27B-v3"
QWEN4, DENSE = "Qwen4-35B-A3B", "qwen3.8:27b"
TOOL_25, TOOL_26, LONG = "tool loop, 2026-12-25", "tool loop, 2026-12-26", "one shot, 8192 tokens, 2026-12-25"
VERSIONS, SPLITTER, REPAIR = "version ranges, 48 cases", "text splitter, 50 cases", "private module repair, 16 checks"
SMALL = "small function"
UNCOUNTED = "not one of the counted runs"
RULE = "counted as 0 by the trial's rule"
SEEDS = ["1", "2", "3"]
# Trial, tried model or control, model, thinking, task; from top to bottom.
LINES = [
    (TOOL_25, True, GLIMMER, "effort low", VERSIONS), (TOOL_25, False, QWEN4, "off", VERSIONS),
    (TOOL_25, True, GLIMMER, "effort low", REPAIR), (TOOL_25, False, QWEN4, "off", REPAIR),
    *((TOOL_26, model == VENUS, model, thinking, task)
      for thinking in ("off", "effort low") for task in (VERSIONS, REPAIR) for model in (VENUS, QWEN4)),
    *((LONG, model == ITERA, model, "off", task) for task in (VERSIONS, SPLITTER, REPAIR, SMALL) for model in (ITERA, DENSE)),
]
TRIALS = [TOOL_25, TOOL_26, LONG]

STAND_IN = """import os, struct, zlib
def vegalite_to_png(spec, scale=1):
    here = os.path.dirname(os.path.abspath(__file__))
    number = len([name for name in os.listdir(here) if name.startswith("spec") and name.endswith(".json")]) + 1
    with open(os.path.join(here, f"spec{number}.json"), "w", encoding="utf-8") as fh:
        fh.write(spec)
    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\\x89PNG\\r\\n\\x1a\\n" + chunk(b"IHDR", bytes(13)) + chunk(b"IEND", b"")
"""


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def make_copy(folder):
    copy = folder / "bench"
    copy.mkdir()
    for path in BENCH.iterdir():
        if path.suffix in (".csv", ".jsonl", ".py"):
            shutil.copy(path, copy / path.name)
    (copy / "vl_convert.py").write_text(STAND_IN, encoding="utf-8")
    return copy


@pytest.fixture
def bench(tmp_path):
    return make_copy(tmp_path)


def run(bench):
    """The real script, with the stand-in beside it as the vl_convert that it imports."""
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    previous = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(bench) + (os.pathsep + previous if previous else "")
    return subprocess.run([sys.executable, str(bench / "make_charts.py")],
                          capture_output=True, text=True, encoding="utf-8", timeout=120, env=env)


def edit(bench, change):
    """change(rows) alters the list in place."""
    path = bench / NAME
    rows = rows_of(path)
    columns = list(rows[0])
    before = [dict(row) for row in rows]
    change(rows)
    assert rows != before, "the planted fault changed nothing"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def refused(bench, *parts):
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith(f"make_charts: {NAME} invalid: "), result.stderr
    assert result.stderr.endswith("; images not refreshed\n") and result.stderr.count("\n") == 1, result.stderr
    for part in parts:
        assert part in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def counted(rows, trial, model, thinking, task):
    """The counted runs of one line of the chart, in the order of the seeds."""
    found = [row for row in rows if (row["trial"], row["model"], row["thinking"]) == (trial, model, thinking)
             and (row["task"].startswith(SMALL + ": ") if task == SMALL else row["task"] == task)
             and UNCOUNTED not in row["note"].split("; ")]
    return sorted(found, key=lambda row: (row["seed"], row["task"]))


def pick(rows, trial, model, thinking, task, seed="1"):
    return next(row for row in counted(rows, trial, model, thinking, task) if row["seed"] == seed)


# ---------------------------------------------------------------- what the script refuses

def test_a_missing_file_is_unverifiable(bench):
    (bench / NAME).unlink()
    result = run(bench)
    assert (result.returncode, result.stderr) == (2, f"make_charts: {NAME} missing; images not refreshed\n")
    assert not list(bench.glob("*.png"))


@pytest.mark.parametrize("fault,text", [
    (lambda data: data.replace(b"trial,", b"trials,", 1), "the columns are not the documented ones"),
    (lambda data: data.split(b"\n", 1)[0] + b"\n", "it has no rows"),
    (lambda data: data + b"one cell\n", "is ragged"),
    (lambda data: data + b"\xff\n", "it cannot be read as a UTF-8 CSV"),
], ids=["renamed column", "no rows", "short row", "bytes"])
def test_a_file_of_another_shape_is_refused(bench, fault, text):
    path = bench / NAME
    path.write_bytes(fault(path.read_bytes()))
    refused(bench, text)


SEEDED = [line for line in LINES if line[-1] != SMALL]
COUNTS = [line for line in LINES if line[-1] == SMALL]


def _name(line):
    return f"{line[2]} {line[3]} {line[4].split(',')[0]} {line[0][-2:]}"


@pytest.mark.parametrize("line", SEEDED, ids=_name)
def test_a_seed_that_is_missing_is_refused(bench, line):
    """Of every line, so that no line can go unread."""
    trial, _, model, thinking, task = line
    edit(bench, lambda rows: rows.remove(pick(rows, trial, model, thinking, task, "2")))
    refused(bench, trial, model, thinking, task.split(",")[0], "missing: seed 2")


@pytest.mark.parametrize("line", COUNTS, ids=_name)
def test_a_small_function_that_is_missing_is_refused(bench, line):
    trial, _, model, thinking, task = line

    def change(rows):
        row = counted(rows, trial, model, thinking, task)[0]
        change.task = row["task"]
        rows.remove(row)

    edit(bench, change)
    refused(bench, model, f"missing: {change.task}")


def test_a_small_function_that_both_models_lack_is_refused(bench):
    """The other settings of the trial still have it, so the chart cannot say eleven."""
    def change(rows):
        for _, _, model, thinking, task in COUNTS:
            rows.remove(counted(rows, LONG, model, thinking, task)[0])

    edit(bench, change)
    refused(bench, "missing: small function: ")


@pytest.mark.parametrize("line", LINES, ids=_name)
def test_a_line_without_any_run_is_refused(bench, line):
    trial, _, model, thinking, task = line

    def change(rows):
        gone = counted(rows, trial, model, thinking, task)
        rows[:] = [row for row in rows if row not in gone]

    edit(bench, change)
    refused(bench, model, "no counted run")


def test_a_tried_model_without_runs_is_refused(bench):
    edit(bench, lambda rows: rows.__setitem__(slice(None), [row for row in rows if row["model"] != VENUS]))
    refused(bench, VENUS, "in 0 trials and not in one")


def test_a_needed_run_marked_as_not_counted_is_refused(bench):
    def change(rows):
        pick(rows, TOOL_25, GLIMMER, "effort low", REPAIR)["note"] += f"; {UNCOUNTED}"

    edit(bench, change)
    refused(bench, GLIMMER, "missing: seed 1")


def test_a_row_of_a_trial_under_another_name_is_refused(bench):
    edit(bench, lambda rows: pick(rows, LONG, ITERA, "off", SPLITTER).update(trial="another trial, 2026-12-25"))
    refused(bench, ITERA, "in 2 trials and not in one")


@pytest.mark.parametrize("seed", ["3", "03"])
def test_a_repeated_row_is_refused(bench, seed):
    def change(rows):
        rows.append(dict(pick(rows, TOOL_26, VENUS, "off", VERSIONS, "3"), seed=seed))
        change.number = len(rows)

    edit(bench, change)
    refused(bench, f"row {change.number} repeats")


@pytest.mark.parametrize("line", [SEEDED[0], SEEDED[-1], COUNTS[0]], ids=_name)
def test_a_run_that_is_there_twice_in_another_build_is_refused(bench, line):
    """The key of the whole file lets it pass, because the serving stack differs. The chart has one place for it."""
    trial, _, model, thinking, task = line
    edit(bench, lambda rows: rows.append(dict(counted(rows, trial, model, thinking, task)[0], serving_stack="another build")))
    refused(bench, model, "twice there")


def test_an_uncounted_run_that_loses_its_note_is_refused(bench):
    def change(rows):
        row = next(row for row in rows if row["model"] == GLIMMER and row["seed"] == "101" and row["thinking"] == "effort low")
        row["note"] = "temperature 1"

    edit(bench, change)
    refused(bench, "missing: seed 101")


@pytest.mark.parametrize("at", [0, -1])
def test_points_above_the_total_are_refused_in_every_row(bench, at):
    def change(rows):
        row = [row for row in rows if row["status"] == "scored"][at]
        row["points"] = str(int(row["points_total"]) + 1)
        change.number = rows.index(row) + 1

    edit(bench, change)
    refused(bench, f"row {change.number}:", "points of")


@pytest.mark.parametrize("task,total", [(VERSIONS, "50"), (SPLITTER, "51"), (REPAIR, "17"), (REPAIR, "0"), (SMALL, "2")])
def test_a_wrong_total_is_refused(bench, task, total):
    def change(rows):
        for row in counted(rows, LONG, ITERA, "off", task):
            row["points_total"] = total
            if total == "0":
                row["points"] = "0"

    edit(bench, change)
    refused(bench, f"points_total={total}, but '{task.split(',')[0]}")


def test_a_total_that_differs_within_a_task_without_a_number_is_refused(bench):
    def change(rows):
        row = [row for row in rows if row["task"] == "tool call from a text, screen A"][-1]
        row["points_total"] = "2"

    edit(bench, change)
    refused(bench, "points_total=2, but 'tool call from a text, screen A' has 1")


def _scored(rows):
    return pick(rows, TOOL_26, VENUS, "off", VERSIONS)


def _silent(rows):
    return pick(rows, TOOL_26, VENUS, "effort low", VERSIONS, "3")


@pytest.mark.parametrize("row,change", [
    (_scored, {"points": ""}),
    (_scored, {"status": "no answer"}),
    (_scored, {"status": "no answer", "points": "0"}),
    (_scored, {"status": "out of memory"}),
    (_scored, {"note": RULE}),
    (_silent, {"status": "scored"}),
    (_silent, {"points": "12"}),
    (_silent, {"points": ""}),
    (_silent, {"status": "out of memory"}),
], ids=["scored without points", "no answer with points", "no answer with 0 and no rule", "out of memory with points",
        "scored by the rule", "scored 0 by the rule", "no answer with points by the rule", "the rule without its 0",
        "out of memory by the rule"])
def test_a_status_that_does_not_fit_its_points_is_refused(bench, row, change):
    edit(bench, lambda rows: row(rows).update(change))
    refused(bench, "does not fit the points")


@pytest.mark.parametrize("status", ["", "Scored", "no_answer", "timeout"])
def test_an_unknown_status_is_refused(bench, status):
    edit(bench, lambda rows: _scored(rows).update(status=status))
    refused(bench, f"unknown status {status!r}")


def test_a_needed_run_out_of_memory_has_no_place(bench):
    edit(bench, lambda rows: _scored(rows).update(status="out of memory", points=""))
    refused(bench, VENUS, "the chart has no place for a run that ran out of memory")


def test_a_small_function_without_an_answer_has_no_place_in_the_count(bench):
    edit(bench, lambda rows: counted(rows, LONG, ITERA, "off", SMALL)[0].update(status="no answer", points="0", note=RULE))
    refused(bench, "a count has no place for a run without an answer")


@pytest.mark.parametrize("field,value", [("points", "4.5"), ("points", "-1"), ("points_total", ""), ("seed", "one"), ("points", "\u0664")])
def test_a_cell_that_is_no_whole_number_is_refused(bench, field, value):
    edit(bench, lambda rows: _scored(rows).update({field: value}))
    refused(bench, f"{field}=", "is no usable number")


def test_a_date_that_is_none_is_refused(bench):
    edit(bench, lambda rows: _scored(rows).update(date="2026-13-01"))
    refused(bench, "date='2026-13-01' is no date")


@pytest.mark.parametrize("value", ["NaN", "-3.5", "1e3", "", "fast"])
def test_a_time_that_is_no_number_is_refused(bench, value):
    edit(bench, lambda rows: _scored(rows).update(wall_seconds=value))
    refused(bench, f"wall_seconds={value!r} is no usable number")


@pytest.mark.parametrize("change", [{"attempt": "one shot"}, {"attempt": "two shots"}, {"date": "2026-12-25"}], ids=str)
def test_a_run_that_does_not_fit_the_name_of_its_trial_is_refused(bench, change):
    edit(bench, lambda rows: _scored(rows).update(change))
    refused(bench, f"do not fit the trial {TOOL_26!r}")


def test_a_silent_run_without_points_has_no_place(bench):
    """The chart says that a run without an answer counted as 0, so the file has to say it of each one."""
    edit(bench, lambda rows: _silent(rows).update(points="", note="temperature 1"))
    refused(bench, VENUS, "without an answer and without points")


def test_a_run_without_a_seed_is_refused(bench):
    edit(bench, lambda rows: _scored(rows).update(seed=""))
    refused(bench, VENUS, "a run without a seed")


def test_a_run_on_another_card_is_refused(bench):
    def one(rows):
        _scored(rows).update(box="box-a", device="dgpu-a")

    original = (bench / NAME).read_bytes()
    edit(bench, one)
    refused(bench, "runs of more than one quant or device")
    (bench / NAME).write_bytes(original)

    def line(rows):
        for row in counted(rows, TOOL_26, VENUS, "off", VERSIONS):
            row.update(box="box-a", device="dgpu-a")

    edit(bench, line)
    refused(bench, "not on one published device")


def test_controls_that_differ_between_the_two_trials_are_refused(bench):
    """The subtitle says that their points are the same."""
    edit(bench, lambda rows: pick(rows, TOOL_26, QWEN4, "off", VERSIONS).update(points="40"))
    refused(bench, QWEN4, "the points differ between two trials")


def test_a_task_that_the_chart_would_leave_out_is_refused(bench):
    edit(bench, lambda rows: rows.append(dict(_scored(rows), task="another task, 48 cases")))
    refused(bench, "'another task, 48 cases', which the chart leaves out")


# ---------------------------------------------------------------- what chart 10 draws

def draw(bench):
    result = run(bench)
    assert result.returncode == 0, result.stderr
    return json.loads((bench / "spec10.json").read_text(encoding="utf-8")), result


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    copy = make_copy(tmp_path_factory.mktemp("trial-charts"))
    spec, result = draw(copy)
    return {"bench": copy, "spec": spec, "result": result, "rows": rows_of(BENCH / NAME)}


def layers(node, data=None):
    """Every mark of a view with the rows it draws and its encoding. The only filters of chart 10 ask for a kind and a side."""
    data = node["data"]["values"] if "values" in node.get("data", {}) else data
    for step in node.get("transform", []):
        kind, no, side = re.fullmatch(r"datum\.kind == '([a-z ]+)' && (!?)datum\.(tried)", step["filter"]).groups()
        data = [row for row in data if row["kind"] == kind and row[side] is (no == "")]
    if "mark" in node:
        yield node["mark"], data, node.get("encoding", {})
    for child in node.get("layer", []):
        yield from layers(child, data)


def blocks(spec):
    """The legend, and for each trial its four views: names, scale, no answer, points. The table at the foot is not one."""
    legend, *trials, _ = spec["vconcat"]
    for trial in trials:
        assert len(trial["hconcat"]) == 4
    return legend, trials


def marks(view):
    """Every point of a view, with what is drawn of it."""
    return [{**row, "shape": mark["shape"], "ink": mark["fill"] or mark["stroke"], "look": mark, "encoding": encoding}
            for mark, data, encoding in layers(view) if mark["type"] == "point" for row in data]


def texts(view, field):
    return [row[field] for mark, data, encoding in layers(view) if mark["type"] == "text"
            and encoding["text"]["field"] == field for row in sorted(data, key=lambda row: row["y"])]


def strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, (dict, list)):
        for value in node.values() if isinstance(node, dict) else node:
            yield from strings(value)


def expected(rows, trial, status):
    return sorted((model, thinking, task, int(row["seed"]), int(row["points"]), int(row["points_total"]))
                  for t, _, model, thinking, task in SEEDED if t == trial
                  for row in counted(rows, t, model, thinking, task) if row["status"] == status)


def test_every_counted_run_is_one_mark_at_its_points(drawn):
    _, trials = blocks(drawn["spec"])
    total = 0
    for trial, block in zip(TRIALS, trials, strict=True):
        assert block["title"]["text"].endswith(f" · {trial}")
        found = [mark for mark in marks(block["hconcat"][1]) if mark["kind"] == "run"]
        assert sorted((m["model"], m["thinking"], m["task"], m["seed"], m["points"], m["total"]) for m in found) == expected(drawn["rows"], trial, "scored")
        for mark in found:
            assert mark["encoding"]["x"]["field"] == "share" and mark["share"] == pytest.approx(100 * mark["points"] / mark["total"])
        total += len(found)
    assert total == len(SEEDED) * len(SEEDS) - 4


def test_runs_without_an_answer_are_in_their_column_and_counted_as_0(drawn):
    _, trials = blocks(drawn["spec"])
    found = []
    for trial, block in zip(TRIALS, trials, strict=True):
        scale, silent = block["hconcat"][1:3]
        assert silent["title"]["text"] == "no answer"
        assert {mark["kind"] for mark in marks(scale)} <= {"run", "count"}
        here = marks(silent)
        assert sorted((m["model"], m["thinking"], m["task"], m["seed"], m["points"], m["total"]) for m in here) == expected(drawn["rows"], trial, "no answer")
        for mark in here:
            assert mark["points"] == 0 and mark["shape"] not in ("circle", "square")
            assert set(mark["encoding"]["x"]) == {"value"}
        found += here
    assert len(found) == 4


def test_every_row_is_drawn_or_counted_at_the_foot(drawn):
    """The table is worked out here from all rows but those of LINES, so a new row, setting or trial cannot vanish."""
    rows = drawn["rows"]
    shown = [row for line in LINES for row in counted(rows, line[0], *line[2:])]
    rest = [row for row in rows if row not in shown]
    assert len(shown) + len(rest) == len(rows) and rest
    foot = drawn["spec"]["vconcat"][-1]
    assert foot["title"]["text"] == f"Not drawn: the other {len(rest)} of the {len(rows)} rows of bench/{NAME}"
    lines = {}
    for row in rest:
        lines.setdefault(row["trial"], []).append(row)
    assert texts(foot, "trial") == [trial + (" (not counted)" if trial == TOOL_25 else "") for trial in lines]
    for field, status in (("rows", None), ("scored", "scored"), ("no answer", "no answer"), ("out of memory", "out of memory")):
        assert texts(foot, field) == [sum(status in (None, row["status"]) for row in found) for found in lines.values()]
    for what, found in zip(texts(foot, "what"), lines.values(), strict=True):
        models, thinking, boxes = what.split(" · ")
        assert set(models.split(", ")) == {row["model"] for row in found}
        assert set(thinking.removeprefix("thinking ").split(", ")) == {row["thinking"] for row in found}
        assert set(boxes.split(", ")) == {{"box-a": "Box A", "box-b": "Box B"}.get(row["box"], row["box"]) for row in found}
    assert f"It draws {len(shown)} of the {len(rows)} rows of the file. The table at the foot says what the other {len(rest)} are." \
        in " ".join(drawn["spec"]["title"]["subtitle"])


def test_a_heading_says_what_its_trial_has_and_the_block_does_not_draw(drawn):
    """Worked out from the counted rows of the file and the marks, without LINES: a selection copied twice would hide a gap twice."""
    said = {}
    for trial, block in zip(TRIALS, blocks(drawn["spec"])[1], strict=True):
        found = [m for view in block["hconcat"][1:3] for m in marks(view)]
        lines = {(m["model"], m["thinking"], m["task"]) for m in found}
        rest = [row for row in drawn["rows"] if row["trial"] == trial and UNCOUNTED not in row["note"].split("; ")
                and (row["model"], row["thinking"], row["task"].split(":")[0]) not in lines]
        said[trial] = block["title"].get("subtitle")
        if rest:
            off, left = (" and ".join(dict.fromkeys(names)) for names in ([m["thinking"] for m in found], [row["thinking"] for row in rest]))
            assert said[trial] == f"Drawn: thinking {off}. Not drawn: {len(rest)} counted rows of this trial, thinking {left}."
        else:
            assert said[trial] is None
    assert [trial for trial in TRIALS if said[trial]] == [LONG] and "at low and default effort are not drawn" in " ".join(README.split())


def test_the_heading_counts_a_setting_that_is_new(bench):
    """A counted run at a setting that no line shows reaches the heading and the table, and does not vanish."""
    edit(bench, lambda rows: rows.append(dict(_scored(rows), thinking="effort high")))
    spec, _ = draw(bench)
    assert blocks(spec)[1][1]["title"]["subtitle"].endswith("Not drawn: 1 counted rows of this trial, thinking effort high.")
    assert TOOL_26 in texts(spec["vconcat"][-1], "trial")


def test_the_page_in_bench_says_what_the_chart_leaves_out(drawn):
    rows = drawn["rows"]
    shown = [row for line in LINES for row in counted(rows, line[0], *line[2:])]
    rest = [row for row in rows if row not in shown]
    said = " ".join(PAGE.split())

    def of(start):
        found = [row for row in rest if row["trial"].startswith(start)]
        return len(found), sum(row["status"] == "no answer" for row in found)

    assert f"**Chart 10 draws {len(shown)} of the {len(rows)} rows**" in said and f"The other {len(rest)} rows are in this file only" in said
    assert f"- {of('tool loop')[0]} runs of {GLIMMER} that were not counted" in said
    for limit, phrase in (("8192", "at low and at default effort. They are counted runs of that trial"), ("768", "at the same two efforts")):
        both, silent = of(f"one shot, {limit} tokens")
        assert re.search(rf"- {both} rows of .{{0,60}} with {limit} tokens, {phrase}. In {silent} there is no answer\.", said), limit
    assert f"- {of('tool call')[0]} rows of the tool calls of 2026-12-20 and {of('six tasks')[0]} of the six tasks of 2026-12-08" in said


def test_the_small_functions_are_one_count_that_looks_unlike_a_run(drawn):
    *_, last = blocks(drawn["spec"])[1]
    found = marks(last["hconcat"][1])
    counts = [mark for mark in found if mark["kind"] == "count"]
    want = [(model, sum(int(row["points"]) for row in runs), len(runs))
            for t, _, model, thinking, task in COUNTS for runs in [counted(drawn["rows"], t, model, thinking, task)]]
    assert [(m["model"], m["points"], m["total"]) for m in counts] == want == [(ITERA, 8, 12), (DENSE, 9, 12)]
    background = drawn["spec"]["background"]
    for mark in counts:
        assert "seed" not in mark and mark["share"] == pytest.approx(100 * mark["points"] / mark["total"])
        assert mark["look"]["fill"] == background and mark["look"]["stroke"]
    runs = [mark for mark in found if mark["kind"] == "run"]
    assert all(mark["look"]["fill"] != background and mark["look"]["size"] < counts[0]["look"]["size"] for mark in runs)


def test_one_scale_from_0_to_100_for_every_mark(drawn):
    _, trials = blocks(drawn["spec"])
    scales = [encoding["x"]["scale"] for block in trials for mark, _, encoding in layers(block["hconcat"][1]) if mark["type"] == "point"]
    assert len(scales) == 3 * 4 and all(scale == {"domain": [0, 100], "nice": False} for scale in scales)
    assert len({block["hconcat"][1]["width"] for block in trials}) == 1
    assert "independent" not in json.dumps(drawn["spec"])


def test_no_mark_hides_another(drawn):
    """Marks of one line lie one seed below the other, further apart than a mark is high; a cross of size s is its root high at most."""
    for block in blocks(drawn["spec"])[1]:
        drawn_marks = [mark for view in block["hconcat"][1:3] for mark in marks(view)]
        lowest = sorted(mark["y"] for mark in drawn_marks)
        assert len(set(lowest)) == len(lowest)
        size = max(2 * (mark["look"]["size"] / 3.14159) ** 0.5 if mark["shape"] == "circle" else mark["look"]["size"] ** 0.5
                   for mark in drawn_marks if mark["kind"] == "run")
        assert min(b - a for a, b in zip(lowest, lowest[1:])) > size
        for line in {(m["model"], m["thinking"], m["task"]) for m in drawn_marks}:
            down = [m["seed"] for m in sorted(drawn_marks, key=lambda m: m["y"]) if (m["model"], m["thinking"], m["task"]) == line and "seed" in m]
            assert down == sorted(down)
        height = block["hconcat"][1]["height"]
        assert 0 < lowest[0] and lowest[-1] < height


def marks_beside_their_names(spec):
    """The height of a mark must be that of the name of its own line: the same trial, model, setting and task."""
    for trial, block in zip(TRIALS, blocks(spec)[1], strict=True):
        left = block["hconcat"][0]
        heights = sorted(row["y"] for _, data, encoding in layers(left) if encoding.get("text", {}).get("field") == "model" for row in data)
        lines = dict(zip(heights, [line for line in LINES if line[0] == trial], strict=True))
        for mark in (m for view in block["hconcat"][1:3] for m in marks(view)):
            _, tried, *line = lines[min(heights, key=lambda y: abs(y - mark["y"]))]
            assert (tried, *line) == (mark["tried"], mark["model"], mark["thinking"], mark["task"])


@pytest.mark.parametrize("one,other", [
    (("off", VERSIONS), ("effort low", VERSIONS)), (("off", VERSIONS), ("off", REPAIR))], ids=["two settings", "two tasks"])
def test_marks_beside_another_line_of_the_same_model_are_found(drawn, one, other):
    marks_beside_their_names(drawn["spec"])
    spec = json.loads(json.dumps(drawn["spec"]))
    for view in blocks(spec)[1][1]["hconcat"][1:3]:
        lines = [[row for row in view["data"]["values"] if (row["model"], row["thinking"], row["task"]) == (VENUS, *line)] for line in (one, other)]
        for a, b in zip(*lines, strict=True):
            a["y"], b["y"] = b["y"], a["y"]
    with pytest.raises(AssertionError):
        marks_beside_their_names(spec)


def test_the_names_and_the_points_stand_in_the_order_of_the_lines(drawn):
    for trial, block in zip(TRIALS, blocks(drawn["spec"])[1], strict=True):
        left, _, _, right = block["hconcat"]
        models, settings, points, tasks = [], [], [], []
        for t, tried, model, thinking, task in LINES:
            if t != trial:
                continue
            runs = counted(drawn["rows"], t, model, thinking, task)
            models.append(model)
            settings.append(f"{'thinking off' if thinking == 'off' else thinking} · {runs[0]['quant']}")
            if task == SMALL:
                points.append(f"{sum(int(run['points']) for run in runs)} of {len(runs)}")
            else:
                points.append(", ".join(run["points"] + ("" if run["status"] == "scored" else "*") for run in runs) + f" of {runs[0]['points_total']}")
            if tried:
                tasks.append(("small functions", "1 point each") if task == SMALL else tuple(task.split(", ")))
        assert texts(left, "model") == models and texts(left, "setting") == settings
        assert list(zip(texts(left, "task"), texts(left, "total"))) == tasks
        assert texts(right, "text") == points
        assert right["title"]["text"] == "points, seeds 1, 2, 3"
        # The header speaks of seeds, so a count of functions has to say what it counts.
        assert texts(right, "counted") == ["single functions"] * sum(line[0] == trial and line[-1] == SMALL for line in LINES)
    marks_beside_their_names(drawn["spec"])


def test_a_changed_cell_moves_its_mark_and_its_text(bench):
    """Nothing is copied into the program: other points, another seed and another control count reach the picture."""
    def change(rows):
        pick(rows, TOOL_25, GLIMMER, "effort low", VERSIONS)["points"] = "7"
        for row in rows:
            row["seed"] = {"3": "5"}.get(row["seed"], row["seed"])
        counted(rows, LONG, DENSE, "off", SMALL)[0]["points"] = "0"

    edit(bench, change)
    spec, _ = draw(bench)
    first, _, last = blocks(spec)[1]
    mark = marks(first["hconcat"][1])[0]
    assert (mark["seed"], mark["points"], mark["share"]) == (1, 7, pytest.approx(700 / 48))
    assert texts(first["hconcat"][3], "text")[0] == "7, 48, 47 of 48" and first["hconcat"][3]["title"]["text"] == "points, seeds 1, 2, 5"
    assert texts(last["hconcat"][3], "text")[-1] == "8 of 12"


# ---------------------------------------------------------------- colours, words and the file

def _rgb(ink):
    return [int(ink[i:i + 2], 16) / 255 for i in (1, 3, 5)]


def _linear(value):
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _contrast(one, other):
    light, dark = sorted((sum(w * _linear(c) for w, c in zip((0.2126, 0.7152, 0.0722), _rgb(ink))) for ink in (one, other)), reverse=True)
    return (light + 0.05) / (dark + 0.05)


def _seen(ink, matrix):
    red, green, blue = map(_linear, _rgb(ink))
    out = [min(1, max(0, a * red + b * green + c * blue)) for a, b, c in matrix]
    return [255 * (12.92 * v if v <= 0.0031308 else 1.055 * v ** (1 / 2.4) - 0.055) for v in out]


# The matrices of test_make_charts_drafts.py, for the two red-green deficiencies.
DEFICIENCIES = (((0.367, 0.861, -0.228), (0.280, 0.673, 0.047), (-0.012, 0.043, 0.969)),
                ((0.152, 1.053, -0.205), (0.115, 0.786, 0.099), (-0.004, -0.048, 1.052)))


def test_the_tried_model_and_the_control_differ_by_colour_and_shape(drawn):
    legend, trials = blocks(drawn["spec"])
    looks = {True: set(), False: set()}
    for block in trials:
        for mark in (m for view in block["hconcat"][1:3] for m in marks(view)):
            assert mark["tried"] == (mark["model"] in (GLIMMER, VENUS, ITERA))
            ink = mark["look"]["stroke"] if mark["kind"] != "run" else mark["look"]["fill"]
            looks[mark["tried"]].add((ink, mark["shape"] if mark["kind"] != "no answer" else ""))
    shapes = {side: {shape for _, shape in look if shape} for side, look in looks.items()}
    assert shapes == {True: {"circle"}, False: {"square"}}
    (tried,), (control,) = ({ink for ink, _ in looks[side]} for side in (True, False))
    assert "#c98500" == tried and "#9085e9" == control, "the pair of charts 08 and 09"
    assert min(_contrast(ink, drawn["spec"]["background"]) for ink in (tried, control)) >= 3
    for matrix in DEFICIENCIES:
        assert sum((a - b) ** 2 for a, b in zip(_seen(tried, matrix), _seen(control, matrix))) ** 0.5 >= 80
    # The legend shows every look that the blocks use, and names it.
    def look(mark):
        return tuple(mark[k] for k in ("shape", "size", "fill", "stroke"))
    in_blocks = {look(m["look"]) for block in trials for view in block["hconcat"][1:3] for m in marks(view)}
    assert {look(mark) for mark, _, _ in layers(legend) if mark["type"] == "point"} == in_blocks and len(in_blocks) == 6
    words = [row["words"] for mark, data, _ in layers(legend) if mark["type"] == "text" for row in data]
    assert words == ["one run, tried model", "one run, its control", "run without an answer, counted as 0*", "count of the small functions"]


def test_the_title_and_the_subtitle(drawn):
    title = drawn["spec"]["title"]
    assert title["text"] == "Model trials, December 2026 — three of them beside their controls"
    said = " ".join(title["subtitle"])
    for part in ("One mark is one run: its share of the task's points.", "Three seeds for each model and task", "on the R9700.",
                 "Thinking was off or effort low", "A cross is a run without an answer; the rule of its trial counted it as 0 points.",
                 "The two Qwen4 controls with thinking off ran on two days and have the same points, seed for seed. Read them as one sample, not two.",
                 "The twelve small functions had one run each", "The chart ranks nothing beyond each trial's own question."):
        assert part in said, part
    for text in strings(drawn["spec"]):
        assert not re.search(r"\b(we|our|best|better|worse|wins?|winner|beats?|leads?)\b", text, re.I), text
        assert "load" + "-bearing" not in text.lower()


def test_the_size_of_the_picture_and_of_its_text(drawn):
    spec = drawn["spec"]
    sizes = [float(size) for size in re.findall(r'[fF]ontSize": ([\d.]+)', json.dumps(spec))]
    assert min(sizes) >= 11 and set(sizes) <= {11, 11.5, 12, 13, 14, 18}
    legend, trials = blocks(spec)
    widths = {sum(view["width"] for view in block["hconcat"]) + 3 * block["spacing"] for block in trials} | {legend["width"]}
    assert len(widths) <= 2 and all(820 <= width + 2 * spec["config"]["padding"] <= 910 for width in widths), widths


def _description(png, keyword=b"Description\0"):
    at = 8
    while at < len(png):
        length, kind = struct.unpack(">I4s", png[at:at + 8])
        if kind == b"tEXt" and png[at + 8:].startswith(keyword):
            return png[at + 8 + len(keyword):at + 8 + length].decode("latin-1")
        at += 12 + length
    return None


def test_the_picture_carries_its_subtitle_as_description(drawn):
    want = " ".join(drawn["spec"]["title"]["subtitle"])
    assert "?" not in want and want.isascii()
    assert _description((drawn["bench"] / PICTURE).read_bytes()) == want
    # The published file too, so a picture from before a change of the words is found.
    assert _description((BENCH / PICTURE).read_bytes()) == want


def _digest(folder):
    return _description((folder / PICTURE).read_bytes(), b"Specification\0")


def test_the_published_picture_was_drawn_from_the_data_of_today(drawn, bench):
    """The program writes the digest of what it drew into the file. The words can stay the same while a point moves."""
    spec = (drawn["bench"] / "spec10.json").read_bytes()
    assert _digest(BENCH) == _digest(drawn["bench"]) == hashlib.sha256(spec).hexdigest(), "draw the charts again"
    edit(bench, lambda rows: pick(rows, TOOL_25, GLIMMER, "effort low", VERSIONS).update(points="43"))
    changed, _ = draw(bench)
    assert changed["title"] == drawn["spec"]["title"] and _digest(bench) != _digest(BENCH)


def test_no_number_of_the_file_is_typed_into_the_program():
    """In the trial code a string has no digit outside the names of models, and a number is a size, a place or a percentage."""
    source = (BENCH / "make_charts.py").read_text(encoding="utf-8")
    tree = ast.parse(source)
    names = {"model_trials", "trial_blocks", "sub10", "panel10", "_lines", "_months", "_repeat", "_functions"}

    def ours(node):
        targets = node.targets if isinstance(node, ast.Assign) else []
        found = {n.id for target in targets for n in ast.walk(target) if isinstance(n, ast.Name)}
        return getattr(node, "name", "").startswith("_trial") or any(n.startswith("TRIAL_") or n in names for n in found)

    parts = [node for node in tree.body if ours(node)]
    assert len(parts) >= 20
    rows = rows_of(BENCH / NAME)
    models = {row["model"] for row in rows}
    for node in parts:
        documented = ast.get_docstring(node, clean=False) if isinstance(node, ast.FunctionDef) else None
        for leaf in ast.walk(node):
            if not isinstance(leaf, ast.Constant) or leaf.value == documented:
                continue
            if isinstance(leaf.value, str) and leaf.value not in models:
                # Patterns, the path of a mark, and the 0 of two phrases.
                text = re.sub(r"\[0-9\](\{1,9\})?|M-0\.5.*|chart 10|as 0 points|counted as 0\*|counted as 0 by the trial's rule", "", leaf.value)
                assert not re.search(r"\d", text), leaf.value
    # No total of a task either. The totals up to 18 are left out, because text sizes and distances reach that far.
    code = "\n".join(re.sub(r"(?m)#.*$", "", ast.get_source_segment(source, node)) for node in parts)
    for total in {row["points_total"] for row in rows if int(row["points_total"]) > 18}:
        assert not re.search(rf"(?<![\d.]){total}(?![\d.])", code), total
    assert "8192" not in code and "2026" not in code


def test_the_gate_line_counts_the_runs(drawn):
    drawn_runs = sum(len(counted(drawn["rows"], t, model, thinking, task)) for t, _, model, thinking, task in LINES)
    assert f"trial gate: OK — {len(drawn['rows'])} rows, of which chart 10 draws {drawn_runs} in 3 trials and lists {len(drawn['rows']) - drawn_runs}" in drawn["result"].stdout.splitlines()


# ---------------------------------------------------------------- the two pages

README = (REPO / "docs/measurements.md").read_text(encoding="utf-8")
PAGE = (BENCH / "README.md").read_text(encoding="utf-8")


def test_the_pages_count_the_pictures_and_name_the_source():
    stems = sorted(path.name for path in BENCH.glob("*.png"))
    assert len(stems) == 11 and stems[-2] == PICTURE
    assert "regenerates all eleven images" in README and "regenerates all eleven images" in PAGE
    assert "comes from `bench/model_trials.csv` alone" in " ".join(README.split())
    assert "panel 10 from `model_trials.csv`" in PAGE and f"| `{PICTURE}` |" in PAGE
    assert not re.search(r"\b(all nine|nine images|all ten|ten images)\b", README + PAGE)


def test_the_picture_stands_after_the_table_and_its_text_is_true_of_the_rows():
    section = README.split("\n### Models tried in December 2026\n")[1].split("\n## ")[0]
    alt = " ".join(re.search(rf"!\[([^\]]*)\]\(\.\./bench/{PICTURE}\)", section)[1].split())
    assert section.rindex("\n| ") < section.index(f"bench/{PICTURE}") < section.index("All rows are from the R9700")
    rows = rows_of(BENCH / NAME)

    def shares(trial, model, thinking, *tasks):
        return [int(r["points"]) / int(r["points_total"]) for t in tasks for r in counted(rows, trial, model, thinking, t) if r["status"] == "scored"]

    assert max(shares(TOOL_26, VENUS, "off", REPAIR)) < min(shares(TOOL_26, QWEN4, "off", REPAIR))
    assert "Agent-Venus with thinking off lies lower than Qwen4 on the module repair" in alt
    for model in (VENUS, QWEN4):
        assert 6 - len(shares(TOOL_26, model, "effort low", VERSIONS, REPAIR)) == 2
    assert "at low effort both models have two runs in a column of their own for no answer, which counted as none of the points" in alt
    itera, dense = (shares(LONG, model, "off", VERSIONS, SPLITTER, REPAIR) for model in (ITERA, DENSE))
    assert (min(itera), max(itera)) == (0, 1) and min(dense) > 2 / 3
    assert "With thinking off the runs of IteraCoder spread from none of the points to all of them, and those of qwen3.8 stay in the upper third" in alt
