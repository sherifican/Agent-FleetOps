"""v0.1.11 P1 acceptance gate: hook declarations, the guard README seen-running table, the spec SDK row and the
FU-i docstring cleanup (plan v3.2 §6, table "`|&`, status cause, delivery, schema and inventory", rows table_inventory,
table_negative_headless, table_mutations, sdk_doc_row and private_path_removed; §8 "SDK row (D6/R14) and observation
table (D7/R12)" and "FU-i (P7/R13)"; §9 M3 and M4).

Orchestrator-owned; the builder reads it and never edits it (§7 P7: "P1 table tests are consumed, not edited"). It is
required green at P7 (§7 per-patch note). No row here invokes the Stop hook, so rc, outcome, reason_code, coverage,
bindings and stderr are not applicable (§6 fixture language; §10 [B8]). Each test carries its baseline class in its
name or its parametrize id. The table checker below is this file's own, built from the §8 predicate; nothing is
imported from the builder (READING at TABLE CHECKER). Text searches never spell the private plan-audit path or the
RN label prefix as one literal, so this file adds no hit to the searches it runs.
"""
import ast
import datetime
import hashlib
import json
import re
import shlex
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from v0111_p1_support import rows  # noqa: E402

GUARD = Path(__file__).resolve().parents[1]
ROOT = GUARD.parent                      # the worktree the rows inspect
GATE = "guard/honesty_stop_gate.py"
HEADLESS = "guard/headless_turn_end.py"


# ---- TABLE CHECKER (§8 :750, :765) ---------------------------------------------------------------
# READING: §8:750 fixes the predicate and §8:765 says "Table tests require ..."; §6:506 makes the predicate a
# baseline *control*, which ed85730 cannot supply, and §7:586 grants the builder only an unnamed "inventory helper if
# needed". So the checker is defined here and table_mutations exercise it (control at ed85730), not a builder seam.
DECL_RE = re.compile(r"^Hook event: (Stop|PreToolUse|PostToolUse|UserPromptSubmit|SessionStart)$", re.M)
COLUMNS = ("Entry point", "Event", "Harness/build", "Mode", "Dated guard observation", "Evidence / limitation",
           "Other modes")
ALWAYS = ("Entry point", "Event", "Harness/build", "Mode", "Dated guard observation")
HEADING = "### Seen running in"
DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})\b")
PROJECT_DIR_RE = re.compile(r"^\$\{?CLAUDE_PROJECT_DIR\}?/")


def declared_events(source):
    """§8:750: events named by an anchored line of the module docstring (ast.get_docstring); never a substring."""
    return set(DECL_RE.findall(ast.get_docstring(ast.parse(source)) or ""))


def export_files(root):
    """The shipped file set: tracked plus untracked-unignored regular files, as rg sees them (§9 M3/M4 windows)."""
    proc = subprocess.run(["git", "-C", str(root), "ls-files", "-z", "--cached", "--others", "--exclude-standard"],
                          capture_output=True)
    assert proc.returncode == 0, proc.stderr
    names = sorted({n for n in proc.stdout.decode("utf-8", "surrogateescape").split("\0") if n})
    return [n for n in names if (root / n).is_file() and not (root / n).is_symlink()]


def _command_words(command):
    """The shell words of a registration command. A run of unquoted control or redirection characters (`;`, `&`, `|`,
    `<`, `>`, `(`, `)`) is a word of its own, so `x.py;` and `x.py&&` name x.py, as a shell reads them (ruling
    R-P1-24); a quoted operator stays in its word, and `#` is not a comment character, as in shlex.split. Raises
    ValueError on an unbalanced quote. Not resolved: a path reached through `cd`, `-m` or a nested shell string
    (FU-P1-l)."""
    lex = shlex.shlex(command, posix=True, punctuation_chars=True)
    lex.whitespace_split = True
    lex.commenters = ""
    return list(lex)


def _explicit_script(command, words):
    """A direct path or a bare interpreter and script, with no shell expansion or extra arguments."""
    if re.search(r"[$~`*?\[\]\n]", command):
        return None
    if len(words) == 1 and "/" in words[0] and "=" not in words[0].split("/", 1)[0]:
        return words[0]
    if (len(words) == 2 and re.fullmatch(r"python(?:3(?:\.\d+)?)?|sh|bash|zsh", words[0])
            and not words[1].startswith("-") and ("/" in words[1] or re.search(r"\.(?:py|sh)$", words[1]))):
        return words[1]
    return None


def _json_registrations(root, names):
    """§8:750: local command paths of shipped JSON hook registrations ({"hooks": {EVENT: [{"hooks": [...]}]}}).
    Command text is split into shell words (_command_words) and never executed. A file that is not JSON declares
    nothing."""
    found, problems = {}, []
    root = root.resolve()
    for name in names:
        path = root / name
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (UnicodeDecodeError, ValueError):
            continue
        if not (isinstance(data, dict) and isinstance(data.get("hooks"), dict)):
            continue
        for event, matchers in data["hooks"].items():
            for matcher in matchers if isinstance(matchers, list) else []:
                for hook in (matcher.get("hooks") if isinstance(matcher, dict) else None) or []:
                    command = hook.get("command") if isinstance(hook, dict) else None
                    if not isinstance(command, str):
                        continue
                    try:
                        words = _command_words(command)
                    except ValueError:
                        problems.append(("json-unsplittable", path.relative_to(root).as_posix()))
                        continue
                    script = _explicit_script(command, words)
                    if script is not None:
                        target = (root / script).resolve()
                        if root in target.parents and not target.is_file():
                            problems.append(("json-missing-script", name, target.relative_to(root).as_posix()))
                    for word in words:
                        target = (root / PROJECT_DIR_RE.sub("", word)).resolve()
                        if target.is_file() and root in target.parents:
                            found.setdefault(target.relative_to(root).as_posix(), set()).add(event)
    return found, problems


def inventory(root):
    """(entry path -> events, problems) over the shipped files: guard/hooks/* regular files except install.sh (event =
    file name), unioned with Python modules outside tests directories that declare an event; a JSON-registered
    command path must be one of them, registered only under events it declares (§8:750 "a corresponding
    declaration/table entry")."""
    root = Path(root)
    found, problems, shipped = {}, [], []
    for rel in export_files(root):
        parts = rel.split("/")
        if len(parts) == 3 and parts[:2] == ["guard", "hooks"]:
            if parts[2] != "install.sh" and not parts[2].startswith("."):
                found[rel] = {parts[2]}
        elif "tests" not in parts and rel.endswith((".py", ".json")):
            shipped.append(rel)
    for rel in shipped:
        if not rel.endswith(".py"):
            continue
        try:
            events = declared_events((root / rel).read_text(encoding="utf-8"))
        except (SyntaxError, UnicodeDecodeError, ValueError):
            problems.append(("unparsable", rel))
            continue
        if events:
            found[rel] = events
    registered, unsplittable = _json_registrations(root, [rel for rel in shipped if rel.endswith(".json")])
    problems += unsplittable
    problems += [("json-undeclared", rel) for rel in sorted(registered) if rel not in found]
    problems += [("json-event-undeclared", rel, event) for rel in sorted(registered) if rel in found
                 for event in sorted(registered[rel] - found[rel])]
    return found, problems


def _cells(line):
    s = line.strip()
    return [c.strip() for c in re.split(r"(?<!\\)\|", s[1:-1])]


def read_table(root):
    """(rows, problems) for the first table in guard/README.md's "Seen running in" section, or None if absent."""
    lines = (Path(root) / "guard" / "README.md").read_text(encoding="utf-8").splitlines()
    if HEADING not in lines:
        return None
    block = []
    for line in lines[lines.index(HEADING) + 1:]:
        if line.startswith("#"):
            break
        if line.lstrip().startswith("|"):
            block.append(line)
        elif block:
            break
    if len(block) < 2 or tuple(_cells(block[0])) != COLUMNS:
        return None
    out, problems = [], []
    for line in block[2:]:
        cells = _cells(line)
        if len(cells) != len(COLUMNS):
            problems.append(("row-shape", line))
            continue
        row = dict(zip(COLUMNS, cells))
        row["Entry point"] = row["Entry point"].strip("`")
        out.append(row)
    return out, problems


def check(root):
    """Every structural problem of the inventory plus table; [] means accepted (§8:750, :765)."""
    inv, problems = inventory(root)
    table = read_table(root)
    if table is None:
        return problems + [("no-table", "guard/README.md")]
    table_rows, shape = table
    problems += shape
    keys = Counter()
    for row in table_rows:
        entry, obs = row["Entry point"], row["Dated guard observation"]
        # READING: "named harness/mode plus date/event/evidence locator or UNMEASURED" (§8:765): harness, mode and
        # event are required on every row (the event ties the row to its declaration); a locator only when dated.
        problems += [("blank", col, entry) for col in ALWAYS if not row[col]]
        if obs and obs != "UNMEASURED":
            m = DATE_RE.match(obs)
            try:
                dated = bool(m) and bool(datetime.date.fromisoformat(m.group(1)))
            except ValueError:
                dated = False
            if not dated:
                problems.append(("observation-form", obs))
            elif not row["Evidence / limitation"]:
                problems.append(("blank", "Evidence / limitation", entry))
        if entry and not (Path(root) / entry).is_file():
            problems.append(("stale-path", entry))
        elif entry and entry not in inv:
            problems.append(("undeclared", entry))
        elif entry and row["Event"] and row["Event"] not in inv[entry]:
            problems.append(("event-mismatch", entry, row["Event"]))
        keys[(entry, row["Harness/build"], row["Mode"])] += 1
    problems += [("duplicate", key) for key, n in keys.items() if n > 1]
    problems += [("unlisted", path) for path in sorted(set(inv) - {r["Entry point"] for r in table_rows})]
    return problems


# ---- §8 table text (exact; the synthetic fixture tree and the real-repo pins both use it) -----------
PLAN_ROWS = [
    (GATE, "Stop", "Claude Code 2.1.310", "headless -p", "UNMEASURED",
     "2026-11-04 measurement on one host: four Stop payloads reached a probe hook; this shipped guard's planted-claim "
     "enforcement was not measured there.", "UNMEASURED"),
    (GATE, "Stop", "cursor-agent 2026.10.19", "headless -p",
     "2026-10-31 negative observation: 0 of 4 configured runs fired Stop",
     "specs/honesty-stop-gate.md Install, dated Cursor paragraph; no Stop-based firing in these runs, no claim about "
     "other builds/modes.", "UNMEASURED"),
    ("guard/hooks/commit-msg", "commit-msg", "Git", "commit", "UNMEASURED",
     "guard/tests/test_commit_msg_hook.py:31 directly invokes Bash; source assertions do not establish dated Git "
     "firing.", "UNMEASURED"),
    ("guard/hooks/pre-push", "pre-push", "Git", "push", "UNMEASURED",
     "guard/hooks/pre-push:19–20 records the 2026-09-05 historical two-ref/zero-scanned defect; it is not acceptance "
     "of current bytes; tests/test_pre_push_hook.py:97–103 drives Bash directly.", "UNMEASURED"),
]
INVENTORY = {GATE: {"Stop"}, "guard/hooks/commit-msg": {"commit-msg"}, "guard/hooks/pre-push": {"pre-push"}}
NEGATIVE_DOC = "This text-only adapter supplies no tool evidence and never invokes the Stop hook."


def _md(table_rows):
    out = ["| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    return "\n".join(out + ["| " + " | ".join(r) + " |" for r in table_rows]) + "\n"


def _repo(root):
    """A fresh git work tree, so the synthetic tree's file set comes from the same lister as the real one."""
    (root / "guard" / "hooks").mkdir(parents=True)
    proc = subprocess.run(["git", "init", "-q", str(root)], capture_output=True)
    assert proc.returncode == 0, proc.stderr
    return root


def make_tree(root, table_rows=PLAN_ROWS, declare=True):
    """A synthetic repo: declared gate, negative headless adapter, three hook files, README with the §8 table."""
    root = _repo(Path(root))
    decl = "\nHook event: Stop" if declare else ""
    (root / GATE).write_text(f'"""honesty_stop_gate — fixture.{decl}\n\nA Stop hook in prose.\n"""\n',
                             encoding="utf-8")
    (root / HEADLESS).write_text(f'"""Fixture adapter.\n\n{NEGATIVE_DOC}\n"""\n', encoding="utf-8")
    (root / "guard" / "fetch_gate.py").write_text('"""Undeclared guard fixture."""\n', encoding="utf-8")
    for name in ("commit-msg", "pre-push", "install.sh"):
        (root / "guard" / "hooks" / name).write_text("#!/usr/bin/env bash\nexit 0\n", encoding="utf-8")
    (root / "guard" / "README.md").write_text(
        "# guard/\n\n## Guard output and retained captures\n\n" + HEADING + "\n\nObservations below are limited to "
        "the named harness, build and mode.\n\n" + _md(table_rows) + "\n### Headless result-text check\n\nRun it.\n",
        encoding="utf-8")
    return root


def _edit(i, **cols):
    """A table transform replacing columns of PLAN_ROWS[i] (keyword names: entry, event, harness, mode, obs, ev)."""
    names = dict(entry=0, event=1, harness=2, mode=3, obs=4, ev=5, other=6)

    def fn(table_rows):
        out = [list(r) for r in table_rows]
        for k, v in cols.items():
            out[i][names[k]] = v
        return [tuple(r) for r in out]
    return fn


def _hook(name):
    return lambda root: (root / "guard" / "hooks" / name).write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")


def _registration(command, event):
    def fn(root):
        doc = {"hooks": {event: [{"matcher": "", "hooks": [{"type": "command", "command": command}]}]}}
        (root / "guard" / "settings.example.json").write_text(json.dumps(doc), encoding="utf-8")
    return fn


NEW_HOOK_ROW = ("guard/hooks/post-merge", "post-merge", "Git", "merge", "UNMEASURED",
                "no dated observation supplied", "UNMEASURED")
DUP_COMMIT_ROW = ("guard/hooks/commit-msg", "commit-msg", "Git", "commit", "2026-11-01 observation: fired once",
                  "local rehearsal", "UNMEASURED")

# (class, name, (table transform, tree transform, expected problem; None = accepted with no problem))
MUTATIONS = [
    ("control", "accept_plan_table_unmeasured_and_dated_negative", (None, None, None)),
    ("control", "accept_unmeasured_row_for_new_hook",
     (lambda t: t + [NEW_HOOK_ROW], _hook("post-merge"), None)),
    ("control", "reject_added_hook_without_row",
     (None, _hook("post-merge"), ("unlisted", "guard/hooks/post-merge"))),
    ("control", "reject_removed_row", (lambda t: [r for r in t if r[0] != "guard/hooks/commit-msg"], None,
                                       ("unlisted", "guard/hooks/commit-msg"))),
    ("control", "reject_blank_observation", (_edit(2, obs=""), None,
                                             ("blank", "Dated guard observation", "guard/hooks/commit-msg"))),
    # READING: "date without harness/mode/event/source" = the dated (cursor) row with one of those cells blank;
    # "source" is the Evidence / limitation locator.
    ("control", "reject_dated_without_harness", (_edit(1, harness=""), None, ("blank", "Harness/build", GATE))),
    ("control", "reject_dated_without_mode", (_edit(1, mode=""), None, ("blank", "Mode", GATE))),
    ("control", "reject_dated_without_event", (_edit(1, event=""), None, ("blank", "Event", GATE))),
    ("control", "reject_dated_without_source", (_edit(1, ev=""), None, ("blank", "Evidence / limitation", GATE))),
    ("control", "reject_stale_path", (None, lambda root: (root / "guard" / "hooks" / "pre-push").unlink(),
                                      ("stale-path", "guard/hooks/pre-push"))),
    ("control", "reject_duplicate_composite_row", (lambda t: t + [DUP_COMMIT_ROW], None,
                                                   ("duplicate", ("guard/hooks/commit-msg", "Git", "commit")))),
    # The checker's remaining reachable rules, each proved able to fire.
    ("control", "reject_undated_observation", (_edit(3, obs="seen working"), None,
                                               ("observation-form", "seen working"))),
    ("control", "reject_event_mismatch", (_edit(2, event="pre-commit"), None,
                                          ("event-mismatch", "guard/hooks/commit-msg", "pre-commit"))),
    ("control", "reject_row_for_prose_only_module", (_edit(3, entry=HEADLESS, event="Stop"), None,
                                                     ("undeclared", HEADLESS))),
    ("control", "reject_json_registration_undeclared",
     (None, _registration("python3 guard/fetch_gate.py", "PreToolUse"), ("json-undeclared", "guard/fetch_gate.py"))),
    ("control", "reject_json_registration_event_undeclared",
     (None, _registration('python3 "$CLAUDE_PROJECT_DIR"/guard/honesty_stop_gate.py', "PreToolUse"),
      ("json-event-undeclared", GATE, "PreToolUse"))),
    ("control", "accept_json_registration_declared",
     (None, _registration('python3 "$CLAUDE_PROJECT_DIR"/guard/honesty_stop_gate.py', "Stop"), None)),
    # Ruling R-P1-24: an unquoted shell operator next to the path does not hide the registration.
    *[("control", f"reject_json_registration_event_undeclared_{n}",
       (None, _registration(cmd.format(p='"$CLAUDE_PROJECT_DIR"/guard/honesty_stop_gate.py'), "PreToolUse"),
        ("json-event-undeclared", GATE, "PreToolUse")))
      for n, cmd in (("semicolon", "python3 {p};"), ("and", "python3 {p}&& true"), ("pipe", "python3 {p}|cat"),
                     ("redirect", "python3 {p}>/dev/null"), ("background", "python3 {p}&"),
                     ("subshell", "(python3 {p})"))],
    ("control", "accept_json_registration_declared_semicolon",
     (None, _registration('python3 "$CLAUDE_PROJECT_DIR"/guard/honesty_stop_gate.py;', "Stop"), None)),
]


@pytest.mark.parametrize("case", rows(MUTATIONS))
def test_table_mutations(tmp_path, case):
    table_fn, tree_fn, expected = case
    root = make_tree(tmp_path / "repo", table_fn(PLAN_ROWS) if table_fn else PLAN_ROWS)
    if tree_fn:
        tree_fn(root)
    problems = check(root)
    if expected is None:
        assert problems == [], problems
    else:
        assert expected in problems, (expected, problems)


def test_control_table_mutations_declaration_removed(tmp_path):
    # The gate's rows are rejected once its anchored declaration is gone (the R12 Stop rows need it).
    problems = check(make_tree(tmp_path / "repo", declare=False))
    assert ("undeclared", GATE) in problems, problems


# ---- table_negative_headless (§6 control predicate) --------------------------------------------------
NEGATIVE = [
    ("control", "headless_turn_end_module", (None, set())),
    ("control", "fixture_never_invokes_the_stop_hook", (f'"""Fixture adapter.\n\n{NEGATIVE_DOC}\n"""\n', set())),
    # Equivalence class of §8:750 "anchored ... never substring": one positive control, then near misses.
    ("control", "anchored_declaration_positive", ('"""Fixture.\nHook event: Stop\n"""\n', {"Stop"})),
    ("control", "declaration_with_trailing_text", ('"""Fixture.\nHook event: Stop hook\n"""\n', set())),
    ("control", "declaration_in_comment", ('# Hook event: Stop\n"""Fixture."""\n', set())),
    ("control", "declaration_in_later_string", ('"""Fixture."""\nNOTE = """\nHook event: Stop\n"""\n', set())),
    ("control", "unlisted_event_name", ('"""Fixture.\nHook event: Notification\n"""\n', set())),
]


@pytest.mark.parametrize("case", rows(NEGATIVE))
def test_table_negative_headless(tmp_path, case):
    source, want = case
    if source is None:                              # the real adapter's AST docstring, and the real discovery
        assert declared_events((ROOT / HEADLESS).read_text(encoding="utf-8")) == want
        assert HEADLESS not in inventory(ROOT)[0]
        return
    assert declared_events(source) == want
    root = _repo(tmp_path / "repo")
    (root / "guard" / "fixture_guard.py").write_text(source, encoding="utf-8")
    assert ("guard/fixture_guard.py" in inventory(root)[0]) == bool(want)


# ---- table_inventory (§6 RED: table/declaration absent at ed85730) -----------------------------------
def test_red_table_inventory_declarations():
    inv, problems = inventory(ROOT)
    assert inv == INVENTORY, inv                    # ed85730: no `Hook event: Stop` line, so the gate is missing
    assert problems == [], problems


def test_red_table_inventory_rows():
    table = read_table(ROOT)
    assert table is not None, f"guard/README.md has no {HEADING!r} table with the §8 columns"
    table_rows, shape = table
    assert shape == [], shape
    # Ruling R-P1-11: all seven cells of the four rows equal PLAN_ROWS (byte-equal to §8:760-763). §8:765 "verify
    # structure, not the truth of a receipt" forbids checking evidence truth, not that the prescribed text went in.
    assert sorted(tuple(r[c] for c in COLUMNS) for r in table_rows) == sorted(PLAN_ROWS), table_rows
    assert check(ROOT) == []
    lines = (GUARD / "README.md").read_text(encoding="utf-8").splitlines()
    assert "### Headless result-text check" in lines
    assert lines.index(HEADING) < lines.index("### Headless result-text check")   # [B7] placed before :37
    # Ruling R-P1-11 placement (§8:752 "before guard/README.md:37 ... retaining that section unchanged"; B7 :1306):
    # the subsection follows the ed85730 :35 paragraph, no heading sits between it and :37, and :37-:40 are unchanged
    # until the section got the rules for the end of a turn; the digest is the one of the section as it is now.
    i, j = lines.index(HEADING), lines.index("### Headless result-text check")
    assert [line for line in lines[:i] if line.strip()][-1].startswith("The zero-status summary says"), lines[:i]
    assert not any(line.startswith("#") for line in lines[i + 1:j]), lines[i + 1:j]
    k = next((n for n in range(j + 1, len(lines)) if lines[n].startswith("#")), len(lines))
    assert hashlib.sha256("\n".join(lines[j:k]).rstrip("\n").encode()).hexdigest() == \
        "f8279f561ba84bf0d45d3496762c9be53de50cfc083fd769cd52fe4a2d991b53", lines[j:k]   # since the rules for the end of a turn


# ---- whole-export text search (§9 M3/M4 windows; export_files above) ---------------------------------
def grep(root, files, pattern):
    hits = []
    for name in files:
        data = (root / name).read_bytes()
        if b"\0" in data:
            continue                                # binary, as rg's default skips it
        for n, line in enumerate(data.decode("utf-8", "replace").split("\n"), 1):
            if pattern.search(line):
                hits.append((name, n, line))
    return hits


PRIVATE = "plan" "audit"            # split: this file must not itself be a hit
RN = "RN" "-"


def _export():
    files = export_files(ROOT)
    assert GATE in files and "guard/tests/test_v0110_status_red.py" in files, len(files)   # file-set control
    return files


def test_red_private_path_removed():
    hits = grep(ROOT, _export(), re.compile(PRIVATE))
    assert hits == [], hits                         # ed85730: the two FU-i docstring hits (§9 M4)


# §9 M4 hits minus the two FU-i docstring lines (§8 FU-i "Leave Plan 7.8 and RN labels"); patterns per hit line.
RETAINED = [
    ("guard/tests/test_v0110_status_red.py",
     re.escape(f"re-audit {RN}2: reserved heads at stage heads and later statements")),
    # §7:563 P5 keeps the seventh marker but rewrites its outdated explanation: any comment line keeping the label.
    ("guard/tests/test_v0110_status_red.py", rf"^\s*#.*\b{RN}7\b"),
    ("guard/tests/test_honesty_evidence_binding.py",
     re.escape(f"# {RN}8: unmatched-then-match is distinct from a replay of an already consumed ID.")),
    ("guard/tests/test_v0110_headless_red.py", re.escape(f'"""{RN}3: a nonexistent capture with --worker-exit-code 7')),
    ("guard/tests/test_v0110_headless_red.py", re.escape(f'"""{RN}14: INVOCATION_INVALID nulls artifact_path')),
]


def test_control_rn_labels_retained():
    hits = grep(ROOT, _export(), re.compile(PRIVATE + "|" + RN))     # the plan's broad query is the positive control
    missing = [(p, f) for p, f in RETAINED if not any(h[0] == p and re.search(f, h[2]) for h in hits)]
    assert missing == [], missing


# FU-i (§8 :799-801): replace only the first sentence of the :3-4 paragraph; title and following sentences retained.
# The retained text is ed85730's own (the plan says "retain ... verbatim"), compared with whitespace collapsed.
# READING: "verbatim" is sentence-level: the replacement shares line 4 with retained text, so rewrapping is allowed.
FUI = [
    ("headless", ("guard/tests/test_v0110_headless_red.py",
                  "v0.1.10 orchestrator acceptance gate for D2: the JSON-only post-exit text adapter, driven as a CLI.",
                  "Written independently of the implementation to enforce terminal-result validation, configuration "
                  "refusal and result-text-only coverage in the public headless-result contract.",
                  "Every test runs `guard/headless_turn_end.py` in a child process and reads only rc, stdout and "
                  "stderr; no private symbol is named. Plan 7.8 files none of these as an f7451f9 RED result (the "
                  "script does not exist there); they are new-feature acceptance cases. On f7451f9 each fails on its "
                  "receipt or usage assertion, because a missing script prints no receipt (plan 7.8: \"A "
                  "missing-script rc2 is never a valid CANNOT CHECK receipt\"). The real-capture row uses the "
                  "orchestrator-supplied sanitized fixture (provenance in real-success.provenance.json); its "
                  "expected verdict was derived by scanning its result text.")),
    ("status", ("guard/tests/test_v0110_status_red.py",
                "v0.1.10 orchestrator gate for D3: a probe earns credit only when its status was observed.",
                "Written independently of the implementation to enforce status eligibility for simple command chains, "
                "reserved shell heads and stderr pipelines.",
                "Expected f7451f9 result: every test marked RED returns Scan=[] (the masked probe is credited) or a "
                "silent hook; every control passes.")),
]


def _docstring(rel):
    return " ".join(ast.get_docstring(ast.parse((ROOT / rel).read_text(encoding="utf-8"))).split())


@pytest.mark.parametrize("case", rows([("red", n, c) for n, c in FUI]))
def test_private_path_removed_first_sentence(case):
    rel, title, new, rest = case
    assert _docstring(rel) == f"{title} {new} {rest}"


@pytest.mark.parametrize("case", rows([("control", n, c) for n, c in FUI]))
def test_private_path_removed_sentences_preserved(case):
    rel, title, _, rest = case
    doc = _docstring(rel)
    assert doc.startswith(f"{title} Written ") and doc.endswith(f" {rest}"), doc
    first = doc[len(title) + 1:len(doc) - len(rest) - 1]
    assert first.endswith(".") and ". " not in first, first        # exactly one replaced sentence between them
    # §8:799/:803 "replace only the first sentence": the title line and the blank line after it are unchanged
    # (the whitespace-collapsed comparison above cannot see a title merged into the paragraph).
    raw = ast.get_docstring(ast.parse((ROOT / rel).read_text(encoding="utf-8")))
    assert raw.splitlines()[:2] == [title, ""], raw.splitlines()[:2]


# ---- sdk_doc_row (§8 :744-746; RED doc) --------------------------------------------------------------
SDK_HEADER = "| Hook integration | Failure policy | Evidence and scope |"
SDK_ROW = ('| Agent SDK callback | A callback that can fail should set TypeScript `onFailure: "block"` with SDK '
           '>=0.3.317, or Python `HookMatcher(..., on_failure="block")` with SDK >=0.2.177; the default allows the '
           'action after callback failure. | Supplied adjudication C9 confirms the policy; no callback execution was '
           'measured in this export. R7-J3a ships this documentation only; R7-J3b/FU-j remains open for static lint '
           'and test-only planted TS/Python fixtures. |')
SEP_RE = re.compile(r"^\|(\s*:?-{3,}:?\s*\|){3}$")
CURSOR_PARAGRAPH = "In four completed headless `-p` runs of cursor-agent 2026.10.19 on 2026-10-31"


def test_red_sdk_doc_row():
    # A documentation assertion only: it pins the row's text and place, never SDK runtime behavior.
    lines = (ROOT / "specs" / "honesty-stop-gate.md").read_text(encoding="utf-8").splitlines()
    at = [i for i, line in enumerate(lines) if line.strip() == SDK_HEADER]
    assert len(at) == 1, at
    i = at[0]
    assert i + 2 < len(lines), "SDK table has no body row"
    assert SEP_RE.match(lines[i + 1].strip()), lines[i + 1]
    assert lines[i + 2].strip() == SDK_ROW, lines[i + 2]
    assert i + 3 == len(lines) or not lines[i + 3].lstrip().startswith("|"), lines[i + 3]   # one body row
    cursor = [j for j, line in enumerate(lines) if line.startswith(CURSOR_PARAGRAPH)]
    assert "## Install" in lines and len(cursor) == 1, cursor
    assert lines.index("## Install") < i < cursor[0], (i, cursor)    # under Install, after :184, before :186
    # §8:742 / §7:622 "after :184": the ed85730 :184 paragraph (its opening words; P7's :184 replacements fall later
    # in the line) sits before the SDK table.
    p184 = [n for n, line in enumerate(lines)
            if line.startswith("The hook uses a Claude Code / agent **Stop hook** contract")]
    assert len(p184) == 1 and p184[0] < i < cursor[0], (p184, i, cursor)


# READING: §9 M3 (R14 scope evidence) as a standing control: the SDK symbols occur only in docs and tests, so the row
# stays documentation and no SDK callback lint or integration ships (§8:748, :750). M3's own positive control first.
SDK_RE = re.compile(r"\bHookMatcher\b|\bHookCallbackMatcher\b|\bonFailure\b|\bon_failure\b|claude_agent_sdk"
                    r"|@anthropic-ai/claude-agent-sdk")


def test_control_sdk_symbols_only_in_docs_and_tests():
    planted = 'HookMatcher(on_failure="block")\nonFailure: "block"\nHookCallbackMatcher\n'
    assert [n for n, line in enumerate(planted.splitlines(), 1) if SDK_RE.search(line)] == [1, 2, 3]
    code = [f for f in _export() if not f.endswith(".md") and "tests" not in f.split("/")]
    assert GATE in code and "guard/hooks/pre-push" in code
    assert grep(ROOT, code, SDK_RE) == []


@pytest.mark.parametrize("command,expected", [
    ("./guard/hooks/post-merge", True),
    ("python3 guard/missing.py", True),
    ("python3 guard/missing.py --check", False),
    ('python3 "$CLAUDE_PROJECT_DIR"/guard/missing.py', False),
    ("python3 /outside/missing.py", False),
    ("echo guard/missing.py", False),
])
def test_an_unambiguous_missing_hook_is_found_without_a_table_row(tmp_path, command, expected):
    root = make_tree(tmp_path / "repo")
    settings = "guard/settings.example.json"
    _registration(command, "post-merge")(root)
    target = "guard/hooks/post-merge" if command.startswith("./") else "guard/missing.py"
    assert check(root) == ([("json-missing-script", settings, target)] if expected else [])
    if command.startswith("./"):
        _hook("post-merge")(root)
        assert check(root) == [("unlisted", target)]
