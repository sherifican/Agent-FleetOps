"""An audit names the frames it could not check, and never replaces one that checked more."""
import io
import json
from unittest.mock import Mock

import pytest
import vision_ingest as vi

GOOD = '{"correct": true, "keep": true, "companion_score": 9, "missed": "", "note": "fine"}'


@pytest.fixture
def video(tmp_path):
    work = tmp_path / "video/vision/_temp"
    work.mkdir(parents=True)
    rows = [dict(idx=i, ts=i, tc=f"00:0{i}", frame=f"f{i}.jpg", src="scene", on_screen=f"text {i}", verbatim="",
                 keep=True, companion_score=7, keep_reason="") for i in (1, 2, 3)]
    for row in rows:
        (work / row["frame"]).write_bytes(b"picture")
    (work / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return tmp_path / "video"


def audit(video, monkeypatch, *answers):
    """Answers are reply texts, ("length", text) for a cut-off reply, or an exception."""
    def reply(answer):
        if isinstance(answer, Exception):
            return answer
        end, text = answer if isinstance(answer, tuple) else ("stop", answer)
        return io.BytesIO(json.dumps({"done_reason": end, "message": {"content": text}}).encode())
    call = Mock(side_effect=[reply(a) for a in answers])
    monkeypatch.setattr(vi.urllib.request, "urlopen", call)
    status = vi.audit(video)
    assert call.call_count == len(answers)
    return status


def rows(video):
    return [json.loads(line) for line in (video / "vision/_temp/records_audited.jsonl").read_text().splitlines()]


def test_control_a_full_audit(video, monkeypatch, capsys):
    assert audit(video, monkeypatch, GOOD, GOOD, GOOD) in (None, 0)
    out = capsys.readouterr().out
    assert "audit: 3 frames re-checked" in out and "UNMEASURED" not in out
    assert vi._load_records(video)[0]["audit"]["correct"] is True
    assert capsys.readouterr().err == ""


def test_a_missing_picture_is_named_and_counted(video, monkeypatch, capsys):
    (video / "vision/_temp/f2.jpg").unlink()
    assert audit(video, monkeypatch, GOOD, GOOD) == 2
    out = capsys.readouterr().out
    assert "[00:02] UNMEASURED" in out and "picture missing" in out
    assert "audit: 2 frames re-checked" in out
    assert "audit: 1 of 3 frames UNMEASURED (1 picture missing, 0 call or reply failed, 0 token limit)" in out
    assert "audit" not in rows(video)[1]


@pytest.mark.parametrize("bad", [
    "I cannot read this picture.", "", "[]", '{"keep": false, "companion_score": 0}', '{"correct": null, "keep": false}',
    '{"correct": "yes", "keep": false}', '{"correct": 1, "keep": false}', '{"verbatim": "cut off here, "keep": fal',
    '{"correct": true, "keep": false, "missed": ["a", "b"]}', '{"correct": false, "keep": false, "note": {"a": 1}}',
    ValueError("broken reply")])
def test_a_reply_without_a_verdict_is_no_second_opinion(video, monkeypatch, capsys, bad):
    assert audit(video, monkeypatch, GOOD, bad, GOOD) == 2
    out = capsys.readouterr().out
    line = next(x for x in out.splitlines() if "[00:02]" in x)
    assert "UNMEASURED" in line and " ok " not in line
    assert "audit: 2 frames re-checked" in out and "0 disagreements" in out and "0 corrected" in out
    assert "audit: 1 of 3 frames UNMEASURED (0 picture missing, 1 call or reply failed, 0 token limit)" in out
    row = rows(video)[1]
    assert row["audit"]["correct"] is None and row["audit_vetoed"] is False
    assert (row["keep"], row["companion_score"], row["verbatim"]) == (True, 7, ""), "the first model's answer stays"


def test_every_kind_is_counted_apart(video, monkeypatch, capsys):
    (video / "vision/_temp/f1.jpg").unlink()
    assert audit(video, monkeypatch, "no", ("length", "{")) == 2
    assert "audit: 3 of 3 frames UNMEASURED (1 picture missing, 1 call or reply failed, 1 token limit)" in capsys.readouterr().out
    assert [bool(r.get("truncated")) for r in rows(video)] == [False, False, True]


@pytest.mark.parametrize("gap", ["picture", "reply", "token limit"])
def test_a_poorer_audit_does_not_replace_a_fuller_one(video, monkeypatch, capsys, gap):
    audit(video, monkeypatch, GOOD, GOOD, GOOD)
    path = video / "vision/_temp/records_audited.jsonl"
    before = path.read_bytes()
    capsys.readouterr()
    answers = [GOOD, GOOD, {"picture": GOOD, "reply": "no", "token limit": ("length", "{")}[gap]]
    if gap == "picture":
        (video / "vision/_temp/f3.jpg").unlink()
        answers.pop()
    with pytest.raises(SystemExit) as stop:
        audit(video, monkeypatch, *answers)
    assert stop.value.code == 2 and path.read_bytes() == before
    err = capsys.readouterr().err
    assert "records_audited.jsonl" in err and "checked more frames" in err
    assert not list(path.parent.glob("*.part"))


def test_the_older_audit_goes_when_the_new_one_is_as_good(video, monkeypatch):
    audit(video, monkeypatch, GOOD, "no", GOOD)
    assert audit(video, monkeypatch, "no", GOOD, GOOD) == 2
    assert [r["audit"]["correct"] for r in rows(video)] == [None, True, True]
    assert audit(video, monkeypatch, GOOD, GOOD, GOOD) in (None, 0)


@pytest.mark.parametrize("older", ["of other records", "damaged", "edited"])
def test_only_an_intact_audit_of_these_records_is_protected(video, monkeypatch, older):
    audit(video, monkeypatch, GOOD, GOOD, GOOD)
    work = video / "vision/_temp"
    path = work / "records_audited.jsonl"
    if older == "of other records":
        (work / "records.jsonl").write_text((work / "records.jsonl").read_text().replace("text 1", "other text"))
    else:
        path.write_text("{" if older == "damaged" else path.read_text().replace("text 1", "other text"))
    assert audit(video, monkeypatch, GOOD, "no", GOOD) == 2
    assert [r["audit"]["correct"] for r in rows(video)] == [True, None, True]


def test_a_fuller_audit_that_ends_meanwhile_is_protected(video, monkeypatch, capsys):
    original, begun = vi._ollama_audit_call, []

    def overlapping(path, row):
        if not begun:
            begun.append(1)
            with monkeypatch.context() as patch:
                patch.setattr(vi, "_ollama_audit_call", original)
                audit(video, patch, GOOD, GOOD, GOOD)
        return "no"

    monkeypatch.setattr(vi, "_ollama_audit_call", overlapping)
    with pytest.raises(SystemExit) as stop:
        vi.audit(video)
    assert stop.value.code == 2 and [r["audit"]["correct"] for r in rows(video)] == [True] * 3


@pytest.mark.parametrize("stage", ["gc", "assemble"])
def test_the_readers_say_that_the_audit_has_gaps(video, monkeypatch, capsys, stage):
    (video / "source").mkdir()
    (video / "source/transcript_clean.txt").write_text("transcript")
    audit(video, monkeypatch, GOOD, "no", GOOD)
    capsys.readouterr()
    getattr(vi, stage)(video)
    err = capsys.readouterr().err
    assert err.count("\n") == 1 and "1 of 3 frames" in err and "no second opinion" in err


def test_an_empty_video(video, monkeypatch, capsys):
    (video / "vision/_temp/records.jsonl").write_text("")
    assert audit(video, monkeypatch) in (None, 0)
    assert "UNMEASURED" not in capsys.readouterr().out
