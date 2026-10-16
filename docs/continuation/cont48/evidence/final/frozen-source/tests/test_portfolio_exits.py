"""Exit execution remains a next-session, constrained raw-price ledger operation."""
import copy
from decimal import Decimal
import pytest
from apps.api.core import digest
from apps.api.portfolio_engine import build_target,simulate_target,ExitPolicy
from tests.test_portfolio_engine import fixture,SYMBOLS


def golden():
    args=list(fixture('10005.00',[SYMBOLS[0]],['10.00']))
    prices={'2025-01-02':'10','2025-01-03':'10','2025-01-06':'9','2025-01-07':'8','2025-01-08':'7.50'}
    for row in args[3]:
        price=Decimal(prices[row['date']]);row.update(open=str(price),close=str(price),high=str(price+1),low=str(price-1),limit_up_price=str(price+2),limit_down_price=str(price-2))
    stamp='2025-01-01T00:00:00+08:00'
    action={'action_id':'cash1','instrument_id':'ins_600000','symbol':SYMBOLS[0],'action_type':'CASH_DIVIDEND','announcement_time':stamp,'available_at':stamp,'record_date':'2025-01-03','ex_date':'2025-01-06','pay_date':'2025-01-07','cash_per_share':'1','share_ratio':'0','currency':'CNY','source_version':'golden-v1','withholding_rate':'0'}
    actions={'id':'golden-actions','version':1,'source_version':'golden-v1','synthetic':True,'available_at':stamp,'coverage':[{'symbol':SYMBOLS[0],'coverage_start':'2025-01-02','coverage_end':'2025-01-08','status':'COMPLETE'}],'actions':[action]}
    flows={'id':'golden-flows','version':1,'synthetic':True,'coverage_start':'2025-01-02','coverage_end':'2025-01-08','completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[{'flow_id':'deposit','business_time':'2025-01-06T16:00:00+08:00','available_at':stamp,'amount_cny':'5000','source':'synthetic declared contribution'}]}
    return args,actions,flows

def policies():
    return [{'id':'max-holding','version':1,'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':2},
            {'id':'drawdown','version':1,'kind':'UNIT_NAV_DRAWDOWN','drawdown_threshold':'0.05'}]

def run(args,actions,flows,policy,end='2025-01-08'):
    target=build_target(*args,action_version=actions,flow_version=flows)
    return simulate_target(target,args[3],args[4],args[5],end,action_version=actions,flow_version=flows,exit_policy=policy)


def test_four_day_cash_dividend_deposit_and_next_session_exit_golden():
    args,actions,flows=golden();hold=run(args,actions,flows,None)
    maximum=run(args,actions,flows,policies()[0]);drawdown=run(args,actions,flows,policies()[1])
    assert hold['metrics']['final_nav_cny']=='13500.00'
    assert maximum['metrics']['final_nav_cny']=='13991.00'
    assert drawdown['metrics']['final_nav_cny']=='13491.25'
    assert maximum['fills'][-1]['date']=='2025-01-07' and maximum['fills'][-1]['price_cny']=='8.00'
    assert drawdown['fills'][-1]['date']=='2025-01-08' and drawdown['fills'][-1]['price_cny']=='7.50'
    assert maximum['exit_state']['first_trigger_time']=='2025-01-06T16:00:00+08:00'
    assert drawdown['exit_state']['first_trigger_time']=='2025-01-07T16:00:00+08:00'
    assert maximum['metrics']['total_fees_cny']=='14.00' and drawdown['metrics']['total_fees_cny']=='13.75'
    assert drawdown['exit_signals'][0]['unit_nav']==drawdown['exit_signals'][1]['unit_nav']
    assert maximum['exit_state']['status']==drawdown['exit_state']['status']=='COMPLETED'


def test_limit_down_keeps_exit_quantity_in_loss_nav_and_never_charges_unfilled_fee():
    args,actions,flows=golden();args[3][-1]['limit_down_price']=args[3][-1]['close']
    report=run(args,actions,flows,policies()[1]);assert report['metrics']['final_nav_cny']=='13500.00'
    assert report['exit_state']['status']=='PENDING' and report['exit_state']['remaining_positions'][SYMBOLS[0]]==1000
    assert len(report['fills'])==1 and report['metrics']['total_fees_cny']=='5.00'
    assert report['orders'][-1]['remaining_quantity']==1000 and report['orders'][-1]['blocks'][-1]['reason_code']=='LIMIT_DOWN_SELL_BLOCKED'


def test_first_fill_holding_age_cancels_partial_entry_and_no_same_day_exit():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[]
    for row in args[3]:row['volume']=300
    report=run(args,actions,flows,{**policies()[0],'max_holding_sessions':1})
    assert report['orders'][0]['status']=='CANCELLED_EXIT' and report['orders'][0]['cancelled_quantity']==700
    assert [(f['side'],f['date'],f['quantity']) for f in report['fills']]==[('BUY','2025-01-03',300),('SELL','2025-01-06',300)]
    trigger=report['exit_signals'][0]['positions'][0]
    assert trigger['eligible_qty']==0 and trigger['blocked_qty']==300


def test_stale_held_mark_stickily_blocks_later_drawdown_signal():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[]
    args[3]=[r for r in args[3] if r['date']!='2025-01-06']
    report=run(args,actions,flows,policies()[1]);assert len(report['fills'])==1
    assert report['exit_state']['strict_signal_eligible'] is False
    assert all(s['status']=='BLOCKED' for s in report['exit_signals'][1:])
    assert report['exit_state']['status']=='NOT_TRIGGERED'


def test_bonus_credit_after_exit_retries_only_actual_residual_shares():
    from tests.test_portfolio_actions import setup
    args,actions,flows=setup()
    report=run(args,actions,flows,policies()[0],end='2025-01-13')
    sells=[f for f in report['fills'] if f['side']=='SELL']
    assert [(f['date'],f['quantity']) for f in sells]==[('2025-01-07',1000),('2025-01-10',250)]
    assert len({f['order_id'] for f in sells})==2
    assert report['metrics']['final_nav_cny']=='11985.00' and report['exit_state']['remaining_positions'][SYMBOLS[0]]==0
    assert report['exit_state']['status']=='COMPLETED'


def test_explicit_modes_share_symbol_session_volume_capacity_across_orders():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[];args[2]['cash_cny']='20005.00'
    for row in args[3]:row['volume']=700
    target=build_target(*args,action_version=actions,flow_version=flows)
    base=copy.deepcopy(target);base.pop('portfolio_id');order=base['orders'][0];order.pop('order_id');order['quantity']=600
    base['orders']=[copy.deepcopy(order),copy.deepcopy(order)];base['positions'][0]['target_quantity']=1200
    identifier='target_'+digest(base)[:24];base['portfolio_id']=identifier
    for i,o in enumerate(base['orders']):o['order_id']=identifier+f'_order_{i+1}'
    report=simulate_target(base,args[3],args[4],args[5],'2025-01-08',action_version=actions,flow_version=flows,exit_policy={'id':'none','version':1,'kind':'NONE'})
    for day in {f['date'] for f in report['fills']}:assert sum(f['quantity'] for f in report['fills'] if f['date']==day)<=700


@pytest.mark.parametrize('payload',[{'kind':'NONE','max_holding_sessions':2},{'kind':'MAX_HOLDING_SESSIONS'},{'kind':'UNIT_NAV_DRAWDOWN','drawdown_threshold':'0'},{'kind':'UNIT_NAV_DRAWDOWN','drawdown_threshold':'NaN'},{'kind':'MAX_HOLDING_SESSIONS','max_holding_sessions':True}])
def test_exit_policy_rejects_ambiguous_or_nonfinite_parameters(payload):
    with pytest.raises(Exception):ExitPolicy.model_validate({'id':'bad','version':1,**payload})
