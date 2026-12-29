"""fleet summarize: the sidecars of an output longer than what the model gets say so. No model is asked."""
import io
import json

import pytest

from fleet_tui.fleet_cli import summarize

REPLY = {"summary_md": "all done", "status": "ok", "needs_owner": False, "needs_feedback": False,
         "artifacts": ["/x/a.md"], "suggested_next": "ship it"}


@pytest.fixture
def run(tmp_path, monkeypatch):
    """run(text, reply) -> the result, the summary, the actions and the prompt."""
    def go(text, reply=REPLY, **end):
        sent = []

        def answer(request, timeout):
            sent.append(json.loads(request.data)["messages"][0]["content"])
            content = reply if isinstance(reply, str) else json.dumps(reply)
            return io.BytesIO(json.dumps({"message": {"content": content}, **end}).encode())
        monkeypatch.setattr(summarize, "DISPATCH_DIR", str(tmp_path))
        monkeypatch.setattr(summarize.urllib.request, "urlopen", answer)
        (tmp_path / "d.out").write_text(text)
        result = summarize.summarize_dispatch("d")
        return result, (tmp_path / "d.summary.md").read_text(), json.loads((tmp_path / "d.actions.json").read_text()), sent[0]
    return go


def _text(length):
    return ("word " * length)[:length - 1] + "."


def test_a_cut_output_says_how_much_was_read_and_claims_nothing_about_the_rest(run, tmp_path):
    """The end was dropped, and the summary read as if it covered everything."""
    result, summary, actions, prompt = run(_text(40_000) + "\nFAILED at the end")
    assert "FAILED at the end" not in prompt and prompt.endswith(_text(40_000)[:16_000])
    out = tmp_path / "d.out"
    assert summary == (f"**Only the first 16,000 of 40,018 characters were read.** The rest of {out} is not covered here.\n\nall done")
    assert actions == {"status": "partial", "needs_owner": None, "needs_feedback": None, "artifacts": ["/x/a.md"],
                       "suggested_next": f"read the rest of {out}", "chars_read": 16_000, "chars_total": 40_018}
    assert result == {"ok": True, "summary_path": str(tmp_path / "d.summary.md"), "actions_path": str(tmp_path / "d.actions.json"),
                      "status": "partial", "chars_read": 16_000, "chars_total": 40_018}


def test_what_was_found_in_the_part_that_was_read_stays(run):
    result, _, actions, _ = run(_text(16_001), {**REPLY, "status": "blocked", "needs_owner": True, "needs_feedback": True})
    assert (actions["status"], actions["needs_owner"], actions["needs_feedback"]) == ("blocked", True, True)
    assert (result["status"], result["chars_total"]) == ("blocked", 16_001)


def test_a_reply_that_is_no_json_is_marked_as_a_part_too(run):
    result, summary, actions, _ = run(_text(20_000), "I could not say.")
    assert summary.startswith("**Only the first 16,000 of 20,000 ") and summary.endswith("\n\nI could not say.")
    assert actions["status"] == result["status"] == "partial" and actions["chars_total"] == 20_000


@pytest.mark.parametrize("text", [_text(2_000), _text(16_000), _text(16_000) + "\n \n"], ids=["short", "just-fits", "only-blanks-after"])
def test_control_an_output_that_was_read_whole_gets_the_reply_as_it_is(run, tmp_path, text):
    result, summary, actions, _ = run(text)
    assert summary == "all done" and actions == {key: value for key, value in REPLY.items() if key != "summary_md"}
    assert result == {"ok": True, "summary_path": str(tmp_path / "d.summary.md"), "actions_path": str(tmp_path / "d.actions.json"), "status": "ok"}


@pytest.mark.parametrize("value", ["false", "true", [False], 1, 0, "", {}], ids=repr)
def test_a_need_that_is_not_true_is_not_known(run, value):
    """A text or a list came through as it was, though only true and null are promised."""
    _, _, actions, _ = run(_text(20_000), {**REPLY, "needs_owner": value, "needs_feedback": value})
    assert actions["needs_owner"] is None and actions["needs_feedback"] is None


@pytest.mark.parametrize("owner,feedback", [(True, False), (False, True)])
def test_each_need_of_a_part_answers_for_itself(run, owner, feedback):
    _, _, actions, _ = run(_text(20_000), {**REPLY, "needs_owner": owner, "needs_feedback": feedback})
    assert (actions["needs_owner"], actions["needs_feedback"]) == (owner or None, feedback or None)


@pytest.fixture
def refused(run, tmp_path):
    """refused(reason, reply) : nothing is written, and an earlier summary stays."""
    def go(reason, *args, **end):
        for name in ("d.summary.md", "d.actions.json"):
            (tmp_path / name).write_text('"earlier"')
        result, summary, actions, _ = run(_text(2_000), *args, **end)
        assert result == {"ok": False, "reason": reason}
        assert (summary, actions) == ('"earlier"', "earlier")
    return go


@pytest.mark.parametrize("reply", ["", " \n", {**REPLY, "summary_md": ""}, {**REPLY, "summary_md": " \n"}, {**REPLY, "summary_md": None},
                                   {**REPLY, "summary_md": ["all done"]}, {**REPLY, "summary_md": 0},
                                   {}, {"status": "ok"}, '```json\n{"status": "ok"}\n```', "[1]", "null", "0"], ids=repr)
def test_a_reply_without_a_summary_is_no_summary(refused, reply):
    """It was written as a finished one: empty, as a file cut to nothing, or as the JSON itself."""
    refused("the model gave no summary", reply)


@pytest.mark.parametrize("reply,end", [("", {}), ("{}", {}), ("all do", {"done_reason": "length"})])
def test_without_a_summary_no_file_appears(run, tmp_path, reply, end):
    with pytest.raises(FileNotFoundError):   # `run` reads them
        run(_text(2_000), reply, **end)
    assert [path.name for path in tmp_path.iterdir()] == ["d.out"]


@pytest.mark.parametrize("reply", [REPLY, '{"summary_md": "all do'], ids=["whole", "cut"])
def test_a_reply_that_was_cut_is_no_summary(refused, reply):
    refused("the model's answer was cut at its token limit", reply, done_reason="length")


def test_control_a_reply_that_came_to_its_end(run):
    result, summary, _, _ = run(_text(2_000), done_reason="stop")
    assert result["ok"] is True and summary == "all done"


@pytest.mark.parametrize("reply", ["I could not say.", {"summary_md": "all done"}, "{not json}"], ids=repr)
def test_a_need_that_the_model_did_not_name_is_not_known(run, reply):
    """`needs_owner` was false without an answer to it."""
    result, _, actions, _ = run(_text(2_000), reply)
    assert result["status"] == actions["status"] == "partial"
    assert actions["needs_owner"] is None and actions["needs_feedback"] is None


FEW = "x" * 20_000 + " y"   # more characters than the model gets, and two words


@pytest.mark.parametrize("text,result,lines", [
    (FEW, {"chars_read": 0, "chars_total": 20_002}, ["skipped: short output (base=d)", "  none of the 20,002 characters were read"]),
    ("a b", {}, ["skipped: short output (base=d)"]), (FEW[:16_000] + "\n \n", {}, ["skipped: short output (base=d)"])],
    ids=["long", "short", "only-blanks-after"])
def test_a_long_output_that_is_skipped_says_how_much_was_read(tmp_path, monkeypatch, capsys, text, result, lines):
    """It was called short, and nothing said that it is long and was not read. The other two are controls."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import __main__ as cli
    monkeypatch.setattr(summarize, "DISPATCH_DIR", str(tmp_path))
    monkeypatch.setattr(summarize.urllib.request, "urlopen", lambda *args, **kw: pytest.fail("a model was asked"))
    (tmp_path / "d.out").write_text(text)
    cli.fleet_summarize(SimpleNamespace(id="d", json=False))
    assert capsys.readouterr().out.splitlines() == lines
    cli.fleet_summarize(SimpleNamespace(id="d", json=True))
    assert json.loads(capsys.readouterr().out) == {"ok": True, "skipped": "short output", "summary_path": None, **result}


@pytest.mark.parametrize("text,lines", [
    (_text(25_000), ["summarized d [partial]", "  only the first 16,000 of 25,000 characters were read"]),
    (_text(2_000), ["summarized d [ok]"])], ids=["cut", "control-whole"])
def test_the_command_says_how_much_of_a_long_output_was_read(run, tmp_path, capsys, text, lines):
    """It printed [partial] and not how much that was."""
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import __main__ as cli
    run(text)   # sets the directory and the answer of the model
    cli.fleet_summarize(SimpleNamespace(id="d", json=False))
    assert capsys.readouterr().out.splitlines() == [
        *lines, f"  summary → {tmp_path / 'd.summary.md'}", f"  actions → {tmp_path / 'd.actions.json'}"]
