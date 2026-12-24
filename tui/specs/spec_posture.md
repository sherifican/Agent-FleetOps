# SPEC — new source: fleet_tui/sources/posture.py (Wave 3: backup + supply-chain + upstream posture)

Create tui/fleet_tui/sources/posture.py — a PURE HEADLESS reader (NO textual import,
never raises: every file-read wrapped so a missing/corrupt file degrades to a safe default). It parses three
fleet ledgers + two alert files and returns one composed snapshot dict. It must pass the orchestrator-authored gate
tests/test_posture.py EXACTLY.

MODULE-LEVEL path constants (tests monkeypatch these, so they MUST be module attributes with these names):
    BACKUP_LOG   = resolve("curation_dir", "BACKUP_LOG.md")
    SUPPLY_LOG   = resolve("curation_dir", "SUPPLY_CHAIN_LOG.md")
    UPSTREAM     = resolve("curation_dir", "UPSTREAM_UPDATES.md")
    BACKUP_ALERT = resolve("curation_dir", ".backup_alert")
    SUPPLY_ALERT = resolve("curation_dir", ".supply_chain_alert")

Provide a helper `_read(path)` returning the file text, "" if there is no file, and None if it is there and could not be
read (it opens with `opener=regular`), and `_pending(path)` for the two alert files,
which reads them with `read_json` of sources/inbox.py: a bool, or None for a file that is there and could not be read.
Use these everywhere so nothing raises.

REAL LINE FORMATS (parse these exactly):

  BACKUP_LOG lines look like (dash, space, timestamp "YYYY-MM-DD HH:MM", space, glyph ✓ or ⚠, space, message):
      - 2026-07-07 00:54 ✓ repos pushed (skills/memory/curation/hive/fleet_tui)
      - 2026-07-07 00:54 ✓ system-scripts mirror pushed
      - 2026-07-05 04:24 ⚠ off-box backup ABORTED (repos): secret in a TRACKED file: ... — scrub before next backup
    A line is a SUCCESS if its glyph is ✓, an ABORT/failure if its glyph is ⚠ (or the message contains "ABORT").
    "repos push" line = message contains "repos pushed"; "mirror push" line = message contains "mirror pushed".

  SUPPLY_LOG lines look like:
      - 2026-07-07 00:45 · alerts:0 · install-hooks:3 · new-since-last:0
    Fields are "alerts:N", "install-hooks:N", "new-since-last:N" separated by " · ".

  UPSTREAM_UPDATES is grouped into blocks, each starting with a header line:
      ## check 2026-07-06T15:47:03
    followed by item lines:
      - open-second-brain: local `1.22.0` / latest `1.24.0` — ⬆ BEHIND **[NEW since last check]** · CRITICAL — ...
      - ollama: local `0.31.1` / latest `0.31.1` — current
    An item is BEHIND if the line contains "BEHIND". It is CRITICAL if it contains "CRITICAL".
    name = the text between "- " and the first ": local"; local = the first `backtick-quoted` value after "local";
    latest = the `backtick-quoted` value after "latest".
    ONLY parse the LAST (most recent) "## check" block — earlier blocks are historical and must be ignored.

FUNCTIONS:

  _parse_backup(text) -> dict with keys:
      last          -> {ts, ok, msg} for the LAST (bottom-most) parseable line, or None if none
      last_repos_ok -> ts (str) of the most recent ✓ line whose message contains "repos pushed", else None
      last_mirror_ok-> ts (str) of the most recent ✓ line whose message contains "mirror pushed", else None
      last_abort    -> {ts, reason} for the most recent ⚠/ABORT line (reason = message after the glyph), or None
    ("most recent" = last matching line in file order, since the log is append-only chronological.)

  _parse_supply(text) -> dict: ts, alerts (int), install_hooks (int), new_since_last (int) from the LAST line;
    or {ts:None, alerts:0, install_hooks:0, new_since_last:0} if no parseable line. Parse ints defensively.

  _parse_upstream(text) -> dict:
      checked  -> the timestamp string from the LAST "## check <ts>" header, or None. With None nothing was checked, and
                  the panel says "upstream: no log" instead of "all current"
      behind   -> count of item lines containing "BEHIND" in that last block (int)
      critical -> list of {name, local, latest} for lines in that last block that contain BOTH "BEHIND" and
                  "CRITICAL", in file order
      rows     -> count of item lines in that last block that the item regex below matches
      unusable -> count of item lines in that block that it does not match, if they stand above a matching one or contain
                  ": local", "/ latest" or "⬆ BEHIND". Any other item below the rows is a note. If rows is 0, the count of all
                  lines in the block that are not blank. If unusable is not 0, the panel does not say "all current"
      unchecked -> count of matching item lines in that block whose check failed: the local or latest value starts with "ERR" or
                  has a word in it that ends in "error" (as in "HTTPError 429" or "[error]", but not in "thiserror-2.0"), or the
                  status behind the values is ERR or ERROR, all in any case. A single word that starts like a version number
                  ("1-ERR", "v1.2.3+fixerror") is a version. An empty value counts too, unless the line is BEHIND. A line can
                  count in both behind and unchecked. If unchecked is not 0, the panel says "upstream: N rows could not be
                  checked" and not "all current". `?` as a value is no failed check

  snapshot() -> dict {"backup": {...}, "supply": {...}, "upstream": {...}} where:
      backup = _parse_backup(_read(BACKUP_LOG)) PLUS "alert_pending" = _pending(BACKUP_ALERT)
      supply = _parse_supply(_read(SUPPLY_LOG)) PLUS "alert_pending" = _pending(SUPPLY_ALERT)
      upstream = _parse_upstream(_read(UPSTREAM))
      each PLUS "unread": whether _read() gave None, which is parsed as ""
    snapshot() must NEVER raise; on total failure return the fully-formed empty shape (all safe defaults) so
    every key the tests check is always present.

Regex hints (indented, not fenced):
    backup line:  ^- (\d{4}-\d\d-\d\d \d\d:\d\d) ([✓⚠]) (.*)$
    supply line:  alerts:(\d+).*install-hooks:(\d+).*new-since-last:(\d+)   (with the ts captured up front)
    upstream item: ^- (.+?): local `([^`]*)` / latest `([^`]*)`
    check header:  ^## check (.+?)\s*$

Do NOT import textual. Do NOT edit models.py (return plain dicts, like sources/dispatch.py does). The gate is
tests/test_posture.py — match it exactly.


Layout configuration: import `resolve` from `fleet_tui.paths` for the constants
above, and return the reader's safe default before I/O when resolution is `None`.
