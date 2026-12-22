"""Source reader for inbox items."""
from fleet_tui.paths import regular, resolve
from fleet_tui.models import InboxItem
import json
import os
import re
import shutil
import unicodedata
import uuid
from contextlib import contextmanager

DEP_TRIGGER   = resolve("curation_dir", ".dep_update_trigger")
CURATION_TRIGGER = resolve("curation_dir", ".trigger")
GITHUB_ALERT  = resolve("curation_dir", ".github_action_alert")
HF_DIGEST     = resolve("curation_dir", "HF_WATCH_DIGEST.md")
REJECTS       = resolve("curation_dir", "CURATION_REJECTS_REVIEW.md")
AUTOMATION_ALERT = resolve("curation_dir", ".automation_alert")
BACKUP_ALERT     = resolve("curation_dir", ".backup_alert")
SUPPLY_ALERT     = resolve("curation_dir", ".supply_chain_alert")
HIVE_ALERT       = resolve("hive_alert")
TELEGRAM_TRIGGER = resolve("curation_dir", ".telegram_trigger")
UNUSABLE_SHOWN = 5   # lines of AUTOMATION_ALERT that automation_item() could not use and quotes
BLANK = " \t\r\n"     # JSON's whitespace; a line or file of nothing else is empty


class DamagedJson(dict):
    """The empty dict read_json() returns for a file that is there and could not be read."""
    path = reason = quote = ""


class DamagedText(str):
    """The empty string read_text() returns for a file that is there and could not be read."""
    path = reason = quote = ""


def _why(error: Exception) -> str:
    return getattr(error, "strerror", None) or type(error).__name__


def _damaged(found, path, reason, quote=""):
    """`found` with what damaged_item() says about it. `reason` is a text or the exception."""
    if isinstance(reason, Exception):
        reason = _why(reason)
    found.path, found.reason, found.quote = str(path), reason, quote
    return found


LOOKS_BLANK = "\u115f\u1160\u2800\u3164\uffa0"   # Hangul fillers and the empty Braille cell: letters and signs to Unicode


def _quoted(text: str, limit: int = 200) -> str:
    """`text` from its first visible character on, cut to `limit` characters; its ascii() form if it has none."""
    text = text.strip(BLANK)
    first = next((n for n, char in enumerate(text)
                  if unicodedata.category(char)[0] not in "CMZ" and char not in LOOKS_BLANK), None)
    shown = ascii((text.strip() or text)[:limit]) if first is None else text[first:].rstrip()
    return shown if len(shown) <= limit else shown[:limit - 1] + "…"


def read_json(path) -> dict:
    """Read a JSON file. Never raises.

    A file that is missing or empty gives {}. One that is there and holds no JSON object Python can read, is no regular
    file or may not be opened, gives an empty DamagedJson.
    """
    if path is None:
        return {}
    try:
        with open(path, 'r', errors='surrogateescape', opener=regular) as f:
            text = f.read()
    except (FileNotFoundError, NotADirectoryError):
        return {}
    except Exception as error:
        return _damaged(DamagedJson(), path, error)
    if not text.strip(BLANK):
        return {}
    try:
        text.encode()   # raises on a byte that is no text
        obj = json.loads(text)
        if isinstance(obj, dict):
            return obj
    except Exception:
        pass
    return _damaged(DamagedJson(), path, "no readable JSON object", _quoted(re.sub("[\udc80-\udcff]", "\ufffd", text)))


def read_text(path) -> str:
    """Read a text file. Never raises. A byte that is no text becomes U+FFFD.

    A missing file gives "", and one that is no regular file or may not be opened an empty DamagedText.
    """
    if path is None:
        return ""
    try:
        with open(path, 'r', errors='replace', opener=regular) as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except Exception as error:
        return _damaged(DamagedText(), path, error)


def damaged_item(found, source: str, name: str, priority: str) -> InboxItem | None:
    """Build an inbox item for a file read_json() or read_text() found damaged; None for any other."""
    if not getattr(found, "reason", ""):
        return None
    body = [f"{found.path} could not be read: {found.reason}", found.quote, "ack does not clear it; repair or remove the file"]
    return InboxItem(source=source, title=f"{name}: unreadable file", priority=priority, pending=True,
                     detail=f"{os.path.basename(found.path)} could not be read: {found.reason}",
                     body="\n".join(filter(None, body)))


def _entries(d: dict, key: str) -> list:
    """The list under `key`; a single value counts as a list of one, and null as none."""
    value = d.get(key)
    return value if isinstance(value, list) else [] if value is None else [value]


def dep_item(d: dict) -> InboxItem | None:
    """Build an inbox item for dependency updates."""
    if d.get("pending"):
        updates = [u if isinstance(u, dict) else {"name": u} for u in _entries(d, "updates")]
        return InboxItem(
            source="dep",
            title=f"{len(updates)} dependency update(s)",
            age=d.get("iso",""),
            priority="normal",
            pending=True,
            detail=", ".join(str(u.get("name","?")) for u in updates),
            body="\n".join(f"• {u.get('name','?')}: {u.get('local','?')} → {u.get('latest','?')}"
                           f"  ({u.get('crit','')})" for u in updates)
        )
    return damaged_item(d, "dep", "Dependency updates", "normal")


def curation_item(d: dict) -> InboxItem | None:
    """Build an inbox item for curation passes."""
    if d.get("pending"):
        reasons = _entries(d, "reasons")
        return InboxItem(
            source="curation",
            title=f"Curation pass {d.get('pass_n','?')} due",
            age=d.get("iso",""),
            priority="normal",
            pending=True,
            detail="; ".join(map(str, reasons)),
            body="Reasons:\n" + "\n".join(f"• {r}" for r in reasons) + f"\n\n(pass {d.get('pass_n','?')})"
        )
    return damaged_item(d, "curation", "Curation pass", "normal")


def github_item(text: str) -> InboxItem | None:
    """Build an inbox item for GitHub alerts."""
    if text.strip():
        return InboxItem(
            source="github",
            title="GitHub action alert",
            priority="crit",
            pending=True,
            detail=text.strip().splitlines()[0][:120],
            body=text.strip()
        )
    return damaged_item(text, "github", "GitHub action alert", "crit")


def rejects_item(text: str) -> InboxItem | None:
    """Build an inbox item for curation rejects."""
    # A REAL pending reject = a "### R<digits>" block still marked STATUS: UNREVIEWED.
    # Excludes the file's disclaimer prose AND the "### R<id>" format-template example — both of which
    # contain the word "unreviewed" but are NOT actionable (the old code counted those → false "2 pending").
    entries = re.split(r'(?m)(?=^### R\d+)', text)
    pending = []
    for e in entries:
        if re.match(r'^### R\d+', e) and re.search(r'STATUS:\s*UNREVIEWED', e, re.I) and '✓ reviewed' not in e:
            pending.append(e.strip().splitlines()[0])
    if not pending:
        return damaged_item(text, "rejects", "Curation rejects", "normal")
    return InboxItem(
        source="rejects",
        title="Curation rejects to review",
        priority="normal",
        pending=True,
        detail=f"{len(pending)} unreviewed",
        body="\n".join(pending)
    )


def hf_item(text: str) -> InboxItem | None:
    """Build an inbox item for the HF-watch digest — a CLEAN summary (latest scan header + the model
    names flagged for eval), NOT a raw dump of the markdown/JSON. The digest is an append-only log of
    `## HF-WATCH <date> — N new models` blocks with `### 🔔 SIGNAL — <model>` entries + JSON bodies;
    dumping its first 25 lines flooded the inbox with stray JSON (fixed 2026-07-07)."""
    if not text.strip():
        return damaged_item(text, "hf", "HF-watch digest", "fyi")
    lines = text.strip().splitlines()
    headers = [ln.strip().lstrip("# ").strip() for ln in lines if ln.strip().startswith("## HF-WATCH")]
    latest = headers[-1] if headers else "HF-watch digest"
    # SIGNAL model names (the actionable, needs-eval entries), deduped in order; show the most recent few
    sigs = []
    for ln in lines:
        m = re.search(r'SIGNAL\s*[—:\-]\s*(.+?)\s*$', ln)
        if m:
            name = m.group(1).strip()
            if name and name not in sigs:
                sigs.append(name)
    if sigs:
        recent = sigs[-8:]
        body = "Models flagged for eval:\n" + "\n".join(f"• {s}" for s in recent)
        detail = f"{len(sigs)} model(s) flagged · {latest}"
    else:
        body = latest
        detail = latest
    return InboxItem(source="hf", title="HF-watch digest", priority="fyi", pending=True,
                     detail=detail[:120], body=body)


def automation_item(text: str) -> InboxItem | None:
    """Build an inbox item for automation alerts.

    A line is unusable if it is no JSON object with a `ts`, a `job` and a `detail`, or holds a number too long
    for Python. The body ends with the count of these lines and the first of them as written, without the spaces
    around them, because ack() clears the whole file. A line with nothing but JSON whitespace is no line.
    """
    parsed, unusable = [], []
    for line in text.split("\n"):   # not splitlines(): a JSON text may hold U+2028 as it is
        if not line.strip(BLANK):
            continue
        try:
            e = json.loads(line)
            parsed.append((e["ts"], e["job"], e["detail"]))
        except Exception:
            unusable.append(line)
    if not parsed and not unusable:
        return damaged_item(text, "automation", "Automation alerts", "crit")
    n = len(parsed)
    first_ts = parsed[0][0] if parsed else ""
    jobs = list(dict.fromkeys(str(job) for _, job, _ in parsed))  # deduped, preserve order
    body = [f"• [{ts}] {job}: {detail}" for ts, job, detail in parsed]
    if unusable:
        body.append(f"{len(unusable)} line(s) could not be read; ack clears them{' too' if parsed else ''}:")
        body += [_quoted(line) for line in unusable[:UNUSABLE_SHOWN]]
        if len(unusable) > UNUSABLE_SHOWN:
            body.append(f"… and {len(unusable) - UNUSABLE_SHOWN} more")
    return InboxItem(
        source="automation",
        title=f"{n} automation failure(s)" if parsed else f"Automation alerts: {len(unusable)} unreadable line(s)",
        age=first_ts,
        priority="crit",
        pending=True,
        detail=", ".join(jobs) if parsed else _quoted(unusable[0], 120),
        body="\n".join(body)
    )


def backup_item(d: dict) -> InboxItem | None:
    """Build an inbox item for backup alerts."""
    if d.get("pending"):
        return InboxItem(
            source="backup",
            title="Off-box backup ALERT",
            priority="crit",
            pending=True,
            detail=str(d.get("detail",""))[:120],
            body=str(d.get("detail",""))
        )
    return damaged_item(d, "backup", "Off-box backup ALERT", "crit")


def supply_item(d: dict) -> InboxItem | None:
    """Build an inbox item for supply-chain alerts."""
    if d.get("pending"):
        return InboxItem(
            source="supply",
            title="Supply-chain scan flagged",
            priority="crit",
            pending=True,
            detail=str(d.get("detail",""))[:120],
            body=str(d.get("detail",""))
        )
    return damaged_item(d, "supply", "Supply-chain scan", "crit")


def hive_item(text: str) -> InboxItem | None:
    """Build an inbox item for hive drift alerts."""
    if text.strip():
        first_line = text.strip().splitlines()[0]
        return InboxItem(
            source="hive",
            title="HIVE drift alert",
            priority="normal",
            pending=True,
            detail=first_line[:120],
            body=text.strip()
        )
    return damaged_item(text, "hive", "HIVE drift alert", "normal")


def telegram_item(d: dict) -> InboxItem | None:
    """Build an inbox item for telegram triggers."""
    if d.get("pending"):
        return InboxItem(
            source="telegram",
            title="Telegram msg awaiting the orchestrator",
            priority="fyi",
            pending=True,
            detail=f"{d.get('count',0)} message(s), {d.get('directed',0)} directed",
            body="Owner message(s) pending in .telegram_context.md — the orchestrator answers on next turn or headless cron."
        )
    return damaged_item(d, "telegram", "Telegram trigger", "fyi")


def build_inbox(automation_text, backup, supply, dep, curation, github_text,
                hive_text, rejects_text, hf_text, telegram) -> list[InboxItem]:
    """Compose all inbox items in order (crit-class first)."""
    items = []
    
    # Add items in the specified order
    item = automation_item(automation_text)
    if item:
        items.append(item)
        
    item = github_item(github_text)
    if item:
        items.append(item)
        
    item = backup_item(backup)
    if item:
        items.append(item)
        
    item = supply_item(supply)
    if item:
        items.append(item)
        
    item = dep_item(dep)
    if item:
        items.append(item)
        
    item = curation_item(curation)
    if item:
        items.append(item)
        
    item = hive_item(hive_text)
    if item:
        items.append(item)
        
    item = rejects_item(rejects_text)
    if item:
        items.append(item)
        
    item = hf_item(hf_text)
    if item:
        items.append(item)
        
    item = telegram_item(telegram)
    if item:
        items.append(item)
        
    return items


def list_inbox() -> list[InboxItem]:
    """Get all pending inbox items."""
    return build_inbox(
        read_text(AUTOMATION_ALERT),
        read_json(BACKUP_ALERT),
        read_json(SUPPLY_ALERT),
        read_json(DEP_TRIGGER),
        read_json(CURATION_TRIGGER),
        read_text(GITHUB_ALERT),
        read_text(HIVE_ALERT),
        read_text(REJECTS),
        read_text(HF_DIGEST),
        read_json(TELEGRAM_TRIGGER)
    )


MISSING = object()


def _bytes(path):
    """What is in the file at `path`; MISSING if there is none, and None if it cannot be read."""
    try:
        with open(path, "rb", opener=regular) as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return MISSING
    except Exception:
        return None


NOTHING = "nothing to clear"
CHANGED = "the alert changed meanwhile"


class NotCleared(Exception):
    """Why clear() left a file as it is."""


@contextmanager
def _step(what: str):
    """Say `what` went wrong, and the system's word for it, if the block raises."""
    try:
        yield
    except Exception as error:
        raise NotCleared(f"{what}: {_why(error)}") from error


def _unchanged(path, before) -> None:
    """Raise NotCleared unless _bytes() still gives `before` for the file at `path`."""
    if before is None:   # what could not be read is not known to be the same
        raise NotCleared("the file could not be read")
    now = _bytes(path)
    if now is None:
        raise NotCleared("the file could not be read a second time")
    if now != before:
        raise NotCleared(CHANGED)


def _replace(path, text: str, before) -> None:
    """Put a new file with `text` in the place of the one at `path`, unless that no longer holds the bytes `before`.

    Raises NotCleared if it cannot; the old file is whole then. An alert written between the comparison and the replace is still lost."""
    path = os.path.realpath(path)       # a link stays a link
    with _step("the file may not be written"):
        open(path, "r+", opener=regular).close()
    old = os.stat(path)
    mode = old.st_mode & 0o777
    # its own for each call, as two may overlap; never open to more users than the file is
    new = os.path.join(os.path.dirname(path), f"inbox-ack-{uuid.uuid4().hex}.tmp")
    with _step("no new file can be made in its folder"):
        f = open(new, "x", opener=lambda name, flags: os.open(name, flags, mode))
    try:   # from here on the file is this call's to remove
        with f:
            with _step("its owner and group cannot be kept"):
                os.chown(new, old.st_uid, old.st_gid)   # raises if the system refuses it
            shutil.copymode(path, new)   # what the umask took away
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        _unchanged(path, before)
        os.replace(new, path)
    except BaseException:
        if os.path.exists(new):
            os.remove(new)
        raise


def ack(source: str) -> bool:
    """Owner GATE action — acknowledge/clear a pending inbox item by source (via the existing gated path:
    truncate the alert / set the trigger's pending=false). Returns True if it cleared something; clear() says why not."""
    return not clear(source)


def clear(source: str) -> str:
    """Do what ack() says. Returns "" if that cleared something, NOTHING if there was no alert to clear, and otherwise why the
    alert still stands. A file that could not be read stays as it is, and so does one that changed meanwhile or a
    trigger whose new text could not be written."""
    configured = {"github": GITHUB_ALERT, "dep": DEP_TRIGGER,
                  "curation": CURATION_TRIGGER, "automation": AUTOMATION_ALERT,
                  "hive": HIVE_ALERT, "backup": BACKUP_ALERT, "supply": SUPPLY_ALERT}
    if source not in configured:
        return "it is not cleared from here"
    if configured[source] is None:
        return NOTHING
    read = read_text if source in ("github", "automation", "hive") else read_json
    before = _bytes(configured[source])              # first, so that a text newer than `found` counts as a change
    found = read(configured[source])
    if getattr(found, "reason", ""):
        return f"the file could not be read: {found.reason}"   # nobody knows what is in it
    try:
        if source in ("dep", "curation", "backup", "supply"):
            if not found and not os.path.exists(configured[source]):
                return ""
            if not found:                            # an empty file has nothing to clear
                _unchanged(configured[source], before)
                return NOTHING
            found["pending"] = False
            _replace(configured[source], json.dumps(found, indent=2), before)
        else:
            if os.path.exists(configured[source]):   # an alert written between this and the truncation is still lost
                _unchanged(configured[source], before)
            with _step("the file may not be written"):
                open(configured[source], "w", opener=regular).close()   # truncate the alert file
        return ""
    except NotCleared as why:
        return str(why)
    except Exception as error:
        return f"the file could not be written: {_why(error)}"
