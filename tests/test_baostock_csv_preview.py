"""Self-authored numbers, no provider data or SDK; actual retained-file API."""
import csv
import hashlib
import io
from datetime import datetime, timezone

import pytest
from apps.api import baostock_candidate as candidate
from test_raw_preview import counts, upload, preview

PROFILE = {'format_profile': 'baostock-daily-csv-v1'}


def bar(code='sz.000002', day='2020-02-03'):
    return dict(date=day, code=code, open='21.10', high='22.00', low='20.70',
                close='21.30', volume='321', amount='6.83730e+3', adjustflag='3',
                tradestatus='1', isST='0')


def encoded(rows=None, headers=None, *, bom=False):
    stream = io.StringIO(newline='')
    writer = csv.writer(stream, lineterminator='\r\n', quoting=csv.QUOTE_ALL)
    columns = list(candidate.FIELDS) if headers is None else headers
    writer.writerow(columns)
    for row in ([bar(), bar('sh.600004')] if rows is None else rows):
        writer.writerow([row.get(k, '') for k in columns])
    return (b'\xef\xbb\xbf' if bom else b'') + stream.getvalue().encode()


def test_narrow_structure_keeps_spelling_order_and_unknown_facts():
    data = encoded(headers=list(reversed(candidate.FIELDS)), bom=True)
    result = candidate.inspect_csv(data)
    assert result['columns'] == list(reversed(candidate.FIELDS))
    assert [r['symbol'] for r in result['rows']] == ['SZ.000002', 'SH.600004']
    assert result['rows'][0]['raw_fields'] == bar()
    assert result['rows'][0]['raw_fields']['amount'] == '6.83730e+3'
    assert result['units'] is result['historical_available_at'] is result['timezone'] is None
    assert result['request_parameters'] is None and result['request_parameters_verified'] is False
    assert result['status_semantics_verified'] is result['calendar_coverage_verified'] is False
    documented = result['documented_field_contract']
    assert documented['volume_unit'] == 'shares' and documented['amount_unit'] == 'CNY'
    assert documented['tradestatus'] == {'1': 'TRADING', '0': 'SUSPENDED'}
    assert documented['isST'] == {'1': True, '0': False}
    assert documented['null_status_default'] is None
    assert result['previous_close_verified'] is False


@pytest.mark.parametrize('field,value,code', [
    ('code', '000002', 'SYMBOL'), ('code', 'SZ.000002', 'SYMBOL'),
    ('code', 'sz.000００２', 'SYMBOL'), ('code', 'sh.000002', 'SYMBOL'),
    ('date', '20200203', 'DATE'), ('date', '2020-02-30', 'DATE'),
    ('adjustflag', '2', 'ADJUSTMENT'), ('adjustflag', '', 'ROW_SHAPE'),
    ('amount', 'NaN', 'NUMBER'), ('amount', '1e9999', 'NUMBER'),
    ('volume', '-1', 'NUMBER'), ('close', '２１.30', 'NUMBER'),
    ('high', '19', 'OHLC'), ('low', '0', 'OHLC'), ('volume', '0', 'ACTIVITY'),
])
def test_invalid_cell_fails_whole_projection(field, value, code):
    row = bar(); row[field] = value
    with pytest.raises(candidate.CandidateError, match='^BAOSTOCK_CSV_' + code + '$'):
        candidate.inspect_csv(encoded([bar('sh.600004'), row]))


@pytest.mark.parametrize('fault,code', [
    ('empty', 'EMPTY'), ('header_missing', 'HEADER'), ('header_duplicate', 'HEADER'),
    ('header_extra', 'HEADER'), ('duplicate', 'DUPLICATE'), ('conflict', 'DUPLICATE'),
    ('two_sz', 'SYMBOL_BUDGET'), ('eight_days', 'DATE_BUDGET'),
    ('ragged', 'ROW_SHAPE'), ('malformed', 'SYNTAX'), ('encoding', 'ENCODING'),
    ('delimiter', 'SYNTAX'), ('bytes', 'BYTES'),
])
def test_file_scope_rejects_without_partial_result(fault, code):
    data = encoded()
    if fault == 'empty': data = encoded([])
    if fault == 'header_missing': data = encoded(headers=list(candidate.FIELDS)[:-1])
    if fault == 'header_duplicate': data = encoded(headers=list(candidate.FIELDS)[:-1]+['date'])
    if fault == 'header_extra': data = encoded(headers=list(candidate.FIELDS)+['available_at'])
    if fault == 'duplicate': data = encoded([bar(), bar()])
    if fault == 'conflict':
        other = bar(); other['amount'] = '6000'; data = encoded([bar(), other])
    if fault == 'two_sz': data = encoded([bar(), bar('sz.000003')])
    if fault == 'eight_days': data = encoded([bar(), bar(day='2020-02-10')])
    if fault == 'ragged': data += b'"2020-02-04"\r\n'
    if fault == 'malformed': data += b'"unclosed'
    if fault == 'encoding': data += '非UTF8'.encode('gbk')
    if fault == 'delimiter': data = data.replace(b',', b';')
    if fault == 'bytes': data = b'x' * (candidate.MAX_BYTES+1)
    with pytest.raises(candidate.CandidateError, match='^BAOSTOCK_CSV_' + code + '$'):
        candidate.inspect_csv(data)


@pytest.mark.parametrize('changes,code', [
    ({'tradestatus': '2'}, 'BAOSTOCK_CSV_STATUS'),
    ({'isST': 'unknown'}, 'BAOSTOCK_CSV_STATUS'),
    ({'tradestatus': '0'}, 'BAOSTOCK_CSV_SUSPENSION'),
    ({'tradestatus': '0', 'volume': '0', 'amount': '0'}, 'BAOSTOCK_CSV_SUSPENSION'),
])
def test_documented_state_rejects_contradiction(changes, code):
    row = bar(); row.update(changes)
    with pytest.raises(candidate.CandidateError, match='^' + code + '$'):
        candidate.inspect_csv(encoded([bar('sh.600004'), row]))


@pytest.mark.parametrize('field', ['tradestatus', 'isST'])
def test_empty_status_has_no_documented_default(field):
    row = bar(); row[field] = ''
    with pytest.raises(candidate.CandidateError, match='BAOSTOCK_CSV_ROW_SHAPE'):
        candidate.inspect_csv(encoded([row]))


def test_documented_suspension_preserves_values_without_inventing_previous_close():
    row = bar(); row.update(open='21.30000', high='21.30000', low='21.30000', close='21.30000',
                            volume='0', amount='0.0000', tradestatus='0', isST='1')
    result = candidate.inspect_csv(encoded([row]))
    assert result['rows'][0]['raw_fields'] == row
    assert 'trade_status' not in result['rows'][0] and 'company_action' not in result['rows'][0]
    assert result['calendar_coverage_verified'] is False


def test_raw_precision_and_price_change_are_not_preclose_or_adjustment_inference():
    previous = bar(); next_row = bar(day='2020-02-04')
    next_row.update(open='17.123456', high='18.123456', low='17.000000', close='17.923456', amount='5.753429376e3')
    result = candidate.inspect_csv(encoded([previous, next_row]))
    assert result['rows'][1]['raw_fields'] == next_row
    assert 'preclose' not in result['rows'][1]['raw_fields']
    # preclose/turn are outside this profile, not silently ignored or generated.
    with pytest.raises(candidate.CandidateError, match='BAOSTOCK_CSV_HEADER'):
        candidate.inspect_csv(encoded([next_row], headers=list(candidate.FIELDS)+['preclose']))


def test_seven_day_two_symbol_limit_not_claimed_as_calendar():
    rows = [bar(code, f'2020-02-{day:02d}') for code in ('sh.600004', 'sz.000002') for day in range(3, 10)]
    result = candidate.inspect_csv(encoded(rows))
    assert len(result['rows']) == 14 and result['calendar_coverage_verified'] is False
    with pytest.raises(candidate.CandidateError, match='BAOSTOCK_CSV_ROWS'):
        candidate.inspect_csv(encoded(rows + [bar()]))


@pytest.mark.parametrize('synthetic', [True, False])
def test_actual_receipt_preview_is_readonly_idempotent_and_preserves_source(client, app, synthetic):
    # False is a deliberately unverified source label on self-authored bytes.
    content = encoded(bom=True)
    start = datetime.now(timezone.utc)
    raw = upload(client, content=content, format='csv', synthetic=synthetic)
    end = datetime.now(timezone.utc)
    assert start <= datetime.fromisoformat(raw['received_at']) <= end
    repeated = upload(client, content=content, format='csv', synthetic=synthetic)
    assert repeated['duplicate'] and repeated['received_at'] == raw['received_at']
    before = counts(app.state.var_dir)
    generic = preview(client, raw)
    assert generic['checks']['format'] == 'FAIL'
    result = preview(client, raw, **PROFILE)
    assert result['status'] == 'BLOCKED' and result['checks']['format'] == 'PASS'
    assert result['limits'] == {'bytes': 65536, 'rows': 14, 'symbols': 2,
                                'symbols_per_exchange': 1, 'date_span_days': 7, 'cell_characters': 40}
    assert result['normalized_rows_sha256'] is None and result['timing'] is None
    assert result['checks']['units'] == result['checks']['reference'] == 'NOT_RUN'
    assert result['server_received_at'] == raw['received_at']
    assert result['raw_sha256'] == hashlib.sha256(content).hexdigest()
    projection = result['source_projection']
    assert projection['synthetic'] is synthetic and projection['provenance'] == raw['provenance']
    assert projection['source_declaration'] == raw['source']
    assert projection['license_declaration'] == raw['license']
    assert projection['rows'][0]['raw_fields']['amount'] == '6.83730e+3'
    assert preview(client, raw, **PROFILE) == result
    fetched = client.get('/api/v1/data/raw-files/' + raw['id'] + '/content')
    assert fetched.status_code == 200 and fetched.content == content
    assert counts(app.state.var_dir) == before
    assert before['accounts'] == before['orders'] == before['paper_virtual_records'] == 0
    assert before['normalization_runs'] == before['datasets'] == 0


def test_profile_does_not_accept_unit_or_reference_override_and_is_not_normalizer(client, app):
    raw = upload(client, content=encoded(), format='csv')
    before = counts(app.state.var_dir)
    path = '/api/v1/data/raw-files/' + raw['id'] + '/preview'
    for extra in ({'volume': 'shares'}, {'reference_version_id': 'ref_'+'0'*24}):
        response = client.get(path, params={**PROFILE, **extra})
        assert response.status_code == 422 and response.json()['error']['code'] == 'BAOSTOCK_PROFILE_DIAGNOSTIC_ONLY'
    assert client.get(path, params=[('format_profile', 'baostock-daily-csv-v1')]*2).status_code == 422
    assert client.get(path, params={'format_profile': 'auto'}).status_code == 422
    from apps.api import raw_normalization as normalizer
    from fastapi import HTTPException
    with pytest.raises(HTTPException) as error:
        normalizer.normalize_bytes(encoded(), 'csv', normalizer.Units(volume='shares', amount='CNY', price='CNY_PER_SHARE'), raw['received_at'])
    assert error.value.detail['code'] == 'MISSING_FIELDS'
    assert counts(app.state.var_dir) == before


def test_profile_failure_and_blob_tamper_do_not_leave_partial_preview(client, app):
    bad = encoded([bar(), bar()]); raw = upload(client, content=bad, format='csv')
    result = preview(client, raw, **PROFILE)
    assert result['checks']['format'] == 'FAIL' and 'source_projection' not in result
    assert result['issues'][0]['code'] == 'BAOSTOCK_CSV_DUPLICATE'
    from apps.api.raw_inputs import raw_folder
    path = raw_folder(app.state.var_dir) / (raw['raw_sha256'] + '.bin')
    # Only this newly created test original, never default/user evidence.
    with path.open('ab') as stream: stream.write(b'altered')
    before = counts(app.state.var_dir)
    response = client.get('/api/v1/data/raw-files/' + raw['id'] + '/preview', params=PROFILE)
    assert response.status_code == 409
    assert counts(app.state.var_dir) == before


def test_profile_uses_existing_read_permissions_and_requires_csv(client, app):
    raw = upload(client, content=encoded(), format='csv')
    path = '/api/v1/data/raw-files/' + raw['id'] + '/preview'
    before = counts(app.state.var_dir)
    denied = client.get(path, params=PROFILE, headers={'Authorization': ''})
    assert denied.status_code == 401
    viewer = client.get(path, params=PROFILE,
                        headers={'Authorization': 'Bearer ' + app.state.tokens['viewer']})
    assert viewer.status_code == 200 and viewer.json()['status'] == 'BLOCKED'
    assert counts(app.state.var_dir) == before
    noncsv = upload(client)
    before = counts(app.state.var_dir)
    result = preview(client, noncsv, **PROFILE)
    assert result['checks']['format'] == 'FAIL'
    assert result['issues'][0]['code'] == 'BAOSTOCK_CSV_FORMAT'
    assert 'source_projection' not in result and counts(app.state.var_dir) == before


def test_api_distinguishes_documented_meanings_from_sample_authenticity(client, app):
    row = bar(); row.update(open='21.30000', high='21.30000', low='21.30000', close='21.30000',
                            volume='0', amount='0.0000', tradestatus='0', isST='1')
    raw = upload(client, content=encoded([row]), format='csv', synthetic=False)
    before = counts(app.state.var_dir)
    result = preview(client, raw, **PROFILE)
    assert result['checks']['format'] == 'PASS' and result['status'] == 'BLOCKED'
    projection = result['source_projection']
    assert projection['documented_field_contract']['amount_table_decimal_places'] == 4
    assert projection['rows'][0]['raw_fields'] == row
    assert projection['units'] is None and projection['status_semantics_verified'] is False
    assert projection['synthetic'] is False and projection['provider_verified'] is False
    assert counts(app.state.var_dir) == before
    row.update(open='21.30', high='22', volume='1', amount='21.30')
    raw = upload(client, content=encoded([row]), format='csv')
    before = counts(app.state.var_dir)
    rejected = preview(client, raw, **PROFILE)
    assert rejected['issues'][0]['code'] == 'BAOSTOCK_CSV_SUSPENSION'
    assert 'source_projection' not in rejected and counts(app.state.var_dir) == before


def test_actual_api_response_and_request_contract_in_chinese_component(client, app, tmp_path):
    import base64
    import json
    import os
    from pathlib import Path
    import subprocess

    content = encoded()
    raw = upload(client, content=content, format='csv')
    before = counts(app.state.var_dir)
    result = preview(client, raw, **PROFILE)
    fixture = tmp_path / 'actual-preview.json'
    fixture.write_text(json.dumps({'raw': raw, 'result': result,
        'content_base64': base64.b64encode(content).decode()}, ensure_ascii=False))
    web = Path(__file__).resolve().parents[1] / 'apps/web'
    child = subprocess.run(['node', '--test', 'tests/rawPreview.test.mjs'], cwd=web,
        env={**os.environ, 'RAW_PREVIEW_FIXTURE': str(fixture), 'RAW_PREVIEW_CACHE': str(tmp_path/'component-cache'),
             'NODE_OPTIONS': '--max-old-space-size=1024'}, capture_output=True, text=True, timeout=45)
    (tmp_path/'components.log').write_text(child.stdout + child.stderr)
    assert child.returncode == 0, child.stdout + child.stderr
    assert 'actual API' in child.stdout
    assert counts(app.state.var_dir) == before
    assert before['accounts'] == before['orders'] == before['paper_virtual_records'] == 0


def test_http_entry_serves_baostock_profile_build(client, tmp_path):
    import json
    import re
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / 'apps/web/dist'
    page = client.get('/')
    assert page.status_code == 200 and page.content == (root/'index.html').read_bytes()
    assets = re.findall(r'(?:src|href)="(/assets/[A-Za-z0-9._-]+)"', page.text)
    assert assets and any(a.endswith('.js') for a in assets)
    records = []
    for asset in assets:
        response = client.get(asset)
        assert response.status_code == 200 and response.content == (root/asset.lstrip('/')).read_bytes()
        if asset.endswith('.js'):
            assert b'baostock-daily-csv-v1' in response.content
            assert 'BaoStock CSV 只读预检'.encode() in response.content
        records.append({'path': asset, 'sha256': hashlib.sha256(response.content).hexdigest(), 'status': response.status_code})
    (tmp_path/'http-entry.json').write_text(json.dumps({'index_sha256': hashlib.sha256(page.content).hexdigest(),
        'assets': records, 'mode': 'ISOLATED_TESTCLIENT_STATIC_NOT_BROWSER_OR_WINDOWS'}, indent=2))
