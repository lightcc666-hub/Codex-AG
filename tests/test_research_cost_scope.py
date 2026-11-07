"""Self-authored flat-price histories expose costs hidden inside simulated prices."""
import json
from decimal import Decimal as D
from pathlib import Path
from copy import deepcopy

import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.offline_report import render,write_new
from apps.api.offline_research import research
from test_desktop_stop_loss import small_form


def flat_inputs(tmp_path,price='10'):
    values=small_form(tmp_path)
    path=Path(values['sample']);rows=json.loads(path.read_text())
    for row in rows:row.update(open=price,high=price,low=price,close=price,amount=str(D(price)*row['volume']))
    path.write_text(json.dumps(rows))
    path=Path(values['declaration']);declaration=json.loads(path.read_text())
    declaration['sample_sha256']=digest(Path(values['sample']).read_bytes());path.write_text(json.dumps(declaration))
    values.update(holding_days=1,stop_loss='0')
    return values


def legacy_report(tmp_path,price='10'):
    values=flat_inputs(tmp_path,price)
    prepared=HistoryFlow().begin(values);v=prepared.content
    config={**prepared.config,'fee_model':'legacy_fixed_v1','stamp_tax':'0'}
    report=research(v['sample'],v['reference'],v['license'],json.loads(v['declaration']),config,
        'USER_DECLARED_HISTORICAL_RESEARCH',historical_permission=json.loads(v['permission']))
    write_new(values['output'],report)
    return values,report


def test_zero_single_line_fees_still_have_price_cost_and_report_explains(tmp_path):
    values,report=legacy_report(tmp_path)
    trades=report['result']['trades']
    # 10*(1+.0005)=10.005 ->10.01; 10*(1-.0005)=9.995 ->10.00.
    assert [(t['side'],t['quantity'],t['price'],t['fee'],t['cash_after']) for t in trades]==[
        ('BUY',9900,'10.01','0.00','901.00'),('SELL',9900,'10.00','0.00','99901.00')]
    assert report['result']['metrics']['total_fees']=='0.00'
    assert report['result']['metrics']['total_return']=='-0.00099000'
    text=Path(values['output']).read_text().split('<details>')[0]
    assert '单列税费合计（元，不含价格内滑点）' in text
    assert '税费为零不代表没有交易成本' in text
    assert '先按滑点调整开盘价，再四舍五入到分' in text
    assert '不可再次扣减' in text
    assert text.index('税费为零不代表没有交易成本')<text.index('<h2>策略与对照</h2>')
    assert any('total_fees' in warning and '不可再次扣减' in warning for warning in report['warnings'])


@pytest.mark.parametrize('treatment,commission,fees,final',[
    ('separate','0','51.48','99849.52'),
    ('included_in_commission','0.0003','108.93','99792.07'),
])
def test_actual_desktop_flow_historical_fees_and_slippage_not_double_counted(tmp_path,treatment,commission,fees,final):
    values=flat_inputs(tmp_path);values.update(commission_rate=commission,transfer_fee_treatment=treatment)
    flow=HistoryFlow();prepared=flow.begin(values);report=compute(prepared);flow.finish(prepared,report)
    trades=report['result']['trades']
    assert [(t['quantity'],t['price']) for t in trades]==[(9900,'10.01'),(9900,'10.00')]
    # Fixed synthetic prices: 99 yuan price-cost plus explicitly debited fees.
    assert sum(D(t['fee']) for t in trades)==D(fees)
    assert report['result']['metrics']['total_fees']==fees
    assert report['result']['metrics']['final_equity']==final
    assert D(final)==D('100000')-D('99')-D(fees)
    if treatment=='included_in_commission':
        assert all(t['transfer_fee']=='0.99' and t['transfer_fee_charged']=='0.00' for t in trades)
    text=Path(values['output']).read_text().split('<details>')[0]
    assert '单列税费合计（元，不含价格内滑点）' in text and '不可再次扣减' in text
    assert not report['license_authorized'] and not report['live_enabled'] and report['effective_forward_days']==0


def test_small_slippage_can_round_to_zero_without_becoming_real_execution(tmp_path):
    _,report=legacy_report(tmp_path,'1')
    assert report['configuration']['slippage_bps']=='5'
    assert len(report['result']['trades'])==2
    assert all(t['price']=='1.00' for t in report['result']['trades'])
    assert report['result']['metrics']['final_equity']=='100000.00'
    text=render(report).split('<details>')[0]
    assert '等效滑点可能为零或高于设置值' in text
    assert '不能证明开盘流动性、实际成交或前向执行表现' in text


def test_render_is_passive_and_does_not_recompute_or_rewrite_saved_report(tmp_path):
    values,report=legacy_report(tmp_path);original=deepcopy(report)
    old_bytes=Path(values['output']).read_bytes()
    assert render(report).encode()==old_bytes and report==original
    with pytest.raises(FileExistsError):write_new(values['output'],report)
    assert Path(values['output']).read_bytes()==old_bytes
    assert report['result_sha256']==digest({k:v for k,v in report.items() if k!='result_sha256'})
