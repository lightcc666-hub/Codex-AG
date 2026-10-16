"""Actual process death before/after append commit, with unchanged machine facts."""
import json
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.core import database
from tests.test_cont35_independent import golden,failed,snapshot

@pytest.mark.parametrize('window,code',[('before_commit',71),('after_commit',72)])
def test_actual_revision_commit_death_is_queryable_without_reexecution(client,golden,window,code):
    old,_=failed(client,golden);var=client.app.state.var_dir
    record=client.get('/api/v1/research-failures').json()['items'][0]
    path='/api/v1/research-failures/'+record['id']+'/revisions'
    head=client.get(path).json()['head_sha256'];before=snapshot(client,old)
    body={'expected_head_sha256':head,'attribution':'Observed sample precondition only','applicability':'Only fixed synthetic five dates','reason':'Preserve original and mark operator dispute',
          'disposition':'DISPUTED','evidence_refs':[{'batch_id':old['id'],'manifest_sha256':old['manifest_hash']}], 'confirmation':'APPEND_ATTRIBUTION_KEEP_ORIGINAL'}
    with database(var) as c:
        base_before=dict(c.execute('SELECT * FROM research_failure_records WHERE id=?',(record['id'],)).fetchone())
        jobs_before=c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    child=r'''
import os,sys,json
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import research_failure_revisions as revisions
from apps.api.core import after_commit
var,path,body,window=sys.argv[1:]
app=create_app(var);original=revisions.append_revision
def crash(*args,**kwargs):
    result=original(*args,**kwargs)
    if window=='before_commit':os._exit(71)
    after_commit(var,lambda:os._exit(72))
    return result
revisions.append_revision=crash
with TestClient(app) as client:
    client.post(path,json=json.loads(body),headers={'Authorization':'Bearer '+app.state.tokens['owner'],'Idempotency-Key':'revision-crash-'+window})
raise AssertionError('crash not reached')
'''
    result=subprocess.run([sys.executable,'-c',child,str(var),path,json.dumps(body),window],cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=40)
    assert result.returncode==code,result.stdout+result.stderr
    history=client.get(path);assert history.status_code==200,history.text
    assert len(history.json()['items'])==(0 if window=='before_commit' else 1)
    if window=='before_commit':assert history.json()['head_sha256']==head
    else:assert history.json()['current_revision']['disposition']=='DISPUTED'
    replay=client.post(path,json=body,headers={'Idempotency-Key':'revision-crash-'+window});assert replay.status_code==409
    assert snapshot(client,old)==before
    with database(var) as c:
        assert dict(c.execute('SELECT * FROM research_failure_records WHERE id=?',(record['id'],)).fetchone())==base_before
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==jobs_before
