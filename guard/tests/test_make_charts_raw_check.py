"""bench/make_charts.py must refuse a published speed that its raw records do not round to.

The check used to accept a 0.5 % difference, which is wider than the published rounding in every
shipped row, and to skip a row whose counts or durations were missing. Each test runs the real
script on a copy of the shipped data. Rendering is not under test and its package is not a
dependency of this suite, so a stand-in replaces it.
"""
import csv
from datetime import datetime
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys

import pytest

BENCH = Path(__file__).resolve().parents[2] / "bench"
RATES = {"gen_tok_per_sec": ("eval_count", "eval_duration", "gen_toks_per_s"),
         "prompt_tok_per_sec": ("prompt_eval_count", "prompt_eval_duration", "prompt_toks_per_s")}
STAND_IN = "def vegalite_to_png(spec, scale=1):\n    return bytes(8) + (13).to_bytes(4, 'big') + bytes(40)\n"


def _label(row):
    return row["notes"].split("label=")[1].split(";")[0].strip()


with open(BENCH / "power_undervolt.csv", newline="", encoding="utf-8") as _fh:
    LABELS = [_label(_row) for _row in csv.DictReader(_fh)]
FIRST = LABELS[0]


@pytest.fixture
def bench(tmp_path):
    copy = tmp_path / "bench"
    copy.mkdir()
    for path in BENCH.iterdir():
        if path.suffix in (".csv", ".jsonl", ".py"):
            shutil.copy(path, copy / path.name)
    (copy / "vl_convert.py").write_text(STAND_IN, encoding="utf-8")
    return copy


def _run(bench, zone=None):
    return subprocess.run([sys.executable, str(bench / "make_charts.py")], capture_output=True,
                          text=True, encoding="utf-8", timeout=120,
                          env=dict(os.environ, **({"TZ": zone} if zone else {})))


def _edit_row(bench, label, change):
    path = bench / "power_undervolt.csv"
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        rows, names = list(reader), reader.fieldnames
    chosen = [row for row in rows if _label(row) == label]
    assert len(chosen) == 1
    change(chosen[0])
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, names)
        writer.writeheader()
        writer.writerows(rows)
    return chosen[0]


def _edit_runs(bench, row, change, only=None):
    """Apply CHANGE to the measured runs of ROW, or to the one at position ONLY."""
    path = bench / row["notes"].split(";")[0].strip()
    records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]
    runs = [r for r in records if r["label"] == _label(row) and not r["warmup"]]
    assert len(runs) == int(row["n"])
    for run in runs if only is None else [runs[only]]:
        change(run)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def _publish(column, text):
    def change(row):
        if row["tok_source"] + "_tok_per_sec" == column:
            row["tok_per_sec"] = text
        row[column] = text
    return change


def _refused(result, *parts):
    assert result.returncode == 1, result.stdout + result.stderr
    assert "Traceback" not in result.stderr, result.stderr
    assert result.stderr.startswith("make_charts: power CSV invalid: "), result.stderr
    for part in parts:
        assert part in result.stderr, result.stderr


def test_every_shipped_row_passes(bench):
    result = _run(bench)
    assert result.returncode == 0, result.stderr
    assert "raw cross-check: OK" in result.stdout
    assert f" {len(LABELS)} summaries re-derived" in result.stdout
    assert len(list(bench.glob("*.png"))) == 10


@pytest.mark.parametrize("step", [1, -1])
@pytest.mark.parametrize("column", sorted(RATES))
@pytest.mark.parametrize("label", LABELS)
def test_a_last_digit_off_by_one_fails(bench, label, column, step):
    """The rate field of the runs is edited to agree, so only the counts and durations disagree."""
    count, duration, rate = RATES[column]

    def change(row):
        old = row[column]
        places = len(old.partition(".")[2])
        _publish(column, f"{float(old) + step * 10 ** -places:.{places}f}")(row)
        assert row[column] != old

    row = _edit_row(bench, label, change)
    _edit_runs(bench, row, lambda run: run.update({rate: float(row[column])}))
    _refused(_run(bench), f"{label}: published {column}={float(row[column])} but {count}/{duration} give ")
    assert not list(bench.glob("*.png")), "a chart was written after the refusal"


EDGE = {  # published cell, tokens, nanoseconds: exactly 106.35 twice, and 2113.5, tokens a second
    "one-decimal": ("106.4", 2127, 20_000_000_000),
    "half-below": ("106.3", 2127, 20_000_000_000),
    "whole-number": ("2114", 4227, 2_000_000_000),
}


@pytest.mark.parametrize("case", sorted(EDGE))
def test_a_value_exactly_on_the_rounding_edge_passes(bench, case):
    text, tokens, nanoseconds = EDGE[case]
    row = _edit_row(bench, FIRST, _publish("gen_tok_per_sec", text))
    _edit_runs(bench, row, lambda run: run.update(
        eval_count=tokens, eval_duration=nanoseconds, gen_toks_per_s=tokens / (nanoseconds / 1e9)))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


def test_a_value_just_past_the_rounding_edge_fails(bench):
    # 2127 tokens in 20.0000002 s is 106.349999 a second, which rounds to 106.3.
    row = _edit_row(bench, FIRST, _publish("gen_tok_per_sec", "106.4"))
    _edit_runs(bench, row, lambda run: run.update(
        eval_count=2127, eval_duration=20_000_000_200, gen_toks_per_s=106.4))
    _refused(_run(bench), f"{FIRST}: published gen_tok_per_sec=106.4 but eval_count/eval_duration give")


@pytest.mark.parametrize("column", sorted(RATES))
@pytest.mark.parametrize("label", [LABELS[0], LABELS[2]])      # one row plots gen, one prompt
def test_a_stored_rate_that_disagrees_with_the_cell_fails(bench, label, column):
    """The counts and durations agree with the cell; only the rate the runs state does not."""
    rate = RATES[column][2]
    row = _edit_row(bench, label, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update({rate: run[rate] * 1.01}))
    _refused(_run(bench), f"{label}: published {column}={float(row[column])} but the raw median is ")


def _all_runs(bench, row, tokens, nanoseconds, stored=None):
    """Give every run of ROW this speed in the fields its plotted cell comes from."""
    count, duration, rate = RATES[row["tok_source"] + "_tok_per_sec"]
    _edit_runs(bench, row, lambda run: run.update({
        count: tokens, duration: nanoseconds,
        rate: tokens / (nanoseconds / 1e9) if stored is None else stored}))


def _cells(bench, label, source, plotted):
    """Publish SOURCE in the column the row plots, and PLOTTED in tok_per_sec."""
    return _edit_row(bench, label, lambda row: row.update({row["tok_source"] + "_tok_per_sec": source,
                                                          "tok_per_sec": plotted}))


def test_a_rate_that_is_not_finite_rounds_to_nothing(bench):
    # Each number is finite and positive; 1e308 tokens in a nanosecond is not a finite rate.
    row = _edit_row(bench, FIRST, lambda row: None)
    _all_runs(bench, row, 1e308, 1, stored=106.4)
    _refused(_run(bench), f"{FIRST}: published gen_tok_per_sec=106.4 but eval_count/eval_duration give inf")


PLOTTED = {"gen": LABELS[0], "prompt": LABELS[2]}
FROM_COUNTS = {"gen": "eval_count/eval_duration", "prompt": "prompt_eval_count/prompt_eval_duration"}


@pytest.mark.parametrize("kind", sorted(PLOTTED))
@pytest.mark.parametrize("source,plotted", [("106.35", "106.4"), ("106.4", "106.35"), ("106.35", "106"),
                                            ("106.35", "106.350")])
def test_the_plotted_cell_and_its_source_column_each_have_their_own_precision(bench, kind, source, plotted):
    row = _cells(bench, PLOTTED[kind], source, plotted)
    assert row["tok_source"] == kind
    _all_runs(bench, row, 2127, 20_000_000_000)
    result = _run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("kind", sorted(PLOTTED))
@pytest.mark.parametrize("plotted", ["106.36", "106.34", "106.5", "106.2", "107"])
def test_a_wrong_last_digit_in_the_plotted_cell_fails(bench, kind, plotted):
    row = _cells(bench, PLOTTED[kind], "106.35", plotted)
    _all_runs(bench, row, 2127, 20_000_000_000)
    _refused(_run(bench), f"{PLOTTED[kind]}: published tok_per_sec={float(plotted)} but "
                          f"{FROM_COUNTS[kind]} give 106.350")


@pytest.mark.parametrize("kind", sorted(PLOTTED))
def test_a_plotted_cell_that_only_repeats_its_source_column_fails(bench, kind):
    # 106.41 a second: 106.4 is honest at one decimal, 106.40 claims a second decimal and is wrong.
    row = _cells(bench, PLOTTED[kind], "106.4", "106.40")
    _all_runs(bench, row, 10641, 100_000_000_000)
    _refused(_run(bench), f"{PLOTTED[kind]}: published tok_per_sec=106.4 but {FROM_COUNTS[kind]} give 106.410")


@pytest.mark.parametrize("kind", sorted(PLOTTED))
def test_the_plotted_cell_has_to_round_from_the_stored_rates_too(bench, kind):
    row = _cells(bench, PLOTTED[kind], "106.4", "106.35")
    _all_runs(bench, row, 2127, 20_000_000_000, stored=106.41)
    _refused(_run(bench), f"{PLOTTED[kind]}: published tok_per_sec=106.35 but the raw median is 106.410")


def test_an_exponent_cannot_make_a_plotted_cell_coarse(bench):
    row = _cells(bench, FIRST, "106.35", "10641e-2")
    _all_runs(bench, row, 2127, 20_000_000_000)
    _refused(_run(bench), "tok_per_sec='10641e-2' is not plain digits with at most one point: ")


# Every column whose cell goes through _published_tolerance.
ROUNDED = ["tok_per_sec", "prompt_tok_per_sec", "gen_tok_per_sec", "watts_med", "watts_max",
           "sclk_med_mhz", "sclk_min_mhz"]
# The first five leave the number of the cell as it is, so only the spelling can be refused.
SPELLINGS = {"exponent": "{}e0", "sign": "+{}", "underscore": "0_{}", "zeros-in-the-exponent": "{}E+00",
             "other-digits": "\uff10{}", "nan": "nan", "infinity": "inf", "negative": "-{}", "empty": "",
             "point-without-digits": "5.", "two-points": "1.2.3", "no-digit-before-the-point": ".5"}


def test_the_columns_are_the_callers_of_the_tolerance():
    script = (BENCH / "make_charts.py").read_text(encoding="utf-8")
    direct = set(re.findall(r"_published_tolerance\(text\['(\w+)'\]\)", script))
    assert direct | {"tok_per_sec", *RATES} == set(ROUNDED)
    assert len(re.findall(r"_published_tolerance\(", script)) == len(direct) + 2   # its def and _rounds_to
    assert len(re.findall(r"_rounds_to\(", script)) == 3                           # its def and both medians


@pytest.mark.parametrize("spelling", sorted(SPELLINGS))
@pytest.mark.parametrize("column", ROUNDED)
def test_a_cell_that_is_not_plain_digits_is_an_error(bench, column, spelling):
    row = _edit_row(bench, FIRST, lambda row: row.update({column: SPELLINGS[spelling].format(row[column])}))
    key = tuple(row[name] for name in ("date", "box", "device", "model", "metric", "condition"))
    _refused(_run(bench), f": {column}={row[column]!r} is not plain digits with at most one point: {key}; ")


@pytest.mark.parametrize("column", ROUNDED)
def test_blanks_around_a_cell_are_accepted(bench, column):
    _edit_row(bench, FIRST, lambda row: row.update({column: f" {row[column]}\t"}))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


REQUIRED = ["model", "t_start", "t_end", "temp_max", *[name for names in RATES.values() for name in names]]


@pytest.mark.parametrize("how", ["absent", "null"])
@pytest.mark.parametrize("field", REQUIRED)
def test_a_missing_field_is_an_error_that_names_the_row_and_the_field(bench, field, how):
    row = _edit_row(bench, FIRST, lambda row: None)
    change = (lambda run: run.pop(field)) if how == "absent" else (lambda run: run.update({field: None}))
    _edit_runs(bench, row, change, only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has no {field}, ")


@pytest.mark.parametrize("value", [0, -5, "256", True, float("nan"), float("inf"), 10 ** 400],
                         ids=["zero", "negative", "text", "true", "nan", "infinity", "larger-than-a-float"])
@pytest.mark.parametrize("field", REQUIRED[4:])
def test_a_field_that_is_not_a_positive_number_is_an_error(bench, field, value):
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update({field: value}), only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has {field}={value!r}, ")


def test_the_limit_is_the_first_number_that_no_float_holds(bench):
    """Not the largest float: Python rounds the whole numbers just above it down to it."""
    ends = 2 ** 1024 - 2 ** 970
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update(prompt_eval_count=ends), only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has prompt_eval_count={ends}, ")
    _edit_runs(bench, row, lambda run: run.update(prompt_eval_count=ends - 1), only=2)
    result = _run(bench)
    assert result.returncode == 0, result.stderr


def test_a_count_with_more_digits_than_python_reads_is_an_error(bench):
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update(eval_count="HERE"), only=2)
    path = bench / "boxa_v2.jsonl"
    text = path.read_text(encoding="utf-8")
    line = 1 + text[:text.index('"HERE"')].count("\n")
    path.write_text(text.replace('"HERE"', "9" * 5000), encoding="utf-8")
    _refused(_run(bench), f"{FIRST}: line {line} of boxa_v2.jsonl cannot be read; ")


BROKEN_ROWS = {
    "a-byte-that-is-not-utf-8-in-a-text": lambda row: row.replace(b'"label": "', b'"label": "\xff', 1),
    "a-byte-that-is-not-utf-8-after-the-row": lambda row: row + b"\xe2\x82",
    "cut-off-inside": lambda row: row[:len(row) // 2],
    "cut-off-behind-the-first-colon": lambda row: row[:row.index(b":") + 1],
}


@pytest.mark.parametrize("place", ["first", "middle", "last"])
@pytest.mark.parametrize("case", sorted(BROKEN_ROWS))
def test_a_row_that_is_not_utf_8_or_cut_off_is_named(bench, case, place):
    path = bench / "boxa_v2.jsonl"
    rows = path.read_bytes().rstrip(b"\n").split(b"\n")
    index = {"first": 0, "middle": len(rows) // 2, "last": len(rows) - 1}[place]
    broken = BROKEN_ROWS[case](rows[index])
    assert broken != rows[index]
    rows[index] = broken
    path.write_bytes(b"\n".join(rows) + b"\n")
    result = _run(bench)
    assert (result.returncode, result.stderr) == (
        1, f"make_charts: power CSV invalid: {FIRST}: line {index + 1} of boxa_v2.jsonl cannot be read; "
           "images not refreshed\n")
    _shows_no_row(result)


NO_OBJECT = {"array": b'["rowtextmarker"]', "empty-array": b"[]", "text": b'"rowtextmarker"', "number": b"730197301973",
             "true": b"true", "null": b"null"}
UNREADABLE = {"not-json": b'{"note": "rowtextmarker",', "not-utf-8": b'{"note": "rowtextmarker \xff"}',
              "too-deep": b'["rowtextmarker",' + b"[" * 200000,
              "too-many-digits": b'{"note": "rowtextmarker", "ts": ' + b"9" * 5000 + b"}"}
SAID = {**{case: (row, "is not a JSON object") for case, row in NO_OBJECT.items()},
        **{case: (row, "cannot be read") for case, row in UNREADABLE.items()}}


def _shows_no_row(result):
    """The marker in neither stream, and on stdout only what the script itself says before the raw check."""
    for marker in ("rowtextmarker", "730197301973"):
        assert marker not in result.stdout + result.stderr
    assert [line.partition(": OK ")[0] for line in result.stdout.splitlines()] == [
        "consistency gate", "power consistency gate"], result.stdout


def _replace_line(path, number, row):
    """Put ROW at line NUMBER, counted from the end when it is negative. The number from the start."""
    rows = path.read_bytes().rstrip(b"\n").split(b"\n")
    index = number - 1 if number > 0 else len(rows) + number
    rows[index] = row
    path.write_bytes(b"\n".join(rows) + b"\n")
    return index + 1


@pytest.mark.parametrize("place", [1, 40, -1], ids=["first", "inside", "last"])
@pytest.mark.parametrize("case", sorted(SAID))
@pytest.mark.parametrize("name", ["boxa_v2.jsonl", "boxa_v2.jsonl.telemetry.jsonl"])
def test_a_row_that_is_no_object_or_cannot_be_read_is_named_by_file_and_line(bench, name, case, place):
    row, said = SAID[case]
    number = _replace_line(bench / name, place if place != 40 or "telemetry" in name else 4, row)
    result = _run(bench)
    assert (result.returncode, result.stderr) == (
        1, f"make_charts: power CSV invalid: {FIRST}: line {number} of {name} {said}; images not refreshed\n")
    assert not list(bench.glob("*.png"))
    _shows_no_row(result)


@pytest.mark.parametrize("case", ["array", "text", "not-json", "not-utf-8"])
def test_the_stock_record_of_the_parity_row_is_read_with_the_same_care(bench, case):
    """The parity row reads the file of another row. Standing first, it is the first to read it."""
    path = bench / "power_undervolt.csv"
    header, *lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    parity = [line for line in lines if "overdrive_exposed" in line]
    assert len(parity) == 1
    path.write_text("".join([header, *parity, *[line for line in lines if line not in parity]]), encoding="utf-8")
    assert _run(bench).returncode == 0
    row, said = SAID[case]
    _replace_line(bench / "boxb_v2.jsonl", 2, row)
    result = _run(bench)
    _refused(result, f"B-W2-dense-decode-postD1: line 2 of boxb_v2.jsonl {said}; ")
    _shows_no_row(result)


def test_control_blank_lines_in_the_retained_files_are_passed_over(bench):
    for name in ("boxa_v2.jsonl", "boxa_v2.jsonl.telemetry.jsonl"):
        path = bench / name
        path.write_bytes(path.read_bytes().replace(b"\n", b"\n\n \t\n", 3))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("field", ["eval_duration", "prompt_eval_duration"])
def test_a_duration_that_is_zero_in_seconds_is_an_error(bench, field):
    """Positive in nanoseconds, but the seconds are a number that no float holds. The control has seconds."""
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update({field: 5e-324}), only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has {field}=5e-324, which is zero in seconds, ")
    _edit_runs(bench, row, lambda run: run.update({field: 5e-315}))
    _refused(_run(bench), f"{FIRST}: published ", f"/{field} give inf")


# --- a row that is an object, with a value of the wrong kind in it

BIG = 10 ** 400
NO_NUMBER = {"text": "5", "list": [5], "object": {"a": 5}, "true": True, "nan": float("nan"), "infinity": float("inf"),
             "larger-than-a-float": BIG, "below-every-float": -BIG}
NO_TEXT = {"list": ["a"], "object": {"a": 5}, "true": True, "number": 5, "empty-list": [], "false": False}
TELEMETRY = "boxa_v2.jsonl.telemetry.jsonl"
DISCRETE = "B-W2-dense-decode-postD1"            # its temperature is that of a named sensor


def _edit_sample(bench, name, label, change, inside=True):
    """Change the first telemetry sample inside a measured run of LABEL, or the first outside every run of the
    file. Returns its line."""
    runs = [json.loads(line) for line in (bench / name).read_text(encoding="utf-8").splitlines()]
    windows = [(r["t_start"], r["t_end"]) for r in runs if not inside or r["label"] == label and not r["warmup"]]
    path = bench / (name + ".telemetry.jsonl")
    samples = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
    index = next(i for i, s in enumerate(samples) if any(a <= s["ts"] <= b for a, b in windows) == inside)
    change(samples[index])
    path.write_text("".join(json.dumps(s) + "\n" for s in samples), encoding="utf-8")
    return index + 1


def _said(bench, text):
    result = _run(bench)
    assert (result.returncode, result.stderr) == (1, f"make_charts: power CSV invalid: {text}; images not refreshed\n")
    assert not list(bench.glob("*.png"))


@pytest.mark.parametrize("kind", sorted(NO_NUMBER))
@pytest.mark.parametrize("field", ["t_start", "t_end"])
def test_a_time_of_a_run_that_is_no_number_is_an_error(bench, field, kind):
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update({field: NO_NUMBER[kind]}), only=2)
    _said(bench, f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has no usable number as its {field}, so the row cannot be checked")


@pytest.mark.parametrize("seconds, only", [(1e300, None), (-1e300, 2), (10 ** 300, None), (7e16, None)],
                         ids=["float", "before-in-one-run", "whole-number", "less-far"])
def test_a_time_that_has_no_date_is_an_error(bench, seconds, only):
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update(t_start=seconds), only=only)
    _said(bench, f"{FIRST}: the earliest t_start in boxa_v2.jsonl, that of run {1 if only is None else 3} of 5, is too far "
                 "away to have a date")


@pytest.mark.parametrize("only", [None, 2], ids=["every-run", "one-run"])
@pytest.mark.parametrize("kind", sorted(NO_TEXT))
def test_a_model_that_is_no_text_is_an_error(bench, kind, only):
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update(model=NO_TEXT[kind]), only=only)
    _said(bench, f"{FIRST}: run {1 if only is None else 3} of 5 in boxa_v2.jsonl has no text as its model, so the "
                 "row cannot be checked")


@pytest.mark.parametrize("kind", [*sorted(NO_NUMBER), "null"])
@pytest.mark.parametrize("label, sensor", [(FIRST, "gpu1"), (DISCRETE, "junction")])
def test_a_temperature_of_a_run_that_is_no_number_is_an_error(bench, label, sensor, kind):
    row = _edit_row(bench, label, lambda row: None)

    def change(run):
        assert sensor in run["temp_max"]
        run["temp_max"][sensor] = NO_NUMBER.get(kind)
    _edit_runs(bench, row, change, only=1)
    _said(bench, f"{label}: run 2 of {row['n']} in {row['notes'].split(';')[0]} has no usable number as a temperature in "
                 "temp_max, so the row cannot be checked")


@pytest.mark.parametrize("only", [None, 2], ids=["every-run", "one-run"])
@pytest.mark.parametrize("kind", sorted(NO_TEXT))
def test_a_response_hash_that_is_no_text_is_an_error(bench, kind, only):
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update(response_sha=NO_TEXT[kind]), only=only)
    _said(bench, f"{FIRST}: hashes claimed 5/5 but run {1 if only is None else 3} of 5 in boxa_v2.jsonl has no text as "
                 "its response hash")


@pytest.mark.parametrize("value", [None, ""], ids=["null", "empty"])
def test_a_missing_response_hash_is_an_error_that_names_the_run(bench, value):
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update(response_sha=value), only=2)
    _said(bench, f"{FIRST}: hashes claimed 5/5 but run 3 of 5 in boxa_v2.jsonl has no response hash")


@pytest.mark.parametrize("label, kind, value", [(FIRST, "nvidia-smi", "5"), (FIRST, "nvidia-smi", 72), (DISCRETE, "junction", [72])],
                         ids=["text", "number", "list"])
def test_temperatures_of_a_run_that_are_no_object_are_an_error_that_names_the_run(bench, label, kind, value):
    row = _edit_row(bench, label, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update(temp_max=value), only=1)
    _said(bench, f"{label}: run 2 of {row['n']} in {row['notes'].split(';')[0]} has no JSON object as its temp_max, so a {kind} "
                 "claim cannot be checked")


def test_a_stock_hash_that_is_no_text_is_an_error_for_the_parity_row_too(bench):
    """The parity row reads the file of another row. Standing first, it is the first to read it."""
    stock = _edit_row(bench, "B-W2-dense-decode", lambda row: None)
    _edit_runs(bench, stock, lambda run: run.update(response_sha=["a"]), only=2)
    path = bench / "power_undervolt.csv"
    header, *lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    path.write_text("".join([header, *sorted(lines, key=lambda line: "overdrive_exposed" not in line)]), encoding="utf-8")
    records = (bench / "boxb_v2.jsonl").read_text(encoding="utf-8").splitlines()
    (line,) = [n for n, record in enumerate(records, 1) if json.loads(record)["response_sha"] == ["a"]]
    _said(bench, f"{DISCRETE}: line {line} of boxb_v2.jsonl has no text as its response hash")


def test_control_a_hash_of_a_run_that_no_row_claims_is_not_judged(bench):
    """A discarded warm-up, in the file of each row and in the file that the parity row compares with."""
    for name in ("boxa_v2.jsonl", "boxb_v2.jsonl"):
        path = bench / name
        records = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        path.write_text("".join(json.dumps({**r, "response_sha": ["a"]} if r["warmup"] else r) + "\n" for r in records),
                        encoding="utf-8")
    result = _run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("inside", [True, False], ids=["in-a-window", "outside"])
@pytest.mark.parametrize("kind", [*sorted(NO_NUMBER), "null", "missing"])
def test_a_sample_without_a_usable_time_is_an_error_wherever_it_stands(bench, kind, inside):
    """Nobody can say whether it belongs to a run."""
    def change(sample):
        if kind == "missing":
            del sample["ts"]
        else:
            sample["ts"] = NO_NUMBER.get(kind)
    line = _edit_sample(bench, "boxa_v2.jsonl", FIRST, change, inside)
    _said(bench, f"{FIRST}: line {line} of {TELEMETRY} has no {'usable number as its ' if kind in NO_NUMBER else ''}ts")


@pytest.mark.parametrize("side", ["t_start", "t_end"])
@pytest.mark.parametrize("power, said", [("abc", "line {} of %s has no usable number as its power" % TELEMETRY),
                                         (412.0, "published max 149.0 W but the telemetry peaks at 412.0 W")], ids=["text", "number"])
def test_a_sample_at_the_exact_start_or_end_of_a_run_is_judged_and_used(bench, power, said, side):
    """No shipped sample stands there. One that was used and not judged ended in a traceback, or passed."""
    at = []
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: at.append(run[side]), only=0)
    line = _edit_sample(bench, "boxa_v2.jsonl", FIRST, lambda sample: sample.update(ts=at[0], power=power))
    _said(bench, f"{FIRST}: " + said.format(line))


@pytest.mark.parametrize("field, kind", [(field, kind) for field in ("temp", "power", "util", "sclk", "index")
                                         for kind in sorted(NO_NUMBER) if (field, kind) != ("index", "text")])
def test_a_reading_that_is_no_number_is_an_error(bench, field, kind):
    """A card may have a name for its index."""
    value = NO_NUMBER[kind]
    line = _edit_sample(bench, "boxa_v2.jsonl", FIRST, lambda sample: sample.update({"util": 99.0, field: value}))
    _said(bench, f"{FIRST}: line {line} of {TELEMETRY} has no usable number as its {field}")


@pytest.mark.parametrize("kind", sorted(NO_NUMBER))
@pytest.mark.parametrize("field", ["power", "gpu_busy", "sclk", "junction temperature"])
def test_a_reading_of_the_other_box_that_is_no_number_is_an_error(bench, field, kind):
    def change(sample):
        sample["gpu_busy"] = 99
        (sample["temps"] if field.startswith("junction") else sample)[field.split()[0]] = NO_NUMBER[kind]
    line = _edit_sample(bench, "boxb_d1parity.jsonl", DISCRETE, change)
    _said(bench, f"{DISCRETE}: line {line} of boxb_d1parity.jsonl.telemetry.jsonl has no usable number as its {field}")


@pytest.mark.parametrize("value", ["5", [5], 5, True, float("nan"), "", [], 0, False],
                         ids=["text", "list", "number", "true", "nan", "empty-text", "empty-list", "zero", "false"])
def test_sensors_that_are_no_object_are_an_error(bench, value):
    line = _edit_sample(bench, "boxb_d1parity.jsonl", DISCRETE, lambda sample: sample.update(temps=value))
    _said(bench, f"{DISCRETE}: line {line} of boxb_d1parity.jsonl.telemetry.jsonl has no JSON object as its temps")


@pytest.mark.parametrize("change", [lambda sample: sample.pop("temps"), lambda sample: sample.update(temps=None),
                                    lambda sample: sample.update(temps={})], ids=["missing", "null", "empty-object"])
def test_control_sensors_that_are_missing_are_passed_over(bench, change):
    _edit_sample(bench, "boxb_d1parity.jsonl", DISCRETE, change)
    result = _run(bench)
    assert result.returncode == 0, result.stderr


def test_two_cards_whose_sum_no_float_holds_are_an_error(bench):
    """Each is a number that a float holds."""
    path = bench / TELEMETRY
    path.write_text("".join(json.dumps({**json.loads(line), "power": 10 ** 308}) + "\n"
                            for line in path.read_text(encoding="utf-8").splitlines()), encoding="utf-8")
    _refused(_run(bench), f"{FIRST}: published ", " W but the telemetry gives inf W when every device is summed ")


@pytest.mark.parametrize("kind", [*sorted(NO_NUMBER), "null"])
def test_control_a_value_in_a_field_that_is_not_used_is_accepted(bench, kind):
    """NaN among them, which JSON has no word for and Python reads."""
    value = NO_NUMBER.get(kind)
    _edit_runs(bench, _edit_row(bench, FIRST, lambda row: None), lambda run: run.update(power_median=value, remark=value))
    parity = _edit_row(bench, DISCRETE, lambda row: None)
    _edit_runs(bench, parity, lambda run: run["temp_max"].update(edge=value))
    _edit_sample(bench, "boxb_d1parity.jsonl", DISCRETE, lambda sample: (sample.update(fan=value, temp=value, index=value),
                                                                        sample["temps"].update(edge=value)))
    _edit_sample(bench, "boxa_v2.jsonl", FIRST, lambda sample: sample.update(fan=value, gpu_busy=value))
    _edit_sample(bench, "boxa_v2.jsonl", FIRST, inside=False, change=lambda sample: sample.update(
        temp=value, power=value, util=value, sclk=value, index=value))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("change", [dict(temp=None), dict(sclk=None), dict(index=None), dict(index="card one"),
                                    dict(util=0, sclk=float("nan"))],
                         ids=["no-temperature", "no-clock", "no-index", "a-name-for-a-card", "the-clock-of-an-idle-card"])
def test_control_a_sample_that_lacks_a_reading_is_read_as_before(bench, change):
    _edit_sample(bench, "boxa_v2.jsonl", FIRST, lambda sample: sample.update(change))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


def test_control_a_row_with_other_characters_is_read(bench):
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update(remark="HERE"), only=2)
    path = bench / "boxa_v2.jsonl"
    path.write_bytes(path.read_bytes().replace(b"HERE", "\u00fc \u2028 \U0001f600".encode()))
    result = _run(bench)
    assert result.returncode == 0, result.stderr


# ---------------------------------------------------------------- the date of a row

# POSIX zone strings, which need no zone files; the sign is the opposite of the usual one.
ZONES = {"UTC": "UTC0", "UTC-12": "XXX12", "UTC-8": "XXX8", "UTC-5": "XXX5", "UTC+9": "XXX-9",
         "UTC+14": "XXX-14"}


def _start(bench, date, clock):
    """Date the first row DATE and move its runs so that the first starts at CLOCK (UTC)."""
    row = _edit_row(bench, FIRST, lambda row: row.update(date=date))
    seconds = datetime.fromisoformat(clock + "+00:00").timestamp()
    starts = []
    _edit_runs(bench, row, lambda run: starts.append(run["t_start"]))
    shift = seconds - min(starts)
    _edit_runs(bench, row, lambda run: run.update(t_start=run["t_start"] + shift, t_end=run["t_end"] + shift))


def _date_answer(bench, zone):
    """None when the date is accepted, else the message. Moved runs have no telemetry, so an
    accepted date goes on to a later refusal, which is not the subject here."""
    result = _run(bench, zone)
    assert "Traceback" not in result.stderr, result.stderr
    return result.stderr if f"{FIRST}: csv date " in result.stderr else None


@pytest.mark.parametrize("zone", sorted(ZONES))
def test_the_shipped_rows_pass_whatever_the_zone_of_the_machine(bench, zone):
    result = _run(bench, ZONES[zone])
    assert result.returncode == 0, result.stderr
    assert "raw cross-check: OK" in result.stdout


# (start of the first run in UTC, dates accepted, the day before them, the day after them)
RANGES = {
    "10:00-is-the-15th-at-UTC+14": ("2026-09-14 10:00:00", ["2026-09-13", "2026-09-14", "2026-09-15"],
                                    "2026-09-12", "2026-09-16"),
    "09:59:59-is-not-yet": ("2026-09-14 09:59:59", ["2026-09-13", "2026-09-14"], "2026-09-12", "2026-09-15"),
    "11:59:59-is-the-13th-at-UTC-12": ("2026-09-14 11:59:59", ["2026-09-13", "2026-09-14", "2026-09-15"],
                                       "2026-09-12", "2026-09-16"),
    "12:00-is-no-longer": ("2026-09-14 12:00:00", ["2026-09-14", "2026-09-15"], "2026-09-13", "2026-09-16"),
    "over-the-end-of-a-year": ("2026-12-31 11:00:00", ["2026-12-30", "2026-12-31", "2027-01-01"],
                               "2026-12-29", "2027-01-02"),
}


@pytest.mark.parametrize("case", sorted(RANGES))
def test_a_date_is_accepted_if_it_was_the_date_somewhere_on_earth(bench, case):
    clock, accepted, before, after = RANGES[case]
    for date in accepted:
        _start(bench, date, clock)
        assert {_date_answer(bench, zone) for zone in ZONES.values()} == {None}, date
    for date in (before, after):
        _start(bench, date, clock)
        assert {_date_answer(bench, zone) for zone in ZONES.values()} == {
            f"make_charts: power CSV invalid: {FIRST}: csv date {date} but the runs started when the date was "
            f"{accepted[0]} (UTC-12) to {accepted[-1]} (UTC+14); images not refreshed\n"}, date


@pytest.mark.parametrize("text", ["", "2026-09", "2026-09-06x", "2026-09-06 ", "2026-9-6", "06.09.2026", "2026-09-31"])
def test_a_date_that_is_no_date_is_an_error(bench, text):
    _edit_row(bench, FIRST, lambda row: row.update(date=text))
    answers = {_date_answer(bench, zone) for zone in ZONES.values()}
    assert len(answers) == 1 and f"{FIRST}: csv date {text} but the runs started" in str(answers), answers
