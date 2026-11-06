"""Explicit arithmetic independent of official broker billing implementations."""
from decimal import Decimal as D
import copy
import pytest
from apps.api.historical_fees import HistoricalFees
from apps.api.quant import simulate
from apps.api.core import digest
from test_quant import config
from test_user_history import history_inputs,run
from apps.api.offline_research import research
from apps.api.offline_report import render

@pytest.mark.parametrize('day,side,tax,transfer',[
    ('2015-08-01','BUY','0','2'),('2022-04-28','SELL','100','2'),
    ('2022-04-29','BUY','0','1'),('2023-08-27','SELL','100','1'),
    ('2023-08-28','SELL','50','1'),('2026-11-06','BUY','0','1')])
def test_hand_100000(day,side,tax,transfer):
    actual=HistoricalFees().quote(day,'SH.600000',side,D('100000'),D('30'))
    assert actual[:2]==(D(tax),D(transfer))


def bars(days):
    return [dict(symbol='SH.600000',date=d,open='10',high='10',low='10',close='10',volume=1000000,
        available_at=d+'T16:00:00+08:00',revision=1,limit_up_price='11',limit_down_price='9') for d in days]

@pytest.mark.parametrize('days,buy_transfer,sell_transfer,tax,equity',[
    (['2022-04-27','2022-04-28','2022-04-29'],'0.20','0.10','10.00','9990.70'),
    (['2023-08-24','2023-08-25','2023-08-28'],'0.10','0.10','5.00','9995.80')])
def test_execution_day_cross_boundary(days,buy_transfer,sell_transfer,tax,equity):
    c=config(commission_rate='0',minimum_commission='0');c['initial_cash']='10001.00'
    r=simulate(bars(days),c,False,days,fee_policy=HistoricalFees())
    buy,sell=r['trades'];assert buy['quantity']==sell['quantity']==1000
    assert buy['transfer_fee_charged']==buy_transfer and sell['transfer_fee_charged']==sell_transfer
    assert sell['stamp_tax']==tax and r['metrics']['final_equity']==equity
    assert sell['fee_trade_date']==days[-1]


def test_added_transfer_fee_reduces_affordable_quantity():
    days=['2023-08-24','2023-08-25'];c=config(commission_rate='0',minimum_commission='0');c['initial_cash']='10000.00'
    legacy=simulate(bars(days),c,False,days);new=simulate(bars(days),c,False,days,fee_policy=HistoricalFees())
    assert legacy['trades'][0]['quantity']==1000
    assert new['trades'][0]['quantity']==900 and new['trades'][0]['cash_after']=='999.91'


def test_history_report_legacy_and_new_are_explicit_and_traceable():
    v,rights=history_inputs();original=copy.deepcopy(v)
    new=run(v,rights)
    old=research(*v,{'name':'legacy comparison','strategy':'equal_weight','fee_model':'legacy_fixed_v1'},'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=rights)
    assert v==original
    assert new['fee_policy']['sha256']==digest({k:v for k,v in new['fee_policy'].items() if k!='sha256'})
    assert new['configuration']['fee_model']=='cn_a_history_v1' and 'stamp_tax' not in new['configuration']
    assert old['fee_policy']['version']=='legacy_fixed_v1'
    assert '未单列过户费' in render(old) and '按成交日选择' in render(new)
    assert all('transfer_fee' not in t for t in old['result']['trades'])
    assert all('transfer_fee' in t for t in new['result']['trades'])

@pytest.mark.parametrize('bad',[{'fee_model':'unknown'}, {'fee_model':'cn_a_history_v1','stamp_tax':'0'},
    {'transfer_fee_treatment':'unknown'},{'fee_model':'legacy_fixed_v1','transfer_fee_treatment':'included_in_commission'}])
def test_conflicting_or_unknown_config_fails(bad):
    v,rights=history_inputs()
    with pytest.raises(ValueError):research(*v,{'name':'invalid',**bad},'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=rights)
