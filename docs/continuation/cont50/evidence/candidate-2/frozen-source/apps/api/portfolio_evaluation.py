"""Independent exact-cent ledger replay and cash-flow-neutral research evaluation.

This module ignores engine-supplied performance metrics. Market data/rule authority
and strategy qualification are outside this deterministic software calculation.
"""
from collections import defaultdict
from datetime import date
from decimal import Decimal, localcontext
from fastapi import HTTPException

VERSION = 'ledger-twr-v1'


def invalid(message):
    raise HTTPException(422, {'code': 'EVALUATION_LEDGER_INVALID', 'message': message})


def integer(value):
    if type(value) is not int or abs(value) > 10**20:
        invalid('账本金额与数量必须为有界整数')
    return value


def amount(value):
    return format(Decimal(value) / 100, '.2f')


def evaluate_portfolio(report, *, flow_version=None):
    """Consume internally generated events/checkpoints, never uploaded final returns."""
    checkpoints = report.get('valuation_checkpoints')
    if not checkpoints or report.get('action_coverage') == 'LEGACY_UNVERIFIED_ACTION_COVERAGE':
        return {'evaluator_version': VERSION, 'status': 'UNAVAILABLE',
                'cashflow_method': 'LEGACY_UNVERIFIED_ACTION_COVERAGE',
                'strict_drawdown_eligible': False, 'total_return': None,
                'max_drawdown': None, 'unit_nav_points': [], 'periods': {'weekly': [], 'monthly': []},
                'baselines': {'cash': {'status': 'UNAVAILABLE'},
                              'market_total_return': {'status': 'MISSING', 'total_return': None}},
                'warnings': ['旧报告没有版本化公司行为覆盖与资金流估值点，不能补认严格评价']}
    if not isinstance(checkpoints, list) or len(checkpoints) > 2200:
        invalid('估值点缺失或超过上限')
    if flow_version is None:
        invalid('新版评价缺少固定资金流契约')
    if hasattr(flow_version, 'model_dump'):
        flow_version = flow_version.model_dump(mode='json')
    events = report.get('ledger', [])
    if not isinstance(events, list) or len(events) > 30000:
        invalid('账本事件超过上限')
    cash = receivable_cash = index = 0
    quantities, receivable_shares = defaultdict(int), defaultdict(int)
    event_ids, source_keys, flow_ids = set(), set(), set()
    observed_flows = []
    replayed = []
    last_day = None
    last_time = None
    last_count = 0
    active_day = None
    ended_days = set()
    allowed_types = {'INITIAL', 'SESSION_PRE_FLOW', 'FLOW_POST', 'SESSION_END'}
    for number, point in enumerate(checkpoints):
        kind = point.get('checkpoint_type')
        if kind not in allowed_types or (number == 0) != (kind == 'INITIAL'):
            invalid('初始估值点或会话类型无效')
        if kind == 'SESSION_PRE_FLOW':
            if active_day is not None or point['date'] in ended_days:
                invalid('会话流前估值重复或前一会话未结束')
            active_day = point['date']
        elif kind in {'FLOW_POST', 'SESSION_END'}:
            if active_day != point['date']:
                invalid('会话缺少流前估值或顺序错误')
            if kind == 'SESSION_END':
                ended_days.add(active_day)
                active_day = None
        day = date.fromisoformat(point['date'])
        from .portfolio_engine import aware, TZ
        timestamp = aware(point['as_of'])
        if timestamp.astimezone(TZ).date() != day or last_time and timestamp < last_time:
            invalid('估值点时间顺序不一致')
        if last_day and day < last_day:
            invalid('估值日期倒序')
        last_day, last_time = day, timestamp
        count = integer(point['ledger_event_count'])
        if not last_count <= count <= len(events):
            invalid('账本前缀顺序或范围错误')
        added_flows = []
        while index < count:
            event = events[index]
            identity = event.get('event_id')
            key = event.get('source_event_key')
            if not identity or identity in event_ids or key and key in source_keys:
                invalid('账本事件重复或缺少身份')
            event_ids.add(identity)
            if key:
                source_keys.add(key)
            cash_delta = integer(event['cash_delta_cents'])
            quantity_delta = integer(event.get('quantity_delta', 0))
            receivable_delta = integer(event.get('receivable_cash_delta_cents', 0))
            cash += cash_delta
            receivable_cash += receivable_delta
            symbol = event.get('symbol')
            if quantity_delta and not symbol:
                invalid('股份变化缺少证券')
            if symbol:
                quantities[symbol] += quantity_delta
            share_delta = event.get('receivable_share_delta', {})
            if not isinstance(share_delta, dict):
                invalid('应收股份变化无效')
            for security, delta in share_delta.items():
                receivable_shares[security] += integer(delta)
            external = integer(event.get('external_flow_cents', 0))
            if event['event_type'] == 'EXTERNAL_FLOW':
                fid = event.get('flow_id')
                if not fid or fid in flow_ids or external == 0 or external != cash_delta:
                    invalid('外部资金流身份或现金变化不一致')
                if quantity_delta or receivable_delta or any(share_delta.values()):
                    invalid('模拟外部资金流不可改写内部资产')
                flow_ids.add(fid)
                added_flows.append((fid, external))
                observed_flows.append({'flow_id': fid, 'date': point['date'], 'as_of':timestamp, 'amount_cents': external})
            elif external:
                invalid('内部事件不可伪装外部资金流')
            if cash < 0 or receivable_cash < 0 or any(q < 0 for q in quantities.values()) or any(q < 0 for q in receivable_shares.values()):
                invalid('账本重放出现负资产余额')
            index += 1
        if kind == 'FLOW_POST':
            if len(added_flows) != 1 or added_flows[0] != (point.get('flow_id'), integer(point.get('external_flow_cents'))):
                invalid('资金流后估值必须唯一对应一笔账本资金流')
            if number == 0 or checkpoints[number-1]['checkpoint_type'] not in {'SESSION_PRE_FLOW', 'FLOW_POST'} or checkpoints[number-1]['date'] != point['date']:
                invalid('资金流前估值缺失')
        elif added_flows or point.get('flow_id') or point.get('external_flow_cents', 0):
            invalid('非资金流估值点混入外部现金流')
        if integer(point['cash_cents']) != cash or integer(point['receivable_cash_cents']) != receivable_cash:
            invalid('现金或应收款与独立账本重放不符')
        positions = point.get('positions', [])
        marks, position_quantities = {}, {}
        for position in positions:
            security = position['symbol']
            if security in marks:
                invalid('估值证券重复')
            marks[security] = integer(position['mark_cents'])
            position_quantities[security] = integer(position['quantity'])
            if marks[security] <= 0 or position_quantities[security] < 0:
                invalid('原始估值价格或股份无效')
        if {s:q for s,q in quantities.items() if q} != {s:q for s,q in position_quantities.items() if q}:
            invalid('持仓数量与独立重放不符')
        claimed_shares = point.get('receivable_shares', {})
        if not isinstance(claimed_shares, dict) or any(integer(q) < 0 for q in claimed_shares.values()):
            invalid('应收股份无效')
        if {s:q for s,q in receivable_shares.items() if q} != {s:q for s,q in claimed_shares.items() if q}:
            invalid('应收股份与独立重放不符')
        if (set(quantities) | set(receivable_shares)) - set(marks):
            invalid('资产缺少明确估值价格')
        nav = cash + receivable_cash + sum(q*marks[s] for s,q in quantities.items()) + sum(q*marks[s] for s,q in receivable_shares.items())
        if nav != integer(point['nav_cents']):
            invalid('净值不等于现金、持仓市值与应收权益之和')
        if kind == 'FLOW_POST' and nav != integer(checkpoints[number-1]['nav_cents']) + point['external_flow_cents']:
            invalid('同一收盘时点资金流前后估值含未解释投资损益')
        if point.get('valuation_status') not in {'CURRENT', 'STALE'}:
            invalid('估值可靠性状态无效')
        last_count = count
        replayed.append(nav)
    if index != len(events) or checkpoints[-1]['checkpoint_type'] != 'SESSION_END':
        invalid('账本或最后会话未全部纳入评价')
    # Check fixed flow declarations, including amount and applicable simulation window.
    from .portfolio_engine import aware, dec, TZ
    start, end = date.fromisoformat(checkpoints[0]['date']), date.fromisoformat(checkpoints[-1]['date'])
    declared = {}
    for flow in flow_version.get('flows', []):
        flow_day = aware(flow['business_time']).astimezone(TZ).date()
        if start < flow_day <= end:
            if flow['flow_id'] in declared:
                invalid('固定资金流声明重复')
            declared[flow['flow_id']] = (aware(flow['business_time']), int(dec(flow['amount_cny'])*100))
            if flow.get('available_at') and aware(flow['available_at']) > aware(flow['business_time']):
                invalid('资金流在其估值时点尚不可用')
    actual = {f['flow_id']:(f['as_of'],f['amount_cents']) for f in observed_flows}
    if actual != declared:
        invalid('实际模拟资金流与固定契约不一致')
    if [f['flow_id'] for f in observed_flows] != sorted(declared,key=lambda fid:(declared[fid][0],fid)):
        invalid('资金流顺序与固定时点及稳定身份顺序不一致')
    incomplete = flow_version.get('completeness') != 'COMPLETE'
    stale = any(p['valuation_status'] != 'CURRENT' for p in checkpoints)
    approximate_policy = flow_version.get('valuation_policy') != 'EXACT_SESSION_CLOSE'
    approximate = incomplete or stale or approximate_policy
    unavailable = any(v <= 0 for v in replayed)
    status = 'UNAVAILABLE' if unavailable else 'APPROXIMATE' if approximate else 'EXACT'
    unit = peak = Decimal(1)
    max_drawdown = Decimal(0)
    daily = defaultdict(lambda: Decimal(1))
    points = []
    with localcontext() as context:
        context.prec = 40
        for n, point in enumerate(checkpoints):
            if n and point['checkpoint_type'] != 'FLOW_POST' and not unavailable:
                factor = Decimal(replayed[n]) / Decimal(replayed[n-1])
                unit *= factor
                daily[point['date']] *= factor
            if point['checkpoint_type'] == 'SESSION_END':
                peak = max(peak, unit)
                drawdown = 1-unit/peak
                max_drawdown = max(max_drawdown, drawdown)
                points.append({'date': point['date'], 'nav_cny': amount(replayed[n]),
                               'unit_nav': None if unavailable else str(unit),
                               'daily_return': None if unavailable else str(daily[point['date']]-1),
                               'drawdown': None if unavailable else str(drawdown),
                               'valuation_status': point['valuation_status']})
        returns = [Decimal(p['daily_return']) for p in points] if not unavailable else []
        volatility = None
        if len(returns) >= 2:
            mean = sum(returns)/len(returns)
            volatility = str((sum((v-mean)**2 for v in returns)/(len(returns)-1)).sqrt())
        periods = {}
        for frequency in ('weekly', 'monthly'):
            grouped = {}
            for point in points:
                day = date.fromisoformat(point['date']);iso = day.isocalendar()
                bucket = f'{iso.year}-W{iso.week:02d}' if frequency == 'weekly' else day.strftime('%Y-%m')
                item = grouped.setdefault(bucket, {'period': bucket, 'start_date':point['date'], 'end_date':point['date'], 'session_count':0, 'factor':Decimal(1)})
                item['end_date'] = point['date'];item['session_count'] += 1
                if not unavailable:item['factor'] *= 1+Decimal(point['daily_return'])
            periods[frequency] = [{**{k:v for k,v in row.items() if k!='factor'}, 'return':None if unavailable else str(row['factor']-1), 'coverage':'OBSERVED_SESSIONS_ONLY', 'status':status} for row in grouped.values()]
    cash_balance = replayed[0]
    cash_feasible = cash_balance > 0
    for flow in observed_flows:
        cash_balance += flow['amount_cents'];cash_feasible &= cash_balance > 0
    baseline_status = 'UNAVAILABLE' if not cash_feasible else 'APPROXIMATE' if incomplete else 'EXACT'
    cash_baseline = {'status': baseline_status, 'assumption': 'EXPLICIT_ZERO_INTEREST_CASH_ONLY',
                     'same_initial_capital_and_external_flows':True, 'initial_nav_cny':amount(replayed[0]),
                     'final_nav_cny':amount(cash_balance) if cash_feasible else None,
                     'total_return':'0' if cash_feasible else None, 'max_drawdown':'0' if cash_feasible else None,
                     'comparison_eligible':status == 'EXACT' and baseline_status == 'EXACT',
                     'reason':None if cash_feasible else 'CASH_BASELINE_CANNOT_FUND_DECLARED_WITHDRAWAL'}
    warnings = ['SYNTHETIC_ACCOUNTING_NOT_MARKET_CERTIFICATION', 'MARKET_TOTAL_RETURN_BENCHMARK_MISSING', 'NO_PROFITABILITY_OR_PROMOTION_DECISION']
    if incomplete:warnings.append('CASHFLOW_COMPLETENESS_UNKNOWN_OBSERVED_FLOWS_ONLY')
    if stale:warnings.append('STALE_VALUATION_APPROXIMATE_NOT_STRICT_DRAWDOWN')
    if approximate_policy:warnings.append('REGISTERED_APPROXIMATE_METHOD_NOT_STRICT_DRAWDOWN')
    if unavailable:warnings.append('NONPOSITIVE_VALUATION_RETURN_UNAVAILABLE_NO_UNIT_RESET')
    return {'evaluator_version':VERSION, 'status':status, 'cashflow_method':'SEGMENTED_TWR' if status=='EXACT' else 'OBSERVED_FLOW_STALE_MARK_APPROXIMATION' if status=='APPROXIMATE' else 'UNAVAILABLE',
            'strict_drawdown_eligible':status=='EXACT', 'research_conclusion':'INCONCLUSIVE',
            'total_return':None if unavailable else str(unit-1), 'max_drawdown':None if unavailable else str(max_drawdown),
            'initial_nav_cny':amount(replayed[0]), 'final_nav_cny':amount(replayed[-1]),
            'net_external_flow_cny':amount(sum(f['amount_cents'] for f in observed_flows)),
            'cashflow_adjusted_pnl_cny':amount(replayed[-1]-replayed[0]-sum(f['amount_cents'] for f in observed_flows)),
            'daily_sample_volatility':volatility, 'annualization_factor':None, 'annualized_return':None,
            'information_ratio':None, 'excess_return_ratio':None, 'excess_return_difference':None,
            'frequency':'DECLARED_DAILY_SESSION', 'unit_nav_points':points, 'periods':periods,
            'baselines':{'cash':cash_baseline, 'market_total_return':{'status':'MISSING','total_return':None,'reason':'NO_FIXED_AUTHORIZED_TOTAL_RETURN_BENCHMARK'},
                         'tradable_equal_weight':{'status':'MISSING','reason':'NO_INDEPENDENT_SAME_UNIVERSE_BASELINE_RUN'}},
            'ledger_replay':'EXACT_CENTS_INTEGER_SHARES_AND_RECEIVABLES', 'warnings':warnings}
