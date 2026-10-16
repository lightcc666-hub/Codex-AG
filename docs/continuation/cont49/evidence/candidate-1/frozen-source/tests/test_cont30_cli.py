"""CLI contract tests with explicit stubbed recovery functions; no runtime/process claims."""
import importlib.util
import json
from pathlib import Path
import sys
import types
import pytest


@pytest.fixture
def cli(monkeypatch):
    path=Path(__file__).resolve().parents[1]/'scripts/release-manager.py'
    spec=importlib.util.spec_from_file_location('cont30_cli_under_test',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    import scripts
    backend=types.ModuleType('scripts.release_recovery')
    monkeypatch.setitem(sys.modules,'scripts.release_recovery',backend)
    monkeypatch.setattr(scripts,'release_recovery',backend,raising=False)
    return module,backend


def invoke(cli,monkeypatch,capsys,*args):
    module,_=cli
    monkeypatch.setattr(sys,'argv',['release-manager.py','--installation','/tmp/explicit-cli-stub-only',*args])
    code=module.main();return code,json.loads(capsys.readouterr().out)


def approval_args():
    return ['approve-recovery','--preview-id','review-1','--preview-sha256','a'*64,'--expected-generation','7',
        '--operation-id','recovery-1','--idempotency-key','unchanged-request-key','--actor','测试声明操作者','--reason','审查保留分支且保持业务停止',
        '--confirmation','RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED']


def test_preview_and_show_call_read_only_contract_and_drop_private_snapshot(cli,monkeypatch,capsys):
    _,backend=cli;calls=[]
    safe={'preview_id':'review-1','preview_sha256':'a'*64,'status':'BLOCKED','expected_generation':7,'release_id':'version-b',
        'source_branch':{'rollback_operation_id':'rollback-1','runtime_generation':'branch-b','selection':'RECEIPT_BOUND_RETAINED_BRANCH'},
        'blockers':[{'code':'RECOVERY_PENDING_TASKS','scope':'jobs','count':1,'message':'仍有排队任务'}],
        'planned_effects':{'business_stopped':True,'automatic_start':False,'automatic_merge':False,'live_enabled':False,'records_deleted':0}}
    backend.preview_recovery=lambda root,**kw:(calls.append(('preview',root,kw)) or {**safe,'snapshot':{'auth_tokens':'SECRET'},'credential_identity':'PRIVATE'})
    backend.read_preview=lambda root,**kw:(calls.append(('show',root,kw)) or {**safe,'snapshot':'PRIVATE'})
    code,result=invoke(cli,monkeypatch,capsys,'recovery-preview','--release-id','version-b');assert code==0 and result==safe
    code,result=invoke(cli,monkeypatch,capsys,'show-recovery','--preview-id','review-1');assert code==0 and result==safe
    assert calls[0][2]=={'release_id':'version-b'} and calls[1][2]=={'preview_id':'review-1'}
    assert 'SECRET' not in json.dumps(result) and 'snapshot' not in result


def test_approve_forwards_exact_binding_and_does_not_start_or_resume(cli,monkeypatch,capsys):
    module,backend=cli;calls=[]
    monkeypatch.setattr(module,'start_active',lambda *_:pytest.fail('CLI must not start during approval'))
    backend.approve_recovery=lambda root,**kw:(calls.append((root,kw)) or {'operation_id':'recovery-1','state':'ACTIVE',
        'activation':{'generation':8,'mode':'ACTIVE_RESEARCH','runtime_generation':'new-generation','credential_identity':'SECRET'},
        'recovery':{'preview_id':'review-1','stop_audit':{'before_stopped':False,'after_stopped':True,'original_reason':'SECRET'},'selected_branch':{'runtime_generation':'branch-b','snapshot':'SECRET'},'snapshot':'SECRET'},
        'candidate_health':{'status':'PASS','token':'SECRET'},'snapshot':'SECRET'})
    code,result=invoke(cli,monkeypatch,capsys,*approval_args());assert code==0
    assert calls[0][1]==dict(preview_id='review-1',preview_sha256='a'*64,expected_generation=7,operation_id='recovery-1',idempotency_key='unchanged-request-key',actor='测试声明操作者',reason='审查保留分支且保持业务停止',confirmation='RESTORE_RETAINED_BRANCH_AND_KEEP_STOPPED')
    assert result['recovery']['stop_audit']=={'before_stopped':False,'after_stopped':True}
    assert result['activation']['generation']==8 and '仍为业务停止' in result['next_action']
    assert 'SECRET' not in json.dumps(result) and 'credential_identity' not in json.dumps(result)


@pytest.mark.parametrize('missing',['--preview-id','--preview-sha256','--expected-generation','--operation-id','--idempotency-key','--actor','--reason','--confirmation'])
def test_approval_missing_binding_never_calls_backend(cli,monkeypatch,capsys,missing):
    _,backend=cli;backend.approve_recovery=lambda *a,**kw:pytest.fail('unbound approval')
    args=approval_args();index=args.index(missing);del args[index:index+2]
    monkeypatch.setattr(sys,'argv',['release-manager.py','--installation','/tmp/cli-test',*args])
    with pytest.raises(SystemExit) as e:cli[0].main()
    assert e.value.code==2;capsys.readouterr()


@pytest.mark.parametrize('flag,value',[('--confirmation','UNLOCK_EVERYTHING'),('--actor',' '),('--reason',''),('--expected-generation','not-an-integer')])
def test_invalid_explicit_approval_rejected_by_parser(cli,monkeypatch,capsys,flag,value):
    args=approval_args();args[args.index(flag)+1]=value
    monkeypatch.setattr(sys,'argv',['release-manager.py','--installation','/tmp/cli-test',*args])
    with pytest.raises(SystemExit) as e:cli[0].main()
    assert e.value.code==2;capsys.readouterr()


@pytest.mark.parametrize('error_code,expected',[('RECOVERY_STALE_PREVIEW','旧批准不能沿用'),('RECOVERY_BLOCKED','全部未决任务'),('RECOVERY_PENDING_COSTS','未决任务、费用'),('RECOVERY_ACTIVE_DIVERGED','分支、账务或资产'),('RECOVERY_BRANCH_CHANGED','旧批准不能沿用'),('RECOVERY_FAILED','recover'),('RECOVERY_CONFIRMATION_REQUIRED','指定确认短语'),('RECOVERY_COMPATIBILITY','恢复中迁移')])
def test_safe_actionable_error_guidance_never_prints_exception_payload(cli,monkeypatch,capsys,error_code,expected):
    _,backend=cli
    def failure(*a,**kw):
        exc=ValueError('SECRET_TOKEN_AND_PRIVATE_PAYLOAD');exc.code=error_code;raise exc
    backend.approve_recovery=failure
    code,result=invoke(cli,monkeypatch,capsys,*approval_args())
    assert code==1 and result['status']=='BLOCKED' and result['code']==error_code
    assert expected in result['message'] and 'SECRET' not in json.dumps(result)


def test_existing_status_behavior_preserved(cli,monkeypatch,capsys):
    module,_=cli;monkeypatch.setattr(module.releases,'status',lambda root:{'activation':{'mode':'RECOVERY_REQUIRED','generation':7}})
    code,result=invoke(cli,monkeypatch,capsys,'status');assert code==0 and result=={'activation':{'mode':'RECOVERY_REQUIRED','generation':7}}
