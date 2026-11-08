"""First managed compact-prestate worker stage, not a new result authority.

Only the API authenticates the complete stored parent and current sources.
The worker checks the API-bound projection; the attached full hash is not a
claim that the worker read that full parent. Old archive/output limits remain.
"""
import copy
import hashlib
from pathlib import Path
import sys

from . import shadow_inputs as inputs
from .shadow_compute_dedup import compact_keys, ALIASES
from .core import digest

MODE = 'SUBPROCESS_PRESTATE_V1'
CONTRACT = 'MANAGED_COMPACT_PRESTATE_V1'
CAPTURE = 'FROZEN_UNIQUE_PACKED_V1'
REFERENCE_CAPTURE = 'FROZEN_PRESTATE_REF_V1'
NOTICE = 'API_VERIFIED_PARENT_WORKER_CHECKS_PROJECTION_ONLY'
PREVIOUS_KEYS = frozenset({
    'schema_version', 'frozen_sha256', 'mode', 'business_date', 'server_observed_at',
    'actual_decision_at', 'observation_state', 'accepted_rows', 'accepted_batches',
    'canonical_ledger', 'canonical_fills', 'valuation_checkpoints', 'risk_observations',
    'selected_action_version',
})
REQUIRED_PREVIOUS = PREVIOUS_KEYS - {'selected_action_version'}
PINS = {
    'shadow_engine.py': 'ec223b1b1716dacb9dd6d616f5ae8be603704eac2c74050cbf75219075357a56',
    'shadow_action_timeline.py': '6ffa71b104e21508c8ce4f9c5e9971e75e3cbd10b046dd01b2f7737814e83053',
}
BINDING_KEYS = {'run_id', 'fence', 'execution_owner_sha256', 'payload_sha256', 'code_identity',
                'decision_input_ref', 'input_operation', 'input_capture', 'account_id',
                'strategy_id', 'unique_document_sha256', 'prestate'}
META_KEYS = {'contract', 'original_call_sha256', 'full_parent_sha256', 'full_parent_state_sha256',
             'parent_commit', 'projection_sha256', 'session_date', 'authority'}


def require(ok, code):
    if not ok: inputs.reject('PRESTATE_' + code)


def selected(config): return config.get('compute_mode') == MODE


def require_mode(s):
    cfg = s['content']['config']
    require(selected(cfg) and sys.platform == 'linux' and cfg.get('input_capture') in (CAPTURE, REFERENCE_CAPTURE)
            and cfg.get('compute_transport', 'JSON_V1') == 'JSON_V1'
            and all(cfg.get(k, 'OFF') == 'OFF' for k in ('input_lineage', 'packed_archive_check', 'result_archive_check'))
            and s['content'].get('synthetic') is True and s['content'].get('account_mode') == 'BACKFILL', 'MODE')
    from . import shadow_segmented_result as segments
    segmented=segments.enabled(s)  # also reject unknown or incompatible result formats
    require(cfg.get('input_capture') != REFERENCE_CAPTURE or segmented, 'REFERENCE_RESULT_REQUIRED')


def code_check():
    require(all(hashlib.sha256((Path(__file__).parent / name).read_bytes()).hexdigest() == sha
                for name, sha in PINS.items()), 'ENGINE_VERSION_UNVERIFIED')


def is_sha(value):
    return type(value) is str and len(value) == 64 and all(ch in '0123456789abcdef' for ch in value)


def projection(full, *, segmented=False):
    if full is None: return None
    if segmented:
        from .shadow_segmented_result import encode
        encode(full)
    else:inputs.encode(full)
    require(type(full) is dict and REQUIRED_PREVIOUS <= full.keys()
            and full.get('synthetic') is True and full.get('mode') == 'BACKFILL'
            and type(full.get('effective_forward_days')) is int and full['effective_forward_days'] == 0
            and full.get('live_authorized') is False
            and full.get('state_sha256') == digest({k:v for k,v in full.items() if k != 'state_sha256'}), 'FULL_PARENT')
    value = {k:copy.deepcopy(full[k]) for k in PREVIOUS_KEYS if k in full}
    value['state_sha256'] = digest(value)
    return value


def prepare(s, row, fence, data, operation, payload, envelope):
    """Only called with the payload/envelope from ONE authenticated API load."""
    require_mode(s); code_check()
    capture=s['content']['config']['input_capture']
    scope = inputs.scope(s, row, fence, operation)
    require(all(envelope.get(k) == v for k,v in scope.items())
            and envelope.get('contract') == capture
            and envelope.get('reserved_input_sha256') == data.get('input_sha256')
            and envelope.get('execution_owner') == data.get('execution_owner')
            and envelope.get('engine_code_identity') == s['content']['code_identity']
            and envelope.get('trade_date') == row['trade_date'] == payload['session_date']
            and envelope['execution_owner'].get('writer_sessions')
            and not data.get('retry_authorization') and not envelope.get('source_ref'), 'ARCHIVE_BINDING')
    require(type(payload) is dict and set(payload) == compact_keys(operation) | set(ALIASES), 'INPUT_FIELDS')
    full = payload['previous']; prior = projection(full,segmented=capture==REFERENCE_CAPTURE)
    require(all(payload[k] == (full[k] if full else []) for k in ALIASES), 'FULL_ALIASES')
    relation = envelope.get('parent_chain')
    require(type(relation) is dict and set(relation) == {'contract', 'parent'} and relation['contract'] == capture, 'PARENT_CONTRACT')
    parent = relation['parent']
    if full is None: require(parent is None, 'GENESIS')
    else:
        require(type(parent) is dict and parent.get('state_sha256') == full['state_sha256']
                and parent.get('result_sha256') == digest(inputs.public_result(full)), 'FULL_PARENT_COMMIT')
    body = {k:v for k,v in payload.items() if k not in ALIASES}
    body['previous'] = prior
    result = {**body, **{k:prior[k] if prior else [] for k in ALIASES}}
    binding = {'run_id':row['id'], 'fence':fence, 'account_id':s['account_id'], 'strategy_id':s['id'],
               'execution_owner_sha256':digest(data['execution_owner']), 'payload_sha256':digest(result),
               'code_identity':s['content']['code_identity'], 'decision_input_ref':data['decision_input_ref'],
               'input_operation':operation, 'input_capture':capture, 'unique_document_sha256':envelope['payload_sha256'],
               'prestate':{'contract':CONTRACT, 'original_call_sha256':digest(payload),
                   'full_parent_sha256':digest(full) if full else None,
                   'full_parent_state_sha256':full['state_sha256'] if full else None,
                   'parent_commit':copy.deepcopy(parent), 'projection_sha256':digest(prior),
                   'session_date':payload['session_date'], 'authority':NOTICE}}
    from . import shadow_segmented_result as segments
    if segments.enabled(s):
        binding.update(result_contract=segments.CONTRACT,result_context={
            'frozen_sha256':digest(payload['frozen']),
            'frozen_account_sha256':digest(payload['frozen']['account'])})
    validate(result, binding, operation)
    return result, binding


def validate(payload, binding, operation):
    """No DB authority here. Check exactly what READY/GO binds, before compute."""
    code_check()
    from . import shadow_segmented_result as segments
    extra={'result_contract','result_context'} if segments.wire_selected(binding) else set()
    require(type(binding) is dict and set(binding) == BINDING_KEYS | extra, 'BINDING_KEYS')
    meta = binding['prestate']
    require(type(meta) is dict and set(meta) == META_KEYS and meta['contract'] == CONTRACT and meta['authority'] == NOTICE, 'CONTRACT')
    require(operation in ('advance', 'gap') and binding['input_operation'] == operation
            and binding['input_capture'] in (CAPTURE, REFERENCE_CAPTURE), 'OPERATION')
    inputs.validate_scope({**{k:binding[k] for k in ('run_id','account_id','strategy_id','fence')}, 'operation':operation})
    require(all(type(binding[k]) is str and 0 < len(binding[k]) <= 128 for k in ('run_id','account_id','strategy_id'))
            and all(is_sha(binding[k]) for k in ('execution_owner_sha256','payload_sha256','code_identity','unique_document_sha256'))
            and is_sha(meta['original_call_sha256']) and is_sha(meta['projection_sha256'])
            and binding['decision_input_ref'] == ('spr1_' if binding['input_capture']==REFERENCE_CAPTURE else 'suip1_') + binding['unique_document_sha256'], 'IDENTITY')
    require(type(payload) is dict and set(payload) == compact_keys(operation) | set(ALIASES), 'INPUT_FIELDS')
    require(binding['input_capture'] != REFERENCE_CAPTURE or bool(extra), 'REFERENCE_RESULT_REQUIRED')
    if extra:
        require(inputs.encode(binding['result_context']) == inputs.encode({
            'frozen_sha256':digest(payload['frozen']),
            'frozen_account_sha256':digest(payload['frozen']['account'])}), 'RESULT_CONTEXT')
    body = {k:v for k,v in payload.items() if k not in ALIASES}
    # Identity metadata counts toward the same 2MiB/nodes/depth limit. Alias
    # arguments are compared separately, bounded by their individually encoded
    # source lists; JSON_V1's unchanged 32MiB pipe cap also applies.
    inputs.encode({'input':body, 'binding':binding})
    prior = payload['previous']; parent = meta['parent_commit']
    require(digest(payload) == binding['payload_sha256'] and digest(prior) == meta['projection_sha256']
            and payload['session_date'] == meta['session_date']
            and payload['frozen']['account']['id'] == binding['account_id'], 'PAYLOAD')
    if prior is None:
        require(operation == 'advance' and parent is None and meta['full_parent_sha256'] is None
                and meta['full_parent_state_sha256'] is None, 'GENESIS')
    else:
        from .shadow_parent_chain import PARENT_KEYS
        require(type(prior) is dict and REQUIRED_PREVIOUS <= prior.keys()
                and prior.keys() <= PREVIOUS_KEYS | {'state_sha256'}
                and prior.get('state_sha256') == digest({k:v for k,v in prior.items() if k != 'state_sha256'})
                and all(type(prior[k]) is list for k in (*ALIASES,'canonical_ledger','canonical_fills','valuation_checkpoints','risk_observations')),
                'PROJECTION')
        require(type(parent) is dict and set(parent) == PARENT_KEYS
                and parent['account_id'] == binding['account_id'] and parent['strategy_id'] == binding['strategy_id']
                and parent['run_id'] != binding['run_id'] and type(parent['fence']) is int and 0 < parent['fence']
                and parent['trade_date'] == prior['business_date'] < payload['session_date']
                and parent['state_sha256'] == meta['full_parent_state_sha256']
                and all(is_sha(meta[k]) for k in ('full_parent_sha256','full_parent_state_sha256'))
                and prior['frozen_sha256'] == digest(payload['frozen']), 'PARENT')
        axis = payload['frozen']['session_dates']
        require(prior['business_date'] in axis and axis[axis.index(prior['business_date'])+1:][:1] == [payload['session_date']], 'NEXT_DAY')
    require((payload['mode'] if operation == 'advance' else prior['mode']) == 'BACKFILL', 'MODE')
    require(all(inputs.encode(payload[k]) == inputs.encode(prior[k] if prior else []) for k in ALIASES), 'ALIASES')


def verify_publication(s, row, payload, envelope):
    """Rebuild from the transaction's freshly authenticated FULL input."""
    import json
    data = json.loads(row['content'])
    _, binding = prepare(s, row, row['fence'], data, inputs.operation_of(row), payload, envelope)
    evidence = data.get('compute_process', {})
    # JSON types are part of the READY binding: bool/float fences are not ints.
    require(inputs.encode(evidence.get('binding')) == inputs.encode(binding)
            and evidence.get('protocol') == 'synthetic-shadow-compute-v1', 'PUBLICATION_BINDING')
