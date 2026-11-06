"""Report opening always uses injected openers; never launches a browser."""
import hashlib
from pathlib import Path
import pytest
from apps.api.history_research_ui import open_completed_report,error_message
from apps.api.sample_inspection import SampleCheckFailed,sample_error_message


def receipt(path):
    return {'status':'COMPLETED','path':str(path),'sha256':hashlib.sha256(path.read_bytes()).hexdigest()}


def test_open_is_explicit_exact_local_uri(tmp_path):
    path=tmp_path/'研究 # ? %.html';path.write_text('<!doctype html><p>synthetic test</p>')
    calls=[];record=receipt(path)
    assert calls==[]
    open_completed_report(record,opener=lambda uri:calls.append(uri) or True)
    assert calls==[path.as_uri()] and calls[0].startswith('file:///')
    assert '%23' in calls[0] and '%3F' in calls[0]

@pytest.mark.parametrize('case',['changed','deleted','symlink','relative','suffix','cancelled','oversize'])
def test_unusable_report_never_reaches_opener(tmp_path,case):
    path=tmp_path/'report.html';path.write_text('original');record=receipt(path);calls=[]
    if case=='changed':path.write_text('modified')
    if case=='deleted':path.unlink()
    if case=='symlink':
        target=tmp_path/'copy.html';target.write_text('original');path.unlink();path.symlink_to(target)
    if case=='relative':record['path']='relative.html'
    if case=='suffix':record['path']=str(tmp_path/'report.txt')
    if case=='cancelled':record['status']='CANCELLED'
    if case=='oversize':
        with path.open('wb') as handle:handle.truncate(32*1024*1024+1)
    with pytest.raises((ValueError,OSError)):
        open_completed_report(record,opener=lambda uri:calls.append(uri) or True)
    assert calls==[]


def test_failed_opener_is_explicit_failure(tmp_path):
    path=tmp_path/'report.html';path.write_text('original');record=receipt(path)
    with pytest.raises(ValueError,match='REPORT_OPEN_FAILED'):open_completed_report(record,opener=lambda _:False)
    assert path.read_text()=='original'


def test_diagnostics_bounded_and_original_data_filtered():
    errors=['MISSING_FIELDS','MISSING_FIELDS','/private/SECRET','token=SECRET','<script>SECRET</script>',42,None]+['CODE_'+str(n) for n in range(50)]
    error=SampleCheckFailed(errors)
    assert str(error)=='OFFLINE_SAMPLE_REJECTED' and len(error.codes)<=20
    assert len(set(error.codes))==len(error.codes)
    message=error_message(error)
    assert all(secret not in message for secret in ['/private/SECRET','token=SECRET','<script>'])
    assert 'CSV' in sample_error_message(SampleCheckFailed(['MISSING_FIELDS']))

@pytest.mark.parametrize('transition',['changed','start','close'])
def test_fake_window_never_auto_opens_and_revokes_receipt(tmp_path,monkeypatch,transition):
    from types import SimpleNamespace
    from test_history_gui import form
    from test_independent_history_gui import fake_window
    from apps.api.history_research_ui import compute
    values=form(tmp_path);module,window=fake_window(values)
    window.completed=None;window.root=SimpleNamespace(after=lambda *args:None,destroy=lambda:None)
    opened=[]
    monkeypatch.setattr(module,'open_completed_report',lambda record:open_completed_report(record,opener=lambda uri:opened.append(uri) or True))
    prepared=window.flow.begin(values);result=compute(prepared)
    window.messages.put((prepared,result,None));window.poll()
    assert window.completed['sha256']==hashlib.sha256(prepared.output.read_bytes()).hexdigest()
    assert opened==[]
    window.open_report();assert opened==[prepared.output.as_uri()]
    getattr(window,transition)()
    assert window.completed is None
    window.open_report();assert len(opened)==1
