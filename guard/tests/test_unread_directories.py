"""A directory that a check did not read is named, when the files come from the directories.

Without a git index the scrub arm and the documented counts walk the tree, and the wall check always does.
A directory that may not be listed, and a link to a directory, were passed over without a word, and the
answer was 0. A finding elsewhere keeps 1: it is certain, whatever was not read.
"""
import os
import subprocess
import sys
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "guard"))
import doc_count_drift  # noqa: E402

ADDRESS = ".".join(["10", "20", "30", "40"])         # assembled, so this file does not trip the scrub arm
NAME, _instrument, _claimer, PLANT = doc_count_drift.CHECKS[0]
LINK = "a link to a directory is not followed"
as_root = pytest.mark.skipif(os.geteuid() == 0, reason="root can list a directory of mode 000")


def scrub(tree):
    p = subprocess.run([sys.executable, str(REPO / "guard/scrub_arm.py"), "--root", str(tree)],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, "  ? %s: NOT READ — %s\n"


def counts(tree):
    saved = doc_count_drift.CHECKS
    try:                                                  # one check is enough, and it needs no instrument
        doc_count_drift.CHECKS = saved[:1]
        rc, lines = doc_count_drift.check(str(tree), measured={NAME: (7, None)})
    finally:
        doc_count_drift.CHECKS = saved
    return rc, "\n".join(lines), "   UNMEASURED  directory %s: %s — any count documented in it was not checked\n"


def wall(tree):
    (tree / "_reports").mkdir(exist_ok=True)
    (tree / "_reports/provenance.tsv").write_text("page.md\tin-repository:page.md\n")
    p = subprocess.run([sys.executable, str(REPO / "_tools/wall_check.py"), str(tree)],
                       capture_output=True, text=True, timeout=60)
    return p.returncode, p.stdout, "NOT READ  %s  ::  %s\n"


CLEAN = {scrub: "hello\n", counts: PLANT(7) + "\n", wall: "hello\n"}
FINDING = {scrub: "host %s\n" % ADDRESS, counts: PLANT(7) + "\n" + PLANT(8) + "\n", wall: "BWS_ACCESS" + "_TOKEN = x\n"}


@pytest.fixture(params=[scrub, counts, wall], ids=lambda f: f.__name__)
def look(request):
    return request.param


@pytest.fixture
def tree(tmp_path):
    root = tmp_path / "tree"
    root.mkdir()
    yield root
    root.chmod(0o755)
    if (root / "shut").is_dir():
        (root / "shut").chmod(0o755)


def shut(tree):
    (tree / "shut").mkdir(mode=0)
    return "shut/", "Permission denied"


def linked(tree):
    (tree.parent / "outside").mkdir()
    (tree.parent / "outside/other.md").write_text(FINDING[scrub] + FINDING[counts] + FINDING[wall])
    (tree / "linked").symlink_to("../outside")
    return "linked/", LINK


UNREAD = [pytest.param(shut, marks=as_root), linked]


@pytest.mark.parametrize("unread", UNREAD)
def test_a_directory_that_was_not_read_is_named_and_the_status_is_2(look, tree, unread):
    (tree / "page.md").write_text(CLEAN[look])
    named = unread(tree)
    rc, out, line = look(tree)
    assert line % named in out + "\n" and out.count("other.md") == 0, out        # and not followed
    assert rc == 2, out


@pytest.mark.parametrize("unread", UNREAD)
def test_a_finding_keeps_1_and_the_directory_is_named_too(look, tree, unread):
    (tree / "page.md").write_text(FINDING[look])
    named = unread(tree)
    rc, out, line = look(tree)
    assert line % named in out + "\n", out
    assert rc == 1, out


@as_root
def test_a_tree_that_may_not_be_listed_at_all(tree):
    tree.chmod(0)
    for look, name in ((scrub, "./"), (counts, "./")):
        rc, out, line = look(tree)
        assert rc == 2 and line % (name, "Permission denied") in out + "\n", out


def test_a_private_path_that_a_link_to_a_directory_stores_is_found(tree):
    """As with an index: the public bytes of a link are the path in it."""
    target = tree.parent / ("host-" + ADDRESS)
    target.mkdir()
    (tree / "linked").symlink_to(target)
    rc, out, _line = scrub(tree)
    assert rc == 1 and "linked:1 [private-material/private-address-range] " in out, out
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    rc, out, _line = scrub(tree)
    assert rc == 1 and "linked:1 [private-material/private-address-range] " in out, out


@pytest.mark.parametrize("look", [scrub, counts])
def test_control_with_an_index_there_is_nothing_to_name(tree, look):
    (tree / "page.md").write_text(CLEAN[look])
    linked(tree)
    subprocess.run(["git", "init", "-q", str(tree)], check=True)
    subprocess.run(["git", "-C", str(tree), "add", "-A"], check=True)
    rc, out, _line = look(tree)
    assert rc == 0 and "linked" not in out, out


def test_control_links_that_lead_to_no_directory_and_directories_that_can_be_listed(look, tree):
    (tree / "page.md").write_text(CLEAN[look])
    (tree / "folder/deeper").mkdir(parents=True)
    if look is not wall:                                  # there each file needs a line of its own
        (tree / "dangling").symlink_to("nowhere")
        (tree / "to-a-file").symlink_to("page.md")
        (tree / "to-itself").symlink_to("to-itself")
    assert look(tree)[0] == 0, look(tree)[1]


@pytest.mark.parametrize("name", [".venv", "node_modules", "_tools"])
def test_control_the_wall_check_still_leaves_out_what_it_never_reads(tree, name):
    (tree / "page.md").write_text(CLEAN[wall])
    (tree.parent / "outside").mkdir()
    (tree / name).symlink_to("../outside")
    assert wall(tree)[0] == 0


@as_root
@pytest.mark.parametrize("look", [scrub, counts])
def test_control_a_file_that_cannot_be_read_keeps_its_place_before_a_finding(tree, look):
    """The scrub arm and the counts said 2 there before, and still do."""
    (tree / "page.md").write_text(FINDING[look])
    (tree / "secret.md").write_text("x\n")
    (tree / "secret.md").chmod(0)
    assert look(tree)[0] == 2
