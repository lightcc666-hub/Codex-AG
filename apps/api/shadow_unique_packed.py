"""Opt-in compressed exact UNIQUE documents in the managed API transaction.

New Linux synthetic BACKFILL/IN_PROCESS accounts only. No SESSION, migration,
takeover or external authority. The inner UNIQUE document and limits are intact.
"""
import os
import sys
import threading

from . import shadow_inputs as inputs, shadow_unique_inputs as unique
from . import shadow_packed_audit as codec, shadow_parent_chain as chain
from .core import digest

CONTRACT = 'FROZEN_UNIQUE_PACKED_V1'
PREFIX = 'suip1_'
MAX_BINDINGS = 64
MAX_STORED_BYTES = 16 * 1024 * 1024
# Bound each SQL materialization, not the archive/parent budgets or process RSS.
READ_BATCH_REFS = 64
MEMO_BLOCKS = 512
MEMO_BODY_BYTES = 1024 * 1024
BLOCKS = 'shadow_unique_packed_blocks_v1'
RECIPES = 'shadow_unique_packed_recipes_v1'
BINDINGS = 'shadow_unique_packed_bindings_v1'
COMMITS = 'shadow_unique_packed_commits_v1'
DDL = {
    BLOCKS: f'CREATE TABLE {BLOCKS}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), packed BLOB NOT NULL CHECK(length(packed)<=16384), PRIMARY KEY(account,sha))',
    RECIPES: f'CREATE TABLE {RECIPES}(account TEXT NOT NULL, sha TEXT NOT NULL, meta BLOB NOT NULL CHECK(length(meta)<=4096), content BLOB NOT NULL CHECK(length(content)<={codec.HEADER.size+codec.MAX_REFS*codec.REF.size}), PRIMARY KEY(account,sha))',
    BINDINGS: f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES shadow_daily_runs(id), fence INTEGER NOT NULL CHECK(fence>0), account TEXT NOT NULL, doc_sha TEXT NOT NULL, recipe_sha TEXT NOT NULL, envelope BLOB NOT NULL CHECK(length(envelope)<=4096), receipt_bytes INTEGER NOT NULL CHECK(receipt_bytes>0 AND receipt_bytes<=4096), UNIQUE(run_id,fence), FOREIGN KEY(account,recipe_sha) REFERENCES {RECIPES}(account,sha))',
    COMMITS: f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id), ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref), content BLOB NOT NULL CHECK(length(content)<=4096))',
}
for table in tuple(DDL):
    for action in ('UPDATE', 'DELETE'):
        name = table + '_no_' + action.lower()
        DDL[name] = f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'unique packed immutable'); END"


def require(ok, code):
    if not ok: inputs.reject('UNIQUE_PACKED_' + code)


def selected(config): return config.get('input_capture', 'NONE') == CONTRACT


def require_mode(s):
    content = s['content']; cfg = content['config']
    from . import shadow_prestate_compute as prestate
    if prestate.selected(cfg):prestate.require_mode(s)
    require(selected(cfg) and sys.platform == 'linux' and cfg.get('compute_mode', 'IN_PROCESS') in ('IN_PROCESS',prestate.MODE)
            and cfg.get('compute_transport', 'JSON_V1') == 'JSON_V1' and cfg.get('input_lineage', 'OFF') == 'OFF'
            and cfg.get('packed_archive_check', 'OFF') == 'OFF'
            and content.get('account_mode') == 'BACKFILL' and content.get('synthetic') is True, 'MODE')


def schema(c, *, create=False):
    require(c.in_transaction, 'TRANSACTION')
    query = 'SELECT name,sql FROM sqlite_master WHERE name IN (' + ','.join('?' for _ in DDL) + ')'
    found = {r['name']:r['sql'] for r in c.execute(query, tuple(DDL))}
    if not found and create:
        for sql in DDL.values(): c.execute(sql)
        found = {r['name']:r['sql'] for r in c.execute(query, tuple(DDL))}
    require(found == DDL, 'SCHEMA')


def receipt(run, ref, sha):
    return inputs.encode({'contract':CONTRACT, 'run_id':run, 'input_ref':ref, 'result_sha256':sha, 'real_forward_days':0})


def receipt_size(run): return len(receipt(run, PREFIX+'0'*64, '0'*64))


def capacity(c, *, replacing_account=None, proposed_sessions=0, consuming_run=None):
    from .shadow_runtime import strategy
    require(c.in_transaction, 'TRANSACTION')
    present = bool(c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+','.join('?' for _ in DDL)+') LIMIT 1', tuple(DDL)).fetchone())
    count = blocks = recipes = envelopes = reserved = actual = committed = plans = 0; covered = set()
    if present:
        schema(c)
        blocks = c.execute(f'SELECT coalesce(sum(length(meta)+length(packed)),0) FROM {BLOCKS}').fetchone()[0]
        recipes = c.execute(f'SELECT coalesce(sum(length(meta)+length(content)),0) FROM {RECIPES}').fetchone()[0]
        count,envelopes,reserved = c.execute(f'SELECT count(*),coalesce(sum(length(envelope)),0),coalesce(sum(receipt_bytes),0) FROM {BINDINGS}').fetchone()
        committed,actual = c.execute(f'SELECT count(*),coalesce(sum(length(content)),0) FROM {COMMITS}').fetchone()
        covered = {tuple(r) for r in c.execute(f'SELECT DISTINCT r.strategy_id,r.trade_date FROM {BINDINGS} b JOIN shadow_daily_runs r ON r.id=b.run_id')}
    if consuming_run is not None:
        row = c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?', (consuming_run,)).fetchone()
        require(row is not None, 'SCOPE'); covered.add(tuple(row))
    pending = proposed_sessions
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s = strategy(c,row['id'])
        if not selected(s['content']['config']) or row['account_id'] == replacing_account: continue
        require_mode(s); require(present, 'SCHEMA'); plans += 1
        pending += sum((s['id'],day) not in covered for day in chain._dates(s))
    require(actual <= reserved, 'RECEIPT_ACCOUNTING')
    base = blocks + recipes + envelopes
    return {'contract':CONTRACT, 'archive_schema':'PRESENT' if present else 'ABSENT', 'used_bindings':count,
            'charged_content_bytes':base+reserved, 'stored_content_bytes':base+actual,
            'blocks_bytes':blocks, 'recipes_bytes':recipes, 'envelopes_bytes':envelopes,
            'reserved_receipt_bytes':reserved, 'stored_receipt_bytes':actual, 'committed_runs':committed,
            'active_frozen_plans':plans, 'pending_first_attempts':pending, 'single_document_bytes':inputs.MAX_BYTES,
            'real_forward_days':0}


def _envelope(doc, recipe_sha, doc_sha):
    # Only facts known BEFORE computing. Results are bound in a later receipt.
    return inputs.encode({'contract':CONTRACT, 'input_contract':unique.CONTRACT, 'scope':doc['scope'],
        'trade_date':doc['input']['session_date'], 'document_sha256':doc_sha, 'recipe_sha256':recipe_sha,
        'source_sha256':digest(inputs.encode(doc['provenance'])), 'parent_sha256':digest(inputs.encode(doc['parent']))})


class _BlockReadBudget(chain.Budget):
    """One synchronous ancestry traversal; never cache authority or DB reads."""
    def __init__(self, connection):
        super().__init__()
        self.connection = connection
        self.pid = os.getpid()
        self.thread = threading.get_ident()
        self.closed = False
        self.blocks = {}
        self.body_bytes = 0

    def decode_block(self, connection, account, key, meta, packed):
        eligible = (not self.closed and connection is self.connection
                    and os.getpid() == self.pid and threading.get_ident() == self.thread)
        identity = account, key
        previous = self.blocks.get(identity) if eligible else None
        # These are freshly read immutable bytes, not a cached database fact.
        if previous is not None and meta == previous[0] and packed == previous[1]:
            return previous[2]
        raw = codec.unpack(account, key, meta, packed, contract=CONTRACT)
        size = len(meta) + len(packed) + len(raw)
        if (eligible and identity not in self.blocks and len(self.blocks) < MEMO_BLOCKS
                and self.body_bytes + size <= MEMO_BODY_BYTES):
            self.blocks[identity] = meta, packed, raw
            self.body_bytes += size
        return raw

    def close(self):
        self.closed = True
        self.blocks.clear()
        self.body_bytes = 0
        self.connection = None


def read_document(c, ref, expected, *, budget=None):
    schema(c); inputs.validate_scope(expected)
    require(type(ref) is str and ref.startswith(PREFIX) and len(ref) == len(PREFIX)+64, 'REFERENCE')
    row = c.execute(f'SELECT * FROM {BINDINGS} WHERE ref=?', (ref,)).fetchone()
    require(row is not None and (row['run_id'],row['fence'],row['account'],row['receipt_bytes']) ==
            (expected['run_id'],expected['fence'],expected['account_id'],receipt_size(expected['run_id']))
            and ref == PREFIX+row['doc_sha'], 'BINDING')
    require(type(row['envelope']) is bytes and 0<len(row['envelope'])<=4096,'ENVELOPE_BOUNDS')
    sizes = c.execute(f'SELECT length(meta),length(content) FROM {RECIPES} WHERE account=? AND sha=?', (row['account'],row['recipe_sha'])).fetchone()
    require(sizes is not None and 0<sizes[0]<=4096 and codec.HEADER.size<=sizes[1]<=codec.HEADER.size+codec.MAX_REFS*codec.REF.size, 'RECIPE_BOUNDS')
    meta,body = c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?', (row['account'],row['recipe_sha'])).fetchone()
    require(type(body) is bytes and digest(body)==row['recipe_sha']
            and meta==inputs.encode({'contract':CONTRACT,'account':row['account'],'sha256':row['recipe_sha']}), 'RECIPE_SHA')
    magic,size,sha,count = codec.HEADER.unpack_from(body)
    require(magic==codec.MAGIC and 0<size<=inputs.MAX_BYTES and sha.hex()==row['doc_sha']
            and 0<count<=codec.MAX_REFS and len(body)==codec.HEADER.size+count*codec.REF.size, 'RECIPE_HEADER')
    if budget is not None:
        # Count full expansion, format metadata and every reference. Stored block
        # reads below are additionally charged; this is not a physical IO meter.
        budget.nodes += 1; budget.charge(size+len(meta)+len(body)+len(row['envelope']),count+1)
    refs=[];total=0
    for i in range(count):
        key,length=codec.REF.unpack_from(body,codec.HEADER.size+i*codec.REF.size);total+=length
        require(0<length<=codec.MAX_BLOCK and total<=inputs.MAX_BYTES,'EXPANSION');refs.append((key.hex(),length))
    require(total==size,'EXPANSION')
    parts=[]
    for start in range(0,len(refs),READ_BATCH_REFS):
        batch=refs[start:start+READ_BATCH_REFS]
        keys=list(dict.fromkeys(key for key,_ in batch))
        placeholders=','.join('?' for _ in keys);parameters=(row['account'],*keys)
        found=c.execute(f'SELECT sha,length(meta),length(packed) FROM {BLOCKS} WHERE account=? AND sha IN ({placeholders})',parameters).fetchall()
        sizes={item[0]:tuple(item[1:]) for item in found}
        require(len(found)==len(sizes)==len(keys) and set(sizes)==set(keys),'BLOCK_BOUNDS')
        # Charge every reference (including repeats) BEFORE fetching its body.
        for key,_ in batch:
            lengths=sizes[key]
            require(all(type(n) is int for n in lengths) and 0<lengths[0]<=4096 and 0<lengths[1]<=codec.MAX_BLOCK,'BLOCK_BOUNDS')
            if budget is not None:budget.charge(sum(lengths))
        # SQL bounds materialized bodies even if the length view changed. The
        # second check below also requires exact agreement with that first view.
        found=c.execute(f"SELECT sha,meta,packed FROM {BLOCKS} WHERE account=? AND sha IN ({placeholders}) AND typeof(meta)='blob' AND typeof(packed)='blob' AND length(meta) BETWEEN 1 AND 4096 AND length(packed) BETWEEN 1 AND {codec.MAX_BLOCK}",parameters).fetchall()
        bodies={item[0]:tuple(item[1:]) for item in found}
        require(len(found)==len(bodies)==len(keys) and set(bodies)==set(keys),'BLOCK_BOUNDS')
        for key,length in batch:
            meta,packed=bodies[key]
            require(type(meta) is bytes and type(packed) is bytes and (len(meta),len(packed))==sizes[key],'BLOCK_BOUNDS')
            raw=(budget.decode_block(c,row['account'],key,meta,packed) if type(budget) is _BlockReadBudget
                 else codec.unpack(row['account'],key,meta,packed,contract=CONTRACT))
            require(len(raw)==length,'BLOCK_LENGTH');parts.append(raw)
            if budget is not None:budget.charge() # Preserve deadline checks while decoding the batch.
    raw=b''.join(parts);require(len(raw)==size and digest(raw)==row['doc_sha'],'DOCUMENT_SHA')
    doc=inputs.decode(raw);unique.arguments(doc)
    require(doc['scope']==expected and row['envelope']==_envelope(doc,row['recipe_sha'],row['doc_sha']),'DOCUMENT_BINDING')
    return raw,doc


def read(c, ref, expected, *, budget=None):
    raw,doc=read_document(c,ref,expected,budget=budget)
    return unique.arguments(doc), {**expected, **doc['provenance'], 'contract':CONTRACT,
        'payload_sha256':digest(raw), 'parent_chain':{'contract':CONTRACT,'parent':doc['parent']}}


def store(c, doc):
    from .shadow_packed_inputs import require_capacity
    schema(c);raw=inputs.encode(doc);unique.arguments(doc)
    sha=digest(raw);ref=PREFIX+sha;scope=doc['scope'];account=scope['account_id']
    old=c.execute(f'SELECT ref FROM {BINDINGS} WHERE run_id=? AND fence=?',(scope['run_id'],scope['fence'])).fetchone()
    if old:
        require(old[0]==ref and read_document(c,ref,scope)[0]==raw,'REBIND');require_capacity(c);return ref
    recipe,blocks=codec.prepare(account,raw,contract=CONTRACT);key=digest(recipe)
    meta=inputs.encode({'contract':CONTRACT,'account':account,'sha256':key})
    envelope=_envelope(doc,key,sha);require(len(envelope)<=4096,'ENVELOPE_BOUNDS');reserved=receipt_size(scope['run_id'])
    added=len(envelope)+reserved;new=[]
    for block,(block_meta,packed) in blocks.items():
        found=c.execute(f'SELECT meta,packed FROM {BLOCKS} WHERE account=? AND sha=?',(account,block)).fetchone()
        if found:
            require(codec.unpack(account,block,*found,contract=CONTRACT)==codec.unpack(account,block,block_meta,packed,contract=CONTRACT),'BLOCK_CONFLICT')
        else:added+=len(block_meta)+len(packed);new.append((account,block,block_meta,packed))
    found=c.execute(f'SELECT meta,content FROM {RECIPES} WHERE account=? AND sha=?',(account,key)).fetchone()
    require(found is None or tuple(found)==(meta,recipe),'RECIPE_CONFLICT')
    if found is None:added+=len(meta)+len(recipe)
    require_capacity(c,consuming_run=scope['run_id'],adding_bindings=1,adding_bytes=added)
    c.executemany(f'INSERT INTO {BLOCKS} VALUES(?,?,?,?)',new)
    if found is None:c.execute(f'INSERT INTO {RECIPES} VALUES(?,?,?,?)',(account,key,meta,recipe))
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?,?,?,?,?)',(ref,scope['run_id'],scope['fence'],account,sha,key,envelope,reserved))
    require(read_document(c,ref,scope)[0]==raw,'EXACT_RECONSTRUCTION');return ref


def commit(c, run, ref, sha):
    from .shadow_packed_inputs import require_capacity
    schema(c);raw=receipt(run,ref,sha)
    row=c.execute(f'SELECT run_id,receipt_bytes FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone()
    require(row is not None and tuple(row)==(run,len(raw)),'RECEIPT_RESERVATION')
    require_capacity(c);c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)',(run,ref,raw))


def verify_commit(c, run, ref, sha):
    schema(c);row=c.execute(f'SELECT ref,content FROM {COMMITS} WHERE run_id=?',(run,)).fetchone()
    require(row is not None and tuple(row)==(ref,receipt(run,ref,sha)),'COMMIT')


def validate_attempt(s, row, data, payload, env):
    require(not data.get('retry_authorization') and not env.get('source_ref'),'RETRY_UNSUPPORTED')


def _public(c, row, data, *, budget=None): return unique._public(c,row,data,_archive=sys.modules[__name__],budget=budget)
def _node(c, s, row, budget): return unique._node(c,s,row,budget,_archive=sys.modules[__name__])
def for_run(c, s, row, *, admission_var=None):
    budget = _BlockReadBudget(c)
    try:
        return unique.for_run(c,s,row,admission_var=admission_var,_archive=sys.modules[__name__],_budget=budget)
    finally:
        budget.close()
def freeze(c, s, row, fence, data, payload, operation):
    return unique.freeze(c,s,row,fence,data,payload,operation,_archive=sys.modules[__name__])
