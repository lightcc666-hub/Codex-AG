"""Independent actual socketpair transport with explicit JobDouble only."""
import json,os,socket,threading
import pytest
from apps.api.process_start_gate import canonical,sha
from apps.api.workbench_writer import RuntimeWriter
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.windows_job_supervisor import SupervisorBlocked
from scripts.persistent_supervision import start_job_candidates
from test_windows_job_supervisor import JobDouble

@pytest.mark.parametrize('mode',['valid','wrong_role_digest','eof','oversize','persist_failure','owner_changed','owner_replaced','timeout','persist_timeout'])
def test_ready_binding_and_persist_before_go(tmp_path,monkeypatch,mode):
    left,right=socket.socketpair();right.settimeout(3);seen=[];errors=[];replacements=[]
    with RuntimeWriter(tmp_path/'control') as owner:
        api=JobDouble();s=WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',_api=api,handshake_channel=left)
        original=s.journal.append
        expired=[False]
        if mode=='persist_timeout':
            import types
            from scripts import windows_worker_service as module
            real_monotonic=module.time.monotonic
            monkeypatch.setattr(module,'time',types.SimpleNamespace(monotonic=lambda:real_monotonic()+(3 if expired[0] else 0)))
        def append(receipt):
            if mode=='persist_failure' and receipt['state']=='READY':raise OSError('synthetic READY fsync failure')
            result=original(receipt)
            if mode=='persist_timeout' and receipt['state']=='READY':expired[0]=True
            return result
        monkeypatch.setattr(s.journal,'append',append)
        def peer():
            try:
                packet=json.loads(right.recv(16384));binding=packet['binding']
                assert s.journal.sequence==2 and 'resume' in api.calls
                assert binding['role']=='worker' and binding['process']==s.result['process']
                if mode=='eof':right.close();return
                if mode in ('owner_changed','owner_replaced'):
                    owner.close()
                    if mode=='owner_replaced':replacements.append(RuntimeWriter(tmp_path/'control'))
                if mode=='timeout':
                    assert right.recv(1)==b'';return
                altered=dict(binding)
                if mode=='wrong_role_digest':altered['role']='api'
                response=canonical({'state':'READY','nonce':binding['nonce'],'binding_sha256':sha(altered)})+b'\n'
                if mode=='oversize':response=b'x'*16385+b'\n'
                right.sendall(response)
                data=right.recv(16384)
                if data:
                    seen.append(json.loads(data));assert s.journal.sequence==3
            except ConnectionResetError as exc:
                if mode!='oversize':errors.append(exc)
            except BaseException as exc:errors.append(exc)
            finally:right.close()
        t=threading.Thread(target=peer);t.start()
        try:
            if mode=='valid':
                s.start('a'*32,r'C:\trusted\python.exe',r'C:\trusted',{})
                assert s.ready
            else:
                with pytest.raises(Exception):s.start('a'*32,r'C:\trusted\python.exe',r'C:\trusted',{})
                assert not s.ready and api.closed
            t.join(4);assert not t.is_alive()
            assert not errors,errors
            assert bool(seen)==(mode=='valid')
            if seen:assert seen[0]['state']=='GO'
        finally:
            s.close();right.close();t.join(4)
            for replacement in replacements:replacement.close()


def test_controller_rejects_changed_pid_before_touching_locks(tmp_path):
    class ForbiddenLock:
        def __enter__(self):raise AssertionError('inherited lock touched before PID rejection')
        def __exit__(self,*a):pass
    with RuntimeWriter(tmp_path/'control'):
        services=[];peers=[]
        for role in ('api','worker'):
            a,b=socket.socketpair();peers.append(b)
            s=WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=role,_api=JobDouble(),handshake_channel=a)
            services.append(s)
        old=[(s.pid,s.lock) for s in services]
        try:
            for s in services:s.pid=os.getpid()+1;s.lock=ForbiddenLock()
            with pytest.raises(SupervisorBlocked,match='PROCESS_CHANGED'):
                start_job_candidates(services,{'api':{},'worker':{}})
        finally:
            for s,(pid,lock) in zip(services,old):s.pid=pid;s.lock=lock;s.close()
            for p in peers:p.close()


def test_controller_second_role_bad_ready_cleans_both(tmp_path):
    services=[];apis=[];threads=[];requests={};observed=[]
    with RuntimeWriter(tmp_path/'control'):
        def peer(channel,role):
            try:
                packet=json.loads(channel.recv(16384));b=packet['binding']
                channel.sendall(canonical({'state':'READY','nonce':b['nonce'],'binding_sha256':sha(b) if role=='api' else '0'*64})+b'\n')
                data=channel.recv(16384)
                if data:observed.append((role,json.loads(data)['state']))
            finally:channel.close()
        try:
            for role in ('api','worker'):
                a,b=socket.socketpair();b.settimeout(3);api=JobDouble();apis.append(api)
                services.append(WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=role,_api=api,handshake_channel=a))
                requests[role]=dict(request_id=('a' if role=='api' else 'b')*32,executable=r'C:\trusted\python.exe',code_root=r'C:\trusted',env={})
                t=threading.Thread(target=peer,args=(b,role));threads.append(t);t.start()
            with pytest.raises(SupervisorBlocked,match='HANDSHAKE_REJECTED'):start_job_candidates(services,requests)
            for t in threads:t.join(4);assert not t.is_alive()
            assert observed==[('api','GO')]
            assert all(a.closed for a in apis)
            assert all(s.journal.pins.fd is None for s in services)
        finally:
            for s in services:s.close()
            for t in threads:t.join(4)
