# 30 — Adopt the guard suite

The guard suite is useful only when its failure path has been observed. `teeth_prover` mutates a known fixture so every covered guard must go red. Guard exit codes are contractual: `0` means clean, `1` means violation, and `2` means `UNMEASURED`; `2` dominates `1`.

## Step 1 — run the tooth check before trusting another result

**ADOPTER COMMAND:**

```bash
python3 guard/teeth_prover.py
```

**VERIFY — expected output:** a `SUMMARY:` line with no `UNPROVABLE` entries and process exit `0`. If a mutation is `VACUOUS`, `NOT_APPLIED`, `BAD_FIXTURE`, or `UNMEASURED`, stop: the suite has not established that its checks can fail.

## Step 2 — check vocabulary agreement and hermetic guard tests

Use CPython 3.12 or newer for the fetch-gate teeth and the `guard/tests` run below.
Point `python3` at that interpreter and install pytest there. Follow the
[canonical C8 scope and invocation rules](../guard/README.md#fetch-gate-c8-scope-clarification)
and retain the printed result together with the exit status.
The guard tests also import PyYAML. The environment from [10_tui.md](10_tui.md) has both. If it was made
with Python 3.12 or newer and the system interpreter refuses `pip install`, put that environment first
on `PATH` for the shell in which you run steps 2 and 3. The monitor also runs on Python 3.11, so check
the version that the second line prints; an environment made with 3.11 does not fit here:

```bash
export PATH="$PWD/tui/.venv/bin:$PATH"
python3 --version
```

**ADOPTER COMMAND:**

```bash
(
agreement=0; python3 guard/contract_agreement.py || agreement=$?
tests=0; python3 -m pytest guard/tests/ -q || tests=$?
printf 'agreement-exit=%s\nguard-tests-exit=%s\n' "$agreement" "$tests"
[ "$agreement" -eq 0 ] && [ "$tests" -eq 0 ]
)
```

Run time of the second command by itself: 11 minutes on a local machine for an earlier revision, and
14 minutes on a desktop with an 8-core Ryzen 7 5800XT and other work running. For GitHub's hosted runner
there is only a time for its whole guard step, 10 minutes for an older revision: that covers this command
and the shorter checks around it, but not the aggregate runner. The aggregate runner in step 3 starts the
same tests a second time, so step 3 takes about as long again.

**VERIFY — expected output:** `agreement-exit=0` and `guard-tests-exit=0` as the last two lines. The block runs both commands in any case, and its own exit status is `1` if one of them failed. The first command prints agreement rows; the second reports the guard test count. Keep the literal output with the adoption record.

## Step 3 — understand the aggregate runner

**ADOPTER COMMAND:**

```bash
guard/run_guards.sh
printf 'runner-exit=%s\n' "$?"
```

**VERIFY — expected output:** the default runner ends with `UNMEASURED` and `runner-exit=2`, because its liveness stage is deliberately dry-run. This is not a clean acceptance result.
The one expected UNMEASURED step is `7. LEG LIVENESS` (`guard/leg_canary.py`), so the summary line
reads `unmeasured=1`. A higher number means something else did not run: look for the other
`UNMEASURED` lines. If pytest is missing, step 3 prints `UNMEASURED — python3 cannot import pytest, so
NO guard unit test ran` with the install command, and the last line of the run repeats it after
`NOT THE EXPECTED UNMEASURED:`. That run reads `unmeasured=4`, because the two documented-count
checks need pytest as well. The exit status is 2 in both cases, so read the lines, not only the
status.
Two more lines mean that a result is not known. `pytest receipt: UNMEASURED` says that pytest exited 0
but no test passed, that its report holds failed tests, or that it left no usable report. `UNMEASURED — N steps accounted for, M planned`
says that a step of the runner was not counted, or was counted twice; after adding or removing a step,
change `planned_steps` in `guard/run_guards.sh`.

`guard/run_guards.sh --with-canary` may make liveness calls to endpoints configured by the adopter. Treat that as an external operation: show its target list and obtain human approval first. Do not run it merely to make the aggregate result appear clean.

## Step 4 — do not silently install the commit hook

The repository contains `guard/hooks/install.sh`. It can change the adopter's Git hook configuration. Present the script, its target path, and its proposed diff to the human before any invocation.
Without an option it installs every hook of `guard/hooks` and refuses if a different one is in place. With `--replace-all` it backs up and
replaces each different one, whoever wrote it: run that only after the human has seen the old hooks.

**ADOPTER COMMAND:**

```bash
cat guard/hooks/install.sh
```

Supported activation route: [Activating the publication hook](../guard/README.md#activating-the-publication-hook).

**VERIFY — expected outcome:** `MANUAL: the human approves or rejects hook installation after reading the script. No hook is installed by this package.`
