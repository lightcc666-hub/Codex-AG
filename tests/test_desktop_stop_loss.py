"""Self-authored three-session history-format fixtures; no market data or Tk window."""
import html
import json
import re
from decimal import Decimal
from pathlib import Path

import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,compute,example_summary
from test_history_gui import form,window
from test_reference_data import reference_payload


def small_form(tmp_path):
    values=form(tmp_path)
    source=json.loads(Path(values['sample']).read_bytes())
    dates=sorted({r['date'] for r in source})[:3]
    rows=[r for r in source if r['symbol']=='SH.600000' and r['date'] in dates]
    assert len(rows)==3
    for row,opening,closing in zip(rows,('10','10','8.4'),('10','9','8.4')):
        row.update(open=opening,high=str(max(Decimal(opening),Decimal(closing))),
                   low=str(min(Decimal(opening),Decimal(closing))),close=closing,
                   volume=1000000,amount=str(Decimal(closing)*1000000),
                   trade_status='TRADING',company_action='NONE',price_type='raw')
    reference=reference_payload({'rows':rows})
    reference.update(synthetic=False,provenance='manual_declaration',license='Self-authored artificial history-format test only')
    Path(values['sample']).write_text(json.dumps(rows))
    Path(values['reference']).write_text(json.dumps(reference))
    bind_sample(values)
    declaration=json.loads(Path(values['declaration']).read_text())
    declaration['reference_sha256']=digest(Path(values['reference']).read_bytes())
    Path(values['declaration']).write_text(json.dumps(declaration))
    values.update(holding_days=252,commission_rate='0',minimum_commission='0')
    return values


def bind_sample(values):
    path=Path(values['declaration']);declaration=json.loads(path.read_text())
    declaration['sample_sha256']=digest(Path(values['sample']).read_bytes())
    path.write_text(json.dumps(declaration))


def read_report(path):
    return json.loads(html.unescape(re.search(r'<pre>(.*?)</pre>',Path(path).read_text(),re.S).group(1)))


@pytest.mark.parametrize('stop_loss,sides,cash,quantity',[
    ('0.08',['BUY','SELL'],'84017.60',0),
    ('0',['BUY'],'900.01',9900),
])
def test_desktop_value_reaches_engine_and_report_with_hand_cash(tmp_path,monkeypatch,stop_loss,sides,cash,quantity):
    values=small_form(tmp_path);values['stop_loss']=stop_loss
    w=window(values,monkeypatch);w.start();w.poll()
    assert Path(values['output']).exists(),w.status.get()
    report=read_report(values['output'])
    assert report['configuration']['stop_loss']==stop_loss
    trades=report['result']['trades'];assert [t['side'] for t in trades]==sides
    # Existing fill rule rounds the slipped price HALF_UP to cents first:
    # day 2: 10*1.0005 -> 10.01; 9,900*10.01=99,099.00; transfer0.99.
    # day 3: 8.4*0.9995 -> 8.40; 9,900*8.40=83,160.00; tax41.58+transfer0.83.
    assert trades[0]['quantity']==9900 and trades[0]['price']=='10.01' and trades[0]['cash_after']=='900.01'
    last=report['result']['equity_curve'][-1]
    assert last['cash']==cash and sum(p['quantity'] for p in last['positions'])==quantity
    if stop_loss!='0':
        assert trades[1]['price']=='8.40' and trades[1]['fee']=='42.41'
        assert trades[1]['reason']=='stop_loss'
        assert trades[1]['decision_date']==trades[0]['date']<trades[1]['date']
    assert report['effective_forward_days']==0 and not report['license_authorized'] and not report['live_enabled']


@pytest.mark.parametrize('bad',['-0.1','1.01','8%','nan','1e-2'])
def test_invalid_stop_loss_no_report_and_corrected_confirmed_retry(tmp_path,monkeypatch,bad):
    values=small_form(tmp_path);values['stop_loss']=bad;w=window(values,monkeypatch)
    w.start();w.poll()
    assert not Path(values['output']).exists() and w.flow.active is None
    assert ('止损' in w.status.get() or '十进制' in w.status.get()) and not w.confirmed.get()
    w.variables['stop_loss'].set('0');w.changed();w.start()
    assert not Path(values['output']).exists() # New parameters still need confirmation.
    w.confirmed.set(True);w.start();w.poll()
    assert read_report(values['output'])['configuration']['stop_loss']=='0'


def test_stop_disabled_does_not_remove_company_action_guard(tmp_path,monkeypatch):
    values=small_form(tmp_path);values['stop_loss']='0'
    path=Path(values['sample']);rows=json.loads(path.read_text());rows[1]['company_action']='DIVIDEND'
    path.write_text(json.dumps(rows));bind_sample(values)
    w=window(values,monkeypatch);w.start();w.poll()
    assert not Path(values['output']).exists() and w.flow.active is None
    assert '公司行为' in w.status.get()


def test_cancel_and_fixed_example_defaults_remain_separate(tmp_path,monkeypatch):
    values=small_form(tmp_path);values['stop_loss']='0';w=window(values,monkeypatch)
    w.start();w.cancel();w.poll();assert not Path(values['output']).exists()
    flow=HistoryFlow();preview=flow.preview_example(tmp_path/'fixed-example.html')
    assert preview.config['stop_loss']=='0.08' and '止损' in example_summary(preview)
    with pytest.raises(ValueError,match='CONFIRMATION_REQUIRED'):compute(preview)
    flow.failed(preview)


def test_older_form_keeps_existing_engine_default(tmp_path):
    values=small_form(tmp_path);prepared=HistoryFlow().begin(values)
    assert prepared.config['stop_loss']=='0.08'
