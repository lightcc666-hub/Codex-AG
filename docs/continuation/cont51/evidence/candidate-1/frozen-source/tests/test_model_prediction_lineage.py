import json
import uuid
from pathlib import Path
import pytest
from apps.api import models
from apps.api.core import digest

def post(client,path,body,token=None):
    headers={'Idempotency-Key':str(uuid.uuid4())}
    if token:headers['Authorization']='Bearer '+token
    return client.post('/api/v1'+path,json=body,headers=headers)
def train(client,app,dataset):
    created=post(client,'/model-experiments',{'dataset_id':dataset,'factors':['momentum','intraday_return'],'lookback':3}).json()
    queued=post(client,'/model-experiments/'+created['id']+'/runs',{});assert queued.status_code==202,queued.text
    token=app.state.tokens['research_worker'];job=post(client,'/internal/jobs/claim',{'worker_id':'lineage-test'},token).json()['job']
    result=models.execute_model(job['payload'],app.state.var_dir)
    completed=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'lineage-test','fence':job['fence'],'result':result},token);assert completed.status_code==200,completed.text
    return client.get('/api/v1/model-experiments/'+created['id']).json()

def test_persistent_prediction_exact_dependencies_withdrawal_preserves_model(client,app):
    dataset=post(client,'/datasets/demo',{}).json();model=train(client,app,dataset['id'])
    artifact=Path(app.state.var_dir)/model['artifact']['path'];original=artifact.read_bytes()
    key=str(uuid.uuid4());path='/api/v1/model-experiments/'+model['id']+'/predict';response=client.post(path,json={'dataset_id':dataset['id']},headers={'Idempotency-Key':key});assert response.status_code==200,response.text;batch=response.json()
    replay=client.post(path,json={'dataset_id':dataset['id']},headers={'Idempotency-Key':key});assert replay.json()['batch_id']==batch['batch_id']
    detail=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage');assert detail.status_code==200,detail.text;lineage=detail.json()['lineage']
    assert lineage['configuration_sha256']==digest(model['configuration_snapshot'])
    assert lineage['report']['result_sha256']==model['result_sha256']
    assert lineage['run_manifest_sha256']==digest(model['run_manifest'])
    first=lineage['features'][0];assert first['prediction_id']==batch['rows'][0]['prediction_id']
    assert len(first['row_references'])==2 and first['feature_inputs']['intraday_return']['row_reference_indices']==[1]
    rows=models.load_rows(app.state.var_dir,dataset['id'],include_revisions=True)
    for ref in first['row_references']:
        normalized=next(r for r in rows if r['symbol']==ref['symbol'] and r['date']==ref['date']);assert digest(normalized)==ref['row_sha256']
    frozen=json.dumps(lineage,sort_keys=True)
    withdrawn=post(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'reason':'测试：源数据单位声明待复核','expected_sha256':dataset['sha256']});assert withdrawn.status_code<300,withdrawn.text
    after=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage').json();assert json.dumps(after['lineage'],sort_keys=True)==frozen
    assert after['reassessment']['new_runs_allowed'] is False and artifact.read_bytes()==original
    assert post(client,'/model-experiments/'+model['id']+'/predict',{'dataset_id':dataset['id']}).status_code==409
    old=client.get('/api/v1/model-experiments/'+model['id']).json();assert old['reassessment']['new_runs_allowed'] is False and old['result_sha256']==model['result_sha256']

def test_independent_training_dataset_withdrawal_blocks_inference(client,app):
    from apps.api.data import demo_payload
    training=post(client,'/datasets/demo',{}).json();model=train(client,app,training['id'])
    imported=demo_payload().model_dump(mode='json');imported['source']='independent-authorized-synthetic-copy';imported['name']='separate inference'
    prediction=post(client,'/datasets/import',imported).json();assert prediction['id']!=training['id']
    assert post(client,'/model-experiments/'+model['id']+'/predict',{'dataset_id':prediction['id']}).status_code==200
    assert post(client,'/data/snapshots/'+training['id']+'/withdraw',{'reason':'训练分支撤回','expected_sha256':training['sha256']}).status_code<300
    assert post(client,'/model-experiments/'+model['id']+'/predict',{'dataset_id':prediction['id']}).status_code==409

def test_withdraw_after_compute_before_publish_rejects_without_model_file(client,app):
    dataset=post(client,'/datasets/demo',{}).json()
    model=post(client,'/model-experiments',{'dataset_id':dataset['id']}).json()
    assert post(client,'/model-experiments/'+model['id']+'/runs',{}).status_code==202
    job=post(client,'/internal/jobs/claim',{'worker_id':'withdraw-race'},app.state.tokens['research_worker']).json()['job']
    computed=models.execute_model(job['payload'],app.state.var_dir)
    assert post(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'reason':'计算完成后撤回','expected_sha256':dataset['sha256']}).status_code<300
    with pytest.raises(Exception) as rejection:models.publish_model(job['payload'],computed,app.state.var_dir)
    assert 'DATASET_REVOKED' in str(rejection.value)
    assert not list((app.state.var_dir/'models').glob('*.json'))

@pytest.mark.parametrize('field,value',[('evidence',{'decision':'FORGED_ACCEPTANCE','reasons':[]}),('test',{'mse':0.0})])
def test_model_report_db_mutation_does_not_pass_old_digest(client,app,field,value):
    import sqlite3
    ds=post(client,'/datasets/demo',{}).json();model=train(client,app,ds['id'])
    original=(app.state.var_dir/model['artifact']['path']).read_bytes()
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as c:
        stored=json.loads(c.execute('SELECT metadata FROM model_experiments WHERE id=?',(model['id'],)).fetchone()[0]);stored[field]=value
        c.execute('UPDATE model_experiments SET metadata=? WHERE id=?',(json.dumps(stored),model['id']))
    detail=client.get('/api/v1/model-experiments/'+model['id']).json()
    assert detail['status']=='BLOCKED' and detail['integrity_error']['code']=='MODEL_REPORT_INTEGRITY'
    assert post(client,'/model-experiments/'+model['id']+'/predict',{'dataset_id':ds['id']}).status_code==409
    assert client.get('/api/v1/model-experiments/'+model['id']+'/artifact').status_code==409
    assert (app.state.var_dir/model['artifact']['path']).read_bytes()==original
