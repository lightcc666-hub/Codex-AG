"""Actual offline engine + desktop handlers, without Tk windows or a browser."""
import io
import json
from pathlib import Path

import pytest

from apps.api.history_research_ui import HistoryFlow,compute,example_summary
from test_history_gui import window,gui


def make_window(monkeypatch):
    values={k:'/not-selected/'+k for k in ('sample','reference','license','declaration','permission')}
    values.update(name='保留我的历史参数',strategy='cash',initial_cash='12345.00',holding_days='3',
                  output='/not-selected/history.html',confirmed=False)
    w=window(values,monkeypatch);w.confirmed.set(False)
    return w


def dialogs(monkeypatch, output, answer=True):
    from tkinter import filedialog,messagebox
    calls=[]
    monkeypatch.setattr(filedialog,'asksaveasfilename',lambda **_:str(output) if output else '')
    def ask(title,message,**kwargs):
        calls.append((title,message,kwargs));return answer
    monkeypatch.setattr(messagebox,'askyesno',ask)
    return calls


def test_fixed_preview_is_not_consent_and_matches_actual_report_parameters(tmp_path):
    f=HistoryFlow();p=f.preview_example(tmp_path/'合成示范.html')
    with pytest.raises(ValueError,match='CONFIRMATION_REQUIRED'):compute(p)
    with pytest.raises(ValueError,match='CONFIRMATION_REQUIRED'):f.confirm_example(p,False)
    assert not p.output.exists()
    prepared=f.confirm_example(p,True);result=compute(prepared)
    c=result['configuration'];text=example_summary(p)
    assert c['initial_cash']=='100000.00' and c['holding_days']==5 and c['strategy']=='equal_weight'
    for field in ('initial_cash','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation'):
        assert str(c[field]) in text
    assert '未计过户费' in text and '主表单' in text
    assert result['mode']=='OFFLINE_SYNTHETIC_RESEARCH' and result['synthetic'] is True
    assert result['effective_forward_days']==0 and result['live_enabled'] is False and result['account_created'] is False
    assert result['license_authorized'] is False and result['fee_policy']['version']=='legacy_fixed_v1'
    assert len(result['result']['equity_curve'])==80
    receipt=f.finish(prepared,result)
    assert receipt['status']=='COMPLETED' and p.output.is_file()


def test_button_confirmation_to_actual_html_preserves_user_form_and_no_auto_browser(tmp_path,monkeypatch):
    w=make_window(monkeypatch);before={k:v.get() for k,v in w.variables.items()};output=tmp_path/'首次演示.html'
    calls=dialogs(monkeypatch,output)
    monkeypatch.setattr(gui,'open_completed_report',lambda *_:pytest.fail('automatic browser opening'))
    w.start_example();w.start_example()
    assert len(calls)==1 and calls[0][2]['default']=='no'
    assert '100000.00' in calls[0][1] and str(output) in calls[0][1]
    assert w.states==[True] and not output.exists()
    w.poll()
    assert output.exists() and '报告已保存' in w.status.get()
    html=output.read_text()
    assert '自编合成' in html and '事后全日成交量' in html
    fees=html.split('<h2>费用模型</h2>')[1].split('<h2>阅读收益前')[0]
    assert 'legacy_fixed_v1' in fees and '过户费处理' in fees and '<td>未建模</td>' in fees
    assert {k:v.get() for k,v in w.variables.items()}==before
    assert w.confirmed.get() is False and w.completed['path']==str(output)


def test_dialog_cancels_do_not_compute_or_write_and_retry_works(tmp_path,monkeypatch):
    w=make_window(monkeypatch);output=tmp_path/'取消后重试.html'
    calls=dialogs(monkeypatch,None);w.start_example()
    assert not calls and not w.states and w.flow.active is None
    dialogs(monkeypatch,output,False);w.start_example()
    assert not output.exists() and not w.states and w.flow.active is None
    assert '未计算' in w.status.get()
    dialogs(monkeypatch,output);w.start_example();w.poll()
    assert output.exists()


def test_close_during_confirmation_does_not_touch_destroyed_widgets(tmp_path,monkeypatch):
    from tkinter import messagebox
    w=make_window(monkeypatch);output=tmp_path/'关闭窗口.html';dialogs(monkeypatch,output)
    def close_in_dialog(*a,**kw):
        w.close()
        w.status.set=lambda *_:pytest.fail('write to destroyed widget')
        return True
    monkeypatch.setattr(messagebox,'askyesno',close_in_dialog)
    w.start_example()
    assert w.flow.active is None and not output.exists() and not w.states


@pytest.mark.parametrize('action',['cancel','close'])
def test_pending_example_cancel_or_close_discards_result(tmp_path,monkeypatch,action):
    w=make_window(monkeypatch);output=tmp_path/'不应保存.html';dialogs(monkeypatch,output)
    w.start_example();getattr(w,action)();w.poll()
    assert not output.exists()


def test_existing_output_and_race_never_overwrite(tmp_path,monkeypatch):
    w=make_window(monkeypatch);output=tmp_path/'既有报告.html';output.write_text('KEEP')
    calls=dialogs(monkeypatch,output);w.start_example()
    assert not calls and '已存在' in w.status.get() and output.read_text()=='KEEP'
    output=tmp_path/'并发占位.html';dialogs(monkeypatch,output);w.start_example();output.write_text('OTHER WRITER')
    w.poll();assert output.read_text()=='OTHER WRITER' and '已存在' in w.status.get() and w.flow.active is None


def test_failed_thread_can_retry_same_new_path(tmp_path,monkeypatch):
    w=make_window(monkeypatch);output=tmp_path/'线程重试.html';dialogs(monkeypatch,output)
    good=gui.threading.Thread
    class FailedThread:
        def __init__(self,**kwargs):pass
        def start(self):raise RuntimeError('PRIVATE_PATH')
    monkeypatch.setattr(gui.threading,'Thread',FailedThread)
    w.start_example()
    assert w.flow.active is None and not output.exists() and 'PRIVATE_PATH' not in w.status.get()
    monkeypatch.setattr(gui.threading,'Thread',good);w.start_example();w.poll();assert output.exists()


def test_preview_freezes_bundle_and_stale_confirmation_cannot_replace_new_task(tmp_path,monkeypatch):
    f=HistoryFlow();old=f.preview_example(tmp_path/'old.html');f.failed(old)
    current=f.preview_example(tmp_path/'new.html')
    with pytest.raises(ValueError,match='STALE'):f.confirm_example(old,True)
    f.failed(old);assert f.active==current.token
    original=Path.open
    def refuse_bundle(path,*a,**kw):
        if 'examples/offline-research' in str(path):pytest.fail('bundle reread after preview')
        return original(path,*a,**kw)
    monkeypatch.setattr(Path,'open',refuse_bundle)
    p=f.confirm_example(current,True);f.finish(p,compute(p));assert p.output.is_file()


def test_missing_bundle_and_corrupt_declaration_fail_closed_then_retry(tmp_path,monkeypatch):
    w=make_window(monkeypatch);output=tmp_path/'恢复后演示.html';calls=dialogs(monkeypatch,output)
    original=Path.open
    def missing(path,*a,**kw):
        if str(path).endswith('examples/offline-research/license.txt'):raise OSError('SECRET_LOCAL_PATH')
        return original(path,*a,**kw)
    monkeypatch.setattr(Path,'open',missing);w.start_example()
    assert not calls and not output.exists() and w.flow.active is None
    assert '附带样例缺失' in w.status.get() and 'SECRET_LOCAL_PATH' not in w.status.get()
    def corrupt(path,*a,**kw):
        if str(path).endswith('examples/offline-research/declaration.json'):
            with original(path,*a,**kw) as h:value=json.load(h)
            value['synthetic']=False
            return io.BytesIO(json.dumps(value).encode())
        return original(path,*a,**kw)
    monkeypatch.setattr(Path,'open',corrupt);w.start_example();w.poll()
    assert not output.exists() and w.flow.active is None
    monkeypatch.setattr(Path,'open',original);w.start_example();w.poll();assert output.exists()
