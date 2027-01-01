"""The section "Drafting" of docs/measurements.md against the files it speaks of.

Every speed ratio, range and yes/no of its prose is computed here from `bench/draft_models.csv`. The numbers that come from run
notes and are in no file are listed by name, so that a new one cannot slip in between the measured ones.
"""

import csv
import re
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
README = (REPO / "docs/measurements.md").read_text(encoding="utf-8")
SECTION = README.split("\n### Drafting\n")[1].split("\n### The boxes\n")[0]
PROSE = " ".join(re.sub(r"^!\[.*$", "", SECTION, flags=re.M).split())
QWEN4, DENSE = "Qwen4-35B-A3B", "qwen3.8:27b"
HEAD, NEW, OLD, DFLASH = "built-in MTP head", "MTP file of 2026-12-07", "MTP file of 2026-12-04", "DFlash2 drafter"
PROMPTS = {QWEN4: ["code", "prose", "edit", "json"], DENSE: ["code", "prose", "table", "math"]}
NOT_IN_THE_FILES = [
    "The file costs about 1.5 GB more memory on the card than the built-in head.",
    "With a context of 32,768 and a prompt of about 27,900 tokens it fits and the model recalled 3 of 3 planted facts.",
    "With a context of 131,072 neither fits beside the model",
    "a prompt of about 122,000 tokens was not read within the time that I gave it, 15 minutes with the head and 11 to 12 with the "
    "file.",
    "Without drafting the same prompt was read at about 1,950 tok/s and the answer came at 64 to 68.",
    "I tested no context between these two",
]


def _rows(name):
    with open(REPO / "bench" / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


ALL_ROWS = _rows("draft_models.csv")
ROWS = [r for r in ALL_ROWS if r["box"] == "box-b"]         # chart 09's two upper blocks; Box A has its own paragraph and tests
BOX_A = [r for r in ALL_ROWS if r["box"] != "box-b"]
ON_BOX_A = re.search(r"\*\*qwen3\.8:27b on one RTX 5060 Ti\.\*\* .*?(?= \*\*Limits\.\*\*)", PROSE)[0]


def cell(model, draft, length, prompt):
    found = [r for r in ROWS if (r["model"], r["draft"], r["draft_max"], r["prompt"]) == (model, draft, str(length or ""), prompt)]
    assert len(found) == 1, (model, draft, length, prompt)
    return found[0]


def speed(*where):
    return float(cell(*where)["tok_per_sec"])


def ratios(model, one, other):
    return {p: speed(model, *one, p) / speed(model, *other, p) for p in PROMPTS[model]}


def times(value):
    return f"{value:.2f}×"


def test_the_ratios_of_qwen4_are_those_of_the_csv():
    assert f"The publisher has a separate {NEW}. Used with up to 3 drafted tokens it is the fastest setting on all four prompts" in PROSE
    r = ratios(QWEN4, (NEW, 3), (HEAD, 2))
    assert (f"{times(r['code'])} the built-in head at 2 tokens on code, {times(r['prose'])} on prose, {times(r['edit'])} on the "
            f"edit and {times(r['json'])} on JSON") in PROSE
    for prompt in PROMPTS[QWEN4]:
        ours = [x for x in ROWS if x["model"] == QWEN4 and x["prompt"] == prompt]
        best = max(ours, key=lambda x: float(x["tok_per_sec"]))
        assert (best["draft"], best["draft_max"]) == (NEW, "3"), prompt
        assert speed(QWEN4, HEAD, 3, prompt) < speed(QWEN4, HEAD, 2, prompt)
        assert speed(QWEN4, NEW, 3, prompt) > speed(QWEN4, NEW, 2, prompt)
    assert "The built-in head gets slower at 3 tokens, the separate file faster." in PROSE


def test_the_ratios_of_the_dense_model_are_those_of_the_csv():
    head = ratios(DENSE, (HEAD, 4), ("none", None)).values()
    assert f"There the head at 4 tokens has {times(min(head))} to {times(max(head))} the speed without drafting." in PROSE
    assert "The speeds of this paragraph are from llama-server and not from ollama." in PROSE
    assert all("llama-server" in r["condition"] for r in ROWS)
    same = ratios(DENSE, (DFLASH, 3), (HEAD, 3)).values()
    assert f"only {times(min(same))} to {times(max(same))} as fast as the head at the same 3 tokens" in PROSE
    longer = ratios(DENSE, (DFLASH, 7), (HEAD, 4))
    prose = longer.pop("prose")
    assert min(longer.values()) > 1 > prose
    assert (f"it beats the head at 4 on code, table and math, by {times(min(longer.values()))} to {times(max(longer.values()))}, "
            f"and loses on prose, {times(prose)}; these two ran on different days") in PROSE
    days = [{cell(DENSE, *s, p)["condition"][:10] for p in PROMPTS[DENSE]} for s in ((DFLASH, 7), (HEAD, 4))]
    assert not days[0] & days[1]


def test_what_is_said_about_the_text_is_in_the_csv():
    def same(model, draft, length):
        return {p for p in PROMPTS[model] if cell(model, draft, length, p)["same_text_as_no_draft"] == "yes"}

    for draft, length in ((HEAD, 2), (HEAD, 3), (NEW, 2), (NEW, 3), (OLD, 2), (OLD, 3)):
        assert same(QWEN4, draft, length) == {"edit", "json"}
    assert "the edit and the JSON came out the same as without drafting, and the code and the prose did not, with every drafter" in PROSE
    assert same(DENSE, HEAD, 3) == same(DENSE, DFLASH, 3) == set(PROMPTS[DENSE])
    assert all(same(DENSE, *s) < set(PROMPTS[DENSE]) for s in ((HEAD, 4), (DFLASH, 7)))
    assert "all four texts were the same at 3 tokens; at 4 and at 7 some were not, and on Box A only the prose differed" in PROSE
    assert {r["prompt"] for r in BOX_A if r["same_text_as_no_draft"] == "no"} == {"prose"}


def test_the_sample_sizes_and_settings():
    assert {r["n_runs"] for r in ROWS} == {"3", "6"}
    assert {r["n_runs"] for r in BOX_A} == {"2"}
    assert "the median of six runs, of three or, on Box A, of two" in PROSE
    assert all("temperature 0" in r["condition"] and "thinking off" in r["condition"] for r in ALL_ROWS)
    assert {r["device"] for r in ROWS} == {"dgpu-b"} and {(r["box"], r["device"]) for r in BOX_A} == {("box-a", "dgpu-a")}
    text = " ".join((REPO / "bench/README.md").read_text(encoding="utf-8").split())
    assert (f"{len(ALL_ROWS)} rows in all: {len(ROWS)} on `dgpu-b` with `llama-server b12997`, and {len(BOX_A)} on `dgpu-a` with "
            "`ollama 0.40.12`.") in text
    assert all(" llama-server b12997;" in r["condition"] for r in ROWS)
    assert all(" ollama 0.40.12;" in r["condition"] and "part of the model on the CPU" in r["condition"] for r in BOX_A)


def _on_the_card(row):
    return re.search(r"on the CPU, ([\d.]+ of [\d.]+ GB) on the card", row["condition"])[1]


def test_the_speeds_of_box_a_are_the_middle_of_the_two_runs_with_a_half_rounded_up():
    """5.07 and 5.28 give 5.175. All eight cells follow one rule, so that is 5.18 here as 5.375 is 5.38 for the code prompt."""
    assert len(BOX_A) == 8
    for r in BOX_A:
        assert r["n_runs"] == "2"
        middle = (Decimal(r["lowest"]) + Decimal(r["highest"])) / 2
        assert r["tok_per_sec"] == str(middle.quantize(Decimal("0.01"), ROUND_HALF_UP)), (r["draft"], r["prompt"])


def test_the_paragraph_on_box_a_is_what_the_rows_say():
    rows = {(r["draft"], r["prompt"]): r for r in BOX_A}
    assert len(rows) == len(BOX_A) == 8 and {r["draft_max"] for r in BOX_A if r["draft"] == HEAD} == {"4"}
    gain = {p: float(rows[HEAD, p]["tok_per_sec"]) / float(rows["none", p]["tok_per_sec"]) for p in PROMPTS[DENSE]}
    kept = {p: 100 * int(rows[HEAD, p]["drafts_accepted"]) / int(rows[HEAD, p]["drafts_offered"]) for p in PROMPTS[DENSE]}
    prose = kept.pop("prose")
    size = {d: _on_the_card(rows[d, "code"]) for d in (HEAD, "none")}
    text = ON_BOX_A
    for part in (f"ran at about {gain['code']:.1f} times the speed of the one without on code, {gain['prose']:.1f} times on prose, "
                 f"{gain['table']:.1f} times on the table and {gain['math']:.1f} times on math",
                 f"It kept {prose:.0f}% of the drafts on prose and {min(kept.values()):.0f}% to {max(kept.values()):.0f}% on the other three.",
                 f"Without drafting {size['none']} were on the card; with the head at 4 tokens, set in the request, it was {size[HEAD]}.",
                 "so ollama 0.40.12 left a part of it on the CPU, and the two settings differ in more than the draft",
                 "at 70% to 76% of the speed without drafting (from my run notes, not in these files)",
                 "qwen3.8:27b on one RTX 5060 Ti"):
        assert part in text, part
        text = text.replace(part, " ")
    assert not re.search(r"\d", text), text


def test_no_other_number_stands_in_the_prose():
    text = PROSE.replace(ON_BOX_A, " ")
    for part in NOT_IN_THE_FILES:
        assert part in text, part
        text = text.replace(part, " ")
    assert "from my run notes, not in these files" in text
    text = re.sub(r"\d\.\d\d×|`[^`]*`|\d{4}-\d\d-\d\d", " ", text)            # the ratios have their own tests
    for name in ("Qwen4-35B-A3B", "UD-Q6_K", "qwen3.8:27b", "q4_K_M", "DFlash2", "Qwen4", "R9700", "Chart 09"):
        text = text.replace(name, " ")
    lengths = {r["draft_max"] for r in ROWS if r["draft_max"]} | {"0"}         # draft lengths, and temperature 0
    assert set(re.findall(r"\d[\d.,]*\d|\d", text)) <= lengths, text


def test_the_picture_description_names_plotted_numbers():
    alt = re.search(r"!\[([^\]]*)\]\(\.\./bench/09_draft_models\.png\)", README)[1]
    plain = {m: [speed(m, "none", None, p) for p in PROMPTS[m]] for m in PROMPTS}
    top = [speed(QWEN4, NEW, 3, p) for p in PROMPTS[QWEN4]]
    for part in (f"{min(plain[QWEN4])} to {max(plain[QWEN4])} tokens per second without",
                 f"up to {top[0]} on code, {top[1]} on prose, {top[2]} on an edit and {top[3]} on JSON with the newer MTP file",
                 f"{min(plain[DENSE])} to {max(plain[DENSE])} without", f"{speed(DENSE, HEAD, 4, 'code')} on code with its own head at 4",
                 f"{speed(DENSE, DFLASH, 7, 'code')} with DFlash2 at 7"):
        assert part in alt, part
    here = {(r["draft"], r["prompt"]): float(r["tok_per_sec"]) for r in BOX_A}
    without = [v for (d, _), v in here.items() if d == "none"]
    on = [f"{here[HEAD, p]:.1f} on {name}" for p, name in (("code", "code"), ("prose", "prose"), ("table", "the table"), ("math", "math"))]
    card = {d: {_on_the_card(r) for r in BOX_A if r["draft"] == d} for d in ("none", HEAD)}
    (plain_card,), (head_card,) = card["none"], card[HEAD]
    assert (f"The same tag, but another file, with ollama on one RTX 5060 Ti and a part of the model on the CPU: {min(without):.1f} to "
            f"{max(without):.1f} without a draft and {plain_card} on the card; {on[0]}, {on[1]}, {on[2]} and {on[3]} with its own "
            f"head at 4 and {head_card} on the card") in alt


@pytest.mark.parametrize("path", ["docs/measurements.md", "bench/README.md"])
def test_both_documents_say_that_the_tag_is_two_files(path):
    text = " ".join((REPO / path).read_text(encoding="utf-8").split())
    log = [r for r in _rows("local_model_throughput.csv") if r["model"] == DENSE and r["device"] == "dgpu-b"]
    plain = {r["tok_per_sec"] for r in log if "no draft" in r["condition"] and "decode" == r["metric"]}
    assert "30.8" in plain and max(map(float, plain)) < 31
    assert "two" in text and "30.8" in text and DENSE in text
    drafted = [r["tok_per_sec"] for r in log if "ollama drafts with the MTP head" in r["condition"]]
    assert drafted == ["86.05"]


def test_the_rows_that_the_text_calls_drafted_are_above_what_the_card_allows_without():
    """640 GB/s over 16.8 GB is 38; a part of the file (the input embeddings, the MTP head) is not read, so the text says 40."""
    assert 36 < 640 / 16.8 < 40
    log = [r for r in _rows("local_model_throughput.csv") if r["model"].startswith(DENSE) and r["device"] == "dgpu-b"]
    old = [float(r["tok_per_sec"]) for r in log if r["condition"][:7] in ("2026-08", "2026-09")]
    assert len(old) >= 5 and min(old) == 46 and max(old) == 74.6
    for path in ("docs/measurements.md", "bench/README.md"):
        text = " ".join((REPO / path).read_text(encoding="utf-8").split())
        assert "640 GB/s" in text and "16.8 GB" in text and "about 40" in text
        # No log shows how the runs of August and September were set, so both pages must call it an inference.
        assert "drafted is my inference from" in text and "I estimate" in text and "speed shows that it drafted" not in text
    assert "46.0 to 74.6 tok/s, and without drafting I estimate about 40 at most" in text


def test_the_old_claim_about_one_file_does_not_come_back():
    text = " ".join(README.split())
    assert "two different files under the tag `qwen3.8:27b`" in text
    assert "compares a card, a file and very probably drafting at once, and I cannot say how much each of them gave" in text
    assert "is not the card" not in text
    charts = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    assert "The two boxes hold two different files as qwen3.8:27b, and only the one on Box B is set to draft tokens" in charts
    assert "two RTX 5060 Ti → R9700 · other file, likely drafting" in charts
    old = [line for line in README.splitlines() if "nothing about the model or its flags" in line]
    assert len(old) == 1 and "Correction, 2026-12-29" in old[0]


def _paragraph(start):
    found = [" ".join(p.split()) for p in README.split("\n\n") if " ".join(p.split()).startswith(start)]
    assert len(found) == 1, (start, len(found))
    return found[0]


@pytest.mark.parametrize("start, parts", [
    ("The lane has since been re-derived", ("The 86.05 of the dense model is with drafting, and judging by its speed so is the 58.8", "I estimate at most about 40 tok/s")),
    ("**Cross-box.**", ("two different files", "only the one on Box B is set to draft", "says little about the cards")),
    ("The dense model of this study is not one file.", ("two different files", "is set to draft with its MTP head", "do not compare the cards",
                                                        "53.5 tok/s is above the 40 or so that I estimate for this card without drafting")),
])
def test_every_place_that_compares_the_two_boxes_says_it(start, parts):
    text = _paragraph(start)
    for part in parts:
        assert part in text, part


def test_the_speeds_that_the_text_calls_drafted_are_above_what_the_card_allows():
    allowed = 40                                                               # 640 GB/s over 16.8 GB is 38; see the test above
    audit, power = _paragraph("The lane has since been re-derived"), _paragraph("The dense model of this study")
    said = {m for m in re.findall(r"(\d+\.\d+) tok/s \(dense 27B\)|the dense model at (\d+\.\d+)", audit)}
    assert said == {("58.8", ""), ("", "86.05")}
    assert "the dense decode rates of the two boxes, 23.0 and 53.5 tok/s" in power
    log = [r for r in _rows("local_model_throughput.csv") if r["model"].startswith(DENSE) and r["device"] == "dgpu-b"]
    study = [r for r in _rows("power_undervolt.csv") if r["model"].startswith(DENSE) and r["device"] == "dgpu-b"]
    for value, rows in ((58.8, log), (86.05, log), (53.5, study)):
        assert value > allowed and value in {float(r["tok_per_sec"]) for r in rows}, value
    assert re.search(r"^\| Dense decode / 256 \| 5 \| \d+ \| 53\.5 \|", README, re.M)


def test_the_two_peaks_on_that_card_and_their_ratio_come_from_the_log():
    log = _rows("local_model_throughput.csv")
    def peak(model):
        return max(float(r["tok_per_sec"]) for r in log if r["model"] == model and r["device"] == "dgpu-b" and r["metric"] == "decode")
    moe, dense = peak("gemma4:26b-a4b-it-qat"), peak(DENSE)
    audit = _paragraph("The lane has since been re-derived")
    assert f"the MoE at {moe:.1f} tok/s and the dense model at {dense} — a different condition, {moe / dense:.2f}×" in audit


def test_the_pair_that_the_cross_box_chart_leaves_out_is_named():
    log = {r["box"]: r for r in _rows("local_model_throughput.csv") if r["model"] == "Muse-Glimmer-1.5-30B"}
    text = _paragraph("**Cross-box.**")
    assert f"{log['box-b']['tok_per_sec']} tok/s on Box B and {log['box-a']['tok_per_sec']} on Box A" in text
    assert "a part of the model on the CPU" in log["box-a"]["condition"] and "a part of the model was on the CPU on Box A" in text


def test_the_words_over_the_cross_box_charts_name_the_two_files():
    charts = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    assert "other card (also another file, likely with drafting)" in charts
    assert "same model tag, two machines" in charts and "different silicon" not in charts.split("p4 = [")[1].split("p5 = [")[0]
