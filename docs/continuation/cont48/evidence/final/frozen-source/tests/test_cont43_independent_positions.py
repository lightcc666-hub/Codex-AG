"""Independent integer-ledger G1/G2 goldens, separate from author's fixtures."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from fastapi import HTTPException
from apps.api.position_cycles import position_cycles


def ledger_fixture(trades=None,*,initial_qty=0,initial_cash=1000000,deposit=0):
    s='SH.600000';cash=initial_cash;q=initial_qty;events=[];fills=[];points=[];nav=[]
    events.append(dict(event_id='initial-cash',event_type='INITIAL_CASH',date='2024-01-01',cash_delta_cents=cash,quantity_delta=0))
    if q:events.append(dict(event_id='initial-position',event_type='INITIAL_POSITION',date='2024-01-01',symbol=s,cash_delta_cents=0,quantity_delta=q))
    def cp(kind,day,mark,flow=False):
        points.append(dict(checkpoint_type=kind,date=day,as_of=day+'T16:00:00+08:00',ledger_event_count=len(events),cash_cents=cash,
            positions=[dict(symbol=s,quantity=q,mark_cents=mark)],receivable_cash_cents=0,receivable_shares={},nav_cents=cash+q*mark,
            valuation_status='CURRENT',flow_id='deposit' if flow else None,external_flow_cents=deposit if flow else 0))
    cp('INITIAL','2024-01-01',1000)
    trades=trades if trades is not None else [(100,1000,200,1000),(100,1200,200,1200),(-150,1400,300,1300),(-50,1100,100,1100)]
    for n,(qty,price,fee,mark) in enumerate(trades,2):
        day=f'2024-01-0{n}';eid=f'e{n}';oid=f'o{n}';cash-=qty*price+fee;q+=qty
        events.append(dict(event_id=eid,event_type='SIMULATED_FILL',date=day,symbol=s,cash_delta_cents=-qty*price-fee,
            quantity_delta=qty,order_id=oid,fee_components_cents={'commission':fee}))
        fills.append(dict(fill_id=f'f{n}',ledger_event_id=eid,order_id=oid,date=day,symbol=s,side='BUY' if qty>0 else 'SELL',quantity=abs(qty),
            price_cny=str(D(price)/100),notional_cny=str(D(abs(qty)*price)/100),fee_cny=str(D(fee)/100),fee_components={'commission':str(D(fee)/100)}))
        cp('SESSION_PRE_FLOW',day,mark)
        if n==2 and deposit:
            cash+=deposit;events.append(dict(event_id='deposit',event_type='EXTERNAL_FLOW',date=day,cash_delta_cents=deposit,quantity_delta=0,flow_id='deposit',external_flow_cents=deposit));cp('FLOW_POST',day,mark,True)
        cp('SESSION_END',day,mark)
        nav.append(dict(date=day,positions=[dict(symbol=s,total_qty=q,sellable_qty=0,frozen_sell_qty=0,today_buy_qty=max(qty,0))]))
    return dict(ledger=events,fills=fills,valuation_checkpoints=points,nav=nav,orders=[],exit_signals=[],action_coverage='COMPLETE'),dict(completeness='COMPLETE',valuation_policy='EXACT_SESSION_CLOSE',flows=[dict(flow_id='deposit',business_time='2024-01-02T16:00:00+08:00',amount_cny=str(D(deposit)/100))] if deposit else [])


def calc(report,flows,end='2024-01-05',start='2024-01-02',policy=None):
    return position_cycles(report,flows,start_date=start,end_date=end,cost_policy=policy)


def test_fifo_partial_open_then_one_complete_cycle_hand_amounts():
    report,flows=ledger_fixture();before=deepcopy(report)
    partial=calc(report,flows,end='2024-01-04')
    assert partial['summary']['closed_cycle_count']==0 and partial['summary']['win_rate'] is None
    cycle=partial['open_cycles'][0];p=partial['positions'][0]
    assert D(cycle['realized_pnl_cny'])==494
    assert D(p['remaining_cost_cny'])==601 and D(p['unrealized_pnl_cny'])==49 and p['quantity']==50
    closed=calc(report,flows)
    assert closed['summary']['closed_cycle_count']==1 and closed['positions']==[]
    assert D(closed['closed_cycles'][0]['total_pnl_cny'])==442
    assert D(closed['closed_cycles'][0]['sales'][-1]['realized_pnl_cny'])==-52
    assert report==before


def test_interval_clipping_retains_prior_lot_basis():
    report,flows=ledger_fixture()
    clipped=calc(report,flows,end='2024-01-04',start='2024-01-04')
    assert D(clipped['positions'][0]['remaining_cost_cny'])==601
    assert D(clipped['open_cycles'][0]['realized_pnl_cny'])==494
    assert 'LIFETIME' in clipped['definitions']['cycle_scope']


def test_unknown_initial_mixed_cost_never_turns_into_zero_or_win():
    report,flows=ledger_fixture([(100,1000,200,1000),(-150,1400,300,1300)],initial_qty=100)
    value=calc(report,flows,end='2024-01-03')
    assert value['open_cycles'][0]['realized_pnl_cny'] is None
    assert value['open_cycles'][0]['left_censored'] is True
    assert value['summary']['win_rate'] is None
    sale=value['open_cycles'][0]['sales'][0]
    assert sale['consumed_cost_cny'] is None
    assert any(a['consumed_cost_cny'] is None for a in sale['allocations'])


@pytest.mark.parametrize('bad',['quantity','symbol','event'])
def test_initial_declaration_cannot_bind_wrong_holding(bad):
    report,flows=ledger_fixture([(100,1000,200,1000)],initial_qty=100)
    item=dict(event_id='initial-position',symbol='SH.600000',quantity=100,cost_cny='0.00',reason='explicit synthetic opening declaration')
    if bad=='quantity':item['quantity']=99
    if bad=='symbol':item['symbol']='SZ.000001'
    if bad=='event':item['event_id']='e2'
    with pytest.raises(HTTPException):calc(report,flows,end='2024-01-02',policy={'method':'FIFO_CENTS_V1','initial_cost_basis':[item]})


def test_legacy_missing_checkpoints_cannot_be_available_diagnostic():
    report={'ledger':[],'fills':[],'nav':[],'orders':[],'action_coverage':'LEGACY_UNVERIFIED_ACTION_COVERAGE'}
    try:value=calc(report,None)
    except HTTPException:return
    assert value['status']=='UNKNOWN'


def test_cent_rounding_partial_sales_exhaust_remainder():
    report,flows=ledger_fixture([(3,1000,1,1000),(-1,1000,0,1000),(-1,1000,0,1000),(-1,1000,0,1000)])
    result=calc(report,flows);cycle=result['closed_cycles'][0]
    assert [D(s['consumed_cost_cny']) for s in cycle['sales']]==[D('10.00'),D('10.01'),D('10.00')]
    assert D(cycle['total_pnl_cny'])==D('-.01')
    assert result['summary']['losses']==1


def test_future_order_final_state_and_fills_not_exposed_at_cutoff():
    report,flows=ledger_fixture()
    report['exit_signals']=[{'date':'2024-01-04','exit_id':'exit','reason_code':'MANUAL_RESEARCH_EXIT','positions':[{'symbol':'SH.600000','desired_qty':200}]}]
    report['orders']=[{'order_id':'o4','exit_intent_id':'exit:SH.600000','status':'FILLED','blocks':[]},
        {'order_id':'o5','exit_intent_id':'exit:SH.600000','status':'FILLED','blocks':[{'date':'2024-01-05','reason':'FUTURE_BLOCK'}]}]
    result=calc(report,flows,end='2024-01-04');explanation=result['exit_explanations'][0]
    assert [f['fill_id'] for f in explanation['actual_fills']]==['f4']
    assert explanation['blocks']==[] and explanation['remaining_position_qty']==50
    assert 'FILLED' not in str(explanation)


@pytest.mark.parametrize('tamper',['duplicate','one_cent'])
def test_invalid_fill_ledger_rejected_before_cost_display(tamper):
    report,flows=ledger_fixture()
    if tamper=='duplicate':report['fills'].append(deepcopy(report['fills'][0]))
    else:report['fills'][0]['fee_components']['commission']='2.01'
    with pytest.raises(HTTPException):calc(report,flows)
