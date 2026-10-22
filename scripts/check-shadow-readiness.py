#!/usr/bin/env python3
"""Read bounded local declarations; print diagnostics, never start shadow runs."""
import argparse
from datetime import datetime, timezone
import importlib.util
import json
from pathlib import Path
import sys


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    args = parser.parse_args()
    try:
        with args.input.open('rb') as stream:
            raw = stream.read(1024 * 1024 + 1)
        if len(raw) > 1024 * 1024:
            raise ValueError('input exceeds 1 MiB')
        def pairs(values):
            result = {}
            for key, value in values:
                if key in result:
                    raise ValueError('duplicate JSON key')
                result[key] = value
            return result
        def reject_constant(value):
            raise ValueError('nonfinite JSON value')
        bundle = json.loads(raw, object_pairs_hook=pairs, parse_constant=reject_constant)
        path = Path(__file__).resolve().parents[1] / 'apps/api/shadow_readiness.py'
        spec = importlib.util.spec_from_file_location('shadow_readiness', path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        result = module.assess_readiness(bundle, checked_at=datetime.now(timezone.utc).isoformat())
        print(json.dumps(result, ensure_ascii=False, indent=2))
        # 0 means contract diagnostics passed; result still explicitly BLOCKED.
        return 0 if result['contract_checks_passed'] else 2
    except (OSError, ValueError, TypeError, RecursionError):
        print(json.dumps({'error': 'INVALID_READINESS_INPUT', 'real_shadow_start': 'BLOCKED',
                          'effective_day_increment': 0, 'live_permission': False}))
        return 2


if __name__ == '__main__':
    sys.exit(main())
