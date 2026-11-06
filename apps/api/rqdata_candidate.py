"""Disabled RQData candidate: injected synthetic projections only, no SDK/network.

Fixture projection is OUR test contract, not an asserted provider wire format.
Units and availability remain unverified; no publishable DailyBar is produced.
"""
from datetime import date
from copy import deepcopy
import re
from fastapi import HTTPException
from .raw_normalization import decimal_value

FIELDS = ('open', 'high', 'low', 'close', 'volume', 'total_turnover', 'limit_up', 'limit_down')
FIELD_MAPPING = {'open':'open', 'high':'high', 'low':'low', 'close':'close',
                 'volume':'volume', 'total_turnover':'amount',
                 'limit_up':'limit_up_price', 'limit_down':'limit_down_price'}
BLOCKERS = ['LICENSE_UNVERIFIED', 'STOCK_UNITS_NOT_VERIFIED', 'AVAILABLE_AT_EVIDENCE_MISSING',
            'HISTORICAL_UNIVERSE_PUBLICATION_TIME_UNKNOWN', 'EXCHANGE_CALENDAR_EVIDENCE_MISSING',
            'LATEST_UPDATE_TIME_NOT_FIRST_AVAILABILITY',
            'SDK_RESPONSE_PROJECTION_NOT_VALIDATED', 'REAL_RUNTIME_NOT_CONNECTED']


class CandidateFault(Exception):
    pass


def day(value):
    if not isinstance(value, str) or date.fromisoformat(value).isoformat() != value:
        raise CandidateFault('DATE_INVALID')
    return value


def symbol(value):
    # Deliberate project scope: Shanghai/Shenzhen main-board common-stock IDs only.
    if not isinstance(value, str) or not re.fullmatch(r'(?:60[0135]\d{3}\.XSHG|00[0123]\d{3}\.XSHE)', value):
        raise CandidateFault('SYMBOL_OUT_OF_SCOPE')
    code, exchange = value.split('.')
    return ('SH.' if exchange == 'XSHG' else 'SZ.') + code


def inspect_candidate(*, load_fixture=None, synthetic=False, start_date=None, end_date=None):
    """Explicit test opt-in. Even passing diagnostics cannot enable real input.

    Inject a callable receiving a descriptor of documented operations and
    returning a project-defined in-memory projection; never a vendor client.
    """
    errors, plans, mapped, exclusions = [], [], [], []
    def require(ok, code):
        if not ok: raise CandidateFault(code)
    def receive(plan):
        try:
            return deepcopy(load_fixture(deepcopy(plan)))
        except Exception:
            raise CandidateFault('FIXTURE_LOADER_FAILED') from None
    try:
        require(synthetic is True and load_fixture is not None, 'CANDIDATE_DISABLED')
        start, end = day(start_date), day(end_date)
        require(start <= end and (date.fromisoformat(end)-date.fromisoformat(start)).days <= 31, 'RANGE_INVALID')
        plan = {'method':'get_trading_dates', 'kwargs':{'start_date':start,'end_date':end,'market':'cn'}}
        plans.append(plan); sessions = receive(plan)
        require(type(sessions) is list and 0 < len(sessions) <= 32, 'CALENDAR_MISSING')
        require(all(start <= day(d) <= end for d in sessions) and sessions == sorted(set(sessions)), 'CALENDAR_INVALID')
        for session in sessions:
            plan = {'method':'all_instruments', 'kwargs':{'type':'CS','date':session,'market':'cn'}}
            plans.append(plan); universe = receive(plan)
            require(type(universe) is list and 0 < len(universe) <= 100, 'UNIVERSE_INVALID')
            require(len(set(universe)) == len(universe), 'UNIVERSE_DUPLICATE')
            for identifier in universe: symbol(identifier)
            options = {'order_book_ids':universe,'start_date':session,'end_date':session,'market':'cn'}
            responses = {}
            for method in ('is_suspended','is_st_stock','get_price'):
                kwargs = dict(options)
                if method == 'get_price':
                    # Provider default is pre; pre/post also adjust volume by split
                    # factors. Always request none, never inherit that default.
                    kwargs.update(frequency='1d',adjust_type='none',skip_suspended=False,expect_df=True,fields=list(FIELDS))
                plan = {'method':method,'kwargs':kwargs}; plans.append(plan)
                responses[method] = receive(plan)
            flags = {}
            for method in ('is_suspended','is_st_stock'):
                value = responses[method]
                require(type(value) is dict and set(value) == set(universe), 'STATUS_COVERAGE_MISSING')
                require(all(type(v) is bool for v in value.values()), 'STATUS_NOT_BOOLEAN')
                flags[method] = value
            rows = responses['get_price']
            require(type(rows) is list and len(rows) == len(universe), 'BAR_COVERAGE_MISSING')
            seen = set()
            for row in rows:
                require(type(row) is dict and set(row) == {'order_book_id','date',*FIELDS}, 'BAR_FIELDS_INVALID')
                identifier = row['order_book_id']
                require(identifier in universe and identifier not in seen and day(row['date']) == session, 'BAR_IDENTITY_INVALID')
                seen.add(identifier)
                numbers = {field: decimal_value(row[field], field) for field in FIELDS}
                require(all(numbers[f] > 0 for f in ('open','high','low','close','limit_up','limit_down')),
                        'PRICE_INVALID')
                require(numbers['low'] <= min(numbers['open'],numbers['close'])
                        and max(numbers['open'],numbers['close']) <= numbers['high'], 'OHLC_INVALID')
                require(numbers['limit_down'] <= numbers['low'] <= numbers['high'] <= numbers['limit_up'], 'LIMIT_INVALID')
                require(numbers['volume'] >= 0 and numbers['volume'] == numbers['volume'].to_integral_value()
                        and numbers['total_turnover'] >= 0, 'VOLUME_AMOUNT_INVALID')
                require((numbers['volume'] == 0) == (numbers['total_turnover'] == 0), 'ZERO_ACTIVITY_CONFLICT')
                suspended, st = flags['is_suspended'][identifier], flags['is_st_stock'][identifier]
                if suspended:
                    # skip_suspended=False may carry forward prior prices/activity;
                    # never convert a vendor-filled row into a simulated fill.
                    exclusions.append({'symbol':symbol(identifier),'date':session,'reason':'SUSPENDED_VENDOR_FILL_NOT_EXECUTABLE'})
                mapped.append({'symbol':symbol(identifier),'date':session,'suspended':suspended,'is_st':st,
                    'fields':{FIELD_MAPPING[f]:str(numbers[f]) for f in FIELDS},
                    # is_data_ready.update_time is latest successful update,
                    # not historical first availability; never substitute it.
                    'units':'UNVERIFIED_RAW_VALUES', 'available_at':None})
    except HTTPException:
        errors.append('NUMBER_INVALID')
    except CandidateFault as exc:
        errors.append(str(exc))
    except (ValueError, TypeError, KeyError, OverflowError):
        errors.append('FIXTURE_INVALID')
    except Exception:
        errors.append('FIXTURE_LOADER_FAILED')
    return {'schema_version':'rqdata-candidate-check-v1','candidate_checks_passed':not errors,
            'errors':errors,'request_plan':plans,'synthetic_projection':mapped if not errors else [],
            'excluded_rows':exclusions if not errors else [],'blocking_gates':BLOCKERS.copy(),
            'source_kind':'INJECTED_SYNTHETIC_PROJECTION_ONLY','provider_connected':False,
            'publishable_rows':[],'real_data_authorization':'UNVERIFIED',
            'real_shadow_start':'BLOCKED','effective_day_increment':0,'live_permission':False}
