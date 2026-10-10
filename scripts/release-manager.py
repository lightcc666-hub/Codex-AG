"""Local stop-first research release manager; never approves arbitrary builds."""
from __future__ import annotations
import argparse,json,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import application_releases as releases,release_packages as packages
from scripts.release_processes import start_active,stop_active
from scripts.release_audit import audit_generations


def main():
    parser=argparse.ArgumentParser(description='本地隔离研究版：可信版本登记、停机升级、备份回滚和审计。生产部署不在本命令授权范围内。')
    parser.add_argument('--installation',type=Path,required=True)
    sub=parser.add_subparsers(dest='action',required=True)
    inspect=sub.add_parser('inspect-package');inspect.add_argument('--archive',type=Path,required=True)
    register=sub.add_parser('register');register.add_argument('--archive',type=Path,required=True);register.add_argument('--release-id',required=True)
    initialize=sub.add_parser('initialize');initialize.add_argument('--release-id',required=True);initialize.add_argument('--source-runtime',type=Path,required=True)
    precheck=sub.add_parser('precheck');precheck.add_argument('--release-id',required=True)
    activate=sub.add_parser('activate');activate.add_argument('--release-id',required=True);activate.add_argument('--precheck-id',required=True)
    plan=sub.add_parser('plan-rollback');plan.add_argument('--target-activation-id',required=True)
    rollback=sub.add_parser('rollback');rollback.add_argument('--plan-id',required=True);rollback.add_argument('--plan-sha256',required=True)
    for command in (initialize,activate,rollback):
        command.add_argument('--operation-id',required=True);command.add_argument('--idempotency-key',required=True)
    for command in (activate,rollback):command.add_argument('--expected-generation',required=True,type=int)
    for name in ('status','audit','recover','start','stop'):sub.add_parser(name)
    args=parser.parse_args();root=args.installation
    try:
        if args.action=='inspect-package':result=packages.inspect_package(args.archive)
        elif args.action=='register':result=packages.register_package(root,args.archive,args.release_id)
        elif args.action=='initialize':result=releases.initialize_installation(root,approved_release_id=args.release_id,source_runtime=args.source_runtime,operation_id=args.operation_id,idempotency_key=args.idempotency_key)
        elif args.action=='precheck':result=releases.precheck(root,release_id=args.release_id)
        elif args.action=='activate':result=releases.activate(root,release_id=args.release_id,precheck_id=args.precheck_id,operation_id=args.operation_id,idempotency_key=args.idempotency_key,expected_generation=args.expected_generation)
        elif args.action=='plan-rollback':result=releases.plan_rollback(root,target_activation_id=args.target_activation_id)
        elif args.action=='rollback':result=releases.rollback(root,plan_id=args.plan_id,plan_sha256=args.plan_sha256,operation_id=args.operation_id,idempotency_key=args.idempotency_key,expected_generation=args.expected_generation)
        elif args.action=='status':result=releases.status(root)
        elif args.action=='audit':result=audit_generations(root)
        elif args.action=='recover':result=releases.recover(root)
        elif args.action=='start':result=start_active(root)
        else:result=stop_active(root)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except Exception as exc:
        # Exception detail can contain filesystem/provider/user data; keep the code only.
        print(json.dumps({'status':'BLOCKED','code':getattr(exc,'code',type(exc).__name__),
                          'message':'操作未完成；请检查版本状态、预检或恢复记录。不会自动安装依赖、解除恢复门禁或执行未知迁移。'},ensure_ascii=False));return 1


if __name__=='__main__':raise SystemExit(main())
