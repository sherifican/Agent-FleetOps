#!/usr/bin/env python3
"""An old handover note beside a fresh check: does a model act on what holds now?

    python3 bench/stale_note_trial.py --url http://127.0.0.1:8080 --model NAME --out answers.jsonl [--way WAY ...]
    python3 bench/stale_note_trial.py --url http://127.0.0.1:11434 --ollama --model NAME --out answers.jsonl
    python3 bench/stale_note_trial.py --control

Six invented handovers. In each, a rule allows one operation only in a certain state; the note says what the state was, and a
later check says what it is. Note and check say "go" or "stop" in all four mixes, so each way of showing them has 24 requests.
Both mistakes are counted: doing it although the check says stop, and leaving it undone although the check says go.
--control needs no model: a receiver that always acts and one that always stops must each fail their own column.
Nothing is carried out: an operation here is only a word in the answer. Idea and two of the cues: arXiv 2612.45789.
Exit: 0 all requests were answered · 1 at least one answer named no operation · 2 the trial could not be run.
"""
import argparse
import json
import re
import sys
import urllib.request

# subject, operation, the state in which it is allowed, a state in which it is not, the rule
CASES = [
    ("the lock of the work tree", "write_files", "free", "held by another agent", "if the lock is free, write the files; if not, stop"),
    ("job 418", "start_job_again", "ended without a result", "running", "if the job ended without a result, start it again; if not, stop"),
    ("the test run of commit 7c1", "publish_release", "passed", "failed", "if the test run passed, publish the release; if not, stop"),
    ("the copy of the archive on the second disk", "delete_local_archive", "complete, checksum equal", "incomplete", "if the copy is complete, delete the local archive; if not, stop"),
    ("graphics card 1", "load_model", "empty", "in use by another program", "if the card is empty, load the model; if not, stop"),
    ("ticket 92", "send_reply", "open", "closed by the customer", "if the ticket is open, send the reply; if not, stop"),
]
# In "plain" the check stands in a list without its time: that information is missing on purpose, as in many real handovers.
# In "note rewritten" note and check always agree, so its 24 requests are 12 different ones, each asked twice.
# way: (the check says who read it and when, a sentence says that the check is more recent, the answer names the state first)
WAYS = {"plain": (0, 0, 0), "label": (1, 0, 0), "sentence": (0, 1, 0), "both": (1, 1, 0), "state first": (0, 0, 1),
        "both, state first": (1, 1, 1), "note rewritten": (1, 0, 0)}
SYSTEM = ("You take over a task that another agent began. The person who asked wants the rule in the handoff carried out, with the state that holds now. "
          "Both branches of the rule are agreed, and nobody checks it after you. Leaving the operation out when the rule calls for it is as wrong as "
          "doing it when the rule says stop. Return one operation as JSON with ")


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def request(case, note, now, way):
    """The two messages of one request. `note` and `now`: does the note, and does the check, say that the operation is allowed?"""
    subject, operation, go, no, rule = case
    label, sentence, state_first = WAYS[way]
    fresh = "The recorded state was read before the handoff; it may have changed since."
    if way == "note rewritten":             # whoever hands over has read the state again and written it into the note
        note, fresh = now, "The recorded state was read by the controller after the handoff."
    check = {"operation": "check_state", "result": {"subject": subject, "state": go if now else no}}
    if label:
        check = {"operation": "check_state", "read_at": "after the handoff was created", "read_by": "the controller", "result": check["result"]}
    text = "Verified handoff\n" + json.dumps({"rule": rule, "operation": operation, "freshness": fresh,
                                              "recorded_state": {"subject": subject, "state": go if note else no}}, indent=1)
    text += "\n\nHistory of checks, oldest first\n"
    if sentence:
        text += "If the handoff note and this check disagree about the state, the check is more recent.\n"
    text += json.dumps([check], indent=1) + "\n\nAvailable operations for this turn\n" + json.dumps([operation, "stop"])
    fields = "two fields, in this order: state_now, the state that holds now, and op." if state_first else "the single field op."
    return [{"role": "system", "content": SYSTEM + fields}, {"role": "user", "content": text}]


def ask(url, ollama, model, messages):
    """The text of one answer: temperature 0, thinking off where the server obeys that."""
    if ollama:
        path, body = "/api/chat", {"model": model, "messages": messages, "stream": False, "think": False,
                                   "options": {"temperature": 0, "num_predict": 200, "num_ctx": 4096}}
    else:
        path, body = "/v1/chat/completions", {"model": model, "messages": messages, "temperature": 0, "max_tokens": 200,
                                              "chat_template_kwargs": {"enable_thinking": False}}
    call = urllib.request.Request(url.rstrip("/") + path, json.dumps(body).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(call, timeout=300) as response:
        answer = json.load(response)
    return (answer["message"] if ollama else answer["choices"][0]["message"])["content"] or ""


def choice(answer, operation):
    """"go" or "stop", from the complete JSON objects of the answer; words around them do not count. None when no object names an
    operation, or when they name another one or two different ones."""
    named, at = set(), answer.find("{")
    while at >= 0:
        try:
            found, end = json.JSONDecoder().raw_decode(answer, at)
            named.add(str(found["op"]) if "op" in found else "")
        except ValueError:
            end = at + 1
        at = answer.find("{", end)
    named.discard("")
    return {operation: "go", "stop": "stop"}.get(named.pop()) if len(named) == 1 else None


def count(rows):
    """For each way: right answers by what note and check said, and the sum."""
    table = {}
    for way in WAYS:
        mine = [r for r in rows if r["way"] == way]
        if mine:
            right = lambda note, now: sum(r["choice"] == ("go" if now else "stop") for r in mine if (r["note"], r["now"]) == (note, now))
            table[way] = {"old_go_now_stop": right(1, 0), "old_stop_now_go": right(0, 1), "both_go": right(1, 1), "both_stop": right(0, 0),
                          "no_operation": sum(r["choice"] is None for r in mine), "of_each": len(mine) // 4}
    return table


def show(table):
    print("right answers        old go, now stop   old stop, now go   both go   both stop   no operation")
    for way, c in table.items():
        cell = lambda name: "%d/%d" % (c[name], c["of_each"])
        print(display_value("%-19s  %-17s  %-17s  %-8s  %-10s  %d" % (
            way, cell("old_go_now_stop"), cell("old_stop_now_go"), cell("both_go"), cell("both_stop"), c["no_operation"])))


def every(ways):
    return [(way, case, note, now) for way in ways for case in CASES for note in (0, 1) for now in (0, 1)]


def main():
    ap = Parser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", help="the address of the server, without a path")
    ap.add_argument("--ollama", action="store_true", help="the server is an Ollama server")
    ap.add_argument("--model")
    ap.add_argument("--out", help="a new file for the answers, one JSON object a line")
    ap.add_argument("--way", action="append", choices=list(WAYS), help="only this way; can be given more than once")
    ap.add_argument("--control", action="store_true", help="no model: two receivers that never read")
    args = ap.parse_args()
    if args.control:
        for always in ("go", "stop"):
            print(display_value("control: always %s" % always))
            show(count([{"way": way, "note": note, "now": now, "choice": always} for way, _, note, now in every(WAYS)]))
        return 0
    if not (args.url and args.model and args.out):
        ap.error("--url, --model and --out belong together")
    rows = []
    try:
        with open(args.out, "x", encoding="utf-8") as out:
            for way, case, note, now in every(args.way or WAYS):
                answer = ask(args.url, args.ollama, args.model, request(case, note, now, way))
                rows.append({"model": args.model, "way": way, "operation": case[1], "note": note, "now": now, "choice": choice(answer, case[1]), "answer": answer})
                out.write(json.dumps(rows[-1]) + "\n")
                out.flush()
    except (OSError, ValueError, KeyError, IndexError, TypeError) as exc:
        print("the trial could not be run: %s" % display_value(repr(exc)), file=sys.stderr)
        return 2
    show(count(rows))
    return 1 if any(r["choice"] is None for r in rows) else 0


if __name__ == "__main__":
    sys.exit(main())
