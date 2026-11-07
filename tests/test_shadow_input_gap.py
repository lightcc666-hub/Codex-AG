"""Frozen missing-day reconciliation and actual cold-process crash boundaries."""
import copy
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api import shadow_inputs as inputs, shadow_runtime as runtime, shadow_engine
from apps.api.core import database, digest
from apps.api.main import create_app
from tests.test_shadow_inputs import setup, table_counts
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post


def prepared(client, app, monkeypatch):
    f = setup(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    second = daily(client, f, 63)
    assert second.status_code == 200, second.text
    assert second.json()['result']['canonical_fills']
    return f, second.json()


def recover(client, f, index=64, headers=None):
    url = '/shadow-strategies/' + f['strategy']['id'] + '/recover'
    body = {'through_date':f['dates'][index], 'reason':'self-authored synthetic gap reconciliation'}
    return (client.post('/api/v1' + url, json=body, headers=headers)
            if headers else post(client, url, body))


def test_gap_exact_frozen_bytes_concurrency_and_scope(client, app, monkeypatch):
    f, previous = prepared(client, app, monkeypatch)
    before, used = [], []
    freeze, engine = inputs.freeze, shadow_engine.recover_missing_session
    def captured(*args, **kwargs):
        ref = freeze(*args, **kwargs)
        if kwargs.get('operation') == 'gap':
            before.append(inputs.encode(args[-1]))
            args[-1]['accepted_rows'] = []  # mutate caller, never saved bytes
        return ref
    def compute(**payload):
        used.append(inputs.encode(payload));return engine(**payload)
    monkeypatch.setattr(inputs, 'freeze', captured)
    monkeypatch.setattr(shadow_engine, 'recover_missing_session', compute)
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: recover(client, f), range(2)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert len(before) == len(used) == 1 and before == used
    assert sorted(r.json()['status'] for r in responses) == ['NO_MISSING_SESSIONS', 'RECONCILED']
    result = next(r.json()['items'][0] for r in responses if r.json()['items'])
    assert result['result']['canonical_fills'] == previous['result']['canonical_fills']
    assert result['result']['canonical_ledger'][:len(previous['result']['canonical_ledger'])] == previous['result']['canonical_ledger']
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?', (result['id'],)).fetchone()
        s = runtime.strategy(c, f['strategy']['id'])
        payload, envelope = inputs.for_run(c, s, row)
        assert inputs.encode(payload) == before[0] and envelope['operation'] == 'gap'
        with pytest.raises(HTTPException):inputs.read(c, result['decision_input_ref'], inputs.scope(s, row, 1, 'advance'))
        assert inputs.reserved_hash(payload, 'gap') != inputs.reserved_hash({**payload, 'recovered_at':'2099-01-01T00:00:00Z'}, 'gap')
        previous_changed = copy.deepcopy(payload);previous_changed['previous']['server_observed_at'] = '2001-01-01T00:00:00Z'
        assert inputs.reserved_hash(payload, 'gap') != inputs.reserved_hash(previous_changed, 'gap')
    assert table_counts(app.state.var_dir) == (3, 3, 3)


@pytest.mark.parametrize('fault', ['missing', 'decision', 'decision_time', 'batch_date', 'new_batch', 'fill'])
def test_gap_missing_input_or_forged_result_blocks_without_ledger(client, app, monkeypatch, fault):
    f, previous = prepared(client, app, monkeypatch)
    if fault == 'missing':
        monkeypatch.setattr(inputs, 'freeze', lambda *args, **kwargs:'sdi_missing')
    else:
        engine = shadow_engine.recover_missing_session
        def changed(**payload):
            result = engine(**payload)
            if fault == 'decision':result['actual_decision_at'] = result['server_observed_at']
            elif fault == 'decision_time':result['decision_time'] = result['server_observed_at']
            elif fault == 'batch_date':result['accepted_batches'][-1]['date'] = '2099-01-01'
            elif fault == 'new_batch':result['new_batch'] = {**result['new_batch'], 'date':'2099-01-01'}
            else:result['canonical_fills'] = result['canonical_fills'] + [copy.deepcopy(result['canonical_fills'][0])]
            result['state_sha256'] = digest({k:v for k,v in result.items() if k != 'state_sha256'})
            return result
        monkeypatch.setattr(shadow_engine, 'recover_missing_session', changed)
    response = recover(client, f)
    expected = 'SHADOW_INPUT_MISSING' if fault == 'missing' else 'SHADOW_INPUT_GAP_RESULT'
    assert response.status_code == 409 and response.json()['error']['code'] == expected
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state']['engine_result']['business_date'] == previous['trade_date']
    assert table_counts(app.state.var_dir)[2] == 2


@pytest.mark.parametrize('tamper', ['reference', 'operation'])
def test_recovery_cache_and_completed_gap_cannot_hide_missing_binding(client, app, monkeypatch, idem, tamper):
    f, _ = prepared(client, app, monkeypatch)
    result = recover(client, f, headers=idem)
    assert result.status_code == 200, result.text
    assert recover(client, f, headers=idem).json() == result.json()
    gap = result.json()['items'][0]
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT content FROM shadow_daily_runs WHERE id=?', (gap['id'],)).fetchone()
        content = json.loads(row[0])
        if tamper == 'reference':content['decision_input_ref'] = 'sdi_missing'
        else:content.pop('input_operation')
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(content), gap['id']))
    for response in (recover(client, f, headers=idem), recover(client, f),
                     client.get('/api/v1/daily-runs/' + gap['id'])):
        expected = 'SHADOW_INPUT_MISSING' if tamper == 'reference' else 'SHADOW_INPUT_OPERATION_BINDING'
        assert response.status_code == 409 and response.json()['error']['code'] == expected


def test_sync_gap_failure_retries_new_fence_but_cannot_change_operation(client, app, monkeypatch):
    f, _ = prepared(client, app, monkeypatch)
    with monkeypatch.context() as patch:
        original = inputs.link
        def failed(*args, **kwargs):
            original(*args, **kwargs);raise OSError('synthetic before commit')
        patch.setattr(inputs, 'link', failed)
        assert recover(client, f).status_code == 500
    assert table_counts(app.state.var_dir) == (3, 3, 2)
    wrong = daily(client, f, 64)
    assert wrong.status_code == 409 and wrong.json()['error']['code'] == 'SHADOW_INPUT_OPERATION_CHANGE'
    f['clock'][0] += timedelta(seconds=1)
    again = recover(client, f)
    assert again.status_code == 200, again.text
    gap = again.json()['items'][0]
    assert gap['fence'] == 2 and gap['status'] == 'RECONCILED_MISSING'
    assert again.json()['account_remains_paused'] is True
    assert table_counts(app.state.var_dir) == (4, 4, 3)
    with database(app.state.var_dir) as c:
        refs = c.execute(f'SELECT ref,fence FROM {inputs.BINDINGS} WHERE run_id=? ORDER BY fence', (gap['id'],)).fetchall()
        assert [r['fence'] for r in refs] == [1, 2] and refs[0]['ref'] != refs[1]['ref']
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/resume', {'reason':'synthetic gap reconciled'})
    assert daily(client, f, 65).status_code == 200


def test_failed_advance_cannot_be_reclassified_as_gap(client, app, monkeypatch):
    f, _ = prepared(client, app, monkeypatch)
    with monkeypatch.context() as patch:
        def failed(**payload):raise OSError('synthetic known compute failure')
        patch.setattr(shadow_engine, 'advance_shadow', failed)
        assert daily(client, f, 64).status_code == 500
    rejected = recover(client, f)
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'SHADOW_INPUT_OPERATION_CHANGE'
    assert table_counts(app.state.var_dir) == (3, 3, 2)
    assert daily(client, f, 64).status_code == 200


def test_synthetic_server_day_requires_past_gap_and_keeps_zero_credit(client, app, monkeypatch):
    from tests.test_shadow_inputs import opt_in
    from tests.test_shadow_runtime import prepare_live, set_live_day, live_observe
    f = opt_in(client, prepare_live(client, app, monkeypatch))
    for day in (62, 63):
        set_live_day(f, day);live_observe(client, app, f, day)
        assert post(client, '/shadow-runs', {'strategy_version':f['strategy']['id']}).status_code == 200
    set_live_day(f, 64)
    current_day = recover(client, f)
    assert current_day.status_code == 409 and current_day.json()['error']['code'] == 'SHADOW_RECOVERY_PAST_ONLY'
    assert table_counts(app.state.var_dir) == (2, 2, 2)
    set_live_day(f, 65)
    missing = recover(client, f)
    assert missing.status_code == 200, missing.text
    gap = missing.json()['items'][0]
    assert gap['result']['mode'] == 'SYNTHETIC_SHADOW' and gap['result']['effective_forward_days'] == 0
    assert gap['result']['actual_decision_at'] is None
    live_observe(client, app, f, 65)
    continued = post(client, '/shadow-runs', {'strategy_version':f['strategy']['id']})
    assert continued.status_code == 200, continued.text
    assert continued.json()['result']['effective_forward_days'] == 0
    assert table_counts(app.state.var_dir) == (4, 4, 4)


CASES = ('reservation_uncommitted', 'gap_uncommitted', 'committed_response_lost',
         'middle_committed_before_next', 'middle_committed_next_running')


def crash_phase(root, case, verify):
    root = Path(root)
    assert root == Path(os.environ['FROZEN_GAP_TEST_ROOT'])
    var = root/'new-synthetic-runtime'
    app = create_app(var)
    with pytest.MonkeyPatch.context() as patch, TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        if not verify:
            assert not (root/'fixture.json').exists()
            f, previous = prepared(client, app, patch)
            (root/'fixture.json').write_text(json.dumps({**f,'clock':[f['clock'][0].isoformat()]}))
            with database(var) as c:
                (root/'baseline.json').write_text(json.dumps(runtime.strategy(c, f['strategy']['id'])['state']))
            def kill(c, phase):
                assert c is None or c.in_transaction
                (root/'fault.json').write_text(json.dumps({'pid':os.getpid(),'case':case,'phase':phase,'transaction_open':c is not None}))
                os.kill(os.getpid(), signal.SIGKILL)
            event, save, checkpoint = runtime.event, runtime.save_run, runtime.checkpoint_session
            def reserved(c, account, kind, value):
                event(c, account, kind, value)
                if case == 'reservation_uncommitted' and kind == 'GAP_RECOVERY_RESERVED':kill(c,kind)
            def publication(c, row, value, status):
                if status == 'RECONCILED_MISSING':
                    if case == 'gap_uncommitted' or case == 'middle_committed_next_running' and row['trade_date'] == f['dates'][65]:
                        assert c.execute(f'SELECT 1 FROM {inputs.COMMITS} WHERE run_id=?',(row['id'],)).fetchone()
                        kill(c, 'GAP_RESULT_LINKED_UNCOMMITTED')
                return save(c, row, value, status)
            def acknowledged(directory, s, run):
                checkpoint(directory, s, run)
                with database(var) as c:
                    row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run,)).fetchone()
                    status, day = row['status'], row['trade_date']
                    if status == 'RECONCILED_MISSING':inputs.verify_existing(c, s, row)
                if status == 'RECONCILED_MISSING' and day == f['dates'][64] and case in ('committed_response_lost','middle_committed_before_next'):
                    kill(None, 'GAP_COMMITTED_BEFORE_RESPONSE_OR_NEXT_RESERVATION')
            patch.setattr(runtime, 'event', reserved)
            patch.setattr(runtime, 'save_run', publication)
            patch.setattr(runtime, 'checkpoint_session', acknowledged)
            target = 65 if case.startswith('middle_') else 64
            recover(client, f, target, headers={'Idempotency-Key':'original-gap-request'})
            raise AssertionError('crash injection not reached')

        f = json.loads((root/'fixture.json').read_text())
        f['clock'] = [datetime.fromisoformat(f['clock'][0]) + timedelta(hours=2)]
        patch.setattr(runtime, 'clock', lambda: f['clock'][0])
        baseline = json.loads((root/'baseline.json').read_text())
        with database(var) as c:
            assert c.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'
            s = runtime.strategy(c, f['strategy']['id'])
            runtime.check_history(c, f['account']['id'])
            runs = c.execute('SELECT * FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date',(s['id'],)).fetchall()
            for row in runs:inputs.verify_existing(c, s, row)
        expected = {'reservation_uncommitted':(2,2,2), 'gap_uncommitted':(3,3,2),
                    'committed_response_lost':(3,3,3), 'middle_committed_before_next':(3,3,3),
                    'middle_committed_next_running':(4,4,3)}[case]
        assert table_counts(var) == expected
        before = copy.deepcopy(s['state'])
        assert before['engine_result']['canonical_fills'] == baseline['engine_result']['canonical_fills']
        target = 65 if case.startswith('middle_') else 64
        unknown = recover(client, f, target, headers={'Idempotency-Key':'original-gap-request'})
        assert unknown.status_code == 409 and unknown.json()['error']['code'] == 'REQUEST_OUTCOME_UNKNOWN'
        unresolved = [r for r in runs if r['status'] == 'RUNNING']
        if unresolved:
            assert len(unresolved) == 1 and unresolved[0]['fence'] == 1
            for response in (recover(client,f,target),daily(client,f,66),
                post(client,'/shadow-accounts/'+f['account']['id']+'/resume',{'reason':'no crash takeover authority'})):
                assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_RUN_UNRESOLVED'
            preview = client.get('/api/v1/shadow-runs/'+unresolved[0]['id']+'/recovery-preview')
            assert preview.status_code == 200 and preview.json()['recovery_allowed'] is False
            assert 'SHADOW_STORAGE_ROLLBACK_UNPROVEN' in preview.json()['blockers']
            assert table_counts(var) == expected
        else:
            # Explicit new request only after inspecting the committed status;
            # this is never an automatic replay of a RUNNING attempt.
            current = client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']})
            assert current.status_code == 200
            resumed = recover(client,f,target)
            assert resumed.status_code == 200,resumed.text
            total = 4 if case.startswith('middle_') else 3
            assert table_counts(var) == (total,total,total)
            assert recover(client,f,target).json()['status'] == 'NO_MISSING_SESSIONS'
            assert table_counts(var) == (total,total,total)
            if case == 'committed_response_lost':
                f['clock'][0] += timedelta(seconds=1)
                next_day = daily(client,f,65)
                assert next_day.status_code == 200,next_day.text
                assert next_day.json()['fence'] == 1
        with database(var) as c:
            final = runtime.strategy(c,f['strategy']['id'])['state']['engine_result']
            runtime.check_history(c,f['account']['id'])
            assert c.execute('SELECT count(*) FROM shadow_daily_runs WHERE strategy_id=?',(s['id'],)).fetchone()[0] == c.execute('SELECT count(DISTINCT trade_date) FROM shadow_daily_runs WHERE strategy_id=?',(s['id'],)).fetchone()[0]
        fills = final['canonical_fills']
        assert len(fills) == len({r['fill_id'] for r in fills})
        assert fills[:len(baseline['engine_result']['canonical_fills'])] == baseline['engine_result']['canonical_fills']
        assert final['effective_forward_days'] == 0 and final['live_authorized'] is False
        (root/'verified.json').write_text(json.dumps({'case':case,'counts_before':expected,'counts_after':table_counts(var),
            'unresolved_kept_blocked':bool(unresolved),'real_days':0,'unique_fills':True,'state_sha256':final['state_sha256']}))


@pytest.mark.skipif(sys.platform != 'linux',reason='actual Linux SIGKILL; Windows not verified')
@pytest.mark.parametrize('case',CASES)
def test_sigkill_frozen_gap_transactions_and_cold_restart(tmp_path,case):
    repo = Path(__file__).resolve().parents[1]
    env = {**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'import-runtime'),
           'PYTHONPATH':str(repo)+os.pathsep+str(repo/'tests'),'PYTHONDONTWRITEBYTECODE':'1','FROZEN_GAP_TEST_ROOT':str(tmp_path)}
    args = [sys.executable,'-B',str(Path(__file__).resolve()),str(tmp_path),case]
    child = subprocess.run(args,env=env,cwd=repo,capture_output=True,text=True,timeout=50)
    (tmp_path/'interrupted.log').write_text(child.stdout+child.stderr)
    assert child.returncode == -signal.SIGKILL,(tmp_path/'interrupted.log').read_text()
    assert json.loads((tmp_path/'fault.json').read_text())['case'] == case
    verifier = subprocess.run(args+['verify'],env=env,cwd=repo,capture_output=True,text=True,timeout=40)
    (tmp_path/'verifier.log').write_text(verifier.stdout+verifier.stderr)
    assert verifier.returncode == 0,(tmp_path/'verifier.log').read_text()
    (tmp_path/'process-exits.json').write_text(json.dumps({'crash':child.returncode,'verifier':verifier.returncode}))


if __name__ == '__main__':crash_phase(sys.argv[1],sys.argv[2],len(sys.argv)>3)
