"""Independent hand-calculated fee boundary oracles; exclusively artificial data."""
from decimal import Decimal as D
from copy import deepcopy
import pytest
from apps.api.historical_fees import HistoricalFees
from apps.api.core import digest
from apps.api.quant import simulate
from apps.api.offline_research import research
from test_independent_history_trust import cfg, rows, DAYS
from test_user_history import history_inputs

@pytest.mark.parametrize('day,tax,transfer',[('2015-08-01','10','.20'),('2022-04-28','10','.20'),('2022-04-29','10','.10'),('2023-08-27','10','.10'),('2023-08-28','5','.10'),('2026-11-06','5','.10')])
def test_rate_boundaries_hand_calculation(day,tax,transfer):
    policy=HistoricalFees()
    for symbol in ('SH.600000','SZ.000001'):
        stamp,extra,detail=policy.quote(day,symbol,'SELL',D('10000'),D('5'))
        assert (stamp,extra)==(D(tax),D(transfer))
        assert policy.quote(day,symbol,'BUY',D('10000'),D('5'))[:2]==(D(0),D(transfer))
        assert detail['fee_trade_date']==day

@pytest.mark.parametrize('day',['2015-07-31','2026-11-07'])
def test_coverage_even_cash_strategy(day):
    bars=rows(1);bars[0].update(date=day,available_at=day+'T16:00:00+08:00')
    with pytest.raises(ValueError,match='FEE_DATE_UNSUPPORTED'):
        simulate(bars,cfg(strategy='cash'),False,[day],fee_policy=HistoricalFees())


def test_included_transfer_is_disclosed_not_charged_twice():
    policy=HistoricalFees('included_in_commission')
    stamp,extra,detail=policy.quote('2025-01-02','SH.600000','SELL',D(10000),D('.10'))
    assert stamp==D(5) and extra==0 and detail['transfer_fee']=='0.10'
    assert detail['transfer_fee_charged']=='0.00'
    with pytest.raises(ValueError,match='FEE_BUNDLED_COMMISSION_TOO_SMALL'):
        policy.quote('2025-01-02','SH.600000','BUY',D(10000),D('.09'))


def rebased(days):
    bars=rows(len(days))
    for bar,day in zip(bars,days):bar.update(date=day,available_at=day+'T16:00:00+08:00')
    return bars


def test_execution_day_selects_rate_across_both_changes():
    for dates,expected in [(['2022-04-27','2022-04-28','2022-04-29'],('0.18','0.09','9.00')),
                           (['2023-08-24','2023-08-25','2023-08-28'],('0.09','0.09','4.50'))]:
        result=simulate(rebased(dates),cfg(),False,dates,fee_policy=HistoricalFees())
        buy,sell=result['trades'];assert buy['side']=='BUY' and sell['side']=='SELL'
        assert (buy['transfer_fee_charged'],sell['transfer_fee_charged'],sell['stamp_tax'])==expected
        assert sell['fee_trade_date']==dates[2]


def test_affordability_includes_transfer_and_cash_is_conserved():
    result=simulate(rows(3),cfg(),False,DAYS[:3],fee_policy=HistoricalFees())
    buy,sell=result['trades']
    assert (buy['quantity'],buy['fee'],buy['cash_after'])==(900,'0.09','999.91')
    assert (sell['fee'],sell['cash_after'])==('4.59','9995.32')
    assert result['metrics']['total_fees']=='4.68'


def test_sell_cost_shortfall_remains_pending_without_negative_cash():
    bars=rows(3);bars[2].update(open='.01',high='.01',low='.01',close='.01',limit_down_price='.001')
    result=simulate(bars,cfg(initial_cash='1005.01',minimum_commission='5'),False,DAYS[:3],fee_policy=HistoricalFees())
    assert len(result['trades'])==1 and result['trades'][0]['cash_after']=='0.00'
    assert result['equity_curve'][-1]['cash']=='0.00'
    assert any(e['reason']=='INSUFFICIENT_CASH_FOR_SELL_COST' for e in result['blocked_events'])
    assert result['pending_intents'][0]['side']=='SELL'


def test_legacy_default_schema_and_hand_golden_unchanged():
    bars=rows(3);bars[1].update(close='11',high='11');bars[2].update(open='12',close='12',high='12',low='12')
    config=cfg(commission_rate='.0003',minimum_commission='5',stamp_tax='.0005')
    legacy=simulate(bars,config,False,DAYS[:3])
    assert legacy==simulate(bars,config,False,DAYS[:3],fee_policy=None)
    assert legacy['trades'][-1]['cash_after']=='11784.60'
    assert not any('fee_model' in trade or 'transfer_fee' in trade for trade in legacy['trades'])


def test_history_default_manifest_and_explicit_legacy():
    values,rights=history_inputs();config={'name':'independent fee oracle','strategy':'equal_weight'};original=deepcopy(config)
    def run(c):return research(*values,c,'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=rights)
    record=run(config);assert config==original
    manifest=record['fee_policy'];assert manifest['version']=='cn_a_history_v1'
    assert manifest['sha256']==digest({k:v for k,v in manifest.items() if k!='sha256'})
    assert 'Financial News' in manifest['source_notes']['transfer_2022']
    assert all(t['fee_model']=='cn_a_history_v1' for t in record['result']['trades'])
    legacy=run({**config,'fee_model':'legacy_fixed_v1'})
    assert not any('fee_model' in t for t in legacy['result']['trades'])
    with pytest.raises(ValueError):run({**config,'stamp_tax':'.001'})


def test_noncanonical_date_rejected_by_policy():
    with pytest.raises(ValueError,match='FEE_DATE_UNSUPPORTED'):
        HistoricalFees().validate('2023-8-28','SH.600000')

@pytest.mark.parametrize('label,treatment',[('过户费另收','separate'),('佣金已含过户费','included_in_commission')])
def test_gui_cost_mapping_actual_report_and_reconfirmation(tmp_path,monkeypatch,label,treatment):
    from test_history_gui import form,window
    values=form(tmp_path)
    values.update(commission_rate='0.0004',minimum_commission='6.00',transfer_fee_treatment=label)
    w=window(values,monkeypatch);w.start()
    prepared,result,error=w.messages.get_nowait()
    assert error is None
    assert prepared.config['transfer_fee_treatment']==treatment
    assert result['fee_policy']['transfer_fee_treatment']==treatment
    assert result['configuration']['commission_rate']=='0.0004' and result['configuration']['minimum_commission']=='6.00'
    assert result['result']['trades']
    assert all(t['transfer_fee_charged']=='0.00' for t in result['result']['trades']) if treatment=='included_in_commission' else any(D(t['transfer_fee_charged'])>0 for t in result['result']['trades'])
    w.flow.failed(prepared);w.completed={'status':'COMPLETED'};w.confirmed.set(True)
    w.variables['commission_rate'].set('0.0005');w.changed()
    assert w.completed is None and not w.confirmed.get()
    w.start();assert w.flow.active is None
