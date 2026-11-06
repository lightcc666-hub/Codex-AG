"""Isolated synthetic gate children only; no API, worker service or Windows."""
import hashlib,json,os,socket,subprocess,sys,uuid
from pathlib import Path
import psutil
import pytest
from apps.api.process_start_gate import canonical,sha
from apps.api.workbench_writer import RuntimeWriter
from scripts import process_lifecycle as lifecycle
ROOT=Path(__file__).resolve().parents[1]

@pytest.mark.parametrize('case',['forged_go','parent_eof','timeout','wrong_role'])
def test_child_requires_valid_controller_release(tmp_path,case):
    a,b=socket.socketpair();a.settimeout(5)
    nonce=uuid.uuid4().hex*2
    code="from apps.api import process_start_gate as g;"
    if case=='timeout':
        code+="import types,time;t=time.monotonic();times=iter([t,t,t,t+30]);g.time=types.SimpleNamespace(monotonic=lambda:next(times));"
    code+="g.await_start('api');print('BUSINESS_RELEASED',flush=True)"
    cmd=[sys.executable,'-B','-c',code]
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime'),'ASHARE_PREEXEC_NONCE':nonce,'ASHARE_START_ACK_FD':str(b.fileno()),'ASHARE_CONTROL_SESSION_SHA256':'a'*64}
    env.pop('ASHARE_WORKER_ID',None);env.pop('ASHARE_RELEASE_LAUNCH_ID',None)
    p=subprocess.Popen(cmd,cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,pass_fds=(b.fileno(),));b.close()
    r={'schema_version':'process-preexecution-binding-v1','id':uuid.uuid4().hex,'role':'worker' if case=='wrong_role' else 'api','pid':p.pid,'created':psutil.Process(p.pid).create_time(),'runtime_sha256':hashlib.sha256(str((tmp_path/'runtime').resolve()).encode()).hexdigest(),'command_sha256':sha(cmd),'module_sha256':hashlib.sha256((ROOT/'apps/api/main.py').read_bytes()).hexdigest(),'worker_id':None,'release_launch_id':None,'status':'BOUND_BEFORE_BUSINESS_RELEASE','tree_containment':'UNPROVEN','recovery_allowed':False,'control':{'session_sha256':'a'*64,'pid':os.getpid(),'created':psutil.Process().create_time()}}
    try:
        p.stdin.write(canonical({'nonce':nonce,'sha256':sha(r),'receipt':r})+b'\n');p.stdin.close();p.stdin=None
        if case!='wrong_role':
            ready=json.loads(a.recv(16384));assert ready['state']=='READY'
            if case=='forged_go':a.sendall(canonical({'state':'GO','nonce':'b'*64,'receipt_sha256':sha(r)})+b'\n')
            if case=='parent_eof':a.close()
        out,err=p.communicate(timeout=5)
        assert p.returncode!=0 and b'BUSINESS_RELEASED' not in out
        assert b'PREEXEC_' in err
    finally:
        a.close()
        if p.poll() is None:p.kill();p.wait(timeout=5)
        for f in (p.stdin,p.stdout,p.stderr):
            if f is not None:f.close()

@pytest.mark.parametrize('case',['forged_ready','timeout'])
def test_controller_reaps_unreleased_child(tmp_path,monkeypatch,case):
    children=[];original=lifecycle.subprocess.Popen
    def capture(*a,**k):
        p=original(*a,**k);children.append(p);return p
    monkeypatch.setattr(lifecycle.subprocess,'Popen',capture)
    if case=='timeout':
        import types
        ticks=iter([0,30]);monkeypatch.setattr(lifecycle,'time',types.SimpleNamespace(monotonic=lambda:next(ticks)))
    code="import sys,os,socket,json,time;p=json.loads(sys.stdin.readline());s=socket.socket(fileno=int(os.environ['ASHARE_START_ACK_FD']));s.sendall(b'{\"state\":\"READY\"}\\n');time.sleep(10)"
    control=tmp_path/'control'
    with RuntimeWriter(control),(tmp_path/'output').open('wb') as out:
        with pytest.raises(RuntimeError,match='START_HANDSHAKE_(IDENTITY_INVALID|TIMEOUT)'):
            lifecycle.spawn_bound([sys.executable,'-B','-c',code],cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},output=out,evidence_dir=control,role='api',require_control=True)
    assert len(children)==1 and children[0].poll() is not None
    assert not (tmp_path/'runtime').exists()


def test_actual_parent_crash_after_ready_before_go(tmp_path):
    """Controller actually os._exit's; surviving gate must reject EOF/reparenting."""
    controller=r'''
import hashlib,json,os,socket,subprocess,sys,uuid
from pathlib import Path
import psutil
from apps.api.process_start_gate import canonical,sha
root=Path(sys.argv[1]);out=Path(sys.argv[2]);runtime=out/'runtime'
a,b=socket.socketpair();a.settimeout(5);nonce=uuid.uuid4().hex*2
code="from apps.api.process_start_gate import await_start;from pathlib import Path;import os;await_start('api');Path(os.environ['MARKER']).write_text('unexpected business')"
cmd=[sys.executable,'-B','-c',code]
env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'MARKER':str(out/'business'),'ASHARE_PREEXEC_NONCE':nonce,'ASHARE_START_ACK_FD':str(b.fileno()),'ASHARE_CONTROL_SESSION_SHA256':'a'*64}
env.pop('ASHARE_WORKER_ID',None);env.pop('ASHARE_RELEASE_LAUNCH_ID',None)
with (out/'child.log').open('wb') as log:
 p=subprocess.Popen(cmd,cwd=root,env=env,stdin=subprocess.PIPE,stdout=log,stderr=log,pass_fds=(b.fileno(),))
b.close()
created=psutil.Process(p.pid).create_time()
(out/'child.json').write_text(json.dumps({'pid':p.pid,'created':created}))
r={'schema_version':'process-preexecution-binding-v1','id':uuid.uuid4().hex,'role':'api','pid':p.pid,'created':created,'runtime_sha256':hashlib.sha256(str(runtime.resolve()).encode()).hexdigest(),'command_sha256':sha(cmd),'module_sha256':hashlib.sha256((root/'apps/api/main.py').read_bytes()).hexdigest(),'worker_id':None,'release_launch_id':None,'status':'BOUND_BEFORE_BUSINESS_RELEASE','tree_containment':'UNPROVEN','recovery_allowed':False,'control':{'session_sha256':'a'*64,'pid':os.getpid(),'created':psutil.Process().create_time()}}
p.stdin.write(canonical({'nonce':nonce,'sha256':sha(r),'receipt':r})+b'\n');p.stdin.close()
ready=json.loads(a.recv(16384));assert ready['state']=='READY'
(out/'ready.json').write_text(json.dumps(ready))
os._exit(73)
'''
    import time
    p=subprocess.Popen([sys.executable,'-B','-c',controller,str(ROOT),str(tmp_path)],cwd=ROOT,
        env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'controller-runtime')},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    child=None
    try:
        stdout,stderr=p.communicate(timeout=10)
        assert p.returncode==73,stderr
        info=json.loads((tmp_path/'child.json').read_text())
        assert json.loads((tmp_path/'ready.json').read_text())['pid']==info['pid']
        try:child=psutil.Process(info['pid'])
        except psutil.NoSuchProcess:child=None
        deadline=time.monotonic()+5
        while child is not None and time.monotonic()<deadline:
            try:
                assert child.create_time()==info['created']
                if child.status()==psutil.STATUS_ZOMBIE:break
            except psutil.NoSuchProcess:break
            time.sleep(.02)
        else:
            if child is not None:pytest.fail('gate child remained live after controller crash')
        assert not (tmp_path/'business').exists()
        assert 'PREEXEC_HANDSHAKE_REJECTED' in (tmp_path/'child.log').read_text()
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        # PID plus creation time prevents killing a recycled PID.
        path=tmp_path/'child.json'
        if path.exists():
            info=json.loads(path.read_text())
            try:
                survivor=psutil.Process(info['pid'])
                if survivor.create_time()==info['created'] and survivor.status()!=psutil.STATUS_ZOMBIE:
                    survivor.kill();survivor.wait(timeout=5)
            except psutil.NoSuchProcess:pass
        for stream in (p.stdout,p.stderr):
            if stream is not None:stream.close()
