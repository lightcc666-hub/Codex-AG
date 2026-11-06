import json
import socket
import subprocess
import sys
import threading
import pytest
from apps.api.workbench_writer import RuntimeWriter
from scripts.windows_worker_service import WorkerServiceCandidate
from scripts.persistent_supervision import start_job_candidates,supervise_job_candidates
from test_windows_job_supervisor import JobDouble

PROBE='''import socket,sys,json,hashlib
s=socket.socket(fileno=int(sys.argv[1]));s.settimeout(5)
f=s.makefile('rb');p=json.loads(f.readline());b=p['binding']
h=hashlib.sha256(json.dumps(b,sort_keys=True,separators=(',',':'),allow_nan=False).encode()).hexdigest()
s.sendall((json.dumps({'state':'READY','binding_sha256':h,'nonce':b['nonce']})+'\\n').encode())
g=json.loads(f.readline());assert g=={'state':'GO','binding_sha256':h}
print('SYNTHETIC_GO',flush=True)
'''

def test_actual_linux_channels_controller_to_supervision(tmp_path):
    children=[];services=[];apis=[];requests={}
    with RuntimeWriter(tmp_path/'control'):
        try:
            for role in ('api','worker'):
                parent,child=socket.socketpair()
                process=subprocess.Popen([sys.executable,'-c',PROBE,str(child.fileno())],pass_fds=(child.fileno(),),stdout=subprocess.PIPE,stderr=subprocess.PIPE,text=True)
                child.close();children.append(process)
                api=JobDouble();apis.append(api)
                service=WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=role,_api=api,handshake_channel=parent)
                services.append(service)
                requests[role]=dict(request_id=('a' if role=='api' else 'b')*32,executable=r'C:\trusted\python.exe',code_root=r'C:\trusted',env={})
            result=start_job_candidates(services,requests)
            assert result['state']=='SYNTHETIC_READY' and not result['native_windows_verified']
            for p in children:
                out,err=p.communicate(timeout=5)
                assert p.returncode==0,(out,err)
                assert out.strip()=='SYNTHETIC_GO'
            for s,a in zip(services,apis):
                assert s.ready and s.journal.sequence==3
                receipts=[json.loads(p.read_text()) for p in s.directory.glob('*-2.json')]
                assert receipts[0]['receipt']['state']=='READY'
                a.exit=0;a.active=0
            final=supervise_job_candidates(services,threading.Event())
            assert not final['recovery_allowed']
            assert all(s.journal.sequence==4 for s in services)
        finally:
            for s in services:s.close()
            for p in children:
                if p.poll() is None:p.kill()
                p.wait(timeout=5)


def test_controller_rejects_unbound_services_before_start(tmp_path):
    from scripts.windows_job_supervisor import SupervisorBlocked
    with RuntimeWriter(tmp_path/'control'):
        services=[WorkerServiceCandidate(tmp_path/'data',control_directory=tmp_path/'control',role=r,_api=JobDouble()) for r in ('api','worker')]
        try:
            with pytest.raises(SupervisorBlocked,match='SCOPE'):start_job_candidates(services,{'api':{},'worker':{}})
            assert all(s.request is None for s in services)
        finally:
            for s in services:s.close()
