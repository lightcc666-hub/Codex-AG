"""Independent bounded reference store. Test goldens are NOT authentication.

New database only; RAW and account-local compressed CAS share an 8MiB/64-task
budget. No production imports, schema migration, deletion or runtime authority.
"""
import copy
import os
from pathlib import Path
import sqlite3
import sys
import time
import zlib

HERE=Path(__file__).resolve().parent
ROOT=HERE.parents[2]
sys.path[:0]=[str(HERE.parent/'segmented-result-prototype-20261108'),str(ROOT)]
import codec as w
import reference_store as old
from apps.api import shadow_packed_audit as block_codec

CONTRACT='ISOLATED_CAS_RESULT_STORE_V1'
MODES=('RAW_SEGMENTS','CAS_ZLIB_128K')
MAX_TASKS=64;MAX_ACCOUNTS=4;MAX_BYTES=8*1024*1024
BLOCK=w.PART_BYTES;MAX_REFS=w.MAX_PARTS
MAX_EXPANDED=256*1024*1024;MAX_READ=256*1024*1024;MAX_SECONDS=180
PINS={
    'apps/api/shadow_packed_audit.py':'0574021608699905f1e4cb55a206bc4a841b8bd6ac9e6f4bf7984b7864f95d69',
    'docs/continuation/segmented-result-prototype-20261108/codec.py':'f1678cb66c6d220c43b0a2b186c15ca9141d487daa5c22cba1dda6dc838ae261',
    'docs/continuation/segmented-result-prototype-20261108/reference_store.py':'a75d4f4774c65c5df428985631f2ea70b562baab636a6e3da673276fe4f5031c',
}
DDL={k:old.DDL[k] for k in ('marker','policies','heads','parts','commits','ledger')}
DDL['tasks']="CREATE TABLE tasks(run TEXT PRIMARY KEY,account TEXT NOT NULL REFERENCES policies(account),binding BLOB NOT NULL CHECK(length(binding)<=4096),storage TEXT NOT NULL CHECK(storage IN ('RAW_SEGMENTS','CAS_ZLIB_128K')),status TEXT NOT NULL CHECK(status IN ('READY','COMMITTED')))"
DDL['chunks']=f'CREATE TABLE chunks(account TEXT NOT NULL REFERENCES policies(account),sha TEXT NOT NULL,meta BLOB NOT NULL CHECK(length(meta)<=4096),packed BLOB NOT NULL CHECK(length(packed) BETWEEN 1 AND {BLOCK}),PRIMARY KEY(account,sha))'
DDL['refs']=f'CREATE TABLE refs(run TEXT NOT NULL REFERENCES tasks(run),ordinal INTEGER NOT NULL CHECK(ordinal BETWEEN 0 AND {MAX_REFS-1}),account TEXT NOT NULL,sha TEXT NOT NULL,raw_size INTEGER NOT NULL CHECK(raw_size BETWEEN 1 AND {BLOCK}),PRIMARY KEY(run,ordinal),FOREIGN KEY(account,sha) REFERENCES chunks(account,sha))'
for table in ('parts','chunks','refs','commits','ledger'):
    for op in ('UPDATE','DELETE'):
        DDL[table+'_no_'+op.lower()]=f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'cas reference immutable'); END"
DDL['task_binding']="CREATE TRIGGER task_binding BEFORE UPDATE OF run,account,binding,storage ON tasks BEGIN SELECT RAISE(ABORT,'cas task immutable'); END"
DDL['task_delete']="CREATE TRIGGER task_delete BEFORE DELETE ON tasks BEGIN SELECT RAISE(ABORT,'cas tasks retained'); END"
TABLES=('marker','policies','heads','tasks','parts','chunks','refs','commits','ledger')


def code_check():
    w.require(all(w.sha((ROOT/p).read_bytes())==sha for p,sha in PINS.items()),'CODE_CHANGED')


def schema(c):
    actual=dict(c.execute("SELECT name,sql FROM sqlite_master WHERE type IN ('table','trigger') AND name NOT LIKE 'sqlite_%'"))
    w.require(actual==DDL and c.execute('SELECT contract FROM marker').fetchall()==[(CONTRACT,)],'CAS_SCHEMA')


def connect(path,create=False):
    root=Path(os.environ['CAS_RESULT_TEST_ROOT']).resolve();path=Path(path).absolute()
    w.require(str(root).startswith('/tmp/ag-cas-result-') and path.parent.resolve().is_relative_to(root)
        and not path.is_symlink() and path.name.endswith('.cas.sqlite'),'PRIVATE_TEST_PATH')
    if create:
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
    w.require(path.is_file() and path.stat().st_size<=16*1024*1024,'DB_SIZE')
    c=sqlite3.connect(path,isolation_level=None,timeout=10)
    if c.execute('PRAGMA page_size').fetchone()[0]!=4096:
        c.close();raise w.Rejected('PAGE_SIZE')
    c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA journal_mode=PERSIST');c.execute('PRAGMA synchronous=FULL')
    w.require(c.execute('PRAGMA max_page_count=4096').fetchone()[0]==4096,'PAGE_LIMIT')
    if create:
        c.execute('BEGIN IMMEDIATE')
        try:
            for sql in DDL.values():c.execute(sql)
            c.execute('INSERT INTO marker VALUES(?)',(CONTRACT,));c.commit()
        except BaseException:c.rollback();c.close();raise
    schema(c);code_check();return c


def row_bytes(row):
    total=0
    for value in row:
        w.require(type(value) in (bytes,str,int),'STORED_TYPE')
        total+=len(value.encode()) if type(value) is str else (len(value) if type(value) is bytes else 8)
    return total


def usage(c):
    # Count all columns, UTF-8 keys and integer slots, from actual records in the
    # same transaction. Pages/index/journal overhead has a separate physical cap.
    charged={}
    for table in TABLES:
        columns=c.execute('PRAGMA table_info('+table+')').fetchall()
        terms=['length(cast('+r[1]+' AS BLOB))' if r[2]!='INTEGER' else '8' for r in columns]
        charged[table]=c.execute('SELECT coalesce(sum('+ '+'.join(terms)+'),0) FROM '+table).fetchone()[0]
    tasks=c.execute('SELECT count(*) FROM tasks').fetchone()[0]
    accounts=c.execute('SELECT count(*) FROM policies').fetchone()[0]
    w.require(sum(charged.values())<=MAX_BYTES and tasks<=MAX_TASKS and accounts<=MAX_ACCOUNTS,'SHARED_QUOTA')
    w.require(c.execute('SELECT count(*) FROM refs').fetchone()[0]<=MAX_TASKS*MAX_REFS
        and c.execute('SELECT count(*) FROM chunks').fetchone()[0]<=MAX_TASKS*MAX_REFS,'REFERENCE_COUNT')
    return {'charged_bytes':sum(charged.values()),'by_table':charged,'tasks':tasks,'accounts':accounts,
        'commits':c.execute('SELECT count(*) FROM commits').fetchone()[0],
        'chunks':c.execute('SELECT count(*) FROM chunks').fetchone()[0],'references':c.execute('SELECT count(*) FROM refs').fetchone()[0]}


class Work:
    def __init__(self):self.expanded=0;self.read=0;self.references=0;self.start=time.monotonic()
    def take(self,expanded=0,read=0,refs=0):
        w.require(self.expanded+expanded<=MAX_EXPANDED and self.read+read<=MAX_READ
            and self.references+refs<=(MAX_TASKS+3)*MAX_REFS,'AUDIT_WORK_BUDGET')
        w.require(time.monotonic()-self.start<=MAX_SECONDS,'AUDIT_DEADLINE')
        self.expanded+=expanded;self.read+=read;self.references+=refs


def receipt(binding,manifest,value,storage):
    base={**old.receipt(binding,manifest,value),'contract':CONTRACT,'storage':storage,
        'scope_notice':'ISOLATED_CAS_REFERENCE_NOT_APPLICATION_COMMIT'}
    base.pop('commit_sha256')
    return {**base,'commit_sha256':w.sha(w.old.encode(base))}


def unpack(account,key,meta,packed):
    # Independent 128KiB decoder, using the same bounded stream checks as the
    # pinned 16KiB reference. Neither that decoder nor output limits change.
    w.require(type(meta) is bytes and 0<len(meta)<=4096 and type(packed) is bytes
        and 0<len(packed)<=BLOCK and w.is_sha(key),'CHUNK_BOUNDS')
    m=w.old.decode(meta)
    w.require(type(m) is dict and set(m)=={'contract','account','sha256','raw_bytes','stored_bytes','codec'}
        and m['contract']==CONTRACT and m['account']==account and m['sha256']==key,'CHUNK_IDENTITY')
    w.require(type(m['raw_bytes']) is int and 0<m['raw_bytes']<=BLOCK
        and type(m['stored_bytes']) is int and m['stored_bytes']==len(packed),'CHUNK_LENGTH')
    if m['codec']=='raw':raw=packed
    elif m['codec']=='zlib':
        try:
            decoder=zlib.decompressobj();raw=decoder.decompress(packed,m['raw_bytes']+1)
            w.require(len(raw)==m['raw_bytes'] and decoder.eof and not decoder.unused_data
                and not decoder.unconsumed_tail,'COMPRESSED_STREAM_BOUNDARY')
        except zlib.error as exc:raise w.Rejected('COMPRESSED_STREAM') from exc
    else:raise w.Rejected('CHUNK_CODEC')
    w.require(len(raw)==m['raw_bytes'] and w.sha(raw)==key,'CHUNK_DIGEST')
    return raw


def prepare_chunks(account,raw):
    w.require(type(raw) is bytes and 0<len(raw)<=w.MAX_RAW_BYTES,'RAW_LIMIT')
    chunks={};refs=[]
    for offset in range(0,len(raw),BLOCK):
        part=raw[offset:offset+BLOCK];key=w.sha(part);packed=zlib.compress(part,level=6)
        codec='zlib'
        if len(packed)>=len(part):packed=part;codec='raw'
        meta=w.old.encode({'contract':CONTRACT,'account':account,'sha256':key,'raw_bytes':len(part),'stored_bytes':len(packed),'codec':codec})
        chunks[key]=(meta,packed);refs.append((key,len(part)))
    w.require(len(refs)<=MAX_REFS,'REFERENCE_COUNT');return chunks,refs


def frame_parts(raw,manifest,m):
    identity=bytes.fromhex(w.sha(manifest))
    for i,description in enumerate(m['segments']):
        part=raw[description['offset']:description['offset']+description['bytes']]
        yield w.HEADER.pack(w.MAGIC,identity,i,description['offset'],description['bytes'],bytes.fromhex(description['sha256']))+part


def load(c,binding,work):
    task=c.execute('SELECT binding,storage,status FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
    w.require(task is not None and task[0]==w.old.encode(binding) and task[1] in MODES and task[2]=='COMMITTED','TASK_BINDING')
    size=c.execute('SELECT length(manifest),length(receipt) FROM commits WHERE run=?',(binding['run_id'],)).fetchone()
    w.require(size is not None and 0<size[0]<=w.MAX_MANIFEST and 0<size[1]<=4096,'COMMIT_SIZE')
    work.take(read=sum(size))
    manifest,stored=c.execute('SELECT manifest,receipt FROM commits WHERE run=?',(binding['run_id'],)).fetchone()
    m=w.manifest_check(manifest,binding);work.take(expanded=m['total_bytes'])
    if task[1]=='RAW_SEGMENTS':
        w.require(not c.execute('SELECT 1 FROM refs WHERE run=?',(binding['run_id'],)).fetchone(),'MIXED_TASK_STORAGE')
        sizes=c.execute('SELECT ordinal,length(frame) FROM parts WHERE run=? ORDER BY ordinal',(binding['run_id'],)).fetchall()
        w.require(len(sizes)==len(m['segments']) and all(i==n and length==w.HEADER.size+m['segments'][i]['bytes'] for i,(n,length) in enumerate(sizes)),'RAW_PARTS')
        work.take(read=sum(x[1] for x in sizes))
        frames=[x[0] for x in c.execute('SELECT frame FROM parts WHERE run=? ORDER BY ordinal',(binding['run_id'],))]
    else:
        w.require(not c.execute('SELECT 1 FROM parts WHERE run=?',(binding['run_id'],)).fetchone(),'MIXED_TASK_STORAGE')
        count=c.execute('SELECT count(*) FROM refs WHERE run=?',(binding['run_id'],)).fetchone()[0]
        w.require(count==(m['total_bytes']+BLOCK-1)//BLOCK and count<=MAX_REFS,'REF_LAYOUT')
        work.take(refs=count);pieces=[];total=0
        for i,(ordinal,account,key,length) in enumerate(c.execute('SELECT ordinal,account,sha,raw_size FROM refs WHERE run=? ORDER BY ordinal',(binding['run_id'],))):
            wanted=min(BLOCK,m['total_bytes']-total)
            w.require(ordinal==i and account==binding['account_id'] and w.is_sha(key) and length==wanted,'REF_IDENTITY')
            sizes=c.execute('SELECT length(meta),length(packed) FROM chunks WHERE account=? AND sha=?',(account,key)).fetchone()
            w.require(sizes is not None and 0<sizes[0]<=4096 and 0<sizes[1]<=BLOCK,'CHUNK_SIZE')
            work.take(read=sum(sizes));meta,packed=c.execute('SELECT meta,packed FROM chunks WHERE account=? AND sha=?',(account,key)).fetchone()
            piece=unpack(account,key,meta,packed);w.require(len(piece)==length,'REF_LENGTH');pieces.append(piece);total+=length
        raw=b''.join(pieces);w.require(len(raw)==m['total_bytes'] and w.sha(raw)==binding['result_sha256'],'WHOLE_RESULT')
        frames=frame_parts(raw,manifest,m)
    raw,value=w.reconstruct(manifest,frames,binding)
    expected=receipt(binding,manifest,value,task[1]);w.require(stored==w.old.encode(expected),'RECEIPT_BINDING')
    return raw,value,expected


def history(c,account,work,observer=lambda binding,raw,receipt:None):
    current=old.head(c,account);ledger=old.ledger_rows(c,account)
    total=c.execute("SELECT count(*) FROM tasks WHERE account=? AND status='COMMITTED'",(account,)).fetchone()[0]
    if current is None:
        w.require(total==0 and not ledger,'UNBOUND_HEAD');return None
    by_sha={}
    for run,body in c.execute('SELECT run,receipt FROM commits'):
        w.require(len(body)<=4096,'RECEIPT_SIZE');r=w.old.decode(body);key=r.get('commit_sha256')
        w.require(w.is_sha(key) and key not in by_sha,'COMMIT_IDENTITY');by_sha[key]=run
    run=current.get('run_id');seen=set();later=None;latest_frozen=None
    while run is not None:
        work.take();w.require(run not in seen and len(seen)<MAX_TASKS,'ANCESTOR_CYCLE');seen.add(run)
        found=c.execute('SELECT binding FROM tasks WHERE run=?',(run,)).fetchone();w.require(found is not None,'ANCESTOR_TASK')
        binding=w.old.decode(found[0]);w.check_binding(binding);old.policy(c,binding)
        w.require(binding['account_id']==account and binding['strategy_id']==current['strategy_id'],'ANCESTOR_ACCOUNT')
        raw,value,r=load(c,binding,work)
        if later is None:
            w.require(w.old.encode(current)==w.old.encode(old.result_head(binding,value,r)) and ledger==value['canonical_ledger'],'HEAD_FULL_BINDING')
            latest_frozen=binding['frozen_sha256']
        else:
            w.require(binding['trade_date']<later['trade_date'] and binding['fence']<=later['fence'],'ANCESTOR_ORDER')
        w.require(binding['frozen_sha256']==latest_frozen and ledger[:len(value['canonical_ledger'])]==value['canonical_ledger'],'ANCESTOR_LEDGER_OR_FROZEN')
        observer(copy.deepcopy(binding),raw,copy.deepcopy(r));work.take();later=binding
        parent=binding['parent_commit_sha256']
        w.require(parent is None or parent in by_sha,'ANCESTOR_MISSING');run=by_sha[parent] if parent else None
        del raw,value,r
    w.require(len(seen)==total,'ORPHAN_COMMIT')
    return current


def transaction(c,work,final_check=lambda:None):
    w.require(not c.in_transaction,'OUTER_TRANSACTION');c.execute('BEGIN IMMEDIATE')
    try:
        schema(c);usage(c);result=work();usage(c);final_check();c.commit();return result
    except BaseException:c.rollback();raise


def register(c,binding,storage):
    w.check_binding(binding);w.require(storage in MODES,'STORAGE_MODE')
    def work():
        existing=c.execute('SELECT binding,storage FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
        if existing:
            w.require(existing==(w.old.encode(binding),storage),'TASK_CONFLICT');old.policy(c,binding);return
        w.require(usage(c)['tasks']<MAX_TASKS,'TASK_QUOTA')
        if not c.execute('SELECT 1 FROM policies WHERE account=?',(binding['account_id'],)).fetchone():
            w.require(binding['parent_commit_sha256'] is None,'NEW_ACCOUNT_PARENT')
            c.execute('INSERT INTO policies VALUES(?,?)',(binding['account_id'],w.old.encode({'strategy_id':binding['strategy_id'],
                'source_sha256':binding['source_sha256'],'owner_sha256':binding['owner_sha256'],'active':True,'synthetic':True})))
        old.policy(c,binding)
        # Registration is metadata only. The expensive complete head/ancestry
        # verification happens at commit; registration never grants publication.
        head=old.head(c,binding['account_id'])
        w.require((head['commit_sha256'] if head else None)==binding['parent_commit_sha256'],'REGISTER_PARENT')
        c.execute('INSERT INTO tasks VALUES(?,?,?,?,?)',(binding['run_id'],binding['account_id'],w.old.encode(binding),storage,'READY'))
    return transaction(c,work)


def commit(c,manifest,frames,binding,storage,*,fault=lambda stage,c:None):
    meter=Work();code_check();w.check_binding(binding);w.require(storage in MODES,'STORAGE_MODE')
    captured=[];wire=0
    for frame in frames:
        w.require(type(frame) is bytes and w.HEADER.size<len(frame)<=w.HEADER.size+w.PART_BYTES and len(captured)<w.MAX_PARTS,'FRAME_BUDGET')
        wire+=len(frame);w.require(wire<=w.MAX_WIRE_BYTES,'WIRE_BUDGET');captured.append(frame)
    raw,value=w.reconstruct(manifest,tuple(captured),binding)
    chunks,refs=prepare_chunks(binding['account_id'],raw) if storage=='CAS_ZLIB_128K' else ({},[])
    def work():
        meter.take();old.policy(c,binding)
        task=c.execute('SELECT binding,storage,status FROM tasks WHERE run=?',(binding['run_id'],)).fetchone()
        w.require(task is not None and task[:2]==(w.old.encode(binding),storage),'TASK_BINDING')
        previous=history(c,binding['account_id'],meter)
        if task[2]=='COMMITTED':
            saved,_,r=load(c,binding,meter);w.require(saved==raw and r['manifest_sha256']==w.sha(manifest),'IDEMPOTENCY_CONFLICT');return r
        w.require(task[2]=='READY' and (previous['commit_sha256'] if previous else None)==binding['parent_commit_sha256'],'STALE_PARENT')
        ledger=old.ledger_rows(c,binding['account_id']);proposed=value['canonical_ledger']
        w.require(proposed[:len(ledger)]==ledger,'LEDGER_PREFIX')
        if previous:
            prior=w.old.decode(c.execute('SELECT binding FROM tasks WHERE run=?',(previous['run_id'],)).fetchone()[0])
            w.require(prior['trade_date']<binding['trade_date'] and prior['fence']<=binding['fence']
                and prior['frozen_sha256']==binding['frozen_sha256'],'PARENT_ORDER_OR_FROZEN')
        committed=receipt(binding,manifest,value,storage);head=old.result_head(binding,value,committed)
        run=binding['run_id'];account=binding['account_id'];new_chunks=[]
        for key,(meta,packed) in chunks.items():
            existing=c.execute('SELECT meta,packed FROM chunks WHERE account=? AND sha=?',(account,key)).fetchone()
            if existing:
                meter.take(expanded=2*w.old.decode(meta)['raw_bytes'],read=len(meta)+len(packed)+len(existing[0])+len(existing[1]),refs=2)
                w.require(unpack(account,key,*existing)==unpack(account,key,meta,packed),'CHUNK_CONFLICT')
            else:new_chunks.append((account,key,meta,packed))
        part_rows=[(run,i,frame) for i,frame in enumerate(captured)] if storage=='RAW_SEGMENTS' else []
        ref_rows=[(run,i,account,key,length) for i,(key,length) in enumerate(refs)]
        ledger_rows=[(account,i,event['event_id'],w.old.encode(event),run) for i,event in enumerate(proposed[len(ledger):],len(ledger))]
        addition=sum(row_bytes(row) for row in new_chunks+part_rows+ref_rows+ledger_rows)
        addition+=row_bytes((run,manifest,w.old.encode(committed)))+row_bytes((account,w.old.encode(head)))+len('COMMITTED')
        w.require(usage(c)['charged_bytes']+addition<=MAX_BYTES,'SHARED_QUOTA_RESERVATION')
        c.executemany('INSERT INTO chunks VALUES(?,?,?,?)',new_chunks);fault('after_chunks',c)
        c.executemany('INSERT INTO refs VALUES(?,?,?,?,?)',ref_rows);c.executemany('INSERT INTO parts VALUES(?,?,?)',part_rows);fault('after_refs',c)
        c.executemany('INSERT INTO ledger VALUES(?,?,?,?,?)',ledger_rows);fault('after_ledger',c)
        c.execute('INSERT INTO commits VALUES(?,?,?)',(run,manifest,w.old.encode(committed)))
        c.execute('INSERT INTO heads VALUES(?,?) ON CONFLICT(account) DO UPDATE SET body=excluded.body',(account,w.old.encode(head)))
        c.execute("UPDATE tasks SET status='COMMITTED' WHERE run=?",(run,));fault('after_head_receipt',c)
        saved,_,r=load(c,binding,meter);w.require(saved==raw and r==committed,'ATOMIC_RECONSTRUCTION')
        w.require(old.ledger_rows(c,account)==proposed,'ATOMIC_LEDGER')
        old.policy(c,binding);usage(c);fault('before_commit',c);old.policy(c,binding);return committed
    result=transaction(c,work,final_check=meter.take);fault('after_commit',c);return result


def audit_all(c,account,observer=lambda binding,raw,receipt:None):
    w.require(not c.in_transaction,'OUTER_TRANSACTION');c.execute('BEGIN')
    try:
        schema(c);stats=usage(c);meter=Work();history(c,account,meter,observer);meter.take();c.commit()
        return {**stats,'expanded_bytes':meter.expanded,'read_bytes':meter.read,'seconds':time.monotonic()-meter.start}
    except BaseException:c.rollback();raise


def control(c,account,**changes):
    w.require(set(changes)<= {'active','source_sha256','owner_sha256'},'CONTROL_FIELDS')
    if 'active' in changes:w.require(type(changes['active']) is bool,'CONTROL_TYPE')
    for key in set(changes)-{'active'}:w.require(w.is_sha(changes[key]),'CONTROL_SHA')
    def work():
        value=w.old.decode(c.execute('SELECT body FROM policies WHERE account=?',(account,)).fetchone()[0]);value.update(changes)
        c.execute('UPDATE policies SET body=? WHERE account=?',(w.old.encode(value),account))
    return transaction(c,work)
