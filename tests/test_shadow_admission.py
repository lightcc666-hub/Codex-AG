"""Mandatory runtime checks: no offline preflight report can grant admission."""
import copy
import json
from concurrent.futures import ThreadPoolExecutor
from threading import Event

import pytest
from fastapi import HTTPException
from apps.api import shadow_engine, shadow_runtime as runtime
from apps.api.core import database, digest
from tests.test_evidence_paper_e2e import prepare_chain, bind_and_publish
from tests.test_shadow_runtime import daily, prepare_shadow
from test_cont50_data_continuity import post, ok


def commits(app,f,kind='DAILY_RUN_COMMITTED'):
    with database(app.state.var_dir) as c:
        return c.execute('SELECT count(*) FROM shadow_events WHERE account_id=? AND kind=?',(f['account']['id'],kind)).fetchone()[0]


def test_unknown_actual_paged_license_rejected_without_offline_harness(client,app,monkeypatch):
    import tests.test_evidence_paper_e2e as helper
    original=helper.post
    def changed(client,path,body=None,*a,**kw):
        if path=='/data/source-versions':body={**body,'license':'UNKNOWN'}
        return original(client,path,body,*a,**kw)
    monkeypatch.setattr(helper,'post',changed)
    p=prepare_chain(client,app,monkeypatch);f=p[0]
    published=ok(post(client,f'/data/paged-runs/{p[2]["id"]}/publish'))
    response=post(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':published['dataset_id']})
    assert response.status_code==409 and 'LICENSE' in response.text
    assert commits(app,f)==0


def test_corrupt_retained_raw_after_registration_blocks_runtime(client,app,monkeypatch):
    p=prepare_chain(client,app,monkeypatch);f=p[0]
    bind_and_publish(client,app,p)
    from apps.api import data_continuity as paging
    r=paging.receipt(app.state.var_dir,p[2]['id'],0)
    (app.state.var_dir/'raw_inputs'/(r['raw_sha256']+'.bin')).write_bytes(b'corrupt')
    response=daily(client,f,62)
    assert response.status_code in (409,422) and 'RAW_INTEGRITY' in response.text
    assert commits(app,f)==0


@pytest.mark.parametrize('field,value',[('mode','REAL_SHADOW'),('synthetic',False),('real_forward_verified',True),('live_enabled',True)])
def test_persisted_account_flags_cannot_bypass_real_guard(client,app,monkeypatch,field,value):
    f=prepare_shadow(client,app,monkeypatch)
    with database(app.state.var_dir) as c:
        a=runtime.account(c,f['account']['id'])['content'];a[field]=value
        c.execute('UPDATE shadow_accounts SET content=? WHERE id=?',(json.dumps(a),f['account']['id']))
    response=daily(client,f,62)
    assert response.status_code==409 and 'SHADOW_ACCOUNT_ADMISSION_REJECTED' in response.text
    assert commits(app,f)==0


@pytest.mark.parametrize('field,value',[('effective_forward_days',1),('effective_forward_days',False),('live_authorized',True),('synthetic',False)])
def test_forged_engine_credit_cannot_commit(client,app,monkeypatch,field,value):
    f=prepare_shadow(client,app,monkeypatch);original=shadow_engine.advance_shadow
    def forged(*a,**kw):
        result=original(*a,**kw);result[field]=value
        result['state_sha256']=digest({k:v for k,v in result.items() if k!='state_sha256'})
        return result
    monkeypatch.setattr(shadow_engine,'advance_shadow',forged)
    response=daily(client,f,62)
    assert response.status_code==409 and 'SHADOW_REAL_CREDIT_FORBIDDEN' in response.text
    assert commits(app,f)==0
    with database(app.state.var_dir) as c: assert runtime.strategy(c,f['strategy']['id'])['state'] is None


def test_revoke_restore_during_computation_cannot_commit_or_resume(client,app,monkeypatch):
    p=prepare_chain(client,app,monkeypatch);f=p[0];bind_and_publish(client,app,p)
    entered,release=Event(),Event();original=shadow_engine.advance_shadow
    def delayed(*a,**kw):
        entered.set()
        assert release.wait(15)
        return original(*a,**kw)
    monkeypatch.setattr(shadow_engine,'advance_shadow',delayed)
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(runtime.advance,app.state.var_dir,f['strategy']['id'],f['dates'][62])
        try:
            assert entered.wait(15)
            revoked=ok(post(client,f'/data/source-versions/{p[1]["id"]}/withdraw',{'expected_event_id':None,'reason':'during computation'}))
            ok(post(client,f'/data/source-versions/{p[1]["id"]}/restore',{'expected_event_id':revoked['id'],'reason':'not new permission'}))
        finally:release.set()
        with pytest.raises(HTTPException) as rejected:future.result(timeout=20)
    assert rejected.value.detail['code']=='SOURCE_VERSION_CHANGED'
    assert commits(app,f)==0
    response=post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'must recheck source'})
    assert response.status_code==409 and 'SOURCE_VERSION_CHANGED' in response.text


def test_concurrent_gap_recovery_has_one_commit(client,app,monkeypatch):
    p=prepare_chain(client,app,monkeypatch);f=p[0];bind_and_publish(client,app,p)
    assert daily(client,f,62).json()['status']=='COMPLETED'
    entered,release=Event(),Event();original=shadow_engine.recover_missing_session
    def delayed(*a,**kw):
        entered.set();assert release.wait(15);return original(*a,**kw)
    monkeypatch.setattr(shadow_engine,'recover_missing_session',delayed)
    args=(app.state.var_dir,f['strategy']['id'],f['dates'][63],'TEST','synthetic recovery')
    with ThreadPoolExecutor(max_workers=1) as pool:
        future=pool.submit(runtime.recover_gap_day,*args)
        try:
            assert entered.wait(15)
            with pytest.raises(HTTPException) as rejected:runtime.recover_gap_day(*args)
            assert rejected.value.detail['code']=='SHADOW_RUN_STILL_ACTIVE'
        finally:release.set()
        completed=future.result(timeout=20)
    assert completed['status']=='RECONCILED_MISSING'
    assert runtime.recover_gap_day(*args)==completed
    assert commits(app,f,'GAP_RECOVERY_COMMITTED')==1


def test_earlier_daily_result_cannot_inflate_review_even_with_valid_head(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    first=daily(client,f,62).json();assert daily(client,f,63).json()['status']=='COMPLETED'
    with database(app.state.var_dir) as c:
        v=json.loads(c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(first['id'],)).fetchone()[0])
        v['result']['effective_forward_days']=60
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(v),first['id']))
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
    assert health.status_code==409 and 'SHADOW_REAL_CREDIT_FORBIDDEN' in health.text
    review=post(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review.status_code==409 and 'SHADOW_REAL_CREDIT_FORBIDDEN' in review.text


def test_rehashed_earlier_result_must_match_immutable_commit(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    first=daily(client,f,62).json();assert daily(client,f,63).json()['status']=='COMPLETED'
    with database(app.state.var_dir) as c:
        v=json.loads(c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(first['id'],)).fetchone()[0])
        v['result']['account_state']['cash_cents']+=1
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(v),first['id']))
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
    assert health.status_code==409 and 'SHADOW_DAILY_COMMIT_INTEGRITY' in health.text
