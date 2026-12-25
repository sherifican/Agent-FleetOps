#!/usr/bin/env python3
"""Keep the FRONT-FACING voice first-person singular.

A README is the author talking to a reader, and there is one author here, so "we" is a
false collective. First-person plural is the default register of technical writing, so
it comes back on its own: every new paragraph is another chance, and nobody re-reads the
tree looking for a pronoun.

The scope is deliberately narrow, and the reason is worth stating because the first cut
got it wrong. Material under `skills/` and `templates/` is written to be pulled INTO
somebody else's fleet, where it becomes that team's own operating instructions — "we"
there reads as the adopting team and is self-explanatory in place. Enforcing singular on
it would be correcting prose that is not addressed to a reader at all. So this checks
what a visitor READS to understand the project: README files, any document at the
repository ROOT, `docs/`, `adopt/`, `specs/`, `guard/specs/`, and `tui/specs/`.

The hazard is that some of these words are DATA, not voice. `guard/brief_scan.py`
exists to detect leaked hypotheses and appeals to consensus in dispatch briefs, so it
carries literal patterns and quoted example sentences using exactly this vocabulary.
Rewriting those would break the scanner while leaving every test green, because the
fixtures would have been rewritten to match. Files like that are declared in
`guard/voice_allow.tsv` with a reason.

Every declaration is CHECKED. A listed file that no longer contains any of these words
is reported as a stale exemption, so the allow-list cannot quietly widen into a blanket
permission the way a hand-kept exception list usually does.

A line without a path or without a reason declares nothing and exempts nothing. It is
reported with its number and what is missing, and the status stays the one the prose earns.
Blanks and tabs before the path are allowed: an indented line with a path and a reason counts.

A prose file that cannot be read, that is no regular file, or that holds a NUL byte near its start is
named with the reason. It is not counted as scanned, and an exemption for it is not called stale. The
same holds for a directory that cannot be listed, when the files come from the directories and not from
git: any directory can hold a README. And it holds there for a link to a directory, or to something that
may not be looked up. No such link is followed, because it can lead out of the tree or back into it. An
index holds the link and nothing below it, so with one such a link is named only when it has the name of a
prose file, as a prose file that is no regular file. A prose file or the exemption list that is a link
to a file outside the tree, or to one in a `.git` folder, is not read either, with an index or without one:
that file is not published, so its text must not decide. (`guard/scrub_arm.py` reads such a link as the path it stores. That path is
no prose, and to judge it in place of the file would turn a violation into a clean result, so here the
link is named and not measured.) A link to any other file of the tree is read. An export without a
local `.git` marker uses a directory walk. With that marker, a failed or empty Git listing makes
the result UNMEASURED (2). The walk still reports its findings. For other unread files, a violation
found elsewhere keeps status 1.

A name that holds a character that does not print is shown in its repr() form, on one line.

Without a readable exemption list no violation can be judged. The status is 2, and the run names the
list and everything else it could not read, and no violation.

  0  the published prose is first-person singular
  1  plural voice found in prose, or a stale exemption; it stays 1 if a prose file could not be read as well
  2  UNMEASURED — the file list, a directory, the allow-list or a prose file could not be read, a
     link to a directory was not followed, or nothing was scanned

GUARD-CLASS: guard — published prose that slips into the plural must go red
"""

import errno
import os
import re
import stat
import subprocess
import sys
import traceback

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ALLOW = os.path.join("guard", "voice_allow.tsv")

# Word-boundary matching only: "between", "answer", "power" and "thus" are not hits.
#
# The boundary is NOT `\b`. A hyphen is a word break to `\b`, so a hyphen-joined compound
# reads as the pronoun: README.md line 61 links the shipped skill by its NAME,
# `[should-we](skills/should-we/SKILL.md)`, and both tokens went red as "we". Rewriting
# correct prose to satisfy the regex is what this file's header says not to do, so the
# boundary is a word character OR a hyphen on either side: `should-we`, `we-first`,
# `us-east`, `our-team` are names, while `we ship`, `our fleet`, `let us`, `(we)`, `. We`
# are still voice. A path or code span containing such a compound is covered by the same
# rule, because the pronoun inside it is still hyphen-joined.
_EDGE = r"[\w-]"
PLURAL = re.compile(
    r"(?<!" + _EDGE + r")"
    r"(?:we|us|our|ours|ourselves|we['']re|we['']ve|we['']ll|we['']d|let['']s)"
    r"(?!" + _EDGE + r")",
    re.IGNORECASE)

TEXT_EXT = {".md", ".py", ".sh", ".tsv", ".txt", ".yml", ".yaml", ".toml",
            ".json", ".cfg", ".ini", ".template", ".svg", ".html", ".css", ".js"}

# Front-facing = what a visitor reads to understand the project. Everything else in the
# tree is code, or is material meant to be adopted into another fleet and spoken in that
# fleet's voice.
FRONT_DIRS = ("docs/", "adopt/", "specs/", "guard/specs/", "tui/specs/")


def in_scope(rel):
    rel = rel.replace(os.sep, "/")
    if os.path.basename(rel).lower().startswith("readme") and rel.endswith(".md"):
        return True
    # A document at the ROOT is what a visitor opens next after the README, whatever it
    # is named — an addendum pasted into an adopting fleet's brief, a staging note. Keying
    # the scope on the name README alone left those unread, and a file this guard never
    # opens reports exactly the same green as one it opened and cleared.
    if "/" not in rel and rel.endswith(".md"):
        return True
    return rel.startswith(FRONT_DIRS)


def _is_prose(rel):
    return os.path.splitext(rel)[1].lower() in TEXT_EXT and in_scope(rel)


def _tracked(root, unread=None):
    """The files of the index, or a directory walk.

    A dict passed as UNREAD receives {path + "/": reason} for each directory that could not be listed,
    and for each link to a directory. The .git entry names a failed or empty Git inventory.
    """
    # As in scan_gate, a local marker selects Git, including a linked worktree.
    if os.path.lexists(os.path.join(root, ".git")):
        try:
            out = subprocess.run(["git", "ls-files", "-z"], cwd=root,
                                 capture_output=True, timeout=60)
            if out.returncode:
                reason = f"git ls-files failed (exit {out.returncode})"
            else:
                # Decode paths without newline translation and preserve non-UTF-8 names.
                tracked = [f for f in os.fsdecode(out.stdout).split("\0") if f]
                if tracked:
                    return tracked
                reason = "git ls-files returned an empty index"
        except subprocess.TimeoutExpired:
            reason = "git ls-files timed out"
        except OSError as err:
            reason = f"git ls-files could not run: {display_value(_why(err))}"
        if unread is not None:
            unread[".git"] = reason
    found = []

    def not_listed(err):
        if unread is not None:
            unread[os.path.join(os.path.relpath(err.filename, root), "")] = _why(err)

    for dirpath, dirnames, filenames in os.walk(root, onerror=not_listed):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for fn in filenames:
            found.append(os.path.relpath(os.path.join(dirpath, fn), root))
        for name in dirnames + filenames if unread is not None else ():
            rel = os.path.relpath(os.path.join(dirpath, name), root)
            why = _behind_link(os.path.join(dirpath, name))
            if why and (name in dirnames or not _is_prose(rel)):      # scan() opens prose and names it
                unread[os.path.join(rel, "")] = why
    return sorted(found)


def _behind_link(path):
    """Why a directory behind the link PATH was not read, or None: no link, or none that leads to one."""
    if not os.path.islink(path):
        return None
    try:
        return "a link to a directory is not followed" if stat.S_ISDIR(os.stat(path).st_mode) else None
    except OSError as err:              # a target that is not there is no directory; of any other, nobody knows
        return None if err.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP) else _why(err)


def _open_regular(path):
    """The allow-list or a prose file, open for reading, or None when there is no regular file of that name.

    Opened without waiting for a writer, and the type is asked of the descriptor: a named pipe put
    there after a test of the name would block a plain open for good. Like `_open_untrusted_text` in
    `_tools/scan_gate.py`, except that a file which is there and cannot be opened raises. To call the
    list absent would report every file it exempts as a violation.
    """
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0))
    except OSError as err:
        if err.errno in (errno.ENOENT, errno.ENOTDIR, errno.ENXIO):     # ENXIO: a socket
            return None
        raise
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            _close_quietly(fd)
            return None
        return os.fdopen(fd, "r", encoding="utf-8")
    except BaseException:
        _close_quietly(fd)
        raise


LEADS_OUT = "it leads to a file outside the tree"
LEADS_INTO_GIT = "it leads to a file in .git, which is not published"


def _not_published(root, rel):
    """Why the file that REL, a name below ROOT, leads to is none of the tree, or None."""
    top, real = os.path.join(os.path.realpath(root), ""), os.path.realpath(os.path.join(root, rel))
    if not real.startswith(top):
        return LEADS_OUT
    return LEADS_INTO_GIT if ".git" in real[len(top):].split(os.sep) else None


def _close_quietly(fd):
    try:
        os.close(fd)
    except OSError:
        pass


def _allowed(root):
    """({path: reason}, [(line number, what is missing)]).

    A declaration without a reason is not a declaration, so it is in the second list only.
    """
    out, unfinished = {}, []
    fh = _open_regular(os.path.join(root, ALLOW))
    if fh is None:
        return out, unfinished
    with fh:
        why = _not_published(root, ALLOW)
        if why:
            raise OSError(errno.ELOOP, why)
        for number, raw in enumerate(fh, 1):
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            rel, _, reason = line.partition("\t")
            if rel.strip() and reason.strip():
                out[rel.strip()] = reason.strip()
            elif "\t" in raw and "\t" not in raw.lstrip():      # no text before any tab
                unfinished.append((number, "no path before the tab"))
            else:
                unfinished.append((number, "no reason: a tab and the reason must follow the path"))
    return out, unfinished


def _unfinished_lines(unfinished):
    return [f"   UNFINISHED EXEMPTION  {ALLOW} line {number} exempts nothing — {missing}"
            for number, missing in unfinished]


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def in_line(value):
    """Keep a field on its report line and escape commands for CI logs."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value.replace("\r", "\\r").replace("\n", "\\n"))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass                                              # there is no stderr to write to


def _unread_lines(unread):
    return [f"   NOT READ  {display_value(p)}: {why}" for p, why in sorted(unread.items())]


def _why(err):
    """Why a file could not be read, in a few words."""
    if isinstance(err, UnicodeError):
        return "it is not valid UTF-8"
    return err.strerror or type(err).__name__


def scan(root=ROOT, unread=None, *, files=None):
    """{path: [(lineno, text)]} for every tracked text file.

    A dict passed as UNREAD receives {path: reason} for each file that could not be read, and for each
    directory that could not be listed and each link to a directory, with a slash at its end.
    """
    unread = {} if unread is None else unread
    hits = {}
    for rel in _tracked(root, unread) if files is None else files:
        if not _is_prose(rel):
            continue
        full = os.path.join(root, rel)
        try:
            fh = _open_regular(full)
            if fh is None:
                unread[rel] = "there is no regular file of that name"
                continue
            with fh:
                why = _not_published(root, rel)
                if why:
                    unread[rel] = why
                    continue
                raw = fh.buffer.read()       # the bytes: what is not UTF-8 is replaced below
        except OSError as err:
            unread[rel] = _why(err)
            continue
        if b"\0" in raw[:8000]:              # UTF-16, or no text: its words would not be found
            unread[rel] = "it holds a NUL byte near its start"
            continue
        found = [(i, ln) for i, ln in
                 enumerate(raw.decode("utf-8", "replace").splitlines(), 1)
                 if PLURAL.search(ln)]
        if found:
            hits[rel] = found
    return hits


def check(root=ROOT):
    unread = {}
    files = [f for f in _tracked(root, unread) if _is_prose(f)]
    if not files:
        try:
            also = _unfinished_lines(_allowed(root)[1])
        except (OSError, UnicodeError) as err:
            also = [f"   {ALLOW} could not be read: {_why(err)}"]
        return 2, ["UNMEASURED: no text files were scanned, so a clean result would "
                   "mean nothing"] + _unread_lines(unread) + also

    try:
        allow, unfinished = _allowed(root)
    except (OSError, UnicodeError) as err:
        scan(root, unread, files=files)  # without the list no hit can be judged
        return 2, [f"UNMEASURED: {ALLOW} could not be read: {_why(err)}"] + _unread_lines(unread)
    hits = scan(root, unread, files=files)
    scanned = [f for f in files if f not in unread]
    offenders = {p: v for p, v in hits.items() if p not in allow}
    unlisted = tuple(p for p in unread if p.endswith("/"))
    stale = [p for p in allow if p not in hits and p not in unread and not p.startswith(unlisted)]

    lines = [f"   scanned {len(scanned)} text file(s) · {len(allow)} declared exemption(s)"]
    total = sum(len(v) for v in offenders.values())
    for p, v in sorted(offenders.items()):
        lines.append(f"   PLURAL  {display_value(p)}")
        for no, txt in v[:6]:
            shown = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", txt.strip()[:96])       # as in display_value
            lines.append(f"             {no}: {shown}")
        if len(v) > 6:
            lines.append(f"             ... and {len(v) - 6} more")
    for p in sorted(stale):
        lines.append(f"   STALE EXEMPTION  {display_value(p)} no longer contains any — drop its line "
                     f"from {ALLOW}")
    lines += _unread_lines(unread)
    lines += _unfinished_lines(unfinished)

    if ".git" in unread:
        return 2, ["UNMEASURED: Git did not supply the file list"] + lines
    if offenders or stale:
        head = []
        if offenders:
            head.append(f"{total} plural-voice line(s) in {len(offenders)} file(s)")
        if stale:
            head.append(f"{len(stale)} exemption(s) no longer needed")
        return 1, ["; ".join(head)] + lines
    if unread:
        what = [f"{n} {name}" for n, name in ((len(unread) - len(unlisted), "prose file(s)"),
                                              (len(unlisted), "folder(s)")) if n]
        return 2, [f"UNMEASURED: {' and '.join(what)} could not be read"] + lines
    return 0, ["the published prose is first-person singular"] + lines


def _selftest():
    import tempfile
    import pathlib
    failures = []

    def case(name, ok):
        print(f"   {'ok  ' if ok else 'FAIL'}  {name}")
        if not ok:
            failures.append(name)

    with tempfile.TemporaryDirectory() as td:
        os.makedirs(os.path.join(td, "guard"))
        os.makedirs(os.path.join(td, "skills", "example"))
        # An in-scope front-facing document. The first version of this fixture used a
        # name that is NOT front-facing, so after the scope narrowed it scanned nothing
        # and every case failed at once — which is the vacuity trap this guard warns
        # about, caught in its own selftest.
        doc = pathlib.Path(td) / "README.md"
        adopted = pathlib.Path(td) / "skills" / "example" / "SKILL.md"
        allow = pathlib.Path(td) / ALLOW

        doc.write_text("This is the record. It states what was measured.\n")
        case("singular prose passes (green)", check(td)[0] == 0)

        doc.write_text("Between the answer and the power, nothing plural is used.\n")
        case("plural INSIDE words is not a hit (between/answer/power)", check(td)[0] == 0)

        doc.write_text("We measured it, and our result stands.\n")
        case("plural prose goes red", check(td)[0] == 1)

        # README.md line 61: a skill NAMED `should-we`, linked by name. A hyphen-joined
        # compound is a name, not the pronoun, and neither is a path containing one.
        doc.write_text("The [should-we](skills/should-we/SKILL.md) check, and `we-first`.\n")
        case("a hyphen-joined compound (should-we, we-first) is not a hit", check(td)[0] == 0)

        doc.write_text("The should-we check is one we ship.\n")
        case("the bare pronoun beside a compound still goes red", check(td)[0] == 1)

        allow.write_text("README.md\tthe scanner's own fixtures live here\n")
        case("a declared exemption with a reason is honoured", check(td)[0] == 0)

        allow.write_text("README.md\n")          # no reason
        case("an exemption without a reason does not count", check(td)[0] == 1)

        allow.write_text("README.md\tstill needed\nGONE.md\tnothing here any more\n")
        case("an exemption for a file with no hits is reported stale",
             check(td)[0] == 1)

        doc.write_text("Plain singular prose again.\n")
        allow.write_text("README.md\tno longer contains any\n")
        case("an exemption that outlived its need goes red", check(td)[0] == 1)

        os.remove(str(allow))
        case("with no allow-list at all, plural still goes red",
             (doc.write_text("Our result.\n"), check(td)[0])[1] == 1)

        # The scope rule itself, pinned: material written to be adopted into another
        # fleet speaks in that fleet's voice and is not corrected here.
        doc.write_text("Singular prose.\n")
        adopted.write_text("We run this loop, and our gate refuses on red.\n")
        case("plural in adopted material (skills/) is NOT enforced", check(td)[0] == 0)

        doc.write_text("We measured it.\n")
        case("plural in a front-facing README still goes red", check(td)[0] == 1)

        # The other half of the scope rule: a root-level document is front-facing
        # whatever it is called, so a name that is not README may not buy an exemption.
        doc.write_text("Singular prose.\n")
        addendum = pathlib.Path(td) / "ADDENDUM.md"
        addendum.write_text("We run this loop, and our stack depends on it.\n")
        case("plural in a root-level document that is not a README goes red",
             check(td)[0] == 1)

    if failures:
        print(f"SELFTEST FAILED ({len(failures)}): " + ", ".join(failures))
        return 1
    print("voice_check selftest: plural prose goes red, plural inside words does not, "
          "and an exemption must carry a reason and must still be needed")
    return 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))  # python3 -I leaves it out
    from verdict_file import claim, state
    verdict = claim()
    if "--selftest" in sys.argv:
        raise SystemExit(state(verdict, _selftest()))
    code, report = check()
    print("voice — " + report[0])
    for ln in report[1:]:
        print(ln)
    raise SystemExit(state(verdict, code))
