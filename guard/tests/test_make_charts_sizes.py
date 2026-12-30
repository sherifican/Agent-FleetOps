"""The file size and the card memory in the bars of chart 01, and the LFM2.5 pictures under chart 04.

The run tests start the real script on a copy of the shipped data, with a stand-in for the renderer. What they expect is read
from the CSV files by this file, and the memory of the cards is written here a second time on purpose.
"""
import csv
import json
import re

import pytest

from test_make_charts_trials import BENCH, REPO, make_copy, rows_of, run

LOG, SIZES, TIMINGS = "local_model_throughput.csv", "model_file_sizes.csv", "qwen4_timings.csv"
POOL = {("box-a", "dgpu-a"): (16, "16 GB"), ("box-a", "both-dgpu"): (32, "32 GB"), ("box-b", "dgpu-b"): (32, "32 GB"),
        ("box-b", "igpu"): (131, "122 GiB shared with the CPU")}
LFM = ("LFM2.5-8B-A1B", "LFM2.5-24B-A2B")
PLACES = {("box-a", "dgpu-a"): "one card", ("box-a", "both-dgpu"): "both cards", ("box-b", "dgpu-b"): "R9700"}
ALIAS = {"qwen3.6:35b-a3b": "qwen3.6:35b-a3b-q4_K_M"}  # the tag of the log, where the bar has a shorter name
RUNS = ("2026-12-29 two-card log", "2026-12-30 two-card log", "2026-12-30 R9700 llama-bench log")


def edit(bench, name, change):
    path = bench / name
    rows = rows_of(path)
    columns, before = list(rows[0]), [dict(row) for row in rows]
    change(rows)
    assert rows != before, "the planted fault changed nothing"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, columns, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)


def refused(bench, text):
    result = run(bench)
    assert result.returncode == 1 and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def size(rows, model):
    return next(r for r in rows if r["model"] == model)


def lfm_rows():
    return {(r["model"], r["metric"], PLACES[r["box"], r["device"]]): r for r in rows_of(BENCH / LOG) if r["model"] in LFM and r["source"] in RUNS}


@pytest.fixture
def bench(tmp_path):
    return make_copy(tmp_path)


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    copy = make_copy(tmp_path_factory.mktemp("sizes"))
    result = run(copy)
    assert result.returncode == 0, result.stderr
    return {number: json.loads((copy / f"spec{number}.json").read_text(encoding="utf-8")) for number in (1, 4)}


def bars_of(spec):
    """The rows of the picture that carry a size, wherever the drawing keeps them."""
    if isinstance(spec, dict):
        rows = spec.get("values")
        if isinstance(rows, list) and rows and isinstance(rows[0], dict) and "size" in rows[0]:
            return rows
    for part in spec.values() if isinstance(spec, dict) else spec if isinstance(spec, list) else ():
        found = bars_of(part)
        if found:
            return found
    return None


def test_every_bar_gives_the_size_of_its_file_and_the_memory_of_its_cards(drawn):
    sizes, log, bars = {r["model"]: r for r in rows_of(BENCH / SIZES)}, rows_of(BENCH / LOG), bars_of(drawn[1])
    assert len(bars) == 25 and {b["model"] for b in bars} == set(sizes), "a bar with no size, or a size with no bar"
    said = {}
    for bar in bars:
        row = sizes[bar["model"]]
        runs = [r for r in log if r["model"] in (bar["model"], ALIAS.get(bar["model"])) and r["metric"] != "prefill" and float(r["tok_per_sec"]) == float(bar["tps"])]
        places = {(r["box"], r["device"]) for r in runs}
        assert len(places) == 1, (bar["model"], places)
        assert row["box"] in ("both", *(box for box, _ in places)), (bar["model"], row["box"], places)
        quants = {r["quant"].lower() for r in runs}
        assert quants in ({row["quant"].lower()}, {""}), (bar["model"], quants)
        want = {(f"{float(row['file_gb']):.1f} GB" if row["file_gb"] else "size not recorded") + " / "
                + (POOL[place][1] if place in POOL else "card not recorded")
                + (", a part in host RAM" if "stays in host RAM" in row["note"] else "") for place in places}
        assert {bar["size"]} == want, (bar["model"], bar["size"], want)
        said[bar["model"]] = bar["size"]
    assert (said[LFM[0]], said[LFM[1]]) == ("5.2 GB / 32 GB", "14.5 GB / 32 GB")
    assert said["gemma4:12b"] == "7.6 GB / 16 GB" and said["Qwen4-35B-A3B"] == "23.4 GB / 32 GB, a part in host RAM"
    assert sorted(m for m, text in said.items() if text.startswith("size not recorded")) == sorted(m for m, r in sizes.items() if not r["file_gb"])


def test_the_size_is_drawn_once_for_each_bar(drawn):
    """Inside the bar where it has room, else after the speed: three layers, whose conditions leave out no bar and take none twice."""
    text = json.dumps(drawn[1])
    assert len(re.findall(r'"text": ?\{"field": ?"size"\}', text)) == 3
    for bar in bars_of(drawn[1]):
        shown = [bool(bar["inside"]), not bar["inside"] and bar["tps"] < 99.95, not bar["inside"] and bar["tps"] >= 99.95]
        assert shown.count(True) == 1
    for rule in ("datum.inside", "!datum.inside && datum.tps < 99.95", "!datum.inside && datum.tps >= 99.95"):
        assert json.dumps({"filter": rule}) in text


def test_no_file_is_larger_than_the_memory_unless_the_note_says_where_the_rest_was():
    sizes, best = {r["model"]: r for r in rows_of(BENCH / SIZES)}, {}
    for r in rows_of(BENCH / LOG):
        if r["metric"] != "prefill" and float(r["tok_per_sec"]) > float(best.get(r["model"], {"tok_per_sec": 0})["tok_per_sec"]):
            best[r["model"]] = r
    larger = [m for m, r in best.items() if m in sizes and sizes[m]["file_gb"] and (r["box"], r["device"]) in POOL
              and float(sizes[m]["file_gb"]) > POOL[r["box"], r["device"]][0]]
    assert larger == ["Agent-Venus-35BA3B"] and "stays in host RAM" in sizes[larger[0]]["note"]


@pytest.mark.parametrize("change,text", [
    (lambda rows: rows.remove(size(rows, "gemma4:12b")), "gemma4:12b has a bar in chart 01 and no row here"),
    (lambda rows: rows.append(dict(size(rows, "gemma4:12b"))), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, "gemma4:12b").update(file_gb=""), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, "gemma4:12b").update(file_gb="0"), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, "gemma4:12b").update(file_gb="about 8"), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, "gemma4:12b").update(file_gb="nan"), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, "gemma4:12b").update(quant=""), "is there twice, or its quant or its size is not usable"),
    (lambda rows: size(rows, LFM[1]).update(quant="Q8_0"), "LFM2.5-24B-A2B: the size is that of Q8_0, the bar was measured with"),
    (lambda rows: size(rows, "gemma4:12b").update(file_gb="17.5"), "gemma4:12b: a file of 17.5 GB does not fit 16 GB"),
    (lambda rows: size(rows, "Agent-Venus-35BA3B").update(note=""), "Agent-Venus-35BA3B: a file of 53.66 GB does not fit 32 GB"),
    (lambda rows: size(rows, "Agent-Venus-35BA3B").update(note="No part stays in host RAM"), "its note on host RAM is none of the known ones"),
    (lambda rows: size(rows, "Agent-Venus-35BA3B").update(note="something stays in host RAM"), "its note on host RAM is none of the known ones"),
    (lambda rows: size(rows, "gemma4:12b").update(box=""), "does not say whose file it is"),
    (lambda rows: size(rows, "qwen3.8:27b").update(box="box-a", file_gb="17.11"), "qwen3.8:27b: the size is that of the file of box-a, the bar was measured on box-b"),
    (lambda rows: size(rows, "gemma4:12b").update(quant="Q8_0"), "gemma4:12b: the size is that of Q8_0, the bar was measured with a quant that nobody recorded"),
], ids=["no row", "twice", "empty", "zero", "words", "nan", "no quant", "size of another quant", "larger than the card", "no word on host RAM", "host RAM denied", "host RAM, nothing named", "no box", "file of the other box", "quant that the bar does not name"])
def test_a_size_that_does_not_belong_to_its_bar_is_refused(bench, change, text):
    edit(bench, SIZES, change)
    refused(bench, text)


def test_chart_04_draws_the_lfm_rows_of_the_log(drawn):
    want = sorted((m, metric, float(r["tok_per_sec"])) for (m, metric, _), r in lfm_rows().items())
    assert len(want) == 12
    facets = drawn[4]["vconcat"][1]["hconcat"]
    got = [(v["model"], v["metric"], v["tps"]) for facet in facets for v in facet["data"]["values"]]
    assert sorted(got) == want
    for facet in facets:
        side = {(v["model"], v["side"]): v["tps"] for v in facet["data"]["values"]}
        metric = facet["data"]["values"][0]["metric"]
        for (model, name), speed in side.items():
            place = "R9700" if "R9700" in name else "both cards" if "both" in name else "one card"
            assert speed == float(lfm_rows()[model, metric, place]["tok_per_sec"]), (model, name)
        assert facet["layer"][0]["encoding"]["y"]["scale"]["domain"][0] == 0


def lfm(rows, model=LFM[1], metric="decode", place=("box-b", "dgpu-b")):
    return next(r for r in rows if (r["model"], r["metric"], (r["box"], r["device"])) == (model, metric, place) and r["source"] in RUNS)


WORDS = "does not give the day, runs, backend and workload that chart 04 states"


def reword(rows, metric, old, new):
    row = lfm(rows, metric=metric)
    assert row["condition"].count(old) == 1
    row["condition"] = row["condition"].replace(old, new)


@pytest.mark.parametrize("change,text", [
    (lambda rows: rows.remove(lfm(rows)), "chart 04 needs decode and prefill of both LFM models in three places"),
    (lambda rows: (reword(rows, "decode", "2 repetitions", "3 repetitions"), lfm(rows).update(n_runs_for_model="3")), "chart 04 needs decode and prefill of both LFM models in three places"),
    (lambda rows: lfm(rows).update(device="igpu"), "is there twice, or it is not a run of chart 04"),
    (lambda rows: rows.append(dict(lfm(rows))), "is there twice, or it is not a run of chart 04"),
    (lambda rows: lfm(rows).update(condition=lfm(rows)["condition"].replace("all layers on the GPU", "30 of 40 layers on the GPU")),
     "is there twice, or it is not a run of chart 04"),
    (lambda rows: reword(rows, "prefill", "4096-token prompt", "2048-token prompt"), WORDS),
    (lambda rows: reword(rows, "decode", "128 tokens out", "4096-token prompt"), WORDS),
    (lambda rows: reword(rows, "decode", "Vulkan", "CUDA"), WORDS),
    (lambda rows: reword(rows, "decode", "2 repetitions", "9 repetitions"), WORDS),
    (lambda rows: reword(rows, "decode", "2026-12-30", "2026-12-29"), WORDS),
    (lambda rows: lfm(rows).update(source="2026-12-30 two-card log"), WORDS),
    (lambda rows: lfm(rows).update(serving_stack="llama.cpp b1"), "chart 04 names one llama.cpp build for each box"),
], ids=["one row lost", "other number of runs", "another device", "twice", "not all layers", "other prompt", "prompt under decode", "other backend",
        "other runs in words", "other day",
        "log of the other box", "other build"])
def test_an_lfm_picture_with_a_hole_is_refused(bench, change, text):
    edit(bench, LOG, change)
    refused(bench, text)


def test_the_readme_gives_the_lfm_speeds_of_the_log():
    page, rows = (REPO / "README.md").read_text(encoding="utf-8"), lfm_rows()
    text = " ".join(page.split())

    def speeds(metric, place, form):
        return [format(float(rows[m, metric, place]["tok_per_sec"]), form) for m in LFM]
    r9700, both, one = (speeds("decode", place, ".1f") for place in ("R9700", "both cards", "one card"))
    assert f"against {both[0]} and {both[1]} on both cards of Box A and {one[0]} and {one[1]} on one." in text
    assert f"{r9700[0]} tok/s" in text and r9700[1] in text
    read = {place: speeds("prefill", place, ",.0f") for place in PLACES.values()}
    assert (f"{read['both cards'][0]} and {read['both cards'][1]} tok/s, against {read['R9700'][0]} and {read['R9700'][1]} on the R9700 and "
            f"{read['one card'][0]} and {read['one card'][1]} on one card.") in text
    alt = " ".join(re.search(r"!\[([^\]]*)\]\(bench/04_cross_box\.png\)", page)[1].split())
    whole = {place: speeds("decode", place, ".0f") for place in PLACES.values()}
    assert (f"{whole['R9700'][0]} and {whole['R9700'][1]} tokens per second against {whole['both cards'][0]} and {whole['both cards'][1]} on both "
            f"cards of Box A, and both cards read a prompt fastest, {read['both cards'][0]} and {read['both cards'][1]} against "
            f"{read['R9700'][0]} and {read['R9700'][1]}") in alt


def test_a_task_speed_may_stand_once_for_one_card_and_once_for_both(bench):
    """The box and the device belong to the key of a timing, so a second row for the same place is still refused."""
    rows = rows_of(BENCH / TIMINGS)
    assert len([r for r in rows if r["device"] == "both-dgpu"]) == 6
    edit(bench, TIMINGS, lambda rows: rows.append({**next(r for r in rows if r["device"] == "both-dgpu"), "value": "12.3"}))
    refused(bench, "repeats")


@pytest.mark.parametrize("change,text", [
    (dict(device="dgpu-a"), "repeats"),
    (dict(device="dgpu-a", value="12.3"), "a run on one card of box-a has one row, with or without a device"),
    (dict(device="both-dgpu", measurement="load, files cached", unit="s"), "the condition and the device do not agree on both cards"),
], ids=["same run, card named", "other speed, card named", "both cards, not in words"])
def test_one_card_of_box_a_has_one_task_speed(bench, change, text):
    def fault(rows):
        one = next(r for r in rows if (r["measurement"], r["model"], r["box"]) == ("single-pass tasks, decode", "Qwen4-35B-A3B", "box-a") and not r["device"])
        rows.append({**one, **change})
    edit(bench, TIMINGS, fault)
    refused(bench, text)


def test_a_row_for_both_cards_cannot_be_given_to_one(bench):
    edit(bench, TIMINGS, lambda rows: next(r for r in rows if r["device"] == "both-dgpu").update(device="igpu", box="box-b"))
    refused(bench, "the condition and the device do not agree on both cards")


def test_the_two_speeds_of_a_task_run_are_of_the_same_run():
    """Decode and whole request of one place come from the same sessions: day, server, quant, n and settings are the same."""
    said = {}
    for r in rows_of(BENCH / TIMINGS):
        if r["measurement"].startswith("single-pass tasks, "):
            rest = [c for c in r["condition"].split("; ")[1:]]
            key = (r["model"], r["quant"], r["box"], r["device"])
            said.setdefault(key, {})[r["measurement"].split(", ")[1]] = (r["condition"][:10], r["serving_stack"], r["n_runs"], rest)
    assert len(said) == 8 and all(set(two) == {"decode", "whole request"} and two["decode"] == two["whole request"] for two in said.values()), said


def test_the_readme_counts_the_bars_and_gives_the_size_band():
    page = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
    sizes = {r["model"]: r for r in rows_of(BENCH / SIZES)}
    tags = {r["model"] for r in rows_of(BENCH / LOG)}
    assert f"The bars are {len(sizes)} of the {len(tags)} tags in the operating log" in page
    band = re.search(r"named models in this band have weight files of ([\d.]+)\u2013([\d.]+) GB: (.*?)\. Do not infer", page)
    names = {"LFM2.5-8B": LFM[0], "Ornith-9B": "Ornith-1.0-9B", "LFM2.5-24B": LFM[1]}
    said = [(names.get(n, n), g) for n, g in re.findall(r"`?([\w.:-]+)`? \(([\d.]+)\)", band[3])]
    assert len(said) == 6 and said == [(m, f"{float(sizes[m]['file_gb']):.1f}") for m, _ in said]
    assert (band[1], band[2]) == (said[0][1], said[-1][1]) == (min(said, key=lambda x: float(x[1]))[1], max(said, key=lambda x: float(x[1]))[1])


def test_the_paragraph_on_the_lfm_models_gives_each_speed_with_its_model():
    """The paragraph itself and not the caption, so that one cannot cover for the other."""
    page, rows = (REPO / "README.md").read_text(encoding="utf-8"), lfm_rows()
    start = page.index("The lower part of the picture has the two LFM2.5 models")
    text = " ".join(page[start:page.index("\n\n", start)].split())
    small, large = (float(rows[m, "decode", "R9700"]["tok_per_sec"]) for m in LFM)
    assert f"The R9700 writes fastest: {small:.1f} tok/s with the 8B model and {large:.1f} with the 24B one, against " in text
