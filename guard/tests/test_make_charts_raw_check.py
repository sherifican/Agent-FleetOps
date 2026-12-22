"""bench/make_charts.py must refuse a published speed that its raw records do not round to.

The check used to accept a 0.5 % difference, which is wider than the published rounding in every
shipped row, and to skip a row whose counts or durations were missing. Each test runs the real
script on a copy of the shipped data. Rendering is not under test and its package is not a
dependency of this suite, so a stand-in replaces it.
"""
import csv
import json
import os
from pathlib import Path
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


def _run(bench):
    # The rows are dated in the zone of the machine that measured them, and the script compares
    # that date with the local and the UTC date of the runs. A fixed zone keeps the answer the same
    # on a machine that runs in UTC.
    return subprocess.run([sys.executable, str(bench / "make_charts.py")], capture_output=True,
                          text=True, encoding="utf-8", timeout=120, env=dict(os.environ, TZ="XXX8"))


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
    assert len(list(bench.glob("*.png"))) == 6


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


REQUIRED = ["t_start", "t_end", "temp_max", *[name for names in RATES.values() for name in names]]


@pytest.mark.parametrize("how", ["absent", "null"])
@pytest.mark.parametrize("field", REQUIRED)
def test_a_missing_field_is_an_error_that_names_the_row_and_the_field(bench, field, how):
    row = _edit_row(bench, FIRST, lambda row: None)
    change = (lambda run: run.pop(field)) if how == "absent" else (lambda run: run.update({field: None}))
    _edit_runs(bench, row, change, only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has no {field}, ")


@pytest.mark.parametrize("value", [0, -5, "256", True, float("nan"), float("inf")])
@pytest.mark.parametrize("field", REQUIRED[3:])
def test_a_field_that_is_not_a_positive_number_is_an_error(bench, field, value):
    row = _edit_row(bench, FIRST, lambda row: None)
    _edit_runs(bench, row, lambda run: run.update({field: value}), only=2)
    _refused(_run(bench), f"{FIRST}: run 3 of 5 in boxa_v2.jsonl has {field}={value!r}, ")
