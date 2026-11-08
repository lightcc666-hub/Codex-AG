"""Actual managed API/worker/ledger stage; self-authored synthetic inputs only."""
import copy
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import uuid

import pytest
from fastapi import HTTPException
from apps.api import shadow_prestate_compute as prestate, shadow_compute as compute
from apps.api import shadow_inputs as inputs, shadow_unique_packed as packed
from apps.api import shadow_packed_inputs as shared, shadow_runtime as runtime, shadow_engine as engine
from apps.api.core import database, digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_runtime import daily, prepare_shadow
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='managed Linux synthetic only')


@pytest.fixture
def managed(base):
    client, app, f = base
    f['config'].update(compute_mode=prestate.MODE, compute_transport='JSON_V1', input_capture=packed.CONTRACT,
                       input_lineage='OFF', packed_archive_check='OFF', result_archive_check='OFF')
    f['strategy'] = ok(client, '/shadow-strategies', f['config'])
    ok(client, '/shadow-observations', {'strategy_version':f['strategy']['id'], 'snapshot_id':f['data']['id']})
    return base


def counts(app):
    with database(app.state.var_dir) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in (packed.BINDINGS, packed.COMMITS))


def test_real_worker_full_engine_equivalence_gap_duplicates_report_cache_and_response_loss(managed, monkeypatch, tmp_path):
    client, app, f = managed; full = {}; calls = []
    original_prepare = prestate.prepare; original_execute = compute.execute
    def prepare(s, row, fence, data, operation, payload, envelope):
        result = original_prepare(s, row, fence, data, operation, payload, envelope)
        full[row['id']] = copy.deepcopy(payload)
        return result
    def execute(operation, payload, binding, started, **kw):
        expected = (engine.advance_shadow if operation == 'advance' else engine.recover_missing_session)(**full[binding['run_id']])
        value, evidence = original_execute(operation, payload, binding, started, **kw)
        assert inputs.encode(value) == inputs.encode(expected)
        assert evidence['pid'] != os.getpid() and evidence['root_exited']
        assert evidence['process_scope']['local_descendants_empty'] and evidence['process_scope']['kernel_observation'] == 'ECHILD'
        assert evidence['recovery_allowed'] is False
        assert binding['prestate']['original_call_sha256'] == digest(full[binding['run_id']])
        if payload['previous'] is not None:
            assert 'report' in full[binding['run_id']]['previous'] and 'report' not in payload['previous']
            assert payload['previous']['state_sha256'] != binding['prestate']['full_parent_state_sha256']
        calls.append({'operation':operation, 'binding':binding, 'worker_pid':evidence['process_scope']['worker_pid']})
        return value, evidence
    monkeypatch.setattr(prestate, 'prepare', prepare); monkeypatch.setattr(compute, 'execute', execute)
    first = daily(client, f, 62); assert first.status_code == 200, first.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _:daily(client, f, 64), range(2)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert responses[0].json() == responses[1].json() and counts(app) == (3, 3)
    assert [x['operation'] for x in calls] == ['advance', 'gap', 'advance']
    key = {'Idempotency-Key':str(uuid.uuid4())}
    body = {'strategy_version':f['strategy']['id'], 'period':'DAILY', 'period_date':f['dates'][64]}
    report = client.post('/api/v1/shadow-reports', json=body, headers=key)
    assert report.status_code == 201, report.text
    assert client.get('/api/v1/shadow-reports/'+report.json()['id']).json() == report.json()
    assert client.post('/api/v1/shadow-reports', json=body, headers=key).json() == report.json()
    review = ok(client, '/shadow-reviews', {'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days'] == 0
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code == 200
    with database(app.state.var_dir) as c:
        capacity = shared.shared_capacity(c)
        assert capacity['charged_content_bytes'] == capacity['unique_packed_v1']['charged_content_bytes']
        assert capacity['used_bindings'] == 3
        runtime.check_history(c, f['account']['id'])
    checkpoint = runtime.checkpoint_session
    monkeypatch.setattr(runtime, 'checkpoint_session', lambda *a: (_ for _ in ()).throw(HTTPException(503, 'synthetic response loss')))
    lost = daily(client, f, 65)
    # Existing subprocess API translates a lost commit acknowledgement into
    # uncertainty; query the actual COMMITTED row, never infer failure/retry.
    assert lost.status_code == 409 and lost.json()['error']['code'] == 'SHADOW_COMPUTE_OUTCOME_UNRESOLVED', lost.text
    assert counts(app) == (4, 4)
    monkeypatch.setattr(runtime, 'checkpoint_session', checkpoint)
    assert daily(client, f, 65).status_code == 200 and counts(app) == (4, 4) and len(calls) == 4
    (tmp_path/'journey.json').write_text(json.dumps({'actual_worker_calls':calls, 'capacity':capacity, 'commits':4, 'real_days':0}, indent=2))


@pytest.mark.parametrize('fault', ['withdraw', 'pause', 'fence', 'binding', 'kill_before_go', 'publication'])
def test_actual_worker_fault_keeps_unpublished_task_unresolved(managed, monkeypatch, fault, tmp_path):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    with database(app.state.var_dir) as c: before = runtime.strategy(c, f['strategy']['id'])['state']
    original = compute.execute
    def changed(operation, payload, binding, started, **kw):
        def bound(evidence):
            result = started(evidence)
            if fault == 'kill_before_go': os.kill(evidence['pid'], signal.SIGKILL)
            return result
        value, evidence = original(operation, payload, binding, bound, **kw)
        if fault == 'withdraw':
            from types import SimpleNamespace
            from apps.api.data import get_dataset_manifest
            from apps.api.data_withdrawals import withdraw, Withdrawal
            meta = get_dataset_manifest(app.state.var_dir, f['data']['id'])
            withdraw(f['data']['id'], Withdrawal(expected_sha256=meta['sha256'], reason='synthetic withdrawal'),
                     SimpleNamespace(app=app, state=SimpleNamespace(actor='owner')))
        elif fault in ('pause', 'fence', 'binding'):
            with database(app.state.var_dir) as c:
                if fault == 'pause': c.execute('UPDATE shadow_accounts SET paused=1 WHERE id=?', (f['account']['id'],))
                elif fault == 'fence': c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?', (binding['run_id'],))
                else:
                    data = json.loads(c.execute('SELECT content FROM shadow_daily_runs WHERE id=?', (binding['run_id'],)).fetchone()[0])
                    data['compute_process']['binding']['prestate']['full_parent_sha256'] = 'f'*64
                    c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(data), binding['run_id']))
        return value, evidence
    monkeypatch.setattr(compute, 'execute', changed)
    if fault == 'publication':
        commit = packed.commit
        def fail(*a): commit(*a); raise HTTPException(409, 'synthetic after receipt before ledger publication')
        monkeypatch.setattr(packed, 'commit', fail)
    response = daily(client, f, 63); assert response.status_code == 409, response.text
    assert counts(app) == (2, 1)
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] == before
        row = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date DESC').fetchone()
        assert row['status'] == 'RUNNING'
        assert c.execute("SELECT count(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0] == 1
    (tmp_path/'fault.json').write_text(json.dumps(response.json(), indent=2))
    preview = client.get('/api/v1/shadow-runs/'+row['id']+'/recovery-preview')
    assert preview.status_code == 409 or preview.json().get('status') != 'READY_FOR_EXPLICIT_RETRY'


def test_mode_permission_capacity_and_legacy_defaults(managed, monkeypatch):
    client, app, f = managed
    assert runtime.StrategyInput.model_fields['compute_mode'].default == 'IN_PROCESS'
    for role in ('viewer', 'researcher', 'research_worker'):
        assert post(client, '/shadow-strategies', f['config'], app, role).status_code == 403
        assert post(client, '/shadow-runs', {'strategy_version':f['strategy']['id']}, app, role).status_code == 403
    for change in ({'input_capture':'NONE'}, {'input_capture':'FROZEN_V1'}, {'input_capture':'FROZEN_UNIQUE_V1'},
                   {'compute_transport':'FROZEN_PACKED_WIRE_V1'}, {'result_archive_check':'CAS_RESULT_AUDIT_V1'},
                   {'input_lineage':'COMMITTED_PARENT_V1'}, {'compute_mode':'SESSION_SYNTHETIC'}, {'compute_mode':'SUBPROCESS_SYNTHETIC'}):
        assert post(client, '/shadow-strategies', {**f['config'], **change}).status_code == 422, change
    monkeypatch.setattr(shared, 'MAX_STORED_BYTES', 1)
    monkeypatch.setattr(compute, 'execute', lambda *a, **kw:pytest.fail('no worker before admitted reservation'))
    response = daily(client, f, 62)
    assert response.status_code == 409 and 'BUDGET' in response.json()['error']['code']
    assert counts(app) == (0, 0)


def test_non_managed_owner_refused(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    response = post(client, '/shadow-strategies', {**f['config'], 'input_capture':packed.CONTRACT, 'compute_mode':prestate.MODE})
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'


@pytest.mark.parametrize('field', ['account_id', 'payload_sha256', 'unique_document_sha256', 'prestate'])
def test_worker_rejects_changed_bound_identity_before_engine(managed, monkeypatch, field):
    client, app, f = managed; original = compute.execute
    def change(operation, payload, binding, started, **kw):
        damaged = copy.deepcopy(binding)
        damaged[field] = 2 if field == 'fence' else ('foreign' if field != 'prestate' else {})
        with pytest.raises(HTTPException): prestate.validate(payload, damaged, operation)
        return original(operation, payload, binding, started, **kw)
    monkeypatch.setattr(compute, 'execute', change)
    assert daily(client, f, 62).status_code == 200


@pytest.mark.parametrize('wrong_fence', [True, 1.0])
@pytest.mark.parametrize('timing', ['before_publication', 'after_commit'])
def test_persisted_worker_fence_has_exact_json_type(managed, monkeypatch, wrong_fence, timing):
    client, app, f = managed; original = compute.execute
    def damage(run):
        with database(app.state.var_dir) as c:
            body = json.loads(c.execute('SELECT content FROM shadow_daily_runs WHERE id=?', (run,)).fetchone()[0])
            body['compute_process']['binding']['fence'] = wrong_fence
            c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(body), run))
    def execute(operation, payload, binding, started, **kw):
        result = original(operation, payload, binding, started, **kw)
        damage(binding['run_id']); return result
    if timing == 'before_publication': monkeypatch.setattr(compute, 'execute', execute)
    reply = daily(client, f, 62)
    if timing == 'before_publication':
        assert reply.status_code == 409 and counts(app) == (1, 0), reply.text
    else:
        assert reply.status_code == 200, reply.text
        damage(reply.json()['id'])
        assert client.get('/api/v1/daily-runs/'+reply.json()['id']).status_code == 409
        assert daily(client, f, 63).status_code == 409 and counts(app) == (1, 1)


def test_real_worker_refuses_oversize_result_before_emitting_result(managed, monkeypatch, tmp_path):
    client, app, f = managed; captured = []; original = compute.execute
    def capture(operation, payload, binding, started, **kw):
        captured.append((operation, copy.deepcopy(payload), copy.deepcopy(binding)))
        return original(operation, payload, binding, started, **kw)
    monkeypatch.setattr(compute, 'execute', capture)
    assert daily(client, f, 62).status_code == 200
    operation, payload, binding = captured[0]
    script = '''import sys
sys.path.insert(0,sys.argv[1])
from apps.api import shadow_compute as compute,shadow_engine as engine,shadow_inputs as inputs
from apps.api.core import digest
original=engine.advance_shadow
def oversize(**kw):
 value=original(**kw);value['SELF_AUTHORED_OVERSIZE']='x'*(inputs.MAX_BYTES+1)
 value['state_sha256']=digest({k:v for k,v in value.items() if k!='state_sha256'})
 return value
engine.advance_shadow=oversize
compute.worker()
'''
    request = {'protocol':compute.PROTOCOL, 'nonce':'self-authored-oversize-test',
               'operation':operation, 'payload':payload, 'binding':binding}
    go = {'state':'GO', 'request_sha256':compute.sha(request)}
    result = subprocess.run([sys.executable, '-I', '-B', '-c', script, str(Path(__file__).resolve().parents[1])],
        input=compute.encoded(request)+b'\n'+compute.encoded(go)+b'\n', capture_output=True, timeout=25)
    (tmp_path/'oversize-worker.log').write_bytes(result.stdout+result.stderr)
    assert result.returncode == 0, result.stderr.decode()
    messages = [json.loads(line) for line in result.stdout.splitlines()]
    assert [m['state'] for m in messages] == ['READY','COMPUTATION_FAILED']
    assert messages[1]['failure_kind'] == 'HTTPException' and 'result' not in messages[1]
    assert len(result.stdout) < 4096

@pytest.mark.parametrize("completed", [True, False])
def test_new_process_reads_committed_or_refuses_pending(managed, monkeypatch, tmp_path, completed):
    client, app, f = managed
    if completed:
        result = daily(client, f, 62); assert result.status_code == 200
    else:
        original = compute.execute
        def interrupted(operation, payload, binding, started, **kwargs):
            def bound(evidence):
                started(evidence); os.kill(evidence['pid'], signal.SIGKILL)
            return original(operation, payload, binding, bound, **kwargs)
        with monkeypatch.context() as patch:
            patch.setattr(compute, 'execute', interrupted)
            assert daily(client, f, 62).status_code == 409
    row = client.get('/api/v1/daily-runs').json()['items'][0]
    client.__exit__(None, None, None); managed.owner.close()
    code = '''import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from apps.api.core import database
from fastapi.testclient import TestClient
with RuntimeWriter(Path(sys.argv[2])):
 app=create_app(Path(sys.argv[2]))
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  row=c.get('/api/v1/daily-runs/'+sys.argv[3]);assert row.status_code==200,row.text
  assert row.json()['status']==('COMPLETED' if sys.argv[6]=='True' else 'RUNNING')
  r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[4],'trade_date':sys.argv[5]},headers={'Idempotency-Key':'new-process-same-day'})
  assert r.status_code==200 and r.json()==row.json(),r.text
  p=c.get('/api/v1/shadow-runs/'+sys.argv[3]+'/recovery-preview')
  assert p.status_code==409 or p.json().get('status')!='READY_FOR_EXPLICIT_RETRY',p.text
  if sys.argv[6]!='True':
   r=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[4],'trade_date':sys.argv[7]},headers={'Idempotency-Key':'new-process-next-day'})
   assert r.status_code==409,r.text
  with database(Path(sys.argv[2])) as db:
   assert db.execute('SELECT count(*) FROM shadow_unique_packed_bindings_v1').fetchone()[0]==1
   assert db.execute('SELECT count(*) FROM shadow_unique_packed_commits_v1').fetchone()[0]==int(sys.argv[6]=='True')
  if sys.argv[6]=='True':
   next_day=c.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[4],'trade_date':sys.argv[7]},headers={'Idempotency-Key':'new-process-legitimate-next-day'})
   assert next_day.status_code==200 and next_day.json()['status']=='COMPLETED',next_day.text
  print('NEW_PROCESS_READ_ONLY_NO_PENDING_ADOPTION')
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(Path(__file__).resolve().parents[1]),
        str(app.state.var_dir), row['id'], f['strategy']['id'], f['dates'][62], str(completed), f['dates'][63]],
        capture_output=True, text=True, timeout=20)
    (tmp_path / 'restart.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0 and 'NEW_PROCESS_READ_ONLY' in result.stdout, result.stdout + result.stderr


def test_new_mode_uses_same_remaining_bytes_as_four_existing_archives(managed, monkeypatch):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    versions = []
    for contract in ('FROZEN_V1','FROZEN_PACKED_V2','FROZEN_UNIQUE_V1','FROZEN_UNIQUE_PACKED_V1'):
        account = ok(client, '/shadow-accounts', {'name':'self-authored legacy competitor', 'mode':'BACKFILL', 'initial_cash':'100000'})
        cfg = {**f['config'], 'account_id':account['id'], 'compute_mode':'IN_PROCESS', 'input_capture':contract}
        strategy = ok(client, '/shadow-strategies', cfg); versions.append(strategy['id'])
        ok(client, '/shadow-observations', {'strategy_version':strategy['id'], 'snapshot_id':f['data']['id']})
    with database(app.state.var_dir) as c:
        capacity = shared.shared_capacity(c)
        assert capacity['charged_content_bytes'] > 0 and capacity['used_bindings'] == 1
    monkeypatch.setattr(shared, 'MAX_STORED_BYTES', capacity['charged_content_bytes'])
    monkeypatch.setattr(compute, 'execute', lambda *a, **kw:pytest.fail('shared quota must block first'))
    with ThreadPoolExecutor(max_workers=4) as pool:
        replies = list(pool.map(lambda sid:post(client, '/shadow-runs', {'strategy_version':sid, 'trade_date':f['dates'][62]}), versions))
    assert all(r.status_code == 409 and r.json()['error']['code'] == 'SHADOW_INPUT_V2_SHARED_BYTE_BUDGET' for r in replies), [r.text for r in replies]
    assert daily(client, f, 63).status_code == 409 and counts(app) == (1, 1)


def test_compact_body_and_binding_share_original_encoding_budget(managed, monkeypatch):
    client, app, f = managed; original = compute.execute; seen = []
    def check(operation, payload, binding, started, **kw):
        body = {k:v for k,v in payload.items() if k not in prestate.ALIASES}
        # Body alone fits the old bound; required binding pushes it over. No
        # fake document is sent to an engine, archive or application endpoint.
        body['new_rows'] = [{'self_authored_padding':''}]
        padding = inputs.MAX_BYTES - len(inputs.encode(body)) - 16
        body['new_rows'][0]['self_authored_padding'] = 'x'*padding
        assert len(inputs.encode(body)) < inputs.MAX_BYTES
        incoming = {**body, **{k:payload[k] for k in prestate.ALIASES}}
        with pytest.raises(HTTPException) as failure:prestate.validate(incoming, binding, operation)
        assert failure.value.detail['code'] == 'SHADOW_INPUT_BUDGET'
        seen.append(True)
        return original(operation, payload, binding, started, **kw)
    monkeypatch.setattr(compute, 'execute', check)
    assert daily(client, f, 62).status_code == 200 and seen == [True]
