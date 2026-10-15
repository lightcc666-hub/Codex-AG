"""Exact entitlement stages and explicit-flow checkpoints; no external services."""
import copy
from datetime import date,timedelta
from decimal import Decimal
import pytest
from tests.test_portfolio_engine import fixture,SYMBOLS
from apps.api.portfolio_engine import build_target,simulate_target

def setup():
    args=list(fixture('12005.00',[SYMBOLS[0]],['12.00']))
    args[1]['valid_until']='2025-01-13T16:00:00+08:00';args[4]['coverage_end']='2025-01-13';args[5]['rules'][0]['effective_to']='2025-01-14'
    for offset in range(5):
        day=(date(2025,1,9)+timedelta(days=offset)).isoformat()
        for exchange in ('SH','SZ'):args[4]['calendar'].append({'exchange':exchange,'date':day,'is_open':date.fromisoformat(day).weekday()<5,'available_at':'2025-01-01T00:00:00+08:00','reason':'synthetic test'})
        if date.fromisoformat(day).weekday()<5:args[3].append({**args[3][-1],'date':day,'available_at':day+'T15:05:00+08:00'})
    for row in args[3]:
        price='12.00' if row['date']<='2025-01-03' else '10.00' if row['date']=='2025-01-06' else '8.00'
        row.update(open=price,close=price,high=str(Decimal(price)+1),low=str(Decimal(price)-1),limit_up_price=str(Decimal(price)+2),limit_down_price=str(Decimal(price)-2))
    actionbase={'instrument_id':'ins_600000','symbol':SYMBOLS[0],'announcement_time':'2025-01-01T00:00:00+08:00','available_at':'2025-01-01T00:00:00+08:00','cash_per_share':'0','share_ratio':'0','currency':'CNY','source_version':'synthetic-actions-v1','withholding_rate':'0'}
    actions={'id':'actions-example','version':1,'source_version':'synthetic-actions-v1','synthetic':True,'available_at':'2025-01-01T00:00:00+08:00','coverage':[{'symbol':SYMBOLS[0],'coverage_start':'2025-01-02','coverage_end':'2025-01-13','status':'COMPLETE'}],'actions':[{**actionbase,'action_id':'dividend','action_type':'CASH_DIVIDEND','record_date':'2025-01-03','ex_date':'2025-01-06','pay_date':'2025-01-08','cash_per_share':'2'},{**actionbase,'action_id':'bonus','action_type':'BONUS','record_date':'2025-01-06','ex_date':'2025-01-07','share_credit_date':'2025-01-09','tradable_date':'2025-01-10','share_ratio':'0.25'}]}
    flows={'id':'flows-example','version':1,'synthetic':True,'coverage_start':'2025-01-02','coverage_end':'2025-01-13','completeness':'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':[]}
    return args,actions,flows

def execute(args,actions,flows,end='2025-01-13'):
    target=build_target(*args,action_version=actions,flow_version=flows)
    return target,simulate_target(target,args[3],args[4],args[5],end,action_version=actions,flow_version=flows)

def test_buy_dividend_bonus_receivable_conservation_and_explicit_tradability():
    args,actions,flows=setup();target,report=execute(args,actions,flows)
    nav={r['date']:r for r in report['nav']}
    assert report['fills'][0]['quantity']==1000 and report['fills'][0]['fee_cny']=='5.00'
    assert all(r['nav_cny']=='12000.00' for r in nav.values())
    assert nav['2025-01-03']['receivable_cash_cny']=='0.00' # record eligibility alone creates no asset
    assert nav['2025-01-06']['receivable_cash_cny']=='2000.00' and nav['2025-01-06']['cash_cny']=='0.00'
    assert nav['2025-01-07']['receivable_shares']=={SYMBOLS[0]:250}
    assert nav['2025-01-08']['cash_cny']=='2000.00' and nav['2025-01-08']['receivable_cash_cny']=='0.00'
    assert nav['2025-01-09']['positions'][0]['total_qty']==1250
    assert nav['2025-01-09']['positions'][0]['sellable_qty']==1000
    assert nav['2025-01-10']['positions'][0]['sellable_qty']==1250
    assert report['metrics']['total_return'] is None
    assert 'SOURCE_FLAG_OMISSION_RESOLVED_BY_EXPLICIT_ACTION_VERSION' in report['warnings']
    assert len({e.get('source_event_key') for e in report['ledger'] if e.get('source_event_key')})==6
    assert report==execute(args,actions,flows)[1]

def test_explicit_flow_pre_post_cash_and_nav_are_neutral_for_evaluator():
    args,actions,flows=setup();flows['flows']=[{'flow_id':'deposit','business_time':'2025-01-07T16:00:00+08:00','available_at':'2025-01-07T16:00:00+08:00','amount_cny':'5000.00','source':'synthetic contribution'},{'flow_id':'withdraw','business_time':'2025-01-08T16:00:00+08:00','available_at':'2025-01-08T16:00:00+08:00','amount_cny':'-3000.00','source':'synthetic withdrawal'}]
    _,report=execute(args,actions,flows)
    checkpoints=report['valuation_checkpoints'];posts=[c for c in checkpoints if c['checkpoint_type']=='FLOW_POST']
    assert [c['external_flow_cents'] for c in posts]==[500000,-300000]
    assert [c['nav_cents'] for c in posts]==[1700000,1400000]
    assert report['metrics']['net_pnl_cny']=='-5.00'
    assert report['metrics']['cashflow_method']=='INDEPENDENT_EVALUATOR_REQUIRED'
    for post in posts:
        event=report['ledger'][post['ledger_event_count']-1]
        assert event['event_type']=='EXTERNAL_FLOW' and event['flow_id']==post['flow_id']

def test_split_adjusts_lots_and_cancels_old_unit_orders_without_new_wealth():
    args,actions,flows=setup();args[2].update(cash_cny='0.00',lots=[{'lot_id':'initial','symbol':SYMBOLS[0],'quantity':1000,'sellable_quantity':0,'frozen_quantity':0,'acquired_date':'2025-01-02','reference_cost_cny':'12000.00'}])
    actions['actions']=[{**actions['actions'][1],'action_id':'split','action_type':'SPLIT','record_date':'2025-01-03','ex_date':'2025-01-06','share_credit_date':'2025-01-06','tradable_date':'2025-01-06','share_ratio':'2'}]
    for row in args[3]:
        if row['date']>='2025-01-06':row.update(open='6.00',close='6.00',low='5.00',high='7.00',limit_up_price='8.00',limit_down_price='4.00')
    _,report=execute(args,actions,flows)
    assert all(p['nav_cny']=='12000.00' for p in report['nav'])
    assert next(p for p in report['nav'] if p['date']=='2025-01-06')['positions'][0]['total_qty']==2000
    assert sum(e['quantity_delta'] for e in report['ledger'])==2000

@pytest.mark.parametrize('defect',['coverage','missing_action','fractional','unsupported','future_pit','adjusted'])
def test_unknown_missing_unsupported_or_ambiguous_action_fails(defect):
    args,actions,flows=setup()
    if defect=='coverage':actions['coverage'][0]['status']='UNKNOWN'
    if defect=='missing_action':
        actions['actions']=[];args[3][1]['company_action']='DIVIDEND'
    if defect=='fractional':actions['actions'][1]['share_ratio']='0.0001'
    if defect=='unsupported':actions['actions'][1]['action_type']='RIGHTS'
    if defect=='future_pit':actions['actions'][0]['available_at']='2025-01-07T12:00:00+08:00'
    if defect=='adjusted':args[3][0]['price_type']='forward_adjusted'
    with pytest.raises(Exception):execute(args,actions,flows)

def test_unknown_flows_require_explicit_approximate_and_large_outflow_blocked():
    args,actions,flows=setup();flows['completeness']='UNKNOWN'
    with pytest.raises(Exception):execute(args,actions,flows)
    flows['valuation_policy']='APPROXIMATE_PREVIOUS_CLOSE';_,report=execute(args,actions,flows)
    assert not report['strict_valuation_eligible']
    flows['flows']=[{'flow_id':'overdraw','business_time':'2025-01-07T16:00:00+08:00','available_at':'2025-01-07T16:00:00+08:00','amount_cny':'-1.00','source':'synthetic withdrawal'}]
    with pytest.raises(Exception) as exc:execute(args,actions,flows)
    assert exc.value.detail['code']=='FLOW_INSUFFICIENT_CASH'

def test_missing_ex_price_cannot_add_receivable_to_old_cum_dividend_price():
    args,actions,flows=setup()
    args[3]=[r for r in args[3] if r['date']!='2025-01-06']
    with pytest.raises(Exception) as exc:execute(args,actions,flows)
    assert exc.value.detail['code']=='ACTION_EX_PRICE_UNAVAILABLE'

def test_ex_suspension_without_explicit_valuation_policy_blocks():
    args,actions,flows=setup()
    for row in args[3]:
        if row['date']=='2025-01-06':row['trade_status']='SUSPENDED'
    with pytest.raises(Exception) as exc:execute(args,actions,flows)
    assert exc.value.detail['code']=='ACTION_EX_VALUATION_UNVERIFIED'
