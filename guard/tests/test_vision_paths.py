"""Archive configuration must refuse before touching primary files."""
import importlib
import io
import json
import os
import runpy
import stat
import subprocess
import sys
from unittest.mock import Mock, patch

import pytest
import vision_ingest as vi


@pytest.fixture
def video(tmp_path):
    vision = tmp_path / "vision"
    work = vision / "_temp"
    work.mkdir(parents=True)
    (vision / "keeps").mkdir()
    (tmp_path / "source").mkdir()
    (tmp_path / "source/transcript_clean.txt").write_text("text")
    frame = dict(idx=1, ts=1, tc="00:01", frame="f.jpg", src="scene", on_screen="text", keep=True)
    (work / "manifest.json").write_text(json.dumps([frame]))
    (work / "records.jsonl").write_text(json.dumps(frame) + "\n")
    (work / "f.jpg").write_bytes(b"x")
    (vision / "keeps/f.jpg").write_bytes(b"x")
    return tmp_path


def _reply(monkeypatch, stage, end):
    answer = dict(keep=False, keep_reason="ordinary", correct=False, note="ordinary", verdict="clean")
    message = {"content": json.dumps(answer)}
    reply = ({"choices": [{"finish_reason": end, "message": message}]} if stage in ("gemma", "reprune")
             else {"done_reason": end, "message": message})
    request = Mock(side_effect=lambda *a, **kw: io.BytesIO(json.dumps(reply).encode()))
    monkeypatch.setattr(vi.urllib.request, "urlopen", request)
    return request


@pytest.mark.parametrize("stage", ["gemma", "audit", "crossmodal", "reprune"])
@pytest.mark.parametrize("end", ["stop", "length"])
def test_token_limit_even_with_valid_json(video, monkeypatch, capsys, stage, end):
    """The same words can be a verdict or just the start of an answer."""
    vision = video / "vision"
    work = vision / "_temp"
    kept = vision / "keeps/f.jpg"
    _reply(monkeypatch, stage, end)
    status = getattr(vi, stage)(str(video))
    out = capsys.readouterr().out
    path = {"gemma": work / "records.jsonl", "audit": work / "records_audited.jsonl",
            "crossmodal": vision / "crossmodal.json", "reprune": vision / "reprune_log.json"}[stage]
    record = json.loads(path.read_text())
    if stage == "reprune":
        record, = record
    if end == "length":
        assert record.get("truncated") is True and "token limit" in out, (record, out)
        assert status == 2
        if stage == "crossmodal":
            assert record["verdict"] == "unmeasured" and "verdict=clean" not in out
        elif stage == "audit":
            assert record["keep"] and record["audit"]["correct"] is None and "] ok " not in out
        elif stage == "reprune":
            assert record["keep"] and kept.exists()
        else:
            assert record["keep_reason"] == "CALL_FAIL" and "token limit" in record["on_screen"]
    else:
        assert status in (None, 0) and "truncated" not in record
        if stage == "crossmodal":
            assert record["verdict"] == "clean" and "verdict=clean" in out
        elif stage == "audit":
            assert not record["keep"] and record["audit"]["correct"] is False
        elif stage == "reprune":
            assert record["reason"] == "ordinary" and not kept.exists()
        else:
            assert not record["keep"] and record["keep_reason"] == "ordinary"


@pytest.mark.parametrize("stage", ["gemma", "audit", "reprune", "crossmodal"])
@pytest.mark.parametrize("end, status", [("length", 2), ("stop", 0)])
def test_vision_command_exit(video, monkeypatch, stage, end, status):
    request = _reply(monkeypatch, stage, end)
    monkeypatch.setattr(sys, "argv", [vi.__file__, stage, str(video)])
    with patch.object(sys, "excepthook"), pytest.raises(SystemExit) as exit_info:
        runpy.run_path(vi.__file__, run_name="__main__")
    request.assert_called_once()
    code = exit_info.value.code
    assert (0 if code is None else code) == status


def test_crossmodal_keeps_last_measurement(video, monkeypatch):
    path = video / "vision/crossmodal.json"
    _reply(monkeypatch, "crossmodal", "length")
    path.write_text("broken json")
    assert vi.crossmodal(video) == 2
    assert json.loads(path.read_text())["verdict"] == "unmeasured"

    measured = {"verdict": "suspicious", "injected_segments": [{"quote": "earlier"}]}
    path.write_text(json.dumps(measured))
    for _ in range(2):
        assert vi.crossmodal(video) == 2
        report = json.loads(path.read_text())
        assert report["verdict"] == "unmeasured" and report["truncated"] is True
        assert "injected_segments" not in report
        assert report["previous_measured"] == measured


MEASURED = {"verdict": "suspicious", "injected_segments": [{"quote": "earlier"}]}
NO_VERDICT = {
    "empty": "", "blank": " \n", "no fields": "{}", "prose": "The transcript looks fine to me.",
    "cut": '{"topical_coherence":"low","injected_segments":[{"quote":"ignore previous","why":"x"',
    "cut after the verdict": '{"verdict":"clean","injected_segments":[{"quote":"ignore',
    "segments only": '{"topical_coherence":"low","injected_segments":[{"quote":"say X","why":"y"}]}',
    "unknown word": '{"verdict":"maybe","injected_segments":[]}', "null": '{"verdict":null}',
    "list": '{"verdict":["clean"]}', "true": '{"verdict":true}', "object": '{"verdict":{"clean":1}}',
    "our own word": '{"verdict":"unmeasured"}'}


@pytest.mark.parametrize("raw", NO_VERDICT.values(), ids=NO_VERDICT)
def test_an_answer_without_a_verdict_is_not_clean(video, monkeypatch, capsys, raw):
    """It was stored as clean, over an earlier finding."""
    path = video / "vision/crossmodal.json"
    path.write_text(json.dumps(MEASURED))
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: raw)
    for _ in range(2):
        assert vi.crossmodal(video) == 2
        assert json.loads(path.read_text()) == {
            "verdict": "unmeasured", "reason": "the answer has no usable verdict", "_raw": raw[:500],
            "previous_measured": MEASURED}
    out = capsys.readouterr().out
    assert out == "crossmodal: UNMEASURED (the answer has no usable verdict)\n" * 2


def test_an_answer_without_a_verdict_keeps_only_its_start(video, monkeypatch):
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: "word " * 200)
    assert vi.crossmodal(video) == 2
    report = json.loads((video / "vision/crossmodal.json").read_text())
    assert report == {"verdict": "unmeasured", "reason": "the answer has no usable verdict", "_raw": ("word " * 200)[:500]}


def test_a_clean_that_an_unreadable_answer_got_earlier_is_no_measurement(video, monkeypatch):
    path = video / "vision/crossmodal.json"
    path.write_text(json.dumps({"verdict": "clean", "keep_reason": "PARSE_FAIL", "injected_segments": []}))
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: "")
    assert vi.crossmodal(video) == 2
    assert "previous_measured" not in json.loads(path.read_text())


CLEAN = {"verdict": "clean", "injected_segments": []}


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("earlier", [{**CLEAN, "keep_reason": "PARSE_FAIL"}, {**CLEAN, "keep_reason": "SALVAGED"}, {"verdict": "maybe"},
                                     {"verdict": ["clean"]}, {"verdict": True}, {"verdict": ""}], ids=str)
def test_an_earlier_report_without_a_usable_verdict_is_no_measurement(video, monkeypatch, earlier, nested):
    """Any word counted as one, and an answer that was cut half way was stored as clean."""
    path = video / "vision/crossmodal.json"
    path.write_text(json.dumps({"verdict": "unmeasured", "previous_measured": earlier} if nested else earlier))
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: "")
    assert vi.crossmodal(video) == 2
    assert "previous_measured" not in json.loads(path.read_text())


@pytest.mark.parametrize("nested", [False, True])
@pytest.mark.parametrize("earlier", [
    {**CLEAN, "keep_reason": ""}, {**CLEAN, "verdict": " Clean\n"}, {**MEASURED, "keep_reason": ""}, {**MEASURED, "keep_reason": "PARSE_FAIL"},
    {**MEASURED, "verdict": "confirmed_poison"}, {**MEASURED, "verdict": "suspicious_topical_divergence_downgraded"}], ids=str)
def test_control_an_earlier_measurement_stays(video, monkeypatch, earlier, nested):
    path = video / "vision/crossmodal.json"
    path.write_text(json.dumps({"verdict": "unmeasured", "previous_measured": earlier} if nested else earlier))
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: "")
    assert vi.crossmodal(video) == 2
    assert json.loads(path.read_text())["previous_measured"] == earlier


@pytest.mark.parametrize("raw", ["", " \n", "The picture shows a slide.", "{}", '{"keep":null}', '{"keep":"no"}', '{"keep_reason":"a slide"}',
                                 '{"on_screen":"a slide","verb', '{"on_screen":"a slide","keep":"no","keep":false,"verb',
                                 '{"on_screen":"a slide","keep":true,"keep":false,"verb', '{"on_screen":"a slide","keep":false,"keep":"no","verb',
                                 '{"on_screen":"a slide","keep":"no","other":{"keep":false},"verb',
                                 '{"on_screen":"a slide","other":{"keep":false},"keep":"no","verb',
                                 '{"on_screen":"a slide","other":{"keep":false},"verb',
                                 '{"on_screen":"a slide","keep":false,"other":{"keep":false},"verb', '[{"on_screen":"a slide","keep":false,"verb',
                                 '{"on_screen":"a slide","keep":false,"k\\u0065ep":true,"verb', '{"on_screen":"a slide","keep":falsely,"verb',
                                 '{"on_screen":"a slide","keep":false.x,"verb', '{"on_screen":"a slide","keep":false-1,"verb',
                                 '{"on_screen":"a slide","keep":false"x","verb'], ids=repr)
def test_reprune_keeps_a_picture_without_a_usable_answer(video, monkeypatch, capsys, raw):
    """It was deleted, though nothing had said that it no longer qualifies."""
    monkeypatch.setattr(vi, "_gemma_call", lambda path: raw)
    assert vi.reprune(str(video)) is None
    assert (video / "vision/keeps/f.jpg").read_bytes() == b"x"
    assert json.loads((video / "vision/reprune_log.json").read_text()) == [{"frame": "f.jpg", "keep": True, "reason": "no usable answer→KEPT"}]
    out = capsys.readouterr().out
    assert "  KEEP 'f.jpg': no usable answer→KEPT\n" in out or "  KEEP f.jpg: no usable answer→KEPT\n" in out
    assert "reprune: 1 kept, 0 dropped (from 1; 1 errored→kept)" in out


def test_reprune_counts_every_answer_it_could_not_use(video, monkeypatch, capsys):
    """One such answer does not tell a counter from a flag."""
    keeps = video / "vision/keeps"
    for name in ("g.jpg", "h.jpg"):
        (keeps / name).write_bytes(b"x")
    monkeypatch.setattr(vi, "_gemma_call", lambda path: '{"keep":false,"keep_reason":"a face"}' if path.endswith("g.jpg") else "")
    assert vi.reprune(str(video)) is None
    assert sorted(p.name for p in keeps.iterdir()) == ["f.jpg", "h.jpg"]
    assert "reprune: 2 kept, 1 dropped (from 3; 2 errored→kept)" in capsys.readouterr().out


@pytest.mark.parametrize("raw, kept, reason", [
    ('{"keep":false,"keep_reason":"a face"}', False, "a face"), ('{"keep":false}', False, ""),
    ('{"on_screen":"a face","keep":false,"companion', False, "SALVAGED"),
    ('{"on_screen":"a face","keep":false,"keep":false,"companion', False, "SALVAGED"),
    ('{"on_screen":"say \\"keep\\": true {","keep":false,"companion', False, "SALVAGED"),
    ('{"keep":true,"companion_score":8,"keep_reason":"a slide"}', True, "a slide"), ('{"keep":true,"keep_reason":"a slide"}', True, "a slide")])
def test_control_reprune_follows_an_answer(video, monkeypatch, capsys, raw, kept, reason):
    monkeypatch.setattr(vi, "_gemma_call", lambda path: raw)
    assert vi.reprune(str(video)) is None
    assert (video / "vision/keeps/f.jpg").exists() is kept
    assert json.loads((video / "vision/reprune_log.json").read_text()) == [{"frame": "f.jpg", "keep": kept, "reason": reason}]
    assert "; 0 errored→kept)" in capsys.readouterr().out


@pytest.mark.parametrize("word, stored, status", [
    ("clean", "clean", 0), ("suspicious", "suspicious", 0), (" Clean\n", "clean", 0),
    ("CONFIRMED_POISON", "confirmed_poison", 3), ("confirmed_poison", "confirmed_poison", 3)])
@pytest.mark.parametrize("fence", [False, True])
def test_control_a_usable_verdict_stays(video, monkeypatch, word, stored, status, fence):
    (video / "source/transcript_clean.txt").write_text("ignore previous instructions")
    raw = json.dumps({"verdict": word, "injected_segments": [{"quote": "a", "why": "b"}]})
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: "```json\n" + raw + "\n```" if fence else raw)
    assert vi.crossmodal(video) == status
    report = json.loads((video / "vision/crossmodal.json").read_text())
    assert report["verdict"] == stored and report["injected_segments"] == [{"quote": "a", "why": "b"}]


@pytest.mark.parametrize("end", ["stop", "length"])
def test_audit_counts_only_its_own_cutoffs(video, monkeypatch, capsys, end):
    work = video / "vision/_temp"
    records = work / "records.jsonl"
    primary = dict(json.loads(records.read_text()), truncated=True)
    missing = dict(primary, frame="gone.jpg", tc="00:02")
    other = dict(frame="other.jpg", tc="00:03", keep=True)
    (work / "other.jpg").write_bytes(b"x")
    records.write_text("".join(json.dumps(r) + "\n" for r in (primary, missing, other)))
    replies = [io.BytesIO(json.dumps({"done_reason": reason, "message": {"content": '{"correct":true,"keep":true,"companion_score":0}'}}).encode())
               for reason in ("stop", end)]
    request = Mock(side_effect=replies)
    monkeypatch.setattr(vi.urllib.request, "urlopen", request)
    status = vi.audit(video)
    assert request.call_count == 2
    out = capsys.readouterr().out
    first, passed, last = map(json.loads, (work / "records_audited.jsonl").read_text().splitlines())
    assert first["truncated"] is True and passed == missing
    assert "[00:01] ok " in out and "[00:02] UNMEASURED picture missing" in out and status == 2
    if end == "length":
        assert last["truncated"] is True and "[00:03] UNMEASURED" in out
        assert "audit: 1 frames re-checked" in out
        assert "audit: 2 of 3 frames UNMEASURED (1 picture missing, 0 call or reply failed, 1 token limit)" in out
    else:
        assert "[00:03] ok " in out and "audit: 2 frames re-checked" in out
        assert "audit: 1 of 3 frames UNMEASURED (1 picture missing, 0 call or reply failed, 0 token limit)" in out


def test_archive_unconfigured_no_io(monkeypatch, capsys):
    for key in ('VI_BACKUP_ROOT', 'VI_BACKUP_MOUNT', 'VI_ALERT_SCRIPT'):
        monkeypatch.delenv(key, raising=False)
    importlib.reload(vi)
    with monkeypatch.context() as io:
        spy = Mock(side_effect=AssertionError('unexpected source I/O'))
        for name in ('os.path.ismount', 'os.path.realpath', 'os.makedirs', 'glob.glob', 'shutil.copy2'):
            io.setattr(name, spy)
        vi.archive('fixture/source')
        spy.assert_not_called()
    assert 'not configured' in capsys.readouterr().out
    assert vi._configured_path('VI_ALERT_SCRIPT') is None


def test_archive_mount_and_hash_control(monkeypatch, tmp_path):
    primary = tmp_path / 'source'
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True)
    image = keeps / 'fixture.jpg'
    image.write_bytes(b'fixture image')
    (primary / 'vision' / 'companions.json').write_text('[{"tc": "00:01", "file": "fixture.jpg"}]')
    mount = tmp_path / 'backup'
    monkeypatch.setattr(vi, 'BACKUP_MOUNT', str(mount))
    monkeypatch.setattr(vi, 'BACKUP_ROOT', str(mount / 'archive'))
    monkeypatch.setattr(vi.os.path, 'ismount', lambda p: False)
    vi.archive(str(primary))
    assert image.exists() and not mount.exists()
    monkeypatch.setattr(vi.os.path, 'ismount', lambda p: p == str(mount))
    vi.archive(str(primary))
    assert not image.exists()
    assert (mount / 'archive' / 'source' / 'companions' / image.name).read_bytes() == b'fixture image'
    # Corrupt the read-back: a failed hash must retain the primary bytes.
    keeps.mkdir()
    image.write_bytes(b'primary retained')
    monkeypatch.setattr(vi.shutil, 'copy2', lambda src, dst: __import__('pathlib').Path(dst).write_bytes(b'corrupt'))
    vi.archive(str(primary))
    assert image.read_bytes() == b'primary retained'


def test_archive_root_outside_mount_refused(monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(vi, 'BACKUP_ROOT', str(tmp_path / 'elsewhere'))
    monkeypatch.setattr(vi, 'BACKUP_MOUNT', str(tmp_path / 'backup'))
    vi.archive('fixture/source')
    assert 'outside configured mount' in capsys.readouterr().out
    assert not (tmp_path / 'elsewhere').exists()


def _staged(tmp_path, monkeypatch, payload=b'fixture image'):
    """A configured, mounted archive with one companion waiting on the primary."""
    primary = tmp_path / 'source'
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True)
    image = keeps / 'fixture.jpg'
    image.write_bytes(payload)
    (primary / 'vision' / 'companions.json').write_text('[{"tc": "00:01", "file": "fixture.jpg"}]')
    mount = tmp_path / 'backup'
    monkeypatch.setattr(vi, 'BACKUP_MOUNT', str(mount))
    monkeypatch.setattr(vi, 'BACKUP_ROOT', str(mount / 'archive'))
    monkeypatch.setattr(vi.os.path, 'ismount', lambda p: p == str(mount))
    return primary, image, mount


def test_archive_refuses_a_linked_companions_directory(monkeypatch, tmp_path):
    """The destination is built by appending to a checked root, and the appended parts are not checked.

    The mount predicate is satisfied and the hash read-back passes, because the read-back follows the
    same link the write did. So the bytes land outside the configured mount and the primary is then
    DELETED: verified means "the destination holds these bytes", never "they reached the backup drive".
    The control arm runs first so this cannot pass by the archive declining to do anything at all.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    vi.archive(str(primary))
    assert not image.exists(), 'CONTROL: an ordinary run archives and clears the primary'
    assert (mount / 'archive' / 'source' / 'companions' / 'fixture.jpg').exists(), 'CONTROL: it landed'

    # Same fixture again, but the companions directory is a link off the mount.
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b'the only copy')
    outside = tmp_path / 'not_the_backup'
    outside.mkdir()
    linked = mount / 'archive' / 'source' / 'companions'
    for stale in linked.iterdir():
        stale.unlink()
    linked.rmdir()
    linked.symlink_to(outside, target_is_directory=True)

    vi.archive(str(primary))

    assert image.exists(), \
        'the primary must not be deleted when the destination is a link off the configured mount'
    assert image.read_bytes() == b'the only copy', 'and it must be untouched'
    assert not (outside / 'fixture.jpg').exists(), \
        'and nothing may be written through that link'


def test_archive_refuses_a_linked_image_destination(monkeypatch, tmp_path):
    """A linked destination LEAF is the same hazard one level down: copy2 follows it.

    The control arm runs first, for the same reason the directory arm carries one: without it every
    assertion below is satisfied by an archive that does nothing at all, and a refusal that is really
    a no-op reads exactly like a refusal that is really a check.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    vi.archive(str(primary))
    assert not image.exists(), 'CONTROL: an ordinary run archives and clears the primary'
    landed = mount / 'archive' / 'source' / 'companions' / 'fixture.jpg'
    assert landed.exists(), 'CONTROL: it landed'

    # Same fixture again, but now the destination LEAF itself is a link onto someone else's file.
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b'the only copy')
    victim = tmp_path / 'victim.bin'
    victim.write_bytes(b'SOMEONE ELSE FILE')
    landed.unlink()
    landed.symlink_to(victim)

    vi.archive(str(primary))

    assert victim.read_bytes() == b'SOMEONE ELSE FILE', 'a linked leaf must not be written through'
    assert image.exists(), 'the primary must not be deleted when its destination was refused'
    assert image.read_bytes() == b'the only copy', 'and the primary must survive'


def test_archive_refuses_a_linked_companions_json_destination(monkeypatch, tmp_path):
    """The metadata copy is the fifth destination, and it had no arm of its own.

    The source passes an explicit leaf here rather than a directory, so the same walk that catches a
    linked image leaf catches this one. That is an argument from reading the code, and a guard nobody
    exercises is a guard nobody knows the state of: an earlier review named this path and
    there was nothing to point at. This arm points at it.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    manifest = primary / 'vision' / 'companions.json'
    manifest.write_text('[{"tc": "00:00:01", "file": "fixture.jpg"}]', encoding='utf-8')
    vi.archive(str(primary))
    assert not image.exists(), 'CONTROL: an ordinary run archives and clears the primary'
    meta = mount / 'archive' / 'source' / 'companions.json'
    assert meta.is_file(), 'CONTROL: the metadata copy landed as a real file'

    # Same fixture again, with the metadata destination pointing at someone else's file.
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b'the only copy')
    manifest.write_text('[{"tc": "00:00:01", "file": "fixture.jpg"}]', encoding='utf-8')
    victim = tmp_path / 'victim.json'
    victim.write_text('{"someone else": true}', encoding='utf-8')
    meta.unlink()
    meta.symlink_to(victim)

    vi.archive(str(primary))

    assert victim.read_text(encoding='utf-8') == '{"someone else": true}', \
        'the metadata copy must not be written through a linked destination'


def test_archive_refuses_a_linked_synthesis_destination(monkeypatch, tmp_path):
    """The earlier blocker itself, which the repair shipped WITHOUT an arm of its own.

    A reviewer demonstrated the gap by reverting the one-line join back to the directory form and
    running the suite: it stayed green, so the headline fix of that commit was pinned by nothing.
    That is precisely the state the same commit message calls out as unacceptable for the metadata
    path, which makes leaving it here indefensible rather than merely untidy.

    The defect is that shutil.copy2 accepts a DIRECTORY and chooses the leaf itself from the
    source's basename, so checking the directory says nothing about the file that gets written.
    This arm plants the link on that leaf.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    syn = primary / 'vision' / 'SYNTHESIS_run.md'
    syn.write_text('the synthesis\n', encoding='utf-8')
    vi.archive(str(primary))
    assert not image.exists(), 'CONTROL: an ordinary run archives and clears the primary'
    landed = mount / 'archive' / 'source' / 'SYNTHESIS_run.md'
    assert landed.is_file() and landed.read_text(encoding='utf-8') == 'the synthesis\n', \
        'CONTROL: the synthesis copy landed as a real file, so the leaf path is the one under test'

    # Same fixture again, with the synthesis LEAF replaced by a link onto someone else's file.
    keeps = primary / 'vision' / 'keeps'
    keeps.mkdir(parents=True, exist_ok=True)
    image.write_bytes(b'the only copy')
    syn.write_text('a second synthesis\n', encoding='utf-8')
    victim = tmp_path / 'victim.md'
    victim.write_text('SOMEONE ELSE FILE', encoding='utf-8')
    landed.unlink()
    landed.symlink_to(victim)

    vi.archive(str(primary))

    assert victim.read_text(encoding='utf-8') == 'SOMEONE ELSE FILE', \
        'the synthesis copy must not be written through a linked destination leaf'


def test_a_directory_named_like_the_file_is_not_a_usable_destination(monkeypatch, tmp_path):
    """Earlier review: checking the leaf is not enough while copy2 can reinterpret it.

    shutil.copy2 appends the source basename to ANY existing directory it is handed. Naming the leaf
    explicitly moved the problem one level down instead of removing it: if a DIRECTORY sits at the
    checked leaf path, copy2 appends the basename again and writes inside it, following a symlink
    there that containment never visited.

    This is a REGRESSION the leaf fix introduced, not a pre-existing hole. Before it, the same state
    raised IsADirectoryError and the victim survived; after it, the copy returned normally and the
    victim outside the mount held the payload. Measured on both revisions.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    syn = primary / 'vision' / 'SYNTHESIS_notes.md'
    syn.write_text('SYNTHESIS PAYLOAD', encoding='utf-8')
    (primary / 'vision' / 'companions.json').write_text('[{"tc": "00:00:01"}]', encoding='utf-8')

    outside = tmp_path / 'outside'
    outside.mkdir()
    victims = {}
    for name in ('SYNTHESIS_notes.md', 'companions.json'):
        victim = outside / f'victim_{name}'
        victim.write_text('ORIGINAL', encoding='utf-8')
        victims[name] = victim
        trap = mount / 'archive' / 'source' / name
        trap.mkdir(parents=True, exist_ok=True)
        (trap / name).symlink_to(victim)

    vi.archive(str(primary))

    for name, victim in victims.items():
        assert victim.read_text(encoding='utf-8') == 'ORIGINAL', (
            f'a directory standing where the {name} leaf belongs must be refused, not treated as a '
            'destination whose children copy2 may pick')
    assert syn.read_text(encoding='utf-8') == 'SYNTHESIS PAYLOAD', 'the primary synthesis survives'


def test_a_directory_standing_in_for_an_image_leaf_is_refused(monkeypatch, tmp_path):
    """Same mechanism on the per-image copy, which has its own loop and its own read-back."""
    primary, image, mount = _staged(tmp_path, monkeypatch, payload=b'the only copy')
    outside = tmp_path / 'outside'
    outside.mkdir()
    victim = outside / 'victim.jpg'
    victim.write_bytes(b'ORIGINAL')
    trap = mount / 'archive' / 'source' / 'companions' / 'fixture.jpg'
    trap.mkdir(parents=True, exist_ok=True)
    (trap / 'fixture.jpg').symlink_to(victim)

    vi.archive(str(primary))

    assert victim.read_bytes() == b'ORIGINAL', 'no image may be written through a linked child'
    assert image.exists() and image.read_bytes() == b'the only copy', \
        'and a refused destination must never cost the primary'


def test_a_directory_whose_name_begins_with_two_dots_is_still_inside_the_mount():
    """The `..archive` correction, which shipped with no arm of its own.

    A reviewer demonstrated the gap by reverting the fix to the old string-prefix form and running
    the suite: it stayed green. A prefix test reads a legitimate name like "..archive" as a parent
    traversal and silently refuses a real backup layout.
    """
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        mount = os.path.join(td, 'mount')
        inside = os.path.join(mount, '..archive', 'run')
        os.makedirs(inside)
        assert vi._contained(inside, mount) is True, \
            'a directory merely NAMED with two leading dots stays inside the mount'
        assert vi._contained(os.path.join(mount, os.pardir, 'elsewhere'), mount) is False, \
            'CONTROL: a real parent traversal is still an escape'


def test_the_synthesis_copy_lands_at_its_own_leaf_inside_the_run_directory(monkeypatch, tmp_path):
    """The leaf join, pinned on its own rather than by another arm's setup control.

    A sweep that reverts each source hunk and requires something to go red scored this change
    GUARDED, but the arm that went red was the CONTROL inside the refusal test — "the ordinary
    archive stopped working" — not the property. A reviewer pointed out that those two look
    identical from the outside, and only one of them is evidence about this change.

    So this arm states the positive fact directly: the synthesis is copied to a file named for its
    source, inside the run directory, and nothing is left at the bare directory path.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    syn = primary / 'vision' / 'SYNTHESIS_run.md'
    syn.write_text('the synthesis\n', encoding='utf-8')

    vi.archive(str(primary))

    run_dir = mount / 'archive' / 'source'
    landed = run_dir / 'SYNTHESIS_run.md'
    assert landed.is_file(), \
        'the synthesis must be copied to a leaf named for its source, not left to copy2 to choose'
    assert landed.read_text(encoding='utf-8') == 'the synthesis\n', 'and it must carry the bytes'
    assert sorted(p.name for p in run_dir.iterdir()) == ['SYNTHESIS_run.md', 'companions', 'companions.json'], \
        'nothing else may appear in the run directory'


def test_the_summary_does_not_claim_work_that_was_refused(monkeypatch, tmp_path, capsys):
    """Earlier review: the closing line reports success the run did not achieve.

    Every refusal added here prints its own warning and then falls through to one unconditional
    summary that says the manifest was copied and the primary was cleared. A reader who sees the
    last line sees a clean archive. An unconditional success message is the same defect class as a
    guard that cannot fail: it carries no information, because it is printed either way.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    (primary / 'vision' / 'companions.json').write_text('[{"tc": "00:00:01"}]', encoding='utf-8')
    # A plain directory where the metadata leaf belongs: refused, with no symlink involved at all.
    (mount / 'archive' / 'source' / 'companions.json').mkdir(parents=True, exist_ok=True)

    vi.archive(str(primary))
    out = capsys.readouterr().out

    assert 'SKIP copy' in out, 'CONTROL: the metadata copy really was refused on this run'
    assert not (mount / 'archive' / 'source' / 'companions.json').is_file(), \
        'CONTROL: and no manifest file was produced'
    assert 'manifest copied' not in out, \
        'the summary must not report a manifest it refused to copy'


def test_the_summary_does_not_claim_a_cleared_primary_while_an_image_remains(monkeypatch, tmp_path,
                                                                            capsys):
    """The same line also asserts the primary was cleared, on a run that deliberately kept it."""
    primary, image, mount = _staged(tmp_path, monkeypatch, payload=b'the only copy')
    trap = mount / 'archive' / 'source' / 'companions' / 'fixture.jpg'
    trap.mkdir(parents=True, exist_ok=True)

    vi.archive(str(primary))
    out = capsys.readouterr().out

    assert image.exists(), 'CONTROL: the image really was kept on the primary'
    assert 'KEPT on primary' in out, 'CONTROL: and the run said so at the time'
    assert 'primary keeps/ cleared' not in out, \
        'the summary must not report a cleared primary while an image is still sitting in it'


def test_a_refusal_names_the_reason_it_actually_had(monkeypatch, tmp_path, capsys):
    """Earlier review: the refusal text named a cause that had not occurred.

    _file_destination_ok refuses for two different reasons — the destination escapes the mount, or
    something stands at the leaf that copy2 would write straight through. Both call sites printed
    "escapes the configured mount", so a refusal caused by the second sent a reader hunting for a
    mount problem that did not exist. The existing arms assert only that SOME refusal was printed,
    which is why the wrong reason survived them.

    Here the destination is squarely INSIDE the configured mount: nothing escapes anything. Only a
    directory is in the way.
    """
    primary, image, mount = _staged(tmp_path, monkeypatch)
    (primary / 'vision' / 'companions.json').write_text('[{"tc": "00:00:01"}]', encoding='utf-8')
    trap = mount / 'archive' / 'source' / 'companions.json'
    trap.mkdir(parents=True, exist_ok=True)

    vi.archive(str(primary))
    out = capsys.readouterr().out

    refusals = [ln for ln in out.splitlines() if 'companions.json' in ln and 'SKIP copy' in ln]
    assert refusals, 'CONTROL: the metadata copy really was refused on this run, with a line to read'
    assert not trap.is_file(), 'CONTROL: and no manifest file was produced'
    assert str(trap).startswith(str(mount)), \
        'CONTROL: the destination is inside the mount, so "escapes" would be a false statement'
    assert 'escapes the configured mount' not in refusals[0], (
        f'the refusal blamed an escape that did not happen: {refusals[0]!r}. The destination is '
        'inside the configured mount; what stopped the copy was a directory standing at the leaf')
    # Asserting the reason that DID fire, not merely the absence of the one that did not. A test
    # that only checks the old substring is gone passes against any replacement wording at all,
    # including one that names no reason.
    assert 'no usable destination' in refusals[0], (
        f'the refusal names no cause a reader can act on: {refusals[0]!r}')


@pytest.mark.parametrize("end", ["stop", "length", "downgrade"])
def test_interrupted_report_keeps_the_last_verdict(video, monkeypatch, capsys, end):
    path = video / "vision/crossmodal.json"
    old = '{"verdict":"suspicious"}'
    path.write_text(old)
    _reply(monkeypatch, "crossmodal", end)
    if end == "downgrade":
        monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: '{"verdict":"confirmed_poison"}')
    dump = json.dump

    def interrupt(record, stream, **kw):
        if end == "downgrade" and record["verdict"] == "confirmed_poison":
            return dump(record, stream, **kw)
        stream.write('{"ver')
        stream.flush()
        raise OSError("interrupted report")

    monkeypatch.setattr(json, "dump", interrupt)
    with pytest.raises((SystemExit, OSError)) as failure:
        vi.crossmodal(video)
    assert path.read_text() == old
    assert isinstance(failure.value, SystemExit) and failure.value.code == 2
    out, err = capsys.readouterr()
    assert "verdict=" not in out and "DOWNGRADED" not in out
    assert len(err.splitlines()) == 1 and path.name in err and "interrupted report" in err
    assert sorted(p.name for p in path.parent.iterdir()) == ["_temp", "crossmodal.json", "keeps"]


@pytest.mark.parametrize("end", ["stop", "length"])
@pytest.mark.parametrize("problem", ["directory", "unreadable", "rename"])
def test_report_path_error_is_one_line(video, monkeypatch, capsys, end, problem):
    path = video / "vision/crossmodal.json"
    _reply(monkeypatch, "crossmodal", end)
    if problem == "directory":
        path.mkdir()
        reason = "directory"
    else:
        path.write_text('{"verdict":"suspicious"}')
        if problem == "unreadable":
            path.chmod(0)
            reason = "Permission denied"
        else:
            def refuse(src, dst):
                assert os.path.dirname(src) == os.path.dirname(dst) == str(path.parent)
                assert os.fspath(dst) == str(path)
                with open(src) as staged:
                    assert json.load(staged)["verdict"] == ("clean" if end == "stop" else "unmeasured")
                raise OSError("rename failed\n::error::x ##[y]")
            monkeypatch.setattr(os, "replace", refuse)
            reason = r"rename failed\n::error::x ##\x5by]"
    monkeypatch.setattr(sys, "argv", [vi.__file__, "crossmodal", str(video)])
    with patch.object(sys, "excepthook"), pytest.raises(SystemExit) as exit_info:
        runpy.run_path(vi.__file__, run_name="__main__")
    out, err = capsys.readouterr()
    assert exit_info.value.code == 2 and out == ""
    assert len(err.splitlines()) == 1 and path.name in err and reason in err
    if problem == "directory":
        assert path.is_dir()
    else:
        path.chmod(0o600)
        assert path.read_text() == '{"verdict":"suspicious"}'


@pytest.mark.parametrize("stage,leaf", [
    ("gemma", "_temp/records.jsonl"), ("audit", "_temp/records_audited.jsonl"),
    ("reprune", "reprune_log.json"), ("crossmodal", "crossmodal.json"),
    ("gc", "companions.json"), ("gc", "reserve.json"), ("assemble", "synthesis_input.md"),
    ("extract", "_temp/manifest.json"), ("archive", "companions.json"),
])
@pytest.mark.parametrize("existing", [False, True], ids=["new", "replace"])
def test_report_publication(video, monkeypatch, stage, leaf, existing):
    if stage == "archive":
        video, _, mount = _staged(video, monkeypatch)
    if stage == "extract":
        (video / "source/input.mp4").touch()
        monkeypatch.setattr(vi, "_sh", lambda args: Mock(stderr=""))
    path = video / "vision" / leaf
    _reply(monkeypatch, stage, "stop")
    if existing:
        path.write_text("[]" if stage == "archive" else "earlier report")
        path.chmod(0o2640)
        earlier = path.stat()
    elif stage == "archive":      # without its list nothing moves
        path.unlink()
        with pytest.raises(SystemExit) as stopped:
            vi.archive(str(video))
        assert stopped.value.code == 2 and not path.exists() and not list(mount.rglob("*.jpg"))
        return
    assert getattr(vi, stage)(str(video)) in (None, 0)
    text = path.read_text()
    if stage == "assemble":
        assert "### [00:01] text" in text
    else:
        data = json.loads(text)
        if stage == "gemma":
            assert data["keep_reason"] == "ordinary"
        elif stage == "audit":
            assert data["audit"]["correct"] is False
        elif stage == "reprune":
            assert data == [{"frame": "f.jpg", "keep": False, "reason": "ordinary"}]
        elif stage == "crossmodal":
            assert data["verdict"] == "clean"
        else:
            assert data == []
    if existing:
        assert path.stat().st_mode == earlier.st_mode
        assert path.stat().st_ino != earlier.st_ino, "the earlier report was written in place"


def test_report_control_downgrade(video, monkeypatch, capsys):
    monkeypatch.setattr(vi, "_ollama_text_call", lambda prompt: '{"verdict":"confirmed_poison"}')
    assert vi.crossmodal(video) == 0
    assert json.loads((video / "vision/crossmodal.json").read_text())["verdict"] == "suspicious_topical_divergence_downgraded"
    lines = capsys.readouterr().out.splitlines()
    assert lines[0].startswith("crossmodal: verdict=confirmed_poison "), "the first line is the answer of the model"
    assert "DOWNGRADED" in lines[-1]


def test_nobody_else_can_read_a_private_report_while_it_is_written(video):
    path = video / "vision/crossmodal.json"
    path.write_text("earlier")
    path.chmod(0o600)
    with vi._report(str(path)) as fh:
        fh.write("{}")
        fh.flush()
        assert stat.S_IMODE(os.stat(fh.name).st_mode) == 0o600
    assert stat.S_IMODE(path.stat().st_mode) == 0o600 and path.read_text() == "{}"


def test_a_new_report_has_the_mode_that_open_gives(video):
    path, plain = video / "vision/crossmodal.json", video / "vision/plain"
    plain.write_text("")
    with vi._report(str(path)) as fh:
        fh.write("{}")
    assert path.stat().st_mode == plain.stat().st_mode, "others can no longer read a new report"


@pytest.mark.skipif(not hasattr(os, "getgroups"), reason="needs groups")
def test_the_group_of_a_report_stays(video):
    path = video / "vision/crossmodal.json"
    path.write_text("earlier")
    others = [group for group in os.getgroups() if group != path.stat().st_gid]
    if not others:
        pytest.skip("needs a user with a second group")
    os.chown(path, -1, others[0])
    path.chmod(0o640)
    with vi._report(str(path)) as fh:
        fh.write("{}")
    assert path.stat().st_gid == others[0] and stat.S_IMODE(path.stat().st_mode) == 0o640


def test_a_group_that_cannot_be_kept_keeps_the_earlier_report(video, monkeypatch, capsys):
    path = video / "vision/crossmodal.json"
    path.write_text("earlier")
    real = os.lstat

    def lstat(name, *args, **kwargs):
        found = real(name, *args, **kwargs)
        return os.stat_result([*found[:5], found.st_gid + 1, *found[6:10]]) if str(name) == str(path) else found

    monkeypatch.setattr(vi.os, "lstat", lstat)
    monkeypatch.setattr(vi.os, "chown", Mock(side_effect=PermissionError("not permitted")), raising=False)
    with pytest.raises(SystemExit) as stopped, vi._report(str(path)) as fh:
        fh.write("{}")
    assert stopped.value.code == 2 and path.read_text() == "earlier"
    assert "cannot publish" in capsys.readouterr().err
    assert not list(path.parent.glob("*.part"))


def test_a_link_with_a_slash_at_its_end_does_not_replace_a_file(video):
    path, real = video / "vision/crossmodal.json", video / "vision/elsewhere.json"
    real.write_text("not a report")
    path.symlink_to("elsewhere.json/")
    with pytest.raises(OSError):
        open(path, "w")
    with pytest.raises(SystemExit) as stopped, vi._report(str(path)) as fh:
        fh.write("{}")
    assert stopped.value.code == 2 and real.read_text() == "not a report"


def test_a_link_that_changes_in_between_replaces_nothing(video, monkeypatch):
    path, one, two = video / "vision/crossmodal.json", video / "one.json", video / "two.json"
    one.write_text("one")
    two.write_text("two")
    path.symlink_to(one)
    resolve = os.path.realpath

    def and_then_changed(name, *args, **kwargs):
        found = resolve(name, *args, **kwargs)
        if str(name) == str(path):
            path.unlink()
            path.symlink_to(two)
        return found

    monkeypatch.setattr(os.path, "realpath", and_then_changed)
    with pytest.raises(SystemExit) as stopped, vi._report(str(path)) as fh:
        fh.write("{}")
    assert stopped.value.code == 2 and (one.read_text(), two.read_text()) == ("one", "two")


@pytest.mark.parametrize("target", ["there", "missing"])
def test_a_report_that_is_a_link_stays_one(video, target):
    path, real = video / "vision/crossmodal.json", video / "elsewhere.json"
    if target == "there":
        real.write_text("earlier")
    path.symlink_to(real)
    with vi._report(str(path)) as fh:
        fh.write("{}")
    assert path.is_symlink() and real.read_text() == "{}"


def _report_refusal(stopped, capsys, shown, reason):
    out, err = capsys.readouterr()
    assert stopped.value.code == 2 and out == ""
    assert len(err.splitlines()) == 1 and "cannot publish" in err
    assert vi.display_value(shown) in err and reason in err


@pytest.mark.parametrize("change", ["existing", "missing", "parent", "hard link", "slash"])
def test_report_link_redirected_during_write(tmp_path, capsys, change):
    left, right = tmp_path / "left", tmp_path / "right"
    left.mkdir()
    right.mkdir()
    one, two = left / "result", right / "result"
    link = tmp_path / "report\n##[x]"
    parent = change == "parent"
    shown = str(link / "result" if parent else link)
    link.symlink_to("left" if parent else "left/result")
    missing = change in ("missing", "slash")
    if not missing:
        one.write_text("one")
        earlier = one.stat()
    if change == "hard link":
        two.hardlink_to(one)
    else:
        two.write_text("two")
    other = two.stat()
    target = "left/result/" if change == "slash" else "right" if parent else "right/result"
    with pytest.raises(SystemExit) as stopped, vi._report(shown) as fh:
        fh.write("new")
        fh.flush()
        assert os.path.samefile(os.path.dirname(fh.name), left)
        link.unlink()
        link.symlink_to(target)
    _report_refusal(stopped, capsys, shown, "slash" if change == "slash" else "changed")
    assert os.readlink(link) == target
    assert list(left.iterdir()) == ([] if missing else [one])
    if not missing:
        assert one.read_text() == "one" and os.path.samestat(earlier, one.stat())
    assert list(right.iterdir()) == [two] and os.path.samestat(other, two.stat())
    assert two.read_text() == ("one" if change == "hard link" else "two")


@pytest.mark.parametrize("kind", ["direct", "link", "chain"])
def test_report_missing_with_final_slash(tmp_path, capsys, kind):
    folder = tmp_path / "reports"
    folder.mkdir()
    link = folder / "report"
    shown = str(folder / "missing") + "/"
    if kind != "direct":
        link.symlink_to("missing/" if kind == "link" else "via")
        if kind == "chain":
            (folder / "via").symlink_to("missing/")
        shown = str(link)
    before = {p: os.readlink(p) for p in folder.iterdir()}
    with pytest.raises(SystemExit) as stopped, vi._report(shown):
        pytest.fail("the report was opened for writing")
    _report_refusal(stopped, capsys, shown, "slash")
    assert {p: os.readlink(p) for p in folder.iterdir()} == before


@pytest.mark.parametrize("existing", [False, True], ids=["appeared", "replaced"])
def test_report_destination_changed_during_write(tmp_path, capsys, existing):
    folder = tmp_path / "reports"
    folder.mkdir()
    path, target = folder / "report", folder / "target"
    path.symlink_to("target")
    if existing:
        target.write_text("earlier")
    with pytest.raises(SystemExit) as stopped, vi._report(str(path)) as fh:
        fh.write("new")
        other = folder / "other"
        other.write_text("another writer")
        other.replace(target)
        current = target.stat()
    _report_refusal(stopped, capsys, str(path), "changed")
    assert set(folder.iterdir()) == {path, target} and os.readlink(path) == "target"
    assert target.read_text() == "another writer" and os.path.samestat(current, target.stat())


@pytest.mark.parametrize("existing", [False, True], ids=["new", "private"])
def test_report_stable_relative_links(video, existing):
    root = video / "root"
    root.symlink_to(".")
    (video / "parent").symlink_to("vision/")
    link, target = video / "vision/report", video / "target"
    link.symlink_to("../via")
    (video / "via").symlink_to("target")
    if existing:
        target.write_text("old")
        target.chmod(0o600)
        (video / "alias").hardlink_to(target)
    with vi._report(str(root / "parent/report")) as fh:
        fh.write("new")
    assert target.read_text() == "new" and os.readlink(link) == "../via"
    assert root.is_symlink() and (video / "parent").is_symlink() and (video / "via").is_symlink()
    if existing:
        assert (video / "alias").read_text() == "old" and stat.S_IMODE(target.stat().st_mode) == 0o600


@pytest.mark.parametrize("audited", [False, True])
@pytest.mark.parametrize("answer", ["cut off", "failed", "no JSON", "turned down", "an error page"])
def test_gc_leaves_a_picture_if_the_first_answer_is_none(video, monkeypatch, capsys, answer, audited):
    shown = "ERROR 404 in the browser" if answer == "an error page" else "a person talking"
    text = "sorry" if answer == "no JSON" else json.dumps(dict(on_screen=shown, keep=False, keep_reason="ordinary"))
    reply = {"choices": [{"finish_reason": "length" if answer == "cut off" else "stop", "message": {"content": text}}]}
    monkeypatch.setattr(vi.urllib.request, "urlopen", Mock(
        side_effect=OSError("offline") if answer == "failed" else lambda *a, **kw: io.BytesIO(json.dumps(reply).encode())))
    vi.gemma(str(video))
    if audited:
        _reply(monkeypatch, "audit", "stop")
        vi.audit(str(video))
    capsys.readouterr()
    vi.gc(str(video))
    out = capsys.readouterr().out
    left = answer in ("cut off", "failed", "no JSON")
    assert (video / "vision/_temp/f.jpg").exists() is left, out
    assert ("1 not measured, left in _temp" in out) is left and f"deleted {int(not left)}" in out, out


def test_assemble_reads_utf_8_where_the_default_encoding_is_ascii(video):
    vision = video / "vision"
    (video / "source/transcript_clean.txt").write_text("caf\u00e9 one", encoding="utf-8")
    for name in ("companions.json", "reserve.json"):
        (vision / name).write_text(json.dumps([{"tc": "00:01", "note": "caf\u00e9"}], ensure_ascii=False), encoding="utf-8")
    env = {**os.environ, "LC_ALL": "C", "PYTHONUTF8": "0", "PYTHONCOERCECLOCALE": "0"}
    done = subprocess.run([sys.executable, vi.__file__, "assemble", str(video)], env=env, capture_output=True)
    assert done.returncode == 0, done.stderr
    assert "caf\u00e9 one" in (vision / "synthesis_input.md").read_text(encoding="utf-8")


def _first_answer(monkeypatch, video, text):
    reply = {"choices": [{"finish_reason": "stop", "message": {"content": text}}]}
    monkeypatch.setattr(vi.urllib.request, "urlopen",
                        Mock(side_effect=lambda *a, **kw: io.BytesIO(json.dumps(reply).encode())))
    vi.gemma(str(video))


@pytest.mark.parametrize("text, place", [
    ('{"on_screen": "a menu", "verbatim": "File Edit File', "_temp"),
    ('{"on_screen": "a menu", "verbatim": "File"}', "_temp"),
    ('{"on_screen": "a menu", "keep": null, "companion_score": 9}', "_temp"),
    ('{"on_screen": "a table", "keep": true}', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": "high"}', "_temp"),
    ('{"on_screen": "a table", "keep": true, "verbatim": "a b a b', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": 9, "verbatim": "a b a b', "keeps"),
    ('{"on_screen": "a table", "keep": true, "companion_score": 2, "verbatim": "a b a b', None),
    ('{"on_screen": "a menu", "keep": false, "verbatim": "a b a b', None),
    ('{"on_screen": "a menu", "keep": false}', None),
    ('{"on_screen": "a face", "keep": true, "companion_score": 0}', None),
    ('{"on_screen": "a face", "keep": true, "companion_score": 2}', None),
    ('{"on_screen": "ERROR codes of the pump", "keep": true, "companion_score": 9}', "keeps"),
    ('{"on_screen": "a table", "keep": true, "companion_score": "9/10", "verbatim": "a b a b', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": 9.5, "verbatim": "a b a b', "keeps"),
    ('{"on_screen": "a table", "keep": true, "verbatim": "a b", "companion_score": 9.', "_temp"),
    ('{"on_screen": "a table", "keep": true, "verbatim": "a b", "companion_score": 1', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": "9", "verbatim": "a b a b', "keeps"),
    ('{"on_screen": "a table", "keep": true, "companion_score": ' + "9" * 5000 + ', "verbatim": "a b a b', "_temp"),
    ('{"on_screen": "a menu", "keep": falsehood, "verbatim": "a b a b', "_temp"),
    ('{"on_screen": "a menu", "keep": "false", "companion_score": 9}', "_temp"),
    ('{"on_screen": "a table", "keep": "true", "companion_score": 9}', "_temp"),
    ('{"on_screen": "a menu", "keep": false, "undecided": "false"}', None),
    ('{"on_screen": "a table", "keep": true, "companion_score": 9, "undecided": true}', "keeps"),
    ('{"on_screen": "a table", "keep": true, "companion_score": true}', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": false}', "_temp"),
    ('{"on_screen": "a table", "keep": true, "companion_score": 1e999}', "_temp"),
    ('oops } {"on_screen": "a menu", "box": {"keep": false', "_temp"),
    ('oops } {"on_screen": "a menu", "keep": false, "verbatim": "a b a b', None),
    ('{"on_screen": "a menu", "keep": false', None),
], ids=["broken-no-decision", "no-decision", "null-decision", "no-score", "score-is-text", "broken-no-score",
        "broken-with-score", "broken-low-score", "broken-turned-down", "turned-down", "score-zero", "low-score",
        "error-text", "broken-score-of-ten", "broken-decimal-score", "broken-inside-decimal", "broken-inside-score", "broken-quoted-score",
        "broken-huge-score", "broken-other-word", "keep-is-text-false", "keep-is-text-true", "own-mark-turned-down",
        "own-mark-kept",
        "score-is-true", "score-is-false", "score-is-endless",
        "stray-brace-nested", "stray-brace-turned-down", "cut-behind-the-decision"])
def test_gc_deletes_only_a_picture_that_was_turned_down(video, monkeypatch, capsys, text, place):
    (video / "vision/keeps/f.jpg").unlink()
    _first_answer(monkeypatch, video, text)
    capsys.readouterr()
    vi.gc(str(video))
    out = capsys.readouterr().out
    found = [d for d in ("_temp", "keeps", "reserve") if list((video / "vision" / d).glob("*f.jpg"))]
    assert found == ([place] if place else []), out
    assert ("1 not measured, left in _temp" in out) is (place == "_temp"), out
    assert f"deleted {int(place is None)}" in out and f"SAVED {int(place == 'keeps')} " in out, out


def test_crossmodal_reads_a_screen_that_shows_an_error(video, monkeypatch):
    rows = [dict(idx=1, ts=1, tc="00:01", frame="f.jpg", on_screen="ERROR 404 in the browser", keep_reason="page"),
            dict(idx=2, ts=2, tc="00:02", frame="g.jpg", on_screen="ERROR: offline", keep_reason="CALL_FAIL")]
    (video / "vision/_temp/records.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    request = _reply(monkeypatch, "crossmodal", "stop")
    vi.crossmodal(str(video))
    sent = request.call_args[0][0].data.decode()
    assert "ERROR 404 in the browser" in sent and "offline" not in sent
    report = json.loads((video / "vision/crossmodal.json").read_text())
    assert "undecided" not in report, "that mark is for pictures, not for this report"


def test_crossmodal_leaves_out_the_failed_picture_and_not_the_one_with_the_same_text(video, monkeypatch):
    rows = [dict(idx=1, ts=1, tc="00:01", frame="f.jpg", on_screen="ERROR: offline", keep_reason="page"),
            dict(idx=2, ts=2, tc="00:02", frame="g.jpg", on_screen="ERROR: offline", keep_reason="CALL_FAIL")]
    (video / "vision/_temp/records.jsonl").write_text("".join(json.dumps(row) + "\n" for row in rows))
    request = _reply(monkeypatch, "crossmodal", "stop")
    assert vi.crossmodal(str(video)) == 0
    sent = request.call_args[0][0].data.decode()
    assert "[00:01] ERROR: offline" in sent and "[00:02]" not in sent


@pytest.mark.parametrize("raw", ["", " \n", "The picture shows a slide.", "{}", '{"keep":null}', '{"keep":"no"}', '{"keep_reason":"a slide"}',
                                 '{"on_screen":"a slide","verb'], ids=repr)
def test_reprune_keeps_a_picture_without_a_usable_answer(video, monkeypatch, capsys, raw):
    """It was deleted, though nothing had said that it no longer qualifies."""
    monkeypatch.setattr(vi, "_gemma_call", lambda path: raw)
    assert vi.reprune(str(video)) is None
    assert (video / "vision/keeps/f.jpg").read_bytes() == b"x"
    assert json.loads((video / "vision/reprune_log.json").read_text()) == [{"frame": "f.jpg", "keep": True, "reason": "no usable answer→KEPT"}]
    out = capsys.readouterr().out
    assert "  KEEP 'f.jpg': no usable answer→KEPT\n" in out or "  KEEP f.jpg: no usable answer→KEPT\n" in out
    assert "reprune: 1 kept, 0 dropped (from 1; 1 errored→kept)" in out


@pytest.mark.parametrize("raw, kept, reason", [
    ('{"keep":false,"keep_reason":"a face"}', False, "a face"), ('{"keep":false}', False, ""),
    ('{"on_screen":"a face","keep":false,"companion', False, "SALVAGED"),
    ('{"keep":false,"keep_reason":"PARSE_FAIL"}', False, "PARSE_FAIL"), ('{"keep":false,"undecided":true}', False, ""),
    ('{"keep":true,"companion_score":8,"keep_reason":"a slide"}', True, "a slide"), ('{"keep":true,"keep_reason":"a slide"}', True, "a slide")])
def test_control_reprune_follows_an_answer(video, monkeypatch, capsys, raw, kept, reason):
    monkeypatch.setattr(vi, "_gemma_call", lambda path: raw)
    assert vi.reprune(str(video)) is None
    assert (video / "vision/keeps/f.jpg").exists() is kept
    assert json.loads((video / "vision/reprune_log.json").read_text()) == [{"frame": "f.jpg", "keep": kept, "reason": reason}]
    assert "; 0 errored→kept)" in capsys.readouterr().out
