import json,os,subprocess,sys,time
from pathlib import Path
import psutil
import pytest
ROOT=Path(__file__).resolve().parents[1]


def test_actual_supervisor_death_after_business_start_kills_direct_root(tmp_path):
    marker=tmp_path/'business';identity=tmp_path/'identity.json'
    child_code="from apps.api.process_start_gate import await_start;from pathlib import Path;import os,time;await_start('worker');Path(os.environ['PROBE_MARKER']).write_text('started');time.sleep(60)"
    driver=f'''
import os,sys,time,json
from pathlib import Path
from apps.api.workbench_writer import RuntimeWriter
from scripts.process_lifecycle import spawn_bound
root=Path({str(tmp_path)!r})
with RuntimeWriter(root/'control'),(root/'output').open('wb') as output:
 p,identity=spawn_bound([sys.executable,'-c',{child_code!r}],cwd={str(ROOT)!r},env={{**os.environ,'ASHARE_VAR_DIR':str(root/'data'),'PROBE_MARKER':str(root/'business')}},output=output,evidence_dir=root/'control',role='worker',require_control=True,parent_death_required=True)
 (root/'identity.json').write_text(json.dumps(identity))
 deadline=time.monotonic()+5
 while not (root/'business').exists() and time.monotonic()<deadline:time.sleep(.02)
 if not (root/'business').exists():p.kill();p.wait();raise SystemExit(2)
 os._exit(73)
'''
    p=subprocess.Popen([sys.executable,'-c',driver],cwd=ROOT,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    record=None
    try:
        out,err=p.communicate(timeout=15)
        assert p.returncode==73,err
        record=json.loads(identity.read_text());assert marker.exists()
        deadline=time.monotonic()+5
        while time.monotonic()<deadline:
            try:
                child=psutil.Process(record['pid'])
                if child.create_time()!=record['created'] or child.status()==psutil.STATUS_ZOMBIE:break
            except psutil.NoSuchProcess:break
            time.sleep(.02)
        else:pytest.fail('direct root survived supervisor death')
    finally:
        if p.poll() is None:p.kill();p.wait(timeout=5)
        if identity.exists():
            record=json.loads(identity.read_text())
            try:
                child=psutil.Process(record['pid'])
                if child.create_time()==record['created'] and child.status()!=psutil.STATUS_ZOMBIE:child.kill();child.wait(timeout=5)
            except psutil.NoSuchProcess:pass


def test_parent_lifetime_cannot_be_used_without_control_owner(tmp_path):
    from scripts.process_lifecycle import spawn_bound
    with pytest.raises(RuntimeError,match='PARENT_CONTROL_REQUIRED'):
        spawn_bound([],cwd=ROOT,env={},output=None,evidence_dir=tmp_path/'absent',role='worker',parent_death_required=True)
    assert not (tmp_path/'absent').exists()


def test_windows_supervise_rejected_before_files(tmp_path):
    script=str(ROOT/'scripts/manage.py')
    code=f"import runpy,sys,types;ns=runpy.run_path({script!r});sys.argv=['manage.py','supervise'];ns['main'].__globals__['sys']=types.SimpleNamespace(platform='win32');ns['main']()"
    p=subprocess.run([sys.executable,'-c',code],env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'absent')},capture_output=True,text=True,timeout=10)
    assert p.returncode!=0 and 'WINDOWS_WORKBENCH_NOT_VALIDATED' in p.stderr
    assert not (tmp_path/'absent').exists()


def test_cancelled_start_never_spawns_and_retains_intent(tmp_path,monkeypatch):
    from scripts import manage
    import socket
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    monkeypatch.setenv('ASHARE_PORT',str(port))
    def forbidden(*a,**kw):pytest.fail('spawned after cancellation')
    monkeypatch.setattr(manage.subprocess,'Popen',forbidden)
    with pytest.raises(SystemExit):manage._start_services(tmp_path,tmp_path/'processes.json',persistent=True,cancel_requested=lambda:True)
    assert json.loads((tmp_path/'processes.json').read_text())['status']=='SUPERVISION_STOPPED_TREE_UNPROVEN'


def test_supervision_record_flushes_name_binding_and_propagates_failure(tmp_path,monkeypatch):
    import stat
    from scripts import manage
    original=os.fsync;observed=[]
    def sync(fd):
        observed.append(stat.S_ISDIR(os.fstat(fd).st_mode));original(fd)
    monkeypatch.setattr(os,'fsync',sync)
    target=tmp_path/'processes.json';manage.write_process_record(target,{'tree_exit_proven':False})
    assert observed==[False,True]
    def fail_directory(fd):
        if stat.S_ISDIR(os.fstat(fd).st_mode):raise OSError('synthetic directory flush failure')
        original(fd)
    monkeypatch.setattr(os,'fsync',fail_directory)
    with pytest.raises(OSError):manage.write_process_record(target,{'status':'UNKNOWN','tree_exit_proven':False})
    assert json.loads(target.read_text())['tree_exit_proven'] is False
