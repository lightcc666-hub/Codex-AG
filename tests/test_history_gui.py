import importlib.util,json
from pathlib import Path
import pytest
from apps.api.history_research_ui import HistoryFlow,compute,FILES
from test_user_history import history_inputs

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('history_gui',ROOT/'scripts/history-research-gui.py')
gui=importlib.util.module_from_spec(spec);spec.loader.exec_module(gui)


def form(tmp_path):
    values,rights=history_inputs();data={}
    for key,value in zip(('sample','reference','license','declaration','permission'),[*values,rights]):
        path=tmp_path/(key+'.json');path.write_bytes(json.dumps(value).encode() if isinstance(value,dict) else value);data[key]=str(path)
    return {**data,'output':str(tmp_path/'中文报告.html'),'name':'人工GUI历史样例','strategy':'equal_weight','initial_cash':'100000.00','holding_days':5,'confirmed':True}

class Variable:
    def __init__(self,value):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value
class Root:
    def __init__(self):self.destroyed=False;self.callbacks=[]
    def after(self,_,callback):self.callbacks.append(callback)
    def destroy(self):self.destroyed=True
class ImmediateThread:
    def __init__(self,*,target,daemon):self.target=target
    def start(self):self.target()


def window(values,monkeypatch):
    import queue
    w=gui.HistoryWindow.__new__(gui.HistoryWindow)
    w.root=Root();w.flow=HistoryFlow();w.messages=queue.Queue();w.closed=False
    w.variables={k:Variable(str(v)) for k,v in values.items() if k!='confirmed'}
    w.variables['strategy']=Variable('代码排序选股、等额分配');w.confirmed=Variable(True);w.status=Variable('');w.states=[]
    w.set_busy=lambda value:w.states.append(value)
    monkeypatch.setattr(gui.threading,'Thread',ImmediateThread)
    return w


def test_file_choice_to_report_actual_engine_without_window(tmp_path,monkeypatch):
    from tkinter import filedialog
    values=form(tmp_path);w=window(values,monkeypatch)
    monkeypatch.setattr(filedialog,'askopenfilename',lambda **_:values['sample'])
    w.select('sample');assert w.variables['sample'].get()==values['sample']
    w.changed();assert not w.confirmed.get()
    w.start();assert w.flow.active is None and not Path(values['output']).exists()
    w.confirmed.set(True);w.start();w.start() # duplicate is ignored while pending
    assert w.states==[True] and not Path(values['output']).exists()
    w.poll();assert Path(values['output']).is_file()
    assert '报告已保存' in w.status.get() and not w.confirmed.get()
    before=Path(values['output']).read_bytes();w.confirmed.set(True);w.start()
    assert '已存在' in w.status.get() and Path(values['output']).read_bytes()==before


@pytest.mark.parametrize('action',['cancel','close'])
def test_cancel_or_close_never_exports(tmp_path,monkeypatch,action):
    values=form(tmp_path);w=window(values,monkeypatch);w.start()
    getattr(w,action)();w.poll()
    assert not Path(values['output']).exists()
    if action=='close':assert w.root.destroyed
    else:assert w.flow.active is None and '取消' in w.status.get()


def test_error_then_new_confirmed_retry(tmp_path,monkeypatch):
    values=form(tmp_path);rights=Path(values['permission']);correct=rights.read_bytes();rights.write_text('{}')
    w=window(values,monkeypatch);w.start();w.poll()
    assert w.flow.active is None and '格式不正确' in w.status.get()
    assert not Path(values['output']).exists() and not w.confirmed.get()
    rights.write_bytes(correct);w.confirmed.set(True);w.start();w.poll()
    assert Path(values['output']).exists()


def test_output_race_is_exclusive(tmp_path):
    values=form(tmp_path);flow=HistoryFlow();prepared=flow.begin(values);result=compute(prepared)
    Path(values['output']).write_text('preexisting user file')
    with pytest.raises(FileExistsError):flow.finish(prepared,result)
    assert Path(values['output']).read_text()=='preexisting user file' and flow.active is None


def test_real_background_thread_cancel_discards_result(tmp_path,monkeypatch):
    import threading
    real_thread=threading.Thread;started=threading.Event();release=threading.Event();main_id=threading.get_ident()
    values=form(tmp_path);w=window(values,monkeypatch)
    monkeypatch.setattr(gui.threading,'Thread',real_thread)
    def delayed(prepared):
        assert threading.get_ident()!=main_id
        started.set();assert release.wait(5)
        return compute(prepared)
    monkeypatch.setattr(gui,'compute',delayed)
    w.start();assert started.wait(5);w.cancel();release.set()
    packet=w.messages.get(timeout=10);w.messages.put(packet);w.poll()
    assert not Path(values['output']).exists() and w.flow.active is None
