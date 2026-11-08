"""Actual authenticated application calls; only fresh synthetic runtimes."""
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import zlib

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as v1,shadow_packed_audit as packed,shadow_runtime as runtime,shadow_engine
from apps.api.core import database,digest
from apps.api.main import create_app
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok,post
from tests.test_shadow_receipt_cutoff import advance

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux-only synthetic dual archive pilot; not Windows acceptance')


def setup(client,app,patch,*,mode='BACKFILL'):
    f=prepare_shadow(client,app,patch,mode=mode)
    f['config'].update(input_capture='FROZEN_V1',packed_archive_check=packed.OPTION)
    f['strategy']=ok(client,'/shadow-strategies',f['config'])
    f['observation']=ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


def counts(var):
    with database(var) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in [v1.BINDINGS,v1.COMMITS,packed.BINDINGS,packed.COMMITS])


def test_real_auth_opt_in_scope_and_legacy_no_tables(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    body={**f['config'],'input_capture':'FROZEN_V1','packed_archive_check':packed.OPTION}
    for role in ['viewer','researcher','library_worker','research_worker','evaluator']:
        response=client.post('/api/v1/shadow-strategies',json=body,headers={'Authorization':'Bearer '+app.state.tokens[role],'X-Actor':'owner','Idempotency-Key':str(uuid.uuid4())})
        assert response.status_code==403
    assert client.post('/api/v1/shadow-strategies',json=body,headers={'Authorization':'','X-Actor':'owner','Idempotency-Key':str(uuid.uuid4())}).status_code==401
    for change in [{'input_capture':'NONE'},{'compute_mode':'SESSION_SYNTHETIC'},{'compute_mode':'SUBPROCESS_SYNTHETIC'},{'packed_archive_check':'FROZEN_V2'}]:
        assert post(client,'/shadow-strategies',{**body,**change}).status_code==422
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(packed.BINDINGS,)).fetchone()
    assert client.get('/api/v1/shadow-packed-audit-capacity').json()['bindings']==0
    assert daily(client,f,62).status_code==200
    assert post(client,'/shadow-strategies',body).json()['error']['code']=='SHADOW_INPUT_NEW_ACCOUNT_REQUIRED'


def test_nonbackfill_and_nonlinux_rejected_without_partial_schema(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch,mode='SYNTHETIC_SHADOW')
    body={**f['config'],'input_capture':'FROZEN_V1','packed_archive_check':packed.OPTION}
    assert post(client,'/shadow-strategies',body).json()['error']['code']=='SHADOW_INPUT_PACKED_SYNTHETIC_MODE_REQUIRED'
    # Narrow platform substitute in the eligibility module, not a system change.
    with monkeypatch.context() as patch:
        from types import SimpleNamespace
        patch.setattr(packed,'sys',SimpleNamespace(platform='win32'))
        with pytest.raises(HTTPException):packed.enabled({'content':{'config':body,'account_mode':'BACKFILL','synthetic':True}})
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(packed.BINDINGS,)).fetchone()


def test_actual_dual_bytes_envelope_compute_concurrent_report_gap(client,app,monkeypatch):
    f=setup(client,app,monkeypatch);expected=[];consumed=[];original=v1.freeze;engine=shadow_engine.advance_shadow
    def freeze(c,s,row,fence,data,payload,**kwargs):
        expected.append(v1.encode(payload));ref=original(c,s,row,fence,data,payload,**kwargs)
        payload['new_rows'][0]['close']='9999.00'
        return ref
    def compute(**payload):consumed.append(v1.encode(payload));return engine(**payload)
    with monkeypatch.context() as patch:
        patch.setattr(v1,'freeze',freeze);patch.setattr(shadow_engine,'advance_shadow',compute)
        assert daily(client,f,62).status_code==200
        f['clock'][0]+=timedelta(seconds=1)
        with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:advance(client,f,63),range(2)))
    assert all(x.status_code==200 for x in results) and results[0].json()==results[1].json()
    assert expected==consumed and len(expected)==2 and counts(app.state.var_dir)==(2,2,2,2)
    value=results[0].json();assert value['result']['canonical_fills'] and value['result']['effective_forward_days']==0
    with database(app.state.var_dir) as c:
        live=c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone();s=runtime.strategy(c,f['strategy']['id'])
        payload,envelope=v1.for_run(c,s,live);ref=value['decision_input_ref']
        wrapped=json.loads(c.execute(f'SELECT envelope FROM {packed.BINDINGS} WHERE ref=?',(ref,)).fetchone()[0])
        assert wrapped['v1_envelope']==envelope
        for key in ['account_id','strategy_id','run_id','fence','operation','engine_code_identity','execution_owner','snapshot_id','observation_references']:
            assert key in wrapped['v1_envelope']
        for key,new in [('account_id','wrong'),('strategy_id','wrong'),('run_id','wrong'),('fence',0),('operation','gap')]:
            with pytest.raises(HTTPException):packed.read(c,ref,{**envelope,key:new},v1.encode(payload))
        for wrong in [0,2]:
            with pytest.raises(HTTPException):v1.load(app.state.var_dir,s,live,wrong,json.loads(live['content']))
    report=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    assert daily(client,f,65).status_code==200
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    gap=next(x for x in runs if x['trade_date']==f['dates'][64]);assert gap['status']=='RECONCILED_MISSING' and gap['actual_decision_at'] is None
    assert counts(app.state.var_dir)==(4,4,4,4)
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').json()['integrity']['status']=='VERIFIED'


@pytest.mark.parametrize('fault',['v1_limit','packed_limit','reservation','publication','receipt_limit'])
def test_dual_atomic_failure_and_known_failed_retry(client,app,monkeypatch,fault):
    f=setup(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:before=runtime.strategy(c,f['strategy']['id'])['state']
    with monkeypatch.context() as patch:
        if fault=='v1_limit':patch.setattr(v1,'MAX_STORED_BYTES',1)
        elif fault=='packed_limit':patch.setattr(packed,'MAX_TOTAL',1)
        elif fault=='reservation':
            original=packed.store
            def fail(*args):original(*args);raise OSError('synthetic dual reservation failure')
            patch.setattr(packed,'store',fail)
        elif fault=='publication':
            original=packed.link
            def fail(*args):original(*args);raise OSError('synthetic dual publication failure')
            patch.setattr(packed,'link',fail)
        else:
            original=packed.link
            def full(c,*args):
                # Only the receipt exceeds the remaining logical quota.
                patch.setattr(packed,'MAX_TOTAL',packed.capacity(c)['logical_bytes'])
                return original(c,*args)
            patch.setattr(packed,'link',full)
        response=daily(client,f,63);assert response.status_code in (409,500),response.text
        if fault=='receipt_limit':assert response.json()['error']['code']=='SHADOW_INPUT_PACKED_BYTE_BUDGET'
    publication=fault in ('publication','receipt_limit')
    assert counts(app.state.var_dir)==((2,1,2,1) if publication else (1,1,1,1))
    with database(app.state.var_dir) as c:assert runtime.strategy(c,f['strategy']['id'])['state']==before
    success=daily(client,f,63);assert success.status_code==200,success.text
    assert success.json()['fence']==(2 if publication else 1)
    assert counts(app.state.var_dir)==((3,2,3,2) if publication else (2,2,2,2))


@pytest.mark.parametrize('fault',['missing_v1','missing_packed','bad_chunk'])
def test_no_fallback_on_incomplete_or_wrong_reservation(client,app,monkeypatch,fault):
    f=setup(client,app,monkeypatch)
    with monkeypatch.context() as patch:
        if fault=='missing_v1':patch.setattr(v1,'_store',lambda *args:'sdi_missing')
        elif fault=='missing_packed':patch.setattr(packed,'store',lambda *args:None)
        else:
            original=packed.prepare
            def bad(*args):
                recipe,parts=original(*args);key=next(iter(parts));meta,data=parts[key];parts[key]=(meta,bytes([data[0]^1])+data[1:]);return recipe,parts
            patch.setattr(packed,'prepare',bad)
        patch.setattr(shadow_engine,'advance_shadow',lambda **kw:pytest.fail('must not calculate missing/changed evidence'))
        response=daily(client,f,62);assert response.status_code in (409,500),response.text
    assert counts(app.state.var_dir)==((1,0,0,0) if fault=='missing_packed' else (0,0,0,0))


def test_response_loss_and_cached_paths_recheck_packed_commit(client,app,monkeypatch,idem):
    f=setup(client,app,monkeypatch);body={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][62]}
    with monkeypatch.context() as patch:
        patch.setattr(runtime,'checkpoint_session',lambda *a:(_ for _ in ()).throw(OSError('response lost')))
        assert client.post('/api/v1/shadow-runs',json=body,headers=idem).status_code==500
    assert client.post('/api/v1/shadow-runs',json=body,headers=idem).json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
    value=daily(client,f,62).json();assert counts(app.state.var_dir)==(1,1,1,1)
    report_body={'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]};key={'Idempotency-Key':str(uuid.uuid4())}
    report=client.post('/api/v1/shadow-reports',json=report_body,headers=key);assert report.status_code==201
    # Simulate a failed independent integrity read; don't alter old/user data.
    with monkeypatch.context() as patch:
        patch.setattr(packed,'verify_commit',lambda *a:packed.fail('COMMIT_MISSING'))
        assert daily(client,f,62).status_code==409
        assert client.get('/api/v1/daily-runs/'+value['id']).status_code==409
        assert client.get('/api/v1/daily-runs').status_code==409
        assert client.get('/api/v1/shadow-reports/'+report.json()['id']).status_code==409
        assert client.post('/api/v1/shadow-reports',json=report_body,headers=key).status_code==409
        assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==409


@pytest.mark.parametrize('bad',['truncated','trailing','concatenated','oversized','codec'])
def test_bounded_decompression_negative(bad):
    raw=b'A'*16000;key=packed.sha(raw);data=zlib.compress(raw)
    meta={'contract':packed.CONTRACT,'account':'synthetic','sha256':key,'raw_bytes':len(raw),'stored_bytes':len(data),'codec':'zlib'}
    if bad=='truncated':data=data[:-1]
    elif bad=='trailing':data+=b'junk'
    elif bad=='concatenated':data+=zlib.compress(b'next')
    elif bad=='oversized':data=zlib.compress(b'A'*100000)
    else:meta['codec']='unknown'
    meta['stored_bytes']=len(data)
    with pytest.raises(HTTPException):packed.unpack('synthetic',key,v1.encode(meta),data)


def test_account_budget_race_and_old_report_read_compatibility(client,app,monkeypatch):
    f=setup(client,app,monkeypatch)
    other=ok(client,'/shadow-accounts',{'name':'synthetic separate account','mode':'BACKFILL','initial_cash':'100000'})
    second=ok(client,'/shadow-strategies',{**f['config'],'account_id':other['id']})
    ok(client,'/shadow-observations',{'strategy_version':second['id'],'snapshot_id':f['data']['id']})
    def call(strategy):return post(client,'/shadow-runs',{'strategy_version':strategy,'trade_date':f['dates'][62]})
    with monkeypatch.context() as patch:
        patch.setattr(packed,'MAX_BINDINGS',1) # stricter test-only limit, not a production increase
        with ThreadPoolExecutor(max_workers=2) as pool:replies=list(pool.map(call,[f['strategy']['id'],second['id']]))
    assert sorted(r.status_code for r in replies)==[200,409],[r.text for r in replies]
    assert counts(app.state.var_dir)==(1,1,1,1)
    loser=[f['strategy']['id'],second['id']][next(i for i,r in enumerate(replies) if r.status_code==409)]
    assert call(loser).status_code==200 and counts(app.state.var_dir)==(2,2,2,2)
    with database(app.state.var_dir) as c:
        assert c.execute(f'SELECT count(DISTINCT account) FROM {packed.CHUNKS}').fetchone()[0]==2
        # Historic saved reports were readable without loading a current strategy.
        content={'strategy_version':'historic-missing-strategy','synthetic':True}
        key='shr_'+digest(content)[:24]
        c.execute('INSERT INTO shadow_report_objects VALUES(?,?,?,?)',(key,'REPORT',json.dumps(content),runtime.stamp()))
    response=client.get('/api/v1/shadow-reports/'+key)
    assert response.status_code==200 and response.json()['content']==content


def test_partial_sidecar_schema_is_never_repaired(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    with database(app.state.var_dir) as c:c.execute(f'CREATE TABLE {packed.CHUNKS}(unrelated TEXT)')
    response=post(client,'/shadow-strategies',{**f['config'],'input_capture':'FROZEN_V1','packed_archive_check':packed.OPTION})
    assert response.json()['error']['code']=='SHADOW_INPUT_PACKED_SCHEMA'
    assert client.get('/api/v1/shadow-packed-audit-capacity').status_code==409
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name IN (?,?)',(v1.BINDINGS,packed.BINDINGS)).fetchone()


@pytest.mark.parametrize('phase',['reservation','calculation','publication','after_commit'])
def test_real_process_exit_atomic_state_and_no_unproven_recovery(tmp_path,phase):
    root=tmp_path/'fresh-synthetic';marker=tmp_path/'phase.json'
    command=[sys.executable,'-B',str(Path(__file__).resolve())]
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'import-runtime'),'PYTHONDONTWRITEBYTECODE':'1','PYTHONPATH':str(Path(__file__).resolve().parents[1])}
    failed=subprocess.run(command+['crash',phase,str(root),str(marker)],env=env,capture_output=True,text=True,timeout=45)
    assert failed.returncode==73,failed.stdout+failed.stderr
    checked=subprocess.run(command+['verify',phase,str(root),str(marker)],env=env,capture_output=True,text=True,timeout=45)
    assert checked.returncode==0,checked.stdout+checked.stderr
    result=json.loads(checked.stdout);assert result['real_days']==0 and result['phase']==phase


if __name__=='__main__':
    from datetime import datetime
    mode,phase,directory,marker_path=sys.argv[1:]
    directory,marker=Path(directory),Path(marker_path)
    assert directory.parent==marker.parent and directory.name=='fresh-synthetic'
    app=create_app(directory)
    with pytest.MonkeyPatch.context() as patch,TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        if mode=='crash':
            f=setup(client,app,patch)
            saved={'strategy':f['strategy']['id'],'account':f['account']['id'],'day':f['dates'][62],'next':f['dates'][63],'clock':f['clock'][0].isoformat(),'key':str(uuid.uuid4())}
            marker.write_text(json.dumps(saved))
            def stop(*args,**kwargs):os._exit(73)
            if phase in ('reservation','publication'):
                name='store' if phase=='reservation' else 'link';original=getattr(packed,name)
                def exit_in_transaction(*args,**kwargs):original(*args,**kwargs);os._exit(73)
                patch.setattr(packed,name,exit_in_transaction)
            elif phase=='calculation':patch.setattr(shadow_engine,'advance_shadow',stop)
            else:patch.setattr(runtime,'checkpoint_session',stop)
            client.post('/api/v1/shadow-runs',json={'strategy_version':saved['strategy'],'trade_date':saved['day']},headers={'Idempotency-Key':saved['key']})
            raise AssertionError('process should exit')
        saved=json.loads(marker.read_text());patch.setattr(runtime,'clock',lambda:datetime.fromisoformat(saved['clock']))
        body={'strategy_version':saved['strategy'],'trade_date':saved['day']}
        assert client.post('/api/v1/shadow-runs',json=body,headers={'Idempotency-Key':saved['key']}).json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
        expected=(0,0,0,0) if phase=='reservation' else ((1,1,1,1) if phase=='after_commit' else (1,0,1,0))
        assert counts(directory)==expected
        with database(directory) as c:
            s=runtime.strategy(c,saved['strategy'])
            assert bool(s['state'])==(phase=='after_commit')
            rows=c.execute('SELECT * FROM shadow_daily_runs').fetchall()
            assert len(rows)==(0 if phase=='reservation' else 1)
            for row in rows:v1.verify_existing(c,s,row)
        value=post(client,'/shadow-runs',body);assert value.status_code==200,value.text
        if phase in ('calculation','publication'):
            assert value.json()['status']=='RUNNING' and value.json()['fence']==1
            refused=post(client,'/shadow-runs',{**body,'trade_date':saved['next']})
            assert refused.status_code==409 and refused.json()['error']['code']=='SHADOW_RUN_UNRESOLVED'
            assert counts(directory)==expected
        else:
            assert value.json()['status']=='COMPLETED' and value.json()['fence']==1
            assert counts(directory)==(1,1,1,1)
            assert post(client,'/shadow-runs',body).json()==value.json()
            # The production monotonic decision-time guard must remain enforced.
            patch.setattr(runtime,'clock',lambda:datetime.fromisoformat(saved['clock'])+timedelta(seconds=1))
            following=post(client,'/shadow-runs',{**body,'trade_date':saved['next']})
            assert following.status_code==200,following.text
            assert counts(directory)==(2,2,2,2)
            ledger=following.json()['result']['canonical_ledger'];prefix=value.json()['result']['canonical_ledger']
            assert ledger[:len(prefix)]==prefix and following.json()['result']['effective_forward_days']==0
        print(json.dumps({'phase':phase,'real_days':0,'counts':counts(directory)}))
