"""Public LOCAL_SIM flow goldens. Author tests; no real transfer evidence."""
import pytest
from test_portfolio_research import ok, post
from test_ledger_lifecycle import command, DAYS


@pytest.fixture
def account(client):
    aid = ok(client, '/accounts', {'name': 'cash flow golden', 'initial_cash': '1000.00'})['id']
    command(client, aid, '/accounts/'+aid+'/lifecycle-protocol', {
        'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR',
        'session_dates': DAYS, 'calendar_label': 'synthetic', 'synthetic': True})
    return aid


def body(client, aid, **changes):
    value = {'business_key': 'flow-1', 'expected_head_sha256': client.get('/api/v1/accounts/'+aid+'/lifecycle').json()['event_head_sha256'],
             'direction': 'DEPOSIT', 'amount_cny': '50.00', 'session': DAYS[0],
             'business_time': DAYS[0]+'T10:00:00+08:00', 'source_key': 'source-1',
             'source_evidence_sha256': 'a'*64, 'reason': 'declared synthetic capital', 'synthetic': True}
    return dict(value, **changes)


def flow(client, aid, payload):
    return post(client, '/accounts/'+aid+'/cash-flows', payload)


def test_deposit_withdraw_exact_cash_and_opening_unchanged(client, account):
    first = flow(client, account, body(client, account))
    assert first.status_code == 200, first.text
    assert first.json()['cash_after_cny'] == '1050.00'
    second = flow(client, account, body(client, account, business_key='flow-2', source_key='source-2', direction='WITHDRAWAL', amount_cny='44.00'))
    assert second.status_code == 200, second.text
    assert second.json()['cash_after_cny'] == '1006.00'
    state = client.get('/api/v1/accounts/'+account).json()
    assert state['initial_cash'] == '1000.00' and state['cash'] == '1006.00'


def test_same_request_idempotent_and_changed_request_conflicts(client, account):
    value = body(client, account)
    first = flow(client, account, value)
    assert first.status_code == 200, first.text
    assert flow(client, account, value).json() == first.json()
    assert flow(client, account, dict(value, amount_cny='51.00')).status_code == 409
    assert client.get('/api/v1/accounts/'+account).json()['cash'] == '1050.00'


def test_source_key_unique_across_direction(client, account):
    assert flow(client, account, body(client, account)).status_code == 200
    response = flow(client, account, body(client, account, business_key='different', direction='WITHDRAWAL'))
    assert response.status_code == 409 and 'CASH_FLOW_SOURCE_ALREADY_USED' in response.text


def test_stale_head_rejected(client, account):
    value = body(client, account)
    assert flow(client, account, value).status_code == 200
    assert flow(client, account, dict(value, business_key='later', source_key='later')).status_code == 409


def test_stop_blocks_new_flow_but_preserves_original_receipt(client, account):
    value = body(client, account)
    first = flow(client, account, value)
    assert first.status_code == 200
    ok(client, '/runtime-controls/stop', {'reason': 'cash flow STOP golden'})
    assert flow(client, account, value).json() == first.json()
    response = flow(client, account, body(client, account, business_key='new', source_key='new'))
    assert response.status_code == 409 and 'RUNTIME_STOPPED' in response.text


def test_confirmed_liability_protects_cash(client, account):
    command(client, account, '/accounts/'+account+'/liabilities', {
        'liability_key': 'expense', 'amount_cny': '100.00',
        'source_evidence_sha256': 'b'*64, 'reason': 'confirmed synthetic expense'})
    failed = flow(client, account, body(client, account, direction='WITHDRAWAL', amount_cny='900.01'))
    assert failed.status_code == 409 and 'CASH_FLOW_PROTECTED_CASH' in failed.text
    good = flow(client, account, body(client, account, direction='WITHDRAWAL', amount_cny='900.00'))
    assert good.status_code == 200 and good.json()['cash_after_cny'] == '100.00'


def test_business_time_cannot_regress(client, account):
    assert flow(client, account, body(client, account)).status_code == 200
    response = flow(client, account, body(client, account, business_key='later', source_key='later', business_time=DAYS[0]+'T09:59:59+08:00'))
    assert response.status_code == 409 and 'CASH_FLOW_TIME_REGRESSION' in response.text


def test_invalid_contract_is_not_cash(client, account):
    for changes in ({'synthetic': False}, {'amount_cny': '0.00'}, {'amount_cny': 1},
                    {'amount_cny': '-1.00'}, {'business_time': DAYS[0]+'T10:00:00'},
                    {'business_time': DAYS[1]+'T10:00:00+08:00'}, {'source_key': ' '}):
        response = flow(client, account, body(client, account, **changes))
        assert response.status_code == 422, response.text
    assert client.get('/api/v1/accounts/'+account).json()['cash'] == '1000.00'


def test_viewer_cannot_deposit(client, app, account):
    value = body(client, account)
    client.headers['Authorization'] = 'Bearer '+app.state.tokens['viewer']
    assert flow(client, account, value).status_code == 403


def test_flow_is_independently_replayable(client, account):
    assert flow(client, account, body(client, account)).status_code == 200
    response = client.get('/api/v1/accounts/'+account+'/lifecycle/replay')
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    assert response.json()['account']['cash'] == '1050.00'


def test_pending_buy_reservation_cannot_be_withdrawn(client, account):
    ok(client, '/accounts/'+account+'/orders', {'symbol': 'SH.600000', 'side': 'BUY',
       'quantity': 100, 'price': '5.00', 'trade_date': DAYS[0], 'client_order_id': 'frozen-buy'})
    failed = flow(client, account, body(client, account, direction='WITHDRAWAL', amount_cny='495.01'))
    assert failed.status_code == 409 and 'CASH_FLOW_PROTECTED_CASH' in failed.text
    good = flow(client, account, body(client, account, direction='WITHDRAWAL', amount_cny='495.00'))
    assert good.status_code == 200 and good.json()['cash_after_cny'] == '505.00'
    assert client.get('/api/v1/accounts/'+account).json()['frozen_cash'] == '505.00'


def test_unknown_order_blocks_even_small_withdrawal(client, account):
    order = ok(client, '/accounts/'+account+'/orders', {'symbol': 'SH.600000', 'side': 'BUY',
       'quantity': 100, 'price': '5.00', 'trade_date': DAYS[0], 'client_order_id': 'unknown-buy'})
    command(client, account, '/orders/'+order['id']+'/simulator-dispatch', {'outcome': 'ACK_LOST'})
    response = flow(client, account, body(client, account, direction='WITHDRAWAL', amount_cny='0.01'))
    assert response.status_code == 409
    assert ('CASH_FLOW_ACCOUNT_RESTRICTED' in response.text or 'CASH_FLOW_ORDER_UNKNOWN' in response.text)
    state = client.get('/api/v1/accounts/'+account).json()
    assert state['cash'] == '1000.00' and state['frozen_cash'] == '505.00'
