"""Author transaction diagnostics: actual engine goldens plus independent flow fixtures."""
from copy import deepcopy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.portfolio_transaction_metrics import transaction_metrics
from apps.api.portfolio_evaluation import evaluate_portfolio
from tests.test_portfolio_exits import golden,run
from tests.test_portfolio_evaluation import five_days


def metrics(report,rows,policy,flows):
    return transaction_metrics(report,rows,policy,flows,engine_sha256='a'*64,input_hashes={'dataset':'b'*64})


def fixture():
    args,actions,flows=golden()
    return run(args,actions,flows,None),args[3],args[1],flows


def test_actual_buy_dividend_deposit_diagnostics_do_not_change_twr():
    report,rows,policy,flows=fixture();before=deepcopy(report)
    evaluated=evaluate_portfolio(report,flow_version=flows)
    result=metrics(report,rows,policy,flows);m=result['metrics']
    assert result['status']=='AVAILABLE' and m['fees_cny']=='5.00' and m['traded_notional_cny']=='10000.00'
    assert m['order_count']==m['executed_order_count']==m['fill_count']==1
    assert Decimal(m['turnover'])==Decimal(10000)/Decimal(10005)
    assert Decimal(m['cost_to_traded_notional'])==Decimal('0.0005')
    assert Decimal(m['fill_ratio'])==1 and Decimal(m['concentration_max'])==1
    assert m['win_rate'] is None and m['round_trip_count'] is None
    assert result['daily'][2]['denominator_prior_session_nav_cny']=='15000.00'
    assert result['source']['input_hashes']=={'dataset':'b'*64}
    assert report==before and evaluate_portfolio(report,flow_version=flows)==evaluated


def empty_fixture(stale=False,unknown=False):
    report,flows=five_days(stale=stale,unknown=unknown)
    report['orders']=[];report['fills']=[]
    report['nav']=[{'date':p['date'],'nav_cny':str(Decimal(p['nav_cents'])/100),'valuation_status':p['valuation_status']} for p in report['valuation_checkpoints'] if p['checkpoint_type']=='SESSION_END']
    return report,[],{'max_participation':'0.01'},flows


def test_no_orders_no_fills_preserves_unknown_denominators_and_exact_zero_cost():
    result=metrics(*empty_fixture());m=result['metrics']
    assert m['order_count']==m['executed_order_count']==m['fill_count']==0
    assert m['fees_cny']=='0.00' and Decimal(m['turnover'])==0
    assert m['fill_ratio'] is None and m['cost_to_traded_notional'] is None
    assert result['unavailable_reasons']['fill_ratio']=='NO_REGISTERED_ORDER_SHARES'
    assert result['unavailable_reasons']['cost_to_traded_notional']=='NO_TRADED_NOTIONAL'


@pytest.mark.parametrize('stale,unknown',[(True,False),(False,True)])
def test_approximate_valuation_or_flow_never_becomes_exact(stale,unknown):
    result=metrics(*empty_fixture(stale,unknown))
    assert result['status']=='APPROXIMATE' and not result['coverage']['strict_valuation_eligible']


def test_cancelled_order_is_counted_but_not_a_fill_or_round_trip():
    report,rows,policy,flows=empty_fixture()
    report['orders']=[{'order_id':'cancelled','symbol':'SH.600000','side':'BUY','quantity':100,'filled_quantity':0,'remaining_quantity':0,'cancelled_quantity':100,'fee_cny':'0.00','status':'CANCELLED_REBALANCE'}]
    result=metrics(report,rows,policy,flows)
    assert result['metrics']['order_count']==1 and result['metrics']['executed_order_count']==0
    assert Decimal(result['metrics']['fill_ratio'])==0 and result['metrics']['round_trip_count'] is None
    report['orders'][0].pop('cancelled_quantity')
    with pytest.raises(HTTPException):metrics(report,rows,policy,flows)


@pytest.mark.parametrize('bad',['duplicate_order','bool_quantity','wrong_side','wrong_symbol','false_fee','wrong_filled','orphan_fill','duplicate_fill'])
def test_malformed_orders_or_fills_cannot_forge_rates(bad):
    report,rows,policy,flows=fixture()
    if bad=='duplicate_order':report['orders'].append(deepcopy(report['orders'][0]))
    elif bad=='bool_quantity':report['orders'][0]['quantity']=True
    elif bad=='wrong_side':report['fills'][0]['side']='SELL'
    elif bad=='wrong_symbol':report['fills'][0]['symbol']='SZ.000001'
    elif bad=='false_fee':report['orders'][0]['fee_cny']='0.00'
    elif bad=='wrong_filled':report['orders'][0].update(filled_quantity=0,remaining_quantity=report['orders'][0]['quantity'])
    elif bad=='orphan_fill':report['fills'][0]['order_id']='absent'
    else:report['fills'].append(deepcopy(report['fills'][0]))
    with pytest.raises(HTTPException) as error:metrics(report,rows,policy,flows)
    assert error.value.detail['code']=='PORTFOLIO_TRANSACTION_INTEGRITY'


def test_legacy_without_verified_flow_coverage_returns_all_unknown():
    result=metrics({'action_coverage':'LEGACY_UNVERIFIED_ACTION_COVERAGE'},[],{},None)
    assert result['status']=='UNAVAILABLE' and all(v is None for v in result['metrics'].values())
    assert set(result['unavailable_reasons'].values())=={'LEGACY_COVERAGE_UNVERIFIED'}


def test_fee_component_rename_with_same_total_is_rejected():
    report,rows,policy,flows=fixture()
    components=report['fills'][0]['fee_components']
    name=next(key for key,value in components.items() if Decimal(value)>0)
    components['invented_fee']=components.pop(name)
    with pytest.raises(HTTPException) as error:metrics(report,rows,policy,flows)
    assert error.value.detail['code']=='PORTFOLIO_TRANSACTION_INTEGRITY'


def test_published_report_digest_binds_final_nav_and_rejects_forged_metrics(client,app):
    from apps.api.core import digest
    from apps.api.portfolio_research import execute_portfolio
    from test_portfolio_actions_api import versioned_target
    from test_portfolio_research import claim_run,post,ok
    response,_,dates,*_=versioned_target(client,app)
    assert response.status_code==201,response.text
    target=response.json();job=claim_run(client,app,target,dates)
    result=execute_portfolio(job['payload'],app.state.var_dir)
    forged=deepcopy(result);forged['report']['transaction_metrics']['metrics']['fill_count']=999
    completion={'worker_id':'portfolio-runner','fence':job['fence'],'result':forged}
    rejected=post(client,'/internal/jobs/'+job['id']+'/complete',completion,app,'research_worker')
    assert rejected.status_code==409 and 'PORTFOLIO_RESULT_MISMATCH' in rejected.text
    completion['result']=result
    assert ok(client,'/internal/jobs/'+job['id']+'/complete',completion,app,'research_worker')['status']=='SUCCEEDED'
    response=client.get('/api/v1/portfolios/targets/'+target['id']+'/report')
    assert response.status_code==200,response.text
    saved=response.json()['content'];report=saved['report'];source=report['transaction_metrics']['source']
    assert saved==result
    assert source['input_hashes']==target['content']['input_hashes']
    assert source['engine_sha256']==target['content']['engine_sha256']
    assert source['report_facts_sha256']==digest({key:report.get(key) for key in ('ledger','orders','fills','nav','valuation_checkpoints','action_coverage')})
    assert all('unit_nav' in point for point in report['nav'])
