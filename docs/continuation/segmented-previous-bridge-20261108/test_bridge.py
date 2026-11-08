"""Small independent engine goldens; no application or recovery authority."""
import copy
from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
import subprocess
import sys

import pytest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import bridge as b
w = b.w; store = b.store
from tests import test_shadow_engine as gold
from fastapi import HTTPException


def bind(value, run='one', parent=None):
    return {'account_id':'account-fixture','strategy_id':'test-strategy','run_id':run,'fence':1,
        'operation':'advance','trade_date':value['business_date'],'input_sha256':'a'*64,
        'frozen_sha256':value['frozen_sha256'],'source_sha256':'b'*64,'owner_sha256':'c'*64,
        'parent_commit_sha256':parent,'result_sha256':w.sha(w.canonical(value))}


def prepared(padding=False, operation='advance'):
    frozen, rows = gold.fixture(); previous = gold.step(frozen,rows,'2025-01-06')
    if padding:
        previous['SELF_AUTHORED_AUDIT_ONLY_PADDING'] = ['x'*60000]*38
        previous['state_sha256'] = w.digest({k:v for k,v in previous.items() if k!='state_sha256'})
    pb = bind(previous); manifest, frames = w.pack(previous,pb)
    scope = {k:pb[k] for k in ('account_id','strategy_id','run_id','fence','operation')}
    scope.update(run_id='two',operation=operation)
    body = {'frozen':frozen,'session_date':'2025-01-07'}
    if operation=='advance':
        body.update(new_rows=[r for r in rows if r['date']=='2025-01-07'],server_decision_at='2025-01-07T16:01:00+08:00',mode='BACKFILL')
        oracle = gold.step(frozen,rows,'2025-01-07',previous)
    else:
        body['recovered_at']='2025-01-07T16:01:00+08:00'
        oracle=w.shadow_engine.recover_missing_session(frozen,previous['accepted_rows'],previous['accepted_batches'],
            previous=previous,session_date=body['session_date'],recovered_at=body['recovered_at'])
    packet=b.build(body,scope,manifest,frames,pb,pb['source_sha256'],pb['owner_sha256'])
    expected=b.expected_binding(packet,w.sha(w.canonical(oracle)))
    def reader(parent,kind,index,limit):
        raw = manifest if kind=='manifest' else frames[index]
        assert len(raw)<=limit
        return raw
    return packet,expected,reader,oracle,(manifest,frames,pb,previous,body,scope,rows)


@pytest.mark.parametrize('padding,operation',[(False,'advance'),(True,'advance'),(False,'gap'),(True,'gap')])
def test_complete_prior_and_engine_result_exact(padding,operation):
    packet,expected,reader,oracle,extra=prepared(padding,operation)
    stages=[]
    m,parts,r=b.execute(packet,expected,reader,lambda expected,stage:stages.append(stage) or True)
    assert w.reconstruct(m,parts,expected)[0]==w.canonical(oracle)
    assert r['persistent_commit'] is False and r['recovery_allowed'] is False and r['real_forward_days']==0
    assert r['parent_kind']==b.KIND and r['logical_work_bytes']<=b.MAX_WORK_BYTES
    assert stages==['before_read','before_compute','after_compute']
    assert r['full_previous_state_sha256']!=r['projection_state_sha256']
    if padding:
        with pytest.raises(HTTPException,match='SHADOW_INPUT_BYTES'):b.compact.project(w.canonical(extra[3]))
    if operation=='advance':
        assert oracle['reconciliation']['cash_cents']==500000
        assert [(x['quantity'],x['fee_cny']) for x in oracle['canonical_fills']]==[(500,'5.00')]
    else:
        assert oracle['canonical_fills']==[]
        assert oracle['observation_state']=='MISSING_SESSION_RECONCILED_NO_DECISION'


@pytest.mark.parametrize('stage',['before_read','before_compute','after_compute'])
def test_missing_or_revoked_source_never_returns_success(stage):
    packet,expected,reader,_,_=prepared()
    with pytest.raises(w.Rejected,match='SOURCE_NOT_VERIFIED'):
        b.execute(packet,expected,reader,lambda context,at: at!=stage)
    with pytest.raises(w.Rejected,match='SOURCE_NOT_VERIFIED'):b.execute(packet,expected,reader,None)


@pytest.mark.parametrize('field,value',[('account_id','foreign'),('strategy_id','foreign'),('run_id','foreign'),
    ('source_sha256','d'*64),('owner_sha256','d'*64),('parent_commit_sha256','d'*64),('fence',True),('fence',1.0),('frozen_sha256','d'*64)])
def test_foreign_typed_expectation_refused(field,value):
    packet,expected,reader,_,_=prepared()
    with pytest.raises((w.Rejected,HTTPException)):
        b.execute(packet,{**expected,field:value},reader,lambda *a:True)


@pytest.mark.parametrize('kind',['missing','manifest','frame','post_compute','oversized'])
def test_parent_transport_changes_fail_closed(kind):
    packet,expected,reader,_,_=prepared(True); changed=False
    def read(p,k,i,limit):
        raw=reader(p,k,i,limit)
        if kind=='missing' and k=='frame':return b''
        if kind=='oversized' and k=='frame':return raw+b'x'
        if (kind==k or (kind=='post_compute' and changed)):
            return raw[:-1]+bytes([raw[-1]^1])
        return raw
    def checkpoint(stage):
        nonlocal changed
        changed=stage=='after_compute'
    with pytest.raises((w.Rejected,HTTPException)):b.execute(packet,expected,read,lambda *a:True,checkpoint)


@pytest.mark.parametrize('kind',['projection','parent_state','parent_receipt','commit_claim','parent_fence','source','owner','date_jump','past_date'])
def test_mutated_packet_cannot_override_full_parent(kind):
    packet,expected,reader,_,_=prepared();p=w.old.decode(packet)
    if kind=='projection':
        prior=p['input']['previous'];prior['canonical_ledger'][0]['cash_delta_cents']+=1
        prior['state_sha256']=w.digest({k:v for k,v in prior.items() if k!='state_sha256'})
    elif kind=='parent_state':p['parent']['full_state_sha256']='d'*64
    elif kind=='parent_receipt':p['parent']['candidate_receipt_sha256']='d'*64
    elif kind=='commit_claim':p['parent']['kind']='COMMITTED'
    elif kind=='parent_fence':p['parent']['binding']['fence']=True
    elif kind in ('source','owner'):p[kind+'_sha256']='d'*64
    elif kind=='date_jump':p['input']['session_date']='2025-01-08'
    elif kind=='past_date':p['input']['session_date']='2025-01-06'
    changed=w.old.encode(p)
    with pytest.raises((w.Rejected,HTTPException)):
        # Even self-authored freshly rebound expectations cannot bypass the
        # independently reread parent or impersonate a committed parent.
        e=b.expected_binding(changed,expected['result_sha256'])
        b.execute(changed,e,reader,lambda *a:True)


def test_wrong_golden_and_resource_failure_return_no_receipt():
    packet,expected,reader,_,_=prepared()
    with pytest.raises(w.Rejected,match='GOLDEN_RESULT_SHA'):
        b.execute(packet,{**expected,'result_sha256':'d'*64},reader,lambda *a:True)
    meter=b.Budget();meter.reserve(b.MAX_WORK_BYTES)
    with pytest.raises(w.Rejected,match='BRIDGE_WORK_BUDGET'):meter.reserve(1)
    assert meter.bytes==b.MAX_WORK_BYTES


def test_concurrent_pure_requests_equal_without_commit_authority():
    packet,expected,reader,_,_=prepared()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(lambda _:b.execute(packet,expected,reader,lambda *a:True),range(2)))
    assert results[0]==results[1] and results[0][2]['persistent_commit'] is False


def test_actual_gap_then_resumption_keeps_complete_audit():
    packet,expected,reader,gap,extra=prepared(operation='gap')
    manifest,frames,_=b.execute(packet,expected,reader,lambda *a:True)
    frozen=extra[4]['frozen'];rows=extra[6];oracle=gold.step(frozen,rows,'2025-01-08',gap)
    body={'frozen':frozen,'session_date':'2025-01-08','new_rows':[r for r in rows if r['date']=='2025-01-08'],
        'server_decision_at':'2025-01-08T16:01:00+08:00','mode':'BACKFILL'}
    scope={**extra[5],'run_id':'three','operation':'advance'}
    packet=b.build(body,scope,manifest,frames,expected,expected['source_sha256'],expected['owner_sha256'])
    next_expected=b.expected_binding(packet,w.sha(w.canonical(oracle)))
    result=b.execute(packet,next_expected,lambda p,k,i,l:manifest if k=='manifest' else frames[i],lambda *a:True)
    assert w.reconstruct(result[0],result[1],next_expected)[0]==w.canonical(oracle)
    assert oracle['canonical_ledger'][:len(gap['canonical_ledger'])]==gap['canonical_ledger']
    assert all(x['date']!='2025-01-07' for x in oracle['canonical_fills'])


def test_bridge_output_atomically_commits_only_via_separate_store(tmp_path):
    packet,expected,reader,oracle,extra=prepared();m0,parts0,b0,previous,*_=extra
    c=store.connect(tmp_path/'bridge.segmented.sqlite',create=True)
    try:
        store.register_fixture(c,b0);store.commit(c,m0,parts0,b0)
        m,frames,receipt=b.execute(packet,expected,reader,lambda *a:True)
        assert receipt['persistent_commit'] is False
        store.register_fixture(c,expected)
        before=store.charged(c)
        def fault(stage,c):
            if stage=='after_head_receipt':raise RuntimeError('SELF_AUTHORED_FAULT')
        with pytest.raises(RuntimeError):store.commit(c,m,frames,expected,fault=fault)
        assert store.charged(c)==before and c.execute('SELECT count(*) FROM commits').fetchone()[0]==1
        def loss(stage,c):
            if stage=='after_commit':raise RuntimeError('RESPONSE_LOST')
        with pytest.raises(RuntimeError):store.commit(c,m,frames,expected,fault=loss)
        committed=store.commit(c,m,frames,expected)
        assert store.audit(c,expected)==(w.canonical(oracle),committed)
        assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==2
    finally:c.close()


def test_new_process_reconstructs_oversized_parent_and_same_result(tmp_path):
    packet,expected,reader,oracle,extra=prepared(True);m,parts,_,_,_,_,_=extra
    (tmp_path/'input.json').write_bytes(packet);(tmp_path/'expected.json').write_bytes(w.old.encode(expected))
    (tmp_path/'manifest.json').write_bytes(m)
    for i,part in enumerate(parts):(tmp_path/f'part-{i}.bin').write_bytes(part)
    script='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import bridge as b
d=Path(sys.argv[2]);p=(d/'input.json').read_bytes();e=b.w.old.decode((d/'expected.json').read_bytes())
def read(parent,kind,i,limit):
 with (d/('manifest.json' if kind=='manifest' else f'part-{i}.bin')).open('rb') as f:return f.read(limit+1)
m,parts,r=b.execute(p,e,read,lambda *a:True)
assert r['persistent_commit'] is False
sys.stdout.buffer.write(b.w.reconstruct(m,parts,e)[0])
'''
    result=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(tmp_path)],capture_output=True,timeout=30,check=True)
    assert result.stdout==w.canonical(oracle)


def measurement():
    spec=b.importlib.util.spec_from_file_location('bridge_measure_tests',HERE/'measure.py')
    value=b.importlib.util.module_from_spec(spec);spec.loader.exec_module(value)
    return value


def test_artifact_write_refuses_before_creating_any_group(tmp_path,monkeypatch):
    t=measurement();_,_,_,_,extra=prepared();m,parts,binding,value,*_=extra
    # Shrink only the test artifact threshold, never any protocol quota.
    monkeypatch.setattr(t,'MAX_SCENE_BYTES',1)
    with pytest.raises(w.Rejected,match='SCENE_FILE_RESERVATION'):
        t.save(tmp_path/'refused',value,binding,m,parts)
    assert list(tmp_path.iterdir())==[]


@pytest.mark.parametrize('mutation',[None,'ancestor','source','child_parent'])
def test_complete_file_audit_rejects_ancestor_and_reference_mismatch(tmp_path,mutation):
    t=measurement();packet,expected,reader,oracle,extra=prepared();m0,frames0,b0,previous,*_=extra
    m,frames,r=b.execute(packet,expected,reader,lambda *a:True)
    t.save(tmp_path/'output-49',previous,b0,m0,frames0)
    t.save(tmp_path/'output-50',oracle,expected,m,frames,packet,r)
    if mutation=='ancestor':
        # Deliberate change only to this fresh self-authored fixture. No old
        # evidence is read, removed, copied or overwritten by these tests.
        path=tmp_path/'output-49/part-0.bin';raw=path.read_bytes()
        path.write_bytes(raw[:-1]+bytes([raw[-1]^1]))
    elif mutation=='child_parent':
        p=w.old.decode(packet);p['parent']['candidate_receipt_sha256']='d'*64
        (tmp_path/'output-50/input.json').write_bytes(w.old.encode(p))
    source='d'*64 if mutation=='source' else b0['source_sha256']
    if mutation:
        with pytest.raises((w.Rejected,AssertionError)):
            t.recheck_chain(tmp_path,50,source,b0['owner_sha256'])
    else:
        assert len(t.recheck_chain(tmp_path,50,source,b0['owner_sha256']))==2
