#!/usr/bin/env python3
"""核验已有未发布人工文件回执；不接收新数据、不授权或启动真实观察。"""
import argparse
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--var-dir', required=True, type=Path, help='已有接收目录；不会初始化新目录')
    parser.add_argument('--run-id', required=True)
    parser.add_argument('--decision-at', required=True, help='带时区的诊断截止时间，不是历史接收证明')
    args = parser.parse_args()
    from apps.api.shadow_receipt_readiness import inspect_manual_receipts
    result = inspect_manual_receipts(args.var_dir, args.run_id, decision_at=args.decision_at)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    # Success means byte/time binding only, never permission or forward credit.
    return 0 if result['binding_checks_passed'] else 2


if __name__ == '__main__':
    sys.exit(main())
