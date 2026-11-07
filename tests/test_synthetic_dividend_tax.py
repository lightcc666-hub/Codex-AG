"""Hand-calculated cash action -> actual engine -> independent tax audit."""
import copy
import json
from datetime import date, timedelta
from pathlib import Path
import subprocess
import sys

import pytest

from apps.api.core import digest
from apps.api.portfolio_engine import build_target, simulate_target
from apps.api.synthetic_dividend_tax import audit_cash_dividend, holding_rate, exact_cents
from tests.test_portfolio_actions import setup

DECLARATION = {'synthetic': True, 'scope': 'PERSONAL_SH_SZ_UNRESTRICTED_A_SINGLE_CUSTODY',
               'settlement_assumption': 'FILL_DATE_IS_DAILY_SETTLEMENT_TEST_ONLY',
               'amount_policy': 'EXACT_CENTS_ONLY_NO_ROUNDING',
               'purpose': 'INDEPENDENT_AUDIT_NOT_AFTER_TAX_BACKTEST'}


def scenario(*, exit=True, partial=False, after_record_buy=False, cash_per_share='2', pay_date='2025-01-08', withholding='0', record_date='2025-01-03', ex_date='2025-01-06'):
    args, actions, flows = setup()
    args[2]['cash_cny'] = '12000.00'
    rule = args[5]['rules'][0]
    for key in ('commission_rate_buy', 'commission_rate_sell', 'min_commission_cny_buy', 'min_commission_cny_sell', 'stamp_rate_sell'):
        rule[key] = '0'
    actions['actions'] = actions['actions'][:1]
    actions['actions'][0].update(cash_per_share=cash_per_share, pay_date=pay_date,
                                 withholding_rate=withholding, record_date=record_date, ex_date=ex_date)
    for row in args[3]:
        price = '12.00' if row['date'] < ex_date else '10.00'
        row.update(open=price, close=price, high='13.00', low='9.00', limit_up_price='15.00', limit_down_price='8.00', price_type='raw')
        row['company_action'] = 'DIVIDEND' if row['date'] == ex_date else 'NONE'
        if partial and row['date'] >= '2025-01-07':
            row['volume'] = 300
        if after_record_buy and row['date'] == '2025-01-03':
            row['volume'] = 600
    target = build_target(*args, action_version=actions, flow_version=flows)
    policy = {'id': 'tax-golden-exit', 'version': 1, 'kind': 'MAX_HOLDING_SESSIONS', 'max_holding_sessions': 2} if exit else None
    report = simulate_target(target, args[3], args[4], args[5], '2025-01-13', action_version=actions, flow_version=flows, exit_policy=policy)
    return target, report


def collection(assessment, day='2025-01-09'):
    return {'collection_id': 'synthetic-collection-' + assessment['assessment_id'],
            'assessment_id': assessment['assessment_id'], 'date': day,
            'amount_cents': assessment['tax_cents'], 'basis': 'USER_ASSUMED_SYNTHETIC_COLLECTION_NOT_BROKER_RECEIPT'}


def test_real_engine_record_ex_sale_before_payment_then_explicit_collection():
    target, report = scenario()
    original = digest([target, report])
    result = audit_cash_dividend(target, report, DECLARATION)
    points = {x['date']: x for x in result['timeline']}
    assert [(f['date'], f['side'], f['quantity']) for f in report['fills']] == [('2025-01-03', 'BUY', 1000), ('2025-01-07', 'SELL', 1000)]
    assert points['2025-01-03']['source_receivable_cny'] == '0.00'
    assert points['2025-01-06']['source_receivable_cny'] == '2000.00'
    assert points['2025-01-07']['source_cash_cny'] == '10000.00'
    assert points['2025-01-07']['assessed_tax_cny'] == '400.00'
    assert points['2025-01-07']['assumed_collected_tax_cny'] == '0.00'
    assert points['2025-01-08']['source_receivable_cny'] == '0.00'
    assert points['2025-01-08']['source_cash_cny'] == '12000.00'
    with_collection = audit_cash_dividend(target, report, DECLARATION, [collection(result['assessments'][0])])
    end = with_collection['timeline'][-1]
    assert end['source_cash_cny'] == '12000.00' and end['cash_after_assumed_collections_cny'] == '11600.00'
    assert end['uncollected_assessed_tax_cny'] == '0.00'
    assert with_collection['actual_tax_collection_verified'] is False
    assert with_collection['after_tax_backtest_valid'] is False
    assert with_collection['effective_forward_days'] == 0 and with_collection['live_enabled'] is False
    assert digest([target, report]) == original
    assert audit_cash_dividend(target, report, DECLARATION, [collection(result['assessments'][0])]) == with_collection


def test_partial_sales_and_post_record_purchase_do_not_gain_old_entitlement():
    target, report = scenario(partial=True, after_record_buy=True)
    result = audit_cash_dividend(target, report, DECLARATION)
    assert result['entitlement_quantity'] == 600 and result['gross_dividend_cny'] == '1200.00'
    assert [a['quantity'] for a in result['assessments']] == [300, 300]
    assert sum(a['tax_cents'] for a in result['assessments']) == 24000
    assert result['unresolved_entitled_shares'] == 0
    assert [f['quantity'] for f in report['fills'] if f['side'] == 'SELL'] == [300, 300, 300, 100]


def test_unsold_entitlement_is_unresolved_not_final_tax_exemption():
    target, report = scenario(exit=False)
    result = audit_cash_dividend(target, report, DECLARATION)
    assert result['assessments'] == [] and result['unresolved_entitled_shares'] == 1000
    assert result['timeline'][-1]['source_cash_cny'] == '2000.00'
    assert result['after_tax_backtest_valid'] is False


@pytest.mark.parametrize('acquired,sold,rate', [
    ('2025-01-08', '2025-02-08', '0.20'), ('2025-01-08', '2025-02-09', '0.10'),
    ('2025-01-08', '2026-01-08', '0.10'), ('2025-01-08', '2026-01-09', '0'),
    ('2025-01-31', '2025-02-28', '0.20'), ('2025-01-31', '2025-03-01', '0.10'),
    ('2024-01-31', '2024-02-29', '0.20'), ('2024-01-31', '2024-03-01', '0.10'),
    ('2024-03-01', '2025-03-01', '0.10'), ('2024-03-01', '2025-03-02', '0'),
])
def test_natural_calendar_boundaries(acquired, sold, rate):
    assert str(holding_rate(acquired, sold)) == rate


def test_unverified_rounding_and_leap_acquisition_fail_closed():
    with pytest.raises(ValueError, match='ROUNDING'):
        exact_cents('0.001')
    with pytest.raises(ValueError, match='LEAP_DAY'):
        holding_rate('2024-02-29', '2025-02-28')
    with pytest.raises(ValueError, match='SETTLEMENT_ORDER'):
        holding_rate('2025-01-08', '2025-01-08')


@pytest.mark.parametrize('defect,code', [('declaration', 'SYNTHETIC_DECLARATION_REQUIRED'), ('target', 'TARGET_BINDING'),
                                      ('event', 'FILL_BINDING'), ('collection_date', 'COLLECTION_DATE_UNSUPPORTED'),
                                      ('collection_amount', 'COLLECTION_ID_OR_AMOUNT'), ('collection_duplicate', 'COLLECTION_ID_OR_AMOUNT')])
def test_rejections(defect, code):
    target, report = scenario()
    declaration = copy.deepcopy(DECLARATION)
    result = audit_cash_dividend(target, report, declaration)
    receipts = []
    if defect == 'declaration': declaration['synthetic'] = False
    if defect == 'target': target['account']['cash_cny'] = '12001.00'
    if defect == 'event': report['ledger'][1]['event_id'] = 'forged'
    if defect.startswith('collection'):
        receipts = [collection(result['assessments'][0])]
        if defect == 'collection_date': receipts[0]['date'] = '2025-01-07'
        if defect == 'collection_amount': receipts[0]['amount_cents'] = 39999
        if defect == 'collection_duplicate': receipts *= 2
    with pytest.raises(ValueError, match='^DIVIDEND_TAX_' + code + '$'):
        audit_cash_dividend(target, report, declaration, receipts)


def test_existing_engine_prewithholding_is_rejected_without_double_tax():
    target, report = scenario(withholding='0.2')
    assert next(e for e in report['ledger'] if e['event_type'] == 'ACTION_EX_CASH')['withholding_cents'] == 40000
    with pytest.raises(ValueError, match='WITHOUT_PREWITHHOLDING_REQUIRED'):
        audit_cash_dividend(target, report, DECLARATION)


def test_actual_fractional_cent_tax_rejected_and_unknown_collection_not_invented():
    target, report = scenario(partial=True, cash_per_share='0.0001')
    with pytest.raises(ValueError, match='UNVERIFIED_ROUNDING_OR_AMOUNT'):
        audit_cash_dividend(target, report, DECLARATION)
    target, report = scenario(exit=False)
    with pytest.raises(ValueError, match='COLLECTION_ID_OR_AMOUNT'):
        audit_cash_dividend(target, report, DECLARATION, [collection({'assessment_id': 'not-assessed', 'tax_cents': 1})])


def rehash_events(target, report):
    """Adversary may recompute checksums; contradictions must still be rejected."""
    mapping = {}
    for i, event in enumerate(report['ledger']):
        old = event.pop('event_id')
        event['event_id'] = 'pe_' + digest({'target': target['portfolio_id'], 'sequence': i, **event})[:24]
        mapping[old] = event['event_id']
    for fill in report['fills']:
        fill['ledger_event_id'] = mapping[fill['ledger_event_id']]
        fill['fill_id'] = 'fill_' + fill['ledger_event_id']


@pytest.mark.parametrize('day', ['2025-01-08', '2026-01-05'])
def test_rehashed_sale_date_cannot_change_tax_period_or_escape_report(day):
    target, report = scenario()
    sale = next(e for e in report['ledger'] if e['event_type'] == 'SIMULATED_FILL' and e['quantity_delta'] < 0)
    sale['date'] = day
    rehash_events(target, report)
    with pytest.raises(ValueError, match='EVENT_CHECKPOINT_DATE_BINDING'):
        audit_cash_dividend(target, report, DECLARATION)


def test_rehashed_target_cash_must_match_actual_ledger_initial_cash():
    target, report = scenario()
    target['account']['cash_cny'] = '12001.00'
    target['input_hashes']['account'] = digest(target['account'])
    target.pop('portfolio_id')
    for order in target['orders']: order.pop('order_id')
    target['portfolio_id'] = 'target_' + digest(target)[:24]
    for i, order in enumerate(target['orders']): order['order_id'] = target['portfolio_id'] + f'_order_{i+1}'
    report['target_id'] = target['portfolio_id']
    report['input_hashes'] = copy.deepcopy(target['input_hashes'])
    rehash_events(target, report)
    with pytest.raises(ValueError, match='INITIAL_CASH_BINDING'):
        audit_cash_dividend(target, report, DECLARATION)


def test_consistent_daily_net_still_rejects_unsupported_two_way_settlement():
    target, report = scenario()
    index = next(i for i, e in enumerate(report['ledger']) if e['event_type'] == 'SIMULATED_FILL' and e['quantity_delta'] < 0)
    sell = report['ledger'][index]
    buy = copy.deepcopy(sell)
    buy.update(event_id='temporary-buy', quantity_delta=200, cash_delta_cents=-200000, cash_delta_cny='-2000.00')
    extra_sell = copy.deepcopy(sell)
    extra_sell.update(event_id='temporary-sell', quantity_delta=-200, cash_delta_cents=200000, cash_delta_cny='2000.00')
    report['ledger'][index+1:index+1] = [buy, extra_sell]
    for point in report['valuation_checkpoints']:
        if point['ledger_event_count'] > index: point['ledger_event_count'] += 2
    fill = report['fills'][-1]
    report['fills'].extend([{**copy.deepcopy(fill), 'ledger_event_id': 'temporary-buy', 'side': 'BUY', 'quantity': 200, 'notional_cny': '2000.00'},
                            {**copy.deepcopy(fill), 'ledger_event_id': 'temporary-sell', 'quantity': 200, 'notional_cny': '2000.00'}])
    rehash_events(target, report)
    with pytest.raises(ValueError, match='SAME_DAY_TWO_WAY_SETTLEMENT_UNSUPPORTED'):
        audit_cash_dividend(target, report, DECLARATION)


def test_two_recorded_acquisition_lots_are_consumed_in_fifo_order():
    target, report = scenario(partial=True, after_record_buy=True, record_date='2025-01-06', ex_date='2025-01-07')
    result = audit_cash_dividend(target, report, DECLARATION)
    assert result['entitlement_quantity'] == 1000
    assert [(a['acquired_date'], a['quantity']) for a in result['assessments']] == [
        ('2025-01-03', 300), ('2025-01-03', 300), ('2025-01-06', 300), ('2025-01-06', 100)]
    assert sum(a['tax_cents'] for a in result['assessments']) == 40000


@pytest.mark.parametrize('sold,expected', [('2025-02-03', 40000), ('2025-02-04', 20000)])
def test_actual_engine_crosses_natural_month_with_self_authored_calendar(sold, expected):
    args, actions, flows = setup()
    args[2]['cash_cny'] = '12000.00'
    for key in ('commission_rate_buy', 'commission_rate_sell', 'min_commission_cny_buy', 'min_commission_cny_sell', 'stamp_rate_sell'):
        args[5]['rules'][0][key] = '0'
    args[1]['valid_until'] = sold + 'T16:00:00+08:00'
    args[5]['rules'][0]['effective_to'] = (date.fromisoformat(sold) + timedelta(days=1)).isoformat()
    args[4]['coverage_end'] = flows['coverage_end'] = actions['coverage'][0]['coverage_end'] = sold
    actions['actions'] = actions['actions'][:1]
    actions['actions'][0]['pay_date'] = '2025-01-06'
    sessions = ['2025-01-02', '2025-01-03', '2025-01-06', sold]
    args[4]['calendar'] = []
    for i in range((date.fromisoformat(sold)-date(2025, 1, 2)).days+1):
        day = (date(2025, 1, 2)+timedelta(days=i)).isoformat()
        for exchange in ('SH', 'SZ'):
            args[4]['calendar'].append({'exchange': exchange, 'date': day, 'is_open': day in sessions,
                                        'available_at': '2025-01-01T00:00:00+08:00', 'reason': 'SELF_AUTHORED_NOT_EXCHANGE_CALENDAR'})
    row = args[3][0]
    args[3] = [{**row, 'date': d, 'available_at': d+'T15:05:00+08:00', 'open': '12' if d < '2025-01-06' else '10',
                'close': '12' if d < '2025-01-06' else '10', 'high': '13', 'low': '9', 'limit_up_price': '15', 'limit_down_price': '8',
                'company_action': 'DIVIDEND' if d == '2025-01-06' else 'NONE', 'price_type': 'raw'} for d in sessions]
    target = build_target(*args, action_version=actions, flow_version=flows)
    report = simulate_target(target, args[3], args[4], args[5], sold, action_version=actions, flow_version=flows,
                             exit_policy={'id': 'boundary', 'version': 1, 'kind': 'MAX_HOLDING_SESSIONS', 'max_holding_sessions': 2})
    assert report['fills'][-1]['date'] == sold
    audited = audit_cash_dividend(target, report, DECLARATION)
    assert audited['assessments'][0]['tax_cents'] == expected
    assert audited['timeline'][-1]['assumed_collected_tax_cny'] == '0.00'


def test_actual_cli_new_chinese_output_and_repeated_output_refused(tmp_path):
    target, report = scenario()
    source = tmp_path/'自编合成输入.json'
    output = tmp_path/'分红核验.json'
    source.write_text(json.dumps({'target': target, 'report': report, 'declaration': DECLARATION}), encoding='utf-8')
    command = [sys.executable, 'scripts/audit-synthetic-dividend-tax.py', '--input', str(source), '--output', str(output)]
    ran = subprocess.run(command, capture_output=True, text=True)
    assert ran.returncode == 0, ran.stdout + ran.stderr
    result = json.loads(output.read_text())
    assert result['gross_dividend_cny'] == '2000.00'
    before = output.read_bytes()
    again = subprocess.run(command, capture_output=True, text=True)
    assert again.returncode == 2 and json.loads(again.stdout)['error_code'] == 'OUTPUT_EXISTS'
    assert output.read_bytes() == before
    assert json.loads(source.read_text())['report'] == report
