"""Every published SKILL.md must have parseable YAML frontmatter.

Written after GitHub refused to render two skills with
"mapping values are not allowed in this context": an unquoted YAML scalar
containing ": " parses as a nested mapping. The renderer is the only thing
that was checking, and it fails silently to a reader who never scrolls.

The header is also held to the published Agent Skills format; see _format_problems.
"""
import glob
import os
import unicodedata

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


ALLOWED_FIELDS = {"name", "description", "license", "allowed-tools", "metadata", "compatibility"}


def _format_problems(data, folder):
    """What the published Agent Skills format does not allow in a parsed header, one line each.

    As in the format's reference validator, a letter is any lower-case Unicode letter, blanks
    around the name are stripped before its rules are applied, and the name and the folder are
    compared after NFKC normalisation. The metadata rule is the one rule
    here that this validator does not check: the specification says that metadata maps strings to
    strings, the validator accepts any value. The types of license and allowed-tools are not
    checked here.
    """
    problems = [f"field {key!r} is not allowed" for key in data if key not in ALLOWED_FIELDS]
    name = data.get("name")
    if not isinstance(name, str) or not name.strip():
        problems.append("name is missing or is not text")
    else:
        name = unicodedata.normalize("NFKC", name.strip())
        if len(name) > 64:
            problems.append("name is longer than 64 characters")
        if name != name.lower():
            problems.append("name is not lower case")
        if not all(char.isalnum() or char == "-" for char in name):
            problems.append("name has a character that is no letter, digit or hyphen")
        if name.startswith("-") or name.endswith("-"):
            problems.append("name begins or ends with a hyphen")
        if "--" in name:
            problems.append("name has two hyphens in a row")
        if name != unicodedata.normalize("NFKC", folder):
            problems.append("name is not the name of the folder")
    description = data.get("description")
    if not isinstance(description, str) or not description.strip():
        problems.append("description is missing or is not text")
    elif len(description) > 1024:
        problems.append("description is longer than 1024 characters")
    if "metadata" in data:
        metadata = data["metadata"]
        if not isinstance(metadata, dict):
            problems.append("metadata is not a map")
        else:
            problems += [f"metadata {key!r} does not map text to text" for key, value in metadata.items()
                         if not isinstance(key, str) or not isinstance(value, str)]
    if "compatibility" in data:
        compatibility = data["compatibility"]
        if not isinstance(compatibility, str) or len(compatibility) > 500:
            problems.append("compatibility is not text of at most 500 characters")
    return problems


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


@pytest.mark.parametrize("path", SKILLS, ids=[p.split(os.sep)[-2] for p in SKILLS])
def test_frontmatter_follows_the_published_format(path):
    yaml = _require_yaml()
    data = yaml.safe_load(_frontmatter(path))
    assert _format_problems(data, os.path.basename(os.path.dirname(path))) == [], path


# The header, the folder it stands in, and the one problem it has.
BROKEN_HEADERS = {
    "field-not-allowed": ("name: a\ndescription: d\nversion: '1'\n", "a", "field 'version' is not allowed"),
    "name-missing": ("description: d\n", "a", "name is missing or is not text"),
    "name-blank": ("name: ' '\ndescription: d\n", "a", "name is missing or is not text"),
    "name-a-number": ("name: 12\ndescription: d\n", "12", "name is missing or is not text"),
    "name-of-65": (f"name: {'a' * 65}\ndescription: d\n", "a" * 65, "name is longer than 64 characters"),
    "name-upper-case": ("name: aB\ndescription: d\n", "aB", "name is not lower case"),
    "name-underscore": ("name: a_b\ndescription: d\n", "a_b",
                        "name has a character that is no letter, digit or hyphen"),
    "name-space": ("name: a b\ndescription: d\n", "a b",
                   "name has a character that is no letter, digit or hyphen"),
    "name-hyphen-first": ("name: -a\ndescription: d\n", "-a", "name begins or ends with a hyphen"),
    "name-hyphen-last": ("name: a-\ndescription: d\n", "a-", "name begins or ends with a hyphen"),
    "name-hyphen-doubled": ("name: a--b\ndescription: d\n", "a--b", "name has two hyphens in a row"),
    "name-not-the-folder": ("name: a\ndescription: d\n", "b", "name is not the name of the folder"),
    "description-missing": ("name: a\n", "a", "description is missing or is not text"),
    "description-blank": ("name: a\ndescription: '  '\n", "a", "description is missing or is not text"),
    "description-of-1025": (f"name: a\ndescription: {'d' * 1025}\n", "a",
                            "description is longer than 1024 characters"),
    "metadata-text": ("name: a\ndescription: d\nmetadata: x\n", "a", "metadata is not a map"),
    "metadata-list": ("name: a\ndescription: d\nmetadata:\n  tags: [x, y]\n", "a",
                      "metadata 'tags' does not map text to text"),
    "metadata-number": ("name: a\ndescription: d\nmetadata:\n  version: 1.0\n", "a",
                        "metadata 'version' does not map text to text"),
    "metadata-key-a-number": ("name: a\ndescription: d\nmetadata:\n  1: x\n", "a",
                              "metadata 1 does not map text to text"),
    "compatibility-list": ("name: a\ndescription: d\ncompatibility: [x]\n", "a",
                           "compatibility is not text of at most 500 characters"),
    "compatibility-of-501": (f"name: a\ndescription: d\ncompatibility: {'c' * 501}\n", "a",
                             "compatibility is not text of at most 500 characters"),
}


@pytest.mark.parametrize("case", sorted(BROKEN_HEADERS))
def test_each_rule_of_the_format_can_fail(case):
    yaml = _require_yaml()
    header, folder, problem = BROKEN_HEADERS[case]
    assert _format_problems(yaml.safe_load(header), folder) == [problem]


def test_a_header_at_every_limit_of_the_format_passes():
    yaml = _require_yaml()
    name = "é1-" + "a" * 61
    header = (f"name: {name}\ndescription: {'d' * 1024}\nlicense: MIT\nallowed-tools: Read\n"
              f"compatibility: {'c' * 500}\nmetadata:\n  version: 1.0.0\n  tags: x, y\n")
    data = yaml.safe_load(header)
    assert len(data["name"]) == 64 and set(data) == ALLOWED_FIELDS
    assert _format_problems(data, name) == []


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
