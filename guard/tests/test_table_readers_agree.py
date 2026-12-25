"""Gate for the readers of the actionable table: check_leg_contract.check(), research_properties.extract() and
actionable_rollup.parse_tables() see the same rows, each by the columns of its own table, and skip none silently.

Every data row carries a tag, `k1`, in its item and its action cell. The action `GET k1` is not one of the seven
words, so the checker and the properties name every row they read; the rollup harvests the row or lists it as left
out. Rows of other tables are tagged `n1`. Arms named `control_*` pin behaviour that must not change.
"""
import itertools
import os
import random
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
    """What each reader read, and what it says it did not read. For the rollup: harvested, without an item, unread."""
    count, violations = check(tmp_path, body)
    unread = [re.fullmatch(r"line '\|\s*(.*?)\s*(?:\|.*)?' directly below the table, .* (\d+) line\(s\) not judged", v)
              for v in violations if v.startswith("line ")]
    checker = tags(v.split(": action ")[1] for v in violations if ": action " in v)
    p = extract(RELEVANCE + S5 + body)
    properties = tags(p["actions_in_vocab"].value)
    left_out = []
    rows = rollup.parse_tables(RELEVANCE + S5 + body, "RESULT", "a-video", left_out=left_out)
    named = {reason: [(item, action) for *_, item, action, why in left_out if why == reason] for *_, reason in left_out}
    broken = named.pop(UNREAD, [])
    no_item = tags(action for _, action in named.pop("no item", []))
    refused = named.pop("not one of the seven actions", [])
    assert named == {} and rows == [], "every tagged action has extra text"
    harvest = tags(item for item, _ in refused)
    assert (count, p["row_count"].value, len(harvest) + len(no_item)) == (
        len(checker), len(properties), len(refused) + len(no_item))
    assert ("directly below a table" in p["actions_in_vocab"].detail) == bool(broken)
    unnamed = [int(v.split()[1][1:]) for v in violations if v.endswith("of §5': no item")]
    detail = p["row_count"].detail
    assert not detail or detail.startswith("no item, a contract violation, in row ")
    return {"checker": (checker, unnamed, sum(int(m[2]) for m in unread)),
            "properties": (properties, [int(n) for n in re.findall(r"\d+", detail)]),
            "rollup": (harvest, no_item, len(broken), sorted(set(tags(cell for cells in broken for cell in cells))))}


UNREAD = "a broken row, or a table that needs a blank line above it"


def everyone(read, no_item="", lines=0, unread=""):
    read, no_item, unread = (sorted(x.split()) for x in (read, no_item, unread))
    both = sorted(read + no_item)            # the tags are numbered in the order of the text
    unnamed = [n for n, tag in enumerate(both, 1) if tag in no_item]
    return {"checker": (both, unnamed, lines), "properties": (both, unnamed),
            "rollup": (read, no_item, lines, unread)}


TEXTS = {
    # name: (body, rows with an item, rows without one, how many lines are named as not read, the tags in them)
    "empty-item": (HEAD + row("k1") + "|  | GET k2 | because |\n" + row("k3"), "k1 k3", "k2"),
    "dash-item": (HEAD + row("k1") + "| - | GET k2 | because |\n", "k1", "k2"),
    "em-dash-item": (HEAD + row("k1") + "| — | GET k2 | because |\n", "k1", "k2"),
    "double-pipe-item": (HEAD + "|| GET k1 | because |\n", "", "k1"),
    # another table directly below: it may be a broken row, so it is named and not judged
    "notes-below": (HEAD + row("k1") + NOTES, "k1", "", 3, "n1 n2"),
    "wider-notes-below": (HEAD + row("k1") + "| A | B | C | D |\n|---|---|---|---|\n| n1 | GET n1 | x | y |\n",
                          "k1", "", 2, "n1"),
    "column-named-test": (HEAD + row("k1") + "| Suite | Test | Result |\n" + RULE + "| n1 | GET n1 | x |\n",
                          "k1", "", 2, "n1"),
    "notes-between": (HEAD + row("k1") + NOTES + HEAD + row("k2"), "k1 k2", "", 3, "n1 n2"),
    "swapped-below": (HEAD + row("k1") + "| Action | Item | Why |\n" + RULE + "| GET k2 | k2 | because |\n", "k1 k2"),
    # another table directly above
    "lookalike-above": (WORDS + "| n1 | GET n1 |\n| n2 | GET n2 |\n" + HEAD + row("k1"), "k1"),
    "single-dashes-below-notes": (NOTES + "| Item | Action |\n| - | - |\n| k1 | GET k1 |\n\n" + HEAD + row("k2"), "k1 k2"),
    "single-dashes-below-notes-and-longer-names": (
        NOTES + "| Item name | Action plan |\n| - | - |\n| k1 | GET k1 |\n", "k1"),
    "no-separator-below-notes": (NOTES + "| Item | Action |\n| n3 | GET n3 |\n", ""),
    "a-legend-explains-the-word-item": (
        HEAD + row("k1") + "\n| Field | Alias |\n|---|---|\n| Item | Action |\n| n1 | GET n1 |\n", "k1"),
    "nor-does-it-end-lines-that-are-not-read": (
        HEAD + row("k1") + "| Field | Alias |\n|---|---|\n| Item | Action |\n| n1 | GET n1 |\n", "k1", "", 3, "n1"),
    "a-separator-does-end-them": (
        HEAD + row("k1") + "| Field | Alias |\n|---|---|\n| n1 | GET n1 |\n| Item | Action |\n| - | - |\n| k2 | GET k2 |\n",
        "k1 k2", "", 2, "n1"),
    # a row by the columns above, and a header with the action elsewhere
    "action-in-another-column": (
        "| Item | Action |\n|---|---|\n| k1 | GET k1 |\n| Item | GET | Action |\n" + RULE + "| n1 | VET | TRY |\n",
        "k1", "", 2, "n1"),
    "action-in-another-column-above-single-dashes": (
        "| Item | Action |\n|---|---|\n| k1 | GET k1 |\n| Item | GET | Action |\n|-|-|-|\n| n1 | VET | TRY |\n",
        "k1", "", 2, "n1"),
    "swapped-below-above-single-dashes": (
        HEAD + row("k1") + "| Item | Why | Action |\n|-|-|-|\n| n1 | n1 | GET n1 |\n", "k1", "", 2, "n1"),
    "first-below-the-last-heading": (
        HEAD + row("k1") + "\n### More\n\n| Picks |\n| Item name | Action plan |\n| k2 | GET k2 |\n", "k1 k2"),
    # separators and headers
    "divider-without-a-leading-pipe": (HEAD + row("k1") + "--- | --- | ---\n" + row("k2"), "k1 k2"),
    "divider-with-a-tab": (HEAD + row("k1") + "---\t--- | ---\n" + row("k2"), "k1 k2"),
    "no-separator": ("| Item | Action | Why |\n" + row("k1") + row("k2"), "k1 k2"),
    "two-columns": ("| Item | Action |\n|---|---|\n| k1 | GET k1 |\n", "k1"),
    "bold-header": ("| **Item** | `Action` | Why |\n" + RULE + row("k1"), "k1"),
    "bold-header-with-longer-names": ("| **Item name** | **Action to take** | Why |\n" + RULE + row("k1"), "k1"),
    "bold-names-without-a-separator": (HEAD + row("k1") + "\n| **Item name** | **Action to take** |\n| n1 | GET n1 |\n", "k1"),
    "title-row-above-single-dashes": ("| Rejected |\n| Item | Action |\n| - | - |\n| k1 | GET k1 |\n", "k1"),
    "title-row-without-a-separator": ("| Rejected |\n| Item | Action |\n| k1 | GET k1 |\n\n" + HEAD + row("k2"), "k1 k2"),
    "title-row-and-longer-names": ("| Rejected |\n| Item name | Action plan |\n| k1 | GET k1 |\n| k2 | GET k2 |\n", "k1 k2"),
    "later-title-row-and-longer-names": (
        HEAD + row("k1") + "\n| Rejected |\n| Item name | Action plan |\n| - | - |\n| k2 | GET k2 |\n", "k1 k2"),
}


@pytest.mark.parametrize("body, expected", [(t[0], t[1:]) for t in TEXTS.values()], ids=TEXTS.keys())
def test_all_readers_see_the_same_rows(tmp_path, body, expected):
    assert seen(tmp_path, body) == everyone(*expected)


CONTROLS = {
    "one-table": (HEAD + row("k1") + row("k2"), "k1 k2"),
    "blank-line-between": (HEAD + row("k1") + "\n" + NOTES + "\n" + HEAD + row("k2"), "k1 k2"),
    "only-notes": (NOTES, ""),
    "later-legend-without-a-separator": (
        HEAD + row("k1") + "\n| Word | Meaning |\n| Item | Action to take |\n| n1 | GET n1 |\n| n2 | GET n2 |\n", "k1"),
    "notes-above": (NOTES + HEAD + row("k1"), "k1"),
    "same-order-below": (HEAD + row("k1") + HEAD + row("k2"), "k1 k2"),
    "divided-rows": (HEAD + row("k1") + RULE + row("k2"), "k1 k2"),
    "divided-below-an-empty-row": (HEAD + row("k1") + "|  |  |  |\n" + RULE + row("k2"), "k1 k2"),
    "only-empty-and-dash-rows": (HEAD + "|  |  |  |\n| - | - | - |\n| :-: | -- |  |\n" + row("k1"), "k1"),
    "same-action-column-above-single-dashes": (
        "| Action | Item |\n|---|---|\n| GET k1 | k1 |\n|-|-|\n| GET k2 | k2 |\n", "k1 k2"),
    "single-dashes-as-separator": ("| Item | Action | Why |\n| - | - | - |\n" + row("k1"), "k1"),
}


@pytest.mark.parametrize("body, expected", CONTROLS.values(), ids=CONTROLS.keys())
def test_control_all_readers_see_the_rows_of_plain_tables(tmp_path, body, expected):
    assert seen(tmp_path, body) == everyone(expected)


def test_all_readers_agree_on_every_order_of_tables(tmp_path):
    """Up to three tables of six kinds, with and without a blank line between them."""
    kinds = {
        "plain": HEAD + "| %s | GET %s | because |\n",
        "swapped": "| Why | Action | Item |\n" + RULE + "| because | GET %s | %s |\n",
        "first-column": "| Action | Priority | Item |\n" + RULE + "| GET %s | P1 | %s |\n",
        "no-item": HEAD + "| - | GET %s | because |\n",
        "notes": "| Term | Meaning | More |\n" + RULE + "| GET %s | GET %s | GET %s |\n",
        "lookalike": WORDS + "| %s | GET %s | %s |\n",
    }
    wrong, tried = [], 0
    for n in (1, 2, 3):
        for names in itertools.product(kinds, repeat=n):
            for gap in ("", "\n"):
                body, read, no_item, lines, unread, below = [], "", "", 0, "", False
                for i, name in enumerate(names):
                    tag = ("n%d" if name in ("notes", "lookalike") else "k%d") % i
                    body.append(kinds[name].replace("%s", tag))
                    if tag[0] == "k":
                        read, no_item, below = read + (" " + tag) * (name != "no-item"), no_item + (
                            " " + tag) * (name == "no-item"), not gap
                    elif below:          # directly below a table of ours, or below lines that are
                        lines, unread = lines + (2 if name == "notes" else 3), unread + " " + tag
                tried += 1
                if seen(tmp_path, gap.join(body)) != everyone(read, no_item, lines, unread):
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


COLUMNS = ["Item", "What it is", "Bucket", "Action", "Priority", "Why", "[MM:SS]"]
UV = {"Item": "uv", "What it is": "package manager", "Bucket": "Memory", "Action": "GET", "Priority": "P1",
      "Why": "unlinted scripts", "[MM:SS]": "04:12"}
BROKEN = {
    "short-with-a-priority": {"Item": "uv", "Priority": "P1"},
    "annotated-priority": {"Item": "uv", "Priority": "P1 (soon)", "Action": "SKIP"},
    "unknown-action": {"Item": "uv", "Action": "SKIP", "Why": "r"},
    "bad-everything": {"Item": "uv", "Bucket": "DevOps", "Action": "HOLD as fact", "Priority": "P7"},
    "only-an-item": {"Item": "uv"},
    "only-a-reason": {"Why": "more of the reason"},
    "names-like-a-header": {"Item": "**Item cache**", "Action": "SKIP", "Why": "**Action trace**"},
    "names-like-a-header-and-valid": {"Item": "Item cache", "Action": "GET", "Priority": "P1", "Why": "Action trace"},
}


def line(cells, columns):
    return "| " + " | ".join(cells.get(c, "") for c in columns) + " |\n"


def cells_of(text, columns):
    return dict(zip(columns, [c.strip() for c in text.strip()[1:-1].split("|")]))


@pytest.mark.parametrize("cells", BROKEN.values(), ids=BROKEN.keys())
def test_a_separator_below_a_broken_row_hides_nothing(tmp_path, cells):
    """The row was read as the header of a table nobody asked for, and a bad row below it passed without a word."""
    for columns in (COLUMNS, COLUMNS[::-1], ["Item", "Action", "Why"], ["Item", "Priority", "Action", "Why"]):
        for rule in ("|---|\n", "| " + "--- | " * len(columns) + "\n", "| " + "- | " * len(columns) + "\n"):
            for text in (line(cells, columns), line(cells, columns).rstrip(" |\n") + " |\n"):
                rest = [line(dict(UV, Item="pip", Action="TRY"), columns), line(dict(UV, Item="ruff"), columns)]
                body = line(dict(zip(COLUMNS, COLUMNS)), columns) + "|---" * len(columns) + "|\n" + text + rule + "".join(rest)
                broken = cells_of(text, columns)
                known = broken.get("Priority") == "P1" or broken.get("Action", "?") in ("", "GET")
                two_names = broken.get("Item") == "Item cache" and broken.get("Why") == "Action trace"
                unread = two_names or "--" in rule and not known

                expected = []                # (item, action, why it is left out) of each row, in order
                for row_cells in (broken, *(cells_of(t, columns) for t in rest)):
                    item, action = (row_cells.get(c, "").replace("*", "") for c in ("Item", "Action"))
                    expected.append((item, action, UNREAD if unread else "no item" if not item else
                                     "" if action == "GET" else "not one of the seven actions"))
                left_out = []
                harvest = [(r["item"], r["action"], "") for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)]
                assert harvest == [e for e in expected if not e[2]], body
                assert [e[2:] for e in left_out] == [e for e in expected if e[2]], body

                rows, violations = check(tmp_path, body)
                p = extract(RELEVANCE + S5 + body)
                assert rows == p["row_count"].value == (0 if unread else 3), body
                assert not p["actions_in_vocab"].ok
                assert [v.split("— ")[1] for v in violations if v.startswith("line ")] == ["3 line(s) not judged"] * unread
                assert ("row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE" in violations) == (not unread), body
                assert ("row '1 of §5': no item" in violations) == (not unread and not broken.get("Item")), body


def test_a_header_with_its_action_elsewhere_is_not_read_by_the_columns_above(tmp_path):
    """Its own cell says GET where the table above has the action, so TRY was never looked at."""
    body = "| Item | Action |\n|---|---|\n| uv | GET |\n| Item | GET | Action |\n|---|---|---|\n| pip | VET | TRY |\n"
    rows, violations = check(tmp_path, body)
    assert rows == 1 and len(violations) == 1 and violations[0].startswith("line '| Item | GET | Action |' directly below")
    p = extract(RELEVANCE + S5 + body)["actions_in_vocab"]
    assert (p.ok, p.value) == (False, ("GET",)) and p.detail.startswith("not judged, directly below a table")
    apart = body.replace("| Item | GET", "\n| Item | GET")
    assert check(tmp_path, apart) == (2, ["row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"])


@pytest.mark.parametrize("rule", ["|-|-|-|\n", "| - | - | - |\n", "|:-:|:-|-:|\n", "- | - | -\n", "|-|\n"])
def test_single_dashes_do_not_hide_an_action_that_moved(tmp_path, rule):
    """The checker called this clean and the rollup harvested pip as VET, although its action is TRY."""
    body = "| Item | Action |\n|---|---|\n| uv | GET |\n| Item | GET | Action |\n" + rule + "| pip | VET | TRY |\n"
    assert check(tmp_path, body) == (1, [
        "line '| Item | GET | Action |' directly below the table, above a separator: a broken row, or another table, "
        "which needs a blank line above it — 2 line(s) not judged"])
    p = extract(RELEVANCE + S5 + body)["actions_in_vocab"]
    assert (p.ok, p.value, p.error) == (False, ("GET",), None)
    left_out = []
    assert [r["item"] for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)] == ["uv"]
    assert left_out == [("RESULT", "v", "Item", "GET", UNREAD), ("RESULT", "v", "pip", "VET", UNREAD)]


def test_a_header_line_directly_above_a_heading_is_no_table(tmp_path):
    """Read on, it would judge rows of the next section; read as an empty table, it would excuse a missing one."""
    rows, violations = check(tmp_path, "| Item | Action |\n### More\n| pip | TRY |\n")
    assert rows == 0 and len(violations) == 1 and violations[0].startswith("NO §5 actionable table found")


def test_a_header_that_is_a_row_with_the_action_in_the_same_column_is_read_as_a_row(tmp_path):
    body = HEAD + "| uv | GET | r |\n| Item | Action: GET or TRY | Why |\n" + RULE + "| pip | YOINK | r |\n"
    assert check(tmp_path, body) == (3, ["row 'Item': INVENTED VERB 'TRY' — use VET or EXPLORE",
                                         "row 'pip': action 'YOINK' not in the closed vocabulary"])
    left_out = []
    assert [r["item"] for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)] == ["uv"]
    assert [(item, why) for _, _, item, _, why in left_out] == [
        ("Item", "more than one action"), ("pip", "not one of the seven actions")]


# --- random texts ------------------------------------------------------------------------------------------

OURS = ["| Item | Action | Priority |", "| Action | Item | Priority |", "| Item | Priority | Action |", "| **Item** | **Action** | Why |"]
LINES = {   # every line that is not a header holds its tag in two of three cells, so in the item or the action cell
    "data": ["| {t} | GET {t} | P1 |", "| GET {t} | {t} | P1 |", "| {t} | P1 | VET {t} |", "| {t} | TRY {t} | P1 |",
             "| {t} | SKIP {t} | r |", "| {t} | P1 (soon) | HOLD {t} |", "| - | GET {t} | {t} |", "|  | {t} | {t} |", "| {t} |",
             "| {t} | {t} |"],
    "notes": ["| Term {t} | Meaning {t} | x |", "| Title {t} |", "| Item {t} | Verdict {t} | x |"],
    "maybe": ["| Item name | Action plan | Why |", "| Item | GET | Action |", "| **Item cache** | GET | **Action trace** |"],
    "rule": ["|---|---|---|", "|---|---|---|", "|---|", "--- | ---", "---\t--- | ---", "| - | - | - |"],
    "empty": ["|  |  |  |", "| — | — | — |"],
    "between": ["", "", "Some text.", "### More"],
}


def random_lines(rnd, number):
    """A mix of tables as (kind, line), the lines numbered from `number`."""
    out = []
    for _ in range(rnd.randint(1, 4)):
        if rnd.random() < .7:
            out.append(("ours", rnd.choice(OURS)))
            out += [("rule", rnd.choice(LINES["rule"]))] if rnd.random() < .85 else []
        for _ in range(rnd.randint(1, 6)):
            kind = rnd.choice(["data"] * 5 + ["notes"] * 2 + ["maybe", "rule", "rule", "rule", "empty", "between"])
            out.append((kind, rnd.choice(LINES[kind]).format(t="t%d." % (number + len(out)))))
        out += [("between", "")] if rnd.random() < .4 else []
    return out


def test_a_section_is_read_the_same_alone_and_inside_its_report(tmp_path):
    rnd = random.Random(1222)

    def section(title, number):
        return f"## {title}\n" + "\n".join(text for _, text in random_lines(rnd, number)) + "\n"

    def harvest(text):
        left_out = []
        return rollup.parse_tables(text, "RESULT", "v", left_out=left_out), left_out

    def judged(text):
        path = tmp_path / "RESULT_x.md"
        path.write_text(RELEVANCE + text, encoding="utf-8")
        p = extract(RELEVANCE + text)
        return clc.check(str(path)), [p[n] for n in p if n not in ("word_count", "has_source_link")]

    read = 0
    for _ in range(400):
        before, five, after = section("§4 — Earlier", 100), section("§5 — ACTIONABLE ITEMS", 200), section("§6 — Later", 300)
        assert judged(before + five + after) == judged(five), before + five + after
        parts, whole = [harvest(x) for x in (before, five, after)], harvest(before + five + after)
        assert whole == tuple([x for part in parts for x in part[k]] for k in (0, 1)), before + five + after
        read += any(parts[0]) and any(parts[1])
    assert read > 100, "most texts must have rows in both sections"


def test_no_line_below_a_header_of_ours_disappears(tmp_path):
    """Lines above the first such header of a block are not meant: a notes table there is no table of items."""
    rnd, expected_lines = random.Random(2212), 0
    for _ in range(400):
        lines = random_lines(rnd, 100)
        body, wanted, ours = "\n".join(text for _, text in lines) + "\n", [], False
        for (kind, text), (below, _) in zip(lines, lines[1:] + [("between", "")]):
            if kind == "between":
                ours = False
            elif kind == "ours" and below == "rule" and text != "| **Item** | **Action** | Why |":
                ours = True
            elif ours and kind in ("data", "notes"):
                wanted += set(re.findall(r"t\d+\.", text))
        found = clc.find_tables(body.split("\n"))
        texts = ["|".join(cells) for _, rows in found for cells in rows]
        left_out = []
        rows = rollup.parse_tables(body, "RESULT", "v", left_out=left_out)
        named = [r["item"] + r["what"] + r["why"] for r in rows] + [item + action for _, _, item, action, _ in left_out]
        for tag in wanted:
            assert sum(tag in text for text in texts) == 1, (tag, body)
            assert sum(tag in text for text in named) == 1, (tag, body)
        count, violations = check(tmp_path, body)
        unread = sum(int(v.split("— ")[1].split()[0]) for v in violations if v.startswith("line "))
        assert count + unread == len(texts) == len(rows) + len(left_out), body
        assert count == extract(RELEVANCE + S5 + body)["row_count"].value, body
        expected_lines += len(wanted)
    assert expected_lines > 800, "the texts must have such lines"


def test_a_row_that_looks_like_a_header_is_kept_by_every_reader(tmp_path):
    """No separator follows it, so it divides nothing: it is a row, and the rows below it stay in the same table."""
    body = "| Item | Action |\n|---|---|\n| uv | GET |\n| Item | GET | Action |\n| pip | VET |\n"
    left_out = []
    rows = rollup.parse_tables(body, "RESULT", "v", left_out=left_out)
    assert [(r["item"], r["action"]) for r in rows] == [("uv", "GET"), ("Item", "GET"), ("pip", "VET")] and not left_out
    assert check(tmp_path, body) == (3, [])
    assert extract(RELEVANCE + S5 + body)["row_count"].value == 3


@pytest.mark.parametrize("above, rule, found", [
    ("| uv | SKIP | r |\n", "| - | - | - |\n", "row 'uv': action 'SKIP' not in the closed vocabulary"),
    ("| uv |  | r |\n", RULE, "row 'uv': no action"),
], ids=["single-dashes", "empty-action"])
def test_control_a_row_that_is_known_to_be_one_is_judged_and_so_are_those_below(tmp_path, above, rule, found):
    assert check(tmp_path, HEAD + above + rule + "| pip | TRY | r |\n") == (
        2, [found, "row 'pip': INVENTED VERB 'TRY' — use VET or EXPLORE"])


def test_a_title_of_one_cell_above_a_separator_is_named(tmp_path):
    rows, violations = check(tmp_path, HEAD + "| uv | GET | r |\n| Notes |\n|---|\n| see above |\n")
    assert rows == 1 and len(violations) == 1 and violations[0].startswith("line '| Notes |' directly below the table")


def test_the_finding_names_the_line_and_the_way_out(tmp_path):
    body = HEAD + "| uv | GET | r |\n| Term | Meaning | More |\n" + RULE + "| x | y | z |\n"
    assert check(tmp_path, body) == (1, [
        "line '| Term | Meaning | More |' directly below the table, above a separator: a broken row, or another table, "
        "which needs a blank line above it — 2 line(s) not judged"])
    p = extract(RELEVANCE + S5 + body)["actions_in_vocab"]
    assert (p.ok, p.value) == (False, ("Meaning",)) and "a blank line above it" in p.detail
    assert check(tmp_path, body.replace("| Term", "\n| Term")) == (1, [])


def test_the_rollup_maps_every_column_in_every_order():
    full = dict(item="uv", what="package manager", bucket="Memory", bucket_inferred=False, action="GET", prio="P1",
                why="unlinted scripts", ts="04:12", source="RESULT", video="v", notes={})
    for columns in itertools.permutations(COLUMNS):
        text = HEAD + "| ruff | VET | r |\n" + line(dict(zip(COLUMNS, COLUMNS)), columns) + "|---" * 7 + "|\n" + line(UV, columns)
        left_out = []
        assert rollup.parse_tables(text, "RESULT", "v", left_out=left_out)[1:] == [full] and left_out == [], columns


@pytest.mark.parametrize("cell, action", [("FORGET", ""), ("ADOPTED", ""), ("Budget", ""), ("get", "GET"), ("**GET**", "GET"),
                                          ("VET (first)", ""), ("`WATCH`", "WATCH")])
def test_the_rollup_uses_the_whole_action_cell(cell, action):
    left_out = []
    rows = rollup.parse_tables(HEAD + f"| uv | {cell} | r |\n", "RESULT", "v", left_out=left_out)
    assert [r["action"] for r in rows] == ([action] if action else [])
    assert [reason for *_, reason in left_out] == ([] if action else ["not one of the seven actions"])


TWO_ACTIONS = ["Action: GET or TRY", "GET or VET", "VET / GET", "ADOPT/TRY", "TRY/ADOPT", "get or try", "GET, then monitor",
               "**GET** or `WATCH`", "REJECT as default; WATCH on-demand", "ADOPT → REJECT", "VET (test first)"]


@pytest.mark.parametrize("cell", TWO_ACTIONS)
def test_no_reader_takes_a_cell_that_names_two_actions_as_one_of_them(tmp_path, cell):
    """The rollup took the first word of ACTIONS out of it, so `REJECT; WATCH` became WATCH."""
    body = HEAD + f"| uv | {cell} | r |\n| ruff | GET | r |\n"
    rows, violations = check(tmp_path, body)
    assert rows == 2 and len(violations) == 1 and violations[0].startswith("row 'uv': ")
    p = extract(RELEVANCE + S5 + body)["actions_in_vocab"]
    assert (p.ok, len(p.value)) == (False, 1)
    left_out = []
    assert [r["item"] for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)] == ["ruff"]
    assert left_out == [("RESULT", "v", "uv", cell, "more than one action")]


@pytest.mark.parametrize("cell", ["GET / GET", "GET the latest", "WATCH: retry later", "TRY or MONITOR", "TRY"])
def test_a_cell_with_extra_text_is_left_out_by_the_rollup(tmp_path, cell):
    rows, violations = check(tmp_path, HEAD + f"| uv | {cell} | r |\n")
    assert rows == 1 and len(violations) == 1 and violations[0].startswith("row 'uv': ")   # it wants the bare word
    left_out = []
    rows = rollup.parse_tables(HEAD + f"| uv | {cell} | r |\n", "RESULT", "v", left_out=left_out)
    assert rows == []
    assert left_out == [("RESULT", "v", "uv", cell, "not one of the seven actions")]


# --- a row without an item --------------------------------------------------------------------------------

def test_a_row_without_an_item_is_a_violation_also_with_a_valid_action(tmp_path):
    body = HEAD + "| uv | GET | r |\n|  | VET | r |\n"
    assert check(tmp_path, body) == (2, ["row '2 of §5': no item"])
    count = extract(RELEVANCE + S5 + body + "| - | VET | r |\n")["row_count"]
    assert (count.ok, count.value, count.detail) == (True, 3, "no item, a contract violation, in row 2, 3")
    left_out = []
    assert [r["item"] for r in rollup.parse_tables(body, "RESULT", "v", left_out=left_out)] == ["uv"]
    assert left_out == [("RESULT", "v", "", "VET", "no item")]


def test_an_item_is_judged_whole_and_only_then_shortened(tmp_path):
    item = "-" * 38 + "x"
    assert check(tmp_path, HEAD + f"| {item} | GET | r |\n") == (1, [])
    assert check(tmp_path, HEAD + f"| {item} | TRY | r |\n")[1] == [
        f"row '{'-' * 38}': INVENTED VERB 'TRY' — use VET or EXPLORE"]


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
    assert run.stdout.endswith("  left out: 2 rows\n"
                               "    RESULT a-video: item 'ruff', action 'TRY' (not one of the seven actions)\n"
                               "    RESULT a-video: item '', action 'VET' (no item)\n")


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
    assert left_out == [("LEDGER", "Second video", "pip", "TRY", "not one of the seven actions")]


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


@pytest.mark.parametrize("line", ["| uv | GET |  |\n", "| uv | GET |\n", "| uv | GET | **\t** |\n"],
                         ids=["empty", "short-row", "only-emphasis"])
def test_both_refuse_a_row_with_an_empty_priority_cell(tmp_path, line):
    body = f"| Item | Action | Priority |\n{RULE}{line}"
    assert verdicts(tmp_path, body, "priorities_in_vocab") == (False, False)
    assert check(tmp_path, body) == (1, ["row 'uv': no priority"])
    prop = extract(S5 + body)["priorities_in_vocab"]
    assert prop.value == ("",) and prop.detail == "priorities outside the vocabulary: (empty)"


@pytest.mark.parametrize("cell", ["P0", "p1", "**P2**", "`P1`"])
def test_control_both_accept_these_priorities(tmp_path, cell):
    body = f"| Item | Action | Priority |\n{RULE}| uv | GET | {cell} |\n"
    assert verdicts(tmp_path, body, "priorities_in_vocab") == (True, True)


def test_control_the_shipped_result_template_is_clean_to_both():
    path = REPO / "templates" / "video-research" / "RESULT.md.template"
    p = extract(path.read_text(encoding="utf-8"))
    assert clc.check(str(path)) == (1, [])
    assert p["actions_in_vocab"].ok and p["priorities_in_vocab"].ok and p["row_count"].detail == ""


@pytest.mark.parametrize("cell", ["STEP 1", "P10", "P1/P2", "P1 (soon)", "*\t*P1*\t*"])
def test_priority_text_is_refused_but_a_decorated_token_passes(tmp_path, cell):
    lines = HEAD.replace("Why", "Priority") + RULE + f"| plain | GET | {cell} |\n| marked | GET | **`p2`** |\n"
    path = tmp_path / "RESULT_fixture.md"
    path.write_text(RELEVANCE + S5 + lines, encoding="utf-8")
    run = subprocess.run([sys.executable, str(REPO / "check_leg_contract.py"), str(path)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert run.returncode == 1, run.stdout + run.stderr
    assert "row 'plain': priority '" in run.stdout and "is not P0/P1/P2" in run.stdout
    assert "row 'marked'" not in run.stdout
    prop = extract(path.read_text(encoding="utf-8"))["priorities_in_vocab"]
    shown = {"*\t*P1*\t*": "*P1*"}.get(cell, cell)
    assert not prop.ok and prop.value == (shown,) and prop.detail.endswith(": " + shown)
