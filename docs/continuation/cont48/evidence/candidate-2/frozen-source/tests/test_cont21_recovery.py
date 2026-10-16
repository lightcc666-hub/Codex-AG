"""Actual child-process death between gap reservation and ledger publication."""
import json
from pathlib import Path
import subprocess
import sys
import time
from datetime import timedelta

from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_portfolio_research import post


def test_gap_recovery_process_death_retains_identity_and_commits_once(client,app,monkeypatch,tmp_path):
    f=prepare_shadow(client,app,monkeypatch)
    for index in (62,63):
        response=daily(client,f,index)
        assert response.status_code==200,response.text
    prior=response.json()['result']
    marker=tmp_path/'gap-reserved'
    script='''
import sys,time
from pathlib import Path
from datetime import datetime
from apps.api import shadow_runtime as runtime,shadow_engine
runtime.clock=lambda:datetime.fromisoformat(sys.argv[4])
def stop_before_compute(*args,**kwargs):
    Path(sys.argv[5]).write_text('durable gap reservation')
    while True:time.sleep(.05)
shadow_engine.recover_missing_session=stop_before_compute
runtime.recover_through(Path(sys.argv[1]),sys.argv[2],sys.argv[3],'OWNER','synthetic process-death fixture')
'''
    process=subprocess.Popen([sys.executable,'-c',script,str(app.state.var_dir),f['strategy']['id'],f['dates'][64],f['clock'][0].isoformat(),str(marker)],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+20
        while not marker.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert marker.exists(),'child did not reach durable gap reservation'
        records=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
        before=next(r for r in records if r['trade_date']==f['dates'][64])
        assert before['status']=='RUNNING' and before['fence']==1
        process.kill();process.wait(timeout=5)
        assert process.returncode!=0
    finally:
        if process.poll() is None:process.kill()
        process.communicate(timeout=5)
    f['clock'][0]+=timedelta(seconds=46)
    body={'through_date':f['dates'][64],'reason':'synthetic killed-worker recovery'}
    response=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',body)
    assert response.status_code==200,response.text
    after=response.json()['items'][0]
    assert after['id']==before['id'] and after['fence']==2
    assert after['status']=='RECONCILED_MISSING'
    assert after['decision_id'] is None and after['actual_decision_at'] is None
    assert after['result']['canonical_ledger'][:len(prior['canonical_ledger'])]==prior['canonical_ledger']
    assert after['result']['canonical_fills']==prior['canonical_fills']
    duplicate=post(client,'/shadow-strategies/'+f['strategy']['id']+'/recover',body)
    assert duplicate.status_code==200 and duplicate.json()['items']==[]
    with database(app.state.var_dir) as connection:
        events=connection.execute("SELECT data FROM shadow_events WHERE kind='GAP_RECOVERY_COMMITTED' AND account_id=?",(f['account']['id'],)).fetchall()
        assert len(events)==1 and json.loads(events[0][0])['run_id']==after['id']
