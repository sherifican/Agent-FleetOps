"""Pure readers for the ops source."""

import os
from datetime import datetime
import time

from fleet_tui.models import Job, OpsItem
from fleet_tui.sources import jobs
from fleet_tui.sources import dispatch

# What the last run of a scheduled job came to. A status that is not here is "unrecognised", never ok and never a failure.
_JOB_OUTCOMES = {
    "ok": "ok",
    "fail": "fail", "failed": "fail", "error": "fail", "delivery_failed": "fail", "blocked_config": "fail",
    "delivery_queued": "queued", "queued": "queued",
    "cancelled": "cancelled",
    "": "none", "unknown": "none",   # sources/jobs.py puts "unknown" where no status was recorded; the word itself says no more
}


def job_outcome(status) -> str:
    """The one reading of a job's last_status: ok | fail | queued | cancelled | none | unrecognised.

    "none": no status was recorded, as for a job that never ran and for every crontab line. Upper and lower case
    and spaces around the word make no difference.
    """
    if status is None:
        return "none"
    return _JOB_OUTCOMES.get(status.strip().lower(), "unrecognised") if isinstance(status, str) else "unrecognised"


# How long after its next run a job counts as overdue: a scheduler looks once a minute or so, runs jobs one after the
# other, and a script may take ten minutes.
OVERDUE_SECONDS = 900


def is_overdue(job, now) -> bool:
    """Whether the job's next run is more than OVERDUE_SECONDS before `now` and it is not running. A job without a next run,
    such as a crontab line, or with one that is no time, is not overdue. Neither is one that is paused, has no schedule, or
    does not say whether it is paused. A time without a zone is local time."""
    try:
        return (not job.running and job.enabled is True and not job.unscheduled
                and now - datetime.fromisoformat(job.next_run).timestamp() > OVERDUE_SECONDS)
    except Exception:
        return False


UNREAD_NOTE = "state could not be read"


def job_state(job, now) -> tuple:
    """(status, notes) of a job's row at `now`, from one decision. The status is running, or what the last run came to if
    that needs a look, or what is known of the next run; the notes are what the row says beside it."""
    outcome, enabled = job_outcome(getattr(job, "last_status", "")), getattr(job, "enabled", True)
    overdue = is_overdue(job, now)
    notes = {None: [UNREAD_NOTE], False: ["paused"]}.get(enabled, []) + (["overdue"] if overdue else [])
    if getattr(job, "running", False):
        status = "running"
    elif outcome not in ("ok", "none"):   # a late or paused job keeps it, and the notes say the rest
        status = outcome
    elif enabled is None:
        status = "unread"
    elif overdue:
        status = "overdue"
    elif outcome == "ok":
        status = "ok"
    elif enabled and (getattr(job, "next_run", "") or getattr(job, "kind", "") == "systemcron"):
        status = "scheduled"
    else:
        status = "idle"
    return status, notes


def item_at(item, now) -> tuple:
    """(row, notes) as they are at `now`. The row that build_ops made of a job is made again, since its status and detail
    depend on the time. Any other row, such as a dispatch, stays as it is and has no notes."""
    job = getattr(item, "source_ref", None)
    built = _job_to_opsitem(job, now) if isinstance(job, Job) else None
    if built is None or built.id != getattr(item, "id", None):
        return item, []
    return built, job_state(job, now)[1]


def _job_to_opsitem(job, now) -> OpsItem | None:
    """Convert a Job to an OpsItem as it is at `now`. Returns None for invalid jobs."""
    try:
        if job is None:
            return None

        # Determine id
        if getattr(job, "id", ""):
            job_id = f"loop:{job.id}"
        else:
            # For systemcron jobs, create deterministic id from name
            job_name = getattr(job, "name", "") or ""
            job_id = f"loop:sys:{job_name}"

        # Determine title
        title = getattr(job, "name", "") or "?"

        status, notes = job_state(job, now)

        # Parse last_run
        last_run_str = getattr(job, "last_run", "")
        last_run = None
        if last_run_str:
            try:
                last_run = datetime.fromisoformat(last_run_str).timestamp()
            except Exception:
                pass

        # Build detail
        schedule = getattr(job, "schedule", "") or ""
        last_line = getattr(job, "last_line", "") or ""
        if schedule and last_line:
            detail = f"{schedule} · {last_line}"
        elif schedule:
            detail = schedule
        elif last_line:
            detail = last_line
        else:
            recorded = getattr(job, "last_status", None)
            detail = "" if recorded is None else str(recorded)   # as text: the file may hold false or a number
        for note in notes:
            detail = f"{'' if note == 'paused' else '⚠ '}{note.upper()} · {detail}"

        return OpsItem(
            id=job_id,
            kind="loop",
            title=title,
            status=status,
            last_run=last_run,
            detail=detail,
            source_ref=job
        )
    except Exception:
        return None


def _dispatch_to_opsitem(d) -> OpsItem | None:
    """Convert a dispatch dict to an OpsItem. Returns None for invalid dispatches."""
    try:
        if not isinstance(d, dict):
            return None

        # Determine id
        base = d.get("base", "") or ""
        if base:
            job_id = f"dispatch:{base}"
        else:
            when = d.get("when", "") or ""
            leg = d.get("leg", "?") or "?"
            job_id = f"dispatch:{when}-{leg}"

        # Determine title
        title = d.get("leg", "?") or "?"

        # Determine status
        running = d.get("running", False)
        status = "running" if running else "idle"

        # Parse last_run
        when = d.get("when", "")
        last_run = None
        if when:
            try:
                last_run = time.mktime(time.strptime(when, "%Y%m%d-%H%M%S"))
            except Exception:
                pass

        # Build detail
        tail = d.get("tail", "") or ""
        brief = d.get("brief", "") or ""
        detail = tail or brief
        
        # Check for feedback debt
        if base:  # Only check if we have a valid base name
            try:
                feedback_file = os.path.join(dispatch.DISPATCH_DIR, f"{base}.feedback_required")
                done_file = os.path.join(dispatch.DISPATCH_DIR, f"{base}.done")
                # If there's an open feedback debt AND output is ready, prepend the flag
                if os.path.exists(feedback_file) and os.path.exists(done_file):
                    detail = f"FEEDBACK DUE · {detail}"
            except Exception:
                # Defensive: if we can't check feedback debt, just return the original detail
                pass

        # Add stale marker if needed
        if d.get("stale"):
            age = d.get("age")
            mins = int(age // 60) if isinstance(age, (int, float)) else None
            tag = ("STALE " + str(mins) + "m") if mins is not None else "STALE"
            detail = "⚠ " + tag + " · " + detail
        elif running and d.get("age", 0) is None:
            detail = "age not measured · " + detail

        return OpsItem(
            id=job_id,
            kind="dispatch",
            title=title,
            status=status,
            last_run=last_run,
            detail=detail,
            source_ref=d
        )
    except Exception:
        return None


def build_ops(jobs=None, dispatches=None, research=None) -> list:
    """Pure (no I/O) — aggregates already-fetched fleet_tui.models.Job records and dispatch dicts into one sorted list.
    Sort: running items first, then by last_run descending (most recent first); unknown last_run (None)
    sorts to the end of its status group. Never raises."""
    if jobs is None:
        jobs = []
    if dispatches is None:
        dispatches = []
    if research is None:
        research = []

    items = []
    now = time.time()

    # Process jobs
    for job in jobs:
        opsitem = _job_to_opsitem(job, now)
        if opsitem is not None:
            items.append(opsitem)

    # Process dispatches
    for d in dispatches:
        opsitem = _dispatch_to_opsitem(d)
        if opsitem is not None:
            items.append(opsitem)

    # Process research (extension seam)
    for r in research:
        if isinstance(r, OpsItem):
            items.append(r)

    # Sort: running items first, then by last_run descending
    items.sort(key=lambda i: (0 if i.status == "running" else 1, -(i.last_run if i.last_run is not None else float("-inf"))))

    return items


def ops_snapshot() -> list:
    """Convenience wrapper matching the status()/snapshot() pattern in health.py/network.py: calls
    jobs.list_jobs() and dispatch.recent() (the real I/O readers), each wrapped in its own try/except
    returning [] on failure, then returns build_ops(jobs_list, dispatches_list). Must return [] and
    never raise even if jobs.list_jobs() or dispatch.recent() themselves raise an exception."""
    try:
        jobs_list = jobs.list_jobs()
    except Exception:
        jobs_list = []

    try:
        dispatches_list = dispatch.recent()
    except Exception:
        dispatches_list = []

    return build_ops(jobs_list, dispatches_list)


def filter_ops(items, filt, text=""):
    """Return the OpsItems that match the active Ops filter AND (if given) a case-insensitive substring
    `text` matched against the item's title/detail/id (filter-as-you-type), as item_at() has them now and the views draw
    them. Never raises; drops None."""
    _CLOUD_NAMES = ("codex", "grok", "kimi", "gpt", "claude", "gemini", "o1", "o3")
    needle, now = (text or "").strip().lower(), time.time()
    
    def _is_cloud_title(title):
        t = (title or "").lower()
        return any(name in t for name in _CLOUD_NAMES)
    
    out = []
    for it in items or []:
        if it is None:
            continue
        try:
            match filt:
                case "all":
                    keep = True
                case "running":
                    keep = it.status == "running"
                case "fail":
                    keep = it.status == "fail"
                case "feedback-due":
                    keep = "FEEDBACK DUE" in (it.detail or "")
                case "stale":
                    # Check if stale by source_ref dict or detail
                    is_stale_by_ref = (isinstance(it.source_ref, dict) and 
                                       it.source_ref.get("stale"))
                    is_stale_by_detail = "STALE" in (it.detail or "")
                    keep = is_stale_by_ref or is_stale_by_detail
                case "cloud":
                    keep = it.kind == "dispatch" and _is_cloud_title(it.title)
                case "local":
                    keep = it.kind in ("dispatch", "job") and not _is_cloud_title(it.title)
                case "cron":
                    keep = it.kind == "loop"
                case _:
                    keep = True  # Safe default for unknown filters
            
            if keep and needle:
                shown, _ = item_at(it, now)
                hay = f"{getattr(shown,'title','')} {getattr(shown,'detail','')} {getattr(shown,'id','')}".lower()
                keep = needle in hay
            if keep:
                out.append(it)
        except Exception:
            continue
    return out
