"""Opt-in frozen input via production routes; self-authored synthetic data only."""
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_engine
from apps.api.core import database, digest
from apps.api.main import create_app
from tests.test_shadow_runtime import prepare_shadow, daily
from tests.test_shadow_receipt_cutoff import advance
from tests.test_portfolio_research import ok, post


def opt_in(client, f):
    f['config'] = {**f['config'], 'input_capture': 'FROZEN_V1'}
    f['strategy'] = ok(client, '/shadow-strategies', f['config'])
    if f['observation']:
        f['observation'] = ok(client, '/shadow-observations', {
            'strategy_version': f['strategy']['id'], 'snapshot_id': f['data']['id']})
    return f


def setup(client, app, monkeypatch):
    return opt_in(client, prepare_shadow(client, app, monkeypatch))


def table_counts(var):
    with database(var) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {name}').fetchone()[0]
                     for name in (inputs.BLOBS, inputs.BINDINGS, inputs.COMMITS))


def test_production_input_exact_bytes_concurrent_repeat_and_report(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    expected, consumed = [], []
    freeze, engine = inputs.freeze, shadow_engine.advance_shadow
    def frozen(*args):
        ref = freeze(*args)
        assert freeze(*args) == ref
        payload = args[-1]
        expected.append(inputs.encode(payload))
        payload['new_rows'][0]['close'] = '99999.00'
        return ref
    def compute(**payload):
        consumed.append(inputs.encode(payload))
        return engine(**payload)
    monkeypatch.setattr(inputs, 'freeze', frozen)
    monkeypatch.setattr(shadow_engine, 'advance_shadow', compute)
    first = daily(client, f, 62)
    assert first.status_code == 200, first.text
    f['clock'][0] += timedelta(seconds=1)
    with ThreadPoolExecutor(max_workers=2) as pool:
        result = list(pool.map(lambda _: advance(client, f, 63), range(2)))
    assert all(r.status_code == 200 for r in result), [r.text for r in result]
    assert result[0].json() == result[1].json()
    assert len(consumed) == 2 and consumed == expected
    assert table_counts(app.state.var_dir) == (2, 2, 2)
    value = result[0].json()
    assert value['decision_input_ref'].startswith('sdi_')
    assert value['result']['effective_forward_days'] == 0
    assert value['result']['live_authorized'] is False
    assert value['result']['canonical_fills']
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'],
        'period': 'DAILY', 'period_date': f['dates'][63]})
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    assert ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})['content']['effective_real_observation_days'] == 0


def test_legacy_no_tables_no_backfill_and_unsupported_modes(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    with database(app.state.var_dir) as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (inputs.BLOBS,)).fetchone()
    for mode in ('SUBPROCESS_SYNTHETIC', 'SESSION_SYNTHETIC'):
        response = post(client, '/shadow-strategies', {**f['config'], 'input_capture': 'FROZEN_V1', 'compute_mode': mode})
        assert response.status_code == (422 if mode == 'SUBPROCESS_SYNTHETIC' else 409)
        if mode == 'SESSION_SYNTHETIC':
            assert response.json()['error']['code'] == 'SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    result = daily(client, f, 62)
    assert result.status_code == 200 and 'decision_input_ref' not in result.json()
    rejected = post(client, '/shadow-strategies', {**f['config'], 'input_capture': 'FROZEN_V1'})
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'SHADOW_INPUT_NEW_ACCOUNT_REQUIRED'
    with database(app.state.var_dir) as c:
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (inputs.BLOBS,)).fetchone()


def test_missing_input_does_not_fall_back_to_live_payload(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    monkeypatch.setattr(inputs, 'freeze', lambda *args: 'sdi_missing')
    monkeypatch.setattr(shadow_engine, 'advance_shadow', lambda **kw: pytest.fail('must not compute'))
    for _ in range(2):
        response = daily(client, f, 62)
        assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_MISSING'
    assert table_counts(app.state.var_dir) == (0, 0, 0)


def test_completed_missing_reference_blocks_duplicate_next_day_and_health(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    first = daily(client, f, 62).json()
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (first['id'],)).fetchone()
        content = json.loads(row['content']);content['decision_input_ref'] = 'sdi_unknown'
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(content), row['id']))
    for index in (62, 63):
        response = daily(client, f, index)
        assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_MISSING'
    assert client.get('/api/v1/shadow-accounts/' + f['account']['id'] + '/health').status_code == 409
    assert table_counts(app.state.var_dir) == (1, 1, 1)


def test_same_http_key_replay_validates_frozen_record(client, app, monkeypatch, idem):
    f = setup(client, app, monkeypatch)
    body = {'strategy_version':f['strategy']['id'], 'trade_date':f['dates'][62]}
    first = client.post('/api/v1/shadow-runs', json=body, headers=idem)
    assert first.status_code == 200, first.text
    repeated = client.post('/api/v1/shadow-runs', json=body, headers=idem)
    assert repeated.status_code == 200 and repeated.json() == first.json()
    assert repeated.headers['X-Idempotent-Replay'] == 'true'
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (first.json()['id'],)).fetchone()
        content = json.loads(row['content']);content['decision_input_ref'] = 'sdi_unknown'
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(content), row['id']))
    rejected = client.post('/api/v1/shadow-runs', json=body, headers=idem)
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'SHADOW_INPUT_MISSING'
    assert client.get('/api/v1/daily-runs/' + row['id']).status_code == 409
    assert table_counts(app.state.var_dir) == (1, 1, 1)


@pytest.mark.parametrize('phase', ['reservation', 'publication'])
def test_transaction_fault_keeps_prior_state_and_retry_new_fence(client, app, monkeypatch, phase):
    f = setup(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    with database(app.state.var_dir) as c:
        prior = runtime.strategy(c, f['strategy']['id'])['state']
    with monkeypatch.context() as patch:
        if phase == 'reservation':
            event = runtime.event
            def faulty(c, account, kind, data):
                event(c, account, kind, data)
                if kind == 'RUN_RESERVED':raise OSError('synthetic reservation fault')
            patch.setattr(runtime, 'event', faulty)
        else:
            link = inputs.link
            def faulty(*args):
                link(*args)
                raise OSError('synthetic atomic publication fault')
            patch.setattr(inputs, 'link', faulty)
        assert daily(client, f, 63).status_code == 500
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] == prior
    assert table_counts(app.state.var_dir) == ((1, 1, 1) if phase == 'reservation' else (2, 2, 1))
    success = daily(client, f, 63)
    assert success.status_code == 200, success.text
    assert success.json()['fence'] == (1 if phase == 'reservation' else 2)
    assert table_counts(app.state.var_dir) == ((2, 2, 2) if phase == 'reservation' else (3, 3, 2))


def test_response_loss_after_atomic_commit_returns_same_result(client, app, monkeypatch, idem):
    f = setup(client, app, monkeypatch)
    body = {'strategy_version':f['strategy']['id'], 'trade_date':f['dates'][62]}
    with monkeypatch.context() as patch:
        def lost(*args):raise OSError('synthetic response lost after commit')
        patch.setattr(runtime, 'checkpoint_session', lost)
        assert client.post('/api/v1/shadow-runs', json=body, headers=idem).status_code == 500
    assert table_counts(app.state.var_dir) == (1, 1, 1)
    unknown = client.post('/api/v1/shadow-runs', json=body, headers=idem)
    assert unknown.status_code == 409 and unknown.json()['error']['code'] == 'REQUEST_OUTCOME_UNKNOWN'
    query = client.get('/api/v1/daily-runs', params={'strategy_version':f['strategy']['id']})
    assert query.status_code == 200 and query.json()['items'][0]['status'] == 'COMPLETED'
    response = daily(client, f, 62)
    assert response.status_code == 200 and response.json()['fence'] == 1
    assert table_counts(app.state.var_dir) == (1, 1, 1)


def test_existing_replay_export_preserves_its_numerical_only_scope(client, app, monkeypatch):
    from apps.api.paper_recovery_bundle import export_bundle, replay_bundle
    f = setup(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason':'synthetic export check'})
    packet = export_bundle(app.state.var_dir, f['strategy']['id'])
    result = replay_bundle(packet, expected_sha256=packet['bundle_sha256'])
    assert result['effective_real_observation_days'] == 0 and result['status'] == 'EXACT'
    assert 'NO_DATABASE_RESTORE_OR_PERMISSION_RESTORE' in packet['bundle']['limitations']
    # This existing format does not export the new immutable input tables.
    assert 'decision_input_ref' not in json.dumps(packet)
    assert table_counts(app.state.var_dir) == (2, 2, 2)


def test_gap_reconciliation_uses_frozen_input_and_never_replays_a_decision(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    skipped = daily(client, f, 65)
    assert skipped.status_code == 200, skipped.text
    manual = post(client, '/shadow-strategies/' + f['strategy']['id'] + '/recover',
                  {'through_date': f['dates'][64], 'reason': 'synthetic missing day'})
    assert manual.status_code == 200 and manual.json()['status'] == 'NO_MISSING_SESSIONS'
    runs = client.get('/api/v1/daily-runs', params={'strategy_version':f['strategy']['id']}).json()['items']
    gap = next(r for r in runs if r['trade_date'] == f['dates'][64])
    assert gap['status'] == 'RECONCILED_MISSING' and gap['input_operation'] == 'gap'
    assert gap['actual_decision_at'] is None and gap['decision_id'] is None
    assert gap['result']['effective_forward_days'] == 0 and gap['decision_input_ref'].startswith('sdi_')
    assert table_counts(app.state.var_dir) == (4, 4, 4)


@pytest.mark.parametrize('limit,value', [('MAX_BINDINGS', 0), ('MAX_STORED_BYTES', 1)])
def test_store_budget_exhaustion_rejects_before_reservation(client, app, monkeypatch, limit, value):
    f = setup(client, app, monkeypatch)
    monkeypatch.setattr(inputs, limit, value)
    response = daily(client, f, 62)
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_BUDGET'
    assert table_counts(app.state.var_dir) == (0, 0, 0)
    with database(app.state.var_dir) as c:
        assert not c.execute("SELECT 1 FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()


def test_schema_mismatch_never_auto_repairs_and_creation_rolls_back(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    with database(app.state.var_dir) as c:
        c.execute(f'CREATE TABLE {inputs.BLOBS}(unrelated TEXT)')
    response = post(client, '/shadow-strategies', {**f['config'], 'input_capture': 'FROZEN_V1'})
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_SCHEMA'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['active'] == 1
        assert not c.execute("SELECT 1 FROM sqlite_master WHERE name=?", (inputs.BINDINGS,)).fetchone()


def test_scope_immutable_content_and_bounded_encoding(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    result = daily(client, f, 62).json()
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (result['id'],)).fetchone()
        s = runtime.strategy(c, f['strategy']['id'])
        expected = inputs.scope(s, row, row['fence'])
        payload, envelope = inputs.read(c, result['decision_input_ref'], expected)
        wrong = [{}, {**expected, 'fence': True}] + [{**expected, key: 'other'} for key in ('account_id','strategy_id','run_id','operation')]
        for scope in wrong:
            with pytest.raises(HTTPException):inputs.read(c, result['decision_input_ref'], scope)
        with pytest.raises(sqlite3.IntegrityError, match='immutable'):
            c.execute(f'UPDATE {inputs.BLOBS} SET content=?', (b'bad',))
        assert inputs.encode(payload)
        # The original FROZEN_V1 advance shape had no explicit operation field.
        legacy = json.loads(row['content']);legacy.pop('input_operation')
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(legacy),row['id']))
    assert client.get('/api/v1/daily-runs/' + result['id']).status_code == 200
    deep = {};cursor = deep
    for _ in range(inputs.MAX_DEPTH + 1):cursor['x'] = {};cursor = cursor['x']
    for invalid in (deep, {'oversize': 'x' * inputs.MAX_BYTES}, [None] * inputs.MAX_NODES, {'x': float('nan')}):
        with pytest.raises(HTTPException):inputs.encode(invalid)


def test_wrong_result_cannot_bind_to_frozen_input(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    engine = shadow_engine.advance_shadow
    def forged(**payload):
        result = engine(**payload)
        result['business_date'] = f['dates'][63]
        result['state_sha256'] = digest({k:v for k,v in result.items() if k != 'state_sha256'})
        return result
    monkeypatch.setattr(shadow_engine, 'advance_shadow', forged)
    response = daily(client, f, 62)
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_RESULT'
    assert table_counts(app.state.var_dir) == (1, 1, 0)


def test_existing_permission_and_source_withdrawal_guards(client, app, monkeypatch):
    from tests import test_shadow_receipt_cutoff as receipt_helpers
    from tests.test_shadow_publication_sources import test_reused_independent_source_revoked_during_compute_blocks_commit
    original = receipt_helpers.prepare_shadow
    def captured(*args, **kwargs):return opt_in(args[0], original(*args, **kwargs))
    monkeypatch.setattr(receipt_helpers, 'prepare_shadow', captured)
    test_reused_independent_source_revoked_during_compute_blocks_commit(client, app, monkeypatch, 'source_restore', 'SOURCE_VERSION_CHANGED')
    assert table_counts(app.state.var_dir) == (2, 2, 1)
    client.headers['Authorization'] = 'Bearer ' + app.state.tokens['viewer']
    denied = post(client, '/shadow-strategies', {})
    assert denied.status_code == 403


def test_new_process_exit_retains_running_no_automatic_replay(tmp_path):
    root = tmp_path/'fresh-synthetic'
    marker = tmp_path/'reservation.json'
    command = [sys.executable, '-B', str(Path(__file__).resolve())]
    env = {**os.environ, 'ASHARE_VAR_DIR': str(tmp_path/'import-runtime'), 'PYTHONDONTWRITEBYTECODE':'1',
           'PYTHONPATH': str(Path(__file__).resolve().parents[1])}
    failed = subprocess.run(command + ['crash', str(root), str(marker)], env=env, capture_output=True, text=True, timeout=40)
    assert failed.returncode == 73, failed.stdout + failed.stderr
    verified = subprocess.run(command + ['verify', str(root), str(marker)], env=env, capture_output=True, text=True, timeout=30)
    assert verified.returncode == 0, verified.stdout + verified.stderr
    assert json.loads(verified.stdout) == {'status':'RUNNING','fence':1,'automatic_replay':False,'real_days':0}


if __name__ == '__main__':
    from datetime import datetime
    mode, directory, marker_path = sys.argv[1:]
    directory, marker = Path(directory), Path(marker_path)
    assert directory.parent == marker.parent and directory.name == 'fresh-synthetic'
    app = create_app(directory)
    with pytest.MonkeyPatch.context() as patch, TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        if mode == 'crash':
            f = setup(client, app, patch)
            def exit_before_compute(**payload):
                marker.write_text(json.dumps({'strategy':f['strategy']['id'],'day':f['dates'][62],
                    'next':f['dates'][63],'clock':f['clock'][0].isoformat()}))
                os._exit(73)
            patch.setattr(shadow_engine, 'advance_shadow', exit_before_compute)
            daily(client, f, 62)
            raise AssertionError('process should exit')
        saved = json.loads(marker.read_text())
        patch.setattr(runtime, 'clock', lambda: datetime.fromisoformat(saved['clock']))
        with database(directory) as c:
            row = c.execute("SELECT * FROM shadow_daily_runs WHERE status='RUNNING'").fetchone()
            s = runtime.strategy(c, saved['strategy'])
            inputs.verify_existing(c, s, row)
        value = runtime.advance(directory, saved['strategy'], saved['day'])
        assert value['status'] == 'RUNNING' and value['fence'] == 1
        with pytest.raises(HTTPException):runtime.advance(directory, saved['strategy'], saved['next'])
        assert table_counts(directory) == (1, 1, 0)
        print(json.dumps({'status':'RUNNING','fence':1,'automatic_replay':False,'real_days':0}))
