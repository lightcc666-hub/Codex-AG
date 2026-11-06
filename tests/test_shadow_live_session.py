"""Live process-held anchors through actual API. No recovery operation exists."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
import signal
import sys
import threading
import uuid
import pytest
from apps.api import shadow_sessions,shadow_compute,shadow_runtime
from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok,post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux live synthetic supervision only')


def prepare_session(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    f['strategy']=ok(client,'/shadow-strategies',{**copy.deepcopy(f['config']),'compute_mode':'SESSION_SYNTHETIC'})
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


def checked(client,run):
    response=client.get('/api/v1/shadow-runs/'+run+'/supervisor')
    assert response.status_code==200,response.text
    return response.json()


def test_live_anchor_two_days_concurrent_checks_and_explicit_close(client,app,monkeypatch,tmp_path):
    f=prepare_session(client,app,monkeypatch)
    first=daily(client,f,62);assert first.status_code==200,first.text
    run=first.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    assert session.child.poll() is None and first.json()['compute_process']['root_exited'] is False
    with ThreadPoolExecutor(max_workers=3) as pool:
        replies=list(pool.map(lambda _:checked(client,run),range(3)))
    assert len({v['seq'] for v in replies})==3
    assert all(v['anchor']==replies[0]['anchor'] and not v['recovery_allowed'] for v in replies)
    second=daily(client,f,63);assert second.status_code==200,second.text
    assert second.json()['result']['canonical_fills']
    latest=second.json()['id'];report=checked(client,latest)
    assert report['anchor']['status']=='COMPLETED' and report['reservation']['status']=='RUNNING'
    # Acknowledged replacement retires only its predecessor, keeping the latest anchor.
    assert session.child.poll() is not None
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').json()['error']['code']=='SHADOW_SESSION_UNAVAILABLE'
    assert client.post('/api/v1/shadow-runs/'+latest+'/supervisor/close',json={'reason':'test'},headers={'Authorization':'Bearer '+app.state.tokens['viewer'],'Idempotency-Key':str(uuid.uuid4())}).status_code==403
    closed=ok(client,'/shadow-runs/'+latest+'/supervisor/close',{'reason':'explicit synthetic end'})
    assert closed['state']=='CLOSED' and not closed['recovery_allowed']
    assert client.get('/api/v1/shadow-runs/'+latest+'/supervisor').status_code==409
    assert daily(client,f,64).status_code==409 # no silent adoption after close
    (tmp_path/'session-proof.json').write_text(json.dumps({'first_pid':session.child.pid,'matched':report,'closed':closed},indent=2))


@pytest.mark.parametrize('fault',['database_changed','supervisor_died','owner_changed'])
def test_live_evidence_failure_blocks_next_day(client,app,monkeypatch,fault):
    f=prepare_session(client,app,monkeypatch)
    response=daily(client,f,62);assert response.status_code==200,response.text
    run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    if fault=='database_changed':
        with database(app.state.var_dir) as c:c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('synthetic concurrent state change',f['account']['id']))
        code='SHADOW_SESSION_STATE_CHANGED'
    elif fault=='supervisor_died':
        session.child.kill();session.child.wait(timeout=3);code='SHADOW_SESSION_EXITED'
    else:
        monkeypatch.setattr(shadow_runtime,'_PROCESS_SESSION','new-unrelated-process-session');code='SHADOW_SESSION_OWNER_CHANGED'
    status=client.get('/api/v1/shadow-runs/'+run+'/supervisor')
    assert status.status_code==409 and status.json()['error']['code']==code
    assert daily(client,f,63).status_code==409
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()[0]==1


def test_checkpoint_ack_loss_keeps_committed_result_but_blocks_new_work(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch)
    receive=shadow_compute._receive
    def lose_ack(*args):
        value=receive(*args)
        if value.get('state')=='CHECKPOINTED':raise OSError('synthetic lost acknowledgement')
        return value
    monkeypatch.setattr(shadow_compute,'_receive',lose_ack)
    response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    runs=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(runs)==1 and runs[0]['completion_state']=='COMPLETED'
    session=shadow_sessions.get(app.state.var_dir,runs[0]['id'])
    assert session.state=='UNKNOWN' and session.child.poll() is None
    assert client.get('/api/v1/shadow-runs/'+runs[0]['id']+'/supervisor').status_code==409
    assert daily(client,f,63).status_code==409


def test_close_races_check_without_recovery_or_pipe_interleaving(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62)
    assert response.status_code==200,response.text
    run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    with ThreadPoolExecutor(max_workers=2) as pool:
        read=pool.submit(client.get,'/api/v1/shadow-runs/'+run+'/supervisor')
        close=pool.submit(post,client,'/shadow-runs/'+run+'/supervisor/close',{'reason':'explicit stop race'})
        a,b=read.result(),close.result()
    assert a.status_code in (200,409) and b.status_code==200
    assert not b.json()['recovery_allowed'] and session.child.poll() is not None


def test_shutdown_closes_live_supervisor_and_registry_is_not_rehydrated(tmp_path,monkeypatch):
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    app=create_app(tmp_path/'fresh')
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        f=prepare_session(client,app,monkeypatch);response=daily(client,f,62)
        assert response.status_code==200,response.text
        run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
        assert session.child.poll() is None
    assert session.child.poll() is not None
    with pytest.raises(Exception):shadow_sessions.get(app.state.var_dir,run)


def test_six_sessions_include_gaps_and_retire_only_acknowledged_predecessor(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);prefix=[];seen=[]
    for index in (62,63,65,67):
        response=daily(client,f,index);assert response.status_code==200,response.text
        result=response.json()['result'];assert result['canonical_ledger'][:len(prefix)]==prefix
        prefix=result['canonical_ledger'];run=response.json()['id']
        checked(client,run);seen.append(shadow_sessions.get(app.state.var_dir,run))
        assert daily(client,f,index).json()['id']==run
    rows=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(rows)==6 and sum(r['completion_state']=='RECONCILED_MISSING' for r in rows)==2
    assert len(result['canonical_fills'])==len({v['fill_id'] for v in result['canonical_fills']})
    assert all(s.child.poll() is not None for s in seen[:-1]) and seen[-1].child.poll() is None
    assert all(not r['valid_forward_observation'] for r in rows)


@pytest.mark.parametrize('operation',['close','shutdown'])
def test_close_during_startup_cannot_orphan_supervisor(client,app,monkeypatch,operation):
    f=prepare_session(client,app,monkeypatch)
    reached=threading.Event();release=threading.Event();closing=threading.Event();held=[]
    execute=shadow_compute.execute;close=shadow_sessions.Session.close
    def delayed(op,payload,binding,started,**kwargs):
        def bound(evidence):
            reservation=started(evidence)
            held.append(shadow_sessions.get(app.state.var_dir,binding['run_id']))
            reached.set();assert release.wait(10)
            return reservation
        return execute(op,payload,binding,bound,**kwargs)
    def observed_close(self):
        closing.set();return close(self)
    monkeypatch.setattr(shadow_compute,'execute',delayed)
    monkeypatch.setattr(shadow_sessions.Session,'close',observed_close)
    with ThreadPoolExecutor(max_workers=2) as pool:
        def scheduled():
            from fastapi import HTTPException
            try:return shadow_runtime.advance(app.state.var_dir,f['strategy']['id'],f['dates'][62],'SYSTEM_SCHEDULER')
            except HTTPException as exc:return exc
        # HTTP mutations are serialized by existing middleware. Exercise the real
        # scheduler entry concurrently with the owner-only HTTP close command.
        running=pool.submit(scheduled) if operation=='close' else pool.submit(daily,client,f,62)
        assert reached.wait(10)
        if operation=='close':
            stopped=pool.submit(post,client,'/shadow-runs/'+held[0].run+'/supervisor/close',{'reason':'explicit startup cancellation'})
        else:stopped=pool.submit(shadow_sessions.close_all,app.state.var_dir)
        try:
            assert closing.wait(3) and not stopped.done()
            if operation=='shutdown':
                with pytest.raises(Exception,match='SHADOW_SESSION_SCOPE_CLOSING'):
                    shadow_sessions.allocate(app.state.var_dir,'synthetic-denied',{})
        finally:release.set()
        response=running.result(timeout=20);closed=stopped.result(timeout=10)
    if not isinstance(response,dict):assert response.status_code in (200,409)
    if operation=='close':assert closed.status_code==200 and closed.json()['state']=='CLOSED'
    assert held[0].child is not None and held[0].child.poll() is not None
    with pytest.raises(Exception,match='SHADOW_SESSION_UNAVAILABLE'):shadow_sessions.get(app.state.var_dir,held[0].run)


def test_failed_close_keeps_handle_for_explicit_retry(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62)
    assert response.status_code==200,response.text
    run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    cleanup=session.working.cleanup
    def denied():raise OSError('synthetic cleanup failure')
    monkeypatch.setattr(session.working,'cleanup',denied)
    first=ok(client,'/shadow-runs/'+run+'/supervisor/close',{'reason':'explicit close'})
    assert first['state']=='UNKNOWN' and shadow_sessions.get(app.state.var_dir,run) is session
    assert session.child.poll() is not None
    monkeypatch.setattr(session.working,'cleanup',cleanup)
    second=ok(client,'/shadow-runs/'+run+'/supervisor/close',{'reason':'retry confirmed cleanup'})
    assert second['state']=='CLOSED'


def test_pre_result_failure_and_failed_termination_keep_process_handle(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch)
    receive=shadow_compute._receive
    def fail_ready(fd,deadline):
        value=receive(fd,deadline)
        if value.get('state')=='READY':
            os.kill(value['pid'],signal.SIGSTOP)
            raise OSError('synthetic transport failure before GO')
        return value
    monkeypatch.setattr(shadow_compute,'_receive',fail_ready)
    response=daily(client,f,62);assert response.status_code==409,response.text
    rows=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(rows)==1 and rows[0]['completion_state']=='RUNNING'
    session=shadow_sessions.get(app.state.var_dir,rows[0]['id'])
    assert session.state=='UNKNOWN' and session.child.poll() is None
    kill,wait=session.child.kill,session.child.wait
    def denied(*args,**kwargs):raise OSError('synthetic process operation denied')
    monkeypatch.setattr(session.child,'kill',denied);monkeypatch.setattr(session.child,'wait',denied)
    try:
        closed=ok(client,'/shadow-runs/'+session.run+'/supervisor/close',{'reason':'explicit failed cleanup'})
        assert closed['state']=='UNKNOWN' and 'ROOT_EXIT_UNCONFIRMED' in closed['errors']
        assert shadow_sessions.get(app.state.var_dir,session.run) is session and session.child.poll() is None
    finally:
        monkeypatch.setattr(session.child,'kill',kill);monkeypatch.setattr(session.child,'wait',wait)
        kill();wait(timeout=3) # Test-only cleanup of this deliberately stopped new process.
    assert ok(client,'/shadow-runs/'+session.run+'/supervisor/close',{'reason':'explicit retry after exit confirmed'})['state']=='CLOSED'
    assert daily(client,f,63).status_code==409 # RUNNING remains, cleanup is not recovery.


def test_snapshot_change_between_lookup_and_reservation_is_rejected(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    lookup=shadow_sessions.get;changed=[]
    def intervening(var,run):
        session=lookup(var,run)
        if not changed:
            with database(var) as c:c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('synthetic competing change',f['account']['id']))
            changed.append(True)
        return session
    monkeypatch.setattr(shadow_sessions,'get',intervening)
    response=daily(client,f,63)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_SESSION_STATE_CHANGED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()[0]==1


def test_checkpoint_cannot_be_rewritten(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62);assert response.status_code==200
    run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    # A second checkpoint sent over the actual pipe is rejected by its independent holder.
    with session.lock:
        reply=session.rpc('CHECKPOINT',previous_anchor_sha256=shadow_compute.sha(session.reservation),anchor=session.anchor)
    assert reply['state']=='UNKNOWN'
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').status_code==409
    assert daily(client,f,63).status_code==409


def test_forged_check_reply_and_pipe_owner_loss_block_new_work(client,app,monkeypatch):
    f=prepare_session(client,app,monkeypatch);response=daily(client,f,62);assert response.status_code==200
    run=response.json()['id'];session=shadow_sessions.get(app.state.var_dir,run)
    receive=shadow_compute._receive
    def forged(*args):
        value=receive(*args);value['nonce']='not-the-request-challenge';return value
    monkeypatch.setattr(shadow_compute,'_receive',forged)
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').json()['error']['code']=='SHADOW_SESSION_ACK_UNKNOWN'
    assert daily(client,f,63).status_code==409
    # Actual EOF ends the holder; this checks loss of the pipe, not API-process crash containment.
    session.child.stdin.close();session.child.wait(timeout=5)
    assert session.child.returncode==0


def test_scheduler_shutdown_failure_still_closes_supervisor(tmp_path,monkeypatch):
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    app=create_app(tmp_path/'fresh-shutdown-fault')
    stop=shadow_runtime.stop_scheduler
    async def failed_shutdown(app):
        await stop(app)
        raise RuntimeError('synthetic scheduler shutdown fault')
    monkeypatch.setattr(shadow_runtime,'stop_scheduler',failed_shutdown)
    with pytest.raises(RuntimeError,match='synthetic scheduler shutdown fault'):
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            f=prepare_session(client,app,monkeypatch);response=daily(client,f,62)
            assert response.status_code==200,response.text
            session=shadow_sessions.get(app.state.var_dir,response.json()['id'])
    assert session.child.poll() is not None
