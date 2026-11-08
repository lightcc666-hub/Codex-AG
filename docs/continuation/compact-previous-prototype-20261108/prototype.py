"""Isolated calculation projection, never imported/registered by the application.

The caller's expected binding and audit reader are SELF-AUTHORED TEST fixtures,
not authenticated parents. No storage, quota pool, ledger or recovery authority.
"""
import copy
import hashlib
from datetime import date
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from apps.api import shadow_engine as engine, shadow_inputs as inputs
from apps.api.core import digest

CONTRACT = 'ISOLATED_PREVIOUS_PROJECTION_V1'
AUTHORITY = 'SELF_AUTHORED_EXPECTATIONS_NOT_APPLICATION_AUTH'
MAX_READ_BYTES = 16 * 1024 * 1024
PINS = {
    'apps/api/shadow_engine.py': 'ec223b1b1716dacb9dd6d616f5ae8be603704eac2c74050cbf75219075357a56',
    'apps/api/shadow_action_timeline.py': '6ffa71b104e21508c8ce4f9c5e9971e75e3cbd10b046dd01b2f7737814e83053',
}
PREVIOUS_KEYS = frozenset({
    'schema_version', 'frozen_sha256', 'mode', 'business_date',
    'server_observed_at', 'actual_decision_at', 'observation_state',
    'accepted_rows', 'accepted_batches', 'canonical_ledger', 'canonical_fills',
    'valuation_checkpoints', 'risk_observations', 'selected_action_version',
})
REQUIRED_PREVIOUS = PREVIOUS_KEYS - {'selected_action_version'}


class Rejected(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise Rejected(code)


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def valid_sha(value):
    return type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def code_check():
    require(all(sha((ROOT / p).read_bytes()) == h for p, h in PINS.items()), 'ENGINE_SOURCE_CHANGED')


def scope_check(scope):
    require(type(scope) is dict, 'SCOPE_TYPE')
    inputs.validate_scope(scope)
    require(scope['fence'] <= 2**31, 'FENCE')


def full_state(raw):
    value = inputs.decode(raw)  # Original 2MiB/nodes/depth/canonical limits.
    require(type(value) is dict and REQUIRED_PREVIOUS <= value.keys(), 'FULL_STATE_FIELDS')
    require(value.get('schema_version') == engine.VERSION and value.get('synthetic') is True
            and value.get('mode') == 'BACKFILL' and type(value.get('effective_forward_days')) is int
            and value['effective_forward_days'] == 0
            and value.get('live_authorized') is False, 'SYNTHETIC_FULL_STATE')
    require(value.get('state_sha256') == digest({k: v for k, v in value.items() if k != 'state_sha256'}), 'FULL_STATE_HASH')
    require(all(type(value[k]) is list for k in ('accepted_rows', 'accepted_batches',
            'canonical_ledger', 'canonical_fills', 'valuation_checkpoints', 'risk_observations')), 'FULL_HISTORY_LISTS')
    return value


def project(raw):
    full = full_state(raw)
    value = {k: copy.deepcopy(full[k]) for k in PREVIOUS_KEYS if k in full}
    # This is a NEW projection digest. It must never stand in for full-state proof.
    value['state_sha256'] = digest(value)
    inputs.encode(value)
    return value


def describe(raw, scope, source_sha):
    scope_check(scope)
    require(valid_sha(source_sha), 'SOURCE_HASH')
    full = full_state(raw)
    return {'scope': copy.deepcopy(scope), 'trade_date': full['business_date'],
            'raw_sha256': sha(raw), 'full_state_sha256': full['state_sha256'],
            'source_sha256': source_sha}


def descriptor_check(parent):
    require(type(parent) is dict and set(parent) == {'scope', 'trade_date', 'raw_sha256',
            'full_state_sha256', 'source_sha256'}, 'PARENT_FIELDS')
    scope_check(parent['scope'])
    require(all(valid_sha(parent[k]) for k in ('raw_sha256', 'full_state_sha256', 'source_sha256')), 'PARENT_HASH')
    require(type(parent['trade_date']) is str and str(date.fromisoformat(parent['trade_date'])) == parent['trade_date'], 'PARENT_DATE')


def parent_check(parent, current):
    descriptor_check(parent)
    require(parent['scope']['account_id'] == current['account_id']
            and parent['scope']['strategy_id'] == current['strategy_id']
            and parent['scope']['run_id'] != current['run_id'], 'PARENT_SCOPE')


def build(payload, scope, parent, source_sha):
    """Make a non-authoritative candidate; the executor always reloads the audit."""
    code_check(); scope_check(scope)
    require(valid_sha(source_sha), 'SOURCE_HASH')
    operation = scope['operation']
    keys = {'frozen', 'accepted_rows', 'accepted_batches', 'previous', 'session_date'} | (
        {'new_rows', 'server_decision_at', 'mode'} if operation == 'advance' else {'recovered_at'})
    require(type(payload) is dict and set(payload) == keys, 'INPUT_FIELDS')
    require(payload['frozen']['account']['id'] == scope['account_id'], 'ACCOUNT')
    previous = payload['previous']
    if previous is None:
        require(parent is None and operation == 'advance'
                and payload['accepted_rows'] == [] and payload['accepted_batches'] == [], 'GENESIS')
        projected = None
    else:
        parent_check(parent, scope)
        raw = inputs.encode(previous)
        require(describe(raw, parent['scope'], parent['source_sha256']) == parent, 'PARENT_BINDING')
        require(previous['accepted_rows'] == payload['accepted_rows']
                and previous['accepted_batches'] == payload['accepted_batches'], 'HISTORY_ALIAS')
        projected = project(raw)
    body = {k: copy.deepcopy(v) for k, v in payload.items() if k not in ('accepted_rows', 'accepted_batches', 'previous')}
    body['previous'] = projected
    require((body.get('mode') if operation == 'advance' else previous['mode']) == 'BACKFILL', 'MODE')
    packet = {'contract': CONTRACT, 'authority': AUTHORITY, 'production_eligible': False,
              'scope': copy.deepcopy(scope), 'parent': copy.deepcopy(parent),
              'source_sha256': source_sha, 'engine_sources': PINS, 'input': body}
    return inputs.encode(packet)


def expectation(raw):
    """TEST binding only. A future application must obtain authority elsewhere."""
    packet = inputs.decode(raw)
    return {'authority': AUTHORITY, 'packet_sha256': sha(raw), 'scope': packet['scope'],
            'parent': packet['parent'], 'source_sha256': packet['source_sha256']}


def expectation_check(expected):
    require(type(expected) is dict and set(expected) == {'authority', 'packet_sha256',
            'scope', 'parent', 'source_sha256'}, 'EXPECTATION_FIELDS')
    require(expected['authority'] == AUTHORITY and valid_sha(expected['packet_sha256'])
            and valid_sha(expected['source_sha256']), 'EXPECTATION_HASH')
    scope_check(expected['scope'])
    if expected['parent'] is not None:
        parent_check(expected['parent'], expected['scope'])


class ReadBudget:
    def __init__(self):
        self.bytes = 0

    def charge(self, raw):
        require(type(raw) is bytes and len(raw) <= inputs.MAX_BYTES, 'READ_SIZE')
        self.bytes += len(raw)
        require(self.bytes <= MAX_READ_BYTES, 'READ_BUDGET')


def verify_source(verifier, expected, stage):
    require(callable(verifier) and verifier(copy.deepcopy(expected), stage) is True, 'SOURCE_NOT_VERIFIED')


def load_audit(parent, reader, budget):
    require(callable(reader), 'AUDIT_READER_REQUIRED')
    raw = reader(copy.deepcopy(parent))
    budget.charge(raw)
    require(sha(raw) == parent['raw_sha256'], 'AUDIT_BYTES_CHANGED')
    require(describe(raw, parent['scope'], parent['source_sha256']) == parent, 'AUDIT_BINDING')
    return raw


def restore_audit(parent, reader, verifier):
    """Exact full audit reconstruction only; never grants RUNNING takeover."""
    descriptor_check(parent)
    context = {'authority': AUTHORITY, 'parent': copy.deepcopy(parent)}
    verify_source(verifier, context, 'restore_before')
    raw = load_audit(parent, reader, ReadBudget())
    verify_source(verifier, context, 'restore_after')
    return raw


def execute(raw, expected, reader, verifier, checkpoint=lambda stage: None):
    code_check(); budget = ReadBudget(); budget.charge(raw)
    packet = inputs.decode(raw)
    require(type(packet) is dict and set(packet) == {'contract', 'authority', 'production_eligible',
            'scope', 'parent', 'source_sha256', 'engine_sources', 'input'}, 'PACKET_FIELDS')
    require(packet['contract'] == CONTRACT and packet['authority'] == AUTHORITY
            and packet['production_eligible'] is False and packet['engine_sources'] == PINS, 'CONTRACT')
    expectation_check(expected)
    require(inputs.encode(expectation(raw)) == inputs.encode(expected), 'EXTERNAL_FIXTURE_BINDING')
    scope = packet['scope']; scope_check(scope); parent = packet['parent']; body = packet['input']
    require(type(body) is dict and set(body) == {'frozen', 'previous', 'session_date'} | (
        {'new_rows', 'server_decision_at', 'mode'} if scope['operation'] == 'advance' else {'recovered_at'}), 'INPUT_FIELDS')
    require(valid_sha(packet['source_sha256']) and body['frozen']['account']['id'] == scope['account_id'], 'SOURCE_OR_ACCOUNT')
    verify_source(verifier, expected, 'before_read')
    original = None
    if parent is None:
        require(body['previous'] is None and scope['operation'] == 'advance', 'GENESIS')
        previous = None
    else:
        parent_check(parent, scope)
        original = load_audit(parent, reader, budget)
        previous = project(original)  # Never trust a caller-supplied projection.
        require(inputs.encode(previous) == inputs.encode(body['previous']), 'PROJECTION_CHANGED')
        require(previous['business_date'] < body['session_date'], 'PARENT_DATE')
    require((body.get('mode') if scope['operation'] == 'advance' else previous['mode']) == 'BACKFILL', 'MODE')
    args = {**copy.deepcopy(body), 'previous': previous,
            'accepted_rows': previous['accepted_rows'] if previous else [],
            'accepted_batches': previous['accepted_batches'] if previous else []}
    checkpoint('before_compute'); verify_source(verifier, expected, 'before_compute')
    result = (engine.advance_shadow(**args) if scope['operation'] == 'advance'
              else engine.recover_missing_session(**args))
    output = inputs.encode(result)  # Full result stays <=2MiB, no partial success.
    budget.charge(output); checkpoint('after_compute')
    if parent is not None:
        require(load_audit(parent, reader, budget) == original, 'AUDIT_CHANGED_DURING_COMPUTE')
    verify_source(verifier, expected, 'after_compute'); code_check()
    receipt = {'contract': CONTRACT, 'authority': AUTHORITY, 'scope': scope,
               'packet_sha256': sha(raw), 'audit_sha256': parent['raw_sha256'] if parent else None,
               'full_previous_state_sha256': parent['full_state_sha256'] if parent else None,
               'projection_state_sha256': previous['state_sha256'] if previous else None,
               'result_sha256': sha(output), 'read_bytes': budget.bytes,
               'persistent_commit': False, 'recovery_allowed': False,
               'production_eligible': False, 'real_forward_days': 0}
    require(len(inputs.encode(receipt)) <= 4096, 'RECEIPT_SIZE')
    return result, receipt
