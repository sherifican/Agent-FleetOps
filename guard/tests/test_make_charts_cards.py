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
SOURCES = (SOURCE, "2026-12-30 two-card log")  # LFM2.5-24B-A2B was run a day later
NEW_DAYS = ("2026-12-29", "2026-12-30")
SIDE = {"dgpu-a": "one RTX 5060 Ti", "both-dgpu": "both RTX 5060 Ti"}
README = " ".join((REPO / "docs/measurements.md").read_text(encoding="utf-8").split())
CODER = "qwen3-coder:30b"


def pairs(folder=BENCH):
    """{model: {(metric, device): row}} of the llama-bench runs of 2026-12-29 and 2026-12-30."""
    found = {}
    for row in rows_of(folder / LOG):
        if row["source"] in SOURCES:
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


def moved(rows, metric, device, place):
    """Give one row of the coder another place, with the rest of its condition as it is."""
    row = cell(rows, CODER, metric, device)
    said = row["condition"].split("; ")
    at, = (i for i, part in enumerate(said) if part == "all layers on the GPU" or part.endswith("layers on the CPU"))
    row["condition"] = "; ".join([*said[:at], place, *said[at + 1:]])


def reword(rows, metric, device, old, new):
    row = cell(rows, CODER, metric, device)
    assert row["condition"].count(old) == 1
    row["condition"] = row["condition"].replace(old, new)


OLLAMA = "2026-12-29 two-card ollama log"
QWEN36 = "qwen3.6:35b-a3b-q4_K_M"


def one_ollama(rows, device="dgpu-a"):
    return next(r for r in rows if (r["source"], r["model"], r["device"]) == (OLLAMA, QWEN36, device))


def reword_ollama(rows, old, new):
    row = one_ollama(rows)
    assert row["condition"].count(old) == 1
    row["condition"] = row["condition"].replace(old, new)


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
    assert len(found) == 10 and all(len(cells) == 4 for cells in found.values())
    assert {fits(cells) for cells in found.values()} == {True, False}


@pytest.mark.parametrize("fault,text", [
    (lambda rows: rows.remove(cell(rows, CODER, "prefill", "dgpu-a")), "has 3 of its 4 rows"),
    (lambda rows: rows.append(dict(cell(rows, CODER, "decode", "dgpu-a"))), "is there twice"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(serving_stack="llama.cpp b1"), "differ in day, program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(quant="q8_0"), "differ in day, program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(n_runs_for_model="3"), "differ in day, program, quant or n"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(box="box-b"), "is no part of the two-card log"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(device=""), "is no part of the two-card log"),
    (lambda rows: cell(rows, CODER, "decode", "both-dgpu").update(condition="both cards"),
     "does not say where the model was"),
    (lambda rows: moved(rows, "decode", "both-dgpu", "experts of 4 layers on the CPU"), "a part on the CPU although both cards were used"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "experts of 4 layers on the CPU"), "a part on the CPU although both cards were used"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "a part of the model on the CPU"), "does not say where the model was"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "nothing said"), "does not say where the model was"),
    (lambda rows: moved(rows, "prefill", "dgpu-a", "experts of 9 layers on the CPU"), "had different parts on the CPU"),
    (lambda rows: moved(rows, "prefill", "dgpu-a", "all layers on the GPU"), "had different parts on the CPU"),
    (lambda rows: cell(rows, CODER, "decode", "dgpu-a").update(
        condition=cell(rows, CODER, "decode", "dgpu-a")["condition"].replace("128 tokens out", "64 tokens out")),
     "the decode rows of the two-card log do not all give one and the same number of tokens"),
    (lambda rows: cell(rows, CODER, "prefill", "both-dgpu").update(
        condition=cell(rows, CODER, "prefill", "both-dgpu")["condition"].replace("4096-token prompt", "512-token prompt")),
     "the prefill rows of the two-card log do not all give one and the same number of tokens"),
    (lambda rows: [rows.remove(r) for r in list(rows) if (r["source"], r["model"]) == (SOURCE, "qwen3.8:27b")],
     "other models than the ones that were run: qwen3.8:27b"),
    (lambda rows: reword(rows, "decode", "both-dgpu", "both cards, 64", "one card, 64"), "does not fit the row (cards)"),
    (lambda rows: reword(rows, "prefill", "dgpu-a", "2026-12-29", "2026-08-22"), "does not fit the row (day)"),
    (lambda rows: reword(rows, "decode", "dgpu-a", "2 repetitions", "9 repetitions"), "does not fit the row (number of runs)"),
    (lambda rows: reword(rows, "decode", "dgpu-a", "128 tokens out", "not 128 tokens out"), "does not fit the row (its words)"),
    (lambda rows: reword(rows, "prefill", "both-dgpu", "a desktop", "context 8192; a desktop"), "does not fit the row (its words)"),
    (lambda rows: reword(rows, "prefill", "both-dgpu", "a desktop", "128 tokens out; a desktop"), "does not fit the row (workload)"),
    (lambda rows: reword(rows, "decode", "dgpu-a", "a desktop", "thinking on; a desktop"), "does not fit the row (its words)"),
    (lambda rows: reword(rows, "decode", "dgpu-a", "a desktop", "prompt of 512 tokens; a desktop"), "does not fit the row (its words)"),
    (lambda rows: reword(rows, "decode", "dgpu-a", "a desktop", "a desktop session on one of the cards; a desktop"), "does not fit the row (its words)"),
    (lambda rows: [moved(rows, metric, "dgpu-a", "experts of 0 layers on the CPU") for metric in ("decode", "prefill")], "does not say where the model was"),
    (lambda rows: [r.update(source="another log") for r in rows if r["source"] in SOURCES and r["model"] == "qwen3.8:27b"],
     "other models than the ones that were run: qwen3.8:27b"),
    (lambda rows: [r.update(serving_stack="llama.cpp b1") for r in rows if r["source"] == SOURCE and r["model"] == CODER],
     "the two-card log has more than one program or n"),
], ids=["row missing", "row twice", "program", "quant", "runs", "box", "no device", "no place", "CPU with both cards",
        "CPU with both cards, prompt", "CPU in other words, prompt", "no place, prompt", "other CPU part, prompt", "no CPU part, prompt",
        "other output length", "other prompt length", "model lost", "other cards in words", "other day in words", "other runs in words",
        "workload denied", "second workload", "two workloads", "thinking on", "prompt depth", "clause twice", "no expert moved", "rows of one model gone", "two programs"])
def test_a_broken_pair_is_refused(bench, fault, text):
    edit(bench, fault)
    result = run(bench)
    assert result.returncode == 1, result.stdout + result.stderr
    assert result.stderr.startswith(f"make_charts: {LOG} invalid: ") and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def test_the_clauses_of_a_condition_may_stand_in_another_order(bench):
    """The control to the planted faults: the same facts in another order, with the two halves of the place apart."""
    edit(bench, lambda rows: [reword(rows, metric, "dgpu-a", "experts of 10 layers on the CPU; a desktop session on one of the cards",
                                     "a part of the model on the CPU; a desktop session on one of the cards; 10 layers on the GPU")
                              for metric in ("decode", "prefill")])
    result = run(bench)
    assert result.returncode == 0, result.stderr


def test_the_chart_draws_every_row_once_with_its_side(drawn):
    points = [p for facet in drawn["spec"]["hconcat"] for p in facet["data"]["values"]]
    want = {(m, metric, SIDE[device], float(r["tok_per_sec"])) for m, cells in pairs().items() for (metric, device), r in cells.items()}
    assert len(points) == len(want) == 40
    assert {(p["model"], p["metric"], p["side"], p["tps"]) for p in points} == want
    assert "card gate: OK — 10 models, each on one card and on both" in drawn["out"].splitlines()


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
    assert said.startswith(f"llama-bench, {stack}, 2026-12-29 (LFM2.5-24B-A2B: 2026-12-30), n={runs} repetitions per bar.")
    assert {(m, r["source"][:10]) for m, cells in pairs().items() for r in cells.values() if r["source"] != SOURCE} == {("LFM2.5-24B-A2B", "2026-12-30")}
    assert "its pair compares two cards with one card and the CPU." in said and "same settings" not in said
    assert "Each pair is the same file and the same workload." in said
    out, = {c for r in rows if r["metric"] == "decode" for c in re.findall(r"(\d+) tokens out", r["condition"])}
    prompt, = {c for r in rows if r["metric"] == "prefill" for c in re.findall(r"(\d+)-token prompt", r["condition"])}
    titles = [f["title"] if isinstance(f["title"], str) else f["title"]["text"] for f in drawn["spec"]["hconcat"]]
    assert titles == [f"Decode, {int(out):,} tokens out", f"Prompt processing, {int(prompt):,} tokens in"]
    assert f"({out} tokens out, a prompt of {int(prompt):,} tokens; llama-bench," in README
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
    assert (len(found), len(whole), len(part)) == (10, 5, 5)
    assert "I ran ten models on one RTX 5060 Ti and on both, nine on 2026-12-29 and LFM2.5-24B on 2026-12-30," in README and "Five of them fit one card." in README
    assert "The other five do not fit." in README

    def ends(group, metric, places):
        values = [ratio(cells, metric) for cells in group]
        return f"{min(values):.{places}f}", f"{max(values):.{places}f}"

    assert "adds little to the writing speed, {} to {} times,".format(*ends(whole, "decode", 2)) in README
    assert "more to reading the prompt, {} to {} times.".format(*ends(whole, "prefill", 2)) in README
    assert "both cards write {} to {} times as fast".format(*ends(part, "decode", 1)) in README
    assert "and read {} to {} times as fast.".format(*ends(part, "prefill", 1)) in README


def test_the_front_page_gives_the_same_two_ratios():
    page = " ".join((REPO / "README.md").read_text(encoding="utf-8").split())
    section = page.split("## Measured on two boxes ")[1].split(" ## ")[0]
    # Only the item about the ratios: the hardware table below it has numbers of its own (PCIe 4.0, PCIe 3.0).
    assert section.count("- **What fits decides more than the card's name.** ") == 1
    section = section.split("- **What fits decides more than the card's name.** ")[1].split(" - **")[0]
    ends = []
    for wanted, places in ((True, 2), (False, 1)):
        values = [ratio(cells, "decode") for cells in pairs().values() if fits(cells) is wanted]
        ends += [f"{min(values):.{places}f}", f"{max(values):.{places}f}"]
    assert re.findall(r"(?<![\w.])\d+\.\d+(?![\w.])", section) == ends
    assert "In [ten paired runs on Box A](docs/measurements.md#one-card-or-two)" in section and len(pairs()) == 10
    assert sum(fits(cells) for cells in pairs().values()) == 5
    assert ("little speed to the five models that fit on one, {} to {} times for writing. For the five that did not fit on one card "
            "it was {} to {} times.").format(*ends) in section


def test_the_alternative_text_gives_the_speeds_of_the_log():
    alt = " ".join(re.search(rf"!\[([^\]]*)\]\(\.\./bench/{re.escape(PICTURE)}\)", (REPO / "docs/measurements.md").read_text(encoding="utf-8"))[1].split())
    found = pairs()
    for model, words in ((CODER, "qwen3-coder 30b goes from {} to {} tokens per second"), ("qwen3.8:27b", "qwen3.8 27b from {} to {}"),
                         ("gemma4:31b-it-qat", "gemma4 31b from {} to {}")):
        one, both = (f"{float(found[model]['decode', device]['tok_per_sec']):.1f}" for device in SIDE)
        assert words.format(one, both) in alt
    assert {m for m, cells in found.items() if fits(cells)} == {"gemma4:12b", "gemma4:26b-a4b-it-qat", "LFM2.5-8B-A1B", "LFM2.5-24B-A2B", "Ornith-1.0-9B"}
    assert "gemma4 12b, gemma4 26b, LFM2.5-8B, LFM2.5-24B and Ornith-9B fit one card" in alt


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


def box_a_pairs():
    """{model: [(source of both cards, both, one, one's condition, one's day)]}, read from the log by the names of its sources."""
    log, found = rows_of(BENCH / LOG), {}
    for r in log:
        if r["device"] == "both-dgpu" and r["metric"] in ("decode", "generation") and r["source"][:10] in NEW_DAYS \
                and not r["serving_stack"].startswith("llama-server"):
            other = "2026-12-06 Qwen4 variant log" if "Qwen4" in r["source"] else r["source"]
            ones = [o for o in log if (o["source"], o["model"], o["quant"], o["serving_stack"], o["device"], o["metric"])
                    == (other, r["model"], r["quant"], r["serving_stack"], "dgpu-a", r["metric"])]
            if ones:
                one = max(ones, key=lambda o: float(o["tok_per_sec"]))
                assert r["n_runs_for_model"] == one["n_runs_for_model"] == "2"
                found.setdefault(r["model"], []).append((r, one))
    return found


def test_chart_01_shows_the_pair_of_every_model_that_has_one(drawn):
    spec = json.loads((drawn["bench"] / "spec1.json").read_text(encoding="utf-8"))
    name = {"qwen3.6:35b-a3b": "qwen3.6:35b-a3b-q4_K_M"}
    bars = {name.get(b["model"], b["model"]): b for b in spec["hconcat"][1]["data"]["values"]}
    found = box_a_pairs()
    assert len(found) == 12 and set(found) <= set(bars)
    for model, bar in bars.items():
        if model not in found:
            assert bar["pair"] == "", model
            continue
        own = ([p for p in found[model] if float(p[0]["tok_per_sec"]) == bar["tps"]]
               or [p for p in found[model] if p[0]["metric"] == "decode"])
        both, one = max(own or found[model], key=lambda p: float(p[0]["tok_per_sec"]))
        want = f"both cards {float(both['tok_per_sec']):g}, one card {float(one['tok_per_sec']):g}"
        want += "" if one["source"][:10] == both["source"][:10] else f" ({one['source'][:10]})"
        want += "" if "all layers on the GPU" in one["condition"].split("; ") else " with a part on the CPU"
        day = "" if both["source"][:10] == "2026-12-29" else f" \u00b7 {both['source'][:10]}"
        assert bar["pair"] == f"{want} \u00b7 {both['serving_stack'].split()[0]}{day}", model
    layers = [layer["encoding"]["text"]["field"] for layer in spec["hconcat"][0]["layer"] if layer["mark"]["type"] == "text"]
    assert layers == ["model", "detail", "pair", "earlier"]
    said = " ".join(spec["title"]["subtitle"])
    assert "same quant and program (n=2 each; 2026-12-29 unless it says so)." in said
    assert "llama.cpp stands for the decode speed of llama-bench, ollama for the generation speed of its requests." in said
    # gemma4:31b has both kinds of pair and a bar from Box B; the decode pair belongs beside it.
    assert bars["gemma4:31b-it-qat"]["pair"] == "both cards 21.08, one card 6.37 with a part on the CPU \u00b7 llama.cpp"
    assert {p[0]["metric"] for p in found["qwen3.6:35b-a3b-q4_K_M"]} == {"generation"}


def test_chart_01_keeps_the_best_result_from_before_that_day(drawn):
    """The runs on both cards were added to the chart. Where one of them became the bar, the older best result stays beside it."""
    spec = json.loads((drawn["bench"] / "spec1.json").read_text(encoding="utf-8"))
    name = {"qwen3.6:35b-a3b": "qwen3.6:35b-a3b-q4_K_M"}
    device = {("box-a", "dgpu-a"): "1\u00d7 RTX 5060 Ti 16GB", ("box-a", "both-dgpu"): "2\u00d7 RTX 5060 Ti \u00b7 32GB",
              ("box-b", "dgpu-b"): "Radeon AI PRO R9700 32GB"}
    log, shown = rows_of(BENCH / LOG), {}
    for bar in spec["hconcat"][1]["data"]["values"]:
        speeds = [r for r in log if r["model"] == name.get(bar["model"], bar["model"]) and r["metric"] in ("decode", "generation")]
        old = [r for r in speeds if r["source"][:10] not in NEW_DAYS]
        if not old:
            assert (bar["model"], bar["earlier"]) == ("LFM2.5-24B-A2B", "")
            continue
        if max(float(r["tok_per_sec"]) for r in old) >= bar["tps"]:
            assert bar["earlier"] == "", bar["model"]
            continue
        best = max(old, key=lambda r: float(r["tok_per_sec"]))
        quant = f", {best['quant']}" if best["quant"].startswith("UD-") else ""
        assert bar["earlier"] == (f"best before 2026-12-29: {float(best['tok_per_sec']):g} on {device[best['box'], best['device']]}{quant}"
                                  f" \u00b7 n={best['n_runs_for_model']}"), bar["model"]
        shown[bar["model"]] = float(best["tok_per_sec"])
    assert shown == {"LFM2.5-8B-A1B": 230, "qwen3-coder:30b": 135.5, "Ornith-1.0-35B": 115, "gemma4:26b-a4b-it-qat": 109.05,
                     "GLM-4.7-Flash-GGUF": 105, "Qwen4-35B-A3B": 89.52, "Ornith-1.0-9B": 67}
    assert "the best result of the same tag before that day, where a newer run took its place." in " ".join(spec["title"]["subtitle"])


@pytest.mark.parametrize("fault,text", [
    ({"condition": "nothing said"}, "does not say where the model was"),
    ({"n_runs_for_model": "3"}, "have different counts"),
    ({"n_runs_for_model": "3", "device": "both-dgpu"}, "do not all have one number of runs"),
], ids=["no place", "runs", "runs of both cards"])
def test_a_broken_pair_of_chart_01_is_refused(bench, fault, text):
    edit(bench, lambda rows: next(r for r in rows if (r["source"], r["model"], r["device"]) == (
        "2026-12-29 two-card ollama log", "qwen3.6:35b-a3b-q4_K_M", fault.get("device", "dgpu-a"))).update(fault))
    result = run(bench)
    assert result.returncode == 1 and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


@pytest.mark.parametrize("change,text", [
    (lambda rows: reword_ollama(rows, "context 8192, 300 tokens out", "context 512, 32 tokens out"), QWEN36 + ": the runs on one card and on both had different workloads"),
    (lambda rows: reword_ollama(rows, "2026-12-29", "2026-12-28"), "does not fit the row (day)"),
    (lambda rows: reword_ollama(rows, "one card, 64", "both cards, 64"), "does not fit the row (cards)"),
    (lambda rows: rows.remove(one_ollama(rows)), OLLAMA + ": no whole pair for " + QWEN36),
    (lambda rows: rows.remove(one_ollama(rows, "both-dgpu")), OLLAMA + ": no whole pair for " + QWEN36),
    (lambda rows: one_ollama(rows).update(quant="q8_0"), OLLAMA + ": no whole pair for " + QWEN36),
    (lambda rows: one_ollama(rows).update(metric="decode"), OLLAMA + ": no whole pair for " + QWEN36),
    (lambda rows: rows.append({**one_ollama(rows), "tok_per_sec": "60"}), "a side of its pair is there twice"),
    (lambda rows: rows.append({**one_ollama(rows), "quant": "q8_0"}), "a run with no partner"),
    (lambda rows: one_ollama(rows).update(box="box-b"), "box-b in a log of box-a"),
    (lambda rows: reword_ollama(rows, "54.2/53.57", "999.0/1.0"), "does not fit the row (mean of the runs)"),
    (lambda rows: reword_ollama(rows, "54.2/53.57", ".../53.57"), "does not fit the row (its words)"),
    (lambda rows: reword_ollama(rows, "54.2/53.57", "53.89"), "does not fit the row (number of runs)"),
    (lambda rows: reword_ollama(rows, "thinking off", "thinking on"), "does not fit the row (its words)"),
    (lambda rows: reword_ollama(rows, "41 of 42 layers", "42 of 42 layers"), "does not say where the model was"),
    (lambda rows: reword_ollama(rows, "a part of the model on the CPU; so is", "so is"), "does not say where the model was"),
], ids=["workload", "day", "cards", "one card lost", "both cards lost", "quant", "metric", "twice", "one row too many", "box", "rates of other runs", "rate missing",
        "one rate for two runs", "thinking on", "all layers and a rest", "half of the place"])
def test_a_pair_of_chart_01_that_is_no_pair_is_refused(bench, change, text):
    edit(bench, change)
    result = run(bench)
    assert result.returncode == 1 and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def picture_text(name):
    return " ".join(re.search(rf"!\[([^\]]*)\]\(\.\./bench/{re.escape(name)}\)", (REPO / "docs/measurements.md").read_text(encoding="utf-8"))[1].split())


def test_the_page_describes_chart_01_as_it_is_drawn(drawn):
    bars = json.loads((drawn["bench"] / "spec1.json").read_text(encoding="utf-8"))["hconcat"][1]["data"]["values"]
    number = {7: "seven", 12: "twelve"}
    paired, older = (number[sum(bool(b[key]) for b in bars)] for key in ("pair", "earlier"))
    alt = picture_text("01_peak_throughput.png")
    assert f"best recorded decode speed of {len(bars)} local models" in alt and f"The bars are {len(bars)} of the" in README
    first, second = sorted(bars, key=lambda b: -b["tps"])[:2]
    assert (first["model"], second["model"]) == ("LFM2.5-8B-A1B", "LFM2.5-24B-A2B") and "R9700" in first["detail"] and "R9700" in second["detail"]
    assert f"LFM2.5-8B leads at {first['tps']:.1f} tokens per second on the R9700, LFM2.5-24B follows at {second['tps']:.1f}," in alt
    assert f"a line under {paired} of the names gives a run on both RTX 5060 Ti of Box A and one on a single card" in alt
    assert alt.endswith(f"and a line under {older} gives the best result from before 2026-12-29")
    before = {b["model"]: b["earlier"].split(": ")[1].split(" ")[0] for b in bars if b["earlier"]}
    assert (f"nothing older is lost: {before['LFM2.5-8B-A1B']} for LFM2.5-8B, {before['qwen3-coder:30b']} for `qwen3-coder:30b` "
            f"and {before['Ornith-1.0-35B']} for Ornith-35B, for example.") in README


def test_the_page_gives_both_one_card_speeds_of_gemma4_26b():
    """The paragraph on the size of a card. The same two numbers stand elsewhere, so the sentence itself is read."""
    ones = {r["serving_stack"]: r["tok_per_sec"] for r in rows_of(BENCH / LOG) if r["model"] == "gemma4:26b-a4b-it-qat"
            and r["device"] == "dgpu-a" and r["metric"] in ("decode", "generation") and r["source"].startswith("2026-12-29")}
    assert f"on 2026-12-29 llama-bench held all of it there and wrote {ones['llama.cpp b10456']} tok/s, with" in README
    assert f"on the CPU there and wrote {ones['ollama 0.40.12']} tok/s." in README


def test_the_page_gives_the_lfm_and_the_repetitions_of_the_log():
    log = rows_of(BENCH / LOG)
    ratios, count = [], {}
    for model in ("LFM2.5-8B-A1B", "LFM2.5-24B-A2B"):
        speed = {metric: [r for r in log if (r["model"], r["metric"]) == (model, metric)] for metric in ("decode", "prefill")}
        # The rows stand in the same order: for the 8B model the ends of the old range, then both cards, one card and Box B.
        assert [(r["source"], r["device"]) for r in speed["decode"]] == [(r["source"], r["device"]) for r in speed["prefill"]]
        ratios += [float(read["tok_per_sec"]) / float(write["tok_per_sec"]) for read, write in zip(speed["prefill"], speed["decode"])]
        count[model] = len(speed["decode"])
    assert count == {"LFM2.5-8B-A1B": 5, "LFM2.5-24B-A2B": 3}
    text = " ".join((BENCH / "README.md").read_text(encoding="utf-8").split())
    assert f"the prefill figures of the two LFM2.5 models are {min(ratios):.0f} to {max(ratios):.0f} times their decode figures." in text
    assert {r["n_runs_for_model"] for cells in pairs().values() for r in cells.values()} == {"2"}
    assert "llama.cpp b10456, two repetitions)" in README
    gemma = pairs()["gemma4:26b-a4b-it-qat"]
    assert f"the second card adds {(ratio(gemma, 'decode') - 1) * 100:.0f}%" in README


def test_the_page_counts_the_models_of_the_day():
    models = {r["model"] for r in rows_of(BENCH / LOG) if r["source"].startswith("2026-12-29")}
    assert len(models) == 11 and "the runs of eleven models on 2026-12-29 (in charts 01, 04, 07, 08 and 11)," in README


def test_the_cross_box_text_gives_the_speeds_of_the_log():
    """The prose and the alternative text of chart 04. A number changed in the page only has to fail here."""
    log = rows_of(BENCH / LOG)
    day = {(r["model"], r["device"]): f"{float(r['tok_per_sec']):g}" for r in log if r["source"] == "2026-12-29 two-card ollama log"}
    script = (BENCH / "make_charts.py").read_text(encoding="utf-8")
    boxb = dict(re.findall(r'"model": "([^"]+)", "side": "Box B \u00b7 R9700", "tps": ([\d.]+)', script))
    assert len(boxb) == 4
    for model, speed in boxb.items():
        assert [r for r in log if (r["model"], r["box"]) == (model, "box-b") and float(r["tok_per_sec"]) == float(speed)], model
    sparse, coder, dense, qwen = "gemma4:26b-a4b-it-qat", CODER, "gemma4:31b-it-qat", "qwen3.8:27b"
    both = {m: day[m, "both-dgpu"] for m in boxb}
    assert (f"behind on the two sparse models, {boxb[sparse]} to {both[sparse]} and {boxb[coder]} to {both[coder]}, and ahead on the "
            f"two dense ones, {boxb[dense]} to {both[dense]} and {boxb[qwen]} to {both[qwen]}.") in README
    alt = " ".join(re.search(r"!\[([^\]]*)\]\(\.\./bench/04_cross_box\.png\)", (REPO / "docs/measurements.md").read_text(encoding="utf-8"))[1].split())
    assert f"{both[sparse]} against {boxb[sparse]} for gemma4 26b and {both[coder]} against {boxb[coder]} for qwen3-coder" in alt
    one = [day[m, "dgpu-a"] for m in (sparse, dense, coder, qwen)]
    assert "one card of Box A with a part of the model on the CPU gives {}, {}, {} and {};".format(*one) in alt
    august = re.findall(r'"model": "qwen3.8:27b", "side": "Box A[^"]*", "tps": (21[\d.]*)', script)
    assert len(august) == 1 and [r for r in log if (r["model"], r["box"]) == (qwen, "box-a") and float(r["tok_per_sec"]) == float(august[0])]
    assert (f"the {boxb[qwen]} against {august[0]} of qwen3.8 27b is two different files, one of them set to draft. Below, the two LFM2.5 models") in alt
    assert not [m for m in boxb if "all layers on the GPU" in next(
        r["condition"] for r in log if (r["source"], r["model"], r["device"]) == ("2026-12-29 two-card ollama log", m, "dgpu-a")).split("; ")]
