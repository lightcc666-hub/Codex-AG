"""Synthetic receipt ancestry through real API, restart and repeated uploads."""
from datetime import date, timedelta
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from apps.api import shadow_runtime as runtime, shadow_engine, shadow_admission
from apps.api.core import database
from apps.api.data import aware
from apps.api.main import create_app
from tests.test_shadow_receipt_cutoff import prepare_received, raw_rows, advance
from test_cont50_data_continuity import accept_all, ok, page_body, plan_run, post


def extend_and_select(client, app, f, source, parent, *, observe=True):
    cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    f['clock'][0] = cutoff
    run, contents, _ = plan_run(client, source, [raw_rows(app, f, f['dates'][63], f['dates'][63])],
        run_kind='EXTEND', parent_dataset_id=parent['dataset_id'],
        start_date=(date.fromisoformat(f['dates'][62]) + timedelta(days=1)).isoformat())
    receipt = accept_all(client, run, contents)[0]
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    f['clock'][0] = cutoff + timedelta(minutes=1)
    # The new strategy has NEVER directly registered the parent snapshot.
    f['strategy'] = ok(post(client, '/shadow-strategies', {**f['config'], 'name': 'child-only synthetic input'}))
    if observe:
        ok(post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                               'snapshot_id': published['dataset_id']}))
    return run, contents, receipt, published


def test_corrupt_unregistered_parent_cannot_feed_registered_child(client, app, monkeypatch):
    f, _, source, _, receipt, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
    extend_and_select(client, app, f, source, parent)
    # Only newly generated synthetic raw bytes in this test's private directory.
    (app.state.var_dir / 'raw_inputs' / (receipt['raw_sha256'] + '.bin')).write_bytes(b'corrupt synthetic ancestor')
    response = advance(client, f, 63)
    assert response.status_code == 409, (response.status_code, response.json().get('status'))
    assert response.json()['error']['code'] == 'RAW_INTEGRITY'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] is None
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 0


def test_restore_then_new_extend_cannot_reauthorize_old_parent(client, app, monkeypatch):
    f, _, source, _, _, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
    withdrawn = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw',
                        {'expected_event_id': None, 'reason': 'synthetic source withdrawal'}))
    ok(post(client, f'/data/source-versions/{source["id"]}/restore',
            {'expected_event_id': withdrawn['id'], 'reason': 'new state does not grant old receipts'}))
    _, _, _, published = extend_and_select(client, app, f, source, parent, observe=False)
    response = post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                                    'snapshot_id': published['dataset_id']})
    assert response.status_code == 409, response.text
    assert response.json()['error']['code'] == 'SOURCE_VERSION_CHANGED'


def test_parent_corruption_during_compute_cannot_publish(client, app, monkeypatch):
    f, _, source, _, receipt, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
    extend_and_select(client, app, f, source, parent)
    original = shadow_engine.advance_shadow
    def corrupted_after_compute(*args, **kwargs):
        result = original(*args, **kwargs)
        (app.state.var_dir / 'raw_inputs' / (receipt['raw_sha256'] + '.bin')).write_bytes(b'new synthetic fault')
        return result
    monkeypatch.setattr(shadow_engine, 'advance_shadow', corrupted_after_compute)
    response = advance(client, f, 63)
    assert response.status_code == 409 and response.json()['error']['code'] == 'RAW_INTEGRITY'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] is None
        records = [json.loads(r[0]) for r in c.execute('SELECT content FROM shadow_daily_runs WHERE strategy_id=?',
                                                     (f['strategy']['id'],))]
        assert len(records) == 1 and records[0]['status'] == 'FAILED'
        assert not c.execute("SELECT 1 FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                             (f['account']['id'],)).fetchone()


def test_identical_bytes_in_new_batch_cannot_borrow_earlier_receipt(client, app, monkeypatch):
    f, cutoff, source, _, first, _, _ = prepare_received(client, app, monkeypatch, offset=0)
    f['clock'][0] = cutoff + timedelta(seconds=1)
    run, contents, _ = plan_run(client, source, [raw_rows(app, f, f['dates'][0], f['dates'][62])],
                               scope_id='new-batch-identical-bytes')
    second = accept_all(client, run, contents)[0]
    assert second['raw_sha256'] == first['raw_sha256']
    assert second['raw_file_id'] != first['raw_file_id']
    assert aware(first['received_at']) == cutoff < aware(second['received_at'])
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    f['clock'][0] = cutoff + timedelta(minutes=2)
    ok(post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                           'snapshot_id': published['dataset_id']}))
    value = ok(advance(client, f))
    assert value['snapshot_id'] == published['dataset_id']
    assert value['status'] == 'WAITING_DATA' and value['blocked_reason'] == 'RECEIPT_NOT_READY_AT_CUTOFF'
    # Repeated receipt requests retain the same (late) first arrival for this run.
    duplicate = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    assert duplicate['duplicate'] and duplicate['received_at'] == second['received_at']


def test_separate_partial_batches_are_not_silently_combined(client, app, monkeypatch):
    f, _, source, _, _, _, _ = prepare_received(client, app, monkeypatch, offset=0)
    assert ok(advance(client, f))['status'] == 'COMPLETED'
    cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    rows = raw_rows(app, f, f['dates'][63], f['dates'][63])
    # Together the two independent snapshots cover every allowed security.
    # Neither constitutes the complete observation required by this strategy.
    batches = [rows[:1], rows[1:]]
    for index, batch in enumerate(batches):
        f['clock'][0] = cutoff
        run, contents, _ = plan_run(client, source, [batch], scope_id='partial-batch-' + str(index))
        accept_all(client, run, contents)
        published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
        f['clock'][0] = cutoff + timedelta(minutes=index + 1)
        ok(post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                               'snapshot_id': published['dataset_id']}))
    value = ok(advance(client, f, 63))
    assert value['status'] == 'WAITING_DATA' and value['blocked_reason'] == 'INCOMPLETE_CURRENT_UNIVERSE'
    assert value.get('actual_decision_at') is None and value.get('decision_id') is None
    with database(app.state.var_dir) as c:
        state = runtime.strategy(c, f['strategy']['id'])['state']
        assert state['session_date'] == f['dates'][62]
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 1


def test_ancestry_budget_refuses_partial_validation(client, app, monkeypatch):
    f, _, source, _, _, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
    _, _, _, child = extend_and_select(client, app, f, source, parent, observe=False)
    # Exercise the boundary with two actual generations, not 257 large datasets.
    monkeypatch.setattr(shadow_admission, 'MAX_PAGED_SNAPSHOTS', 1)
    response = post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                                    'snapshot_id': child['dataset_id']})
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_PAGED_ANCESTRY_BUDGET'


CHILD = '''
import json,sys,uuid
from pathlib import Path
from datetime import datetime
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import shadow_runtime as runtime,data_continuity as paging
var,request_file,output=sys.argv[1:]
body=json.loads(Path(request_file).read_text())
runtime.clock=lambda:datetime.fromisoformat(body['clock'])
paging.now=lambda:body['clock']
results=[]
with TestClient(create_app(Path(var))) as client:
    client.headers['Authorization']='Bearer '+client.app.state.tokens['owner']
    for request in body['requests']:
        reply=client.request(request['method'],'/api/v1'+request['path'],json=request.get('body'),
                             headers={'Idempotency-Key':str(uuid.uuid4())})
        results.append({'http':reply.status_code,'body':reply.json()})
Path(output).write_text(json.dumps(results))
'''


def cold_requests(var, requests, clock, tmp_path):
    request_file, output = tmp_path / 'requests.json', tmp_path / 'responses.json'
    request_file.write_text(json.dumps({'clock': clock.isoformat(), 'requests': requests}))
    env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'ASHARE_VAR_DIR': str(tmp_path / 'child-bootstrap')}
    completed = subprocess.run([sys.executable, '-B', '-c', CHILD, str(var), str(request_file), str(output)],
        cwd=Path(__file__).resolve().parents[1], env=env, capture_output=True, text=True, timeout=45)
    assert completed.returncode == 0, completed.stderr
    return json.loads(output.read_text())


@pytest.mark.parametrize('late', [False, True])
def test_cold_api_restart_duplicate_pages_and_mixed_security_batches(tmp_path, monkeypatch, late):
    var = tmp_path / 'synthetic-runtime'
    app = create_app(var)
    with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        f, _, source, _, _, parent, _ = prepare_received(client, app, monkeypatch, offset=0)
        _, _, _, child = extend_and_select(client, app, f, source, parent)
        first = ok(advance(client, f, 63))
        assert first['status'] == 'COMPLETED'
        prefix = first['result']['canonical_ledger']
        cutoff = aware(f['dates'][64] + 'T16:00:00+08:00')
        rows = raw_rows(app, f, f['dates'][64], f['dates'][64])
        chunks = [[r] for r in rows]  # Different securities, different receipts.
        f['clock'][0] = cutoff
        run, contents, _ = plan_run(client, source, chunks, run_kind='EXTEND',
            parent_dataset_id=child['dataset_id'],
            start_date=(date.fromisoformat(f['dates'][63]) + timedelta(days=1)).isoformat())
        receipts = []
        for sequence, content in enumerate(contents):
            f['clock'][0] = cutoff + timedelta(seconds=int(late and sequence == len(contents)-1))
            receipts.append(ok(post(client, f'/data/paged-runs/{run["id"]}/pages/{sequence}',
                                    page_body(content, sequence))))
        published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
        f['clock'][0] = cutoff + timedelta(minutes=1)
        ok(post(client, '/shadow-observations', {'strategy_version': f['strategy']['id'],
                                               'snapshot_id': published['dataset_id']}))
    # Original API lifespan has ended. Use a new interpreter and actual API.
    requests = [{'method': 'POST', 'path': f'/data/paged-runs/{run["id"]}/pages/{i}',
                 'body': page_body(content, i)} for i, content in enumerate(contents)]
    daily_request = {'method': 'POST', 'path': '/shadow-runs',
                     'body': {'strategy_version': f['strategy']['id'], 'trade_date': f['dates'][64]}}
    requests += [daily_request, daily_request,
                 {'method': 'GET', 'path': f'/shadow-accounts/{f["account"]["id"]}/health'}]
    replies = cold_requests(var, requests, f['clock'][0] + timedelta(seconds=1), tmp_path)
    for original, response in zip(receipts, replies):
        assert response['http'] == 201
        duplicate = response['body']
        assert duplicate['duplicate'] and duplicate['received_at'] == original['received_at']
        assert duplicate['raw_file_id'] == original['raw_file_id']
    first_run, repeated, health = replies[-3:]
    assert first_run['http'] == repeated['http'] == health['http'] == 200
    value = first_run['body']
    assert repeated['body'] == value
    assert value['valid_forward_observation'] is False and value['real_forward_verified'] is False
    assert health['body']['integrity']['status'] == 'VERIFIED'
    with sqlite3.connect((var / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as c:
        state = json.loads(c.execute('SELECT state FROM shadow_strategies WHERE id=?', (f['strategy']['id'],)).fetchone()[0])
        count = c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                          (f['account']['id'],)).fetchone()[0]
    if late:
        assert value['status'] == 'WAITING_DATA' and value['blocked_reason'] == 'RECEIPT_NOT_READY_AT_CUTOFF'
        assert count == 1 and state['session_date'] == f['dates'][63]
        assert state['engine_result']['canonical_ledger'] == prefix
    else:
        assert value['status'] == 'COMPLETED' and count == 2
        assert value['result']['canonical_fills'] and value['result']['reconciliation']['status'] == 'EXACT'
        assert value['result']['canonical_ledger'][:len(prefix)] == prefix
        assert value['result']['effective_forward_days'] == 0
