"""Independent closed session probes, synthetic fixtures and real isolated SQLite."""
import contextvars
from types import SimpleNamespace
import pytest
from apps.api import core,jobs,queue_clock as qc
from test_queue_session import bound


def request(root):return SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=root)))


def test_copied_context_revoked_after_scope_exit(tmp_path):
    with bound(tmp_path) as (root,services):
        with qc.candidate_session(services):
            qc.init_db(root);copied=contextvars.copy_context()
        with pytest.raises(qc.ClockFault):copied.run(qc.sample)


def test_other_root_not_initialized_with_session_authority(tmp_path):
    with bound(tmp_path) as (root,services):
        other=tmp_path/'different-data';core.init_core(other);jobs.init_jobs(other)
        with qc.candidate_session(services):
            with pytest.raises(qc.ClockFault,match='STORAGE_MISMATCH'):qc.init_db(other)


def test_diagnose_cannot_certify_copied_state_in_other_root(tmp_path):
    with bound(tmp_path) as (root,services),qc.candidate_session(services):
        qc.init_db(root)
        other=tmp_path/'different-data';core.init_core(other);jobs.init_jobs(other)
        with core.database(root) as c:state=qc.read_state(c)
        with core.database(other) as c:qc.apply_schema(c);qc._save(c,state)
        report=qc.diagnose(other)
        assert report['status']!='HEALTHY',report


def test_wrong_worker_and_corrupt_proof_stay_blocked(tmp_path,monkeypatch):
    from fastapi import HTTPException
    with bound(tmp_path) as (root,services),qc.candidate_session(services):
        qc.init_db(root);r=request(root)
        monkeypatch.setitem(jobs.handlers,'synthetic',lambda *_:None)
        jobs.enqueue(r,'synthetic',{})
        job=jobs.claim(jobs.Claim(worker_id='original'),r)['job']
        with pytest.raises(HTTPException):jobs.heartbeat(job['id'],jobs.Lease(worker_id='other',fence=1),r)
        with core.database(root) as c:
            c.execute("UPDATE queue_lease_proofs SET sha256=?",('0'*64,))
        with core.database(root) as c:
            with pytest.raises(qc.ClockFault):qc.expired_jobs(c)


def test_old_observation_cannot_cross_job_session(tmp_path):
    with bound(tmp_path) as (root,services),qc.candidate_session(services):
        qc.init_db(root);observation=qc.sample();old=services[1].supervisor.session
        services[1].supervisor.session='f'*32
        try:
            with core.database(root) as c:
                with pytest.raises(qc.ClockFault):qc.check(c,sampled=observation)
        finally:services[1].supervisor.session=old


def test_candidate_cannot_use_explicit_legacy_sample(tmp_path):
    with bound(tmp_path) as (root,services):
        qc.init_db(root)
        legacy_sample=qc.sample()
        with qc.candidate_session(services),core.database(root) as c:
            with pytest.raises(qc.ClockFault):qc.check(c,sampled=legacy_sample)


def test_copied_context_cannot_run_on_other_thread(tmp_path):
    import threading
    with bound(tmp_path) as (root,services),qc.candidate_session(services):
        copied=contextvars.copy_context();errors=[]
        def run():
            try:copied.run(qc.sample)
            except qc.ClockFault as exc:errors.append(exc.reason)
        thread=threading.Thread(target=run);thread.start();thread.join(3)
        assert not thread.is_alive() and errors==['QUEUE_SESSION_OWNERSHIP_UNVERIFIED']


def test_explicit_session_observation_rejected_without_context(tmp_path):
    with bound(tmp_path) as (root,services):
        with qc.candidate_session(services):qc.init_db(root);observation=qc.sample()
        with core.database(root) as c:
            with pytest.raises(qc.ClockFault):qc.check(c,sampled=observation)
            with pytest.raises(qc.ClockFault,match='RECOVERY_UNPROVEN'):
                qc.recover_epoch(c,expected_epoch=1,actor='synthetic',reason='test',evidence={})
