"""Exact-cent accounting bridge from independently replayed research ledger.

Price contribution is calculated from quantities and prices, never as a residual.
This is neither factor attribution nor a counterfactual or realized-cost analysis.
"""
from decimal import Decimal, InvalidOperation
from datetime import date
from fastapi import HTTPException
from .core import digest
from .portfolio_evaluation import evaluate_portfolio, integer, amount

VERSION = 'ledger-accounting-bridge-v1'
COMPONENTS = ('security_price_pnl', 'corporate_action_income', 'corporate_share_value',
              'transaction_fees', 'dividend_withholding')
SUPPORTED = {'INITIAL_CASH', 'INITIAL_POSITION', 'SIMULATED_FILL', 'EXTERNAL_FLOW',
             'ACTION_RECORD', 'ACTION_EX_CASH', 'ACTION_PAY', 'ACTION_EX_SHARES',
             'ACTION_SPLIT', 'ACTION_SHARE_CREDIT'}


def invalid(message):
    raise HTTPException(422, {'code': 'ATTRIBUTION_LEDGER_INVALID', 'message': message})


def cents(value):
    if not isinstance(value, str):
        invalid('金额证据必须为十进制字符串')
    try:
        n = Decimal(value) * 100
        if not n.is_finite() or n != n.to_integral_value() or abs(n) > 10**20:
            invalid('金额证据必须精确到分且有界')
        return int(n)
    except (InvalidOperation, ValueError):
        invalid('金额证据无效')


def evaluate_ledger_attribution(report, *, flow_version=None):
    evaluation = evaluate_portfolio(report, flow_version=flow_version)
    base = {'schema_version': VERSION, 'source': {
        'ledger_sha256': digest(report.get('ledger')),
        'valuation_checkpoints_sha256': digest(report.get('valuation_checkpoints')),
        'fills_sha256': digest(report.get('fills')),
        'flow_sha256': digest(flow_version.model_dump(mode='json') if hasattr(flow_version, 'model_dump') else flow_version)},
        'limitations': ['ACCOUNTING_NOT_CAUSAL_OR_FACTOR_ATTRIBUTION',
                        'NO_REALIZED_UNREALIZED_COST_BASIS_ALLOCATION',
                        'MONEY_COMPONENTS_ARE_NOT_ADDITIVE_TWR_RETURNS',
                        'SHARE_ENTITLEMENT_MARK_VALUE_OFFSETS_UNADJUSTED_PRICE_MOVEMENT'],
        'definitions': {'equation': 'NAV_CHANGE = NET_EXTERNAL_FLOW + SUM(COMPONENTS) + RESIDUAL',
                        'dividend': 'GROSS_ON_EX_DATE_MINUS_WITHHOLDING; PAYMENT_IS_INTERNAL_TRANSFER',
                        'price': 'PREVIOUS_QUANTITY_TIMES_MARK_CHANGE_PLUS_SIGNED_FILLS_TIMES_END_MARK_MINUS_FILL_PRICE',
                        'fees': 'NEGATIVE_CONTRIBUTION', 'units': 'CNY_EXACT_CENTS'},
        'daily': [], 'totals': None, 'status': 'UNKNOWN', 'reasons': []}
    if evaluation['status'] == 'UNAVAILABLE':
        base['reasons'] = ['INDEPENDENT_LEDGER_EVALUATION_UNAVAILABLE']
        return base
    events = report['ledger']; checkpoints = report['valuation_checkpoints']
    fills = report.get('fills', [])
    if not isinstance(fills, list) or len(fills) > 30000:
        invalid('成交证据超过上限或格式错误')
    fill_map = {}; fill_ids = set()
    event_map = {e['event_id']: e for e in events}
    for fill in fills:
        fid = fill.get('fill_id'); eid = fill.get('ledger_event_id')
        if not fid or fid in fill_ids or not eid or eid in fill_map:
            invalid('重复或缺失成交身份')
        event = event_map.get(eid)
        if event is None or event['event_type'] != 'SIMULATED_FILL':
            invalid('成交没有唯一账本事件')
        quantity = integer(fill['quantity']); price = cents(fill['price_cny'])
        fee = cents(fill['fee_cny']); side = fill['side']
        if quantity <= 0 or price <= 0 or fee < 0 or side not in ('BUY', 'SELL'):
            invalid('成交数量、价格、方向或费用无效')
        sign = 1 if side == 'BUY' else -1
        fees = {k: integer(v) for k,v in event.get('fee_components_cents', {}).items()}
        claimed = {k:cents(v) for k,v in fill.get('fee_components', {}).items()}
        if any(v < 0 for v in fees.values()) or fees != claimed or sum(fees.values()) != fee:
            invalid('成交费用明细与账本不一致')
        if (event['quantity_delta'] != sign*quantity or event['cash_delta_cents'] != -sign*quantity*price-fee
            or event.get('receivable_cash_delta_cents', 0) or any(event.get('receivable_share_delta', {}).values())
            or event.get('symbol') != fill.get('symbol') or event.get('date') != fill.get('date')
            or event.get('order_id') != fill.get('order_id') or cents(fill['notional_cny']) != quantity*price):
            invalid('成交本金、现金、股份、日期或来源不一致')
        fill_map[eid] = (fill, sign*quantity, price, fee); fill_ids.add(fid)
    if {e['event_id'] for e in events if e['event_type'] == 'SIMULATED_FILL'} != set(fill_map):
        invalid('账本成交缺少对应成交明细')

    # Verify event semantics separately from the evaluator's balance replay.
    records = {}; quantities = {}; cash_rights = {}; share_rights = {}; ex_seen = set(); unsupported = set()
    initial_count = checkpoints[0]['ledger_event_count']
    for i,event in enumerate(events):
        kind = event['event_type']; cash = event['cash_delta_cents']; qty = event.get('quantity_delta', 0)
        rec = event.get('receivable_cash_delta_cents', 0); shares = event.get('receivable_share_delta', {})
        action = event.get('action_id'); symbol = event.get('symbol')
        try:
            if str(date.fromisoformat(event['date'])) != event['date']:invalid('事件日期不是规范会话日期')
        except (KeyError, TypeError, ValueError):invalid('事件日期无效')
        if symbol:quantities[symbol] = quantities.get(symbol, 0) + qty
        if kind not in SUPPORTED:
            unsupported.add(kind); continue
        if i < initial_count:
            if kind not in {'INITIAL_CASH','INITIAL_POSITION'}:
                invalid('初始估值混入非期初事件')
        elif kind in {'INITIAL_CASH','INITIAL_POSITION'}:
            invalid('期中插入期初资产')
        if kind == 'INITIAL_CASH' and (qty or rec or any(shares.values())):
            invalid('期初现金事件带有其它资产变化')
        if kind == 'INITIAL_POSITION' and (cash or rec or any(shares.values())):
            invalid('期初持仓事件带有其它资产变化')
        if kind == 'ACTION_RECORD':
            if not action or action in records or cash or qty or rec or any(shares.values()):
                invalid('权益登记重复或包含未解释资产变化')
            if not symbol or integer(event.get('entitlement_quantity')) != quantities.get(symbol, 0):
                invalid('权益登记数量与当时持仓不一致')
            records[action] = (symbol, event['entitlement_quantity'], event['date'])
        elif kind in {'ACTION_EX_CASH','ACTION_EX_SHARES','ACTION_SPLIT'}:
            if not action or action not in records or action in ex_seen or not symbol or records[action][0] != symbol or records[action][2] > event['date']:
                invalid('权益除权事件缺登记或重复')
            ex_seen.add(action)
            if kind == 'ACTION_EX_CASH':
                gross=integer(event.get('gross_dividend_cents')); tax=integer(event.get('withholding_cents'))
                if cash or qty or any(shares.values()) or gross < 0 or not 0 <= tax <= gross or rec != gross-tax:
                    invalid('分红本金、应收权益或代扣税不符')
                cash_rights[action] = (symbol, rec)
            elif kind == 'ACTION_EX_SHARES':
                if cash or qty or rec or set(shares) != {symbol} or shares[symbol] < 0:
                    invalid('应收股份权益不符')
                share_rights[action] = (symbol, shares[symbol])
            elif cash or rec or any(shares.values()):
                invalid('拆股事件包含未解释现金或应收权益')
        elif kind == 'ACTION_PAY':
            if cash_rights.pop(action, None) != (symbol, cash) or cash < 0 or rec != -cash or qty or any(shares.values()):
                invalid('分红到账缺应收权益或重复计收入')
        elif kind == 'ACTION_SHARE_CREDIT':
            if share_rights.pop(action, None) != (symbol, qty) or qty < 0 or shares != {symbol:-qty} or cash or rec:
                invalid('股份到账缺对应应收权益或数量不守恒')

    sums = {k:0 for k in COMPONENTS}; total_nav=total_flow=total_residual=0
    previous = checkpoints[0]
    for current in checkpoints[1:]:
        if current['checkpoint_type'] != 'SESSION_END':
            continue
        interval_events=events[previous['ledger_event_count']:current['ledger_event_count']]
        old={p['symbol']:(p['quantity']+previous.get('receivable_shares',{}).get(p['symbol'],0),p['mark_cents']) for p in previous['positions']}
        new={p['symbol']:(p['quantity'],p['mark_cents']) for p in current['positions']}
        reasons=[]; components={k:0 for k in COMPONENTS}
        if evaluation['status'] != 'EXACT':reasons.append('INDEPENDENT_EVALUATION_NOT_EXACT')
        for symbol,(qty,mark) in old.items():
            if symbol not in new:
                if qty:reasons.append('MISSING_END_MARK')
                continue
            components['security_price_pnl'] += qty*(new[symbol][1]-mark)
        flow=0; refs=[]
        for event in interval_events:
            kind=event['event_type']; symbol=event.get('symbol'); refs.append(event['event_id'])
            if event.get('date') != current['date'] and not (kind == 'ACTION_RECORD' and previous['checkpoint_type'] == 'INITIAL' and event.get('date') == previous['date']):
                invalid('会话账本事件日期与估值切片不符')
            if kind not in SUPPORTED:
                reasons.append('UNSUPPORTED_EVENT:'+kind);continue
            if kind == 'SIMULATED_FILL':
                fill,signed,price,fee=fill_map[event['event_id']]
                if symbol not in new:reasons.append('MISSING_FILL_END_MARK')
                else:components['security_price_pnl']+=signed*(new[symbol][1]-price)
                components['transaction_fees']-=fee
            elif kind == 'EXTERNAL_FLOW':flow+=event['external_flow_cents']
            elif kind == 'ACTION_EX_CASH':
                components['corporate_action_income']+=event['gross_dividend_cents']
                components['dividend_withholding']-=event['withholding_cents']
            elif kind in {'ACTION_SPLIT','ACTION_EX_SHARES'}:
                delta=event.get('quantity_delta',0)+event.get('receivable_share_delta',{}).get(symbol,0)
                if symbol not in new:reasons.append('MISSING_ENTITLEMENT_MARK')
                else:components['corporate_share_value']+=delta*new[symbol][1]
        change=current['nav_cents']-previous['nav_cents']; residual=change-flow-sum(components.values())
        if residual and not reasons:invalid('损益分解与资产变化存在非零分金额差异')
        row={'date':current['date'],'status':'UNKNOWN' if reasons else 'EXACT',
             'nav_change_cny':amount(change),'net_external_flow_cny':amount(flow),
             'components_cny':{k:None if reasons else amount(v) for k,v in components.items()},
             'reconciliation_residual_cny':None if reasons else amount(residual),
             'evidence_refs':refs,'reasons':sorted(set(reasons))}
        base['daily'].append(row)
        for k in sums:sums[k]+=components[k]
        total_nav+=change;total_flow+=flow;total_residual+=residual
        base['reasons'].extend(reasons);previous=current
    base['reasons']=sorted(set(base['reasons']) | {'UNSUPPORTED_EVENT:'+k for k in unsupported})
    if not base['daily']:base['reasons'].append('NO_COMPLETED_SESSION')
    exact=not base['reasons'];base['status']='EXACT' if exact else 'UNKNOWN'
    base['totals']={'status':base['status'],'nav_change_cny':amount(total_nav),
                    'net_external_flow_cny':amount(total_flow),
                    'components_cny':{k:amount(v) if exact else None for k,v in sums.items()},
                    'reconciliation_residual_cny':amount(total_residual) if exact else None}
    return base
