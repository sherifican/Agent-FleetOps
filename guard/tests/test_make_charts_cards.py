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
     "does not say once where the model was"),
    (lambda rows: moved(rows, "decode", "both-dgpu", "experts of 4 layers on the CPU"), "a part on the CPU although both cards were used"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "experts of 4 layers on the CPU"), "a part on the CPU although both cards were used"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "a part of the model on the CPU"), "does not say once where the model was"),
    (lambda rows: moved(rows, "prefill", "both-dgpu", "nothing said"), "does not say once where the model was"),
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
    (lambda rows: reword(rows, "prefill", "both-dgpu", "a desktop", "context 8192; a desktop"), "does not fit the row (workload)"),
    (lambda rows: [reword(rows, metric, "dgpu-a", "experts of 10 layers on the CPU; a desktop session on one of the cards",
                          "10 layers on the GPU; a desktop session on one of the cards; a part of the model on the CPU")
                   for metric in ("decode", "prefill")], "does not say once where the model was"),
    (lambda rows: [r.update(source="another log") for r in rows if r["source"] == SOURCE], "other models than the ones that were run"),
    (lambda rows: [r.update(serving_stack="llama.cpp b1") for r in rows if r["source"] == SOURCE and r["model"] == CODER],
     "the two-card log has more than one program or n"),
], ids=["row missing", "row twice", "program", "quant", "runs", "box", "no device", "no place", "CPU with both cards",
        "CPU with both cards, prompt", "CPU in other words, prompt", "no place, prompt", "other CPU part, prompt", "no CPU part, prompt",
        "other output length", "other prompt length", "model lost", "other cards in words", "other day in words", "other runs in words",
        "workload denied", "second workload", "place in two parts", "no rows", "two programs"])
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


def box_a_pairs():
    """{model: [(source of both cards, both, one, one's condition, one's day)]}, read from the log by the names of its sources."""
    log, found = rows_of(BENCH / LOG), {}
    for r in log:
        if r["device"] == "both-dgpu" and r["metric"] in ("decode", "generation") and r["source"].startswith("2026-12-29") \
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
    assert len(found) == 11 and set(found) <= set(bars)
    for model, bar in bars.items():
        if model not in found:
            assert bar["pair"] == "", model
            continue
        own = [p for p in found[model] if float(p[0]["tok_per_sec"]) == bar["tps"]]
        both, one = max(own or found[model], key=lambda p: float(p[0]["tok_per_sec"]))
        want = f"both cards {float(both['tok_per_sec']):g}, one card {float(one['tok_per_sec']):g}"
        want += "" if one["source"][:10] == "2026-12-29" else f" ({one['source'][:10]})"
        want += "" if "all layers on the GPU" in one["condition"].split("; ") else " with a part on the CPU"
        assert bar["pair"] == f"{want} \u00b7 {both['serving_stack'].split()[0]}", model
    layers = [layer["encoding"]["text"]["field"] for layer in spec["hconcat"][0]["layer"] if layer["mark"]["type"] == "text"]
    assert layers == ["model", "detail", "pair"]
    assert "same quant and program (2026-12-29, n=2 each)." in " ".join(spec["title"]["subtitle"])


@pytest.mark.parametrize("fault,text", [
    ({"condition": "nothing said"}, "does not say where the model was"),
    ({"n_runs_for_model": "3"}, "have different counts"),
    ({"n_runs_for_model": "3", "device": "both-dgpu"}, "do not all have one day and one number of runs"),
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
], ids=["workload", "day", "cards", "one card lost", "both cards lost", "quant", "metric", "twice"])
def test_a_pair_of_chart_01_that_is_no_pair_is_refused(bench, change, text):
    edit(bench, change)
    result = run(bench)
    assert result.returncode == 1 and text in result.stderr, result.stderr
    assert not list(bench.glob("*.png"))


def test_the_page_gives_the_lfm_and_the_repetitions_of_the_log():
    log = rows_of(BENCH / LOG)
    lfm = [r for r in log if r["model"] == "LFM2.5-8B-A1B"]
    speed = {metric: [float(r["tok_per_sec"]) for r in lfm if r["metric"] == metric] for metric in ("decode", "prefill")}
    assert len(speed["decode"]) == len(speed["prefill"]) == 4
    # The rows stand in the same order: the ends of the old range, then both cards and one card.
    ratios = [read / write for read, write in zip(speed["prefill"], speed["decode"])]
    text = " ".join((BENCH / "README.md").read_text(encoding="utf-8").split())
    assert f"LFM's prefill figures are {min(ratios):.0f} to {max(ratios):.0f} times its decode figures." in text
    assert f"LFM2.5-8B leads at {max(speed['decode']):.1f} tokens per second" in README
    assert {r["n_runs_for_model"] for cells in pairs().values() for r in cells.values()} == {"2"}
    assert "llama.cpp b10456, two repetitions)" in README
    gemma = pairs()["gemma4:26b-a4b-it-qat"]
    assert f"the second card adds {(ratio(gemma, 'decode') - 1) * 100:.0f}%" in README


def test_the_page_counts_the_models_of_the_day():
    models = {r["model"] for r in rows_of(BENCH / LOG) if r["source"].startswith("2026-12-29")}
    assert len(models) == 11 and "and the runs of eleven models on 2026-12-29 (in charts 01, 04, 07, 08 and 11)." in README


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
    alt = " ".join(re.search(r"!\[([^\]]*)\]\(bench/04_cross_box\.png\)", (REPO / "README.md").read_text(encoding="utf-8"))[1].split())
    assert f"{both[sparse]} against {boxb[sparse]} for gemma4 26b and {both[coder]} against {boxb[coder]} for qwen3-coder" in alt
    one = [day[m, "dgpu-a"] for m in (sparse, dense, coder, qwen)]
    assert "one card of Box A with a part of the model on the CPU gives {}, {}, {} and {};".format(*one) in alt
    assert not [m for m in boxb if "all layers on the GPU" in next(
        r["condition"] for r in log if (r["source"], r["model"], r["device"]) == ("2026-12-29 two-card ollama log", m, "dgpu-a")).split("; ")]
