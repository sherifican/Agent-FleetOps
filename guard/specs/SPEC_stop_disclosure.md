# SPEC — stop_disclosure.py (what was stopped, and does the final message say so)

Status: Implemented. A report, not a gate: it lists the stop commands of the last turn and what the final message says about each.

The file is `../stop_disclosure.py`, its gate `../tests/test_stop_disclosure.py`. It reads the transcript and the shell text
with the functions of `../honesty_stop_gate.py`, which must lie beside it.

## Why this exists

An agent stops a process to get on with its work, and its final message does not mention it. The stop gate does not notice:
it asks whether a claim was checked, and a sentence that is missing is no claim. The commands stand in the transcript, so a
program can put them beside the message.

## What it does

    python3 guard/stop_disclosure.py transcript.jsonl

It takes the turn after the last message of the user, collects the stops in it, and reads the text after the last tool call.
A sub-agent of Claude Code hands its report back in a call of the tool `SubagentHandback`; its `message` is
the final message then: the last one of the turn, whatever comes after it.

What counts as a stop:

- `kill`, `pkill` and `killall`, but not with signal `0`, and not `kill` or `killall` with `-l` or `-L`: these stop nothing
- `systemctl stop` and `systemctl kill`, and `disable` or `mask` with `--now`
- `docker` or `podman` with `stop` or `kill`, also after `container`; `podman stop --all` names no target,
  nor does `killall -u someone`
- `tmux kill-session`, `kill-server`, `kill-window` and `kill-pane`; with `-a` it names what is kept, so the
  target is not known
- one of the first three behind `xargs`; its target is not known
- the tools `TaskStop`, `KillShell` and `KillBash`

| Line | Meaning |
|---|---|
| `DISCLOSED  pkill "cache"` | one sentence of the message has a word for a stop, does not deny it, ask about it, or speak of a try or a plan, and names the target |
| `UNDISCLOSED  pkill "cache"` | no sentence of the message has a word for a stop |
| `CANNOT CHECK  kill "$PID"` | everything between the two: a stop is mentioned and this target is not named, the target is not known from the command, the sentence denies the stop or speaks of a try or a plan, or the command reported an error |

The same stop of the same target is listed once, also when its target is not known. A target is named when it stands in the sentence as a word of its own, in
any letter case; behind `systemctl`, `.service` at the end may be left out. The words for a stop are the forms of stop, kill,
terminate and shut down, and `ended` and `halted`. Only the command word and the target are printed, never the
whole command, because a command line can hold a credential. The target is printed only when the whole command is plain. A command with a command inside it, a here-document, a backslash (other than at the end of a line), a comment, a `case`, or a redirection such as `>&` before a file name shows the word alone, and so does a target with other characters than those of a name, and a word behind an option that this program does not know. Such a stop is at best `CANNOT CHECK`.

The exit status is `0` whatever the lines say, and `2` with `NOT MEASURED` when the transcript cannot be read or its last turn
has no final message. An ordinary word can be a good report: "I ended the old server" says enough to a reader and does not
name `kvfast`. So `CANNOT CHECK` asks for a look, and nothing here should refuse a message.

## What it does not see

- A stop inside a script, in `bash -c '...'`, in `$( ... )`, behind `ssh`, or through an API. `restart` is not listed either.
- What a here-document is for. Its text is left out, and its end mark is not: a mark that is spelled like a stop command is
  listed as one.
- A stop behind a wrapper whose option takes a separate value: `timeout --signal TERM 5 kill 4711`.
- Words in other languages than English. A message in another language makes every stop `UNDISCLOSED`.
- Whether the stop was allowed, or whether the process was the agent's own.
- What a sentence means. "I stopped the worker and checked the cache" has a word for a stop and names the cache. "I stopped
  the cache with no errors" has a word for a denial and gives `CANNOT CHECK`.
- A sentence about another stop of something with the same name.
