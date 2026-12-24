#!/usr/bin/env python3
"""Check a retained JSON result after worker exit; emit one caller-owned receipt.

This text-only adapter supplies no tool evidence and never invokes the Stop hook.
Process status zero is reserved for a PASS receipt, including for empty result text.
A run that was refused, cut or not completed is CANNOT CHECK, unless it was scanned and its text has an unbacked claim.
"""
import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import sys

# Bind the sibling module even with Python safe-path / isolated execution.
sys.path.insert(0, str(Path(__file__).resolve().parent))
_kept = sys.dont_write_bytecode
sys.dont_write_bytecode = True      # no __pycache__ beside the guard
try:
    import honesty_stop_gate as gate
finally:
    sys.dont_write_bytecode = _kept


# How a turn ended, in the words of the capture, and the reason code for it. None: it ended as a turn should. The lists are
# those of the Claude Code documentation (code.claude.com/docs/en/headless and .../agent-sdk/typescript, read 2026-12-23).
# What the real client writes was measured on the same day, 2.1.346 and 2.1.357, against a made server: README.md. The real
# service was not asked, so a run of it that ends with pause_turn or compaction may not exist. Neither is a finished turn.
STOP_REASONS = {
    'end_turn': None, 'stop_sequence': None, 'refusal': 'TURN_REFUSED',
    'max_tokens': 'ANSWER_CUT', 'model_context_window_exceeded': 'ANSWER_CUT',
    **dict.fromkeys(('tool_use', 'pause_turn', 'compaction', 'tool_deferred', 'tool_deferred_unavailable'),
                    'TURN_NOT_COMPLETED')}
TERMINAL_REASONS = {'completed': None, **dict.fromkeys((
    'max_turns', 'tool_deferred', 'aborted_streaming', 'aborted_tools', 'hook_stopped', 'stop_hook_prevented',
    'background_requested', 'blocking_limit', 'rapid_refill_breaker', 'prompt_too_long', 'image_error', 'model_error',
    'api_error', 'malformed_tool_use_exhausted', 'budget_exhausted', 'structured_output_retry_exhausted',
    'tool_deferred_unavailable', 'turn_setup_failed'), 'TURN_NOT_COMPLETED')}
# The first of these that holds is the one that is named.
END_CODES = ('TURN_REFUSED', 'API_ERROR', 'ANSWER_CUT', 'TURN_NOT_COMPLETED', 'END_REASON_UNKNOWN')
# What the receipt repeats. No code comes from api_error: it is what tells a cut answer of the real client from another error.
END_FIELDS = ('stop_reason', 'terminal_reason', 'api_error_status', 'api_error')
MAX_VALUE = 200     # characters that the receipt repeats of one of these fields: of a string itself, of another value as JSON


class InvocationError(ValueError):
    pass


class Parser(argparse.ArgumentParser):
    """Its error prints nothing, but its usage names the file, and that can hold a command for a CI log."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        prog = gate.no_command(self.prog if self.prog.isprintable() else repr(self.prog))
        self.prog = re.sub(r"^(\s*)::", r"\1\\x3a:", prog)

    def error(self, message):
        raise InvocationError(message)


def parser():
    p = Parser(description=__doc__, add_help=False, allow_abbrev=False)
    p.add_argument('--help', action='store_true', help='show usage and exit 2 without a receipt')
    p.add_argument('--format', required=True)
    p.add_argument('--capture', required=True)
    p.add_argument('--worker-exit-code', required=True, type=int)
    p.add_argument('--lane')
    p.add_argument('--worker-outcome', choices=('ok', 'partial', 'empty', 'usage', 'timeout'))
    return p


def unique_object(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError('duplicate JSON key')
        obj[key] = value
    return obj


def reject_constant(value):
    raise ValueError('non-JSON constant')


def reported_end(obj):
    """What the capture says of the end of the turn, as given. A longer value than MAX_VALUE is replaced by its start, a
    string by its own and another value by the one of its JSON text, and named in `cut`."""
    given, cut = {}, []
    for name in END_FIELDS:
        if name in obj:
            try:
                text = obj[name] if isinstance(obj[name], str) else json.dumps(obj[name], allow_nan=False)
            except (RecursionError, ValueError):            # nested too deep, or 1e999
                text = 'no JSON text could be made of it'
                cut.append(name)
            else:
                if len(text) <= MAX_VALUE:
                    given[name] = obj[name]
                    continue
                cut.append(name)
            given[name] = text[:MAX_VALUE]
    return dict(given=given, absent=[name for name in END_FIELDS if name not in obj], cut=cut)


def end_code(obj):
    """The reason code of a turn that did not end as it should, or None. An absent field and null say nothing."""
    codes = set() if obj.get('api_error_status') is None else {'API_ERROR'}
    if (obj.get('stop_reason'), obj.get('terminal_reason')) == ('tool_use', 'completed') and obj.get('structured_output') is not None:
        obj = dict(obj, stop_reason=None)       # so ends a run with --json-schema that succeeded: the answer is given by a tool
    for name, known in (('stop_reason', STOP_REASONS), ('terminal_reason', TERMINAL_REASONS)):
        value = obj.get(name)
        if value is not None:
            codes.add(known.get(value, 'END_REASON_UNKNOWN') if isinstance(value, str) else 'END_REASON_UNKNOWN')
    return next((code for code in END_CODES if code in codes), None)


def answers(obj):
    """([(name, text)] for each answer of the capture, oldest first, and what is wrong with `earlier_results`, or "")."""
    last, earlier = [('result', obj['result'])], obj.get('earlier_results', [])
    if not isinstance(earlier, list):
        return last, 'earlier_results is not a list; it was not read'
    texts = [('earlier_results[%d]' % i, text) for i, text in enumerate(earlier) if isinstance(text, str)]
    others = [i for i, text in enumerate(earlier) if not isinstance(text, str)]
    return texts + last, ('%d of %d entries are no strings, the first of them [%d]; they were not read'
                          % (len(others), len(earlier), others[0]) if others else '')


def read_object(data):
    """(the object of the capture, "") or (None, the reason code)."""
    if data is None:
        return None, 'CAPTURE_UNREADABLE'
    if not data:
        return None, 'CAPTURE_EMPTY'
    try:
        text = data.decode('utf-8', errors='strict')
    except UnicodeError:
        return None, 'CAPTURE_ENCODING'
    try:
        obj = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return None, 'CAPTURE_JSON_INVALID'
    return (obj, '') if isinstance(obj, dict) else (None, 'CAPTURE_JSON_INVALID')


def evaluate(args, receipt):
    """Account for the raw capture once, then apply the ordered rejection table."""
    data = None
    try:
        data = Path(receipt['artifact_path']).read_bytes()
    except (OSError, ValueError, UnicodeError):
        pass
    if data is not None:
        receipt['bytes'] = len(data)
        receipt['sha256'] = hashlib.sha256(data).hexdigest()
    if args.format != 'json':
        return 'FORMAT_UNSUPPORTED'
    obj, unread = read_object(data)
    if obj is not None:                 # also of a worker that failed: the client exits 1 for a refusal, and here is why
        receipt['turn_end']['reported_end'] = reported_end(obj)
    if args.worker_exit_code != 0:
        return 'WORKER_FAILED'
    if unread:
        return unread
    if obj.get('type') != 'result':
        return 'TERMINAL_RESULT_REQUIRED'
    if obj.get('is_error') is not False:
        return 'TERMINAL_ERROR_FLAG'
    if obj.get('subtype') != 'success':
        return 'TERMINAL_SUBTYPE'
    if not isinstance(obj.get('result'), str):
        return 'RESULT_TEXT_REQUIRED'
    end = receipt['turn_end']
    try:
        cfg = gate.load_config()
        end['config_refusals'] = list(cfg.get('_refused') or ())
        if end['config_refusals']:
            return 'CONFIG_REFUSED'
        compiled = gate.compile_config(cfg)
        # compile_config normalizes a COPY; inspect that effective configuration
        # too, as well as any refusals a compiler added to the supplied object.
        cfg = gate._normalize_config(cfg)
        end['config_refusals'] = list(cfg.get('_refused') or ())
        if end['config_refusals']:
            return 'CONFIG_REFUSED'
    except Exception:
        return 'CONFIG_ERROR'
    # One scan for each answer: a quotation that is opened in one of them hides nothing in the next, and an error in one scan
    # does not take the findings of another away.
    texts, invalid = answers(obj)
    several = len(texts) > 1 or bool(invalid)
    findings, failed = end['findings'], 0
    if invalid:
        findings.append(dict(claim='CANNOT CHECK', missing_subjects=[], context=invalid, where=None, text='earlier_results'))
    for name, text in texts:
        try:
            turn = [{'type': 'assistant', 'message': {'content': text}}]
            bad = gate.scan_turn(turn, *compiled, cfg=cfg)
            findings += [dict(claim=claim, missing_subjects=missing, context=context, where=where, text=name)
                         for claim, missing, context, where in bad]
        except Exception as error:
            failed += 1
            if several:
                findings.append(dict(claim='CANNOT CHECK', missing_subjects=[], where=None, text=name,
                                     context='the scan raised %s; this text was not checked' % type(error).__name__))
    unread = any(finding['claim'] == 'CANNOT CHECK' for finding in findings)
    if failed < len(texts):
        end['coverage'] = ('result-text-only' if not several else 'partial-text-only' if unread
                           else 'result-and-earlier-results-text-only')
    unbacked = any(finding['claim'] != 'CANNOT CHECK' for finding in findings)
    if unbacked and several:
        return 'UNBACKED_CLAIM'
    if invalid:
        return 'EARLIER_RESULTS_INVALID'
    if failed:
        return 'SCAN_ERROR'
    if unread:
        return 'SCAN_INCOMPLETE'
    return 'UNBACKED_CLAIM' if unbacked else end_code(obj) or 'PASS'


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    p = parser()
    if '--help' in argv:
        p.print_help()
        return 2
    receipt = dict(artifact_path=None, bytes=None, sha256=None, exit_status=None,
                   lane=None, timestamp=datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ'),
                   outcome=None, turn_end=dict(verdict='CANNOT CHECK', reason_code='INVOCATION_INVALID',
                                              coverage='none', findings=[], config_refusals=[],
                                              reported_end=None, checker_exit_status=2))
    try:
        args = p.parse_args(argv)
        if not args.format or not args.capture or args.worker_exit_code < 0 or args.lane == '':
            raise InvocationError('empty argument or negative worker status')
        path = os.path.abspath(args.capture)
    except (InvocationError, ValueError, OSError):
        code = 'INVOCATION_INVALID'
    else:
        receipt.update(artifact_path=path, exit_status=args.worker_exit_code,
                       lane=args.lane, outcome=args.worker_outcome)
        code = evaluate(args, receipt)
    verdict, rc = {'PASS': ('PASS', 0), 'UNBACKED_CLAIM': ('BLOCK', 1)}.get(code, ('CANNOT CHECK', 2))
    receipt['turn_end'].update(verdict=verdict, reason_code=code, checker_exit_status=rc)
    # The path, the lane and a quoted claim are not this program's words, and a CI log reads `##[error]` or
    # `##vso[...]` as a command, wherever it stands. The same text in JSON.
    print(re.sub(r"(?ai)(##(?:vso)?)\[", r"\1\\u005b", json.dumps(receipt)))
    return rc


if __name__ == '__main__':
    sys.exit(main())
