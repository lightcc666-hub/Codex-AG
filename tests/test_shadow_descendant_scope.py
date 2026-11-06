"""Actual double-fork/setsid descendants inside the existing synthetic API chain."""
import json
from pathlib import Path
import sys

import pytest
from apps.api import shadow_compute
from apps.api.core import database
from tests.test_shadow_compute_process import setup_process
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux process-local subreaper only')


def inject_descendants(monkeypatch,tmp_path,*,fault=None):
    repo=Path(__file__).resolve().parents[1]
    worker=tmp_path/'fault-worker.py'
    worker.write_text('''import os,sys,time
sys.path.insert(0,sys.argv[1])
from apps.api import shadow_compute,shadow_engine
original=shadow_engine.advance_shadow
def forks(*args,**kwargs):
    child=os.fork()
    if child==0:
        os.setsid()
        if os.fork()==0:
            # Bounded descendant creation can overlap supervisor cleanup.
            for _ in range(3):
                if os.fork()==0:
                    time.sleep(3);os._exit(0)
                time.sleep(.03)
            time.sleep(3);os._exit(0)
        os._exit(0)
    os.waitpid(child,0)
    return original(*args,**kwargs)
shadow_engine.advance_shadow=forks
shadow_compute.worker()
''')
    supervisor=tmp_path/'fault-supervisor.py'
    supervisor.write_text('''import sys,subprocess,json
from pathlib import Path
repo,worker,fault,receipt=sys.argv[1:]
sys.path.insert(0,repo)
from apps.api import shadow_compute,shadow_process_scope
popen=subprocess.Popen
original_reap=shadow_process_scope.reap_descendants
original_ppid=shadow_process_scope._ppid
original_signal=shadow_process_scope.signal.pidfd_send_signal
def spawn(command,**kwargs):
    assert command[-1]=='--worker'
    return popen([sys.executable,'-I','-B',worker,repo],**kwargs)
shadow_compute.subprocess.Popen=spawn
if fault=='timeout':
    shadow_process_scope.reap_descendants=lambda:original_reap(budget=0)
if fault=='query':
    def unreadable(pid):raise OSError('synthetic proc query failure')
    shadow_process_scope._ppid=unreadable
if fault=='pidfd':
    def denied(*args):raise PermissionError('synthetic pidfd denial')
    shadow_process_scope.signal.pidfd_send_signal=denied
try:shadow_compute.supervised_worker()
finally:
    # Test-only cleanup after intentionally failed production receipt. This must
    # never convert that earlier response into a production success grant.
    shadow_process_scope.reap_descendants=original_reap
    shadow_process_scope._ppid=original_ppid
    shadow_process_scope.signal.pidfd_send_signal=original_signal
    Path(receipt).write_text(json.dumps(original_reap()))
''')
    popen=shadow_compute.subprocess.Popen
    cleanup=tmp_path/'test-only-cleanup.json'
    def spawn(command,**kwargs):
        assert command[-1]=='--supervised-worker'
        return popen([sys.executable,'-I','-B',str(supervisor),str(repo),str(worker),fault or '',str(cleanup)],**kwargs)
    monkeypatch.setattr(shadow_compute.subprocess,'Popen',spawn)
    return cleanup


def test_actual_descendants_reaped_before_result_publication(client,app,monkeypatch,tmp_path):
    f=setup_process(client,app,monkeypatch)
    cleanup=inject_descendants(monkeypatch,tmp_path)
    response=daily(client,f,62);assert response.status_code==200,response.text
    value=response.json();receipt=value['compute_process'];scope=receipt['process_scope']
    assert scope['supervisor_pid']==receipt['pid'] and scope['worker_pid']!=receipt['pid']
    assert scope['local_descendants_empty'] and scope['kernel_observation']=='ECHILD'
    assert scope['signalled_pids'] and scope['reaped']
    assert not scope['tree_exit_proven'] and not scope['recovery_allowed']
    assert json.loads(cleanup.read_text())['local_descendants_empty']
    assert daily(client,f,62).json()==value
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    (tmp_path/'actual-scope.json').write_text(json.dumps(scope,indent=2))


@pytest.mark.parametrize('fault',['timeout','query','pidfd'])
def test_scope_failure_cannot_publish_or_authorize_recovery(client,app,monkeypatch,tmp_path,fault):
    f=setup_process(client,app,monkeypatch)
    cleanup=inject_descendants(monkeypatch,tmp_path,fault=fault)
    response=daily(client,f,62)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()
        assert row['status']=='RUNNING' and row['fence']==1
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0] is None
        value=json.loads(row['content']);scope=value['compute_process']['process_scope']
        assert scope['local_descendants_empty'] is False and scope['kernel_observation']=='UNKNOWN'
    assert json.loads(cleanup.read_text())['local_descendants_empty'] # fixture cleanup only
    preview=client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()
    assert not preview['recovery_allowed'] and preview['status']=='BLOCKED'
    assert daily(client,f,63).status_code==409
