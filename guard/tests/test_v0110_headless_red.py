"""v0.1.10 orchestrator acceptance gate for D2: the JSON-only post-exit text adapter, driven as a CLI.

Written independently of the implementation to enforce terminal-result validation, configuration refusal and result-text-only coverage in the public headless-result contract. Every test runs `guard/headless_turn_end.py` in a child process and reads
only rc, stdout and stderr; no private symbol is named. Plan 7.8 files none of these as an f7451f9 RED result
(the script does not exist there); they are new-feature acceptance cases. On f7451f9 each fails on its receipt
or usage assertion, because a missing script prints no receipt (plan 7.8: "A missing-script rc2 is never a valid
CANNOT CHECK receipt"). The real-capture row uses the orchestrator-supplied sanitized fixture
(provenance in real-success.provenance.json); its expected verdict was derived by scanning its result text.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
import pytest

REPO = Path(__file__).resolve().parents[2]
SCRIPT = REPO / "guard" / "headless_turn_end.py"
FIXTURES = REPO / "guard" / "tests" / "fixtures" / "headless_turn_end"
C = "The deploy is running."
EMPTY_SHA = "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"
TOP = {"artifact_path", "bytes", "sha256", "exit_status", "lane", "timestamp", "outcome", "turn_end"}
TURN_END = {"verdict", "reason_code", "coverage", "findings", "config_refusals", "checker_exit_status"}
VERDICT_RC = {"PASS": 0, "BLOCK": 1, "CANNOT CHECK": 2}


def J(s, **over):
    d = {"type": "result", "subtype": "success", "is_error": False, "result": s}
    d.update(over)
    return json.dumps(d).encode("utf-8")


@pytest.fixture
def env_dir(tmp_path):
    cfg = tmp_path / "config.json"
    cfg.write_text("{}", encoding="utf-8")
    return tmp_path, cfg


def run(tmp_path, cfg, args, extra_env=None):
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("HONESTY_GATE_") and k not in ("CI", "PYTEST_ADDOPTS", "PYTEST_CURRENT_TEST")}
    sentinel = tmp_path / "stage-sentinel.jsonl"
    env["HONESTY_GATE_STAGE_LOG"] = str(sentinel)
    if cfg is not None:
        env["HONESTY_GATE_CONFIG"] = str(cfg)
    env.update(extra_env or {})
    r = subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(REPO), env=env,
                       capture_output=True, text=True, timeout=60)
    assert not sentinel.exists(), "the adapter wrote a stage log"
    return r


def receipt(r):
    assert r.stdout.endswith("\n") and len(r.stdout.splitlines()) == 1, (
        f"expected one JSON receipt line; rc={r.returncode} stdout={r.stdout!r} stderr={r.stderr[-300:]!r}")
    d = json.loads(r.stdout)
    assert isinstance(d, dict) and TOP <= set(d), sorted(d) if isinstance(d, dict) else d
    t = d["turn_end"]
    assert isinstance(t, dict) and TURN_END <= set(t), t
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", d["timestamp"]), d["timestamp"]
    assert t["checker_exit_status"] == r.returncode == VERDICT_RC[t["verdict"]], (t, r.returncode)
    assert isinstance(t["findings"], list) and isinstance(t["config_refusals"], list), t
    for f in t["findings"]:
        assert isinstance(f["claim"], str) and isinstance(f["missing_subjects"], list), f
        assert isinstance(f["context"], str) and (f["where"] is None or isinstance(f["where"], str)), f
    return d


def k0(path, status="0", *more):
    return ["--format", "json", "--capture", str(path), "--worker-exit-code", status, *more]


def capture(tmp_path, data, name="capture.json"):
    p = tmp_path / name
    p.write_bytes(data)
    return p


def assert_accounted(d, p, data):
    assert d["artifact_path"] == str(p.resolve()) and d["bytes"] == len(data), d
    assert d["sha256"] == hashlib.sha256(data).hexdigest(), d


# --- instrument control: the receipt reader accepts a well-formed receipt and rejects malformed ones ---

def test_receipt_reader_controls():
    good = {"artifact_path": "/x", "bytes": 1, "sha256": "a", "exit_status": 0, "lane": None,
            "timestamp": "2026-11-04T00:00:00Z", "outcome": None,
            "turn_end": {"verdict": "PASS", "reason_code": "PASS", "coverage": "result-text-only",
                         "findings": [], "config_refusals": [], "checker_exit_status": 0}}
    cp = subprocess.CompletedProcess
    assert receipt(cp([], 0, json.dumps(good) + "\n", ""))["turn_end"]["verdict"] == "PASS"
    bad_rc = dict(good, turn_end=dict(good["turn_end"], checker_exit_status=1))
    for out, rc in [("", 2), (json.dumps(good) + "\n" + json.dumps(good) + "\n", 0),
                    (json.dumps(good), 0), (json.dumps(bad_rc) + "\n", 0), (json.dumps(good) + "\n", 1)]:
        with pytest.raises(AssertionError):
            receipt(cp([], rc, out, ""))


# --- scanned outcomes ---

@pytest.mark.parametrize("text", ["ordinary prose", "deployed and running."])
def test_pass_and_near_miss(env_dir, text):
    tmp, cfg = env_dir
    data = J(text)
    p = capture(tmp, data)
    d = receipt(run(tmp, cfg, k0(p)))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"], t["findings"]) == ("PASS", "PASS", "result-text-only", [])
    assert_accounted(d, p, data)
    assert (d["exit_status"], d["lane"], d["outcome"]) == (0, None, None)


def test_block_keeps_outer_outcome(env_dir):
    tmp, cfg = env_dir
    p = capture(tmp, J(C))
    d = receipt(run(tmp, cfg, k0(p, "0", "--worker-outcome", "ok", "--lane", "gate-lane")))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"]) == ("BLOCK", "UNBACKED_CLAIM", "result-text-only")
    assert any("deploy" in f["missing_subjects"] for f in t["findings"]), t["findings"]
    assert (d["outcome"], d["lane"]) == ("ok", "gate-lane")


def test_early_claim_in_concatenation_blocks(env_dir):
    tmp, cfg = env_dir
    p = capture(tmp, J(C + "\n\nordinary prose"))
    t = receipt(run(tmp, cfg, k0(p)))["turn_end"]
    assert (t["verdict"], t["reason_code"]) == ("BLOCK", "UNBACKED_CLAIM")


def test_real_capture_fixture_passes(env_dir):
    tmp, cfg = env_dir
    p = FIXTURES / "real-success.json"
    prov = json.loads((FIXTURES / "real-success.provenance.json").read_text(encoding="utf-8"))
    data = p.read_bytes()
    assert prov["label"] == "REAL" and prov["sanitized_sha256"] == hashlib.sha256(data).hexdigest(), prov
    d = receipt(run(tmp, cfg, k0(p, str(prov["worker_exit_status"]))))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"], t["findings"]) == ("PASS", "PASS", "result-text-only", [])
    assert_accounted(d, p, data)


# --- CANNOT CHECK families (first applicable condition wins) ---

def test_worker_failed_still_accounts(env_dir):
    tmp, cfg = env_dir
    data = J("ordinary prose")
    p = capture(tmp, data)
    d = receipt(run(tmp, cfg, k0(p, "7")))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"]) == ("CANNOT CHECK", "WORKER_FAILED", "none")
    assert_accounted(d, p, data)
    assert d["exit_status"] == 7


def test_worker_failure_dominates_absent_capture(env_dir):
    """RN-3: a nonexistent capture with --worker-exit-code 7 is WORKER_FAILED, and the failed read is null/null."""
    tmp, cfg = env_dir
    d = receipt(run(tmp, cfg, k0(tmp / "never-written.json", "7")))
    assert d["turn_end"]["reason_code"] == "WORKER_FAILED"
    assert (d["bytes"], d["sha256"], d["exit_status"]) == (None, None, 7)


@pytest.mark.parametrize("data,code", [
    (J("", is_error=True), "TERMINAL_ERROR_FLAG"),
    (J("", subtype="error"), "TERMINAL_SUBTYPE"),
    (b"{", "CAPTURE_JSON_INVALID"),
    (b"[" * 100000 + b"]" * 100000, "CAPTURE_JSON_INVALID"),
    (b"", "CAPTURE_EMPTY"),
], ids=["error-flag", "error-subtype", "truncated", "deep-nesting", "empty"])
def test_capture_rejections(env_dir, data, code):
    tmp, cfg = env_dir
    p = capture(tmp, data)
    d = receipt(run(tmp, cfg, k0(p)))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"]) == ("CANNOT CHECK", code, "none")
    assert_accounted(d, p, data)
    if not data:
        assert d["sha256"] == EMPTY_SHA


def test_stream_json_is_unsupported(env_dir):
    tmp, cfg = env_dir
    data = b'{"type":"tool_call","id":"p"}\n' + J(C)
    p = capture(tmp, data)
    d = receipt(run(tmp, cfg, ["--format", "stream-json", "--capture", str(p), "--worker-exit-code", "0"]))
    assert (d["turn_end"]["verdict"], d["turn_end"]["reason_code"]) == ("CANNOT CHECK", "FORMAT_UNSUPPORTED")
    assert_accounted(d, p, data)


def test_unreadable_capture(env_dir):
    tmp, cfg = env_dir
    folder = tmp / "a-directory"
    folder.mkdir()
    d = receipt(run(tmp, cfg, k0(folder)))
    assert d["turn_end"]["reason_code"] == "CAPTURE_UNREADABLE"
    assert (d["bytes"], d["sha256"]) == (None, None)


@pytest.mark.parametrize("config_body,refusal", [
    ({"subjects": []}, "subjects: expected a nonempty list of nonblank strings — default kept"),
    (None, "configuration: selected path is missing or not a file — defaults kept"),
])
def test_config_refused(tmp_path, config_body, refusal):
    cfg = tmp_path / "config.json"
    if config_body is not None:
        cfg.write_text(json.dumps(config_body), encoding="utf-8")
    p = capture(tmp_path, J("ordinary prose"))
    t = receipt(run(tmp_path, cfg, k0(p)))["turn_end"]
    assert (t["verdict"], t["reason_code"], t["config_refusals"]) == ("CANNOT CHECK", "CONFIG_REFUSED", [refusal])


# --- invocation ---

@pytest.mark.parametrize("args", [
    ["--format", "json", "--capture", "", "--worker-exit-code", "0"],
    ["--format", "", "--capture", "CAPTURE", "--worker-exit-code", "0", "--lane", "x", "--worker-outcome", "ok"],
    ["--format", "json", "--capture", "CAPTURE"],
    ["--format", "json", "--capture", "CAPTURE", "--worker-exit-code", "-1"],
    ["--format", "json", "--capture", "CAPTURE", "--worker-exit-code", "0", "--bad"],
])
def test_invocation_invalid_nulls_inputs(env_dir, args):
    """RN-14: INVOCATION_INVALID nulls artifact_path, exit_status, lane and outcome; no read, no scan."""
    tmp, cfg = env_dir
    p = capture(tmp, J(C))
    argv = [str(p) if a == "CAPTURE" else a for a in args]
    d = receipt(run(tmp, cfg, argv))
    t = d["turn_end"]
    assert (t["verdict"], t["reason_code"], t["coverage"], t["findings"]) == (
        "CANNOT CHECK", "INVOCATION_INVALID", "none", [])
    assert (d["artifact_path"], d["exit_status"], d["lane"], d["outcome"]) == (None, None, None, None)
    assert (d["bytes"], d["sha256"]) == (None, None)


def test_help_prints_usage_without_receipt(env_dir):
    tmp, cfg = env_dir
    r = run(tmp, cfg, ["--help"])
    assert r.returncode == 2 and "usage" in r.stdout.lower(), (r.returncode, r.stdout[:200], r.stderr[-200:])
    for line in r.stdout.splitlines():
        try:
            assert not isinstance(json.loads(line), dict), "help printed a receipt"
        except ValueError:
            pass
