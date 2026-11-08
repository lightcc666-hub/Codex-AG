"""Independent experimental OUTPUT protocol; not registered by the application.

Old input/result limits are untouched. This NEW contract permits <=24 bounded
128KiB segments (<=3MiB total) with exact complete canonical audit reconstruction.
The known expected result digest is a self-authored golden, NOT worker identity.
"""
import copy
from datetime import date
import hashlib
import json
from pathlib import Path
import struct
import sys

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from apps.api import shadow_inputs as old, shadow_engine
from apps.api.core import digest
from apps.api.shadow_admission import require_synthetic_result

CONTRACT = 'ISOLATED_SEGMENTED_RESULT_V1'
PART_BYTES = 128 * 1024
MAX_PARTS = 24
MAX_RAW_BYTES = PART_BYTES * MAX_PARTS
MAX_MANIFEST = 16 * 1024
MAX_NODES = old.MAX_NODES
MAX_DEPTH = old.MAX_DEPTH
MAX_SCALAR = PART_BYTES
HEADER = struct.Struct('!8s32sHII32s')
MAGIC = b'SEGRES1\x00'
MAX_WIRE_BYTES = MAX_RAW_BYTES + MAX_PARTS * HEADER.size
BINDING_KEYS = {'account_id','strategy_id','run_id','fence','operation','trade_date',
    'input_sha256','frozen_sha256','source_sha256','owner_sha256','parent_commit_sha256','result_sha256'}


class Rejected(ValueError): pass


def require(ok, code):
    if not ok: raise Rejected(code)


def sha(raw): return hashlib.sha256(raw).hexdigest()


def is_sha(x): return type(x) is str and len(x) == 64 and all(c in '0123456789abcdef' for c in x)


def check_binding(binding):
    require(type(binding) is dict and set(binding) == BINDING_KEYS, 'BINDING_FIELDS')
    old.validate_scope({k:binding[k] for k in ('account_id','strategy_id','run_id','fence','operation')})
    require(binding['fence'] <= 2**31 and all(len(binding[k]) <= 128 for k in ('account_id','strategy_id','run_id')), 'BINDING_BOUNDS')
    require(type(binding['trade_date']) is str and str(date.fromisoformat(binding['trade_date'])) == binding['trade_date'], 'BINDING_DATE')
    require(all(is_sha(binding[k]) for k in ('input_sha256','frozen_sha256','source_sha256','owner_sha256','result_sha256')), 'BINDING_SHA')
    require(binding['parent_commit_sha256'] is None or is_sha(binding['parent_commit_sha256']), 'PARENT_SHA')


def bounded(value):
    count = 0
    def walk(x, depth=0):
        nonlocal count
        count += 1
        require(count <= MAX_NODES and depth <= MAX_DEPTH, 'TREE_BUDGET')
        if type(x) is dict:
            for k,v in x.items():
                require(type(k) is str and len(k) <= 256, 'KEY_BOUNDS'); walk(v, depth+1)
        elif type(x) is list:
            for v in x: walk(v, depth+1)
        elif type(x) is str:
            require(len(x) <= MAX_SCALAR and len(x.encode('utf-8')) <= MAX_SCALAR, 'SCALAR_BUDGET')
        elif type(x) is int:
            require(-(2**63) <= x < 2**63, 'INTEGER_BUDGET')
        else: require(x is None or type(x) in (float,bool), 'JSON_TYPE')
    walk(value)


def encoded_parts(value):
    """Bound traversal, then stream canonical bytes into fixed-size parts."""
    bounded(value); buffer = bytearray(); total = 0
    encoder = json.JSONEncoder(ensure_ascii=False,sort_keys=True,separators=(',', ':'),allow_nan=False)
    for token in encoder.iterencode(value):
        piece = token.encode('utf-8'); total += len(piece)
        require(total <= MAX_RAW_BYTES, 'RAW_BUDGET')
        buffer.extend(piece)
        while len(buffer) >= PART_BYTES:
            yield bytes(buffer[:PART_BYTES]); del buffer[:PART_BYTES]
    if buffer: yield bytes(buffer)


def canonical(value): return b''.join(encoded_parts(value))


def decode(raw):
    require(type(raw) is bytes and 0 < len(raw) <= MAX_RAW_BYTES, 'RAW_BUDGET')
    try: value = json.loads(raw)
    except (ValueError,RecursionError,UnicodeDecodeError) as exc: raise Rejected('JSON_DECODE') from exc
    require(canonical(value) == raw, 'NONCANONICAL_JSON')
    return value


def result_check(value, binding):
    require(type(value) is dict, 'RESULT_OBJECT')
    require_synthetic_result(value)
    require(value.get('schema_version') == shadow_engine.VERSION and value.get('mode') == 'BACKFILL'
        and type(value.get('effective_forward_days')) is int and value['effective_forward_days'] == 0
        and value.get('business_date') == binding['trade_date']
        and value.get('frozen_sha256') == binding['frozen_sha256']
        and value.get('observation_state') == ('OBSERVED' if binding['operation']=='advance' else 'MISSING_SESSION_RECONCILED_NO_DECISION')
        and value.get('reconciliation',{}).get('status') == 'EXACT', 'RESULT_BINDING')
    require(value.get('state_sha256') == digest({k:v for k,v in value.items() if k!='state_sha256'}), 'RESULT_STATE_SHA')
    ledger = value.get('canonical_ledger')
    require(type(ledger) is list and 0 < len(ledger) <= 2048, 'LEDGER_BOUNDS')
    ids = []
    for event in ledger:
        require(type(event) is dict and type(event.get('event_id')) is str and 0 < len(event['event_id']) <= 256, 'LEDGER_EVENT')
        require(len(old.encode(event)) <= 65536, 'LEDGER_EVENT_BOUNDS'); ids.append(event['event_id'])
    require(len(ids) == len(set(ids)), 'LEDGER_DUPLICATE')
    return ledger


def pack(value, binding):
    check_binding(binding)
    parts = list(encoded_parts(value)); require(0 < len(parts) <= MAX_PARTS, 'PART_COUNT')
    result_check(value, binding)
    raw_sha = hashlib.sha256()
    for part in parts: raw_sha.update(part)
    require(raw_sha.hexdigest() == binding['result_sha256'], 'GOLDEN_RESULT_SHA')
    manifest = {'contract':CONTRACT, 'authority':'SELF_AUTHORED_GOLDEN_NOT_AUTHENTICATION',
        'binding':copy.deepcopy(binding), 'part_bytes':PART_BYTES, 'total_bytes':sum(map(len,parts)),
        'segments':[{'ordinal':i,'offset':i*PART_BYTES,'bytes':len(part),'sha256':sha(part)} for i,part in enumerate(parts)],
        'real_forward_days':0,'production_eligible':False}
    body = old.encode(manifest); require(len(body) <= MAX_MANIFEST, 'MANIFEST_BUDGET'); key = bytes.fromhex(sha(body))
    frames = [HEADER.pack(MAGIC,key,i,i*PART_BYTES,len(part),hashlib.sha256(part).digest())+part for i,part in enumerate(parts)]
    return body, tuple(frames)


def manifest_check(body, expected):
    check_binding(expected)
    require(type(body) is bytes and 0 < len(body) <= MAX_MANIFEST, 'MANIFEST_BUDGET')
    m = old.decode(body)
    require(type(m) is dict and set(m)=={'contract','authority','binding','part_bytes','total_bytes','segments','real_forward_days','production_eligible'}, 'MANIFEST_FIELDS')
    check_binding(m['binding'])
    require(m['contract']==CONTRACT and m['authority']=='SELF_AUTHORED_GOLDEN_NOT_AUTHENTICATION'
        and old.encode(m['binding'])==old.encode(expected) and type(m['part_bytes']) is int and m['part_bytes']==PART_BYTES
        and type(m['real_forward_days']) is int and m['real_forward_days']==0 and m['production_eligible'] is False, 'MANIFEST_BINDING')
    require(type(m['total_bytes']) is int and 0 < m['total_bytes'] <= MAX_RAW_BYTES, 'TOTAL_BUDGET')
    segments = m['segments']; require(type(segments) is list and 0<len(segments)<=MAX_PARTS, 'PART_COUNT')
    size = 0
    for i,s in enumerate(segments):
        require(type(s) is dict and set(s)=={'ordinal','offset','bytes','sha256'}, 'SEGMENT_FIELDS')
        require(all(type(s[k]) is int for k in ('ordinal','offset','bytes')) and s['ordinal']==i and s['offset']==size
            and 0 < s['bytes'] <= PART_BYTES and (i==len(segments)-1 or s['bytes']==PART_BYTES)
            and is_sha(s['sha256']), 'SEGMENT_LAYOUT')
        size += s['bytes']; require(size <= MAX_RAW_BYTES, 'TOTAL_BUDGET')
    require(size==m['total_bytes'], 'TOTAL_SIZE')
    return m


def reconstruct(body, frames, expected):
    m = manifest_check(body, expected); parts = []; received = 0; raw_total = 0
    key = bytes.fromhex(sha(body)); descriptions = m['segments']
    for i,frame in enumerate(frames):
        require(i < len(descriptions) and i < MAX_PARTS, 'EXTRA_SEGMENT')
        require(type(frame) is bytes and HEADER.size < len(frame) <= HEADER.size+PART_BYTES, 'FRAME_BUDGET')
        received += len(frame); require(received <= MAX_WIRE_BYTES, 'WIRE_BUDGET')
        magic,identity,ordinal,offset,length,digest_bytes = HEADER.unpack_from(frame)
        s = descriptions[i]
        require(magic==MAGIC and identity==key and ordinal==i and offset==s['offset'] and length==s['bytes']
            and len(frame)==HEADER.size+length and digest_bytes.hex()==s['sha256'], 'FRAME_BINDING')
        part = frame[HEADER.size:]; raw_total += len(part); require(raw_total<=MAX_RAW_BYTES,'TOTAL_BUDGET')
        require(sha(part)==s['sha256'], 'PART_SHA'); parts.append(part)
    require(len(parts)==len(descriptions) and raw_total==m['total_bytes'], 'MISSING_SEGMENT')
    raw = b''.join(parts); require(sha(raw)==expected['result_sha256'], 'RESULT_SHA')
    value = decode(raw); result_check(value, expected)
    return raw,value
