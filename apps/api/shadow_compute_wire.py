"""Opt-in transport of already-authorized V2 bytes, never a new input budget.

The API owns authorization and SQLite. This codec authenticates no caller, reads
no database and grants no recovery. No P1 in-memory coordinator/head is trusted.
"""
import base64
import binascii
import json

from . import shadow_inputs as inputs, shadow_packed_audit as codec
from .core import digest

OPTION = 'FROZEN_PACKED_WIRE_V1'
PROTOCOL = 'synthetic-shadow-frozen-packed-wire-v1'
MAX_WIRE_BYTES = 4 * 1024 * 1024
BINDING_KEYS = {'run_id', 'fence', 'execution_owner_sha256', 'payload_sha256',
                'code_identity', 'decision_input_ref', 'input_operation',
                'account_id', 'strategy_id', 'input_capture', 'compute_transport'}


def require(ok, code):
    if not ok:
        raise ValueError('COMPUTE_WIRE_' + code)


def selected(config):
    option = config.get('compute_transport', 'JSON_V1')
    if option == 'FROZEN_DEDUP_WIRE_V1':
        from .shadow_compute_dedup import selected as dedup_selected
        return dedup_selected(config)
    require(option in ('JSON_V1', OPTION), 'OPTION')
    if option == 'JSON_V1':
        return False
    require(config.get('compute_mode') == 'SUBPROCESS_SYNTHETIC'
            and config.get('input_capture') == 'FROZEN_PACKED_V2'
            and config.get('packed_archive_check', 'OFF') == 'OFF', 'MODE')
    return True


def binding_ok(binding, operation):
    require(type(binding) is dict and set(binding) == BINDING_KEYS, 'BINDING')
    require(binding['compute_transport'] == OPTION and binding['input_capture'] == 'FROZEN_PACKED_V2'
            and operation in ('advance', 'gap') and binding['input_operation'] == operation, 'BINDING')
    require(type(binding['fence']) is int and 0 < binding['fence'] <= 2**31, 'FENCE')
    require(all(type(binding[k]) is str and 0 < len(binding[k]) <= 128
                for k in BINDING_KEYS - {'fence'}), 'BINDING')
    for key in ('payload_sha256', 'code_identity', 'execution_owner_sha256'):
        require(len(binding[key]) == 64 and all(c in '0123456789abcdef' for c in binding[key]), 'DIGEST')
    require(binding['decision_input_ref'].startswith('sdp2_') and len(binding['decision_input_ref']) == 69, 'INPUT_REF')


def b64(raw):
    return base64.b64encode(raw).decode('ascii')


def unb64(value, limit):
    require(type(value) is str and len(value) <= 4 * ((limit + 2) // 3), 'ENCODED_BOUNDS')
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, binascii.Error):
        raise ValueError('COMPUTE_WIRE_BASE64') from None
    require(len(raw) <= limit and b64(raw) == value, 'ENCODED_BOUNDS')
    return raw


def packet_bytes(packet):
    # Bound all fields before any decompression; IPC itself retains its 32MiB cap.
    try:
        raw = json.dumps(packet, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    except (ValueError, TypeError, RecursionError):
        raise ValueError('COMPUTE_WIRE_JSON') from None
    require(len(raw) <= MAX_WIRE_BYTES, 'WIRE_BUDGET')
    return raw


def pack(payload, binding, operation):
    binding_ok(binding, operation)
    raw = inputs.encode(payload)  # Full legacy 2MiB / 100000 nodes / depth 48.
    require(digest(raw) == binding['payload_sha256'], 'PAYLOAD_BINDING')
    recipe, blocks = codec.prepare(binding['account_id'], raw, contract=PROTOCOL)
    packet = {'protocol': PROTOCOL, 'binding_sha256': digest(binding), 'recipe': b64(recipe),
              'blocks': {key: {'meta': b64(meta), 'packed': b64(data)}
                         for key, (meta, data) in blocks.items()}}
    packet_bytes(packet)
    return packet


def unpack(packet, binding, operation):
    binding_ok(binding, operation)
    require(type(packet) is dict and set(packet) == {'protocol', 'binding_sha256', 'recipe', 'blocks'}, 'PACKET')
    require(packet['protocol'] == PROTOCOL and packet['binding_sha256'] == digest(binding), 'BINDING')
    packet_bytes(packet)
    recipe = unb64(packet['recipe'], codec.HEADER.size + codec.MAX_REFS * codec.REF.size)
    require(len(recipe) >= codec.HEADER.size, 'RECIPE')
    magic, size, payload_sha, count = codec.HEADER.unpack_from(recipe)
    require(magic == codec.MAGIC and 0 < size <= inputs.MAX_BYTES and 0 < count <= codec.MAX_REFS
            and len(recipe) == codec.HEADER.size + count * codec.REF.size, 'RECIPE')
    require(payload_sha.hex() == binding['payload_sha256'], 'PAYLOAD_BINDING')
    refs = []; total = 0
    for i in range(count):
        key, length = codec.REF.unpack_from(recipe, codec.HEADER.size + i * codec.REF.size)
        total += length
        require(0 < length <= codec.MAX_BLOCK and total <= inputs.MAX_BYTES, 'EXPANSION')
        refs.append((key.hex(), length))
    require(total == size, 'EXPANSION')
    blocks = packet['blocks']
    require(type(blocks) is dict and set(blocks) == {key for key, _ in refs}, 'BLOCK_SET')
    decoded = {}; packed_total = 0
    # All framing and aggregate bounds precede the first zlib call.
    for key, item in blocks.items():
        require(type(item) is dict and set(item) == {'meta', 'packed'}, 'BLOCK')
        meta, packed = unb64(item['meta'], codec.MAX_META), unb64(item['packed'], codec.MAX_BLOCK)
        packed_total += len(packed)
        require(packed_total <= inputs.MAX_BYTES, 'PACKED_BUDGET')
        decoded[key] = meta, packed
    parts = []
    for key, length in refs:
        meta, packed = decoded[key]
        raw = codec.unpack(binding['account_id'], key, meta, packed, contract=PROTOCOL)
        require(len(raw) == length, 'REFERENCE_LENGTH')
        parts.append(raw)
    raw = b''.join(parts)
    require(len(raw) == size and digest(raw) == binding['payload_sha256'], 'PAYLOAD_BINDING')
    payload = inputs.decode(raw)  # Exact canonical bytes and old structural bounds.
    mode = payload.get('mode') if operation == 'advance' else (payload.get('previous') or {}).get('mode')
    require(mode == 'BACKFILL' and payload['frozen']['account']['id'] == binding['account_id'], 'SYNTHETIC_SCOPE')
    return payload


def evidence(packet):
    return {'contract': OPTION, 'packet_sha256': digest(packet_bytes(packet)),
            'wire_bytes': len(packet_bytes(packet)), 'max_expanded_bytes': inputs.MAX_BYTES,
            'input_authority': 'FROZEN_PACKED_V2', 'recovery_allowed': False}
