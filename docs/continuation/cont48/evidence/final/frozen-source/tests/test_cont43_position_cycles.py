"""Research FIFO cycles verified against actual exact-cent engine fixtures."""
from copy import deepcopy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.position_cycles import position_cycles
from tests.test_portfolio_exits import golden,run,policies
from tests.test_portfolio_actions import setup


def calc(report,flows,end='2025-01-08',policy=None):
    return position_cycles(report,flows,start_date='2025-01-02',end_date=end,cost_policy=policy)


def test_dividend_exit_complete_cycle_and_future_cutoff():
    args,actions,flows=golden();report=run(args,actions,flows,policies()[0])
    early=calc(report,flows,'2025-01-06')
    assert early['summary']['closed_cycle_count']==0 and len(early['open_cycles'])==1
    assert early['positions'][0]['remaining_cost_cny']=='10005.00'
    assert early['positions'][0]['unrealized_pnl_cny']=='-1005.00'
    assert early['exit_explanations'][0]['actual_fills']==[]
    value=calc(report,flows);closed=value['closed_cycles'][0]
    assert closed['realized_pnl_cny']=='-2014.00'
    assert closed['dividend_net_cny']=='1000.00' and closed['total_pnl_cny']=='-1014.00'
    assert value['summary']['losses']==1 and value['summary']['win_rate']=='0'
    assert value['positions']==[]


def test_bonus_pending_does_not_close_and_cost_total_preserved():
    args,actions,flows=setup();report=run(args,actions,flows,policies()[0],end='2025-01-13')
    pending=calc(report,flows,'2025-01-08')
    assert pending['summary']['closed_cycle_count']==0
    assert pending['positions'][0]['quantity']==0 and pending['positions'][0]['pending_share_quantity']==250
    assert pending['positions'][0]['remaining_cost_cny']=='0.00'
    final=calc(report,flows,'2025-01-13')
    assert final['summary']['closed_cycle_count']==1
    assert final['closed_cycles'][0]['total_pnl_cny']=='-20.00'
    assert final['closed_cycles'][0]['dividend_net_cny']=='2000.00'


def test_initial_unknown_and_declared_cost_never_use_mark():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[]
    args[2]['lots']=[{'lot_id':'initial','symbol':args[0]['rows'][0]['symbol'],'quantity':100,'sellable_quantity':0,'frozen_quantity':100,'acquired_date':'2025-01-02','reference_cost_cny':'123.00'}]
    report=run(args,actions,flows,None)
    initial=next(e for e in report['ledger'] if e['event_type']=='INITIAL_POSITION')
    unknown=calc(report,flows)
    assert unknown['positions'][0]['remaining_cost_cny'] is None
    policy={'method':'FIFO_CENTS_V1','initial_cost_basis':[{'event_id':initial['event_id'],'symbol':initial['symbol'],'quantity':100,'cost_cny':'765.43','reason':'fixed owner declaration'}]}
    known=calc(report,flows,policy=policy)
    expected=Decimal('765.43')+sum(Decimal(f['notional_cny'])+Decimal(f['fee_cny']) for f in report['fills'] if f['side']=='BUY')
    assert Decimal(known['positions'][0]['remaining_cost_cny'])==expected
    assert known['positions'][0]['cost_authority']=='DECLARED_NOT_BROKER_VERIFIED'
    bad=deepcopy(policy);bad['initial_cost_basis'][0]['quantity']=101
    with pytest.raises(HTTPException):calc(report,flows,policy=bad)


def test_split_preserves_cost_and_blocked_exit_keeps_open_loss():
    args,actions,flows=setup()
    actions['actions']=[{**actions['actions'][1],'action_id':'split','action_type':'SPLIT','record_date':'2025-01-03','ex_date':'2025-01-06','share_credit_date':'2025-01-06','tradable_date':'2025-01-06','share_ratio':'2'}]
    report=run(args,actions,flows,None,end='2025-01-13');value=calc(report,flows,'2025-01-13')
    assert value['positions'][0]['quantity']==2000 and value['positions'][0]['remaining_cost_cny']=='12005.00'
    args,actions,flows=golden();args[3][-1]['limit_down_price']=args[3][-1]['close']
    report=run(args,actions,flows,policies()[1]);value=calc(report,flows)
    assert value['summary']['open_cycle_count']==1 and value['summary']['win_rate'] is None
    assert value['exit_explanations'][0]['blocks'][-1]['reason_code']=='LIMIT_DOWN_SELL_BLOCKED'
    assert Decimal(value['positions'][0]['unrealized_pnl_cny'])<0


def partial_reentry_golden():
    symbol='SH.600000';cash=10000;q=0;events=[];fills=[];points=[];nav=[]
    def event(kind,day,qty=0,delta=0,fee=0):
        value={'event_id':'e'+str(len(events)),'event_type':kind,'date':day,'symbol':symbol if qty else None,
               'quantity_delta':qty,'cash_delta_cents':delta,'receivable_cash_delta_cents':0,'receivable_share_delta':{},
               'fee_components_cents':{'commission':fee} if kind=='SIMULATED_FILL' else {},'order_id':'o'+str(len(events)) if qty else None}
        events.append(value);return value
    event('INITIAL_CASH','2025-01-01',delta=cash)
    def point(kind,day):
        points.append({'checkpoint_type':kind,'date':day,'as_of':day+'T16:00:00+08:00','ledger_event_count':len(events),'cash_cents':cash,
            'positions':[{'symbol':symbol,'quantity':q,'mark_cents':110}], 'receivable_cash_cents':0,'receivable_shares':{},
            'nav_cents':cash+q*110,'valuation_status':'CURRENT','external_flow_cents':0,'flow_id':None})
    point('INITIAL','2025-01-01')
    for day,quantity,price in [('2025-01-02',3,100),('2025-01-03',-1,110),('2025-01-04',-2,110),('2025-01-05',1,100)]:
        delta=-quantity*price-1;cash+=delta;q+=quantity;e=event('SIMULATED_FILL',day,quantity,delta,1)
        fills.append({'fill_id':'f'+e['event_id'],'ledger_event_id':e['event_id'],'order_id':e['order_id'],'date':day,'symbol':symbol,
            'quantity':abs(quantity),'side':'BUY' if quantity>0 else 'SELL','price_cny':str(Decimal(price)/100),
            'notional_cny':str(Decimal(abs(quantity)*price)/100),'fee_cny':'0.01','fee_components':{'commission':'0.01'}})
        point('SESSION_PRE_FLOW',day);point('SESSION_END',day)
        nav.append({'date':day,'positions':[{'symbol':symbol,'total_qty':q,'sellable_qty':0,'frozen_sell_qty':0,'today_buy_qty':q if quantity>0 else 0}]})
    return {'ledger':events,'fills':fills,'nav':nav,'orders':[],'valuation_checkpoints':points,'action_coverage':'EXPLICIT_COMPLETE'}, {'completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]}


def test_partial_fifo_rounding_closure_and_reentry_are_distinct():
    report,flows=partial_reentry_golden();value=calc(report,flows,'2025-01-05')
    closed=value['closed_cycles'][0]
    assert closed['realized_pnl_cny']=='0.27' and closed['total_pnl_cny']=='0.27'
    assert closed['sales'][0]['allocations'][0]['consumed_cost_cny']=='1.00'
    assert closed['sales'][1]['allocations'][0]['consumed_cost_cny']=='2.01'
    assert value['positions'][0]['remaining_cost_cny']=='1.01'
    assert value['summary']['closed_cycle_count']==value['summary']['open_cycle_count']==1
    assert value['summary']['win_rate']=='1'
    before=calc(report,flows,'2025-01-03')
    assert before['closed_cycles']==[] and before['positions'][0]['remaining_cost_cny']=='2.01'


def test_missing_authority_returns_unknown_not_empty_verified_counts():
    value=calc({'ledger':[],'fills':[],'nav':[],'orders':[],'action_coverage':'LEGACY_UNVERIFIED_ACTION_COVERAGE'},None)
    assert value['status']=='UNKNOWN' and value['positions']==[]
    assert value['summary']['closed_cycle_count'] is None and value['summary']['open_cycle_count'] is None
    assert 'INDEPENDENT_LEDGER_EVALUATION_UNAVAILABLE' in value['warnings']


def test_incomplete_flow_qualifies_closed_cycles_as_unknown():
    args,actions,flows=golden();report=run(args,actions,flows,policies()[0])
    flows['completeness']='UNKNOWN'
    value=calc(report,flows)
    assert value['positions']==[] and value['closed_cycles']
    assert value['closed_cycles'][0]['realized_pnl_cny']=='-2014.00'
    assert value['status']=='UNKNOWN'
    assert 'INDEPENDENT_LEDGER_QUALIFICATION_UNKNOWN' in value['warnings']
