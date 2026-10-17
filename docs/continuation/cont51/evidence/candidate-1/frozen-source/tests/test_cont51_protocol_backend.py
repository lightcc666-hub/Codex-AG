"""Author integration cases; real API/worker and offline reconstruction, no services."""
import copy
import sqlite3
import time
import pytest
from apps.api import models, prediction_protocol as pp, unified_replay
from apps.api.core import digest
from apps.api.data import demo_payload
from test_models import post, train_model
from test_portfolio_research import ok


def proposal(cutoff='2026-12-31T23:00:00+08:00'):
    return {'question':'Will the fixed prediction diagnostic be reproducible?', 'hypothesis':'Direction and missing denominators remain fixed',
            'primary_diagnostic':'RANK_IC','diagnostic_spec':{'version':'prediction-diagnostics-v1','group_count':2,
            'score_direction':'HIGHER_IS_BETTER','minimum_cross_section':3,'minimum_group_size':1,'windows':[]},'evaluation_cutoff':cutoff}


def model_body(client):
    data=ok(client,'/datasets/import',demo_payload().model_dump(mode='json'))
    return {'name':'Frozen diagnostic','dataset_id':data['id'],'prediction_protocol':proposal()}


def frozen_body(client,path,body):
    response=post(client,path+'/preview',body)
    assert response.status_code==200,response.text
    value=response.json()
    assert value['semantics']==pp.SEMANTICS and value['blind_status']=='NOT_ESTABLISHED'
    return {**body,'expected_preview_sha256':value['expected_preview_sha256']}


def export(client,family,identifier):
    response=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle')
    assert response.status_code==200,response.text
    return response.json()


def test_legacy_shape_and_preview_cannot_be_reused_for_changed_request(client):
    legacy=models.ModelExperiment(dataset_id='ds_'+'a'*24).model_dump(mode='json')
    assert 'prediction_protocol' not in legacy and 'expected_preview_sha256' not in legacy
    body=model_body(client);frozen=frozen_body(client,'/model-experiments',body)
    changed=copy.deepcopy(frozen);changed['prediction_protocol']['diagnostic_spec']['score_direction']='LOWER_IS_BETTER'
    response=post(client,'/model-experiments',changed)
    assert response.status_code==409 and 'PREDICTION_PREVIEW_CHANGED' in response.text
    missing=post(client,'/model-experiments',body)
    assert missing.status_code==409
    creation=post(client,'/model-experiments',frozen)
    assert creation.status_code==201,creation.text
    assert creation.json()['prediction_protocol']['proposal']==models.ModelExperiment.model_validate(body).prediction_protocol.model_dump(mode='json')


def test_model_fixed_evaluation_and_offline_full_population(client,app,monkeypatch):
    body=frozen_body(client,'/model-experiments',model_body(client))
    response=train_model(client,app,body);assert response.status_code==200,response.text
    result=response.json();assert result['status']=='COMPLETED',result
    evaluation=result['prediction_evaluation'];protocol=result['prediction_protocol']
    assert evaluation['protocol_sha256']==protocol['protocol_sha256']
    assert evaluation['status']=='COMPUTED' and evaluation['research_decision']=='INCONCLUSIVE'
    audit=evaluation['exclusion_coverage']['label_stage']
    assert any(r['reason']=='LABEL_CROSSES_PARTITION_BOUNDARY' for r in audit)
    assert evaluation['exclusion_coverage']['test_feature_candidates']==sum(r['partition']=='test' for r in audit)
    envelope=export(client,'MODEL',result['id'])
    with monkeypatch.context() as patcher:
        patcher.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline opened DB')))
        verified=unified_replay.verify(envelope,envelope['bundle_sha256'])
    assert verified['status']=='EXACT',verified
    broken=copy.deepcopy(envelope);broken.pop('canonical_bundle_json',None)
    broken['bundle']['inputs']['prediction_protocol']['proposal']['diagnostic_spec']['score_direction']='LOWER_IS_BETTER'
    p=broken['bundle']['inputs']['prediction_protocol'];p['protocol_sha256']=digest({k:v for k,v in p.items() if k!='protocol_sha256'})
    broken['bundle']['inputs_sha256']=digest(broken['bundle']['inputs']);broken['bundle_sha256']=digest(broken['bundle'])
    assert unified_replay.verify(broken,broken['bundle_sha256'])['status']!='EXACT'


def test_walkforward_fixed_development_evaluation_and_reconstruction(client,app,monkeypatch):
    import test_walkforward_research as fixture
    original=fixture.ok
    def register(c,path,body,*args,**kwargs):
        if path=='/walk-forward-plans':
            body={**body,'prediction_protocol':proposal(body['plan']['evaluation_cutoff'])}
            body=frozen_body(c,path,body)
        return original(c,path,body,*args,**kwargs)
    with monkeypatch.context() as patcher:
        patcher.setattr(fixture,'ok',register)
        plan,_,_,_=fixture.prepare_plan(client,app)
    report,result=fixture.development(client,app,plan)
    assert result['prediction_evaluation']['scope']=='DEVELOPMENT_OOS'
    assert result['prediction_evaluation']['protocol_sha256']==plan['content']['prediction_protocol']['protocol_sha256']
    envelope=export(client,'WALKFORWARD',plan['id'])
    checked=unified_replay.verify(envelope,envelope['bundle_sha256'])
    assert checked['status']=='EXACT',checked


def test_optional_label_audit_does_not_change_original_splits():
    from test_models import synthetic_rows
    body=models.ModelExperiment(dataset_id='ds_'+'a'*24)
    records,dates,observed,_=models.feature_rows(synthetic_rows(),body)
    original=models.labelled_splits(records,dates,observed,body)
    audit=[];actual=models.labelled_splits(records,dates,observed,body,audit=audit)
    assert actual==original
    assert any(r['reason']=='LABEL_CROSSES_PARTITION_BOUNDARY' for r in audit)
    candidate=next(r for r in audit if r['status']=='LABELLED')
    record=next(r for r in records if (r['symbol'],r['date'])==(candidate['symbol'],candidate['date']))
    observed.pop((record['symbol'],dates[record['date_index']+1]))
    audit=[];models.labelled_splits(records,dates,observed,body,audit=audit)
    assert any(r['reason']=='LABEL_ENTRY_OR_FINAL_MISSING' for r in audit)


def test_diagnostics_deadline_is_explicit_and_not_a_zero_result():
    from apps.api.prediction_diagnostics import evaluate_prediction_diagnostics
    with pytest.raises(TimeoutError,match='TIME_BUDGET'):
        evaluate_prediction_diagnostics([],proposal()['diagnostic_spec'],evaluation_cutoff=proposal()['evaluation_cutoff'],sample_scope='TEST',deadline=time.monotonic()-1)
