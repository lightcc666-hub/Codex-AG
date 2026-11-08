"""Isolated candidate-result bridge. Never application authentication or recovery.

All parents are explicitly CANDIDATE identities even if a separate reference
database happens to have committed them. No successful receipt proves a commit.
"""
import copy
import importlib.util
from pathlib import Path
import sys

HERE = Path(__file__).resolve().parent
PREVIOUS = HERE.parent/'compact-previous-prototype-20261108/prototype.py'
SEGMENTS = HERE.parent/'segmented-result-prototype-20261108'
sys.path.insert(0, str(SEGMENTS))
import codec as w
import reference_store as store
spec = importlib.util.spec_from_file_location('bridge_compact', PREVIOUS)
compact = importlib.util.module_from_spec(spec); spec.loader.exec_module(compact)

CONTRACT = 'ISOLATED_SEGMENTED_PREVIOUS_BRIDGE_V1'
AUTHORITY = 'SELF_AUTHORED_GOLDEN_NOT_AUTHENTICATION'
KIND = 'CANDIDATE_RESULT_NOT_COMMIT_PROOF'
MAX_WORK_BYTES = 16*1024*1024
PINS = {
    PREVIOUS: '221289beeb7403e05a3de4ff38e8e1e6b0a7fc658696db0adab20a1bce637898',
    SEGMENTS/'codec.py': 'f1678cb66c6d220c43b0a2b186c15ca9141d487daa5c22cba1dda6dc838ae261',
    SEGMENTS/'reference_store.py': 'a75d4f4774c65c5df428985631f2ea70b562baab636a6e3da673276fe4f5031c',
}


def code_check():
    compact.code_check()
    w.require(all(w.sha(p.read_bytes()) == sha for p, sha in PINS.items()), 'BRIDGE_DEPENDENCY_CHANGED')


class Budget:
    """Logical bytes, not Python heap/cumulative serialization allocation.

    Input + two (manifest, wire, reconstructed raw) reads + output manifest,
    wire and raw. Fixed frame/tree/depth limits and external memory monitoring
    are separate. Callback code is trusted test code, not a memory sandbox.
    """
    def __init__(self): self.bytes = 0

    def reserve(self, size):
        w.require(type(size) is int and size >= 0 and self.bytes+size <= MAX_WORK_BYTES, 'BRIDGE_WORK_BUDGET')
        self.bytes += size


def projection(value):
    w.require(compact.REQUIRED_PREVIOUS <= value.keys(), 'PREVIOUS_FIELDS')
    w.require(all(type(value[k]) is list for k in ('accepted_rows', 'accepted_batches',
        'canonical_ledger', 'canonical_fills', 'valuation_checkpoints', 'risk_observations')), 'PREVIOUS_LISTS')
    projected = {k: copy.deepcopy(value[k]) for k in compact.PREVIOUS_KEYS if k in value}
    projected['state_sha256'] = w.digest(projected)
    w.old.encode(projected)  # Existing 2MiB/tree/depth cap remains.
    return projected


def descriptor(manifest, value, binding):
    w.manifest_check(manifest, binding); w.result_check(value, binding)
    candidate = store.receipt(binding, manifest, value)
    return {'kind': KIND, 'binding': copy.deepcopy(binding), 'manifest_sha256': w.sha(manifest),
        'candidate_receipt_sha256': candidate['commit_sha256'],
        'full_state_sha256': value['state_sha256']}


def descriptor_check(parent):
    w.require(type(parent) is dict and set(parent) == {'kind', 'binding', 'manifest_sha256',
        'candidate_receipt_sha256', 'full_state_sha256'}, 'PARENT_FIELDS')
    w.require(parent['kind'] == KIND, 'NO_COMMIT_AUTHORITY')
    w.check_binding(parent['binding'])
    w.require(all(w.is_sha(parent[k]) for k in ('manifest_sha256', 'candidate_receipt_sha256', 'full_state_sha256')), 'PARENT_DIGEST')


def read_parent(parent, reader, budget):
    descriptor_check(parent)
    w.require(callable(reader), 'READER_REQUIRED')
    manifest = reader(copy.deepcopy(parent), 'manifest', None, w.MAX_MANIFEST)
    w.require(type(manifest) is bytes and 0 < len(manifest) <= w.MAX_MANIFEST, 'MANIFEST_READ_SIZE')
    budget.reserve(len(manifest))
    w.require(w.sha(manifest) == parent['manifest_sha256'], 'PARENT_MANIFEST_CHANGED')
    m = w.manifest_check(manifest, parent['binding'])
    # Reserve all declared wire + reconstruction bytes BEFORE requesting frames.
    budget.reserve(2*m['total_bytes'] + len(m['segments'])*w.HEADER.size)
    def frames():
        for i, part in enumerate(m['segments']):
            limit = w.HEADER.size+part['bytes']
            frame = reader(copy.deepcopy(parent), 'frame', i, limit)
            w.require(type(frame) is bytes and len(frame) == limit, 'FRAME_READ_SIZE')
            yield frame
    raw, value = w.reconstruct(manifest, frames(), parent['binding'])
    w.require(w.old.encode(descriptor(manifest, value, parent['binding'])) == w.old.encode(parent), 'PARENT_COMPLETE_BINDING')
    return raw, value


def context_check(packet):
    w.require(type(packet) is dict and set(packet) == {'contract', 'authority', 'scope', 'parent',
        'source_sha256', 'owner_sha256', 'input', 'production_eligible'}, 'PACKET_FIELDS')
    w.require(packet['contract'] == CONTRACT and packet['authority'] == AUTHORITY
        and packet['production_eligible'] is False, 'BRIDGE_CONTRACT')
    scope = packet['scope']; compact.scope_check(scope)
    parent = packet['parent']; descriptor_check(parent); prior = parent['binding']
    w.require(all(w.is_sha(packet[k]) for k in ('source_sha256','owner_sha256')), 'CONTEXT_SHA')
    body = packet['input']; operation = scope['operation']
    w.require(type(body) is dict and set(body) == {'frozen', 'previous', 'session_date'} | (
        {'new_rows', 'server_decision_at', 'mode'} if operation == 'advance' else {'recovered_at'}), 'INPUT_FIELDS')
    w.require(scope['account_id'] == prior['account_id'] == body['frozen']['account']['id']
        and scope['strategy_id'] == prior['strategy_id'] and scope['run_id'] != prior['run_id']
        and scope['fence'] >= prior['fence'], 'PARENT_SCOPE')
    w.require(packet['source_sha256'] == prior['source_sha256']
        and packet['owner_sha256'] == prior['owner_sha256'], 'PARENT_CONTROL')
    w.require(w.digest(body['frozen']) == prior['frozen_sha256'], 'PARENT_FROZEN')
    axis = body['frozen']['session_dates']; day = body['session_date']
    w.require(type(axis) is list and prior['trade_date'] in axis, 'PARENT_AXIS')
    index = axis.index(prior['trade_date'])
    w.require(type(day) is str and axis[index+1:index+2] == [day] and day > prior['trade_date'], 'PARENT_NEXT_SESSION')
    w.require((body.get('mode') if operation == 'advance' else body['previous']['mode']) == 'BACKFILL', 'MODE')


def build(body, scope, parent_manifest, parent_frames, parent_binding, source_sha, owner_sha):
    """Pure fixture constructor. Executor independently rereads the full parent."""
    code_check()
    _, value = w.reconstruct(parent_manifest, parent_frames, parent_binding)
    w.require(type(body) is dict and 'previous' not in body, 'CALLER_PREVIOUS_NOT_ALLOWED')
    packet = {'contract': CONTRACT, 'authority': AUTHORITY, 'scope': copy.deepcopy(scope),
        'parent': descriptor(parent_manifest, value, parent_binding), 'source_sha256': source_sha,
        'owner_sha256': owner_sha, 'input': {**copy.deepcopy(body), 'previous': projection(value)},
        'production_eligible': False}
    context_check(packet)
    return w.old.encode(packet)


def expected_binding(raw, golden_sha):
    """Self-authored expectation only; not worker authentication."""
    packet = w.old.decode(raw); context_check(packet)
    return {**packet['scope'], 'trade_date': packet['input']['session_date'], 'input_sha256': w.sha(raw),
        'frozen_sha256': w.digest(packet['input']['frozen']), 'source_sha256': packet['source_sha256'],
        'owner_sha256': packet['owner_sha256'], 'parent_commit_sha256': packet['parent']['candidate_receipt_sha256'],
        'result_sha256': golden_sha}


def verify(verifier, expected, stage):
    w.require(callable(verifier) and verifier(copy.deepcopy(expected), stage) is True, 'SOURCE_NOT_VERIFIED')


def execute(raw, expected, reader, verifier, checkpoint=lambda stage: None):
    code_check(); budget = Budget(); budget.reserve(len(raw))
    packet = w.old.decode(raw); context_check(packet); w.check_binding(expected)
    w.require(w.old.encode(expected_binding(raw, expected['result_sha256'])) == w.old.encode(expected), 'EXPECTED_BINDING')
    verify(verifier, expected, 'before_read')
    original, full = read_parent(packet['parent'], reader, budget)
    projected = projection(full)
    w.require(w.old.encode(projected) == w.old.encode(packet['input']['previous']), 'PROJECTION_CHANGED')
    body = {**packet['input'], 'previous': projected, 'accepted_rows': projected['accepted_rows'],
        'accepted_batches': projected['accepted_batches']}
    checkpoint('before_compute'); verify(verifier, expected, 'before_compute')
    value = (w.shadow_engine.advance_shadow(**body) if expected['operation'] == 'advance'
        else w.shadow_engine.recover_missing_session(**body))
    # Bound and reserve each output raw/wire chunk BEFORE allocating packed frames.
    for part in w.encoded_parts(value): budget.reserve(2*len(part)+w.HEADER.size)
    manifest, frames = w.pack(value, expected); budget.reserve(len(manifest))
    checkpoint('after_compute')
    again, _ = read_parent(packet['parent'], reader, budget)
    w.require(again == original, 'PARENT_CHANGED_DURING_COMPUTE')
    verify(verifier, expected, 'after_compute'); code_check()
    receipt = {'contract': CONTRACT, 'authority': AUTHORITY, 'parent_kind': KIND,
        'input_sha256': w.sha(raw), 'parent_result_sha256': w.sha(original),
        'full_previous_state_sha256': full['state_sha256'], 'projection_state_sha256': projected['state_sha256'],
        'parent_candidate_receipt_sha256': packet['parent']['candidate_receipt_sha256'],
        'result_sha256': expected['result_sha256'], 'manifest_sha256': w.sha(manifest),
        'logical_work_bytes': budget.bytes, 'persistent_commit': False, 'recovery_allowed': False,
        'production_eligible': False, 'real_forward_days': 0}
    w.require(len(w.old.encode(receipt)) <= 4096, 'RECEIPT_SIZE')
    return manifest, frames, receipt
