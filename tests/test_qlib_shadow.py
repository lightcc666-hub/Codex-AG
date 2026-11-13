"""Actual published Qlib JSON model drives the existing synthetic DAY ledger."""
from copy import deepcopy
from datetime import timedelta
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest
from fastapi import HTTPException
from apps.api import models, qlib_research as qr, shadow_engine as engine, shadow_runtime as runtime
from apps.api.core import database, digest
from tests import test_shadow_runtime as legacy
from tests.test_portfolio_research import ok, post


def prepared(client, app, monkeypatch):
    original = legacy.train_model
    def train(c, a, payload):
        rows = models.load_rows(a.state.var_dir, payload['dataset_id'])
        return original(c, a, {**payload, 'framework': 'qlib', 'max_rows': 2000,
            'factors': ['momentum', 'volatility', 'volume_ratio'], 'lookback': 5,
            'candidate_alphas': [.1, 1., 10.], 'qlib_session_dates': sorted({r['date'] for r in rows})})
    with monkeypatch.context() as m:
        m.setattr(legacy, 'train_model', train)
        f = legacy.prepare_shadow(client, app, monkeypatch)
    f['model'] = f['strategy']['content']['model']
    assert f['model']['model_type'] == 'qlib_ridge'
    return f


def state(app, f):
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id'])['state']
        n = c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'", (f['account']['id'],)).fetchone()[0]
        return deepcopy(s), n


def test_published_qlib_day_cash_fees_ids_and_no_inference_fit(client, app, monkeypatch, tmp_path):
    f = prepared(client, app, monkeypatch)
    from qlib.data.dataset.processor import ZScoreNorm
    monkeypatch.setattr(ZScoreNorm, 'fit', lambda *a, **k: pytest.fail('SHADOW_MUST_NOT_REFIT'))
    monkeypatch.setattr(models, 'labelled_splits', lambda *a, **k: pytest.fail('INFERENCE_MUST_NOT_READ_LABELS'))
    first = legacy.daily(client, f, 62); assert first.status_code == 200, first.text
    second = legacy.daily(client, f, 63); assert second.status_code == 200, second.text
    value = second.json(); result = value['result']; batch = result['new_batch']
    assert batch['research_framework']['name'] == 'qlib'
    assert not batch['labels_used_for_inference'] and not batch['refit_performed']
    records = [{'date': batch['date'], 'symbol': t['symbol'], 'x': t['feature_values']} for t in batch['feature_evidence']]
    assert [r['score'] for r in batch['rows']] == qr.predict_artifact(f['model'], records)
    assert result['canonical_fills'] and result['evaluation']['status'] == 'EXACT'
    assert result['canonical_ledger'][:len(first.json()['result']['canonical_ledger'])] == first.json()['result']['canonical_ledger']
    assert result['reconciliation']['cash_cents'] == sum(x['cash_delta_cents'] for x in result['canonical_ledger'])
    assert len({x['event_id'] for x in result['canonical_ledger']}) == len(result['canonical_ledger'])
    assert legacy.daily(client, f, 63).json() == value
    assert state(app, f)[1] == 2
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][63]})
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    review = ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})
    assert review['content']['effective_real_observation_days'] == 0 and not review['content']['live_permission']
    (tmp_path/'qlib-day-result.json').write_text(json.dumps({'day': value, 'review': review, 'report': report}, ensure_ascii=False))


def test_transaction_interruption_retry_same_day_and_response_loss(client, app, monkeypatch):
    f = prepared(client, app, monkeypatch); assert legacy.daily(client, f, 62).status_code == 200
    before = state(app, f); original = runtime.save_run
    def interrupted(c, row, content, status, **kw):
        value = original(c, row, content, status, **kw)
        if status == 'COMPLETED': raise ValueError('SELF_AUTHORED_AFTER_DAY_WRITES_BEFORE_COMMIT')
        return value
    with monkeypatch.context() as m:
        m.setattr(runtime, 'save_run', interrupted)
        failed = legacy.daily(client, f, 63); assert failed.status_code == 500
    assert state(app, f) == before
    runs = client.get('/api/v1/daily-runs', params={'strategy_version':f['strategy']['id']}).json()['items']
    failed = next(r for r in runs if r['trade_date'] == f['dates'][63]); assert failed['status'] == 'FAILED'
    recovered = legacy.daily(client, f, 63); assert recovered.status_code == 200, recovered.text
    value = recovered.json(); assert value['id'] == failed['id'] and value['fence'] == 2
    assert legacy.daily(client, f, 63).json() == value
    assert state(app, f)[1] == 2


@pytest.mark.parametrize('mutation', ['withdraw', 'artifact'])
def test_model_source_or_bytes_changed_during_compute_rolls_back(client, app, monkeypatch, mutation):
    f = prepared(client, app, monkeypatch); assert legacy.daily(client, f, 62).status_code == 200
    before = state(app, f); original = engine.advance_shadow
    def changed(**payload):
        result = original(**payload)
        if mutation == 'withdraw':
            ds = f['strategy']['content']['training_dataset_id']; meta = models.get_dataset_manifest(app.state.var_dir, ds)
            response = post(client, '/data/snapshots/' + ds + '/withdraw', {'reason':'self-authored withdrawal', 'expected_sha256':meta['sha256'], 'expected_event_id':None})
            assert response.status_code == 201, response.text
        else:
            detail = models._detail(app.state.var_dir, f['config']['model_experiment_id'])
            path = app.state.var_dir/detail['artifact']['path']
            path.write_bytes(path.read_bytes() + b' ')
        return result
    monkeypatch.setattr(engine, 'advance_shadow', changed)
    # Scheduler entry is outside the HTTP mutation lock; the independent
    # withdrawal is a real API request while computation is in flight.
    f['clock'][0]+=timedelta(seconds=1)
    with pytest.raises(HTTPException) as caught:
        runtime.advance(app.state.var_dir, f['strategy']['id'], f['dates'][63])
    assert caught.value.status_code == 409
    assert caught.value.detail['code'] == ('DATASET_REVOKED' if mutation == 'withdraw' else 'MODEL_ARTIFACT_INTEGRITY')
    assert state(app, f) == before


def test_contract_environment_calendar_and_future_model_fail_closed(client, app, monkeypatch):
    f = prepared(client, app, monkeypatch)
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id']); a = runtime.account(c, f['account']['id'])
        frozen, _ = runtime._frozen_state(s, a, runtime.day_time_at(f['dates'][62], '16:00').isoformat())
    for change, code in [
        (lambda x: x['model_config'].update(framework='native_ridge', qlib_session_dates=None), 'SHADOW_MODEL_FRAMEWORK_MISMATCH'),
        (lambda x: x['session_dates'].remove(x['model_config']['qlib_session_dates'][10]), 'SHADOW_QLIB_TRAINING_CALENDAR_MISMATCH'),
        (lambda x: x['model']['qlib_state'].update(model_class='arbitrary.Pickle'), 'QLIB_ARTIFACT_CONTRACT')]:
        bad = deepcopy(frozen); change(bad); bad['model_sha256'] = digest(bad['model'])
        with pytest.raises(HTTPException) as caught: engine._validate(bad)
        assert caught.value.detail['code'] == code
    bad = deepcopy(frozen); bad['model']['information_available_at'] = f['dates'][65]+'T16:00:00+08:00'; bad['model_sha256'] = digest(bad['model'])
    rows = models.load_rows(app.state.var_dir, f['data']['id']); rows = [r for r in rows if r['date'] <= f['dates'][62]]
    with pytest.raises(HTTPException) as caught:
        engine.advance_shadow(bad, [], [], new_rows=rows, session_date=f['dates'][62], server_decision_at=f['dates'][62]+'T16:00:00+08:00', mode='BACKFILL')
    assert caught.value.detail['code'] == 'SHADOW_MODEL_NOT_KNOWN_AT_DECISION'
    with monkeypatch.context() as m:
        m.setattr(qr, 'dependencies', lambda: (_ for _ in ()).throw(ImportError('self-authored unavailable')))
        response = legacy.daily(client, f, 62)
        assert response.status_code == 503 and 'QLIB_DEPENDENCIES_UNAVAILABLE' in response.text
    assert state(app, f) == (None, 0)
    response = post(client, '/shadow-strategies', {**f['config'], 'compute_mode':'SUBPROCESS_SYNTHETIC'})
    assert response.status_code == 422 and 'SHADOW_QLIB_COMPUTE_MODE_UNVERIFIED' in response.text


def test_fresh_process_reopens_day_state_without_refit_or_duplicate(client, app, monkeypatch, tmp_path):
    f = prepared(client, app, monkeypatch)
    child = '''import sys,os,json,uuid
from pathlib import Path
root=Path(sys.argv[1]).resolve()
assert os.environ['ASHARE_VAR_DIR']==str(root)
def guard(event,args):
 if event in ('socket.connect','socket.bind'):raise RuntimeError('NETWORK_FORBIDDEN')
 if event=='open' and not isinstance(args[0],int):
  p=Path(os.fsdecode(args[0])).absolute().resolve()
  if p.is_relative_to(Path(sys.argv[5])):raise RuntimeError('DEFAULT_VAR_FORBIDDEN')
  if (any(c in (args[1] or '') for c in 'wax+') or (args[2] or 0)&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)) and str(p)!='/dev/null' and not p.is_relative_to(root):raise RuntimeError('WRITE_OUTSIDE_FIXTURE')
sys.addaudithook(guard)
from datetime import datetime,timezone
from apps.api.main import create_app
from apps.api import shadow_runtime
from fastapi.testclient import TestClient
from qlib.data.dataset.processor import ZScoreNorm
def forbidden(*a,**k):raise RuntimeError('RESTORE_MUST_NOT_REFIT')
ZScoreNorm.fit=forbidden
shadow_runtime.clock=lambda:datetime(2026,10,11,8,0,int(sys.argv[6]),tzinfo=timezone.utc)
app=create_app(root)
with TestClient(app) as client:
 client.headers['Authorization']='Bearer '+app.state.tokens['owner']
 response=client.post('/api/v1/shadow-runs',json={'strategy_version':sys.argv[2],'trade_date':sys.argv[3]},headers={'Idempotency-Key':str(uuid.uuid4())})
 assert response.status_code==200,response.text
 Path(sys.argv[4]).write_text(json.dumps(response.json()))
'''
    logs=[]; values=[]
    for attempt, day in enumerate([62, 63, 63]):
        root=tmp_path/f'child-{attempt}';root.mkdir(); output=tmp_path/f'child-result-{attempt}.json'
        env={**os.environ,'ASHARE_VAR_DIR':str(app.state.var_dir),'TMPDIR':str(root),'TMP':str(root),'TEMP':str(root),
            'MPLCONFIGDIR':str(root/'mpl'),'XDG_CACHE_HOME':str(root/'cache'),'IPYTHONDIR':str(root/'ipython')}
        result=subprocess.run([sys.executable,'-B','-c',child,str(app.state.var_dir),f['strategy']['id'],f['dates'][day],str(output),str(Path(models.__file__).resolve().parents[2]/'var'),str(attempt)],
            cwd=Path(models.__file__).resolve().parents[2],env=env,capture_output=True,text=True,timeout=40)
        (tmp_path/f'child-{attempt}.log').write_text(result.stdout+result.stderr)
        assert result.returncode==0,result.stdout+result.stderr
        values.append(json.loads(output.read_text())); logs.append({'exit_code':result.returncode,'day':f['dates'][day]})
    assert values[1]==values[2] and values[1]['result']['canonical_fills']
    assert state(app,f)[1]==2
    assert values[1]['result']['effective_forward_days']==0
    (tmp_path/'restart-summary.json').write_text(json.dumps({'processes':logs,'ledger':values[1]['result']['canonical_ledger']}))


@pytest.mark.parametrize('fault', ['expired_lease', 'uncertain_interrupt'])
def test_expired_or_unknown_execution_cannot_publish_or_force_recover(client, app, monkeypatch, fault):
    f=prepared(client,app,monkeypatch);original=engine.advance_shadow
    def stop(**payload):
        result=original(**payload)
        if fault=='uncertain_interrupt':raise KeyboardInterrupt('self-authored uncertain termination before commit')
        f['clock'][0]+=timedelta(seconds=runtime.LEASE_SECONDS+1)
        return result
    with monkeypatch.context() as m:
        m.setattr(engine,'advance_shadow',stop)
        if fault=='uncertain_interrupt':
            with pytest.raises(KeyboardInterrupt):runtime.advance(app.state.var_dir,f['strategy']['id'],f['dates'][62])
        else:
            response=legacy.daily(client,f,62)
            assert response.status_code==409 and 'SHADOW_STALE_FENCE' in response.text
    assert state(app,f)==(None,0)
    if fault=='uncertain_interrupt':
        response=legacy.daily(client,f,62)
        assert response.status_code==200 and response.json()['status']=='RUNNING'
        assert response.json()['fence']==1 and 'result' not in response.json()
        f['clock'][0]+=timedelta(seconds=runtime.LEASE_SECONDS+1)
        same=legacy.daily(client,f,62)
        assert same.status_code==200 and same.json()['status']=='RUNNING' and same.json()['fence']==1
        next_day=legacy.daily(client,f,63)
        assert next_day.status_code==409 and 'UNRESOLVED' in next_day.text
        with database(app.state.var_dir) as c:
            assert c.execute('SELECT status FROM shadow_daily_runs WHERE strategy_id=?',(f['strategy']['id'],)).fetchone()[0]=='RUNNING'
