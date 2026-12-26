"""`fleet tail` shows the end of an output, and a file that cannot be read hides neither its reason nor the other files."""
import json
import os
from types import SimpleNamespace

import pytest

from fleet_tui.fleet_cli import __main__ as cli, postmortem
from fleet_tui.sources import dispatch


@pytest.fixture
def job(tmp_path, monkeypatch):
    """A finished dispatch: job.brief, job.out, job.log."""
    monkeypatch.setattr(dispatch, "DISPATCH_DIR", str(tmp_path))
    for end, text in ((".meta", "{}"), (".brief", "count the files"), (".out", "".join(f"line {n}\n" for n in range(1, 8))),
                      (".log", "what the wrapper said\n"), (".done", ""), (".rc", "0")):
        (tmp_path / ("job" + end)).write_text(text)
    return tmp_path


def spoil(path, how):
    path.unlink()
    if how == "pipe":
        os.mkfifo(path)
        return "Not a regular file"
    path.touch(mode=0)
    if os.access(path, os.R_OK):
        pytest.skip("this account may read a file without permission bits")
    return "Permission denied"


def rename(folder, name):
    for path in list(folder.iterdir()):
        path.rename(folder / path.name.replace("job", name))


def tail(n=3, as_json=False, name="job"):
    cli.fleet_tail(SimpleNamespace(id=name, n=n, json=as_json))


def test_tail_prints_the_last_lines(job, capsys):
    tail()
    assert capsys.readouterr().out.splitlines()[1:] == ["line 5", "line 6", "line 7"]


def test_tail_prints_the_log_if_there_is_no_output(job, capsys):
    (job / "job.out").write_text("")
    tail()
    assert capsys.readouterr().out.splitlines()[1:] == ["what the wrapper said"]


def test_tail_as_json_holds_the_last_lines(job, capsys):
    tail(2, as_json=True)
    assert json.loads(capsys.readouterr().out) == {"id": "job", "running": False, "outcome": "ok", "rc": 0, "tail": ["line 6", "line 7"]}


def test_tail_of_no_lines_is_empty(job, capsys):
    tail(0, as_json=True)
    assert json.loads(capsys.readouterr().out)["tail"] == []


@pytest.mark.parametrize("as_json", [False, True])
@pytest.mark.parametrize("how", ["pipe", "no permission"])
def test_tail_says_that_an_output_cannot_be_read(job, capsys, how, as_json):
    why = spoil(job / "job.out", how)
    with pytest.raises(SystemExit) as stopped:
        tail(as_json=as_json)
    out, err = capsys.readouterr()
    assert stopped.value.code == 2 and f"job.out could not be read: {why}" in err and not out


def test_tail_of_an_unknown_dispatch_is_an_error(job, capsys):
    with pytest.raises(SystemExit) as stopped:
        tail(name="other")
    assert stopped.value.code == 2 and "No output found" in capsys.readouterr().err


@pytest.mark.parametrize("blank", ["", " \n"])
def test_tail_of_a_dispatch_without_output_yet_still_gives_its_status(job, capsys, blank):
    for end in (".done", ".rc", ".log"):
        (job / ("job" + end)).unlink()
    (job / "job.out").write_text(blank)
    tail(as_json=True)
    assert json.loads(capsys.readouterr().out) == {"id": "job", "running": True, "outcome": "running", "rc": None, "tail": []}
    tail()
    assert capsys.readouterr().out.splitlines()[1:] == ["(no output yet)"]


@pytest.mark.parametrize("log", ["", "\n"])
def test_an_output_of_blanks_only_is_no_output(job, log):
    (job / "job.out").write_text(" \n")
    (job / "job.log").write_text(log)
    assert dispatch.full_output("job")["text"] == "(no output yet)"


def test_control_a_readable_dispatch_is_not_unread(job):
    found = dispatch.full_output("job")
    assert (found["unread"], found["brief"], found["text"].splitlines()[-1]) == (False, "count the files", "line 7")


@pytest.mark.parametrize("how", ["pipe", "no permission"])
def test_an_output_that_cannot_be_read_costs_neither_brief_nor_status(job, how):
    why = spoil(job / "job.out", how)
    found = dispatch.full_output("job")
    assert found == {"text": f"job.out could not be read: {why}", "unread": True, "found": True, "running": False, "brief": "count the files",
                     "partial": False, "outcome": "ok", "rc": 0}


def test_a_dispatch_with_an_unread_output_can_still_be_running(job):
    (job / "job.done").unlink()
    (job / "job.rc").unlink()
    why = spoil(job / "job.out", "no permission")
    assert dispatch.full_output("job") == {"text": f"job.out could not be read: {why}", "unread": True, "found": True, "running": True,
                                           "brief": "count the files", "partial": False, "outcome": "running", "rc": None}


@pytest.mark.parametrize("how", ["pipe", "no permission"])
def test_a_brief_that_cannot_be_read_does_not_cost_the_output(job, how):
    why = spoil(job / "job.brief", how)
    found = dispatch.full_output("job")
    assert (found["brief"], found["unread"], found["text"].splitlines()[-1]) == (f"job.brief could not be read: {why}", False, "line 7")


@pytest.mark.parametrize("how", ["pipe", "no permission"])
def test_postmortem_does_not_take_an_unread_output_for_the_fault_of_the_job(job, how):
    rename(job, "auth-review")   # "auth" in a text stands for a failed sign-in
    why = spoil(job / "auth-review.out", how)
    found = postmortem.postmortem("auth-review")
    assert found["brief_snippet"] == "count the files" and found["output_tail"] == f"auth-review.out could not be read: {why}"
    assert found["classification"]["class"] == "unknown" and found["classification"]["reason"] == found["output_tail"]


def test_control_postmortem_still_names_a_known_fault(job):
    (job / "job.out").write_text("401 Unauthorized\n")
    assert postmortem.postmortem("job")["classification"]["class"] == "hermes_auth"


async def shown(name):
    """The text of the window that shows one output."""
    app_module = pytest.importorskip("fleet_tui.app")
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await app.push_screen(app_module.DispatchOutputModal(name, "a job"))
        await pilot.pause()
        return str(app.screen.query_one("#dispout").render()).strip()


async def test_the_window_does_not_take_an_unread_output_for_the_fault_of_the_job(job):
    rename(job, "auth-review")
    why = spoil(job / "auth-review.out", "no permission")
    assert await shown("auth-review") == f"auth-review.out could not be read: {why}"


async def test_control_the_window_still_names_a_known_fault(job):
    (job / "job.out").write_text("401 Unauthorized\n")
    assert "hermes_auth" in await shown("job")
