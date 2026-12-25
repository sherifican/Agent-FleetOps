# SPEC — side effects of the hook guards (a guard does nothing that it does not declare)

Status: Implemented as tests. The checks compare guard effects with the allowed effects.

The check is `../tests/test_hook_side_effects.py`, its machinery `../tests/hook_side_effects_support.py`.

## Why this exists

A test that feeds a guard hostile input and reads the answer sees the answer. A guard that prints the right refusal
and writes a file on the way passes that test. A guard runs on every stop, commit, push or fetched page, with the
rights of the user, on input that somebody else may have written. So what it does besides answering is part of its
contract.

The rule:

> On every input of the test, a guard writes, starts and opens only what is listed here. Anything else is red,
> whoever saw it. What nobody could observe is UNMEASURED, never clean.

This is not a proof that a guard is safe. It speaks for these inputs and settings, and does not judge what a guard
reads.

## What each guard may do

"Named" says where the guard's own document names it. Transient means gone when the guard ends.
A place under `$TMPDIR` is `/tmp` when that is unset; a Python script then looks where its `tempfile` looks.

### `guard/honesty_stop_gate.py`

Called by the harness at Stop.

| Effect | What | From | Named |
|---|---|---|---|
| writes | one line in `honesty_stop_gate.stage.jsonl` beside the module, or in the file that `HONESTY_GATE_STAGE_LOG` names by an absolute path; no line if that is empty or relative. The last component is never followed if it is a link. | `_write_stage` | `skills/honesty-stop-gate/SKILL.md` |
| starts, opens | nothing | | |

### `guard/hooks/commit-msg`

Called by git at commit.

| Effect | What | From | Named |
|---|---|---|---|
| writes | nothing | | |
| starts | `bash`, `cat`, `grep`; without a trailer also `git rev-parse` and `git show-ref` | the script | the header says that git decides on a merge or a revert |
| opens | nothing of its own; the C library may ask a local account service (`AF_UNIX`) for the user's name | | |

### `guard/hooks/pre-push`

Called by git at push.

| Effect | What | From | Named |
|---|---|---|---|
| writes, transient | in `$TMPDIR`: a file with the input, and a directory with a bare repository, each unpacked tree, each message, the scanner's `_reports` in those, what the scanner printed on a tree, and the exemptions used | `push_input`, `scratch`, `prepare_archive`, `note_exemptions` | the header |
| starts | `bash`, `cat`, `env`, `grep`, `mkdir`, `mktemp`, `rm`, `sed`, `tar`; `python3` for the scanner and three short programs; the `git` subcommands listed in the test | the script | the header names Bash, Git, Python 3, tar and the scanner |
| opens | for a new ref, `git ls-remote` asks the push destination; what git starts and opens for that depends on the address | `load_destination` | the header |
| never | a write in the pushed repository, or a program named by the pushed commit, the work tree or the user's git configuration | | the header, for the repository |

### `_tools/scan_gate.py`

Called by `pre-push`, once with `--self-test` and then on each tree and message. It is the only script of this
repository that one of the two git hooks starts.

| Effect | What | From | Named |
|---|---|---|---|
| writes | `_reports/` and its files in the tree that it is given; nothing if `_reports` is a link | `write_report`, `_write_refusal_report` | the docstring |
| writes, transient | `--self-test`: two directories in `$TMPDIR`, `scangate_selftest_*` and `scangate_m4_*`; Python's `tempfile` tries the directory with a short file first | `self_test` | the docstring |
| starts | on a git checkout, `git rev-parse`, `git ls-files` and `git cat-file` | `_git` | the docstring says that a checkout is read from its staged blobs |
| starts | `--self-test`: its own copy, with the same Python | `self_test` | the docstring |
| opens | nothing | | |

### `guard/fetch_gate.py`

Called by a fetch wrapper or a hook of the adopter. It is registered with no harness.

| Effect | What | From | Named |
|---|---|---|---|
| writes, starts, opens | nothing. It loads `./detect_poison.py` from the working directory of the caller and runs its code in its own process; Python stores no bytecode for that load | `scan` | the docstring |

### `guard/headless_turn_end.py`

Called by a dispatch wrapper after a headless worker has ended.

| Effect | What | From | Named |
|---|---|---|---|
| writes, starts, opens | nothing. It imports `honesty_stop_gate` from its own directory; Python stores no bytecode for that import | the import | |

Not listed: `guard/hooks/install.sh` is called by a person, not by a hook, and changes the git configuration on purpose;
`../tests/test_hook_installation.py` covers it. `guard/delegation_tally.py` reads what `commit-msg` enforced, and no
hook starts it.

## Beside the effects

- A guard that is killed with SIGKILL cannot remove its temporary files.
- `fetch_gate.py` looks for its detector in the working directory of the caller, not beside itself. Whoever can put a
  file of that name there decides what the gate answers, and runs code in it. The docstring names the place. What the
  detector does when it is called is its own doing, and is not judged here.
- `fetch_gate.py` and `headless_turn_end.py` set `sys.dont_write_bytecode` for that one load and put the old value back,
  also when the load fails. Without it Python left a file in `__pycache__`, in the working directory of the caller or
  beside the guard, and through a link at that name also elsewhere.

## How it is observed

Three observers, because none of them is enough alone.

| Observer | Sees | Does not see | Python guard | Shell guard |
|---|---|---|---|---|
| comparison of the sealed directory and its neighbour before and after | what stays | what is undone before the end; programs; sockets | yes | yes |
| `strace -f` | each write, program start and socket when it is asked for, also one that fails or is undone, in the guard and all its children | see the head of the test | yes | yes |
| a Python audit hook | the same calls inside one Python process | what a started program does, `ctypes`, extension modules, paths relative to a directory descriptor | in place of `strace` | no: `bash` has nothing like it |

I chose `strace` because a call is reported when it is made. A file that is made and removed, or a child that ends at
once, is in the trace; a comparison or a poll can miss both. For a file the opening is reported, not each write into it; so a
write through a descriptor that the guard inherited is not reported. It needs no root, traces only its own children, and the
rest of the test needs nothing but the standard library. The scanner is a Python script, but it names files relative
to a directory descriptor and starts programs, so the audit hook does not stand in there.

Where `strace` is missing or may not trace, and no audit hook stands in, the parts "files while it ran", "programs" and
"sockets" are a skip that begins with `UNMEASURED` and names the guard and the reason. A trace that is cut, or that holds
a call the reader does not know, is the same skip. An undeclared effect that another observer saw is still red.

## Input

Each guard gets one input of each kind: ordinary, refused, empty, cut off or not JSON, wrong types, a very long line,
control characters, not UTF-8, a path with `..`, a link that leads out, and text that a shell would run. The two git
hooks also run in a repository whose directory name has a blank, quotes, a line end, shell text and a byte that is not
UTF-8. The answer is asserted on every one of them: the exit status and what the guard says, or that it says nothing. The
fetch gate also meets a second detector beside itself, which it must not run, and both Python guards meet a link at the
place of `__pycache__`, where nothing may arrive.

## Planted guards

Each prints a refusal and does one thing more: writes a file; writes and removes it; writes through a link out of its
directory; starts a program; starts a file of its own under another program's name; makes a socket; connects to the
local machine; changes a mode and changes it back. Each must be red under `strace` and under the audit hook. A guard that
does only what is declared for it must be green, and red when one declaration is taken away.

`test_with_the_check_taken_out_a_planted_guard_passes` takes the check of the effects out: then every one of them passes on
its answer alone. With one part of the check left in, exactly the parts that see the effect are red.

Planted guards run behind a wall made with bubblewrap (`bwrap`), without root. Of the disk they see `/usr`, `/etc` and the
interpreter's directory, read-only, and two directories that they may write: their own, and the one for the trace. If the
interpreter is installed in the user's home, that one directory of the home is seen, read-only, and nothing above it.
Their network is a loopback interface of their own.

A guard that reaches for a directory outside, a listener of the machine and the repository gets none of them there, and
gets all three without the wall. Without it, the guard writes in a stand-in for a home that the test made, connects to a
listener that the test itself opened, and looks whether a directory of the repository exists. Where `bwrap` does not
work, that test is UNMEASURED and does not run. The other planted guards run there without a wall; their code is fixed,
writes only in the directory of the test, and connects only to the listener of the test.

The shipped guards run without the wall, because behind it they would not meet the system that they meet in use. Their
home, temporary and configuration directories lead into the sealed directory, and their repositories are made there.

## Hard rules

- An effect goes into `DECLARED` with the place in the source that causes it, and into the table above.
- An effect that the guard's document does not name is not declared. The guard is changed, or its document names it.
  Two things need no mention there, and are declared with the place in the source: the standard tools that a shell hook
  is written with, such as `cat` and `grep`, and what `bash`, `git` and the C library do on their own.
- An entry that no input needs is removed, unless it is marked as one that only other machines show.
- No observer means UNMEASURED. It is never an empty list of effects.

## Verification

    python -m pytest -q -rs guard/tests/test_hook_side_effects.py
