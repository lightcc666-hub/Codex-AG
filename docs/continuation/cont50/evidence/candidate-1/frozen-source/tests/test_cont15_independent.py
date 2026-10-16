"""Independent preregistered fold arithmetic and exposure-boundary probes."""
import copy
import math
from datetime import date,timedelta
import pytest
from apps.api import models
from apps.api.walkforward_engine import run_walkforward,evaluate_final_holdout


def golden():
    axis=[(date(2025,1,1)+timedelta(days=i)).isoformat() for i in range(60)]
    rows=[]
    for i,day in enumerate(axis):
        for symbol,shift in [('SH.600000',0),('SH.600036',1)]:
            p=10+shift+i*.05+(i%3)*.02
            rows.append({'symbol':symbol,'date':day,'open':str(p),'close':str(p+.01),'high':str(p+.02),'low':str(p-.01),'volume':10000+i,'available_at':day+'T16:00:00+08:00'})
    config=models.ModelExperiment(dataset_id='ds_'+'a'*24,lookback=2,horizon=1,factors=['momentum'],candidate_alphas=[1.,10.])
    span=lambda a,b:{'start':axis[a],'end':axis[b]}
    fold=lambda name,te,vs,ve,ts,te2:{'fold_id':name,'train':span(2,te),'validation':span(vs,ve),'test':span(ts,te2),'refit_cutoff':axis[ts-1]+'T23:59:59.999999+08:00'}
    plan={'id':'independent-preimplementation-golden','version':1,'mode':'EXPANDING','refit_every_sessions':16,
          'folds':[fold('F1',13,16,21,24,29),fold('F2',29,32,37,40,45)],'final_holdout':span(50,59),
          'evaluation_cutoff':axis[45]+'T23:59:59.999999+08:00','final_evaluation_cutoff':axis[59]+'T23:59:59.999999+08:00',
          'embargo':{'label_horizon_sessions':1,'publish_delay_sessions':0}}
    return rows,config,plan,axis


def test_preimplementation_inclusive_folds_have_exact_sample_ids_and_counts():
    rows,c,p,axis=golden();result=run_walkforward(rows,c,p,axis)
    for fold,spans in zip(result['folds'],[(range(2,12),range(16,20),range(24,28)),(range(2,28),range(32,36),range(40,44))]):
        for name,indices in zip(('train','validation','test'),spans):
            samples=fold['partitions'][name]['samples']
            assert len(samples)==2*len(indices)
            assert {s['date'] for s in samples}=={axis[i] for i in indices}
            assert all(s['label_end']==axis[axis.index(s['date'])+2] for s in samples)
    final=evaluate_final_holdout(rows,c,p,axis,result['final_model'],evaluation_cutoff=p['final_evaluation_cutoff'])
    assert final['partition']['count']==16
    assert {s['date'] for s in final['partition']['samples']}==set(axis[50:58])
    assert final['refit_performed'] is False and final['selection_performed'] is False


def test_late_label_maturity_changes_only_eligible_fold_and_never_backfills_feature():
    rows,c,p,axis=golden();symbol='SH.600000'
    next(r for r in rows if r['symbol']==symbol and r['date']==axis[13])['available_at']=axis[15]+'T16:00:00+08:00'
    result=run_walkforward(rows,c,p,axis);f1,f2=result['folds']
    assert f1['partitions']['train']['count']==19
    def contains(part,i):return any(s['symbol']==symbol and s['date']==axis[i] for s in part['samples'])
    assert not contains(f1['partitions']['train'],11)
    assert contains(f2['partitions']['train'],11)
    assert not contains(f2['partitions']['train'],13)
    excluded=next(e for e in f1['partitions']['train']['exclusions'] if e['symbol']==symbol and e['date']==axis[11])
    assert 'LABEL_NOT_MATURE_AT_CUTOFF' in excluded['reason_codes']


def test_hand_ridge_training_scaler_and_validation_alpha_ignore_test_values():
    train=[{'x':[0.],'label':0.},{'x':[2.],'label':2.}]
    config=golden()[1];validation=[{'x':[3.],'label':1.5}]
    chosen,_=models.train_select({'train':train,'validation':validation},config)
    p=chosen['parameters'];assert chosen['alpha']==10
    assert p['mean']==[1.] and p['scale']==[1.] and p['intercept']==1
    assert p['coefficients'][0]==pytest.approx(1/6)
    assert float(models.predict_values(p,[[5.]])[0])==pytest.approx(5/3)
    assert models.fit_ridge(train,1)['coefficients'][0]==pytest.approx(2/3)


def test_final_prices_are_not_semantically_read_during_development_and_test_cannot_select():
    rows,c,p,axis=golden();original=run_walkforward(rows,c,p,axis)
    poisoned=copy.deepcopy(rows)
    for row in poisoned:
        if row['date']>=axis[50]:
            for key in ('open','close','high','low'):row[key]='FINAL_LABEL_READ_FORBIDDEN'
    assert run_walkforward(poisoned,c,p,axis)==original
    changed=copy.deepcopy(rows)
    for row in changed:
        if axis[24]<=row['date']<=axis[29]:
            for key in ('open','close','high','low'):row[key]=str(float(row[key])*100)
    rerun=run_walkforward(changed,c,p,axis)
    for key in ('parameters','selected_alpha','candidates'):
        assert original['folds'][0][key]==rerun['folds'][0][key]
    assert original['folds'][0]['partitions']['train']['samples_sha256']==rerun['folds'][0]['partitions']['train']['samples_sha256']


def test_final_read_cannot_silently_bypass_another_unreleased_holdout(app):
    from apps.api.core import database,now
    from apps.api.research_access import record_event,bounded_access,read_bounds,state
    from fastapi import HTTPException
    var=app.state.var_dir;_,_,_,axis=golden();dataset='ds_'+'a'*24
    with database(var) as conn:
        for identifier,dev,first,last in [('early-seal',16,20,29),('late-release',45,50,59)]:
            conn.execute('INSERT INTO walkforward_registrations VALUES(?,?,?,?,?,?,?,?)',(identifier,dataset,'b'*64,axis[0],axis[dev],axis[first],axis[last],now()))
    record_event(var,'FINAL_ACCESS_RESERVED',plan_id='late-release',dataset_id=dataset,start_date=axis[50],end_date=axis[59])
    assert state(var,'early-seal')['api_seal_status']=='SEALED_FOR_SELECTION'
    metadata={'id':dataset,'start_date':axis[0],'end_date':axis[59]}
    with bounded_access(var,'late-release','FINAL'):
        try:bounds=read_bounds(var,metadata)
        except HTTPException as exc:
            assert exc.status_code==409
        else:
            # A safe implementation may project only final lookback/input rows.
            assert bounds['start']>axis[29] or bounds['end']<axis[20], 'FINAL must not read unrelated sealed dates without an exposure reservation'


def test_existing_final_attempt_cannot_ignore_conflicting_selection_identity(client,app):
    from tests.test_walkforward_research import prepare_plan,development,selection
    from tests.test_portfolio_research import ok,post
    plan,*_=prepare_plan(client,app);report,_=development(client,app,plan);chosen=selection(client,plan,report)
    path='/walk-forward-plans/'+plan['id']+'/final-evaluations'
    queued=ok(client,path,{'selection_id':chosen['id']})
    conflict=post(client,path,{'selection_id':'different-frozen-selection'})
    assert conflict.status_code==409, 'A new request with the wrong frozen selection must not silently return the prior final job'
    same=ok(client,path,{'selection_id':chosen['id']})
    assert same['id']==queued['id']


def test_actual_final_poll_redaction_and_withdrawn_history_retain_reservation(client,app):
    from tests.test_walkforward_research import prepare_plan,development,selection,claim,complete
    from tests.test_portfolio_research import ok,post
    from apps.api.walkforward_research import execute_final
    plan,body,data,dates=prepare_plan(client,app);report,_=development(client,app,plan);chosen=selection(client,plan,report)
    job=claim(client,app,plan,'FINAL',chosen);result=execute_final(job['payload'],app.state.var_dir)
    done=complete(client,app,job,result);assert done.status_code==200,done.text
    assert 'predictions' not in str(done.json()['result']) and 'model_metrics' not in str(done.json()['result'])
    polled=client.get('/api/v1/jobs/'+job['id']).json()
    assert polled['result']['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED'
    path='/api/v1/walk-forward-plans/'+plan['id']
    before=client.get(path+'/final-report').json()
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'Independent final historical preservation'})
    after=client.get(path+'/bundle').json()
    assert after['final_report']['content']==before['content']
    assert after['final_report']['content_sha256']==before['content_sha256']
    assert after['access_state']['overlapping_final_reservations']==1
    assert not after['access_state']['fresh_unbiased_evidence']
    assert after['manifest']['reassessment']['current_eligibility']=='BLOCKED'
    assert post(client,'/walk-forward-plans/'+plan['id']+'/final-evaluations',{'selection_id':chosen['id']}).status_code==409
    kinds=[e['kind'] for e in after['lineage']['events']]
    assert 'FINAL_REPORT_READ' in kinds and 'FINAL_BUNDLE_READ' in kinds


def test_self_consistent_final_model_forgery_cannot_publish_or_erase_access(client,app):
    from tests.test_walkforward_research import prepare_plan,development,selection,claim,complete
    from apps.api.walkforward_research import execute_final
    from apps.api.core import digest
    plan,*_=prepare_plan(client,app);report,_=development(client,app,plan);chosen=selection(client,plan,report)
    job=claim(client,app,plan,'FINAL',chosen);result=execute_final(job['payload'],app.state.var_dir)
    result['predictions'][0]['score']+=1
    result['economic_or_model_sha256']=digest(result)
    response=complete(client,app,job,result)
    assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text
    detail=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()
    assert detail['access_state']['overlapping_final_reservations']==1
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/final-report').status_code==409


def test_full_legacy_read_blocked_but_past_projection_and_renamed_plan_do_not_claim_fresh(client,app):
    from tests.test_walkforward_research import prepare_plan
    from tests.test_portfolio_research import ok,post
    plan,body,data,dates=prepare_plan(client,app)
    assert client.get('/api/v1/datasets/'+data['id']+'/rows').status_code==409
    previous=client.get('/api/v1/datasets/'+data['id']+'/rows',params={'as_of':dates[35]+'T23:59:59+08:00'})
    assert previous.status_code==200
    legacy=ok(client,'/model-experiments',{'dataset_id':data['id']})
    assert post(client,'/model-experiments/'+legacy['id']+'/runs',{}).status_code==409
    body['name']='renamed protocol';body['plan']['id']='renamed-semantic-window'
    cloned=ok(client,'/walk-forward-plans',body)
    detail=client.get('/api/v1/walk-forward-plans/'+cloned['id']).json()
    assert plan['id'] in detail['access_state']['overlapping_plan_ids']
    assert detail['access_state']['fresh_unbiased_evidence'] is False
    assert detail['access_state']['blind_test'] is False


def test_disjoint_walkforward_registration_does_not_break_normalized_historical_asof(client,app):
    import json
    from tests.test_raw_independent import row,upload,spec,normalize
    from tests.test_reference_data import reference_payload
    from tests.test_portfolio_research import ok
    from tests.test_walkforward_research import prepare_plan
    rawrow=row(date='2024-01-02',available_at='2024-01-02T15:05:00+08:00')
    reference=ok(client,'/data/reference-versions',reference_payload({'rows':[rawrow]}))
    original=upload(client,json.dumps([rawrow]))
    converted=normalize(client,spec(original['id'],reference['id']))
    path='/api/v1/datasets/'+converted['dataset_id']+'/rows'
    params={'as_of':'2024-01-02T23:59:59+08:00'}
    before=client.get(path,params=params)
    assert before.status_code==200,before.text
    plan,body,*_=prepare_plan(client,app)
    assert body['plan']['final_holdout']['start']>'2024-01-02'
    after=client.get(path,params=params)
    assert after.status_code==200,after.text
    assert after.json()['items']==before.json()['items']
