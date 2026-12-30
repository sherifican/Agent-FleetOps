"""`bench/model_trials.csv` and the two sections that speak of it.

The file holds one row for each run of the model trials of December 2026. This test says what a row may hold, and works out again from
the rows every number of the table "Models tried in December 2026" in docs/measurements.md and the points that the operating log gives for
the same models. It cannot say whether a row agrees with the run record it was copied from: the records are not in this repository.
"""

import csv
import re
from collections import Counter
from pathlib import Path
from statistics import median

import pytest

REPO = Path(__file__).resolve().parents[2]
COLUMNS = ("trial date task model quant box device serving_stack thinking attempt seed points points_total wall_seconds status "
           "note").split()
VERSIONS, SPLITTER, REPAIR = "version ranges, 48 cases", "text splitter, 50 cases", "private module repair, 16 checks"
SMALL = "small function: "
TOTALS = {VERSIONS: 48, SPLITTER: 50, REPAIR: 16, "one function, 8 cases": 8, "seeded bugs, 5 issues": 5,
          "claims against evidence, 13 claims": 13, "review of real code, 5 flaws": 5, "cause of a failed run, 4 points": 4,
          "tool call from a text, screens A to C": 3}
SCREENS = r"tool call from (an image, screen [ABC](, flat schema)?|a text, screen [ABC])"
GLIMMER, VENUS, ITERA = NEW = ("Muse-Glimmer-1.5-30B", "Agent-Venus-35BA3B", "IteraCoder-27B-v3")
QWEN4, DENSE = "Qwen4-35B-A3B", "qwen3.8:27b"
TOOL_25, TOOL_26 = "tool loop, 2026-12-25", "tool loop, 2026-12-26"
LONG, SHORT = "one shot, 8192 tokens, 2026-12-25", "one shot, 768 tokens, 2026-12-25"
ALLOWED = {
    "trial": {TOOL_25, TOOL_26, LONG, SHORT, "six tasks, 2026-12-08", "tool call, 2026-12-20"},
    "model": {*NEW, QWEN4, DENSE, "qwen3.8:27b-vision", "gemma4:12b", "gemma4:26b-a4b-it-qat", "GPT-6.2 Sol", "Grok 4.7"},
    "quant": {"", "INT4-Q4_K", "Q6_K", "Q4_K_M", "q4_K_M", "UD-Q6_K", "UD-IQ4_XS"},
    "box": {"box-a", "box-b", "cloud"},
    "device": {"", "dgpu-a", "dgpu-b", "dgpu-a, a part on the CPU", *(f"dgpu-a, experts of {n} layers on the CPU" for n in (12, 14, 16, 20))},
    "serving_stack": {"llama-server b12997", "llama-server b13696", "llama-server", "ollama", "its own command-line tool"},
    "thinking": {"off", "on", "default effort", "effort low", "effort high", "effort xhigh", "not set"},
    "attempt": {"tool loop", "one shot"},
    "seed": {"", "1", "2", "3", "101"},
    "status": {"scored", "no answer", "out of memory"},
}
RULE = "counted as 0 by the trial's rule"
UNCOUNTED = "not one of the counted runs"


def _read(name):
    with open(REPO / "bench" / name, newline="", encoding="utf-8") as fh:
        return list(csv.reader(fh))


HEADER, *CELLS = _read("model_trials.csv")
ROWS = [dict(zip(HEADER, cells)) for cells in CELLS]
LOG = [dict(zip(_read("local_model_throughput.csv")[0], cells)) for cells in _read("local_model_throughput.csv")[1:]]
README = (REPO / "docs/measurements.md").read_text(encoding="utf-8")
SECTION = re.split(r"\n#{2,3} ", README.split("\n### Models tried in December 2026\n")[1])[0]
PROSE = " ".join(re.sub(r"^\|.*$", "", SECTION, flags=re.M).split())
BENCH = (REPO / "bench" / "README.md").read_text(encoding="utf-8")
BENCH_SECTION = " ".join(BENCH.split("\n## Model trials\n")[1].split("\n## ")[0].split())


def runs(**where):
    return [r for r in ROWS if all(r[k] == v for k, v in where.items())]


def seeds(task, box="box-b", **where):
    """The points of the seeds 1, 2 and 3 of one cell, the uncounted runs left out."""
    found = [r for r in runs(task=task, box=box, **where) if UNCOUNTED not in r["note"].split("; ")]
    assert [r["seed"] for r in found] == ["1", "2", "3"], (task, where)
    return found


def small(**where):
    found = [r for r in runs(**where) if r["task"].startswith(SMALL)]
    assert len({r["task"] for r in found}) == len(found) == 12, where
    return found


def points(found):
    return [int(r["points"]) for r in found]


# ---------------------------------------------------------------- the rows

def test_the_file_parses_and_every_row_has_every_column():
    assert HEADER == COLUMNS
    assert CELLS and {len(cells) for cells in CELLS} == {len(COLUMNS)}
    assert [c for cells in CELLS for c in cells if c != c.strip()] == []


@pytest.mark.parametrize("column", sorted(ALLOWED))
def test_a_cell_holds_an_allowed_value(column):
    # Equal and not "within": a value that no row uses any more has to leave the list too.
    assert {r[column] for r in ROWS} == ALLOWED[column]


def test_the_date_is_that_of_the_trial():
    assert [r for r in ROWS if r["trial"].split(", ")[-1] != r["date"]] == []


def test_the_numbers_are_plain_digits():
    for r in ROWS:
        assert re.fullmatch(r"\d*", r["points"]) and re.fullmatch(r"[1-9]\d*", r["points_total"]), r
        assert re.fullmatch(r"(\d+\.\d+)?", r["wall_seconds"]), r
        assert r["wall_seconds"] or r["box"] == "cloud" or r["status"] == "out of memory", r


def test_no_run_is_there_twice():
    key = [c for c in COLUMNS if c not in ("points", "points_total", "wall_seconds", "status", "note")]
    assert [k for k, n in Counter(tuple(r[c] for c in key) for r in ROWS).items() if n > 1] == []


def test_the_full_points_are_those_of_the_task():
    for r in ROWS:
        one = r["task"].startswith(SMALL) or re.fullmatch(SCREENS, r["task"])
        assert int(r["points_total"]) == (1 if one else TOTALS[r["task"]]), r
    assert len({r["task"] for r in ROWS if r["task"].startswith(SMALL)}) == 12


def test_the_points_lie_between_zero_and_the_full_points():
    assert [r for r in ROWS if r["points"] and not 0 <= int(r["points"]) <= int(r["points_total"])] == []


def test_the_status_agrees_with_the_points():
    for r in ROWS:
        by_rule = any(part.startswith(RULE) for part in r["note"].split("; "))
        if r["status"] == "scored":
            assert r["points"] and not by_rule, r
        else:
            assert r["points"] == ("0" if by_rule else ""), r
            assert by_rule is False or r["status"] == "no answer", r


def test_a_model_has_one_quant_in_one_place():
    quant = {}
    for r in ROWS:
        assert (r["box"] == "cloud") == (not r["device"]) == (r["serving_stack"] == "its own command-line tool"), r
        assert not r["device"] or r["device"][:6] == r["box"].replace("box", "dgpu"), r
        quant.setdefault((r["model"], r["box"], r["serving_stack"].split()[0]), set()).add(r["quant"])
    assert [k for k, v in quant.items() if len(v) != 1] == []


def test_both_models_of_the_one_shot_trial_had_the_same_runs():
    for trial, efforts, n in ((LONG, ("off", "default effort", "effort low"), 21), (SHORT, ("default effort", "effort low"), 15)):
        assert {r["thinking"] for r in runs(trial=trial)} == set(efforts)
        for effort in efforts:
            one, other = ([(r["task"], r["seed"]) for r in runs(trial=trial, thinking=effort, model=m)] for m in (ITERA, DENSE))
            assert sorted(one) == sorted(other) and len(one) == n


# ---------------------------------------------------------------- the table of docs/measurements.md

CONTROL = {GLIMMER: (TOOL_25, "effort low", QWEN4, "Qwen4", "Better than"), VENUS: (TOOL_26, "off", QWEN4, "Qwen4", "As good as"),
           ITERA: (LONG, "off", DENSE, "qwen3.8", "Better than")}
NUMBER_WORDS = "three one two third one two one six twice three two six two".split()
QUESTION = {VERSIONS: "version ranges", SPLITTER: "a text splitter", REPAIR: "a module repair"}


def expected_table():
    log = {(r["model"], r["box"]): r["verdict"] for r in LOG if r["verdict"] and r["model"] in NEW}
    table = []
    for model, (trial, thinking, control, short, word) in CONTROL.items():
        ours, theirs = dict(trial=trial, model=model, thinking=thinking), dict(trial=trial, model=control, thinking="off")
        for task in [t for t in QUESTION if runs(task=t, **ours)]:
            a, b = (", ".join(map(str, points(seeds(task, **w)))) for w in (ours, theirs))
            table.append([model, f"{word} {short} at {QUESTION[task]}?", f"{a} against {b} of {TOTALS[task]}", log[model, "box-b"]])
        if trial == LONG:
            a, b = (sum(points(small(**w))) for w in (ours, theirs))
            table.append([model, f"{word} {short} at small functions?", f"{a} against {b} of 12, one run each", log[model, "box-b"]])
    return table


def test_the_table_is_computed_from_the_rows():
    lines = [[c.strip() for c in line.strip("|").split("|")] for line in SECTION.splitlines() if line.startswith("|")]
    assert lines[0] == ["Model", "Question", "Points against the control's, seeds 1, 2, 3", "Decision"]
    assert lines[2:] == expected_table()


def test_the_decisions_are_the_ones_that_were_taken():
    said = {(line[0], line[-1]) for line in expected_table()}
    assert said == {(GLIMMER, "reserve"), (VENUS, "not adopted"), (ITERA, "not adopted")}


def test_the_prose_under_the_table_is_true_of_the_rows():
    def times(model):
        return [float(r["wall_seconds"]) for t in (VERSIONS, REPAIR) for r in seeds(t, trial=TOOL_25, model=model)]

    # Only the runs at low effort are counted ones, so `seeds` needs no word about the effort.
    assert len(times(GLIMMER)) == 6 and max(times(GLIMMER)) < min(times(QWEN4))
    assert "each of its six runs was faster than every run of Qwen4" in PROSE
    low = [[r["status"] for r in runs(trial=TOOL_26, model=m, thinking="effort low")] for m in (VENUS, QWEN4)]
    assert [(s.count("no answer"), len(s)) for s in low] == [(2, 6), (2, 6)]
    assert "at low effort Agent-Venus and Qwen4 each had two of six" in PROSE
    higher = [r["status"] for r in runs(model=GLIMMER) if r["thinking"] in ("effort high", "effort xhigh")]
    assert higher == ["no answer"] * 2 and "at higher effort Muse-Glimmer had none that answered" in PROSE
    note = seeds(VERSIONS, trial=LONG, model=ITERA, thinking="off")[0]["note"]
    assert note.endswith("the reply opens its code block twice, so the scorer found no function; without the second opening it gets 45")
    assert "The 0 of IteraCoder is a reply that opens its code block twice; without the second opening it gets 45" in PROSE
    assert {r["device"] for m in NEW for r in runs(model=m) if UNCOUNTED not in r["note"]} == {"dgpu-b"} and "from the R9700" in PROSE


def test_no_other_number_stands_in_the_prose():
    text = re.sub(r"`[^`]*`|\]\([^)]*\)", " ", PROSE)
    for name in ("Qwen4-35B-A3B", "UD-Q6_K", "qwen3.8:27b", "qwen3.8", "Qwen4", "R9700"):
        text = text.replace(name, " ")
    assert re.findall(r"\d[\d.,]*", text) == ["0", "45,"], text
    # Nor a number as a word, beyond these. The counts among them are checked above and in test_make_charts_trials.py.
    words = r"\b(one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|dozen|once|twice|half|third)\b"
    assert re.findall(words, text.lower()) == NUMBER_WORDS, text


# ---------------------------------------------------------------- the operating log and the page in bench/

def quality(found_by_task):
    """The points of the cells as the operating log writes them: `44/37/46 of 48; 14/14/11 of 16`."""
    return "; ".join("/".join("no answer" if r["status"] == "no answer" else r["points"] for r in found) + f" of {TOTALS[task]}"
                     for task, found in found_by_task)


def test_the_points_in_the_operating_log_are_those_of_the_rows():
    def pair(**where):
        return quality([(t, seeds(t, **where)) for t in (VERSIONS, REPAIR)])

    def total(model):
        where = dict(trial=LONG, model=model, thinking="off")
        shares = [median(points(seeds(t, **where))) / TOTALS[t] for t in (VERSIONS, SPLITTER, REPAIR)]
        return (sum(shares) + sum(points(small(**where))) / 12) / 4

    (alone,) = runs(model=GLIMMER, box="box-a")
    want = {(GLIMMER, "box-b", "thinking effort low"): pair(trial=TOOL_25, model=GLIMMER, thinking="effort low"),
            (GLIMMER, "box-a", "thinking effort low"): f"{alone['points']} of {alone['points_total']}",
            (VENUS, "box-b", "thinking off"): pair(trial=TOOL_26, model=VENUS, thinking="off"),
            (VENUS, "box-b", "thinking effort low"): pair(trial=TOOL_26, model=VENUS, thinking="effort low"),
            (ITERA, "box-b", "thinking off"): f"{total(ITERA):.3f} of 1"}
    got = {(r["model"], r["box"], re.search(r"thinking [a-z ]+", r["condition"])[0]): r["quality_score"]
           for r in LOG if r["model"] in NEW and r["quality_score"]}
    assert got == want


def test_the_page_in_bench_describes_every_task_and_status():
    assert f"of the controls beside them: {len(ROWS)} rows." in BENCH_SECTION
    for task in {r["task"] for r in ROWS}:
        name = SMALL + "..." if task.startswith(SMALL) else re.sub(r", screen.*", "", task)
        assert f"`{name}`" in BENCH_SECTION, task
    for word in (*ALLOWED["status"], *ALLOWED["attempt"], "flat schema"):
        assert f"`{word}`" in BENCH_SECTION, word
    assert "| `model_trials.csv` |" in BENCH


def test_the_page_in_bench_names_the_rows_that_are_no_run():
    odd = [r["note"] for r in ROWS if re.search("the server (did not start|had stopped)", r["note"])]
    assert len(odd) == 2 and "Two rows of 2026-12-20 are not:" in BENCH_SECTION
    (alone,) = [r for r in ROWS if r["task"].endswith("screens A to C")]
    assert alone["note"] in odd and alone["points_total"] == "3" and "so it stands for three prompts" in BENCH_SECTION


def test_what_the_page_in_bench_says_about_the_controls():
    first, second = ([points(seeds(t, trial=x, model=QWEN4, thinking="off")) for t in (VERSIONS, REPAIR)] for x in (TOOL_25, TOOL_26))
    assert first == second and "has the same points there, seed for seed" in BENCH_SECTION
    # Runs of their own, as the dates and the times show: no page and no chart may call the second set the runs of the first day.
    days, times = ([[r[k] for t in (VERSIONS, REPAIR) for r in seeds(t, trial=x, model=QWEN4, thinking="off")] for x in (TOOL_25, TOOL_26)]
                   for k in ("date", "wall_seconds"))
    assert set(days[0]) == {"2026-12-25"} and set(days[1]) == {"2026-12-26"} and not set(times[0]) & set(times[1])
    assert "ran again for the second tool loop" in BENCH_SECTION
    # The replies themselves are not published, so no page may say that they are the same.
    assert not re.search(r"same (text|(six )?replies)", BENCH_SECTION + PROSE)
    that_day = runs(trial="six tasks, 2026-12-08", task=VERSIONS)
    assert [r["status"] for r in that_day] == ["no answer"] and "here is only the run that gave no answer" in BENCH_SECTION
    assert [cells for cells in _read("qwen4_tasks.csv") if VERSIONS in cells and cells[-1].startswith("2026-12-08")]


def test_the_lines_of_both_sections_are_short():
    assert [line for line in (SECTION + BENCH.split("\n## Model trials\n")[1].split("\n## ")[0]).splitlines() if len(line) > 120] == []
