"""Tests for the display formatters in fleet_tui/widgets/format.py."""
import re
import pytest


def _strip(s):
    """Remove Rich color markup so content/layout assertions ignore the coloring."""
    return re.sub(r"\[/?[^\]]*\]", "", s)
from fleet_tui.models import Job, InboxItem, HealthSnapshot, LoadedModel, FocusState
from fleet_tui.widgets.format import format_jobs, format_inbox, format_health, format_focus, format_models


def test_format_jobs_empty():
    """Test formatting an empty list of jobs."""
    assert format_jobs([]) == "(no jobs)"


def test_format_jobs_with_data():
    """Test formatting a list of jobs with data."""
    jobs = [
        Job(id="1", name="hf-watch", kind="cron", schedule="every 240m", last_status="ok"),
        Job(id="2", name="x", kind="systemcron", schedule="0 0 * * *", last_status="unknown")
    ]
    result = format_jobs(jobs)
    assert "hf-watch" in result
    assert "OK" in result
    assert "x" in result
    assert "~" not in result  # unknown status is now blank, not a noisy "~"


def test_format_inbox_empty():
    """Test formatting an empty list of inbox items."""
    assert format_inbox([]) == "inbox clear"


def test_format_inbox_with_data():
    """Test formatting a list of inbox items with data."""
    items = [
        InboxItem(source="github", title="alert", priority="crit", detail="d1"),
        InboxItem(source="hf", title="digest", priority="fyi", detail="d2")
    ]
    result = format_inbox(items)
    assert "[!]" in result
    assert "alert" in result
    assert "[.]" in result
    assert "digest" in result


def test_format_health_with_data():
    """Test formatting a health snapshot with data."""
    snap = HealthSnapshot(
        services={"hermes-gateway": True, "openrgb-server": False},
        loaded=[LoadedModel(name="qwen3-coder:30b", gb=18.6)],
        vram_note="1 model(s) span both cards",
        critical_caps=[{"cap": "ollama", "ok": True}, {"cap": "harness", "ok": False}]
    )
    result = _strip(format_health(snap))
    assert "hermes-gateway up" in result
    assert "openrgb-server DOWN" in result
    assert "qwen3-coder:30b 18.6GB" in result
    assert "vram:" in result
    assert "ollama ok" in result
    assert "harness FAIL" in result


def test_format_health_empty():
    """Test formatting an empty health snapshot."""
    snap = HealthSnapshot()
    result = format_health(snap)
    # Not "DOWN" and not a bare "(none)": the row names the variable that fills it.
    assert "services: none set up" in result and "FLEET_TUI_SERVICES" in result
    assert "DOWN" not in result
    assert "red" not in result, "the colour tests search the whole panel for this word"
    assert "loaded: none" in result
    assert "vram:" not in result  # Empty note should be skipped


def test_format_focus_on():
    """Test formatting a focus state that is on."""
    state = FocusState(on=True, scope="noisy", since="2026-07-02T00:00:00")
    result = format_focus(state)
    assert "FOCUS ON" in result
    assert "noisy" in result
    assert "since" in result


def test_format_focus_off():
    """Test formatting a focus state that is off."""
    state = FocusState(on=False)
    result = format_focus(state)
    assert result == "focus: off"


def test_format_jobs_running_marker():
    from fleet_tui.models import Job
    out = format_jobs([Job(id="1", name="hive-lint", kind="cron", schedule="daily", running=True)])
    assert "▶" in out and "hive-lint" in out


def test_format_models_kanban():
    from fleet_tui.models import ModelState
    raw = format_models([
        ModelState(name="qwen3-coder:30b", loaded=True, gb=18.6, idle_in="4m", busy=False),
        ModelState(name="gemma4:12b", loaded=False),
    ])
    out = _strip(raw)
    # 3 kanban columns
    assert "IN-FLIGHT" in out and "LOADED" in out and "IDLE" in out
    # loaded-not-busy → LOADED column with VRAM + idle countdown; name is family-colored
    assert "qwen3-coder:30b" in out and "18.6GB" in out and "(4m)" in out
    assert "[cyan]qwen3-coder:30b[/]" in raw   # qwen family color
    assert "1 on disk" in out
    assert format_models([]) == "(no models)"
    # busy/in-flight model shows in IN-FLIGHT
    busy = _strip(format_models([ModelState(name="m", loaded=True, gb=1.0, busy=True)]))
    assert "IN-FLIGHT (1)" in busy and "● m" in busy


def test_format_coding():
    from fleet_tui.models import ModelState
    from fleet_tui.widgets.format import format_coding
    models = [
        ModelState(name="qwen3-coder:30b", loaded=True, gb=18.6, busy=True),
        ModelState(name="gemma4:12b", loaded=True, gb=8.1, idle_in="3m", busy=False),
    ]
    dispatches = [
        {"leg": "codex-fleet", "brief": "refactor the chain runner", "when": "10:02", "running": True},
        {"leg": "grok-research", "brief": "survey new coders", "when": "09:40", "running": False},
    ]
    raw = format_coding(dispatches, models, 47)
    out = _strip(raw)
    # GPU util shown + computing flag (>=20)
    assert "47%" in out and "computing" in out
    # active dispatch (running) surfaced; completed one under recent
    assert "codex-fleet" in out and "refactor the chain runner" in out
    assert "grok-research" in out and "RECENT DISPATCHES" in out
    # in-VRAM models, busy vs warm, family-colored
    assert "qwen3-coder:30b" in out and "in-flight" in out
    assert "gemma4:12b" in out and "warm" in out
    assert "[cyan]qwen3-coder:30b[/]" in raw
    # idle / empty degrade cleanly (no crash, helpful text)
    idle = _strip(format_coding([], [], 3))
    assert "idle" in idle and "none running" in idle and "none loaded" in idle


def test_sparkline():
    from fleet_tui.widgets.format import sparkline, _SPARK
    assert sparkline([], 0, 100) == ""
    s = sparkline([0, 50, 100], 0, 100)          # low → mid → high
    assert s[0] == _SPARK[0] and s[-1] == _SPARK[-1] and _SPARK.index(s[1]) in (3, 4)
    # out-of-range values clamp, never index-error
    assert sparkline([-10, 200], 0, 100) == _SPARK[0] + _SPARK[-1]
    assert len(sparkline([1, 2, 3, 4], 0, 10)) == 4


def test_format_health_disk_and_trends():
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.widgets.format import format_health
    # disk: low free % → red
    snap = HealthSnapshot(disk_free_gb=10, disk_total_gb=500)
    out = _strip(format_health(snap))
    assert "disk: 10/500GB free" in out
    assert "[red]10[/]" in format_health(snap)              # <8% free → red
    # healthy disk → lighter green
    snap2 = HealthSnapshot(disk_free_gb=300, disk_total_gb=500)
    assert "[palegreen]300[/]" in format_health(snap2)
    # sparkline TREND graphs removed — GPU util % now shows inline on the gpu line, colored by load band
    g = HealthSnapshot(gpu=[{"used": 2000, "total": 16000, "temp": 39, "util": 23},
                            {"used": 15000, "total": 16000, "temp": 80, "util": 95}])
    raw = format_health(g)
    out2 = _strip(raw)
    assert "trends:" not in out2
    assert "gpu0:" in out2 and "23%" in out2 and "gpu1:" in out2 and "95%" in out2
    assert "[palegreen]23%[/]" in raw    # low util → lighter green
    assert "[red]95%[/]" in raw          # near-full util → red


def test_format_health_bridges():
    from fleet_tui.models import HealthSnapshot
    from fleet_tui.widgets.format import format_health
    # PC reachable + telegram up → both green
    net = {"pc": {"link_up": True, "reachable": True, "ip": "192.0.2.1"},
           "telegram": {"gateway_up": True, "poller": True, "last_seen_mtime": 1.0}}
    out = format_health(HealthSnapshot(), net=net)
    assert "bridges: PC" in _strip(out) and "[green]up[/]" in out
    # link up but PC unreachable → link-only (yellow); telegram down → red
    net2 = {"pc": {"link_up": True, "reachable": False}, "telegram": {"gateway_up": False}}
    o2 = format_health(HealthSnapshot(), net=net2)
    assert "link-only" in _strip(o2) and "[red]down[/]" in o2
    # no net → no bridges line (unchanged)
    assert "bridges" not in _strip(format_health(HealthSnapshot()))
    # codex bridge UP → segment shown
    net3 = {"pc": {"reachable": True}, "telegram": {"gateway_up": True},
            "codex": {"state": "up", "host_label": "WinPC"}}
    assert "codex↔WinPC" in _strip(format_health(HealthSnapshot(), net=net3))
    net3["codex"].pop("host_label")
    assert "codex↔peer" in _strip(format_health(HealthSnapshot(), net=net3))
    # codex bridge DISABLED (owner-parked) → segment omitted, not shown as "off"
    net4 = {"pc": {"reachable": True}, "telegram": {"gateway_up": True},
            "codex": {"state": "disabled", "host_label": "WinPC"}}
    o4 = _strip(format_health(HealthSnapshot(), net=net4))
    assert "bridges: PC" in o4 and "codex" not in o4


def test_format_models_animation():
    from fleet_tui.models import ModelState
    from fleet_tui.widgets.format import format_models
    from fleet_tui.widgets import anim
    busy = [ModelState(name="qwen3-coder:30b", loaded=True, gb=18.6, busy=True)]
    # static: solid ● marker
    assert "●" in _strip(format_models(busy))
    # animated: the in-flight marker becomes the spinner frame (pulsing)
    anim.set_style("braille", True)
    out = format_models(busy, frame=3)
    assert anim.spin(3) in _strip(out)


def test_colorize_log():
    from fleet_tui.widgets.format import _colorize_log
    out = _colorize_log(
        "[2026-07-03 05:40:01] start\n"
        "ERROR failed to reach [/api/ps]\n"
        "WARNING retrying\n"
        "done: wrote file"
    )
    lines = out.splitlines()
    assert "[dim]" in lines[0]                     # leading timestamp dimmed
    assert "[red]" in lines[1] and "\\[/api/ps]" in lines[1]   # error red + bracket ESCAPED (markup-safe)
    assert "[yellow]" in lines[2]                 # warning yellow
    assert "[green]" in lines[3]                   # success green
    # word-boundaried: 'broken'/'token' must NOT match 'ok'
    assert "[green]" not in _colorize_log("the build is broken")
    assert _colorize_log("") == "" and _colorize_log(None) == ""


def test_model_family_colors():
    from fleet_tui.widgets.format import _model_color, _model_family
    # same family (qwen) → same color, regardless of variant
    assert _model_color("qwen3-coder:30b") == _model_color("qwen3.6:35b-a3b-q4_K_M")
    assert _model_family("hf.co/deepreinforce-ai/Ornith-1.0-9B-GGUF:Q4_K_M") == "ornith"
    # different families → different colors (qwen vs gemma)
    assert _model_color("qwen3-coder:30b") != _model_color("gemma4:12b")


def test_format_health_temps():
    from fleet_tui.models import HealthSnapshot
    out = format_health(HealthSnapshot(cpu_temp=54, ssd_temp=38, ssd_ext_temp=30))
    assert "[palegreen]" in out  # temps are colored by threshold (lighter green when healthy)
    stripped = _strip(out)
    assert "cpu 54°C" in stripped and "ssd 38°C" in stripped and "ssd2 30°C" in stripped
    # a HOT temp goes red
    assert "[red]" in format_health(HealthSnapshot(cpu_temp=95))
    # temps omitted when unknown (0)
    assert "cpu" not in format_health(HealthSnapshot())


def test_clean_model_name():
    from fleet_tui.widgets.format import _clean_model_name
    # HF registry noise stripped, GGUF marker dropped, quant kept
    assert _clean_model_name("hf.co/deepreinforce-ai/Ornith-1.0-35B-GGUF:Q4_K_M") == "Ornith-1.0-35B:Q4_K_M"
    assert _clean_model_name("hf.co/LiquidAI/LFM2.5-8B-A1B-GGUF:Q4_K_M") == "LFM2.5-8B-A1B:Q4_K_M"
    # standard ollama names untouched
    assert _clean_model_name("qwen3-coder:30b") == "qwen3-coder:30b"
    assert _clean_model_name("gemma4:12b") == "gemma4:12b"
    assert _clean_model_name("glm-flash:latest") == "glm-flash:latest"
    # llama-server sidecars (port-tagged): strip the redundant GGUF dash-quant so the name fits the
    # kanban column (else it truncates and loses its family color → the "gray" bug). Only when a
    # `(:port)` suffix follows — ollama colon-quants above stay untouched.
    assert _clean_model_name("gemma4-e4b-q4-k-m (:8336)") == "gemma4-e4b (:8336)"
    assert _clean_model_name("glm-4.7-flash-q4_k_m (:8090)") == "glm-4.7-flash (:8090)"
    # a dash-quant WITHOUT a sidecar suffix must NOT be stripped (safety: never touch ollama names)
    assert _clean_model_name("weird-q4-k-m:latest") == "weird-q4-k-m:latest"


def test_sidecar_cell_fits_and_keeps_family_color():
    """Regression for the owner-reported 'gray + 0GB' sidecar: the shortened name must fit the kanban
    column so _pad_markup keeps the family color (not drop it on truncation) and the GB stays visible."""
    from fleet_tui.widgets.format import format_models
    from fleet_tui.models import ModelState
    s = ModelState(name="gemma4-e4b-q4-k-m (:8336)", loaded=True, gb=0.3, busy=True)
    out = format_models([s])
    plain = _strip(out)
    assert "gemma4-e4b (:8336)" in plain           # display shortened
    assert "0.3GB" in plain                          # GB not truncated away
    assert "[green]gemma4-e4b (:8336)[/]" in out     # family color PRESERVED (the anti-"gray" assert)


# --- text from outside is shown as it is, in every panel, modal and notification ---

# id -> (value, on one line, over its own lines). A blank follows a "\" at the end, so that it cannot escape a tag.
ODD_TEXT = {
    "plain": ("nightly sweep", "nightly sweep", "nightly sweep"),
    "unfinished-tag": ("[link='", "[link='", "[link='"),
    "capital-tag": ("[B]", "[B]", "[B]"),
    "closing-tag": ("[/x]", "[/x]", "[/x]"),
    "auto-close": ("[/]", "[/]", "[/]"),
    "tags": ("[b]x[/b]", "[b]x[/b]", "[b]x[/b]"),
    "digit-tag": ("12:00] [b", "12:00] [b", "12:00] [b"),
    "backslash": ("a\\", "a\\ ", "a\\ "),
    "backslash-close": ("\\[/]", "\\[/]", "\\[/]"),
    "backslash-tag": ("a\\\\[b]x", "a\\\\[b]x", "a\\\\[b]x"),
    "line-break": ("a\nb\tc", "a b c", "a\nb\tc"),
    "escape": ("a\x1b[2Jb\x9b\x00", "a [2Jb  ", "a [2Jb  "),
    "right-to-left": ("\u202eabc\u200f", "\u202eabc\u200f", "\u202eabc\u200f"),
    "surrogate": ("caf\udce9", "caf?", "caf?"),
    "long-number": (10 ** 400, "1" + "0" * 400, "1" + "0" * 400),
    "nan": (float("nan"), "nan", "nan"),
    "infinity": (float("-inf"), "-inf", "-inf"),
    "boolean": (True, "True", "True"),
    "negative": (-5, "-5", "-5"),
}
MODAL_TEXT = ("plain", "unfinished-tag", "capital-tag", "closing-tag", "backslash", "line-break", "escape", "long-number", "boolean")
odd_text = pytest.mark.parametrize("value,line,block", ODD_TEXT.values(), ids=ODD_TEXT)


def _shown(markup):
    """What Textual's own parser makes of `markup`."""
    return pytest.importorskip("textual.content").Content.from_markup(markup).plain


@odd_text
def test_jobs_show_text_as_it_is(value, line, block):
    job = dict(id="1", name=value, schedule=value)
    assert _shown(format_jobs([Job(**job, last_status="ok"), Job(**job, kind="systemcron"), Job(**job, running=True)])) == (
        f"OK {line}  {line}\n   {line}  {line}\n▶  {line}  {line}")
    assert _shown(format_jobs([Job(**job, running=True)], 0))[1:] == f" running  {line}  {line}"


@odd_text
def test_the_inbox_shows_text_as_it_is(value, line, block):
    items = [InboxItem("dep", value, detail=value, priority=priority) for priority in ("crit", "normal", "fyi")]
    assert _shown(format_inbox(items)) == "\n".join(f"{mark} {line} - {line}" for mark in ("[!]", "[•]", "[.]"))


@odd_text
def test_playlists_show_text_as_it_is(value, line, block):
    from fleet_tui.models import Playlist
    from fleet_tui.widgets.format import format_research_playlists
    first, hint = _shown(format_research_playlists([Playlist(value)])).split("\n")
    assert first == f"▶ check  {line}   never checked" and hint.startswith("click a playlist")


@odd_text
def test_ops_show_text_as_it_is(value, line, block):
    from fleet_tui.models import OpsItem
    from fleet_tui.widgets.format import format_ops_detail, format_ops_list
    job = Job(value, value, kind=value, schedule=value, next_run=value, last_status=value, command=value)
    items = [OpsItem("a", "loop", value, "ok", source_ref=job), OpsItem("b", "loop", value, "idle", source_ref=job)]
    # A title has 26 characters, a schedule none to spare or cut.
    rows = _shown(format_ops_list(items, "a")).split("\n")
    assert rows[0].rstrip() == f"▸ ↻ OK  {line[:26]:26} {'':9} {line}".rstrip()
    assert rows[1].rstrip() == f"  ↻     {line[:26]:26} {'':9} {line}".rstrip()
    item = OpsItem("a", value, value, value, detail=value, source_ref=job)
    assert _shown(format_ops_detail(item)) == "\n".join((
        f"kind: {line}", f"title: {line}", f"status: {line}", "last run: never", f"schedule: {line}", f"next run: {line}",
        f"last exit: {line}", f"command: {line[:120]}", block, f"source: {_shown_pair(value)}"))
    item = OpsItem("a", "dispatch", "t", "ok", source_ref={"brief": value, "leg": value})
    assert _shown(format_ops_detail(item)).split("\n", 4)[4] == f"brief: {block[:120]}\nsource: {line}"


def _shown_pair(value):
    """`value · value` in the source line, where a blank follows only the last "\\"."""
    line = next(line for odd, line, _ in ODD_TEXT.values() if odd is value)
    return f"{line.rstrip() if line.endswith(chr(92) + ' ') else line} · {line}"


@pytest.mark.parametrize("busy", [False, True])
@pytest.mark.parametrize("name,shown", [("caf\udce9", "caf? 1.0GB"), ("a\nb", "a b 1.0GB"),
                                        ("caf\udce9" + "x" * 40, "caf?" + "x" * 24), ("a\nb" + "x" * 40, "a b" + "x" * 25)])
def test_a_model_name_stays_in_its_cell(name, shown, busy):
    """The panel has a header and one row for each model, and its text can be encoded, also when a name is cut."""
    from fleet_tui.models import ModelState
    rows = _shown(format_models([ModelState(name=name, loaded=True, busy=busy, gb=1.0)])).split("\n")
    start = 0 if busy else 30
    assert len(rows) == 2 and f"{'●' if busy else '◍'} {shown}" == rows[1][start:start + 30].rstrip(" —")
    assert rows[1][start + 30] == "—", "the next column begins where it always does"


@pytest.mark.parametrize("odd", ["[B]", "[/x]", "[link='", "\\"])
def test_a_long_ops_title_is_cut_and_shown_as_it_is(odd):
    Content = pytest.importorskip("textual.content").Content
    from fleet_tui.models import OpsItem
    from fleet_tui.widgets.format import format_ops_list
    title = f"nightly {odd} sweep of the whole tree"
    items = [OpsItem("a", "loop", title, "ok", source_ref=Job("1", "j", schedule="[hourly]"))]
    assert _shown(format_ops_list(items, "a")) == f"▸ ↻ OK  {title[:26]}{'':11}[hourly]"
    # The cut falls directly behind the backslash.
    items[0].title = "n" * 25 + "\\" + odd
    assert _shown(format_ops_list(items)) == f"  ↻ OK  {'n' * 25}\\{'':11}[hourly]"
    # 26 characters are not cut, and keep the colour of the selected row.
    items[0].title = "n" * (26 - len(odd)) + odd
    assert _shown(format_ops_list(items, "a")) == f"▸ ↻ OK  {items[0].title}{'':11}[hourly]"
    row = Content.from_markup(format_ops_list(items, "a"))
    assert items[0].title in [row.plain[span.start:span.end].strip() for span in row.spans if str(span.style) == "b green"]
    # A lone surrogate is replaced before the cut, not lost to it.
    items[0].title = f"caf\udce9 {odd} sweep of the whole tree"
    assert _shown(format_ops_list(items)) == f"  ↻ OK  {f'caf? {odd} sweep of the whole tree'[:26]}{'':11}[hourly]"


@odd_text
def test_the_focus_line_shows_text_as_it_is(value, line, block):
    since = "10:02" if line == "nightly sweep" else value
    assert _shown(format_focus(FocusState(True, scope=value, since=since))) == (
        f"FOCUS ON - scope={line} since {'10:02' if since == '10:02' else line}")
    assert _shown(format_focus(FocusState(True, scope=value))) == f"FOCUS ON - scope={line}"


@odd_text
def test_the_coding_tab_shows_text_as_it_is(value, line, block):
    from fleet_tui.models import ModelState
    from fleet_tui.widgets.format import _clean_model_name, format_coding
    when = "10:02" if line == "nightly sweep" else value   # an ordinary time in the ordinary row
    legs = [{"leg": value, "brief": value, "when": when, "running": running} for running in (True, False)]
    model = {"closing-tag": "x]", "auto-close": "]", "tags": "b]", "backslash-close": "]"}   # cut at the last "/"
    name = next(model.get(key, line) for key, row in ODD_TEXT.items() if row[0] is value)
    for frame in (None, 0):
        text = _shown(format_coding(legs, [ModelState(value, loaded=True), ModelState(value, loaded=True, busy=True)], 3, frame))
        assert f" {line} · {block[:90]}\n\n● MODELS" in text
        assert f"◍ warm      {name} 0.0GB\n" in text and f"in-flight  {name} 0.0GB\n" in text
        shown = "10:02" if when == "10:02" else "a\\" if value == "a\\" else line   # the blank follows the bracket's end
    assert text.endswith(f"\n  ✓ [{shown}] {line} · {block[:70]}")
    assert _clean_model_name("") == "" and _clean_model_name(None) is None


@odd_text
def test_health_shows_text_as_it_is(value, line, block):
    snap = HealthSnapshot(services={value: True, "x": False}, loaded=[LoadedModel(value, 1.0), LoadedModel("m", 2.0)],
                          critical_caps=[{"cap": value, "ok": True}], uptime="1h", xid=value)
    net = {"codex": {"state": "up", "host_label": value}}
    model = {"closing-tag": "x]", "auto-close": "]", "tags": "b]", "backslash-close": "]"}
    name = next(model.get(key, line) for key, row in ODD_TEXT.items() if row[0] is value)
    assert _shown(format_health(snap, net=net)) == "\n".join((
        f"{line} up", "x DOWN", f"bridges: codex↔{line} up", f"loaded: {name} 1.0GB, m 2.0GB", f"critical: {line} ok",
        f"up 1h  ·  Xid: {line}"))
    assert _shown(format_health(HealthSnapshot(services={value: False}), 0)).startswith(f"{line} DOWN\n")


@odd_text
def test_posture_shows_text_as_it_is(value, line, block):
    from fleet_tui.widgets.format import format_posture
    text = _shown(format_posture({
        "backup": {"last": {"ts": value, "ok": True}, "last_repos_ok": value, "last_mirror_ok": value,
                   "last_abort": {"ts": value, "reason": value}},
        "supply": {"ts": value}, "upstream": {"behind": 1, "critical": [{"name": value, "local": value, "latest": value}]}}))
    assert text == "\n".join((
        f"backup ✓ last {line}", f"  repos ✓ {line}   mirror ✓ {line}", f"  last abort {line}: {line[:60]}",
        f"supply {line} · alerts:0 · hooks:0 · new:0", "upstream 1 behind, 1 CRITICAL", f"  ‣ {line} {line}→{line}"))


@pytest.mark.parametrize("line,shown", [
    ("[B] error", "[B] error"), ("error [/x]", "error [/x]"), ("[link=' failed", "[link=' failed"), ("[b] ok [/]", "[b] ok [/]"),
    ("done a\\", "done a\\ "), ("a\tb \\[/] warn", "a\tb \\[/] warn"), ("[2026-07-03 05:40:01] [B] ok", "[2026-07-03 05:40:01] [B] ok"),
    ("\x1b[1;31merror\x1b[0m x\x1b[2J", "error x [2J"), ("\u202eabc\u200f", "\u202eabc\u200f"), ("[a\\] x", "[a\\] x")])
def test_a_log_line_is_shown_as_it_is(line, shown):
    from fleet_tui.widgets.format import _colorize_log
    assert _shown(_colorize_log(f"first\n{line}\nlast")) == f"first\n{shown}\nlast"


def test_a_coloured_log_line_is_coloured_by_level():
    from fleet_tui.widgets.format import _colorize_log
    assert _colorize_log("\x1b[31merror\x1b[0m: x") == "[red]error: x[/]"


def test_ordinary_text_gives_the_same_markup_as_before():
    """Character for character: a value without a bracket, and a time in brackets, get no backslash."""
    from fleet_tui.models import ModelState, OpsItem, Playlist
    from fleet_tui.widgets.format import (_colorize_log, format_coding, format_ops_detail, format_ops_list,
                                          format_research_playlists)
    job = Job("a1", "hf-watch", schedule="every 3hrs", last_status="ok")
    assert format_jobs([job, Job("", "sweep.sh", "systemcron", "0 0 * * *")]) == (
        "[green]OK[/] hf-watch  [cyan]every 3hrs[/]\n   sweep.sh  [gray]0 0 * * *[/]")
    assert format_inbox([InboxItem("dep", "2 updates", detail="a, b")]) == "[•] 2 updates - a, b"
    assert format_research_playlists([Playlist("AI Stuff")]).startswith("[cyan]▶ check[/]  [b]AI Stuff[/]   [dim]never")
    item = OpsItem("a", "loop", "hf-watch", "ok", detail="line one\n\tline two", source_ref=job)
    assert format_ops_list([item], "a") == "▸ ↻ [green]OK[/]  [b green]hf-watch[/]" + " " * 29 + "every 3hrs"
    assert format_ops_list([OpsItem("b", "loop", "n" * 30, "ok")], "b") == "▸ ↻ [green]OK[/]  " + "n" * 26
    assert "\nline one\n\tline two\nsource: a1 · cron" in format_ops_detail(item)
    legs = [{"leg": "codex", "brief": "one\ntwo", "when": when} for when in ("20261221-101010", "10:02", "")]
    text = format_coding(legs, [ModelState("qwen3:30b", loaded=True, gb=1.5)], 3)
    assert "  [green]◍ warm[/]      [cyan]qwen3:30b[/] 1.5GB\n" in text
    assert text.endswith("".join(f"\n  [green]✓[/] [{leg['when']}] codex · one\ntwo" for leg in legs))
    assert format_health(HealthSnapshot({"a.service": True}, [LoadedModel("m:7b", 2.0)])) == (
        "a.service [green]up[/]\nloaded: [magenta]m:7b[/] 2.0GB")
    assert _colorize_log("[2026-07-03 05:40:01] start\n2026-07-03T05:40 done\n\tplain") == (
        "[dim][2026-07-03 05:40:01][/][green] start[/]\n[dim]2026-07-03T05:40[/][green] done[/]\n\tplain".replace(
            "[green] start[/]", " start"))


def _on_screen(screen):
    """Every text the screen's Statics and Buttons show, one per line, and the tooltips."""
    from textual.content import Content
    from textual.widgets import Button, Static
    texts = [str(widget.render()) for widget in screen.query(Static)] + [widget.label.plain for widget in screen.query(Button)]
    return "\n".join(texts + [Content.from_markup(widget.tooltip).plain for widget in screen.query(Button) if widget.tooltip])


@odd_text
async def test_every_panel_stays_with_one_odd_text(monkeypatch, value, line, block):
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.models import Playlist
    snapshot = app_module.gather_data()   # the empty one of conftest.py
    panels = {"research_playlists": [Playlist(value)], "jobs": [Job("1", value, schedule=value)],
              "health": HealthSnapshot(loaded=[LoadedModel(value, 1.0)]), "inbox": [InboxItem("dep", value, detail=value)],
              "posture": {"backup": {"last": {"ts": value, "ok": True}}}, "alerts": ["one", value]}
    monkeypatch.setattr(app_module, "gather_data", lambda: snapshot)
    app = app_module.FleetTUI()
    app.refresh_panels = lambda: None   # the timer would put the empty snapshot back before the panels are read
    async with app.run_test() as pilot:
        await pilot.pause()
        app._apply({**snapshot, "alerts": []})
        if isinstance(value, str):   # alerts are texts the TUI itself puts together
            app._apply({**snapshot, **panels})
        else:
            app._apply({**snapshot, **panels, "alerts": []})
        await pilot.pause()
        text = {name: str(app.query_one("#" + name).render()) for name in ("research_playlists", "health", "jobs", "posture", "inbox")}
        toasts = [_shown(note.message) for note in app._notifications]
        history = [message for _, message in app._alert_history]
    assert f"▶ check  {line}   never" in text["research_playlists"]
    model = {"[/x]": "x]", "[/]": "]", "[b]x[/b]": "b]", "\\[/]": "]"}.get(value, line)   # cut at the last "/"
    assert f"loaded: {model} 1.0GB\n" in text["health"] + "\n"
    assert f"{line}  {line}" in text["jobs"] and f"last {line}\n" in text["posture"] and text["inbox"] == f"[•] {line} - {line}"
    cut = str(value)[:70]
    assert f"📥 inbox: 1 new — {line if len(cut) < 70 else cut}" in toasts
    assert not isinstance(value, str) or (line in toasts and value in history)


# Mounting thirteen modals takes seconds, so not every value: one per way in which the parser or the helper can go wrong.
@pytest.mark.parametrize("value,line,block", [ODD_TEXT[key] for key in MODAL_TEXT], ids=MODAL_TEXT)
async def test_every_modal_opens_with_one_odd_text(monkeypatch, tmp_path, value, line, block):
    app_module = pytest.importorskip("fleet_tui.app")
    from types import SimpleNamespace
    from fleet_tui.fleet_cli import presets
    from fleet_tui.models import InstalledModel, ModelState
    time = "10:02" if value == "nightly sweep" else value   # an ordinary time in the ordinary row
    leg = {"when": time, "leg": value, "brief": value, "running": False, "outcome": "ok", "rc": 0, "elapsed": 3, "base": "b"}
    job = Job(value, value, kind=value, schedule=value, last_status=value, next_run=value, last_run=value)
    group = {"name": value, "targets": [{"id": value, "cmd": "c", "desc": value}]}
    for source, name, result in (
            ("joboutput", "job_output_tail", ""), ("focus", "read_state", FocusState(True, scope=value)),
            ("dispatch", "recent", [leg]), ("ratings", "summary", {}), ("targets", "list_groups", [group]),
            ("dispatch", "full_output", {"text": str(value), "running": False, "outcome": "ok", "rc": 0}),
            ("modelstate", "list_models", [ModelState(value)]), ("passback", "mark_all_seen", None),
            ("modelstate", "installed_models", [InstalledModel(value, 1.0, family=str(value))]),
            ("curation", "trigger_status", {"pending": True, "pass_n": value, "reasons": [value]}),
            ("curation", "recent_passes", [dict.fromkeys(("pass_n", "date", "kindraw", "headline", "summary"), value)])):
        monkeypatch.setattr(getattr(app_module, source), name, lambda *args, result=result: result)
    monkeypatch.setattr(app_module, "missing", lambda keys: [])
    monkeypatch.setattr(presets, "load_presets", lambda: {"mine": {"cmd": "c", "desc": value}})
    when = time if value in ("nightly sweep", "a\\") else line   # the blank follows the bracket's end, not the time in it
    model = {"[/x]": "x]", "[/]": "]", "[b]x[/b]": "b]", "\\[/]": "]"}.get(value, line)   # cut at the last "/"
    name, task = {"name": value, "title": value}, {"when": time, "tool": value, "model": value, "task": value, "error": value}
    modals = (
        (app_module.DetailModal([InboxItem("dep", value, body=value)]), [f"[•] {line}\n{block}\n"]),
        (app_module.FocusHelpModal(), [f"CURRENT: ● ON  (scope={line})\n"]),
        (app_module.DispatchOutputModal("b", value), [f"DISPATCH OUTPUT — {line} · ✓ done\n"]),
        (app_module.InFlightTasksModal([{**name, "kind": "service"}, {"name": "m", "title": value, "brief": f"of: {value}"}]),
         [f"⚙ {line}  ·  {line}\n", f"▶ m  →  {line}\nof: {block[:396].rstrip() if value != chr(97) + chr(92) else block}"]),
        (app_module.DispatchModal(), [f"[{when}] {line} · 3s · ✓ done\n  {block[:100]}\n", f"\n{line}\n⚡ Presets", f"\n{line}\n⚡ mine\n",
                                      f"\n{line}\n  {line} — {line}\n", f"⚡ mine\n{block}"]),
        (app_module.JobDetailModal(job), [f"JOB — {line}\n", f"kind      {line}\nschedule  {line}\nstatus    {line}\n"
                                          f"next run  {line}\nlast run  {line}\nid        {line}\n"]),
        (app_module.AlertsModal([("10:00:00", value)]), [f"10:00:00  {line}\n"]),
        (app_module.FailuresModal([task]), [f"[{when}]  {line}  ·  {model}\n  task:  {line}\n  error: {line}\n"]),
        (app_module.PassbackModal([{**name, "age": value}]), [f"○ {line}  · {line}\n  {line}\n"]),
        (app_module.JobOutputModal([{"name": value, "tail": "x"}]), [f"\n{line}\nx\n"]),
        (app_module.WarmModal(), [f"🔥 {line}"]),
        (app_module.ModelsListModal(), [f"  1.0GB  {line}   {line}\n"]),
        (app_module.CurationModal(), [f"QUEUED (pass {line}) — runs on the next orchestrator turn  · {line[:90]}\n",
                                      f"PASS {line} · {line[:16]} · {line} — {line}\n  {line[:150]}\n"]),
    )
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        for modal, expected in modals:
            await app.push_screen(modal)
            await pilot.pause()
            text = _on_screen(modal)
            for part in expected:
                assert part in text, (type(modal).__name__, part, text)
            app.pop_screen()
            await pilot.pause()


@odd_text
async def test_every_notification_shows_text_as_it_is(monkeypatch, tmp_path, value, line, block):
    app_module = pytest.importorskip("fleet_tui.app")
    from types import SimpleNamespace
    from fleet_tui.models import ModelState, Playlist
    text, sent = str(value), []
    out = text.replace("/", "")   # a file name
    monkeypatch.setattr(app_module.dispatch, "submit", lambda cmd, *args, **kw: "/x/" + out if cmd == "c" else None)
    for source, name, result in (
            ("ratings", "rate", True), ("actions", "request_action", True), ("jobs", "run_now", True), ("targets", "allowed_cmds", {"c"}),
            ("research_playlists", "request_check", "/x/request.json"), ("modelstate", "list_models", [ModelState(text, loaded=True)])):
        monkeypatch.setattr(getattr(app_module, source), name, lambda *args, result=result, **kw: result)
    monkeypatch.setattr(app_module, "resolve", lambda *args: str(tmp_path / ("[B]" if "[" in text else "shots")))

    def fails(*args, **kw):
        raise OSError(text)

    def press(modal, *buttons):
        for button in buttons:
            modal.on_button_pressed(SimpleNamespace(button=SimpleNamespace(id=button, disabled=False)))

    app = app_module.FleetTUI()
    monkeypatch.setattr(app, "notify", lambda message, **kw: sent.append(_shown(message)))
    async with app.run_test() as pilot:
        await pilot.pause()
        monkeypatch.setattr("subprocess.Popen", lambda *args, **kw: None)
        app.request_playlist_check(Playlist(value))
        with monkeypatch.context() as failing:
            failing.setattr(app_module.research_playlists, "request_check", lambda *args: "")
            app.request_playlist_check(Playlist(value))
        app.action_unload_idle_models()
        monkeypatch.setattr(app, "export_screenshot", lambda **kw: "<svg/>")
        app.action_screenshot()
        monkeypatch.setattr(app, "export_screenshot", fails)
        app.action_screenshot()
        press(app_module.DetailModal([InboxItem("dep", value)]), "handoff-0")
        press(app_module.JobDetailModal(Job("1", value)), "job-run")
        warm, send = app_module.WarmModal(), app_module.DispatchModal()
        for modal in (warm, send):
            monkeypatch.setattr(modal, "dismiss", lambda: None)
        monkeypatch.setattr(send, "query_one", lambda *args: SimpleNamespace(text="brief"))
        send._recents, send._targets = [{"leg": value}], [{"id": value, "cmd": cmd} for cmd in "cx"]
        send._presets = {text: {"cmd": "c"}, "2" + text: {"cmd": "x"}}
        press(send, "rate-up-0", "tgt-0", "tgt-1", "preset-0", "preset-1")
        warm._cold = [ModelState(text)]
        press(warm, "warm-0")
        monkeypatch.setattr("subprocess.Popen", fails)
        press(warm, "warm-0")
    assert sent.pop(3).startswith(f"screenshot saved: {tmp_path}/{'[B]' if '[' in text else 'shots'}/Fleet_Fleet_")
    out = "a\\" if value == "a\\" else line.replace("/", "")   # no blank before ".out"
    assert sent == [
        f"▶ Requested check: {line} — the orchestrator will stage any new videos",
        f"Check not requested: {line} — the request could not be written", f"▶ Sent `ollama stop` for idle models: {line}",
        f"screenshot failed: {line}",
        f"▶ handed off: {line if len(text) < 60 else text[:60]} — queued for the orchestrator to action/route",
        f"▶ {line} triggered — runs on the next scheduler tick", f"👍 recorded for {line}",
        f"📤 dispatched to {line} → {out}.out (press d to watch)", f"dispatch failed ({line})",
        f"⚡ {line} → {out}.out (press d to watch)", f"preset dispatch failed (2{line})",
        f"🔥 warming {line} — loading into VRAM (a few seconds)…", f"warm failed ({line})"]


async def test_a_configured_colour_that_is_no_tag_falls_back_to_the_default(monkeypatch):
    """A colour is printed as the tag itself, so it cannot go through the literal text."""
    app_module = pytest.importorskip("fleet_tui.app")
    from fleet_tui.widgets import anim
    colors = {"ok": "red][/", "fail": "[/x]", "schedule": "deeppink", "running": "bold red", "model": "family"}
    config = {**app_module.cosmetics.DEFAULTS, "spinner": "[/x]", "colors": colors}
    monkeypatch.setattr(app_module.cosmetics, "load", lambda: config)
    app = app_module.FleetTUI()
    async with app.run_test() as pilot:
        await pilot.pause()
        assert anim._colors == {"schedule": "deeppink", "running": "bold red", "model": "family"}
        modal = app_module.CosmeticsModal()
        await app.push_screen(modal)
        await pilot.pause()
        text = _on_screen(modal)
    assert "spinner: [/x] (0/" in text and "  ok:  red][/\n" in text and "  fail:  [/x]\n" in text


@pytest.mark.parametrize("number,shown", [("9" * 400, "9" * 400), ("Infinity", "inf"), ("1e400", "inf"), ("NaN", "nan"), ("true", "True")],
                         ids=lambda text: text[:9])
def test_a_number_where_a_file_should_hold_text_costs_no_panel(tmp_path, monkeypatch, number, shown):
    """The readers behind the jobs and inbox panels ran into an exception, which ended the whole refresh."""
    import json
    from fleet_tui.sources import inbox, jobs
    path = tmp_path / "jobs.json"
    path.write_text('{"jobs":[{"name":%s,"schedule":{"kind":"interval","minutes":%s}},{"name":"next"}]}' % (number, number))
    first, second = jobs.build_jobs(jobs.read_hermes_jobs(path), "")
    assert _shown(format_jobs([first, second])) == f"   {shown}  every {shown}m\n   next  "   # also `true`, which is no 1
    odd = json.loads(number)
    assert inbox.dep_item({"pending": True, "updates": [{"name": odd}, {"name": "k"}]}).detail == f"{shown}, k"
    assert inbox.curation_item({"pending": True, "reasons": [odd, "k"]}).detail == f"{shown}; k"
    line = '{"ts":1,"detail":"d","job":%s}'
    assert inbox.automation_item(line % number + "\n" + line % '"k"').detail == f"{shown}, k"


@pytest.mark.parametrize("content", [b'{"playlists":[{"name":"one","url":' + b"9" * 5000 + b"}]}", b'{"playlists":[{"name":"\xff"}]}'],
                         ids=["5000-digits", "not-utf-8"])
def test_a_playlist_file_python_cannot_read_is_an_empty_panel(tmp_path, monkeypatch, content):
    from fleet_tui.sources import research_playlists
    config, state = tmp_path / "playlists.json", tmp_path / "state.json"
    config.write_bytes(content)
    monkeypatch.setenv("FLEET_RESEARCH_PLAYLISTS", str(config))
    monkeypatch.setenv("FLEET_RESEARCH_STATE", str(state))
    assert research_playlists.read_playlists() == []
    config.write_text('{"playlists":[{"name":"one"}]}')
    state.write_bytes(content)
    assert [row.name for row in research_playlists.read_playlists()] == ["one"]


def test_no_text_is_escaped_for_another_parser():
    """rich.markup.escape leaves "[B]" and "[link='" as tags for Textual; every text goes through _literal instead."""
    from pathlib import Path
    from fleet_tui.widgets import format as fmt
    sources = sorted(Path(fmt.__file__).parents[1].rglob("*.py"))
    assert len(sources) > 30
    assert [path.name for path in sources if "rich.markup" in path.read_text(encoding="utf-8")] == []


# ---- what the command `fleet` prints is no command for a CI log ----

HASH = "##["   # apart from the words, so that no line of this file is such a command
MARKED = {   # a text, as say() prints it, and as say_json() does between the quotes
    "error": (f"a {HASH}error]b", r"a ##\x5berror]b", r"a ##\u005berror]b"), "any-case": ("x##VsO" + "[task.x]y", r"x##VsO\x5btask.x]y", r"x##VsO\u005btask.x]y"),
    "third-hash": (f"#{HASH}group]", r"###\x5bgroup]", r"###\u005bgroup]"), "twice": (HASH * 2, r"##\x5b##\x5b", r"##\u005b##\u005b"),
    "start": ("::error::a", r"\x3a:error::a", "::error::a"), "after-blanks": ("a\n \t::warning::b", "a\n \t\\x3a:warning::b", r"a\n \t::warning::b"),
    "after-a-return": ("a\r::x", "a\r\\x3a:x", r"a\r::x"), "after-two-breaks": ("a\n\n::x", "a\n\n\\x3a:x", r"a\n\n::x")}
MARKED.update({"control-" + name: (text, text, json_text) for name, text, json_text in (
    ("no-start", "a ::error:: b", "a ::error:: b"), ("one-hash", "#[x] [b] ## [y] ##vs[z]", "#[x] [b] ## [y] ##vs[z]"), ("long-s", "##vſo" + "[x]", r"##v\u017fo[x]"),
    ("other-text", "a\\b\t\"c\" — \n\nd", r'a\\b\t\"c\" ' + r"\u2014 \n\nd"), ("empty", "", ""))})


@pytest.mark.parametrize("text,shown,in_json", MARKED.values(), ids=MARKED)
def test_a_line_of_the_command_line_is_no_command_for_a_ci_log(capsys, text, shown, in_json):
    import json
    from fleet_tui.fleet_cli import say, say_json
    say(text)
    say_json({text: [text]})
    say_json([1.5, None, text], indent=2, default=str)
    first, second = f'{{"{in_json}": ["{in_json}"]}}\n', f'[\n  1.5,\n  null,\n  "{in_json}"\n]\n'
    out = capsys.readouterr().out
    assert out == shown + "\n" + first + second
    assert (json.loads(first), json.loads(second)) == ({text: [text]}, [1.5, None, text])   # the same to a reader


def test_the_command_line_prints_through_say_only():
    """A print() of its own, or a parser that quotes what was typed, would go round it."""
    import ast
    import os
    from fleet_tui import fleet_cli
    folder, seen = os.path.dirname(fleet_cli.__file__), {}
    for name in sorted(os.listdir(folder)):
        if name.endswith(".py"):
            tree = ast.parse(open(os.path.join(folder, name), encoding="utf-8").read())
            used = [node.id if isinstance(node, ast.Name) else node.attr for node in ast.walk(tree) if isinstance(node, (ast.Name, ast.Attribute))]
            seen[name] = {word: used.count(word) for word in ("print", "stdout", "stderr", "ArgumentParser", "say", "say_json") if word in used}
    assert {name: words for name, words in seen.items() if "print" in words or "stdout" in words} == {"__init__.py": {"print": 2, "stderr": 2}}   # say(), say_json() and show_crash()
    assert seen["__main__.py"]["ArgumentParser"] == 1 and seen["__main__.py"]["stderr"] == 1   # class Parser; handle_error()
    assert seen["__main__.py"]["say"] > 80 and seen["__main__.py"]["say_json"] > 10 and seen["modes.py"]["say"] == 4   # control


@pytest.mark.parametrize("module", ["fleet_tui.fleet_cli.__main__", "fleet_tui.serve", "fleet_tui.__main__"])
def test_a_variable_that_stops_an_import_is_printed_as_no_command(monkeypatch, capsys, module):
    """The hook was set after the imports, so a bad FLEET_TUI_STALE_SECS was quoted as it is; the web server and the monitor had no hook."""
    import runpy
    import sys
    from types import ModuleType
    from fleet_tui import sources
    monkeypatch.setitem(sys.modules, "textual_serve", ModuleType("textual_serve"))
    monkeypatch.setitem(sys.modules, "textual_serve.server", ModuleType("textual_serve.server"))
    sys.modules["textual_serve.server"].Server = object
    monkeypatch.delattr(sources, "dispatch", raising=False)   # so that it is imported again
    monkeypatch.delattr("fleet_tui.app", raising=False)
    for name in ("fleet_tui.sources.dispatch", "fleet_tui.app", module):
        monkeypatch.delitem(sys.modules, name, raising=False)
    for name in ("FLEET_TUI_STALE_SECS", "FLEET_TUI_SERVE_PORT"):
        monkeypatch.setenv(name, f"5\n{HASH}error]w")
    monkeypatch.setattr(sys, "excepthook", sys.__excepthook__)
    with pytest.raises(ValueError) as caught:
        runpy.run_module(module, run_name="__main__")
    sys.excepthook(caught.type, caught.value, caught.tb)
    text = capsys.readouterr().err
    assert HASH not in text and "##\\x5berror]w" in text and text.startswith("Traceback (most recent call last):\n")


EVIL, PLAIN = f"q {HASH}error]w", "q (1) [error]w —"
ASKED = {   # what is typed around the name, the exit status, and whether the name is shown
    "verb": (["{}"], 2, True), "option": (["status", "{}"], 2, True), "number": (["tail", "x", "-n", "{}"], 2, True), "tail": (["tail", "{}"], 2, True), "route-json": (["route", "{}", "--json"], 0, True),
    "mode": (["mode", "{}"], 2, True), "preflight": (["preflight", "{}", "{}"], None, True), "preflight-json": (["preflight", "{}", "{}", "--json"], None, True),
    "preset": (["presets", "run", "{}", "x"], 2, True), "feedback": (["feedback", "close", "{}"], None, False), "postmortem": (["postmortem", "{}"], None, True), "summarize": (["summarize", "{}"], None, False)}


@pytest.mark.parametrize("asked", ASKED)
def test_a_name_that_was_typed_is_printed_as_no_command(monkeypatch, capsys, asked):
    """`fleet 'q ##[error]w'` repeated it as it is, and a job of a CI service would have shown an error of that name."""
    import json
    import re
    import sys
    from fleet_tui.fleet_cli import __main__ as cli
    words, status, named = ASKED[asked]

    def none(*args, **kw):
        raise FileNotFoundError(2, "No such file or directory")
    monkeypatch.setattr("subprocess.run", none)

    def run(name):
        capsys.readouterr()
        monkeypatch.setattr(sys, "argv", ["fleet", *(name if word == "{}" else word for word in words)])
        try:
            code = cli.main() or 0
        except SystemExit as end:
            code = end.code
        out, err = capsys.readouterr()
        return code, out + err
    code, text = run(EVIL)
    assert not re.search(r"(?i)##(vso)?\[", text) and code == (code if status is None else status)
    as_json = "--json" in words
    assert (EVIL.replace("[", r"\u005b" if as_json else r"\x5b") in text) is named, text
    if as_json:
        assert EVIL in str(json.loads(text))
    plain_code, plain = run(PLAIN)   # CONTROL: a name with a bracket and a dash is shown as it was typed
    assert plain_code == code and (PLAIN.replace("—", r"\u2014") if as_json else PLAIN) in plain or not named
    for line_break in ("\n", "\r"):
        assert not re.search(r"(?:^|[\r\n])[^\S\r\n]*::", run(f"x{line_break}::error::y")[1])


def test_a_crash_of_the_command_line_is_no_command_for_a_ci_log(monkeypatch, capsys):
    import traceback
    from fleet_tui.fleet_cli import show_crash

    as_python = traceback.format_exception

    def shown(error):
        try:
            raise error
        except BaseException as caught:
            show_crash(type(caught), caught, caught.__traceback__)
            return capsys.readouterr().err, "".join(as_python(caught))
    text, _ = shown(OSError(f"a {HASH}error]b\n::error::c"))
    assert text.endswith("OSError: a ##\\x5berror]b\n\\x3a:error::c\n")
    text, python = shown(ValueError("a [b] ::c"))
    assert text == python   # CONTROL
    monkeypatch.setattr(traceback.TracebackException, "format", lambda *args, **kwargs: 1 / 0)
    show_crash(OSError, OSError(f"{HASH}error]"), None)
    assert capsys.readouterr().err == "Traceback (most recent call last) could not be shown: OSError\n"
