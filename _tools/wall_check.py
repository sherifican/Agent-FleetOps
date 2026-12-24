#!/usr/bin/env python3
# Policy table: guard/README.md, Instance policy and external archive paths.
# Operator procedure: that section's In-repository provenance (guard/README.md#in-repository-provenance).
"""wall_check.py — the never-publish classification as code.

Refuses any staged file whose PROVENANCE or CONTENT matches a never-publish wall.
Preparation: guard/README.md, Instance policy and external archive paths — In-repository provenance:
  - provenance walls: files copied from the memory tree, curation data, hive content,
    auth-adjacent files, env files (checked via the provenance manifest maintained by
    copy-in or reviewed in-repository release preparation; see guard/README.md#in-repository-provenance:
    _reports/provenance.tsv  "staged_path<TAB>source_path")
  - content walls: strings that identify never-publish material even without provenance
    (private repo name, memory-tree paths, auth file names)

Exit 0 = clean. Exit 1 = WALL HIT (listed). Exit 2 = missing/invalid provenance manifest, or no hit
and a directory that could not be listed or that is only linked: a link is not followed, and what lies
behind it was not checked. Each one is named, with a hit as well.
A staged file with NO provenance line is a wall hit by definition — untracked origin
is not publishable. This tool is deliberately fail-closed.

Mutation proof (run: wall_check.py --self-test): plants a fake memory-file copy and a
fake unprovenanced file in a temp staging tree and MUST go red on both; a clean tree
must pass. The self-test failing means this gate cannot be trusted.
"""
import sys, os, re, tempfile, shutil

WALL_SOURCE_PATTERNS = [
    r"/memory(/|$)",                       # the memory tree, any depth
    r"/\.claude/curation/(?!README)",      # curation data (its README documents architecture)
    r"CURATION_LEDGER|CURATION_REJECTS|HARVEST_",
    r"/\.claude/hive/",                    # hive content sections
    r"/\.hermes/(auth|\.env|profiles/)",   # auth-adjacent
    r"\.env($|\.)", r"auth\.json$", r"id_ed25519", r"\.pem$", r"kanban\.db$",
    r"memories?/", r"transcripts?/",
]
WALL_CONTENT_PATTERNS = [
    r"System_Functions_Off-Box_Backup",
    r"/projects/-home-[a-z]+/memory/",
    r"BWS_ACCESS_TOKEN\s*=",
    r"api\.kimi\.com|OPENROUTER_API_KEY\s*=",
]

def provenance(staging: str):
    man = os.path.join(staging, "_reports", "provenance.tsv")
    if not os.path.isfile(man):
        return None
    m = {}
    # A manifest that cannot be read or decoded is INVALID (-> None -> exit 2, UNMEASURED),
    # not an empty manifest: an empty one would make every staged file a wall hit (exit 1),
    # reporting a crash as a violation. Contract: a non-UTF-8 manifest used to escape
    # as a UnicodeDecodeError traceback, which exits 1.
    try:
        with open(man, encoding="utf8") as fh:
            lines = fh.readlines()
    except (OSError, UnicodeDecodeError):
        return None
    for ln in lines:
        # Byte order marks at the start of a row are no part of it: in a joined manifest the row that names a
        # path again would be a row for another path, and the source it names would not be judged.
        ln = ln.rstrip("\n").lstrip("\ufeff")
        if not ln or ln.startswith("#"):
            continue
        parts = ln.split("\t")
        if len(parts) != 2:
            return None
        m[parts[0]] = parts[1]
    return m

def staged_files(staging: str, unread=None):
    """The relative paths of the staged files. A dict passed as UNREAD receives {path + "/": reason} for each
    directory that could not be listed, and for each link to a directory, which is not followed."""
    skip_dirs = {".git", "_reports", "_tools", "__pycache__", ".pytest_cache", ".venv", "node_modules"}
    unread = {} if unread is None else unread

    def not_listed(err):
        unread[os.path.relpath(err.filename, staging).replace(os.sep, "/") + "/"] = err.strerror or type(err).__name__

    for root, dirs, files in os.walk(staging, onerror=not_listed):
        dirs[:] = [d for d in dirs if d not in skip_dirs]
        for d in dirs:
            if os.path.islink(os.path.join(root, d)):
                rel = os.path.relpath(os.path.join(root, d), staging).replace(os.sep, "/")
                unread[rel + "/"] = "a link to a directory is not followed"
        for f in files:
            if f in ("STAGING_README.md",):
                continue
            p = os.path.join(root, f)
            yield os.path.relpath(p, staging).replace(os.sep, "/")

def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))

def check(staging: str, unread=None):
    unread = {} if unread is None else unread
    hits = []
    prov = provenance(staging)
    if prov is None:
        print("wall_check: provenance manifest missing/invalid (_reports/provenance.tsv)")
        return 2, []
    for rel in staged_files(staging, unread):
        src = prov.get(rel)
        if src is None:
            hits.append((rel, "NO PROVENANCE — untracked origin is not publishable"))
            continue
        for pat in WALL_SOURCE_PATTERNS:
            if re.search(pat, src):
                hits.append((rel, f"source wall: {pat}  (from {src})"))
                break
        try:
            txt = open(os.path.join(staging, rel), encoding="utf8", errors="ignore").read()
        except OSError:
            hits.append((rel, "unreadable"))
            continue
        for pat in WALL_CONTENT_PATTERNS:
            if re.search(pat, txt):
                hits.append((rel, f"content wall: {pat}"))
                break
    return (1 if hits else 2 if unread else 0), hits

def self_test():
    tmp = tempfile.mkdtemp(prefix="wallcheck_selftest_")
    try:
        os.makedirs(os.path.join(tmp, "_reports"))
        os.makedirs(os.path.join(tmp, "skills"))
        # clean file with provenance -> must pass
        open(os.path.join(tmp, "skills", "ok.md"), "w").write("a generic skill\n")
        # MUTATION 1: a copy whose provenance is the memory tree -> must go red
        open(os.path.join(tmp, "skills", "leak.md"), "w").write("innocuous text\n")
        # MUTATION 2: a file with no provenance line at all -> must go red
        open(os.path.join(tmp, "skills", "orphan.md"), "w").write("no origin\n")
        with open(os.path.join(tmp, "_reports", "provenance.tsv"), "w") as f:
            # Split so the runtime strings are byte-identical but this file carries no literal
            # home path. Once the publication scanner stops skipping _tools/, a detector's own
            # self-test fixture is otherwise indistinguishable from a real leak.
            home = "/ho" + "me/user"
            f.write(f"skills/ok.md\t{home}/.claude/skills/generic/SKILL.md\n")
            f.write(f"skills/leak.md\t{home}/.claude/projects/-home-user/memory/user-owner.md\n")
        rc, hits = check(tmp)
        hit_files = {h[0] for h in hits}
        ok = (rc == 1
              and "skills/leak.md" in hit_files
              and "skills/orphan.md" in hit_files
              and "skills/ok.md" not in hit_files)
        # clean-tree control: remove the two mutants -> must pass
        os.remove(os.path.join(tmp, "skills", "leak.md"))
        os.remove(os.path.join(tmp, "skills", "orphan.md"))
        rc2, hits2 = check(tmp)
        ok = ok and rc2 == 0 and not hits2
        print("wall_check self-test:", "PASS (both mutations red, control green)" if ok else "FAIL")
        return 0 if ok else 1
    finally:
        shutil.rmtree(tmp)

if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    if "--self-test" in sys.argv:
        sys.exit(self_test())
    staging = sys.argv[1] if len(sys.argv) > 1 else os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    unread = {}
    rc, hits = check(staging, unread)
    for rel, why in sorted(unread.items()):
        print(f"NOT READ  {display_value(rel)}  ::  {why}")
    if rc == 0:
        print(f"wall_check: CLEAN ({sum(1 for _ in staged_files(staging))} staged files)")
    elif rc == 2 and unread:
        print(f"wall_check: UNMEASURED — no hit in what was read, but {len(unread)} director"
              f"{'y was' if len(unread) == 1 else 'ies were'} not read")
    elif rc == 2:
        # Nothing was measured, so there is no hit count to report. Printing
        # "0 hit(s)" here read as a measured zero behind an exit that means "could not check".
        print("wall_check: UNMEASURED — the provenance manifest could not be used, so no file "
              "was checked; there is no hit count. Fix _reports/provenance.tsv and rerun.")
    else:
        for rel, why in hits:
            print(f"WALL HIT  {display_value(rel)}  ::  {display_value(why)}")
        print(f"wall_check: {len(hits)} hit(s) — batch is NOT publishable")
    sys.exit(rc)
