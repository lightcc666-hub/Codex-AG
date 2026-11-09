"""Isolated daily delta archive. No production registration, auth or migration.
Synthetic source table models serialized governance only, never a source grant.
Every audit reads all ancestors freshly and reconstructs every canonical pair.
"""
import hashlib
import json
import sqlite3
import time
import zlib
from contextlib import contextmanager

from apps.api import shadow_inputs as inputs, shadow_segmented_result as segments
from apps.api import shadow_parent_chain as chain

CONTRACT='ISOLATED_DAILY_DELTA_V1'
MAX_STORED=16*1024*1024
MAX_PACKET=inputs.MAX_BYTES
ZERO='0'*64
MISSING=object()

class Refusal(ValueError):pass

def need(ok,code):
    if not ok:raise Refusal(code)

def sha(raw):return hashlib.sha256(raw).hexdigest()

def canonical(x,kind='input',meter=None):
    raw=inputs.encode(x) if kind=='input' else segments.encode(x)
    if meter is not None:meter.charge('canonical_rebuilt',len(raw))
    return raw

def equal(a,b):
    if type(a) is not type(b):return False
    if type(a) is dict:return a.keys()==b.keys() and all(equal(a[k],b[k]) for k in a)
    if type(a) is list:return len(a)==len(b) and all(equal(x,y) for x,y in zip(a,b))
    if type(a) is float:return json.dumps(a,allow_nan=False)==json.dumps(b,allow_nan=False)
    return a==b

def delta(old,new):
    if old is not MISSING and equal(old,new):return ['same']
    if type(old) is dict and type(new) is dict:
        return ['object',{k:delta(old.get(k,MISSING),new[k]) for k in sorted(new) if k not in old or not equal(old[k],new[k])},sorted(old.keys()-new.keys())]
    if type(old) is list and type(new) is list and len(new)>=len(old) and all(equal(a,b) for a,b in zip(old,new)):
        return ['append',len(old),new[len(old):]]
    return ['replace',new]

def apply(old,patch,depth=0,counter=None):
    counter=[0] if counter is None else counter;counter[0]+=1
    need(depth<=inputs.MAX_DEPTH and counter[0]<=inputs.MAX_NODES,'PATCH_TREE')
    need(type(patch) is list and patch and type(patch[0]) is str,'PATCH')
    op=patch[0]
    if op=='same':need(len(patch)==1 and old is not MISSING,'SAME');return old
    if op=='replace':need(len(patch)==2,'REPLACE');return patch[1]
    if op=='append':
        need(len(patch)==3 and type(old) is list and type(patch[1]) is int and patch[1]==len(old) and type(patch[2]) is list,'APPEND')
        need(len(old)+len(patch[2])<=inputs.MAX_NODES,'APPEND_BOUNDS');return old+patch[2]
    need(op=='object' and len(patch)==3 and type(old) is dict and type(patch[1]) is dict and type(patch[2]) is list,'OBJECT')
    changes,deletes=patch[1:]
    need(all(type(k) is str for k in deletes) and deletes==sorted(set(deletes)) and set(deletes)<=old.keys() and not set(deletes)&changes.keys(),'DELETE')
    value={k:v for k,v in old.items() if k not in deletes}
    for k,v in changes.items():value[k]=apply(old.get(k,MISSING),v,depth+1,counter)
    return value

class Meter:
    def __init__(self):
        self.start=time.monotonic();self.counts={k:0 for k in ('stored_read','delta_expanded','canonical_rebuilt','sha_bytes','nodes','references')}
    def charge(self,kind,n):
        self.counts[kind]+=n;c=self.counts
        # Old 128MiB read/expand limit is NOT reset per day. Rebuilt canonical
        # bytes additionally count here, even though legacy excludes most JSON.
        need(c['stored_read']+c['delta_expanded']+c['canonical_rebuilt']<=chain.MAX_READ_BYTES,'WORK_BYTES')
        need(c['nodes']<=chain.MAX_NODES and c['references']<=chain.MAX_REFERENCES,'CHAIN_BOUNDS')
        need(time.monotonic()-self.start<=chain.SECONDS,'WORK_TIME')
    def digest(self,raw):self.charge('sha_bytes',len(raw));return sha(raw)

SCHEMA=[
'CREATE TABLE records(seq INTEGER NOT NULL,account TEXT NOT NULL,strategy TEXT NOT NULL,run TEXT NOT NULL,fence INTEGER NOT NULL,day TEXT NOT NULL,parent TEXT NOT NULL,sha TEXT NOT NULL,expanded INTEGER NOT NULL,packed BLOB NOT NULL,expanded_result INTEGER NOT NULL,packed_result BLOB NOT NULL,PRIMARY KEY(account,strategy,seq),UNIQUE(account,run,fence),UNIQUE(account,strategy,day))',
'CREATE TABLE receipts(account TEXT NOT NULL,run TEXT NOT NULL,fence INTEGER NOT NULL,sha TEXT NOT NULL,result_sha TEXT NOT NULL,PRIMARY KEY(account,run,fence))',
'CREATE TABLE heads(account TEXT NOT NULL,strategy TEXT NOT NULL,seq INTEGER NOT NULL,sha TEXT NOT NULL,PRIMARY KEY(account,strategy))',
'CREATE TABLE governance(source TEXT PRIMARY KEY,content_sha TEXT NOT NULL,revoked INTEGER NOT NULL,generation INTEGER NOT NULL)',
]
for table in ('records','receipts'):
    for op in ('UPDATE','DELETE'):
        SCHEMA.append(f"CREATE TRIGGER {table}_{op} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'immutable delta'); END")

def connect(path):
    c=sqlite3.connect(path,timeout=.2,isolation_level=None);c.row_factory=sqlite3.Row;return c

def create(c):
    need(not c.execute("SELECT 1 FROM sqlite_master WHERE type='table'").fetchone(),'NOT_FRESH')
    for sql in SCHEMA:c.execute(sql)

def schema(c):
    actual={r[0] for r in c.execute("SELECT sql FROM sqlite_master WHERE sql IS NOT NULL AND name NOT LIKE 'sqlite_%'")}
    need(actual==set(SCHEMA),'SCHEMA')

@contextmanager
def transaction(c):
    need(not c.in_transaction,'NESTED_TRANSACTION');c.execute('BEGIN IMMEDIATE')
    try:yield;c.commit()
    except BaseException:c.rollback();raise

def source_check(c,sources,meter):
    need(type(sources) is dict and 0<len(sources)<=256,'SOURCE_SET')
    for key,expected in sorted(sources.items()):
        need(type(key) is str and len(key)<=128 and type(expected) is str and len(expected)==64 and all(x in '0123456789abcdef' for x in expected),'SOURCE_ID')
        row=c.execute('SELECT content_sha,revoked,generation FROM governance WHERE source=?',(key,)).fetchone()
        meter.charge('references',1);meter.charge('stored_read',len(key.encode())+(len(row[0]) if row else 0)+16)
        need(row is not None and row[0]==expected and row[1]==0 and row[2]>=0,'SOURCE_UNAVAILABLE')

SCOPE={'account','strategy','strategy_sha','run','fence','day','operation'}
def scope_valid(scope):
    need(type(scope) is dict and set(scope)==SCOPE,'SCOPE')
    need(all(type(scope[k]) is str and 0<len(scope[k])<=128 for k in SCOPE-{'fence'}),'SCOPE')
    need(type(scope['fence']) is int and scope['fence']>0 and scope['operation'] in ('advance','gap'),'ATTEMPT')
    from datetime import date
    need(date.fromisoformat(scope['day']).isoformat()==scope['day'],'DATE')
    need(len(scope['strategy_sha'])==64 and all(x in '0123456789abcdef' for x in scope['strategy_sha']),'STRATEGY_SHA')

def head(c,scope):
    r=c.execute('SELECT seq,sha FROM heads WHERE account=? AND strategy=?',(scope['account'],scope['strategy'])).fetchone()
    return tuple(r) if r else (0,ZERO)

def capacity(c):
    rows=c.execute('SELECT count(*),coalesce(sum(length(CAST(account AS BLOB))+length(CAST(strategy AS BLOB))+length(CAST(run AS BLOB))+length(CAST(day AS BLOB))+length(parent)+length(sha)+length(packed)+length(packed_result)+32),0) FROM records').fetchone()
    extra=c.execute('SELECT coalesce(sum(length(CAST(account AS BLOB))+length(CAST(run AS BLOB))+length(sha)+length(result_sha)+8),0) FROM receipts').fetchone()[0]
    extra+=c.execute('SELECT coalesce(sum(length(CAST(account AS BLOB))+length(CAST(strategy AS BLOB))+length(sha)+8),0) FROM heads').fetchone()[0]
    gov=c.execute('SELECT count(*),coalesce(sum(length(CAST(source AS BLOB))+length(content_sha)+16),0) FROM governance').fetchone()
    need(gov[0]<=256,'GOVERNANCE_CAPACITY');extra+=gov[1]
    need(rows[0]<=chain.MAX_NODES and rows[1]+extra<=MAX_STORED,'CAPACITY')
    return {'records':rows[0],'charged':rows[1]+extra}

def validate_pair(scope,current,sources,previous=None,meter=None):
    doc,result=current
    expected={k:scope[v] for k,v in {'account_id':'account','strategy_id':'strategy','run_id':'run','fence':'fence','operation':'operation'}.items()}
    need(type(doc) is dict and equal(doc.get('scope'),expected) and doc.get('input',{}).get('session_date')==scope['day'],'INPUT_SCOPE')
    provenance=doc.get('provenance',{})
    need(provenance.get('live_enabled') is False and type(provenance.get('real_forward_days')) is int and provenance['real_forward_days']==0,'INPUT_MODE')
    observations=provenance.get('observation_references');need(type(observations) is list and observations,'OBSERVATIONS')
    mapped={}
    for item in observations:
        need(type(item) is dict and item.get('synthetic') is True and (item.get('snapshot_id') not in mapped or mapped.get(item.get('snapshot_id'))==item.get('snapshot_sha256')),'SOURCE_CONFLICT')
        mapped[item.get('snapshot_id')]=item.get('snapshot_sha256')
    need(mapped==sources,'SOURCE_BINDING')
    need(type(result) is dict and result.get('synthetic') is True and result.get('live_authorized') is False
         and type(result.get('effective_forward_days')) is int and result['effective_forward_days']==0
         and result.get('business_date')==scope['day'] and result.get('reconciliation',{}).get('status')=='EXACT','RESULT_MODE')
    state_raw=canonical({k:v for k,v in result.items() if k!='state_sha256'},'result',meter)
    need(result.get('state_sha256')==(meter.digest(state_raw) if meter else sha(state_raw)),'STATE_SHA')
    for key,identifier in [('canonical_ledger','event_id'),('canonical_fills','fill_id')]:
        values=result.get(key);need(type(values) is list and all(type(v) is dict and type(v.get(identifier)) is str for v in values),'LEDGER')
        need(len({v[identifier] for v in values})==len(values),'DUPLICATE_LEDGER')
        if previous is not None:
            prior=previous[1][key];need(len(values)>=len(prior) and equal(prior,values[:len(prior)]),'LEDGER_PREFIX')

def pack(scope,seq,parent,previous,current,sources,*,meter=None):
    scope_valid(scope);meter=meter or Meter();need(type(seq) is int and 1<=seq<=chain.MAX_NODES and type(parent) is str and len(parent)==64 and all(x in '0123456789abcdef' for x in parent),'SEQUENCE')
    need(len(previous)==len(current)==2,'PAIR');validate_pair(scope,current,sources,None if previous[0] is MISSING else previous,meter)
    before=[None if x is MISSING else meter.digest(canonical(x,k,meter)) for x,k in zip(previous,('input','result'))]
    raw=[canonical(x,k,meter) for x,k in zip(current,('input','result'))]
    document={'contract':CONTRACT,'scope':scope,'seq':seq,'parent':parent,'before':before,'after':[meter.digest(x) for x in raw],
      'bytes':[len(x) for x in raw],'sources':sources,'patches':[delta(a,b) for a,b in zip(previous,current)],'synthetic':True,'real_days':0}
    metadata={k:v for k,v in document.items() if k!='patches'}
    frames=[canonical({**metadata,'index':i,'patch':patch},meter=meter) for i,patch in enumerate(document['patches'])]
    packed=[zlib.compress(raw,6) for raw in frames]
    need(all(0<len(raw)<=MAX_PACKET for raw in frames) and all(0<len(x)<=MAX_PACKET for x in packed),'FRAME_BOUNDS')
    return meter.digest(''.join(meter.digest(raw) for raw in frames).encode()),len(frames[0]),packed[0],len(frames[1]),packed[1]

def unpack(row,meter):
    frames=[];hashes=[];metadata=None;patches=[]
    for index,(size_name,packed_name) in enumerate([('expanded','packed'),('expanded_result','packed_result')]):
        size=row[size_name];packed=row[packed_name]
        need(0<size<=MAX_PACKET and 0<len(packed)<=MAX_PACKET,'PACKET_SIZE')
        meter.charge('stored_read',len(packed));meter.charge('delta_expanded',size);dec=zlib.decompressobj()
        try:raw=dec.decompress(packed,size+1)
        except zlib.error:raise Refusal('COMPRESSED') from None
        need(len(raw)==size and dec.eof and not dec.unused_data and not dec.unconsumed_tail,'STREAM')
        hashes.append(meter.digest(raw));doc=inputs.decode(raw)
        meter.charge('canonical_rebuilt',len(raw))  # decode checks canonical equality internally
        need(type(doc) is dict and set(doc)=={'contract','scope','seq','parent','before','after','bytes','sources','index','patch','synthetic','real_days'}
             and type(doc['index']) is int and doc['index']==index,'FRAME')
        meta={k:v for k,v in doc.items() if k not in ('index','patch')}
        need(metadata is None or equal(meta,metadata),'FRAME_CONFUSION');metadata=meta;patches.append(doc['patch'])
    meter.charge('stored_read',len(row['sha'])+len(row['parent'])+sum(len(row[k].encode()) for k in ('account','strategy','run','day'))+32)
    need(meter.digest(''.join(hashes).encode())==row['sha'],'DELTA_SHA')
    doc={**metadata,'patches':patches}
    need(doc['contract']==CONTRACT and doc['synthetic'] is True and type(doc['real_days']) is int and doc['real_days']==0,'CONTRACT')
    scope_valid(doc['scope']);s=doc['scope']
    need(type(doc['seq']) is int and 1<=doc['seq']<=chain.MAX_NODES and type(doc['parent']) is str and len(doc['parent'])==64,'SEQUENCE')
    need(tuple(row[k] for k in ('account','strategy','run','fence','day','seq','parent'))==(s['account'],s['strategy'],s['run'],s['fence'],s['day'],doc['seq'],doc['parent']),'ROW_BINDING')
    need(all(type(doc[k]) is list and len(doc[k])==2 for k in ('before','after','bytes','patches')),'PAIR')
    return doc

def replay(c,scope,expected_head,*,meter=None):
    """Generator owns one request's state. Caller consumes all or gets no grant."""
    need(c.in_transaction,'TRANSACTION');schema(c);scope_valid(scope);meter=meter or Meter();capacity(c)
    actual=head(c,scope);need(actual==expected_head,'HEAD');previous=(MISSING,MISSING);hashes=[None,None];parent=ZERO;day='';seen=0
    lengths=c.execute('SELECT count(*),coalesce(max(length(packed)),0),coalesce(max(expanded),0),coalesce(max(length(packed_result)),0),coalesce(max(expanded_result),0) FROM records WHERE account=? AND strategy=?',(scope['account'],scope['strategy'])).fetchone()
    need(lengths[0]==actual[0]<=chain.MAX_NODES and all(x<=MAX_PACKET for x in lengths[1:]),'COVERAGE')
    for row in c.execute('SELECT * FROM records WHERE account=? AND strategy=? ORDER BY seq',(scope['account'],scope['strategy'])):
        meter.charge('nodes',1);doc=unpack(row,meter);s=doc['scope'];seen+=1
        need(doc['seq']==seen and doc['parent']==parent and s['day']>day and s['strategy_sha']==scope['strategy_sha'],'PARENT')
        need(doc['before']==hashes,'PARENT_DOCUMENT');source_check(c,doc['sources'],meter)
        restored=tuple(apply(a,p) for a,p in zip(previous,doc['patches']))
        raw=[]
        for obj,k,n in zip(restored,('input','result'),doc['bytes']):
            need(type(n) is int and 0<n<=(inputs.MAX_BYTES if k=='input' else segments.MAX_BYTES),'REBUILD_SIZE')
            encoded=canonical(obj,k,meter);need(len(encoded)==n,'REBUILD_SIZE');raw.append(encoded)
        hashes=[meter.digest(x) for x in raw];need(hashes==doc['after'],'REBUILD_SHA')
        validate_pair(s,restored,doc['sources'],None if previous[0] is MISSING else previous,meter)
        receipt=c.execute('SELECT sha,result_sha FROM receipts WHERE account=? AND run=? AND fence=?',(s['account'],s['run'],s['fence'])).fetchone();meter.charge('stored_read',128);meter.charge('references',1)
        need(receipt is not None and tuple(receipt)==(row['sha'],hashes[1]),'RECEIPT')
        previous=restored;parent=row['sha'];day=s['day'];yield doc,restored,raw
    need((seen,parent)==actual,'HEAD_COVERAGE')
    extra=c.execute('SELECT count(*) FROM receipts WHERE account=?',(scope['account'],)).fetchone()[0]
    # Prototype deliberately one strategy per synthetic account, no hidden receipts.
    need(extra==seen,'RECEIPT_COVERAGE');meter.charge('stored_read',0)

def audit(c,scope,expected_head,*,meter=None):
    latest=None
    for latest in replay(c,scope,expected_head,meter=meter):pass
    return latest

def append(c,scope,expected_head,current,sources,*,fault=None):
    """Only isolated caller, not production API authentication or ledger wiring."""
    scope_valid(scope)
    with transaction(c):
        schema(c);meter=Meter();actual=head(c,scope)
        prior=audit(c,scope,actual,meter=meter)
        existing=c.execute('SELECT * FROM records WHERE account=? AND run=? AND fence=?',(scope['account'],scope['run'],scope['fence'])).fetchone()
        source_check(c,sources,meter)
        if existing:
            # Lost response only: exact latest attempted pair/scope, no stale replay.
            need(prior is not None and prior[0]['scope']==scope and prior[0]['sources']==sources and all(canonical(a,k,meter)==canonical(b,k,meter) for a,b,k in zip(prior[1],current,('input','result'))),'DUPLICATE_CONFLICT')
            need(expected_head==(actual[0]-1,existing['parent']),'DUPLICATE_PARENT');meter.charge('stored_read',0);return {'duplicate':True,'head':actual}
        need(actual==expected_head,'STALE_HEAD');need(prior is None or scope['day']>prior[0]['scope']['day'],'DAY_ORDER')
        previous=(MISSING,MISSING) if prior is None else prior[1]
        key,size,packed,size_result,packed_result=pack(scope,actual[0]+1,actual[1],previous,current,sources,meter=meter)
        c.execute('INSERT INTO records VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',(actual[0]+1,scope['account'],scope['strategy'],scope['run'],scope['fence'],scope['day'],actual[1],key,size,packed,size_result,packed_result))
        if fault:fault('after_record')  # isolated injection; never a production callback
        result_sha=meter.digest(canonical(current[1],'result',meter))
        c.execute('INSERT INTO receipts VALUES(?,?,?,?,?)',(scope['account'],scope['run'],scope['fence'],key,result_sha))
        c.execute('INSERT INTO heads VALUES(?,?,?,?) ON CONFLICT(account,strategy) DO UPDATE SET seq=excluded.seq,sha=excluded.sha',(scope['account'],scope['strategy'],actual[0]+1,key))
        capacity(c)
        # One cumulative operation budget includes both full traversals and pack.
        # Refuse rather than hide repeated reconstruction or reset its deadline.
        audit(c,scope,(actual[0]+1,key),meter=meter)
        if fault:fault('before_commit')
        meter.charge('stored_read',0)
        return {'duplicate':False,'head':(actual[0]+1,key)}
