"""Desktop handlers with fake clipboard/opener; no real GUI or browser access."""
import hashlib
from pathlib import Path

import pytest

from apps.api.history_research_ui import open_completed_report
from test_desktop_example import make_window,dialogs,gui
from test_history_gui import Variable


class Button:
    def __init__(self):self.state='disabled'
    def configure(self,**kwargs):self.state=kwargs.get('state',self.state)


def prepared_window(monkeypatch):
    w=make_window(monkeypatch)
    w.report_path=Variable('');w.last_saved_path='';w.copy_button=Button();w.clipboard_calls=[]
    w.root.clipboard_clear=lambda:w.clipboard_calls.append(('clear',None))
    w.root.clipboard_append=lambda value:w.clipboard_calls.append(('append',value))
    return w


def test_actual_example_open_failure_keeps_visible_copyable_path(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);output=tmp_path/'研究 报告 #1.html';dialogs(monkeypatch,output)
    requests=[]
    monkeypatch.setattr(gui,'open_completed_report',lambda r:open_completed_report(r,opener=lambda uri:requests.append(uri) or False))
    w.start_example();w.poll()
    before=output.read_bytes();w.open_report()
    # Previously only status held this path, and open failure erased it.
    assert w.report_path.get()==str(output)
    assert w.copy_button.state=='normal' and requests==[output.as_uri()]
    assert '未确认' in w.status.get() and w.clipboard_calls==[]
    w.copy_report_path()
    assert w.clipboard_calls==[('clear',None),('append',str(output))]
    assert output.read_bytes()==before and w.variables['output'].get()=='/not-selected/history.html'


def retain(w,path):
    path.write_text('<p>self-authored report location test</p>')
    receipt={'status':'COMPLETED','path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}
    w.completed=receipt;w.remember_report(receipt)
    return receipt


def test_editing_inputs_revokes_opening_but_does_not_lose_saved_location(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);output=tmp_path/'保留 位置.html';retain(w,output)
    calls=[]
    monkeypatch.setattr(gui,'open_completed_report',lambda r:open_completed_report(r,opener=lambda uri:calls.append(uri) or True))
    w.changed();assert w.completed is None
    w.open_report();assert not calls and '资格已失效' in w.status.get()
    w.copy_report_path()
    assert w.clipboard_calls[-1]==('append',str(output)) and w.completed is None
    assert w.report_path.get()==str(output)


def test_cancelled_example_keeps_last_successful_location(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);old=tmp_path/'已有结果.html';retain(w,old)
    new=tmp_path/'未保存.html';dialogs(monkeypatch,new,False);w.start_example()
    assert w.report_path.get()==str(old) and w.last_saved_path==str(old) and not new.exists()


@pytest.mark.parametrize('fault,expected',[('changed','内容或类型已变化'),('missing','找不到'),('blocked','读取文件或调用系统浏览器失败')])
def test_open_errors_preserve_location_without_claiming_display(tmp_path,monkeypatch,fault,expected):
    w=prepared_window(monkeypatch);output=tmp_path/'原报告.html';receipt=retain(w,output);opened=[]
    if fault=='changed':output.write_text('SELF_AUTHORED_CHANGED')
    if fault=='missing':
        original_stat=Path.stat
        def missing(path,*args,**kwargs):
            if path==output and kwargs.get('follow_symlinks',True):raise FileNotFoundError('SELF_AUTHORED_MISSING_SIMULATION')
            return original_stat(path,*args,**kwargs)
        monkeypatch.setattr(Path,'stat',missing)
    def open_it(r):
        if fault=='blocked':raise OSError('PRIVATE_INTERNAL_ERROR')
        return open_completed_report(r,opener=lambda uri:opened.append(uri) or True)
    monkeypatch.setattr(gui,'open_completed_report',open_it);w.open_report()
    assert expected in w.status.get() and 'PRIVATE_INTERNAL_ERROR' not in w.status.get()
    assert w.report_path.get()==str(output) and not opened and not w.clipboard_calls


def test_opener_success_is_only_a_request_not_proof_of_display(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);output=tmp_path/'成功请求.html';retain(w,output);opened=[]
    monkeypatch.setattr(gui,'open_completed_report',lambda r:open_completed_report(r,opener=lambda uri:opened.append(uri) or True))
    w.open_report()
    assert opened==[output.as_uri()] and '已请求系统打开' in w.status.get() and '本机确认' in w.status.get()
    assert w.report_path.get()==str(output) and w.clipboard_calls==[]


def test_clipboard_error_keeps_selectable_path_and_does_not_open_file(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);output=tmp_path/'复制失败.html';retain(w,output)
    monkeypatch.setattr(gui,'open_completed_report',lambda *_:pytest.fail('copy attempted to open browser'))
    def denied(_):raise RuntimeError('SECRET_CLIPBOARD_DETAIL')
    w.root.clipboard_append=denied;w.copy_report_path()
    assert '未能复制' in w.status.get() and '手动选择' in w.status.get() and 'SECRET' not in w.status.get()
    assert w.report_path.get()==str(output) and output.is_file()


def test_copy_requires_successful_output_and_closed_window_is_inert(tmp_path,monkeypatch):
    w=prepared_window(monkeypatch);w.copy_report_path()
    assert '先成功生成' in w.status.get() and not w.clipboard_calls
    retain(w,tmp_path/'关闭前.html');w.close()
    w.copy_report_path();w.open_report();assert not w.clipboard_calls
