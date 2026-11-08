"""Self-authored, pure-computation comparisons; no application authorization."""
import ast
import copy
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path[:0] = [str(ROOT), str(ROOT / 'tests')]
spec = importlib.util.spec_from_file_location('compact_previous_prototype', HERE / 'prototype.py')
p = importlib.util.module_from_spec(spec); spec.loader.exec_module(p)
from tests import test_shadow_engine as gold, test_shadow_action_timeline as timeline

SOURCE = 'a' * 64
DAYS = ['2025-01-06', '2025-01-07', '2025-01-08', '2025-01-09']


def scope(frozen, day, operation='advance', fence=1):
    return {'account_id': frozen['account']['id'], 'strategy_id': 'self-authored-strategy',
            'run_id': 'self-authored-' + day, 'fence': fence, 'operation': operation}


def payload(frozen, rows, day, previous=None, operation='advance'):
    base = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
            'accepted_batches': previous['accepted_batches'] if previous else [],
            'previous': previous, 'session_date': day}
    if operation == 'gap':
        return {**base, 'recovered_at': DAYS[-1] + 'T16:01:00+08:00'}
    return {**base, 'new_rows': [r for r in rows if (r['date'] <= day if previous is None else r['date'] == day)],
            'server_decision_at': day + 'T16:01:00+08:00', 'mode': 'BACKFILL'}


def original(args, operation):
    return (p.engine.advance_shadow(**args) if operation == 'advance' else p.engine.recover_missing_session(**args))


def case(frozen=None, rows=None):
    if frozen is None: frozen, rows = gold.fixture()
    previous = gold.step(frozen, rows, DAYS[0])
    raw = p.inputs.encode(previous)
    parent = p.describe(raw, scope(frozen, DAYS[0]), SOURCE)
    args = payload(frozen, rows, DAYS[1], previous)
    packet = p.build(args, scope(frozen, DAYS[1]), parent, SOURCE)
    expected = p.expectation(packet)
    reader = lambda descriptor: raw
    verifier = lambda binding, stage: binding == expected
    return frozen, rows, args, raw, parent, packet, expected, reader, verifier


def compare(frozen, rows, operations):
    previous = None; parent_scope = None; states = []; audit = {}
    for day, operation in zip(DAYS, operations):
        args = payload(frozen, rows, day, previous, operation)
        current = scope(frozen, day, operation)
        parent = p.describe(p.inputs.encode(previous), parent_scope, SOURCE) if previous else None
        packet = p.build(args, current, parent, SOURCE); expected = p.expectation(packet)
        oracle = original(copy.deepcopy(args), operation)
        result, receipt = p.execute(packet, expected, lambda d: audit[d['raw_sha256']], lambda b, stage: b == expected)
        assert p.inputs.encode(result) == p.inputs.encode(oracle)
        assert result['effective_forward_days'] == 0 and result['live_authorized'] is False
        assert receipt['persistent_commit'] is False and receipt['recovery_allowed'] is False
        raw = p.inputs.encode(result); audit[p.sha(raw)] = raw
        descriptor = p.describe(raw, current, SOURCE)
        assert p.restore_audit(descriptor, lambda d: audit[d['raw_sha256']],
            lambda b, stage: b == {'authority': p.AUTHORITY, 'parent': descriptor}) == raw
        if previous:
            assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger']
        states.append(result); previous = result; parent_scope = current
    return states


def test_projection_covers_current_engine_reads_and_source_drift(monkeypatch):
    keys = set()
    for relative in p.PINS:
        tree = ast.parse((ROOT / relative).read_text())
        for node in ast.walk(tree):
            if isinstance(node, ast.Subscript) and isinstance(node.value, ast.Name) and node.value.id == 'previous':
                assert isinstance(node.slice, ast.Constant); keys.add(node.slice.value)
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name) and node.func.value.id == 'previous' and node.func.attr == 'get':
                assert isinstance(node.args[0], ast.Constant); keys.add(node.args[0].value)
    assert keys <= p.PREVIOUS_KEYS | {'state_sha256'}
    p.code_check()
    monkeypatch.setitem(p.PINS, 'apps/api/shadow_engine.py', 'f' * 64)
    with pytest.raises(p.Rejected, match='ENGINE_SOURCE_CHANGED'): p.code_check()


@pytest.mark.parametrize('kind', ['normal', 'gap', 'exit', 'dividend', 'split', 'timeline', 'correction', 'cancel', 'flow', 'two_gaps', 'late'])
def test_daily_full_audit_and_engine_equivalence(kind):
    frozen, rows = gold.fixture(); operations = ['advance'] * 4
    if kind in ('dividend', 'split'):
        frozen, rows = gold.action_fixture('SPLIT' if kind == 'split' else 'CASH_DIVIDEND'); operations[-1] = 'gap'
    if kind in ('timeline', 'correction', 'cancel'):
        frozen, rows = timeline.setup()
        if kind != 'timeline': timeline.revision(frozen, '2025-01-07T14:30:00+08:00', status='CANCELLED' if kind == 'cancel' else 'ANNOUNCED')
    if kind in ('gap', 'exit'): operations[2] = 'gap'
    if kind == 'exit': frozen['exit_policy'] = {'id': 'hold2', 'version': 1, 'kind': 'MAX_HOLDING_SESSIONS', 'max_holding_sessions': 2}
    if kind == 'two_gaps': operations[1:3] = ['gap', 'gap']
    if kind == 'flow':
        _, _, flows, _ = gold.continuous_golden(); flow = copy.deepcopy(flows['flows'][0])
        flow['available_at'] = '2025-01-01T00:00:00+08:00'; frozen['flow_version']['flows'] = [flow]; operations[1:3] = ['gap', 'gap']
    if kind == 'late':
        for row in rows:
            if row['date'] == DAYS[1]: row['available_at'] = DAYS[1] + 'T17:00:00+08:00'
    states = compare(frozen, rows, operations); end = states[-1]
    if kind in ('normal', 'gap'):
        assert [(f['date'], f['quantity'], f['fee_cny']) for f in end['canonical_fills']] == [(DAYS[1], 500, '5.00'), (DAYS[3] if kind == 'gap' else DAYS[2], 500, '0.00')]
        assert end['reconciliation']['cash_cents'] == 0 and end['reconciliation']['quantities'] == {'SH.600000': 1000}
        assert end['evaluation']['final_nav_cny'] == '10000.00'
    if kind == 'gap':
        assert states[2]['account_state']['positions'][0]['sellable_qty'] == 500
        assert states[2]['valuation_checkpoints'][-1]['valuation_status'] == 'STALE'
    if kind == 'exit': assert end['report']['exit_state']['first_trigger_time'] == DAYS[3] + 'T16:01:00+08:00'
    if kind == 'dividend':
        assert states[2]['account_state']['receivable_cash_cents'] == 50000
        assert end['account_state']['cash_cents'] == states[2]['account_state']['cash_cents'] + 50000
    if kind == 'split': assert next(e for e in end['canonical_ledger'] if e['event_type'] == 'ACTION_SPLIT')['quantity_delta'] == 500
    if kind in ('timeline', 'correction'): assert [e['cash_delta_cents'] for e in end['canonical_ledger'] if e['event_type'] == 'ACTION_PAY'] == [100000 if kind == 'correction' else 50000]
    if kind == 'cancel': assert not any(e['event_type'].startswith('ACTION_') for e in end['canonical_ledger'])
    if kind == 'flow': assert states[1]['reconciliation']['cash_cents'] == 1500500
    if kind == 'late': assert not any(f['date'] == DAYS[1] for f in end['canonical_fills'])


@pytest.mark.parametrize('field', ['report', 'account_state', 'canonical_ledger', 'accepted_rows', 'valuation_checkpoints'])
def test_unused_and_used_audit_tampering_is_rejected_even_if_rehashed(field):
    *_, raw, parent, packet, expected, reader, verifier = case()
    bad = p.inputs.decode(raw); bad[field] = {'fabricated': True}; bad['state_sha256'] = p.digest({k:v for k,v in bad.items() if k != 'state_sha256'})
    with pytest.raises(p.Rejected, match='AUDIT_BYTES_CHANGED'):
        p.execute(packet, expected, lambda d: p.inputs.encode(bad), verifier)


@pytest.mark.parametrize('mutation', ['account', 'strategy', 'run', 'fence', 'parent_date', 'source', 'projection', 'legacy_contract', 'missing_parent'])
def test_binding_confusion_rejected(mutation):
    *_, packet, expected, reader, verifier = case(); value = p.inputs.decode(packet)
    if mutation in ('account', 'strategy', 'run'): value['scope'][mutation + '_id'] += '-wrong'
    elif mutation == 'fence': value['scope']['fence'] += 1
    elif mutation == 'parent_date': value['parent']['trade_date'] = DAYS[3]
    elif mutation == 'source': value['source_sha256'] = 'b'*64
    elif mutation == 'projection': value['input']['previous']['account_state'] = {'cash_cents': 1}
    elif mutation == 'legacy_contract': value['contract'] = 'FROZEN_UNIQUE_V1'
    else: value['parent'] = None
    changed = p.inputs.encode(value)
    with pytest.raises(p.Rejected): p.execute(changed, expected, reader, verifier)
    # Caller rehashing is not authenticated authority: the independent fixture still refuses.
    with pytest.raises(p.Rejected): p.execute(changed, p.expectation(changed), reader, verifier)


@pytest.mark.parametrize('stage', ['before_read', 'before_compute', 'after_compute'])
def test_withdrawal_and_pause_refuse_then_explicit_fixture_resume(stage):
    *_, packet, expected, reader, verifier = case()
    with pytest.raises(p.Rejected, match='SOURCE_NOT_VERIFIED'):
        p.execute(packet, expected, reader, lambda b, at: b == expected and at != stage)
    a, _ = p.execute(packet, expected, reader, verifier)
    b, _ = p.execute(packet, expected, reader, verifier)
    assert p.inputs.encode(a) == p.inputs.encode(b)  # Pure replay, no persistent retry authority.


def test_mutation_during_compute_and_concurrent_requests_are_isolated():
    *_, raw, parent, packet, expected, reader, verifier = case(); current = [raw]
    def checkpoint(stage):
        if stage == 'after_compute': current[0] = raw + b' '
    with pytest.raises(p.Rejected, match='AUDIT_BYTES_CHANGED'):
        p.execute(packet, expected, lambda d: current[0], verifier, checkpoint)
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: p.execute(packet, expected, reader, verifier), range(2)))
    assert p.inputs.encode(results[0][0]) == p.inputs.encode(results[1][0])
    assert results[0][1] == results[1][1]


@pytest.mark.parametrize('kind', ['skipped', 'missing_ex', 'late_revision', 'frozen_change', 'ledger_change'])
def test_original_error_histories_still_refused(kind):
    frozen, rows = gold.action_fixture() if kind == 'missing_ex' else timeline.setup() if kind == 'late_revision' else gold.fixture()
    if kind == 'late_revision': timeline.revision(frozen, '2025-01-09T14:00:00+08:00', cash='9')
    previous = None
    end = 3 if kind == 'late_revision' else 2 if kind == 'missing_ex' else 1
    for day in DAYS[:end]: previous = gold.step(frozen, rows, day, previous)
    if kind == 'frozen_change': frozen['policy']['slippage_bps'] = '5'
    if kind == 'ledger_change':
        previous['canonical_ledger'][0]['cash_delta_cents'] += 1
        previous['state_sha256'] = p.digest({k:v for k,v in previous.items() if k != 'state_sha256'})
    operation = 'gap' if kind == 'missing_ex' else 'advance'; day = DAYS[2] if kind == 'skipped' else DAYS[end]
    args = payload(frozen, rows, day, previous, operation); raw = p.inputs.encode(previous)
    parent = p.describe(raw, scope(frozen, DAYS[end-1]), SOURCE)
    packet = p.build(args, scope(frozen, day, operation), parent, SOURCE); expected = p.expectation(packet)
    with pytest.raises(HTTPException) as old: original(args, operation)
    with pytest.raises(HTTPException) as new: p.execute(packet, expected, lambda d: raw, lambda b, stage: b == expected)
    assert new.value.detail == old.value.detail


def test_budgets_missing_audit_and_malformed_full_state(monkeypatch):
    *_, raw, parent, packet, expected, reader, verifier = case()
    with pytest.raises(p.Rejected, match='READ_SIZE'): p.execute(packet, expected, lambda d: b'x'*(p.inputs.MAX_BYTES+1), verifier)
    with pytest.raises(p.Rejected, match='AUDIT_READER_REQUIRED'): p.execute(packet, expected, None, verifier)
    with pytest.raises(p.Rejected, match='SOURCE_NOT_VERIFIED'): p.execute(packet, expected, reader, None)
    with pytest.raises(HTTPException): p.inputs.decode(b'['*50 + b'0' + b']'*50)
    with pytest.raises(HTTPException): p.inputs.encode([0]*100001)
    with pytest.raises(p.Rejected, match='PARENT_FIELDS'): p.restore_audit({**parent, 'extra': True}, reader, verifier)
    bad = p.inputs.decode(raw); bad['state_sha256'] = 'f'*64
    with pytest.raises(p.Rejected, match='FULL_STATE_HASH'): p.project(p.inputs.encode(bad))
    monkeypatch.setattr(p, 'MAX_READ_BYTES', 1)
    with pytest.raises(p.Rejected, match='READ_BUDGET'): p.execute(packet, expected, reader, verifier)


def test_full_output_limit_not_relaxed(monkeypatch):
    *_, packet, expected, reader, verifier = case()
    monkeypatch.setattr(p.engine, 'advance_shadow', lambda **kwargs: {'oversize': 'x'*p.inputs.MAX_BYTES})
    with pytest.raises(HTTPException) as caught: p.execute(packet, expected, reader, verifier)
    assert caught.value.detail['code'] == 'SHADOW_INPUT_BUDGET'
    assert caught.value.detail['details'][0]['code'] == 'FROZEN_INPUT_BYTES_LIMIT'


@pytest.mark.parametrize('where', ['scope', 'parent'])
@pytest.mark.parametrize('bad', [True, 1.0, [], None])
def test_expected_fence_requires_integer_at_both_levels(where, bad):
    *_, packet, expected, reader, verifier = case()
    changed = copy.deepcopy(expected)
    target = changed['scope'] if where == 'scope' else changed['parent']['scope']
    target['fence'] = bad
    with pytest.raises((p.Rejected, HTTPException)):
        p.execute(packet, changed, reader, lambda b, stage: True)


def test_independent_process_audit_restore_and_pure_replay(tmp_path):
    frozen, rows = gold.fixture()
    previous = compare(frozen, rows, ['advance', 'advance', 'gap'])[-1]
    assert previous['account_state']['positions'][0]['sellable_qty'] == 500
    assert previous['account_state']['pending_orders'][0]['remaining_quantity'] == 500
    raw = p.inputs.encode(previous)
    parent = p.describe(raw, scope(frozen, DAYS[2], 'gap'), SOURCE)
    packet = p.build(payload(frozen, rows, DAYS[3], previous), scope(frozen, DAYS[3]), parent, SOURCE)
    expected = p.expectation(packet); reader = lambda d: raw; verifier = lambda b, stage: b == expected
    result, receipt = p.execute(packet, expected, reader, verifier)
    # Only newly self-authored tiny fixture, not a project/runtime backup.
    (tmp_path/'audit.json').write_bytes(raw); (tmp_path/'packet.json').write_bytes(packet)
    (tmp_path/'expected.json').write_text(json.dumps(expected))
    script = '''import importlib.util,json,sys
from pathlib import Path
s=importlib.util.spec_from_file_location('p',sys.argv[1]);p=importlib.util.module_from_spec(s);s.loader.exec_module(p)
d=Path(sys.argv[2]);raw=(d/'packet.json').read_bytes();e=json.loads((d/'expected.json').read_text())
reader=lambda parent:(d/'audit.json').read_bytes()
audit=p.restore_audit(e['parent'],reader,lambda b,stage:b=={'authority':p.AUTHORITY,'parent':e['parent']})
r,receipt=p.execute(raw,e,reader,lambda b,stage:b==e)
print(json.dumps({'result':p.sha(p.inputs.encode(r)),'audit':p.sha(audit),'receipt':receipt}))
'''
    completed = subprocess.run([sys.executable, '-B', '-c', script, str(HERE/'prototype.py'), str(tmp_path)],
                               env=os.environ.copy(), capture_output=True, text=True, timeout=30, check=True)
    observed = json.loads(completed.stdout)
    assert observed == {'result': p.sha(p.inputs.encode(result)), 'audit': p.sha(raw), 'receipt': receipt}
    assert observed['receipt']['recovery_allowed'] is False
