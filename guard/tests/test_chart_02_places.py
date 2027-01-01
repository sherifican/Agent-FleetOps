"""Chart 02 names the card of each pair, and the log says the same."""
import csv
import pathlib
import re

REPO = pathlib.Path(__file__).resolve().parents[2]


def test_the_cards_in_the_rows_are_those_of_the_log():
    source = (REPO / "bench" / "make_charts.py").read_text(encoding="utf-8")
    rows = source[source.index("\nab = [\n"):source.index("\np2 = []\n")]
    with open(REPO / "bench" / "local_model_throughput.csv", encoding="utf-8", newline="") as f:
        log = list(csv.DictReader(f))
    def devices(model, clause):
        return {(r["box"], r["device"]) for r in log if r["model"] == model and clause in r["condition"]}
    for bench in ("auditor bench: ", "corroborate bench: ", "long-artifact bench: "):
        assert devices("gemma4:31b-it-qat", bench) == {("box-a", "")} and devices("gemma4:26b-a4b-it-qat", bench) == {("box-a", "dgpu-a")}
    assert '_GEMMA_PLACES = "card not recorded → one RTX 5060 Ti"' in source and rows.count("{_GEMMA_PLACES}") == 3
    assert devices("qwen3-coder:30b", "--spec-type") == {("box-a", "both-dgpu")}
    assert re.search(r'"both RTX 5060 Ti · same model \+ same prompt"\),\n    \("Ornith', rows)
    assert devices("Ornith-1.0-35B-A3B-MoE-Q4", "STOCK build") == {("box-a", "dgpu-a")}
    assert rows.count('"one RTX 5060 Ti · claimed win did NOT reproduce"') == 2
    assert devices("qwen3.8:27b", "2026-08-21 same-prompt device matrix") >= {("box-a", "both-dgpu"), ("box-b", "dgpu-b")}
