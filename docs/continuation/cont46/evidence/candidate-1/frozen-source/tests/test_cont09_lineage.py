"""Data-side withdrawal and immutable prediction ancestry integration."""
import json,sqlite3
from pathlib import Path
import pytest
from apps.api.core import database,digest
from apps.api.data import load_rows
from tests.test_models import post,train_model


def predicted(client,app):
    dataset=post(client,'/datasets/demo',{}).json()
    model=train_model(client,app,{'dataset_id':dataset['id'],'name':'lineage owned fixture'}).json()
    response=post(client,f"/model-experiments/{model['id']}/predict",{'dataset_id':dataset['id']})
    assert response.status_code==200,response.text
    return dataset,model,response.json()


def test_prediction_reopens_exact_scores_and_honest_missing_provider_request(client,app):
    dataset,model,batch=predicted(client,app)
    saved=client.get('/api/v1/predictions/'+batch['batch_id']);assert saved.status_code==200,saved.text
    assert saved.json()['rows']==batch['rows']
    lineage=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage').json()['lineage']
    for branch in lineage['dataset_branches'].values():
        assert branch['origin']=='SYNTHETIC_FIXTURE'
        assert branch['raw_file']['status']=='UNAVAILABLE'
        assert branch['provider_request']['status']=='UNAVAILABLE' and branch['provider_request']['request_id'] is None
    rows={digest(row):row for row in load_rows(app.state.var_dir,dataset['id'],include_revisions=True)}
    for prediction,feature in zip(batch['rows'],lineage['features']):
        assert prediction['prediction_id']==feature['prediction_id']
        assert all(ref['row_sha256'] in rows for ref in feature['row_references'])
    assert lineage['report']['result_sha256']==model['result_sha256']


def test_withdrawal_preserves_bytes_and_blocks_new_work_but_retains_prediction(client,app):
    dataset,model,batch=predicted(client,app)
    paths=[Path(app.state.var_dir)/dataset['path'],Path(app.state.var_dir)/model['artifact']['path'],Path(app.state.var_dir)/batch['publication_ref']['path']]
    before={str(path):path.read_bytes() for path in paths}
    result=post(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'reason':'Synthetic discovered quality defect','expected_sha256':dataset['sha256']})
    assert result.status_code==201,result.text
    assert result.json()['impact_at_withdrawal']['prediction_ids']==[batch['batch_id']]
    old=client.get('/api/v1/predictions/'+batch['batch_id']);assert old.status_code==200,old.text
    assert old.json()['reassessment']['status']=='REASSESSMENT_REQUIRED' and old.json()['rows']==batch['rows']
    assert client.get('/api/v1/datasets/'+dataset['id']).json()['status']=='REVOKED'
    assert post(client,f"/model-experiments/{model['id']}/predict",{'dataset_id':dataset['id']}).status_code==409
    assert post(client,'/model-experiments',{'dataset_id':dataset['id'],'name':'blocked'}).status_code==409
    assert {str(path):path.read_bytes() for path in paths}==before
    with pytest.raises(sqlite3.IntegrityError):
        with database(app.state.var_dir) as c:c.execute('DELETE FROM dataset_withdrawals')


def test_corrupted_dataset_can_be_revoked_without_requiring_successful_reproduction(client,app):
    dataset,_,batch=predicted(client,app)
    path=Path(app.state.var_dir)/dataset['path'];path.write_bytes(b'isolated synthetic corruption')
    invalid=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage');assert invalid.status_code==409,invalid.text
    result=post(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'reason':'Detected actual checksum mismatch','expected_sha256':dataset['sha256']})
    assert result.status_code==201,result.text
    assert client.get('/api/v1/data/snapshots/'+dataset['id']+'/withdrawal-impact').json()['withdrawn'] is True
    assert path.read_bytes()==b'isolated synthetic corruption'


def test_prediction_ref_swap_and_dataset_sha_cas_reject(client,app):
    dataset,_,batch=predicted(client,app)
    denied=post(client,'/data/snapshots/'+dataset['id']+'/withdraw',{'reason':'wrong identity','expected_sha256':'0'*64})
    assert denied.status_code==409
    with database(app.state.var_dir) as c:
        c.execute('UPDATE prediction_batches SET data=? WHERE id=?',(json.dumps({'publication_ref':dataset['publication_ref']}),batch['batch_id']))
    response=client.get('/api/v1/predictions/'+batch['batch_id']);assert response.status_code==409,response.text
    listed=client.get('/api/v1/predictions').json()['items']
    assert listed[0]['integrity_status']=='BLOCKED'
