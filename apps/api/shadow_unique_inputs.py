"""Opt-in complete unique documents, owned by the existing API transaction.

Only managed Linux IN_PROCESS/SESSION synthetic BACKFILL. V1/V2 bytes never migrate.
This is a new metering contract, not an increase of their old full-input limit.
"""
import json
import sys

from . import shadow_inputs as inputs, shadow_parent_chain as chain
from .shadow_compute_dedup import compact_keys, ALIASES
from .core import digest

CONTRACT = 'FROZEN_UNIQUE_V1'
MAPPING = 'PREVIOUS_HISTORY_ARGUMENTS_V1'
PREFIX = 'sui1_'
MAX_BINDINGS = 64
MAX_STORED_BYTES = 16 * 1024 * 1024
DOCS = 'shadow_unique_documents_v1'
BINDINGS = 'shadow_unique_bindings_v1'
COMMITS = 'shadow_unique_commits_v1'
RETRIES = 'shadow_unique_retry_bindings_v1'
RETRY_PREFIX = 'sur1_'
RETRY_CONTRACT = 'unique-original-once-v1'
RETRY_DDL = {RETRIES: f'CREATE TABLE {RETRIES}(ref TEXT PRIMARY KEY REFERENCES {BINDINGS}(ref), content BLOB NOT NULL CHECK(length(content)<=4096))'}
for action in ('UPDATE','DELETE'):
    RETRY_DDL[RETRIES+'_no_'+action.lower()] = f"CREATE TRIGGER {RETRIES}_no_{action.lower()} BEFORE {action} ON {RETRIES} BEGIN SELECT RAISE(ABORT,'unique retry immutable'); END"
DDL = {
    DOCS: f'CREATE TABLE {DOCS}(account TEXT NOT NULL, sha TEXT NOT NULL, content BLOB NOT NULL CHECK(length(content)<=2097152), PRIMARY KEY(account,sha))',
    BINDINGS: f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES shadow_daily_runs(id), fence INTEGER NOT NULL CHECK(fence>0), account TEXT NOT NULL, doc_sha TEXT NOT NULL, receipt_bytes INTEGER NOT NULL CHECK(receipt_bytes>0 AND receipt_bytes<=4096), UNIQUE(run_id,fence), FOREIGN KEY(account,doc_sha) REFERENCES {DOCS}(account,sha))',
    COMMITS: f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id), ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref), content BLOB NOT NULL CHECK(length(content)<=4096))',
}
for table in tuple(DDL):
    for action in ('UPDATE', 'DELETE'):
        name = table + '_no_' + action.lower()
        DDL[name] = f"CREATE TRIGGER {name} BEFORE {action} ON {table} BEGIN SELECT RAISE(ABORT,'unique input immutable'); END"


def require(ok, code):
    if not ok: inputs.reject('UNIQUE_' + code)


def selected(config):
    return config.get('input_capture', 'NONE') == CONTRACT


def require_mode(s):
    content = s['content']; cfg = content['config']
    require(selected(cfg) and sys.platform == 'linux' and cfg.get('compute_mode', 'IN_PROCESS') in ('IN_PROCESS','SESSION_SYNTHETIC')
            and cfg.get('compute_transport', 'JSON_V1') == 'JSON_V1' and cfg.get('input_lineage', 'OFF') == 'OFF'
            and cfg.get('packed_archive_check', 'OFF') == 'OFF'
            and content.get('account_mode') == 'BACKFILL' and content.get('synthetic') is True, 'MODE')


def schema(c, *, create=False):
    require(c.in_transaction, 'TRANSACTION')
    query = 'SELECT name,sql FROM sqlite_master WHERE name IN (' + ','.join('?' for _ in DDL) + ')'
    rows = {r['name']:r['sql'] for r in c.execute(query, tuple(DDL))}
    if not rows and create:
        for sql in DDL.values(): c.execute(sql)
        rows = {r['name']:r['sql'] for r in c.execute(query, tuple(DDL))}
    require(rows == DDL, 'SCHEMA')


def receipt(run, ref, sha):
    return inputs.encode({'contract':CONTRACT, 'run_id':run, 'input_ref':ref, 'result_sha256':sha, 'real_forward_days':0})


def receipt_size(run): return len(receipt(run, PREFIX + '0'*64, '0'*64))


def retry_schema(c, *, create=False, optional=False):
    require(c.in_transaction, 'TRANSACTION')
    rows={r['name']:r['sql'] for r in c.execute('SELECT name,sql FROM sqlite_master WHERE name IN ('+','.join('?' for _ in RETRY_DDL)+')',tuple(RETRY_DDL))}
    if not rows and create:
        for sql in RETRY_DDL.values():c.execute(sql)
        rows=dict(RETRY_DDL)
    if not rows and optional:return False
    require(rows==RETRY_DDL,'RETRY_SCHEMA');return True


def capacity(c, *, replacing_account=None, proposed_sessions=0, consuming_run=None):
    from .shadow_runtime import strategy
    present = bool(c.execute('SELECT 1 FROM sqlite_master WHERE name IN (' + ','.join('?' for _ in DDL) + ') LIMIT 1', tuple(DDL)).fetchone())
    count = content = reserved = actual = committed = plans = 0; covered = set()
    if present:
        schema(c)
        count, reserved = c.execute(f'SELECT count(*),coalesce(sum(receipt_bytes),0) FROM {BINDINGS}').fetchone()
        content = c.execute(f'SELECT coalesce(sum(length(content)),0) FROM {DOCS}').fetchone()[0]
        committed, actual = c.execute(f'SELECT count(*),coalesce(sum(length(content)),0) FROM {COMMITS}').fetchone()
        covered = {tuple(r) for r in c.execute(f'SELECT DISTINCT r.strategy_id,r.trade_date FROM {BINDINGS} b JOIN shadow_daily_runs r ON r.id=b.run_id')}
    retry_bytes=0
    if retry_schema(c,optional=True):
        require(present,'SCHEMA')
        retry_bytes=c.execute(f'SELECT coalesce(sum(length(content)),0) FROM {RETRIES}').fetchone()[0]
        content+=retry_bytes
    if consuming_run is not None:
        row = c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?', (consuming_run,)).fetchone()
        require(row is not None, 'SCOPE'); covered.add(tuple(row))
    pending = proposed_sessions
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s = strategy(c, row['id'])
        if not selected(s['content']['config']) or row['account_id'] == replacing_account: continue
        require_mode(s); require(present, 'SCHEMA')
        if s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC':retry_schema(c)
        days = chain._dates(s); plans += 1
        pending += sum((s['id'], day) not in covered for day in days)
    require(actual <= reserved, 'RECEIPT_ACCOUNTING')
    return {'contract':CONTRACT, 'archive_schema':'PRESENT' if present else 'ABSENT', 'used_bindings':count,
            'charged_content_bytes':content+reserved, 'stored_content_bytes':content+actual,
            'document_bytes':content-retry_bytes, 'retry_binding_bytes':retry_bytes, 'reserved_receipt_bytes':reserved, 'stored_receipt_bytes':actual,
            'committed_runs':committed, 'active_frozen_plans':plans, 'pending_first_attempts':pending,
            'single_document_bytes':inputs.MAX_BYTES, 'real_forward_days':0}


def arguments(doc):
    require(type(doc) is dict and set(doc) == {'contract','mapping','scope','provenance','parent','input'}, 'DOCUMENT')
    require(doc['contract'] == CONTRACT and doc['mapping'] == MAPPING, 'CONTRACT')
    scope = doc['scope']; inputs.validate_scope(scope)
    require(scope['fence'] <= 2**31, 'FENCE')
    body = doc['input']; operation = scope['operation']; evidence = doc['provenance']
    require(type(body) is dict and set(body) == compact_keys(operation), 'INPUT_FIELDS')
    require(type(evidence) is dict and set(evidence) == {'reserved_input_sha256','snapshot_id','snapshot_sha256',
            'engine_code_identity','execution_owner','trade_date','observation_references','scope_notice','real_forward_days','live_enabled'}
            and type(evidence.get('real_forward_days')) is int and evidence['real_forward_days'] == 0 and evidence.get('live_enabled') is False
            and evidence.get('trade_date') == body['session_date']
            and body['frozen']['account']['id'] == scope['account_id'], 'SCOPE')
    require(type(evidence['observation_references']) is list and len(evidence['observation_references']) <= 256, 'SOURCE_BOUNDS')
    previous = body['previous']
    if previous is None:
        require(doc['parent'] is None and operation == 'advance', 'GENESIS'); history = {k:[] for k in ALIASES}
    else:
        require(type(previous) is dict and type(doc['parent']) is dict and set(doc['parent']) == chain.PARENT_KEYS, 'PARENT')
        require(previous.get('state_sha256') == digest({k:v for k,v in previous.items() if k != 'state_sha256'})
                and all(type(previous.get(k)) is list for k in ALIASES), 'PREVIOUS_STATE')
        history = {k:previous[k] for k in ALIASES}
    require((body.get('mode') if operation == 'advance' else previous.get('mode')) == 'BACKFILL', 'MODE')
    payload = {**body, **history}  # Fixed references, never encode this legacy-shaped view.
    require(inputs.reserved_hash(payload, operation) == evidence.get('reserved_input_sha256'), 'RESERVATION')
    return payload


def validate_compute(payload,binding,operation):
    """Fixed trusted worker checks the API-bound arguments, not DB authority.

    The API has verified the full <=2MiB archive, including metadata. Here the
    compact body is independently bounded before aliases are compared. JSON_V1
    retains its old 32MiB framing limit; no arbitrary reconstruction is allowed.
    """
    require(binding.get('input_capture')==CONTRACT and binding.get('input_operation')==operation
            and operation in ('advance','gap') and type(binding.get('fence')) is int and binding['fence']>0
            and type(binding.get('unique_document_sha256')) is str and len(binding['unique_document_sha256'])==64
            and all(ch in '0123456789abcdef' for ch in binding['unique_document_sha256']), 'COMPUTE_BINDING')
    require(type(payload) is dict and set(payload)==compact_keys(operation)|set(ALIASES),'INPUT_FIELDS')
    inputs.encode({k:v for k,v in payload.items() if k not in ALIASES})
    previous=payload['previous']
    require(all(inputs.encode(payload[k])==inputs.encode(previous[k] if previous else []) for k in ALIASES),'HISTORY_ALIAS')
    require(payload['frozen']['account']['id']==binding.get('account_id')
            and (payload.get('mode') if operation=='advance' else previous['mode'])=='BACKFILL'
            and digest(payload)==binding.get('payload_sha256'),'COMPUTE_PAYLOAD')
    ref=binding.get('decision_input_ref');retry=binding.get('unique_retry_binding_sha256')
    require(type(ref) is str and (ref==PREFIX+binding['unique_document_sha256'] if retry is None else
            type(retry) is str and ref==RETRY_PREFIX+retry and len(retry)==64 and operation=='advance'),'COMPUTE_REFERENCE')


def read(c, ref, expected, *, budget=None):
    if type(ref) is str and ref.startswith(RETRY_PREFIX):return read_retry(c,ref,expected,budget=budget)
    schema(c); inputs.validate_scope(expected)
    require(type(ref) is str and ref.startswith(PREFIX) and len(ref) == len(PREFIX)+64, 'REFERENCE')
    row = c.execute(f'SELECT b.*,length(d.content) AS size FROM {BINDINGS} b JOIN {DOCS} d ON d.account=b.account AND d.sha=b.doc_sha WHERE b.ref=?', (ref,)).fetchone()
    require(row is not None and 0 < row['size'] <= inputs.MAX_BYTES, 'MISSING_OR_SIZE')
    if budget is not None:
        budget.nodes += 1; budget.charge(row['size'], 1)
    raw = c.execute(f'SELECT content FROM {DOCS} WHERE account=? AND sha=?', (row['account'], row['doc_sha'])).fetchone()[0]
    require(type(raw) is bytes and digest(raw) == row['doc_sha'] and ref == PREFIX+digest(raw), 'DOCUMENT_SHA')
    doc = inputs.decode(raw); require(doc['scope'] == expected, 'SCOPE')
    require((row['run_id'],row['fence'],row['account'],row['receipt_bytes']) ==
            (expected['run_id'],expected['fence'],expected['account_id'],receipt_size(expected['run_id'])), 'BINDING')
    payload = arguments(doc)
    envelope = {**expected, **doc['provenance'], 'contract':CONTRACT, 'payload_sha256':digest(raw),
                'parent_chain':{'contract':CONTRACT, 'parent':doc['parent']}}
    return payload, envelope


def read_retry(c, ref, expected, *, budget=None):
    schema(c);retry_schema(c);inputs.validate_scope(expected)
    require(expected['operation']=='advance' and expected['fence']>1,'RETRY_SCOPE')
    record=c.execute(f'SELECT length(content) FROM {RETRIES} WHERE ref=?',(ref,)).fetchone()
    require(record is not None and 0<record[0]<=4096,'RETRY_MISSING')
    if budget is not None:budget.charge(record[0],1)
    raw=c.execute(f'SELECT content FROM {RETRIES} WHERE ref=?',(ref,)).fetchone()[0]
    obj=inputs.decode(raw)
    require(type(obj) is dict and set(obj)=={'contract','scope','source_ref','document_sha256','payload_sha256','source_record_sha256','authorization_sha256'}
            and obj['contract']==RETRY_CONTRACT and ref==RETRY_PREFIX+digest(raw) and obj['scope']==expected,'RETRY_BINDING')
    source=obj['source_ref'];require(type(source) is str and source.startswith(PREFIX),'RETRY_SOURCE')
    payload,old=read(c,source,{**expected,'fence':expected['fence']-1},budget=budget)
    binding=c.execute(f'SELECT run_id,fence,account,doc_sha,receipt_bytes FROM {BINDINGS} WHERE ref=?',(ref,)).fetchone()
    require(binding is not None and tuple(binding)==(expected['run_id'],expected['fence'],expected['account_id'],old['payload_sha256'],receipt_size(expected['run_id']))
            and obj['document_sha256']==old['payload_sha256'] and obj['payload_sha256']==digest(payload),'RETRY_BINDING')
    return payload,{**old,**expected,'source_ref':source,'retry_authorization_sha256':obj['authorization_sha256'],
                    'retry_source_record_sha256':obj['source_record_sha256'],'retry_binding_sha256':digest(raw)}


def authorize_retry(c,s,row,authorization,binding):
    require_mode(s);retry_schema(c)
    data=json.loads(row['content']);payload,env=for_run(c,s,row)
    ref=data['decision_input_ref']
    require(s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' and row['status']=='RUNNING'
            and inputs.operation_of(row)=='advance' and ref.startswith(PREFIX) and not data.get('retry_authorization')
            and data.get('blocked_reason')=='SHADOW_COMPUTE_FAILED_VERIFIED' and data.get('failure_sha256')
            and not data.get('result') and binding.get('decision_input_ref')==ref and binding.get('input_capture')==CONTRACT
            and binding.get('unique_document_sha256')==env['payload_sha256'] and binding.get('input_operation')=='advance'
            and binding.get('payload_sha256')==digest(payload) and authorization.get('input_sha256')==digest(payload)
            and authorization.get('from_fence')==row['fence'] and authorization.get('to_fence')==row['fence']+1
            and authorization.get('actor')=='owner' and authorization.get('used') is True,'RETRY_AUTHORIZATION')
    obj={'contract':RETRY_CONTRACT,'scope':inputs.scope(s,row,row['fence']+1),'source_ref':ref,
         'document_sha256':env['payload_sha256'],'payload_sha256':digest(payload),
         'source_record_sha256':digest(data),'authorization_sha256':digest(authorization)}
    raw=inputs.encode(obj);require(len(raw)<=4096,'RETRY_BUDGET');new=RETRY_PREFIX+digest(raw)
    from .shadow_packed_inputs import require_capacity
    require_capacity(c,consuming_run=row['id'],adding_bindings=1,adding_bytes=len(raw)+receipt_size(row['id']))
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?,?,?)',(new,row['id'],row['fence']+1,s['account_id'],env['payload_sha256'],receipt_size(row['id'])))
    c.execute(f'INSERT INTO {RETRIES} VALUES(?,?)',(new,raw))
    read(c,new,obj['scope']);return new


def validate_attempt(s,row,data,payload,env):
    authorization=data.get('retry_authorization')
    if not authorization:
        require(not env.get('source_ref'),'RETRY_AUTHORIZATION');return
    history=data.get('retry_history')
    require(s['content']['config'].get('compute_mode')=='SESSION_SYNTHETIC' and env['operation']=='advance'
            and type(history) is list and len(history)==1 and history[0].get('fence')==row['fence']-1
            and authorization.get('from_fence')==row['fence']-1 and authorization.get('to_fence')==row['fence']
            and authorization.get('actor')=='owner' and authorization.get('used') is True
            and authorization.get('input_sha256')==digest(payload) and env.get('retry_authorization_sha256')==digest(authorization),'RETRY_AUTHORIZATION')
    original=history[0]['content']
    require(type(original) is dict and digest(original)==env.get('retry_source_record_sha256')
            and original.get('decision_input_ref')==env.get('source_ref') and not original.get('retry_authorization')
            and original.get('blocked_reason')=='SHADOW_COMPUTE_FAILED_VERIFIED' and original.get('failure_sha256')
            and not original.get('result') and original.get('input_operation')=='advance'
            and original.get('execution_owner')==env['execution_owner']
            and original.get('input_sha256')==env['reserved_input_sha256'],'RETRY_SOURCE_RECORD')


def store(c, doc):
    from .shadow_packed_inputs import require_capacity
    schema(c); raw = inputs.encode(doc); arguments(doc)
    sha = digest(raw); ref = PREFIX+sha; scope = doc['scope']; reserved = receipt_size(scope['run_id'])
    old = c.execute(f'SELECT ref FROM {BINDINGS} WHERE run_id=? AND fence=?', (scope['run_id'],scope['fence'])).fetchone()
    if old:
        require(old[0] == ref, 'REBIND'); read(c, ref, scope); return ref
    found = c.execute(f'SELECT content FROM {DOCS} WHERE account=? AND sha=?', (scope['account_id'],sha)).fetchone()
    require(found is None or found[0] == raw, 'DOCUMENT_CONFLICT')
    require_capacity(c, consuming_run=scope['run_id'], adding_bindings=1, adding_bytes=reserved+(len(raw) if found is None else 0))
    if found is None: c.execute(f'INSERT INTO {DOCS} VALUES(?,?,?)', (scope['account_id'],sha,raw))
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?,?,?)', (ref,scope['run_id'],scope['fence'],scope['account_id'],sha,reserved))
    read(c, ref, scope); return ref


def verify_commit(c, run, ref, sha):
    schema(c); value = c.execute(f'SELECT ref,content FROM {COMMITS} WHERE run_id=?', (run,)).fetchone()
    require(value is not None and tuple(value) == (ref,receipt(run,ref,sha)), 'COMMIT')


def commit(c, run, ref, sha):
    from .shadow_packed_inputs import require_capacity
    schema(c); value = c.execute(f'SELECT run_id,receipt_bytes FROM {BINDINGS} WHERE ref=?', (ref,)).fetchone()
    raw = receipt(run,ref,sha)
    require(value is not None and tuple(value) == (run,len(raw)), 'RECEIPT_RESERVATION')
    require_capacity(c); c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)', (run,ref,raw))


def _public(c, row, data, *, _archive=None, budget=None):
    archive = _archive or sys.modules[__name__]
    require(row['status'] in chain.TERMINAL, 'UNCOMMITTED')
    from .shadow_runtime import strategy
    from . import shadow_segmented_result as segments
    s=strategy(c,row['strategy_id'],hydrate=False)
    segmented=segments.enabled(s)
    public = inputs.public_result(segments.load(c,s,row,budget=budget)) if segmented else data.get('result')
    return _check_public(c,row,data,public,segmented=segmented,_archive=archive,budget=budget)


def _check_public(c,row,data,public,*,segmented,_archive,budget=None):
    """Shared checks after an authenticated full load or private public handoff."""
    archive=_archive
    require(row['status'] in chain.TERMINAL,'UNCOMMITTED')
    from .shadow_runtime import strategy
    s=strategy(c,row['strategy_id'],hydrate=False)
    # A valid optional CAS audit copy cannot replace a missing inline authority.
    # Reject structural corruption before the synthetic-result field checks.
    require(type(public) is dict, 'RESULT_TYPE')
    if not segmented:
        require('result_ref' not in data,'RESULT_MODE');inputs.encode(public)
    from .shadow_admission import require_synthetic_result
    require_synthetic_result(public)
    require(public.get('mode') == 'BACKFILL' and public.get('business_date') == row['trade_date'], 'RESULT')
    archive.verify_commit(c, row['id'], data['decision_input_ref'], digest(public))
    from . import shadow_result_archive
    shadow_result_archive.verify(c,s,row,budget=budget)
    return public


def _row(c, identifier, budget):
    require(type(identifier) is str and 0 < len(identifier) <= 128, 'RUN_ID')
    size = c.execute('SELECT length(CAST(content AS BLOB)) FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()
    require(size is not None and 0 < size[0] <= chain.MAX_RUN_BYTES, 'RUN_BOUNDS')
    budget.charge(size[0])
    return c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()


def _verified_node(c, s, row, budget, *, _archive=None):
    archive = _archive or sys.modules[__name__]
    require(row['account_id'] == s['account_id'] and row['strategy_id'] == s['id'], 'SCOPE')
    data = json.loads(row['content']); operation = inputs.operation_of(row)
    require(data.get('input_operation') == operation, 'OPERATION')
    payload, env = archive.read(c, data.get('decision_input_ref'), inputs.scope(s,row,row['fence'],operation), budget=budget)
    archive.validate_attempt(s,row,data,payload,env)
    require(env['engine_code_identity'] == s['content']['code_identity'] and env['reserved_input_sha256'] == data.get('input_sha256')
            and env['execution_owner'] == data.get('execution_owner') and env['execution_owner'].get('writer_sessions')
            and env['trade_date'] == row['trade_date'], 'BINDING')
    public = None
    if row['status'] in chain.TERMINAL:
        from . import shadow_prestate_compute as prestate
        if prestate.selected(s['content']['config']):prestate.verify_publication(s,row,payload,env)
        public = archive._public(c,row,data,budget=budget)
    else: require(not c.execute(f'SELECT 1 FROM {archive.COMMITS} WHERE run_id=?',(row['id'],)).fetchone(), 'UNFINISHED_COMMIT')
    return payload, env, data, public


def _node(c, s, row, budget, *, _archive=None):
    # Existing archive callers retain their private return shape and traversal.
    return _verified_node(c,s,row,budget,_archive=_archive)[:3]


def _history_identity(row):
    """Exact current row identity, never an authorization or reusable proof."""
    return tuple(row[k] for k in ('account_id','strategy_id','id','fence','trade_date','status')) + (digest(row['content']),)


def for_run(c, s, row, *, admission_var=None, _archive=None, _budget=None, _reuse_public=False, _collect_verified=False):
    archive = _archive or sys.modules[__name__]
    # The compressed wrapper owns a fresh private budget and clears it on exit.
    # No request or persisted field can supply this internal argument.
    archive.require_mode(s); archive.schema(c); budget = chain.Budget() if _budget is None else _budget
    if _reuse_public:
        require(c.in_transaction and archive.CONTRACT == 'FROZEN_PRESTATE_REF_V1', 'PUBLIC_REUSE_SCOPE')
    if _collect_verified: require(_reuse_public, 'HISTORY_SCOPE')
    def visit(node):
        if _reuse_public:
            # One synchronous call in this transaction. Pass the public value
            # that was just fully verified, not a cached DB/authority fact.
            return _verified_node(c,s,node,budget,_archive=archive)
        return (*archive._node(c,s,node,budget), None)
    days = chain._dates(s); seen = set(); sources = {}; verified = []
    current = _row(c,row['id'],budget); require(current['fence'] == row['fence'], 'HEAD_CHANGED')
    value, env, data, _ = visit(current); head = value, env
    while True:
        require(current['id'] not in seen and current['trade_date'] in days, 'CYCLE_OR_DATE'); seen.add(current['id'])
        if _collect_verified: verified.append(_history_identity(current))
        refs = env.get('observation_references'); require(type(refs) is list and len(refs) <= 256, 'SOURCE_BOUNDS')
        for observation in refs + ([{'snapshot_id':env['snapshot_id'],'snapshot_sha256':env['snapshot_sha256']}] if env.get('snapshot_id') else []):
            key, sha = observation['snapshot_id'], observation['snapshot_sha256']
            require(key not in sources or sources[key] == sha, 'SOURCE_CONFLICT'); sources[key] = sha
        require(len(sources) <= 256, 'SOURCE_BOUNDS')
        parent = env['parent_chain']['parent']; index = days.index(current['trade_date'])
        if parent is None:
            require(index == 0 and value['previous'] is None, 'GENESIS'); break
        require(index > 0 and type(parent['fence']) is int and parent['fence'] > 0
                and parent['trade_date'] == days[index-1] and parent['run_id'] not in seen, 'PARENT_DATE_OR_CYCLE')
        previous_row = _row(c,parent['run_id'],budget); prior_value, prior_env, prior_data, public = visit(previous_row)
        if not _reuse_public: public = archive._public(c,previous_row,prior_data,budget=budget)
        require(public is not None, 'UNCOMMITTED')
        require(parent == chain._identity(previous_row,prior_data,public), 'PARENT_IDENTITY')
        chain._previous(value,prior_value,public)  # complete state/frozen/public binding, no legacy encode
        current, value, env, data = previous_row, prior_value, prior_env, prior_data
    if admission_var is not None:
        from .shadow_admission import admit_snapshots
        manifests = admit_snapshots(admission_var,list(sources)+[s['content']['training_dataset_id']])
        for manifest in manifests:
            if manifest['id'] in sources: require(manifest['content_sha256'] == sources[manifest['id']], 'SOURCE_CHANGED')
    budget.charge()
    # Returned only after the ENTIRE traversal succeeds, including every edge,
    # source union and original budget. Caller supplies no verified identities.
    return (head,tuple(verified)) if _collect_verified else head


def freeze(c, s, row, fence, data, payload, operation, *, _archive=None):
    archive = _archive or sys.modules[__name__]
    archive.require_mode(s); archive.schema(c)
    require(not data.get('retry_authorization'), 'RETRY_UNSUPPORTED')
    live = chain._row(c,row['id'])
    require(live['account_id'] == s['account_id'] and live['strategy_id'] == s['id'] and fence == live['fence']+1
            and live['status'] not in ('RUNNING','RETRY_AUTHORIZED',*chain.TERMINAL), 'FENCE')
    if live['fence'] > 0:
        inputs.verify_existing(c,s,live); require(inputs.operation_of(live) == operation, 'OPERATION_CHANGE')
    require(data.get('input_operation') == operation and inputs.reserved_hash(payload,operation) == data['input_sha256'], 'RESERVATION')
    require(set(payload) == compact_keys(operation)|set(ALIASES), 'INPUT_FIELDS')
    previous = payload['previous']; expected = {k:previous[k] if previous else [] for k in ALIASES}
    require(all(inputs.encode(payload[k]) == inputs.encode(expected[k]) for k in ALIASES), 'HISTORY_ALIAS')
    days = chain._dates(s); require(row['trade_date'] in days and row['trade_date'] == payload['session_date'], 'DATE')
    index = days.index(row['trade_date'])
    latest = c.execute("SELECT id,trade_date FROM shadow_daily_runs WHERE account_id=? AND strategy_id=? AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date DESC LIMIT 1", (s['account_id'],s['id'])).fetchone()
    if index == 0:
        require(latest is None and previous is None, 'GENESIS'); parent = None
    else:
        require(latest is not None and latest['trade_date'] == days[index-1], 'LATEST_PARENT')
        prior_row = chain._row(c,latest['id']); prior_value, _ = archive.for_run(c,s,prior_row)
        prior_data = json.loads(prior_row['content']); public = archive._public(c,prior_row,prior_data)
        chain._previous(payload,prior_value,public); parent = chain._identity(prior_row,prior_data,public)
    provenance = {'reserved_input_sha256':data['input_sha256'], 'snapshot_id':data.get('snapshot_id'),
        'snapshot_sha256':data.get('snapshot_sha256'), 'engine_code_identity':s['content']['code_identity'],
        'execution_owner':data['execution_owner'], 'trade_date':payload['session_date'],
        'observation_references':[json.loads(r[0]) for r in c.execute('SELECT content FROM shadow_observations WHERE strategy_id=? ORDER BY id',(s['id'],))],
        'scope_notice':'NORMALIZED_SYNTHETIC_INPUT_NOT_PROVIDER_ORIGINAL_OR_AUTHORIZATION', 'real_forward_days':0, 'live_enabled':False}
    require(provenance['execution_owner'].get('writer_sessions'), 'MANAGED_OWNER')
    doc = {'contract':CONTRACT,'mapping':MAPPING,'scope':inputs.scope(s,row,fence,operation),'parent':parent,
           'provenance':provenance,'input':{k:v for k,v in payload.items() if k not in ALIASES}}
    return archive.store(c,doc)
