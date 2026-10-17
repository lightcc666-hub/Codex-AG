"""Actual continuous ledger assertions, not concatenated per-fold NAV curves."""
import copy
import pytest
from fastapi import HTTPException
from apps.api.walkforward_portfolio_engine import simulate_walkforward_portfolio,SchedulePolicy
from tests.test_portfolio_exits import golden

NONE={'id':'no-exit','version':1,'kind':'NONE'}
SCHEDULE={'id':'daily-forecast','version':1}

def setup():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[]
    for row in args[3]:
        row.update(open='10',close='10',high='11',low='9',limit_up_price='12',limit_down_price='8',volume=500)
    batches=[]
    for i,day in enumerate(['2025-01-02','2025-01-03','2025-01-06','2025-01-07']):
        batches.append({'batch_id':'batch-'+day,'date':day,'fold_id':'fold-'+str(i//2),'modelhash':'model-'+str(i//2),
            'model_information_available_at':'2025-01-01T00:00:00+08:00','refit_cutoff':'2025-01-01T00:00:00+08:00',
            'decision_time':day+'T16:00:00+08:00','synthetic':True,
            'rows':[{'symbol':args[1]['allowed_symbols'][0],'score':'1','feature_available_at':day+'T15:05:00+08:00'}]})
    return args,actions,flows,batches

def run(args,actions,flows,batches,**kwargs):
    return simulate_walkforward_portfolio(batches,args[1],args[2],args[3],args[4],args[5],'2025-01-08',
        action_version=actions,flow_version=flows,schedule_policy=SCHEDULE,exit_policy=kwargs.pop('exit_policy',NONE),**kwargs)

def test_identical_partial_crossfold_preserves_order_identity_and_minimum_fee():
    args,actions,flows,batches=setup();result=run(args,actions,flows,batches);report=result['report']
    assert [f['quantity'] for f in report['fills']]==[500,500]
    assert [f['fee_cny'] for f in report['fills']]==['5.00','0.00']
    assert len({f['order_id'] for f in report['fills']})==1
    assert report['metrics']['final_nav_cny']=='10000.00'
    assert sum(e['event_type']=='INITIAL_CASH' for e in report['ledger'])==1
    assert result['boundaries'][1]['retained_order_ids']==[report['fills'][0]['order_id']]
    assert result['boundaries'][2]['quantities'][args[1]['allowed_symbols'][0]]==1000

def test_gap_and_missing_forecast_keep_pending_without_changing_start():
    args,actions,flows,batches=setup();batches[0]['rows']=[];batches=batches[:2]+batches[3:]
    result=run(args,actions,flows,batches)
    assert result['boundaries'][0]['reason_code']=='INCOMPLETE_FORECAST_UNIVERSE'
    assert result['report']['fills'][0]['date']=='2025-01-06'
    assert result['boundaries'][2]['status']=='GAP_KEEP_PENDING'
    assert result['report']['valuation_checkpoints'][0]['date']=='2025-01-02'
    assert result['coverage']['labels_used_for_trading_schedule'] is False

def test_exit_is_terminal_and_holding_clock_survives_fold_boundary():
    args,actions,flows,batches=setup()
    result=run(args,actions,flows,batches,exit_policy={'id':'hold','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':2})
    report=result['report']
    assert report['exit_state']['first_trigger_time']=='2025-01-06T16:00:00+08:00'
    assert [(f['side'],f['quantity']) for f in report['fills']]==[('BUY',500),('BUY',500),('SELL',500),('SELL',500)]
    assert report['metrics']['total_fees_cny']=='15.00'
    assert report['metrics']['final_nav_cny']=='9990.00'
    assert result['boundaries'][2]['reason_code']=='TERMINAL_EXIT_NO_REENTRY'

def test_receivables_block_rebalance_but_do_not_reset_action_or_cashflow_state():
    args,actions,flows=golden();_,_,_,batches=setup()
    result=run(args,actions,flows,batches)
    blocked=next(b for b in result['boundaries'] if b['date']=='2025-01-06')
    assert blocked['reason_code']=='BLOCK_WHILE_RECEIVABLES'
    ledger=result['report']['ledger']
    assert sum(e['event_type']=='ACTION_EX_CASH' for e in ledger)==1
    assert sum(e['event_type']=='ACTION_PAY' for e in ledger)==1
    assert sum(e['event_type']=='EXTERNAL_FLOW' for e in ledger)==1
    assert result['evaluation']['ledger_replay']=='EXACT_CENTS_INTEGER_SHARES_AND_RECEIVABLES'

def test_cash_control_is_actual_cash_ledger_same_flows():
    args,actions,flows=golden();_,_,_,batches=setup();result=run(args,actions,flows,batches,control_mode='CASH')
    assert result['report']['fills']==[]
    assert result['report']['metrics']['final_nav_cny']=='15005.00'

@pytest.mark.parametrize('change,code',[
    ('duplicate','FORECAST_SCHEDULE_ORDER'),('future_model','FORECAST_MODEL_FUTURE_INFORMATION'),
    ('future_feature','FORECAST_FEATURE_FUTURE_INFORMATION'),('model_changed','FOLD_MODEL_CHANGED'),
    ('universe','FORECAST_UNIVERSE_MISMATCH')])
def test_invalid_forecast_identity_fails_closed(change,code):
    args,actions,flows,batches=setup()
    if change=='duplicate':batches.insert(1,copy.deepcopy(batches[0]))
    if change=='future_model':batches[0]['refit_cutoff']='2025-01-03T00:00:00+08:00'
    if change=='future_feature':batches[0]['rows'][0]['feature_available_at']='2025-01-03T00:00:00+08:00'
    if change=='model_changed':batches[1]['modelhash']='different'
    if change=='universe':batches[0]['rows'].append(copy.deepcopy(batches[0]['rows'][0]))
    with pytest.raises(HTTPException) as exc:run(args,actions,flows,batches)
    assert exc.value.detail['code']==code

def test_schedule_rejects_user_tunable_control_and_unknown_gap_policy():
    with pytest.raises(Exception):SchedulePolicy.model_validate({**SCHEDULE,'control_mode':'CASH'})
    with pytest.raises(Exception):SchedulePolicy.model_validate({**SCHEDULE,'gap_policy':'RESET'})


def test_changed_rank_cancels_pending_before_new_side_orders():
    from tests.test_portfolio_engine import fixture,SYMBOLS
    args=list(fixture('10005.00',SYMBOLS[:2],['10.00','10.00']));args[1]['top_n']=1
    _,actions,flows,batches=setup()
    actions['coverage'].append({**actions['coverage'][0],'symbol':SYMBOLS[1]})
    for row in args[3]:row['volume']=300
    batches=batches[:2]
    for i,batch in enumerate(batches):
        batch['rows']=[{'symbol':symbol,'score':str(2 if j==i else 1),'feature_available_at':batch['date']+'T15:05:00+08:00'} for j,symbol in enumerate(SYMBOLS[:2])]
    result=run(args,actions,flows,batches);report=result['report']
    assert report['orders'][0]['status']=='CANCELLED_REBALANCE'
    assert report['orders'][0]['cancelled_quantity']==700
    assert result['boundaries'][1]['cancelled_order_ids']==[report['orders'][0]['order_id']]
    assert all(f['symbol']==SYMBOLS[1] for f in report['fills'][1:])
    assert report['nav'][-1]['positions'][0]['total_qty']==300 # same-day buys were locked at signal
    assert sum(e['event_type']=='INITIAL_CASH' for e in report['ledger'])==1


def test_preclose_forecast_cannot_observe_already_settled_daily_state():
    args,actions,flows,batches=setup();batches[1]['decision_time']='2025-01-03T15:30:00+08:00'
    with pytest.raises(HTTPException) as exc:run(args,actions,flows,batches)
    assert exc.value.detail['code']=='FORECAST_BEFORE_SETTLEMENT_CUTOFF'


def test_interval_counts_registered_forecast_sessions_and_cash_control_keeps_same_axis():
    args,actions,flows,batches=setup()
    result=simulate_walkforward_portfolio(batches,args[1],args[2],args[3],args[4],args[5],'2025-01-08',
        action_version=actions,flow_version=flows,schedule_policy={**SCHEDULE,'rebalance_every_forecast_sessions':2},exit_policy=NONE)
    assert result['boundaries'][1]['status']=='INTERVAL_KEEP_PENDING'
    assert result['boundaries'][3]['status']=='INTERVAL_KEEP_PENDING'
    cash=run(args,actions,flows,batches,control_mode='CASH')
    assert [p['date'] for p in cash['report']['nav']]==[p['date'] for p in result['report']['nav']]


def test_unfitted_fold_empty_placeholders_retain_cash_without_inventing_information_time():
    args,actions,flows,batches=setup()
    for batch in batches[:2]:
        batch['rows']=[];batch['model_information_available_at']=None
        batch['exclusions']=[{'symbol':args[1]['allowed_symbols'][0],'reason_code':'NO_FITTED_TRAIN_VALIDATION_MODEL'}]
    result=run(args,actions,flows,batches)
    assert result['boundaries'][0]['reason_code']=='INCOMPLETE_FORECAST_UNIVERSE'
    assert result['report']['fills'][0]['date']=='2025-01-07'
    assert result['report']['valuation_checkpoints'][0]['cash_cents']==1000500
