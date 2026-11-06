#!/usr/bin/env python3
"""四文件合成研究 → 新JSON报告；不启动服务、队列或账户。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from apps.api.offline_research import research
from apps.api.sample_inspection import strict_json
spec = importlib.util.spec_from_file_location('offline_output_io', Path(__file__).with_name('paper-recovery-bundle.py'))
io = importlib.util.module_from_spec(spec); spec.loader.exec_module(io)


def read(path, limit):
    with Path(path).open('rb') as f:
        content = f.read(limit+1)
    if not 0 < len(content) <= limit:
        raise ValueError('INPUT_SIZE')
    return content


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ('sample','reference','license-evidence','declaration','config','output'):
        parser.add_argument('--'+field, required=True)
    parser.add_argument('--confirm-self-authored-research', action='store_true')
    args = parser.parse_args()
    try:
        if Path(args.output).exists() or Path(args.output).is_symlink():
            raise ValueError('OUTPUT_EXISTS')
        result = research(read(args.sample,5*1024*1024), read(args.reference,4*1024*1024),
            read(args.license_evidence,1024*1024), strict_json(read(args.declaration,65536)),
            strict_json(read(args.config,65536)),
            'SELF_AUTHORED_SYNTHETIC_RESEARCH' if args.confirm_self_authored_research else None)
        if len((json.dumps(result,ensure_ascii=False,indent=2,allow_nan=False)+'\n').encode()) > 16*1024*1024:
            raise ValueError('REPORT_SIZE_LIMIT')
        io.write_new(args.output,result)
        print(json.dumps({'status':'COMPLETED','result_sha256':result['result_sha256'],
                          'effective_forward_days':0,'live_enabled':False}))
        return 0
    except Exception as exc:
        code = str(exc) if isinstance(exc,ValueError) else ''
        if not code.isupper() or len(code)>80:code = 'OFFLINE_RESEARCH_REJECTED'
        print(json.dumps({'status':'FAILED','error_code':code,'live_enabled':False}))
        return 2


if __name__ == '__main__':
    raise SystemExit(main())
