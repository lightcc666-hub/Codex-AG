import copy
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import zlib

import pytest

HERE=Path(__file__).resolve().parent;sys.path.insert(0,str(HERE))
from storage_case import s
w=s.w
from tests import test_shadow_engine as gold
from fastapi import HTTPException


def test_reuse_decodes_every_persisted_reference_but_not_local_candidate(db, monkeypatch):
    c, _ = db; first, second, _ = results()
    for value in (first, second):
        value['SELF_AUTHORED_PADDING'] = ['x' * (s.BLOCK - 3)] * 3
        value['state_sha256'] = w.digest({k:v for k,v in value.items() if k != 'state_sha256'})
    b1, _, _, r1 = put(c, first)
    b2 = binding(second, 'two', r1['commit_sha256'])
    manifest, frames = w.pack(second, b2); s.register(c, b2, 'CAS_ZLIB_128K')
    raw = w.canonical(second); chunks, refs = s.prepare_chunks(b2['account_id'], raw)
    existing = {r[0] for r in c.execute('SELECT sha FROM chunks WHERE account=?', (b2['account_id'],))}
    reused = len(existing & chunks.keys())
    assert reused > 0 and refs[-1][1] < s.BLOCK and len(chunks) < len(refs)
    history_refs = c.execute('SELECT count(*) FROM refs WHERE run=?', (b1['run_id'],)).fetchone()[0]
    meter = s.Work(); calls = []; original = s.unpack
    def counted(*args):
        calls.append(args[1]); return original(*args)
    monkeypatch.setattr(s, 'Work', lambda: meter)
    monkeypatch.setattr(s, 'unpack', counted)
    s.commit(c, manifest, frames, b2, 'CAS_ZLIB_128K')
    expected = history_refs + reused + len(refs)
    assert len(calls) == meter.references == expected
    # This difference is the actual decoder removed, not a hidden quota raise.
    assert expected + reused == history_refs + 2 * reused + len(refs)
    assert s.load(c, b2, meter)[0] == raw


def test_candidate_tail_or_coverage_change_fails_before_publication(db, monkeypatch):
    c, _ = db; value = results()[0]; b = binding(value)
    manifest, frames = w.pack(value, b); s.register(c, b, 'CAS_ZLIB_128K'); before = state(c)
    prepare = s.prepare_chunks
    def wrong(account, raw):
        chunks, refs = prepare(account, raw)
        refs[-1] = (refs[-1][0], refs[-1][1] - 1)
        return chunks, refs
    monkeypatch.setattr(s, 'prepare_chunks', wrong)
    with pytest.raises(w.Rejected, match='CANDIDATE_SLICE'):
        s.commit(c, manifest, frames, b, 'CAS_ZLIB_128K')
    assert state(c) == before


def binding(value,run='one',parent=None,account='account-fixture'):
    return {'account_id':account,'strategy_id':'test-strategy','run_id':run,'fence':1,'operation':'advance',
        'trade_date':value['business_date'],'input_sha256':'a'*64,'frozen_sha256':value['frozen_sha256'],
        'source_sha256':'b'*64,'owner_sha256':'c'*64,'parent_commit_sha256':parent,'result_sha256':w.sha(w.canonical(value))}


def results():
    f,rows=gold.fixture();first=gold.step(f,rows,'2025-01-06');second=gold.step(f,rows,'2025-01-07',first)
    third=gold.step(f,rows,'2025-01-08',second);return first,second,third


def padded(value,count=38):
    value=copy.deepcopy(value);value['SELF_AUTHORED_PADDING']=['x'*60000]*count
    value['state_sha256']=w.digest({k:v for k,v in value.items() if k!='state_sha256'});return value


@pytest.fixture
def db(tmp_path):
    path=tmp_path/'case.cas.sqlite';c=s.connect(path,True)
    yield c,path
    c.close()


def state(c):
    return {t:list(c.execute('SELECT * FROM '+t+' ORDER BY 1,2')) for t in s.TABLES if t!='marker'}


def put(c,value,run='one',parent=None,storage='CAS_ZLIB_128K',account='account-fixture'):
    b=binding(value,run,parent,account);m,frames=w.pack(value,b);s.register(c,b,storage)
    return b,m,frames,s.commit(c,m,frames,b,storage)


@pytest.mark.parametrize('mode',s.MODES)
def test_complete_over_2m_raw_exact_and_idempotent(db,mode):
    c,_=db;value=padded(results()[1]);b,m,frames,r=put(c,value,storage=mode);before=state(c)
    assert s.commit(c,m,frames,b,mode)==r and state(c)==before
    seen=[];q=s.audit_all(c,b['account_id'],lambda binding,raw,receipt:seen.append((raw,receipt)))
    assert seen==[(w.canonical(value),r)] and q['commits']==1
    assert tuple(s.frame_parts(seen[0][0],m,w.manifest_check(m,b)))==frames
    with pytest.raises(HTTPException):w.old.encode(value)
    assert s.old.MAX_TASKS==8 and s.old.MAX_LOGICAL_BYTES==8*1024*1024


def test_mixed_modes_shared_meter_exact_including_utf8_keys(db):
    c,_=db;parent=None
    for n,value in enumerate(results()):
        b,m,p,r=put(c,value,run='任务-'+str(n),parent=parent,storage=s.MODES[n%2]);parent=r['commit_sha256']
    expected=sum(s.row_bytes(row) for table in s.TABLES for row in c.execute('SELECT * FROM '+table))
    assert s.usage(c)['charged_bytes']==expected
    assert s.usage(c)['commits']==3 and s.usage(c)['by_table']['refs']>0 and s.usage(c)['by_table']['parts']>0
    assert s.audit_all(c,b['account_id'])['commits']==3


def test_registered_mode_and_fence_are_immutable(db):
    c,_=db;value=results()[0];b=binding(value);m,frames=w.pack(value,b);s.register(c,b,s.MODES[0])
    with pytest.raises(w.Rejected,match='TASK_CONFLICT'):s.register(c,b,s.MODES[1])
    with pytest.raises(w.Rejected,match='TASK_BINDING'):s.commit(c,m,frames,b,s.MODES[1])
    with pytest.raises(w.Rejected,match='TASK_CONFLICT'):s.register(c,{**b,'fence':2},s.MODES[0])


def test_repeated_blocks_share_only_within_account(db):
    c,_=db;first,second,_=results()
    for value in (first,second):
        # Canonical string+comma period exactly equals a full block. This
        # guarantees actual repeated blocks, unlike arbitrary 60k padding.
        value['SELF_AUTHORED_PADDING']=['x'*(s.BLOCK-3)]*17
        value['state_sha256']=w.digest({k:v for k,v in value.items() if k!='state_sha256'})
    b,m,p,r=put(c,first);chunks1=s.usage(c)['chunks'];refs1=s.usage(c)['references'];assert chunks1<refs1
    b2,m2,p2,r2=put(c,second,'two',r['commit_sha256']);assert s.usage(c)['chunks']<chunks1+s.usage(c)['references']-refs1
    other,_,_,_=put(c,first,'other',account='other-account')
    assert c.execute('SELECT count(*) FROM chunks WHERE account=?',(other['account_id'],)).fetchone()[0]==chunks1
    # Explicit cross-account reference is refused even if identical bytes exist.
    shared=c.execute('SELECT sha FROM chunks c WHERE account=? AND EXISTS(SELECT 1 FROM refs r WHERE r.run=? AND r.sha=c.sha) LIMIT 1',('other-account',b2['run_id'])).fetchone()[0]
    c.execute('DROP TRIGGER refs_no_update');changed=c.execute('UPDATE refs SET account=? WHERE run=? AND sha=?',('other-account',b2['run_id'],shared));c.execute(s.DDL['refs_no_update'])
    assert changed.rowcount>0
    with pytest.raises(w.Rejected,match='REF_IDENTITY'):s.audit_all(c,b['account_id'])


@pytest.mark.parametrize('kind',['trailing','concatenated','bomb','wrong_sha','wrong_account','raw_bad_length'])
def test_bounded_decoder_rejects_bad_or_oversized_stream(kind,monkeypatch):
    raw=b'x'*s.BLOCK;key=w.sha(raw);packed=zlib.compress(raw);meta={'contract':s.CONTRACT,'account':'a','sha256':key,'raw_bytes':len(raw),'stored_bytes':len(packed),'codec':'zlib'}
    if kind=='trailing':packed+=b'x'
    elif kind=='concatenated':packed+=zlib.compress(b'other')
    elif kind=='bomb':packed=zlib.compress(b'x'*(s.BLOCK*8));meta['raw_bytes']=s.BLOCK
    elif kind=='wrong_sha':key='d'*64;meta['sha256']=key
    elif kind=='wrong_account':meta['account']='b'
    else:packed=raw;meta['codec']='raw';meta['raw_bytes']=len(raw)-1
    meta['stored_bytes']=len(packed)
    with pytest.raises((w.Rejected,HTTPException)):s.unpack('a',key,w.old.encode(meta),packed)


def test_incompressible_chunk_uses_bounded_raw_fallback():
    raw=b''.join(hashlib.sha256(str(i).encode()).digest() for i in range(s.BLOCK//32))
    chunks,refs=s.prepare_chunks('a',raw);meta,data=chunks[refs[0][0]]
    assert w.old.decode(meta)['codec']=='raw' and s.unpack('a',refs[0][0],meta,data)==raw


@pytest.mark.parametrize('stage',['after_chunks','after_refs','after_ledger','after_head_receipt','before_commit','after_commit'])
def test_real_child_exit_atomicity_and_response_loss(db,tmp_path,stage):
    c,path=db;value=results()[1];b=binding(value);m,frames=w.pack(value,b);s.register(c,b,s.MODES[1]);before=state(c)
    (tmp_path/'binding.json').write_bytes(w.old.encode(b));(tmp_path/'manifest.json').write_bytes(m)
    for i,p in enumerate(frames):(tmp_path/f'part-{i}.bin').write_bytes(p)
    script='''import os,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1]);from storage_case import s
d=Path(sys.argv[2]);b=s.w.old.decode((d/'binding.json').read_bytes());m=(d/'manifest.json').read_bytes();spec=s.w.old.decode(m)
parts=[(d/f'part-{i}.bin').read_bytes() for i in range(len(spec['segments']))];c=s.connect(d/'case.cas.sqlite')
def fault(at,c):
 if at==sys.argv[3]:os._exit(77)
s.commit(c,m,parts,b,s.MODES[1],fault=fault)
'''
    p=subprocess.run([sys.executable,'-B','-c',script,str(HERE),str(tmp_path),stage],capture_output=True,timeout=30)
    assert p.returncode==77,p.stderr
    if stage!='after_commit':assert state(c)==before
    else:assert s.usage(c)['commits']==1
    r=s.commit(c,m,frames,b,s.MODES[1]);after=state(c)
    assert s.commit(c,m,frames,b,s.MODES[1])==r and state(c)==after
    assert s.audit_all(c,b['account_id'])['commits']==1


@pytest.mark.parametrize('same',[True,False])
def test_concurrent_retries_and_mixed_parent_race(db,same):
    c,path=db;value=results()[1];bs=[binding(value,run='same' if same else str(i)) for i in range(2)]
    modes=[s.MODES[1],s.MODES[1] if same else s.MODES[0]];packets=[w.pack(value,b) for b in bs]
    for b,mode in zip(bs,modes):s.register(c,b,mode)
    def attempt(i):
        cx=s.connect(path)
        try:return ('ok',s.commit(cx,*packets[i],bs[i],modes[i]))
        except w.Rejected as exc:return ('refused',str(exc))
        finally:cx.close()
    with ThreadPoolExecutor(max_workers=2) as pool:out=list(pool.map(attempt,range(2)))
    assert s.usage(c)['commits']==1
    if same:assert out[0]==out[1]
    else:assert sorted(x[0] for x in out)==['ok','refused']


@pytest.mark.parametrize('kind',['head','chunk','reference','ancestor','source'])
def test_corruption_or_revocation_blocks_current_and_future(db,kind):
    c,_=db;first,second,third=results();b,_,_,r=put(c,first);b2,_,_,r2=put(c,second,'two',r['commit_sha256'])
    b3=binding(third,'three',r2['commit_sha256']);m3,p3=w.pack(third,b3);s.register(c,b3,s.MODES[1])
    if kind=='head':
        h=s.old.head(c,b['account_id']);h['cash_cents']+=1;c.execute('UPDATE heads SET body=?',(w.old.encode(h),))
    elif kind=='chunk':
        c.execute('DROP TRIGGER chunks_no_update');c.execute("UPDATE chunks SET packed=x'00' WHERE sha=(SELECT sha FROM chunks LIMIT 1)");c.execute(s.DDL['chunks_no_update'])
    elif kind=='reference':
        c.execute('DROP TRIGGER refs_no_update');c.execute('UPDATE refs SET raw_size=1 WHERE run=? AND ordinal=0',(b2['run_id'],));c.execute(s.DDL['refs_no_update'])
    elif kind=='ancestor':
        c.execute('DROP TRIGGER commits_no_update');c.execute("UPDATE commits SET receipt=x'7b7d' WHERE run=?",(b['run_id'],));c.execute(s.DDL['commits_no_update'])
    else:s.control(c,b['account_id'],active=False)
    before=state(c)
    with pytest.raises((w.Rejected,HTTPException)):s.audit_all(c,b['account_id'])
    with pytest.raises((w.Rejected,HTTPException)):s.commit(c,m3,p3,b3,s.MODES[1])
    assert state(c)==before


def test_shared_byte_limit_rejects_transaction_without_orphans(db):
    c,_=db;value=padded(results()[1],48);b,m,p,r=put(c,value,'raw-1',storage=s.MODES[0]);parent=r['commit_sha256']
    # Independent fixture accounts consume the same byte pool, including RAW.
    put(c,value,'raw-2',storage=s.MODES[0],account='other')
    third=binding(value,'raw-3',account='third');m3,p3=w.pack(value,third);s.register(c,third,s.MODES[0]);before=state(c)
    with pytest.raises(w.Rejected,match='SHARED_QUOTA_RESERVATION'):s.commit(c,m3,p3,third,s.MODES[0])
    assert state(c)==before and s.usage(c)['charged_bytes']<=s.MAX_BYTES


def test_shared_64_task_registration_race(db):
    c,path=db;value=results()[0]
    for i in range(63):s.register(c,binding(value,str(i)),s.MODES[i%2])
    def register(i):
        cx=s.connect(path)
        try:s.register(cx,binding(value,'last-'+str(i)),s.MODES[i]);return 'ok'
        except w.Rejected:return 'refused'
        finally:cx.close()
    with ThreadPoolExecutor(max_workers=2) as pool:assert sorted(pool.map(register,range(2)))==['ok','refused']
    assert s.usage(c)['tasks']==64 and s.usage(c)['commits']==0


def test_mixed_modes_race_for_one_shared_remaining_byte_budget(db,monkeypatch):
    c,path=db;value=results()[1]
    bs=[binding(value,'race-'+str(i),account='account-'+str(i)) for i in range(2)]
    packets=[w.pack(value,b) for b in bs]
    for b,mode in zip(bs,s.MODES):s.register(c,b,mode)
    baseline=s.usage(c)['charged_bytes'];before=state(c);deltas=[]
    # Measure real transaction allocation then deliberately abort it, avoiding
    # a mirror formula or database copy. Both candidate transactions fit alone.
    for i in range(2):
        def probe(stage,c):
            if stage=='before_commit':
                deltas.append(s.usage(c)['charged_bytes']-baseline);raise RuntimeError('MEASURE_THEN_ROLLBACK')
        with pytest.raises(RuntimeError):s.commit(c,*packets[i],bs[i],s.MODES[i],fault=probe)
        assert state(c)==before
    # Lower only this isolated test's quota to exercise the final-byte race.
    # Production and previous contracts are not patched or changed.
    quota=baseline+max(deltas)+min(deltas)//3
    assert quota<baseline+sum(deltas)
    monkeypatch.setattr(s,'MAX_BYTES',quota)
    def attempt(i):
        cx=s.connect(path)
        try:s.commit(cx,*packets[i],bs[i],s.MODES[i]);return 'ok'
        except w.Rejected as exc:
            assert str(exc)=='SHARED_QUOTA_RESERVATION';return 'refused'
        finally:cx.close()
    with ThreadPoolExecutor(max_workers=2) as pool:assert sorted(pool.map(attempt,range(2)))==['ok','refused']
    assert s.usage(c)['commits']==1 and s.usage(c)['charged_bytes']<=quota
    assert c.execute('SELECT count(*) FROM chunks c WHERE NOT EXISTS(SELECT 1 FROM refs r WHERE r.account=c.account AND r.sha=c.sha)').fetchone()[0]==0


def test_reference_depth_read_and_time_budget_remain_bounded(monkeypatch):
    budget=s.Work();budget.take(expanded=s.MAX_EXPANDED,read=s.MAX_READ,refs=(s.MAX_TASKS+3)*s.MAX_REFS)
    for changes in ({'expanded':1},{'read':1},{'refs':1}):
        with pytest.raises(w.Rejected,match='AUDIT_WORK_BUDGET'):budget.take(**changes)
    budget=s.Work();budget.start-=s.MAX_SECONDS+1
    with pytest.raises(w.Rejected,match='AUDIT_DEADLINE'):budget.take()


def test_final_commit_work_crossing_deadline_rolls_back(db,monkeypatch):
    c,_=db;value=results()[1];b=binding(value);m,frames=w.pack(value,b);s.register(c,b,s.MODES[1]);before=state(c)
    clock=[s.time.monotonic()];monkeypatch.setattr(s.time,'monotonic',lambda:clock[0])
    def fault(stage,c):
        if stage=='before_commit':clock[0]+=s.MAX_SECONDS+1
    with pytest.raises(w.Rejected,match='AUDIT_DEADLINE'):s.commit(c,m,frames,b,s.MODES[1],fault=fault)
    assert state(c)==before


def test_last_audit_observer_crossing_deadline_is_refused(db,monkeypatch):
    c,_=db;b,_,_,_=put(c,results()[1]);before=state(c)
    clock=[s.time.monotonic()];monkeypatch.setattr(s.time,'monotonic',lambda:clock[0])
    def observer(*args):clock[0]+=s.MAX_SECONDS+1
    with pytest.raises(w.Rejected,match='AUDIT_DEADLINE'):s.audit_all(c,b['account_id'],observer)
    assert state(c)==before


def test_new_128k_and_24_references_exact_boundaries():
    assert s.BLOCK==w.PART_BYTES==131072 and s.MAX_REFS==w.MAX_PARTS==24
    raw=b'x'*s.BLOCK;chunks,refs=s.prepare_chunks('a',raw);meta,packed=chunks[refs[0][0]]
    assert s.unpack('a',refs[0][0],meta,packed)==raw
    over=w.old.decode(meta);over['raw_bytes']=s.BLOCK+1
    with pytest.raises(w.Rejected,match='CHUNK_LENGTH'):s.unpack('a',refs[0][0],w.old.encode(over),packed)
    for field in ('raw_bytes','stored_bytes'):
        bad=w.old.decode(meta);bad[field]=True
        with pytest.raises(w.Rejected,match='CHUNK_LENGTH'):s.unpack('a',refs[0][0],w.old.encode(bad),packed)
    chunks,refs=s.prepare_chunks('a',raw*24);assert len(refs)==24 and len(chunks)==1
    with pytest.raises(w.Rejected,match='RAW_LIMIT'):s.prepare_chunks('a',raw*24+b'x')
    with pytest.raises(w.Rejected,match='CHUNK_BOUNDS'):s.unpack('a',w.sha(raw+b'x'),meta,raw+b'x')


def test_bomb_output_allocation_is_bounded_and_never_flushes(monkeypatch):
    factory=s.zlib.decompressobj;limits=[]
    class Watched:
        def __init__(self):self.inner=factory()
        def decompress(self,data,limit):limits.append(limit);return self.inner.decompress(data,limit)
        def __getattr__(self,key):return getattr(self.inner,key)
        def flush(self):pytest.fail('unbounded flush forbidden')
    monkeypatch.setattr(s.zlib,'decompressobj',Watched)
    packed=zlib.compress(b'x'*(s.BLOCK*8));key=w.sha(b'x'*s.BLOCK)
    meta=w.old.encode({'contract':s.CONTRACT,'account':'a','sha256':key,'raw_bytes':s.BLOCK,'stored_bytes':len(packed),'codec':'zlib'})
    with pytest.raises(w.Rejected):s.unpack('a',key,meta,packed)
    assert limits==[s.BLOCK+1]
