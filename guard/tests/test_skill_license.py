"""Every published skill names its license in the header, as the published Agent Skills format provides for."""
import glob
import os

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILLS = sorted(glob.glob(os.path.join(ROOT, "skills", "*", "SKILL.md")))


def test_there_are_skills_to_check():
    assert SKILLS


def _license_problem(text):
    """What is wrong with the license line of a SKILL.md, or "". It stands behind the description. Read without YAML, so
    that this holds where PyYAML is not installed."""
    lines = text.split("\n")
    if lines[0] != "---" or "---" not in lines[1:]:
        return "it needs a header between two lines `---`"
    header = lines[1:lines.index("---", 1)]
    keys = [line.split(":", 1)[0] for line in header if line[:1].strip()]
    if [line for line in header if line.startswith("license")] != ["license: MIT"]:
        return "it needs one line `license: MIT`"
    return "" if keys[:3] == ["name", "description", "license"] else "license does not stand behind description"


@pytest.mark.parametrize("path", SKILLS, ids=[p.split(os.sep)[-2] for p in SKILLS])
def test_every_skill_names_the_license_of_the_repository(path):
    """A skill is copied out alone, without the file LICENSE."""
    with open(os.path.join(ROOT, "LICENSE"), encoding="utf-8") as fh:
        assert fh.readline() == "MIT License\n"
    with open(path, encoding="utf-8") as fh:
        assert _license_problem(fh.read()) == ""


@pytest.mark.parametrize("header, bad", [
    ("name: a\ndescription: b\nlicense: MIT", False), ("name: a\ndescription: >\n  b: c\n\n  d\nlicense: MIT\nmetadata:\n  x: 1", False),
    ("name: a\ndescription: b", True), ("name: a\ndescription: b\nlicense: Apache-2.0", True), ("name: a\ndescription: b\nlicense: mit", True),
    ("name: a\ndescription: b\nlicense: MIT\nlicense: MIT", True), ("license: MIT\nname: a\ndescription: b", True),
    ("name: a\ndescription: >\n  license: MIT", True)])
def test_a_license_line_that_is_missing_or_different_is_seen(header, bad):
    assert bool(_license_problem("---\n%s\n---\n\nlicense: MIT\n" % header)) is bad


@pytest.mark.parametrize("text, bad", [
    ("---\n%s\n---", False), ("---\n%s\n---\n", False), ("Comment\n%s\n---\n", True), ("%s\n---\n", True), ("\n---\n%s\n---\n", True),
    (" ---\n%s\n---\n", True), ("---\n%s\n", True), ("---\n%s\n ---\n", True), ("---\n%s\n----\n", True), ("---\n---\n%s\n---\n", True), ("", True)])
def test_a_header_without_its_first_or_its_last_line_is_seen(text, bad):
    assert bool(_license_problem(text.replace("%s", "name: a\ndescription: b\nlicense: MIT"))) is bad
