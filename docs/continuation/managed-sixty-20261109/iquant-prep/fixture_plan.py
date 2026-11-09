"""Project synthetic request-plan diagnostics; never a Guosen SDK adapter.

Only parameter semantics documented in the 2019 V1.0 public manual are used.
No transport, callbacks, vendor objects, credentials, account reads or storage.
An earlier cached software-list excerpt does not establish current compatibility.
"""
from datetime import date
import re

SCHEMA = 'PROJECT_GUOSEN_2019_V1_FIXTURE_PLAN_ONLY'
FIELDS = ('open', 'high', 'low', 'close', 'volume', 'amount')
KEYS = frozenset(('fields', 'stock_code', 'start_time', 'end_time',
                  'skip_paused', 'period', 'dividend_type', 'count'))
BLOCKERS = ('CURRENT_CLIENT_API_COMPATIBILITY_UNVERIFIED',
            'MARKET_VOLUME_AMOUNT_UNITS_UNVERIFIED',
            'PROVIDER_FIRST_AVAILABILITY_UNVERIFIED',
            'EXCHANGE_WIDE_CALENDAR_COMPLETENESS_UNVERIFIED',
            'HISTORICAL_UNIVERSE_AND_SECURITY_STATUS_UNVERIFIED',
            'CORPORATE_ACTION_ANNOUNCEMENT_PAYMENT_TIMING_UNVERIFIED',
            'DATA_LICENSE_AND_USE_UNVERIFIED')  # Market-data scope only.
ACCOUNT_BLOCKERS = ('AUTHORITATIVE_SIMULATION_NAMESPACE_UNVERIFIED',
                    'ACCOUNT_READ_PERMISSION_UNVERIFIED')
SIMULATION_ORDER_BLOCKERS = ('AUTHORITATIVE_SIMULATION_NAMESPACE_UNVERIFIED',
                            'SIMULATION_ORDER_PERMISSION_UNVERIFIED',
                            'SIMULATION_ORDER_ADAPTER_NOT_IMPLEMENTED')


class Refused(ValueError):
    pass


def require(ok, code):
    if not ok:
        raise Refused(code)


def day(value):
    require(type(value) is str and re.fullmatch(r'[0-9]{8}', value) is not None,
            'EXPLICIT_YYYYMMDD_REQUIRED')
    try:
        return date(int(value[:4]), int(value[4:6]), int(value[6:]))
    except ValueError:
        raise Refused('INVALID_CALENDAR_DATE') from None


def inspect_fixture_plan(call, *, enabled=False, synthetic=False):
    """Validate OUR bounded descriptor without calling or importing any SDK.

    Twenty symbols/thirty-two calendar days are our test budget, not vendor
    quotas. Unknown units/availability remain unknown even for a valid plan.
    """
    require(enabled is True and synthetic is True, 'DEFAULT_DISABLED_SYNTHETIC_ONLY')
    require(type(call) is dict and len(call) == 8
            and all(type(k) is str for k in call)
            and set(call) == KEYS, 'EXACT_DOCUMENTED_CALL_FIELDS_REQUIRED')
    require(type(call['fields']) is list and len(call['fields']) == len(FIELDS)
            and all(type(v) is str for v in call['fields'])
            and set(call['fields']) == set(FIELDS), 'FIXTURE_FIELD_SCOPE')
    symbols = call['stock_code']
    require(type(symbols) is list and 0 < len(symbols) <= 20
            and all(type(s) is str and re.fullmatch(r'(?:60[0135][0-9]{3}\.SH|00[0123][0-9]{3}\.SZ)', s)
                    for s in symbols) and len(set(symbols)) == len(symbols), 'FIXTURE_CODE_SHAPE_REQUIRED')
    start, end = day(call['start_time']), day(call['end_time'])
    require(0 <= (end - start).days <= 31, 'FIXTURE_RANGE_BUDGET')
    require(type(call['period']) is str and type(call['dividend_type']) is str
            and call['period'] == '1d' and call['dividend_type'] == 'none'
            and call['skip_paused'] is False and type(call['count']) is int
            and call['count'] == -1, 'EXPLICIT_RAW_NO_FILL_RANGE_REQUIRED')
    # Prefixes are only fixture syntax, never verified security/board identity.
    kwargs = {**call, 'fields': list(call['fields']), 'stock_code': list(symbols)}
    return {'schema': SCHEMA, 'synthetic': True, 'diagnostic_only': True,
            'manual_version': '2019_V1.0_NOT_CURRENT_CLIENT_ACCEPTANCE',
            'request_plan': {'method': 'ContextInfo.get_market_data', 'kwargs': kwargs},
            'unknowns': {'volume_unit': None, 'amount_unit': None,
                         'provider_available_at': None, 'provider_received_at': None,
                         'timestamp_timezone': None, 'exchange_calendar_complete': None,
                         'corporate_action_available_at': None,
                         'historical_universe': None, 'security_status': None},
            'blocking_gates': list(BLOCKERS),
            'market_requires_broker_simulation_identity': False,
            'account_unknowns': {'simulation_namespace': None},
            'account_query_blocking_gates': list(ACCOUNT_BLOCKERS),
            'simulation_order_blocking_gates': list(SIMULATION_ORDER_BLOCKERS),
            'local_paper_requires_broker_execution_account': False, 'provider_connected': False,
            'provider_authorized': False, 'publishable_rows': [],
            'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0, 'live_enabled': False}
