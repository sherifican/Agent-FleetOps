"""The draft-model table in bench/: what make_charts.py refuses, and what chart 09 draws.

Each run test starts the real script on a copy of the shipped data. A stand-in replaces the renderer
and keeps the specifications in the order they are drawn. The new chart is number 9. Nothing is imported
from test_make_charts_qwen4.py; the helpers below are copied and narrowed to this file.

Expected numbers, row counts and model names are read from the CSV in the copy under test. The fixed
lists (columns, drafts, prompts, legend words) are the ones the brief names.
"""
import ast
import csv
from decimal import Decimal, ROUND_HALF_UP
import json
import math
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

REPO = Path(__file__).resolve().parents[2]
BENCH = REPO / "bench"
NAME = "draft_models.csv"
COLUMNS = (
    "model quant box device draft draft_max prompt tok_per_sec lowest highest statistic n_runs "
    "drafts_accepted drafts_offered same_text_as_no_draft condition"
).split()
DRAFTS = (
    "none",
    "built-in MTP head",
    "MTP file of 2026-12-04",
    "MTP file of 2026-12-07",
    "DFlash2 drafter",
)
OLD_DRAFT = "MTP file of 2026-12-04"
PROMPTS = ("code", "prose", "edit", "json", "table", "math")
LEGEND = ("no draft", "built-in MTP head", "separate MTP file", "DFlash2 drafter")
KIND = {
    "none": "no draft",
    "built-in MTP head": "built-in MTP head",
    "MTP file of 2026-12-04": "separate MTP file",
    "MTP file of 2026-12-07": "separate MTP file",
    "DFlash2 drafter": "DFlash2 drafter",
}
# Text sizes panel 8 already uses. "The same text sizes" means these, and nothing below 11.
SIZES = {11, 11.5, 12, 13, 14, 18}
PLAIN = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,6})?")
WHOLE = re.compile(r"[0-9]{1,9}")
COUNT = re.compile(r"([0-9]{1,9})(?:-([0-9]{1,9}))?")
DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2} ")
DRAFT_CELLS = ("draft_max", "drafts_accepted", "drafts_offered", "same_text_as_no_draft")
NUMBER_FIELDS = ("tok_per_sec", "lowest", "highest", "n_runs")
DOT = "\u00b7"
GATE = "draft gate: OK \u2014 {n} rows, {m} settings"
TITLE = "Drafting \u2014 decode speed by draft model and draft length"

STAND_IN = """import os
def vegalite_to_png(spec, scale=1):
    here = os.path.dirname(os.path.abspath(__file__))
    number = len([name for name in os.listdir(here) if name.startswith("spec") and name.endswith(".json")]) + 1
    with open(os.path.join(here, f"spec{number}.json"), "w", encoding="utf-8") as fh:
        fh.write(spec)
    with open(os.path.join(here, f"scale{number}.txt"), "w", encoding="utf-8") as fh:
        fh.write(str(scale))
    return bytes(8) + (13).to_bytes(4, "big") + bytes(40)
"""


def _constants():
    """Names the chart script already publishes, so a test does not keep a second copy of a device or a colour."""
    tree = ast.parse((BENCH / "make_charts.py").read_text(encoding="utf-8"))
    found = {}
    for node in tree.body:
        if not isinstance(node, ast.Assign):
            continue
        try:
            value = ast.literal_eval(node.value)
        except (ValueError, SyntaxError):
            continue
        target = node.targets[0]
        if isinstance(target, ast.Name):
            found[target.id] = value
        elif isinstance(target, ast.Tuple):
            ids = [elt.id for elt in target.elts if isinstance(elt, ast.Name)]
            if isinstance(value, tuple) and len(ids) == len(value):
                found.update(zip(ids, value))
    return found


CONST = _constants()
PLACES = CONST["QWEN4_PLACES"]
BG, FG, MUTED = CONST["BG"], CONST["FG"], CONST["MUTED"]
MTP_OFF = CONST["MTP_SCALE"]["range"][CONST["MTP_SCALE"]["domain"].index("MTP off")]
MTP_ON = CONST["MTP_SCALE"]["range"][CONST["MTP_SCALE"]["domain"].index("MTP on")]


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def rounded(cell, places=1):
    """One decimal, a half rounded up, with a thousands separator, as the other Qwen4 labels are written.

    A float is taken through its shortest decimal text, so 1000.25 stays 1000.25 and still rounds to 1,000.3.
    """
    return f"{Decimal(str(cell)).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):,}"


def count_ends(cell):
    """A count, or the low and high of several runs. None when it is not a count."""
    match = COUNT.fullmatch(cell or "")
    if not match:
        return None
    low, high = int(match[1]), int(match[2] or match[1])
    return (low, high) if low <= high else None


def max_key(cell):
    """draft_max as a number, so 8 and 08 are one value. Blank stays blank."""
    return None if cell == "" else int(cell)


def group_key(row):
    return (row["model"], row["quant"], row["box"], row["device"])


def setting_key(row):
    return (*group_key(row), row["draft"], max_key(row["draft_max"]))


def grouped(rows):
    """Groups in file order, each a list of its rows in file order."""
    order, buckets = [], {}
    for row in rows:
        key = group_key(row)
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(row)
    return [(key, buckets[key]) for key in order]


def settings_of(rows):
    """Draft settings of one group, in file order, old file included."""
    order, buckets = [], {}
    for row in rows:
        key = (row["draft"], max_key(row["draft_max"]))
        if key not in buckets:
            buckets[key] = []
            order.append(key)
        buckets[key].append(row)
    return [(key, buckets[key]) for key in order]


def prompts_of(rows):
    return list(dict.fromkeys(row["prompt"] for row in rows))


def gate_line(rows):
    """N is every data row. M is every setting, including the old MTP file, which is checked."""
    seen = []
    for row in rows:
        key = setting_key(row)
        if key not in seen:
            seen.append(key)
    return GATE.format(n=len(rows), m=len(seen))


def n_phrase(runs):
    low, high = min(runs), max(runs)
    return f"n={low}" if low == high else (f"n={low}-{high}", f"n={low}\u2013{high}", f"n={low} to {high}")


def detail_texts(draft, draft_max, runs):
    """The second line of a row label. Several spellings of a range are accepted; a single n has one spelling."""
    phrase = n_phrase(runs)
    phrases = (phrase,) if isinstance(phrase, str) else phrase
    if draft == "none":
        # "nothing, and ` · n=N`" can be read as a bare n= or as a separator left in front of n=.
        return [text for phrase in phrases for text in (phrase, f" {DOT} {phrase}", f"{DOT} {phrase}")]
    head = f"up to {int(draft_max)} drafted tokens {DOT} "
    return [head + phrase for phrase in phrases]


def positive_number(cell):
    return bool(cell) and PLAIN.fullmatch(cell) is not None and float(cell) > 0


def shipped_problems(rows):
    """The brief's rules, applied by the test to its own oracle. A problem here means the CSV and the test disagree."""
    problems = []
    seen = set()
    by_group = {}
    for number, row in enumerate(rows, 1):
        if (row["box"], row["device"]) not in PLACES:
            problems.append((number, "place"))
        if row["draft"] not in DRAFTS:
            problems.append((number, "draft"))
        if row["prompt"] not in PROMPTS:
            problems.append((number, "prompt"))
        if not all(positive_number(row[field]) for field in NUMBER_FIELDS):
            problems.append((number, "number"))
        elif not Decimal(row["lowest"]) <= Decimal(row["tok_per_sec"]) <= Decimal(row["highest"]):
            problems.append((number, "range"))
        if row["statistic"] != "median":
            problems.append((number, "statistic"))
        if DATE.match(row["condition"]) is None:
            problems.append((number, "date"))
        filled = [bool(row[field]) for field in DRAFT_CELLS]
        drafted = row["draft"] != "none"
        if filled != [drafted] * 4:
            problems.append((number, "cells"))
        elif drafted:
            if WHOLE.fullmatch(row["draft_max"]) is None:
                problems.append((number, "max"))
            accepted, offered = count_ends(row["drafts_accepted"]), count_ends(row["drafts_offered"])
            if not accepted or not offered or accepted[0] > offered[0] or accepted[1] > offered[1]:
                problems.append((number, "counts"))
            if row["same_text_as_no_draft"] not in ("yes", "no"):
                problems.append((number, "yesno"))
        key = (*setting_key(row), row["prompt"])
        if key in seen:
            problems.append((number, "repeat"))
        seen.add(key)
        by_group.setdefault(group_key(row), []).append(row)
    for key, group in by_group.items():
        sets = [frozenset(row["prompt"] for row in rows_of_setting) for _, rows_of_setting in settings_of(group)]
        if len(set(sets)) != 1:
            problems.append((key, "prompts"))
        if not any(row["draft"] == "none" for row in group):
            problems.append((key, "baseline"))
    return problems


@pytest.fixture
def bench(tmp_path):
    copy = tmp_path / "bench"
    copy.mkdir()
    for path in BENCH.iterdir():
        if path.suffix in (".csv", ".jsonl", ".py"):
            shutil.copy(path, copy / path.name)
    (copy / "vl_convert.py").write_text(STAND_IN, encoding="utf-8")
    return copy


def run(bench):
    """The real script. The stand-in sits beside it and has to be the vl_convert it imports.

    A default CPython puts that directory on sys.path. PYTHONSAFEPATH takes it off, so the child is
    started without that variable and with the directory on PYTHONPATH as well.
    """
    env = dict(os.environ)
    env.pop("PYTHONSAFEPATH", None)
    previous = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = str(bench) + (os.pathsep + previous if previous else "")
    return subprocess.run(
        [sys.executable, str(bench / "make_charts.py")],
        capture_output=True, text=True, encoding="utf-8", timeout=120, env=env,
    )


def edit(bench, change):
    """change(rows) alters the list in place."""
    path = bench / NAME
    rows = rows_of(path)
    change(rows)
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, COLUMNS, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def refused(bench, *parts):
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith(f"make_charts: {NAME} invalid: "), result.stderr
    assert "Traceback" not in result.stderr
    for part in parts:
        assert part in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))
    return result


def accepted(bench):
    result = run(bench)
    assert result.returncode == 0, result.stderr
    lines = result.stdout.splitlines()
    at = next(i for i, line in enumerate(lines) if line.startswith("qwen4 gate:"))
    assert lines[at + 1] == gate_line(rows_of(bench / NAME))
    assert at + 1 < next(i for i, line in enumerate(lines) if ".png" in line)
    return result


def check_refused(bench, change, *parts):
    """The changed file is refused. Restored, the ordinary shipped file is accepted."""
    path = bench / NAME
    original = path.read_bytes()
    edit(bench, change)
    refused(bench, *parts)
    path.write_bytes(original)
    accepted(bench)


def first_group(rows):
    return grouped(rows)[0]


def unpublished_device():
    known = {device for _, device in PLACES}
    for name in ("both-dgpu", "cpu", "cloud", "nope"):
        if name not in known:
            return name
    raise AssertionError("every tried device is published")


# ---------------------------------------------------------------- the file the test reads

def test_the_shipped_file_meets_the_rules_the_chart_will_enforce():
    """The oracle is the CSV. This does not run the script; it checks the file against the brief."""
    path = BENCH / NAME
    text = path.read_bytes()
    text.decode("utf-8")
    rows = rows_of(path)
    assert list(rows[0]) == COLUMNS
    assert rows
    assert shipped_problems(rows) == []
    assert len({group_key(row) for row in rows}) >= 1
    assert any(row["draft"] == OLD_DRAFT for row in rows)
    assert any(row["draft"] == "none" for row in rows)


def test_the_qwen4_gate_and_the_eight_charts_stay(bench):
    """What the script already prints and draws. The new file is not consulted yet, so this passes today."""
    result = run(bench)
    assert result.returncode == 0, result.stderr
    assert any(line.startswith("qwen4 gate: OK \u2014 ") for line in result.stdout.splitlines())
    names = {path.name for path in bench.glob("*.png")}
    stems = (
        "peak_throughput", "before_after", "weights_vs_vram", "cross_box",
        "device_split", "undervolt_vs_stock", "qwen4_variants", "qwen4_mtp",
    )
    for number, stem in enumerate(stems, 1):
        assert f"{number:02d}_{stem}.png" in names


def test_chart_08_stays_the_multi_token_panel(bench):
    result = run(bench)
    assert result.returncode == 0, result.stderr
    spec = _spec(bench, 8)
    assert "multi-token prediction" in _title_text(spec)


# ---------------------------------------------------------------- what the script refuses

@pytest.mark.parametrize("fault,text", [
    (lambda data: data.replace(b"model,", b"models,", 1), "the columns are not the documented ones"),
    (lambda data: data.replace(b"prompt,", b"prompt_name,", 1), "the columns are not the documented ones"),
    (lambda data: b",".join(reversed(data.splitlines()[0].split(b","))) + b"\n" + data.split(b"\n", 1)[1],
     "the columns are not the documented ones"),
    (lambda data: data.split(b"\n", 1)[0] + b"\n", "it has no rows"),
    (lambda data: data + b"one cell\n", "is ragged"),
    (lambda data: data.rstrip(b"\n") + b",one more\n", "is ragged"),
    (lambda data: data + b"\xff\n", "it cannot be read as a UTF-8 CSV"),
], ids=["renamed", "renamed prompt", "reordered", "empty", "short row", "long row", "bytes"])
def test_a_file_of_another_shape_is_refused(bench, fault, text):
    path = bench / NAME
    original = path.read_bytes()
    changed = fault(original)
    assert changed != original
    path.write_bytes(changed)
    if text == "is ragged":
        refused(bench, text, "row ")
    else:
        refused(bench, text)
    path.write_bytes(original)
    accepted(bench)


def test_a_missing_draft_file_is_unverifiable(bench):
    path = bench / NAME
    original = path.read_bytes()
    path.unlink()
    result = run(bench)
    assert (result.returncode, result.stderr) == (2, f"make_charts: {NAME} missing; images not refreshed\n")
    assert not list(bench.glob("*.png"))
    path.write_bytes(original)
    accepted(bench)


def test_an_unpublished_device_is_refused_and_another_published_place_passes(bench):
    bad = unpublished_device()

    def break_place(rows):
        rows[0]["device"] = bad

    path = bench / NAME
    original = path.read_bytes()
    edit(bench, break_place)
    refused(bench, "row 1", "is no published device")
    path.write_bytes(original)

    def move(rows):
        key, _ = first_group(rows)
        other = next(place for place in PLACES if place != (key[2], key[3]))
        for row in rows:
            if group_key(row) == key:
                row["box"], row["device"] = other

    edit(bench, move)
    accepted(bench)


def test_an_unknown_draft_is_refused_and_a_known_draft_passes(bench):
    def change(rows):
        rows[0]["draft"] = "eagle"

    check_refused(bench, change, "row 1", "unknown draft", "eagle")


def test_an_unknown_prompt_is_refused(bench):
    def change(rows):
        rows[0]["prompt"] = "chat"

    check_refused(bench, change, "row 1", "unknown prompt", "chat")


@pytest.mark.parametrize("field", NUMBER_FIELDS)
@pytest.mark.parametrize("value", ["", "0", "nan", "inf", "-1", "1e2", " 3", "8.95e1"],
                         ids=["blank", "zero", "nan", "inf", "negative", "scientific", "space", "exponent"])
def test_a_blank_or_unusable_number_is_refused(bench, field, value):
    def change(rows):
        rows[0][field] = value

    check_refused(bench, change, "row 1", field, "is no usable number")


def test_a_plain_positive_number_at_each_end_of_its_range_passes(bench):
    def change(rows):
        rows[0]["tok_per_sec"] = rows[0]["lowest"]
        rows[1]["tok_per_sec"] = rows[1]["highest"]
        rows[2]["n_runs"] = "4"

    edit(bench, change)
    accepted(bench)


def test_a_speed_outside_its_own_range_is_refused_and_equal_ends_pass(bench):
    path = bench / NAME
    original = path.read_bytes()

    def above(rows):
        rows[0]["tok_per_sec"] = str(Decimal(rows[0]["highest"]) + Decimal("1"))

    edit(bench, above)
    refused(bench, "row 1", "is outside its own range")
    path.write_bytes(original)

    def below(rows):
        lowered = Decimal(rows[0]["lowest"]) - Decimal("0.1")
        if lowered > 0:
            rows[0]["tok_per_sec"] = str(lowered)
        else:
            rows[0]["lowest"] = str(Decimal(rows[0]["tok_per_sec"]) + 1)
            rows[0]["highest"] = str(Decimal(rows[0]["tok_per_sec"]) + 2)

    edit(bench, below)
    refused(bench, "row 1", "is outside its own range")
    path.write_bytes(original)

    def equal(rows):
        rows[0]["lowest"] = rows[0]["highest"] = rows[0]["tok_per_sec"]

    edit(bench, equal)
    accepted(bench)


@pytest.mark.parametrize("value", ["mean", "Median", "median ", ""])
def test_a_statistic_that_is_not_median_is_refused(bench, value):
    def change(rows):
        rows[0]["statistic"] = value

    check_refused(bench, change, "row 1", "the statistic is not median")


@pytest.mark.parametrize("value", ["2026-12-28", "2026-12-28T00:00:00", "", "26-12-28 ", "2026-2-28 ", " 2026-12-28 "])
def test_a_condition_that_does_not_start_with_a_date_and_a_space_is_refused(bench, value):
    def change(rows):
        rows[0]["condition"] = value

    check_refused(bench, change, "row 1", "the condition does not start with a date")


@pytest.mark.parametrize("value", ["2026-12-28 ", "2026-12-28 vllm 0.32", "2026-12-28 llama-serverx b1", "2026-12-28 on llama-server b12997"])
def test_a_condition_that_names_no_known_program_after_the_date_is_refused(bench, value):
    def change(rows):
        rows[0]["condition"] = value

    check_refused(bench, change, "row 1", "the condition does not name a known program after the date")


@pytest.mark.parametrize("old, new", [("ollama 0.40.12", "llama-server b12997"), ("ollama 0.40.12", "ollama 0.40.13"),
                                      ("context 64000", "context 32768"), ("context 64000; ", ""),
                                      ("part of the model on the CPU, 14.1 of 19.9 GB on the card; ", "")])
def test_a_block_whose_rows_differ_in_program_or_in_the_part_on_the_cpu_is_refused(bench, old, new):
    def change(rows):
        row = next(row for row in rows if row["box"] == "box-a")
        assert old in row["condition"]
        row["condition"] = row["condition"].replace(old, new)

    edit(bench, change)
    result = run(bench)
    assert result.returncode == 1 and "'box-a', 'dgpu-a') mixes " in result.stderr, result.stderr


@pytest.mark.parametrize("old, new", [("part of the model on the CPU, ", ""), ("part of the model", "no part of the model"),
                                      (", 14.1 of 19.9 GB on the card", ""), ("14.1 of 19.9", "19.9 of 14.1"), ("14.1 of", "0.0 of"),
                                      ("GB on the card", "GB on the card at first"), ("; median", "; 2.0 GB of context; median")])
def test_a_condition_that_tells_the_part_on_the_card_in_other_words_is_refused(bench, old, new):
    number = next(i for i, row in enumerate(rows_of(bench / NAME), 1) if row["box"] == "box-a")

    def change(rows):
        assert rows[number - 1]["condition"].count(old) == 1
        rows[number - 1]["condition"] = rows[number - 1]["condition"].replace(old, new)

    check_refused(bench, change, f"row {number}:", "the condition does not say in the known words how much of the model was on the card")


def test_one_setting_has_one_amount_on_the_card(bench):
    def change(rows):
        row = next(row for row in rows if row["box"] == "box-a")
        row["condition"] = row["condition"].replace("14.1 of 19.9", "14.2 of 19.9")

    check_refused(bench, change, "'box-a', 'dgpu-a', 'none', None) has more than one amount on the card")


def two_run_row(rows):
    number, row = next((i, row) for i, row in enumerate(rows, 1) if row["box"] == "box-a" and row["n_runs"] == "2")
    return number, row, (Decimal(row["lowest"]) + Decimal(row["highest"])) / 2


@pytest.mark.parametrize("off", ["0.013", "-0.013", "lowest"])
def test_the_median_of_two_runs_is_their_middle(bench, off):
    def change(rows):
        _, row, middle = two_run_row(rows)
        row["tok_per_sec"] = row["lowest"] if off == "lowest" else str(middle + Decimal(off))

    check_refused(bench, change, f"row {two_run_row(rows_of(bench / NAME))[0]}:", "tok_per_sec is not the middle of its two runs")


@pytest.mark.parametrize("rounding", ["ROUND_UP", "ROUND_DOWN"])
def test_a_median_of_two_runs_may_be_rounded_either_way(bench, rounding):
    def change(rows):
        _, row, middle = two_run_row(rows)
        row["tok_per_sec"] = str(middle.quantize(Decimal("0.01"), rounding))

    edit(bench, change)
    accepted(bench)


def test_the_caption_gives_the_part_on_the_card_of_each_setting(drawn):
    parts = {}
    for row in drawn["rows"]:
        if row["box"] == "box-a":
            found = re.search(r"part of the model on the CPU, ([\d.]+ of [\d.]+ GB) on the card", row["condition"])
            parts.setdefault("no draft" if row["draft"] == "none" else row["draft"], set()).add(found[1])
    assert {len(p) for p in parts.values()} == {1} and set(parts) == {"no draft", "built-in MTP head"}
    want = "On the card: " + ", ".join(f"{name} {min(parts[name])}" for name in ("no draft", "built-in MTP head"))
    assert any(want + ". The rest was on the CPU." in text for text in _strings(_chart(drawn))), want


def test_the_title_of_each_block_names_card_program_and_a_part_on_the_cpu(drawn):
    titles = [block["title"]["text"] for block in _chart(drawn)["vconcat"]]
    assert titles == ["Qwen4-35B-A3B · UD-Q6_K · Box B · R9700 · llama-server", "qwen3.8:27b · Q4_K_M · Box B · R9700 · llama-server",
                      "qwen3.8:27b · Q4_K_M · Box A · one RTX 5060 Ti · ollama · part of the model on the CPU"]


@pytest.mark.parametrize("which", DRAFT_CELLS)
def test_a_draft_cell_on_a_run_without_a_draft_is_refused(bench, which):
    number = next(i for i, row in enumerate(rows_of(bench / NAME), 1) if row["draft"] == "none")

    def change(rows):
        rows[number - 1][which] = "1" if which != "same_text_as_no_draft" else "yes"

    check_refused(bench, change, f"row {number}", "draft cells belong to the runs with a draft")


@pytest.mark.parametrize("which", DRAFT_CELLS)
def test_a_blank_draft_cell_on_a_run_with_a_draft_is_refused(bench, which):
    number = next(i for i, row in enumerate(rows_of(bench / NAME), 1) if row["draft"] != "none")

    def change(rows):
        rows[number - 1][which] = ""

    check_refused(bench, change, f"row {number}", "draft cells belong to the runs with a draft")


def test_more_accepted_than_offered_is_refused_low_with_low_and_high_with_high(bench):
    path = bench / NAME
    original = path.read_bytes()

    def one(rows, accepted_cell, offered_cell):
        row = next(row for row in rows if row["draft"] == OLD_DRAFT)
        one.number = rows.index(row) + 1
        row["drafts_accepted"] = accepted_cell
        row["drafts_offered"] = offered_cell

    cases = (("209", "208"), ("15-20", "12-40"), ("10-30", "12-20"), ("many", "10"), ("2-1", "9"), ("1.5", "3"))
    for accepted_cell, offered_cell in cases:
        path.write_bytes(original)

        def change(rows, accepted_cell=accepted_cell, offered_cell=offered_cell):
            one(rows, accepted_cell, offered_cell)

        edit(bench, change)
        refused(bench, f"row {one.number}", f"{accepted_cell} accepted of {offered_cell}")
    path.write_bytes(original)

    def crossed(rows):
        """100 of 120 and 140 of 150: the high accepted is above the low offered, and that is still allowed."""
        row = next(row for row in rows if row["draft"] != "none")
        row["drafts_accepted"] = "100-140"
        row["drafts_offered"] = "120-150"

    edit(bench, crossed)
    accepted(bench)

    def equal_counts(rows):
        row = next(row for row in rows if row["draft"] != "none")
        row["drafts_accepted"] = "10"
        row["drafts_offered"] = "10"

    edit(bench, equal_counts)
    accepted(bench)


@pytest.mark.parametrize("value", ["maybe", "Yes", "y", "no ", "true"])
def test_same_text_that_is_neither_yes_nor_no_is_refused(bench, value):
    number = next(i for i, row in enumerate(rows_of(bench / NAME), 1) if row["draft"] != "none")

    def change(rows):
        rows[number - 1]["same_text_as_no_draft"] = value

    check_refused(bench, change, f"row {number}", "is neither yes nor no")


def test_a_repeated_row_is_refused(bench):
    number = len(rows_of(bench / NAME)) + 1

    def change(rows):
        rows.append(dict(rows[0]))

    check_refused(bench, change, f"row {number}", "repeats")


def test_draft_max_8_and_08_are_the_same_setting_and_8_and_9_are_not(bench):
    path = bench / NAME
    original = path.read_bytes()

    def collide(rows):
        _, group = first_group(rows)
        _, members = next((key, members) for key, members in settings_of(group) if key[0] != "none")
        for row in members:
            row["draft_max"] = "8"
        copies = [dict(row, draft_max="08") for row in members]
        rows.extend(copies)
        collide.number = len(rows) - len(copies) + 1

    edit(bench, collide)
    refused(bench, f"row {collide.number}", "repeats")
    path.write_bytes(original)

    def distinct(rows):
        _, group = first_group(rows)
        numeric = [(key, members) for key, members in settings_of(group) if key[0] != "none"]
        for (draft_max, members), value in zip(numeric[:2], ("8", "9")):
            for row in members:
                row["draft_max"] = value

    edit(bench, distinct)
    accepted(bench)


def test_a_leading_zero_on_draft_max_is_still_that_setting(bench):
    def change(rows):
        _, group = first_group(rows)
        _, members = next((key, members) for key, members in settings_of(group) if key[1] is not None)
        for row in members:
            row["draft_max"] = f"{int(row['draft_max']):02d}"

    edit(bench, change)
    accepted(bench)


def test_one_run_with_a_range_is_refused(bench):
    def change(rows):
        rows[0]["n_runs"] = "1"
        assert rows[0]["lowest"] != rows[0]["highest"]

    check_refused(bench, change, "row 1:", "one run has no range")


def test_a_setting_that_lacks_a_prompt_is_refused_and_dropping_it_everywhere_passes(bench):
    path = bench / NAME
    original = path.read_bytes()
    sample = rows_of(path)
    key, group = first_group(sample)
    prompt = prompts_of(group)[-1]
    old = next(setting for setting, _ in settings_of(group) if setting[0] == OLD_DRAFT)

    def only_the_old_file(rows):
        rows[:] = [
            row for row in rows
            if not (group_key(row) == key and (row["draft"], max_key(row["draft_max"])) == old and row["prompt"] == prompt)
        ]

    edit(bench, only_the_old_file)
    refused(bench, "lacks a prompt")
    path.write_bytes(original)

    def everywhere(rows):
        rows[:] = [row for row in rows if not (group_key(row) == key and row["prompt"] == prompt)]

    edit(bench, everywhere)
    accepted(bench)


def test_a_block_with_no_run_without_a_draft_is_refused(bench):
    def change(rows):
        key, _ = first_group(rows)
        rows[:] = [row for row in rows if not (group_key(row) == key and row["draft"] == "none")]

    check_refused(bench, change, "has no run without a draft")


def test_the_shipped_file_passes_though_the_blocks_do_not_share_prompts(bench):
    """Each block has its own prompts. The ordinary file is that case."""
    rows = rows_of(bench / NAME)
    sets = [frozenset(prompts_of(group)) for _, group in grouped(rows)]
    assert len(sets) >= 2 and len(set(sets)) >= 2
    accepted(bench)


def test_row_faults_are_reported_before_later_ones(bench):
    """One draft row carries every later fault too. The earliest fault in the brief's table is the one named."""
    path = bench / NAME
    original = path.read_bytes()
    sample = rows_of(path)
    number = next(i for i, row in enumerate(sample, 1) if row["draft"] != "none")
    index = number - 1
    faults = [
        ("is no published device", lambda row: row.__setitem__("device", unpublished_device())),
        ("unknown draft", lambda row: row.__setitem__("draft", "eagle")),
        ("unknown prompt", lambda row: row.__setitem__("prompt", "chat")),
        ("is no usable number", lambda row: row.__setitem__("tok_per_sec", "")),
        ("is outside its own range", lambda row: row.__setitem__("highest", "0.1")),
        ("the statistic is not median", lambda row: row.__setitem__("statistic", "mean")),
        ("the condition does not start with a date", lambda row: row.__setitem__("condition", "yesterday")),
        ("draft cells belong to the runs with a draft", lambda row: row.__setitem__("draft_max", "")),
        ("accepted of", lambda row: row.update(drafts_accepted="9", drafts_offered="1")),
        ("is neither yes nor no", lambda row: row.__setitem__("same_text_as_no_draft", "maybe")),
    ]
    for start, (text, _) in enumerate(faults):
        path.write_bytes(original)

        def change(rows, start=start):
            for _, apply in faults[start:]:
                apply(rows[index])

        edit(bench, change)
        result = refused(bench, f"row {number}", text)
        for later, _ in faults[start + 1:]:
            if later == text:
                continue
            assert later not in result.stderr, result.stderr


def test_a_row_fault_is_reported_before_a_repeat_and_the_all_row_faults_stay_in_order(bench):
    path = bench / NAME
    original = path.read_bytes()

    def place_and_repeat(rows):
        rows[0]["device"] = unpublished_device()
        rows.append(dict(rows[1]))

    edit(bench, place_and_repeat)
    result = refused(bench, "row 1", "is no published device")
    assert "repeats" not in result.stderr
    path.write_bytes(original)

    def repeat_and_gap(rows):
        key, group = first_group(rows)
        prompt = prompts_of(group)[-1]
        setting, _ = next((item, members) for item, members in settings_of(group) if item[0] != "none")
        rows[:] = [
            row for row in rows
            if not (group_key(row) == key and (row["draft"], max_key(row["draft_max"])) == setting and row["prompt"] == prompt)
        ]
        rows.append(dict(rows[0]))
        repeat_and_gap.number = len(rows)

    edit(bench, repeat_and_gap)
    result = refused(bench, f"row {repeat_and_gap.number}", "repeats")
    assert "lacks a prompt" not in result.stderr
    path.write_bytes(original)

    def gap_and_no_baseline(rows):
        key, group = first_group(rows)
        prompt = prompts_of(group)[-1]
        setting, _ = settings_of(group)[1]
        rows[:] = [
            row for row in rows
            if not (
                group_key(row) == key
                and (
                    (row["draft"], max_key(row["draft_max"])) == setting and row["prompt"] == prompt
                    or row["draft"] == "none"
                )
            )
        ]

    edit(bench, gap_and_no_baseline)
    result = refused(bench, "lacks a prompt")
    assert "has no run without a draft" not in result.stderr


# ---------------------------------------------------------------- what chart 09 draws

def _spec(bench, number):
    return json.loads((bench / f"spec{number}.json").read_text(encoding="utf-8"))


def _title_text(node):
    if not isinstance(node, dict):
        return ""
    title = node.get("title")
    if isinstance(title, str):
        return title
    if isinstance(title, dict):
        text = title.get("text", "")
        return " ".join(text) if isinstance(text, list) else (text or "")
    return ""


def _children(node, *keys):
    if not isinstance(node, dict):
        return []
    found = []
    for key in keys:
        value = node.get(key)
        if isinstance(value, list):
            found.extend(item for item in value if isinstance(item, dict))
        elif isinstance(value, dict):
            found.append(value)
    return found


def _horizontal(node):
    if not isinstance(node, dict):
        return None
    if isinstance(node.get("hconcat"), list):
        return node["hconcat"]
    if isinstance(node.get("concat"), list) and node.get("columns", 0) not in (0, 1):
        return node["concat"]
    return None


def _vertical(node):
    if not isinstance(node, dict):
        return None
    if isinstance(node.get("vconcat"), list):
        return node["vconcat"]
    if isinstance(node.get("concat"), list) and node.get("columns", 1) == 1:
        return node["concat"]
    return None


def _match_prompt(title, prompts):
    words = re.findall(r"[a-z0-9]+", (title or "").lower())
    hits = [prompt for prompt in prompts if prompt in words]
    return hits[0] if len(hits) == 1 else None


def _walk(node, data, encoding, visit_mark):
    if not isinstance(node, dict):
        return
    if isinstance(node.get("data"), dict) and "values" in node["data"]:
        data = node["data"]["values"]
    encoding = dict(encoding)
    encoding.update(node.get("encoding") or {})
    local = data
    unknown = []
    for step in node.get("transform") or []:
        if "filter" not in step:
            continue
        filtered, ok = _filter_rows(local, step["filter"])
        if ok:
            local = filtered
        else:
            unknown.append(step["filter"])
    mark = node.get("mark")
    kind = mark.get("type") if isinstance(mark, dict) else mark
    if kind in ("bar", "text") and local is not None:
        visit_mark(kind, mark if isinstance(mark, dict) else {}, encoding, local, unknown)
    for key in ("layer", "hconcat", "vconcat", "concat", "spec"):
        for child in _children(node, key):
            _walk(child, local, encoding, visit_mark)


def _filter_rows(rows, expr):
    """Only `datum.field == 'x'` and `!=`, joined by &&. Anything else is left unknown, and the rows stay."""
    if not isinstance(expr, str):
        return rows, False
    parts = re.split(r"\s*&&\s*", expr.strip())
    kept = []
    for row in rows:
        answer = True
        for part in parts:
            match = re.fullmatch(r"datum\.([A-Za-z_][A-Za-z0-9_]*)\s*(==|!=)\s*'([^']*)'", part.strip())
            if not match:
                return rows, False
            field, op, value = match.groups()
            got = "" if row.get(field) is None else str(row.get(field))
            same = got == value
            answer = answer and (same if op == "==" else not same)
        if answer:
            kept.append(row)
    return kept, True


def _visual(rows, encoding):
    """File order as the spec encodes it.

    An explicit sort list is that order. ``ascending`` / ``descending`` are the named orders. A missing
    sort and ``null`` are both None after the spec is parsed, so those stay in input order: panel 8 sets
    an explicit list, and ``sort: null`` is the other way to keep the file order. A wrong explicit list
    still fails.
    """
    if not isinstance(encoding, dict) or not rows:
        return list(rows or [])
    field = encoding.get("field")
    sort = encoding.get("sort")
    if isinstance(sort, list) and field:
        rank = {value: index for index, value in enumerate(sort)}
        return sorted(rows, key=lambda row: rank.get(row.get(field), len(rank)))
    if sort == "descending" and field:
        return sorted(rows, key=lambda row: str(row.get(field, "")), reverse=True)
    if sort == "ascending" and field:
        return sorted(rows, key=lambda row: str(row.get(field, "")))
    return list(rows)


def _prompt_rows(node, prompts):
    """Horizontal rows of charts whose titles are exactly these prompts, in this order."""
    found = []

    def visit(current):
        kids = _horizontal(current)
        if kids:
            matched = []
            for child in kids:
                name = _match_prompt(_title_text(child), prompts)
                if name:
                    matched.append((name, child))
            if [name for name, _ in matched] == list(prompts):
                found.append(matched)
        for child in _children(current, "layer", "hconcat", "vconcat", "concat", "spec"):
            visit(child)

    visit(node)
    return found


def _domain_of(node):
    found = []

    def visit(kind, mark, encoding, rows, unknown):
        if kind != "bar":
            return
        scale = (encoding.get("x") or {}).get("scale") or {}
        if "domain" in scale:
            found.append(scale["domain"])

    _walk(node, None, {}, visit)
    return found


def _font_sizes(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key.lower().endswith("fontsize") and isinstance(value, (int, float)) and not isinstance(value, bool):
                yield value
            else:
                yield from _font_sizes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _font_sizes(value)


def _strings(node):
    if isinstance(node, str):
        yield node
    elif isinstance(node, dict):
        for value in node.values():
            yield from _strings(value)
    elif isinstance(node, list):
        for value in node:
            yield from _strings(value)


def _content_width(node):
    if not isinstance(node, dict):
        return 0
    horizontal = _horizontal(node)
    if horizontal:
        gap = node.get("spacing", 10)
        return sum(_content_width(child) for child in horizontal) + gap * (len(horizontal) - 1)
    vertical = _vertical(node)
    if vertical:
        return max((_content_width(child) for child in vertical), default=0)
    if isinstance(node.get("width"), (int, float)):
        return node["width"]
    if isinstance(node.get("layer"), list):
        return max((_content_width(child) for child in node["layer"]), default=0)
    if isinstance(node.get("spec"), dict):
        return _content_width(node["spec"])
    return 0


def _rendered_width(spec):
    padding = (spec.get("config") or {}).get("padding", 0)
    if isinstance(padding, dict):
        extra = padding.get("left", 0) + padding.get("right", 0)
    elif isinstance(padding, (int, float)):
        extra = padding * 2
    else:
        extra = 0
    return _content_width(spec) + extra


def _axis_top(values, step=50):
    top = max(values)
    hi = max(int(math.ceil(top / step) * step), step)
    if hi - top < step * 0.05:
        hi += step
    return hi


def _acceptable_top(speeds):
    """tps_axis of these speeds, step 50. A headroom factor up to 1.25 is the room panel 8 leaves for the end label."""
    tops = set()
    for percent in range(100, 126):
        factor = percent / 100
        tops.add(_axis_top([speed * factor for speed in speeds]))
    return tops


def _blocks(spec, rows):
    groups = grouped(rows)
    found = []

    def visit(node):
        kids = _vertical(node)
        if kids and len(kids) == len(groups):
            titles = [_title_text(child) for child in kids]
            if all(_block_title(title, key) for title, (key, _) in zip(titles, groups)):
                found.append(kids)
        for child in _children(node, "layer", "hconcat", "vconcat", "concat", "spec"):
            visit(child)

    visit(spec)
    assert found, "no stacked block for each model, quant and device"
    assert len(found) == 1, "more than one way to read the blocks"
    return list(zip(groups, found[0]))


def _block_title(title, key):
    model, quant, box, device = key
    return model in title and quant in title and PLACES[(box, device)] in title


def _kinds_drawn(rows):
    found = []
    for row in rows:
        kind = KIND[row["draft"]]
        if kind not in found:
            found.append(kind)
    return [kind for kind in LEGEND if kind in found]


def _color_scales(node):
    if isinstance(node, dict):
        encoding = node.get("encoding")
        if isinstance(encoding, dict) and isinstance(encoding.get("color"), dict):
            color = encoding["color"]
            scale = color.get("scale") or {}
            if isinstance(scale.get("domain"), list) and isinstance(scale.get("range"), list):
                yield scale["domain"], scale["range"], color.get("legend", "shown")
        for value in node.values():
            yield from _color_scales(value)
    elif isinstance(node, list):
        for value in node:
            yield from _color_scales(value)


def _bars(node):
    """Bars of one prompt chart, in visual order, with the label drawn at the end of each bar."""
    collected = []

    def visit(kind, mark, encoding, rows, unknown):
        if kind != "bar":
            return
        ordered = _visual(rows, encoding.get("y") or {})
        field = (encoding.get("x") or {}).get("field")
        color = (encoding.get("color") or {}).get("field")
        collected.append({
            "rows": ordered,
            "field": field,
            "color": color,
            "domain": ((encoding.get("x") or {}).get("scale") or {}).get("domain"),
            "unknown": unknown,
        })

    _walk(node, None, {}, visit)
    assert collected, "a prompt chart has no bar"
    bar = collected[0]
    labels = _text_columns(node)
    sequence = []
    for index, row in enumerate(bar["rows"]):
        speed = row.get(bar["field"]) if bar["field"] else None
        kind = row.get(bar["color"]) if bar["color"] else None
        label = None
        for column in labels:
            values = column["values"]
            if len(values) == len(bar["rows"]):
                candidate = values[index]
                if speed is not None and candidate == rounded(speed, 1):
                    label = candidate
        sequence.append({"tps": speed, "kind": kind, "label": label, "row": row})
    return sequence, bar["domain"]


def _text_columns(node):
    grouped_marks = {}

    def visit(kind, mark, encoding, rows, unknown):
        if kind != "text":
            return
        field = (encoding.get("text") or {}).get("field")
        if not field:
            return
        ordered = _visual(rows, encoding.get("y") or {})
        bucket = grouped_marks.setdefault(id(rows), {"rows": ordered, "columns": []})
        bucket["columns"].append({
            "values": ["" if row.get(field) is None else str(row.get(field)) for row in ordered],
            "bold": mark.get("fontWeight") in ("bold", 700),
            "dy": mark.get("dy"),
            "size": mark.get("fontSize"),
            "color": (mark.get("color") or "").lower(),
        })

    _walk(node, None, {}, visit)
    return [column for bucket in grouped_marks.values() for column in bucket["columns"]]


def _label_pair(block, expected_drafts, expected_details):
    """The one left-hand label column: draft names in bold, detail underneath, once."""
    matches = []
    grouped_marks = {}

    def visit(kind, mark, encoding, rows, unknown):
        if kind != "text":
            return
        field = (encoding.get("text") or {}).get("field")
        if not field:
            return
        ordered = _visual(rows, encoding.get("y") or {})
        bucket = grouped_marks.setdefault(id(rows), [])
        bucket.append({
            "values": ["" if row.get(field) is None else str(row.get(field)) for row in ordered],
            "bold": mark.get("fontWeight") in ("bold", 700),
            "dy": mark.get("dy"),
            "size": mark.get("fontSize"),
            "color": (mark.get("color") or "").lower(),
        })

    _walk(block, None, {}, visit)
    for columns in grouped_marks.values():
        bold = [column for column in columns if column["bold"] and column["values"] == expected_drafts]
        plain = [column for column in columns if not column["bold"] and column["values"] in expected_details]
        if bold and plain:
            matches.append((bold[0], plain[0]))
    return matches


def _expected_labels(rows_of_group):
    drafts, details = [], []
    for (draft, draft_max), members in settings_of(rows_of_group):
        drafts.append("no draft" if draft == "none" else draft)
        runs = [int(Decimal(row["n_runs"])) for row in members]
        details.append(detail_texts(draft, "" if draft_max is None else draft_max, runs))
    return drafts, details


def _load(bench):
    result = run(bench)
    assert result.returncode == 0, result.stderr
    specs = {}
    for path in (bench).glob("spec*.json"):
        specs[int(path.stem.removeprefix("spec"))] = __import__("json").loads(path.read_text(encoding="utf-8"))
    scales = {int(path.stem.removeprefix("scale")): path.read_text(encoding="utf-8").strip()
              for path in bench.glob("scale*.txt")}
    return result, specs, scales


def test_the_walker_reads_the_prompt_charts_of_panel_8(bench):
    """The same walk is used for chart 09. On the chart that exists today it finds the two prompts and one scale."""
    result = run(bench)
    assert result.returncode == 0, result.stderr
    spec = _spec(bench, 8)
    found = _prompt_rows(spec, ("code", "prose"))
    assert found, "panel 8's code and prose charts were not found by the walk"
    domains = [_domain_of(chart) for _, chart in found[0]]
    assert domains[0] and domains[1]
    assert float(domains[0][0][0]) == 0
    assert domains[0][0] == domains[1][0]
    width = _rendered_width(spec)
    assert 820 <= width <= 980, width


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    copy = tmp_path_factory.mktemp("draft-charts") / "bench"
    copy.mkdir()
    for path in BENCH.iterdir():
        if path.suffix in (".csv", ".jsonl", ".py"):
            shutil.copy(path, copy / path.name)
    (copy / "vl_convert.py").write_text(STAND_IN, encoding="utf-8")
    result = run(copy)
    specs, scales = {}, {}
    if result.returncode == 0:
        for path in copy.glob("spec*.json"):
            specs[int(path.stem.removeprefix("spec"))] = json.loads(path.read_text(encoding="utf-8"))
        for path in copy.glob("scale*.txt"):
            scales[int(path.stem.removeprefix("scale"))] = path.read_text(encoding="utf-8").strip()
    return {"bench": copy, "result": result, "specs": specs, "scales": scales,
            "rows": rows_of(BENCH / NAME)}


def _chart(drawn):
    assert drawn["result"].returncode == 0, drawn["result"].stderr
    assert set(drawn["specs"]) == set(range(1, 12)), sorted(drawn["specs"])
    spec = drawn["specs"][9]
    assert _title_text(spec) == TITLE
    assert (drawn["bench"] / "09_draft_models.png").is_file()
    assert float(drawn["scales"][9]) == 2
    return spec


def test_chart_09_is_the_ninth_image(drawn):
    spec = _chart(drawn)
    assert spec.get("background", "").lower() == BG.lower()
    assert (spec.get("config") or {}).get("font") == "DejaVu Sans"
    title = spec["title"]
    assert isinstance(title, dict), "the title is a text object, as on panel 8"
    assert title.get("fontSize") == 18
    assert title.get("subtitleFontSize") == 11.5
    assert str(title.get("color", "")).lower() == FG.lower()
    assert str(title.get("subtitleColor", "")).lower() == MUTED.lower()
    width = _rendered_width(spec)
    assert 780 <= width <= 1020, width
    sizes = list(_font_sizes(spec))
    assert sizes, "no text size in the specification"
    assert min(sizes) >= 11
    assert set(sizes) <= SIZES


def test_the_subtitle_says_what_the_figure_is(drawn):
    spec = _chart(drawn)
    subtitle = spec["title"].get("subtitle")
    assert isinstance(subtitle, list) and 2 <= len(subtitle) <= 4, subtitle
    assert all(isinstance(line, str) and "\n" not in line and line.strip() for line in subtitle)
    panel8 = drawn["specs"][8]["title"]["subtitle"]
    low, high = min(map(len, panel8)), max(map(len, panel8))
    for line in subtitle:
        assert low * 0.5 <= len(line) <= high * 1.5, (len(line), low, high)
    said = " ".join(subtitle)
    assert "temperature 0" in said.lower()
    assert "one request at a time" in said
    assert re.search(r"\bmedian\b", said) and re.search(r"\bruns?\b", said)
    assert re.search(r"chang\w*.{0,40}text|text.{0,40}chang\w*|differ\w*.{0,40}text", said)
    assert "I have not measured" in said and "quality" in said
    assert "not to be compared" in said or "Compare bars within each block" in said
    assert "model" in said and "prompt" in said
    assert OLD_DRAFT in said or "2026-12-04" in said
    assert "CSV" in said
    assert re.search(r"replaced", said)
    assert re.search(r"\bI\b", said)
    # Public words are the figure's own text. A cell copied from the CSV is evidence, not the caption.
    cells = {value for row in drawn["rows"] for value in row.values()}
    for text in _strings(spec):
        if text in cells:
            continue
        assert "load" "-bearing" not in text.lower()
        assert re.search(r"\b[Ww]e\b", text) is None, text


def test_blocks_have_their_own_prompts_and_one_scale_from_zero(drawn):
    spec = _chart(drawn)
    rows = drawn["rows"]
    for (key, group), block in _blocks(spec, rows):
        prompts = prompts_of(group)
        found = _prompt_rows(block, prompts)
        assert len(found) == 1, (key, [ [name for name, _ in row] for row in found ])
        domains = []
        for prompt, chart in found[0]:
            bars, domain = _bars(chart)
            assert domain and float(domain[0]) == 0, (prompt, domain)
            domains.append(tuple(float(end) for end in domain))
            expected = [row for row in group if row["prompt"] == prompt]
            assert len(bars) == len(expected)
            for bar, row in zip(bars, expected):
                assert float(bar["tps"]) == pytest.approx(float(row["tok_per_sec"]))
                assert bar["kind"] == KIND[row["draft"]]
                assert bar["label"] == rounded(row["tok_per_sec"], 1)
        assert len(set(domains)) == 1, domains
        speeds = [float(row["tok_per_sec"]) for row in group]
        # Room for the value behind the longest bar, and no axis that is mostly empty.
        assert max(speeds) * 1.1 <= domains[0][1] <= max(speeds) * 1.5, (domains[0], max(speeds))
        block_title = block.get("title")
        if isinstance(block_title, dict) and "fontSize" in block_title:
            assert block_title["fontSize"] in (14, 18)
        chart_title = found[0][0][1].get("title")
        if isinstance(chart_title, dict) and "fontSize" in chart_title:
            assert chart_title["fontSize"] == 14


def test_row_labels_are_on_the_left_once(drawn):
    spec = _chart(drawn)
    for (key, group), block in _blocks(spec, drawn["rows"]):
        drafts, detail_choices = _expected_labels(group)
        matches = _label_pair(block, drafts, _detail_product(detail_choices))
        assert len(matches) == 1, (key, len(matches), drafts)
        bold, plain = matches[0]
        assert bold["size"] == 13
        assert plain["size"] == 11
        assert bold["color"] == FG.lower()
        assert plain["color"] == MUTED.lower()
        if isinstance(bold["dy"], (int, float)) and isinstance(plain["dy"], (int, float)):
            assert plain["dy"] > bold["dy"]
        for draft in dict.fromkeys(drafts):
            assert bold["values"].count(draft) == drafts.count(draft)


def _detail_product(choices):
    """Every combination of one allowed detail string per row, so the column can be matched as a whole."""
    product = [()]
    for options in choices:
        product = [(*prefix, option) for prefix in product for option in options]
    return [list(item) for item in product]


def test_every_row_of_the_file_is_one_bar(drawn):
    """Also the rows of the file that the publisher has replaced."""
    rows = drawn["rows"]
    bars_drawn = []
    for (key, group), block in _blocks(_chart(drawn), rows):
        order = [setting for setting, _ in settings_of(group)]
        found = _prompt_rows(block, prompts_of(group))
        assert len(found) == 1
        for prompt, chart in found[0]:
            bars, _ = _bars(chart)
            bars_drawn.extend((key, *order[bar["row"]["setting"]], prompt, bar["label"], bar["kind"],
                               f"{float(bar['tps']):.4f}") for bar in bars)
    expected = [(group_key(row), row["draft"], max_key(row["draft_max"]), row["prompt"], rounded(row["tok_per_sec"], 1),
                 KIND[row["draft"]], f"{float(row['tok_per_sec']):.4f}") for row in rows]
    assert sorted(map(str, bars_drawn)) == sorted(map(str, expected))
    assert any(row["draft"] == OLD_DRAFT for row in rows)


def test_one_legend_names_the_kinds_and_keeps_the_two_mtp_colours(drawn):
    spec = _chart(drawn)
    kinds = _kinds_drawn(drawn["rows"])
    scales = [(domain, [str(color).lower() for color in colors], legend)
              for domain, colors, legend in _color_scales(spec)]
    enabled = [item for item in scales if item[2] is not None]
    # Every small chart names the same scale; Vega-Lite merges equal ones into one legend unless a spec asks for its own.
    assert enabled and all(item == enabled[0] for item in enabled), enabled
    assert "independent" not in json.dumps(spec)
    domain, colors, _ = enabled[0]
    assert list(domain) == list(kinds)
    assert colors[domain.index("no draft")] == MTP_OFF.lower()
    assert colors[domain.index("built-in MTP head")] == MTP_ON.lower()
    assert len(set(colors)) == len(colors) == len(kinds)
    for color in colors:
        assert color != BG.lower()
        assert _contrast(color, BG) >= 3
    for index, left in enumerate(colors):
        for right in colors[index + 1:]:
            assert _cvd_distance(left, right) >= 80, (left, right, _cvd_distance(left, right))
    legend = enabled[0][2]
    if isinstance(legend, dict) and "labelFontSize" in legend:
        assert legend["labelFontSize"] >= 11


def _channel(hex_color):
    hex_color = hex_color.removeprefix("#")
    return tuple(int(hex_color[i:i + 2], 16) for i in (0, 2, 4))


def _linear(channel):
    value = channel / 255
    return value / 12.92 if value <= 0.04045 else ((value + 0.055) / 1.055) ** 2.4


def _contrast(left, right):
    def luminance(hex_color):
        red, green, blue = (_linear(channel) for channel in _channel(hex_color))
        return 0.2126 * red + 0.7152 * green + 0.0722 * blue

    light, dark = sorted((luminance(left), luminance(right)))
    return (dark + 0.05) / (light + 0.05)


# Linear-RGB approximation of the common red-green deficiencies, used only to reject pairs that collapse.
_DEUTERANOPIA = ((0.367, 0.861, -0.228), (0.280, 0.673, 0.047), (-0.012, 0.043, 0.969))
_PROTANOPIA = ((0.152, 1.053, -0.205), (0.115, 0.786, 0.099), (-0.004, -0.048, 1.052))


def _simulate(hex_color, matrix):
    red, green, blue = (_linear(channel) for channel in _channel(hex_color))
    out = []
    for row in matrix:
        value = max(0, min(1, row[0] * red + row[1] * green + row[2] * blue))
        out.append(int(round((12.92 * value if value <= 0.0031308 else 1.055 * value ** (1 / 2.4) - 0.055) * 255)))
    return out


def _cvd_distance(left, right):
    distances = []
    for matrix in (_DEUTERANOPIA, _PROTANOPIA):
        a, b = _simulate(left, matrix), _simulate(right, matrix)
        distances.append(sum((x - y) ** 2 for x, y in zip(a, b)) ** 0.5)
    return min(distances)


def test_a_half_rounds_up_like_the_other_qwen4_labels(bench):
    def change(rows):
        row = rows[0]
        row["tok_per_sec"] = "1000.25"
        row["lowest"] = "1"
        row["highest"] = "1000.25"

    edit(bench, change)
    result = run(bench)
    assert result.returncode == 0, result.stderr
    spec = _spec(bench, 9)
    assert rounded("1000.25", 1) in set(_strings(spec))
    assert "1000.2" not in set(_strings(spec))
    assert format(float("1000.25"), ".1f") != rounded("1000.25", 1)


def test_differing_sample_sizes_print_the_lowest_and_the_highest(bench):
    def change(rows):
        _, group = first_group(rows)
        _, members = next((key, members) for key, members in settings_of(group) if key[0] != "none")
        members[0]["n_runs"] = "4"
        members[-1]["n_runs"] = "9"
        change.texts = detail_texts(members[0]["draft"], members[0]["draft_max"], [4, 9, *(
            int(row["n_runs"]) for row in members[1:-1])])

    edit(bench, change)
    result = run(bench)
    assert result.returncode == 0, result.stderr
    spec = _spec(bench, 9)
    present = set(_strings(spec))
    assert any(text in present for text in change.texts), change.texts


def test_a_zero_padded_draft_max_is_labelled_as_the_number(bench):
    def change(rows):
        _, group = first_group(rows)
        (draft, draft_max), members = next((key, members) for key, members in settings_of(group) if key[1] is not None)
        padded = f"{draft_max:02d}"
        for row in members:
            row["draft_max"] = padded
        change.shown = f"up to {draft_max} drafted tokens"
        change.hidden = f"up to {padded} drafted tokens"

    edit(bench, change)
    result = run(bench)
    assert result.returncode == 0, result.stderr
    present = set(_strings(_spec(bench, 9)))
    assert any(change.shown in text for text in present)
    assert all(change.hidden not in text for text in present)


def test_bar_labels_use_the_rounded_cell_and_not_a_float_format(drawn):
    spec = _chart(drawn)
    present = set(_strings(spec))
    for row in drawn["rows"]:
        label = rounded(row["tok_per_sec"], 1)
        assert label in present
        other = format(float(row["tok_per_sec"]), ".1f")
        if other != label:
            assert other not in present
