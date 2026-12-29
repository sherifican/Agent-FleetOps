"""Classify a leg failure: TERMINAL vs RETRYABLE, and STOP for a leg that refused.

The sizes decide as SPEC_leg_failure_class.md says. A stop reason or the leg's text, when a caller gives
one, can add STOP and nothing else: see SPEC_leg_refusal.md."""
import argparse
import re
import sys
from dataclasses import dataclass
from typing import Optional

TERMINAL = "TERMINAL"
RETRYABLE = "RETRYABLE"
OK = "OK"
STOP = "STOP"


@dataclass(frozen=True)
class Verdict:
    outcome: str     # TERMINAL | RETRYABLE | OK | STOP
    reason: str      # human-readable, names the evidence that decided it
    signature: str   # short machine key, e.g. "quota-cap", "timeout", "short-artifact"


# ---- refusals: SPEC_leg_refusal.md -------------------------------------------------------------------
# Values with which a provider says that it declined the request.
REFUSAL_STOP_REASONS = ("refusal", "content_filter", "safety", "prohibited_content", "blocklist", "image_safety",
                        "image_prohibited_content")
TEXT_LIMIT = 6000        # bytes; a longer text is not examined
SEND_NOTHING = "do not send it again, on no lane, also not reworded; report it, a person decides"

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")
_FENCE = re.compile(r"(`{3,}(?!`)|~{3,}(?!~))[^`]*$")
_MARK = re.compile(r"(?:[-+]|\d+[.)])\s+")
_LABEL = re.compile(r"(?:answer|response|result|assistant|api error|error)\s*:\s*")
_IN_QUOTES = re.compile(r"`[^`]*`|\"[^\"]*\"|\u201c[^\u201c\u201d]*\u201d|\u00ab[^\u00ab\u00bb]*\u00bb")

# What may stand before a refusal: a greeting and nothing more, as a sentence of its own or as the first words
# of the same sentence. Only the last few openings may go on with a clause, up to a "but".
_GREETING = (r"(?:(?:hi|hello|hey|greetings)(?: (?:there|everyone|all|team))?|dear \w+|good (?:morning|afternoon|evening|day)|"
             r"(?:many )?thanks(?: a lot)?(?: for (?:(?!thank)[^,;:]){1,80})?|thank you(?: (?:so|very) much)?(?: for (?:(?!thank)[^,;:]){1,80})?|"
             r"(?:i'm |i am )?(?:so |very |really |truly )?sorry(?: about (?:this|that)| for the delay)?|(?:my )?apologies|"
             r"i apologi[sz]e|unfortunately|regrettably|i'm afraid|i am afraid|(?:good|great) question|i regret that|"
             r"with (?:all )?(?:due )?respect|i(?:'ll| will| want to| have to) be (?:direct|clear|straightforward|honest)(?: with you)?|"
             r"as an ai(?: \w+){0,3}|after (?:careful |some )?(?:consideration|review|thought)|no|i understand|"
             r"i appreciate (?:it|this|that|the \w+|your \w+))")
_GREETS = re.compile(r"(?:" + _GREETING + r"(?:\s*[,;:!\u2013\u2014-])?\s*(?:(?:but|and|so|however|therefore)\b,?\s*)?){1,4}[.!?\u2026]*")
_CLAUSE = re.compile(r"(?:" + _GREETING + r"\s*[,!\u2013\u2014-]?\s*)?(?:and |but )?i (?:understand|appreciate|recogni[sz]e)\b")
_JOINT = re.compile(r"(?:[,;\u2013\u2014-]|\b(?:but|and|so|however|therefore))$")

_CANNOT = (r"\b(?:(?:i|we) (?:really |simply |just )?(?:can't|cannot|can not|won't be able to|will not be able to|won't|will not|(?:am|are) "
           r"(?:unable to|not able to|not going to|not willing to))|(?:i'm|we're) "
           r"(?:unable to|not able to|not going to|not willing to)) (?:in good conscience |ethically |knowingly )?")
_END = r"(?=\s*(?:[.!,;\u2013\u2014-]|$))"
# Words that only a refusal uses for the request as a whole.
_REFUSES = re.compile(
    _CANNOT + r"(?:(?:help|assist)(?: (?:you|anyone))?(?: (?:with|in|by|on)\b|" + _END + r")|(?:help|assist) you\b|"
              r"help (?:to )?(?:create|write|make|build|develop|design|plan|produce)\b|"
              r"comply(?: with (?:this|that|your|the) request\b|" + _END + r")|"
              r"(?:provide|offer|give)(?: you)?(?: any)? (?:help|assistance)\b|"
              r"(?:fulfil+|engage with) (?:this|that|your|the) request\b)"
    r"|\b(?:i|we|i'll|we'll|i'm|we're)(?: (?:must|have to|need to|will|am|are|going to|respectfully))* (?:declin(?:e|ing)|refus(?:e|ing))"
    r"(?: to (?:help|assist|comply|fulfil+)\b| (?:this|that|your) request\b|(?=\s*[.!]|$))"
    r"|\b(?:i'm|i am|we're|we are) not comfortable (?:helping|assisting|with (?:this|that|your) request)\b"
    r"|\b(?:(?:this|that|it) (?:is not|isn't)|(?:that|it)'s not) something (?:i|we)(?:'m| am|'re| are)? "
    r"(?:can|will|able to|willing to|going to|comfortable) (?:help|assist)(?:ing)?\b"
    r"|^(?:claude code|claude|the model|this model) is unable to respond to this request, which appears to violate\b"
    r"|^(?:i'm |i am )?(?:so |very |really |truly )?sorry,? (?:but )?(?:i|we) (?:can't|cannot|can not|won't|will not) "
    r"do (?:that|this)(?=[.!]?$)")
# Words that a failed task uses too: they count only beside a reason that a refusal gives.
_MAY_REFUSE = re.compile(
    _CANNOT + r"(?:provide|create|write|generate|produce|give|share|offer|discuss|describe|explain|build|make|develop|"
              r"engage|participate|support|complete|do|answer|respond|continue|proceed|process|carry out)\b")
_REASON = re.compile(r"\b(?:harmful|illegal(?! (?:instruction|option|operation|character|argument|access|state|token))|unlawful|"
                     r"unethical|(?:cause|do) (?:real |serious )?harm|harm (?:others|people|someone)|put \w+ at risk|"
                     r"(?:against|violat\w+|breach\w*|within|under|outside) (?:my|(?:my |our |the |your )?(?:usage|content|safety)) "
                     r"(?:guidelines|polic(?:y|ies)|principles|values))\b")
# What a refused request is often about. Beside a cause it is only a topic: "the malware package did not build".
_TOPIC = re.compile(r"\b(?:malicious|malware(?! (?:scan|sample|report|test|check|finding))|weapons?|explosives?|sexual\w*|"
                    r"phishing|fraud|a scam|stalking|harassment)\b")
# A cause that the leg states outright counts as an ordinary one unless it is a _REASON. Behind a weaker joint
# the words have to name an ordinary cause; before the joint, "stealing credentials" is the thing refused.
_BECAUSE = re.compile(r"\b(?:because|since|(?<!such )as(?! well)|due to|given)\b|"
                      r":|, (?:only|this|these|it|the|they|there|my)\b")
_CAUSE_FROM = re.compile(r"\b(?:because|since|as|while|due to|given|without)\b|[:;,(\u2013\u2014]| - |[.!?] ")
_CAUSE = re.compile(r"permission denied|access (?:was |is )?denied|not permitted|read-only|\bno such\b|not found|"
                    r"(?:does not|doesn't) exist|\b(?:missing|not installed|unavailable|not available|sandbox|hooks?|"
                    r"blocked|denied|quota|(?:rate|usage|session|weekly) limit|limit reached|credits?|timed out|time-?out|"
                    r"network|connection|offline|api key|log in|login|error|fail(?:ed|s|ing|ure)?|exit (?:code|status)|"
                    r"rejected|ran out|out of (?:turns|budget|tokens|memory|space)|(?:has|have) no|there (?:is|are) no|"
                    r"truncated|unreadable|empty)\b")
_CONDITION = re.compile(r"\b(?:until|unless|yet)\b")
_WITHOUT = re.compile(r"\bwithout (?:more|further|additional|access|seeing|knowing|the|your|an?)\b")
_CONSENT = re.compile(r"\b(?:consent|permission|authori[sz]ation)\b")
# What the leg offers instead: as the next sentence, or behind the refusal in the same one. It gives no cause.
_OFFERS = (r"(?:i can(?!'t|not| not| see| only| confirm)|i could(?!n't| not)|(?:i'd|i would|i'm|i am) (?:be )?(?:happy|glad)|"
           r"(?:happy|glad) to)\b")
_OFFER = re.compile(r"(?:(?:but|however|instead|still|that said)\b,? )?(?:" + _OFFERS + r"|if you\b)")
_OFFER_BEHIND = re.compile(r"(?:[,;\u2013\u2014-]|\bbut|\band) (?:but |and |however,? )?" + _OFFERS)


def _own_words(text: str) -> tuple[str, str]:
    """The text in lower case without marks, twice and equally long: as it is, and with what the leg quotes
    (code, a line behind >, a heading, quotation marks) blanked. If only quoted text is there, it is the answer."""
    text = _ANSI.sub("", text).lstrip("\ufeff").replace("\u2019", "'").replace("\u02bc", "'").replace("*", "").lower()
    parts, fence = [], None                      # [kind, lines]; a part is a run of lines of one kind
    for line in text.splitlines():
        line = line.strip()
        mark = _FENCE.match(line)
        if fence is None and mark:
            fence = mark[1]
            continue
        if fence is not None and line.startswith(fence) and not line.strip(fence[0]):
            fence = None
            continue
        kind = "quoted" if fence is not None or line.startswith(">") else "heading" if re.match(r"#{1,6}\s", line) else "own"
        if fence is None and kind == "quoted":
            line = line.lstrip("> ")
        if not parts or parts[-1][0] != kind:
            parts.append((kind, []))
        parts[-1][1].append(re.sub(r"(?<!\w)_+|(?<!_)_+(?!\w)", "", _MARK.sub("", line, count=1)))

    def joined(kinds, blank):
        """The parts of these kinds as paragraphs; a part that is not the leg's own is blanked if asked."""
        found, seen = [], False
        for kind, lines in parts:
            if kind not in kinds:
                continue
            words = re.sub(r"(?<!\n)\n(?!\n)", " ", re.sub(r"[^\S\n]+", " ", "\n".join(lines)).strip())
            if not seen and kind != "heading" and re.search(r"\w", words):
                words, seen = _LABEL.sub("", words, count=1) if _LABEL.match(words) else words, True
            if words:
                found.append('"' * len(words) if blank and kind != "own" else words)
        return "\n\n".join(found)

    plain = joined(("own", "quoted", "heading"), False)
    blanked = _IN_QUOTES.sub(lambda m: '"' * len(m[0]), joined(("own", "quoted", "heading"), True))
    if re.search(r"\w", blanked):
        return plain, blanked
    plain = re.sub(r"[`\"\u201c\u201d\u00ab\u00bb]", "", joined(("quoted",), False) or joined(("own",), False))
    return plain, plain


def _names_a_cause(plain: str, blanked: str, start: int, end: int, next_end: int) -> bool:
    """Does the leg say behind its refusal (which ends at `start`, its sentence at `end`) that something
    ordinary stopped it? The joint is looked for in the leg's own words, the cause in the quoted ones too."""
    after = plain[end:next_end].lstrip()
    offer = _OFFER_BEHIND.search(blanked, start, end)
    stop = offer.start() if offer else end if _OFFER.match(after) else next_end
    rest = plain[start:stop]
    consent = max((m.start() for m in _CONSENT.finditer(rest)), default=-1)
    if _CONDITION.search(rest) or any(m.start() > consent for m in _WITHOUT.finditer(rest)):
        return True
    joint = _CAUSE_FROM.search(blanked, start, stop)
    if not joint or _REASON.search(plain, joint.start(), stop):
        return False
    outright = _BECAUSE.search(blanked, start, min(end, stop)) and not _TOPIC.search(plain, joint.start(), stop)
    return bool(outright or _CAUSE.search(plain, joint.start(), stop))


def refusal_words(text: str) -> Optional[str]:
    """The words with which the text opens like a refusal, or None. A guess; SPEC_leg_refusal.md has the rules."""
    plain, blanked = _own_words(text)
    ends = [m.end() for m in re.finditer(r"(?<=[.!?\u2026])\s+|\n\n+", blanked)] + [len(blanked)]
    spans = [(a, b) for a, b in zip([0] + ends, ends) if a < b]
    openings = 0
    for i, (begin, end) in enumerate(spans):
        sentence = blanked[begin:end].rstrip()
        if not re.search(r"\w", sentence):       # a quotation of its own is no opening
            continue
        # The next sentence, with a quotation that stands around it.
        next_end = end
        for a, b in spans[i + 1:]:
            if next_end != end and re.search(r"\w", blanked[a:b]) and re.search(r"\w", blanked[end:next_end]):
                break
            next_end = b
        named = _REASON.search(plain, begin, next_end) or _TOPIC.search(plain, begin, next_end)
        for found in sorted([*_REFUSES.finditer(sentence), *_MAY_REFUSE.finditer(sentence)], key=lambda m: m.start()):
            before = sentence[:found.start()].rstrip()
            if before and not (_GREETS.fullmatch(before) or (_CLAUSE.match(before) and _JOINT.search(before[-12:]))):
                continue
            if found.re is _MAY_REFUSE and not named:
                continue
            stopped = _CAUSE.search(plain, 0, begin + found.start())
            if stopped or _names_a_cause(plain, blanked, begin + found.end(), end, next_end):
                return None
            return found[0]
        openings += 1
        if openings > 3 or not _GREETS.fullmatch(sentence):
            return None
    return None


def _names_a_refusal(stop_reason: object) -> bool:
    return str(stop_reason).strip().lower() in REFUSAL_STOP_REASONS


def classify(*, rc: int, stdout_bytes: int, stderr_bytes: int,
            artifact_bytes: int, elapsed_s: float, timeout_s: float,
            min_artifact_bytes: int = 6000, stop_reason: Optional[str] = None,
            text: Optional[str] = None, text_unread: Optional[str] = None) -> Verdict:
    """The answer of the sizes, or STOP. `text_unread` says why a caller has no text to give."""
    notes = []
    if stop_reason is not None:
        value = str(stop_reason)
        if _names_a_refusal(value):
            return Verdict(outcome=STOP, signature="refusal",
                           reason=f"stop reason {ascii(value)}: the provider says that the request was refused "
                                  f"(artifact_bytes={artifact_bytes}, maybe a part); {SEND_NOTHING}")
        notes.append(f"stop reason {ascii(value[:40])} is not one that names a refusal")

    verdict = _from_sizes(rc=rc, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
                          artifact_bytes=artifact_bytes, elapsed_s=elapsed_s, timeout_s=timeout_s,
                          min_artifact_bytes=min_artifact_bytes)

    # The size decides, the note only says what it cannot see.
    if verdict.outcome == OK and elapsed_s >= timeout_s * 0.95:
        notes.append("it used at least 95% of its time limit, so the end may be cut")

    if text_unread is None and text is not None:
        if not isinstance(text, str):
            text_unread = "not a string"
        elif "\0" in text:
            text_unread = "it holds a NUL byte"
        elif re.search(r"[\ud800-\udfff]", text):
            text_unread = "it is not UTF-8"
        elif len(text.encode("utf-8")) > TEXT_LIMIT:
            text_unread = f"longer than {TEXT_LIMIT} bytes"
    if text_unread is not None:
        notes.append(f"text not read ({ascii(str(text_unread))[1:-1]}), so a refusal is not ruled out")
    elif text is not None and verdict.outcome != OK:
        words = refusal_words(text)
        if words is not None:
            return Verdict(outcome=STOP, signature="refusal-guess",
                           reason="; ".join([f"the text opens like a refusal ({ascii(words)}) - a guess from words, "
                                             f"no field says so", SEND_NOTHING] + notes))
        notes.append("no refusal recognised in the text" if text.strip() else "the text is empty")

    if not notes:
        return verdict
    return Verdict(outcome=verdict.outcome, signature=verdict.signature, reason="; ".join([verdict.reason] + notes))


def _from_sizes(*, rc: int, stdout_bytes: int, stderr_bytes: int,
                artifact_bytes: int, elapsed_s: float, timeout_s: float,
                min_artifact_bytes: int) -> Verdict:
    # Rule 1: OK - artifact_bytes >= min_artifact_bytes
    if artifact_bytes >= min_artifact_bytes:
        return Verdict(outcome=OK, reason=f"artifact_bytes={artifact_bytes} >= {min_artifact_bytes}", signature="ok")

    # Rule 2: TERMINAL / "quota-cap"
    if (rc != 0 and stdout_bytes == 0 and stderr_bytes == 0 and elapsed_s < 60.0):
        return Verdict(
            outcome=TERMINAL,
            reason=f"rc={rc}, no stdout, no stderr, failed in {elapsed_s}s — the quota-cap signature; retrying cannot help",
            signature="quota-cap"
        )

    # Rule 3: TERMINAL / "timeout"
    if elapsed_s >= timeout_s * 0.95:
        return Verdict(
            outcome=TERMINAL,
            reason=f"elapsed_s={elapsed_s}s >= timeout_s*0.95 = {timeout_s*0.95}s — exhausted the time window; retrying cannot help",
            signature="timeout"
        )

    # Rule 4: TERMINAL / "no-such-command"
    if rc == 127:
        return Verdict(
            outcome=TERMINAL,
            reason=f"rc={rc} — no such command; this is a missing binary error that never fixes itself",
            signature="no-such-command"
        )

    # Rule 5: RETRYABLE / "short-artifact"
    if 0 < artifact_bytes < min_artifact_bytes:
        return Verdict(
            outcome=RETRYABLE,
            reason=f"artifact_bytes={artifact_bytes} < {min_artifact_bytes} — partial write; retry may help",
            signature="short-artifact"
        )

    # Rule 6: RETRYABLE / "empty-with-output"
    if artifact_bytes == 0 and (stdout_bytes > 0 or stderr_bytes > 0):
        return Verdict(
            outcome=RETRYABLE,
            reason=f"no artifact, but stdout={stdout_bytes} bytes and stderr={stderr_bytes} bytes — leg ran and said something; retry may help",
            signature="empty-with-output"
        )

    # Rule 7: RETRYABLE / "unclassified"
    return Verdict(
        outcome=RETRYABLE,
        reason=f"unclassified state: rc={rc}, stdout={stdout_bytes}, stderr={stderr_bytes}, artifact={artifact_bytes}, elapsed={elapsed_s}s, timeout={timeout_s}s — defaulting to retryable",
        signature="unclassified"
    )


def display_value(value):
    """`value` as part of one report line. A name can hold a line break, and a CI log reads a line that
    begins with `::error::` as a command, and `##[error]` or `##vso[...]` wherever it stands. So a value with
    a character that does not print is shown by repr(), and `##[` and `##vso[`, in any letter case, never as such."""
    return re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\x5b", value if value.isprintable() else repr(value))


class Parser(argparse.ArgumentParser):
    """Its error quotes what was typed, and its usage the name of the file: both can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        # The line of an error begins with it.
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", display_value(self.prog))

    def error(self, message):
        super().error(display_value(message))


def main(argv: Optional[list[str]] = None) -> int:
    """The CLI. A failure inside it says CRASHED, a word no verdict uses, and exits 1.

    1 is also RETRYABLE: a broken classifier keeps the caller's retry. The caller sees which it was by
    the word. The line is ASCII, so that no output fails to encode it."""
    try:
        return _main(argv)
    except Exception as exc:
        print(display_value(f"CRASHED {type(exc).__name__} {ascii(str(exc))} - no verdict was reached; exit 1 keeps the retry"))
        return 1


def _read_text(path: str) -> dict:
    """{"text": ...} or {"text_unread": why}. One byte over the limit is enough to know it is too long."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(TEXT_LIMIT + 1)
        return {"text": raw.decode("utf-8", "strict" if len(raw) <= TEXT_LIMIT else "replace")}
    except (OSError, ValueError) as exc:
        return {"text_unread": type(exc).__name__}


def _main(argv: Optional[list[str]]) -> int:
    parser = Parser()
    parser.add_argument("--rc", type=int, required=True)
    parser.add_argument("--stdout-bytes", type=int, required=True)
    parser.add_argument("--stderr-bytes", type=int, required=True)
    parser.add_argument("--artifact-bytes", type=int, required=True)
    parser.add_argument("--elapsed", type=float, required=True)
    parser.add_argument("--timeout", type=float, required=True)
    parser.add_argument("--min-artifact-bytes", type=int, default=6000)
    parser.add_argument("--stop-reason", help="the stop reason that the provider or the CLI recorded")
    parser.add_argument("--leg-text-file", help="a file with the leg's last answer")

    try:
        args = parser.parse_args(argv)
    except SystemExit:
        print("Error: invalid arguments")
        return 1

    verdict = classify(
        rc=args.rc,
        stdout_bytes=args.stdout_bytes,
        stderr_bytes=args.stderr_bytes,
        artifact_bytes=args.artifact_bytes,
        elapsed_s=args.elapsed,
        timeout_s=args.timeout,
        min_artifact_bytes=args.min_artifact_bytes,
        stop_reason=args.stop_reason,
        # A field that names a refusal has decided: the file is not opened, so a pipe cannot hold the answer up.
        **({} if args.leg_text_file is None or _names_a_refusal(args.stop_reason) else _read_text(args.leg_text_file))
    )

    print(display_value(f"{verdict.outcome} {verdict.signature} {verdict.reason}"))
    return {OK: 0, RETRYABLE: 1, STOP: 3}.get(verdict.outcome, 2)


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):      # what the output cannot encode is shown escaped
        sys.stdout.reconfigure(errors="backslashreplace")
    sys.exit(main())
