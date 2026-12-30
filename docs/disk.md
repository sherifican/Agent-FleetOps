# Disk space, if you run it the way I do

This page is a part of the [README](../README.md#disk-space-if-you-run-it-the-way-i-do), moved here in the same words. Only the links were adjusted.

Most people take pieces of this repo, and those pieces stay small. Running many agent jobs,
frequent full test suites, and keeping every receipt and log grows the working disk over time.
The growth comes from running it and retaining the results.

- **The test suite.** Before the footprint repair, a measured full `tui/` run left about 10 GB
  of temporary data at suite exit, before harness cleanup. Passing startup scenarios now release
  their scratch after validation. On an earlier internal runtime/test freeze,
  the passing Python 3.14.4 gate sampled 532,606,976 bytes and left
  569,344 bytes at suite exit, including the deliberately retained storage-error
  test evidence. The total-footprint sampler runs every five seconds; a separate
  one-second observer recorded the dominant `structural-cells.json` at 409,190,559
  logical bytes (409,194,496 allocated). Earlier passing samples ranged from
  142,360,576 bytes to 532,303,872 bytes on earlier internal builds; the smaller sample
  missed the brief large structural file.
  These are sampled observations, never continuous maxima; the structural
  coverage test was preserved. Exact results are also in
  [the TUI adoption guide](../adopt/10_tui.md). The footprint check in [Verify all](../adopt/90_verify_all.md) checks a passing run against
  2 GiB sampled peak and 512 MiB residue limits. The `tui/` pytest config sets retention to
  `failed`, count 1: a passing default run removes its own base directory; with normal cleanup,
  the most recent failing run's whole base directory (including `tmp_path_factory` directories)
  remains across passing runs until a later failing run replaces it. These settings apply only
  to the TUI suite; `python3 -m pytest guard/tests/ -q` finds no ini file and uses pytest's
  defaults (`all`, count 3), retaining passing runs' base directories and rotating the last three.
  Cleanup is best effort; a failed or explicitly kept run can use much more space. An explicit
  `--basetemp` leaves its base directory after the run and empties it when a later run reuses
  that path; under `failed`, passing tests' `tmp_path` directories are still removed.
- **Receipts, agent outputs and logs.** Kept evidence accumulates over time. Choose and review a retention
  and archive policy for your team.

Keep agent working directories and test scratch on a disk with room to spare, watch free space
before it runs out, and review old outputs on a schedule. Archive or summarise evidence before
considering deletion, and review any automatic cleanup policy before enabling it.

A second drive is one way to keep that growth off the system disk. Pytest's temporary directories
can go there: pass `--basetemp` with a path on that drive, or set `TMPDIR` for the run. The TUI
suite still creates its isolated home under `/tmp` on purpose, so an inherited `TMPDIR` cannot
place it inside your real home directory. Agent working directories, receipts and logs can live on
that drive too; point each tool's output path at a directory there. If you copy existing files
over, check that each copy's size and sha256 hash match the original before deleting anything
from the system disk. A drive that has shown read or write errors should not hold the only copy of
evidence you cannot regenerate; keep a second copy elsewhere. In my own setup the second drive has
shown errors during large copies, so I keep many small files on it and keep very large files
off it.

Some explicit operations remove or replace files: `vision_ingest.py extract` clears temporary
JPEGs, `gc` deletes recorded `_temp` frames that are neither selected nor reserve, but leaves
those for which the first model call failed, was cut off or gave nothing readable, and
`reprune` removes kept frames that no longer qualify, but leaves those for which the model gave no usable answer. `archive`
replaces same-named files at the backup destination and removes source frames after read-back hash checks. The TUI's acknowledge action clears alert files or updates pending flags;
its dispatch cleanup moves finished files into an archive and can replace same-named entries.
Artifact transactions replace live files and their `.prev` snapshots, and the scanner replaces
reports in its report directory; after a successful report publication it also removes older
reports at its [reserved filenames](../STAGING_README.md#reserved-filenames-in-_reports).
The TUI test suite removes earlier runs' `/tmp/fleet-tui-tests-*` directories when their
nine-field owner record names a dead PID incarnation in the same namespace and boot,
with a verified local procfs PID view and one-use permission from its original helper.
Initialization and later storage errors revoke that helper without a filesystem
marker write; consumed/lost helpers cannot authorize another cleanup. Later sweeps
name and retain those trees until a person removes them. Legacy three/five-field
records remain. An ordinary crash can leave a helper awaiting the next sweep.
Raw startup evidence uses unnumbered directories outside pytest rotation and this sweeper.
Legacy, foreign-namespace and ambiguous records remain. The TUI resets
malformed JSON in `presets.json` to defaults without a backup; keep a copy of a hand-edited
file. A `presets.json` that cannot be read, or that holds a list or another value instead of an object, is left
as it is, and the built-in presets are offered. Inbox hand-off rewrites the action-request queue: it drops blank lines and prior
entries with the same source and title, and keeps a line it cannot read. The dispatch wrapper template truncates its output
file before the worker runs. The hook installer's legacy route refuses differing existing
hooks; `--pre-push-config --replace` backs up a differing pre-push hook before replacing it, and `--replace-all`
does so for every hook of this package.
Review the operation and destination before invoking a file-changing command.
