"""Explicit offline artifact migration; never operates on an unselected runtime."""
from __future__ import annotations
import argparse
import importlib.util
import json
import sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))


def main():
    parser=argparse.ArgumentParser(description='产物引用迁移：先停止本地服务；原地迁移前自动创建并恢复校验备份')
    parser.add_argument('action',choices=['migrate','status','rollback'])
    parser.add_argument('--var-dir',required=True,type=Path)
    parser.add_argument('--backup-id',help='重启续迁移时复用覆盖待处理原始行的已验证备份')
    parser.add_argument('--migration-id')
    parser.add_argument('--limit',type=int,default=100)
    args=parser.parse_args();root=args.var_dir.resolve()
    if not root.is_dir() or not (root/'business.sqlite').is_file() or not (root/'research_catalog.sqlite').is_file():
        parser.error('必须显式选择既有研究运行目录，不能创建空库冒充旧数据')
    if not 1<=args.limit<=10000:parser.error('limit必须为1至10000')
    spec=importlib.util.spec_from_file_location('ashare_manage',ROOT/'scripts/manage.py')
    manage=importlib.util.module_from_spec(spec);spec.loader.exec_module(manage)
    from apps.api.artifact_migrations import migrate_artifacts,rollback_artifact_migration,migration_status
    from apps.api.platform import create_backup,verify_migration_backup
    with manage.lifecycle_lock(root):
        if (root/'processes.json').exists():
            parser.error('请先使用原有停止流程结束API和worker；不能在运行目录有进程记录时迁移')
        if args.action=='status':result=migration_status(root)
        elif args.action=='rollback':
            if not args.migration_id:parser.error('回退需要明确 --migration-id')
            result=rollback_artifact_migration(root,args.migration_id)
        else:
            backup_id=args.backup_id or create_backup(root)['id']
            verify_migration_backup(root,backup_id)
            result=migrate_artifacts(root,backup_id=backup_id,limit=args.limit)
            result={'backup_id':backup_id,**result}
            result['status']='PARTIAL' if result.get('failed') or result.get('has_more') else 'COMPLETED'
    print(json.dumps(result,ensure_ascii=False,indent=2))
    if result.get('status') in {'FAILED','PARTIAL','BLOCKED'}:return 1
    return 0

if __name__=='__main__':
    raise SystemExit(main())
