"""Matched inputs, actual cash ledger and retained unsuccessful arms."""
import copy,time
import pytest
from apps.api.comparison_engine import compare_targets,ARM_IDS
from apps.api.portfolio_engine import build_target
from tests.test_portfolio_exits import golden,policies
from tests.test_portfolio_engine import fixture

def prepared():
    args,actions,flows=golden();target=build_target(*args,action_version=actions,flow_version=flows)
    return args,actions,flows,target

def compare(args,actions,flows,target,**kw):
    return compare_targets(target,args[0],args[3],args[4],args[5],'2025-01-08',policies(),action_version=actions,flow_version=flows,**kw)

def test_five_arms_share_conditions_and_cash_uses_actual_flows():
    args,actions,flows,target=prepared();before=copy.deepcopy((args,actions,flows,target))
    arms=compare(args,actions,flows,target)
    assert tuple(a['arm_id'] for a in arms)==ARM_IDS and all(a['status']=='COMPLETED' for a in arms)
    assert [a['report']['metrics']['final_nav_cny'] for a in arms]==['13500.00','13991.00','13491.25','13500.00','15005.00']
    assert all(a['target']['account']==target['account'] for a in arms)
    assert all(a['target']['input_hashes']['rules']==target['input_hashes']['rules'] for a in arms)
    cash=arms[-1]['report'];assert cash['fills']==[] and any(e['event_type']=='EXTERNAL_FLOW' for e in cash['ledger'])
    assert (args,actions,flows,target)==before and arms==compare(args,actions,flows,target)

def test_equalweight_control_retains_all_symbols_and_cost_rule():
    args=list(fixture('10005.00'));args[1]['top_n']=1
    _,actions,flows=golden();flows['flows']=[];actions['actions']=[]
    actions['coverage']=[{**actions['coverage'][0],'symbol':symbol} for symbol in args[1]['allowed_symbols']]
    target=build_target(*args,action_version=actions,flow_version=flows);arms=compare(args,actions,flows,target)
    equal=arms[3]['report'];assert [f['quantity'] for f in equal['fills']]==[300,100,100]
    assert equal['metrics']['final_nav_cny']=='9990.00' and equal['metrics']['total_fees_cny']=='15.00'
    assert arms[0]['report']['metrics']['final_nav_cny']=='10000.00'
    assert arms[3]['target']['policy']['top_n']==3 and arms[3]['target']['policy']['slippage_bps']==target['policy']['slippage_bps']

def test_one_failed_arm_not_dropped_or_replaced_by_survivor(monkeypatch):
    import apps.api.comparison_engine as module
    from fastapi import HTTPException
    args,actions,flows,target=prepared();original=module.simulate_target
    def injected(*a,**kw):
        if kw['exit_policy']['kind']=='UNIT_NAV_DRAWDOWN':raise HTTPException(422,{'code':'SYNTHETIC_KNOWN_FAILURE','message':'isolated fixture failure'})
        return original(*a,**kw)
    monkeypatch.setattr(module,'simulate_target',injected)
    arms=compare(args,actions,flows,target)
    assert len(arms)==5 and arms[2]['status']=='FAILED' and arms[2]['report'] is None
    assert arms[2]['error']['code']=='SYNTHETIC_KNOWN_FAILURE' and all(a['status']=='COMPLETED' for a in arms if a is not arms[2])

def test_deadline_preserves_all_preregistered_unexecuted_arms():
    args,actions,flows,target=prepared();arms=compare(args,actions,flows,target,deadline=time.monotonic()-1)
    assert len(arms)==5 and all(a['status']=='FAILED' and a['error']['code']=='COMPARISON_RESOURCE_TIMEOUT' for a in arms)

@pytest.mark.parametrize('problem',['frozen','incomplete_predictions','unknown_flow','missing_action_version','duplicate_exit'])
def test_unmatched_or_unknown_common_contract_blocks(problem):
    args,actions,flows,target=prepared();exits=policies()
    if problem=='frozen':target['account']['frozen_cash_cny']='1'
    elif problem=='incomplete_predictions':args[0]['rows']=[]
    elif problem=='unknown_flow':flows['completeness']='UNKNOWN'
    elif problem=='missing_action_version':actions=None
    else:exits=[exits[0],exits[0]]
    with pytest.raises(Exception):compare_targets(target,args[0],args[3],args[4],args[5],'2025-01-08',exits,action_version=actions,flow_version=flows)

def test_unexpected_arm_failure_retains_safe_diagnostic_and_other_arms(monkeypatch):
    import apps.api.comparison_engine as module
    args,actions,flows,target=prepared();original=module.simulate_target
    def injected(*a,**kw):
        if kw['exit_policy']['kind']=='UNIT_NAV_DRAWDOWN':raise RuntimeError('sensitive fixture internals must not escape')
        return original(*a,**kw)
    monkeypatch.setattr(module,'simulate_target',injected)
    arms=compare(args,actions,flows,target)
    assert len(arms)==5 and arms[2]['status']=='FAILED' and arms[2]['report'] is None
    assert 'sensitive' not in str(arms[2]['error'])
    assert all(a['status']=='COMPLETED' for a in arms if a is not arms[2])

def test_control_cannot_silently_change_decision_time_eligibility(monkeypatch):
    import apps.api.comparison_engine as module
    args,actions,flows,target=prepared();original=module.build_target;calls=0
    def changed_pool(*a,**kw):
        nonlocal calls
        calls+=1;value=original(*a,**kw)
        if calls==2:value['excluded_symbols']=['SH.600000']
        return value
    monkeypatch.setattr(module,'build_target',changed_pool)
    with pytest.raises(Exception) as caught:compare(args,actions,flows,target)
    assert caught.value.detail['code']=='COMPARISON_ELIGIBILITY_MISMATCH'
