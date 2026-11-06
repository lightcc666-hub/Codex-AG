"""Actual managed API + live supervisor + real synthetic worker; no DB backups."""
from contextlib import contextmanager
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sys
import uuid
import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_compute,shadow_sessions,shadow_retry,shadow_runtime
from apps.api.core import database,digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests.test_shadow_live_session import prepare_session
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok,post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Only Linux live synthetic retry verified')


@pytest.fixture
def managed(tmp_path,monkeypatch):
    owner=RuntimeWriter(tmp_path/'runtime')
    try:
        app=create_app(tmp_path/'runtime')
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            yield client,app,prepare_session(client,app,monkeypatch)
    finally:owner.close()


@contextmanager
def failing_worker(monkeypatch,tmp_path,*,crash=False):
    repo=Path(__file__).resolve().parents[1]
    worker=tmp_path/('crash-worker.py' if crash else 'failed-worker.py')
    worker.write_text('import sys,os\nsys.path.insert(0,sys.argv[1])\nfrom apps.api import shadow_compute,shadow_engine\ndef fail(**kwargs):\n'+
                     ('    os._exit(7)\n' if crash else "    raise OSError('explicit synthetic test fault')\n")+
                     'shadow_engine.advance_shadow=fail\nshadow_compute.worker()\n')
    supervisor=tmp_path/('crash-supervisor.py' if crash else 'failed-supervisor.py')
    supervisor.write_text('''import sys,subprocess
sys.path.insert(0,sys.argv[1])
from apps.api import shadow_compute
spawn=subprocess.Popen
def wrapped(command,**kwargs):
    assert command[-1]=='--worker'
    return spawn([sys.executable,'-I','-B',sys.argv[2],sys.argv[1]],**kwargs)
shadow_compute.subprocess.Popen=wrapped
shadow_compute.supervised_worker(persistent=True)
''')
    popen=shadow_compute.subprocess.Popen
    def spawn(command,**kwargs):
        assert command[-1]=='--session-supervisor'
        return popen([sys.executable,'-I','-B',str(supervisor),str(repo),str(worker)],**kwargs)
    with monkeypatch.context() as m:
        m.setattr(shadow_compute.subprocess,'Popen',spawn)
        yield


def fail_day(managed,monkeypatch,tmp_path,index=62):
    client,app,f=managed
    original=shadow_retry.persist_failure
    def diagnosed(*args,**kwargs):
        try:return original(*args,**kwargs)
        except BaseException:
            import traceback
            (tmp_path/'failure-anchor-error.txt').write_text(traceback.format_exc())
            raise
    with monkeypatch.context() as m:
        m.setattr(shadow_retry,'persist_failure',diagnosed)
        with failing_worker(monkeypatch,tmp_path):response=daily(client,f,index)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='SHADOW_COMPUTE_FAILED_VERIFIED',response.text
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(f['strategy']['id'],f['dates'][index])).fetchone()
    session=shadow_sessions.get(app.state.var_dir,row['id'])
    assert session.state=='FAILURE_CHECKPOINTED' and session.child.poll() is None
    return row['id'],session


def preview(client,run):
    r=client.get('/api/v1/shadow-runs/'+run+'/recovery-preview')
    assert r.status_code==200,r.text
    assert r.json()['status']=='READY_FOR_EXPLICIT_RETRY'
    return r.json()


def body(preview):return {'reason':'所有者确认：只重试本次已确认失败的合成输入','expected_preview_sha256':preview['preview_sha256']}


def test_api_explicit_retry_preserves_prefix_exact_input_and_counts(managed,monkeypatch,tmp_path):
    client,app,f=managed
    assert daily(client,f,62).status_code==200
    prefix=daily(client,f,63).json()['result']['canonical_ledger'];assert prefix
    run,old=fail_day(managed,monkeypatch,tmp_path,64)
    old_input=digest(old.input_payload);p=preview(client,run)
    assert p['real_forward_days']==0 and not p['arbitrary_rollback_proven']
    assert client.get('/api/v1/shadow-runs/'+run+'/supervisor').status_code==409
    assert preview(client,run)==p # ordinary status read cannot poison known failure
    assert daily(client,f,65).status_code==409
    path='/api/v1/shadow-runs/'+run+'/retry';payload=body(p);headers={'Idempotency-Key':str(uuid.uuid4())}
    response=client.post(path,json=payload,headers=headers)
    assert response.status_code==200,response.text
    value=response.json();assert value['id']==run and value['fence']==2 and value['status']=='COMPLETED'
    assert value['retry_history'][0]['content']['blocked_reason']=='SHADOW_COMPUTE_FAILED_VERIFIED'
    assert digest(shadow_sessions.get(app.state.var_dir,run).input_payload)==old_input
    assert value['result']['canonical_ledger'][:len(prefix)]==prefix
    assert old.state=='CLOSED' and old.child.poll() is not None
    again=client.post(path,json=payload,headers=headers)
    assert again.json()==value and again.headers['X-Idempotent-Replay']=='true'
    assert post(client,'/shadow-runs/'+run+'/retry',payload).status_code==409
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='SYNTHETIC_RETRY_AUTHORIZED'").fetchone()[0]==1
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==3
        shadow_runtime.check_history(c,f['account']['id'])
    later=daily(client,f,65);assert later.status_code==200,later.text
    result=later.json()['result'];assert len(result['canonical_fills'])==len({v['fill_id'] for v in result['canonical_fills']})
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    (tmp_path/'retry-proof.json').write_text(json.dumps({'preview':p,'run':value,'review':review},ensure_ascii=False,indent=2))


def test_owner_preview_and_concurrent_once_only(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path)
    p=preview(client,run);payload=body(p);path='/shadow-runs/'+run+'/retry'
    for role in ('viewer','researcher'):
        assert post(client,path,payload,app,role).status_code==403
    assert post(client,path,{**payload,'expected_preview_sha256':'0'*64}).status_code==409
    assert preview(client,run)==p
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:post(client,path,payload),range(2)))
    assert sorted(r.status_code for r in results)==[200,409],[r.text for r in results]
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT fence,status FROM shadow_daily_runs').fetchone()[:]==(2,'COMPLETED')
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==1


@pytest.mark.parametrize('fault',['account_changed','missing_history','supervisor_died','owner_changed','binding_tampered','payload_changed'])
def test_observed_evidence_failure_latches_even_after_restoration(managed,monkeypatch,tmp_path,fault):
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    with monkeypatch.context() as m:
        if fault=='account_changed':
            with database(app.state.var_dir) as c:
                old=c.execute('SELECT reason FROM shadow_accounts WHERE id=?',(f['account']['id'],)).fetchone()[0]
                c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',('synthetic fault',f['account']['id']))
        elif fault=='missing_history':
            # Corrupt only one small field in this NEW fixture, preserving original
            # scalar in memory; no file copy, DB backup, or old-data modification.
            with database(app.state.var_dir) as c:
                old=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
                c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',('not-json',f['strategy']['id']))
        elif fault=='supervisor_died':session.child.kill();session.child.wait(timeout=3)
        elif fault=='owner_changed':m.setattr(shadow_runtime,'_PROCESS_SESSION','different-process-session')
        elif fault=='binding_tampered':
            old=session.binding.copy();session.binding['fence']+=1
        else:
            old=session.input_payload['server_decision_at'];session.input_payload['server_decision_at']='2020-01-01T00:00:00+00:00'
        assert client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').status_code>=400
        assert session.state=='UNKNOWN'
    if fault in ('account_changed','missing_history'):
        with database(app.state.var_dir) as c:
            if fault=='account_changed':c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?',(old,f['account']['id']))
            else:c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(old,f['strategy']['id']))
    elif fault=='binding_tampered':session.binding.clear();session.binding.update(old)
    elif fault=='payload_changed':session.input_payload['server_decision_at']=old
    assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']
    assert post(client,'/shadow-runs/'+run+'/retry',body(p)).status_code==409
    assert daily(client,f,63).status_code==409


@pytest.mark.parametrize('phase',['FAILURE_PREPARE','FAILURE_COMMIT','RETRY_PREPARE','RETRY_COMMIT','RETRY_SEAL','COMMIT'])
def test_lost_control_reply_never_reauthorizes(managed,monkeypatch,tmp_path,phase):
    client,app,f=managed
    if not phase.startswith('FAILURE_'):run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    rpc=shadow_sessions.Session.rpc
    def lose(self,op,**fields):
        result=rpc(self,op,**fields)
        if op==phase:raise OSError('synthetic lost control response')
        return result
    with monkeypatch.context() as m:
        m.setattr(shadow_sessions.Session,'rpc',lose)
        if phase.startswith('FAILURE_'):
            with failing_worker(monkeypatch,tmp_path):response=daily(client,f,62)
            with database(app.state.var_dir) as c:run=c.execute('SELECT id FROM shadow_daily_runs').fetchone()[0]
        else:response=post(client,'/shadow-runs/'+run+'/retry',body(p))
        assert response.status_code>=400,response.text
    current=shadow_sessions.get(app.state.var_dir,run);assert current.state=='UNKNOWN'
    denied=client.get('/api/v1/shadow-runs/'+run+'/recovery-preview')
    assert denied.status_code==200 and not denied.json()['recovery_allowed']
    assert daily(client,f,63).status_code==409
    with database(app.state.var_dir) as c:
        n=c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]
        assert n==(1 if phase=='COMMIT' else 0)


def test_authorized_low_disk_early_return_keeps_unresolved(managed,monkeypatch,tmp_path):
    from collections import namedtuple
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    with monkeypatch.context() as m:
        m.setattr(shadow_runtime.shutil,'disk_usage',lambda _:namedtuple('disk','total used free')(100000000,100000000,0))
        response=post(client,'/shadow-runs/'+run+'/retry',body(p))
    assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT status,fence FROM shadow_daily_runs').fetchone()[:]==('RETRY_AUTHORIZED',2)
    assert session.state=='UNKNOWN'
    assert post(client,'/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'disk restored'}).status_code==409
    assert post(client,'/shadow-accounts/'+f['account']['id']+'/schedule',{'enabled':True,'reason':'no bypass'}).status_code==409
    assert post(client,'/shadow-strategies',f['config']).status_code==409
    assert post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][63],'reason':'no bypass'}).status_code==409
    ok(client,'/shadow-runs/'+run+'/supervisor/close',{'reason':'explicit close without recovery'})
    assert daily(client,f,62).json()['status']=='RETRY_AUTHORIZED'
    assert daily(client,f,63).status_code==409
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'retain synthetic unresolved task'})
    from apps.api.paper_recovery_bundle import export_bundle
    with pytest.raises(ValueError,match='INFLIGHT_RUN_BLOCKS_EXPORT'):export_bundle(app.state.var_dir,f['strategy']['id'])


def test_abrupt_worker_exit_is_unknown_and_old_unmanaged_mode_stays_closed(managed,monkeypatch,tmp_path):
    client,app,f=managed
    with failing_worker(monkeypatch,tmp_path,crash=True):response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:run=c.execute('SELECT id FROM shadow_daily_runs').fetchone()[0]
    assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']
    assert post(client,'/shadow-runs/'+run+'/retry',{'reason':'no exit receipt','expected_preview_sha256':'0'*64}).status_code==409


def test_unmanaged_failure_never_gets_retry_contract(client,app,monkeypatch,tmp_path):
    f=prepare_session(client,app,monkeypatch)
    with failing_worker(monkeypatch,tmp_path):response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:run=c.execute('SELECT id FROM shadow_daily_runs').fetchone()[0]
    session=shadow_sessions.get(app.state.var_dir,run)
    assert 'retry_contract' not in session.binding and session.state=='UNKNOWN'
    assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']


def test_http_response_loss_queries_result_without_rerunning(managed,monkeypatch,tmp_path):
    from apps.api import response_payloads
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    path='/api/v1/shadow-runs/'+run+'/retry';payload=body(p);headers={'Idempotency-Key':str(uuid.uuid4())}
    stage=response_payloads.stage_payload
    def lost(var,kind,scope,value):
        if kind=='api_response' and value.get('body',{}).get('retry_authorization'):raise OSError('synthetic response persistence failure')
        return stage(var,kind,scope,value)
    with monkeypatch.context() as m:
        m.setattr(response_payloads,'stage_payload',lost)
        assert client.post(path,json=payload,headers=headers).status_code==500
    response=client.post(path,json=payload,headers=headers)
    assert response.status_code==409 and response.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
    assert post(client,'/shadow-runs/'+run+'/retry',payload).status_code==409
    rows=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(rows)==1 and rows[0]['status']=='COMPLETED' and rows[0]['fence']==2
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==1


@pytest.mark.parametrize('phase',['before_go','before_publication'])
def test_original_supervisor_death_blocks_retried_commit(managed,monkeypatch,tmp_path,phase):
    client,app,f=managed;run,old=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    original=shadow_compute.execute
    def interrupted(operation,payload,binding,started,**kwargs):
        def bound(evidence):
            old.child.kill();old.child.wait(timeout=3)
            return started(evidence)
        result=original(operation,payload,binding,bound if phase=='before_go' else started,**kwargs)
        if phase=='before_publication':old.child.kill();old.child.wait(timeout=3)
        return result
    with monkeypatch.context() as m:
        m.setattr(shadow_compute,'execute',interrupted)
        response=post(client,'/shadow-runs/'+run+'/retry',body(p))
    assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT status,fence FROM shadow_daily_runs').fetchone()[:]==('RUNNING',2)
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0
    assert daily(client,f,63).status_code==409


def test_second_writer_is_refused_by_real_kernel_lock(managed,tmp_path):
    import subprocess
    client,app,f=managed
    repo=Path(__file__).resolve().parents[1]
    code='''import sys,errno
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
try:
    owner=RuntimeWriter(sys.argv[2])
except BlockingIOError as e:
    assert e.errno in (errno.EAGAIN,errno.EACCES)
    print('KERNEL_LOCK_HELD');sys.exit(0)
owner.close();sys.exit(9)
'''
    result=subprocess.run([sys.executable,'-I','-B','-c',code,str(repo),str(app.state.var_dir)],
                          capture_output=True,text=True,timeout=5,env={'PYTHONIOENCODING':'utf-8'})
    assert result.returncode==0 and result.stdout.strip()=='KERNEL_LOCK_HELD',result.stdout+result.stderr


def test_database_replacement_is_not_adopted(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    path=app.state.var_dir/'business.sqlite'
    path.rename(app.state.var_dir/'retained-synthetic-original.sqlite')
    path.write_bytes(b'new unrelated synthetic replacement')
    # No copy/backup; both newly-created test files stay in the isolated evidence dir.
    with pytest.raises(Exception):session.owner()
    assert session.state=='UNKNOWN' and session.storage.uncertain
    response=post(client,'/shadow-runs/'+run+'/retry',body(p))
    assert response.status_code>=400
    assert path.read_bytes()==b'new unrelated synthetic replacement'


@pytest.mark.parametrize('kind',['FAILURE','RETRY'])
@pytest.mark.parametrize('committed',[False,True])
def test_sqlite_commit_error_never_becomes_retry_evidence(managed,monkeypatch,tmp_path,kind,committed):
    from apps.api import workbench_writer
    import sqlite3
    client,app,f=managed
    if kind=='RETRY':run,session=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    prepare=shadow_retry.control_prepare;commit=workbench_writer.OwnerConnection.commit;target=[]
    def prepared(session,c,operation,stage):
        prepare(session,c,operation,stage)
        if operation==kind:target.append(c)
    def uncertain(self):
        if target and self is target[0]:
            target.clear()
            if committed:commit(self)
            raise sqlite3.OperationalError('synthetic commit result unavailable')
        return commit(self)
    with monkeypatch.context() as m:
        m.setattr(shadow_retry,'control_prepare',prepared)
        m.setattr(workbench_writer.OwnerConnection,'commit',uncertain)
        if kind=='FAILURE':
            with failing_worker(monkeypatch,tmp_path):response=daily(client,f,62)
            with database(app.state.var_dir) as c:run=c.execute('SELECT id FROM shadow_daily_runs').fetchone()[0]
        else:response=post(client,'/shadow-runs/'+run+'/retry',body(p))
        assert response.status_code>=400
    session=shadow_sessions.get(app.state.var_dir,run);assert session.state=='UNKNOWN'
    assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']
    assert daily(client,f,63).status_code==409
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT status,fence FROM shadow_daily_runs').fetchone()
        assert row[:]==(('RETRY_AUTHORIZED',2) if kind=='RETRY' and committed else ('RUNNING',1))
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0


def test_failed_retry_cannot_receive_a_second_authorization(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,old=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    with failing_worker(monkeypatch,tmp_path):response=post(client,'/shadow-runs/'+run+'/retry',body(p))
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    current=shadow_sessions.get(app.state.var_dir,run)
    assert current.state=='UNKNOWN' and 'retry_contract' not in current.binding
    assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']
    assert post(client,'/shadow-runs/'+run+'/retry',body(p)).status_code==409
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT fence,status FROM shadow_daily_runs').fetchone()[:]==(2,'RUNNING')
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='SYNTHETIC_RETRY_AUTHORIZED'").fetchone()[0]==1


def test_old_fence_response_cannot_publish_retry(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,old=fail_day(managed,monkeypatch,tmp_path);p=preview(client,run)
    receive=shadow_compute._receive
    def stale(*args):
        value=receive(*args)
        if value.get('state')=='RESULT':value['binding']['fence']=old.binding['fence']
        return value
    with monkeypatch.context() as m:
        m.setattr(shadow_compute,'_receive',stale)
        response=post(client,'/shadow-runs/'+run+'/retry',body(p))
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT fence,status FROM shadow_daily_runs').fetchone()[:]==(2,'RUNNING')
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]==0
