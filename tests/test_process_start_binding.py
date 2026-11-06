"""Linux startup-pipe integration only, never Windows process-tree proof."""
import json,os,subprocess,sys
from pathlib import Path
import pytest
from scripts import process_lifecycle as lifecycle

ROOT=Path(__file__).resolve().parents[1]


def probe(tmp_path):
    marker=tmp_path/'business-started'
    code="from apps.api.process_start_gate import await_start;from pathlib import Path;import json,sys;b=await_start('worker');p=Path(sys.argv[2])/(b['receipt_id']+'.json');assert p.is_file();assert json.loads(p.read_text())['pid']==b['pid'];Path(sys.argv[1]).write_text(json.dumps(b))"
    return marker,[sys.executable,'-c',code,str(marker),str(tmp_path/'evidence')]


def test_real_child_business_starts_only_after_receipt(tmp_path):
    marker,command=probe(tmp_path)
    with (tmp_path/'output').open('wb') as output:
        child,record=lifecycle.spawn_bound(command,cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},output=output,evidence_dir=tmp_path/'evidence',role='worker')
        assert child.wait(timeout=15)==0,(tmp_path/'output').read_text()
    binding=json.loads(marker.read_text());receipt=json.loads(next((tmp_path/'evidence').glob('*.json')).read_text())
    assert binding['pid']==record['pid']==receipt['pid']
    assert binding['tree_containment']=='UNPROVEN' and receipt['recovery_allowed'] is False
    assert receipt['status']=='BOUND_BEFORE_BUSINESS_RELEASE'
    assert 'ASHARE_WORKER_TOKEN' not in json.dumps(receipt)


def test_receipt_fsync_failure_never_releases_business(tmp_path,monkeypatch):
    marker,command=probe(tmp_path);children=[];original=lifecycle.subprocess.Popen
    def start(*a,**kw):
        child=original(*a,**kw);children.append(child);return child
    monkeypatch.setattr(lifecycle.subprocess,'Popen',start)
    monkeypatch.setattr(lifecycle.os,'fsync',lambda _:(_ for _ in ()).throw(OSError('synthetic disk failure')))
    with (tmp_path/'output').open('wb') as output:
        with pytest.raises(OSError):lifecycle.spawn_bound(command,cwd=ROOT,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},output=output,evidence_dir=tmp_path/'evidence',role='worker')
    assert len(children)==1 and children[0].poll() is not None
    assert not marker.exists()


def test_unreleased_or_invalid_gate_does_not_enter_business(tmp_path):
    marker,command=probe(tmp_path)
    for data in (b'',b'{"nonce":"wrong"}\n',b'x'*16385):
        child=subprocess.Popen(command,cwd=ROOT,env={**os.environ,'ASHARE_PREEXEC_NONCE':'a'*64,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
        child.communicate(data,timeout=15)
        assert child.returncode!=0 and not marker.exists()


def test_windows_candidate_does_not_spawn(tmp_path,monkeypatch):
    monkeypatch.setattr(lifecycle.sys,'platform','win32')
    monkeypatch.setattr(lifecycle.subprocess,'Popen',lambda *a,**kw:pytest.fail('must not start Windows process'))
    with pytest.raises(RuntimeError,match='NATIVE_START_NOT_VALIDATED'):
        lifecycle.spawn_bound([],cwd=ROOT,env={},output=None,evidence_dir=tmp_path/'evidence',role='worker')
    assert not (tmp_path/'evidence').exists()
