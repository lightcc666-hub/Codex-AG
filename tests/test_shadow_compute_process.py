"""Real isolated synthetic computation through actual shadow API handlers."""
import copy
import os
import signal
import sys
from datetime import timedelta

import pytest
from apps.api import shadow_compute,shadow_engine,shadow_runtime
from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import ok,post

pytestmark=pytest.mark.skipif(sys.platform!='linux',reason='Linux subprocess implementation only')


def setup_process(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    config={**copy.deepcopy(f['config']),'compute_mode':'SUBPROCESS_SYNTHETIC'}
    f['strategy']=ok(client,'/shadow-strategies',config)
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    return f


def test_actual_subprocess_daily_gap_and_exact_engine_equivalence(client,app,monkeypatch,tmp_path):
    f=setup_process(client,app,monkeypatch)
    original=shadow_compute.execute;seen=[]
    def compared(operation,payload,binding,started):
        function=shadow_engine.advance_shadow if operation=='advance' else shadow_engine.recover_missing_session
        expected=function(**payload)
        value,receipt=original(operation,payload,binding,started)
        assert value==expected
        assert receipt['pid']!=os.getpid() and receipt['root_exited'] and receipt['exit_code']==0
        assert not receipt['tree_exit_proven'] and not receipt['recovery_allowed']
        seen.append((operation,receipt['pid']))
        return value,receipt
    monkeypatch.setattr(shadow_compute,'execute',compared)
    popen=shadow_compute.subprocess.Popen;envs=[];directories=[]
    def spawn(*args,**kw):
        envs.append(kw['env']);directories.append(kw['cwd'])
        assert kw['close_fds'] and '-I' in args[0]
        assert set(kw['env'])=={'OPENBLAS_NUM_THREADS','OMP_NUM_THREADS','PYTHONIOENCODING'}
        return popen(*args,**kw)
    monkeypatch.setattr(shadow_compute.subprocess,'Popen',spawn)
    previous=[]
    for i in (62,63,65):
        response=daily(client,f,i);assert response.status_code==200,response.text
        value=response.json();assert value['result']['canonical_ledger'][:len(previous)]==previous
        previous=value['result']['canonical_ledger']
        assert daily(client,f,i).json()==value
    assert [x[0] for x in seen]==['advance','advance','gap','advance'] and len({x[1] for x in seen})==4
    assert value['result']['canonical_fills']
    assert len(value['result']['canonical_fills'])==len({x['fill_id'] for x in value['result']['canonical_fills']})
    assert not any(x['date']==f['dates'][64] for x in value['result']['canonical_fills'])
    runs=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(runs)==4 and runs[2]['completion_state']=='RECONCILED_MISSING'
    assert all(r['compute_process']['root_exited'] and not r['compute_process']['tree_exit_proven'] for r in runs)
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0 and not review['content']['live_permission']
    from pathlib import Path
    assert all(not Path(d).exists() for d in directories)
    import json
    (tmp_path/'compute-receipt.json').write_text(json.dumps({'children':seen,'exact_equivalence':True,'real_days':0,'tree_exit_proven':False}))


@pytest.mark.parametrize('fault',['kill_before_go','forged_result','timeout','engine_failure','bad_state_hash','wrong_day','changed_prefix','kill_cleanup_error','close_cleanup_error'])
def test_unknown_child_result_preserves_reservation_and_blocks_takeover(client,app,monkeypatch,fault):
    f=setup_process(client,app,monkeypatch)
    assert daily(client,f,62).status_code==200
    original=shadow_compute.execute
    def failing(operation,payload,binding,started):
        def bound(evidence):
            started(evidence)
            if fault=='kill_before_go':os.kill(evidence['pid'],signal.SIGKILL)
            if fault in ('timeout','kill_cleanup_error'):
                # A real child receives SIGSTOP; deadline cleanup kills only this child.
                os.kill(evidence['pid'],signal.SIGSTOP)
        if fault=='engine_failure':
            payload=copy.deepcopy(payload);payload['frozen']['model_sha256']='0'*64
        return original(operation,payload,binding,bound)
    monkeypatch.setattr(shadow_compute,'execute',failing)
    if fault in ('timeout','kill_cleanup_error'):monkeypatch.setattr(shadow_compute,'TIMEOUT_SECONDS',2)
    if fault in ('kill_cleanup_error','close_cleanup_error'):
        popen=shadow_compute.subprocess.Popen
        def altered(*args,**kwargs):
            child=popen(*args,**kwargs)
            if fault=='kill_cleanup_error':
                kill=child.kill
                def broken_kill():
                    kill() # terminate the actual test child; then inject cleanup error
                    raise OSError('synthetic cleanup failure')
                child.kill=broken_kill
            else:
                stream=child.stdout
                class BrokenClose:
                    def __getattr__(self,key):return getattr(stream,key)
                    def close(self):
                        stream.close()
                        raise OSError('synthetic close failure')
                child.stdout=BrokenClose()
            return child
        monkeypatch.setattr(shadow_compute.subprocess,'Popen',altered)
    if fault in ('forged_result','bad_state_hash','wrong_day','changed_prefix'):
        receive=shadow_compute._receive
        def tamper(*args):
            value=receive(*args)
            if value.get('state')=='RESULT':
                from apps.api.core import digest
                if fault=='forged_result':value['binding']={**value['binding'],'fence':999}
                elif fault=='bad_state_hash':value['result']['state_sha256']='0'*64
                else:
                    if fault=='wrong_day':value['result']['business_date']='2025-01-01'
                    if fault=='changed_prefix':value['result']['canonical_ledger'][0]['cash_delta_cents']+=1
                    value['result']['state_sha256']=digest({k:v for k,v in value['result'].items() if k!='state_sha256'})
                value['result_sha256']=shadow_compute.sha(value['result'])
            return value
        monkeypatch.setattr(shadow_compute,'_receive',tamper)
    with database(app.state.var_dir) as c:
        before=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
    response=daily(client,f,63)
    assert response.status_code==409,response.text
    assert response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]==before
        row=c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(f['strategy']['id'],f['dates'][63])).fetchone()
        assert row['status']=='RUNNING' and row['fence']==1
        assert c.execute("SELECT COUNT(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",(f['account']['id'],)).fetchone()[0]==1
        import json
        evidence=json.loads(row['content'])['compute_process']
        assert evidence['root_exited'] and not evidence['tree_exit_proven'] and not evidence['recovery_allowed']
        shadow_runtime.check_history(c,f['account']['id'])
    f['clock'][0]+=timedelta(hours=2)
    assert daily(client,f,63).json()['completion_state']=='RUNNING'
    assert daily(client,f,64).status_code==409
    assert post(client,'/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'no tree proof'}).status_code==409
    preview=client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview').json()
    assert preview['status']=='BLOCKED' and not preview['recovery_allowed']


def test_subprocess_result_cannot_publish_after_owner_change(client,app,monkeypatch):
    f=setup_process(client,app,monkeypatch)
    original=shadow_compute.execute
    def handoff(*args,**kwargs):
        result=original(*args,**kwargs)
        monkeypatch.setattr(shadow_runtime,'_PROCESS_SESSION','changed-after-child-exit')
        return result
    monkeypatch.setattr(shadow_compute,'execute',handoff)
    response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_EXECUTION_OWNER_CHANGED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0] is None
        assert c.execute('SELECT status FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()[0]=='RUNNING'


def test_gap_child_interruption_cannot_be_retried_as_missing_day(client,app,monkeypatch):
    f=setup_process(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    original=shadow_compute.execute
    def kill_gap(operation,payload,binding,started):
        def bound(evidence):
            started(evidence)
            if operation=='gap':os.kill(evidence['pid'],signal.SIGKILL)
        return original(operation,payload,binding,bound)
    monkeypatch.setattr(shadow_compute,'execute',kill_gap)
    response=daily(client,f,64)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        rows=list(c.execute('SELECT trade_date,status FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(f['strategy']['id'],)))
        assert [tuple(r) for r in rows]==[(f['dates'][62],'COMPLETED'),(f['dates'][63],'RUNNING')]
        shadow_runtime.check_history(c,f['account']['id'])
    assert daily(client,f,64).status_code==409


def test_pause_before_subprocess_publication_keeps_unresolved(client,app,monkeypatch):
    f=setup_process(client,app,monkeypatch)
    original=shadow_compute.execute
    def paused(*args,**kwargs):
        result=original(*args,**kwargs)
        # Synthetic concurrent control input, without re-entering HTTP mutation lock.
        with database(app.state.var_dir) as c:
            c.execute('UPDATE shadow_accounts SET paused=1 WHERE id=?',(f['account']['id'],))
        return result
    monkeypatch.setattr(shadow_compute,'execute',paused)
    response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_COMPUTE_OUTCOME_UNRESOLVED'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0] is None
        assert c.execute('SELECT status FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()[0]=='RUNNING'
    assert post(client,'/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'root exit is not tree evidence'}).status_code==409
