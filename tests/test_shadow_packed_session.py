"""Actual Linux managed V2 sessions; fresh synthetic data, never market recovery."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import subprocess
import sys
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs, shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime, shadow_sessions, shadow_retry
from apps.api.core import database, digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests import test_shadow_explicit_retry as retry
from tests import test_shadow_frozen_controls as controls
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux managed synthetic sessions only')


@pytest.fixture
def managed(tmp_path,monkeypatch):
    owner=RuntimeWriter(tmp_path/'runtime')
    try:
        app=create_app(tmp_path/'runtime')
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            f=retry.prepare_session(client,app,monkeypatch)
            f['config'].update(input_capture=packed.CONTRACT,compute_mode='SESSION_SYNTHETIC')
            f['strategy']=ok(client,'/shadow-strategies',f['config'])
            ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
            class Managed(tuple):pass
            value=Managed((client,app,f));value.owner=owner
            yield value
    finally:owner.close()


def counts(var):
    with database(var) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(inputs.BINDINGS,)).fetchone()
        return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in (packed.BINDINGS,packed.COMMITS))


def test_multiday_pause_gap_resume_retry_exact_bytes_and_reports(managed,monkeypatch,tmp_path):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    prefix=first.json()['result']['canonical_ledger'];account='/shadow-accounts/'+f['account']['id']
    paused=ok(client,account+'/pause',{'reason':'核对自制合成日记账'})
    assert paused['supervisor_control']['status']=='CHECKPOINTED'
    before=controls.state(managed)
    attempted=daily(client,f,63)
    assert attempted.status_code==409 and attempted.json()['error']['code']=='SHADOW_SESSION_PAUSED'
    assert controls.state(managed)==before and counts(app.state.var_dir)==(1,1)
    assert daily(client,f,62).json()==first.json()
    path='/api/v1/shadow-strategies/'+f['strategy']['id']+'/recover'
    body={'through_date':f['dates'][63],'reason':'合成漏日，只对账，不补造历史成交'}
    headers={'Idempotency-Key':str(uuid.uuid4())}
    gap=client.post(path,json=body,headers=headers);assert gap.status_code==200,gap.text
    missing=gap.json()['items'][0]
    assert gap.json()['account_remains_paused'] and missing['status']=='RECONCILED_MISSING'
    assert missing['result']['canonical_fills']==first.json()['result']['canonical_fills']
    assert client.post(path,json=body,headers=headers).json()==gap.json()
    assert ok(client,account+'/resume',{'reason':'继续合成检查'})['supervisor_control']['status']=='CHECKPOINTED'
    run,old=retry.fail_day(managed,monkeypatch,tmp_path,64)
    p=retry.preview(client,run);assert p['input_capture']==packed.CONTRACT
    original=inputs.encode(old.input_payload)
    retry_path='/api/v1/shadow-runs/'+run+'/retry';request=retry.body(p);key={'Idempotency-Key':str(uuid.uuid4())}
    response=client.post(retry_path,json=request,headers=key);assert response.status_code==200,response.text
    result=response.json();assert result['fence']==2 and result['status']=='COMPLETED'
    assert inputs.encode(shadow_sessions.get(app.state.var_dir,run).input_payload)==original
    assert old.state=='CLOSED' and old.child.poll() is not None
    assert result['result']['canonical_ledger'][:len(prefix)]==prefix
    assert client.post(retry_path,json=request,headers=key).json()==result
    assert post(client,'/shadow-runs/'+run+'/retry',request).status_code==409
    f['clock'][0]+=timedelta(seconds=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda _:post(client,'/shadow-runs',{'strategy_version':f['strategy']['id'],'trade_date':f['dates'][65]}),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert len({r.json()['id'] for r in replies})==1
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        assert len(rows)==4 and [r['fence'] for r in rows]==[1,1,2,1]
        for row in rows:inputs.verify_existing(c,s,row)
        row=next(r for r in rows if r['id']==run);payload,envelope=inputs.for_run(c,s,row)
        assert inputs.encode(payload)==original and envelope['source_ref']==p['decision_input_ref']
        assert envelope['retry_authorization_sha256']==digest(result['retry_authorization'])
        bindings=c.execute(f'SELECT recipe_sha FROM {packed.BINDINGS} WHERE run_id=? ORDER BY fence',(run,)).fetchall()
        assert len(bindings)==2 and bindings[0][0]==bindings[1][0]
        assert c.execute(f'SELECT ref FROM {packed.COMMITS} WHERE run_id=?',(run,)).fetchone()[0]==result['decision_input_ref']
        runtime.check_history(c,f['account']['id'])
    assert counts(app.state.var_dir)==(5,4)
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][65]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    assert client.get('/api/v1/shadow-runs/'+rows[-1]['id']+'/supervisor').status_code==200
    (tmp_path/'journey.json').write_text(json.dumps({'preview':p,'retry':result,'report':report,'review':review},ensure_ascii=False))


@pytest.mark.parametrize('budget',['bytes','bindings'])
def test_retry_quota_refusal_is_atomic_and_original_preview_survives(managed,monkeypatch,tmp_path,budget):
    client,app,f=managed;run,session=retry.fail_day(managed,monkeypatch,tmp_path);p=retry.preview(client,run)
    with database(app.state.var_dir) as c:
        before=packed.shared_capacity(c)
        original=dict(c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone())
        history=runtime.check_history(c,f['account']['id'])
    with monkeypatch.context() as m:
        if budget=='bytes':m.setattr(packed,'MAX_STORED_BYTES',before['charged_content_bytes'])
        else:m.setattr(packed,'MAX_BINDINGS',before['used_bindings']+before['pending_first_attempts'])
        denied=post(client,'/shadow-runs/'+run+'/retry',retry.body(p))
    expected='SHADOW_INPUT_V2_SHARED_BYTE_BUDGET' if budget=='bytes' else 'SHADOW_INPUT_SHARED_PLAN_BUDGET'
    assert denied.status_code==409 and denied.json()['error']['code']==expected,denied.text
    with database(app.state.var_dir) as c:
        assert packed.shared_capacity(c)==before
        assert dict(c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone())==original
        assert runtime.check_history(c,f['account']['id'])==history
    assert session.state=='FAILURE_CHECKPOINTED' and retry.preview(client,run)==p
    result=post(client,'/shadow-runs/'+run+'/retry',retry.body(p));assert result.status_code==200,result.text
    assert counts(app.state.var_dir)==(2,1)


def test_owner_concurrency_and_real_second_writer_refusal(managed,monkeypatch,tmp_path):
    retry.test_second_writer_is_refused_by_real_kernel_lock(managed,tmp_path)
    retry.test_owner_preview_and_concurrent_once_only(managed,monkeypatch,tmp_path)
    assert counts(managed[1].state.var_dir)==(2,1)


@pytest.mark.parametrize('committed',[False,True])
def test_retry_database_commit_uncertainty(managed,monkeypatch,tmp_path,committed):
    retry.test_sqlite_commit_error_never_becomes_retry_evidence(managed,monkeypatch,tmp_path,'RETRY',committed)
    assert counts(managed[1].state.var_dir)==(2 if committed else 1,0)


@pytest.mark.parametrize('phase',['RETRY_COMMIT','COMMIT'])
def test_retry_lost_supervisor_ack(managed,monkeypatch,tmp_path,phase):
    retry.test_lost_control_reply_never_reauthorizes(managed,monkeypatch,tmp_path,phase)


def test_lost_http_response_reads_only(managed,monkeypatch,tmp_path):
    retry.test_http_response_loss_queries_result_without_rerunning(managed,monkeypatch,tmp_path)
    assert counts(managed[1].state.var_dir)==(2,1)


def test_abrupt_compute_exit_has_no_retry_authority(managed,monkeypatch,tmp_path):
    retry.test_abrupt_worker_exit_is_unknown_and_old_unmanaged_mode_stays_closed(managed,monkeypatch,tmp_path)
    assert counts(managed[1].state.var_dir)==(1,0)


def test_original_supervisor_must_survive_until_commit(managed,monkeypatch,tmp_path):
    retry.test_original_supervisor_death_blocks_retried_commit(managed,monkeypatch,tmp_path,'before_publication')
    assert counts(managed[1].state.var_dir)==(2,0)


def test_second_failed_attempt_cannot_reauthorize(managed,monkeypatch,tmp_path):
    retry.test_failed_retry_cannot_receive_a_second_authorization(managed,monkeypatch,tmp_path)
    assert counts(managed[1].state.var_dir)==(2,0)


def test_storage_replacement_stays_unadopted(managed,monkeypatch,tmp_path):
    retry.test_database_replacement_is_not_adopted(managed,monkeypatch,tmp_path)


@pytest.mark.parametrize('fault',['account_changed','owner_changed','binding_tampered','payload_changed'])
def test_observed_fault_remains_blocked_after_restoration(managed,monkeypatch,tmp_path,fault):
    retry.test_observed_evidence_failure_latches_even_after_restoration(managed,monkeypatch,tmp_path,fault)
    assert counts(managed[1].state.var_dir)==(1,0)


def test_original_parent_binding_must_verify_after_retry(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,old=retry.fail_day(managed,monkeypatch,tmp_path);p=retry.preview(client,run)
    path='/api/v1/shadow-runs/'+run+'/retry';headers={'Idempotency-Key':str(uuid.uuid4())};body=retry.body(p)
    reply=client.post(path,json=body,headers=headers);assert reply.status_code==200,reply.text
    with database(app.state.var_dir) as c:
        trigger=packed.BINDINGS+'_no_update';c.execute('DROP TRIGGER '+trigger)
        c.execute(f'UPDATE {packed.BINDINGS} SET envelope=? WHERE ref=?',(inputs.encode({'contract':inputs.CONTRACT}),p['decision_input_ref']))
        c.execute(packed.DDL[trigger])
    assert client.post(path,json=body,headers=headers).status_code==409
    assert client.get('/api/v1/shadow-runs/'+run).status_code==409
    assert daily(client,f,63).status_code==409
    assert counts(app.state.var_dir)==(2,1)


def test_duplicate_controls_and_concurrent_resume(managed):
    controls.test_duplicate_pause_and_concurrent_resume_preserve_control_chain(managed)


@pytest.mark.parametrize('operation,phase',[('pause','CONTROL_PREPARE'),('resume','COMMIT')])
def test_control_ack_loss_does_not_grant_continuation(managed,monkeypatch,operation,phase):
    controls.test_lost_ack_blocks_continuation_without_repeating_control(managed,monkeypatch,operation,phase)


@pytest.mark.parametrize('committed',[False,True])
def test_control_commit_unknown_keeps_blocked(managed,monkeypatch,committed):
    controls.test_uncertain_database_commit_never_replays_write(managed,monkeypatch,committed,'resume')


@pytest.mark.parametrize('phase',['gap_after_result','advance_after_result'])
def test_pause_during_actual_compute_refuses_publication(managed,monkeypatch,phase):
    controls.test_new_pause_during_compute_prevents_publication(managed,monkeypatch,phase)
    assert counts(managed[1].state.var_dir)==(2,1)


def test_gap_failure_never_gets_advance_retry(managed,monkeypatch,tmp_path):
    client,app,f=managed
    assert daily(client,f,62).status_code==200
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'明确合成缺日核对'})
    with retry.failing_worker(monkeypatch,tmp_path):
        worker=tmp_path/'failed-worker.py'
        worker.write_text(worker.read_text().replace('shadow_engine.advance_shadow=fail','shadow_engine.recover_missing_session=fail'))
        reply=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][63],'reason':'合成故障'})
    assert reply.status_code==409 and reply.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:row=c.execute("SELECT * FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()
    session=shadow_sessions.get(app.state.var_dir,row['id'])
    assert session.state=='UNKNOWN' and 'retry_contract' not in session.binding
    assert not client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()['recovery_allowed']
    assert counts(app.state.var_dir)==(2,1)


@pytest.mark.parametrize('completed',[False,True])
def test_separate_process_restart_cannot_recreate_supervision(managed,monkeypatch,tmp_path,completed):
    client,app,f=managed
    if completed:
        response=daily(client,f,62);assert response.status_code==200,response.text
        run=response.json()['id']
    else:run,_=retry.fail_day(managed,monkeypatch,tmp_path)
    client.__exit__(None,None,None);managed.owner.close()
    code='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api.core import database
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  row=c.get('/api/v1/shadow-runs/'+sys.argv[3]);assert row.status_code==200,row.text
  assert row.json()['status']==('COMPLETED' if sys.argv[6]=='True' else 'RUNNING')
  p=c.get('/api/v1/shadow-runs/'+sys.argv[3]+'/recovery-preview')
  assert p.status_code==200 and not p.json()['recovery_allowed'],p.text
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[4],'trade_date':sys.argv[5]},headers={'Idempotency-Key':'new-process-refusal'})
  assert r.status_code==409,r.text
  with database(Path(sys.argv[2])) as db:
   assert db.execute('SELECT count(*) FROM shadow_input_bindings_v2').fetchone()[0]==1
   assert db.execute('SELECT count(*) FROM shadow_input_commits_v2').fetchone()[0]==int(sys.argv[6]=='True')
  print('RESTART_READABLE_NO_CONTINUATION')
'''
    result=subprocess.run([sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),run,f['strategy']['id'],f['dates'][63],str(completed)],capture_output=True,text=True,timeout=20)
    assert result.returncode==0 and 'RESTART_READABLE_NO_CONTINUATION' in result.stdout,result.stdout+result.stderr


@pytest.mark.parametrize('scenario',['success','expired','lost'])
def test_existing_chinese_component_with_actual_v2_api(managed,monkeypatch,tmp_path,scenario):
    from tests.test_shadow_retry_ui import test_actual_api_ui_retry_journey
    test_actual_api_ui_retry_journey(managed,monkeypatch,tmp_path,scenario)
