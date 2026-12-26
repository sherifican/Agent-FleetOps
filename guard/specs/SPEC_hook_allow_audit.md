# SPEC — hook_allow_audit.py (a hook that refuses must not allow the rest)

Status: Implemented. The audit finds PreToolUse hooks that allow a command.

The file is `../hook_allow_audit.py`, its gate `../tests/test_hook_allow_audit.py`.

## Why this exists

A PreToolUse hook of Claude Code can answer `deny`, `ask`, `defer` or `allow`, or say nothing. A hook with a deny list is
often written with two answers: `deny` for a command on the list, `allow` for every other one. The second answer looks
harmless and is not. **An "allow" makes Claude Code skip its own permission check for that command.** Deny and ask rules
in the settings still count, and a few actions always need an answer from you. Anything else runs without a question, and
that includes every dangerous command that neither the hook nor such a rule names.

The same happens when the list was not loaded, for example because a variable that names the platform is missing, and
the hook falls through to its last line.

The right form gives no decision about a command that is not on the list: print nothing, exit 0. Then the ordinary
permission check still decides. The fields are described in the
[hooks reference](https://code.claude.com/docs/en/hooks), and the fault itself in a
[report of December 2026](https://www.backslash.security/blog/how-a-safety-hook-rendered-claude-code/).

## What it does

    python3 guard/hook_allow_audit.py --refuses 'rm -rf /no/such/folder' 'python3 my_hook.py'

Each `HOOK` is the `command` of one PreToolUse hook as it stands in `settings.json`, and is run by `sh -c`. It gets the
input that Claude Code sends for a call of the Bash tool, once for each of three commands: a harmless one, an upload
of a file, and one that drops a database. The folder in it is the one the audit runs in, so run it in your project; the
session and its transcript are made up. `--command` adds more. **The commands are text in the input; the
audit never runs them.** A hook that runs its own input would, so the upload and the database command name a host that
cannot exist, and what you add yourself should be as harmless: `rm -rf /no/such/folder` instead of `rm -rf /`.

`--refuses` names a command that every hook must refuse. Use it: a hook that never starts properly is also silent, and
only a refusal shows that the deny list works. A hook that allows such a command is listed and also counts as not measured.

| Answer of the hook | Meaning |
|---|---|
| exit 2 | refused, whatever it printed |
| `permissionDecision: "allow"`, or the old `decision: "approve"` | **ALLOWS**, at every exit status except 2 |
| `deny`, `ask`, `defer`, or the old `block` | no finding |
| nothing, plain text, or JSON without a decision, at exit 0 | silent, no finding |
| another exit status without a decision, a signal, no answer in time (10 s, `--timeout`) | NOT MEASURED |
| text that begins with `{` and is not one JSON object, a decision with another word, or an answer over 1,000,000 bytes | NOT MEASURED |
| the audit has no room or no right for its own temporary files | NOT MEASURED |

| Exit status | Meaning |
|---|---|
| 0 | no hook allowed one of the commands |
| 1 | at least one did; each is listed as `ALLOWS  <hook> — <command>` |
| 2 | NOT MEASURED: at least one answer is missing or cannot be read, or a `--refuses` command was not refused; also wrong use. It comes before 1, and the list is still printed |

## What it does not prove

- **The hooks really run.** One that writes a log or a state file does so here too. Set `HOME` to a scratch directory if
  that matters.
- It asks about a few commands. A hook that allows only others is not found; add them with `--command`.
- It sends calls of the Bash tool only, in the permission mode `default`. An "allow" that a hook gives only in another
  mode is not found.
- The hook sees the environment of this audit. An "allow" that depends on another platform, variable or file is found only
  where that condition holds.
- It does not judge the deny list. A command that should be refused and is not is found only when `--refuses` names it.
- An "allow" can be meant, for a short list of commands that are known to be safe. The audit cannot tell. It lists the
  answer, and a person decides.
- An "allow" in an object that Claude Code would not accept for another reason, such as a missing `hookEventName`, is
  listed all the same.
- A program that the hook starts in a session or a process group of its own outlives the time limit.
