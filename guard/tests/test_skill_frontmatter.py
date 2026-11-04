"""Every published SKILL.md must have parseable YAML frontmatter.

Written after GitHub refused to render two skills with
"mapping values are not allowed in this context": an unquoted YAML scalar
containing ": " parses as a nested mapping. The renderer is the only thing
that was checking, and it fails silently to a reader who never scrolls.
"""
import glob
import os

import pytest


ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SKILLS = sorted(glob.glob(os.path.join(ROOT, "skills", "*", "SKILL.md")))


def _require_yaml():
    try:
        import yaml
    except ModuleNotFoundError as exc:
        if exc.name != "yaml":
            raise
        if "CI" in os.environ:
            pytest.fail(
                "PyYAML is required in CI; install tui/requirements.txt",
                pytrace=False,
            )
        pytest.skip(
            "PyYAML is not installed; YAML frontmatter checks skipped locally; "
            "install tui/requirements.txt"
        )
    return yaml


def _frontmatter(path):
    text = open(path, encoding="utf-8").read()
    assert text.startswith("---"), f"{path}: no frontmatter block"
    return text.split("---")[1]


def _assert_description_length(value, where):
    assert isinstance(value, str), f"{where}: description must be a string (maximum 1024)"
    assert 1 <= len(value) <= 1024, f"{where}: description length {len(value)} outside 1..1024 (maximum 1024)"


def test_there_are_skills_to_check():
    # Positive control: an empty glob would make every test below vacuous.
    assert SKILLS, "no SKILL.md files found; the check would pass by examining nothing"


@pytest.mark.parametrize("path", SKILLS, ids=[p.split(os.sep)[-2] for p in SKILLS])
def test_frontmatter_parses(path):
    yaml = _require_yaml()
    data = yaml.safe_load(_frontmatter(path))
    assert isinstance(data, dict), f"{path}: frontmatter is not a mapping"
    assert data.get("name"), f"{path}: frontmatter has no name"
    _assert_description_length(data.get("description"), path)


def test_a_colon_in_an_unquoted_description_is_caught():
    yaml = _require_yaml()
    # Negative control: the exact shape that broke the two skills must fail.
    with pytest.raises(yaml.YAMLError):
        yaml.safe_load("name: x\ndescription: before the colon: after the colon\n")

@pytest.mark.parametrize("length", [0, 1, 1024, 1025])
def test_description_length_boundaries(length):
    yaml = _require_yaml()
    value = yaml.safe_load('description: "' + "x" * length + '"\n')["description"]
    assert len(value) == length
    if length in (1, 1024):
        _assert_description_length(value, "quoted boundary")
    else:
        with pytest.raises(AssertionError, match=f"quoted boundary: description length {length}.*1024"):
            _assert_description_length(value, "quoted boundary")


@pytest.mark.parametrize("payload_length", [1023, 1024])
def test_folded_description_length_counts_newline(payload_length):
    yaml = _require_yaml()
    value = yaml.safe_load("description: >\n  " + "é" * payload_length + "\n")["description"]
    assert value.endswith("\n")
    assert len(value) == payload_length + 1
    if payload_length == 1023:
        _assert_description_length(value, "folded boundary")
    else:
        with pytest.raises(AssertionError, match="folded boundary: description length 1025.*1024"):
            _assert_description_length(value, "folded boundary")


def test_description_is_quoted_without_yaml():
    """A text-level check that survives PyYAML being absent.

    The parse tests above skip without PyYAML only when CI is absent; if CI is present,
    missing PyYAML fails the tests. This text-level check needs no parser: the break was
    an UNQUOTED description containing ": ", so require every description to be quoted
    whenever it contains one.
    """
    assert SKILLS, "no SKILL.md files found; this check would examine nothing"
    offenders = []
    for path in SKILLS:
        for line in _frontmatter(path).split("\n"):
            if not line.startswith("description:"):
                continue
            value = line[len("description:"):].strip()
            if value[:1] not in ('"', "'") and ": " in value:
                offenders.append(os.path.basename(os.path.dirname(path)))
    assert not offenders, (
        "unquoted description containing ': ' (YAML reads it as a nested mapping): "
        + ", ".join(offenders))
