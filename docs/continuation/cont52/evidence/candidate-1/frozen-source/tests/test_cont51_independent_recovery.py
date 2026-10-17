"""Non-author process/authority journeys for fixed prediction protocols."""
from copy import deepcopy
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid

import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.core import database
from test_portfolio_research import ok, post

PROPOSAL={'question':'固定原始预测总体是否可复现？','hypothesis':'故障不会更换方向、截止或清除历史',
 'primary_diagnostic':'IC','diagnostic_spec':{'version':'prediction-diagnostics-v1','group_count':2,
 'score_direction':'HIGHER_IS_BETTER','minimum_cross_section':3,'minimum_group_size':1,'windows':[]},
 'evaluation_cutoff':'2025-12-31T16:00:00+08:00'}

def frozen_subject(client,app,family):
    if family=='MODEL':
        from apps.api.data import demo_payload
        data=ok(client,'/datasets/import',demo_payload().model_dump(mode='json'))
        base={'dataset_id':data['id'],'name':'independent fixed model','lookback':2,'factors':['momentum','volume_ratio'],'candidate_alphas':[.1,1.]}
        route='/model-experiments'
    else:
        from test_walkforward_research import prepare_plan
        _,base,data,_=prepare_plan(client,app)
        base=deepcopy(base);base['name']='independent fixed walkforward';route='/walk-forward-plans'
    base['prediction_protocol']=deepcopy(PROPOSAL)
    if family=='WALKFORWARD':base['prediction_protocol']['evaluation_cutoff']=base['plan']['evaluation_cutoff']
    preview=ok(client,route+'/preview',base)
    subject=ok(client,route,{**base,'expected_preview_sha256':preview['expected_preview_sha256']})
    protocol=subject['prediction_protocol'] if family=='MODEL' else subject['content']['prediction_protocol']
    return route,subject,protocol,base,data

CHILD=r'''
import sys,json,os,uuid
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import artifact_publication as publication
from apps.api.models import execute_model
from apps.api.walkforward_research import execute_development
root=Path(sys.argv[1]);family=sys.argv[2];expected_job=sys.argv[3]
app=create_app(root)
with TestClient(app) as client:
 client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
 def post(path,body):
  response=client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
  assert response.status_code<300,response.text
  return response.json()
 job=post('/internal/jobs/claim',{'worker_id':'cont51-crash-worker'})['job']
 assert job['id']==expected_job
 result=(execute_model if family=='MODEL' else execute_development)(job['payload'],root)
 def exit_after_published_before_activation(var,record,manifest):
  (root/'cont51-crash-observation.json').write_text(json.dumps({'point':'JOURNAL_PUBLISHED_BEFORE_OWNER_ACTIVATION','job_id':job['id'],'fence':job['fence'],'attempt':job['attempt'],'publication_id':record['id'],'owner_kind':record['owner_kind'],'protocol_sha256':job['payload']['prediction_protocol_sha256']}))
  os._exit(73)
 publication._activate=exit_after_published_before_activation
 post('/internal/jobs/'+job['id']+'/complete',{'worker_id':'cont51-crash-worker','fence':job['fence'],'result':result})
 raise RuntimeError('Fault point not reached')
'''

@pytest.mark.parametrize('family',['MODEL','WALKFORWARD'])
def test_real_process_exit_after_publication_recovers_one_fixed_result(client,app,family):
    route,subject,protocol,_,_=frozen_subject(client,app,family)
    run_route=route+'/'+subject['id']+('/runs' if family=='MODEL' else '/development-runs')
    run_key=str(uuid.uuid4())
    queued_response=client.post('/api/v1'+run_route,json={},headers={'Idempotency-Key':run_key})
    assert queued_response.status_code<300,queued_response.text
    queued=queued_response.json()
    root=app.state.var_dir
    done=subprocess.run([sys.executable,'-c',CHILD,str(root),family,queued['id']],cwd=Path(__file__).resolve().parents[1],
        env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','ASHARE_VAR_DIR':str(root)},capture_output=True,text=True,timeout=90)
    (root/'cont51-child-output.log').write_text(done.stdout+'\n'+done.stderr)
    assert done.returncode==73,(done.returncode,done.stdout,done.stderr)
    observation=json.loads((root/'cont51-crash-observation.json').read_text())
    assert observation['protocol_sha256']==protocol['protocol_sha256']
    # The child really terminated. A distinct app startup must recover committed files.
    restarted=create_app(root)
    with TestClient(restarted) as second:
        second.headers['Authorization']='Bearer '+restarted.state.tokens['owner']
        response=second.get('/api/v1/jobs/'+queued['id'])
        assert response.status_code==200,response.text
        job=response.json()
        assert job['status']=='SUCCEEDED',job
        assert job['attempt']==observation['attempt']==1
        detail=second.get('/api/v1'+route+'/'+subject['id']).json()
        if family=='MODEL':evaluation=detail['prediction_evaluation'];recovered_protocol=detail['prediction_protocol']
        else:
            evaluation=second.get('/api/v1'+route+'/'+subject['id']+'/development-report').json()['content']['prediction_evaluation']
            recovered_protocol=detail['content']['prediction_protocol']
        assert recovered_protocol==protocol
        assert evaluation['protocol_sha256']==protocol['protocol_sha256'] and evaluation['run_id']==queued['id']
        assert evaluation['status']=='COMPUTED' and evaluation['live_authorized'] is False
        # A lost enqueue response is recovered with the original transport key.
        repeated=second.post('/api/v1'+run_route,json={},headers={'Idempotency-Key':run_key})
        assert repeated.status_code==queued_response.status_code and repeated.json()==queued
        new_key=post(second,run_route,{})
        if family=='MODEL':assert new_key.status_code==409 and 'MODEL_ALREADY_QUEUED' in new_key.text
        else:assert new_key.json()['id']==queued['id'] and new_key.json()['status']=='SUCCEEDED'
        with database(root) as connection:
            assert connection.execute('SELECT COUNT(*) FROM jobs WHERE id=?',(queued['id'],)).fetchone()[0]==1
        # Old worker cannot publish another authoritative result after completion.
        late=post(second,'/internal/jobs/'+queued['id']+'/complete',{'worker_id':'cont51-crash-worker','fence':observation['fence'],'result':{}},restarted,'research_worker')
        assert late.status_code==409
        again=second.get('/api/v1'+route+'/'+subject['id']).json()
        assert (again['prediction_protocol'] if family=='MODEL' else again['content']['prediction_protocol'])==protocol

@pytest.mark.parametrize('family',['MODEL','WALKFORWARD'])
def test_roles_and_cancel_keep_frozen_history(client,app,family):
    route,subject,protocol,base,_=frozen_subject(client,app,family)
    for role in ['viewer','research_worker','evaluator','library_worker']:
        assert post(client,route+'/preview',base,app,role).status_code==403
    run_route=route+'/'+subject['id']+('/runs' if family=='MODEL' else '/development-runs')
    queued=ok(client,run_route,{})
    ok(client,'/jobs/'+queued['id']+'/cancel',{})
    repeat=post(client,run_route,{})
    if family=='MODEL':assert repeat.status_code==409 and 'MODEL_ALREADY_QUEUED' in repeat.text
    else:assert repeat.json()['id']==queued['id'] and repeat.json()['status']=='CANCELLED'
    assert client.get('/api/v1/jobs/'+queued['id']).json()['status']=='CANCELLED'
    current=client.get('/api/v1'+route+'/'+subject['id']).json()
    assert (current['prediction_protocol'] if family=='MODEL' else current['content']['prediction_protocol'])==protocol
    assert protocol['blind_status']=='NOT_ESTABLISHED'
    assert client.patch('/api/v1'+route+'/'+subject['id'],json={'prediction_protocol':{**PROPOSAL,'primary_diagnostic':'RANK_IC'}},headers={'Idempotency-Key':str(uuid.uuid4())}).status_code in (404,405)
