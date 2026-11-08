"""Independent SYNTHETIC computation experiment; no production registration.

An in-memory coordinator is the sole author of completed receipts. Its expected
scope/head are test authority, NOT application authentication or durability.
No files, credentials, API writes, recovery, or changes to FROZEN_V1/PACKED_V2.
"""
import copy
import hashlib
import json
import math
import threading
import time

VERSION = 'SYNTHETIC_SEGMENTED_COMPUTE_P0'
BLOCK = 64 * 1024
UNIQUE_BYTES = 2 * 1024 * 1024
LEGACY_BYTES = 2 * UNIQUE_BYTES  # fixed two-list aliases, not arbitrary pointers
RESULT_BYTES = UNIQUE_BYTES
NODES = 100_000
DEPTH = 48
SCALAR_BYTES = 8192
ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_BLOCKS = 4096
MAX_ANCESTORS = 64
READ_BYTES = 128 * 1024 * 1024
MAX_REFERENCES = 65536
SECONDS = 30
META_BYTES = 64 * 1024
ALIASES = ('accepted_rows', 'accepted_batches')
SCOPE_KEYS = {'account_id', 'strategy_id', 'run_id', 'fence', 'operation'}


class Rejected(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise Rejected(code)


def sha(value):
    return hashlib.sha256(value).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(',', ':'), allow_nan=False).encode()


def structure(value, limit=NODES):
    count = 0
    stack = [(value, 0)]
    while stack:
        x, depth = stack.pop(); count += 1
        require(count <= limit and depth <= DEPTH, 'STRUCTURE_BUDGET')
        if type(x) is dict:
            require(all(type(k) is str and len(k.encode()) <= 128 for k in x), 'KEY_TYPE')
            stack.extend((v, depth + 1) for v in x.values())
        elif type(x) is list:
            require(len(x) <= limit, 'STRUCTURE_BUDGET')
            stack.extend((v, depth + 1) for v in x)
        elif type(x) is str:
            require(len(x.encode()) <= SCALAR_BYTES, 'SCALAR_BUDGET')
        elif type(x) is float:
            require(math.isfinite(x), 'JSON_TYPE')
        else:
            require(type(x) in (int, bool, type(None)), 'JSON_TYPE')
            if type(x) is int:
                require(x.bit_length() <= 256, 'SCALAR_BUDGET')
    return count


def bounded(value, limit=UNIQUE_BYTES):
    structure(value)
    raw = canonical(value)
    require(len(raw) <= limit, 'BYTES_BUDGET')
    return raw


def scope_ok(value):
    require(type(value) is dict and set(value) == SCOPE_KEYS, 'SCOPE')
    require(type(value['fence']) is int and 0 < value['fence'] <= 2**31, 'SCOPE')
    require(value['operation'] in ('advance', 'gap'), 'SCOPE')
    require(all(type(value[k]) is str and 0 < len(value[k]) <= 128
                for k in ('account_id', 'strategy_id', 'run_id')), 'SCOPE')


def scope_key(scope):
    scope_ok(scope)
    return tuple(scope[k] for k in sorted(SCOPE_KEYS))


def stream(value, limit=LEGACY_BYTES):
    """Exact legacy JSON bytes in bounded pieces; engine internals still allocate."""
    structure(value, 2 * NODES)
    used = 0; buffer = bytearray()
    encoder = json.JSONEncoder(ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    for text in encoder.iterencode(value):
        raw = text.encode(); used += len(raw)
        require(used <= limit, 'EXPANDED_BUDGET')
        buffer.extend(raw)
        while len(buffer) >= BLOCK:
            yield bytes(buffer[:BLOCK]); del buffer[:BLOCK]
    if buffer:
        yield bytes(buffer)


def fingerprint(value, limit=LEGACY_BYTES):
    total = 0; digest = hashlib.sha256()
    for piece in stream(value, limit):
        digest.update(piece); total += len(piece)
    return digest.hexdigest(), total


class Budget:
    def __init__(self):
        self.read_bytes = self.references = 0
        self.started = time.monotonic()

    def consume(self, size=0, *, reference=False):
        self.read_bytes += size; self.references += int(reference)
        require(self.read_bytes <= READ_BYTES and self.references <= MAX_REFERENCES, 'READ_BUDGET')
        self.check_time()

    def check_time(self):
        require(time.monotonic() - self.started <= SECONDS, 'TIME_BUDGET')


def block_id(role, raw):
    return sha(VERSION.encode() + b'\0' + role.encode() + b'\0' + raw)


def write_part(role, value, staged):
    raw = bounded(value)
    parts = []
    for offset in range(0, len(raw), BLOCK):
        data = raw[offset:offset + BLOCK]; key = block_id(role, data)
        require(key not in staged or staged[key] == data, 'BLOCK_CONFLICT')
        staged[key] = data; parts.append(key)
    return {'role': role, 'bytes': len(raw), 'sha256': sha(raw), 'blocks': parts}


def read_part(role, descriptor, blocks, budget):
    require(type(descriptor) is dict and set(descriptor) == {'role', 'bytes', 'sha256', 'blocks'}, 'PART_SCHEMA')
    require(descriptor['role'] == role, 'ROLE')
    size = descriptor['bytes']; keys = descriptor['blocks']
    require(type(size) is int and 0 < size <= UNIQUE_BYTES and type(keys) is list and
            len(keys) == (size + BLOCK - 1) // BLOCK, 'PART_BUDGET')
    chunks = []
    for i, key in enumerate(keys):
        require(type(key) is str and len(key) == 64 and key in blocks, 'MISSING_BLOCK')
        raw = blocks[key]
        expected = BLOCK if i < len(keys) - 1 else size - i * BLOCK
        require(type(raw) is bytes and len(raw) == expected, 'BLOCK_LENGTH')
        budget.consume(len(raw), reference=True)
        require(block_id(role, raw) == key, 'BLOCK_DIGEST')
        chunks.append(raw)
    raw = b''.join(chunks)
    require(sha(raw) == descriptor['sha256'], 'PART_DIGEST')
    try:
        value = json.loads(raw)
        require(bounded(value) == raw, 'NONCANONICAL')
    except (UnicodeError, ValueError, RecursionError) as exc:
        if isinstance(exc, Rejected):
            raise
        raise Rejected('JSON') from exc
    return value


def write_state(state, staged):
    # Fixed two levels. No user-defined pointers or recursive reference grammar.
    require(type(state) is dict and state.get('synthetic') is True and
            type(state.get('effective_forward_days')) is int and state['effective_forward_days'] == 0 and
            state.get('live_authorized') is False, 'SYNTHETIC_ONLY')
    bounded(state, RESULT_BYTES)
    parts = {key: write_part('state.' + key, value, staged)
             for key, value in state.items() if key != 'report'}
    report = state['report']
    require(report is None or type(report) is dict, 'REPORT')
    parts['report'] = None if report is None else {
        key: write_part('state.report.' + key, value, staged) for key, value in report.items()}
    bounded(parts, META_BYTES)
    return parts


def read_state(parts, blocks, budget):
    require(type(parts) is dict and 'report' in parts and len(parts) <= 64, 'STATE_SCHEMA')
    report = parts['report']
    require(report is None or type(report) is dict and len(report) <= 64, 'REPORT')
    def size(descriptor):
        require(type(descriptor) is dict and type(descriptor.get('bytes')) is int and
                0 < descriptor['bytes'] <= RESULT_BYTES, 'PART_BUDGET')
        return descriptor['bytes']
    def object_size(values):
        require(all(type(key) is str and len(key.encode()) <= 128 for key in values), 'KEY_TYPE')
        return 2 + max(0, len(values) - 1) + sum(len(canonical(k)) + 1 + n for k, n in values.items())
    sizes = {key: size(value) for key, value in parts.items() if key != 'report'}
    sizes['report'] = 4 if report is None else object_size({key: size(value) for key, value in report.items()})
    require(object_size(sizes) <= RESULT_BYTES, 'STATE_BUDGET')  # before fetching/decoding any block
    state = {key: read_part('state.' + key, value, blocks, budget)
             for key, value in parts.items() if key != 'report'}
    state['report'] = None if report is None else {
        key: read_part('state.report.' + key, value, blocks, budget) for key, value in report.items()}
    bounded(state, RESULT_BYTES)
    require(state.get('synthetic') is True and type(state.get('effective_forward_days')) is int and
            state['effective_forward_days'] == 0 and state.get('live_authorized') is False, 'SYNTHETIC_ONLY')
    require(state.get('state_sha256') == sha(canonical({k: v for k, v in state.items() if k != 'state_sha256'})), 'STATE_DIGEST')
    return state


def view(request, previous, blocks, budget):
    require(type(request) is dict and set(request) == {'version', 'production_eligible', 'scope',
            'parent', 'frozen', 'new_rows', 'session_date', 'observed_at'}, 'REQUEST_SCHEMA')
    require(request['version'] == VERSION and request['production_eligible'] is False, 'VERSION')
    bounded(request, META_BYTES); scope_ok(request['scope'])
    frozen = read_part('frozen', request['frozen'], blocks, budget)
    incoming = read_part('new_rows', request['new_rows'], blocks, budget)
    require(type(incoming) is list and frozen['account']['id'] == request['scope']['account_id'], 'ACCOUNT')
    require(frozen['model']['input']['synthetic'] is True, 'SYNTHETIC_ONLY')
    payload = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
               'accepted_batches': previous['accepted_batches'] if previous else [],
               'previous': previous, 'session_date': request['session_date']}
    if request['scope']['operation'] == 'advance':
        payload.update(new_rows=incoming, server_decision_at=request['observed_at'], mode='BACKFILL')
    else:
        require(previous is not None and incoming == [], 'GAP')
        payload['recovered_at'] = request['observed_at']
    unique = {**payload, 'previous': None if previous is None else {k: v for k, v in previous.items() if k not in ALIASES}}
    unique_raw = bounded(unique)
    legacy_sha, expanded = fingerprint(payload)
    budget.consume(expanded)  # count full legacy audit hashing, including aliases
    return payload, {'unique_bytes': len(unique_raw), 'expanded_bytes': expanded,
                     'unique_nodes': structure(unique), 'expanded_nodes': structure(payload, 2 * NODES),
                     'legacy_sha256': legacy_sha}


class Coordinator:
    """Ephemeral single owner. Publication is atomic in one Python lock only."""
    def __init__(self):
        self._state = {'blocks': {}, 'receipts': {}, 'bindings': {}, 'heads': {}}
        self.lock = threading.RLock()

    @property
    def blocks(self): return self._state['blocks']

    @property
    def receipts(self): return self._state['receipts']

    @property
    def bindings(self): return self._state['bindings']

    @property
    def heads(self): return self._state['heads']

    def prepare(self, *, scope, parent, frozen, new_rows, session_date, observed_at):
        scope_ok(scope); staged = {}
        request = {'version': VERSION, 'production_eligible': False, 'scope': copy.deepcopy(scope),
                   'parent': parent, 'frozen': write_part('frozen', frozen, staged),
                   'new_rows': write_part('new_rows', new_rows, staged),
                   'session_date': session_date, 'observed_at': observed_at}
        bounded(request, META_BYTES)
        return request, staged

    def _chain(self, head, account, strategy, budget):
        chain = []; seen = set()
        while head is not None:
            require(type(head) is str and head not in seen and len(chain) < MAX_ANCESTORS, 'ANCESTOR_LIMIT_OR_CYCLE')
            seen.add(head); require(head in self.receipts, 'MISSING_ANCESTOR')
            raw = self.receipts[head]; budget.consume(len(raw), reference=True)
            require(type(raw) is bytes and len(raw) <= META_BYTES and sha(raw) == head, 'RECEIPT_DIGEST')
            receipt = json.loads(raw)
            require(type(receipt) is dict and set(receipt) == {'request', 'input', 'result', 'result_sha256'}, 'RECEIPT_SCHEMA')
            require(bounded(receipt, META_BYTES) == raw, 'RECEIPT_CANONICAL')
            request = receipt['request']; scope_ok(request['scope'])
            require(request['scope']['account_id'] == account and request['scope']['strategy_id'] == strategy, 'ANCESTOR_SCOPE')
            require(self.bindings.get(scope_key(request['scope'])) == head, 'ANCESTOR_BINDING')
            chain.append(receipt); head = request['parent']
        previous = payload = None
        for receipt in reversed(chain):
            payload, facts = view(receipt['request'], previous, self.blocks, budget)
            require(facts == receipt['input'], 'ANCESTOR_INPUT')
            current = read_state(receipt['result'], self.blocks, budget)
            require(sha(canonical(current)) == receipt['result_sha256'] and
                    current['business_date'] == receipt['request']['session_date'] and
                    current['frozen_sha256'] == sha(canonical(payload['frozen'])), 'ANCESTOR_RESULT')
            previous = current
        budget.check_time()
        return previous, len(chain), payload

    def execute(self, candidate, *, expected_scope, expected_parent, expected_legacy_sha256, fault=None):
        # Freeze the wire bytes on entry. The caller cannot mutate the checked
        # request or transport blocks while computation runs.
        request, incoming = candidate
        request = json.loads(bounded(request, META_BYTES))
        require(type(incoming) is dict and len(incoming) <= MAX_BLOCKS, 'TRANSPORT')
        require(all(type(v) is bytes and len(v) <= BLOCK for v in incoming.values()), 'TRANSPORT')
        require(sum(map(len, incoming.values())) <= UNIQUE_BYTES, 'TRANSPORT_BUDGET')
        incoming = dict(incoming)
        scope_ok(expected_scope); scope_ok(request['scope'])
        require(request['scope'] == expected_scope and request['parent'] == expected_parent, 'EXPECTED_SCOPE_OR_PARENT')
        require(type(expected_legacy_sha256) is str and len(expected_legacy_sha256) == 64, 'EXPECTED_DIGEST')
        budget = Budget(); key = scope_key(expected_scope)
        owner = (expected_scope['account_id'], expected_scope['strategy_id'])
        with self.lock:
            if key in self.bindings:
                ref = self.bindings[key]
                previous, _, _ = self._chain(ref, *owner, budget)
                receipt = json.loads(self.receipts[ref])
                require(receipt['request'] == request and receipt['input']['legacy_sha256'] == expected_legacy_sha256, 'DUPLICATE_CONFLICT')
                return copy.deepcopy(previous), ref, {**receipt['input'], 'duplicate': True, 'read_bytes': budget.read_bytes}
            require(self.heads.get(owner) == expected_parent, 'STALE_HEAD')
            previous, length, _ = self._chain(expected_parent, *owner, budget)
            require(length < MAX_ANCESTORS, 'ANCESTOR_LIMIT_OR_CYCLE')
            combined = dict(self.blocks)
            for ref, raw in incoming.items():
                require(ref not in combined or combined[ref] == raw, 'BLOCK_CONFLICT')
                combined[ref] = raw
            payload, facts = view(request, previous, combined, budget)
            require(facts['legacy_sha256'] == expected_legacy_sha256, 'EXPECTED_DIGEST')
            used = set(request['frozen']['blocks'] + request['new_rows']['blocks'])
            require(set(incoming) == used, 'EXTRA_TRANSPORT')
            if fault:
                fault('after_validation')
            from apps.api.shadow_engine import advance_shadow, recover_missing_session
            fn = advance_shadow if expected_scope['operation'] == 'advance' else recover_missing_session
            result = fn(**payload); budget.consume()
            staged = dict(incoming); result_parts = write_state(result, staged)
            receipt = {'request': request, 'input': facts, 'result': result_parts, 'result_sha256': sha(canonical(result))}
            raw_receipt = bounded(receipt, META_BYTES); ref = sha(raw_receipt)
            blocks = dict(self.blocks)
            for part, data in staged.items():
                require(part not in blocks or blocks[part] == data, 'BLOCK_CONFLICT')
                blocks[part] = data
            total = sum(map(len, blocks.values())) + sum(map(len, self.receipts.values())) + len(raw_receipt)
            require(len(blocks) <= MAX_BLOCKS and total <= ARCHIVE_BYTES, 'ARCHIVE_BUDGET')
            if fault:
                fault('before_publish')
            budget.check_time()  # including serialization/charging and test hook
            # No user callback, await or persistence inside publication.
            self._state = {'blocks': blocks, 'receipts': {**self.receipts, ref: raw_receipt},
                           'bindings': {**self.bindings, key: ref}, 'heads': {**self.heads, owner: ref}}
            if fault:
                fault('after_publish')  # lost response: identical request may read its receipt
            return copy.deepcopy(result), ref, {**facts, 'duplicate': False, 'archive_bytes': total,
                                              'blocks': len(blocks), 'ancestors': length,
                                              'read_bytes': budget.read_bytes}

    def audit(self, ref, *, expected_scope, expected_legacy_sha256):
        """Stream exact old call bytes after independently revalidating its chain."""
        with self.lock:
            scope_ok(expected_scope); budget = Budget()
            result, _, payload = self._chain(ref, expected_scope['account_id'], expected_scope['strategy_id'], budget)
            receipt = json.loads(self.receipts[ref]); request = receipt['request']
            require(request['scope'] == expected_scope, 'SCOPE')
            facts = receipt['input']
            require(facts['legacy_sha256'] == expected_legacy_sha256, 'EXPECTED_DIGEST')
            # The returned view is private; its referenced bytes/objects came
            # from verified snapshots, not mutable caller dictionaries.
            def checked_stream():
                for part in stream(payload):
                    budget.consume(len(part))
                    yield part
                budget.check_time()
            return checked_stream(), copy.deepcopy(result), facts
