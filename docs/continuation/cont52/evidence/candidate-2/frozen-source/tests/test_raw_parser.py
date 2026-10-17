import csv
import io
import json
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api.raw_normalization import Units, normalize_bytes, factors

RECEIVED = '2026-10-06T10:00:00+00:00'
BASE = {'symbol': 'SH.600000', 'date': '2026-10-05', 'open': '10.12', 'high': '10.50',
        'low': '10.01', 'close': '10.21', 'volume': '123', 'amount': '456.789',
        'available_at': '2026-10-05T15:10:00+08:00'}


def units(volume='shares', amount='CNY'):
    return Units(volume=volume, amount=amount, price='CNY_PER_SHARE', **({'shares_per_lot': 100} if volume == 'lots' else {}))


def raw(row, kind='json'):
    if kind == 'json': return json.dumps([row]).encode()
    output = io.StringIO(newline='')
    writer = csv.DictWriter(output, fieldnames=list(row))
    writer.writeheader()
    writer.writerow(row)
    return output.getvalue().encode()


@pytest.mark.parametrize('kind', ['json', 'csv'])
@pytest.mark.parametrize('bom', [False, True])
def test_equivalent_decimal_units_and_bom(kind, bom):
    content = raw({**BASE, 'volume': '0.5', 'amount': '0.000000001'}, kind)
    if bom: content = b'\xef\xbb\xbf' + content
    row = normalize_bytes(content, kind, units('lots', 'THOUSAND_CNY'), RECEIVED)[0]
    assert row['volume'] == 50
    assert Decimal(row['amount_cny']) == Decimal('0.000001')
    assert row['volume_unit'] == 'shares'
    assert row['ingested_at'] == '2026-10-06T10:00:00Z'
    assert row['open'] == '10.12'


def test_json_number_preserves_decimal_text():
    content = raw(BASE).replace(b'"456.789"', b'123456789012345678.123456')
    result = normalize_bytes(content, 'json', units(), RECEIVED)[0]
    assert result['amount_cny'] == '123456789012345678.123456'


@pytest.mark.parametrize('decl', [
    {'volume': 'lots'}, {'volume': 'lots', 'shares_per_lot': 100.0},
    {'volume': 'shares', 'shares_per_lot': 100}, {'volume': 'shares', 'shares_per_lot': None},
    {'volume': 'lots', 'shares_per_lot': 10}, {'volume': 'share'}, {'volume': 'shares', 'other': 1}])
def test_explicit_units_reject_ambiguity(decl):
    with pytest.raises(ValidationError): Units(amount='CNY', price='CNY_PER_SHARE', **decl)


def test_factors():
    assert factors(units('lots', 'THOUSAND_CNY')) == {'volume_to_shares': '100', 'amount_to_cny': '1000', 'price_to_cny_per_share': '1'}


@pytest.mark.parametrize('field,value', [('volume', '-1'), ('amount', '-1'), ('volume', True), ('amount', False),
    ('volume', '1.5'), ('amount', '0.0000001'), ('amount', '1e999999999'), ('volume', '1000000000000001'),
    ('amount', '1000000000000000000'), ('amount', 'NaN'), ('open', 'Infinity'), ('close', True),
    ('revision', '1.0'), ('revision', '0'), ('revision', True), ('revision', '-1'), ('revision', '01')])
def test_invalid_quantities_and_revision(field, value):
    with pytest.raises(HTTPException) as exc:
        normalize_bytes(raw({**BASE, field: value}), 'json', units(), RECEIVED)
    assert exc.value.status_code == 422
    assert set(exc.value.detail) == {'code', 'message'}


@pytest.mark.parametrize('kind', ['json', 'csv'])
def test_fractional_shares_after_lot_conversion_rejected(kind):
    with pytest.raises(HTTPException) as exc:
        normalize_bytes(raw({**BASE, 'volume': '.001'}, kind), kind, units('lots'), RECEIVED)
    assert exc.value.detail['code'] == 'FRACTIONAL_QUANTITY'


@pytest.mark.parametrize('field,value', [('amount_cny', '12'), ('unknown', 'secret_should_not_leak'),
    ('volume_unit', 'lots'), ('amount_unit', 'THOUSAND_CNY'), ('price_unit', 'USD_PER_SHARE')])
def test_ambiguity_extra_fields_and_conflicting_units(field, value):
    with pytest.raises(HTTPException) as exc:
        normalize_bytes(raw({**BASE, field: value}), 'json', units(), RECEIVED)
    assert value not in str(exc.value.detail)


def test_matching_row_units_and_revision_accepted():
    row = {**BASE, 'volume_unit': 'lots', 'amount_unit': 'THOUSAND_CNY', 'price_unit': 'CNY_PER_SHARE', 'revision': 2}
    result = normalize_bytes(raw(row), 'json', units('lots', 'THOUSAND_CNY'), RECEIVED)[0]
    assert result['revision'] == 2
    assert result['volume'] == 12300
    assert Decimal(result['amount_cny']) == Decimal('456789')


def test_source_reception_not_trusted():
    result = normalize_bytes(raw({**BASE, 'ingested_at': '2020-01-01T00:00:00+08:00'}), 'json', units(), RECEIVED)[0]
    assert result['ingested_at'] == '2026-10-06T10:00:00Z'


@pytest.mark.parametrize('value', ['2020-01-01T00:00:00', 'not-a-time', None, 123])
def test_invalid_source_reception_rejected(value):
    with pytest.raises(HTTPException):
        normalize_bytes(raw({**BASE, 'ingested_at': value}), 'json', units(), RECEIVED)


@pytest.mark.parametrize('content', [b'[]', b'{}', b'[null]', b'[1]', b'[{"a":1,"a":2}]', b'[NaN]', b'[Infinity]', b'\xff'])
def test_invalid_json_structure(content):
    with pytest.raises(HTTPException): normalize_bytes(content, 'json', units(), RECEIVED)


@pytest.mark.parametrize('change', ['duplicate_header', 'ragged_extra', 'ragged_missing', 'missing_header'])
def test_csv_structural_defects(change):
    lines = raw(BASE, 'csv').decode().splitlines()
    if change == 'duplicate_header': lines[0] += ',amount'; lines[1] += ',1'
    elif change == 'ragged_extra': lines[1] += ',extra'
    elif change == 'ragged_missing': lines[1] = ','.join(lines[1].split(',')[:-1])
    else: lines = lines[1:]
    with pytest.raises(HTTPException): normalize_bytes(('\n'.join(lines)).encode(), 'csv', units(), RECEIVED)


def test_row_limit(monkeypatch):
    monkeypatch.setattr('apps.api.raw_normalization.MAX_ROWS', 1)
    content = json.dumps([BASE, BASE]).encode()
    with pytest.raises(HTTPException) as exc: normalize_bytes(content, 'json', units(), RECEIVED)
    assert exc.value.detail['code'] == 'ROW_LIMIT'
