"""CONT52 author integration: frozen five-arm inputs, publication and offline replay."""
import copy
import pytest
from fastapi import HTTPException
from apps.api import comparison_research as comparison, unified_replay
from apps.api.core import digest
from apps.api.research_campaign import _charge
from apps.api.research_stress import CASES
from test_comparison_research import prepare_comparison, claim, complete
from test_portfolio_research import ok
from test_research_stress import stress_spec


def protocol():
    return {'schema_version':'comparison-execution-stress-v1','stress':stress_spec(),
        'thresholds':{'scope':'SOFTWARE_RESEARCH_SCREEN','min_observations':2,
        'max_drawdown':'1','min_after_cost_return':'-1','min_stress_return':'-1',
        'minimum_executed_stress_scenarios':1,'minimum_observable_stress_scenarios':0,
        'max_unfilled_order_fraction':'1'}}


def prepare(client,app):
    legacy,body,data=prepare_comparison(client,app)
    body['execution_stress']=protocol()
    return legacy,ok(client,'/portfolio-comparisons',body)


def test_legacy_omission_and_new_fixed_budget(client,app):
    legacy,new=prepare(client,app)
    assert 'execution_stress' not in legacy['content']['config']
    config=comparison.ComparisonInput.model_validate(legacy['content']['config'])
    assert config.model_dump(mode='json')==legacy['content']['config']
    assert legacy['content']['budget']['max_arms']==5
    assert new['content']['budget']['max_arms']==35
    assert new['content']['budget']['max_total_compute_seconds']==2*new['content']['config']['max_seconds']
    assert new['content']['budget']['max_simulated_arm_executions']==70
    assert 'max_total_compute_seconds' not in legacy['content']['budget']
    assert 'comparison_stress.py' not in legacy['content']['code_identity']
    assert {'comparison_stress.py','comparison_progress.py','comparison_progress_schema.py','research_stress.py'}<=new['content']['code_identity'].keys()
    for kind in ('PRIMARY','REPRODUCE'):
        assert _charge('COMPARISON',legacy,kind)['comparison_arms']==5
        assert _charge('COMPARISON',new,kind)['comparison_arms']==35
        assert _charge('COMPARISON',new,kind)['candidate_fits']==0


def test_full_matrix_publish_recompute_is_pure_and_offline_matches(client,app,monkeypatch):
    legacy,new=prepare(client,app)
    old=comparison.execute_comparison(claim(client,app,legacy)['payload'],app.state.var_dir)
    job=claim(client,app,new)
    result=comparison.execute_comparison(job['payload'],app.state.var_dir)
    matrix=result['execution_stress']
    assert [c['case'] for c in matrix['cases']]==list(CASES)
    assert sum(len(c['arms']) for c in matrix['cases'])==35
    assert [a['report'] for a in result['arms']]==[a['report'] for a in old['arms']]
    assert result['comparison']==old['comparison']
    assert result['economic_sha256']==digest({k:result[k] for k in ('arms','comparison','execution_stress')})
    assert matrix['research_decision']=='INCONCLUSIVE'
    def unexpected(*args,**kwargs):raise AssertionError('publisher or offline replay wrote execution progress')
    monkeypatch.setattr('apps.api.comparison_progress.callbacks',unexpected)
    done=complete(client,app,job,result)
    assert done.status_code==200,done.text
    assert done.json()['status']=='SUCCEEDED'
    response=client.get('/api/v1/reconstruction/COMPARISON/'+new['id']+'/bundle')
    assert response.status_code==200,response.text
    envelope=response.json();bundle=envelope['bundle']
    actual=unified_replay.compute('COMPARISON',bundle['inputs'])
    assert actual==bundle['expected']
    assert actual['execution_stress']==matrix
    # Recomputed digest does not turn a changed threshold conclusion into a valid replay.
    forged=copy.deepcopy(bundle['expected'])
    forged['execution_stress']['threshold_screen']['overall']='FORGED'
    assert digest(forged)!=digest(actual)
    verification=unified_replay.verify(envelope,envelope['bundle_sha256'])
    assert verification['status']=='EXACT',verification
    assert verification['whole_experiment_reconstructed'] is False
    tampered=copy.deepcopy(envelope);tampered.pop('canonical_bundle_json',None)
    tampered['bundle']['expected']=forged
    tampered['bundle']['expected_sha256']=digest(forged)
    tampered['bundle_sha256']=digest(tampered['bundle'])
    checked=unified_replay.verify(tampered,tampered['bundle_sha256'])
    assert checked['status']=='DIFFERENT' and checked['numerical']['status']=='DIFFERENT',checked


def test_matrix_tamper_with_rehashed_economics_rejected(client,app):
    _,new=prepare(client,app);job=claim(client,app,new)
    result=comparison.execute_comparison(job['payload'],app.state.var_dir)
    result['execution_stress']['cases'].pop()
    result['economic_sha256']=digest({k:result[k] for k in ('arms','comparison','execution_stress')})
    response=complete(client,app,job,result)
    assert response.status_code==409 and 'COMPARISON_RESULT_MISMATCH' in response.text
    assert client.get('/api/v1/portfolio-comparisons/'+new['id']+'/report').status_code==409


@pytest.mark.parametrize('pending',['NOT_EXECUTED','RUNNING_UNKNOWN'])
def test_partial_diagnostics_cannot_be_complete_matrix(pending):
    from apps.api.comparison_engine import ARM_IDS
    matrix={'cases':[{'case':case,'status':'COMPLETED','arms':[{'arm_id':arm,'status':'COMPLETED'} for arm in ARM_IDS]} for case in CASES]}
    matrix['cases'][-1]['arms'][-1]['status']=pending
    with pytest.raises(HTTPException) as error:comparison.validate_complete_stress(matrix)
    assert error.value.detail['code']=='COMPARISON_STRESS_INCOMPLETE'
