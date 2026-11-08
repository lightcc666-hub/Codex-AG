"""Actual Linux synthetic supervisors, fixed workers, API and atomic ledger."""
from concurrent.futures import ThreadPoolExecutor
import copy
import importlib.util
import json
from pathlib import Path
import sys
import subprocess
import uuid

import pytest
from fastapi import HTTPException
from apps.api import shadow_unique_inputs as unique,shadow_inputs as inputs,shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime,shadow_sessions as sessions,shadow_compute as compute
from apps.api.core import database,digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_unique_inputs import counts,canonical
from tests import test_shadow_explicit_retry as retry,test_shadow_frozen_controls as controls
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok,post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux managed synthetic unique SESSION')


@pytest.fixture
def managed(base):
    client,app,f=base;f['config'].update(input_capture=unique.CONTRACT,compute_mode='SESSION_SYNTHETIC',compute_transport='JSON_V1',input_lineage='OFF')
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return base


def test_actual_pause_gap_once_retry_retried_parent_and_reports(managed,monkeypatch,tmp_path):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    prefix=first.json()['result']['canonical_ledger'];account='/shadow-accounts/'+f['account']['id']
    assert ok(client,account+'/pause',{'reason':'核对自制合成账本'})['supervisor_control']['status']=='CHECKPOINTED'
    before=controls.state(managed)
    assert daily(client,f,63).json()['error']['code']=='SHADOW_SESSION_PAUSED'
    assert controls.state(managed)==before and counts(app)==(1,1)
    gap_path='/api/v1/shadow-strategies/'+f['strategy']['id']+'/recover'
    body={'through_date':f['dates'][63],'reason':'合成缺日核对，不补造历史成交'};key={'Idempotency-Key':str(uuid.uuid4())}
    gap=client.post(gap_path,json=body,headers=key);assert gap.status_code==200,gap.text
    assert gap.json()['account_remains_paused'] and gap.json()['items'][0]['status']=='RECONCILED_MISSING'
    assert gap.json()['items'][0]['result']['canonical_fills']==first.json()['result']['canonical_fills']
    assert client.post(gap_path,json=body,headers=key).json()==gap.json()
    assert ok(client,account+'/resume',{'reason':'继续合成验证'})['supervisor_control']['status']=='CHECKPOINTED'
    run,old=retry.fail_day(managed,monkeypatch,tmp_path,64);preview=retry.preview(client,run)
    assert preview['input_capture']==unique.CONTRACT
    original=canonical(old.input_payload);path='/api/v1/shadow-runs/'+run+'/retry';request=retry.body(preview);key={'Idempotency-Key':str(uuid.uuid4())}
    result=client.post(path,json=request,headers=key);assert result.status_code==200,result.text
    assert result.json()['status']=='COMPLETED' and result.json()['fence']==2
    assert canonical(sessions.get(app.state.var_dir,run).input_payload)==original
    assert old.state=='CLOSED' and old.child.poll() is not None
    assert result.json()['result']['canonical_ledger'][:len(prefix)]==prefix
    assert client.post(path,json=request,headers=key).json()==result.json()
    assert post(client,'/shadow-runs/'+run+'/retry',request).status_code==409
    with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(lambda _:daily(client,f,65),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert replies[0].json()==replies[1].json() and counts(app)==(5,4)
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        for row in rows:inputs.verify_existing(c,s,row)
        retried=rows[2];payload,env=inputs.for_run(c,s,retried)
        assert canonical(payload)==original and env['source_ref']==preview['decision_input_ref']
        assert env['retry_authorization_sha256']==digest(result.json()['retry_authorization'])
        assert c.execute(f'SELECT count(DISTINCT doc_sha) FROM {unique.BINDINGS} WHERE run_id=?',(run,)).fetchone()[0]==1
        head,he=inputs.for_run(c,s,rows[3]);assert he['parent_chain']['parent']['input_ref']==result.json()['decision_input_ref']
        assert he['parent_chain']['parent']['fence']==2
        quota=packed.shared_capacity(c);assert quota['unique_v1']['retry_binding_bytes']>0
        assert quota['unique_v1']['reserved_receipt_bytes']==sum(r[0] for r in c.execute(f'SELECT receipt_bytes FROM {unique.BINDINGS}'))
        assert quota['unique_v1']['committed_runs']==4;runtime.check_history(c,f['account']['id'])
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][65]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']});assert review['content']['effective_real_observation_days']==0
    assert client.get('/api/v1/shadow-runs/'+rows[-1]['id']+'/supervisor').status_code==200
    (tmp_path/'journey.json').write_text(json.dumps({'quota':quota,'bindings':5,'commits':4,'retry_fence':2,'real_days':0,'paused_gap':True,'retried_parent_verified':True},indent=2))


@pytest.mark.parametrize('budget',['bytes','bindings'])
def test_retry_quota_rolls_back_whole_authorization(managed,monkeypatch,tmp_path,budget):
    client,app,f=managed;run,session=retry.fail_day(managed,monkeypatch,tmp_path);p=retry.preview(client,run)
    with database(app.state.var_dir) as c:
        before=packed.shared_capacity(c);row=dict(c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone());history=runtime.check_history(c,f['account']['id'])
    with monkeypatch.context() as m:
        m.setattr(unique,'MAX_STORED_BYTES' if budget=='bytes' else 'MAX_BINDINGS',before['charged_content_bytes'] if budget=='bytes' else before['used_bindings']+before['pending_first_attempts'])
        denied=post(client,'/shadow-runs/'+run+'/retry',retry.body(p));assert denied.status_code==409,denied.text
    with database(app.state.var_dir) as c:
        assert packed.shared_capacity(c)==before and dict(c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone())==row
        assert runtime.check_history(c,f['account']['id'])==history
        assert c.execute(f'SELECT count(*) FROM {unique.RETRIES}').fetchone()[0]==0
    assert session.state=='FAILURE_CHECKPOINTED' and retry.preview(client,run)==p
    assert post(client,'/shadow-runs/'+run+'/retry',retry.body(p)).status_code==200


def test_owner_concurrency_and_second_writer_refused(managed,monkeypatch,tmp_path):
    retry.test_second_writer_is_refused_by_real_kernel_lock(managed,tmp_path)
    retry.test_owner_preview_and_concurrent_once_only(managed,monkeypatch,tmp_path)
    assert counts(managed[1])==(2,1)


@pytest.mark.parametrize('committed',[False,True])
def test_retry_commit_uncertainty_never_reauthorizes(managed,monkeypatch,tmp_path,committed):
    retry.test_sqlite_commit_error_never_becomes_retry_evidence(managed,monkeypatch,tmp_path,'RETRY',committed)
    assert counts(managed[1])==(2 if committed else 1,0)


@pytest.mark.parametrize('phase',['RETRY_COMMIT','COMMIT'])
def test_lost_ack_keeps_unknown(managed,monkeypatch,tmp_path,phase):
    retry.test_lost_control_reply_never_reauthorizes(managed,monkeypatch,tmp_path,phase)


def test_response_loss_returns_committed_result(managed,monkeypatch,tmp_path):
    retry.test_http_response_loss_queries_result_without_rerunning(managed,monkeypatch,tmp_path)
    assert counts(managed[1])==(2,1)


def test_worker_abrupt_exit_never_grants_retry(managed,monkeypatch,tmp_path):
    retry.test_abrupt_worker_exit_is_unknown_and_old_unmanaged_mode_stays_closed(managed,monkeypatch,tmp_path)


def test_supervisor_must_survive_commit(managed,monkeypatch,tmp_path):
    retry.test_original_supervisor_death_blocks_retried_commit(managed,monkeypatch,tmp_path,'before_publication')
    assert counts(managed[1])==(2,0)


def test_second_failure_cannot_get_another_retry(managed,monkeypatch,tmp_path):
    retry.test_failed_retry_cannot_receive_a_second_authorization(managed,monkeypatch,tmp_path)
    assert counts(managed[1])==(2,0)


def test_large_original_view_retry_and_next_parent(managed,monkeypatch,tmp_path):
    client,app,unused=managed
    path=Path(__file__).resolve().parents[1]/'docs/continuation/packed-input-scale-20261108/measure_scale.py'
    spec=importlib.util.spec_from_file_location('unique_session_scale',path);scale=importlib.util.module_from_spec(spec);spec.loader.exec_module(scale)
    from tests import test_walkforward_portfolio_research as prep
    from tests.test_shadow_runtime import prepare_shadow
    from apps.api import shadow_engine
    original=prep.demo_payload
    with monkeypatch.context() as m:
        m.setattr(prep,'demo_payload',lambda:scale.generated(original,3,500,True));f=prepare_shadow(client,app,m)
    monkeypatch.setattr(runtime,'clock',lambda:f['clock'][0])
    with database(app.state.var_dir) as c:policy=copy.deepcopy(runtime.strategy(c,f['strategy']['id'])['content']['policy'])
    policy.update(id='unique-session-top-one',top_n=1,max_weight='1',cash_buffer='0.1');policy=ok(client,'/portfolio-policies',policy)
    f['config'].update(policy_id=policy['id'],input_capture=unique.CONTRACT,compute_mode='SESSION_SYNTHETIC',
        daily_schedule={**f['config']['daily_schedule'],'start_date':f['dates'][500],'end_date':f['dates'][502],'max_sessions':3})
    f['strategy']=ok(client,'/shadow-strategies',f['config']);ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    scene=(client,app,f);saved={};measurements=[];original_freeze=inputs.freeze;execute=compute.execute
    def capture(c,s,row,fence,data,payload,**kw):
        saved[payload['session_date']]=canonical(payload)
        return original_freeze(c,s,row,fence,data,payload,**kw)
    def checked(operation,payload,binding,started,**kw):
        assert canonical(payload)==saved[payload['session_date']]
        result,evidence=execute(operation,payload,binding,started,**kw)
        golden=shadow_engine.advance_shadow(**json.loads(saved[payload['session_date']]))
        assert canonical(result)==canonical(golden)
        measurements.append({'date':payload['session_date'],'full_original_view_bytes':len(canonical(payload)),
            'arguments_exact':True,'full_result_equal':True,'full_result_bytes':len(inputs.encode(result)),
            'supervised':evidence['process_scope']['local_descendants_empty']})
        return result,evidence
    with monkeypatch.context() as m:
        m.setattr(inputs,'freeze',capture);m.setattr(compute,'execute',checked)
        first=daily(client,f,500);assert first.status_code==200,first.text
        run,failed=retry.fail_day(scene,monkeypatch,tmp_path,501);p=retry.preview(client,run)
        assert len(canonical(failed.input_payload))>inputs.MAX_BYTES
        result=post(client,'/shadow-runs/'+run+'/retry',retry.body(p))
        (tmp_path/'retry-response.json').write_text(json.dumps(result.json(),indent=2))
        assert result.status_code==200,result.text
        assert result.json()['fence']==2 and result.json()['status']=='COMPLETED'
        assert daily(client,f,502).status_code==200
    assert len(measurements)==3 and measurements[1]['full_original_view_bytes']>inputs.MAX_BYTES
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);runtime.check_history(c,s['account_id'])
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date DESC LIMIT 1',(s['id'],)).fetchone()
        _,env=inputs.for_run(c,s,row);assert env['parent_chain']['parent']['fence']==2
        assert env['parent_chain']['parent']['input_ref']==result.json()['decision_input_ref']
        quota=packed.shared_capacity(c)
        documents=[r[0] for r in c.execute(f'SELECT length(content) FROM {unique.DOCS}')]
        assert all(n<=inputs.MAX_BYTES for n in documents)
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][502]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    (tmp_path/'large-session.json').write_text(json.dumps({'sessions':measurements,'document_bytes':documents,'quota':quota,'real_forward_days':0},indent=2))


@pytest.mark.parametrize('completed',[False,True])
def test_new_process_cannot_recreate_session_authority(managed,monkeypatch,tmp_path,completed):
    client,app,f=managed
    if completed:
        reply=daily(client,f,62);assert reply.status_code==200,reply.text;run=reply.json()['id']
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
  r=c.get('/api/v1/shadow-runs/'+sys.argv[3]);assert r.status_code==200,r.text
  assert r.json()['status']==('COMPLETED' if sys.argv[6]=='True' else 'RUNNING')
  p=c.get('/api/v1/shadow-runs/'+sys.argv[3]+'/recovery-preview');assert not p.json()['recovery_allowed'],p.text
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[4],'trade_date':sys.argv[5]},headers={'Idempotency-Key':'unique-session-restart'})
  assert r.status_code==409,r.text
  with database(Path(sys.argv[2])) as db:
   assert db.execute('SELECT count(*) FROM shadow_unique_bindings_v1').fetchone()[0]==1
   assert db.execute('SELECT count(*) FROM shadow_unique_commits_v1').fetchone()[0]==int(sys.argv[6]=='True')
  print('READABLE_WITHOUT_SESSION_AUTHORITY')
'''
    r=subprocess.run([sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),run,f['strategy']['id'],f['dates'][63],str(completed)],capture_output=True,text=True,timeout=30)
    (tmp_path/'restart.log').write_text(r.stdout+r.stderr);assert r.returncode==0,r.stdout+r.stderr


def test_storage_replacement_does_not_adopt(managed,monkeypatch,tmp_path):
    retry.test_database_replacement_is_not_adopted(managed,monkeypatch,tmp_path)


@pytest.mark.parametrize('fault',['account_changed','owner_changed','binding_tampered','payload_changed'])
def test_evidence_failure_stays_blocked_after_restoration(managed,monkeypatch,tmp_path,fault):
    retry.test_observed_evidence_failure_latches_even_after_restoration(managed,monkeypatch,tmp_path,fault)


def test_old_fence_response_cannot_publish(managed,monkeypatch,tmp_path):
    retry.test_old_fence_response_cannot_publish_retry(managed,monkeypatch,tmp_path)


@pytest.mark.parametrize('phase',['after_result','gap_after_result'])
def test_pause_during_compute_keeps_blocked(managed,monkeypatch,phase):
    controls.test_new_pause_during_compute_prevents_publication(managed,monkeypatch,phase)


@pytest.mark.parametrize('operation,phase',[('pause','CONTROL_PREPARE'),('resume','COMMIT')])
def test_control_ack_loss_does_not_authorize_continuation(managed,monkeypatch,operation,phase):
    controls.test_lost_ack_blocks_continuation_without_repeating_control(managed,monkeypatch,operation,phase)


def test_gap_failure_gets_no_advance_retry(managed,monkeypatch,tmp_path):
    client,app,f=managed;assert daily(client,f,62).status_code==200
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'合成缺日核对'})
    with retry.failing_worker(monkeypatch,tmp_path):
        worker=tmp_path/'failed-worker.py';worker.write_text(worker.read_text().replace('shadow_engine.advance_shadow=fail','shadow_engine.recover_missing_session=fail'))
        r=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][63],'reason':'合成故障'})
    assert r.status_code==409 and r.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:row=c.execute("SELECT * FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()
    assert sessions.get(app.state.var_dir,row['id']).state=='UNKNOWN'
    assert not client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()['recovery_allowed']
    assert counts(app)==(2,1)


@pytest.mark.parametrize('fault',['original_document','authorization_bytes','source_record_rehashed'])
def test_persistent_retry_evidence_cannot_fall_back(managed,monkeypatch,tmp_path,fault):
    client,app,f=managed;run,old=retry.fail_day(managed,monkeypatch,tmp_path);p=retry.preview(client,run)
    path='/api/v1/shadow-runs/'+run+'/retry';body=retry.body(p);headers={'Idempotency-Key':str(uuid.uuid4())}
    response=client.post(path,json=body,headers=headers);assert response.status_code==200,response.text
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]})
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);row=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
        data=json.loads(row['content']);ref=data['decision_input_ref'];scope=inputs.scope(s,row,row['fence'])
        for field in ('account_id','strategy_id','run_id','fence','operation'):
            wrong={**scope,field:3 if field=='fence' else 'foreign'}
            with pytest.raises(HTTPException):unique.read(c,ref,wrong)
        if fault=='original_document':
            doc=c.execute(f'SELECT doc_sha FROM {unique.BINDINGS} WHERE ref=?',(p['decision_input_ref'],)).fetchone()[0]
            trigger=unique.DOCS+'_no_update';c.execute('DROP TRIGGER '+trigger)
            c.execute(f'UPDATE {unique.DOCS} SET content=? WHERE account=? AND sha=?',(b'{}',s['account_id'],doc));c.execute(unique.DDL[trigger])
        elif fault=='authorization_bytes':
            trigger=unique.RETRIES+'_no_update';c.execute('DROP TRIGGER '+trigger)
            c.execute(f'UPDATE {unique.RETRIES} SET content=? WHERE ref=?',(b'{}',ref));c.execute(unique.RETRY_DDL[trigger])
        else:
            # Only this new synthetic fixture: keep all local document/ref/
            # receipt hashes coherent, but bind a false original failure record.
            obj=json.loads(c.execute(f'SELECT content FROM {unique.RETRIES} WHERE ref=?',(ref,)).fetchone()[0])
            obj['source_record_sha256']='0'*64;raw=inputs.encode(obj);new=unique.RETRY_PREFIX+digest(raw)
            c.execute('PRAGMA defer_foreign_keys=ON')
            for table in (unique.BINDINGS,unique.COMMITS,unique.RETRIES):c.execute('DROP TRIGGER '+table+'_no_update')
            c.execute(f'UPDATE {unique.BINDINGS} SET ref=? WHERE ref=?',(new,ref))
            c.execute(f'UPDATE {unique.RETRIES} SET ref=?,content=? WHERE ref=?',(new,raw,ref))
            c.execute(f'UPDATE {unique.COMMITS} SET ref=?,content=? WHERE run_id=?',(new,unique.receipt(run,new,digest(data['result'])),run))
            for table in (unique.BINDINGS,unique.COMMITS,unique.RETRIES):c.execute(({**unique.DDL,**unique.RETRY_DDL})[table+'_no_update'])
            data['decision_input_ref']=new;c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),run))
            unique.read(c,new,scope)  # Local hashes alone are insufficient.
            with pytest.raises(HTTPException) as failure:inputs.for_run(c,s,row)
            assert failure.value.detail['code']=='SHADOW_INPUT_UNIQUE_RETRY_SOURCE_RECORD'
    assert client.get('/api/v1/shadow-runs/'+run).status_code==409
    assert client.get('/api/v1/shadow-reports/'+report['id']).status_code==409
    assert client.post(path,json=body,headers=headers).status_code==409
    assert daily(client,f,63).status_code==409 and counts(app)==(2,1)
