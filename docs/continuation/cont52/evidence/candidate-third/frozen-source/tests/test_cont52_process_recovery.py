"""Real subprocess termination; lease expiry is a declared controlled fault input."""
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from apps.api.core import database
from apps.api import queue_clock
from apps.api.comparison_research import execute_comparison
from test_comparison_research import prepare_comparison, claim, complete
from test_cont52_integration import protocol
from test_portfolio_research import ok, post


def test_process_interruption_keeps_slots_and_budget_and_fences_retry(client, app, tmp_path, monkeypatch):
    old, body, data = prepare_comparison(client, app)
    proposal = {'name':'CONT52 actual process failure', 'question':'Preserve unknown execution and charge',
        'dataset_id':data['id'], 'horizon':old['content']['common_conditions']['label_definition']['horizon'],
        'members':[{'member_id':'fixed','name':'fixed five arms','family':'COMPARISON'}],
        'budget':{'logical_runs':1,'candidate_fits':0,'comparison_arms':35,'reproductions':0}}
    preview=ok(client,'/research-campaigns/preview',proposal)
    campaign=ok(client,'/research-campaigns',{**proposal,'expected_preview_sha256':preview['preview_sha256']})
    manifest=ok(client,'/portfolio-comparisons',{**body,'execution_stress':protocol(),
        'campaign':{'campaign_id':campaign['id'],'campaign_sha256':campaign['protocol']['sha256'],'member_id':'fixed'}})
    first=claim(client,app,manifest)
    jobfile=tmp_path/'process-job.json';jobfile.write_text(json.dumps(first))
    marker=tmp_path/'checkpoint-ready'
    script=tmp_path/'interrupted-worker.py'
    script.write_text('''import json,sys,time,uuid
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.comparison_research import execute_comparison
var,jobfile,marker=map(Path,sys.argv[1:]);job=json.loads(jobfile.read_text());app=create_app(var)
with TestClient(app) as c:
 def transport(snapshot):
  r=c.post('/api/v1/internal/jobs/'+job['id']+'/comparison-progress',json={'worker_id':job['worker'],'fence':job['fence'],'snapshot':snapshot},headers={'Authorization':'Bearer '+app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())})
  r.raise_for_status()
  if snapshot and any(s['status']=='RUNNING_UNKNOWN' for s in snapshot['slots']):
   marker.write_text('persisted RUNNING_UNKNOWN via API')
   while True: time.sleep(.1)
  return r.json()
 execute_comparison(job['payload'],var,progress_transport=transport)
''')
    with (tmp_path/'interrupted-worker.log').open('w') as log:
        child=subprocess.Popen([sys.executable,str(script),str(app.state.var_dir),str(jobfile),str(marker)],stdout=log,stderr=subprocess.STDOUT,
            env={**os.environ,'PYTHONPATH':str(Path(__file__).resolve().parents[1])})
        try:
            deadline=time.monotonic()+20
            while not marker.exists() and child.poll() is None and time.monotonic()<deadline:time.sleep(.05)
            assert marker.exists(),(tmp_path/'interrupted-worker.log').read_text()
            child.kill();child.wait(timeout=5)
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=5)
    first_progress=client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/execution-progress').json()
    slots=first_progress['sessions'][0]['snapshot']['slots']
    assert len(slots)==35 and sum(s['status']=='RUNNING_UNKNOWN' for s in slots)==1
    assert sum(s['status']=='NOT_EXECUTED' for s in slots)==34
    assert client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/report').status_code==409
    # Accelerate only the expiry input; actual recovery, fencing and campaign hooks run.
    def expired(c):return c.execute("SELECT * FROM jobs WHERE id=? AND status='RUNNING'",(first['id'],)).fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(queue_clock,'expired_jobs',expired)
        second=ok(client,'/internal/jobs/claim',{'worker_id':'comparison-runner'},app,'research_worker')['job']
    assert second['id']==first['id'] and second['attempt']==2 and second['fence']>first['fence']
    stale=post(client,'/internal/jobs/'+first['id']+'/comparison-progress',
        {'worker_id':first['worker'],'fence':first['fence'],'snapshot':None},app,'research_worker')
    assert stale.status_code==409
    result=execute_comparison(second['payload'],app.state.var_dir)
    assert complete(client,app,second,result).json()['status']=='SUCCEEDED'
    retained=client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/execution-progress').json()
    assert len(retained['sessions'])==2 and retained['sessions'][0]['snapshot']==first_progress['sessions'][0]['snapshot']
    assert retained['sessions'][1]['snapshot']['complete'] is True
    summary=client.get('/api/v1/research-campaigns/'+campaign['id']).json()['summary']
    assert summary['used']=={'logical_runs':1,'candidate_fits':0,'comparison_arms':35,'reproductions':0}
    assert summary['physical_attempts_since_registration']==2
    assert post(client,'/portfolio-comparisons/'+manifest['id']+'/reproduce',{}).status_code==409
    assert ok(client,'/portfolio-comparisons/'+manifest['id']+'/runs',{})['id']==first['id']
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM comparison_reports WHERE job_id=?',(first['id'],)).fetchone()[0]==1
    (tmp_path/'recovery-receipt.json').write_text(json.dumps({'real_child_exit':child.returncode,'lease_expiry':'CONTROLLED_INPUT_NOT_NATURAL_WAIT','physical_attempts':2,'logical_runs':1,'comparison_arms_charged':35,'retained_sessions':2,'single_publication':True},indent=2))
