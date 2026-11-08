"""Fixed-alias IPC projection of fully verified V2 input, not a new archive.

Only the API verifies persistent parents/sources. Their envelope commitment is
bound to the existing request; a worker cannot authenticate a database itself.
No arbitrary graph references, larger expanded inputs, or recovery authority.
"""
from datetime import date

from . import shadow_compute_wire as wire, shadow_inputs as inputs
from . import shadow_parent_chain as chain
from .core import digest

OPTION = 'FROZEN_DEDUP_WIRE_V1'
PROTOCOL = 'synthetic-shadow-frozen-dedup-wire-v1'
ALIASES = ('accepted_rows', 'accepted_batches')
BINDING_KEYS = wire.BINDING_KEYS | {'input_lineage', 'parent_chain_sha256', 'session_date'}
PACKET_KEYS = {'protocol', 'binding_sha256', 'parent_chain', 'compact_sha256', 'expanded_bytes', 'body'}


def require(ok, code):
    if not ok: raise ValueError('COMPUTE_DEDUP_' + code)


def selected(config):
    require(config.get('compute_transport') == OPTION
            and config.get('input_lineage') == chain.OPTION
            and config.get('compute_mode') == 'SUBPROCESS_SYNTHETIC'
            and config.get('input_capture') == 'FROZEN_PACKED_V2'
            and config.get('packed_archive_check', 'OFF') == 'OFF', 'MODE')
    return True


def inner_binding(binding, sha):
    return {**{k: binding[k] for k in wire.BINDING_KEYS},
            'compute_transport': wire.OPTION, 'payload_sha256': sha}


def valid_sha(value):
    return type(value) is str and len(value) == 64 and all(c in '0123456789abcdef' for c in value)


def binding_ok(binding, operation):
    require(type(binding) is dict and set(binding) == BINDING_KEYS, 'BINDING')
    require(binding['compute_transport'] == OPTION and binding['input_lineage'] == chain.OPTION
            and valid_sha(binding['parent_chain_sha256']), 'BINDING')
    wire.binding_ok(inner_binding(binding, binding['payload_sha256']), operation)
    require(type(binding['session_date']) is str and len(binding['session_date']) == 10
            and date.fromisoformat(binding['session_date']).isoformat() == binding['session_date'], 'DATE')


def compact_keys(operation):
    return {'frozen', 'session_date', 'previous'} | (
        {'mode', 'new_rows', 'server_decision_at'} if operation == 'advance' else {'recovered_at'})


def validate_relation(compact, relation, binding):
    require(type(relation) is dict and set(relation) == {'contract', 'parent'}
            and relation['contract'] == chain.OPTION and digest(relation) == binding['parent_chain_sha256'], 'PARENT')
    require(compact['session_date'] == binding['session_date'], 'DATE')
    previous = compact['previous']; parent = relation['parent']
    if parent is None:
        require(previous is None, 'GENESIS')
        return {key: [] for key in ALIASES}
    require(type(parent) is dict and set(parent) == chain.PARENT_KEYS and type(previous) is dict, 'PARENT')
    require(all(type(parent[k]) is str and 0 < len(parent[k]) <= 128 for k in chain.PARENT_KEYS - {'fence'})
            and type(parent['fence']) is int and 0 < parent['fence'] <= 2**31, 'PARENT')
    require(parent['account_id'] == binding['account_id'] and parent['strategy_id'] == binding['strategy_id']
            and parent['run_id'] != binding['run_id'] and parent['operation'] in ('advance', 'gap')
            and parent['input_ref'].startswith('sdp2_') and len(parent['input_ref']) == 69
            and len(parent['trade_date']) == 10 and date.fromisoformat(parent['trade_date']).isoformat() == parent['trade_date']
            and parent['trade_date'] < binding['session_date'], 'PARENT_SCOPE')
    require(valid_sha(parent['state_sha256']) and valid_sha(parent['result_sha256'])
            and parent['state_sha256'] == previous.get('state_sha256')
            and parent['state_sha256'] == digest({k: v for k, v in previous.items() if k != 'state_sha256'})
            and parent['result_sha256'] == digest(inputs.public_result(previous))
            and previous.get('business_date') == parent['trade_date'], 'PARENT_STATE')
    require(all(type(previous.get(key)) is list for key in ALIASES), 'ALIASES')
    return {key: previous[key] for key in ALIASES}


def rebuild(compact, relation, binding, operation):
    require(type(compact) is dict and set(compact) == compact_keys(operation), 'FIELDS')
    compact_raw = inputs.encode(compact)
    aliases = validate_relation(compact, relation, binding)
    # Exact canonical object size BEFORE full serialization. The aliases share
    # existing bounded lists; no recursive graph or list copying is permitted.
    expanded = len(compact_raw) + sum(len(inputs.encode({k: v})) - 1 for k, v in aliases.items())
    require(expanded <= inputs.MAX_BYTES, 'EXPANSION')
    payload = {**compact, **aliases}
    raw = inputs.encode(payload)  # Counts alias occurrences under old node/depth limits too.
    require(len(raw) == expanded and digest(raw) == binding['payload_sha256'], 'PAYLOAD_BINDING')
    return payload


def pack(payload, binding, operation, *, relation):
    binding_ok(binding, operation)
    raw = inputs.encode(payload)  # Same old complete-input budget, before projection.
    require(type(payload) is dict and set(payload) == compact_keys(operation) | set(ALIASES), 'FIELDS')
    compact = {k: v for k, v in payload.items() if k not in ALIASES}
    restored = rebuild(compact, relation, binding, operation)
    require(inputs.encode(restored) == raw, 'ALIASES')  # Never drop inconsistent top-level history.
    compact_sha = digest(inputs.encode(compact))
    packet = {'protocol': PROTOCOL, 'binding_sha256': digest(binding), 'parent_chain': relation,
              'compact_sha256': compact_sha, 'expanded_bytes': len(raw),
              'body': wire.pack(compact, inner_binding(binding, compact_sha), operation)}
    wire.packet_bytes(packet)  # Same 4MiB outer wire cap; no new allowance.
    return packet


def unpack(packet, binding, operation):
    binding_ok(binding, operation)
    require(type(packet) is dict and set(packet) == PACKET_KEYS, 'PACKET')
    require(packet['protocol'] == PROTOCOL and packet['binding_sha256'] == digest(binding)
            and valid_sha(packet['compact_sha256']), 'BINDING')
    require(type(packet['expanded_bytes']) is int and 0 < packet['expanded_bytes'] <= inputs.MAX_BYTES, 'EXPANSION')
    wire.packet_bytes(packet)
    compact = wire.unpack(packet['body'], inner_binding(binding, packet['compact_sha256']), operation)
    payload = rebuild(compact, packet['parent_chain'], binding, operation)
    require(len(inputs.encode(payload)) == packet['expanded_bytes'], 'EXPANSION')
    return payload


def evidence(packet):
    raw = wire.packet_bytes(packet)
    recipe = wire.unb64(packet['body']['recipe'], wire.codec.HEADER.size + wire.codec.MAX_REFS * wire.codec.REF.size)
    compact_bytes = wire.codec.HEADER.unpack_from(recipe)[1]
    return {'contract': OPTION, 'packet_sha256': digest(raw), 'wire_bytes': len(raw),
            'compact_canonical_bytes': compact_bytes, 'expanded_canonical_bytes': packet['expanded_bytes'],
            'parent_chain_sha256': digest(packet['parent_chain']), 'max_expanded_bytes': inputs.MAX_BYTES,
            'input_authority': 'FROZEN_PACKED_V2', 'recovery_allowed': False}
