"""orchestrator-authored gate for Wave 3 — backup + supply-chain + upstream POSTURE source.
Pure headless reader; no textual. Fixtures mirror the REAL log formats on the box (2026-07-07)."""
import json
import os

import pytest

from fleet_tui.sources import posture
from .test_passback import _at_most


BACKUP = """\
- 2026-07-04 00:26 ✓ system-scripts mirror pushed
- 2026-07-05 04:24 ⚠ off-box backup ABORTED (repos): secret in a TRACKED file: | memory:inline — scrub before next backup
- 2026-07-05 04:24 ✓ system-scripts mirror pushed
- 2026-07-06 21:26 ✓ repos pushed (skills/memory/curation/hive/fleet_tui)
- 2026-07-07 00:54 ✓ repos pushed (skills/memory/curation/hive/fleet_tui)
- 2026-07-07 00:54 ✓ system-scripts mirror pushed
"""

SUPPLY = """\
- 2026-07-05 17:43 · alerts:0 · install-hooks:3 · new-since-last:0
- 2026-07-06 17:44 · alerts:0 · install-hooks:3 · new-since-last:0
- 2026-07-07 00:45 · alerts:2 · install-hooks:3 · new-since-last:1
"""

UPSTREAM = """\
## check 2026-07-05T10:00:00
- ollama: local `0.31.1` / latest `0.31.1` — current

## check 2026-07-06T15:47:03
- open-second-brain: local `1.22.0` / latest `1.24.0` — ⬆ BEHIND **[NEW since last check]** · CRITICAL — our Tier-2 brain (MCP)
- ollama: local `0.31.1` / latest `0.31.1` — current
- Hermes harness: local `2026.6.19` / latest `2026.7.1` — ⬆ BEHIND · CRITICAL — the agent framework
- syncthing: local `1.29.5` / latest `2.1.1` — ⬆ BEHIND · MED — Tier-2 brain sync
"""


def _setup(tmp_path, monkeypatch, backup=BACKUP, supply=SUPPLY, upstream=UPSTREAM,
           backup_alert=None, supply_alert=None):
    b = tmp_path / "BACKUP_LOG.md"; b.write_text(backup)
    s = tmp_path / "SUPPLY_CHAIN_LOG.md"; s.write_text(supply)
    u = tmp_path / "UPSTREAM_UPDATES.md"; u.write_text(upstream)
    ba = tmp_path / ".backup_alert"; ba.write_text(json.dumps(backup_alert or {}))
    sa = tmp_path / ".supply_chain_alert"; sa.write_text(json.dumps(supply_alert or {}))
    monkeypatch.setattr(posture, "BACKUP_LOG", str(b))
    monkeypatch.setattr(posture, "SUPPLY_LOG", str(s))
    monkeypatch.setattr(posture, "UPSTREAM", str(u))
    monkeypatch.setattr(posture, "BACKUP_ALERT", str(ba))
    monkeypatch.setattr(posture, "SUPPLY_ALERT", str(sa))


def test_backup_parses_last_good_and_abort(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    p = posture.snapshot()["backup"]
    assert p["last"]["ok"] is True and p["last"]["ts"] == "2026-07-07 00:54"
    assert p["last_repos_ok"] == "2026-07-07 00:54"
    assert p["last_mirror_ok"] == "2026-07-07 00:54"
    assert p["last_abort"] is not None
    assert p["last_abort"]["ts"] == "2026-07-05 04:24"
    assert "secret in a TRACKED file" in p["last_abort"]["reason"]
    assert p["alert_pending"] is False


def test_backup_alert_pending(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, backup_alert={"pending": True, "detail": "x"})
    assert posture.snapshot()["backup"]["alert_pending"] is True


def test_supply_parses_latest_row(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    p = posture.snapshot()["supply"]
    assert p["ts"] == "2026-07-07 00:45"
    assert p["alerts"] == 2 and p["install_hooks"] == 3 and p["new_since_last"] == 1
    assert p["alert_pending"] is False


def test_upstream_latest_block_only_and_criticals(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    p = posture.snapshot()["upstream"]
    assert p["checked"] == "2026-07-06T15:47:03"
    assert p["behind"] == 3               # osb + hermes + syncthing in the LATEST block only
    names = [c["name"] for c in p["critical"]]
    assert "open-second-brain" in names and "Hermes harness" in names
    assert "syncthing" not in names       # MED, not CRITICAL
    osb = next(c for c in p["critical"] if c["name"] == "open-second-brain")
    assert osb["local"] == "1.22.0" and osb["latest"] == "1.24.0"


def test_missing_files_degrade_safely(tmp_path, monkeypatch):
    # point at nonexistent paths — must return a well-formed snapshot, never raise
    monkeypatch.setattr(posture, "BACKUP_LOG", str(tmp_path / "no1"))
    monkeypatch.setattr(posture, "SUPPLY_LOG", str(tmp_path / "no2"))
    monkeypatch.setattr(posture, "UPSTREAM", str(tmp_path / "no3"))
    monkeypatch.setattr(posture, "BACKUP_ALERT", str(tmp_path / "no4"))
    monkeypatch.setattr(posture, "SUPPLY_ALERT", str(tmp_path / "no5"))
    snap = posture.snapshot()
    assert snap["backup"]["last"] is None and snap["backup"]["last_abort"] is None
    assert snap["backup"]["alert_pending"] is False
    assert snap["supply"]["ts"] is None and snap["supply"]["alerts"] == 0
    assert snap["upstream"]["behind"] == 0 and snap["upstream"]["critical"] == []


def test_snapshot_shape_always_complete(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch)
    snap = posture.snapshot()
    assert set(snap.keys()) == {"backup", "supply", "upstream"}
    for k in ("last", "last_repos_ok", "last_mirror_ok", "last_abort", "alert_pending"):
        assert k in snap["backup"]
    for k in ("ts", "alerts", "install_hooks", "new_since_last", "alert_pending"):
        assert k in snap["supply"]
    for k in ("behind", "critical", "checked"):
        assert k in snap["upstream"]


DAMAGED = {"cut-off": b'{"pending": tr', "list": b'[{"pending": true}]', "no-text": b'{"pending": true, "detail": "caf\xe9"}'}


def _panel(tmp_path, monkeypatch, name, content):
    """The panel's lines and both flags, with `content` in one flag file (None: it may not be opened)."""
    from fleet_tui.widgets.format import format_posture
    _setup(tmp_path, monkeypatch)
    path = tmp_path / {"backup": ".backup_alert", "supply": ".supply_chain_alert"}[name]
    if content is None:
        path.chmod(0)
    else:
        path.write_bytes(content)
    snap = posture.snapshot()
    return format_posture(snap).split("\n"), {key: snap[key]["alert_pending"] for key in ("backup", "supply")}


@pytest.mark.parametrize("name,other", [("backup", "supply"), ("supply", "backup")])
@pytest.mark.parametrize("content", [*DAMAGED.values(), None], ids=[*DAMAGED, "no-permission"])
def test_a_flag_file_that_could_not_be_read_is_named_in_the_panel(tmp_path, monkeypatch, name, other, content):
    """The panel looked as if no alert was pending."""
    quiet, _ = _panel(tmp_path, monkeypatch, name, b"{}")
    lines, pending = _panel(tmp_path, monkeypatch, name, content)
    message = f"[red]⚠ {name} flag could not be read — see INBOX[/]"
    assert [line for line in lines if line not in quiet] == [message]
    assert [line for line in lines if line != message] == quiet and pending == {name: None, other: False}


def test_an_unreadable_supply_flag_is_named_without_a_scan_log(tmp_path, monkeypatch):
    from fleet_tui.widgets.format import format_posture
    _setup(tmp_path, monkeypatch, supply="")
    (tmp_path / ".supply_chain_alert").write_text("{")
    lines = format_posture(posture.snapshot()).split("\n")
    assert "[red]⚠ supply flag could not be read — see INBOX[/]" in lines and "[gray]supply: no scan log[/]" in lines


@pytest.mark.parametrize("name", ["backup", "supply"])
@pytest.mark.parametrize("content,pending", [(b"", False), (b"\n", False), (b'{"pending": false}', False), (b'{"detail": "d"}', False),
                                             (b'{"pending": true}', True), (b'{"pending": 1}', True)], ids=str)
def test_control_a_flag_file_that_can_be_read_is_pending_or_not(tmp_path, monkeypatch, name, content, pending):
    lines, found = _panel(tmp_path, monkeypatch, name, content)
    assert found[name] is pending and "could not be read" not in "\n".join(lines)
    assert any("pending" in line for line in lines) is pending


async def _shown(monkeypatch, width=120):
    """The lines of the POSTURE panel for the files as they are."""
    app_module = pytest.importorskip("fleet_tui.app")
    data = {**app_module.gather_data(), "posture": posture.snapshot()}
    monkeypatch.setattr(app_module, "gather_data", lambda: data)
    app = app_module.FleetTUI()
    async with app.run_test(size=(width, 60)) as pilot:
        await pilot.pause()
        app._data = data
        app._paint()
        await pilot.pause()
        return str(app.query_one("#posture").render()).split("\n")


NO_BACKUP, NO_SUPPLY, NO_UPSTREAM = ["backup: no log", "  no good push recorded"], "supply: no scan log", "upstream: no log"


@pytest.mark.parametrize("log", ["missing", "empty", "no scan in it"])
async def test_a_pending_alert_is_shown_without_a_log(tmp_path, monkeypatch, log):
    """The supply half said "no scan log" and nothing about the alert."""
    _setup(tmp_path, monkeypatch, "" if log != "no scan in it" else "# log\n", "" if log != "no scan in it" else "# log\n", "",
           backup_alert={"pending": True}, supply_alert={"pending": True})
    if log == "missing":
        for name in ("BACKUP_LOG.md", "SUPPLY_CHAIN_LOG.md"):
            (tmp_path / name).unlink()
    assert await _shown(monkeypatch) == [
        "⚠ backup ALERT pending — clear in INBOX", *NO_BACKUP, NO_SUPPLY + "  ⚠ alert pending", NO_UPSTREAM]


async def test_control_without_an_alert_or_with_a_log_the_panel_is_as_before(tmp_path, monkeypatch):
    _setup(tmp_path, monkeypatch, "", "", "")
    assert await _shown(monkeypatch) == [*NO_BACKUP, NO_SUPPLY, NO_UPSTREAM]
    _setup(tmp_path, monkeypatch, upstream="", supply_alert={"pending": True})
    assert (await _shown(monkeypatch))[-2] == "supply 2026-07-07 00:45 · alerts:2 · hooks:3 · new:1  ⚠ alert pending"


# ---- a log that is there and could not be read is not a missing one ----

LOGS = {"BACKUP_LOG.md": ("backup", "backup: log could not be read"), "SUPPLY_CHAIN_LOG.md": ("supply", "supply: scan log could not be read"),
        "UPSTREAM_UPDATES.md": ("upstream", "upstream: log could not be read")}


def _spoil(path, how):
    path.unlink()
    if how == "pipe":
        os.mkfifo(path)
    elif how == "directory":
        path.mkdir()
    else:
        path.write_bytes(b"\xff" if how == "no-text" else b"- x")
        path.chmod(0 if how == "no-permission" else 0o600)


@pytest.mark.parametrize("name", LOGS)
@pytest.mark.parametrize("how", ["pipe", "no-permission", "no-text", "directory"])
async def test_a_log_that_could_not_be_read_is_named_and_the_others_stay(tmp_path, monkeypatch, name, how):
    """A pipe stopped the refresh, and any other such log looked like none, or like nothing to update."""
    _setup(tmp_path, monkeypatch, backup_alert={"pending": True}, supply_alert={"pending": True})
    whole = await _shown(monkeypatch)
    _spoil(tmp_path / name, how)
    part, said = LOGS[name]
    with _at_most(2):
        snap = posture.snapshot()
    assert {key: snap[key]["unread"] for key in snap} == {key: key == part for key in snap}
    lines = await _shown(monkeypatch)
    if part == "backup":
        assert lines == [whole[0], said, *whole[4:]] and whole[4].startswith("supply ")
    elif part == "supply":
        assert lines == [*whole[:4], said + "  ⚠ alert pending", *whole[5:]]
    else:
        assert lines == [*whole[:5], said]


@pytest.mark.parametrize("name", LOGS)
async def test_control_a_missing_log_is_not_an_unread_one(tmp_path, monkeypatch, name):
    _setup(tmp_path, monkeypatch)
    (tmp_path / name).unlink()
    assert not any(part.get("unread") for part in posture.snapshot().values())
    assert "could not be read" not in "\n".join(await _shown(monkeypatch))


CURRENT = "- ollama: local `0.31.1` / latest `0.31.1` — current\n"
WITHOUT_A_CHECK = {"missing": None, "empty": "", "blank": " \n\n", "title-only": "# Upstream\n", "no-heading": CURRENT, "heading-without-a-time": "## check\n" + CURRENT}


@pytest.mark.parametrize("log", WITHOUT_A_CHECK.values(), ids=WITHOUT_A_CHECK)
async def test_an_upstream_log_without_a_check_does_not_say_that_all_is_current(tmp_path, monkeypatch, log):
    """It said "upstream: all current", in green, also without a file."""
    from fleet_tui.widgets.format import format_posture
    _setup(tmp_path, monkeypatch, upstream=log or "")
    if log is None:
        (tmp_path / "UPSTREAM_UPDATES.md").unlink()
    assert format_posture(posture.snapshot()).split("\n")[-1] == "[gray]upstream: no log[/]"
    lines = await _shown(monkeypatch)
    assert lines[-1] == NO_UPSTREAM and [line for line in lines if "upstream" in line] == [NO_UPSTREAM]


@pytest.mark.parametrize("log,shown", [("## check 2026-07-06T15:47:03\n" + CURRENT, ["upstream: all current"]), ("## check 2026-07-06\n", ["upstream: all current"]),
                                       (UPSTREAM, ["upstream 3 behind, 2 CRITICAL"])], ids=["current", "no-row", "behind"])
async def test_control_an_upstream_log_with_a_check_is_shown_as_before(tmp_path, monkeypatch, log, shown):
    _setup(tmp_path, monkeypatch, upstream=log)
    assert [line for line in await _shown(monkeypatch) if line.startswith("upstream")] == shown


# ---- a row of the last check that cannot be parsed is not current ----

HEAD, NOTES = "## check 2026-07-06T15:47:03\n", "\n- **HOLD** the harness for now\nthe reasons:\n- it is late, and we are BEHIND on purpose\n| a | table |\n"
NOT_ONE, NONE = "⚠ upstream: 1 row could not be used", "upstream: the last check could not be read"
PASSED_OVER = {
    "cut-off": (CURRENT + "- syncthing: local `1.2", [NOT_ONE]), "cut-off-then-rows": ("- sync\n" + CURRENT * 2, [NOT_ONE]),
    "no-backticks": (CURRENT + "- a: local 1 / latest 2 — ⬆ BEHIND · CRITICAL — x\n", [NOT_ONE]), "other-words": (CURRENT + "- a 1 to 2 — ⬆ BEHIND\n", [NOT_ONE]),
    "no-local": (CURRENT + "- a `1` / latest `1` — current\n", [NOT_ONE]),
    "two-and-notes": ("- x\n- [/y]\n" + CURRENT + NOTES, ["⚠ upstream: 2 rows could not be used"]),
    "beside-one-behind": ("- x\n- b: local `1` / latest `2` — ⬆ BEHIND · MED\n", ["upstream 1 behind", NOT_ONE]),
    "none-of-them": ("- a 1 to 2 — BEHIND\n- b\n", [NONE]), "a-table": ("| a | 1 | 2 | BEHIND |\n", [NONE]), "other-bullets": (CURRENT.replace("- ", "* "), [NONE])}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("rows,said", PASSED_OVER.values(), ids=PASSED_OVER)
async def test_a_row_of_the_check_that_cannot_be_parsed_is_not_all_current(tmp_path, monkeypatch, rows, said, width):
    """It was passed over, and the panel said "upstream: all current"."""
    _setup(tmp_path, monkeypatch, upstream=HEAD + rows)
    assert [line for line in await _shown(monkeypatch, width) if "upstream" in line] == said


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("before,rows", [("", CURRENT), ("", CURRENT + NOTES), (HEAD + "- x\n", CURRENT), ("- x\n", CURRENT), ("", "")],
                         ids=["rows", "rows-and-notes", "an-older-check", "above-the-check", "no-line"])
async def test_control_notes_and_older_checks_are_no_rows_of_the_last_one(tmp_path, monkeypatch, before, rows, width):
    _setup(tmp_path, monkeypatch, upstream=before + HEAD + rows)
    assert (await _shown(monkeypatch, width))[-1] == "upstream: all current"


# ---- a row whose own check failed is not current ----

FAILED = "- gemma: local `2.0` / latest `ERR:HTTP Error 429: Too Many Requests` — ERR\n"
BEHIND_ONE = "- b: local `1` / latest `2` — ⬆ BEHIND · MED\n"
CHECK_FAILED = {
    "one": (CURRENT + FAILED + CURRENT, ["⚠ upstream: 1 row could not be checked"]), "all": (FAILED * 2, ["⚠ upstream: 2 rows could not be checked"]),
    "local": (CURRENT + "- b: local `ERR` / latest `2` — current\n", ["⚠ upstream: 1 row could not be checked"]),
    "empty": (CURRENT + "- b: local `` / latest `2` — current\n- c: local `1` / latest ` ` — current\n", ["⚠ upstream: 2 rows could not be checked"]),
    "beside-one-behind": (BEHIND_ONE + FAILED, ["upstream 1 behind", "⚠ upstream: 1 row could not be checked"]),
    "beside-one-not-parsed": ("- x\n" + FAILED, [NOT_ONE, "⚠ upstream: 1 row could not be checked"])}
VALUES = ["error: timeout", "Error", "err", "Err:x", "URLError: x", "HTTPError", "HTTP Error 429", "rate limit error", "(eRrOr: timeout)", "[error]", "fetch_error", "404 error"]
CHECK_FAILED.update({f"text-{at}": (CURRENT + f"- b: local `1` / latest `{value}` — current\n- c: local `{value}` / latest `1` — current\n",
                                    ["⚠ upstream: 2 rows could not be checked"]) for at, value in enumerate(VALUES)})
CHECK_FAILED.update({f"status-{at}": (CURRENT + f"- b: local `1` / latest `timed out` {status}\n", ["⚠ upstream: 1 row could not be checked"])
                     for at, status in enumerate(["— ERR", "— ERROR (no answer)", "- err", "— ⚠ Error: no answer"])})
CHECK_FAILED.update({f"behind-{at}": (CURRENT + BEHIND_ONE + row, ["upstream 2 behind", "⚠ upstream: 1 row could not be checked"]) for at, row in enumerate([
    "- c: local `1` / latest `error: x` — ⬆ BEHIND · MED\n", "- c: local `ERR` / latest `2` — ⬆ BEHIND · MED\n", "- c: local `1` / latest `2` — ERR ⬆ BEHIND\n"])})
CHECKED = {"unknown-local": (CURRENT + "- b: local `?` / latest `2` — current\n", ["upstream: all current"]),
           "held": ("- b: local `1` / latest `2` — ⏸ HELD (behind)\n", ["upstream: all current"]), "a-name": ("- ERR: local `1` / latest `1-ERR` — current\n", ["upstream: all current"]),
           "a-name-with-error": ("- error: local `thiserror-2.0` / latest `thiserror-2.0` — current\n- b: local `1.0-error-fix` / latest `2-error` — current\n", ["upstream: all current"]),
           "a-version-with-error": ("- b: local `1.2.3+fixerror` / latest `v1.2.3+fixerror` — current\n- c: local `V2-fixerror` / latest `2_error` — current\n- d: local `main-error` / latest `main.error` — current\n", ["upstream: all current"]),
           "words": ("- a: local `v1` / latest `v1` — current, no error\n- b: local `1` / latest `1` — errata read\n", ["upstream: all current"]),
           "behind-without-a-version": ("- b: local `` / latest `2` — ⬆ BEHIND · MED\n", ["upstream 1 behind"]),
           "an-older-check": (FAILED + "\n" + HEAD + CURRENT, ["upstream: all current"])}


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("rows,said", CHECK_FAILED.values(), ids=CHECK_FAILED)
async def test_a_row_whose_check_failed_is_not_all_current(tmp_path, monkeypatch, rows, said, width):
    """It counted as current. It is no alert either: the title of the panel has no mark."""
    from fleet_tui.app import _posture_attention
    from fleet_tui.widgets.format import format_posture
    _setup(tmp_path, monkeypatch, upstream=HEAD + rows)
    assert [line for line in await _shown(monkeypatch, width) if "upstream" in line] == said
    snap = posture.snapshot()
    assert format_posture(snap).split("\n")[-1] == f"[yellow]{said[-1]}[/]" and _posture_attention(snap) is False


@pytest.mark.parametrize("width", [80, 120, 200])
@pytest.mark.parametrize("rows,said", CHECKED.values(), ids=CHECKED)
async def test_control_a_row_that_was_checked_is_shown_as_before(tmp_path, monkeypatch, rows, said, width):
    _setup(tmp_path, monkeypatch, upstream=HEAD + rows)
    assert [line for line in await _shown(monkeypatch, width) if "upstream" in line] == said
