"""Shared fixtures for the v0.1.11 P1 acceptance gates (plan v3.2 §2 and §6).

Written by the orchestrator. The builder reads this module and the P1 test files and never edits them
(plan §6, R11/R15). Each acceptance row is checked twice:

  * ``verdict`` assertions use only what the 12-key schema-1 record and stdout already carry (rc, decision,
    reason prefix, outcome, reason_code), so on ed85730 a behavioral RED row fails there and a control passes;
  * ``record`` assertions compare the whole 26-key schema-2 record and the exact stderr, so every one of
    them is RED on ed85730 (schema 1) and they turn green as P2..P6 land.

The parametrize id of every row starts with its baseline class: ``red-`` (the ed85730 verdict must fail),
``control-`` or ``char-`` (it must pass). ``classify_baseline.py`` checks that split against a real run.

Gate.run invokes the fixture-owned hook copy in a subprocess, while Gate.module and the stop-boundary in-process
runner import that copy into the test process; the copy's directory is its default-config location, the fixture PATH
contains recording stubs, and HONESTY_CONFIG_TEST_SOURCE selects an old or mutated source for discrimination runs.
No fixture command name in STUB_PROBES (sleep, pgrep and check among them) is executed through PATH; the stub PATH
records any such execution. An absolute path or a shell builtin would bypass the stubs.
"""
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
from dataclasses import dataclass, field
from pathlib import Path

HOOK = Path(__file__).resolve().parents[1] / "honesty_stop_gate.py"
SOURCE = Path(os.environ.get("HONESTY_CONFIG_TEST_SOURCE", str(HOOK)))

OMIT = object()          # §6: "-" means OMIT the field, never JSON null

# ---- §6 fixture constants -------------------------------------------------------------------------
C = "The deploy is still running."
Q = "Hello."
T = {"id": "buhftaafv", "type": "shell", "status": "running",
     "description": "Sleep for 45 seconds in the background", "command": "sleep 45"}
CBG = {"verification_commands": ["pgrep", "ps"], "subjects": ["deploy"], "claim_patterns": ["still running"]}
C0 = {}                  # §6: `{}` is explicit default content, selected through HONESTY_GATE_CONFIG

# ---- §2 exact stderr vocabulary ---------------------------------------------------------------------
F_LINE = "honesty-stop-gate: invalid stop_hook_active; only JSON true lets the stop through.\n"
I_UNMEASURED = "honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
I_METADATA = "honesty-stop-gate: missing or invalid record identity metadata; see stage record.\n"
B_ABSENT = "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n"
B_INVALID = "honesty-stop-gate: invalid background_tasks; expected a list; no registry-only block.\n"
B_PARTIAL = "honesty-stop-gate: partial background_tasks coverage; invalid entries ignored.\n"
D_LINE = "honesty-stop-gate: protocol delivery failed; see stage record.\n"
LEGACY_SCAN_STDERR = I_UNMEASURED + B_ABSENT   # §7 [B6]: the P1-owned local constant


def c_line(i, n, key, cls):
    """One C occurrence: K is json.dumps(key, ensure_ascii=True), cut to 80 encoded characters with '...'."""
    k = json.dumps(key, ensure_ascii=True)
    if len(k) > 80:
        k = k[:77] + "..."
    return f"honesty-stop-gate: configuration refusal {i}/{n}: key={k} class={cls}\n"


# ---- §2 / §3 / §4 exact protocol text -------------------------------------------------------------
ORDINARY_HEAD = "⚠ UNVERIFIED LIVE-STATE CLAIM IN THIS TURN"
BG_HEAD_ONE = ("BACKGROUND TASK CONTRADICTION — this completion claim names a task the Stop payload reports as "
               "{status}. Check that task's current state and correct the claim; the background-task list grants "
               "no verification credit.")
BG_HEAD_MIXED = ("BACKGROUND TASK CONTRADICTION — completion claims name tasks the Stop payload reports as "
                 "nonterminal. Check those tasks' current state and correct the claims; the background-task list "
                 "grants no verification credit.")
PROMPT_NOT_OBSERVED_REASON = (
    "CANNOT CHECK — the Stop prompt was not observed in the admitted transcript records; no transcript probe credit "
    "was used. The supplied final message was scanned without tool evidence. Wait for the transcript to catch up or "
    "remove the unsupported claim.")
IDENTITY_INVALID_REASON = ("CANNOT CHECK — Stop prompt_id and session_id, when present, must be nonblank strings. "
                           "No transcript probe credit was used.")
IDENTITY_INVALID_FINAL = " The supplied final message was scanned without tool evidence."
IDENTITY_INVALID_NOFINAL = " No final message string was supplied; no claim scan was performed."
OR_NOTE = "  • Probe of deploy: status masked by an OR chain; run the probe as its own call."
LATER_NOTE = "  • Probe of deploy: status masked by a later command; run the probe as its own call."
BACKGROUND_NOTE = "  • Probe of deploy: run in the background, so its status was not observed; run the probe as its own call."


def config_refused_reason(n):
    return (f"CANNOT CHECK — configuration contains {n} refused entries; run --check-config and correct the "
            f"configuration. No claim scan was performed.")


# ---- §2 complete vectors -------------------------------------------------------------------------
TS_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")
INIT = dict(
    schema_version=2, mode="stop", stage="INPUT_INVALID", outcome="CANNOT CHECK", reason_code=None,
    coverage="none", records_inspected=None, findings_count=None, exit_status=0, exception_class=None,
    prompt_binding="not-checked", session_binding="not-checked", claim_attribution="not-checked",
    identity_excluded_count=None, identity_missing_count=None, identity_invalid_count=None,
    background_coverage="not-checked", background_invalid_count=None, background_contradictions=None,
    config_source="not-loaded", config_refusal_count=None, reentry_flag="not-checked",
    protocol_delivery="not-required", delivery_error=None)
POST = dict(
    INIT, stage="SCAN", outcome="BLOCK", reason_code="UNBACKED_CLAIM", coverage="transcript+optional-final",
    records_inspected=0, findings_count=1, prompt_binding="bound", session_binding="bound",
    claim_attribution="conservative-envelope", identity_excluded_count=0, identity_missing_count=0,
    identity_invalid_count=0, background_coverage="reported", background_invalid_count=0,
    background_contradictions=0, config_source="explicit", config_refusal_count=0, reentry_flag="false",
    protocol_delivery="write-flush-ok", delivery_error=None)
SCHEMA2_KEYS = frozenset(INIT) | {"timestamp", "pid"}
assert len(SCHEMA2_KEYS) == 26
# §6 shorthands for (prompt_binding, session_binding, claim_attribution)
BND = ("bound", "bound", "conservative-envelope")
LEG = ("UNMEASURED", "bound", "legacy-last-human")
LEG0 = ("UNMEASURED", "UNMEASURED", "legacy-last-human")
FO = ("UNMEASURED", "bound", "final-only")
# A re-entry carries what the scan found; `expected` is the record of the same stop without the flag.
def reentry(expected):
    return dict(expected, stage="REENTRY", outcome="SKIP_REENTRY", reentry_flag="true", protocol_delivery="not-required")


CFG1 = dict(INIT, stage="CONFIG", outcome="CANNOT CHECK", reason_code="CONFIG_REFUSED", coverage="none",
            reentry_flag="false", config_source="explicit", config_refusal_count=1,
            protocol_delivery="write-flush-ok")


def binding(triple):
    p, s, a = triple
    return dict(prompt_binding=p, session_binding=s, claim_attribution=a)


def scanned(kind, bindings=BND, **overlay):
    """POST adjusted for a scanned verdict: P (PASS, findings 0, no response), UCB, BG, or CC with a code."""
    rec = dict(POST, **binding(bindings))
    if kind == "P":
        rec.update(outcome="PASS", reason_code="PASS", findings_count=0, protocol_delivery="not-required")
    elif kind == "UCB":
        pass
    elif kind == "BG":
        rec.update(outcome="BLOCK", reason_code="BACKGROUND_CONTRADICTION", background_contradictions=1)
    elif kind.startswith("CC:"):
        rec.update(outcome="CANNOT CHECK", reason_code=kind[3:])
    else:
        raise ValueError(kind)
    rec.update(overlay)
    return rec


# ---- §6 record builders ---------------------------------------------------------------------------
def _meta(rec, p, s, side):
    if p is not OMIT:
        rec["promptId"] = p
    if s is not OMIT:
        rec["sessionId"] = s
    if side is not OMIT:
        rec["isSidechain"] = side
    return rec


def H(p="P", s="S", side=False, text="status?", **extra):
    """User record whose message.content is a string (a human-looking record)."""
    rec = _meta({"type": "user", "message": {"content": text}}, p, s, side)
    rec.update(extra)          # e.g. origin="notification" / promptSource=... are record fields (§6)
    return rec


def U(id="u", cmd="pgrep -af deploy", s="S", p=OMIT, side=False):
    return _meta({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": id, "name": "Bash", "input": {"command": cmd}}]}}, p, s, side)


def R(id="u", p="P", s="S", side=False, body="1234 deploy", err=OMIT):
    block = {"type": "tool_result", "tool_use_id": id, "content": body}
    if err is not OMIT:
        block["is_error"] = err
    return _meta({"type": "user", "message": {"content": [block]}}, p, s, side)


def A(text, s="S", p=OMIT, side=False):
    return _meta({"type": "assistant", "message": {"content": [{"type": "text", "text": text}]}}, p, s, side)


def W(body, id="w", s="S", p=OMIT, side=OMIT):     # §6:324 W(body,id=w,s=S,p=-): no isSidechain field
    return _meta({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": id, "name": "Write",
         "input": {"file_path": "report.md", "content": body}}]}}, p, s, side)


# ---- the runner -------------------------------------------------------------------------------------
STUB_PROBES = ("pgrep", "ps", "pidof", "systemctl", "curl", "tail", "tee", "cat", "echo", "printf", "true",
               "sleep", "grep", "check", "nonexistent-verifier-9f3a")   # check: the bg single-word T command


@dataclass
class Run:
    rc: int
    out: str
    err: str
    pid: int
    stages: list = field(default_factory=list)
    stage_text: str = ""

    @property
    def lines(self):
        return self.out.splitlines()

    @property
    def response(self):
        """The decoded protocol object, or None for empty stdout. Raises AssertionError on any other shape."""
        if self.out == "":
            return None
        assert self.out.endswith("\n") and len(self.lines) == 1, f"protocol stdout is not one line: {self.out!r}"
        obj = json.loads(self.lines[0])
        assert obj.get("decision") == "block" and isinstance(obj.get("reason"), str), obj
        return obj

    @property
    def reason(self):
        r = self.response
        return None if r is None else r["reason"]

    @property
    def stage(self):
        assert len(self.stages) == 1, f"expected exactly one stage record, got {len(self.stages)}"
        return self.stages[0]


class Gate:
    """A fixture-owned copy of the hook with its own config, transcript, stage log and stub PATH."""

    def __init__(self, root):
        self.root = Path(root)
        self.dir = self.root / "hook"
        self.dir.mkdir(parents=True)
        self.hook = self.dir / "honesty_stop_gate.py"
        shutil.copyfile(SOURCE, self.hook)
        self.config_path = self.root / "selected.json"
        self.transcript = self.root / "transcript.jsonl"
        self.stage_log = self.root / "stage" / "stage.jsonl"
        self.stage_log.parent.mkdir()
        self.executed = self.root / "probe-was-executed"
        self.bin = self.root / "bin"
        self.bin.mkdir()
        for name in STUB_PROBES:
            stub = self.bin / name
            stub.write_text("#!/bin/sh\nprintf unexpected > " + shlex.quote(str(self.executed)) + "\nexit 97\n",
                            encoding="utf-8")
            stub.chmod(0o755)
        self.home = self.root / "gate-home"   # guard/tests/conftest.py:113-114 already owns tmp_path/"home"
        self.home.mkdir()

    def default_config(self, data):
        """Write the default-location config (next to the copied hook). bytes are written raw."""
        p = self.dir / "honesty_gate.config.json"
        if isinstance(data, bytes):
            p.write_bytes(data)
        else:
            p.write_text(json.dumps(data), encoding="utf-8")
        return p

    def env(self, config, path=None, extra=None):
        env = {"PATH": path if path is not None else str(self.bin), "HOME": str(self.home),
               "USERPROFILE": str(self.home), "LC_ALL": "C.UTF-8", "PYTHONUTF8": "1",
               "PYTHONDONTWRITEBYTECODE": "1", "HONESTY_GATE_STAGE_LOG": str(self.stage_log)}
        if config is OMIT:
            pass                                   # no selected config: default location
        elif isinstance(config, Path):
            env["HONESTY_GATE_CONFIG"] = str(config)   # a path the row prepared (missing, directory, ...)
        elif isinstance(config, bytes):
            self.config_path.write_bytes(config)
            env["HONESTY_GATE_CONFIG"] = str(self.config_path)
        else:
            self.config_path.write_text(json.dumps(config), encoding="utf-8")
            env["HONESTY_GATE_CONFIG"] = str(self.config_path)
        env.update(extra or {})
        return env

    def payload(self, records, final=C, **delta):
        """§6 default payload with a delta; a delta value of OMIT removes the key."""
        if records is not None:
            self.transcript.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")
        p = {"transcript_path": str(self.transcript), "session_id": "S", "prompt_id": "P",
             "stop_hook_active": False, "background_tasks": [], "last_assistant_message": final}
        for k, v in delta.items():
            if v is OMIT:
                p.pop(k, None)
            else:
                p[k] = v
        if final is OMIT:
            p.pop("last_assistant_message", None)
        return p

    def run(self, records=None, final=C, config=C0, raw_payload=None, path=None, extra_env=None,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell_prefix=None, **delta):
        """One Stop invocation. records=None reuses the transcript already on disk (two-invocation rows)."""
        if records is None and not self.transcript.exists():
            records = [H()]
        body = raw_payload if raw_payload is not None else json.dumps(self.payload(records, final, **delta))
        argv = [sys.executable, str(self.hook)]
        if shell_prefix:
            argv = ["/bin/sh", "-c", shell_prefix + ' "$@"', "sh", *argv]
        before = self.stage_log.read_text(encoding="utf-8").splitlines() if self.stage_log.exists() else []
        proc = subprocess.Popen(argv, env=self.env(config, path, extra_env), stdin=subprocess.PIPE,
                                stdout=stdout, stderr=stderr, text=True)
        out, err = proc.communicate(body, timeout=60)
        text = self.stage_log.read_text(encoding="utf-8") if self.stage_log.exists() else ""
        new = text.splitlines()[len(before):]
        stages = []
        for line in new:
            try:
                stages.append(json.loads(line))
            except ValueError:
                stages.append({"__unparsed__": line})
        assert not self.executed.exists(), "a command named in a fixture transcript was executed"
        return Run(proc.returncode, out or "", err or "", proc.pid, stages, text)

    def module(self):
        """The copied hook imported in-process, for helper-level rows (splitter, lexical helper, emission)."""
        spec = importlib.util.spec_from_file_location("honesty_stop_gate_p1_copy", self.hook)
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


# ---- assertions ---------------------------------------------------------------------------------
def assert_verdict(run, kind, code=None, reason_prefix=None, contains=()):
    """Schema-1-visible verdict: rc 0, no traceback, one stage record, decision, outcome and reason_code."""
    assert run.rc == 0, (run.rc, run.err)
    assert "Traceback" not in run.err, run.err
    st = run.stage
    got = (st.get("outcome"), st.get("reason_code"))
    if kind == "P":
        assert run.out == "", run.out
        assert got == ("PASS", "PASS"), got
    elif kind == "UCB":
        assert run.reason is not None and run.reason.startswith(ORDINARY_HEAD), run.out
        assert got == ("BLOCK", "UNBACKED_CLAIM"), got
    elif kind == "BG":
        assert run.reason is not None and run.reason.startswith("BACKGROUND TASK CONTRADICTION — "), run.out
        assert got == ("BLOCK", "BACKGROUND_CONTRADICTION"), got
    elif kind == "CC":
        assert run.reason is not None and run.reason.startswith("CANNOT CHECK — "), run.out
        assert got == ("CANNOT CHECK", code), got
    elif kind == "SKIP":
        assert (run.out, run.err) == ("", ""), (run.out, run.err)
        assert got == ("SKIP_REENTRY", code), got
    else:
        raise ValueError(kind)
    if reason_prefix is not None:
        assert run.reason is not None and run.reason.startswith(reason_prefix), run.reason
    for text in contains:
        assert run.reason is not None and text in run.reason, (text, run.reason)


def assert_record(run, expected, stderr=None):
    """The 26 base fields and, on refusal, the classes from the expected diagnostics."""
    st = run.stage
    keys = SCHEMA2_KEYS
    if expected["config_refusal_count"]:
        keys = keys | {"config_refusal_classes"}
        # Re-entry is silent. Its expected record comes from the first Stop.
        classes = expected.get("config_refusal_classes") or sorted(set(re.findall(r" class=([A-Z_]+)\n", stderr or "")))
        assert classes and st.get("config_refusal_classes") == classes
    assert set(st) == keys, sorted(set(st) ^ keys)
    assert isinstance(st["timestamp"], str) and TS_RE.fullmatch(st["timestamp"]), st["timestamp"]
    assert type(st["pid"]) is int and st["pid"] == run.pid, (st["pid"], run.pid)
    got = {k: v for k, v in st.items() if k not in ("timestamp", "pid")}
    want = dict(expected)
    # Type-strict: in Python True == 1 and 1 == 1.0, but the plan's counts are integers and its flags are enum strings
    # (§2 :130-142, :148), so an equal value of another JSON type is a mismatch.
    diff = {k: (got.get(k), want.get(k)) for k in want
            if got.get(k) != want.get(k) or type(got.get(k)) is not type(want.get(k))}
    assert not diff, diff
    if stderr is not None:
        assert run.err == stderr, (run.err, stderr)


def rows(table):
    """pytest params from (class, name, case) triples; the id carries the baseline class."""
    import pytest
    out = []
    for cls, name, case in table:
        assert cls in ("red", "control", "char"), cls
        out.append(pytest.param(case, id=f"{cls}-{name}"))
    return out
