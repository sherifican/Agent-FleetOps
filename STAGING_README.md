# OSS export staging — one-way curated export target
Purpose: explain how curated exports are checked before publication and which checks an adopter can run.
Pipeline: copy-in or reviewed in-repository release preparation (see [Instance policy and external archive paths — In-repository provenance](guard/README.md#in-repository-provenance)) → sanitize.py (staging-side tooling outside this repository; audit report per file) → wall_check.py (never-publish refusal, mutation-proven) → readme_guard.sh (refuses a tree that DELETED critical README content — the inverse question; deletion passes every other gate)
→ scan gate (secrets + personal data, zero-hit) → review against the export policy →
OWNER GATE per batch → push to the NEW public repo → fresh-clone verify + public CI green.
Copy-in rules: no .git is ever copied in; this tree's history begins at its own init. In-repository
history follows the linked provenance procedure. The private backup repo is never a remote here.
Reports land in _reports/.

## What the scan report is, and what it is not

**The EXIT STATUS is the authorization. The report is a diagnostic.** `_tools/scan_gate.py` exits
`0` clean, `1` findings, `2` refused — and `2` says the scan did not complete, so it says nothing
about whether the tree is safe. The shipped `guard/hooks/pre-push` gates on that exit status,
which is the correct channel.

`_reports/scan_report.txt` is written INSIDE the tree being scanned, and that tree is the
untrusted subject of the scan. A publication gate review demonstrated the consequences, from the
CLI and with no race:

  - A tree can ship `_reports` as a SYMLINK with a prewritten `scan_gate: CLEAN` behind it. The
    scanner correctly refuses to publish through the link, and the planted CLEAN stays readable
    at the canonical path beside an exit status of 2.
  - If the report directory is unwritable, or the previous report cannot be read AND cannot be
    preserved, the old report is left standing — which may be a stale CLEAN.

So: **never treat `scan_report.txt` as authorization on its own.** It may be planted, and it may
be stale after a failed run. Authorize on a successful scan of the snapshot you intend to publish,
read from that run's exit status. A guard arm pins this limitation so it stays visible; a passing
arm is evidence of awareness, not of mitigation.

## What a scan says about its allow rows

A scan that finishes prints one line for each row of `_tools/scan_allow.tsv`, with the row's line
number, path, pattern and surface.

A row that hid something says how much:

    scan_gate: exempted by _tools/scan_allow.tsv line 12: 'docs/a.md' 'email' content: hid 2 matching lines

Lines are counted, not matches: a line with two addresses is one, as it is one finding without the row.
For the surface `name` it is always `1 matching path`. When two rows excuse the same match, both are
printed with the same count, because either would do it alone. Such a row stands beside `CLEAN` and
beside findings alike.

An exemption can also outlive the text it was written for, and would later excuse a match nobody
looked at. A row whose match the scan did not find is printed with one of these answers:

  - `STALE`: the pattern was looked for at that path and surface and is not there, or the index has
    no such path, or no pattern of that name can be exempted. This is judged on the match itself,
    before any exemption, so two rows for one match are both live.
  - `not known`: the scan cannot say. The content of the file was not read, the scanner skips the
    path or reaches it only through a link to a directory, the terms list has no term, or the tree is
    a plain directory without that file. The pre-push hook scans such directories, a commit's tree
    and a commit's message, so a missing file is no reason to call a row stale there. A pattern name
    that can never be exempted still is one: no file could make that row live.

A path cell that itself matches a pattern is withheld, and so is a pattern cell that names no
pattern. The line number is always there. For `owner-identity` the answer depends on the terms list
in use: a row that is live with the maintainer's list is stale with another one. The line says so,
and such a row is only to be removed after a scan with the list it was written for.

These lines go to standard output only. They change neither the exit status nor
`scan_report.txt`: a row that exempts nothing hides nothing in this tree, and one that hides something
is a reviewed decision. A status of `1` would also make the hook refuse every older commit that
carries such a row, and no later commit can repair that. A refused scan prints none of them.

**What the pre-push hook shows.** The rows that hid something in a pushed commit, and nothing else of
the scanner's output, because a finding or a refusal can name a path that is itself private. To see
those and the `STALE` rows, run the scan by hand. After the last commit, before its verdict, the hook
prints one line for each different row:

    pre-push gate: exempted by _tools/scan_allow.tsv line 12 of commit <id>: 'docs/a.md' 'email' content: hid 2 matching lines; row used in 3 scanned commit(s)

Each commit is judged by the list in that commit, not by the one in the work tree, and the row can
stand on another line in each. So the line number and the count belong to the commit that is named, the
first one scanned that used the row, which is as a rule the newest. Rows with the same path, pattern
and surface are one row here, also when one list holds the row twice. A byte order mark at the start of a
row is no part of it. If the row was used with one, the line ends with the number of such commits:
`; in 1 of them with a byte order mark at the start of the row`. The commits counted are those
whose scan finished, the rejected ones too. The lines appear when the push is blocked because of a
commit, since that is when somebody looks and the exemption was used all the same. They do not appear
when the hook stops before the last commit (`shallow history`, a submodule, an unreadable object): the
number of commits would be short.

These lines are a report and never decide about a push. When the hook cannot keep or read them for a
commit, on a full disk for example, the verdict is still the scanner's, and one line says for how many
commits they are missing:

    pre-push gate: which exemptions 1 scanned commit(s) used could not be read; they are not shown or counted here. This does not change the verdict.

A list that is not valid UTF-8 refuses the scan with status 2, in a checkout and in a plain directory:
`REFUSED allowlist-not-utf8`.

## Who can read the report

**Every report this scanner publishes is `0600`** — owner read and write, nothing for group,
nothing for other. New report or replacement, whatever the umask masked, whatever stood at the
name before. The report names the class, path and line of every secret found, so it does not get
a default audience.

That rule arrived by correction, and the corrections are worth knowing because every one of them
shipped first:

* An early rule made a new report match whatever an ordinary create in that directory produces.
  Measured: `0644` at the ordinary login umask `0022`, and `0666` inside a `0777` directory at
  umask `0` — readable by every account on the box.
* A later rule preserved the mode of the report being REPLACED, so that replacing a report would
  not change who could read it. But the report being replaced lives inside the tree being scanned,
  and that tree is untrusted: a committed `_reports/scan_report.txt` checks out `0644`, and
  preserving it faithfully republished the findings at `0644`.
* Narrowing that preserved mode to "no other" kept group. A planted `0640` hands the file's group
  the class, path and line of every secret found, and "there was an existing file" is not a
  sharing decision by anyone who matters when that file came out of the untrusted tree.
* Intersecting with the staged file's own mode was meant to let a STRICTER local policy still win.
  Measured: the only thing that reliably flowed in through that intersection was the umask
  removing the OWNER's bits. At umask `0400` the findings published at `0200` — a report its
  reader cannot open, which looks to a human exactly like a scanner that found nothing. Removing
  an owner's own bits from a file that owner still owns enforces nothing, because the uid restores
  them whenever it likes.

So the mode is a constant rather than a negotiation. **A directory policy stricter than `0600` no
longer decides the report's mode.** That is a deliberate reversal of the previous rule, and what
it buys is that a default ACL which would lock the owner out cannot produce findings nobody can
read.

**A RETAINED findings file whose access policy could not be installed keeps its bytes and loses
its reserved name.** Both families of reserved name — `scan_report.unpublished.*` and
`scan_report.superseded.*` — mean "retained evidence, carrying the report's access policy". If the
ACL strip is denied, that policy is not on the file, and treating it as policy-bearing anyway
would report a compliance that was never installed — review measured exactly that. **What follows
differs between the two families, because they are holding different things.**

A QUARANTINED file is the only copy of this scan's findings, and its reserved name would survive
beside a freshly published report and stand in for it. So it loses the name: the bytes stay at the
scanner's staged `.scan_report_` name, which promises nothing.

A SUPERSEDED file is a second NAME for the report that was about to be replaced, and there the
denial **declines the replacement** instead: the findings stay at `scan_report.txt`, where they
already were, and the refusal reaches the caller through the exit status. The policy is installed on the held inode BEFORE any link, so a denial ordinarily means no
reserved name is taken at all (a cold leg measured the earlier order publishing a 0644 report
under a reserved second name for the width of the link). Where the verification after the link
fails even though the narrowing before it succeeded, the reserved name is **kept**,
deliberately. Removing it was this repair's first shape, and it is wrong for a reason
worth stating: a link is a second name only while the canonical name still reaches the inode, and
in a hostile tree it may stop doing so between the link and the removal — at which point giving
the name back destroys the findings. POSIX cannot express "remove this name only if it is not the
last one", so the fix is not a better check. Keeping it costs nothing, because the replacement was
declined: the inode goes on standing at the canonical name, so an ACL on the reserved name is an
ACL already on the report itself. After a successful scan publication the sweep attempts cleanup of
the older entries in both reserved families; newer entries, and entries whose age cannot be read, are
left.

Neither case costs a byte. Preserving evidence outranks labelling it; claiming a policy it does
not have does not.

The mode cap is applied to the inode either way. The cap and the strip have been independent since
the access-policy repair, and a denied strip must not take the cap with it — that is a separate
property from this one, and this rule does not weaken it.

**Any POSIX ACL on the published report is REMOVED, never carried** — whether inherited from the
directory or copied from the report being replaced. Be precise about what that buys, because an
earlier version of this note overstated it: a `chmod` writes the group bits into the ACL mask, so
at `0600` the mask is `---` and a retained named-user entry is already masked to nothing. The
strip matters because the mask is one `chmod` away from coming back — widening the file to `0640`
re-arms every entry, with no ACL visible in anything a reader is likely to inspect — and removing
the entries makes that impossible instead of merely currently harmless.

**The report DIRECTORY loses group and other write.** Directory write permission, not file mode,
is what governs unlink and create, so a world-writable `_reports/` lets any local account delete
an owner-only report and publish its own `CLEAN` at the same path. Group and other keep whatever
read and traverse they had: this narrows who can forge the report, not who can find it. If the
scanner CREATED the directory on this run it also restores the owner's own `rwx`, because `mkdir`
is umask-masked and a directory the scanner cannot write is one it cannot publish into at all. A
`_reports/` that already existed is left with the owner bits its operator gave it.

**The report directory is held OPEN, not looked up twice.** The scanner validates `_reports/`
once, keeps the descriptor, and resolves every later name — the staged file, the canonical report,
the preservation slots, the sweep — relative to that descriptor. Without this, replacing `_reports/`
with a symlink after it was checked redirected the whole publish: review reproduced a findings
report written OVER a file outside the scanned tree, with an outside file deleted by the cleanup
on the way past, while every check inside the scanner still passed because each one re-resolved
the substituted name.

What that does NOT promise: the final rename still takes names, so a writer who can create files
inside `_reports/` can still swap the staged name in the instant before it. The hardening above is
what bounds this — group and other lose write, so the race needs the scanner's own uid, and an
attacker with that already owns the tree.

There is deliberately no sharing opt-in. If you need a report readable by another account, copy it
out of the staging tree to a location you control, rather than asking the scanner to publish it
wider.

## Reserved filenames in `_reports/`

These names belong to the scanner, which SWEEPS them after a successful publication — those older
than the report that publication staged; a newer entry, or one whose age cannot be read, is left —
regardless of who wrote them:

    scan_report.txt
    scan_report.superseded.txt
    scan_report.superseded.1.txt  …  scan_report.superseded.7.txt
    scan_report.unpublished.txt
    scan_report.unpublished.1.txt  …  scan_report.unpublished.7.txt

The numbered names became scanner-owned when the preservation slot was widened from one name to
eight. Gate review measured an ordinary pre-existing file at `scan_report.superseded.1.txt` being
destroyed by a clean scan. A filename does not establish provenance, so the reservation is stated
here rather than assumed — do not keep anything you care about at these names.

**One narrow case writes a COPY rather than the file itself.** If the staged name stops naming
the staged inode — a concurrent unlink or replace — no name reaches those bytes any more, and the
descriptor this scanner holds is the last reference to them. Linking the inode back into the tree
is not possible at that point (measured: the descriptor-directory path returns `ENOENT` once the
link count is zero), so the bytes are READ through that descriptor and written to a fresh
temporary name, which is linked to a reserved name only once the policy has been installed on it
and verified. That copy is a different inode carrying the same findings. It is kept even if its
ACL strip is denied — the alternative is destroying the only remaining copy to avoid mislabelling
it, and evidence outranks labelling — but in that state it stays under the temporary prefix and
takes no reserved name (the leftover paragraph under the limits below says why; an earlier
version of this paragraph said the reserved name was taken anyway, and an executed review on
5850e01 measured that it is not). The mode is set through the descriptor regardless, so such a
file is at `0600` with its ACL entries masked to nothing WHEN THAT CHMOD TAKES — it is not verified
afterwards, and the helper that sets it says so: a leftover whose `fchmod` failed under a umask that
masks owner read stays at 0200, unreadable to its owner. Best effort, stated as best effort.

`scan_report.unpublished.txt` is where a FINDINGS report goes when the publish could not
complete — a FIFO or a foreign-owned file at the report name, a group that cannot be preserved, a
mode the filesystem will not verify. Those failures used to delete the staged findings, and the
refusal written next carries only an error class, never the hits, so the evidence that the tree
contained secrets was lost at exactly the moment it mattered. A staged CLEAN is NOT kept this way:
it is not evidence, and a file saying CLEAN beside an exit status of 2 tells a reader this tree
passed. The kept file is `0600` like any other report, and the next successful publication removes
it along with the preservation slots.

There are eight of those names for the same reason there are eight preservation slots. One name
can be OCCUPIED — by a populated directory that is not the scanner's to remove, or by an EARLIER
run's kept findings — and review measured both failures: an operator's directory at the name cost
a run its hits, and a replacing rename destroyed the previous run's. The names are now claimed
exclusively and never overwritten. If every one of them is unavailable, the staged temporary
holding the findings is LEFT IN PLACE under the scanner's reserved `.scan_report_` prefix rather
than deleted; a leftover temporary holding real evidence is better than no evidence.

A preserved copy is a HARD LINK to the report being replaced, not a duplicate of it, and the
scanner narrows that inode to owner-only — otherwise preservation would keep exactly the exposure
the owner-only publish was closing. Narrowing an inode narrows EVERY name for it. Two of those
names are the scanner's own and deliberate, but if you have hard-linked a findings report to
somewhere outside `_reports/`, that alias is narrowed too. So: this tool will restrict the
permissions of a file it did not create, if that file shares an inode with a findings report
inside the tree you asked it to scan. It only ever moves in the narrowing direction, one `chmod`
undoes it, and the alternative is republishing the findings to whoever holds the other name.

## What this scanner does NOT promise

Several rounds of adversarial review converged on a set of claims that were wider than anything in
this position can deliver. They are stated here as limits rather than quietly left as bugs,
because an overstated guarantee is worse than an absent one.

**A held descriptor pins an inode, not a place in the tree.** The scanner opens `_reports/`,
validates it, and performs every later operation against that descriptor — which stops the name
being re-resolved through a symlink. It does NOT stop the directory itself being renamed. Review
moved the hardened directory outside the supplied root between validation and publication and the
report was written into it, still owner-only, still the directory that was checked, now somewhere
else. **Precondition: the staging tree and its ancestors must not be writable by anyone you are
defending against.** Hardening `_reports/` to 0700 does nothing about a 0777 directory above it,
and this tool does not modify ancestors it was not asked to create.

**Findings are protected from a REFUSAL, not from a later clean scan.** A refusal does not replace a
findings report without preserving it first — with one reproduced exception: where a concurrent
process running as the same user substitutes the canonical name between the preservation and the
replace, the refusal can replace a report it never preserved. That schedule is documented under the
concurrency limit below, where review reproduced five of them. But a SUCCESSFUL scan ends the generation: it
publishes its own result and sweeps the reserved names, including preserved findings from an
earlier run. Running the scanner again on a cleaned tree therefore discards the previous run's
evidence, deliberately — a report directory describes one scan, not a history. If you need the
history, copy it out.

**Preservation capacity is finite.** There are eight preservation names and eight quarantine
names. If every one is occupied by something the scanner may not remove — a populated directory,
a file owned by somebody else — preservation fails, and the scanner then declines to replace the
findings rather than destroying them. That is the safe direction, but it means a planted set of
names can stop the report being updated. Occupancy is a denial of service against publication,
never a way to make the scanner destroy evidence.

**Findings the scanner cannot write anywhere go to the ERROR STREAM instead.** Every failure
before the report is staged — `_reports` is a symlink, a regular file or a FIFO; the directory
cannot be created, hardened or held; the stage itself cannot be made, or the mode on it reads as
reachable by group or other, which this scanner refuses to write findings into — happens while this
run's findings exist only in memory. Wider means exactly that: a stage that reads back NARROWER than
owner-only is not a confidentiality failure and is written to, where an earlier inequality to 0600
refused it and cost the run its report file. The
refusal writer that runs next receives the exception and never the hits, and under an unusable
`_reports` it declines to write at all, so the operator used to get a path complaint and nothing
else, beside an exit status of 2 and whatever was planted at the report name. Those runs now name
the findings on the error stream — the class, the pattern and the path and line, capped at forty as
the success path is. A run with no findings prints nothing. What that stream does NOT carry is the field naming which
ARM fired. **A PATH, though, is printed in full — on that stream, on the standard one, and in the
report body — and the name arm matches secrets and identities in paths.** So a finding whose surface
IS the filename prints the matched value as part of its own location, and withholding a separate
value field buys nothing there. This document and the module header both used to say values are
never printed, flat, and that sentence was false in exactly that case. No separate VALUE FIELD is carried by either stream, because none is captured: every hit this
module builds fills that field with the literal "content" or "name". A matched value can still reach
the output as part of a printed path, exactly as described above — that is the one case, and
withholding the value field does not cover it. This document used to describe the successful run as printing the matched material and the
error stream as withholding it, and neither half was true; this one is reached by failing, an adversary decides when it is
reached by making a report impossible to write, and the error stream is a descriptor this scanner
did not choose, cannot inspect, cannot narrow and cannot name. What and where stops a publication
just as hard and sends the operator to the same place. One consequence is deliberate: a write to
the error stream can wait if that stream is a pipe nobody drains — the one place this tool will
wait on a peer, chosen because dropping the findings to avoid waiting is the failure this
paragraph exists to close. Once the report IS staged the bytes are on disk under a name the
scanner controls, and a later failure retains them there rather than printing them — so a failure
that KEEPS a non-empty leftover prints nothing, because the findings are not nowhere. The one
exception is the case that motivated all of this: if every retention path has been tried and the
held inode has no name left, the close about to happen is the last reference, and the findings are
named on the error stream instead of dying silently. That question is asked of the descriptor
itself, immediately before the close, and a link count that cannot be read counts as none — a
duplicate on an already-failing run is cheaper than a loss.

**A directory this tool CREATES gets both of its inherited POSIX ACLs removed, best effort.** A
parent carrying a default ACL hands the new `_reports` directory an access entry and a default one,
and the mode work — closing group and other write, restoring owner bits — removes neither. The
default is the one that matters, because it is handed on to every file created inside, which is how
a report acquired entries nobody chose. Both are now stripped, and only on a directory this call
actually made: one it merely found is not its to change. Where the removal is DENIED the entries
stay, exactly as they may on a kept leftover, and a directory at 0700 masks them to nothing until
someone changes its mode.

**"Never raises" means never raises an error. It does not mean uninterruptible, and "never
blocks" is a bounded claim.** The refusal writer will not let its own failure displace the failure
it was called to report. The error-stream emission above now holds the same boundary, where it used
to swallow a cancellation delivered mid-print along with everything else. It does not catch
`KeyboardInterrupt` or `SystemExit`, and it should not:
a cancellation is not a refusal to report, and swallowing one would be a different defect. The same holds for the rescues that run in cleanup: a cancellation inside the narrowing reaches the re-check, and a cancellation inside the re-check or the copy-out itself is the one interrupt no further code can stand behind — at that point the bytes are on disk only if a stage already holds them.
The same shape applies to an error that is not an I/O error at all: a `MemoryError` or a
`RecursionError` raised inside the copy-out's stream is not caught by its I/O handlers. It leaves
the copy-out with whatever reached the stage kept under the temporary prefix, and when it leaves
through `write_report`'s own failure handler, that handler's re-ask of the descriptor it holds
does not run and the close that follows frees a source whose name was already taken (executed
review, c3f5bb3). As for a cancellation, a partial stage is what stands behind it.

On blocking, the precise statement: this path opens nothing that can wait for a peer — every open
that could meet a FIFO carries `O_NONBLOCK` or is `O_PATH` — and it renders no arbitrary object.
It used to call `str()` on the refusal it was handed, which review showed is unbounded: an
exception whose `__str__` never returns cannot be caught, because catching handles raising and
not waiting. Classification now reads a validated reason code the refusal carried from its own
raise site. What remains is ordinary synchronous filesystem latency, which no user-space tool can
promise away.

**A CONCURRENT WRITER IN THE REPORT DIRECTORY BEATS EVERY CHECK IN THIS TOOL.** This is the
widest limit here and the one that bounds several of the others, so read it before relying on any
promise above. The scanner checks a name and then acts on it — preserves, replaces, unlinks — and
between those two instants another process running as the same user can rename a different file
onto that name. Review reproduced five such schedules. The refusal can replace a canonical report
it never preserved, because the report it preserved was superseded after preservation and before
publication. A classification can describe one inode while the reserved name it was read through
holds another. Quarantine can establish custody by linking and then remove the source after that
custody has been moved out from under it. In each case the loss is caused by a rename the scanner
never sees, acting on a name the scanner believed it had just inspected.

**No amount of re-checking fixes this, and adding one would be the wrong repair.** Another `lstat`
before the destructive call only narrows the interval; the review that found these was explicit
that "adding one more lstat or deleting an uncertain reserved name would repeat the same failure
class". What a check CAN do is remove the cases that need no adversary, and two of those were
closed rather than documented: the refusal writer no longer unlinks the canonical name at all, and
a successful scan's sweep no longer removes a reserved file created after this run staged its own
report. What remains needs a writer who is actively substituting names — and how many
substitutions it takes is stated: the scanner copies a held inode out at most once and rescues
that copy at most once more, so a writer who takes the staged name and both copy-stage names has
defeated THAT CHAIN on the third. It does not follow that it has defeated the scanner: past that
point every answer in the chain is False, but the descriptor `write_report` itself holds is still
open, and its handler's ask reaches the copy-out again with the depth it started at rather than the
bound the chain reached — so another copy may be attempted, subject to that copy-out's own
preconditions (a descriptor directory, a readable source, a creatable name), none of which this
count establishes either way. The sentence used to end "wins on the third one", which stated an
outcome the depth checks do not support (two reviewers disagreed on the direction), and a preservation or stage
cleanup that reached the bound closes what it holds (cold leg, 2fb1625).

Two more things were measured after that paragraph was written, and both belong here. First, the
scanner no longer links by name for an inode it HOLDS: every reserved name it creates from a held descriptor is made through the
descriptor directory (`linkat` on `/proc/self/fd/N`, the documented unprivileged form), which
attaches the inode the scanner holds or fails — it cannot attach something a writer put at the
name in between. That closes the "reserved name holds a decoy" family for those names. No link by name remains anywhere in this module: the sentence that followed here described
preservation's first link as the one exception, and at this commit that link is made from a held
descriptor bound by identity, like every other. The closure below is therefore wider than it used to
claim. What was preservation's first link of the canonical name into a slot, which is then re-opened and compared with the inode preservation recorded; a slot that is not that inode declines the whole operation. It does not close
the replace: `os.replace` still acts on the canonical NAME. Review reproduced the gap that left:
preserve report A, substitute a new findings report B at the canonical name while the refusal is
being staged, and the refusal replaced B — a report the scanner never preserved. A guard for A
cannot authorize deleting B, so the guard now names what it authorizes: preservation records the
identity of the canonical inode it classified (or its confirmed absence), and the replace is
refused when the name no longer reaches that inode. That closes substitution BY NAME between
preservation and the re-check. It does not cover a writer that rewrites the SAME inode in place
after it was classified — an inode identity is not a content stamp — and it does not cover the
interval between the re-check and the rename itself, which is the same one-syscall gap as before.
Second, the one-syscall
primitive that would close the replace as well exists — `renameat2(2)` with `RENAME_EXCHANGE`,
which swaps two names atomically so the old inode is never nameless — and is not used here yet;
adopting it is a platform decision (Linux ≥ 3.15, filesystem support probed at runtime, a small
`ctypes` shim because `os.replace` exposes no flags) and is recorded as the next step rather than
claimed.

Also not a concurrency limit: **the access-policy guarantees are for POSIX-ACL filesystems with the
xattr API.** Where that API is absent the scanner cannot verify that a preserved copy carries no
ACL, so it answers "not verified": a stale CLEAN is still replaced by a refusal, but a FINDINGS
report is never replaced there — it is left standing, unnarrowed beyond its mode, which is the safe
direction. One preservation slot is used per distinct report by any one run, never more — but a slot is not the
same thing as a reserved NAME, and the bound is on slots. A preservation whose held descriptor has to
be rescued sends those bytes through the same copy-out the staged paths use, which takes a name from
the unpublished family. So a previous-generation report CAN appear under `scan_report.unpublished.*`,
a family this document otherwise describes as holding only this run's staged findings, and one
preservation can consume a name from each family for the same inode; two runs preserving the same report at the same moment can each take one, which is the concurrent same-UID writer limit above — what that costs is slot capacity, never the findings.

**The by-descriptor rescue needs a descriptor directory and a creatable temporary name.** When a staged or held name has stopped naming the bytes the scanner holds, the last resort copies them out through `/proc/self/fd/N` (or `/dev/fd/N`) into a fresh temporary name. On a system with neither directory, or when no temporary name can be created, that copy cannot be made, the function says so by answering False, and the close that follows frees the descriptor's inode. That, and a source the descriptor cannot read back (a read or write error before the first byte lands), are two of the ways bytes this scanner held are not on disk afterwards — a cancellation inside the re-check or the copy-out itself, and a `MemoryError` or `RecursionError` raised inside the copy-out's stream, are others, both named earlier in this document (the scanner's own stages are opened for reading, so a stage is read back from the descriptor it holds even when the reopen by mode is refused; a path-only descriptor still needs the reopen); they are stated here because two comments used to read as if the copy-out were unconditional, and this paragraph first said "the one case", then "the two cases", and was still counting short. The same directory is how the ACL strip reaches a held descriptor, so without it a kept leftover stays at mode 0600 with any inherited entries masked rather than removed, and quarantine takes no reserved name at all (an executed review measured both on a module with the directory unset). Preservation links through the same directory since an earlier revision, so without it a stale FINDINGS report is not preserved and therefore not replaced. The access-policy install strips through it as well, so on a platform that has the xattr API but no descriptor directory no refusal lands at the canonical name at all — not even over a stale CLEAN. The report directory is not necessarily as it was found: the hardening that runs before the refusal writer may already have changed it, and only the refusal itself is missing; the safe direction, at the cost of the refusal being visible only in the exit status. Where the xattr API is absent too there is nothing to strip, and a refusal still replaces a stale CLEAN there (an earlier check caught the previous sentence claiming otherwise).

Also not a concurrency limit: **a leftover whose ACL strip was denied keeps its inherited entries.**
Findings the scanner could not publish or reserve are left under the temporary `.scan_report_*`
prefix, narrowed as far as it can — mode 0600, so any inherited named-user or named-group entry is
masked to nothing. A strip that was DENIED cannot be redone here; those entries stay on the inode,
one `chmod` away from being live again. That is exactly why a reserved name (which asserts the
policy) is never taken in that state, and why the leftover claims nothing.

Third, and not a concurrency limit: **nothing here is fsync'd.** The stage is written, linked and
renamed with ordering guarantees only. A power loss or crash between the rename and the
filesystem's own commit can leave the previous report, an empty report, or no report — whatever
the filesystem's crash semantics give a rename-over. Durability of the report is not promised.

**Precondition, therefore: the report directory must not be writable by anyone you are defending
against, and no second writer should be publishing into it concurrently.** The scanner hardens
`_reports/` to `0700` on creation, which covers group and other. It cannot cover another process
running as YOU — a second scanner instance, a script tidying the tree, an editor writing through
a temporary file. Serialising those is the caller's job; a lock this tool took would be advisory
and a non-cooperating writer would ignore it.

**These gates are STAGING-side, not CI.** Public CI runs the hermetic suite, the guard layer,
`ref_gate.py` and `readme_guard.sh` only. `wall_check.py` and `scan_gate.py` run here, before a
batch is pushed — that is the point: a secret is caught before it lands, not after. `wall_check.py`
additionally reads the provenance ledger at `_reports/provenance.tsv`, which is gitignored and
deliberately NOT published (it can record private source paths). A fresh clone lacks that ledger
until a maintainer performs reviewed preparation for copy-in or an in-repository release under
[Instance policy and external archive paths — In-repository provenance](guard/README.md#in-repository-provenance).
The tool is present in a clone; the private preparation evidence is not.

Two scanners ship in this repo, and they do not have the same reach. guard/scrub_arm.py reads the
bytes of each file (UTF-8, then UTF-16 in both byte orders when NUL bytes are present, then
latin-1) and picks up the printable ASCII runs inside genuinely binary bytes; _tools/scan_gate.py
reads the same bytes and decodes them as UTF-8 with errors ignored, and ALSO as UTF-16 and UTF-32 in
both byte orders — with a BOM, strictly, and without one at offset zero. A wide-encoded payload is
NOT invisible to it: this document said it was, and a probe reported a UTF-16-LE-with-BOM key and a
UTF-16-BE-no-BOM key alongside the plain control (guarantee inventory, 3adf105, re-measured here). On four of the five surfaces the two scanners agree:
contents: covered; filenames and paths: covered by the name arm, as a separate case from
contents; compressed payloads: NOT covered (bytes are read as stored); git history: NOT covered. They differ on binaries only in how much is promised: guard/scrub_arm.py covers the printable ASCII
runs inside them deliberately, and _tools/scan_gate.py covers them OPPORTUNISTICALLY — dropping
invalid bytes keeps the ASCII runs, and a key embedded between NUL bytes in an ELF-shaped file was
reported by it. What is not covered, and is the honest statement, is arbitrary extraction and
embedded text at arbitrary offsets: a preceding byte that forms a valid UTF-8 lead can swallow the
run that follows it. This document used to say "NOT covered", which sent an adopter to the other
scanner for a surface this one already reaches.
One more limit belongs with these, and it used to be a hang rather than a limit: an entry in the
scanned tree that is not a regular file is opened without blocking, identified from the descriptor,
and SKIPPED. Before that, a FIFO planted anywhere under the staging directory made the scan itself
wait for a writer and never return — the blocking statement further up is about the refusal path and
never covered the scan. Nothing publishable is lost by the skip, since a tree cannot carry such an
entry as content.

A symbolic link to a directory is content: git stores the text of its target. The scan of a plain
directory therefore scans the name of the link and that text, as the scan of an index does, and
nothing behind the link. When `_tools` itself is such a link, the allow list behind it exempts
nothing, in both. The scan of a plain directory still reads that list and refuses the tree when the
list does not parse; the scan of an index does not look at it. When only the list itself is a link,
the scan of a plain directory exempts nothing too, and the scan of an index refuses the tree: it
finds the text of the link there, which is no row. A link whose name is one of the
skipped directories, such as `node_modules`, is skipped in both. Until this was added, a private
value in the name of such a link passed the scan of a plain directory, which is the one the pre-push
hook runs. A link to a file still differs between the two: a plain directory gives the bytes of the
file it leads to, an index the text of the target.

On git history neither scanner reaches: each scans one tree, so a value removed in a later commit
is still published by the earlier one. ref_gate.py is the instrument for that surface.

## Nine commit hashes in this history are not the ones its own comments cite

Comments in `_tools/scan_gate.py`, in `guard/fd_ownership_check.py` and in this file name the
commit that settled a thing — `(team review, df87c71)`, and others like it. Nine of those hashes
name commits that no longer exist, and this section is how a reader resolves them.

Before the first publication, the scanner was run against the repository that contains it — which
had never been done — and it refused: five arms in the publication suite had written a key-shaped
documentation example as one contiguous literal, and `guard/hooks/pre-push` scans the archived
tree of every commit in a push range, so the refusal covered eight commits rather than one tree.
An exemption added at the tip would not have reached them: the allowlist is read from the tree
being scanned. The literal was split across a concatenation in each of the eight — the convention
the publication suite's own header already states, and which a later arm in it already used — so
the value handed to the code under test is unchanged and only the source spelling moved. That
changed those eight hashes and the one commit that followed them: nine in all, out of the
seventy-five commits the outgoing range held at that moment, with the other sixty-six untouched.
This note is a later commit and is not among either number. Every tree in the range passes the
gate. The counts are given with the moment they belong to because a reviewer read the earlier
wording against a range that had since grown and found two of its numbers irreconcilable.

| cited as | now |
| --- | --- |
| `8c2ca89` | `8f164cd` |
| `3adf105` | `3b04cb4` |
| `4e044e6` | `157dd41` |
| `c0917eb` | `b2eb579` |
| `df87c71` | `13cfa73` |
| `169e8de` | `240b06b` |
| `51a4686` | `b2fa02f` |
| `a890af9` | `6f74d4d` |
| `ff7b1d3` | `4ccf83e` |

The rewrite happened once, before anything was published, and is recorded here rather than left
for a reader to discover as a dangling reference. Nothing else in the range was rewritten.
