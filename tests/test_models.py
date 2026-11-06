"""Hand-checkable factors, chronology, leakage and durable API contracts."""
import copy
import json
import math
import uuid
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api import models
from apps.api.data import demo_payload


def post(client, path, payload):
    return client.post('/api/v1' + path, json=payload, headers={'Idempotency-Key': str(uuid.uuid4())})


def train_model(client, app, payload):
    created = post(client, '/model-experiments', payload)
    assert created.status_code == 201, created.text
    experiment_id = created.json()['id']
    queued = post(client, f'/model-experiments/{experiment_id}/runs', {})
    assert queued.status_code == 202, queued.text
    assert queued.json()['kind'] == 'model_train'
    worker_headers = {'Authorization': 'Bearer ' + app.state.tokens['research_worker']}
    def worker_post(path, body):
        return client.post('/api/v1' + path, json=body,
                           headers={**worker_headers, 'Idempotency-Key': str(uuid.uuid4())})
    claimed = worker_post('/internal/jobs/claim', {'worker_id': 'model-test-worker'})
    assert claimed.status_code == 200, claimed.text
    job = claimed.json()['job']
    assert job['id'] == queued.json()['id']
    body = {'worker_id': 'model-test-worker', 'fence': job['fence']}
    try:
        body['result'] = models.execute_model(job['payload'], app.state.var_dir)
    except HTTPException as exc:
        body['error'] = json.dumps(exc.detail, ensure_ascii=False)
    completed = worker_post('/internal/jobs/' + job['id'] + '/complete', body)
    assert completed.status_code == 200, completed.text
    return client.get('/api/v1/model-experiments/' + experiment_id)


def synthetic_rows():
    return demo_payload().model_dump(mode='json')['rows']


def sample_splits(config=None):
    config = config or models.ModelExperiment(dataset_id='ds_' + 'a' * 24)
    records, dates, observed, excluded = models.feature_rows(synthetic_rows(), config)
    splits, protocol = models.labelled_splits(records, dates, observed, config)
    return config, records, splits, protocol


def test_hand_calculated_features_use_past_values_only():
    config = models.ModelExperiment(dataset_id='ds_' + 'a' * 24, lookback=2,
                                    factors=['momentum', 'volatility', 'volume_ratio', 'intraday_return', 'range_ratio'])
    rows = []
    for i, close in enumerate([10, 20, 40]):
        rows.append({'symbol': 'SH.600000', 'date': f'2025-01-0{i+6}', 'open': str(close / 2),
                     'high': str(close + 1), 'low': str(close - 1), 'close': str(close),
                     'volume': [100, 200, 600][i], 'available_at': f'2025-01-0{i+6}T15:05:00+08:00'})
    records, _, _, excluded = models.feature_rows(rows, config)
    assert len(records) == 1
    # Momentum=40/10-1; two identical log returns -> zero volatility.
    assert records[0]['x'] == pytest.approx([3, 0, 3, 1, .05], abs=1e-12)
    assert excluded['window_missing'] == 2


def test_labels_are_next_open_to_later_open_and_never_cross_splits():
    config, records, splits, protocol = sample_splits()
    assert protocol['gap_sessions'] == 2
    dates_seen = {}
    for name, samples in splits.items():
        assert samples
        assert all(sample['date'] < sample['entry_date'] < sample['label_end'] for sample in samples)
        assert max(sample['label_end'] for sample in samples) <= protocol['partitions'][name]['end_date']
        dates_seen[name] = {sample['date'] for sample in samples}
    assert dates_seen['train'].isdisjoint(dates_seen['validation'])
    assert dates_seen['test'].isdisjoint(dates_seen['validation'])
    assert splits['train'][-1]['label_end'] < splits['validation'][0]['date']
    assert splits['validation'][-1]['label_end'] < splits['test'][0]['date']
    sample = splits['train'][0]
    by_key = {(row['symbol'], row['date']): row for row in synthetic_rows()}
    entry = by_key[(sample['symbol'], sample['entry_date'])]
    final = by_key[(sample['symbol'], sample['label_end'])]
    assert sample['label'] == pytest.approx(math.log(float(final['open']) / float(entry['open'])))
    assert 'label' not in records[0]


def test_extreme_future_values_cannot_change_fitted_train_parameters_or_selection():
    config, records, splits, protocol = sample_splits()
    original, _ = models.train_select({'train': splits['train'], 'validation': splits['validation']}, config)
    changed_rows = copy.deepcopy(synthetic_rows())
    boundary = protocol['partitions']['test']['start_date']
    for index, row in enumerate(changed_rows):
        if row['date'] >= boundary:
            for key in ['open', 'high', 'low', 'close']:
                row[key] = str(float(row[key]) * (100 if index % 2 else 10000))
            row['volume'] *= 10000
    changed_records, dates, observed, _ = models.feature_rows(changed_rows, config)
    changed_splits, _ = models.labelled_splits(changed_records, dates, observed, config)
    changed, _ = models.train_select({'train': changed_splits['train'], 'validation': changed_splits['validation']}, config)
    assert original == changed
    assert models.metrics(splits['test'], original['parameters']) != models.metrics(changed_splits['test'], original['parameters'])
    # A change in validation values must also leave each alpha's train fit unchanged.
    training_cutoff = protocol['partitions']['train']['end_date']
    for row in changed_rows:
        if row['date'] > training_cutoff:
            row['close'] = str(float(row['close']) * 100)
    updated, dates, observed, _ = models.feature_rows(changed_rows, config)
    updated_splits, _ = models.labelled_splits(updated, dates, observed, config)
    assert models.fit_ridge(splits['train'], 1.) == models.fit_ridge(updated_splits['train'], 1.)


def test_late_data_and_missing_sessions_are_not_backfilled():
    config = models.ModelExperiment(dataset_id='ds_' + 'a' * 24, lookback=2)
    rows = synthetic_rows()
    target = rows[15]
    target['available_at'] = '2030-01-01T15:05:00+08:00'
    records, _, observed, excluded = models.feature_rows(rows, config)
    assert (target['symbol'], target['date']) not in observed
    assert excluded['late_or_unavailable'] == 1
    assert not any(record['symbol'] == target['symbol'] and record['date'] == target['date'] for record in records)


@pytest.mark.parametrize('payload', [
    {'factors': ['__import__("os").system("id")']},
    {'expression': 'close.shift(-1)'}, {'factors': ['label']},
    {'candidate_alphas': [float('nan')]}, {'candidate_alphas': [True]},
    {'candidate_alphas': [.2]}, {'candidate_alphas': [1, 1]},
    {'factors': ['momentum', 'momentum']}, {'horizon': -1}, {'lookback': True},
])
def test_rejects_unregistered_expressions_and_unbounded_parameters(payload):
    with pytest.raises(ValidationError):
        models.ModelExperiment(dataset_id='ds_' + 'a' * 24, **payload)


def test_zero_variance_metrics_are_explicit_and_finite():
    samples = [{'x': [1., 1.], 'label': .0} for _ in range(20)]
    params = models.fit_ridge(samples, 1.)
    result = models.metrics(samples, params)
    assert result['mse'] == 0
    assert result['correlation'] is None
    json.dumps(result, allow_nan=False)
    assert np.isfinite(models.predict_values(params, [[1, 1]])).all()


def test_full_api_reproducibility_reload_latest_prediction_and_holdout_ledger(client, app):
    demo = post(client, '/datasets/demo', {})
    assert demo.status_code == 201, demo.text
    dataset_id = demo.json()['id']
    payload = {'dataset_id': dataset_id, 'name': '可复现价量研究'}
    first_response = train_model(client, app, payload)
    assert first_response.status_code == 200, first_response.text
    first = first_response.json()
    assert first['status'] == 'COMPLETED'
    assert first['data']['synthetic'] is True
    assert first['evidence']['decision'] == 'INSUFFICIENT_EVIDENCE'
    assert first['external_calls'] == 0
    assert first['holdout']['previous_overlapping_accesses'] == 0
    assert first['holdout']['selection_before_access'] is True
    assert all('test' not in item for item in first['candidates'])
    again = train_model(client, app, payload).json()
    assert again['status'] == 'COMPLETED'
    assert again['artifact'] == first['artifact']
    assert again['training'] == first['training']
    assert again['validation'] == first['validation']
    assert again['test'] == first['test']
    assert again['holdout']['test_reused'] is True
    assert again['holdout']['previous_overlapping_accesses'] == 1
    model = client.get('/api/v1/model-experiments/' + first['id'] + '/artifact').json()
    assert model['preprocessing_fit_partition'] == 'train'
    assert model['feature_order'] == ['momentum', 'volatility', 'volume_ratio']
    prediction = post(client, '/model-experiments/' + first['id'] + '/predict', {'dataset_id': dataset_id})
    assert prediction.status_code == 200, prediction.text
    prediction = prediction.json()
    assert prediction['quality_status'] == 'PASS'
    assert len(prediction['rows']) == 3
    assert prediction['rows'][0]['date'] == demo.json()['end_date']
    assert prediction['trading_authorized'] is False
    reloaded = models.load_model(app.state.var_dir, first['artifact'])
    records, dates, _, _ = models.feature_rows(models.load_rows(app.state.var_dir, dataset_id), models.ModelExperiment(**first['config']))
    latest = [record for record in records if record['date'] == dates[-1]]
    expected = models.predict_values(reloaded['parameters'], [record['x'] for record in latest])
    assert [row['score'] for row in prediction['rows']] == pytest.approx(expected.tolist(), abs=1e-12)
    current = client.get('/api/v1/model-experiments/' + first['id']).json()
    assert first['current_holdout_exposure']['current_reuse_detected'] is False
    assert current['current_holdout_exposure']['current_reuse_detected'] is True
    # Current access history changes; every frozen run-time result stays identical.
    assert {k:v for k,v in current.items() if k != 'current_holdout_exposure'} == {k:v for k,v in first.items() if k != 'current_holdout_exposure'}
    assert len(client.get('/api/v1/model-experiments').json()['items']) == 2
    assert Path(app.state.var_dir, first['artifact']['path']).suffix == '.json'


def test_api_model_artifact_tamper_stops_inference(client, app):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    experiment = train_model(client, app, {'dataset_id': dataset_id}).json()
    path = Path(app.state.var_dir) / experiment['artifact']['path']
    path.write_text('{}', encoding='utf-8')
    result = post(client, f"/model-experiments/{experiment['id']}/predict", {'dataset_id': dataset_id})
    assert result.status_code == 409
    assert result.json()['error']['code'] == 'MODEL_ARTIFACT_INTEGRITY'


def test_api_insufficient_sample_is_durable_without_half_model(client, app):
    body = demo_payload().model_dump(mode='json')
    body['rows'] = body['rows'][:24]
    dataset_id = post(client, '/datasets/import', body).json()['id']
    response = train_model(client, app, {'dataset_id': dataset_id})
    assert response.status_code == 200, response.text
    experiment = response.json()
    assert experiment['status'] == 'INSUFFICIENT_EVIDENCE'
    assert experiment['artifact'] is None
    assert experiment['candidates'] == []
    assert not (Path(app.state.var_dir) / 'models').exists()
    assert client.get('/api/v1/model-experiments/' + experiment['id']).json()['status'] == 'INSUFFICIENT_EVIDENCE'
    assert post(client, f"/model-experiments/{experiment['id']}/predict", {'dataset_id': dataset_id}).status_code == 409


def test_api_rejects_revision_and_corporate_action_with_durable_failure(client, app):
    body = demo_payload().model_dump(mode='json')
    body['rows'][0]['company_action'] = 'SPLIT'
    dataset_id = post(client, '/datasets/import', body).json()['id']
    response = train_model(client, app, {'dataset_id': dataset_id})
    assert response.json()['status'] == 'FAILED'
    assert 'MODEL_CORPORATE_ACTION_UNSUPPORTED' in response.json()['failure']['message']
    assert client.get('/api/v1/model-experiments').json()['items'][0]['status'] == 'FAILED'
    body = demo_payload().model_dump(mode='json')
    later = copy.deepcopy(body['rows'][0])
    later['revision'] = 2
    later['available_at'] = '2025-01-03T15:05:00+08:00'
    body['rows'].append(later)
    dataset_id = post(client, '/datasets/import', body).json()['id']
    response = train_model(client, app, {'dataset_id': dataset_id})
    assert response.json()['status'] == 'FAILED'
    assert 'MODEL_REVISIONS_UNSUPPORTED' in response.json()['failure']['message']


def test_api_rejects_unsafe_input_and_viewer_mutation(client, app):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    response = post(client, '/model-experiments', {'dataset_id': dataset_id, 'code': 'while True: pass'})
    assert response.status_code == 422
    assert client.get('/api/v1/model-experiments').json()['items'] == []
    response = client.post('/api/v1/model-experiments', json={'dataset_id': dataset_id}, headers={
        'Idempotency-Key': str(uuid.uuid4()), 'Authorization': 'Bearer ' + app.state.tokens['viewer']})
    assert response.status_code == 403
    capabilities = client.get('/api/v1/models/capabilities').json()
    assert capabilities['arbitrary_code_execution'] is False
    assert capabilities['external_llm']['status'] == 'NOT_CONFIGURED'


def test_row_and_time_budget_guard(tmp_path, monkeypatch):
    monkeypatch.setattr(models, 'get_dataset_manifest', lambda *args: {'row_count': models.MAX_ROWS + 1})
    with pytest.raises(HTTPException) as exc:
        models._validated_rows(tmp_path, 'ds_' + 'a' * 24)
    assert exc.value.detail['code'] == 'MODEL_ROW_BUDGET'
    with pytest.raises(HTTPException) as exc:
        models._deadline(0)
    assert exc.value.detail['code'] == 'MODEL_BUDGET_EXCEEDED'


def test_queue_is_noncomputing_and_worker_writes_nothing_until_fenced_publish(client, app, monkeypatch):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    response = post(client, '/model-experiments', {'dataset_id': dataset_id})
    experiment = response.json()
    assert experiment['status'] == 'DRAFT'
    assert not (Path(app.state.var_dir) / 'models').exists()
    queued = post(client, f"/model-experiments/{experiment['id']}/runs", {})
    assert queued.status_code == 202
    assert post(client, f"/model-experiments/{experiment['id']}/runs", {}).status_code == 409
    before = client.get('/api/v1/model-experiments/' + experiment['id']).json()
    computed = models.execute_model(queued.json()['payload'], app.state.var_dir)
    assert computed['status'] == 'COMPLETED'
    assert not (Path(app.state.var_dir) / 'models').exists()
    assert before == client.get('/api/v1/model-experiments/' + experiment['id']).json()
    # Stale/nonclaimed workers cannot publish a valid computed result.
    denied = client.post('/api/v1/internal/jobs/' + queued.json()['id'] + '/complete',
                         json={'worker_id': 'stale-worker', 'fence': 0, 'result': computed},
                         headers={'Authorization': 'Bearer ' + app.state.tokens['research_worker'], 'Idempotency-Key': str(uuid.uuid4())})
    assert denied.status_code == 409
    assert not (Path(app.state.var_dir) / 'models').exists()
    assert post(client, '/jobs/' + queued.json()['id'] + '/cancel', {}).json()['status'] == 'CANCELLED'
    cancelled = client.get('/api/v1/model-experiments/' + experiment['id']).json()
    assert cancelled['status'] == 'CANCELLED'
    # A new experiment cannot hide the cancelled run's reservation.
    new = train_model(client, app, {'dataset_id': dataset_id}).json()
    assert new['holdout']['test_reused'] is True
    assert new['holdout']['previous_overlapping_accesses'] == 1


def test_history_inference_refuses_model_trained_after_requested_cutoff(client, app):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    model = train_model(client, app, {'dataset_id': dataset_id}).json()
    cutoff = model['split_protocol']['partitions']['train']['feature_end'] + 'T23:59:59+08:00'
    response = post(client, f"/model-experiments/{model['id']}/predict", {'dataset_id': dataset_id, 'as_of': cutoff})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'MODEL_NOT_AVAILABLE_AT_DECISION'


def test_new_snapshot_name_or_source_cannot_clear_exposed_dates(client, app):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    first = train_model(client, app, {'dataset_id': dataset_id}).json()
    changed = demo_payload().model_dump(mode='json')
    changed['source'] = 'same-data-under-different-source'
    other_id = post(client, '/datasets/import', changed).json()['id']
    assert other_id != dataset_id
    second = train_model(client, app, {'dataset_id': other_id}).json()
    assert first['holdout']['test_reused'] is False
    assert second['holdout']['test_reused'] is True


def test_failed_source_identity_check_leaves_model_unpublished(client, app, monkeypatch):
    dataset_id = post(client, '/datasets/demo', {}).json()['id']
    model = post(client, '/model-experiments', {'dataset_id': dataset_id}).json()
    post(client, f"/model-experiments/{model['id']}/runs", {})
    original = models._source_identity()
    monkeypatch.setattr(models, '_source_identity', lambda: {**original, 'code_sha256': 'changed'})
    with pytest.raises(ValueError, match='MODEL_ENVIRONMENT_CHANGED'):
        models.execute_model({'experiment_id': model['id']}, app.state.var_dir)
    assert not (Path(app.state.var_dir) / 'models').exists()


def test_validation_selection_availability_controls_earliest_prediction_timestamp(client, app):
    body = demo_payload().model_dump(mode='json')
    sessions = sorted({row['date'] for row in body['rows']})
    final_validation_day = sessions[int(len(sessions) * .8) - 1]
    # Two securities are already known that day; a third selection label arrives
    # later. Merely finding any same-day feature row must not bypass the cutoff.
    for row in body['rows']:
        if row['date'] == final_validation_day and row['symbol'] == 'SZ.000001':
            row['available_at'] = final_validation_day + 'T16:45:00+08:00'
    dataset_id = post(client, '/datasets/import', body).json()['id']
    model = train_model(client, app, {'dataset_id': dataset_id}).json()
    artifact = client.get(f"/api/v1/model-experiments/{model['id']}/artifact").json()
    information = datetime.fromisoformat(artifact['information_available_at'])
    assert information == datetime.fromisoformat(final_validation_day + 'T16:45:00+08:00')
    for cutoff in [sessions[54] + 'T23:59:59+08:00', final_validation_day + 'T16:44:59+08:00',
                   final_validation_day + 'T08:44:59+00:00']:
        response = post(client, f"/model-experiments/{model['id']}/predict", {'dataset_id': dataset_id, 'as_of': cutoff})
        assert response.status_code == 409, response.text
        assert response.json()['error']['code'] == 'MODEL_NOT_AVAILABLE_AT_DECISION'
    for cutoff in [final_validation_day + 'T16:45:00+08:00', final_validation_day + 'T08:45:00+00:00']:
        response = post(client, f"/model-experiments/{model['id']}/predict", {'dataset_id': dataset_id, 'as_of': cutoff})
        assert response.status_code == 200, response.text
        assert response.json()['quality_status'] == 'PASS'
        assert datetime.fromisoformat(response.json()['model_information_available_at']) <= datetime.fromisoformat(response.json()['decision_time'])
