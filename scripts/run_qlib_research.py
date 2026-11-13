#!/usr/bin/env python3
"""Offline Qlib research comparison; a new output directory is required."""
from pathlib import Path
import argparse
import json
import os
import sys


def main(argv=None):
    parser = argparse.ArgumentParser(description='真实 Qlib 合成研究对照；不发布模型、不运行交易。')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('--demo', action='store_true', help='项目自制 80 会话 / 3 证券样例')
    source.add_argument('--input', type=Path, help='显式合成输入 JSON；不接受真实材料改标')
    parser.add_argument('--output', type=Path, required=True, help='尚不存在的输出目录')
    args = parser.parse_args(argv)
    output = args.output.absolute()
    if output.exists() or output.is_symlink():
        parser.error('输出目录已存在；不会覆盖。请选择全新目录。')
    output.mkdir(mode=0o700)
    os.environ['ASHARE_VAR_DIR'] = str(output / 'unused-var')
    os.environ['MPLCONFIGDIR'] = str(output / 'mpl')
    os.environ['MLFLOW_TRACKING_URI'] = (output / 'mlruns').as_uri()
    os.environ['IPYTHONDIR'] = str(output / 'ipython')
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from apps.api import data
    from apps.api.qlib_research import QlibResearchAdapter
    if args.demo:
        sample = data.demo_payload().model_dump(mode='json')
        payload = {'synthetic': True, 'source': sample['source'], 'rows': sample['rows'],
                   'session_dates': sorted({r['date'] for r in sample['rows']})}
    else:
        def unique(pairs):
            result = {}
            for key, value in pairs:
                if key in result: raise ValueError('QLIB_DUPLICATE_JSON_KEY')
                result[key] = value
            return result
        with args.input.open('rb') as stream:
            raw = stream.read(2 * 1024 * 1024 + 1)
        if len(raw) > 2 * 1024 * 1024: raise ValueError('QLIB_INPUT_BYTE_BUDGET')
        payload = json.loads(raw, object_pairs_hook=unique)
    result = QlibResearchAdapter().run(payload)
    with (output / 'research.json').open('x', encoding='utf-8') as stream:
        json.dump(result, stream, ensure_ascii=False, indent=2, allow_nan=False)
    print(json.dumps({'result': str(output / 'research.json'), 'comparison': result['comparison'],
                      'boundaries': result['boundaries']}, ensure_ascii=False))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
