"""A guard that cannot read a file says so: the file is named, the status is 2, and no other file goes unjudged.

A byte that is not UTF-8 raises UnicodeDecodeError, which is a ValueError and no OSError. Seven guards did not
catch it, so such a file ended them with a traceback and status 1, their status for a violation. Every case here
runs the command itself and looks at both streams.

The error text of Python quotes the byte, and one of these files is a list of private patterns. So the guards
print the name and the place, and the cases look for the byte and for the text around it.
"""
import hashlib
import os
import re
import struct
import subprocess
import sys
import zlib
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
NEARBY = "quagga text beside the byte"
# Longer than the piece that Python decodes at a time when a file is read line by line.
PADDING = "# padding %s\n" % ("x" * 88) * 300
OWNED = "import os\n\n\ndef f():\n    fd = os.open('x', 0)\n%s    try:\n        pass\n    finally:\n        os.close(fd)\n"
GAP = OWNED % "    print(1)\n"


def run(program, *args, tree=REPO, **env):
    done = subprocess.run([sys.executable, "-B", str(tree / program), *map(str, args)], cwd=tree, capture_output=True,
                          env={**os.environ, "PYTHONIOENCODING": "utf-8", **{k: str(v) for k, v in env.items()}})
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")


def put(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data if isinstance(data, bytes) else data.encode("utf-8"))
    return path


def spoil(path):
    """Add a byte that is not UTF-8 far into the file, with private text around it. Returns its offset."""
    before = (path.read_bytes() if path.exists() else b"") + PADDING.encode() + b"# " + NEARBY.encode()
    path.write_bytes(before + b"\xe9 " + NEARBY.encode() + b"\n")
    return len(before)


def assert_named(result, name, offset=None, status=2):
    """One line of the answer names the file, with the place; nothing of the file is on either stream."""
    rc, out, err = result
    assert rc == status, out + err
    assert "Traceback" not in out + err and err == ""
    where = "not valid UTF-8 (byte offset %d)" % offset if offset is not None else ""
    assert len([line for line in out.splitlines() if name in line and where in line]) == 1, out
    assert NEARBY not in out and "0xe9" not in out and "\xe9" not in out


def no_access(path):
    path.chmod(0)
    if os.access(path, os.R_OK):
        path.chmod(0o600)
        pytest.skip("this account can read a file of mode 000")
    return path


# --- trees for the guards that judge the tree they stand in ---------------------------------------------

def contract_tree(box):
    for name in ("guard/contract_agreement.py", "check_leg_contract.py", "ACTIONABLE_ADDENDUM.md", "actionable_rollup.py",
                 "stage_video_research.py"):
        put(box / name, (REPO / name).read_bytes())
    return box


def png(white_corner=False):
    pixels = [(14, 13, 24, 255)] * 32
    for i in (0, 7, 24, 31):
        pixels[i] = (0, 0, 0, 0)
    if white_corner:
        pixels[0] = (255, 255, 255, 255)
    raw = b"".join(b"\0" + b"".join(bytes(p) for p in pixels[y * 8:y * 8 + 8]) for y in range(4))

    def chunk(tag, body):
        return struct.pack(">I", len(body)) + tag + body + struct.pack(">I", zlib.crc32(tag + body))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 8, 4, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def banner_tree(box, white_corner=False, declaration=""):
    put(box / "guard/banner_render.py", (REPO / "guard/banner_render.py").read_bytes())
    svg = put(box / "docs/banner.svg", declaration + '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 2" '
              'width="4" height="2"><rect width="4" height="2" rx="1"/></svg>')
    image = put(box / "docs/banner.png", png(white_corner))
    put(box / "docs/banner.stamp", "".join("%s %s\n" % (kind, hashlib.sha256(path.read_bytes()).hexdigest())
                                           for kind, path in (("svg", svg), ("png", image))))
    return box


def count_tree(box, skills=1):
    """A tree in which each count of guard/doc_count_drift.py is small and documented. `skills` is what it says."""
    put(box / "guard/doc_count_drift.py", (REPO / "guard/doc_count_drift.py").read_bytes())
    put(box / "guard/run_guards.sh", "python3 guard/one.py\n")
    put(box / "guard/mutation_harness.py", 'G = ("guard/test_two.py", "")\n')
    for name in ("guard/tests/test_a.py", "tui/tests/test_b.py"):
        put(box / name, "def test_it():\n    pass\n")
    put(box / "bench/local_model_throughput.csv", 'model,rate\nm1,1\n"m\n2",2\nm1,3\n')
    put(box / "skills/one/SKILL.md", "text\n")
    put(box / "adopt/10_one.md", "text\n")
    put(box / "specs/one.md", "text\n")
    put(box / "README.md", "1 hermetic unit gates\n\n3 measurements\n\n2 model tags\n\nbehind a 1-test hermetic suite\n\n"
        "1 protocol specs\n\n2 guards\n\n%d skills\n\n1 adoption steps\n" % skills)
    put(box / "docs/b.svg", "<svg><text>2</text><text>tests</text></svg>")
    return box


def counts(box):
    return run("guard/doc_count_drift.py", tree=box)


# --- one file that is not text --------------------------------------------------------------------------

def test_a_brief_that_is_not_text_is_named(tmp_path):
    brief = put(tmp_path / "brief.md", "Report it.\n")
    assert run("guard/brief_scan.py", brief)[:2] == (
        0, "clean within the pattern list's width — structural isolation still applies\n")
    offset = spoil(brief)
    result = run("guard/brief_scan.py", brief)
    assert_named(result, "brief.md", offset)
    assert "clean" not in result[1]


@pytest.mark.parametrize("surface, name", [
    ("validator", "check_leg_contract.py"), ("addendum", "ACTIONABLE_ADDENDUM.md"), ("rollup", "actionable_rollup.py"),
    ("preamble", "stage_video_research.py")])
def test_a_contract_surface_that_is_not_text_is_named(tmp_path, surface, name):
    tree = contract_tree(tmp_path)
    assert run("guard/contract_agreement.py", tree=tree)[0] == 0
    offset = spoil(tree / name)
    result = run("guard/contract_agreement.py", tree=tree)
    assert_named(result, name, offset)
    assert "UNMEASURED: %s — " % surface in result[1]
    assert "ACTIONS: " in result[1], "the other surfaces are still compared"


@pytest.mark.parametrize("name", ["README.md", "guard/org_anchors.txt"])
def test_a_list_of_root_files_that_is_not_text_is_named(tmp_path, name):
    put(tmp_path / "README.md", "Run `entry.py`.\n")
    put(tmp_path / "entry.py", "")
    put(tmp_path / "CONTRACT.md", "")
    put(tmp_path / "guard/org_anchors.txt", "CONTRACT.md: a tool reads it there\n")
    assert run("guard/org_lint.py", "--root", tmp_path)[:2] == (0, "org lint: 3 root file(s) checked, 0 stray(s)\n")
    put(tmp_path / "stray.txt", "")
    rc, out, _err = run("guard/org_lint.py", "--root", tmp_path)
    assert rc == 1 and out.startswith("STRAY: stray.txt — ")
    offset = spoil(tmp_path / name)
    result = run("guard/org_lint.py", "--root", tmp_path)
    assert_named(result, name, offset)
    assert result[1].startswith("CANNOT CHECK — ") and "STRAY" not in result[1], (
        "without the list nobody can say which file is a stray")


def scrub(box, text, overlay):
    put(box / "tree/a.md", text)
    return run("guard/scrub_arm.py", "--root", box / "tree", "--profile", "maintainer", "--overlay", overlay)


def test_an_overlay_that_is_not_text_is_named_and_not_quoted(tmp_path):
    overlay = put(tmp_path / "overlay.txt", "# names\nzebra-\\d+\n")
    assert scrub(tmp_path, "nothing\n", overlay)[0] == 0
    rc, out, _err = scrub(tmp_path, "zebra-7\n", overlay)
    assert rc == 1 and "a.md:1 [private-material/overlay:2] zebra-7" in out
    offset = spoil(overlay)
    result = scrub(tmp_path, "zebra-7\n", overlay)
    assert_named(result, "overlay.txt", offset)
    assert result[1].startswith("CANNOT_CHECK — ") and "zebra" not in result[1]


# The reason that Python gives. Behind some of them it quotes a piece of the pattern, here always "quagga" or "q".
FAULTS = {
    "quagga[a-": ("unterminated character set", 7), "(quagga": ("missing ), unterminated", 1),
    "quagga)": ("unbalanced parenthesis", 7), "*quagga": ("nothing to repeat", 1), "quagga**": ("multiple repeat", 8),
    "quagga{3,2}": ("min repeat greater than max repeat", 8), "quagga{99999999999}": ("the repetition number is too large", None),
    "[z-quagga]": ("bad character range", 2), "\\quagga": ("bad escape", 1), "\\xquagga": ("incomplete escape", 1),
    "(?P=quagga)": ("unknown group name", 5), "(?P<quagga>a)(?P<quagga>b)": ("redefinition of group name", 18),
    "(?P<quagga x>a)": ("bad character in group name", 5), "\\N{quagga}": ("undefined character name", 1),
    "(?quagga)": ("unknown extension", 2), "quagga(?i)": ("global flags not at the start of the expression", 7),
    "(?<=quagga+)b": ("look-behind requires fixed-width pattern", None), "(?a)(?u)quagga": ("ASCII and UNICODE flags are incompatible", None),
    "(" * 20000 + "quagga": ("maximum recursion depth exceeded", None),
    "quagga{" + "9" * 5000 + "}": ("Exceeds the limit of digits in a number", None)}


@pytest.mark.parametrize("prefix", ["", "quoted-speech: "], ids=["bare", "with a class"])
@pytest.mark.parametrize("pattern", FAULTS, ids=lambda pattern: pattern[:26])
def test_a_rule_that_is_no_pattern_is_named_by_its_row_and_not_quoted(tmp_path, pattern, prefix):
    """It ended the arm in a traceback with 1, its status for private material, and the error text quoted the rule."""
    said, place = FAULTS[pattern]
    overlay = put(tmp_path / "overlay.txt", "# names\r\nzebra\r\n\r\n" + prefix + pattern + "\r\nlast(\r\n")
    rc, out, err = scrub(tmp_path, "zebra\n", overlay)
    assert (rc, err) == (2, ""), out + err[-300:]
    assert out == "CANNOT_CHECK — the overlay at %s could not be read: row 4 is not a valid pattern%s%s. exit 2.\n" % (
        overlay, ": " * bool(said) + said, " (character %d of the pattern)" % place if place else "")


@pytest.mark.skipif(not hasattr(sys, "set_int_max_str_digits"), reason="this Python has no limit of digits")
@pytest.mark.parametrize("limit, said", [(640, "Exceeds the limit of digits in a number"), (4300, "Exceeds the limit of digits in a number"),
                                         (0, "the repetition number is too large")])
def test_a_number_of_5000_digits_is_refused_with_a_reason_under_any_limit(monkeypatch, limit, said):
    monkeypatch.syspath_prepend(str(REPO / "guard"))
    import scrub_arm

    before = sys.get_int_max_str_digits()
    try:
        sys.set_int_max_str_digits(limit)
        assert scrub_arm._pattern_fault("quagga{" + "9" * 5000 + "}") == "is not a valid pattern: " + said
    finally:
        sys.set_int_max_str_digits(before)


def test_a_reason_that_is_not_known_is_not_printed(monkeypatch):
    """Another version of Python may word its errors in another way."""
    monkeypatch.syspath_prepend(str(REPO / "guard"))
    import scrub_arm

    def refuse(pattern, flags):
        raise re.error("a new reason: " + pattern, pattern, 3)
    monkeypatch.setattr(scrub_arm.re, "compile", refuse)
    assert scrub_arm._pattern_fault("quagga") == "is not a valid pattern (character 4 of the pattern)"


def test_control_a_rule_that_is_a_pattern_is_used(tmp_path):
    overlay = put(tmp_path / "overlay.txt", "qu[a-g]+\n(?i)zebra{2,3}|x\\)\n")
    rc, out, err = scrub(tmp_path, "quagga\nX)\n", overlay)
    assert (rc, err) == (1, "") and re.findall(r"a\.md:(\d) \S*overlay:(\d)", out) == [("1", "1"), ("2", "2")], out


def test_control_the_line_number_of_an_overlay_rule_does_not_depend_on_the_line_ends(tmp_path):
    overlay = put(tmp_path / "overlay.txt", b"# a\r\n\r\n# b \x0c c\xc2\x85d\nzebra\r\nlast")
    out = scrub(tmp_path, "zebra\nlast\n", overlay)[1]
    assert re.findall(r"overlay:\d+", out) == ["overlay:4", "overlay:5"]


def test_a_plant_fixture_that_is_not_text_is_named(tmp_path):
    plant = put(tmp_path / "plant.txt", (REPO / "guard/tests/fixtures/scrub_plant.txt").read_bytes())
    assert run("guard/scrub_arm.py", "--selftest", "--plant", plant)[0] == 0
    offset = spoil(plant)
    result = run("guard/scrub_arm.py", "--selftest", "--plant", plant)
    assert_named(result, "plant.txt", offset)
    assert result[1].startswith("SELFTEST CANNOT RUN — ")
    plant.write_text("PLANT: [no/rule] x\nCLEAN: y\n")
    assert run("guard/scrub_arm.py", "--selftest", "--plant", plant)[0] == 1


def test_a_stamp_that_is_not_text_is_named(tmp_path):
    tree = banner_tree(tmp_path)
    assert run("guard/banner_render.py", tree=tree)[0] == 0
    offset = spoil(tree / "docs/banner.stamp")
    result = run("guard/banner_render.py", tree=tree)
    assert_named(result, "docs/banner.stamp", offset)
    assert "records no" not in result[1], "what the stamp records is not known"


def test_a_source_file_that_is_not_text_is_named(tmp_path):
    source = put(tmp_path / "f.py", OWNED % "")
    assert run("guard/fd_ownership_check.py", source)[0] == 0
    offset = spoil(source)
    assert_named(run("guard/fd_ownership_check.py", source), "f.py", offset)


def test_a_byte_order_mark_does_not_change_the_answer(tmp_path):
    plain, marked = put(tmp_path / "f.py", GAP), put(tmp_path / "m/f.py", "\ufeff" + GAP)
    answers = [run("guard/fd_ownership_check.py", path) for path in (plain, marked)]
    assert "f.py:5  f  os.open" in answers[0][1] and answers[0][0] == 1
    assert answers[1] == (1, answers[0][1].replace(str(plain), str(marked)), "")
    offset = spoil(marked)
    assert_named(run("guard/fd_ownership_check.py", marked), "f.py", offset)


@pytest.mark.parametrize("text, line", [("\ufeff\ufeff" + GAP, 1), ("x = 1\n\ufeff" + GAP, 2)], ids=["twice", "line 2"])
def test_control_a_byte_order_mark_anywhere_else_does_not_parse(tmp_path, text, line):
    result = run("guard/fd_ownership_check.py", put(tmp_path / "f.py", text))
    assert_named(result, "f.py")
    assert "it does not parse as Python (line %d)\n" % line in result[1]


@pytest.mark.parametrize("name, check", [
    ("bench/local_model_throughput.csv", "bench measurement rows"), ("guard/run_guards.sh", "guards that can go red"),
    ("guard/mutation_harness.py", "guards that can go red")])
def test_a_counted_file_that_is_not_text_is_named(tmp_path, name, check):
    tree = count_tree(tmp_path)
    assert counts(tree)[0] == 0, counts(tree)[1]
    offset = spoil(tree / name)
    rc, out, err = counts(tree)
    assert rc == 2 and err == "" and NEARBY not in out and "0xe9" not in out, out + err
    lines = [line for line in out.splitlines() if "UNMEASURED  " in line]
    if name.startswith("bench"):                 # two counts come from this file
        assert lines.pop() == "   UNMEASURED  bench model tags: %s is not valid UTF-8 (byte offset %d)" % (name, offset)
    assert lines == ["   UNMEASURED  %s: %s is not valid UTF-8 (byte offset %d)" % (check, name, offset)]
    assert "ok          skills: measured 1" in out, "the other counts are still compared"


# --- beside a violation: every guard keeps the order it had for a file it could not open ----------------

@pytest.mark.parametrize("order", [1, -1])
def test_a_leak_beside_a_brief_that_is_not_text_is_still_listed(tmp_path, order):
    leak = put(tmp_path / "leak.md", "We believe the cache is at fault.\n")
    rc, out, _err = run("guard/brief_scan.py", leak)
    assert rc == 1 and "LEAK FLAGGED — 1 line(s)" in out
    bad = tmp_path / "bad.md"
    offset = spoil(bad)
    result = run("guard/brief_scan.py", *[leak, bad][::order])
    assert_named(result, "bad.md", offset)
    assert "leak.md:1: [dispatcher-belief] " in result[1] and "LEAK FLAGGED — 1 line(s)" in result[1]


def cannot_open(path, fault):
    """A path that cannot be opened, in the way that `fault` names."""
    if fault == "mode 000":
        no_access(put(path, NEARBY))
    elif fault == "directory":
        path.mkdir()
    return path


CANNOT_OPEN = pytest.mark.parametrize("fault, why", [
    ("missing", "No such file or directory"), ("mode 000", "Permission denied"), ("directory", "Is a directory")])


@CANNOT_OPEN
def test_a_leak_on_each_side_of_a_brief_that_cannot_be_opened_is_listed(tmp_path, fault, why):
    before, after = (put(tmp_path / name, "We believe the cache is at fault.\n") for name in ("before.md", "after.md"))
    found = "".join("%s:1: [dispatcher-belief] We believe the cache is at fault.\n" % path for path in (before, after)) + (
        "LEAK FLAGGED — 2 line(s) hand the leg a conclusion. Rewrite the brief to ask for refutation, not confirmation.\n")
    assert run("guard/brief_scan.py", before, after) == (1, found, "")
    bad = cannot_open(tmp_path / "bad.md", fault)
    result = run("guard/brief_scan.py", before, bad, after)
    assert_named(result, "bad.md")
    said, _, rest = result[1].partition("\n")
    assert said.startswith("CANNOT CHECK — unreadable brief: ") and why in said and rest == found


def test_each_brief_that_cannot_be_opened_is_named_and_none_is_called_clean(tmp_path):
    clean = put(tmp_path / "clean.md", "Report it.\n")
    rc, out, err = run("guard/brief_scan.py", tmp_path / "one.md", clean, tmp_path / "two.md")
    assert (rc, err) == (2, "") and "clean" not in out
    assert ["one.md" in line or "two.md" in line for line in out.splitlines()] == [True, True], out


def test_a_disagreement_beside_a_surface_that_is_not_text_is_still_named(tmp_path):
    """2 dominates 1 (guard/README.md): the answer is UNMEASURED, and the disagreement that was found is listed."""
    tree = contract_tree(tmp_path)
    addendum = tree / "ACTIONABLE_ADDENDUM.md"
    addendum.write_text(addendum.read_text(encoding="utf-8").replace("`P2`", "`P9`"), encoding="utf-8")
    offset = spoil(tree / "actionable_rollup.py")
    result = run("guard/contract_agreement.py", tree=tree)
    assert_named(result, "actionable_rollup.py", offset)
    assert "PRIOS: validator has P2 not in addendum" in result[1]


def test_a_white_corner_beside_a_stamp_that_is_not_text_is_still_listed(tmp_path):
    tree = banner_tree(tmp_path, white_corner=True)
    assert run("guard/banner_render.py", tree=tree)[0] == 1
    offset = spoil(tree / "docs/banner.stamp")
    result = run("guard/banner_render.py", tree=tree)
    assert_named(result, "docs/banner.stamp", offset)
    assert "corner pixels are not transparent: top-left (alpha 255)" in result[1]


@pytest.mark.parametrize("order", [1, -1])
def test_a_gap_beside_a_source_file_that_is_not_text_is_still_listed(tmp_path, order):
    gap = put(tmp_path / "gap.py", GAP)
    rc, out, _err = run("guard/fd_ownership_check.py", gap)
    assert rc == 1 and "GAP " in out
    bad = tmp_path / "bad.py"
    offset = spoil(bad)
    result = run("guard/fd_ownership_check.py", *[gap, bad][::order])
    assert_named(result, "bad.py", offset)
    assert "gap.py:5  f  os.open" in result[1]


def test_a_stale_count_beside_a_log_that_is_not_text_is_still_listed(tmp_path):
    tree = count_tree(tmp_path, skills=5)
    assert counts(tree)[0] == 1
    spoil(tree / "bench/local_model_throughput.csv")
    rc, out, err = counts(tree)
    assert rc == 2 and err == "" and "README.md:13 says 5" in out


# --- the neighbours that ended with a traceback too -----------------------------------------------------

@pytest.mark.parametrize("fault, why", [
    ("mode 000", "Permission denied"), ("directory", "Is a directory"), ("missing", "No such file or directory"),
    ("NUL", "it does not parse as Python (source code string cannot contain null bytes)"),
    ("syntax", "it does not parse as Python (line 2)"),
    ("minus signs", "it is nested too deeply for this check (MemoryError)"),
    ("attributes", "it is nested too deeply for this check (RecursionError)")])
def test_a_source_file_that_cannot_be_checked_is_named(tmp_path, fault, why):
    bad = tmp_path / "bad.py"
    if fault == "mode 000":
        no_access(put(bad, OWNED % ""))
    elif fault == "directory":
        bad.mkdir()
    elif fault == "NUL":
        put(bad, "x = 1\n# \0 %s\n" % NEARBY)
    elif fault == "syntax":
        put(bad, "x = 1\n%s = = 2\n" % NEARBY)
    elif fault == "minus signs":
        put(bad, "x = %s1\n" % ("-" * 200000))
    elif fault == "attributes":
        put(bad, "x = a%s\n" % (".b" * 20000))
    result = run("guard/fd_ownership_check.py", bad, put(tmp_path / "gap.py", GAP))
    assert_named(result, "bad.py")
    assert "UNMEASURED     %s  %s\n" % (bad, why) in result[1] and "gap.py:5  f  os.open" in result[1]


def test_a_stamp_that_may_not_be_read_is_named(tmp_path):
    tree = banner_tree(tmp_path)
    no_access(tree / "docs/banner.stamp")
    result = run("guard/banner_render.py", tree=tree)
    assert_named(result, "docs/banner.stamp")
    assert "UNMEASURED: docs/banner.stamp could not be read: Permission denied" in result[1]


@pytest.mark.parametrize("label", ["no-such-encoding", "rot13"])         # the second is a codec, but not of text
def test_a_banner_in_an_encoding_nobody_knows_is_named_and_the_encoding_is_not(tmp_path, label):
    rc, out, err = run("guard/banner_render.py", tree=banner_tree(
        tmp_path, declaration='<?xml version="1.0" encoding="%s"?>' % label))
    assert label not in out + err
    assert (rc, err) == (2, "") and out.endswith("UNMEASURED: cannot derive painted ground or SVG viewport: "
                                                 "docs/banner.svg declares an encoding that is not known\n")


def test_control_a_banner_without_a_size_keeps_its_reason(tmp_path):
    tree = banner_tree(tmp_path)
    put(tree / "docs/banner.svg", '<svg xmlns="http://www.w3.org/2000/svg"/>')
    rc, out, err = run("guard/banner_render.py", tree=tree)
    assert (rc, err) == (2, "") and out.endswith("UNMEASURED: cannot derive painted ground or SVG viewport: 'width'\n")


@pytest.mark.parametrize("fault, why", [("mode 000", "Permission denied"), ("directory", "Is a directory")])
def test_a_canary_state_that_cannot_be_read_is_unmeasured_and_left_alone(tmp_path, fault, why):
    put(tmp_path / "home/.local/bin/kimi-cli", "#!/bin/sh\necho CANARY-42\n").chmod(0o755)
    state = put(tmp_path / "state.json", '{"kimi": {"last_alive_seq": 1}}')

    def canary():                                # on this PATH there is no real leg, whatever goes wrong
        return run("guard/leg_canary.py", "--legs", "kimi", "--state", state, HOME=tmp_path / "home", PATH=tmp_path / "none")
    assert canary()[0] == 0
    before = state.read_bytes()
    if fault == "directory":
        state.unlink()
        state.mkdir()
    else:
        no_access(state)
    rc, out, err = canary()
    assert (rc, err) == (2, "") and "ALIVE      kimi" in out
    assert "UNMEASURED: state file at %s could not be read (%s) — left as it is\n" % (state, why) in out
    assert not list(tmp_path.glob("state.json.corrupt-*"))
    if fault == "directory":
        assert not any(state.iterdir())
    else:
        state.chmod(0o600)
        assert state.read_bytes() == before


def fetch(box, *args):
    """guard/fetch_gate.py with a detector in its working directory that blocks one word."""
    put(box / "detect_poison.py", "def scan(text, title=''):\n"
        "    return {'verdict': 'CERTAIN_POISON' if 'EVIL' in text else 'CLEAN'}\n")
    done = subprocess.run([sys.executable, "-B", str(REPO / "guard/fetch_gate.py"), *map(str, args)], cwd=box,
                          stdin=subprocess.DEVNULL, capture_output=True, env={**os.environ, "PYTHONIOENCODING": "utf-8"})
    return done.returncode, done.stdout.decode("utf-8"), done.stderr.decode("utf-8")


@pytest.mark.parametrize("options", [[], ["--no-wrap"]], ids=["wrapped", "--no-wrap"])
@CANNOT_OPEN
def test_a_page_that_cannot_be_opened_is_named_and_nothing_is_delivered(tmp_path, fault, why, options):
    cannot_open(tmp_path / "page.html", fault)
    assert fetch(tmp_path, *options, "--file", "page.html") == (
        2, "", "fetch-gate: CANNOT CHECK — unreadable page 'page.html': %s\n" % why)


@pytest.mark.parametrize("text, status, verdict", [
    (b"caf\xe9", 0, "CLEAN blocked=False"), (b"EVIL \xe9", 3, "CERTAIN_POISON blocked=True")], ids=["clean", "blocked"])
def test_control_a_page_that_can_be_opened_keeps_its_answer(tmp_path, text, status, verdict):
    put(tmp_path / "page.html", text)
    rc, out, err = fetch(tmp_path, "--file", "page.html")
    assert (rc, err) == (status, "fetch-gate: verdict=%s source=page.html\n" % verdict)
    assert ("caf\ufffd\n" in out) is (status == 0) and "EVIL" not in out


# --- the name ------------------------------------------------------------------------------------------

@pytest.mark.parametrize("program, suffix", [("guard/brief_scan.py", ".md"), ("guard/fd_ownership_check.py", ".py")])
def test_a_name_with_a_line_break_does_not_start_a_line(tmp_path, program, suffix):
    bad = tmp_path / ("a\n::error::b ##[error]c" + suffix)
    spoil(bad)
    rc, out, err = run(program, bad)
    assert (rc, err) == (2, "") and "a\\n::error::b" in out and "##[" not in out
    assert not [line for line in out.splitlines() if line.lstrip().startswith("::")]


def test_the_name_of_a_page_does_not_start_a_line_or_a_command(tmp_path):
    assert fetch(tmp_path, "--file", "a\n::error::b ##[error]c") == (
        2, "", "fetch-gate: CANNOT CHECK — unreadable page 'a%0A::error::b%20##%5Berror]c': No such file or directory\n")


@pytest.mark.parametrize("text, status, verdict", [("fine", 0, "CLEAN blocked=False"), ("EVIL", 3, "CERTAIN_POISON blocked=True")])
def test_the_verdict_line_holds_no_command_and_the_envelope_of_a_delivered_page_names_it_as_it_is(tmp_path, text, status, verdict):
    name = "##[error]##VsO[x]y"
    put(tmp_path / name, text)
    rc, out, err = fetch(tmp_path, "--file", name)
    assert (rc, err) == (status, "fetch-gate: verdict=%s source=##%%5Berror]##VsO%%5Bx]y\n" % verdict)
    assert out.count("source=%s " % (name if status == 0 else "##%5Berror]##VsO%5Bx]y")) == 2
