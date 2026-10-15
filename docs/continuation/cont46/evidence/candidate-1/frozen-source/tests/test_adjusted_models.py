"""Adjusted model integration uses published synthetic views, not external providers."""
import copy
import json
import pytest
from apps.api.core import digest
from apps.api.data import demo_payload
from apps.api import models
from tests.test_models import post,train_model
from tests.test_reference_data import reference_payload
from tests.test_portfolio_research import ok


def adjusted_fixture(client):
    raw=demo_payload().model_dump(mode='json')
    reference=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=reference['id']
    dataset=ok(client,'/datasets/import',raw)
    dates=sorted({r['date'] for r in raw['rows']});symbols=sorted({r['symbol'] for r in raw['rows']})
    symbol=symbols[0];stamp='2024-01-01T00:00:00+08:00'
    coverage=[{'symbol':s,'coverage_start':dates[0],'coverage_end':dates[-1],'status':'COMPLETE'} for s in symbols]
    action={'action_id':'synthetic-cash','instrument_id':'ins_'+symbol.replace('.','_'),'symbol':symbol,'action_type':'CASH_DIVIDEND',
            'announcement_time':stamp,'available_at':stamp,'record_date':dates[19],'ex_date':dates[20],'pay_date':dates[21],
            'cash_per_share':'0.5','share_ratio':'0','source_version':'synthetic-v1','withholding_rate':'0'}
    source=ok(client,'/portfolio-actions',{'id':'declared-actions','version':1,'source_version':'synthetic-v1','synthetic':True,'available_at':stamp,'coverage':coverage,'actions':[action]})
    actual=source['content']['actions'][0]
    spec={'id':'test-view','version':1,'synthetic':True,'method':'CAUSAL_TOTAL_RETURN_V1','coverage_available_at':stamp,'coverage':coverage,
          'action_versions':[{'version_id':source['id'],'version_sha256':source['content_sha256']}],
          'factors':[{'action_id':actual['action_id'],'revision':1,'known_at':stamp,'action_version_id':source['id'],'action_sha256':digest(actual),'share_multiplier':'1','cash_per_old_share':'0.5'}]}
    view=ok(client,'/research-adjustment-versions',{**spec,'dataset_id':dataset['id']})
    return dataset,source,view,dates,spec


def test_adjusted_real_model_job_prediction_and_lineage_replay(client,app):
    dataset,source,view,dates,spec=adjusted_fixture(client)
    result=train_model(client,app,{'dataset_id':dataset['id'],'research_view_id':view['id']}).json()
    assert result['status']=='COMPLETED',result
    artifact=client.get('/api/v1/model-experiments/'+result['id']+'/artifact').json()
    assert artifact['research_view_snapshot']['id']==view['id']
    assert artifact['label']['price_basis']=='RAW_OPEN_PLUS_GROSS_ENTITLEMENTS'
    missing=post(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id']});assert missing.status_code==409,missing.text
    batch=ok(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id'],'research_view_id':view['id']})
    assert batch['research_view_snapshot']['id']==view['id'] and batch['integrity_status']=='VERIFIED'
    response=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage');assert response.status_code==200,response.text
    lineage=response.json()['lineage'];assert lineage['training_research_view_snapshot']['id']==view['id']
    assert all(f['research_adjustment']['calendar_dependencies'] for f in lineage['features'])
    assert all(len(f['feature_inputs']['momentum']['row_reference_indices'])==6 for f in lineage['features'])
    from apps.api.prediction_lineage import _validate,read_prediction
    payload,_=read_prediction(app.state.var_dir,batch['batch_id']);tampered=copy.deepcopy(payload['lineage']);feature=tampered['features'][0]
    feature['research_adjustment']['research_closes'][-1]='123'
    feature['feature_sha256']=digest({'feature_order':feature['feature_order'],'values':feature['raw_values'],'inputs':feature['feature_inputs'],'rows':feature['row_references'],'research_adjustment':feature['research_adjustment']})
    with pytest.raises(Exception) as caught:_validate(app.state.var_dir,payload['batch'],tampered)
    assert caught.value.status_code==409
    ok(client,'/portfolio-actions/'+source['id']+'/withdraw',{'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'synthetic source withdrawn'})
    history=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage');assert history.status_code==200
    assert history.json()['action_sources_new_runs_allowed'] is False
    assert history.json()['action_source_review']['ever_withdrawn']
    assert client.get('/api/v1/model-experiments/'+result['id']).json()['action_sources_new_runs_allowed'] is False
    assert client.get('/api/v1/predictions').json()['items'][0]['action_sources_new_runs_allowed'] is False
    assert post(client,f"/model-experiments/{result['id']}/predict",{'dataset_id':dataset['id'],'research_view_id':view['id']}).status_code==409


def test_adjusted_publisher_rejects_self_consistent_numeric_forgery(client,app):
    dataset,source,view,dates,spec=adjusted_fixture(client)
    experiment=ok(client,'/model-experiments',{'dataset_id':dataset['id'],'research_view_id':view['id']})
    ok(client,'/model-experiments/'+experiment['id']+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'adjustment-test'},app,'research_worker')['job']
    computed=models.execute_model(job['payload'],app.state.var_dir)
    computed['model_artifact']['parameters']['intercept']+=100
    computed['result_sha256']=digest({k:v for k,v in computed.items() if k!='result_sha256'})
    from tests.test_portfolio_research import post as worker_post
    response=worker_post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'adjustment-test','fence':job['fence'],'result':computed},app,'research_worker')
    # Exercise the actual worker publisher after passing its role boundary.
    assert response.status_code==409,response.text
    assert 'MODEL_RESEARCH_REPLAY_MISMATCH' in response.text


def test_future_action_revision_after_selection_does_not_change_fit(client,app):
    from apps.api.research_adjustments import build_adjustment_context
    from apps.api.research_views import load_view_context
    from apps.api.data import load_rows
    dataset,source,view,dates,spec=adjusted_fixture(client)
    loaded=load_view_context(app.state.var_dir,view['id'],dataset['id']);rows=load_rows(app.state.var_dir,dataset['id'])
    config=models.ModelExperiment(dataset_id=dataset['id'],research_view_id=view['id'])
    def fit(context):
        records,axis,observed,_=models.feature_rows(rows,config,session_dates=loaded['session_dates'],adjustment_context=context)
        splits,_=models.labelled_splits(records,axis,observed,config,context)
        selected,_=models.train_select({'train':splits['train'],'validation':splits['validation']},config)
        return selected, splits
    original,old_splits=fit(loaded['context'])
    source2=copy.deepcopy(source['content']);source2['id']='later';source2['version']=2
    stamp=dates[70]+'T12:00:00+08:00';source2['available_at']=stamp;source2['actions'][0].update(cash_per_share='10',available_at=stamp)
    sources={**loaded['action_versions'],'later':source2};changed=copy.deepcopy(spec)
    changed['action_versions'].append({'version_id':'later','version_sha256':digest(source2)})
    changed['factors'].append({**changed['factors'][0],'revision':2,'supersedes_revision':1,'known_at':stamp,'action_version_id':'later','action_sha256':digest(source2['actions'][0]),'cash_per_old_share':'10'})
    updated,new_splits=fit(build_adjustment_context(changed,sources,loaded['context'].reference))
    assert updated==original
    assert new_splits['train']==old_splits['train'] and new_splits['validation']==old_splits['validation']
