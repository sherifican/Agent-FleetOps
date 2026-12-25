"""v0.1.11 P1 acceptance gate: configuration, re-entry and stage order (R2/R8), protocol delivery (R10), record width
and stage-log faults (plan v3.2 §6 table "Config/reentry/order (R2/R8)", every row; from the table "`|&`, status
cause, delivery, schema and inventory" the delivery_*, schema_max_width and stage_once_faults rows and the read-end
paragraph at :511).

Orchestrator-owned; the builder reads it and never edits it. The support module's stub PATH records execution of
fixture command names routed through it; it does not observe absolute-path or shell-builtin execution, and
in-process spies establish only the calls they explicitly record. `test_*_verdict` checks only what ed85730's
schema-1 record and stdout carry, plus the calls a row's own recording double observes; `test_*_record` checks the
26-key schema-2 record and the exact stderr. Config rows use the strict default fixture ([H()], ids P/S, background
[], flag false), so a scanned record is TC/BND with no I/B line; their record tests also assert that the fixture
root path and every planted sentinel stay out of stderr and the stage log (plan :445).

Delivery rows run the copied hook as a subprocess: fd 1 is a pipe whose reader the parent closed before the child
started, fd 1 closed with `>&-`, or a driver replaces os.write for fd 1 only and then runs the hook with runpy, so the
stage log keeps its own real fd (:511). Stream rows (non-fd stdout), the cleanup guard and the stage-log faults run the
copied module in process; there the stage record's pid is this process's pid.
"""
import builtins
import contextlib
import errno
import io
import json
import os
import selectors
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (C, Q, H, U, R, W, OMIT, C0, INIT, POST, CFG1, reentry, SCHEMA2_KEYS,  # noqa: E402
                              F_LINE, I_UNMEASURED, D_LINE, ORDINARY_HEAD, IDENTITY_INVALID_REASON,
                              IDENTITY_INVALID_FINAL, Gate, Run, assert_verdict, assert_record, c_line,
                              config_refused_reason, scanned, rows)

FRB = "The batch is frobnicated."
CELERY = "The celery is still running."
VC = ["pgrep", "ps"]
BAD_ID = 7                     # a present non-string prompt_id: invalid payload identity (§3 :220)
MISSING_VERIFIER = "nonexistent-verifier-9f3a"
# Reasons the plan keeps verbatim (§2 stage order 3: "preserve the reason strings ... at :1803-1816 and :1819-1826").
UNSET = "CANNOT CHECK — Transcript path is absent."
SHAPE = "CANNOT CHECK — malformed transcript JSON"
# Selected-config sentinels resolved in _run_case (a JSON string document would be passed as bytes instead).
MISSING, DIRECTORY, DENIED, MODE000 = "@missing", "@directory", "@denied", "@mode000"


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def _selected(run, outcome, code):
    """rc 0, no traceback, exactly one stage record carrying the selected verdict (schema-1 visible)."""
    assert run.rc == 0, (run.rc, run.err)
    assert "Traceback" not in run.err, run.err
    st = run.stage
    assert (st.get("outcome"), st.get("reason_code")) == (outcome, code), st


def _protocol_line(line):
    """One newline-terminated JSON block line carrying the ordinary renderer."""
    assert line.endswith("\n") and line.count("\n") == 1, line
    obj = json.loads(line)
    assert obj.get("decision") == "block" and obj["reason"].startswith(ORDINARY_HEAD), obj


# ---- driver: os.write replaced for fd 1 only, or one config read denied; then the copied hook runs as __main__ ----
DRIVER = r'''
import builtins, errno, io, json, os, runpy, sys
mode, side, target = os.environ.pop("P1_MODE"), os.environ.pop("P1_SIDE"), os.environ.pop("P1_TARGET", "")
real_io_open, real_os_open, real_write = io.open, os.open, os.write
calls = []


def is_target(path):
    try:
        return bool(target) and os.path.realpath(os.fspath(path)) == os.path.realpath(target)
    except TypeError:
        return False


if mode == "read-denied":
    def denied_open(file, *args, **kwargs):
        if is_target(file):
            calls.append("open")
            raise PermissionError(errno.EACCES, "injected")
        return real_io_open(file, *args, **kwargs)

    def denied_os_open(path, *args, **kwargs):
        if is_target(path):
            calls.append("os.open")
            raise PermissionError(errno.EACCES, "injected")
        return real_os_open(path, *args, **kwargs)
    builtins.open = io.open = denied_open
    os.open = denied_os_open
else:
    def write(fd, data):
        if fd != 1:
            return real_write(fd, data)
        data = bytes(data)
        calls.append(data.decode("utf-8", "replace"))
        if mode == "short":
            real_write(fd, data[:-1])
            return len(data) - 1
        if mode == "accept-then-fail":
            real_write(fd, data)
            raise OSError(errno.EIO, "injected")
        if mode == "epipe":
            raise BrokenPipeError(errno.EPIPE, "injected")
        if mode == "eio":
            raise OSError(errno.EIO, "injected")
        raise AssertionError(mode)
    os.write = write

hook = sys.argv[1]
sys.argv = [hook]
try:
    runpy.run_path(hook, run_name="__main__")
finally:
    with real_io_open(side, "w", encoding="utf-8") as fh:
        json.dump(calls, fh)
'''


def driver(gate, mode, target=""):
    """Gate.run kwargs that exec `python driver.py hook` in place of `python hook` (same pid), and the calls file."""
    script = gate.root / "p1_driver.py"
    script.write_text(DRIVER, encoding="utf-8")
    side = gate.root / "p1_driver_calls.json"
    prefix = 'set -- "$1" ' + shlex.quote(str(script)) + ' "$2"; exec'
    return dict(shell_prefix=prefix, extra_env={"P1_MODE": mode, "P1_SIDE": str(side), "P1_TARGET": target}), side


def driver_calls(side):
    assert side.exists(), "the driver wrote no call record"
    return json.loads(side.read_text(encoding="utf-8"))


def _empty_path(gate):
    """[A16] a fixture-owned PATH directory that is empty, so the verifier name cannot resolve."""
    empty = gate.root / "empty-path"
    empty.mkdir()
    assert not (empty / MISSING_VERIFIER).exists() and shutil.which(MISSING_VERIFIER, path=str(empty)) is None
    return empty


# ---- Config/reentry/order rows (§6 :447-474) ----------------------------------------------------------------------
def K(kind, expect, stderr="", *, code=None, reason=None, prefix=None, private=(), records=None, final=C,
      config=C0, default=None, transcript=None, path=None, no_config_open=False, **delta):
    """One Stop case. kind: P/UCB/CC/SKIP as in the support module, or SI (CANNOT CHECK/SCAN_INCOMPLETE).
    no_config_open: the selected config path must never be opened; the read-denied driver aimed at that path
    records any open (rulings R-P1-6, R-P1-7)."""
    return dict(kind=kind, expect=expect, stderr=stderr, code=code, reason=reason, prefix=prefix, private=private,
                records=records, final=final, config=config, default=default, transcript=transcript, path=path,
                no_config_open=no_config_open, delta=delta)


def refused(config, lines, n=1, source="explicit", **kw):
    """CC(CONFIG_REFUSED) on CFG1 (INIT plus the CONFIG overlay), N counting every refusal occurrence (§5 D3)."""
    return K("CC", dict(CFG1, config_refusal_count=n, config_source=source), "".join(lines), code="CONFIG_REFUSED",
             reason=config_refused_reason(n), config=config, **kw)


def cl(key, cls, i=1, n=1):
    return c_line(i, n, key, cls)


# (name, document bytes, CLASS). READING: invalid UTF-8 is a Unicode decode error, so DOCUMENT_INVALID (§2 :200).
DOCS = [("brace", b"{bad", "DOCUMENT_INVALID"), ("utf8", b'{"subjects": ["\xff"]}', "DOCUMENT_INVALID"),
        ("null", b"null", "DOCUMENT_NON_OBJECT"), ("list", b"[]", "DOCUMENT_NON_OBJECT"),
        ("false", b"false", "DOCUMENT_NON_OBJECT"), ("two", b"2", "DOCUMENT_NON_OBJECT"),
        ("string", b'"x"', "DOCUMENT_NON_OBJECT")]
TRUTHY = [("str_false", "false"), ("yes", "yes"), ("str_zero", "0"), ("one", 1), ("list_one", [1]),
          ("object", {"x": 1})]
FALSY = [("null", None), ("zero", 0), ("empty_string", ""), ("empty_list", []), ("empty_object", {})]
PAD = "x" * 20000              # W bodies of ~20 KB and ~40 KB bracket the repaired 32768-byte write_max_bytes
SCAN_OK = scanned("UCB")
FLAG_INVALID = scanned("UCB", reentry_flag="invalid")
TP_UNSET_REC = dict(INIT, stage="TRANSCRIPT_UNAVAILABLE", reason_code="TP_UNSET", reentry_flag="invalid",
                    protocol_delivery="write-flush-ok")
SHAPE_REC = dict(INIT, stage="TRANSCRIPT_INVALID", reason_code="TRANSCRIPT_SHAPE", reentry_flag="false",
                 protocol_delivery="write-flush-ok")
# [A1][B1] final-only IDENTITY overlay: invalid payload ID, so selection never ran (three identity counters null).
IDENTITY_FO = dict(POST, stage="IDENTITY", outcome="CANNOT CHECK", reason_code="IDENTITY_INPUT_INVALID",
                   coverage="final-only", prompt_binding="UNMEASURED", session_binding="UNMEASURED",
                   claim_attribution="final-only", identity_excluded_count=None, identity_missing_count=None,
                   identity_invalid_count=None, records_inspected=0, findings_count=0, config_refusal_count=1)

CONFIG = [
    ("red", "cfg_typo_discriminating",
     refused({"verification_commands": VC, "claim_pattern": ["frobnicated"]}, [cl("claim_pattern", "UNKNOWN_KEY")],
             final=FRB)),
    ("red", "cfg_empty_key",
     refused({"verification_commands": VC, "": ["frobnicated"]}, [cl("", "UNKNOWN_KEY")], final=FRB)),
    ("control", "cfg_valid_custom_control",
     K("UCB", SCAN_OK, config={"verification_commands": VC, "claim_patterns": ["frobnicated"]}, final=FRB)),
    ("control", "cfg_base_control", K("P", scanned("P"), config={"verification_commands": VC}, final=FRB)),
    # READING: missing or non-file selection is PATH_UNAVAILABLE; an OS read error on a file is DOCUMENT_UNREADABLE.
    ("red", "cfg_path_faults-missing", refused(MISSING, [cl("configuration", "PATH_UNAVAILABLE")])),
    ("red", "cfg_path_faults-directory", refused(DIRECTORY, [cl("configuration", "PATH_UNAVAILABLE")])),
    ("red", "cfg_path_faults-read_denied", refused(DENIED, [cl("configuration", "DOCUMENT_UNREADABLE")])),
    ("red", "cfg_path_faults-mode000", refused(MODE000, [cl("configuration", "DOCUMENT_UNREADABLE")])),
    *[("red", f"cfg_document_faults-selected-{name}", refused(doc, [cl("configuration", cls)]))
      for name, doc, cls in DOCS],
    *[("red", f"cfg_document_faults-default-{name}",
       refused(OMIT, [cl("configuration", cls)], source="default", default=doc)) for name, doc, cls in DOCS],
    ("control", "cfg_absent_default-claim", K("UCB", scanned("UCB", config_source="default"), config=OMIT)),
    ("control", "cfg_absent_default-hello", K("P", scanned("P", config_source="default"), config=OMIT, final=Q)),
    ("control", "cfg_empty_object-claim", K("UCB", SCAN_OK, config={})),
    ("control", "cfg_empty_object-hello", K("P", scanned("P"), config={}, final=Q)),
    ("control", "cfg_annotations",
     K("UCB", SCAN_OK, config={"//explanation": "secret sentinel", "_comment": "sentinel"}, private=("sentinel",))),
    ("control", "cfg_field_default-claim",
     K("UCB", scanned("UCB", config_refusal_count=1), cl("subjects", "FIELD_DEFAULT"),
       config={"verification_commands": VC, "subjects": None})),
    ("control", "cfg_field_default-probe",
     K("P", scanned("P", records_inspected=2, config_refusal_count=1), cl("subjects", "FIELD_DEFAULT"),
       config={"verification_commands": VC, "subjects": None}, records=[H(), U(), R()])),
    ("control", "cfg_regex_default-claim",
     K("UCB", scanned("UCB", config_refusal_count=1), cl("subjects", "REGEX_DEFAULT"),
       config={"verification_commands": VC, "subjects": ["SECRET["]}, private=("SECRET",))),
    ("control", "cfg_regex_default-probe",
     K("P", scanned("P", records_inspected=2, config_refusal_count=1), cl("subjects", "REGEX_DEFAULT"),
       config={"verification_commands": VC, "subjects": ["SECRET["]}, records=[H(), U(), R()],
       private=("SECRET",))),
    # READING: final Q, so the W(C) body alone decides the verdict; with final C the drop would not discriminate.
    ("control", "cfg_drop_entries-skip_path",
     K("UCB", scanned("UCB", records_inspected=1, config_refusal_count=1), cl("write_skip_paths", "ENTRY_DROPPED"),
       config={"write_skip_paths": ["*"]}, records=[H(), W(C)], final=Q)),
    # READING: "SECRET/**" also names nothing under the unchanged _skip_pattern_ok (no literal basename, one named
    # directory segment), so this two-entry form has two occurrences; the row's count=1 fixture is the one above.
    ("control", "cfg_drop_entries-skip_paths_private",
     K("UCB", scanned("UCB", records_inspected=1, config_refusal_count=2),
       cl("write_skip_paths", "ENTRY_DROPPED", 1, 2) + cl("write_skip_paths", "ENTRY_DROPPED", 2, 2),
       config={"write_skip_paths": ["*", "SECRET/**"]}, records=[H(), W(C)], final=Q, private=("SECRET",))),
    ("control", "cfg_drop_entries-skip_suffix",
     K("UCB", scanned("UCB", records_inspected=1, config_refusal_count=1), cl("write_skip_suffixes", "ENTRY_DROPPED"),
       config={"write_skip_suffixes": [".md"]}, records=[H(), W(C)], final=Q)),
    ("control", "cfg_limit_clamp",
     K("UCB", scanned("UCB", config_refusal_count=1), cl("write_max_bytes", "LIMIT_CLAMPED"),
       config={"write_max_bytes": 16384})),
    # "normal scan at repaired 32768": a 20 KB body is scanned (16384 not applied), a 40 KB one exceeds the repair
    # (default 65536 not kept). The ordinary-only SCAN_INCOMPLETE reason keeps the ordinary header (§7 :540), so no
    # "CANNOT CHECK — " prefix is asserted for it.
    ("control", "cfg_limit_clamp-body_20k",
     K("UCB", scanned("UCB", records_inspected=1, config_refusal_count=1), cl("write_max_bytes", "LIMIT_CLAMPED"),
       config={"write_max_bytes": 16384}, records=[H(), W(PAD + "\n" + C + "\n")], final=Q)),
    ("control", "cfg_limit_clamp-body_40k",
     K("SI", scanned("CC:SCAN_INCOMPLETE", records_inspected=1, findings_count=1, config_refusal_count=1),
       cl("write_max_bytes", "LIMIT_CLAMPED"), config={"write_max_bytes": 16384},
       records=[H(), W(PAD + PAD + "\n" + C + "\n")], final=Q)),
    # Document order equals creation order here (completion_pattern, then non_subjects in the normalizer).
    ("control", "cfg_multiple_occurrences-claim",
     K("UCB", scanned("UCB", config_refusal_count=2),
       cl("completion_pattern", "FIELD_DEFAULT", 1, 2) + cl("non_subjects", "FIELD_DEFAULT", 2, 2),
       config={"completion_pattern": None, "non_subjects": [None], "subjects": ["celery"]}, final=CELERY)),
    ("control", "cfg_multiple_occurrences-probe",
     K("P", scanned("P", records_inspected=2, config_refusal_count=2),
       cl("completion_pattern", "FIELD_DEFAULT", 1, 2) + cl("non_subjects", "FIELD_DEFAULT", 2, 2),
       config={"completion_pattern": None, "non_subjects": [None], "subjects": ["celery"]}, final=CELERY,
       records=[H(), U(cmd="pgrep -af celery"), R(body="1234 celery")])),
    # READING: the loader's unknown-key occurrence precedes the normalizer's verify_hint repair (creation-site order).
    ("red", "cfg_mixed_fatal_repair",
     refused({"typo": "SECRET", "verify_hint": None},
             [cl("typo", "UNKNOWN_KEY", 1, 2), cl("verify_hint", "FIELD_DEFAULT", 2, 2)], n=2, private=("SECRET",))),
    ("control", "cfg_resolution_is_not_runtime_refusal",
     K("UCB", SCAN_OK, config={"verification_commands": [MISSING_VERIFIER]}, path="@empty")),
    # §2 :205 "no config/transcript access": the selected config is never opened (ruling R-P1-6).
    ("control", "flag_true_no_access",
     K("SKIP", reentry(dict(INIT, reason_code="TP_TYPE")), code="TP_TYPE", config=b"{bad", stop_hook_active=True, transcript_path={"bad": "type"}, no_config_open=True)),
    ("control", "flag_false_or_absent-false", K("UCB", SCAN_OK, stop_hook_active=False)),
    ("control", "flag_false_or_absent-absent",
     K("UCB", scanned("UCB", reentry_flag="absent"), stop_hook_active=OMIT)),
    *[("red", f"flag_invalid_truthy-{name}", K("UCB", FLAG_INVALID, F_LINE, stop_hook_active=value))
      for name, value in TRUTHY],
    *[("control", f"flag_invalid_falsy-{name}", K("UCB", FLAG_INVALID, F_LINE, stop_hook_active=value))
      for name, value in FALSY],
    # §2 :206 "preserve the reason strings", §7 :535 "reasons unchanged": the whole reason is compared.
    *[(cls, f"flag_bad_transcript-{name}",
       K("CC", TP_UNSET_REC, F_LINE, code="TP_UNSET", reason=UNSET + " Final message was not scanned independently.",
         stop_hook_active=value, transcript_path=OMIT))
      for cls, group in (("red", TRUTHY), ("control", FALSY)) for name, value in group],
    # §6 :470 "no C/I/B; loader not called": the selected config is never opened (ruling R-P1-7).
    ("control", "stage_transcript_before_config",
     K("CC", SHAPE_REC, code="TRANSCRIPT_SHAPE", reason=SHAPE, transcript=json.dumps(H()) + "\n{\n",
       config={"typo": 1}, prompt_id=BAD_ID, no_config_open=True)),
    ("red", "stage_config_before_identity",
     refused({"typo": 1}, [cl("typo", "UNKNOWN_KEY")], prompt_id=BAD_ID)),
    ("red", "stage_identity_after_repairs",
     K("CC", IDENTITY_FO, cl("subjects", "FIELD_DEFAULT") + I_UNMEASURED, code="IDENTITY_INPUT_INVALID",
       reason=IDENTITY_INVALID_REASON + IDENTITY_INVALID_FINAL, config={"subjects": None}, final=Q,
       prompt_id=BAD_ID)),
]


def _run_case(gate, case):
    kw = dict(records=case["records"], final=case["final"], **case["delta"])
    if case["default"] is not None:
        gate.default_config(case["default"])
    if case["transcript"] is not None:
        gate.transcript.write_text(case["transcript"], encoding="utf-8")
    if case["path"] == "@empty":
        kw["path"] = str(_empty_path(gate))
    config, side, restore = case["config"], None, None
    if config == MISSING:
        config = gate.root / "absent-config.json"
    elif config == DIRECTORY:
        config = gate.root / "config-directory"
        config.mkdir()
    elif config in (DENIED, MODE000):
        gate.config_path.write_text("{}", encoding="utf-8")
        if config == DENIED:
            extra, side = driver(gate, "read-denied", target=str(gate.config_path))
            kw.update(extra)
        elif os.geteuid() != 0:
            gate.config_path.chmod(0)
            restore = gate.config_path
        elif os.path.isfile("/proc/self/mem"):       # opens, and then fails to read, for root too
            gate.config_path.unlink()
            gate.config_path.symlink_to("/proc/self/mem")
        else:
            pytest.skip("root reads a file of mode 000, and there is no /proc/self/mem that fails to read")
        config = gate.config_path
    if case["no_config_open"]:
        extra, side = driver(gate, "read-denied", target=str(gate.config_path))
        kw.update(extra)
    try:
        run = gate.run(config=config, **kw)
    finally:
        if restore is not None:
            restore.chmod(0o600)
    return run, side


@pytest.mark.parametrize("case", rows(CONFIG))
def test_config_verdict(gate, case):
    run, side = _run_case(gate, case)
    if case["kind"] == "SI":
        _selected(run, "CANNOT CHECK", "SCAN_INCOMPLETE")
        assert run.reason is not None, run.out
        # ruling R-P1-1, §7 :540: with no contradiction the reason is the exact ordinary renderer and header
        assert run.reason.startswith(ORDINARY_HEAD), run.reason
    else:
        assert_verdict(run, case["kind"], code=case["code"], reason_prefix=case["prefix"])
    if case["reason"] is not None:
        assert run.reason == case["reason"], run.reason
    if case["no_config_open"]:
        assert driver_calls(side) == [], "selected config opened before it may be loaded (plan :470/:205)"
    elif side is not None:
        assert driver_calls(side), "the injected read error never fired"


@pytest.mark.parametrize("case", rows(CONFIG))
def test_config_record(gate, case):
    run, _ = _run_case(gate, case)
    assert_record(run, case["expect"], stderr=case["stderr"])
    for text in (str(gate.root), *case["private"]):        # :445 no private config value/path in stderr or stage
        assert text not in run.err and text not in run.stage_text, text


def test_control_cfg_resolution_check_config(gate):
    """[A16] --check-config still fails on the unresolvable verifier under the same fixture-owned empty PATH."""
    env = gate.env({"verification_commands": [MISSING_VERIFIER]}, path=str(_empty_path(gate)))
    p = subprocess.run([sys.executable, str(gate.hook), "--check-config"], env=env, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 1, (p.stdout, p.stderr)
    assert "Traceback" not in p.stderr, p.stderr
    # Paired run under the stub PATH, where the name resolves to a stub: rc 0 ties the rc 1 above to the unresolvable
    # name (plan :464), and the stub must not have run.
    env = gate.env({"verification_commands": [MISSING_VERIFIER]}, path=str(gate.bin))
    p = subprocess.run([sys.executable, str(gate.hook), "--check-config"], env=env, capture_output=True, text=True,
                       timeout=60)
    assert p.returncode == 0 and not gate.executed.exists(), (p.returncode, p.stdout, p.stderr)


# ---- continuation rows: two invocations, one transcript, one caller-selected stage log (§6 :473-474) -------------
# (class, name, (flags, verdicts, records, stderr))
CONTINUATION = [
    ("red", "continuation_bad_flag_reblocks", (("false", "false"), ("UCB", "UCB"), (FLAG_INVALID, FLAG_INVALID),
                                               (F_LINE, F_LINE))),
    ("control", "continuation_true_skips", ((False, True), ("UCB", "SKIP"), (POST, reentry(POST)), ("", ""))),
]


def _two_invocations(gate, flags):
    runs = [gate.run(stop_hook_active=flag) for flag in flags]
    assert len(gate.stage_log.read_text(encoding="utf-8").splitlines()) == 2   # one record per invocation
    return runs


@pytest.mark.parametrize("case", rows(CONTINUATION))
def test_continuation_verdict(gate, case):
    flags, kinds, _, _ = case
    for run, kind in zip(_two_invocations(gate, flags), kinds):
        assert_verdict(run, kind, code="UNBACKED_CLAIM")


@pytest.mark.parametrize("case", rows(CONTINUATION))
def test_continuation_record(gate, case):
    flags, _, expects, errs = case
    for run, expect, err in zip(_two_invocations(gate, flags), expects, errs):
        assert_record(run, expect, stderr=err)


# ---- delivery subprocess rows (§6 :493-499; D5 :305-309) ------------------------------------------------------------
# (class, name, (final, setup, verdict, protocol_delivery, delivery_error, stderr)); stderr None = not observable
DELIVERY = [
    ("control", "delivery_healthy", (C, "healthy", "UCB", "write-flush-ok", None, "")),
    ("red", "delivery_closed_reader", (C, "closed_reader", "UCB", "failed", "BrokenPipeError", D_LINE)),
    # READING: "RED metadata: baseline silently loses block" — the schema-1 verdict passes at ed85730: control.
    ("control", "delivery_closed_fd1", (C, "closed_fd1", "UCB", "failed", "StdoutUnavailable", D_LINE)),
    ("control", "delivery_pass_closed-fd1", (Q, "closed_fd1", "P", "not-required", None, "")),
    ("control", "delivery_pass_closed-reader", (Q, "closed_reader", "P", "not-required", None, "")),
    ("red", "delivery_short_write", (C, "short", "UCB", "failed", "ShortWrite", D_LINE)),
    ("red", "delivery_no_duplicate", (C, "accept-then-fail", "UCB", "failed", "OSError", D_LINE)),
    ("red", "delivery_stderr_alias-injected_epipe", (C, "alias-epipe", "UCB", "failed", "BrokenPipeError", None)),
    ("red", "delivery_stderr_alias-injected_eio", (C, "alias-eio", "UCB", "failed", "OSError", None)),
    ("red", "delivery_stderr_alias-closed_reader", (C, "alias-closed_reader", "UCB", "failed", "BrokenPipeError",
                                                    None)),
]


def _deliver(gate, setup, final):
    if setup == "healthy":
        return gate.run(final=final), None
    if setup.endswith("closed_reader"):
        r, w = os.pipe()
        os.close(r)                 # the reader is gone before the child starts; no timing sleep (:494)
        try:
            run = gate.run(final=final, stdout=w, stderr=w if setup.startswith("alias") else subprocess.PIPE)
        finally:
            os.close(w)
        return run, None
    if setup == "closed_fd1":
        return gate.run(final=final, shell_prefix="exec >&-; exec"), None
    kw, side = driver(gate, setup.removeprefix("alias-"))
    if setup.startswith("alias-"):
        kw["stderr"] = subprocess.STDOUT          # fd 2 duplicates the protocol pipe
    return gate.run(final=final, **kw), side


@pytest.mark.parametrize("case", rows(DELIVERY))
def test_delivery_verdict(gate, case):
    final, setup, kind, _, _, _ = case
    run, side = _deliver(gate, setup, final)
    if kind == "P":
        assert_verdict(run, "P")
        return
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    if setup == "healthy":
        assert_verdict(run, "UCB")
    if side is None:
        return
    calls = driver_calls(side)
    assert len(calls) == 1, calls             # one os.write of the protocol line on fd 1 (D5 :305); no retry (:307)
    _protocol_line(calls[0])
    if setup == "short":
        assert run.out == calls[0][:-1], run.out              # partial bytes retained, never completed
    elif setup == "accept-then-fail":
        assert run.out in ("", calls[0]), run.out             # 0 or 1 newline-terminated JSON line, never 2
    else:
        assert run.out == "", run.out                         # D suppressed: no warning bytes reach the protocol pipe


@pytest.mark.parametrize("case", rows(DELIVERY))
def test_delivery_record(gate, case):
    final, setup, kind, delivery, error, stderr = case
    run, _ = _deliver(gate, setup, final)
    assert_record(run, scanned(kind, protocol_delivery=delivery, delivery_error=error), stderr=stderr)
    if setup in ("alias-epipe", "alias-eio"):
        assert run.out == "", run.out


# ---- in-process rows: non-fd stdout, cleanup guard, stage-log faults ------------------------------------------------
def _text(stream):
    return stream.getvalue() if isinstance(stream, io.StringIO) and not stream.closed else ""


def _forwarding(real, calls):
    """A transparent spy: one entry in `calls` per invocation, then the real function with the same arguments."""
    def spy(*args, **kwargs):
        calls.append(1)
        return real(*args, **kwargs)
    return spy


def _inproc(gate, monkeypatch, out, err, *, final=C, raw=None, stub_stage=False, faults=None, log=None, config=C0,
            scan_spy=None, select_spy=None, load_spy=None, module_setup=None, expected_base_exception=None):
    """Run the copied module's main() with the given stdout/stderr objects. Returns (Run, exception name, kept), where
    kept says sys.__stdout__ is the same object in the same open/closed state afterwards. `config` is the selected
    config; a `scan_spy` list gets one entry per call of the module's scan_turn (the seam §4:249 says tests
    replace). The module is imported with `out` and `err` already in place (ruling R-P1-25), so a stream it binds at
    import is the supplied one, not pytest's capture.

    v0.1.12 items 43/44/59: `select_spy` and `load_spy` are forwarding spies on select_records and load_config like
    `scan_spy`, installed before main(); a zero is a recorded absence of calls, never inferred from counters.
    `module_setup(mod, m)` runs after `faults`, before main(), with the imported module and the inner monkeypatch
    context. An Exception from main() is assertion data (its class name), as before. A BaseException that is not an
    Exception propagates unless it IS `expected_base_exception` (identity, not class): that one object is recorded the
    same way, with rc left None because main() never returned."""
    body = raw if raw is not None else json.dumps(gate.payload([H()], final))
    log = log or gate.stage_log
    monkeypatch.setenv("HONESTY_GATE_CONFIG", gate.env(config)["HONESTY_GATE_CONFIG"])
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(log))
    monkeypatch.setenv("PATH", str(gate.bin))       # stub probes only, as in Gate.run
    stubbed = []
    monkeypatch.setattr(sys, "argv", ["honesty_stop_gate.py"])
    monkeypatch.setattr(sys, "stdin", io.StringIO(body))
    before = log.read_text(encoding="utf-8").splitlines() if log.exists() else []
    original, was_closed = sys.__stdout__, getattr(sys.__stdout__, "closed", None)
    rc = exc = None
    with contextlib.ExitStack() as stack:
        stack.enter_context(contextlib.redirect_stdout(out))
        stack.enter_context(contextlib.redirect_stderr(err))
        mod = gate.module()
        for name, calls in (("scan_turn", scan_spy), ("select_records", select_spy), ("load_config", load_spy)):
            if calls is not None:
                monkeypatch.setattr(mod, name, _forwarding(getattr(mod, name), calls))
        if stub_stage:
            monkeypatch.setattr(mod, "_write_stage",
                                lambda record, *a, **k: stubbed.append(json.loads(json.dumps(record))))
        m = stack.enter_context(monkeypatch.context())
        if faults is not None:
            faults(m)
        if module_setup is not None:
            module_setup(mod, m)
        try:
            rc = mod.main()
        except Exception as e:                      # an escaping exception is assertion data, not a test error
            exc = type(e).__name__
        except BaseException as e:                  # only the one planted object is data; anything else propagates
            if expected_base_exception is None or e is not expected_base_exception:
                raise
            exc = type(e).__name__
    kept = sys.__stdout__ is original and getattr(sys.__stdout__, "closed", None) == was_closed
    assert not gate.executed.exists(), "a command named in a fixture transcript was executed"
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    stages = stubbed if stub_stage else [json.loads(line) for line in text.splitlines()[len(before):]]
    return Run(rc, _text(out), _text(err), os.getpid(), stages, text), exc, kept


def test_red_stage_config_before_identity_no_scan(gate, monkeypatch):
    """stage_config_before_identity (§6 :471 "C only; identity scanner not called"), ruling R-P1-6, v0.1.12 item 43.
    On a fatal configuration refusal, forwarding spies record zero calls to both select_records and scan_turn; null
    identity counters are checked separately and are not used as proof that selection did not run."""
    load_spy, select_spy, scan_spy = [], [], []
    raw = json.dumps(gate.payload([H()], C, prompt_id=BAD_ID))
    run, exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), raw=raw, config={"typo": 1},
                          scan_spy=scan_spy, select_spy=select_spy, load_spy=load_spy)
    assert load_spy == [1], load_spy        # the CONFIG stage was reached, so the zeros below are observations
    assert select_spy == [], f"select_records ran {len(select_spy)} time(s) after the fatal config refusal"
    assert scan_spy == [], f"scan_turn ran {len(scan_spy)} time(s) after the fatal config refusal"
    assert exc is None, exc
    _selected(run, "CANNOT CHECK", "CONFIG_REFUSED")
    assert run.reason == config_refused_reason(1), run.reason
    assert_record(run, CFG1, stderr=c_line(1, 1, "typo", "UNKNOWN_KEY"))


def test_stage_transcript_before_config_no_loader(gate, monkeypatch):
    """v0.1.12 item 44: CONFIG row stage_transcript_before_config in process. The malformed transcript is written first
    and the raw payload names it (gate.payload(None, ...) writes no transcript), so _inproc does not replace it. A
    forwarding spy records zero load_config calls (and zero selector/scanner calls). This is a different observation
    from the config-open recorder in _run_case/test_config_verdict, which stays."""
    gate.transcript.write_text(json.dumps(H()) + "\n{\n", encoding="utf-8")
    raw = json.dumps(gate.payload(None, C, prompt_id=BAD_ID))
    load_spy, select_spy, scan_spy = [], [], []
    run, exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), raw=raw, config={"typo": 1},
                          scan_spy=scan_spy, select_spy=select_spy, load_spy=load_spy)
    assert load_spy == [], f"load_config ran {len(load_spy)} time(s) before the transcript was usable"
    assert (select_spy, scan_spy) == ([], []), (select_spy, scan_spy)
    assert exc is None, exc
    _selected(run, "CANNOT CHECK", "TRANSCRIPT_SHAPE")
    assert run.reason == SHAPE, run.reason
    assert_record(run, SHAPE_REC, stderr="")


def test_reentry_no_loader(gate, monkeypatch):
    """v0.1.12 item 44, same seam on the re-entry exit (CONFIG row flag_true_no_access): stop_hook_active true with an
    unparseable selected config and a non-string transcript_path. Zero loader, selector and scanner calls, because the
    transcript comes first in the order of stages and is not usable."""
    raw = json.dumps(gate.payload(None, C, stop_hook_active=True, transcript_path={"bad": "type"}))
    load_spy, select_spy, scan_spy = [], [], []
    run, exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), raw=raw, config=b"{bad",
                          scan_spy=scan_spy, select_spy=select_spy, load_spy=load_spy)
    assert (load_spy, select_spy, scan_spy) == ([], [], []), (load_spy, select_spy, scan_spy)
    assert exc is None, exc
    _selected(run, "SKIP_REENTRY", "TP_TYPE")
    assert run.out == "", run.out
    assert_record(run, reentry(dict(INIT, reason_code="TP_TYPE")), stderr="")


def test_control_inproc_observers_fire(gate, monkeypatch):
    """Positive control for the item 43/44 spies: valid [H()], normal identity, {} config and final Q record exactly one
    loader, one selector and one scanner call, and PASS with empty stdout and stderr. The zero-call rows above can
    therefore fail."""
    load_spy, select_spy, scan_spy = [], [], []
    run, exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), final=Q, config={},
                          scan_spy=scan_spy, select_spy=select_spy, load_spy=load_spy)
    assert (load_spy, select_spy, scan_spy) == ([1], [1], [1]), (load_spy, select_spy, scan_spy)
    assert exc is None, exc
    _selected(run, "PASS", "PASS")
    assert (run.out, run.err) == ("", ""), (run.out, run.err)


class PlantedDeliveryInterrupt(KeyboardInterrupt):
    """Item 59's planted object. A KeyboardInterrupt subclass, so the hook's `except Exception` in delivery does not
    catch it; _inproc records it only when the very object is passed as expected_base_exception."""


def _raising_main(exc):
    def setup(mod, m):
        def main():
            raise exc
        m.setattr(mod, "main", main)
    return setup


@pytest.mark.parametrize("expected", ["other_object_same_class", "none"])
def test_control_inproc_unplanted_baseexception_propagates(gate, monkeypatch, expected):
    """_inproc seam control (plan 43/44/59): a BaseException that is not the planted object propagates, also when its
    class equals the planted object's class, and also when nothing was planted."""
    planted = PlantedDeliveryInterrupt("planted")
    raised = PlantedDeliveryInterrupt("raised")
    with pytest.raises(PlantedDeliveryInterrupt) as info:
        _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), stub_stage=True, module_setup=_raising_main(raised),
                expected_base_exception=planted if expected == "other_object_same_class" else None)
    assert info.value is raised


class Double(io.StringIO):
    """Non-fd, non-buffering stdout double recording every call; `mode` injects one fault (§6 :501)."""

    def __init__(self, mode):
        super().__init__()
        self.mode, self.events = mode, []
        if mode == "closed":
            super().close()

    def write(self, s):
        self.events.append(("write", s))
        if self.mode == "write-oserror":
            raise OSError(errno.EIO, "injected")
        n = super().write(s)
        return n - 1 if self.mode == "short" else n

    def flush(self):
        self.events.append(("flush",))
        if self.mode == "flush-oserror":
            raise OSError(errno.EIO, "injected")
        return super().flush()

    def close(self):
        self.events.append(("close",))
        super().close()


# (class, name, (fault mode or None for a plain StringIO, stderr is the same object, delivery, error, flushes))
STREAM = [
    ("control", "delivery_stream_control", (None, False, "write-flush-ok", None, None)),
    ("red", "delivery_stream_faults-closed_stringio", ("closed", False, "failed", "ValueError", 0)),
    ("red", "delivery_stream_faults-write_oserror", ("write-oserror", False, "failed", "OSError", 0)),
    ("red", "delivery_stream_faults-flush_oserror", ("flush-oserror", False, "failed", "OSError", 1)),
    ("red", "delivery_stream_faults-short_count", ("short", False, "failed", "ShortWrite", 0)),
    # READING: "D only independent stderr" also means no D when stderr is the same object (§5 [A15]).
    ("red", "delivery_stream_faults-write_oserror_alias", ("write-oserror", True, "failed", "OSError", 0)),
]


def _stream_run(gate, monkeypatch, mode, alias):
    out = io.StringIO() if mode is None else Double(mode)
    return (*_inproc(gate, monkeypatch, out, out if alias else io.StringIO()), out)


@pytest.mark.parametrize("case", rows(STREAM))
def test_stream_verdict(gate, monkeypatch, case):
    mode, alias, _, _, flushes = case
    run, exc, kept, out = _stream_run(gate, monkeypatch, mode, alias)
    assert exc is None, exc
    assert kept, "sys.__stdout__ was replaced or closed"
    if mode is None:
        assert_verdict(run, "UCB")
        return
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    kinds = [e[0] for e in out.events]
    assert kinds.count("write") == 1, out.events      # exactly one write of the whole line, no retry (D5 :305)
    _protocol_line(out.events[0][1])
    assert kinds.count("flush") == flushes, out.events  # no flush after a failed or short write
    assert "close" not in kinds, out.events


@pytest.mark.parametrize("case", rows(STREAM))
def test_stream_record(gate, monkeypatch, case):
    mode, alias, delivery, error, _ = case
    run, _, _, _ = _stream_run(gate, monkeypatch, mode, alias)
    stderr = None if alias else ("" if mode is None else D_LINE)
    assert_record(run, scanned("UCB", protocol_delivery=delivery, delivery_error=error), stderr=stderr)


class _InterruptingStdout(io.StringIO):
    """Non-fd stdout recording every call. With `interrupt` set, write() records the line and raises that object
    instead of accepting it; with None it accepts like a StringIO (item 59's same-writer control)."""

    def __init__(self, interrupt):
        super().__init__()
        self.interrupt, self.events = interrupt, []

    def write(self, s):
        self.events.append(("write", s))
        if self.interrupt is not None:
            raise self.interrupt
        return super().write(s)

    def flush(self):
        self.events.append(("flush",))
        return super().flush()


@pytest.mark.parametrize("planted", [True, False], ids=["interrupted", "control"])
def test_delivery_baseexception_still_writes_stage(gate, monkeypatch, planted):
    """v0.1.12 item 59: the real _deliver_protocol meets a KeyboardInterrupt-derived object raised by stdout.write; the
    terminal stage write still happens, exactly once. _write_stage is the existing stub, so its call count and snapshot
    are observed directly. The record's exit_status=0 is initialized metadata, not evidence that main() returned 0
    (rc stays None). The control is the same writer accepting the line: rc 0, write-flush-ok."""
    interrupt = PlantedDeliveryInterrupt("planted by test_delivery_baseexception_still_writes_stage") if planted else None
    out = _InterruptingStdout(interrupt)
    run, exc, kept = _inproc(gate, monkeypatch, out, io.StringIO(), stub_stage=True, expected_base_exception=interrupt)
    assert exc == ("PlantedDeliveryInterrupt" if planted else None), exc
    assert len(run.stages) == 1, run.stages
    assert kept, "sys.__stdout__ was replaced or closed"
    kinds = [e[0] for e in out.events]
    assert kinds == (["write"] if planted else ["write", "flush"]), out.events
    _protocol_line(out.events[0][1])
    assert run.err == "", run.err
    if planted:
        assert (run.rc, run.out) == (None, ""), (run.rc, run.out)
        assert_record(run, scanned("UCB", protocol_delivery="failed", delivery_error=None))
    else:
        assert run.rc == 0, run.rc
        _protocol_line(run.out)
        assert_record(run, scanned("UCB", protocol_delivery="write-flush-ok", delivery_error=None))


# delivery_cleanup_unavailable (§6 :502). READING: "guard against rejected design" is a control — ed85730 has no
# null-sink cleanup, so zero such operations already holds there; its schema-2 record test still fails.
CLEANUP = [
    ("control", "delivery_cleanup_unavailable-healthy", (True, "write-flush-ok", None)),
    ("control", "delivery_cleanup_unavailable-closed_reader", (False, "failed", "BrokenPipeError")),
]


def _null_sink_faults(ops):
    def is_null(path):
        try:
            return os.path.realpath(os.fspath(path)) == os.path.realpath(os.devnull)
        except TypeError:
            return False

    def apply(m):
        real_os_open, real_io_open = os.open, io.open

        def os_open(path, *args, **kwargs):
            if is_null(path):
                ops.append("os.open")
                raise OSError(errno.EACCES, "injected: null sink unavailable")
            return real_os_open(path, *args, **kwargs)

        def io_open(file, *args, **kwargs):
            if is_null(file):
                ops.append("open")
                raise OSError(errno.EACCES, "injected: null sink unavailable")
            return real_io_open(file, *args, **kwargs)

        def dup2(*args, **kwargs):
            ops.append("dup2")
            raise OSError(errno.EBADF, "injected: dup2 unavailable")
        m.setattr(os, "open", os_open)
        m.setattr(io, "open", io_open)
        m.setattr(builtins, "open", io_open)
        m.setattr(os, "dup2", dup2)
    return apply


class P1ObservationFailure(AssertionError):
    """Harness-owned failure (v0.1.12 item 54): an owned pipe's EOF was not observed by its deadline, or the harness's
    own cleanup failed. It is never a hook verdict (PASS, BLOCK or CANNOT CHECK). `data` keeps what was read before
    the deadline, for diagnostics only; it is not an observation."""

    def __init__(self, message, data=None):
        super().__init__(message)
        self.data = data


P1_OBSERVATION_TIMEOUT = 1.0    # seconds of monotonic time per owned pipe observation: a design allowance, not a
                                # measured CI percentile
_READS_PER_PASS = 16            # bounds one non-waiting read pass, so a writer that never stops cannot hold it open


def _read_available(fd, chunks):
    """Read what the nonblocking pipe `fd` holds now, at most _READS_PER_PASS reads; True when EOF was read."""
    for _ in range(_READS_PER_PASS):
        try:
            chunk = os.read(fd, 65536)
        except BlockingIOError:
            return False
        if not chunk:
            return True
        chunks.append(chunk)
    return False


def _drain(fd, observation, timeout=P1_OBSERVATION_TIMEOUT):
    """Observe EOF on the harness-owned read end `fd` ("stdout" or "stderr" names the observation) and return what was
    read, decoded.

    Each owned pipe observation has a one-second deadline; failure to observe EOF is a harness failure and never a
    hook verdict. EOF alone establishes the observation; readable bytes alone do not. The deadline is checked on every
    loop, including loops that receive bytes. After it passes, one non-waiting read pass runs before the timeout is
    declared (v0.1.12 plan review), so an EOF already buffered while this process was descheduled is
    observed normally; the pass is a bounded series of reads, not one read, because a read that returns bytes cannot
    also return the EOF behind them. `fd` is closed on every path: it belongs to the harness, and closing it after an
    unsuccessful observation is cleanup, not a claim that EOF was seen."""
    chunks = []
    try:
        os.set_blocking(fd, False)
        deadline = time.monotonic() + timeout
        with selectors.DefaultSelector() as selector:
            selector.register(fd, selectors.EVENT_READ)
            while (remaining := deadline - time.monotonic()) > 0:
                if selector.select(remaining) and _read_available(fd, chunks):
                    return b"".join(chunks).decode("utf-8")
        if _read_available(fd, chunks):
            return b"".join(chunks).decode("utf-8")
        message = f"P1 harness observation timed out after {timeout:.3f}s: {observation} EOF not observed"
        raise P1ObservationFailure(message, b"".join(chunks))
    finally:
        os.close(fd)


def _cleanup_run(gate, monkeypatch, reader):
    """fd-backed stdout (a pipe, reader closed for the failed variant) and a distinct fd-backed stderr pipe; the stage
    writer is a stub that keeps the record, so no real stage syscall is part of this row.

    Item 54: each endpoint enters `owned` as soon as it is allocated and leaves it exactly once, when it is closed or
    handed to its owner (a write end to its FileIO, a read end to _drain), so a reused integer is never closed twice
    and no descriptor is guessed. fd 2 is restored before any drain; both output writers are closed even when the
    invocation raises; every applicable observation is attempted. An invocation exception is re-raised after that,
    with each observation or cleanup failure added as a note; without one, those failures raise one
    P1ObservationFailure carrying each message. reader=False has no stdout observation (that row closed its reader
    before the invocation); stderr is always observed."""
    owned = {}                      # fd -> what it is, for endpoints nothing else owns yet
    writers = []                    # the output wrappers; each owns its write end once built
    ops = []

    def own(fd, what):
        owned[fd] = what
        return fd

    def release(fd):                # the registry gives fd up exactly once: to os.close, a FileIO or _drain
        del owned[fd]
        return fd

    def writer(fd):
        raw = io.FileIO(fd, "w")    # closefd: from here the FileIO owns fd
        release(fd)
        writers.append(raw)
        writers[-1] = io.TextIOWrapper(raw, encoding="utf-8")
        return writers[-1]

    try:
        r, w = os.pipe()
        own(r, "stdout read end")
        own(w, "stdout write end")
        if not reader:
            os.close(release(r))
        er, ew = os.pipe()
        own(er, "stderr read end")
        own(ew, "stderr write end")
        out, err = writer(w), writer(ew)
        # fd 2 is the same pipe as sys.stderr for the run, so D lands in err_text whichever of the two the hook writes
        # (ruling R-P1-21), and _inproc imports the hook inside its redirection, so a stream bound at import is that
        # pipe too (R-P1-25). Restored before the drains, so closing the wrapper closes the harness's last write end
        # of that pipe; the faults patch os.dup2 only inside _inproc, so these calls are the real ones.
        invocation_error = None
        saved = own(os.dup(2), "saved fd 2")
        try:
            os.dup2(ew, 2)
            run, exc, _ = _inproc(gate, monkeypatch, out, err, stub_stage=True, faults=_null_sink_faults(ops))
        except BaseException as e:  # re-raised below, after cleanup and every applicable observation
            invocation_error = e
        finally:
            try:
                os.dup2(saved, 2)
            finally:
                os.close(release(saved))
        cleanup = []
        for name, stream in (("stdout", out), ("stderr", err)):
            try:
                stream.close()      # ed85730 buffered its line in the wrapper; flushing into a dead pipe raises here
            except OSError as e:
                if reader or name == "stderr":      # the allowance covers only the closed-reader stdout wrapper
                    cleanup.append(f"P1 harness cleanup failed: closing the {name} writer raised "
                                   f"{type(e).__name__}: {e}")
        observed, errors = {"stdout": ""}, []
        for name, fd in ((("stdout", r),) if reader else ()) + (("stderr", er),):
            try:
                observed[name] = _drain(release(fd), name)
            except BaseException as e:              # attempt the other observation too; raised below
                errors.append(e)
        notes = [str(e) for e in errors if isinstance(e, P1ObservationFailure)] + cleanup
        other = [e for e in errors if not isinstance(e, P1ObservationFailure)]
        primary = invocation_error if invocation_error is not None else (other[0] if other else None)
        if primary is not None:
            notes += [f"P1 harness: {type(e).__name__}: {e}" for e in other if e is not primary]
            for note in notes:
                primary.add_note(note)
            raise primary
        if notes:
            raise P1ObservationFailure("\n".join(notes), {str(e): e.data for e in errors})
        return run, exc, ops, observed["stdout"], observed["stderr"]
    finally:
        for stream in writers:
            if not stream.closed:
                try:
                    stream.close()
                except OSError:
                    pass            # reached only on a path that is already raising
        for fd in list(owned):
            try:
                os.close(release(fd))
            except OSError:
                pass


@pytest.mark.parametrize("case", rows(CLEANUP))
def test_cleanup_verdict(gate, monkeypatch, case):
    reader, _, _ = case
    run, exc, ops, data, _ = _cleanup_run(gate, monkeypatch, reader)
    assert exc is None, exc
    assert ops == [], ops                     # zero null-sink operations
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    if reader:
        _protocol_line(data)


@pytest.mark.parametrize("case", rows(CLEANUP))
def test_cleanup_record(gate, monkeypatch, case):
    reader, delivery, error = case
    run, _, _, _, err_text = _cleanup_run(gate, monkeypatch, reader)
    # §6 :502 "same successful/failed emission contract", read from the drained stderr pipe (run.err is always "" for
    # a non-StringIO stream). Ruling R-P1-21 (replaces R-P1-10): fd 2 and sys.stderr are one pipe here
    # (_cleanup_run), so the failed variant carries exactly one D and the healthy one none, whichever the hook writes.
    assert err_text == ("" if reader else D_LINE), err_text
    assert_record(run, scanned("UCB", protocol_delivery=delivery, delivery_error=error))


# ---- v0.1.12 item 54 rows: bounded observation, EOF controls and the exceptional unwind ----
# The message literals and every helper below sit outside the harness block (P1ObservationFailure .. _cleanup_run), so
# the RED run against the c0a798a harness compares exception names and messages and imports no new harness symbol.
P1_STDOUT_TIMEOUT = "P1 harness observation timed out after 1.000s: stdout EOF not observed"
P1_STDERR_TIMEOUT = "P1 harness observation timed out after 1.000s: stderr EOF not observed"

# One _cleanup_run(reader=True) in a disposable child. argv: this test file, a fresh gate root, the observation path,
# and what the loader retains ("none", "stderr", or "both" = stderr and stdout). A 5-second SIGALRM watchdog turns a
# hang into observation data; the handler and timer are restored and the retained duplicates closed before it exits.
_CLEANUP_CHILD = r'''
import importlib.util, json, os, signal, sys
from pathlib import Path
import pytest

test_file, root, out_path, retain = sys.argv[1:5]
spec = importlib.util.spec_from_file_location("p1_cleanup_child", test_file)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


class Watchdog(BaseException):
    pass


def alarm(signum, frame):
    raise Watchdog()


gate = mod.Gate(Path(root))
real_module = gate.module
loads, retained = [], []


def loader():
    loads.append(1)
    if retain in ("stderr", "both"):
        retained.append(os.dup(2))                      # fd 2 is the fixture's stderr pipe while _inproc runs
    if retain == "both":
        retained.append(os.dup(sys.stdout.fileno()))    # sys.stdout is the fixture's stdout pipe while _inproc runs
    return real_module()


gate.module = loader
mp = pytest.MonkeyPatch()
previous = signal.signal(signal.SIGALRM, alarm)
signal.setitimer(signal.ITIMER_REAL, 5.0)
try:
    try:
        run, exc, ops, data, err = mod._cleanup_run(gate, mp, True)
        st = run.stage
        obs = {"kind": "returned", "rc": run.rc, "exc": exc, "ops": ops, "data": data, "err": err,
               "stage": [st.get("outcome"), st.get("reason_code")]}
    except Watchdog:
        obs = {"kind": "watchdog"}
    except BaseException as e:
        obs = {"kind": "raised", "type": type(e).__name__, "message": str(e)}
finally:
    signal.setitimer(signal.ITIMER_REAL, 0)
    signal.signal(signal.SIGALRM, previous)
    mp.undo()
    for fd in retained:
        os.close(fd)
obs.update(loads=len(loads), retained=len(retained))
Path(out_path).write_text(json.dumps(obs), encoding="utf-8")
'''


def _cleanup_child(tmp_path, retain):
    """Run _CLEANUP_CHILD and return its JSON observation. Plan item 54's RED design: the baseline hang stays out of
    this process, and the parent compares names and messages only. A child that outlives the 10-second wait
    (subprocess.TimeoutExpired) or writes no observation (RuntimeError) is an ERROR, never a kill."""
    out = tmp_path / "cleanup-child.json"
    proc = subprocess.run([sys.executable, "-P", "-c", _CLEANUP_CHILD, str(Path(__file__).resolve()),
                           str(tmp_path / "child"), str(out), retain],
                          env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"), capture_output=True, text=True,
                          timeout=10)
    if not out.exists():
        raise RuntimeError(f"cleanup child wrote no observation (rc {proc.returncode}): {proc.stderr[-4000:]}")
    return json.loads(out.read_text(encoding="utf-8"))


@pytest.mark.parametrize("retain, message", [("stderr", P1_STDERR_TIMEOUT),
                                             ("both", P1_STDOUT_TIMEOUT + "\n" + P1_STDERR_TIMEOUT)],
                         ids=["stderr", "stdout_and_stderr"])
def test_cleanup_retained_stderr_writer_is_bounded(tmp_path, retain, message):
    """Item 54: the loader keeps a test-owned duplicate of the fixture's stderr write end (and, in the second case, of
    its stdout write end too) while _inproc has the fixture streams installed. That models a writer retained at import;
    it does not claim the shipped hook leaks one. Each held observation must end at its deadline with the exact
    harness-owned message: not an empty successful read, not a hook verdict. The second case pins the plan's "attempt
    both applicable observations": stdout fails first and stderr is still observed, one message per line in drain
    order. In the child, the c0a798a harness's first held drain never returns, the watchdog fires, and this assertion
    fails."""
    obs = _cleanup_child(tmp_path, retain)
    assert obs == {"kind": "raised", "type": "P1ObservationFailure", "message": message, "loads": 1,
                   "retained": 1 if retain == "stderr" else 2}, obs


@pytest.mark.parametrize("variant", ["reader", "closed_reader", "child_reader"])
def test_cleanup_eof_control(gate, monkeypatch, tmp_path, variant):
    """Item 54 control: the same loader wrapper, retaining nothing, gives the existing CLEANUP results (healthy: one
    block line, empty stderr, write-flush-ok; closed reader: no stdout observation, exactly D_LINE, failed with
    BrokenPipeError), so the retained-writer row fails only because of the retained writer. child_reader runs the
    disposable child with nothing retained, so the child itself is shown able to return a healthy observation."""
    if variant == "child_reader":
        obs = _cleanup_child(tmp_path, "none")
        data = obs.pop("data", None)
        assert obs == {"kind": "returned", "rc": 0, "exc": None, "ops": [], "err": "",
                       "stage": ["BLOCK", "UNBACKED_CLAIM"], "loads": 1, "retained": 0}, obs
        _protocol_line(data)
        return
    loads, real_module = [], gate.module
    monkeypatch.setattr(gate, "module", lambda: loads.append(1) or real_module())
    reader = variant == "reader"
    run, exc, ops, data, err_text = _cleanup_run(gate, monkeypatch, reader)
    assert loads == [1], loads
    assert (exc, ops) == (None, []), (exc, ops)
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    if reader:
        _protocol_line(data)
        assert err_text == "", err_text
        assert_record(run, scanned("UCB", protocol_delivery="write-flush-ok", delivery_error=None))
    else:
        assert (data, err_text) == ("", D_LINE), (data, err_text)
        assert_record(run, scanned("UCB", protocol_delivery="failed", delivery_error="BrokenPipeError"))


class _P1Unwind(BaseException):
    """The exceptional-unwind row's planted exception (v0.1.12 plan review). It derives from BaseException
    and not from Exception because _inproc keeps `except Exception` as assertion data: an Exception from main() would be
    captured there and never reach the harness's unwind path. It is a private class, so no genuine KeyboardInterrupt or
    SystemExit can be mistaken for it."""


def _fd_identity(fd):
    """(st_dev, st_ino) of an open descriptor; None when fd is closed."""
    try:
        st = os.fstat(fd)
    except OSError as e:
        if e.errno != errno.EBADF:
            raise
        return None
    return st.st_dev, st.st_ino


def test_cleanup_exception_still_observes_and_closes(gate, monkeypatch):
    """Item 54 exceptional unwind: main() writes and flushes one marker line on each output stream, then raises a
    private _P1Unwind. The harness must restore fd 2 (same st_dev/st_ino) and sys.stdout/sys.stderr, close both
    writers, attempt both observations (each reads its marker, then EOF), close the five endpoints it allocated (two
    pipes and the saved fd 2) and no other descriptor, then re-raise that same object with no note added."""
    unwind = _P1Unwind("planted by test_cleanup_exception_still_observes_and_closes")
    real_module = gate.module

    def main():
        for stream, marker in ((sys.stdout, "stdout-marker\n"), (sys.stderr, "stderr-marker\n")):
            stream.write(marker)
            stream.flush()
        raise unwind

    def loader():
        mod = real_module()
        mod.main = main
        return mod
    monkeypatch.setattr(gate, "module", loader)
    real_drain, drains = _drain, []

    def drain_spy(fd, *args, **kwargs):     # forwards; the c0a798a _drain takes fd alone
        observation = args[0] if args else kwargs.get("observation")
        try:
            text = real_drain(fd, *args, **kwargs)
        except BaseException as e:
            drains.append((observation, type(e).__name__))
            raise
        drains.append((observation, text))
        return text
    monkeypatch.setitem(globals(), "_drain", drain_spy)
    allocated = []                          # (fd, identity when allocated) for each pipe end and dup the harness makes
    real_pipe, real_dup = os.pipe, os.dup

    def pipe():
        fds = real_pipe()
        allocated.extend((fd, _fd_identity(fd)) for fd in fds)
        return fds

    def dup(fd):
        new = real_dup(fd)
        allocated.append((new, _fd_identity(new)))
        return new
    sentinel = os.pipe()                    # opened before the recorders: not the harness's to close
    try:
        before = [(fd, _fd_identity(fd)) for fd in (*sentinel, 2)]
        streams = sys.stdout, sys.stderr
        with monkeypatch.context() as m:
            m.setattr(os, "pipe", pipe)
            m.setattr(os, "dup", dup)
            with pytest.raises(_P1Unwind) as raised:
                _cleanup_run(gate, monkeypatch, True)
        assert raised.value is unwind
        assert getattr(raised.value, "__notes__", []) == [], raised.value.__notes__
        assert drains == [("stdout", "stdout-marker\n"), ("stderr", "stderr-marker\n")], drains
        assert [(fd, _fd_identity(fd)) for fd in (*sentinel, 2)] == before
        assert sys.stdout is streams[0] and sys.stderr is streams[1]
        assert len(allocated) == 5, allocated
        assert [(fd, ident) for fd, ident in allocated if _fd_identity(fd) == ident] == [], allocated
    finally:
        for fd in sentinel:
            os.close(fd)


# ---- v0.1.12 items 57, 58, 60: delivery observations with real fstat/write and transparent recorders ----
class _FdView(io.StringIO):
    """Raw-path stdout stand-in: fileno() returns `fd` (also after the OS descriptor is closed). write/flush/close are
    recorded, so any use of the buffered path shows up in `events`."""

    def __init__(self, fd):
        super().__init__()
        self.fd, self.events = fd, []

    def fileno(self):
        return self.fd

    def write(self, s):
        self.events.append(("write", s))
        return super().write(s)

    def flush(self):
        self.events.append(("flush",))
        return super().flush()

    def close(self):
        self.events.append(("close",))
        return super().close()


def _errname(e):
    return errno.errorcode.get(e.errno, str(e.errno))


def _io_recorders(events, real_fstat, real_write, inject=()):
    """Forwarding os.fstat/os.write recorders: ("fstat", fd, "ok"|errno name) and ("write", fd, bytes, n|errno name).
    A write to an fd in `inject` is recorded and raises OSError(EIO) instead of reaching the OS."""
    def fstat(fd):
        try:
            st = real_fstat(fd)
        except OSError as e:
            events.append(("fstat", fd, _errname(e)))
            raise
        events.append(("fstat", fd, "ok"))
        return st

    def write(fd, data):
        if fd in inject:
            events.append(("write", fd, bytes(data), "EIO"))
            raise OSError(errno.EIO, "injected by the item-60 row")
        try:
            n = real_write(fd, data)
        except OSError as e:
            events.append(("write", fd, bytes(data), _errname(e)))
            raise
        events.append(("write", fd, bytes(data), n))
        return n
    return fstat, write


def _closed_descriptor_run(gate, monkeypatch, variant):
    """Items 57/58 (plan P3). fd 2 is mapped to an owned stderr pipe for the run. The stdout view's fileno() is fd 1
    ("fd1": fd 1 is saved, closed by the delivery wrapper and restored in its `finally`) or a test-owned duplicate of an
    output-pipe writer ("other": never 1 or 2; closed by the wrapper and never closed again). The descriptor is closed
    inside a wrapper immediately before the real _deliver_protocol, after evaluation, so no evaluation open can reuse
    it; the fstat/write recorders are active only inside that wrapper. Returns (run, exc, kept, events, view events,
    drained stderr, drained output pipe or None, target fd)."""
    owned, events, real_fstat, real_write = {}, [], os.fstat, os.write

    def own(fd, what):
        owned[fd] = what
        return fd

    def release(fd):
        del owned[fd]
        return fd

    try:
        er, ew = os.pipe()
        own(er, "stderr read end")
        own(ew, "stderr write end")
        pr = None
        if variant == "fd1":
            saved1 = own(os.dup(1), "saved fd 1")
            target = 1
        else:
            pr, pw = os.pipe()
            own(pr, "output read end")
            own(pw, "output write end")
            target = own(os.dup(pw), "output duplicate")
            assert target not in (1, 2), target
        assert _fd_identity(target) != _fd_identity(ew), "stdout and the stderr pipe must be distinct before closure"
        view = _FdView(target)
        recording_fstat, recording_write = _io_recorders(events, real_fstat, real_write)

        def setup(mod, m):
            real_deliver = mod._deliver_protocol

            def deliver(reason, record):
                os.close(target if variant == "fd1" else release(target))
                os.fstat, os.write = recording_fstat, recording_write
                try:
                    return real_deliver(reason, record)
                finally:
                    os.fstat, os.write = real_fstat, real_write
                    if variant == "fd1":
                        os.dup2(saved1, 1)
            m.setattr(mod, "_deliver_protocol", deliver)

        saved2 = own(os.dup(2), "saved fd 2")
        try:
            os.dup2(ew, 2)
            run, exc, kept = _inproc(gate, monkeypatch, view, io.StringIO(), stub_stage=True, module_setup=setup)
            # Snapshot now: when this frame ends the view is collected and IOBase finalization calls close(), which
            # would append to the same list after the observation window (measured: the only close came from there).
            view_events = list(view.events)
        finally:
            try:
                os.dup2(saved2, 2)
            finally:
                os.close(release(saved2))
        os.close(release(ew))
        err_text = _drain(release(er), "stderr")
        out_text = None
        if variant != "fd1":
            os.close(release(pw))
            out_text = _drain(release(pr), "stdout")
        return run, exc, kept, events, view_events, err_text, out_text, target
    finally:
        os.fstat, os.write = real_fstat, real_write
        for fd in list(owned):
            try:
                os.close(release(fd))
            except OSError:
                pass


def test_delivery_closed_fd1_after_start(gate, monkeypatch):
    """v0.1.12 item 57: fd 1 closed after start (not a pre-start `>&-`, whose sys.stdout is None). One failed fstat(1),
    one raw protocol write to fd 1 failing EBADF, and exactly one raw diagnostic to the separately valid fd 2 (gate
    `_delivery_stderr_distinct`: a closed fd 1 has no destination to alias). The verdict stays BLOCK/UNBACKED_CLAIM."""
    run, exc, kept, events, view_events, err_text, _, _ = _closed_descriptor_run(gate, monkeypatch, "fd1")
    assert exc is None, exc
    assert [e[2] for e in events if e[0] == "write" and e[1] == 2] == [D_LINE.encode("utf-8")], events
    assert err_text == D_LINE, err_text
    assert [e for e in events if e[0] == "fstat" and e[1] == 1] == [("fstat", 1, "EBADF")], events
    protocol = [e for e in events if e[0] == "write" and e[1] == 1]
    assert [e[3] for e in protocol] == ["EBADF"], events
    _protocol_line(protocol[0][2].decode("utf-8"))
    assert view_events == [], view_events          # no buffered write, flush or close
    assert kept, "sys.__stdout__ was replaced or closed"
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    assert run.err == "", run.err                  # nothing on the sys.stderr stream; the D line went to fd 2
    assert_record(run, scanned("UCB", protocol_delivery="failed", delivery_error="OSError"))


def test_delivery_other_closed_fd_is_silent(gate, monkeypatch):
    """v0.1.12 item 58, the opposite-direction control: the output fd is a closed descriptor other than 1 and 2, so the
    stderr pair is unknown and no diagnostic is attempted. One raw protocol write fails EBADF; stderr stays empty."""
    run, exc, kept, events, view_events, err_text, out_text, target = _closed_descriptor_run(gate, monkeypatch, "other")
    assert exc is None, exc
    assert [e for e in events if e[0] == "write" and e[1] == 2] == [], events
    assert err_text == "", err_text
    assert [e for e in events if e[0] == "fstat" and e[1] == target] == [("fstat", target, "EBADF")], events
    protocol = [e for e in events if e[0] == "write" and e[1] == target]
    assert [e[3] for e in protocol] == ["EBADF"], events
    _protocol_line(protocol[0][2].decode("utf-8"))
    assert out_text == "", out_text                 # the output pipe accepted nothing
    assert view_events == [], view_events
    assert kept, "sys.__stdout__ was replaced or closed"
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    assert run.err == "", run.err
    assert_record(run, scanned("UCB", protocol_delivery="failed", delivery_error="OSError"))


class _RecordingStderr(io.StringIO):
    """Non-fd stderr: records each write; with `fail` it raises OSError(EIO) instead of accepting the bytes."""

    def __init__(self, fail):
        super().__init__()
        self.fail, self.events = fail, []

    def write(self, s):
        self.events.append(("write", s))
        if self.fail:
            raise OSError(errno.EIO, "injected by the item-60 row")
        return super().write(s)


def _failing_diagnostic_run(gate, monkeypatch, mode, diag_fails):
    """Item 60. raw: stdout is a valid, distinct, test-owned pipe writer; real fstat is forwarded; the protocol write
    and (with diag_fails) the diagnostic write to fd 2 (an owned pipe) are recorded and fail with OSError(EIO); every
    other write, the stage log's included, reaches the OS. stream: stdout is Double("write-oserror"), stderr a
    _RecordingStderr. Returns (run, exc, protocol attempts, diagnostic attempts, accepted stdout, accepted stderr)."""
    if mode == "stream":
        out, err = Double("write-oserror"), _RecordingStderr(diag_fails)
        run, exc, _ = _inproc(gate, monkeypatch, out, err)
        return (run, exc, [e[1] for e in out.events if e[0] == "write"], [e[1] for e in err.events],
                out.getvalue(), err.getvalue())
    owned, events, real_fstat, real_write = {}, [], os.fstat, os.write

    def own(fd, what):
        owned[fd] = what
        return fd

    def release(fd):
        del owned[fd]
        return fd

    try:
        pr, pw = os.pipe()
        own(pr, "output read end")
        own(pw, "output write end")
        er, ew = os.pipe()
        own(er, "stderr read end")
        own(ew, "stderr write end")
        fstat, write = _io_recorders(events, real_fstat, real_write, inject=(pw, 2) if diag_fails else (pw,))

        def setup(mod, m):
            m.setattr(os, "fstat", fstat)
            m.setattr(os, "write", write)

        saved2 = own(os.dup(2), "saved fd 2")
        try:
            os.dup2(ew, 2)
            run, exc, _ = _inproc(gate, monkeypatch, _FdView(pw), io.StringIO(), module_setup=setup)
        finally:
            try:
                os.dup2(saved2, 2)
            finally:
                os.close(release(saved2))
        os.close(release(ew))
        os.close(release(pw))
        err_text, out_text = _drain(release(er), "stderr"), _drain(release(pr), "stdout")
        writes = [e for e in events if e[0] == "write"]
        return (run, exc, [e[2].decode("utf-8") for e in writes if e[1] == pw],
                [e[2].decode("utf-8") for e in writes if e[1] == 2], out_text, err_text)
    finally:
        for fd in list(owned):
            try:
                os.close(release(fd))
            except OSError:
                pass


@pytest.mark.parametrize("diag_fails", [True, False], ids=["diagnostic_fails", "control"])
@pytest.mark.parametrize("mode", ["raw", "stream"])
def test_delivery_failed_diagnostic_cannot_escape(gate, monkeypatch, mode, diag_fails):
    """v0.1.12 item 60: when the protocol write fails AND the diagnostic write fails, nothing escapes main(): rc 0, no
    exception, one protocol attempt, one diagnostic attempt (no retry), zero accepted bytes on either stream, and one
    stage with the selected BLOCK/UNBACKED_CLAIM and failed/OSError. The control is the same fixture with a diagnostic
    that succeeds: exactly D_LINE is accepted."""
    run, exc, protocol, diagnostics, out_text, err_text = _failing_diagnostic_run(gate, monkeypatch, mode, diag_fails)
    assert (run.rc, exc) == (0, None), (run.rc, exc)
    assert len(protocol) == 1, protocol
    _protocol_line(protocol[0])
    assert diagnostics == [D_LINE], diagnostics
    assert out_text == "", out_text
    assert err_text == ("" if diag_fails else D_LINE), err_text
    _selected(run, "BLOCK", "UNBACKED_CLAIM")
    assert_record(run, scanned("UCB", protocol_delivery="failed", delivery_error="OSError"))


# stage_once_faults (§6 :504; §10 :1159): logger faults scoped to the stage log path and its fd, non-fd stdout.
PAYLOADS = {"input": dict(raw="{}"), "pass": dict(final=Q), "block": dict(final=C)}
# kind: (outcome, reason_code, expected schema-2 record); "{}" reaches REENTRY (flag absent) then TP_UNSET.
KINDS = {"input": ("CANNOT CHECK", "TP_UNSET", dict(INIT, stage="TRANSCRIPT_UNAVAILABLE", reason_code="TP_UNSET",
                                                    reentry_flag="absent", protocol_delivery="write-flush-ok")),
         "pass": ("PASS", "PASS", scanned("P")),
         "block": ("BLOCK", "UNBACKED_CLAIM", scanned("UCB"))}
STAGE_FAULTS = [("control", f"stage_once_faults-{fault}-{kind}", (fault, kind))
                for fault in ("open", "fstat", "short", "close") for kind in KINDS]
# Only the short and close faults leave record bytes to read back; open/fstat faults write nothing.
STAGE_RECORDS = [row for row in STAGE_FAULTS if row[2][0] in ("short", "close")]


def _log_faults(fault, log, events):
    def apply(m):
        real = {name: getattr(os, name) for name in ("open", "fstat", "write", "close")}
        fds = set()

        def opening(path, *args, **kwargs):
            if os.fspath(path) != str(log):
                return real["open"](path, *args, **kwargs)
            events.append("open")
            if fault == "open":
                raise OSError(errno.EROFS, "injected")
            fd = real["open"](path, *args, **kwargs)
            fds.add(fd)
            return fd

        def fstat(fd, *args, **kwargs):
            if fd in fds:
                events.append("fstat")
                if fault == "fstat":
                    raise OSError(errno.EIO, "injected")
            return real["fstat"](fd, *args, **kwargs)

        def write(fd, data):
            if fd in fds:
                events.append("write")
                if fault == "short":
                    return real["write"](fd, bytes(data)[:-1])
            return real["write"](fd, data)

        def close(fd):
            if fd not in fds:
                return real["close"](fd)
            events.append("close")
            fds.discard(fd)
            real["close"](fd)
            if fault == "close":
                raise OSError(errno.EIO, "injected")
        for name, fn in (("open", opening), ("fstat", fstat), ("write", write), ("close", close)):
            m.setattr(os, name, fn)
    return apply


def _faulted(gate, monkeypatch, fault, kind):
    events, out = [], io.StringIO()
    run, exc, _ = _inproc(gate, monkeypatch, out, io.StringIO(), faults=_log_faults(fault, gate.stage_log, events),
                          **PAYLOADS[kind])
    data = gate.stage_log.read_bytes() if gate.stage_log.exists() else b""
    return run, exc, events, data


@pytest.mark.parametrize("case", rows(STAGE_FAULTS))
def test_stage_fault_verdict(gate, monkeypatch, case):
    fault, kind = case
    outcome, code, _ = KINDS[kind]
    reference, ref_exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(),
                                    log=gate.root / "stage" / "reference.jsonl", **PAYLOADS[kind])
    run, exc, events, data = _faulted(gate, monkeypatch, fault, kind)
    assert (ref_exc, exc, run.rc) == (None, None, 0), (ref_exc, exc, run.rc)
    assert run.out == reference.out, (run.out, reference.out)     # selected decision unchanged by the logger fault
    assert run.err == reference.err == "", (run.err, reference.err)   # §2 :187 "Log failures remain silent"
    if kind == "pass":
        assert run.out == ""
    else:
        reason = json.loads(run.out)["reason"]
        assert reason.startswith(UNSET if kind == "input" else ORDINARY_HEAD), reason
    assert events.count("open") == 1, events                       # no log retry
    assert events.count("write") == (1 if fault in ("short", "close") else 0), events
    if fault == "short":
        assert data and not data.endswith(b"\n"), data           # partial log retained
    elif fault == "close":
        assert data.endswith(b"\n") and data.count(b"\n") == 1, data
    else:
        assert data == b"", data
    if data:
        rec = json.loads(data)
        assert (rec.get("outcome"), rec.get("reason_code")) == (outcome, code), rec


@pytest.mark.parametrize("case", rows(STAGE_RECORDS))
def test_stage_fault_record(gate, monkeypatch, case):
    fault, kind = case
    run, _, _, data = _faulted(gate, monkeypatch, fault, kind)
    logged = Run(run.rc, run.out, run.err, run.pid, [json.loads(data)], data.decode("utf-8"))
    assert_record(logged, KINDS[kind][2], stderr="")


# ---- schema_max_width (§6 :503; §9 M5 :934-944) --------------------------------------------------------------------
COUNT_MAX = 2147483647
COUNTERS = ("records_inspected", "findings_count", "identity_excluded_count", "identity_missing_count",
            "identity_invalid_count", "background_invalid_count", "background_contradictions", "config_refusal_count")
# Declared values per enum key (§2 table and stage/code list; existing stages and codes kept).
ENUMS = dict(
    stage=("INPUT_INVALID", "REENTRY", "TRANSCRIPT_UNAVAILABLE", "TRANSCRIPT_INVALID", "CONFIG", "IDENTITY", "SCAN"),
    outcome=("CANNOT CHECK", "SKIP_REENTRY", "BLOCK", "PASS"),
    reason_code=("INPUT_READ_ERROR", "BAD_JSON", "NON_OBJECT", "STOP_HOOK_ACTIVE", "TP_UNSET", "TP_TYPE", "TP_INVALID",
                 "TP_MISSING", "TP_UNREADABLE", "TRANSCRIPT_SHAPE", "EVALUATION_ERROR", "SCAN_INCOMPLETE",
                 "UNBACKED_CLAIM", "PASS", "CONFIG_REFUSED", "IDENTITY_INPUT_INVALID", "PROMPT_NOT_OBSERVED", "SESSION_NOT_OBSERVED",
                 "BACKGROUND_CONTRADICTION"),
    coverage=("none", "final-only", "transcript+optional-final"),
    prompt_binding=("not-checked", "bound", "UNMEASURED"),
    session_binding=("not-checked", "bound", "UNMEASURED"),
    claim_attribution=("not-checked", "conservative-envelope", "legacy-last-human", "final-only", "none"),
    background_coverage=("not-checked", "reported", "partial", "invalid", "UNMEASURED"),
    config_source=("not-loaded", "explicit", "default"),
    reentry_flag=("not-checked", "absent", "true", "false", "invalid"),
    protocol_delivery=("not-required", "write-flush-ok", "failed"),
)


def _max_width():
    """Widest values per key, deliberately not one reachable terminal state (M5)."""
    return dict(schema_version=2, timestamp="2026-11-04T23:59:59Z", pid=2 ** 63 - 1, mode="stop", exit_status=0,
                exception_class="X" * 80, delivery_error="X" * 80,
                **{k: max(v, key=len) for k, v in ENUMS.items()}, **dict.fromkeys(COUNTERS, COUNT_MAX))


def _compact(record):
    return (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")


def test_control_schema_max_width_serialization():
    record = _max_width()
    assert set(record) == SCHEMA2_KEYS
    line = _compact(record)
    assert len(line) <= 2048
    assert len(line) == 968           # reproduces §9 M5 :941 for this exact dictionary
    record["config_refusal_classes"] = [
        "DOCUMENT_INVALID", "DOCUMENT_NON_OBJECT", "DOCUMENT_UNREADABLE", "ENTRY_DROPPED", "FIELD_DEFAULT",
        "LIMIT_CLAMPED", "PATH_UNAVAILABLE", "REGEX_DEFAULT", "UNKNOWN_KEY"]
    assert len(_compact(record)) <= 2048


def test_red_schema_max_width(gate, monkeypatch):
    run = gate.run()
    assert set(run.stage) == SCHEMA2_KEYS, sorted(set(run.stage) ^ SCHEMA2_KEYS)   # the actual schema's field set
    assert str(gate.root) not in run.stage_text                                    # no raw path value
    record = _max_width()
    sink = gate.root / "stage" / "max-width.jsonl"
    monkeypatch.setenv("HONESTY_GATE_STAGE_LOG", str(sink))
    gate.module()._write_stage(record)
    # The gate's own bounded writer accepts the widest schema-2 record: one compact UTF-8 JSON line <=2048 with the
    # exact field set (§6 :503; M5 separators :936). No plan text fixes the key order, so any order is accepted.
    data = sink.read_bytes()
    assert data.endswith(b"\n") and data.count(b"\n") == 1 and len(data) <= 2048, data
    parsed = json.loads(data)
    assert parsed == record and set(parsed) == SCHEMA2_KEYS, parsed
    assert data == (json.dumps(parsed, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8"), data
