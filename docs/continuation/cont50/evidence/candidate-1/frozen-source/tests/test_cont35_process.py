"""Actual child-process exits at the new consumption transaction boundaries."""
import json
import os
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.core import database
from tests.test_cont35_independent import golden, failed, approve, snapshot, run


@pytest.mark.parametrize('window,code',[('before_commit',61),('after_commit',62)])
def test_actual_exit_preserves_atomic_consumption_and_queryable_outcome(client,golden,window,code):
    old,_=failed(client,golden);new=golden(7)
    assert approve(client,new).status_code==201
    original_old=snapshot(client,old)
    var=client.app.state.var_dir
    child=r'''
import os,sys
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import research_failures
from apps.api.core import after_commit
var,batch,window=sys.argv[1:]
app=create_app(var)
original=research_failures.consume
def crash(c,b,j):
    original(c,b,j)
    if window=='before_commit':os._exit(61)
    after_commit(var,lambda:os._exit(62))
research_failures.consume=crash
with TestClient(app) as client:
    client.post('/api/v1/research-batches/'+batch+'/runs',json={},headers={'Authorization':'Bearer '+app.state.tokens['owner'],'Idempotency-Key':'crash-'+window})
raise AssertionError('crash point not reached')
'''
    result=subprocess.run([sys.executable,'-c',child,str(var),new['id'],window],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=40)
    assert result.returncode==code,result.stdout+result.stderr
    assert snapshot(client,old)==original_old
    with database(var) as c:
        batch=dict(c.execute('SELECT * FROM research_batches WHERE id=?',(new['id'],)).fetchone())
        receipts=c.execute('SELECT * FROM research_failure_consumptions WHERE batch_id=?',(new['id'],)).fetchall()
        jobs=c.execute("SELECT * FROM jobs WHERE json_extract(payload,'$.batch_id')=?",(new['id'],)).fetchall()
    if window=='before_commit':
        assert batch['job_id'] is None and not receipts and not jobs
        assert snapshot(client,new)['reserved_attempts']==0
    else:
        assert len(receipts)==len(jobs)==1 and batch['job_id']==jobs[0]['id']==receipts[0]['job_id']
        assert snapshot(client,new)['reserved_attempts']==2
    # The HTTP key remains UNKNOWN/PENDING after process death. Query business
    # outcome first; do not pretend middleware and business commits are atomic.
    same=client.post('/api/v1/research-batches/'+new['id']+'/runs',json={},headers={'Idempotency-Key':'crash-'+window})
    assert same.status_code==409
    if window=='after_commit':
        replay=run(client,new)
        assert replay.status_code==202 and replay.json()['existing'] and replay.json()['job_id']==batch['job_id']
        with database(var) as c:assert c.execute('SELECT COUNT(*) FROM research_failure_consumptions WHERE batch_id=?',(new['id'],)).fetchone()[0]==1
