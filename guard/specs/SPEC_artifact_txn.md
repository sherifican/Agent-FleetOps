# SPEC — artifact_txn.py (a transaction for artifacts that mutate in place)

Status: Implemented. The transaction stages, replaces and rolls back files.

Write the file COMPLETELY at `../guard/artifact_txn.py`.

## Why this exists

`VIDEO_RESEARCH_HUB.html` is a 1.9 MB artifact that is spliced in place, card by card, and is not under
version control. A splice has already overwritten a prior card with no history and no way back. Every
other guard here is about DETECTING a problem; this one is about SURVIVING one.

The shape, lifted from a sibling system's update transaction:

    stage to <file>.dl.tmp  ->  verify it THERE  ->  snapshot the live file to <file>.prev
    ->  atomic replace  ->  on any failure, restore every already-committed file from .prev

Verifying the staged copy rather than the live file is the point: a bad write is never allowed to become
the live artifact, so there is nothing to recover from in the common case.

## Public interface

    class TransactionError(Exception): ...

    class Transaction:
        def __init__(self, *, tmp_suffix=".dl.tmp", prev_suffix=".prev"): ...
        def stage(self, path: str, content: str) -> None
        def verify(self, path: str, validator) -> None
        def commit(self) -> list[str]
        def rollback(self) -> list[str]
        def __enter__(self) -> "Transaction"
        def __exit__(self, exc_type, exc, tb) -> bool   # returns False (never swallows)

`validator` is `Callable[[str], bool | str]` receiving the STAGED content. Return True (or "") for ok;
return False or a non-empty string to fail, where the string is the reason. Any exception it raises is
a verification failure with that exception as the reason.

## Semantics

**stage(path, content)** — writes `content` to `path + tmp_suffix`. Multiple stages of the same path
overwrite the staged copy. Staging alone never touches the live file. Parent dir must exist; if not,
raise TransactionError immediately (fail before any live file is at risk).

**verify(path, validator)** — reads the STAGED copy and runs the validator. On failure raise
TransactionError naming the path and the reason. Verifying a path that was never staged is a
TransactionError, not a silent pass — an unverified file that looks verified is the failure mode this
whole subsystem exists to prevent.

**commit()** — for every staged path, in a deterministic (sorted) order (a repeated path: below):
  1. if the live file exists, copy it to `path + prev_suffix` (copy, not move — the live file must stay
     readable until the moment of replacement), and copy the live file's permission bits onto the
     staged tmp — `os.replace` hands the live path the TMP's mode, so an executable rewritten through
     the transaction would otherwise lose its `+x` silently. A path with no live file keeps the
     process default (umask); the transaction invents no mode.
  2. `os.replace(tmp, path)` — atomic within a filesystem, so a reader never sees a partial file
Returns the list of committed paths. If ANY step raises, immediately roll back everything this
`Transaction` has committed so far, earlier commits included; remove tmps; raise TransactionError.

**rollback()** — returns each committed path to its state before the commit and removes staged tmp
files: a path that existed is restored from its `.prev`, content and mode; a path that did not is
DELETED. Returns the list of restored paths. Rollback must be safe to call twice.

**Context manager** — `__exit__` rolls back if an exception is propagating OR if `commit()` was never
called. Leaving the block without committing must NOT silently leave staged files lying around.
It returns False so the original exception still propagates (the one exception is an incomplete
rollback, below): a transaction that swallows the error it rolled back for is worse than no transaction.

**Which file a path means.** `stage()` pins the file to one absolute path: the real directory as it is at that
moment, and the last name as given. Every later step uses it, so changing the working directory afterwards
moves nothing. Another spelling of the same file is that file: staging `a.txt` and then `./a.txt` stages it
twice. `verify()` takes the file its path names now, or else the one staged file that was given in the same
spelling before the working directory changed. Return values and messages use the caller's latest spelling. A
scratch file, which the caller never named, is shown by its absolute path.

**Names in one transaction.** A file uses three names: its path, `path + tmp_suffix` and
`path + prev_suffix`. `stage()` raises `TransactionError`, before it writes anything, when one of the three is
already one of the three of another file that this `Transaction` has staged or committed, in either order.
The pinned paths are compared. A file that is not part of the transaction is not looked for: `stage()`
overwrites what is at the tmp name.

**After a successful commit** the `.prev` files REMAIN on disk. They are the one-step history the hub
never had. Tmp files are removed. Staging again is allowed, because one `Transaction` may commit more than
once. If the block is left without an exception, a file staged after the last commit is not committed: its tmp
file is removed and nothing that was committed changes. A tmp file that cannot be removed raises
`TransactionError` naming it. Without a `with` block, the next `commit()` or `rollback()` deals with it.

**How rollback decides and restores.** `commit()` records, per path, whether the live file existed. That
record decides between restore and delete; the presence of a `.prev` does not, because an older
transaction may have left one. A restore copies `.prev` to a new file in the same directory, created
exclusively under a name that did not exist, and then uses `os.replace`. So the live path is never
written in place, no other file is used as scratch space, and `.prev` stays on disk. If a path existed
and its `.prev` is gone, that restore fails and the live file stays as it is. A delete is a direct
unlink: only "not found" counts as absent, and any other error is a path that was not returned.

**Committing one path more than once.** The first commit of a path by a `Transaction` writes `.prev`
before the live replace, so a `.prev` that cannot be written stops it with the live file untouched. In a
later commit of that path, rollback still depends on the `.prev` and the record of the commit that
landed, so the order is: copy the live file to a new scratch file, replace the live file, put the scratch
file in place as `.prev`, update the record. If any of these fails, the path goes back to its state
before the last commit of it that finished. Once the later commit of the path has finished, its `.prev`
and record count, and rollback takes that path back one step only.

**When a path cannot be returned.** Rollback still tries every other committed path and every staged tmp
file. It then raises `TransactionError` naming each path that was not returned to its earlier state and
each tmp or scratch file that was not removed, chained from the first error. A path left behind keeps
its whole committed content and its `.prev`. Another `rollback()` retries only what is left and returns
the paths it restored; `commit()` is refused from then on. When `commit()` started the rollback, its
`TransactionError` names the commit failure as well as the paths left, and is chained from the commit
failure.

Leaving a `with` block on an exception rolls back, again if `commit()` already did. If that is incomplete:

- an ordinary exception is replaced by a `TransactionError` naming both, chained from it;
- the `TransactionError` from this `Transaction`'s own `commit()` stays, and its text is brought up to
  date: it names only what is still left, or only the commit failure if nothing is;
- an exception that is not an `Exception` (`KeyboardInterrupt`, `SystemExit`) leaves unchanged, with the
  incomplete-rollback text added as a note. Python does not print notes when `SystemExit` ends a program.

**A `.prev` left by an older transaction:**

| Live file at commit | After a successful commit | After a rollback |
|---|---|---|
| exists | overwritten with the content and mode the live file had just before this commit | stays as this commit wrote it, equal to the restored live file; the older content is not brought back |
| does not exist | unchanged, so it does not describe the state just before this commit | unchanged; the live path is absent again |

## Fault table

What is on disk after each fault. "Not covered" means the module makes no promise.

| Fault | Outcome | Shown by |
|---|---|---|
| Validator fails | Live files untouched, no `.prev` written. The staged tmp is removed by `rollback()` or on leaving the `with` block. | `test_failed_verification_leaves_the_live_file_untouched`, `test_leaving_the_block_without_committing_cleans_up` |
| A snapshot or replace raises in a path's first commit | Paths already replaced go back to their earlier content and mode, or are deleted if they did not exist. The failing path's live file was not replaced. Its `.prev` may be new or incomplete. Raises `TransactionError`. | `test_failed_commit_does_not_bring_back_a_file_deleted_before_it`, `test_control_first_commit_fails_before_the_live_replace_when_prev_cannot_be_written` |
| The same `Transaction` commits a path again, and the snapshot, the live replace or placing the new `.prev` fails | The path goes back to its state before the last commit of it that finished, from that commit's `.prev` and record. That `.prev` is not touched. Raises `TransactionError`. | `test_second_commit_whose_snapshot_is_torn_returns_to_the_first_state`, `test_second_commit_whose_live_replace_fails_returns_to_the_first_state`, `test_second_commit_whose_new_prev_cannot_be_placed_returns_to_the_first_state` |
| The live file and its older `.prev` are both read-only | The next `Transaction` cannot overwrite that `.prev` and fails as a snapshot failure (not when run as root). | `test_control_a_read_only_older_prev_stops_a_new_transaction` |
| An exception after `commit()`, inside the `with` block, and rollback completes | Same restore for every committed path; the original exception propagates. | `test_control_a_complete_rollback_lets_the_original_error_through` |
| The same, and rollback is incomplete | An ordinary exception is replaced by a `TransactionError` chained from it. `KeyboardInterrupt` and `SystemExit` leave unchanged, with a note. | `test_leaving_the_block_names_both_the_error_and_the_path_left`, `test_an_incomplete_rollback_does_not_replace_an_interrupt_or_an_exit` |
| `commit()` in a `with` block leaves paths behind, and leaving the block returns some or all of them | The error names the commit failure and only what is still left. | `test_the_error_that_leaves_the_block_describes_what_the_second_rollback_left` |
| A restore or delete fails during rollback | That path keeps its whole committed content and its `.prev`. Every other path is restored and staged tmp files are removed. Raises `TransactionError` naming the paths left, and the commit failure if there was one. `rollback()` retries only those paths. | `test_explicit_rollback_continues_past_a_failed_middle_path`, `test_failed_commit_continues_past_a_failed_middle_path`, `test_a_failed_delete_of_the_middle_path_does_not_stop_the_others` |
| A committed path or a tmp cannot be looked up, for example in a directory without access | Counts as not returned or not removed, never as absent. | `test_a_directory_without_access_does_not_make_its_files_absent` |
| A file is staged after the last `commit()` and the `with` block ends without an exception | Its tmp file is removed. Committed files, their modes and their `.prev` stay as they are. | `test_a_file_staged_after_the_commit_is_cleaned_up_and_nothing_else_changes` |
| The same, and that tmp cannot be removed | Raises `TransactionError` naming the tmp. The commits stay. | `test_a_late_tmp_that_cannot_be_removed_is_named_and_the_commit_stays` |
| A path is staged whose tmp or `.prev` name belongs to another file of the transaction, or the reverse | `stage()` raises `TransactionError` naming both and writes nothing. Inside a `with` block that error rolls back like any other. | `test_a_name_another_file_of_the_transaction_uses_is_refused_before_anything_is_written` |
| The working directory changes after a relative path is staged or committed | Commit, rollback and cleanup act on the file in its own directory. A file of the same name in the new directory is not touched. | `test_a_chdir_does_not_move_a_relative_path` |
| A staged tmp cannot be removed during rollback | Everything else is still restored and removed. Raises `TransactionError` naming the tmp; `rollback()` retries it. | `test_a_tmp_that_cannot_be_removed_is_named_and_the_others_are_removed` |
| The copy for a restore fails, and so does removing that copy | Both errors are named, with the path and the scratch file. `rollback()` retries both. | `test_a_failed_copy_and_a_failed_removal_of_that_copy_are_both_named` |
| Another file has the tmp name when a path is restored | It is left alone. `stage()` still overwrites that name. | `test_a_restore_leaves_another_file_at_the_tmp_name_alone` |
| `.prev` of an existing file is removed before rollback | Counts as a failed restore; the live file is not deleted. A retry works only once the `.prev` is back. | `test_a_missing_prev_is_not_read_as_a_file_that_never_existed` |
| The process is killed during `commit()` or `rollback()` | Not covered. Each live file is whole, old or new, but the set can be mixed and tmp or scratch files can remain. Nothing on disk records which paths were replaced. | |
| `KeyboardInterrupt` or another non-`Exception` during `commit()` | The `with` block rolls back the paths recorded as committed. A path replaced for the first time just before the interrupt can be missing from that record and then stays new. Outside a `with` block nothing is rolled back. | `test_control_an_interrupt_during_commit_rolls_back_only_what_was_recorded` |
| Power loss | Not covered. Nothing is synced to disk, so no durability is claimed. | |
| Another process writes the same paths | Not covered. There is no lock. | |

## Hard rules

- Never write to the live path except via `os.replace`. No `open(live, "w")` anywhere, and no copy
  onto the live path; this holds for rollback as well as commit.
- Deterministic ordering everywhere, so a failure mid-commit is reproducible.
- Text is written UTF-8 with `newline=""` so line endings survive round-trip unchanged. A tool that
  silently rewrites line endings has already cost a sibling system a false regression hunt.
- No network, no clock in the committed content.
- A rewrite preserves the target's permission bits: a 0755 target is still 0755 after commit
  (0644 and 0700 likewise). The red case is real, not hypothetical: tmp+replace hands the target
  the tmp's default mode, and executables rewritten through such a transaction lose `+x`.

## Verification

Gate: `../guard/tests/test_artifact_txn.py`, `../guard/tests/test_artifact_txn_mode.py` and
`../guard/tests/test_artifact_txn_rollback.py` — do NOT edit them. The mode gate's red
demo is mutation TX1 in `../guard/mutation_harness.py` (drop the chmod line; the gate must go red).

    cd .. && python3 -m pytest guard/tests/test_artifact_txn.py guard/tests/test_artifact_txn_mode.py \
        guard/tests/test_artifact_txn_rollback.py -q

Must be fully green. Do not finish on red.
