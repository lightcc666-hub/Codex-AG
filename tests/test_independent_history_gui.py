"""Controller and fake widgets only: no Tk window/browser/native GUI."""
import importlib.util,json,queue
from pathlib import Path
import pytest
from apps.api.history_research_ui import HistoryFlow,compute,error_message
from test_user_history import history_inputs
ROOT=Path(__file__).resolve().parents[1]

@pytest.fixture
def values(tmp_path):
    data,rights=history_inputs();result={}
    for name,content in zip(('sample','reference','license','declaration','permission'),[*data,rights]):
        path=tmp_path/name;path.write_bytes(json.dumps(content).encode() if isinstance(content,dict) else content);result[name]=str(path)
    return {**result,'output':str(tmp_path/'out.html'),'name':'人工 GUI 测试','strategy':'equal_weight','initial_cash':'100000.00','holding_days':5,'confirmed':True}


def test_cancelled_compute_never_publishes_and_retry_allowed(values):
    flow=HistoryFlow();prepared=flow.begin(values);result=compute(prepared);flow.cancel()
    assert flow.finish(prepared,result)['status']=='CANCELLED'
    assert not prepared.output.exists() and flow.active is None
    retry=flow.begin(values);assert retry.token!=prepared.token
    flow.finish(retry,compute(retry));assert retry.output.exists()


def test_changed_source_after_begin_does_not_replace_captured_input(values):
    flow=HistoryFlow();prepared=flow.begin(values)
    Path(values['sample']).write_text('invalid replacement')
    assert compute(prepared)['schema_version']=='offline-user-history-research-v1'
    flow.cancel();flow.finish(prepared,{})


def test_old_result_does_not_clear_new_active_request(values):
    flow=HistoryFlow();old=flow.begin(values);flow.failed(old);new=flow.begin(values)
    with pytest.raises(ValueError,match='STALE'):flow.finish(old,{})
    assert flow.active==new.token
    flow.failed(old);assert flow.active==new.token
    flow.cancel();flow.finish(new,{})


def test_output_created_during_compute_preserved(values):
    flow=HistoryFlow();prepared=flow.begin(values);result=compute(prepared)
    prepared.output.write_text('KEEP')
    with pytest.raises(FileExistsError):flow.finish(prepared,result)
    assert prepared.output.read_text()=='KEEP' and flow.active is None


def test_no_consent_and_sensitive_errors_fail_closed(values):
    flow=HistoryFlow()
    with pytest.raises(ValueError,match='PERMISSION_REQUIRED'):flow.begin({**values,'confirmed':False})
    assert flow.active is None
    assert 'SECRET_MARKER' not in error_message(OSError('SECRET_MARKER'))
    assert 'SECRET_MARKER' not in error_message(ValueError('SECRET_MARKER'))

class Var:
    def __init__(self,value):self.value=value
    def get(self):return self.value
    def set(self,value):self.value=value


def fake_window(values):
    spec=importlib.util.spec_from_file_location('independent_history_window',ROOT/'scripts/history-research-gui.py')
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    window=module.HistoryWindow.__new__(module.HistoryWindow)
    window.flow=HistoryFlow();window.closed=False;window.messages=queue.Queue()
    window.variables={k:Var(str(v)) for k,v in values.items() if k!='confirmed'}
    window.variables['strategy']=Var('代码排序选股、等额分配');window.confirmed=Var(True);window.status=Var('')
    window.busy=[];window.set_busy=window.busy.append
    return module,window


def test_thread_start_failure_restores_retry_state(values,monkeypatch):
    module,window=fake_window(values)
    starts=[]
    class FailedThread:
        def __init__(self,**kwargs):pass
        def start(self):
            starts.append(True)
            raise RuntimeError('synthetic thread creation failure')
    monkeypatch.setattr(module.threading,'Thread',FailedThread)
    window.start()
    assert starts==[True] and window.busy==[True,False]
    assert window.flow.active is None
    assert not window.confirmed.get() and not Path(values['output']).exists()
    assert 'synthetic thread creation failure' not in window.status.get()


def test_close_discards_already_queued_success(values):
    module,window=fake_window(values)
    prepared=window.flow.begin(values);result=compute(prepared)
    window.messages.put((prepared,result,None))
    class Root:
        destroyed=False
        def destroy(self):self.destroyed=True
        def after(self,*a):pytest.fail('closed window rescheduled')
    window.root=Root();window.close();window.poll()
    assert window.root.destroyed and not Path(values['output']).exists()


def test_input_size_rejected_before_becoming_active(values):
    sample=Path(values['sample'])
    with sample.open('wb') as handle:handle.truncate(5*1024*1024+1)
    flow=HistoryFlow()
    with pytest.raises(ValueError,match='INPUT_SIZE'):flow.begin(values)
    assert flow.active is None and not Path(values['output']).exists()


def test_poll_computation_error_allows_reconfirm_retry(values):
    module,window=fake_window(values)
    prepared=window.flow.begin(values)
    window.messages.put((prepared,None,OSError('SECRET_PATH_OR_TOKEN')))
    class Root:
        def after(self,*args):pass
    window.root=Root();window.poll()
    assert window.flow.active is None and window.busy[-1] is False
    assert window.confirmed.get() is False and 'SECRET_PATH_OR_TOKEN' not in window.status.get()
    assert not Path(values['output']).exists()
    retried=window.flow.begin(values);window.flow.cancel();window.flow.finish(retried,{})
