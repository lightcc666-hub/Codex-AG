"""Independent CONT47 public-interface journeys; integer goldens are not product output.

Frozen source: docs/continuation/cont47/review/GOLDENS.json. Synthetic local simulation
only. No test invokes production fee/reducer helpers to derive expected money.
"""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from decimal import Decimal
import hashlib
import json
import sqlite3
import threading
import uuid

import pytest
from fastapi.testclient import TestClient

SYMBOL = 'SH.600000'
DAYS = ['2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08', '2026-01-09', '2026-01-12', '2026-01-13', '2026-01-14']
EVIDENCE = hashlib.sha256(b'CONT47 independent explicitly synthetic evidence').hexdigest()


def get(client, path):
    response = client.get('/api/v1'+path)
    assert response.status_code == 200, response.text
    return response.json()


def post(client, path, body, *, status=None, headers=None):
    response = client.post('/api/v1'+path, json=body,
                           headers={'Idempotency-Key': str(uuid.uuid4()), **(headers or {})})
    if status is None:
        assert response.status_code < 300, response.text
    else:
        assert response.status_code == status, response.text
    return response.json()


def events(client, account):
    return get(client, f'/accounts/{account}/events')['items']


def command(client, account, **body):
    return {'business_key': str(uuid.uuid4()), 'expected_head_sha256': events(client, account)[-1]['event_hash'], **body}


def write(client, account, suffix, body, **options):
    return post(client, f'/accounts/{account}/'+suffix, command(client, account, **body), **options)


def state(client, account):
    return get(client, f'/accounts/{account}/lifecycle')


def position(client, account):
    values = state(client, account)['positions']
    assert len(values) == 1
    assert values[0]['symbol'] == SYMBOL
    return values[0]


def setup(client, *, cash='20000.00', transfer=True):
    account = post(client, '/accounts', {'name': '独立合成账户黄金', 'initial_cash': cash})['id']
    write(client, account, 'lifecycle-protocol', {'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR',
          'session_dates': DAYS, 'calendar_label': '独立声明的合成会话，非交易所日历', 'synthetic': True})
    lot = None
    if transfer:
        lot = write(client, account, 'initial-transfers', {'symbol': SYMBOL, 'quantity': 1000,
              'trade_cost_cny': '10000.00', 'reference_cost_cny': '10000.00', 'acquired_session': DAYS[0],
              'sellable_from_session': DAYS[1], 'source_evidence_sha256': EVIDENCE, 'reason': '有来源初始转入，非伪造成交'})['lot_id']
    return account, lot


def order(client, account, qty, *, side='SELL', price='9.00', day=DAYS[1], key=None, status=None):
    return post(client, f'/accounts/{account}/orders', {'symbol': SYMBOL, 'side': side, 'quantity': qty,
                'price': price, 'trade_date': day, 'client_order_id': key or str(uuid.uuid4()), 'reason': '独立合成本地模拟订单'}, status=status)


def dispatch(client, account, identifier, outcome='ACK'):
    return post(client, f'/orders/{identifier}/simulator-dispatch', command(client, account, outcome=outcome))


def fill(client, identifier, qty, *, price='9.00', day=DAYS[1], key=None):
    return post(client, f'/orders/{identifier}/fills', {'execution_id': key or str(uuid.uuid4()),
                'quantity': qty, 'price': price, 'trade_date': day})


def compensation_body(lot, delta='-11000.00'):
    return {'lot_id': lot, 'delta_reference_cost_cny': delta, 'source_evidence_sha256': EVIDENCE,
            'reason': '独立证据支持签名参考调整，交易事实不改', 'approval_confirmed': True}


def month(client, account, *, day=DAYS[1], price='9.00', stale=False):
    prices = [] if price is None else [{'symbol': SYMBOL, 'price_cny': price, 'valuation_time': day+'T15:00:00+08:00',
                                       'status': 'STALE' if stale else 'DECLARED_CURRENT'}]
    return write(client, account, 'monthly-reports', {'month': day[:7], 'as_of': day, 'valuations': prices,
            'source_evidence_sha256': EVIDENCE, 'synthetic': True})


def test_j1_transfer_fifo_partial_fill_cancel_confirmation_and_nav(client):
    account, lot = setup(client)
    assert position(client, account)['lots'][0]['fill_id'] is None
    assert not any(e['event_type'] == 'FILL' for e in events(client, account))
    buy = order(client, account, 500, side='BUY', price='10.00')
    assert buy['status'] == 'SUBMIT_PENDING'
    dispatch(client, account, buy['id']); fill(client, buy['id'], 500, price='10.00')
    assert state(client, account)['cash'] == '14995.00'
    sell = order(client, account, 700)
    before = events(client, account)
    post(client, f'/accounts/{account}/orders', {'symbol': SYMBOL, 'side': 'SELL', 'quantity': 400,
         'price': '9.00', 'trade_date': DAYS[1], 'client_order_id': 'cannot-overbook'}, status=409)
    assert events(client, account) == before
    dispatch(client, account, sell['id'])
    result = fill(client, sell['id'], 600, key='unique-600')
    assert result['fill']['commission'] == '5.00'
    assert result['fill']['stamp_tax'] == '2.70'
    assert result['fill']['realized_pnl'] == '-607.70'
    p = position(client, account)
    assert (p['quantity'], p['trade_cost_cny'], p['frozen_quantity'], p['sellable_quantity'], p['today_buy_quantity']) == (900, '9005.00', 100, 300, 500)
    assert state(client, account)['cash'] == '20387.30'
    before = events(client, account)
    assert fill(client, sell['id'], 600, key='unique-600')['duplicate'] is True
    assert events(client, account) == before
    post(client, '/orders/'+sell['id']+'/cancel', {})
    assert position(client, account)['frozen_quantity'] == 100
    post(client, '/orders/'+sell['id']+'/simulator-cancel-confirm', command(client, account))
    p = position(client, account)
    assert (p['frozen_quantity'], p['sellable_quantity']) == (0, 400)
    report = month(client, account)['snapshot']
    assert report['valuation']['market_value_cny'] == '8100.00'
    assert report['valuation']['net_asset_value_cny'] == '28487.30'
    assert Decimal('8100.00')-Decimal(p['trade_cost_cny']) == Decimal('-905.00')


def test_j1_concurrent_reservations_never_exceed_original_sellable(client):
    account, _ = setup(client)
    barrier = threading.Barrier(2)
    def reserve(qty):
        barrier.wait()
        return client.post(f'/api/v1/accounts/{account}/orders', json={'symbol': SYMBOL, 'side': 'SELL',
            'quantity': qty, 'price': '9.00', 'trade_date': DAYS[1], 'client_order_id': f'parallel-{qty}'},
            headers={'Idempotency-Key': str(uuid.uuid4())})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(reserve, (700, 400)))
    assert sorted(r.status_code for r in results) == [201, 409]
    accepted = next(r.json() for r in results if r.status_code == 201)
    assert position(client, account)['frozen_quantity'] == accepted['quantity']
    assert len(state(client, account)['orders']) == 1


def test_j2_negative_reference_cost_exact_idempotency_fifo_and_reversal(client):
    account, lot = setup(client)
    body = command(client, account, **compensation_body(lot))
    initial = state(client, account)
    saved = post(client, f'/accounts/{account}/reference-compensations', body)
    changed = state(client, account)
    assert (changed['cash'], position(client, account)['quantity'], position(client, account)['trade_cost_cny']) == (initial['cash'], 1000, '10000.00')
    assert changed['reference_cost_cny'] == '-1000.00'
    baseline = events(client, account)
    assert post(client, f'/accounts/{account}/reference-compensations', body) == saved
    assert events(client, account) == baseline
    altered = post(client, f'/accounts/{account}/reference-compensations', {**body, 'delta_reference_cost_cny': '-1.00'}, status=409)
    assert altered['error']['code'] == 'LIFECYCLE_IDEMPOTENCY_CONFLICT'
    stale = post(client, f'/accounts/{account}/reference-compensations', {**body, 'business_key': 'fresh-key-old-head'}, status=409)
    assert stale['error']['code'] == 'LIFECYCLE_HEAD_CHANGED'
    assert events(client, account) == baseline
    sell = order(client, account, 600); dispatch(client, account, sell['id'])
    result = fill(client, sell['id'], 600)
    assert result['fill']['realized_pnl'] == '-607.70'
    p = position(client, account)
    assert (p['quantity'], p['trade_cost_cny'], p['reference_cost_cny']) == (400, '4000.00', '-400.00')
    original = next(e for e in baseline if e['event_type'] == 'REFERENCE_COMPENSATION')
    before = events(client, account)
    write(client, account, 'reference-compensations', {**compensation_body(lot, '11000.00'), 'reverses_event_id': original['id']}, status=409)
    assert events(client, account) == before


@pytest.mark.parametrize('role', ['viewer', 'researcher', 'research_worker'])
def test_j2_non_owner_cannot_approve_reference_correction(client, app, role):
    account, lot = setup(client)
    before = state(client, account)
    post(client, f'/accounts/{account}/reference-compensations', command(client, account, **compensation_body(lot)),
         status=403, headers={'Authorization': 'Bearer '+app.state.tokens[role]})
    assert state(client, account) == before


def test_j2_same_head_compensation_race_one_fact_only(client):
    account, lot = setup(client); anchor = events(client, account)[-1]['event_hash']; barrier = threading.Barrier(2)
    def change(amount):
        body = {'business_key': 'race-'+amount, 'expected_head_sha256': anchor, **compensation_body(lot, amount)}
        barrier.wait()
        return client.post(f'/api/v1/accounts/{account}/reference-compensations', json=body, headers={'Idempotency-Key': str(uuid.uuid4())})
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(change, ('-1.00', '-2.00')))
    assert sorted(r.status_code for r in replies) == [201, 409]
    committed = next(r.json() for r in replies if r.status_code == 201)
    assert Decimal(state(client, account)['reference_cost_cny']) == Decimal('10000.00')+Decimal(committed['reference_delta_cny'])
    assert sum(e['event_type'] == 'REFERENCE_COMPENSATION' for e in events(client, account)) == 1


@pytest.mark.parametrize('partial_reverse', [False, True])
def test_j3_liability_confirmation_settlement_and_unsettled_reverse(client, partial_reverse):
    account, _ = setup(client, cash='1000.00', transfer=False)
    liability = write(client, account, 'liabilities', {'liability_key': 'expense-1', 'amount_cny': '100.00',
             'source_evidence_sha256': EVIDENCE, 'reason': '已确认模拟账户费用，非未知训练成本'})['liability_id']
    assert month(client, account, price=None)['snapshot']['valuation']['net_asset_value_cny'] == '900.00'
    amount = '40.00' if partial_reverse else '100.00'
    write(client, account, f'liabilities/{liability}/settlements', {'amount_cny': amount, 'reason': '实际模拟现金支付'})
    expected_cash = '960.00' if partial_reverse else '900.00'
    assert state(client, account)['cash'] == expected_cash
    assert month(client, account, price=None)['snapshot']['valuation']['net_asset_value_cny'] == '900.00'
    if partial_reverse:
        write(client, account, f'liabilities/{liability}/reversals', {'amount_cny': '60.00', 'reason': '仅冲销未付错误确认'})
        assert month(client, account, price=None)['snapshot']['valuation']['net_asset_value_cny'] == '960.00'
    assert state(client, account)['liabilities_cny'] == '0.00'
    before = events(client, account)
    write(client, account, f'liabilities/{liability}/reversals', {'amount_cny': '40.00', 'reason': '已支付金额不能通过冲销退款'}, status=409)
    assert state(client, account)['cash'] == expected_cash and events(client, account) == before


def test_j3_frozen_cash_is_inside_nav_and_protected_from_settlement(client):
    account, _ = setup(client, cash='1000.00', transfer=False)
    # Reserve before confirming a later-known expense: 100 * 9 + fee 5 = 905.
    order(client, account, 100, side='BUY', price='9.00')
    liability = write(client, account, 'liabilities', {'liability_key': 'expense-frozen', 'amount_cny': '100.00',
             'source_evidence_sha256': EVIDENCE, 'reason': '已有预约后确认真实已知费用'})['liability_id']
    before = state(client, account)
    assert before['frozen_cash'] == '905.00' and before['available_cash'] == '95.00'
    assert before['available_to_increase_risk_cny'] == '0.00'
    assert month(client, account, price=None)['snapshot']['valuation']['net_asset_value_cny'] == '900.00'
    head = events(client, account)
    rejected = write(client, account, f'liabilities/{liability}/settlements', {'amount_cny': '100.00', 'reason': '不能侵占预约现金'}, status=409)
    assert rejected['error']['code'] == 'INSUFFICIENT_CASH'
    assert state(client, account) == before and events(client, account) == head


def test_j3_prior_liability_protects_budget_against_new_buy_risk(client):
    account, _ = setup(client, cash='1000.00', transfer=False)
    write(client, account, 'liabilities', {'liability_key': 'expense-before-risk', 'amount_cny': '100.00',
          'source_evidence_sha256': EVIDENCE, 'reason': '新增风险前已确认费用事实'})
    before = state(client, account); head = events(client, account)
    assert before['available_cash'] == '1000.00'
    assert before['available_to_increase_risk_cny'] == '900.00'
    rejected = order(client, account, 100, side='BUY', price='9.00', status=409)
    assert rejected['error']['code'] == 'LIFECYCLE_LIABILITY_CASH_PROTECTED'
    assert state(client, account) == before and events(client, account) == head
    assert before['frozen_cash'] == '0.00' and before['orders'] == []


def action(client, account, kind, key, **extra):
    return write(client, account, 'corporate-actions', {'action_key': key, 'symbol': SYMBOL, 'kind': kind,
            'record_session': DAYS[1], 'credit_session': DAYS[3], 'source_evidence_sha256': EVIDENCE,
            'reason': '独立人工声明合成权益证据', **extra})['action_id']


def test_j6_beneficiary_rights_survive_sales_credit_once_and_zero_cost_lot(client):
    account, _ = setup(client)
    bonus = action(client, account, 'BONUS_SHARES', 'bonus20', share_quantity=20)
    cash_action = action(client, account, 'CASH_DIVIDEND', 'div100', gross_cash_cny='100.00', tax_cny='20.00')
    s = state(client, account)
    assert (s['receivables_cny'], s['liabilities_cny'], s['unsettled_positions'][0]['quantity']) == ('100.00', '20.00', 20)
    assert month(client, account)['snapshot']['valuation']['net_asset_value_cny'] == '29260.00'
    before = events(client, account)
    write(client, account, f'corporate-actions/{bonus}/credits', {'session': DAYS[2], 'reason': '未到交付会话不可发股'}, status=409)
    assert events(client, account) == before
    realized = []
    for qty, expected in ((600, '-607.70'), (400, '-406.80')):
        sell = order(client, account, qty); dispatch(client, account, sell['id'])
        result = fill(client, sell['id'], qty); realized.append(Decimal(result['fill']['realized_pnl']))
        assert result['fill']['realized_pnl'] == expected
    s = state(client, account)
    assert s['positions'] == [] and s['unsettled_positions'][0]['quantity'] == 20
    assert s['cash'] == '28985.50'
    assert month(client, account)['snapshot']['valuation']['net_asset_value_cny'] == '29245.50'
    write(client, account, f'corporate-actions/{cash_action}/credits', {'session': DAYS[3], 'reason': '只支付一次税后红利'})
    assert (state(client, account)['cash'], state(client, account)['liabilities_cny']) == ('29065.50', '0.00')
    credit_body = command(client, account, session=DAYS[3], reason='交付原登记受益股份')
    result = post(client, f'/accounts/{account}/corporate-actions/{bonus}/credits', credit_body)
    before = events(client, account)
    assert post(client, f'/accounts/{account}/corporate-actions/{bonus}/credits', credit_body) == result
    assert events(client, account) == before
    p = position(client, account)
    assert (p['quantity'], p['trade_cost_cny'], p['reference_cost_cny'], p['lots'][0]['fill_id']) == (20, '0.00', '0.00', None)
    sell = order(client, account, 20, day=DAYS[3]); dispatch(client, account, sell['id'])
    result = fill(client, sell['id'], 20, day=DAYS[3]); realized.append(Decimal(result['fill']['realized_pnl']))
    assert result['fill']['commission'] == '5.00' and result['fill']['stamp_tax'] == '0.09'
    assert result['fill']['realized_pnl'] == '174.91'
    assert state(client, account)['cash'] == '29240.41' and state(client, account)['positions'] == []
    assert sum(realized) == Decimal('-839.59')
    assert sum(realized)+Decimal('80.00') == Decimal('-759.59')


def test_j7_unknown_retains_reservation_stop_allows_existing_fill_and_cancel(client):
    account, _ = setup(client); sell = order(client, account, 700)
    dispatch(client, account, sell['id'], 'ACK_LOST')
    s = state(client, account)
    assert s['orders'][0]['status'] == 'UNKNOWN' and position(client, account)['frozen_quantity'] == 700
    assert len(s['orders']) == 1
    stopped = post(client, '/runtime-controls/stop', {'reason': '独立模拟STOP，保留已有事实'})
    before = events(client, account)
    order(client, account, 100, status=409)
    assert events(client, account) == before
    result = fill(client, sell['id'], 600, key='after-stop-unique')
    assert result['fill']['realized_pnl'] == '-607.70'
    post(client, '/orders/'+sell['id']+'/cancel', {})
    assert position(client, account)['frozen_quantity'] == 100
    post(client, '/orders/'+sell['id']+'/simulator-cancel-confirm', command(client, account))
    assert position(client, account)['frozen_quantity'] == 0
    assert get(client, '/runtime-controls')['stopped']
    assert len(state(client, account)['orders']) == 1


def test_j8_immutable_monthly_observation_offline_history_and_consistent_restore(client, app, tmp_path, monkeypatch):
    account, lot = setup(client)
    write(client, account, 'reference-compensations', compensation_body(lot))
    write(client, account, 'liabilities', {'liability_key': 'restore-L', 'amount_cny': '100.00', 'source_evidence_sha256': EVIDENCE, 'reason': '备份恢复负债证据'})
    submitted = order(client, account, 300)
    dispatch(client, account, submitted['id'], 'ACK_LOST')
    write(client, account, 'corporate-actions', {'action_key': 'restore-bonus', 'kind': 'BONUS_SHARES',
          'symbol': SYMBOL, 'share_quantity': 20, 'record_session': DAYS[1], 'credit_session': DAYS[3],
          'source_evidence_sha256': EVIDENCE, 'reason': '恢复待交付权益事实'})
    pending = write(client, account, 'exit-intents', intent_input(blocked='HALTED'))['intent']
    assert pending['remaining_qty'] >= 1000
    saved = month(client, account)
    assert saved['snapshot']['period']['monthly_return'] is None
    assert saved['snapshot']['period']['daily_return_series_complete'] is False
    observed = post(client, f'/accounts/{account}/monthly-reports/{saved["id"]}/observations', {
        'business_key': 'monthly-observation', 'expected_observation_head': '', 'report_sha256': saved['expected_sha256'],
        'outcome': 'NEEDS_REVIEW', 'notes': '仅观察未知及在途事实，不产生批准'})
    assert observed['live_authorized'] is False
    bundle = get(client, f'/accounts/{account}/lifecycle/bundle')
    history = get(client, f'/accounts/{account}/monthly-history/bundle')
    from apps.api.platform import create_backup, restore_backup
    backup = create_backup(app.state.var_dir)
    restored = tmp_path/'independently-restored'
    restore_backup(app.state.var_dir/'backups'/backup['id'], restored)
    from apps.api.main import create_app
    restored_app = create_app(restored)
    with TestClient(restored_app) as reopened:
        reopened.headers['Authorization'] = 'Bearer '+restored_app.state.tokens['owner']
        assert get(reopened, f'/accounts/{account}/lifecycle/bundle') == bundle
        assert get(reopened, f'/accounts/{account}/monthly-history/bundle') == history
        assert get(reopened, f'/accounts/{account}/monthly-reports/{saved["id"]}')['expected_sha256'] == saved['expected_sha256']
        assert get(reopened, f'/accounts/{account}/monthly-observations')['observation_head'] == observed['observation_head']
    write(client, account, 'reference-compensations', compensation_body(lot, '1.00'))
    historical = get(client, f'/accounts/{account}/monthly-reports/{saved["id"]}')
    assert historical['snapshot'] == saved['snapshot'] and historical['expected_sha256'] == saved['expected_sha256']
    from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
    from apps.api.ledger_monthly_reports import verify_monthly_report, verify_monthly_history
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', lambda *a, **k: (_ for _ in ()).throw(AssertionError('Offline verifier opened database')))
        checked = verify_lifecycle_bundle(bundle['snapshot'], bundle['expected_sha256'])
        monthly = verify_monthly_report(saved['snapshot'], saved['expected_sha256'])
        full = verify_monthly_history(history['snapshot'], history['expected_sha256'])
        assert full['status'] == 'VERIFIED_HISTORICAL_ACCOUNT_MONTH_HISTORY' and full['observations'] == 1
    assert checked['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    assert monthly['status'] == 'VERIFIED_HISTORICAL_ACCOUNT_REPORT' and monthly['live_authorized'] is False
    from fastapi import HTTPException
    changed = deepcopy(bundle['snapshot']); changed['account']['liabilities_cny'] = '0.00'
    with pytest.raises(HTTPException): verify_lifecycle_bundle(changed, bundle['expected_sha256'])


def intent_input(*, day=DAYS[1], blocked=None, price='9.00'):
    return {'symbol': SYMBOL, 'session': day, 'trigger_time': day+'T14:55:00+08:00',
            'reference_price_cny': price, 'quote_time': day+'T15:00:00+08:00', 'blocking_reason': blocked,
            'reasons': [{'reason_id': 'strategy', 'category': 'STRATEGY_EXIT', 'policy_version': 'fixed-strategy-v1', 'desired_qty': 1000, 'reason': '固定全部退出'},
                        {'reason_id': 'risk', 'category': 'FORCED_RISK', 'policy_version': 'fixed-risk-v1', 'desired_qty': 700, 'reason': '固定风险减仓'}]}


def reeval(client, account, identifier, *, day=DAYS[1], price='9.00', blocked=None):
    return write(client, account, f'pending-exits/{identifier}/reevaluations', {'session': day,
           'reference_price_cny': price, 'quote_time': day+'T15:00:00+08:00', 'blocking_reason': blocked})['intent']


def test_j4_multiple_causes_existing_reservation_and_opposite_buy(client):
    account, _ = setup(client)
    previous = order(client, account, 300)
    body = command(client, account, **intent_input())
    result = post(client, f'/accounts/{account}/exit-intents', body)
    intent = result['intent']
    assert intent['desired_qty'] == 1000
    assert [r['reason_id'] for r in intent['payload']['reasons']] == ['risk', 'strategy']
    new = intent['payload']['order_ids']
    assert len(new) == 1
    all_orders = state(client, account)['orders']
    assert {o['id']: o['quantity'] for o in all_orders} == {previous['id']: 300, new[0]: 700}
    before = events(client, account)
    assert post(client, f'/accounts/{account}/exit-intents', body) == result
    assert events(client, account) == before
    order(client, account, 100, side='BUY', status=409)
    assert events(client, account) == before
    dispatch(client, account, new[0]); fill(client, new[0], 600)
    updated = reeval(client, account, intent['id'])
    assert updated['remaining_qty'] == 400
    assert len(state(client, account)['orders']) == 2
    assert position(client, account)['frozen_quantity'] == 400
    for _ in range(2):
        repeated = reeval(client, account, intent['id'])
        assert repeated['remaining_qty'] == 400 and repeated['waiting_sessions'] == 0
        assert len(state(client, account)['orders']) == 2


def test_j5_limit_down_halted_wait_sessions_stale_loss_and_current_price_restart(client):
    account, _ = setup(client)
    first = write(client, account, 'exit-intents', intent_input(day=DAYS[0], blocked='LIMIT_DOWN', price='10.00'))['intent']
    assert first['waiting_sessions'] == 0 and first['remaining_qty'] == 1000
    for index, price, blocking in [(1, '9.00', 'LIMIT_DOWN'), (2, '8.10', 'LIMIT_DOWN'), (3, '8.10', 'HALTED'), (4, '8.10', 'HALTED')]:
        current = reeval(client, account, first['id'], day=DAYS[index], price=price, blocked=blocking)
        assert current['waiting_sessions'] == index and current['remaining_qty'] == 1000
        assert current['first_trigger_time'] == first['first_trigger_time']
        assert current['payload']['reference_price_cny'] == '10.00'
        assert current['payload']['last_blocking_reason'] == blocking
        assert state(client, account)['orders'] == []
    again = reeval(client, account, first['id'], day=DAYS[4], price='8.10', blocked='HALTED')
    assert again['waiting_sessions'] == 4
    valuation = month(client, account, day=DAYS[4], price='8.10', stale=True)['snapshot']['valuation']
    assert valuation['market_value_cny'] == '8100.00'
    assert valuation['net_asset_value_cny'] == '28100.00'
    assert valuation['qualified_net_asset_value_cny'] is None
    assert valuation['valuation_status'] == 'STALE_ESTIMATE_ONLY'
    assert valuation['stale_symbols'] == [SYMBOL]
    before = events(client, account)
    write(client, account, f'pending-exits/{first["id"]}/reevaluations', {'session': '2026-01-10',
          'reference_price_cny': '8.10', 'quote_time': '2026-01-10T15:00:00+08:00', 'blocking_reason': 'HALTED'}, status=409)
    assert events(client, account) == before
    resumed = reeval(client, account, first['id'], day=DAYS[5], price='8.00')
    assert resumed['waiting_sessions'] == 5 and resumed['remaining_qty'] == 1000
    sell = state(client, account)['orders'][0]
    assert (sell['price'], sell['quantity']) == ('8.00', 1000)
    assert not any(e['event_type'] == 'FILL' for e in events(client, account))
    assert resumed['first_trigger_time'] == first['first_trigger_time']


def test_j6_pending_exit_not_completed_with_bonus_rights_then_only_new_twenty(client):
    account, _ = setup(client)
    bonus = action(client, account, 'BONUS_SHARES', 'pending-bonus20', share_quantity=20)
    intent = write(client, account, 'exit-intents', intent_input())['intent']
    first_order = intent['payload']['order_ids'][0]
    dispatch(client, account, first_order); fill(client, first_order, 1000)
    current = get(client, f'/accounts/{account}/pending-exits')['items'][0]
    assert current['remaining_qty'] == 0 and current['status'] == 'PENDING'
    assert state(client, account)['unsettled_positions'][0]['quantity'] == 20
    reeval(client, account, intent['id'])
    assert len(state(client, account)['orders']) == 1
    write(client, account, f'corporate-actions/{bonus}/credits', {'session': DAYS[3], 'reason': '原受益股份如实交付'})
    current = reeval(client, account, intent['id'], day=DAYS[3])
    assert current['remaining_qty'] == 20 and current['first_trigger_time'] == intent['first_trigger_time']
    orders = state(client, account)['orders']
    second = next(o for o in orders if o['id'] != first_order)
    assert second['quantity'] == 20 and len(orders) == 2
    reeval(client, account, intent['id'], day=DAYS[3])
    assert len(state(client, account)['orders']) == 2
    dispatch(client, account, second['id']); fill(client, second['id'], 20, day=DAYS[3])
    final = get(client, f'/accounts/{account}/pending-exits')['items'][0]
    assert final['status'] == 'COMPLETED' and final['remaining_qty'] == 0


@pytest.mark.parametrize('stage', ['BEFORE_COMMIT', 'AFTER_COMMIT'])
def test_j7_real_process_death_preserves_atomicity_and_original_business_identity(client, app, tmp_path, stage):
    """A genuinely exiting child exercises SQLite rollback/recovery; no mock success."""
    import subprocess
    import sys
    from pathlib import Path
    account, lot = setup(client)
    body = command(client, account, **compensation_body(lot, '-1.00'))
    before = events(client, account)
    code = r'''
import json,os,sys
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import ledger_lifecycle as lifecycle
from apps.api.core import after_commit
var=Path(sys.argv[1]);account=sys.argv[2];stage=sys.argv[3];body=json.loads(sys.stdin.read())
app=create_app(var);original=lifecycle._finish

def interrupted(c,account_id,command,operation,response):
    result=original(c,account_id,command,operation,response)
    if operation=='REFERENCE_COMPENSATION':
        if stage=='BEFORE_COMMIT':os._exit(72)
        after_commit(var,lambda:os._exit(73),name='ledger_shadow.sqlite')
    return result
lifecycle._finish=interrupted
with TestClient(app) as client:
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    client.post('/api/v1/accounts/'+account+'/reference-compensations',json=body,headers={'Idempotency-Key':'abrupt-child-command'})
raise AssertionError('Injected process exit was not reached')
'''
    result = subprocess.run([sys.executable, '-c', code, str(app.state.var_dir), account, stage],
                            input=json.dumps(body), capture_output=True, text=True, timeout=30, cwd=Path(__file__).resolve().parents[1])
    (tmp_path/('actual-crash-'+stage+'.log')).write_text(result.stdout+result.stderr)
    assert result.returncode == (72 if stage == 'BEFORE_COMMIT' else 73), result.stderr
    after = events(client, account)
    assert len(after) == len(before)+(stage == 'AFTER_COMMIT')
    expected = '10000.00' if stage == 'BEFORE_COMMIT' else '9999.00'
    assert state(client, account)['reference_cost_cny'] == expected
    recovered = post(client, f'/accounts/{account}/reference-compensations', body)
    assert recovered['reference_delta_cny'] == '-1.00'
    assert state(client, account)['reference_cost_cny'] == '9999.00'
    assert len(events(client, account)) == len(before)+1
    assert post(client, f'/accounts/{account}/reference-compensations', body) == recovered
    assert len(events(client, account)) == len(before)+1


CHAIN_DAYS = ['2026-01-30', '2026-02-02', '2026-02-03', '2026-02-04', '2026-03-02']


def chain_setup(client):
    account = post(client, '/accounts', {'name': '独立有限合成月度链', 'initial_cash': '1000.00'})['id']
    write(client, account, 'lifecycle-protocol', {'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR',
          'session_dates': CHAIN_DAYS, 'calendar_label': '仅五个声明会话，非真实交易所完整月', 'synthetic': True})
    chain_transfer(client, account)
    return account


def chain_transfer(client, account):
    return write(client, account, 'initial-transfers', {'symbol': SYMBOL, 'quantity': 100,
          'trade_cost_cny': '1000.00', 'reference_cost_cny': '1000.00', 'acquired_session': CHAIN_DAYS[0],
          'sellable_from_session': CHAIN_DAYS[0], 'source_evidence_sha256': EVIDENCE, 'reason': '明确外部来源合成转入'})


def chain_report(client, account, index, price, previous=None, *, stale=False, status=None):
    day = CHAIN_DAYS[index]
    return write(client, account, 'monthly-reports', {'month': day[:7], 'as_of': day,
        'valuations': [] if price is None else [{'symbol': SYMBOL, 'price_cny': price,
          'valuation_time': day+'T15:00:00+08:00', 'status': 'STALE' if stale else 'DECLARED_CURRENT'}],
        'previous_report_id': previous['id'] if previous else None,
        'source_evidence_sha256': EVIDENCE, 'synthetic': True}, status=status)


def test_j8_declared_month_chain_compounds_and_rejects_rehashed_semantic_forgery(client):
    account = chain_setup(client); previous = None
    for index, (price, nav) in enumerate(zip(['10.00', '12.00', '9.80', '9.80'], ['2000.00', '2200.00', '1980.00', '1980.00'])):
        previous = chain_report(client, account, index, price, previous)
        assert previous['snapshot']['valuation']['qualified_net_asset_value_cny'] == nav
    period = previous['snapshot']['period']
    assert period['completeness'] == 'COMPLETE_DECLARED_MONTH'
    assert period['daily_return_series_complete'] is True
    assert Decimal(period['monthly_return']) == Decimal('-0.01')
    assert Decimal(period['maximum_drawdown']) == Decimal('0.10')
    assert [Decimal(v['net_return']) for v in period['daily_returns']] == [Decimal('.1'), Decimal('-.1'), Decimal('0')]
    changed = deepcopy(previous['snapshot']); changed['period']['monthly_return'] = '0.010000000000'
    anchor = hashlib.sha256(json.dumps(changed, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    rejected = post(client, '/accounts/monthly-reports/verify', {'snapshot': changed, 'expected_sha256': anchor}, status=409)
    assert rejected['error']['code'] == 'LEDGER_REPORT_PERIOD_MISMATCH'


@pytest.mark.parametrize('fault', ['STALE', 'MISSING', 'EXTERNAL_BACKDATED'])
def test_j8_month_chain_does_not_hide_missing_stale_or_backdated_external_flow(client, fault):
    account = chain_setup(client)
    first = chain_report(client, account, 0, '10.00')
    second = chain_report(client, account, 1, '12.00', first)
    if fault == 'EXTERNAL_BACKDATED': chain_transfer(client, account)
    third = chain_report(client, account, 2, None if fault == 'MISSING' else '9.80', second, stale=fault == 'STALE')
    final = chain_report(client, account, 3, '9.80', third)
    assert final['snapshot']['period']['monthly_return'] is None
    assert final['snapshot']['period']['return_status'] == 'UNKNOWN'
    expected = 'EXTERNAL_FLOW_VALUATION_REQUIRED' if fault == 'EXTERNAL_BACKDATED' else 'VALUATION_UNKNOWN_OR_STALE'
    assert expected in final['snapshot']['period']['unknown_reasons']
    if fault != 'EXTERNAL_BACKDATED': assert third['snapshot']['valuation']['qualified_net_asset_value_cny'] is None
    if fault == 'STALE': assert third['snapshot']['valuation']['net_asset_value_cny'] == '1980.00'


def test_j8_month_chain_rejects_gap_and_same_day_predecessor(client):
    account = chain_setup(client); baseline = chain_report(client, account, 0, '10.00')
    for index in [0, 2]:
        rejected = chain_report(client, account, index, '9.80', baseline, status=409)
        assert rejected['error']['code'] == 'LEDGER_REPORT_SESSION_GAP'
