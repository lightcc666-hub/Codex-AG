"""Standalone compressed inputs through actual authenticated synthetic APIs."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs,shadow_packed_inputs as packed,shadow_runtime as runtime,shadow_engine
from apps.api.core import database,digest
from apps.api.main import create_app
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_shadow_receipt_cutoff import advance
from tests.test_portfolio_research import ok,post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux synthetic V2 only, not native Windows acceptance')


def opt(client,f,contract=packed.CONTRACT):
    f['config']={**f['config'],'input_capture':contract}
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


def setup(client,app,patch):return opt(client,prepare_shadow(client,app,patch))


def counts(var):
    with database(var) as c:return tuple(c.execute(f'SELECT count(*) FROM {name}').fetchone()[0] for name in (packed.BINDINGS,packed.COMMITS))


def test_authenticated_scope_default_off_and_no_downgrade(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);body={**f['config'],'input_capture':packed.CONTRACT}
    for role in ('viewer','researcher','library_worker','evaluator'):
        assert post(client,'/shadow-strategies',body,app,role).status_code==403
    for extra in ({'compute_mode':'SUBPROCESS_SYNTHETIC'},
                  {'packed_archive_check':'DUAL_WRITE_V1'},{'input_capture':'FROZEN_PACKED_V3'}):
        assert post(client,'/shadow-strategies',{**body,**extra}).status_code==422
    with database(app.state.var_dir) as c:assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(packed.BINDINGS,)).fetchone()
    response=post(client,'/shadow-strategies',{**body,'compute_mode':'SESSION_SYNTHETIC'})
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    with monkeypatch.context() as patch:
        from types import SimpleNamespace
        patch.setattr(packed,'sys',SimpleNamespace(platform='win32'))
        assert post(client,'/shadow-strategies',body).status_code==409
    f=opt(client,f);assert daily(client,f,62).status_code==200
    for contract in ('NONE','FROZEN_V1',packed.CONTRACT):
        assert post(client,'/shadow-strategies',{**body,'input_capture':contract}).json()['error']['code']=='SHADOW_INPUT_V2_NEW_ACCOUNT_REQUIRED'
    with database(app.state.var_dir) as c:assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(inputs.BINDINGS,)).fetchone()


def test_actual_exact_input_concurrency_gap_reports_export(client,app,monkeypatch):
    f=setup(client,app,monkeypatch);expected=[];consumed=[];freeze=inputs.freeze;engine=shadow_engine.advance_shadow
    def saved(c,s,row,fence,data,payload,**kw):
        expected.append(inputs.encode(payload));ref=freeze(c,s,row,fence,data,payload,**kw)
        payload['new_rows'][0]['close']='9999.00';return ref
    def compute(**kw):consumed.append(inputs.encode(kw));return engine(**kw)
    with monkeypatch.context() as patch:
        patch.setattr(inputs,'freeze',saved);patch.setattr(shadow_engine,'advance_shadow',compute)
        assert daily(client,f,62).status_code==200
        f['clock'][0]+=timedelta(seconds=1)
        with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:advance(client,f,63),range(2)))
    assert all(r.status_code==200 for r in responses) and responses[0].json()==responses[1].json()
    assert expected==consumed and len(expected)==2 and counts(app.state.var_dir)==(2,2)
    with database(app.state.var_dir) as c:
        s=runtime.strategy(c,f['strategy']['id']);rows=c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        before=packed.shared_capacity(c)
        for row,raw in zip(rows,expected):
            payload,envelope=inputs.for_run(c,s,row);assert inputs.encode(payload)==raw
            ref=json.loads(row['content'])['decision_input_ref'];assert ref.startswith(packed.PREFIX)
            assert packed.store(c,envelope,raw)==ref # same binding is not charged twice
            for key in ('account_id','strategy_id','run_id','fence','operation'):
                scope=inputs.scope(s,row,row['fence']);scope[key]=0 if key=='fence' else 'wrong'
                with pytest.raises(HTTPException):packed.read(c,ref,scope)
            with pytest.raises(HTTPException):inputs.read(c,ref,inputs.scope(s,row,row['fence']))
        assert packed.shared_capacity(c)==before
        assert before['v1']['used_bindings']==0 and before['packed_v2']['stored_receipt_bytes']==before['packed_v2']['reserved_receipt_bytes']
        assert before['packed_v2']['stored_content_bytes']<sum(map(len,expected))
    result=daily(client,f,65);assert result.status_code==200,result.text
    assert counts(app.state.var_dir)==(4,4)
    quota=client.get('/api/v1/shadow-input-capacity');assert quota.status_code==200
    if os.environ.get('FROZEN_CAPACITY_FIXTURE'):
        with Path(os.environ['FROZEN_CAPACITY_FIXTURE']).open('x') as handle:json.dump(quota.json(),handle)
    with database(app.state.var_dir) as c:
        assert all(r[0]==r[1] for r in c.execute(f'SELECT b.receipt_bytes,length(m.content) FROM {packed.BINDINGS} b JOIN {packed.COMMITS} m ON m.ref=b.ref'))
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    missing=next(x for x in runs if x['trade_date']==f['dates'][64]);assert missing['status']=='RECONCILED_MISSING' and missing['actual_decision_at'] is None
    for path,body in [('/shadow-reports',{'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][65]}),('/shadow-reviews',{'strategy_version':s['id']})]:
        key={'Idempotency-Key':str(uuid.uuid4())};report=client.post('/api/v1'+path,json=body,headers=key)
        assert report.status_code==201 and report.json()['content']['frozen_input_contract']==packed.CONTRACT
        assert client.post('/api/v1'+path,json=body,headers=key).json()==report.json()
        assert client.get('/api/v1'+path+'/'+report.json()['id']).json()==report.json()
        with monkeypatch.context() as patch:
            patch.setattr(packed,'verify_commit',lambda *a:packed.fail('COMMIT_MISSING'))
            assert client.get('/api/v1'+path+'/'+report.json()['id']).status_code==409
            assert client.post('/api/v1'+path,json=body,headers=key).status_code==409
    from apps.api.paper_recovery_bundle import export_bundle,replay_bundle
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'self-authored synthetic numerical export'})
    bundle=export_bundle(app.state.var_dir,s['id']);replayed=replay_bundle(bundle,expected_sha256=bundle['bundle_sha256'])
    assert replayed['status']=='EXACT' and replayed['database_restored'] is False and replayed['effective_real_observation_days']==0
    assert 'NO_DATABASE_RESTORE_OR_PERMISSION_RESTORE' in bundle['bundle']['limitations']


@pytest.mark.parametrize('phase',['reservation','publication','byte_budget','response_loss'])
def test_atomic_failure_and_retry_or_response_loss(client,app,monkeypatch,phase):
    f=setup(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:before=runtime.strategy(c,f['strategy']['id'])['state']
    with monkeypatch.context() as patch:
        if phase in ('reservation','publication'):
            name='store' if phase=='reservation' else 'link';original=getattr(packed,name)
            def bad(*a):original(*a);raise OSError('self-authored synthetic transaction failure')
            patch.setattr(packed,name,bad)
        elif phase=='byte_budget':patch.setattr(packed,'MAX_STORED_BYTES',1)
        else:patch.setattr(runtime,'checkpoint_session',lambda *a:(_ for _ in ()).throw(OSError('lost HTTP response')))
        reply=daily(client,f,63);assert reply.status_code in (409,500),reply.text
    expected=(2,2) if phase=='response_loss' else ((2,1) if phase=='publication' else (1,1))
    assert counts(app.state.var_dir)==expected
    with database(app.state.var_dir) as c:
        if phase!='response_loss':assert runtime.strategy(c,f['strategy']['id'])['state']==before
    done=daily(client,f,63);assert done.status_code==200,done.text
    assert done.json()['fence']==(2 if phase=='publication' else 1)
    assert counts(app.state.var_dir)==((3,2) if phase=='publication' else (2,2))


def test_both_versions_share_plans_and_last_byte_under_concurrency(client,app,monkeypatch):
    f=setup(client,app,monkeypatch)
    a=ok(client,'/shadow-accounts',{'name':'separate synthetic V1','mode':'BACKFILL','initial_cash':'100000'})
    other={**f['config'],'input_capture':'FROZEN_V1','account_id':a['id']}
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_BINDINGS',11)
        assert post(client,'/shadow-strategies',other).json()['error']['code']=='SHADOW_INPUT_SHARED_PLAN_BUDGET'
    s=ok(client,'/shadow-strategies',other);ok(client,'/shadow-observations',{'strategy_version':s['id'],'snapshot_id':f['data']['id']})
    v2s=f['strategy']['id'];v1s=s['id'];candidate={};original=inputs.freeze
    def measure(c,s,row,fence,data,payload,**kw):
        ref=original(c,s,row,fence,data,payload,**kw)
        candidate[s['id']]=packed.shared_capacity(c)['charged_content_bytes'];raise OSError('only measure rollback, not a published trial')
    with monkeypatch.context() as patch:
        patch.setattr(inputs,'freeze',measure)
        for sid in (v1s,v2s):assert post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][62]}).status_code==500
    assert len(candidate)==2 and counts(app.state.var_dir)==(0,0)
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_STORED_BYTES',max(candidate.values()))
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda sid:post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][62]}),(v1s,v2s)))
    assert sorted(r.status_code for r in replies)==[200,409],[r.text for r in replies]
    with database(app.state.var_dir) as c:
        quota=packed.shared_capacity(c);assert quota['used_bindings']==1 and quota['pending_first_attempts']==11
    # The winning version cannot consume the other's reserved first attempts.
    winner=next(sid for sid,r in zip((v1s,v2s),replies) if r.status_code==200)
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_BINDINGS',12)
        # Existing first-day duplicate consumes no extra binding.
        assert post(client,'/shadow-runs',{'strategy_version':winner,'trade_date':f['dates'][62]}).status_code==200


@pytest.mark.parametrize('fault',['wrong_codec','missing','cross_version'])
def test_missing_or_changed_bytes_never_fall_back(client,app,monkeypatch,fault):
    f=setup(client,app,monkeypatch)
    with monkeypatch.context() as patch:
        if fault=='missing':patch.setattr(packed,'store',lambda *a:'sdp2_'+'0'*64)
        elif fault=='cross_version':patch.setattr(packed,'store',lambda *a:'sdi_'+'0'*64)
        else:
            original=packed.codec.prepare
            def corrupt(*args,**kw):
                recipe,parts=original(*args,**kw);key=next(iter(parts));meta,data=parts[key];m=json.loads(meta);m['codec']='unknown';parts[key]=(inputs.encode(m),data);return recipe,parts
            patch.setattr(packed.codec,'prepare',corrupt)
        patch.setattr(shadow_engine,'advance_shadow',lambda **kw:pytest.fail('missing evidence cannot compute'))
        reply=daily(client,f,62);assert reply.status_code==409,reply.text
    assert counts(app.state.var_dir)==(0,0)


def test_shared_last_plan_race_and_unused_version_replacement(client,app,monkeypatch):
    f=setup(client,app,monkeypatch)
    # Replacement before any day releases the previous first-attempt plan atomically.
    original=packed.shared_capacity
    with database(app.state.var_dir) as c:assert original(c)['pending_first_attempts']==6
    f=opt(client,f,inputs.CONTRACT)
    with database(app.state.var_dir) as c:
        q=original(c);assert q['pending_first_attempts']==6 and q['packed_v2']['pending_first_attempts']==0
    accounts=[ok(client,'/shadow-accounts',{'name':'synthetic plan race','mode':'BACKFILL','initial_cash':'100000'}) for _ in range(2)]
    short={**f['config'],'daily_schedule':{**f['config']['daily_schedule'],'end_date':f['dates'][62]}}
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_BINDINGS',7)
        with ThreadPoolExecutor(max_workers=2) as pool:
            replies=list(pool.map(lambda entry:post(client,'/shadow-strategies',{**short,'account_id':entry[0]['id'],'input_capture':entry[1]}),zip(accounts,[inputs.CONTRACT,packed.CONTRACT])))
        assert sorted(r.status_code for r in replies)==[201,409],[r.text for r in replies]
        with database(app.state.var_dir) as c:assert original(c)['pending_first_attempts']==7


def test_two_versions_retry_race_for_last_binding(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    f['config']['daily_schedule']['end_date']=f['dates'][62]
    f=opt(client,f)
    account=ok(client,'/shadow-accounts',{'name':'synthetic V1 retry peer','mode':'BACKFILL','initial_cash':'100000'})
    old=ok(client,'/shadow-strategies',{**f['config'],'account_id':account['id'],'input_capture':inputs.CONTRACT})
    ok(client,'/shadow-observations',{'strategy_version':old['id'],'snapshot_id':f['data']['id']})
    identifiers=(f['strategy']['id'],old['id'])
    def call(sid):return post(client,'/shadow-runs',{'strategy_version':sid,'trade_date':f['dates'][62]})
    with monkeypatch.context() as patch:
        patch.setattr(shadow_engine,'advance_shadow',lambda **kw:(_ for _ in ()).throw(OSError('known synthetic computation failure')))
        assert all(call(sid).status_code==500 for sid in identifiers)
    with database(app.state.var_dir) as c:
        before=packed.shared_capacity(c);assert before['used_bindings']==2 and before['pending_first_attempts']==0
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_BINDINGS',3)
        with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(call,identifiers))
        assert sorted(r.status_code for r in replies)==[200,409],[r.text for r in replies]
        assert next(r.json() for r in replies if r.status_code==200)['fence']==2
        with database(app.state.var_dir) as c:
            assert packed.shared_capacity(c)['used_bindings']==3
            assert sorted(r[0] for r in c.execute('SELECT status FROM shadow_daily_runs'))==['COMPLETED','FAILED']


def test_completed_corrupt_archive_blocks_api_cache_reports_and_next_day(client,app,monkeypatch):
    f=setup(client,app,monkeypatch);body={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][62]};key={'Idempotency-Key':str(uuid.uuid4())}
    done=client.post('/api/v1/shadow-runs',json=body,headers=key);assert done.status_code==200,done.text
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]})
    with database(app.state.var_dir) as c:
        row=c.execute(f'SELECT account,sha,packed FROM {packed.CHUNKS} LIMIT 1').fetchone();damaged=bytes([row['packed'][0]^1])+row['packed'][1:]
        # Deliberate incoherent corruption only in this new synthetic DB; restore the exact trigger.
        trigger=packed.CHUNKS+'_no_update';c.execute('DROP TRIGGER '+trigger)
        c.execute(f'UPDATE {packed.CHUNKS} SET packed=? WHERE account=? AND sha=?',(damaged,row['account'],row['sha']))
        c.execute(packed.DDL[trigger])
    for path in ('/daily-runs/'+done.json()['id'],'/daily-runs','/shadow-reports/'+report['id'],'/shadow-accounts/'+f['account']['id']+'/health'):
        assert client.get('/api/v1'+path).status_code==409
    assert client.post('/api/v1/shadow-runs',json=body,headers=key).status_code==409
    assert daily(client,f,63).status_code==409 and counts(app.state.var_dir)==(1,1)


def test_real_credit_and_nonbackfill_remain_blocked(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch,mode='SYNTHETIC_SHADOW')
    assert post(client,'/shadow-strategies',{**f['config'],'input_capture':packed.CONTRACT}).json()['error']['code']=='SHADOW_INPUT_V2_SYNTHETIC_MODE_REQUIRED'
    f=setup(client,app,monkeypatch);engine=shadow_engine.advance_shadow
    def false_credit(**payload):
        result=engine(**payload);result['effective_forward_days']=60;return result
    with monkeypatch.context() as patch:
        patch.setattr(shadow_engine,'advance_shadow',false_credit)
        reply=daily(client,f,62);assert reply.json()['error']['code']=='SHADOW_REAL_CREDIT_FORBIDDEN'
    assert counts(app.state.var_dir)==(1,0)


def test_partial_v2_schema_does_not_rewrite_v1_history_or_allow_unknown_budget(client,app,monkeypatch):
    f=opt(client,prepare_shadow(client,app,monkeypatch),inputs.CONTRACT);done=daily(client,f,62);assert done.status_code==200
    with database(app.state.var_dir) as c:c.execute(f'CREATE TABLE {packed.CHUNKS}(unrelated TEXT)')
    assert client.get('/api/v1/daily-runs/'+done.json()['id']).status_code==200
    assert client.get('/api/v1/shadow-input-capacity').json()['error']['code']=='SHADOW_INPUT_V2_SCHEMA'
    assert daily(client,f,63).json()['error']['code']=='SHADOW_INPUT_V2_SCHEMA'
    with database(app.state.var_dir) as c:
        assert c.execute(f'SELECT count(*) FROM {inputs.BINDINGS}').fetchone()[0]==1
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(packed.BINDINGS,)).fetchone()


def test_dataset_withdrawal_during_actual_backfill_compute_blocks_publication(client,app,monkeypatch):
    from threading import Event
    from apps.api.data import get_dataset_manifest
    f=setup(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:prior=runtime.strategy(c,f['strategy']['id'])['state']
    f['clock'][0]+=timedelta(seconds=1);entered,release=Event(),Event();engine=shadow_engine.advance_shadow
    def delayed(**payload):
        entered.set();assert release.wait(30);return engine(**payload)
    monkeypatch.setattr(shadow_engine,'advance_shadow',delayed)
    # Actual runtime entry outside the HTTP mutation coordinator allows an API withdrawal.
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(runtime.advance,app.state.var_dir,f['strategy']['id'],f['dates'][63])
        try:
            assert entered.wait(30)
            meta=get_dataset_manifest(app.state.var_dir,f['data']['id'])
            ok(client,'/data/snapshots/'+f['data']['id']+'/withdraw',{'expected_sha256':meta['sha256'],'expected_event_id':None,'reason':'withdraw self-authored synthetic input during compute'})
        finally:release.set()
        with pytest.raises(HTTPException) as error:future.result(timeout=30)
    assert error.value.detail['code']=='DATASET_REVOKED' and counts(app.state.var_dir)==(2,1)
    with database(app.state.var_dir) as c:assert runtime.strategy(c,f['strategy']['id'])['state']==prior
    assert daily(client,f,63).json()['error']['code']=='DATASET_REVOKED'


@pytest.mark.parametrize('run',['a','day_'+'1'*24,'自制合成标识-不含真实身份'])
def test_receipt_reservation_matches_variable_identity_bytes(run):
    for value in ('0'*64,'f'*64):
        assert len(packed.receipt(run,packed.PREFIX+value,value))==packed.receipt_size(run)


@pytest.mark.parametrize('phase',['reservation','calculation','publication','after_commit'])
def test_real_process_exit_reopen_and_unproven_running_blocked(tmp_path,phase):
    root=tmp_path/'fresh-synthetic';marker=tmp_path/'phase.json'
    command=[sys.executable,'-B',str(Path(__file__).resolve())]
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'import-runtime'),'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(Path(__file__).resolve().parents[1])}
    failed=subprocess.run(command+['crash',phase,str(root),str(marker)],env=env,capture_output=True,text=True,timeout=60)
    assert failed.returncode==73,failed.stdout+failed.stderr
    checked=subprocess.run(command+['verify',phase,str(root),str(marker)],env=env,capture_output=True,text=True,timeout=60)
    assert checked.returncode==0,checked.stdout+checked.stderr
    value=json.loads(checked.stdout);assert value['real_days']==0 and value['phase']==phase


if __name__=='__main__':
    from datetime import datetime
    mode,phase,directory,marker_path=sys.argv[1:];directory,marker=Path(directory),Path(marker_path)
    assert directory.parent==marker.parent and directory.name=='fresh-synthetic'
    app=create_app(directory)
    with pytest.MonkeyPatch.context() as patch,TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        if mode=='crash':
            f=setup(client,app,patch)
            saved={'strategy':f['strategy']['id'],'account':f['account']['id'],'day':f['dates'][62],'next':f['dates'][63],'clock':f['clock'][0].isoformat(),'key':str(uuid.uuid4())}
            marker.write_text(json.dumps(saved))
            if phase in ('reservation','publication'):
                name='store' if phase=='reservation' else 'link';original=getattr(packed,name)
                def exit_transaction(*a):original(*a);os._exit(73)
                patch.setattr(packed,name,exit_transaction)
            elif phase=='calculation':patch.setattr(shadow_engine,'advance_shadow',lambda **kw:os._exit(73))
            else:patch.setattr(runtime,'checkpoint_session',lambda *a:os._exit(73))
            client.post('/api/v1/shadow-runs',json={'strategy_version':saved['strategy'],'trade_date':saved['day']},headers={'Idempotency-Key':saved['key']})
            raise AssertionError('process should exit')
        saved=json.loads(marker.read_text());patch.setattr(runtime,'clock',lambda:datetime.fromisoformat(saved['clock']))
        body={'strategy_version':saved['strategy'],'trade_date':saved['day']}
        assert client.post('/api/v1/shadow-runs',json=body,headers={'Idempotency-Key':saved['key']}).json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
        expected=(0,0) if phase=='reservation' else ((1,1) if phase=='after_commit' else (1,0))
        assert counts(directory)==expected
        with database(directory) as c:
            s=runtime.strategy(c,saved['strategy']);assert bool(s['state'])==(phase=='after_commit')
            for row in c.execute('SELECT * FROM shadow_daily_runs'):inputs.verify_existing(c,s,row)
        value=post(client,'/shadow-runs',body);assert value.status_code==200,value.text
        if phase in ('calculation','publication'):
            assert value.json()['status']=='RUNNING' and value.json()['fence']==1
            denied=post(client,'/shadow-runs',{**body,'trade_date':saved['next']})
            assert denied.json()['error']['code']=='SHADOW_RUN_UNRESOLVED'
            assert counts(directory)==expected
        else:
            assert value.json()['status']=='COMPLETED' and counts(directory)==(1,1)
            assert post(client,'/shadow-runs',body).json()==value.json()
            patch.setattr(runtime,'clock',lambda:datetime.fromisoformat(saved['clock'])+timedelta(seconds=1))
            next_day=post(client,'/shadow-runs',{**body,'trade_date':saved['next']});assert next_day.status_code==200,next_day.text
            prefix=value.json()['result']['canonical_ledger'];assert next_day.json()['result']['canonical_ledger'][:len(prefix)]==prefix
            assert counts(directory)==(2,2)
        print(json.dumps({'phase':phase,'real_days':0,'counts':counts(directory)}))
