"""Market-data golden tests: independent PIT cutoffs, immutable bytes, rejection persistence."""
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi import HTTPException
from apps.api.data import load_rows, get_dataset_manifest


def post(client, path, body):
    return client.post('/api/v1' + path, json=body, headers={'Idempotency-Key': str(uuid4())})


def payload(**changes):
    row = {'symbol': 'SH.600000', 'date': '2025-01-02', 'open': '10.00', 'high': '11.00', 'low': '9.50', 'close': '10.50', 'volume': 100000,
           'available_at': '2025-01-02T15:05:00+08:00', 'ingested_at': '2025-01-03T08:00:00+08:00'}
    row.update(changes)
    return {'name': '人工核算样本', 'source': 'authorized-fixture', 'license': 'test fixture only', 'synthetic': True, 'rows': [row]}


def test_decimal_parquet_roundtrip_and_content_idempotency(client, app):
    first = post(client, '/datasets/import', payload())
    assert first.status_code == 201, first.text
    meta = first.json()
    second = post(client, '/datasets/import', payload())
    assert second.json()['id'] == meta['id']
    assert second.json()['duplicate'] is True
    rows = load_rows(app.state.var_dir, meta['id'])
    assert rows[0]['close'] == '10.500000'
    assert rows[0]['volume'] == 100000
    assert rows[0]['price_type'] == 'raw'
    assert rows[0]['available_at'] == '2025-01-02T07:05:00+00:00'
    assert len(client.get('/api/v1/datasets').json()['items']) == 1
    runs = client.get('/api/v1/data/ingestion-runs').json()['items']
    assert {r['status'] for r in runs} == {'COMPLETED', 'DUPLICATE'}


def test_pit_corrections_and_late_reception_have_distinct_cutoffs(client, app):
    data = payload()
    corrected = {**data['rows'][0], 'close': '10.80', 'revision': 2, 'available_at': '2025-01-06T16:00:00+08:00', 'ingested_at': '2025-01-07T08:00:00+08:00'}
    data['rows'].append(corrected)
    response = post(client, '/datasets/import', data)
    assert response.status_code == 201, response.text
    identifier = response.json()['id']
    assert load_rows(app.state.var_dir, identifier, '2025-01-02T15:04:59+08:00') == []
    assert load_rows(app.state.var_dir, identifier, '2025-01-02T15:05:00+08:00')[0]['close'] == '10.500000'
    assert load_rows(app.state.var_dir, identifier, '2025-01-02T16:00:00+08:00', knowledge_mode='replay') == []
    assert load_rows(app.state.var_dir, identifier, '2025-01-06T16:00:00+08:00')[0]['close'] == '10.800000'
    assert load_rows(app.state.var_dir, identifier, '2025-01-06T16:00:00+08:00', knowledge_mode='replay')[0]['close'] == '10.500000'
    assert len(load_rows(app.state.var_dir, identifier, include_revisions=True)) == 2


@pytest.mark.parametrize('change,code', [
    ({'close': '12'}, 'INVALID_OHLC'),
    ({'available_at': '2025-01-02T14:00:00+08:00'}, 'FUTURE_LEAKAGE'),
    ({'event_time': '2025-01-02T14:55:00+08:00'}, 'DAILY_BAR_NOT_CLOSED'),
    ({'trade_status': 'SUSPENDED'}, 'INVALID_TRADE_STATUS'),
    ({'limit_up_price': '8', 'limit_down_price': '9'}, 'INVALID_PRICE_LIMITS'),
    ({'ingested_at': '2025-01-02T14:00:00+08:00'}, 'INVALID_RECEPTION_TIME'),
])
def test_quality_failures_do_not_publish_but_keep_ingestion_evidence(client, change, code):
    response = post(client, '/datasets/import', payload(**change))
    assert response.status_code == 422, response.text
    assert code in {i['code'] for i in response.json()['error']['quality_report']['issues']}
    assert client.get('/api/v1/datasets').json()['items'] == []
    assert client.get('/api/v1/data/ingestion-runs').json()['items'][0]['status'] == 'FAILED'


@pytest.mark.parametrize('changes', [
    {'close': 'NaN'}, {'volume': True}, {'volume': -1}, {'currency': 'USD'}, {'volume_unit': 'lots'},
    {'price_type': 'adjusted'}, {'symbol': 'SH.688001'}, {'available_at': '2025-01-02T16:00:00'},
])
def test_units_scope_nonfinite_and_timezone_are_rejected(client, changes):
    assert post(client, '/datasets/import', payload(**changes)).status_code == 422


def test_duplicate_revision_and_reverse_revision_times_are_rejected(client):
    data = payload()
    data['rows'].append(deepcopy(data['rows'][0]))
    assert post(client, '/datasets/import', data).status_code == 422
    data['rows'][1]['revision'] = 2
    response = post(client, '/datasets/import', data)
    assert 'REVISION_TIME_ORDER' in {i['code'] for i in response.json()['error']['quality_report']['issues']}


def test_file_tamper_blocks_api_and_worker_loader(client, app):
    result = post(client, '/datasets/import', payload()).json()
    path = Path(app.state.var_dir) / result['path']
    path.write_bytes(path.read_bytes() + b'changed')
    response = client.get(f"/api/v1/datasets/{result['id']}/rows")
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'DATASET_INTEGRITY'
    with pytest.raises(HTTPException):
        load_rows(app.state.var_dir, result['id'])


def test_demo_is_deterministic_explicitly_synthetic_and_paginated(client):
    first = post(client, '/datasets/demo', {}).json()
    again = post(client, '/datasets/demo', {}).json()
    assert first['id'] == again['id']
    assert first['row_count'] == 240
    assert first['synthetic'] is True
    assert first['manifest']['calendar_version'] == 'weekday-only-unverified'
    page = client.get(f"/api/v1/datasets/{first['id']}/rows?limit=2").json()
    assert len(page['items']) == 2
    assert page['next_offset'] == 2 and page['total'] == 240


def test_as_of_contract_filters_fields_and_keeps_lineage(client):
    identifier = post(client, '/datasets/import', payload()).json()['id']
    request = {'snapshot_id': identifier, 'decision_time': '2025-01-02T16:00:00+08:00', 'fields': ['close'], 'instrument_ids': ['SH.600000']}
    response = post(client, '/data/as-of-query', request)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['lineage_id'] == identifier
    assert set(result['items'][0]) == {'instrument_id', 'date', 'revision', 'available_at', 'close'}
    assert post(client, '/data/as-of-query', {**request, 'fields': ['disable_pit']}).status_code == 422


def test_readonly_lookup_does_not_create_database(tmp_path):
    with pytest.raises(HTTPException):
        get_dataset_manifest(tmp_path, 'unknown')
    assert not (tmp_path / 'business.sqlite').exists()


def test_interrupted_write_never_publishes_half_snapshot(app, monkeypatch):
    from types import SimpleNamespace
    from apps.api import data
    request = SimpleNamespace(app=app)
    def interrupted(path, rows):
        path.write_bytes(b'incomplete parquet')
        raise OSError('simulated disk full')
    monkeypatch.setattr(data, '_write_parquet', interrupted)
    with pytest.raises(OSError, match='disk full'):
        data.publish_dataset(request, data.DatasetImport(**payload()))
    assert list((app.state.var_dir / 'datasets').glob('*')) == []
    assert data.datasets(request)['items'] == []
