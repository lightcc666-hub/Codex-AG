"""Independent matched-arm arithmetic and causal exit/uncertainty probes."""
import copy
import time
from decimal import Decimal
import pytest
from fastapi import HTTPException
from tests.test_portfolio_exits import golden, policies, run
from apps.api.portfolio_engine import build_target
from apps.api.comparison_engine import compare_targets, ARM_IDS
from apps.api.comparison_evaluation import paired_interval,evaluate_comparison

UNCERTAINTY={'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':100,'seed':7,'confidence':'0.95','minimum_sessions':20}


def comparison():
    args,actions,flows=golden()
    target=build_target(*args,action_version=actions,flow_version=flows)
    arms=compare_targets(target,args[0],args[3],args[4],args[5],'2025-01-08',policies(),action_version=actions,flow_version=flows)
    return args,actions,flows,target,arms


def test_preregistered_four_day_results_and_cashflow_neutral_exit_timing():
    args,actions,flows,target,arms=comparison()
    assert tuple(a['arm_id'] for a in arms)==ARM_IDS
    assert [a['report']['metrics']['final_nav_cny'] for a in arms]==['13500.00','13991.00','13491.25','13500.00','15005.00']
    assert arms[1]['report']['exit_state']['first_trigger_time']=='2025-01-06T16:00:00+08:00'
    assert arms[1]['report']['fills'][-1]['date']=='2025-01-07'
    assert arms[2]['report']['exit_state']['first_trigger_time']=='2025-01-07T16:00:00+08:00'
    assert arms[2]['report']['fills'][-1]['price_cny']=='7.50'
    evaluated,result=evaluate_comparison(arms,args[3],flows,UNCERTAINTY)
    assert result['decision']=='INCONCLUSIVE' and not result['selection_performed']
    expected=[Decimal(10000)/10005*Decimal(9)/10-1,Decimal(10000)/10005*Decimal(13991)/15000-1,Decimal(10000)/10005*Decimal('13491.25')/15000-1]
    for arm,value in zip(evaluated,expected):assert abs(Decimal(arm['metrics']['total_return'])-value)<Decimal('1e-25')
    assert all(i['status']=='INSUFFICIENT_SAMPLE' for i in result['uncertainty'])


def test_blocked_exit_cannot_erase_losses_or_charge_unfilled_fee():
    args,actions,flows=golden();args[3][-1]['limit_down_price']=args[3][-1]['close']
    report=run(args,actions,flows,policies()[1])
    assert report['metrics']['final_nav_cny']=='13500.00'
    assert report['metrics']['total_fees_cny']=='5.00'
    assert report['exit_state']['status']=='PENDING'
    assert report['nav'][-1]['positions'][0]['total_qty']==1000
    assert not any(f['side']=='SELL' for f in report['fills'])


def test_partial_entry_is_cancelled_when_terminal_exit_intent_is_registered():
    args,actions,flows=golden();actions['actions']=[];flows['flows']=[]
    for row in args[3]:row['volume']=300
    report=run(args,actions,flows,{**policies()[0],'max_holding_sessions':1})
    assert [(f['side'],f['quantity']) for f in report['fills']]==[('BUY',300),('SELL',300)]
    assert report['orders'][0]['cancelled_quantity']==700
    assert report['fills'][1]['date']>report['fills'][0]['date']


def test_expired_budget_retains_all_five_failed_arms_and_no_synthetic_winner():
    args,actions,flows,target,_=comparison()
    arms=compare_targets(target,args[0],args[3],args[4],args[5],'2025-01-08',policies(),action_version=actions,flow_version=flows,deadline=time.monotonic()-1)
    assert tuple(a['arm_id'] for a in arms)==ARM_IDS and all(a['status']=='FAILED' for a in arms)
    _,result=evaluate_comparison(arms,args[3],flows,UNCERTAINTY)
    assert len(result['rows'])==5 and result['decision']=='INCONCLUSIVE'
    assert all(r['status']=='UNAVAILABLE' for r in result['rows'])


def test_paired_blocks_on_identical_nonconstant_series_have_zero_interval():
    values=[.02,-.01,0,.03,-.02]*5
    first=paired_interval(values,values,UNCERTAINTY)
    assert first==paired_interval(values,values,UNCERTAINTY)
    assert first['status']=='DIAGNOSTIC_ONLY'
    assert Decimal(first['interval']['lower'])==Decimal(first['interval']['upper'])==0
    assert first['decision']=='INCONCLUSIVE'


def test_resampled_compounding_overflow_cannot_be_published_as_nan_interval():
    result=paired_interval([1e200]*20,[0.0]*20,UNCERTAINTY)
    assert result['status'] in ('UNAVAILABLE','INSUFFICIENT_SAMPLE')
    assert not result.get('interval')


def test_daily_low_or_high_does_not_create_same_day_favorable_exit():
    args,actions,flows=golden()
    row=next(r for r in args[3] if r['date']=='2025-01-07')
    row.update(high='100',low='0.01')
    result=run(args,actions,flows,policies()[1])
    sells=[f for f in result['fills'] if f['side']=='SELL']
    assert [(f['date'],f['price_cny']) for f in sells]==[('2025-01-08','7.50')]
    assert result['exit_state']['first_trigger_time']=='2025-01-07T16:00:00+08:00'


def test_market_total_return_reference_is_not_repaid_dividends_and_missing_axis_is_unknown():
    from apps.api.comparison_evaluation import evaluate_benchmark
    args,actions,flows,target,arms=comparison();report=arms[0]['report']
    points=[p for p in report['valuation_checkpoints'] if p['checkpoint_type'] in ('INITIAL','SESSION_END')]
    benchmark={'id':'synthetic-tr','version':1,'synthetic':True,'series_type':'TOTAL_RETURN_INDEX','distribution_policy':'ALREADY_INCLUDED_NO_ADDITIONAL_DISTRIBUTION','return_basis':'GROSS','currency':'CNY','source':'independent synthetic','source_version':'1','license':'synthetic fixture','levels':[{'date':p['date'],'level':str(v),'available_at':p['as_of']} for p,v in zip(points,[100,100,110,99,108.9])]}
    evaluated=evaluate_benchmark(benchmark,report)
    assert Decimal(evaluated['total_return'])==Decimal('.089')
    assert Decimal(evaluated['max_drawdown'])==Decimal('.1')
    assert evaluated['distribution_added_again'] is False
    missing=copy.deepcopy(benchmark);missing['levels'].pop()
    bad=evaluate_benchmark(missing,report)
    assert bad['status']=='INCOMPLETE_COVERAGE' and bad['total_return'] is None
    late=copy.deepcopy(benchmark);late['levels'][-1]['available_at']='2030-01-01T00:00:00+08:00'
    assert evaluate_benchmark(late,report)['total_return'] is None
    from pydantic import ValidationError
    with pytest.raises(ValidationError):evaluate_benchmark({**benchmark,'series_type':'PRICE_INDEX'},report)


def test_candidate_cannot_shrink_common_prediction_pool_before_control_comparison():
    from apps.api.core import digest
    args,actions,flows,target,_=comparison()
    args[0]['rows']=[]
    altered=copy.deepcopy(target);altered['input_hashes']['prediction']=digest(args[0])
    with pytest.raises(HTTPException) as error:
        compare_targets(altered,args[0],args[3],args[4],args[5],'2025-01-08',policies(),action_version=actions,flow_version=flows)
    assert error.value.detail['code']=='COMPARISON_UNIVERSE_MISMATCH'


@pytest.mark.parametrize('tamper',['nav_value','duplicate_fill_event'])
def test_metric_evaluator_rejects_unreconciled_display_nav_or_duplicate_fill_event(tamper):
    from apps.api.comparison_evaluation import arm_metrics
    args,actions,flows,target,arms=comparison()
    report=copy.deepcopy(arms[1]['report'])
    if tamper=='nav_value':
        report['nav'][1]['nav_cny']='1500000.00'
    else:
        report['fills'][1]=copy.deepcopy(report['fills'][0])
        report['fills'][1]['fill_id']='different-id-same-event'
    with pytest.raises(HTTPException):
        arm_metrics(report,args[3],target['policy'],flows)


def test_unexpected_single_arm_failure_is_retained_without_secret_or_survivor_selection(monkeypatch):
    import apps.api.comparison_engine as engine
    args,actions,flows,target,_=comparison()
    original=engine.simulate_target
    def injected(*a,**kw):
        if kw['exit_policy']['kind']=='MAX_HOLDING_SESSIONS':
            raise RuntimeError('/private/credential token=secret-not-for-client')
        return original(*a,**kw)
    monkeypatch.setattr(engine,'simulate_target',injected)
    arms=engine.compare_targets(target,args[0],args[3],args[4],args[5],'2025-01-08',policies(),action_version=actions,flow_version=flows)
    evaluated,result=evaluate_comparison(arms,args[3],flows,UNCERTAINTY)
    assert len(evaluated)==5 and sum(a['status']=='FAILED' for a in evaluated)==1
    assert evaluated[1]['error']['code']=='COMPARISON_ARM_INTERNAL_FAILURE'
    assert 'secret-not-for-client' not in str(evaluated)
    assert result['uncertainty'][1]['status']=='UNAVAILABLE'
    assert not result['selection_performed'] and result['decision']=='INCONCLUSIVE'


def test_cancelled_attempt_cannot_be_hidden_by_new_primary_request(client,app):
    from tests.test_comparison_research import prepare_comparison
    from tests.test_portfolio_research import ok
    manifest,body,_=prepare_comparison(client,app)
    path='/portfolio-comparisons/'+manifest['id']
    first=ok(client,path+'/runs',{})
    cancelled=ok(client,'/jobs/'+first['id']+'/cancel',{})
    assert cancelled['status']=='CANCELLED'
    again=ok(client,path+'/runs',{})
    assert again['id']==first['id'] and again['status']=='CANCELLED'
    detail=client.get('/api/v1'+path).json()
    assert len(detail['attempts'])==1 and detail['attempts'][0]['status']=='CANCELLED'
    body['name']='Explicit new attempt manifest'
    fresh=ok(client,'/portfolio-comparisons',body)
    detail=client.get('/api/v1/portfolio-comparisons/'+fresh['id']).json()
    assert manifest['id'] in detail['scope_attempts']['overlapping_registered_comparisons']
    assert detail['scope_attempts']['registered_attempts_in_overlapping_windows']==1


def test_published_history_survives_withdrawal_but_reproduction_is_blocked(client,app):
    from tests.test_comparison_research import prepare_comparison,claim,complete
    from tests.test_portfolio_research import ok,post
    from apps.api.comparison_research import execute_comparison
    manifest,body,data=prepare_comparison(client,app)
    job=claim(client,app,manifest)
    result=execute_comparison(job['payload'],app.state.var_dir)
    done=complete(client,app,job,result)
    assert done.status_code==200,done.text
    path='/api/v1/portfolio-comparisons/'+manifest['id']
    before=client.get(path+'/report').json()
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'Independent after-publication reassessment'})
    after=client.get(path+'/report').json()
    assert after['content_sha256']==before['content_sha256'] and after['content']==before['content']
    assert after['reassessment']['current_eligibility']=='BLOCKED'
    assert post(client,'/portfolio-comparisons/'+manifest['id']+'/reproduce',{}).status_code==409
    assert len(client.get(path).json()['attempts'])==1
