"""Self-authored tiny samples through the actual authenticated application."""
import base64
import csv
import io
import json
import os
from pathlib import Path
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing

import pytest
from test_reference_data import reference_payload, send

UNITS = {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'}


def row(**changes):
    return {'symbol': 'SH.600000', 'date': '2025-01-06', 'open': '10', 'high': '11',
            'low': '9', 'close': '10', 'volume': '100', 'amount': '1000',
            'available_at': '2025-01-06T15:05:00+08:00', 'event_time': '2025-01-06T15:00:00+08:00',
            'price_type': 'raw', 'currency': 'CNY', 'trade_status': 'TRADING',
            'company_action': 'NONE', 'limit_up_price': '11', 'limit_down_price': '9', **changes}


def upload(client, rows=None, *, content=None, format='json', synthetic=True):
    body = {'file_name': 'self-authored-sample.' + format, 'format': format,
            'source': 'self-authored test; no provider', 'license': 'self-authored test only',
            'synthetic': synthetic, 'content_base64': base64.b64encode(content if content is not None else json.dumps(rows or [row()]).encode()).decode()}
    return send(client, '/api/v1/data/raw-files', body)


def preview(client, raw, **params):
    response = client.get('/api/v1/data/raw-files/' + raw['id'] + '/preview', params=params)
    assert response.status_code == 200, response.text
    result = response.json()
    assert result['published'] is False and result['authorization'] == 'UNVERIFIED'
    assert result['effective_forward_days'] == result['broker_calls'] == 0
    assert result['live_enabled'] is result['real_runtime_enabled'] is result['provider_verified'] is False
    return result


def codes(result):
    return {x['code'] for x in result['issues']}


def counts(var):
    with closing(sqlite3.connect((var / 'business.sqlite').as_uri() + '?mode=ro', uri=True)) as c:
        result = {name: c.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0] for name in
                  ['raw_files', 'normalization_runs', 'normalization_attempts', 'datasets', 'paper_forward_preparations', 'paper_virtual_records', 'api_idempotency']}
    with closing(sqlite3.connect((var / 'ledger_shadow.sqlite').as_uri() + '?mode=ro', uri=True)) as c:
        result.update({name: c.execute('SELECT COUNT(*) FROM ' + name).fetchone()[0] for name in ['accounts', 'orders']})
    return result


def test_preview_exists_before_units_reference_or_publication(client, app):
    raw = upload(client)
    before = counts(app.state.var_dir)
    result = preview(client, raw)
    assert result['row_count'] == 1 and result['status'] == 'BLOCKED'
    assert {'UNITS_REQUIRED', 'REFERENCE_REQUIRED'} <= codes(result)
    assert result['server_received_at'] == raw['received_at']
    assert counts(app.state.var_dir) == before


def test_complete_preview_reception_reference_and_explicit_publication(client, app):
    raw = upload(client)
    ref = send(client, '/api/v1/data/reference-versions', reference_payload({'rows': [row()]}))
    before = counts(app.state.var_dir)
    result = preview(client, raw, **UNITS, reference_version_id=ref['id'])
    assert result['status'] == 'CHECKS_PASSED' and result['issues'] == []
    assert result['reference']['server_registered_at'] == ref['created_at']
    assert result['timing']['provider_first_availability_verified'] is False
    assert result['timing']['declared_available_at_last'] == '2025-01-06T07:05:00+00:00'
    assert counts(app.state.var_dir) == before
    with ThreadPoolExecutor(max_workers=2) as pool:
        again = list(pool.map(lambda _: preview(client, raw, **UNITS, reference_version_id=ref['id']), range(2)))
    assert all(item == result for item in again)
    assert counts(app.state.var_dir) == before
    duplicate = upload(client)
    assert duplicate['id'] == raw['id'] and duplicate['received_at'] == raw['received_at']
    normalized = send(client, '/api/v1/data/normalization-runs', {'raw_file_id': raw['id'], 'name': 'separately confirmed synthetic publication', 'reference_version_id': ref['id'], 'units': UNITS})
    assert normalized['lineage']['normalized_rows_sha256'] == result['normalized_rows_sha256']
    if target := os.getenv('RAW_PREVIEW_FIXTURE'):
        Path(target).write_text(json.dumps({'raw': raw, 'result': result, 'normalized': normalized}, ensure_ascii=False))


@pytest.mark.parametrize('changes,expected', [
    ({'price_type': 'pre'}, 'INVALID_DAILY_BAR'),
    ({'available_at': '2025-01-06T14:59:00+08:00'}, 'FUTURE_LEAKAGE'),
    ({'volume_unit': 'lots'}, 'UNIT_CONFLICT'),
    ({'trade_status': 'SUSPENDED'}, 'INVALID_TRADE_STATUS'),
    ({'company_action': 'UNKNOWN'}, 'COMPANY_ACTION_REVIEW_REQUIRED'),
    ({'date': '2025-01-06T00:00:00Z'}, 'INVALID_BUSINESS_DATE'),
])
def test_unsafe_input_is_not_silently_accepted(client, changes, expected):
    result = preview(client, upload(client, [row(**changes)]), **UNITS)
    assert expected in codes(result) and result['status'] == 'BLOCKED'


def test_no_defaults_for_status_adjustment_and_action(client):
    r = row()
    for field in ('trade_status', 'price_type', 'company_action'): del r[field]
    result = preview(client, upload(client, [r]), **UNITS)
    issue = next(x for x in result['issues'] if x['code'] == 'EXPLICIT_FIELDS_REQUIRED')
    assert issue['fields'] == ['company_action', 'price_type', 'trade_status']
    assert result['normalized_rows_sha256'] is None


def test_csv_missing_fields_encoding_duplicate_and_error_redaction(client):
    missing = preview(client, upload(client, content=b'symbol,date,TOP_SECRET_PATH\nSH.600000,2025-01-06,/private/token\n', format='csv'))
    assert 'MISSING_FIELDS' in codes(missing)
    assert set(missing['issues'][0]['location']['fields']) >= {'available_at', 'volume', 'amount'}
    assert 'TOP_SECRET_PATH' not in json.dumps(missing) and '/private/token' not in json.dumps(missing)
    assert 'INVALID_ENCODING' in codes(preview(client, upload(client, content=b'\xff', format='csv')))
    duplicate = preview(client, upload(client, [row(), row()]), **UNITS)
    assert 'DUPLICATE_KEY' in codes(duplicate)
    assert 'DUPLICATE_JSON_KEY' in codes(preview(client, upload(client, content=b'[{"secret":"a","secret":"b"}]')))


def test_bounded_read_parse_and_no_partial_success(client, monkeypatch):
    from apps.api import raw_preview
    oversized = upload(client, content=b' ' * (65536 + 1))
    with monkeypatch.context() as m:
        m.setattr(raw_preview.raw_inputs, 'read_blob', lambda *a: pytest.fail('oversize blob must not be read'))
        assert 'PREVIEW_SIZE_LIMIT' in codes(preview(client, oversized))
    assert 'PREVIEW_ROW_LIMIT' in codes(preview(client, upload(client, [row()] * 129)))
    assert 'PREVIEW_JSON_DEPTH' in codes(preview(client, upload(client, content=b'[' * 9 + b'0' + b']' * 9)))
    assert preview(client, upload(client, [row()] * 128))['row_count'] == 128


def test_every_get_rechecks_integrity_and_never_transfers_permission(client, app):
    raw = upload(client, synthetic=False)  # still self-authored, false is an untrusted declaration
    result = preview(client, raw, **UNITS)
    assert result['authorization'] == 'UNVERIFIED'
    path = '/api/v1/data/raw-files/' + raw['id'] + '/preview'
    assert client.get(path, headers={'Authorization': 'Bearer absent'}).status_code == 401
    assert client.get(path, headers={'Authorization': 'Bearer ' + app.state.tokens['research_worker']}).status_code == 403
    assert client.get(path, headers={'Authorization': 'Bearer ' + app.state.tokens['viewer']}).status_code == 200
    (app.state.var_dir / 'raw_inputs' / (raw['raw_sha256'] + '.bin')).write_bytes(b'self-authored test corruption')
    assert client.get(path).status_code == 409


def test_partial_units_rejected_without_guessing(client):
    raw = upload(client)
    response = client.get('/api/v1/data/raw-files/' + raw['id'] + '/preview', params={'volume': 'lots'})
    assert response.status_code == 422


def test_manual_label_preview_pass_is_not_permission_or_virtual_admission(client, app, monkeypatch):
    from test_paper_virtual import setup, session
    plan, source, _ = setup(client, monkeypatch, synthetic=False)
    raw = upload(client, synthetic=False)  # only a self-authored false-label counterexample
    result = preview(client, raw, **UNITS, reference_version_id=source['spec']['reference_version_id'])
    assert result['status'] == 'CHECKS_PASSED' and result['authorization'] == 'UNVERIFIED'
    before = counts(app.state.var_dir)
    rejected = session(client, plan)
    assert rejected.status_code == 403 and 'PAPER_VIRTUAL_SYNTHETIC_ONLY' in rejected.text
    after = counts(app.state.var_dir)
    assert all(after[k] == before[k] for k in before if k != 'api_idempotency')
    assert after['accounts'] == after['orders'] == after['paper_virtual_records'] == 0


def test_reference_budget_missing_calendar_and_read_connection_closure(client, monkeypatch):
    from apps.api import raw_preview
    r = row()
    raw = upload(client)
    body = reference_payload({'rows': [r]})
    body['calendar'][0]['is_open'] = False
    ref = send(client, '/api/v1/data/reference-versions', body)
    original = raw_preview.sqlite3.connect
    opened = []
    def connect(*a, **k):
        c = original(*a, **k); opened.append(c); return c
    with monkeypatch.context() as m:
        m.setattr(raw_preview.sqlite3, 'connect', connect)
        result = preview(client, raw, **UNITS, reference_version_id=ref['id'])
        assert 'CALENDAR_CLOSED_OR_MISSING' in codes(result)
        assert result['checks']['units'] == 'PASS' and result['checks']['reference'] == 'FAIL'
        m.setattr(raw_preview, 'MAX_REFERENCE_BYTES', 10)
        assert 'PREVIEW_REFERENCE_LIMIT' in codes(preview(client, raw, **UNITS, reference_version_id=ref['id']))
    for c in opened:
        with pytest.raises(sqlite3.ProgrammingError): c.execute('SELECT 1')


def test_csv_exact_fields_and_date_span_bounds(client):
    output = io.StringIO(); writer = csv.DictWriter(output, fieldnames=list(row()))
    writer.writeheader(); writer.writerow(row())
    result = preview(client, upload(client, content=output.getvalue().encode('utf-8-sig'), format='csv'), **UNITS)
    assert result['checks']['format'] == result['checks']['units'] == 'PASS'
    ref = send(client, '/api/v1/data/reference-versions', reference_payload({'rows': [row()]}))
    r2 = row(date='2026-01-07', event_time='2026-01-07T15:00:00+08:00', available_at='2026-01-07T15:05:00+08:00')
    result = preview(client, upload(client, [row(), r2]), **UNITS, reference_version_id=ref['id'])
    assert 'PREVIEW_DATE_SPAN_LIMIT' in codes(result)


def test_explicit_lots_thousands_query_matches_published_shares(client):
    raw = upload(client, [row(volume='1', amount='1', volume_unit='lots', amount_unit='THOUSAND_CNY')])
    ref = send(client, '/api/v1/data/reference-versions', reference_payload({'rows': [row()]}))
    units = {'volume': 'lots', 'shares_per_lot': 100, 'amount': 'THOUSAND_CNY', 'price': 'CNY_PER_SHARE'}
    result = preview(client, raw, **units, reference_version_id=ref['id'])
    assert result['status'] == 'CHECKS_PASSED'
    normalized = send(client, '/api/v1/data/normalization-runs', {'raw_file_id': raw['id'], 'name': 'explicit units only', 'reference_version_id': ref['id'], 'units': units})
    assert result['normalized_rows_sha256'] == normalized['lineage']['normalized_rows_sha256']
