"""Predeclared OOS inference to real after-cost ledger and fenced publication."""
import copy
from datetime import date,timedelta
from decimal import Decimal
import pytest
from apps.api.data import demo_payload
from apps.api.core import digest
from apps.api.walkforward_research import execute_development,execute_final
from test_reference_data import reference_payload
from test_portfolio_research import ok,post
from test_walkforward_research import claim,complete,development

def prepare_portfolio_plan(client,app,*,change=None,register=True):
    raw=demo_payload().model_dump(mode='json')
    for row in raw['rows']:
        row['limit_up_price']=str((Decimal(row['high'])*Decimal('1.2')).quantize(Decimal('.01')))
        row['limit_down_price']=str((Decimal(row['low'])*Decimal('.8')).quantize(Decimal('.01')))
    ref=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=ref['id']
    data=ok(client,'/datasets/import',raw);dates=sorted({r['date'] for r in raw['rows']});symbols=data['symbols'];end=lambda d:d+'T23:59:59.999999+08:00'
    rng=lambda a,b:{'start':dates[a],'end':dates[b]}
    policy=ok(client,'/portfolio-policies',{'id':'wf-pf-policy','version':1,'strategy_version':'wf-fixed-v1','top_n':2,'allowed_symbols':symbols,'max_weight':'0.6','cash_buffer':'0.05','max_participation':'0.01','slippage_bps':'5','valid_until':end(dates[-1]),'session_close_time':'15:00','data_cutoff_time':'16:00'})
    account=lambda label,day,cash:ok(client,'/research-account-snapshots',{'id':label,'version':1,'as_of':end(day),'cash_cny':cash,'frozen_cash_cny':'0.00','lots':[]})
    dev=account('wf-dev-account',dates[37],'100000.00');final=account('wf-final-account',dates[62],'120000.00')
    rule={'rule_id':'synthetic-mainboard','symbols':symbols,'board':'MAINBOARD','effective_from':dates[0],'effective_to':(date.fromisoformat(dates[-1])+timedelta(days=1)).isoformat(),'available_at':'2024-01-01T00:00:00+08:00','tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,'tick_size':'0.01','commission_rate_buy':'0.0003','commission_rate_sell':'0.0003','min_commission_cny_buy':'5.00','min_commission_cny_sell':'5.00','stamp_rate_buy':'0','stamp_rate_sell':'0.0005','transfer_rate_buy':'0','transfer_rate_sell':'0','account_agreement':'synthetic software fixture only'}
    rules=ok(client,'/portfolio-rules',{'id':'wf-rules','version':1,'provenance':'SYNTHETIC_ASSUMPTION','rules':[rule]})
    actions=ok(client,'/portfolio-actions',{'id':'wf-actions','version':1,'source_version':'synthetic-v1','synthetic':True,'available_at':'2024-01-01T00:00:00+08:00','coverage':[{'symbol':s,'coverage_start':dates[0],'coverage_end':dates[-1],'status':'COMPLETE'} for s in symbols],'actions':[]})
    flows=ok(client,'/portfolio-flows',{'id':'wf-flows','version':1,'synthetic':True,'coverage_start':dates[0],'coverage_end':dates[-1],'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]})
    portfolio={'policy_id':policy['id'],'rules_id':rules['id'],'development_account_id':dev['id'],'final_account_id':final['id'],'action_version_id':actions['id'],'flow_version_id':flows['id'],
       'exit_policy':{'id':'fixed-none','version':1,'kind':'NONE'},'schedule':{'id':'daily-oos','version':1,'rebalance_every_forecast_sessions':1,'gap_policy':'KEEP_PENDING','cross_fold_policy':'CARRY','receivable_policy':'BLOCK_WHILE_RECEIVABLES','stale_policy':'BLOCK_REBALANCE','partial_universe_policy':'BLOCK_DAY','order_replace_policy':'KEEP_IDENTICAL_CANCEL_CHANGED'}}
    body={'name':'Continuous predeclared OOS','question':'Can OOS forecasts carry exact account state across folds?','hypothesis':'No fold reset or future-label selection','dataset_id':data['id'],'research_view_id':None,
       'model':{'factors':['momentum','volume_ratio'],'lookback':2,'horizon':1,'candidate_alphas':[.1,1.]},
       'plan':{'id':'two-expanding','version':1,'mode':'EXPANDING','refit_every_sessions':13,'folds':[
         {'fold_id':'F1','train':rng(0,24),'validation':rng(27,34),'test':rng(37,45),'refit_cutoff':end(dates[34])},
         {'fold_id':'F2','train':rng(0,37),'validation':rng(40,47),'test':rng(50,58),'refit_cutoff':end(dates[47])}],
         'final_holdout':rng(62,79),'evaluation_cutoff':end(dates[61]),'final_evaluation_cutoff':end(dates[79]),'embargo':{'label_horizon_sessions':1,'publish_delay_sessions':0}},
       'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},
       'method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER','research_source':{'kind':'USER_PROPOSAL','id':'synthetic-fixed','version':'1','known_at':'2024-01-01T00:00:00+08:00'},'max_seconds':60,'portfolio':portfolio}
    if change:change(body)
    return (ok(client,'/walk-forward-plans',body) if register else None),body,data,dates

def test_real_oos_ledger_chain_final_seal_prediction_artifact_and_restore(client,app,tmp_path):
    plan,body,data,dates=prepare_portfolio_plan(client,app)
    envelope,result=development(client,app,plan);pf=result['portfolio'];candidate=pf['arms']['candidate']
    assert result['coverage']['maximum_semantically_read_date']==dates[58]
    assert [b['date'] for b in pf['prediction_batches']]==dates[37:46]+dates[50:59]
    assert all(not b['labels_used_for_inference'] and b['rows'] for b in pf['prediction_batches'])
    assert sum(e['event_type']=='INITIAL_CASH' for e in candidate['report']['ledger'])==1
    assert candidate['report']['fills'] and Decimal(candidate['report']['metrics']['total_fees_cny'])>0
    assert candidate['evaluation']['status']=='EXACT'
    assert not pf['arms']['cash']['report']['fills']
    saved=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/predictions').json()
    assert saved['id']==pf['prediction_set_id'] and saved['content']==pf['prediction_set']
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/predictions',params={'phase':'FINAL'}).status_code==409
    assert client.get('/api/v1/datasets/'+data['id']+'/rows').status_code==409
    selection=ok(client,'/walk-forward-plans/'+plan['id']+'/selections',{'expected_development_report_sha256':envelope['content_sha256'],'reason':'Fixed before final; no changes to portfolio policy'})
    job=claim(client,app,plan,'FINAL',selection);final=execute_final(job['payload'],app.state.var_dir)
    response=complete(client,app,job,final);assert response.status_code==200,response.text
    assert response.json()['result']['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED'
    assert final['portfolio']['arms']['candidate']['evaluation']['initial_nav_cny']=='120000.00'
    assert final['portfolio']['protocol_sha256']==pf['protocol_sha256']
    assert final['portfolio']['prediction_batches'][0]['model_sha256']==selection['content']['model']['model_sha256']
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/predictions?phase=FINAL').status_code==200
    bundle=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/bundle').json();assert bundle['final_report']['content']==final
    from apps.api.platform import create_backup,restore_backup
    from apps.api.portfolio_research import read_object
    backup=create_backup(app.state.var_dir);restored=tmp_path/'restored';restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert read_object(restored,pf['prediction_set_id'],'wf_prediction_set')['content']==pf['prediction_set']

@pytest.mark.parametrize('mutation',['prediction','ledger','fees'])
def test_forged_cost_or_prediction_self_hash_cannot_publish(client,app,mutation):
    plan,*_=prepare_portfolio_plan(client,app);job=claim(client,app,plan);value=execute_development(job['payload'],app.state.var_dir)
    if mutation=='prediction':value['portfolio']['prediction_batches'][0]['rows'][0]['score']=999
    elif mutation=='ledger':value['portfolio']['arms']['candidate']['report']['ledger'][0]['cash_delta_cents']+=1
    else:value['portfolio']['arms']['candidate']['report']['metrics']['total_fees_cny']='0.00'
    value['economic_or_model_sha256']=digest(value['portfolio'])
    response=complete(client,app,job,value);assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/predictions').status_code==409

def test_wrong_final_account_rejected_before_registration(client,app):
    _,body,_,_=prepare_portfolio_plan(client,app,register=False);body['portfolio']['final_account_id']=body['portfolio']['development_account_id']
    response=post(client,'/walk-forward-plans',body);assert response.status_code==422 and 'WALKFORWARD_PORTFOLIO_ACCOUNT' in response.text

def test_portfolio_cannot_be_added_or_changed_at_run_time(client,app):
    plan,body,*_=prepare_portfolio_plan(client,app)
    # Reject late policy injection instead of silently ignoring user intent.
    payload={'portfolio':{**body['portfolio'],'exit_policy':{'id':'late-change','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':1}}}
    response=post(client,'/walk-forward-plans/'+plan['id']+'/development-runs',payload)
    assert response.status_code==422
    stored=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()
    assert stored['content']['config']['portfolio']==plan['content']['config']['portfolio']

def test_unfitted_first_fold_preserves_date_and_account_origin(client,app):
    plan,_,_,dates=prepare_portfolio_plan(client,app,change=lambda b:b['model'].update(lookback=20))
    envelope,result=development(client,app,plan)
    batches=result['portfolio']['prediction_batches']
    assert batches[0]['date']==dates[37] and not batches[0]['rows']
    assert any(x['reason_code']=='NO_FITTED_TRAIN_VALIDATION_MODEL' for x in batches[0]['exclusions'])
    report=result['portfolio']['arms']['candidate']['report']
    assert report['ledger'][0]['date']==dates[37]
    assert sum(e['event_type']=='INITIAL_CASH' for e in report['ledger'])==1
    assert result['portfolio']['arms']['candidate']['coverage']['blocked_rebalances']>=9

def test_action_withdrawal_before_publication_blocks_all_new_outputs(client,app):
    plan,body,*_=prepare_portfolio_plan(client,app);job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    action=plan['content']['portfolio_protocol']['objects']['actions']
    ok(client,'/portfolio-actions/'+action['id']+'/withdraw',{'expected_sha256':action['content_sha256'],'expected_version':0,'reason':'synthetic withdrawal race'})
    response=complete(client,app,job,result)
    assert response.status_code==409 or response.status_code==200 and response.json()['status']=='FAILED'
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/development-report').status_code==409
    from apps.api.core import database
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM portfolio_objects WHERE kind='wf_prediction_set'").fetchone()[0]==0
