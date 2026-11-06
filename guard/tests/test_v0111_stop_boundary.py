"""v0.1.11 P1 acceptance gate: configuration, re-entry and stage order (R2/R8), protocol delivery (R10), record width
and stage-log faults (plan v3.2 §6 table "Config/reentry/order (R2/R8)", every row; from the table "`|&`, status
cause, delivery, schema and inventory" the delivery_*, schema_max_width and stage_once_faults rows and the read-end
paragraph at :511).

Orchestrator-owned; the builder reads it and never edits it. No command named in a fixture transcript runs (the
support module's stub PATH proves it). `test_*_verdict` checks only what ed85730's schema-1 record and stdout carry,
plus the calls a row's own recording double observes; `test_*_record` checks the 26-key schema-2 record and the exact
stderr. Config rows use the strict default fixture ([H()], ids P/S, background [], flag false), so a scanned record is
TC/BND with no I/B line; their record tests also assert that the fixture root path and every planted sentinel stay out
of stderr and the stage log (plan :445).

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
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import (C, Q, H, U, R, W, OMIT, C0, INIT, POST, CFG1, REENTRY, SCHEMA2_KEYS,  # noqa: E402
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
    *([("red", "cfg_path_faults-mode000", refused(MODE000, [cl("configuration", "DOCUMENT_UNREADABLE")]))]
      if os.geteuid() != 0 else []),        # "separate mode-000 real control if applicable": root reads mode 000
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
     K("SKIP", REENTRY, config=b"{bad", stop_hook_active=True, transcript_path={"bad": "type"}, no_config_open=True)),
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
        else:
            gate.config_path.chmod(0)
            restore = gate.config_path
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
    ("control", "continuation_true_skips", ((False, True), ("UCB", "SKIP"), (POST, REENTRY), ("", ""))),
]


def _two_invocations(gate, flags):
    runs = [gate.run(stop_hook_active=flag) for flag in flags]
    assert len(gate.stage_log.read_text(encoding="utf-8").splitlines()) == 2   # one record per invocation
    return runs


@pytest.mark.parametrize("case", rows(CONTINUATION))
def test_continuation_verdict(gate, case):
    flags, kinds, _, _ = case
    for run, kind in zip(_two_invocations(gate, flags), kinds):
        assert_verdict(run, kind)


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


def _inproc(gate, monkeypatch, out, err, *, final=C, raw=None, stub_stage=False, faults=None, log=None, config=C0,
            scan_spy=None):
    """Run the copied module's main() with the given stdout/stderr objects. Returns (Run, exception name, kept), where
    kept says sys.__stdout__ is the same object in the same open/closed state afterwards. `config` is the selected
    config; a `scan_spy` list gets one entry per call of the module's scan_turn (the seam §4:249 says tests
    replace). The module is imported with `out` and `err` already in place (ruling R-P1-25), so a stream it binds at
    import is the supplied one, not pytest's capture."""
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
        if scan_spy is not None:
            real_scan = mod.scan_turn
            monkeypatch.setattr(mod, "scan_turn", lambda *a, **k: scan_spy.append(1) or real_scan(*a, **k))
        if stub_stage:
            monkeypatch.setattr(mod, "_write_stage",
                                lambda record, *a, **k: stubbed.append(json.loads(json.dumps(record))))
        m = stack.enter_context(monkeypatch.context())
        if faults is not None:
            faults(m)
        try:
            rc = mod.main()
        except Exception as e:                      # an escaping exception is assertion data, not a test error
            exc = type(e).__name__
    kept = sys.__stdout__ is original and getattr(sys.__stdout__, "closed", None) == was_closed
    assert not gate.executed.exists(), "a command named in a fixture transcript was executed"
    text = log.read_text(encoding="utf-8") if log.exists() else ""
    stages = stubbed if stub_stage else [json.loads(line) for line in text.splitlines()[len(before):]]
    return Run(rc, _text(out), _text(err), os.getpid(), stages, text), exc, kept


def test_red_stage_config_before_identity_no_scan(gate, monkeypatch):
    """stage_config_before_identity (§6 :471 "C only; identity scanner not called"), ruling R-P1-6: on the fatal
    config neither identity selection nor scan_turn runs. scan_turn calls are recorded in process and must be 0;
    selection is covered by the null identity counters the row's record test pins (CFG1)."""
    spy = []
    raw = json.dumps(gate.payload([H()], C, prompt_id=BAD_ID))
    run, exc, _ = _inproc(gate, monkeypatch, io.StringIO(), io.StringIO(), raw=raw, config={"typo": 1}, scan_spy=spy)
    assert exc is None, exc
    _selected(run, "CANNOT CHECK", "CONFIG_REFUSED")
    assert spy == [], f"scan_turn ran {len(spy)} time(s) after the fatal config refusal"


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


def _drain(fd):
    chunks = []
    while chunk := os.read(fd, 65536):
        chunks.append(chunk)
    os.close(fd)
    return b"".join(chunks).decode("utf-8")


def _cleanup_run(gate, monkeypatch, reader):
    """fd-backed stdout (a pipe, reader closed for the failed variant) and a distinct fd-backed stderr pipe; the stage
    writer is a stub that keeps the record, so no real stage syscall is part of this row."""
    r, w = os.pipe()
    if not reader:
        os.close(r)
    er, ew = os.pipe()
    out = io.TextIOWrapper(io.FileIO(w, "w"), encoding="utf-8")
    err = io.TextIOWrapper(io.FileIO(ew, "w"), encoding="utf-8")
    ops = []
    # fd 2 is the same pipe as sys.stderr for the run, so D lands in err_text whichever of the two the hook writes
    # (ruling R-P1-21), and _inproc imports the hook inside its redirection, so a stream bound at import is that pipe
    # too (R-P1-25). Restored before the drain, which closes the pipe's last write end; the faults patch os.dup2
    # only inside _inproc, so these calls are the real ones.
    saved = os.dup(2)
    os.dup2(ew, 2)
    try:
        run, exc, _ = _inproc(gate, monkeypatch, out, err, stub_stage=True, faults=_null_sink_faults(ops))
    finally:
        os.dup2(saved, 2)
        os.close(saved)
    for stream in (out, err):
        try:
            stream.close()          # ed85730 buffered its line in the wrapper; flushing into a dead pipe raises here
        except OSError:
            pass
    data = _drain(r) if reader else ""
    err_text = _drain(er)
    return run, exc, ops, data, err_text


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
                 "UNBACKED_CLAIM", "PASS", "CONFIG_REFUSED", "IDENTITY_INPUT_INVALID", "PROMPT_NOT_OBSERVED",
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
