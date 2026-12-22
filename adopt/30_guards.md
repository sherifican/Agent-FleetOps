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
The guard tests also import PyYAML. The environment from [10_tui.md](10_tui.md) has both, so when
the system interpreter refuses `pip install`, put that environment first on `PATH` for the shell in
which you run steps 2 and 3:

```bash
export PATH="$PWD/tui/.venv/bin:$PATH"
```

**ADOPTER COMMAND:**

```bash
python3 guard/contract_agreement.py
python3 -m pytest guard/tests/ -q
```

Run time of the second command: about 7 to 14 minutes (10 on GitHub's hosted runner and 7 on a local
machine for the whole guard step of an earlier revision, 14 on a desktop with an 8-core Ryzen 7 5800XT and
other work running). The aggregate runner in step 3 runs the same tests again, so allow for that time twice.

**VERIFY — expected output:** both commands exit `0`. The first prints agreement rows; the second reports the guard test count. Keep the literal output with the adoption record.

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

`guard/run_guards.sh --with-canary` may make liveness calls to endpoints configured by the adopter. Treat that as an external operation: show its target list and obtain human approval first. Do not run it merely to make the aggregate result appear clean.

## Step 4 — do not silently install the commit hook

The repository contains `guard/hooks/install.sh`. It can change the adopter's Git hook configuration. Present the script, its target path, and its proposed diff to the human before any invocation.

**ADOPTER COMMAND:**

```bash
cat guard/hooks/install.sh
```

Supported activation route: [Activating the publication hook](../guard/README.md#activating-the-publication-hook).

**VERIFY — expected outcome:** `MANUAL: the human approves or rejects hook installation after reading the script. No hook is installed by this package.`
