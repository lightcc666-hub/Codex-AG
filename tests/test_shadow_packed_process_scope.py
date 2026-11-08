"""Synthetic descendants and legacy frozen pause compatibility; no host changes."""
import json
import sys

import pytest
from apps.api import shadow_sessions, shadow_runtime as runtime
from apps.api.core import database
from tests.test_shadow_packed_session import managed, counts
from tests.test_shadow_frozen_session import managed as v1_managed
from tests import test_shadow_explicit_retry as retry
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import post, ok

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux managed synthetic process scope only')


@pytest.mark.parametrize('uncertain',[False,True])
def test_actual_double_fork_requires_observed_empty_descendants(managed,monkeypatch,tmp_path,uncertain):
    client,app,f=managed
    with retry.failing_worker(monkeypatch,tmp_path):
        worker=tmp_path/'failed-worker.py'
        worker.write_text(worker.read_text().replace("    raise OSError('explicit synthetic test fault')", """    import time
    child=os.fork()
    if child==0:
        os.setsid()
        if os.fork()==0:
            time.sleep(2);os._exit(0)
        os._exit(0)
    os.waitpid(child,0)
    raise OSError('explicit synthetic test fault')"""))
        if uncertain:
            supervisor=tmp_path/'failed-supervisor.py'
            supervisor.write_text(supervisor.read_text().replace('shadow_compute.supervised_worker(persistent=True)',
                'from apps.api import shadow_process_scope\noriginal=shadow_process_scope.reap_descendants\nshadow_process_scope.reap_descendants=lambda:original(budget=0)\ntry:shadow_compute.supervised_worker(persistent=True)\nfinally:\n shadow_process_scope.reap_descendants=original\n original()'))
        response=daily(client,f,62)
    assert response.status_code==409,response.text
    with database(app.state.var_dir) as c:row=c.execute('SELECT * FROM shadow_daily_runs').fetchone()
    session=shadow_sessions.get(app.state.var_dir,row['id'])
    if uncertain:
        assert session.state=='UNKNOWN' and counts(app.state.var_dir)==(1,0)
        assert not client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()['recovery_allowed']
    else:
        assert session.state=='FAILURE_CHECKPOINTED'
        scope=session.failure_receipt['process_scope']
        assert scope['local_descendants_empty'] and scope['kernel_observation']=='ECHILD'
        assert scope['signalled_pids'] and scope['reaped'] and not scope['tree_exit_proven']
        p=retry.preview(client,row['id'])
        response=post(client,'/shadow-runs/'+row['id']+'/retry',retry.body(p))
        assert response.status_code==200,response.text
        assert counts(app.state.var_dir)==(2,1)


def test_v1_paused_misclick_preserves_old_result_and_control_anchor(v1_managed):
    client,app,f=v1_managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    path='/shadow-accounts/'+f['account']['id']
    assert ok(client,path+'/pause',{'reason':'核对旧版合成模式'})['supervisor_control']['status']=='CHECKPOINTED'
    with database(app.state.var_dir) as c:before=runtime.check_history(c,f['account']['id'])
    response=daily(client,f,63)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_SESSION_PAUSED'
    assert daily(client,f,62).json()==first.json()
    with database(app.state.var_dir) as c:
        assert runtime.check_history(c,f['account']['id'])==before
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==1
    assert ok(client,path+'/resume',{'reason':'原监督者核验后继续'})['supervisor_control']['status']=='CHECKPOINTED'
    response=daily(client,f,63);assert response.status_code==200,response.text


def test_paused_request_across_missing_days_requires_explicit_gap_action(managed):
    client,app,f=managed
    first=daily(client,f,62);assert first.status_code==200,first.text
    path='/shadow-accounts/'+f['account']['id']
    ok(client,path+'/pause',{'reason':'预先暂停，不自动补漏'})
    with database(app.state.var_dir) as c:before=runtime.check_history(c,f['account']['id'])
    response=daily(client,f,65)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_SESSION_PAUSED'
    with database(app.state.var_dir) as c:
        assert runtime.check_history(c,f['account']['id'])==before
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==1
    assert counts(app.state.var_dir)==(1,1)
    recovered=ok(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',
                 {'through_date':f['dates'][64],'reason':'用户明确核对两个合成缺日'})
    assert recovered['account_remains_paused'] and len(recovered['items'])==2
    assert all(r['status']=='RECONCILED_MISSING' and r['actual_decision_at'] is None for r in recovered['items'])
    assert recovered['items'][-1]['result']['canonical_fills']==first.json()['result']['canonical_fills']
    ok(client,path+'/resume',{'reason':'完成核对后明确继续'})
    result=daily(client,f,65);assert result.status_code==200,result.text
    assert counts(app.state.var_dir)==(4,4)
