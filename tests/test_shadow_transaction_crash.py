"""SIGKILL at explicit transaction boundaries in fresh synthetic Linux processes."""
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

import pytest

CASES=('reservation_uncommitted','daily_uncommitted','gap_uncommitted','committed_response_lost')


def phase(root,case,verify=False):
    from contextlib import contextmanager
    from datetime import datetime,timedelta
    import threading
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    from apps.api import shadow_runtime as runtime
    from apps.api.core import database,digest
    from tests.test_shadow_runtime import prepare_shadow,daily
    from tests.test_portfolio_research import ok,post

    root=Path(root);var=root/'synthetic-var';app=create_app(var)
    with pytest.MonkeyPatch.context() as patch,TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        if not verify:
            f=prepare_shadow(client,app,patch)
            assert daily(client,f,62).status_code==200
            previous=daily(client,f,63);assert previous.status_code==200,previous.text
            assert previous.json()['result']['canonical_fills'], 'baseline must contain actual synthetic fills'
            with database(var) as c:
                state=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
                baseline={'state':state,'integrity':runtime.check_history(c,f['account']['id'])}
            (root/'baseline.json').write_text(json.dumps(baseline))
            (root/'fixture.json').write_text(json.dumps({**f,'clock':[f['clock'][0].isoformat()]}))
            f['clock'][0]+=timedelta(seconds=1)

            def hold(c,**evidence):
                assert c is None or c.in_transaction
                marker=root/'ready.pending'
                marker.write_text(json.dumps({'pid':os.getpid(),'case':case,'transaction_open':c is not None,**evidence}))
                marker.replace(root/'ready.json') # publish only complete marker bytes
                threading.Event().wait() # parent kills this exact child PID, not an exception rollback

            original_event=runtime.event
            def event(c,account,kind,data):
                result=original_event(c,account,kind,data)
                if case=='reservation_uncommitted' and kind=='RUN_RESERVED':hold(c,kind=kind)
                return result
            patch.setattr(runtime,'event',event)
            original_save=runtime.save_run;published=[False]
            def save(c,row,data,status):
                if status in ('COMPLETED','RECONCILED_MISSING'):
                    # State, lease clear and commit-event SQL have executed; transaction not committed.
                    if case in ('daily_uncommitted','gap_uncommitted'):
                        assert status==('RECONCILED_MISSING' if case=='gap_uncommitted' else 'COMPLETED')
                        hold(c,kind=status,uncommitted_result_sha256=digest(data['result']))
                    result=original_save(c,row,data,status)
                    if case=='committed_response_lost':
                        (root/'expected.json').write_text(json.dumps(result));published[0]=True
                    return result
                return original_save(c,row,data,status)
            patch.setattr(runtime,'save_run',save)
            original_database=runtime.database
            @contextmanager
            def database_boundary(*args,**kwargs):
                with original_database(*args,**kwargs) as c:yield c
                if published[0]:
                    published[0]=False
                    # Prove business commit is visible to a separate connection before kill.
                    with database(var) as read:
                        actual=read.execute('SELECT status FROM shadow_daily_runs WHERE strategy_id=? AND trade_date=?',(f['strategy']['id'],f['dates'][64])).fetchone()[0]
                        assert actual=='COMPLETED'
                    hold(None,kind='COMMITTED_BEFORE_HTTP_RESPONSE')
            patch.setattr(runtime,'database',database_boundary)
            requested=65 if case=='gap_uncommitted' else 64
            client.post('/api/v1/shadow-runs',json={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][requested]},headers={'Idempotency-Key':'crash-request'})
            raise AssertionError('fault marker was never reached')

        f=json.loads((root/'fixture.json').read_text())
        # Controlled two-hour advance exceeds leases, but is not authority to take over.
        now=datetime.fromisoformat(f['clock'][0])+timedelta(hours=2)
        patch.setattr(runtime,'clock',lambda:now)
        baseline=json.loads((root/'baseline.json').read_text())
        def snapshot():
            with database(var) as c:
                assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'
                state=c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]
                runs=[dict(r) for r in c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(f['strategy']['id'],))]
                integrity=runtime.check_history(c,f['account']['id'])
                events=[dict(r) for r in c.execute("SELECT * FROM shadow_events WHERE account_id=? AND kind IN ('DAILY_RUN_COMMITTED','GAP_RECOVERY_COMMITTED')",(f['account']['id'],))]
            assert len(runs)==len({r['trade_date'] for r in runs})
            return {'state':state,'runs':runs,'integrity':integrity,'commits':events}
        before=snapshot();state=json.loads(before['state']);old=json.loads(baseline['state'])
        if case=='reservation_uncommitted':
            assert before['state']==baseline['state'] and before['integrity']==baseline['integrity']
            assert len(before['runs'])==len(before['commits'])==2
        elif case=='committed_response_lost':
            assert len(before['runs'])==len(before['commits'])==3
            assert before['runs'][-1]['status']=='COMPLETED' and state['session_date']==f['dates'][64]
            assert state['engine_result']['canonical_ledger'][:len(old['engine_result']['canonical_ledger'])]==old['engine_result']['canonical_ledger']
            result=client.get('/api/v1/shadow-runs/'+before['runs'][-1]['id'])
            assert result.status_code==200 and result.json()==json.loads((root/'expected.json').read_text())
        else:
            assert before['state']==baseline['state'] and len(before['commits'])==2
            assert len(before['runs'])==3 and before['runs'][-1]['status']=='RUNNING'
            unresolved=before['runs'][-1]
            assert unresolved['fence']==1 and json.loads(unresolved['content']).get('result') is None
            preview=client.get('/api/v1/shadow-runs/'+unresolved['id']+'/recovery-preview')
            assert preview.status_code==200,preview.text
            evidence=preview.json()
            assert evidence['ledger_integrity']=='SAVED_LEDGER_INTERNALLY_VERIFIED'
            assert evidence['status']=='BLOCKED' and not evidence['recovery_allowed'] and not evidence['automatic_retry']
            assert 'SHADOW_PROCESS_TREE_EXIT_UNPROVEN' in evidence['blockers']
            assert 'SHADOW_STORAGE_ROLLBACK_UNPROVEN' in evidence['blockers']
            (root/'recovery-preview.json').write_text(json.dumps(evidence))
            for path,body in [('/shadow-runs',{'strategy_version':f['strategy']['id'],'trade_date':f['dates'][65]}),
                              ('/shadow-strategies/'+f['strategy']['id']+'/recover',{'through_date':f['dates'][64],'reason':'synthetic negative proof; no force clear'}),
                              ('/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'synthetic negative proof; no force clear'})]:
                blocked=post(client,path,body)
                assert blocked.status_code==409,blocked.text
                assert blocked.json()['error']['code']=='SHADOW_RUN_UNRESOLVED'
        fills=state['engine_result']['canonical_fills']
        old_fills=old['engine_result']['canonical_fills']
        assert fills[:len(old_fills)]==old_fills
        assert len(fills)==len({fill['fill_id'] for fill in fills}), 'duplicate synthetic fill identity'
        # Preserve the original key: no blind new-key execution of unknown outcome.
        requested=65 if case=='gap_uncommitted' else 64
        for _ in range(2):
            retry=client.post('/api/v1/shadow-runs',json={'strategy_version':f['strategy']['id'],'trade_date':f['dates'][requested]},headers={'Idempotency-Key':'crash-request'})
            assert retry.status_code==409 and retry.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
        assert snapshot()==before,'queries and refused retries must not change ledger or daily facts'
        review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
        assert review['content']['effective_real_observation_days']==0 and not review['content']['live_permission']
        health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
        assert health.status_code==200 and health.json()['effective_forward_days']==0
        (root/'verification.json').write_text(json.dumps({'case':case,'verifier_pid':os.getpid(),'daily_records':len(before['runs']),'committed_days':len(before['commits']),'state_sha256':digest(state),'real_days':0,'same_key':'REQUEST_OUTCOME_UNKNOWN','ledger_atomic':True},indent=2))


@pytest.mark.skipif(sys.platform!='linux',reason='actual Linux SIGKILL evidence only')
@pytest.mark.parametrize('case',CASES)
def test_sigkill_transaction_atomicity(tmp_path,case):
    repo=Path(__file__).resolve().parents[1]
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'synthetic-var'),'PYTHONPATH':str(repo)+os.pathsep+str(repo/'tests')}
    args=[sys.executable,str(Path(__file__).resolve()),str(tmp_path),case]
    with (tmp_path/'interrupted.log').open('w') as log:
        child=subprocess.Popen(args,cwd=repo,env=env,stdout=log,stderr=subprocess.STDOUT)
        try:
            deadline=time.monotonic()+90
            while not (tmp_path/'ready.json').exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.05)
            assert (tmp_path/'ready.json').exists(),(tmp_path/'interrupted.log').read_text()
            marker=json.loads((tmp_path/'ready.json').read_text());assert marker['pid']==child.pid and marker['case']==case
            child.kill();child.wait(timeout=10)
            assert child.returncode==-signal.SIGKILL
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=10)
    with (tmp_path/'verified.log').open('w') as log:
        checked=subprocess.run(args+['verify'],cwd=repo,env=env,stdout=log,stderr=subprocess.STDOUT,timeout=60)
    assert checked.returncode==0,(tmp_path/'verified.log').read_text()
    (tmp_path/'process-exits.json').write_text(json.dumps({'interrupted_pid':child.pid,'killed_exit':child.returncode,'verification_exit':checked.returncode}))


if __name__=='__main__':phase(sys.argv[1],sys.argv[2],len(sys.argv)>3)
