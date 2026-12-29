"""The section "Drafting on the R9700" of the root README against the files it speaks of.

Every speed ratio, range and yes/no of its prose is computed here from `bench/draft_models.csv`. The numbers that come from run
notes and are in no file are listed by name, so that a new one cannot slip in between the measured ones.
"""

import csv
import re
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
README = (REPO / "README.md").read_text(encoding="utf-8")
SECTION = README.split("\n### Drafting on the R9700\n")[1].split("\n### The boxes\n")[0]
PROSE = " ".join(re.sub(r"^!\[.*$", "", SECTION, flags=re.M).split())
QWEN4, DENSE = "Qwen4-35B-A3B", "qwen3.8:27b"
HEAD, NEW, OLD, DFLASH = "built-in MTP head", "MTP file of 2026-12-07", "MTP file of 2026-12-04", "DFlash2 drafter"
PROMPTS = {QWEN4: ["code", "prose", "edit", "json"], DENSE: ["code", "prose", "table", "math"]}
NOT_IN_THE_FILES = [
    "The file costs about 1.5 GB more memory on the card than the built-in head.",
    "With a context of 32,768 and a prompt of about 27,900 tokens it fits and the model recalled 3 of 3 planted facts.",
    "With a context of 131,072 neither fits beside the model",
    "a prompt of about 122,000 tokens was not read within the time that I gave it, 15 minutes with the head and 11 with the file.",
    "Without drafting the same prompt was read at about 1,950 tok/s and the answer came at 64 to 68.",
]


def _rows(name):
    with open(REPO / "bench" / name, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


ROWS = _rows("draft_models.csv")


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
    assert f"That is {times(min(head))} to {times(max(head))} the speed without drafting." in PROSE
    same = ratios(DENSE, (DFLASH, 3), (HEAD, 3)).values()
    assert f"only {times(min(same))} to {times(max(same))} as fast as the head at the same 3 tokens" in PROSE
    longer = ratios(DENSE, (DFLASH, 7), (HEAD, 4))
    prose = longer.pop("prose")
    assert min(longer.values()) > 1 > prose
    assert (f"it beats the head at 4 on code, table and math, by {times(min(longer.values()))} to {times(max(longer.values()))}, "
            f"and loses on prose, {times(prose)}") in PROSE


def test_what_is_said_about_the_text_is_in_the_csv():
    def same(model, draft, length):
        return {p for p in PROMPTS[model] if cell(model, draft, length, p)["same_text_as_no_draft"] == "yes"}

    for draft, length in ((HEAD, 2), (HEAD, 3), (NEW, 2), (NEW, 3), (OLD, 2), (OLD, 3)):
        assert same(QWEN4, draft, length) == {"edit", "json"}
    assert "the edit and the JSON came out the same as without drafting, and the code and the prose did not, with every drafter" in PROSE
    assert same(DENSE, HEAD, 3) == same(DENSE, DFLASH, 3) == set(PROMPTS[DENSE])
    assert all(same(DENSE, *s) < set(PROMPTS[DENSE]) for s in ((HEAD, 4), (DFLASH, 7)))
    assert "all four texts were the same at 3 tokens; at 4 and at 7 some were not" in PROSE


def test_the_sample_sizes_and_settings():
    assert {r["n_runs"] for r in ROWS} == {"3", "6"}
    assert "the median of six runs or of three" in PROSE
    assert all("temperature 0" in r["condition"] and "thinking off" in r["condition"] for r in ROWS)
    assert {(r["box"], r["device"]) for r in ROWS} == {("box-b", "dgpu-b")}


def test_no_other_number_stands_in_the_prose():
    text = PROSE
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
    alt = re.search(r"!\[([^\]]*)\]\(bench/09_draft_models\.png\)", README)[1]
    plain = {m: [speed(m, "none", None, p) for p in PROMPTS[m]] for m in PROMPTS}
    top = [speed(QWEN4, NEW, 3, p) for p in PROMPTS[QWEN4]]
    for part in (f"{min(plain[QWEN4])} to {max(plain[QWEN4])} tokens per second without",
                 f"up to {top[0]} on code, {top[1]} on prose, {top[2]} on an edit and {top[3]} on JSON with the newer MTP file",
                 f"{min(plain[DENSE])} to {max(plain[DENSE])} without", f"{speed(DENSE, HEAD, 4, 'code')} on code with its own head at 4",
                 f"{speed(DENSE, DFLASH, 7, 'code')} with DFlash2 at 7"):
        assert part in alt, part


@pytest.mark.parametrize("path", ["README.md", "bench/README.md"])
def test_both_documents_say_that_the_tag_is_two_files(path):
    text = " ".join((REPO / path).read_text(encoding="utf-8").split())
    log = [r for r in _rows("local_model_throughput.csv") if r["model"] == DENSE and r["device"] == "dgpu-b"]
    plain = {r["tok_per_sec"] for r in log if "no draft" in r["condition"] and "decode" == r["metric"]}
    assert "30.8" in plain and max(map(float, plain)) < 31
    assert "two" in text and "30.8" in text and DENSE in text
    drafted = [r["tok_per_sec"] for r in log if "ollama drafts with the MTP head" in r["condition"]]
    assert drafted == ["86.05"]
