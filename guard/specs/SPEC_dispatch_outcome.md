# SPEC — dispatch_outcome.py (how did a dispatched job end, or is that unknown)

Status: Implemented. A check for your own dispatches, not a step of the runner.

The file is `../dispatch_outcome.py`, its gate `../tests/test_dispatch_outcome_reader.py`. It reads the two records
that a wrapper made from `../../templates/dispatch-wrapper.sh.template` writes beside each output.

## Why this exists

A job that is cut off has often done something before it ended. The caller sees no answer, takes that for a failure and
starts the job again, and the work is done twice. A study of coding harnesses
([arXiv 2612.46686](https://arxiv.org/abs/2612.46686)) reports this for tool calls that were interrupted: a small repair,
which keeps the record of every started call and reports an unknown outcome as unknown with the advice to check first, cut
the repeats from 203/315 to 11/314. I have not measured it for dispatched jobs.

The wrapper had a gap of the same kind. A kill that cannot be caught leaves no receipt. And when the output path had been
used before, the receipt of the earlier run was still there, and read as the end of the later one.

## The two records

- `<output>.started.json`, written before the worker starts: `attempt`, `artifact_path`, `lane`, `timestamp`. If it cannot
  be written, no worker is started. It is flushed to the disk before that. The receipt of an earlier run at the same path is removed right after.
- `<output>.receipt.json`, written on every exit that the shell can catch, with the same `attempt`. A run that ended before it had one leaves it out.

## What it does

    python3 guard/dispatch_outcome.py out1.md out2.md

One line for each output:

| Line | When | Code |
|---|---|---|
| `OK` | the receipt of this attempt says `ok` with exit status 0, and the output has the SHA-256 in it | 0 |
| `ENDED partial`, `empty`, `usage` or `timeout`, with the exit status | the receipt of this attempt says so, and the output has the SHA-256 in it, or is empty as it says | 1 |
| `OUTCOME UNKNOWN` | there is a start record, and no receipt or one of another attempt | 2 |
| `CANNOT CHECK` | no record at all, a record that cannot be used, or an output that is not the one in the receipt | 2 |

After `ENDED partial`, `empty` and `timeout` the line adds that the job may have changed something before it ended, and that you
look at that before you start it again. `usage` means that the wrapper ended before it started a worker, so the line does not say
it there, with one exception: an output that exists, even an empty one. Templates up to v0.1.29 wrote `usage` also when the terminal was closed while
the worker ran, and then there is an output.

What a signal leaves depends on how far the run was. Before the worker, SIGTERM, SIGINT and SIGHUP leave `usage`. From its start
until the wrapper has sorted its end, they leave `partial` or `empty`, and an end without a handler leaves no receipt, which reads
as `OUTCOME UNKNOWN`. After that the outcome of the worker stays. A signal that was set to be ignored when the wrapper was started,
as `nohup` does with SIGHUP, stays ignored.

The highest code decides for the whole call. An unknown outcome is not a failure. Look at what the job was meant to change,
and at whether it still runs, before you start it again.

## Limits

- It cannot tell a job that is still running from one that was cut off. It says so in the line.
- `OK` says that the worker ended with 0 and left this output. It says nothing about whether the output is right.
- It does not know what a job changed outside its output.
- When the start record cannot be written, no worker starts, and the wrapper ends with 2 and says so. The check knows only
  the path: if the start record of an earlier run is still there, it says `OUTCOME UNKNOWN`, and if the wrapper could not
  write a receipt either, for example in a folder without write permission, it still gives the end of that earlier run.
- A receipt without a start record is read by itself, and the line says that the start record is missing. A wrapper made
  from an older template writes such receipts.
- Two runs with the same output path at the same time overwrite each other's records and output. Give each run its own path.
- It reads the whole output to compare it. An output that still grows, or a disk that does not answer, holds the call up:
  put a time limit around it.
- The records are plain files. Whoever can write them can make them say anything.
