"""Pure golden output protocol and isolated transaction failures, no live mode."""
import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

HERE=Path(__file__).resolve().parent; ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE),str(ROOT),str(ROOT/'tests')]
import codec as w
import reference_store as store
from tests import test_shadow_engine as golden


def raw(value):
    return json.dumps(value,sort_keys=True,ensure_ascii=False,separators=(',',':'),allow_nan=False).encode()


def binding(value, *, run='golden-1', parent=None, account='account-fixture'):
    return {'account_id':account,'strategy_id':'golden-strategy','run_id':run,'fence':1,'operation':'advance',
        'trade_date':value['business_date'],'input_sha256':'a'*64,'frozen_sha256':value['frozen_sha256'],
        'source_sha256':'b'*64,'owner_sha256':'c'*64,'parent_commit_sha256':parent,'result_sha256':w.sha(raw(value))}


def results():
    f,rows=golden.fixture(); first=golden.step(f,rows,'2025-01-06')
    second=golden.step(f,rows,'2025-01-07',first)
    third=golden.step(f,rows,'2025-01-08',second)
    return first,second,third


def padded(value, count=20):
    value=copy.deepcopy(value); value['SELF_AUTHORED_CODEC_PADDING']=['中文'*(20000) for _ in range(count)]
    value['state_sha256']=w.digest({k:v for k,v in value.items() if k!='state_sha256'})
    return value


@pytest.fixture
def db(tmp_path,monkeypatch):
    root=Path(os.environ['SEGMENTED_RESULT_TEST_ROOT']); assert tmp_path.resolve().is_relative_to(root)
    path=tmp_path/'case.segmented.sqlite'; c=store.connect(path,create=True)
    yield c,path
    c.close()


def state(c):
    return {name:list(c.execute('SELECT * FROM '+name+' ORDER BY 1,2')) for name in ('policies','heads','tasks','parts','commits','ledger')}


def test_multisegment_unicode_exact_and_old_output_limit_unchanged():
    value=padded(results()[1]); b=binding(value); original=raw(value)
    assert 2*1024*1024 < len(original) < w.MAX_RAW_BYTES
    manifest,frames=w.pack(value,b)
    assert len(frames)>1 and all(len(x)<=w.HEADER.size+w.PART_BYTES for x in frames)
    rebuilt,decoded=w.reconstruct(manifest,iter(frames),b)
    assert rebuilt==original and decoded==value
    from fastapi import HTTPException
    with pytest.raises(HTTPException): w.old.encode(value)
    assert w.old.MAX_BYTES==2*1024*1024 and w.MAX_NODES==w.old.MAX_NODES and w.MAX_DEPTH==w.old.MAX_DEPTH


@pytest.mark.parametrize('kind',['missing','reverse','duplicate','extra','trailing','bad_header','bad_body','cross_run','offset','bool_ordinal'])
def test_corrupt_transport_refused(kind):
    value=padded(results()[1],2); b=binding(value); manifest,parts=w.pack(value,b); parts=list(parts)
    if kind=='missing':parts.pop()
    elif kind=='reverse':parts.reverse()
    elif kind=='duplicate':parts[1]=parts[0]
    elif kind=='extra':parts.append(parts[-1])
    elif kind=='trailing':parts[-1]+=b'\x00'
    elif kind=='bad_header':parts[0]=b'wrong!!!'+parts[0][8:]
    elif kind=='bad_body':parts[0]=parts[0][:-1]+bytes([parts[0][-1]^1])
    elif kind=='cross_run':
        other={**b,'run_id':'other-task'}; _,foreign=w.pack(value,other);parts[0]=foreign[0]
    else:
        m=w.old.decode(manifest);m['segments'][0]['offset' if kind=='offset' else 'ordinal']=1 if kind=='offset' else False
        manifest=w.old.encode(m)
    with pytest.raises(w.Rejected):w.reconstruct(manifest,parts,b)


@pytest.mark.parametrize('key,value',[('run_id','other'),('account_id','other'),('strategy_id','other'),('owner_sha256','d'*64),('source_sha256','d'*64),('fence',True),('fence',1.0),('parent_commit_sha256','d'*64)])
def test_expected_binding_is_strict(key,value):
    result=results()[0]; b=binding(result); m,frames=w.pack(result,b)
    from fastapi import HTTPException
    with pytest.raises((w.Rejected,HTTPException)):w.reconstruct(m,frames,{**b,key:value})


def test_total_tree_scalar_and_frame_resources_bound():
    value=padded(results()[0],27); b=binding(value)
    with pytest.raises(w.Rejected,match='RAW_BUDGET'):w.pack(value,b)
    with pytest.raises(w.Rejected,match='TREE_BUDGET'):w.canonical([0]*100001)
    tree=0
    for _ in range(50):tree=[tree]
    with pytest.raises(w.Rejected,match='TREE_BUDGET'):w.canonical(tree)
    with pytest.raises(w.Rejected,match='SCALAR_BUDGET'):w.canonical('x'*(w.MAX_SCALAR+1))
    result=results()[0];b=binding(result);m,frames=w.pack(result,b)
    with pytest.raises(w.Rejected,match='FRAME_BUDGET'):w.reconstruct(m,[b'x'*(w.PART_BYTES+w.HEADER.size+1)],b)
    value=w.old.decode(m);value['total_bytes']=w.MAX_RAW_BYTES+1
    with pytest.raises(w.Rejected,match='TOTAL_BUDGET'):w.reconstruct(w.old.encode(value),frames,b)


def test_old_previous_reader_rejects_exact_size_boundary():
    import measure
    original=raw(padded(results()[1]));error=measure.assert_old_previous_limit(original)
    assert error['code']=='SHADOW_INPUT_BYTES'


def test_incompatible_database_page_size_refused_before_schema(tmp_path):
    import sqlite3
    path=tmp_path/'different-page.segmented.sqlite'
    c=sqlite3.connect(path);c.execute('PRAGMA page_size=8192');c.execute('CREATE TABLE own_test(x)');c.commit();c.close()
    with pytest.raises(w.Rejected,match='DB_PAGE_SIZE'):store.connect(path)


def test_reference_atomic_exact_idempotent_ledger_and_cost(db):
    c,path=db; parent=None
    for n,value in enumerate(results(),1):
        b=binding(value,run=f'day-{n}',parent=parent);m,frames=w.pack(value,b);store.register_fixture(c,b)
        receipt=store.commit(c,m,frames,b); saved=state(c)
        assert store.commit(c,m,frames,b)==receipt and state(c)==saved
        restored,read_receipt=store.audit(c,b); assert restored==raw(value) and receipt==read_receipt
        assert store.ledger_rows(c,b['account_id'])==value['canonical_ledger']
        parent=receipt['commit_sha256']
    head=store.head(c,b['account_id']);assert head['cash_cents']==0
    assert [(x['quantity'],x['fee_cny']) for x in value['canonical_fills']]==[(500,'5.00'),(500,'0.00')]
    assert store.charged(c)<store.MAX_LOGICAL_BYTES


@pytest.mark.parametrize('stage',['after_segments','after_ledger','after_head_receipt','before_commit'])
def test_transaction_exception_leaves_no_partial_rows(db,stage):
    c,path=db;result=results()[1];b=binding(result);m,frames=w.pack(result,b);store.register_fixture(c,b);before=state(c)
    def fault(at,c):
        if at==stage:raise RuntimeError('SELF_AUTHORED_FAULT')
    with pytest.raises(RuntimeError,match='SELF_AUTHORED_FAULT'):store.commit(c,m,frames,b,fault=fault)
    assert state(c)==before
    receipt=store.commit(c,m,frames,b);assert store.audit(c,b)==(raw(result),receipt)


def test_controls_stale_parent_conflict_and_receipt_loss(db):
    c,path=db;first,second,_=results();b=binding(first);m,frames=w.pack(first,b);store.register_fixture(c,b)
    store.control_fixture(c,b['account_id'],active=False);before=state(c)
    with pytest.raises(w.Rejected,match='CONTROL_CHANGED'):store.commit(c,m,frames,b)
    assert state(c)==before
    store.control_fixture(c,b['account_id'],active=True)
    def loss(stage,c):
        if stage=='after_commit':raise RuntimeError('RESPONSE_LOST')
    with pytest.raises(RuntimeError,match='RESPONSE_LOST'):store.commit(c,m,frames,b,fault=loss)
    before=state(c);receipt=store.commit(c,m,frames,b);assert state(c)==before
    with pytest.raises(w.Rejected,match='TASK_CONFLICT'):store.register_fixture(c,{**b,'fence':2})
    with pytest.raises(w.Rejected,match='REGISTER_PARENT'):store.register_fixture(c,binding(second,run='stale'))
    store.control_fixture(c,b['account_id'],owner_sha256='d'*64)
    with pytest.raises(w.Rejected,match='CONTROL_CHANGED'):store.commit(c,m,frames,b)
    assert receipt['result_sha256']==w.sha(raw(first))


def test_two_conflicting_tasks_serialize_without_duplicate_ledger(db):
    c,path=db; value=results()[1];bs=[binding(value,run='race-'+str(i)) for i in range(2)]
    packets=[w.pack(value,b) for b in bs]
    for b in bs:store.register_fixture(c,b)
    def attempt(i):
        connection=store.connect(path)
        try:return ('ok',store.commit(connection,*packets[i],bs[i]))
        except w.Rejected as exc:return ('refused',str(exc))
        finally:connection.close()
    with ThreadPoolExecutor(max_workers=2) as pool: outcomes=list(pool.map(attempt,range(2)))
    assert sorted(x[0] for x in outcomes)==['ok','refused']
    assert store.ledger_rows(c,bs[0]['account_id'])==value['canonical_ledger']
    assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==1


def test_concurrent_same_request_returns_one_exact_commit(db):
    c,path=db;value=results()[1];b=binding(value);m,frames=w.pack(value,b);store.register_fixture(c,b)
    def attempt(_):
        connection=store.connect(path)
        try:return store.commit(connection,m,frames,b)
        finally:connection.close()
    with ThreadPoolExecutor(max_workers=2) as pool:outcomes=list(pool.map(attempt,range(2)))
    assert outcomes[0]==outcomes[1]
    assert c.execute('SELECT count(*) FROM commits').fetchone()[0]==1
    assert store.ledger_rows(c,b['account_id'])==value['canonical_ledger']


def test_complete_storage_quota_includes_reference_records(db):
    c,path=db; value=padded(results()[0],23)
    outcomes=[]
    for i in range(4):
        b=binding(value,run='quota-'+str(i),account='账号-'+str(i));m,frames=w.pack(value,b);store.register_fixture(c,b)
        before=state(c)
        try:store.commit(c,m,frames,b);outcomes.append('ok')
        except w.Rejected as exc:
            assert str(exc)=='REFERENCE_QUOTA_RESERVATION';assert state(c)==before;outcomes.append('refused')
    assert outcomes==['ok','ok','ok','refused']
    assert store.charged(c)<=store.MAX_LOGICAL_BYTES


def test_storage_tampering_and_bad_ledger_prefix_refused(db):
    c,path=db;first,second,_=results();b=binding(first);m,frames=w.pack(first,b);store.register_fixture(c,b);r=store.commit(c,m,frames,b)
    bad=copy.deepcopy(second);bad['canonical_ledger'][0]['cash_delta_cents']+=1
    bad['state_sha256']=w.digest({k:v for k,v in bad.items() if k!='state_sha256'})
    next_b=binding(bad,run='bad-prefix',parent=r['commit_sha256']);m2,p2=w.pack(bad,next_b);store.register_fixture(c,next_b);before=state(c)
    with pytest.raises(w.Rejected,match='LEDGER_PREFIX_CHANGED'):store.commit(c,m2,p2,next_b)
    assert state(c)==before
    # Direct corruption only in this brand-new test DB; keep immutable schema.
    # Corruptible head is verified against the original ledger and parent receipt.
    h=store.head(c,b['account_id']);h['ledger_sha256']='d'*64
    c.execute('UPDATE heads SET body=? WHERE account=?',(w.old.encode(h),b['account_id']))
    with pytest.raises(w.Rejected,match='HEAD_FULL_BINDING'):store.commit(c,m2,p2,next_b)


@pytest.mark.parametrize('field,value',[('cash_cents',1),('state_sha256','d'*64),('trade_date','2025-01-05'),('unexpected','value')])
def test_complete_head_tampering_blocks_audit_and_next_commit(db,field,value):
    c,path=db;first,second,_=results();b=binding(first);m,frames=w.pack(first,b);store.register_fixture(c,b);r=store.commit(c,m,frames,b)
    next_b=binding(second,run='next',parent=r['commit_sha256']);m2,p2=w.pack(second,next_b);store.register_fixture(c,next_b)
    changed=store.head(c,b['account_id']);changed[field]=value
    c.execute('UPDATE heads SET body=? WHERE account=?',(w.old.encode(changed),b['account_id']))
    before=state(c)
    with pytest.raises(w.Rejected,match='HEAD_FULL_BINDING'):store.audit(c,b)
    with pytest.raises(w.Rejected,match='HEAD_FULL_BINDING'):store.commit(c,m2,p2,next_b)
    assert state(c)==before


def test_missing_older_ancestor_refused_despite_complete_latest_result(db):
    c,path=db;bindings=[];parent=None
    for i,value in enumerate(results()):
        b=binding(value,run=f'ancestor-{i}',parent=parent);m,frames=w.pack(value,b);store.register_fixture(c,b)
        receipt=store.commit(c,m,frames,b);parent=receipt['commit_sha256'];bindings.append(b)
    # Controlled corruption of this new synthetic DB only. Restore the exact
    # immutable trigger so refusal tests the missing evidence, not schema drift.
    c.execute('DROP TRIGGER parts_no_update')
    c.execute('UPDATE parts SET ordinal=ordinal+1 WHERE run=?',(bindings[0]['run_id'],))
    c.execute(store.DDL['parts_no_update'])
    with pytest.raises(w.Rejected,match='STORED_PARTS'):store.audit(c,bindings[-1])


@pytest.mark.parametrize('field,new_value',[('synthetic',False),('effective_forward_days',60),('live_authorized',True),('mode','SYNTHETIC_SHADOW')])
def test_real_or_forward_claims_rejected(field,new_value):
    from fastapi import HTTPException
    value=results()[0];value[field]=new_value;value['state_sha256']=w.digest({k:v for k,v in value.items() if k!='state_sha256'})
    with pytest.raises((w.Rejected,HTTPException)):w.pack(value,binding(value))


@pytest.mark.parametrize('stage',['after_segments','after_ledger','after_head_receipt','before_commit','after_commit'])
def test_actual_process_exit_and_new_process_audit(db,tmp_path,stage):
    c,path=db;value=results()[1];b=binding(value);m,parts=w.pack(value,b);store.register_fixture(c,b);before=state(c)
    (tmp_path/'binding.json').write_bytes(w.old.encode(b));(tmp_path/'manifest.json').write_bytes(m)
    for i,frame in enumerate(parts):(tmp_path/f'part-{i}.bin').write_bytes(frame)
    script='''import json,os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import codec as w;import reference_store as s
d=Path(sys.argv[2]);b=w.old.decode((d/'binding.json').read_bytes());m=(d/'manifest.json').read_bytes();count=len(w.old.decode(m)['segments'])
parts=[(d/f'part-{i}.bin').read_bytes() for i in range(count)];c=s.connect(d/'case.segmented.sqlite')
def fault(at,c):
 if at==sys.argv[3]:os._exit(77)
s.commit(c,m,parts,b,fault=fault)
'''
    child=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(tmp_path),stage],capture_output=True,text=True,timeout=30)
    assert child.returncode==77,child.stderr
    if stage!='after_commit':assert state(c)==before
    else:assert c.execute('SELECT status FROM tasks').fetchone()[0]=='COMMITTED'
    receipt=store.commit(c,m,parts,b);assert store.audit(c,b)==(raw(value),receipt)
    audit_script='''import sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);import codec as w;import reference_store as s
d=Path(sys.argv[2]);b=w.old.decode((d/'binding.json').read_bytes());c=s.connect(d/'case.segmented.sqlite');raw,receipt=s.audit(c,b)
sys.stdout.buffer.write(raw)
'''
    restored=subprocess.run([sys.executable,'-B','-c',audit_script,str(HERE),str(tmp_path)],capture_output=True,timeout=30,check=True)
    assert restored.stdout==raw(value)
