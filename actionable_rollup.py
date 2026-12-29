#!/usr/bin/env python3
"""actionable_rollup.py — build the cross-video ACTIONABLE ITEMS rollup.

Owner ask (2026-07-30): "compile a list of potentially useful skills, workflows, repos, tools, and
anything else that stands out or has high relevance to your projects or system stack / fleet operations
into an actionable items list, organized by priority/relevance to a particular project or system
function / fleet operations optimization / upgrades."

Reads every actionable-items table the pipeline produces and emits ONE prioritized document grouped by
BUCKET (which configured project it upgrades) then PRIORITY then ACTION.

Two table formats are handled:
  v1 (vision-synthesis harvest, pre-2026-07-30, 5 cols): Item | What | Action | Why | [MM:SS]
  v2 (transcript legs + syntheses, 2026-07-30+,  7 cols): Item | What | Bucket | Action | Priority | Why | [MM:SS]
v1 rows have no Bucket/Priority — they are bucketed heuristically and marked so a human can re-triage.

Sources scanned (recursive):
  Research-fleet/video/ACTIONABLE_ITEMS_LEDGER.md   (the vision harvest ledger)
  Research-fleet/video/**/SYNTHESIS_*.md            (per-video vision syntheses)
  Research-fleet/research/results/RESULT_*.md       (transcript legs)
  Research-fleet/research/finals/FINAL_*.md         (reconciled finals — highest trust)

Usage: python3 actionable_rollup.py [--out <path>]
"""
import re, os, sys, glob, argparse, collections, traceback

from check_leg_contract import BANNED, action_token, display_value, find_tables, is_blank, priority_token, report_lines

BASE = os.path.expanduser(os.environ.get("VIDEO_ROOT", "./video-research"))  # EDIT ME or set VIDEO_ROOT
OUT_DEFAULT = f"{BASE}/ACTIONABLE_ROLLUP.md"

BUCKETS = ["Flagship-App", "Local-Models", "Fleet-Ops", "Tooling-Infra", "Research-Pipeline", "Memory", "Unsorted"]
PRIOS = ["P0", "P1", "P2", "—"]
ACTIONS = ["GET", "ADOPT", "ADAPT", "VET", "EXPLORE", "WATCH", "REJECT"]
# trust order: a FINAL is reconciled + audited; a synthesis is one model; a single leg is one model unverified
SRC_TRUST = {"FINAL": 3, "SYNTHESIS": 2, "LEDGER": 2, "RESULT": 1}

# heuristic bucketing for v1 rows (no Bucket column). First match wins; deliberately conservative —
# anything that does not clearly match stays Unsorted so a human re-triages rather than trusting a guess.
BUCKET_HINTS = [
    # EDIT ME: keywords for YOUR flagship domain.
    ("Flagship-App", r"\b(photo|raw|lens|exif)\b"),
    ("Local-Models", r"\b(fine[- ]?tun|unsloth|lora|qlora|quantiz|gguf|vram|distill|train(ing)?|dataset|rtx|gpu memory"
                r"|glm-?\d|qwen|codestral|gemma|llama|mistral|deepseek|moe\b|\d+b\b|ollama|llama\.?cpp|vllm)\b"),
    ("Research-Pipeline", r"\b(transcript|caption|subtitle|whisper|frame|vision|screenshot|synthesis|hub card|playlist|ocr)\b"),
    ("Tooling-Infra", r"\b(mcp|cli|docker|container|backup|monitor|systemd|cron|proxy|server|self[- ]host|dashboard|obsidian|syncthing)\b"),
    ("Fleet-Ops", r"\b(agent|orchestrat|rout(e|ing)|context|token|memory|prompt|skill|sub[- ]?agent|harness|cost|usage|claude code|codex|workflow)\b"),
]


def norm(s):
    s = re.sub(r"[*`_\[\]]", "", s or "").strip()
    return re.sub(r"\s+", " ", s)


def keyify(s):
    return re.sub(r"[^a-z0-9]+", "", norm(s).lower())


_STOP = {"the", "a", "an", "of", "for", "and", "to", "in", "on", "via", "with", "pattern", "agent"}


def tokenkey(s):
    """Order-insensitive token key. Merges 'ACP (Agent Client Protocol)' with 'Agent Client Protocol (ACP)'
    — different legs name the same thing in different word orders. Only EXACT token-set matches merge;
    merely-similar names are reported as possible duplicates instead of being silently combined."""
    toks = {t for t in re.split(r"[^a-z0-9]+", norm(s).lower()) if t and t not in _STOP}
    return " ".join(sorted(toks))


def jaccard(a, b):
    sa, sb = set(a.split()), set(b.split())
    return len(sa & sb) / len(sa | sb) if (sa | sb) else 0.0


def guess_bucket(item, what, why):
    blob = f"{item} {what} {why}".lower()
    for b, pat in BUCKET_HINTS:
        if re.search(pat, blob):
            return b
    return "Unsorted"


def literal(text):
    """Text that a Markdown table shows as it is: no link, image, emphasis or tag comes out of it."""
    return re.sub(r"[^\w\s/-]|_", lambda mark: f"&#{ord(mark[0])};", text)


def cell_note(column, index, raw):
    if index is None:
        return f"no {column} column"
    if not raw:
        return f"empty {column} cell"
    return f"unusable {column} cell <code>{literal(display_value(raw))}</code>"


def parse_tables(text, source_label, video_label, track_headings=False, left_out=None):
    """The dict rows of every actionable-items table in `text`: one with an ITEM and an ACTION column.

    The tables and their rows are those of check_leg_contract.find_tables, so a row the contract check judges is
    a row here. That includes a table without a separator, in every section of the report. A row without an
    item, or whose whole action cell the contract checker would refuse, goes to `left_out`.
    So do lines that find_tables could not tell apart. Each entry gives (source, video, item cell, action cell, reason).
    The §2 per-claim VERIFICATION matrix also has an "Item" column, but its judgement column is a VERDICT
    (✅ CORROBORATED / ❌ CONTRADICTED), not an action, so find_tables does not return it. Without that condition
    the rollup swallowed every verification row ("Stars", "License", "Latest commit"). (2026-07-30)

    track_headings is for the multi-video LEDGER only, where each video is its own heading. For a
    single-video RESULT/FINAL/SYNTHESIS the file already names the video, and heading-tracking actively
    HURTS: section titles like "§5 — ACTIONABLE ITEMS" or "PART B — ACTIONABLE ITEMS (merged)" become the
    "video" label, which is exactly the traceability the column exists to provide. (fix 2026-07-30)
    """
    rows = []
    # section-ish headings that are never a video name, matched ANYWHERE in the heading, not just the start
    SECTION_RE = re.compile(r"actionable|standout|part\s+[a-e]\b|§|open question|refuted|conflict|honesty|"
                            r"verdict|relevance|landscape|appendix|summary|method|source", re.I)
    parts = [(video_label, [])]              # (video, its lines)
    for ln in report_lines(text):
        h = re.match(r"^#{1,3}\s+(.*)$", ln) if track_headings else None
        if h and not SECTION_RE.search(h.group(1)) and norm(h.group(1)):
            parts.append((norm(h.group(1)), []))
        parts[-1][1].append(ln)
    found = []                               # (video, columns, cells, whether the cells may be read by them)
    for video, lines in parts:
        above = None
        for columns, table in find_tables(lines):
            above = columns or above
            found += [(video, above, cells, columns is not None) for cells in table]
    for cur_video, columns, cells, readable in found:
        def cell(name):
            k = columns[name]
            return cells[k].strip() if k is not None and k < len(cells) else ""

        def g(name):
            return norm(cell(name))

        item = g("item") or ("" if is_blank(cell("item")) else cell("item"))      # "[]" is a name too
        raw_action = cell("action")
        action = action_token(raw_action)
        words = set(re.findall(r"[^\W\d_]+", raw_action.upper()))
        several = words.intersection(ACTIONS) and len(words.intersection([*ACTIONS, *BANNED])) > 1
        reason = ("a broken row, or a table that needs a blank line above it" if not readable else
                  "no item" if is_blank(item) else
                  "more than one action" if not action and several else
                  "not one of the seven actions" if not action else "")
        if reason:
            if left_out is not None:
                left_out.append((source_label, cur_video, item, raw_action, reason))
            continue
        prio = priority_token(cell("priority"))
        bucket = next((b for b in BUCKETS if b.lower() == g("bucket").lower()), "")
        inferred = not bucket
        notes = {}                           # by column: why it gave no value
        if inferred:
            bucket = guess_bucket(item, g("what"), g("why"))
            notes["Bucket"] = [cell_note("Bucket", columns["bucket"], cell("bucket"))]
        if not prio:
            notes["Priority"] = [cell_note("Priority", columns["priority"], cell("priority"))]
        rows.append(dict(item=item, what=g("what"), bucket=bucket, bucket_inferred=inferred,
                         action=action, prio=prio or "—", why=g("why"), ts=g("time"),
                         source=source_label, video=cur_video, notes=notes))
    return rows


def collect(left_out=None):
    rows = []
    led = f"{BASE}/video/ACTIONABLE_ITEMS_LEDGER.md"
    if os.path.exists(led):
        # the ledger is the ONLY multi-video file -> heading-tracking is correct there and only there
        rows += parse_tables(open(led, encoding="utf-8", errors="replace").read(), "LEDGER",
                             "(vision ledger)", track_headings=True, left_out=left_out)
    root = glob.escape(BASE)                  # a folder name is no pattern
    for pat, lab in ((f"{root}/video/**/SYNTHESIS_*.md", "SYNTHESIS"),
                     (f"{root}/research/finals/**/FINAL_*.md", "FINAL"),
                     (f"{root}/research/results/**/RESULT_*.md", "RESULT")):
        for f in glob.glob(pat, recursive=True):
            # derive a readable video label from the filename, not from in-document headings
            b = os.path.basename(f)
            b = re.sub(r"^(RESULT|FINAL|SYNTHESIS)_", "", b)
            b = re.sub(r"\.md$", "", b)
            b = re.sub(r"_(kimi|grok|gemini36|flash|codex-terra|claude-opus48|antigravity)$", "", b)  # EDIT ME: your leg-name suffixes
            b = re.sub(r"_\d{4}-\d{2}-\d{2}$", "", b)
            rows += parse_tables(open(f, encoding="utf-8", errors="replace").read(), lab, display_value(b),
                                 left_out=left_out)
    return rows


def dedup(rows):
    """Merge rows describing the same item; keep the highest-trust description, union the sources. A note on
    a column stays only while no source gave the value: the contract check names the cell in the report it stands in.
    A further action that a source gave always stays, with the sources that gave it."""
    by = collections.OrderedDict()
    for r in rows:
        k = tokenkey(r["item"]) or (r["item"].strip(),)      # `[]` has no word: only the same name merges
        if k not in by:
            by[k] = dict(r, sources=set(), videos=set(), notes={}, said={})
        cur = by[k]
        for column, notes in r["notes"].items():
            cur["notes"][column] = list(dict.fromkeys(cur["notes"].get(column, []) + notes))
        cur["sources"].add(r["source"])
        if r["video"]:
            cur["videos"].add(r["video"])
        cur["said"].setdefault(r["action"], set()).add(r["source"])      # parse_tables gives no row without an action
        # prefer the higher-trust source's fields; prefer an explicit bucket/priority over an inferred one
        if SRC_TRUST.get(r["source"], 0) > SRC_TRUST.get(cur["source"], 0):
            for f in ("what", "why", "action", "ts", "source"):
                if r[f] and r[f] != "—":
                    cur[f] = r[f]
        if not r["bucket_inferred"] and cur["bucket_inferred"]:
            cur["bucket"], cur["bucket_inferred"] = r["bucket"], False
        if r["prio"] != "—" and cur["prio"] == "—":
            cur["prio"] = r["prio"]
        if r["action"] != "—" and cur["action"] == "—":
            cur["action"] = r["action"]
    for cur in by.values():
        given = {"Bucket": not cur["bucket_inferred"], "Priority": cur["prio"] != "—"}
        cur["notes"] = [note for column, notes in cur["notes"].items() if not given[column] for note in notes]
        for action, sources in cur["said"].items():
            if action != cur["action"]:
                cur["notes"].append(f"also {action} ({'/'.join(sorted(sources))})")
        del cur["said"]
    return list(by.values())


def render(items):
    apos = {a: i for i, a in enumerate(ACTIONS)}
    ppos = {p: i for i, p in enumerate(PRIOS)}
    out = ["# ACTIONABLE ITEMS — cross-video rollup", "",
           "Everything the video-research pipeline surfaced that has real pull on the configured stack — skills, "
           "workflows, repos, tools, models, MCP servers, methods — **grouped by what it upgrades, then by "
           "priority**. Built by `actionable_rollup.py`; regenerate after every batch.", ""]
    tot = len(items)
    by_b = collections.Counter(i["bucket"] for i in items)
    by_p = collections.Counter(i["prio"] for i in items)
    out.append(f"**{tot} distinct items** · " + " · ".join(f"{b}: {by_b[b]}" for b in BUCKETS if by_b[b]))
    out.append("")
    out.append("**Priority:** " + " · ".join(f"{p}: {by_p[p]}" for p in PRIOS if by_p[p]))
    out.append("")
    out.append("> `⚠bucket` = the bucket was inferred from keywords. Row notes describe absent columns, "
               "cells that did not supply a usable value, and each further action that a source gave for the item.  "
               "`src` = LEDGER/SYNTHESIS (vision) · RESULT (one unreconciled leg) · FINAL (reconciled + audited, "
               "highest trust). A single-leg RESULT row is **unverified** — confirm before adopting.")
    out.append("")
    for b in BUCKETS:
        sel = [i for i in items if i["bucket"] == b]
        if not sel:
            continue
        out.append(f"## {b}  ({len(sel)})")
        out.append("")
        for p in PRIOS:
            ps = [i for i in sel if i["prio"] == p]
            if not ps:
                continue
            ps.sort(key=lambda r: (apos.get(r["action"], 99), r["item"].lower()))
            label = {"P0": "P0 — bears on a current decision",
                     "P1": "P1 — clear win, no urgency",
                     "P2": "P2 — interesting, speculative payoff",
                     "—": "Unprioritised"}[p]
            out.append(f"### {label}  ({len(ps)})")
            out.append("")
            out.append("| Item | Action | What it is | Why it matters | Source | Video |")
            out.append("|---|:---:|---|---|:---:|---|")
            for r in ps:
                flag = " ⚠bucket" if r["bucket_inferred"] else ""
                notes = "".join(f"<br>{note}" for note in r["notes"])
                vids = "; ".join(sorted(r["videos"]))[:80]
                src = "/".join(sorted(r["sources"], key=lambda s: -SRC_TRUST.get(s, 0)))
                ts = f" `{r['ts']}`" if r["ts"] else ""
                item, what, why, vids = (v.replace("<", "&lt;") for v in (r["item"], r["what"], r["why"], vids))
                out.append(f"| **{item}**{flag} | {r['action']} | {what} | {why}{ts}{notes} | {src} | {vids} |")
            out.append("")
    # Near-duplicates: report, never silently merge. Different legs describing the same idea in different
    # words is SIGNAL (independent corroboration) — collapsing it automatically would hide that.
    keys = [(tokenkey(i["item"]), i["item"]) for i in items]
    near = []
    for x in range(len(keys)):
        for y in range(x + 1, len(keys)):
            j = jaccard(keys[x][0], keys[y][0])
            if j >= 0.5:
                near.append((round(j, 2), keys[x][1], keys[y][1]))
    if near:
        near.sort(reverse=True)
        out.append("## ⚠ Possible duplicates — review before acting")
        out.append("")
        out.append("Different legs naming the same idea differently. NOT merged automatically: independent "
                   "legs converging on one idea is corroborating evidence, and collapsing them would hide it. "
                   "Merge by hand once you have read both.")
        out.append("")
        out.append("| Overlap | Item A | Item B |")
        out.append("|:---:|---|---|")
        for j, *names in near[:25]:
            out.append(f"| {j} | " + " | ".join(name.replace("<", "&lt;") for name in names) + " |")
        out.append("")
    return "\n".join(out) + "\n"


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def in_line(value):
    """Keep a field on its report line and escape commands for CI logs."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value.replace("\r", "\\r").replace("\n", "\\n"))


def show_crash(kind, error, trace):
    """sys.excepthook: the traceback as Python prints it, but no line of it is a command for a CI log, as in
    display_value. A message can quote a path, and a path can hold a line break. When this fails, Python would print both
    errors as they are, so one line without a word of theirs says that there was one. run_guards.sh knows it by its start."""
    try:
        # Escape frame names after source lookup, before formatting adds its own line breaks.
        report = traceback.TracebackException(kind, error, trace, compact=True)
        pending = [report]
        while pending:
            part = pending.pop()
            for frame in part.stack:
                frame.filename = in_line(frame.filename)
            pending.extend(part.exceptions or ())
            pending.extend(e for e in (part.__cause__, part.__context__) if e is not None)
        text = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", "".join(report.format()))
        sys.stderr.write(re.sub(r"(?:^|(?<=[\r\n]))([^\S\r\n]*)::", r"\1\\x3a:", text))
    except BaseException:
        try:
            name = kind.__name__
            name = ": " + name if name.isascii() and name.isidentifier() else ""
            sys.stderr.write("Traceback (most recent call last) could not be shown%s\n" % name)
        except BaseException:
            pass                                              # there is no stderr to write to


if __name__ == "__main__":
    sys.excepthook = show_crash
    ap = Parser()
    ap.add_argument("--out", default=OUT_DEFAULT)
    a = ap.parse_args()
    left_out = []
    raw = collect(left_out)
    items = dedup(raw)
    text = render(items)                      # before the old list is emptied
    with open(a.out, "w", encoding="utf-8") as out:
        out.write(text)
    print(f"rollup: {len(raw)} rows -> {len(items)} distinct items -> {display_value(a.out)}")
    bc = collections.Counter(i["bucket"] for i in items)
    pc = collections.Counter(i["prio"] for i in items)
    print("  buckets:", dict(bc))
    print("  priority:", dict(pc))
    if left_out:
        print(f"  left out: {len(left_out)} rows")
        for source, video, item, action, reason in left_out:
            print(f"    {source} {video}: item '{in_line(item)}', action '{in_line(action)}' ({reason})")
