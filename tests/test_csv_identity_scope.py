"""ASCII security-code regression; all samples and reference claims are invented.

No reference-data test helper is imported. Invalid reference requests carry an
otherwise valid ASCII instrument_id so rejection exercises local_code itself.
"""
import base64
import csv
import io
import json
import uuid

from fastapi import HTTPException
from pydantic import ValidationError
import pytest

from apps.api.core import database, digest
from apps.api.data import DailyBar
from apps.api.raw_normalization import Units, normalize_bytes
from apps.api.reference_data import Instrument, ReferenceImport


DATE = '2024-09-02'
RECEIVED = '2026-11-10T09:00:00+00:00'
UNITS = {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'}


def sample(symbol):
    return {'symbol': symbol, 'date': DATE, 'open': '12.30', 'high': '12.40', 'low': '12.20',
            'close': '12.30', 'volume': '1200', 'amount': '14760', 'currency': 'CNY',
            'price_type': 'raw', 'trade_status': 'TRADING', 'company_action': 'NONE',
            'event_time': DATE + 'T15:00:00+08:00', 'available_at': DATE + 'T15:05:00+08:00',
            'limit_up_price': '13.53', 'limit_down_price': '11.07', 'revision': '1'}


def instrument(exchange, code):
    return {'instrument_id': 'ins_selfauth_ascii_' + exchange, 'exchange': exchange, 'local_code': code,
            'security_type': 'STOCK', 'board': 'MAINBOARD', 'currency': 'CNY', 'listed_at': DATE,
            'name_history': [{'name': '自制代码语法夹具，非真实证券断言', 'effective_from': DATE,
                              'available_at': '2024-09-01T00:00:00+08:00'}],
            'status_history': [{'status': 'TRADING', 'effective_from': DATE,
                                'available_at': '2024-09-01T00:00:00+08:00'}]}


def reference(exchange, code):
    return {'name': 'self-authored ASCII regression', 'source': 'fixture://ascii-scope', 'source_version': '1',
            'license': 'self-authored engineering only', 'source_document': 'fixture://ascii-scope',
            'synthetic': True, 'provenance': 'synthetic_fixture', 'coverage_start': DATE, 'coverage_end': DATE,
            'instruments': [instrument(exchange, code)],
            'calendar': [{'exchange': e, 'date': DATE, 'is_open': True,
                          'available_at': '2024-09-01T00:00:00+08:00', 'reason': 'invented test calendar'} for e in ('SH', 'SZ')]}


def payload(row, kind):
    if kind == 'json':
        return json.dumps([row], ensure_ascii=False).encode('utf-8')
    text = io.StringIO(newline=''); writer = csv.DictWriter(text, fieldnames=list(row), quoting=csv.QUOTE_ALL)
    writer.writeheader(); writer.writerow(row)
    return text.getvalue().encode('utf-8-sig')


def bar(row):
    value = dict(row); value['amount_cny'] = value.pop('amount')
    value['volume'] = int(value['volume']); value['revision'] = int(value['revision'])
    return value


def business_counts(app):
    result = {}
    with database(app.state.var_dir) as c:
        for table in ('datasets', 'normalization_runs', 'normalization_attempts', 'reference_versions',
                      'instrument_registry', 'paper_forward_preparations', 'paper_virtual_records'):
            result[table] = c.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
    with database(app.state.var_dir, 'ledger_shadow.sqlite') as c:
        for table in ('accounts', 'orders', 'fills', 'ledger_events', 'lots'):
            result['ledger.' + table] = c.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
    return result


@pytest.mark.parametrize('exchange,code', [('SZ', '000３２１'), ('SZ', '000٣٢١'),
                                         ('SH', '601２３４'), ('SH', '601٢٣٤')])
def test_unicode_digits_rejected_by_models_raw_preview_and_reference_api(client, app, exchange, code):
    row = sample(exchange + '.' + code)
    with pytest.raises(ValidationError): DailyBar.model_validate(bar(row))
    with pytest.raises(ValidationError): Instrument.model_validate(instrument(exchange, code))
    before = business_counts(app)
    for kind in ('csv', 'json'):
        content = payload(row, kind)
        with pytest.raises(HTTPException) as caught:
            normalize_bytes(content, kind, Units(**UNITS), RECEIVED)
        assert caught.value.detail['code'] == 'INVALID_DAILY_BAR'
        response = client.post('/api/v1/data/raw-files', json={
            'file_name': 'self-authored-ascii-regression.' + kind, 'format': kind,
            'content_base64': base64.b64encode(content).decode('ascii'), 'source': 'fixture://ascii-scope',
            'license': 'self-authored engineering only', 'synthetic': True}, headers={'Idempotency-Key': str(uuid.uuid4())})
        assert response.status_code == 201, response.text
        raw = response.json(); assert raw['raw_sha256'] == digest(content)
        retained = client.get('/api/v1/data/raw-files/' + raw['id'] + '/content')
        assert retained.status_code == 200 and retained.content == content
        checked = client.get('/api/v1/data/raw-files/' + raw['id'] + '/preview', params=UNITS)
        assert checked.status_code == 200, checked.text
        result = checked.json()
        assert result['status'] == 'BLOCKED' and 'INVALID_DAILY_BAR' in {i['code'] for i in result['issues']}
        assert result['published'] is False and result['authorization'] == 'UNVERIFIED'
        assert result['effective_forward_days'] == result['broker_calls'] == 0
    good = '000321' if exchange == 'SZ' else '601234'
    ReferenceImport.model_validate(reference(exchange, good))
    invalid = reference(exchange, code)
    assert invalid['instruments'][0]['instrument_id'].isascii()
    rejected = client.post('/api/v1/data/reference-versions', json=invalid,
                           headers={'Idempotency-Key': str(uuid.uuid4())})
    assert rejected.status_code == 422
    assert 'local_code' in rejected.text and 'instrument_id' not in rejected.text
    assert business_counts(app) == before


@pytest.mark.parametrize('exchange,code', [('SZ', '000321'), ('SH', '601234')])
def test_ascii_codes_and_leading_zeroes_are_preserved(exchange, code):
    symbol = exchange + '.' + code; row = sample(symbol)
    assert DailyBar.model_validate(bar(row)).symbol == symbol
    assert Instrument.model_validate(instrument(exchange, code)).local_code == code
    for kind in ('csv', 'json'):
        result = normalize_bytes(payload(row, kind), kind, Units(**UNITS), RECEIVED)
        assert result[0]['symbol'] == symbol and type(result[0]['symbol']) is str


@pytest.mark.parametrize('exchange,code', [('SH', '000321'), ('SZ', '601234')])
def test_ascii_code_with_wrong_exchange_is_rejected(exchange, code):
    row = sample(exchange + '.' + code)
    with pytest.raises(ValidationError): DailyBar.model_validate(bar(row))
    with pytest.raises(ValidationError): Instrument.model_validate(instrument(exchange, code))
    for kind in ('csv', 'json'):
        with pytest.raises(HTTPException) as caught:
            normalize_bytes(payload(row, kind), kind, Units(**UNITS), RECEIVED)
        assert caught.value.detail['code'] == 'INVALID_DAILY_BAR'
