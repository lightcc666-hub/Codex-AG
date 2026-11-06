import threading
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.windows_job_supervisor import SupervisorBlocked
from scripts.persistent_supervision import supervise_job_candidates
from test_windows_job_supervisor import JobDouble


def pair(tmp_path):
    services=[];apis=[]
    for role in ('api','worker'):
        api=JobDouble();s=WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=role,_api=api)
        s.start(('a' if role=='api' else 'b')*32,r'C:\trusted\python.exe',r'C:\trusted',{})
        services.append(s);apis.append(api)
    return services,apis


def test_hold_both_jobs_until_last_descendant_exits(tmp_path,monkeypatch):
    from scripts import persistent_supervision as module
    with RuntimeWriter(tmp_path/'control'):
        services,apis=pair(tmp_path)
        # API root exited, but a PDF parser descendant remains alive.
        apis[0].exit=0;apis[0].total=2;apis[0].active=1
        waits=[]
        def tick(_):
            waits.append(1)
            assert not any(a.closed for a in apis)
            assert 'terminate_job' in apis[1].calls
            if len(waits)==1:
                apis[1].exit=0;apis[1].total=3;apis[1].active=0
            else:apis[0].active=0
        monkeypatch.setattr(module.time,'sleep',tick)
        result=supervise_job_candidates(services,threading.Event())
        assert len(waits)==2
        assert all(len(a.closed)==3 for a in apis)
        assert not result['tree_exit_proven'] and not result['recovery_allowed']
        assert all(r['state']=='JOB_EMPTY_OBSERVED' for r in result['observations'].values())


def test_duplicate_group_does_not_cancel_existing_job(tmp_path):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=pair(tmp_path)
        try:
            with pytest.raises(SupervisorBlocked,match='ROLES'):supervise_job_candidates([services[0],services[0]],threading.Event())
            assert not any(a.closed for a in apis)
        finally:
            for s in services:s.close()


def test_poll_fault_aborts_both_without_positive_tree_evidence(tmp_path):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=pair(tmp_path)
        apis[0].accounting=lambda _:(_ for _ in ()).throw(OSError('synthetic fault'))
        with pytest.raises(OSError):supervise_job_candidates(services,threading.Event())
        assert all(a.closed for a in apis)
        assert all(s.journal.sequence==2 for s in services)
        assert all(not s.serving for s in services)
