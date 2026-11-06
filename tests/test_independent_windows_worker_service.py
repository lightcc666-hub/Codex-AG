"""Independent worker-service boundary probes; explicit platform doubles only."""
import os
from pathlib import Path
import pytest
from apps.api.workbench_writer import RuntimeWriter
from apps.api import process_start_gate as gate
from scripts.windows_worker_service import WorkerServiceCandidate,SupervisorBlocked
from test_windows_job_supervisor import JobDouble

KEY='a'*32

def start(s,key=KEY,env=None):
    return s.start(key,r'C:\trusted\python.exe',r'C:\trusted',{'ASHARE_WORKER_TOKEN':'synthetic-secret'} if env is None else env)

@pytest.mark.parametrize('bad',['request_id','pipe_nonce','candidate_flag'])
def test_invalid_later_start_does_not_terminate_original(tmp_path,bad):
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);original=start(s)
        try:
            with pytest.raises(SupervisorBlocked):
                if bad=='request_id':start(s,key='invalid')
                elif bad=='pipe_nonce':start(s,env={'ASHARE_PREEXEC_NONCE':'x'})
                else:start(s,env={'ashare_job_candidate':'1'})
            assert s.supervisor.state=='RUNNING'
            assert 'terminate_root' not in api.calls and 'terminate_job' not in api.calls
            assert start(s)==original
        finally:s.close()

@pytest.mark.parametrize('fail_index',[1,2])
def test_service_intent_file_or_directory_fsync_failure_never_creates_child(tmp_path,monkeypatch,fail_index):
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);original=os.fsync;calls=[]
        def fsync(fd):
            calls.append(fd)
            if len(calls)==fail_index:raise OSError('synthetic intent durability failure')
            original(fd)
        monkeypatch.setattr(os,'fsync',fsync)
        with pytest.raises(OSError):start(s)
        assert 'create_job' not in api.calls and 'create_suspended' not in api.calls
        with pytest.raises(SupervisorBlocked,match='UNKNOWN'):start(s)
        assert 'synthetic-secret' not in ''.join(p.read_text() for p in s.directory.glob('*.json'))


def test_symlink_intent_never_touches_target_or_starts(tmp_path):
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);outside=tmp_path/'missing'
        (s.directory/'service-intent.json').symlink_to(outside)
        with pytest.raises(FileExistsError):start(s)
        assert not outside.exists() and api.calls==[]


def test_owner_reacquisition_cannot_restart_old_service(tmp_path):
    owner=RuntimeWriter(tmp_path);api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s);owner.close()
    with RuntimeWriter(tmp_path):
        with pytest.raises(SupervisorBlocked,match='OWNER_CHANGED'):start(s)
        assert 'terminate_root' in api.calls and 'terminate_job' in api.calls
        assert api.calls.count('create_suspended')==1

@pytest.mark.parametrize('flag',['','0','1'])
def test_candidate_environment_never_reuses_prior_gate_binding(monkeypatch,flag):
    monkeypatch.setenv('ASHARE_JOB_CANDIDATE',flag)
    monkeypatch.setattr(gate,'_binding',{'pid':os.getpid(),'receipt_id':'prior'})
    with pytest.raises(RuntimeError,match='WINDOWS_JOB_WORKER_NOT_VALIDATED'):gate.await_start('worker')


def test_serve_stop_waits_for_empty_and_cleans_without_recovery(tmp_path,monkeypatch):
    import threading
    from scripts import windows_worker_service as module
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
        stop=threading.Event();stop.set();waits=[]
        def wait(_):
            waits.append(1)
            assert s.journal.sequence==2
            api.exit=0;api.active=0
        monkeypatch.setattr(module.time,'sleep',wait)
        result=s.serve(stop)
        assert len(waits)==1 and result['observation']['state']=='JOB_EMPTY_OBSERVED'
        assert result['recovery_allowed'] is False and set(api.closed)=={10,20,30}
        assert api.calls.count('create_suspended')==1 and api.calls.count('terminate_job')==1


def test_serve_poll_failure_cleans_without_empty_receipt(tmp_path):
    import threading
    with RuntimeWriter(tmp_path):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path,_api=api);start(s)
        def fail(*args):raise OSError('synthetic poll failure')
        api.accounting=fail
        with pytest.raises(OSError):s.serve(threading.Event())
        assert set(api.closed)=={10,20,30} and s.journal.sequence==2
        assert s.failed is True and s.serving is False
