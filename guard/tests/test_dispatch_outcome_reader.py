"""guard/dispatch_outcome.py with the records of templates/dispatch-wrapper.sh.template: a job that was cut off
is "outcome unknown", never failed and never ok."""
import hashlib
import importlib.util
import json
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time

import pytest

REPO = pathlib.Path(__file__).resolve().parents[2]
READER = REPO / "guard" / "dispatch_outcome.py"
TEMPLATE = REPO / "templates" / "dispatch-wrapper.sh.template"
ALL_PASS = "DISPATCH OUTCOME HAS TEETH - ALL CHECKS PASSED"


def read(*paths, env=None):
    return subprocess.run([sys.executable, str(READER), *map(str, paths)], capture_output=True, text=True, timeout=60,
                          env={**os.environ, **(env or {})})


def start(out, attempt="a1", **more):
    pathlib.Path(f"{out}.started.json").write_text(json.dumps(
        {"attempt": attempt, "artifact_path": str(out), "lane": "m c high", "timestamp": "2026-12-31T01:02:03Z", **more}))


def receipt(out, attempt="a1", outcome="ok", status=0, **more):
    data = out.read_bytes() if out.exists() else b""
    record = {"artifact_path": str(out), "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest() if data else None,
              "exit_status": status, "lane": "m c high", "timestamp": "2026-12-31T01:05:00Z", "outcome": outcome,
              "attempt": attempt, **more}
    pathlib.Path(f"{out}.receipt.json").write_text(json.dumps({k: v for k, v in record.items() if v != "DROP"}))


@pytest.fixture
def out(tmp_path):
    path = tmp_path / "out.md"
    path.write_text("a report\n")
    return path


def in_a_folder(check):
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder, "out.md")
        path.write_text("a report\n")
        check(path)


def test_a_finished_job():
    def check(out):
        start(out), receipt(out)
        r = read(out)
        assert (r.returncode, r.stdout) == (0, f"OK: {out}\n"), r
    in_a_folder(check)


@pytest.mark.parametrize("outcome,status", [("partial", 3), ("empty", 1), ("timeout", 124), ("usage", 2)])
def test_a_job_that_ended_otherwise(out, outcome, status):
    if outcome == "empty":
        out.write_text("")
    start(out), receipt(out, outcome=outcome, status=status)
    r = read(out)
    hint = ". It may have changed something before it ended: look at that before you start it again."
    assert (r.returncode, r.stdout) == (1, f"ENDED {outcome} (exit {status}): {out}{hint}\n")


@pytest.mark.parametrize("left", [None, ""])
def test_a_refused_call_speaks_of_changes_only_if_there_is_an_output(out, left):
    """A wrapper from a template up to v0.1.29 wrote "usage" after a closed terminal, too; then the output exists, empty or not."""
    out.write_text("")
    start(out), receipt(out, outcome="usage", status=2)
    if left is None:
        out.unlink()
    r = read(out)
    assert r.returncode == 1 and r.stdout.startswith("ENDED usage (exit 2): ")
    assert ("look at that before you start it again" in r.stdout) == (left is not None)


def test_a_start_without_a_receipt_is_unknown(out):
    start(out)
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith(f"OUTCOME UNKNOWN: {out}: started 2026-12-31T01:02:03Z")
    assert "may still be running" in r.stdout and "Check what it changed before you start it again" in r.stdout
    assert "fail" not in r.stdout.lower() and r.stdout.count("\n") == 1


def test_a_receipt_of_another_attempt_says_nothing_about_this_one():
    def check(out):
        for old in ("a0", "DROP"):
            start(out, "a1"), receipt(out, old)
            r = read(out)
            assert r.returncode == 2 and r.stdout.startswith("OUTCOME UNKNOWN: ") and "another attempt" in r.stdout, (old, r)
    in_a_folder(check)


@pytest.mark.parametrize("attempt", ["a1", "DROP"])
def test_a_receipt_without_a_start_record_is_read_by_itself(out, attempt):
    receipt(out, attempt)
    r = read(out)
    assert (r.returncode, r.stdout) == (0, f"OK: {out} (no start record)\n")


def test_no_record_at_all(out):
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith(f"CANNOT CHECK: {out}: ") and "no start record and no receipt" in r.stdout


def test_an_artifact_that_is_not_the_one_of_the_receipt():
    def check(out):
        start(out), receipt(out)
        for change in (b"other bytes\n", b"", None):
            out.unlink() if change is None else out.write_bytes(change)
            r = read(out)
            assert r.returncode == 2 and r.stdout.startswith("CANNOT CHECK: ") and "not the one that the receipt describes" in r.stdout, (change, r)
    in_a_folder(check)


@pytest.mark.parametrize("more", [
    {"outcome": "fine"}, {"outcome": None}, {"outcome": ["ok"]}, {"outcome": "DROP"}, {"exit_status": 3}, {"exit_status": True}, {"outcome": "partial", "exit_status": True},
    {"exit_status": "0"}, {"exit_status": "DROP"}, {"sha256": 5}, {"sha256": "DROP"}, {"attempt": ""}, {"attempt": 7}, {"attempt": None}])
def test_a_receipt_that_cannot_be_used(out, more):
    start(out), receipt(out, **more)
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith("CANNOT CHECK: ") and not r.stderr, r.stdout


def test_ok_needs_an_artifact(out):
    out.write_text("")
    start(out), receipt(out)
    assert read(out).returncode == 2


@pytest.mark.parametrize("which", ["started", "receipt"])
@pytest.mark.parametrize("text", [b"", b"[]", b"null", b"{", b"\xff\xfe", b'{"attempt": 1e999}', b"[" * 100_000, b'{"attempt": "a1", "attempt": "a2"}',
                                  b'{"attempt": ' + b"9" * 5000 + b"}"])
def test_a_record_that_cannot_be_read(out, which, text):
    start(out), receipt(out)
    pathlib.Path(f"{out}.{which}.json").write_bytes(text)
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith("CANNOT CHECK: ") and f"{which}.json" in r.stdout and not r.stderr


@pytest.mark.parametrize("which", ["started", "receipt"])
@pytest.mark.parametrize("kind", ["fifo", "folder", "dead link", "closed"])
def test_a_record_that_is_there_and_no_readable_file_is_not_taken_for_absent(out, which, kind):
    start(out), receipt(out)
    path = pathlib.Path(f"{out}.{which}.json")
    path.unlink()
    if kind == "fifo":
        os.mkfifo(path)
    elif kind == "folder":
        path.mkdir()
    elif kind == "dead link":
        path.symlink_to("nowhere")
    else:
        path.write_text("{}"), path.chmod(0)
        if os.access(path, os.R_OK):
            pytest.skip("this user can read a file without permissions")
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith("CANNOT CHECK: ") and f"{which}.json" in r.stdout


def test_a_run_that_begins_during_the_check(out, monkeypatch, capsys):
    spec = importlib.util.spec_from_file_location("dispatch_outcome", READER)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    start(out), receipt(out)
    digest_of = module.digest_of
    monkeypatch.setattr(module, "digest_of", lambda path: (digest_of(path), start(out, "a2"))[0])
    assert module.main([str(out)]) == 2 and capsys.readouterr().out.startswith("CANNOT CHECK: ")


def test_a_fifo_as_the_artifact_does_not_hang(out):
    start(out), receipt(out)
    out.unlink(), os.mkfifo(out)
    r = read(out)
    assert r.returncode == 2 and r.stdout.startswith("CANNOT CHECK: ")


def test_a_folder_leaves_no_descriptor_open(tmp_path):
    good = tmp_path / "good.md"
    good.write_text("x\n"), start(good), receipt(good)
    bad = [tmp_path / f"b{i}" for i in range(80)]
    for path in bad:
        pathlib.Path(f"{path}.started.json").mkdir()
    r = subprocess.run(["bash", "-c", 'ulimit -n 40; exec "$@"', "x", sys.executable, str(READER), *map(str, bad), str(good)],
                       capture_output=True, text=True, timeout=60)
    assert r.stdout.splitlines()[-1] == f"OK: {good}", r.stdout[-300:] + r.stderr[-300:]


def test_several_outputs_and_the_worst_decides(tmp_path):
    paths = [tmp_path / n for n in ("a.md", "b.md", "c.md")]
    for p in paths:
        p.write_text("x\n"), start(p)
    receipt(paths[0]), receipt(paths[1], outcome="partial", status=3)
    words = ["OK", "ENDED partial (exit 3)", "OUTCOME UNKNOWN"]
    for order in ((0, 1, 2), (2, 1, 0)):
        r = read(*(paths[i] for i in order))
        assert r.returncode == 2 and [line.split(":")[0] for line in r.stdout.splitlines()] == [words[i] for i in order]
    assert read(*paths[:2]).returncode == 1 and read(paths[0], paths[0]).returncode == 0


def test_a_name_or_a_time_cannot_write_a_line_of_its_own(tmp_path):
    out = tmp_path / "x\n::error::made up ##[error]y"
    out.write_text("x\n"), start(out, timestamp="now\n::error::made up")
    r = read(out)
    assert r.returncode == 2 and r.stdout.count("\n") == 1 and "##[" not in r.stdout


def test_an_output_that_cannot_encode_the_name(tmp_path):
    out = tmp_path / "bericht-ü.md"
    out.write_text("x\n"), start(out), receipt(out)
    r = read(out, env={"PYTHONIOENCODING": "ascii", "PYTHONUTF8": "0"})
    assert r.returncode == 0 and r.stdout.startswith("OK: ") and not r.stderr


def test_a_wrong_call():
    assert read().returncode == 2


# ---- the records of the wrapper itself

def wrapper(tmp_path, body, ready=True):
    worker = tmp_path / "worker.sh"
    worker.write_text("#!/bin/sh\n" + body), worker.chmod(0o755)
    text = TEMPLATE.read_text(encoding="utf-8")
    if ready:
        for a, b in (("MODEL='<MODEL_ID>'", "MODEL='m'"), ("EFFORT='<EFFORT_TIER>'", "EFFORT='high'"), ("MODEL_CLI='<MODEL_CLI>'", f"MODEL_CLI='{worker}'")):
            assert text.count(a) == 1
            text = text.replace(a, b)
    script, brief = tmp_path / "wrapper.sh", tmp_path / "brief.md"
    script.write_text(text), brief.write_text("a brief\n")
    return [ "bash", str(script), str(brief), str(tmp_path / "out.md")]


def records(tmp_path):
    return [json.loads((tmp_path / f"out.md.{n}.json").read_text()) if (tmp_path / f"out.md.{n}.json").exists() else None for n in ("started", "receipt")]


def test_each_run_has_a_start_record_and_a_receipt_with_the_same_id(tmp_path):
    call = wrapper(tmp_path, f'cp "{tmp_path}/out.md.started.json" "{tmp_path}/seen"; echo done\n')
    ids = []
    for _ in range(2):
        r = subprocess.run(call, capture_output=True, text=True, timeout=60)
        begun, ended = records(tmp_path)
        assert r.returncode == 0 and begun["attempt"] == ended["attempt"] and json.loads((tmp_path / "seen").read_text()) == begun
        assert set(begun) == {"attempt", "artifact_path", "lane", "timestamp"} and begun["lane"] == ended["lane"]
        assert read(tmp_path / "out.md").stdout == f"OK: {tmp_path}/out.md\n"
        ids.append(begun["attempt"])
    assert ids[0] != ids[1]


def test_a_second_run_that_is_killed_does_not_show_the_end_of_the_first(tmp_path):
    call = wrapper(tmp_path, "echo done\n")
    assert subprocess.run(call, capture_output=True, timeout=60).returncode == 0
    call = wrapper(tmp_path, f'echo $$ > "{tmp_path}/ready.tmp"; mv "{tmp_path}/ready.tmp" "{tmp_path}/ready"; exec sleep 60\n')
    p = subprocess.Popen(call, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        end = time.monotonic() + 30
        while not (tmp_path / "ready").exists():
            assert time.monotonic() < end and p.poll() is None
            time.sleep(0.02)
        p.kill(), p.wait(30)
        begun, ended = records(tmp_path)
        r = read(tmp_path / "out.md")
        assert ended is None and r.returncode == 2 and r.stdout.startswith("OUTCOME UNKNOWN: ") and begun["timestamp"] in r.stdout
    finally:
        if p.poll() is None:
            p.kill(), p.wait(30)
        os.kill(int((tmp_path / "ready").read_text()), signal.SIGKILL)


@pytest.mark.parametrize("body,rc,first", [("echo x; exit 3\n", 2, "ENDED partial (exit 3): "), ("exit 1\n", 1, "ENDED empty (exit 1): ")])
def test_a_run_that_ended_otherwise_is_known(tmp_path, body, rc, first):
    assert subprocess.run(wrapper(tmp_path, body), capture_output=True, timeout=60).returncode == rc
    r = read(tmp_path / "out.md")
    assert r.returncode == 1 and r.stdout.startswith(first)


def test_a_call_that_starts_no_worker_is_known(tmp_path):
    assert subprocess.run(wrapper(tmp_path, "echo x\n", ready=False), capture_output=True, timeout=60).returncode == 2
    assert read(tmp_path / "out.md").stdout.startswith("ENDED usage (exit 2): ")


def test_a_prepared_temporary_name_is_not_written_through(tmp_path):
    call, other = wrapper(tmp_path, "echo x\n"), tmp_path / "other"
    other.write_text("mine"), (tmp_path / "out.md.started.json.tmp").symlink_to(other)
    assert subprocess.run(call, capture_output=True, timeout=60).returncode == 0
    assert other.read_text() == "mine" and read(tmp_path / "out.md").returncode == 0
    assert sorted(p.name for p in tmp_path.glob("*.tmp")) == ["out.md.started.json.tmp"] and not list(tmp_path.glob(".*"))
    long = tmp_path / ("n" * 235)
    assert subprocess.run([*call[:-1], str(long)], capture_output=True, timeout=60).returncode == 0 and read(long).returncode == 0


def test_a_run_that_ended_before_it_had_an_id_gives_none(tmp_path):
    call = wrapper(tmp_path, f'touch "{tmp_path}/ran"\n')
    fake = tmp_path / "bin"
    fake.mkdir()
    (fake / "python3").write_text(f'#!/bin/sh\ncase "$2" in *uuid.uuid4*) exit 1;; esac\nexec "{sys.executable}" "$@"\n')
    (fake / "python3").chmod(0o755)
    r = subprocess.run(call, capture_output=True, text=True, timeout=60, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"})
    begun, ended = records(tmp_path)
    assert r.returncode == 2 and "start record" in r.stderr and not (tmp_path / "ran").exists()
    assert begun is None and "attempt" not in ended and read(tmp_path / "out.md").stdout.startswith("ENDED usage (exit 2): ")
    start(tmp_path / "out.md", "earlier"), receipt(tmp_path / "out.md", "earlier", "empty", 1)
    assert read(tmp_path / "out.md").returncode == 1
    assert subprocess.run(call, capture_output=True, timeout=60, env={**os.environ, "PATH": f"{fake}:{os.environ['PATH']}"}).returncode == 2
    assert read(tmp_path / "out.md").stdout.startswith("OUTCOME UNKNOWN: ")     # not the end of the earlier run


def test_no_worker_without_a_start_record(tmp_path):
    call = wrapper(tmp_path, f'touch "{tmp_path}/ran"; echo x\n')
    (tmp_path / "out.md.started.json").mkdir()
    r = subprocess.run(call, capture_output=True, text=True, timeout=60)
    assert r.returncode == 2 and "start record" in r.stderr and not (tmp_path / "ran").exists()


ALL = [test_a_finished_job, test_a_receipt_of_another_attempt_says_nothing_about_this_one, test_an_artifact_that_is_not_the_one_of_the_receipt]

if __name__ == "__main__":                                # these three run without pytest's own arguments, for the mutation harness
    failures = 0
    for fn in ALL:
        try:
            fn()
            print("  ok    %s" % fn.__name__)
        except Exception as exc:                          # an error in one check is that check's failure
            failures += 1
            print("  FAIL  %s: %s" % (fn.__name__, str(exc) or type(exc).__name__))
    if failures:
        print("RESULT: %d check(s) RED" % failures)
        sys.exit(1)
    print(ALL_PASS)
