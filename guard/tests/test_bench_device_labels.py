"""The device labels of `bench/local_model_throughput.csv` against what one card can hold.

The chart gate compares model and speed only. Nine rows said "one card" from August to December 2026 although the file is larger than the
card, or the row itself records a placement on two. The sizes below are decimal GB.
"""

import csv
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
README = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
NOTES = " ".join((REPO / "bench" / "README.md").read_text(encoding="utf-8").split())
CARD_GB = 16311 * 1024 ** 2 / 1e9  # what the driver reports for one RTX 5060 Ti 16 GB, before its own reserve
# File sizes: the first group is in the root README or in the log, the second I read on Box A on 2026-12-29.
SIZES = {
    "LFM2.5-8B-A1B": 5.2, "Ornith-1.0-9B": 5.6, "gemma4:12b": 7.6, "deepseek-r1:14b": 9.0, "Ornith-1.0-35B": 21.0,
    "Ornith-1.0-35B-A3B-MoE-Q4": 21.0, "Qwen4-35B-A3B": 23.4, "Muse-Glimmer-1.5-30B": 18.0,
    "gemma4:26b-a4b-it-qat": 15.63, "qwen3.8:27b": 17.11, "qwen3-coder:30b": 18.56, "gemma4:31b-it-qat": 18.85,
}
NO_SIZE_ON_RECORD = {"Qwythos-9B"}
PARTLY_IN_HOST_RAM = re.compile(r"on the CPU|in host RAM|-ngl \d+")
TWO_CARDS = re.compile(r"\b\d+/([1-9]\d*) MiB")


def rows():
    with open(REPO / "bench" / "local_model_throughput.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def impossible(row):
    """Why this row cannot have run on one 16 GB card, or an empty text."""
    if (row["box"], row["device"]) != ("box-a", "dgpu-a"):
        return ""
    if TWO_CARDS.search(row["condition"]):
        return "the row records memory on both cards"
    if row["model"] in NO_SIZE_ON_RECORD:
        return ""
    if row["model"] not in SIZES:
        return "no file size on record"
    if SIZES[row["model"]] > CARD_GB and not PARTLY_IN_HOST_RAM.search(row["condition"]):
        return f"{SIZES[row['model']]} GB of weights on a card of {CARD_GB:.2f} GB"
    return ""


def test_no_row_says_one_card_for_what_one_card_cannot_hold():
    log = rows()
    assert len([r for r in log if r["device"] == "dgpu-a"]) > 20
    assert [(r["model"], r["tok_per_sec"], impossible(r)) for r in log if impossible(r)] == []


@pytest.mark.parametrize("model,condition,why", [
    ("gemma4:31b-it-qat", "corroborate bench", "18.85 GB of weights"),
    ("qwen3.8:27b", "cross-box comparison", "17.11 GB of weights"),
    ("gemma4:12b", "100% GPU; 8793/763 MiB", "on both cards"),
    ("a-new-model", "", "no file size on record"),
])
def test_the_rule_finds_a_wrong_label(model, condition, why):
    row = {"model": model, "condition": condition, "box": "box-a", "device": "dgpu-a"}
    assert why in impossible(row)
    assert impossible(row | {"device": "both-dgpu"}) == ""


def test_a_model_that_is_partly_in_host_ram_may_be_on_one_card():
    row = {"model": "Muse-Glimmer-1.5-30B", "condition": "a part of the model on the CPU", "box": "box-a", "device": "dgpu-a"}
    assert impossible(row) == "" and impossible(row | {"condition": ""})


def test_each_corrected_row_gives_its_reason_and_the_pages_count_them():
    log = rows()
    moved = [r for r in log if "device corrected dgpu-a->both-dgpu 2026-12-29" in r["condition"]]
    withdrawn = [r for r in log if "device dgpu-a withdrawn 2026-12-29" in r["condition"]]
    assert len(moved) == 8 and {r["device"] for r in moved} == {"both-dgpu"}
    assert [(r["model"], r["tok_per_sec"], r["device"]) for r in withdrawn] == [("qwen3-coder:30b", "35.6", "")]
    assert [r for r in log if not r["device"]] == withdrawn
    assert "Nine rows of the log had the label `dgpu-a` wrongly. Eight now say `both-dgpu`." in README
    assert "`qwen3-coder:30b` at 35.6 tok/s, has no device any more" in README
    assert "`device` is blank in one row, `qwen3-coder:30b` at 35.6 tok/s" in NOTES and "I corrected nine rows" in NOTES


def test_the_two_card_figures_of_the_page_come_from_the_log():
    two = [r for r in rows() if r["device"] == "both-dgpu" and r["metric"] in ("generation", "decode")]
    dense = [float(r["tok_per_sec"]) for r in two if r["model"] in ("gemma4:31b-it-qat", "qwen3.8:27b")]
    sparse = [float(r["tok_per_sec"]) for r in two if r["model"].startswith(("qwen3-coder", "qwen3.6:35b", "Ornith-1.0-35B", "GLM"))]
    assert f"~{min(sparse):.0f}\u2013{max(sparse):.0f} tok/s" in README
    assert f"those of the two dense ones at {min(dense):.0f}\u2013{max(dense):.0f}" in README
    for model in ("qwen3-coder:30b", "gemma4:31b-it-qat", "qwen3.8:27b"):
        assert re.search(rf"`{re.escape(model)}` \({SIZES[model]}( GB)?\)", README), model


def test_the_pair_of_the_coder_is_not_read_as_a_faster_box():
    log = rows()
    both = [r for r in log if (r["model"], r["box"], r["device"], r["tok_per_sec"]) == ("qwen3-coder:30b", "box-a", "both-dgpu", "128.1")]
    assert len(both) == 1 and both[0]["serving_stack"] == "ollama" and both[0]["condition"].startswith("2026-08-21")
    assert "One day earlier the same tag gave 128.1 there on both cards, also with ollama, so this pair does not show that Box B is faster." in README
    charts = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    assert "one day earlier the same tag reached 128.1 there on both cards. Do not read its pair as Box B being faster." in charts
    assert "Box B is faster in every pair" not in README and "the Box B card is faster in every pair" not in README


def test_the_old_claim_about_one_card_does_not_come_back():
    assert "ran on one card (`device=dgpu-a`)" not in README and "one-card placement is a measured run property" not in README
