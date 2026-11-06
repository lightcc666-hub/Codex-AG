"""Additional user-facing domain journeys. Root schedules; no standalone runner."""
import copy
import uuid
import pytest
from fastapi import HTTPException
from apps.api import models
from apps.api.core import digest
from apps.api.data import get_dataset_manifest
from test_models import post, train_model
from test_portfolio_research import ok
from test_cont51_protocol_backend import proposal, model_body, frozen_body


@pytest.mark.parametrize('change',['direction','window','cutoff'])
def test_changed_protocol_is_a_new_version_and_old_registration_stays_exact(client,change):
    body=model_body(client)
    original=ok(client,'/model-experiments',frozen_body(client,'/model-experiments',body))
    before=client.get('/api/v1/model-experiments/'+original['id']).json()
    revised=copy.deepcopy(body)
    if change=='direction':revised['prediction_protocol']['diagnostic_spec']['score_direction']='LOWER_IS_BETTER'
    elif change=='window':revised['prediction_protocol']['diagnostic_spec']['windows']=[{'id':'fixed-period','start':'2025-01-01','end':'2025-12-31'}]
    else:revised['prediction_protocol']['evaluation_cutoff']='2025-12-30T16:00:00+08:00'
    other=ok(client,'/model-experiments',frozen_body(client,'/model-experiments',revised))
    assert other['id']!=original['id']
    assert other['config_sha256']!=original['config_sha256']
    assert other['prediction_protocol']['protocol_sha256']!=original['prediction_protocol']['protocol_sha256']
    assert client.get('/api/v1/model-experiments/'+original['id']).json()==before


def test_completed_legacy_task_cannot_be_retroactively_registered(client,app):
    body=model_body(client);body.pop('prediction_protocol')
    response=train_model(client,app,body);assert response.status_code==200,response.text
    old=response.json();assert old['status']=='COMPLETED'
    assert 'prediction_protocol' not in old
    injected={**body,'prediction_protocol':proposal(),'experiment_id':old['id']}
    rejected=post(client,'/model-experiments',injected)
    assert rejected.status_code==422
    retry=post(client,'/model-experiments/'+old['id']+'/runs',{'prediction_protocol':proposal()})
    assert retry.status_code==409 and 'MODEL_ALREADY_QUEUED' in retry.text
    assert client.get('/api/v1/model-experiments/'+old['id']).json()==old


def test_old_posthoc_and_repeated_exposure_are_not_converted_to_blind(client,app):
    body=model_body(client);legacy={k:v for k,v in body.items() if k!='prediction_protocol'}
    first=train_model(client,app,legacy).json();assert first['status']=='COMPLETED'
    posthoc=ok(client,'/research-evaluations/preview',{'family':'MODEL','source_id':first['id'],
        'scope':'DEVELOPMENT','prediction_spec':proposal()['diagnostic_spec'],'evaluation_cutoff':proposal()['evaluation_cutoff']})
    assert posthoc['protocol_semantics']=='POST_HOC_DIAGNOSTIC'
    second=train_model(client,app,frozen_body(client,'/model-experiments',body)).json()
    assert second['status']=='COMPLETED'
    assert second['holdout']['test_reused'] is True
    assert second['holdout']['previous_overlapping_accesses']>=1
    assert second['prediction_protocol']['blind_status']=='NOT_ESTABLISHED'
    assert second['prediction_evaluation']['research_decision']=='INCONCLUSIVE'
    current=client.get('/api/v1/model-experiments/'+first['id']).json()
    # Frozen experiment/report facts stay exact; current access disclosure advances.
    assert {k:v for k,v in current.items() if k!='current_holdout_exposure'}=={k:v for k,v in first.items() if k!='current_holdout_exposure'}
    assert first['current_holdout_exposure']['current_reuse_detected'] is False
    assert current['current_holdout_exposure']['current_reuse_detected'] is True
    assert current['current_holdout_exposure']['blind_test'] is False


def test_withdrawn_source_blocks_new_preview_and_queued_subject_use(client,app):
    body=model_body(client);subject=ok(client,'/model-experiments',frozen_body(client,'/model-experiments',body))
    protocol=copy.deepcopy(subject['prediction_protocol'])
    metadata=get_dataset_manifest(app.state.var_dir,body['dataset_id'])
    ok(client,'/data/snapshots/'+body['dataset_id']+'/withdraw',{'expected_sha256':metadata['sha256'],'reason':'Source no longer usable for new work'})
    assert post(client,'/model-experiments/preview',body).status_code==409
    assert post(client,'/model-experiments/'+subject['id']+'/runs',{}).status_code==409
    history=client.get('/api/v1/model-experiments/'+subject['id'])
    assert history.status_code==200 and history.json()['prediction_protocol']==protocol


def test_claimed_job_cannot_substitute_another_protocol(client,app):
    subject=ok(client,'/model-experiments',frozen_body(client,'/model-experiments',model_body(client)))
    queued=ok(client,'/model-experiments/'+subject['id']+'/runs',{})
    headers={'Authorization':'Bearer '+app.state.tokens['research_worker'],'Idempotency-Key':str(uuid.uuid4())}
    claimed=client.post('/api/v1/internal/jobs/claim',json={'worker_id':'cont51-domain'},headers=headers)
    assert claimed.status_code==200,claimed.text
    job=claimed.json()['job'];assert job['id']==queued['id']
    tampered={**job['payload'],'prediction_protocol_sha256':'0'*64}
    with pytest.raises(HTTPException) as error:models.execute_model(tampered,app.state.var_dir)
    assert error.value.detail['code']=='PREDICTION_PROTOCOL_JOB_BINDING'
    persisted=client.get('/api/v1/model-experiments/'+subject['id']).json()
    assert persisted['status']=='RUNNING' and 'prediction_evaluation' not in persisted
    assert persisted['prediction_protocol']==subject['prediction_protocol']
    # The worker reports its failed computation through the existing queue owner.
    failed=client.post('/api/v1/internal/jobs/'+job['id']+'/complete',json={'worker_id':'cont51-domain','fence':job['fence'],'error':'PREDICTION_PROTOCOL_JOB_BINDING'},headers={**headers,'Idempotency-Key':str(uuid.uuid4())})
    assert failed.status_code==200 and failed.json()['status']=='FAILED',failed.text
    retained=client.get('/api/v1/model-experiments/'+subject['id']).json()
    assert retained['prediction_protocol']==subject['prediction_protocol'] and 'prediction_evaluation' not in retained


def test_existing_walkforward_seal_blocks_model_preview_without_reading_labels(client,app,monkeypatch):
    from test_walkforward_research import prepare_plan
    _,_,data,_=prepare_plan(client,app)
    import apps.api.data as data_module
    def forbidden(*args,**kwargs):raise AssertionError('preview attempted Parquet semantic read')
    monkeypatch.setattr(data_module.pq,'read_table',forbidden)
    response=post(client,'/model-experiments/preview',{'dataset_id':data['id'],'prediction_protocol':proposal()})
    assert response.status_code==409 and 'SEALED_HOLDOUT_ACCESS' in response.text


def test_published_model_configuration_preserves_protocol_through_worker(client,app):
    from test_model_config import publish,draft,raw
    version=publish(client,draft(client,raw(lookback='3',candidate_alphas='1',max_seconds='30')))
    body=model_body(client);body['configuration_version_id']=version['id']
    completed=train_model(client,app,frozen_body(client,'/model-experiments',body))
    assert completed.status_code==200,completed.text
    result=completed.json();assert result['status']=='COMPLETED',result
    assert result['configuration_snapshot']['version_id']==version['id']
    assert result['config']['lookback']==3 and result['config']['candidate_alphas']==[1.0]
    assert result['config']['prediction_protocol']==result['prediction_protocol']['proposal']
    assert result['prediction_evaluation']['protocol_sha256']==result['prediction_protocol']['protocol_sha256']
    artifact=client.get('/api/v1/model-experiments/'+result['id']+'/artifact')
    assert artifact.status_code==200,artifact.text
    assert artifact.json()['prediction_evaluation_sha256']==digest(result['prediction_evaluation'])


def test_published_configuration_does_not_allow_conflicting_inline_override(client):
    from test_model_config import publish,draft,raw
    version=publish(client,draft(client,raw(lookback='3')))
    body={**model_body(client),'configuration_version_id':version['id'],'lookback':8}
    # Preview may show the selected published version; creation must still reject
    # contradictory inline parameters rather than silently using either value.
    response=post(client,'/model-experiments/preview',body)
    assert response.status_code in (200,409),response.text
    if response.status_code==200:
        rejected=post(client,'/model-experiments',{**body,'expected_preview_sha256':response.json()['expected_preview_sha256']})
        assert rejected.status_code==409 and 'CONFIG_INLINE_CONFLICT' in rejected.text
