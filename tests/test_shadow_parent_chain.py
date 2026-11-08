"""Opt-in persistent parents, actual managed synthetic API/worker and SQLite."""
import copy
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException
from apps.api import shadow_parent_chain as chain, shadow_inputs as inputs, shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime, shadow_compute as compute
from apps.api.core import database, digest
from tests import test_shadow_compute_wire as wire_tests
from tests.test_shadow_compute_wire import managed as base, counts
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux synthetic parent chain only')


@pytest.fixture
def linked(base):
    client, app, f = base
    f['config']['input_lineage'] = chain.OPTION
    f['strategy'] = ok(client, '/shadow-strategies', f['config'])
    ok(client, '/shadow-observations', {'strategy_version': f['strategy']['id'], 'snapshot_id': f['data']['id']})
    return base


def test_actual_gap_worker_rebuild_commits_and_report(linked, monkeypatch, tmp_path):
    wire_tests.test_actual_api_worker_gap_concurrent_duplicate_and_report(linked, monkeypatch, tmp_path)
    client, app, f = linked
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id'])
        rows = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        previous = None; evidence = []
        for row in rows:
            payload, envelope = inputs.for_run(c, s, row)
            relation = envelope['parent_chain']; assert relation['contract'] == chain.OPTION
            if previous is None: assert relation['parent'] is None
            else:
                p = relation['parent']; data = json.loads(previous['content'])
                assert (p['run_id'], p['fence'], p['trade_date'], p['input_ref']) == (previous['id'], previous['fence'], previous['trade_date'], data['decision_input_ref'])
                assert p['result_sha256'] == digest(inputs.public_result(payload['previous'])) == digest(data['result'])
                assert p['state_sha256'] == payload['previous']['state_sha256']
                assert payload['accepted_rows'] == payload['previous']['accepted_rows']
            evidence.append({'date': row['trade_date'], 'status': row['status'], 'parent': relation})
            previous = row
    (tmp_path / 'parent-chain.json').write_text(json.dumps(evidence, indent=2))


def pending(linked, monkeypatch):
    client, app, f = linked
    assert daily(client, f, 62).status_code == 200
    # A committed gap is a real parent; the pending normal day is never adopted.
    recovered = post(client, '/shadow-strategies/' + f['strategy']['id'] + '/recover',
                     {'through_date': f['dates'][63], 'reason': 'self-authored missing synthetic session'})
    assert recovered.status_code == 200, recovered.text
    original = compute.execute
    def interrupted(operation, payload, binding, started, **kwargs):
        def bound(evidence): started(evidence); os.kill(evidence['pid'], signal.SIGKILL)
        return original(operation, payload, binding, bound, **kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(compute, 'execute', interrupted)
        result = daily(client, f, 64); assert result.status_code == 409, result.text
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC LIMIT 1').fetchone()
        assert row['status'] == 'RUNNING'
        return dict(row)


@pytest.mark.parametrize('fault', ['account', 'strategy', 'fence', 'date', 'cycle', 'skip_parent', 'missing_contract', 'ancestor_commit', 'ancestor_bytes'])
def test_incoherent_persisted_ancestors_block_actual_api(linked, monkeypatch, fault):
    client, app, f = linked; row = pending(linked, monkeypatch)
    before = counts(app)
    # Only this fresh synthetic test DB is deliberately corrupted. Immutable
    # triggers are restored exactly; this is not malicious-local-writer safety.
    with database(app.state.var_dir) as c:
        if fault == 'ancestor_commit':
            root = c.execute('SELECT id FROM shadow_daily_runs ORDER BY trade_date LIMIT 1').fetchone()[0]
            trigger = packed.COMMITS + '_no_delete'; c.execute('DROP TRIGGER ' + trigger)
            c.execute(f'DELETE FROM {packed.COMMITS} WHERE run_id=?', (root,)); c.execute(packed.DDL[trigger])
        elif fault == 'ancestor_bytes':
            root = c.execute('SELECT content FROM shadow_daily_runs ORDER BY trade_date LIMIT 1').fetchone()[0]
            ref = json.loads(root)['decision_input_ref']
            recipe = c.execute(f'SELECT r.content FROM {packed.BINDINGS} b JOIN {packed.RECIPES} r ON r.account=b.account AND r.sha=b.recipe_sha WHERE b.ref=?', (ref,)).fetchone()[0]
            key = packed.codec.REF.unpack_from(recipe, packed.codec.HEADER.size)[0].hex()
            trigger = packed.CHUNKS + '_no_update'; c.execute('DROP TRIGGER ' + trigger)
            c.execute(f'UPDATE {packed.CHUNKS} SET packed=? WHERE account=? AND sha=?', (b'corrupt', f['account']['id'], key)); c.execute(packed.DDL[trigger])
        else:
            data = json.loads(row['content']); old = data['decision_input_ref']
            envelope = json.loads(c.execute(f'SELECT envelope FROM {packed.BINDINGS} WHERE ref=?', (old,)).fetchone()[0])
            relation = envelope['parent_chain']; parent = relation['parent']
            if fault == 'account': parent['account_id'] = 'foreign'
            elif fault == 'strategy': parent['strategy_id'] = 'foreign'
            elif fault == 'fence': parent['fence'] += 1
            elif fault == 'date': parent['trade_date'] = f['dates'][62]
            elif fault == 'cycle': parent['run_id'] = row['id']
            elif fault == 'skip_parent': relation['parent'] = None
            else: envelope.pop('parent_chain')
            raw = inputs.encode(envelope); new = packed.PREFIX + digest(raw)
            trigger = packed.BINDINGS + '_no_update'; c.execute('DROP TRIGGER ' + trigger)
            c.execute(f'UPDATE {packed.BINDINGS} SET ref=?,envelope=? WHERE ref=?', (new, raw, old)); c.execute(packed.DDL[trigger])
            data['decision_input_ref'] = new
            c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(data), row['id']))
    read = client.get('/api/v1/daily-runs/' + row['id'])
    assert read.status_code == 409, read.text
    assert daily(client, f, 64).status_code == 409
    assert daily(client, f, 65).status_code == 409
    assert counts(app) == (before[0], before[1] - int(fault == 'ancestor_commit'))


@pytest.mark.parametrize('budget', ['MAX_NODES', 'MAX_READ_BYTES', 'MAX_REFERENCES', 'SECONDS'])
def test_budget_rejects_before_partial_reservation(linked, monkeypatch, budget):
    client, app, f = linked
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    before = counts(app)
    monkeypatch.setattr(chain, budget, -1 if budget == 'SECONDS' else 1)
    monkeypatch.setattr(compute, 'execute', lambda *a, **k: pytest.fail('budget cannot release worker'))
    denied = daily(client, f, 64)
    assert denied.status_code == 409 and 'PARENT_' in denied.json()['error']['code'], denied.text
    assert counts(app) == before
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0] == 2


def test_full_state_lists_cannot_hide_behind_public_result(linked):
    client, app, f = linked
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id']); rows = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        first, _ = inputs.for_run(c, s, rows[0]); second, _ = inputs.for_run(c, s, rows[1])
        public = json.loads(rows[0]['content'])['result']
        for key in ('accepted_rows', 'accepted_batches'):
            changed = copy.deepcopy(second); changed['previous'][key] = []
            assert inputs.public_result(changed['previous']) == public
            with pytest.raises(HTTPException) as failure: chain._previous(changed, first, public)
            assert failure.value.detail['code'] == 'SHADOW_INPUT_PARENT_STATE_BINDING'


@pytest.mark.parametrize('phase', ['reservation', 'publication', 'response_loss', 'withdrawal', 'pause_after_result'])
def test_real_transaction_faults_keep_original_boundaries(linked, monkeypatch, tmp_path, phase):
    wire_tests.test_atomic_commit_failures_never_grant_retry(linked, monkeypatch, phase, tmp_path)


def test_source_withdrawal_blocks_new_run_but_keeps_history_readable(linked):
    client, app, f = linked
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][63]})
    from apps.api.data import get_dataset_manifest
    meta = get_dataset_manifest(app.state.var_dir, f['data']['id'])
    ok(client, '/data/snapshots/' + f['data']['id'] + '/withdraw', {'reason': 'self-authored source withdrawal', 'expected_sha256': meta['sha256']})
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    assert client.get('/api/v1/daily-runs').status_code == 200
    assert daily(client, f, 64).status_code == 409
    assert counts(app) == (2, 2)


def test_genesis_cannot_skip_first_frozen_session(linked):
    client, app, f = linked
    denied = daily(client, f, 63)
    assert denied.status_code == 409 and counts(app) == (0, 0)


def test_actual_process_restart_rebuilds_persistent_parent(linked, tmp_path):
    client, app, f = linked
    assert daily(client, f, 62).status_code == 200
    assert daily(client, f, 63).status_code == 200
    client.__exit__(None, None, None); linked.owner.close()
    code = '''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api.core import database
from apps.api import shadow_runtime,shadow_inputs
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  response=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[3],'trade_date':sys.argv[4]},headers={'Idempotency-Key':'parent-restart'})
  assert response.status_code==200 and response.json()['status']=='COMPLETED',response.text
  with database(Path(sys.argv[2])) as db:
   rows=db.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall();assert len(rows)==3
   s=shadow_runtime.strategy(db,sys.argv[3]);payload,envelope=shadow_inputs.for_run(db,s,rows[-1])
   assert envelope['parent_chain']['parent']['run_id']==rows[-2]['id']
   assert db.execute('SELECT count(*) FROM shadow_input_commits_v2').fetchone()[0]==3
   shadow_runtime.check_history(db,s['account_id'])
  assert response.json()['result']['effective_forward_days']==0
  print('PERSISTENT_PARENT_REBUILT_NEW_PROCESS_NO_PENDING_RECOVERY')
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(Path(__file__).resolve().parents[1]), str(app.state.var_dir),
                             f['strategy']['id'], f['dates'][64]], capture_output=True, text=True, timeout=30)
    (tmp_path / 'restart.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0, result.stdout + result.stderr


@pytest.mark.parametrize('kind', ['public_result', 'final_record'])
def test_publication_cannot_commit_an_unreadable_record(linked, monkeypatch, kind, tmp_path):
    client, app, f = linked; original = compute.execute
    def bounded_result(operation, payload, binding, started, **kwargs):
        result, evidence = original(operation, payload, binding, started, **kwargs)
        if kind == 'public_result':
            result['self_authored_test_padding'] = 'x' * inputs.MAX_BYTES
            result['state_sha256'] = digest({k:v for k,v in result.items() if k != 'state_sha256'})
            compute._validate_result(result, operation, payload) # accepted by legacy result contract
            evidence['result_sha256'] = compute.sha(result)
        else:
            with database(app.state.var_dir) as c:
                size = c.execute('SELECT length(CAST(content AS BLOB)) FROM shadow_daily_runs WHERE id=?', (binding['run_id'],)).fetchone()[0]
            # Existing RUNNING evidence fits; the full completed report exceeds
            # this test boundary. Do not modify the production numeric limit.
            monkeypatch.setattr(chain, 'MAX_RUN_BYTES', size + 1)
        return result, evidence
    monkeypatch.setattr(compute, 'execute', bounded_result)
    response = daily(client, f, 62)
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs').fetchone()
        state = runtime.strategy(c, f['strategy']['id'])['state']
    read = client.get('/api/v1/daily-runs/' + row['id'])
    summary = {'post_status': response.status_code, 'read_status': read.status_code,
               'counts': counts(app), 'run_status': row['status'], 'state_advanced': state is not None}
    (tmp_path / 'publication-bounds.json').write_text(json.dumps(summary))
    assert response.status_code == 409, summary
    assert counts(app) == (1, 0) and state is None and row['status'] == 'RUNNING', summary
