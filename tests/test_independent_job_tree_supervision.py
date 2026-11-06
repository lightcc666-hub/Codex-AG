"""Independent Job test doubles only; no Windows, services or real processes."""
import threading
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.windows_job_supervisor import SupervisorBlocked
from scripts import persistent_supervision as group
from test_windows_job_supervisor import JobDouble


def make_pair(tmp_path):
    pairs=[]
    for role in ('api','worker'):
        api=JobDouble()
        s=WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=role,_api=api)
        s.start(('a' if role=='api' else 'b')*32,r'C:\trusted\python.exe',r'C:\trusted',{})
        pairs.append((s,api))
    return [p[0] for p in pairs],[p[1] for p in pairs]


def test_owner_lost_before_serve_cleans_all_jobs(tmp_path):
    owner=RuntimeWriter(tmp_path/'control');services,apis=make_pair(tmp_path);owner.close()
    try:
        with pytest.raises(Exception):group.supervise_job_candidates(services,threading.Event())
        assert all(a.closed for a in apis),'owner check failure left running Jobs and open handles'
        assert all(s.journal.pins.fd is None for s in services)
    finally:
        for s in services:s.close()


def test_cancel_waits_for_both_empty_before_any_close(tmp_path,monkeypatch):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=make_pair(tmp_path);stop=threading.Event();stop.set();ticks=[]
        def tick(_):
            assert not any(a.closed for a in apis)
            assert all('terminate_job' in a.calls for a in apis)
            ticks.append(1)
            apis[len(ticks)-1].exit=0;apis[len(ticks)-1].active=0
        monkeypatch.setattr(group.time,'sleep',tick)
        result=group.supervise_job_candidates(services,stop)
        assert len(ticks)==2
        assert all(a.closed for a in apis)
        assert result['tree_exit_proven'] is False and result['recovery_allowed'] is False


def test_close_fault_is_cleanup_required_not_exit_authority(tmp_path):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=make_pair(tmp_path)
        for a in apis:a.exit=0;a.active=0
        original=apis[0].close
        apis[0].close=lambda _:(_ for _ in ()).throw(OSError('synthetic close failure'))
        try:
            result=group.supervise_job_candidates(services,threading.Event())
            assert result['cleanup']['api']['state']=='CLEANUP_REQUIRED'
            assert result['tree_exit_proven'] is False and result['recovery_allowed'] is False
            assert apis[1].closed
        finally:
            apis[0].close=original
            services[0].close()


def test_scope_conflict_rejects_without_cancel_existing(tmp_path):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=make_pair(tmp_path);original=services[1].runtime
        services[1].runtime=tmp_path/'different-data'
        try:
            with pytest.raises(SupervisorBlocked,match='SCOPE_INVALID'):group.supervise_job_candidates(services,threading.Event())
            assert not any(a.closed for a in apis)
        finally:
            services[1].runtime=original
            for s in services:s.close()


def test_query_failure_aborts_peer_no_empty_receipt(tmp_path):
    with RuntimeWriter(tmp_path/'control'):
        services,apis=make_pair(tmp_path)
        apis[1].accounting=lambda _:(_ for _ in ()).throw(OSError('query unavailable'))
        with pytest.raises(OSError,match='query unavailable'):group.supervise_job_candidates(services,threading.Event())
        assert all(a.closed for a in apis)
        assert all(s.journal.sequence==2 for s in services)
        assert all(not s.serving for s in services)
