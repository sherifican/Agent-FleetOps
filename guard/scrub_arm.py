#!/usr/bin/env python3
"""scrub_arm.py — no private material in public-bound bytes.

TWO PATTERN CLASSES, checked on every run:
  private-material : bytes that identify a private environment — private address ranges, home
                     paths that name a real account.
  quoted-speech    : a quoted person. A rule name can be generalized; a quoted person cannot —
                     removal is the only fix, so this arm's job is to catch it BEFORE publish.

TWO PROFILES (both documented here; pick with --profile or SCRUB_PROFILE; --profile goes first, an empty
SCRUB_PROFILE is as if it were not set, and any other name is refused, exit 2, wherever it stands):
  adopter    (default) — the SHIPPED generic baseline only. A fresh clone runs this with no
               extra material, and a clean result is meaningful for the baseline's classes.
  maintainer — baseline PLUS a private overlay: the phrases, names and quoted speech that must
               never appear in public bytes. The overlay lives OUTSIDE the repo (--overlay or
               SCRUB_OVERLAY). Under this profile an ABSENT overlay is CANNOT_CHECK, exit 2 —
               never a pass. If it defaulted to green, every fresh clone would read clean:
               the silent-clear problem inside its own fix.

OVERLAY FORMAT: one Python regex per line, matched case-insensitively per line of text;
  `#` starts a comment; prefix a line with `quoted-speech:` to file it under that class
  (default class is private-material). THREE WAYS AN OVERLAY IS REFUSED (2, never a quiet pass),
  because each of them prints a green for a check that did not run:
    - supplied under a profile other than maintainer — the rules would be silently dropped while
      the caller believes their private patterns ran;
    - compiling to ZERO rules (empty, or only comments) — the file EXISTING is not the check
      RUNNING, and the banner would still say profile=maintainer;
    - resolving inside the scanned tree, or tracked by git — a denylist in the corpus publishes
      the very strings it exists to keep out. A literal one at least flags itself; one written in
      regex syntax does not match its own line, so nothing would ever say so.
  A row that is no valid regex is refused too (2). The answer gives the number of the row and the reason,
  never the pattern: the file is a private list.

CORPUS: the INDEX under --root (`git ls-files -s`) supplies the file SET — names and bytes alike
  come from what git will publish, so a value staged for commit cannot hide behind a worktree file
  that was edited afterwards. The index is where the corpus comes from, not what the rules are
  matched against: the rules are matched against the file's BYTES only. Of the five surfaces:
  contents: covered.
  filenames and paths: covered by the name arm, as a separate case from contents: the path is
  matched against the same rules as the bytes and reported under its own surface.
  binaries: covered, as the printable ASCII runs inside genuinely binary bytes.
  compressed payloads: NOT covered (bytes are read as stored).
  git history: NOT covered (one tree is scanned, so a value removed in a later commit is still
  published by the earlier one).
  This list is written down because a scanner that does not say which of the five it reads gets
  read as covering all five.
  A symlink is scanned as the path it STORES, not as the file it points at. Outside a
  git tree it walks the directory instead and says so. There a directory that cannot be listed, and
  a link to a directory, which is not followed, is named: what lies in it was not read. The status is
  then 2, and a finding elsewhere keeps 1. A file that cannot be read gives 2 with or without a
  finding. An index holds a link and nothing below it, so with one there is nothing to name. Bytes
  that fail to decode are still scanned (UTF-16 in both byte orders, then latin-1): a decode
  failure is a fact about the decoder, never evidence the bytes are clean. Only the committed
  plant is exempt, BY NAME.

ENCODED SPELLINGS: each line and each path is matched as written, and again after every decoder in
  each of two passes. A pass undoes JSON string escapes (all the short ones, and u plus four hex
  digits), then percent encoding, then an IPv4 address written with dashes in a host name. The
  dashes are read before the percent step as well, because that step can glue a letter to the
  address. The two passes are run again with the escapes for newline, return, tab, backspace and
  form feed left alone, because in a Windows path the same characters are a separator and a letter;
  and again as this scanner first ran them, because an overlay rule may be written for the text
  that gave. A finding still names the original line and prints it as written, never the decoded
  text; only the bracket of `##[` and `##vso[` is printed as `\x5b`, because a CI log reads them as the start of a command. Overlay rules read the same decoded text.
  Byte order marks in front of a line or a path do not keep the `^` of a rule from matching behind them.
  What this does NOT read:
    - what two passes leave encoded. One pass undoes a JSON layer and the percent layer inside it,
      so mixed layers can go deeper than two, but three layers of percent encoding are not read;
    - any other encoding (base64, HTML entities, x plus two hex digits, + for a space);
    - a dashed address with nothing to show it is a host. 10-12-14-30 is also a date and a time, so
      a quad starting with 10 counts only right after ip-, host-, node- or dhcp-, or at the end of
      a label in a name that ends in .internal, .local, .lan, .arpa, .com, .net or .io, with any
      number of labels (up to 63 characters each) between them. 192-168-x-x and 172-16-x-x to
      172-31-x-x count anywhere. An octet with a leading zero, or a fifth number, rules it out.

SELF-TEST (--selftest): runs the baseline over the committed plant fixture — teeth and breadth in
  one pass. A plant line reads `PLANT: [class/rule] text`, and the rule it names must flag it: a
  line only some other rule flags fails, and so does a missing or unknown tag. Every baseline rule
  needs at least one plant, no rule may flag a CLEAN: control line, and a line that is neither a
  plant, a control, a # comment nor blank fails. The plant is a standing negative control, not a
  one-time demo.

Exit codes (this subsystem's convention): 0 clean · 1 flagged · 2 CANNOT_CHECK / unmeasured.
"""
import argparse
import errno
import os
import re
import stat
import subprocess
import sys
import traceback
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
PLANT = os.path.join(HERE, "tests", "fixtures", "scrub_plant.txt")
# EXEMPTIONS ARE FILES, NAMED ONE BY ONE — never a directory prefix. A prefix is a hidey-hole:
# every future file under it inherits the exemption silently, so a private address planted in any
# other fixture would be invisible. Only the committed plant, which exists to be caught by
# --selftest, is excused, and it is excused by NAME.
SKIP_FILES = ("guard/tests/fixtures/scrub_plant.txt",)

# ── the shipped generic baseline ────────────────────────────────────────────────────────────
# (class, rule, regex) — case-insensitive, applied per line. Home paths allow the neutral
# placeholder names documentation legitimately uses; anything else after /home/ (or /Users/,
# or the Windows profile dir) reads as a real account.
_NEUTRAL = r"(?!user\b|<user>|username\b|example\b)"
# The reflexive words and the opening quote are assembled from PIECES so that no source line
# here spells out the thing its own rule looks for. This is an exemption BY CONSTRUCTION, not a
# carve-out: no file and no directory is excused from the scan, and a real self-attributed quote
# written anywhere in this file — including this one — is still caught. (Unit-gated.)
_REFLEXIVE = r"\b(?:him|her)" + r"self\b"
_QUOTE_OPEN = "[" + chr(34) + chr(0x201c) + "]"
BASELINE = [
    ("private-material", "private-address-range",
     r"\b(?:10\.\d{1,3}\.\d{1,3}\.\d{1,3}"
     r"|172\.(?:1[6-9]|2\d|3[01])\.\d{1,3}\.\d{1,3}"
     r"|192\.168\.\d{1,3}\.\d{1,3})\b"),
    ("private-material", "home-path",
     r"(?:/home/|/Users/|C:\\Users\\)" + _NEUTRAL + r"[A-Za-z0-9_.-]+"),
    # The tilde shorthand for the same thing: a tilde immediately followed by an account name
    # names a real account, so it belongs to this class. The account-LESS home anchors (a bare
    # tilde-slash, or the home environment variable) name nobody, and a corpus-wide rule for
    # them measures 151 tracked lines in this repo — documentation legitimately writes adopter
    # config paths that way — so the baseline does not claim them. What ships those anchors as
    # somebody's actual LAYOUT is a fallback default in code, and that is gated structurally by
    # guard/tests/test_shipped_defaults.py, which can fire, rather than by a regex that cannot.
    ("private-material", "home-path-tilde",
     r"(?<![\w.~-])~" + _NEUTRAL + r"[A-Za-z][A-Za-z0-9_.-]{2,}/"),
    ("quoted-speech", "person-attribution",
     r"\b(?:(?:the owner|he|she)\s+(?:said|says|told|asked|wrote|picked|named|put it)"
     r"|the user\s+(?:said|told|asked|wrote|picked|named))\b[^\n]{0,40}[\"\u201c]"),
    ("quoted-speech", "self-reference-attribution",
     _REFLEXIVE + r"[^\"\n]{0,30}" + _QUOTE_OPEN),
]


def _compile(rules):
    return [(cls, name, re.compile(rx, re.IGNORECASE)) for cls, name, rx in rules]


# ── encoded spellings ───────────────────────────────────────────────────────────────────────
_DECODE_PASSES = 2
_JSON_ESCAPE = re.compile(r'\\(?:u([0-9a-fA-F]{4})|(["\\/bfnrt]))')
_JSON_ESCAPE_NOT_CONTROL = re.compile(r'\\(?:u([0-9a-fA-F]{4})|(["\\/]))')
_JSON_CONTROL = {"b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t"}
_OCTET = r"(?:25[0-5]|2[0-4]\d|1\d\d|[1-9]?\d)"
_DASHED_QUAD = re.compile(
    r"(?:(?<![a-z])(?P<host>(?:ip|host|node|dhcp)-)|(?<!\d)(?<!\d-))"
    r"(?P<quad>" + _OCTET + (r"-" + _OCTET) * 3 + r")(?!-?\d)", re.IGNORECASE)
_PRIVATE_QUAD = re.compile(r"192-168-|172-(?:1[6-9]|2\d|3[01])-")
# The rest of a host name: up to a listed ending if it has one, else as far as its labels go.
_LABELS = r"(?:\.[a-z0-9_-]{1,63})*"
_NAME_REST = re.compile(
    _LABELS + r"(?P<ending>\.(?:internal|local|lan|arpa|com|net|io))(?![\w-]|\.\w)|" + _LABELS,
    re.IGNORECASE)
# The first version of two decoders, kept as they were: an escaped quote, backspace or form feed
# stays escaped, and a host name has at most eight labels before its ending and no underscore.
# Overlay rules may be written for the text these give, so do not bring them up to date.
_FIRST_JSON_ESCAPE = re.compile(r"\\(?:u([0-9a-fA-F]{4})|([\\/nrt]))")
_FIRST_QUAD = _OCTET + (r"-" + _OCTET) * 3 + r"(?!-?\d)"
_FIRST_DASHED_ADDRESS = re.compile(
    r"(?:(?<![a-z])(?P<host>(?:ip|host|node|dhcp)-)"
    r"|(?<!\d)(?<!\d-)(?=192-168-|172-(?:1[6-9]|2\d|3[01])-"
    r"|" + _FIRST_QUAD + r"(?:\.[a-z0-9-]{1,63}){0,8}"
    r"\.(?:internal|local|lan|arpa|com|net|io)(?![\w-]|\.\w)))"
    r"(?P<quad>" + _FIRST_QUAD + r")", re.IGNORECASE)


# Byte order marks before a text, as UTF-8 or UTF-16 gives them, or as latin-1 does. Never a run of both: behind a
# real mark the three characters are text.
_MARKS = re.compile("\ufeff+|(?:\u00ef\u00bb\u00bf)+")


def _unescape(m):
    return chr(int(m[1], 16)) if m[1] else _JSON_CONTROL.get(m[2], m[2])


def _undash(text):
    """Dots for dashes in each quad that something marks as an address: see ENCODED SPELLINGS."""
    # Each stretch of labels is read once and its answer kept for the later quads inside it, so a
    # long line of dashed labels costs time in proportion to its length.
    read_to, is_host = 0, False

    def dotted(m):
        nonlocal read_to, is_host
        if not m["host"] and not _PRIVATE_QUAD.match(m["quad"]):
            if not text.startswith(".", m.end()):
                return m[0]
            if m.end() >= read_to:
                rest = _NAME_REST.match(text, m.end())
                read_to, is_host = rest.end(), bool(rest["ending"])
            if not is_host:
                return m[0]
        return (m["host"] or "") + m["quad"].replace("-", ".")

    return _DASHED_QUAD.sub(dotted, text)


def _first_undash(text):
    return _FIRST_DASHED_ADDRESS.sub(
        lambda m: (m["host"] or "") + m["quad"].replace("-", "."), text)


def _readings(text):
    """The text as written, then what each decoder made of it.

    Every result is kept, not only the last of a pass: a value one decoder uncovers may not
    survive the next. A reading that begins with byte order marks is given without them as well: a
    `^` in an overlay rule would not match behind one.
    """
    out = [text]
    for escape, undash in ((_JSON_ESCAPE_NOT_CONTROL, _undash), (_JSON_ESCAPE, _undash),
                           (_FIRST_JSON_ESCAPE, _first_undash)):
        if escape is _JSON_ESCAPE and not any("\\" in r for r in out):
            continue                    # no escape anywhere, so this round would repeat the last
        decoded = text
        for _ in range(_DECODE_PASSES):
            unescaped = escape.sub(_unescape, decoded)
            unquoted = urllib.parse.unquote(unescaped)
            before, decoded = decoded, undash(unquoted)
            if decoded == before:
                break                   # nothing to decode, so the next pass would repeat this one
            dashes_first = undash(unescaped) if unquoted != unescaped else decoded
            for reading in (unescaped, dashes_first, unquoted, decoded):
                if reading not in out:
                    out.append(reading)
    return out + [_MARKS.sub("", r, count=1) for r in out if _MARKS.match(r)]


def _flags(cre, readings):
    return any(cre.search(r) for r in readings)


def overlay_placement(overlay, root):
    """Why this overlay may not be used where it sits. Empty string = it is acceptably outside.

    The prose has said "the overlay lives OUTSIDE the repo" since the arm was written, and the
    only check was that the path existed. Prose is not a mechanism.
    """
    ov, rt = os.path.realpath(overlay), os.path.realpath(root)
    if ov == rt or ov.startswith(rt + os.sep):
        return "it resolves inside the scanned tree (--root %s)" % display_value(rt)
    p = subprocess.run(["git", "-C", os.path.dirname(ov) or ".", "ls-files", "--error-unmatch",
                        "--", ov], capture_output=True)
    if p.returncode == 0:
        return "git tracks it, so publishing that repo publishes the denylist"
    return ""


def _why(err):
    """Why a file could not be read. The text of a decoding error is not used: it quotes a byte of the file."""
    if isinstance(err, UnicodeDecodeError):
        return "it is not valid UTF-8 (byte offset %d)" % err.start
    if isinstance(err, ValueError):              # from _pattern_fault
        return str(err)
    return err.strerror or type(err).__name__


# What Python says of a pattern, without the piece of the pattern that some of these messages quote behind it. A
# message that is not listed is not printed.
_PATTERN_FAULTS = (
    "unterminated character set", "missing ), unterminated", "unbalanced parenthesis", "nothing to repeat",
    "multiple repeat", "min repeat greater than max repeat", "the repetition number is too large",
    "bad character range", "bad escape", "incomplete escape", "octal escape value", "undefined character name",
    "invalid group reference", "cannot refer to an open group", "cannot refer to group defined in the same lookbehind",
    "bad group number", "too many groups",
    "unknown group name", "missing group name", "bad character in group name", "redefinition of group name",
    "conditional backref with more than two branches", "unknown extension", "unexpected end of pattern",
    "missing -, : or )", "missing :", "missing <", "missing >", "missing {", "missing flag", "unknown flag", "bad inline flags",
    "global flags not at the start of the expression", "ASCII and UNICODE flags are incompatible",
    "look-behind requires fixed-width pattern", "looks too much behind", "maximum recursion depth exceeded",
    "Exceeds the limit (")          # of digits in a number. The limit stands behind it, and it can be set


def _pattern_fault(pattern):
    """Why PATTERN is no valid regex, or "". Nothing of it is quoted: an overlay is a private list."""
    try:
        re.compile(pattern, re.IGNORECASE)
        return ""
    except (re.error, ValueError, OverflowError, RecursionError) as err:
        said = next((": " + fault for fault in _PATTERN_FAULTS if str(err).startswith(fault)), "")
        said = said.replace("limit (", "limit of digits in a number")
        pos = getattr(err, "pos", None)
        return "is not a valid pattern" + said + ("" if pos is None else " (character %d of the pattern)" % (pos + 1))


def load_overlay(path):
    """One regex per line; # comments; optional `quoted-speech:` class prefix.

    Byte order marks at the start of a line are no part of it: left on, the rule matched nothing, and the tree
    was clean. A mark inside a line, after its first character, stays."""
    rules = []
    with open(path, encoding="utf-8") as fh:
        # Read whole: line by line, a decoding error would give its place within a piece of the file.
        for i, raw in enumerate(fh.read().split("\n"), 1):
            line = raw.lstrip("\ufeff").strip()
            if not line or line.startswith("#"):
                continue
            cls = "private-material"
            if line.startswith("quoted-speech:"):
                cls, line = "quoted-speech", line[len("quoted-speech:"):].strip()
            elif line.startswith("private-material:"):
                line = line[len("private-material:"):].strip()
            fault = _pattern_fault(line)
            if fault:
                raise ValueError("row %d %s" % (i, fault))
            rules.append((cls, "overlay:%d" % i, line))
    return rules


def _behind_link(path):
    """Why a directory behind the link PATH was not read, or None: no link, or none that leads to one."""
    if not os.path.islink(path):
        return None
    try:
        return "a link to a directory is not followed" if stat.S_ISDIR(os.stat(path).st_mode) else None
    except OSError as err:              # a target that is not there is no directory; of any other, nobody knows
        return None if err.errno in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP) else err.strerror or type(err).__name__


def corpus(root, unlisted=None):
    """The entries git will publish: (rel, git-mode, blob-id) from the INDEX.

    The names and the BYTES must come from the same place. Reading names from the index and
    bytes from the worktree lets a value that is staged for commit ship while the scan reads a
    file that was overwritten afterwards — the scan would be about a version nobody publishes.

    Without an index the directories are walked. A dict passed as UNLISTED then receives
    {path + "/": reason} for each directory that could not be listed, and for each link to one.
    """
    p = subprocess.run(["git", "-C", root, "ls-files", "-s", "-z"],
                       capture_output=True)
    if p.returncode == 0 and p.stdout.strip():
        entries = []
        # Not text=True: it makes a line feed of a carriage return, and fails on a name that is not UTF-8.
        for rec in os.fsdecode(p.stdout).split("\0"):
            if not rec:
                continue
            meta, _, rel = rec.partition("\t")
            bits = meta.split()
            if len(bits) < 3:
                continue
            entries.append((rel.replace(os.sep, "/"), bits[0], bits[1]))
        return sorted(entries), "index entries (git ls-files -s — the bytes git will publish)"

    entries = []
    unlisted = {} if unlisted is None else unlisted

    def not_listed(err):
        unlisted[os.path.relpath(err.filename, root).replace(os.sep, "/") + "/"] = err.strerror or type(err).__name__

    for dirpath, dirnames, filenames in os.walk(root, onerror=not_listed):
        dirnames[:] = [d for d in dirnames if d != ".git"]
        for f in filenames + [d for d in dirnames if os.path.islink(os.path.join(dirpath, d))]:
            full = os.path.join(dirpath, f)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            entries.append((rel, "120000" if os.path.islink(full) else "100644", None))
            why = _behind_link(full)
            if why:
                unlisted[rel + "/"] = why
    return sorted(entries), "directory walk (not a git tree — untracked bytes are scanned too)"


def _blob_bytes(root, blob_ids):
    """Read every blob in one `git cat-file --batch` pass. Missing ids simply do not come back;
    the caller reports those as unreadable rather than counting them clean."""
    ids = sorted({b for b in blob_ids if b})
    if not ids:
        return {}
    p = subprocess.run(["git", "-C", root, "cat-file", "--batch"],
                       input=("\n".join(ids) + "\n").encode(), capture_output=True)
    out, got, i = p.stdout, {}, 0
    while i < len(out):
        nl = out.find(b"\n", i)
        if nl < 0:
            break
        head = out[i:nl].decode("utf-8", "replace").split()
        if len(head) != 3 or head[1] != "blob":
            break                     # missing / not a blob: leave it absent, never assume empty
        size = int(head[2])
        got[head[0]] = out[nl + 1:nl + 1 + size]
        i = nl + 1 + size + 1
    return got


# Bytes a human would call text: printable ASCII, the usual whitespace, and the printable
# half of the 8-bit range (so latin-1 prose reads as text, not as noise).
_TEXTY = frozenset(bytes(range(0x20, 0x7F)) + b"\t\n\r\f\v" + bytes(range(0xA0, 0x100)))
_RUNS = re.compile(rb"[\x20-\x7e]{8,}")


def _is_binary(data):
    if b"\0" in data:
        return True
    head = data[:8000]
    return bool(head) and sum(1 for b in head if b not in _TEXTY) * 10 > len(head)


def _views(data):
    """Every reading of these bytes that could carry a private string.

    A file is NEVER dropped for failing to decode. A decoder saying no is a fact about the
    decoder, not evidence that the bytes are clean: latin-1 and UTF-16 files carrying ASCII-
    compatible addresses used to be skipped and the run still returned 0.

      * valid UTF-8            -> read as UTF-8
      * NULs present           -> additionally read as UTF-16, both byte orders (that is how a
                                  BOM-less wide-encoded address becomes visible)
      * 8-bit text             -> read as latin-1, which cannot fail
      * genuinely binary bytes -> the printable ASCII RUNS inside them, like `strings`. Reading
                                  compressed bytes as latin-1 instead invents matches out of
                                  noise; runs keep any embedded text visible without that.
    """
    views = []
    try:
        views.append(data.decode("utf-8"))
    except UnicodeDecodeError:
        pass
    if b"\0" in data:
        for codec in ("utf-16-le", "utf-16-be"):
            views.append(data.decode(codec, "replace"))
    if _is_binary(data):
        views.append(b"\n".join(_RUNS.findall(data)).decode("ascii", "replace"))
    else:
        fallback = data.decode("latin-1")
        if fallback not in views:
            views.append(fallback)
    return views


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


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


def scan(root, rules, unlisted=None):
    entries, mode = corpus(root, unlisted)
    compiled = _compile(rules)
    blobs = _blob_bytes(root, [b for _, _, b in entries])
    found, unreadable = {}, []
    scanned = exempt = 0
    for rel, gitmode, blob in entries:
        if rel in SKIP_FILES:
            exempt += 1
            continue
        if gitmode == "160000":       # a submodule pointer: a commit id, no bytes of ours
            continue
        if blob is not None:
            if blob not in blobs:
                unreadable.append((rel, "blob %s could not be read from the object store" % blob[:12]))
                continue
            data = blobs[blob]
        else:
            path = os.path.join(root, rel)
            try:
                # A symlink's public bytes are the PATH IT STORES — following it scans some other
                # file's content and never looks at the link text itself.
                data = (os.readlink(path).encode("utf-8", "surrogateescape")
                        if os.path.islink(path) else open(path, "rb").read())
            except OSError as e:
                unreadable.append((rel, str(e)))
                continue
        scanned += 1
        # THE NAME ARM. A path is published bytes too, and it is the one surface no decoder can
        # reach: a file named after a private host leaks that name whatever its contents say.
        # Line 0 means "the path, not a line in it"; the surface field keeps the two findings
        # distinguishable in the report instead of collapsing them into one.
        readings = _readings(rel)
        for cls, name, cre in compiled:
            if _flags(cre, readings):
                found.setdefault((rel, 0, cls, name, "name"), rel[:120])
        for text in _views(data):
            for n, line in enumerate(text.splitlines(), 1):
                readings = _readings(line)
                for cls, name, cre in compiled:
                    if _flags(cre, readings):
                        found.setdefault((rel, n, cls, name, "content"), line.strip()[:120])
    hits = [(rel, n, cls, name, surface, frag)
            for (rel, n, cls, name, surface), frag in sorted(found.items())]
    return hits, scanned, exempt, unreadable, mode


def selftest(plant_path):
    try:
        with open(plant_path, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
    except (OSError, UnicodeDecodeError) as e:
        print("SELFTEST CANNOT RUN — plant fixture %s unreadable: %s"
              % (display_value(plant_path), _why(e)))
        return 2
    plants = [l for l in lines if l.startswith("PLANT:")]
    cleans = [l for l in lines if l.startswith("CLEAN:")]
    if not plants or not cleans:
        print("SELFTEST RED — the plant must carry PLANT: lines and CLEAN: control lines")
        return 1
    failures = 0
    rules = {"%s/%s" % (cls, name): cre for cls, name, cre in _compile(BASELINE)}
    caught = dict.fromkeys(rules, 0)
    for n, l in enumerate(lines, 1):
        if not l.strip() or l.startswith(("#", "CLEAN:")):
            continue
        # The tag is cut off before matching, so a rule can only be satisfied by the text.
        m = re.match(r"PLANT: \[([^\]]*)\] (.*)", l)
        if not m or m[1] not in rules:
            print("  FAIL  plant line %d is not `PLANT: [class/rule] text` with a baseline rule: %s"
                  % (n, no_command(l[:80])))
            failures += 1
        elif not _flags(rules[m[1]], _readings(m[2])):
            print("  FAIL  [%s] did not flag its own plant, line %d: %s" % (m[1], n, no_command(l[:80])))
            failures += 1
        else:
            caught[m[1]] += 1
    for tag, count in caught.items():
        if count:
            print("  ok    [%s] flags its plant (%d line(s))" % (tag, count))
        else:
            print("  FAIL  [%s] caught no PLANT line — this rule has no teeth" % tag)
            failures += 1
    for l in cleans:
        readings = _readings(l)
        wrong = [tag for tag, cre in rules.items() if _flags(cre, readings)]
        if wrong:
            print("  FAIL  clean control flagged by %s — too wide: %s" % (wrong, no_command(l[:80])))
            failures += 1
    failures += _selftest_name_arm()
    if failures:
        print("SELFTEST RED — %d failure(s); a scrub pass from this arm proves nothing" % failures)
        return 1
    print("scrub selftest: every plant line is flagged by the rule it names, the name arm flags a planted PATH, "
          "and the clean controls stay clean")
    return 0


def _selftest_name_arm():
    """The name arm gets its own teeth, driven through scan() rather than through the regexes.

    A rule matching a string in memory says nothing about whether scan() ever shows it the path;
    that is the arm the whole item exists to add, so the check runs the real function over a
    throwaway tree. The planted address is built by concatenation so this file's own bytes stay
    clean under its own scan.
    """
    import tempfile
    planted = "10." + "20.30.40"
    with tempfile.TemporaryDirectory() as d:
        dirty = "notes-%s.md" % planted
        with open(os.path.join(d, dirty), "w", encoding="utf-8") as fh:
            fh.write("nothing private in this body\n")
        with open(os.path.join(d, "clean-name.md"), "w", encoding="utf-8") as fh:
            fh.write("nothing private in this body either\n")
        hits, _scanned, _exempt, _unreadable, _mode = scan(d, BASELINE)
    named = [h for h in hits if h[0] == dirty and h[4] == "name"]
    control = [h for h in hits if h[0] == "clean-name.md"]
    failures = 0
    if named:
        print("  ok    [name-arm] flags a private value carried by a FILENAME")
    else:
        print("  FAIL  [name-arm] a private value in a filename was not flagged — the arm has no teeth")
        failures += 1
    if control:
        print("  FAIL  clean control filename flagged: %s" % (control[:1],))
        failures += 1
    return failures


def main(argv=None):
    ap = Parser(description="no private material in public-bound bytes")
    ap.add_argument("--root", default=os.path.dirname(HERE), help="tree to scan (default: repo root)")
    profiles = ("adopter", "maintainer")
    ap.add_argument("--profile", choices=profiles)
    ap.add_argument("--overlay", default=os.environ.get("SCRUB_OVERLAY"),
                    help="private pattern file OUTSIDE the repo (maintainer profile)")
    ap.add_argument("--selftest", action="store_true", help="prove the baseline rules have teeth")
    ap.add_argument("--plant", default=PLANT, help="plant fixture for --selftest")
    args = ap.parse_args(argv)
    if args.profile is None:            # argparse compares an argument with `choices`, but not a default
        args.profile = os.environ.get("SCRUB_PROFILE") or "adopter"
        if args.profile not in profiles:
            ap.error("environment variable SCRUB_PROFILE: invalid choice: %r (choose from %s)"
                     % (args.profile, ", ".join(profiles)))

    if args.selftest:
        return selftest(args.plant)

    rules = list(BASELINE)
    if args.overlay and args.profile != "maintainer":
        print(no_command("CANNOT_CHECK — an overlay was supplied but the profile is %r, and overlay rules "
                         "load only under maintainer." % args.profile))
        print("Ignoring it would print a green for the BASELINE while the caller believes their")
        print("private patterns ran — the runner defaults to adopter, so exporting the overlay")
        print("and forgetting the profile is the easy mistake. Re-run with --profile maintainer.")
        return 2
    if args.profile == "maintainer":
        if not args.overlay or not os.path.isfile(args.overlay):
            print("CANNOT_CHECK — the maintainer profile requires the private overlay "
                  "(--overlay or SCRUB_OVERLAY), and none is readable here.")
            print("An absent overlay is never a pass: green here would mean every fresh clone")
            print("reads clean — the silent-clear problem inside its own fix. exit 2.")
            return 2
        misplaced = overlay_placement(args.overlay, args.root)
        if misplaced:
            print("CANNOT_CHECK — the overlay must live OUTSIDE the scanned tree, and %s" % misplaced)
            print("A denylist inside the corpus publishes the private strings it exists to keep")
            print("out. Move it outside the tree and re-run. exit 2.")
            return 2
        try:
            overlay_rules = load_overlay(args.overlay)
        except (OSError, ValueError) as e:       # also a file that is not UTF-8
            print("CANNOT_CHECK — the overlay at %s could not be read: %s. exit 2."
                  % (display_value(args.overlay), _why(e)))
            return 2
        if not overlay_rules:
            print("CANNOT_CHECK — the overlay at %s compiles to ZERO rules (empty, or nothing but "
                  "comments)." % display_value(args.overlay))
            print("The file existing is not the check running: this would quietly degrade the")
            print("maintainer profile to the baseline while the banner still says maintainer.")
            return 2
        rules += overlay_rules

    unlisted = {}
    hits, scanned, exempt, unreadable, mode = scan(args.root, rules, unlisted)
    print("scrub arm — profile=%s · %s · %d file(s) scanned, %d exempt by name (committed plant)"
          % (display_value(args.profile), mode, scanned, exempt))
    for rel, n, cls, name, surface, frag in hits:
        # The CONTENT line keeps its exact shape: guard/tests/test_scrub_arm.py pins it, and that
        # gate is asserting the old format for a reason that A11 does not change. The name arm is
        # the new finding, so it is the one that announces its surface.
        if surface == "name":
            print("  ⛔ %s:%d [%s/%s] NAME-ARM: the PATH carries it — %s"
                  % (display_value(rel), n, cls, name, display_value(frag)))
        else:
            print("  ⛔ %s:%d [%s/%s] %s" % (display_value(rel), n, cls, name, no_command(frag)))
    for rel, err in unreadable:
        print("  ? %s: UNREADABLE — %s" % (display_value(rel), display_value(err)))
    for rel, why in sorted(unlisted.items()):
        print("  ? %s: NOT READ — %s" % (display_value(rel), why))
    if unreadable:
        print("2 UNMEASURED — %d file(s) could not be read, so the scan is not a verdict"
              % len(unreadable))
        return 2
    if hits:
        print("FLAGGED — %d hit(s). Private material may not ship; generalize a rule, REMOVE a "
              "quoted person." % len(hits))
        return 1
    if unlisted:
        print("2 UNMEASURED — what lies in %d director%s was not read, so the scan is not a verdict"
              % (len(unlisted), "y" if len(unlisted) == 1 else "ies"))
        return 2
    print("clean for the %s profile's %d rule(s) — a negative only as wide as its patterns"
          % (display_value(args.profile), len(rules)))
    return 0


if __name__ == "__main__":
    sys.excepthook = show_crash
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.path.insert(0, HERE)  # python3 -I leaves it out
    from verdict_file import claim, state
    verdict = claim()
    sys.exit(state(verdict, main()))
