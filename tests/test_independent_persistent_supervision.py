"""Independent synthetic supervision tests; never start an API service."""
import signal
import pytest
from scripts import manage
from scripts import persistent_supervision as supervision

class Root:
    def __init__(self,exited=False):self.exited=exited;self.terminated=False
    def poll(self):return 0 if self.exited else None
    def terminate(self):self.terminated=True;self.exited=True
    def wait(self,timeout):assert self.exited;return 0

@pytest.mark.parametrize('write_failure',[False,True])
def test_root_exit_cleans_peer_and_restores_handlers(tmp_path,monkeypatch,write_failure):
    root=tmp_path/'runtime';root.mkdir();pidfile=root/'processes.json'
    peer=Root();dead=Root(True);state={'status':'READY','supervisor':{'pid':1,'created':1}}
    monkeypatch.setattr(manage,'_start_services',lambda *a,**kw:([('api',dead),('worker',peer)],state))
    records=[]
    def write(*a):
        if write_failure:raise OSError('synthetic disk failure')
        records.append(dict(a[1]))
    monkeypatch.setattr(manage,'write_process_record',write)
    before={s:signal.getsignal(s) for s in (signal.SIGINT,signal.SIGTERM)}
    try:
        with pytest.raises((SystemExit,OSError)):
            supervision.supervise(root,pidfile)
        assert peer.terminated
        assert {s:signal.getsignal(s) for s in before}==before
        if not write_failure:
            assert records[-1]['status']=='SUPERVISION_STOPPED_TREE_UNPROVEN'
            assert records[-1]['tree_exit_proven'] is False
    finally:
        for sig,handler in before.items():signal.signal(sig,handler)


def test_actual_controller_exit_kills_armed_direct_root(tmp_path):
    import json,os,subprocess,sys,time
    from pathlib import Path
    import psutil
    checkout=Path(__file__).resolve().parents[1]
    code=r'''
import json,os,sys,time
from pathlib import Path
from scripts.process_lifecycle import spawn_bound
from apps.api.workbench_writer import RuntimeWriter
root=Path(sys.argv[1]);out=Path(sys.argv[2])
childcode="from apps.api.process_start_gate import await_start;from pathlib import Path;import os,time,json;b=await_start('api');Path(os.environ['READY']).write_text(json.dumps(b));time.sleep(30)"
with RuntimeWriter(out/'control'),(out/'child.log').open('wb') as log:
 child,record=spawn_bound([sys.executable,'-B','-c',childcode],cwd=root,env={**os.environ,'ASHARE_VAR_DIR':str(out/'data'),'READY':str(out/'ready.json')},output=log,evidence_dir=out/'control',role='api',require_control=True,parent_death_required=True)
 (out/'child.json').write_text(json.dumps(record))
 deadline=time.monotonic()+5
 while not (out/'ready.json').exists():
  if time.monotonic()>deadline:raise RuntimeError('child never passed gate')
  time.sleep(.01)
 os._exit(74)
'''
    p=subprocess.Popen([sys.executable,'-B','-c',code,str(checkout),str(tmp_path)],cwd=checkout,
        env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'controller-runtime')},stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        out,err=p.communicate(timeout=10);assert p.returncode==74,err
        info=json.loads((tmp_path/'child.json').read_text())
        binding=json.loads((tmp_path/'ready.json').read_text())
        assert binding['parent_death']=='SIGKILL_DIRECT_ROOT_ONLY'
        assert binding['tree_containment']=='UNPROVEN' and binding['recovery_allowed'] is False
        deadline=time.monotonic()+5
        while True:
            try:
                child=psutil.Process(info['pid'])
                assert child.create_time()==info['created']
                if child.status()==psutil.STATUS_ZOMBIE:break
            except psutil.NoSuchProcess:break
            if time.monotonic()>deadline:pytest.fail('direct root survived actual controller exit')
            time.sleep(.02)
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        if (tmp_path/'child.json').exists():
            info=json.loads((tmp_path/'child.json').read_text())
            try:
                child=psutil.Process(info['pid'])
                if child.create_time()==info['created'] and child.status()!=psutil.STATUS_ZOMBIE:child.kill();child.wait(timeout=5)
            except psutil.NoSuchProcess:pass
        for stream in (p.stdout,p.stderr):
            if stream is not None:stream.close()
