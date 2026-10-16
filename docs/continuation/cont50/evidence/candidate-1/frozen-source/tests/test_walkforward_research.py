"""Actual sealed workflow, conservative legacy gates, publication and restore."""
import copy,sqlite3
from pathlib import Path
import pytest
from test_portfolio_research import ok,post
from tests.test_reference_data import reference_payload
from apps.api.data import demo_payload
from apps.api.walkforward_research import execute_development,execute_final

def prepare_plan(client,app):
    raw=demo_payload().model_dump(mode='json');ref=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=ref['id']
    data=ok(client,'/datasets/import',raw);dates=sorted({r['date'] for r in raw['rows']})
    rng=lambda a,b:{'start':dates[a],'end':dates[b]}
    body={'name':'Two-fold sealed synthetic','question':'Do fixed chronological folds respect label maturity?','hypothesis':'Future outcomes cannot affect earlier fits','dataset_id':data['id'],'research_view_id':None,
          'model':{'factors':['momentum','volume_ratio'],'lookback':2,'horizon':1,'candidate_alphas':[.1,1.]},
          'plan':{'id':'two-expanding','version':1,'mode':'EXPANDING','refit_every_sessions':13,'folds':[
            {'fold_id':'F1','train':rng(0,24),'validation':rng(27,34),'test':rng(37,45),'refit_cutoff':dates[34]+'T23:59:59.999999+08:00'},
            {'fold_id':'F2','train':rng(0,37),'validation':rng(40,47),'test':rng(50,58),'refit_cutoff':dates[47]+'T23:59:59.999999+08:00'}],
            'final_holdout':rng(62,79),'evaluation_cutoff':dates[61]+'T23:59:59+08:00','final_evaluation_cutoff':dates[79]+'T23:59:59.999999+08:00','embargo':{'label_horizon_sessions':1,'publish_delay_sessions':0}},
          'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},
          'method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER','research_source':{'kind':'USER_PROPOSAL','id':'synthetic-golden','version':'1','known_at':'2024-01-01T00:00:00+08:00'},'max_seconds':30}
    return ok(client,'/walk-forward-plans',body),body,data,dates

def claim(client,app,plan,phase='DEVELOPMENT',selection=None):
    suffix='development-runs' if phase=='DEVELOPMENT' else 'final-evaluations';body={} if phase=='DEVELOPMENT' else {'selection_id':selection['id']}
    job=ok(client,'/walk-forward-plans/'+plan['id']+'/'+suffix,body)
    claimed=ok(client,'/internal/jobs/claim',{'worker_id':'walkforward-runner'},app,'research_worker')['job'];assert claimed['id']==job['id']
    return claimed

def complete(client,app,job,result):return post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'walkforward-runner','fence':job['fence'],'result':result},app,'research_worker')
def development(client,app,plan):
    job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    reply=complete(client,app,job,result);assert reply.status_code==200,reply.text
    assert reply.json()['status']=='SUCCEEDED'
    report=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/development-report').json()
    return report,result

def selection(client,plan,report):return ok(client,'/walk-forward-plans/'+plan['id']+'/selections',{'expected_development_report_sha256':report['content_sha256'],'reason':'freeze predeclared last-fold validation choice; not best test'})

def test_actual_two_fold_separate_final_and_private_bundle_restore(client,app,tmp_path,monkeypatch):
    plan,body,data,dates=prepare_plan(client,app)
    import apps.api.data as datamodule
    original=datamodule.pq.read_table;seen=[]
    def checked(path,*args,**kwargs):
        seen.append(kwargs.get('filters'));assert ('date','<=',dates[58]) in kwargs.get('filters',[]),'development must project before reading values'
        return original(path,*args,**kwargs)
    with monkeypatch.context() as m:
        m.setattr(datamodule.pq,'read_table',checked)
        report,result=development(client,app,plan)
    assert seen and len(result['folds'])==2 and result['final_holdout']['labels_read'] is False
    assert result['coverage']['maximum_semantically_read_date']==dates[58]
    assert all(f['status']=='COMPLETED' for f in result['folds'])
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/final-report').status_code==409
    chosen=selection(client,plan,report);job=claim(client,app,plan,'FINAL',chosen);final=execute_final(job['payload'],app.state.var_dir)
    assert final['model_sha256']==result['final_model']['model_sha256'] and final['refit_performed'] is False
    assert final['partition']['count']==48
    reply=complete(client,app,job,final);assert reply.status_code==200,reply.text
    assert reply.json()['status']=='SUCCEEDED'
    polled=client.get('/api/v1/jobs/'+job['id']).json()
    assert polled['result']['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED' and 'predictions' not in polled['result']
    bundle=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/bundle').json()
    assert bundle['development_report']['content']==result and bundle['final_report']['content']==final
    assert bundle['access_state']['overlapping_final_reservations']==1 and not bundle['raw_data_exported']
    assert not bundle['access_state']['fresh_unbiased_evidence']
    from apps.api.platform import create_backup,restore_backup
    from apps.api.portfolio_research import read_object
    backup=create_backup(app.state.var_dir);target=tmp_path/'restore';restore_backup(app.state.var_dir/'backups'/backup['id'],target)
    assert read_object(target,bundle['final_report']['id'])['content']==final
    from apps.api.research_access import state
    assert state(target,plan['id'])['overlapping_final_reservations']==1


def test_seal_blocks_generic_rows_and_legacy_model_without_destroying_past_reads(client,app):
    plan,body,data,dates=prepare_plan(client,app)
    blocked=client.get('/api/v1/datasets/'+data['id']+'/rows');assert blocked.status_code==409 and 'SEALED_HOLDOUT_ACCESS' in blocked.text
    assert client.get('/api/v1/datasets/'+data['id']+'/rows',params={'as_of':dates[40]+'T23:59:59+08:00'}).status_code==200
    legacy=ok(client,'/model-experiments',{'dataset_id':data['id']})
    blocked=post(client,'/model-experiments/'+legacy['id']+'/runs',{});assert blocked.status_code==409 and 'SEALED_HOLDOUT_ACCESS' in blocked.text
    assert post(client,'/walk-forward-plans/'+plan['id']+'/final-evaluations',{'selection_id':'missing'},app,'researcher').status_code==403
    assert post(client,'/walk-forward-plans/'+plan['id']+'/final-evaluations',{'selection_id':'missing'}).status_code==409

@pytest.mark.parametrize('mutation',['drop_fold','parameters','final_early'])
def test_publication_rejects_self_consistent_forged_results(client,app,mutation):
    from apps.api.core import digest
    plan,*_=prepare_plan(client,app);job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    if mutation=='drop_fold':result['folds'].pop()
    elif mutation=='parameters':result['final_model']['parameters']['intercept']+=1
    else:result['final_holdout']['labels_read']=True
    result['economic_or_model_sha256']=digest(result)
    response=complete(client,app,job,result);assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text


def test_final_reservation_is_single_use_and_rename_keeps_exposure(client,app):
    plan,body,*_=prepare_plan(client,app);report,_=development(client,app,plan);chosen=selection(client,plan,report)
    queued=ok(client,'/walk-forward-plans/'+plan['id']+'/final-evaluations',{'selection_id':chosen['id']})
    ok(client,'/jobs/'+queued['id']+'/cancel',{})
    repeat=ok(client,'/walk-forward-plans/'+plan['id']+'/final-evaluations',{'selection_id':chosen['id']})
    assert repeat['id']==queued['id'] and repeat['status']=='CANCELLED'
    body['name']='renamed';other=ok(client,'/walk-forward-plans',body)
    detail=client.get('/api/v1/walk-forward-plans/'+other['id']).json()
    assert detail['access_state']['overlapping_final_reservations']==1 and not detail['access_state']['fresh_unbiased_evidence']
    from apps.api.core import database
    with database(app.state.var_dir) as c:
        with pytest.raises(sqlite3.IntegrityError):c.execute('DELETE FROM research_access_events')
        with pytest.raises(sqlite3.IntegrityError):c.execute('DELETE FROM walkforward_runs')


def test_withdrawal_between_compute_and_publish_keeps_seal_history(client,app):
    plan,_,data,_=prepare_plan(client,app);job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'synthetic sealed workflow withdrawal'})
    response=complete(client,app,job,result);assert response.status_code==200,response.text
    assert response.json()['status']=='FAILED'
    detail=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()
    assert detail['reassessment']['current_eligibility']=='BLOCKED' and len(detail['development_attempts'])==1
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/development-report').status_code==409


def test_current_survivor_subset_and_multirevision_snapshot_are_rejected(client,app):
    plan,body,_,_=prepare_plan(client,app)
    raw=demo_payload().model_dump(mode='json');ref=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=ref['id']
    omitted=sorted({r['symbol'] for r in raw['rows']})[0]
    raw['rows']=[r for r in raw['rows'] if r['symbol']!=omitted]
    assert len({r['symbol'] for r in raw['rows']})==2
    subset=ok(client,'/datasets/import',raw);body['dataset_id']=subset['id']
    response=post(client,'/walk-forward-plans',body)
    assert response.status_code==422 and 'WALKFORWARD_HISTORICAL_UNIVERSE' in response.text
    raw=demo_payload().model_dump(mode='json');raw['reference_version_id']=ref['id']
    revision=copy.deepcopy(raw['rows'][0]);revision['revision']=2;revision['available_at']='2025-12-31T16:00:00+08:00';raw['rows'].append(revision)
    revised=ok(client,'/datasets/import',raw);body['dataset_id']=revised['id']
    response=post(client,'/walk-forward-plans',body)
    assert response.status_code==422 and 'WALKFORWARD_REVISIONS' in response.text


def test_legacy_model_reservation_is_visible_and_append_only(client,app):
    from apps.api.models import execute_model
    raw=demo_payload().model_dump(mode='json');ref=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=ref['id'];data=ok(client,'/datasets/import',raw)
    old=ok(client,'/model-experiments',{'dataset_id':data['id']});ok(client,'/model-experiments/'+old['id']+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'walkforward-runner'},app,'research_worker')['job'];computed=execute_model(job['payload'],app.state.var_dir)
    assert complete(client,app,job,computed).json()['status']=='SUCCEEDED'
    plan,_,_,_=prepare_plan(client,app)
    state=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()['access_state']
    assert state['legacy_overlapping_reservations']==1 and state['other_recorded_exposures']>=1
    assert not state['fresh_unbiased_evidence'] and state['assessment']=='PREVIOUSLY_EXPOSED_EXPLORATORY'
    assert any(e['kind']=='LEGACY_MODEL_ACCESS_RESERVED' for e in state['events'])
