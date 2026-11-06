import json,threading,subprocess,sys
from fastapi import HTTPException
import pytest
from apps.api import core,queue_clock as qc,artifact_publication as ap,jobs
from scripts.persistent_supervision import candidate_queue_call as call,supervise_job_candidates,start_job_candidates
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.windows_job_supervisor import SupervisorBlocked
from test_windows_job_supervisor import JobDouble
from test_queue_session import bound


def test_supervised_queue_success_stop_and_restart_refusal(tmp_path,monkeypatch):
    with bound(tmp_path) as (root,services):
        ap.init_artifacts(root)
        with qc.candidate_session(services):qc.init_db(root)
        monkeypatch.setitem(jobs.handlers,'synthetic',lambda *_:None)
        queued=call(services,'submit',kind='synthetic',payload={'values':[2,3,5]})
        claimed=call(services,'claim',body={'worker_id':'synthetic-worker'})['job']
        assert claimed['id']==queued['id']
        lease={'worker_id':'synthetic-worker','fence':claimed['fence']}
        assert call(services,'heartbeat',job_id=claimed['id'],body=lease)=={'cancel_requested':False}
        # Deterministic synthetic worker computation, no provider or market input.
        probe=subprocess.run([sys.executable,'-c',
            "import json,sys;p=json.load(sys.stdin);print(json.dumps({'sum':sum(p['values']),'synthetic':True}))"],
            input=json.dumps(claimed['payload']),capture_output=True,text=True,timeout=5,check=True)
        result=json.loads(probe.stdout)
        completed=call(services,'complete',job_id=claimed['id'],body={**lease,'result':result})
        assert completed['status']=='SUCCEEDED' and completed['result']==result
        assert call(services,'get',job_id=claimed['id'])['result']==result
        with core.database(root) as c:
            stored=json.loads(c.execute('SELECT result FROM jobs').fetchone()[0])
            assert stored['publication_ref']
        assert ap.verify_publication(root,stored['publication_ref'])['owner_kind']=='job_result'
        with pytest.raises(HTTPException) as duplicate:call(services,'complete',job_id=claimed['id'],body={**lease,'result':result})
        assert duplicate.value.status_code==409
        before=claimed['attempt'],claimed['fence']
        for s in services:
            # Platform double accounts for termination; not real tree proof.
            api=s.supervisor.api
            def stop(_job,api=api):api.exit=0;api.active=0
            api.terminate_job=stop
        stop=threading.Event();stop.set()
        stopped=supervise_job_candidates(services,stop)
        assert not stopped['recovery_allowed'] and not stopped['tree_exit_proven']
        with pytest.raises(qc.ClockFault):call(services,'submit',kind='synthetic',payload={})
        with core.database(root) as c:
            row=c.execute('SELECT * FROM jobs').fetchone()
            assert (row['attempt'],row['fence'])==before
            with pytest.raises(qc.ClockFault,match='RECOVERY_UNPROVEN'):
                qc.recover_epoch(c,expected_epoch=1,actor='test',reason='restart',evidence={'claimed_exit':True})
        # Reconstructed service cannot reuse durable intent even after observed empty.
        replacement=WorkerServiceCandidate(root,control_directory=tmp_path/'control',role='api',_api=JobDouble())
        try:
            with pytest.raises(FileExistsError):replacement.start('a'*32,r'C:\trusted\python.exe',r'C:\trusted',{})
            assert 'create_suspended' not in replacement.supervisor.api.calls
        finally:replacement.close()


def test_new_owner_cannot_resume_unresolved_task(tmp_path,monkeypatch):
    from apps.api.workbench_writer import RuntimeWriter
    with bound(tmp_path) as (root,services):
        with qc.candidate_session(services):qc.init_db(root)
        monkeypatch.setitem(jobs.handlers,'synthetic',lambda *_:None)
        call(services,'submit',kind='synthetic',payload={})
        claimed=call(services,'claim',body={'worker_id':'old-worker'})['job']
        old_owner=services[0].owner
        # Loss of supervisor handles is not successful termination evidence.
        for service in services:service.close()
    with RuntimeWriter(tmp_path/'control'),RuntimeWriter(root):
        replacement=WorkerServiceCandidate(root,control_directory=tmp_path/'control',role='api',_api=JobDouble())
        try:
            assert replacement.owner!=old_owner
            with pytest.raises(FileExistsError):replacement.start('c'*32,r'C:\trusted\python.exe',r'C:\trusted',{})
            assert 'create_suspended' not in replacement.supervisor.api.calls
            with pytest.raises(HTTPException):qc.require_healthy(root)
            with core.database(root) as c:
                row=c.execute('SELECT * FROM jobs WHERE id=?',(claimed['id'],)).fetchone()
                assert row['status']=='RUNNING' and row['worker']=='old-worker'
                assert row['attempt']==row['fence']==1
                assert qc.read_state(c)['status']=='RECOVERY_REQUIRED'
                with pytest.raises(qc.ClockFault,match='RECOVERY_UNPROVEN'):
                    qc.recover_epoch(c,expected_epoch=1,actor='new-owner',reason='restart',evidence={'exited':True})
        finally:replacement.close()
