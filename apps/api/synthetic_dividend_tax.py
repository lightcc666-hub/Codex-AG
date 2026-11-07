"""Read-only cash-dividend tax audit of an existing synthetic portfolio ledger.

This is neither a tax declaration nor an after-tax execution/backtest engine.
Unknown collection dates stay unknown; source orders, cash and metrics never change.
"""
import calendar
import copy
from datetime import date
from decimal import Decimal, localcontext
from typing import Literal

from pydantic import Field, StrictInt

from .core import digest
from .portfolio_actions import ActionVersion
from .portfolio_engine import AccountSnapshot, Strict, dec, money, cents, aware, TZ
from .portfolio_evaluation import evaluate_portfolio

VERSION = 'synthetic-cash-dividend-tax-v2'
SOURCES = [
    'https://www.chinatax.gov.cn/n810341/n810755/c1797427/content.html',
    'https://m.mof.gov.cn/zcjd/201509/t20150909_1455696.htm',
    'https://www.csrc.gov.cn/shenzhen/c105614/c1575308/content.shtml',
]


class TaxAuditDeclaration(Strict):
    synthetic: Literal[True]
    scope: Literal['PERSONAL_SH_SZ_UNRESTRICTED_A_SINGLE_CUSTODY']
    settlement_assumption: Literal['FILL_DATE_IS_DAILY_SETTLEMENT_TEST_ONLY']
    amount_policy: Literal['EXACT_CENTS_ONLY_NO_ROUNDING']
    purpose: Literal['INDEPENDENT_AUDIT_NOT_AFTER_TAX_BACKTEST']
    opening_lot_basis: Literal['REJECT_INITIAL_POSITIONS', 'EXPLICIT_SYNTHETIC_ACQUISITIONS_THIS_ACTION_ONLY'] = 'REJECT_INITIAL_POSITIONS'
    collection_policy: Literal['ONE_FULL_COLLECTION_PER_ASSESSMENT', 'EXPLICIT_PARTIAL_COLLECTIONS'] = 'ONE_FULL_COLLECTION_PER_ASSESSMENT'


class SyntheticCollection(Strict):
    collection_id: str = Field(min_length=1, max_length=100)
    assessment_id: str
    date: date
    amount_cents: StrictInt = Field(gt=0)
    basis: Literal['USER_ASSUMED_SYNTHETIC_COLLECTION_NOT_BROKER_RECEIPT']


def reject(code):
    raise ValueError('DIVIDEND_TAX_' + code)


def exact_cents(number):
    with localcontext() as context:
        context.prec = 80
        value = dec(str(number)) * 100
    if value < 0 or value != value.to_integral_value() or value > 10**20:
        reject('UNVERIFIED_ROUNDING_OR_AMOUNT')
    return int(value)


def cash_amount(quantity, per_share, rate=Decimal(1)):
    with localcontext() as context:
        context.prec = 80
        return exact_cents(Decimal(quantity) * dec(per_share) * rate)


def holding_rate(acquired, transferred):
    """Natural anniversary boundaries; no 30/365-day approximation."""
    acquired, transferred = date.fromisoformat(str(acquired)), date.fromisoformat(str(transferred))
    if transferred <= acquired:
        reject('SETTLEMENT_ORDER')
    # No independently verified anniversary convention for a leap-day purchase.
    if (acquired.month, acquired.day) == (2, 29):
        reject('LEAP_DAY_ANNIVERSARY_UNVERIFIED')
    year, month = (acquired.year + 1, 1) if acquired.month == 12 else (acquired.year, acquired.month + 1)
    monthly = date(year, month, min(acquired.day, calendar.monthrange(year, month)[1]))
    annual = acquired.replace(year=acquired.year + 1)
    return Decimal('0.20') if transferred <= monthly else Decimal('0.10') if transferred <= annual else Decimal('0')


def opening_tax_lots(account, events, start, symbol):
    """Bind quantity events before regrouping declared acquisition dates for tax.

    INITIAL_POSITION has no acquisition-date evidence of its own. The frozen
    synthetic account is the sole declared source; earlier dividends are unknown.
    """
    initial = [e for e in events if e['event_type'] == 'INITIAL_POSITION']
    if len(initial) != len(account['lots']) or initial != events[1:1+len(initial)]:
        reject('INITIAL_POSITION_BINDING')
    grouped = {}
    for lot, event in zip(account['lots'], initial):
        if (lot['symbol'] != symbol or lot['quantity'] <= 0 or lot['acquired_date'] >= start
                or lot['sellable_quantity'] != lot['quantity'] or lot['frozen_quantity'] != 0):
            reject('OPENING_LOT_BASIS_UNSUPPORTED')
        if (event['symbol'] != symbol or event['date'] != start or event['quantity_delta'] != lot['quantity']
                or event['cash_delta_cents'] or event['receivable_cash_delta_cents'] or event['receivable_share_delta']):
            reject('INITIAL_POSITION_BINDING')
        row = grouped.setdefault(lot['acquired_date'], {'acquired_date': lot['acquired_date'], 'quantity': 0, 'source_lot_ids': []})
        row['quantity'] += lot['quantity']
        row['source_lot_ids'].append(lot['lot_id'])
    return [{**grouped[day], 'source_lot_ids': sorted(grouped[day]['source_lot_ids'])} for day in sorted(grouped)]


def audit_cash_dividend(target, report, declaration, collections=()):
    """Internal engine output -> bounded, explicitly assumed tax reconciliation.

    Hashes bind artifacts for reproducibility, not external data authenticity.
    Only one cash action, one security and no external flows are supported.
    Initial positions need an explicit acquisition-basis declaration. Same-day
    two-way fills are rejected, not taxed per fill.
    """
    if declaration.get('synthetic') is not True:
        reject('SYNTHETIC_DECLARATION_REQUIRED')
    declaration = TaxAuditDeclaration.model_validate(declaration)
    if len(collections) > 1000:
        reject('COLLECTION_LIMIT')
    receipts = [SyntheticCollection.model_validate(c) for c in collections]
    source_hashes = {'target': digest(target), 'report': digest(report)}
    source_binding = digest({'version': VERSION, **source_hashes})
    base = copy.deepcopy(target)
    identity = base.pop('portfolio_id', None)
    for i, order in enumerate(base.get('orders', [])):
        if order.pop('order_id', None) != str(identity) + f'_order_{i+1}':
            reject('TARGET_BINDING')
    if identity != 'target_' + digest(base)[:24] or report.get('target_id') != identity or report.get('input_hashes') != target.get('input_hashes'):
        reject('TARGET_BINDING')
    account = AccountSnapshot.model_validate(target['account']).model_dump(mode='json')
    if digest(account) != target['input_hashes']['account']:
        reject('ACCOUNT_HASH_BINDING')
    if (account['lots'] and declaration.opening_lot_basis != 'EXPLICIT_SYNTHETIC_ACQUISITIONS_THIS_ACTION_ONLY'
            or dec(account['frozen_cash_cny']) != 0):
        reject('INITIAL_POSITIONS_OR_FROZEN_CASH_UNSUPPORTED')
    actions = ActionVersion.model_validate(target['action_version'])
    flows = target['flow_version']
    if flows['synthetic'] is not True or flows['flows'] or flows['completeness'] != 'COMPLETE':
        reject('EXTERNAL_FLOWS_UNSUPPORTED')
    if len(actions.actions) != 1:
        reject('SINGLE_CASH_ACTION_REQUIRED')
    action = actions.actions[0]
    if action.action_type != 'CASH_DIVIDEND' or dec(action.withholding_rate) != 0:
        reject('CASH_ACTION_WITHOUT_PREWITHHOLDING_REQUIRED')
    symbol = action.symbol
    if not symbol.startswith(('SH.', 'SZ.')) or target['policy']['allowed_symbols'] != [symbol]:
        reject('SINGLE_SH_SZ_SECURITY_REQUIRED')
    # 101 says effective on Sep 8 but "record date after Sep 8". Exclude the
    # boundary itself, earlier regimes and dates beyond this source review.
    if not date(2015, 9, 8) < action.record_date <= date(2026, 11, 7):
        reject('RULE_DATE_UNSUPPORTED')
    checked = evaluate_portfolio(report, flow_version=flows)
    if checked['status'] != 'EXACT':
        reject('SOURCE_LEDGER_UNVERIFIED')
    events = report['ledger']
    checkpoints = report['valuation_checkpoints']
    start, end = checkpoints[0]['date'], checkpoints[-1]['date']
    if start != aware(target['decision_time']).astimezone(TZ).date().isoformat():
        reject('INITIAL_DATE_BINDING')
    if action.record_date.isoformat() < start:
        reject('PRIOR_ENTITLEMENT_UNSUPPORTED')
    consumed = 0
    for point in checkpoints:
        for event in events[consumed:point['ledger_event_count']]:
            if event['date'] != point['date'] or not start <= event['date'] <= end:
                reject('EVENT_CHECKPOINT_DATE_BINDING')
        consumed = point['ledger_event_count']
    if consumed != len(events):
        reject('UNCONSUMED_EVENTS')
    initial = [e for e in events if e['event_type'] == 'INITIAL_CASH']
    if (len(initial) != 1 or initial[0] is not events[0] or initial[0]['date'] != start
            or initial[0]['cash_delta_cents'] != cents(account['cash_cny'])
            or initial[0]['quantity_delta'] or initial[0]['receivable_cash_delta_cents']
            or initial[0]['symbol'] is not None):
        reject('INITIAL_CASH_BINDING')
    fill_events = {e['event_id']: e for e in events if e['event_type'] == 'SIMULATED_FILL'}
    matched = set()
    for fill in report['fills']:
        event = fill_events.get(fill['ledger_event_id'])
        if (not event or fill['ledger_event_id'] in matched or fill['side'] not in ('BUY', 'SELL')
                or type(fill['quantity']) is not int or fill['quantity'] <= 0
                or fill['fill_id'] != 'fill_' + event['event_id']
                or fill['date'] != event['date'] or fill['symbol'] != event['symbol']
                or fill['order_id'] != event['order_id']
                or fill['quantity'] * (1 if fill['side'] == 'BUY' else -1) != event['quantity_delta']):
            reject('FILL_BINDING')
        notional, fee = cents(fill['notional_cny']), cents(fill['fee_cny'])
        if (notional != fill['quantity'] * cents(fill['price_cny'])
                or {k: cents(v) for k, v in fill['fee_components'].items()} != event['fee_components_cents']
                or fee != sum(event['fee_components_cents'].values())
                or event['cash_delta_cents'] != (notional-fee if fill['side'] == 'SELL' else -notional-fee)
                or aware(fill['execution_time']).astimezone(TZ).date().isoformat() != fill['date']):
            reject('FILL_BINDING')
        matched.add(fill['ledger_event_id'])
    if matched != set(fill_events):
        reject('FILL_BINDING')
    opening = opening_tax_lots(account, events, start, symbol)
    allowed = {'INITIAL_CASH', 'INITIAL_POSITION', 'SIMULATED_FILL', 'ACTION_RECORD', 'ACTION_EX_CASH', 'ACTION_PAY'}
    by_day, stages = {}, {}
    for i, event in enumerate(events):
        body = {k: v for k, v in event.items() if k != 'event_id'}
        if event['event_id'] != 'pe_' + digest({'target': identity, 'sequence': i, **body})[:24]:
            reject('EVENT_BINDING')
        if event['event_type'] not in allowed or event['currency'] != 'CNY':
            reject('EVENT_UNSUPPORTED')
        if event['external_flow_cents'] or event['receivable_share_delta']:
            reject('EVENT_UNSUPPORTED')
        if event['event_type'] not in ('SIMULATED_FILL', 'INITIAL_POSITION') and event['quantity_delta']:
            reject('EVENT_UNSUPPORTED')
        if event['event_type'] in ('INITIAL_CASH', 'SIMULATED_FILL', 'ACTION_RECORD') and event['receivable_cash_delta_cents']:
            reject('EVENT_UNSUPPORTED')
        if event['event_type'] == 'ACTION_RECORD' and event['cash_delta_cents']:
            reject('EVENT_UNSUPPORTED')
        if event.get('symbol') not in (None, symbol):
            reject('SINGLE_SH_SZ_SECURITY_REQUIRED')
        by_day.setdefault(event['date'], []).append(event)
        if event['event_type'].startswith('ACTION_'):
            kind = event['event_type']
            if kind in stages or event.get('action_id') != action.action_id:
                reject('ACTION_BINDING')
            stages[kind] = event
    for kind, day in [('ACTION_RECORD', action.record_date), ('ACTION_EX_CASH', action.ex_date), ('ACTION_PAY', action.pay_date)]:
        if kind not in stages or stages[kind]['date'] != day.isoformat():
            reject('ACTION_STAGE_MISSING_OR_MISMATCH')
    if end > '2026-11-07':
        reject('RULE_DATE_UNSUPPORTED')
    lots = [{**copy.deepcopy(lot), 'remaining': lot['quantity'], 'entitled_remaining': 0} for lot in opening]
    assessments, snapshots = [], []
    entitlement = 0
    for day in sorted(by_day):
        daily = by_day[day]
        fills = [e for e in daily if e['event_type'] == 'SIMULATED_FILL']
        signs = {1 if e['quantity_delta'] > 0 else -1 for e in fills}
        if len(signs) > 1:
            reject('SAME_DAY_TWO_WAY_SETTLEMENT_UNSUPPORTED')
        net = sum(e['quantity_delta'] for e in fills)
        if net > 0:
            lots.append({'acquired_date': day, 'quantity': net, 'source_lot_ids': [], 'remaining': net, 'entitled_remaining': 0})
        elif net < 0:
            remaining = -net
            for lot in lots:  # append in daily settlement order, hence FIFO
                take = min(lot['remaining'], remaining)
                if not take:
                    continue
                if lot['acquired_date'] >= day:
                    reject('SETTLEMENT_ORDER')
                eligible = min(take, lot['entitled_remaining'])
                if eligible:
                    rate = holding_rate(lot['acquired_date'], day)
                    tax = cash_amount(eligible, action.cash_per_share, rate)
                    assessment = {'action_id': action.action_id, 'acquired_date': lot['acquired_date'],
                                  'transfer_settlement_date': day, 'quantity': eligible,
                                  'tax_rate': str(rate), 'tax_cents': tax}
                    assessment['assessment_id'] = 'tax_' + digest({'source_binding': source_binding, **assessment})[:24]
                    assessments.append(assessment)
                lot['remaining'] -= take
                lot['entitled_remaining'] -= eligible
                remaining -= take
            if remaining:
                reject('FIFO_POSITION_UNDERFLOW')
        if day == action.record_date.isoformat():
            for lot in lots:
                lot['entitled_remaining'] = lot['remaining']
            entitlement = sum(lot['remaining'] for lot in lots)
            if stages['ACTION_RECORD']['entitlement_quantity'] != entitlement:
                reject('RECORD_QUANTITY_MISMATCH')
        snapshots.append({'date': day, 'unresolved_entitled_shares': sum(l['entitled_remaining'] for l in lots)})
    gross = cash_amount(entitlement, action.cash_per_share)
    ex, pay = stages['ACTION_EX_CASH'], stages['ACTION_PAY']
    if (ex['gross_dividend_cents'] != gross or ex['withholding_cents'] != 0
            or ex['receivable_cash_delta_cents'] != gross or ex['cash_delta_cents'] != 0
            or pay['cash_delta_cents'] != gross or pay['receivable_cash_delta_cents'] != -gross):
        reject('GROSS_CASH_RECONCILIATION')
    lookup = {a['assessment_id']: a for a in assessments}
    used_ids, paid_by_assessment = set(), {}
    receipts.sort(key=lambda r: (r.date, r.collection_id))
    for receipt in receipts:
        a = lookup.get(receipt.assessment_id)
        already = paid_by_assessment.get(receipt.assessment_id, 0)
        if (not a or receipt.collection_id in used_ids
                or declaration.collection_policy == 'ONE_FULL_COLLECTION_PER_ASSESSMENT'
                and (already or receipt.amount_cents != a['tax_cents'])):
            reject('COLLECTION_ID_OR_AMOUNT')
        if already + receipt.amount_cents > a['tax_cents']:
            reject('COLLECTION_EXCEEDS_ASSESSMENT')
        if not max(action.pay_date.isoformat(), a['transfer_settlement_date']) <= receipt.date.isoformat() <= end:
            reject('COLLECTION_DATE_UNSUPPORTED')
        used_ids.add(receipt.collection_id)
        paid_by_assessment[receipt.assessment_id] = already + receipt.amount_cents
    timeline = []
    cash = receivable = 0
    for day in sorted(set(by_day) | {r.date.isoformat() for r in receipts} | {p['date'] for p in checkpoints}):
        for event in by_day.get(day, []):
            cash += event['cash_delta_cents']
            receivable += event['receivable_cash_delta_cents']
        assessed = sum(a['tax_cents'] for a in assessments if a['transfer_settlement_date'] <= day)
        paid = sum(r.amount_cents for r in receipts if r.date.isoformat() <= day)
        if cash - paid < 0:
            reject('ASSUMED_COLLECTION_CASH_SHORTFALL')
        timeline.append({'date': day, 'source_cash_cny': money(cash), 'source_receivable_cny': money(receivable),
                         'assessed_tax_cny': money(assessed), 'assumed_collected_tax_cny': money(paid),
                         'uncollected_assessed_tax_cny': money(assessed-paid), 'cash_after_assumed_collections_cny': money(cash-paid)})
    return {'version': VERSION, 'status': 'SYNTHETIC_AUDIT_ONLY', 'declaration': declaration.model_dump(),
            'source_sha256': source_hashes, 'assessment_source_binding': source_binding, 'sources': SOURCES,
            'rules': {'version': 'CAISHUI_2015_101_WITH_2012_85_HOLDING_RULES', 'reviewed_at': '2026-11-07',
                      'record_date_boundary_2015_09_08': 'EXCLUDED_PENDING_CLARIFICATION'},
            'action_id': action.action_id, 'entitlement_quantity': entitlement, 'gross_dividend_cny': money(gross),
            'assessments': assessments, 'assumed_collections': [r.model_dump(mode='json') for r in receipts],
            'assessment_balances': [{'assessment_id': a['assessment_id'], 'tax_cents': a['tax_cents'],
                                     'assumed_collected_cents': paid_by_assessment.get(a['assessment_id'], 0),
                                     'uncollected_cents': a['tax_cents']-paid_by_assessment.get(a['assessment_id'], 0)} for a in assessments],
            'opening_tax_lots': opening, 'remaining_tax_lots': lots,
            'opening_basis_verified': False, 'prior_dividend_tax_liabilities': 'OUTSIDE_THIS_ACTION_AUDIT',
            'collection_phase': 'AFTER_SOURCE_END_OF_DAY_TEST_ONLY',
            'timeline': timeline, 'settlement_snapshots': snapshots,
            'unresolved_entitled_shares': sum(l['entitled_remaining'] for l in lots),
            'actual_tax_collection_verified': False, 'after_tax_backtest_valid': False,
            'effective_forward_days': 0, 'live_enabled': False,
            'warnings': ['仅自编合成核验；日线成交日等同交割日是显式测试假设。',
                         '初始取得日只绑定合成账户声明；不证明既往红利税余额或真实托管记录。',
                         '卖出计算税额不等于当日扣款；未给出扣款假设时现金不减少。',
                         '剩余权益未确定最终税额；不能按免税或税后收益展示。',
                         '未重跑扣税后的订单与资金约束，不输出税后收益；不认证许可或券商结算。']}
