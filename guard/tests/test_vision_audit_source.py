"""Drive real record publication, selection and frame disposal with local replies."""
import fcntl
import io
import json
import os
import shutil

import pytest
import vision_ingest as vi
from vision_measure import replay_cascade


@pytest.fixture
def run(tmp_path, monkeypatch):
    root = tmp_path / "video"
    work = root / "vision/_temp"
    work.mkdir(parents=True)
    (root / "source").mkdir()
    (root / "source/transcript_clean.txt").write_text("transcript")
    (work / "f.jpg").write_bytes(b"picture")
    frame = dict(idx=1, ts=1, tc="00:01", frame="f.jpg", src="scene")
    (work / "manifest.json").write_text(json.dumps([frame]))
    calls = []

    def stage(name, end="stop", **answer):
        if name == "audit":                      # the prompt asks for a score too
            answer.setdefault("companion_score", 0)

        def reply(request, **kw):
            calls.append(json.loads(request.data)["messages"][0]["content"])
            message = {"message": {"content": json.dumps(answer)}}
            body = ({"choices": [dict(message, finish_reason=end)]} if name in ("gemma", "sample", "reprune")
                    else dict(message, done_reason=end))
            return io.BytesIO(json.dumps(body).encode())

        with monkeypatch.context() as patch:
            patch.setattr(vi.urllib.request, "urlopen", reply)
            if name == "sample":
                return vi.gemma(root, sample=1)
            return getattr(vi, name)(root)

    monkeypatch.setattr(vi.urllib.request, "urlopen", lambda *a, **kw: pytest.fail("unexpected call"))
    stage("gemma", on_screen="first", keep=True, companion_score=9)
    stage("audit", correct=False, keep=False, missed="old addition")
    return root, work, stage, calls


def repeat(stage, text="second"):
    stage("gemma", on_screen=text, keep=True, companion_score=9)


def warning(capsys):
    out, err = capsys.readouterr()
    lines = err.splitlines()
    assert len(lines) == 1 and "records_audited.jsonl" in lines[0] and "audit <root>" in lines[0]
    return out


@pytest.mark.parametrize("name", ["gc", "assemble", "crossmodal"])
@pytest.mark.parametrize("text", ["second", "first"])
def test_new_run_even_with_identical_answers(run, capsys, name, text):
    root, work, stage, calls = run
    audited = work / "records_audited.jsonl"
    earlier = audited.read_bytes()
    repeat(stage, text)
    capsys.readouterr()
    stage(name, verdict="clean")
    if name == "gc":
        assert next((root / "vision/keeps").glob("*.jpg"), None)
    elif name == "assemble":
        body = (root / "vision/synthesis_input.md").read_text()
        assert text in body and "old addition" not in body
    else:
        assert f"[00:01] {text}" in calls[-1] and "old addition" not in calls[-1]
    warning(capsys)
    assert audited.read_bytes() == earlier


@pytest.mark.parametrize("sample", [False, True])
def test_current_veto_and_sample_control(run, capsys, sample):
    root, work, stage, _ = run
    if sample:
        stage("sample", on_screen="sample")
        assert (work / "records_sample.jsonl").is_file()
    vi.assemble(root)
    assert "old addition" in (root / "vision/synthesis_input.md").read_text()
    vi.gc(root)
    assert not (work / "f.jpg").exists() and not list((root / "vision/keeps").iterdir())
    assert "deleted 1" in capsys.readouterr().out


def test_no_audit_control(run):
    root, work, stage, _ = run
    (work / "records_audited.jsonl").unlink()
    vi.gc(root)
    assert next((root / "vision/keeps").glob("*.jpg")).read_bytes() == b"picture"


def test_sample_cannot_revive_a_stale_audit(run, capsys):
    root, work, stage, _ = run
    repeat(stage)
    before = (work / "records.jsonl").read_bytes()
    stage("sample", on_screen="first")
    assert (work / "records.jsonl").read_bytes() == before
    assert vi._load_records(root)[0]["on_screen"] == "second"
    warning(capsys)


def test_published_cutoff_is_a_new_run(run, capsys):
    root, work, stage, _ = run
    assert stage("gemma", end="length", keep=False) == 2
    vi.gc(root)
    assert (work / "f.jpg").read_bytes() == b"picture"
    assert "1 not measured" in warning(capsys)


def test_late_invalid_row_stops_gc_before_first_delete(run):
    root, work, stage, _ = run
    stage("gemma", keep=False)
    raw = work / "records.jsonl"
    raw.write_bytes(raw.read_bytes() + b'{"idx": 2, "ts": 2}\n')
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2 and (work / "f.jpg").exists()


def answered(run, monkeypatch, raw):
    """gc after a run whose only answer was `raw`; the stored record."""
    root, work, _, _ = run
    (work / "records_audited.jsonl").unlink()
    monkeypatch.setattr(vi, "_gemma_call", lambda path: raw)
    vi.gemma(root)
    record = json.loads((work / "records.jsonl").read_text())
    vi.gc(root)
    return record, (work / "f.jpg").exists(), bool(list((root / "vision/keeps").glob("*.jpg")))


@pytest.mark.parametrize("score", ["-1", "11", "-0.5", "10.5", '"11"', "Infinity", "1e999", "NaN", "-1e-999", "10.0000000000000001", '"-1e-999"', '"10.0000000000000001"', '"nan"', "[0, [7], 0]", "true",
                                   pytest.param("1" + "0" * 400, id="too large for a float")])
def test_a_score_outside_0_to_10_is_no_score(run, monkeypatch, score):
    """-1 with "keep": true was deleted as a low score, and 11 was saved as a top one."""
    record, waits, saved = answered(run, monkeypatch, '{"on_screen":"a chart","keep":true,"keep_reason":"a slide","companion_score":%s}' % score)
    assert (record["keep"], record["companion_score"], record["undecided"], record["keep_reason"]) == (True, 0, True, "a slide")
    assert waits and not saved


@pytest.mark.parametrize("score", ["11", '"high","companion_score":9', '9,"companion_score":3', '"high","other":{"companion_score":9}',
                                   '9,"other":{"companion_score":9}', '9,"other":[{"companion_score":9}]', '7.2,"companion_score":7.9',
                                   '9,"companion\\u005fscore":3', "true", "9e", '"9',
                                   "0.", "00", ".5", "+0", "0x0", '"0.5"x', '"0" 9', '0,"companion_score":"0"x'])
def test_a_cut_answer_without_one_usable_score_is_undecided(run, monkeypatch, score):
    record, waits, saved = answered(run, monkeypatch, '{"on_screen":"a chart","keep":true,"companion_score":%s,"verb' % score)
    assert (record["keep"], record["companion_score"], record["undecided"]) == (True, 0, True)
    assert waits and not saved


@pytest.mark.parametrize("end", ["}", ',"verb'], ids=["whole", "cut"])
@pytest.mark.parametrize("keep, score, waits, saved", [
    ("true", "10", False, True), ("true", '"7"', False, True), ("true", "0", False, False), ("true", "6", False, False),
    ("true", "7.5", False, True), ("true", '"7.5"', False, True), ("true", "9e0", False, True), ("true", '7,"companion_score":"07"', False, True),
    ("true", '9,"companion_score":"\\u0039"', False, True), ("true", '"2" ', False, False), ("true", "-0", False, False),
    ("false", "0", False, False), ("false", "11", False, False), ("false", "-1", False, False)])
def test_control_an_answer_with_a_decision_is_followed(run, monkeypatch, end, keep, score, waits, saved):
    record, *rest = answered(run, monkeypatch, '{"on_screen":"a chart","keep":%s,"companion_score":%s%s' % (keep, score, end))
    assert "undecided" not in record and rest == [waits, saved]


@pytest.mark.parametrize("raw", [
    '"keep":true,"companion_score":1.5,"companion_score"', '"keep":true,"companion_score":1.5,"companion_score" \n', '"keep":false,"keep"',
    '"companion_score":1,"keep":false, "k\\u0065ep"',
    '"note":"k\\u0065ep":false,"verb', '"nest":[},"k\\u0065ep":false,"verb', '"note":"a" "k\\u0065ep":false,"verb',
    '"l":1],"keep":false,"verb', '{]"keep":false', '],"o":{"keep":false},"verb', '"l":[{],"keep":false,"verb', '"keep":true,{]"companion_score":1,"verb',
    '"keep":true,"note":"companion\\u005fscore":1,"verb',
    '"keep":true,"companion_score":"1.5"} {"keep":false', '"keep":true,"companion_score":1} {"keep":false', '"keep":false}\n{"on_screen":"a ch',
    '"keep":true,"companion_score":"1```json.5"}', '"keep":true,"companion_score":"1```json.5","verb', '"keep":true,"companion_score":"1```.5","verb',
    '"keep":true,"companion_score":"11"', '"keep":true,"companion_score":"2', '"keep":true,"companion_score":2'], ids=ascii)
def test_an_answer_that_leaves_a_doubt_keeps_the_picture(run, monkeypatch, raw):
    """Cut names, names in odd places, a second answer and a mark inside a text were read as a clear no."""
    record, waits, saved = answered(run, monkeypatch, '{"on_screen":"a chart",' + raw)
    assert record["undecided"] is True and waits and not saved


@pytest.mark.parametrize("before, raw, after, saved", [
    ("", '"keep":true,"companion_score":"9"', "", True), ("", '"keep":true,"companion_score":"8"', "\r\n", True), ("", '"keep":true,"companion_score":"2"', "", False),
    ("```json\n", '"keep":true,"companion_score":8}', "\n```", True), ("```json\n", '"keep":true,"companion_score":8,"verb', "\n```", True),
    ("```json ", '"keep":false', "```", False), ("  ```\n", '"keep":true,"companion_score":"8"', "\n  ```\n", True),
    ("", '"keep":false,"keep_reason":"keep"', "", False), ("", '"keep":false,"keep_reason": "keep" ,"verb', "", False),
    ("", '"keep":true,"companion_score":8}', " I would \"keep\" it.", True)], ids=ascii)
def test_control_a_finished_decision_is_followed(run, monkeypatch, before, raw, after, saved):
    record, waits, kept = answered(run, monkeypatch, before + '{"on_screen":"a chart",' + raw + after)
    assert "undecided" not in record and (waits, kept) == (False, saved)


@pytest.mark.parametrize("text, shown", [("caf\u00e9 \u65e5\u672c", "caf\u00e9 \u65e5\u672c"), ("a \\ud83d\\ude00 b", "a \U0001f600 b"),
                                         ("a \ud800 b", "a \ufffd b"), ("a \\ud800 b", "a \ufffd b"), ("1\\n2", "1\n2")], ids=ascii)
def test_the_text_of_a_cut_answer_is_read_as_it_was_written(run, monkeypatch, text, shown):
    """Letters outside ASCII came out garbled, and half of a surrogate pair stopped the run."""
    record, waits, saved = answered(run, monkeypatch, '{"on_screen":"%s","keep":true,"companion_score":9,"verb' % text)
    assert (record["on_screen"], waits, saved) == (shown, False, True)


@pytest.mark.parametrize("keep", ["true", 1, None])
def test_a_keep_that_is_no_boolean_does_not_block_gc(run, keep):
    """No decision can be read from it: gc goes on, does not save the picture as kept, and leaves it in place."""
    root, work, stage, _ = run
    stage("gemma", on_screen="second", keep=keep, companion_score=9)
    vi.gc(root)
    assert not list((root / "vision/keeps").glob("*.jpg"))
    assert (work / "f.jpg").read_bytes() == b"picture"


@pytest.mark.parametrize("name", ["gemma", "audit"])
def test_a_missing_lock_is_reported_before_the_model_is_asked(run, monkeypatch, capsys, name):
    root, work, stage, calls = run
    before = {p.name: p.read_bytes() for p in work.iterdir()}
    monkeypatch.setattr(fcntl, "flock", lambda *a: (_ for _ in ()).throw(OSError(95, "not supported")))
    calls.clear()
    with pytest.raises(SystemExit) as failure:
        stage(name, keep=True)
    assert failure.value.code == 2 and not calls
    assert "cannot lock records" in capsys.readouterr().err
    assert {p.name: p.read_bytes() for p in work.iterdir()} == before


def test_whole_audit_is_checked_before_disposal(run, capsys):
    root, work, stage, _ = run
    manifest = work / "manifest.json"
    first, = json.loads(manifest.read_text())
    manifest.write_text(json.dumps([first, dict(first, idx=2, frame="other.jpg", tc="00:02", ts=2)]))
    (work / "other.jpg").write_bytes(b"other")
    repeat(stage)
    stage("audit", correct=False, keep=False)
    path = work / "records_audited.jsonl"
    path.write_bytes(path.read_bytes().splitlines(keepends=True)[0])
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2
    assert (work / "f.jpg").exists() and (work / "other.jpg").exists()
    warning(capsys)


@pytest.mark.parametrize("name", ["gemma", "audit"])
@pytest.mark.parametrize("point", ["writing", "rename", "published"])
def test_interrupted_publication(run, monkeypatch, name, point):
    root, work, stage, _ = run
    if name == "audit":
        repeat(stage)
    replace = os.replace

    def interrupt(src, dst):
        if point == "published":
            replace(src, dst)
        raise KeyboardInterrupt

    with monkeypatch.context() as patch, pytest.raises(KeyboardInterrupt):
        if point == "writing":
            patch.setattr(vi, "_parse_json", lambda raw: interrupt(None, None))
        else:
            patch.setattr(os, "replace", interrupt)
        stage(name, correct=False, keep=name == "gemma", companion_score=9, on_screen="new")
    vi.gc(root)
    saved = bool(list((root / "vision/keeps").iterdir()))
    expect_keep = point == "published" if name == "gemma" else point != "published"
    assert saved == expect_keep


def test_late_audit_cannot_replace_a_newer_one(run, monkeypatch, capsys):
    root, work, stage, _ = run
    original = vi._ollama_audit_call

    def overlapping(path, row):
        with monkeypatch.context() as patch:
            patch.setattr(vi, "_ollama_audit_call", original)
            repeat(stage)
            stage("audit", correct=True, keep=True, missed="new addition")
        return '{"correct":false,"keep":false}'

    monkeypatch.setattr(vi, "_ollama_audit_call", overlapping)
    with pytest.raises(SystemExit) as failure:
        vi.audit(root)
    assert failure.value.code == 2
    warning(capsys)
    vi.assemble(root)
    assert "new addition" in (root / "vision/synthesis_input.md").read_text()


@pytest.mark.parametrize("problem", ["legacy", "broken", "empty", "edited", "missing raw", "bad raw"])
def test_uncertain_gc_leaves_every_picture(run, capsys, problem):
    root, work, stage, _ = run
    path, raw = work / "records_audited.jsonl", work / "records.jsonl"
    if problem == "legacy":
        old = json.loads(raw.read_text())
        path.write_text(json.dumps({k: old[k] for k in ("frame", "tc", "ts", "idx")} | {"keep": False}))
    elif problem == "missing raw":
        raw.unlink()
    elif problem == "bad raw":
        raw.write_bytes(b"{}\n{")
    elif problem == "edited":
        path.write_text(path.read_text().replace("old addition", "new addition"))
    else:
        path.write_bytes(b"{" if problem == "broken" else b"")
    before = path.read_bytes()
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2
    warning(capsys)
    assert path.read_bytes() == before and (work / "f.jpg").read_bytes() == b"picture"
    if problem == "legacy":
        vi.assemble(root)
        warning(capsys)
        assert "first" in (root / "vision/synthesis_input.md").read_text()
        stage("audit", correct=True, keep=True, missed="fresh")
        assert "fresh" in vi._load_records(root)[0]["verbatim"]


def test_digest_covers_exact_input_bytes(run, capsys):
    root, work, _, _ = run
    raw = work / "records.jsonl"
    raw.write_bytes(raw.read_bytes().replace(b"\n", b" \r\n"))
    assert vi._load_records(root)[0]["keep"]
    warning(capsys)


@pytest.mark.parametrize("old, new", [('"keep": true', '"keep": null'), ('"first"', '"corrected by hand"')])
def test_records_edited_after_the_audit_are_no_newer_run(run, capsys, old, new):
    root, work, stage, _ = run
    stage("audit", correct=True, keep=True)
    raw = work / "records.jsonl"
    assert old in raw.read_text()
    raw.write_text(raw.read_text().replace(old, new))
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2 and (work / "f.jpg").read_bytes() == b"picture"
    assert "changed after it" in capsys.readouterr().err


def test_an_edited_run_id_makes_no_newer_run(run, capsys):
    root, work, stage, _ = run
    stage("audit", correct=True, keep=True)
    raw = work / "records.jsonl"
    row = json.loads(raw.read_text())
    raw.write_text(json.dumps(dict(row, _run="another", keep=False)) + "\n")
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2 and (work / "f.jpg").read_bytes() == b"picture"
    assert "changed after it" in capsys.readouterr().err


@pytest.mark.parametrize("frames", ["audit", "records"])
def test_one_empty_file_stops_gc_until_the_next_audit(run, frames):
    root, work, stage, _ = run
    manifest = work / "manifest.json"
    first = manifest.read_text()
    if frames == "audit":
        manifest.write_text("[]")
        repeat(stage)
        stage("audit")
        manifest.write_text(first)
    else:
        manifest.write_text("[]")
    repeat(stage)
    with pytest.raises(SystemExit) as failure:
        vi.gc(root)
    assert failure.value.code == 2 and (work / "f.jpg").read_bytes() == b"picture"
    stage("audit", correct=True, keep=True)
    vi.gc(root)
    assert bool(list((root / "vision/keeps").glob("*.jpg"))) == (frames == "audit")


def test_a_reader_overtaken_by_a_run_and_its_audit_reads_again(run, monkeypatch, capsys):
    root, work, stage, _ = run
    read = vi._read_rows
    waiting = [True]

    def overtaken(path):
        result = read(path)
        if waiting and path.endswith("/records.jsonl"):
            waiting.clear()
            repeat(stage)
            stage("audit", correct=True, keep=True, missed="new addition")
        return result

    monkeypatch.setattr(vi, "_read_rows", overtaken)
    vi.assemble(root)
    body = (root / "vision/synthesis_input.md").read_text()
    assert "second" in body and "new addition" in body and capsys.readouterr().err == ""


def as_earlier_version(root):
    """Take away what this version adds to the files."""
    work = root / "vision/_temp"
    for path in (work / "records.jsonl", work / "records_audited.jsonl"):
        if path.exists():
            rows = [json.loads(line) for line in path.read_text().splitlines()]
            path.write_text("".join(json.dumps({k: v for k, v in r.items() if k not in ("_run", "_audit_source")})
                                    + "\n" for r in rows))
    for path in (root / "vision/companions.json", root / "vision/reserve.json"):
        rows = json.loads(path.read_text())
        path.write_text(json.dumps([{k: v for k, v in r.items() if k != "_records_sha256"} for r in rows]))


@pytest.mark.parametrize("audited", [True, False])
def test_a_finished_video_of_an_earlier_version_stays_usable(run, monkeypatch, capsys, audited):
    root, work, stage, _ = run
    if audited:
        stage("audit", correct=True, keep=True, missed="auditor words")
    else:
        (work / "records_audited.jsonl").unlink()
    vi.gc(root)
    as_earlier_version(root)
    capsys.readouterr()
    vi.assemble(root)
    body = (root / "vision/synthesis_input.md").read_text()
    assert "### [00:01] [COMPANION-IMG s9]" in body and ("auditor words" in body) == audited
    mount = root.parent / "mount"
    monkeypatch.setattr(vi, "BACKUP_ROOT", str(mount / "backup"))
    monkeypatch.setattr(vi, "BACKUP_MOUNT", str(mount))
    monkeypatch.setattr(os.path, "ismount", lambda p: p == str(mount))
    choose, held = vi._selection, []

    def under_the_lock(*args, **kw):
        fd = os.open(work, os.O_RDONLY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        held.append(True)
        return choose(*args, **kw)

    with monkeypatch.context() as patch:
        patch.setattr(vi, "_selection", under_the_lock)
        vi.archive(str(root))
    assert held and [p.read_bytes() for p in mount.rglob("*.jpg")] == [b"picture"]
    assert not (root / "vision/keeps").exists() and capsys.readouterr().err == ""


def test_an_earlier_audit_of_other_answers_is_not_used(run, capsys):
    root, work, stage, _ = run
    vi.gc(root)
    as_earlier_version(root)
    raw = work / "records.jsonl"
    raw.write_text(raw.read_text().replace('"first"', '"another answer"'))
    capsys.readouterr()
    assert "old addition" not in vi._load_records(root)[0]["verbatim"]
    warning(capsys)


def test_a_run_without_frames_ends_as_before(run, capsys):
    root, work, stage, _ = run
    (work / "manifest.json").write_text("[]")
    repeat(stage)
    assert stage("audit") is None and vi.gc(root) is None
    assert (work / "records_audited.jsonl").read_bytes() == b"" and (work / "f.jpg").exists()
    assert json.loads((root / "vision/companions.json").read_text()) == [] and capsys.readouterr().err == ""


def test_a_sample_keeps_the_answer_as_given(run):
    root, work, stage, _ = run
    stage("sample", on_screen="x", audit="own words", _run="mine")
    row = json.loads((work / "records_sample.jsonl").read_text())
    assert (row["audit"], row["_run"]) == ("own words", "mine")


def test_gc_chooses_its_records_under_the_lock(run, monkeypatch):
    root, work, _, _ = run
    choose = vi._record_set

    def checked(*args, **kw):
        fd = os.open(work, os.O_RDONLY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        finally:
            os.close(fd)
        checked.seen = True
        return choose(*args, **kw)

    monkeypatch.setattr(vi, "_record_set", checked)
    vi.gc(root)
    assert checked.seen


def test_model_cannot_supply_provenance(run):
    root, work, stage, _ = run
    earlier = json.loads((work / "records_audited.jsonl").read_text())
    stage("gemma", **earlier)
    raw = json.loads((work / "records.jsonl").read_text())
    assert "audit" not in raw and "audit_vetoed" not in raw and "_audit_source" not in raw
    assert raw["_run"] != earlier["_run"]


def test_gc_and_publishers_share_a_lock(run, monkeypatch):
    root, work, stage, _ = run
    remove, replace = os.remove, os.replace
    checked = []

    def check(path):
        fd = os.open(work, os.O_RDONLY)
        try:
            with pytest.raises(BlockingIOError):
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            checked.append(os.path.basename(path))
        finally:
            os.close(fd)

    def publish(src, dst):
        if dst.endswith(".jsonl"):
            check(dst)
        replace(src, dst)

    def discard(path):
        check(path)
        remove(path)

    monkeypatch.setattr(os, "replace", publish)
    monkeypatch.setattr(os, "remove", discard)
    repeat(stage)
    stage("audit", correct=False, keep=False)
    vi.gc(root)
    assert checked == ["records.jsonl", "records_audited.jsonl", "f.jpg"]


@pytest.mark.parametrize("name", ["assemble", "archive"])
def test_selection_from_a_previous_audit(run, monkeypatch, name, capsys):
    root, work, stage, _ = run
    stage("audit", correct=True, keep=True)
    vi.gc(root)
    image = next((root / "vision/keeps").glob("*.jpg"))
    vi.assemble(root)
    assert "### [00:01] [COMPANION-IMG s9]" in (root / "vision/synthesis_input.md").read_text()
    (work / "f.jpg").write_bytes(b"new picture")
    repeat(stage)
    if name == "assemble":
        vi.assemble(root)
        assert "### [00:01] second" in (root / "vision/synthesis_input.md").read_text()
    else:
        mount = root.parent / "mount"
        monkeypatch.setattr(vi, "BACKUP_ROOT", str(mount / "backup"))
        monkeypatch.setattr(vi, "BACKUP_MOUNT", str(mount))
        monkeypatch.setattr(os.path, "ismount", lambda p: p == str(mount))
        with pytest.raises(SystemExit) as failure:
            vi.archive(str(root))
        assert failure.value.code == 2 and image.read_bytes() == b"picture"
    assert "gc <root>" in capsys.readouterr().err


def test_old_reserve_cannot_pin_a_new_group(run, monkeypatch):
    root, work, stage, _ = run
    manifest = work / "manifest.json"
    first, = json.loads(manifest.read_text())
    manifest.write_text(json.dumps([first, dict(first, idx=2, frame="other.jpg", tc="00:02", ts=2)]))
    (work / "other.jpg").write_bytes(b"other")
    repeat(stage)
    stage("audit", correct=True, keep=True)
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, duration: (0, 0, len(rows), 0))
    vi.gc(root)
    vi.assemble(root)
    body = root / "vision/synthesis_input.md"
    assert "### [00:01] second" in body.read_text()
    for name in ("f.jpg", "other.jpg"):
        (work / name).write_bytes(b"replacement")
    repeat(stage)
    vi.assemble(root)
    assert "### [00:01–00:02 ×2] second" in body.read_text()


def test_replay_needs_a_current_audit(run, monkeypatch, capsys):
    root, work, stage, _ = run
    repeat(stage)
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    monkeypatch.setattr(replay_cascade, "select", lambda *a: pytest.fail("replay scored stale rows"))
    with pytest.raises(SystemExit) as failure:
        replay_cascade.main([])
    assert failure.value.code == 2
    out = warning(capsys)
    assert "LEFT OUT 1 of 1 audited videos: video" in out
    assert "CASCADE REPLAY" not in out and "no audited videos" not in out


def test_replay_leaves_out_one_video_and_scores_the_other(run, monkeypatch, capsys):
    root, work, stage, _ = run
    stage("audit", correct=True, keep=True)
    vi.gc(root)
    shutil.copytree(root, root.parent / "another")
    repeat(stage)
    capsys.readouterr()
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    replay_cascade.main([])
    out, err = capsys.readouterr()
    assert "LEFT OUT 1 of 2 audited videos: video" in out and "CASCADE REPLAY" in out
    assert "from another run" in err


def test_replay_refuses_an_audited_video_without_frames(tmp_path, monkeypatch, capsys):
    work = tmp_path / "video/vision/_temp"
    work.mkdir(parents=True)
    for name in ("records.jsonl", "records_audited.jsonl"):
        (work / name).write_text("", encoding="utf-8")
    monkeypatch.setattr(replay_cascade, "BASE", str(tmp_path))
    with pytest.raises(SystemExit) as failure:
        replay_cascade.main([])
    out, err = capsys.readouterr()
    assert (failure.value.code, out, err) == (2, "no audited frames on disk — nothing to replay\n", "")


def test_replay_does_not_deny_the_frames_of_a_video_it_left_out(run, monkeypatch, capsys):
    root, _work, stage, _calls = run
    stage("audit", correct=True, keep=True)
    repeat(stage)
    work = root.parent / "empty/vision/_temp"
    work.mkdir(parents=True)
    for name in ("records.jsonl", "records_audited.jsonl"):
        (work / name).write_text("", encoding="utf-8")
    capsys.readouterr()
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    with pytest.raises(SystemExit) as failure:
        replay_cascade.main([])
    assert failure.value.code == 2
    assert capsys.readouterr().out == ("LEFT OUT 1 of 2 audited videos: video\n"
                                       "no audited frames in the videos that remain — nothing to replay\n")


def verdict_table(out):
    """The cells of each gate in the table of the VERDICT section."""
    table = out.split("VERDICT vs the PRE-REGISTERED")[1].split("-" * 104)
    return [line.split() for line in table[1].splitlines() if line.strip()]


def test_replay_has_no_loss_percentage_or_verdict_without_companions(run, monkeypatch, capsys):
    root, _work, stage, _calls = run
    stage("gemma", on_screen="first", keep=False, companion_score=2)
    stage("audit", correct=True, keep=False)
    capsys.readouterr()
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    assert replay_cascade.main([5]) in (None, 0)
    out, err = capsys.readouterr()
    assert not err
    assert "rescue-dependent share of published companions: 0/0 = n/a prospective   vs   0/0 = n/a on disk" in out
    assert "no baseline companions — loss percentages and threshold verdicts are not available" in out
    assert "PER-VIDEO at gate 5" in out and "LIMITS" in out
    assert verdict_table(out) == [["5", "50.0%", "0", "n/a", "n/a", "n/a"]]
    assert "FRAGILITY" not in out
    after = out.split("no baseline companions")[1]
    assert "PASS" not in after and "FAIL" not in after


def test_replay_scores_a_lost_companion(run, monkeypatch, capsys):
    root, _work, stage, _calls = run
    stage("gemma", on_screen="first", keep=False, companion_score=2)
    stage("audit", correct=False, keep=True, companion_score=9)
    capsys.readouterr()
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    assert replay_cascade.main([0, 5]) in (None, 0)
    out = capsys.readouterr().out
    assert verdict_table(out) == [["0", "0.0%", "1", "0.0%", "0.0%", "0.0%", "PASS", "PASS", "PASS"],
                                  ["5", "50.0%", "0", "100.0%", "100.0%", "100.0%", "FAIL", "FAIL", "FAIL"]]
    assert "FRAGILITY: 2% of 1 published is 0.02 frames" in out and "no baseline companions" not in out


def test_replay_labels_fixed_findings_as_history(run, monkeypatch, capsys):
    root, _work, stage, _calls = run
    stage("audit", correct=True, keep=True)
    vi.gc(root)
    capsys.readouterr()
    monkeypatch.setattr(replay_cascade, "BASE", str(root.parent))
    assert replay_cascade.main([5]) in (None, 0)
    out, err = capsys.readouterr()
    assert not err
    for line in ("★ HALF OF THE GATE-5 LOSS IS COLLATERAL. Five of the ten frames",
                 "`sum cap` is the CEILING and `published` is what is actually kept; the 191->183",
                 "No cap moves UP anywhere in this corpus.",
                 "PROVENANCE, stated honestly: the 2% threshold's first appearance"):
        before, separator, _ = out.partition(line)
        assert separator and "From the original study, not from this run:" in before.splitlines()[-2:], out
    assert "2. NON-RANDOM CORPUS (original study). 34 videos" in out
    assert "3. THE ON-DISK DENOMINATOR IS HISTORICAL (original study). Most" in out
    assert "5. THE BASELINE MIXES TWO RECONCILIATION POLICIES (original study). 1,790 of 3,014" in out


def test_reprune_and_harvest_have_independent_inputs(run):
    root, work, stage, _ = run
    repeat(stage)
    keeps = root / "vision/keeps"
    keeps.mkdir()
    (keeps / "kept.jpg").write_bytes(b"old picture")
    stage("reprune", keep=False)
    assert not (keeps / "kept.jpg").exists() and (work / "f.jpg").exists()
    (root / "vision/SYNTHESIS_one.md").write_text("## ACTIONABLE ITEMS\nitem\n")
    vi.harvest(str(root))
    assert "item" in (root.parent / "ACTIONABLE_ITEMS_LEDGER.md").read_text()
