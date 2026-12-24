#!/usr/bin/env python3
# purpose: report delegation trailers from commit history when an operator requests a delegation audit.
"""delegation_tally.py — read out the D20 measurement. Answers "is HARD DELEGATE wrong, or is the practice?"

Backlog D20. The rule under measurement says the orchestrating agent does ONLY orchestration and
dispatch, and hands the rest to someone else. An audit found ~17/24 commits with no
delegation trace — but "no trace" != "not delegated" while no trace convention exists, so BOTH readings
survived the same evidence. That unfalsifiability was the defect. From 2026-08-03 a commit-msg hook requires
one trailer per commit, so the question becomes answerable.

★ COMMITS FROM BEFORE THE HOOK ARE REPORTED SEPARATELY AND NEVER IMPUTED. Counting an untagged pre-hook
commit as "direct" would manufacture the datum this exists to collect — the same defect as a dry run that
writes the state it claims to preview. They are shown as UNTAGGED (pre-measurement) with a count.

COMMITS ARE COUNTED, NOT TRAILERS. A commit with one trailer is delegated or authored directly. One with
both kinds, or with two or more of one kind, says neither: it is named with its trailers and counted in a
line of its own, so the parts of `x/y` add up to y. A merge (two or more parents) needs no trailer when git
makes it, so merges stand in their own line and in no other number, whatever trailer they carry. As in the
hook, a trailer is a line of the message, and one whose value is empty, or nothing but ASCII blanks, is none.

GUARD-CLASS: reporter — reads out the commit-msg hook's trailers; it has no pass/fail verdict

Usage: delegation_tally.py [--since 2026-08-03] [--repo /path]
"""
import collections, re, subprocess, sys

HOOK_START = "2026-08-03"          # the day the commit-msg hook went in; nothing before it is attributable
# `Authored-directly` is the tool-neutral name the hook asks for. The third alternative is the
# name that trailer carried before 2026-08-30 and is kept for READING history only — dropping it
# would silently re-bucket every earlier commit as untagged, which is a fabricated datum.
TRAILER = re.compile(r"^(Delegated-to|Authored-directly|Claude-direct):[^\S\n]*(\S.*?)[^\S\n]*$",
                     re.M | re.ASCII)


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def in_line(name):
    """`name` within a line, where a line break in it would begin another: no command for a CI log. Unlike a value that
    repr() shows, a byte of a name that is not UTF-8 stays what it is, for an output that can pass it on."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", re.sub(r"[\r\n]", lambda end: repr(end[0])[1:-1], name))


def main():
    since = HOOK_START
    repo = "."
    for i, a in enumerate(sys.argv):
        if a == "--since" and i + 1 < len(sys.argv):
            since = sys.argv[i + 1]
        if a == "--repo" and i + 1 < len(sys.argv):
            repo = sys.argv[i + 1]

    # ⚠ A BARE `--since=YYYY-MM-DD` IS A SILENT UNDER-COUNTER. git's approxidate resolves it to that date at
    # the CURRENT TIME OF DAY, not midnight — so on 2026-08-03 at 21:51 it excluded a commit made at 21:48
    # and the tally read "no commits", i.e. it would have permanently dropped everything committed before
    # 21:51 on day one and called the result zero. Pin midnight explicitly.
    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", since):
        since += " 00:00:00"
    # NUL is the one character a message cannot hold. The bytes are decoded here, because `text=True` would
    # make a line break of a carriage return and fail on a message that is not UTF-8. A byte that is not is
    # shown as its number, so that two values which differ in one stay two.
    log = subprocess.run(["git", "-C", repo, "log", "-z", "--encoding=UTF-8", f"--since={since}", "--format=%H%x00%P%x00%B"],
                         capture_output=True)
    if log.returncode != 0:
        print("2 UNMEASURED: could not read the git log", file=sys.stderr)
        return 2

    delegated, direct, untagged = collections.Counter(), collections.Counter(), 0
    total = merges = tagged_merges = 0
    both, repeated = [], []
    fields = log.stdout.decode("utf-8", "backslashreplace").split("\0")
    for commit, parents, body in zip(fields[0::3], fields[1::3], fields[2::3]):
        found = TRAILER.findall(body)
        if len(parents.split()) > 1:
            merges += 1
            tagged_merges += bool(found)
            continue
        total += 1
        if not found:
            untagged += 1
        elif len(found) > 1:
            (both if len({kind == "Delegated-to" for kind, _ in found}) > 1 else repeated).append(
                (commit[:12], found))
        else:
            kind, val = found[0]
            (delegated if kind == "Delegated-to" else direct)[val] += 1

    if not total and not merges:
        print(f"no commits since {in_line(since)} — nothing measured yet (this is not a result)")
        return 0

    tagged = total - untagged
    print(f"D20 delegation measurement — {in_line(repo.split('/')[-1])}, since {in_line(since)}")
    print(f"  commits: {total}   tagged: {tagged}   UNTAGGED: {untagged}")
    if untagged:
        print(f"    ⚠ {untagged} untagged — these predate the hook or got past it. NOT counted as either;"
              f" imputing them would fabricate the measurement.")
        print("      Two ways past it: the hook exempts the commit (a revert, `fixup!`, `squash!`), or it did not run")
        print("      (`--no-verify`, a clone without the hook, a commit git makes without asking it, as `git am` does).")
    if merges:
        print(f"  merges: {merges}   (in no other number here; {tagged_merges} with a trailer)")
    d_total, c_total = sum(delegated.values()), sum(direct.values())
    if tagged:
        print(f"\n  DELEGATED {d_total}/{tagged} ({100*d_total//tagged}%)   "
              f"AUTHORED-DIRECTLY {c_total}/{tagged} ({100*c_total//tagged}%)")
    for label, several in (("BOTH KINDS OF TRAILER", both), ("MORE THAN ONE OF ONE KIND", repeated)):
        if several:
            print(f"\n  {label} {len(several)}/{tagged} ({100*len(several)//tagged}%) — counted as neither:")
            for commit, found in several:
                print(f"    {commit}  " + " · ".join(f"{kind}: {display_value(val)}" for kind, val in found))
    for label, counter in (("Delegated-to", delegated), ("Authored-directly", direct)):
        if counter:
            print(f"\n  {label}:")
            for val, n in counter.most_common():
                print(f"    {n:3}  {display_value(val)}")
    print("\n  Read this as: which carve-outs are REAL and critical, and is the 'ONLY orchestration'")
    print("  wording defensible? A carve-out used once is noise; one used constantly is the rule as lived.")
    return 0


if __name__ == "__main__":
    # What the output cannot encode is shown escaped. Under LC_ALL=C it prints the bytes of a name as they are.
    if hasattr(sys.stdout, "reconfigure") and (
            sys.stdout.encoding, sys.stdout.errors) != ("utf-8", "surrogateescape"):
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
