"""The Qwen4 records in bench/: what make_charts.py refuses, what the two charts plot, and what the README says.

Each run test starts the real script on a copy of the shipped data. A stand-in replaces the renderer, which is no
dependency of this suite, and keeps the chart specifications it is given.
"""
import ast
import csv
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import itertools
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
LOG = "local_model_throughput.csv"
VARIANTS, MTP, TASKS, TIMINGS = FILES = tuple(f"qwen4_{name}.csv" for name in ("variants", "mtp", "tasks", "timings"))
STAND_IN = """import os
def vegalite_to_png(spec, scale=1):
    here = os.path.dirname(os.path.abspath(__file__))
    number = len([name for name in os.listdir(here) if name.startswith("spec")]) + 1
    with open(os.path.join(here, f"spec{number}.json"), "w", encoding="utf-8") as fh:
        fh.write(spec)
    return bytes(8) + (13).to_bytes(4, 'big') + bytes(40)
"""


def rows_of(path):
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


ROWS = {name: rows_of(BENCH / name) for name in FILES}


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
    return subprocess.run([sys.executable, str(bench / "make_charts.py")], capture_output=True, text=True,
                          encoding="utf-8", timeout=120, env=dict(os.environ))


def edit(bench, name, change):
    """change(rows) alters the list in place."""
    rows = rows_of(bench / name)
    change(rows)
    with open(bench / name, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)


def refused(bench, name, *parts):
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith(f"make_charts: {name} invalid: "), result.stderr
    assert "Traceback" not in result.stderr
    for part in parts:
        assert part in result.stderr
    assert not list(bench.glob("*.png"))


def only(rows, **cells):
    found = [r for r in rows if all(r[k] == v for k, v in cells.items())]
    assert len(found) == 1, (cells, len(found))
    return found[0]


# ---------------------------------------------------------------- what the script refuses

@pytest.mark.parametrize("name,field,prefix,reason", [
    (LOG, "tok_per_sec", "", "row 1: tok_per_sec="),
    (LOG, "condition", "prefill ", "condition names a prompt-processing measurement"),
    ("power_undervolt.csv", "box", "", "power CSV invalid: unknown box"),
    (VARIANTS, "box", "", "is no published device")])
@pytest.mark.parametrize("value,shown", [
    ("odd [x]", "odd [x]"),
    ("p\n::error::x\r::error::y ##[y] ##VsO[z]", r"p\n::error::x\r::error::y ##\x5by] ##VsO\x5bz]")], ids=["control", "commands"])
def test_chart_diagnostics_quote_cells(bench, name, field, prefix, reason, value, shown):
    edit(bench, name, lambda rows: rows[0].update({field: prefix + value}))
    result = run(bench)
    assert result.returncode == 1 and reason in result.stderr, result.stderr
    assert prefix + shown in result.stderr, result.stderr
    assert not re.search(r"(?aim)^\s*::|##(?:vso)?\[", result.stdout + result.stderr)
    assert "Traceback" not in result.stderr and not list(bench.glob("*.png"))


@pytest.mark.parametrize("name,shown", [("a [x]", "a [x]"), ("a\n::error::b ##[x]", r"##\x5bx]")], ids=["control", "commands"])
def test_chart_traceback_names_the_directory(bench, name, shown):
    path = bench.parent / name
    path.symlink_to(bench, target_is_directory=True)
    (bench / "01_peak_throughput.png").mkdir()
    result = run(path)
    assert result.returncode == 1 and "IsADirectoryError" in result.stderr and "01_peak_throughput.png" in result.stderr
    assert shown in result.stderr and not re.search(r"(?aim)^\s*::|##(?:vso)?\[", result.stderr), result.stderr


def test_control_the_shipped_records_pass_and_every_image_is_written(bench):
    result = run(bench)
    assert result.returncode == 0, result.stderr
    assert "qwen4 gate: OK" in result.stdout
    assert sorted(p.name for p in bench.glob("*.png")) == sorted(p.name for p in BENCH.glob("*.png"))


@pytest.mark.parametrize("name", FILES)
def test_a_missing_file_is_unverifiable_and_not_clean(bench, name):
    (bench / name).unlink()
    result = run(bench)
    assert (result.returncode, result.stderr) == (2, f"make_charts: {name} missing; images not refreshed\n")
    assert not list(bench.glob("*.png"))


@pytest.mark.parametrize("name", FILES)
@pytest.mark.parametrize("fault,text", [
    (lambda data: data.replace(b"n_runs", b"runs", 1).replace(b"note", b"notes", 1), "the columns are not the documented ones"),
    (lambda data: data.split(b"\n", 1)[0] + b"\n", "it has no rows"),
    (lambda data: data + b"one cell\n", "is ragged"),
    (lambda data: data.rstrip(b"\n") + b",one more\n", "is ragged"),
    (lambda data: data + b"\xff\n", "it cannot be read as a UTF-8 CSV"),
], ids=["column", "empty", "short row", "long row", "bytes"])
def test_a_file_of_another_shape_is_refused(bench, name, fault, text):
    before = (bench / name).read_bytes()
    after = fault(before)
    assert after != before
    (bench / name).write_bytes(after)
    refused(bench, name, text)


@pytest.mark.parametrize("name", FILES)
def test_a_repeated_row_is_refused(bench, name):
    edit(bench, name, lambda rows: rows.append(dict(rows[0])))
    refused(bench, name, f"row {len(ROWS[name]) + 1} repeats")


R9700_IQ4 = dict(quant="UD-IQ4_XS", device="dgpu-b", test="llama-bench")


@pytest.mark.parametrize("spelling", ["nan", "inf", "8.95e1", "-89.52", "0", "", " 89.52"])
def test_a_speed_that_is_no_plain_positive_number_is_refused(bench, spelling):
    edit(bench, VARIANTS, lambda rows: only(rows, **R9700_IQ4).update(decode_tok_per_sec=spelling))
    refused(bench, VARIANTS, "row 1: decode_tok_per_sec=", "is no usable number")


def test_a_speed_that_the_log_does_not_have_is_refused(bench):
    edit(bench, VARIANTS, lambda rows: only(rows, **R9700_IQ4).update(decode_tok_per_sec="89.53"))
    refused(bench, VARIANTS, "UD-IQ4_XS box-b dgpu-b decode 89.53 3 is not in the operating log")


def test_a_sample_size_that_the_log_does_not_have_is_refused(bench):
    edit(bench, VARIANTS, lambda rows: only(rows, **R9700_IQ4).update(n_runs="5"))
    refused(bench, VARIANTS, "decode 89.52 5 is not in the operating log")


def last_of_qwen4(rows):
    return [r for r in rows if r["model"] == "Qwen4-35B-A3B"][-1]


def test_a_log_row_that_the_variants_do_not_have_is_refused(bench):
    def add(rows):
        rows.append(dict(last_of_qwen4(rows), tok_per_sec="12.3", metric="decode"))
    edit(bench, LOG, add)
    refused(bench, VARIANTS, "decode 12.3 1 is only in the operating log")


def test_a_log_row_that_is_there_twice_is_refused(bench):
    edit(bench, LOG, lambda rows: rows.append(dict(last_of_qwen4(rows))))
    refused(bench, VARIANTS, "61 speeds here, 62 in the operating log")


def test_control_a_log_row_of_another_model_is_not_asked_for_here(bench):
    edit(bench, LOG, lambda rows: rows.append(dict(rows[0], model="another", tok_per_sec="12.3")))
    result = run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("name,where,change,text", [
    (VARIANTS, dict(R9700_IQ4), dict(device="both-dgpu"), "is no published device"),
    (VARIANTS, dict(R9700_IQ4), dict(test="guess"), "unknown test 'guess'"),
    (VARIANTS, dict(R9700_IQ4), dict(file_gb="33"), "one quant has two sizes"),
    (VARIANTS, dict(moe_layers_on_cpu="8", box="box-a"), dict(n_runs="2"), "a run that failed has no speed"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(mtp="maybe"), "unknown prompt or MTP setting"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(tok_per_sec="nan"), "tok_per_sec='nan' is no usable number"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(statistic="mean"), "not that of the recorded protocol"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(n_runs="2"), "not that of the recorded protocol"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(drafts_accepted=""), "draft counts belong to"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="off"), dict(drafts_accepted="1", drafts_offered="2"), "draft counts belong to"),
    (MTP, dict(quant="UD-Q6_K", prompt="code", mtp="on"), dict(drafts_accepted="209"), "209 accepted of 208 offered"),
    (MTP, dict(moe_layers_on_cpu="11", prompt="code", mtp="on"), dict(tok_per_sec="50"), "a run that failed has no speed"),
    (TIMINGS, dict(measurement="load, files cached", quant="UD-Q6_K"), dict(value="0"), "value='0' is no usable number"),
    (TIMINGS, dict(measurement="load, files cached", quant="UD-Q6_K"), dict(n_runs="0"), "no sample size"),
    (TIMINGS, dict(measurement="load, files cached", quant="UD-Q6_K"), dict(unit="ms"), "an unknown unit"),
    (TIMINGS, dict(measurement="load, files cached", quant="UD-Q6_K"), dict(condition=""), "no condition"),
    (TIMINGS, dict(measurement="load, files cached", quant="UD-Q6_K"), dict(device="dgpu-a"), "is no published device"),
])
def test_a_cell_that_cannot_be_right_is_refused(bench, name, where, change, text):
    edit(bench, name, lambda rows: only(rows, **where).update(change))
    refused(bench, name, text)


def test_half_a_pair_is_refused(bench):
    edit(bench, MTP, lambda rows: rows.remove(only(rows, quant="UD-Q6_K", prompt="prose", mtp="off")))
    refused(bench, MTP, "a setting lacks a prompt or one side of the pair")


JSON_TASK = "action items to JSON"
FULL_64K = dict(quant="UD-Q6_K", prompt_tokens="60011")
R9700_CODE = dict(quant="UD-Q6_K", device="dgpu-b", prompt="code")
CACHED_LOAD = dict(measurement="load, files cached", quant="UD-Q6_K")


@pytest.mark.parametrize("name,where,change,text", [
    (VARIANTS, FULL_64K, dict(context="garbage"), "row 25: context='garbage' is no usable number"),
    (VARIANTS, FULL_64K, dict(context=""), "row 25: context None is not one of this test"),
    (VARIANTS, FULL_64K, dict(context="65537"), "row 25: context 65537 is not one of this test"),
    (VARIANTS, R9700_IQ4, dict(context="4096"), "row 1: context 4096 is not one of this test"),
    (VARIANTS, FULL_64K, dict(prompt_tokens="70000"), "row 25: a prompt of 70000 tokens does not fit the test or its context"),
    (VARIANTS, FULL_64K, dict(prompt_tokens="14k"), "row 25: prompt_tokens='14k' is no usable number"),
    (VARIANTS, FULL_64K, dict(prompt_tokens=""), "row 25: prompt_tokens='' is no usable number"),
    (VARIANTS, R9700_IQ4, dict(prompt_tokens="512"), "row 1: a prompt of 512 tokens does not fit the test"),
    (VARIANTS, FULL_64K, dict(peak_gpu_memory="banana"), "row 25: peak_gpu_memory='banana' is no size in GiB or GB"),
    (VARIANTS, FULL_64K, dict(prefill_tok_per_sec=""), "row 25: a prompt speed is missing"),
    (VARIANTS, dict(FULL_64K, prompt_tokens="6", context="65536"), dict(prefill_tok_per_sec="55.6"),
     "row 24: a prompt speed is missing, or stands beside a prompt of 6 tokens"),
    (VARIANTS, dict(moe_layers_on_cpu="8", box="box-a"), dict(status="typo"), "row 16: unknown status 'typo'"),
    (VARIANTS, dict(moe_layers_on_cpu="8", box="box-a"), dict(status="aborted at a memory allocation"), "row 16: unknown status"),
    (VARIANTS, dict(moe_layers_on_cpu="8", box="box-a"), dict(peak_gpu_memory="14.12 GiB"), "row 16: a run that failed has no speed"),
    (VARIANTS, R9700_IQ4, dict(quant="UD-IQ4_S"), "row 1: unknown quant 'UD-IQ4_S'"),
    (MTP, dict(R9700_CODE, mtp="on"), dict(drafts_accepted="150-149", drafts_offered="208-207"), "150-149 accepted of 208-207 offered"),
    (MTP, dict(quant="Q8_0", prompt="code", mtp="on"), dict(drafts_accepted="300-1"), "300-1 accepted of 208-210 offered"),
    (MTP, dict(R9700_CODE, mtp="on"), dict(drafts_accepted="150-209"), "150-209 accepted of 208 offered"),
    (MTP, dict(R9700_CODE, mtp="on"), dict(drafts_accepted="200-205", drafts_offered="150-210"), "200-205 accepted of 150-210 offered"),
    (MTP, dict(R9700_CODE, mtp="on"), dict(drafts_accepted="many"), "many accepted of 208 offered"),
    (MTP, dict(R9700_CODE, mtp="off"), dict(drafts_offered="1"), "row 1: draft counts belong to"),
    (MTP, dict(R9700_CODE, mtp="off"), dict(drafts_accepted="1"), "row 1: draft counts belong to"),
    (MTP, dict(moe_layers_on_cpu="13", prompt="code", mtp="on"), dict(status="typo"), "unknown status 'typo'"),
    (TASKS, dict(model="Grok 4.7", task=JSON_TASK), dict(sessions_valid="0", sessions_total="0"), "impossible session counts"),
    (TASKS, dict(model="GPT-6.2 Sol", task=JSON_TASK), dict(sessions_valid="0"), "row 44: a score without a valid session"),
    (TASKS, dict(model="Grok 4.7", task=JSON_TASK), dict(suite="single pas"), "unknown suite 'single pas'"),
    (TASKS, dict(model="Grok 4.7", task=JSON_TASK), dict(model=""), "no model, no task or no note"),
    (TASKS, dict(model="Grok 4.7", task=JSON_TASK), dict(task=""), "no model, no task or no note"),
    (TASKS, dict(model="Grok 4.7", task=JSON_TASK), dict(note=""), "no model, no task or no note"),
    (TIMINGS, CACHED_LOAD, dict(value="9" * 400), "value='9999"),
    (TIMINGS, CACHED_LOAD, dict(value="1" + "0" * 400), "is no usable number"),
    (TIMINGS, CACHED_LOAD, dict(n_runs="9" * 5000), "is no usable number"),
    (TIMINGS, CACHED_LOAD, dict(unit="tok/s"), "load, files cached is in s"),
    (TIMINGS, dict(measurement="single-pass tasks, decode", quant="UD-Q6_K"), dict(unit="s"), "single-pass tasks, decode is in tok/s"),
    (TIMINGS, CACHED_LOAD, dict(measurement="load"), "unknown measurement 'load'"),
])
def test_a_value_outside_what_was_recorded_is_refused(bench, name, where, change, text):
    edit(bench, name, lambda rows: only(rows, **where).update(change))
    refused(bench, name, text)


def test_a_setting_that_repeats_in_another_spelling_is_refused(bench):
    edit(bench, VARIANTS, lambda rows: rows.append(dict(only(rows, moe_layers_on_cpu="8", box="box-a"), moe_layers_on_cpu="08")))
    refused(bench, VARIANTS, "row 37 repeats ('UD-IQ4_XS', 'box-a', 'dgpu-a', 8,")


def qwen4_log_row(rows, **cells):
    return only(rows, model="Qwen4-35B-A3B", **cells)


def test_a_prompt_speed_that_is_gone_from_both_files_is_refused(bench):
    speed = only(ROWS[VARIANTS], **R9700_IQ4)["prefill_tok_per_sec"]
    edit(bench, VARIANTS, lambda rows: only(rows, **R9700_IQ4).update(prefill_tok_per_sec=""))
    edit(bench, LOG, lambda rows: rows.remove(qwen4_log_row(rows, tok_per_sec=speed)))
    refused(bench, VARIANTS, "row 1: a prompt speed is missing")


BOX_A_IQ4 = dict(quant="UD-IQ4_XS", device="dgpu-a", test="llama-bench")


def test_speeds_that_stand_at_each_others_placement_are_refused(bench):
    def swap(rows):
        a, b = (only(rows, **BOX_A_IQ4, moe_layers_on_cpu=n) for n in ("12", "14"))
        for cell in ("decode_tok_per_sec", "prefill_tok_per_sec"):
            a[cell], b[cell] = b[cell], a[cell]
    edit(bench, VARIANTS, swap)
    refused(bench, VARIANTS, "llama-bench, 12 layers on the CPU, prompt of 4096 tokens: UD-IQ4_XS box-a dgpu-a decode 54.47 2 is not in")


def test_layers_that_the_log_gives_to_another_speed_are_refused(bench):
    def swap(rows):
        for speed, old, new in (("57.8", "12", "14"), ("54.47", "14", "12")):
            row = qwen4_log_row(rows, tok_per_sec=speed)
            assert f"experts of {old} layers" in row["condition"]
            row["condition"] = row["condition"].replace(f"experts of {old} layers", f"experts of {new} layers")
    edit(bench, LOG, swap)
    refused(bench, VARIANTS, "12 layers on the CPU, prompt of 4096 tokens: UD-IQ4_XS box-a dgpu-a decode 57.8 2 is not in")


def test_a_context_that_the_log_gives_to_another_speed_is_refused(bench):
    def change(rows):
        row = qwen4_log_row(rows, tok_per_sec="62.6")
        row["condition"] = row["condition"].replace("context 65536", "context 131072")
    edit(bench, LOG, change)
    refused(bench, VARIANTS, "one request, 0 layers on the CPU, context 65536, prompt of 60011 tokens: UD-Q6_K box-b dgpu-b decode 62.6 1 is not in")


def test_one_speed_for_two_settings_is_matched_at_each_of_them(bench):
    """Two settings have the same speed here, and the log has it twice for one of them: the same speeds, as many rows."""
    def copy(rows, layers, speed):
        only(rows, **BOX_A_IQ4, moe_layers_on_cpu=layers).update(decode_tok_per_sec=speed)
    edit(bench, VARIANTS, lambda rows: copy(rows, "16", "54.47"))

    def log(rows):
        at = rows.index(qwen4_log_row(rows, tok_per_sec="54.54"))
        rows[at] = dict(qwen4_log_row(rows, tok_per_sec="54.47"))
    edit(bench, LOG, log)
    refused(bench, VARIANTS, "16 layers on the CPU", "decode 54.47 2 is not in the operating log")


@pytest.mark.parametrize("cell,old,new,text", [
    ("serving_stack", "llama.cpp", "llama-server", "metric, n or serving stack is not that of the condition"),
    ("n_runs_for_model", "2", "", "metric, n or serving stack is not that of the condition"),
    ("condition", "experts of 12 layers on the CPU; ", "", "the condition does not say placement and test"),
    ("condition", "experts of 12 layers", "experts of twelve layers", "the condition does not say placement and test"),
    ("condition", "128 tokens out", "some tokens out", "the condition does not say placement and test"),
    ("condition", "llama-bench, 2 repetitions", "llama-bench, 3 repetitions", "metric, n or serving stack is not that of the condition"),
    ("condition", "128 tokens out", "4096-token prompt", "metric, n or serving stack is not that of the condition"),
])
def test_a_log_row_that_does_not_state_its_setting_is_refused(bench, cell, old, new, text):
    def change(rows):
        row = qwen4_log_row(rows, tok_per_sec="57.8")
        assert old in row[cell]
        row[cell] = row[cell].replace(old, new)
    edit(bench, LOG, change)
    refused(bench, LOG, text)


@pytest.mark.parametrize("model", ["Qwen4-35B-A3B", "qwen3:14b"])
@pytest.mark.parametrize("speed", ["", "fast", "nan", "9" * 400], ids=["blank", "word", "nan", "huge"])
def test_a_speed_of_the_log_that_is_no_number_is_refused(bench, model, speed):
    edit(bench, LOG, lambda rows: next(r for r in rows if r["model"] == model).update(tok_per_sec=speed))
    refused(bench, LOG, "tok_per_sec=", "is no usable number")


def test_drafts_of_two_runs_that_are_possible_are_accepted(bench):
    """100 of 120 in one run and 140 of 150 in another: the highest accepted is above the lowest offered."""
    edit(bench, MTP, lambda rows: only(rows, **R9700_CODE, mtp="on").update(drafts_accepted="100-140", drafts_offered="120-150"))
    result = run(bench)
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("quant", ["UD-Q6_K", "UD-IQ4_XS"])
@pytest.mark.parametrize("name", [JSON_TASK, "code from a spec", "format rules"])
def test_a_word_without_one_of_the_two_quants_is_refused(bench, quant, name):
    edit(bench, TASKS, lambda rows: rows.remove(only(rows, suite="single pass", quant=quant, task=name)))
    refused(bench, TASKS, f"{name}: a word needs the rows of both Qwen4 quants")


def test_files_with_nothing_to_draw_are_refused(bench):
    blank = dict.fromkeys(("tok_per_sec", "statistic", "n_runs", "drafts_accepted", "drafts_offered"), "")
    edit(bench, MTP, lambda rows: [r.update(blank, status="out of memory") for r in rows])
    refused(bench, MTP, "no setting ran")
    edit(bench, VARIANTS, lambda rows: rows.__setitem__(slice(None), [r for r in rows if (r["device"], r["test"]) != ("dgpu-a", "llama-bench")]))
    edit(bench, LOG, lambda rows: rows.__setitem__(slice(None), [
        r for r in rows if r["model"] != "Qwen4-35B-A3B" or (r["device"], r["serving_stack"]) != ("dgpu-a", "llama.cpp b12997")]))
    refused(bench, VARIANTS, "a device has no llama-bench run to draw")


@pytest.mark.parametrize("where,change,text", [
    (dict(model="gemma4:26b-a4b-it-qat", task=JSON_TASK), dict(qwen4_against_it="equivalent"),
     "the word is 'equivalent', the rules give better"),
    (dict(model="qwen3.8:27b", task=JSON_TASK), dict(qwen4_against_it=""), "the rules give close to equivalent (ahead)"),
    (dict(model="qwen3.8:27b", task=JSON_TASK), dict(passed="64"), "the rules give better"),
    (dict(model="GPT-6.2 Sol", task=JSON_TASK), dict(qwen4_against_it="better"), "the rules give counts only"),
    (dict(model="qwen3.6:35b-a3b", task="find seeded bugs"), dict(qwen4_against_it="better"), "the rules give counts only"),
    (dict(model="gemma4:26b-a4b-it-qat", task="check claims"), dict(qwen4_against_it="inconclusive"), "the rules give counts only"),
    (dict(quant="UD-IQ4_XS", task=JSON_TASK), dict(passed="60"), "the rules give close to equivalent (ahead) and close to equivalent (behind)"),
    (dict(quant="UD-Q6_K", task=JSON_TASK), dict(qwen4_against_it="better"), "no rule gives a word here"),
    (dict(model="qwen3.8:27b", suite="repository edits", task="hidden test cases"), dict(qwen4_against_it="worse"), "no rule gives a word here"),
    (dict(model="Gemini 4 Carbon (high)"), dict(passed="70", total="72"), "a withheld result has no count"),
    (dict(model="Gemini 4 Carbon (high)"), dict(note=""), "a withheld result has no count and says why"),
    (dict(model="Gemini 4 Carbon (high)"), dict(sessions_valid="14"), "impossible session counts"),
    (dict(model="Grok 4.7", task=JSON_TASK), dict(passed="73"), "73 of 72 does not fit"),
    (dict(model="Grok 4.7", task=JSON_TASK), dict(total="73"), "72 of 73 does not fit"),
    (dict(model="Grok 4.7", task=JSON_TASK), dict(ran_on="moon"), "an unknown place"),
])
def test_a_count_or_a_word_that_the_rules_do_not_give_is_refused(bench, where, change, text):
    edit(bench, TASKS, lambda rows: only(rows, **where).update(change))
    refused(bench, TASKS, text)


@pytest.mark.parametrize("ours,theirs,total,whole,word", [
    (33, 31, 60, True, "equivalent (within two items)"), (31, 33, 60, True, "equivalent (within two items)"),
    (33, 31, 40, True, "equivalent (within two items)"), (33, 31, 39, True, "inconclusive"),
    (24, 22, 24, True, "inconclusive"), (23, 20, 23, True, "counts only"), (24, 21, 24, True, "better"),
    (40, 34, 60, True, "better"), (34, 40, 60, True, "worse"),
    (38, 34, 60, True, "close to equivalent (ahead)"), (34, 38, 60, True, "close to equivalent (behind)"),
    (37, 34, 60, True, "equivalent"), (40, 34, 60, False, "counts only"),
])
def test_the_rules_give_these_words_at_their_edges(ours, theirs, total, whole, word):
    tree = ast.parse((BENCH / "make_charts.py").read_text(encoding="utf-8"))
    wanted = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "_qwen4_word"
              or isinstance(n, ast.Assign) and getattr(n.targets[0], "id", "") == "QWEN4_WORD_FLOOR"]
    names = {}
    exec(compile(ast.Module(wanted, []), "make_charts.py", "exec"), names)
    assert names["_qwen4_word"](ours, theirs, total, whole) == word


# The charts look up single rows of these files. Both files agree in each case here, so only the look-up can refuse it.

def without_the_bench_row(bench, box, device, quant, layers, decode):
    def variants(rows):
        rows.remove(only(rows, quant=quant, box=box, device=device, moe_layers_on_cpu=layers, test="llama-bench", status="ok"))

    def log(rows):
        found = [r for r in rows if r["model"] == "Qwen4-35B-A3B" and (r["quant"], r["box"], r["device"]) == (quant, box, device)
                 and "llama-bench, " in r["condition"]
                 and (f"experts of {layers} layers" in r["condition"] if layers != "0" else "all layers on the GPU" in r["condition"])]
        assert sorted(r["metric"] for r in found) == ["decode", "prefill"] and decode in {r["tok_per_sec"] for r in found}
        for row in found:
            rows.remove(row)
    edit(bench, VARIANTS, variants)
    edit(bench, LOG, log)


def test_a_chart_without_its_one_llama_bench_row_is_refused(bench):
    without_the_bench_row(bench, "box-a", "dgpu-a", "UD-IQ4_XS", "12", "57.8")
    refused(bench, LOG, "0 llama-bench rows", "UD-IQ4_XS decode on box-a/dgpu-a, experts of 12 layers on the CPU; the charts need one")


def test_chart_03_needs_the_memory_of_its_context(bench):
    edit(bench, VARIANTS, lambda rows: only(rows, quant="UD-IQ4_XS", device="both-dgpu", prompt_tokens="30011").update(peak_gpu_memory=""))
    refused(bench, VARIANTS, "chart 03 needs the peak_gpu_memory of one request")


def test_chart_05_states_one_number_of_repetitions(bench):
    place = {"quant": "UD-Q5_K_M", "device": "igpu"}
    edit(bench, VARIANTS, lambda rows: only(rows, **place, test="llama-bench", n_runs="3").update(n_runs="2"))

    def log(rows):
        found = [r for r in rows if r["model"] == "Qwen4-35B-A3B" and all(r[k] == v for k, v in place.items())]
        assert len(found) == 2
        for row in found:
            row["condition"] = row["condition"].replace("llama-bench, 3 repetitions", "llama-bench, 2 repetitions")
            row["n_runs_for_model"] = "2"
    edit(bench, LOG, log)
    refused(bench, LOG, "on box-b/igpu: the captions say ('2026-12-06', '3'), the row says otherwise")


@pytest.mark.parametrize("quant,device,old,place", [
    ("UD-IQ4_XS", "dgpu-a", "2026-12-06", "box-a/dgpu-a"),
    ("UD-IQ4_XS", "both-dgpu", "2026-12-29", "box-a/both-dgpu"),
    ("UD-Q6_K", "dgpu-b", "2026-12-06", "box-b/dgpu-b"),
    ("UD-Q6_K", "igpu", "2026-12-06", "box-b/igpu"),
])
def test_a_bench_run_of_another_day_is_refused(bench, quant, device, old, place):
    def log(rows):
        found = [r for r in rows if (r["model"], r["quant"], r["device"]) == ("Qwen4-35B-A3B", quant, device) and " llama-bench, " in r["condition"]]
        assert found and {r["condition"][:10] for r in found} == {old}
        for row in found:
            row["condition"] = "2026-12-20" + row["condition"][10:]
    edit(bench, LOG, log)
    refused(bench, LOG, f"on {place}: the captions say ('{old}', ")


@pytest.mark.parametrize("box,device,old,new", [("box-a", "both-dgpu", "CUDA", "Vulkan"), ("box-b", "dgpu-b", "Vulkan", "CUDA"),
                                                ("box-b", "igpu", "Vulkan", "CUDA")])
def test_a_run_on_the_backend_of_the_other_box_is_refused(bench, box, device, old, new):
    def log(rows):
        row = next(r for r in rows if (r["model"], r["box"], r["device"]) == ("Qwen4-35B-A3B", box, device))
        assert row["condition"].count(f", {old}; ") == 1
        row["condition"] = row["condition"].replace(f", {old}; ", f", {new}; ")
    edit(bench, LOG, log)
    refused(bench, LOG, f"{new} on {box}; the charts name {old} for it")


def script_edit(bench, old, new):
    script = bench / "make_charts.py"
    text = script.read_text(encoding="utf-8")
    assert text.count(old) == 1, (old, text.count(old))
    script.write_text(text.replace(old, new), encoding="utf-8")


@pytest.mark.parametrize("old,new,places", [
    ('("box-a", "both-dgpu"): ("2026-12-29", "2")', '("box-a", "both-dgpu"): ("2026-12-29", "3")', "dgpu-a, both-dgpu"),
    ('("box-b", "igpu"): ("2026-12-06", "3")', '("box-b", "igpu"): ("2026-12-06", "2")', "dgpu-b, igpu"),
    ('("box-b", "igpu"): ("2026-12-06", "3")', '("box-b", "igpu"): ("2026-12-07", "3")', "dgpu-a, dgpu-b, igpu"),
])
def test_a_caption_for_several_places_needs_one_value(bench, old, new, places):
    script_edit(bench, old, new)
    refused(bench, LOG, f"give one day or one n for {places}, the runs have several")


def test_chart_03_refuses_more_memory_than_both_cards_have(bench):
    edit(bench, VARIANTS, lambda rows: only(rows, quant="UD-IQ4_XS", device="both-dgpu", context="32768", prompt_tokens="30011")
         .update(peak_gpu_memory="31.87 GiB"))
    refused(bench, VARIANTS, "chart 03: 31.87 GiB is more than the 31.857 GiB of both cards of box-a")


def test_a_drafting_speed_vouches_for_its_own_bar_only(bench):
    script_edit(bench, '*_gemma(("auditor bench: same 5-seeded-bug review", "4/5"), ("auditor bench: 5-seeded-bug code review", "5/5 + 4 bonus")),', "20.4, 120.9,")
    result = run(bench)
    assert result.returncode == 1 and "120.9 is not in the CSV record" in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


@pytest.mark.parametrize("old,new,value", [('_drafts["code", "off"]', '_drafts["prose", "off"]', "84.9"),
                                           ('_drafts["code", "on"]', '_drafts["prose", "on"]', "104.4")])
def test_a_drafting_bar_with_the_speed_of_the_other_prompt_is_refused(bench, old, new, value):
    script_edit(bench, old, new)
    result = run(bench)
    assert result.returncode == 1 and f"drafting with MTP, code': {value} is not in the CSV record" in result.stderr, result.stderr


@pytest.mark.parametrize("change", [{"moe_layers_on_cpu": "4"}, {"condition": "2026-12-09 llama-server b12997; context 32768"}])
def test_chart_02_refuses_drafting_pairs_of_another_setting(bench, change):
    def all_four(rows):                 # changed alike in the four rows, so the pairs still agree with each other
        found = [r for r in rows if (r["quant"], r["device"]) == ("UD-Q6_K", "dgpu-b")]
        assert len(found) == 4 and all(r[k] != v for r in found for k, v in change.items())
        for row in found:
            row.update(change)
    edit(bench, "qwen4_mtp.csv", all_four)
    refused(bench, "qwen4_mtp.csv", "chart 02 needs one row of UD-Q6_K, whole on the R9700, for code with MTP off")


def test_chart_03_does_not_take_the_memory_of_another_prompt(bench):
    def move(rows):
        ours = {p: only(rows, quant="UD-IQ4_XS", device="both-dgpu", context="32768", prompt_tokens=p) for p in ("30011", "14011")}
        ours["14011"]["peak_gpu_memory"], ours["30011"]["peak_gpu_memory"] = ours["30011"]["peak_gpu_memory"], ""
    edit(bench, VARIANTS, move)
    refused(bench, VARIANTS, "chart 03 needs the peak_gpu_memory of one request")


def test_chart_03_refuses_a_day_that_its_caption_does_not_say(bench):
    def log(rows):
        found = [r for r in rows if r["model"] == "Qwen4-35B-A3B" and r["device"] == "both-dgpu" and "; prompt of 30011 tokens; " in r["condition"]]
        assert len(found) == 2 and {r["condition"][:10] for r in found} == {"2026-12-29"}
        for row in found:
            row["condition"] = "2026-12-20" + row["condition"][10:]
    edit(bench, LOG, log)
    refused(bench, LOG, "chart 03 says 2026-12-29 for the memory of Qwen4-35B-A3B, the log says ['2026-12-20']")


@pytest.mark.parametrize("which", [0, 1])
def test_chart_03_refuses_a_session_that_the_log_does_not_say(bench, which):
    def log(rows):
        found = [r for r in rows if r["model"] == "Qwen4-35B-A3B" and r["device"] == "both-dgpu" and "; prompt of 30011 tokens; " in r["condition"]]
        assert len(found) == 2 and all("; a desktop session on one of the cards; " in r["condition"] for r in found)
        found[which]["condition"] = found[which]["condition"].replace("a desktop session on one of the cards", "quiet box")
    edit(bench, LOG, log)
    refused(bench, LOG, "chart 03 says that a desktop session was on one of the cards for Qwen4-35B-A3B, a row of the log does not")


def test_the_captions_say_the_day_and_the_repetitions_of_the_qwen4_runs(specs):
    said = {n: " ".join(t for t in json.dumps(specs[n], ensure_ascii=False).split()) for n in (3, 4, 5)}
    assert "context of 32,768 tokens (2026-12-29), with a desktop session on one of the cards." in said[3]
    assert "n=2 on Box A and n=3 on Box B. One card and R9700: 2026-12-06, both cards: 2026-12-29." in said[4]
    assert "decode of 128 tokens, 2026-12-06, llama.cpp b12997 with Vulkan, n=3, MTP off" in said[5]


@pytest.mark.parametrize("change", [
    lambda rows, row: rows.remove(row),
    lambda rows, row: rows.append(dict(row)),
    lambda rows, row: row.update(condition=row["condition"].replace("context 16384", "context 32768")),
], ids=["no row", "two rows", "other context"])
@pytest.mark.parametrize("mtp", ["off", "on"])
def test_chart_02_needs_drafting_off_and_on_alike(bench, change, mtp):
    edit(bench, "qwen4_mtp.csv", lambda rows: change(rows, only(rows, quant="UD-Q6_K", device="dgpu-b", prompt="prose", mtp=mtp)))
    refused(bench, "qwen4_mtp.csv")


# The older pairs of chart 02 and the words that single out the log row of each side. The speeds are the ones that stood in the
# program by hand until 2026-12-31.
GEMMA = "gemma4:31b-it-qat", "gemma4:26b-a4b-it-qat"
ORNITH, CODER, QWEN38 = "Ornith-1.0-35B-A3B-MoE-Q4", "qwen3-coder:30b", "qwen3.8:27b"
OLD_PAIRS = [
    ("18-issue corroborate", (GEMMA[0], "corroborate bench: 16/18", 21.0), (GEMMA[1], "corroborate bench: 18 seeded issues; 18/18", 100.0)),
    ("9.3K-tok artifact", (GEMMA[0], "long-artifact bench: ", 19.0), (GEMMA[1], "long-artifact bench: ", 90.0)),
    ("5-seeded-bug review", (GEMMA[0], "auditor bench: ", 20.4), (GEMMA[1], "auditor bench: ", 80.6)),
    ("spec-decode ngram-mod", (CODER, "--spec-type none", 95.6), (CODER, "--spec-type ngram-mod", 108.1)),
    ("MoE accel (-ngl 8)", (ORNITH, "-ngl 8; STOCK", 115.7), (ORNITH, "-ngl 8; ACCELERATOR", 114.1)),
    ("MoE accel (-ngl 24)", (ORNITH, "-ngl 24; -mmp 0; ", 199.9), (ORNITH, "-ngl 24; MoE-offload ", 188.7)),
    ("one 32GB card", (QWEN38, "a dense 27B split across two 16 GB cards", 21.8), (QWEN38, "; the discrete card", 74.6)),
]
OLD_SIDES = [side for _, *pair in OLD_PAIRS for side in pair]


def _log_row(rows, model, words):
    found = [r for r in rows if r["model"] == model and words in r["condition"]]
    assert len(found) == 1, (model, words, len(found))
    return found[0]


@pytest.mark.parametrize("name,before,after", OLD_PAIRS, ids=[p[0] for p in OLD_PAIRS])
def test_chart_02_draws_each_old_pair_from_its_own_two_rows(specs, name, before, after):
    log = rows_of(BENCH / LOG)
    assert [float(_log_row(log, *side[:2])["tok_per_sec"]) for side in (before, after)] == [before[2], after[2]]
    for half in specs[2]["hconcat"]:
        row, = [r for r in half["data"]["values"] if name in r["change"]]
        assert (row["before"], row["after"]) == (before[2], after[2])


@pytest.mark.parametrize("name,side,model,words,speed",
                         [(name, key, *side) for name, *pair in OLD_PAIRS for key, side in zip(("before", "after"), pair)],
                         ids=[f"{s[2]:g}" for s in OLD_SIDES])
def test_chart_02_follows_the_row_and_no_other_row_with_the_same_speed(bench, name, side, model, words, speed):
    """A new speed in the row reaches its own side of its own pair, and nothing else. Before, the number stood in the program."""
    other = f"{speed + 0.3:.1f}"        # near enough to leave a gain a gain
    edit(bench, LOG, lambda rows: _log_row(rows, model, words).update(tok_per_sec=other))
    script_edit(bench, "\n_verify_against_csv()\n", "\n")      # other charts have some of these speeds by hand, and say so there
    result = run(bench)
    assert result.returncode == 0, result.stderr
    want = {name: [before[2], after[2]] for name, before, after in OLD_PAIRS}
    want[name][side == "after"] = float(other)
    for half in json.loads((bench / "spec2.json").read_text(encoding="utf-8"))["hconcat"]:
        drawn = half["data"]["values"]
        assert [(name in r["change"], key) for r in drawn for key in ("before", "after") if r[key] == float(other)] == [(True, side)]
        for pair, speeds in want.items():
            row, = [r for r in drawn if pair in r["change"]]
            assert [row["before"], row["after"]] == speeds


@pytest.mark.parametrize("change", [lambda rows, row: rows.remove(row), lambda rows, row: rows.append(dict(row)),
                                    lambda rows, row: row.update(box="box-b", device="igpu"),
                                    lambda rows, row: row.update(metric="decode")],
                         ids=["no row", "two rows", "other place", "other metric"])
@pytest.mark.parametrize("model,words,speed", OLD_SIDES, ids=[f"{s[2]:g}" for s in OLD_SIDES])
def test_chart_02_refuses_a_side_without_its_one_row(bench, model, words, speed, change):
    metric = _log_row(rows_of(bench / LOG), model, words)["metric"]
    edit(bench, LOG, lambda rows: change(rows, _log_row(rows, model, words)))
    refused(bench, LOG, f"chart 02 needs one {metric} row of {model} on ")


@pytest.mark.parametrize("old,new", [("18/18 recall", "earlier 18/18 recall, now 15/18"), ("; 4/5", "; not 4/5"), ("5/5 + 4 bonus", "5/50"), ("16/18", "16/180"),
                                     ("; 4/5", "; 4/5 was the earlier result, final score 3/5"),
                                     ("quality parity with 31b", "no quality parity with 31b")])
def test_chart_02_takes_a_result_only_as_a_clause_of_its_own(bench, old, new):
    def change(rows):
        row, = [r for r in rows if r["model"] in GEMMA and old in r["condition"]]
        row["condition"] = row["condition"].replace(old, new)
    edit(bench, LOG, change)
    refused(bench, LOG, "chart 02 needs one generation row of gemma4:")


@pytest.mark.parametrize("old,new", [("16/18", "17/18"), ("18/18 recall", "17/18 recall"), ("; 4/5", "; 3/5"), ("5/5 + 4 bonus", "4/5"),
                                     ("quality parity with 31b", "quality lower than 31b")])
def test_chart_02_refuses_a_result_that_its_note_does_not_say(bench, old, new):
    def change(rows):
        found = [r for r in rows if r["model"] in GEMMA and old in r["condition"]]
        assert len(found) == 1
        found[0]["condition"] = found[0]["condition"].replace(old, new)
    edit(bench, LOG, change)
    refused(bench, LOG, "chart 02 needs one generation row of gemma4:")


@pytest.mark.parametrize("words,faster,said", [("-ngl 8; ACCELERATOR", "115.8", "115.8 after 115.7"), ("-ngl 24; MoE-offload ", "200", "200 after 199.9")])
def test_chart_02_does_not_say_nothing_won_beside_a_faster_build(bench, words, faster, said):
    edit(bench, LOG, lambda rows: _log_row(rows, ORNITH, words).update(tok_per_sec=faster))
    refused(bench, LOG, f"chart 02 says that the accelerator build won nothing at {words.split(';')[0]}, the log has {said}")


def test_chart_02_needs_the_same_prompt_on_both_sides_of_the_drafting_test(bench):
    def change(rows):
        row = _log_row(rows, CODER, "--spec-type ngram-mod")
        assert "same model/prompt as baseline row" in row["condition"]
        row["condition"] = row["condition"].replace("same model/prompt as baseline row", "same model/prompt as baseline row, but the prompt differed")
    edit(bench, LOG, change)
    refused(bench, LOG, "chart 02 needs one generation row of qwen3-coder:30b on box-a/both-dgpu")


# ---------------------------------------------------------------- what the charts plot

@pytest.fixture(scope="module")
def specs(tmp_path_factory):
    copy = tmp_path_factory.mktemp("charts") / "bench"
    copy.mkdir()
    for path in BENCH.iterdir():
        if path.suffix in (".csv", ".jsonl", ".py"):
            shutil.copy(path, copy / path.name)
    (copy / "vl_convert.py").write_text(STAND_IN, encoding="utf-8")
    result = run(copy)
    assert result.returncode == 0, result.stderr
    return {n: json.loads((copy / f"spec{n}.json").read_text(encoding="utf-8")) for n in range(1, 10)}


def rounded(cell, places=0):
    return f"{Decimal(cell).quantize(Decimal(1).scaleb(-places), ROUND_HALF_UP):,}"


PLACE = {"dgpu-b": "Box B · R9700", "igpu": "Box B · 8060S iGPU", "dgpu-a": "Box A · one RTX 5060 Ti", "both-dgpu": "Box A · both RTX 5060 Ti"}


def test_chart_07_plots_each_quant_once_on_each_device_that_ran_it(specs):
    points = [p for facet in specs[7]["vconcat"] for p in facet["data"]["values"]]
    want = set()
    ran = [r for r in ROWS[VARIANTS] if r["test"] == "llama-bench" and r["status"] == "ok"]
    for r in ran:
        fewest = min(int(o["moe_layers_on_cpu"]) for o in ran if (o["quant"], o["device"]) == (r["quant"], r["device"]))
        if int(r["moe_layers_on_cpu"]) == fewest:
            for metric, places in (("decode", 1), ("prefill", 0)):
                cell = r[f"{metric}_tok_per_sec"]
                want.add((r["quant"], float(r["file_gb"]), metric, float(cell), int(r["n_runs"]), fewest, rounded(cell, places), PLACE[r["device"]]))
    assert {(p["quant"], p["gb"], p["metric"], p["tps"], p["n"], p["offload"], p["label"], p["place"]) for p in points} == want
    assert len(points) == len(want) == 28
    assert {p["place"] for p in points} == {"Box B · R9700", "Box B · 8060S iGPU", "Box A · one RTX 5060 Ti",
                                           "Box A · both RTX 5060 Ti"}
    said = " ".join(specs[7]["title"]["subtitle"])
    assert "n=3 on Box B, n=2 on Box A" in said
    assert "Q8_0 on the R9700 (8 layers) and IQ4_XS on one RTX 5060 Ti (12 layers)" in said
    assert "triangles are runs on one of them (2026-12-06), diamonds runs split over both (2026-12-29)" in said


def test_chart_08_plots_every_setting_that_ran_and_names_what_did_not(specs):
    bars = [b for facet in specs[8]["hconcat"][1:] for b in facet["data"]["values"]]
    ran = {(r["quant"], r["moe_layers_on_cpu"]) for r in ROWS[MTP] if r["status"] == "ok"}
    want = [r for r in ROWS[MTP] if (r["quant"], r["moe_layers_on_cpu"]) in ran]
    assert len(bars) == len(want) == 36
    for r in want:
        bar = only(bars, prompt=r["prompt"], mtp=f"MTP {r['mtp']}",
                   setting=" ".join((r["quant"], r["box"], r["device"], r["moe_layers_on_cpu"])))
        assert bar["ran"] == (r["status"] == "ok")
        assert bar["label"] == (rounded(r["tok_per_sec"], 1) if bar["ran"] else
                                {"out of memory": "out of memory",
                                 "aborted at a memory allocation": "aborted, no memory"}[r["status"]])
        assert bar["tps"] == float(r["tok_per_sec"] or 0)
        assert bar["detail"].endswith("n=2" if r["box"] == "box-a" else "n=3")


# sha256 of the specifications of charts 04 to 06. A chart whose data did not change may not change either.
# Chart 04 was corrected on 2026-12-29: the words over it (two files under one tag), which the hash leaves out, and one bar
# label, "35.6  n=1 · ollama", which ran into the next bar. It is "35.6  n=1" now. The same day its two colours got the names of
# the boxes in place of "box-a / dgpu-a" and "box-b / dgpu-b", because three of the four models did not run on one card of Box A.
# The name of Box A has no number of cards: the log says it for one of the four rows only.
# Later on 2026-12-29 chart 04 got two more bars per model, the runs on both cards of Box A and on one, and a new hash with them.
# On 2026-12-30 it got the two LFM2.5 models on both boxes below the four pairs, and a new hash again.
# Later that day charts 04 and 05 got their Qwen4 rows, each with a new hash; the rows themselves are checked against the
# logs further down. Chart 06 got its two Qwen4 bars, the captions that date them, and an offset scale for each group of bars.
# The hash of chart 05 changed once more when a field that nothing drew, the repetitions, left its Qwen4 rows. With that field
# taken out of the old specification as well, the two are equal.
# The hash of chart 04 changed with one sentence under its lower half, about which builds differ.
# On 2026-12-31 the grey of the small text got lighter in every chart: three new hashes. With the old grey put back into the
# new specifications, all three give the hashes from before.
# The same day charts 04 and 05 got colours that a green-blind reader can tell apart, and the legend of chart 05 the names of
# the two GPUs. With the old colours and without the names, the two hashes from before come out again. Chart 04 also got one
# more sentence over it, which its hash leaves out like all words there.
# Chart 06 got new words that day: it shows speeds, and its title spoke of a power study and of watts. With the old words its
# hash from before comes out again.
# Chart 05 also says its title and its conditions in words that need no knowledge of this project; with the old three lines and
# the old title its hash from before comes out again.
UNCHANGED = {4: "2239dbd9699e9a173e627b809023f2ecd6c1207077d6af181ebaacfe00850524",
             5: "f253f0e86f3bebdc80fca4c91c1859066fedd66acb0762a594829f044202e52c",
             6: "f4dbb55120eb4773c6a8d80c0fee5403106553c0584a6803060813d42e25cc39"}


@pytest.mark.parametrize("number", UNCHANGED)
def test_the_older_charts_are_drawn_as_before(specs, number):
    spec = {k: v for k, v in specs[number].items() if number != 4 or k != "title"}
    canonical = json.dumps(spec, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    assert hashlib.sha256(canonical.encode()).hexdigest() == UNCHANGED[number]


def test_chart_02_tells_a_gain_from_the_rest_by_shape_as_well_as_colour(specs):
    """Two colours alone do not reach every reader; and a pair without a change is "not faster", never "slower"."""
    plot = specs[2]["hconcat"][1]
    rows = plot["data"]["values"]
    assert all((r["dir"] == "gain") == (r["after"] > r["before"]) for r in rows)
    before, after = [m for m in plot["layer"] if m["mark"]["type"] == "point"]
    assert [m["encoding"]["x"]["field"] for m in (before, after)] == ["before", "after"]
    assert "color" not in before["encoding"]
    shape, colour = (after["encoding"][k] for k in ("shape", "color"))
    assert shape["field"] == colour["field"] == "dir"
    # the key names a blue dot for a gain and an orange diamond for the rest, in this order
    assert shape["scale"] == {"domain": ["gain", "loss"], "range": ["circle", "diamond"]}
    assert colour["scale"] == {"domain": ["gain", "loss"], "range": ["#4cc9f0", "#ff9f43"]}
    assert "Blue dot = after, faster." in " ".join(specs[2]["title"]["subtitle"])
    rest = sum(r["dir"] == "loss" for r in rows)
    assert f"Orange diamond = after, not faster: {rest} of {len(rows)}." in " ".join(specs[2]["title"]["subtitle"])


def test_chart_07_draws_a_point_with_experts_on_the_cpu_hollow_and_on_no_line(specs):
    for facet in specs[7]["vconcat"]:
        marks = {}
        for layer in facet["layer"]:
            kind = layer["mark"]["type"] + {True: " filled", False: " hollow", None: ""}[layer["mark"].get("filled")]
            marks.setdefault(kind, []).append([t["filter"] for t in layer.get("transform", [])])
        assert marks["point filled"] == [["datum.offload == 0"]]
        assert marks["point hollow"] == [["datum.offload > 0"]]
        assert marks["line"] == [["datum.offload == 0 && datum.place != 'Box A · one RTX 5060 Ti'"]]
        assert set(marks) == {"point filled", "point hollow", "line", "text"}
        assert {p["offload"] for p in facet["data"]["values"]} == {0, 8, 12}


def test_the_qwen4_bar_of_chart_01_is_the_fastest_run_of_the_log(specs, bench):
    fastest = max((r for r in rows_of(BENCH / LOG) if (r["model"], r["metric"]) == ("Qwen4-35B-A3B", "decode")),
                  key=lambda r: float(r["tok_per_sec"]))
    bar = only(specs[1]["hconcat"][1]["data"]["values"], model="Qwen4-35B-A3B")
    assert bar["tps"] == float(fastest["tok_per_sec"])
    said = rounded(fastest["tok_per_sec"], 1)
    text = " ".join(README.split())
    places = {"dgpu-a": "one RTX 5060 Ti", "both-dgpu": "both RTX 5060 Ti", "dgpu-b": "the R9700"}
    assert f"fastest run without multi-token prediction: {said} tok/s with the {fastest['quant']} quant on " \
           f"{places[fastest['device']]} (n={fastest['n_runs_for_model']})" in text
    radeon = max((r for r in rows_of(BENCH / LOG) if (r["model"], r["metric"], r["device"]) == ("Qwen4-35B-A3B", "decode", "dgpu-b")),
                 key=lambda r: float(r["tok_per_sec"]))
    assert f"On the R9700 the best is {rounded(radeon['tok_per_sec'], 1)} with {radeon['quant']} (n={radeon['n_runs_for_model']})" in text
    assert f"Qwen4-35B-A3B stands at {said}," in text
    for name, cell in ((LOG, "tok_per_sec"), (VARIANTS, "decode_tok_per_sec")):
        edit(bench, name, lambda rows: only(rows, **{cell: "93.67"}).update({cell: "94.67"}))
    result = run(bench)
    assert result.returncode == 1 and "Qwen4-35B-A3B: chart 93.67 vs CSV 94.67" in result.stderr


def test_the_protocol_that_chart_08_names_is_in_its_file(specs):
    said = " ".join(specs[8]["title"]["subtitle"])
    for part in ("temperature 0, at most 256 tokens out, llama.cpp b12997", "median of 3 runs",
                 "mean of runs 2 and 3, with a desktop session on one card", "On one card (2026-12-09)", "on both cards (2026-12-29)"):
        assert part in said
    for r in ROWS[MTP]:
        day = "2026-12-29" if r["device"] == "both-dgpu" else "2026-12-09"
        assert r["condition"].startswith(f"{day} llama-server b12997; context 16384; thinking off; temperature 0; "
                                         "at most 256 tokens out; ")
        assert r["condition"].endswith(
            {"dgpu-a": "mean of runs 2 and 3, run 1 was the warm-up; a desktop session held about 1.1 GB of the card",
             "both-dgpu": "mean of runs 2 and 3, run 1 was the warm-up; both cards, a desktop session on one of them"}.get(
                r["device"], "median of runs 1 to 3; state of the box not recorded"))


def test_chart_01_shows_qwen4_and_a_sample_size_on_every_bar(specs):
    bars = specs[1]["hconcat"][1]["data"]["values"]
    assert only(bars, model="Qwen4-35B-A3B")["detail"] == \
        "2× RTX 5060 Ti · 32GB · UD-IQ2_XXS · MoE A3B · MTP off · n=2"
    for bar in bars:                    # the run on one card stands on a line of its own; test_make_charts_cards.py checks it
        assert re.search(r" · n=\d+\Z", bar["detail"]) and "one card" not in bar["detail"], bar["detail"]


def test_chart_01_names_the_eligible_tag_without_a_bar_and_the_reason(specs, bench):
    said = specs[1]["title"]["subtitle"]
    decode = {r["model"] for r in rows_of(BENCH / LOG) if r["metric"] in ("generation", "decode")}
    assert len(decode) - len(specs[1]["hconcat"][1]["data"]["values"]) == 1
    assert [line for line in said if "not plotted" in line] == \
        ["Eligible but not plotted: qwen3.8-flash-next-pruned, a third-party prune of the official build, which is shown."]
    edit(bench, LOG, lambda rows: rows.append(dict(rows[0], model="another", tok_per_sec="12.3")))
    result = run(bench)
    assert result.returncode == 0, result.stderr
    assert "Eligible but not plotted: another, no reason recorded." in \
        json.loads((bench / "spec1.json").read_text(encoding="utf-8"))["title"]["subtitle"]


def test_chart_02_gives_no_mean_over_decode_and_prompt_processing(specs):
    rows = specs[2]["hconcat"][1]["data"]["values"]
    kind = {r["change"]: "prompt processing" if "PREFILL" in r["change"] else "decode" for r in rows}
    said = " ".join(specs[2]["title"]["subtitle"])
    for text, group in ((r"mean of the 8 that improved \((.+?)\): (\S+)%", [r for r in rows if r["delta"] > 0]),
                        (r"mean of the 2 that did not \((.+?)\): (\S+)%", [r for r in rows if r["delta"] <= 0])):
        found = re.search(text, said)
        assert found, said
        assert {found[1]} == {kind[r["change"]] for r in group}
        assert found[2] == f"{sum(r['delta'] for r in group) / len(group):+.1f}"
    assert "same-model tuning, row by row: decode +13.1%, +42.1%, +23.0%   ·   prompt processing -1.4%, -5.6%" in said
    assert {r["dlabel"]: kind[r["change"]] for r in rows if r["group"] == "tune"} == \
        {"+13.1%": "decode", "-1.4%": "prompt processing", "-5.6%": "prompt processing", "+42.1%": "decode", "+23.0%": "decode"}
    assert "+2.0%" not in said and "axes" not in said
    assert "+2.0%" not in README and "so the group has no mean" in " ".join(README.split())


def test_chart_02_takes_its_qwen4_pairs_from_the_logs(specs):
    pairs = {r["change"].split(" · ", 1)[1]: r["delta"] for r in specs[2]["hconcat"][1]["data"]["values"] if r["change"].startswith("Qwen4")}
    bench = [r for r in rows_of(BENCH / "qwen4_variants.csv") if r["quant"] == "UD-IQ4_XS" and r["test"] == "llama-bench" and r["status"] == "ok"]
    one = only(bench, device="dgpu-a", moe_layers_on_cpu="12")
    assert float(one["decode_tok_per_sec"]) == max(float(r["decode_tok_per_sec"]) for r in bench if r["device"] == "dgpu-a")
    both = only(bench, device="both-dgpu")
    want = {"one RTX 5060 Ti → both": (one["decode_tok_per_sec"], both["decode_tok_per_sec"])}
    for prompt in ("code", "prose"):
        off, on = (only(rows_of(BENCH / "qwen4_mtp.csv"), quant="UD-Q6_K", device="dgpu-b", prompt=prompt, mtp=mtp) for mtp in ("off", "on"))
        want[f"R9700 · drafting with MTP, {prompt}"] = (off["tok_per_sec"], on["tok_per_sec"])
    assert pairs == {name: pytest.approx((float(after) / float(before) - 1) * 100) for name, (before, after) in want.items()}
    # A wrong pair of speeds can have the right ratio, so the speeds themselves are compared too.
    speeds = {r["change"].split(" · ", 1)[1]: (r["before"], r["after"]) for r in specs[2]["hconcat"][1]["data"]["values"]
              if r["change"].startswith("Qwen4")}
    assert speeds == {name: (float(before), float(after)) for name, (before, after) in want.items()}
    left = {r["change"].split(" · ", 1)[1]: (r["before"], r["after"]) for r in specs[2]["hconcat"][0]["data"]["values"]
            if r["change"].startswith("Qwen4")}
    assert left == speeds
    for r in specs[2]["hconcat"][1]["data"]["values"]:
        assert r["dlabel"] == f"{(r['after'] - r['before']) / r['before'] * 100:+.1f}%", r["change"]
    # The words beside the pictures give the same numbers.
    prose = " ".join(README.split())
    (one_card, both_cards), (code_off, code_on), (prose_off, prose_on) = want.values()
    gain = {name: f"{pairs[name]:.1f}" for name in pairs}
    names = list(want)
    assert f"The UD-IQ4_XS file ran at {one_card} tok/s on one 16 GB card" in prose
    assert f"at {both_cards} tok/s on both cards on 2026-12-29, with all layers on them: {gain[names[0]]}% more" in prose
    assert (f"from {code_off} to {code_on} tok/s on the code prompt (+{gain[names[1]]}%) and from {prose_off} to {prose_on} "
            f"on the prose prompt (+{gain[names[2]]}%)") in prose
    for r in specs[2]["hconcat"][1]["data"]["values"]:      # the line between the two dots
        assert (r["lo"], r["hi"]) == tuple(sorted((r["before"], r["after"])))
    assert "so this is not the gain from the second card alone" in " ".join(README.split())


def test_no_note_of_chart_02_is_cut_off(specs):
    # The picture cuts a longer line and ends it with three dots; 75 characters were too many, 62 fit.
    rows = specs[2]["hconcat"][0]["data"]["values"]
    assert len(rows) == 10
    assert [r["note"] for r in rows if len(r["note"]) > 62] == []
    assert [r["change"] for r in rows if len(r["change"]) > 62] == []


def test_chart_05_takes_its_qwen4_pairs_from_the_log(specs):
    rows = specs[5]["vconcat"][1]["data"]["values"]
    bench = [r for r in rows_of(BENCH / "qwen4_variants.csv") if r["test"] == "llama-bench" and r["status"] == "ok" and r["box"] == "box-b"]
    assert [r["model"] for r in rows[::2]] == ["UD-IQ4_XS", "UD-Q4_K_M", "UD-Q5_K_M", "UD-Q6_K", "Q8_0*"]
    for discrete, integrated in zip(rows[::2], rows[1::2], strict=True):
        quant = discrete["model"].removesuffix("*")
        # The star marks the one file that the discrete GPU cannot hold whole: 8 layers have their experts on the CPU there.
        fast = only(bench, quant=quant, device="dgpu-b", moe_layers_on_cpu="8" if quant == "Q8_0" else "0")
        slow = only(bench, quant=quant, device="igpu", moe_layers_on_cpu="0")
        assert (discrete["device"], integrated["device"], integrated["model"]) == ("dgpu-b", "igpu", discrete["model"])
        assert (discrete["tps"], integrated["tps"]) == (float(fast["decode_tok_per_sec"]), float(slow["decode_tok_per_sec"]))
        assert discrete["ratio"] == f"{discrete['tps'] / integrated['tps']:.2f}×" and not integrated["ratio"]


@pytest.mark.parametrize("old,new", [
    ('*_ornith(8, "STOCK build", "ACCELERATOR build (tie with stock)"),', "115.7, 199.9,"),     # a prompt-processing row that improved, among the decode rows
    ('for clauses in (("llama.cpp --spec-type none (baseline)",), ("llama.cpp --spec-type ngram-mod", "same model/prompt as baseline row"))',
     'for clauses in (("llama.cpp --spec-type ngram-mod",), ("llama.cpp --spec-type none (baseline)",))'),       # a decode row that lost, among the prompt-processing rows
])
def test_a_mean_that_would_mix_the_two_kinds_is_refused(bench, old, new):
    script = bench / "make_charts.py"
    text = script.read_text(encoding="utf-8")
    assert text.count(old) == 1
    script.write_text(text.replace(old, new), encoding="utf-8")
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith("make_charts: a mean would mix decode and prompt-processing rows: "), result.stderr
    assert "PREFILL" in result.stderr and "images not refreshed" in result.stderr
    assert not list(bench.glob("*.png"))


def test_chart_03_draws_both_units_on_one_axis(specs):
    bars = specs[3]["data"]["values"]
    # What ollama lists, and the smallest and the largest file in GB that it lists like that.
    listed = {"qwen3.6:35b-a3b": ("23", 23, 24), "deepseek-r1:14b": ("9", 8.95, 9.05), "gemma4:12b": ("7.6", 7.55, 7.65)}
    qwen4 = "Qwen4-35B-A3B UD-IQ4_XS"
    assert {b["model"] for b in bars} == {*listed, qwen4}
    # The Qwen4 bar pair is not from the ollama bake-off: the size of the file and the memory are in the variant log.
    ran = only(rows_of(BENCH / "qwen4_variants.csv"), quant="UD-IQ4_XS", device="both-dgpu", context="32768", prompt_tokens="30011")
    used, disk = (only(bars, model=qwen4, kind=kind) for kind in ("VRAM occupied", "weights on disk"))
    assert (disk["gib"], disk["lbl"]) == (pytest.approx(float(ran["file_gb"]) * 1e9 / 2 ** 30), f"{ran['file_gb']} GB")
    assert f"{used['gib']} GiB" == ran["peak_gpu_memory"]
    assert used["lbl"] == f"{ran['peak_gpu_memory']}  ({ran['ram_table_gib']} GiB of the file stay in host RAM)"
    for r in rows_of(BENCH / LOG):
        cards = re.match(r"ollama bake-off; 100% GPU; (\d+)/(\d+) MiB", r["condition"])
        model = r["model"].replace("-q4_K_M", "")
        if not cards or model not in listed:
            continue
        used, disk = (only(bars, model=model, kind=kind) for kind in ("VRAM occupied", "weights on disk"))
        said, small, large = listed.pop(model)
        assert used["gib"] == round((int(cards[1]) + int(cards[2])) / 1024, 1)      # so the memory is GiB
        assert disk["gib"] == pytest.approx(float(said) * 1e9 / 2 ** 30)            # and the file is decimal GB
        assert disk["lbl"] == f"{said} GB"
        numbers = re.fullmatch(r"(\S+) GiB  \(\+(\S+)(?: to (\S+))?, (\S+?)(?: to (\S+))?×\)", used["lbl"])
        assert numbers, used["lbl"]
        value, low, high, least, most = (n and float(n) for n in numbers.groups())
        file = [x * 1e9 / 2 ** 30 for x in (large, small)]
        assert value == used["gib"]
        assert [low, high or low] == [round(value - x, 1) for x in file]
        assert [least, most or least] == [round(value / x, 1) for x in file]
    assert not listed
    x = specs[3]["layer"][0]["encoding"]["x"]
    assert (x["field"], x["title"]) == ("gib", "gibibytes (GiB)")
    for path in (REPO / "docs/measurements.md", BENCH / "README.md"):
        text = " ".join(path.read_text(encoding="utf-8").split())
        assert "occupies **2.0×** its 9 GB" in text and "occupies **1.1× to 1.2×** its 23 GB" in text


def test_chart_07_keeps_every_label_off_the_zero_line(specs):
    for facet in specs[7]["vconcat"]:
        top = facet["layer"][1]["encoding"]["y"]["scale"]["domain"][1]
        for p in facet["data"]["values"]:
            if p["below"]:                                       # its middle is 18 below the point, its height 12
                assert p["tps"] / top * facet["height"] >= 18 + 12, p["label"]
    prompt = specs[7]["vconcat"][1]["data"]["values"]
    assert {p["label"]: p["below"] for p in prompt if p["offload"]} == {"382": False, "449": False}


def test_control_chart_07_keeps_the_other_labels_where_they_were(specs):
    below = sorted(p["label"] for f in specs[7]["vconcat"] for p in f["data"]["values"] if p["below"] and not p["offload"])
    assert below == sorted(["54.3", "49.0", "50.0", "48.3", "46.7", "1,254", "1,202", "1,209", "86.6", "89.5", "2,598"])


def _sizes(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key.lower().endswith("fontsize") and isinstance(value, (int, float)):
                yield value
            yield from _sizes(value)
    elif isinstance(node, list):
        for value in node:
            yield from _sizes(value)


@pytest.mark.parametrize("number", [1, 2, 3, 7, 8, 9])
def test_no_text_of_these_charts_is_set_smaller_than_11(specs, number):
    # They are drawn about 900 wide, the width of a README, so that a size here is a size in pixels there.
    assert min(_sizes(specs[number])) >= 11


# ---------------------------------------------------------------- what the README says

README = (REPO / "docs/measurements.md").read_text(encoding="utf-8")
SECTION = README.split("\n### Qwen4 on the two boxes\n")[1].split("\n### Drafting\n")[0]
NAMES = {"Qwen4-35B-A3B": "Qwen4-35B-A3B {quant}"}
BOX = {"box-a": "Box A", "box-b": "Box B", "cloud": "cloud"}


def model_name(row):
    return NAMES.get(row["model"], row["model"]).format(quant=row["quant"])


def tables():
    """The tables of the section, each a list of rows of cells without the header and the rule under it."""
    found = re.findall(r"(?:^\|.*\n)+", SECTION + "\n", re.M)
    return [[[c.strip() for c in line.strip().strip("|").split("|")] for line in t.splitlines()[2:]] for t in found]


def task(name, **where):
    return only(ROWS[TASKS], task=name, **where)


def timing(measurement, model, quant=None, both=False):
    """One value of the file; the runs on both cards of Box A are asked for by name, so that they never stand in for the others."""
    rows = [r for r in ROWS[TIMINGS] if (r["device"] == "both-dgpu") == both]
    return only(rows, measurement=measurement, model=model, **({"quant": quant} if quant else {}))["value"]


def test_the_context_table_is_the_csv():
    device = {"dgpu-a": "one RTX 5060 Ti", "both-dgpu": "both RTX 5060 Ti", "dgpu-b": "R9700", "igpu": "iGPU"}
    want = []
    for r in ROWS[VARIANTS]:
        if r["test"] != "one request" or r["prompt_tokens"] == "6":
            continue
        row = [f"{BOX[r['box']]}, {device[r['device']]}, {r['quant']}", r["moe_layers_on_cpu"], f"{int(r['context']):,}"]
        if r["status"] == "ok":
            row += [f"{int(r['prompt_tokens']):,}", rounded(r["prefill_tok_per_sec"], 1), rounded(r["decode_tok_per_sec"], 1),
                    r["peak_gpu_memory"] or "not recorded"]
        else:
            row += [r["status"], "", "", ""]
        want.append(row)
    got = tables()[0]
    assert sorted(got) == sorted(want)


def test_the_table_of_the_eight_tasks_is_the_csv():
    single = [r for r in ROWS[TASKS] if r["suite"] == "single pass" and r["qwen4_against_it"] != "withheld"]
    names = list(dict.fromkeys(r["task"] for r in single))
    header = next(line for line in SECTION.splitlines() if line.startswith("| Model | Code from a spec"))
    assert [c.strip().lower() for c in header.strip("|").split("|")][1:] == [n.lower() for n in names]
    want = {}
    for r in single:
        cell = f"{r['passed']}/{r['total']}"
        if r["sessions_valid"] != r["sessions_total"]:
            cell = (f"{r['passed']} counted in the {r['sessions_valid']} valid session of {r['sessions_total']}; "
                    f"{r['total']} planned")
        want.setdefault(f"{model_name(r)}, {BOX[r['ran_on']]}", []).append(cell)
    assert tables()[1] == [[name, *cells] for name, cells in want.items()]


def test_the_table_of_the_tool_loop_is_the_csv():
    name = "version ranges, 48 cases"
    want = {}
    for r in ROWS[TASKS]:
        if r["task"] == name and r["ran_on"] != "cloud":
            want.setdefault(f"{model_name(r)}, {BOX[r['ran_on']]}", {})[r["attempt"]] = r["passed"]
    attempts = ("one shot without a tool", *(f"test tool, seed {n}" for n in (1, 2, 3)))
    assert tables()[2] == [[who, *(cells.get(a, "not recorded") for a in attempts)] for who, cells in want.items()]


def test_the_table_of_the_task_speeds_is_the_csv():
    decode = [r for r in ROWS[TIMINGS] if r["measurement"] == "single-pass tasks, decode"]
    want = []
    for r in decode:
        said = r["condition"].split("; ")
        name = model_name(r) + (", 13 layers on the CPU" if "experts of 13 layers on the CPU" in said
                                else ", all layers on the GPUs" if "all layers on the GPUs" in said else "")
        both = r["device"] == "both-dgpu"
        assert both == ("both cards" in said) and r["condition"].startswith("2026-12-30" if both else "2026-12-09")
        want.append([{("box-b", "dgpu-b"): "Box B, R9700", ("box-a", "both-dgpu"): "Box A, both RTX 5060 Ti", ("box-a", ""): "Box A"}[r["box"], r["device"]], name,
                     r["serving_stack"], r["value"], timing("single-pass tasks, whole request", r["model"], r["quant"], both)])
    assert tables()[3] == want
    assert len(tables()) == 5       # the last one, the chains on Box A, has its own test in test_make_charts_sizes.py


def claims():
    """Every sentence part of the section that holds a measured number, written from the CSV cells."""
    def bench_row(quant, device, layers=None):
        rows = [r for r in ROWS[VARIANTS] if r["test"] == "llama-bench" and (r["quant"], r["device"]) == (quant, device)
                and r["status"] == "ok" and layers in (None, r["moe_layers_on_cpu"])]
        assert len(rows) == 1
        return rows[0]

    def speed(quant, device, metric="decode", layers=None):
        return float(bench_row(quant, device, layers)[f"{metric}_tok_per_sec"])

    def mtp(quant, prompt, on, layers="0"):
        return only(ROWS[MTP], quant=quant, prompt=prompt, mtp=on, moe_layers_on_cpu=layers)

    def gain(quant, prompt):
        return float(mtp(quant, prompt, "on")["tok_per_sec"]) / float(mtp(quant, prompt, "off")["tok_per_sec"])

    def kept(prompt):
        shares = []
        for quant in card:
            r = mtp(quant, prompt, "on")
            shares.append(100 * int(r["drafts_accepted"]) / int(r["drafts_offered"]))
        return f"{min(shares):.0f}% to {max(shares):.0f}%"

    def best(prompt, on):
        return max(float(r["tok_per_sec"]) for r in ROWS[MTP]
                   if r["device"] == "dgpu-a" and (r["prompt"], r["mtp"], r["status"]) == (prompt, on, "ok"))

    def count(name, who, **where):
        r = task(name, **{"quant" if who.startswith("UD-") else "model": who}, **where)
        return int(r["passed"])

    def request(context, prompt):
        return only(ROWS[VARIANTS], device="dgpu-b", context=context, prompt_tokens=prompt)["decode_tok_per_sec"]

    card = ("UD-Q6_K", "UD-Q5_K_M", "UD-Q4_K_M")
    whole = [speed(q, "dgpu-b", "prefill") for q in ("UD-IQ4_XS", *card)]
    small, large = bench_row("UD-IQ4_XS", "dgpu-b"), bench_row("UD-Q6_K", "dgpu-b")
    loss = {d: 100 * (1 - speed("UD-Q6_K", d) / speed("UD-IQ4_XS", d)) for d in ("dgpu-b", "igpu")}
    gains = {p: sorted(gain(q, p) for q in card) for p in ("code", "prose")}
    failed = [r["moe_layers_on_cpu"] for r in ROWS[VARIANTS] if r["test"] == "llama-bench" and r["status"] != "ok"]
    edits, cases, chains = "edits that pass every test", "hidden test cases", "tool-call chains"
    allowed, off = {"attempt": "parallel tool calls allowed"}, {"attempt": "parallel tool calls off"}
    chain = "tool-call chains, one pass over 7 tasks"
    job, load = "one short code job, load included, files not cached", "load, files not cached"
    dense, qwen4, moe = "qwen3.8:27b", "Qwen4-35B-A3B", "qwen3.6:35b-a3b"
    hard, split = "version ranges, 48 cases", "text splitter, 50 cases"
    once, ran_code = {"attempt": "one shot without a tool"}, {"attempt": "one session that could run its code"}
    withheld = task("all eight", model="Gemini 4 Carbon (high)")

    def settings(suite, who, *parts, **where):
        """PARTS stand in the note of every row of the suite and the model."""
        rows = [r for r in ROWS[TASKS] if r["suite"] == suite and r["model"] == who and all(r[k] == v for k, v in where.items())]
        assert rows and all(part in r["note"].split("; ") for r in rows for part in parts), (suite, who, parts)

    def more(who):
        """How many action items Qwen4 has more than WHO; the same for both quants."""
        gap = {count(JSON_TASK, q) - count(JSON_TASK, who) for q in ("UD-Q6_K", "UD-IQ4_XS")}
        assert len(gap) == 1
        return gap.pop()

    gemma, sol, grok, fable = "gemma4:26b-a4b-it-qat", "GPT-6.2 Sol", "Grok 4.7", "Claude Fable 5.2 (low effort)"
    for suite in ("single pass", "repository edits"):
        settings(suite, qwen4, "2026-12-09 llama-server", "thinking off", "temperature 0")
        settings(suite, dense, "2026-12-09 ollama", "thinking off", "temperature 0", quant="q4_K_M")
    settings("single pass", moe, "2026-12-09 ollama", "thinking off", "temperature 0", quant="q4_K_M")
    settings("single pass", gemma, "2026-12-09 ollama", "thinking off", "temperature 0", quant="q4_0")
    for who, effort in ((sol, "high"), (grok, "high"), (fable, "low")):
        settings("single pass", who, "2026-12-09 its own command-line tool", f"effort {effort}", "temperature not recorded")
    settings("repository edits", dense, "edits through aider")
    settings("repository edits", qwen4, "edits through aider")
    for who, program in ((qwen4, "llama-server b12997"), (dense, "llama-server b12997"), (moe, "ollama 0.40.12")):
        rows = [r for r in ROWS[TASKS] if r["suite"] == "tool loop" and r["model"] == who]
        assert {r["quant"] for r in rows} == ({"UD-Q6_K", "UD-IQ4_XS"} if who == qwen4 else {"q4_K_M"})
        for r in rows:
            assert program in r["note"] and "thinking off" in r["note"]
            assert f"temperature {'0.7' if 'seed' in r['attempt'] else '0'}" in r["note"].split("; ")
    settings("tool loop", sol, "effort high")
    settings("tool loop", grok, "effort high")
    others = (dense, moe, gemma, sol, grok, fable)
    assert {count("word problems", who) for who in (*others, "UD-IQ4_XS")} == {6}
    assert [count("format rules", who) for who in others] == [7, 6, 6, 8, 7, 8]
    assert more(grok) == more(fable) == 0
    bench_a = {r["moe_layers_on_cpu"]: r for r in ROWS[VARIANTS] if r["test"] == "llama-bench" and r["quant"] == "UD-IQ4_XS"
               and r["device"] == "dgpu-a"}
    ran = [n for n in bench_a if bench_a[n]["status"] == "ok"]
    assert min(ran, key=int) == "12" and sorted(ran, key=int)[1:] == ["14", "16", "20"]
    assert all(float(bench_a[n][f"{m}_tok_per_sec"]) < float(bench_a["12"][f"{m}_tok_per_sec"])
               for n in ran[1:] for m in ("decode", "prefill"))
    fits = {on: sorted({int(r["moe_layers_on_cpu"]) for r in ROWS[MTP] if (r["device"], r["mtp"], r["status"]) == ("dgpu-a", on, "ok")})
            for on in ("off", "on")}
    assert fits == {"off": [13, 14, 15, 16], "on": [15, 16]}
    pair = {(p, on): only(ROWS[MTP], device="both-dgpu", prompt=p, mtp=on) for p in ("code", "prose") for on in ("on", "off")}
    assert {(r["quant"], r["moe_layers_on_cpu"], r["status"]) for r in pair.values()} == {("UD-IQ4_XS", "0", "ok")}
    both = {q: bench_row(q, "both-dgpu", "0") for q in ("UD-IQ4_XS", "UD-IQ2_XXS")}

    def pair_gain(prompt):
        return f"{float(pair[prompt, 'on']['tok_per_sec']) / float(pair[prompt, 'off']['tok_per_sec']):.2f}×"

    def pair_kept(prompt):
        return f"{100 * int(pair[prompt, 'on']['drafts_accepted']) / int(pair[prompt, 'on']['drafts_offered']):.0f}%"
    decode, request_speed = "single-pass tasks, decode", "single-pass tasks, whole request"
    task_pairs = [(qwen4, "UD-IQ4_XS", " for Qwen4")] + [(m, None, f" for {m}") for m in ("qwen3.6:35b-a3b", "gemma4:26b-a4b-it-qat")]
    two_cards = [f"{timing(request_speed, m, q, True)}{' tok/s' if m == qwen4 else ''} against {timing(request_speed, m, q)}{name}" for m, q, name in task_pairs]
    # The three runs on Box A, by date and cards; test_make_charts_sizes.py holds their table to the same rows.
    box_a = {(r["condition"][:10], r["device"]): r for r in ROWS[TIMINGS] if r["measurement"] == chain and r["box"] == "box-a"}
    two, one, old = (box_a[k] for k in (("2026-12-30", "both-dgpu"), ("2026-12-30", "dgpu-a"), ("2026-12-07", "dgpu-a")))
    assert len(box_a) == 3 and all("parallel tool calls off" in r["condition"] and r["n_runs"] == "3" for r in box_a.values())
    assert all("experts of 12 layers on the CPU" in r["condition"] for r in (one, old)) and "all layers on the GPUs" in two["condition"]
    assert "the card without the desktop session" in one["condition"]
    assert count(edits, "UD-Q6_K") == count(edits, "UD-IQ4_XS")
    assert count(hard, "GPT-6.2 Sol", **ran_code) == count(hard, "Grok 4.7", **ran_code) == 48
    assert {r["passed"] for r in ROWS[TASKS] if r["task"] == split and "seed" in r["attempt"]} == {"50"}
    assert {count(split, who, **once) for who in ("UD-Q6_K", "UD-IQ4_XS", dense)} == {50}
    assert {count("format rules", q) for q in ("UD-Q6_K", "UD-IQ4_XS")} == {8 - 2}
    assert count(hard, dense, attempt="test tool, seed 3") == 0
    return [
        f"from {rounded(small['file_gb'], 1)} GB to {rounded(large['file_gb'], 1)} GB between UD-IQ4_XS and UD-Q6_K",
        f"falls by {loss['dgpu-b']:.0f}% on the R9700 and by {loss['igpu']:.0f}% on the iGPU",
        f"the experts of {bench_row('Q8_0', 'dgpu-b')['moe_layers_on_cpu']} layers on the CPU reads a prompt at "
        f"{speed('Q8_0', 'dgpu-b', 'prefill'):.0f} tok/s on the R9700, where the quants that fit read at "
        f"{min(whole):,.0f} to {max(whole):,.0f}. The iGPU holds Q8_0 whole and reads it at "
        f"{speed('Q8_0', 'igpu', 'prefill'):,.0f}.",
        f"UD-IQ4_XS needs the experts of at least 12 layers on the CPU: of the numbers I tried, 12 was the lowest that ran "
        f"({speed('UD-IQ4_XS', 'dgpu-a', layers='12')} tok/s decode, {speed('UD-IQ4_XS', 'dgpu-a', 'prefill', '12'):.0f} "
        f"tok/s prompt). With 14, 16 and 20 it ran too, slower on both counts; with {' or '.join(failed)} it runs out of memory",
        f"makes the code prompt {gains['code'][0]:.2f}× to {gains['code'][-1]:.2f}× as fast and the prose prompt "
        f"{gains['prose'][0]:.2f}× to {gains['prose'][-1]:.2f}×; on the iGPU the factors are {gain('Q8_0', 'code'):.2f}× and "
        f"{gain('Q8_0', 'prose'):.2f}×",
        f"kept {kept('code')} of its drafts on code and {kept('prose')} on prose",
        "On one card of Box A, MTP ran only with the experts of 15 or 16 layers on the CPU, and without it 13 were enough",
        f"On both cards all layers of UD-IQ4_XS fit with MTP: {pair['code', 'on']['tok_per_sec']} tok/s against "
        f"{pair['code', 'off']['tok_per_sec']} on code and {pair['prose', 'on']['tok_per_sec']} against "
        f"{pair['prose', 'off']['tok_per_sec']} on prose, {pair_gain('code')} and {pair_gain('prose')}, with {pair_kept('code')} and "
        f"{pair_kept('prose')} of the drafts kept",
        "Both cards of Box A together hold all layers of UD-IQ4_XS; its n-gram table stays in the host's RAM, as it does on one card. "
        f"It decodes at {both['UD-IQ4_XS']['decode_tok_per_sec']} tok/s and reads a "
        f"prompt of 4,096 tokens at {speed('UD-IQ4_XS', 'both-dgpu', 'prefill'):,.0f} (2026-12-29), against {speed('UD-IQ4_XS', 'dgpu-a', layers='12')} and "
        f"{speed('UD-IQ4_XS', 'dgpu-a', 'prefill', '12'):.0f} on one card with the experts of 12 layers on the CPU "
        "(2026-12-06).",
        f"{both['UD-IQ2_XXS']['decode_tok_per_sec']} against {speed('UD-IQ2_XXS', 'dgpu-a')} tok/s decode, "
        f"{speed('UD-IQ2_XXS', 'both-dgpu', 'prefill'):,.0f} against {speed('UD-IQ2_XXS', 'dgpu-a', 'prefill'):,.0f} prompt",
        "a desktop session held about 1.1 GB of it",
        f"the gain there is {100 * (best('code', 'on') / best('code', 'off') - 1):.0f}% on code and "
        f"{100 * (best('prose', 'on') / best('prose', 'off') - 1):.0f}% on prose",
        "12 layers on the CPU, which fit on a quiet card, did not fit",
        f"With a prompt of only 6 tokens the R9700 decoded at {request('65536', '6')} tok/s at a context of 65,536 and at "
        f"{request('131072', '6')} at 131,072. I have no such run at a smaller context",
        "the local models with thinking off and at temperature 0, the cloud models through their own command-line tools, where "
        "the temperature is not recorded",
        "q4_K_M for qwen3.8 and qwen3.6 and q4_0 for gemma4, on ollama; Qwen4 ran on llama-server. GPT-6.2 Sol and Grok 4.7 ran "
        "at high effort, Claude Fable 5.2 at low",
        f"Format rules: both quants kept {count('format rules', 'UD-Q6_K')} of 8, as did {moe} and {gemma}; {dense} and Grok 4.7 "
        f"kept {count('format rules', dense)}, GPT-6.2 Sol and Claude Fable 5.2 all 8. Word problems: UD-Q6_K solved "
        f"{count('word problems', 'UD-Q6_K')} of 6 and every other row 6.",
        f"Qwen4 has {more(moe)} items of 72 more than {moe} and {more(gemma)} more than {gemma}, which the rule calls \"better\"; "
        f"{more(dense)} more than {dense}, \"close to equivalent (ahead)\"; and as many as Grok 4.7 and Claude Fable 5.2, "
        "\"equivalent (within two items)\"",
        "recalled 3 of 3 planted facts",
        f"{int(withheld['sessions_total']) - int(withheld['sessions_valid'])} of its {withheld['sessions_total']} sessions left no trace",
        f"so its {count(JSON_TASK, 'GPT-6.2 Sol')} come from the other session alone and cannot be read against the 72 of the others",
        f"both Qwen4 quants got {count(edits, 'UD-Q6_K')} of 6 edits through, {dense} got {count(edits, dense)} of 6",
        f"Of the 95 hidden cases UD-Q6_K passed {count(cases, 'UD-Q6_K')}, UD-IQ4_XS {count(cases, 'UD-IQ4_XS')} and {dense} "
        f"{count(cases, dense)}",
        f"UD-Q6_K finished {count(chains, 'UD-Q6_K', **allowed)} of 7 tool-call chains",
        "2026-12-09, through aider, thinking off, temperature 0; Qwen4 on llama-server, qwen3.8:27b as q4_K_M on ollama",
        f"with them off in a rerun of that one chain, it finished {count(chains, 'UD-Q6_K', **off)} of 7. {dense} finished {count(chains, dense, **allowed)} of 7 without",
        "a matcher for version ranges with 48 hidden cases", "The 0 is a run that printed a tool call",
        "The one-shot column ran at temperature 0 and the seeds at 0.7, all with thinking off. Qwen4 and qwen3.8:27b (q4_K_M) ran "
        "on llama-server, qwen3.6:35b-a3b (q4_K_M) on ollama",
        "GPT-6.2 Sol and Grok 4.7, both at high effort, got 48 of 48 in one session each",
        f"with 50 cases, separated nobody with the tool: every local run got 50. Without it {moe} got "
        f"{count(split, moe, **once)} and the others 50",
        f"pooled over the {timing_n('single-pass tasks, decode')} sessions of each model",
        "On both cards the whole request ran at " + " and ".join([", ".join(two_cards[:2]), two_cards[2]]),
        f"On the R9700, Qwen4 decodes at {timing(decode, qwen4, 'UD-Q6_K')} tok/s against {timing(decode, dense)} for the dense "
        f"{dense}, and its whole request runs at {timing(request_speed, qwen4, 'UD-Q6_K')} against {timing(request_speed, dense)}",
        f"took {timing(chain, qwen4, 'UD-Q6_K')} s with UD-Q6_K and {timing(chain, dense)} s with {dense}",
        f"{timing_n(chain)} repeats, 2026-12-07",
        "UD-IQ4_XS ran the same seven chains on Box A, with parallel calls off",
        f"All {7 * int(one['n_runs'])} chains of each run finished. The two runs of 2026-12-30",
        f"the 12 layers off the CPU, saved {Decimal(one['value']) - Decimal(two['value'])} s of {one['value']}. The one-card run of 2026-12-07",
        f"it took {Decimal(old['value']) - Decimal(one['value'])} s longer",
        f"it took {timing(job, dense)} s with {dense} on ollama and {timing(job, qwen4)} s with Qwen4 on llama-server",
        f"{timing(load, dense)} s and {timing(load, qwen4)} s",
    ]


def timing_n(measurement):
    runs = {r["n_runs"] for r in ROWS[TIMINGS] if r["measurement"] == measurement}
    assert len(runs) == 1
    return runs.pop()


# Numbers of the section that are no measurement of the CSV files, and what they are.
OTHER = {
    "about 3B active parameters": "the model", "On one 16 GB card": "the card", "on one 16 GB card**": "the card",
    "Box A has two RTX 5060 Ti": "the cards", "from one card with 16 GB": "the card",
    "63.64 and 393 for UD-IQ4_XS, 89.13 and 2,612 for UD-IQ2_XXS (from my run notes, not in these files)": "said to be from the notes",
    "at temperature 0 too": "a setting",
    "whose 23 items are one below the floor of 24": "the rules",
    "the experts of 14 layers on the CPU, because 12 leaves no room": "the setting of the server",
    "Qwen4 had the experts of 13 layers on the CPU then": "the setting of the server",
    "except in the failed try with 8 layers": "the state of the box", "In December 2026": "a date",
}


def test_every_number_in_the_prose_is_a_cell_or_a_listed_setting():
    text = re.sub(r"(?:^\|.*\n)+|^!\[.*\n", "\n", SECTION, flags=re.M)          # tables and pictures have their own tests
    text = " ".join(text.split())
    for part in claims():
        assert part in text, part
    for part in (*claims(), *OTHER):
        assert part in text, part
        text = text.replace(part, " ")
    text = re.sub(r"\]\([^)]*\)|`[^`]*`|\d{4}-\d\d-\d\d", " ", text)
    for name in ("UD-IQ4_XS", "UD-IQ2_XXS", "UD-Q6_K", "UD-Q4_K_M", "q4_K_M", "Q8_0", "R9700", "qwen3.8:27b", "qwen3.6:35b-a3b",
                 "gemma4:26b-a4b-it-qat", "GPT-6.2", "Grok 4.7", "Fable 5.2", "Gemini 4", "Qwen4"):
        text = text.replace(name, " ")
    assert re.findall(r"\S*\d\S*", text) == []


def test_the_words_of_the_readme_are_those_of_the_csv():
    text = " ".join(SECTION.split())
    said = {r["model"]: r["qwen4_against_it"] for r in ROWS[TASKS] if r["task"] == JSON_TASK and r["qwen4_against_it"]}
    assert said == {"qwen3.6:35b-a3b": "better", "gemma4:26b-a4b-it-qat": "better", "qwen3.8:27b": "close to equivalent (ahead)",
                    "Grok 4.7": "equivalent (within two items)", "Claude Fable 5.2 (low effort)": "equivalent (within two items)",
                    "GPT-6.2 Sol": "counts only"}
    # Which model gets which word, and with how many items, is one of the claims.
    assert "is the only task where the rule gives better or worse" in text
    assert {r["task"] for r in ROWS[TASKS] if r["qwen4_against_it"] in ("better", "worse")} == {JSON_TASK}
    before = text.index("Such a word is what my scoring rule gives for one scenario, and no verdict on a model.")
    assert before < text.index("| Model | Code from a spec")
    for name, word in (("code from a spec", "equivalent (within two items)"), ("fix a reported fault", "inconclusive")):
        assert {r["qwen4_against_it"] for r in ROWS[TASKS] if r["task"] == name} == {"", word}
    assert not any("carbon" in " ".join(row).lower() for table in tables() for row in table)


def test_every_image_of_bench_is_shown_with_a_description():
    shown = dict((path, alt) for alt, path in re.findall(r"!\[([^\]]*)\]\(\.\./(bench/[^)]+\.png)\)", README))
    assert sorted(shown) == sorted(f"bench/{p.name}" for p in BENCH.glob("*.png"))
    assert all(len(alt) > 60 for alt in shown.values()), shown


def test_the_descriptions_of_the_two_pictures_name_plotted_numbers(specs):
    shown = dict((path, alt) for alt, path in re.findall(r"!\[([^\]]*)\]\(\.\./(bench/[^)]+\.png)\)", README))
    plotted = {7: {p["label"] for f in specs[7]["vconcat"] for p in f["data"]["values"]},
               8: {b["label"] for f in specs[8]["hconcat"][1:] for b in f["data"]["values"]}}
    for number, path in ((7, "bench/07_qwen4_variants.png"), (8, "bench/08_qwen4_mtp.png")):
        exact = re.findall(r"\b\d+\.\d\b", shown[path])
        assert len(exact) >= 6 and set(exact) <= plotted[number]

    def span(device, metric):
        """The slowest and the fastest of the four quants from IQ4_XS to Q6_K."""
        cells = [only(ROWS[VARIANTS], test="llama-bench", device=device, quant=q)[f"{metric}_tok_per_sec"]
                 for q in ("UD-IQ4_XS", "UD-Q4_K_M", "UD-Q5_K_M", "UD-Q6_K")]
        return min(cells, key=float), max(cells, key=float)
    decode = {d: [rounded(cell, 1) for cell in span(d, "decode")] for d in ("dgpu-b", "igpu")}
    prefill = {d: [f"{round(float(cell), -2):,.0f}" for cell in span(d, "prefill")] for d in ("dgpu-b", "igpu")}
    text = shown["bench/07_qwen4_variants.png"]
    assert (f"the R9700 stays between {' and '.join(decode['dgpu-b'])} tokens per second from IQ4_XS to Q6_K, "
            f"the iGPU between {' and '.join(decode['igpu'])}, one RTX") in text
    assert (f"about {' to '.join(prefill['dgpu-b'])} on the R9700, about {' to '.join(prefill['igpu'])} on the iGPU") in text


def test_the_description_of_chart_03_gives_the_units_of_its_labels(specs):
    shown = dict((path, alt) for alt, path in re.findall(r"!\[([^\]]*)\]\(\.\./(bench/[^)]+\.png)\)", README))
    bars = specs[3]["data"]["values"]
    for model in {b["model"] for b in bars}:
        disk, used = (only(bars, model=model, kind=kind)["lbl"].split("  ")[0] for kind in ("weights on disk", "VRAM occupied"))
        assert f"{model} {disk} against {used}" in shown["bench/03_weights_vs_vram.png"]


def test_the_split_of_the_sparse_quants_is_computed_from_the_rows():
    ratio = {}
    for r in ROWS[VARIANTS]:
        if r["test"] == "llama-bench" and r["device"] == "dgpu-b" and r["moe_layers_on_cpu"] == "0":
            other = only(ROWS[VARIANTS], test="llama-bench", device="igpu", quant=r["quant"])
            ratio[r["quant"]] = float(r["decode_tok_per_sec"]) / float(other["decode_tok_per_sec"])
    assert len(ratio) == 4
    low, high = min(ratio, key=ratio.get), max(ratio, key=ratio.get)
    assert (f"the four quants of Qwen4 that fit both GPUs whole decode {ratio[low]:.2f}× to {ratio[high]:.2f}× as fast on the "
            f"discrete GPU. The low end is {low}, on a box that was idle before the runs. The high end is {high}, for which the "
            "state of the box is not recorded.") in " ".join(README.split())
    log = [r for r in rows_of(BENCH / LOG) if r["model"] == "Qwen4-35B-A3B" and r["serving_stack"].startswith("llama.cpp")
           and r["box"] == "box-b"]
    assert all("box idle before the run" in r["condition"] for r in log if r["quant"] == low)
    assert all("state of the box not recorded" in r["condition"] for r in log if r["quant"] == high)


def test_the_dates_of_the_text_are_those_of_the_rows():
    log = [r for r in rows_of(BENCH / LOG) if r["model"] == "Qwen4-35B-A3B"]
    dates = {r["condition"][:10] for r in log}
    both = {r["condition"][:10] for r in log + ROWS[MTP] + ROWS[TIMINGS] if r["device"] == "both-dgpu"}
    for name in (MTP, TIMINGS):
        dates |= {r["condition"][:10] for r in ROWS[name]}
    dates |= {r["note"][:10] for r in ROWS[TASKS] if r["model"] == "Qwen4-35B-A3B"}
    text = " ".join((BENCH / "README.md").read_text(encoding="utf-8").split())
    first = sorted(dates - both)
    assert both == {"2026-12-29", "2026-12-30"}
    assert (f"I ran `Qwen4-35B-A3B` between {first[0]} and {first[-1]} on both boxes, and on {' and '.join(sorted(both))} on both cards of Box A") in text
    pairs = {(r["device"], r["condition"][:10]) for r in log + ROWS[MTP]}
    assert {device for device, day in pairs if day == "2026-12-29"} == {"both-dgpu"} and {day for device, day in pairs if device == "both-dgpu"} == {"2026-12-29"}
    later = [r for r in ROWS[TASKS] if r["note"][:10] > first[-1]]
    assert {(r["suite"], r["model"], r["note"][:10]) for r in later} == {("tool loop", "qwen3.6:35b-a3b", "2026-12-10")}
    assert "the tool loop of qwen3.6:35b-a3b that stands beside it is from 2026-12-10" in text
    assert {r["condition"][:10] for r in log if r["box"] == "box-a"} == {"2026-12-06", "2026-12-29"}
    assert ("The Qwen4 rows of that file on this box are dated 2026-12-06 (one card) and 2026-12-29 (both cards), "
            "the runs of chart 08 2026-12-09 and 2026-12-29") in README


def test_the_counts_of_the_bench_readme_are_those_of_the_log():
    log = rows_of(BENCH / LOG)
    ours = [r for r in log if r["model"] == "Qwen4-35B-A3B"]
    trials = [r for r in log if r not in ours and (r["condition"].startswith("2026-12") or r["source"].startswith("2026-12"))]
    assert {"Agent-Venus-35BA3B", "IteraCoder-27B-v3", "Muse-Glimmer-1.5-30B"} < {r["model"] for r in trials}
    old = [r for r in log if r not in ours and r not in trials]
    stacks = [r["serving_stack"] for r in old]
    text = " ".join((BENCH / "README.md").read_text(encoding="utf-8").split())
    speeds = [float(r["prefill_tok_per_sec"]) / float(r["decode_tok_per_sec"]) for r in ROWS[VARIANTS] if r["prefill_tok_per_sec"]]
    chart11 = {(r["model"], r["device"], r["metric"]): float(r["tok_per_sec"]) for r in log if r["source"] in ("2026-12-29 two-card log", "2026-12-30 two-card log")
               and r["model"] != "Qwen4-35B-A3B"}
    pairs = [speed / chart11[model, device, "decode"] for (model, device, metric), speed in chart11.items() if metric == "prefill"]
    assert (len(pairs), len(chart11), len({model for model, _, _ in chart11})) == (20, 40, 10)
    assert {r["serving_stack"] for r in ours} == {"llama.cpp b12997", "llama-server b12997"}
    assert {r["serving_stack"] for r in trials} == {"llama-server b12997", "llama-server b13696", "llama.cpp b10456", "llama.cpp b10656",
                                                   "ollama 0.40.12"}
    for part in (f"The {len(ours)} rows of `Qwen4-35B-A3B` name", f"the {len(trials)} other rows of December name", f"The {len(old)} older rows of",
                 f"{sum(s.startswith('ollama') for s in stacks)} are ollama-family",
                 f"{sum(s.startswith('llama') for s in stacks)} are `llama.cpp` or `llama-server`, and {stacks.count('')} carry no stack",
                 f"contains {len(log)} data rows and {len({r['model'] for r in log})} distinct tags: "
                 f"{len({r['model'] for r in log if r['metric'] != 'prefill'})} have",
                 f"the record with {len(log)} data rows",
                 f"For Qwen4 the ratio runs from {min(speeds):.0f} to {max(speeds):.0f}, for the ten models of chart 11 "
                 f"from {min(pairs):.0f} to {max(pairs):.0f}."):
        assert part in text, part


# ---------------------------------------------------------------- chart 06, the power study

POWER = "power_undervolt.csv"
QWEN4 = "qwen4:35b-a3b-q4_K_M"


def power_row(rows, metric):
    return only(rows, model=QWEN4, metric=metric)


def power_refused(bench, change, *parts):
    edit(bench, POWER, change)
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith("make_charts: power CSV invalid: "), result.stderr
    assert "Traceback" not in result.stderr
    for part in parts:
        assert part in result.stderr
    assert not list(bench.glob("*.png"))


def test_chart_06_draws_ten_stock_bars_and_qwen4_on_box_b_only(specs):
    box_a, box_b = specs[6]["vconcat"]
    drawn = [[(bar["model"], bar["tok_per_sec"], bar["n"]) for bar in facet["data"]["values"]]
             for box in (box_a, box_b) for facet in box["hconcat"]]
    gemma, dense = "gemma4:26b-a4b-it-qat", "qwen3.8:27b"
    assert [sorted(facet) for facet in drawn] == [
        [(gemma, 106.4, 5), (dense, 23.0, 5)], [(gemma, 4214.0, 5), (dense, 1294.0, 5)],
        [(gemma, 110.0, 5), (dense, 53.5, 5), (QWEN4, 86.9, 5)], [(gemma, 3385.0, 5), (dense, 880.0, 5), (QWEN4, 3036.0, 5)]]
    assert "Qwen4 not measured in this study yet" in box_a["title"]["subtitle"][0]


def test_chart_06_dates_the_qwen4_bars_and_says_that_they_drafted(specs):
    caption = specs[6]["vconcat"][1]["title"]["subtitle"]
    rows = [r for r in rows_of(BENCH / POWER) if r["box"] == "box-b" and r["condition"] == "stock"]
    qwen4 = {(r["date"], r["serving_stack"].split(" over ")[0]) for r in rows if r["model"] == QWEN4}
    others = {(r["date"], r["serving_stack"].split(" over ")[0]) for r in rows if r["model"] != QWEN4}
    (day, server), = qwen4
    (old_day, old_server), = others
    assert caption[1] == (f"Qwen4: {day}, {server}, drafting up to 4 tokens with the MTP head · "
                          f"other bars: {old_day}, {old_server}")


def test_chart_06_gives_every_group_of_bars_its_own_width(specs):
    """With one shared offset scale, three models on Box B got bars as wide as for two, and the bars overlapped."""
    chart = specs[6]
    for level in (chart, *chart["vconcat"]):
        assert level["resolve"]["scale"]["xOffset"] == "independent"
    assert {facet["encoding"]["xOffset"]["field"] for box in chart["vconcat"] for facet in box["hconcat"]} == {"condition"}


@pytest.mark.parametrize("metric", ("decode", "prefill"))
@pytest.mark.parametrize("change", (
    lambda rows, row: rows.remove(row),
    lambda rows, row: row.update(serving_stack="ollama 0.33.2 over Vulkan (RADV GFX1201)"),
    lambda rows, row: row.update(model="qwen4:35b-a3b"),
), ids=("no row", "other server", "other model"))
def test_chart_06_needs_the_two_qwen4_cells(bench, metric, change):
    power_refused(bench, lambda rows: change(rows, power_row(rows, metric)), "the stock bars must be the 10 measured cells", QWEN4)


@pytest.mark.parametrize("model,metric,day", ((QWEN4, "decode", "2026-12-31"), (QWEN4, "prefill", "2026-12-31"),
                                              ("gemma4:26b-a4b-it-qat", "decode", "2026-09-07")))
def test_chart_06_needs_the_day_that_its_caption_names(bench, model, metric, day):
    """The runs fit both days, because it was the later one somewhere on earth; the caption names one."""
    def change(rows):
        only(rows, model=model, metric=metric, box="box-b", condition="stock")["date"] = day
    power_refused(bench, change, f"the caption of chart 06 dates the {model} bars", day)


def test_chart_06_refuses_a_stock_cell_that_nobody_measured(bench):
    def change(rows):
        rows.append(dict(power_row(rows, "decode"), box="box-a", device="both-dgpu", power_cap_w="180", voltage_offset_mv=""))
    power_refused(bench, change)


@pytest.mark.parametrize("metric", ("decode", "prefill"))
def test_chart_06_says_drafting_only_when_the_row_does(bench, metric):
    def change(rows):
        row = power_row(rows, metric)
        assert "drafting up to 4 tokens" in row["notes"]
        row["notes"] = row["notes"].split("; drafting")[0]
    power_refused(bench, change, "the caption says that Qwen4 drafts")


@pytest.mark.parametrize("old, new", (("; drafting up to 4", "; not drafting up to 4"), ("server log)", "server log) was off"),
                                      ("drafting up to 4", "drafting up to 40")))
def test_chart_06_reads_the_whole_note_on_drafting(bench, old, new):
    def change(rows):
        row = power_row(rows, "decode")
        assert old in row["notes"]
        row["notes"] = row["notes"].replace(old, new)
    power_refused(bench, change, "the caption says that Qwen4 drafts")


def test_the_measurements_page_gives_the_qwen4_power_rows_as_published():
    rows = rows_of(BENCH / POWER)
    for metric, name in (("decode", "Qwen4 MoE decode / 256"), ("prefill", "Qwen4 MoE prefill 8k / 32")):
        r = power_row(rows, metric)
        cells = [name, r["n"], r["prompt_tok_per_sec"], r["gen_tok_per_sec"], f"{r['watts_med']} / {r['watts_max']}",
                 r["temp_max_c"], f"{r['sclk_med_mhz']} / {r['sclk_min_mhz']}",
                 {"5/5": "5/5 identical", "n/a (nonce)": "n/a: nonce"}[r["hashes"]]]
        assert README.count("| " + " | ".join(cells) + " |\n") == 1
        day, server = r["date"], r["serving_stack"].split(" over ")[0]
        assert f"ten bars with n=5 each. The two Qwen4 bars are from {day}, on {server} with MTP drafting on." in README
        assert (f"ten stock bars, two of them Qwen4 on Box B from {day}, on {server} and with drafting from the MTP head of its file "
                "on,") in README


# ---------------------------------------------------------------- colours that every reader can tell apart
# Machado, Oliveira and Fernandes (2009), full strength, on linear RGB.
SIGHT = {
    "full": ((1, 0, 0), (0, 1, 0), (0, 0, 1)),
    "red-blind": ((0.152286, 1.052583, -0.204868), (0.114503, 0.786281, 0.099216), (-0.003882, -0.048116, 1.051998)),
    "green-blind": ((0.367322, 0.860646, -0.227968), (0.280085, 0.672501, 0.047413), (-0.011820, 0.042940, 0.968881)),
    "blue-blind": ((1.255528, -0.076749, -0.178779), (-0.078411, 0.930809, 0.147602), (0.004733, 0.691367, 0.303900)),
}


def _seen(colour, sight):
    """The colour in OKLab, as a reader with this sight gets it."""
    linear = [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4
              for c in (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))]
    r, g, b = (min(1, max(0, sum(m * c for m, c in zip(row, linear)))) for row in SIGHT[sight])
    l, m, s = (x ** (1 / 3) for x in (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b,
                                      0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b,
                                      0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b))
    return (0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s)


def _closest_pair(colours, sight):
    return min(100 * math.dist(_seen(a, sight), _seen(b, sight)) for a, b in itertools.combinations(colours, 2))


def _ranges(spec):
    """Every list of colours that a colour scale of the picture draws with."""
    if isinstance(spec, dict):
        for channel in ("color", "fill", "stroke"):
            colour = spec.get(channel)
            if isinstance(colour, dict) and "range" in (colour.get("scale") or {}):
                yield tuple(colour["scale"]["range"])
    for part in spec.values() if isinstance(spec, dict) else spec if isinstance(spec, list) else ():
        yield from _ranges(part)


@pytest.mark.parametrize("sight", SIGHT)
@pytest.mark.parametrize("number", [2, 4, 5])
def test_side_by_side_colours_stay_apart_for_every_reader(specs, number, sight):
    ranges = set(_ranges(specs[number]))
    assert ranges
    for colours in ranges:
        assert _closest_pair(colours, sight) >= 16, colours


def test_the_colour_measure_finds_the_pair_that_was_too_close():
    assert _closest_pair(["#7f8794", "#199e70"], "green-blind") < 6 < 13 < _closest_pair(["#7f8794", "#199e70"], "full")
    assert _closest_pair(["#000000", "#ffffff"], "full") == pytest.approx(100, abs=0.1)


@pytest.mark.parametrize("channel", ["color", "fill", "stroke"])
def test_the_walk_finds_a_colour_scale_in_every_channel(channel):
    scale = {"encoding": {channel: {"field": "side", "scale": {"range": ["#000000", "#ffffff"]}}}}
    assert list(_ranges({"vconcat": [{"layer": [scale]}]})) == [("#000000", "#ffffff")]
