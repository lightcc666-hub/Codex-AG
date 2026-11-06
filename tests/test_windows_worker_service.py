import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.windows_worker_service import WorkerServiceCandidate, SupervisorBlocked
from test_windows_job_supervisor import JobDouble

KEY='a'*32

def start(service, key=KEY):
    return service.start(key, r'C:\trusted\python.exe', r'C:\trusted', {'ASHARE_WORKER_TOKEN':'synthetic-only'})

def test_worker_command_journal_duplicate_and_tree_exit(tmp_path):
    api=JobDouble();original=api.create_suspended
    def capture(exe,args,cwd,env):
        assert args==['-m','services.worker.main']
        assert env['ASHARE_JOB_CANDIDATE']=='1'
        assert env['ASHARE_VAR_DIR']==str(tmp_path)
        return original(exe,args,cwd,env)
    api.create_suspended=capture
    with RuntimeWriter(tmp_path):
        s=WorkerServiceCandidate(tmp_path,_api=api)
        with ThreadPoolExecutor(2) as pool: results=list(pool.map(lambda _:start(s),range(2)))
        assert results[0]==results[1] and api.calls.count('create_suspended')==1
        with pytest.raises(SupervisorBlocked,match='CONFLICT'):start(s,'b'*32)
        assert s.supervisor.state=='RUNNING'
        api.exit=0;api.total=2
        assert s.poll()['state']=='RUNNING'
        api.active=0
        assert s.poll()['state']=='JOB_EMPTY_OBSERVED'
        records=[json.loads(p.read_text()) for p in s.directory.glob('*-*.json') if p.name!='service-intent.json']
        assert len(records)==3
        assert all(r['receipt']['owner_session']==s.owner for r in records)
        assert 'synthetic-only' not in ''.join(p.read_text() for p in s.directory.glob('*.json'))
        s.close()
        other=WorkerServiceCandidate(tmp_path,_api=JobDouble())
        with pytest.raises(FileExistsError):start(other)
        assert not other.supervisor.api.calls

@pytest.mark.parametrize('failure',['create_job','assign','resume'])
def test_failed_start_retry_and_restart_blocked(tmp_path,failure):
    with RuntimeWriter(tmp_path):
        api=JobDouble()
        def fail(*args):raise OSError('synthetic failure')
        setattr(api,failure,fail)
        service=WorkerServiceCandidate(tmp_path,_api=api)
        with pytest.raises(OSError):start(service)
        with pytest.raises(SupervisorBlocked,match='UNKNOWN'):start(service)
    with RuntimeWriter(tmp_path):
        api2=JobDouble();new=WorkerServiceCandidate(tmp_path,_api=api2)
        with pytest.raises(FileExistsError):start(new)
        assert not api2.calls


def test_owner_loss_closes_job_without_exit_evidence(tmp_path):
    owner=RuntimeWriter(tmp_path);api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
    owner.close()
    with pytest.raises(Exception):s.poll()
    assert 10 in api.closed and s.supervisor.state=='CLOSED_EXIT_UNPROVEN'
    assert s.journal.sequence==2


def test_cancel_and_abnormal_supervisor_close_no_recovery(tmp_path):
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
        assert s.cancel()['state']=='CANCELLING'
        assert s.close()['recovery_allowed'] is False
        assert s.journal.sequence==2
        with pytest.raises(SupervisorBlocked,match='UNKNOWN'):start(s)


def test_native_and_unowned_start_rejected(tmp_path):
    with pytest.raises(SupervisorBlocked):WorkerServiceCandidate(tmp_path)
    with pytest.raises(SupervisorBlocked,match='OWNER_REQUIRED'):WorkerServiceCandidate(tmp_path,_api=JobDouble())
    assert not (tmp_path/'windows-worker-candidate').exists()


def test_actual_worker_entry_rejects_candidate_before_runtime(tmp_path):
    result=subprocess.run([sys.executable,'-m','services.worker.main','--once'],
        env={**os.environ,'ASHARE_JOB_CANDIDATE':'1','ASHARE_VAR_DIR':str(tmp_path/'unused')},
        capture_output=True,text=True,timeout=10)
    assert result.returncode!=0 and 'WINDOWS_JOB_WORKER_NOT_VALIDATED' in result.stderr
    assert not (tmp_path/'unused').exists()


def test_supervision_loop_cancel_waits_and_closes_handles(tmp_path):
    import threading
    api=JobDouble()
    def terminate(_):api.exit=1;api.active=0
    api.terminate_job=terminate
    with RuntimeWriter(tmp_path):
        s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
        stop=threading.Event();stop.set()
        result=s.serve(stop,interval=.01)
        assert result['observation']['state']=='JOB_EMPTY_OBSERVED'
        assert result['cleanup']['state']=='OBSERVED_EMPTY'
        assert set(api.closed)=={10,20,30} and not result['recovery_allowed']


def test_supervision_exception_closes_without_proof(tmp_path):
    class BrokenStop:
        def is_set(self):raise KeyboardInterrupt()
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
        with pytest.raises(KeyboardInterrupt):s.serve(BrokenStop())
        assert set(api.closed)=={10,20,30} and s.journal.sequence==2
        assert s.supervisor.state=='CLOSED_EXIT_UNPROVEN'
