"""bench/make_charts.py compares each published power row with the raw record, within the precision of its cells.

Only the functions of that check are loaded: the script itself draws the charts and needs a renderer.
"""
import ast
import csv
import json
import math
import os
import re
import shutil
import sys
import time
from pathlib import Path

import pytest

BENCH = Path(__file__).resolve().parents[2] / "bench"


def with_what_it_uses(tree, wanted, given):
    """The functions and CONSTANTS of the script that `wanted` needs, directly or through one another.

    The names in `given` come from the test and are left out."""
    defined = {}
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            defined[node.name] = node
        elif isinstance(node, ast.Assign) and isinstance(node.targets[0], ast.Name) and node.targets[0].id.isupper():
            defined[node.targets[0].id] = node
    needed, todo = set(), [wanted]
    while todo:
        name = todo.pop()
        if name in defined and name not in needed and name not in given:
            needed.add(name)
            todo += [n.id for n in ast.walk(defined[name]) if isinstance(n, ast.Name)]
    return [node for name, node in defined.items() if name in needed]


@pytest.fixture
def verify(tmp_path, monkeypatch, capsys):
    """verify(change) runs the check on a copy of the records, after `change` was applied to the CSV rows."""
    monkeypatch.setenv("TZ", "America/Los_Angeles")          # the dates in the CSV are those of the day there
    time.tzset()
    for path in BENCH.glob("box*.jsonl"):
        shutil.copy(path, tmp_path)
    names = dict(csv=csv, json=json, math=math, os=os, re=re, sys=sys, time=time, SOURCE_DIR=str(tmp_path))
    tree = ast.parse((BENCH / "make_charts.py").read_text(encoding="utf-8"))
    tree.body = with_what_it_uses(tree, "_verify_power_against_raw", names)
    exec(compile(tree, "make_charts.py", "exec"), names)

    def run(change=lambda rows: None):
        with open(BENCH / "power_undervolt.csv", newline="", encoding="utf-8") as fh:
            rows = list(csv.DictReader(fh))
        change(rows)
        with open(tmp_path / "power_undervolt.csv", "w", newline="", encoding="utf-8") as fh:
            writer = csv.DictWriter(fh, rows[0])
            writer.writeheader()
            writer.writerows(rows)
        try:
            names["_verify_power_against_raw"]()
        except SystemExit as stop:
            assert stop.code == 1
        return "".join(capsys.readouterr())
    yield run
    monkeypatch.undo()
    time.tzset()


def two_dates(first, second):
    """The parity row twice, dated by the local day and by the UTC day of one record, with these speeds."""
    def change(rows):
        parity = [r for r in rows if r["condition"] == "overdrive_exposed"]
        assert len(parity) == 1 and parity[0]["gen_tok_per_sec"] == "54.1"
        rows.append(dict(parity[0], date="2026-09-07", tok_per_sec=second, gen_tok_per_sec=second))
        parity[0].update(tok_per_sec=first, gen_tok_per_sec=first)
    return change


@pytest.mark.parametrize("first,second", [("54.5", "54"), ("54", "54.5")])
def test_a_wrong_speed_is_named_in_either_of_two_rows_that_differ_in_the_date(verify, first, second):
    """`54` admits half a unit, `54.5` a twentieth: the raw 54.1 fits the first and not the second."""
    out = verify(two_dates(first, second))
    assert "published gen_tok_per_sec=54.5 but eval_count/eval_duration give 54.1" in out, out


def test_control_two_rows_with_right_speeds_are_only_one_too_many(verify):
    assert "expected 12 published summaries, found 13" in verify(two_dates("54.1", "54"))


def test_control_the_published_rows_agree_with_the_records(verify):
    assert "raw cross-check: OK — 12 summaries" in verify()


def test_control_a_wrong_speed_in_a_row_without_a_twin_is_named(verify):
    def change(rows):
        rows[0].update(tok_per_sec="107.4", gen_tok_per_sec="107.4")
    assert "published gen_tok_per_sec=107.4 but" in verify(change)


@pytest.mark.parametrize("metric,column,wrong,said", [
    ("decode", "gen_tok_per_sec", "87.9", "gen_tok_per_sec=87.9"),
    ("prefill", "prompt_tok_per_sec", "3136", "prompt_tok_per_sec=3136"),
    ("decode", "watts_med", "219", "219"),
    ("prefill", "watts_max", "300", "published max 300.0 W but the telemetry peaks at 330.0 W")])
def test_a_wrong_qwen4_figure_is_named(verify, metric, column, wrong, said):
    def change(rows):
        row, = [r for r in rows if r["model"].startswith("qwen4") and r["metric"] == metric]
        row[column] = wrong
        if column.endswith("tok_per_sec"):
            row["tok_per_sec"] = wrong
    message = verify(change)
    assert "power CSV invalid" in message and "qwen4" in message and said in message
