"""Opt-in synthetic engine input evidence; no source grant or rollback anchor.

The API's existing writer/transaction owns these append-only records. They bind
ordinary application operations, not an adversarial local database writer.
New in-process or managed Linux session strategies only. A stored input alone
never authorizes takeover; the existing live supervisor must prove a clean failure.
"""
import json

from fastapi import HTTPException
from .core import database, digest

CONTRACT = 'FROZEN_V1'
MAX_BYTES = 2 * 1024 * 1024
MAX_STORED_BYTES = 16 * 1024 * 1024
MAX_BINDINGS = 64
MAX_DEPTH = 48
MAX_NODES = 100_000
BLOBS = 'shadow_input_blobs_v1'
BINDINGS = 'shadow_input_bindings_v1'
COMMITS = 'shadow_input_commits_v1'
DDL = {
    BLOBS: f'CREATE TABLE {BLOBS}(sha TEXT PRIMARY KEY, content BLOB NOT NULL CHECK(length(content)<={MAX_BYTES}))',
    BINDINGS: f'CREATE TABLE {BINDINGS}(ref TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES shadow_daily_runs(id), fence INTEGER NOT NULL CHECK(fence>0), envelope BLOB NOT NULL CHECK(length(envelope)<={MAX_BYTES}), blob_sha TEXT NOT NULL REFERENCES {BLOBS}(sha), UNIQUE(run_id,fence))',
    COMMITS: f'CREATE TABLE {COMMITS}(run_id TEXT PRIMARY KEY REFERENCES shadow_daily_runs(id), ref TEXT NOT NULL UNIQUE REFERENCES {BINDINGS}(ref), result_sha TEXT NOT NULL)',
}
for _table in (BLOBS, BINDINGS, COMMITS):
    for _op in ('UPDATE', 'DELETE'):
        _name = _table + '_no_' + _op.lower()
        DDL[_name] = f"CREATE TRIGGER {_name} BEFORE {_op} ON {_table} BEGIN SELECT RAISE(ABORT,'frozen input immutable'); END"


def reject(code, *, details=None):
    value = {'code': 'SHADOW_INPUT_' + code,
        'message': '合成冻结输入证据缺失、冲突或超过限额；保持阻断。仅合成输入；冻结记录本身不授权接管未决任务或真实交易'}
    if details is not None:
        value['details'] = details
    raise HTTPException(409, value)


def _encoding_budget(kind, observed, limit):
    # Fixed public fields and numeric counters only; never echo keys or values.
    # Nodes/depth stop at the first violation, not a second diagnostic traversal.
    field, code, message = {
        'bytes': ('canonical_bytes', 'FROZEN_INPUT_BYTES_LIMIT',
                  f'规范编码为 {observed} 字节，上限为 {limit} 字节；请缩小合成输入规模'),
        'nodes': ('visited_nodes', 'FROZEN_INPUT_NODES_LIMIT',
                  f'已访问 {observed} 个节点，上限为 {limit} 个；已提前停止，并非输入总节点数'),
        'depth': ('observed_depth', 'FROZEN_INPUT_DEPTH_LIMIT',
                  f'检查到嵌套深度 {observed}，上限为 {limit}；已提前停止，并非完整输入的最大深度'),
    }[kind]
    reject('BUDGET', details=[{'field': 'frozen_input.' + field, 'code': code, 'message': message}])


def unique_archive(config):
    """Fixed dispatch by strategy contract; never trust a reference prefix."""
    from . import shadow_unique_inputs as unique, shadow_unique_packed as compressed, shadow_prestate_inputs as referenced
    return {unique.CONTRACT:unique, compressed.CONTRACT:compressed, referenced.CONTRACT:referenced}.get(config.get('input_capture'))


def enabled(s):
    from . import shadow_packed_inputs as packed
    config = s['content']['config']
    contract = config.get('input_capture', 'NONE')
    archive = unique_archive(config)
    if archive is not None:
        archive.require_mode(s)
        return True
    if contract == packed.CONTRACT:
        packed.require_mode(s)
        return True
    if contract not in ('NONE', CONTRACT):
        reject('CONTRACT')
    if contract == CONTRACT and config.get('compute_mode', 'IN_PROCESS') not in ('IN_PROCESS', 'SESSION_SYNTHETIC'):
        reject('MODE_UNSUPPORTED')
    return contract == CONTRACT


def require_session_owner(var, s):
    from .shadow_compute_wire import selected
    if enabled(s) and (unique_archive(s['content']['config']) is not None or s['content']['config'].get('compute_mode') == 'SESSION_SYNTHETIC' or selected(s['content']['config'])):
        from .shadow_runtime import execution_owner
        from .runtime_admission import require_workbench_platform
        require_workbench_platform()
        if s['content']['account_mode'] != 'BACKFILL' or not execution_owner(var)['writer_sessions']:
            reject('MANAGED_BACKFILL_REQUIRED')


def schema(c, *, create=False):
    """Additive lazy migration in strategy creation, never repair a partial schema."""
    if not c.in_transaction:
        reject('TRANSACTION_REQUIRED')
    rows = {r['name']: r['sql'] for r in c.execute(
        'SELECT name,sql FROM sqlite_master WHERE name IN (' + ','.join('?' for _ in DDL) + ')', tuple(DDL))}
    if not rows and create:
        for statement in DDL.values():
            c.execute(statement)
        rows = {r['name']: r['sql'] for r in c.execute(
            'SELECT name,sql FROM sqlite_master WHERE name IN (' + ','.join('?' for _ in DDL) + ')', tuple(DDL))}
    if rows != DDL:
        reject('SCHEMA')


def capacity(c, *, replacing_account=None, proposed_sessions=0, consuming_run=None):
    """Read logical quota and pending first attempts in the caller's transaction.

    No migration, byte forecast or archive-integrity certification. A consumed
    (strategy, date) remains charged even when failed or no longer active.
    """
    from .shadow_runtime import strategy
    present=c.execute('SELECT 1 FROM sqlite_master WHERE name IN ('+
                      ','.join('?' for _ in DDL)+') LIMIT 1',tuple(DDL)).fetchone()
    count=blob_bytes=envelope_bytes=committed=0
    covered=set()
    if present:
        schema(c)
        count,envelope_bytes=c.execute(f'SELECT count(*),coalesce(sum(length(envelope)),0) FROM {BINDINGS}').fetchone()
        blob_bytes=c.execute(f'SELECT coalesce(sum(length(content)),0) FROM {BLOBS}').fetchone()[0]
        committed=c.execute(f'SELECT count(*) FROM {COMMITS}').fetchone()[0]
        covered={(r[0],r[1]) for r in c.execute(f'SELECT DISTINCT r.strategy_id,r.trade_date FROM {BINDINGS} b JOIN shadow_daily_runs r ON r.id=b.run_id')}
    if consuming_run is not None:
        run=c.execute('SELECT strategy_id,trade_date FROM shadow_daily_runs WHERE id=?',(consuming_run,)).fetchone()
        if run is None:reject('SCOPE')
        covered.add((run[0],run[1]))
    planned=proposed_sessions;plans=0
    for row in c.execute('SELECT id,account_id FROM shadow_strategies WHERE active=1'):
        s=strategy(c,row['id'])
        if not enabled(s) or s['content']['config'].get('input_capture')!=CONTRACT or row['account_id']==replacing_account:continue
        if not present:reject('SCHEMA')
        plans+=1
        days=s['content']['scheduled_sessions']
        if not isinstance(days,list) or len(days)!=len(set(days)):reject('PLAN')
        planned+=sum((s['id'],day) not in covered for day in days)
    used=blob_bytes+envelope_bytes
    return {'schema_version':'shadow-input-capacity-v1','archive_schema':'PRESENT' if present else 'ABSENT',
        'scope':'WHOLE_RUNTIME_DATABASE','max_bindings':MAX_BINDINGS,'used_bindings':count,
        'remaining_bindings':max(0,MAX_BINDINGS-count),'active_frozen_plans':plans,
        'pending_first_attempts':planned,'unallocated_bindings':max(0,MAX_BINDINGS-count-planned),
        'plan_binding_shortfall':max(0,count+planned-MAX_BINDINGS),
        'max_content_bytes':MAX_STORED_BYTES,'used_content_bytes':used,
        'blob_content_bytes':blob_bytes,'binding_content_bytes':envelope_bytes,
        'remaining_content_bytes':max(0,MAX_STORED_BYTES-used),'max_single_content_bytes':MAX_BYTES,
        'committed_runs':committed,'future_content_bytes':None,'sixty_sessions_verified':False,
        'real_forward_days':0,'live_enabled':False,
        'notice':'全库共享；失败和重试也计次数，待首次会话按冻结交易日历计数。字节仅含去重输入和绑定正文，不含数据库页、索引或WAL。未来输入字节未知，次数可容纳不保证60日可完成；查询不是额度授权，最终写事务仍会核验。'}


def require_plan_capacity(c,account_id,sessions,*,contract=CONTRACT):
    from . import shadow_packed_inputs as packed
    from . import shadow_unique_inputs as unique
    if contract == packed.CONTRACT or unique_archive({'input_capture':contract}) is not None:
        value=packed.require_capacity(c,replacing_account=account_id,proposed_contract=contract,proposed_sessions=len(sessions))
        if not value['remaining_content_bytes']:reject('BUDGET')
        return
    if contract!=CONTRACT:reject('CONTRACT')
    value=capacity(c,replacing_account=account_id,proposed_sessions=len(sessions))
    if value['plan_binding_shortfall']:
        raise HTTPException(409,{'code':'SHADOW_INPUT_PLAN_BINDINGS_BUDGET',
            'message':f"冻结输入计划超出全库 {MAX_BINDINGS} 次绑定限制：已用 {value['used_bindings']} 次，含本计划待首次会话 {value['pending_first_attempts']} 次，超出 {value['plan_binding_shortfall']} 次。请缩短合成计划并核对其它计划；重试另占次数，不会自动清理。"})
    if not value['remaining_content_bytes']:reject('BUDGET')
    combined=packed.require_capacity(c,replacing_account=account_id,proposed_contract=contract,proposed_sessions=len(sessions))
    if not combined['remaining_content_bytes']:reject('BUDGET')


def encode(value):
    # Limits are logical encoding budgets, not hard allocation/disk quotas.
    count = 0
    def bounded(x, depth=0):
        nonlocal count
        count += 1
        if count > MAX_NODES:
            _encoding_budget('nodes', count, MAX_NODES)
        if depth > MAX_DEPTH:
            _encoding_budget('depth', depth, MAX_DEPTH)
        if isinstance(x, dict):
            if any(type(k) is not str for k in x):
                reject('JSON_TYPE')
            for v in x.values():
                bounded(v, depth + 1)
        elif isinstance(x, list):
            for v in x:
                bounded(v, depth + 1)
        elif x is not None and type(x) not in (str, int, float, bool):
            reject('JSON_TYPE')
    bounded(value)
    try:
        content = json.dumps(value, ensure_ascii=False, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode()
    except (TypeError, ValueError, RecursionError):
        reject('JSON_TYPE')
    if len(content) > MAX_BYTES:
        _encoding_budget('bytes', len(content), MAX_BYTES)
    return content


def decode(content):
    if not isinstance(content, bytes) or len(content) > MAX_BYTES:
        reject('BYTES')
    try:
        value = json.loads(content)
    except (ValueError, RecursionError):
        reject('BYTES')
    if encode(value) != content:
        reject('BYTES')
    return value


def operation_of(row):
    data = json.loads(row['content'])
    # V1's original advance records predate this explicit field. They remain
    # readable; a gap record cannot silently inherit that legacy default.
    operation = data.get('input_operation', 'advance')
    if operation not in ('advance', 'gap'):
        reject('OPERATION_UNSUPPORTED')
    is_gap = data.get('operation_kind') == 'MISSING_SESSION_RECONCILIATION'
    if (is_gap != (operation == 'gap') or operation == 'gap' and row['status'] == 'COMPLETED'
            or operation == 'advance' and row['status'] == 'RECONCILED_MISSING'):
        reject('OPERATION_BINDING')
    return operation


def scope(s, row, fence, operation='advance'):
    return {'account_id': s['account_id'], 'strategy_id': s['id'],
            'run_id': row['id'], 'fence': fence, 'operation': operation}


def reserved_hash(payload, operation='advance'):
    if operation == 'gap':
        if set(payload) != {'frozen', 'accepted_rows', 'accepted_batches', 'session_date', 'recovered_at', 'previous'}:
            reject('RESERVATION')
        return digest({'operation': 'gap', 'payload': payload})
    if operation != 'advance':
        reject('OPERATION_UNSUPPORTED')
    return digest({'frozen': payload['frozen'], 'rows': payload['accepted_rows'],
        'batches': payload['accepted_batches'], 'new_rows': payload['new_rows'],
        'day': payload['session_date'], 'decision': payload['server_decision_at']})


def validate_scope(expected):
    if (set(expected) != {'account_id', 'strategy_id', 'run_id', 'fence', 'operation'}
            or type(expected['fence']) is not int or expected['fence'] < 1
            or any(type(expected[k]) is not str or not expected[k]
                   for k in ('account_id', 'strategy_id', 'run_id', 'operation'))):
        reject('SCOPE')
    if expected['operation'] not in ('advance', 'gap'):
        reject('OPERATION_UNSUPPORTED')


def read(c, ref, expected, *, contract=CONTRACT):
    """Select ONLY by the verified strategy contract, never by a supplied ref."""
    from . import shadow_packed_inputs as packed
    from . import shadow_unique_inputs as unique
    archive=unique_archive({'input_capture':contract})
    if archive is not None:return archive.read(c,ref,expected)
    if contract==packed.CONTRACT:return packed.read(c,ref,expected)
    if contract!=CONTRACT:reject('CONTRACT')
    schema(c);validate_scope(expected)
    if type(ref) is not str or not ref.startswith('sdi_'):reject('REFERENCE_VERSION')
    row = c.execute(f'SELECT * FROM {BINDINGS} WHERE ref=?', (ref,)).fetchone()
    if row is None:
        reject('MISSING')
    envelope = decode(row['envelope'])
    if (not isinstance(envelope, dict) or 'sdi_' + digest(encode(envelope)) != ref
            or envelope.get('contract') != CONTRACT):
        reject('BINDING')
    if any(envelope.get(k) != v for k, v in expected.items()):
        reject('SCOPE')
    if (envelope['run_id'], envelope['fence'], envelope.get('payload_sha256')) != (row['run_id'], row['fence'], row['blob_sha']):
        reject('BINDING')
    blob = c.execute(f'SELECT content FROM {BLOBS} WHERE sha=?', (row['blob_sha'],)).fetchone()
    if blob is None or not isinstance(blob[0], bytes) or digest(blob[0]) != row['blob_sha']:
        reject('BYTES')
    payload = decode(blob[0])
    try:
        if reserved_hash(payload, expected['operation']) != envelope['reserved_input_sha256']:
            reject('BINDING')
    except (KeyError, TypeError):
        reject('BINDING')
    return payload, envelope


def freeze(c, s, row, fence, data, payload, *, operation='advance'):
    from . import shadow_packed_inputs as packed
    if not enabled(s) or data.get('retry_authorization'):
        reject('MODE_UNSUPPORTED')
    contract=s['content']['config']['input_capture']
    from . import shadow_unique_inputs as unique
    archive=unique_archive(s['content']['config'])
    if archive is not None:return archive.freeze(c,s,row,fence,data,payload,operation)
    (packed.schema if contract==packed.CONTRACT else schema)(c)
    mode = payload['previous']['mode'] if operation == 'gap' else payload['mode']
    if mode not in ('BACKFILL', 'SYNTHETIC_SHADOW') or s['content']['synthetic'] is not True:
        reject('SYNTHETIC_ONLY')
    live = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (row['id'],)).fetchone()
    if (live is None or live['account_id'] != s['account_id'] or live['strategy_id'] != s['id']
            or fence != live['fence'] + 1 or live['status'] in ('RUNNING', 'RETRY_AUTHORIZED', 'COMPLETED', 'RECONCILED_MISSING')):
        reject('FENCE')
    if live['fence'] > 0:
        verify_existing(c, s, live)
        if operation_of(live) != operation:
            reject('OPERATION_CHANGE')
    if data.get('input_operation', 'advance') != operation:
        reject('OPERATION_BINDING')
    if reserved_hash(payload, operation) != data['input_sha256']:
        reject('RESERVATION')
    content = encode(payload)
    sha = digest(content)
    envelope = {**scope(s, row, fence, operation), 'contract': contract, 'payload_sha256': sha,
        'reserved_input_sha256': data['input_sha256'], 'snapshot_id': data.get('snapshot_id'),
        'snapshot_sha256': data.get('snapshot_sha256'), 'engine_code_identity': s['content']['code_identity'],
        'execution_owner': data['execution_owner'], 'trade_date': payload['session_date'],
        'observation_references': [json.loads(r[0]) for r in c.execute(
            'SELECT content FROM shadow_observations WHERE strategy_id=? ORDER BY id', (s['id'],))],
        'scope_notice': 'NORMALIZED_ENGINE_INPUT_NOT_PROVIDER_ORIGINAL_OR_AUTHORIZATION',
        'real_forward_days': 0, 'live_enabled': False}
    from . import shadow_parent_chain
    if shadow_parent_chain.enabled(s):
        envelope['parent_chain']=shadow_parent_chain.parent(c,s,row,payload)
    if contract==packed.CONTRACT:return packed.store(c,envelope,content)
    ref = _store(c, envelope, content)
    from . import shadow_packed_audit
    if shadow_packed_audit.enabled(s):
        shadow_packed_audit.store(c,ref,envelope,content)
    return ref


def _store(c, envelope, content):
    sha = digest(content)
    encoded = encode(envelope)
    ref = 'sdi_' + digest(encoded)
    old_binding = c.execute(f'SELECT ref FROM {BINDINGS} WHERE run_id=? AND fence=?', (envelope['run_id'], envelope['fence'])).fetchone()
    if old_binding:
        if old_binding[0] != ref:
            reject('REBIND')
        read(c, ref, {k: envelope[k] for k in ('account_id', 'strategy_id', 'run_id', 'fence', 'operation')})
        return ref
    old = c.execute(f'SELECT content FROM {BLOBS} WHERE sha=?', (sha,)).fetchone()
    if old is not None and old[0] != content:
        reject('BYTES')
    quota=capacity(c,consuming_run=envelope['run_id'])
    if quota['used_bindings']>=MAX_BINDINGS or quota['used_content_bytes']+len(encoded)+(len(content) if old is None else 0)>MAX_STORED_BYTES:
        reject('BUDGET')
    if quota['used_bindings']+1+quota['pending_first_attempts']>MAX_BINDINGS:
        raise HTTPException(409,{'code':'SHADOW_INPUT_PLAN_BINDINGS_BUDGET',
            'message':'本次新增尝试会占用其它待首次合成会话的次数额度；已用档案保留，未开始本次计算。请查询冻结输入容量，不要盲目重试或删除记录。'})
    from . import shadow_packed_inputs as packed
    packed.require_capacity(c,consuming_run=envelope['run_id'],adding_bindings=1,
                            adding_bytes=len(encoded)+(len(content) if old is None else 0))
    if old is None:
        c.execute(f'INSERT INTO {BLOBS} VALUES(?,?)', (sha, content))
    c.execute(f'INSERT INTO {BINDINGS} VALUES(?,?,?,?,?)', (ref, envelope['run_id'], envelope['fence'], encoded, sha))
    return ref


def authorize_retry(c, s, row, authorization, binding):
    """Called inside the existing live-supervisor authorization/CAS transaction.

    Create a new attempt binding to the same bytes, never a new interpretation.
    Authorization does not include the new ref, avoiding a circular digest.
    """
    if not enabled(s) or s['content']['config'].get('compute_mode') != 'SESSION_SYNTHETIC':
        reject('MODE_UNSUPPORTED')
    from . import shadow_unique_inputs as unique
    if unique.selected(s['content']['config']):return unique.authorize_retry(c,s,row,authorization,binding)
    data = json.loads(row['content'])
    payload, old = for_run(c, s, row)
    ref = data['decision_input_ref']
    if (row['status'] != 'RUNNING' or operation_of(row) != 'advance'
            or payload['mode'] != 'BACKFILL' or data.get('retry_authorization')
            or binding.get('decision_input_ref') != ref or binding.get('input_operation') != 'advance'
            or binding.get('payload_sha256') != digest(payload)
            or authorization.get('from_fence') != row['fence']
            or authorization.get('to_fence') != row['fence'] + 1
            or authorization.get('input_sha256') != digest(payload)
            or authorization.get('actor') != 'owner' or authorization.get('used') is not True):
        reject('RETRY_BINDING')
    envelope = {**old, 'fence': row['fence'] + 1, 'source_ref': ref,
                'retry_authorization_sha256': digest(authorization)}
    from . import shadow_packed_inputs as packed
    if s['content']['config']['input_capture']==packed.CONTRACT:
        return packed.store(c,envelope,encode(payload))
    return _store(c, envelope, encode(payload))


def for_run(c, s, row, *, admission_var=None):
    if not enabled(s):reject('CONTRACT')
    from . import shadow_unique_inputs as unique
    archive=unique_archive(s['content']['config'])
    if archive is not None:return archive.for_run(c,s,row,admission_var=admission_var)
    data = json.loads(row['content'])
    if row['account_id'] != s['account_id'] or row['strategy_id'] != s['id']:
        reject('SCOPE')
    contract=s['content']['config']['input_capture']
    payload, envelope = read(c, data.get('decision_input_ref'), scope(s, row, row['fence'], operation_of(row)),contract=contract)
    if (envelope['engine_code_identity'] != s['content']['code_identity']
            or envelope['reserved_input_sha256'] != data.get('input_sha256')
            or envelope['execution_owner'] != data.get('execution_owner')
            or envelope['trade_date'] != row['trade_date']):
        reject('BINDING')
    from .shadow_compute_wire import selected
    if s['content']['config'].get('compute_mode') == 'SESSION_SYNTHETIC' or selected(s['content']['config']):
        mode = payload['previous']['mode'] if operation_of(row) == 'gap' else payload['mode']
        if mode != 'BACKFILL' or not envelope['execution_owner'].get('writer_sessions'):
            reject('MANAGED_BACKFILL_REQUIRED')
    authorization = data.get('retry_authorization')
    from . import shadow_packed_inputs as packed
    if authorization and contract not in (CONTRACT,packed.CONTRACT):reject('MODE_UNSUPPORTED')
    if authorization:
        history = data.get('retry_history')
        if (operation_of(row) != 'advance' or not isinstance(history, list) or len(history) != 1
                or authorization.get('to_fence') != row['fence']
                or authorization.get('from_fence') != row['fence'] - 1
                or history[0].get('fence') != row['fence'] - 1
                or authorization.get('actor') != 'owner' or authorization.get('used') is not True
                or authorization.get('input_sha256') != digest(payload)
                or envelope.get('retry_authorization_sha256') != digest(authorization)):
            reject('RETRY_BINDING')
        previous = history[0]['content']
        original = {**dict(row), 'fence': row['fence'] - 1, 'status': 'RUNNING',
                    'content': json.dumps(previous)}
        if previous.get('retry_authorization') or envelope.get('source_ref') != previous.get('decision_input_ref'):
            reject('RETRY_BINDING')
        source, parent = for_run(c, s, original)
        if (encode(source) != encode(payload) or parent.get('source_ref')
                or parent['execution_owner'] != envelope['execution_owner']):
            reject('RETRY_BINDING')
    elif envelope.get('source_ref') or envelope.get('retry_authorization_sha256'):
        reject('RETRY_BINDING')
    from . import shadow_packed_audit
    if shadow_packed_audit.enabled(s):
        shadow_packed_audit.read(c,data['decision_input_ref'],envelope,encode(payload))
    from . import shadow_parent_chain
    if shadow_parent_chain.enabled(s):
        payload=shadow_parent_chain.verify(c,s,row,payload,envelope,admission_var=admission_var)
    elif 'parent_chain' in envelope:
        reject('PARENT_CONTRACT_DOWNGRADE')
    return payload, envelope


def checkpoint(c, s, row):
    """Read/hash the actual bytes on every live capture; no cross-call cache."""
    verify_existing(c, s, row)
    payload, envelope = for_run(c, s, row)
    from . import shadow_unique_inputs as unique
    archive=unique_archive(s['content']['config'])
    if archive is not None:
        return {'contract':archive.CONTRACT,'ref':json.loads(row['content'])['decision_input_ref'],
                'document_sha256':envelope['payload_sha256'],'retry_binding_sha256':envelope.get('retry_binding_sha256'),
                'payload_sha256':digest(payload),'envelope_sha256':digest(encode(envelope))}
    return {'ref': json.loads(row['content'])['decision_input_ref'],
            'payload_sha256': digest(encode(payload)), 'envelope_sha256': digest(encode(envelope))}


def load(var, s, row, fence, data, *, operation='advance', with_envelope=False):
    from .shadow_runtime import validate_execution_owner
    require_session_owner(var, s)
    with database(var) as c:
        live = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (row['id'],)).fetchone()
        if live is None or live['fence'] != fence or live['status'] != 'RUNNING':
            reject('FENCE')
        if operation_of(live) != operation:
            reject('OPERATION_BINDING')
        validate_execution_owner(var, live, data)
        if json.loads(live['content']).get('decision_input_ref') != data.get('decision_input_ref'):
            reject('BINDING')
        value = for_run(c, s, live, **admission_context(s,var))
        return value if with_envelope else value[0]


def admission_context(s, var):
    from .shadow_parent_chain import enabled
    return {'admission_var':var} if unique_archive(s['content']['config']) is not None or enabled(s) else {}


def public_result(result):
    return {k: v for k, v in result.items() if k not in ('accepted_rows', 'accepted_batches')}


def link(c, s, live, result, *, operation='advance', admission_var=None):
    # Keep pure input codecs usable by the single-threaded process supervisor.
    # Loading the data module here (API publication only) avoids PyArrow worker
    # threads during transport validation; the reaper invariant is unchanged.
    from .data import aware
    if operation_of(live) != operation:
        reject('OPERATION_BINDING')
    from .shadow_parent_chain import enabled,check_publication
    from . import shadow_unique_inputs as unique
    archive=unique_archive(s['content']['config'])
    unique_mode=archive is not None
    bounded=unique_mode or enabled(s)
    if bounded and admission_var is None:reject('PARENT_ADMISSION_CONTEXT_REQUIRED')
    payload, envelope = for_run(c, s, live, **({'admission_var':admission_var} if bounded else {}))
    from . import shadow_prestate_compute as prestate
    if prestate.selected(s['content']['config']):prestate.verify_publication(s,live,payload,envelope)
    from . import shadow_segmented_result as segments
    segmented=segments.enabled(s)
    if segmented:segments.encode(result)
    elif unique_mode:encode(result)  # Complete output, including both histories, before any commit.
    elif bounded:check_publication(result)
    previous = payload['previous']
    old_ledger = previous['canonical_ledger'] if previous else []
    mode = previous['mode'] if operation == 'gap' else payload['mode']
    observed = payload['recovered_at'] if operation == 'gap' else payload['server_decision_at']
    # Structural consistency, not an independent proof of strategy arithmetic.
    if (result['frozen_sha256'] != digest(payload['frozen']) or result['mode'] != mode
            or result['business_date'] != payload['session_date']
            or aware(result['server_observed_at']) != aware(observed)
            or result['accepted_rows'][:len(payload['accepted_rows'])] != payload['accepted_rows']
            or result['accepted_batches'][:len(payload['accepted_batches'])] != payload['accepted_batches']
            or result['canonical_ledger'][:len(old_ledger)] != old_ledger
            or result['reconciliation']['status'] != 'EXACT'):
        reject('RESULT')
    if operation == 'gap':
        batches = result['accepted_batches']
        if (result['observation_state'] != 'MISSING_SESSION_RECONCILED_NO_DECISION'
                or result['actual_decision_at'] is not None
                or result['decision_time'] is not None
                or result['accepted_rows'] != payload['accepted_rows']
                or result['canonical_fills'] != previous['canonical_fills']
                or len(batches) != len(payload['accepted_batches']) + 1
                or batches[-1].get('date') != payload['session_date']
                or result['new_batch'] != batches[-1]
                or aware(batches[-1]['server_observed_at']) != aware(observed)
                or batches[-1].get('rows') != [] or batches[-1].get('feature_evidence') != []
                or batches[-1].get('actual_decision_at') is not None
                or batches[-1].get('observation_state') != 'MISSING_SESSION_RECONCILED_NO_DECISION'):
            reject('GAP_RESULT')
    if result['state_sha256'] != digest({k: v for k, v in result.items() if k != 'state_sha256'}):
        reject('RESULT')
    ref = json.loads(live['content'])['decision_input_ref']
    from . import shadow_packed_inputs as packed
    if unique_mode:
        archive.commit(c,live['id'],ref,digest(public_result(result)))
        if segmented:return segments.store(c,s,live,result)
        from . import shadow_result_archive
        shadow_result_archive.store(c,s,live,result)
        return
    if s['content']['config']['input_capture']==packed.CONTRACT:
        packed.link(c,live['id'],ref,digest(public_result(result)))
        return
    c.execute(f'INSERT INTO {COMMITS} VALUES(?,?,?)', (live['id'], ref, digest(public_result(result))))
    from . import shadow_packed_audit
    if shadow_packed_audit.enabled(s):
        shadow_packed_audit.link(c,live['id'],ref,digest(public_result(result)))


def verify_existing(c, s, row):
    """No archive backfill: attempts and completed idempotent reads must verify."""
    if not enabled(s) or row['fence'] == 0 and row['status'] not in ('COMPLETED', 'RECONCILED_MISSING'):
        return
    for_run(c, s, row)
    if row['status'] in ('COMPLETED', 'RECONCILED_MISSING'):
        data = json.loads(row['content'])
        from . import shadow_packed_inputs as packed,shadow_unique_inputs as unique
        archive=unique_archive(s['content']['config'])
        if archive is not None:
            from . import shadow_segmented_result as segments
            public=public_result(segments.load(c,s,row)) if segments.enabled(s) else data.get('result')
            archive.verify_commit(c,row['id'],data['decision_input_ref'],digest(public))
            return
        if s['content']['config']['input_capture']==packed.CONTRACT:
            packed.verify_commit(c,row['id'],data['decision_input_ref'],digest(data.get('result')))
            return
        committed = c.execute(f'SELECT ref,result_sha FROM {COMMITS} WHERE run_id=?', (row['id'],)).fetchone()
        if committed is None or tuple(committed) != (data['decision_input_ref'], digest(data.get('result'))):
            reject('COMMIT_MISSING')
        from . import shadow_packed_audit
        if shadow_packed_audit.enabled(s):
            shadow_packed_audit.verify_commit(c,row['id'],data['decision_input_ref'],digest(data.get('result')))


def verify_cached_run(var, cached):
    """A transport replay is only an old response, but must not hide missing evidence."""
    if not isinstance(cached, dict):return
    if not cached.get('id'):
        if cached.get('result') is not None or cached.get('result_ref') is not None:reject('MISSING')
        return  # Error/disabled responses carry no daily result authority.
    from .shadow_runtime import strategy
    with database(var) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (cached.get('id'),)).fetchone()
        if row is None:
            if cached.get('decision_input_ref') or cached.get('result_ref') or cached.get('result') is not None:reject('MISSING')
            return
        s = strategy(c, row['strategy_id'])
        if not enabled(s):
            if cached.get('decision_input_ref') or cached.get('result_ref'):reject('CONTRACT')
            return
        verify_existing(c, s, row)
        from . import shadow_segmented_result as segments
        if segments.enabled(s) and row['status'] in ('COMPLETED','RECONCILED_MISSING'):
            from .shadow_runtime import _public_run
            stored=json.loads(row['content'])
            segments.require(type(cached.get('fence')) is int,'CACHED_SCOPE')
            segments.require(encode(cached.get('result_ref')) == encode(stored.get('result_ref')),'CACHED_REFERENCE')
            segments.require(digest(cached.get('result')) == stored['result_ref']['public_sha256'],'CACHED_RESULT')
            # A valid result hash alone cannot vouch for forged outer provenance,
            # run identity or status in the derived response cache.
            segments.require(digest(cached) == digest(_public_run(c,row)),'CACHED_RECORD')
        if (cached.get('fence') != row['fence']
                or cached.get('decision_input_ref') != json.loads(row['content']).get('decision_input_ref')):
            reject('BINDING')


def verify_cached_recovery(var, cached):
    """Recover responses aggregate historical per-day receipts; never re-execute."""
    if isinstance(cached, dict) and isinstance(cached.get('items'), list):
        for item in cached['items']:
            verify_cached_run(var, item)
