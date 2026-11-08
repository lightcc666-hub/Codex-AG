"""Actual managed Linux synthetic API/worker/ledger, plus hostile wire packets."""
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
import signal
import subprocess
import sys
import zlib
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_compute as compute, shadow_compute_wire as wire
from apps.api import shadow_inputs as inputs, shadow_packed_inputs as packed, shadow_runtime as runtime, shadow_engine
from apps.api.core import database, digest
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from tests.test_shadow_runtime import prepare_shadow, daily
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='Linux synthetic transport only')


def small():
    payload = {'mode': 'BACKFILL', 'frozen': {'account': {'id': 'account'}}, 'rows': ['自制合成'] * 100}
    binding = {'account_id': 'account', 'strategy_id': 'strategy', 'run_id': 'run', 'fence': 1,
               'execution_owner_sha256': '1' * 64, 'code_identity': '2' * 64,
               'decision_input_ref': 'sdp2_' + '3' * 64, 'input_operation': 'advance',
               'input_capture': packed.CONTRACT, 'compute_transport': wire.OPTION,
               'payload_sha256': digest(payload)}
    return payload, binding


@pytest.mark.parametrize('field', sorted(wire.BINDING_KEYS))
def test_packet_cannot_cross_task_owner_fence_or_version(field):
    payload, binding = small(); packet = wire.pack(payload, binding, 'advance')
    assert inputs.encode(wire.unpack(packet, binding, 'advance')) == inputs.encode(payload)
    bad = {**binding, field: 2 if field == 'fence' else 'foreign'}
    with pytest.raises(ValueError): wire.unpack(packet, bad, 'advance')


@pytest.mark.parametrize('fault', ['missing', 'extra', 'corrupt', 'trailing', 'bomb', 'old_version', 'expansion', 'duplicate_json'])
def test_damage_and_bombs_reject_without_fallback(monkeypatch, fault):
    payload, binding = small(); packet = wire.pack(payload, binding, 'advance')
    key = next(iter(packet['blocks'])); item = packet['blocks'][key]
    if fault == 'missing': packet['blocks'].pop(key)
    elif fault == 'extra': packet['blocks']['f' * 64] = copy.deepcopy(item)
    elif fault == 'corrupt': item['packed'] = wire.b64(b'bad stream')
    elif fault in ('trailing', 'bomb'):
        raw = zlib.compress(b'x' * 1048576) if fault == 'bomb' else wire.unb64(item['packed'], wire.codec.MAX_BLOCK) + b'tail'
        meta = json.loads(wire.unb64(item['meta'], wire.codec.MAX_META)); meta.update(codec='zlib', stored_bytes=len(raw))
        item.update(packed=wire.b64(raw), meta=wire.b64(inputs.encode(meta)))
    elif fault == 'old_version': packet['protocol'] = 'SYNTHETIC_SEGMENTED_ZLIB_P1'
    elif fault == 'expansion':
        recipe = bytearray(wire.unb64(packet['recipe'], 100000)); recipe[6:10] = (inputs.MAX_BYTES + 1).to_bytes(4, 'big')
        packet['recipe'] = wire.b64(recipe)
        monkeypatch.setattr(wire.codec.zlib, 'decompressobj', lambda: pytest.fail('oversize before zlib'))
    else:
        raw = b'{"x":1,"x":1}'; new_key = wire.codec.sha(raw)
        packet['blocks'] = {new_key: {'meta': wire.b64(inputs.encode({'contract': wire.PROTOCOL, 'account': binding['account_id'],
            'sha256': new_key, 'raw_bytes': len(raw), 'stored_bytes': len(raw), 'codec': 'raw'})), 'packed': wire.b64(raw)}}
        binding['payload_sha256'] = new_key; packet['binding_sha256'] = digest(binding)
        packet['recipe'] = wire.b64(wire.codec.HEADER.pack(wire.codec.MAGIC, len(raw), bytes.fromhex(new_key), 1)
                                    + wire.codec.REF.pack(bytes.fromhex(new_key), len(raw)))
    with pytest.raises((ValueError, HTTPException)): wire.unpack(packet, binding, 'advance')


@pytest.mark.parametrize('kind', ['bytes', 'nodes', 'depth'])
def test_old_logical_budget_never_bypassed(kind):
    payload, binding = small()
    if kind == 'bytes': payload['rows'] = 'x' * inputs.MAX_BYTES
    elif kind == 'nodes': payload['rows'] = [0] * inputs.MAX_NODES
    else:
        nested = 0
        for _ in range(inputs.MAX_DEPTH + 1): nested = [nested]
        payload['rows'] = nested
    binding['payload_sha256'] = digest(payload)
    with pytest.raises(HTTPException) as failure: wire.pack(payload, binding, 'advance')
    assert failure.value.detail['code'] == 'SHADOW_INPUT_BUDGET'


@pytest.fixture
def managed(tmp_path, monkeypatch):
    owner = RuntimeWriter(tmp_path / 'runtime')
    try:
        app = create_app(tmp_path / 'runtime')
        with TestClient(app) as client:
            client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
            f = prepare_shadow(client, app, monkeypatch)
            f['config'].update(compute_mode='SUBPROCESS_SYNTHETIC', compute_transport=wire.OPTION, input_capture=packed.CONTRACT)
            f['strategy'] = ok(client, '/shadow-strategies', f['config'])
            ok(client, '/shadow-observations', {'strategy_version': f['strategy']['id'], 'snapshot_id': f['data']['id']})
            class Managed(tuple): pass
            value = Managed((client, app, f)); value.owner = owner
            yield value
    finally: owner.close()


def counts(app):
    with database(app.state.var_dir) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in (packed.BINDINGS, packed.COMMITS))


def test_actual_api_worker_gap_concurrent_duplicate_and_report(managed, monkeypatch, tmp_path):
    client, app, f = managed; original = compute.execute; seen = []
    def compare(operation, payload, binding, started, **kwargs):
        expected = (shadow_engine.advance_shadow if operation == 'advance' else shadow_engine.recover_missing_session)(**payload)
        result, evidence = original(operation, payload, binding, started, **kwargs)
        assert inputs.encode(result) == inputs.encode(expected)
        assert evidence['protocol'] == wire.PROTOCOL and evidence['pid'] != os.getpid()
        assert evidence['root_exited'] and not evidence['recovery_allowed']
        assert evidence['input_transport']['packet_sha256'] == wire.evidence(wire.pack(payload, binding, operation))['packet_sha256']
        seen.append({'operation': operation, 'evidence': evidence}); return result, evidence
    monkeypatch.setattr(compute, 'execute', compare)
    first = daily(client, f, 62); assert first.status_code == 200, first.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(client, '/shadow-runs', {'strategy_version': f['strategy']['id'], 'trade_date': f['dates'][64]}), range(2)))
    assert all(r.status_code == 200 for r in replies), [r.text for r in replies]
    assert replies[0].json() == replies[1].json() and counts(app) == (3, 3)
    assert [s['operation'] for s in seen] == ['advance', 'gap', 'advance']
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][64]})
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    review = ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})
    assert review['content']['effective_real_observation_days'] == 0
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id'])
        for row in c.execute('SELECT * FROM shadow_daily_runs'):
            inputs.verify_existing(c, s, row)
            payload, envelope = inputs.for_run(c, s, row)
            assert envelope['payload_sha256'] == digest(inputs.encode(payload))
        runtime.check_history(c, f['account']['id'])
    (tmp_path / 'journey-evidence.json').write_text(json.dumps({'calls': seen, 'real_days': 0, 'commits': 3}, indent=2))


def test_auth_scope_default_and_unmanaged_refused(managed, client, app, monkeypatch):
    c, a, f = managed
    for role in ('viewer', 'researcher', 'library_worker', 'evaluator'):
        assert post(c, '/shadow-strategies', f['config'], a, role).status_code == 403
        assert post(c, '/shadow-runs', {'strategy_version': f['strategy']['id']}, a, role).status_code == 403
    for extra in ({'compute_mode': 'SESSION_SYNTHETIC'}, {'compute_mode': 'IN_PROCESS'}, {'input_capture': 'NONE'},
                  {'input_capture': 'FROZEN_V1'}, {'compute_transport': 'JSON_V1'}, {'compute_transport': 'SYNTHETIC_SEGMENTED_ZLIB_P1'}):
        assert post(c, '/shadow-strategies', {**f['config'], **extra}).status_code == 422
    other = prepare_shadow(client, app, monkeypatch)
    body = {**other['config'], 'compute_mode': 'SUBPROCESS_SYNTHETIC', 'compute_transport': wire.OPTION, 'input_capture': packed.CONTRACT}
    denied = post(client, '/shadow-strategies', body)
    assert denied.status_code == 409 and denied.json()['error']['code'] == 'SHADOW_INPUT_MANAGED_BACKFILL_REQUIRED'
    assert counts(a) == (0, 0)


@pytest.mark.parametrize('phase', ['reservation', 'publication', 'response_loss', 'pause', 'kill_before_go', 'withdrawal', 'pause_after_result'])
def test_atomic_commit_failures_never_grant_retry(managed, monkeypatch, phase, tmp_path):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    with database(app.state.var_dir) as c: before = runtime.strategy(c, f['strategy']['id'])['state']
    with monkeypatch.context() as patch:
        if phase in ('reservation', 'publication'):
            name = 'store' if phase == 'reservation' else 'link'; original = getattr(packed, name)
            def bad(*args): original(*args); raise OSError('self-authored transaction fault')
            patch.setattr(packed, name, bad)
        elif phase == 'response_loss':
            patch.setattr(runtime, 'checkpoint_session', lambda *a: (_ for _ in ()).throw(OSError('synthetic lost response')))
        else:
            original = compute.execute
            def changed(operation, payload, binding, started, **kwargs):
                if phase == 'pause_after_result':
                    result = original(operation, payload, binding, started, **kwargs)
                    with database(app.state.var_dir) as c:
                        c.execute('UPDATE shadow_accounts SET paused=1 WHERE id=?', (f['account']['id'],))
                    return result
                def bound(evidence):
                    result = started(evidence)
                    if phase == 'kill_before_go': os.kill(evidence['pid'], signal.SIGKILL)
                    elif phase == 'pause':
                        # A controlled internal mutation while the HTTP request
                        # holds the API mutation lock; do not recursively enter it.
                        with database(app.state.var_dir) as c:
                            c.execute('UPDATE shadow_accounts SET paused=1 WHERE id=?', (f['account']['id'],))
                    else:
                        # A source governance event while computation is held
                        # before GO; original admission passes, publication must fail.
                        from types import SimpleNamespace
                        from apps.api.data import get_dataset_manifest
                        from apps.api.data_withdrawals import withdraw, Withdrawal
                        meta = get_dataset_manifest(app.state.var_dir, f['data']['id'])
                        withdraw(f['data']['id'], Withdrawal(expected_sha256=meta['sha256'], reason='self-authored withdrawal'),
                                 SimpleNamespace(app=app, state=SimpleNamespace(actor='owner')))
                    return result
                return original(operation, payload, binding, bound, **kwargs)
            patch.setattr(compute, 'execute', changed)
        failed = daily(client, f, 63); assert failed.status_code in (409, 500), failed.text
        (tmp_path / 'original-fault.json').write_text(json.dumps(failed.json(), indent=2))
    expected = (1, 1) if phase == 'reservation' else ((2, 2) if phase == 'response_loss' else (2, 1))
    assert counts(app) == expected
    with database(app.state.var_dir) as c:
        state = runtime.strategy(c, f['strategy']['id'])['state']
        if phase != 'response_loss': assert state == before
        runtime.check_history(c, f['account']['id'])
    if phase in ('reservation', 'response_loss'):
        assert daily(client, f, 63).status_code == 200
        assert counts(app) == (2, 2)
    else:
        # Same-day repeat is a read of RUNNING, not successful recomputation.
        repeat = daily(client, f, 63)
        assert repeat.status_code == 200 and repeat.json()['status'] == 'RUNNING' and repeat.json()['fence'] == 1
        assert counts(app) == expected
        assert daily(client, f, 64).status_code == 409
        row = client.get('/api/v1/daily-runs').json()['items'][-1]
        assert row['status'] == 'RUNNING'
        preview = client.get('/api/v1/shadow-runs/' + row['id'] + '/recovery-preview')
        assert preview.status_code == 409 or preview.json().get('status') != 'READY_FOR_EXPLICIT_RETRY'


def test_corrupt_authority_blocks_cached_result_and_report(managed, monkeypatch):
    client, app, f = managed
    from tests.test_shadow_packed_inputs import test_completed_corrupt_archive_blocks_api_cache_reports_and_next_day
    # Reuse the existing real corruption journey with this new transport fixture.
    monkeypatch.setattr('tests.test_shadow_packed_inputs.setup', lambda *a: f)
    test_completed_corrupt_archive_blocks_api_cache_reports_and_next_day(client, app, monkeypatch)


def test_capacity_fails_before_any_worker(managed, monkeypatch):
    client, app, f = managed
    monkeypatch.setattr(packed, 'MAX_STORED_BYTES', 1)
    monkeypatch.setattr(compute, 'execute', lambda *a, **k: pytest.fail('no worker for rejected reservation'))
    reply = daily(client, f, 62)
    assert reply.status_code == 409 and 'BUDGET' in reply.json()['error']['code']
    assert counts(app) == (0, 0)


@pytest.mark.parametrize('completed', [True, False])
def test_actual_new_process_reads_commits_but_never_adopts_pending(managed, monkeypatch, tmp_path, completed):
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
   assert db.execute('SELECT count(*) FROM shadow_input_bindings_v2').fetchone()[0]==1
   assert db.execute('SELECT count(*) FROM shadow_input_commits_v2').fetchone()[0]==int(sys.argv[6]=='True')
  print('NEW_PROCESS_READ_ONLY_NO_PENDING_ADOPTION')
'''
    result = subprocess.run([sys.executable, '-I', '-B', '-c', code, str(Path(__file__).resolve().parents[1]),
        str(app.state.var_dir), row['id'], f['strategy']['id'], f['dates'][62], str(completed), f['dates'][63]],
        capture_output=True, text=True, timeout=20)
    (tmp_path / 'restart.log').write_text(result.stdout + result.stderr)
    assert result.returncode == 0 and 'NEW_PROCESS_READ_ONLY' in result.stdout, result.stdout + result.stderr
