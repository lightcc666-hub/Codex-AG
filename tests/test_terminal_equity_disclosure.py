"""Self-authored terminal positions: marked performance is not liquidation cash."""
import json
import html
import re
from copy import deepcopy
from pathlib import Path
import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute
from apps.api.offline_report import render
from test_desktop_stop_loss import small_form,bind_sample


def held_report(tmp_path,strategy='equal_weight',late=False):
    values=small_form(tmp_path);values.update(strategy=strategy,stop_loss='0')
    path=Path(values['sample']);rows=json.loads(path.read_bytes())
    for row,price in zip(rows,['10','10','11']):
        row.update(open=price,high=price,low=price,close=price,amount=str(int(price)*row['volume']))
    if late:rows[-1]['available_at']='2025-01-07T16:00:00+08:00'
    path.write_text(json.dumps(rows));bind_sample(values)
    flow=HistoryFlow();prepared=flow.begin(values);report=compute(prepared);flow.finish(prepared,report)
    return values,report


def test_actual_held_profit_is_explained_before_performance(tmp_path):
    values,report=held_report(tmp_path);result=report['result'];last=result['equity_curve'][-1]
    assert [(t['side'],t['quantity'],t['price'],t['fee']) for t in result['trades']]==[('BUY',9900,'10.01','0.99')]
    assert (last['cash'],last['market_value'],last['equity'])==('900.01','108900.00','109800.01')
    assert result['metrics']['total_return']=='0.09800010' and result['metrics']['total_fees']=='0.99'
    text=Path(values['output']).read_text().split('<details>')[0]
    assert '期末现金与未卖出持仓' in text
    assert text.index('期末现金与未卖出持仓')<text.index('<h2>策略与对照</h2>')
    assert '不是清仓后现金或可提现金额' in text
    assert '未扣除尚未发生的卖出税费及成交价差' in text


def terminal_section(report):
    return render(report).split('<h2>期末现金与未卖出持仓</h2>')[1].split('<h2>策略与对照</h2>')[0]


def terminal_rows(report):
    section=terminal_section(report)
    return [[html.unescape(v) for v in re.findall(r'<td>(.*?)</td>',row)]
            for row in re.findall(r'<tr>(.*?)</tr>',section) if '<td>' in row]


def test_each_control_uses_its_own_curve_and_cash_is_not_invented(tmp_path):
    _,report=held_report(tmp_path,strategy='cash');rows=terminal_rows(report)
    assert rows[0][:5]==['本次策略','2025-01-06','100000.00','0.00','100000.00']
    assert rows[1][:5]==['现金对照','2025-01-06','100000.00','0.00','100000.00']
    assert rows[2][:5]==['同配置等额选股对照','2025-01-06','900.01','108900.00','109800.01']
    assert report['result']['trades']==[] and report['equal_weight_baseline']['metrics']['trade_count']==1
    assert '累计收益率＝期末账面权益÷初始资金−1' in terminal_section(report)


def test_flat_terminal_cash_is_displayed_from_actual_closed_ledger(tmp_path):
    values=small_form(tmp_path);flow=HistoryFlow();prepared=flow.begin(values)
    report=compute(prepared);flow.finish(prepared,report)
    assert [v['side'] for v in report['result']['trades']]==['BUY','SELL']
    assert report['result']['equity_curve'][-1]['positions']==[]
    assert terminal_rows(report)[0][:5]==['本次策略','2025-01-06','84017.60','0.00','84017.60']
    assert report['result']['metrics']['total_return']=='-0.15982400'
    assert '即使期末空仓，模型现金也不是实际账户资金' in terminal_section(report)


def test_late_terminal_price_has_visible_stale_symbol_and_keeps_prior_mark(tmp_path):
    _,report=held_report(tmp_path,late=True);rows=terminal_rows(report)
    assert rows[0]==['本次策略','2025-01-06','900.01','99000.00','99900.01','SH.600000']
    assert rows[2][5]=='SH.600000' and '未标记' in rows[1][5]
    assert '不证明价格真实或可成交' in terminal_section(report)


@pytest.mark.parametrize('missing',['balances','stale','empty_curve'])
def test_old_missing_fields_are_not_assumed_zero_or_liquidated(tmp_path,missing):
    _,report=held_report(tmp_path)
    if missing=='balances':
        for key in ('cash','market_value'):report['result']['equity_curve'][-1].pop(key)
    elif missing=='stale':report['result']['equity_curve'][-1].pop('stale_valuations')
    else:report['result']['equity_curve']=[]
    report['result_sha256']=digest({k:v for k,v in report.items() if k!='result_sha256'})
    original=deepcopy(report);row=terminal_rows(report)[0]
    if missing=='balances':assert row[2:5]==['未记录','未记录','109800.01']
    elif missing=='stale':assert row[5]=='未记录'
    else:assert row[1:]==['未记录']*5
    assert report==original


def test_terminal_render_escapes_values_and_preserves_result_and_saved_file(tmp_path):
    values,report=held_report(tmp_path);saved=Path(values['output']).read_bytes()
    report['result']['equity_curve'][-1]['stale_valuations']=['<script>owned-fixture</script>']
    report['result_sha256']=digest({k:v for k,v in report.items() if k!='result_sha256'})
    original=deepcopy(report);section=terminal_section(report)
    assert '&lt;script&gt;' in section and '<script>' not in section
    assert report==original and Path(values['output']).read_bytes()==saved
    assert not report['license_authorized'] and not report['live_enabled'] and report['effective_forward_days']==0
