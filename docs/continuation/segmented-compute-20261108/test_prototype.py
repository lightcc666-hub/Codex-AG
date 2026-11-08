import copy
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent))
import prototype as p
from apps.api.shadow_engine import advance_shadow, recover_missing_session
from tests.test_shadow_engine import fixture


def call(coordinator, frozen, rows, day, previous=None, parent=None, operation='advance', run=None):
    scope = {'account_id': frozen['account']['id'], 'strategy_id': 'prototype-strategy',
             'run_id': run or 'run-' + day, 'fence': 1, 'operation': operation}
    incoming = [] if operation == 'gap' else [r for r in rows if r['date'] <= day] if previous is None else [r for r in rows if r['date'] == day]
    payload = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
               'accepted_batches': previous['accepted_batches'] if previous else [], 'previous': previous, 'session_date': day}
    if operation == 'advance':
        payload.update(new_rows=incoming, server_decision_at=day + 'T16:01:00+08:00', mode='BACKFILL')
    else:
        payload['recovered_at'] = day + 'T16:01:00+08:00'
    candidate = coordinator.prepare(scope=scope, parent=parent, frozen=frozen, new_rows=incoming,
                                    session_date=day, observed_at=day + 'T16:01:00+08:00')
    expected = {'expected_scope': scope, 'expected_parent': parent,
                'expected_legacy_sha256': p.sha(p.canonical(payload))}
    return candidate, expected, payload


@pytest.mark.parametrize('middle', ['advance', 'gap'])
def test_full_result_and_exact_stream_reconstruction(middle):
    coordinator = p.Coordinator(); frozen, rows = fixture(); previous = head = None
    for day in ('2025-01-06', '2025-01-07', '2025-01-08'):
        op = middle if day.endswith('07') else 'advance'
        candidate, expected, payload = call(coordinator, frozen, rows, day, previous, head, op)
        fn = advance_shadow if op == 'advance' else recover_missing_session
        golden = fn(**copy.deepcopy(payload)); result, head, facts = coordinator.execute(candidate, **expected)
        assert p.canonical(golden) == p.canonical(result)
        stream, audit_result, audit_facts = coordinator.audit(head, expected_scope=expected['expected_scope'],
            expected_legacy_sha256=expected['expected_legacy_sha256'])
        assert b''.join(stream) == p.canonical(payload) and audit_result == result
        assert result['effective_forward_days'] == 0 and facts['unique_bytes'] <= p.UNIQUE_BYTES
        assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger'] if previous else True
        previous = result


@pytest.mark.parametrize('field,value', [('account_id', 'other'), ('strategy_id', 'other'),
                                       ('run_id', 'other'), ('fence', True), ('fence', 1.0), ('operation', 'gap')])
def test_external_scope_mismatch_or_type(field, value):
    coordinator = p.Coordinator(); frozen, rows = fixture()
    candidate, expected, _ = call(coordinator, frozen, rows, '2025-01-06')
    candidate[0]['scope'][field] = value
    with pytest.raises(p.Rejected): coordinator.execute(candidate, **expected)
    assert coordinator.receipts == {} and coordinator.blocks == {}


@pytest.mark.parametrize('mutation', ['missing', 'changed', 'receipt', 'binding'])
def test_invalid_ancestor_is_rechecked_each_call(mutation):
    coordinator = p.Coordinator(); frozen, rows = fixture()
    c, e, _ = call(coordinator, frozen, rows, '2025-01-06'); previous, head, _ = coordinator.execute(c, **e)
    second, expected, _ = call(coordinator, frozen, rows, '2025-01-07', previous, head)
    if mutation == 'missing': coordinator.receipts.pop(head)
    elif mutation == 'receipt': coordinator.receipts[head] += b' '
    elif mutation == 'binding': coordinator.bindings.clear()
    else:
        key = next(iter(coordinator.blocks)); raw = coordinator.blocks[key]
        coordinator.blocks[key] = bytes([raw[0] ^ 1]) + raw[1:]
    before = coordinator._state.copy()
    with pytest.raises(p.Rejected): coordinator.execute(second, **expected)
    assert coordinator._state == before


@pytest.mark.parametrize('mutation', ['role', 'extra', 'order', 'length', 'missing', 'noncanonical'])
def test_typed_chunks_reject_confusion_and_corruption(mutation):
    blocks = {}; descriptor = p.write_part('rows', ['self-authored-' + str(i) for i in range(12000)], blocks)
    if mutation == 'role': descriptor['role'] = 'batches'
    elif mutation == 'extra': descriptor['extra'] = True
    elif mutation == 'order': descriptor['blocks'][0:2] = reversed(descriptor['blocks'][0:2])
    elif mutation == 'length': descriptor['bytes'] += 1
    elif mutation == 'missing': blocks.pop(descriptor['blocks'][0])
    else:
        raw = b'{"a":1,"a":1}'; key = p.block_id('rows', raw)
        blocks = {key: raw}; descriptor = {'role': 'rows', 'bytes': len(raw), 'sha256': p.sha(raw), 'blocks': [key]}
    with pytest.raises(p.Rejected): p.read_part('rows', descriptor, blocks, p.Budget())


@pytest.mark.parametrize('stage', ['after_validation', 'before_publish'])
def test_failure_has_no_partial_publication(stage):
    coordinator = p.Coordinator(); frozen, rows = fixture(); candidate, expected, _ = call(coordinator, frozen, rows, '2025-01-06')
    def fault(at):
        if at == stage: raise RuntimeError('self-authored injected failure')
    initial = coordinator._state
    with pytest.raises(RuntimeError): coordinator.execute(candidate, **expected, fault=fault)
    assert coordinator._state is initial
    result, _, _ = coordinator.execute(candidate, **expected)
    assert result['effective_forward_days'] == 0 and len(coordinator.receipts) == 1


def test_lost_response_concurrent_duplicate_and_conflict():
    coordinator = p.Coordinator(); frozen, rows = fixture(); candidate, expected, _ = call(coordinator, frozen, rows, '2025-01-06')
    def lost(at):
        if at == 'after_publish': raise RuntimeError('response lost after commit')
    with pytest.raises(RuntimeError): coordinator.execute(candidate, **expected, fault=lost)
    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(lambda _: coordinator.execute(candidate, **expected), range(2)))
    assert values[0][0:2] == values[1][0:2] and all(x[2]['duplicate'] for x in values)
    assert len(coordinator.receipts) == 1
    wrong = copy.deepcopy(candidate); wrong[0]['observed_at'] = '2025-01-06T16:02:00+08:00'
    with pytest.raises(p.Rejected, match='DUPLICATE_CONFLICT'): coordinator.execute(wrong, **expected)
    c, e, _ = call(coordinator, frozen, rows, '2025-01-06', run='competing-root')
    with pytest.raises(p.Rejected, match='STALE_HEAD'): coordinator.execute(c, **e)


def test_caller_mutation_after_verification_cannot_change_computation():
    coordinator = p.Coordinator(); frozen, rows = fixture(); candidate, expected, payload = call(coordinator, frozen, rows, '2025-01-06')
    def mutate(at):
        if at == 'after_validation':
            candidate[0]['session_date'] = '2099-01-01'; candidate[1].clear()
    result, _, _ = coordinator.execute(candidate, **expected, fault=mutate)
    assert result == advance_shadow(**payload)


def test_new_owner_cannot_resume_unknown_parent_or_import_receipt():
    first = p.Coordinator(); frozen, rows = fixture(); c, e, _ = call(first, frozen, rows, '2025-01-06')
    previous, head, _ = first.execute(c, **e); second = p.Coordinator()
    c, e, _ = call(second, frozen, rows, '2025-01-07', previous, head)
    with pytest.raises(p.Rejected, match='STALE_HEAD'): second.execute(c, **e)
    assert second.receipts == {}


@pytest.mark.parametrize('limit', ['READ_BYTES', 'MAX_REFERENCES', 'ARCHIVE_BYTES', 'MAX_ANCESTORS', 'UNIQUE_BYTES', 'SECONDS'])
def test_budget_failure_leaves_original_head(monkeypatch, limit):
    coordinator = p.Coordinator(); frozen, rows = fixture(); c, e, _ = call(coordinator, frozen, rows, '2025-01-06')
    previous, head, _ = coordinator.execute(c, **e)
    c, e, _ = call(coordinator, frozen, rows, '2025-01-07', previous, head)
    initial = coordinator._state
    monkeypatch.setattr(p, limit, 0)
    with pytest.raises(p.Rejected): coordinator.execute(c, **e)
    assert coordinator._state is initial


def test_unknown_engine_failure_cannot_be_parent():
    coordinator = p.Coordinator(); frozen, rows = fixture(); c, e, _ = call(coordinator, frozen, rows, '2025-01-07')
    with pytest.raises(HTTPException): coordinator.execute(c, **e)
    assert coordinator.receipts == {} and coordinator.heads == {}


def test_chunk_and_scalar_boundaries():
    data = {'text': 'x' * p.SCALAR_BYTES}; assert p.bounded(data)
    data['text'] += 'x'
    with pytest.raises(p.Rejected, match='SCALAR_BUDGET'): p.bounded(data)
    blocks = {}; value = ['self-authored' for _ in range(12000)]
    desc = p.write_part('rows', value, blocks)
    assert max(map(len, blocks.values())) == p.BLOCK
    assert p.read_part('rows', desc, blocks, p.Budget()) == value


def test_postprocessing_timeout_does_not_publish(monkeypatch):
    coordinator = p.Coordinator(); frozen, rows = fixture(); c, e, _ = call(coordinator, frozen, rows, '2025-01-06')
    original = coordinator._state; after_deadline = p.time.monotonic() + p.SECONDS + 1
    def timeout(at):
        if at == 'before_publish': monkeypatch.setattr(p.time, 'monotonic', lambda: after_deadline)
    with pytest.raises(p.Rejected, match='TIME_BUDGET'): coordinator.execute(c, **e, fault=timeout)
    assert coordinator._state is original


def test_delayed_audit_stream_keeps_deadline(monkeypatch):
    coordinator = p.Coordinator(); frozen, rows = fixture(); c, e, _ = call(coordinator, frozen, rows, '2025-01-06')
    result, ref, _ = coordinator.execute(c, **e)
    stream, _, _ = coordinator.audit(ref, expected_scope=e['expected_scope'], expected_legacy_sha256=e['expected_legacy_sha256'])
    after_deadline = p.time.monotonic() + p.SECONDS + 1
    monkeypatch.setattr(p.time, 'monotonic', lambda: after_deadline)
    with pytest.raises(p.Rejected, match='TIME_BUDGET'): next(stream)
    assert len(coordinator.receipts) == 1


def test_aggregate_state_budget_precedes_block_materialization():
    class NoRead(dict):
        def __getitem__(self, key): pytest.fail('must reject aggregate size before reading blocks')
    fake = {'bytes': p.RESULT_BYTES, 'role': 'state.a', 'sha256': '0' * 64, 'blocks': ['0' * 64]}
    with pytest.raises(p.Rejected, match='STATE_BUDGET'):
        p.read_state({'a': fake, 'b': fake, 'report': None}, NoRead(), p.Budget())
