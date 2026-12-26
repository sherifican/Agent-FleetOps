#!/usr/bin/env python3
"""population_arm.py — measure a candidate guard's breadth BEFORE it lands.

guard-target-correctness covers the predicate that is too NARROW. This arm covers the
mirror direction: a guard that flags everything is never turned off in code — it is
switched off socially. Its alerts get acknowledged on reflex, then batched, then ignored,
and the end state is no guard at all. A guard that never fires and a guard that always
fires are the same defect: zero information.

So the population is measured before the invariant ships:

  1. PIN the corpus — a manifest of the files the guard will police, fixed at review time
     so the denominator cannot drift under the measurement.
  2. RUN the candidate checker over every corpus file; record flagged/scanned.
  3. FAIL the guard's own review when the flagged share exceeds a configured ceiling
     (default: half the corpus).
  4. The ratio measures BREADTH only, so the review also names the labelled positives it
     checked — a guard can be narrow and still wrong. A labelled positive the checker
     does not flag fails the review too.

CHECKER CONTRACT: the candidate guard is invoked once per file with `{}` replaced by the
path. ONE exit code is the semantic flag — exit 1, FLAG_EXIT below. Exit 0 is clean.
EVERY other exit code, and a timeout, is an ERROR, not a flag.
Each run is a session of its own. When it ends, or reaches the time limit, every process still in its
group is stopped and waited for before the next file. If that fails, the file is an ERROR as well: what
still runs could change the files that follow. A process that made a session or a group of its own has
left the group, so it is neither stopped nor seen. SIGTERM, SIGHUP and SIGQUIT end this arm the same way,
with exit status 143, 129 or 131. SIGKILL cannot be caught: a checker that runs at that moment runs on.
A session of its own also means no terminal, so a checker that asks for a password on /dev/tty fails.

    Counting every nonzero as a successful flag was measured wrong in the direction that
    looks like success: a checker returning 70 only on the labelled positive — a crash on
    exactly the file it was supposed to detect — produced flagged=1 of 7, cleared the
    breadth ceiling, and cleared positive-recall. The measurement was of a checker that
    never worked. A crash, a usage error, and a timeout say nothing about the population,
    so any of them makes the whole review CANNOT CHECK; the stderr is retained per path so
    the cause is visible rather than inferred.

Exit codes: 0 review pass · 1 review FAIL (over-broad, or a labelled positive missed) ·
2 CANNOT CHECK (empty/absent corpus — a ratio over nothing proves nothing — a checker
that errored on any corpus file, a labelled positive that is not in the corpus, or an invalid
ceiling: not a finite number in [0, 1]). 2 dominates 1.
Exit 2 also covers every other input review() cannot use: an unusable checker
command (not a string, or one that cannot be split into arguments, or that splits into none);
an unusable corpus or positives input (not an exact list or tuple, or a path that is not a
string); a corpus that names one file more than once, or holds an entry whose symlink chain is too
long to resolve, or that the system refuses although its resolved path exists ("clean.txt/."), or that
is longer than the system allows; and a corpus path that cannot be passed to a process (a NUL, or a
character the file system encoding cannot encode), which is an error for that file.

ONE FILE COUNTS ONCE. The share is flagged/scanned, so a file listed again changes it: one flagged
file and one clean file listed nine times gave 0.10 and passed a ceiling of 0.4, where the share is
0.50. A repeat is refused, not dropped, because the pinned manifest is the reviewed denominator and
this arm does not rewrite it. Two entries are the same file when they reach the same file on disk,
whatever the spelling: "..", a relative path, a symlink or a hard link. Two SEPARATE files with
identical bytes are two members of the corpus and both count, because the guard will meet both. So
the arm does not notice a corpus padded with copies; choosing the files stays the reviewer's job.
A positive listed twice is not refused: the positives form no ratio, and a repeat cannot turn a
missed positive into a caught one. It is reported once per entry.

A POSITIVE IS FOUND IN THE CORPUS BY THE SAME RULE. The candidate runs on the corpus only, so a
positive has a result only when it is a corpus entry: the same text, or the same file under another
spelling, a symlink or a hard link. The corpus cannot list both names of one file, so the entry it
does list answers for the positive, and the report line shows that entry's spelling. A missing file
is the same entry when it is the same name missing from the same directory. A spelling the system
refuses for any other reason ("file.txt/../gone", "no-dir/gone"), and a name that is no path at all,
is found by equal text only, because nothing shows which file it names. Only a chain of links that is
too long for the system is followed to its end (see _file_key). A positive that is no corpus
entry was never run: it is NOT MEASURED, exit 2, not a miss. A positive
that is in the corpus and was not flagged is MISSED, exit 1. An equal copy of a corpus file is
another file.
Gates: guard/tests/test_population_arm.py, guard/tests/test_population_arm_repeated_path.py for
the repeated file, and guard/tests/test_population_arm_positives.py for finding a positive in the
corpus. Red demos: PA1 disables the breadth ceiling;
PA2 counts every nonzero exit as a flag again.
"""
import argparse
import errno
import math
import os
import re
import shlex
import signal
import subprocess
import sys
import tempfile
import time


FLAG_EXIT = 1        # the ONE exit code that means "this file is flagged"
TIMEOUT_S = 120
STDERR_LIMIT = 200   # characters of a checker's stderr shown per errored corpus file
_NAMED_ESCAPES = {"\t": "\\t", "\n": "\\n", "\r": "\\r"}


def _shown(text, limit=None, undecodable_bytes=False):
    r"""Outside text as ONE printable line.

    Text from outside the guard — a corpus or positive path, a
    ceiling's type name, the candidate checker's own stderr — reached the report unescaped. The
    stderr was stripped of "\n" only, so the very program under review could print "\r" or
    U+2028 followed by "review pass — ..." and forge a passing line: rc stayed right, but the
    reader of the report was deceived. A lone surrogate made the CLI's print() raise.

    Every character str.isprintable() rejects is SHOWN as a visible escape (\n, \x1b, \u2028,
    \U000e0001), never dropped, so the text on either side stays and the reader can see that
    something stood between. Printable text, non-ASCII included, passes through unchanged. With
    `limit`, the shown text is at most `limit` characters, cut only between escapes. When it is
    cut, the marker "… (N characters)" (N = the length of `text`) is appended AFTER it, so the
    return value can be longer than `limit` by the marker's length (measured: 220 characters for a
    limit of 200 and a 10000-character text). A value that is not an exact str is formatted with
    %s first, as the report always did.
    On the errored line, `text` is the checker's stderr WITHOUT its final line
    ending, decoded with one character per undecodable byte (surrogateescape), so N is the length
    of that: 1000 bytes of 0xff give "… (1000 characters)", not the 4000 characters of \xff shown.

    For a real checker process this now holds byte for byte. run_checker captures
    its stderr as bytes and decodes it itself, with no newline translation, so a "\r" arrives here
    as "\r" and is shown as \r. Each byte that is not valid UTF-8 arrives as ONE lone surrogate
    (surrogateescape: U+DC80-U+DCFF stands for byte 0x80-0xFF), and with undecodable_bytes=True it
    is shown as \xNN, its value. It is one piece, like every other escape, so the limit never
    splits it: text that already spelled "\xff" would be cut after its "\" (measured: a
    backslashreplace decode left a dangling "\" or "\x" at the 200-character cut). Before C5,
    text mode rewrote "\r" as "\n", and undecodable bytes crashed the review before any line was
    built, so this held only for the in-process stand-in.

    A byte and a character are never shown the same. \xNN above \x7f means a byte
    and nothing else. A non-printable CHARACTER U+0080-U+00FF is shown as \u00NN; it used to be
    \xNN, so the lone byte 0x85 and the character U+0085 both showed as \x85. Below 0x80 the byte
    and the character are the same thing, and \xNN names both. One ambiguity remains, by design:
    printable text passes through unchanged, so text that literally spells the four characters
    \xff looks the same as the byte 0xff.

    Nothing is dropped at the edges either. This function removes nothing. The
    ONE thing any report line removes from outside text is a checker stderr's final line ending
    ("\r\n", "\n" or "\r" — one of them, once, at the very end), which the errored line takes off
    with _without_final_line_ending() before calling this. It used to call .strip(), which also
    removed every other kind of whitespace at both edges: "\x1c" alone showed as nothing, and a
    no-break space or U+2028 around "X" showed only "X".
    """
    if type(text) is not str:
        text = "%s" % (text,)
    out, used = [], 0
    for ch in text:
        if ch.isprintable():
            piece = ch
        else:
            piece = _NAMED_ESCAPES.get(ch)
            if piece is None:
                c = ord(ch)
                if undecodable_bytes and 0xDC80 <= c <= 0xDCFF:
                    piece = "\\x%02x" % (c - 0xDC00)  # a BYTE that is not valid UTF-8
                elif c < 0x80:
                    piece = "\\x%02x" % c             # ASCII: the byte and the character agree
                elif c < 0x10000:
                    piece = "\\u%04x" % c             # a CHARACTER, U+0080-U+00FF included (C7)
                else:
                    piece = "\\U%08x" % c
        if limit is not None and used + len(piece) > limit:
            out.append("… (%d characters)" % len(text))
            break
        out.append(piece)
        used += len(piece)
    return "".join(out)


def read_list(path):
    """Manifest lines, or None when the manifest could not be read.

    An unreadable manifest is the same fact as an absent corpus: nothing was measured. It
    used to be an uncaught FileNotFoundError, so a missing --positives path exited 1 with a
    traceback while a missing --corpus correctly returned 2.

    A manifest that is not UTF-8 is the same fact. It used to escape as a
    UnicodeDecodeError traceback, because only OSError was caught. ValueError covers it, and also
    a path open() refuses outright (an embedded NUL).

    Byte order marks at the start of a line are no part of it. Left on, the first path named no file, and a
    checker that answers a missing file with 1 "flagged" it: a missed positive read as caught. A path that
    does begin with that character is written with "./" before it."""
    try:
        with open(path, encoding="utf-8") as fh:
            rows = [ln.lstrip("\ufeff").strip() for ln in fh]
            return [row for row in rows if row and not row.startswith("#")]
    except (OSError, ValueError):
        return None


# mutation_harness.py carries the same lines from here to end_through_cleanup, because each guard can be
# copied out alone. guard/tests/test_stopped_process_groups.py compares them.
CLEANUP_S = 10       # how long the processes of a stopped group may take to be gone


def _group_can_run(pgid):
    """Whether a process of the group can still run. A dead one that nobody has reaped cannot; where
    there is no /proc to tell it by, or /proc shows no member, the answer is yes."""
    states = []
    try:
        for pid in filter(str.isdigit, os.listdir("/proc")):
            try:
                with open("/proc/%s/stat" % pid, "rb") as fh:
                    state, _parent, group = fh.read().rpartition(b")")[2].split()[:3]
            except (OSError, ValueError):
                continue                         # it ended while the list was read
            if int(group) == pgid:
                states.append(state)
    except OSError:
        pass
    return not states or any(state not in (b"Z", b"X") for state in states)


def _stop_group(proc):
    """Stop every process in the group that `proc` leads and wait for the end of all of them.
    Returns "" or, when one is still there after CLEANUP_S seconds, a line that says so."""
    deadline = time.monotonic() + CLEANUP_S
    while True:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except ProcessLookupError:
            return ""                            # no member is left, and `proc` has been reaped
        except PermissionError:
            pass                                 # another user's process; on macOS also a dead one
        if proc.poll() is not None and not _group_can_run(proc.pid):
            return ""
        if time.monotonic() > deadline:
            return "process group %d still ran %d seconds after it was stopped" % (proc.pid, CLEANUP_S)
        time.sleep(0.01)


def run_group(cmd, timeout, text=False, **popen):
    """Run `cmd` in a session of its own. Returns (CompletedProcess, trouble).

    returncode is None when the time limit passed, and there is no output then. At the limit, and
    also after a program that ended in time, whatever is still in its process group is stopped and
    waited for. trouble is "" or says that this failed; it says nothing about the program. The output
    goes to files, not pipes, so a child that keeps it open delays nothing. Not covered: a child that
    made a session or a group of its own has left this one, so it is neither stopped nor seen. An OSError
    that leaves this function has `started`: False if the program was never started."""
    mode, proc = "w+" if text else "w+b", None
    try:
        with tempfile.TemporaryFile(mode) as out, tempfile.TemporaryFile(mode) as err:
            proc = subprocess.Popen(cmd, stdout=out, stderr=err, start_new_session=True, **popen)
            try:
                status = proc.wait(timeout)
            except subprocess.TimeoutExpired:
                status = None
            finally:
                trouble = _stop_group(proc)
            if status is None:                   # half an output can end within a character
                return subprocess.CompletedProcess(cmd, None), trouble
            out.seek(0)
            err.seek(0)
            return subprocess.CompletedProcess(cmd, status, out.read(), err.read()), trouble
    except OSError as exc:
        exc.started = proc is not None
        raise


def end_through_cleanup():
    """Let SIGTERM, SIGHUP and SIGQUIT end this process by SystemExit, so that run_group stops what it started.
    Its programs have sessions of their own, so a signal to this process's group misses them. Nothing can be
    done at SIGKILL: what was started then runs on. A signal that the caller has set to be ignored stays
    ignored, as for a job started in the background of a shell without job control."""
    for number in (signal.SIGTERM, signal.SIGHUP, signal.SIGQUIT):
        if signal.getsignal(number) is signal.SIG_DFL:
            signal.signal(number, lambda n, _frame: sys.exit(128 + n))


def run_checker(checker, path):
    r"""Returns (outcome, rc, stderr). outcome is "clean", "flagged", or "error".

    The outcome comes from the exit code alone. The checker's output is display only: stdout
    is captured and discarded, stderr is kept as text for the report.

    Output is captured as BYTES and decoded here, never by run_group. With
    text=True, a checker that wrote bytes that are not UTF-8 made subprocess.run raise
    UnicodeDecodeError, and the CLI exited 1 with a traceback. Exit 1 is "review FAIL", so a
    crash read as a verdict. Text mode also rewrote every "\r" and "\r\n" as "\n", so the report
    showed a character the checker never wrote. Now stderr is decoded as UTF-8 with
    errors="surrogateescape": valid UTF-8 is decoded as written ("\r" stays "\r"), and each byte
    that is not part of valid UTF-8 becomes one lone surrogate U+DC80-U+DCFF (0xDC00 + its value;
    a UTF-8 decode never yields a genuine surrogate, so there is no ambiguity). The report shows
    it with _shown(..., undecodable_bytes=True) as \xNN, its value in lower-case hex. It is never
    dropped or replaced, and it is never shown the way a CHARACTER is shown: since C7, a
    non-printable character U+0080-U+00FF is \u00NN, so a \xNN above \x7f can only be a byte. It
    CAN look like printable text that literally spells "\xNN", because printable text passes
    through unchanged (by design). Undecodable output does not make the run an error; the exit
    code decides. stderr is returned whole; the errored line removes only its final line ending
    (C6). That removal is also what the errored line's cut marker counts. In
    "… (N characters)", N is the length of the stderr without its final line ending, with one
    character per undecodable byte.

    A corpus path that cannot be passed to a process (a NUL, or a character the
    file system encoding cannot encode) made subprocess.run raise ValueError, which escaped as a
    traceback with exit 1, and exit 1 reads as REVIEW FAIL. It is now an error for that file,
    like a checker that could not be started (OSError), so the review is CANNOT CHECK. A checker
    command that cannot be split into arguments is refused earlier, in review(), before any file
    runs.
    """
    cmd = [path if a == "{}" else a for a in shlex.split(checker)]
    try:
        p, trouble = run_group(cmd, TIMEOUT_S)
    except (OSError, ValueError) as exc:
        return "error", None, str(exc)
    late = "timed out after %ds" % TIMEOUT_S if p.returncode is None else ""
    if late or trouble:
        return "error", p.returncode, "; ".join(filter(None, (late, trouble and "clean-up failed: " + trouble)))
    p.stderr = p.stderr.decode("utf-8", errors="surrogateescape")
    if p.returncode == 0:
        return "clean", 0, p.stderr
    return ("flagged" if p.returncode == FLAG_EXIT else "error"), p.returncode, p.stderr


def _without_final_line_ending(text):
    r"""`text` without ONE final line ending: "\r\n", "\n" or "\r", once, at the very end.

    That line ending is the only thing an errored line may remove from a checker's
    stderr. It ends the checker's last line and is not content. Everything else at either edge is
    content and is shown, escaped by _shown() when it is not printable. That includes a further
    "\n" (a blank last line), a leading "\r", and whitespace such as "\x1c", U+00A0 or U+2028.
    The errored line's cut marker, "… (N characters)", counts what this returns:
    N is the length of the stderr without its final line ending, one character per undecodable byte.
    """
    if text.endswith("\r\n"):
        return text[:-2]
    if text.endswith(("\n", "\r")):
        return text[:-1]
    return text


# The diagnostic for a value that could not be validated at all. It is a
# constant on purpose — it must not format, name or otherwise touch the value or its type,
# because touching them is exactly what just raised.
UNVALIDATABLE_CEILING = ("the ceiling could not be validated — examining it raised an "
                         "exception, so it is not a usable finite number in [0, 1]")

# A type's name, read past its metaclass. `type(x).__name__` goes through the
# metaclass, which can raise, return a non-str, or return 10000 characters. This descriptor reads
# the name the type actually carries (a str, or a str subclass that was assigned to it);
# str.__str__ copies that into an exact str without running any override, and it is then bounded.
_TYPE_NAME = type.__dict__["__name__"]
TYPE_NAME_LIMIT = 80


def _type_name(kind):
    # Shown as one printable line, and bounded AFTER escaping — an escape is up to
    # ten characters, so bounding the raw name alone would let 80 control characters become 800.
    return _shown(str.__str__(_TYPE_NAME.__get__(kind)), TYPE_NAME_LIMIT)


def invalid_ceiling(max_share):
    """Why `max_share` cannot be a breadth ceiling, or None when it is a valid one.

    Contract: The ceiling must be a finite real number in [0, 1] — a share cannot
    exceed 1 or fall below 0, and `share > nan` is False for every share, so NaN, ±inf, -1 and
    1.1 each used to silently pass (or, for a negative ceiling, misread every flag as an
    over-broad candidate). An invalid ceiling is a configuration error: CANNOT CHECK, decided
    before the candidate runs on a single file. bool is excluded — True is not a ceiling.

    This NEVER raises, for any value. Anything that still raises while
    validating is refused with a constant diagnostic. Exception, not BaseException — an
    interrupt still stops.

    A ceiling is judged by what it IS, never by what its own methods answer. See
    _judge_ceiling().
    """
    return _ceiling(max_share)[1]


def _ceiling(max_share):
    """(plain, problem). Never raises. When problem is None, plain is the exact int or float the
    ceiling holds — the value review() compares and prints. Otherwise plain is None."""
    try:
        plain, problem = _judge_ceiling(max_share)
    except Exception:  # noqa: BLE001 — any failure to validate is a refusal, never a traceback
        return None, UNVALIDATABLE_CEILING
    return (None, problem) if problem is not None else (plain, None)


def _judge_ceiling(max_share):
    """(plain, problem); may raise. Call _ceiling() or invalid_ceiling() instead.

    Refusing the values whose methods RAISE cannot see a value whose methods LIE.
    A float subclass holding 0.5 whose `__lt__` answers as if it were 2.0 makes `share >
    max_share` False for every share, so an over-broad candidate passed its review — the guard
    failed open, silently. So nothing here asks the value anything:
      - the type comes from type(), never isinstance() or __class__, which a value can claim;
      - issubclass() is called with the exact built-in as the second argument, so it walks the
        type's real MRO and consults no hook;
      - the number comes from the BASE type's own method (float.__float__, int.__index__), which
        returns an exact float or int without running any override;
      - the plain number is then validated, compared and printed exactly as a plain one would be.
    An int or float subclass is therefore judged exactly as the plain number it holds, and a
    value that only claims a numeric type through __class__ is not a number.
    """
    kind = type(max_share)
    if issubclass(kind, bool):
        # bool cannot be subclassed, so the value is one of the two singletons; `is` asks it nothing.
        return None, "the ceiling must be a number, got %s (bool)" % (
            "True" if max_share is True else "False")
    if issubclass(kind, float):
        plain = float.__float__(max_share)
    elif issubclass(kind, int):
        plain = int.__index__(max_share)
    else:
        # Describe what arrived WITHOUT formatting it — %r of a list holding a
        # 5000-digit int raises the same ValueError the int branch below avoids.
        # And without touching it at all. len(range(10**5000)) raises
        # OverflowError, and any operation on an arbitrary value (len, repr, str, format, iter,
        # truthiness, comparison, hashing) can raise. The diagnostic is built from the type's
        # name alone — read past any metaclass and bounded (C3).
        return None, "the ceiling must be a number, got a %s" % _type_name(kind)
    return plain, _plain_ceiling_problem(plain)


def _plain_ceiling_problem(plain):
    """The range check on an EXACT int or float (never a subclass; _judge_ceiling made it plain)."""
    if type(plain) is int:
        # Compare as an int. math.isfinite(10**400) raises OverflowError ("int too
        # large to convert to float"), which escaped review() as a traceback instead of CANNOT CHECK.
        # Never format the value in decimal — str(10**5000) raises ValueError under
        # the interpreter's default 4300-digit limit. Print it only when it is small; otherwise
        # describe it by sign and bit length, which is bounded.
        if not 0 <= plain <= 1:
            if plain.bit_length() <= 64:
                shown = "%d" % plain
            else:
                shown = "a %s integer of %d bits" % (
                    "negative" if plain < 0 else "positive", plain.bit_length())
            return "the ceiling must be within [0, 1]; got %s" % shown
        return None
    if not math.isfinite(plain):
        return "the ceiling must be a finite number in [0, 1]; got %r" % plain
    if not 0 <= plain <= 1:
        return "the ceiling must be within [0, 1]; got %r" % plain
    return None


def _checker_text(checker):
    """(the command as an exact str, None), or (None, why it cannot be run at all).

    shlex.split raised ValueError out of run_checker on an unbalanced quote or a
    trailing backslash, and the CLI exited 1 with a traceback. Exit 1 reads as REVIEW FAIL. A
    command that splits into no arguments (" ") made subprocess.run raise IndexError the same
    way. Like an invalid ceiling, each is a configuration error, refused as CANNOT CHECK before
    the candidate runs on any file.

    The command is judged by the text it STORES. Its real type, type(checker), not
    a __class__ that claims str, must be str or a str subclass. The command used from here on is
    str.__str__(checker), an exact copy, so no method of a subclass (split, iteration, ==) ever
    runs. An object whose __class__ claimed str used to pass isinstance() and then made
    shlex.split raise."""
    if not issubclass(type(checker), str):
        return None, "the checker command is a %s, not a string" % _type_name(type(checker))
    text = str.__str__(checker)
    try:
        argv = shlex.split(text)
    except ValueError as exc:
        return None, "the checker command cannot be split into arguments (%s)" % _shown(str(exc))
    if not argv:
        return None, "the checker command is empty"
    return text, None


def _path_texts(values, what, each):
    """(a list of the paths as exact strs, None), or (None, why `values` cannot be used).

    Corpus and positives are judged by what they STORE. `values` must be an EXACT
    list or tuple. A subclass is refused, because its iteration can yield what it does not store.
    Every element's real type must be str or a str subclass, and it is used as str.__str__(p), an
    exact copy. So no ==, hash(), iteration or display method of a subclass decides which file is
    checked, whether it was flagged, or whether a positive was caught. A missed positive whose
    == and hash() claimed a flagged path used to be counted as caught, and the review PASSED. An
    element that is not a str (None, an int, a list, an object whose __class__ claims str) used to
    raise TypeError out of review()."""
    if type(values) is not list and type(values) is not tuple:
        return None, ("the %s is a %s, not a list or tuple of paths"
                      % (what, _type_name(type(values))))
    texts = []
    for i, p in enumerate(values):        # an exact list or tuple: iterating it runs no other code
        if not issubclass(type(p), str):
            return None, "%s #%d is a %s, not a string" % (each, i + 1, _type_name(type(p)))
        texts.append(str.__str__(p))
    return texts, None


def _file_key(path):
    """What makes two corpus entries the same file, or None. Raises RecursionError or OSError.

    The file system's own identity (device, inode), as os.path.samefile() uses. The system gives up
    on a long chain of symlinks that os.path.realpath() can still follow (Linux stops after 40), so
    when the first lookup fails the resolved path is looked up too. When that fails as well, the
    resolved path is the key, so that a missing file under two spellings still matches.

    None means a path no lookup accepts (a NUL, or a character the file system encoding cannot
    encode). It has no identity and is never called a repeat; run_checker() reports it as that
    file's own error, and the report of unknown identities lists it too.

    OSError means the system refuses the path as it is spelled, although os.path.realpath() finds
    something: that function drops a trailing "/." or a "name/.." even when the name before it is a file
    or is missing. The entry must not pass for the file it would resolve to. A path longer than the
    system allows is refused too, whatever it resolves to: no candidate can open it as it is listed.

    RecursionError means a symlink chain too long for os.path.realpath() to resolve (seen on Python
    3.11 and 3.12 with 1,100 links). The identity is unknown, and unlike the paths above the
    candidate could still follow the chain to a file that is already listed. review() therefore
    refuses the corpus; it must not measure the entry."""
    refusal = None
    try:
        try:
            st = os.stat(path)
        except OSError as exc:
            refusal = None if exc.errno == errno.ELOOP else exc
            if exc.errno != errno.ENAMETOOLONG:
                real = os.path.realpath(path)
                try:
                    st = os.stat(real)
                except OSError:
                    return real
    except (OSError, ValueError):
        return None
    if refusal is not None:
        raise refusal
    return st.st_dev, st.st_ino


def _identity(path):
    """(key, None, False), or (None, why the identity is unknown, whether a corpus that lists the path
    is refused for it). Never raises. See _file_key."""
    try:
        key = _file_key(path)
    except RecursionError:
        return None, "has a symlink chain too long to resolve", True
    except OSError as exc:
        return None, "is refused by the system as it is spelled (%s)" % exc.strerror, True
    return key, "cannot be looked up at all" if key is None else None, False


def _repeated_paths(corpus):
    """(repeats, unresolved), one report line per corpus entry: the entries that name a file an
    earlier entry already named, and the entries whose identity is unknown (see _file_key).

    A path no lookup accepts is an error for that file alone, so it is among the unknown ones only
    beside an entry that is unknown for another reason."""
    first, lines, unresolved, refused = {}, [], [], False
    for i, path in enumerate(corpus):
        key, why, refuses = _identity(path)
        refused = refused or refuses
        if why is not None:
            unresolved.append("  corpus path #%d %s %s, so its identity is unknown"
                              % (i + 1, _shown(path), why))
            continue
        j = first.setdefault(key, i)
        if j != i:
            lines.append("  corpus path #%d %s is the same file as corpus path #%d %s"
                         % (i + 1, _shown(path), j + 1, _shown(corpus[j])))
    return lines, unresolved if refused else []


def _missing_name(path):
    """(device, inode, name): the directory that a missing file is missing from, and its name there. None
    when the system refuses `path` for any other reason than that this one name does not exist.

    os.path.realpath(), which _file_key uses for a missing file, cannot answer that. It takes the ".." of
    "file.txt/../gone" and "no-dir/../gone" away although the system never gets past the name before."""
    try:
        os.stat(path)
        return None
    except FileNotFoundError:
        pass
    except OSError:
        return None
    for _ in range(64):                          # the lookup above ended, so the chain of links is short
        try:
            path = os.path.join(os.path.dirname(path), os.readlink(path))
        except OSError:
            break                                # no link: the missing name itself
    directory, name = os.path.split(path)
    try:
        st = os.stat(directory or ".")           # fails for "gone/" and "gone/..": the name is before the slash
    except OSError:
        return None
    return st.st_dev, st.st_ino, name


def _positive_key(path):
    """(key, None) or (None, why there is none): what a positive and a corpus entry must share.

    It is the identity by which corpus entries repeat each other, except for a path that names no file.
    There the resolved path is not enough to call a positive measured (see _missing_name)."""
    key, why, _refuses = _identity(path)
    if why is None and type(key) is str:
        key = _missing_name(path)
        if key is None:
            why = "names no file and its directory cannot be looked up as it is spelled"
    return key, why


def _positive_entries(corpus, positives):
    """For each positive, (the corpus entry it names, None) or (None, why it has no result).

    Equal text is the same entry, and needs no lookup. Otherwise the file decides (_positive_key). Call
    it BEFORE the candidate runs: a candidate that replaces a file would change what the lookup finds."""
    listed, by_key, found = set(corpus), None, []
    for p in positives:
        if p in listed:
            found.append((p, None))
            continue
        if by_key is None:
            by_key = {_positive_key(c)[0]: c for c in corpus}
        key, why = _positive_key(p)
        if why is not None:                      # an unknown identity equals no other, so no lookup
            found.append((None, "it %s, so it cannot be found in the corpus" % why))
        elif key in by_key:
            found.append((by_key[key], None))
        else:
            found.append((None, "it is not in the corpus"))
    return found


def review(corpus, checker, max_share, positives):
    """Returns (rc, lines). rc: 0 pass · 1 fail · 2 cannot check. It never raises.

    Every line is ONE printable line (C4): outside text — paths, the checker's stderr, a type
    name — goes through _shown() where it is formatted. Only the display is escaped; the raw
    paths are what the checker runs on and what is matched.

    The argument contract:
      - max_share: judged as the plain number it holds (see _judge_ceiling);
      - checker: a str or a str subclass, judged by the text it stores (str.__str__), which must
        split into at least one argument (see _checker_text);
      - corpus: an EXACT list or tuple (not a subclass) of paths, each a str or a str subclass,
        judged by the text it stores (see _path_texts). None or an empty one is the empty corpus;
      - positives: the same, except that None is not accepted.
    Anything unusable is rc 2, "CANNOT CHECK — invalid configuration: ...", before the candidate
    runs on any file. A corpus that names one file more than once is also rc 2 before the candidate
    runs, with one line per repeat, and so is a corpus with an entry whose symlink chain is too long
    to resolve, that the system refuses although its resolved path exists, or that is longer than the
    system allows, with one line per entry whose identity is unknown (see _file_key). A corpus path
    that cannot be passed to a process (a NUL, or a character the file system encoding cannot encode)
    is an error for that file, so the review is CANNOT CHECK. A positive that is not a corpus entry
    was never run: the review still reports everything it measured, names that positive, and is rc 2
    whatever else it found (see _positive_entries).

    An errored file's line is "  <path> -> exit <rc>  <stderr>". The stderr is shown by _shown()
    without its final line ending: at most 200 shown characters (STDERR_LIMIT), cut only between
    escapes. When cut, "… (N characters)" follows, where N is the length of the stderr without its
    final line ending, with one character per undecodable byte."""
    lines = []
    # From here on the ceiling IS the plain number it holds. The parameter is
    # rebound, not shadowed, so the breadth comparison and the report line below read the plain
    # value, and they stay the exact lines the mutation harness anchors on (PA1).
    max_share, bad = _ceiling(max_share)
    if bad is not None:
        return 2, ["CANNOT CHECK — invalid configuration: %s. The candidate was not run; a "
                   "breadth ratio against an impossible ceiling measures nothing." % bad]
    # The checker and every path are rebound to exact-str copies of the text they
    # store, so nothing below (shlex, the outcome dict, the flagged set, the display) runs a
    # method of a caller's object.
    checker, bad = _checker_text(checker)
    if bad is None:
        corpus, bad = _path_texts([] if corpus is None else corpus, "corpus", "corpus path")
    if bad is None:
        positives, bad = _path_texts(positives, "positives", "positive")
    if bad is not None:
        return 2, ["CANNOT CHECK — invalid configuration: %s. The candidate was not run on any "
                   "corpus file." % bad]
    if not corpus:
        return 2, ["CANNOT CHECK — the pinned corpus is empty; a ratio over nothing proves nothing"]
    repeats, unresolved = _repeated_paths(corpus)
    if unresolved:
        return 2, ["CANNOT CHECK — %d of %d corpus entries cannot be identified, so a file counted "
                   "twice cannot be ruled out. The candidate was not run."
                   % (len(unresolved), len(corpus))] + unresolved + repeats
    if repeats:
        return 2, ["CANNOT CHECK — %d of %d corpus entries repeat a file that is already listed. A "
                   "file counted twice changes the breadth ratio. The candidate was not run; list "
                   "each file once." % (len(repeats), len(corpus))] + repeats
    entries = _positive_entries(corpus, positives)
    outcomes = {p: run_checker(checker, p) for p in corpus}
    errored = [(p, rc, err) for p, (o, rc, err) in outcomes.items() if o == "error"]
    if errored:
        lines.append("CANNOT CHECK — the candidate did not answer the question on %d of %d "
                     "corpus file(s). Exit %d is the flag; a crash, a usage error, or a "
                     "timeout is not a detection, and a breadth ratio built out of them "
                     "measures nothing." % (len(errored), len(corpus), FLAG_EXIT))
        for path, rc, err in errored:
            lines.append("  %s -> exit %s  %s" % (_shown(path), rc,
                                                    _shown(_without_final_line_ending(err or ""),
                                                           STDERR_LIMIT, undecodable_bytes=True)))
        return 2, lines
    flagged = [p for p in corpus if outcomes[p][0] == "flagged"]
    share = len(flagged) / len(corpus)
    lines.append("flagged %d / scanned %d (share %.2f, ceiling %.2f)"
                 % (len(flagged), len(corpus), share, max_share))
    rc = 0
    if share > max_share:
        rc = 1
        lines.append("REVIEW FAIL — over-broad: the candidate flags more than the configured "
                     "share of the pinned corpus. A guard that fires on everything is switched "
                     "off socially; the end state is no guard.")
    flagged_set = set(flagged)
    missed = [entry for entry, why in entries if why is None and entry not in flagged_set]
    absent = [p for p, (_entry, why) in zip(positives, entries) if why is not None]
    for p, (entry, why) in zip(positives, entries):
        if why is not None:
            lines.append("labelled positive NOT MEASURED: %s — %s" % (_shown(p), why))
            continue
        lines.append("labelled positive checked: %s%s -> %s"
                     % (_shown(p), "" if entry == p else " (in the corpus as %s)" % _shown(entry),
                        "flagged" if entry in flagged_set else "MISSED"))
    if missed:
        rc = 1
        lines.append("REVIEW FAIL — %d labelled positive(s) not flagged; a breadth pass "
                     "without its positives caught is not a pass." % len(missed))
    if absent:
        rc = 2
        lines.append("CANNOT CHECK — %d of %d labelled positive(s) were not found in the pinned corpus, "
                     "so the candidate was never run on them. That is neither a catch nor a miss."
                     % (len(absent), len(positives)))
    if rc == 0:
        lines.append("review pass — breadth under the ceiling and every labelled positive caught")
    return rc, lines


def selftest():
    """Teeth: an over-broad candidate and a positive-missing candidate must both FAIL the
    review; an exact candidate must pass. Exercised against a throwaway corpus."""
    failures = []
    with tempfile.TemporaryDirectory() as d:
        corpus = []
        for i in range(6):
            p = os.path.join(d, "f%d.txt" % i)
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("PLANTED-DEFECT\n" if i == 0 else "clean line %d\n" % i)
            corpus.append(p)
        positives = [corpus[0]]
        exact = (sys.executable + " -c \"import sys;"
                 "sys.exit(1 if 'PLANTED-DEFECT' in open(sys.argv[1]).read() else 0)\" {}")
        flag_all = sys.executable + " -c \"import sys; sys.exit(1)\" {}"
        flag_none = sys.executable + " -c \"import sys; sys.exit(0)\" {}"
        rc, _ = review(corpus, exact, 0.5, positives)
        if rc != 0:
            failures.append("exact candidate must pass the review (got rc=%d)" % rc)
        rc, _ = review(corpus, flag_all, 0.5, positives)
        if rc != 1:
            failures.append("an over-broad candidate must FAIL the review (got rc=%d)" % rc)
        rc, _ = review(corpus, flag_none, 0.5, positives)
        if rc != 1:
            failures.append("a candidate missing its labelled positive must FAIL (got rc=%d)" % rc)
        rc, _ = review([], exact, 0.5, [])
        if rc != 2:
            failures.append("an empty corpus must be CANNOT CHECK, never a pass (got rc=%d)" % rc)
        rc, _ = review(corpus[:2] + [corpus[1]] * 8, exact, 0.4, positives)
        if rc != 2:
            failures.append("a corpus that lists one file again must be CANNOT CHECK (got rc=%d)" % rc)
        alias = os.path.join(d, "alias.txt")
        os.symlink(corpus[1], alias)
        rc, _ = review([corpus[0], corpus[1], alias], exact, 0.4, positives)
        if rc != 2:
            failures.append("a symlink to a listed file must be CANNOT CHECK (got rc=%d)" % rc)
        dotted = corpus[1] + "/."
        rc, out = review([corpus[0], dotted, "nul\0path"], exact, 0.4, positives)
        for path in (_shown(dotted), "nul\\x00path"):
            if rc != 2 or not any(path in ln and "identity is unknown" in ln for ln in out):
                failures.append("a path the system refuses must be CANNOT CHECK, and every entry "
                                "without an identity named: %s (got rc=%d %r)" % (path, rc, out))
        twins = [os.path.join(d, "twin%d.txt" % i) for i in range(2)]
        for p in twins:
            with open(p, "w", encoding="utf-8") as fh:
                fh.write("same bytes\n")
        rc, out = review([corpus[0]] + twins, exact, 0.5, positives)
        if rc != 0 or "scanned 3 " not in out[0]:
            failures.append("separate files with equal bytes must both count (got rc=%d %r)"
                            % (rc, out))
        spelled = os.path.join(d, ".", "f0.txt")
        rc, out = review(corpus, exact, 0.5, [spelled])
        if rc != 0:
            failures.append("a positive under another spelling must be found (got rc=%d %r)" % (rc, out))
        rc, out = review(corpus, exact, 0.5, [twins[0]])
        if rc != 2 or not any("NOT MEASURED" in ln and _shown(twins[0]) in ln for ln in out):
            failures.append("a positive outside the corpus must be CANNOT CHECK (got rc=%d %r)" % (rc, out))
        crash_on_positive = (sys.executable + " -c \"import sys;"
                             "sys.exit(70 if 'PLANTED-DEFECT' in open(sys.argv[1]).read() "
                             "else 0)\" {}")
        rc, out = review(corpus, crash_on_positive, 0.5, positives)
        if rc != 2 or not any("CANNOT CHECK" in ln for ln in out):
            failures.append("a checker that CRASHES on the labelled positive must be "
                            "CANNOT CHECK, never a pass (got rc=%d %r)" % (rc, out))
        if read_list(os.path.join(d, "no-such-manifest.txt")) is not None:
            failures.append("an unreadable manifest must report nothing measured, not raise")
    for f in failures:
        print("  FAIL  %s" % f)
    if failures:
        print("population arm selftest: %d check(s) RED" % len(failures))
        return 1
    print("population arm selftest: over-broad FAILS, missed-positive FAILS, exact passes, "
          "empty corpus, a repeated or refused corpus path, a positive outside the corpus and a "
          "crashing checker are CANNOT CHECK")
    return 0


def _no_log_command(line):
    """`line` as printed. A corpus path can begin with `::error::`, which a CI log reads as a command, and
    it reads `##[error]` and `##vso[...]` wherever they stand."""
    line = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", line)
    head = line.lstrip()
    return line[:len(line) - len(head)] + "\\x3a" + head[1:] if head.startswith("::") else line


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", _no_log_command(_shown(self.prog)))

    def error(self, message):
        super().error(_no_log_command(_shown(message)))


def _join_ceiling_value(argv):
    """Rewrite `--max-share <v>` as `--max-share=<v>` so a value that LOOKS like an option
    (-inf, -1) reaches review() and is refused there as CANNOT CHECK, instead of argparse
    reporting "expected one argument". CLI and direct-call behaviour must agree (A3)."""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--max-share" and i + 1 < len(argv):
            out.append("--max-share=" + argv[i + 1])
            i += 2
            continue
        out.append(argv[i])
        i += 1
    return out


def main():
    ap = Parser(description=__doc__.splitlines()[0])
    ap.add_argument("--corpus", help="manifest: one corpus path per line (# comments) — PINNED")
    ap.add_argument("--checker", help="candidate command; {} is replaced by each corpus path")
    ap.add_argument("--max-share", type=float, default=0.5,
                    help="ceiling on flagged/scanned (default 0.5)")
    ap.add_argument("--positives", help="manifest of labelled-positive paths the checker must flag")
    ap.add_argument("--selftest", action="store_true")
    args = ap.parse_args(_join_ceiling_value(sys.argv[1:]))
    if args.selftest:
        return selftest()
    if not args.corpus or not args.checker:
        print("CANNOT CHECK — --corpus and --checker are required (or run --selftest)")
        return 2
    corpus = read_list(args.corpus)
    if corpus is None:
        print("CANNOT CHECK — corpus manifest could not be read: %s"
              % _no_log_command(_shown(args.corpus)))
        return 2
    positives = []
    if args.positives:
        positives = read_list(args.positives)
        if positives is None:
            print("CANNOT CHECK — positives manifest could not be read: %s"
                  % _no_log_command(_shown(args.positives)))
            return 2
    rc, lines = review(corpus, args.checker, args.max_share, positives)
    for ln in lines:
        print(_no_log_command(ln))
    return rc


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    end_through_cleanup()
    sys.exit(main())
