"""Local stop-first research release manager; never approves arbitrary builds."""
from __future__ import annotations
import argparse,json,re,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import application_releases as releases,release_packages as packages
from scripts.release_processes import start_active,stop_active
from scripts.release_audit import audit_generations


RECOVERY_CONFIRMATION = 'RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED'


def _nonempty(value):
    if not value.strip(): raise argparse.ArgumentTypeError('必须填写非空的声明身份或审查理由。')
    return value


def _error_guidance(code):
    if code.startswith('TRAINING_COST_'):
        if 'STALE' in code or 'CONFLICT' in code:
            return '费用凭证与当前分支、训练尝试或既有结算不一致。保留原凭证，核对 training-cost-preview；不能覆盖已声明费用或直接改历史快照。'
        return '训练费用尚未通过核验。先解决未决执行和其他恢复阻断，再为每个历史成本分项填写金额与账目依据；零值也须明确说明。结算不代表外部账单已核验，也不会恢复业务。'
    if code.startswith('RECOVERY_'):
        if code=='RECOVERY_BLOCKED':
            return '恢复审查存在阻断项。使用 show-recovery 查看每项 code、scope 和计数；全部未决任务、费用与账务事项必须核验，不得用理由覆盖。'
        if code in ('RECOVERY_NOT_ROLLBACK','RECOVERY_INVALID_SNAPSHOT','RECOVERY_REVIEW_LIMIT','RECOVERY_COMPATIBILITY'):
            return '缺少合格回滚回执、证据完整性、审查容量或版本兼容条件。保留现状并核对安全预览；不能更换任意分支、忽略超限或在恢复中迁移。'
        if any(term in code for term in ('STALE','GENERATION','CHANGED')):
            return '恢复预览或代际已变化。重新运行 recovery-preview，核对新摘要和全部差异；旧批准不能沿用。'
        if any(term in code for term in ('BRANCH','DIVERG','DIFFERENCE','FACTS','ASSET','INTEGRITY','SCHEMA')):
            return '分支、账务或资产核对未通过。保留受限模式与两个分支，按审查证据定位差异；不会自动合并、丢弃事实或执行迁移。'
        if any(term in code for term in ('PENDING','TASK','COST','TRAIN','ORDER','LEDGER','ACCOUNT','UNSETTLED','IDEMPOTENCY')):
            return '仍有未决任务、费用、订单或账务事项。全部阻断项须通过相应业务核验解决；操作者理由不能覆盖，不能一键解锁。'
        if any(term in code for term in ('CONFIRM','ACTOR','REASON','APPROVAL')):
            return '批准材料不完整或确认不匹配。先审查固定预览，再提供声明身份、理由、代际和指定确认短语；不允许跳过核验。'
        if any(term in code for term in ('FAILED','REQUIRED','INCOMPLETE','BUSY','ACTIVE','LOCK')):
            return '恢复操作未完成或现场尚未停稳。先核对 status 与操作记录；必要时 stop 后执行 recover 收口。未知结果不得换幂等键重做，也不会自动恢复业务。'
        return '恢复被阻断。核对安全预览与操作记录，保留受限状态；不执行任意合并、迁移或自动解锁。'
    return '操作未完成；请检查版本状态、预检或恢复记录。不会自动安装依赖、解除恢复门禁或执行未知迁移。'


def _public_recovery(value, action):
    """Do not forward private controller snapshots/credential identities to CLI."""
    if not isinstance(value,dict): raise ValueError('Invalid recovery response')
    if action!='approve-recovery':
        fields=('preview_id','preview_sha256','created_at','status','expected_generation','release_id','source_branch','checks','differences','blockers','planned_effects','operator_identity_scope')
        return {key:value[key] for key in fields if key in value}
    result={key:value[key] for key in ('operation_id','state') if key in value}
    activation=value.get('activation',{})
    result['activation']={key:activation[key] for key in ('activation_id','generation','release_id','runtime_generation','operation_id','mode') if key in activation}
    recovery=value.get('recovery',{})
    result['recovery']={key:recovery[key] for key in ('preview_id','source_digest','retained_sources','automatic_start','automatic_business_resume','automatic_merge','live_enabled','operator_identity_scope') if key in recovery}
    stop=recovery.get('stop_audit',{})
    if isinstance(stop,dict):result['recovery']['stop_audit']={key:stop[key] for key in ('before_stopped','after_stopped','runtime_version','audit_action','original_reason_preserved_in_audit') if key in stop}
    branch=recovery.get('selected_branch')
    if isinstance(branch,str):result['recovery']['selected_branch']=branch
    elif isinstance(branch,dict):result['recovery']['selected_branch']={key:branch[key] for key in ('rollback_operation_id','runtime_generation','selection') if key in branch}
    health=value.get('candidate_health',{})
    if isinstance(health,dict):result['candidate_health']={key:health[key] for key in ('status','mode') if key in health}
    result['next_action']='先核对 status。批准不自动启动服务；后续 start 后仍为业务停止，须另按既有 resume 前置条件与审计流程处理。不得直接改停止状态或自动重试未知结果。'
    return result


def _public_cost(value, action):
    """Keep credential/build identities and private accounting prose off stdout."""
    context = value['context']
    result = {'job_id': context['job_id'], 'attempt': context['attempt'], 'fence': context['fence'],
              'cost_scope': context['cost_scope'], 'snapshot_sha256': context['snapshot_sha256'],
              'evidence_scope': 'LOCAL_OPERATOR_ACCOUNTING_DECLARATION', 'provider_invoice_verified': False,
              'automatic_business_resume': False}
    if action == 'training-cost-preview':
        result.update({key: value[key] for key in ('preview_id', 'preview_sha256', 'created_at', 'required_components', 'confirmation', 'cost_status')})
    else:
        declared = value['declaration']
        result.update(receipt_sha256=value['receipt_sha256'], total_cost_status=value['total_cost_status'],
                      total_cost_cny=declared['total_cost_cny'], components_cny=declared['components_cny'],
                      evidence_sha256=declared['evidence_sha256'], historical_snapshots_modified=False)
        result['next_action'] = '结算只保存审计凭证。重新运行 recovery-preview，核对新的预览摘要，再单独批准恢复；服务与业务仍不会自动启动。'
    return result


def _cost_request(path):
    # One explicit, bounded local document. Do not include its private contents in errors.
    path = releases._root(path)
    if not path.is_file() or path.stat().st_size > 65536:
        releases._fail('TRAINING_COST_INVALID_DECLARATION', 'Invalid cost request file')
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                releases._fail('TRAINING_COST_INVALID_DECLARATION', 'Duplicate request field')
            result[key] = value
        return result
    with path.open('rb') as handle:
        raw = handle.read(65537)
    if len(raw) > 65536:
        releases._fail('TRAINING_COST_INVALID_DECLARATION', 'Cost request file too large')
    value = json.loads(raw, object_pairs_hook=unique)
    if not isinstance(value, dict) or set(value) != {'components', 'evidence'}:
        releases._fail('TRAINING_COST_INVALID_DECLARATION', 'Exactly components and evidence required')
    return value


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
    recovery_preview=sub.add_parser('recovery-preview',help='生成回滚后保留分支的固定审查预览，不解除受限模式');recovery_preview.add_argument('--release-id',required=True)
    show_recovery=sub.add_parser('show-recovery',help='只读已保存的安全恢复预览');show_recovery.add_argument('--preview-id',required=True)
    approve=sub.add_parser('approve-recovery',help='批准已核验恢复计划，完成后仍保持业务停止');approve.add_argument('--preview-id',required=True);approve.add_argument('--preview-sha256',required=True)
    approve.add_argument('--actor',type=_nonempty,required=True,help='本机声明身份，不等于已认证自然人');approve.add_argument('--reason',type=_nonempty,required=True)
    approve.add_argument('--confirmation',required=True,choices=[RECOVERY_CONFIRMATION])
    cost_preview=sub.add_parser('training-cost-preview',help='预览保留分支中全部历史训练尝试的费用结算绑定');cost_preview.add_argument('--release-id',required=True);cost_preview.add_argument('--job-id',required=True)
    cost_settle=sub.add_parser('settle-training-cost',help='声明本地训练总成本并保留原UNKNOWN证据，不解除恢复门禁')
    cost_settle.add_argument('--preview-id',required=True);cost_settle.add_argument('--preview-sha256',required=True)
    cost_settle.add_argument('--request-json',type=Path,required=True,help='仅含components和evidence对象的本地JSON；每个分项必须有金额与依据')
    cost_settle.add_argument('--actor',type=_nonempty,required=True);cost_settle.add_argument('--reason',type=_nonempty,required=True)
    cost_settle.add_argument('--confirmation',required=True,choices=['DECLARE_ALL_HISTORICAL_TRAINING_COSTS'])
    for command in (initialize,activate,rollback,approve):
        command.add_argument('--operation-id',required=True);command.add_argument('--idempotency-key',required=True)
    for command in (activate,rollback,approve):command.add_argument('--expected-generation',required=True,type=int)
    for name in ('status','audit','recover','start','stop'):sub.add_parser(name)
    args=parser.parse_args();root=args.installation
    try:
        if args.action in ('training-cost-preview','settle-training-cost'):
            from scripts import release_training_cost as training_cost
            if args.action=='training-cost-preview':result=training_cost.preview_training_cost(root,release_id=args.release_id,job_id=args.job_id)
            else:result=training_cost.settle_training_cost(root,preview_id=args.preview_id,preview_sha256=args.preview_sha256,**_cost_request(args.request_json),actor=args.actor,reason=args.reason,confirmation=args.confirmation)
            result=_public_cost(result,args.action)
        elif args.action in ('recovery-preview','show-recovery','approve-recovery'):
            from scripts import release_recovery as recovery
            if args.action=='recovery-preview': result=recovery.preview_recovery(root,release_id=args.release_id)
            elif args.action=='show-recovery': result=recovery.read_preview(root,preview_id=args.preview_id)
            else: result=recovery.approve_recovery(root,preview_id=args.preview_id,preview_sha256=args.preview_sha256,expected_generation=args.expected_generation,operation_id=args.operation_id,idempotency_key=args.idempotency_key,actor=args.actor,reason=args.reason,confirmation=args.confirmation)
        elif args.action=='inspect-package':result=packages.inspect_package(args.archive)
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
        if args.action in ('recovery-preview','show-recovery','approve-recovery'): result=_public_recovery(result,args.action)
        print(json.dumps(result,ensure_ascii=False,indent=2));return 0
    except Exception as exc:
        # Exception detail can contain filesystem/provider/user data; keep the code only.
        code=getattr(exc,'code',type(exc).__name__)
        if not isinstance(code,str) or not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,99}',code): code='UNSAFE_ERROR_DETAIL_OMITTED'
        print(json.dumps({'status':'BLOCKED','code':code,'message':_error_guidance(code)},ensure_ascii=False));return 1


if __name__=='__main__':raise SystemExit(main())
