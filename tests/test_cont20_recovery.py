"""Real child-process termination after a durable reservation, before publication."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from datetime import timedelta

from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow,daily


def test_killed_process_keeps_expired_reservation_without_automatic_takeover(client,app,monkeypatch,tmp_path):
    f=prepare_shadow(client,app,monkeypatch)
    marker=tmp_path/'child-reserved'
    script='''
import sys,time
from pathlib import Path
from datetime import datetime
from apps.api import shadow_runtime as runtime,shadow_engine
runtime.clock=lambda:datetime.fromisoformat(sys.argv[4])
def stopped_after_reservation(*args,**kwargs):
    Path(sys.argv[5]).write_text('reservation committed')
    while True:time.sleep(.05)
shadow_engine.advance_shadow=stopped_after_reservation
runtime.advance(Path(sys.argv[1]),sys.argv[2],sys.argv[3])
'''
    process=subprocess.Popen([sys.executable,'-c',script,str(app.state.var_dir),f['strategy']['id'],f['dates'][62],f['clock'][0].isoformat(),str(marker)],cwd=Path(__file__).resolve().parents[1],stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    try:
        deadline=time.monotonic()+20
        while not marker.exists() and process.poll() is None and time.monotonic()<deadline:time.sleep(.02)
        assert marker.exists(), 'child did not reach committed reservation'
        before=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items'][0]
        assert before['status']=='RUNNING' and before['fence']==1
        process.kill();process.wait(timeout=5)
        assert process.returncode!=0
    finally:
        if process.poll() is None:process.kill()
        process.communicate(timeout=5)
    # The only clock substitution is in this clearly synthetic fault fixture.
    f['clock'][0]+=timedelta(seconds=46)
    response=daily(client,f,62)
    assert response.status_code==200,response.text
    after=response.json()
    assert after['id']==before['id'] and after['decision_id']==before['decision_id']
    assert after==before and after['fence']==1 and after['status']=='RUNNING'
    blocked=daily(client,f,63)
    assert blocked.status_code==409 and blocked.json()['error']['code']=='SHADOW_RUN_UNRESOLVED'
    from apps.api.shadow_recovery import preview
    evidence=preview(app.state.var_dir,before['id'])
    assert evidence['status']=='BLOCKED' and evidence['recovery_allowed'] is False
    assert evidence['automatic_retry'] is False and evidence['changes_applied'] is False
    assert 'SHADOW_PROCESS_TREE_EXIT_UNPROVEN' in evidence['blockers']
    assert 'SHADOW_STORAGE_ROLLBACK_UNPROVEN' in evidence['blockers']
    with database(app.state.var_dir) as connection:
        events=connection.execute("SELECT data FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED' AND account_id=?",(f['account']['id'],)).fetchall()
        assert events==[]
        assert connection.execute('SELECT status,fence FROM shadow_daily_runs WHERE id=?',(before['id'],)).fetchone()[:]==('RUNNING',1)
