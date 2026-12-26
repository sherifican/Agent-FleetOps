#!/usr/bin/env python3
"""passback_send_check.py — does a peer agent actually hold what we think we sent?

Backlog D19. The rule "writing a file into the outbox is not sending it" was written 2026-07-28 and did
not prevent four replies sitting undelivered for a day on 08-01, or a stale `run_guards.sh` on 08-03. A rule
that has failed twice is a mechanism that does not exist.

★ THE DESIGN CONSTRAINT THAT DECIDES EVERYTHING ELSE: the evidence must come from the RECIPIENT, never from
our own send log. A receipt we write when we push is produced by the same act it is evidence about — it can
confirm "I ran topc" and can never confirm "they have it". So this asks the PC directly and hashes the file
THERE.

Three states, because two is what caused the original failure:
  SENT        remote hash == local hash
  DIVERGED    present remotely, content differs  -> VIOLATION. The one a "did it leave the box?" check
              misses (measured 08-03: they held run_guards.sh at 2,468 B while local was 2,683 B, 9h stale)
  NOT-PUSHED  absent from the PC transfer dirs   -> a DECLARED SCOPE LIMIT, printed every run. Not a
              violation, and (see the exit-code note) not folded into the exit code either.

★ WHY "NOT-PUSHED" IS NOT A VIOLATION — this check was WRONG on its first run and this is the
correction. There are TWO delivery paths, and this box can only observe one:
  (1) push script -> lands in the receiver's dated transfer dir  -- observable here
  (2) a peer agent reading the outbox IN PLACE from this box over the SSH link (documented in
      the channel's SSH key and its logins are real)  -- NOT observable
So "absent from Downloads" cannot distinguish NEVER-SENT from READ-IN-PLACE. Reporting it as a violation
would assert knowledge we do not have, and would be the same two-states-one-output defect this whole
subsystem exists to catch — a check that cries wolf trains you to ignore it, which is worse than no check.
The first run flagged 17 files this way; that number is a QUESTION, not a verdict.
**To make absence meaningful, the SEND side has to change** — if every outbound file goes via `topc`, then
absence becomes evidence. That is a process decision, not something this script can assume.

TWO CASES THE COMPARISON CANNOT DECIDE, and both exit 2 with the path named:
  UNREADABLE  a local file or sub-directory that could not be read, or a file the recipient lists without a
              hash, because it could not hash its own copy. It was not compared with anything.
  AMBIGUOUS   the recipient lists bare file names, so two local files with one name in two sub-directories
              share one remote hash (the last one listed, if several transfer dirs hold the name). A file
              whose bytes match it is SENT. If another file matches and this one does not, the hash says
              nothing about this one: it may never have been sent, and the line names those that match.
              The same holds if no readable file matches but a local FILE of that name could not be read: they
              may hold that one, and the line names it.
              Otherwise, if no local file of that name matches, every one is DIVERGED, as a file with a name
              of its own would be. An unreadable directory changes no other file's state.
Local files are keyed and printed by their path relative to the outbox. The remote key is still the bare name.
The text report shows control characters in a path escaped, so one row is one line, and also the bytes of a
name that is not valid text, which cannot be printed. --json keeps the exact path,
and writes the `[` of `##[` and `##vso[` as \\u005b, which is the same text in JSON: a CI log reads both as a command.

THE COMMAND THAT ASKS THE RECIPIENT runs in a session of its own. SIGTERM, SIGHUP and SIGQUIT stop it before this
check ends, with exit status 143, 129 or 131. SIGKILL cannot be caught: the command then runs on. It has no
terminal, so an ssh that asks for a password or a passphrase on /dev/tty fails; it needs a key that works without one.

LIMIT: when the recipient cannot be reached, or its output is not valid text, readable files are not listed.
Nothing was compared, so they have no state; the exit is 2, and the UNREADABLE paths are still named because
that was learned locally.

EXIT CODES — and this script is a DELIBERATE, NARROW EXCEPTION to the subsystem's "2 DOMINATES 1":
  0 = every OBSERVABLE file matches  ·  1 = DIVERGED  ·  2 = the recipient was unreachable or its output was
  not valid text (nothing learned), or a file was UNREADABLE or AMBIGUOUS. The exception covers the NOT-PUSHED
  set and nothing else: 2 still dominates 1 here, and the DIVERGED rows are printed either way.
★ Why the exception, found by this script's OWN teeth test (2026-08-03): the first cut rolled the
not-pushed set in as UNMEASURED. That set is PERMANENTLY non-empty, so the exit code was permanently 2 and a
real DIVERGED violation could never surface in it — the check detected the defect and returned an unusable
code. **An always-2 exit is exactly as informative as an always-0 one.** The convention exists for *a check
that did not run and you do not know what you missed*; here the check ran and the unobservable population is
known, enumerated and printed. That is a SCOPE LIMIT, which belongs in the OUTPUT, not in the verdict.
Generalisable: UNMEASURED-dominates is right when unmeasured is EXCEPTIONAL, and becomes a zero-information
generator the moment unmeasured is the permanent baseline.

A PRE-CONVENTION FILE IS NEVER COUNTED AS VERIFIED WHEN THE RECIPIENT HAS NO FILE OF THAT NAME. (If they
have one, it is compared like any other.) Dated transfer dirs on the receiver only start 2026-07-28;
anything older crossed by other means and cannot be checked from here. Those files are printed with a count on every run, never silently dropped — a check that quietly excludes what it cannot
judge reports a cleanliness it did not measure.

Usage:  passback_send_check.py [--json] [--quiet]
"""
import base64, hashlib, json, os, re, signal, subprocess, sys, tempfile, time, unicodedata

# NO DEFAULT. A fallback here would ship one machine's directory layout to every adopter, and
# a check pointed at a path that does not exist on this box reads "outbox empty" — a clean-
# looking 2 for a check that was never aimed at anything. Unset means CANNOT_CHECK, out loud.
OUTBOX = os.path.expanduser(os.environ.get("PASSBACK_OUTBOX", "") or "")
PCSH = os.environ.get("PASSBACK_RECIPIENT_SHELL", "pcsh")
REMOTE_GLOB = r"C:\Users\<user>\Downloads\fleet-to-peer_*"
TIMEOUT_S = 180
CONVENTION_START = "2026-07-28"          # first dated transfer dir; older sends are unverifiable from here

CLEAN, VIOLATION, UNMEASURED = 0, 1, 2


def _roll(worst, rc):
    """2 dominates 1 dominates 0. Never a plain max() — that is right by accident here and wrong later."""
    if rc == UNMEASURED or worst == UNMEASURED:
        return UNMEASURED
    return VIOLATION if (rc or worst) else CLEAN


def local_files():
    """(files, unread, unread_by_name). The first two are keyed by path relative to the outbox.

    files:  key -> (sha256, path).  unread: key -> why. A bare-name key would keep one of two files
    that share a name, and which one would depend on the walk order.
    unread_by_name:  file name -> keys of the unread FILES with that name. Directories are not in it.
    """
    out, unread, unread_by_name = {}, {}, {}

    def failed(path, err):
        unread[os.path.relpath(path, OUTBOX)] = err.strerror or type(err).__name__

    # Without onerror, os.walk skips a directory it cannot list and says nothing.
    for root, _dirs, names in os.walk(OUTBOX, onerror=lambda err: failed(err.filename, err)):
        for n in names:
            p = os.path.join(root, n)
            key = os.path.relpath(p, OUTBOX)
            try:
                with open(p, "rb") as fh:
                    digest = hashlib.sha256(fh.read()).hexdigest()
                # Recorded only once the file has closed: closing can fail too, and a path has one state.
                out[key] = (digest, p)
            except OSError as err:
                failed(p, err)
                unread_by_name.setdefault(n, []).append(key)
    return out, unread, unread_by_name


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


def remote_files():
    """name -> sha256, hashed ON THE PC, or "" for a file they could not hash.

    Returns None if the recipient could not be reached at all, and raises UnicodeDecodeError if its output is
    not valid text. No row of such output is used: a name could be one that was cut or changed.

    The command is often a script around ssh, so what it started is stopped with it. A clean-up that fails
    is only said: this check reads, so what still runs cannot change its answer."""
    ps = (
        f'$d = Get-ChildItem -Path "{REMOTE_GLOB}" -Directory -ErrorAction SilentlyContinue; '
        'if (-not $d) {{ Write-Output "NODIRS" }} else {{ '
        'foreach ($x in $d) {{ Get-ChildItem -Path $x.FullName -File -ErrorAction SilentlyContinue | '
        'ForEach-Object {{ "{0}`t{1}" -f $_.Name, (Get-FileHash $_.FullName -Algorithm SHA256).Hash }} }} }}'
    ).replace("{{", "{").replace("}}", "}")
    enc = base64.b64encode(ps.encode("utf-16-le")).decode()
    try:
        r, trouble = run_group([PCSH, f"powershell -NoProfile -EncodedCommand {enc}"], TIMEOUT_S, text=True)
    except OSError:
        return None
    if trouble:
        print(f"   clean-up after the recipient's command failed: {trouble}", file=sys.stderr)
    if r.returncode != 0:                    # None at the time limit
        return None
    got = {}
    for line in r.stdout.splitlines():
        if "\t" in line:
            name, h = line.rsplit("\t", 1)
            got[name.strip()] = h.strip().lower()
    return got


def _shown(path):
    """The path with control characters and Unicode line separators escaped, so its row is one line.

    Also lone surrogates: Python's stand-in for a byte that is not valid text, which print() refuses. And `##[`
    and `##vso[` are never shown as such: a CI log reads them as a command, wherever they stand."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b",
                  "".join(c.encode("unicode_escape").decode() if unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp")
                          else c for c in path))


def _print_unread(unread, stream=None):
    for key, why in sorted(unread.items()):
        print(f"  ⛔ UNREADABLE  {_shown(key)}  — {why}; it was not compared with anything",
              file=stream or sys.stdout)


def main():
    as_json = "--json" in sys.argv
    quiet = "--quiet" in sys.argv
    if not OUTBOX:
        print("2 UNMEASURED: PASSBACK_OUTBOX is not set, so there is no outbox to compare and\n"
              "   nothing was checked. This check has no default: pointing it at a guessed path\n"
              "   would read as 'outbox empty' and look like a result.", file=sys.stderr)
        return UNMEASURED
    local, unread, unread_by_name = local_files()
    if not local:
        print("2 UNMEASURED: outbox is empty or unreadable — nothing was checked", file=sys.stderr)
        _print_unread(unread, sys.stderr)
        return UNMEASURED

    try:
        remote = remote_files()
    except UnicodeDecodeError as err:
        print(f"2 UNMEASURED: the output of the recipient's command is not valid {err.encoding} ({err.reason} at\n"
              f"   byte {err.start}), so none of it was used and NOTHING about delivery was verified.", file=sys.stderr)
        _print_unread(unread, sys.stderr)
        return UNMEASURED
    if remote is None:
        print("2 UNMEASURED: the PC could not be reached, so NOTHING about delivery was verified.\n"
              "   An unreachable recipient is exactly when we know least — this is not 'clean'.",
              file=sys.stderr)
        _print_unread(unread, sys.stderr)
        return UNMEASURED

    keys_by_copy = {}                        # (file name, hash) -> keys of the local files that are that copy
    for key, (lh, path) in sorted(local.items()):
        keys_by_copy.setdefault((os.path.basename(path), lh), []).append(key)

    sent, unsent, diverged, unverifiable = [], [], [], []
    ambiguous = {}                           # key -> which local file the remote hash may belong to
    for key, (lh, path) in sorted(local.items()):
        name = os.path.basename(path)
        pre = name.find(CONVENTION_START) == -1 and _is_pre_convention(name)
        rh = remote.get(name)
        if rh is None:
            (unverifiable if pre else unsent).append(key)
        elif not rh:
            unread[key] = "the recipient lists this name without a hash, so it could not hash its own copy"
        elif rh == lh:
            sent.append(key)
        elif (name, rh) in keys_by_copy:
            ambiguous[key] = f"matches another local file ({', '.join(map(_shown, keys_by_copy[name, rh]))})"
        elif name in unread_by_name:
            ambiguous[key] = ("matches no local file that could be read; it may be the unread "
                              + ", ".join(map(_shown, sorted(unread_by_name[name]))))
        else:
            diverged.append(key)

    # ★ SCOPE LIMIT is not the same as UNMEASURED — corrected 2026-08-03 by this script's own teeth test.
    # First cut rolled the not-pushed set in as UNMEASURED. Because that set is PERMANENTLY non-empty, the
    # exit code was permanently 2, so a real DIVERGED violation could never surface in it — the check was
    # detecting the defect and reporting an unusable code. An always-2 exit carries no information, which is
    # the very class this subsystem exists to kill.
    # The convention "2 dominates 1" is for *a check that did not run and you do not know what you missed*.
    # Here the check ran, and the unobservable population is known, enumerated and printed every time. That
    # is a declared SCOPE LIMIT, not a failure to measure. So:
    #   1  DIVERGED — positive evidence the recipient holds something different (the only real violation)
    #   2  the recipient could not be reached at all — genuinely nothing was learned (handled above), or a
    #      local file was unreadable or shares its name with the one they (may) hold, or they could not hash
    #      theirs. Those are exceptional and fixable (restore access, rename the file), and the DIVERGED rows
    #      are printed whatever the code
    #   0  every observable file matches, WITH the scope limit stated out loud on every run, never silently
    worst = _roll(VIOLATION if diverged else CLEAN, UNMEASURED if unread or ambiguous else CLEAN)

    if as_json:
        text = json.dumps({"sent": sent, "unsent": unsent, "diverged": diverged,
                           "ambiguous": list(ambiguous), "unreadable": unread,
                           "unverifiable_pre_convention": unverifiable, "exit": worst}, indent=2)
        print(re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\u005b", text))                # the same text in JSON
        return worst

    if not quiet:
        print(f"passback send check — {len(local)} local file(s), {len(remote)} on the PC")
        print(f"  ✓ SENT and identical : {len(sent)}")
    for n in diverged:
        print(f"  ⛔ DIVERGED  {_shown(n)}  — they hold a DIFFERENT version; a 'did it leave?' check passes this")
    for n, why in ambiguous.items():
        print(f"  ⛔ AMBIGUOUS  {_shown(n)}  — the recipient's file of this name {why}; whether they hold this"
              f" one is unknown")
    _print_unread(unread)
    if unsent and not quiet:
        print(f"  ? NOT-PUSHED {len(unsent)} file(s) — absent from the PC transfer dirs. DECLARED SCOPE LIMIT,"
              f" not a violation and not a pass:\n"
              f"    they were either never sent OR read in place over SSH, and this box cannot tell which.")
        for n in unsent[:8]:
            print(f"      · {_shown(n)}")
        if len(unsent) > 8:
            print(f"      · … and {len(unsent) - 8} more (use --json for the full list; nothing is hidden)")
    if unverifiable and not quiet:
        print(f"  ? UNMEASURED {len(unverifiable)} pre-{CONVENTION_START} file(s) — crossed before the dated"
              f" transfer dirs existed; cannot be verified from here, NOT counted clean")
    if not quiet:
        print({CLEAN: "\nclean — every OBSERVABLE file matches; scope limit above is not a pass, it is a stated gap",
               VIOLATION: "\nVIOLATIONS — see above",
               UNMEASURED: "\nUNMEASURED — something was not checked. Worse than a violation."}[worst])
    return worst


def _is_pre_convention(name):
    """A filename carrying a date older than the dated-transfer-dir convention."""
    import re
    m = re.search(r"(20\d\d)-(\d\d)-(\d\d)", name)
    return bool(m) and f"{m.group(1)}-{m.group(2)}-{m.group(3)}" < CONVENTION_START


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    end_through_cleanup()
    sys.exit(main())
