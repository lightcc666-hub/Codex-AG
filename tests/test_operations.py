from tests.queue_clock_fixtures import expire_lease
import json,statistics,time,uuid
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi.testclient import TestClient
from apps.api.core import database,digest,now
from apps.api.platform import create_backup,restore_backup

def post(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})

def test_metadata_and_control_latency(client):
    durations=[]
    def query(_):
        start=time.perf_counter();response=client.get('/api/v1/overview');return response.status_code,time.perf_counter()-start
    with ThreadPoolExecutor(max_workers=8) as pool:results=list(pool.map(query,range(64)))
    assert all(status==200 for status,_ in results)
    durations=sorted(t for _,t in results);p95=durations[int(.95*(len(durations)-1))]
    assert p95<1.0,f'metadata p95={p95}'
    controls=[]
    for i in range(12):
        start=time.perf_counter();assert post(client,'/runtime-controls/stop',{'reason':'延迟测量 '+str(i)}).status_code==200;controls.append(time.perf_counter()-start)
    stop95=sorted(controls)[int(.95*(len(controls)-1))];assert stop95<1.0
    print(json.dumps({'metadata_requests':64,'concurrency':8,'metadata_p95_seconds':p95,'stop_p95_seconds':stop95,'scope':'local API only, no broker acknowledgements'}))

def test_concurrent_same_key_one_business_effect(client):
    key=str(uuid.uuid4());body={'question':'并发重复请求只能创建一个研究提案'}
    def create(_):return client.post('/api/v1/research/proposals',json=body,headers={'Idempotency-Key':key})
    with ThreadPoolExecutor(max_workers=8) as pool:responses=list(pool.map(create,range(20)))
    assert all(r.status_code==201 for r in responses)
    assert len({r.json()['id'] for r in responses})==1
    assert len(client.get('/api/v1/research/proposals').json()['items'])==1

def test_disk_full_does_not_publish_snapshot(app,monkeypatch):
    from apps.api import data
    def full(*args,**kwargs):raise OSError(28,'No space left on device')
    monkeypatch.setattr(data,'_write_parquet',full)
    with TestClient(app,raise_server_exceptions=False) as c:
        c.headers['Authorization']='Bearer '+app.state.tokens['owner']
        key=str(uuid.uuid4())
        r=c.post('/api/v1/datasets/demo',json={},headers={'Idempotency-Key':key})
        assert r.status_code==500
        assert c.get('/api/v1/datasets').json()['items']==[]
        retry=c.post('/api/v1/datasets/demo',json={},headers={'Idempotency-Key':key})
        assert retry.status_code==409 and retry.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
        status=c.get('/api/v1/request-status/'+key).json();assert status['state']=='OUTCOME_UNKNOWN'

def test_backup_missing_file_refuses_restore_without_partial_target(client,tmp_path):
    response=post(client,'/datasets/demo',{});assert response.status_code==201
    manifest=create_backup(client.app.state.var_dir)
    source=client.app.state.var_dir/'backups'/manifest['id']
    row=next(x for x in manifest['files'] if x['path'].endswith('.parquet'))
    (source/row['path']).unlink()
    target=tmp_path/'target'
    with pytest.raises(ValueError):restore_backup(source,target)
    assert not target.exists()

def test_task_retry_budget_stops_after_three(client):
    from apps.api.jobs import enqueue,register_handler
    register_handler('ops',lambda p,v:{})
    class Req:pass
    req=Req();req.app=client.app;job=enqueue(req,'ops',{})
    for n in range(3):
        r=client.post('/api/v1/internal/jobs/claim',json={'worker_id':'crash'},headers={'Authorization':'Bearer '+client.app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())})
        assert r.json()['job']['attempt']==n+1
        with database(client.app.state.var_dir) as c:expire_lease(c,job['id'])
    r=client.post('/api/v1/internal/jobs/claim',json={'worker_id':'crash'},headers={'Authorization':'Bearer '+client.app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())})
    assert r.json()['job'] is None
    assert client.get('/api/v1/jobs/'+job['id']).json()['status']=='FAILED'
