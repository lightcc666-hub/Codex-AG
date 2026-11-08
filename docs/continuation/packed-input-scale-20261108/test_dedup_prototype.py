"""Isolated format proofs; never register this prototype as an application mode."""
import copy
import hashlib
import json
from pathlib import Path
import sys

import pytest
from fastapi import HTTPException

sys.path.insert(0, str(Path(__file__).resolve().parent))
from dedup_prototype import canonical, pack_for_measurement, restore, Rejected
from apps.api.core import digest
from apps.api import shadow_inputs as inputs
from apps.api.shadow_engine import advance_shadow, recover_missing_session
from tests.test_shadow_engine import fixture, step


def example(operation='advance', initial=False):
    frozen, rows = fixture(); previous = None if initial else step(frozen, rows, '2025-01-06')
    day = '2025-01-06' if initial else '2025-01-07'
    payload = {'frozen': frozen, 'accepted_rows': previous['accepted_rows'] if previous else [],
               'accepted_batches': previous['accepted_batches'] if previous else [],
               'previous': previous, 'session_date': day}
    if operation == 'advance':
        payload.update(new_rows=[r for r in rows if r['date'] <= day] if initial else [r for r in rows if r['date'] == day],
                       server_decision_at=day + 'T16:01:00+08:00', mode='BACKFILL')
    else:
        payload['recovered_at'] = '2025-01-09T16:01:00+08:00'
    scope = {'account_id': frozen['account']['id'], 'strategy_id': 'isolated-fixture',
             'run_id': 'isolated-call', 'fence': 1, 'operation': operation}
    return payload, scope


@pytest.mark.parametrize('operation,initial', [('advance', True), ('advance', False), ('gap', False)])
def test_exact_bytes_and_actual_engine_equivalence(operation, initial):
    payload, scope = example(operation, initial); raw = inputs.encode(payload)
    encoded = pack_for_measurement(payload, scope)
    restored = restore(encoded, scope, hashlib.sha256(raw).hexdigest())
    assert inputs.encode(restored) == raw and inputs.encode(payload) == raw
    fn = advance_shadow if operation == 'advance' else recover_missing_session
    before = fn(**payload); after = fn(**restored)
    assert before == after and before['effective_forward_days'] == 0
    if not initial:
        restored['accepted_rows'][0]['close'] = '100'
        assert restored['previous']['accepted_rows'][0]['close'] != '100'


@pytest.mark.parametrize('field,value', [('account_id', 'other'), ('strategy_id', 'other'),
                                      ('run_id', 'other'), ('fence', 2), ('operation', 'gap')])
def test_wrong_external_scope_rejected(field, value):
    payload, scope = example(); encoded = pack_for_measurement(payload, scope)
    with pytest.raises(Rejected, match='SCOPE'):
        restore(encoded, {**scope, field: value}, digest(payload))


@pytest.mark.parametrize('fence', [True, 1.0])
def test_transmitted_scope_does_not_use_python_numeric_equality(fence):
    payload, scope = example(); value = json.loads(pack_for_measurement(payload, scope))
    value['scope']['fence'] = fence
    with pytest.raises(HTTPException) as caught:
        restore(canonical(value), scope, digest(payload))
    assert caught.value.detail['code'] == 'SHADOW_INPUT_SCOPE'


@pytest.mark.parametrize('scope_value', [None, [], 'fence'])
def test_malformed_transmitted_scope_is_rejected(scope_value):
    payload, scope = example(); value = json.loads(pack_for_measurement(payload, scope))
    value['scope'] = scope_value
    with pytest.raises(Rejected, match='SCOPE_TYPE'):
        restore(canonical(value), scope, digest(payload))


@pytest.mark.parametrize('mutation', ['body', 'reference', 'length', 'digest', 'version'])
def test_tampering_and_unknown_references_rejected(mutation):
    payload, scope = example(); value = json.loads(pack_for_measurement(payload, scope))
    if mutation == 'body': value['body']['previous']['canonical_ledger'][0]['cash_delta_cents'] += 1
    elif mutation == 'reference': value['aliases'] = ['previous.previous']
    elif mutation == 'length': value['expanded_bytes'] -= 1
    elif mutation == 'digest': value['full_sha256'] = '0' * 64
    else: value['version'] = 'PRODUCTION_READY'
    with pytest.raises((Rejected, HTTPException)):
        restore(canonical(value), scope, digest(payload))


def test_unequal_siblings_cannot_be_deduplicated():
    payload, scope = example(); payload = copy.deepcopy(payload)
    payload['accepted_rows'] = copy.deepcopy(payload['accepted_rows'])
    payload['accepted_rows'][0]['close'] = '999'
    with pytest.raises(Rejected, match='UNEQUAL_ALIAS'):
        pack_for_measurement(payload, scope)


def test_small_representation_does_not_bypass_expansion_limit():
    payload, scope = example(); payload = copy.deepcopy(payload)
    payload['accepted_rows'][0]['padding'] = 'x' * 600000
    payload['accepted_batches'][0]['padding'] = 'y' * 600000
    for key in ('accepted_rows', 'accepted_batches'):
        payload['previous'][key] = copy.deepcopy(payload[key])
    encoded = pack_for_measurement(payload, scope)
    assert len(encoded) < inputs.MAX_BYTES < len(canonical(payload))
    with pytest.raises(Rejected, match='EXPANSION_LIMIT'):
        restore(encoded, scope, digest(payload))
    value = json.loads(encoded); value['expanded_bytes'] = inputs.MAX_BYTES
    with pytest.raises(Rejected, match='PROJECTED_EXPANSION'):
        restore(canonical(value), scope, digest(payload))
