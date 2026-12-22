"""orchestrator-authored gate for the v3.12 inbox alert-channel extension (spec_inbox_alerts.md).
Pure-source tests — no textual, no I/O beyond tmp fixtures."""
import json
import sys

import pytest

from fleet_tui.sources import inbox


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
    assert item.body.endswith("\n1 line(s) could not be read; ack clears them too:\n  \tnot JSON  ")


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


def test_a_file_without_a_usable_line_gives_no_item():
    """As specs/spec_inbox_alerts.md says."""
    assert inbox.automation_item("\n".join(UNUSABLE.values())) is None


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
