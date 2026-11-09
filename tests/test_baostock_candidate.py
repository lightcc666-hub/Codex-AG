"""Self-authored projection bytes only; no SDK or market connection."""
import copy
from datetime import datetime, timezone
import hashlib
import json
import threading

import pytest
from apps.api import baostock_candidate as candidate


def projection(plan):
    if plan['method'] == 'query_trade_dates':
        fields = ['calendar_date', 'is_trading_day']
        rows = [['2020-01-03', '1'], ['2020-01-04', '0'], ['2020-01-05', '0']]
    else:
        fields = list(candidate.FIELDS)
        rows = [['2020-01-03', plan['kwargs']['code'], '10', '11', '9', '10',
                 '100', '1000', '3', '1', '0']]
    return {'request': plan, 'fields': fields, 'rows': rows, 'terminal_error_code': '0',
            'completion': 'COMPLETE_SYNTHETIC', 'source_kind': 'PROJECT_SYNTHETIC_SDK_PROJECTION'}


def run(change=None, **overrides):
    captured = []
    def load(plan):
        value = projection(copy.deepcopy(plan))
        if change:
            value = change(plan, value)
        raw = value if type(value) is bytes else json.dumps(value).encode()
        captured.append(raw)
        return raw
    options = dict(load_fixture=load, synthetic=True, symbols=['sh.600000', 'sz.000001'],
                   start_date='2020-01-03', end_date='2020-01-05')
    options.update(overrides)
    result = candidate.inspect_candidate(**options)
    assert result['publishable_rows'] == [] and result['effective_day_increment'] == 0
    assert result['real_shadow_start'] == 'BLOCKED' and result['live_enabled'] is False
    assert result['provider_connected'] is False and result['license_authorized'] is False
    return result, captured


def test_default_or_non_synthetic_never_calls_loader():
    for value in (False, None, 1, 'true'):
        result = candidate.inspect_candidate(synthetic=value, load_fixture=lambda _: pytest.fail('called'))
        assert result['errors'] == ['CANDIDATE_DISABLED'] and result['request_plan'] == []


def test_actual_capture_clock_hash_and_history_never_become_availability():
    before = datetime.now(timezone.utc)
    result, raw = run()
    after = datetime.now(timezone.utc)
    assert result['fixture_checks_passed']
    assert len(result['request_plan']) == 3
    assert [r['symbol'] for r in result['diagnostic_rows']] == ['SH.600000', 'SZ.000001']
    for receipt, data in zip(result['capture_receipts'], raw):
        assert before <= datetime.fromisoformat(receipt['local_received_at']) <= after
        assert receipt['sha256'] == hashlib.sha256(data).hexdigest()
        assert receipt['bytes'] == len(data)
        assert receipt['receipt_authority'] == 'LOCAL_SYNTHETIC_CAPTURE_NOT_PROVIDER_RECEIPT'
    assert [p['sequence'] for p in result['request_plan']] == [1, 2, 3]
    for plan in result['request_plan'][1:]:
        assert plan['kwargs']['adjustflag'] == '3' and plan['kwargs']['frequency'] == 'd'
    for row in result['diagnostic_rows']:
        assert row['available_at'] is None and row['volume_unit'] is None and row['amount_unit'] is None
        assert row['date'] == '2020-01-03' and row['tradability'] == 'UNVERIFIED_NOT_EXECUTABLE'
    assert result['calendar_authenticity_verified'] is False
    assert result['status_semantics_verified'] is False


@pytest.mark.parametrize('field', ['received_at', 'ingested_at', 'available_at'])
def test_response_cannot_supply_or_backdate_capture_time(field):
    def change(plan, value):
        value[field] = '2020-01-03T07:00:00+00:00'
        return value
    before = datetime.now(timezone.utc)
    result, _ = run(change)
    assert result['errors'] == ['FIXTURE_FIELDS_INVALID'] and result['diagnostic_rows'] == []
    assert datetime.fromisoformat(result['capture_receipts'][0]['local_received_at']) >= before


@pytest.mark.parametrize('fault', [
    'calendar_gap', 'calendar_duplicate', 'calendar_reordered', 'calendar_unknown_flag',
    'bar_gap', 'bar_duplicate', 'wrong_code', 'adjusted', 'columns_swapped', 'columns_duplicate',
    'bar_extra_time', 'request_day', 'request_sequence', 'completion_unknown',
    'terminal_error', 'boolean_error', 'source_real', 'nan_number', 'infinite_number',
    'boolean_number', 'overlarge_number', 'long_number', 'bad_ohlc', 'zero_conflict',
])
def test_partial_or_misbound_responses_never_leave_partial_diagnostics(fault):
    def change(plan, value):
        calendar = plan['method'] == 'query_trade_dates'
        if calendar:
            if fault == 'calendar_gap': value['rows'].pop()
            if fault == 'calendar_duplicate': value['rows'][1] = value['rows'][0]
            if fault == 'calendar_reordered': value['rows'].reverse()
            if fault == 'calendar_unknown_flag': value['rows'][0][1] = 'unknown'
        elif plan['sequence'] == 3:
            if fault == 'bar_gap': value['rows'] = []
            if fault == 'bar_duplicate': value['rows'] *= 2
            if fault == 'wrong_code': value['rows'][0][1] = 'sh.600000'
            if fault == 'adjusted': value['rows'][0][8] = '2'
            if fault == 'columns_swapped': value['fields'][2:4] = ['high', 'open']
            if fault == 'columns_duplicate': value['fields'][3] = 'open'
            if fault == 'bar_extra_time': value['fields'].append('available_at'); value['rows'][0].append('invented')
            if fault == 'request_day': value['request']['kwargs']['end_date'] = '2020-01-06'
            if fault == 'request_sequence': value['request']['sequence'] = 2
            if fault == 'completion_unknown': value['completion'] = 'NEXT_FALSE_WITH_ZERO_ERROR'
            if fault == 'terminal_error': value['terminal_error_code'] = 'network-error'
            if fault == 'boolean_error': value['terminal_error_code'] = False
            if fault == 'source_real': value['source_kind'] = 'PROVIDER_RESPONSE'
            if fault == 'nan_number': value['rows'][0][2] = 'NaN'
            if fault == 'infinite_number': value['rows'][0][2] = 'Infinity'
            if fault == 'boolean_number': value['rows'][0][2] = True
            if fault == 'overlarge_number': value['rows'][0][2] = '1e999999'
            if fault == 'long_number': value['rows'][0][2] = '1' * 41
            if fault == 'bad_ohlc': value['rows'][0][3] = '8'
            if fault == 'zero_conflict': value['rows'][0][7] = '0'
        return value
    result, _ = run(change)
    assert not result['fixture_checks_passed'] and result['diagnostic_rows'] == []
    assert len(result['request_plan']) <= 3


def test_zero_volume_and_unknown_status_are_never_guessed_or_executable():
    def change(plan, value):
        if plan['method'] != 'query_trade_dates':
            value['rows'][0][6:8] = ['0', '0']
            value['rows'][0][9:11] = ['unknown', 'unknown']
        return value
    result, _ = run(change)
    assert result['fixture_checks_passed']  # Shape only, status evidence remains absent.
    for row in result['diagnostic_rows']:
        assert row['raw_fields']['tradestatus'] == 'unknown'
        assert row['tradability'] == 'UNVERIFIED_NOT_EXECUTABLE'
    assert 'HISTORICAL_STATUS_AND_UNIVERSE_UNVERIFIED' in result['blocking_gates']


@pytest.mark.parametrize('raw,code', [
    (b'{"a":1,"a":2}', 'DUPLICATE_JSON_KEY'),
    (b'{"a":NaN}', 'NONFINITE_JSON'), (b'{}'[:-1], 'FIXTURE_INVALID'),
    (b'x' * (candidate.MAX_BYTES+1), 'FIXTURE_BYTES_BUDGET'),
])
def test_malformed_or_oversized_bytes_fail_closed(raw, code):
    result, _ = run(lambda plan, value: raw)
    assert result['errors'] == [code] and result['diagnostic_rows'] == []


def test_total_budget_stops_before_accepting_second_receipt(monkeypatch):
    _, raw = run()
    monkeypatch.setattr(candidate, 'MAX_TOTAL_BYTES', len(raw[0]) + len(raw[1]) - 1)
    result, _ = run()
    assert result['errors'] == ['TOTAL_BYTES_BUDGET'] and len(result['capture_receipts']) == 1


def test_callback_failure_sanitized_and_lock_released():
    def broken(plan):
        plan['method'] = 'not-a-query'
        raise RuntimeError('PRIVATE_PATH_OR_TOKEN')
    result, _ = run(load_fixture=broken)
    assert result['errors'] == ['FIXTURE_LOADER_FAILED']
    assert result['request_plan'][0]['method'] == 'query_trade_dates'
    assert 'PRIVATE_PATH_OR_TOKEN' not in str(result)
    assert run()[0]['fixture_checks_passed']


@pytest.mark.parametrize('sequence', [True, 1.0])
def test_request_sequence_rejects_python_equal_non_integer(sequence):
    def change(plan, value):
        if plan['sequence'] == 1:
            value['request']['sequence'] = sequence
        return value
    result, _ = run(change)
    assert result['errors'] == ['REQUEST_BINDING_MISMATCH']


def test_local_concurrent_inspection_does_not_call_second_loader():
    entered, release = threading.Event(), threading.Event()
    outcomes = []
    def first_loader(plan):
        if plan['sequence'] == 1:
            entered.set()
            assert release.wait(3)
        return json.dumps(projection(plan)).encode()
    thread = threading.Thread(target=lambda: outcomes.append(run(load_fixture=first_loader)[0]))
    thread.start()
    try:
        assert entered.wait(3)
        result, _ = run(load_fixture=lambda _: pytest.fail('concurrent loader invoked'))
        assert result['errors'] == ['SYNTHETIC_INSPECTION_BUSY']
    finally:
        release.set(); thread.join(3)
    assert not thread.is_alive() and len(outcomes) == 1 and outcomes[0]['fixture_checks_passed']


@pytest.mark.parametrize('options', [
    {'end_date': '2020-01-10'}, {'start_date': '20200103'},
    {'symbols': ['sh.600000', 'sh.600000']}, {'symbols': ['600000.SH']},
    {'symbols': ['sh.600１２３']},
    {'symbols': ['sh.600000', 'sz.000001', 'sz.000002']},
])
def test_plan_limits_reject_before_callback(options):
    result, _ = run(load_fixture=lambda _: pytest.fail('invalid plan invoked'), **options)
    assert result['errors'] and result['request_plan'] == []
