"""Artificial three-stock selection oracles through the actual desktop controller."""
import json
from pathlib import Path

import pytest

from apps.api.core import digest
from apps.api.history_research_ui import HistoryFlow,example_summary
from test_desktop_stop_loss import read_report
from test_history_gui import form,window,Variable,gui
from test_reference_data import reference_payload


def three_stock_form(tmp_path):
    values=form(tmp_path)
    source=json.loads(Path(values['sample']).read_bytes())
    days=sorted({r['date'] for r in source})[:3]
    rows=[r for r in source if r['date'] in days]
    assert len(rows)==9
    for row in rows:
        price='11' if row['symbol']=='SZ.000001' and row['date']==days[-1] else '10'
        row.update(open=price,high=price,low=price,close=price,volume=1000000,
                   amount=str(int(price)*1000000),trade_status='TRADING',company_action='NONE',price_type='raw')
    ref=reference_payload({'rows':rows})
    ref.update(synthetic=False,provenance='manual_declaration',license='Self-authored artificial selection example')
    Path(values['sample']).write_text(json.dumps(rows))
    Path(values['reference']).write_text(json.dumps(ref))
    path=Path(values['declaration']);declaration=json.loads(path.read_text())
    declaration.update(sample_sha256=digest(Path(values['sample']).read_bytes()),
                       reference_sha256=digest(Path(values['reference']).read_bytes()))
    path.write_text(json.dumps(declaration))
    values.update(holding_days=252,stop_loss='0',commission_rate='0',minimum_commission='0')
    return values


def test_default_two_is_not_whole_pool_and_report_says_so(tmp_path,monkeypatch):
    values=three_stock_form(tmp_path)
    w=window(values,monkeypatch);w.start();w.poll()
    report=read_report(values['output']);text=Path(values['output']).read_text().split('<details>')[0]
    assert report['configuration']['top_n']==2
    trades=report['result']['trades']
    assert [(t['symbol'],t['quantity']) for t in trades]==[('SH.600000',4900),('SH.600036',4900)]
    # 2*(4,900*10.01 + 0.49 transfer fee) = 98,098.98; flat close marks10.
    assert report['result']['equity_curve'][-1]['cash']=='1901.02'
    assert report['result']['metrics']['final_equity']=='99901.02'
    assert '每次选股最多 2 只' in text and '全股票池买入持有' in text
    assert '同配置等额选股对照' in text and '同股票池等权对照' not in text


def test_explicit_three_reaches_engine_and_report_with_hand_cash(tmp_path,monkeypatch):
    values=three_stock_form(tmp_path);values['top_n']=3
    w=window(values,monkeypatch);w.start();w.poll()
    assert Path(values['output']).exists(),w.status.get()
    report=read_report(values['output']);trades=report['result']['trades']
    assert report['configuration']['top_n']==3
    assert [(t['symbol'],t['quantity'],t['price'],t['fee']) for t in trades]==[
        ('SH.600000',3300,'10.01','0.33'),('SH.600036',3300,'10.01','0.33'),('SZ.000001',3300,'10.01','0.33')]
    # 100000 - 3*(3300*10.01 + 0.33) = 900.01; last close10,10,11.
    assert report['result']['equity_curve'][-1]['cash']=='900.01'
    assert report['result']['metrics']['final_equity']=='103200.01'
    assert report['result']==report['equal_weight_baseline']
    assert report['cash_baseline']['metrics']['final_equity']=='100000.00'
    assert report['effective_forward_days']==0 and not report['live_enabled'] and not report['license_authorized']
    visible=Path(values['output']).read_text().split('<details>')[0]
    assert '每次选股最多 3 只' in visible and '不是总持仓数量上限' in visible


@pytest.mark.parametrize('bad',['0','101','2.5','1e2'])
def test_invalid_count_rejected_before_run_and_can_correct(tmp_path,monkeypatch,bad):
    values=three_stock_form(tmp_path);values['top_n']=bad
    w=window(values,monkeypatch);w.start();w.poll()
    assert not Path(values['output']).exists() and w.flow.active is None
    assert '选股' in w.status.get() and '整数' in w.status.get()
    w.variables['top_n'].set('3');w.changed();w.start()
    assert not Path(values['output']).exists() # Parameter edits need fresh confirmation.
    w.confirmed.set(True);w.start();w.poll()
    assert read_report(values['output'])['configuration']['top_n']==3


def test_cash_stays_cash_but_comparison_uses_explicit_count(tmp_path,monkeypatch):
    values=three_stock_form(tmp_path);values['top_n']=3
    w=window(values,monkeypatch);w.variables['strategy']=Variable('现金对照');w.start();w.poll()
    report=read_report(values['output'])
    assert not report['result']['trades'] and report['result']['metrics']['final_equity']=='100000.00'
    assert report['equal_weight_baseline']['metrics']['final_equity']=='103200.01'


def test_cancel_and_example_keep_fixed_selection_and_explicit_consent(tmp_path,monkeypatch):
    values=three_stock_form(tmp_path);values['top_n']=3
    w=window(values,monkeypatch);w.start();w.cancel();w.poll()
    assert not Path(values['output']).exists() and w.flow.active is None
    preview=w.flow.preview_example(tmp_path/'example.html')
    assert preview.permission is None
    assert preview.config['top_n']==2
    assert '每次选股最多 2 只' in example_summary(preview)
    assert '全股票池买入持有' in example_summary(preview)


def test_selection_never_bypasses_company_action_check(tmp_path,monkeypatch):
    values=three_stock_form(tmp_path);values['top_n']=1
    path=Path(values['sample']);rows=json.loads(path.read_text())
    # Even an unselected third security must not evade the existing whole-input guard.
    next(r for r in rows if r['symbol']=='SZ.000001')['company_action']='DIVIDEND'
    path.write_text(json.dumps(rows))
    path=Path(values['declaration']);declaration=json.loads(path.read_text())
    declaration['sample_sha256']=digest(Path(values['sample']).read_bytes());path.write_text(json.dumps(declaration))
    w=window(values,monkeypatch);w.start();w.poll()
    assert not Path(values['output']).exists() and '公司行为' in w.status.get()


def test_actual_form_constructs_selection_entry_and_invalidates_consent(monkeypatch):
    # Real constructor with toolkit doubles; does not create or validate a native window.
    import tkinter as tk
    from tkinter import ttk
    from types import SimpleNamespace
    widgets=[]
    class Var(Variable):
        def __init__(self,value=''):super().__init__(value);self.callbacks=[]
        def trace_add(self,_,callback):self.callbacks.append(callback)
        def set(self,value):
            super().set(value)
            for callback in self.callbacks:callback()
    class Widget:
        def __init__(self,*_,**kw):self.kw=kw;widgets.append(self)
        def pack(self,**_):pass
        def configure(self,**kw):self.kw.update(kw)
    for name in ('Frame','Label','Entry','Button','Combobox','Checkbutton'):
        monkeypatch.setattr(ttk,name,Widget)
    monkeypatch.setattr(tk,'StringVar',Var);monkeypatch.setattr(tk,'BooleanVar',Var)
    monkeypatch.setattr(gui,'ScrollableForm',lambda _:SimpleNamespace(frame=Widget()))
    root=SimpleNamespace(title=lambda *_:None,protocol=lambda *_:None,after=lambda *_:None)
    w=gui.HistoryWindow(root)
    assert w.variables['top_n'].get()=='2'
    assert w.variables['strategy'].get()=='代码排序选股、等额分配'
    assert any(x.kw.get('textvariable') is w.variables['top_n'] for x in widgets)
    w.confirmed.set(True);w.variables['top_n'].set('3')
    assert not w.confirmed.get()
    w.set_busy(True)
    assert all(widget.kw['state']=='disabled' for widget,_ in w.controls)
