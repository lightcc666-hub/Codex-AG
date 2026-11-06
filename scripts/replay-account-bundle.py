"""Verify a captured local-account or period/monthly-history bundle; restore no authority."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.ledger_monthly_reports import MAX_BUNDLE_BYTES, verify_monthly_report, verify_monthly_history


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('bundle', type=Path)
    parser.add_argument('--expected-sha256', required=True)
    parser.add_argument('--output', type=Path, required=True)
    args = parser.parse_args()
    if args.bundle.stat().st_size > MAX_BUNDLE_BYTES:
        raise SystemExit('Bundle exceeds the 16 MiB contract; no truncation allowed')
    if args.output.exists():
        raise SystemExit('Output exists; preserve previous evidence')
    value = json.loads(args.bundle.read_text(encoding='utf-8'))
    snapshot = value.get('snapshot', value)
    if snapshot.get('format_version') in {'local-account-period-v1', 'local-account-period-history-v1'} and 'canonical_snapshot_json' in value:
        from apps.api.ledger_period_reports import canonical
        if value['canonical_snapshot_json'] != canonical(snapshot):
            raise SystemExit('Period canonical bytes differ from snapshot')
    if snapshot.get('format_version') == 'local-account-period-v1':
        from apps.api.ledger_period_reports import verify_period_report
        result = verify_period_report(snapshot, args.expected_sha256)
    elif snapshot.get('format_version') == 'local-account-period-history-v1':
        from apps.api.ledger_period_reports import verify_period_history
        result = verify_period_history(snapshot, args.expected_sha256)
    elif snapshot.get('format_version') == 'local-account-month-history-v1':
        result = verify_monthly_history(snapshot, args.expected_sha256)
    elif snapshot.get('format_version') == 'local-account-month-v1':
        result = verify_monthly_report(snapshot, args.expected_sha256)
    else:
        from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
        result = verify_lifecycle_bundle(snapshot, args.expected_sha256)
    if result.get('current_authority_restored', False) or result.get('live_authorized', False):
        raise SystemExit('Historical verification cannot restore current execution authority')
    from apps.api.workbench_writer import require_owner
    require_owner(args.output.parent)
    with args.output.open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2)
        stream.write('\n')
    print(json.dumps({'status':result['status'],'current_authority_restored':False,'live_authorized':False}))
    if result['status'] not in {'VERIFIED_HISTORICAL_ACCOUNTING','VERIFIED_HISTORICAL_ACCOUNT_REPORT','VERIFIED_HISTORICAL_ACCOUNT_MONTH_HISTORY','VERIFIED_HISTORICAL_PERIOD_REPORT','VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY'}:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
