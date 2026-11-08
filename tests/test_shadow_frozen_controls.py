"""Managed Linux synthetic pause/gap/resume: actual API and supervisor processes."""
import sys
import threading
import uuid
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pytest
from apps.api import shadow_runtime as runtime, shadow_sessions, shadow_compute
from apps.api.core import database
from tests.test_shadow_frozen_session import managed
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux managed synthetic sessions only')


@pytest.mark.parametrize('gap',[False,True])
def test_pause_resume_checkpoint_and_next_day(managed,gap):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    prefix=first.json()['result']['canonical_ledger']
    account='/shadow-accounts/'+f['account']['id']
    paused=post(client,account+'/pause',{'reason':'检查合成账本'})
    assert paused.status_code==200,paused.text
    assert paused.json()['paused']==1
    assert paused.json()['supervisor_control']['status']=='CHECKPOINTED'
    if gap:
        recovered=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',
                       {'through_date':f['dates'][63],'reason':'合成漏日核对，不补交易'})
        assert recovered.status_code==200,recovered.text
        assert recovered.json()['items'][0]['status']=='RECONCILED_MISSING'
        assert recovered.json()['items'][0]['result']['canonical_fills']==first.json()['result']['canonical_fills']
        assert recovered.json()['account_remains_paused'] is True
    resumed=post(client,account+'/resume',{'reason':'确认继续合成演示'})
    assert resumed.status_code==200,resumed.text
    assert resumed.json()['supervisor_control']['status']=='CHECKPOINTED'
    later=daily(client,f,64 if gap else 63)
    assert later.status_code==200,later.text
    assert later.json()['status']=='COMPLETED'
    assert later.json()['result']['canonical_ledger'][:len(prefix)]==prefix
    assert client.get('/api/v1/shadow-runs/'+later.json()['id']+'/supervisor').status_code==200
    with database(app.state.var_dir) as c:runtime.check_history(c,f['account']['id'])
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0


def state(managed):
    client,app,f=managed
    with database(app.state.var_dir) as c:
        return runtime.account(c,f['account']['id']),runtime.check_history(c,f['account']['id'])


def live(managed):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    return shadow_sessions.get(app.state.var_dir,first.json()['id'])


def test_duplicate_pause_and_concurrent_resume_preserve_control_chain(managed):
    client,app,f=managed;session=live(managed)
    path='/api/v1/shadow-accounts/'+f['account']['id'];headers={'Idempotency-Key':str(uuid.uuid4())}
    body={'reason':'重复点击合成暂停'}
    before=state(managed)[1]['events']
    for role in ('viewer','researcher'):
        assert post(client,path.removeprefix('/api/v1')+'/pause',body,app,role).status_code==403
    first=client.post(path+'/pause',json=body,headers=headers);assert first.status_code==200,first.text
    assert client.post(path+'/pause',json=body,headers=headers).json()==first.json()
    assert state(managed)[1]['events']==before+1
    assert post(client,path.removeprefix('/api/v1')+'/pause',body).json()['supervisor_control']['status']=='CHECKPOINTED'
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda _:post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'合成并发恢复'}),range(2)))
    assert all(r.status_code==200 for r in replies),[r.text for r in replies]
    assert state(managed)[1]['events']==before+4
    assert session.verify()['state']=='MATCHED_AT_CHECK'
    assert daily(client,f,63).status_code==200


@pytest.mark.parametrize('operation',['pause','resume'])
@pytest.mark.parametrize('phase',['CONTROL_PREPARE','COMMIT'])
def test_lost_ack_blocks_continuation_without_repeating_control(managed,monkeypatch,operation,phase):
    client,app,f=managed;session=live(managed);path='/shadow-accounts/'+f['account']['id']
    if operation=='resume':ok(client,path+'/pause',{'reason':'合成暂停'})
    before=state(managed)[1]['events'];rpc=session.rpc
    def lost(op,**fields):
        value=rpc(op,**fields)
        if op==phase:raise OSError('self-authored synthetic lost control acknowledgement')
        return value
    with monkeypatch.context() as m:
        m.setattr(session,'rpc',lost)
        response=post(client,path+'/'+operation,{'reason':'合成控制回执故障'})
    committed=operation=='pause' or phase=='COMMIT'
    a,history=state(managed)
    assert history['events']==before+int(committed)
    assert a['paused']==(0 if operation=='resume' and committed else 1)
    assert session.state=='UNKNOWN'
    if operation=='pause':
        assert response.status_code==200,response.text
        assert response.json()['supervisor_control']['status']=='BLOCKED_CONTINUATION'
    else:assert response.status_code==409,response.text
    assert post(client,path+'/resume',{'reason':'不得接管未知状态'}).status_code==409
    assert daily(client,f,63).status_code==409


@pytest.mark.parametrize('committed',[False,True])
@pytest.mark.parametrize('operation',['pause','resume'])
def test_uncertain_database_commit_never_replays_write(managed,monkeypatch,committed,operation):
    from apps.api.workbench_writer import OwnerConnection
    import sqlite3
    client,app,f=managed;session=live(managed);path='/shadow-accounts/'+f['account']['id']
    if operation=='resume':ok(client,path+'/pause',{'reason':'合成暂停'})
    before=state(managed);prepare=session.prepare_control;commit=OwnerConnection.commit;target=[]
    def prepared(c):prepare(c);target.append(c)
    def uncertain(c):
        if target and c is target[0]:
            target.clear()
            if committed:commit(c)
            raise sqlite3.OperationalError('synthetic commit outcome unavailable')
        return commit(c)
    with monkeypatch.context() as m:
        m.setattr(session,'prepare_control',prepared);m.setattr(OwnerConnection,'commit',uncertain)
        response=post(client,path+'/'+operation,{'reason':'合成数据库提交故障'})
    assert response.status_code==409,response.text
    a,history=state(managed)
    assert history['events']==before[1]['events']+int(committed)
    assert a['paused']==(int(operation=='pause') if committed else before[0]['paused'])
    assert session.state=='UNKNOWN'
    assert post(client,path+'/resume',{'reason':'不能因错误清除锁'}).status_code==409


@pytest.mark.parametrize('fault',['busy','dead','changed'])
def test_pause_persists_without_continuation_authority(managed,fault):
    client,app,f=managed;session=live(managed);path='/shadow-accounts/'+f['account']['id']
    ready=threading.Event();release=threading.Event();thread=None
    if fault=='busy':
        def held():
            with session.lock:ready.set();assert release.wait(10)
        thread=threading.Thread(target=held);thread.start();assert ready.wait(3)
    elif fault=='dead':session.child.kill();session.child.wait(timeout=3)
    else:
        with database(app.state.var_dir) as c:c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('unexpected synthetic change',f['account']['id']))
    before=state(managed)[1]['events']
    try:response=post(client,path+'/pause',{'reason':'监督异常仍应持久暂停'})
    finally:
        release.set()
        if thread:thread.join(3);assert not thread.is_alive()
    assert response.status_code==200,response.text
    assert response.json()['supervisor_control']['status']=='BLOCKED_CONTINUATION'
    a,history=state(managed);assert a['paused']==1 and history['events']==before+1
    assert post(client,path+'/resume',{'reason':'不得自动修复监督'}).status_code==409
    assert daily(client,f,63).status_code==409


def test_control_cannot_smuggle_another_account_mutation(managed,monkeypatch):
    client,app,f=managed;session=live(managed);before=state(managed);event=runtime.event
    def corrupted(c,account,kind,data):
        event(c,account,kind,data)
        if kind=='PAUSED':c.execute('UPDATE shadow_accounts SET enabled=1 WHERE id=?',(account,))
    with monkeypatch.context() as m:
        m.setattr(runtime,'event',corrupted)
        response=post(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'合成非法夹带'})
    assert response.status_code==409,response.text
    assert state(managed)==before and session.state=='UNKNOWN'


@pytest.mark.parametrize('phase',['gap_before_start','gap_after_start','advance_after_start',
                                  'gap_after_result','advance_after_result'])
def test_new_pause_during_compute_prevents_publication(managed,monkeypatch,phase):
    client,app,f=managed;live(managed);path='/shadow-accounts/'+f['account']['id']
    if phase.startswith('gap_'):ok(client,path+'/pause',{'reason':'预约后再次明确暂停'})
    execute=shadow_compute.execute;stops=[]
    def stop():
        request=SimpleNamespace(app=app,state=SimpleNamespace(actor='owner'))
        stops.append(runtime.pause(f['account']['id'],runtime.Control(reason='预约后再次明确暂停'),request))
    def intercepted(operation,payload,binding,started,**kwargs):
        if phase=='gap_before_start':stop()
        def after_bound(evidence):
            # This callback completes BEFORE execute sends GO.
            anchor=started(evidence);stop();return anchor
        if phase.endswith('_after_result'):
            value=execute(operation,payload,binding,started,**kwargs)
            assert value[0]['reconciliation']['status']=='EXACT'
            stop() # Worker actually ran; original publication has not begun.
            return value
        return execute(operation,payload,binding,started if phase=='gap_before_start' else after_bound,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(shadow_compute,'execute',intercepted)
        response=(post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',
                       {'through_date':f['dates'][63],'reason':'合成并发暂停'}) if phase.startswith('gap_') else daily(client,f,63))
    assert response.status_code==409,response.text
    assert len(stops)==1 and stops[0]['supervisor_control']['status']=='BLOCKED_CONTINUATION'
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM shadow_daily_runs WHERE status='COMPLETED'").fetchone()[0]==1
        assert c.execute("SELECT count(*) FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()[0]==1
        assert runtime.account(c,f['account']['id'])['paused']==1
    assert post(client,path+'/resume',{'reason':'未决任务禁止恢复'}).status_code==409


def test_lost_http_response_queries_committed_control_without_repeating(managed,monkeypatch):
    from apps.api import response_payloads
    client,app,f=managed;session=live(managed);path='/api/v1/shadow-accounts/'+f['account']['id']+'/pause'
    stage=response_payloads.stage_payload;headers={'Idempotency-Key':str(uuid.uuid4())};body={'reason':'合成响应丢失'}
    before=state(managed)[1]['events']
    def lost(var,kind,scope,value):
        if kind=='api_response' and value.get('body',{}).get('supervisor_control'):raise OSError('synthetic response persistence failure')
        return stage(var,kind,scope,value)
    with monkeypatch.context() as m:
        m.setattr(response_payloads,'stage_payload',lost)
        assert client.post(path,json=body,headers=headers).status_code==500
    response=client.post(path,json=body,headers=headers)
    assert response.status_code==409 and response.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
    assert state(managed)[1]['events']==before+1
    assert session.verify()['state']=='MATCHED_AT_CHECK'
    ok(client,'/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'查询账户后明确恢复'})
    assert daily(client,f,63).status_code==200
