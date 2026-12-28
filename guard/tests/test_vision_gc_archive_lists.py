"""The companion lists name pictures that are really in place, and archive publishes against the list it read."""
import hashlib
import json
import os
import pathlib
import shutil
import signal
import subprocess
import sys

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
    assert "[00:02] f2.jpg NOT SAVED picture missing" in out and "[00:03] f3.jpg NOT SAVED picture missing" in out
    assert "gc: 2 of 3 chosen pictures were not saved and are not listed" in out


def test_a_second_run_keeps_both_lists(video, two_kept, capsys):
    vi.gc(video)
    before = listed(video), listed(video, "reserve.json")
    assert vi.gc(video) in (None, 0)
    assert (listed(video), listed(video, "reserve.json")) == before and "NOT SAVED" not in capsys.readouterr().out
    assert [r["file"] for r in before[0]] == names(video) and [r["file"] for r in before[1]] == names(video, "reserve")


def test_a_kept_picture_that_vanished_is_not_taken_for_an_archived_one(video, two_kept, capsys):
    vi.gc(video)
    gone, other = names(video)
    (video / "vision/keeps" / gone).unlink()
    assert vi.gc(video) == 2
    assert [r["file"] for r in listed(video)] == [other] and "NOT SAVED picture missing" in capsys.readouterr().out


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
    copy = vi.shutil.copy2

    def one_fails(src, dst):
        if str(src).endswith("f1.jpg"):
            pathlib.Path(dst).write_bytes(b"cut")
            raise OSError(28, "No space left on device")
        return copy(src, dst)

    monkeypatch.setattr(vi, "_order_companions", lambda c: sorted(c, key=lambda r: r["ts"]))
    monkeypatch.setattr(vi.shutil, "copy2", one_fails)
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    assert "[00:01] f1.jpg NOT SAVED" in out and "No space left on device" in out
    assert [r["tc"] for r in listed(video)] == ["00:02"] and (video / "vision/_temp/f1.jpg").exists()
    assert "gc: 1 of 3 chosen pictures were not saved and are not listed" in out
    assert not list((video / "vision").glob("*/*.part"))


def test_a_picture_that_cannot_be_deleted_is_named(video, monkeypatch, capsys):
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, minutes: (1, 1, len(rows), 1))
    monkeypatch.setattr(vi, "RESERVE_EXTRA", 0)
    monkeypatch.setattr(vi.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    kept = {n for n in ("f1.jpg", "f2.jpg", "f3.jpg") if (video / "vision/_temp" / n).exists()}
    assert len(kept) == 3 and all(any(n in line for line in out.splitlines() if "NOT DELETED" in line) for n in kept)
    assert out.count("NOT DELETED") == 3 and "Permission denied" in out and "deleted 0" in out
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
    """Such a list has no file names and no hashes, and its pictures are only at the backup."""
    vi.gc(video)
    vi.archive(str(video))
    path = video / "vision/companions.json"
    old = [{k: v for k, v in r.items() if k not in ("file", "sha256")} for r in listed(video)]
    path.write_text(json.dumps(old))
    assert vi.gc(video) in (None, 0)
    assert listed(video) == [dict(r, file=os.path.basename(r["backup_path"])) for r in old]


def test_a_row_carries_the_hash_of_its_picture(video, two_kept):
    vi.gc(video)
    for name, folder in (("companions.json", "keeps"), ("reserve.json", "reserve")):
        for row in listed(video, name):
            data = (video / "vision" / folder / row["file"]).read_bytes()
            assert row["sha256"] == hashlib.sha256(data).hexdigest()


def test_a_backup_path_without_its_picture_is_not_trusted(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    lost = listed(video)[0]
    os.unlink(lost["backup_path"])
    assert vi.gc(video) == 2
    assert [r["file"] for r in listed(video)] == [r["file"] for r in listed(video) if r["file"] != lost["file"]]
    assert len(listed(video)) == 1 and "NOT SAVED picture missing" in capsys.readouterr().out


def test_a_backup_that_cannot_be_seen_keeps_its_rows(video, two_kept, backup):
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    backup.parent.rename(backup.parent.with_name("unplugged"))
    assert vi.gc(video) in (None, 0) and listed(video) == before


def test_a_picture_that_is_back_keeps_its_backup_path_while_the_backup_has_it(video, two_kept, backup):
    vi.gc(video)
    fresh = listed(video)
    vi.archive(str(video))
    before = listed(video)
    (video / "vision/keeps").mkdir(exist_ok=True)
    shutil.copy(before[0]["backup_path"], video / "vision/keeps")
    assert vi.gc(video) in (None, 0) and listed(video) == before
    with open(before[0]["backup_path"], "wb") as fh:
        fh.write(b"another picture")
    assert vi.gc(video) in (None, 0) and listed(video) == [fresh[0], before[1]]


def test_a_picture_put_back_with_other_bytes_does_not_replace_the_one_at_the_backup(video, two_kept, backup, capsys):
    """A copy that was cut off: gc must not take its hash into the row, or archive writes it over the good one."""
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    good, name = before[0]["backup_path"], before[0]["file"]
    data = pathlib.Path(good).read_bytes()
    (video / "vision/keeps").mkdir(exist_ok=True)
    (video / "vision/keeps" / name).write_bytes(data[:4])
    capsys.readouterr()
    assert vi.gc(video) in (None, 0) and listed(video) == before
    assert f"{name} is not the picture that its row lists at the backup" in capsys.readouterr().out
    vi.archive(str(video))
    assert pathlib.Path(good).read_bytes() == data and names(video) == [name] and listed(video) == before


def test_gc_says_that_the_row_of_an_archived_picture_has_an_empty_hash(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    rows[0]["sha256"] = ""
    (video / "vision/companions.json").write_text(json.dumps(rows))
    capsys.readouterr()
    assert vi.gc(video) == 2 and listed(video) == rows[1:]
    assert "NOT SAVED picture missing, its row has an empty SHA-256" in capsys.readouterr().out


@pytest.mark.parametrize("gone", [False, True])
def test_a_picture_with_other_bytes_gets_no_path_to_the_earlier_one(video, two_kept, backup, gone):
    """With nothing good at the backup the picture that is here is the one to list, without a path."""
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    copy, name = pathlib.Path(before[0]["backup_path"]), before[0]["file"]
    copy.unlink() if gone else copy.write_bytes(b"a third picture")
    (video / "vision/keeps").mkdir(exist_ok=True)
    (video / "vision/keeps" / name).write_bytes(b"other bytes")
    assert vi.gc(video) in (None, 0)
    row = listed(video)[0]
    assert "backup_path" not in row and row["sha256"] == hashlib.sha256(b"other bytes").hexdigest()


def test_a_new_picture_of_the_same_name_still_replaces_the_one_at_the_backup(video, two_kept, backup):
    """It comes from _temp, so it was made again on purpose."""
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    temp = video / "vision/_temp"
    (temp / f"f{int(before[0]['tc'][-2:])}.jpg").write_bytes(b"made again")
    assert vi.gc(video) in (None, 0) and "backup_path" not in listed(video)[0]
    vi.archive(str(video))
    assert pathlib.Path(before[0]["backup_path"]).read_bytes() == b"made again" and names(video) == []


def test_a_list_that_is_a_pipe_does_not_stop_the_reader(video):
    path = video / "vision/companions.json"
    os.mkfifo(path)
    code = "import sys, vision_ingest as vi; print(vi._earlier_rows(sys.argv[1], 'x'))"
    ran = subprocess.run([sys.executable, "-c", code, str(path)], cwd=os.path.dirname(vi.__file__),
                         capture_output=True, text=True, timeout=60)
    assert ran.stdout.strip() == "{}", ran.stderr


def test_the_command_exits_2_when_a_picture_is_missing(video):
    for picture in (video / "vision/_temp").glob("*.jpg"):
        picture.unlink()
    ran = subprocess.run([sys.executable, vi.__file__, "gc", str(video)], capture_output=True, text=True, timeout=60)
    assert ran.returncode == 2 and "NOT SAVED picture missing" in ran.stdout, ran.stderr


@pytest.mark.parametrize("bad", [{}, {"tc": None}, {"tc": 5}, {"tc": ""}, {"tc": "  "}, {"tc": "00:02", "file": ""},
                                 {"tc": "00:02", "file": None}, {"tc": "00:02", "file": ".jpg"},
                                 {"tc": "00:02", "file": "f2.png"}, {"tc": "00:02", "file": "../f2.jpg"},
                                 {"tc": "00:02", "file": "f2\0.jpg"}, {"tc": "00:02", "file": "f2\ud800.jpg"}],
                         ids=["no time", "null", "a number", "empty", "blank", "empty file", "null file", "only an ending",
                              "no picture", "another folder", "a zero byte", "no name for a file"])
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


def test_a_list_that_changed_meanwhile_is_not_overwritten(video, two_kept, backup, monkeypatch, capsys):
    vi.gc(video)
    path = video / "vision/companions.json"
    pictures = names(video)
    copy, done = vi.shutil.copy2, []

    def and_then_the_list_changes(src, dst):
        copy(src, dst)
        if not done:
            path.write_text("[]\n")
        done.append(dst)

    monkeypatch.setattr(vi.shutil, "copy2", and_then_the_list_changes)
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    assert stopped.value.code == 2 and "changed" in capsys.readouterr().err
    assert path.read_text() == "[]\n"
    assert names(video) == pictures and len(pictures) == 2


@pytest.mark.parametrize("shape", ["a directory", "unreadable"])
def test_archive_stops_before_the_first_copy_if_the_list_cannot_be_read(video, two_kept, backup, monkeypatch, capsys, shape):
    vi.gc(video)
    path = video / "vision/companions.json"
    if shape == "a directory":
        path.unlink()
        path.mkdir()
    else:
        if os.geteuid() == 0:
            pytest.skip("root reads every file")
        path.chmod(0)
    pictures = names(video)
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    assert stopped.value.code == 2 and "companions.json" in capsys.readouterr().err
    assert names(video) == pictures and not list(backup.rglob("*.jpg"))


def test_another_picture_of_the_same_name_gets_no_backup_path(video, two_kept, backup, capsys):
    """The row names one picture, the backup holds other bytes under its name."""
    vi.gc(video)
    row = listed(video)[0]
    (video / "vision/keeps" / row["file"]).write_bytes(b"another one")
    vi.archive(str(video))
    first, second = listed(video)
    assert "backup_path" not in first and "backup_path" in second
    assert "archive: 1 of 2 listed pictures have no backup path" in capsys.readouterr().out


def test_an_old_file_at_the_backup_is_not_taken_for_a_row_without_a_hash(video, backup, capsys):
    """Without a hash only a picture that this run copied and compared counts."""
    (backup / "companions").mkdir(parents=True)
    (backup / "companions/00m01_s9_f1.jpg").write_bytes(b"from somewhere")
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "00:01"}, {"tc": "00:01", "file": "00m01_s9_f1.jpg"}]))
    vi.archive(str(video))
    assert not any("backup_path" in r for r in listed(video))
    assert "archive: 2 of 2 listed pictures have no backup path" in capsys.readouterr().out


def test_two_pictures_of_one_time_name_neither(video, backup):
    """A row of an earlier version names only a time, so two pictures of that time cannot be told apart."""
    keeps = video / "vision/keeps"
    keeps.mkdir()
    for name in ("00m01_s8_f2.jpg", "00m01_s9_f1.jpg"):
        (keeps / name).write_bytes(name.encode())
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "00:01"}, {"tc": "00:01"}]))
    vi.archive(str(video))
    assert not any("backup_path" in r for r in listed(video)) and names(video) == ["00m01_s8_f2.jpg", "00m01_s9_f1.jpg"]


def test_a_failed_copy_takes_an_older_backup_path_back(video, two_kept, backup, monkeypatch):
    vi.gc(video)
    vi.archive(str(video))
    row = listed(video)[0]
    (video / "vision/keeps").mkdir(exist_ok=True)
    shutil.copy(row["backup_path"], video / "vision/keeps")
    copy = vi.shutil.copy2
    monkeypatch.setattr(vi.shutil, "copy2", lambda a, b: (copy(a, b), str(b).endswith(".jpg") and open(b, "wb").write(b"bad")))
    vi.archive(str(video))
    first, second = listed(video)
    assert "backup_path" not in first and "backup_path" in second and names(video) == [row["file"]]


def test_a_backup_that_was_replaced_loses_its_path(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    first, second = listed(video)
    with open(first["backup_path"], "wb") as fh:
        fh.write(b"another picture")
    capsys.readouterr()
    vi.archive(str(video))
    now = listed(video)
    assert "backup_path" not in now[0] and now[1] == second
    assert "archive: 1 of 2 listed pictures have no backup path" in capsys.readouterr().out


@pytest.mark.parametrize("same_length", [False, True])
def test_a_copy_that_is_not_verified_gets_no_backup_path(video, two_kept, backup, monkeypatch, capsys, same_length):
    vi.gc(video)
    copy, done = vi.shutil.copy2, []

    def damaged(src, dst):
        copy(src, dst)
        done.append(str(dst))
        if "_f1.jpg" in str(dst) or "_f2.jpg" in str(dst) or "_f3.jpg" in str(dst):
            with open(dst, "r+b" if same_length else "ab") as fh:
                fh.write(b"P" if same_length else b"damage")

    monkeypatch.setattr(vi.shutil, "copy2", damaged)
    vi.archive(str(video))
    assert len(names(video)) == 2 and not any("backup_path" in r for r in listed(video))
    assert [os.path.basename(p) for p in done if p.endswith(".jpg")] == names(video)
    assert capsys.readouterr().out.count("HASH MISMATCH") == 2


def test_a_time_inside_a_longer_time_is_no_match(video, backup):
    """Lists of an earlier version carry no file name: "05:00" is no part of "105:00"."""
    keeps = video / "vision/keeps"
    keeps.mkdir()
    (keeps / "105m00_s9_f2.jpg").write_bytes(b"late")
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "05:00"}, {"tc": "105:00"}]))
    vi.archive(str(video))
    early, late = listed(video)
    assert "backup_path" not in early and late["backup_path"].endswith("/105m00_s9_f2.jpg")


def test_a_list_that_changed_leaves_the_pictures_for_the_next_run(video, backup, monkeypatch):
    """A row of an earlier version gets its path only in the run that copies its picture."""
    keeps, path = video / "vision/keeps", video / "vision/companions.json"
    keeps.mkdir()
    (keeps / "00m01_s9_f1.jpg").write_bytes(b"one")
    path.write_text(json.dumps([{"tc": "00:01"}]))
    copy = vi.shutil.copy2
    monkeypatch.setattr(vi.shutil, "copy2", lambda a, b: (copy(a, b), path.write_text(json.dumps([{"tc": "00:01", "on_screen": "x"}]))))
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    assert stopped.value.code == 2 and names(video) == ["00m01_s9_f1.jpg"]
    monkeypatch.setattr(vi.shutil, "copy2", copy)
    vi.archive(str(video))
    assert listed(video) == [{"tc": "00:01", "on_screen": "x", "backup_path": str(backup / "companions/00m01_s9_f1.jpg")}]
    assert names(video) == []


def test_gc_drops_a_row_whose_picture_was_replaced_at_the_backup(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    first, second = listed(video)
    with open(first["backup_path"], "wb") as fh:
        fh.write(b"another picture")
    assert vi.gc(video) == 2
    assert listed(video) == [second] and "NOT SAVED picture missing" in capsys.readouterr().out


@pytest.mark.parametrize("shape", ["unreadable", "a directory"])
def test_a_chosen_picture_without_a_hash_is_named_and_not_listed(video, two_kept, monkeypatch, capsys, shape):
    monkeypatch.setattr(vi, "_order_companions", lambda c: sorted(c, key=lambda r: r["ts"]))
    picture = video / "vision/_temp/f1.jpg"
    if shape == "a directory":
        picture.unlink()
        picture.mkdir()
    elif os.geteuid() == 0:
        pytest.skip("root reads every file")
    else:
        picture.chmod(0)
    assert vi.gc(video) == 2
    out = capsys.readouterr().out
    assert [r["tc"] for r in listed(video)] == ["00:02"] and "[00:01] f1.jpg NOT SAVED" in out and "SAVED 1 companions" in out
    if shape == "unreadable":
        picture.chmod(0o600)      # it never left _temp
        assert vi.gc(video) in (None, 0)
        assert [r["sha256"] for r in listed(video)] == [hashlib.sha256(b"picture %d" % i).hexdigest() for i in (1, 2)]


@pytest.mark.skipif(os.geteuid() == 0, reason="root searches every folder")
def test_a_backup_folder_that_cannot_be_searched_keeps_its_rows(video, two_kept, backup):
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    (backup / "companions").chmod(0)
    try:
        assert vi.gc(video) in (None, 0) and listed(video) == before
    finally:
        (backup / "companions").chmod(0o700)


def test_archive_takes_back_the_path_of_a_picture_that_is_gone(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    first, second = listed(video)
    os.unlink(first["backup_path"])
    capsys.readouterr()
    vi.archive(str(video))
    now = listed(video)
    assert "backup_path" not in now[0] and now[1] == second
    assert "archive: 1 of 2 listed pictures have no backup path" in capsys.readouterr().out


def test_one_of_two_pictures_of_a_time_names_neither(video, backup, monkeypatch):
    keeps = video / "vision/keeps"
    keeps.mkdir()
    for name in ("00m01_s8_f2.jpg", "00m01_s9_f1.jpg"):
        (keeps / name).write_bytes(name.encode())
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "00:01"}, {"tc": "00:01"}]))
    copy = vi.shutil.copy2
    monkeypatch.setattr(vi.shutil, "copy2", lambda a, b: (copy(a, b), str(b).endswith("f2.jpg") and open(b, "wb").write(b"bad")))
    vi.archive(str(video))
    assert names(video) == ["00m01_s8_f2.jpg", "00m01_s9_f1.jpg"] and not any("backup_path" in r for r in listed(video))


def test_an_empty_hash_is_not_the_missing_hash_of_an_earlier_version(video, two_kept, backup):
    vi.gc(video)
    rows = listed(video)
    rows[0]["sha256"] = None
    (video / "vision/companions.json").write_text(json.dumps(rows))
    vi.archive(str(video))
    first, second = listed(video)
    assert "backup_path" not in first and "backup_path" in second
    assert names(video) == [first["file"]]        # no row vouches for the copy


def test_a_list_that_is_a_pipe_does_not_stop_archive(video, two_kept, backup, capsys):
    vi.gc(video)
    path = video / "vision/companions.json"
    path.unlink()
    os.mkfifo(path)

    def too_long(*_):
        pytest.fail("archive waits for the pipe")

    before = signal.signal(signal.SIGALRM, too_long)
    signal.alarm(20)
    try:
        with pytest.raises(SystemExit) as stopped:
            vi.archive(str(video))
    finally:
        signal.alarm(0)
        signal.signal(signal.SIGALRM, before)
    assert stopped.value.code == 2 and "companions.json" in capsys.readouterr().err and len(names(video)) == 2


def test_an_older_picture_at_the_backup_shares_the_time(video, backup):
    keeps = video / "vision/keeps"
    keeps.mkdir()
    (keeps / "00m01_s9_f1.jpg").write_bytes(b"one")
    (backup / "companions").mkdir(parents=True)
    (backup / "companions/00m01_s8_f2.jpg").write_bytes(b"older")
    (video / "vision/companions.json").write_text(json.dumps([{"tc": "00:01"}, {"tc": "00:01"}]))
    vi.archive(str(video))
    assert names(video) == ["00m01_s9_f1.jpg"] and not any("backup_path" in r for r in listed(video))


@pytest.mark.parametrize("archived", [False, True])
def test_a_picture_that_is_not_the_one_of_its_row_stays_here(video, two_kept, backup, capsys, archived):
    """It is not copied over a good backup, and it is not deleted."""
    vi.gc(video)
    if archived:
        vi.archive(str(video))
    before = listed(video)
    name, keeps = before[0]["file"], video / "vision/keeps"
    keeps.mkdir(exist_ok=True)
    (keeps / name).write_bytes(b"another one")
    capsys.readouterr()
    vi.archive(str(video))
    out = capsys.readouterr().out
    there = backup / "companions" / name
    assert (keeps / name).read_bytes() == b"another one" and names(video) == [name]
    assert any(name in line and "KEPT on primary" in line for line in out.splitlines())
    if archived:
        assert hashlib.sha256(there.read_bytes()).hexdigest() == before[0]["sha256"] and listed(video) == before
    else:
        assert not there.exists() and "backup_path" not in listed(video)[0] and "backup_path" in listed(video)[1]


def test_a_copy_that_turns_bad_before_the_list_is_written_is_not_the_only_one(video, two_kept, backup, monkeypatch, capsys):
    vi.gc(video)
    name = listed(video)[0]["file"]
    report, there = vi._report, backup / "companions" / name

    def and_then_it_turns_bad(path):
        if there.exists():
            there.write_bytes(b"bad")
        return report(path)

    monkeypatch.setattr(vi, "_report", and_then_it_turns_bad)
    vi.archive(str(video))
    assert names(video) == [name] and "backup_path" not in listed(video)[0] and "backup_path" in listed(video)[1]
    assert any(name in line and "KEPT on primary" in line for line in capsys.readouterr().out.splitlines())


def archived_and_back(video):
    """Two archived pictures, the first one lies in keeps again."""
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    (video / "vision/keeps").mkdir(exist_ok=True)
    shutil.copy(rows[0]["backup_path"], video / "vision/keeps")
    return rows


def test_a_good_backup_path_stays_if_the_picture_is_not_copied_again(video, two_kept, backup, monkeypatch):
    rows = archived_and_back(video)
    usable = vi._file_destination_ok
    monkeypatch.setattr(vi, "_file_destination_ok", lambda p, m: not p.endswith(".jpg") and usable(p, m))
    vi.archive(str(video))
    assert listed(video) == rows and names(video) == [rows[0]["file"]]


def test_a_failed_copy_takes_the_path_of_a_row_without_a_hash_back(video, two_kept, backup, monkeypatch):
    rows = archived_and_back(video)
    old = [{"tc": r["tc"], "backup_path": r["backup_path"]} for r in rows]
    (video / "vision/companions.json").write_text(json.dumps(old))
    copy = vi.shutil.copy2
    monkeypatch.setattr(vi.shutil, "copy2", lambda a, b: (copy(a, b), str(b).endswith(".jpg") and open(b, "wb").write(b"bad")))
    vi.archive(str(video))
    first, second = listed(video)
    assert "backup_path" not in first and second["backup_path"] == rows[1]["backup_path"]
    assert names(video) == [rows[0]["file"]]


def test_a_copy_that_cannot_be_read_when_the_list_is_written_is_not_the_only_one(video, two_kept, backup, monkeypatch, capsys):
    rows = archived_and_back(video)
    monkeypatch.setattr(vi, "_sha256_of", lambda path: None)
    capsys.readouterr()
    vi.archive(str(video))
    assert names(video) == [rows[0]["file"]]
    assert any(rows[0]["file"] in line and "KEPT on primary" in line for line in capsys.readouterr().out.splitlines())


def other_records(video, change=" and more"):
    """The same frames read again: names, times and scores stay, the text and with it the stamp of the records change."""
    path = video / "vision/_temp/records.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    for row in rows:
        row["on_screen"] += change
    run = vi._run_id("t" * 32, rows)
    path.write_text("".join(json.dumps(dict(r, _run=run)) + "\n" for r in rows))


def picture_source(name):
    """The frame of a kept picture: its name is time, score and frame."""
    return name.split("_", 2)[2]


def everything(video):
    """Every file under vision/ with its bytes, the lock files apart."""
    return {str(p.relative_to(video)): p.read_bytes() for p in sorted((video / "vision").rglob("*"))
            if p.is_file() and "lock" not in p.name}


@pytest.mark.parametrize("folder,name", [("keeps", "companions.json"), ("reserve", "reserve.json")])
@pytest.mark.parametrize("hashed", [True, False])
def test_a_picture_of_other_records_is_not_taken_for_the_missing_one(video, two_kept, capsys, folder, name, hashed):
    """It has the right name, and the list of the other records names it. gc stops, and a second run says the same."""
    vi.gc(video)
    path = video / "vision" / name
    if not hashed:
        path.write_text(json.dumps([{k: v for k, v in r.items() if k != "sha256"} for r in listed(video, name)]))
    other_records(video)
    held = names(video, folder)
    for keep in {"keeps", "reserve"} - {folder}:      # the pictures of the other folder are fresh ones, ready to move
        for picture in names(video, keep):
            (video / "vision/_temp" / picture_source(picture)).write_bytes(b"fresh")
        shutil.rmtree(video / "vision" / keep)
        (video / "vision" / keep).mkdir()
    before = everything(video)
    for _ in range(2):
        with pytest.raises(SystemExit) as stopped:
            vi.gc(video)
        err = capsys.readouterr().err
        assert stopped.value.code == 2 and everything(video) == before
        assert all(n in err for n in held) and "other records" in err and "no picture was moved" in err


def test_a_run_that_was_cut_off_is_completed_although_a_list_of_other_records_is_there(video, two_kept):
    """The pictures had moved, the list had not been written: their bytes are not those that the old list names."""
    vi.gc(video)
    old = {n: (video / "vision" / n).read_bytes() for n in ("companions.json", "reserve.json")}
    other_records(video)
    for keep in ("keeps", "reserve"):
        for picture in (video / "vision" / keep).glob("*.jpg"):
            picture.write_bytes(b"new " + picture.read_bytes())
    assert vi.gc(video) in (None, 0)
    for keep, name, count in (("keeps", "companions.json", 2), ("reserve", "reserve.json", 1)):
        rows = listed(video, name)
        assert sorted(r["file"] for r in rows) == names(video, keep) and len(rows) == count
        assert all("and more" in r["on_screen"] for r in rows) and (video / "vision" / name).read_bytes() != old[name]
        for r in rows:
            data = (video / "vision" / keep / r["file"]).read_bytes()
            assert data.startswith(b"new ") and r["sha256"] == hashlib.sha256(data).hexdigest()


def test_a_new_picture_replaces_the_one_of_other_records(video, two_kept):
    vi.gc(video)
    other_records(video)
    for i in (1, 2, 3):
        (video / f"vision/_temp/f{i}.jpg").write_bytes(b"new picture %d" % i)
    assert vi.gc(video) in (None, 0)
    for keep, name, count in (("keeps", "companions.json", 2), ("reserve", "reserve.json", 1)):
        assert len(listed(video, name)) == count
        for row in listed(video, name):
            data = (video / "vision" / keep / row["file"]).read_bytes()
            assert data.startswith(b"new") and row["sha256"] == hashlib.sha256(data).hexdigest()
            assert "and more" in row["on_screen"]
    assert not list((video / "vision/_temp").glob("*.jpg"))


def swapped_records(video):
    """Read again, and the picture of the reserve now scores best: one companion falls into the reserve.
    Gives the new name of the one that went up, and the unchanged names of the one that fell and the one that stays."""
    path = video / "vision/_temp/records.jsonl"
    rows = [json.loads(line) for line in path.read_text().splitlines()]
    spare = listed(video, "reserve.json")[0]["tc"]
    for row in rows:
        row["companion_score"] += row["tc"] == spare
    run = vi._run_id("t" * 32, rows)
    path.write_text("".join(json.dumps(dict(r, _run=run)) + "\n" for r in rows))
    order = [vi._kept_name(r) for r in vi._order_companions(rows)]
    up, stays, down = order
    assert up not in names(video) + names(video, "reserve") and {stays, down} == set(names(video))      # the case is there
    return up, stays, down


def test_a_picture_of_other_records_in_the_other_folder_is_seen_too(video, two_kept, capsys):
    """The companion of the other records is a reserve now. Its picture lies in keeps/, where it no longer belongs."""
    vi.gc(video)
    up, stays, down = swapped_records(video)
    for picture in (up, stays):
        (video / "vision/_temp" / picture_source(picture)).write_bytes(b"fresh")
    before = everything(video)
    for _ in range(2):
        with pytest.raises(SystemExit) as stopped:
            vi.gc(video)
        err = capsys.readouterr().err
        assert stopped.value.code == 2 and everything(video) == before
        assert down in err and "other records" in err and "no picture was moved" in err


def test_an_old_picture_in_the_other_folder_does_not_stop_a_run_that_has_its_own(video, two_kept):
    """The same change of places, but the pictures had moved before the run was cut off."""
    vi.gc(video)
    up, stays, down = swapped_records(video)
    for keep, picture in (("reserve", down), ("keeps", up), ("keeps", stays)):
        (video / "vision" / keep / picture).write_bytes(b"new " + picture.encode())
    assert vi.gc(video) in (None, 0)
    assert [r["file"] for r in listed(video, "reserve.json")] == [down]
    assert sorted(r["file"] for r in listed(video)) == sorted([up, stays])


@pytest.mark.parametrize("folder", ["keeps", "reserve"])
def test_a_folder_that_cannot_be_made_stops_gc_before_the_first_move(video, two_kept, capsys, folder):
    (video / "vision" / folder).write_text("a file is in the way")
    with pytest.raises(SystemExit) as stopped:
        vi.gc(video)
    assert stopped.value.code == 2
    err = capsys.readouterr().err
    assert err.startswith("gc: ") and folder in err and "no picture was moved" in err
    assert sorted(p.name for p in (video / "vision/_temp").glob("*.jpg")) == ["f1.jpg", "f2.jpg", "f3.jpg"]
    assert not (video / "vision/companions.json").exists()


@pytest.mark.parametrize("depth", ["run", "companions"])
def test_a_folder_that_cannot_be_made_stops_archive_before_the_first_copy(video, two_kept, backup, capsys, depth):
    vi.gc(video)
    before = listed(video), names(video)
    blocked = backup if depth == "run" else backup / "companions"
    blocked.parent.mkdir(parents=True)
    blocked.write_text("a file is in the way")
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    err = capsys.readouterr().err
    assert stopped.value.code == 2 and err.startswith("archive: ") and "no picture was moved" in err
    assert (listed(video), names(video)) == before


def test_archive_moves_no_picture_without_a_list(video, two_kept, backup, capsys):
    """At the backup nothing would say what they show, and gc would not find them again."""
    vi.gc(video)
    (video / "vision/companions.json").unlink()
    held = names(video)
    with pytest.raises(SystemExit) as stopped:
        vi.archive(str(video))
    err = capsys.readouterr().err
    assert stopped.value.code == 2 and "companions.json is missing" in err and "gc <root>" in err
    assert names(video) == held and not list(backup.rglob("*.jpg"))
    assert vi.gc(video) in (None, 0)
    vi.archive(str(video))
    assert all("backup_path" in r for r in listed(video)) and names(video) == []


def test_archive_takes_no_picture_of_a_folder_with_a_similar_name(video, two_kept, backup):
    """Brackets in the name of the run are letters, not a pattern: `run[1]` is not `run1`."""
    vi.gc(video)
    root, beside = video.with_name("run[1]"), video.with_name("run1")
    shutil.move(video, beside)
    held = names(beside)
    (root / "vision/keeps").mkdir(parents=True)
    (beside / "vision/SYNTHESIS_x.md").write_text("of the other run")
    vi.archive(str(root))
    assert names(beside) == held and len(held) == 2
    assert not list(backup.parent.rglob("*.jpg")) and not list(backup.parent.rglob("SYNTHESIS_*"))


def test_extract_clears_no_folder_with_a_similar_name(video, monkeypatch):
    """`extract` empties its own _temp first. That of `run1` is not its own, and neither is the film of `run1`."""
    root, beside = video.with_name("run[1]"), video.with_name("run1")
    shutil.move(video, beside)
    for run in (root, beside):
        (run / "source").mkdir(parents=True)
        (run / "source/film.mp4").write_bytes(b"film")
    (root / "vision/_temp").mkdir(parents=True)
    (root / "vision/_temp/old.jpg").write_bytes(b"old")
    called = []

    def stop(args):
        called.append(args)
        raise RuntimeError("far enough")

    monkeypatch.setattr(vi, "_sh", stop)
    with pytest.raises(RuntimeError, match="far enough"):
        vi.extract(str(root))
    assert str(root / "source/film.mp4") in called[0] and not (root / "vision/_temp/old.jpg").exists()
    assert sorted(p.name for p in (beside / "vision/_temp").glob("*.jpg")) == ["f1.jpg", "f2.jpg", "f3.jpg"]


def test_reprune_reads_no_folder_with_a_similar_name(video, two_kept, capsys):
    vi.gc(video)
    root, beside = video.with_name("run[1]"), video.with_name("run1")
    shutil.move(video, beside)
    (root / "vision/keeps").mkdir(parents=True)
    vi.reprune(str(root))
    assert "reprune: no keeps" in capsys.readouterr().out and len(names(beside)) == 2


def test_archive_without_pictures_and_without_a_list_still_copies_the_synthesis(video, backup):
    (video / "vision/SYNTHESIS_x.md").write_text("text")
    vi.archive(str(video))
    assert (backup / "SYNTHESIS_x.md").read_text() == "text"


# --- a second look at findings that had been turned down (2026-12-27) ---

@pytest.mark.parametrize("left", [0, 1])
def test_a_picture_that_no_row_names_stays_here(video, two_kept, backup, capsys, left):
    """The list is the only record of what the backup holds: without a row nobody finds the picture there."""
    vi.gc(video)
    here, path = names(video), video / "vision/companions.json"
    data = {n: (video / "vision/keeps" / n).read_bytes() for n in here}
    rows = [r for r in listed(video) if r["file"] in here[:left]]
    path.write_text(json.dumps(rows))
    vi.archive(str(video))
    out = capsys.readouterr().out
    assert {p.name: p.read_bytes() for p in (backup / "companions").glob("*.jpg")} == data      # copied all the same
    assert names(video) == here[left:] and [r["file"] for r in listed(video)] == here[:left]
    assert all(f"no row of companions.json can be matched to {n} — KEPT on primary" in out for n in here[left:])
    assert f"moved {left} companions" in out and "RETAINED" in out


def test_archive_works_with_the_list_that_it_compares(video, two_kept, backup, monkeypatch):
    """Another list was there for a moment, after the first look and until the first copy."""
    vi.gc(video)
    path = video / "vision/companions.json"
    whole, rows, look, copy = path.read_bytes(), listed(video), vi._bytes_of, shutil.copy2
    swapped = []

    def look_then_swap(p):
        data = look(p)
        if str(p) == str(path) and not swapped:
            swapped.append(True)
            path.write_text("[]")
        return data

    def swap_back_then_copy(src, dst, **more):
        if len(swapped) == 1:
            swapped.append(True)
            path.write_bytes(whole)
        return copy(src, dst, **more)

    monkeypatch.setattr(vi, "_bytes_of", look_then_swap)
    monkeypatch.setattr(vi.shutil, "copy2", swap_back_then_copy)
    vi.archive(str(video))
    assert len(swapped) == 2 and [r["file"] for r in listed(video)] == [r["file"] for r in rows]
    assert all("backup_path" in r for r in listed(video))


def test_gc_keeps_the_backup_paths_when_archive_could_not_delete(video, two_kept, backup, monkeypatch):
    vi.gc(video)
    with monkeypatch.context() as m:
        m.setattr(vi.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
        with pytest.raises(PermissionError):
            vi.archive(str(video))
    before = listed(video)
    assert all("backup_path" in r for r in before) and len(names(video)) == 2
    assert vi.gc(video) in (None, 0) and listed(video) == before


@pytest.mark.parametrize("marked", [False, True])
def test_gc_takes_a_list_without_a_stamp_only_for_records_without_a_run(video, two_kept, backup, capsys, marked):
    """Both came with the same version. A list that has no stamp says nothing about records that have a run."""
    records = video / "vision/_temp/records.jsonl"
    if not marked:
        rows = [json.loads(line) for line in records.read_text().splitlines()]
        records.write_text("".join(json.dumps({k: v for k, v in r.items() if k != "_run"}) + "\n" for r in rows))
    vi.gc(video)
    vi.archive(str(video))
    done = listed(video)
    old = [{k: v for k, v in r.items() if k not in ("file", "sha256", "_records_sha256")} for r in done]
    (video / "vision/companions.json").write_text(json.dumps(old))
    if marked:
        assert vi.gc(video) == 2 and listed(video) == [] and "NOT SAVED picture missing" in capsys.readouterr().out
        return
    assert vi.gc(video) in (None, 0)
    assert listed(video) == [{k: v for k, v in r.items() if k != "sha256"} for r in done]
    vi.archive(str(video))                       # takes the list: every row has the stamp again
    assert [r["backup_path"] for r in listed(video)] == [r["backup_path"] for r in done]


@pytest.mark.parametrize("empty", ["", None])
def test_gc_does_not_trust_a_row_with_an_empty_hash(video, two_kept, backup, capsys, empty):
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    rows[0]["sha256"] = empty
    (video / "vision/companions.json").write_text(json.dumps(rows))
    with open(rows[0]["backup_path"], "wb") as fh:
        fh.write(b"another picture")
    assert vi.gc(video) == 2 and listed(video) == rows[1:]
    assert "NOT SAVED picture missing" in capsys.readouterr().out


def without_a_run(root):
    """Records of an earlier version."""
    records = root / "vision/_temp/records.jsonl"
    rows = [json.loads(line) for line in records.read_text().splitlines()]
    records.write_text("".join(json.dumps({k: v for k, v in r.items() if k != "_run"}) + "\n" for r in rows))


@pytest.mark.parametrize("first", [False, True])
def test_a_row_without_a_stamp_does_not_replace_one_with_a_stamp(video, two_kept, backup, first):
    without_a_run(video)
    vi.gc(video)
    vi.archive(str(video))
    good = listed(video)
    odd = {"tc": good[0]["tc"], "backup_path": str(backup / "companions/gone" / good[0]["file"])}
    (backup / "companions/gone").mkdir()
    (video / "vision/companions.json").write_text(json.dumps([odd] + good if first else good + [odd]))
    assert vi.gc(video) in (None, 0) and listed(video) == good


def test_gc_completes_a_row_that_names_only_the_time(video, two_kept, backup, capsys):
    """archive takes such a row and adds the path. gc prints the score and the text of every row."""
    without_a_run(video)
    vi.gc(video)
    whole = listed(video)
    (video / "vision/companions.json").write_text(json.dumps([{"tc": r["tc"]} for r in whole]))
    vi.archive(str(video))
    paths = [r["backup_path"] for r in listed(video)]
    assert names(video) == [] and vi.gc(video) in (None, 0)
    assert listed(video) == [{**{k: v for k, v in r.items() if k != "sha256"}, "backup_path": p} for r, p in zip(whole, paths)]
    assert whole[0]["on_screen"] in capsys.readouterr().out


def test_an_old_backup_path_does_not_vouch_for_a_new_copy(video, backup, tmp_path, capsys):
    """Two pictures of one time: the row can mean either. Its old path has the name of one of them."""
    keeps, before = video / "vision/keeps", tmp_path / "before"
    keeps.mkdir()
    before.mkdir()
    for name in ("00m01_s8_f2.jpg", "00m01_s9_f1.jpg"):
        (keeps / name).write_bytes(name.encode())
    (before / "00m01_s9_f1.jpg").write_bytes(b"another picture")
    row = {"tc": "00:01", "backup_path": str(before / "00m01_s9_f1.jpg")}
    (video / "vision/companions.json").write_text(json.dumps([row]))
    vi.archive(str(video))
    assert names(video) == ["00m01_s8_f2.jpg", "00m01_s9_f1.jpg"] and listed(video) == [row]
    assert capsys.readouterr().out.count("KEPT on primary") == 2


def test_a_list_that_was_not_there_is_not_read_again(video, backup, monkeypatch):
    (video / "vision/SYNTHESIS_x.md").write_text("text")
    path, look, seen = video / "vision/companions.json", vi._bytes_of, []

    def look_then_write(p):
        data = look(p)
        if str(p) == str(path) and not seen:
            seen.append(True)
            path.write_text("[{")
        return data

    monkeypatch.setattr(vi, "_bytes_of", look_then_write)
    monkeypatch.setattr(vi, "_archive_files", lambda *a: seen.append(a[6:]))
    vi.archive(str(video))
    assert seen == [True, ([], None)]


@pytest.mark.parametrize("known", [False, True])
def test_another_picture_at_the_backup_is_not_written_over(video, two_kept, backup, capsys, known):
    """Only a row with the hash of the new picture says that the other one may go."""
    vi.gc(video)
    name, other = names(video)
    (backup / "companions").mkdir(parents=True, exist_ok=True)
    (backup / "companions" / name).write_bytes(b"another picture")
    data = (video / "vision/keeps" / name).read_bytes()
    if not known:
        (video / "vision/companions.json").write_text("[]")
    vi.archive(str(video))
    out = capsys.readouterr().out
    assert (backup / "companions" / name).read_bytes() == (data if known else b"another picture")
    assert names(video) == ([] if known else [name, other])
    assert (f"another picture has the name {name} at the backup, not copied — KEPT on primary" in out) is not known


def test_a_new_picture_is_listed_after_a_run_that_could_not_write_its_list(video, two_kept, backup, monkeypatch, capsys):
    """The new one had already left _temp, and the next run took it for a damaged copy of the one at the backup."""
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    good, name = pathlib.Path(before[0]["backup_path"]), before[0]["file"]
    (video / "vision/_temp" / f"f{int(before[0]['tc'][-2:])}.jpg").write_bytes(b"made again")
    dump = vi.json.dump

    def full(*_, **__):
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(vi.json, "dump", full)
    with pytest.raises((OSError, SystemExit)):
        vi.gc(video)
    monkeypatch.setattr(vi.json, "dump", dump)
    assert listed(video) == before
    assert vi.gc(video) in (None, 0)
    row = listed(video)[0]
    assert row["file"] == name and row["sha256"] == hashlib.sha256(b"made again").hexdigest() and "backup_path" not in row
    vi.archive(str(video))
    assert good.read_bytes() == b"made again" and names(video) == []
    assert not list((video / "vision/_temp").glob("*.jpg"))


def test_a_row_that_stays_keeps_all_its_fields(video, two_kept, backup):
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    rows[0].update(note="shown in the talk", on_screen="corrected by hand")
    (video / "vision/companions.json").write_text(json.dumps(rows))
    (video / "vision/keeps").mkdir(exist_ok=True)
    (video / "vision/keeps" / rows[0]["file"]).write_bytes(b"cut")
    assert vi.gc(video) in (None, 0) and listed(video) == rows


def test_gc_says_when_the_picture_at_the_backup_cannot_be_checked(video, two_kept, backup, capsys):
    """Nobody should delete the one in place on the word of a list alone."""
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    (video / "vision/keeps").mkdir(exist_ok=True)
    (video / "vision/keeps" / before[0]["file"]).write_bytes(b"cut")
    capsys.readouterr()
    assert vi.gc(video) in (None, 0) and "cannot be checked" not in capsys.readouterr().out
    backup.parent.rename(backup.parent.with_name("unplugged"))
    assert vi.gc(video) in (None, 0) and listed(video) == before
    assert "cannot be checked now, so delete neither" in capsys.readouterr().out


def test_gc_stops_at_an_empty_hash_with_another_picture_at_the_backup(video, two_kept, backup, capsys):
    """Its own hash in the row would let archive write the cut one over the good one."""
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    good, name = pathlib.Path(rows[0]["backup_path"]), rows[0]["file"]
    data, rows[0]["sha256"] = good.read_bytes(), ""
    (video / "vision/companions.json").write_text(json.dumps(rows))
    (video / "vision/keeps").mkdir(exist_ok=True)
    kept = video / "vision/keeps" / name
    kept.write_bytes(data[:4])
    with pytest.raises(SystemExit) as stopped:
        vi.gc(video)
    assert stopped.value.code == 2 and f"the row of {name} has an empty SHA-256" in capsys.readouterr().err
    vi.archive(str(video))
    assert good.read_bytes() == data and kept.read_bytes() == data[:4]
    (video / "vision/companions.json").write_text(json.dumps(rows))
    kept.write_bytes(data)      # the same picture: nothing can go wrong
    assert vi.gc(video) in (None, 0) and listed(video)[0]["sha256"] == hashlib.sha256(data).hexdigest()


def test_gc_names_a_row_whose_picture_is_no_longer_chosen(video, two_kept, backup, monkeypatch, capsys):
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    capsys.readouterr()
    assert vi.gc(video) in (None, 0) and "is not chosen now" not in capsys.readouterr().out
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, minutes: (1, 1, len(rows), 1))
    monkeypatch.setattr(vi, "RESERVE_EXTRA", 0)
    vi.gc(video)
    after, out = listed(video), capsys.readouterr().out
    gone, = [r["file"] for r in before if r not in after]
    assert f"{gone} was listed before and is not chosen now" in out


def test_a_picture_that_cannot_leave_temp_is_listed_and_named(video, two_kept, monkeypatch, capsys):
    monkeypatch.setattr(vi.os, "remove", lambda p: (_ for _ in ()).throw(PermissionError(13, "Permission denied")))
    assert vi.gc(video) == 2 and capsys.readouterr().out.count("NOT DELETED") == 3
    assert [r["file"] for r in listed(video)] == names(video)
    monkeypatch.undo()
    monkeypatch.setattr(vi, "_companion_cap", lambda rows, minutes: (2, 2, len(rows), 2))
    assert vi.gc(video) in (None, 0) and not list((video / "vision/_temp").glob("*.jpg"))


@pytest.mark.parametrize("cut", [False, True])
def test_a_picture_that_is_back_beside_a_row_without_a_hash(video, two_kept, backup, capsys, cut):
    """Rows of an earlier version have none: the same picture completes its row, another one changes nothing."""
    vi.gc(video)
    vi.archive(str(video))
    rows = listed(video)
    good, name, digest = pathlib.Path(rows[0]["backup_path"]), rows[0]["file"], rows[0].pop("sha256")
    data = good.read_bytes()
    (video / "vision/companions.json").write_text(json.dumps(rows))
    (video / "vision/keeps").mkdir(exist_ok=True)
    (video / "vision/keeps" / name).write_bytes(data[:4] if cut else data)
    capsys.readouterr()
    assert vi.gc(video) in (None, 0)
    out = capsys.readouterr().out
    assert listed(video)[0] == (rows[0] if cut else dict(rows[0], sha256=digest)) and ("delete neither" in out) == cut
    vi.archive(str(video))
    assert good.read_bytes() == data and names(video) == ([name] if cut else [])


@pytest.mark.skipif(os.geteuid() == 0, reason="root reads every file")
def test_a_picture_that_is_back_and_cannot_be_read_costs_no_row(video, two_kept, backup, capsys):
    vi.gc(video)
    vi.archive(str(video))
    before = listed(video)
    (video / "vision/keeps").mkdir(exist_ok=True)
    kept = video / "vision/keeps" / before[0]["file"]
    kept.write_bytes(b"cut")
    kept.chmod(0)
    capsys.readouterr()
    assert vi.gc(video) in (None, 0) and listed(video) == before
    assert f"{before[0]['file']} cannot be read, and the row stays as it is" in capsys.readouterr().out


def test_an_archive_that_was_cut_off_does_not_cost_the_only_good_copy(video, two_kept, backup):
    """It had copied the picture, but the list does not say so, and then the one in place is damaged."""
    vi.gc(video)
    row = listed(video)[0]
    kept, copy = video / "vision/keeps" / row["file"], backup / "companions" / row["file"]
    copy.parent.mkdir(parents=True)
    data = kept.read_bytes()
    copy.write_bytes(data)
    kept.write_bytes(data[:4])
    assert vi.gc(video) in (None, 0) and listed(video)[0] == dict(row, backup_path=str(copy))
    vi.archive(str(video))
    assert copy.read_bytes() == data and kept.read_bytes() == data[:4]


def test_the_reserve_list_is_kept_in_the_same_way(video, two_kept, backup):
    vi.gc(video)
    rows = listed(video, "reserve.json")
    kept, copy = video / "vision/reserve" / rows[0]["file"], backup / "spare" / rows[0]["file"]
    copy.parent.mkdir(parents=True)
    shutil.copy(kept, copy)
    rows[0]["backup_path"] = str(copy)
    (video / "vision/reserve.json").write_text(json.dumps(rows))
    kept.write_bytes(b"cut")
    assert vi.gc(video) in (None, 0) and listed(video, "reserve.json") == rows
