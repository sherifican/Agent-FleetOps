"""Gate for guard/scrub_arm.py. The implementer must NOT edit this file.

The arm's contract: two pattern classes (private-material, quoted speech), two profiles
(adopter = shipped baseline; maintainer = baseline + private overlay kept OUTSIDE the repo),
and for the maintainer profile an absent overlay is CANNOT_CHECK (exit 2) — never a pass.
Red demos: mutations SA1-SA4 in guard/mutation_harness.py each disable one of those properties
and this gate must go red — a gate that cannot fail is not a gate.

Planted strings below are built by concatenation so the arm's own scan of this test file
stays clean: the plant must exist at RUNTIME in a scratch corpus, never in tracked bytes.

Runs two ways: under pytest (collected with the other unit gates) and standalone —
`python3 guard/tests/test_scrub_arm.py` — printing the all-pass marker the mutation
harness anchors on.
"""
import contextlib
import io
import json
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.parse
from unittest import SkipTest
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
from guard import scrub_arm  # noqa: E402

MARKER = "SCRUB ARM HAS TEETH - ALL CHECKS PASSED"

# Built by concatenation — see the module docstring.
ADDR = "10." + "20.30.40"
HOME_UNIX = "/ho" + "me/plantedperson/notes.md"
HOME_WIN = "C:" + "\\Users" + "\\plantedperson\\work"
TILDE_ACCOUNT = "~" + "plantedperson/projects/notes.md"
QUOTE_PERSON = "the ow" + 'ner said "planted words"'
QUOTE_SELF = "h" + "e put it him" + 'self as "planted words"'
CLEAN_LINES = "\n".join([
    "bind to 0.0.0.0 or 127.0.0.1 and keep artifacts under ~/artifacts",
    # Split like every plant above it: the runtime string is byte-identical, so the scrub arm
    # sees exactly what it saw before, but this file stops carrying a literal home path for
    # the publication scanner to find once _tools/ and guard/ are no longer skipped.
    "a documented example home lives at /ho" + "me/user/project",
    'the log line "I started the job" is agent voice, not a quoted person',
    "the report says PASS and the video says X — neither quotes a person",
])


def _corpus(d, files):
    for rel, content in files.items():
        path = os.path.join(d, rel.replace("/", os.sep))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)


def _run(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = scrub_arm.main(argv)
    return rc, buf.getvalue()


def _scan_one(content, extra_argv=()):
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"doc.md": content})
        return _run(["--root", d, *extra_argv])


def test_baseline_flags_private_address():
    rc, out = _scan_one("reachable at %s here\n" % ADDR)
    assert rc == 1 and "private-address-range" in out, out


def test_baseline_flags_unix_home_path():
    rc, out = _scan_one("tree at %s\n" % HOME_UNIX)
    assert rc == 1 and "home-path" in out, out


def test_baseline_flags_windows_home_path():
    rc, out = _scan_one("staged at %s\n" % HOME_WIN)
    assert rc == 1 and "home-path" in out, out


def test_baseline_flags_the_tilde_account_form():
    """The tilde shorthand names the same account as the full home path, and the arm could not
    see it: only the spelled-out form was covered."""
    rc, out = _scan_one("the tree also lives at %s\n" % TILDE_ACCOUNT)
    assert rc == 1 and "home-path-tilde" in out, out


def test_the_account_less_home_anchors_stay_clean():
    """The stated scope limit, kept honest: a bare home anchor names no account, and the corpus
    documents adopter config paths that way. What ships one as a LAYOUT is a fallback default,
    gated by guard/tests/test_shipped_defaults.py."""
    rc, out = _scan_one("keep artifacts under ~/artifacts and $HOME/.config/tool.json\n")
    assert rc == 0, out


def test_baseline_flags_quoted_person():
    rc, out = _scan_one("%s\n" % QUOTE_PERSON)
    assert rc == 1 and "person-attribution" in out, out


def test_baseline_flags_self_attributed_quote():
    rc, out = _scan_one("%s\n" % QUOTE_SELF)
    assert rc == 1, out


def test_clean_corpus_is_clean():
    rc, out = _scan_one(CLEAN_LINES + "\n")
    assert rc == 0, "over-breadth: the clean corpus was flagged —\n" + out


def test_maintainer_without_overlay_is_cannot_check_never_a_pass():
    rc, out = _scan_one(CLEAN_LINES + "\n", ("--profile", "maintainer"))
    assert rc == 2, "an absent overlay must be CANNOT_CHECK (2), got rc=%s\n%s" % (rc, out)
    assert "CANNOT_CHECK" in out, out


def _overlay_run(corpus_files, overlay_text, extra=()):
    """Scan one tree with an overlay kept OUTSIDE it — the arrangement the docs describe.

    Both overlay gates used to write overlay.txt INSIDE --root, where each literal rule matched
    its OWN line. Both passed on that self-hit alone: making the intended target undetectable
    left them green and the suite still printed its all-pass marker. The overlay now lives in a
    separate directory, and the assertions name the FILE and LINE the hit must land on.
    """
    with tempfile.TemporaryDirectory() as scanned, tempfile.TemporaryDirectory() as private:
        _corpus(scanned, corpus_files)
        ov = os.path.join(private, "overlay.txt")
        with open(ov, "w", encoding="utf-8") as fh:
            fh.write(overlay_text)
        return _run(["--root", scanned, "--profile", "maintainer", "--overlay", ov, *extra])


def test_maintainer_overlay_phrase_is_flagged():
    rc, out = _overlay_run(
        {"doc.md": "an ordinary first line\ncarries the planted overlay phrase here\n"},
        "# private overlay\nplanted overlay phrase\n")
    flags = [l.strip() for l in out.splitlines() if l.strip().startswith("\u26d4")]
    assert rc == 1 and len(flags) == 1, out
    assert flags[0].startswith("\u26d4 doc.md:2 [private-material/overlay:2]"), out


def test_overlay_quoted_speech_class_prefix():
    rc, out = _overlay_run(
        {"doc.md": "an ordinary first line\na planted spoken marker sits here\n"},
        "quoted-speech:planted spoken marker\n")
    flags = [l.strip() for l in out.splitlines() if l.strip().startswith("\u26d4")]
    assert rc == 1 and len(flags) == 1, out
    assert flags[0].startswith("\u26d4 doc.md:2 [quoted-speech/overlay:1]"), out


def test_an_overlay_that_compiles_to_zero_rules_is_cannot_check():
    for text in ("", "\n\n", "# only a comment\n#and another\n"):
        rc, out = _overlay_run({"doc.md": "nothing private here\n"}, text)
        assert rc == 2 and "CANNOT_CHECK" in out, repr(text) + ":\n" + out
        assert "ZERO rules" in out, out


def test_an_overlay_under_a_non_maintainer_profile_is_refused():
    """The runner defaults to the adopter profile, so this is the easy mistake to make."""
    with tempfile.TemporaryDirectory() as scanned, tempfile.TemporaryDirectory() as private:
        _corpus(scanned, {"doc.md": "the planted overlay phrase ships here\n"})
        ov = os.path.join(private, "overlay.txt")
        with open(ov, "w", encoding="utf-8") as fh:
            fh.write("planted overlay phrase\n")
        rc, out = _run(["--root", scanned, "--profile", "adopter", "--overlay", ov])
    assert rc != 0, "an ignored overlay printed a green —\n" + out
    assert rc == 2 and "CANNOT_CHECK" in out, out


def test_an_overlay_inside_the_scanned_tree_is_refused():
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"doc.md": "the planted overlay phrase ships here\n"})
        ov = os.path.join(d, "overlay.txt")
        with open(ov, "w", encoding="utf-8") as fh:
            fh.write("planted[ ]overlay phrase\n")     # regex syntax: it never flags itself
        rc, out = _run(["--root", d, "--profile", "maintainer", "--overlay", ov])
    assert rc == 2 and "OUTSIDE the scanned tree" in out, \
        "a denylist inside the corpus ships the strings it exists to keep out —\n" + out


def test_a_tracked_overlay_is_refused_even_from_outside_the_root():
    with tempfile.TemporaryDirectory() as home:
        repo = os.path.join(home, "repo")
        os.makedirs(os.path.join(repo, "sub"))
        _new_git_tree(repo)
        ov = os.path.join(repo, "overlay.txt")
        with open(ov, "w", encoding="utf-8") as fh:
            fh.write("planted[ ]overlay phrase\n")
        _corpus(os.path.join(repo, "sub"), {"doc.md": "the planted overlay phrase ships here\n"})
        subprocess.run(["git", "-C", repo, "add", "-A"], check=True, capture_output=True)
        rc, out = _run(["--root", os.path.join(repo, "sub"), "--profile", "maintainer",
                        "--overlay", ov])
    assert rc == 2 and "git tracks it" in out, \
        "an overlay outside --root but tracked still gets published —\n" + out


def test_adopter_profile_does_not_require_overlay():
    rc, out = _scan_one("nothing private here\n", ("--profile", "adopter"))
    assert rc == 0, out


def test_only_the_named_plant_is_exempt_other_fixtures_are_scanned():
    """REPLACES test_fixture_dir_is_excluded_from_scan, which pinned the defect.

    That test asserted a DIRECTORY-prefix exemption as intended behaviour, so a private address
    planted in any other fixture was invisible and the suite called that correct. The exemption
    is now per-file: the committed plant is excused by name, and every other fixture is scanned
    like any other tracked file.
    """
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"guard/tests/fixtures/other_fixture.txt": "at %s\n" % ADDR,
                    "guard/tests/fixtures/scrub_plant.txt": "PLANT: at %s\n" % ADDR,
                    "doc.md": "clean\n"})
        rc, out = _run(["--root", d])
    assert rc == 1 and "other_fixture.txt" in out, \
        "a private address in a non-plant fixture must be caught —\n" + out
    assert "scrub_plant.txt" not in out, "the named plant is the ONLY exemption —\n" + out


def test_selftest_green_on_the_committed_plant():
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = scrub_arm.selftest(scrub_arm.PLANT)
    assert rc == 0, "the committed plant must satisfy every baseline rule —\n" + buf.getvalue()


def test_selftest_reds_on_a_neutered_plant():
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "plant.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("PLANT: nothing catchable here\nCLEAN: still nothing\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = scrub_arm.selftest(p)
    assert rc == 1, "a selftest that cannot fail proves nothing —\n" + buf.getvalue()


# ── the arm's OWN source is public-bound bytes too ──────────────────────────────────────────
# Built by concatenation, per the module docstring: this file must stay clean in tracked bytes.
SELF_QUOTE = "a person put it " + "him" + "self as " + chr(34) + "a planted quote" + chr(34)


def _arm_source():
    path = os.path.join(os.path.dirname(os.path.abspath(scrub_arm.__file__)), "scrub_arm.py")
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def test_arm_source_does_not_flag_itself():
    """A rule DEFINITION must not read as an instance of the thing it looks for.

    Fixed by construction (the pattern is assembled from pieces), never by excusing the file:
    the companion test below proves a real instance in this same file is still caught.
    """
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"scrub_arm.py": _arm_source()})
        rc, out = _run(["--root", d])
    assert rc == 0, "the arm's own source matches its own rules —\n" + out


def test_a_real_self_attribution_inside_the_arm_source_is_still_caught():
    src = _arm_source()
    planted_line = len(src.splitlines()) + 1
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"scrub_arm.py": src + "# " + SELF_QUOTE + "\n"})
        rc, out = _run(["--root", d])
    flags = [l.strip() for l in out.splitlines() if l.strip().startswith("\u26d4")]
    assert rc == 1 and len(flags) == 1, "expected exactly the planted hit —\n" + out
    assert "scrub_arm.py:%d" % planted_line in flags[0], out
    assert "self-reference-attribution" in flags[0], out


# ── bytes that do not decode are still bytes git will publish (B4) ──────────────────────────
ADDR2 = "192." + "168.1.7"


def _write_bytes(d, rel, data):
    with open(os.path.join(d, rel), "wb") as fh:
        fh.write(data)


def test_latin1_bytes_carrying_a_private_address_are_not_skipped():
    with tempfile.TemporaryDirectory() as d:
        _write_bytes(d, "legacy.txt", ("caf\u00e9 host at %s\n" % ADDR).encode("latin-1"))
        rc, out = _run(["--root", d])
    assert rc != 0, "a file that failed to decode was reported CLEAN —\n" + out
    assert rc == 1 and "private-address-range" in out, out


def test_utf16_bytes_carrying_a_private_address_are_not_skipped():
    for codec in ("utf-16", "utf-16-le", "utf-16-be"):
        with tempfile.TemporaryDirectory() as d:
            _write_bytes(d, "wide.txt", ("peer at %s\n" % ADDR2).encode(codec))
            rc, out = _run(["--root", d])
        assert rc == 1 and "private-address-range" in out, codec + ":\n" + out


def test_a_socket_is_unreadable_even_for_root():
    """The distinction the B4 fix must not blur: a decode failure is not an IO failure.

    Bytes that arrive but do not decode get scanned. Bytes that never arrive are UNMEASURED (2),
    because nobody looked at them. A socket cannot be opened by anybody, root included; root reads a
    file of mode 000, so that arm is for everybody else.
    """
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"clean.md": "clean\n"})
        with socket.socket(socket.AF_UNIX) as listener:
            with contextlib.chdir(d):                # the address of a socket must be short
                listener.bind("socket.md")
            rc, out = _run(["--root", d])
    assert rc == 2 and "? socket.md: UNREADABLE" in out and "UNMEASURED — 1 file(s)" in out, out


def test_a_file_that_cannot_be_READ_is_still_unmeasured():
    if os.geteuid() == 0:
        raise SkipTest("root can read a file of mode 000")
    with tempfile.TemporaryDirectory() as d:
        _corpus(d, {"locked.md": "clean\n"})
        os.chmod(os.path.join(d, "locked.md"), 0)
        try:
            rc, out = _run(["--root", d])
        finally:
            os.chmod(os.path.join(d, "locked.md"), 0o600)
    assert rc == 2 and "? locked.md: UNREADABLE" in out and "UNMEASURED — 1 file(s)" in out, out


def test_root_gets_a_reason_for_the_mode_zero_skip():
    with patch.object(os, "geteuid", return_value=0):
        try:
            test_a_file_that_cannot_be_READ_is_still_unmeasured()
        except SkipTest as exc:
            assert "root" in str(exc) and "mode 000" in str(exc)
        else:
            raise AssertionError("mode 000 counted as passed under root")


# ── the corpus and the bytes must be the same version (B5) ──────────────────────────────────
def _new_git_tree(d):
    for args in (("init", "-q"), ("config", "user.email", "gate@example.invalid"),
                 ("config", "user.name", "gate")):
        subprocess.run(["git", "-C", d, *args], check=True, capture_output=True)


def test_staged_bytes_are_scanned_not_the_overwritten_worktree():
    with tempfile.TemporaryDirectory() as d:
        _new_git_tree(d)
        _corpus(d, {"staged.md": "reachable at %s here\n" % ADDR})
        subprocess.run(["git", "-C", d, "add", "staged.md"], check=True, capture_output=True)
        _corpus(d, {"staged.md": "public text only\n"})   # worktree hides what is staged
        rc, out = _run(["--root", d])
    assert rc == 1 and "staged.md" in out and "private-address-range" in out, \
        "the scan read the worktree, not the bytes git will publish —\n" + out


def test_a_symlink_is_scanned_as_the_path_it_stores():
    with tempfile.TemporaryDirectory() as d:
        _new_git_tree(d)
        _corpus(d, {"notes.md": "clean\n"})
        os.symlink(HOME_UNIX, os.path.join(d, "shortcut"))
        subprocess.run(["git", "-C", d, "add", "-A"], check=True, capture_output=True)
        rc, out = _run(["--root", d])
    assert rc == 1 and "shortcut" in out and "home-path" in out, \
        "a symlink's public bytes are its stored path —\n" + out


# ── the selftest answers for every plant line, by name ──────────────────────────────────────
def _selftest_with(extra="", drop=None):
    """Self-test the committed plant with one line added, or with the matching lines dropped."""
    with open(scrub_arm.PLANT, encoding="utf-8") as fh:
        lines = fh.read().splitlines()
    kept = [l for l in lines if not (drop and drop in l)]
    assert not drop or len(kept) < len(lines), "nothing was dropped, so this proves nothing"
    with tempfile.TemporaryDirectory() as d:
        p = os.path.join(d, "plant.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write("\n".join(kept + [extra]) + "\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = scrub_arm.selftest(p)
    return rc, buf.getvalue()


def test_control_a_correctly_tagged_extra_plant_keeps_the_selftest_green():
    rc, out = _selftest_with("PLANT: [private-material/private-address-range] at %s" % ADDR)
    assert rc == 0, out


def test_a_plant_line_nothing_catches_reds_the_selftest():
    """One caught plant used to vouch for the whole rule, so its uncaught siblings were silent."""
    rc, out = _selftest_with("PLANT: [private-material/home-path] nothing catchable here")
    assert rc == 1 and "nothing catchable here" in out, out


def test_a_plant_line_caught_only_by_another_rule_reds_the_selftest():
    rc, out = _selftest_with("PLANT: [private-material/home-path] at %s" % ADDR)
    assert rc == 1, out


def test_a_plant_line_without_a_known_tag_reds_the_selftest():
    for tag in ("", "[private-material/no-such-rule] ", "[quoted-speech/home-path] ",
                "[home-path] ", "[] "):
        rc, out = _selftest_with("PLANT: %sat %s and %s" % (tag, ADDR, HOME_UNIX))
        assert rc == 1, repr(tag) + ":\n" + out


def test_a_line_that_is_neither_plant_nor_clean_reds_the_selftest():
    """A misspelt prefix would otherwise take the line out of the check without a word."""
    for prefix in ("PLNT: ", "plant: ", " PLANT: "):
        rc, out = _selftest_with(
            prefix + "[private-material/private-address-range] at %s" % ADDR)
        assert rc == 1, repr(prefix) + ":\n" + out


def test_every_rule_still_needs_a_plant():
    for cls, name, _rx in scrub_arm.BASELINE:
        rc, out = _selftest_with(drop="[%s/%s]" % (cls, name))
        assert rc == 1 and name in out, name + ":\n" + out


# ── one value, several spellings ────────────────────────────────────────────────────────────
def _json_text(s):
    return json.dumps(s)[1:-1]


def _json_slash(s):
    return _json_text(s).replace("/", "\\/")


def _json_unicode(s):
    return "".join("\\u%04x" % ord(c) if c in "/\\.~:\"“" else c for c in s)


def _percent(s):
    return urllib.parse.quote(s, safe="").replace(".", "%2E").replace("~", "%7E")


QUOTE_CURLY = QUOTE_PERSON.replace('"', "“", 1).replace('"', "”")
# (rule, plain text, the encodings that change how it is spelled)
SPELLINGS = [
    ("private-address-range", ADDR, (_json_unicode, _percent)),
    ("home-path", HOME_UNIX, (_json_slash, _json_unicode, _percent)),
    ("home-path", HOME_WIN, (_json_text, _json_unicode, _percent)),
    ("home-path-tilde", TILDE_ACCOUNT, (_json_slash, _json_unicode, _percent)),
    ("person-attribution", QUOTE_PERSON, (_json_unicode, _percent)),
    ("person-attribution", QUOTE_CURLY, (_json_unicode, _percent)),
    ("self-reference-attribution", QUOTE_SELF, (_json_unicode, _percent)),
]


def _assert_flagged_as_written(rule, spelled):
    """Flagged by this rule, on its own line, and reported as the line is written in the file."""
    rc, out = _scan_one("first line\nvalue=%s end\n" % spelled)
    hits = [l for l in out.splitlines() if "⛔ doc.md:2 [" in l and "/%s] " % rule in l]
    assert rc == 1 and len(hits) == 1, "%s missed %r\n%s" % (rule, spelled, out)
    assert hits[0].endswith("] " + ("value=%s end" % spelled)[:120]), out


def test_control_every_spelling_is_flagged_in_plain_text():
    for rule, plain, _encoders in SPELLINGS:
        _assert_flagged_as_written(rule, plain)


def test_every_spelling_is_flagged_when_encoded():
    missed = []
    for rule, plain, encoders in SPELLINGS:
        for enc in encoders:
            assert enc(plain) != plain, (rule, enc.__name__)
            try:
                _assert_flagged_as_written(rule, enc(plain))
            except AssertionError:
                missed.append((rule, enc.__name__, enc(plain)))
    assert not missed, "\n".join(map(repr, missed))


def test_two_layers_of_encoding_are_read_and_the_layers_may_differ():
    missed = []
    for outer, inner in ((_json_text, _json_text), (_percent, _json_text),
                         (_json_slash, _percent), (_percent, _percent)):
        try:
            _assert_flagged_as_written("home-path", outer(inner(HOME_WIN)))
        except AssertionError:
            missed.append((outer.__name__, inner.__name__))
    assert not missed, missed


def test_a_json_newline_or_tab_does_not_glue_itself_to_the_value():
    """In a JSON string the two characters backslash-n sit where the line break was, and the
    letter n then hides the word boundary the rule needs."""
    for rule, plain in (("private-address-range", ADDR), ("home-path-tilde", TILDE_ACCOUNT)):
        for ctl in ("\n", "\t"):
            _assert_flagged_as_written(rule, _json_text("hosts:" + ctl + plain))


def test_decoding_never_hides_what_an_earlier_reading_shows():
    """Backslash-n in a Windows path is a separator and a letter, but decodes to a line break.
    The value is readable as written, or after one step, and gone from the reading after that."""
    win_n = "C:" + "\\Users" + "\\nplanted\\work"
    for spelled in (win_n, _json_text(win_n)):
        _assert_flagged_as_written("home-path", spelled)


def test_every_short_json_escape_is_decoded():
    """Backspace and form feed glue a letter to the value as newline does. An escaped quote takes
    two characters, which is enough to push it past the reach of the quoted-speech rule."""
    missed = []
    far_quote = QUOTE_PERSON.replace(' "', " " * 40 + '"', 1)
    for rule, plain in [("private-address-range", ctl + ADDR) for ctl in "\b\f\n\r\t"] + [
            ("home-path-tilde", ctl + TILDE_ACCOUNT) for ctl in "\b\f\n\r\t"] + [
            ("person-attribution", far_quote), ("home-path", _json_slash(HOME_UNIX))]:
        try:
            _assert_flagged_as_written(rule, _json_text(plain))
        except AssertionError:
            missed.append((rule, _json_text(plain)))
    assert not missed, missed


def test_a_value_one_decoder_uncovers_survives_the_next():
    """The JSON step gives the address followed by a literal percent-41; the percent step then
    turns that into a letter, which hides the end of the address."""
    _assert_flagged_as_written("private-address-range", _json_unicode(ADDR) + "%41")


def test_each_short_json_escape_gives_its_own_character():
    """The rules cannot tell a backspace from a form feed, so the decoded text is compared."""
    for escape, char in {'\\"': '"', "\\\\": "\\", "\\/": "/", "\\b": "\b", "\\f": "\f",
                         "\\n": "\n", "\\r": "\r", "\\t": "\t"}.items():
        assert "x" + char + "y" in scrub_arm._readings("x" + escape + "y"), escape
    _assert_flagged_as_written("home-path", "C:" + "\\\\Users" + "\\\\alice")


def test_percent_decoding_does_not_hide_a_dashed_address():
    """Percent-41 is a letter, and glued to the last number or to the ending it hides the address.
    The last two are controls: those names can only be read after one or two percent steps."""
    dashed, dashed2 = ADDR.replace(".", "-"), ADDR2.replace(".", "-")
    missed = []
    for spelled in (dashed2 + "%41", dashed + ".local%41", "\\u0031" + dashed2[1:] + "%41",
                    dashed + "%2elocal", dashed + "%252elocal"):
        try:
            _assert_flagged_as_written("private-address-range", spelled)
        except AssertionError:
            missed.append(spelled)
    assert not missed, missed


def _assert_overlay_flags_as_written(rule, line):
    rc, out = _overlay_run({"doc.md": "first line\n" + line + "\n"}, rule + "\n")
    flags = [l for l in out.splitlines() if "\u26d4" in l]
    assert rc == 1 and flags == ["  \u26d4 doc.md:2 [private-material/overlay:1] " + line], (
        "%r missed %r\n%s" % (rule, line, out))


def test_an_overlay_rule_sees_what_only_one_step_shows():
    """The percent step, then the JSON step. The dashed step after each puts dots in the address,
    and the rules are written with dashes."""
    _assert_overlay_flags_as_written(r"^tag=203-0-113-7\.local$", "tag%3D203-0-113-7.local")
    _assert_overlay_flags_as_written(r"^tag=203-0-113-7\.local%20x$",
                                     "tag\\u003d203-0-113-7.local%20x")


def test_an_overlay_rule_written_for_the_first_decoder_still_matches():
    """That decoder left an escaped quote alone and read no underscore in a host name. A private
    rule may rely on either, and nobody would see it stop matching."""
    missed = []
    for rule, line in (
            (r'^marker=\\"$', 'marker%3D\\"'),
            (r'^marker=\\"$', 'marker%253D\\"'),                      # after its second pass
            (r'^one\stwo\\"$', 'one\\ntwo\\"'),                       # it did read a newline
            (r"^203\.0\.113\.7\.local 203-0-113-9\.a_b\.local$",
             "203-0-113-7.local 203-0-113-9.a_b.local")):
        try:
            _assert_overlay_flags_as_written(rule, line)
        except AssertionError:
            missed.append((rule, line))
    assert not missed, missed


def test_a_windows_separator_is_not_lost_to_a_control_escape():
    """Backslash-n and backslash-b are JSON escapes and also a separator and a letter. Here the
    percent step has to run before the path can be read, so the text as written does not help."""
    missed = []
    for name in ("bplanted", "fplanted", "nplanted", "rplanted", "tplanted"):
        for colon, sep in (("%3A", "\\"), ("%3A", "\\u005c")):
            spelled = "C" + colon + sep + "Users" + "\\" + name
            try:
                _assert_flagged_as_written("home-path", spelled)
            except AssertionError:
                missed.append(spelled)
    assert not missed, missed


def test_a_host_name_may_have_any_number_of_labels():
    dashed = ADDR.replace(".", "-")
    for labels in (8, 9, 40, 120):
        _assert_flagged_as_written(
            "private-address-range", dashed + ".a" * labels + ".internal")


def test_many_addresses_in_one_name_are_looked_up_once():
    """Reading the rest of the name again for each address gives the same text in quadratic time."""
    class Counted:
        calls = 0

        def match(self, *args):
            self.calls += 1
            return name_rest.match(*args)

    name_rest = scrub_arm._NAME_REST
    for ending, separator in (("local", "."), ("txt", "-")):
        scrub_arm._NAME_REST = counted = Counted()
        try:
            text = scrub_arm._undash("203-0-113-7." * 300 + ending)
        finally:
            scrub_arm._NAME_REST = name_rest
        assert text == separator.join(("203", "0", "113", "7.")) * 300 + ending
        assert counted.calls == 1, (ending, counted.calls)


def test_control_a_name_of_eight_full_length_labels_is_flagged():
    """Longer than a host name may be, and found before the label count was dropped."""
    _assert_flagged_as_written("private-address-range",
                               ADDR.replace(".", "-") + ("." + "a" * 63) * 8 + ".internal")


def test_a_host_name_label_may_hold_an_underscore():
    dashed = ADDR.replace(".", "-")
    for rest in (".foo_bar.local", ".my_host.example.com", "._tcp.lan"):
        _assert_flagged_as_written("private-address-range", dashed + rest)


def test_control_every_listed_ending_marks_a_host_name():
    for ending in ("internal", "local", "lan", "arpa", "com", "net", "io"):
        for middle in (".", ".site."):
            _assert_flagged_as_written(
                "private-address-range", ADDR.replace(".", "-") + middle + ending)


def test_control_a_dashed_quad_that_no_host_name_marks_stays_clean():
    dashed = ADDR.replace(".", "-")
    for spelled in (dashed, dashed + ".a" * 9 + ".txt", dashed + ".a.b.localhost",
                    dashed + ".local.log", dashed + "." + "a" * 64 + ".local",
                    dashed + "x.local", dashed + "-x.local", dashed + "-50.a.local",
                    "2026-" + "10-12.a.local",
                    # an address whose name is listed does not vouch for the text after that name
                    "203-0-113-9.local.-." + dashed + ".txt",
                    "203-0-113-9.a." + dashed + "-x.local"):
        rc, out = _scan_one("value=%s end\n" % spelled)
        assert rc == 0, "over-breadth: %r\n%s" % (spelled, out)


def test_control_two_passes_and_no_more():
    """Two layers of percent encoding are read and three are not: the documented limit."""
    two = _percent(_percent(ADDR))
    _assert_flagged_as_written("private-address-range", two)
    rc, out = _scan_one("value=%s end\n" % _percent(two))
    assert rc == 0, out


def test_an_address_dashed_into_a_host_name_is_flagged():
    dashed, dashed2 = ADDR.replace(".", "-"), ADDR2.replace(".", "-")
    missed = []
    for spelled in ("ip-" + dashed, "IP-" + dashed + ".region.compute.internal",
                    "host-" + dashed, "node-" + dashed, "dhcp-" + dashed,
                    dashed + ".default.pod.cluster.local", dashed + ".example.net",
                    dashed2, "peer-" + dashed2 + ".lan", "172-" + "16-5-9",
                    "https%3A%2F%2Fip-" + dashed + "%3A8080"):
        try:
            _assert_flagged_as_written("private-address-range", spelled)
        except AssertionError:
            missed.append(spelled)
    assert not missed, missed


def test_an_encoded_value_in_a_filename_is_flagged():
    """Reported once, and with the name as it is written in both places it is printed."""
    for rel in ("log-ip-%s.txt" % ADDR.replace(".", "-"),
                "notes-%s.txt" % _percent(_percent(ADDR))):      # readable after two passes only
        with tempfile.TemporaryDirectory() as d:
            _corpus(d, {rel: "nothing private in this body\n"})
            rc, out = _run(["--root", d])
        assert rc == 1, out
        assert [l for l in out.splitlines() if "\u26d4" in l] == [
            "  \u26d4 %s:0 [private-material/private-address-range] NAME-ARM: the PATH carries it"
            " \u2014 %s" % (rel, rel)], out


def test_encoded_text_without_a_private_value_stays_clean():
    """Mostly controls: they pass while nothing decodes, and must still pass once something does."""
    home, win = "/ho" + "me/user/project", "C:" + "\\Users" + "\\user\\work"
    for line in (
            _json_text(win), _json_unicode(win), _percent(win),
            _json_slash(home), _json_unicode(home), _percent(home),
            _json_text(_json_text(win)), _percent("~/artifacts/x"),
            '{"note": "caf\\u00e9 \\u201cheading\\u201d\\nnext", "url": "https:\\/\\/example.org\\/a"}',
            "100% of runs, 50%off, %s/%d, \\d{1,3}\\.\\d{1,3}, \\u12, trailing \\",
            # dashes: dates, times, versions, ranges, longer digit runs, not-an-octet, public
            "released 2026-10-12, version 10-2-1-3, pages 10-20-30-40",
            "backup-10-12-14-30.tar.gz run-10-12-14-30.log notes-10-12-14-30.org",
            "stamp 2026-10-12-14-30 and 10-12-14-30-59 and 192-" + "168-1",
            "ip-10-20-30-400 ip-10-02-14-05 ip-10-20-30-40-50 1-192-" + "168-1-7",
            "ip-198-51-100-7.example.net and 203-0-113-9.example.net and ip-192-0-2-1"):
        rc, out = _scan_one(line + "\n")
        assert rc == 0, "over-breadth: %r\n%s" % (line, out)


def test_every_encoding_has_a_committed_plant_that_the_bare_regex_misses():
    """An encoded plant the regex already matches as written would prove nothing about decoding.
    Losing one of these lines must be noticed, so the count per rule is stated."""
    missed_raw = dict.fromkeys((name for _cls, name, _rx in scrub_arm.BASELINE), 0)
    with open(scrub_arm.PLANT, encoding="utf-8") as fh:
        for line in fh:
            for cls, name, rx in scrub_arm.BASELINE:
                tag = "PLANT: [%s/%s] " % (cls, name)
                if line.startswith(tag) and not re.search(rx, line[len(tag):], re.IGNORECASE):
                    missed_raw[name] += 1
    assert missed_raw == {
        "private-address-range": 4,          # \u, percent, dashed after a host word, dashed bare
        "home-path": 5,                      # \\, \/, \u for each separator, percent
        "home-path-tilde": 3,                # \/, \u, percent
        "person-attribution": 2,             # \u, percent
        "self-reference-attribution": 2,     # \u, percent
    }, missed_raw


def test_a_long_hostile_line_is_read_in_bounded_time():
    """Roughly a megabyte per line. Linear work takes a second or so; quadratic work would not
    finish inside this limit on any machine."""
    size = 1000000
    started = time.monotonic()
    for unit in ("\\", "%", "%5C", "\\u005c", "10-", "ip-" + "10-1-1-1.a.", "10-1-1-1.", "~a", "-"):
        rc, out = _scan_one(unit * (size // len(unit)) + "\n")
        assert rc in (0, 1), out[:400]
    assert time.monotonic() - started < 90


def _run_checks(checks):
    failures = 0
    skipped = 0
    for fn in checks:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except SkipTest as exc:
            skipped += 1
            print("  SKIP  %s: %s" % (fn.__name__, exc))
        except AssertionError as exc:
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, exc))
    if skipped:
        print("RESULT: %d check(s) UNMEASURED, %d RED" % (skipped, failures))
        sys.exit(2)
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(MARKER)


def test_runner_reports_a_skip_and_exits_two():
    check = test_a_file_that_cannot_be_READ_is_still_unmeasured
    output = io.StringIO()
    with patch.object(os, "geteuid", return_value=0), contextlib.redirect_stdout(output):
        try:
            _run_checks([check])
        except SystemExit as exc:
            assert exc.code == 2
        except SkipTest as exc:
            raise AssertionError("skip escaped the runner") from exc
        else:
            raise AssertionError("runner returned after a skip")
    out = output.getvalue()
    assert "SKIP  %s: root can read a file of mode 000" % check.__name__ in out, out
    assert "1 check(s) UNMEASURED" in out and MARKER not in out, out


ALL = [v for k, v in sorted(globals().items()) if k.startswith("test_")]

if __name__ == "__main__":
    _run_checks(ALL)
