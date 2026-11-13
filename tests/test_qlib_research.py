"""Run with the locked Qlib research environment; never substitutes fake Qlib."""
from copy import deepcopy
from decimal import Decimal
import json
import math
from pathlib import Path
import os

import numpy as np
import pytest

from apps.api import data, qlib_research as qr


def payload():
    sample = data.demo_payload().model_dump(mode='json')
    # Existing, fully self-authored fixture; no provider or real-user values.
    return {'synthetic': True, 'source': sample['source'], 'rows': sample['rows'],
            'session_dates': sorted({r['date'] for r in sample['rows']})}


def test_actual_qlib_training_inference_reference_and_unknown_labels():
    sample = payload(); original = deepcopy(sample)
    result = qr.QlibResearchAdapter().run(sample)
    assert sample == original
    assert result['identity']['environment']['pyqlib'] == '0.9.7'
    assert result['qlib']['model_class'] == 'qlib.contrib.model.linear.LinearModel'
    assert result['comparison']['inference_count'] > result['comparison']['test_label_count']
    assert result['comparison']['unlabelled_inference_count'] == 6
    assert result['qlib']['include_valid'] is False
    assert result['qlib']['selected_alpha'] == result['reference']['selected_alpha']
    assert result['comparison']['maximum_absolute_score_difference'] < 1e-10
    assert result['qlib']['processor']['mean'] == pytest.approx(result['reference']['parameters']['mean'])
    assert result['qlib']['processor']['scale'] == pytest.approx(result['reference']['parameters']['scale'])
    assert result['qlib']['predictions'][-1]['rows'][0]['date'] == sample['session_dates'][-1]
    assert all(not b['trading_authorized'] and b['synthetic'] for b in result['qlib']['predictions'])
    assert result['boundaries']['effective_forward_days'] == 0 and not result['boundaries']['published']
    if target := os.getenv('QLIB_TEST_RESULT'):
        Path(target).write_text(json.dumps(result, ensure_ascii=False, indent=2))


def test_future_test_values_never_change_fit_or_alpha_and_late_features_are_not_backfilled():
    sample = payload(); first = qr.QlibResearchAdapter().run(sample)
    test_start = first['identity']['split_protocol']['partitions']['test']['start_date']
    changed = deepcopy(sample)
    for i, row in enumerate(changed['rows']):
        if row['date'] >= test_start:
            for field in ('open', 'high', 'low', 'close'): row[field] = str(Decimal(row[field]) * (2 if i % 2 else 3))
            row['volume'] *= 2
    after = qr.QlibResearchAdapter().run(changed)
    for key in ('coefficients', 'intercept', 'selected_alpha', 'processor', 'candidates'):
        assert first['qlib'][key] == after['qlib'][key]
    assert first['qlib']['predictions'][-1]['rows'] != after['qlib']['predictions'][-1]['rows']
    late = deepcopy(sample)
    late['rows'][-1]['available_at'] = '2025-05-01T00:00:00+08:00'
    result = qr.QlibResearchAdapter().run(late)
    assert result['excluded_samples']['late_or_unavailable'] == 1
    assert late['rows'][-1]['symbol'] not in [r['symbol'] for r in result['qlib']['predictions'][-1]['rows']]


def test_frozen_partition_label_boundaries_and_source_rejection():
    sample = payload()
    config, records, splits, protocol, inference, excluded, information, frozen, quality = qr.prepare(sample)
    assert protocol['gap_sessions'] == 2
    for part, samples in splits.items():
        assert all(r['date'] < r['entry_date'] < r['label_end'] <= protocol['partitions'][part]['end_date'] for r in samples)
    assert all('label' not in r for r in inference)
    for alter, code in (
        (lambda p: p.update(synthetic=False), 'QLIB_SYNTHETIC_STAGE_ONLY'),
        (lambda p: p['rows'].append(deepcopy(p['rows'][0])), 'QLIB_DUPLICATE_ROW'),
        (lambda p: p['rows'][0].update(company_action='UNKNOWN'), 'QLIB_ACTIONS_UNSUPPORTED'),
        (lambda p: p['session_dates'].reverse(), 'QLIB_SESSION_AXIS'),
        (lambda p: p['rows'][0].pop('trade_status'), 'QLIB_EXPLICIT_DAILY_FACTS'),
        (lambda p: p['rows'][0].pop('volume_unit'), 'QLIB_EXPLICIT_DAILY_FACTS'),
        (lambda p: p['rows'][0].update(high='1'), 'INVALID_OHLC'),
        (lambda p: p['rows'][0].update(available_at='2025-01-02T09:00:00+08:00'), 'FUTURE_LEAKAGE'),
        (lambda p: p['rows'][0].update(event_time='2025-01-03T15:00:00+08:00'), 'EVENT_DATE_MISMATCH'),
        (lambda p: p['rows'][0].update(trade_status='SUSPENDED'), 'INVALID_TRADE_STATUS'),
    ):
        bad = deepcopy(sample); alter(bad)
        with pytest.raises(ValueError, match=code): qr.prepare(bad)


def test_equivalent_mixed_timezones_normalize_without_invented_receipt():
    from datetime import datetime, timezone, timedelta
    sample = payload(); equivalent = deepcopy(sample)
    for i, row in enumerate(equivalent['rows']):
        row['available_at'] = datetime.fromisoformat(row['available_at']).astimezone(timezone(timedelta(hours=(-5 if i % 2 else 8)))).isoformat()
    first, second = [qr.QlibResearchAdapter().run(p) for p in (sample, equivalent)]
    assert first['identity']['input_sha256'] != second['identity']['input_sha256']
    assert first['identity']['normalized_rows_sha256'] == second['identity']['normalized_rows_sha256']
    assert first['identity']['training_samples_sha256'] == second['identity']['training_samples_sha256']
    assert first['qlib']['coefficients'] == second['qlib']['coefficients']
    rows, _ = qr.validated_rows(equivalent['rows'])
    assert all(r['ingested_at'] is None and r['event_time'] is None for r in rows)


def test_prediction_keys_and_nonfinite_are_rejected():
    import pandas as pd
    rows = [{'date': '2025-01-01', 'symbol': 'SH.600000'}, {'date': '2025-01-02', 'symbol': 'SH.600000'}]
    idx = pd.MultiIndex.from_tuples([(pd.Timestamp(r['date']), r['symbol']) for r in rows])
    assert qr.aligned_scores(pd.Series([1, 2], index=idx), rows) == [1, 2]
    with pytest.raises(ValueError, match='QLIB_PREDICTION_INDEX'): qr.aligned_scores(pd.Series([2, 1], index=idx[::-1]), rows)
    with pytest.raises(ValueError, match='QLIB_NONFINITE_PREDICTION'): qr.aligned_scores(pd.Series([float('nan'), 1], index=idx), rows)


def test_common_execution_fees_cash_holdings_identity_and_replay():
    from datetime import date, timedelta
    sample = payload()
    for row in sample['rows']:
        row['limit_up_price'] = str((Decimal(row['close']) * Decimal('1.2')).quantize(Decimal('.01')))
        row['limit_down_price'] = str((Decimal(row['close']) * Decimal('.8')).quantize(Decimal('.01')))
    result = qr.QlibResearchAdapter().run(sample)
    dates = sample['session_dates']; symbols = sorted({r['symbol'] for r in sample['rows']})
    decision = result['qlib']['predictions'][0]['decision_time']
    end = dates[dates.index(decision[:10]) + 5]
    known = '2025-01-01T00:00:00+08:00'
    ref = {'name': 'self-authored calendar', 'source': 'self-authored', 'source_version': 'v1',
           'license': 'synthetic test only', 'source_document': 'fixture://not-exchange-certified',
           'synthetic': True, 'provenance': 'synthetic_fixture', 'coverage_start': dates[0],
           'coverage_end': dates[-1], 'instruments': [], 'calendar': []}
    for symbol in symbols:
        ex, code = symbol.split('.')
        interval = {'effective_from': dates[0], 'effective_to': None, 'available_at': known}
        ref['instruments'].append({'instrument_id': 'ins_' + code, 'exchange': ex, 'local_code': code,
            'security_type': 'STOCK', 'board': 'MAINBOARD', 'currency': 'CNY', 'listed_at': dates[0],
            'delisted_at': None, 'name_history': [{**interval, 'name': 'self-authored'}],
            'status_history': [{**interval, 'status': 'TRADING'}]})
    day = date.fromisoformat(dates[0])
    while day <= date.fromisoformat(dates[-1]):
        for ex in ('SH', 'SZ'):
            ref['calendar'].append({'exchange': ex, 'date': day.isoformat(), 'is_open': day.isoformat() in dates,
                                    'available_at': known, 'reason': 'self-authored, not exchange calendar'})
        day += timedelta(days=1)
    rule = {'rule_id': 'assumed-mainboard', 'symbols': symbols, 'board': 'MAINBOARD',
            'effective_from': dates[0], 'effective_to': (day + timedelta(days=1)).isoformat(), 'available_at': known,
            'tplus_sessions': 1, 'buy_lot_size': 100, 'sell_lot_size': 100, 'allow_odd_lot_full_exit': True,
            'tick_size': '0.01', 'commission_rate_buy': '.0003', 'commission_rate_sell': '.0003',
            'min_commission_cny_buy': '5', 'min_commission_cny_sell': '5', 'stamp_rate_buy': '0',
            'stamp_rate_sell': '.0005', 'transfer_rate_buy': '0', 'transfer_rate_sell': '0',
            'account_agreement': 'SYNTHETIC_GOLDEN_NOT_REAL_ACCOUNT'}
    rules = {'id': 'rules-fixture', 'version': 1, 'provenance': 'SYNTHETIC_ASSUMPTION', 'rules': [rule]}
    policy = {'id': 'policy-fixture', 'version': 1, 'strategy_version': 'equal-fixture-v1', 'top_n': 2,
              'allowed_symbols': symbols, 'max_weight': '1', 'cash_buffer': '.05', 'max_participation': '1',
              'slippage_bps': '0', 'valid_until': end + 'T16:00:00+08:00', 'session_close_time': '15:00', 'data_cutoff_time': '16:00'}
    account = {'id': 'account-fixture', 'version': 1, 'as_of': decision, 'cash_cny': '100000',
               'frozen_cash_cny': '0', 'lots': []}
    args = (result, sample['rows'], ref, rules, policy, account, end)
    comparison = qr.compare_portfolios(*args)
    assert comparison == qr.compare_portfolios(*args)
    q, native = [comparison['reports'][k]['report'] for k in ('qlib', 'reference')]
    # Model/batch identity intentionally changes audit event IDs, not balances.
    balances = lambda report: [{k: v for k, v in point.items() if k != 'ledger_event_ids'} for point in report['nav']]
    assert len(q['fills']) > 0 and balances(q) == balances(native) and q['metrics'] == native['metrics']
    for report in (q, native):
        assert all(point['ledger_event_ids'] == [e['event_id'] for e in report['ledger'] if e['date'] == point['date']]
                   for point in report['nav'])
    project = lambda report: [(f['date'], f['symbol'], f['side'], f['quantity'], f['fee_cny']) for f in report['fills']]
    assert project(q) == project(native)
    assert {f['order_id'] for f in q['fills']} <= {o['order_id'] for o in q['orders']}
    assert {o['order_id'] for o in q['orders']}.isdisjoint({o['order_id'] for o in native['orders']})
    assert sum(e['cash_delta_cents'] for e in q['ledger']) == int(Decimal(q['nav'][-1]['cash_cny']) * 100)
    for f in q['fills']:
        assert Decimal(f['fee_cny']) == sum(Decimal(v) for v in f['fee_components'].values())
    if target := os.getenv('QLIB_TEST_RESULT'):
        Path(target).with_suffix('.execution.json').write_text(json.dumps(comparison, ensure_ascii=False, indent=2))
    altered = deepcopy(result); altered['qlib']['predictions'][0]['rows'][0]['score'] += 1
    with pytest.raises(ValueError, match='QLIB_RESULT_IDENTITY'): qr.compare_portfolios(altered, *args[1:])
    changed = deepcopy(sample['rows']); changed[-1]['volume'] += 1
    with pytest.raises(ValueError, match='QLIB_EXECUTION_INPUT_CHANGED'): qr.compare_portfolios(result, changed, *args[2:])


def test_cli_actual_demo_and_no_overwrite(tmp_path):
    from scripts.run_qlib_research import main
    destination = tmp_path / 'research'
    previous = os.environ['ASHARE_VAR_DIR']
    try:
        assert main(['--demo', '--output', str(destination)]) == 0
        result = json.loads((destination / 'research.json').read_text())
        assert result['qlib']['model_class'] == 'qlib.contrib.model.linear.LinearModel'
        assert not (destination / 'unused-var').exists()
        before = (destination / 'research.json').read_bytes()
        with pytest.raises(SystemExit) as exc: main(['--demo', '--output', str(destination)])
        assert exc.value.code == 2 and before == (destination / 'research.json').read_bytes()
    finally:
        os.environ['ASHARE_VAR_DIR'] = previous


def test_managed_api_worker_publish_reload_predict_and_fencing(client, app, tmp_path, monkeypatch):
    import subprocess
    import sys
    import uuid
    from apps.api import models
    from apps.api.core import digest
    def post(path, body, *, worker=False, key=None):
        headers = {'Idempotency-Key': key or str(uuid.uuid4())}
        if worker: headers['Authorization'] = 'Bearer ' + app.state.tokens['research_worker']
        return client.post('/api/v1' + path, json=body, headers=headers)
    demo = post('/datasets/demo', {}); assert demo.status_code == 201, demo.text
    dataset = demo.json()['id']
    created = post('/model-experiments', {'dataset_id': dataset, 'framework': 'qlib', 'max_rows': 2000,
                                        'qlib_session_dates': payload()['session_dates']})
    assert created.status_code == 201, created.text
    experiment = created.json()['id']
    assert created.json()['implementation_version'] == qr.MANAGED_VERSION
    queued = post(f'/model-experiments/{experiment}/runs', {}); assert queued.status_code == 202, queued.text
    claimed = post('/internal/jobs/claim', {'worker_id': 'qlib-test-worker'}, worker=True)
    assert claimed.status_code == 200, claimed.text
    job = claimed.json()['job']; assert job['id'] == queued.json()['id']
    job_file = tmp_path / 'claimed-job.json'; job_file.write_text(json.dumps(job['payload']))
    computed_file = tmp_path / 'computed.json'
    # A separate process executes the EXISTING registered worker computation.
    # No real credentials or app bootstrap are imported by that process.
    child = '''import json,sys,os
from pathlib import Path
root=Path(sys.argv[1]).resolve()
def guard(event,args):
 if event in ('socket.connect','socket.bind'):raise RuntimeError('NETWORK_FORBIDDEN')
 if event=='open' and not isinstance(args[0],int):
  p=Path(os.fsdecode(args[0])).absolute().resolve()
  if p.is_relative_to(Path(sys.argv[4])):raise RuntimeError('DEFAULT_VAR_FORBIDDEN')
  if (any(x in (args[1] or '') for x in 'wax+') or (args[2] or 0)&(os.O_WRONLY|os.O_RDWR|os.O_CREAT|os.O_TRUNC|os.O_APPEND)) and str(p)!='/dev/null' and not p.is_relative_to(root):raise RuntimeError('WRITE_OUTSIDE_FIXTURE')
sys.addaudithook(guard)
from apps.api.models import execute_model
result=execute_model(json.loads(Path(sys.argv[2]).read_text()),root)
Path(sys.argv[3]).write_text(json.dumps(result,allow_nan=False))
'''
    child_tmp = tmp_path / 'worker-temp'; child_tmp.mkdir()
    child_env = {**os.environ, 'PYTHONDONTWRITEBYTECODE': '1', 'TMPDIR': str(child_tmp), 'TMP': str(child_tmp),
                 'TEMP': str(child_tmp), 'MPLCONFIGDIR': str(child_tmp / 'mpl'), 'XDG_CACHE_HOME': str(child_tmp / 'cache'),
                 'MLFLOW_TRACKING_URI': (child_tmp / 'mlruns').as_uri(), 'IPYTHONDIR': str(child_tmp / 'ipython')}
    process = subprocess.run([sys.executable, '-B', '-c', child, str(app.state.var_dir), str(job_file), str(computed_file),
                              str(Path(models.__file__).resolve().parents[2] / 'var')],
        cwd=str(Path(models.__file__).resolve().parents[2]), env=child_env,
        capture_output=True, text=True, timeout=35)
    (tmp_path / 'worker-output.log').write_text(process.stdout + process.stderr)
    assert process.returncode == 0, process.stdout + process.stderr
    result = json.loads(computed_file.read_text()); assert result['status'] == 'COMPLETED'
    before = client.get(f'/api/v1/model-experiments/{experiment}').json()
    assert 'artifact' not in before and before['status'] == 'RUNNING'
    body = {'worker_id': 'qlib-test-worker', 'fence': job['fence'], 'result': result}
    stale = post(f"/internal/jobs/{job['id']}/complete", {**body, 'fence': job['fence'] - 1}, worker=True)
    assert stale.status_code == 409
    tampered = deepcopy(result); tampered['model_artifact']['parameters']['intercept'] += 1
    tampered['result_sha256'] = digest({k: v for k, v in tampered.items() if k != 'result_sha256'})
    rejected = post(f"/internal/jobs/{job['id']}/complete", {**body, 'result': tampered}, worker=True)
    assert rejected.status_code == 409 and rejected.json()['error']['code'] == 'QLIB_WORKER_REPLAY_MISMATCH', rejected.text
    key = str(uuid.uuid4())
    completed = post(f"/internal/jobs/{job['id']}/complete", body, worker=True, key=key)
    assert completed.status_code == 200, completed.text
    assert completed.json()['status'] == 'SUCCEEDED'
    again = post(f"/internal/jobs/{job['id']}/complete", body, worker=True, key=key)
    assert again.status_code == 200 and again.json() == completed.json()
    published = client.get(f'/api/v1/model-experiments/{experiment}').json()
    assert published['status'] == 'COMPLETED' and published['publication_status'] == 'PUBLISHED'
    artifact = models.load_model(app.state.var_dir, published['artifact'])
    assert artifact['model_type'] == 'qlib_ridge' and artifact['qlib_state']['adapter_identity'] == qr.managed_identity()
    from qlib.data.dataset.processor import ZScoreNorm
    def forbidden_fit(*args, **kwargs): raise AssertionError('PREDICTION_MUST_NOT_REFIT')
    monkeypatch.setattr(ZScoreNorm, 'fit', forbidden_fit)
    prediction = post(f'/model-experiments/{experiment}/predict', {'dataset_id': dataset})
    assert prediction.status_code == 200, prediction.text
    batch = prediction.json()
    assert batch['research_framework']['name'] == 'qlib' and batch['integrity_status'] == 'VERIFIED'
    assert batch['synthetic'] is True and batch['trading_authorized'] is False and len(batch['rows']) == 3
    from apps.api.prediction_lineage import read_prediction
    saved, _ = read_prediction(app.state.var_dir, batch['batch_id'])
    assert saved['batch']['rows'] == batch['rows']
    rows = models.load_rows(app.state.var_dir, dataset)
    records, dates, _, _ = models.feature_rows(rows, models.ModelExperiment(**published['config']))
    latest = [r for r in records if r['date'] == dates[-1]]
    assert [r['score'] for r in batch['rows']] == qr.predict_artifact(artifact, latest)
    earlier = post(f'/model-experiments/{experiment}/predict', {'dataset_id': dataset, 'as_of': '2025-02-03T16:00:00+08:00'})
    assert earlier.status_code == 409
    with models.database(app.state.var_dir) as conn:
        assert conn.execute('SELECT COUNT(*) FROM model_experiments').fetchone()[0] == 1
        assert conn.execute('SELECT COUNT(*) FROM model_holdout_access').fetchone()[0] == 1
    if target := os.getenv('QLIB_TEST_RESULT'):
        Path(target).with_suffix('.managed.json').write_text(json.dumps({
            'experiment_id': experiment, 'job_id': job['id'], 'framework': published['config']['framework'],
            'artifact': published['artifact'], 'publication_status': published['publication_status'],
            'worker_process_exit': process.returncode, 'prediction': batch,
            'effective_forward_days': 0, 'live_enabled': False}, ensure_ascii=False, indent=2))
    # Re-reading a published artifact in an unavailable environment must be
    # explicit BLOCKED, not a 500 or silent native fallback.
    def unavailable(): raise ImportError('test: missing Qlib')
    monkeypatch.setattr(qr, 'dependencies', unavailable)
    blocked = client.get(f'/api/v1/model-experiments/{experiment}')
    assert blocked.status_code == 200 and blocked.json()['status'] == 'BLOCKED'
    assert blocked.json()['integrity_error']['code'] == 'QLIB_DEPENDENCIES_UNAVAILABLE'
    refused = post(f'/model-experiments/{experiment}/predict', {'dataset_id': dataset})
    assert refused.status_code == 503 and refused.json()['error']['code'] == 'QLIB_DEPENDENCIES_UNAVAILABLE'


def test_qlib_framework_scope_and_missing_dependency_do_not_fallback(client, app, monkeypatch):
    import uuid
    def post(path, body): return client.post('/api/v1' + path, json=body, headers={'Idempotency-Key': str(uuid.uuid4())})
    demo = post('/datasets/demo', {}).json()
    for extra in ({'lookback': 6}, {'max_rows': 20000}, {'candidate_alphas': [1.0]}):
        response = post('/model-experiments', {'dataset_id': demo['id'], 'framework': 'qlib', 'max_rows': 2000,
                                              'qlib_session_dates': payload()['session_dates'], **extra})
        assert response.status_code == 422, response.text
    def unavailable(): raise ImportError('test: no Qlib')
    monkeypatch.setattr(qr, 'dependencies', unavailable)
    response = post('/model-experiments', {'dataset_id': demo['id'], 'framework': 'qlib', 'max_rows': 2000,
                                          'qlib_session_dates': payload()['session_dates']})
    assert response.status_code == 503 and response.json()['error']['code'] == 'QLIB_DEPENDENCIES_UNAVAILABLE', response.text
    assert client.get('/api/v1/model-experiments').json()['items'] == []


def test_managed_constant_features_restore_and_bad_state_rejects(monkeypatch):
    from apps.api import models
    from fastapi import HTTPException
    from qlib.data.dataset.processor import ZScoreNorm
    sample = payload()
    for row in sample['rows']: row.update(open='10', high='11', low='9', close='10', volume=1000)
    config = models.ModelExperiment(dataset_id='ds_' + '0' * 24, framework='qlib', max_rows=2000,
                                     qlib_session_dates=sample['session_dates'])
    chosen, _, state = qr.managed_training(sample['rows'], {'synthetic': True, 'source': sample['source']}, config)
    _, records, _, protocol, inference, _, _, _, _ = qr.prepare(sample)
    model = {'implementation_version': qr.MANAGED_VERSION, 'model_type': 'qlib_ridge', 'qlib_state': state,
             'parameters': chosen['parameters'], 'input': {'synthetic': True}, 'allowed_modes': ['research'],
             'feature_order': config.factors, 'lookback': 5, 'horizon': 1, 'split_protocol': protocol}
    assert model['parameters']['scale'] == [1.0] * 3
    def forbidden_fit(*args, **kwargs): raise AssertionError('RESTORE_MUST_NOT_REFIT')
    monkeypatch.setattr(ZScoreNorm, 'fit', forbidden_fit)
    assert qr.predict_artifact(json.loads(json.dumps(model)), inference) == [0.0] * len(inference)
    for mutation in ('alpha', 'fit_range', 'state', 'state_none', 'state_list', 'processor_none', 'parameters_none', 'nan'):
        bad = deepcopy(model)
        if mutation == 'alpha': bad['parameters']['alpha'] = 999
        elif mutation == 'fit_range': bad['qlib_state']['processor']['fit_end'] = sample['session_dates'][-1]
        elif mutation == 'state': bad.pop('qlib_state')
        elif mutation == 'state_none': bad['qlib_state'] = None
        elif mutation == 'state_list': bad['qlib_state'] = []
        elif mutation == 'processor_none': bad['qlib_state']['processor'] = None
        elif mutation == 'parameters_none': bad['parameters'] = None
        else: bad['parameters']['intercept'] = float('nan')
        with pytest.raises(HTTPException) as exc: models._validate_artifact_format(bad)
        assert exc.value.status_code == 409 and exc.value.detail['code'] == 'QLIB_ARTIFACT_CONTRACT'


def test_managed_withdrawal_after_calculation_keeps_model_unpublished(client, app):
    import uuid
    from apps.api import models
    def post(path, body, worker=False):
        headers = {'Idempotency-Key': str(uuid.uuid4())}
        if worker: headers['Authorization'] = 'Bearer ' + app.state.tokens['research_worker']
        return client.post('/api/v1' + path, json=body, headers=headers)
    demo = post('/datasets/demo', {}).json(); dataset = demo['id']
    create = post('/model-experiments', {'dataset_id': dataset, 'framework': 'qlib', 'max_rows': 2000,
                                        'qlib_session_dates': payload()['session_dates']})
    assert create.status_code == 201, create.text
    experiment = create.json()['id']; queued = post(f'/model-experiments/{experiment}/runs', {})
    assert queued.status_code == 202, queued.text
    claim = post('/internal/jobs/claim', {'worker_id': 'withdraw-worker'}, True).json()['job']
    result = models.execute_model(claim['payload'], app.state.var_dir)
    withdrawal = post(f'/data/snapshots/{dataset}/withdraw', {'reason': 'self-authored test withdrawal',
                                                            'expected_sha256': demo['sha256'], 'expected_event_id': None})
    assert withdrawal.status_code == 201, withdrawal.text
    response = post(f"/internal/jobs/{claim['id']}/complete", {'worker_id': 'withdraw-worker', 'fence': claim['fence'], 'result': result}, True)
    assert response.status_code == 200 and response.json()['status'] == 'FAILED', response.text
    current = models._detail(app.state.var_dir, experiment)
    assert 'artifact' not in current and not list((app.state.var_dir / 'models').glob('model_*.json'))
