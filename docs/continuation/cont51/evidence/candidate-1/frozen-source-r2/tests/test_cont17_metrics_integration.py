"""Metrics are predeclared, replayed, and sealed with real walk-forward reports."""
import copy
from decimal import Decimal
import pytest
from apps.api.core import digest
from apps.api.walkforward_research import execute_development,execute_final
from test_walkforward_portfolio_research import prepare_portfolio_plan
from test_walkforward_research import development,claim,complete
from test_portfolio_research import ok,post

SPEC={'frequency':'DAILY_SESSION','periods_per_year':240,'annualization_method':'GEOMETRIC_PERIOD_COUNT','volatility_scaling':'SQRT_PERIODS','minimum_observations':20}

def test_declared_metrics_published_and_final_sample_threshold(client,app):
    plan,body,*_=prepare_portfolio_plan(client,app,change=lambda b:b.update(metrics=SPEC))
    assert plan['content']['config']['metrics']==SPEC
    assert 'research_metrics.py' in plan['content']['code_identity']
    envelope,result=development(client,app,plan)
    metrics=result['portfolio']['comparison']['metrics_by_arm']
    candidate=metrics['candidate'];cash=metrics['cash']
    assert candidate['config']==SPEC and candidate['metrics']['annualized_return']['status']=='AVAILABLE_DIAGNOSTIC'
    assert candidate['benchmark_kind']=='TRADABLE_SAME_UNIVERSE_EQUAL_WEIGHT_AFTER_COST'
    assert candidate['market_index_information_ratio'] is None
    assert Decimal(cash['metrics']['annualized_return']['value'])==0
    assert metrics['equal_weight']['metrics']['information_ratio']['reason']=='ZERO_DENOMINATOR'
    response=post(client,'/walk-forward-plans/'+plan['id']+'/development-runs',{'metrics':{**SPEC,'periods_per_year':366}})
    assert response.status_code==422
    selection=ok(client,'/walk-forward-plans/'+plan['id']+'/selections',{'expected_development_report_sha256':envelope['content_sha256'],'reason':'Fixed protocol before final'})
    job=claim(client,app,plan,'FINAL',selection);final=execute_final(job['payload'],app.state.var_dir)
    response=complete(client,app,job,final);assert response.status_code==200,response.text
    assert response.json()['result']['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED'
    final_metrics=final['portfolio']['comparison']['metrics_by_arm']['candidate']
    assert final_metrics['config']==SPEC
    assert final_metrics['metrics']['annualized_return']['reason']=='INSUFFICIENT_SAMPLE'
    bundle=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/bundle').json()
    assert bundle['final_report']['content']['portfolio']['comparison']['metrics_by_arm']['candidate']==final_metrics

@pytest.mark.parametrize('field',['value','config'])
def test_self_consistent_forged_metric_or_protocol_rejected(client,app,field):
    plan,*_=prepare_portfolio_plan(client,app,change=lambda b:b.update(metrics=SPEC))
    job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    envelope_keys={'plan_id','run_id','phase','manifest_hash','data_hash','evaluator_version','generated_at','access_reservation','method_timing','budget','research_decision','blind_test','fresh_unbiased_evidence','warnings','economic_or_model_sha256','mode','trading_authorized'}
    assert digest({k:v for k,v in result.items() if k not in envelope_keys})==result['economic_or_model_sha256']
    candidate=result['portfolio']['comparison']['metrics_by_arm']['candidate']
    if field=='value':candidate['metrics']['annualized_return']['value']='99'
    else:candidate['config']['periods_per_year']=366
    calculated={k:copy.deepcopy(v) for k,v in result.items() if k not in envelope_keys}
    result['economic_or_model_sha256']=digest(calculated)
    response=complete(client,app,job,result)
    assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text
    assert client.get('/api/v1/walk-forward-plans/'+plan['id']+'/predictions').status_code==409

def test_old_request_remains_unregistered_without_silent_annualization(client,app):
    plan,*_=prepare_portfolio_plan(client,app)
    _,result=development(client,app,plan)
    assert result['portfolio']['comparison']['metrics_by_arm']['candidate']['metrics']['annualized_return']['reason']=='NOT_REGISTERED'

def test_metrics_rejected_without_predeclared_portfolio(client,app):
    _,body,*_=prepare_portfolio_plan(client,app,register=False)
    body.update(portfolio=None,metrics=SPEC)
    assert post(client,'/walk-forward-plans',body).status_code==422
