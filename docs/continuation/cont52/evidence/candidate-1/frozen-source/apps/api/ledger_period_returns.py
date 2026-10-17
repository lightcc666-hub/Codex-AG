"""Bounded, side-effect-free LOCAL_SIM return arithmetic.

This layer consumes component observations, not authoritative account evidence.
It does NOT verify ledger events, price provenance or authorization. Its results
must not be exposed as verified reports until independent ledger derivation is
connected. Old monthly/research evaluators deliberately remain unchanged.
"""
from datetime import date, datetime
from fractions import Fraction
from zoneinfo import ZoneInfo

VERSION = 'local-account-period-arithmetic-v1'
TZ = ZoneInfo('Asia/Shanghai')


def invalid(reason):
    raise ValueError(reason)


def integer(value):
    if type(value) is not int or abs(value) > 10**20:
        invalid('BOUNDED_INTEGER_REQUIRED')
    return value


def identity(value):
    if not isinstance(value, str) or not value or len(value) > 128:
        invalid('IDENTITY_REQUIRED')
    return value


def sha(value):
    if not isinstance(value, str) or len(value) != 64 or any(c not in '0123456789abcdef' for c in value):
        invalid('HASH_REQUIRED')
    return value


def render(value):
    # Exact integer HALF_UP avoids Decimal context overflow for bounded but
    # large cumulative unit values, and never compounds a rounded display.
    bounded(value)
    magnitude, remainder = divmod(abs(value.numerator) * 10**12, value.denominator)
    magnitude += 2 * remainder >= value.denominator
    whole, fraction = divmod(magnitude, 10**12)
    sign = '-' if value < 0 and magnitude else ''
    return f'{sign}{whole}.{fraction:012d}'


def bounded(value):
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > 4096:
        invalid('RATIONAL_RESOURCE_LIMIT')
    return value


def components(point):
    """Compute V=C+delivered shares+undelivered rights+A-L in cents."""
    cash = integer(point['cash_cents'])
    receivables = integer(point['cash_receivables_cents'])
    liabilities = integer(point['liabilities_cents'])
    if min(cash, receivables, liabilities) < 0:
        invalid('NEGATIVE_ASSET_COMPONENT')
    nav = cash + receivables - liabilities
    missing = False
    canonical = []
    prices = {}
    for name in ('positions', 'share_rights'):
        rows = point[name]
        if not isinstance(rows, list) or len(rows) > 10000:
            invalid('POSITION_RESOURCE_LIMIT')
        seen = set()
        normalized = []
        for row in rows:
            symbol = identity(row['symbol'])
            qty = integer(row['quantity'])
            price = row['price_cents']
            if symbol in seen or qty <= 0:
                invalid('POSITION_IDENTITY_OR_QUANTITY')
            seen.add(symbol)
            if price is not None and integer(price) <= 0:
                invalid('NONPOSITIVE_PRICE')
            if symbol in prices and prices[symbol] != price:
                invalid('INCONSISTENT_SECURITY_MARK')
            prices[symbol] = price
            missing |= price is None
            if price is not None:
                nav += qty * price
            normalized.append((symbol, qty, price))
        canonical.append(tuple(sorted(normalized)))
    return (None if missing else nav), (receivables, liabilities, *canonical)


def evaluate_checkpoint_series(protocol, points):
    """Calculate untrusted synthetic cash-flow arithmetic, never risk approval.

    Every point binds account/protocol and an ordered event head. FLOW_PRE/POST
    pairs support CASH and positive in-kind position transfers; their original
    event identity and quantity must separately be proved by the ledger reducer.
    Event sequence may have gaps (other accounts) and identical heads on idle
    sessions. Authenticity and exact event-prefix coverage are NOT proven here.
    """
    account = identity(protocol['account_id'])
    protocol_hash = sha(protocol['protocol_sha256'])
    sessions = protocol['session_dates']
    if not isinstance(sessions, list) or not 2 <= len(sessions) <= 4096:
        invalid('CALENDAR_RESOURCE_LIMIT')
    if sessions != sorted(set(sessions)) or any(date.fromisoformat(s).isoformat() != s for s in sessions):
        invalid('CALENDAR_ORDER')
    if protocol['baseline_session'] not in sessions:
        invalid('BASELINE_SESSION')
    if protocol['timezone'] != 'Asia/Shanghai' or protocol['drawdown_sampling'] != 'SESSION_END':
        invalid('UNSUPPORTED_PROTOCOL')
    approx = protocol['approximation_policy']
    if approx not in {'NONE', 'APPROXIMATE_PREVIOUS_CLOSE'} or protocol['flow_completeness'] not in {'COMPLETE', 'UNKNOWN'}:
        invalid('UNSUPPORTED_QUALITY_POLICY')
    if not isinstance(points, list) or not 2 <= len(points) <= 20000:
        invalid('CHECKPOINT_RESOURCE_LIMIT')
    if sum(len(p.get('positions', [])) + len(p.get('share_rights', [])) for p in points) > 100000:
        invalid('TOTAL_POSITION_RESOURCE_LIMIT')
    seen = set(); flows = set(); ended = []; reasons = set(); values = []
    last = None; pending = None; last_end = protocol['baseline_session']
    for n, point in enumerate(points):
        if 'nav_cents' in point or 'return' in point:
            invalid('UPLOADED_FINAL_METRIC_NOT_ACCEPTED')
        pid = identity(point['id'])
        if pid in seen or point['account_id'] != account or point['protocol_sha256'] != protocol_hash:
            invalid('CHECKPOINT_IDENTITY')
        seen.add(pid)
        kind = point['kind']; day = point['session']
        if kind not in {'INITIAL', 'FLOW_PRE', 'FLOW_POST', 'SESSION_END'} or (n == 0) != (kind == 'INITIAL'):
            invalid('CHECKPOINT_KIND')
        if day not in sessions or (n == 0 and day != protocol['baseline_session']):
            invalid('CHECKPOINT_SESSION')
        time = datetime.fromisoformat(point['business_time'].replace('Z', '+00:00'))
        if time.tzinfo is None or time.astimezone(TZ).date().isoformat() != day:
            invalid('BUSINESS_TIME')
        seq = integer(point['event_sequence']); head = sha(point['event_head']); sha(point['mark_set_hash'])
        if seq < 1:
            invalid('EVENT_SEQUENCE')
        if last and (time < last[0] or seq < last[1] or (seq == last[1]) != (head == last[2])):
            invalid('CHECKPOINT_ORDER')
        last = (time, seq, head)
        if n and day <= last_end:
            invalid('CLOSED_SESSION')
        status = point['valuation_status']
        if status not in {'CURRENT', 'STALE', 'MISSING'}:
            invalid('VALUATION_STATUS')
        nav, noncash = components(point)
        if nav is None or status == 'MISSING': reasons.add('VALUATION_MISSING')
        if nav is not None and nav <= 0: reasons.add('NONPOSITIVE_NAV')
        if status == 'STALE': reasons.add('STALE_VALUATION')
        flow = integer(point['external_flow_cents'])
        fid = point['flow_event_id']
        if pending is not None and kind != 'FLOW_POST': invalid('FLOW_PAIR_NOT_ADJACENT')
        if kind == 'FLOW_PRE':
            identity(fid)
            if fid in flows or flow != 0 or point.get('flow_kind') not in {'CASH','IN_KIND'}: invalid('FLOW_PRE_IDENTITY')
            pending = (point, time, noncash, nav)
        elif kind == 'FLOW_POST':
            if pending is None: invalid('ORPHAN_FLOW_POST')
            pre, pretime, assets, prenav = pending
            if (fid != pre['flow_event_id'] or not flow or point.get('flow_kind') != pre.get('flow_kind')
                    or time != pretime or point['mark_set_hash'] != pre['mark_set_hash']
                    or seq <= pre['event_sequence']
                    or status != pre['valuation_status']): invalid('FLOW_PAIR_CONSERVATION')
            if point['flow_kind'] == 'CASH':
                if noncash != assets or point['cash_cents'] != pre['cash_cents'] + flow:
                    invalid('FLOW_PAIR_CONSERVATION')
            else:
                if point['cash_cents'] != pre['cash_cents'] or noncash[:2] != assets[:2] or noncash[3] != assets[3]:
                    invalid('FLOW_PAIR_CONSERVATION')
                before = {s:(q,p) for s,q,p in assets[2]}
                after = {s:(q,p) for s,q,p in noncash[2]}
                changed = []
                for symbol in set(before) | set(after):
                    oldq,oldp = before.get(symbol,(0,None));newq,newp = after.get(symbol,(0,None))
                    if oldq and newp != oldp or newq < oldq:
                        invalid('IN_KIND_TRANSFER_COMPONENTS')
                    if newq != oldq: changed.append((newq-oldq,newp))
                if len(changed) != 1 or changed[0][1] is None or changed[0][0]*changed[0][1] != flow:
                    invalid('IN_KIND_TRANSFER_COMPONENTS')
            if nav is not None and prenav is not None and nav != prenav + flow: invalid('FLOW_NAV_CONSERVATION')
            flows.add(fid); pending = None
        elif fid is not None or flow or point.get('flow_kind') is not None:
            invalid('NONFLOW_HAS_FLOW')
        if kind == 'SESSION_END':
            ended.append(day); last_end = day
        values.append(nav)
    if pending is not None or points[-1]['kind'] != 'SESSION_END': invalid('UNFINISHED_SERIES')
    start = sessions.index(protocol['baseline_session']) + 1
    expected = sessions[start:sessions.index(ended[-1]) + 1]
    if ended != expected: reasons.add('DECLARED_SESSION_MISSING')
    if any(p['session'] not in ended for p in points[1:]): reasons.add('SESSION_END_MISSING')
    if protocol['flow_completeness'] != 'COMPLETE': reasons.add('FLOW_COMPLETENESS_UNKNOWN')
    unavailable = bool(reasons - {'STALE_VALUATION', 'FLOW_COMPLETENESS_UNKNOWN'}) or (bool(reasons) and approx == 'NONE')
    quality = 'UNAVAILABLE' if unavailable else 'APPROXIMATE' if reasons else 'EXACT'
    unit = peak = Fraction(1); maximum = Fraction(0); daily = {}; rows = []
    for n, point in enumerate(points):
        day = point['session']
        if n and not unavailable and point['kind'] != 'FLOW_POST':
            factor = Fraction(values[n], values[n-1]); unit = bounded(unit * factor)
            daily[day] = bounded(daily.get(day, Fraction(1)) * factor)
        if point['kind'] == 'SESSION_END':
            peak = max(peak, unit); dd = 1 - unit/peak; maximum = max(maximum, dd)
            factor = daily.get(day, Fraction(1))
            rows.append({'session': day, 'factor_numerator': None if unavailable else str(factor.numerator),
                         'factor_denominator': None if unavailable else str(factor.denominator),
                         'return': None if unavailable else render(factor-1),
                         'unit_nav': None if unavailable else render(unit), 'drawdown': None if unavailable else render(dd)})
    periods = {}
    for frequency in ('weekly', 'monthly'):
        groups = {}
        for row in rows:
            day = date.fromisoformat(row['session']); iso = day.isocalendar()
            key = f'{iso.year}-W{iso.week:02d}' if frequency == 'weekly' else day.strftime('%Y-%m')
            group = groups.setdefault(key, {'period': key, 'factor': Fraction(1), 'sessions': []})
            group['sessions'].append(row['session'])
            if not unavailable: group['factor'] = bounded(group['factor'] * daily[row['session']])
        periods[frequency] = [{'period': g['period'], 'sessions': g['sessions'],
                              'return': None if unavailable else render(g['factor']-1),
                              'coverage': 'OBSERVED_DECLARED_SESSIONS_NOT_FULL_PERIOD_CERTIFICATION'} for g in groups.values()]
    return {'evaluator_version': VERSION, 'authority': 'UNTRUSTED_CALCULATION_INPUT',
            'accounting_verified': False, 'calculation_status': quality,
            'strict_drawdown_input_eligible': False, 'market_qualification': 'UNKNOWN',
            'promotion_approved': False, 'current_authority_restored': False,
            'total_return': None if unavailable else render(unit-1),
            'maximum_drawdown': None if unavailable else render(maximum),
            'daily': rows, 'periods': periods, 'unknown_reasons': sorted(reasons),
            'observed_flow_count': len(flows), 'drawdown_sampling': 'SESSION_END'}
