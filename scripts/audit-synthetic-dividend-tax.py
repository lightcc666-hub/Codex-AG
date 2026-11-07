#!/usr/bin/env python3
"""核验现有合成组合报告的现金分红税；不运行策略、不修改原报告或账户。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.sample_inspection import strict_json
from apps.api.synthetic_dividend_tax import audit_cash_dividend


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--input', required=True, help='合成target、report、declaration及可选collections组成的JSON')
    parser.add_argument('--output', required=True, help='全新JSON核验文件；拒绝覆盖')
    args = parser.parse_args()
    try:
        output = Path(args.output)
        if output.exists() or output.is_symlink():
            raise ValueError('OUTPUT_EXISTS')
        with Path(args.input).open('rb') as f:
            raw = f.read(4*1024*1024+1)
        if not 0 < len(raw) <= 4*1024*1024:
            raise ValueError('INPUT_SIZE')
        value = strict_json(raw)
        if not isinstance(value, dict) or set(value) - {'target', 'report', 'declaration', 'collections'}:
            raise ValueError('INPUT_SCHEMA')
        result = audit_cash_dividend(value['target'], value['report'], value['declaration'], value.get('collections', []))
        if len(json.dumps(result, ensure_ascii=False).encode()) > 4*1024*1024:
            raise ValueError('OUTPUT_SIZE')
        spec = importlib.util.spec_from_file_location('tax_audit_output_io', Path(__file__).with_name('paper-recovery-bundle.py'))
        io = importlib.util.module_from_spec(spec); spec.loader.exec_module(io)
        io.write_new(output, result)
        print(json.dumps({'status': result['status'], 'message': '合成税额核验已生成；不是税后回测或实际扣税回执',
                          'effective_forward_days': 0, 'live_enabled': False}, ensure_ascii=False))
        return 0
    except Exception as exc:
        code = str(exc) if isinstance(exc, ValueError) else ''
        if not code.isupper() or len(code) > 100:
            code = 'SYNTHETIC_TAX_AUDIT_REJECTED'
        print(json.dumps({'status': 'FAILED', 'error_code': code,
                          'message': '核验未完成；请保留错误码，核对合成声明、事件范围和全新输出路径',
                          'effective_forward_days': 0, 'live_enabled': False}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
