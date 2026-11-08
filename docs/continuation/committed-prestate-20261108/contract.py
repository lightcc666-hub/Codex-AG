"""Isolated committed-parent input contract. NOT production authentication.

Fresh private database only. The local synthetic controller registers frozen
context/source, then input-only requests; no expected result hash is accepted.
The existing reference CAS implementation is loaded in a private module with a
new schema/marker. Old files, databases, protocols and application remain intact.
"""
import copy
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import uuid
from contextvars import ContextVar

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT))
_loaded_sources = {}


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    value = importlib.util.module_from_spec(spec)
    source = path.read_bytes()
    _loaded_sources[str(path.relative_to(ROOT))] = hashlib.sha256(source).hexdigest()
    exec(compile(source, str(path), 'exec'), value.__dict__)
    return value


base = module('private_committed_cas', HERE.parent/'cas-result-store-20261108/store.py')
bridge = module('private_committed_bridge', HERE.parent/'segmented-previous-bridge-20261108/bridge.py')
w = base.w
# Direct modules above execute exactly the bytes hashed here. Imported engine
# files are additionally pinned by bridge.code_check(); this is source identity,
# not protection against hostile Python monkeypatching or local file rollback.
for path in (Path(__file__), Path(w.shadow_engine.__file__)):
    _loaded_sources[str(path.relative_to(ROOT))] = w.sha(path.read_bytes())
CONTRACT = 'ISOLATED_COMMITTED_PRESTATE_V1'
AUTHORITY = 'LOCAL_SYNTHETIC_REGISTRY_NOT_APPLICATION_AUTH'
base.CONTRACT = 'ISOLATED_COMMITTED_PRESTATE_STORE_V1'
CONTEXTS = 'prestate_contexts'
REQUESTS = 'prestate_requests'
base.DDL = dict(base.DDL)
base.DDL[CONTEXTS] = f"CREATE TABLE {CONTEXTS}(account TEXT PRIMARY KEY REFERENCES policies(account),meta BLOB NOT NULL CHECK(typeof(meta)='blob' AND length(meta)<=4096),frozen BLOB NOT NULL CHECK(typeof(frozen)='blob' AND length(frozen)<=2097152),source BLOB NOT NULL CHECK(typeof(source)='blob' AND length(source)<=2097152))"
base.DDL[REQUESTS] = f"CREATE TABLE {REQUESTS}(run TEXT PRIMARY KEY,account TEXT NOT NULL REFERENCES policies(account),day TEXT NOT NULL,fence INTEGER NOT NULL CHECK(fence=1),packet BLOB NOT NULL CHECK(typeof(packet)='blob' AND length(packet)<=2097152),packet_sha TEXT NOT NULL,status TEXT NOT NULL CHECK(status IN ('READY','RUNNING','COMMITTED')),token TEXT NOT NULL,result_ref TEXT NOT NULL,UNIQUE(account,day))"
for table in (CONTEXTS, REQUESTS):
    ops = ('UPDATE', 'DELETE') if table == CONTEXTS else ('DELETE',)
    for op in ops:
        name = table + '_no_' + op.lower()
        base.DDL[name] = f"CREATE TRIGGER {name} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'prestate immutable'); END"
base.DDL['prestate_request_identity'] = f"CREATE TRIGGER prestate_request_identity BEFORE UPDATE OF run,account,day,fence,packet,packet_sha ON {REQUESTS} BEGIN SELECT RAISE(ABORT,'prestate identity immutable'); END"
base.TABLES = (*base.TABLES, CONTEXTS, REQUESTS)
_raw_usage = base.usage
_Work = base.Work
_active_work = ContextVar('isolated_prestate_work', default=None)
base.Work = lambda: _active_work.get() if _active_work.get() is not None else _Work()


def usage(c):
    value = _raw_usage(c)
    count = c.execute(f'SELECT count(*) FROM {REQUESTS}').fetchone()[0]
    # Each request reserves its future execution token and commit ref, and the
    # longest status, at registration. Tasks do not double-charge attempt count.
    reserve = c.execute(f'SELECT coalesce(sum(64-length(token)+64-length(result_ref)+9-length(status)),0) FROM {REQUESTS}').fetchone()[0]
    w.require(count <= base.MAX_TASKS and value['tasks'] <= count and reserve >= 0, 'REQUEST_COUNT')
    w.require(not c.execute(f'SELECT 1 FROM tasks t LEFT JOIN {REQUESTS} r ON r.run=t.run WHERE r.run IS NULL').fetchone(), 'UNREGISTERED_RESULT')
    w.require(value['charged_bytes'] + reserve <= base.MAX_BYTES, 'SHARED_PRESTATE_QUOTA')
    return {**value, 'requests':count, 'reserved_request_bytes':reserve,
            'charged_bytes':value['charged_bytes'] + reserve}


base.usage = usage


def code_identity():
    base.code_check(); bridge.code_check()
    sources = {**base.PINS, **bridge.compact.PINS,
               **{str(path.relative_to(ROOT)):sha for path,sha in bridge.PINS.items()}, **_loaded_sources}
    w.require(all(w.sha((ROOT/path).read_bytes()) == sha for path,sha in sources.items()), 'CODE_LOADED_CHANGED')
    return w.digest(sources)


def connect(path, *, create=False):
    return base.connect(path, create=create)


def register_context(c, frozen, rows, strategy_id, owner_sha, *, start_date):
    """Trusted fixture-controller setup, never an API/permission credential."""
    code = code_identity(); frozen_raw = w.old.encode(frozen); source_raw = w.old.encode(rows)
    account = frozen['account']['id']
    w.require(type(rows) is list and rows and w.is_sha(owner_sha) and start_date in frozen['session_dates'], 'CONTEXT')
    w.shadow_engine._validate(frozen)
    meta = {'authority':AUTHORITY,'strategy_id':strategy_id,'source_sha256':w.sha(source_raw),
            'frozen_sha256':w.sha(frozen_raw),'owner_sha256':owner_sha,'code_identity':code,'start_date':start_date,
            'context_sha256':w.digest([account,strategy_id,w.sha(frozen_raw),w.sha(source_raw),owner_sha,code,start_date])}
    def work():
        w.require(c.execute('SELECT 1 FROM policies WHERE account=?',(account,)).fetchone() is None, 'NEW_CONTEXT_ONLY')
        c.execute('INSERT INTO policies VALUES(?,?)',(account,w.old.encode({'strategy_id':strategy_id,
            'source_sha256':meta['source_sha256'],'owner_sha256':owner_sha,'active':True,'synthetic':True})))
        c.execute(f'INSERT INTO {CONTEXTS} VALUES(?,?,?,?)',(account,w.old.encode(meta),frozen_raw,source_raw))
        return meta
    return base.transaction(c, work)


def context(c, account, meter):
    sizes = c.execute(f'SELECT length(meta),length(frozen),length(source) FROM {CONTEXTS} WHERE account=?',(account,)).fetchone()
    w.require(sizes is not None and 0<sizes[0]<=4096 and all(0<n<=w.old.MAX_BYTES for n in sizes[1:]), 'CONTEXT_BOUNDS')
    meter.take(read=sum(sizes), expanded=sum(sizes))
    raw = c.execute(f'SELECT meta,frozen,source FROM {CONTEXTS} WHERE account=?',(account,)).fetchone()
    meta, frozen, rows = (w.old.decode(x) for x in raw)
    w.require(meta['authority']==AUTHORITY and meta['code_identity']==code_identity()
        and meta['source_sha256']==w.sha(raw[2]) and meta['frozen_sha256']==w.sha(raw[1])
        and meta['context_sha256']==w.digest([account,meta['strategy_id'],w.sha(raw[1]),w.sha(raw[2]),meta['owner_sha256'],meta['code_identity'],meta['start_date']])
        and frozen['account']['id']==account and type(rows) is list, 'CONTEXT_BINDING')
    base.old.policy(c, {**meta,'account_id':account})
    return meta, frozen, rows


def request(c, run):
    lengths = c.execute(f'SELECT length(packet),length(token),length(result_ref) FROM {REQUESTS} WHERE run=?',(run,)).fetchone()
    w.require(lengths is not None and 0<lengths[0]<=w.old.MAX_BYTES and all(0<=n<=64 for n in lengths[1:]), 'REQUEST_BOUNDS')
    names = ('run','account','day','fence','packet','packet_sha','status','token','result_ref')
    row = dict(zip(names,c.execute(f'SELECT * FROM {REQUESTS} WHERE run=?',(run,)).fetchone()))
    packet = w.old.decode(row['packet'])
    w.require(type(packet) is dict and set(packet)=={'contract','authority','scope','context_ref','parent_ref','day','at','production_eligible'}, 'PACKET_FIELDS')
    w.require(packet['contract']==CONTRACT and packet['authority']==AUTHORITY and packet['production_eligible'] is False
        and w.sha(row['packet'])==row['packet_sha'] and packet['scope']['run_id']==run
        and packet['scope']['account_id']==row['account'] and packet['scope']['fence']==row['fence']==1
        and packet['day']==row['day'], 'REQUEST_IDENTITY')
    w.old.validate_scope(packet['scope'])
    return row, packet


def parent(c, packet, meter):
    meta, frozen, rows = context(c, packet['scope']['account_id'], meter)
    w.require(meta['context_sha256']==packet['context_ref'] and meta['strategy_id']==packet['scope']['strategy_id'], 'REQUEST_CONTEXT')
    head = base.history(c, packet['scope']['account_id'], meter)
    w.require((head['commit_sha256'] if head else None)==packet['parent_ref'], 'CURRENT_HEAD_REQUIRED')
    if head:
        stored = c.execute('SELECT binding FROM tasks WHERE run=?',(head['run_id'],)).fetchone()
        w.require(stored is not None, 'PARENT_TASK')
        binding = w.old.decode(stored[0]); raw, full, receipt = base.load(c, binding, meter)
        w.require(binding['account_id']==packet['scope']['account_id'] and binding['strategy_id']==meta['strategy_id']
            and binding['frozen_sha256']==meta['frozen_sha256'] and receipt['commit_sha256']==packet['parent_ref'], 'PARENT_SCOPE')
        day_index = frozen['session_dates'].index(binding['trade_date']) + 1
    else:
        raw = full = None
        day_index = frozen['session_dates'].index(meta['start_date'])
    w.require(day_index<len(frozen['session_dates']) and frozen['session_dates'][day_index]==packet['day'], 'NEXT_SESSION')
    return meta, frozen, rows, raw, full


def reserve(c, account, run, day, at, *, operation='advance'):
    w.require(type(run) is str and 0<len(run)<=128 and operation in ('advance','gap'), 'REQUEST_ARGUMENTS')
    def work():
        meter=base.Work();meta,frozen,rows=context(c,account,meter)
        existing=c.execute(f'SELECT packet FROM {REQUESTS} WHERE run=?',(run,)).fetchone()
        head=base.history(c,account,meter)
        packet={'contract':CONTRACT,'authority':AUTHORITY,
            'scope':{'account_id':account,'strategy_id':meta['strategy_id'],'run_id':run,'fence':1,'operation':operation},
            'context_ref':meta['context_sha256'],'parent_ref':head['commit_sha256'] if head else None,
            'day':day,'at':at,'production_eligible':False}
        if existing:
            old=w.old.decode(existing[0]);w.require(all(old[k]==packet[k] for k in ('scope','day','at','context_ref')), 'REQUEST_CONFLICT')
            return existing[0]
        w.require(operation=='advance' or head is not None, 'GAP_GENESIS')
        parent(c,packet,meter)
        w.require(not c.execute(f'SELECT 1 FROM {REQUESTS} WHERE account=? AND status="RUNNING"',(account,)).fetchone(), 'UNKNOWN_RUN_BLOCKED')
        raw=w.old.encode(packet)
        c.execute(f'INSERT INTO {REQUESTS} VALUES(?,?,?,?,?,?,?,?,?)',(run,account,day,1,raw,w.sha(raw),'READY','',''))
        meter.take();return raw
    return base.transaction(c, work)


def completed(c, run, meter):
    row,packet=request(c,run);meta,_,_=context(c,row['account'],meter)
    base.history(c,row['account'],meter)
    found=c.execute('SELECT binding FROM tasks WHERE run=?',(run,)).fetchone();w.require(found is not None,'COMMIT_MISSING')
    binding=w.old.decode(found[0]);raw,value,receipt=base.load(c,binding,meter)
    w.require(row['status']=='COMMITTED' and row['result_ref']==receipt['commit_sha256']
        and all(binding[k]==v for k,v in packet['scope'].items()) and binding['trade_date']==packet['day']
        and packet['context_ref']==meta['context_sha256']
        and all(binding[k]==meta[k] for k in ('strategy_id','source_sha256','owner_sha256','frozen_sha256'))
        and binding['input_sha256']==row['packet_sha'] and binding['parent_commit_sha256']==packet['parent_ref'], 'COMPLETED_BINDING')
    return raw,value,receipt


def execute(c, run, *, supplied_packet=None, fault=lambda stage,c:None):
    code_identity();meter=base.Work();token=uuid.uuid4().hex+uuid.uuid4().hex
    def begin():
        row,packet=request(c,run)
        if supplied_packet is not None:w.require(supplied_packet==row['packet'],'CALLER_PACKET_CHANGED')
        if row['status']=='COMMITTED':return ('COMMITTED',completed(c,run,meter))
        w.require(row['status']=='READY','UNKNOWN_RUN_BLOCKED')
        values=parent(c,packet,meter)
        c.execute(f'UPDATE {REQUESTS} SET status="RUNNING",token=? WHERE run=?',(token,run))
        return row,packet,values
    start=base.transaction(c,begin,final_check=meter.take)
    if start[0]=='COMMITTED':return (*start[1],{'replayed':True,'real_forward_days':0})
    row,packet,(meta,frozen,rows,prior_raw,full)=start
    operation=packet['scope']['operation'];projected=bridge.projection(full) if full else None
    body={'frozen':frozen,'previous':projected,'session_date':packet['day']}
    if operation=='advance':
        body.update(new_rows=[r for r in rows if (r['date']<=packet['day'] if full is None else r['date']==packet['day'])],
                    server_decision_at=packet['at'],mode='BACKFILL')
    else:body['recovered_at']=packet['at']
    compact_raw=w.old.encode(body);meter.take(read=len(row['packet']),expanded=len(compact_raw))
    aliases={'accepted_rows':projected['accepted_rows'] if projected else [],
             'accepted_batches':projected['accepted_batches'] if projected else []}
    fault('before_compute',c)
    result=(w.shadow_engine.advance_shadow if operation=='advance' else w.shadow_engine.recover_missing_session)(**body,**aliases)
    fault('after_compute',c);meter.take()
    raw=w.canonical(result)
    binding={**packet['scope'],'trade_date':packet['day'],'input_sha256':row['packet_sha'],
        'frozen_sha256':meta['frozen_sha256'],'source_sha256':meta['source_sha256'],'owner_sha256':meta['owner_sha256'],
        'parent_commit_sha256':packet['parent_ref'],'result_sha256':w.sha(raw)}
    manifest,frames=w.pack(result,binding)
    # Bound original serialization, framed output and commit's initial decode;
    # stored reconstruction/ancestry are charged separately by base.load().
    meter.take(expanded=3*len(raw),read=len(manifest)+sum(map(len,frames)))
    # Registration is NOT publication. Recheck live controls/head here; commit
    # independently reconstructs the whole chain and matches this exact parent
    # receipt in its write transaction. No redundant third history expansion.
    def before_registration():
        live,current=request(c,run)
        w.require(live['status']=='RUNNING' and live['token']==token and live['packet']==row['packet'],'EXECUTION_FENCE')
        context(c,live['account'],meter)
        current_head=base.old.head(c,live['account'])
        w.require((current_head['commit_sha256'] if current_head else None)==current['parent_ref'],'PARENT_CHANGED')
    base.transaction(c,before_registration,final_check=meter.take)
    base.register(c,binding,'CAS_ZLIB_128K')
    def publish(stage, conn):
        if stage=='after_commit':return
        live,current=request(conn,run)
        w.require(live['status']=='RUNNING' and live['token']==token and live['packet']==row['packet'],'EXECUTION_FENCE')
        context(conn,live['account'],meter)
        fault(stage,conn)
        if stage=='before_commit':
            saved=conn.execute('SELECT receipt FROM commits WHERE run=?',(run,)).fetchone();w.require(saved is not None,'COMMIT_MISSING')
            receipt=w.old.decode(saved[0])
            conn.execute(f'UPDATE {REQUESTS} SET status="COMMITTED",result_ref=? WHERE run=?',(receipt['commit_sha256'],run))
            usage(conn);meter.take()
    meter_token=_active_work.set(meter)
    try:receipt=base.commit(c,manifest,frames,binding,'CAS_ZLIB_128K',fault=publish)
    finally:_active_work.reset(meter_token)
    fault('after_commit',c)
    # commit() already rereconstructed the complete stored bytes, head and
    # ledger in its publication transaction. Returning those same immutable
    # bytes does not grant another task or claim the head stayed current.
    # A later replay/new process takes the full completed() verification path.
    w.require(w.sha(raw)==receipt['result_sha256'],'COMMIT_ACK')
    return raw,result,receipt,{'replayed':False,'wire_bytes':len(row['packet']),'compact_compute_bytes':len(compact_raw),
        'parent_bytes':len(prior_raw) if prior_raw else 0,'read_bytes':meter.read,'expanded_bytes':meter.expanded,
        'production_eligible':False,'real_forward_days':0}
