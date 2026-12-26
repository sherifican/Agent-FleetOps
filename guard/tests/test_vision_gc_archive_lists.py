"""The companion lists name pictures that are really in place, and archive publishes against the list it read."""
import json
import os

import pytest
import vision_ingest as vi


@pytest.fixture
def video(tmp_path):
    root = tmp_path / "video"
    work = root / "vision/_temp"
    work.mkdir(parents=True)
    rows = [dict(idx=i, ts=i, tc=f"00:0{i}", frame=f"f{i}.jpg", src="scene", on_screen=f"text {i} " + "abc"[i - 1] * 40,
                 verbatim="", keep=True, companion_score=9, keep_reason="") for i in (1, 2, 3)]
    run = vi._run_id("t" * 32, rows)
    for row in rows:
        row["_run"] = run
        (work / row["frame"]).write_bytes(b"picture %d" % row["idx"])
    (work / "records.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows))
    return root


def names(root, folder="keeps"):
    return sorted(p.name for p in (root / "vision" / folder).glob("*.jpg"))


def listed(root, name="companions.json"):
    return json.loads((root / "vision" / name).read_text())


@pytest.fixture
def two_kept(monkeypatch):
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, minutes: (2, 2, len(rows), 2))


def test_control_every_picture_is_there(video, two_kept, capsys):
    assert vi.gc(video) in (None, 0)
    rows, spare = listed(video), listed(video, "reserve.json")
    assert sorted(r["file"] for r in rows) == names(video) and len(rows) == 2
    assert [r["file"] for r in spare] == names(video, "reserve") and len(spare) == 1
    assert "NOT SAVED" not in capsys.readouterr().out


def test_a_missing_picture_is_named_and_not_listed(video, two_kept, monkeypatch, capsys):
    monkeypatch.setattr(vi, "_order_companions", lambda c: sorted(c, key=lambda r: r["ts"]))
    (video / "vision/_temp/f2.jpg").unlink()
    (video / "vision/_temp/f3.jpg").unlink()
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    assert [r["tc"] for r in listed(video)] == ["00:01"] and listed(video, "reserve.json") == []
    assert "[00:02] NOT SAVED picture missing" in out and "[00:03] NOT SAVED picture missing" in out
    assert "gc: 2 of 3 chosen pictures were not saved and are not listed" in out


def test_a_second_run_keeps_both_lists(video, two_kept, capsys):
    vi.gc(video)
    before = listed(video), listed(video, "reserve.json")
    assert vi.gc(video) in (None, 0)
    assert (listed(video), listed(video, "reserve.json")) == before and "NOT SAVED" not in capsys.readouterr().out


@pytest.mark.parametrize("name", ["companions.json", "reserve.json"])
def test_no_picture_moves_if_a_list_cannot_be_written(video, two_kept, name, capsys):
    (video / "vision" / name).mkdir()
    with pytest.raises(SystemExit) as stopped:
        vi.gc(video)
    assert stopped.value.code == 2 and name in capsys.readouterr().err
    assert sorted(p.name for p in (video / "vision/_temp").glob("*.jpg")) == ["f1.jpg", "f2.jpg", "f3.jpg"]
    other, = {"companions.json", "reserve.json"} - {name}
    assert names(video) == [] and not (video / "vision" / other).exists()
    assert not list((video / "vision").glob("*.part"))


def test_a_move_that_fails_is_named_and_the_rest_goes_on(video, two_kept, monkeypatch, capsys):
    move = vi.shutil.move

    def one_fails(src, dst):
        if str(src).endswith("f1.jpg"):
            raise OSError(28, "No space left on device")
        return move(src, dst)

    monkeypatch.setattr(vi, "_order_companions", lambda c: sorted(c, key=lambda r: r["ts"]))
    monkeypatch.setattr(vi.shutil, "move", one_fails)
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    assert "[00:01] NOT SAVED" in out and "No space left on device" in out
    assert [r["tc"] for r in listed(video)] == ["00:02"] and (video / "vision/_temp/f1.jpg").exists()
    assert "gc: 1 of 3 chosen pictures were not saved and are not listed" in out


def test_a_picture_that_cannot_be_deleted_is_named(video, monkeypatch, capsys):
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, minutes: (1, 1, len(rows), 1))
    monkeypatch.setattr(vi, "RESERVE_EXTRA", 0)
    monkeypatch.setattr(vi.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    assert out.count("NOT DELETED") == 2 and "Permission denied" in out and "deleted 0" in out
    assert len(listed(video)) == 1


@pytest.fixture
def backup(tmp_path, monkeypatch):
    mount = tmp_path / "mount"
    monkeypatch.setattr(vi, "BACKUP_MOUNT", str(mount))
    monkeypatch.setattr(vi, "BACKUP_ROOT", str(mount / "archive"))
    monkeypatch.setattr(vi.os.path, "ismount", lambda p: p == str(mount))
    return mount / "archive/video"


def test_control_archive_adds_the_backup_path(video, two_kept, backup):
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    assert [r["backup_path"] for r in rows] == [str(backup / "companions" / r["file"]) for r in rows]
    assert json.loads((backup / "companions.json").read_text()) == rows


def test_gc_after_archive_keeps_the_archived_rows(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    assert vi.gc(video) in (None, 0)
    assert listed(video) == before and "NOT SAVED" not in capsys.readouterr().out


def test_gc_keeps_the_archived_rows_of_an_earlier_version(video, two_kept, backup):
    """Such a list has no file names, and its pictures are only at the backup."""
    vi.gc(video)
    vi.archive(str(video))
    path = video / "vision/companions.json"
    old = [{k: v for k, v in r.items() if k != "file"} for r in listed(video)]
    path.write_text(json.dumps(old))
    assert vi.gc(video) in (None, 0) and listed(video) == old


@pytest.mark.parametrize("bad", [{}, {"tc": None}, {"tc": 5}], ids=["no time", "null", "a number"])
def test_archive_checks_the_rows_before_the_first_copy(video, two_kept, backup, capsys, bad):
    vi.gc(video)
    rows = listed(video)
    rows[1] = dict({k: v for k, v in rows[1].items() if k != "tc"}, **bad)
    text = json.dumps(rows)
    (video / "vision/companions.json").write_text(text)
    pictures = names(video)
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    err = capsys.readouterr().err
    assert stopped.value.code == 2 and "companions.json" in err and "gc <root>" in err
    assert names(video) == pictures and not list(backup.rglob("*.jpg"))
    assert (video / "vision/companions.json").read_text() == text


@pytest.mark.parametrize("change", ["other text", "appeared"])
def test_a_list_that_changed_meanwhile_is_not_overwritten(video, two_kept, backup, monkeypatch, capsys, change):
    vi.gc(video)
    path = video / "vision/companions.json"
    first = path.read_text()
    if change == "appeared":
        path.unlink()
    copy, done = vi.shutil.copy2, []

    def and_then_the_list_changes(src, dst):
        copy(src, dst)
        if not done:
            path.write_text("[]\n" if change == "other text" else first)
        done.append(dst)

    monkeypatch.setattr(vi.shutil, "copy2", and_then_the_list_changes)
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    assert stopped.value.code == 2 and "changed" in capsys.readouterr().err
    assert path.read_text() == ("[]\n" if change == "other text" else first)
    if change == "appeared":            # a later run finds the pictures at the backup and completes the list
        monkeypatch.setattr(vi.shutil, "copy2", copy)
        vi.archive(str(video))
        assert all(os.path.isfile(r["backup_path"]) for r in listed(video))


def test_a_copy_that_is_not_verified_gets_no_backup_path(video, two_kept, backup, monkeypatch):
    vi.gc(video)
    copy = vi.shutil.copy2

    def damaged(src, dst):
        copy(src, dst)
        if "_f1.jpg" in str(dst) or "_f2.jpg" in str(dst) or "_f3.jpg" in str(dst):
            with open(dst, "ab") as fh:
                fh.write(b"damage")

    monkeypatch.setattr(vi.shutil, "copy2", damaged)
    vi.archive(str(video))
    assert len(names(video)) == 2 and not any("backup_path" in r for r in listed(video))


def test_a_time_inside_a_longer_time_is_no_match(video, backup):
    """Lists of an earlier version carry no file name: "05:00" is no part of "105:00"."""
    keeps = video / "vision/keeps"
    keeps.mkdir()
    (keeps / "105m00_s9_f2.jpg").write_bytes(b"late")
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "05:00"}, {"tc": "105:00"}]))
    vi.archive(str(video))
    early, late = listed(video)
    assert "backup_path" not in early and late["backup_path"].endswith("/105m00_s9_f2.jpg")
