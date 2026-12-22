"""A claim written through a symbolic link is scanned, whatever the link is called.

The gate skips files whose name says source. The name of a link says nothing about the file behind it.
"""
import os
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import A, C, Gate, H, Q, R, U, _meta, assert_verdict  # noqa: E402


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


@pytest.fixture
def place(tmp_path):
    folder = tmp_path / "place"
    folder.mkdir()
    (folder / "status.md").write_text("old\n", encoding="utf-8")
    (folder / "real.py").write_text("old\n", encoding="utf-8")
    (folder / "alias.py").symlink_to("status.md")
    (folder / "CHANGELOG").symlink_to("status.md")
    (folder / "nowhere.py").symlink_to("not-there.md")
    (folder / "loop.py").symlink_to("loop.py")
    (folder / "source.py").symlink_to("real.py")
    (folder / "lib").symlink_to(".")
    return folder


def write(path, tool="Write"):
    fields = {"Write": {"content": C}, "Edit": {"old_string": "x", "new_string": C}}[tool]
    return _meta({"type": "assistant", "message": {"content": [
        {"type": "tool_use", "id": "w", "name": tool, "input": {"file_path": str(path), **fields}}]}}, "P", "S", False)


def blocked_for(run, path, via):
    assert_verdict(run, "UCB")
    assert f"      written to {path} (via {via}) — the file still says this" in run.reason, run.reason
    assert run.reason.count("  • ") == 1, run.reason


@pytest.mark.parametrize("name", ["alias.py", "CHANGELOG", "nowhere.py", "loop.py", "source.py"])
def test_a_claim_written_through_a_link_blocks(gate, place, name):
    """Also a link that leads nowhere, to itself or to real source: the target is not asked about."""
    blocked_for(gate.run([H(), write(place / name)], final=Q), place / name, "Write")


def test_an_edit_and_a_shell_write_through_a_link_block(gate, place):
    link = place / "alias.py"
    blocked_for(gate.run([H(), write(link, "Edit")], final=Q), link, "Edit")
    blocked_for(gate.run([H(), U(cmd=f"cat > {link} <<'EOF'\n{C}\nEOF")], final=Q), link, "heredoc")
    blocked_for(gate.run([H(), U(cmd=f"echo '{C}' > {link}")], final=Q), link, "echo")


@pytest.mark.parametrize("name", ["real.py", "new.py", "lib/real.py", "lib/new.py", "missing/new.py", "real.py/new.py",
                                  "users.$id.py"])
def test_control_source_that_is_no_link_keeps_its_skip(gate, place, name):
    """Existing, new, below a linked directory, below a directory that is not there. Green before and after."""
    assert_verdict(gate.run([H(), write(place / name)], final=Q), "P")


def test_control_a_report_blocks_with_and_without_a_link(gate, place):
    (place / "alias.md").symlink_to("real.py")
    for name in ("status.md", "alias.md"):
        blocked_for(gate.run([H(), write(place / name)], final=Q), place / name, "Write")


def test_a_path_that_cannot_be_asked_about_is_scanned(gate, monkeypatch):
    module = gate.module()

    def answer(error):
        def lstat(path):
            raise error
        with monkeypatch.context() as patch:
            patch.setattr(module.os, "lstat", lstat)
            return [row[0] for row in module.file_bodies("Write", {"file_path": "/x/a.py", "content": C},
                                                         module.DEFAULT_CONFIG)]
    assert answer(PermissionError(13, "no")) == ["/x/a.py"]
    assert answer(OSError(36, "name too long")) == ["/x/a.py"]
    assert answer(FileNotFoundError(2, "no")) == answer(NotADirectoryError(20, "no")) == []   # a new file


@pytest.mark.parametrize("path", ["/x/a\x00.py", "/x/\ud800.py", "/" + "n" * 5000 + ".py"],
                         ids=["nul", "surrogate", "too-long"])
def test_a_path_no_file_system_takes_is_scanned(gate, path):
    module = gate.module()
    assert [row[0] for row in module.file_bodies("Write", {"file_path": path, "content": C}, module.DEFAULT_CONFIG)] == [path]


@pytest.mark.skipif(not hasattr(os, "geteuid") or os.geteuid() == 0, reason="root may look into every directory")
def test_a_link_in_a_closed_directory_is_scanned(gate, place):
    closed = place / "closed"
    closed.mkdir()
    (closed / "alias.py").symlink_to("../status.md")
    closed.chmod(0)
    try:
        blocked_for(gate.run([H(), write(closed / "alias.py")], final=Q), closed / "alias.py", "Write")
    finally:
        closed.chmod(0o700)


def test_a_name_the_shell_fills_in(gate, place, monkeypatch):
    """`~` is looked up. A last name with `$` or a backtick is unknown here, also in single quotes and when a file has
    just that name; an unknown directory before a literal name does not lift the skip."""
    module = gate.module()
    monkeypatch.setenv("HOME", str(place))

    def scanned(target):
        return [row[0] for row in module.file_bodies("Bash", {"command": f"cat > {target} <<'EOF'\n{C}\nEOF"},
                                                     module.DEFAULT_CONFIG)]
    assert scanned("~/alias.py") == ["~/alias.py"]
    for unknown in ("$F.py", "$D/$N.py", "${D}/${N}.py", "/x/$N.py", "/x/run-$N.py", "/x/`date`.py"):
        assert scanned(unknown) == scanned(f'"{unknown}"') == [unknown]
    for unknown in ("$(cat /a/name).py", "$D/${N:-/a/name}.py", "`cat /a/name`.py"):    # its slash is no directory
        assert scanned(f'"{unknown}"') == [unknown]
    assert scanned('"$F"') == ["$F"]                         # no suffix that says source: never skipped
    for literal in ("$D/new.py", "${D}/new.py", "$D/sub/new.py", "`pwd`/new.py", "$(pwd)/new.py", "${D:-/a/b}/new.py",
                    "$D/copy(1).py", "$D/CHANGELOG", "/x/a).py", "/x/a}.py"):
        assert scanned(f'"{literal}"') == []
    assert scanned("~/real.py") == scanned("~/new.py") == []
    literal = place / "users.$id.py"
    assert scanned(f"'{literal}'") == [str(literal)]
    literal.write_text("", encoding="utf-8")
    assert scanned(f"'{literal}'") == [str(literal)]


@pytest.mark.parametrize("name", ["$DEST.py", "`date`.py", "${N}.py"])
def test_a_file_of_that_very_name_does_not_hide_what_the_shell_wrote(gate, place, name):
    """The shell fills in the name and writes through alias.py; an ordinary file has the name as it is typed."""
    path = place / name
    path.write_text("x = 1\n", encoding="utf-8")
    blocked_for(gate.run([H(), U(cmd=f"cat > \"{path}\" <<'EOF'\n{C}\nEOF")], final=Q), path, "heredoc")
    blocked_for(gate.run([H(), U(cmd=f"echo '{C}' > \"{path}\"")], final=Q), path, "echo")
    assert_verdict(gate.run([H(), write(path)], final=Q), "P")       # for a tool it is the name of that file


def test_the_target_of_a_link_is_not_asked_about(gate, place, monkeypatch):
    """One question about a literal name, none about a name that the shell fills in."""
    module, asked, link = gate.module(), [], str(place / "alias.py")

    def noting(function):
        def call(path, *args, **kwargs):
            asked.append((function.__name__, str(path)))
            return function(path, *args, **kwargs)
        return call
    with monkeypatch.context() as patch:
        for name in ("lstat", "stat", "open", "readlink", "access"):
            patch.setattr(module.os, name, noting(getattr(module.os, name)))
        for name in ("open",):
            patch.setattr("builtins." + name, noting(open))
            patch.setattr("io." + name, noting(open))
        rows = module.file_bodies("Write", {"file_path": link, "content": C}, module.DEFAULT_CONFIG)
        rows += module.file_bodies("Bash", {"command": f"echo '{C}' > {link}"}, module.DEFAULT_CONFIG)
        literal, asked = asked, []
        unknown = ["$DEST.py", f"{place}/$DEST.py", f"{place}/`date`.py", "$(cat /a/name).py"]
        for path in unknown:
            rows += module.file_bodies("Bash", {"command": f"echo '{C}' > \"{path}\""}, module.DEFAULT_CONFIG)
    assert [row[0] for row in rows] == [link, link, *unknown]
    assert literal == [("lstat", link)] * 2
    assert asked == []


def test_control_code_written_below_an_unknown_directory_passes(gate):
    """Through the hook. Green before and after."""
    assert_verdict(gate.run([H(), U(cmd=f"cat > \"$D/new.py\" <<'EOF'\nprint('{C}')\nEOF")], final=Q), "P")


def test_control_a_link_the_gate_cannot_find_keeps_its_skip(gate, place):
    """The stated limits: a directory that only the shell knows, and a `cd` in the same command."""
    for command in (f"D={place}; cat > $D/alias.py <<'EOF'\n{C}\nEOF", f"cd {place} && cat > alias.py <<'EOF'\n{C}\nEOF"):
        assert_verdict(gate.run([H(), U(cmd=command)], final=Q), "P")


def test_a_relative_name_is_looked_up_where_the_hook_runs(gate, place, monkeypatch):
    command = f"cat > alias.py <<'EOF'\n{C}\nEOF"
    assert_verdict(gate.run([H(), U(cmd=command)], final=Q), "P")
    monkeypatch.chdir(place)
    blocked_for(gate.run([H(), U(cmd=command)], final=Q), "alias.py", "heredoc")


def test_control_a_stream_is_no_file_although_it_is_a_link(gate):
    for stream in ("/dev/stdout", "/dev/stderr", "/dev/fd/1", "-"):
        assert gate.module().file_bodies("Bash", {"command": f"cat > {stream} <<'EOF'\n{C}\nEOF"},
                                         gate.module().DEFAULT_CONFIG) == []


def test_control_a_probe_backs_the_claim_behind_a_link(gate, place):
    assert_verdict(gate.run([H(), U(), R(), write(place / "alias.py"), A("Done.")], final=Q), "P")
