"""只读识别旧目录；不迁移、不创建锁、不打开数据库或读取凭据内容。"""
import argparse
import importlib.util
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from apps.api.workbench_migration_preview import preview


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source')
    parser.add_argument('--output',type=Path)
    parser.add_argument('--windows-security',action='store_true',help='附加只读Windows安全诊断；绝不授权迁移或启动')
    args=parser.parse_args()
    source_argument=args.source
    args.source=Path(source_argument)
    if args.output and args.output.resolve().is_relative_to(args.source.resolve()):
        raise SystemExit('预览报告必须写在源目录之外')
    result=preview(args.source)
    if args.windows_security:
        from apps.api.windows_security import inspect_path
        result['windows_security']=inspect_path(source_argument)
        result['status']='BLOCKED'
        result.setdefault('blockers',[]).append(result['windows_security']['reason_code'])
    if args.output:
        spec=importlib.util.spec_from_file_location('migration_report_io',Path(__file__).with_name('paper-recovery-bundle.py'))
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        module.write_new(args.output,result)
    print(json.dumps({k:v for k,v in result.items() if k!='entries'},ensure_ascii=False))
    return 0 if result['status']=='PREVIEW_COMPLETE' else 2


if __name__=='__main__':raise SystemExit(main())
