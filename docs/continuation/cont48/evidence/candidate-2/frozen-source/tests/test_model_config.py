import json
import sqlite3
import uuid
import pytest
from apps.api import models
from apps.api.core import digest

def post(c,p,b):return c.post('/api/v1'+p,json=b,headers={'Idempotency-Key':str(uuid.uuid4())})
def raw(**changes):return {'factors':'momentum,volatility','lookback':'5','horizon':'1','candidate_alphas':'0.1,1,10','max_rows':'20000','max_seconds':'30',**changes}
def draft(c,values=None,**more):
    r=post(c,'/model-configs/drafts',{'name':'本地配置','raw_input':values or raw(),**more});assert r.status_code==201,r.text;return r.json()
def publish(c,d):
    preview=c.get('/api/v1/model-configs/drafts/'+d['id']+'/preview').json()
    r=post(c,'/model-configs/drafts/'+d['id']+'/publish',{'expected_version':preview['draft']['version'],'preview_sha256':preview['preview_sha256']});assert r.status_code==201,r.text;return r.json()

@pytest.mark.parametrize('change',[{'lookback':''},{'lookback':'2.5'},{'max_seconds':'31'},{'max_rows':'20001'},{'candidate_alphas':'NaN'},{'candidate_alphas':'1,1'},{'factors':'momentum,momentum'},{'factors':'unknown'}])
def test_invalid_model_parameters_fail_without_draft(client,change):
    r=post(client,'/model-configs/drafts',{'name':'invalid','raw_input':raw(**change)})
    assert r.status_code==422,r.text
    assert client.get('/api/v1/model-configs/drafts').json()['items']==[]

def test_model_raw_parsed_preview_cas_immutable_rollback(client,app):
    d=draft(client,raw(candidate_alphas='10, 0.1, 1'));p=client.get('/api/v1/model-configs/drafts/'+d['id']+'/preview').json()
    assert p['draft']['raw_input']['candidate_alphas']=='10, 0.1, 1' and p['draft']['parsed']['candidate_alphas']==[0.1,1.0,10.0]
    v=publish(client,d)
    stale=post(client,'/model-configs/drafts/'+d['id']+'/publish',{'expected_version':d['version'],'preview_sha256':p['preview_sha256']});assert stale.status_code==409
    copied=post(client,'/model-configs/drafts',{'name':'回退','base_version_id':v['id']}).json();second=publish(client,copied)
    assert v['id']!=second['id'] and v['parsed']==second['parsed']
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as c:
        with pytest.raises(sqlite3.IntegrityError):c.execute('UPDATE model_config_versions SET payload=? WHERE id=?',('{}',v['id']))
    assert client.get('/api/v1/model-configs/versions/'+v['id']).json()==v

def test_actual_worker_uses_frozen_config_and_budget(client,app,monkeypatch):
    v=publish(client,draft(client,raw(lookback='3',candidate_alphas='1',max_seconds='7')))
    ds=post(client,'/datasets/demo',{}).json();created=post(client,'/model-experiments',{'name':'versioned','dataset_id':ds['id'],'configuration_version_id':v['id']});assert created.status_code==201,created.text
    experiment=created.json();job=post(client,'/model-experiments/'+experiment['id']+'/runs',{});assert job.status_code==202,job.text;job=job.json()
    # Publishing a changed default cannot change the old experiment or queued payload.
    new=publish(client,draft(client,raw(lookback='8',candidate_alphas='10')))
    worker={'Authorization':'Bearer '+app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())}
    claim=client.post('/api/v1/internal/jobs/claim',json={'worker_id':'configuration-test'},headers=worker);assert claim.status_code==200,claim.text;claimed=claim.json()['job']
    seen=[];original=models.feature_rows
    def features(rows,config,deadline=None):
        seen.append((config.lookback,config.candidate_alphas,config.max_seconds));return original(rows,config,deadline)
    monkeypatch.setattr(models,'feature_rows',features)
    result=models.execute_model(claimed['payload'],app.state.var_dir)
    assert seen==[(3,[1.0],7)] and result['model_artifact']['configuration_snapshot']==experiment['configuration_snapshot']
    assert result['run_manifest']['budget_snapshot']==job['payload']['budget_snapshot']
    complete=client.post('/api/v1/internal/jobs/'+job['id']+'/complete',json={'worker_id':'configuration-test','fence':claimed['fence'],'result':result},headers={**worker,'Idempotency-Key':str(uuid.uuid4())});assert complete.status_code==200,complete.text
    detail=client.get('/api/v1/model-experiments/'+experiment['id']).json();assert detail['status']=='COMPLETED' and detail['configuration_snapshot']['version_id']==v['id']
    assert new['id']!=v['id']
    forged=dict(claimed['payload']);forged['budget_snapshot']={}
    with pytest.raises(Exception):models.execute_model(forged,app.state.var_dir)

def test_inline_conflict_and_legacy_snapshot(client):
    v=publish(client,draft(client));ds=post(client,'/datasets/demo',{}).json()
    response=post(client,'/model-experiments',{'dataset_id':ds['id'],'configuration_version_id':v['id'],'lookback':8});assert response.status_code==409
    legacy=post(client,'/model-experiments',{'dataset_id':ds['id']}).json()
    assert legacy['configuration_snapshot']['origin']=='LEGACY_INLINE_DEFAULTS' and legacy['configuration_snapshot']['effective_parameters']['max_seconds']==30

@pytest.mark.parametrize('change',[{'schema_version':'unsupported'},{'scope':'live'}])
def test_valid_digest_unsupported_model_schema_rejected(client,app,change):
    v=publish(client,draft(client));v.pop('sha256');v.update(change)
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as c:
        c.execute('DROP TRIGGER model_config_no_update');c.execute('UPDATE model_config_versions SET payload=?,sha256=? WHERE id=?',(json.dumps(v),digest(v),v['id']))
    assert client.get('/api/v1/model-configs/versions/'+v['id']).status_code==409
