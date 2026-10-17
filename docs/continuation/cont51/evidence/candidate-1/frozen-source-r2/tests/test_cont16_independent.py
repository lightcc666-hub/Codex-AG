"""Independent label-free OOS and continuous account acceptance probes."""
import copy
import pytest
from fastapi import HTTPException
from tests.test_cont15_independent import golden
from apps.api.walkforward_engine import run_walkforward,WalkForwardPlan
from apps.api.walkforward_predictions import build_oos_batches


def prepared():
    rows,config,plan,axis=golden()
    calculated=run_walkforward(rows,config,plan,axis)
    return rows,config,WalkForwardPlan.model_validate(plan),axis,calculated


def test_every_test_session_includes_last_unlabelled_dates_and_no_labels():
    rows,c,p,axis,fit=prepared()
    batches=build_oos_batches(rows,c,p,axis,fit,'DEVELOPMENT')
    assert [b['date'] for b in batches]==axis[24:30]+axis[40:46]
    assert all(len(b['rows'])==2 for b in batches)
    assert len(fit['folds'][0]['predictions'])==8
    assert len([r for b in batches[:6] for r in b['rows']])==12
    for batch in batches:
        assert batch['labels_used_for_inference'] is False
        assert all('label' not in r and 'label_end' not in r for r in batch['rows'])
    assert batches[5]['date']==axis[29] and batches[-1]['date']==axis[45]


def test_future_label_prices_availability_or_missing_row_cannot_remove_prior_prediction():
    rows,c,p,axis,fit=prepared()
    original=build_oos_batches(rows,c,p,axis,fit,'DEVELOPMENT')
    changed=copy.deepcopy(rows)
    # D24 label needs D25,D26: neither is a legal D24 feature dependency.
    for r in changed:
        if r['date']==axis[25]:
            r['available_at']='2030-01-01T16:00:00+08:00'
            for key in ('open','close','high','low'):r[key]=str(float(r[key])*100)
    changed=[r for r in changed if r['date']!=axis[26]]
    altered=build_oos_batches(changed,c,p,axis,fit,'DEVELOPMENT')
    assert altered[0]==original[0]
    assert [b['date'] for b in altered]==[b['date'] for b in original]
    assert not altered[2]['rows'] and altered[2]['exclusions']


def test_late_current_feature_keeps_empty_day_placeholder_not_future_backfill():
    rows,c,p,axis,fit=prepared()
    for r in rows:
        if r['date']==axis[24]:r['available_at']=axis[25]+'T16:00:00+08:00'
    batches=build_oos_batches(rows,c,p,axis,fit,'DEVELOPMENT')
    assert batches[0]['date']==axis[24] and batches[0]['rows']==[]
    assert len(batches[0]['exclusions'])==2
    assert len(batches)==12


def test_future_model_information_cutoff_rejects_not_silent_date_pruning():
    rows,c,p,axis,fit=prepared()
    fit['folds'][0]['information_available_at']=axis[25]+'T16:00:00+08:00'
    with pytest.raises(HTTPException) as error:
        build_oos_batches(rows,c,p,axis,fit,'DEVELOPMENT')
    assert error.value.detail['code']=='OOS_MODEL_FUTURE'


def test_final_inference_model_must_bind_current_plan_and_configuration():
    rows,c,p,axis,fit=prepared()
    other=c.model_copy(update={'lookback':3})
    with pytest.raises(HTTPException):
        build_oos_batches(rows,other,p,axis,fit,'FINAL',final_model=fit['final_model'])


def continuous_golden():
    from tests.test_portfolio_exits import golden as exit_golden
    args,actions,flows=exit_golden()
    end='2025-01-09';args[1]['valid_until']=end+'T16:00:00+08:00'
    args[4]['coverage_end']=end
    for exchange in ('SH','SZ'):
        args[4]['calendar'].append({'exchange':exchange,'date':end,'is_open':True,'available_at':'2025-01-01T00:00:00+08:00','reason':'synthetic independent golden'})
    for rule in args[5]['rules']:
        rule.update(effective_to='2025-01-10',commission_rate_buy='0',commission_rate_sell='0')
    args[3].append({**args[3][-1],'date':end,'available_at':end+'T15:05:00+08:00'})
    for row in args[3]:
        price='10' if row['date']<='2025-01-06' else '9'
        row.update(open=price,close=price,high='11',low='8',limit_up_price='12',limit_down_price='7',volume=500)
    actions['coverage'][0]['coverage_end']=end
    actions['actions'][0].update(record_date='2025-01-06',ex_date='2025-01-07',pay_date='2025-01-08')
    flows['coverage_end']=end;flows['flows'][0]['business_time']='2025-01-07T16:00:00+08:00'
    batches=[]
    for i,day in enumerate(['2025-01-02','2025-01-03','2025-01-06']):
        batches.append({'batch_id':'independent-'+day,'date':day,'fold_id':'F1' if i==0 else 'F2','modelhash':'M1' if i==0 else 'M2',
            'model_information_available_at':'2025-01-01T00:00:00+08:00','refit_cutoff':'2025-01-01T00:00:00+08:00',
            'decision_time':day+'T16:00:00+08:00','synthetic':True,'rows':[{'symbol':'SH.600000','score':'1','feature_available_at':day+'T15:05:00+08:00'}]})
    return args,actions,flows,batches


def test_continuous_five_day_preimplementation_partial_dividend_flow_golden():
    from decimal import Decimal
    from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
    args,actions,flows,batches=continuous_golden()
    value=simulate_walkforward_portfolio(batches,args[1],args[2],args[3],args[4],args[5],'2025-01-09',action_version=actions,flow_version=flows,schedule_policy={'id':'fixed-daily','version':1},exit_policy={'id':'hold-three','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':3})
    report=value['report'];fills=report['fills']
    assert [(f['side'],f['quantity'],f['fee_cny']) for f in fills]==[('BUY',500,'5.00'),('BUY',500,'0.00'),('SELL',500,'7.25'),('SELL',500,'2.25')]
    assert fills[0]['order_id']==fills[1]['order_id'] and fills[2]['order_id']==fills[3]['order_id']
    assert report['metrics']['final_nav_cny']=='14990.50' and report['metrics']['total_fees_cny']=='14.50'
    assert report['exit_state']['first_trigger_time']=='2025-01-07T16:00:00+08:00'
    assert sum(e['event_type']=='INITIAL_CASH' for e in report['ledger'])==1
    for kind in ('ACTION_EX_CASH','ACTION_PAY','EXTERNAL_FLOW'):
        assert sum(e['event_type']==kind for e in report['ledger'])==1
    expected=Decimal(10000)/10005*Decimal('14990.50')/15000-1
    assert abs(Decimal(value['evaluation']['total_return'])-expected)<Decimal('1e-25')
    assert any(b['date']=='2025-01-07' and b['status']=='GAP_KEEP_PENDING' for b in value['boundaries'])


@pytest.mark.parametrize('mode,nav,fees',[('CANDIDATE','15000.00','5.00'),('CASH','15005.00','0.00')])
def test_same_schedule_no_exit_and_cash_controls_have_actual_hand_ledger(mode,nav,fees):
    from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
    args,actions,flows,batches=continuous_golden()
    value=simulate_walkforward_portfolio(batches,args[1],args[2],args[3],args[4],args[5],'2025-01-09',action_version=actions,flow_version=flows,schedule_policy={'id':'fixed-daily','version':1},exit_policy={'id':'none','version':1,'kind':'NONE'},control_mode=mode)
    assert value['report']['metrics']['final_nav_cny']==nav
    assert value['report']['metrics']['total_fees_cny']==fees
    assert sum(e['event_type']=='INITIAL_CASH' for e in value['report']['ledger'])==1
    assert sum(e['event_type']=='EXTERNAL_FLOW' for e in value['report']['ledger'])==1
    if mode=='CASH':assert value['report']['fills']==[]


def test_final_portfolio_fixed_protocol_and_cash_are_not_leaked_in_job_poll(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import development,selection,claim,complete
    from apps.api.walkforward_research import execute_final
    plan,body,*_=prepare_portfolio_plan(client,app)
    report,dev=development(client,app,plan)
    chosen=selection(client,plan,report);job=claim(client,app,plan,'FINAL',chosen)
    final=execute_final(job['payload'],app.state.var_dir)
    assert final['portfolio']['protocol_sha256']==dev['portfolio']['protocol_sha256']
    assert dev['portfolio']['arms']['candidate']['evaluation']['initial_nav_cny']=='100000.00'
    assert final['portfolio']['arms']['candidate']['evaluation']['initial_nav_cny']=='120000.00'
    response=complete(client,app,job,final);assert response.status_code==200,response.text
    polled=client.get('/api/v1/jobs/'+job['id']).json()['result']
    assert polled['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED'
    assert 'portfolio' not in polled and 'predictions' not in polled
    assert all('label' not in row for batch in final['portfolio']['prediction_batches'] for row in batch['rows'])


def test_final_portfolio_self_consistent_forged_cash_cannot_publish(client,app):
    from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
    from tests.test_walkforward_research import development,selection,claim,complete
    from apps.api.walkforward_research import execute_final
    from apps.api.core import digest
    plan,*_=prepare_portfolio_plan(client,app);report,_=development(client,app,plan)
    chosen=selection(client,plan,report);job=claim(client,app,plan,'FINAL',chosen)
    final=execute_final(job['payload'],app.state.var_dir)
    final['portfolio']['arms']['candidate']['report']['ledger'][0]['cash_delta_cents']+=100
    final['economic_or_model_sha256']=digest(final['portfolio'])
    result=complete(client,app,job,final)
    assert result.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in result.text
    path='/api/v1/walk-forward-plans/'+plan['id']
    assert client.get(path+'/final-report').status_code==409
    assert client.get(path).json()['access_state']['overlapping_final_reservations']==1


def test_crossfold_bonus_pending_equity_credit_keeps_nav_and_entitlement_once():
    from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio
    args,actions,flows,batches=continuous_golden()
    bonus={**actions['actions'][0],'action_id':'bonus-independent','action_type':'BONUS','record_date':'2025-01-07','ex_date':'2025-01-08','pay_date':None,'share_credit_date':'2025-01-09','tradable_date':'2025-01-09','cash_per_share':'0','share_ratio':'0.25'}
    actions['actions'].append(bonus)
    for row in args[3]:
        if row['date']>='2025-01-08':row.update(open='7.20',close='7.20',high='8',low='7',limit_down_price='6',limit_up_price='9')
    value=simulate_walkforward_portfolio(batches,args[1],args[2],args[3],args[4],args[5],'2025-01-09',action_version=actions,flow_version=flows,schedule_policy={'id':'fixed-daily','version':1},exit_policy={'id':'none','version':1,'kind':'NONE'})
    report=value['report'];points=[p for p in report['valuation_checkpoints'] if p['checkpoint_type']=='SESSION_END']
    ex=next(p for p in points if p['date']=='2025-01-08');credit=points[-1]
    assert ex['receivable_shares']=={'SH.600000':250}
    assert ex['nav_cents']==credit['nav_cents']==1500000
    assert sum(p['quantity'] for p in credit['positions'])==1250
    assert not credit['receivable_shares'] or sum(credit['receivable_shares'].values())==0
    assert report['metrics']['total_fees_cny']=='5.00'
