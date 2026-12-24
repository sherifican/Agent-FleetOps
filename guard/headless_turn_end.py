#!/usr/bin/env python3
"""Check a retained JSON result after worker exit; emit one caller-owned receipt.

This text-only adapter supplies no tool evidence and never invokes the Stop hook.
Process status zero is reserved for a PASS receipt, including for empty result text.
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
    if args.worker_exit_code != 0:
        return 'WORKER_FAILED'
    if data is None:
        return 'CAPTURE_UNREADABLE'
    if not data:
        return 'CAPTURE_EMPTY'
    try:
        text = data.decode('utf-8', errors='strict')
    except UnicodeError:
        return 'CAPTURE_ENCODING'
    try:
        obj = json.loads(text, object_pairs_hook=unique_object, parse_constant=reject_constant)
    except (ValueError, RecursionError):
        return 'CAPTURE_JSON_INVALID'
    if not isinstance(obj, dict):
        return 'CAPTURE_JSON_INVALID'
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
    try:
        turn = [{'type': 'assistant', 'message': {'content': obj['result']}}]
        bad = gate.scan_turn(turn, *compiled, cfg=cfg)
        end['findings'] = [dict(claim=claim, missing_subjects=missing,
                                context=context, where=where)
                           for claim, missing, context, where in bad]
    except Exception:
        return 'SCAN_ERROR'
    end['coverage'] = 'result-text-only'
    if any(claim == 'CANNOT CHECK' for claim, _, _, _ in bad):
        return 'SCAN_INCOMPLETE'
    return 'UNBACKED_CLAIM' if bad else 'PASS'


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
                                              checker_exit_status=2))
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
