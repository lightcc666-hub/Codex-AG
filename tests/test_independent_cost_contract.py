"""Hand-counted cost contracts; differences in order semantics are intentional."""
from decimal import Decimal as D
import pytest
from apps.api.portfolio_engine import ExecutionRule,_fees,_fee_state,build_target,simulate_target
from apps.api.historical_fees import HistoricalFees
from tests.test_portfolio_engine import fixture,SYMBOLS


def rule(**updates):
    return ExecutionRule.model_validate({**fixture()[5]['rules'][0],**updates})


def test_single_fill_separate_fee_components_agree_in_units():
    policy=HistoricalFees('separate')
    for side in ('BUY','SELL'):
        tax,transfer,_=policy.quote('2025-01-03','SH.600000',side,D('10000'),D('5'))
        fees,state=_fees(1000000,rule(transfer_rate_buy='0.00001',transfer_rate_sell='0.00001'),side,_fee_state())
        assert fees=={'commission':500,'stamp':int(tax*100),'transfer':int(transfer*100)}
        assert sum(fees.values())==int((D(5)+tax+transfer)*100)


def test_partial_logical_order_minimum_and_transfer_hand_oracle():
    current=rule(transfer_rate_buy='0.00001')
    state=_fee_state();components=[]
    for amount in (300000,400000,300000):
        fees,state=_fees(amount,current,'BUY',state);components.append(fees)
    assert components==[{'commission':500,'stamp':0,'transfer':3},{'commission':0,'stamp':0,'transfer':4},{'commission':0,'stamp':0,'transfer':3}]
    assert sum(sum(v.values()) for v in components)==510
    # The second zero incremental commission does not mean cumulative bundled
    # commission would be insufficient: paid 500 cents covers accrued 7 cents.
    assert state['commission_paid']==500 and state['commission_accrual']==D(300)


def test_real_portfolio_partial_fills_preserve_cash_and_report_components():
    args=list(fixture('10005.10',[SYMBOLS[0]],['10.00']))
    args[5]['rules'][0]['transfer_rate_buy']='0.00001'
    capacities={'2025-01-03':300,'2025-01-06':400,'2025-01-07':300}
    for bar in args[3]:bar['volume']=capacities.get(bar['date'],10000)
    target=build_target(*args);assert target['orders'][0]['quantity']==1000
    result=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [f['fee_cny'] for f in result['fills']]==['5.03','0.04','0.03']
    assert result['metrics']['total_fees_cny']=='5.10'
    assert result['nav'][-1]['cash_cny']=='0.00'
    assert result['metrics']['final_nav_cny']=='10000.00'



def test_bundled_partial_fill_and_recalculation_preserve_accounting():
    args=list(fixture('10005.00',[SYMBOLS[0]],['10.00']))
    args[5]['rules'][0].update(transfer_rate_buy='0.00001',transfer_fee_treatment='included_in_commission')
    capacities={'2025-01-03':300,'2025-01-06':400,'2025-01-07':300}
    for bar in args[3]:bar['volume']=capacities.get(bar['date'],10000)
    target=build_target(*args)
    report=simulate_target(target,args[3],args[4],args[5],'2025-01-07')
    assert [f['fee_cny'] for f in report['fills']]==['5.00','0.00','0.00']
    assert [f['fee_contract']['cumulative_transfer_assessed_cny'] for f in report['fills']]==['0.03','0.07','0.10']
    assert all(f['fee_contract']['transfer_charged_cny']=='0.00' for f in report['fills'])
    assert report['nav'][-1]['cash_cny']=='0.00' and report['metrics']['total_fees_cny']=='5.00'
    assert simulate_target(target,args[3],args[4],args[5],'2025-01-07')==report


def test_legacy_rule_serialization_and_bundled_roundtrip():
    from apps.api.core import digest
    legacy=rule();explicit=rule(transfer_fee_treatment='separate')
    assert legacy.model_dump(mode='json')==explicit.model_dump(mode='json')
    assert 'transfer_fee_treatment' not in legacy.model_dump(mode='json')
    bundled=rule(transfer_fee_treatment='included_in_commission')
    raw=bundled.model_dump(mode='json')
    assert raw['transfer_fee_treatment']=='included_in_commission'
    assert ExecutionRule.model_validate(raw)==bundled
    assert digest(raw)!=digest(legacy.model_dump(mode='json'))


def test_cumulative_bundled_state_survives_serialized_boundary():
    import json
    current=rule(transfer_fee_treatment='included_in_commission',transfer_rate_buy='0.00001')
    first,state=_fees(300000,current,'BUY',_fee_state())
    encoded=json.dumps({**state,'commission_accrual':str(state['commission_accrual'])})
    restored=json.loads(encoded);restored['commission_accrual']=D(restored['commission_accrual'])
    second,newstate=_fees(400000,current,'BUY',restored)
    assert first['commission']==500 and second=={'commission':0,'stamp':0,'transfer':0}
    assert newstate['bundled_transfer_assessed']==7


def test_insufficient_bundled_commission_and_paid_treatment_switch_reject():
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as exc:
        _fees(1000000,rule(transfer_fee_treatment='included_in_commission',transfer_rate_buy='0.01'),'BUY',_fee_state())
    assert exc.value.detail['code']=='FEE_BUNDLED_COMMISSION_TOO_SMALL'
    _,state=_fees(300000,rule(),'BUY',_fee_state())
    with pytest.raises(HTTPException) as exc:
        _fees(400000,rule(transfer_fee_treatment='included_in_commission'),'BUY',state)
    assert exc.value.detail['code']=='FEE_TREATMENT_CHANGE_REQUIRES_NEW_ORDER'


def test_zero_commission_but_paid_transfer_cannot_switch_contract():
    from fastapi import HTTPException
    first=rule(commission_rate_buy='0',min_commission_cny_buy='0',transfer_rate_buy='0.00001')
    fees,state=_fees(1000000,first,'BUY',_fee_state())
    assert fees=={'commission':0,'stamp':0,'transfer':10}
    second=rule(transfer_fee_treatment='included_in_commission',transfer_rate_buy='0.00001')
    with pytest.raises(HTTPException) as exc:_fees(1000000,second,'BUY',state)
    assert exc.value.detail['code']=='FEE_TREATMENT_CHANGE_REQUIRES_NEW_ORDER'
