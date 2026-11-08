"""Opt-in persisted parent commitments over existing complete V2 archives.

No second ledger, expanded input budget, cross-call cache or recovery authority.
The child's retained full previous state is authenticated against its parent's
immutable public-result receipt AND full-state hash before rebuilding aliases.
"""
import json
import math
import time

from .core import digest
from . import shadow_inputs as inputs, shadow_packed_inputs as packed

OPTION = 'COMMITTED_PARENT_V1'
MAX_NODES = 64
MAX_READ_BYTES = 128 * 1024 * 1024
MAX_REFERENCES = 65536
MAX_RUN_BYTES = 4 * 1024 * 1024
SECONDS = 30
TERMINAL = ('COMPLETED', 'RECONCILED_MISSING')
PARENT_KEYS = {'account_id', 'strategy_id', 'run_id', 'fence', 'trade_date',
               'operation', 'input_ref', 'result_sha256', 'state_sha256'}


def require(ok, code):
    if not ok: inputs.reject('PARENT_' + code)


def enabled(s):
    cfg = s['content']['config']; option = cfg.get('input_lineage', 'OFF')
    require(option in ('OFF', OPTION), 'CONTRACT')
    if option == 'OFF': return False
    from .shadow_compute_wire import selected
    require(selected(cfg) and s['content']['synthetic'] is True
            and s['content']['account_mode'] == 'BACKFILL', 'MODE')
    return True


def check_publication(result):
    # A committed result must remain readable by _public on the next request.
    inputs.encode(inputs.public_result(result))


def check_record(data):
    require(len(json.dumps(data).encode()) <= MAX_RUN_BYTES, 'RUN_BOUNDS')


class Budget:
    def __init__(self):
        self.nodes = self.bytes = self.references = 0
        self.started = time.monotonic()

    def charge(self, size=0, refs=0):
        self.bytes += size; self.references += refs
        # Preserve the original codes and limits. Diagnostics contain only
        # fixed field names and numeric counters, never data, IDs or paths.
        counters = (('nodes', 'NODES', self.nodes, MAX_NODES),
                    ('read_bytes', 'READ_BYTES', self.bytes, MAX_READ_BYTES),
                    ('references', 'REFERENCES', self.references, MAX_REFERENCES))
        details = [{'field': 'parent_chain.' + field,
                    'code': 'PARENT_' + code + '_LIMIT',
                    'message': f'本次父链核验累计 {value}，上限 {limit}；已在首次超限处停止'}
                   for field, code, value, limit in counters if value > limit]
        if details:
            inputs.reject('PARENT_BUDGET', details=details)
        elapsed = time.monotonic() - self.started
        if elapsed > SECONDS:
            inputs.reject('PARENT_TIME_BUDGET', details=[{
                'field': 'parent_chain.elapsed_ms', 'code': 'PARENT_TIME_LIMIT',
                'message': f'本次父链核验耗时 {math.ceil(elapsed * 1000)} 毫秒，上限 {SECONDS * 1000} 毫秒；已停止'}])


def _row(c, identifier):
    require(type(identifier) is str and 0 < len(identifier) <= 128, 'RUN_ID')
    size = c.execute('SELECT length(CAST(content AS BLOB)) FROM shadow_daily_runs WHERE id=?', (identifier,)).fetchone()
    require(size is not None and 0 < size[0] <= MAX_RUN_BYTES, 'RUN_BOUNDS')
    return c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (identifier,)).fetchone()


def _public(c, row, data):
    require(row['status'] in TERMINAL, 'UNCOMMITTED')
    result = data.get('result'); require(type(result) is dict, 'RESULT')
    raw = inputs.encode(result)
    from .shadow_admission import require_synthetic_result
    require_synthetic_result(result)
    require(result.get('mode') == 'BACKFILL' and result.get('business_date') == row['trade_date'], 'RESULT')
    packed.verify_commit(c, row['id'], data['decision_input_ref'], digest(raw))
    return result


def _node(c, s, row, budget):
    require(row['account_id'] == s['account_id'] and row['strategy_id'] == s['id'], 'SCOPE')
    raw_record = row['content'].encode()
    require(len(raw_record) <= MAX_RUN_BYTES, 'RUN_BOUNDS')
    data = json.loads(raw_record); operation = inputs.operation_of(row)
    ref = data.get('decision_input_ref')
    # Charge declared expanded bytes/references BEFORE reading or decompressing
    # archive blocks. packed.read still independently verifies every declaration.
    found = c.execute(f'SELECT length(b.envelope),r.content FROM {packed.BINDINGS} b '
        f'JOIN {packed.RECIPES} r ON r.account=b.account AND r.sha=b.recipe_sha WHERE b.ref=?', (ref,)).fetchone()
    require(found is not None, 'INPUT_MISSING')
    recipe = found[1]; codec = packed.codec
    require(type(recipe) is bytes and codec.HEADER.size <= len(recipe) <= codec.HEADER.size + codec.MAX_REFS * codec.REF.size, 'RECIPE_BOUNDS')
    magic, size, _, count = codec.HEADER.unpack_from(recipe)
    require(magic == codec.MAGIC and 0 < size <= inputs.MAX_BYTES and 0 < count <= codec.MAX_REFS
            and len(recipe) == codec.HEADER.size + count * codec.REF.size, 'RECIPE_BOUNDS')
    budget.nodes += 1; budget.charge(size + found[0] + len(recipe) + len(raw_record), count + 1)
    payload, envelope = packed.read(c, ref, inputs.scope(s, row, row['fence'], operation))
    require(envelope['engine_code_identity'] == s['content']['code_identity']
            and envelope['reserved_input_sha256'] == data.get('input_sha256')
            and envelope['execution_owner'] == data.get('execution_owner')
            and envelope['execution_owner'].get('writer_sessions')
            and envelope['trade_date'] == row['trade_date'] == payload['session_date']
            and payload['frozen']['account']['id'] == s['account_id'], 'BINDING')
    require(not data.get('retry_authorization') and not envelope.get('source_ref')
            and not envelope.get('retry_authorization_sha256'), 'RETRY_UNSUPPORTED')
    relation = envelope.get('parent_chain')
    require(type(relation) is dict and set(relation) == {'contract', 'parent'} and relation['contract'] == OPTION, 'MISSING_OR_VERSION')
    parent = relation['parent']
    require(parent is None or type(parent) is dict and set(parent) == PARENT_KEYS, 'LINK_SCHEMA')
    if row['status'] in TERMINAL: _public(c, row, data)
    else: require(c.execute(f'SELECT 1 FROM {packed.COMMITS} WHERE run_id=?', (row['id'],)).fetchone() is None, 'STATUS_CHANGED')
    return data, payload, envelope


def _identity(row, data, public):
    return {'account_id': row['account_id'], 'strategy_id': row['strategy_id'], 'run_id': row['id'],
            'fence': row['fence'], 'trade_date': row['trade_date'], 'operation': inputs.operation_of(row),
            'input_ref': data['decision_input_ref'], 'result_sha256': digest(public), 'state_sha256': public['state_sha256']}


def _previous(payload, parent_payload, public):
    previous = payload.get('previous')
    require(type(previous) is dict, 'STATE_MISSING')
    require(inputs.public_result(previous) == public
            and digest(inputs.public_result(previous)) == digest(public)
            and previous.get('state_sha256') == digest({k: v for k, v in previous.items() if k != 'state_sha256'})
            and previous.get('frozen_sha256') == digest(parent_payload['frozen']), 'STATE_BINDING')
    require(type(previous.get('accepted_rows')) is list and type(previous.get('accepted_batches')) is list, 'STATE_LISTS')
    # Use only the state now authenticated by the committed parent, retaining
    # all report/ledger fields. No causal filtering or strategy re-execution.
    return {**payload, 'previous': previous, 'accepted_rows': previous['accepted_rows'],
            'accepted_batches': previous['accepted_batches']}


def _dates(s):
    days = s['content']['scheduled_sessions']
    require(type(days) is list and days and days == sorted(set(days)), 'CALENDAR')
    return days


def parent(c, s, row, payload):
    """Only called in the existing reservation transaction, before archive store."""
    require(c.in_transaction and enabled(s), 'TRANSACTION')
    days = _dates(s); day = row['trade_date']; require(day in days, 'DATE')
    index = days.index(day)
    latest = c.execute("SELECT id,trade_date FROM shadow_daily_runs WHERE account_id=? AND strategy_id=? "
        "AND status IN ('COMPLETED','RECONCILED_MISSING') ORDER BY trade_date DESC LIMIT 1", (s['account_id'], s['id'])).fetchone()
    if index == 0:
        require(latest is None and payload.get('previous') is None and payload['accepted_rows'] == []
                and payload['accepted_batches'] == [], 'GENESIS')
        return {'contract': OPTION, 'parent': None}
    require(latest is not None and latest['trade_date'] == days[index - 1], 'LATEST_COMMITTED_REQUIRED')
    previous_row = _row(c, latest['id'])
    previous_payload, _ = inputs.for_run(c, s, previous_row)
    data = json.loads(previous_row['content']); public = _public(c, previous_row, data)
    rebuilt = _previous(payload, previous_payload, public)
    require(inputs.encode(rebuilt) == inputs.encode(payload), 'EXACT_REBUILD')
    return {'contract': OPTION, 'parent': _identity(previous_row, data, public)}


def verify(c, s, row, payload, envelope, *, admission_var=None):
    require(c.in_transaction and enabled(s), 'TRANSACTION')
    budget = Budget(); days = _dates(s); seen = set(); sources = {}; checked_head = None
    current = _row(c, row['id'])
    data, value, env = _node(c, s, current, budget)
    require(value == payload and env == envelope and current['fence'] == row['fence'], 'HEAD_CHANGED')
    while True:
        require(current['id'] not in seen, 'CYCLE'); seen.add(current['id'])
        require(current['trade_date'] in days, 'DATE'); index = days.index(current['trade_date'])
        require(value['frozen']['account']['id'] == s['account_id'], 'SCOPE')
        references = env.get('observation_references')
        require(type(references) is list and len(references) <= 256, 'SOURCE_BOUNDS')
        for observation in references:
            key, sha = observation['snapshot_id'], observation['snapshot_sha256']
            require(key not in sources or sources[key] == sha, 'SOURCE_CONFLICT'); sources[key] = sha
        key, sha = env.get('snapshot_id'), env.get('snapshot_sha256')
        if key:
            require(key not in sources or sources[key] == sha, 'SOURCE_CONFLICT'); sources[key] = sha
        require(len(sources) <= 256, 'SOURCE_BOUNDS')
        link = env['parent_chain']['parent']
        if link is None:
            require(index == 0 and value.get('previous') is None and value['accepted_rows'] == []
                    and value['accepted_batches'] == [], 'GENESIS')
            if checked_head is None: checked_head = value
            break
        require(index > 0 and link['trade_date'] == days[index - 1]
                and link['account_id'] == s['account_id'] and link['strategy_id'] == s['id']
                and type(link['fence']) is int and link['fence'] > 0, 'PARENT_IDENTITY')
        require(link['run_id'] not in seen, 'CYCLE')
        previous_row = _row(c, link['run_id'])
        prior_data, prior_value, prior_env = _node(c, s, previous_row, budget)
        public = _public(c, previous_row, prior_data)
        require(link == _identity(previous_row, prior_data, public), 'PARENT_IDENTITY')
        rebuilt = _previous(value, prior_value, public)
        raw = inputs.encode(rebuilt); budget.charge(len(raw))
        require(raw == inputs.encode(value), 'EXACT_REBUILD')
        if checked_head is None: checked_head = rebuilt
        current, data, value, env = previous_row, prior_data, prior_value, prior_env
    if admission_var is not None:
        from .shadow_admission import admit_snapshots
        # Execution/publication admission, never silently rewrite historical
        # query semantics when a once-valid source is later withdrawn.
        manifests = admit_snapshots(admission_var, list(sources) + [s['content']['training_dataset_id']])
        for manifest in manifests:
            if manifest['id'] in sources: require(manifest['content_sha256'] == sources[manifest['id']], 'SOURCE_CHANGED')
    budget.charge()
    require(inputs.encode(checked_head) == inputs.encode(payload), 'EXACT_REBUILD')
    budget.charge() # includes the final equality/serialization in the deadline
    return checked_head
