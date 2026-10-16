"""Registered statistics remain attached to frozen comparison and reproduction."""
from copy import deepcopy
from decimal import Decimal
from apps.api.comparison_evaluation import registered_metrics
from apps.api.comparison_research import reproduction_checks,execute_comparison,code_identity
from test_comparison_research import prepare_comparison,claim,complete
from test_portfolio_research import ok

SPEC={'frequency':'DAILY_SESSION','periods_per_year':250,'annualization_method':'GEOMETRIC_PERIOD_COUNT','volatility_scaling':'SQRT_PERIODS','minimum_observations':2}


def arm(name,returns):
    return {'arm_id':name,'status':'COMPLETED','metrics':{'evaluation':{'status':'EXACT','strict_drawdown_eligible':True,'unit_nav_points':[{'date':f'2024-01-0{i+1}','daily_return':value} for i,value in enumerate(returns)]}}}


def test_registered_stats_hand_calculation_and_zero_denominator():
    result=registered_metrics([arm('candidate_none',['0.01','0.03','0.02']),arm('universe_equal_weight_none',['0','0','0'])],SPEC)
    metrics=result['candidate_none']['metrics']
    assert Decimal(metrics['sample_volatility']['value'])==Decimal('0.01')
    assert Decimal(metrics['active_return_mean']['value'])==Decimal('0.02')
    assert Decimal(metrics['excess_return_difference']['value'])==Decimal('0.061106')
    assert result['universe_equal_weight_none']['metrics']['information_ratio']['reason']=='ZERO_DENOMINATOR'
    assert result['candidate_none']['source']['metrics_spec_sha256']


def test_unknown_registration_failed_control_and_failed_arm_are_retained():
    arms=[arm('candidate_none',['0.01','0.03']),{'arm_id':'universe_equal_weight_none','status':'FAILED'}]
    result=registered_metrics(arms,None)
    assert result['candidate_none']['metrics']['sample_volatility']['reason']=='NOT_REGISTERED'
    assert all(v['reason']=='ARM_FAILED' for v in result['universe_equal_weight_none']['metrics'].values())
    result=registered_metrics(arms,SPEC)
    assert result['candidate_none']['metrics']['sample_volatility']['status']=='AVAILABLE_DIAGNOSTIC'
    assert result['candidate_none']['metrics']['information_ratio']['reason']=='BENCHMARK_MISSING'


def test_reproduction_missing_is_not_a_match():
    value={'arms':[{'arm_id':'failed','status':'FAILED','report':None}],'comparison':{}}
    assert all(v['status']=='UNKNOWN' for v in reproduction_checks(value,value)['failed'].values())


def test_protocol_publisher_bundle_and_reproduction(client,app):
    _,body,_=prepare_comparison(client,app)
    body['metrics']=SPEC
    manifest=ok(client,'/portfolio-comparisons',body)
    assert manifest['content']['common_conditions']['metrics_spec']==SPEC
    assert 'research_metrics.py' in code_identity()
    job=claim(client,app,manifest);result=execute_comparison(job['payload'],app.state.var_dir)
    assert len(result['comparison']['metrics_by_arm'])==5
    assert all(v['config']==SPEC for v in result['comparison']['metrics_by_arm'].values())
    forged=deepcopy(result)
    forged['comparison']['metrics_by_arm']['candidate_none']['metrics']['annualized_return']['value']='42'
    assert complete(client,app,job,forged).status_code==409
    assert complete(client,app,job,result).status_code==200
    replay=claim(client,app,manifest,'reproduce');repeated=execute_comparison(replay['payload'],app.state.var_dir)
    assert repeated['reproducibility']['status']=='EXACT_SAME_ENVIRONMENT'
    assert all(check['status']=='MATCH' for checks in repeated['reproducibility']['checks'].values() for check in checks.values())
    assert complete(client,app,replay,repeated).status_code==200
    bundle=client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/bundle').json()
    assert bundle['report']['content']==repeated
    assert bundle['research_chain']['self_contained'] is False
    assert len(bundle['research_chain']['items'])==10
    assert bundle['research_chain']['method_timing']['blind_test'] is False


def test_failed_control_residual_evaluation_is_not_authoritative():
    baseline=arm('universe_equal_weight_none',['0','0'])
    baseline['status']='FAILED'
    result=registered_metrics([arm('candidate_none',['0.01','0.03']),baseline],SPEC)
    assert result['candidate_none']['metrics']['information_ratio']['reason']=='BENCHMARK_MISSING'
    assert result['candidate_none']['source']['benchmark_points_sha256'] is None
    assert result['universe_equal_weight_none']['source']['evaluation_sha256'] is None
    assert all(v['reason']=='ARM_FAILED' for v in result['universe_equal_weight_none']['metrics'].values())
