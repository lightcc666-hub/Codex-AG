"""Opt-in synthetic result audit copy; never a replacement result or authority.

Uses the application's existing transaction and input identity. All legacy input
and full output limits remain in force. No task registration, recovery grants,
second ledger, cross-request cache or filesystem rollback claim.
"""
import json
import zlib

from .core import digest
from . import shadow_inputs as inputs

CONTRACT = 'CAS_RESULT_AUDIT_V1'
BLOCK = 128 * 1024
MAX_RECORDS = 64
MAX_BYTES = 8 * 1024 * 1024
BLOCKS = 'shadow_result_cas_blocks_v1'
RECORDS = 'shadow_result_cas_records_v1'
DDL = {
    BLOCKS: f"CREATE TABLE {BLOCKS}(account TEXT NOT NULL,sha TEXT NOT NULL,meta BLOB NOT NULL CHECK(typeof(meta)='blob' AND length(meta)<=4096),packed BLOB NOT NULL CHECK(typeof(packed)='blob' AND length(packed) BETWEEN 1 AND {BLOCK}),PRIMARY KEY(account,sha))",
    RECORDS: f"CREATE TABLE {RECORDS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id),account TEXT NOT NULL,binding BLOB NOT NULL CHECK(typeof(binding)='blob' AND length(binding)<=8192),manifest BLOB NOT NULL CHECK(typeof(manifest)='blob' AND length(manifest)<=16384))",
}
for table in (BLOCKS, RECORDS):
    for op in ('UPDATE', 'DELETE'):
        name = table + '_no_' + op.lower()
        DDL[name] = f"CREATE TRIGGER {name} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'result audit immutable'); END"


def require(ok, code):
    if not ok: inputs.reject('RESULT_AUDIT_' + code)


def enabled(s):
    cfg = s['content']['config']; option = cfg.get('result_archive_check', 'OFF')
    require(option in ('OFF', CONTRACT), 'CONTRACT')
    if option == 'OFF': return False
    from . import shadow_unique_packed
    require(cfg.get('input_capture') == shadow_unique_packed.CONTRACT
            and cfg.get('compute_mode') == 'IN_PROCESS' and cfg.get('compute_transport') == 'JSON_V1'
            and cfg.get('input_lineage', 'OFF') == 'OFF' and cfg.get('packed_archive_check', 'OFF') == 'OFF'
            and s['content']['synthetic'] is True and s['content']['account_mode'] == 'BACKFILL', 'MODE')
    return True


def schema(c, *, create=False, optional=False):
    require(c.in_transaction, 'TRANSACTION_REQUIRED')
    found = {r[0]: r[1] for r in c.execute('SELECT name,sql FROM sqlite_master') if r[0] in DDL}
    if not found and create:
        for sql in DDL.values(): c.execute(sql)
        found = DDL
    if not found and optional: return False
    require(found == DDL, 'SCHEMA')
    return True


def capacity(c):
    if not schema(c, optional=True):
        return {'contract': CONTRACT, 'archive_schema': 'ABSENT', 'records': 0, 'charged_content_bytes': 0}
    count = c.execute(f'SELECT count(*) FROM {RECORDS}').fetchone()[0]
    blocks = c.execute(f'SELECT count(*) FROM {BLOCKS}').fetchone()[0]
    size = sum(c.execute(f'SELECT coalesce(sum({terms}),0) FROM {table}').fetchone()[0] for table, terms in (
        (BLOCKS, 'length(CAST(account AS BLOB))+length(CAST(sha AS BLOB))+length(meta)+length(packed)'),
        (RECORDS, 'length(CAST(run_id AS BLOB))+length(CAST(account AS BLOB))+length(binding)+length(manifest)')))
    require(count <= MAX_RECORDS and blocks <= MAX_RECORDS * 16 and size <= MAX_BYTES, 'QUOTA')
    return {'contract': CONTRACT, 'archive_schema': 'PRESENT', 'records': count, 'blocks': blocks,
            'charged_content_bytes': size, 'max_content_bytes': MAX_BYTES, 'max_records': MAX_RECORDS}


def binding(s, row):
    data = json.loads(row['content'])
    require(row['account_id'] == s['account_id'] and row['strategy_id'] == s['id']
            and type(row['fence']) is int and row['fence'] > 0
            and data.get('execution_owner', {}).get('writer_sessions')
            and not data.get('retry_authorization'), 'SCOPE')
    return {'contract': CONTRACT, **inputs.scope(s, row, row['fence'], inputs.operation_of(row)),
            'strategy_sha256': s['sha'], 'input_ref': data['decision_input_ref'],
            'reserved_input_sha256': data['input_sha256'], 'code_identity': s['content']['code_identity'],
            'execution_owner_sha256': digest(data['execution_owner']), 'trade_date': row['trade_date'],
            'scope_notice': 'SYNTHETIC_AUDIT_COPY_NOT_RECOVERY_AUTHORITY', 'real_forward_days': 0}


def unpack(account, key, meta, packed):
    require(type(meta) is bytes and 0 < len(meta) <= 4096 and type(packed) is bytes
            and 0 < len(packed) <= BLOCK, 'BLOCK_BOUNDS')
    obj = inputs.decode(meta)
    require(type(obj) is dict and set(obj) == {'contract', 'account', 'sha256', 'raw_bytes', 'stored_bytes', 'codec'}
            and obj['contract'] == CONTRACT and obj['account'] == account and obj['sha256'] == key, 'BLOCK_IDENTITY')
    require(type(obj['raw_bytes']) is int and 0 < obj['raw_bytes'] <= BLOCK
            and type(obj['stored_bytes']) is int and obj['stored_bytes'] == len(packed), 'BLOCK_SIZE')
    if obj['codec'] == 'raw': raw = packed
    elif obj['codec'] == 'zlib':
        try:
            dec = zlib.decompressobj(); raw = dec.decompress(packed, obj['raw_bytes'] + 1)
            require(len(raw) == obj['raw_bytes'] and dec.eof and not dec.unused_data and not dec.unconsumed_tail, 'STREAM_BOUNDARY')
        except zlib.error: inputs.reject('RESULT_AUDIT_STREAM')
    else:
        inputs.reject('RESULT_AUDIT_CODEC')
    require(len(raw) == obj['raw_bytes'] and digest(raw) == key, 'BLOCK_SHA')
    return raw


def verify(c, s, row, *, result=None, budget=None):
    if not enabled(s): return None
    schema(c)
    item = c.execute(f'SELECT account,length(binding),length(manifest) FROM {RECORDS} WHERE run_id=?', (row['id'],)).fetchone()
    require(item is not None and item[0] == s['account_id'] and 0 < item[1] <= 8192 and 0 < item[2] <= 16384, 'MISSING_OR_BOUNDS')
    if budget is not None: budget.charge(item[1] + item[2])
    stored = c.execute(f'SELECT binding,manifest FROM {RECORDS} WHERE run_id=?', (row['id'],)).fetchone()
    expected = inputs.encode(binding(s, row)); require(stored[0] == expected, 'BINDING')
    manifest = inputs.decode(stored[1])
    require(type(manifest) is dict and set(manifest) == {'contract', 'binding_sha256', 'raw_bytes', 'full_sha256', 'state_sha256', 'public_sha256', 'chunks'}
            and manifest['contract'] == CONTRACT and manifest['binding_sha256'] == digest(expected), 'MANIFEST')
    size = manifest['raw_bytes']; refs = manifest['chunks']
    require(type(size) is int and 0 < size <= inputs.MAX_BYTES and type(refs) is list
            and len(refs) == (size + BLOCK - 1) // BLOCK, 'RESULT_BOUNDS')
    raw = bytearray()
    for index, key in enumerate(refs):
        require(type(key) is str and len(key) == 64 and all(x in '0123456789abcdef' for x in key), 'REFERENCE')
        lengths = c.execute(f'SELECT length(meta),length(packed) FROM {BLOCKS} WHERE account=? AND sha=?', (item[0], key)).fetchone()
        require(lengths is not None and 0 < lengths[0] <= 4096 and 0 < lengths[1] <= BLOCK, 'BLOCK_MISSING_OR_BOUNDS')
        if budget is not None: budget.charge(sum(lengths) + min(BLOCK, size - len(raw)), 1)
        block = c.execute(f'SELECT meta,packed FROM {BLOCKS} WHERE account=? AND sha=?', (item[0], key)).fetchone()
        part = unpack(item[0], key, *block)
        require(len(part) == min(BLOCK, size - index * BLOCK), 'ORDER_OR_SIZE'); raw.extend(part)
    require(digest(bytes(raw)) == manifest['full_sha256'], 'FULL_SHA')
    full = inputs.decode(bytes(raw)); require(type(full) is dict, 'RESULT_TYPE')
    public = inputs.public_result(full)
    require(full.get('state_sha256') == manifest['state_sha256'] == digest({k:v for k,v in full.items() if k != 'state_sha256'})
            and digest(public) == manifest['public_sha256'], 'RESULT')
    if result is None:
        require(row['status'] in ('COMPLETED', 'RECONCILED_MISSING')
                and public == json.loads(row['content']).get('result'), 'PUBLIC_RESULT')
    else: require(inputs.encode(result) == bytes(raw), 'PUBLICATION_BYTES')
    if budget is not None: budget.charge()
    return bytes(raw)


def store(c, s, row, result):
    if not enabled(s): return
    schema(c); require(row['status'] == 'RUNNING', 'UNRESERVED')
    # Publication checks already validated owner/fence, actual input, sources,
    # ledger prefix and state. This copy adds no authorization of its own.
    raw = inputs.encode(result); bound = inputs.encode(binding(s, row))
    require(len(bound) <= 8192, 'BINDING_BOUNDS')
    require(c.execute(f'SELECT 1 FROM {RECORDS} WHERE run_id=?', (row['id'],)).fetchone() is None, 'DUPLICATE')
    chunks = {}; refs = []; account = s['account_id']
    for offset in range(0, len(raw), BLOCK):
        part = raw[offset:offset + BLOCK]; key = digest(part); refs.append(key)
        packed = zlib.compress(part, 6); codec = 'zlib'
        if len(packed) >= len(part): packed = part; codec = 'raw'
        meta = inputs.encode({'contract': CONTRACT, 'account': account, 'sha256': key,
                              'raw_bytes': len(part), 'stored_bytes': len(packed), 'codec': codec})
        lengths = c.execute(f'SELECT length(meta),length(packed) FROM {BLOCKS} WHERE account=? AND sha=?', (account, key)).fetchone()
        if lengths is not None:
            require(0 < lengths[0] <= 4096 and 0 < lengths[1] <= BLOCK, 'EXISTING_BLOCK_BOUNDS')
            old = c.execute(f'SELECT meta,packed FROM {BLOCKS} WHERE account=? AND sha=?', (account, key)).fetchone()
            require(unpack(account, key, *old) == part, 'EXISTING_BLOCK')
        else: chunks[key] = (meta, packed)
    manifest = inputs.encode({'contract': CONTRACT, 'binding_sha256': digest(bound), 'raw_bytes': len(raw),
        'full_sha256': digest(raw), 'state_sha256': result['state_sha256'],
        'public_sha256': digest(inputs.public_result(result)), 'chunks': refs})
    require(len(manifest) <= 16384, 'MANIFEST_BOUNDS')
    added = len(row['id'].encode()) + len(account.encode()) + len(bound) + len(manifest)
    added += sum(len(account.encode()) + len(k.encode()) + len(m) + len(p) for k, (m, p) in chunks.items())
    used = capacity(c)
    require(used['records'] < MAX_RECORDS and used['charged_content_bytes'] + added <= MAX_BYTES, 'QUOTA')
    from .shadow_packed_inputs import require_capacity
    require_capacity(c, adding_bytes=added)
    for key, (meta, packed) in chunks.items():
        c.execute(f'INSERT INTO {BLOCKS} VALUES(?,?,?,?)', (account, key, meta, packed))
    c.execute(f'INSERT INTO {RECORDS} VALUES(?,?,?,?)', (row['id'], account, bound, manifest))
    verify(c, s, row, result=result)
