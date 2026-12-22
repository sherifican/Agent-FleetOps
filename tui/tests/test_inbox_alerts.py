"""orchestrator-authored gate for the v3.12 inbox alert-channel extension (spec_inbox_alerts.md).
Pure-source tests — no textual, no I/O beyond tmp fixtures."""
import json
import os
import sys
from unittest.mock import Mock

import pytest

from fleet_tui.sources import inbox
from .test_passback import _at_most


AUTO_TWO = (
    '{"ts": "2026-07-07 00:41", "job": "supply-chain-scan", "detail": "scanner FAILED rc=1"}\n'
    '{"ts": "2026-07-07 00:44", "job": "hermes-gateway", "detail": "GATEWAY DOWN"}\n'
)


def test_automation_item_parses_json_lines():
    it = inbox.automation_item(AUTO_TWO)
    assert it is not None
    assert it.source == "automation"
    assert it.priority == "crit"
    assert "2 automation failure(s)" == it.title
    assert "supply-chain-scan" in it.detail and "hermes-gateway" in it.detail
    assert it.age == "2026-07-07 00:41"
    assert "GATEWAY DOWN" in it.body


def test_automation_item_skips_garbage_lines_and_empty():
    assert inbox.automation_item("") is None
    assert inbox.automation_item("   \n") is None
    it = inbox.automation_item('not json\n' + AUTO_TWO.splitlines()[0] + "\n")
    assert it is not None and it.title.startswith("1 ")


def test_backup_and_supply_items():
    assert inbox.backup_item({}) is None
    assert inbox.supply_item({"pending": False}) is None
    b = inbox.backup_item({"pending": True, "detail": "secret in tracked file"})
    s = inbox.supply_item({"pending": True, "detail": "compromised pkg"})
    assert b.source == "backup" and b.priority == "crit" and "secret" in b.detail
    assert s.source == "supply" and s.priority == "crit" and "compromised" in s.detail


def test_hive_and_telegram_items():
    assert inbox.hive_item("") is None
    h = inbox.hive_item("[2026-07-07] HIVE drift:\n  - 02-stack.md STALE\n")
    assert h.source == "hive" and h.pending and "HIVE" in h.title
    assert inbox.telegram_item({}) is None
    t = inbox.telegram_item({"pending": True, "count": 3, "directed": 1})
    assert t.source == "telegram" and "3 message(s)" in t.detail


def test_build_inbox_order_crit_first():
    items = inbox.build_inbox(
        AUTO_TWO,                                  # automation (crit)
        {"pending": True, "detail": "bk"},         # backup (crit)
        {"pending": True, "detail": "sp"},         # supply (crit)
        {},                                        # dep
        {},                                        # curation
        "gh alert line",                           # github (crit)
        "hive drift",                              # hive
        "",                                        # rejects
        "",                                        # hf
        {"pending": True, "count": 1, "directed": 1},  # telegram
    )
    srcs = [i.source for i in items]
    assert srcs == ["automation", "github", "backup", "supply", "hive", "telegram"]


def test_ack_new_channels(tmp_path, monkeypatch):
    auto = tmp_path / "auto"; auto.write_text(AUTO_TWO)
    hive = tmp_path / "hive"; hive.write_text("drift")
    bk = tmp_path / "bk"; bk.write_text(json.dumps({"pending": True, "detail": "x"}))
    sp = tmp_path / "sp"; sp.write_text(json.dumps({"pending": True, "detail": "y"}))
    monkeypatch.setattr(inbox, "AUTOMATION_ALERT", str(auto))
    monkeypatch.setattr(inbox, "HIVE_ALERT", str(hive))
    monkeypatch.setattr(inbox, "BACKUP_ALERT", str(bk))
    monkeypatch.setattr(inbox, "SUPPLY_ALERT", str(sp))
    assert inbox.ack("automation") and auto.read_text() == ""
    assert inbox.ack("hive") and hive.read_text() == ""
    assert inbox.ack("backup") and json.loads(bk.read_text())["pending"] is False
    assert inbox.ack("supply") and json.loads(sp.read_text())["pending"] is False
    assert inbox.ack("telegram") is False   # the orchestrator owns that trigger


def test_existing_readers_still_work():
    # the old channels must keep functioning through the rewrite
    assert inbox.github_item("boom").source == "github"
    assert inbox.dep_item({"pending": True, "updates": []}) is not None
    assert inbox.curation_item({"pending": True, "reasons": ["r"]}) is not None


def test_hf_item_is_clean_summary_not_raw_dump():
    """The HF digest must render as a clean model-name summary, never a raw JSON/markdown dump
    (regression: after the HF path fix, hf_item flooded the inbox with stray JSON, 2026-07-07)."""
    digest = (
        "## HF-WATCH 2026-07-02T17:12:33Z — 2 new models, 0 new papers\n"
        "### 🔔 SIGNAL — deepreinforce-ai/Ornith-1.0-397B\n"
        "```json\n{\n  \"needs_eval\": true,\n  \"lane\": \"coder\"\n}\n```\n"
        "### 🔔 SIGNAL — zai-org/GLM-5.2\n"
        "```json\n{\n  \"significance\": \"high\"\n}\n```\n"
        "## HF-WATCH 2026-07-07T07:00:01Z — 0 new models, 2 new papers\n"
    )
    it = inbox.hf_item(digest)
    assert it is not None and it.source == "hf"
    # model names present, raw json/markdown absent
    assert "Ornith-1.0-397B" in it.body and "GLM-5.2" in it.body
    assert "needs_eval" not in it.body and "```" not in it.body and "{" not in it.body
    assert "2 model(s) flagged" in it.detail
    assert inbox.hf_item("") is None


@pytest.fixture
def digit_limit():
    """Python's own limit. With PYTHONINTMAXSTRDIGITS=0 a plain json.loads() would read 5000 digits too."""
    before = sys.get_int_max_str_digits()
    sys.set_int_max_str_digits(4300)
    yield
    sys.set_int_max_str_digits(before)


ONE, TWO = AUTO_TWO.splitlines()
UNUSABLE = {
    "no-job": '{"ts": "2026-07-07 00:42", "detail": "who failed?"}', "no-time": '{"job": "a", "detail": "b"}',
    "no-detail": '{"ts": "2026-07-07 00:42", "job": "a"}', "list": '["ts", "job", "detail"]', "number": "5", "text": '"job"',
    "null": "null", "cut-off": '{"ts": "2026-07-07 00:42", "job": "a", "det', "deeply-nested": "[" * 100_000,
    "long-number": '{"ts": %s, "job": "a", "detail": "b"}' % ("9" * 5000),
    "long-number-elsewhere": '{"ts": "2026-07-07 00:42", "job": "a", "detail": "b", "n": %s}' % ("9" * 5000)}


@pytest.mark.parametrize("position", [0, 1, 2])
@pytest.mark.parametrize("line", UNUSABLE.values(), ids=UNUSABLE)
def test_an_unusable_line_costs_no_other_and_is_quoted(tmp_path, monkeypatch, digit_limit, line, position):
    """A line without a job stopped every panel, not only the inbox. ack() clears the file, so the body says what is in it."""
    lines = [ONE, TWO]
    lines.insert(position, line)
    path = tmp_path / "auto"
    path.write_text("\n".join(lines) + "\n")
    monkeypatch.setattr(inbox, "AUTOMATION_ALERT", str(path))
    item, = inbox.list_inbox()
    whole = inbox.automation_item(AUTO_TWO)
    assert (item.title, item.detail, item.age) == (whole.title, whole.detail, whole.age)
    quoted = line if len(line) <= 200 else line[:199] + "…"
    assert item.body == whole.body + "\n1 line(s) could not be read; ack clears them too:\n" + quoted
    assert path.read_text() == "\n".join(lines) + "\n"          # reading changes nothing


def test_a_line_ends_only_where_the_file_has_a_line_end():
    """JSON allows U+2028 and U+0085 as they are inside a text, and str.splitlines() cuts there."""
    odd = '{"ts": "t", "job": "j", "detail": "a\u2028b\x85c"}'
    item = inbox.automation_item("\n".join([odd, ONE, "  \tnot JSON  ", ""]))
    assert item.title == "2 automation failure(s)" and item.body.startswith("• [t] j: a\u2028b\x85c\n")
    assert item.body.endswith("\n1 line(s) could not be read; ack clears them too:\nnot JSON")


def test_a_long_unusable_line_is_quoted_up_to_200_characters():
    assert inbox.automation_item(ONE + "\n" + "x" * 200).body.endswith(":\n" + "x" * 200)
    assert inbox.automation_item(ONE + "\n" + "x" * 201).body.endswith(":\n" + "x" * 199 + "…")


def test_many_unusable_lines_are_counted_and_the_first_are_quoted():
    item = inbox.automation_item("\n".join([ONE] + [f"note {n}" for n in range(7)]))
    assert item.body.split("\n")[1:] == ["7 line(s) could not be read; ack clears them too:",
                                         "note 0", "note 1", "note 2", "note 3", "note 4", "… and 2 more"]
    item = inbox.automation_item("\n".join([ONE] + [f"note {n}" for n in range(5)]))
    assert item.body.endswith("\nnote 4")


def test_control_only_usable_lines_say_nothing_more():
    assert inbox.automation_item(AUTO_TWO).body == (
        "• [2026-07-07 00:41] supply-chain-scan: scanner FAILED rc=1\n• [2026-07-07 00:44] hermes-gateway: GATEWAY DOWN")


def test_a_file_without_a_usable_line_gives_one_item(tmp_path, monkeypatch, digit_limit):
    """It gave none, which looks like no alert at all."""
    path = tmp_path / "auto"
    path.write_text("\n".join(UNUSABLE.values()) + "\n")
    monkeypatch.setattr(inbox, "AUTOMATION_ALERT", str(path))
    item, = inbox.list_inbox()
    first = list(UNUSABLE.values())[:5]
    assert (item.source, item.title, item.age) == ("automation", "Automation alerts: 11 unreadable line(s)", "")
    assert (item.priority, item.pending, item.detail) == ("crit", True, first[0])
    assert item.body.split("\n") == ["11 line(s) could not be read; ack clears them:", *first, "… and 6 more"]


@pytest.mark.parametrize("space", [" ", "\t", "\u3000", "\u200b", "\x00", "\u2800"], ids=["blank", "tab", "wide-blank", "zero-width", "zero", "empty-braille"])
@pytest.mark.parametrize("before", [[], [ONE]], ids=["alone", "after-a-usable-line"])
def test_a_quote_starts_with_the_first_visible_character(before, space):
    """The spaces filled the quote, so nothing showed what ack would clear."""
    item = inbox.automation_item("\n".join([*before, space * 200 + "bad JSON" + "\u3000" * 200]))
    assert item.body.split("\n")[len(before) + 1:] == ["bad JSON"]
    item = inbox.automation_item("\n".join([*before, space * 200 + "x" * 201]))
    assert item.body.split("\n")[len(before) + 1:] == ["x" * 199 + "…"]


@pytest.mark.parametrize("line,quote", [("\x85", r"'\x85'"), (" \u2028\t", r"'\u2028'"), ("\u3000" * 300, r"'\u3000"),
                                        ("\x00" * 300, r"'\x00\x00"), ("\u200b\ufe0f", r"'\u200b\ufe0f'"),
                                        ("\u3000" * 150 + "\x00", r"'\x00'"), ("\u2800\u3164", r"'\u2800\u3164'")],
                         ids=["next-line", "line-separator", "wide-blanks", "zeros", "zero-width", "wide-blanks-and-a-zero", "fillers"])
def test_a_line_with_nothing_to_see_is_counted_and_quoted_in_ascii(line, quote):
    """str.strip() takes U+0085 and others away, so such a line counted as a blank one."""
    item = inbox.automation_item(ONE + "\n" + line)
    count, shown = item.body.split("\n")[1:]
    assert count == "1 line(s) could not be read; ack clears them too:"
    if quote.endswith("'"):
        assert shown == quote
    assert shown.startswith(quote) and shown.isascii() is (len(line) < 200) and len(shown) <= 200
    assert inbox.automation_item(line).detail.startswith(quote)


@pytest.mark.parametrize("text", ["", "\n", " \t\r\n \n"], ids=ascii)
def test_control_only_json_whitespace_is_blank(text):
    assert inbox.automation_item(text) is None
    assert inbox.automation_item(ONE + "\n" + text).body == inbox.automation_item(ONE).body


FLAGS = {"BACKUP_ALERT": ("backup", "crit"), "SUPPLY_ALERT": ("supply", "crit"), "DEP_TRIGGER": ("dep", "normal"),
         "CURATION_TRIGGER": ("curation", "normal"), "TELEGRAM_TRIGGER": ("telegram", "fyi")}
flags = pytest.mark.parametrize("name", FLAGS)
DAMAGED = {   # content -> what is quoted
    "no-json": (b"{ not json", "{ not json"), "cut-off": (b'{"pending": true, "det', '{"pending": true, "det'),
    "list": (b'[{"pending": true}]', '[{"pending": true}]'), "null": (b"null", "null"),
    "long-number": (b'{"pending": true, "n": ' + b"9" * 5000 + b"}", '{"pending": true, "n": ' + "9" * 176 + "…"),
    "nested": (b"[" * 100_000, "[" * 199 + "…"), "no-text": (b"\xff\xfe\x00", "\ufffd\ufffd\x00"),
    "200": (b"x" * 200, "x" * 200), "201": (b"x" * 201, "x" * 199 + "…"),
    "after-spaces": (b"\n" + b" " * 300 + b"oops\n", "oops"), "zeros": (b"\x00\x00", r"'\x00\x00'"),
    "next-line": (b"\xc2\x85", r"'\x85'"),
    "one-odd-byte": (b'{"pending": true, "detail": "caf\xe9"}', '{"pending": true, "detail": "caf\ufffd"}')}


@flags
@pytest.mark.parametrize("content,quote", DAMAGED.values(), ids=DAMAGED)
def test_a_damaged_flag_file_gives_one_item_that_quotes_it(tmp_path, monkeypatch, digit_limit, name, content, quote):
    """It gave none, so a damaged alert looked like no alert."""
    path = tmp_path / name
    path.write_bytes(content)
    monkeypatch.setattr(inbox, name, str(path))
    item, = inbox.list_inbox()
    assert (item.source, item.priority, item.pending) == (*FLAGS[name], True)
    assert item.title.endswith(": unreadable file") and item.detail == f"{name} could not be read: no readable JSON object"
    assert item.body.split("\n") == [f"{path} could not be read: no readable JSON object", quote,
                                     "ack does not clear it; repair or remove the file"]
    assert inbox.ack(item.source) is False and path.read_bytes() == content     # ack leaves it


@flags
@pytest.mark.parametrize("content", [None, b"", b"\n", b"{}", b'{"pending": false, "detail": "d"}', b'{"detail": "d"}'], ids=str)
def test_control_a_missing_an_empty_and_a_settled_flag_file_stay_silent(tmp_path, monkeypatch, name, content):
    if content is not None:
        (tmp_path / name).write_bytes(content)
    monkeypatch.setattr(inbox, name, str(tmp_path / name))
    assert inbox.list_inbox() == []


@pytest.mark.parametrize("name", ["AUTOMATION_ALERT", *FLAGS])
@pytest.mark.parametrize("how", ["no-permission", "directory", "loop"])
def test_a_file_that_may_not_be_opened_is_damaged_and_not_missing(tmp_path, monkeypatch, name, how):
    path = tmp_path / name
    if how == "no-permission":      # it may be written, so ack could have emptied it unread
        path.write_text(ONE)
        path.chmod(0o200)
    elif how == "directory":
        path.mkdir()
    else:
        path.symlink_to(path)
    monkeypatch.setattr(inbox, name, str(path))
    source, priority = {**FLAGS, "AUTOMATION_ALERT": ("automation", "crit")}[name]
    item, = inbox.list_inbox()
    reason = {"no-permission": "Permission denied", "directory": "Is a directory", "loop": "Too many levels of symbolic links"}[how]
    assert (item.source, item.priority, item.detail) == (source, priority, f"{name} could not be read: {reason}")
    assert inbox.ack(source) is False
    if how == "no-permission":
        path.chmod(0o600)
        assert path.read_text() == ONE


TEXTS = {"GITHUB_ALERT": ("github", "crit", "GitHub action alert"), "HIVE_ALERT": ("hive", "normal", "HIVE drift alert"),
         "REJECTS": ("rejects", "normal", "Curation rejects"), "HF_DIGEST": ("hf", "fyi", "HF-watch digest")}
PENDING = "### R1 - a reject\nSTATUS: UNREVIEWED\n"      # each of the four readers makes an item of it


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize("how", ["no-permission", "directory", "loop"])
def test_an_alert_text_that_may_not_be_opened_gives_one_item(tmp_path, monkeypatch, name, how):
    """It gave none, so an alert nobody could read looked like no alert."""
    path = tmp_path / name
    if how == "no-permission":
        path.write_text(PENDING)
        path.chmod(0o200)
    elif how == "directory":
        path.mkdir()
    else:
        path.symlink_to(path)
    monkeypatch.setattr(inbox, name, str(path))
    source, priority, title = TEXTS[name]
    reason = {"no-permission": "Permission denied", "directory": "Is a directory", "loop": "Too many levels of symbolic links"}[how]
    assert [(item.source, item.priority, item.pending, item.title, item.detail, item.body) for item in inbox.list_inbox()] == [
        (source, priority, True, title + ": unreadable file", f"{name} could not be read: {reason}",
         f"{path} could not be read: {reason}\nack does not clear it; repair or remove the file")]
    assert inbox.ack(source) is False
    if how == "no-permission":
        path.chmod(0o600)
        assert path.read_text() == PENDING


@pytest.mark.parametrize("name", TEXTS)
@pytest.mark.parametrize("content", [None, "", " \n"], ids=str)
def test_control_a_missing_and_an_empty_alert_text_stay_silent(tmp_path, monkeypatch, name, content):
    if content is not None:
        (tmp_path / name).write_text(content)
    monkeypatch.setattr(inbox, name, str(tmp_path / name))
    assert inbox.list_inbox() == []


@pytest.mark.parametrize("name", TEXTS)
def test_control_an_alert_text_that_can_be_read_gives_its_own_item(tmp_path, monkeypatch, name):
    (tmp_path / name).write_text(PENDING)
    monkeypatch.setattr(inbox, name, str(tmp_path / name))
    item, = inbox.list_inbox()
    assert item.source == TEXTS[name][0] and "unreadable" not in item.title


def test_control_ack_still_clears_an_alert_file_nobody_can_parse(tmp_path, monkeypatch):
    """Its lines were counted and quoted; a missing file is created empty, as before."""
    path = tmp_path / "auto"
    monkeypatch.setattr(inbox, "AUTOMATION_ALERT", str(path))
    assert inbox.ack("automation") is True and path.read_bytes() == b""
    path.write_text("bad JSON")
    assert inbox.ack("automation") is True and path.read_bytes() == b""


ACKED = {"BACKUP_ALERT": "backup", "SUPPLY_ALERT": "supply", "DEP_TRIGGER": "dep", "CURATION_TRIGGER": "curation"}
acked = pytest.mark.parametrize("name", ACKED)
FLAG = '{"pending": true, "detail": "caf\\u00e9", "n": [1, 2.50, null]}'


def _flag_file(tmp_path, monkeypatch, name, text=FLAG):
    path = tmp_path / "flags" / name
    path.parent.mkdir()
    path.write_text(text)
    monkeypatch.setattr(inbox, name, str(path))
    return path


@acked
def test_ack_leaves_a_flag_as_it_is_if_its_new_text_cannot_be_made(tmp_path, monkeypatch, name):
    """json.dump() gave up in the middle, and the file was cut there. How deep a nesting does that depends on the Python version."""
    path = _flag_file(tmp_path, monkeypatch, name)

    def give_up(self, o, _one_shot=False):
        yield '{"pending": '
        raise RecursionError
    with monkeypatch.context() as patch:
        patch.setattr(inbox.json.JSONEncoder, "iterencode", give_up)
        assert inbox.ack(ACKED[name]) is False
    assert path.read_text() == FLAG and os.listdir(path.parent) == [name]


@acked
@pytest.mark.parametrize("step", ["fsync", "replace"])
def test_ack_leaves_the_old_flag_if_the_write_fails(tmp_path, monkeypatch, name, step):
    path = _flag_file(tmp_path, monkeypatch, name)
    called = []

    def fail(*args):
        called.append(step)
        raise OSError(28, "No space left on device")
    with monkeypatch.context() as patch:
        patch.setattr(inbox.os, step, fail)
        assert inbox.ack(ACKED[name]) is False
    assert called == [step] and path.read_text() == FLAG and os.listdir(path.parent) == [name]


NEWER = '{"pending": true, "detail": "newer"}'


@acked
@pytest.mark.parametrize("when", ["after-the-read", "during-the-write"])
def test_ack_keeps_an_alert_that_is_written_meanwhile(tmp_path, monkeypatch, name, when):
    """It put the older alert, acknowledged, in the place of the newer one, and nobody saw that."""
    path = _flag_file(tmp_path, monkeypatch, name)
    where, step = (inbox, "read_json") if when == "after-the-read" else (inbox.os, "fsync")
    real = getattr(where, step)

    def then_newer(*args):
        found = real(*args)
        path.write_text(NEWER)
        return found
    with monkeypatch.context() as patch:
        patch.setattr(where, step, then_newer)
        assert inbox.ack(ACKED[name]) is False
    assert path.read_text() == NEWER and os.listdir(path.parent) == [name]
    assert inbox.ack(ACKED[name]) is True       # once it was read, it can be acknowledged


def test_two_failed_reads_do_not_count_as_no_change(tmp_path, monkeypatch):
    """Both comparisons got nothing, and nothing equals nothing."""
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    failed = []

    def no_bytes(name, mode="r", *args, **kw):
        if mode == "rb":
            failed.append(name)
            raise OSError(5, "Input/output error")
        return open(name, mode, *args, **kw)
    with monkeypatch.context() as patch:
        patch.setattr(inbox, "open", no_bytes, raising=False)
        assert inbox.ack("backup") is False
    assert failed and path.read_text() == FLAG and os.listdir(path.parent) == ["BACKUP_ALERT"]


def test_two_acks_that_overlap_both_work(tmp_path, monkeypatch):
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    replace, inner = os.replace, []

    def ack_first(new, old):
        if not inner:
            inner.append(None)
            inner.append(inbox.ack("backup"))
        replace(new, old)
    monkeypatch.setattr(inbox.os, "replace", ack_first)
    assert inbox.ack("backup") is True and inner == [None, True]
    assert json.loads(path.read_text())["pending"] is False and os.listdir(path.parent) == ["BACKUP_ALERT"]


@pytest.mark.parametrize("mode", [0o600, 0o640, 0o666])
def test_the_acknowledged_flag_keeps_its_mode_and_is_never_open_to_more(tmp_path, monkeypatch, mode):
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    path.chmod(mode)
    copymode, first = inbox.shutil.copymode, []

    def note(old, new):
        first.append(os.stat(new).st_mode & 0o777)
        copymode(old, new)
    monkeypatch.setattr(inbox.shutil, "copymode", note)
    before = os.umask(0o027)
    try:
        assert inbox.ack("backup") is True
    finally:
        os.umask(before)
    assert first == [mode & ~0o027] and path.stat().st_mode & 0o777 == mode


def test_the_acknowledged_flag_keeps_its_group(tmp_path, monkeypatch):
    """The new file had the group of whoever pressed the button, so the group's other users lost the file."""
    others = [group for group in os.getgroups() if group != os.getgid()]
    if not others:
        pytest.skip("this user is in one group only")
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    os.chown(path, -1, others[0])
    path.chmod(0o660)
    assert inbox.ack("backup") is True
    assert (path.stat().st_uid, path.stat().st_gid, path.stat().st_mode & 0o777) == (os.getuid(), others[0], 0o660)


@pytest.mark.parametrize("refused", [False, True])
def test_owner_and_group_are_set_before_the_text_is_in_the_new_file(tmp_path, monkeypatch, refused):
    """If the system refuses them, the old flag stays."""
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    asked = []

    def chown(new, owner, group):
        asked.append((os.path.dirname(new), os.path.getsize(new), owner, group))
        if refused:
            raise PermissionError(1, "Operation not permitted")
    with monkeypatch.context() as patch:
        patch.setattr(inbox.os, "chown", chown)
        assert inbox.ack("backup") is not refused
    assert asked == [(str(path.parent), 0, path.stat().st_uid, path.stat().st_gid)] and os.listdir(path.parent) == ["BACKUP_ALERT"]
    assert json.loads(path.read_text())["pending"] is refused


@acked
def test_control_ack_writes_the_same_text_as_before_and_keeps_a_link(tmp_path, monkeypatch, name):
    path = _flag_file(tmp_path, monkeypatch, name)
    link = tmp_path / "link"
    link.symlink_to(path)
    monkeypatch.setattr(inbox, name, str(link))
    assert inbox.ack(ACKED[name]) is True and link.is_symlink()
    assert path.read_text() == json.dumps({**json.loads(FLAG), "pending": False}, indent=2)


@acked
def test_control_a_missing_flag_is_acknowledged_and_a_read_only_or_empty_one_is_not(tmp_path, monkeypatch, name):
    path = _flag_file(tmp_path, monkeypatch, name)
    path.chmod(0o400)
    assert inbox.ack(ACKED[name]) is False and path.read_text() == FLAG
    path.chmod(0o600)
    path.write_text("")
    assert inbox.ack(ACKED[name]) is False and path.read_text() == ""
    path.unlink()
    assert inbox.ack(ACKED[name]) is True and os.listdir(path.parent) == []


ALERTS = {**{name: found[:2] for name, found in TEXTS.items()}, **FLAGS, "AUTOMATION_ALERT": ("automation", "crit")}


@pytest.mark.parametrize("name", ALERTS)
@pytest.mark.parametrize("kind", ["pipe", "link-to-a-pipe", "link-to-a-device"])
def test_an_alert_that_is_no_regular_file_is_shown_as_unreadable_and_nothing_waits(tmp_path, monkeypatch, name, kind):
    """The inbox and ack waited for someone to write to the pipe."""
    path = tmp_path / name
    os.mkfifo(path if kind == "pipe" else tmp_path / "pipe")
    if kind != "pipe":
        path.symlink_to(tmp_path / "pipe" if kind == "link-to-a-pipe" else "/dev/null")
    monkeypatch.setattr(inbox, name, str(path))
    there, before = sorted(os.listdir(tmp_path)), os.lstat(path)
    with _at_most(2):
        item, = inbox.list_inbox()
        assert inbox.ack(ALERTS[name][0]) is False
    assert (item.source, item.priority, item.detail) == (*ALERTS[name], f"{name} could not be read: Not a regular file")
    assert sorted(os.listdir(tmp_path)) == there and os.lstat(path).st_ino == before.st_ino


@pytest.mark.parametrize("name,where,step", [
    *[(name, inbox, "read_json") for name in ACKED], *[(name, inbox.os, "fsync") for name in ACKED],
    *[(name, inbox, "read_text") for name in ("AUTOMATION_ALERT", "GITHUB_ALERT", "HIVE_ALERT")]], ids=lambda value: value if isinstance(value, str) else "")
def test_ack_refuses_an_alert_that_becomes_a_pipe_while_it_works(tmp_path, monkeypatch, name, where, step):
    path = _flag_file(tmp_path, monkeypatch, name)
    real = getattr(where, step)

    def then_a_pipe(*args):
        found = real(*args)
        path.unlink()
        os.mkfifo(path)
        return found
    with monkeypatch.context() as patch, _at_most(2):
        patch.setattr(where, step, then_a_pipe)
        assert inbox.ack(ALERTS[name][0]) is False
    assert path.is_fifo() and os.listdir(path.parent) == [name]


def test_control_ack_creates_a_missing_alert_text_with_the_usual_mode(tmp_path, monkeypatch):
    monkeypatch.setattr(inbox, "HIVE_ALERT", str(tmp_path / "hive"))
    before = os.umask(0o022)
    try:
        assert inbox.ack("hive") is True
    finally:
        os.umask(before)
    assert (tmp_path / "hive").stat().st_mode & 0o777 == 0o644


async def test_the_inbox_panel_shows_damaged_alerts_and_ack_says_what_it_did(tmp_path, monkeypatch):
    app_module = pytest.importorskip("fleet_tui.app")
    for name, content in (("AUTOMATION_ALERT", "[b]bad[/x]\n"), ("BACKUP_ALERT", '{"pending": tr')):
        (tmp_path / name).write_text(content)
        monkeypatch.setattr(inbox, name, str(tmp_path / name))
    snapshot = {**app_module.gather_data(), "inbox": inbox.list_inbox()}
    monkeypatch.setattr(app_module, "gather_data", lambda: snapshot)
    app, said = app_module.FleetTUI(), []
    monkeypatch.setattr(app, "notify", lambda message, **kw: said.append(message))
    async with app.run_test(size=(160, 60)) as pilot:
        await pilot.pause()
        app._data = snapshot
        app._paint()
        await pilot.pause()
        assert str(app.query_one("#inbox").render()).split("\n") == [
            "[!] Automation alerts: 1 unreadable line(s) - [b]bad[/x]",
            "[!] Off-box backup ALERT: unreadable file - BACKUP_ALERT could not be read: no readable JSON object"]
        for index in (1, 0):
            modal = app_module.DetailModal(snapshot["inbox"])
            await app.push_screen(modal)
            await pilot.pause()
            text = "\n".join(str(widget.render()) for widget in modal.query(".itembody"))
            assert "1 line(s) could not be read; ack clears them:\n[b]bad[/x]" in text
            assert f"{tmp_path / 'BACKUP_ALERT'} could not be read: no readable JSON object\n" + '{"pending": tr\n' in text
            modal.query_one(f"#ack-{index}").press()
            await pilot.pause()
    assert said[-2:] == ["not cleared: backup, the file could not be read: no readable JSON object", "✓ acknowledged: automation (cleared)"]
    assert (tmp_path / "BACKUP_ALERT").read_text() == '{"pending": tr' and (tmp_path / "AUTOMATION_ALERT").read_text() == ""
    assert [item.source for item in inbox.list_inbox()] == ["backup"]


def test_a_job_that_is_a_list_is_shown_as_written():
    item = inbox.automation_item(ONE + '\n{"ts": "t", "job": ["a", 1], "detail": "d"}')
    assert item.title == "2 automation failure(s)" and item.detail == "supply-chain-scan, ['a', 1]"


def test_one_byte_that_is_no_text_does_not_hide_the_other_alerts(tmp_path, monkeypatch):
    path = tmp_path / "auto"
    path.write_bytes(ONE.encode() + b'\n{"ts": "t", "job": "caf\xe9", "detail": "d"}\n')
    monkeypatch.setattr(inbox, "AUTOMATION_ALERT", str(path))
    item, = inbox.list_inbox()
    assert item.title == "2 automation failure(s)" and item.detail == "supply-chain-scan, caf\ufffd"


@pytest.mark.parametrize("updates,title,body", [
    ([1, {"name": "rich", "local": "1", "latest": "2"}], "2 dependency update(s)", "• 1: ? → ?  ()\n• rich: 1 → 2  ()"),
    ("rich", "1 dependency update(s)", "• rich: ? → ?  ()"), (None, "0 dependency update(s)", "")], ids=["mixed", "text", "null"])
def test_an_odd_entry_of_a_trigger_costs_no_other(updates, title, body):
    item = inbox.dep_item({"pending": True, "updates": updates})
    assert (item.title, item.body) == (title, body)


@pytest.mark.parametrize("reasons,detail", [(5, "5"), ("why", "why"), (None, ""), ([1, "b"], "1; b")])
def test_reasons_that_are_no_list_are_one_reason(reasons, detail):
    assert inbox.curation_item({"pending": True, "reasons": reasons}).detail == detail

def _spoil(path, how, monkeypatch):
    """Make ack() refuse the alert at `path`, each time for another reason."""
    if how == "damaged":
        path.write_text('{"pend')
    elif how == "no-read":
        path.chmod(0)
    elif how == "no-write":
        path.chmod(0o444)
    elif how == "folder":
        path.parent.chmod(0o555)
    elif how == "owner":
        monkeypatch.setattr(inbox.os, "chown", Mock(side_effect=PermissionError(1, "Operation not permitted")))
    elif how == "disk-full":
        monkeypatch.setattr(inbox.os, "fsync", Mock(side_effect=OSError(28, "No space left on device")))
    elif how == "newer":
        real = inbox.read_json
        monkeypatch.setattr(inbox, "read_json", lambda name: (real(name), path.write_text(NEWER))[0])
    elif how == "newer-in-empty":
        path.write_text("")
        real = inbox.read_json
        monkeypatch.setattr(inbox, "read_json", lambda name: (real(name), path.write_text(NEWER))[0])
    elif how == "no-second-read":
        monkeypatch.setattr(inbox, "_bytes", Mock(side_effect=[FLAG.encode(), None]))
    elif how == "empty":
        path.write_text("")
    elif how == "missing":
        path.unlink()


@pytest.mark.parametrize("how,said", [
    ("damaged", "not cleared: backup, the file could not be read: no readable JSON object"),
    ("no-read", "not cleared: backup, the file could not be read: Permission denied"),
    ("no-write", "not cleared: backup, the file may not be written: Permission denied"),
    ("folder", "not cleared: backup, no new file can be made in its folder: Permission denied"),
    ("owner", "not cleared: backup, its owner and group cannot be kept: Operation not permitted"),
    ("disk-full", "not cleared: backup, the file could not be written: No space left on device"),
    ("newer", "not cleared: backup, the alert changed meanwhile"),
    ("newer-in-empty", "not cleared: backup, the alert changed meanwhile"),
    ("no-second-read", "not cleared: backup, the file could not be read a second time"),
    ("empty", "nothing to clear for backup"), ("missing", "✓ acknowledged: backup (cleared)"), ("whole", "✓ acknowledged: backup (cleared)")])
async def test_ack_says_why_an_alert_still_stands(tmp_path, monkeypatch, how, said):
    """It was always "nothing to clear". The last three are controls."""
    app_module = pytest.importorskip("fleet_tui.app")
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    app, notes = app_module.FleetTUI(), []
    monkeypatch.setattr(app, "notify", lambda message, **kw: notes.append(message))
    async with app.run_test(size=(120, 40)) as pilot:
        await app.push_screen(app_module.DetailModal([inbox.backup_item({"pending": True})]))
        await pilot.pause()
        with monkeypatch.context() as patch:
            _spoil(path, how, patch)
            app.screen.query_one("#ack-0").press()
            await pilot.pause()
        path.parent.chmod(0o755)
    assert notes[-1:] == [said]
    if how == "whole":
        assert json.loads(path.read_text())["pending"] is False
    elif how in ("no-write", "folder", "owner", "disk-full", "no-second-read"):
        assert path.read_text() == FLAG and os.listdir(path.parent) == ["BACKUP_ALERT"]


@pytest.mark.parametrize("name", ["AUTOMATION_ALERT", "GITHUB_ALERT", "HIVE_ALERT"])
def test_an_alert_text_that_may_not_be_written_is_not_cleared(tmp_path, monkeypatch, name):
    path = _flag_file(tmp_path, monkeypatch, name, "a line\n")
    source = ALERTS[name][0]
    path.chmod(0o444)
    assert inbox.ack(source) is False and inbox.clear(source) == "the file may not be written: Permission denied" and path.read_text() == "a line\n"
    path.chmod(0o600)
    assert inbox.clear(source) == "" and path.read_text() == ""


def test_control_ack_stays_a_truth_value(tmp_path, monkeypatch):
    path = _flag_file(tmp_path, monkeypatch, "BACKUP_ALERT")
    assert inbox.ack("telegram") is False and inbox.ack("backup") is True
    path.write_text("")
    assert inbox.ack("backup") is False
    monkeypatch.setattr(inbox, "BACKUP_ALERT", None)
    assert inbox.ack("backup") is False and inbox.clear("backup") == inbox.NOTHING

@pytest.mark.parametrize("name", ["AUTOMATION_ALERT", "GITHUB_ALERT", "HIVE_ALERT"])
@pytest.mark.parametrize("was", ["a line\n", None], ids=["there", "missing"])
def test_ack_keeps_a_line_that_is_added_to_an_alert_text_meanwhile(tmp_path, monkeypatch, name, was):
    """It was truncated with the rest, and nobody had read it."""
    path = _flag_file(tmp_path, monkeypatch, name, was or "")
    if was is None:
        path.unlink()
    real = inbox.read_text

    def then_newer(file):
        found = real(file)
        with open(path, "a") as f:
            f.write("newer\n")
        return found
    with monkeypatch.context() as patch:
        patch.setattr(inbox, "read_text", then_newer)
        assert inbox.clear(ALERTS[name][0]) == "the alert changed meanwhile"
    assert path.read_text() == (was or "") + "newer\n"
    assert inbox.clear(ALERTS[name][0]) == "" and path.read_text() == ""     # control: nothing is written meanwhile

@pytest.mark.parametrize("name,text", [("AUTOMATION_ALERT", "a line\n"), ("BACKUP_ALERT", FLAG), ("BACKUP_ALERT", "")], ids=["text", "flag", "empty-flag"])
def test_a_first_read_that_failed_is_not_called_a_change(tmp_path, monkeypatch, name, text):
    path = _flag_file(tmp_path, monkeypatch, name, text)
    with monkeypatch.context() as patch:
        patch.setattr(inbox, "_bytes", Mock(side_effect=[None, text.encode()]))
        assert inbox.clear(ALERTS[name][0]) == "the file could not be read"
    assert path.read_text() == text and os.listdir(path.parent) == [name]
