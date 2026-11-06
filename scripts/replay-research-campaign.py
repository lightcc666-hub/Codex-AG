"""Verify historical shared-budget evidence without a running service or database."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.api.research_campaign import MAX_BYTES, VerifyInput, verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--expected-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.bundle.stat().st_size > MAX_BYTES:
        raise SystemExit('bundle exceeds 16MiB')
    if args.output.exists():
        raise SystemExit('output exists; preserve previous evidence')
    value = json.loads(args.bundle.read_text(encoding='utf-8'))
    # The expected digest is independently supplied, never trusted from the file.
    value['expected_sha256'] = args.expected_sha256
    result = verify(VerifyInput.model_validate(value))
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({'status': result['status'], 'live_authorized': False}))
    raise SystemExit(0 if result['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING' else 1)


if __name__ == '__main__':
    main()
