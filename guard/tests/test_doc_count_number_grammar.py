"""Gate for the number grammar of guard/doc_count_drift.py.

Every claim finder used to read its number with (\\d+). "1,175 tests" was read as 175 and "170.5 tests"
as 5, digits of other scripts were accepted, and a finder that starts at the beginning of the line read
"1,175 skills" as no claim at all. One grammar now serves every finder: ASCII digits, with or without a
comma before every group of three. Anything else shaped like a count is UNMEASURED (exit 2) and listed.

Tests named test_control_* describe behaviour that was already right and must stay.
"""
import html
import importlib.util
import pathlib

import pytest

_MODULE_PATH = pathlib.Path(__file__).resolve().parent.parent / "doc_count_drift.py"
_spec = importlib.util.spec_from_file_location("doc_count_drift_grammar", _MODULE_PATH)
mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(mod)

PROSE, SVG, GUIDE = "README.md", "docs/banner.svg", "adopt/10_tui.md"
VERIFY = "**VERIFY — expected output:** "

# (check, document, the claim with %s for the number): every phrasing every finder knows.
FINDERS = [
    ("guard unit suite", PROSE, "the %s hermetic unit gates"),
    ("guard unit suite", PROSE, "| gates | `pytest guard/tests/ -q` | %s tests |"),
    ("guard unit suite", SVG, "%s guard + 5 TUI"),
    ("bench measurement rows", PROSE, "all %s measurements"),
    ("bench measurement rows", PROSE, "all %s measured rows"),
    ("bench measurement rows", PROSE, "| Total measurements | **%s** |"),
    ("bench measurement rows", PROSE, "| Total measurements | %s |"),
    ("bench model tags", PROSE, "over %s model tags"),
    ("fleet-tui suite", PROSE, "behind a %s-test hermetic suite"),
    ("fleet-tui suite", GUIDE, VERIFY + "it reports `%s passed`"),
    ("fleet-tui suite", GUIDE, VERIFY + "the same %s cases"),
    ("fleet-tui suite", SVG, "7 guard + %s TUI · no live fleet"),
    ("protocol specs", PROSE, "%s protocol specs"),
    ("guards that can go red", PROSE, "%s guards"),
    ("skills", PROSE, "  %s skills"),
    ("adoption steps", PROSE, "%s adoption steps"),
    ("both hermetic suites", SVG, "%s tests"),
]
EVERY_FINDER = pytest.mark.parametrize("check, rel, claim", FINDERS, ids=lambda v: ascii(v)[1:-1][:34])
CLAIMERS = {name: claimer for name, _instrument, claimer, _plant in mod.CHECKS}


def _claims(check, rel, line):
    """[(value, may it be compared)] so that text never passes for a number."""
    return [(c, type(c) is int) for c in CLAIMERS[check](line, rel)]


# --- the numbers --------------------------------------------------------------------------------

@EVERY_FINDER
def test_a_number_with_comma_grouping_is_read_whole(check, rel, claim):
    for text, value in [("1,175", 1175), ("12,000", 12000), ("1,234,567", 1234567)]:
        assert _claims(check, rel, claim % text) == [(value, True)]


NOT_NUMBERS = ["170.5", "1.175", "1,75", "11,75", "1175,000", "0,123", "1,175,5", "1,1755", "1'175", "1_175",
               "1/175", "10-175", "10–175", "1e3", "-5", ".5", "1 175", "1 175", "1 175", "1 175 000",
               "１７５", "١٧٥", "17５", "1٬175", "1​175", "1&nbsp;175",
               "1.2k", "3k", "1,200+", "70+", "9" * 5000]


@EVERY_FINDER
def test_a_shape_that_is_not_a_number_is_reported_and_never_read_in_part(check, rel, claim):
    """What is reported is the text of the document, with a character reference shown as its character."""
    wrong = {text: found for text in NOT_NUMBERS
             if (found := _claims(check, rel, claim % text)) != [(html.unescape(text), False)]}
    assert not wrong, {ascii(text): found for text, found in wrong.items()}


@pytest.mark.parametrize("line", ["*1 175 tests*", "suite:1 175 tests", "on day 1 175 tests", "**1**,175 tests"])
def test_a_number_split_by_a_space_or_by_markup_is_not_read_as_its_last_group(line):
    found = _claims("guard unit suite", PROSE, "guard/tests " + line)
    assert len(found) == 1 and not found[0][1], found


@EVERY_FINDER
def test_an_escaped_comma_is_the_comma_the_reader_sees(check, rel, claim):
    assert _claims(check, rel, claim % "1&#44;175") == [(1175, True)]


@EVERY_FINDER
def test_control_plain_digits_are_read_as_before(check, rel, claim):
    for text, value in [("7", 7), ("175", 175), ("9000", 9000), ("0", 0), ("007", 7)]:
        assert _claims(check, rel, claim % text) == [(value, True)]


# --- what is no claim ---------------------------------------------------------------------------

RUNS_THE_SUITE = "in guard/tests/ the %s tests are old"
NO_CLAIMS = ["python3", "v2", "x86", "test_12", "utf-8", "sha-256", "v1.2.3", "python3.12", "tests/3", "#309",
             "§5", "2026-08-03", "20:55", "09:15:30",
             "1" + "a" * 6 + "7"]                  # a commit id, spelled so that this file cites none


@pytest.mark.parametrize("text", NO_CLAIMS)
def test_a_name_a_date_or_a_reference_that_ends_in_a_digit_is_no_claim(text):
    """Each was read as a count: 3, 2, 86, 12, ..."""
    assert _claims("guard unit suite", PROSE, RUNS_THE_SUITE % text) == []


@pytest.mark.parametrize("line", [
    "in guard/tests/ the 5-minute tests, 3rd-party tests, 64-bit tests and 1st tests",
    "guard/tests ran in 2026. Tests are cheap", "guard/tests 100% tests", "guard/tests 10m tests",
    "this change adds 6 hermetic tests", "28 of 28 guards have teeth", '"28/28 guards have teeth"',
    "- 28 guards", "~28 guards", "1. 30 skills", "| Total measurements | pending |",
    "| Total measurements | Meaning |", "it reports `380 passed`", "skills", "",
])
def test_control_prose_that_is_no_claim_stays_silent(line):
    for name, claimer in CLAIMERS.items():
        assert claimer(line, PROSE) == [], name


@pytest.mark.parametrize("line, value", [
    ("suite=309 tests", 309), ("suite:309 tests", 309), ("(309 tests)", 309), ("suite—309 tests", 309),
    ("suite--309 tests", 309), ("|5|309 tests|", 309), ("~309 tests", 309), ("a,309 tests", 309),
    ("...309 tests", 309), ("&nbsp;309 tests", 309), ("In 2026 309 tests", 309), ("5  309 tests", 309),
    ("5, 309 tests", 309), ("<b>309 tests", 309), ("#3 309 tests", 309),
    ("v1.2 309 tests", 309), ("python3 309 tests", 309),
])
def test_control_punctuation_before_a_number_does_not_hide_it(line, value):
    assert _claims("guard unit suite", PROSE, "guard/tests " + line) == [(value, True)]


# --- the sweep ----------------------------------------------------------------------------------

N = 1175


def _tree(tmp_path, extra="", omit=()):
    """A tree in which every check has a correct claim, plus `extra`; every instrument answers N."""
    lines = [plant(N) for name, _i, _c, plant in mod.CHECKS if name not in omit]
    (tmp_path / "tree").mkdir()
    (tmp_path / "tree" / "DOC.md").write_text("\n".join(lines) + "\n" + extra, encoding="utf-8")
    (tmp_path / "tree" / "b.svg").write_text(f"<svg>\n<text>{N}</text>\n<text>tests</text>\n</svg>\n")
    return tmp_path / "tree", {name: (N, None) for name in CLAIMERS}, len(lines) + 1


@pytest.mark.parametrize("release", [False, True])
def test_an_unreadable_claim_is_listed_with_its_place_and_exits_2(tmp_path, release):
    root, measured, line = _tree(tmp_path, "the 170.5 hermetic unit gates\n")
    rc, lines = mod.check(root, measured=measured, release=release)
    assert rc == 2, lines
    at = lines.index(f"                  DOC.md:{line} says '170.5' — not verified")
    assert lines[at - 1].startswith("   UNMEASURED  guard unit suite: 1 documented claim(s)"), lines
    assert any(ln.startswith("   ok          guard unit suite: measured 1175 · 1 claim(s)") for ln in lines), (
        "the readable claim of the same check is still compared: %r" % lines)
    assert not any("DRIFT" in ln for ln in lines), lines


def test_an_unreadable_claim_does_not_hide_a_drift(tmp_path):
    root, measured, line = _tree(tmp_path, "9 hermetic unit gates\n1.5 hermetic unit gates\n")
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and f"                  DOC.md:{line} says 9" in lines, lines
    assert f"                  DOC.md:{line + 1} says '1.5' — not verified" in lines, lines


def test_a_check_whose_only_claim_is_unreadable_says_that_and_not_that_there_is_none(tmp_path):
    root, measured, line = _tree(tmp_path, "1.5 skills\n", omit=("skills",))
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and f"                  DOC.md:{line} says '1.5' — not verified" in lines, lines
    assert not any("no documented count" in ln for ln in lines), lines


def test_an_unreadable_claim_behind_a_skipped_instrument_is_not_a_disclosed_skip(tmp_path):
    root, measured, line = _tree(tmp_path, "behind a 1.5-test hermetic suite\n")
    measured["fleet-tui suite"] = (None, mod.SKIP_DEPS)
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and f"                  DOC.md:{line} says '1.5' — not verified" in lines, lines


def test_digits_of_another_script_are_shown_as_what_they_are(tmp_path):
    root, measured, _line = _tree(tmp_path, "１１７５ hermetic unit gates\n")
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and any("says '\\uff11\\uff11\\uff17\\uff15'" in ln for ln in lines), lines


def test_a_grouped_number_is_compared_and_shown_as_the_number(tmp_path):
    root, measured, line = _tree(tmp_path, "1,175 hermetic unit gates\n1,176 skills\n")
    rc, lines = mod.check(root, measured=measured)
    assert rc == 1, lines
    assert [ln for ln in lines if "says" in ln] == [f"                  DOC.md:{line + 1} says 1176"], lines


def test_a_banner_node_with_a_grouped_or_an_unreadable_number_is_read_at_its_line(tmp_path):
    root, measured, _line = _tree(tmp_path)
    svg = root / "b.svg"
    svg.write_text("<svg>\n\n<text>1,175</text>\n<text>tests</text>\n</svg>\n", encoding="utf-8")
    assert mod.check(root, measured=measured)[0] == 0
    svg.write_text("<svg>\n\n<text>1.2k</text>\n<text>tests</text>\n</svg>\n", encoding="utf-8")
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and "                  b.svg:3 says '1.2k' — not verified" in lines, lines


GATES = "hermetic unit gates"


@pytest.mark.parametrize("line, want", [
    (f"1.2k {GATES}; pytest guard/tests/ collects 1176 tests", ["1.2k", 1176]),
    (f"1.2k {GATES}; pytest guard/tests/ collects 1.3k tests", ["1.2k", "1.3k"]),
    (f"1.2k {GATES}", ["1.2k"]),
    (f"1176 {GATES}; pytest guard/tests/ adds 6 tests", [1176]),
    (f"1.2k {GATES}, now 1176 {GATES}; pytest guard/tests/ adds 6 tests", ["1.2k", 1176]),
])
def test_an_unreadable_count_does_not_hide_the_other_claim_on_its_line(line, want):
    """A readable count still ends the search: "adds 6 tests" is a true sentence and no claim."""
    assert CLAIMERS["guard unit suite"](line, PROSE) == want


def test_an_unreadable_count_in_a_banner_does_not_hide_the_guard_field():
    line = f"7 guard + 5 TUI, 1.2k {GATES}"
    assert CLAIMERS["guard unit suite"](line, SVG) == ["1.2k", 7]


@pytest.mark.parametrize("cell, want", [
    ("pending (see #12)", []), ("pending, §5", []), ("pending [^3]", []), ("since 2026-08-03", []), ("v1.2", []),
    ("[#12](https://example.org/issues/12)", []), ("67 (see #12)", ["67 (see #12)"]), ("67(see #12)", ["67(see #12)"]),
    ("67 rows", ["67 rows"]), ("67 measurements", [67]), ("1.2k measurements", ["1.2k"]),
    ("**67 measurements**", [67]), ("1 175 measurements", ["1 175"]),
    ("66 (previously 67 measurements)", [67, "66 (previously 67 measurements)"]),
    ("66 67 measurements", [67, "66 67 measurements"]),
])
def test_a_table_cell_states_a_number_once_and_a_reference_states_none(cell, want):
    assert CLAIMERS["bench measurement rows"](f"| Total measurements | {cell} |", PROSE) == want


@pytest.mark.parametrize("guard, value", [("9000", 9000), ("9,000", 9000), ("9.5", "9.5"), ("9 000", "9 000"),
                                          ("1.2k", "1.2k"), ("1200+", "1200+")])
def test_the_second_number_of_the_banner_line_does_not_depend_on_the_form_of_the_first(guard, value):
    line = guard + " guard + 1,676 TUI · no live fleet"
    assert CLAIMERS["guard unit suite"](line, SVG) == [value]
    assert _claims("fleet-tui suite", SVG, line) == [(1676, True)]


def test_a_first_field_without_a_number_does_not_hide_the_second():
    assert CLAIMERS["fleet-tui suite"]("many guard + 1,176 TUI", SVG) == [1176]


def test_the_banner_line_is_one_claim_although_its_node_is_in_two_pairs(tmp_path):
    root, measured, _line = _tree(tmp_path)
    (root / "c.svg").write_text("<svg>\n<text>tests</text>\n<text>1.2k guard + 1,176 TUI</text>\n"
                                "<text>28</text>\n</svg>\n", encoding="utf-8")
    rc, lines = mod.check(root, measured=measured)
    assert rc == 2 and [ln.strip() for ln in lines if "c.svg" in ln] == [
        "c.svg:3 says '1.2k' — not verified", "c.svg:3 says 1176"], lines


def test_no_finder_reads_a_number_by_a_pattern_of_its_own():
    source = _MODULE_PATH.read_text(encoding="utf-8")
    sites = source[source.index("# ---------------------------------------------------------------- claim sites"):
                   source.index("CHECKS = [")]
    assert r"(\d+)" not in sites, "a finder must take its number from _counts() or _value()"


def test_control_the_fixture_is_clean(tmp_path):
    root, measured, _line = _tree(tmp_path)
    rc, lines = mod.check(root, measured=measured)
    assert rc == 0, lines
