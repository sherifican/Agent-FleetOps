"""Pure display formatters for fleet_tui fleet TUI.

These are PURE functions with no framework dependencies, except that _is_style asks Textual's markup parser.
They convert dataclass records into plain display strings.
"""
import datetime
import re
import time
import zlib
from rich.cells import cell_len, set_cell_size
from fleet_tui.models import (Job, InboxItem, HealthSnapshot, LoadedModel, FocusState, ModelState, Playlist,
                              NO_SERVICES)
from fleet_tui.widgets import anim
from fleet_tui.sources import codex_link
from fleet_tui.sources.dispatch import CLOCK_TOLERANCE
from fleet_tui.sources.health import OLLAMA_UNREAD, cards_unread, gpu_gaps
from fleet_tui.sources.jobs import UNREAD as JOBS_UNREAD
from fleet_tui.sources.ops import UNREAD_NOTE, item_at, job_outcome, job_state
from fleet_tui.sources.receipts import screen_text


# log-line coloring for the job-output view — matched by priority (first hit wins), word-boundaried so
# "token"/"broken" don't false-match "ok". Each raw line is made LITERAL first so brackets/paths in the
# log ([2026-…], [cron], list reprs) can't be parsed as markup.
_LOG_RULES = [
    (re.compile(r"\b(error|errors|traceback|exception|fatal|critical|failed|failure|fail|denied|refused)\b", re.I), "red"),
    (re.compile(r"\b(warn|warning|deprecat\w*|retry|retrying|skipped|timeout)\b", re.I), "yellow"),
    (re.compile(r"\b(success|succeeded|completed|complete|done|passed|ok|ready|started|✓)\b", re.I), "green"),
]
_LOG_TS = re.compile(r"^(\s*(?:\[[^\]]+\]|\d{4}-\d\d-\d\d[ T][\d:.,]+|\d\d:\d\d:\d\d))")
_ANSI_COLOR = re.compile("\x1b\\[[0-9;]*m")   # a log written for a terminal; the codes are no text
# No tag to Textual, so these brackets need no backslash ("?" and "" are what a missing time is).
_BRACKETED_TIME = re.compile(r"\s*\[([0-9][0-9T:.,+Z -]*|\??)\]")


def _colorize_log(text: str) -> str:
    """Color a block of log output by level (red=error / yellow=warn / green=success), dimming a leading
    timestamp. Pure + markup-safe (each line goes through _lines). Blank/None → ''."""
    if not text:
        return ""
    out = []
    for line in text.splitlines():
        line = _ANSI_COLOR.sub("", line)
        color = next((c for rx, c in _LOG_RULES if rx.search(line)), None)
        m = _LOG_TS.match(line)
        if m:
            ts = m.group(1) if _BRACKETED_TIME.fullmatch(m.group(1)) else _lines(m.group(1))
            rest = _lines(line[m.end():])
            body = f"[dim]{ts}[/]" + (f"[{color}]{rest}[/]" if color else rest)
        else:
            e = _lines(line)
            body = f"[{color}]{e}[/]" if color else e
        out.append(body)
    return "\n".join(out)


# --- coloring (Rich console markup; Textual Static renders it) -----------------------------------
# Model FAMILY → color (same family shares a color; unknown families get a stable crc32-picked color).
_FAMILY_COLORS = {
    "qwen": "cyan", "gemma": "green", "ornith": "gold", "glm": "magenta", "lfm": "orange",
    "deepseek": "dodgerblue", "qwythos": "mediumpurple", "hermes": "springgreen",
    "kimi": "salmon", "mistral": "deepskyblue", "llama": "yellow", "codex": "silver",
}
_FALLBACK_COLORS = ["cyan", "green", "gold", "magenta", "orange", "dodgerblue",
                    "mediumpurple", "springgreen", "salmon", "deepskyblue", "yellow"]


def _model_family(name: str) -> str:
    """Family key = leading alpha run of the cleaned name (qwen3-coder→qwen, gemma4→gemma, Ornith-1.0→ornith)."""
    m = re.match(r"[A-Za-z]+", str(_clean_model_name(name)).lstrip())
    return m.group(0).lower() if m else "?"


def _model_color(name: str) -> str:
    fam = _model_family(name)
    return _FAMILY_COLORS.get(fam) or _FALLBACK_COLORS[zlib.crc32(fam.encode()) % len(_FALLBACK_COLORS)]


def _model_slot(default: str) -> str:
    """The configured 'model' label color, or `default` if it's the 'family' sentinel (keep per-family)."""
    mc = anim.color("model", "family")
    return default if mc == "family" else mc


def _color_model(name: str) -> str:
    """Cleaned model name in its color — per-family by default, or the cosmetics 'model' color if set."""
    disp = _clean_model_name(name)
    col = _model_slot(_model_color(name))
    return f"[{col}]{_line(disp)}[/]"


def _model_cell(name: str) -> str:
    """The name as in _color_model, printed unchanged, and the space after it."""
    return _tagged(_model_slot(_model_color(name)), _one_line(screen_text(_clean_model_name(name))))


# uniform temp thresholds (owner 2026-07-03): above 59°C → yellow, above 85°C → red, for ALL components.
TEMP_WARN = 60   # ≥60 (i.e. above 59) → yellow
TEMP_HOT = 86    # ≥86 (i.e. above 85) → red
HEALTHY_GREEN = "palegreen"   # lighter green for healthy/low readings (temps, VRAM fill, disk, util %)


_SPARK = "▁▂▃▄▅▆▇█"


def sparkline(values, lo: float, hi: float) -> str:
    """A block-char sparkline of `values` scaled to [lo, hi]. Empty string for no data."""
    if not values:
        return ""
    span = (hi - lo) or 1
    out = []
    for v in values:
        i = int((v - lo) / span * (len(_SPARK) - 1))
        out.append(_SPARK[max(0, min(len(_SPARK) - 1, i))])
    return "".join(out)


def _temp(val: int, warn: int = TEMP_WARN, hot: int = TEMP_HOT) -> str:
    """A temperature reading colored green/yellow/red. Defaults to the uniform 59/85 thresholds."""
    color = "red" if val >= hot else ("yellow" if val >= warn else HEALTHY_GREEN)
    return f"[{color}]{val}°C[/]"


def _gb(gb) -> str:
    """The memory of a loaded model; "?GB" if it could not be read."""
    return f"{'?' if gb is None else gb}GB"


def _card(c: dict) -> str:
    """One card in HEALTH. What was not read is a `?`, yellow for the temperature, as a card without one raises no heat alert,
    and dim for the rest, which some cards never tell."""
    used, total, temp, util = c.get("used", 0), c.get("total", 0), c.get("temp", 0), c.get("util")
    if used is total is temp is util is None:
        return "[yellow]could not be read[/] (nvidia-smi)"
    frac = used / total if used and total else 0
    vcolor = "red" if frac >= 0.85 else ("yellow" if frac >= 0.6 else HEALTHY_GREEN)
    used_s = "[dim]?[/]" if used is None else f"{used / 1024:.1f}" if total is None else f"[{vcolor}]{used / 1024:.1f}[/]"
    total_s = "[dim]?[/]" if total is None else f"{total / 1024:.1f}"
    util_s = f" [{_pct_color(util)}]{int(util)}%[/]" if util is not None else " [dim]?%[/]" if "util" in c else ""
    return f"{used_s}/{total_s}GB {'[yellow]?°C[/]' if temp is None else _temp(temp)}{util_s}"


def gpu_gap_lines(gpu) -> list:
    """What the window of the alerts says of health.gpu_gaps()."""
    return [f"[yellow]⚠ the temperature of gpu{gap} could not be read (nvidia-smi): it raises no heat alert[/]" if gap is not None
            else "[yellow]⚠ nvidia-smi gave two cards the same number, or one card none: a heat alert can name the wrong card[/]" if gpu and not gpu.unread
            else "[yellow]⚠ perhaps nvidia-smi did not list every card: one that is missing raises no heat alert[/]" if gpu
            else "[yellow]⚠ the cards could not be read (nvidia-smi): they raise no heat alert[/]" for gap in gpu_gaps(gpu)]


def gpu_gap_chip(gpu) -> str:
    """The same for the header, short and without markup; "" if there is nothing to say."""
    gaps = gpu_gaps(gpu)
    blind = [gap for gap in gaps if gap is not None]
    if blind:
        return f"gpu{blind[0]} temp not read" if len(blind) == 1 else f"{len(blind)} gpu temps not read"
    return "" if not gaps else "gpu not read" if not gpu else "nvidia-smi failed" if gpu.unread else "gpu numbers not sure"


def _pct_color(pct) -> str:
    """Color a 0-100 usage % by load band: lighter-green (low) / yellow (mid) / orange (high) / red (near full)."""
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return HEALTHY_GREEN
    if p >= 90:
        return "red"
    if p >= 70:
        return "orange"
    if p >= 40:
        return "yellow"
    return HEALTHY_GREEN


def _status(up: bool) -> str:
    return f"[{anim.color('ok', 'green')}]up[/]" if up else f"[{anim.color('fail', 'red')}]DOWN[/]"


def _okfail(ok) -> str:
    if not isinstance(ok, bool):   # nobody said true or false
        return "[yellow]unknown[/]"
    return f"[{anim.color('ok', 'green')}]ok[/]" if ok else f"[{anim.color('fail', 'red')}]FAIL[/]"


def _pad_markup(plain: str, markup: str, w: int) -> str:
    """Pad a possibly-marked-up cell to visible width `w` (padding computed on the PLAIN text)."""
    if len(plain) > w:
        return plain[:w]          # too long → drop color, truncate (rare; loaded cells are short)
    return markup + " " * (w - len(plain))


def _clean_model_name(name: str) -> str:
    """DISPLAY-ONLY tidy of an ollama model name — strips the HF registry prefix + redundant -GGUF so
    `hf.co/deepreinforce-ai/Ornith-1.0-35B-GGUF:Q4_K_M` shows as `Ornith-1.0-35B:Q4_K_M`. The real name
    (used for /api calls, matching, etc.) is never changed — this only touches the rendered string."""
    if not name:
        return name
    name = str(name)
    display = name.rsplit("/", 1)[-1] if "/" in name else name   # drop registry host + org path
    display = re.sub(r"-GGUF(?=:|$)", "", display, flags=re.IGNORECASE)  # drop the redundant GGUF marker
    # llama-server SIDECARS come named `<id>-<gguf-quant> (:<port>)` and overflow the kanban column
    # (truncation drops the family color → the "gray" bug). Strip the dash-joined GGUF quant ONLY when a
    # `(:port)` suffix follows, so ollama colon-quants (e.g. `:Q4_K_M`) are never touched.
    display = re.sub(r"-q\d+(?:[_-][a-z0-9]+)*(?=\s*\(:)", "", display, flags=re.IGNORECASE)
    return display


def _sched(job) -> str:
    """The schedule cell, colored + LITERAL by kind: hermes crons (humanized 'every 3hrs') → cyan;
    system crons (raw '0 */6 * * *') → dim. (The old `[{kind}]` tag was invisible — Rich swallowed it
    as bad markup — so the color IS the kind cue now.)"""
    s = _line(job.schedule or "")
    return f"[gray]{s}[/]" if job.kind == "systemcron" else f"[{anim.color('schedule', 'cyan')}]{s}[/]"


def format_last_read(age, clock, limit, error="") -> str:
    """When the last good read was and, from `limit` seconds on, that the panels are old. `clock` is "" before the first
    one; `age` is then the time since the start. `error` is why the last refresh failed."""
    text = f"last good read {clock}" if clock else "no read has finished yet"
    if age >= limit:
        unit, size = next(((unit, size) for unit, size in (("d", 86400), ("h", 3600), ("m", 60)) if age >= size), ("s", 1))
        text = f"[b red]STALE[/] {text} ({int(age // size)}{unit} {'ago' if clock else 'since the start'})"
    else:
        text = f"[dim]{text}[/]"
    return text + (f" · [red]refresh failed[/] ({_line(error)})" if error else "")


def format_undrawn(error) -> str:
    """What stands in a panel whose data could not be drawn."""
    return f"[red]could not be drawn[/] ({_line(f'{type(error).__name__}: {error}')})"


def _job_notes(notes) -> str:
    """The notes of job_state() as they stand at the end of a row."""
    return "".join(f"  [{'gray' if note == 'paused' else 'yellow'}]{note}[/]" for note in notes)


def format_job_status(job) -> str:
    """The status line of a job's window: the recorded word, and the notes as they are now."""
    return _line(job.last_status) + _job_notes(job_state(job, time.time())[1])


def format_next_run(job) -> str:
    """When a job runs next, "" if no time was recorded. A paused job will not run, so its time is only the recorded one."""
    when = _line(job.next_run) if getattr(job, "next_run", "") else ""
    return f"none while paused (recorded: {when})" if when and getattr(job, "enabled", True) is False else when


def format_jobs(jobs: list, frame=None) -> str:
    """Format a list of jobs into a display string. Status marks are colored (green OK / red !! / a
    yellow ▶ when firing / » queued / × cancelled / ?? with the word for a status this monitor does not know /
    ! overdue / ?? if its state could not be read / blank if none was recorded), schedules colored by kind.
    What job_state() notes, such as overdue or paused, stands behind any of them. `frame` (int) animates actively-firing jobs
    (pulsing spinner + 'running…' + glowing name); frame=None renders static (no animation).
    A jobs.json that could not be read, or the number of its entries that are no job, stands after the rows, as a click counts
    them from the top."""
    left_out = f"[yellow]⚠ {JOBS_UNREAD}[/]" if getattr(jobs, "unread", 0) else format_unusable(getattr(jobs, "unusable", 0), box="jobs.json")
    if not jobs:
        return left_out or "(no jobs)"

    lines, now = [], time.time()
    for job in jobs:
        status, notes = job_state(job, now)
        note = _job_notes(notes)
        if job.running:
            if frame is not None:
                rc = anim.color("running", "yellow")
                lines.append(f"{anim.active('running', rc, frame)}  {anim.glow(_line(job.name), rc, frame)}  {_sched(job)}{note}")
                continue
            mark = "[yellow]▶ [/]"  # actively firing right now
        elif status in ("scheduled", "idle"):
            mark = "  "  # no status recorded: blank (no noisy marker)
        else:
            markup, plain = _ops_mark(status, None)
            mark = markup + " " * (2 - len(plain))
            if status == "unrecognised":
                note = f"  [yellow]status: {_line(screen_text(job.last_status)[:40])}[/]" + note
        lines.append(f"{mark} {_line(job.name)}  {_sched(job)}{note}")

    return "\n".join(lines + [left_out] * bool(left_out))


def format_inbox(items: list) -> str:
    """Format a list of inbox items into a display string."""
    if not items:
        return "inbox clear"
    
    lines = []
    for item in items:
        if item.priority == "crit":
            tag = "[!]"
        elif item.priority == "fyi":
            tag = "[.]"
        else:
            tag = "[•]"
        line = f"{tag} {_line(item.title)} - {_line(item.detail)}"
        lines.append(line)
    
    return "\n".join(lines)


def format_posture(p: dict) -> str:
    """Backup + supply-chain + upstream posture, one compact block. Pure, markup-safe, never raises on a
    partial/missing snapshot (every field is looked up defensively). `p` = sources.posture.snapshot()."""
    try:
        p = p or {}
        b = p.get("backup", {}) or {}
        s = p.get("supply", {}) or {}
        u = p.get("upstream", {}) or {}
        ac = anim.color("attn", "red")   # recolorable attention color (cosmetics 'attn' slot)
        lines = []

        # — backup —
        if b.get("alert_pending"):
            lines.append(f"[{ac}]⚠ backup ALERT pending — clear in INBOX[/]")
        elif b.get("alert_pending", False) is None:   # a flag file nobody could read is no quiet one
            lines.append(f"[{ac}]⚠ backup flag could not be read — see INBOX[/]")
        last = b.get("last")
        if last:
            gl = "[green]✓[/]" if last.get("ok") else f"[{ac}]⚠[/]"
            lines.append(f"backup {gl} last {_line(last.get('ts','?'))}")
        else:
            lines.append("[yellow]backup: log could not be read[/]" if b.get("unread") else "[gray]backup: no log[/]")
        repos, mirror = b.get("last_repos_ok"), b.get("last_mirror_ok")
        if not b.get("unread"):
            lines.append(f"  repos ✓ {_line(repos)}   mirror ✓ {_line(mirror)}"
                         if (repos or mirror) else "  [gray]no good push recorded[/]")
        ab = b.get("last_abort")
        if ab:
            lines.append(f"  [{ac}]last abort {_line(ab.get('ts','?'))}: "
                         f"{_line(str(ab.get('reason',''))[:60])}[/]")

        # — supply-chain —
        if s.get("alert_pending", False) is None:
            lines.append(f"[{ac}]⚠ supply flag could not be read — see INBOX[/]")
        pending = f"  [{ac}]⚠ alert pending[/]" if s.get("alert_pending") else ""
        if s.get("ts"):
            al = s.get("alerts", 0)
            alc = f"[{ac}]" if al else "[green]"
            lines.append(f"supply {_line(s.get('ts'))} · {alc}alerts:{al}[/] · "
                         f"hooks:{s.get('install_hooks',0)} · new:{s.get('new_since_last',0)}" + pending)
        else:
            lines.append(("[yellow]supply: scan log could not be read[/]" if s.get("unread")
                          else "[gray]supply: no scan log[/]") + pending)

        # — upstream —
        behind = u.get("behind", 0)
        crit = u.get("critical", []) or []
        if behind:
            bc = f"[{ac}]" if crit else "[yellow]"
            lines.append(f"upstream {bc}{behind} behind[/]"
                         + (f", [{ac}]{len(crit)} CRITICAL[/]" if crit else ""))
            for c in crit[:3]:
                lines.append(f"  [{ac}]‣ {_line(c.get('name','?'))} "
                             f"{_line(c.get('local','?'))}→{_line(c.get('latest','?'))}[/]")
        if u.get("unread"):
            lines.append("[yellow]upstream: log could not be read[/]")
        elif u.get("unusable") and not u.get("rows"):
            lines.append("[yellow]upstream: the last check could not be read[/]")
        elif u.get("unusable") or u.get("unchecked"):
            lines += filter(None, [format_unusable(u.get("unusable"), box="upstream")])
            if u.get("unchecked"):   # the row was read; its own check failed
                lines.append(f"[yellow]⚠ upstream: {u['unchecked']} row{'s' * (u['unchecked'] > 1)} could not be checked[/]")
        elif not behind:   # no log: missing, empty, or without a check in it, as for the backup log
            lines.append("[green]upstream: all current[/]" if u.get("checked") else "[gray]upstream: no log[/]")
        return "\n".join(lines)
    except Exception:
        return "[gray]posture unavailable[/]"


def _ram_pct_color(pct) -> str:
    """RAM usage % -> colour. Red at 90+, yellow at 75+."""
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return HEALTHY_GREEN
    return "red" if p >= 90 else ("yellow" if p >= 75 else HEALTHY_GREEN)


def _swap_pct_color(pct) -> str:
    """Swap usage % -> colour. DELIBERATELY TIGHTER than RAM: red at 75+, yellow at 50+.

    Not an oversight and not to be "tidied" to match _ram_pct_color. On 2026-08-08 this box hit
    "device memory is nearly full" while RAM sat at ~24% and swap at ~86%. RAM percentage alone
    would have shown green through the whole incident. Sustained swap use here means the machine
    is already thrashing, so swap earns an earlier warning than RAM does.
    """
    try:
        p = float(pct)
    except (TypeError, ValueError):
        return HEALTHY_GREEN
    return "red" if p >= 75 else ("yellow" if p >= 50 else HEALTHY_GREEN)


def format_health(snap: HealthSnapshot, frame=None, hist=None, net=None) -> str:
    """Format a health snapshot into a display string. `frame` (int) pulses genuine ALARM states
    (a DOWN service breathes red); `hist` draws trend sparklines; `net` (from sources.network.status)
    draws the bridges line, one segment per bridge that is set up and none at all without one."""
    lines = []

    # services — a DOWN one pulses when animating
    if snap.services:
        def svc(n, up):
            if not up and frame is not None:
                return f"{_line(n)} {anim.glow('DOWN', 'red', frame)}"
            return f"{_line(n)} {_status(up)}"
        lines.extend(svc(n, up) for n, up in snap.services.items())   # each service on its own row
    else:
        lines.append(f"services: {NO_SERVICES}")

    # bridges — PC↔Fleet direct link + Telegram bridge (sources/network.py, local-lane authored)
    if net:
        pc, tg, cx = net.get("pc", {}), net.get("telegram", {}), net.get("codex", {})
        okc, failc = anim.color("ok", "green"), anim.color("fail", "red")
        pc_s = f"[{okc}]up[/]" if pc.get("reachable") else (f"[yellow]link-only[/]" if pc.get("link_up") else f"[{failc}]down[/]")
        if pc.get("reachable", False) is None:   # no FLEET_PC_IP: the PC itself was never asked for
            pc_s = "[dim]not set[/] (link " + (f"[{okc}]up[/])" if pc.get("link_up") else f"[{failc}]down[/])")
        elif pc.get("link_up", False) is None:   # no FLEET_LINK_IP
            pc_s += " (link [dim]not set[/])"
        tg_s = f"[{okc}]up[/]" if tg.get("gateway_up") else f"[{failc}]down[/]"
        _cxst = cx.get("state")
        cx_label = _line(cx.get("host_label") or codex_link.DEFAULT_HOST_LABEL)
        seg = [s for bridge, s in ((pc, f"PC {pc_s}"), (tg, f"telegram {tg_s}")) if bridge]
        if _cxst == "unreadable":   # no label: it stands in the file
            seg.append("codex [yellow]settings could not be read[/]")
        elif _cxst == "unchecked":
            seg.append(f"codex↔{cx_label} [yellow]port could not be checked[/] (ss -ltn)")
        elif _cxst == "unasked":
            seg.append(f"codex↔{cx_label} [yellow]app-server could not be checked[/] (curl)")
        elif _cxst and _cxst != "disabled":   # owner-disabled bridge is omitted entirely, not shown as "off"
            cx_s = f"[{okc}]up[/]" if _cxst == "up" else (f"[{failc}]down[/]" if _cxst == "down" else "[gray]off[/]")
            seg.append(f"codex↔{cx_label} {cx_s}")
        if seg:
            lines.append("bridges: " + "  ·  ".join(seg))
    
    # gpu (per-card VRAM + temp + utilization %), each on its own row (easier to read than packed side-by-side)
    lines.extend(f"gpu{i}: {_card(c)}" for i, c in enumerate(snap.gpu))
    if cards_unread(snap.gpu):
        lines.append(f"gpu: [yellow]{cards_unread(snap.gpu)}[/] (nvidia-smi)")

    # cpu + ssd temps on ONE row (uniform 59/85 thresholds; owner 2026-07-03) — combined 2026-07-07 so all
    # three sensors stay visible after the POSTURE panel shrank the HEALTH panel's vertical share (ssd2 was
    # the first line to clip below the fold). cpu carries a load % beside its temp, matching the GPU rows.
    temps = []
    if snap.cpu_temp or getattr(snap, "cpu_util", None) is not None:
        cu = getattr(snap, "cpu_util", None)
        cpu_util_s = f" [{_pct_color(cu)}]{int(cu)}%[/]" if cu is not None else ""   # matches the gpu util % format
        cpu_temp_s = _temp(snap.cpu_temp) if snap.cpu_temp else ""
        temps.append((f"cpu {cpu_temp_s}{cpu_util_s}").rstrip())
    if snap.ssd_temp:
        temps.append(f"ssd {_temp(snap.ssd_temp)}")
    if snap.ssd_ext_temp:
        temps.append(f"ssd2 {_temp(snap.ssd_ext_temp)}")
    if temps:
        lines.append("  ·  ".join(temps))   # cpu · ssd · ssd2 on a single dense row

    # disk — free space on the model/log partition (fills up silently); color by % free
    if snap.disk_total_gb:
        pct = snap.disk_free_gb / snap.disk_total_gb if snap.disk_total_gb else 1
        dcolor = "red" if (pct < 0.08 or snap.disk_free_gb < 15) else ("yellow" if pct < 0.15 else HEALTHY_GREEN)
        lines.append(f"disk: [{dcolor}]{snap.disk_free_gb:.0f}[/]/{snap.disk_total_gb:.0f}GB free")

    # memory — RAM and swap. Added 2026-08-08 after the box OOM-killed an application with no memory
    # readout anywhere in the TUI. Both rows matter: swap is the half that was actually in danger.
    if snap.ram_total_gb:
        lines.append(f"ram: [{_ram_pct_color(snap.ram_pct)}]{snap.ram_used_gb:.1f}[/]"
                     f"/{snap.ram_total_gb:.1f}GB ({snap.ram_pct}%)")
    if snap.swap_total_gb:
        lines.append(f"swap: [{_swap_pct_color(snap.swap_pct)}]{snap.swap_used_gb:.1f}[/]"
                     f"/{snap.swap_total_gb:.1f}GB ({snap.swap_pct}%)")

    # (GPU util % now shows inline on the gpu line above; the sparkline trend graphs were removed 2026-07-03)

    # loaded
    if snap.loaded:
        mcol = _model_slot("magenta")   # 'model' color slot; default magenta (owner's earlier pick)
        loaded_lines = [f"[{mcol}]{_line(_clean_model_name(m.name))}[/] {_gb(m.gb)}" for m in snap.loaded]
        lines.append("loaded: " + ", ".join(loaded_lines))
    elif not snap.loaded_unread and not snap.loaded_unusable:   # only if ollama answered that it has none
        lines.append("loaded: none")
    if snap.loaded_unread:   # dim, as in MODELS: a machine can do without ollama
        lines.append(f"[dim]{OLLAMA_UNREAD}[/]")
    if snap.loaded_unusable:
        lines.append(format_unusable(snap.loaded_unusable, "loaded-model ", "ollama"))

    # vram note
    if snap.vram_note:
        lines.append(f"vram: {snap.vram_note}")
    
    # critical caps
    critical_lines = [f"{_line(c.get('cap',''))} {_okfail(c.get('ok'))}" for c in snap.critical_caps]
    if snap.caps_unread:
        critical_lines.append(("the rest " if critical_lines else "") + "[yellow]could not be read[/] (fleet-doctor --json)")
    if snap.no_doctor:
        critical_lines.append("[gray]not checked, fleet-doctor is not installed[/]")
    if critical_lines:
        lines.append("critical: " + ", ".join(critical_lines))

    # stability — uptime + last GPU Xid/hang (from the forensics logger)
    if snap.uptime:
        lines.append(f"up {snap.uptime}  ·  Xid: {_line(snap.xid) or '[yellow]could not be read[/]'}")

    # reliability — the event counts (402s / tool-errors / loop-breaks) over the report window
    if snap.reliability_tail:
        lines.append(f"reliability: {snap.reliability_tail} (1d)")

    return "\n".join(lines)


# ── Ops master-detail formatters (OpsItem records -> Rich-markup display strings) ──
# All colors route through anim.color(slot, default) so they stay CSS-valid under Textual (never Rich-256).
_OPS_GLYPH = {"loop": "↻", "dispatch": "→", "research": "⚑", "job": "▪"}


def _ops_status_color(status):
    """anim.color slot for a status, or None for idle/unknown (mirrors format_jobs' palette)."""
    return {
        "ok": anim.color("ok", "green"),
        "fail": anim.color("fail", "red"),
        "running": anim.color("running", "yellow"),
        "scheduled": anim.color("schedule", "cyan"),
        "queued": anim.color("schedule", "cyan"),
        "cancelled": "gray",
        "unrecognised": "yellow",
        "overdue": "yellow",
        "unread": "yellow",
    }.get(status or "", None)


def _ops_mark(status, frame):
    """Status mark as (markup, plain) — colored via anim.color (OK / !! / ~ / » / × / ?? / ! / ▶ / spinner / blank)."""
    if status == "running":
        rc = anim.color("running", "yellow")
        g = anim.spin(frame) if frame is not None else "▶"
        return (f"[{rc}]{g}[/]", g)
    if status == "ok":
        return (f"[{anim.color('ok', 'green')}]OK[/]", "OK")
    if status == "fail":
        return (f"[{anim.color('fail', 'red')}]!![/]", "!!")
    if status == "scheduled":
        return (f"[{anim.color('schedule', 'cyan')}]~[/]", "~")
    plain = {"queued": "»", "cancelled": "×", "unrecognised": "??", "unread": "??", "overdue": "!"}.get(status, "")
    return (f"[{_ops_status_color(status)}]{plain}[/]", plain) if plain else ("", "")  # idle: blank


def _ops_ago(ts, now=None):
    """Humanize an epoch timestamp as an age, relative to `now` or else to the clock; '' if not a usable number, "not measured" if it is yet to come."""
    try:
        delta = (time.time() if now is None else now) - float(ts)
    except (TypeError, ValueError):
        return ""
    if delta < -CLOCK_TOLERANCE:
        return "not measured"
    if delta < 60:
        return "just now"
    if delta < 3600:
        return f"{int(delta // 60)}m ago"
    if delta < 86400:
        return f"{int(delta // 3600)}h ago"
    return f"{int(delta // 86400)}d ago"


def _ops_source(ref):
    """One-line summary of an OpsItem.source_ref (a Job record or a dispatch dict); '' if none/unknown. Never raises."""
    try:
        if ref is None:
            return ""
        if isinstance(ref, dict):
            leg = ref.get("leg", "") or ref.get("name", "") or ""
            base = ref.get("base", "") or ref.get("when", "") or ""
            return " · ".join(str(p) for p in (leg, base) if p)
        rid = getattr(ref, "id", None)
        rkind = getattr(ref, "kind", None)
        if rid or rkind:
            return " · ".join(str(p) for p in (rid, rkind) if p)
        return ""
    except Exception:
        return ""


def format_ops_list(items, selected_id=None, frame=None) -> str:
    """Master list for the Ops tab: one line per OpsItem — kind glyph, status mark (via anim.color), the
    name (bold + glowing in the status color and ▸-prefixed when selected), and a humanized last-run /
    schedule trailer. `frame` (int) animates running rows. Pure, markup-safe, never raises on a bad item."""
    if not items:
        return "(no ops)"
    lines, now = [], time.time()
    for item in items:
        if item is None:
            continue
        try:
            item, notes = item_at(item, now)
            glyph = _OPS_GLYPH.get(getattr(item, "kind", None), "•")
            status = getattr(item, "status", "") or ""
            mark_markup, mark_plain = _ops_mark(status, frame)
            name_plain = _one_line(screen_text(getattr(item, "title", "") or ""))
            name_text = _line(name_plain)
            selected = selected_id is not None and getattr(item, "id", None) == selected_id
            if selected:
                sc = _ops_status_color(status)
                name_markup = f"[b {sc}]{name_text}[/]" if sc else f"[b]{name_text}[/]"
            else:
                name_markup = name_text
            if len(name_plain) > 26:   # no colour, as in _pad_markup, which would print the cut text as markup
                name_plain = name_plain[:26]
                name_markup = _literal(name_plain)
            elif name_plain.endswith("\\"):
                name_plain += " "   # _line puts it there; behind 26 characters it is the space between the columns
            prefix = "▸ " if selected else "  "
            last_run = getattr(item, "last_run", None)
            lastrun = _ops_ago(last_run, now) if isinstance(last_run, (int, float)) else ""
            ref = getattr(item, "source_ref", None)
            sched = str(getattr(ref, "schedule", "") or "") if (ref is not None and not isinstance(ref, dict)) else ""
            if status == "running":
                timing = "running…"
            elif sched:
                timing = sched
            elif status == "scheduled":
                timing = "scheduled"
            else:
                timing = ""
            row = (prefix + glyph + " "
                   + _pad_markup(mark_plain, mark_markup, 3) + " "
                   + _pad_markup(name_plain, name_markup, 27)
                   + lastrun.ljust(9) + " "
                   + _line(timing)).rstrip()
            lines.append(row + _job_notes(notes))
        except Exception:
            continue
    return "\n".join(lines) if lines else "(no ops)"


def format_ops_detail(item) -> str:
    """Detail pane for the Ops tab: the selected OpsItem's fields + a source summary. None → placeholder.
    Pure, markup-safe (data is escaped), never raises."""
    if item is None:
        return "(select an item)"
    try:
        now = time.time()
        item, _ = item_at(item, now)   # its detail holds the notes
        kind = _line(getattr(item, "kind", "") or "")
        title = _line(getattr(item, "title", "") or "")
        status = getattr(item, "status", "") or ""
        sc = _ops_status_color(status)
        status_r = f"[{sc}]{status}[/]" if sc else _line(status)
        last_run = getattr(item, "last_run", None)
        lr = (_ops_ago(last_run, now) or "never") if isinstance(last_run, (int, float)) else "never"
        detail = _lines(getattr(item, "detail", "") or "")
        lines = [f"kind: {kind}", f"title: {title}", f"status: {status_r}", f"last run: {lr}"]
        ref = getattr(item, "source_ref", None)
        if isinstance(ref, dict):                        # dispatch → show the brief
            brief = _lines(str(ref.get("brief", "") or "")[:120])
            if brief:
                lines.append(f"brief: {brief}")
        elif ref is not None:                            # Job → schedule / next-run / last-exit / command
            for label, v in (("schedule", _line(getattr(ref, "schedule", "") or "")), ("next run", format_next_run(ref))):
                if v:
                    lines.append(f"{label}: {v}")
            ls = getattr(ref, "last_status", "")
            if job_outcome(ls) != "none":
                lines.append(f"last exit: {_line(ls)}")
            cmd = getattr(ref, "command", "")
            if cmd:
                lines.append(f"command: {_line(str(cmd)[:120])}")
        if detail:
            lines.append(detail)
        src = _ops_source(ref)
        if src:
            lines.append(f"source: {_line(src)}")
        return "\n".join(lines)
    except Exception:
        return "(item unavailable)"


def format_ops_summary(ops) -> str:
    """One-line counts bar for the Ops tab header — total + by-status + by-kind, colored via anim.color."""
    try:
        if not ops:
            return "[dim]no ops[/]"
        n = len(ops)
        now = time.time()
        rows = [item_at(o, now) for o in ops]
        def c(st):   # a job that is late, or whose state could not be read, counts as that beside its own status
            note = {"overdue": "overdue", "unread": UNREAD_NOTE}.get(st)
            return sum(1 for o, notes in rows if getattr(o, "status", "") == st or note in notes)
        def k(kd):
            return sum(1 for o in ops if getattr(o, "kind", "") == kd)
        parts = [
            f"[b]{n}[/b] ops",
            f"[{anim.color('running', 'yellow')}]▶ {c('running')} running[/]",
            f"[{anim.color('schedule', 'cyan')}]~ {c('scheduled')} scheduled[/]",
            f"[{anim.color('ok', 'green')}]{c('ok')} ok[/]",
        ]
        if c("fail"):
            parts.append(f"[{anim.color('fail', 'red')}]{c('fail')} fail[/]")
        parts.extend(f"[{_ops_status_color(st)}]{c(st)} {st}[/]" for st in ("overdue", "unread", "queued", "cancelled", "unrecognised") if c(st))
        parts.append(f"[dim]{k('loop')} loops · {k('dispatch')} dispatch[/]")
        return "   ".join(parts)
    except Exception:
        return "[dim]ops[/]"


def _ops_dur(started):
    """Elapsed since an epoch start, compact ('45s' / '2m' / '1h'); '' if not a usable number, "not measured" if it is yet to come."""
    try:
        delta = time.time() - float(started)
    except (TypeError, ValueError):
        return ""
    if delta < -CLOCK_TOLERANCE:
        return "not measured"
    if delta < 60:
        return f"{max(0, int(delta))}s"
    if delta < 3600:
        return f"{int(delta // 60)}m"
    return f"{int(delta // 3600)}h"


def format_cloud_legs(cloud, frame=None) -> str:
    """The ☁ CLOUD sub-section of the MODELS panel: which cloud legs (codex/grok/kimi) are running a fleet
    dispatch right now + what they're doing + how long. Pure, markup-safe, never raises."""
    if not cloud:
        return "[dim]☁ cloud: none active[/]"
    lines = ["[b]☁ CLOUD[/b]"]
    for c in cloud:
        try:
            c = c or {}
            name = _tagged("cyan", _one_line(str(c.get("name", "?") or "?")))
            act = _literal(_one_line(str(c.get("activity", "") or "")[:60]))
            dur = _ops_dur(c.get("started"))
            lead = f"[cyan]{anim.spin(frame)}[/] " if frame is not None else "[cyan]☁[/] "
            rest = " ".join(([f"· {act}"] if act else []) + ([f"· [dim]{dur}[/]"] if dur else []))
            lines.append(lead + (name + rest if rest else name.rstrip()))
        except Exception:
            continue
    return "\n".join(lines)


def _unchecked(model) -> tuple:
    """Of a model whose `busy` is None: the colour, what it could not be checked for, and the program that gave no answer. That of an
    ollama model is no warning: a machine without an NVIDIA card has no `nvidia-smi`, and nothing is wrong with it."""
    return ("[yellow]", "requests", "ss") if model.sidecar else ("[dim]", "GPU load", "nvidia-smi")


_ON_CPU = {"all": "runs on the CPU", "part": "runs partly on the CPU", "untold": "may run on the CPU"}   # by ModelState.on_cpu


def cpu_reasons(models) -> list:
    """Why the GPU load does not say whether some of these loaded models are at work: how many for each reason, and the reason."""
    held = [m.on_cpu for m in models if m.loaded and m.busy is None and m.on_cpu]
    untold = held.count("untold")
    on_cpu = len(held) - untold
    return [(count, why) for count, why in (
        (on_cpu, f"run{'s' * (on_cpu == 1)} at least partly on the CPU, so the GPU load does not say if {'it is' if on_cpu == 1 else 'they are'} idle"),
        (untold, f"may run on the CPU, as ollama does not say how much of {'it' if untold == 1 else 'them'} is on a card")) if count]


def format_models(states: list, frame=None) -> str:
    """KANBAN: models by state across 3 columns — IN-FLIGHT (busy) | LOADED (warm) | IDLE (on disk). A loaded model that could
    not be checked stands under LOADED with a ?, and a line under the table says for what. So does one for the rows without a name,
    and one if ollama did not answer.
    `frame` (int) pulses the IN-FLIGHT markers so busy models visibly 'work'; frame=None = static."""
    left_out = list(filter(None, [format_unusable(getattr(states, "unusable", 0), "loaded-model ", "ollama"),
                                  format_unusable(getattr(states, "disk_unusable", 0), "on-disk ", "ollama")]))
    unread, disk_unread = getattr(states, "unread", 0), getattr(states, "disk_unread", 0)
    if unread or disk_unread:   # dim: a machine can do without ollama
        left_out.append(f"[dim]ollama did not answer: its {'models' if unread and disk_unread else 'loaded models' if unread else 'models on disk'} are not known[/]")
    if not states:
        return "\n".join(left_out or ["(no models)"])
    flight = [s for s in states if s.loaded and s.busy]
    loaded = [s for s in states if s.loaded and not s.busy]
    idle = [s for s in states if not s.loaded]

    W = 30

    def cell(mp, mm, s, extra=""):
        name = _one_line(screen_text(_clean_model_name(s.name)))
        plain = f"{mp} {name} {_gb(s.gb)}{extra}"
        if len(plain) > W:   # no colour, as in _pad_markup, which would print the cut text as markup
            return (plain[:W], _literal(plain[:W]))
        return (plain, f"{mm} {_model_cell(s.name)}{_gb(s.gb)}{extra}")

    if frame is not None:
        g = anim.spin(frame)
        ifc = anim.color("in_flight", "yellow")
        flight_cells = [cell(g, anim.glow(g, ifc, frame), s) for s in flight] or [("—", "—")]
    else:
        flight_cells = [cell("●", "●", s) for s in flight] or [("—", "—")]
    loaded_cells = [cell(*(("?", f"{_unchecked(s)[0]}?[/]") if s.busy is None else ("◍", "◍")), s, f" ({s.idle_in})" if s.idle_in else "")
                    for s in loaded] or [("—", "—")]
    idle_cells = [(f"○ {len(idle)} on disk",) * 2] if idle else [("—", "—")]

    cols = [(f"▶ IN-FLIGHT ({len(flight)})", flight_cells),
            (f"◍ LOADED ({len(loaded)})", loaded_cells),
            (f"○ IDLE ({len(idle)})", idle_cells)]
    n = max(len(c[1]) for c in cols)
    out = ["".join(f"[b]{h}[/b]" + " " * (W - len(h)) for h, _ in cols)]   # header: bold, pad on plain len
    for i in range(n):
        row = "".join(_pad_markup(c[1][i][0], c[1][i][1], W) if i < len(c[1]) else " " * W for c in cols)
        out.append(row.rstrip())
    for sidecar in (True, False):
        unknown = [s for s in loaded if s.busy is None and s.sidecar == sidecar and not s.on_cpu]
        if unknown:
            colour, what, program = _unchecked(unknown[0])
            out.append(f"{colour}{'⚠ ' * sidecar}{len(unknown)} loaded model{'s' * (len(unknown) > 1)} (?) could not be checked for {what}[/] ({program})")
    for count, why in cpu_reasons(loaded):
        out.append(f"[dim]{count} loaded model{'s' * (count > 1)} (?) {why}[/]")
    return "\n".join(out + left_out)


def format_coding(dispatches: list, models: list, util: int | None, frame=None) -> str:
    """The coding/activity tab — what the fleet is DOING right now: GPU util, active dispatches,
    loaded/busy models (family-colored), and recent completions. `frame` (int) animates the LIVE bits
    (computing util, running dispatches, in-flight models = pulsing spinners); frame=None = static. A `util` of None: not known."""
    known, util = util is not None, util or 0
    ucolor = "red" if util >= 80 else ("yellow" if util >= 20 else "green")
    if util >= 20:
        tag = anim.active("computing", anim.color("computing", ucolor), frame) if frame is not None else "[yellow](computing)[/]"
    else:
        tag = "[green](idle)[/]"
    lines = [f"GPU utilization: [{ucolor}]{util}%[/]   {tag}" if known else "GPU utilization: [dim]could not be checked[/] (nvidia-smi)", ""]

    running = [d for d in dispatches if d.get("running")]
    lines.append("[b]● ACTIVE DISPATCHES[/b]")
    if running:
        dc = anim.color("dispatching", "yellow")
        for d in running:
            mark = anim.glow(anim.spin(frame), dc, frame) if frame is not None else "[yellow]▶[/]"
            lines.append(f"  {mark} {_line(d.get('leg','?'))} · {_lines(str(d.get('brief') or '')[:90])}")
    else:
        lines.append("  (none running — press d to dispatch)")
    lines.append("")

    loaded = [m for m in models if m.loaded]
    lines.append("[b]● MODELS IN VRAM[/b]")
    if loaded:
        for m in loaded:
            if m.busy:
                state = anim.active("in-flight", anim.color("in_flight", "yellow"), frame) if frame is not None else "[yellow]▶ in-flight[/]"
            elif m.busy is None and m.on_cpu:
                state = f"[dim]? not known, {_ON_CPU[m.on_cpu]}[/]"
            elif m.busy is None:
                colour, what, program = _unchecked(m)
                state = f"{colour}? could not be checked for {what}[/] ({program})"
            else:
                state = "[green]◍ warm[/]    "
            tail = f"  idle in {m.idle_in}" if m.idle_in else ""
            lines.append(f"  {state}  {_color_model(m.name)} {_gb(m.gb)}{tail}")
    else:
        lines.append("  (none loaded — GPU idle)" if known else "  (none loaded)")
    lines.append("")

    done = [d for d in dispatches if not d.get("running")][:5]
    if done:
        lines.append("[b]● RECENT DISPATCHES[/b]")
        for d in done:
            lines.append(f"  [{anim.color('ok', 'green')}]✓[/] {_stamp(d.get('when',''))} "
                         f"{_line(d.get('leg','?'))} · {_lines(str(d.get('brief') or '')[:70])}")
    return "\n".join(lines)


def format_focus(state: FocusState) -> str:
    """Format a focus state into a display string."""
    if state.on:
        if state.since:
            return f"FOCUS ON - scope={_line(state.scope)} since {_line(state.since)}"
        else:
            return f"FOCUS ON - scope={_line(state.scope)}"
    else:
        return "focus: off"


def _human_checked(ts: str | None) -> str:
    """Display-only: 'never checked' or a relative 'checked Nm/h/d ago'. Never mutates the stored value;
    None, or a text that is no time, gives 'last check not known' rather than raising."""
    if ts is None:
        return "last check not known"
    if not ts:
        return "never checked"
    try:
        t = datetime.datetime.fromisoformat(ts)
        if t.tzinfo is None:
            t = t.replace(tzinfo=datetime.timezone.utc)
        secs = (datetime.datetime.now(datetime.timezone.utc) - t).total_seconds()
        if secs < -CLOCK_TOLERANCE:
            return "check time not measured"
        if secs < 90:
            return "checked just now"
        if secs < 5400:
            return f"checked {int(secs // 60)}m ago"
        if secs < 129600:
            return f"checked {int(secs // 3600)}h ago"
        return f"checked {int(secs // 86400)}d ago"
    except (ValueError, TypeError):
        return "last check not known"


def format_research_playlists(playlists, frame=None) -> str:
    """Render the Research Playlists panel: one clickable row per playlist (▶ check = ask the orchestrator to check
    it for new videos + stage them). Pure — no I/O, no state. Names are literal text."""
    if getattr(playlists, "unread", 0):
        return "[yellow]⚠ Research playlists could not be read (~/.fleet_tui/research_playlists.json).[/]"
    # Under the rows, as a click counts them from the top.
    notes = list(filter(None, [format_unusable(getattr(playlists, "unusable", 0), box="research_playlists.json")]))
    unknown = getattr(playlists, "state_unread", False)
    if unknown and playlists:
        notes.append("[yellow]⚠ research_playlists_state.json could not be read and is left as it is[/]")
    if not playlists:
        return "\n".join(notes) or "[dim]No research playlists configured (~/.fleet_tui/research_playlists.json).[/]"
    lines = []
    for p in playlists:
        lines.append(f"[cyan]▶ check[/]  [b]{_line(p.name)}[/]   [dim]{'last check not known' if unknown else _human_checked(p.last_checked)}[/]")
    lines += notes
    lines.append("[dim]click a playlist → the orchestrator checks it for new videos + stages them for the research team[/]")
    return "\n".join(lines)


def _receipt_size(size):
    """Receipt size with the established KB/MB bands; zero is an explicit empty result."""
    try:
        size = max(0, int(size))
    except (TypeError, ValueError):
        size = 0
    if size >= 1024 * 1024:
        return f"[dodgerblue]{size / (1024 * 1024):.1f}MB[/]"
    kb = size / 1024
    color = "green" if kb <= 2 else ("yellow" if kb <= 9 else ("coral" if kb <= 20 else "hotpink"))
    return f"[{color}]{kb:.1f}KB[/]"


def _one_line(text):
    """`text` with a space for every control character and line separator."""
    return re.sub("[\x00-\x1f\x7f-\x9f\u2028\u2029]", " ", text)


def _cut(text, width):
    """`text` on one line and in at most `width` terminal cells; a longer one ends in "…".

    A text with nothing to see in it, such as only joiners, gives "".
    """
    # A joiner or variation selector at the start joins nothing, and set_cell_size counts it one cell short.
    text = _one_line(text).lstrip("\u200d\ufe0f")
    if not any(cell_len(char) for char in text if not char.isspace()):
        return ""
    return text if cell_len(text) <= width else set_cell_size(text, max(0, width - 1)) + "…"


def _literal(text):
    """`text` as markup that Textual prints unchanged; escape() leaves it "[1]", "[B]" and a lone "[" as tags.

    A "\\" at the end would escape the tag after it, so put a space before that tag.
    """
    return text.replace("[", r"\[")


def _lines(value):
    """A value from outside as markup that Textual prints unchanged, over its own lines. A tag may follow it directly."""
    text = _literal(re.sub("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f\u2028\u2029]", " ", screen_text(value)))
    return text + " " if text.endswith("\\") else text


def _line(value):
    """The same on one line."""
    return _lines(_one_line(screen_text(value)))


def _stamp(when):
    """`when` in brackets, on one line."""
    text = f"[{screen_text(when)}]"
    return text if _BRACKETED_TIME.fullmatch(text) else _line(text)


def _tagged(style, text):
    """`text` printed unchanged in `style`, and the space after it, which stands inside the tag if `text` ends in "\\"."""
    return f"[{style}]{_literal(text)}" + (" [/]" if text.endswith("\\") else "[/] ")


def _is_style(text):
    """Whether Textual reads `[text]` as one tag: a colour, or any other style such as "bold red" or "$primary".

    Color.parse alone would refuse the styles. A name Textual does not know is a tag too; it is painted without colour.
    """
    try:
        from textual.content import Content
        spans = Content.from_markup(f"[{text}]x[/]").spans
        # Textual drops some control characters from all markup, so compare with what is left of `text`.
        return [span.style for span in spans] == [Content.from_markup(_literal(text)).plain]
    except Exception:
        return False


def _receipt_row(row, width=58):
    """One receipt, `width` cells wide: model reserved before filename and a right-flush size/date tail."""
    name = _cut(str(getattr(row, "name", "") or ""), width) or "?"
    model = _cut(str(getattr(row, "model", "") or ""), width)
    ts = _cut(str(getattr(row, "ts", "") or "")[:10], 20).rstrip()
    status = str(getattr(row, "status", "unknown") or "unknown")
    color = {"ok": "green", "empty": "yellow", "failed": "red"}.get(status, "gray")
    size = _receipt_size(getattr(row, "bytes", 0))
    plain_size = re.sub(r"\[/?[^\]]+\]", "", size)
    plain_tail = f" {plain_size} {ts}".rstrip()
    # Measured with the space that follows: a joiner (U+200D) at the end of a text takes that space into its cell.
    room = width - cell_len(plain_tail + " ")
    if model:
        model = _cut(model, room - 1 - min(8, cell_len(name))) + " "
    name = _cut(name, room - cell_len(model))
    padding = " " * (room + 1 - cell_len(model + name + " "))
    model_cell = f"[cyan]{_literal(model)}[/]" if model else ""
    return f"{model_cell}[{color}]{_literal(name)} [/]{padding} {size} {_literal(ts)}".rstrip()


def format_unusable(count, what="", box=""):
    """One line for ledger rows a reader had to leave out, after the box's name if given; "" when there are none."""
    if not count:
        return ""
    lead = f"{_literal(screen_text(box))}: " if box else ""
    return f"[yellow]⚠ {lead}{count} {what}{'row' if count == 1 else 'rows'} could not be used[/]"


def format_receipt_grid(rows, boxes, width=58):
    """Render the first two configured boxes side-by-side; a single box has no phantom right column.

    `width` is the terminal cells of one column, 43 or more. In a narrower one the longest size and time leave no
    room for a name, and that row moves the separator.
    """
    boxes = list(boxes or [])
    if not boxes:
        return "[dim]receipts: n/a[/]"
    columns = []
    for box in boxes[:2]:
        records = [row for row in (rows or []) if getattr(row, "box", "local") == box.name]
        name = screen_text(box.name)
        if len(boxes) > 1:
            name = _cut(name, width - 9)
        # Each cell with the number of terminal cells it takes.
        columns.append([(f"[b]{_literal(name)} RECEIPTS[/b]", cell_len(name + " RECEIPTS"))]
                       + ([(_receipt_row(row, width), width) for row in records[:6]] or [("[dim]n/a[/]", 3)]))
    # Under the grid, so a note never shifts one column and a box without a column is named too.
    notes = [format_unusable(count, "receipt ", name) for name, count in getattr(rows, "by_box", {}).items() if count]
    notes += [f"[yellow]⚠ {_literal(screen_text(name))}: receipts file could not be read[/]" for name in getattr(rows, "unread_boxes", ())]
    if len(columns) == 1:
        return "\n".join([cell for cell, _ in columns[0]] + notes)
    left, right = columns
    out = []
    for index in range(max(len(left), len(right))):
        a, used = left[index] if index < len(left) else ("", 0)
        b, _ = right[index] if index < len(right) else ("", 0)
        out.append(a + " " * (width - used) + " │ " + b)
    return "\n".join(out + notes)


def format_box_models(boxes, models_by_box, throughput=None):
    """Only serving rows receive a rate; labels and colors originate in boxes.json."""
    lines = ["[yellow]⚠ boxes.json could not be read: only this machine is shown, without its relay files[/]"] if getattr(boxes, "unread", 0) else []
    lines += filter(None, [format_unusable(getattr(boxes, "unusable", 0), box="boxes.json")])
    rates = throughput or {}
    for box in boxes or []:
        rows = list((models_by_box or {}).get(box.name, []) or [])
        lines.append(f"[b]{_literal(screen_text(box.name))} MODELS[/b]")
        serving = [row for row in rows if getattr(row, "loaded", False) or getattr(row, "state", "") in {"asleep", "down"}]
        if not serving:
            lines.append("[dim]n/a[/]")
            continue
        for row in serving:
            device = str(getattr(row, "device", "") or "")
            label = getattr(box, "device_labels", {}).get(device)
            badge = _one_line(str(label.badge)) if label and label.badge else ""
            if badge:
                badge = _tagged(label.color, badge) if _is_style(label.color) else _literal(badge) + " "
            state = str(getattr(row, "state", "") or "")
            at_work = state == "busy" or not state and getattr(row, "busy", False)   # only a relay file gives a `state`
            if at_work:
                mark, state_text = "[yellow]▶[/]", "busy"
            elif state == "asleep":
                mark, state_text = "[dim]◌[/]", "asleep"
            elif state == "down":
                mark, state_text = "[red]×[/]", "down"
            elif getattr(row, "busy", False) is None and (getattr(box, "models_path", "") or getattr(box, "kind", "local") != "local"):
                mark, state_text = "[dim]?[/]", "not known (relay file)"   # it holds `"busy": null`; nothing was checked here
            elif getattr(row, "busy", False) is None and getattr(row, "on_cpu", ""):
                mark, state_text = "[dim]?[/]", f"not known, {_ON_CPU[row.on_cpu]}"
            elif getattr(row, "busy", False) is None:
                colour, _, program = _unchecked(row)
                mark, state_text = f"{colour}?[/]", f"could not be checked ({program})"
            else:
                mark, state_text = "◍", "idle"
            rate = (rates.get(box.name, {}) or {}).get(getattr(row, "name", ""))
            serving = (not getattr(row, "port", 0) and getattr(row, "loaded", False)) or at_work
            rate_text = f" [dim]{rate.tok_s:.1f} tok/s[/]" if serving and rate and rate.tok_s > 0 else ""
            wake = " [dim]wake on use[/]" if getattr(row, "wake_on_use", False) else ""
            port = f"[dim]:{row.port}[/] " if getattr(row, "port", 0) else ""
            lines.append(f"{mark} {_model_cell(getattr(row, 'name', '?'))}{badge}{port}[dim]{state_text}[/]{rate_text}{wake}")
    return "\n".join(lines) if lines else "[dim]models: n/a[/]"


def format_lanes(lanes, boxes):
    """Union lane rows with each box's admits and a compact +N initial attribution."""
    lines = ["[b]LANES[/b]"]
    for lane in lanes or []:
        cells = []
        for box in boxes or []:
            count = int((getattr(lane, "admits_by_box", {}) or {}).get(box.name, 0) or 0)
            name = screen_text(box.name)
            suffix = f" +{count}{_literal(name[:1].upper())}" if count else ""
            cells.append(f"{_literal(name)}:{count}{suffix}")
        lines.append(f"{_literal(_one_line(str(getattr(lane, 'lane', '?'))))} {getattr(lane, 'live', 0)}  " + "  ".join(cells))
    return "\n".join(lines) if len(lines) > 1 else "[b]LANES[/b]\n[dim]n/a[/]"


def format_downloads(rows):
    """Acquisition rows retain their explicit box attribution; no path-based host guess is made."""
    lines = [(_tagged("gray", _one_line(str(row.file))) + _tagged("cyan", _one_line(str(row.agent or "?")))
              + _tagged("gold", _one_line(str(row.box)))).rstrip() for row in rows or []]
    note = format_unusable(getattr(rows, "unusable", 0), "download ")
    unread = getattr(rows, "unread", 0)
    notes = [note] if note else []
    if unread:
        notes.append(f"[yellow]⚠ {unread} download file{'s' * (unread > 1)} could not be read[/]")
    return "\n".join((lines or ["[dim]downloads: n/a[/]"]) + notes)
