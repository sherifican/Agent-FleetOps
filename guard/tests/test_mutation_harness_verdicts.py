"""Thin verdict contract: crashes and marker contradictions are not kills."""
import os
import re
import subprocess
import sys
from pathlib import Path
import pytest
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mutation_harness as m
TB = "Traceback (most recent call last):\nRuntimeError: planted"
MARKER = m.GUARDS["scrub"][1]

@pytest.mark.parametrize("key,rc,out", [
    ("scrub",1,TB), ("scrub",127,"plain"), ("scrub",-9,"plain"),
    ("scrub",126,"plain"), ("scrub",128,"plain"), ("scrub",137,"plain"),
    ("scrub",2,"plain"), ("scrub",1,MARKER), ("scrub",0,TB),
    ("scrub",0,TB+MARKER), ("prefilter",2,TB),
], ids=["crash","not-found","signal","cannot-exec","128","137","2","marker-1","crash-0","crash-marker-0","prefilter-crash"])
def test_red_error(key,rc,out):
    assert m.classify(key,rc,out)[0] == "ERROR"

@pytest.mark.parametrize("key,rc,out,want", [
    ("prefilter",2,"UNMEASURED","ABSTAINED"), ("scrub",-1,"","ERROR"),
    ("scrub",0,MARKER,"SURVIVED"), ("scrub",0,"plain","ANOMALY"),
    ("scrub",1,"FAIL","KILLED"),
])
def test_green_control(key,rc,out,want):
    assert m.classify(key,rc,out)[0] == want


def test_red_clean_marker_with_traceback():
    assert m.guard_green("scrub", 0, MARKER + "\n" + TB) is False
    assert m.classify("scrub", 0, MARKER + "\n" + TB)[0] == "ERROR"


@pytest.fixture
def tiny_main(monkeypatch, tmp_path, capsys):
    """Exercise the real main while checking each phase's actual sandbox bytes."""
    from subprocess import CompletedProcess

    source = tmp_path / "source"
    (source / "guard").mkdir(parents=True)
    (source / "guard/tiny.py").write_text("value = 1\n")
    sandbox = tmp_path / "sandbox"
    sandbox.mkdir()
    calls, statuses, cleanups = [], [], []
    mkdtemp_calls, guard_returns = [], []
    queue = []
    monkeypatch.setattr(m, "REPO", str(source))
    monkeypatch.setattr(m, "FILES", ["guard/tiny.py"])
    monkeypatch.setattr(m, "GUARDS", {"tiny": ("guard/tiny.py", "TINY OK")})
    monkeypatch.setattr(m, "MUTATIONS", [dict(id="T1", guard="tiny", file="guard/tiny.py",
        old="value = 1", new="value = 2", desc="tiny control", claims="tiny predicate")])
    monkeypatch.setattr(sys, "argv", ["mutation_harness.py"])

    def status(args, cwd):
        assert args == m.GIT_STATUS
        assert cwd == str(source)
        assert queue, "unexpected Git observation"
        result = queue.pop(0)
        if isinstance(result, OSError):
            statuses.append((args, cwd, result))
            raise result
        statuses.append((args, cwd, result.stdout))
        return result

    def mkdtemp(*, prefix):
        mkdtemp_calls.append(prefix)
        assert prefix == "mutation_harness_"
        assert not list(sandbox.iterdir())
        return str(sandbox)

    def cleanup(path, *, ignore_errors):
        assert path == str(sandbox)
        assert ignore_errors is True
        cleanups.append(path)

    monkeypatch.setattr(m, "sh", status)
    monkeypatch.setattr(m.tempfile, "mkdtemp", mkdtemp)
    monkeypatch.setattr(m.shutil, "rmtree", cleanup)

    def execute(inject=None, *, status_results=None, expect_initial_unavailable=False,
                mutant_result=(1, "FAIL"), baseline_result=None):
        assert Path(m.__file__).resolve().is_relative_to(Path(__file__).resolve().parents[2])
        queue.extend(status_results if status_results is not None else [
            CompletedProcess(["git", "status", "--porcelain"], 0, stdout="", stderr=""),
            CompletedProcess(["git", "status", "--porcelain"], 0, stdout="", stderr=""),
        ])
        def guard(path, key):
            assert path == str(sandbox)
            assert key == "tiny"
            number = len(calls) + 1
            assert number <= 4
            content = (sandbox / "guard/tiny.py").read_text()
            assert content == ("value = 2\n" if number == 2 else "value = 1\n")
            calls.append((number, key, content))
            result = (mutant_result if number == 2 else
                      baseline_result or (0, "TINY OK" + ("\n" + TB if number == inject else "")))
            guard_returns.append((number, *result))
            return result

        monkeypatch.setattr(m, "run_guard", guard)
        rc = m.main()
        printed = capsys.readouterr().out
        if expect_initial_unavailable:
            assert mkdtemp_calls == []
            assert cleanups == []
            assert calls == []
            assert len(statuses) == 1
            assert not (sandbox / "guard/tiny.py").exists()
        else:
            assert len(mkdtemp_calls) == 1
            assert len(cleanups) == 1
            assert (sandbox / "guard/tiny.py").read_text() == "value = 1\n"
            assert [n for n, _, _ in calls] == ([1] if inject == 1 else [1, 2, 3, 4])
        return rc, printed, calls, statuses

    execute.mkdtemp_calls = mkdtemp_calls
    execute.cleanups = cleanups
    execute.guard_returns = guard_returns
    execute.statuses = statuses
    execute.remaining_status = queue
    execute.source = source
    return execute


def test_red_main_baseline_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(1)
    assert rc == 2
    assert "BASELINE FAILED" in out
    assert "TINY OK\n" + TB in out
    assert "running 1 mutations:" not in out
    assert calls == [(1, "tiny", "value = 1\n")]
    assert len(statuses) == 1


def test_the_report_of_a_failed_baseline_is_no_ci_command_wherever_the_cut_falls(tiny_main):
    """2000 characters are printed. The cut falls in front of the first `::`."""
    report = "::error::cut\n  ::warning::line\nx ##[group]y\nstd::error::type\n"
    report += "x" * (2000 - len(report))
    rc, out, _calls, _statuses = tiny_main(1, baseline_result=(1, "a.py" + report))
    assert rc == 2 and "BASELINE FAILED" in out
    assert "\n\\x3a:error::cut\n  \\x3a:warning::line\nx ##\\x5bgroup]y\nstd::error::type\nxxx" in out


def test_a_carriage_return_in_the_output_of_a_guard_starts_no_ci_command_either(tiny_main, tmp_path):
    """Through the real run_guard: it reads text, so a carriage return is a line end when the report is made."""
    (tmp_path / "cr/guard").mkdir(parents=True)
    (tmp_path / "cr/guard/tiny.py").write_text(
        "import os\nos.write(1, b'one\\r::add-mask::x\\r\\n  ::warning::y\\r')\nraise SystemExit(1)\n")
    result = m.run_guard(str(tmp_path / "cr"), "tiny")
    assert result[0] == 1 and "::add-mask::x" in result[1]
    rc, out, _calls, _statuses = tiny_main(1, baseline_result=result)
    assert rc == 2 and "BASELINE FAILED" in out
    assert [ln for ln in re.split(r"\r\n|\r|\n", out) if re.match(r"\s*::", ln)] == [], ascii(out)
    assert "\\x3a:add-mask::x" in out and "  \\x3a:warning::y" in out


def test_red_main_restore_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(3)
    assert rc == 2
    assert [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "INTEGRITY ERRORS:" in out
    assert "guard NOT green after restore" in out
    assert "final sweep:" not in out
    assert len(statuses) == 2 and statuses[0] == statuses[1]


def test_red_main_final_traceback(tiny_main):
    rc, out, calls, statuses = tiny_main(4)
    assert rc == 2
    assert [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "INTEGRITY ERRORS:" in out
    assert "final sweep: tiny not green on pristine sandbox" in out
    assert "guard NOT green after restore" not in out
    assert len(statuses) == 2 and statuses[0] == statuses[1]


def test_control_clean_marker_and_main(tiny_main):
    assert m.guard_green("tiny", 0, "TINY OK") is True
    assert m.guard_green("tiny", 1, "TINY OK") is False
    assert m.guard_green("tiny", 0, "plain") is False
    rc, out, calls, statuses = tiny_main()
    assert rc == 0
    assert "1 KILLED" in out
    assert calls == [(1, "tiny", "value = 1\n"), (2, "tiny", "value = 2\n"),
                     (3, "tiny", "value = 1\n"), (4, "tiny", "value = 1\n")]
    assert len(statuses) == 2 and statuses[0] == statuses[1]
    assert "INTEGRITY ERRORS:" not in out


def _observation(rc=0, stdout="", stderr=""):
    from subprocess import CompletedProcess
    return CompletedProcess(["git", "status", "--porcelain"], rc, stdout=stdout, stderr=stderr)


def _no_status_certificate(out):
    assert "working tree clean:" not in out
    assert "working tree status unchanged" not in out


# RED: each observation is independent of the implementation under test.
@pytest.mark.parametrize("stdout", ["", " M x\n"], ids=["empty", "dirty"])
def test_na1_initial_nonzero_stops_before_sandbox(tiny_main, stdout):
    rc, out, calls, statuses = tiny_main(status_results=[
        _observation(128, stdout, "fatal: planted initial\n"), _observation()],
        expect_initial_unavailable=True)
    assert rc == 2
    assert "UNMEASURED: initial Git status observation unavailable (exit 128)" in out
    assert "fatal: planted initial" in out
    assert "SCOREBOARD" not in out
    assert calls == [] and len(statuses) == 1
    assert tiny_main.mkdtemp_calls == [] and tiny_main.cleanups == []
    assert len(tiny_main.remaining_status) == 1
    _no_status_certificate(out)


@pytest.mark.parametrize("stdout", ["", " M x\n"], ids=["empty", "dirty"])
def test_na1_final_nonzero_identical_stdout(tiny_main, stdout):
    rc, out, calls, statuses = tiny_main(status_results=[
        _observation(stdout=stdout), _observation(128, stdout, "fatal: planted final\n")])
    assert rc == 2
    assert len(statuses) == 2 and [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "UNMEASURED: final Git status observation unavailable (exit 128)" in out
    assert "fatal: planted final" in out
    assert "SCOREBOARD" in out and "INTEGRITY ERRORS:" not in out
    _no_status_certificate(out)


@pytest.mark.parametrize("before,after", [("", " M x\n"), (" M x\n", "")],
                         ids=["clean-dirty", "dirty-clean"])
def test_na1_final_nonzero_differing_stdout(tiny_main, before, after):
    rc, out, calls, statuses = tiny_main(status_results=[
        _observation(stdout=before), _observation(128, after)])
    assert rc == 2
    assert len(statuses) == 2 and [n for n, _, _ in calls] == [1, 2, 3, 4]
    assert "UNMEASURED: final Git status observation unavailable (exit 128)" in out
    assert "SCOREBOARD" in out and "WORKING TREE CHANGED" not in out
    _no_status_certificate(out)


@pytest.mark.parametrize("phase", ["initial", "final"])
@pytest.mark.parametrize("exc_type", [FileNotFoundError, OSError],
                         ids=["FileNotFoundError", "OSError"])
def test_na1_launch_error_unavailable(tiny_main, phase, exc_type):
    error = exc_type("planted launch")
    queue = [error] if phase == "initial" else [_observation(), error]
    rc, out, calls, statuses = tiny_main(status_results=queue,
                                       expect_initial_unavailable=phase == "initial")
    assert rc == 2
    assert f"UNMEASURED: {phase} Git status observation unavailable ({exc_type.__name__}: planted launch)" in out
    assert len(statuses) == (1 if phase == "initial" else 2)
    assert statuses[-1][2] is error
    assert ("SCOREBOARD" in out) == (phase == "final")
    assert [n for n, _, _ in calls] == ([] if phase == "initial" else [1, 2, 3, 4])
    _no_status_certificate(out)


def test_na1_final_unavailable_preserves_integrity_report(tiny_main):
    rc, out, calls, statuses = tiny_main(4, status_results=[_observation(), _observation(128)])
    assert tiny_main.guard_returns[-1] == (4, 0, "TINY OK\n" + TB)
    assert rc == 2
    assert len(statuses) == 2
    assert "UNMEASURED: final Git status observation unavailable (exit 128)" in out
    assert "SCOREBOARD" in out and "INTEGRITY ERRORS:" in out
    assert "final sweep: tiny not green on pristine sandbox" in out
    _no_status_certificate(out)


@pytest.mark.parametrize("stdout", ["", " M x\n"], ids=["empty", "dirty"])
def test_na1_equal_status_message(tiny_main, stdout):
    rc, out, _, statuses = tiny_main(status_results=[
        _observation(stdout=stdout), _observation(stdout=stdout)])
    assert rc == 0 and len(statuses) == 2
    assert "working tree status unchanged (both git status calls succeeded)" in out
    assert "working tree clean:" not in out


@pytest.mark.parametrize("results, status, shown", [
    pytest.param([OSError("no git at ##VsO[x] ##[y]")], 2, "initial Git status observation unavailable (OSError: no git at %s)\n", id="first call"),
    pytest.param([_observation(128, "", "fatal: no git at ##VsO[x] ##[y]\n")], 2, "(exit 128)\nfatal: no git at %s\n", id="first status"),
    pytest.param([_observation(), OSError("no git at ##VsO[x] ##[y]")], 2,
                 "final Git status observation unavailable (OSError: no git at %s)\n", id="last call"),
    pytest.param([_observation(), _observation(128, "", "fatal: no git at ##VsO[x] ##[y]\n")], 2,
                 "(exit 128)\nfatal: no git at %s\n", id="last status"),
    pytest.param([_observation(), _observation(stdout="?? ##VsO[x] ##[y]\n")], 3, "must never happen:\n?? %s\n", id="changed tree"),
])
def test_what_git_says_is_no_ci_command(tiny_main, results, status, shown):
    """git names files and folders, and a CI log reads `##[...]` and `##vso[...]` as commands."""
    rc, out, _, _ = tiny_main(status_results=results, expect_initial_unavailable=len(results) == 1)
    assert rc == status
    assert shown % "##VsO\\x5bx] ##\\x5by]" in out and not re.search(r"(?i)##(vso)?\[", out), out


# Controls: these behaviors are already green on the original source.
@pytest.mark.parametrize("mutant_result,want", [((1, "FAIL"), 0), ((0, "TINY OK"), 1)],
                         ids=["killed", "survived"])
def test_na1_equal_success_preserves_verdict(tiny_main, mutant_result, want):
    rc, out, _, statuses = tiny_main(mutant_result=mutant_result)
    assert rc == want
    assert len(statuses) == 2 and statuses[0] == statuses[1]
    assert "SCOREBOARD" in out


@pytest.mark.parametrize("inject", [None, 4], ids=["clean-controls", "final-control-fault"])
def test_na1_changed_status_preserves_precedence(tiny_main, inject):
    rc, out, _, statuses = tiny_main(inject, status_results=[
        _observation(), _observation(stdout=" M x\n")])
    assert rc == 3 and len(statuses) == 2
    assert "WORKING TREE CHANGED" in out
    assert "SCOREBOARD" not in out and ("INTEGRITY ERRORS:" in out) == (inject == 4)
    if inject == 4:
        assert "final sweep: tiny not green on pristine sandbox" in out
        assert tiny_main.guard_returns[-1] == (4, 0, "TINY OK\n" + TB)
    _no_status_certificate(out)


@pytest.mark.parametrize("mode", ["verify-stub", "verify-real", "unknown-only"])
def test_na1_early_option_paths_do_not_observe_status(tiny_main, monkeypatch, capsys, mode):
    def forbidden(*args, **kwargs):
        pytest.fail("early option reached status or sandbox creation")
    monkeypatch.setattr(m, "sh", forbidden)
    monkeypatch.setattr(m.tempfile, "mkdtemp", forbidden)
    verified = []
    if mode == "verify-stub":
        def verify():
            verified.append(True)
            return 7
        monkeypatch.setattr(m, "verify_anchors", verify)
    argv = ["--only", "UNKNOWN"] if mode == "unknown-only" else ["--verify-anchors"]
    monkeypatch.setattr(sys, "argv", ["mutation_harness.py", *argv])
    assert not (tiny_main.source / ".git").exists()
    assert m.main() == {"verify-stub": 7, "verify-real": 0, "unknown-only": 2}[mode]
    out = capsys.readouterr().out
    if mode == "verify-stub":
        assert verified == [True]
    elif mode == "verify-real":
        assert "all anchors bind exactly once" in out
    else:
        assert "unknown mutation IDs" in out
    assert tiny_main.statuses == tiny_main.mkdtemp_calls == tiny_main.cleanups == []


# --- a guard whose output is not UTF-8 ----------------------------------------------------------------------

# The harness itself over a small tree of one guard: the program, its runs of the guard and its report are the real ones.
SMALL = """import sys
sys.path.insert(0, %r)
import mutation_harness as m
m.REPO, m.FILES, m.GUARDS = sys.argv[1], ["tiny.py"], {"tiny": ("tiny.py", "TINY OK")}
m.MUTATIONS = [m.M("T%%d" %% n, "tiny", "tiny.py", "value %%s" %% new, "the value", "value = 1\\n", "value = %%s\\n" %% new)
               for n, new in enumerate(sys.argv[2:], 1)]
sys.argv = ["mutation_harness.py"]
sys.exit(m.main())
""" % str(Path(m.__file__).parent)
TINY = """import os
value = 1
if value == 1:
    os.write(1, b"TINY OK\\n")
elif value == 2:
    os.write(1, b"  FAIL  test_x: 2\\n")
    raise SystemExit(1)
elif value != 5:
    os.write(1, b"TINY OK\\n" if value < 6 else b"  FAIL  test_x: 7\\n")
    os.write(2 - value % 2, b"caf\\xe9 quagga\\n")
    raise SystemExit(value > 6)
"""


def _small(tmp_path, *values, guard=TINY):
    import os
    import subprocess
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "tiny.py").write_text(guard, encoding="utf-8")
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    p = subprocess.run([sys.executable, "-B", "-c", SMALL, str(tree), *map(str, values)], capture_output=True, timeout=120,
                       env={**os.environ, "PYTHONIOENCODING": "utf-8", "TMPDIR": str(tmp_path)})
    return p.returncode, p.stdout.decode("utf-8"), p.stderr.decode("utf-8")


@pytest.mark.parametrize("value, stream", [(3, "stdout"), (4, "stderr"), (7, "stdout"), (8, "stderr")])
def test_a_mutant_whose_guard_prints_no_utf8_is_an_error_and_the_run_goes_on(tmp_path, value, stream):
    """3 and 4 end with 0 and the guard's own pass line, 7 and 8 with 1 and a failed check. The run ended in a
    traceback there, and what was judged before was lost."""
    rc, out, err = _small(tmp_path, 2, value, 2)
    assert (rc, err) == (1, ""), out + err
    assert "SCOREBOARD  3 mutations \u00b7 2 KILLED \u00b7 0 SURVIVED \u00b7 1 abstained/anomaly/error" in out, out
    place = 3 if stream == "stderr" else 11 if value == 3 else 21
    assert ("ERROR  T2  [tiny]  value %d  \u2014 guard printed bytes that are not UTF-8: %s, byte offset %d\n"
            % (value, stream, place)) in out, out
    assert "INTEGRITY ERRORS" not in out and "quagga" not in out, out


def test_control_a_run_whose_guard_prints_utf8(tmp_path):
    rc, out, err = _small(tmp_path, 2, 5, 2)
    assert (rc, err) == (1, "") and "SCOREBOARD  3 mutations \u00b7 2 KILLED \u00b7 0 SURVIVED \u00b7 1 abst" in out, out + err
    assert "ANOMALY  T2 " in out, out


def test_a_control_run_whose_guard_prints_no_utf8_is_not_green(tmp_path):
    guard = TINY.replace('b"TINY OK\\n")\nelif value == 2', 'b"TINY OK \\xff\\n")\nelif value == 2')
    assert guard != TINY
    rc, out, err = _small(tmp_path, 2, guard=guard)
    assert (rc, err) == (2, "") and "  FAIL  tiny (rc=0)\n" in out and "BASELINE FAILED" in out, out + err
    assert "<guard printed bytes that are not UTF-8: stdout, byte offset 8>" in out, out


# --- what a mutation says it shows ----------------------------------------------------------------------------

@pytest.mark.parametrize("mid", ["PF1", "PF3", "PF4", "PF5", "PF6", "PF7"])
def test_the_claim_of_a_prefilter_mutation_quotes_the_check_that_must_catch_it(mid):
    """PF3 said that no fixture sits at the boundary, long after one was made. PF2 quotes a docstring."""
    mutation = next(x for x in m.MUTATIONS if x["id"] == mid)
    quoted = re.match("'([^']+)'", mutation["claims"])
    assert quoted and mutation["expect"].startswith(quoted[1]), mutation["claims"]
    assert "no fixture" not in mutation["claims"].lower()


def test_the_boundary_check_of_pf3_measures_its_threshold_as_the_claim_says(tmp_path):
    """The distance is that of two frames, the same under any default."""
    numpy, image = pytest.importorskip("numpy"), pytest.importorskip("PIL.Image")
    noise = numpy.random.default_rng(1)
    for n in range(6):
        path = tmp_path / ("video/%d/vision/keeps/%d.jpg" % (n % 2, n))
        path.parent.mkdir(parents=True, exist_ok=True)
        image.fromarray(noise.integers(0, 255, size=(8, 9)).astype("uint8")).resize((360, 320), image.NEAREST).save(path)
    mutation = next(x for x in m.MUTATIONS if x["id"] == "PF3")
    at = set()
    for default in ("5", "6", "11"):               # below 4 and above 16 the drift fixture is none, and the script ends with 1
        env = {**os.environ, "VI_PHASH_DIST": default, "VISION_CORPUS_GLOB": str(tmp_path / "video/*/vision/keeps/*.jpg")}
        done = subprocess.run([sys.executable, "-B", str(Path(m.__file__).with_name("test_perceptual_prefilter.py"))], env=env,
                              cwd=tmp_path, capture_output=True, text=True, timeout=120)
        said = re.findall("OK   %s \u2014 kept=1 at (dist=[1-9].*)" % re.escape(mutation["expect"]), done.stdout)
        assert (done.returncode, len(said)) == (0, 1), done.stdout + done.stderr
        at.update(said)
    assert len(at) == 1, at
    assert "two frames of the drift fixture, with their measured distance as the threshold, whatever the default is" in mutation["claims"]
