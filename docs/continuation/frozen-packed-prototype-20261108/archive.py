"""Private synthetic prototype, never imported by the application.

Scope labels come from a TRUSTED test harness, not authentication. This proves
internal binding/SQLite atomicity only, not application admission, ledger
accounting, OS durability, local-adversary resistance or rollback prevention.
"""
from contextlib import contextmanager
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import sys
import zlib

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from apps.api import shadow_inputs as v1

spec=importlib.util.spec_from_file_location('growth_probe',ROOT/'docs/continuation/frozen-growth-20261108/dedup_probe.py')
old=importlib.util.module_from_spec(spec);spec.loader.exec_module(old)
CONTRACT='PROTOTYPE_PACKED_1_NOT_RUNTIME'
MAGIC=b'AGPP1\0'
HEADER=struct.Struct('>6sI32sH')
REF=struct.Struct('>32sI')
MAX_REFS=2048
MAX_BLOCK=16384
MAX_ENVELOPE=4096
MAX_BINDINGS=64
MAX_TOTAL=16*1024*1024
SCOPE_KEYS={'owner','account','strategy','run','fence','operation'}
DDL={
 'tasks':'CREATE TABLE tasks(run TEXT PRIMARY KEY, scope BLOB NOT NULL, input_sha TEXT NOT NULL, expected_result TEXT NOT NULL)',
 'chunks':'CREATE TABLE chunks(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL, packed BLOB NOT NULL, PRIMARY KEY(account,sha))',
 'recipes':'CREATE TABLE recipes(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL, content BLOB NOT NULL, PRIMARY KEY(account,sha))',
 'bindings':'CREATE TABLE bindings(run TEXT PRIMARY KEY REFERENCES tasks(run), account TEXT NOT NULL, recipe_sha TEXT NOT NULL, envelope BLOB NOT NULL)',
 'receipts':'CREATE TABLE receipts(run TEXT PRIMARY KEY REFERENCES bindings(run), content BLOB NOT NULL)',
}
for table in tuple(DDL):
 for action in ('UPDATE','DELETE'):
  key=table+'_no_'+action.lower()
  DDL[key]=f"CREATE TRIGGER {key} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'prototype immutable'); END"


class Blocked(ValueError):pass


def require(condition,reason):
    if not condition:raise Blocked(reason)


def sha(raw):return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode()


def hex_sha(value):return type(value) is str and re.fullmatch('[0-9a-f]{64}',value) is not None


def scope_check(scope):
    require(type(scope) is dict and set(scope)==SCOPE_KEYS,'scope shape')
    require(type(scope['fence']) is int and 1<=scope['fence']<=64,'fence')
    require(scope['operation'] in ('advance','gap'),'operation')
    require(all(type(scope[k]) is str and re.fullmatch('[A-Za-z0-9_.:-]{1,64}',scope[k]) for k in SCOPE_KEYS-{'fence'}),'scope fields')


def raw_check(raw):
    require(type(raw) is bytes and 0<len(raw)<=v1.MAX_BYTES,'raw size')
    # Limit nesting BEFORE JSON parsing. Canonical/grammar/nodes are still checked
    # by V1.decode; this scan alone does not certify valid JSON.
    depth=0;quoted=False;escaped=False
    for char in raw:
        if quoted:
            if escaped:escaped=False
            elif char==92:escaped=True
            elif char==34:quoted=False
        elif char==34:quoted=True
        elif char in (91,123):
            depth+=1;require(depth<=v1.MAX_DEPTH+1,'raw depth')
        elif char in (93,125):depth-=1
    try:v1.decode(raw)
    except (v1.HTTPException,RecursionError,ValueError) as exc:raise Blocked('raw canonical/node/depth') from exc


def pack_block(account,raw):
    require(0<len(raw)<=MAX_BLOCK,'block size')
    compressed=zlib.compress(raw,level=6)
    codec='zlib' if len(compressed)<len(raw) else 'raw'
    data=compressed if codec=='zlib' else raw
    meta=canonical({'contract':CONTRACT,'account':account,'sha256':sha(raw),'raw_bytes':len(raw),'stored_bytes':len(data),'codec':codec})
    return meta,data


def unpack_block(account,key,meta,packed):
    require(type(meta) is bytes and len(meta)<=MAX_ENVELOPE and type(packed) is bytes and len(packed)<=MAX_BLOCK,'block stored bounds')
    try:m=json.loads(meta)
    except (ValueError,RecursionError) as exc:raise Blocked('block metadata') from exc
    require(type(m) is dict and set(m)=={'contract','account','sha256','raw_bytes','stored_bytes','codec'} and canonical(m)==meta,'block metadata')
    require(m['contract']==CONTRACT and m['account']==account and m['sha256']==key and hex_sha(key),'block identity')
    require(type(m['raw_bytes']) is int and 0<m['raw_bytes']<=MAX_BLOCK and type(m['stored_bytes']) is int and m['stored_bytes']==len(packed),'block length')
    if m['codec']=='raw':raw=packed
    elif m['codec']=='zlib':
        try:
            d=zlib.decompressobj();raw=d.decompress(packed,m['raw_bytes']+1)
            require(len(raw)==m['raw_bytes'] and d.eof and not d.unused_data and not d.unconsumed_tail,'compressed bounds or trailing data')
        except zlib.error as exc:raise Blocked('compressed stream') from exc
    else:raise Blocked('codec')
    require(len(raw)==m['raw_bytes'] and sha(raw)==key,'block digest')
    return raw


def recipe_parts(recipe):
    require(type(recipe) is bytes and HEADER.size<=len(recipe)<=HEADER.size+MAX_REFS*REF.size,'recipe size')
    magic,size,digest,count=HEADER.unpack_from(recipe)
    require(magic==MAGIC and 0<size<=v1.MAX_BYTES and 0<count<=MAX_REFS and len(recipe)==HEADER.size+count*REF.size,'recipe header')
    refs=[];total=0
    for index in range(count):
        key,length=REF.unpack_from(recipe,HEADER.size+index*REF.size)
        require(0<length<=MAX_BLOCK,'recipe block size');total+=length
        require(total<=v1.MAX_BYTES,'recipe expansion')
        refs.append((key.hex(),length))
    require(total==size,'recipe total')
    return size,digest.hex(),refs


def prepare(account,raw):
    raw_check(raw);blocks={};refs=[]
    for block in old.split(raw):
        key=sha(block);refs.append((key,len(block)))
        blocks[key]=pack_block(account,block)
    require(len(refs)<=MAX_REFS,'reference count')
    recipe=HEADER.pack(MAGIC,len(raw),bytes.fromhex(sha(raw)),len(refs))+b''.join(REF.pack(bytes.fromhex(key),length) for key,length in refs)
    recipe_parts(recipe)
    return recipe,blocks


class Archive:
    @classmethod
    def create(cls,path):
        path=Path(path).absolute()
        require(path.parent.resolve().is_relative_to('/tmp') and not path.is_symlink(),'private tmp prototype only')
        fd=os.open(path,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600);os.close(fd)
        obj=cls(path)
        with obj.connection() as c:
            for sql in DDL.values():c.execute(sql)
        return obj

    def __init__(self,path):
        self.path=Path(path).absolute()
        require(self.path.resolve(strict=True).is_relative_to('/tmp') and not self.path.is_symlink(),'private existing prototype only')

    @contextmanager
    def connection(self):
        c=sqlite3.connect(self.path.as_uri()+'?mode=rw',uri=True,timeout=10,isolation_level=None)
        c.row_factory=sqlite3.Row;c.execute('PRAGMA foreign_keys=ON');c.execute('PRAGMA synchronous=FULL')
        try:
            c.execute('BEGIN IMMEDIATE');yield c;c.execute('COMMIT')
        except BaseException:
            if c.in_transaction:c.execute('ROLLBACK')
            raise
        finally:c.close()

    def schema(self,c):
        rows={r['name']:r['sql'] for r in c.execute('SELECT name,sql FROM sqlite_master WHERE name NOT LIKE ?',('sqlite_%',))}
        require(rows==DDL,'schema mismatch')

    def register(self,scope,input_sha,result_sha):
        """Trusted synthetic fixture registration, deliberately NOT an API."""
        scope_check(scope);require(hex_sha(input_sha) and hex_sha(result_sha),'task digests')
        with self.connection() as c:
            self.schema(c);body=canonical(scope)
            old_task=c.execute('SELECT * FROM tasks WHERE run=?',(scope['run'],)).fetchone()
            if old_task:
                require((old_task['scope'],old_task['input_sha'],old_task['expected_result'])==(body,input_sha,result_sha),'task conflict');return
            # Bounded registration metadata, separate from the archive byte quota.
            require(c.execute('SELECT count(*) FROM tasks').fetchone()[0]<128,'task registry budget')
            for row in c.execute('SELECT scope FROM tasks'):
                other=json.loads(row[0])
                require(other['account']!=scope['account'] or other['owner']==scope['owner'],'account owner conflict')
                require(other['strategy']!=scope['strategy'] or (other['account'],other['owner'])==(scope['account'],scope['owner']),'strategy owner conflict')
            c.execute('INSERT INTO tasks VALUES(?,?,?,?)',(scope['run'],body,input_sha,result_sha))

    def usage(self,c):
        chunks=c.execute('SELECT coalesce(sum(length(meta)+length(packed)),0) FROM chunks').fetchone()[0]
        recipes=c.execute('SELECT coalesce(sum(length(meta)+length(content)),0) FROM recipes').fetchone()[0]
        bindings=c.execute('SELECT count(*),coalesce(sum(length(envelope)),0) FROM bindings').fetchone()
        receipts=c.execute('SELECT count(*),coalesce(sum(length(content)),0) FROM receipts').fetchone()
        return {'bindings':bindings[0],'receipts':receipts[0],'logical_bytes':chunks+recipes+bindings[1]+receipts[1],'chunk_bytes':chunks,'recipe_bytes':recipes,'envelope_bytes':bindings[1],'receipt_bytes':receipts[1]}

    def stats(self):
        with self.connection() as c:self.schema(c);return self.usage(c)

    def task(self,c,scope,input_sha,result_sha):
        scope_check(scope)
        task=c.execute('SELECT * FROM tasks WHERE run=?',(scope['run'],)).fetchone()
        require(task is not None and task['scope']==canonical(scope) and task['input_sha']==input_sha and task['expected_result']==result_sha,'unregistered or mismatched task')

    def load_in(self,c,scope,input_sha,result_sha):
        self.task(c,scope,input_sha,result_sha)
        row=c.execute('SELECT * FROM bindings WHERE run=?',(scope['run'],)).fetchone()
        require(row is not None and row['account']==scope['account'],'binding missing')
        require(type(row['envelope']) is bytes and len(row['envelope'])<=MAX_ENVELOPE,'envelope bounds')
        try:e=json.loads(row['envelope'])
        except (ValueError,RecursionError) as exc:raise Blocked('envelope') from exc
        expected={**scope,'contract':CONTRACT,'raw_sha256':input_sha,'result_sha256':result_sha,'recipe_sha256':row['recipe_sha']}
        require(e==expected and canonical(e)==row['envelope'],'envelope identity')
        r=c.execute('SELECT meta,content FROM recipes WHERE account=? AND sha=?',(scope['account'],row['recipe_sha'])).fetchone()
        require(r is not None and sha(r['content'])==row['recipe_sha'] and r['meta']==canonical({'account':scope['account'],'sha256':row['recipe_sha']}),'recipe identity')
        size,digest,refs=recipe_parts(r['content']);parts=[]
        require(digest==input_sha,'recipe input')
        for key,length in refs:
            b=c.execute('SELECT meta,packed FROM chunks WHERE account=? AND sha=?',(scope['account'],key)).fetchone()
            require(b is not None,'missing block');raw=unpack_block(scope['account'],key,b['meta'],b['packed'])
            require(len(raw)==length,'reference length');parts.append(raw)
        raw=b''.join(parts);require(len(raw)==size and sha(raw)==input_sha,'whole input digest');raw_check(raw)
        receipt=canonical({'contract':CONTRACT,'scope':scope,'input_sha256':input_sha,'result_sha256':result_sha,'envelope_sha256':sha(row['envelope']),'synthetic':True,'real_forward_days':0})
        saved=c.execute('SELECT content FROM receipts WHERE run=?',(scope['run'],)).fetchone()
        require(saved is not None and saved[0]==receipt,'atomic receipt missing or changed')
        return raw

    def load(self,scope,input_sha,result_sha):
        with self.connection() as c:self.schema(c);return self.load_in(c,scope,input_sha,result_sha)

    def publish(self,scope,raw,result_sha,checkpoint=lambda stage:None):
        scope_check(scope);require(hex_sha(result_sha),'result digest')
        recipe,blocks=prepare(scope['account'],raw);input_sha=sha(raw);recipe_sha=sha(recipe)
        envelope=canonical({**scope,'contract':CONTRACT,'raw_sha256':input_sha,'result_sha256':result_sha,'recipe_sha256':recipe_sha})
        require(len(envelope)<=MAX_ENVELOPE,'envelope size')
        receipt=canonical({'contract':CONTRACT,'scope':scope,'input_sha256':input_sha,'result_sha256':result_sha,'envelope_sha256':sha(envelope),'synthetic':True,'real_forward_days':0})
        with self.connection() as c:
            self.schema(c);self.task(c,scope,input_sha,result_sha)
            if c.execute('SELECT 1 FROM bindings WHERE run=?',(scope['run'],)).fetchone():
                require(self.load_in(c,scope,input_sha,result_sha)==raw,'idempotent input');return 'EXISTING'
            require(self.usage(c)['bindings']<MAX_BINDINGS,'binding budget')
            for key,(meta,packed) in blocks.items():
                existing=c.execute('SELECT meta,packed FROM chunks WHERE account=? AND sha=?',(scope['account'],key)).fetchone()
                if existing:
                    require(unpack_block(scope['account'],key,existing['meta'],existing['packed'])==unpack_block(scope['account'],key,meta,packed),'shared block changed')
                else:c.execute('INSERT INTO chunks VALUES(?,?,?,?)',(scope['account'],key,meta,packed))
            checkpoint('blocks')
            existing=c.execute('SELECT meta,content FROM recipes WHERE account=? AND sha=?',(scope['account'],recipe_sha)).fetchone()
            meta=canonical({'account':scope['account'],'sha256':recipe_sha})
            if existing:require(existing['meta']==meta and existing['content']==recipe,'recipe conflict')
            else:c.execute('INSERT INTO recipes VALUES(?,?,?,?)',(scope['account'],recipe_sha,meta,recipe))
            c.execute('INSERT INTO bindings VALUES(?,?,?,?)',(scope['run'],scope['account'],recipe_sha,envelope));checkpoint('binding')
            c.execute('INSERT INTO receipts VALUES(?,?)',(scope['run'],receipt));checkpoint('receipt')
            require(self.usage(c)['logical_bytes']<=MAX_TOTAL,'stored byte budget')
            require(self.load_in(c,scope,input_sha,result_sha)==raw,'transaction reconstruction')
            checkpoint('before_commit')
        checkpoint('after_commit')
        return 'CREATED'
