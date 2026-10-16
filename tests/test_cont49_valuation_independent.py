"""Independent hand-calculated goldens over real API ledger exports.

No direct SQL edits, mocked replay, source feeds or standalone service processes.
Execution is reserved for the root coordinator; this file was authored unrun.
"""
import copy
import pytest
from fastapi import HTTPException
from apps.api.ledger_account_valuation import derive_period_report
from test_portfolio_research import ok
from test_ledger_lifecycle import command, DAYS

SYMBOL = 'SH.600000'


def head(client, aid):
    response = client.get('/api/v1/accounts/'+aid+'/lifecycle')
    assert response.status_code == 200, response.text
    return response.json()['event_head_sha256']


def exported(client, aid):
    response = client.get('/api/v1/accounts/'+aid+'/lifecycle/bundle')
    assert response.status_code == 200, response.text
    return response.json()


def account(client):
    aid = ok(client, '/accounts', {'name': 'independent valuation golden', 'initial_cash': '100.00'})['id']
    command(client, aid, '/accounts/'+aid+'/lifecycle-protocol', {
        'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR',
        'session_dates': DAYS, 'calendar_label': 'independent synthetic', 'synthetic': True})
    return aid


def transfer(client, aid, day, quantity=100):
    command(client, aid, '/accounts/'+aid+'/initial-transfers', {
        'symbol': SYMBOL, 'quantity': quantity, 'trade_cost_cny': '50.00',
        'reference_cost_cny': '-20.00', 'acquired_session': day,
        'sellable_from_session': day, 'source_evidence_sha256': '1'*64,
        'reason': 'declared synthetic source, not market value'})


def point(kind, day, event_head, price, *, flow=None, clock='15:00:00'):
    stamp = day+'T'+clock+'+08:00'
    return {'kind': kind, 'session': day, 'business_time': stamp,
            'event_head_sha256': event_head, 'flow_event_id': flow,
            'valuations': [] if price is None else [{
                'symbol': SYMBOL, 'price_cny': price, 'valuation_time': stamp,
                'available_at': stamp, 'status': 'DECLARED_CURRENT',
                'source_evidence_sha256': '2'*64}]}


def cash_flow(client, aid, day, direction, amount, key):
    return command(client, aid, '/accounts/'+aid+'/cash-flows', {
        'direction': direction, 'amount_cny': amount, 'session': day,
        'business_time': day+'T10:00:00+08:00', 'source_key': key,
        'source_evidence_sha256': '3'*64, 'reason': 'independent synthetic capital',
        'synthetic': True})


@pytest.fixture
def priced_history(client):
    aid = account(client)
    transfer(client, aid, DAYS[0])
    initial = head(client, aid)
    deposit = cash_flow(client, aid, DAYS[1], 'DEPOSIT', '100.00', 'independent-in')
    withdrawal = cash_flow(client, aid, DAYS[2], 'WITHDRAWAL', '88.00', 'independent-out')
    points = [
        point('INITIAL', DAYS[0], initial, '1.00'),
        point('FLOW', DAYS[1], None, '1.20', flow=deposit['event_id'], clock='10:00:00'),
        point('SESSION_END', DAYS[1], deposit['event_head_sha256'], '1.20'),
        point('FLOW', DAYS[2], None, '0.88', flow=withdrawal['event_id'], clock='10:00:00'),
        point('SESSION_END', DAYS[2], withdrawal['event_head_sha256'], '0.88'),
        point('SESSION_END', DAYS[3], withdrawal['event_head_sha256'], '1.08'),
    ]
    return exported(client, aid), points


def test_real_export_stock_gain_loss_and_flows_match_independent_twr(priced_history):
    bundle, points = priced_history
    result = derive_period_report(bundle, points)
    calc = result['calculation']
    # NAV: 200 ->220; deposit100 ->320; next288; withdraw88 ->200; end220.
    # Factors 11/10,9/10,11/10; units 1.1,.99,1.089; max DD .1.
    assert calc['calculation_status'] == 'EXACT'
    assert calc['total_return'] == '0.089000000000'
    assert calc['maximum_drawdown'] == '0.100000000000'
    assert [r['return'] for r in calc['daily']] == ['0.100000000000', '-0.100000000000', '0.100000000000']
    assert [r['unit_nav'] for r in calc['daily']] == ['1.100000000000', '0.990000000000', '1.089000000000']
    assert calc['periods']['weekly'][0]['return'] == '0.089000000000'
    assert calc['periods']['monthly'][0]['return'] == '0.089000000000'
    assert calc['market_qualification'] == 'UNKNOWN'
    assert calc['promotion_approved'] is False


def test_in_kind_after_baseline_uses_market_value_not_cost(client):
    aid = account(client); baseline = head(client, aid)
    transfer(client, aid, DAYS[1], quantity=5)
    bundle = exported(client, aid)
    event = next(e for e in bundle['snapshot']['ledger_events'] if e['event_type'] == 'INITIAL_TRANSFER')
    points = [point('INITIAL', DAYS[0], baseline, None),
              point('FLOW', DAYS[1], None, '12.00', flow=event['id']),
              point('SESSION_END', DAYS[1], event['event_hash'], '12.00')]
    result = derive_period_report(bundle, points)
    post = next(p for p in result['derived_checkpoints'] if p['kind'] == 'FLOW_POST')
    # Cost50 and reference-20 deliberately differ from contributed market value60.
    assert post['external_flow_cents'] == 6000
    assert post['flow_kind'] == 'IN_KIND'
    assert result['calculation']['total_return'] == '0.000000000000'
    assert result['calculation']['maximum_drawdown'] == '0.000000000000'


@pytest.mark.parametrize('field', ['valuation_time', 'available_at'])
def test_future_price_or_future_publication_rejected(priced_history, field):
    bundle, original = priced_history
    points = copy.deepcopy(original)
    points[-1]['valuations'][0][field] = DAYS[3]+'T15:00:01+08:00'
    with pytest.raises(HTTPException) as error:
        derive_period_report(bundle, points)
    assert error.value.status_code == 422


def test_nine_am_close_rejected_even_without_cash_flow_time(client):
    aid = account(client); transfer(client, aid, DAYS[0]); h = head(client, aid)
    points = [point('INITIAL', DAYS[0], h, '1.00'),
              point('SESSION_END', DAYS[1], h, '1.00', clock='09:00:00')]
    with pytest.raises(HTTPException) as error:
        derive_period_report(exported(client, aid), points)
    assert error.value.status_code == 422


def test_previous_close_microseconds_not_accepted_as_registered_exact_cutoff(client):
    aid = account(client); transfer(client, aid, DAYS[0]); h = head(client, aid)
    points = [point('INITIAL', DAYS[0], h, '1.00'), point('SESSION_END', DAYS[1], h, '1.00')]
    value = points[-1]['valuations'][0]
    value.update(valuation_time=DAYS[0]+'T15:00:00.500000+08:00',
                 available_at=DAYS[0]+'T15:00:00.500000+08:00', status='STALE')
    result = derive_period_report(exported(client, aid), points, 'APPROXIMATE_PREVIOUS_CLOSE')
    assert result['calculation']['calculation_status'] == 'UNAVAILABLE'
    assert result['calculation']['total_return'] is None


def test_omitted_real_flow_cannot_be_interpreted_as_profit(priced_history):
    bundle, points = priced_history
    result = derive_period_report(bundle, [p for p in points if p['kind'] != 'FLOW'])
    calc = result['calculation']
    assert calc['calculation_status'] == 'UNAVAILABLE' and calc['total_return'] is None
    assert 'FLOW_CHECKPOINT_COVERAGE_INCOMPLETE' in calc['unknown_reasons']
    assert len(result['coverage']['expected_flow_ids']) == 2


def test_dividend_tax_and_confirmed_expense_settlement_not_double_counted(client):
    aid = account(client); transfer(client, aid, DAYS[0]); initial = head(client, aid)
    action = command(client, aid, '/accounts/'+aid+'/corporate-actions', {
        'action_key': 'dividend-independent', 'symbol': SYMBOL,
        'record_session': DAYS[1], 'credit_session': DAYS[2], 'kind': 'CASH_DIVIDEND',
        'gross_cash_cny': '10.00', 'tax_cny': '2.00',
        'source_evidence_sha256': '4'*64, 'reason': 'synthetic dividend'})
    recorded = head(client, aid)
    command(client, aid, '/accounts/'+aid+'/corporate-actions/'+action['action_id']+'/credits', {
        'session': DAYS[2], 'reason': 'synthetic dividend delivery'})
    debt = command(client, aid, '/accounts/'+aid+'/liabilities', {
        'liability_key': 'independent-expense', 'amount_cny': '10.00',
        'source_evidence_sha256': '5'*64, 'reason': 'confirmed expense'})
    command(client, aid, '/accounts/'+aid+'/liabilities/'+debt['liability_id']+'/settlements', {
        'amount_cny': '10.00', 'reason': 'settle confirmed expense once'})
    points = [point('INITIAL', DAYS[0], initial, '1.00'),
              point('SESSION_END', DAYS[1], recorded, '0.90'),
              point('SESSION_END', DAYS[2], head(client, aid), '0.90')]
    result = derive_period_report(exported(client, aid), points)
    # 200 -> cash100+stock90+receivable10-tax2=198 -> cash98+stock90=188.
    assert result['calculation']['total_return'] == '-0.060000000000'
    assert result['calculation']['maximum_drawdown'] == '0.060000000000'
    assert result['calculation']['observed_flow_count'] == 0
    final = result['derived_checkpoints'][-1]
    assert final['cash_cents'] == 9800
    assert final['cash_receivables_cents'] == final['liabilities_cents'] == 0
