"""Independent cents/share goldens; no market or complete-position profit claim."""
import copy
from decimal import Decimal, localcontext

import pytest
from fastapi import HTTPException
from apps.api.portfolio_evaluation import evaluate_portfolio


def three_sessions(*,external_flow=0,empty=False,stale=False,unknown=False,initial=1_000_000):
    """Hand ledger: 2 orders / 3 fills, only 40 of 100 shares sold, fees 3 CNY."""
    symbol='SH.600000';cash=initial;quantity=0
    events=[{'event_id':'initial','event_type':'INITIAL_CASH','cash_delta_cents':initial,'quantity_delta':0}]
    points=[];fills=[];flow_items=[];nav=[]
    orders=[] if empty else [
        {'order_id':'buy','symbol':symbol,'side':'BUY','quantity':100,'filled_quantity':100,'remaining_quantity':0,'status':'FILLED','fee_cny':'2.00','blocks':[]},
        {'order_id':'sell','symbol':symbol,'side':'SELL','quantity':100,'filled_quantity':40,'remaining_quantity':60,'status':'PARTIALLY_FILLED','fee_cny':'1.00','blocks':[{'date':'2024-01-04','reason_code':'SYNTHETIC_VOLUME_LIMIT'}]}]
    def point(kind,day,mark,flow=None):
        value={'checkpoint_type':kind,'date':day,'as_of':day+'T16:00:00+08:00','ledger_event_count':len(events),
               'cash_cents':cash,'positions':[{'symbol':symbol,'quantity':quantity,'mark_cents':mark}] if not empty else [],
               'receivable_cash_cents':0,'receivable_shares':{},'nav_cents':cash+quantity*mark,
               'valuation_status':'STALE' if stale and day=='2024-01-04' else 'CURRENT',
               'flow_id':flow[0] if flow else None,'external_flow_cents':flow[1] if flow else 0}
        points.append(value)
        if kind=='SESSION_END':nav.append({'date':day,'nav_cny':str(Decimal(value['nav_cents'])/100),'valuation_status':value['valuation_status']})
    def fill(day,order,qty,price):
        nonlocal cash,quantity
        side=order['side'];sign=1 if side=='BUY' else -1;fee=100;notional=qty*price;eid='event-'+str(len(fills));cash+=-sign*notional-fee;quantity+=sign*qty
        events.append({'event_id':eid,'event_type':'SIMULATED_FILL','date':day,'symbol':symbol,'order_id':order['order_id'],
                       'quantity_delta':sign*qty,'cash_delta_cents':-sign*notional-fee,'fee_components_cents':{'commission':fee,'tax':0}})
        fills.append({'fill_id':'fill-'+str(len(fills)),'ledger_event_id':eid,'order_id':order['order_id'],'date':day,'symbol':symbol,
                      'side':side,'quantity':qty,'price_cny':str(Decimal(price)/100),'notional_cny':str(Decimal(notional)/100),'fee_cny':'1.00','fee_components':{'commission':'1.00','tax':'0.00'}})
    point('INITIAL','2024-01-01',1000)
    for day,mark in [('2024-01-02',1000),('2024-01-03',1200),('2024-01-04',1200)]:
        if not empty:
            if day=='2024-01-02':fill(day,orders[0],60,1000);fill(day,orders[0],40,1000)
            if day=='2024-01-03':fill(day,orders[1],40,1200)
        point('SESSION_PRE_FLOW',day,mark)
        if external_flow and day=='2024-01-02':
            cash+=external_flow;fid='fixed-flow'
            events.append({'event_id':fid,'event_type':'EXTERNAL_FLOW','flow_id':fid,'cash_delta_cents':external_flow,'quantity_delta':0,'external_flow_cents':external_flow})
            flow_items.append({'flow_id':fid,'business_time':day+'T16:00:00+08:00','amount_cny':str(Decimal(external_flow)/100)})
            point('FLOW_POST',day,mark,(fid,external_flow))
        point('SESSION_END',day,mark)
    report={'action_coverage':'COMPLETE','ledger':events,'valuation_checkpoints':points,'fills':fills,'orders':orders,'nav':nav,
            'metrics':{'total_return':'999','total_fees_cny':'0'},'total_resource_cost_status':'UNKNOWN'}
    rows=[{'symbol':symbol,'date':day,'volume':10000} for day in ('2024-01-02','2024-01-03','2024-01-04')]
    flows={'completeness':'UNKNOWN' if unknown else 'COMPLETE','valuation_policy':'EXACT_SESSION_CLOSE','flows':flow_items}
    return report,rows,{'max_participation':'0.1'},flows


def calculate(fixture):
    from apps.api.portfolio_transaction_metrics import transaction_metrics
    report,rows,policy,flows=fixture
    return transaction_metrics(report,rows,policy,flows,engine_sha256='a'*64,input_hashes={'dataset':'b'*64})


def test_three_day_hand_goldens_distinguish_orders_fills_and_open_positions():
    f=three_sessions();r=calculate(f);m=r['metrics'];evaluation=evaluate_portfolio(f[0],flow_version=f[3])
    assert r['status']=='AVAILABLE' and r['research_decision']=='INCONCLUSIVE'
    assert (m['order_count'],m['executed_order_count'],m['fill_count'])==(2,2,3)
    assert m['round_trip_count'] is None and m['win_rate'] is None
    assert Decimal(m['fees_cny'])==3 and Decimal(m['traded_notional_cny'])==1480
    assert Decimal(m['fill_ratio'])==Decimal('0.7') # 140 filled / 200 requested, not 100% orders with fills.
    assert evaluation['final_nav_cny']=='10197.00' and evaluation['cashflow_adjusted_pnl_cny']=='197.00'
    assert Decimal(m['cost_to_initial_nav'])==Decimal('0.0003')
    with localcontext() as c:
        c.prec=40
        assert abs(Decimal(m['cost_to_traded_notional'])-Decimal(3)/1480)<Decimal('1e-25')
        assert abs(Decimal(m['turnover'])-(Decimal('0.1')+Decimal(480)/9998))<Decimal('1e-25')
        assert abs(Decimal(m['concentration_max'])-Decimal(1000)/9998)<Decimal('1e-25')
        expected=(Decimal(8998)/9998+2*Decimal(9477)/10197)/3
        assert abs(Decimal(m['cash_share_mean'])-expected)<Decimal('1e-25')
    assert f[0]['total_resource_cost_status']=='UNKNOWN' and f[0]['metrics']['total_return']=='999'


@pytest.mark.parametrize('flow',[500000,-500000])
def test_pure_deposit_or_withdrawal_never_creates_return_or_turnover(flow):
    f=three_sessions(empty=True,external_flow=flow);r=calculate(f);m=r['metrics'];e=evaluate_portfolio(f[0],flow_version=f[3])
    assert Decimal(e['total_return'])==0 and Decimal(e['max_drawdown'])==0
    assert Decimal(m['turnover'])==0 and Decimal(m['traded_notional_cny'])==0 and Decimal(m['fees_cny'])==0
    assert m['order_count']==m['fill_count']==m['executed_order_count']==0
    assert m['fill_ratio'] is None and m['cost_to_traded_notional'] is None
    assert m['round_trip_count'] is None and m['win_rate'] is None


def test_flow_changes_next_session_turnover_denominator_not_trade_amount():
    r=calculate(three_sessions(external_flow=500000))
    with localcontext() as c:
        c.prec=40
        assert abs(Decimal(r['metrics']['turnover'])-(Decimal('.1')+Decimal(480)/14998))<Decimal('1e-25')
    assert Decimal(r['metrics']['traded_notional_cny'])==1480


@pytest.mark.parametrize('kind',['stale','unknown'])
def test_approximate_source_cannot_become_exact_from_complete_trade_counts(kind):
    f=three_sessions(**{kind:True});r=calculate(f)
    assert r['status']=='APPROXIMATE'
    assert evaluate_portfolio(f[0],flow_version=f[3])['strict_drawdown_eligible'] is False


def test_zero_nav_denominators_are_unknown_not_skipped_or_zero():
    r=calculate(three_sessions(empty=True,initial=0));m=r['metrics']
    for key in ('turnover','cost_to_initial_nav','fill_ratio','cost_to_traded_notional','concentration_max','cash_share_mean'):
        assert m[key] is None,key
    assert r['unavailable_reasons']


def test_legacy_report_not_upgraded_and_input_not_mutated():
    f=three_sessions();f[0].pop('valuation_checkpoints');f[0]['action_coverage']='LEGACY_UNVERIFIED_ACTION_COVERAGE'
    before=copy.deepcopy(f);r=calculate(f)
    assert r['status']=='UNAVAILABLE' and r['metrics']['fill_count'] is None and r['unavailable_reasons']
    assert f==before


def test_all_blocked_orders_are_counted_without_fake_fills():
    f=three_sessions(empty=True)
    f[0]['orders']=[{'order_id':'blocked','symbol':'SH.600000','side':'BUY','quantity':100,'filled_quantity':0,'remaining_quantity':100,'status':'BLOCKED','fee_cny':'0.00','blocks':[{'date':'2024-01-02','reason_code':'SUSPENDED'}]}]
    r=calculate(f);m=r['metrics']
    assert m['order_count']==1 and m['executed_order_count']==m['fill_count']==0
    assert Decimal(m['fill_ratio'])==0 and m['cost_to_traded_notional'] is None
    assert r['unexecuted_orders'][0]['order_id']=='blocked'


@pytest.mark.parametrize('tamper',['duplicate_order','orphan_fill','order_side','order_symbol','quantity_conservation',
                                  'false_order_filled','negative_remaining','bool_quantity','duplicate_fill','missing_fill','fee','notional'])
def test_orders_fills_and_ledger_must_all_reconcile(tamper):
    f=three_sessions();r=f[0]
    if tamper=='duplicate_order':r['orders'].append(copy.deepcopy(r['orders'][0]))
    elif tamper=='orphan_fill':r['fills'][0]['order_id']='missing'
    elif tamper=='order_side':r['orders'][0]['side']='SELL'
    elif tamper=='order_symbol':r['orders'][0]['symbol']='SH.600036'
    elif tamper=='quantity_conservation':r['orders'][1]['remaining_quantity']=59
    elif tamper=='false_order_filled':r['orders'][1].update(filled_quantity=39,remaining_quantity=61)
    elif tamper=='negative_remaining':r['orders'][1].update(remaining_quantity=-1,filled_quantity=101)
    elif tamper=='bool_quantity':r['orders'][0]['quantity']=True
    elif tamper=='duplicate_fill':r['fills'].append(copy.deepcopy(r['fills'][0]))
    elif tamper=='missing_fill':r['fills'].pop()
    elif tamper=='fee':r['fills'][0]['fee_cny']='0'
    else:r['fills'][0]['notional_cny']='0'
    with pytest.raises(HTTPException):calculate(f)


def test_partial_then_cancelled_order_keeps_requested_share_denominator():
    f=three_sessions();f[0]['orders'][1].update(status='CANCELLED',remaining_quantity=0,cancelled_quantity=60)
    r=calculate(f)
    assert Decimal(r['metrics']['fill_ratio'])==Decimal('.7') and r['metrics']['order_count']==2
    assert f[0]['orders'][1]['cancelled_quantity']==60


def test_worker_cannot_publish_fabricated_transaction_metrics(client,app):
    from tests.test_portfolio_actions_api import versioned_target
    from tests.test_portfolio_research import claim_run,post,ok
    from apps.api.portfolio_research import execute_portfolio
    response,_,dates,*_=versioned_target(client,app);assert response.status_code==201,response.text
    target=response.json();job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    from apps.api.core import digest
    report=result['report'];source=report['transaction_metrics']['source']
    assert source['report_facts_sha256']==digest({key:report.get(key) for key in ('ledger','orders','fills','nav','valuation_checkpoints','action_coverage')})
    assert source['engine_sha256']==result['engine_sha256'] and source['input_hashes']==result['input_hashes']
    original=copy.deepcopy(result);result['report']['transaction_metrics']['metrics']['fill_count']=999
    rejected=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert rejected.status_code==409 and 'PORTFOLIO_RESULT_MISMATCH' in rejected.text
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409
    done=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':original},app,'research_worker')
    assert done['status']=='SUCCEEDED'
    stored=client.get('/api/v1/portfolios/targets/'+target['id']+'/report').json()
    assert stored['content']==original


def test_same_total_fee_cannot_launder_changed_component_allocation():
    f=three_sessions()
    f[0]['fills'][0]['fee_components']={'commission':'0.00','tax':'1.00'}
    assert sum(Decimal(v) for v in f[0]['fills'][0]['fee_components'].values())==Decimal(f[0]['fills'][0]['fee_cny'])
    with pytest.raises(HTTPException):calculate(f)
