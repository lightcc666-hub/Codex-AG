"""Opt-in complete unique documents, owned by the existing API transaction.

Only managed Linux IN_PROCESS synthetic BACKFILL. V1/V2 bytes never migrate.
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
    require(selected(cfg) and sys.platform == 'linux' and cfg.get('compute_mode', 'IN_PROCESS') == 'IN_PROCESS'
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
    if consuming_run is not None:
        row = c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?', (consuming_run,)).fetchone()
        require(row is not None, 'SCOPE'); covered.add(tuple(row))
    pending = proposed_sessions
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s = strategy(c, row['id'])
        if not selected(s['content']['config']) or row['account_id'] == replacing_account: continue
        require_mode(s); require(present, 'SCHEMA'); days = chain._dates(s); plans += 1
        pending += sum((s['id'], day) not in covered for day in days)
    require(actual <= reserved, 'RECEIPT_ACCOUNTING')
    return {'contract':CONTRACT, 'archive_schema':'PRESENT' if present else 'ABSENT', 'used_bindings':count,
            'charged_content_bytes':content+reserved, 'stored_content_bytes':content+actual,
            'document_bytes':content, 'reserved_receipt_bytes':reserved, 'stored_receipt_bytes':actual,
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


def read(c, ref, expected, *, budget=None):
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


def _public(c, row, data):
    require(row['status'] in chain.TERMINAL, 'UNCOMMITTED')
    public = data.get('result'); inputs.encode(public)
    from .shadow_admission import require_synthetic_result
    require_synthetic_result(public)
    require(public.get('mode') == 'BACKFILL' and public.get('business_date') == row['trade_date'], 'RESULT')
    verify_commit(c, row['id'], data['decision_input_ref'], digest(public)); return public


def _row(c, identifier, budget):
    require(type(identifier) is str and 0 < len(identifier) <= 128, 'RUN_ID')
    size = c.execute('SELECT length(CAST(content AS BLOB)) FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()
    require(size is not None and 0 < size[0] <= chain.MAX_RUN_BYTES, 'RUN_BOUNDS')
    budget.charge(size[0])
    return c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(identifier,)).fetchone()


def _node(c, s, row, budget):
    require(row['account_id'] == s['account_id'] and row['strategy_id'] == s['id'], 'SCOPE')
    data = json.loads(row['content']); operation = inputs.operation_of(row)
    require(not data.get('retry_authorization') and data.get('input_operation') == operation, 'RETRY_UNSUPPORTED')
    payload, env = read(c, data.get('decision_input_ref'), inputs.scope(s,row,row['fence'],operation), budget=budget)
    require(env['engine_code_identity'] == s['content']['code_identity'] and env['reserved_input_sha256'] == data.get('input_sha256')
            and env['execution_owner'] == data.get('execution_owner') and env['execution_owner'].get('writer_sessions')
            and env['trade_date'] == row['trade_date'], 'BINDING')
    if row['status'] in chain.TERMINAL: _public(c,row,data)
    else: require(not c.execute(f'SELECT 1 FROM {COMMITS} WHERE run_id=?',(row['id'],)).fetchone(), 'UNFINISHED_COMMIT')
    return payload, env, data


def for_run(c, s, row, *, admission_var=None):
    require_mode(s); schema(c); budget = chain.Budget(); days = chain._dates(s); seen = set(); sources = {}
    current = _row(c,row['id'],budget); require(current['fence'] == row['fence'], 'HEAD_CHANGED')
    value, env, data = _node(c,s,current,budget); head = value, env
    while True:
        require(current['id'] not in seen and current['trade_date'] in days, 'CYCLE_OR_DATE'); seen.add(current['id'])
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
        previous_row = _row(c,parent['run_id'],budget); prior_value, prior_env, prior_data = _node(c,s,previous_row,budget)
        public = _public(c,previous_row,prior_data)
        require(parent == chain._identity(previous_row,prior_data,public), 'PARENT_IDENTITY')
        chain._previous(value,prior_value,public)  # complete state/frozen/public binding, no legacy encode
        current, value, env, data = previous_row, prior_value, prior_env, prior_data
    if admission_var is not None:
        from .shadow_admission import admit_snapshots
        manifests = admit_snapshots(admission_var,list(sources)+[s['content']['training_dataset_id']])
        for manifest in manifests:
            if manifest['id'] in sources: require(manifest['content_sha256'] == sources[manifest['id']], 'SOURCE_CHANGED')
    budget.charge(); return head


def freeze(c, s, row, fence, data, payload, operation):
    require_mode(s); schema(c)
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
        prior_row = chain._row(c,latest['id']); prior_value, _ = for_run(c,s,prior_row)
        prior_data = json.loads(prior_row['content']); public = _public(c,prior_row,prior_data)
        chain._previous(payload,prior_value,public); parent = chain._identity(prior_row,prior_data,public)
    provenance = {'reserved_input_sha256':data['input_sha256'], 'snapshot_id':data.get('snapshot_id'),
        'snapshot_sha256':data.get('snapshot_sha256'), 'engine_code_identity':s['content']['code_identity'],
        'execution_owner':data['execution_owner'], 'trade_date':payload['session_date'],
        'observation_references':[json.loads(r[0]) for r in c.execute('SELECT content FROM shadow_observations WHERE strategy_id=? ORDER BY id',(s['id'],))],
        'scope_notice':'NORMALIZED_SYNTHETIC_INPUT_NOT_PROVIDER_ORIGINAL_OR_AUTHORIZATION', 'real_forward_days':0, 'live_enabled':False}
    require(provenance['execution_owner'].get('writer_sessions'), 'MANAGED_OWNER')
    doc = {'contract':CONTRACT,'mapping':MAPPING,'scope':inputs.scope(s,row,fence,operation),'parent':parent,
           'provenance':provenance,'input':{k:v for k,v in payload.items() if k not in ALIASES}}
    return store(c,doc)
