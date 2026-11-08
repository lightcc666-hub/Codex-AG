"""Opt-in dual evidence for NEW Linux synthetic BACKFILL/IN_PROCESS accounts.

V1 remains authoritative and fully charged. This sidecar is never an independent
admission, authentication, recovery or real-market mode. Both copies must agree.
"""
import hashlib
import json
import struct
import sys
import zlib

CONTRACT='PACKED_AUDIT_V0'
OPTION='DUAL_WRITE_V1'
MAX_BLOCK=16384
MAX_REFS=2048
MAX_TOTAL=16*1024*1024
MAX_BINDINGS=64
MAX_META=4096
HEADER=struct.Struct('>6sI32sH')
REF=struct.Struct('>32sI')
MAGIC=b'AGPA0\0'
GEAR=tuple(int.from_bytes(hashlib.sha256(b'ag-capacity-probe:'+bytes([i])).digest()[:8],'big') for i in range(256))
CHUNKS='shadow_packed_chunks_v0'
RECIPES='shadow_packed_recipes_v0'
BINDINGS='shadow_packed_bindings_v0'
COMMITS='shadow_packed_commits_v0'
DDL={
 CHUNKS:f'CREATE TABLE {CHUNKS}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<={MAX_META}), packed BLOB NOT NULL CHECK(length(packed)<={MAX_BLOCK}), PRIMARY KEY(account,sha))',
 RECIPES:f'CREATE TABLE {RECIPES}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<={MAX_META}), content BLOB NOT NULL CHECK(length(content)<={HEADER.size+MAX_REFS*REF.size}), PRIMARY KEY(account,sha))',
 BINDINGS:f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY REFERENCES shadow_input_bindings_v1(ref), account TEXT NOT NULL, recipe_sha TEXT NOT NULL, envelope BLOB NOT NULL CHECK(length(envelope)<=2097152), FOREIGN KEY(account,recipe_sha) REFERENCES {RECIPES}(account,sha))',
 COMMITS:f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_input_commits_v1(run_id), ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref), content BLOB NOT NULL CHECK(length(content)<={MAX_META}))',
}
for table in tuple(DDL):
 for action in ('UPDATE','DELETE'):
  name=table+'_no_'+action.lower()
  DDL[name]=f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'packed audit immutable'); END"


def fail(code):
    from .shadow_inputs import reject
    reject('PACKED_'+code)


def require(condition,code):
    if not condition:fail(code)


def sha(raw):return hashlib.sha256(raw).hexdigest()


def encode(value):
    from .shadow_inputs import encode as original
    return original(value)


def enabled(s):
    content=s['content'];cfg=content['config'];option=cfg.get('packed_archive_check','OFF')
    if option=='OFF':return False
    require(option==OPTION,'CONTRACT')
    require(sys.platform=='linux' and cfg.get('compute_mode','IN_PROCESS')=='IN_PROCESS'
            and cfg.get('input_capture')=='FROZEN_V1' and content.get('account_mode')=='BACKFILL'
            and content.get('synthetic') is True,'SYNTHETIC_MODE_REQUIRED')
    return True


def schema(c,*,create=False):
    require(c.in_transaction,'TRANSACTION_REQUIRED')
    rows={r['name']:r['sql'] for r in c.execute('SELECT name,sql FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+')',tuple(DDL))}
    if not rows and create:
        for sql in DDL.values():c.execute(sql)
        rows={r['name']:r['sql'] for r in c.execute('SELECT name,sql FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+')',tuple(DDL))}
    require(rows==DDL,'SCHEMA')


def capacity(c):
    present=c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+') LIMIT 1',tuple(DDL)).fetchone()
    count=chunks=recipes=envelopes=commits=0
    if present:
        schema(c)
        chunks=c.execute(f'SELECT coalesce(sum(length(meta)+length(packed)),0) FROM {CHUNKS}').fetchone()[0]
        recipes=c.execute(f'SELECT coalesce(sum(length(meta)+length(content)),0) FROM {RECIPES}').fetchone()[0]
        count,envelopes=c.execute(f'SELECT count(*),coalesce(sum(length(envelope)),0) FROM {BINDINGS}').fetchone()
        commits=c.execute(f'SELECT coalesce(sum(length(content)),0) FROM {COMMITS}').fetchone()[0]
    used=chunks+recipes+envelopes+commits
    return {'contract':CONTRACT,'scope':'WHOLE_RUNTIME_DATABASE_EXTRA_TO_V1','bindings':count,
        'max_bindings':MAX_BINDINGS,'logical_bytes':used,'max_logical_bytes':MAX_TOTAL,
        'remaining_bindings':max(0,MAX_BINDINGS-count),'remaining_logical_bytes':max(0,MAX_TOTAL-used),
        'v1_required':True,'standalone_enabled':False,'sixty_sessions_verified':False,'real_forward_days':0,
        'notice':'仅显式开启的合成双存校验；V1原配额仍独立执行。副本额外占空间，含块、配方、完整绑定和结果证据，不含页/索引/WAL。不能据此承诺60日或授权恢复。'}


def chunks(raw):
    start=0;rolling=0
    for end,value in enumerate(raw,1):
        rolling=((rolling<<1)+GEAR[value])&((1<<64)-1);size=end-start
        if size>=1024 and ((rolling&4095)==0 or size>=MAX_BLOCK):
            yield raw[start:end];start=end;rolling=0
    if start<len(raw):yield raw[start:]


def unpack(account,key,meta,packed,*,contract=CONTRACT):
    require(type(meta) is bytes and len(meta)<=MAX_META and type(packed) is bytes and len(packed)<=MAX_BLOCK,'BLOCK_BOUNDS')
    try:m=json.loads(meta)
    except (ValueError,RecursionError):fail('BLOCK_META')
    require(type(m) is dict and set(m)=={'contract','account','sha256','raw_bytes','stored_bytes','codec'} and encode(m)==meta,'BLOCK_META')
    require(m['contract']==contract and m['account']==account and m['sha256']==key,'BLOCK_SCOPE')
    require(type(m['raw_bytes']) is int and 0<m['raw_bytes']<=MAX_BLOCK and type(m['stored_bytes']) is int and m['stored_bytes']==len(packed),'BLOCK_LENGTH')
    if m['codec']=='raw':raw=packed
    elif m['codec']=='zlib':
        try:
            d=zlib.decompressobj();raw=d.decompress(packed,m['raw_bytes']+1)
            require(len(raw)==m['raw_bytes'] and d.eof and not d.unused_data and not d.unconsumed_tail,'STREAM_BOUNDS')
        except zlib.error:fail('STREAM')
    else:fail('CODEC')
    require(len(raw)==m['raw_bytes'] and sha(raw)==key,'BLOCK_DIGEST')
    return raw


def prepare(account,raw,*,contract=CONTRACT):
    from .shadow_inputs import decode
    decode(raw);parts={};refs=[]
    for block in chunks(raw):
        key=sha(block);packed=zlib.compress(block,level=6);codec='zlib'
        if len(packed)>=len(block):packed=block;codec='raw'
        meta=encode({'contract':contract,'account':account,'sha256':key,'raw_bytes':len(block),'stored_bytes':len(packed),'codec':codec})
        require(len(meta)<=MAX_META,'BLOCK_META');parts[key]=(meta,packed);refs.append((key,len(block)))
    require(0<len(refs)<=MAX_REFS,'REFERENCE_LIMIT')
    recipe=HEADER.pack(MAGIC,len(raw),bytes.fromhex(sha(raw)),len(refs))+b''.join(REF.pack(bytes.fromhex(key),length) for key,length in refs)
    return recipe,parts


def read(c,ref,envelope,expected_raw):
    from .shadow_inputs import decode,MAX_BYTES
    schema(c);account=envelope['account_id']
    row=c.execute(f'SELECT * FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone()
    require(row is not None and row['account']==account,'MISSING')
    expected={'contract':CONTRACT,'v1_ref':ref,'v1_envelope':envelope,'recipe_sha256':row['recipe_sha']}
    require(row['envelope']==encode(expected),'BINDING')
    r=c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?',(account,row['recipe_sha'])).fetchone()
    require(r is not None and type(r['content']) is bytes and HEADER.size<=len(r['content'])<=HEADER.size+MAX_REFS*REF.size,'RECIPE_BOUNDS')
    recipe=r['content'];require(sha(recipe)==row['recipe_sha'] and r['meta']==encode({'account':account,'sha256':row['recipe_sha']}),'RECIPE_IDENTITY')
    magic,size,digest,count=HEADER.unpack_from(recipe)
    require(magic==MAGIC and 0<size<=MAX_BYTES and 0<count<=MAX_REFS and len(recipe)==HEADER.size+count*REF.size,'RECIPE_HEADER')
    refs=[];total=0
    for i in range(count):
        key,length=REF.unpack_from(recipe,HEADER.size+i*REF.size);total+=length
        require(0<length<=MAX_BLOCK and total<=MAX_BYTES,'RECIPE_EXPANSION');refs.append((key.hex(),length))
    require(total==size and digest.hex()==envelope['payload_sha256'],'RECIPE_INPUT')
    parts=[]
    for key,length in refs:
        b=c.execute(f'SELECT meta,packed FROM {CHUNKS} WHERE account=? AND sha=?',(account,key)).fetchone()
        require(b is not None,'BLOCK_MISSING');part=unpack(account,key,b['meta'],b['packed'])
        require(len(part)==length,'REFERENCE_LENGTH');parts.append(part)
    raw=b''.join(parts)
    require(len(raw)==size and sha(raw)==digest.hex() and raw==expected_raw,'EXACT_BYTES')
    decode(raw)
    return raw


def store(c,ref,envelope,raw):
    schema(c);account=envelope['account_id'];recipe,parts=prepare(account,raw);recipe_sha=sha(recipe)
    if c.execute(f'SELECT 1 FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone():
        read(c,ref,envelope,raw);return
    require(capacity(c)['bindings']<MAX_BINDINGS,'BINDING_BUDGET')
    for key,(meta,packed) in parts.items():
        old=c.execute(f'SELECT meta,packed FROM {CHUNKS} WHERE account=? AND sha=?',(account,key)).fetchone()
        if old:require(unpack(account,key,old['meta'],old['packed'])==unpack(account,key,meta,packed),'SHARED_BLOCK_CHANGED')
        else:c.execute(f'INSERT INTO {CHUNKS} VALUES(?,?,?,?)',(account,key,meta,packed))
    meta=encode({'account':account,'sha256':recipe_sha})
    old=c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?',(account,recipe_sha)).fetchone()
    if old:require(old['meta']==meta and old['content']==recipe,'RECIPE_CONFLICT')
    else:c.execute(f'INSERT INTO {RECIPES} VALUES(?,?,?,?)',(account,recipe_sha,meta,recipe))
    wrapped=encode({'contract':CONTRACT,'v1_ref':ref,'v1_envelope':envelope,'recipe_sha256':recipe_sha})
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?)',(ref,account,recipe_sha,wrapped))
    require(capacity(c)['logical_bytes']<=MAX_TOTAL,'BYTE_BUDGET')
    read(c,ref,envelope,raw)


def receipt(run,ref,result_sha):
    return encode({'contract':CONTRACT,'run_id':run,'v1_ref':ref,'result_sha256':result_sha,'real_forward_days':0})


def link(c,run,ref,result_sha):
    schema(c);content=receipt(run,ref,result_sha);require(len(content)<=MAX_META,'RECEIPT_BOUNDS')
    c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)',(run,ref,content))
    require(capacity(c)['logical_bytes']<=MAX_TOTAL,'BYTE_BUDGET')


def verify_commit(c,run,ref,result_sha):
    schema(c);row=c.execute(f'SELECT ref,content FROM {COMMITS} WHERE run_id=?',(run,)).fetchone()
    require(row is not None and row['ref']==ref and row['content']==receipt(run,ref,result_sha),'COMMIT_MISSING')
