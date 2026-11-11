"""Offline BaoStock shape inspection, never an SDK/network adapter.

Method/argument/column names follow the inspected 0.9.4 distribution. JSON
envelopes and completion markers below are OUR fixtures, not vendor wire data.
Unverified source binding, permission and first availability prevent publication.
The retained CSV profile accepts declared originals for diagnosis only; it does
not alter their source kind or share the synthetic callback's trust boundary.
"""
import csv
import io
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
from threading import Lock

FIELDS = ('date', 'code', 'open', 'high', 'low', 'close', 'volume', 'amount',
          'adjustflag', 'tradestatus', 'isST')
MAX_BYTES = 65536
MAX_TOTAL_BYTES = 3 * MAX_BYTES
CSV_LIMITS = {'bytes': MAX_BYTES, 'rows': 14, 'symbols': 2, 'symbols_per_exchange': 1,
              'date_span_days': 7, 'cell_characters': 40}
MAIN_BOARD_CODE = r'(?:sh\.60[0135][0-9]{3}|sz\.00[0123][0-9]{3})'
_inspection_lock = Lock()  # One local synthetic inspection, not a provider lease.
BLOCKERS = ['DATA_USAGE_PERMISSION_UNVERIFIED', 'SDK_NOT_CONNECTED',
            'PROVIDER_COMPLETENESS_UNVERIFIED', 'UNITS_UNVERIFIED',
            'HISTORICAL_STATUS_AND_UNIVERSE_UNVERIFIED',
            'PRICE_LIMITS_AND_CORPORATE_ACTIONS_MISSING',
            'FIRST_AVAILABLE_AT_UNVERIFIED', 'REAL_RUNTIME_NOT_CONNECTED']


class CandidateError(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise CandidateError(code)


def _day(value):
    require(type(value) is str, 'DATE_INVALID')
    try:
        parsed = date.fromisoformat(value)
    except ValueError:
        raise CandidateError('DATE_INVALID') from None
    require(parsed.isoformat() == value, 'DATE_INVALID')
    return parsed


def _object(pairs):
    result = {}
    for key, value in pairs:
        require(key not in result, 'DUPLICATE_JSON_KEY')
        result[key] = value
    return result


def _invalid_constant(value):
    raise CandidateError('NONFINITE_JSON')


def _number(value):
    require(type(value) is str and len(value) <= 40, 'NUMBER_INVALID')
    try:
        parsed = Decimal(value)
        require(parsed.is_finite() and 0 <= parsed <= Decimal('1e18'), 'NUMBER_INVALID')
    except InvalidOperation:
        raise CandidateError('NUMBER_INVALID') from None
    return parsed


def inspect_csv(content):
    """Decode a selected 11-column export profile; never produce DailyBar rows.

    Cell strings preserve numerical spelling, not CSV quoting/BOM/newlines.
    Those remain in the retained original. Documented field meanings do not
    authenticate this file. No request parameters, timezone, previous close or
    historical availability are inferred here.
    """
    require(type(content) is bytes and 0 < len(content) <= MAX_BYTES, 'BAOSTOCK_CSV_BYTES')
    try:
        text = content.decode('utf-8-sig')
    except UnicodeDecodeError:
        raise CandidateError('BAOSTOCK_CSV_ENCODING') from None
    reader = csv.reader(io.StringIO(text, newline=''), strict=True)
    rows, seen, symbols, days = [], set(), set(), []
    try:
        headers = next(reader, None)
        require(headers is not None and len(headers) == len(FIELDS)
                and set(headers) == set(FIELDS), 'BAOSTOCK_CSV_HEADER')
        for cells in reader:
            require(len(rows) < CSV_LIMITS['rows'], 'BAOSTOCK_CSV_ROWS')
            require(len(cells) == len(headers) and all(0 < len(v) <= CSV_LIMITS['cell_characters'] for v in cells),
                    'BAOSTOCK_CSV_ROW_SHAPE')
            raw = dict(zip(headers, cells))
            code = raw['code']
            require(re.fullmatch(MAIN_BOARD_CODE, code) is not None, 'BAOSTOCK_CSV_SYMBOL')
            require(re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}', raw['date']) is not None,
                    'BAOSTOCK_CSV_DATE')
            try:
                day = _day(raw['date'])
            except CandidateError:
                raise CandidateError('BAOSTOCK_CSV_DATE') from None
            require((code, day) not in seen, 'BAOSTOCK_CSV_DUPLICATE')
            seen.add((code, day)); symbols.add(code); days.append(day)
            require(len(symbols) <= CSV_LIMITS['symbols'] and len({s[:2] for s in symbols}) == len(symbols),
                    'BAOSTOCK_CSV_SYMBOL_BUDGET')
            require((max(days)-min(days)).days < CSV_LIMITS['date_span_days'], 'BAOSTOCK_CSV_DATE_BUDGET')
            require(raw['adjustflag'] == '3', 'BAOSTOCK_CSV_ADJUSTMENT')
            require(raw['tradestatus'] in ('0', '1') and raw['isST'] in ('0', '1'),
                    'BAOSTOCK_CSV_STATUS')
            values = {}
            for key in ('open', 'high', 'low', 'close', 'volume', 'amount'):
                require(re.fullmatch(r'[+]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?',
                                     raw[key]) is not None, 'BAOSTOCK_CSV_NUMBER')
                try:
                    values[key] = _number(raw[key])
                except CandidateError:
                    raise CandidateError('BAOSTOCK_CSV_NUMBER') from None
            require(0 < values['low'] <= min(values['open'], values['close'])
                    <= max(values['open'], values['close']) <= values['high'], 'BAOSTOCK_CSV_OHLC')
            require((values['volume'] == 0) == (values['amount'] == 0), 'BAOSTOCK_CSV_ACTIVITY')
            if raw['tradestatus'] == '0':
                # Only intrarow consistency: calendar/previous-session evidence
                # is absent, so do not compare with an arbitrary preceding row.
                require(values['volume'] == values['amount'] == 0
                        and len({values[k] for k in ('open', 'high', 'low', 'close')}) == 1,
                        'BAOSTOCK_CSV_SUSPENSION')
            rows.append({'provider_symbol': code, 'symbol': code.upper(), 'date': raw['date'],
                         'raw_fields': raw})
        require(bool(rows), 'BAOSTOCK_CSV_EMPTY')
    except csv.Error:
        raise CandidateError('BAOSTOCK_CSV_SYNTAX') from None
    return {'schema': 'baostock-csv-structure-v1', 'columns': headers, 'rows': rows,
            'field_map': {'code': 'symbol', **{k: k for k in ('date', 'open', 'high', 'low', 'close', 'volume', 'amount')}},
            'request_parameters': None, 'request_parameters_verified': False,
            'units': None, 'historical_available_at': None, 'timezone': None,
            'status_semantics_verified': False, 'calendar_coverage_verified': False,
            'documented_field_contract': {
                'basis': 'https://www.baostock.com/mainContent?file=stockKData.md',
                'scope': 'DEFINITIONS_ONLY_NOT_FILE_OR_HISTORICAL_FACT_AUTHENTICATION',
                'volume_unit': 'shares', 'amount_unit': 'CNY', 'amount_table_decimal_places': 4,
                'tradestatus': {'1': 'TRADING', '0': 'SUSPENDED'},
                'isST': {'1': True, '0': False},
                'adjustflag': {'3': 'UNADJUSTED', '1': 'POST_ADJUSTED', '2': 'PRE_ADJUSTED'},
                'null_status_default': None, 'precision_policy': 'PRESERVE_NO_FOUR_DECIMAL_QUANTIZATION'},
            'status_semantics_scope': 'UNVERIFIED_ORIGINAL_AND_HISTORICAL_FACTS',
            'previous_close_verified': False,
            'precision': 'AS_WRITTEN_ONLY_NO_RECOVERY_OF_DISPLAY_ROUNDING',
            'mapping_scope': 'CODE_SHAPE_ONLY_NOT_HISTORICAL_SECURITY_IDENTITY'}


def inspect_candidate(*, load_fixture=None, synthetic=False, symbols=None,
                      start_date=None, end_date=None):
    """Capture small in-memory fixtures serially; no persistence or publish route.

    local_received_at is this process's actual fixture-capture time, NOT a
    provider receipt or historical availability. No caller clock is accepted.
    """
    plans, receipts, rows, errors = [], [], [], []
    acquired = False

    def receive(method, kwargs, fields, max_rows):
        plan = {'sequence': len(plans) + 1, 'method': method, 'kwargs': kwargs}
        plans.append(plan)
        try:
            # The trusted test callback receives a separate descriptor; no SDK
            # object is consumed or imported by this module.
            raw = load_fixture(json.loads(json.dumps(plan)))
        except Exception:
            raise CandidateError('FIXTURE_LOADER_FAILED') from None
        received = datetime.now(timezone.utc).isoformat()
        require(type(raw) is bytes and 0 < len(raw) <= MAX_BYTES, 'FIXTURE_BYTES_BUDGET')
        require(sum(r['bytes'] for r in receipts) + len(raw) <= MAX_TOTAL_BYTES, 'TOTAL_BYTES_BUDGET')
        receipts.append({'request': plan, 'sha256': hashlib.sha256(raw).hexdigest(),
                         'bytes': len(raw), 'local_received_at': received,
                         'receipt_authority': 'LOCAL_SYNTHETIC_CAPTURE_NOT_PROVIDER_RECEIPT'})
        value = json.loads(raw, object_pairs_hook=_object, parse_constant=_invalid_constant)
        require(type(value) is dict and set(value) == {
            'request', 'fields', 'rows', 'terminal_error_code', 'completion',
            'source_kind'}, 'FIXTURE_FIELDS_INVALID')
        require(value['source_kind'] == 'PROJECT_SYNTHETIC_SDK_PROJECTION', 'SYNTHETIC_ONLY')
        require(type(value['request']) is dict
                and type(value['request'].get('sequence')) is int
                and value['request'] == plan, 'REQUEST_BINDING_MISMATCH')
        require(type(value['terminal_error_code']) is str and value['terminal_error_code'] == '0', 'TERMINAL_ERROR')
        # SDK next()==False alone is not proof of complete data: its empty
        # pagination receive path can return False without updating error_code.
        require(value['completion'] == 'COMPLETE_SYNTHETIC', 'COMPLETENESS_UNKNOWN')
        require(value['fields'] == list(fields), 'COLUMN_ORDER_OR_FIELDS_INVALID')
        result = value['rows']
        require(type(result) is list and len(result) <= max_rows, 'ROW_BUDGET')
        require(all(type(row) is list and len(row) == len(fields)
                    and all(type(cell) is str and len(cell) <= 40 for cell in row)
                    for row in result), 'ROW_FIELDS_INVALID')
        return [dict(zip(fields, row)) for row in result]

    try:
        require(synthetic is True and callable(load_fixture), 'CANDIDATE_DISABLED')
        start, end = _day(start_date), _day(end_date)
        require(0 <= (end-start).days < 7, 'RANGE_BUDGET')
        require(type(symbols) is list and 0 < len(symbols) <= 2, 'SYMBOL_BUDGET')
        require(all(type(s) is str and re.fullmatch(MAIN_BOARD_CODE, s)
                    for s in symbols), 'SYMBOL_OUT_OF_SCOPE')
        require(len(set(symbols)) == len(symbols), 'DUPLICATE_SYMBOL')
        acquired = _inspection_lock.acquire(blocking=False)
        require(acquired, 'SYNTHETIC_INSPECTION_BUSY')
        period = {'start_date': start_date, 'end_date': end_date}
        calendar = receive('query_trade_dates', period,
                           ('calendar_date', 'is_trading_day'), 7)
        expected = [(start+timedelta(days=i)).isoformat() for i in range((end-start).days+1)]
        require([row['calendar_date'] for row in calendar] == expected, 'CALENDAR_COVERAGE_INVALID')
        require(all(row['is_trading_day'] in ('0', '1') for row in calendar), 'CALENDAR_FLAG_INVALID')
        sessions = [row['calendar_date'] for row in calendar if row['is_trading_day'] == '1']
        for symbol in symbols:
            bars = receive('query_history_k_data_plus', {'code': symbol, 'fields': ','.join(FIELDS),
                           **period, 'frequency': 'd', 'adjustflag': '3'}, FIELDS, 7)
            require([row['date'] for row in bars] == sessions, 'BAR_COVERAGE_INVALID_NO_FILL')
            for row in bars:
                require(row['code'] == symbol, 'BAR_SYMBOL_MISMATCH')
                require(row['adjustflag'] == '3', 'ADJUSTED_PRICE_REJECTED')
                # Do not infer vendor flag meaning or suspension from zero volume.
                # Unknown values remain diagnostic and never become DailyBar defaults.
                values = {key: _number(row[key]) for key in ('open', 'high', 'low', 'close', 'volume', 'amount')}
                require(0 < values['low'] <= min(values['open'], values['close'])
                        <= max(values['open'], values['close']) <= values['high'], 'OHLC_INVALID')
                require((values['volume'] == 0) == (values['amount'] == 0), 'ACTIVITY_CONFLICT')
                rows.append({'provider_symbol': symbol, 'symbol': symbol.upper(), 'date': row['date'],
                             'raw_fields': dict(row), 'available_at': None,
                             'volume_unit': None, 'amount_unit': None,
                             'tradability': 'UNVERIFIED_NOT_EXECUTABLE'})
    except CandidateError as exc:
        errors = [str(exc)]
    except (ValueError, TypeError, KeyError, OverflowError, RecursionError):
        errors = ['FIXTURE_INVALID']
    finally:
        if acquired:
            _inspection_lock.release()
    return {'schema_version': 'baostock-synthetic-capture-v1', 'fixture_checks_passed': not errors,
            'errors': errors, 'request_plan': plans, 'capture_receipts': receipts,
            'diagnostic_rows': rows if not errors else [], 'blocking_gates': BLOCKERS.copy(),
            'calendar_authenticity_verified': False, 'status_semantics_verified': False,
            'publishable_rows': [], 'provider_connected': False, 'license_authorized': False,
            'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0, 'live_enabled': False}
