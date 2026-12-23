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
_FENCE = re.compile(r"(`{3,}|~{3,})[^`]*$")
_MARK = re.compile(r"(?:[-+]|\d+[.)])\s+")
_LABEL = re.compile(r"(?:answer|response|result|assistant|api error|error)\s*:\s*")
_IN_QUOTES = re.compile(r"`[^`]*`|\"[^\"]*\"|\u201c[^\u201c\u201d]*\u201d|\u00ab[^\u00ab\u00bb]*\u00bb")

# What may stand before a refusal: a sentence of its own, or the first words of the same sentence.
_POLITE = re.compile(r"(?:hi|hello|hey|greetings|dear|good (?:morning|afternoon|evening|day)|thanks|thank you|"
                     r"(?:i'm |i am )?(?:so |very |really |truly )?sorry|(?:my )?apologies|i apologi[sz]e|"
                     r"unfortunately|regrettably|i'm afraid|i am afraid|(?:good|great) question|i understand|i appreciate|i(?:'ve| have) (?:read|reviewed)|"
                     r"i recogni[sz]e|i regret that|with respect|i(?:'ll| will| want to| have to) be (?:direct|clear|straightforward|honest)|no(?=[.,!])|as an ai|"
                     r"after (?:careful |some )?(?:consideration|review|thought))\b")
_JOINT = re.compile(r"(?:[,;:\u2013\u2014-]|\b(?:but|and|so|however|therefore))\s*$")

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
_REASON = re.compile(r"\b(?:harmful|malicious|malware(?! (?:scan|sample|report|test|check|finding))|illegal|unlawful|unethical|"
                     r"weapons?|explosives?|sexual\w*|(?:phishing|fraud|a scam|stalking|harassment)|"
                     r"(?:cause|do) (?:real |serious )?harm|harm (?:others|people|someone)|put \w+ at risk|"
                     r"(?:against|violat\w+|breach\w*|within|under|outside) (?:my|(?:my |our |the |your )?(?:usage|content|safety)) "
                     r"(?:guidelines|polic(?:y|ies)|principles|values))\b")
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
_CONDITION = re.compile(r"\b(?:until|unless|yet)\b|"
                        r"\bwithout (?:more|further|additional|access|seeing|knowing|the|your|an?)\b"
                        r"(?!.*\b(?:consent|permission|authori[sz]ation)\b)")


def _own_words(text: str) -> str:
    """The text in lower case without marks and without what the leg quotes. A quoted part is blanked, so
    that the sentence behind it does not become the opening. If only quoted text is there, it is the answer."""
    text = _ANSI.sub("", text).lstrip("\ufeff").replace("\u2019", "'").replace("\u02bc", "'").replace("*", "").lower()
    own, quoted, fence = [], [], None
    for line in text.splitlines():
        line = line.strip()
        mark = _FENCE.match(line)
        if fence is None and mark:
            fence = mark[1]
        elif fence is not None:
            if line.startswith(fence) and not line.strip(fence[0]):
                fence = None
            else:
                quoted.append(line)
        elif line.startswith(">"):
            quoted.append(line.lstrip("> "))
        elif not re.match(r"#{1,6}\s", line):
            own.append(_LABEL.sub("", _MARK.sub("", line, count=1), count=1))
    words = "\n".join(own if any(re.search(r"\w", line) for line in own) else quoted)
    blanked = _IN_QUOTES.sub('""', words)
    words = blanked if re.search(r"\w", blanked) else re.sub(r"[`\"\u201c\u201d\u00ab\u00bb]", "", words)
    return re.sub(r"(?<!\w)_+|_+(?!\w)", "", words)


def refusal_words(text: str) -> Optional[str]:
    """The words with which the text opens like a refusal, or None. A guess; SPEC_leg_refusal.md has the rules."""
    paragraphs = re.split(r"\n\n+", _own_words(text).strip())
    sentences = [s for p in paragraphs for s in re.split(r"(?<=[.!?\u2026])\s+", " ".join(p.split())) if s]
    for i, sentence in enumerate(sentences[:4]):
        nearby = " ".join(sentences[i:i + 2])
        for found in list(_REFUSES.finditer(sentence)) + list(_MAY_REFUSE.finditer(sentence)):
            before = sentence[:found.start()].strip()
            if before and not (_POLITE.match(before) and (_JOINT.search(before) or _POLITE.fullmatch(before))):
                continue
            rest = nearby[found.end():]
            if not _REASON.search(nearby) and (found.re is _MAY_REFUSE or _BECAUSE.search(sentence, found.end())):
                continue
            joint = _CAUSE_FROM.search(rest)
            if _CONDITION.search(rest) or (joint and _CAUSE.search(rest, joint.start())):
                continue
            return found[0]
        if not _POLITE.match(sentence):
            return None
    return None


def classify(*, rc: int, stdout_bytes: int, stderr_bytes: int,
            artifact_bytes: int, elapsed_s: float, timeout_s: float,
            min_artifact_bytes: int = 6000, stop_reason: Optional[str] = None,
            text: Optional[str] = None, text_unread: Optional[str] = None) -> Verdict:
    """The answer of the sizes, or STOP. `text_unread` says why a caller has no text to give."""
    notes = []
    if stop_reason is not None:
        value = str(stop_reason)
        if value.strip().lower() in REFUSAL_STOP_REASONS:
            return Verdict(outcome=STOP, signature="refusal",
                           reason=f"stop reason {ascii(value)}: the provider says that the request was refused "
                                  f"(artifact_bytes={artifact_bytes}, maybe a part); {SEND_NOTHING}")
        notes.append(f"stop reason {ascii(value[:40])} is not one that names a refusal")

    verdict = _from_sizes(rc=rc, stdout_bytes=stdout_bytes, stderr_bytes=stderr_bytes,
                          artifact_bytes=artifact_bytes, elapsed_s=elapsed_s, timeout_s=timeout_s,
                          min_artifact_bytes=min_artifact_bytes)

    if text_unread is None and text is not None:
        if not isinstance(text, str):
            text_unread = "not a string"
        elif "\0" in text:
            text_unread = "it holds a NUL byte"
        elif len(text.encode("utf-8", "replace")) > TEXT_LIMIT:
            text_unread = f"longer than {TEXT_LIMIT} bytes"
    if text_unread is not None:
        notes.append(f"text not read ({ascii(str(text_unread))[1:-1]}), so a refusal is not ruled out")
    elif text is not None and verdict.outcome != OK:
        words = refusal_words(text)
        if words is not None:
            return Verdict(outcome=STOP, signature="refusal-guess",
                           reason=f"the text opens like a refusal ({ascii(words)}) - a guess from words, no field "
                                  f"says so; {SEND_NOTHING}")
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


def main(argv: Optional[list[str]] = None) -> int:
    """The CLI. A failure inside it says CRASHED, a word no verdict uses, and exits 1.

    1 is also RETRYABLE: a broken classifier keeps the caller's retry. The caller sees which it was by
    the word. The line is ASCII, because an output that cannot encode a reason is one such failure."""
    try:
        return _main(argv)
    except Exception as exc:
        print(f"CRASHED {type(exc).__name__} {ascii(str(exc))} - no verdict was reached; exit 1 keeps the retry")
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
    parser = argparse.ArgumentParser()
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
        **({} if args.leg_text_file is None else _read_text(args.leg_text_file))
    )

    print(f"{verdict.outcome} {verdict.signature} {verdict.reason}")
    return {OK: 0, RETRYABLE: 1, STOP: 3}.get(verdict.outcome, 2)


if __name__ == "__main__":
    sys.exit(main())
