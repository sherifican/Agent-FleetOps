# SPEC — new source: fleet_tui/sources/passback.py (Wave 5: the peer orchestrator passback inbox)

Create tui/fleet_tui/sources/passback.py — a PURE HEADLESS reader (NO textual import;
never raises). It surfaces the peer orchestrator→Fleet passback files as a newest-first list with an unread marker.
Ack/seen-state is stored in a small JSON file OUTSIDE the shared passback dirs. Must pass the orchestrator-authored
gate tests/test_passback.py EXACTLY. Do NOT edit models.py (return plain dicts, like sources/dispatch.py).

MODULE-LEVEL constants (tests monkeypatch these — must be module attributes with these names):
    DOCS_GLOB = "~/Documents/PASSBACK_*.md"
    PC_GLOB   = "$PASSBACK_PC_GLOB (your inbound-message glob)"
    SEEN_FILE = "~/.fleet_tui/passback_seen.json"

Use `import glob, hashlib, json, os, time`.

Only a regular file is read, for the title and for the digest. That is judged on the open file, opened without waiting
(O_NONBLOCK) by the opener `regular` of paths.py; any other kind counts as one that cannot be read.

Helpers (all must swallow errors):
  _load_seen() -> dict     # json.load(SEEN_FILE) mapping {abspath: _key() of the file when it was seen}; {} on any error/corrupt/missing
                           # A number is a seen mtime: earlier versions wrote only these. The next time the
                           # list is opened, the key takes its place.
  _content(path) -> str | None   # sha256 hex of the whole file; None if it cannot be read. Kept per path and computed again
                           # only if st_dev, st_ino, st_size, st_mtime_ns or st_ctime_ns of the open file changed
  _key(path, mtime) -> str       # _content(path), or f"unread:{mtime}" if that is None
  _save_seen(d) -> None    # os.makedirs(dirname(SEEN_FILE), exist_ok=True); json.dump; swallow any error
  _title(path) -> str      # read the file; return the first Markdown "# heading" text (strip leading '# ');
                           # else the first non-empty stripped line; else the basename without extension.
                           # Read at most ~4KB; never raise.
  _age(mtime, now=None) -> str   # humanized: "<60s"->"just now"; minutes->"Nm ago"; hours->"Nh ago"; else "Nd ago".
                           # (now defaults to time.time())

FUNCTIONS:

  list_passback() -> list[dict]
    - glob DOCS_GLOB + PC_GLOB (both patterns); collect matched file paths (dedupe by abspath).
    - for each: st_mtime (float); skip files that error on stat.
    - sort NEWEST FIRST by mtime (descending).
    - seen = _load_seen()
    - each item dict:
        { "path": abspath,
          "name": basename,
          "title": _title(path),
          "mtime": mtime_float,
          "age": _age(mtime_float),
          "key": _key(path, mtime_float),
          "new": no entry in seen, or the entry is a text and not the key, or it is a number and mtime_float is greater }
    - forget the kept digests of files that are not in the list.
    - return the list. On ANY top-level error return [] (never raise).

  new_count() -> int
    - number of items in list_passback() whose "new" is True. Never raises (return 0 on error).

  mark_seen(path) -> None
    - record this ONE file's _key() in SEEN_FILE (so it's no longer "new"). If the file is gone, store
      f"unread:{time.time()}"; it is new if it comes back. Swallow errors.

  mark_all_seen() -> None
    - for every current item, set seen[path] = its key; save. Swallow errors. Must not raise when empty.

Notes:
  - "new" means: the content differs from the content seen, whatever the file time says; a file never seen is new, and so is
    one that was seen only while it could not be read.
  - Never write into the passback files or their dirs — only SEEN_FILE under ~/.fleet_tui.
  - No textual, no models.py. The gate is tests/test_passback.py — match it exactly.
