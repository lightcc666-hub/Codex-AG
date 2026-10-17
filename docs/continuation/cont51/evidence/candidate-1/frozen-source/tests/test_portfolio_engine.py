"""Hand-calculated research-only cents ledger and portfolio constraints."""
import copy
from datetime import date,timedelta
import pytest
from apps.api.portfolio_engine import build_target,simulate_target,PortfolioPolicy,AccountSnapshot,RuleSet
SYMBOLS=['SH.600000','SH.600036','SZ.000001']
def fixture(cash='10000.00',symbols=None,prices=None):
    symbols=symbols or SYMBOLS;prices=prices or ['10.00','20.00','30.00'][:len(symbols)]
    days=[(date(2025,1,2)+timedelta(days=i)).isoformat() for i in range(7)]
    ref={'name':'synthetic calendar','source':'hand-written test','source_version':'v1','license':'synthetic test only','source_document':'fixture://not-exchange-certified','synthetic':True,'provenance':'synthetic_fixture','coverage_start':days[0],'coverage_end':days[-1],'instruments':[],'calendar':[]}
    for symbol in symbols:
        ex,code=symbol.split('.');interval={'effective_from':days[0],'effective_to':None,'available_at':'2025-01-01T00:00:00+08:00'}
        ref['instruments'].append({'instrument_id':'ins_'+code,'exchange':ex,'local_code':code,'security_type':'STOCK','board':'MAINBOARD','currency':'CNY','listed_at':days[0],'delisted_at':None,'name_history':[{**interval,'name':'synthetic '+symbol}],'status_history':[{**interval,'status':'TRADING'}]})
    for day in days:
        for ex in ('SH','SZ'):ref['calendar'].append({'exchange':ex,'date':day,'is_open':date.fromisoformat(day).weekday()<5,'available_at':'2025-01-01T00:00:00+08:00','reason':'synthetic fixture'})
    rule={'rule_id':'assumed-mainboard','symbols':symbols,'board':'MAINBOARD','effective_from':days[0],'effective_to':'2025-01-09','available_at':'2025-01-01T00:00:00+08:00','tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,'tick_size':'0.01','commission_rate_buy':'0.0003','commission_rate_sell':'0.0003','min_commission_cny_buy':'5.00','min_commission_cny_sell':'5.00','stamp_rate_buy':'0','stamp_rate_sell':'0.0005','transfer_rate_buy':'0','transfer_rate_sell':'0','account_agreement':'SYNTHETIC_GOLDEN_NOT_REAL_ACCOUNT'}
    rules={'id':'rules-fixture','version':1,'provenance':'SYNTHETIC_ASSUMPTION','rules':[rule]}
    policy={'id':'policy-fixture','version':1,'strategy_version':'equal-fixture-v1','top_n':len(symbols),'allowed_symbols':symbols,'max_weight':'1','cash_buffer':'0','max_participation':'1','slippage_bps':'0','valid_until':'2025-01-08T16:00:00+08:00','session_close_time':'15:00','data_cutoff_time':'16:00'}
    batch={'batch_id':'prediction-fixture','decision_time':'2025-01-02T16:00:00+08:00','synthetic':True,'rows':[{'symbol':s,'score':1} for s in symbols]}
    account={'id':'account-fixture','version':1,'as_of':batch['decision_time'],'cash_cny':cash,'frozen_cash_cny':'0.00','lots':[]}
    rows=[]
    for day in days:
        if date.fromisoformat(day).weekday()>=5:continue
        for symbol,price in zip(symbols,prices):rows.append({'symbol':symbol,'date':day,'open':price,'high':str(int(float(price))+1)+'.00','low':str(int(float(price))-1)+'.00','close':price,'volume':100000,'available_at':day+'T15:05:00+08:00','trade_status':'TRADING','company_action':'NONE','limit_up_price':str(int(float(price))+2)+'.00','limit_down_price':str(int(float(price))-2)+'.00'})
    return batch,policy,account,rows,ref,rules

def test_three_stocks_golden_deterministic_lots_fees_nav():
    args=fixture();target=build_target(*args)
    assert [o['quantity'] for o in target['orders']]==[300,100,100]
    assert target['unallocated_cash']=='1985.00' and target['estimated_fees_cny']=='15.00'
    assert target==build_target(*args)
    report=simulate_target(target,args[3],args[4],args[5],'2025-01-08')
    assert report['metrics']['final_nav_cny']=='9985.00'
    assert report['metrics']['net_pnl_cny']=='-15.00'
    assert sum(e['cash_delta_cents'] for e in report['ledger'])==198500
    assert all(f['date']=='2025-01-03' for f in report['fills'])

def test_partial_order_minimum_charged_once_across_sessions():
    args=list(fixture('10005.00',[SYMBOLS[0]],['10.00']))
    capacities={'2025-01-03':300,'2025-01-06':400,'2025-01-07':300}
    for row in args[3]:row['volume']=capacities.get(row['date'],10000)
    target=build_target(*args);assert target['orders'][0]['quantity']==1000
    report=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [f['quantity'] for f in report['fills']]==[300,400,300]
    assert [f['fee_cny'] for f in report['fills']]==['5.00','0.00','0.00']
    assert [p['cash_cny'] for p in report['nav']]==['7000.00','3000.00','0.00']
    assert report['metrics']['final_nav_cny']=='10000.00'

def test_fee_cash_and_locked_concentration_fail_closed():
    args=list(fixture('1000.00',[SYMBOLS[0]],['10.00']))
    target=build_target(*args);assert target['orders']==[] and target['unallocated_cash']=='1000.00'
    args[2].update(cash_cny='4000.00',lots=[{'lot_id':'locked','symbol':SYMBOLS[0],'quantity':600,'sellable_quantity':0,'frozen_quantity':600,'acquired_date':'2025-01-02','reference_cost_cny':'6000.00'}]);args[1]['max_weight']='0.5'
    with pytest.raises(Exception) as exc:build_target(*args)
    assert exc.value.detail['code']=='LOCKED_CONCENTRATION_INFEASIBLE'

def test_missing_rules_calendar_future_quotes_and_cashflows_reject():
    args=list(fixture());bad=copy.deepcopy(args);bad[5]['rules'][0]['symbols']=[SYMBOLS[0]]
    with pytest.raises(Exception):build_target(*bad)
    bad=copy.deepcopy(args);bad[4]['calendar'].pop()
    with pytest.raises(Exception):build_target(*bad)
    bad=copy.deepcopy(args)
    for row in bad[3]:row['available_at']='2026-01-01T00:00:00+08:00'
    with pytest.raises(Exception) as exc:build_target(*bad)
    assert exc.value.detail['code']=='REFERENCE_PRICE_MISSING'
    bad=copy.deepcopy(args);bad[2]['cashflows']=[{'amount':'1.00'}]
    with pytest.raises(Exception):build_target(*bad)

def test_late_data_and_limit_suspension_never_fabricate_fills():
    args=list(fixture('10005.00',[SYMBOLS[0]],['10.00']))
    for row in args[3]:
        if row['date']=='2025-01-03':row['trade_status']='SUSPENDED'
        if row['date']=='2025-01-06':row['limit_up_price']='10.00'
        if row['date']=='2025-01-07':row['available_at']='2025-01-08T16:01:00+08:00'
    target=build_target(*args);report=simulate_target(target,args[3],args[4],args[5],'2025-01-08')
    assert [f['date'] for f in report['fills']]==['2025-01-08']
    assert {b['reason_code'] for b in report['orders'][0]['blocks']}=={'SUSPENDED_OR_UNAVAILABLE','LIMIT_UP_BUY_BLOCKED','MISSING_OR_LATE_DAILY_DATA'}

def test_initial_today_lot_cannot_claim_sellable():
    args=list(fixture());args[2]['lots']=[{'lot_id':'today','symbol':SYMBOLS[0],'quantity':100,'sellable_quantity':100,'frozen_quantity':0,'acquired_date':'2025-01-02','reference_cost_cny':'1000.00'}]
    with pytest.raises(Exception) as exc:build_target(*args)
    assert exc.value.detail['code']=='TPLUS_ONE_VIOLATION'

def test_sell_tax_actual_effective_rule_and_events_reconcile():
    args=list(fixture('0.00'))
    # Initial 1000 shares bought on an explicitly open earlier day, at 10; valued and sold at 11.
    args[0]['decision_time']='2025-01-03T16:00:00+08:00';args[2]['as_of']=args[0]['decision_time']
    args[2]['lots']=[{'lot_id':'prior-buy','symbol':SYMBOLS[0],'quantity':1000,'sellable_quantity':1000,'frozen_quantity':0,'acquired_date':'2025-01-02','reference_cost_cny':'10005.00'}]
    args[1]['allowed_symbols']=[SYMBOLS[1]];args[1]['top_n']=1;args[1]['cash_buffer']='0.99'
    for row in args[3]:
        if row['symbol']==SYMBOLS[0]:row.update(open='11.00',high='12.00',low='10.00',close='11.00',limit_up_price='13.00',limit_down_price='9.00')
    target=build_target(*args);assert target['orders'][0]['side']=='SELL' and target['orders'][0]['quantity']==1000
    report=simulate_target(target,args[3],args[4],args[5],'2025-01-06')
    assert report['fills'][0]['fee_components']=={'commission':'5.00','stamp':'5.50','transfer':'0.00'}
    assert report['nav'][-1]['cash_cny']=='10989.50'
    assert sum(e['cash_delta_cents'] for e in report['ledger'])==1098950
    assert sum(e['quantity_delta'] for e in report['ledger'] if e['symbol']==SYMBOLS[0])==0

def test_frozen_initial_cash_and_allowed_pool_never_bypass():
    args=list(fixture('10005.00',[SYMBOLS[0]],['10.00']));args[2]['frozen_cash_cny']='9000.00'
    target=build_target(*args);assert target['orders'][0]['quantity']==100 and target['unallocated_cash']=='9000.00'
    args[1]['allowed_symbols']=[SYMBOLS[1]]
    with pytest.raises(Exception) as exc:build_target(*args)
    assert exc.value.detail['code']=='ALL_CANDIDATES_FILTERED'

def test_tplus_calendar_not_midnight_and_stale_mark_retained():
    args=list(fixture('0.00',[SYMBOLS[0]],['10.00']))
    args[0]['decision_time']='2025-01-03T16:00:00+08:00';args[2]['as_of']=args[0]['decision_time']
    args[2]['lots']=[{'lot_id':'friday','symbol':SYMBOLS[0],'quantity':100,'sellable_quantity':0,'frozen_quantity':0,'acquired_date':'2025-01-03','reference_cost_cny':'1000.00'}]
    for day in args[4]['calendar']:
        if day['date']=='2025-01-06':day['is_open']=False
    for row in args[3]:
        if row['date']=='2025-01-07':row['available_at']='2025-01-08T16:01:00+08:00'
    target=build_target(*args);report=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [p['date'] for p in report['nav']]==['2025-01-07']
    assert report['nav'][0]['positions'][0]['sellable_qty']==100
    assert report['nav'][0]['positions'][0]['frozen_sell_qty']==0
    assert report['nav'][0]['valuation_status']=='STALE' and report['nav'][0]['nav_cny']=='1000.00'
    assert not report['strict_valuation_eligible']

def test_effective_fee_switch_accumulates_declared_logical_order_cost():
    args=list(fixture('10008.00',[SYMBOLS[0]],['10.00']))
    first=args[5]['rules'][0];first['effective_to']='2025-01-06'
    second=copy.deepcopy(first);second.update(rule_id='later-fee',effective_from='2025-01-06',effective_to='2025-01-09',commission_rate_buy='0.001')
    args[5]['rules'].append(second)
    for row in args[3]:row['volume']={'2025-01-03':300,'2025-01-06':400,'2025-01-07':300}.get(row['date'],10000)
    target=build_target(*args);report=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [f['fee_cny'] for f in report['fills']]==['5.00','0.00','2.90']
    assert [f['rule_id'] for f in report['fills']]==['assumed-mainboard','later-fee','later-fee']
    assert report['nav'][-1]['cash_cny']=='0.10'

def test_three_day_nav_drawdown_recomputed_from_exact_events():
    from decimal import Decimal
    args=list(fixture())
    for row in args[3]:
        if row['symbol']==SYMBOLS[0] and row['date'] in ('2025-01-06','2025-01-07'):
            price='11.00' if row['date']=='2025-01-06' else '9.00'
            row.update(open=price,close=price,high='12.00',low='8.00',limit_up_price='13.00',limit_down_price='7.00')
    target=build_target(*args);report=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [r['nav_cny'] for r in report['nav']]==['9985.00','10285.00','9685.00']
    assert report['metrics']['net_pnl_cny']=='-315.00'
    assert Decimal(report['metrics']['max_drawdown'])==1-Decimal(9685)/Decimal(10285)
    compound=Decimal(1)
    for row in report['nav']:compound*=1+Decimal(row['daily_return'])
    assert abs(compound-Decimal('0.9685'))<Decimal('1e-24')
