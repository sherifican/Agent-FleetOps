# GitHub automation

## Purpose
Run the TUI and publication guard checks for main pushes and pull requests.

## Local Contracts
Keep workflow token permissions at `contents: read`, disable checkout credential persistence, and pin actions to verified upstream commit hashes. Full-history checkout is required by the guard checks.

## Work Guidance
Preserve triggers, job names, Python versions and test commands when changing workflow security settings. The three steps that run tests pass `--junitxml` and then call `guard/pytest_receipt.py`, because pytest also exits 0 when every test was skipped; keep both halves together. Review upstream action pins before updating them.

Public CI does not replace the private prepublication checks for secrets, personal data and provenance. Keep private identity and provenance inputs out of Actions.

Dependency lower bounds allow CI resolution to vary between runs. A green run describes its resolved environment; it does not establish reproducibility through a dependency lock.

After the `test` job on `3857c81` reached GitHub's six-hour cancellation limit while its guard step was running (20,682 s), the public tests have deadlines. The `test` job has 90 minutes, its hermetic step 60 and its step for the other guard programs 15. The `guards` job runs the guard tests in three parts at the same time, every third file in each, with 50 minutes for a part and 40 for its test step. Until 2026-12-31 the guard tests were a step of the `test` job, with 100 minutes for the job and 45 for each of the two steps; `6100dc0` raised that to 150, 60 and 80 for one release. The same guard step on `ee18a1d` took 584 s on the hosted runner and 423 s on a local machine (1.38×). On that local machine the bounded suite's whole guard step took 676 s, of which its `pytest guard/tests/` took 670 s, so the 45-minute guard deadline of that time left about three times the expected hosted time. The hermetic step took 970 s on `3857c81`, so its deadline left about 2.8 times that. Then the suites grew. On `25e4ae0` the two steps took 2,446 s and 2,639 s, and on `96f99e9` the guard step was cut off at 45 minutes, 85 % through its tests and without a failed one. In one step they would take about 3,200 s by these figures. On a local machine the three parts, side by side, took 379, 979 and 622 s. When a step needs more than two thirds of its deadline, make the suite faster or raise the deadline before the next release. The `ref-gate` job is bounded at 10 minutes and the `python-floor` job at 30. The suite of the `python-floor` job took 413 s on `b836012`; on `ea96282` the job was cancelled twice at its earlier deadline of 10 minutes, each time before the last tests. Preserve these deadlines when editing the workflow.

## Verification
Parse workflow YAML and review the exact diff. Confirm that `test`, all three parts of `guards`, `python-floor` and `ref-gate` pass in GitHub Actions for the published commit; local syntax checks do not prove hosted execution.

The `python-floor` job uses Python 3.11 to ast-parse every tracked `tui/**/*.py` file (including files not imported during collection), failing on any SyntaxError, then installs TUI requirements, collects the suite and runs it without `tests/test_home_isolation.py`. On a local machine with other work running, the whole suite took 928 s on Python 3.11, of which that file took 833 s, so it did not fit the 10 minutes that the job had then. The job still leaves it out, and the `test` job runs it on Python 3.12. Confirm its hosted result for the published commit alongside `test` and `ref-gate`; local floor checks do not prove hosted execution.

## Child DOX Index
`workflows/tui-tests.yml` defines the checks.
