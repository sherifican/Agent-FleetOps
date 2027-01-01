"""The voice guard's SCOPE is the part of it that can be wrong silently.

The word-matching half of `guard/voice_check.py` is covered by its own pinned self-test. The
half nothing watched is `in_scope()`: a file the guard never opens produces exactly the same
green as a file it opened and cleared. That is the failure this file exists for — a scope that
quietly narrows reports "the published prose is first-person singular" about prose it never read.

WHAT CHANGED AND WHY. Scope was "any README, plus docs/, adopt/, specs/". A root-level document
that is not called README — an addendum pasted into an adopting fleet's brief, a staging note —
is as front-facing as the README beside it and was outside. Root-level `.md` is now in scope.

SCOPE, STATED OUT LOUD. This asserts which paths the guard READS. It does not assert that any
particular verdict is right; the self-test covers that. It imports the shipping module rather
than restating its rule, so a change to `in_scope()` reaches these assertions.

THE BOUNDARY, ADDED LATER. README.md line 61 links the shipped skill by its NAME,
`[should-we](skills/should-we/SKILL.md)`, and the `\b`-bounded pattern read both tokens as the
pronoun: a hyphen is a word break to `\b`. The doctrine in the guard's header is to fix the
checker rather than rewrite correct prose, so the second half of this file pins the boundary —
a hyphen-joined compound is a name and must not fire; the bare pronoun in prose must still fire
(those are the preservation controls, green before and after); and an exemption declared for a
file whose only "plural" was a compound is now STALE, because the declaration is checked.
"""
import os
import shutil
import socket
import subprocess
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO, "guard"))

import voice_check  # noqa: E402  (path set above, deliberately)


def test_a_root_level_document_that_is_not_a_readme_is_in_scope():
    """The A13 case. Front-facing is about where a visitor looks, not about a filename."""
    assert voice_check.in_scope("ACTIONABLE_ADDENDUM.md"), (
        "a root-level document is front-facing whatever it is called")
    assert voice_check.in_scope("STAGING_README.md")


def test_the_widening_stops_at_the_root_and_at_markdown():
    """Negative control on the same rule — a scope that admits everything is not a scope.

    Without this, `in_scope` returning True unconditionally would satisfy the test above.
    """
    assert not voice_check.in_scope("skills/example/SKILL.md"), (
        "adopted material keeps the adopting team's voice; it must stay out of scope")
    assert not voice_check.in_scope("guard/implementation.py")
    assert not voice_check.in_scope("LICENSE")
    assert not voice_check.in_scope("actionable_rollup.py"), (
        "root-level widening is for documents, not for source")


def test_the_previously_covered_surfaces_are_still_covered(tmp_path):
    """A widening must not drop what it replaced — the pinning-defect check, run forwards."""
    for rel in ("README.md", "guard/README.md", "docs/anything.md",
                "adopt/anything.md", "specs/anything.md",
                "guard/specs/anything.md", "tui/specs/anything.md"):
        assert voice_check.in_scope(rel), rel
    for directory in ("guard/specs", "tui/specs"):
        doc = tmp_path / directory / "sample.md"
        doc.parent.mkdir(parents=True, exist_ok=True)
        doc.write_text("We should inspect our output.\n")
        code, report = voice_check.check(str(tmp_path))
        assert code == 1 and any(directory in ln for ln in report), report
        doc.write_text("Inspect the output.\n")
        assert voice_check.check(str(tmp_path))[0] == 0



def test_the_shipping_entry_point_reads_the_newly_scoped_files(monkeypatch):
    """in_scope() agreeing is not proof the RUN opens them — assert on the shipped output.

    The count line is the aggregate a reader actually sees, so it is the thing asserted.
    """
    run = subprocess.run([sys.executable, os.path.join("guard", "voice_check.py")],
                         cwd=REPO, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr
    # Nested guard and TUI specifications are front-facing too.
    # 45 -> 44 on 2026-09-19: tui/specs/spec_arm_s_strict_add_precision.md was removed as
    # off-topic, so the front-facing set is one file smaller. The number tracks that set; if
    # it moves without a file being added or removed, the scan's reach changed and THAT is
    # the thing to investigate.
    # 44 -> 48 with the diagrams: docs/diagrams/README.md and its three SVGs joined the set.
    # 48 -> 49 with guard/specs/SPEC_leg_refusal.md.
    # 49 -> 50 with guard/specs/SPEC_pseudo_test_check.md.
    # 50 -> 51 with guard/specs/SPEC_guard_side_effects.md.
    # 51 -> 52 with docs/screenshots/README.md.
    # 52 -> 53 with guard/specs/SPEC_hook_allow_audit.md, 54 with SPEC_omission_check.md.
    # 54 -> 60 when long README sections moved into pages of their own under docs/: disk.md,
    # guard-ladder.md, measurements.md, phone.md, skill-patterns.md and why.md.
    # 60 -> 62 with SPEC_target_check.md and SPEC_stop_disclosure.md, 63 with SPEC_dispatch_outcome.md,
    # 64 with SPEC_approval_probe.md.
    assert "scanned 64 text file(s)" in run.stdout, (
        "the front-facing files did not join the scanned set: " + run.stdout)
    assert "1 declared exemption(s)" in run.stdout, (
        "the addendum's exemption is not being counted: " + run.stdout)
    # The number alone is right too when one file is left out and another joins. So the page is asked for
    # by name: check(), which the entry point prints, has to open it.
    opened, really_open = [], voice_check._open_regular

    def recording_open(path):
        opened.append(os.path.relpath(path, REPO).replace(os.sep, "/"))
        return really_open(path)

    monkeypatch.setattr(voice_check, "_open_regular", recording_open)
    assert voice_check.check(REPO)[0] == 0
    assert "docs/screenshots/README.md" in opened, "the page of screenshots was not read"


def test_the_self_test_still_passes():
    """The guard's own pinned cases, run through the shipping entry point."""
    run = subprocess.run([sys.executable, os.path.join("guard", "voice_check.py"), "--selftest"],
                         cwd=REPO, capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, run.stdout + run.stderr


# --- the boundary: a hyphen-joined compound is a name, not the pronoun ---------------------------

README_LINE_61 = ("| `skills/` | ... blocked-page retrieval, the [should-we](skills/should-we/SKILL.md) "
                  "directive check (interrogate the premise before executing an imperative), and more. |")

COMPOUNDS = [
    pytest.param(README_LINE_61, id="README.md:61 (the instance)"),
    pytest.param("the should-we check", id="should-we"),
    pytest.param("a we-first design", id="we-first"),
    pytest.param("deployed to us-east", id="us-east"),
    pytest.param("the our-team channel", id="our-team"),
    pytest.param("`we-first`", id="code span"),
    pytest.param("skills/should-we/SKILL.md", id="path"),
    pytest.param("see skills/should-we/SKILL.md, then `us-east-1`.", id="path and code span in prose"),
]

PRONOUNS = [
    pytest.param("we ship", id="we ship"),
    pytest.param("our fleet", id="our fleet"),
    pytest.param("let us", id="let us"),
    pytest.param("We measured it.", id="We at line start"),
    pytest.param("Measured. We shipped.", id="after a full stop"),
    pytest.param("measured, we shipped", id="after a comma"),
    pytest.param("the result (we think) stands", id="in parentheses"),
    pytest.param('the word "we" is the false collective', id="in quotes"),
    pytest.param("we\u2019re done", id="we\u2019re (curly)"),
    pytest.param("let's go", id="let's"),
    pytest.param("ours, ourselves", id="ours / ourselves"),
    pytest.param("the should-we check is one we ship", id="bare pronoun beside a compound"),
    pytest.param("one of us \u2014 not them", id="before an em dash (not a hyphen)"),
]


@pytest.mark.parametrize("text", COMPOUNDS)
def test_a_hyphen_joined_compound_is_a_name_not_the_pronoun(text):
    """RED on the `\b` pattern, GREEN on the hyphen-aware boundary."""
    assert voice_check.PLURAL.search(text) is None, text


@pytest.mark.parametrize("text", PRONOUNS)
def test_the_bare_pronoun_in_prose_still_fires(text):
    """Preservation controls — green before and after, or the fix widened into a blanket."""
    assert voice_check.PLURAL.search(text) is not None, text


def _front_facing_tree(tmp_path):
    root = tmp_path / "repo"
    (root / "guard").mkdir(parents=True)
    return root


def test_the_shipping_scan_clears_a_compound_and_still_refuses_the_pronoun(tmp_path):
    """`PLURAL.search` agreeing is not the verdict a reader sees; `check()` is."""
    root = _front_facing_tree(tmp_path)
    readme = root / "README.md"

    readme.write_text(README_LINE_61 + "\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 0, report

    readme.write_text(README_LINE_61 + "\nIt is the one we ship.\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 1, report
    assert any("README.md" in ln for ln in report), report
    assert any(ln.strip().startswith("2:") for ln in report), (
        "the hit must be the pronoun on line 2, not the compound on line 1: " + "\n".join(report))


def test_an_exemption_for_a_compound_only_file_is_reported_stale(tmp_path):
    """The allow-list is CHECKED. A file exempted because its compounds used to read as plural
    now contains no plural at all, and the declaration must say so rather than sit there."""
    root = _front_facing_tree(tmp_path)
    readme = root / "README.md"
    allow = root / voice_check.ALLOW

    readme.write_text(README_LINE_61 + "\n", encoding="utf-8")
    allow.write_text("README.md\tthe skill name used to trip the regex\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 1, report
    assert any("STALE EXEMPTION" in ln and "README.md" in ln for ln in report), report

    # The same declaration is honoured the moment the file carries a real pronoun.
    readme.write_text(README_LINE_61 + "\nThe word we is quoted here.\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 0, report


# --- an unfinished declaration is named, and still exempts nothing ---------------------------------

NO_REASON = "no reason: a tab and the reason must follow the path"
NO_PATH = "no path before the tab"


def _unfinished(report):
    return [ln.strip() for ln in report if "UNFINISHED" in ln]


@pytest.mark.parametrize("text, code", [("We ship.\n", 1), ("It ships.\n", 0)], ids=["plural", "singular"])
@pytest.mark.parametrize("line, missing", [
    pytest.param("README.md", NO_REASON, id="path alone"),
    pytest.param("README.md\t", NO_REASON, id="path and tab"),
    pytest.param("README.md\t  ", NO_REASON, id="reason of blanks"),
    pytest.param("README.md    it quotes a phrase", NO_REASON, id="blanks for the tab"),
    pytest.param("\tREADME.md\t", NO_REASON, id="indented path and tab"),
    pytest.param(" \t README.md\t \t", NO_REASON, id="indented path and a reason of blanks"),
    pytest.param("\tit quotes a phrase", NO_PATH, id="no path"),
    pytest.param("  \tit quotes a phrase", NO_PATH, id="path of blanks"),
])
def test_an_unfinished_exemption_is_reported_with_its_line_and_what_is_missing(
        tmp_path, line, missing, text, code):
    """The line was dropped without a word, so the reader saw a violation and not that the exemption
    is unfinished. It still exempts nothing, and the status is the one the prose earns: 1 for the
    plural, 0 for a file without one."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text(text, encoding="utf-8")
    (root / voice_check.ALLOW).write_text("# a comment\n\n" + line + "\n", encoding="utf-8")
    got, report = voice_check.check(str(root))
    assert _unfinished(report) == [
        "UNFINISHED EXEMPTION  %s line 3 exempts nothing \u2014 %s" % (voice_check.ALLOW, missing)], report
    assert got == code, report
    assert any("PLURAL  README.md" in ln for ln in report) == (code == 1), report


def test_a_finished_exemption_a_comment_and_a_blank_line_are_not_unfinished(tmp_path):
    """Control, green before and after. The indented line has always been read as a path."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text("We ship.\n", encoding="utf-8")
    (root / voice_check.ALLOW).write_text(
        "# a comment\n \t# another\n \t \n\n \tREADME.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 0 and _unfinished(report) == [], report
    assert "1 declared exemption(s)" in report[1], report


UNMEASURED = "UNMEASURED: no text files were scanned, so a clean result would mean nothing"


@pytest.mark.parametrize("allow, more", [
    pytest.param(b"# c\nREADME.md\t\n\treason\n", [
        "UNFINISHED EXEMPTION  %s line 2 exempts nothing \u2014 %s" % (voice_check.ALLOW, NO_REASON),
        "UNFINISHED EXEMPTION  %s line 3 exempts nothing \u2014 %s" % (voice_check.ALLOW, NO_PATH)],
        id="two unfinished lines"),
    pytest.param(b"README.md \xff\n", [
        voice_check.ALLOW + " could not be read: it is not valid UTF-8"], id="not text"),
])
def test_unfinished_exemptions_are_named_when_there_is_no_file_to_scan(tmp_path, allow, more):
    """The run stopped before it read the list. Status and first line stay as they were, also when
    the list cannot be read: that must not turn "not measured" into a traceback."""
    root = _front_facing_tree(tmp_path)
    (root / voice_check.ALLOW).write_bytes(allow)
    code, report = voice_check.check(str(root))
    assert (code, report[0], [ln.strip() for ln in report[1:]]) == (2, UNMEASURED, more)


def test_with_no_file_to_scan_a_finished_exemption_adds_nothing(tmp_path):
    """Control, green before and after: with a finished line, and with no list at all."""
    root = _front_facing_tree(tmp_path)
    assert voice_check.check(str(root)) == (2, [UNMEASURED])
    (root / voice_check.ALLOW).write_text("README.md\tit quotes a phrase\n", encoding="utf-8")
    assert voice_check.check(str(root)) == (2, [UNMEASURED])


# --- a list that cannot be read is "not measured", and no list can block the run ------------------

def _shipped_run(root):
    """The entry point itself, over ROOT. It finds its tree from its own place."""
    for name in ("voice_check.py", "verdict_file.py"):
        shutil.copy(os.path.join(REPO, "guard", name), root / "guard")
    return subprocess.run([sys.executable, os.path.join("guard", "voice_check.py")], cwd=root,
                          capture_output=True, text=True, timeout=60)


def _not_utf8(allow):
    allow.write_bytes(b"# a comment\nREADME.md\t\xff\n")


def _closed(allow):
    allow.write_text("README.md\tit quotes a phrase\n", encoding="utf-8")
    allow.chmod(0)
    if os.access(allow, os.R_OK):
        pytest.skip("this user may read a file of mode 0")


def _loop(allow):
    allow.symlink_to(allow.name)


@pytest.mark.parametrize("text", ["We ship.\n", "It ships.\n"], ids=["plural", "singular"])
@pytest.mark.parametrize("make, why", [
    pytest.param(_not_utf8, "it is not valid UTF-8", id="not UTF-8"),
    pytest.param(_closed, "Permission denied", id="no permission"),
    pytest.param(_loop, "Too many levels of symbolic links", id="a link to itself"),
])
def test_a_list_that_cannot_be_read_is_unmeasured_and_named(tmp_path, make, why, text):
    """The first two ended in a traceback with exit status 1, which this file documents as a
    violation; the third was taken for no list. Status 2 and one line, whatever the prose says."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text(text, encoding="utf-8")
    make(root / voice_check.ALLOW)
    run = _shipped_run(root)
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: %s could not be read: %s\n" % (voice_check.ALLOW, why), "")


def test_a_tree_without_prose_names_the_reason_too(tmp_path):
    root = _front_facing_tree(tmp_path)
    _loop(root / voice_check.ALLOW)
    assert voice_check.check(str(root)) == (2, [UNMEASURED, "   %s could not be read: %s" % (
        voice_check.ALLOW, "Too many levels of symbolic links")])


# The list is a regular file until something opens it. Whatever tested its name before that saw a file.
_SWAP_AT_THE_OPEN = """
import builtins, stat
LIST = os.path.join(sys.argv[2], voice_check.ALLOW)
def swapping(real):
    def opener(path, *args, **kwargs):
        if path == LIST and stat.S_ISREG(os.stat(LIST).st_mode):
            os.unlink(LIST)
            os.mkfifo(LIST)
        return real(path, *args, **kwargs)
    return opener
os.open, builtins.open = swapping(os.open), swapping(builtins.open)
"""


@pytest.mark.parametrize("arrives", [
    pytest.param(_SWAP_AT_THE_OPEN, id="after a test of the name"),
    pytest.param("", id="before the run"),
])
def test_a_pipe_in_the_place_of_the_list_does_not_block(tmp_path, arrives):
    """The name was tested and then opened, and a pipe that arrived between the two made the open wait
    for good. In the first case the pipe takes the place of a good list right before the open. The
    second case is a control. Both in a process of their own, so that a wait is a failure."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text("We ship.\n", encoding="utf-8")
    if arrives:
        (root / voice_check.ALLOW).write_text("README.md\tit quotes a phrase\n", encoding="utf-8")
    else:
        os.mkfifo(root / voice_check.ALLOW)
    code = ("import os, sys; sys.path.insert(0, sys.argv[1]); import voice_check\n" + arrives +
            "print(voice_check.check(sys.argv[2])[0])")
    try:
        run = subprocess.run([sys.executable, "-c", code, os.path.join(REPO, "guard"), str(root)],
                             capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("the open of the allow-list waited for a writer")
    assert (run.returncode, run.stdout, run.stderr) == (0, "1\n", "")


def _socket(allow):
    here = os.getcwd()
    os.chdir(allow.parent)                 # the address of a socket has a short limit
    try:
        with socket.socket(socket.AF_UNIX) as sock:
            sock.bind(allow.name)
    finally:
        os.chdir(here)


@pytest.mark.parametrize("make", [
    pytest.param(lambda allow: None, id="absent"),
    pytest.param(lambda allow: allow.parent.rmdir(), id="no guard directory"),
    pytest.param(lambda allow: (allow.parent.rmdir(), allow.parent.write_text("x\n")),
                 id="guard is a file"),
    pytest.param(os.mkdir, id="directory"),
    pytest.param(_socket, id="socket"),
    pytest.param(lambda allow: allow.symlink_to("nowhere"), id="dangling link"),
])
def test_what_is_no_regular_file_is_no_list(tmp_path, make):
    """Control, green before and after: no exemption, and the verdict is the one the prose earns."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text("We ship.\n", encoding="utf-8")
    make(root / voice_check.ALLOW)
    code, report = voice_check.check(str(root))
    assert code == 1 and "0 declared exemption(s)" in report[1], report


def test_a_link_to_a_list_is_followed(tmp_path):
    """Control, green before and after."""
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text("We ship.\n", encoding="utf-8")
    (root / "guard" / "list").write_text("README.md\tit quotes a phrase\n", encoding="utf-8")
    (root / voice_check.ALLOW).symlink_to("list")
    assert voice_check.check(str(root))[0] == 0


# --- a prose file that is not read is not clean ----------------------------------------------------

NO_FILE = "there is no regular file of that name"
NUL = "it holds a NUL byte near its start"


def _prose_tree(tmp_path, make, readme="It ships.\n"):
    root = _front_facing_tree(tmp_path)
    (root / "README.md").write_text(readme, encoding="utf-8")
    (root / "docs").mkdir()
    make(root / "docs" / "x.md")
    return root


def _shut(path):
    path.write_text("We ship.\n", encoding="utf-8")
    path.chmod(0)
    if os.access(path, os.R_OK):
        pytest.skip("this user may read a file of mode 0")


UNREAD = pytest.mark.parametrize("make, why", [
    pytest.param(_shut, "Permission denied", id="no permission"),
    pytest.param(_loop, "Too many levels of symbolic links", id="a link to itself"),
    pytest.param(lambda path: path.symlink_to("nowhere"), NO_FILE, id="a link to nowhere"),
    pytest.param(lambda path: (os.mkfifo(path.parent / "p"), path.symlink_to("p")), NO_FILE, id="a link to a pipe"),
    pytest.param(os.mkfifo, NO_FILE, id="pipe"),
    pytest.param(_socket, NO_FILE, id="socket"),
    pytest.param(lambda path: path.symlink_to("/dev/null"), NO_FILE, id="a link to a device"),
    pytest.param(lambda path: path.write_bytes(b"We ship.\0\n"), NUL, id="a NUL byte"),
    pytest.param(lambda path: path.write_text("We ship.\n", encoding="utf-16"), NUL, id="UTF-16"),
    pytest.param(lambda path: path.write_bytes(b"x" * 7999 + b"\0"), NUL, id="the last byte that is looked at"),
])


@UNREAD
def test_a_prose_file_that_cannot_be_read_is_named_and_not_counted(tmp_path, make, why):
    """It was counted as scanned and the prose called clean, or the check waited for a writer for good."""
    run = _shipped_run(_prose_tree(tmp_path, make))
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: 1 prose file(s) could not be read\n"
           "   scanned 1 text file(s) \u00b7 0 declared exemption(s)\n"
           "   NOT READ  docs/x.md: %s\n" % why, "")


@UNREAD
def test_a_violation_beside_it_keeps_its_status_and_both_are_named(tmp_path, make, why):
    run = _shipped_run(_prose_tree(tmp_path, make, readme="We ship.\n"))
    assert (run.returncode, run.stderr) == (1, "")
    assert run.stdout.splitlines()[0] == "voice \u2014 1 plural-voice line(s) in 1 file(s)"
    assert "   PLURAL  README.md" in run.stdout.splitlines()
    assert "   NOT READ  docs/x.md: %s" % why in run.stdout.splitlines()


def test_an_exemption_for_a_file_that_cannot_be_read_is_not_called_stale(tmp_path):
    """Whether the file still holds the words is not known. A row for a file that is gone is stale, as before."""
    root = _prose_tree(tmp_path, _shut)
    (root / voice_check.ALLOW).write_text("docs/x.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert (code, report[2:]) == (2, ["   NOT READ  docs/x.md: Permission denied"])
    (root / voice_check.ALLOW).write_text("docs/gone.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 1 and report[0] == "1 exemption(s) no longer needed" and len(report) == 4, report


def test_a_tracked_file_that_is_gone_is_not_measured(tmp_path):
    """The list of files comes from the index, and nothing was read for this one."""
    root = _prose_tree(tmp_path, lambda path: path.write_text("We ship.\n", encoding="utf-8"))
    for args in (("init", "-q"), ("add", "-A")):
        subprocess.run(["git", *args], cwd=root, check=True)
    assert voice_check.check(str(root))[0] == 1
    (root / "docs" / "x.md").unlink()
    code, report = voice_check.check(str(root))
    assert (code, report[-1]) == (2, "   NOT READ  docs/x.md: " + NO_FILE)


def test_a_pipe_that_takes_the_place_of_a_prose_file_at_the_open_does_not_block(tmp_path):
    """A test of the name would still see a regular file. In a process of its own, so that a wait is a failure."""
    root = _prose_tree(tmp_path, lambda path: path.write_text("It ships.\n", encoding="utf-8"))
    code = ("import os, sys; sys.path.insert(0, sys.argv[1]); import voice_check\n" +
            _SWAP_AT_THE_OPEN.replace("voice_check.ALLOW", "'docs', 'x.md'") +
            "code, report = voice_check.check(sys.argv[2])\nprint(code, report[-1].strip())")
    try:
        run = subprocess.run([sys.executable, "-c", code, os.path.join(REPO, "guard"), str(root)],
                             capture_output=True, text=True, timeout=20)
    except subprocess.TimeoutExpired:
        pytest.fail("the open of a prose file waited for a writer")
    assert (run.returncode, run.stdout, run.stderr) == (0, "2 NOT READ  docs/x.md: %s\n" % NO_FILE, "")


@pytest.mark.parametrize("make, line", [
    pytest.param(lambda path: path.write_bytes(b"It ships.\ncaf\xe9: we ship\n"), "2: caf\ufffd: we ship", id="not UTF-8"),
    pytest.param(lambda path: ((path.parent / "real").write_text("We ship.\n"), path.symlink_to("real")),
                 "1: We ship.", id="a link to a file"),
    pytest.param(lambda path: path.write_bytes(b"It ships.\r\nWe ship.\r\n"), "2: We ship.", id="CRLF"),
])
def test_control_what_was_read_before_still_is(tmp_path, make, line):
    """Green before and after."""
    code, report = voice_check.check(str(_prose_tree(tmp_path, make)))
    assert code == 1 and report[1].startswith("   scanned 2 text file(s)"), report
    assert report[2:] == ["   PLURAL  docs/x.md", "             " + line]


def test_an_exemption_for_a_file_with_a_nul_byte_is_not_called_stale(tmp_path):
    """Whether it still holds the words is not known."""
    root = _prose_tree(tmp_path, lambda path: path.write_bytes(b"We ship.\0\n"))
    (root / voice_check.ALLOW).write_text("docs/x.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert (code, report[2:]) == (2, ["   NOT READ  docs/x.md: " + NUL])


def test_control_a_binary_file_that_is_no_prose_stays_out_of_scope(tmp_path):
    """Green before and after. A NUL byte far from the start does not keep a prose file from being read."""
    root = _prose_tree(tmp_path, lambda path: path.write_bytes(b"It ships.\n" * 800 + b"\0\nWe ship.\n"))
    (root / "docs" / "x.png").write_bytes(b"\x89PNG\0we ship\n")
    (root / "guard" / "data.txt").write_bytes(b"we\0ship\n")
    code, report = voice_check.check(str(root))
    assert code == 1 and report[1:3] == ["   scanned 2 text file(s) \u00b7 0 declared exemption(s)",
                                         "   PLURAL  docs/x.md"] and len(report) == 4, report


@pytest.fixture
def shut_folder(tmp_path):
    """A tree without git, and in it a folder with a README that nobody may list."""
    root = _prose_tree(tmp_path, lambda path: path.write_text("It ships.\n", encoding="utf-8"))
    folder = root / "tools" / "x"
    folder.mkdir(parents=True)
    (folder / "README.md").write_text("We ship.\n", encoding="utf-8")
    folder.chmod(0)
    if os.access(folder, os.R_OK):
        folder.chmod(0o700)
        pytest.skip("this user may list a folder of mode 0")
    yield root
    folder.chmod(0o700)


def test_a_folder_that_cannot_be_listed_is_named_and_not_measured(shut_folder):
    """It was passed over without a word and the prose called clean."""
    run = _shipped_run(shut_folder)
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: 1 folder(s) could not be read\n"
           "   scanned 2 text file(s) \u00b7 0 declared exemption(s)\n"
           "   NOT READ  tools/x/: Permission denied\n", "")
    unread = {}
    assert voice_check.scan(str(shut_folder), unread) == {} and unread == {"tools/x/": "Permission denied"}
    (shut_folder / "docs" / "x.md").write_bytes(b"\0")
    run = _shipped_run(shut_folder)
    assert run.returncode == 2
    assert run.stdout.splitlines()[0] == "voice \u2014 UNMEASURED: 1 prose file(s) and 1 folder(s) could not be read"


def test_a_violation_beside_a_folder_that_cannot_be_listed_keeps_its_status(shut_folder):
    (shut_folder / "README.md").write_text("We ship.\n", encoding="utf-8")
    code, report = voice_check.check(str(shut_folder))
    assert code == 1 and "   PLURAL  README.md" in report, report
    assert "   NOT READ  tools/x/: Permission denied" in report, report


def test_an_exemption_below_a_folder_that_cannot_be_listed_is_not_called_stale(shut_folder):
    """The file may be there. A row for a file beside the folder is stale, as before."""
    allow = shut_folder / voice_check.ALLOW
    allow.write_text("tools/x/README.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(shut_folder))
    assert (code, report[2:]) == (2, ["   NOT READ  tools/x/: Permission denied"])
    allow.write_text("tools/xy.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(shut_folder))
    assert code == 1 and report[0] == "1 exemption(s) no longer needed", report


def test_a_tree_without_prose_names_the_folder_too(shut_folder):
    (shut_folder / "README.md").unlink()
    shutil.rmtree(shut_folder / "docs")
    assert voice_check.check(str(shut_folder)) == (2, [UNMEASURED, "   NOT READ  tools/x/: Permission denied"])


def test_a_list_that_cannot_be_read_does_not_hide_the_folder(shut_folder):
    """Only the list was named."""
    _not_utf8(shut_folder / voice_check.ALLOW)
    assert voice_check.check(str(shut_folder)) == (2, [
        "UNMEASURED: %s could not be read: it is not valid UTF-8" % voice_check.ALLOW,
        "   NOT READ  tools/x/: Permission denied"])


@pytest.mark.parametrize("spoil, why", [
    pytest.param(_not_utf8, "it is not valid UTF-8", id="not UTF-8"),
    pytest.param(_closed, "Permission denied", id="no permission"),
    pytest.param(_loop, "Too many levels of symbolic links", id="a link to itself"),
])
def test_a_list_that_cannot_be_read_hides_neither_a_file_nor_a_folder(shut_folder, spoil, why):
    """The run stopped before it opened the prose. The plural in README.md is not reported: the list may exempt it."""
    spoil(shut_folder / voice_check.ALLOW)
    (shut_folder / "README.md").write_text("We ship.\n", encoding="utf-8")
    (shut_folder / "docs" / "x.md").unlink()
    _shut(shut_folder / "docs" / "x.md")
    (shut_folder / "docs" / "y.md").write_bytes(b"\0")
    run = _shipped_run(shut_folder)
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: %s could not be read: %s\n"
           "   NOT READ  docs/x.md: Permission denied\n"
           "   NOT READ  docs/y.md: %s\n"
           "   NOT READ  tools/x/: Permission denied\n" % (voice_check.ALLOW, why, NUL), "")


@pytest.mark.parametrize("make", [
    pytest.param(os.mkfifo, id="pipe"),
    pytest.param(lambda allow: allow.symlink_to("nowhere"), id="a link to nowhere"),
])
def test_control_what_is_no_list_leaves_the_prose_judged_and_the_rest_named(shut_folder, make):
    """Green before and after. Nothing of that kind is a list, so there is no exemption, and the hits count."""
    make(shut_folder / voice_check.ALLOW)
    (shut_folder / "docs" / "x.md").unlink()
    _shut(shut_folder / "docs" / "x.md")
    named = ["   NOT READ  docs/x.md: Permission denied", "   NOT READ  tools/x/: Permission denied"]
    code, report = voice_check.check(str(shut_folder))
    assert (code, report[1:]) == (2, ["   scanned 1 text file(s) \u00b7 0 declared exemption(s)"] + named)
    (shut_folder / "README.md").write_text("We ship.\n", encoding="utf-8")
    code, report = voice_check.check(str(shut_folder))
    assert code == 1 and "   PLURAL  README.md" in report and report[-2:] == named, report


def test_control_with_an_index_the_folders_are_not_walked(shut_folder):
    """Green before and after. The index lists every file, also below a folder that nobody may list."""
    for args in (("init", "-q"), ("add", "README.md", "docs")):
        subprocess.run(["git", *args], cwd=shut_folder, check=True)
    assert voice_check.check(str(shut_folder))[0] == 0


# --- a link to a file outside the tree --------------------------------------------------------------

LEADS_OUT = "it leads to a file outside the tree"
WITH_AND_WITHOUT_GIT = pytest.mark.parametrize("git", [False, True], ids=["walk", "index"])


def _tree_with_a_link_out(tmp_path, name, text, git, readme="It ships.\n"):
    root = _prose_tree(tmp_path, lambda path: None, readme=readme)
    other = root.with_name(root.name + "-other.md")         # its path begins with the path of the tree
    other.write_text(text, encoding="utf-8")
    (root / name).symlink_to(os.path.relpath(other, (root / name).parent))
    for args in (("init", "-q"), ("add", "-A")) if git else ():
        subprocess.run(["git", *args], cwd=root, check=True)
    return root


@WITH_AND_WITHOUT_GIT
@pytest.mark.parametrize("text", ["We ship.\n", "It ships.\n"], ids=["plural", "singular"])
def test_a_link_to_a_file_outside_the_tree_is_named_and_its_text_does_not_decide(tmp_path, text, git):
    """The status was 1 or 0 by the text of a file that is not published."""
    root = _tree_with_a_link_out(tmp_path, "docs/x.md", text, git)
    run = _shipped_run(root)
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: 1 prose file(s) could not be read\n"
           "   scanned 1 text file(s) \u00b7 0 declared exemption(s)\n"
           "   NOT READ  docs/x.md: %s\n" % LEADS_OUT, "")


@WITH_AND_WITHOUT_GIT
def test_a_violation_beside_a_link_out_of_the_tree_keeps_its_status(tmp_path, git):
    """And an exemption for the link is not called stale."""
    root = _tree_with_a_link_out(tmp_path, "docs/x.md", "It ships.\n", git, readme="We ship.\n")
    (root / voice_check.ALLOW).write_text("docs/x.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert (code, report[2:]) == (1, ["   PLURAL  README.md", "             1: We ship.",
                                      "   NOT READ  docs/x.md: " + LEADS_OUT])


@WITH_AND_WITHOUT_GIT
def test_an_exemption_list_outside_the_tree_exempts_nothing(tmp_path, git):
    """It turned a violation into a clean result. Without the list no violation can be judged."""
    root = _tree_with_a_link_out(tmp_path, voice_check.ALLOW, "README.md\tit quotes a phrase\n", git, readme="We ship.\n")
    assert voice_check.check(str(root)) == (2, ["UNMEASURED: %s could not be read: %s" % (voice_check.ALLOW, LEADS_OUT)])


# --- a link to a file in a .git folder ---------------------------------------------------------------

INTO_GIT = "it leads to a file in .git, which is not published"


def _tree_with_a_link_into_git(tmp_path, name, text, git, folder="tools/other/.git", readme="It ships.\n"):
    root = _prose_tree(tmp_path, lambda path: None, readme=readme)
    for args in (("init", "-q"),) if git else ():
        subprocess.run(["git", *args], cwd=root, check=True)
    (root / folder).mkdir(parents=True, exist_ok=True)
    (root / folder / "notes.md").write_text(text, encoding="utf-8")
    (root / name).symlink_to(os.path.relpath(root / folder / "notes.md", (root / name).parent))
    for args in (("add", "README.md", name),) if git else ():
        subprocess.run(["git", *args], cwd=root, check=True)
    return root


@WITH_AND_WITHOUT_GIT
@pytest.mark.parametrize("folder", [".git", "tools/other/.git"], ids=["of the tree", "of a tree inside it"])
@pytest.mark.parametrize("text", ["We ship.\n", "It ships.\n"], ids=["plural", "singular"])
def test_a_link_into_git_is_named_and_its_text_does_not_decide(tmp_path, text, folder, git):
    """The status was 1 or 0 by the text of a file that is not published."""
    root = _tree_with_a_link_into_git(tmp_path, "docs/x.md", text, git, folder)
    run = _shipped_run(root)
    if not git and folder == ".git":
        assert (run.returncode, run.stdout, run.stderr) == (
            2, "voice \u2014 UNMEASURED: Git did not supply the file list\n"
               "   scanned 1 text file(s) \u00b7 0 declared exemption(s)\n"
               "   NOT READ  .git: git ls-files failed (exit 128)\n"
               "   NOT READ  docs/x.md: %s\n" % INTO_GIT, "")
        return
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice \u2014 UNMEASURED: 1 prose file(s) could not be read\n"
           "   scanned 1 text file(s) \u00b7 0 declared exemption(s)\n"
           "   NOT READ  docs/x.md: %s\n" % INTO_GIT, "")


@WITH_AND_WITHOUT_GIT
def test_a_violation_beside_a_link_into_git_keeps_its_status(tmp_path, git):
    root = _tree_with_a_link_into_git(tmp_path, "docs/x.md", "It ships.\n", git, readme="We ship.\n")
    code, report = voice_check.check(str(root))
    assert (code, report[2:]) == (1, ["   PLURAL  README.md", "             1: We ship.",
                                      "   NOT READ  docs/x.md: " + INTO_GIT])


@WITH_AND_WITHOUT_GIT
def test_an_exemption_list_in_git_exempts_nothing(tmp_path, git):
    root = _tree_with_a_link_into_git(tmp_path, voice_check.ALLOW, "README.md\tit quotes a phrase\n", git,
                                      readme="We ship.\n")
    assert voice_check.check(str(root)) == (2, ["UNMEASURED: %s could not be read: %s" % (voice_check.ALLOW, INTO_GIT)])


def test_control_names_that_only_look_like_git_are_read(tmp_path):
    """Green before and after, also in a tree that itself lies below a .git folder."""
    for number, folder in enumerate((".github", "tools/x.git", ".git-notes")):
        base = tmp_path / str(number) / ".git"
        base.mkdir(parents=True)
        root = _tree_with_a_link_into_git(base, "docs/x.md", "We ship.\n", False, folder)
        code, report = voice_check.check(str(root))
        assert code == 1 and "   PLURAL  docs/x.md" in report, report


@WITH_AND_WITHOUT_GIT
@pytest.mark.parametrize("text, code", [("We ship.\n", 1), ("It ships.\n", 0)], ids=["plural", "singular"])
def test_control_a_link_to_a_file_of_the_tree_is_read(tmp_path, text, code, git):
    """Green before and after, also when the tree itself is reached through a link."""
    root = _tree_with_a_link_out(tmp_path, "guard/unused.md", "We ship.\n", False)
    (root / "guard" / "real.md").write_text(text, encoding="utf-8")
    (root / "docs" / "x.md").symlink_to("../guard/real.md")
    for args in (("init", "-q"), ("add", "-A")) if git else ():
        subprocess.run(["git", *args], cwd=root, check=True)
    (tmp_path / "by-link").symlink_to(root)
    for path in (root, tmp_path / "by-link"):
        assert voice_check.check(str(path))[0] == code


# --- a link to a directory, in a tree without git --------------------------------------------------

NOT_FOLLOWED = "a link to a directory is not followed"


def _outside(tmp_path):
    (tmp_path / "outside").mkdir()
    (tmp_path / "outside" / "README.md").write_text("We ship.\n", encoding="utf-8")
    return tmp_path / "outside"


@pytest.mark.parametrize("target", [
    pytest.param(lambda tmp_path: _outside(tmp_path), id="out of the tree"),
    pytest.param(lambda tmp_path: "..", id="to the folder above it, a circle"),
    pytest.param(lambda tmp_path: ".", id="to its own folder"),
    pytest.param(lambda tmp_path: "../guard", id="to a folder of the tree"),
])
def test_a_link_to_a_folder_is_named_and_neither_followed_nor_clean(tmp_path, target):
    """The prose below it was not read, and the run said nothing of it and called the prose clean."""
    root = _prose_tree(tmp_path, lambda path: (path.parent / "notes").symlink_to(target(tmp_path)))
    run = _shipped_run(root)
    assert (run.returncode, run.stdout, run.stderr) == (
        2, "voice — UNMEASURED: 1 folder(s) could not be read\n"
           "   scanned 1 text file(s) · 0 declared exemption(s)\n"
           "   NOT READ  docs/notes/: %s\n" % NOT_FOLLOWED, "")
    unread = {}
    assert voice_check.scan(str(root), unread) == {} and unread == {"docs/notes/": NOT_FOLLOWED}


def test_a_link_to_a_folder_with_the_name_of_a_prose_file_is_named_once(tmp_path):
    root = _prose_tree(tmp_path, lambda path: path.symlink_to(_outside(tmp_path)))
    code, report = voice_check.check(str(root))
    assert (code, report[1:]) == (2, ["   scanned 1 text file(s) · 0 declared exemption(s)",
                                      "   NOT READ  docs/x.md/: " + NOT_FOLLOWED])


def test_a_violation_beside_a_link_to_a_folder_keeps_its_status(tmp_path):
    root = _prose_tree(tmp_path, lambda path: (path.parent / "notes").symlink_to(_outside(tmp_path)), readme="We ship.\n")
    code, report = voice_check.check(str(root))
    assert (code, report) == (1, [
        "1 plural-voice line(s) in 1 file(s)", "   scanned 1 text file(s) · 0 declared exemption(s)",
        "   PLURAL  README.md", "             1: We ship.", "   NOT READ  docs/notes/: " + NOT_FOLLOWED])


def test_an_exemption_below_a_link_to_a_folder_is_not_called_stale(tmp_path):
    """The file may be there. A row for a file beside the link is stale, as before."""
    root = _prose_tree(tmp_path, lambda path: (path.parent / "notes").symlink_to(_outside(tmp_path)))
    allow = root / voice_check.ALLOW
    allow.write_text("docs/notes/README.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert (code, report[2:]) == (2, ["   NOT READ  docs/notes/: " + NOT_FOLLOWED])
    allow.write_text("docs/notes.md\tit quotes a phrase\n", encoding="utf-8")
    code, report = voice_check.check(str(root))
    assert code == 1 and report[0] == "1 exemption(s) no longer needed", report


@pytest.mark.parametrize("name, named", [("notes", "docs/notes/"), ("x.md", "docs/x.md")])
def test_a_link_to_what_may_not_be_looked_up_is_named_once(shut_folder, name, named):
    """It may lead to a folder. One with the name of a prose file was named before, as that file."""
    (shut_folder / "docs" / "x.md").unlink()
    (shut_folder / "docs" / name).symlink_to("../tools/x/deeper")
    code, report = voice_check.check(str(shut_folder))
    assert (code, report[2:]) == (2, ["   NOT READ  %s: Permission denied" % named,
                                      "   NOT READ  tools/x/: Permission denied"])


def test_control_links_that_lead_to_no_folder_and_the_folder_of_git_are_not_named(tmp_path):
    """Green before and after."""
    root = _prose_tree(tmp_path, lambda path: path.write_text("It ships.\n", encoding="utf-8"))
    for name, target in (("file", "x.md"), ("gone", "nowhere"), ("below-a-file", "x.md/y"), ("itself", "itself"),
                         ("device", "/dev/null"), (".git", str(_outside(tmp_path)))):
        (root / "docs" / name).symlink_to(target)
    assert voice_check.check(str(root)) == (0, ["the published prose is first-person singular",
                                                "   scanned 2 text file(s) · 0 declared exemption(s)"])


def test_control_with_an_index_the_link_alone_is_listed(tmp_path):
    """Green before and after: git holds the link and nothing below it."""
    root = _prose_tree(tmp_path, lambda path: (path.parent / "notes").symlink_to(_outside(tmp_path)))
    for args in (("init", "-q"), ("add", "-A")):
        subprocess.run(["git", *args], cwd=root, check=True)
    assert voice_check._tracked(str(root)) == ["README.md", "docs/notes"]
    assert voice_check.check(str(root))[0] == 0


@pytest.mark.parametrize(("inventory", "reason"), [
    ("empty", "git ls-files returned an empty index"),
    ("broken", "git ls-files failed (exit "),
    ("tracked", ""),
    ("nested-export", ""),
])
def test_git_inventory_sets_the_voice_verdict(tmp_path, inventory, reason):
    root = _front_facing_tree(tmp_path)
    if inventory in ("empty", "tracked", "nested-export"):
        init = tmp_path if inventory == "nested-export" else root
        subprocess.run(["git", "init", "-q", str(init)], check=True)
    if inventory == "broken":
        (root / ".git").write_text("gitdir: missing\n", encoding="utf-8")
    readme = root / "README.md"
    readme.write_text("Singular.\n", encoding="utf-8")
    if inventory == "tracked":
        subprocess.run(["git", "-C", str(root), "add", "README.md"], check=True)
        (root / "UNTRACKED.md").write_text("Our untracked note.\n", encoding="utf-8")
    run = _shipped_run(root)
    assert run.returncode == (2 if reason else 0), run.stdout + run.stderr
    if reason:
        assert "UNMEASURED" in run.stdout and reason in run.stdout
    readme.write_text("Our visible note.\n", encoding="utf-8")
    run = _shipped_run(root)
    assert run.returncode == (2 if reason else 1), run.stdout + run.stderr
    assert "PLURAL  README.md" in run.stdout and "Our visible note." in run.stdout
    assert "UNTRACKED.md" not in run.stdout
