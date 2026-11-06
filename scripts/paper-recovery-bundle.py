#!/usr/bin/env python3
"""Export paused synthetic history, or independently replay an anchored bundle."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.paper_recovery_bundle import MAX_BYTES, export_bundle, replay_bundle


def unique(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError('DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def write_new(path, value):
    from apps.api.workbench_writer import require_owner
    path = Path(path)
    require_owner(path.parent)
    encoded = (json.dumps(value, ensure_ascii=False, indent=2, allow_nan=False)+'\n').encode()
    fd, temporary = tempfile.mkstemp(prefix='.paper-recovery-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(encoded); handle.flush(); os.fsync(handle.fileno())
        os.link(temporary, path)  # Exclusive publication: never replace an earlier result.
    finally:
        Path(temporary).unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='command', required=True)
    export = sub.add_parser('export')
    export.add_argument('--var-dir', required=True)
    export.add_argument('--strategy-id', required=True)
    replay = sub.add_parser('replay')
    replay.add_argument('--input', required=True)
    replay.add_argument('--expected-sha256', required=True)
    for command in (export, replay): command.add_argument('--output', required=True)
    args = parser.parse_args()
    try:
        if args.command == 'export':
            result = export_bundle(args.var_dir, args.strategy_id)
        else:
            with Path(args.input).open('rb') as handle: raw = handle.read(MAX_BYTES+1)
            if len(raw) > MAX_BYTES: raise ValueError('BUNDLE_TOO_LARGE')
            def nonfinite(_): raise ValueError('NONFINITE_JSON')
            packet = json.loads(raw, object_pairs_hook=unique, parse_constant=nonfinite)
            result = replay_bundle(packet, expected_sha256=args.expected_sha256)
        write_new(args.output, result)
        print(json.dumps({'status': 'EXPORTED' if args.command == 'export' else result['status'],
            'output': args.output, 'bundle_sha256': result['bundle_sha256'],
            'resume_authorized': False, 'effective_real_observation_days': 0, 'live_permission': False}))
        return 0
    except Exception as exc:
        # Emit a stable failure class/code, never input data, account secrets or a traceback.
        from fastapi import HTTPException
        code = exc.detail.get('code', 'REJECTED') if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) else type(exc).__name__
        if isinstance(exc, ValueError) and str(exc).isupper() and len(str(exc)) < 100: code = str(exc)
        print(json.dumps({'status':'FAILED','error_code':code,'resume_authorized':False,
                          'effective_real_observation_days':0,'live_permission':False}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
