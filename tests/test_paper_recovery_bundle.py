"""Real synthetic paper execution, durable missing-day recovery and cold replay."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import HTTPException

from apps.api.core import digest, database
from apps.api.paper_recovery_bundle import export_bundle, replay_bundle
from tests.test_shadow_runtime import prepare_shadow, daily
from tests.test_portfolio_research import ok

SCRIPT = Path(__file__).resolve().parents[1]/'scripts/paper-recovery-bundle.py'


def prepare(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    for index in (62, 63, 65):
        response = daily(client, f, index)
        assert response.status_code == 200, response.text
        assert response.json()['status'] == 'COMPLETED'
    # Day64 is reconciled as missing, without fabricating an old decision/fill.
    runs = client.get('/api/v1/daily-runs', params={'strategy_version':f['strategy']['id']}).json()['items']
    missing = next(r for r in runs if r['trade_date'] == f['dates'][64])
    assert missing['status'] == 'RECONCILED_MISSING' and missing['actual_decision_at'] is None
    ok(client, '/shadow-accounts/'+f['account']['id']+'/pause', {'reason':'export synthetic recovery evidence'})
    return f


def test_cold_process_export_and_replay_after_real_synthetic_paper_recovery(client, app, monkeypatch, tmp_path):
    f = prepare(client, app, monkeypatch)
    bundle_path, result_path = tmp_path/'paper.json', tmp_path/'replayed.json'
    empty = tmp_path/'empty'; empty.mkdir()
    env = {k:v for k,v in os.environ.items() if not k.startswith('ASHARE_')}
    env['ASHARE_VAR_DIR'] = str(tmp_path/'must-not-create-runtime')
    def cli(*args):
        return subprocess.run([sys.executable,str(SCRIPT),*map(str,args)],cwd=empty,env=env,capture_output=True,text=True,timeout=60)
    exported = cli('export','--var-dir',app.state.var_dir,'--strategy-id',f['strategy']['id'],'--output',bundle_path)
    assert exported.returncode == 0, exported.stdout+exported.stderr
    packet = json.loads(bundle_path.read_text()); anchor = json.loads(exported.stdout)['bundle_sha256']
    assert packet['bundle_sha256'] == anchor
    assert all(token not in bundle_path.read_text() for token in app.state.tokens.values())
    replay = cli('replay','--input',bundle_path,'--expected-sha256',anchor,'--output',result_path)
    assert replay.returncode == 0, replay.stdout+replay.stderr
    result = json.loads(result_path.read_text())
    assert result['status'] == 'EXACT' and len(result['verified_steps']) == 4
    assert [s['operation'] for s in result['verified_steps']] == ['OBSERVED','OBSERVED','MISSING_SESSION','OBSERVED']
    assert result['effective_real_observation_days'] == 0 and result['live_permission'] is False
    assert result['resume_authorized'] is False and result['database_restored'] is False
    assert not (tmp_path/'must-not-create-runtime').exists()
    assert not list(empty.iterdir())
    prior = result_path.read_bytes()
    duplicate = cli('replay','--input',bundle_path,'--expected-sha256',anchor,'--output',result_path)
    assert duplicate.returncode == 2 and result_path.read_bytes() == prior
    health = client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').json()
    assert health['paused'] is True and health['integrity']['status'] == 'VERIFIED'


def test_external_anchor_and_rehashed_economic_tampering_rejected(client, app, monkeypatch):
    f = prepare(client, app, monkeypatch); packet = export_bundle(app.state.var_dir, f['strategy']['id'])
    with pytest.raises(ValueError, match='EXTERNAL_ANCHOR_MISMATCH'):
        replay_bundle(packet, expected_sha256='0'*64)
    changed = copy.deepcopy(packet)
    changed['bundle']['steps'][-1]['expected']['account_state']['cash_cents'] += 1
    changed['bundle_sha256'] = digest(changed['bundle'])
    with pytest.raises(ValueError, match='PAPER_NUMERICAL_REPLAY_MISMATCH'):
        replay_bundle(changed, expected_sha256=changed['bundle_sha256'])
    changed = copy.deepcopy(packet); changed['bundle']['account_id'] = 'foreign-account'
    changed['bundle_sha256'] = digest(changed['bundle'])
    with pytest.raises(ValueError, match='BUNDLE_IDENTITY_MISMATCH'):
        replay_bundle(changed, expected_sha256=changed['bundle_sha256'])
    changed = copy.deepcopy(packet); changed['bundle']['steps'][1]['run_id'] = changed['bundle']['steps'][0]['run_id']
    changed['bundle_sha256'] = digest(changed['bundle'])
    with pytest.raises(ValueError, match='DAILY_IDENTITY_MISMATCH'):
        replay_bundle(changed, expected_sha256=changed['bundle_sha256'])


def test_paused_attempt_is_disclosed_not_replayed_as_completed(client, app, monkeypatch):
    f = prepare(client, app, monkeypatch)
    response = daily(client, f, 66)
    assert response.status_code == 200 and response.json()['status'] == 'PAUSED'
    packet = export_bundle(app.state.var_dir, f['strategy']['id'])
    result = replay_bundle(packet, expected_sha256=packet['bundle_sha256'])
    assert len(result['verified_steps']) == 4
    assert result['unreplayed_records'] == [{'run_id': response.json()['id'],
        'business_date':f['dates'][66], 'status':'PAUSED'}]


def test_missing_recovery_step_cannot_be_silently_skipped(client, app, monkeypatch):
    f = prepare(client, app, monkeypatch); packet = export_bundle(app.state.var_dir, f['strategy']['id'])
    packet['bundle']['steps'].pop(2); packet['bundle_sha256'] = digest(packet['bundle'])
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        replay_bundle(packet, expected_sha256=packet['bundle_sha256'])
    assert error.value.detail['code'] == 'SHADOW_SKIPPED_SESSION_REQUIRES_EXPLICIT_MISSING_RUN'


def test_active_account_and_inflight_run_block_export(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch); daily(client, f, 62)
    with pytest.raises(ValueError, match='PAUSED_UNSCHEDULED_ACCOUNT_REQUIRED'):
        export_bundle(app.state.var_dir, f['strategy']['id'])
    ok(client, '/shadow-accounts/'+f['account']['id']+'/pause', {'reason':'test'})
    with database(app.state.var_dir) as c:
        c.execute("UPDATE shadow_daily_runs SET status='RUNNING' WHERE strategy_id=?", (f['strategy']['id'],))
    with pytest.raises(ValueError, match='INFLIGHT_RUN_BLOCKS_EXPORT'):
        export_bundle(app.state.var_dir, f['strategy']['id'])


def test_daily_result_tampering_detected_against_commit_event(client, app, monkeypatch):
    f = prepare(client, app, monkeypatch)
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT id,content FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date LIMIT 1', (f['strategy']['id'],)).fetchone()
        value = json.loads(row['content']); value['result']['account_state']['cash_cents'] += 1
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?', (json.dumps(value), row['id']))
    # Mandatory runtime history admission now rejects before exporter checks.
    with pytest.raises(HTTPException) as rejected:
        export_bundle(app.state.var_dir, f['strategy']['id'])
    assert rejected.value.status_code == 409
    assert rejected.value.detail['code'] == 'SHADOW_DAILY_COMMIT_INTEGRITY'


@pytest.mark.parametrize('change', ['status', 'delete', 'fence'])
def test_committed_daily_history_cannot_be_hidden_or_reidentified(client, app, monkeypatch, change):
    f = prepare(client, app, monkeypatch)
    with database(app.state.var_dir) as c:
        identifier = c.execute('SELECT id FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date LIMIT 1',
                               (f['strategy']['id'],)).fetchone()[0]
        if change == 'status': c.execute("UPDATE shadow_daily_runs SET status='DEFERRED' WHERE id=?", (identifier,))
        elif change == 'delete': c.execute('DELETE FROM shadow_daily_runs WHERE id=?', (identifier,))
        else: c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE id=?', (identifier,))
    with pytest.raises(HTTPException) as rejected:
        export_bundle(app.state.var_dir, f['strategy']['id'])
    assert rejected.value.status_code == 409
    assert rejected.value.detail['code'] == 'SHADOW_DAILY_COMMIT_INTEGRITY'


@pytest.mark.parametrize('content', ['{"bundle":{},"bundle":{}}', '{"x":NaN}'])
def test_cli_rejects_ambiguous_input_without_output(tmp_path, content):
    source = tmp_path/'input.json'; source.write_text(content); target = tmp_path/'output.json'
    result = subprocess.run([sys.executable,str(SCRIPT),'replay','--input',str(source),
        '--expected-sha256','a'*64,'--output',str(target)],cwd=tmp_path,capture_output=True,text=True,timeout=15)
    assert result.returncode == 2 and not target.exists()
