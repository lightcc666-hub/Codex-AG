"""Independent real pipe/child probes; child executes only gate and a synthetic marker."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import uuid
import psutil
import pytest
from apps.api.process_start_gate import canonical,sha
from scripts import process_lifecycle as lifecycle

ROOT=Path(__file__).resolve().parents[1]
CODE="from apps.api.process_start_gate import await_start;await_start('api');print('SYNTHETIC_BUSINESS',flush=True)"


def child_and_packet(tmp_path):
    nonce=uuid.uuid4().hex+uuid.uuid4().hex
    env={**os.environ,'ASHARE_PREEXEC_NONCE':nonce,'ASHARE_VAR_DIR':str(tmp_path)}
    env.pop('ASHARE_WORKER_ID',None);env.pop('ASHARE_RELEASE_LAUNCH_ID',None)
    p=subprocess.Popen([sys.executable,'-B','-c',CODE],cwd=ROOT,env=env,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE)
    receipt={'schema_version':'process-preexecution-binding-v1','id':uuid.uuid4().hex,'role':'api','pid':p.pid,
             'created':psutil.Process(p.pid).create_time(),'runtime_sha256':hashlib.sha256(str(tmp_path.resolve()).encode()).hexdigest(),
             'command_sha256':sha([sys.executable,'-B','-c',CODE]),'worker_id':None,'release_launch_id':None,'module_sha256':hashlib.sha256((ROOT/'apps/api/main.py').read_bytes()).hexdigest(),
             'status':'BOUND_BEFORE_BUSINESS_RELEASE','tree_containment':'UNPROVEN','recovery_allowed':False}
    return p,{'nonce':nonce,'sha256':sha(receipt),'receipt':receipt}


def finish(p):
    if p.poll() is None:p.kill();p.wait(timeout=5)
    for stream in (p.stdin,p.stdout,p.stderr):
        if stream and not stream.closed:stream.close()


def test_fragmented_message_waits_for_complete_newline(tmp_path):
    p,packet=child_and_packet(tmp_path)
    try:
        raw=canonical(packet)+b'\n'
        p.stdin.write(raw[:17]);p.stdin.flush()
        assert p.poll() is None
        p.stdin.write(raw[17:]);p.stdin.close();p.stdin=None
        out,err=p.communicate(timeout=5)
        assert p.returncode==0 and out==b'SYNTHETIC_BUSINESS\n',err
    finally:finish(p)


@pytest.mark.parametrize('field,value',[('role','worker'),('pid',1),('module_sha256','0'*64),('runtime_sha256','0'*64),('worker_id','other'),('recovery_allowed',True)])
def test_matching_hash_does_not_override_identity_rejection(tmp_path,field,value):
    p,packet=child_and_packet(tmp_path)
    try:
        packet['receipt'][field]=value;packet['sha256']=sha(packet['receipt'])
        out,err=p.communicate(canonical(packet)+b'\n',timeout=5)
        assert p.returncode!=0 and b'SYNTHETIC_BUSINESS' not in out and b'PREEXEC_GATE_INVALID' in err
    finally:finish(p)


def test_truncated_eof_never_releases(tmp_path):
    p,packet=child_and_packet(tmp_path)
    try:
        out,err=p.communicate(canonical(packet)[:20],timeout=5)
        assert p.returncode!=0 and b'SYNTHETIC_BUSINESS' not in out
    finally:finish(p)


def test_receipt_fsync_failure_never_releases_or_leaves_child(tmp_path,monkeypatch):
    children=[];popen=lifecycle.subprocess.Popen
    def capture(*args,**kwargs):
        p=popen(*args,**kwargs);children.append(p);return p
    monkeypatch.setattr(lifecycle.subprocess,'Popen',capture)
    monkeypatch.setattr(lifecycle.os,'fsync',lambda fd:(_ for _ in ()).throw(OSError('synthetic fsync failure')))
    with (tmp_path/'output').open('wb') as output:
        with pytest.raises(OSError,match='synthetic fsync'):
            lifecycle.spawn_bound([sys.executable,'-B','-c',CODE],cwd=ROOT,
                env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},output=output,evidence_dir=tmp_path/'evidence',role='api')
    assert len(children)==1 and children[0].poll() is not None
    assert b'SYNTHETIC_BUSINESS' not in (tmp_path/'output').read_bytes()


def test_dangling_evidence_directory_never_spawns(tmp_path,monkeypatch):
    directory=tmp_path/'evidence';directory.symlink_to(tmp_path/'missing',target_is_directory=True)
    def forbidden(*args,**kwargs):pytest.fail('Popen called before unsafe evidence rejection')
    monkeypatch.setattr(lifecycle.subprocess,'Popen',forbidden)
    with pytest.raises(Exception):
        lifecycle.spawn_bound([],cwd=ROOT,env={},output=None,evidence_dir=directory,role='api')
    assert not (tmp_path/'missing').exists()


@pytest.mark.parametrize('case',['wrong_nonce','oversize','duplicate_packets'])
def test_bad_pipe_envelope_never_releases(tmp_path,case):
    p,packet=child_and_packet(tmp_path)
    try:
        if case=='wrong_nonce':packet['nonce']='0'*64
        raw=canonical(packet)+b'\n'
        if case=='oversize':raw=b' '*17000+raw
        if case=='duplicate_packets':raw=raw+raw
        out,err=p.communicate(raw,timeout=5)
        assert p.returncode!=0 and b'SYNTHETIC_BUSINESS' not in out
    finally:finish(p)


def test_controller_success_persists_receipt_before_synthetic_business(tmp_path):
    with (tmp_path/'output').open('wb') as output:
        child,record=lifecycle.spawn_bound([sys.executable,'-B','-c',CODE],cwd=ROOT,
            env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'runtime')},output=output,evidence_dir=tmp_path/'evidence',role='api')
        try:assert child.wait(timeout=5)==0
        finally:
            if child.poll() is None:child.kill();child.wait(timeout=5)
    receipts=list((tmp_path/'evidence').glob('*.json'));assert len(receipts)==1
    receipt=json.loads(receipts[0].read_text())
    assert receipt['pid']==record['pid'] and receipt['recovery_allowed'] is False and receipt['tree_containment']=='UNPROVEN'
    assert (tmp_path/'output').read_bytes()==b'SYNTHETIC_BUSINESS\n'
