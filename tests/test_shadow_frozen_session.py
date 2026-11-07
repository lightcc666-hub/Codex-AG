"""Real Linux managed API/supervisor chain, only self-authored synthetic inputs."""
import json
import subprocess
import sys
import uuid
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_sessions
from apps.api.core import database, digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests import test_shadow_explicit_retry as existing
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post
from tests.test_shadow_inputs import table_counts

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux managed synthetic sessions only')

@pytest.fixture
def managed(tmp_path, monkeypatch):
    owner=RuntimeWriter(tmp_path/'runtime')
    try:
        app=create_app(tmp_path/'runtime')
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            f=existing.prepare_session(client,app,monkeypatch)
            f['config'].update(input_capture='FROZEN_V1',compute_mode='SESSION_SYNTHETIC')
            f['strategy']=ok(client,'/shadow-strategies',f['config'])
            ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
            class Managed(tuple):pass
            value=Managed((client,app,f));value.owner=owner
            yield value
    finally:owner.close()


def test_frozen_one_retry_exact_bytes_prefix_and_duplicate(managed,monkeypatch,tmp_path):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    prefix=first.json()['result']['canonical_ledger']
    run,old=existing.fail_day(managed,monkeypatch,tmp_path,63)
    p=existing.preview(client,run);assert p['input_capture']=='FROZEN_V1'
    path='/api/v1/shadow-runs/'+run+'/retry';body=existing.body(p);headers={'Idempotency-Key':str(uuid.uuid4())}
    reply=client.post(path,json=body,headers=headers);assert reply.status_code==200,reply.text
    value=reply.json();assert value['fence']==2 and value['status']=='COMPLETED'
    assert value['decision_input_ref']!=p['decision_input_ref']
    assert value['result']['canonical_ledger'][:len(prefix)]==prefix
    assert value['compute_process']['process_scope']['kernel_observation']=='ECHILD'
    assert old.state=='CLOSED' and old.child.poll() is not None
    with database(app.state.var_dir) as c:
        bindings=c.execute(f'SELECT * FROM {inputs.BINDINGS} WHERE run_id=? ORDER BY fence',(run,)).fetchall()
        assert len(bindings)==2 and bindings[0]['blob_sha']==bindings[1]['blob_sha']
        env=inputs.decode(bindings[1]['envelope'])
        assert env['source_ref']==p['decision_input_ref'] and env['retry_authorization_sha256']==digest(value['retry_authorization'])
        assert c.execute(f'SELECT ref FROM {inputs.COMMITS} WHERE run_id=?',(run,)).fetchone()[0]==value['decision_input_ref']
        runtime.check_history(c,f['account']['id'])
    assert client.post(path,json=body,headers=headers).json()==value
    assert post(client,'/shadow-runs/'+run+'/retry',body).status_code==409
    assert daily(client,f,64).status_code==200
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    # Cached retry acknowledgements must still check their original archive.
    with database(app.state.var_dir) as c:
        c.execute(f'DROP TRIGGER {inputs.BINDINGS}_no_update')
    assert client.post(path,json=body,headers=headers).status_code==409


def test_frozen_concurrent_owner_once(managed,monkeypatch,tmp_path):
    existing.test_owner_preview_and_concurrent_once_only(managed,monkeypatch,tmp_path)
    assert table_counts(managed[1].state.var_dir)==(1,2,1)


@pytest.mark.parametrize('committed',[False,True])
def test_frozen_authorization_commit_uncertainty(managed,monkeypatch,tmp_path,committed):
    existing.test_sqlite_commit_error_never_becomes_retry_evidence(managed,monkeypatch,tmp_path,'RETRY',committed)
    assert table_counts(managed[1].state.var_dir)==(1,2 if committed else 1,0)


@pytest.mark.parametrize('phase',['RETRY_COMMIT','COMMIT'])
def test_frozen_lost_supervisor_ack(managed,monkeypatch,tmp_path,phase):
    existing.test_lost_control_reply_never_reauthorizes(managed,monkeypatch,tmp_path,phase)


def test_frozen_http_response_lost(managed,monkeypatch,tmp_path):
    existing.test_http_response_loss_queries_result_without_rerunning(managed,monkeypatch,tmp_path)
    assert table_counts(managed[1].state.var_dir)==(1,2,1)


def test_frozen_abrupt_worker_exit_stays_unknown(managed,monkeypatch,tmp_path):
    existing.test_abrupt_worker_exit_is_unknown_and_old_unmanaged_mode_stays_closed(managed,monkeypatch,tmp_path)
    assert table_counts(managed[1].state.var_dir)==(1,1,0)


@pytest.mark.parametrize('fault',['archive_bytes','old_ref','supervisor_died'])
def test_frozen_changed_evidence_latches_unknown(managed,monkeypatch,tmp_path,fault):
    client,app,f=managed;run,old=existing.fail_day(managed,monkeypatch,tmp_path)
    p=existing.preview(client,run)
    if fault=='supervisor_died':old.child.kill();old.child.wait(timeout=3)
    else:
        with database(app.state.var_dir) as c:
            if fault=='archive_bytes':
                trigger=inputs.BLOBS+'_no_update'
                c.execute('DROP TRIGGER '+trigger)
                c.execute(f'UPDATE {inputs.BLOBS} SET content=?',(b'{}',))
                c.execute(inputs.DDL[trigger])
            else:
                row=c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
                data=json.loads(row[0]);data['decision_input_ref']='sdi_'+'0'*64
                c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(data),run))
    preview=client.get('/api/v1/shadow-runs/'+run+'/recovery-preview')
    expected={'archive_bytes':'SHADOW_INPUT_BYTES','old_ref':'SHADOW_INPUT_MISSING','supervisor_died':'SHADOW_SESSION_EXITED'}[fault]
    assert preview.status_code==409 and preview.json()['error']['code']==expected,preview.text
    assert old.state=='UNKNOWN'
    assert post(client,'/shadow-runs/'+run+'/retry',existing.body(p)).status_code==409
    assert table_counts(app.state.var_dir)==(1,1,0)


def test_frozen_reopened_api_does_not_rehydrate_authority(managed,monkeypatch,tmp_path):
    client,app,f=managed;run,old=existing.fail_day(managed,monkeypatch,tmp_path)
    existing.preview(client,run)
    # Close the original application/supervisor and then prove refusal in a
    # separate process, not a fake Windows restart or a replacement owner token.
    client.__exit__(None,None,None)
    code="""import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  p=c.get('/api/v1/shadow-runs/'+sys.argv[3]+'/recovery-preview')
  assert p.status_code==200 and not p.json()['recovery_allowed'],p.text
  r=c.post('/api/v1/shadow-runs/'+sys.argv[3]+'/retry',json={'reason':'restart cannot authorize','expected_preview_sha256':'0'*64},headers={'Idempotency-Key':'restart-refusal'})
  assert r.status_code==409,r.text
  from apps.api.core import database
  from apps.api import shadow_inputs as inputs
  with database(Path(sys.argv[2])) as db:
   assert tuple(db.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in (inputs.BLOBS,inputs.BINDINGS,inputs.COMMITS))==(1,1,0)
   assert db.execute('SELECT status,fence FROM shadow_daily_runs').fetchone()[:]==('RUNNING',1)
  print('RESTART_BLOCKED')
"""
    # Release the fixture writer after the app has closed its sessions.
    # Owner release is explicit through the fixture's retained handle below.
    managed.owner.close()
    result=subprocess.run([sys.executable,'-I','-B','-c',code,str(Path(__file__).resolve().parents[1]),str(app.state.var_dir),run],capture_output=True,text=True,timeout=15)
    assert result.returncode==0 and 'RESTART_BLOCKED' in result.stdout,result.stdout+result.stderr


@pytest.mark.parametrize('uncertain',[False,True])
def test_frozen_actual_double_fork_failure_scope(managed,monkeypatch,tmp_path,uncertain):
    client,app,f=managed
    with existing.failing_worker(monkeypatch,tmp_path):
        worker=tmp_path/'failed-worker.py'
        code=worker.read_text().replace("    raise OSError('explicit synthetic test fault')", """    import time
    child=os.fork()
    if child==0:
        os.setsid()
        if os.fork()==0:
            time.sleep(2);os._exit(0)
        os._exit(0)
    os.waitpid(child,0)
    raise OSError('explicit synthetic test fault')""")
        worker.write_text(code)
        if uncertain:
            supervisor=tmp_path/'failed-supervisor.py'
            supervisor.write_text(supervisor.read_text().replace('shadow_compute.supervised_worker(persistent=True)',
                'from apps.api import shadow_process_scope\noriginal=shadow_process_scope.reap_descendants\nshadow_process_scope.reap_descendants=lambda:original(budget=0)\ntry:shadow_compute.supervised_worker(persistent=True)\nfinally:\n shadow_process_scope.reap_descendants=original\n original()'))
        response=daily(client,f,62)
    assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:row=c.execute('SELECT * FROM shadow_daily_runs').fetchone()
    run=row['id'];session=shadow_sessions.get(app.state.var_dir,run)
    if uncertain:
        assert response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
        assert not client.get('/api/v1/shadow-runs/'+run+'/recovery-preview').json()['recovery_allowed']
        assert table_counts(app.state.var_dir)==(1,1,0)
    else:
        assert session.state=='FAILURE_CHECKPOINTED'
        scope=session.failure_receipt['process_scope']
        assert scope['local_descendants_empty'] and scope['kernel_observation']=='ECHILD'
        assert scope['signalled_pids'] and scope['reaped'] and not scope['tree_exit_proven']
        p=existing.preview(client,run)
        reply=post(client,'/shadow-runs/'+run+'/retry',existing.body(p))
        assert reply.status_code==200,reply.text
        assert table_counts(app.state.var_dir)==(1,2,1)


def test_frozen_session_gap_failure_and_nonbackfill_rejected(managed,monkeypatch,tmp_path):
    client,app,f=managed
    account=ok(client,'/shadow-accounts',{'name':'synthetic only','mode':'SYNTHETIC_SHADOW','initial_cash':'100000'})
    reply=post(client,'/shadow-strategies',{**f['config'],'account_id':account['id']})
    assert reply.status_code==409 and reply.json()['error']['code']=='SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    assert daily(client,f,62).status_code==200
    # One normal gap is actually computed/archived before a later gap fails.
    successful=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][63],'reason':'synthetic missing day'})
    assert successful.status_code==200,successful.text
    with existing.failing_worker(monkeypatch,tmp_path):
        worker=tmp_path/'failed-worker.py'
        worker.write_text(worker.read_text().replace('shadow_engine.advance_shadow=fail','shadow_engine.recover_missing_session=fail'))
        reply=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][64],'reason':'synthetic failed gap'})
    assert reply.status_code==409 and reply.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED',reply.text
    with database(app.state.var_dir) as c:
        row=c.execute("SELECT * FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()
        assert row['trade_date']==f['dates'][64] and json.loads(row['content'])['input_operation']=='gap'
    session=shadow_sessions.get(app.state.var_dir,row['id'])
    assert 'retry_contract' not in session.binding and session.state=='UNKNOWN'
    assert not client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()['recovery_allowed']
    assert table_counts(app.state.var_dir)==(3,3,2)
