"""Delivery observations through main(), including the pre-existing decision seam."""
import contextlib
import errno
import io
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import honesty_stop_gate as h

D = "honesty-stop-gate: protocol delivery failed; see stage record.\n"

# `h.os` is the os module itself, so a fake os.fstat set on it answers every caller in the
# process, pytest included. pytest's output capture calls os.fstat on its own temporary files
# and, from 9.2.0, reads st_size from the result. Each fstat fake below answers for two numbers:
# 2, and the one the test's stdout returns from fileno(). Every other descriptor goes to the real
# call. This is not a list of the gate's fstat calls: when stdout reports 2 the gate compares
# nothing and calls none, and its stage-log check, which stats the log file, is replaced by
# invoke() here.
REAL_FSTAT = os.fstat


@pytest.fixture
def private_fd():
    """A descriptor this test holds open, so no other file in the process (pytest's capture file
    included) can have its number while the fakes answer for it."""
    fd = os.open(os.devnull, os.O_WRONLY)
    yield fd
    os.close(fd)


def invoke(monkeypatch, out, err, record, reason="selected reason"):
    events = []
    monkeypatch.setattr(sys, "argv", ["hook"])
    monkeypatch.setattr(h, "_stop_decision", lambda: (reason, record))
    monkeypatch.setattr(h, "_write_stage", lambda rec: events.append(dict(rec)))
    original = sys.__stdout__
    rc = exc = None
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            rc = h.main()
        except Exception as error:
            exc = type(error).__name__
    assert sys.__stdout__ is original
    assert (rc, exc) == (0, None)
    assert events == [record]
    return events[0]


@pytest.mark.parametrize("mode", ["healthy", "short", "error"])
def test_red_raw_delivery_once(monkeypatch, private_fd, mode):
    buffered, raw, diagnostics = [], [], []
    class Output:
        def fileno(self): return private_fd
        def write(self, line): buffered.append(("write", line)); return len(line)
        def flush(self): buffered.append(("flush",))
        def close(self): buffered.append(("close",))
    out, err = Output(), io.StringIO()
    def writing(fd, data):
        if fd == 2:
            diagnostics.append(data)
            return len(data)
        assert fd == private_fd
        raw.append(data)
        if mode == "error":
            raise OSError(errno.EIO, "PRIVATE exception detail")
        return len(data) - (mode == "short")
    monkeypatch.setattr(h.os, "write", writing)
    monkeypatch.setattr(h.os, "fstat",
                        lambda fd: SimpleNamespace(st_dev=1, st_ino=fd) if fd in (2, private_fd) else REAL_FSTAT(fd))
    record = dict(protocol_delivery="not-required", delivery_error=None, outcome="BLOCK")
    result = invoke(monkeypatch, out, err, record, "selected reason \ud800")
    assert len(raw) == 1
    assert buffered == []
    assert json.loads(raw[0]) == {"decision": "block", "reason": "selected reason \ud800"}
    assert raw[0].endswith(b"\n") and raw[0].count(b"\n") == 1
    assert result["outcome"] == "BLOCK"
    expected = ("write-flush-ok", None) if mode == "healthy" else ("failed", "ShortWrite" if mode == "short" else "OSError")
    assert (result["protocol_delivery"], result["delivery_error"]) == expected
    assert b"".join(diagnostics).decode() + err.getvalue() == ("" if mode == "healthy" else D)
    assert "PRIVATE" not in json.dumps(result)


@pytest.mark.parametrize("alias", ["same-fd", "same-inode", "unknown-out", "unknown-err"])
def test_red_raw_alias_or_uncertainty_suppresses_d(monkeypatch, private_fd, alias):
    raw, diagnostics = [], []
    fd = 2 if alias == "same-fd" else private_fd
    class Output:
        def fileno(self): return fd
        def write(self, line): return len(line)
        def flush(self): pass
    def writing(target, data):
        if target == fd and b'"decision"' in data:
            raw.append(data)
            raise OSError(errno.EIO, "PRIVATE")
        diagnostics.append(data)
        return len(data)
    def fstat(target):
        if target not in (2, fd):
            return REAL_FSTAT(target)
        if (alias == "unknown-out" and target == fd) or (alias == "unknown-err" and target == 2):
            raise OSError(errno.EIO, "PRIVATE identity")
        return SimpleNamespace(st_dev=1, st_ino=2 if alias == "same-inode" else target)
    monkeypatch.setattr(h.os, "write", writing)
    monkeypatch.setattr(h.os, "fstat", fstat)
    err = io.StringIO()
    record = dict(protocol_delivery="not-required", delivery_error=None)
    result = invoke(monkeypatch, Output(), err, record)
    assert len(raw) == 1
    assert result["protocol_delivery"] == "failed" and result["delivery_error"] == "OSError"
    assert diagnostics == [] and err.getvalue() == ""


@pytest.mark.parametrize("mode", ["healthy", "write-error", "short", "flush-error"])
def test_red_stream_attempt_and_flush_order(monkeypatch, mode):
    events = []
    class Output(io.StringIO):
        def write(self, line):
            events.append(("write", line))
            if mode == "write-error": raise OSError("PRIVATE")
            n = super().write(line)
            return n - (mode == "short")
        def flush(self):
            events.append(("flush",))
            if mode == "flush-error": raise OSError("PRIVATE")
        def close(self):
            events.append(("close",))
    out, err = Output(), io.StringIO()
    record = dict(protocol_delivery="not-required", delivery_error=None)
    result = invoke(monkeypatch, out, err, record)
    assert [e[0] for e in events] == (["write"] if mode in {"write-error", "short"} else ["write", "flush"])
    assert json.loads(events[0][1]) == {"decision": "block", "reason": "selected reason"}
    expected = ("write-flush-ok", None) if mode == "healthy" else ("failed", "ShortWrite" if mode == "short" else "OSError")
    assert (result["protocol_delivery"], result["delivery_error"]) == expected
    assert err.getvalue() == ("" if mode == "healthy" else D)


def test_control_no_response_never_accesses_stdout(monkeypatch):
    class Forbidden:
        def __getattr__(self, name): raise AssertionError("stdout accessed")
    record = dict(protocol_delivery="not-required", delivery_error=None)
    err = io.StringIO()
    assert invoke(monkeypatch, Forbidden(), err, record, reason=None) == record
    assert err.getvalue() == ""


def test_red_exception_class_is_sanitized_without_stringifying(monkeypatch):
    class PrivateError(Exception):
        def __str__(self): raise AssertionError("exception string accessed")
    PrivateError.__name__ = "Private.error-" + "X" * 90
    class Output(io.StringIO):
        def write(self, line): raise PrivateError()
    record = dict(protocol_delivery="not-required", delivery_error=None)
    err = io.StringIO()
    result = invoke(monkeypatch, Output(), err, record)
    assert result["protocol_delivery"] == "failed"
    assert result["delivery_error"] == ("Private_error_" + "X" * 90)[:80]
    assert err.getvalue() == D


def test_red_scanner_exception_delivery(monkeypatch, tmp_path):
    path = tmp_path / "transcript.jsonl"
    path.write_text(json.dumps({"type": "assistant", "message": {"content": "The deploy is running."}}) + "\n")
    monkeypatch.delenv("HONESTY_GATE_CONFIG", raising=False)
    monkeypatch.setattr(h, "load_config", lambda: h.DEFAULT_CONFIG)
    def fail(*args, **kwargs): raise RuntimeError("PRIVATE scanner detail")
    monkeypatch.setattr(h, "scan_turn", fail)
    monkeypatch.setattr(sys, "stdin", io.StringIO(json.dumps({"transcript_path": str(path)})))
    monkeypatch.setattr(sys, "argv", ["hook"])
    records = []
    monkeypatch.setattr(h, "_write_stage", lambda rec: records.append(dict(rec)))
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        assert h.main() == 0
    assert json.loads(out.getvalue()) == {"decision": "block", "reason": "CANNOT CHECK — evaluation raised RuntimeError."}
    assert len(records) == 1
    rec = records[0]
    assert (rec["stage"], rec["reason_code"], rec["records_inspected"], rec["findings_count"]) == ("SCAN", "EVALUATION_ERROR", 1, None)
    assert (rec["protocol_delivery"], rec["delivery_error"]) == ("write-flush-ok", None)
    assert err.getvalue() == ("honesty-stop-gate: UNMEASURED identity coverage; see stage record.\n"
                              "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.\n")
    assert "PRIVATE" not in json.dumps(rec) + out.getvalue() + err.getvalue()
