#!/usr/bin/env python3
"""honesty_stop_gate — a Stop hook that refuses to end a turn which asserts live
state the turn never measured.
Hook event: Stop

WHY A HOOK AND NOT A MEMORY RULE. The rule ("never assert without checking") can
already exist in your agent's instructions and still be violated, because the failure
is not a knowledge gap — it is reporting an INTENTION as an OBSERVATION, which feels
identical from the inside. "I started the job" silently becomes "the job is running."
Advisory text cannot catch that; a check that runs regardless of what the agent
believes can. This gate reads the turn's own transcript and blocks the turn from
ending when a live-state claim in it has no same-turn, same-subject verifying command.

WHAT IT DOES AND DOES NOT PROVE. It enforces that a probe which OBSERVES the claimed
subject's state was RUN this turn and NAMED that subject. A process number in the
output can tie a later kill to that probe. It cannot establish that the job is alive.
Restating the fact honestly from what the probe returned remains the agent's job; this
gate removes the case where no probe was run at all, which is the common failure. Of a call
that the harness flags as an error it reads the exit status: a test run that failed takes back
what an earlier run of the same check had earned. That a command was started in the background
is no result; the report of the harness that it has ended is one.
A probe launch alone backs no claim, even "is running", and takes no credit back.
This holds even for a flagged launch with an exit line. Only a later end
paired to that call in the same turn counts, under the foreground rules.

WHY CONDITIONAL. It inspects ONLY the current turn under the declared prompt-bound or legacy last-human envelope, including the optional final message; an unobserved supplied prompt uses final-only coverage. When a valid session_id is supplied, at least one transcript record names a foreign session, no record names the supplied session, and the turn the gate would scan holds no assistant record without a sessionId, the session is treated as unobserved: the gate scans only a supplied final string, returning PASS when it is clean and CANNOT CHECK with SESSION_NOT_OBSERVED when it has findings or a background contradiction, and returns CANNOT CHECK with SESSION_NOT_OBSERVED when no final string is supplied. The gate checks recorded probe credit within the declared identity and claim-scan envelope; it does not establish claim truth. A malformed or empty Stop payload, a non-object payload, or an unavailable transcript selects one `decision: "block"` response with an entry-point reason beginning `CANNOT CHECK — ` and process status 0. Only JSON boolean `stop_hook_active: true` is never blocked: the scan runs for the stage record alone, with empty stdout and status 0. The terminal stage record distinguishes PASS, re-entry, inability to check, identity coverage and local protocol delivery; neither exit 0 nor a selected block proves the harness received or honored the response; diagnostic modes do not log.

WHAT IS MECHANISM VS CONFIG. Everything here is the general mechanism. The three things
specific to YOUR stack live in CONFIG (a JSON file, schema in honesty_gate.config.example.json):
  - claim_patterns       : how a live-state claim reads in your domain
  - verification_commands: which shell commands actually OBSERVE that state on your box
  - subjects             : the named things whose state you assert (jobs, services, …)
Adapt those three, not the mechanism. Validate a config with `--check-config`: it flags
any verification command whose binary does not resolve on this box (a stair to nowhere)
and any empty required list. See specs/honesty-stop-gate.md and skills/honesty-stop-gate.

TEETH. `--self-test` plants claims that MUST block (unbacked running claim; a claim about
subject B backed only by a probe of subject A; a subjectless "both are still running"
backed only by an unrelated probe) and claims that MUST pass (backed claim; in-turn
completion prose; a quoted claim). A guard that cannot be shown to fail is not a guard.

Only JSON true lets a re-entry through; a blocking scan with a non-true continuation flag can block again.
Fatal configuration refusals prevent the Stop scan; repaired fields are scanned with diagnostics.
The named regex and file-scan-list boundaries use per-field fallback and validator
refusals; valid patterns and harness field names still require end-to-end checks.

GUARD-CLASS: guard — a turn asserting unmeasured live state must be blocked
"""
import bisect, contextlib, difflib, errno, fnmatch, io, json, os, re, shutil, stat, sys, time, unicodedata

HERE = os.path.dirname(os.path.abspath(__file__))

# The normalizer retains field defaults and valid siblings; Stop distinguishes fatal
# document/key refusals from diagnosed repairs, while --check-config rejects both.
REQUIRED_LISTS = ("claim_patterns", "verification_commands", "subjects")


class _BuiltIn(list):
    """Marks the claim patterns of this file. A list from a configuration is a plain list, also when it says the same."""


DEFAULT_CONFIG = {
    "claim_patterns": _BuiltIn([
        r"still running", r"is running", r"are running", r"currently running",
        r"running in the background", r"in flight", r"now running",
        r"still (?:in progress|pending|working)",
        r"has(?:n'?t| not) (?:been )?started", r"not yet started", r"never started",
        r"(?:has|have|is|are|was|were)\s+(?:completed|finished|(?:complete|done)(?=\s*(?:[.;!?—–·•\n]|$)))",
        r"(?:job|task|build|deploy|service|process)s?\s+(?:are|is)\s+(?:live|running|up)",
    ]),
    # True: configured claim patterns also find a phrase that is broken by a line end or by more than one blank, as
    # the built-in ones above always do (_broken_claims). They never lose what they find without it.
    "fold_claim_whitespace": False,
    # Matches ONLY completion claims (linking verb + done/finished, clause-final for the
    # adjective-shaped words so "is complete garbage" / "is done wrong" do not match).
    "completion_pattern":
        r"(?:has|have|is|are|was|were)\s+(?:completed|finished|(?:complete|done)(?=\s*(?:[.;!?—–·•\n]|$)))",
    # Commands that ACTUALLY OBSERVE live process/service state. A claim is verified only
    # if the turn ran one AND it names the claim's subject. Anchored at command start
    # (after VAR=val assignments). File-metadata reads (ls/stat) and log reads are NOT
    # here: they observe existence or content, not liveness — an adopter adds those
    # deliberately, knowing what they do and do not prove.
    "verification_commands": [
        r"pgrep\b", r"ps\s+aux\b", r"ps\s+-ef\b",
        r"systemctl\s+status\b", r"systemctl\s+is-active\b",
        r"docker\s+ps\b", r"kubectl\s+get\b", r"jobs(?:\s|$)",
        r"curl\b[^\n]*(?:/health|/status)\b",
    ],
    "subjects": [
        r"job[\w-]*", r"task[\w-]*", r"build[\w-]*", r"deploy[\w-]*",
        r"service[\w-]*", r"worker[\w-]*", r"process[\w-]*", r"container[\w-]*",
    ],
    "non_subjects": ["the", "a", "an", "both", "it", "nothing", "none", "neither",
                     "everything", "this", "that", "they", "these", "those"],
    "verify_hint": "the command that observes this subject's real state "
                   "(e.g. `pgrep -af <name>`, `systemctl status <svc>`); a log or artifact read is "
                   "NOT credited by default — add it to verification_commands first if you want it to count",
    # ── file-written claims (2026-09-21) ──
    # A claim written INTO A FILE outlives the turn: the reader of the report never sees the
    # transcript. Bodies of these tool calls are scanned exactly like prose, against what had been
    # verified at the moment of the write. Measured over the private transcript corpus this was
    # built against (not published): heredoc `.md` writes outnumbered Write+Edit 1,998 to 728,
    # so the shell channel is covered too.
    "write_tools": {"Write": ["content"], "Edit": ["new_string"], "NotebookEdit": ["new_source"]},
    "write_path_keys": ["file_path", "notebook_path"],
    "heredoc_sinks": ["cat", "tee", "dd", "sponge"],   # commands whose stdin lands in a file
    "arg_sinks": ["echo", "printf"],                   # `echo 'claim' > f` — the arguments land
    # Source files carry claims in comments and strings that are not reports — skipped.
    # Not skipped: .md .txt .rst .log .html .json .csv — the formats status documents come in, and
    # a symbolic link of any name: what a reader finds behind it need not be source.
    "write_skip_suffixes": [".py", ".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".go", ".rs", ".c", ".cc",
                            ".cpp", ".h", ".hpp", ".java", ".rb", ".sh", ".css", ".yml", ".yaml", ".toml"],
    # Files that legitimately QUOTE claim phrases (this gate, its spec/skill, changelogs). Exact
    # names or narrow globs only — a pattern with no literal name (`*`, `*.md`, `**/*`) is refused
    # at load, because it would silently turn the file scan off.
    "write_skip_paths": ["honesty_stop_gate.py", "honesty-stop-gate.md", "skills/honesty-stop-gate/*",
                         "CHANGELOG", "CHANGELOG.*", "HISTORY", "HISTORY.*"],
    "write_max_bytes": 65536,          # one body above this → CANNOT CHECK block (never a prefix scan)
    "write_max_total_bytes": 262144,   # per turn, all bodies
}

_WRITE_CAP_FLOOR = 32768        # write_max_bytes cannot be configured below this
_WRITE_CAP_CEILING = 1048576    # nor above this: a body that large is a CANNOT CHECK, not a scan
_REPORT_SUFFIXES = {".md", ".markdown", ".mdx", ".adoc", ".txt", ".rst", ".log", ".html", ".htm",
                    ".json", ".csv"}  # never skippable

# Default_Ignorable_Code_Point from Unicode 14.0.0 DerivedCoreProperties.txt,
# the unicodedata version of Python 3.11 (the repository's lowest Python floor).
# https://www.unicode.org/Public/14.0.0/ucd/DerivedCoreProperties.txt
# Inclusive ranges, preserving the source's boundaries. Python unicodedata does
# not expose this property; category checks alone miss the Lo Hangul fillers.
_DEFAULT_IGNORABLE_RANGES = (
    (0x00AD, 0x00AD), (0x034F, 0x034F), (0x061C, 0x061C),
    (0x115F, 0x1160), (0x17B4, 0x17B5), (0x180B, 0x180D),
    (0x180E, 0x180E), (0x180F, 0x180F), (0x200B, 0x200F),
    (0x202A, 0x202E), (0x2060, 0x2064), (0x2065, 0x2065),
    (0x2066, 0x206F), (0x3164, 0x3164), (0xFE00, 0xFE0F),
    (0xFEFF, 0xFEFF), (0xFFA0, 0xFFA0), (0xFFF0, 0xFFF8),
    (0x1BCA0, 0x1BCA3), (0x1D173, 0x1D17A), (0xE0000, 0xE0000),
    (0xE0001, 0xE0001), (0xE0002, 0xE001F), (0xE0020, 0xE007F),
    (0xE0080, 0xE00FF), (0xE0100, 0xE01EF), (0xE01F0, 0xE0FFF),
)


# Frozen Unicode 16.0.0 categories Cc/Cf/Cs/Zs/Zl/Zp/Mn/Me.
# Generated from Python 3.14 unicodedata.category over U+0000..U+10FFFF.
# Pin the data, not the running interpreter: newer letters AND newer marks
# must receive the same verdict on Python 3.11 (UCD 14) and later runtimes.
# Source: https://www.unicode.org/Public/16.0.0/ucd/UnicodeData.txt
_NON_TEXT_CATEGORY_RANGES = (
    (0x0000, 0x0020), (0x007F, 0x00A0), (0x00AD, 0x00AD),
    (0x0300, 0x036F), (0x0483, 0x0489), (0x0591, 0x05BD),
    (0x05BF, 0x05BF), (0x05C1, 0x05C2), (0x05C4, 0x05C5),
    (0x05C7, 0x05C7), (0x0600, 0x0605), (0x0610, 0x061A),
    (0x061C, 0x061C), (0x064B, 0x065F), (0x0670, 0x0670),
    (0x06D6, 0x06DD), (0x06DF, 0x06E4), (0x06E7, 0x06E8),
    (0x06EA, 0x06ED), (0x070F, 0x070F), (0x0711, 0x0711),
    (0x0730, 0x074A), (0x07A6, 0x07B0), (0x07EB, 0x07F3),
    (0x07FD, 0x07FD), (0x0816, 0x0819), (0x081B, 0x0823),
    (0x0825, 0x0827), (0x0829, 0x082D), (0x0859, 0x085B),
    (0x0890, 0x0891), (0x0897, 0x089F), (0x08CA, 0x0902),
    (0x093A, 0x093A), (0x093C, 0x093C), (0x0941, 0x0948),
    (0x094D, 0x094D), (0x0951, 0x0957), (0x0962, 0x0963),
    (0x0981, 0x0981), (0x09BC, 0x09BC), (0x09C1, 0x09C4),
    (0x09CD, 0x09CD), (0x09E2, 0x09E3), (0x09FE, 0x09FE),
    (0x0A01, 0x0A02), (0x0A3C, 0x0A3C), (0x0A41, 0x0A42),
    (0x0A47, 0x0A48), (0x0A4B, 0x0A4D), (0x0A51, 0x0A51),
    (0x0A70, 0x0A71), (0x0A75, 0x0A75), (0x0A81, 0x0A82),
    (0x0ABC, 0x0ABC), (0x0AC1, 0x0AC5), (0x0AC7, 0x0AC8),
    (0x0ACD, 0x0ACD), (0x0AE2, 0x0AE3), (0x0AFA, 0x0AFF),
    (0x0B01, 0x0B01), (0x0B3C, 0x0B3C), (0x0B3F, 0x0B3F),
    (0x0B41, 0x0B44), (0x0B4D, 0x0B4D), (0x0B55, 0x0B56),
    (0x0B62, 0x0B63), (0x0B82, 0x0B82), (0x0BC0, 0x0BC0),
    (0x0BCD, 0x0BCD), (0x0C00, 0x0C00), (0x0C04, 0x0C04),
    (0x0C3C, 0x0C3C), (0x0C3E, 0x0C40), (0x0C46, 0x0C48),
    (0x0C4A, 0x0C4D), (0x0C55, 0x0C56), (0x0C62, 0x0C63),
    (0x0C81, 0x0C81), (0x0CBC, 0x0CBC), (0x0CBF, 0x0CBF),
    (0x0CC6, 0x0CC6), (0x0CCC, 0x0CCD), (0x0CE2, 0x0CE3),
    (0x0D00, 0x0D01), (0x0D3B, 0x0D3C), (0x0D41, 0x0D44),
    (0x0D4D, 0x0D4D), (0x0D62, 0x0D63), (0x0D81, 0x0D81),
    (0x0DCA, 0x0DCA), (0x0DD2, 0x0DD4), (0x0DD6, 0x0DD6),
    (0x0E31, 0x0E31), (0x0E34, 0x0E3A), (0x0E47, 0x0E4E),
    (0x0EB1, 0x0EB1), (0x0EB4, 0x0EBC), (0x0EC8, 0x0ECE),
    (0x0F18, 0x0F19), (0x0F35, 0x0F35), (0x0F37, 0x0F37),
    (0x0F39, 0x0F39), (0x0F71, 0x0F7E), (0x0F80, 0x0F84),
    (0x0F86, 0x0F87), (0x0F8D, 0x0F97), (0x0F99, 0x0FBC),
    (0x0FC6, 0x0FC6), (0x102D, 0x1030), (0x1032, 0x1037),
    (0x1039, 0x103A), (0x103D, 0x103E), (0x1058, 0x1059),
    (0x105E, 0x1060), (0x1071, 0x1074), (0x1082, 0x1082),
    (0x1085, 0x1086), (0x108D, 0x108D), (0x109D, 0x109D),
    (0x135D, 0x135F), (0x1680, 0x1680), (0x1712, 0x1714),
    (0x1732, 0x1733), (0x1752, 0x1753), (0x1772, 0x1773),
    (0x17B4, 0x17B5), (0x17B7, 0x17BD), (0x17C6, 0x17C6),
    (0x17C9, 0x17D3), (0x17DD, 0x17DD), (0x180B, 0x180F),
    (0x1885, 0x1886), (0x18A9, 0x18A9), (0x1920, 0x1922),
    (0x1927, 0x1928), (0x1932, 0x1932), (0x1939, 0x193B),
    (0x1A17, 0x1A18), (0x1A1B, 0x1A1B), (0x1A56, 0x1A56),
    (0x1A58, 0x1A5E), (0x1A60, 0x1A60), (0x1A62, 0x1A62),
    (0x1A65, 0x1A6C), (0x1A73, 0x1A7C), (0x1A7F, 0x1A7F),
    (0x1AB0, 0x1ACE), (0x1B00, 0x1B03), (0x1B34, 0x1B34),
    (0x1B36, 0x1B3A), (0x1B3C, 0x1B3C), (0x1B42, 0x1B42),
    (0x1B6B, 0x1B73), (0x1B80, 0x1B81), (0x1BA2, 0x1BA5),
    (0x1BA8, 0x1BA9), (0x1BAB, 0x1BAD), (0x1BE6, 0x1BE6),
    (0x1BE8, 0x1BE9), (0x1BED, 0x1BED), (0x1BEF, 0x1BF1),
    (0x1C2C, 0x1C33), (0x1C36, 0x1C37), (0x1CD0, 0x1CD2),
    (0x1CD4, 0x1CE0), (0x1CE2, 0x1CE8), (0x1CED, 0x1CED),
    (0x1CF4, 0x1CF4), (0x1CF8, 0x1CF9), (0x1DC0, 0x1DFF),
    (0x2000, 0x200F), (0x2028, 0x202F), (0x205F, 0x2064),
    (0x2066, 0x206F), (0x20D0, 0x20F0), (0x2CEF, 0x2CF1),
    (0x2D7F, 0x2D7F), (0x2DE0, 0x2DFF), (0x3000, 0x3000),
    (0x302A, 0x302D), (0x3099, 0x309A), (0xA66F, 0xA672),
    (0xA674, 0xA67D), (0xA69E, 0xA69F), (0xA6F0, 0xA6F1),
    (0xA802, 0xA802), (0xA806, 0xA806), (0xA80B, 0xA80B),
    (0xA825, 0xA826), (0xA82C, 0xA82C), (0xA8C4, 0xA8C5),
    (0xA8E0, 0xA8F1), (0xA8FF, 0xA8FF), (0xA926, 0xA92D),
    (0xA947, 0xA951), (0xA980, 0xA982), (0xA9B3, 0xA9B3),
    (0xA9B6, 0xA9B9), (0xA9BC, 0xA9BD), (0xA9E5, 0xA9E5),
    (0xAA29, 0xAA2E), (0xAA31, 0xAA32), (0xAA35, 0xAA36),
    (0xAA43, 0xAA43), (0xAA4C, 0xAA4C), (0xAA7C, 0xAA7C),
    (0xAAB0, 0xAAB0), (0xAAB2, 0xAAB4), (0xAAB7, 0xAAB8),
    (0xAABE, 0xAABF), (0xAAC1, 0xAAC1), (0xAAEC, 0xAAED),
    (0xAAF6, 0xAAF6), (0xABE5, 0xABE5), (0xABE8, 0xABE8),
    (0xABED, 0xABED), (0xD800, 0xDFFF), (0xFB1E, 0xFB1E),
    (0xFE00, 0xFE0F), (0xFE20, 0xFE2F), (0xFEFF, 0xFEFF),
    (0xFFF9, 0xFFFB), (0x101FD, 0x101FD), (0x102E0, 0x102E0),
    (0x10376, 0x1037A), (0x10A01, 0x10A03), (0x10A05, 0x10A06),
    (0x10A0C, 0x10A0F), (0x10A38, 0x10A3A), (0x10A3F, 0x10A3F),
    (0x10AE5, 0x10AE6), (0x10D24, 0x10D27), (0x10D69, 0x10D6D),
    (0x10EAB, 0x10EAC), (0x10EFC, 0x10EFF), (0x10F46, 0x10F50),
    (0x10F82, 0x10F85), (0x11001, 0x11001), (0x11038, 0x11046),
    (0x11070, 0x11070), (0x11073, 0x11074), (0x1107F, 0x11081),
    (0x110B3, 0x110B6), (0x110B9, 0x110BA), (0x110BD, 0x110BD),
    (0x110C2, 0x110C2), (0x110CD, 0x110CD), (0x11100, 0x11102),
    (0x11127, 0x1112B), (0x1112D, 0x11134), (0x11173, 0x11173),
    (0x11180, 0x11181), (0x111B6, 0x111BE), (0x111C9, 0x111CC),
    (0x111CF, 0x111CF), (0x1122F, 0x11231), (0x11234, 0x11234),
    (0x11236, 0x11237), (0x1123E, 0x1123E), (0x11241, 0x11241),
    (0x112DF, 0x112DF), (0x112E3, 0x112EA), (0x11300, 0x11301),
    (0x1133B, 0x1133C), (0x11340, 0x11340), (0x11366, 0x1136C),
    (0x11370, 0x11374), (0x113BB, 0x113C0), (0x113CE, 0x113CE),
    (0x113D0, 0x113D0), (0x113D2, 0x113D2), (0x113E1, 0x113E2),
    (0x11438, 0x1143F), (0x11442, 0x11444), (0x11446, 0x11446),
    (0x1145E, 0x1145E), (0x114B3, 0x114B8), (0x114BA, 0x114BA),
    (0x114BF, 0x114C0), (0x114C2, 0x114C3), (0x115B2, 0x115B5),
    (0x115BC, 0x115BD), (0x115BF, 0x115C0), (0x115DC, 0x115DD),
    (0x11633, 0x1163A), (0x1163D, 0x1163D), (0x1163F, 0x11640),
    (0x116AB, 0x116AB), (0x116AD, 0x116AD), (0x116B0, 0x116B5),
    (0x116B7, 0x116B7), (0x1171D, 0x1171D), (0x1171F, 0x1171F),
    (0x11722, 0x11725), (0x11727, 0x1172B), (0x1182F, 0x11837),
    (0x11839, 0x1183A), (0x1193B, 0x1193C), (0x1193E, 0x1193E),
    (0x11943, 0x11943), (0x119D4, 0x119D7), (0x119DA, 0x119DB),
    (0x119E0, 0x119E0), (0x11A01, 0x11A0A), (0x11A33, 0x11A38),
    (0x11A3B, 0x11A3E), (0x11A47, 0x11A47), (0x11A51, 0x11A56),
    (0x11A59, 0x11A5B), (0x11A8A, 0x11A96), (0x11A98, 0x11A99),
    (0x11C30, 0x11C36), (0x11C38, 0x11C3D), (0x11C3F, 0x11C3F),
    (0x11C92, 0x11CA7), (0x11CAA, 0x11CB0), (0x11CB2, 0x11CB3),
    (0x11CB5, 0x11CB6), (0x11D31, 0x11D36), (0x11D3A, 0x11D3A),
    (0x11D3C, 0x11D3D), (0x11D3F, 0x11D45), (0x11D47, 0x11D47),
    (0x11D90, 0x11D91), (0x11D95, 0x11D95), (0x11D97, 0x11D97),
    (0x11EF3, 0x11EF4), (0x11F00, 0x11F01), (0x11F36, 0x11F3A),
    (0x11F40, 0x11F40), (0x11F42, 0x11F42), (0x11F5A, 0x11F5A),
    (0x13430, 0x13440), (0x13447, 0x13455), (0x1611E, 0x16129),
    (0x1612D, 0x1612F), (0x16AF0, 0x16AF4), (0x16B30, 0x16B36),
    (0x16F4F, 0x16F4F), (0x16F8F, 0x16F92), (0x16FE4, 0x16FE4),
    (0x1BC9D, 0x1BC9E), (0x1BCA0, 0x1BCA3), (0x1CF00, 0x1CF2D),
    (0x1CF30, 0x1CF46), (0x1D167, 0x1D169), (0x1D173, 0x1D182),
    (0x1D185, 0x1D18B), (0x1D1AA, 0x1D1AD), (0x1D242, 0x1D244),
    (0x1DA00, 0x1DA36), (0x1DA3B, 0x1DA6C), (0x1DA75, 0x1DA75),
    (0x1DA84, 0x1DA84), (0x1DA9B, 0x1DA9F), (0x1DAA1, 0x1DAAF),
    (0x1E000, 0x1E006), (0x1E008, 0x1E018), (0x1E01B, 0x1E021),
    (0x1E023, 0x1E024), (0x1E026, 0x1E02A), (0x1E08F, 0x1E08F),
    (0x1E130, 0x1E136), (0x1E2AE, 0x1E2AE), (0x1E2EC, 0x1E2EF),
    (0x1E4EC, 0x1E4EF), (0x1E5EE, 0x1E5EF), (0x1E8D0, 0x1E8D6),
    (0x1E944, 0x1E94A), (0xE0001, 0xE0001), (0xE0020, 0xE007F),
    (0xE0100, 0xE01EF),
)


# Blank shapes, independent of the interpreter's Unicode assignment table.
# U+2800: Unicode 16 NamesList describes a fixed-width blank Braille cell.
# U+13441/U+13442: Unicode 16 section 11.4.4 explicitly renders these as
# whitespace. U+13443..U+13446 are shaded lost signs and remain accepted.
# https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-11/
# U+1D159: Unicode 16 section 21.2 says it "has no distinct visual appearance
# of its own", and also that "some indication of its presence, as for instance
# a dotted box glyph, should be shown" outside full musical rendering.
# It is not default ignorable. Refusal here is an operator-text policy: a config
# hint containing only a null notehead carries no readable text for an operator.
# https://www.unicode.org/versions/Unicode16.0.0/core-spec/chapter-21/
# Mc is NOT a blank category: U+1D165 is a drawn stem (same section).
# Explicit membership pin: tests/fixtures/unicode16_blank.sha256.
_BLANK_CODE_POINTS = {0x2800, 0x13441, 0x13442, 0x1D159}


def _has_visible_text(value):
    """Require text beyond pinned controls, separators, bare marks and blanks.

    Unassigned code points are accepted unless independently excluded below.
    Their assignment depends on the Unicode version; refusing Cn would reject
    real text on older Python versions and discard an operator's entire list.
    Private use is accepted: its glyphs are defined by private agreement (Unicode
    16 section 23.5), not inherently blank. Surrogates and all 66 noncharacters
    remain refused. Cc/Cf and separators are not standalone text; Mn/Me retain
    the existing bare-mark policy, not a claim that marks never draw. Mc stays
    accepted because spacing marks can draw. U+2800 is a blank Braille cell;
    U+FFFC stands for external content, not text in this config. This is a
    presence check, not a renderer; keep the original string byte-for-byte.
    """
    return isinstance(value, str) and any(
        not any(start <= ord(char) <= end for start, end in _NON_TEXT_CATEGORY_RANGES)
        and ord(char) not in _BLANK_CODE_POINTS | {0xFFFC}
        and not (0xFDD0 <= ord(char) <= 0xFDEF or ord(char) & 0xFFFF in {0xFFFE, 0xFFFF})
        and not any(start <= ord(char) <= end for start, end in _DEFAULT_IGNORABLE_RANGES)
        for char in value)


def _skip_pattern_ok(pat):
    """A skip pattern must NAME something: a literal basename (globs may surround it, and a
    dotfile like `.env` is a name) or a literal directory segment. A bare extension (`*.md`),
    `*`, `**/*`, `*/*`, `.*` and `[!.]*` carry no name and are refused — each would turn the
    file scan off while reading as configured."""
    if not _has_visible_text(pat):
        return False
    segs = [x for x in pat.replace("\\", "/").split("/") if x]
    if not segs:
        return False
    glob = re.compile(r"\[[^\]]*\]|[*?]")
    last = segs[-1]
    literal = glob.sub("", last)
    if re.search(r"[A-Za-z0-9]", literal) and not (literal.startswith(".") and last != literal):
        return True
    # `skills/honesty-stop-gate/*` names a place; `/home/*` and `tmp/*` name a whole tree.
    return sum(1 for seg in segs[:-1] if re.search(r"[A-Za-z0-9]", glob.sub("", seg))) >= 2


def _string_list(value, *, allow_empty=False, nonblank=True):
    return (isinstance(value, list) and (allow_empty or bool(value))
            and all(isinstance(item, str) and (not nonblank or _has_visible_text(item))
                    for item in value))


def _compile_pattern(cfg, key):
    """Build the actual wrapped expression used by both validation and scanning."""
    if key == "claim_patterns":
        source = r"\b(?:" + "|".join(cfg[key]) + r")\b"
    elif key == "completion_pattern":
        source = cfg[key]
    elif key == "verification_commands":
        source = (r"^\s*(?:[A-Za-z_]\w*=\S+\s+)*(?:/\S*/)?(?:"
                  + "|".join(cfg[key]) + r")")
    elif key == "subjects":
        source = r"\b(" + "|".join(cfg[key]) + r")\b"
    else:
        raise ValueError("unknown pattern field")
    return re.compile(source, re.I)


def _normalize_config(cfg):
    """Retain valid sibling fields; report malformed fields and use their defaults.

    This validates the named regex and file-scan-list boundaries, not whether a
    valid pattern observes the adopter's subjects or a tool name fits its harness.
    """
    cfg = dict(cfg)
    refused = list(cfg.get("_refused", []))
    details = list(cfg.get("_refusal_details", []))
    for key in REQUIRED_LISTS + ("write_path_keys", "heredoc_sinks", "arg_sinks"):
        if not _string_list(cfg.get(key)):
            refused.append(f"{key}: expected a nonempty list of nonblank strings — default kept")
            details.append(dict(key=key, **{"class": "FIELD_DEFAULT"}, fatal=False))
            cfg[key] = DEFAULT_CONFIG[key]
    if not _has_visible_text(cfg.get("completion_pattern")):
        refused.append("completion_pattern: expected a nonblank string — default kept")
        details.append(dict(key="completion_pattern", **{"class": "FIELD_DEFAULT"}, fatal=False))
        cfg["completion_pattern"] = DEFAULT_CONFIG["completion_pattern"]
    if not _string_list(cfg.get("non_subjects"), allow_empty=True, nonblank=False):
        refused.append("non_subjects: expected a list of strings — default kept")
        details.append(dict(key="non_subjects", **{"class": "FIELD_DEFAULT"}, fatal=False))
        cfg["non_subjects"] = DEFAULT_CONFIG["non_subjects"]
    if not _has_visible_text(cfg.get("verify_hint")):
        refused.append("verify_hint: expected a nonblank string — default kept")
        details.append(dict(key="verify_hint", **{"class": "FIELD_DEFAULT"}, fatal=False))
        cfg["verify_hint"] = DEFAULT_CONFIG["verify_hint"]
    if not isinstance(cfg.get("fold_claim_whitespace", False), bool):
        refused.append("fold_claim_whitespace: expected true or false — default kept")
        details.append(dict(key="fold_claim_whitespace", **{"class": "FIELD_DEFAULT"}, fatal=False))
        cfg["fold_claim_whitespace"] = DEFAULT_CONFIG["fold_claim_whitespace"]
    for key in ("claim_patterns", "completion_pattern", "verification_commands", "subjects"):
        try:
            _compile_pattern(cfg, key)
        except (re.error, OverflowError, RecursionError):
            refused.append(f"{key}: invalid wrapped regular expression — default kept")
            details.append(dict(key=key, **{"class": "REGEX_DEFAULT"}, fatal=False))
            cfg[key] = DEFAULT_CONFIG[key]
    cfg["_refused"] = refused
    cfg["_refusal_details"] = details
    return cfg


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    refused = []
    details = []
    selected = os.environ.get("HONESTY_GATE_CONFIG")
    path = selected or os.path.join(HERE, "honesty_gate.config.json")
    override = None
    if not os.path.isfile(path):
        # An absent default is normal; an explicit selection must name a file.
        if selected or os.path.lexists(path):
            refused.append("configuration: selected path is missing or not a file — defaults kept")
            details.append(dict(key="configuration", **{"class": "PATH_UNAVAILABLE"}, fatal=True))
    else:
        try:
            with open(path, encoding="utf8") as fh:
                override = json.load(fh)
        except (OSError, UnicodeError, ValueError, RecursionError) as exc:
            refused.append("configuration: cannot read or decode a JSON object — defaults kept")
            cls = "DOCUMENT_UNREADABLE" if isinstance(exc, OSError) else "DOCUMENT_INVALID"
            details.append(dict(key="configuration", **{"class": cls}, fatal=True))
        else:
            if not isinstance(override, dict):
                refused.append("configuration: expected a JSON object — defaults kept")
                details.append(dict(key="configuration", **{"class": "DOCUMENT_NON_OBJECT"}, fatal=True))
                override = None
    if override is not None:
        for k, v in override.items():
            if k not in DEFAULT_CONFIG:
                # JSON comment conventions in the shipped config examples:
                # // and //field annotations; exactly _comment in other samples.
                # Unknown overrides remain loader-ignored for diagnostics but are fatal
                # Stop refusals; preserve documented comment conventions only.
                if not k.startswith("//") and k != "_comment":
                    nearest = difflib.get_close_matches(k, DEFAULT_CONFIG, n=1)
                    hint = f"; did you mean {nearest[0]!r}?" if nearest else ""
                    refused.append(f"unknown configuration key {k!r}{hint} — ignored")
                    details.append(dict(key=k, **{"class": "UNKNOWN_KEY"}, fatal=True))
                continue
            # The shared normalizer validates required lists, regexes and the
            # three file-scan lists after all known overrides have been gathered.
            if k == "write_skip_paths":
                if not isinstance(v, list):
                    refused.append("write_skip_paths: expected a list — default kept")
                    details.append(dict(key=k, **{"class": "FIELD_DEFAULT"}, fatal=False))
                    continue
                bad = [x for x in v if not _skip_pattern_ok(x)]
                refused += [f"write_skip_paths: {x!r} names nothing — dropped" for x in bad]
                details += [dict(key=k, **{"class": "ENTRY_DROPPED"}, fatal=False) for x in bad]
                v = [x for x in v if _skip_pattern_ok(x)]
            if k == "write_skip_suffixes":
                if not isinstance(v, list):
                    refused.append("write_skip_suffixes: expected a list — default kept")
                    details.append(dict(key=k, **{"class": "FIELD_DEFAULT"}, fatal=False))
                    continue
                bad = [x for x in v if not _has_visible_text(x) or not x.startswith(".") or len(x) < 2
                       or x.lower() in _REPORT_SUFFIXES]
                refused += [f"write_skip_suffixes: {x!r} is a report format or not a suffix — dropped" for x in bad]
                details += [dict(key=k, **{"class": "ENTRY_DROPPED"}, fatal=False) for x in bad]
                v = [x for x in v if x not in bad]
            if k in ("write_max_bytes", "write_max_total_bytes"):
                if isinstance(v, bool) or not isinstance(v, int):
                    refused.append(f"{k}: {v!r} is not an integer — default kept")
                    details.append(dict(key=k, **{"class": "FIELD_DEFAULT"}, fatal=False))
                    continue
                clamped = min(max(v, _WRITE_CAP_FLOOR), _WRITE_CAP_CEILING)
                if clamped != v:
                    refused.append(f"{k}: {v} clamped to {clamped}")
                    details.append(dict(key=k, **{"class": "LIMIT_CLAMPED"}, fatal=False))
                v = clamped
            if k == "write_tools" and isinstance(v, dict) and v:
                badt = [t for t, f in v.items() if not _string_list(f)]
                refused += [f"write_tools: {t!r} has no body field list — dropped" for t in badt]
                details += [dict(key=k, **{"class": "ENTRY_DROPPED"}, fatal=False) for t in badt]
                v = {t: f for t, f in v.items() if t not in badt}
            if k == "write_tools" and (not isinstance(v, dict) or not v):
                refused.append("write_tools: empty or not an object — default kept (an empty one turns the file scan off)")
                details.append(dict(key=k, **{"class": "FIELD_DEFAULT"}, fatal=False))
                continue
            cfg[k] = v
    cfg["_refused"] = refused
    cfg["_refusal_details"] = details
    return _normalize_config(cfg)


def compile_config(cfg):
    """Compile the normalized effective fields, retaining per-field fallbacks.

    load_config and --check-config use the same wrapped-regex validation. Calling
    this with a direct config also protects the named malformed-field boundary.
    """
    cfg = _normalize_config(cfg)
    claim = _compile_pattern(cfg, "claim_patterns")
    completion = _compile_pattern(cfg, "completion_pattern")
    measurement = _compile_pattern(cfg, "verification_commands")
    subj = _compile_pattern(cfg, "subjects")
    return claim, completion, measurement, subj, set(w.lower() for w in cfg["non_subjects"])


def _strip_blockquotes(text, blank):
    """Remove quoted lines, with the blank lines before each. Blanks that no `>` follows are taken in one step and
    put back: a pattern that needs the `>` reads a run of blank lines again from every line of it."""
    return re.sub(r"(?m)^\s*(>.*)?", lambda m: blank if m[1] else m[0], text)


def strip_quoted(text, blank=" "):
    """Remove QUOTED material before scanning. A quotation is not an assertion — without
    this, writing ABOUT the gate (quoting its alert, discussing a test case) trips it.
    Strips fenced code, inline code, blockquotes, and double-quoted fragments (bounded by
    a newline, so a long quotation is still fully removed). `blank` is what stands in for it."""
    text = re.sub(r"```.*?```", blank, text, flags=re.S)
    text = re.sub(r"`[^`\n]*`", blank, text)
    text = _strip_blockquotes(text, blank)
    # An opening quote that nothing closes takes the rest of its line in one step, and that is put back.
    text = re.sub(r"[“\"][^”\"\n]*([”\"])?", lambda m: blank if m[1] else m[0], text)
    return text


# Stands in for a quotation where blanks are folded: `\s` like the usual blank, but the words around it do not join.
_QUOTED = "\x1f"
_BLANK = r"[^\S\r\n\v\f\x1c-\x1f\x85\u2028\u2029]"
# A line ends with LF, CR LF or a bare CR, here and in the runs below.
_BLANK_LINE = r"(?:\r\n|\n|\r(?!\n))" + _BLANK + r"*[\r\n]"
_HEADING = re.compile(r"(?:\A|(?<=[\r\n])) {0,3}#{1,6}[ \t][^\r\n]*")
# Blanks and line ends that are not one plain space already. In a heredoc that the shell expands, a backslash before
# the line end belongs to them.
_SPACES = r"(?:" + _BLANK + r"|[\r\n])"
_RUN = re.compile(_SPACES + r"{2,}|(?! )" + _SPACES)
_HEREDOC_RUN = re.compile(r"(?:" + _SPACES + r"|(?<!\\)\\\n){2,}|(?! )" + _SPACES + r"|(?<!\\)\\\n")


def _strip_wrapped_quotes(text):
    """strip_quoted ends a quotation with its line. Where a line end counts as a blank, a quotation goes on to the
    end of its paragraph. The length and the line ends stay."""
    for opening, closing in (("`", "`"), ("“\"", "”\"")):
        out, end, since = [], 0, None
        for m in re.finditer(f"[{opening}{closing}]|{_BLANK_LINE}", text):
            if since is not None and m.group() in closing:
                out += [text[end:since], re.sub(r"[^\r\n]", _QUOTED, text[since:m.end()])]
                end, since = m.end(), None
            elif m.group() in opening:
                since = m.start() if since is None else since
            elif m.group() not in closing:
                since = None
        text = "".join(out) + text[end:]
    return text


def _fold(text, heredoc):
    """(folded, place): every run of blanks with at most one line end is one space; a blank line and the end of a
    heading stay. place(i) is where character i of `folded` stands in `text`. None: nothing to fold."""
    headings = {m.end() for m in _HEADING.finditer(text)}
    out, begins, shifts = [], [0], [0]
    size = end = 0
    for run in (_HEREDOC_RUN if heredoc else _RUN).finditer(text):
        blanks = run.group().replace("\\\n", "") if heredoc else run.group()
        line_ends = blanks.replace("\r\n", "\n").replace("\r", "\n").count("\n")
        if line_ends > 1 or (line_ends and run.start() + re.search(r"[\r\n]", run.group()).start() in headings):
            continue
        blank = " " if blanks else ""         # only backslashes and their line ends: the shell joins the words
        out += [text[end:run.start()], blank]
        size += run.start() - end + len(blank)
        end = run.end()
        begins.append(size)
        shifts.append(end - size)
    if not out:
        return None
    return "".join(out) + text[end:], lambda i: i + shifts[bisect.bisect_right(begins, i) - 1]


def _claims_beside_quotations(folded, claim_re):
    r"""(start, stop, limit) of each claim in a folded text; the pattern saw the text up to `limit`.

    To the pattern the place of a removed quotation is a blank, so a match can run over one. That is no claim, but
    the pattern may be content with less: what stands before, between and after the quotations in such a match is
    matched again, each for itself. For a claim found that way the text ends at the next quotation: `$` and `\b`
    match there, and a lookahead sees nothing behind it. The text does not begin at a quotation: a lookbehind and
    `\b` see the blank in its place and what stands before it, and `^` does not match there. A match that takes no
    quotation is found in the whole text, so its lookahead still sees past one, as it does on one line."""
    gaps = [m.span() for m in re.finditer(_QUOTED + "+", folded)] + [(len(folded), len(folded))]
    ends = [end for _, end in gaps]
    for m in claim_re.finditer(folded):
        start, stop = m.span()
        if _QUOTED not in m.group():
            if m.group():
                yield start, stop, len(folded)
            continue
        i = bisect.bisect_right(ends, start)
        while start < stop:
            limit, behind = gaps[i]
            for part in claim_re.finditer(folded, start, max(start, limit)):
                if part.start() >= stop:
                    break
                if part.group():
                    yield (*part.span(), limit)
            start, i = behind, i + 1


def _broken_claims(text, heredoc, claim_re, subj_re, non_subjects):
    """(claim, as written, clause, subjects, place) of each claim phrase that is one only when blanks are folded. Clause and
    subjects come from the text as it was written, where a line end is still a boundary, as for every other claim.
    Only if the break lies beside the phrase, where the pattern looks but takes nothing, do they come from the folded
    text: the line of the phrase alone would not show what it is about."""
    text = _strip_wrapped_quotes(text)
    folded = _fold(text, heredoc)
    if folded is None:
        return
    folded, place = folded
    read = {}
    for first, last, limit in _claims_beside_quotations(folded, claim_re):
        claim, start, end = folded[first:last], place(first), place(last - 1) + 1
        unfolded = claim_re.match(text, start, place(limit))
        if unfolded and unfolded.end() == end:
            continue                          # the pattern matches here without folding
        written = text[start:end]
        beside = written == claim
        if beside not in read:
            source = (folded if beside else text).replace(_QUOTED, " ")
            read[beside] = claim_clauses(source, subj_re, non_subjects, gap=r"\s+")
        clause, named = read[beside](first, last) if beside else read[beside](start, end)
        yield claim, written, clause.replace("\\\n", "") if heredoc else clause, named, (text, start, end)


def subjects(t, subj_re):
    out = {m.group(1).lower() for m in subj_re.finditer(t)}
    # A log/artifact FILENAME names its subject too: `tail worker3_run.log` verifies the
    # worker, but \bworker\b cannot match inside "worker3_run" (underscore is a word char).
    for m in re.finditer(r"(?<![\w.-])([\w.-]{1,200})\.(?:log|json|txt|out)\b", t):
        out.add(m.group(1).lower().split("_")[0])
    return out


def claim_subjects(text, subj_re, non_subjects, gap=" "):
    """Subjects named in a claim clause. An unknown noun in a RUNNING-type claim is an
    uncovered subject (the danger: "widgetsvc is still running" must not inherit an
    unrelated check). Completion-type prose is not widened this way."""
    out = subjects(text, subj_re)
    # Every word matches, with or without the rest: a word of many parts (`a-a-a`) is read once, not from each part.
    for m in re.finditer(
            r"\b([A-Za-z][\w.-]*)(\s+(?:job\s+|task\s+|service\s+)?"
            r"(?:is|are|has|have)\s+(?:still\s+)?(?:running|working|in" + gap + r"progress|pending)\b)?",
            text, re.I):
        candidate = m.group(1).removesuffix(".").lower()
        if m.group(2) and candidate not in non_subjects:
            out.add(candidate)
    return out


# A claim phrase that states a result needs a check that shows one (_credits). Which word states it:
_RESULT_WORD = re.compile(r"\b(?:pass(?:es|ed|ing)?|green|succe(?:ss(?:ful(?:ly)?)?|ed(?:s|ed|ing)?)|fail(?:s|ed|ing)?)\b", re.I)
_GAP = rf"(?:{_BLANK}+|{_BLANK}*\r?\n{_BLANK}*)"
# What may stand behind a comma there: up to three words or a clause with a word of its own at the start, and no second comma
# before the end of the sentence. "is passing, as before, its output on" and "is passing, one by one, the messages" go on.
_ASIDE = (rf"(?:(?:{_GAP}[^\s,;:!?()–—]+?){{1,3}}|{_GAP}(?:after|although|because|before|since|so(?!{_GAP}far)|though|until|when|whereas|which|while"
          rf"|with|without|(?:and|but){_GAP}(?:the|a|an|I|it|its|they|this|that|there|we|you|no|nothing))\b[^,\x1f]{{0,200}}?)"
          rf"(?:[.!;](?=\s|\Z)|{_BLANK}*(?:\Z|\||\r?\n{_BLANK}*[\r\n]))")
# What may stand behind that word if it is what the message says: "is passing again.", not "is passing messages on".
# Adverbs, and then the end of the clause or a word that begins another one. Any other word may be what is passed.
_SAYS_IT = re.compile(
    rf"[*_]*(?:{_GAP}[✅✔✓\ufe0f]+)?"
    rf"(?:{_GAP}[*_]*(?:again|now|right{_GAP}now|today|yesterday|already|currently|locally|here|everywhere|too|also|finally|cleanly|completely"
    rf"|consistently|reliably|so{_GAP}far|for{_GAP}now|as{_GAP}(?:well|expected|before)|once{_GAP}more|this{_GAP}time)(?![\w'’-])[*_]*){{0,3}}"
    rf"(?:[.!;:…]+[*_)\]'’”]*(?=\s|\Z)|,[*_]*(?={_ASIDE})|{_BLANK}*(?:\Z|[)\]|]|[–—](?![^.!?\n]{{0,200}}[–—])"
    rf"|{_BLANK}--?(?=\s)(?![^.!?\n]{{0,200}}\s--?\s)|\(\d[^()\n]{{0,80}}\)(?={_BLANK}*(?:[.!,;:|\r\n]|\Z))"
    rf"|\r?\n(?={_BLANK}*(?:[\r\n]|\Z|\||[-*+•·]\s|\d+[.)]\s|\#{{1,6}}\s)))"
    rf"|{_GAP}(?:after|although|because|before|since|though|until|when|whereas|while|with|without|in{_GAP}\d[\d.,]*{_BLANK}*(?:m?s|sec\w*|min\w*))\b"
    rf"|{_GAP}(?:and|but){_GAP}(?:the|a|an|I|it|its|they|this|that|there|we|you|is|are|was|has|have|can|no|nothing|ready)\b)", re.I)
# In front of it in the same clause: words that ask, plan or deny. A process list keeps the answer it gave there.
_DOES_NOT_SAY = re.compile(
    r"\b(?:whether|if|unless|should|would|could|might|may|must|will|cannot|expect|hope|assum(?:e|ing)|wait|make sure|be sure|not sure"
    r"|ensure|unclear|unknown|unsure)\b|\bcan['’]t\b|\b(?:when|whenever|once|until|till|as soon as)\b[^,]*\Z"
    r"|(?:\b(?:not|never|no|nobody|nothing|without)\b|n['’]t\b)(?!.*\b(?:and|but)\b)[^,]*\Z", re.I | re.S)
_CLAUSE_END = re.compile(r"[.;!?]\s|\s[–—]\s|\n\s*(?:\n|[-*+•·|#]|\d+[.)]\s)")


def _says_result(text, start, end):
    """Whether the phrase at text[start:end] says that something passed or failed. In doubt it does not: what a process
    list backed before, it backs then. TEXT has _QUOTED in the place of a quotation, which can be what is passed."""
    if not any(word.start() < end and _SAYS_IT.match(text, word.end()) for word in _RESULT_WORD.finditer(text, start, end + 20)):
        return False
    return _DOES_NOT_SAY.search(_CLAUSE_END.split(text[max(0, start - 200):start])[-1]) is None


def claim_clauses(txt, subj_re, non_subjects, gap=" "):
    """Return read(start, end): the CLAUSE containing the claim there, and its subjects. Not a
    fixed character window: a window binds subjects from ADJACENT sentences; a clause boundary
    (sentence end, semicolon, em-dash aside, bullet, newline) is where a claim's subject stops.

    A boundary is what this pattern finds, from the start of the text up to the claim, and from
    the claim on:   (?<=[.;!?])\\s+ | \\s+[—–]\\s+ | \\n+ | \\s+[·•]\\s+
    The pattern itself is not used: it tries every blank of a run, and every claim began again.
    Each boundary is a run of blanks, or lies in one, or joins two around a dash or bullet. So
    the runs are judged once, and a claim looks up its place among them."""
    lines = [m.start() for m in re.finditer("\n", txt)]
    starts, ends = [], []
    whole = []      # up to its end the run is a boundary: behind a sentence end, or the second one around a dash
    marked = []     # a dash or bullet follows, and then a blank: a boundary from any blank of the run on
    cut = [0]       # cut[i + 1]: where the last boundary up to run i ends
    second = False
    for m in re.finditer(r"\s+", txt):
        first, last = m.span()
        mark = txt[last:last + 1]
        starts.append(first)
        ends.append(last)
        whole.append(second or txt[max(first - 1, 0):first] in tuple(".;!?"))
        marked.append(mark in tuple("—–·•") and txt[last + 1:last + 2].isspace())
        line = lines[bisect.bisect_left(lines, last) - 1] if lines else -1
        cut.append(last if whole[-1] else line + 1 if first <= line < last else cut[-1])
        # Before a bullet, line ends are a boundary of their own, so a run of nothing else does not join.
        second = marked[-1] and not whole[-1] and (mark in tuple("—–") or m.group().strip("\n") != "")
    ahead = [None]  # ahead[i]: where the first boundary from run i on starts; built from the last run back
    for i in reversed(range(len(starts))):
        k = bisect.bisect_left(lines, starts[i])
        if marked[i] or txt[max(starts[i] - 1, 0):starts[i]] in tuple(".;!?"):
            ahead.append(starts[i])
        else:
            ahead.append(lines[k] if k < len(lines) and lines[k] < ends[i] else ahead[-1])
    ahead.reverse()

    def before(start):
        i = bisect.bisect_left(starts, start) - 1             # the last run that starts before the claim
        if i < 0:
            return 0
        stop = min(ends[i], start)                            # a claim can start inside a boundary, and cuts it
        if whole[i]:
            return stop
        k = bisect.bisect_left(lines, stop) - 1
        return lines[k] + 1 if k >= 0 and lines[k] >= starts[i] else cut[i]

    def behind(end):
        i = bisect.bisect_right(ends, end)                    # the first run that ends behind the claim
        if i < len(starts) and starts[i] < end:
            if marked[i]:
                return end
            k = bisect.bisect_left(lines, end)
            if k < len(lines) and lines[k] < ends[i]:
                return lines[k]
            i += 1
        return ahead[i]

    seen = clause = named = None

    def read(start, end):
        nonlocal seen, clause, named
        place = before(start), behind(end)
        if seen != place:                     # a clause with many claims is read once
            seen, (begin, stop) = place, place
            clause = txt[begin:stop]
            named = claim_subjects(clause, subj_re, non_subjects, gap)
            if not named:                     # nobody named: the next clause may say who
                clause = txt[begin:None if stop is None else behind(stop + 1)]
                named = claim_subjects(clause, subj_re, non_subjects, gap)
        return clause, named

    return read


_FILTER_HEAD = re.compile(r"^\s*(?:/\S*/)?(?:grep|egrep|fgrep|rgrep|rg|awk|gawk|sed)\b")
_NON_OBSERVING = {"--help", "--version", "-V"}


_CMD_KEYWORDS = {"then", "do", "else", "elif", "if", "while", "until", "time"}


def _cmd_pos(cmd, j, start):
    """True when index j begins a command word: the group's first word, or the first word after
    `;`, `|`, `&`, `(`, a newline or a backtick — `echo case x` is an argument, not a `case`."""
    k = j - 1
    while True:
        while k >= start and cmd[k] in " \t":
            k -= 1
        if k < start or cmd[k] in ";|&(\n`{!":
            return True
        end = k + 1
        while k >= start and (cmd[k].isalnum() or cmd[k] == "_"):
            k -= 1
        # Walk back through command keywords only (`echo then case x` is three arguments).
        if cmd[k + 1:end] not in _CMD_KEYWORDS:
            return False


def _array_open(cmd, i):
    """`name=(` / `name+=(` / `name[k]=(` opens an array value; `${x:=(}` does not."""
    return cmd[i - 1] == "=" and re.search(r"(?:^|[\s;|&(])[A-Za-z_]\w*(?:\[[^\]\n]*\])?\+?=$", cmd[max(0, i - 200):i]) is not None


def _group_end(cmd, i):
    """Index just past the `$( … )`, `( … )`, `<( … )`, `a=( … )` or backtick group starting at i —
    nesting, quotes and a `case` arm's `)` respected; an unclosed group runs to the end (total,
    never raises)."""
    n = len(cmd)
    if cmd[i] == "`":
        j = i + 1
        while j < n:
            if cmd[j] == "\\":
                j += 2
                continue
            if cmd[j] == "`":
                return j + 1
            j += 1
        return n
    depth = 0
    quote = None
    case_depth = 0   # inside `case … esac` a pattern's `)` closes nothing
    cpar = 0         # parens opened inside that case body
    j = i
    while j < n:
        ch = cmd[j]
        if quote:
            if ch == "\\" and quote == '"':
                j += 2
                continue
            if ch == quote:
                quote = None
            j += 1
            continue
        if ch == "\\":
            j += 2
            continue
        if ch in "'\"":
            quote = ch
        elif ch == "(":
            if case_depth:
                cpar += 1
            else:
                depth += 1
        elif ch == ")":
            if case_depth:
                if cpar:
                    cpar -= 1
            else:
                depth -= 1
                if depth == 0:
                    return j + 1
        elif ch == "#" and cmd[j - 1] in " \t\n;|&(":   # a comment starts at a word start
            j = cmd.find("\n", j)   # a comment runs to the end of its line; `)` inside it closes nothing
            if j < 0:
                return n
            continue
        elif ch in "ce":
            # Check the word before looking back, or every c in a long word reads its prefix.
            word, after = cmd[j:j + 4], cmd[j + 4:j + 5]
            if word == "case" and after in (" ", "\t", "\n") and _cmd_pos(cmd, j, i + 1):
                case_depth += 1
            elif word == "esac" and case_depth and after in ("", " ", "\t", "\n", ";", ")", "&", "|") and _cmd_pos(cmd, j, i + 1):
                case_depth -= 1
        j += 1
    return n


def split_shell(cmd, statements=True):
    """Split a shell command on UNQUOTED operators. Total: never raises.

    statements=True  cuts at the list operators  ;  &  &&  ||  newline
    statements=False cuts at the pipeline operators  |  |&
    Single and double quotes, backslash escapes and # comments are tracked, so a
    separator inside quotes does not split and a comment cannot name a subject.
    `2>&1`, `>&2`, `&>f`, `<&0` are redirections, not list operators.
    A `$( … )` command substitution, a `( … )` subshell and a backtick group are copied
    verbatim as part of the statement they sit in — a `;` inside one never starts a
    statement, so `echo $(true; pgrep x)` cannot credit `x` (it used to). Nothing inside
    such a group is credited: a probe run that way blocks, and the fix is to run it
    plainly. Heredoc bodies are not split here either: callers remove them first
    (`without_heredoc_bodies`), because a body left in place CAN grant a credit.
    An unclosed quote runs to the end of the string; nothing is raised."""
    if not isinstance(cmd, str):
        return []
    parts, buf = [], []
    quote = None
    word_start = True
    i, n = 0, len(cmd)
    while i < n:
        ch = cmd[i]
        if quote == "'":
            buf.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if quote == '"':
            if ch == "\\" and i + 1 < n:
                buf.append(ch); buf.append(cmd[i + 1]); i += 2
                continue
            buf.append(ch)
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch == "\\":
            buf.append(ch)
            if i + 1 < n:
                buf.append(cmd[i + 1])
            i += 2
            word_start = False
            continue
        if ch in "'\"":
            quote = ch; buf.append(ch); i += 1; word_start = False
            continue
        if ch == "#" and word_start:
            j = cmd.find("\n", i)
            i = n if j < 0 else j
            continue
        if cmd.startswith("$(", i) or (ch == "(" and (word_start or cmd[i - 1] in "<>" or _array_open(cmd, i))) or ch == "`":
            # A command substitution, a subshell or a backtick group is ONE word to the outer
            # list: `echo $(true; pgrep x)` must not yield a statement that starts with `pgrep`.
            # Nothing inside is credited (the spec says so); the group is copied verbatim.
            j = _group_end(cmd, i)
            buf.append(cmd[i:j])
            i = j
            word_start = False
            continue
        two = cmd[i:i + 2]
        if statements:
            if (two == "|&" and not (buf and buf[-1] == ">")
                    and cmd[i + 2:i + 3] != "&"):
                buf.append(two); i += 2; word_start = True
                continue
            if two in ("&&", "||"):
                parts.append("".join(buf)); buf = []; i += 2; word_start = True
                continue
            if ch in ";\n":
                parts.append("".join(buf)); buf = []; i += 1; word_start = True
                continue
            if ch == "&":
                prev = cmd[i - 1] if i else ""
                nxt = cmd[i + 1] if i + 1 < n else ""
                if prev in "<>" or nxt == ">":
                    buf.append(ch); i += 1; word_start = False
                    continue
                parts.append("".join(buf)); buf = []; i += 1; word_start = True
                continue
        else:
            if two == "||":
                buf.append(two); i += 2; word_start = False
                continue
            if ch == "|" and buf and buf[-1] == ">":   # `>|` is a redirect, not a pipe
                buf.append(ch)
                i += 1
                word_start = False
                continue
            if two == "|&":
                parts.append("".join(buf)); buf = []; i += 2; word_start = True
                continue
            if ch == "|":
                parts.append("".join(buf)); buf = []; i += 1; word_start = True
                continue
        buf.append(ch)
        word_start = ch.isspace()
        i += 1
    parts.append("".join(buf))
    return [p for p in (x.strip() for x in parts) if p]


def _non_observing(stage):
    """A stage carrying --help/--version/-V (quoted or not) observes nothing."""
    return bool(_NON_OBSERVING & {_unquote(w) for w in _WORD_RE.findall(stage)})


def _blank_groups(text):
    """`$( … )`, `( … )` and backtick groups replaced by a placeholder, quotes respected — so
    `x=$(true; pgrep a)` cannot read as an assignment followed by a probe, and nothing inside a
    group is ever credited."""
    out = []
    quote = None
    word_start = True
    i, n = 0, len(text)
    while i < n:
        ch = text[i]
        if quote:
            if quote == '"' and ch == "\\" and i + 1 < n:
                out.append(text[i:i + 2])
                i += 2
                continue
            if ch == quote:
                quote = None
            out.append(ch)
            i += 1
            continue
        if ch == "\\":
            out.append(text[i:i + 2])
            i += 2
            word_start = False
            continue
        if ch in "'\"":
            quote = ch
            out.append(ch)
            i += 1
            word_start = False
            continue
        if text.startswith("$(", i) or (ch == "(" and (word_start or text[i - 1] in "<>" or _array_open(text, i))) or ch == "`":
            j = _group_end(text, i)
            out.append("_GROUP_")
            i = j
            word_start = False
            continue
        out.append(ch)
        word_start = ch.isspace() or ch in ";&|"
        i += 1
    return "".join(out)


def measurement_subjects(tool_input, measurement_re, subj_re):
    """Legacy lexical candidate subjects, or None if no measurement is recognized. A candidate unit starts with a verification-command stage and includes its contiguous observing grep/rg/awk/sed filters. This helper uses statement and pipeline splitting, including unquoted, unescaped |&, and unions candidates across statements; its result is not runtime evidence credit. A stage carrying --help/--version observes nothing and is not a candidate measurement. Runtime status eligibility uses a separate structured view. Any exception returns None; this lexical helper remains total."""
    try:
        command = tool_input.get("command") if isinstance(tool_input, dict) else None
        if not isinstance(command, str):
            return None
        credited, found = set(), False
        if "<<" in command:
            command = without_heredoc_bodies(command)   # a body is data, never a probe (arm H8)
        for stmt in split_shell(command, statements=True):
            stages = split_shell(stmt, statements=False)
            i = 0
            while i < len(stages):
                stage = _blank_groups(stages[i])
                i += 1
                if not measurement_re.search(stage) or _non_observing(stage):
                    continue
                found = True
                credited |= subjects(stage, subj_re)
                while i < len(stages) and _FILTER_HEAD.search(stages[i]) and not _non_observing(stages[i]):
                    credited |= subjects(_blank_groups(stages[i]), subj_re)
                    i += 1
        return credited if found else None
    except Exception:
        return None


# The legacy splitter also serves file extraction. Keep status parsing separate.
_RESERVED_HEADS = frozenset("if then elif else fi for while until do done case esac { } !".split())
_INDEX_ASSIGNMENT = re.compile(r"[A-Za-z_]\w*\[(?=[^][\n]*\]\+?=)")


def _status_view(command, groups=None):
    """Bounded outer-shell view. Only for a shell string, collect stages inside groups to check for starts."""
    parts, buf = [], []
    quote, word_start, valid = None, True, True
    stack, closing, data, cases, quoted_parameter = [], None, False, 0, False
    with_sentinel = None
    i, n = 0, len(command)
    while i < n:
        ch = command[i]
        if groups is not None and quote in (None, '"'):
            # A substitution opens a fresh command even in double quotes or inside data.
            # Keep only a placeholder in its parent, so no group earns credit there.
            if not quote and closing and not cases and command.startswith(closing, i):
                if closing == "}":
                    buf.append(ch)
                elif not data and buf:
                    groups.append(("".join(buf).strip(), None))
                i += len(closing)
                buf, quote, closing, data, cases, quoted_parameter = stack.pop()
                word_start = False
                continue
            end, literal, width = None, False, 1
            if not quote and not quoted_parameter and command.startswith("$'", i):
                quote = "$'"; buf.append(quote); i += 2; word_start = False
                continue
            if command.startswith("${", i):
                end, literal, width = "}", True, 2
            elif command.startswith("$[", i):
                end, literal, width = "]", True, 2
            elif not quote and not data and word_start and (index := _INDEX_ASSIGNMENT.match(command, i)):
                end, literal, width = "]", True, len(index[0])
            elif command.startswith("$((", i) or (not quote and word_start and command.startswith("((", i)):
                end, literal, width = "))", True, 3 if ch == "$" else 2
            elif command.startswith("$(", i) or (not quote and command.startswith(("<(", ">("), i)):
                end, width = ")", 2
            elif ch == "`":
                end = "`"
            elif not quote and ch == "(" and closing != "}":
                literal = data or _array_open(command, i)
                if word_start or literal:
                    end = ")"
            if end:
                # A parameter can still name a subject of a waited check.
                buf.append("${" if end == "}" else "_GROUP_")
                stack.append((buf, quote, closing, data, cases, quoted_parameter))
                quoted_parameter = end == "}" and (quote == '"' or quoted_parameter)
                if end != "}":
                    buf = []
                quote, closing, data, cases = None, end, literal, 0
                i += width
                word_start = True
                continue
            if not quote and not data and closing == ")" and ch in "ce":
                # As in _group_end, a case pattern's ')' does not end the group.
                if command.startswith("case", i) and command[i + 4:i + 5].isspace() and _cmd_pos(command, i, 0):
                    cases += 1
                elif cases and command.startswith("esac", i) and command[i + 4:i + 5] in " \t\n;)&|" and _cmd_pos(command, i, 0):
                    cases -= 1
        if quote:
            if quote != "'" and ch == "\\" and i + 1 < n:
                buf.append(command[i:i + 2]); i += 2
                continue
            buf.append(ch)
            if ch == quote[-1]:
                quote = None
            i += 1
            continue
        if ch == "\\":
            if i + 1 == n:
                valid = False
            elif command[i + 1] == "\n":
                i += 2
                continue
            buf.append(command[i:i + 2]); i += 2; word_start = False
            continue
        if ch == '"' or ch == "'" and not quoted_parameter:
            quote = ch; buf.append(ch); i += 1; word_start = False
            continue
        if ch == "#" and word_start and closing not in ("}", "))", "]"):
            end = command.find("\n", i)
            i = n if end < 0 else end
            continue
        if data:
            if closing == "}":
                buf.append(ch)
            word_start = ch.isspace()
            i += 1
            continue
        if groups is None and (command.startswith("$(", i) or (ch == "(" and (
                word_start or command[i - 1] in "<>" or _array_open(command, i))) or ch == "`"):
            # A sentinel distinguishes a group closed at EOF from an unclosed group.
            if with_sentinel is None:
                with_sentinel = command + "\n"
            end = _group_end(with_sentinel, i)
            if end > n:
                valid = False
            buf.append(command[i:min(end, n)])
            i = min(end, n); word_start = False
            continue
        prev = command[i - 1] if i else ""
        if groups is not None and ch in "&|":
            # A continued line can split a two-character operator. Quotes and comments were read above.
            prev = buf[-1] if buf else ""
            while command.startswith("\\\n", i + 1):
                i += 2
        nxt = command[i + 1:i + 2]
        two = ch + nxt
        op = None
        if ch == "|" and prev == ">":
            pass  # >| is redirection
        elif two in ("&&", "||", "|&"):
            op = two
        elif ch in ";\n|":
            op = ch
        elif ch == "&" and not (prev in ("<", ">") or nxt == ">"):
            op = ch
        if op:
            raw = "".join(buf).strip()
            if stack:
                if raw:
                    groups.append((raw, op))
            elif not raw:
                pending = parts[-1][1] if parts else None
                if op == "\n" and pending in ("&&", "||", "|", "|&"):
                    buf = []; i += 1; word_start = True
                    continue
                if op != "\n" or pending in ("&&", "||", "|", "|&"):
                    valid = False
            else:
                parts.append((raw, op))
            buf = []; i += len(op); word_start = True
            continue
        buf.append(ch); word_start = ch.isspace(); i += 1
    raw = "".join(buf).strip()
    if stack:
        valid = False
        if raw and not data:
            groups.append((raw, None))
    elif raw:
        parts.append((raw, None))
    elif parts and parts[-1][1] in ("&&", "||", "|", "|&"):
        valid = False
    if quote:
        valid = False
    statements, chains, stages = [], [], []
    chain_id, leading = 0, None
    has_reserved_head = False
    for raw, op in parts:
        head = re.match(r"([A-Za-z_][A-Za-z0-9_]*|[{}!])(?=$|[\s();&|<>])", raw)
        token = head.group(1) if head else None
        # Matching raw bytes preserves quoted/escaped head provenance.
        if token in _RESERVED_HEADS:
            has_reserved_head = True
        stages.append(dict(raw=raw, following_pipe=op if op in ("|", "|&") else None,
                           first_token=token))
        if op in ("|", "|&"):
            continue
        if len(chains) == chain_id:
            chains.append(dict(statement_indexes=[], operators=set(), asynchronous=False))
        chains[chain_id]["statement_indexes"].append(len(statements))
        statements.append(dict(raw=" ".join(s["raw"] for s in stages), leading_operator=leading,
                               trailing_operator=op, stages=stages, chain_id=chain_id))
        stages = []
        if op in ("&&", "||"):
            chains[chain_id]["operators"].add(op)
        else:
            chains[chain_id]["asynchronous"] = op == "&"
            chain_id += 1
        leading = op
    if stages:  # a dangling pipe still has a stage, but cannot establish status
        valid = False
    return dict(statements=statements, chains=chains, valid=valid,
                has_reserved_head=has_reserved_head)


# A check that shows a result earns each subject twice: under its name, and under its name with this in front. A phrase that
# states a result asks for the second one. Both are earned, taken back and withheld by the same rules.
_RESULT = "result\0"


def _credits(names):
    return {*names, *(_RESULT + name for name in names)}


def _waited(string, measurement_re, subj_re):
    """Credit the shell waits for, or None if no start was found. The rule is the one for the call itself: what stands in
    front of a `&` was started and has no status, whatever follows it (`wait` by itself ends with 0, `disown`) and
    whatever it is started with (`nohup`, a group in parentheses). Beside it only a verification command names what it
    checks, not an `echo` or a look into a log; a process list shows no result; nothing in a group counts, nor in a
    string with `if` or the like. A string in the string is read in the same way."""
    if not string or "&" not in string:
        return None
    if "<<" in string:
        string = without_heredoc_bodies(string)
    groups, waited = [], set()
    view = _status_view(string, groups)
    # Even an incomplete list can show a command ending in '&'. Only a readable
    # list can establish which other checks the shell waited for.
    started = any(chain["asynchronous"] for chain in view["chains"]) or any(
        op == "&" or "&" in raw and measurement_re.search(raw) and
        _waited(_shell_string(raw), measurement_re, subj_re) is not None for raw, op in groups)
    for chain in view["chains"]:
        if chain["asynchronous"]:
            continue
        for index in chain["statement_indexes"]:
            for inner in view["statements"][index]["stages"]:
                raw = inner["raw"]
                if measurement_re.search(raw) and not _non_observing(raw):
                    nested = _waited(_shell_string(raw), measurement_re, subj_re)
                    started = started or nested is not None
                    if not view["valid"] or view["has_reserved_head"] or "||" in chain["operators"]:
                        continue  # A nested start still counts, but the check may never have run.
                    names = subjects(raw, subj_re)
                    credit = names if _lists_processes(raw) else _credits(names)
                    waited |= credit if nested is None else credit & nested
    return waited if started else None


def _runtime_candidates(tool_input, measurement_re, subj_re):
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if not isinstance(command, str):
        return None, []
    view = _status_view(without_heredoc_bodies(command) if "<<" in command else command)
    candidates = []
    for index, statement in enumerate(view["statements"]):
        stages = statement["stages"]
        i = 0
        while i < len(stages):
            first = i
            raw = _blank_groups(stages[i]["raw"])
            i += 1
            if not measurement_re.search(raw) or _non_observing(raw):
                continue
            named = _names(raw, subj_re)
            while i < len(stages) and _FILTER_HEAD.search(stages[i]["raw"]) and not _non_observing(stages[i]["raw"]):
                named |= subjects(_blank_groups(stages[i]["raw"]), subj_re)
                i += 1
            tested = _tested(raw, named)
            listed = _lists_processes(raw) and all(_shows_no_more(stage["raw"]) for stage in stages[first + 1:i])
            shown = (lambda names: names) if listed else _credits
            waited = _waited(_shell_string(raw), measurement_re, subj_re)
            started = set() if waited is None else shown(named) - waited
            candidates.append(dict(names=named, subjects=shown(named), tested=shown(tested), started=started,
                                   statement_index=index, first_stage=first,
                                   last_filter_stage=i - 1, chain_id=statement["chain_id"]))
    return view, candidates


_EXIT1_LIVENESS_PROBES = ("pgrep", "ps")
_EXIT1_LIVENESS_HEAD = re.compile(
    r"^\s*(?:[A-Za-z_]\w*=\S+\s+)*(?:/\S*/)?(?:"
    + "|".join(re.escape(name) for name in _EXIT1_LIVENESS_PROBES) + r")(?=$|\s)", re.I)


def _exit1_liveness_candidate(statement, candidate):
    raw = statement["stages"][candidate["first_stage"]]["raw"]
    return bool(_EXIT1_LIVENESS_HEAD.search(_blank_groups(raw)))


# What a write takes back is the credit of a test run. The built-in verification commands, `pgrep` and `ps` observe
# processes and services, so they are none, whatever they name. Any other command is one if it reads like one.
_BUILT_IN_PROBE = _compile_pattern(DEFAULT_CONFIG, "verification_commands")
_TEST_WORD = (r"(?:[^\s=]*(?<!la)(?<!con)(?<!at)tests?(?![a-z])"
              r"|(?:[^\s=]*[^a-z\s=])?(?:suites?|r?specs?|tox|nox|jest|mocha|karma|cypress|phpunit|bats)(?![a-z]))")
# Commands that search, print or look something up. The word after one is a pattern, a file or a host: `grep test a.log`
# runs no tests. A command that can start another one (ssh, find) is not here, nor is one that is not known: a write
# then takes the credit back, which asks for one check too many and never for one too few.
_NO_RUNNER = (r"[\s({\"'\\]*(?:[a-z]?grep|rg|ag|ack|look|[gmn]?awk|sed|jq|yq|cat|tac|bat|less|more|head|tail|cut|sort|uniq|tr|wc|nl|strings"
              r"|diff|cmp|comm|ls|stat|file|du|readlink|realpath|basename|dirname|which|type|whereis|man|echo|printf|test"
              r"|curl|wget|ping|dig|host|nslookup|nc|lsof|pidof|journalctl)[\"']?\s")
_TEST_RUN = re.compile(
    r"(?!test\s)" + _TEST_WORD                            # pytest, ctest, ./run_tests.sh; `test -f x` is no test run
    + r"|(?:\S*/)?(?:(?:ba|da|z)?sh|python[\d.]*|node|npx|bunx|uvx?|poetry|pipenv|pdm|hatch|bundle|coverage)\s+"
      r"(?:(?:run|exec|-\S+)\s+)*" + _TEST_WORD           # python3 -m pytest, uv run pytest, bash scripts/test.sh
    + r"|(?!" + _NO_RUNNER + r")\S+\s+(?:run\s+)?(?:nex)?tests?(?=[:\s]|$)"      # npm test, go test, npm run test:unit
      r"|(?:g?make|\S*gradlew?)\s+check(?=\s|$)", re.I)
_TEST_SUBJECT = re.compile(r"(?:^|[-_./])(?:suites?|tests|specs)$|^(?:test|spec)$")    # `api-test` can be a service


# Commands that only start another one: which of their options have a value as a word of its own, and how many words
# come before the command.
_STARTERS = {"env": (("-u", "--unset", "-C", "--chdir"), 0), "timeout": (("-s", "--signal", "-k", "--kill-after"), 1)}
# The same for the options of an interpreter: python3 -W ignore, bash -euo pipefail.
_VALUED = re.compile(r"python[\d.]* -[A-Za-z]*[WX]|(?:ba|da|z)?sh -[A-Za-z]*[oO]")


# The shell's own check of a file or a string. `./test` is a program of somebody's own.
_SHELL_TEST = {"test", "[", "[[", "/bin/test", "/usr/bin/test", "/bin/[", "/usr/bin/["}


def _started(stage):
    """The words of the command without what only says how it is started."""
    words, i = _WORD_RE.findall(stage), 0
    while i < len(words):
        name = words[i].rsplit("/", 1)[-1]
        if name in _STARTERS:
            valued, before = _STARTERS[name]
            i += 1
            while i < len(words) and words[i].startswith("-"):
                i += 2 if words[i] in valued else 1
            i += before
        elif re.match(r"[A-Za-z_]\w*=", words[i]):
            i += 1
        else:
            break
    return words[i:]


def _command_lines(stage):
    """The command as it stands, and then without what only says how it is started."""
    yield re.sub(r"^\s*(?:[A-Za-z_]\w*=\S+\s+)*(?:/\S*/)?", "", stage)
    words = _started(stage)
    if not words:
        return
    line, rest, k = [re.sub(r"^/\S*/", "", words[0])], words[1:], 0
    name = words[0].rsplit("/", 1)[-1]
    while k < len(rest) and rest[k].startswith("-"):
        line.append(rest[k])
        k += 2 if _VALUED.fullmatch(f"{name} {rest[k]}") else 1
    line = " ".join(line + rest[k:])
    if not any(probe.search(line) for probe in (_BUILT_IN_PROBE, _EXIT1_LIVENESS_HEAD, _FILTER_HEAD)):
        yield line


def _is_shell_test(command):
    words = _started(command)
    return bool(words) and _unquote(words[0]) in _SHELL_TEST


def _shell_word(stage):
    """The word that holds the commands which a shell is given as one string, as in `bash -c "test -f x"`, else None."""
    words, k, found = _started(stage), 1, False
    name = _unquote(words[0]).rsplit("/", 1)[-1] if words else ""
    if not re.fullmatch(r"(?:ba|da|z)?sh", name):
        return None
    while k < len(words) and words[k].startswith("-"):
        found = found or re.match(r"-[A-Za-z]*c", words[k]) is not None
        k += 2 if _VALUED.fullmatch(f"{name} {words[k]}") else 1
    return words[k] if found and k < len(words) else None


def _shell_string(stage):
    """These commands without the quotes around them, else None."""
    word = _shell_word(stage)
    return None if word is None else _unquote(word).lstrip("$")


_LEADING = re.compile(r"^(?:[\s!{}]|(?:if|then|elif|else|while|until|do|time)\s|(?:fi|done)(?=\s|$))+")
# What stands behind these is text: they print it, keep it or drop it, and look at nothing.
_SAYS = re.compile(r"(?:echo|printf|export|readonly|set|unset|true|false|:)(?=\s|$)")
# A substitution, or what has to be read as one first so that none is seen in it: an escape, a quoted text.
_SUBSTITUTION = re.compile(r"""\\.|\$'(?:\\.|[^'\\])*'|'[^']*'|"((?:\\.|[^"\\])*)"|(\$\(|`|[<>]\()""", re.S)
_IN_QUOTES = re.compile(r"\\.|(\$\(|`)", re.S)


def _pieces(string):
    """The commands in the string of a shell. Quoted text stays in its command, and so does a group in parentheses."""
    pieces = (_LEADING.sub("", stage) for statement in split_shell(string) for stage in split_shell(statement, statements=False))
    return [piece for piece in pieces if piece.strip()]


def _runs_inside(command):
    """Whether a substitution runs in it. An escaped one does not, nor one in single quotes."""
    return any(found[2] or found[1] and any(inner[1] for inner in _IN_QUOTES.finditer(found[1]))
               for found in _SUBSTITUTION.finditer(command))


def _only_says(stage):
    """Whether STAGE gives a shell a string in which nothing runs but the shell's own test, `cd` and what only says
    something. Any other command may be a check or may run what it is given, so the answer is no if there is one."""
    string = _shell_string(stage)
    return string is not None and not _runs_inside(stage) and all(
        _only_says(piece) or not _runs_inside(piece) and (_looks(piece) or _SAYS.match(piece) is not None)
        for piece in _pieces(string))


# What stands behind a process list and shows no more than the list: it leaves out a part, counts, or copies. For each the
# letters of its options that have a value, and whether its first word is a pattern or a program. `tr` and `tee` read no file.
_SHOWS_NO_MORE = {**dict.fromkeys(("grep", "egrep", "fgrep"), ("efmABC", True)), "rg": ("efmABCgtTjMEr", True), "sed": ("efl", True),
                  **dict.fromkeys(("awk", "gawk"), ("eFfv", True)), "head": ("cn", False), "tail": ("cns", False), "wc": ("", False),
                  "sort": ("koStT", False), "uniq": ("fsw", False), "cut": ("bcdf", False), "cat": ("", False), "tr": None, "tee": None}


def _shows_no_more(stage):
    """Whether a stage behind a process list shows no more than the list. Not if it reads a file of its own, as in
    `| tail -n 1 suite.log`, or if that cannot be told."""
    stage = _blank_groups(stage)
    name, words, _, _ = _stage_head(stage)
    if name not in _SHOWS_NO_MORE or re.search(r"<|>_GROUP_", re.sub(r"'[^']*'|\"[^\"]*\"", "", stage)):
        return False
    if _SHOWS_NO_MORE[name] is None:
        return True
    (valued, pattern), files, k = _SHOWS_NO_MORE[name], 0, 0
    while k < len(words):
        word, k = words[k], k + 1
        if word.startswith("--"):
            if re.match(r"--(?:files0-from|(?:dereference-)?recursive|directories)", word):
                return False
            pattern = pattern and not re.match(r"--(?:regexp|expression|file|source)=", word)
            k += not _SHOWS_NO_MORE[name][1] and "=" not in word and "".join(words[k:k + 1]).isdigit()      # tail --lines 1
        elif word.startswith("-") and word != "-":
            if name.endswith("grep") and re.match(r"-[a-zA-Z]*[rRd]", word):
                return False
            found = re.search(f"[{valued}]", word) if valued else None
            pattern = pattern and not (found and found[0] in "ef")
            k += found is not None and found.end() == len(word)      # the value is the next word
        else:
            files += word != "-"
    return files <= pattern


def _lists_processes(stage):
    """Whether it only lists processes, also in the string of a shell. That shows what runs, and never how it ended. A string
    with any other command in it may show more, so the answer is no then."""
    string = _shell_string(stage)
    if string is None:
        return _stage_head(stage)[0] in _EXIT1_LIVENESS_PROBES
    lists = False
    for statement in split_shell(string) if re.search(r"\b(?:pgrep|ps)\b", string) else ():
        first, *behind = [_LEADING.sub("", _blank_groups(part)) for part in split_shell(statement, statements=False)] or [""]
        if _lists_processes(first) and all(map(_shows_no_more, behind)):
            lists = True
        elif first and (behind or _runs_inside(statement) or not (_SAYS.match(first) or re.match(r"cd(?=\s|$)", first))):
            return False
    return lists


def _looks(command):
    """Whether it looks at a file or a folder: the shell's own test, or `cd`."""
    return _is_shell_test(command) or re.match(r"cd(?=\s|$)", command) is not None


def _names(stage, subj_re):
    """The subjects that a stage names. If the string of a shell only says something, only the files and folders that it
    looks at name one (`test -f suite.pid`, `cd suite`), and of these no quoted word that holds a `;` or the like:
    not `test -z x && echo "pytest suite"`, `export A="pytest suite"` or `test -f 'x; pytest suite'`."""
    if not _only_says(stage):
        return subjects(stage, subj_re)
    named = subjects(stage.replace(_shell_word(stage), " ", 1), subj_re)
    for piece in _pieces(_shell_string(stage)):
        if _looks(piece):
            piece = " ".join(w for w in _WORD_RE.findall(piece) if not (re.search("['\"]", w) and re.search(r"[;&|\n]", w)))
        if not _SAYS.match(piece):
            named |= _names(piece, subj_re)
    return named


def _commands(stage):
    """The stage itself, or each command in the string of a shell if that begins with the shell's own test. Any other
    string is left closed: how it begins says whether it is a test run, as before. If the string only says something,
    what it says is left out. In any other, text in quotes may be a command: `test -d x && ssh host "cd a; pytest"`."""
    string = _shell_string(stage)
    if string is None or not _is_shell_test(string.lstrip(" \t\n({!")):
        return [stage]
    pieces = ([piece for piece in _pieces(string) if not _SAYS.match(piece)] if _only_says(stage) else
              (_LEADING.sub("", part) for part in re.split(r"[;&|\n(){}`]", string)))
    return [command for piece in pieces if piece for command in _commands(piece)]


def _runner(command):
    """The word that makes a command a test run, without its folder: `pytest` for `.venv/bin/python -m pytest suite`,
    `test` for `npm test`; None for any other command. A word behind it (`make check LABEL=pytest`) says nothing."""
    for line in _command_lines(command):
        if found := _TEST_RUN.match(line):
            word = found[0].split()[-1] + re.match(r"\S*", line[found.end():])[0]
            return _unquote(word).rsplit("/", 1)[-1]
    return None


def _runs_tests(commands):
    return any(_runner(command) is not None for command in commands)


def _tested(stage, named):
    """The subjects a probe credits as a test run: all of them if the command runs tests, else those that are
    themselves a suite, for a runner under a name of its own. The shell's own `test` and `[` are no test run."""
    if _BUILT_IN_PROBE.search(stage) or _EXIT1_LIVENESS_HEAD.search(stage):
        return set()
    commands = [command for command in _commands(stage) if not _is_shell_test(command)]
    if _runs_tests(commands):
        return set(named)
    return {subject for subject in named if _TEST_SUBJECT.search(subject)
            and (commands == [stage] or any(subject in command.lower() for command in commands))}


def _status_credit(view, candidates, exit1, positions=None):
    """Return subjects earned by a liveness check, those earned by a test run only, and causes of qualifying
    status-only withholds."""
    earned, tested, withheld = set(), set(), {}
    if view is None or not view["valid"] or view["has_reserved_head"]:
        return earned, tested, withheld
    for candidate in candidates:
        statement = view["statements"][candidate["statement_index"]]
        chain = view["chains"][candidate["chain_id"]]
        cause = None
        if chain["asynchronous"]:
            cause = "background"
        elif "||" in chain["operators"]:
            cause = "or"
        elif candidate["chain_id"] != view["statements"][-1]["chain_id"]:
            cause = "later"
        elif candidate["last_filter_stage"] != len(statement["stages"]) - 1:
            cause = "later"
        if exit1 and "&&" in chain["operators"]:
            continue  # execution is uncertain; do not invent a later-command explanation
        if cause is None:
            if not exit1 or _exit1_liveness_candidate(statement, candidate):
                live = candidate["subjects"] - candidate["tested"] - candidate["started"]
                earned |= live
                if positions is not None:
                    positions.update(dict.fromkeys(live, candidate["statement_index"]))
                tested |= candidate["tested"] - candidate["started"]
            # Started with `&` in the string of a shell: no status, as for a chain of the call that ends with `&`.
            withheld.update(dict.fromkeys(candidate["started"], "background"))
        else:
            for subject in candidate["subjects"]:
                if withheld.get(subject) != "background":
                    withheld[subject] = cause
    return earned, tested - earned, withheld


# Commands that stand beside a test run in an `&&` chain and do not fail; `cd` does, and then the shell says so.
_BESIDE = re.compile(r"(cd|echo|export|readonly|set|unset|true|:)(?=\s|$)")
_SHELL_ERROR = re.compile(r"^(?:\S*/)?(?:(?:ba|da|z)?sh|\(eval\)):(?: ?cd:| ?(?:-c: |eval: )?(?:line )?\d+:(.*(?:syntax|parse) error)?)",
                          re.M | re.I)
# Or one of the builtins above names itself in it: `bash: export: 'A-B=1': not a valid identifier`, `zsh:export:1: ...`.
_SHELL_NAME = r"^(?:\S*/)?(?:(?:ba|da|z)?sh|\(eval\)): ?(?:-c: |eval: )?(?:(?:line )?\d+: ?)?"
_BUILTIN_ERROR = re.compile(_SHELL_NAME + r"(cd|echo|export|readonly|set|unset):(?:\d+:)?(.*)", re.M)
# Of a variable that is read only most shells name just the variable: `bash: line 1: X: readonly variable`.
_READ_ONLY = re.compile(_SHELL_NAME + r"(?:(\w+): readonly variable|read-only variable: (\w+))\r?$", re.M)
_OF_VARIABLES = ("export", "readonly", "unset")
_FAILED_COUNT = re.compile(r"\b[1-9]\d* (?:tests? )?(?:failed|failing|failures?|errors?)\b|\b(?:failures|errors)=[1-9]", re.I)
# A line of the short summary; `ERROR    root:a.py:3 text` is a line of a log.
_FAILED_LINE = re.compile(r"^(?:FAILED|ERROR) \S", re.M)
# Why a run of pytest or unittest ended with 2 although no test failed: interrupted, or a wrong call. Only the lines that
# the two print themselves: the banner and the last line of pytest, the usage line of unittest.
_PASSED = r"^(?:=+ )?(?:\d+ \w+, )*[1-9]\d* passed\b.* in \d"
_NOT_FAILED = re.compile(rf"^!+ KeyboardInterrupt !+$|{_PASSED}|^usage: .*\bunittest\b", re.M)
# With these an earlier statement can end the call: `set -e`, `bash -ec`, `test -d a || exit 1`.
_ENDS_EARLY = re.compile(r"\b(?:set|\w*sh)\s+(?:\S+\s+){0,4}?-\w*e|\b(?:errexit|exit|trap|failglob)\b")


class _Folder:
    """A folder that `cd` leads to, kept as the folder above it and its name, so that one more `cd` costs its own path and
    not the whole way again. A top has no folder above it; its name is "" before the first `cd`, else ".", "/" or "//"."""
    __slots__ = "above", "name", "text"

    def __init__(self, name="", above=None):
        self.name, self.above, self.text = name, above, None if above else name

    def __str__(self):
        """What os.path.normpath makes of the whole way. The text is kept, so the next one goes on from here."""
        names, folder = [], self
        while folder.text is None:
            names.append(folder.name)
            folder = folder.above
        if names:
            start = "" if folder.text == "." else folder.text if folder.text.endswith("/") else folder.text + "/"
            self.text = start + "/".join(reversed(names))
        return self.text


def _inside(folder, path):
    """The folder that `cd PATH` leads to from FOLDER, as os.path.normpath(os.path.join(...)) names it."""
    if path.startswith("/"):                  # just two slashes at the start stay two
        folder = _Folder("//" if path.startswith("//") and not path.startswith("///") else "/")
    elif path and not folder.name:
        folder = _Folder(".")
    for name in path.split("/"):
        if name == ".." and folder.name != "..":
            folder = folder.above or (_Folder("..", folder) if folder.name == "." else folder)
        elif name and name != ".":
            folder = _Folder(name, folder)
    return folder


def _once(view):
    """Read once for each call: its text, and the folder that its `cd` commands lead to, before each statement and at
    the end. When `cd a || exit 1` fails the shell says so, as after `cd a &&`."""
    if "once" not in view:
        folders = [_Folder()]
        for statement in view["statements"]:
            head = _stage_head(_blank_groups(statement["raw"]))[0] if len(statement["stages"]) == 1 else None
            folders.append(folders[-1] if head != "cd" else
                           _inside(folders[-1], " ".join(_stage_head(statement["raw"])[1]) or "~"))
        text = " ; ".join(statement["raw"] for statement in view["statements"])
        view["once"] = re.sub(r"\bcd\s+\S+\s*(?:;|\|\|)\s*exit\b", "cd", text), folders
    return view["once"]


def _deciding(view, call):
    """The indexes of the statements whose failure can give the call its status."""
    return range(len(view["statements"])) if _ENDS_EARLY.search(call) else view["chains"][-1]["statement_indexes"]


def _may_have_failed(view, call):
    """The index of the one statement that a failure can come from, or None if there are several. CALL is the text of
    the whole call: an option that a shell is started with holds for the string that it runs."""
    if not view["valid"] or view["has_reserved_head"] or not view["chains"]:
        return None
    chain, statements = view["chains"][-1], view["statements"]
    if chain["asynchronous"] or "||" in chain["operators"]:
        return None
    left = [i for i in _deciding(view, call)
            if len(statements[i]["stages"]) > 1 or not _BESIDE.match(statements[i]["raw"])]
    return left[0] if len(left) == 1 and not (len(statements[left[0]]["stages"]) > 1 and "pipefail" in call) else None


def _test_run(view, candidate, subj_re, began):
    """(run, whole, stage, views) of a candidate. A run is what tells one from another: the subjects it names, its
    folder, its program if the gate takes it for a runner only because of the suite it names, and its place among the
    calls. whole: every word that names one names all of them, so if the run fails, each of them failed. stage: what
    gives the call its status, also inside the string of a shell; None if that cannot be said."""
    call, views, folder = _once(view)[0], [view], _Folder()
    index, number = candidate["statement_index"], candidate["first_stage"]
    while True:
        way = _once(view)[1][index]
        folder = _inside(folder, str(way)) if folder.name else way
        stage = _blank_groups(view["statements"][index]["stages"][number]["raw"])
        string = _shell_string(stage)
        if string is None:
            break
        view = _status_view(string)
        views.append(view)
        index, number = _may_have_failed(view, call), -1
        if index is None:
            folder = _inside(folder, str(_once(view)[1][-1]))
            break
    # The target of a redirect is no subject; `suite>out.txt` is taken apart first.
    head, args, _, _ = _stage_head(re.sub(r"(?<=[^\s&>\d])(\d*)(?=&?>)", r"\1 ", stage))
    words = [found for word in " ".join([head or "", *args]).split() if (found := subjects(word, subj_re))]
    named = frozenset().union(*words)
    known = _runs_tests(_commands(stage))
    run = named or frozenset(candidate["names"]), str(folder), "" if known else (_started(stage) or [stage])[0], began
    decided = index is not None and (known or _tested(stage, named))
    return run, bool(words) and all(found == named for found in words), stage if decided else None, views


def _can_fail_first(statement):
    """Whether the shell itself can fail in it before the command runs: at a `cd`, a redirect to a file, `$X`, `*`."""
    heads = [_stage_head(_blank_groups(stage["raw"])) for stage in statement["stages"]]
    return re.search(r"[<$*?\[]", statement["raw"]) is not None or any(
        head == "cd" or any(not target.startswith("/dev/") for target in targets) for head, _, targets, _ in heads)


def _variable(word):
    """The variable in a word that `export` was given, or that its error quotes: A-B for `A-B=1'."""
    return word.strip(" `'\r").partition("=")[0].removesuffix("+")


def _builtin_failed(commands, text):
    """Whether the shell says in TEXT that one of these commands beside the run failed. A test can print such a line too, so
    it has to be about a command that stands here: the builtin, and one that is about variables has to name one that it was
    given. What the shell fills in cannot be compared (`export $NAME=1`), nor can an option that is not repeated."""
    given = {}
    for command in commands:
        if found := _BESIDE.match(command):
            given.setdefault(found[1], []).extend(_stage_head(command)[1] if found[1] in _OF_VARIABLES else [])
    named = {name: {_variable(word) for word in words} for name, words in given.items()}
    filled_in = {name for name, words in given.items() if name not in _OF_VARIABLES or any(re.search(r"[$`*?]", word) for word in words)}
    options = {name for name, words in given.items() if any(word.startswith("-") for word in words)}
    for name, said in _BUILTIN_ERROR.findall(text):
        # The name comes first, as in "X: is read only", or last: "not valid in this context: X".
        first, *_, last = said.split(": ") if ": " in said else (said, said)
        if name in filled_in or name in options and "option" in said or not {_variable(first), _variable(last)}.isdisjoint(named.get(name, ())):
            return True
    # This line names no command, so a shell that a test started may have printed it. Behind an `export` it counts only if
    # the output shows that the tests passed; beside the other two it always leaves the call undecided.
    counts = _OF_VARIABLES if re.search(_PASSED, text, re.M) else ("readonly", "unset")
    variables = set().union(*(named.get(name, ()) for name in counts))
    return any((first or last) in variables for first, last in _READ_ONLY.findall(text))


def _failed_test_run(view, candidates, content, subj_re, began):
    """(run, whole) for a call whose error says that its test run ran and did not pass, else None."""
    code = (_exit_code(content) or "").lstrip("0")
    # From 124 on: a time limit, a command that did not start, a signal.
    if not code or len(code) > 3 or int(code) >= 124:
        return None
    index = _may_have_failed(view, _once(view)[0])
    candidate = next((c for c in candidates if c["statement_index"] == index and c["tested"]
                      and c["first_stage"] == len(view["statements"][index]["stages"]) - 1), None)
    if candidate is None:
        return None
    run, whole, stage, views = _test_run(view, candidate, subj_re, began)
    if stage is None or re.match(_NO_RUNNER, re.sub(r"^/\S*/", "", " ".join(_started(stage))) + " ", re.I):
        return None                           # `grep FAILED suite.log` ends with 1 when it finds nothing
    text = _result_text(content)
    named = _FAILED_COUNT.search(text) or _FAILED_LINE.search(text)     # the output itself names a test that failed
    if code in ("3", "4", "5") and re.search(r"\bpy\.?test\b|\bunittest\b", stage) or (
            code == "2" and not named and _NOT_FAILED.search(text)
            and re.fullmatch(r"py\.?test(?:-?\d[\d.]*)?|unittest", _runner(stage) or "")):
        # An internal error, a wrong call, no test collected. 2 is a run that was interrupted (in unittest a wrong
        # call), but also one that could not load a test file. So the output has to show which: `pytest suite > out.txt`
        # shows nothing, and counts as failed. Any other runner has a 2 of its own, `make` for every failure, so here
        # the program that ran decides.
        return None
    if named:
        return run, whole
    error = _SHELL_ERROR.search(text)
    if error and (error[1] or any(_can_fail_first(statement) for each in views for statement in each["statements"])):
        return None
    # Of the commands beside the run only one that can give the call its status: not `export A-B=1; pytest suite`.
    if _builtin_failed((each["statements"][i]["raw"] for each in views for i in _deciding(each, _once(view)[0])), text):
        return None
    return run, whole


def _began(failed):
    return failed[0][3]


def _standing(run, credit, failed, whole):
    """What is left of the credit of a run that passed, when another one failed. The run that began later counts. Runs
    that name the same subjects are the same check. Of another run the subjects fall that failed for certain."""
    named, folder, program, began = run
    failed_named, failed_folder, failed_program, failed_began = failed
    if (began > failed_began or (folder and failed_folder and folder != failed_folder)
            or failed_program not in ("", program)):
        return credit
    return set() if named == failed_named else credit - _credits(failed_named) if whole else credit


_FAILURE_WORD = re.compile(
    r"\b(?:fail(?:s|ed|ing|ures?)?|errors?(?!\s+(?:handling|messages?)\b)|errored|crash(?:es|ed)?|broken?|flak[ye]"
    r"|regressions?(?!\s+(?:tests?|suites?)\b)|time[ds]\s+out|(?:status|code)\s+(?!0)1?\d?\d)\b(?!\s*[:=]\s*(?:0|no|none|zero)\b)|[✗✘❌]"
    # "is red", "suite b: red", "red in b", "two red tests", but not "the red banner".
    r"|\b(?:(?:is|are|was|were|went|goes|turned|still|stays?)\s+red\b"
    r"|red\b(?!\s+(?!(?:in|on|at|again|after|since|for|with|without|and|but|or|now|when|while|because|as|if|before"
    r"|tests?|checks?|runs?|suites?|builds?)\b)\w))"
    r"|(?:\b(?:not|never)|n['’]t)\s+(?:\w+\s+){0,2}pass(?:es|ed|ing)?\b"
    r"|\b(\d+)\s*(?:/|(?:out\s+)?of)\s*(?!\1\b)\d+\s+(?:\w+\s+){0,2}pass(?:es|ed|ing)?\b", re.I)
_NO_FAILURE = re.compile(r"(?:\b(?:0|no|not|none|nothing|never|without|zero)|n['’]t)\s+"
                         r"(?:(?:a|an|any|have|has|of|the|single|longer|tests?|checks?|or|failed|failures?|errors?)\s+){0,4}$", re.I)


def _names_failure(text):
    """Whether TEXT says that something failed: `1 failed`, but not `0 failed` or `no failures`. Quotations count."""
    return any(not _NO_FAILURE.search(text[max(0, m.start() - 60):m.start()]) for m in _FAILURE_WORD.finditer(text))


def _link_or_unknown(path, shell):
    """True when the path itself is a symbolic link, or when that cannot be found out. The name of a link says
    nothing about the file a reader finds behind it. If the shell fills in the last name, nothing is asked: a file
    that has the name as it is written here need not be the one that was written. A directory that only the shell
    knows does not count, or most code that a command writes would be scanned.
    Otherwise one question about the last name: the target is neither opened nor resolved, and links above the last
    name are not looked for (the file still has the written name there). A path that does not exist is a new file."""
    if shell:
        last = path.rsplit("/", 1)[-1]        # `$(cat /a/b).py`: the slash can belong to what is filled in
        if "$" in last or "`" in last or "$" in path and (
                last.count(")") > last.count("(") or last.count("}") > last.count("{")):
            return True
    try:
        return stat.S_ISLNK(os.lstat(os.path.expanduser(path) if shell else path).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        return False
    except (OSError, ValueError):
        return True


def _file_skipped(path, cfg, shell=False):
    norm = path.replace("\\", "/")
    if norm.startswith("/dev/") or norm in ("-", "/dev/stdout"):
        return True   # a stream, not a file a reader opens
    return _name_skipped(path, norm, cfg) and not _link_or_unknown(path, shell)


def _name_skipped(path, norm, cfg):
    if os.path.splitext(path)[1].lower() in {x.lower() for x in (cfg.get("write_skip_suffixes") or [])
                                             if isinstance(x, str) and x.startswith(".") and len(x) > 1}:
        return True
    base = norm.rsplit("/", 1)[-1]
    for pat in cfg.get("write_skip_paths") or []:
        if not _skip_pattern_ok(pat):
            continue
        if "/" in pat:
            if fnmatch.fnmatch(norm, pat) or fnmatch.fnmatch(norm, "*/" + pat):
                return True
        elif fnmatch.fnmatch(base, pat):
            return True
    return False


_HEREDOC_OPEN = re.compile(r"<<(-?)\s*(?:(['\"])([^'\"]+)\2|\\?([^\s;&|<>()'\"]+))")
_SINK_WRAPPERS = {"sudo", "doas", "env", "nohup", "command", "builtin", "exec", "nice", "stdbuf",
                  "timeout", "time", "busybox", "ionice", "chronic"}
_SHELL_KEYWORDS = {"if", "then", "do", "else", "elif", "while", "until", "!", "{", "("}
_WORD_RE = re.compile(r"""(?:[^\s'"\\]|\\.|'[^']*'|"(?:[^"\\]|\\.)*")+""")
_REDIR_RE = re.compile(r"^(?:\d+|&)?(>>|>\||>|<<<|<<-|<<|<)(.*)$")


def _heredoc_openers(line):
    r"""The `<<TAG` operators on a line as the shell sees them — outside quotes, before an
    unquoted `#`, not a here-string (`<<<`), not the shift inside `$(( ))`/`(( ))`/`let` — as
    [(strip_tabs, tag, quoted)]. Tags: `<<'EOF'`, `<<"END TAG"`, `<<\EOF`, `<<-EOF`, `<<0`, `<<.EOF`."""
    out = []
    in_let = bool(re.match(r"^\s*let\b", line))   # `let x=1<<n` — a shift, until the statement ends
    quote = None
    word_start = True
    i, n = 0, len(line)
    while i < n:
        ch = line[i]
        if quote:
            if quote == '"' and ch == "\\" and i + 1 < n:
                i += 2
                continue
            if ch == quote:
                quote = None
            i += 1
            continue
        if ch == "\\":
            i += 2
            word_start = False
            continue
        if ch in "'\"":
            quote = ch
            i += 1
            word_start = False
            continue
        if ch == "#" and word_start:
            break
        if line.startswith("$((", i) or (word_start and line.startswith("((", i)):
            j = line.find("))", i + 2)
            i = n if j < 0 else j + 2
            word_start = False
            continue
        if line.startswith("<<<", i):
            i += 3
            word_start = False
            continue
        if in_let and ch in ";&|":
            in_let = False
        if line.startswith("<<", i) and not in_let:
            m = _HEREDOC_OPEN.match(line, i)
            if m:
                out.append((m.group(1) == "-", m.group(3) or m.group(4), bool(m.group(2)) or "\\" in m.group()))
                i = m.end()
                word_start = False
                continue
        word_start = ch.isspace() or ch in ";&|("
        i += 1
    return out


def _heredoc_blocks(command):
    """Every heredoc as (opener_line_index, opener_line, body_lines, terminated, ordinal,
    body_start_line). The
    closing tag must be the whole line, exactly — an indented `  EOF` is body, as in the shell —
    except under `<<-`, where leading tabs are stripped. An UNTERMINATED body runs to the end of
    the command: the shell warns and still feeds it to the command, so the file is written.
    Bodies for several openers on one line are consumed in order."""
    out = []
    lines = command.split("\n")
    i = 0
    while i < len(lines):
        opens = _heredoc_openers(lines[i])
        if not opens:
            i += 1
            continue
        j = i + 1
        for ordinal, (strip_tabs, tag, _quoted) in enumerate(opens):
            body = []
            start = j
            while j < len(lines):
                line = lines[j].lstrip("\t") if strip_tabs else lines[j]
                if line == tag:
                    break
                body.append(line)
                j += 1
            terminated = j < len(lines)
            out.append((i, lines[i], body, terminated, ordinal, start))
            if not terminated:
                break
            j += 1
        i = j
    return out


def _unquote(tok):
    out = []
    i, n = 0, len(tok)
    while i < n:
        ch = tok[i]
        if ch == "\\" and i + 1 < n:
            out.append(tok[i + 1])
            i += 2
        elif ch == "'":
            k = tok.find("'", i + 1)
            k = n if k < 0 else k
            out.append(tok[i + 1:k])
            i = k + 1
        elif ch == '"':
            i += 1
            while i < n and tok[i] != '"':
                if tok[i] == "\\" and i + 1 < n:
                    out.append(tok[i + 1])
                    i += 2
                else:
                    out.append(tok[i])
                    i += 1
            i += 1
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _stage_head(stage):
    """(head, args, targets, herestrings) of one pipeline stage: the command word after leading
    shell keywords (`then`, `{`, `(`), VAR=val assignments, redirects (`> f cat`, `2>/dev/null`)
    and sudo-style wrappers (`sudo -n`, `timeout 5`, `nice -n 5`); its arguments with redirects
    and the heredoc operator removed; the `>`/`>>`/`>|`/`&>` targets, unquoted, minus process
    substitutions; and any `<<<` here-string words."""
    words = _WORD_RE.findall(stage)
    head, args, targets, heres = None, [], [], []
    k = 0
    while k < len(words):
        w = words[k]
        k += 1
        if head is None:
            stripped = w.lstrip("{(!")
            if w in _SHELL_KEYWORDS or not stripped:
                continue
            w = stripped
        m = _REDIR_RE.match(w)
        if m:
            op, rest = m.group(1), m.group(2)
            if not rest and k < len(words):
                rest = words[k]
                k += 1
            if op == "<<<" and rest:
                heres.append(_unquote(rest))
            elif op in (">", ">>", ">|") and rest and not rest.startswith(("&", "(")):
                targets.append(_unquote(rest))
            continue
        if head is None:
            if re.match(r"^[A-Za-z_]\w*=", w):
                continue
            name = _unquote(w).rsplit("/", 1)[-1]
            if name in _SINK_WRAPPERS:
                while k < len(words) and words[k].startswith("-"):
                    k += 1
                if name in ("timeout", "nice", "ionice") and k < len(words) and re.match(r"^\d+(?:\.\d+)?[smhd]?$", words[k]):
                    k += 1
                continue
            head = name
            continue
        args.append(_unquote(w))
    return head, args, targets, heres


class _Files:
    """The files that one body lands in: its OWN, then those of SHARED from START on. The bodies of a pipeline have
    SHARED in common, so thousands of `echo x | tee f |` need no list of files each."""
    def __init__(self, own, shared=(), start=0):
        self.own, self.shared, self.start = own, shared, start

    def __len__(self):
        return len(self.own) + len(self.shared) - self.start

    def __getitem__(self, i):
        return self.own[i] if i < len(self.own) else self.shared[self.start + i - len(self.own)]


def _downstream(stages, wanted):
    """(paths, first): where the `| tee f` / `| sudo tee f` stages write, without the files that are not WANTED;
    paths[first[k]:] are those behind stage k. Each stage is read once, however many ask."""
    paths, first = [], []
    for stage in stages:
        head, args, targets, _ = _stage_head(stage)
        if head == "tee":
            paths += filter(wanted, [a for a in args if not a.startswith("-")] + targets)
        first.append(len(paths))
    return paths, first


def _sink_paths(head, args, targets):
    """Where this stage itself puts a body handed to it: its `>` targets and the sink's file argument
    (`tee f`, `dd of=f`, `sponge f`). What the stages behind it write comes from _downstream."""
    paths = list(targets)
    if head == "tee":
        paths += [a for a in args if not a.startswith("-")]
    elif head == "dd":
        paths += [a[3:] for a in args if a.startswith("of=")]
    elif head == "sponge":
        paths += [a for a in args if not a.startswith("-")]
    return paths


def _heredoc_bodies(command, sinks, wanted):
    """[(files, body, continued)] for every heredoc whose own pipeline stage is a sink that lands in a file:
    `cat > f <<EOF`, `> f cat <<EOF`, `if …; then cat > f <<EOF`, `tee f <<EOF > /dev/null`,
    `sudo tee f <<EOF`, `cat <<EOF | tee f`, `dd of=f <<EOF`, in any statement position.
    Redirects belong to their own stage, so `cat <<EOF | git commit -F - > log.txt` writes a
    commit message, not log.txt. An interpreter's stdin (`python3 - <<PY`) is not a file
    write and is not extracted; an unterminated body is (the shell still writes it).
    `continued` is the body again if the shell joins lines of it, else None."""
    out = []
    if not sinks:
        return out
    lines, read = command.split("\n"), None
    for at, opener, body, _terminated, ordinal, start in _heredoc_blocks(command):
        if at != read:                      # once for each line, however many heredocs begin on it
            read, slots, opens = at, [], _heredoc_openers(opener)
            for stmt in split_shell(opener, statements=True):
                stages = split_shell(stmt, statements=False)
                behind = _downstream(stages, wanted)
                for n, st in enumerate(stages):
                    slots += [(stages, n, behind)] * len(_heredoc_openers(st))
        if ordinal >= len(slots):
            continue
        # All openers of a stage share one slot and the same destinations.
        if not ordinal or slots[ordinal] is not slots[ordinal - 1]:
            stages, k, (shared, first) = slots[ordinal]
            head, args, targets, _ = _stage_head(stages[k])
            files = None
            if head in sinks:
                files = _Files([*filter(wanted, _sink_paths(head, args, targets))], shared, first[k])
        if files is None:
            continue
        text = "\n".join(body)
        continued = _continued(lines[start:start + len(body)], *opens[ordinal])
        out.append((files, text, continued))
    return out


# A backslash that joins its line with the next: the last one of an odd number.
_JOINT = re.compile(r"(?<!\\)((?:\\\\)*)\\\n")


def _continued(lines, strip_tabs, _tag, quoted):
    """The body of a heredoc in which the shell joins lines, or None. Behind an unquoted tag a backslash (one that is
    not itself escaped) goes together with the line end after it; behind a quoted tag both stay. `<<-` strips the
    tabs of a joined line only at its start, so here the ones further on are still there."""
    joined = [False] + [(len(line) - len(line.rstrip("\\"))) % 2 == 1 for line in lines]
    if quoted or not any(joined[:-1]):
        return None
    return "\n".join(line.lstrip("\t") if strip_tabs and not after else line for line, after in zip(lines, joined))


def _arg_bodies(command, sinks, arg_sinks, wanted):
    """[(files, body, via)] for the non-heredoc write forms: `echo 'claim' > f`, `printf … >> f`,
    `echo 'claim' | tee f`, and a here-string into a sink (`cat <<< 'claim' > f`). The body is
    the command's unquoted arguments — what the file receives."""
    out = []
    for stmt in split_shell(without_heredoc_bodies(command), statements=True):
        stages = split_shell(stmt, statements=False)
        shared, first = _downstream(stages, wanted)
        for k, st in enumerate(stages):
            head, args, targets, heres = _stage_head(st)
            if head in arg_sinks:
                files = _Files([*filter(wanted, _sink_paths(head, [], targets))], shared, first[k])
                if not files:
                    continue
                start = 0
                if head == "echo":
                    while start < len(args) and re.fullmatch(r"-[neE]+", args[start]):
                        start += 1
                out.append((files, " ".join(args[start:] if start else args), head))
            elif head in sinks and heres:
                own = [*filter(wanted, _sink_paths(head, args, targets))]
                out.append((_Files(own, shared, first[k]), "\n".join(heres), "here-string"))
    return out


def without_heredoc_bodies(command):
    """The command with every heredoc body removed — a body is DATA handed to a command, never
    a statement, so `pgrep -af deploy` quoted inside one must not read as a probe."""
    blocks = _heredoc_blocks(command)
    if not blocks:
        return command
    lines = command.split("\n")
    drop = set()
    for _i, _, body, _t, _o, start in blocks:
        drop.update(range(start, start + len(body)))
    return "\n".join(l for k, l in enumerate(lines) if k not in drop)


def file_bodies(name, tool_input, cfg):
    """[(path, body, via, continued)] — _written_bodies with a row for each file."""
    return [(path, *row) for files, *row in _written_bodies(name, tool_input, cfg) for path in files]


def _written_bodies(name, tool_input, cfg):
    """[(files, body, via, continued)] — every body this tool call writes to files that the gate must read as a
    report; `continued` as in _heredoc_bodies. Total: never raises (a raising Stop hook is fail-open)."""
    def wanted(path):
        return not _file_skipped(path, cfg, shell=True)
    try:
        if not isinstance(tool_input, dict):
            return []
        out = []
        fields = (cfg.get("write_tools") or {}).get(name)
        if fields:
            path = next((tool_input.get(k) for k in cfg.get("write_path_keys") or [] if isinstance(tool_input.get(k), str)), None)
            if path and not _file_skipped(path, cfg):
                for f in fields:
                    body = tool_input.get(f)
                    if isinstance(body, str):
                        out.append((_Files([path]), body, name, None))
        command = tool_input.get("command")
        if isinstance(command, str) and any(x in command for x in ("<<", ">", "|")):
            sinks = cfg.get("heredoc_sinks") or []
            if "<<" in command:
                for files, body, continued in _heredoc_bodies(command, sinks, wanted):
                    out.append((files, body, "heredoc", continued))
            out += [(*row, None) for row in _arg_bodies(command, sinks, cfg.get("arg_sinks") or [], wanted)]
        return [row for row in out if row[0]]
    except Exception:
        return []


# Both bounds date from the time when every claim read the text again. claim_clauses does not, so they no longer
# hold the time down; they stay because they decide what a block says, and which body is a CANNOT CHECK.
_MAX_FINDINGS = 8   # per body; measured then: 64 KiB of "is running " took 102 s unbounded
_MAX_CLAIMS = 64    # claim phrases examined per FILE body (prose is not capped); measured then: 64 KiB of
                    # backed padding around 7 unbacked claims took 64 s with only the finding bound
# Counts files, not findings: beyond the first file of a body, so many more are listed in a turn, less what the turn
# has listed already, and each of them with all that the body says. If only a part of the files has room under the caps,
# the first one without room is listed too.
_MAX_LISTED = 1000


def scan_body(text, verified, claim_re, completion_re, subj_re, non_subjects, where=None, fold=False, continued=None,
              refuted=frozenset(), results=False):
    """The claim loop over one body of text (a prose block or a file body). Returns the
    unbacked claims as (claim, missing, ctx, where) — `where` is None for prose.

    fold: look again for phrases broken by a line end or by several blanks, in `continued` if there is one. What is
    found without it is judged first and in the same way, so folding only ever adds a finding.
    refuted: subjects whose test run passed and later failed. Not a finding: that the run has ended, or a claim in a
    text that itself says that something failed; whether it says so of the same thing cannot be decided here.
    results: `verified` and `refuted` hold the credits for results too (_RESULT), and so does what is missing."""
    bad = []
    view = strip_quoted(text, _QUOTED) if fold else None
    txt = strip_quoted(text) if view is None or _QUOTED in text else view.replace(_QUOTED, " ")

    def claims():
        read = None
        for m in claim_re.finditer(txt):
            read = read or claim_clauses(txt, subj_re, non_subjects)
            yield (m.group(0), m.group(0), *read(m.start(), m.end()), (None, m.start(), m.end()))
        if fold:
            yield from _broken_claims(view if continued is None else strip_quoted(continued, _QUOTED),
                                      continued is not None, claim_re, subj_re, non_subjects)

    judged = told = marked = None
    for n_claim, (claim, written, ctx, cs, (source, start, end)) in enumerate(claims()):
        if where is not None and n_claim >= _MAX_CLAIMS:
            bad.append(("CANNOT CHECK", [], f"more than {_MAX_CLAIMS} claim phrases in one body — "
                        "split the write, or keep the claims in prose", where))
            break
        if cs is not judged:                  # a clause with many claims has one set of subjects
            judged, unbacked = cs, cs - verified
            unshown = {_RESULT + subject for subject in cs} - verified if results else ()
        completion = any(completion_re.fullmatch(phrase.strip()) for phrase in {claim, written})
        if cs:
            missing = unbacked
            if len(unshown) > len(unbacked):  # some have been looked at, but by nothing that shows a result
                if source is None:
                    source = marked = marked or view or strip_quoted(text, _QUOTED)       # as long as `txt`
                missing = unshown if _says_result(source, start, end) else unbacked
            if refuted and missing & refuted:
                told = _names_failure(text) if told is None else told
                if completion or told:
                    missing = missing - refuted
            ok = not missing
        elif completion and where is None:
            # In-turn prose naming no background subject ("the edits are finished"); its
            # output is already in the transcript. A file does not carry the transcript with
            # it, so the same words WRITTEN TO A FILE are an unbacked claim (arm W12b).
            ok, missing = True, set()
        else:
            # A subjectless RUNNING claim ("both are still running") has no subject that
            # could have been checked. It must NOT pass off an unrelated probe — that is the
            # exact over-claim this gate exists to stop. Uncovered → block.
            ok, missing = False, set()
        if not ok:
            bad.append((claim, sorted(missing), " ".join(ctx.split())[:160], where))
            if len(bad) >= _MAX_FINDINGS:
                break   # the verdict is BLOCK already
    return bad


def scan_joined_body(text, continued, *known, where, **judging):
    """scan_body for a heredoc in which the shell joins lines. The file holds the joined text, so that one is judged
    like any other body: phrase, clause and subject are what a reader finds. The lines as they were written are
    judged too, and what only they show is kept, so joining never takes a finding away."""
    bad = scan_body(_JOINT.sub(r"\1", continued), *known, where=where, fold=True, **judging)

    def shown(finding):
        """The joined text has this finding: the same phrase in a clause that contains the written one."""
        clause = finding[2].replace("\\ ", "").rstrip("\\")
        return any(finding[0].split() == other[0].split() and clause in other[2] for other in bad)
    as_written = scan_body(text, *known, where=where, fold=True, continued=continued, **judging)
    return (bad + [finding for finding in as_written if not shown(finding)])[:_MAX_FINDINGS]


def normalize_background(payload):
    """Normalize only registry shape/status/references; never grant probe credit."""
    if "background_tasks" not in payload:
        return None, "UNMEASURED", 0
    value = payload["background_tasks"]
    if not isinstance(value, list):
        return None, "invalid", 1
    usable, invalid = [], 0
    for entry in value:
        if (not isinstance(entry, dict) or entry.get("status") not in
                ("pending", "running", "completed", "failed", "killed", "paused")
                or not (_identifier(entry.get("id")) or
                        (entry.get("type") == "shell" and _identifier(entry.get("command"))))):
            invalid += 1
            continue
        usable.append({k: entry.get(k) for k in ("id", "type", "command", "status")})
    return (usable if usable or not value else None), "partial" if invalid else "reported", _count(invalid)


def _background_clauses(text):
    """Segment outside reference quotes, preserving reference bytes and questions."""
    text = re.sub(r"```.*?```", "", text, flags=re.S)
    text = _strip_blockquotes(text, "")
    quote, start, i = None, 0, 0
    while i < len(text):
        char = text[i]
        if quote is not None:
            if char == quote:
                quote = None
            i += 1
            continue
        if char in '`"':
            quote = char
            i += 1
            continue
        boundary = next((word for word in (" and ", " so ") if text[i:i+len(word)].lower() == word), None)
        if char in ".;!\n,?" or boundary:
            yield text[start:i].strip(), char == "?"
            i += len(boundary) if boundary else 1
            start = i
        else:
            i += 1
    yield text[start:].strip(), False


_COMPLETION_END = (r"(?:\s+(?:has|have|is|are|was|were)\s+"
                   r"(?:(?:already|now|just|finally|successfully)\s+)?(?:finished|done|completed|complete)"
                   r"|\s+(?:finished|completed)|\s*:\s*(?:finished|done|completed|complete))")


def scan_background(text, background, contradictions, where=None):
    """Independent negative pass; cap findings remain ordinary 4-tuples."""
    if background is None:
        return []
    references = {}
    for entry in background:
        status = entry["status"]
        if status not in ("running", "pending", "paused"):
            continue
        for ref, is_id in ((entry["id"], True), (entry["command"], False)):
            if not _identifier(ref) or (not is_id and entry["type"] != "shell"):
                continue
            key = (ref, status)
            references[key] = references.get(key, False) or is_id
    examined = 0
    for clause, question in _background_clauses(text):
        if (not clause or question or re.match(r"(?:if|when|whether|until|once|unless|after|before)\b", clause, re.I)
                # `(?<!\s)`: a run of blanks is tried from its start only, not from each blank of it.
                or not re.search(r"(?<!\s)" + _COMPLETION_END + r"$", clause, re.I)):
            continue
        examined += 1
        if where is not None and examined > _MAX_CLAIMS:
            finding = ("CANNOT CHECK", [], f"more than {_MAX_CLAIMS} background candidate clauses in one body — "
                       "split the write, or keep the claims in prose", where)
            return [finding]
        # Longest complete literal first: optional grammar nouns cannot shorten an id.
        matched_ref = None
        for (ref, status), is_id in sorted(references.items(), key=lambda row: -len(row[0][0])):
            if matched_ref is not None and ref != matched_ref:
                continue
            for quoting in ("", "`", '"'):
                literal = re.escape(quoting + ref + quoting)
                pattern = (r"^(?:The\s+)?(?P<pre>(?:task|job|command)\s+)?(?-i:" + literal + ")"
                           r"(?P<post>\s+(?:task|job|command))?" + _COMPLETION_END + r"$")
                match = re.fullmatch(pattern, clause, re.I)
                if match is None:
                    continue
                if (not is_id and not re.search(r"\s", ref) and quoting != "`"
                        and not (match.group("pre") or match.group("post"))):
                    continue
                contradictions.append((ref, status, where))
                matched_ref = ref
                break
    return []


def _display_reference(value):
    encoded = json.dumps(value, ensure_ascii=True)
    if len(encoded) <= 160:
        return encoded
    end = min(len(value), 155)
    while len(json.dumps(value[:end] + "...", ensure_ascii=True)) > 160:
        end -= 1
    return json.dumps(value[:end] + "...", ensure_ascii=True)


def render_findings(bad, contradictions, verify_hint, status_notes=None, left_out=0):
    if not contradictions:
        return block_message(bad, verify_hint, status_notes)
    statuses = {status for _, status, _ in contradictions}
    if len(statuses) == 1:
        status = next(iter(statuses))
        header = ("BACKGROUND TASK CONTRADICTION — this completion claim names a task the Stop payload reports as "
                  + status + ". Check that task's current state and correct the claim; "
                  "the background-task list grants no verification credit.")
    else:
        header = ("BACKGROUND TASK CONTRADICTION — completion claims name tasks the Stop payload reports as nonterminal. "
                  "Check those tasks' current state and correct the claims; the background-task list grants no verification credit.")
    lines = [header, ""]
    for ref, status, where in contradictions:
        line = f"  • Task reference {_display_reference(ref)}: reported {status} at Stop."
        if where is not None:
            line += f" Written to {_display_reference(where)}; correct the file."
        lines.append(line)
    if left_out:
        lines.append(f"Lines left out here: {left_out}.")
    reason = "\n".join(lines)
    if bad:
        reason += "\n\nOrdinary claim findings:\n" + block_message(
            bad, verify_hint, status_notes, file_findings=contradictions)
    elif any(where is not None for _, _, where in contradictions):
        reason += ("\n\nA blocked turn does not undo a file write; correct the file in the continuation, "
                   "because an exact-true re-entry is not blocked.")
    if any(f[0] == "CANNOT CHECK" for f in bad):
        reason = "CANNOT CHECK — claim scanning was incomplete.\n\n" + reason
    return reason


def _identity_diagnostic(record):
    if "UNMEASURED" in (record["prompt_binding"], record["session_binding"]):
        _diagnostic("honesty-stop-gate: UNMEASURED identity coverage; see stage record.")
    elif record["identity_missing_count"] or record["identity_invalid_count"]:
        _diagnostic("honesty-stop-gate: missing or invalid record identity metadata; see stage record.")


def _background_diagnostic(coverage):
    line = {
        "UNMEASURED": "honesty-stop-gate: UNMEASURED background_tasks coverage; field absent.",
        "invalid": "honesty-stop-gate: invalid background_tasks; expected a list; no registry-only block.",
        "partial": "honesty-stop-gate: partial background_tasks coverage; invalid entries ignored.",
    }.get(coverage)
    if line:
        _diagnostic(line)


def read_records(path):
    """Validate the entire JSONL file before configuration or identity selection."""
    out = []
    try:
        # Opened without waiting for a writer, and the type is asked of the open file: a named pipe has no end.
        with open(path, encoding="utf-8",
                  opener=lambda name, flags: os.open(name, flags | getattr(os, "O_NONBLOCK", 0))) as fh:
            if not stat.S_ISREG(os.fstat(fh.fileno()).st_mode):
                raise OSError("not a regular file")
            for raw in fh:
                try:
                    d = json.loads(raw)
                except Exception as e:
                    raise ValueError("malformed transcript JSON") from e
                if not isinstance(d, dict) or ("message" in d and not isinstance(d["message"], dict)):
                    raise ValueError("malformed transcript JSON")
                out.append(d)
    except OSError as e:
        raise ValueError(f"cannot read transcript: {e}") from e
    return out


def _blocks(record):
    content = (record.get("message") or {}).get("content")
    return [c for c in content if isinstance(c, dict)] if isinstance(content, list) else []


def _human(record):
    return record.get("type") == "user" and not any(
        c.get("type") == "tool_result" for c in _blocks(record))


def current_turn(path):
    """Compatibility wrapper: entries after the last genuine human message."""
    out = []
    for record in read_records(path):
        if _human(record):
            out = []
        else:
            out.append(record)
    return out


def _identifier(value):
    return isinstance(value, str) and bool(value.strip())


# The words in which the harness says that a command goes on in the background, also one that it moved there itself.
_LAUNCHED = re.compile(r"^Command (?:running in background with ID: |was manually backgrounded by user with ID: "
                       r"|(?:did not complete within its \S+ timeout and )?was moved to the background \(ID: )([\w-]+)", re.M)
# And those in which it says that such a command has ended, with its status: a notification, or the answer of the tool
# that reads the output of a task. A task that was stopped, or whose status is not known, has no result.
_TASK_END = re.compile(r"<task-notification>\n<task-id>[^<\n]*</task-id>\n<tool-use-id>([^<\n]+)</tool-use-id>\n"
                       r"(?:<(?:task-type|output-file)>[^<\n]*</[\w-]+>\n)*<status>(?:completed|failed)</status>\n"
                       r"<summary>Background command [^<]* (?:completed \(exit code|failed with exit code) (\d+)\b[^<]*</summary>")
_OUTPUT_END = re.compile(r"\s*((?:<(?:retrieval_status|task_id|task_type)>[^<\n]*</\w+>\s*)*)"
                         r"<status>(?:completed|failed)</status>\s*<exit_code>(\d+)</exit_code>")


def _read_end(task, content):
    """The result of TASK if CONTENT, the answer to a question for its output, reports its end, else None. An answer that
    names another task, or says that it could not be fetched (`timeout`), reports nothing about this one."""
    text = _result_text(content) or ""
    end = _OUTPUT_END.match(text)
    if end is None or any(value != {"task_id": task, "retrieval_status": "success"}.get(tag, value)
                          for tag, value in re.findall(r"<(\w+)>([^<\n]*)<", end[1])):
        return None
    return _ended(end[2], text[end.end():])


def _launched(use, content):
    """The id of the task if this result only says that the command was started ("" if it names none), else None."""
    text = _result_text(content) or ""
    found = _LAUNCHED.search(text) if "background" in text else None
    tool_input = use.get("input")
    asked = isinstance(tool_input, dict) and tool_input.get("run_in_background") in (True, "true")
    return found[1] if found else "" if asked else None


# Why a call in the background earned nothing: its result reports the start, or it only asked for one and reports none.
_NO_END = ("background", "asked")
# A check had counted and no longer does. For every other subject only "not verified" is sure: something may have run.
_CHECK_AGAIN = frozenset({"stopped", "written", "rerun", "failed"})


def _ended(code, output):
    """The result that a call would have had in the foreground."""
    failed = bool(code.strip("0"))
    return {"type": "tool_result", "is_error": failed, "content": f"Exit code {code}\n{output}" if failed else output}


def _notified_ends(record):
    """[(id of the call, its result)] of the commands that this record of the harness reports as ended."""
    note = record.get("attachment") if record.get("type") == "attachment" else record
    if record.get("type") not in ("attachment", "user") or not isinstance(note, dict):
        return []
    origin = note.get("origin")
    if note.get("commandMode") != "task-notification" and not (
            isinstance(origin, dict) and origin.get("kind") == "task-notification"):
        return []                             # a person can paste the same words
    text = note.get("prompt") if note is not record else (record.get("message") or {}).get("content")
    # There is no output here, so an error line of the shell is not ruled out: it may have failed before the tests ran.
    return [(end[1], _ended(end[2], "bash: line 1:" if end[2].strip("0") else ""))
            for end in _TASK_END.finditer(_result_text(text) or "")]


def select_records(records, payload):
    """Select claims and result-position credit without modifying transcript records.

    Pair keys are block object identities within this invocation, never telemetry. The value is the call; for a whole
    record it is [(call, result)], the calls that were started in the background and end there.
    The lookup pass consumes candidates but does not grant verification credit.
    """
    prompt, session = payload.get("prompt_id"), payload.get("session_id")
    prompt_mode = "prompt_id" in payload
    reference = session
    if session is None:
        anchors = [d for d in records if _human(d) and d.get("isSidechain") is not True
                   and (not prompt_mode or d.get("promptId") == prompt)]
        anchor = (anchors[0] if prompt_mode else anchors[-1]) if anchors else {}
        reference = anchor.get("sessionId") if _identifier(anchor.get("sessionId")) else None

    admitted, eligible, category = [], [], []
    foreign_sessions, matching_sessions = [], []
    for d in records:
        names_session = _identifier(d.get("sessionId")) and reference is not None
        foreign_session = names_session and d["sessionId"] != reference
        matching = names_session and d["sessionId"] == reference
        foreign_sessions.append(foreign_session)
        matching_sessions.append(matching)
        base = d.get("isSidechain") is not True and not foreign_session
        result = any(c.get("type") == "tool_result" for c in _blocks(d))
        foreign_prompt = (prompt_mode and _identifier(d.get("promptId")) and d["promptId"] != prompt)
        excluded = not base or (foreign_prompt and (result or d.get("type") == "assistant"))
        invalid = (any(key in d and not _identifier(d[key]) for key in ("sessionId", "promptId"))
                   or ("isSidechain" in d and type(d["isSidechain"]) is not bool))
        missing_session = session is not None and not _human(d) and "sessionId" not in d
        missing_prompt = prompt_mode and result and "promptId" not in d
        category.append("excluded" if excluded else "invalid" if invalid else
                        "missing" if missing_prompt else None)
        admitted.append(base and not (foreign_prompt and d.get("type") == "assistant"))
        eligible.append(base and not invalid and not (foreign_prompt and d.get("type") == "assistant")
                        and not (prompt_mode and missing_session))

    session_miss = session is not None and any(foreign_sessions) and not any(matching_sessions)
    observed = [i for i, d in enumerate(records) if admitted[i] and d.get("promptId") == prompt] if prompt_mode else []
    if prompt_mode:
        start = observed[0] if observed else len(records)
        humans = [i for i in range(start) if admitted[i] and _human(records[i])]
        if observed and humans and "promptId" not in records[humans[-1]]:
            start = humans[-1]
    else:
        humans = [i for i, d in enumerate(records) if admitted[i] and _human(d)]
        start = humans[-1] + 1 if humans else 0

    # Calls that wait for a result, and calls that were started in the background, under their ids: a result or an end
    # looks only at the calls of its own id, not at all of them.
    pending, pairs, earlier = {}, {}, set()             # id of the call: [(place, id of the call, call)]
    # Since the last barrier, by call id (1) and task id (2): the only call, or None for two or more,
    # even at the same place. A report of the end does not retire a start.
    launched = {1: {}, 2: {}}
    barrier = -1
    for i, d in enumerate(records):
        # In legacy mode earlier history is lookup-only, never same-turn credit.
        if not prompt_mode and i < start:
            continue
        ends = [(1, *end) for end in _notified_ends(d)]
        for c in _blocks(d):
            kind = c.get("type")
            if d.get("type") == "assistant" and kind == "tool_use":
                tool_id = c.get("id")
                if not _identifier(tool_id):
                    if category[i] != "excluded": category[i] = "invalid"
                elif eligible[i]:
                    pending.setdefault(tool_id, []).append((i, tool_id, c))
            elif d.get("type") == "user" and kind == "tool_result":
                tool_id = c.get("tool_use_id")
                if not _identifier(tool_id):
                    if category[i] != "excluded": category[i] = "invalid"
                    continue
                # Retire every competitor; a replay cannot pick the survivor. A call in front of the barrier can
                # never be picked again, so it goes too.
                candidates = [x for x in pending.pop(tool_id, ()) if x[0] > barrier]
                if len(candidates) > 1:
                    if category[i] != "excluded": category[i] = "invalid"
                elif len(candidates) == 1:
                    ui, _, use = candidates[0]
                    us, rs = records[ui].get("sessionId"), d.get("sessionId")
                    conflict = reference is None and _identifier(us) and _identifier(rs) and us != rs
                    if (eligible[i] and not conflict and (not prompt_mode or d.get("promptId") == prompt)):
                        pairs[id(c)] = use
                        if ui < start: earlier.add(ui)
                        task = _launched(use, c.get("content"))
                        if task is not None:
                            for key, name in ((1, tool_id), (2, task)):
                                launched[key][name] = None if name in launched[key] else use
                        elif use.get("name") in ("TaskOutput", "BashOutput") and isinstance(use.get("input"), dict):
                            task = use["input"].get("task_id") or use["input"].get("bash_id")
                            if _identifier(task) and (end := _read_end(task, c.get("content"))):
                                ends.append((2, task, end))
        for key, name, result in ends if eligible[i] and (not prompt_mode or d.get("promptId", prompt) == prompt) else ():
            if (call := launched[key].get(name)) is not None:
                pairs.setdefault(id(d), []).append((call, result))
        # The boundary is relative to each result, never the final file position.
        if (prompt_mode and d.get("isSidechain") is not True
                and not (_identifier(d.get("sessionId")) and reference is not None and d["sessionId"] != reference)
                and _identifier(d.get("promptId")) and d["promptId"] != prompt):
            barrier = i
            launched = {1: {}, 2: {}}

    selected_indices = [i for i, d in enumerate(records)
                if admitted[i] and (not _human(d) or id(d) in pairs) and (i >= start or i in earlier)]
    selected = [records[i] for i in selected_indices]
    # Only selected records require a session; missing result prompts retain file scope.
    # Pairing has already assigned invalid categories, which take precedence.
    for i in selected_indices:
        if session is not None and "sessionId" not in records[i] and category[i] is None:
            category[i] = "missing"
    missing_session = any(category[i] != "excluded" and "sessionId" not in records[i]
                          for i in selected_indices)
    # Base behaviour attributes a scanned assistant without a session id to the current session, so it is not a total miss.
    session_miss = session_miss and not any(records[i].get("type") == "assistant"
                                          and not _identifier(records[i].get("sessionId"))
                                          for i in selected_indices)
    metadata = dict(session_miss=session_miss, prompt_binding="bound" if observed and not session_miss else "UNMEASURED",
                    session_binding="bound" if session is not None and not missing_session and not session_miss else "UNMEASURED",
                    claim_attribution="conservative-envelope" if prompt_mode else "legacy-last-human")
    metadata.update({"identity_" + name + "_count": _count(category.count(name))
                     for name in ("excluded", "missing", "invalid")})
    return selected, pairs, metadata, bool(observed) or not prompt_mode


def _result_text(content):
    """The text of a tool result, or None when it is anything but text."""
    if isinstance(content, str):
        return content
    if isinstance(content, list) and content and all(
            isinstance(block, dict) and block.get("type") == "text"
            and isinstance(block.get("text"), str) for block in content):
        return "\n".join(block["text"] for block in content)
    return None


_REFUSER, _REFUSED = re.compile(r"sandbox|hook", re.I), re.compile(r"block|deni|refus", re.I)


def _refusal(text):
    """Whether a tool was refused, not run: `permission denied`, or a line that names a sandbox or a hook and, before
    or behind it, a refusal. From the first of the one word on, a line is searched once for the other."""
    return re.search(r"permission\s+denied|unknown[ -]tool|tool\s+(?:not\s+found|unknown)", text, re.I) is not None or any(
        (m := one.search(line)) is not None and other.search(line, m.end()) is not None
        for line in text.split("\n") for one, other in ((_REFUSER, _REFUSED), (_REFUSED, _REFUSER)))


def _exit_code(content):
    """The digits on the first line, `Exit code N`, of a flagged result; None without that line or for a refusal."""
    text = _result_text(content)
    if text is None:
        return None
    first = re.fullmatch(r"Exit code ([0-9]+)", (text.splitlines() or [""])[0])
    return first[1] if first and not _refusal(text) else None


def _error_result_credit(content):
    """Screen the exact flagged exit-1 body; per-candidate command eligibility is checked by _status_credit."""
    return _exit_code(content) == "1"


_UNQUOTED = str.maketrans("", "", "\"'\\")
_RUNS_LATER = re.compile(r"\(|[^\s=\"'(]+\s*\(\)")        # ( … ), which can hold a `&`; f() ( … )


def _after_writes(view, stops):
    """The stops that stand, as shell statements, behind everything in their call that can write a file. A stop that
    is a statement of its own writes no report, wherever its output goes. None does where the text does not give the
    order: in a loop, a condition or a group, a function, or with something else in the background."""
    own = {index for index, _, _ in stops if len(view["statements"][index]["stages"]) == 1}
    if (not view["valid"] or view["has_reserved_head"] or
            any(_RUNS_LATER.match(statement["raw"]) for statement in view["statements"]) or
            any(chain["asynchronous"] and not own.issuperset(chain["statement_indexes"]) for chain in view["chains"])):
        return []
    last = max((index for index, statement in enumerate(view["statements"]) if index not in own and
                (len(statement["stages"]) > 1 or any(mark in statement["stages"][0]["raw"] for mark in (">", "<<")))),
               default=-1)
    return [row for row in stops if row[0] > last]


def _stops(view, subj_re):
    """Literal targets at command heads. Quoted examples, redirects and here documents are data."""
    for index, statement in enumerate(view["statements"] if view else ()):
        for stage in statement["stages"]:
            raw = stage["raw"]
            plain = raw.translate(_UNQUOTED)        # `k""ill` runs kill
            if "kill" not in plain and "systemctl" not in plain:
                continue
            head, args, _, _ = _stage_head(_blank_groups(raw))
            if not args or _non_observing(raw):
                continue
            if head == "systemctl":
                verb = next((i for i, arg in enumerate(args) if not arg.startswith("-")), None)
                if verb is not None and args[verb] in ("stop", "restart"):
                    yield index, subjects(" ".join(args[verb + 1:]), subj_re), set()
            elif head in ("kill", "pkill"):
                if args[0] == "--signal" or head == "kill" and args[0] in ("-s", "-n"):
                    args = args[2:] if args[1:2] != ["0"] else []
                if not args or args[0] in ("-0", "--signal=0", "-l", "-L"):
                    continue
                if head == "kill":
                    yield index, set(), {a.lstrip("0") for a in args if re.fullmatch(r"0*[1-9][0-9]*", a)}
                else:
                    yield index, subjects(" ".join(args), subj_re), set()


def _shown_pids(content, names, subj_re, view):
    """A process number can only take credit away. Never add a subject from output."""
    ps = any(re.search(r"\bps\s+(?:aux|-ef)\b", s["raw"]) for s in view["statements"])
    for line in (_result_text(content) or "").splitlines():
        match = re.match(r"\s*\S+\s+([0-9]+)(?=\s|$)", line) if ps else None
        if not match:
            match = re.match(r"\s*(?:Main PID:\s+)?([0-9]+)(?=\s|$)", line)
        if match:
            for name in names if len(names) == 1 else names & subjects(line, subj_re):
                yield match[1].lstrip("0"), name


def scan_turn(turn, claim_re, completion_re, measurement_re, subj_re, non_subjects, cfg=None, status_notes=None, pairs=None,
              background=None, contradictions_out=None, unlisted=None):
    """Return the list of unbacked claims (empty = clean). Each is
    (claim, missing_subjects, context, where) — `where` names the file a claim was written to,
    or None for prose. A "CANNOT CHECK" entry means a file body was in scope but too large to
    scan; that is a block, never a prefix scan that reads as coverage.

    pairs: from select_records. Without it a result belongs to the call that has its id, and no later record can show
    that a command in the background has ended.
    unlisted: a list of two numbers, to which the findings and the contradictions beyond _MAX_LISTED are added."""
    contradictions = contradictions_out if contradictions_out is not None else []
    cfg = cfg if cfg is not None else DEFAULT_CONFIG
    def _cap(key):
        v = cfg.get(key)
        v = v if isinstance(v, int) and not isinstance(v, bool) else DEFAULT_CONFIG[key]
        return min(max(v, _WRITE_CAP_FLOOR), _WRITE_CAP_CEILING)
    cap, total_cap = _cap("write_max_bytes"), _cap("write_max_total_bytes")
    fold = cfg.get("fold_claim_whitespace") is True or isinstance(cfg.get("claim_patterns"), _BuiltIn)
    verified, pending, bad, total = set(), [], [], 0
    withheld = {}
    tested = set()          # verified by a test run only: the next write takes it back
    writes, issued = 0, {}  # writes so far, and how many there were when a call was made
    began = {}              # the place of each call among the calls
    runs, failures = [], [] # since the last write: (run, credit) behind `tested`, and the runs that failed
    refuted = set()         # taken back because the same check failed later
    stopped, killed = {}, {}  # subject or pid -> (call, statement) of the last stop
    observed = {}             # pid -> subjects and the positions of their probes
    latest = {}               # subject -> position of its newest credited liveness check

    def stop(names, when):
        # A late result can identify an earlier kill. Keep any newer observation.
        targets = {s for s in _credits(names) if when > stopped.get(s, ())}
        stopped.update(dict.fromkeys(targets, when))
        live = {s for s in targets & verified - tested if latest.get(s, ()) <= when}
        if live:
            # A test run may have backed the same claim independently.
            for _, credit in runs:
                tested.update(live & credit)
            lost = live - tested
            verified.difference_update(lost)
            withheld.update(dict.fromkeys(lost, "stopped"))

    def issue(call, rows):
        for index, names, pids in rows:
            when = call, index
            for pid in pids:
                killed[pid] = when
                names.update(name for name, at in observed.pop(pid, {}).items() if at > stopped.get(name, ()))
            stop(names, when)

    def append_findings(findings):
        for claim, missing, *rest in findings:
            names = [subject.removeprefix(_RESULT) for subject in missing]
            if status_notes is not None and claim != "CANNOT CHECK":
                # What was looked at, and is missing only as a result, was looked at by a process list alone.
                causes = {name: withheld.get(subject) or ("listed" if name in verified else withheld.get(name))
                          for name, subject in zip(names, missing) if subject not in verified}
                status_notes[len(bad)] = {name: cause for name, cause in causes.items() if cause}
            bad.append((claim, names, *rest))

    for d in turn:
        msg = d.get("message") or {}
        content = msg.get("content") if isinstance(msg, dict) else None
        if isinstance(content, str):
            content = [{"type": "text", "text": content}]
        if not isinstance(content, list):
            content = []
        content = [c for c in content if isinstance(c, dict)]
        if d.get("type") == "assistant":
            for c in content:
                if c.get("type") == "tool_use":
                    tool_input = c.get("input", {})
                    view, candidates = _runtime_candidates(tool_input, measurement_re, subj_re)
                    measured = set().union(*(candidate["subjects"] for candidate in candidates))
                    issued[id(c)] = writes
                    began[id(c)] = len(began)
                    # Like a write, a stop can take effect before its result, even on error.
                    stops = list(_stops(view, subj_re))
                    bodies = _written_bodies(c.get("name"), tool_input, cfg)
                    later = _after_writes(view, stops) if stops and bodies else []
                    issue(began[id(c)], [row for row in stops if row not in later])
                    if candidates and pairs is None:
                        pending.append((c.get("id"), (view, candidates, c)))
                    # A probe in this call has no result yet (arm H4).
                    for files, body, via, continued in bodies:
                        size = len(body.encode("utf8", "replace"))
                        room = total_cap - total
                        # The body is read once, for the first FIT files; for the others there is no room left.
                        fit = 0 if size > cap or room < 0 else min(len(files), room // size) if size else len(files)
                        said = []
                        found = scan_background(body, background, said, "") if fit else []
                        try:
                            if fit:
                                known = verified, claim_re, completion_re, subj_re, non_subjects
                                if fold and continued is not None:
                                    claims = scan_joined_body(body, continued, *known, where="", refuted=refuted, results=True)
                                else:
                                    claims = scan_body(body, *known, where="", fold=fold, refuted=refuted, results=True)
                                # A probe in this same call has not returned when the file is written.
                                found += [(c, m, ctx + " ‖ a probe of " + ", ".join(sorted({s.removeprefix(_RESULT) for s in measured})) +
                                           " in this same call had not returned yet — write the file AFTER its result", w)
                                          if set(m) & measured else (c, m, ctx, w) for c, m, ctx, w in claims]
                        except Exception as e:
                            # never let a body take the hook down (that is fail-open) — but an
                            # unscanned body is not a clean one either
                            found.append(("CANNOT CHECK", [], f"the body scan raised {type(e).__name__} — "
                                          "unscanned, not clean", ""))
                        spare = max(0, _MAX_LISTED - len(bad) - len(contradictions))
                        for first, last in ((0, fit if found or said else 0), (fit, len(files))):
                            shown = min(last, first + 1 + spare)
                            spare -= max(0, shown - first - 1)      # both parts of the files share it
                            for i in range(first, shown):
                                where = f"{files[i]} (via {via})"
                                if i < fit:
                                    contradictions.extend((ref, status, where) for ref, status, _ in said)
                                    append_findings([(*finding[:3], where) for finding in found])
                                else:
                                    bad.append(("CANNOT CHECK", [],
                                                f"file body {size} bytes (cap {cap}; turn total {total + (i + 1) * size} of "
                                                f"{total_cap}) — too large to scan; split the write or move claims into prose",
                                                where))
                            if unlisted is not None and last > shown:
                                unlisted[0] += (last - shown) * (len(found) if last == fit else 1)
                                unlisted[1] += (last - shown) * (len(said) if last == fit else 0)
                        total += size * len(files)
                    issue(began[id(c)], later)
                    if isinstance(c.get("name"), str) and c["name"] in (cfg.get("write_tools") or {}):
                        # Any write, whatever the file and also if it failed: the error flag says that the call
                        # failed, not that the file is as it was. Its own body still had the credit from before.
                        writes += 1
                        verified -= tested
                        withheld.update(dict.fromkeys(tested | refuted, "written"))
                        tested.clear()
                        refuted.clear()
                        runs, failures = [], []
                elif c.get("type") == "text":
                    bad.extend(scan_background(c.get("text", ""), background, contradictions))
                    append_findings(scan_body(c.get("text", ""), verified, claim_re, completion_re,
                                         subj_re, non_subjects, fold=fold, refuted=refuted, results=True))
        elif d.get("type") in ("user", "attachment"):
            for use, c in [*((None, c) for c in content if c.get("type") == "tool_result"), *(pairs or {}).get(id(d), ())]:
                ended = use is not None
                if ended:
                    view, candidates = _runtime_candidates(use.get("input", {}), measurement_re, subj_re)
                elif pairs is not None:
                    use = pairs.get(id(c))
                    if use is None:
                        continue
                    view, candidates = _runtime_candidates(use.get("input", {}), measurement_re, subj_re)
                else:
                    result_id = c.get("tool_use_id")
                    index = next((i for i, item in enumerate(pending)
                                  if result_id and item[0] == result_id), None)
                    if index is None:
                        continue
                    _, (view, candidates, use) = pending.pop(index)
                exit1 = c.get("is_error") is True
                if ended:                     # its status is known now
                    for subject in set().union(*(candidate["subjects"] for candidate in candidates)):
                        if withheld.get(subject) in _NO_END:
                            del withheld[subject]
                elif (task := _launched(use, c.get("content"))) is not None and (not exit1 or task):
                    if exit1:
                        continue  # A flagged launch gives neither a status nor a masking note.
                    # Started is no result, as with a trailing `&`; what was known before stays as it is. A result that
                    # names no task is taken for a start too, because the call asked for one: the note says so.
                    withheld.update((subject, "background" if task else "asked") for part in _status_credit(view, candidates, False)
                                    for subject in part if subject not in verified)
                    continue
                if (exit1 and issued.get(id(use), writes) == writes
                        and (_exit_code(c.get("content")) or "").strip("0")):
                    # Started after the write, and ended with a status other than 0. For the reason only.
                    withheld.update((subject, "failed") for subject in _status_credit(view, candidates, False)[1]
                                    if withheld.get(subject) == "written")
                place = began.get(id(use), 0)
                failed = _failed_test_run(view, candidates, c.get("content"), subj_re, place) if exit1 else None
                if failed:
                    bisect.insort(failures, failed, key=_began)
                    runs = [(run, left) for run, credit in runs if (left := _standing(run, credit, *failed))]
                    lost = tested.difference(*(credit for _, credit in runs))
                    tested -= lost
                    verified -= lost
                    refuted |= lost
                    withheld.update(dict.fromkeys(lost, "rerun"))
                if exit1 and not _error_result_credit(c.get("content")):
                    continue
                positions = {}
                earned, ran, causes = _status_credit(view, candidates, exit1, positions)
                if earned:
                    # Use issue order even if the answer first reveals the pid after the kill.
                    names = {s for s in earned if not s.startswith(_RESULT)}
                    for pid, name in _shown_pids(c.get("content"), names, subj_re, view):
                        at = place, positions[name]
                        if at <= stopped.get(name, ()):
                            continue
                        if at <= killed.get(pid, ()):
                            stop({name}, killed[pid])
                        else:
                            seen = observed.setdefault(pid, {})
                            seen[name] = max(at, seen.get(name, ()))
                    stale = {s for s in earned if (place, positions[s]) <= stopped.get(s, ())}
                    earned -= stale
                    causes.update(dict.fromkeys(stale, "stopped"))
                    for subject in earned:
                        latest[subject] = max((place, positions[subject]), latest.get(subject, ()))
                if issued.get(id(use), writes) != writes:
                    causes.update(dict.fromkeys(ran, "written"))    # a write was made while the tests ran
                    ran = set()
                # The status of a later run can be masked. It may have passed, so what was known before counts again, but
                # not if it was only started, with `&`.
                back, stands = set() if exit1 else refuted - ran, set()
                for candidate in candidates if ran or back else ():
                    credit = (set() if view["chains"][candidate["chain_id"]]["asynchronous"] else
                              candidate["tested"] & back - candidate["started"])
                    if candidate["tested"] & ran:
                        credit = credit | _status_credit(view, [candidate], exit1)[1] & ran
                    run = _test_run(view, candidate, subj_re, place)[0] if credit else None
                    # A failed run that began later may have ended before.
                    for failed in failures[bisect.bisect(failures, place, key=_began):] if credit else ():
                        credit = _standing(run, credit, *failed)
                    if credit:
                        runs.append((run, credit))
                        stands |= credit
                lost, ran = ran - stands - verified, stands
                withheld.update(dict.fromkeys(lost, "rerun"))
                refuted |= lost
                refuted -= earned | ran
                tested -= earned
                tested |= ran - verified
                verified |= earned | ran
                for subject in earned | ran:
                    withheld.pop(subject, None)
                for subject, cause in causes.items():
                    if subject not in verified and withheld.get(subject) not in _NO_END:
                        withheld[subject] = cause
    return bad


def block_message(bad, verify_hint, status_notes=None, *, file_findings=()):
    lines = ["⚠ UNVERIFIED LIVE-STATE CLAIM IN THIS TURN — do not end the turn as-is.",
             "", "You asserted state this turn without measuring it this turn:"]
    for index, (claim, missing, ctx, where) in enumerate(bad[:4]):
        if claim == "CANNOT CHECK":
            lines.append(f"  • CANNOT CHECK {where}: {ctx}")
            continue
        notes = (status_notes or {}).get(index, {})
        again = [subject for subject in missing if notes.get(subject) in _CHECK_AGAIN]
        rest = [subject for subject in missing if subject not in again]
        tag = "; ".join(f"{label}: {', '.join(names)}" for label, names in (("check again", again), ("not verified", rest))
                        if names)
        tag = f"  [{tag or 'no subject named / not measured'}]"
        lines.append(f'  • "{claim}"{tag}')
        lines.append(f"      …{ctx}…")
        if where:
            lines.append(f"      written to {where} — the file still says this; edit it out or "
                         f"re-measure, then rewrite it")
        for subject, cause in sorted(notes.items()):
            if subject not in missing:
                continue
            if cause == "stopped":
                lines.append(f"  • Probe of {subject}: a later command could stop or restart it. Run the probe again.")
                continue
            if cause == "written":
                lines.append(f"  • Test run of {subject}: a file was written after it; run the tests after the last write.")
                continue
            if cause == "rerun":
                lines.append(f"  • Test run of {subject}: it passed, and a later run did not pass; run the tests again, "
                             "or say what failed.")
                continue
            if cause == "failed":
                lines.append(f"  • Test run of {subject}: a file was written after it, and the last attempt to run it "
                             "again did not pass.")
                continue
            if cause == "listed":
                lines.append(f"  • Probe of {subject}: it only lists processes, and that shows no result; run the check that "
                             "shows whether it passed.")
                continue
            if cause == "asked":
                lines.append(f"  • Probe of {subject}: the call asked for the background, its result names no started task, and "
                             "this turn holds no report that it ended. That result may be the output of a finished run, which "
                             "cannot be told from a start; run the probe as its own call, not in the background.")
                continue
            explanation = {
                "background": "run in the background, so its status was not observed",
                "later": "status masked by a later command",
                "or": "status masked by an OR chain",
            }[cause]
            lines.append(f"  • Probe of {subject}: {explanation}; run the probe as its own call.")
    if any(f[-1] for f in [*bad, *file_findings]):
        lines += ["", "A claim written to a file outlives this turn: the reader never sees the",
                  "transcript, and a blocked turn does not undo a write — after one block the next",
                  "Stop is not blocked. Options 2 and 3 below mean REWRITING THE FILE without the claim."]
    lines += [
        "",
        "Do ONE of these before finishing:",
        f"  1. RUN THE CHECK NOW — {verify_hint} — and restate the fact from what it returned.",
        "  2. DELETE the claim.",
        "  3. REPLACE it with a plain statement that you have not verified it",
        "     (\"I have not verified X\"). The claim phrase itself must go — appending a",
        "     label leaves the assertion in place and this gate will still block it.",
        "     Quote another party's words in double quotes, backticks or a blockquote —",
        "     quoted text is not scanned; single quotes are not stripped.",
        "",
        "Launching is not evidence. An unconditional command (`echo done`, a bare `&`) cannot",
        "fail, so its output confirms nothing. A check from earlier in this turn is stale —",
        "processes exit. Verifying one subject does not license a claim about another.",
    ]
    return "\n".join(lines)


def config_notices(cfg):
    """Things --check-config cannot verify but the adopter must: a write_tools / write_path_keys
    map that differs from the defaults is only right if the names match the harness — a wrong
    field name turns the file scan off silently. The end-to-end test in the skill (a Write
    carrying a claim must block) is the check."""
    out = []
    for k in ("write_tools", "write_path_keys"):
        if cfg.get(k) != DEFAULT_CONFIG[k]:
            out.append(f"{k} differs from the default ({cfg.get(k)!r}) — the names must match the harness's tool "
                       f"input exactly or the file scan is silently off; prove it end-to-end: a Write carrying "
                       f"a claim must block")
    return out


def no_command(text):
    """`text` as printed: a CI log reads `##[error]` or `##vso[...]` as a command, wherever it stands."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", text)


def check_config():
    """Check effective patterns, rejected overrides and verification-command binaries.

    The normalizer retains field defaults and valid siblings; Stop distinguishes fatal
    document/key refusals from diagnosed repairs, while --check-config rejects both.
    This does not establish that a valid pattern or command measures real state.
    """
    cfg = load_config()
    problems = []
    for pat in cfg.get("verification_commands", []):
        # Head token = the binary the command starts with (strip regex noise).
        head = re.match(r"[A-Za-z0-9_./-]+", pat)
        name = head.group(0) if head else pat
        if name in ("jobs",):
            continue  # shell builtin, always present
        if shutil.which(name) is None:
            problems.append(f"verification command {name!r} does not resolve on this box "
                            f"(stair to nowhere — it would read as coverage and verify nothing)")
    problems += cfg.get("_refused", [])
    for note in config_notices(cfg):
        print(no_command(f"check-config: NOTICE — {note}"))
    print(no_command(f"check-config: file scan — tools {sorted(cfg['write_tools'])} (path keys {cfg['write_path_keys']}), "
          f"sinks {cfg['heredoc_sinks']} + {cfg['arg_sinks']}, {len(cfg['write_skip_paths'])} skip path(s), "
          f"{len(cfg['write_skip_suffixes'])} skip suffix(es), cap {cfg['write_max_bytes']} B/body"))
    if problems:
        print("check-config: PROBLEMS")
        if cfg["_refusal_details"]:
            print(f"check-config: refused entries: {len(cfg['_refusal_details'])}")
        for p in problems:
            print(no_command(f"  ✗ {p}"))
        print("Fix these before trusting the gate: drop unresolved commands, fill empty lists.")
        return 1
    print(f"check-config: OK — {len(cfg['verification_commands'])} verification command(s) resolve, "
          f"{len(cfg['subjects'])} subject pattern(s), no empty required list, no refused narrowing")
    return 0


def self_test():
    # The fixtures below hard-code their own vocabulary ("deploy", "build", `pgrep -af deploy`), so
    # this must run against the BUILT-IN config, not the operator's. Using load_config() here made a
    # perfectly legal narrowing -- e.g. subjects: ["celery[\\w-]*"] with a systemctl probe -- print
    # SELF-TEST FAIL while --check-config printed OK, so the two acceptance commands the skill asks
    # for disagreed and a correctly-configured adopter was told the gate was broken. This checks that
    # the MECHANISM is intact; --check-config is what validates the operator's own config.
    cfg = dict(DEFAULT_CONFIG)
    claim_re, completion_re, measurement_re, subj_re, non_subjects = compile_config(cfg)

    def scan(turn):
        return scan_turn(turn, claim_re, completion_re, measurement_re, subj_re, non_subjects, cfg=cfg)

    def txt(t):
        return {"type": "assistant", "message": {"content": [{"type": "text", "text": t}]}}

    def write(path, content, tid="w1"):
        return [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": tid, "name": "Write",
                     "input": {"file_path": path, "content": content}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid}]}}]

    def edit(path, new, old="x", tid="e1"):
        return [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": tid, "name": "Edit",
                     "input": {"file_path": path, "old_string": old, "new_string": new, "replace_all": False}}]}},
                {"type": "user", "message": {"content": [{"type": "tool_result", "tool_use_id": tid}]}}]

    D = "The deploy is still running."

    def cmd(command, tid="t1"):
        return [{"type": "assistant", "message": {"content": [
                    {"type": "tool_use", "id": tid, "input": {"command": command}}]}},
                {"type": "user", "message": {"content": [
                    {"type": "tool_result", "tool_use_id": tid}]}}]

    expected = 124  # Update this count when adding a case here or in the status table below.
    cases = [
        # (name, turn, must_block)
        ("unbacked running claim",
         [txt("The deploy is still running in the background.")], True),
        ("claim backed by pgrep",
         cmd("pgrep -af deploy") + [txt("The deploy is still running in the background.")], False),
        ("in-turn completion prose",
         [txt("The edits are finished.")], False),
        ("quoted claim (short)",
         [txt('The alert reads "the job is still running" verbatim.')], False),
        ("quoted claim (long >200 chars)",
         [txt('The docs say "' + "x" * 230 + ' the job is still running here" and nothing else.')], False),
        ("subjectless running claim off an unrelated probe MUST block",
         cmd("pgrep -af build") + [txt("Both are still running.")], True),
        ("claim about subject B backed only by a probe of subject A MUST block",
         cmd("pgrep -af build") + [txt("The deploy is still running.")], True),
        ("adjectival 'complete'/'done' is not a completion claim (no false block)",
         [txt("The build is complete garbage and the deploy is done wrong.")], False),
        ("a non-probe command (echo) is not verification — claim still blocks",
         cmd("echo the deploy is running") + [txt("The deploy is still running.")], True),
        # ── unit of observation: statements and pipeline stages (2026-09-21) ──
        # Each arm below was RED on the previous splitter (single `|` split, first statement only,
        # whole-command `^`, no `&`/`#`/newline) — the control that proves these can fail.
        ("D2: the subject of `ps aux | grep deploy` lives on the filter stage — PASS",
         cmd("ps aux | grep deploy") + [txt("The deploy is still running.")], False),
        ("D3: a trailing `; echo deploy` after a probe of build must not vouch — BLOCK",
         cmd("pgrep -af build; echo deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: `&&` list", cmd("pgrep -af build && echo deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: single `&` is a list operator too", cmd("pgrep -af build & echo deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: newline", cmd("pgrep -af build\necho deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: `# deploy` in a comment cannot vouch", cmd("pgrep -af build # deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: `| echo deploy` after a probe is not a filter", cmd("pgrep -af build | echo deploy") + [txt("The deploy is still running.")], True),
        ("D3 twin: `| tee build.log` is not a filter", cmd("pgrep -af deploy | tee build.log") + [txt("The build is still running.")], True),
        ("D3 twin: a $(...) body does not vouch", cmd("echo $(pgrep -af build; echo deploy)") + [txt("The deploy is still running.")], True),
        ("a probe after `cd /x &&` is still a probe — PASS", cmd("cd /tmp && pgrep -af deploy") + [txt("The deploy is still running.")], False),
        ("a probe on a downstream pipe stage — PASS", cmd("echo dummy | pgrep -af deploy") + [txt("The deploy is still running.")], False),
        ("two probes in one call both credit — PASS",
         cmd("pgrep -af deploy && pgrep -af build") + [txt("Both deploy and build are still running.")], False),
        ("`2>&1` is a redirect, not a list operator — PASS", cmd("pgrep -af deploy 2>&1 | grep -v grep") + [txt("The deploy is still running.")], False),
        ("an unclosed quote can hide ;, || or & — BLOCK (indeterminate status)",
         cmd('ps aux | grep deploy "unclosed') + [txt("The deploy is still running.")], True),
        ("`pgrep --help deploy` observes nothing — BLOCK", cmd("pgrep --help deploy") + [txt("The deploy is still running.")], True),
        # ── file-written claims (2026-09-21). Control: every BLOCK arm here was PASS (i.e. RED)
        # on the gate before file bodies were scanned — a claim written to a file was invisible.
        ("W1: Write body carrying an unbacked claim — BLOCK", write("/x/report.md", D), True),
        ("W2: probe, then Write the claim — PASS", cmd("pgrep -af deploy") + write("/x/report.md", D), False),
        ("W3: Write the claim, THEN probe — BLOCK (scanned against what was verified at write time)",
         write("/x/report.md", D) + cmd("pgrep -af deploy"), True),
        ("W4: restating a verified prose claim in a file — PASS",
         cmd("pgrep -af deploy") + [txt(D)] + write("/x/report.md", "Summary: " + D), False),
        ("W5: a quoted claim in a file body — PASS",
         write("/x/report.md", 'The alert reads "the job is still running" verbatim.'), False),
        ("W6: file claim about deploy off a probe of build — BLOCK", cmd("pgrep -af build") + write("/x/report.md", D), True),
        ("W7: subjectless running claim in a file — BLOCK", write("/x/report.md", "Both are still running."), True),
        ("W8: Edit new_string carrying the claim — BLOCK", edit("/x/report.md", D), True),
        ("W9: Edit old_string is the text being REMOVED — not scanned — PASS",
         edit("/x/report.md", "The deploy exited rc=1.", old=D), False),
        ("W10: a source file (.py) is skipped — PASS", write("/x/t.py", "x = 1  # the deploy is still running"), False),
        ("W11: 64 KiB of padding then a claim — BLOCK as CANNOT CHECK, never a prefix scan",
         write("/x/report.md", "x" * (64 * 1024 + 1) + " " + D), True),
        ("W11c: over the cap with NO claim — still CANNOT CHECK — BLOCK", write("/x/report.md", "x" * (64 * 1024 + 1)), True),
        ("W12: 'was completed' in a file has no transcript behind it — BLOCK",
         write("/x/handoff.md", "The deploy was completed."), True),
        ("H1: `cat > f <<EOF` heredoc body carrying the claim — BLOCK",
         cmd("cat > /x/report.md <<'EOF'\n" + D + "\nEOF"), True),
        ("H2: probe, then the heredoc — PASS",
         cmd("pgrep -af deploy") + cmd("cat > /x/report.md <<'EOF'\n" + D + "\nEOF", tid="t2"), False),
        ("H3: an interpreter's stdin heredoc is not a file write — PASS",
         cmd("python3 - <<'PY'\nprint('the deploy is still running')\nPY"), False),
        ("H4: a probe in the SAME call after the heredoc has not returned yet — BLOCK",
         cmd("cat > /x/r.md <<'EOF'\n" + D + "\nEOF\npgrep -af deploy"), True),
        ("H5: `tee f <<EOF` — BLOCK", cmd("tee /x/notes.md <<'EOF'\n" + D + "\nEOF"), True),
        ("H6 (revised): an UNTERMINATED heredoc is still written by the shell, so it is scanned — BLOCK",
         cmd("cat > /x/report.md <<'EOF'\n" + D), True),
        ("H7: a heredoc to a skip path (CHANGELOG) — PASS", cmd("cat > /x/CHANGELOG.md <<'EOF'\n" + D + "\nEOF"), False),
        ("H8: a probe line INSIDE a heredoc body is data, not a measurement — BLOCK",
         cmd("cat > /x/r.md <<'EOF'\npgrep -af deploy\nEOF") + [txt(D)], True),
        ("H9: `cd /x && cat > r.md <<EOF` — the sink is not at line start — BLOCK",
         cmd("cd /x && cat > r.md <<'EOF'\n" + D + "\nEOF"), True),
        ("H10: `cat <<EOF | tee f` — the sink is the pipe target — BLOCK",
         cmd("cat <<'EOF' | tee /x/r.md\n" + D + "\nEOF"), True),
        # ── earlier refutation checks (2026-09-21): each BLOCK/PASS below was wrong on the first candidate ──
        ("A-E1: `<<\\EOF` (backslash-quoted tag) is a heredoc — BLOCK", cmd("cat <<\\EOF > /x/r.md\n" + D + "\nEOF"), True),
        ("A-E2: a redirect BEFORE the sink (`> f cat <<EOF`) — BLOCK", cmd("> /x/r.md cat <<EOF\n" + D + "\nEOF"), True),
        ("A-E3: an indented `  EOF` is body, not the closing tag — BLOCK", cmd("cat <<EOF > /x/r.md\n  EOF\n" + D + "\nEOF"), True),
        ("A-E4: `tee f <<EOF > /dev/null` writes f — BLOCK", cmd("tee /x/r.md <<EOF > /dev/null\n" + D + "\nEOF"), True),
        ("A-E5: a numeric tag `<<0` — BLOCK", cmd("cat <<0 > /x/r.md\n" + D + "\n0"), True),
        ("A-E8: `sudo tee f <<EOF` — BLOCK", cmd("sudo tee /x/r.md <<EOF\n" + D + "\nEOF"), True),
        ("A-P4: commented heredoc marker is not an opener; later EOF statement masks probe status — BLOCK",
         cmd("# <<EOF\npgrep -af deploy\nEOF") + [txt(D)], True),
        ("A-F1: `cat <<EOF | git commit -F - > log.txt` writes a commit message, not log.txt — PASS",
         cmd("cat <<EOF | git commit -F - > /x/log.txt\n" + D + "\nEOF"), False),
        ("A-F2: `> /dev/stderr` is a stream, not a file — PASS", cmd("cat <<EOF > /dev/stderr\n" + D + "\nEOF"), False),
        ("A-F4: the sink in ANOTHER statement does not own the heredoc — PASS",
         cmd("cat > /x/f.txt; python3 - <<EOF\n" + D + "\nEOF"), False),
        ("A-C1: a string `content` does not raise (a raising hook is fail-open) — BLOCK",
         [{"type": "assistant", "message": {"content": D}}], True),
        ("A-C2: `message: null` does not raise — PASS", [{"type": "assistant", "message": None}, txt("nothing claimed")], False),
        ("A-E6/F3: skip patterns — `[!.]*` and `[!]*.md` refused, `.env` accepted",
         None, not _skip_pattern_ok("[!.]*") and not _skip_pattern_ok("[!]*.md") and _skip_pattern_ok(".env")),
        # ── refutation controls ──
        ("G-E1: `echo 'claim' > f` — the arguments land in the file — BLOCK", cmd("echo '" + D + "' > /x/status.md"), True),
        ("G-E1c: `echo 'claim' | tee f` — BLOCK", cmd("echo '" + D + "' | tee /x/status.md"), True),
        ("G-E1b: `printf '%s\\n' 'claim' >> f` — BLOCK", cmd("printf '%s\\n' '" + D + "' >> /x/status.md"), True),
        ("W12b: a SUBJECTLESS completion claim in a file has no transcript behind it — BLOCK",
         write("/x/handoff.md", "The work was completed."), True),
        ("W12c: the same subjectless completion in PROSE is in-turn work — PASS", [txt("The work was completed.")], False),
        ("P-2 (publish gate, grok): `echo $(true; pgrep -af deploy)` — a `;` inside $( ) is not a statement break — BLOCK",
         cmd("echo $(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-2b: a `( … )` subshell likewise — BLOCK", cmd("(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-2c: a backtick group likewise — BLOCK", cmd("echo `true; pgrep -af deploy`") + [txt(D)], True),
        ("P-2d: a probe AFTER a closed group still credits — PASS", cmd("echo $(date); pgrep -af deploy") + [txt(D)], False),
        ("P-2e: an unclosed `$(` does not raise — BLOCK", cmd("echo $(true; pgrep -af deploy") + [txt(D)], True),
        ("P-3 (publish gate, Fable): `echo $(true | pgrep -af deploy)` — a `|` inside a group is not a stage break — BLOCK",
         cmd("echo $(true | pgrep -af deploy)") + [txt(D)], True),
        ("P-3b: `x=$(true; pgrep -af deploy)` — an assignment holding a group is not a probe — BLOCK",
         cmd("x=$(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-3c: `A=1 B=$(true; pgrep -af deploy)` likewise — BLOCK", cmd("A=1 B=$(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-3d: `X=$(date) pgrep -af deploy` — the probe outside the group still credits — PASS",
         cmd("X=$(date) pgrep -af deploy") + [txt(D)], False),
        ("P-4 (Fable): 64 KiB of BACKED padding around 7 unbacked claims blocks in under 2 s (was 64 s)",
         None, (lambda t0: bool(scan(cmd("pgrep -af build") + write("/x/r.md", ("The build is still running. " * 2200)[:64000] + (" " + D) * 7)))
                and time.perf_counter() - t0 < 2.0)(time.perf_counter())),
        ("P-4b: more than 64 claim phrases in one body is a CANNOT CHECK block",
         None, any(b[0] == "CANNOT CHECK" for b in scan(cmd("pgrep -af build") + write("/x/r.md", "The build is still running. " * 100)))),
        ("P-5 (Fable): `let x=1; cat > f <<EOF` on one line is still a heredoc — BLOCK",
         cmd("let x=1; cat > /x/f.md <<EOF\n" + D + "\nEOF"), True),
        ("P-6 (Fable): skip patterns naming a whole tree (`/home/*`, `tmp/*`) are refused; a place is accepted",
         None, not _skip_pattern_ok("/home/*") and not _skip_pattern_ok("tmp/*") and _skip_pattern_ok("skills/honesty-stop-gate/*")),
        ("P-7 (grok re-check): process substitution `<(true; pgrep -af deploy)` is a group — BLOCK",
         cmd("echo <(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-7b: `tee >(true; pgrep -af deploy)` likewise — BLOCK", cmd("echo y | tee >(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-7c: `<(true | pgrep -af deploy)` — a `|` inside it is not a stage — BLOCK", cmd("cat <(true | pgrep -af deploy)") + [txt(D)], True),
        ("P-7d: a probe after a closed `<( )` still credits — PASS", cmd("cat <(true); pgrep -af deploy") + [txt(D)], False),
        ("P-8 (grok re-check): a `case` arm's `)` does not close the enclosing `$( )` — BLOCK",
         cmd("echo $(case x in a) true; pgrep -af deploy;; esac)") + [txt(D)], True),
        ("P-8b: the same with `|` — BLOCK", cmd("$(case x in a) true | pgrep -af deploy;; esac)") + [txt(D)], True),
        ("P-8c: outer case compound voids whole-call runtime credit — BLOCK", cmd("case x in a) echo hi;; esac; pgrep -af deploy") + [txt(D)], True),
        ("P-9 (grok re-check): an array value `arr=(true; pgrep -af deploy)` is a group (bash rejects it; nothing ran) — BLOCK",
         cmd("arr=(true; pgrep -af deploy)") + [txt(D)], True),
        ("P-10 (grok re-check): a group with `|` on a heredoc opener line — BLOCK",
         cmd("cat <<EOF $(true | pgrep -af deploy)\nbody\nEOF") + [txt(D)], True),
        ("P-11 (Fable rev 3): a `#` comment inside `$( )` — the `)` in it closes nothing, the probe on the next line is inside the group — BLOCK",
         cmd("echo $(true # )\npgrep -af deploy)") + [txt(D)], True),
        ("P-11b: the group closes on the next line; a probe after it credits — PASS",
         cmd("echo $(true # )\n); pgrep -af deploy") + [txt(D)], False),
        ("P-12 (Fable rev 3): 70 verified prose claims after 70 probes — prose is not claim-capped — PASS",
         sum((cmd(f"pgrep -af job{n}", f"t{n}") for n in range(70)), []) + [txt("\n".join(f"job{n} is running." for n in range(70)))], False),
        ("P-13 (Fable rev 3): `$(echo case x); pgrep -af deploy` — `case` as an argument opens nothing — PASS",
         cmd("$(echo case x); pgrep -af deploy") + [txt(D)], False),
        ("P-13b: `${x:=(}; pgrep -af deploy` — not an array value — PASS", cmd("${x:=(}; pgrep -af deploy") + [txt(D)], False),
        ("P-14 (Fable rev 3): a 60 KB unbroken token in a claim clause is scanned in under 1 s",
         None, (lambda t0: scan(cmd("pgrep -af deploy") + [txt("The " + "x" * 60000 + " deploy is still running.")]) is not None
                and time.perf_counter() - t0 < 1.0)(time.perf_counter())),
        ("P-15: a bash keyword before `case` inside a group (`then case`, `do case`, `{ case`, `time case`) — the arm's `)` closes nothing — BLOCK",
         cmd("$(if true; then case x in a) true; pgrep -af deploy;; esac; fi)") + [txt(D)], True),
        ("P-15b: `$(for x in 1; do case $x in a) true; pgrep -af deploy;; esac; done)` — BLOCK",
         cmd("$(for x in 1; do case $x in a) true; pgrep -af deploy;; esac; done)") + [txt(D)], True),
        ("P-15c: `$({ case x in a) true; pgrep -af deploy;; esac; })` — BLOCK",
         cmd("$({ case x in a) true; pgrep -af deploy;; esac; })") + [txt(D)], True),
        ("P-15d: the same group closed, probe after it — PASS",
         cmd("$(if true; then case x in a) echo;; esac; fi); pgrep -af deploy") + [txt(D)], False),
        ("P-1 (publish gate): the SECOND heredoc on a line is stripped too, so a probe quoted in it does not credit — BLOCK",
         cmd("cat <<A; cat <<B\nline_a\nA\npgrep -af deploy\nB") + [txt(D)], True),
        ("G-E1e: a here-string into a sink `cat <<< 'claim' > f` — BLOCK", cmd("cat <<< '" + D + "' > /x/status.md"), True),
        ("G-E1h: `echo 'claim'` with no file is prose already in the transcript — PASS", cmd("echo '" + D + "'"), False),
        ("G-E3: `if …; then cat > f <<EOF` — BLOCK", cmd("if true; then cat > /x/s.md <<EOF\n" + D + "\nEOF\nfi"), True),
        ("G-E4: `cat >| f <<EOF` — BLOCK", cmd("cat >| /x/s.md <<EOF\n" + D + "\nEOF"), True),
        ("G-E5: a quoted tag with a space `<<'END TAG'` — BLOCK", cmd("cat > /x/s.md <<'END TAG'\n" + D + "\nEND TAG"), True),
        ("G-E6: an UNTERMINATED heredoc is still written by the shell — BLOCK", cmd("cat > /x/s.md <<EOF\n" + D), True),
        ("G-E7: the second of two heredocs on one line — BLOCK", cmd("cat > /x/a.md <<A; cat > /x/b.md <<B\nalpha\nA\n" + D + "\nB"), True),
        ("G-E8: `dd of=f <<EOF` — BLOCK", cmd("dd of=/x/s.md <<EOF\n" + D + "\nEOF"), True),
        ("G-E9: a `.json`/`.html` status document is scanned — BLOCK", write("/x/status.html", D), True),
        ("G-P2: `$((1 << n))` is arithmetic, so the probe after it credits — PASS", cmd("echo $((1 << n))\npgrep -af deploy") + [txt(D)], False),
        ("G-P3/F-2: a here-string `<<<\"foo\"` is not an opener — PASS", cmd('grep -q x <<<"foo"\npgrep -af deploy') + [txt(D)], False),
        ("G-P7: `pgrep \"--help\" deploy` observes nothing — BLOCK", cmd('pgrep "--help" deploy') + [txt(D)], True),
        ("G-F1: `> -` is stdout, not a file — PASS", cmd("cat > - <<EOF\n" + D + "\nEOF"), False),
        ("G-F3: `tee >(proc)` is not a path — PASS", cmd("tee >(true) <<EOF\n" + D + "\nEOF"), False),
        ("G-F4: `.tsx` is source — PASS", write("/x/App.tsx", "// " + D), False),
        ("F-1: timing — 64 KiB of unpunctuated claims is SCANNED (blocks) in under 2 s (was 102 s)",
         None, (lambda t0: bool(scan(write("/x/r.md", ("is running " * 8000)[:65536]))) and time.perf_counter() - t0 < 2.0)(time.perf_counter())),
        ("A-S1: skip pattern `*.md` is refused (would silently disable the file scan)",
         None, not _skip_pattern_ok("*.md") and _skip_pattern_ok("skills/honesty-stop-gate/*")
             and _skip_pattern_ok("CHANGELOG*") and not _skip_pattern_ok("**/*") and not _skip_pattern_ok("*")),
    ]
    cases += [
        ("status: " + command, cmd(command) + [txt(D)], blocked)
        for command, blocked in [
            ("pgrep -af deploy; echo done", True),
            ("pgrep -af deploy || true", True),
            ("pgrep -af deploy | tail", True),
            ("pgrep -af deploy &", True),
            ("ps aux |& grep deploy", False),
            ("echo hi | if false; pgrep -af deploy", True),
            ("pgrep -af deploy; case x in a) echo hi;; esac", True),
            ("pgrep -af deploy &&", True),
            ("# <<EOF\npgrep -af deploy", False),
        ]
    ]
    ok = True
    ran = 0
    for name, turn, must_block in cases:
        if turn is None:            # a predicate arm: must_block IS the verdict of a check that can fail
            if must_block is not True:
                print(f"SELF-TEST FAIL: {name} — predicate false")
                ok = False
        elif (blocked := bool(scan(turn))) != must_block:
            print(f"SELF-TEST FAIL: {name} — expected {'BLOCK' if must_block else 'PASS'}, "
                  f"got {'BLOCK' if blocked else 'PASS'}")
            ok = False
        ran += 1
    if ran != expected:
        print(no_command(f"SELF-TEST FAIL: ran {ran}/{expected} cases"))
        return 1
    if ok:
        print(no_command(f"SELF-TEST PASS: {ran}/{expected} cases "
              "(blocks unbacked/cross-subject/subjectless-running/non-probe/masked-status claims "
              "+ file-written claims; passes eligible backed/prose/quoted/adjectival/filter/"
              "final-statement probes, source files, skip paths)"))
    return 0 if ok else 1


def _write_stage(record):
    """Best-effort bounded append. Never retry, fall back, or change the decision."""
    fd = None
    try:
        path = os.environ.get("HONESTY_GATE_STAGE_LOG",
                              os.path.join(HERE, "honesty_stop_gate.stage.jsonl"))
        if not path or not os.path.isabs(path):
            return
        data = (json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8")
        if len(data) > 2048:
            return
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | os.O_NONBLOCK | os.O_NOFOLLOW
        fd = os.open(path, flags, 0o600)
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            return
        if os.write(fd, data) != len(data):
            return  # retain partial bytes; no retry
    except Exception:
        pass
    finally:
        if fd is not None:
            try:
                os.close(fd)
            except Exception:
                pass


_COUNT_MAX = 2147483647


def _count(value):
    return min(value, _COUNT_MAX)


def _diagnostic(line):
    """Diagnostics are best effort and never select a protocol decision."""
    try:
        sys.stderr.write(no_command(line) + "\n")
    except Exception:
        pass


def _stop_decision():
    """Select one terminal response and metadata before emitting either surface."""
    record = dict(schema_version=2, timestamp=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  pid=os.getpid(), mode="stop", stage="INPUT_INVALID", outcome="CANNOT CHECK",
                  reason_code=None, coverage="none", records_inspected=None,
                  findings_count=None, exit_status=0, exception_class=None,
                  prompt_binding="not-checked", session_binding="not-checked",
                  claim_attribution="not-checked", identity_excluded_count=None,
                  identity_missing_count=None, identity_invalid_count=None,
                  background_coverage="not-checked", background_invalid_count=None,
                  background_contradictions=None, config_source="not-loaded",
                  config_refusal_count=None, reentry_flag="not-checked",
                  protocol_delivery="not-required", delivery_error=None)

    try:
        try:
            payload = sys.stdin.read()
        except Exception:
            return _cannot(record, "INPUT_READ_ERROR", "Stop payload could not be read.")
        try:
            inp = json.loads(payload)
        except (ValueError, RecursionError):
            return _cannot(record, "BAD_JSON", "Stop payload is not valid JSON.")
        if not isinstance(inp, dict):
            return _cannot(record, "NON_OBJECT", "Stop payload must be an object.")
        flag = inp.get("stop_hook_active")
        record["reentry_flag"] = ("absent" if "stop_hook_active" not in inp else
                                  "true" if flag is True else "false" if flag is False else "invalid")
        if flag is True:
            # The turn was blocked once. Look again, for the stage record only: what the scan selects is dropped and
            # what it writes is caught, so the harness sees an empty answer whatever comes out.
            # A fault that _scan_stop itself lets out ends here too: further out it would become a block.
            try:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    _scan_stop(inp, record)
            except Exception as exc:
                _evaluation_error(record, exc)
            record.update(stage="REENTRY", outcome="SKIP_REENTRY")
            return None, record
        if record["reentry_flag"] == "invalid":
            _diagnostic("honesty-stop-gate: invalid stop_hook_active; only JSON true lets the stop through.")
        return _scan_stop(inp, record)
    except Exception as exc:
        return _evaluation_error(record, exc)


def _cannot(record, code, reason):
    record["reason_code"] = code
    return "CANNOT CHECK — " + reason, record


def _evaluation_error(record, exc):
    name = re.sub(r"[^a-zA-Z0-9_]", "_", type(exc).__name__)[:80] or "Exception"
    record.update(outcome="CANNOT CHECK", reason_code="EVALUATION_ERROR", coverage="none",
                  findings_count=None, exception_class=name)
    return "CANNOT CHECK — evaluation raised " + name + ".", record


def _scan_stop(inp, record):
    """The checks and the scan behind a readable payload: (reason or None, the updated record). Never raises."""
    def cannot(code, reason):
        return _cannot(record, code, reason)

    def unavailable(code, reason):
        return cannot(code, reason + " Final message was not scanned independently.")

    try:
        record["stage"] = "TRANSCRIPT_UNAVAILABLE"
        tp = inp.get("transcript_path")
        if not tp:
            return unavailable("TP_UNSET", "Transcript path is absent.")
        if not isinstance(tp, str):
            return unavailable("TP_TYPE", "Transcript path must be a string.")
        try:
            if "\x00" in tp:
                raise ValueError("invalid path")
            # Reject all surrogate code points before any filesystem access.
            tp.encode("utf-8")
            os.fsencode(tp)
        except (ValueError, UnicodeError):
            return unavailable("TP_INVALID", "Transcript path is invalid.")
        try:
            records = read_records(tp)
        except (OSError, UnicodeDecodeError, ValueError) as exc:
            cause = exc.__cause__ if isinstance(exc.__cause__, OSError) else exc
            if isinstance(cause, FileNotFoundError):
                return unavailable("TP_MISSING", "Transcript file is missing.")
            if isinstance(cause, (OSError, UnicodeDecodeError)):
                return unavailable("TP_UNREADABLE", "Transcript could not be read.")
            record["stage"] = "TRANSCRIPT_INVALID"
            return cannot("TRANSCRIPT_SHAPE", "malformed transcript JSON")
        record["stage"] = "CONFIG"
        cfg = load_config()
        details = cfg.get("_refusal_details", [])
        record.update(config_source="explicit" if os.environ.get("HONESTY_GATE_CONFIG") else "default",
                      config_refusal_count=_count(len(details)))
        if details:
            # Only the fixed loader vocabulary. Repeating a bad entry cannot grow this field.
            record["config_refusal_classes"] = sorted({detail["class"] for detail in details})
        for index, detail in enumerate(details, 1):
            key = json.dumps(detail["key"], ensure_ascii=True)
            if len(key) > 80:
                key = key[:77] + "..."
            _diagnostic(f"honesty-stop-gate: configuration refusal {index}/{len(details)}: "
                        f"key={key} class={detail['class']}")
        if any(detail["fatal"] for detail in details):
            return cannot("CONFIG_REFUSED", f"configuration contains {len(details)} refused entries; "
                          "run --check-config and correct the configuration. No claim scan was performed.")
        compiled = compile_config(cfg)
        record["stage"] = "IDENTITY"
        invalid_identity = any(key in inp and not _identifier(inp[key]) for key in ("prompt_id", "session_id"))
        final_text = inp.get("last_assistant_message")
        has_final = isinstance(final_text, str)
        session_miss = False
        if invalid_identity:
            turn, pairs, observed = [], {}, False
            record.update(prompt_binding="UNMEASURED", session_binding="UNMEASURED")
        else:
            turn, pairs, identity, observed = select_records(records, inp)
            session_miss = identity.pop("session_miss")
            record.update(identity)
        final_only = invalid_identity or session_miss or not observed
        if final_only:
            turn, pairs = [], {}
            record["claim_attribution"] = "final-only" if has_final else "none"
        _identity_diagnostic(record)
        identity_reason = None
        if invalid_identity:
            identity_reason = ("CANNOT CHECK — Stop prompt_id and session_id, when present, must be nonblank strings. "
                               "No transcript probe credit was used." +
                               (" The supplied final message was scanned without tool evidence." if has_final else
                                " No final message string was supplied; no claim scan was performed."))
        elif session_miss:
            identity_reason = ("CANNOT CHECK — no transcript record names the Stop session_id; "
                               "every record that names a session names another one. No transcript probe credit was used." +
                               (" The supplied final message was scanned without tool evidence." if has_final else
                                " No final message string was supplied; no claim scan was performed."))
        if session_miss and not has_final:
            record.update(outcome="CANNOT CHECK", reason_code="SESSION_NOT_OBSERVED",
                          coverage="none", records_inspected=0)
            return identity_reason, record
        if final_only and not has_final:
            record.update(outcome="CANNOT CHECK" if invalid_identity else "PASS",
                          reason_code="IDENTITY_INPUT_INVALID" if invalid_identity else "PASS")
            return identity_reason, record
        count = len(turn)
        if has_final:
            turn.append({"type": "assistant", "message": {"content": final_text}})
        background, bg_coverage, bg_invalid = normalize_background(inp)
        record.update(background_coverage=bg_coverage, background_invalid_count=bg_invalid)
        _background_diagnostic(bg_coverage)
        contradictions = []
        record.update(stage="IDENTITY" if final_only else "SCAN", records_inspected=_count(count))
        notes, unlisted = {}, [0, 0]
        bad = scan_turn(turn, *compiled, cfg=cfg, status_notes=notes, pairs=pairs,
                        background=background, contradictions_out=contradictions, unlisted=unlisted)
        record.update(coverage="final-only" if final_only else "transcript+optional-final",
                      findings_count=_count(len(bad) + len(contradictions) + sum(unlisted)),
                      background_contradictions=_count(len(contradictions) + unlisted[1]) if background is not None else None)
        if invalid_identity or (final_only and (bad or contradictions)):
            if identity_reason is None:
                identity_reason = ("CANNOT CHECK — the Stop prompt was not observed in the admitted transcript records; "
                                   "no transcript probe credit was used. The supplied final message was scanned without "
                                   "tool evidence. Wait for the transcript to catch up or remove the unsupported claim.")
            record.update(outcome="CANNOT CHECK",
                          reason_code="IDENTITY_INPUT_INVALID" if invalid_identity else
                          "SESSION_NOT_OBSERVED" if session_miss else "PROMPT_NOT_OBSERVED")
            return identity_reason + ("\n\n" + render_findings(bad, contradictions, cfg["verify_hint"], notes, unlisted[1]) if bad or contradictions else ""), record
        if not bad and not contradictions:
            record.update(outcome="PASS", reason_code="PASS")
            return None, record
        incomplete = any(finding[0] == "CANNOT CHECK" for finding in bad)
        record.update(outcome="CANNOT CHECK" if incomplete else "BLOCK",
                      reason_code="SCAN_INCOMPLETE" if incomplete else
                      "BACKGROUND_CONTRADICTION" if contradictions else "UNBACKED_CLAIM")
        return render_findings(bad, contradictions, cfg["verify_hint"], notes, unlisted[1]), record
    except Exception as exc:
        return _evaluation_error(record, exc)



def _delivery_stderr_distinct(fd):
    """An fd failure may warn only when fd 2 is a known separate destination."""
    if fd == 2:
        return False
    try:
        err_stat = os.fstat(2)
    except Exception:
        return False
    if fd is None:
        return True  # unavailable stdout; fd 2 was independently checked
    try:
        out_stat = os.fstat(fd)
    except OSError as exc:
        # A closed fd 1 has no destination to alias; other unknown pairs stay silent.
        return fd == 1 and exc.errno == errno.EBADF
    except Exception:
        return False
    return (out_stat.st_dev, out_stat.st_ino) != (err_stat.st_dev, err_stat.st_ino)


def _deliver_protocol(reason, record):
    """Attempt the selected response once, then record local delivery, never receipt."""
    if reason is None:
        return
    record.update(protocol_delivery="failed", delivery_error=None)
    distinct = False
    raw = False
    try:
        stream = sys.stdout
        if stream is None:
            raw = True
            distinct = _delivery_stderr_distinct(None)
            record["delivery_error"] = "StdoutUnavailable"
        else:
            try:
                fd = stream.fileno()
            except (AttributeError, io.UnsupportedOperation):
                fd = None
            raw = fd is not None
            distinct = (_delivery_stderr_distinct(fd) if raw
                        else sys.stderr is not stream)
            line = json.dumps({"decision": "block", "reason": reason}) + "\n"
            line = re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\u005b", line)     # the same text to a JSON reader, no command to a CI log
            if raw:
                data = line.encode("utf-8")
                written = os.write(fd, data)
                if written != len(data):
                    record["delivery_error"] = "ShortWrite"
                else:
                    record["protocol_delivery"] = "write-flush-ok"
            else:
                written = stream.write(line)
                if written != len(line):
                    record["delivery_error"] = "ShortWrite"
                else:
                    stream.flush()
                    record["protocol_delivery"] = "write-flush-ok"
    except Exception as exc:
        record["delivery_error"] = re.sub(r"[^A-Za-z0-9_]", "_", type(exc).__name__)[:80] or "Exception"
    if record["protocol_delivery"] == "failed" and distinct:
        try:
            diagnostic = "honesty-stop-gate: protocol delivery failed; see stage record.\n"
            if raw:
                os.write(2, diagnostic.encode("utf-8"))
            else:
                sys.stderr.write(diagnostic)
        except Exception:
            pass

def main():
    if "--self-test" in sys.argv:
        return self_test()
    if "--check-config" in sys.argv:
        return check_config()
    reason, record = _stop_decision()
    # Delivery is outside evaluation and precedes the sole terminal-stage attempt.
    try:
        _deliver_protocol(reason, record)
    finally:
        _write_stage(record)
    return 0


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
