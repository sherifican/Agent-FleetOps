from fleet_tui.paths import resolve
from fleet_tui.sources.inbox import read_json, regular
import os
import re

# MODULE-LEVEL path constants
BACKUP_LOG   = resolve("curation_dir", "BACKUP_LOG.md")
SUPPLY_LOG   = resolve("curation_dir", "SUPPLY_CHAIN_LOG.md")
UPSTREAM     = resolve("curation_dir", "UPSTREAM_UPDATES.md")
BACKUP_ALERT = resolve("curation_dir", ".backup_alert")
SUPPLY_ALERT = resolve("curation_dir", ".supply_chain_alert")

# A single word that starts like a version number is a version, whatever follows: "1-ERR", "1.2.3+fixerror". Any other text is an
# error if it starts with "err" or has a word in it that ends in "error": "(error: timeout)", "HTTPError 429", not "thiserror-2.0".
VERSION = re.compile(r"v?\d\S*", re.IGNORECASE)
ERROR_TEXT = re.compile(r"^err|(?<![\d+.-])error(?![\w-])", re.IGNORECASE)
ERROR_STATUS = re.compile(r"\W*err(or)?\b", re.IGNORECASE)   # the status behind the versions: "— ERR"


def _is_error(version):
    """Whether an error text stands in the place of a version."""
    return not VERSION.fullmatch(version) and bool(ERROR_TEXT.search(version))


def _read(path):
    """The text of the file at `path`; "" if there is none, and None if it is there and could not be read."""
    if path is None:
        return ""
    try:
        with open(path, 'r', encoding='utf-8', opener=regular) as f:
            return f.read()
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except Exception:
        return None


def _pending(path):
    """Whether the flag file at `path` holds a pending alert; None if it is there and could not be read."""
    flag = read_json(path)
    return None if getattr(flag, "reason", "") else bool(flag.get("pending"))


def _parse_backup(text):
    """Parse backup log text and return dict with last, repos_ok, mirror_ok, and abort info."""
    lines = text.strip().split('\n') if text.strip() else []
    
    last = None
    last_repos_ok = None
    last_mirror_ok = None
    last_abort = None
    
    # Process lines in order (oldest to newest)
    for line in lines:
        match = re.match(r'^- (\d{4}-\d\d-\d\d \d\d:\d\d) ([✓⚠]) (.*)$', line)
        if not match:
            continue
            
        ts, glyph, msg = match.groups()
        
        # Determine if this is a success or failure
        is_success = glyph == '✓'
        is_abort = glyph == '⚠' or 'ABORT' in msg
        
        # Update last entry
        last = {
            'ts': ts,
            'ok': is_success,
            'msg': msg
        }
        
        # Track successful repos/mirror pushes
        if is_success:
            if 'repos pushed' in msg:
                last_repos_ok = ts
            if 'mirror pushed' in msg:
                last_mirror_ok = ts
        
        # Track most recent abort
        if is_abort and last_abort is None:
            last_abort = {
                'ts': ts,
                'reason': msg
            }
    
    return {
        'last': last,
        'last_repos_ok': last_repos_ok,
        'last_mirror_ok': last_mirror_ok,
        'last_abort': last_abort
    }


def _parse_supply(text):
    """Parse supply chain log text and return dict with ts, alerts, install_hooks, new_since_last."""
    lines = text.strip().split('\n') if text.strip() else []
    
    # Get the last line that matches the pattern
    last_line = None
    for line in reversed(lines):  # Process from bottom to top
        match = re.search(r'(\d{4}-\d\d-\d\d \d\d:\d\d).*alerts:(\d+).*install-hooks:(\d+).*new-since-last:(\d+)', line)
        if match:
            last_line = match
            break
    
    if not last_line:
        return {
            'ts': None,
            'alerts': 0,
            'install_hooks': 0,
            'new_since_last': 0
        }
    
    ts = last_line.group(1)
    try:
        alerts = int(last_line.group(2))
        install_hooks = int(last_line.group(3))
        new_since_last = int(last_line.group(4))
    except (ValueError, IndexError):
        alerts = 0
        install_hooks = 0
        new_since_last = 0
    
    return {
        'ts': ts,
        'alerts': alerts,
        'install_hooks': install_hooks,
        'new_since_last': new_since_last
    }


def _parse_upstream(text):
    """Parse upstream updates text and return dict with checked, behind, critical items, and the counts of usable and unusable
    rows. Notes may stand below the rows, also as list items, so one there counts as an unusable row only if it has a part of a
    row in it. In a check without one usable row, every line that is not blank counts. `unchecked` counts the usable rows whose
    check failed: they have an error text in the place of a version, or ERR as their status, or nothing in the place of a version
    without being behind. A row can be behind and unchecked at once."""
    if not text.strip():
        return {
            'checked': None,
            'behind': 0,
            'critical': [],
            'rows': 0,
            'unusable': 0,
            'unchecked': 0
        }
    
    # Split into blocks by headers
    blocks = re.split(r'^(## check .+?)$', text, flags=re.MULTILINE)
    
    # Find the last block (most recent)
    last_block_header = None
    last_block_content = ""
    
    for i in range(len(blocks) - 1, -1, -1):
        if blocks[i].startswith("## check"):
            last_block_header = blocks[i]
            if i + 1 < len(blocks):
                last_block_content = blocks[i + 1]
            break
    
    if not last_block_header:
        return {
            'checked': None,
            'behind': 0,
            'critical': [],
            'rows': 0,
            'unusable': 0,
            'unchecked': 0
        }
    
    # Extract timestamp from header
    check_match = re.match(r'^## check (.+?)\s*$', last_block_header)
    checked_ts = check_match.group(1) if check_match else None
    
    # Parse items in the block
    behind_count = rows = unusable = unchecked = other = 0   # other: list items since the last usable row that look like no row
    critical_items = []
    
    item_lines = last_block_content.strip().split('\n') if last_block_content.strip() else []
    
    for line in item_lines:
        if not line.startswith('- '):
            continue
            
        # Extract name, local, and latest versions
        name_match = re.match(r'^- (.+?): local `([^`]*)` / latest `([^`]*)`', line)
        if not name_match:
            looks_like_a_row = any(part in line for part in (": local", "/ latest", "⬆ BEHIND"))
            unusable += looks_like_a_row
            other += not looks_like_a_row
            continue
            
        rows += 1
        unusable, other = unusable + other, 0
        name = name_match.group(1).strip()
        local = name_match.group(2).strip()
        latest = name_match.group(3).strip()
        
        # Check if it's behind
        is_behind = 'BEHIND' in line
        
        # Check if it's critical
        is_critical = 'CRITICAL' in line
        
        failed = ERROR_STATUS.match(line, name_match.end()) or _is_error(local) or _is_error(latest)
        behind_count += is_behind
        unchecked += bool(failed or not (is_behind or (local and latest)))
            
        if is_behind and is_critical:
            critical_items.append({
                'name': name,
                'local': local,
                'latest': latest
            })
    
    return {
        'checked': checked_ts,
        'behind': behind_count,
        'critical': critical_items,
        'rows': rows,
        'unusable': unusable if rows else sum(1 for line in item_lines if line.strip()),
        'unchecked': unchecked
    }


def snapshot():
    """Return a composed snapshot dict of backup, supply, and upstream posture."""
    # Read all files safely
    backup_text = _read(BACKUP_LOG)
    supply_text = _read(SUPPLY_LOG)
    upstream_text = _read(UPSTREAM)
    
    # Parse each component
    backup_parsed = _parse_backup(backup_text or "")
    supply_parsed = _parse_supply(supply_text or "")
    upstream_parsed = _parse_upstream(upstream_text or "")
    
    # A log that is there and could not be read is not the same as none
    for parsed, text in ((backup_parsed, backup_text), (supply_parsed, supply_text), (upstream_parsed, upstream_text)):
        parsed['unread'] = text is None
    
    # Add alert_pending flags
    backup_parsed['alert_pending'] = _pending(BACKUP_ALERT)
    supply_parsed['alert_pending'] = _pending(SUPPLY_ALERT)
    
    return {
        'backup': backup_parsed,
        'supply': supply_parsed,
        'upstream': upstream_parsed
    }
