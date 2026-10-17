"""Comparison sensitivity contract, ledger golden outcomes and abort facts."""
import copy
from decimal import Decimal
import pytest
from pydantic import ValidationError
from apps.api.comparison_engine import ARM_IDS,compare_targets
from apps.api.comparison_evaluation import BootstrapSpec,evaluate_comparison
from apps.api.comparison_stress import ComparisonExecutionStressSpec,run_comparison_stress,evaluate_comparison_thresholds
from apps.api.research_stress import CASES
from tests.test_comparison_engine import prepared
from tests.test_portfolio_exits import policies
from tests.test_research_stress import stress_spec


def spec():
    return {'schema_version':'comparison-execution-stress-v1','stress':stress_spec(),'thresholds':{
        'scope':'SOFTWARE_RESEARCH_SCREEN','min_observations':2,'max_drawdown':'1','min_after_cost_return':'-1','min_stress_return':'-1',
        'minimum_executed_stress_scenarios':1,'minimum_observable_stress_scenarios':0,'max_unfilled_order_fraction':'1'}}


def inputs():
    args,actions,flows,target=prepared()
    uncertainty=BootstrapSpec(method='PAIRED_CIRCULAR_MOVING_BLOCK',block_length=2,repetitions=50,seed=7,confidence='0.95',minimum_sessions=20)
    return dict(target=target,batch=args[0],rows=args[3],reference=args[4],rules=args[5],end_date='2025-01-08',exit_policies=policies(),action_version=actions,flow_version=flows,uncertainty=uncertainty,spec=spec())


@pytest.fixture(scope='module')
def result():return run_comparison_stress(**inputs())


def test_original_baseline_and_complete_matrix(result):
    kwargs=inputs();plain=compare_targets(*[kwargs[k] for k in ('target','batch','rows','reference','rules','end_date','exit_policies')],action_version=kwargs['action_version'],flow_version=kwargs['flow_version'])
    original,comparison=evaluate_comparison(plain,kwargs['rows'],kwargs['flow_version'],kwargs['uncertainty'])
    assert result['cases'][0]['arms']==original
    assert result['cases'][0]['comparison']==comparison
    assert [c['case'] for c in result['cases']]==list(CASES)
    assert all([a['arm_id'] for a in c['arms']]==list(ARM_IDS) for c in result['cases'])
    assert result['research_decision']=='INCONCLUSIVE' and result['live_permission'] is False
    assert result['cases'][0]['order_execution_evidence_by_arm']['cash']['status']=='NOT_APPLICABLE'


def test_actual_cost_delay_and_na_preserved(result):
    cases={c['case']:c for c in result['cases']}
    base=cases['BASELINE']['arms'][0]['report'];cost=cases['COSTS']['arms'][0]['report'];delay=cases['EXECUTION_DELAY']['arms'][0]['report']
    assert base['metrics']['final_nav_cny']=='13500.00'
    assert Decimal(cost['metrics']['total_fees_cny'])>Decimal(base['metrics']['total_fees_cny'])
    assert delay['fills'][0]['date']>base['fills'][0]['date']
    assert cases['CONCENTRATION']['status']=='NOT_APPLICABLE'
    assert all(a['status']=='NOT_APPLICABLE' for a in cases['CONCENTRATION']['arms'])
    assert result['threshold_screen']['overall']=='INCONCLUSIVE'


def test_deterministic_without_mutating_inputs(result):
    kwargs=inputs();before=copy.deepcopy(kwargs)
    assert run_comparison_stress(**kwargs)==result
    assert kwargs==before


def test_abort_has_full_not_executed_and_running_unknown():
    snapshots=[]
    def persist(snapshot):
        snapshots.append(snapshot)
        if any(s['status']=='RUNNING_UNKNOWN' for s in snapshot['slots']):raise RuntimeError('synthetic persistence abort')
    with pytest.raises(RuntimeError,match='synthetic persistence abort'):run_comparison_stress(**inputs(),on_progress=persist)
    assert len(snapshots[-1]['slots'])==35
    assert sum(s['status']=='RUNNING_UNKNOWN' for s in snapshots[-1]['slots'])==1
    assert sum(s['status']=='NOT_EXECUTED' for s in snapshots[-1]['slots'])==34
    assert not snapshots[-1]['complete']


def test_checkpoints_propagate_and_progress_preserves_completed_arms():
    snapshots=[]
    def persist(snapshot):snapshots.append(snapshot)
    def cancel():
        if snapshots and any(s['status']=='COMPLETED' for s in snapshots[-1]['slots']):raise RuntimeError('cancel requested')
    with pytest.raises(RuntimeError,match='cancel requested'):run_comparison_stress(**inputs(),on_progress=persist,checkpoint=cancel)
    assert sum(s['status']=='COMPLETED' for s in snapshots[-1]['slots'])==1
    assert sum(s['status']=='NOT_EXECUTED' for s in snapshots[-1]['slots'])==34


def test_numerical_boundaries_and_fail_precedence(result):
    cases=copy.deepcopy(result['cases']);template=copy.deepcopy(cases[0])
    # Explicit authored ledger-derived metric fixture isolates threshold arithmetic.
    for case in cases:
        case.update(arms=copy.deepcopy(template['arms']),status='COMPLETED',effect_by_arm={a:'OBSERVED_CHANGE' for a in ARM_IDS})
        for arm in case['arms']:
            arm['metrics']['evaluation'].update(status='EXACT',strict_drawdown_eligible=True,total_return='0.01',max_drawdown='0.2')
            arm['report']['orders']=[{'quantity':100,'filled_quantity':0},{'quantity':100,'filled_quantity':100},{'quantity':100,'filled_quantity':100}]
    protocol=spec()['thresholds'];protocol.update(min_after_cost_return='0.01',min_stress_return='0.01',max_drawdown='0.2',max_unfilled_order_fraction='0.33333333333333333333333333333333333333')
    screened=evaluate_comparison_thresholds(cases,protocol)
    assert screened['overall']=='FAIL' # exact 1/3 is strictly above the finite decimal
    protocol['max_unfilled_order_fraction']='0.34'
    screened=evaluate_comparison_thresholds(cases,protocol)
    assert screened['overall']=='PASS' and screened['research_decision']=='INCONCLUSIVE'
    cases[0]['arms'][1]['metrics']['evaluation']['total_return']='0.009999'
    screened=evaluate_comparison_thresholds(cases,protocol)
    assert screened['overall']=='FAIL' and screened['by_arm']['candidate_none']['threshold_screen']=='PASS'
    cases[0]['arms'][1]['report']['orders']=[]
    assert evaluate_comparison_thresholds(cases,protocol)['overall']=='FAIL'


@pytest.mark.parametrize('key,value',[('min_observations',True),('max_drawdown','NaN'),('max_drawdown','1.01'),('min_stress_return','1e2'),('min_stress_return','1000000000001'),('max_candidate_fit_budget',1)])
def test_strict_protocol_rejects_unregistered_or_invalid_fields(key,value):
    body=spec();body['thresholds'][key]=value
    with pytest.raises(ValidationError):ComparisonExecutionStressSpec.model_validate(body)


@pytest.mark.parametrize('value',['.1','1.','1e-1','-0.1','1.00000000000000000000000000000000000000001'])
def test_threshold_fraction_grammar_and_bounds(value):
    body=spec();body['thresholds']['max_drawdown']=value
    with pytest.raises(ValidationError):ComparisonExecutionStressSpec.model_validate(body)


def test_positive_sign_and_return_lower_boundary():
    body=spec();body['thresholds']['max_drawdown']='+0.1';body['thresholds']['min_after_cost_return']='-1'
    assert ComparisonExecutionStressSpec.model_validate(body).thresholds.max_drawdown=='+0.1'


def test_arm_failure_is_retained_without_erasing_other_scenarios(monkeypatch):
    import apps.api.comparison_engine as engine
    original=engine.simulate_target
    def failed(*args,**kwargs):
        if kwargs['exit_policy']['kind']=='UNIT_NAV_DRAWDOWN':raise RuntimeError('sensitive failure detail')
        return original(*args,**kwargs)
    monkeypatch.setattr(engine,'simulate_target',failed)
    result=run_comparison_stress(**inputs())
    assert len(result['cases'])==7
    assert result['cases'][0]['arms'][2]['status']=='FAILED'
    assert 'sensitive' not in str(result)
    assert result['threshold_screen']['by_arm']['candidate_drawdown']['threshold_screen']=='INCONCLUSIVE'


def test_expired_deadline_keeps_all_slots_not_executed():
    import time
    from fastapi import HTTPException
    snapshots=[]
    with pytest.raises(HTTPException):run_comparison_stress(**inputs(),deadline=time.monotonic()-1,on_progress=snapshots.append)
    assert len(snapshots)==1 and all(s['status']=='NOT_EXECUTED' for s in snapshots[0]['slots'])
