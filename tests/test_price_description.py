"""Self-authored literal materials only; actual user/provider data is not a fixture."""
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from copy import deepcopy
from datetime import date, timedelta
import json
import sqlite3
import uuid

from fastapi import HTTPException
import pytest

from apps.api import raw_preview


def rows():
    return [dict(symbol='000001.SZ', date=day, open=o, high=h, low=l, close=c,
                 volume='00700', amount='1.234567e+05') for day, o, h, l, c in (
                     ('20250106', '20.00', '21', '19', '20'),
                     ('20250108', '20', '23', '19', '22'),
                     ('20250109', '22', '23', '19', '19.8'))]


def describe(data, received='2025-01-11T00:00:00Z', evaluated='2025-01-12T00:00:00Z'):
    return raw_preview.describe_prices(json.dumps(data).encode(), received, evaluated)


def test_hand_computed_description_keeps_literal_values_and_missing_dates():
    original = rows()
    result = describe(original)
    assert [r['raw_fields'] for r in result['rows']] == original
    assert all(r['symbol_shape'] == 'SZ.000001' for r in result['rows'])
    assert [r['date_literal_normalized'] for r in result['rows']] == ['2025-01-06', '2025-01-08', '2025-01-09']
    changes = [r['change_from_previous_provided_row'] for r in result['rows']]
    assert changes[0] is None
    assert changes[1] == {'display_price_difference': '2', 'display_price_change_percent': '10.0000'}
    assert changes[2] == {'display_price_difference': '-2.2', 'display_price_change_percent': '-10.0000'}
    assert result['summary'] == {'first_to_last_close_change': {'display_price_difference': '-0.2', 'display_price_change_percent': '-1.0000'},
                                 'highest_high_literal': '23', 'lowest_low_literal': '19'}
    assert describe(original[:1])['summary']['first_to_last_close_change'] is None


@pytest.mark.parametrize('field,value,code', [
    ('symbol', '000001', 'DESCRIPTION_SYMBOL'),
    ('symbol', '０００００１.SZ', 'DESCRIPTION_SYMBOL'),
    ('date', '20250230', 'DESCRIPTION_DATE'),
    ('date', '20250111', 'DESCRIPTION_FUTURE_DATE'),
    ('date', '20990101', 'DESCRIPTION_FUTURE_DATE'),
    ('close', 'NaN', 'DESCRIPTION_NUMBER'),
    ('open', '２０', 'DESCRIPTION_NUMBER'),
    ('close', 20, 'DESCRIPTION_FIELDS'),
    ('high', '18', 'DESCRIPTION_OHLC'),
    ('low', '0', 'DESCRIPTION_OHLC'),
    ('volume', '-1', 'DESCRIPTION_NUMBER'),
    ('amount', '1e999', 'NUMBER_OUT_OF_RANGE'),
    ('amount', '1000000000000000000', None),
    ('amount', '1e18', 'DESCRIPTION_NUMBER_LIMIT'),
    ('amount', '1e19', 'DESCRIPTION_NUMBER_LIMIT'),
    ('available_at', '2099-01-01T00:00:00Z', 'DESCRIPTION_FIELDS'),
])
def test_bad_fields_refused_without_guessing(field, value, code):
    sample = rows()[:1]; sample[0][field] = value
    if code is None:
        assert describe(sample)['rows'][0]['raw_fields'][field] == value
    else:
        with pytest.raises(HTTPException) as exc: describe(sample)
        assert exc.value.detail['code'] == code


def test_duplicate_conflict_order_symbols_timing_and_bounds():
    sample = rows()
    conflict = deepcopy(sample[0]); conflict['close'] = '21'
    for invalid, code in (([sample[0], sample[0]], 'DESCRIPTION_ORDER'),
                          ([sample[0], conflict], 'DESCRIPTION_ORDER'),
                          (list(reversed(sample)), 'DESCRIPTION_ORDER'),
                          ([sample[0], {**sample[1], 'symbol': '000001.SH'}], 'DESCRIPTION_SYMBOL')):
        with pytest.raises(HTTPException) as exc: describe(invalid)
        assert exc.value.detail['code'] == code
    for received, evaluated, code in (
            ('2025-01-11', '2025-01-12T00:00:00Z', 'INVALID_TIME'),
            ('2025-01-12T01:00:00Z', '2025-01-12T00:00:00Z', 'DESCRIPTION_RECEIPT_FUTURE'),
            ('2025-01-09T08:00:00+08:00', '2025-01-12T00:00:00Z', 'DESCRIPTION_FUTURE_DATE')):
        with pytest.raises(HTTPException) as exc: describe(sample, received, evaluated)
        assert exc.value.detail['code'] == code
    for content, code in ((b'x' * 65537, 'DESCRIPTION_SIZE'),
                          (b'[' * 9 + b'0' + b']' * 9, 'PREVIEW_JSON_DEPTH'),
                          (b'[{"symbol":"a","symbol":"b"}]', 'DUPLICATE_JSON_KEY')):
        with pytest.raises(HTTPException) as exc:
            raw_preview.describe_prices(content, '2025-01-11T00:00:00Z', '2025-01-12T00:00:00Z')
        assert exc.value.detail['code'] == code
    many = [{**sample[0], 'date': (date(2020, 1, 1) + timedelta(days=i)).isoformat()} for i in range(129)]
    assert describe(many[:128])['row_count'] == 128
    with pytest.raises(HTTPException) as exc: describe(many)
    assert exc.value.detail['code'] == 'DESCRIPTION_ROWS'


def upload(client, *, synthetic=True, content=None, format='json'):
    body = {'file_name': 'self-authored-literal.' + format, 'format': format,
            'source': 'SELF_AUTHORED display transcription; source time 2025-01-10 16:07:08 (zone unknown)',
            'license': 'Self-authored test; false-label cases are not provider permission', 'synthetic': synthetic,
            'content_base64': base64.b64encode(content or json.dumps(rows()).encode()).decode()}
    response = client.post('/api/v1/data/raw-files', json=body, headers={'Idempotency-Key': str(uuid.uuid4())})
    assert response.status_code == 201, response.text
    return response.json()


def counts(var):
    names = ['raw_files', 'normalization_runs', 'normalization_attempts', 'datasets',
             'paper_forward_preparations', 'paper_virtual_records', 'api_idempotency', 'jobs']
    with closing(sqlite3.connect((var / 'business.sqlite').as_uri() + '?mode=ro', uri=True)) as conn:
        result = {name: conn.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0] for name in names}
    with closing(sqlite3.connect((var / 'ledger_shadow.sqlite').as_uri() + '?mode=ro', uri=True)) as conn:
        result.update({name: conn.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0] for name in ('accounts', 'orders', 'ledger_events')})
    return result


def test_actual_api_is_read_only_and_preserves_unverified_source(client, app):
    raw = upload(client, synthetic=False)  # self-authored false-label counterexample
    before = counts(app.state.var_dir)
    path = '/api/v1/data/raw-files/' + raw['id'] + '/price-description'
    first = client.get(path)
    assert first.status_code == 200, first.text
    assert first.headers['Cache-Control'] == 'no-store'
    result = first.json()
    assert result['source_declaration'] == raw['source']
    assert result['license_declaration'] == raw['license']
    assert result['server_received_at'] == raw['received_at']
    assert result['synthetic'] is False and result['provenance'] == 'manual_declaration'
    assert result['status'] == 'DESCRIPTION_ONLY' and result['formal_admission'] == 'BLOCKED'
    assert result['authorization'] == 'UNVERIFIED'
    assert not result['published'] and not result['real_runtime_enabled'] and not result['live_enabled']
    assert result['effective_forward_days'] == result['broker_calls'] == 0
    assert 'normalized_rows_sha256' not in result and 'admission_token' not in result
    assert result['rows'][0]['raw_fields']['amount'] == '1.234567e+05'
    with ThreadPoolExecutor(max_workers=2) as pool:
        again = list(pool.map(lambda _: client.get(path), range(4)))
    assert all(r.status_code == 200 and r.json()['rows'] == result['rows'] for r in again)
    assert counts(app.state.var_dir) == before
    # A descriptor is not a normalization/commit body; no publication ensues.
    rejected = client.post('/api/v1/data/normalization-runs', json=result, headers={'Idempotency-Key': str(uuid.uuid4())})
    assert rejected.status_code == 422
    after = counts(app.state.var_dir)
    assert after['api_idempotency'] == before['api_idempotency'] + 1  # explicit rejected POST audit, not GET
    assert all(after[k] == before[k] for k in before if k != 'api_idempotency')


def test_actual_api_integrity_auth_failure_retry_and_format(client, app, monkeypatch):
    raw = upload(client)
    path = '/api/v1/data/raw-files/' + raw['id'] + '/price-description'
    before = counts(app.state.var_dir)
    assert client.get(path, headers={'Authorization': 'Bearer absent'}).status_code == 401
    assert client.get(path, headers={'Authorization': 'Bearer ' + app.state.tokens['research_worker']}).status_code == 403
    assert client.get(path, headers={'Authorization': 'Bearer ' + app.state.tokens['viewer']}).status_code == 200
    assert client.get(path + '?evaluated_at=2099-01-01T00:00:00Z').status_code == 422
    with monkeypatch.context() as patch:
        def interrupted(*args): raise RuntimeError('self-authored read interruption')
        patch.setattr(raw_preview.raw_inputs, 'read_blob', interrupted)
        failed = client.get(path)
        assert failed.status_code == 500 and 'self-authored' not in failed.text
    assert counts(app.state.var_dir) == before
    assert client.get(path).status_code == 200
    # Tampering remains visible on every GET, including after a prior success.
    (app.state.var_dir / 'raw_inputs' / (raw['raw_sha256'] + '.bin')).write_bytes(b'corrupt')
    assert client.get(path).status_code == 409
    assert counts(app.state.var_dir) == before
    csv = upload(client, format='csv', content=b'symbol,date,open,high,low,close,volume,amount\n')
    rejected = client.get('/api/v1/data/raw-files/' + csv['id'] + '/price-description')
    assert rejected.status_code == 422 and rejected.json()['error']['code'] == 'DESCRIPTION_FORMAT'
