# SPEC — artifact_txn.py (a transaction for artifacts that mutate in place)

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

**commit()** — for every staged path, in a deterministic (sorted) order:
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
It returns False so the original exception still propagates (one exception below): a transaction that swallows the error it
rolled back for is worse than no transaction.

**After a successful commit** the `.prev` files REMAIN on disk. They are the one-step history the hub
never had. Tmp files are removed.

**How rollback decides and restores.** `commit()` records, per path, whether the live file existed. That
record decides between restore and delete; the presence of a `.prev` does not, because an older
transaction may have left one. A restore copies `.prev` to `path + tmp_suffix` and then uses
`os.replace`, so the live path is never written in place and `.prev` stays on disk. If a path existed and
its `.prev` is gone, that restore fails and the live file stays as it is. If one `Transaction` commits the
same path more than once, the latest commit's record and `.prev` count, so that path goes back one step.

**When a path cannot be returned.** Rollback still tries every other committed path and every staged tmp
file. It then raises `TransactionError` naming each path that was not returned to its earlier state and
each tmp that was not removed, chained from the first error. A path left behind keeps its whole committed
content and its `.prev`. Another `rollback()` retries only what is left and returns the paths it restored;
`commit()` is refused from then on. When `commit()` started the rollback, its `TransactionError` names the
commit failure as well as the paths left, and is chained from the commit failure. When leaving a `with`
block on an exception, an incomplete rollback raises `TransactionError` naming both, chained from that
exception, instead of letting the exception through alone.

**A `.prev` left by an older transaction:**

| Live file at commit | After a successful commit | After a rollback |
|---|---|---|
| exists | overwritten with the content and mode the live file had just before this commit | stays as this commit wrote it, equal to the restored live file; the older content is not brought back |
| does not exist | unchanged, so it does not describe the state just before this commit | unchanged; the live path is absent again |

## Fault table

What is on disk after each fault. "Not covered" means the module makes no promise.

| Fault | Outcome |
|---|---|
| Validator fails | Live files untouched, no `.prev` written. The staged tmp is removed by `rollback()` or on leaving the `with` block. |
| A snapshot or replace raises during `commit()` | Paths already replaced go back to their earlier content and mode, or are deleted if they did not exist. The failing path's live file was not replaced. Its `.prev` may be new or incomplete. Raises `TransactionError`. |
| The live file and its older `.prev` are both read-only | The next commit cannot overwrite that `.prev` and fails as a snapshot failure (not when run as root). |
| An exception after `commit()`, inside the `with` block | Same restore for every committed path; the original exception propagates. |
| A restore or delete fails during rollback | That path keeps its whole committed content and its `.prev`. Every other path is restored and staged tmp files are removed. Raises `TransactionError` naming the paths left, and the commit failure if there was one. `rollback()` retries only those paths. |
| A staged tmp cannot be removed during rollback | Everything else is still restored and removed. Raises `TransactionError` naming the tmp; `rollback()` retries it. |
| `.prev` of an existing file is removed before rollback | Counts as a failed restore; the live file is not deleted. A retry works only once the `.prev` is back. |
| The process is killed during `commit()` or `rollback()` | Not covered. Each live file is whole, old or new, but the set can be mixed and tmp files can remain. Nothing on disk records which paths were replaced. |
| `KeyboardInterrupt` or another non-`Exception` during `commit()` | The `with` block rolls back the paths recorded as committed. A path replaced just before the interrupt can be missing from that record and then stays new. Outside a `with` block nothing is rolled back. |
| Power loss | Not covered. Nothing is synced to disk, so no durability is claimed. |
| Another process writes the same paths | Not covered. There is no lock. |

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
