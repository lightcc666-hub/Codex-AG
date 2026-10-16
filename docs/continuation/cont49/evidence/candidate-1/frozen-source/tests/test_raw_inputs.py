"""Retained source -> versioned rows -> real worker/report -> restored original."""
import base64
import json
import os
import subprocess
import sys
import uuid
from decimal import Decimal
import pytest
from apps.api.data import demo_payload, load_rows, get_dataset_manifest
from apps.api.platform import restore_backup
from apps.api.raw_inputs import raw_content, normalized_rows_hash
from test_integration import running_system
from test_reference_data import reference_payload, send


def prepared(client, prefix=''):
    fixture = demo_payload().model_dump(mode='json')
    reference = send(client, prefix+'/data/reference-versions', reference_payload(fixture))
    rows = []
    for row in fixture['rows']:
        row = {k:v for k,v in row.items() if v is not None and k != 'amount_cny'}
        row['amount'] = str(Decimal(row['volume']) * Decimal(row['close']) / 1000)
        row['volume'] = str(Decimal(row['volume']) / 100)
        row['volume_unit'] = 'lots'
        rows.append(row)
    original = b'\xef\xbb\xbf'+json.dumps(rows,ensure_ascii=False,indent=2).encode()+b'\r\n'
    payload = {'file_name':'synthetic-lots-thousands.json','format':'json','content_base64':base64.b64encode(original).decode(),
        'source':'owned-synthetic-conversion-fixture','license':'Synthetic software verification only','synthetic':True}
    raw = send(client, prefix+'/data/raw-files', payload)
    spec = {'raw_file_id':raw['id'],'name':'原件换算集成','reference_version_id':reference['id'],
        'units':{'volume':'lots','shares_per_lot':100,'amount':'THOUSAND_CNY','price':'CNY_PER_SHARE'}}
    return original, raw, spec


def test_original_conversion_real_worker_report_and_restored_replay(running_system,tmp_path):
    app,c,port = running_system
    original,raw,spec = prepared(c)
    normalized = send(c,'/data/normalization-runs',spec)
    snapshot = c.get('/datasets/'+normalized['dataset_id']).json()
    assert snapshot['schema_version']=='daily-bar-v2'
    assert snapshot['normalization_lineage']==normalized['lineage']
    rows=load_rows(app.state.var_dir,snapshot['id'])
    assert len(rows)==240 and rows[0]['volume']==1000000
    assert Decimal(rows[0]['amount_cny'])==Decimal('10000000')
    experiment=send(c,'/experiments',{'name':'原件到报告','dataset_id':snapshot['id']})
    job=send(c,'/experiments/'+experiment['id']+'/runs',{})
    env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(app.state.var_dir),ASHARE_WORKER_TOKEN=app.state.tokens['research_worker'],ASHARE_API_URL=f'http://127.0.0.1:{port}')
    worker=subprocess.run([sys.executable,'-m','services.worker.main','--once'],env=env,capture_output=True,text=True,timeout=40)
    assert worker.returncode==0,worker.stderr
    assert c.get('/jobs/'+job['id']).json()['status']=='SUCCEEDED'
    report=c.get('/experiments/'+experiment['id']+'/report').json()
    assert report['manifest']['dataset_manifest']['normalization_lineage']==normalized['lineage']
    assert report['synthetic'] and report['research_conclusion']=='INCONCLUSIVE'
    assert send(c,'/data/normalization-runs/'+normalized['id']+'/replay',{})['status']=='PASS'
    backup=send(c,'/backups',{})
    assert any(item['path']=='raw_inputs/'+raw['raw_sha256']+'.bin' for item in backup['files'])
    restored=tmp_path/'restored';restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert raw_content(restored,raw['id'])[1]==original
    assert get_dataset_manifest(restored,snapshot['id'])==snapshot
    assert normalized_rows_hash(load_rows(restored,snapshot['id']))==normalized['lineage']['normalized_rows_sha256']
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    restored_app=create_app(restored)
    with TestClient(restored_app,headers={'Authorization':'Bearer '+restored_app.state.tokens['owner']}) as recovered:
        again=send(recovered,'/api/v1/data/normalization-runs',spec)
        assert again['duplicate'] and again['dataset_id']==snapshot['id']
        assert send(recovered,'/api/v1/data/normalization-runs/'+normalized['id']+'/replay',{})['status']=='PASS'


def test_unit_routes_are_owner_only_and_idempotency_conflicts(client,app):
    _,raw,spec=prepared(client,'/api/v1')
    for role in ('viewer','library_worker','research_worker','evaluator'):
        response=client.post('/api/v1/data/normalization-runs',json=spec,headers={'Authorization':'Bearer '+app.state.tokens[role],'Idempotency-Key':str(uuid.uuid4())})
        assert response.status_code==403
    key=str(uuid.uuid4());headers={'Idempotency-Key':key}
    first=client.post('/api/v1/data/normalization-runs',json=spec,headers=headers)
    assert first.status_code==201,first.text
    repeated=client.post('/api/v1/data/normalization-runs',json=spec,headers=headers)
    assert repeated.json()==first.json()
    conflicting=client.post('/api/v1/data/normalization-runs',json={**spec,'name':'changed'},headers=headers)
    assert conflicting.status_code==409


def test_bad_base64_and_exact_limit_reject_without_raw_file(client,app):
    body={'file_name':'../../x.json','format':'json','source':'synthetic','license':'owned','synthetic':True}
    for content in ('%%%','',base64.b64encode(b'x'*(5*1024*1024+1)).decode()):
        response=client.post('/api/v1/data/raw-files',json={**body,'content_base64':content},headers={'Idempotency-Key':str(uuid.uuid4())})
        assert response.status_code==422
    assert not (app.state.var_dir/'raw_inputs').exists()


def test_corrupted_original_blocks_queued_worker_and_live_snapshot_list(running_system):
    app,c,port=running_system
    _,raw,spec=prepared(c)
    normalized=send(c,'/data/normalization-runs',spec)
    exp=send(c,'/experiments',{'name':'tamper after queue','dataset_id':normalized['dataset_id']})
    job=send(c,'/experiments/'+exp['id']+'/runs',{})
    (app.state.var_dir/'raw_inputs'/(raw['raw_sha256']+'.bin')).write_bytes(b'tampered after enqueue')
    listed=c.get('/datasets').json()['items'][0]
    assert listed['status']=='BLOCKED' and listed['published_status']=='PASS'
    assert c.get('/datasets/'+normalized['dataset_id']).status_code==409
    env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(app.state.var_dir),ASHARE_WORKER_TOKEN=app.state.tokens['research_worker'],ASHARE_API_URL=f'http://127.0.0.1:{port}')
    worker=subprocess.run([sys.executable,'-m','services.worker.main','--once'],env=env,capture_output=True,text=True,timeout=40)
    assert worker.returncode==0,worker.stderr
    assert c.get('/jobs/'+job['id']).json()['status']=='FAILED'
    assert c.get('/experiments/'+exp['id']+'/report').status_code!=200
