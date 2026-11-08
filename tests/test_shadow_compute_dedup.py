"""Self-authored synthetic inputs; real API -> supervisor -> worker -> ledger."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
import sys

import pytest
from fastapi import HTTPException
from apps.api import shadow_compute_dedup as dedup, shadow_compute_wire as wire
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_compute as compute, shadow_engine
from apps.api.core import digest, database
from tests.test_shadow_compute_wire import managed as base, counts
from tests import test_shadow_compute_wire as old_tests, test_shadow_parent_chain as parent_tests
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux synthetic deduplicated wire only')


def small(*, root=False):
    payload, binding = old_tests.small()
    previous = {'mode': 'BACKFILL', 'business_date': '2025-03-31',
                'accepted_rows': [{'self_authored': i} for i in range(100)], 'accepted_batches': []}
    previous['state_sha256'] = digest(previous)
    relation = {'contract': dedup.chain.OPTION, 'parent': None if root else {
        'account_id': binding['account_id'], 'strategy_id': binding['strategy_id'], 'run_id': 'prior',
        'fence': 1, 'trade_date': previous['business_date'], 'operation': 'advance',
        'input_ref': 'sdp2_' + '4' * 64, 'state_sha256': previous['state_sha256'],
        'result_sha256': digest(inputs.public_result(previous))}}
    payload = {'mode': 'BACKFILL', 'frozen': payload['frozen'], 'session_date': '2025-04-01',
               'server_decision_at': '2025-04-01T16:00:00+08:00', 'new_rows': [],
               'previous': None if root else previous,
               **{k: [] if root else copy.deepcopy(previous[k]) for k in dedup.ALIASES}}
    binding.update(compute_transport=dedup.OPTION, input_lineage=dedup.chain.OPTION,
                   parent_chain_sha256=digest(relation), session_date=payload['session_date'], payload_sha256=digest(payload))
    return payload, binding, relation


@pytest.mark.parametrize('field', sorted(dedup.BINDING_KEYS))
def test_bound_task_parent_date_and_contract(field):
    payload, binding, relation = small(); packet = dedup.pack(payload, binding, 'advance', relation=relation)
    assert inputs.encode(dedup.unpack(packet, binding, 'advance')) == inputs.encode(payload)
    assert dedup.evidence(packet)['compact_canonical_bytes'] < len(inputs.encode(payload))
    bad = {**binding, field: 2 if field == 'fence' else 'foreign'}
    with pytest.raises((ValueError, HTTPException)): dedup.unpack(packet, bad, 'advance')


@pytest.mark.parametrize('fault', ['alias', 'root', 'parent_state', 'parent_scope', 'parent_date', 'fields', 'version', 'expanded', 'corrupt', 'extra_block', 'missing_block', 'missing_parent'])
def test_incoherent_aliases_and_packet_damage_reject(fault):
    payload, binding, relation = small(); packet = dedup.pack(payload, binding, 'advance', relation=relation)
    if fault in ('alias', 'root', 'parent_state', 'parent_scope', 'parent_date', 'fields'):
        if fault == 'alias': payload['accepted_rows'][0]['self_authored'] = 999
        elif fault == 'root': relation['parent'] = None
        elif fault == 'parent_state': payload['previous']['accepted_rows'][0]['self_authored'] = 999
        elif fault == 'parent_scope': relation['parent']['account_id'] = 'foreign'
        elif fault == 'parent_date': relation['parent']['trade_date'] = payload['session_date']
        else: payload['arbitrary_ref'] = 'previous.anything'
        binding.update(payload_sha256=digest(payload), parent_chain_sha256=digest(relation))
        with pytest.raises((ValueError, HTTPException)): dedup.pack(payload, binding, 'advance', relation=relation)
        return
    if fault == 'version': packet['protocol'] = wire.PROTOCOL
    elif fault == 'expanded': packet['expanded_bytes'] = inputs.MAX_BYTES + 1
    elif fault == 'missing_parent': packet.pop('parent_chain')
    else:
        blocks = packet['body']['blocks']; key = next(iter(blocks))
        if fault == 'corrupt': blocks[key]['packed'] = wire.b64(b'bad stream')
        elif fault == 'extra_block': blocks['f' * 64] = copy.deepcopy(blocks[key])
        else: blocks.pop(key)
    with pytest.raises((ValueError, HTTPException)): dedup.unpack(packet, binding, 'advance')


@pytest.mark.parametrize('kind', ['bytes', 'nodes', 'depth'])
def test_compact_packet_cannot_expand_past_old_limits(kind, monkeypatch):
    payload, binding, relation = small()
    if kind == 'bytes': payload['previous']['accepted_rows'] = ['x' * 1100000]
    elif kind == 'nodes': payload['previous']['accepted_rows'] = [0] * 60000
    else:
        value = 0
        for _ in range(inputs.MAX_DEPTH): value = [value]
        payload['previous']['accepted_rows'] = value
    previous = payload['previous']; previous['state_sha256'] = digest({k: v for k, v in previous.items() if k != 'state_sha256'})
    relation['parent'].update(state_sha256=previous['state_sha256'], result_sha256=digest(inputs.public_result(previous)))
    payload.update({k: previous[k] for k in dedup.ALIASES})
    binding.update(payload_sha256=digest(payload), parent_chain_sha256=digest(relation))
    with pytest.raises((ValueError, HTTPException)): dedup.pack(payload, binding, 'advance', relation=relation)
    if kind == 'depth': return  # Already refused before compact encoding/compression.
    compact = {k: v for k, v in payload.items() if k not in dedup.ALIASES}
    compact_sha = digest(inputs.encode(compact))
    # Hostile but internally coherent compact packet under the old input limit.
    packet = {'protocol': dedup.PROTOCOL, 'binding_sha256': digest(binding), 'parent_chain': relation,
              'compact_sha256': compact_sha, 'expanded_bytes': inputs.MAX_BYTES,
              'body': wire.pack(compact, dedup.inner_binding(binding, compact_sha), 'advance')}
    with pytest.raises((ValueError, HTTPException)) as failure: dedup.unpack(packet, binding, 'advance')
    if kind == 'bytes': assert str(failure.value) == 'COMPUTE_DEDUP_EXPANSION'
    else: assert failure.value.detail['code'] == 'SHADOW_INPUT_BUDGET'


@pytest.fixture
def linked(base):
    client, app, f = base
    f['config'].update(compute_transport=dedup.OPTION, input_lineage=dedup.chain.OPTION)
    f['strategy'] = ok(client, '/shadow-strategies', f['config'])
    ok(client, '/shadow-observations', {'strategy_version': f['strategy']['id'], 'snapshot_id': f['data']['id']})
    return base


def test_actual_bytes_engine_ledger_concurrency_gap_and_report(linked, monkeypatch, tmp_path):
    client, app, f = linked; original = compute.execute; measurements = []
    def compare(operation, payload, binding, started, **kwargs):
        relation = kwargs['parent_relation']
        packet = dedup.pack(payload, binding, operation, relation=relation)
        assert inputs.encode(dedup.unpack(packet, binding, operation)) == inputs.encode(payload)
        with database(app.state.var_dir) as c:
            row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (binding['run_id'],)).fetchone()
            frozen, envelope = inputs.for_run(c, runtime.strategy(c, f['strategy']['id']), row, admission_var=app.state.var_dir)
            assert inputs.encode(frozen) == inputs.encode(payload) and envelope['parent_chain'] == relation
        expected = (shadow_engine.advance_shadow if operation == 'advance' else shadow_engine.recover_missing_session)(**payload)
        result, evidence = original(operation, payload, binding, started, **kwargs)
        assert inputs.encode(result) == inputs.encode(expected)
        assert evidence['protocol'] == dedup.PROTOCOL and evidence['pid'] != os.getpid()
        assert evidence['root_exited'] and not evidence['recovery_allowed']
        assert evidence['input_transport'] == dedup.evidence(packet)
        legacy = wire.pack(payload, dedup.inner_binding(binding, binding['payload_sha256']), operation)
        measurements.append({'operation': operation, **evidence['input_transport'], 'legacy_wire_bytes': wire.evidence(legacy)['wire_bytes']})
        return result, evidence
    monkeypatch.setattr(compute, 'execute', compare)
    first = daily(client, f, 62); assert first.status_code == 200, first.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: daily(client, f, 64), range(2)))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    assert replies[0].json() == replies[1].json() and counts(app) == (3, 3)
    assert [r['operation'] for r in measurements] == ['advance', 'gap', 'advance']
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][64]})
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    review = ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})
    assert review['content']['effective_real_observation_days'] == 0
    with database(app.state.var_dir) as c: runtime.check_history(c, f['account']['id'])
    (tmp_path / 'measurements.json').write_text(json.dumps(measurements, indent=2))


@pytest.mark.parametrize('phase', ['reservation', 'publication', 'response_loss', 'kill_before_go', 'withdrawal', 'pause_after_result'])
def test_atomic_failure_boundaries(linked, monkeypatch, tmp_path, phase):
    old_tests.test_atomic_commit_failures_never_grant_retry(linked, monkeypatch, phase, tmp_path)


@pytest.mark.parametrize('fault', ['account', 'ancestor_commit', 'ancestor_bytes'])
def test_persistent_ancestor_invalidity(linked, monkeypatch, fault):
    parent_tests.test_incoherent_persisted_ancestors_block_actual_api(linked, monkeypatch, fault)


def test_restart_reads_existing_parents_without_recovering_unknown(linked, tmp_path):
    # Normal close/reopen of COMPLETED parents, not unresolved-task recovery.
    parent_tests.test_actual_process_restart_rebuilds_persistent_parent(linked, tmp_path)


def test_unknown_running_new_process_cannot_adopt_or_retry(linked, monkeypatch, tmp_path):
    old_tests.test_actual_new_process_reads_commits_but_never_adopts_pending(linked, monkeypatch, tmp_path, False)


def test_default_modes_and_roles_remain_closed(linked):
    client, app, f = linked
    for extra in ({'input_lineage': 'OFF'}, {'compute_mode': 'SESSION_SYNTHETIC'}, {'input_capture': 'FROZEN_V1'}, {'input_capture': 'NONE'}):
        assert post(client, '/shadow-strategies', {**f['config'], **extra}).status_code == 422
    for role in ('viewer', 'researcher', 'library_worker', 'evaluator'):
        assert post(client, '/shadow-strategies', f['config'], app, role).status_code == 403
        assert post(client, '/shadow-runs', {'strategy_version': f['strategy']['id']}, app, role).status_code == 403
    old_config = {k:v for k,v in f['config'].items() if k not in ('compute_transport', 'input_lineage', 'compute_mode', 'input_capture')}
    model = runtime.StrategyInput(**old_config)
    assert model.compute_transport == 'JSON_V1' and model.input_lineage == 'OFF'
    assert counts(app) == (0, 0)
