"""Offline verify complete paged-data lineage, PIT and an optional fixed rule report."""
import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from apps.api.data_continuity_replay import LIMIT, verify
from apps.api.raw_normalization import unique_object


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--expected-sha256', required=True)
    parser.add_argument('--output', required=True, type=Path)
    args = parser.parse_args()
    if args.bundle.stat().st_size > LIMIT:
        raise SystemExit('bundle exceeds 16 MiB')
    if args.output.exists():
        raise SystemExit('output exists; preserve previous result')
    raw = args.bundle.read_bytes()
    if len(raw) > LIMIT:
        raise SystemExit('bundle exceeds 16 MiB')
    envelope = json.loads(raw, object_pairs_hook=unique_object)
    result = verify(envelope, args.expected_sha256)
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x', encoding='utf-8') as handle:
        json.dump(result, handle, ensure_ascii=False, indent=2)
        handle.write('\n')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['status'] == 'EXACT' else 1


if __name__ == '__main__':
    raise SystemExit(main())
