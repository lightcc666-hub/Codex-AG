"""Independent Linux application processes; synthetic API requests, no sockets/vendor."""
import json
import os
from pathlib import Path
import subprocess
import sys


def run_phase(root,phase):
    from datetime import datetime
    import pytest
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    from apps.api import shadow_runtime
    from apps.api.core import database
    from tests.test_shadow_long_run import prepare_long_shadow
    from tests.test_shadow_runtime import daily
    from tests.test_portfolio_research import ok
    root=Path(root);var=root/'synthetic-var';saved=root/'fixture.json'
    app=create_app(var)
    with pytest.MonkeyPatch.context() as patch, TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        if phase=='first':
            f=prepare_long_shadow(client,app,patch)
            previous=[]
            for index in range(62,122):
                response=daily(client,f,index);assert response.status_code==200,response.text
                value=response.json();ledger=value['result']['canonical_ledger']
                assert ledger[:len(previous)]==previous
                previous=ledger
            f['clock']=[f['clock'][0].isoformat()]
            saved.write_text(json.dumps(f))
            (root/'day60.json').write_text(json.dumps(value))
        else:
            f=json.loads(saved.read_text());f['clock']=[datetime.fromisoformat(f['clock'][0])]
            patch.setattr(shadow_runtime,'clock',lambda:f['clock'][0])
            if phase=='verify':
                restored=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
                assert restored.status_code==200,restored.text
                restored_state=restored.json()
                assert type(restored_state['disk_available_bytes']) is int and restored_state.pop('disk_available_bytes')>0
                prior_state=json.loads((root/'health.json').read_text())
                assert prior_state.pop('disk_available_bytes')>0
                # Compare before new review appends a legitimate audit event.
                assert restored_state==prior_state
            old=json.loads((root/'day60.json').read_text())
            response=daily(client,f,121);assert response.status_code==200,response.text
            assert response.json()==old
            if phase=='resume':
                # Day 61 is absent across the process boundary, never fabricated.
                previous=old['result']['canonical_ledger']
                for index in (123,124):
                    response=daily(client,f,index);assert response.status_code==200,response.text
                    value=response.json();ledger=value['result']['canonical_ledger']
                    assert ledger[:len(previous)]==previous
                    assert daily(client,f,index).json()==value
                    previous=ledger
                (root/'day63.json').write_text(json.dumps(value))
                saved.write_text(json.dumps({**f,'clock':[f['clock'][0].isoformat()]}))
            elif phase=='verify':
                value=json.loads((root/'day63.json').read_text())
                response=daily(client,f,124);assert response.status_code==200,response.text
                assert response.json()==value
            else:raise AssertionError(phase)
            runs=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
            assert len(runs)==len({r['business_date'] for r in runs})==63
            missed=next(r for r in runs if r['business_date']==f['dates'][122])
            assert missed['completion_state']=='RECONCILED_MISSING' and missed['decision_id'] is None
            assert not any(x['date']==f['dates'][122] for x in value['result']['canonical_fills'])
            review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
            assert review['content']['effective_real_observation_days']==0 and not review['content']['live_permission']
            health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health')
            assert health.status_code==200,health.text
            assert health.json()['effective_forward_days']==0 and health.json()['integrity']['status']=='VERIFIED'
            if phase=='resume':(root/'health.json').write_text(json.dumps(health.json()))
            if phase=='verify':
                # Deliberate corruption only of this newly generated synthetic DB.
                with database(var) as c:
                    row=c.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(value['id'],)).fetchone()
                    body=json.loads(row[0]);body.update(synthetic=False,mode='SHADOW',real_forward_verified=True,exclusion_reasons=[],actual_decision_at=f['dates'][124]+'T16:00:00+08:00')
                    c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(body),value['id']))
                rejected=client.post('/api/v1/shadow-reviews',json={'strategy_version':f['strategy']['id']},headers={'Idempotency-Key':'new-corrupt-long-review'})
                assert rejected.status_code==409,rejected.text
                assert rejected.json()['error']['code']=='SHADOW_DAILY_PROVENANCE_INTEGRITY'
                (root/'tamper-rejection.json').write_text(json.dumps(rejected.json()))
    (root/(phase+'-receipt.json')).write_text(json.dumps({'pid':os.getpid(),'phase':phase,'completed':True,'real_observation_days':0}))


def test_long_run_survives_independent_process_exits(tmp_path):
    repo=Path(__file__).resolve().parents[1]
    receipts=[]
    for phase in ('first','resume','verify'):
        with (tmp_path/(phase+'.log')).open('w') as log:
            result=subprocess.run([sys.executable,str(Path(__file__).resolve()),str(tmp_path),phase],
                cwd=repo,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'synthetic-var'),'PYTHONPATH':str(repo)+os.pathsep+str(repo/'tests')},
                stdout=log,stderr=subprocess.STDOUT,timeout=240)
        assert result.returncode==0,(tmp_path/(phase+'.log')).read_text()
        receipts.append(json.loads((tmp_path/(phase+'-receipt.json')).read_text()))
    assert len({x['pid'] for x in receipts})==3
    (tmp_path/'process-evidence.json').write_text(json.dumps({'processes':receipts,'exit_codes':[0,0,0],'transport':'TestClient in independent OS processes','sessions':63,'missing_sessions':1,'native_windows':False},indent=2))


if __name__=='__main__':run_phase(sys.argv[1],sys.argv[2])
