"""Gate for the readers of the actionable table: check_leg_contract.check(), research_properties.extract() and
actionable_rollup.parse_tables() see the same rows, each by the columns of its own table, and skip none silently.

Every data row carries a tag, `k1`, in its item and its action cell. The action `GET k1` is not one of the seven
words, so the checker and the properties name every row they read; the rollup returns the row or lists it as left
out. Rows that nobody may read are tagged `n1`. Arms named `control_*` pin behaviour that must not change.
"""
import itertools
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
import actionable_rollup as rollup  # noqa: E402
import check_leg_contract as clc  # noqa: E402
from guard.research_properties import extract  # noqa: E402

RELEVANCE = "\n".join(f"RELEVANCE: {p} = {'LOW' if p == 'Memory' else 'NONE'}" for p in clc.PROJECTS) + "\n"
S5 = "\n## §5 — ACTIONABLE ITEMS\n\n"
RULE = "| --- | --- | --- |\n"
HEAD = "| Item | Action | Why |\n" + RULE
NOTES = "| Term | Meaning | More |\n" + RULE + "| n1 | GET n1 | x |\n| n2 | GET n2 | x |\n"
WORDS = "| Word | Meaning |\n| --- | --- |\n| Item | Action to take |\n"        # a legend that looks like a header


def row(tag):
    return f"| {tag} | GET {tag} | because |\n"


def check(tmp_path, body):
    path = tmp_path / "RESULT_x.md"
    path.write_text(RELEVANCE + S5 + body, encoding="utf-8")
    return clc.check(str(path))


def tags(texts):
    return sorted(t.lower() for text in texts for t in re.findall(r"\b[kn]\d+\b", text, re.I))


def seen(tmp_path, body):
    """The tags of the rows each reader saw, after checking each reader's own count."""
    count, violations = check(tmp_path, body)
    checker = tags(v.split(": action ")[1] for v in violations if ": action " in v)
    p = extract(RELEVANCE + S5 + body)
    properties = tags(p["actions_in_vocab"].value)
    left_out = []
    rows = rollup.parse_tables(RELEVANCE + S5 + body, "RESULT", "a-video", left_out=left_out)
    harvest = tags([r["item"] for r in rows] + [action for _, _, _, action in left_out])
    assert (count, p["row_count"].value, len(rows) + len(left_out)) == (len(checker), len(properties), len(harvest))
    return {"checker": checker, "properties": properties, "rollup": harvest}


def everyone(*expected):
    return dict.fromkeys(("checker", "properties", "rollup"), sorted(expected))


TEXTS = {
    # rows without an item
    "empty-item": (HEAD + row("k1") + "|  | GET k2 | because |\n" + row("k3"), "k1 k2 k3"),
    "dash-item": (HEAD + row("k1") + "| - | GET k2 | because |\n", "k1 k2"),
    "em-dash-item": (HEAD + row("k1") + "| — | GET k2 | because |\n", "k1 k2"),
    "double-pipe-item": (HEAD + "|| GET k1 | because |\n", "k1"),
    # another table directly below or above
    "notes-below": (HEAD + row("k1") + NOTES, "k1"),
    "wider-notes-below": (HEAD + row("k1") + "| A | B | C | D |\n|---|---|---|---|\n| n1 | GET n1 | x | y |\n", "k1"),
    "column-named-test": (HEAD + row("k1") + "| Suite | Test | Result |\n" + RULE + "| n1 | GET n1 | x |\n", "k1"),
    "notes-below-too-short-for-an-action": (
        "| Item | What | Action |\n" + RULE + "| k1 | it | GET k1 |\n| Term | Meaning |\n|---|---|\n| n1 | GET n1 |\n", "k1"),
    "notes-below-too-short-for-a-priority": (
        "| Item | Action | Priority |\n" + RULE + "| k1 | GET k1 | P1 |\n| Term | Meaning |\n|---|---|\n| n1 | GET n1 |\n", "k1"),
    "notes-between": (HEAD + row("k1") + NOTES + HEAD + row("k2"), "k1 k2"),
    "lookalike-above": (WORDS + "| n1 | GET n1 |\n| n2 | GET n2 |\n" + HEAD + row("k1"), "k1"),
    "lookalike-with-dashes-above": (WORDS + "| - | - |\n| n1 | GET n1 |\n\n" + HEAD + row("k1"), "k1"),
    "swapped-below": (HEAD + row("k1") + "| Action | Item | Why |\n" + RULE + "| GET k2 | k2 | because |\n", "k1 k2"),
    "contract-words-in-the-lower-header": (
        HEAD + row("k1") + "| Item | Action: GET or TRY | Why |\n" + RULE + row("k2"), "k1 k2"),
    # headers
    "no-separator": ("| Item | Action | Why |\n" + row("k1") + row("k2"), "k1 k2"),
    "two-columns": ("| Item | Action |\n|---|---|\n| k1 | GET k1 |\n", "k1"),
    "bold-header": ("| **Item** | `Action` | Why |\n" + RULE + row("k1"), "k1"),
    "title-row-above-single-dashes": ("| Rejected |\n| Item | Action |\n| - | - |\n| k1 | GET k1 |\n", "k1"),
}


@pytest.mark.parametrize("body, expected", TEXTS.values(), ids=TEXTS.keys())
def test_all_readers_see_the_same_rows(tmp_path, body, expected):
    assert seen(tmp_path, body) == everyone(*expected.split())


CONTROLS = {
    "one-table": (HEAD + row("k1") + row("k2"), "k1 k2"),
    "blank-line-between": (HEAD + row("k1") + "\n" + NOTES + "\n" + HEAD + row("k2"), "k1 k2"),
    "only-notes": (NOTES, ""),
    "notes-above": (NOTES + HEAD + row("k1"), "k1"),
    "same-order-below": (HEAD + row("k1") + HEAD + row("k2"), "k1 k2"),
    "divided-rows": (HEAD + row("k1") + RULE + row("k2"), "k1 k2"),
    "divided-below-an-empty-action": (HEAD + row("k1") + "|  |  |  |\n" + RULE + row("k2"), "k1 k2"),
    "only-empty-and-dash-rows": (HEAD + "|  |  |  |\n| - | - | - |\n| :-: | -- |  |\n" + row("k1"), "k1"),
    "single-dashes-as-separator": ("| Item | Action | Why |\n| - | - | - |\n" + row("k1"), "k1"),
}


@pytest.mark.parametrize("body, expected", CONTROLS.values(), ids=CONTROLS.keys())
def test_control_all_readers_see_the_rows_of_plain_tables(tmp_path, body, expected):
    assert seen(tmp_path, body) == everyone(*expected.split())


def test_all_readers_agree_on_every_order_of_tables(tmp_path):
    """Up to three tables of six kinds, with and without a blank line between them."""
    kinds = {
        "plain": HEAD + "| %s | GET %s | because |\n",
        "swapped": "| Why | Action | Item |\n" + RULE + "| because | GET %s | %s |\n",
        "first-column": "| Action | Priority | Item |\n" + RULE + "| GET %s | P1 | %s |\n",
        "no-item": HEAD + "| - | GET %s | because |\n",
        "notes": "| Term | Meaning | More |\n" + RULE + "| GET %s | GET %s | GET |\n",
        "lookalike": WORDS + "| %s | GET %s |\n",
    }
    wrong, tried = [], 0
    for n in (1, 2, 3):
        for names in itertools.product(kinds, repeat=n):
            for gap in ("", "\n"):
                body, expected = [], []
                for i, name in enumerate(names):
                    tag = ("n%d" if name in ("notes", "lookalike") else "k%d") % i
                    body.append(kinds[name].replace("%s", tag))
                    expected += [tag] if tag[0] == "k" else []
                tried += 1
                if seen(tmp_path, gap.join(body)) != everyone(*expected):
                    wrong.append((names, gap))
    assert (wrong, tried) == ([], 2 * (6 + 36 + 216))


@pytest.mark.parametrize("word", ["GET", "get", "TRY", "**MONITOR**"])
def test_control_a_separator_below_a_row_only_divides_the_table(tmp_path, word):
    """Read as a header, the row and every row below it would be lost without a word."""
    rows, violations = check(tmp_path, HEAD + f"| uv | {word} | r |\n" + RULE + "| pip | YOINK | r |\n")
    assert rows == 2 and violations[-1] == "row 'pip': action 'YOINK' not in the closed vocabulary"
    assert len(violations) == (1 if word.upper() == "GET" else 2)


@pytest.mark.parametrize("cells", ["YOINK | P1 | r", "SKIP | `p2` | r", "YOINK | P0"], ids=["word", "code", "short"])
def test_control_a_valid_priority_marks_a_row_above_a_separator_too(tmp_path, cells):
    body = "| Item | Action | Priority | Why |\n|---|---|---|---|\n| uv | %s |\n|---|---|---|---|\n| pip | TRY | P1 | r |\n"
    rows, violations = check(tmp_path, body % cells)
    assert rows == 2
    assert violations == [f"row 'uv': action '{cells.split()[0]}' not in the closed vocabulary",
                          "row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"]


# --- a row without an item --------------------------------------------------------------------------------

def test_a_row_without_an_item_is_a_violation_also_with_a_valid_action(tmp_path):
    body = HEAD + "| uv | GET | r |\n|  | VET | r |\n"
    assert check(tmp_path, body) == (2, ["row '2 of §5': no item"])
    count = extract(RELEVANCE + S5 + body)["row_count"]
    assert (count.ok, count.value, count.detail) == (True, 2, "1 of them without an item, a contract violation")
    left_out = []
    assert [r["item"] for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)] == ["uv"]
    assert left_out == [("RESULT", "v", "", "VET")]


def test_a_bad_action_without_an_item_is_named_by_both(tmp_path):
    body = HEAD + "| uv | GET | r |\n|  | TRY | r |\n"
    assert check(tmp_path, body) == (
        2, ["row '2 of §5': no item", "row '2 of §5': INVENTED VERB 'TRY' — use VET or EXPLORE"])
    p = extract(RELEVANCE + S5 + body)
    assert p["actions_in_vocab"].value == ("TRY",)
    assert p["no_banned_verbs"].value == (("(no item)", "TRY (use VET or EXPLORE)"),)


def test_the_rollup_says_which_rows_it_left_out(tmp_path):
    results = tmp_path / "research" / "results"
    results.mkdir(parents=True)
    (results / "RESULT_a-video.md").write_text(
        S5 + HEAD + "| uv | GET | r |\n| ruff | TRY | r |\n|  | VET | r |\n", encoding="utf-8")
    run = subprocess.run([sys.executable, str(REPO / "actionable_rollup.py")], capture_output=True, text=True,
                         encoding="utf-8", env=dict(os.environ, VIDEO_ROOT=str(tmp_path), PYTHONIOENCODING="utf-8"))
    assert run.returncode == 0, run.stderr
    assert "rollup: 1 rows -> 1 distinct items" in run.stdout
    assert run.stdout.endswith("  left out: 2 rows without an item or without one of the seven actions\n"
                               "    RESULT a-video: item 'ruff', action 'TRY'\n"
                               "    RESULT a-video: item '', action 'VET'\n")


LEDGER = ("# First video\n\n## Actionable items\n\n" + HEAD + "| uv | GET | r |\n" + "\n# Second video\n\n" + HEAD
          + "| ruff | VET | r |\n| pip | TRY | r |\n")


def test_control_a_ledger_row_belongs_to_the_video_named_above_it():
    def videos(**kw):
        return [(r["item"], r["video"]) for r in rollup.parse_tables(LEDGER, "LEDGER", "(vision ledger)", **kw)]
    assert videos(track_headings=True) == [("uv", "First video"), ("ruff", "Second video")]
    assert videos() == [("uv", "(vision ledger)"), ("ruff", "(vision ledger)")]


def test_a_ledger_row_that_is_left_out_is_named_with_its_video(tmp_path, monkeypatch):
    (tmp_path / "video").mkdir()
    (tmp_path / "video" / "ACTIONABLE_ITEMS_LEDGER.md").write_text(LEDGER, encoding="utf-8")
    monkeypatch.setattr(rollup, "BASE", str(tmp_path))
    left_out = []
    assert [r["item"] for r in rollup.collect(left_out)] == ["uv", "ruff"]
    assert left_out == [("LEDGER", "Second video", "pip", "TRY")]


# --- one rule for the priority and the action cell --------------------------------------------------------

def verdicts(tmp_path, body, prop):
    return check(tmp_path, body)[1] == [], extract(RELEVANCE + S5 + body)[prop].ok


@pytest.mark.parametrize("cell", ["high", "HIGH", "-", "—", "n/a", "P3", "P0 P1"])
def test_both_refuse_a_priority_that_is_not_one_of_the_three(tmp_path, cell):
    body = f"| Item | Action | Priority |\n{RULE}| uv | GET | {cell} |\n"
    assert verdicts(tmp_path, body, "priorities_in_vocab") == (False, False)
    assert check(tmp_path, body)[1] == [f"row 'uv': priority '{cell}' is not P0/P1/P2"]


@pytest.mark.parametrize("line", ["| uv |  | r |\n", "| uv |\n", "| uv | ** | r |\n", "| uv | - | r |\n"],
                         ids=["empty", "short-row", "only-emphasis", "dash"])
def test_both_refuse_a_row_without_an_action(tmp_path, line):
    assert verdicts(tmp_path, HEAD + line, "actions_in_vocab") == (False, False)
    assert check(tmp_path, HEAD + line) == (1, ["row 'uv': no action"])


def test_an_empty_action_is_visible_in_the_detail():
    assert extract(S5 + HEAD + "| uv |  | r |\n")["actions_in_vocab"].detail == (
        "actions outside the vocabulary: (empty)")


@pytest.mark.parametrize("cell", ["P0", "p1", "**P2**", "`P1`", "P1 (soon)", ""])
def test_control_both_accept_these_priorities(tmp_path, cell):
    body = f"| Item | Action | Priority |\n{RULE}| uv | GET | {cell} |\n"
    assert verdicts(tmp_path, body, "priorities_in_vocab") == (True, True)


def test_control_the_shipped_result_template_is_clean_to_both():
    path = REPO / "templates" / "video-research" / "RESULT.md.template"
    p = extract(path.read_text(encoding="utf-8"))
    assert clc.check(str(path)) == (1, [])
    assert p["actions_in_vocab"].ok and p["priorities_in_vocab"].ok and p["row_count"].detail == ""
