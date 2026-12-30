"""Chart 11, one RTX 5060 Ti against both: which rows make_charts.py refuses, what it draws, and what the README says of it.

The run tests start the real script on a copy of the shipped data, with a stand-in for the renderer. What they expect is read
from the CSV in the copy under test, by a reader of this file and not by the one of the script.
"""
import csv
import hashlib
import json
import re

import pytest

from test_make_charts_trials import BENCH, REPO, _description, make_copy, rows_of, run

LOG = "local_model_throughput.csv"
PICTURE = "11_one_card_or_two.png"
SOURCE = "2026-12-29 two-card log"
SIDE = {"dgpu-a": "one RTX 5060 Ti", "both-dgpu": "both RTX 5060 Ti"}
README = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
CODER = "qwen3-coder:30b"


def pairs(folder=BENCH):
    """{model: {(metric, device): row}} of the llama-bench runs of 2026-12-29."""
    found = {}
    for row in rows_of(folder / LOG):
        if row["source"] == SOURCE:
            found.setdefault(row["model"], {})[row["metric"], row["device"]] = row
    return found


def fits(cells):
    return "all layers on the GPU" in cells["decode", "dgpu-a"]["condition"].split("; ")


def ratio(cells, metric):
    return float(cells[metric, "both-dgpu"]["tok_per_sec"]) / float(cells[metric, "dgpu-a"]["tok_per_sec"])


def edit(bench, change):
    path = bench / LOG
    rows = rows_of(path)
    columns, before = list(rows[0]), [dict(row) for row in rows]
    change(rows)
    assert rows != before, "the planted fault changed nothing"
    with open(path, "w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, columns, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(rows)


def cell(rows, model, metric, device):
    return next(r for r in rows if (r["source"], r["model"], r["metric"], r["device"]) == (SOURCE, model, metric, device))


@pytest.fixture
def bench(tmp_path):
    return make_copy(tmp_path)


@pytest.fixture(scope="module")
def drawn(tmp_path_factory):
    copy = make_copy(tmp_path_factory.mktemp("cards"))
    result = run(copy)
    assert result.returncode == 0, result.stderr
    return {"bench": copy, "out": result.stdout, "spec": json.loads((copy / "spec11.json").read_text(encoding="utf-8"))}


def test_the_log_has_whole_pairs():
    found = pairs()
    assert len(found) == 9 and all(len(cells) == 4 for cells in found.values())
    assert {fits(cells) for cells in found.values()} == {True, False}


@pytest.mark.parametrize("fault,text", [
    (lambda rows: rows.remove(cell(rows, CODER, "prefill", "dgpu-a")), "has 3 of its 4 rows"),
    (lambda rows: rows.append(dict(cell(rows, CODER, "decode", "dgpu-a"))), "is there twice"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(serving_stack="llama.cpp b1"), "differ in program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(quant="q8_0"), "differ in program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(n_runs_for_model="3"), "differ in program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(box="box-b"), "is no part of the two-card log"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(device=""), "is no part of the two-card log"),
    (lambda rows: cell(rows, CODER, "decode", "both-dgpu").update(condition="experts of 4 layers on the CPU; both cards"),
     "a part on the CPU although both cards were used"),
    (lambda rows: [r.update(source="another log") for r in rows if r["source"] == SOURCE], "the two-card log has no rows"),
    (lambda rows: [r.update(serving_stack="llama.cpp b1") for r in rows if r["source"] == SOURCE and r["model"] == CODER],
     "the two-card log has more than one program or n"),
], ids=["row missing", "row twice", "program", "quant", "runs", "box", "no device", "CPU with both cards", "no rows", "two programs"])
def test_a_broken_pair_is_refused(bench, fault, text):
    edit(bench, fault)
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith(f"make_charts: {LOG} invalid: ") and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def test_the_chart_draws_every_row_once_with_its_side(drawn):
    points = [p for facet in drawn["spec"]["hconcat"] for p in facet["data"]["values"]]
    want = {(m, metric, SIDE[device], float(r["tok_per_sec"])) for m, cells in pairs().items() for (metric, device), r in cells.items()}
    assert len(points) == len(want) == 36
    assert {(p["model"], p["metric"], p["side"], p["tps"]) for p in points} == want
    assert "card gate: OK — 9 models, each on one card and on both" in drawn["out"].splitlines()


def test_the_name_of_a_model_says_what_one_card_could_not_hold(drawn):
    notes = {p["model"]: p["note"] for facet in drawn["spec"]["hconcat"] for p in facet["data"]["values"]}
    for model, cells in pairs().items():
        said = cells["decode", "dgpu-a"]["condition"].split("; ")
        experts = [re.fullmatch(r"experts of (\d+) layers on the CPU", c) for c in said]
        layers = [re.fullmatch(r"(\d+) layers on the GPU", c) for c in said]
        want = ("fits one card" if fits(cells) else next((f"one card: {m[0]}" for m in experts if m), None)
                or next(f"one card: {m[1]} layers on it, the rest on the CPU" for m in layers if m))
        assert notes[model] == want
        assert json.dumps([model, want]) in drawn["spec"]["hconcat"][0]["layer"][0]["encoding"]["y"]["axis"]["labelExpr"]


def test_the_words_over_the_chart(drawn):
    said = " ".join(drawn["spec"]["title"]["subtitle"])
    assert said.isascii()
    rows = [r for cells in pairs().values() for r in cells.values()]
    (stack, runs), = {(r["serving_stack"], r["n_runs_for_model"]) for r in rows}
    assert said.startswith(f"llama-bench, {stack}, 2026-12-29, n={runs} repetitions per bar.")
    assert "its pair compares two cards with one card and the CPU." in said
    assert "A desktop session was open on one of the cards" in said
    assert all("a desktop session on one of the cards" in r["condition"].split("; ") for r in rows)


def test_the_published_picture_was_drawn_from_the_data_of_today(drawn, bench):
    def digest(folder):
        return _description((folder / PICTURE).read_bytes(), b"Specification\0")

    spec = (drawn["bench"] / "spec11.json").read_bytes()
    assert digest(BENCH) == digest(drawn["bench"]) == hashlib.sha256(spec).hexdigest(), "draw the charts again"
    assert _description((BENCH / PICTURE).read_bytes()) == " ".join(drawn["spec"]["title"]["subtitle"])
    edit(bench, lambda rows: cell(rows, "Ornith-1.0-9B", "decode", "dgpu-a").update(tok_per_sec="60.00"))
    assert run(bench).returncode == 0 and digest(bench) != digest(BENCH)


def test_the_readme_gives_the_ratios_of_the_log():
    found = pairs()
    whole = [cells for cells in found.values() if fits(cells)]
    part = [cells for cells in found.values() if not fits(cells)]
    assert (len(found), len(whole), len(part)) == (9, 4, 5)
    assert "I ran nine models on one RTX 5060 Ti and on both" in README and "Four of them fit one card." in README
    assert "The other five do not fit." in README

    def ends(group, metric, places):
        values = [ratio(cells, metric) for cells in group]
        return f"{min(values):.{places}f}", f"{max(values):.{places}f}"

    assert "adds little to the writing speed, {} to {} times,".format(*ends(whole, "decode", 2)) in README
    assert "more to reading the prompt, {} to {} times.".format(*ends(whole, "prefill", 2)) in README
    assert "both cards write {} to {} times as fast".format(*ends(part, "decode", 1)) in README
    assert "and read {} to {} times as fast.".format(*ends(part, "prefill", 1)) in README


def test_the_alternative_text_gives_the_speeds_of_the_log():
    alt = " ".join(re.search(rf"!\[([^\]]*)\]\(bench/{re.escape(PICTURE)}\)", (REPO / "README.md").read_text(encoding="utf-8"))[1].split())
    found = pairs()
    for model, words in ((CODER, "qwen3-coder 30b goes from {} to {} tokens per second"), ("qwen3.8:27b", "qwen3.8 27b from {} to {}"),
                         ("gemma4:31b-it-qat", "gemma4 31b from {} to {}")):
        one, both = (f"{float(found[model]['decode', device]['tok_per_sec']):.1f}" for device in SIDE)
        assert words.format(one, both) in alt
    assert {m for m, cells in found.items() if fits(cells)} == {"gemma4:12b", "gemma4:26b-a4b-it-qat", "LFM2.5-8B-A1B", "Ornith-1.0-9B"}
    assert "gemma4 12b, gemma4 26b, LFM2.5-8B and Ornith-9B fit one card" in alt


def test_the_ollama_rows_are_pairs_too_and_no_part_of_the_chart(drawn):
    rows = [r for r in rows_of(BENCH / LOG) if r["source"] == "2026-12-29 two-card ollama log"]
    devices = {}
    for r in rows:
        devices.setdefault(r["model"], []).append(r["device"])
    assert len(devices) == 5 and all(sorted(d) == ["both-dgpu", "dgpu-a"] for d in devices.values())
    assert "The log also has five models on one card and on both with ollama 0.40.12." in README
    assert {(r["serving_stack"], r["n_runs_for_model"], r["metric"]) for r in rows} == {("ollama 0.40.12", "2", "generation")}
    for r in rows:
        first, second = map(float, re.search(r"2 counted runs ([\d.]+)/([\d.]+) tok/s", r["condition"]).groups())
        assert abs((first + second) / 2 - float(r["tok_per_sec"])) < 0.0051
        assert ("all layers on the GPU" in r["condition"].split("; ")) == (r["device"] == "both-dgpu")
