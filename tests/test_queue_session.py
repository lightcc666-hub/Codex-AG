from contextlib import contextmanager
import socket,threading,json
from types import SimpleNamespace
import pytest
from apps.api import core,jobs,queue_clock as qc
from apps.api.workbench_writer import RuntimeWriter
from apps.api.process_start_gate import canonical,sha
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.persistent_supervision import start_job_candidates
from test_windows_job_supervisor import JobDouble

@contextmanager
def bound(tmp_path):
    services=[];threads=[];root=tmp_path/'data'
    with RuntimeWriter(tmp_path/'control'),RuntimeWriter(root):
        try:
            requests={}
            for role in ('api','worker'):
                parent,child=socket.socketpair()
                def peer(channel):
                    with channel:
                        channel.settimeout(5);f=channel.makefile('rb')
                        packet=json.loads(f.readline());binding=packet['binding']
                        channel.sendall(canonical({'state':'READY','binding_sha256':sha(binding),'nonce':binding['nonce']})+b'\n')
                        assert json.loads(f.readline())['state']=='GO'
                t=threading.Thread(target=peer,args=(child,));t.start();threads.append(t)
                services.append(WorkerServiceCandidate(root,role=role,control_directory=tmp_path/'control',_api=JobDouble(),handshake_channel=parent))
                requests[role]=dict(request_id=('a' if role=='api' else 'b')*32,executable=r'C:\trusted\python.exe',code_root=r'C:\trusted',env={})
            start_job_candidates(services,requests)
            for t in threads:t.join(5);assert not t.is_alive()
            core.init_core(root);jobs.init_jobs(root)
            with core.database(root) as c:
                c.execute('CREATE TABLE training_reservations(job_id TEXT PRIMARY KEY)')
            yield root,services
        finally:
            for s in services:s.close()
            for t in threads:t.join(5)

def test_existing_claim_heartbeat_no_timeout_takeover(tmp_path,monkeypatch):
    with bound(tmp_path) as (root,services),qc.candidate_session(services):
        # No boot ID or CLOCK_BOOTTIME sampling is permitted on this path.
        monkeypatch.setattr(qc,'_time_domain_identity',lambda:pytest.fail('Linux clock queried'))
        qc.init_db(root)
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=root)))
        monkeypatch.setitem(jobs.handlers,'synthetic',lambda *_:None)
        queued=jobs.enqueue(request,'synthetic',{})
        claimed=jobs.claim(jobs.Claim(worker_id='one'),request)['job']
        assert claimed['id']==queued['id'] and claimed['attempt']==1
        original=qc.time.monotonic_ns
        monkeypatch.setattr(qc.time,'monotonic_ns',lambda:original()+10**15)
        assert jobs.claim(jobs.Claim(worker_id='two'),request)['job'] is None
        assert jobs.heartbeat(claimed['id'],jobs.Lease(worker_id='one',fence=1),request)=={'cancel_requested':False}
        with core.database(root) as c:
            row=c.execute('SELECT * FROM jobs').fetchone()
            assert row['attempt']==1 and row['worker']=='one'
            assert qc.validate_lease(c,row)['clock_kind']=='SESSION_HELD'
            with pytest.raises(qc.ClockFault,match='RECOVERY_UNPROVEN'):
                qc.recover_epoch(c,expected_epoch=1,actor='test',reason='synthetic',evidence={'x':1})
        cancelled=jobs.cancel(claimed['id'],request)
        assert cancelled['status']=='CANCEL_REQUESTED'
        result=jobs.complete(claimed['id'],jobs.Completion(worker_id='one',fence=1,error='synthetic stop'),request)
        assert result['status']=='CANCELLED'
        assert jobs.claim(jobs.Claim(worker_id='two'),request)['job'] is None

def test_context_exit_never_adopts_session_queue(tmp_path):
    with bound(tmp_path) as (root,services):
        with qc.candidate_session(services):qc.init_db(root)
        with core.database(root) as c:
            with pytest.raises(qc.ClockFault):qc.check(c)
            assert qc.read_state(c)['anchor']['clock_kind']=='SESSION_HELD'

def test_concurrent_api_claims_only_one_attempt(tmp_path,monkeypatch):
    with bound(tmp_path) as (root,services):
        request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=root)))
        monkeypatch.setitem(jobs.handlers,'synthetic',lambda *_:None)
        with qc.candidate_session(services):
            qc.init_db(root);jobs.enqueue(request,'synthetic',{})
        barrier=threading.Barrier(2);results=[];errors=[]
        def contender(worker):
            try:
                barrier.wait(timeout=5)
                with qc.candidate_session(services):results.append(jobs.claim(jobs.Claim(worker_id=worker),request)['job'])
            except BaseException as exc:errors.append(exc)
        threads=[threading.Thread(target=contender,args=(w,)) for w in ('one','two')]
        for t in threads:t.start()
        for t in threads:t.join(10);assert not t.is_alive()
        assert not errors
        assert len([r for r in results if r is not None])==1
        with core.database(root) as c:
            row=c.execute('SELECT * FROM jobs').fetchone()
            assert row['attempt']==row['fence']==1
