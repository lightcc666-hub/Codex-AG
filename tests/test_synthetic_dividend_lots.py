"""Explicit synthetic opening lots and dated partial tax collections."""
import copy
from datetime import date, timedelta
import json
import subprocess
import sys

import pytest

from apps.api.core import digest
from apps.api.portfolio_engine import build_target, simulate_target
from apps.api.synthetic_dividend_tax import audit_cash_dividend
from tests.test_portfolio_actions import setup
from tests.test_synthetic_dividend_tax import DECLARATION, collection, rehash_events, scenario

OPENING = {**DECLARATION, 'opening_lot_basis': 'EXPLICIT_SYNTHETIC_ACQUISITIONS_THIS_ACTION_ONLY'}
PARTIAL = {**DECLARATION, 'collection_policy': 'EXPLICIT_PARTIAL_COLLECTIONS'}


def opening_scenario(*, reverse=False, same_date=False, frozen=False, account_id=None, end='2025-01-13'):
    args, actions, flows = setup()
    symbol = args[1]['allowed_symbols'][0]
    # Deliberately put the newer lot first. Tax FIFO must ignore this order.
    lots = [{'lot_id': 'newer', 'symbol': symbol, 'quantity': 400, 'sellable_quantity': 400,
             'frozen_quantity': 0, 'acquired_date': '2024-12-20', 'reference_cost_cny': '4800.00'},
            {'lot_id': 'older', 'symbol': symbol, 'quantity': 600, 'sellable_quantity': 600,
             'frozen_quantity': 0, 'acquired_date': '2024-10-08', 'reference_cost_cny': '7200.00'}]
    if same_date: lots[1]['acquired_date'] = lots[0]['acquired_date']
    if frozen: lots[0].update(sellable_quantity=300, frozen_quantity=100)
    if reverse: lots.reverse()
    args[2].update(cash_cny='1200.00', lots=lots)
    if account_id: args[2]['id'] = account_id
    for key in ('commission_rate_buy', 'commission_rate_sell', 'min_commission_cny_buy', 'min_commission_cny_sell', 'stamp_rate_sell'):
        args[5]['rules'][0][key] = '0'
    args[4]['coverage_start'] = '2024-10-08'
    ins = args[4]['instruments'][0]
    ins['listed_at'] = '2024-10-08'
    for name in ('name_history', 'status_history'):
        ins[name][0].update(effective_from='2024-10-08', available_at='2024-10-01T00:00:00+08:00')
    for i in range((date(2025, 1, 2)-date(2024, 10, 8)).days):
        day = date(2024, 10, 8)+timedelta(days=i)
        for ex in ('SH', 'SZ'):
            args[4]['calendar'].append({'exchange': ex, 'date': day.isoformat(), 'is_open': day.weekday() < 5,
                                        'available_at': '2024-10-01T00:00:00+08:00', 'reason': 'SELF_AUTHORED_NOT_EXCHANGE_CALENDAR'})
    actions['actions'] = actions['actions'][:1]
    for row in args[3]:
        price = '12.00' if row['date'] < '2025-01-06' else '10.00'
        row.update(open=price, close=price, high='13', low='9', limit_up_price='15', limit_down_price='8', price_type='raw',
                   company_action='DIVIDEND' if row['date'] == '2025-01-06' else 'NONE',
                   volume=300 if row['date'] >= '2025-01-07' else 100000)
    target = build_target(*args, action_version=actions, flow_version=flows)
    report = simulate_target(target, args[3], args[4], args[5], end, action_version=actions, flow_version=flows,
                             exit_policy={'id': 'opening-lots-exit', 'version': 1, 'kind': 'MAX_HOLDING_SESSIONS', 'max_holding_sessions': 2})
    return target, report


def test_actual_engine_opening_lots_fifo_partial_sales_and_untouched_source():
    target, report = opening_scenario()
    before = digest([target, report])
    result = audit_cash_dividend(target, report, OPENING)
    assert [(a['acquired_date'], a['quantity'], a['tax_cents']) for a in result['assessments']] == [
        ('2024-10-08', 300, 6000), ('2024-10-08', 300, 6000), ('2024-12-20', 300, 12000),
        ('2024-12-20', 100, 4000), ('2025-01-03', 100, 4000)]
    assert result['entitlement_quantity'] == 1100 and result['gross_dividend_cny'] == '2200.00'
    assert result['timeline'][-1]['source_cash_cny'] == '13200.00'
    assert result['timeline'][-1]['uncollected_assessed_tax_cny'] == '320.00'
    assert result['unresolved_entitled_shares'] == 0
    assert all(l['remaining'] == 0 for l in result['remaining_tax_lots'])
    assert result['opening_basis_verified'] is False
    assert result['prior_dividend_tax_liabilities'] == 'OUTSIDE_THIS_ACTION_AUDIT'
    assert result['after_tax_backtest_valid'] is False and result['effective_forward_days'] == 0
    assert digest([target, report]) == before
    other_target, other_report = opening_scenario(reverse=True)
    other = audit_cash_dividend(other_target, other_report, OPENING)
    economic = lambda rows: [{k: v for k, v in a.items() if k != 'assessment_id'} for a in rows]
    assert economic(other['assessments']) == economic(result['assessments'])
    assert other['assessment_source_binding'] != result['assessment_source_binding']
    assert other['opening_tax_lots'] == result['opening_tax_lots']
    assert other['source_sha256'] != result['source_sha256']


def test_same_date_opening_lots_group_before_tax_and_keep_declared_ids():
    target, report = opening_scenario(same_date=True)
    result = audit_cash_dividend(target, report, OPENING)
    assert result['opening_tax_lots'] == [{'acquired_date': '2024-12-20', 'quantity': 1000, 'source_lot_ids': ['newer', 'older']}]
    assert sum(a['tax_cents'] for a in result['assessments']) == 44000
    assert len({a['assessment_id'] for a in result['assessments']}) == len(result['assessments'])


def test_opening_positions_stay_rejected_without_explicit_declaration():
    target, report = opening_scenario()
    with pytest.raises(ValueError, match='INITIAL_POSITIONS_OR_FROZEN_CASH_UNSUPPORTED'):
        audit_cash_dividend(target, report, DECLARATION)


def test_frozen_opening_lot_not_assumed_to_be_unrestricted():
    target, report = opening_scenario(frozen=True)
    with pytest.raises(ValueError, match='OPENING_LOT_BASIS_UNSUPPORTED'):
        audit_cash_dividend(target, report, OPENING)


def test_rehashed_initial_events_with_same_total_cannot_swap_declared_lot_quantities():
    target, report = opening_scenario()
    initial = [e for e in report['ledger'] if e['event_type'] == 'INITIAL_POSITION']
    initial[0]['quantity_delta'] += 50
    initial[1]['quantity_delta'] -= 50
    rehash_events(target, report)
    with pytest.raises(ValueError, match='INITIAL_POSITION_BINDING'):
        audit_cash_dividend(target, report, OPENING)


@pytest.mark.parametrize('change', ['account', 'report', 'legacy_v1'])
def test_collection_assessment_cannot_cross_sources_or_reuse_unbound_v1_id(change):
    target, report = opening_scenario()
    result = audit_cash_dividend(target, report, OPENING)
    receipt = collection(result['assessments'][0], '2025-01-09')
    if change == 'account': target, report = opening_scenario(account_id='different-synthetic-account')
    if change == 'report': target, report = opening_scenario(end='2025-01-10')
    if change == 'legacy_v1':
        a = result['assessments'][0]
        receipt['assessment_id'] = 'tax_' + digest({k: v for k, v in a.items() if k != 'assessment_id'})[:24]
    with pytest.raises(ValueError, match='COLLECTION_ID_OR_AMOUNT'):
        audit_cash_dividend(target, report, OPENING, [receipt])


def partial_receipts(a):
    return [{**collection(a, '2025-01-09'), 'collection_id': 'part-1', 'amount_cents': 15000},
            {**collection(a, '2025-01-10'), 'collection_id': 'part-2', 'amount_cents': 25000}]


def test_dated_partial_collection_preserves_liability_until_paid_and_is_order_independent():
    target, report = scenario()
    a = audit_cash_dividend(target, report, DECLARATION)['assessments'][0]
    receipts = partial_receipts(a)
    first = audit_cash_dividend(target, report, PARTIAL, receipts[:1])
    assert first['timeline'][-1]['uncollected_assessed_tax_cny'] == '250.00'
    assert first['assessment_balances'] == [{'assessment_id': a['assessment_id'], 'tax_cents': 40000,
                                            'assumed_collected_cents': 15000, 'uncollected_cents': 25000}]
    final = audit_cash_dividend(target, report, PARTIAL, receipts)
    by_day = {p['date']: p for p in final['timeline']}
    assert by_day['2025-01-08']['cash_after_assumed_collections_cny'] == '12000.00'
    assert by_day['2025-01-09']['cash_after_assumed_collections_cny'] == '11850.00'
    assert by_day['2025-01-09']['uncollected_assessed_tax_cny'] == '250.00'
    assert by_day['2025-01-10']['cash_after_assumed_collections_cny'] == '11600.00'
    assert by_day['2025-01-10']['uncollected_assessed_tax_cny'] == '0.00'
    assert final == audit_cash_dividend(target, report, PARTIAL, receipts[::-1])
    assert final['actual_tax_collection_verified'] is False


@pytest.mark.parametrize('defect,code', [('overpay', 'COLLECTION_EXCEEDS_ASSESSMENT'), ('duplicate_id', 'COLLECTION_ID_OR_AMOUNT'),
                                      ('early', 'COLLECTION_DATE_UNSUPPORTED'), ('late', 'COLLECTION_DATE_UNSUPPORTED'),
                                      ('wrong_assessment', 'COLLECTION_ID_OR_AMOUNT'), ('missing_mode', 'COLLECTION_ID_OR_AMOUNT')])
def test_partial_collection_negative_boundaries(defect, code):
    target, report = scenario()
    a = audit_cash_dividend(target, report, DECLARATION)['assessments'][0]
    receipts = partial_receipts(a)
    declaration = PARTIAL
    if defect == 'overpay': receipts.append({**receipts[-1], 'collection_id': 'one-cent-too-much', 'amount_cents': 1})
    if defect == 'duplicate_id': receipts[1]['collection_id'] = receipts[0]['collection_id']
    if defect == 'early': receipts[0]['date'] = '2025-01-07'
    if defect == 'late': receipts[1]['date'] = '2025-01-14'
    if defect == 'wrong_assessment': receipts[0]['assessment_id'] = 'unknown'
    if defect == 'missing_mode': declaration = DECLARATION
    with pytest.raises(ValueError, match='^DIVIDEND_TAX_'+code+'$'):
        audit_cash_dividend(target, report, declaration, receipts)


@pytest.mark.parametrize('amount', [0, -1, True, '100'])
def test_zero_negative_and_coerced_collection_amounts_rejected(amount):
    target, report = scenario()
    a = audit_cash_dividend(target, report, DECLARATION)['assessments'][0]
    receipt = {**collection(a), 'amount_cents': amount}
    with pytest.raises(ValueError):
        audit_cash_dividend(target, report, PARTIAL, [receipt])


def test_actual_cli_opening_lots_and_partial_collection(tmp_path):
    target, report = opening_scenario()
    declaration = {**OPENING, 'collection_policy': 'EXPLICIT_PARTIAL_COLLECTIONS'}
    a = audit_cash_dividend(target, report, declaration)['assessments'][0]
    receipts = [{**collection(a, '2025-01-09'), 'collection_id': 'part-1', 'amount_cents': 2000},
                {**collection(a, '2025-01-10'), 'collection_id': 'part-2', 'amount_cents': 4000}]
    source, output = tmp_path/'自编初始批次.json', tmp_path/'分次扣款核验.json'
    source.write_text(json.dumps({'target': target, 'report': report, 'declaration': declaration, 'collections': receipts}), encoding='utf-8')
    before = source.read_bytes()
    command = [sys.executable, 'scripts/audit-synthetic-dividend-tax.py', '--input', str(source), '--output', str(output)]
    ran = subprocess.run(command, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    result = json.loads(output.read_text())
    assert result['timeline'][-1]['cash_after_assumed_collections_cny'] == '13140.00'
    assert result['timeline'][-1]['uncollected_assessed_tax_cny'] == '260.00'
    assert source.read_bytes() == before
    old = output.read_bytes()
    repeat = subprocess.run(command, capture_output=True, text=True)
    assert repeat.returncode == 2 and json.loads(repeat.stdout)['error_code'] == 'OUTPUT_EXISTS'
    assert output.read_bytes() == old
