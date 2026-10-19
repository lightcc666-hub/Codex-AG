"""CONT53 independent arithmetic, compatibility and full model integration checks."""
import copy
import math
import uuid

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from apps.api import models, feature_sets as fs
from apps.api.core import digest
from apps.api.data import demo_payload
from test_models import train_model


def post(client,path,body):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})


def snapshot(expressions=('close / lag(close, 1) - 1','rolling_mean(close, 3)')):
    definitions=[]
    for i,expression in enumerate(expressions):
        content=fs.definition_content(fs.FeatureInput(name='f'+str(i),hypothesis='independent arithmetic',expression=expression))
        definitions.append({'version_id':fs._identifier('feature_definition',content),**content})
    content=fs._build_set(definitions)
    return {'version_id':fs._identifier('feature_set',content),**content}


def publish_set(client):
    ids=[]
    for i,expression in enumerate(('close / lag(close, 1) - 1','rolling_mean(close, 3)')):
        body={'name':'f'+str(i),'hypothesis':'synthetic software test','expression':expression}
        preview=post(client,'/research/features/preview',body);assert preview.status_code==200,preview.text
        made=post(client,'/research/features',{**body,'preview_sha256':preview.json()['preview_sha256']});assert made.status_code==201,made.text
        ids.append(made.json()['id'])
    body={'feature_version_ids':ids}
    preview=post(client,'/research/feature-sets/preview',body);assert preview.status_code==200,preview.text
    made=post(client,'/research/feature-sets',{**body,'preview_sha256':preview.json()['preview_sha256']});assert made.status_code==201,made.text
    return made.json()


def test_omitted_and_null_feature_set_keep_legacy_config_and_hash():
    raw={'dataset_id':'ds_'+'a'*24}
    omitted=models.ModelExperiment(**raw).model_dump(mode='json')
    explicit=models.ModelExperiment(**raw,feature_set_version_id=None).model_dump(mode='json')
    assert omitted==explicit and 'feature_set_version_id' not in omitted
    assert digest(omitted)==digest(explicit)
    assert 'prediction_protocol' not in omitted
    with pytest.raises(ValidationError): models.ModelExperiment(**raw,feature_set_version_id='')


@pytest.mark.parametrize('conflict',[{'factors':['momentum']},{'lookback':5},{'configuration_version_id':None},{'research_view_id':None}])
def test_feature_set_explicit_legacy_fields_rejected(conflict):
    with pytest.raises(ValidationError):
        models.ModelExperiment(dataset_id='ds_'+'a'*24,feature_set_version_id='pf_feature_set_x',**conflict)


def test_independent_hand_values_and_schema_tampering():
    snap=snapshot();config=models.ModelExperiment(dataset_id='ds_'+'a'*24,feature_set_version_id=snap['version_id'])
    rows=[{'symbol':'SH.600000','instrument_id':'SH.600000','date':f'2025-01-0{i+1}',
        'open':str(p),'high':str(p),'low':str(p),'close':str(p),'volume':100,
        'available_at':f'2025-01-0{i+1}T15:05:00+08:00'} for i,p in enumerate([10,12,9,15,18])]
    records,_,_,_=models.feature_rows(rows,config,feature_set_snapshot=snap)
    assert len(records)==3
    for actual,expected in zip(records,[[-.25,31/3],[2/3,12],[.2,14]]):
        assert actual['x']==pytest.approx(expected,rel=1e-12,abs=1e-12)
    with pytest.raises(HTTPException) as raw_only:
        models.feature_rows(rows,config,feature_set_snapshot=snap,adjustment_context={})
    assert raw_only.value.detail['code']=='MODEL_FEATURE_SET_RAW_ONLY'
    corrupted=copy.deepcopy(snap);corrupted['columns'].reverse()
    with pytest.raises(HTTPException): models.feature_rows(rows,config,feature_set_snapshot=corrupted)
    rows[1]['available_at']='2025-01-05T15:05:00+08:00'
    changed,_,_,excluded=models.feature_rows(rows,config,feature_set_snapshot=snap)
    assert [r['date'] for r in changed]==['2025-01-05']
    assert excluded['late_or_unavailable']==1


def test_train_parameters_ignore_outside_training_and_latest_has_no_label():
    snap=snapshot();config=models.ModelExperiment(dataset_id='ds_'+'a'*24,feature_set_version_id=snap['version_id'])
    rows=demo_payload().model_dump(mode='json')['rows']
    records,dates,observed,_=models.feature_rows(rows,config,feature_set_snapshot=snap)
    splits,protocol=models.labelled_splits(records,dates,observed,config)
    before=models.fit_ridge(splits['train'],1.)
    changed=copy.deepcopy(rows)
    for row in changed:
        if row['date']>protocol['partitions']['train']['end_date']:
            for field in ('open','high','low','close'):row[field]=str(float(row[field])*100)
    updated,axis,available,_=models.feature_rows(changed,config,feature_set_snapshot=snap)
    after,_=models.labelled_splits(updated,axis,available,config)
    assert models.fit_ridge(after['train'],1.)==before
    assert any(r['date']==dates[-1] for r in records)
    assert all(s['date']<dates[-1] for part in splits.values() for s in part)


def test_api_feature_set_training_prediction_and_offline_reconstruction(client,app):
    feature_set=publish_set(client)
    dataset=post(client,'/datasets/demo',{}).json()
    response=train_model(client,app,{'dataset_id':dataset['id'],'feature_set_version_id':feature_set['id']})
    assert response.status_code==200,response.text
    result=response.json();assert result['status']=='COMPLETED',result
    assert result['feature_set_snapshot']['columns']==['f0','f1']
    predicted=post(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id']})
    assert predicted.status_code==200,predicted.text
    batch=predicted.json();assert batch['rows']
    detail=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage')
    assert detail.status_code==200,detail.text
    envelope=client.get('/api/v1/reconstruction/MODEL/'+result['id']+'/bundle')
    assert envelope.status_code==200,envelope.text
    from apps.api.unified_replay import verify
    value=envelope.json();assert verify(value,value['bundle_sha256'])['status']=='EXACT'
    withdrawn=post(client,'/research/feature-sets/'+feature_set['id']+'/withdraw',{})
    assert withdrawn.status_code<300,withdrawn.text
    assert post(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id']}).status_code==409
    assert client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage').status_code==200

    historical=client.get('/api/v1/reconstruction/MODEL/'+result['id']+'/bundle')
    assert historical.status_code==200,historical.text
    value=historical.json();assert verify(value,value['bundle_sha256'])['status']=='EXACT'


def test_feature_set_five_arm_full_replay_and_withdrawal(client,app):
    from test_portfolio_actions_api import versioned_target
    from test_portfolio_exits import policies
    from test_comparison_research import claim,complete
    from apps.api.comparison_research import execute_comparison
    from apps.api.unified_replay import verify
    response,dataset,dates,target_body,*_=versioned_target(client,app)
    assert response.status_code==201,response.text
    feature_set=publish_set(client)
    result=train_model(client,app,{'dataset_id':dataset['id'],'feature_set_version_id':feature_set['id']}).json()
    predicted=post(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id'],'as_of':dates[65]+'T23:59:59+08:00'})
    assert predicted.status_code==200,predicted.text
    target_body['prediction_batch_id']=predicted.json()['batch_id']
    target=post(client,'/portfolios/targets',target_body);assert target.status_code==201,target.text
    body={'name':'FeatureSet five arms','hypothesis':'Software-only fixed factor chain','target_id':target.json()['id'],
        'end_date':dates[70],'primary_metric':'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT',
        'method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER','exit_policies':policies(),
        'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20}}
    manifest=post(client,'/portfolio-comparisons',body);assert manifest.status_code==201,manifest.text
    manifest=manifest.json();job=claim(client,app,manifest)
    computed=execute_comparison(job['payload'],app.state.var_dir)
    assert len(computed['arms'])==5
    done=complete(client,app,job,computed);assert done.status_code==200,done.text
    envelope=client.get('/api/v1/reconstruction/COMPARISON/'+manifest['id']+'/bundle')
    assert envelope.status_code==200,envelope.text
    value=envelope.json();assert 'feature_set_model_replay' in value['bundle']['inputs']
    assert value['bundle']['numerical_scope']=='MODEL_FEATURE_TRAINING_PREDICTION_TARGET_AND_FIVE_ARM_LEDGER'
    replayed=verify(value,value['bundle_sha256']);assert replayed['status']=='EXACT',replayed
    dropped=copy.deepcopy(value)
    dropped.pop('canonical_bundle_json',None)
    dropped['bundle']['inputs'].pop('feature_set_model_replay')
    dropped['bundle']['inputs_sha256']=digest(dropped['bundle']['inputs'])
    dropped['bundle_sha256']=digest(dropped['bundle'])
    assert verify(dropped,dropped['bundle_sha256'])['status']=='REJECTED'
    from apps.api.unified_replay import reconstruct_feature_prediction
    early=copy.deepcopy(value['bundle']['inputs'])
    early['batch']['decision_time']=dates[10]+'T23:59:59+08:00'
    with pytest.raises(ValueError,match='MODEL_NOT_AVAILABLE_AT_DECISION'):
        reconstruct_feature_prediction(early)
    for field in ('symbol','instrument_id','prediction_id'):
        forged=copy.deepcopy(value['bundle']['inputs'])
        forged['batch']['rows'][0][field]='forged-mismatched-identity'
        with pytest.raises(ValueError,match='FEATURE_SET_PREDICTION_REPLAY_DIFFERENT'):
            reconstruct_feature_prediction(forged)
    assert post(client,'/research/feature-sets/'+feature_set['id']+'/withdraw',{}).status_code<300
    assert post(client,'/portfolios/targets',target_body).status_code==409
    assert post(client,'/portfolio-comparisons',body).status_code==409
    assert post(client,'/portfolio-comparisons/'+manifest['id']+'/reproduce',{}).status_code==409
    historical=client.get('/api/v1/reconstruction/COMPARISON/'+manifest['id']+'/bundle')
    assert historical.status_code==200,historical.text
    value=historical.json();assert verify(value,value['bundle_sha256'])['status']=='EXACT'


def test_feature_withdrawal_after_training_before_publication_rejects(client,app):
    from test_portfolio_research import ok
    feature_set=publish_set(client);dataset=post(client,'/datasets/demo',{}).json()
    experiment=post(client,'/model-experiments',{'dataset_id':dataset['id'],'feature_set_version_id':feature_set['id']}).json()
    assert post(client,'/model-experiments/'+experiment['id']+'/runs',{}).status_code==202
    job=ok(client,'/internal/jobs/claim',{'worker_id':'feature-withdraw-race'},app,'research_worker')['job']
    computed=models.execute_model(job['payload'],app.state.var_dir)
    assert post(client,'/research/feature-sets/'+feature_set['id']+'/withdraw',{}).status_code<300
    response=client.post('/api/v1/internal/jobs/'+job['id']+'/complete',json={'worker_id':'feature-withdraw-race','fence':job['fence'],'result':computed},
        headers={'Authorization':'Bearer '+app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())})
    assert response.status_code==409,response.text
    assert 'FEATURE_WITHDRAWN' in response.text
    assert client.get('/api/v1/model-experiments/'+experiment['id']+'/artifact').status_code==409
