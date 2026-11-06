#!/usr/bin/env python3
"""本地主数据模板与字段检查，不联网，不取得许可，不推定历史事实。"""
import argparse
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.reference_preparation import save_template, check


def main():
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest='command', required=True)
    draft = sub.add_parser('template')
    for name in ('start', 'end', 'symbols', 'output'):
        draft.add_argument('--'+name, required=True)
    sub.add_parser('check').add_argument('--input', required=True)
    converter = sub.add_parser('csv')
    converter.add_argument('--directory', required=True)
    converter.add_argument('--output', required=True)
    a = p.parse_args()
    try:
        if a.command == 'template':
            result = save_template(a.output, a.start, a.end, a.symbols)
        elif a.command == 'csv':
            from apps.api.reference_csv import convert_directory
            result = convert_directory(a.directory, a.output)
        else:
            with Path(a.input).open('rb') as f:
                raw = f.read(4*1024*1024+1)
            if not 0 < len(raw) <= 4*1024*1024:
                raise ValueError('INPUT_SIZE')
            result = check(raw)
        print(json.dumps(result, ensure_ascii=False))
        return 2 if result.get('valid_structure') is False else 0
    except Exception as exc:
        from apps.api.reference_csv import ReferenceCSVError
        if isinstance(exc, ReferenceCSVError):
            print(json.dumps({'status':'REJECTED','message':exc.message(),'license_authorized':False},ensure_ascii=False))
            return 2
        print(json.dumps({'status': 'REJECTED', 'error_class': type(exc).__name__,
                          'message': '未生成或未通过检查：请核对日期、沪深主板代码、文件格式及新输出位置。不要覆盖原文件。',
                          'license_authorized': False}, ensure_ascii=False))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
