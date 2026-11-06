"""Explicit synthetic broker contracts, not new official rate evidence."""
from decimal import Decimal as D
from datetime import datetime
import pytest
from fastapi import HTTPException
from apps.api import portfolio_engine as engine
from apps.api.historical_fees import HistoricalFees
from apps.api.core import digest
from tests.test_portfolio_engine import fixture


@pytest.mark.parametrize('day,stamp,transfer',[
    ('2022-04-28','.001','.00002'),('2022-04-29','.001','.00001'),
    ('2023-08-27','.001','.00001'),('2023-08-28','.0005','.00001')])
@pytest.mark.parametrize('treatment',['separate','included_in_commission'])
@pytest.mark.parametrize('commission_rate',['.0003','.0007'])
def test_same_single_fill_contract_across_dates_and_engines(day,stamp,transfer,treatment,commission_rate):
    raw=fixture()[5]['rules'][0]
    rule=engine.ExecutionRule.model_validate({**raw,'stamp_rate_sell':stamp,'transfer_rate_sell':transfer,
        'commission_rate_sell':commission_rate,'transfer_fee_treatment':treatment})
    commission=D('100000')*D(commission_rate)  # Broker assumption, never an official rate.
    tax,charged,meta=HistoricalFees(treatment).quote(day,'SH.600000','SELL',D('100000'),commission)
    fees,state=engine._fees(10000000,rule,'SELL',engine._fee_state())
    assert fees=={'commission':int(commission*100),'stamp':int(tax*100),'transfer':int(charged*100)}
    assert meta['transfer_fee']==str((D('100000')*D(transfer)).quantize(D('.01')))


def test_legacy_rule_identity_unchanged_and_new_contract_distinct():
    raw=fixture()[5]['rules'][0]
    legacy=engine.ExecutionRule.model_validate(raw).model_dump(mode='json')
    explicit=engine.ExecutionRule.model_validate({**raw,'transfer_fee_treatment':'separate'}).model_dump(mode='json')
    assert legacy==explicit and 'transfer_fee_treatment' not in legacy
    bundled=engine.ExecutionRule.model_validate({**raw,'transfer_fee_treatment':'included_in_commission'}).model_dump(mode='json')
    assert digest(bundled)!=digest(legacy)
    assert bundled['transfer_fee_treatment']=='included_in_commission'


def test_contract_switch_midorder_rejected_but_date_rate_change_keeps_credit():
    raw=fixture()[5]['rules'][0]
    bundled=engine.ExecutionRule.model_validate({**raw,'transfer_fee_treatment':'included_in_commission','transfer_rate_buy':'.00002'})
    first,state=engine._fees(300000,bundled,'BUY',engine._fee_state())
    second,state=engine._fees(400000,bundled.model_copy(update={'transfer_rate_buy':'.00001'}),'BUY',state)
    assert first['commission']==500 and second['commission']==0
    assert state['bundled_transfer_assessed']==10  # 3000*.00002 + 4000*.00001 = .10 yuan.
    with pytest.raises(HTTPException,match='FEE_TREATMENT_CHANGE'):
        engine._fees(300000,engine.ExecutionRule.model_validate(raw),'BUY',state)


def test_low_bundled_commission_fails_without_inventing_negative_fee():
    raw=fixture()[5]['rules'][0]
    rule=engine.ExecutionRule.model_validate({**raw,'transfer_fee_treatment':'included_in_commission',
        'commission_rate_buy':'0','min_commission_cny_buy':'0','transfer_rate_buy':'.00001'})
    with pytest.raises(HTTPException,match='FEE_BUNDLED_COMMISSION_TOO_SMALL'):
        engine._fees(1000000,rule,'BUY',engine._fee_state())


def test_continuous_paper_path_preserves_bundled_credit_and_replay():
    from tests.test_walkforward_portfolio_engine import setup,run
    args,actions,flows,batches=setup()
    for rule in args[5]['rules']:
        rule.update(transfer_fee_treatment='included_in_commission',transfer_rate_buy='.00001',transfer_rate_sell='.00001')
    first=run(args,actions,flows,batches)
    fills=first['report']['fills']
    assert [r['quantity'] for r in fills]==[500,500]
    assert [r['fee_cny'] for r in fills]==['5.00','0.00']
    assert [r['fee_contract']['transfer_assessed_cny'] for r in fills]==['0.05','0.05']
    assert fills[-1]['fee_contract']['cumulative_transfer_assessed_cny']=='0.10'
    assert first==run(args,actions,flows,batches)


def test_bundled_contract_durable_paper_restart_and_replay(client, app, monkeypatch, tmp_path):
    """Use the existing actual API/child-process journey with an explicit contract."""
    import copy
    import json
    from tests import test_walkforward_portfolio_research as setup
    from tests.test_evidence_paper_e2e import test_evidence_decision_ledger_restart_recovery_and_exact_replay as journey
    original = setup.ok

    def publish_contract(client, path, body, *args, **kwargs):
        if path == '/portfolio-rules':
            body = copy.deepcopy(body)
            for rule in body['rules']:
                rule.update(transfer_fee_treatment='included_in_commission',
                            transfer_rate_buy='.00001', transfer_rate_sell='.00001')
        return original(client, path, body, *args, **kwargs)

    monkeypatch.setattr(setup, 'ok', publish_contract)
    journey(client, app, monkeypatch, tmp_path)
    cold = json.loads((tmp_path / 'cold.json').read_text())
    fills = cold['result']['result']['canonical_fills']
    assert fills
    assert all(fill['fee_contract']['transfer_fee_treatment'] == 'included_in_commission' for fill in fills)
    assert all(D(fill['fee_contract']['transfer_charged_cny']) == 0 for fill in fills)
    assert any(D(fill['fee_contract']['transfer_assessed_cny']) > 0 for fill in fills)
