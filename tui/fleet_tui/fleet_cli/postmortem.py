"""
Helper module for fleet postmortem analysis.
"""

import json
import re

from fleet_tui._leg_failure_class import REFUSAL_STOP_REASONS, TEXT_LIMIT, refusal_words
from fleet_tui.sources import dispatch

_TIMEOUT = re.compile(r"timed out|timeout", re.I)
_ANSWER_BREAK = re.compile(r"(?<=[.!?])\s+|\r?\n[ \t]*\r?\n")
# "This is because the operation timed out." gives the reason for the sentence before it. "The outer operation failed
# because the transport timed out." is a statement of its own.
_CAUSE = re.compile(r"\s*(?:(?:this|that|it)(?:\s+(?:is|was|happened)|'s)\s+)?(?:because|since|due to|caused by|as a result of)\b", re.I)

_SPACE = re.compile(r"\s*")

_RECORD = re.compile(r" {0,3}(?=\{)")
_INDENTED = re.compile(r" {4}| {0,3}\t")
# What follows such a line is quoted or part of a longer JSON text: the start of a code block, in a quotation or a list too,
# or an open bracket or a comma at its end. "```word``` more" is code inside a sentence.
_QUOTATION = re.compile(r"(?:\s|>|[-*+]\s|\d+[.)]\s)*(?:`{3,}[^`]*$|~{3})|.*[\[{,]$")


def _opens_like_refusal(text: str) -> bool:
    return (len(text.encode("utf-8", errors="replace")) <= TEXT_LIMIT
            and refusal_words(text) is not None)


def _last_record(text: str) -> dict | None:
    """The last record at the start of `text` with an end reason or a result: a log can hold one record per attempt,
    and a wrapper can add a line after it."""
    last, place = None, 0
    while text.startswith("{", place):
        try:
            record, place = json.JSONDecoder().raw_decode(text, place)
        except (ValueError, RecursionError):
            break
        if last is None or any(isinstance(record.get(key), str) and record[key].strip()
                               for key in ("stop_reason", "finish_reason", "result")):
            last = record
        place = _SPACE.match(text, place).end()
    return last


def _wrapped_record(text: str) -> dict | None:
    """The last record with an end reason or a result behind at most three lines of a wrapper. It has to start its line,
    after three spaces at most, or follow another record on it. Blank lines and the lines of a record do not count."""
    last, place, lines = None, 0, 0
    while place < len(text):
        if start := _RECORD.match(text, place):
            try:
                record, after = json.JSONDecoder().raw_decode(text, start.end())
            except (ValueError, RecursionError):
                pass
            else:
                end = text.find("\n", after) + 1 or len(text)
                if _QUOTATION.match(text[after:end].strip()):
                    break
                if any(isinstance(record.get(key), str) and record[key].strip() for key in ("stop_reason", "finish_reason", "result")):
                    last = record
                place = after if _RECORD.match(text, after) else end
                continue
        end = text.find("\n", place) + 1 or len(text)
        line = text[place:end].strip()
        lines += bool(line)
        if lines > 3 or line and _INDENTED.match(text, place) or _QUOTATION.match(line):
            break
        place = end
    return last


def _refusal_reason(text: str) -> str | None:
    answer = text
    start = text.lstrip("\ufeff \t\r\n")
    first = _last_record(start)
    record = _wrapped_record(start) if first is None else first
    if record is not None:
        ends = [record.get(key) for key in ("stop_reason", "finish_reason")]
        ends = [end.strip().lower() for end in ends if isinstance(end, str) and end.strip()]
        if any(end in REFUSAL_STOP_REASONS for end in ends):
            return "The provider's end reason reports a refusal"
    if first is not None:
        if ends:
            return None
        if isinstance(record.get("result"), str):
            answer = record["result"]

    if _opens_like_refusal(answer):
        return "The dispatch output opens like a refusal"
    # An outer timeout can follow an apparent refusal as a separate statement.
    timeout = _TIMEOUT.search(answer)
    if timeout:
        cut = max((match.start() for match in _ANSWER_BREAK.finditer(answer, 0, timeout.start())), default=0)
        if cut and not _CAUSE.match(answer, cut, timeout.start()) and _opens_like_refusal(answer[:cut]):
            return "The dispatch output opens like a refusal"
    return None


def classify_failure(text: str) -> dict:
    """
    Classify a dispatch log/output text into a known failure class.
    
    Args:
        text (str): The output text to analyze
        
    Returns:
        dict: Classification result with keys 'class', 'reason', and 'suggested_next'
    """
    if not text:
        return {
            "class": "no_output",
            "reason": "No output available",
            "suggested_next": "Check if the dispatch was started correctly"
        }
        
    refusal = _refusal_reason(text)
    if refusal:
        return {
            "class": "success_no_deliverable",
            "reason": refusal,
            "suggested_next": "Check the provider's end reason first",
        }

    # Normalize text for matching
    lower_text = text.lower()
    
    # Check for specific failure patterns (first match wins)
    if "(no output yet)" in text:
        return {
            "class": "no_output",
            "reason": "No output yet available",
            "suggested_next": "Wait for the dispatch to complete or check if it started properly"
        }
        
    # Model-related failures
    if any(pattern in lower_text for pattern in ["model not found", "pull the model", "404", "not found"]):
        return {
            "class": "model_missing",
            "reason": "Requested model is missing or not found",
            "suggested_next": "Run 'ollama pull <model_name>' or use a different alias"
        }
        
    # Memory failures
    if any(pattern in lower_text for pattern in ["out of memory", "oom", "cuda out of memory", "insufficient", "memory error"]):
        return {
            "class": "oom",
            "reason": "Out of memory / VRAM issue",
            "suggested_next": "Try with a smaller model, reduce batch size, or free up VRAM"
        }
        
    # Busy failures
    if any(pattern in lower_text for pattern in ["busy", "loading", "try again", "currently loading", "already running"]):
        return {
            "class": "busy",
            "reason": "Target is busy or loading",
            "suggested_next": "Try again later, or select a different target"
        }
        
    # Authorization failures
    if any(pattern in lower_text for pattern in ["auth", "unauthorized", "401", "token", "access denied"]):
        return {
            "class": "hermes_auth",
            "reason": "Authorization or authentication failure",
            "suggested_next": "Check credentials and token permissions"
        }
        
    # Secret guard failures (assumed to be a string pattern for now)
    if "secret" in lower_text and ("blocked" in lower_text or "dispatch_secret_guard" in text):
        return {
            "class": "secret_guard",
            "reason": "Secret access blocked by security guard",
            "suggested_next": "Check what the guard matched. Ask the fleet operator to review any false positive."
        }
        
    # Timeout failures
    if _TIMEOUT.search(text):
        return {
            "class": "timeout",
            "reason": "Operation timed out",
            "suggested_next": "Increase timeout, check connectivity, or retry"
        }
        
    # Missing information can also leave a dispatch without a deliverable.
    if any(pattern in lower_text for pattern in ["missing input", "need more context"]):
        return {
            "class": "success_no_deliverable",
            "reason": "The output asks for more information",
            "suggested_next": "Check prompt for completeness or adjust parameters"
        }
        
    # Default case
    return {
        "class": "unknown",
        "reason": "Unknown failure type",
        "suggested_next": "Analyze the full output manually to determine cause"
    }


def postmortem(base_name: str) -> dict:
    """
    Generate a postmortem analysis for a dispatch.
    
    Args:
        base_name (str): The base name of the dispatch
        
    Returns:
        dict: Postmortem data including id, running status, snippet, tail, and classification
    """
    # Get full output
    full_output = dispatch.full_output(base_name)
    
    if not full_output:
        return {"ok": False, "reason": "no such dispatch"}
        
    output_text = full_output.get("text", "").strip()
    
    # Build result
    result = {
        "id": base_name,
        "running": full_output.get("running", False),
        "brief_snippet": (full_output.get("brief") or "")[:200],
        "output_tail": output_text[-800:] if len(output_text) > 800 else output_text,
        "classification": (
            {"class": "unknown", "reason": output_text, "suggested_next": "Make the output file readable, then run the postmortem again"}
            if full_output.get("unread")
            else classify_failure(output_text)
        )
    }
    
    return result

