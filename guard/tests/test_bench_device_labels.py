"""The device labels of `bench/local_model_throughput.csv` against what one card can hold.

The chart gate compares model and speed only. Nine rows said "one card" from August to December 2026 although the file is larger than the
card, or the row itself records a placement on two. The sizes below are decimal GB.
"""

import csv
import re
from collections import Counter
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
README = " ".join((REPO / "docs/measurements.md").read_text(encoding="utf-8").split())
NOTES = " ".join((REPO / "bench" / "README.md").read_text(encoding="utf-8").split())
CARD_GB = 16311 * 1024 ** 2 / 1e9  # what the driver reports for one RTX 5060 Ti 16 GB, before its own reserve
# File sizes: the first group is in docs/measurements.md or in the log, the second I read on Box A on 2026-12-29.
SIZES = {
    "LFM2.5-8B-A1B": 5.2, "LFM2.5-24B-A2B": 14.53, "Ornith-1.0-9B": 5.6, "gemma4:12b": 7.6, "deepseek-r1:14b": 9.0, "Ornith-1.0-35B": 21.0,
    "Ornith-1.0-35B-A3B-MoE-Q4": 21.0, "GLM-4.7-Flash-GGUF": 18.31, "qwen3.6:35b-a3b-q4_K_M": 23.94, "Qwen4-35B-A3B": 23.4, "Muse-Glimmer-1.5-30B": 15.69,
    "gemma4:26b-a4b-it-qat": 15.63, "qwen3.8:27b": 17.11, "qwen3-coder:30b": 18.56, "gemma4:31b-it-qat": 18.85,
}
NO_SIZE_ON_RECORD = {"Qwythos-9B"}
# A whole clause of `condition` has to say it, so that "zero layers on the CPU" or "nothing in host RAM" does not count.
PARTLY_IN_HOST_RAM = re.compile(r"experts of [1-9]\d* layers on the CPU|a part of the model on the CPU|n-gram table in host RAM")
LAYERS = {"Ornith-1.0-35B-A3B-MoE-Q4": 40}  # block_count in the header of the file; `-ngl` below it leaves layers in host RAM
TWO_CARDS = re.compile(r"\b\d+/([1-9]\d*) MiB")
BOTH_CARDS = re.compile(rf"{TWO_CARDS.pattern}|\b(on|across|used) both (cards|dGPUs)\b|\btwo 16 GB cards\b"
                        r"|(?:^|; )both cards(?:, 64 GB of host RAM)?(?:;|$)")


def rows():
    with open(REPO / "bench" / "local_model_throughput.csv", newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def partly_in_host_ram(row):
    clauses = row["condition"].split("; ")
    if "100% GPU" in row["condition"]:
        return False
    layers = [int(c[5:]) for c in clauses if re.fullmatch(r"-ngl \d+", c)]
    return any(PARTLY_IN_HOST_RAM.fullmatch(c) for c in clauses) or any(n < LAYERS.get(row["model"], 0) for n in layers)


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
    if SIZES[row["model"]] > CARD_GB and not partly_in_host_ram(row):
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
    row = {"model": "GLM-4.7-Flash-GGUF", "condition": "a part of the model on the CPU", "box": "box-a", "device": "dgpu-a"}
    assert impossible(row) == "" and impossible(row | {"condition": ""})
    ornith = row | {"model": "Ornith-1.0-35B-A3B-MoE-Q4", "condition": "llama.cpp pp2048; -ngl 24; -mmp 0"}
    assert impossible(ornith) == "" and impossible(row | {"condition": "-ngl 24"}), "the second has no layer count on record"


@pytest.mark.parametrize("condition", [
    "100% GPU; zero layers on the CPU", "nothing on the CPU", "no part in host RAM", "experts of 0 layers on the CPU", "-ngl 999", "-ngl 40",
    "100% GPU; -ngl 24", "100% GPU; a part of the model on the CPU"])
def test_words_that_put_nothing_in_host_ram_are_no_excuse(condition):
    for model in ("gemma4:31b-it-qat", "Ornith-1.0-35B-A3B-MoE-Q4"):
        assert "GB of weights" in impossible({"model": model, "condition": condition, "box": "box-a", "device": "dgpu-a"})


def test_a_row_says_both_cards_only_where_it_records_them():
    """A file that is too large for one card can also lie partly in host RAM, so its size alone does not give the second card."""
    both = [r for r in rows() if r["device"] == "both-dgpu"]
    assert len(both) > 8 and [(r["model"], r["tok_per_sec"]) for r in both if not BOTH_CARDS.search(r["condition"])] == []
    assert not BOTH_CARDS.search("18.85 GB of weights cannot fit one 16 GiB 5060 Ti; the placement of this run was not recorded")


def test_each_corrected_row_gives_its_reason_and_the_pages_count_them():
    log = rows()
    moved = [r for r in log if "device corrected dgpu-a->both-dgpu 2026-12-29" in r["condition"]]
    withdrawn = [r for r in log if "device dgpu-a withdrawn 2026-12-29" in r["condition"]]
    assert len(moved) == 3 and {r["device"] for r in moved} == {"both-dgpu"}
    assert Counter(r["model"] for r in withdrawn) == {"gemma4:31b-it-qat": 4, "qwen3.8:27b": 1, "qwen3-coder:30b": 1}
    assert all("the placement of this run was not recorded" in r["condition"] for r in withdrawn)
    assert [r for r in log if not r["device"]] == withdrawn
    assert "Nine rows of the log had the label `dgpu-a` wrongly. Three now say `both-dgpu`, because their notes record both cards." in README
    assert ("The other six have no device any more: four of `gemma4:31b-it-qat`, one of `qwen3.8:27b` and `qwen3-coder:30b` at 35.6 tok/s."
            in README)
    assert ("`device` is blank in six rows, four of `gemma4:31b-it-qat`, one of `qwen3.8:27b` and one of `qwen3-coder:30b`" in NOTES
            and "I corrected nine rows" in NOTES)


def test_the_two_card_figures_of_the_page_come_from_the_log():
    decode = [r for r in rows() if r["box"] == "box-a" and r["metric"] in ("generation", "decode")]
    two = [r for r in decode if r["device"] == "both-dgpu"]
    dense, nowhere = ([float(r["tok_per_sec"]) for r in decode if r["device"] == device and r["model"] in ("gemma4:31b-it-qat", "qwen3.8:27b")]
                      for device in ("both-dgpu", ""))
    sparse = [float(r["tok_per_sec"]) for r in two if r["model"].startswith(("qwen3-coder", "qwen3.6:35b", "Ornith-1.0-35B", "GLM"))]
    assert f"~{min(sparse):.0f}\u2013{max(sparse):.0f} tok/s" in README
    # The one row of August among them, which the range alone would let drift.
    old = [r["tok_per_sec"] for r in two if r["model"] == "qwen3.8:27b" and not r["source"].startswith("2026-12-29")]
    assert old == ["21.8"] and "21.8 \u2192 74.6 tok/s" in README
    assert len(dense) == 5 and f"those of the two dense models at ~{min(dense):.0f}\u2013{max(dense):.0f}." in README
    assert (f"The other Box A rows of the two dense models, at {min(nowhere):.0f}\u2013{max(nowhere):.0f}, have no recorded placement." in README)
    for model in ("qwen3-coder:30b", "gemma4:31b-it-qat", "qwen3.8:27b"):
        assert re.search(rf"`{re.escape(model)}` \({SIZES[model]}( GB)?\)", README), model


def test_the_pair_of_the_coder_is_not_read_as_a_faster_box():
    log = rows()
    both = [r for r in log if (r["model"], r["box"], r["device"], r["tok_per_sec"]) == ("qwen3-coder:30b", "box-a", "both-dgpu", "128.1")]
    assert len(both) == 1 and both[0]["serving_stack"] == "ollama" and both[0]["condition"].startswith("2026-08-21")
    assert "One day earlier the same tag gave 128.1 there on both cards, also with ollama, so this pair does not show that Box B is faster." in README
    charts = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    # Since 2026-12-29 chart 04 shows the run on both cards beside the other two, so the picture itself says it.
    now = [r["tok_per_sec"] for r in log if (r["model"], r["device"], r["source"]) == ("qwen3-coder:30b", "both-dgpu", "2026-12-29 two-card ollama log")]
    assert len(now) == 1 and f'{{"model": "qwen3-coder:30b", "side": "Box A · both RTX 5060 Ti", "tps": {float(now[0])},' in charts
    drawn = " ".join(re.findall(r'^ +"([^"]*)",?$', charts.split("panel4 = ")[1].split("\npanel5 = ")[0], re.M))
    assert "The files of the other three do not fit one card, and where these runs were placed was not recorded." in drawn
    assert ("qwen3-coder:30b reached 128.1 one day before its grey bar, on both cards: do not read its August pair as Box B being faster." in drawn)
    assert "Box B is faster in every pair" not in README and "the Box B card is faster in every pair" not in README


def test_the_legend_of_chart_04_says_both_cards_only_for_the_rows_that_record_them():
    """Of the four rows of August on Box A one is labelled as on one card and three have no device, so their legend can name the box only."""
    charts = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    panel = charts.split("\np4 = [\n")[1].split("\npanel5 = ")[0]
    sides = set(re.findall(r'"side": "(Box A[^"]*)"', panel))
    assert sides == {"Box A · August 2026", "Box A · one RTX 5060 Ti", "Box A · both RTX 5060 Ti"}
    assert '"domain": SIDES4' in panel and 'SIDES4 = ["Box A · August 2026", "Box A · one RTX 5060 Ti", ' in charts
    shown = {(r["model"], r["device"]) for r in rows() if r["box"] == "box-a" and r["condition"].startswith("2026-08-22 cross-box")
             and f'"model": "{r["model"]}"' in panel}
    assert shown == {("gemma4:26b-a4b-it-qat", "dgpu-a"), ("gemma4:31b-it-qat", ""), ("qwen3-coder:30b", ""), ("qwen3.8:27b", "")}
    assert "gemma4:26b is labelled as on one card." in panel
    for cards, device in (("both", "both-dgpu"), ("one", "dgpu-a")):
        drawn = {(m, float(v)) for m, v in re.findall(rf'"model": "([^"]*)", "side": "Box A · {cards} RTX 5060 Ti", "tps": ([\d.]+)', panel)}
        logged = {(r["model"], float(r["tok_per_sec"])) for r in rows() if r["source"] == "2026-12-29 two-card ollama log" and r["device"] == device}
        assert len(drawn) == 4 and drawn == {(m, v) for m, v in logged if m in {m for m, _ in shown}}
    assert "On one card a part of each of the four models was on the CPU." in panel


def test_the_old_claim_about_one_card_does_not_come_back():
    assert "ran on one card (`device=dgpu-a`)" not in README and "one-card placement is a measured run property" not in README
