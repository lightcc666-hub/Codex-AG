"""Real synthetic API payloads consumed by the Chinese view, without a browser."""
import json
import os
import subprocess
from pathlib import Path
from tests.test_shadow_runtime import prepare_shadow,daily


def test_actual_api_to_chinese_reconciliation(client,app,monkeypatch,tmp_path):
    f=prepare_shadow(client,app,monkeypatch)
    assert daily(client,f,62).status_code==200
    response=daily(client,f,64)
    assert response.status_code==200,response.text
    response=client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']})
    assert response.status_code==200
    runs=response.json()['items']
    assert len(runs)==3
    assert any(r['completion_state']=='RECONCILED_MISSING' for r in runs)
    repeat=daily(client,f,64);assert repeat.status_code==200
    assert client.get('/api/v1/shadow-runs',params={'strategy_version':f['strategy']['id']}).json()['items']==runs
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').json()
    assert health['effective_forward_days']==0 and health['live_enabled'] is False
    fixture=tmp_path/'api-responses.json'
    fixture.write_text(json.dumps({'strategy_id':f['strategy']['id'],'runs':runs,'effective_forward_days':health['effective_forward_days']}))
    result=subprocess.run(['node','--test','tests/shadowReconciliation.test.mjs'],cwd=Path(__file__).resolve().parents[1]/'apps/web',env={**os.environ,'SHADOW_RECONCILIATION_FIXTURE':str(fixture),'SHADOW_RECONCILIATION_HTML':str(tmp_path/'Chinese-view.html')},capture_output=True,text=True,timeout=30)
    (tmp_path/'render-test.log').write_text(result.stdout+result.stderr)
    assert result.returncode==0,result.stdout+result.stderr
