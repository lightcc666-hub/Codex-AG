from tests.queue_clock_fixtures import expire_lease
"""Actual offline minute input / fenced worker / immutable publication journeys."""
from copy import deepcopy
import json
from pathlib import Path
from uuid import uuid4
import pytest
from apps.api import minute_research as m
from apps.api.core import database,digest
from apps.api.platform import create_backup,restore_backup
from tests.test_document_jobs import write,claim,complete

def prepared(client):
    template=client.get('/api/v1/minute-research/template');assert template.status_code==200,template.text
    data=template.json();response=write(client,'/minute-snapshots',data['tape']);assert response.status_code==201,response.text
    snapshot=response.json();response=write(client,'/minute-replays',{'name':'独立分钟工程回放','snapshot_id':snapshot['id'],'config':data['config'],'account':data['account']});assert response.status_code==201,response.text
    return snapshot,response.json(),data

def completed(client,app):
    snap,manifest,data=prepared(client);response=write(client,'/minute-replays/'+manifest['id']+'/runs');assert response.status_code==202,response.text
    job=claim(client);result=m.execute_minute(job['payload'],app.state.var_dir);complete(client,job,result)
    return snap,manifest,job,result

def test_input_parquet_task_report_and_immutable_bundle(client,app):
    snap,manifest,job,result=completed(client,app)
    assert snap['synthetic'] is True and snap['frequency']=='1m'
    assert snap['publication_ref']['path'].endswith('.parquet')
    assert digest(m.read_tape(app.state.var_dir,snap['id']))==snap['content_sha256']
    base='/api/v1/minute-replays/'+manifest['id']
    response=client.get(base+'/report');assert response.status_code==200,response.text
    assert response.json()['content']==result and not result['trading_authorized']
    first=client.get(base+'/bundle').json();assert first['raw_data_exported'] is False
    assert first['attempts'][0]['status']=='SUCCEEDED'
    assert client.get(base+'/report?job_id='+job['id']).json()['content']==result
    assert client.get(base+'/report?job_id=unknown').status_code==409
    assert m.read_tape(app.state.var_dir,snap['id'])['source']['provenance']=='SYNTHETIC_FIXTURE'

def test_duplicate_import_and_idempotent_queue_no_duplicate_task(client):
    snap,manifest,data=prepared(client)
    assert write(client,'/minute-snapshots',data['tape']).json()['id']==snap['id']
    path='/api/v1/minute-replays/'+manifest['id']+'/runs';h={'Idempotency-Key':str(uuid4())}
    a=client.post(path,json={},headers=h);b=client.post(path,json={},headers=h)
    assert a.status_code==b.status_code==202 and a.json()['id']==b.json()['id']
    assert write(client,path.removeprefix('/api/v1')).status_code==409
    assert len(client.get('/api/v1/minute-replays/'+manifest['id']).json()['attempts'])==1

def test_failed_cancelled_attempts_retained_and_replay_economics_same(client,app):
    snap,manifest,job,result=completed(client,app);path='/minute-replays/'+manifest['id']
    queued=write(client,path+'/runs').json();assert write(client,'/jobs/'+queued['id']+'/cancel').status_code==200
    assert write(client,path+'/runs').status_code==202
    next_job=claim(client);second=m.execute_minute(next_job['payload'],app.state.var_dir);complete(client,next_job,second)
    assert result['economic_sha256']==second['economic_sha256']
    assert [a['status'] for a in client.get('/api/v1'+path).json()['attempts']]==['SUCCEEDED','CANCELLED','SUCCEEDED']
    assert client.get('/api/v1'+path+'/report?job_id='+job['id']).json()['content']==result

def test_tampered_worker_result_cannot_publish(client,app):
    snap,manifest,data=prepared(client);write(client,'/minute-replays/'+manifest['id']+'/runs');job=claim(client)
    result=m.execute_minute(job['payload'],app.state.var_dir);result['trading_authorized']=True
    response=write(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'document-test-worker','fence':job['fence'],'result':result},role='research_worker')
    assert response.status_code==409,response.text
    assert client.get('/api/v1/minute-replays/'+manifest['id']+'/report').status_code==409

def test_cancel_after_claim_blocks_result_publication(client,app):
    snap,manifest,data=prepared(client);write(client,'/minute-replays/'+manifest['id']+'/runs');job=claim(client)
    result=m.execute_minute(job['payload'],app.state.var_dir)
    assert write(client,'/jobs/'+job['id']+'/cancel').status_code==200
    complete(client,job,result)
    assert client.get('/api/v1/minute-replays/'+manifest['id']+'/report').status_code==409
    assert client.get('/api/v1/jobs/'+job['id']).json()['status']=='CANCELLED'

def test_stale_worker_fence_rejected(client,app):
    snap,manifest,data=prepared(client);write(client,'/minute-replays/'+manifest['id']+'/runs');job=claim(client)
    result=m.execute_minute(job['payload'],app.state.var_dir)
    with database(app.state.var_dir) as c:expire_lease(c,job['id'])
    second=claim(client);assert second['fence']>job['fence']
    response=write(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'document-test-worker','fence':job['fence'],'result':result},role='research_worker')
    assert response.status_code==409 and client.get('/api/v1/minute-replays/'+manifest['id']+'/report').status_code==409
    complete(client,second,result)

def test_parquet_corruption_fails_closed(client,app):
    snap,manifest,data=prepared(client);path=app.state.var_dir/snap['publication_ref']['path'];path.chmod(0o600);path.write_bytes(b'corrupt')
    assert client.get('/api/v1/minute-snapshots/'+snap['id']).status_code==409
    assert write(client,'/minute-replays/'+manifest['id']+'/runs').status_code==409

def test_changed_engine_identity_preserves_history_blocks_new_run(client,app,monkeypatch):
    snap,manifest,job,result=completed(client,app);monkeypatch.setattr(m,'identity',lambda:{'changed':'source'})
    assert write(client,'/minute-replays/'+manifest['id']+'/runs').status_code==409
    assert client.get('/api/v1/minute-replays/'+manifest['id']+'/report').json()['content']==result

@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_role_cannot_create_minute_snapshot(client,role):
    response=write(client,'/minute-snapshots',m.demo_tape(),role=role);assert response.status_code==403

def test_stop_blocks_new_work(client):
    snap,manifest,data=prepared(client);assert write(client,'/runtime-controls/stop',{'reason':'synthetic stop'}).status_code==200
    assert write(client,'/minute-snapshots',data['tape']).status_code==409
    assert write(client,'/minute-replays/'+manifest['id']+'/runs').status_code==409

def test_daily_model_and_frequency_parameters_rejected(client):
    snap,manifest,data=prepared(client)
    for extra in ({'model_id':'daily_model'},{'frequency':'1d'}):
        response=write(client,'/minute-replays',{'name':'must reject','snapshot_id':snap['id'],'config':{**data['config'],**extra},'account':data['account']})
        assert response.status_code==422,response.text

def test_backup_restore_preserves_minute_parquet_and_report(client,app,tmp_path):
    snap,manifest,job,result=completed(client,app);backup=create_backup(app.state.var_dir);target=tmp_path/'restored'
    restore_backup(app.state.var_dir/'backups'/backup['id'],target)
    assert digest(m.read_tape(target,snap['id']))==snap['content_sha256']
    assert m.report_value(target,manifest['id'])['content']==result
