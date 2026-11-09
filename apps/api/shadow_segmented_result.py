"""Opt-in authoritative segmented results for new managed synthetic accounts.

Independent output contract only. Old input/output codecs and limits are not
changed. This module never authenticates callers or rereads governance itself;
the existing API transaction and input lineage checks must still do that.
"""
import base64
import json
import sys
import zlib

from . import shadow_inputs as inputs
from .core import digest

CONTRACT = 'SEGMENTED_RESULT_V1'
INLINE = 'INLINE_V1'
BLOCK = 128 * 1024
MAX_PARTS = 24
MAX_BYTES = BLOCK * MAX_PARTS
MAX_RECORDS = 64
MAX_STORED = 8 * 1024 * 1024
BLOCKS = 'shadow_result_segments_blocks_v1'
RECORDS = 'shadow_result_segments_records_v1'
DDL = {
    BLOCKS: f"CREATE TABLE {BLOCKS}(account TEXT NOT NULL,sha TEXT NOT NULL,meta BLOB NOT NULL CHECK(typeof(meta)='blob' AND length(meta)<=4096),packed BLOB NOT NULL CHECK(typeof(packed)='blob' AND length(packed) BETWEEN 1 AND {BLOCK}),PRIMARY KEY(account,sha))",
    RECORDS: f"CREATE TABLE {RECORDS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id),account TEXT NOT NULL,binding BLOB NOT NULL CHECK(typeof(binding)='blob' AND length(binding)<=16384),manifest BLOB NOT NULL CHECK(typeof(manifest)='blob' AND length(manifest)<=16384),reference BLOB NOT NULL CHECK(typeof(reference)='blob' AND length(reference)<=2048))",
}
for table in (BLOCKS, RECORDS):
    for op in ('UPDATE', 'DELETE'):
        DDL[table+'_no_'+op.lower()] = f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'segmented result immutable'); END"


def require(ok, code):
    if not ok: inputs.reject('SEGMENTED_RESULT_' + code)


def enabled(s):
    cfg = s['content']['config']; mode = cfg.get('result_storage', INLINE)
    require(mode in (INLINE, CONTRACT), 'CONTRACT')
    if mode == INLINE: return False
    require(sys.platform == 'linux' and cfg.get('compute_mode') == 'SUBPROCESS_PRESTATE_V1'
            and cfg.get('input_capture') in ('FROZEN_UNIQUE_PACKED_V1','FROZEN_PRESTATE_REF_V1')
            and cfg.get('compute_transport') == 'JSON_V1'
            and all(cfg.get(k, 'OFF') == 'OFF' for k in ('input_lineage','packed_archive_check','result_archive_check'))
            and s['content']['synthetic'] is True and s['content']['account_mode'] == 'BACKFILL', 'MODE')
    return True


def wire_selected(binding):
    require(type(binding) is dict,'WIRE_BINDING_TYPE')
    if 'result_contract' not in binding: return False
    require(binding['result_contract'] == CONTRACT, 'WIRE_CONTRACT')
    return True


def encode(value):
    # Bound traversal and actual canonical bytes independently of compression.
    count = 0
    def walk(x, depth=0):
        nonlocal count
        count += 1
        require(count <= inputs.MAX_NODES and depth <= inputs.MAX_DEPTH, 'TREE_BUDGET')
        if type(x) is dict:
            for k,v in x.items():
                require(type(k) is str and len(k) <= 256, 'KEY'); walk(v, depth+1)
        elif type(x) is list:
            for v in x: walk(v, depth+1)
        elif type(x) is str: require(len(x) <= BLOCK and len(x.encode()) <= BLOCK, 'SCALAR')
        elif type(x) is int: require(-(2**63) <= x < 2**63, 'INTEGER')
        else: require(x is None or type(x) in (float,bool), 'JSON_TYPE')
    walk(value)
    raw = bytearray()
    for token in json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',', ':'),allow_nan=False).iterencode(value):
        part = token.encode(); require(len(raw) + len(part) <= MAX_BYTES, 'TOTAL_BUDGET'); raw.extend(part)
    return bytes(raw)


def decode(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, 'TOTAL_BUDGET')
    try: value = json.loads(raw)
    except (ValueError, RecursionError, UnicodeDecodeError): inputs.reject('SEGMENTED_RESULT_JSON')
    require(encode(value) == raw, 'NONCANONICAL')
    return value


def checked_result(value):
    from .shadow_admission import require_synthetic_result
    require(type(value) is dict, 'RESULT_TYPE'); require_synthetic_result(value)
    require(value.get('mode') == 'BACKFILL' and value.get('reconciliation',{}).get('status') == 'EXACT'
            and type(value.get('effective_forward_days')) is int and value['effective_forward_days'] == 0
            and value.get('state_sha256') == digest({k:v for k,v in value.items() if k != 'state_sha256'}), 'RESULT')


def manifest(raw, value, binding):
    checked_result(value)
    return {'contract':CONTRACT,'binding_sha256':digest(inputs.encode(binding)),
            'raw_bytes':len(raw),'full_sha256':digest(raw),'state_sha256':value['state_sha256'],
            'public_sha256':digest(inputs.public_result(value)),
            'chunks':[{'ordinal':i,'bytes':len(raw[o:o+BLOCK]),'sha256':digest(raw[o:o+BLOCK])}
                      for i,o in enumerate(range(0,len(raw),BLOCK))]}


def check_manifest(m, binding):
    require(type(m) is dict and set(m) == {'contract','binding_sha256','raw_bytes','full_sha256','state_sha256','public_sha256','chunks'}, 'MANIFEST')
    require(len(inputs.encode(m)) <= 16384 and m['contract'] == CONTRACT
            and m['binding_sha256'] == digest(inputs.encode(binding)), 'MANIFEST_BINDING')
    require(type(m['raw_bytes']) is int and 0 < m['raw_bytes'] <= MAX_BYTES and type(m['chunks']) is list
            and len(m['chunks']) == (m['raw_bytes']+BLOCK-1)//BLOCK <= MAX_PARTS, 'MANIFEST_BUDGET')
    from .shadow_prestate_compute import is_sha
    require(all(is_sha(m[k]) for k in ('full_sha256','state_sha256','public_sha256')), 'MANIFEST_SHA')
    for i,part in enumerate(m['chunks']):
        require(type(part) is dict and set(part) == {'ordinal','bytes','sha256'}
                and type(part['ordinal']) is int and part['ordinal'] == i
                and type(part['bytes']) is int and part['bytes'] == min(BLOCK,m['raw_bytes']-i*BLOCK)
                and is_sha(part['sha256']), 'CHUNK_LAYOUT')


def rebuild(m, parts, binding):
    check_manifest(m,binding); raw=bytearray(); count=0
    for i,part in enumerate(parts):
        require(i < len(m['chunks']) and type(part) is bytes and 0 < len(part) <= BLOCK, 'CHUNK_BOUNDS')
        expected=m['chunks'][i]
        require(len(part) == expected['bytes'] and digest(part) == expected['sha256'], 'CHUNK_SHA')
        raw.extend(part); count+=1
        require(len(raw) <= MAX_BYTES, 'TOTAL_BUDGET')
    require(count == len(m['chunks']) and len(raw) == m['raw_bytes'] and digest(bytes(raw)) == m['full_sha256'], 'INCOMPLETE')
    value=decode(bytes(raw)); checked_result(value)
    require(value['state_sha256'] == m['state_sha256'] and digest(inputs.public_result(value)) == m['public_sha256'], 'RESULT_SHA')
    return value


def pack(value, binding):
    require(wire_selected(binding), 'WIRE_MODE'); raw=encode(value)
    return {'manifest':manifest(raw,value,binding), 'parts':[base64.b64encode(raw[o:o+BLOCK]).decode('ascii') for o in range(0,len(raw),BLOCK)]}


def unpack(packet, binding):
    require(wire_selected(binding) and type(packet) is dict and set(packet) == {'manifest','parts'}, 'WIRE_MODE')
    check_manifest(packet['manifest'],binding)
    require(type(packet['parts']) is list and len(packet['parts']) == len(packet['manifest']['chunks']), 'PART_COUNT')
    def parts():
        for value in packet['parts']:
            require(type(value) is str and 0 < len(value) <= 4*((BLOCK+2)//3), 'WIRE_PART_BOUNDS')
            try: raw=base64.b64decode(value,validate=True)
            except (ValueError,UnicodeEncodeError): inputs.reject('SEGMENTED_RESULT_BASE64')
            require(base64.b64encode(raw).decode('ascii') == value, 'WIRE_CANONICAL'); yield raw
    return rebuild(packet['manifest'],parts(),binding)


def schema(c, *, create=False, optional=False):
    require(c.in_transaction, 'TRANSACTION_REQUIRED')
    found={r[0]:r[1] for r in c.execute('SELECT name,sql FROM sqlite_master') if r[0] in DDL}
    if not found and create:
        for sql in DDL.values(): c.execute(sql)
        found=DDL
    if not found and optional:return False
    require(found == DDL, 'SCHEMA'); return True


def capacity(c):
    if not schema(c,optional=True):return {'contract':CONTRACT,'archive_schema':'ABSENT','records':0,'charged_content_bytes':0}
    count=c.execute(f'SELECT count(*) FROM {RECORDS}').fetchone()[0]
    blocks=c.execute(f'SELECT count(*) FROM {BLOCKS}').fetchone()[0]
    # Two reference copies reserve the daily reference and full current-head
    # reference even though only the latest head is retained. Never undercharge.
    size=sum(c.execute(f'SELECT coalesce(sum({terms}),0) FROM {table}').fetchone()[0] for table,terms in (
        (BLOCKS,'length(CAST(account AS BLOB))+length(CAST(sha AS BLOB))+length(meta)+length(packed)'),
        (RECORDS,'length(CAST(run_id AS BLOB))+length(CAST(account AS BLOB))+length(binding)+length(manifest)+3*length(reference)')))
    require(count <= MAX_RECORDS and blocks <= MAX_RECORDS*MAX_PARTS and size <= MAX_STORED, 'QUOTA')
    return {'contract':CONTRACT,'archive_schema':'PRESENT','records':count,'blocks':blocks,'charged_content_bytes':size,
            'max_content_bytes':MAX_STORED,'max_records':MAX_RECORDS,'max_result_bytes':MAX_BYTES}


def binding(s, row):
    data=json.loads(row['content']); evidence=data.get('compute_process',{})
    require(enabled(s) and row['account_id'] == s['account_id'] and row['strategy_id'] == s['id']
            and data.get('execution_owner',{}).get('writer_sessions') and not data.get('retry_authorization'), 'SCOPE')
    bound=evidence.get('binding',{})
    require(type(bound) is dict and bound.get('result_contract') == CONTRACT
            and type(bound.get('result_context')) is dict, 'WORKER_CONTRACT')
    return {'contract':CONTRACT,**inputs.scope(s,row,row['fence'],inputs.operation_of(row)),
            'strategy_sha256':s['sha'],'input_ref':data['decision_input_ref'],'reserved_input_sha256':data['input_sha256'],
            'code_identity':s['content']['code_identity'],'execution_owner_sha256':digest(data['execution_owner']),
            'worker_binding_sha256':digest(inputs.encode(bound)),'trade_date':row['trade_date'],
            'result_context':bound['result_context']}


def reference(row, m):
    return {'contract':CONTRACT,'run_id':row['id'],'account_id':row['account_id'],'strategy_id':row['strategy_id'],
            'fence':row['fence'],'trade_date':row['trade_date'],'manifest_sha256':digest(inputs.encode(m)),
            'full_sha256':m['full_sha256'],'public_sha256':m['public_sha256'],'state_sha256':m['state_sha256']}


def unpack_block(account,key,meta,packed):
    require(type(meta) is bytes and 0 < len(meta) <= 4096 and type(packed) is bytes and 0 < len(packed) <= BLOCK, 'BLOCK_BOUNDS')
    obj=inputs.decode(meta)
    require(type(obj) is dict and set(obj) == {'contract','account','sha256','raw_bytes','stored_bytes','codec'}
            and obj['contract'] == CONTRACT and obj['account'] == account and obj['sha256'] == key
            and type(obj['raw_bytes']) is int and 0 < obj['raw_bytes'] <= BLOCK
            and type(obj['stored_bytes']) is int and obj['stored_bytes'] == len(packed), 'BLOCK_BINDING')
    if obj['codec'] == 'raw': raw=packed
    elif obj['codec'] == 'zlib':
        try:
            dec=zlib.decompressobj();raw=dec.decompress(packed,obj['raw_bytes']+1)
            require(len(raw) == obj['raw_bytes'] and dec.eof and not dec.unused_data and not dec.unconsumed_tail, 'STREAM_BOUNDARY')
        except zlib.error:inputs.reject('SEGMENTED_RESULT_STREAM')
    else: inputs.reject('SEGMENTED_RESULT_CODEC')
    require(len(raw) == obj['raw_bytes'] and digest(raw) == key, 'BLOCK_SHA'); return raw


def _record(c, s, row, *, budget=None, publishing=False):
    """Read and verify current metadata; never a reusable block/authority proof."""
    schema(c); expected=inputs.encode(binding(s,row)); data=json.loads(row['content'])
    if not publishing:
        require(row['status'] in ('COMPLETED','RECONCILED_MISSING') and 'result' not in data, 'RESULT_AUTHORITY')
    lengths=c.execute(f'SELECT account,length(binding),length(manifest),length(reference) FROM {RECORDS} WHERE run_id=?',(row['id'],)).fetchone()
    require(lengths is not None and lengths[0] == s['account_id'] and 0 < lengths[1] <= 16384
            and 0 < lengths[2] <= 16384 and 0 < lengths[3] <= 2048, 'RECORD_MISSING_OR_BOUNDS')
    if budget is not None:budget.charge(sum(lengths[1:]),1)
    item=c.execute(f'SELECT binding,manifest,reference FROM {RECORDS} WHERE run_id=?',(row['id'],)).fetchone()
    require(item[0] == expected, 'BINDING');m=inputs.decode(item[1]);check_manifest(m,inputs.decode(expected))
    ref=reference(row,m)
    require(item[2] == inputs.encode(ref), 'REFERENCE')
    if not publishing:require(inputs.encode(data.get('result_ref')) == item[2], 'DAILY_REFERENCE')
    return m,expected


def load(c, s, row, *, budget=None, publishing=False):
    """No strategy/lineage/governance recursion. Callers own those checks."""
    m,expected=_record(c,s,row,budget=budget,publishing=publishing)
    def parts():
        for part in m['chunks']:
            key=part['sha256']
            sizes=c.execute(f'SELECT length(meta),length(packed) FROM {BLOCKS} WHERE account=? AND sha=?',(s['account_id'],key)).fetchone()
            require(sizes is not None and 0 < sizes[0] <= 4096 and 0 < sizes[1] <= BLOCK, 'BLOCK_MISSING_OR_BOUNDS')
            if budget is not None:budget.charge(sum(sizes)+part['bytes'],1)
            stored=c.execute(f'SELECT meta,packed FROM {BLOCKS} WHERE account=? AND sha=?',(s['account_id'],key)).fetchone()
            yield unpack_block(s['account_id'],key,*stored)
    result=rebuild(m,parts(),inputs.decode(expected))
    require(result['business_date'] == row['trade_date']
            and result['frozen_sha256'] == inputs.decode(expected)['result_context']['frozen_sha256'], 'DATE_OR_FROZEN')
    return result


def store(c, s, row, result):
    require(enabled(s) and row['status'] == 'RUNNING', 'UNRESERVED');schema(c)
    require(c.execute(f'SELECT 1 FROM {RECORDS} WHERE run_id=?',(row['id'],)).fetchone() is None, 'DUPLICATE')
    raw=encode(result);bound=inputs.encode(binding(s,row));m=manifest(raw,result,inputs.decode(bound));body=inputs.encode(m)
    ref=reference(row,m);refraw=inputs.encode(ref);require(len(body) <= 16384 and len(bound) <= 16384 and len(refraw) <= 2048, 'METADATA_BUDGET')
    blocks={};account=s['account_id']
    for offset in range(0,len(raw),BLOCK):
        part=raw[offset:offset+BLOCK];key=digest(part)
        sizes=c.execute(f'SELECT length(meta),length(packed) FROM {BLOCKS} WHERE account=? AND sha=?',(account,key)).fetchone()
        if sizes is not None:
            require(0 < sizes[0] <= 4096 and 0 < sizes[1] <= BLOCK, 'EXISTING_BLOCK_BOUNDS')
            old=c.execute(f'SELECT meta,packed FROM {BLOCKS} WHERE account=? AND sha=?',(account,key)).fetchone()
            require(unpack_block(account,key,*old) == part, 'EXISTING_BLOCK')
        else:
            packed=zlib.compress(part,6);codec='zlib'
            if len(packed) >= len(part): packed=part;codec='raw'
            meta=inputs.encode({'contract':CONTRACT,'account':account,'sha256':key,'raw_bytes':len(part),'stored_bytes':len(packed),'codec':codec})
            blocks[key]=(meta,packed)
    added=len(row['id'].encode())+len(account.encode())+len(bound)+len(body)+3*len(refraw)
    added+=sum(len(account.encode())+len(k.encode())+len(meta)+len(packed) for k,(meta,packed) in blocks.items())
    used=capacity(c);require(used['records'] < MAX_RECORDS and used['charged_content_bytes']+added <= MAX_STORED, 'QUOTA')
    from .shadow_packed_inputs import require_capacity
    require_capacity(c,adding_bytes=added)
    for key,(meta,packed) in blocks.items():c.execute(f'INSERT INTO {BLOCKS} VALUES(?,?,?,?)',(account,key,meta,packed))
    c.execute(f'INSERT INTO {RECORDS} VALUES(?,?,?,?,?)',(row['id'],account,bound,body,refraw))
    require(encode(load(c,s,row,publishing=True)) == raw, 'PUBLICATION_BYTES')
    return ref


def hydrate_state(c, s):
    state=s['state']
    if not enabled(s):
        require(state is None or 'result_ref' not in state, 'STATE_MODE'); return state
    if state is None:
        require(c.execute("SELECT 1 FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING')",(s['id'],)).fetchone() is None, 'MISSING_STATE_HEAD')
        return None
    require(type(state) is dict and set(state) == {'session_date','frozen_account','result_ref'}, 'STATE_FORMAT')
    latest=c.execute("SELECT * FROM shadow_daily_runs WHERE strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date DESC LIMIT 1",(s['id'],)).fetchone()
    require(latest is not None and latest['trade_date'] == state['session_date']
            and inputs.encode(json.loads(latest['content']).get('result_ref')) == inputs.encode(state['result_ref']), 'STATE_HEAD')
    full=load(c,s,latest)
    require(digest(state['frozen_account']) == binding(s,latest)['result_context']['frozen_account_sha256'], 'FROZEN_ACCOUNT')
    return {'session_date':state['session_date'],'frozen_account':state['frozen_account'],
            'accepted_rows':full['accepted_rows'],'accepted_batches':full['accepted_batches'],'engine_result':full}


def persist_state(s, state, ref):
    if not enabled(s):return state
    require(type(ref) is dict and ref.get('contract') == CONTRACT, 'MISSING_PUBLICATION')
    return {k:state[k] for k in ('session_date','frozen_account')} | {'result_ref':ref}
