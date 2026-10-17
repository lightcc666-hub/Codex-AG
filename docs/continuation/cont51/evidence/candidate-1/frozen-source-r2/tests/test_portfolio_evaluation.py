"""Hand-computable independent ledger evaluation; no model-provided metrics."""
import copy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.portfolio_evaluation import evaluate_portfolio


def five_days(*,stale=False,unknown=False):
    events=[{'event_id':'initial-cash','event_type':'INITIAL_CASH','cash_delta_cents':0,'quantity_delta':0},
            {'event_id':'initial-stock','event_type':'INITIAL_POSITION','cash_delta_cents':0,'symbol':'SH.600000','quantity_delta':1000}]
    points=[];cash=0;flows=[]
    def checkpoint(kind,day,mark,flow=None):
        points.append({'checkpoint_type':kind,'date':day,'as_of':day+'T16:00:00+08:00',
                       'ledger_event_count':len(events),'cash_cents':cash,
                       'positions':[{'symbol':'SH.600000','quantity':1000,'mark_cents':mark}],
                       'receivable_cash_cents':0,'receivable_shares':{},'nav_cents':cash+1000*mark,
                       'valuation_status':'STALE' if stale and day=='2024-01-05' else 'CURRENT',
                       'flow_id':flow[0] if flow else None,'external_flow_cents':flow[1] if flow else 0})
    checkpoint('INITIAL','2024-01-03',1000)
    for day,mark,delta in [('2024-01-04',1100,500000),('2024-01-05',940,-400000),('2024-01-08',940,260000),('2024-01-09',1200,0),('2024-01-10',1122,0)]:
        checkpoint('SESSION_PRE_FLOW',day,mark)
        if delta:
            fid='flow-'+day;cash+=delta
            events.append({'event_id':fid,'event_type':'EXTERNAL_FLOW','flow_id':fid,'cash_delta_cents':delta,'quantity_delta':0,'external_flow_cents':delta})
            flows.append({'flow_id':fid,'business_time':day+'T16:00:00+08:00','amount_cny':str(Decimal(delta)/100)})
            checkpoint('FLOW_POST',day,mark,(fid,delta))
        checkpoint('SESSION_END',day,mark)
    contract={'completeness':'UNKNOWN' if unknown else 'COMPLETE','valuation_policy':'APPROXIMATE_PREVIOUS_CLOSE' if stale or unknown else 'EXACT_SESSION_CLOSE','flows':flows}
    return {'ledger':events,'valuation_checkpoints':points,'metrics':{'total_return':'999999','max_drawdown':'0'}},contract


def test_five_day_hand_twr_drawdown_cash_baseline_and_weekly_compounding():
    report,flows=five_days();r=evaluate_portfolio(report,flow_version=flows)
    assert r['status']=='EXACT' and r['strict_drawdown_eligible']
    assert Decimal(r['total_return'])==Decimal('.1286')
    assert Decimal(r['max_drawdown'])==Decimal('.10')
    assert r['final_nav_cny']=='14820.00' and r['net_external_flow_cny']=='3600.00'
    assert r['cashflow_adjusted_pnl_cny']=='1220.00'
    assert [Decimal(p['daily_return']) for p in r['unit_nav_points']]==list(map(Decimal,['.1','-.1','0','.2','-.05']))
    assert [Decimal(p['return']) for p in r['periods']['weekly']]==[Decimal('-.01'),Decimal('.14')]
    assert Decimal(r['periods']['monthly'][0]['return'])==Decimal('.1286')
    assert r['baselines']['cash']['final_nav_cny']=='13600.00' and r['baselines']['cash']['total_return']=='0'
    assert r['baselines']['market_total_return']['status']=='MISSING'
    assert r['excess_return_ratio'] is None and r['information_ratio'] is None and r['annualization_factor'] is None


@pytest.mark.parametrize('stale,unknown',[(True,False),(False,True),(True,True)])
def test_missing_flow_completeness_or_stale_marks_never_qualify_strict_drawdown(stale,unknown):
    report,flows=five_days(stale=stale,unknown=unknown);r=evaluate_portfolio(report,flow_version=flows)
    assert r['status']=='APPROXIMATE' and not r['strict_drawdown_eligible']
    assert not r['baselines']['cash']['comparison_eligible']


def test_pure_cashflows_and_same_session_multiple_flows_leave_unit_nav_unchanged():
    report,flows=five_days()
    for point in report['valuation_checkpoints']:
        point['positions'][0]['mark_cents']=1000;point['nav_cents']=point['cash_cents']+1000000
    r=evaluate_portfolio(report,flow_version=flows)
    assert Decimal(r['total_return'])==0 and Decimal(r['max_drawdown'])==0
    assert all(Decimal(p['unit_nav'])==1 for p in r['unit_nav_points'])


@pytest.mark.parametrize('tamper',['nav','cash','quantity','receivable','duplicate_event','missing_flow','wrong_flow_amount','skip_flow_checkpoint','duplicate_session_end','reversed_points'])
def test_forged_or_incomplete_accounting_rejected(tamper):
    report,flows=five_days();point=report['valuation_checkpoints'][-1]
    if tamper=='nav':point['nav_cents']+=1
    elif tamper=='cash':point['cash_cents']+=1
    elif tamper=='quantity':point['positions'][0]['quantity']+=1
    elif tamper=='receivable':point['receivable_cash_cents']=1
    elif tamper=='duplicate_event':report['ledger'][-1]['event_id']=report['ledger'][-2]['event_id']
    elif tamper=='missing_flow':flows['flows'].pop()
    elif tamper=='wrong_flow_amount':flows['flows'][0]['amount_cny']='1.00'
    elif tamper=='skip_flow_checkpoint':report['valuation_checkpoints']=[p for p in report['valuation_checkpoints'] if p['checkpoint_type']!='FLOW_POST']
    elif tamper=='duplicate_session_end':report['valuation_checkpoints'].append(copy.deepcopy(point))
    else:report['valuation_checkpoints'][1:3]=list(reversed(report['valuation_checkpoints'][1:3]))
    with pytest.raises(HTTPException) as error:evaluate_portfolio(report,flow_version=flows)
    assert error.value.detail['code']=='EVALUATION_LEDGER_INVALID'


def test_legacy_without_checkpoints_remains_unavailable_not_silently_requalified():
    result=evaluate_portfolio({'metrics':{'total_return':'1'}})
    assert result['status']=='UNAVAILABLE' and not result['strict_drawdown_eligible']
    assert result['total_return'] is None
