#!/usr/bin/env python3
"""jb-device-split-bench — measure decode tok/s for a model on BOTH GPUs of this box.

Why it exists: the 2026-08-22 gemma device-split cells were produced by an ad-hoc inline
command, so the numbers could not be reproduced or extended to other models. This is that
measurement, written down.

Method. ollama honours options.main_gpu PER REQUEST (verified 2026-08-21), so the same model
tag is driven onto device 0 (R9700 discrete) and device 1 (Strix Halo iGPU) with everything
else held constant. num_ctx is pinned for BOTH devices, not just the discrete one: KV cache is
a placement constraint, and letting it differ would make the comparison measure context size
as well as device. The model is unloaded between devices, otherwise the second request reuses
the resident copy on the FIRST device and silently reports that device twice — the failure
this whole benchmark exists to detect.

Reported figure is decode (eval) rate only: eval_count / eval_duration. Prompt-processing is
excluded because it is a different bottleneck and mixing them hides the decode difference.
"""
import argparse, json, re, subprocess, sys, time, traceback, urllib.request

API = "http://127.0.0.1:11434/api"
DEVICES = {0: "dgpu-b", 1: "igpu"}
PROMPT = ("Explain, in careful detail, how a write-ahead log keeps a database consistent "
          "across an unclean shutdown. Cover the ordering guarantees it relies on.")


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


def no_command(text):
    """`text` as printed, with its line breaks: what a CI log reads as a command, as in display_value, is escaped in it."""
    text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)
    return re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text)


def in_line(value):
    """Keep a field on its report line and escape commands for CI logs."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value.replace("\r", "\\r").replace("\n", "\\n"))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def post(path, body, timeout):
    req = urllib.request.Request(f"{API}/{path}",
                                 data=json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def unload(model):
    subprocess.run(["ollama", "stop", model], capture_output=True)
    time.sleep(3)


def one_rep(model, device, num_ctx, num_predict, timeout):
    r = post("generate", {
        "model": model, "prompt": PROMPT, "stream": False,
        "options": {"main_gpu": device, "num_ctx": num_ctx,
                    "num_predict": num_predict, "temperature": 0},
    }, timeout)
    ec, ed = r.get("eval_count", 0), r.get("eval_duration", 0)
    if not ec or not ed:
        return None
    return round(ec / (ed / 1e9), 1)


def main():
    ap = Parser()
    ap.add_argument("models", nargs="+")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--num-ctx", type=int, default=32768)
    ap.add_argument("--num-predict", type=int, default=200)
    ap.add_argument("--timeout", type=int, default=900)
    a = ap.parse_args()
    if a.reps < 1:
        ap.error("argument --reps: it must be 1 or more, not %d" % a.reps)        # no repetition has no mean

    out = {}
    for model in a.models:
        out[model] = {}
        for dev, label in DEVICES.items():
            unload(model)
            # Warm-up is DISCARDED: the first request pays model load from disk, which is not
            # decode rate. Including it would understate whichever device loaded cold.
            if one_rep(model, dev, a.num_ctx, a.num_predict, a.timeout) is None:
                print(no_command(f"{model}@{label}: WARMUP FAILED"), flush=True); out[model][label] = None; continue
            reps = [one_rep(model, dev, a.num_ctx, a.num_predict, a.timeout) for _ in range(a.reps)]
            if any(r is None for r in reps):
                print(no_command(f"{model}@{label}: REP FAILED {reps}"), flush=True); out[model][label] = None; continue
            mean = round(sum(reps) / len(reps), 2)
            out[model][label] = {"reps": reps, "mean": mean}
            print(no_command(f"{model}@{label}: decode {reps} tok/s | mean {mean}"), flush=True)
        unload(model)
        c = out[model]
        if c.get("dgpu-b") and c.get("igpu"):
            print(no_command(f"{model}: RATIO dGPU/iGPU = "
                             f"{round(c['dgpu-b']['mean'] / c['igpu']['mean'], 2)}x"), flush=True)
    # The same text to a JSON reader, no command to a CI log.
    print("JSON " + re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\u005b", json.dumps(out)), flush=True)


if __name__ == "__main__":
    sys.excepthook = show_crash
    sys.exit(main())
