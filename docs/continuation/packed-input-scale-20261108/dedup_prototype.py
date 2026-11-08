"""Measurement-only exact sibling references; never a production input contract.

An external expected digest/scope is required, not supplied by the document.
Compression is NOT authority, and restoration retains the production 2 MiB /
node / depth limits. Oversized documents may be measured but cannot be restored.
No persistence, network, registration, fallback, arbitrary pointers or cycles.
"""
import copy
import hashlib
import json
from apps.api import shadow_inputs as inputs

VERSION = 'SYNTHETIC_CALL_ALIAS_MEASUREMENT_V1'
ANALYSIS_BYTES = 8 * 1024 * 1024
ALIASES = ('accepted_rows', 'accepted_batches')


class Rejected(ValueError):
    pass


def require(condition, code):
    if not condition:
        raise Rejected(code)


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def shape(payload, scope):
    inputs.validate_scope(scope)
    common = {'frozen', 'accepted_rows', 'accepted_batches', 'session_date', 'previous'}
    keys = common | ({'new_rows', 'server_decision_at', 'mode'} if scope['operation'] == 'advance' else {'recovered_at'})
    require(type(payload) is dict and set(payload) == keys, 'PAYLOAD_KEYS')
    require(payload['frozen']['account']['id'] == scope['account_id'], 'ACCOUNT')
    require(all(type(payload[k]) is list for k in ALIASES), 'LISTS')


def pack_for_measurement(payload, scope):
    """Up to 8 MiB for local size analysis only. Does not grant execution."""
    shape(payload, scope)
    raw = canonical(payload)
    require(len(raw) <= ANALYSIS_BYTES, 'ANALYSIS_LIMIT')
    body = copy.deepcopy(payload)
    previous = body['previous']
    if previous is not None:
        require(type(previous) is dict, 'PREVIOUS')
        for key in ALIASES:
            require(key in previous and canonical(previous[key]) == canonical(body[key]), 'UNEQUAL_ALIAS')
            del previous[key]
    value = {'version': VERSION, 'production_eligible': False,
             'scope': copy.deepcopy(scope), 'full_sha256': hashlib.sha256(raw).hexdigest(),
             'expanded_bytes': len(raw), 'aliases': list(ALIASES) if previous is not None else [], 'body': body}
    return canonical(value)


def restore(encoded, expected_scope, expected_sha256):
    # The compact form is bounded before JSON decoding; canonicality rejects
    # duplicate keys and noncanonical spellings through the existing decoder.
    value = inputs.decode(encoded)
    require(type(value) is dict and set(value) == {'version', 'production_eligible', 'scope',
            'full_sha256', 'expanded_bytes', 'aliases', 'body'}, 'DOCUMENT_KEYS')
    require(value['version'] == VERSION and value['production_eligible'] is False, 'VERSION')
    require(type(expected_scope) is dict and type(value['scope']) is dict, 'SCOPE_TYPE')
    inputs.validate_scope(expected_scope)
    inputs.validate_scope(value['scope'])
    require(value['scope'] == expected_scope, 'SCOPE')
    require(type(expected_sha256) is str and len(expected_sha256) == 64 and
            value['full_sha256'] == expected_sha256, 'EXPECTED_DIGEST')
    require(type(value['expanded_bytes']) is int and 0 < value['expanded_bytes'] <= inputs.MAX_BYTES,
            'EXPANSION_LIMIT')
    body = value['body']; shape(body, expected_scope)
    previous = body['previous']
    require(value['aliases'] == (list(ALIASES) if previous is not None else []), 'ALIASES')
    projected = len(canonical(body))
    if previous is not None:
        require(type(previous) is dict and all(key not in previous for key in ALIASES), 'ALIAS_COLLISION')
        # Exact byte accounting BEFORE duplicating either list. A falsified
        # advertised length cannot turn a small document into an unbounded one.
        members = len(previous)
        for key in ALIASES:
            projected += len(canonical(key)) + 1 + len(canonical(body[key])) + int(members > 0)
            members += 1
    require(projected == value['expanded_bytes'] and projected <= inputs.MAX_BYTES, 'PROJECTED_EXPANSION')
    payload = copy.deepcopy(body)
    if previous is not None:
        for key in ALIASES:
            payload['previous'][key] = copy.deepcopy(payload[key])
    raw = inputs.encode(payload)  # retains the ORIGINAL depth/node/2 MiB guards
    require(len(raw) == projected and hashlib.sha256(raw).hexdigest() == expected_sha256, 'CONTENT_DIGEST')
    return payload
