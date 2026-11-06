"""Independent synthetic review: mocked process identity, real local receipt IO. No service starts."""
from pathlib import Path
import os
import pytest
from apps.api import workbench_migration_preview as m

def seed(p): (p/'business.sqlite').write_bytes(b'synthetic-not-opened-as-db')

def test_no_secret_file_content_reads(tmp_path,monkeypatch):
    seed(tmp_path); (tmp_path/'credentials.json').write_text('{"token":"synthetic"}')
    opened=[]; original=m.os.open
    def track(path,*a,**k):
        opened.append(Path(path).name);return original(path,*a,**k)
    monkeypatch.setattr(m.os,'open',track);monkeypatch.setattr(m,'process_blockers',lambda root,**kw:[])
    out=m.preview(tmp_path)
    assert 'credentials.json' not in opened, (opened,out['known_credential_files_read'])

def test_no_process_environment_reads(tmp_path,monkeypatch):
    import psutil
    calls=[]
    class Fake:
        pid=os.getpid()+99999;info={'name':'python'}
        def cmdline(self):return ['python','-m','services.worker.main']
        def environ(self):calls.append('secret-env-read');return {'ASHARE_VAR_DIR':str(tmp_path),'ASHARE_WORKER_TOKEN':'synthetic'}
        def cwd(self):return str(tmp_path)
    monkeypatch.setattr(psutil,'process_iter',lambda *a:[Fake()])
    m.process_blockers(tmp_path)
    assert not calls

def test_unreadable_subdirectory_blocks(tmp_path,monkeypatch):
    seed(tmp_path); denied=tmp_path/'private';denied.mkdir();(denied/'unseen').write_text('synthetic')
    original=m.os.scandir
    def scan(path):
        if Path(path)==denied:raise PermissionError('synthetic denied')
        return original(path)
    monkeypatch.setattr(m.os,'scandir',scan);monkeypatch.setattr(m,'process_blockers',lambda root,**kw:[])
    assert m.preview(tmp_path)['status']=='BLOCKED'

def test_clean_preview_does_not_modify_files(tmp_path,monkeypatch):
    seed(tmp_path);(tmp_path/'auth_tokens.json').write_text('synthetic')
    monkeypatch.setattr(m,'process_blockers',lambda root,**kw:[])
    before={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in tmp_path.iterdir()}
    out=m.preview(tmp_path)
    assert out['migration_authorized'] is False and out['changes_applied'] is False
    assert before=={p.name:(p.read_bytes(),p.stat().st_mtime_ns) for p in tmp_path.iterdir()}

import json
import hashlib
from types import SimpleNamespace
from concurrent.futures import ThreadPoolExecutor
import pytest
from fastapi import HTTPException
from apps.api import release_worker_handoff as h
from apps.api.workbench_writer import RuntimeWriter

@pytest.fixture
def setup(tmp_path,monkeypatch):
    launch='a'*32;root=tmp_path/'runtime';writer=RuntimeWriter(root)
    code=tmp_path/'code';module=code/'services/worker/main.py';module.parent.mkdir(parents=True);module.write_text('# synthetic module\n')
    state={'launch_id':launch,'runtime_generation':'g1','worker_id':'release-synthetic','worker':{'pid':12345,'created':12.0}}
    (root/'processes.json').write_text(json.dumps(state))
    context=SimpleNamespace(worker_module_sha256=hashlib.sha256(module.read_bytes()).hexdigest(),role='api',mode='ACTIVE_RESEARCH',launch_id=launch,var=root,code_root=code,binding={'runtime_generation':'g1'},check=lambda **k:None,identity=lambda:{'runtime_generation':'g1','live_enabled':False})
    class Process:
        def __init__(self,pid):assert pid==12345
        def cmdline(self):return ['python','-m','services.worker.main']
        def create_time(self):return 12.0
        def is_running(self):return True
        def status(self):return 'running'
        def cwd(self):return str(code)
    monkeypatch.setattr(h.psutil,'Process',Process)
    app=SimpleNamespace(state=SimpleNamespace(var_dir=root,release_context=context))
    yield app,{'launch_id':launch},state,Process
    writer.close()

def test_same_launch_concurrent_is_one_receipt(setup):
    app,payload,_,_=setup
    with ThreadPoolExecutor(3) as pool:results=list(pool.map(lambda _:h.register(app,payload),range(6)))
    assert all(r==results[0] for r in results)
    assert len(list((app.state.var_dir/'release-worker-history').iterdir()))==1
    assert json.loads((app.state.var_dir/'release-worker.json').read_text())==results[0]

def test_crash_between_receipt_and_pointer_repairs_only_same_identity(setup,monkeypatch):
    app,payload,_,_=setup;original=h.atomic_json
    def crash(path,value):
        if path.name=='release-worker.json':raise OSError('synthetic interrupted publication')
        original(path,value)
    monkeypatch.setattr(h,'atomic_json',crash)
    with pytest.raises(OSError):h.register(app,payload)
    hist=app.state.var_dir/'release-worker-history'/(payload['launch_id']+'.json');before=hist.read_bytes()
    assert not (app.state.var_dir/'release-worker.json').exists()
    monkeypatch.setattr(h,'atomic_json',original)
    result=h.register(app,payload)
    assert hist.read_bytes()==before and json.loads((app.state.var_dir/'release-worker.json').read_text())==result

def test_old_launch_rejected_even_after_prior_success(setup):
    app,payload,_,_=setup;h.register(app,payload)
    pointer=app.state.var_dir/'release-worker.json';before=pointer.read_bytes()
    app.state.release_context.launch_id='b'*32
    with pytest.raises(HTTPException) as e:h.register(app,payload)
    assert e.value.detail['code']=='RELEASE_WORKER_STALE_LAUNCH' and pointer.read_bytes()==before

def test_pid_reuse_rejected_before_write(setup,monkeypatch):
    app,payload,_,Process=setup;monkeypatch.setattr(Process,'create_time',lambda s:99.0)
    with pytest.raises(HTTPException):h.register(app,payload)
    assert not (app.state.var_dir/'release-worker-history').exists()

def test_extra_identity_cannot_be_supplied(setup):
    app,payload,_,_=setup
    with pytest.raises(HTTPException):h.register(app,{**payload,'worker_module_sha256':'0'*64})
    assert not (app.state.var_dir/'release-worker.json').exists()

def test_changed_identity_after_receipt_never_replaces_pointer(setup,monkeypatch):
    app,payload,_,_=setup;original=h.expected_identity;calls=[]
    def changing(*a):
        calls.append(1);v=original(*a)
        return v if len(calls)<3 else {**v,'worker_id':'release-other'}
    monkeypatch.setattr(h,'expected_identity',changing)
    with pytest.raises(HTTPException) as e:h.register(app,payload)
    assert e.value.detail['code']=='RELEASE_WORKER_IDENTITY_CHANGED'
    assert not (app.state.var_dir/'release-worker.json').exists()

def test_history_conflict_rejects_without_overwriting(setup):
    app,payload,_,_=setup;h.register(app,payload)
    hist=app.state.var_dir/'release-worker-history'/(payload['launch_id']+'.json');hist.write_text('{}')
    with pytest.raises(HTTPException) as e:h.register(app,payload)
    assert e.value.detail['code']=='RELEASE_WORKER_IDENTITY_CONFLICT' and hist.read_text()=='{}'


def test_changed_worker_code_rejected_before_publication(setup):
    app,payload,_,_=setup
    (app.state.release_context.code_root/'services/worker/main.py').write_text('# changed synthetic module')
    with pytest.raises(HTTPException) as e:h.register(app,payload)
    assert e.value.detail['code']=='RELEASE_WORKER_CODE_CHANGED'
    assert not (app.state.var_dir/'release-worker-history').exists()
