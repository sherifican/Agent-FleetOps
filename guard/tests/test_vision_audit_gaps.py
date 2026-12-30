"""An audit names the frames it could not check, and never replaces one that checked more."""
import errno
import io
import json
from unittest.mock import Mock

import pytest
import vision_ingest as vi

GOOD = '{"correct": true, "keep": true, "companion_score": 9, "missed": "", "note": "fine"}'
WRONG = '{"correct": false, "keep": false, "companion_score": 0, "missed": "words only the auditor saw", "note": "wrong"}'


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


def test_a_no_is_a_second_opinion(video, monkeypatch, capsys):
    assert audit(video, monkeypatch, GOOD, WRONG, GOOD) in (None, 0)
    out = capsys.readouterr().out
    assert "audit: 3 frames re-checked" in out and "1 corrected" in out and "UNMEASURED" not in out
    row = rows(video)[1]
    assert (row["audit"]["correct"], row["audit_vetoed"], row["keep"]) == (False, True, False)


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


@pytest.mark.parametrize("correct", ["true", "false"])
@pytest.mark.parametrize("keep", ['"keep": "false", "companion_score": 0', '"keep": "true", "companion_score": 9', '"keep": 0',
                                  '"keep": null', '"companion_score": 9', '"keep": true', '"keep": true, "companion_score": "high"',
                                  '"keep": true, "companion_score": -1', '"keep": true, "companion_score": 11'])
def test_a_reply_without_a_usable_keep_decides_nothing(video, monkeypatch, capsys, correct, keep):
    """With "correct": false such a reply threw the picture out, and the frame counted as checked twice."""
    assert audit(video, monkeypatch, GOOD, '{"correct": %s, %s, "missed": "more words"}' % (correct, keep), GOOD) == 2
    out = capsys.readouterr().out
    assert "UNMEASURED" in next(x for x in out.splitlines() if "[00:02]" in x)
    assert "audit: 2 frames re-checked" in out and "0 disagreements" in out and "0 corrected" in out
    row = rows(video)[1]
    assert row["audit"]["correct"] is None and row["audit_vetoed"] is False and "undecided" not in row
    assert (row["keep"], row["companion_score"], row["verbatim"]) == (True, 7, ""), "the first model's answer stays"


def test_every_kind_is_counted_apart(video, monkeypatch, capsys):
    (video / "vision/_temp/f1.jpg").unlink()
    assert audit(video, monkeypatch, "no", ("length", "{")) == 2
    assert "audit: 3 of 3 frames UNMEASURED (1 picture missing, 1 call or reply failed, 1 token limit)" in capsys.readouterr().out
    assert [bool(r.get("truncated")) for r in rows(video)] == [False, False, True]


def test_a_picture_that_goes_during_the_call_is_a_missing_picture(video, monkeypatch, capsys):
    def goes(path, row):
        (video / "vision/_temp" / row["frame"]).unlink()
        return open(path, "rb").read()

    monkeypatch.setattr(vi, "_ollama_audit_call", goes)
    assert vi.audit(video) == 2
    assert "audit: 3 of 3 frames UNMEASURED (3 picture missing, 0 call or reply failed, 0 token limit)" in capsys.readouterr().out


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
    out, err = capsys.readouterr()
    assert "records_audited.jsonl" in err and "checked more frames" in err
    assert "audit: 1 of 3 frames UNMEASURED" in out and "re-checked" not in out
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
    """The other audit ends at the last moment: just before this one gets the lock to publish."""
    original, lock, begun = vi._ollama_audit_call, vi._record_lock, []

    def lock_after_the_other(tmp):
        begun.append(1)
        if len(begun) == 2:             # 1 = before the first call, 2 = to publish, more = the other audit's own
            with monkeypatch.context() as patch:
                patch.setattr(vi, "_ollama_audit_call", original)
                audit(video, patch, GOOD, GOOD, GOOD)
        return lock(tmp)

    monkeypatch.setattr(vi, "_ollama_audit_call", lambda path, row: "no")
    monkeypatch.setattr(vi, "_record_lock", lock_after_the_other)
    with pytest.raises(SystemExit) as stop:
        vi.audit(video)
    assert stop.value.code == 2 and [r["audit"]["correct"] for r in rows(video)] == [True] * 3
    assert "checked more frames" in capsys.readouterr().err


@pytest.mark.parametrize("last", ["no", GOOD])
def test_an_audit_that_cannot_be_read_to_its_end_goes_only_for_a_full_one(video, monkeypatch, capsys, last):
    audit(video, monkeypatch, GOOD, GOOD, GOOD)
    path, read = video / "vision/_temp/records_audited.jsonl", vi._read_rows
    before = path.read_bytes()

    def fails_later(name):
        if str(name) == str(path):
            raise OSError(errno.EIO, "Input/output error")
        return read(name)

    monkeypatch.setattr(vi, "_read_rows", fails_later)
    if last == GOOD:
        assert audit(video, monkeypatch, GOOD, GOOD, last) in (None, 0)
        return
    with pytest.raises(SystemExit) as stop:
        audit(video, monkeypatch, GOOD, GOOD, last)
    assert stop.value.code == 2 and path.read_bytes() == before
    err = capsys.readouterr().err
    assert "records_audited.jsonl" in err and "Input/output error" in err and "stays" in err
    assert not list(path.parent.glob("*.part"))


@pytest.mark.parametrize("stage", ["gc", "assemble"])
def test_the_readers_say_that_the_audit_has_gaps(video, monkeypatch, capsys, stage):
    (video / "source").mkdir()
    (video / "source/transcript_clean.txt").write_text("transcript")
    audit(video, monkeypatch, WRONG, "no", GOOD)
    capsys.readouterr()
    getattr(vi, stage)(video)
    err = capsys.readouterr().err
    if stage == "gc":
        assert [r["companion_score"] for r in json.loads((video / "vision/companions.json").read_text())] == [9]
    else:
        assert any("words only the auditor saw" in p.read_text() for p in (video / "vision").rglob("*") if p.is_file() and "_temp" not in str(p))
    assert err.count("\n") == 1 and "1 of 3 frames" in err and "no second opinion" in err


def test_an_empty_video(video, monkeypatch, capsys):
    (video / "vision/_temp/records.jsonl").write_text("")
    assert audit(video, monkeypatch) in (None, 0)
    assert "UNMEASURED" not in capsys.readouterr().out
