"""Independent adversarial review: public API fixtures, no production oracle math.

Owned by campaign_review. Written before execution; root schedules actual runs.
"""
from copy import deepcopy
import hashlib
import json
import uuid

import pytest
from test_cont47_acceptance import (
    setup, get, post, write, state, order, dispatch, fill, command,
    action, month, compensation_body, intent_input, reeval,
    chain_setup, chain_report, DAYS, SYMBOL, EVIDENCE,
)


def sha(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
                                     separators=(',', ':')).encode()).hexdigest()


def rechain(snapshot):
    previous = ''
    for event in snapshot['ledger_events']:
        event['previous_hash'] = previous
        body = {k: v for k, v in event.items() if k not in ('sequence', 'event_hash')}
        body['details'] = json.loads(body['details'])
        previous = event['event_hash'] = sha(body)
    snapshot['event_head_sha256'] = previous
    snapshot['account']['event_head_sha256'] = previous


def verify(client, snapshot):
    return client.post('/api/v1/accounts/lifecycle/verify',
        json={'snapshot': snapshot, 'expected_sha256': sha(snapshot)},
        headers={'Idempotency-Key': str(uuid.uuid4())})


def capture(client, account):
    bundle = get(client, f'/accounts/{account}/lifecycle/bundle')
    response = verify(client, bundle['snapshot'])
    assert response.status_code == 200, response.text
    return deepcopy(bundle['snapshot'])


def reject(response):
    assert response.status_code in (409, 422), response.text


def test_second_account_opened_cannot_mint_cash_with_rehashed_history(client):
    account, _ = setup(client)
    snapshot = capture(client, account)
    opening = deepcopy(snapshot['ledger_events'][0])
    opening.update(id='forged_second_open', sequence=snapshot['ledger_events'][-1]['sequence']+1,
                   cash_delta=100, trade_date=DAYS[0])
    snapshot['ledger_events'].append(opening)
    for key in ('cash', 'available_cash', 'available_to_increase_risk_cny'):
        assert snapshot['account'][key] == '20000.00'
        snapshot['account'][key] = '20001.00'
    rechain(snapshot)
    reject(verify(client, snapshot))


def test_unknown_economic_event_rejected_even_with_self_consistent_anchor(client):
    account, _ = setup(client)
    snapshot = capture(client, account)
    event = deepcopy(snapshot['ledger_events'][-1])
    event.update(id='forged_unknown_event', sequence=event['sequence']+1,
                 event_type='UNRECOGNIZED_FINANCIAL_EVENT', cash_delta=0,
                 quantity_delta=0, frozen_cash_delta=0, frozen_quantity_delta=0)
    snapshot['ledger_events'].append(event)
    rechain(snapshot)
    reject(verify(client, snapshot))


def test_per_lot_cost_shift_cannot_hide_behind_unchanged_total(client):
    account, _ = setup(client)
    write(client, account, 'initial-transfers', {
        'symbol': SYMBOL, 'quantity': 100, 'trade_cost_cny': '1000.00',
        'reference_cost_cny': '1000.00', 'acquired_session': DAYS[0],
        'sellable_from_session': DAYS[1], 'source_evidence_sha256': EVIDENCE,
        'reason': '第二独立有来源批次'})
    snapshot = capture(client, account)
    ids = [r['id'] for r in snapshot['lots']]
    assert len(ids) == 2
    deltas = {ids[0]: 100, ids[1]: -100}
    for lot in snapshot['lots']:
        lot['cost'] += deltas[lot['id']]
    # Also alter retained materialized evidence. Original commands remain intact.
    for event in snapshot['ledger_events']:
        detail = json.loads(event['details'])
        if 'lifecycle_state' in detail:
            for lot in detail['lifecycle_state']['lots']:
                lot['cost'] += deltas.get(lot['id'], 0)
            event['details'] = json.dumps(detail)
    rechain(snapshot)
    reject(verify(client, snapshot))


def test_partial_target_does_not_turn_into_full_exit_after_first_fill(client):
    account, _ = setup(client)
    body = intent_input()
    body['reasons'] = [body['reasons'][1]]  # only risk reduction 700 of 1000
    intent = write(client, account, 'exit-intents', body)['intent']
    identifier = intent['payload']['order_ids'][0]
    assert next(o for o in state(client, account)['orders'] if o['id']==identifier)['quantity'] == 700
    dispatch(client, account, identifier)
    fill(client, identifier, 600)
    current = reeval(client, account, intent['id'])
    assert current['remaining_qty'] == 100
    assert len(state(client, account)['orders']) == 1
    fill(client, identifier, 100)
    current = reeval(client, account, intent['id'])
    assert current['remaining_qty'] == 0 and current['status'] == 'COMPLETED'
    assert state(client, account)['positions'][0]['quantity'] == 300
    assert len(state(client, account)['orders']) == 1
    capture(client, account)


def test_cancel_confirmation_rejects_late_new_fill_but_preserves_duplicate(client):
    account, _ = setup(client)
    sale = order(client, account, 700)
    dispatch(client, account, sale['id'])
    fill(client, sale['id'], 600, key='original-execution')
    post(client, f"/orders/{sale['id']}/cancel", {'reason': '取消剩余一百'})
    post(client, f"/orders/{sale['id']}/simulator-cancel-confirm", command(client, account))
    before = state(client, account)
    response = client.post(f"/api/v1/orders/{sale['id']}/fills", json={
        'execution_id':'new-after-cancel','quantity':100,'price':'9.00','trade_date':DAYS[1]},
        headers={'Idempotency-Key':str(uuid.uuid4())})
    reject(response)
    fill(client, sale['id'], 600, key='original-execution')
    after = state(client, account)
    assert (after['cash'],after['positions'][0]['quantity']) == (before['cash'],400)
    capture(client, account)


@pytest.mark.parametrize('mutation', ['double_share_rights', 'wrong_tax'])
def test_rehashed_monthly_nav_cannot_duplicate_rights_or_drop_tax(client, mutation):
    account, _ = setup(client)
    action(client, account, 'BONUS_SHARES', 'independent-bonus', share_quantity=20)
    action(client, account, 'CASH_DIVIDEND', 'independent-cash', gross_cash_cny='100.00', tax_cny='20.00')
    report = month(client, account)
    original = report['snapshot']
    assert original['valuation']['net_asset_value_cny'] == '29260.00'
    changed = deepcopy(original)
    if mutation == 'double_share_rights':
        changed['valuation']['market_value_cny'] = '9360.00'
        changed['valuation']['net_asset_value_cny'] = '29440.00'
        changed['valuation']['qualified_net_asset_value_cny'] = '29440.00'
    else:
        changed['valuation']['confirmed_liabilities_cny'] = '0.00'
        changed['valuation']['net_asset_value_cny'] = '29280.00'
        changed['valuation']['qualified_net_asset_value_cny'] = '29280.00'
    response = client.post('/api/v1/accounts/monthly-reports/verify',
        json={'snapshot':changed,'expected_sha256':sha(changed)},
        headers={'Idempotency-Key':str(uuid.uuid4())})
    reject(response)


def test_month_predecessor_cannot_belong_to_other_account(client):
    first = chain_setup(client)
    previous = chain_report(client, first, 0, '10.00')
    second = chain_setup(client)
    # Public endpoint must not borrow another account's valid predecessor.
    chain_report(client, second, 1, '12.00', previous, status=404)


def test_reference_correction_keeps_historical_report_bytes_and_nav(client):
    account, lot = setup(client)
    original = month(client, account)
    write(client, account, 'reference-compensations', compensation_body(lot))
    latest = month(client, account)
    assert latest['snapshot']['valuation'] == original['snapshot']['valuation']
    retained = get(client, f"/accounts/{account}/monthly-reports/{original['id']}")
    assert retained['snapshot'] == original['snapshot']
    assert retained['expected_sha256'] == original['expected_sha256']
    capture(client, account)


@pytest.mark.parametrize('damage', ['noop_trigger', 'missing_primary_key'])
def test_monthly_schema_rejects_names_only_imitation(damage):
    import sqlite3
    from fastapi import HTTPException
    from apps.api.ledger_monthly_reports import apply_schema, validate_schema
    c = sqlite3.connect(':memory:')
    try:
        c.execute('CREATE TABLE accounts(id TEXT PRIMARY KEY)')
        apply_schema(c)
        validate_schema(c)
        if damage == 'noop_trigger':
            c.execute('DROP TRIGGER ledger_monthly_reports_no_update')
            c.execute('CREATE TRIGGER ledger_monthly_reports_no_update BEFORE UPDATE ON ledger_monthly_reports BEGIN SELECT 1; END')
        else:
            c.execute('DROP TABLE ledger_monthly_commands')
            c.execute('CREATE TABLE ledger_monthly_commands(account_id TEXT NOT NULL REFERENCES accounts(id),business_key TEXT NOT NULL,request_sha256 TEXT NOT NULL,response_json TEXT NOT NULL)')
            for operation in ('UPDATE', 'DELETE'):
                c.execute(f"CREATE TRIGGER ledger_monthly_commands_no_{operation.lower()} BEFORE {operation} ON ledger_monthly_commands BEGIN SELECT RAISE(ABORT,'append-only account report evidence'); END")
        with pytest.raises((HTTPException, ValueError)):
            validate_schema(c)
    finally:
        c.close()


def test_online_observation_read_rejects_rehashed_false_authority(client, app):
    import sqlite3
    account, _ = setup(client)
    report = month(client, account)
    post(client, f"/accounts/{account}/monthly-reports/{report['id']}/observations", {
        'business_key':str(uuid.uuid4()),'expected_observation_head':'',
        'report_sha256':report['expected_sha256'],'outcome':'OBSERVED',
        'notes':'独立观察，不含任何执行批准'})
    # Offline corruption fixture: restore original trigger before asking read API.
    with sqlite3.connect(app.state.var_dir/'ledger_shadow.sqlite') as c:
        trigger = c.execute("SELECT sql FROM sqlite_master WHERE name='ledger_monthly_observations_no_update'").fetchone()[0]
        row = c.execute('SELECT sequence,payload FROM ledger_monthly_observations WHERE account_id=?',(account,)).fetchone()
        payload = json.loads(row[1]);payload['authority']='EXECUTION_APPROVED';payload['actor']='researcher'
        c.execute('DROP TRIGGER ledger_monthly_observations_no_update')
        c.execute('UPDATE ledger_monthly_observations SET payload=?,event_hash=? WHERE sequence=?',
                  (json.dumps(payload),sha(payload),row[0]))
        c.execute(trigger)
    response = client.get(f'/api/v1/accounts/{account}/monthly-observations')
    reject(response)


def test_report_storage_month_cannot_diverge_from_retained_payload(client, app):
    import sqlite3
    account, _ = setup(client)
    report = month(client, account)
    with sqlite3.connect(app.state.var_dir/'ledger_shadow.sqlite') as c:
        trigger = c.execute("SELECT sql FROM sqlite_master WHERE name='ledger_monthly_reports_no_update'").fetchone()[0]
        c.execute('DROP TRIGGER ledger_monthly_reports_no_update')
        c.execute('UPDATE ledger_monthly_reports SET month=? WHERE id=?',('2030-12',report['id']))
        c.execute(trigger)
    response = client.get(f"/api/v1/accounts/{account}/monthly-reports/{report['id']}")
    reject(response)


def test_history_report_id_must_derive_from_its_snapshot_anchor(client):
    account, _ = setup(client)
    month(client, account)
    history = get(client, f'/accounts/{account}/monthly-history/bundle')['snapshot']
    history['reports'][0]['id'] = 'amr_'+'0'*32
    response = client.post('/api/v1/accounts/monthly-reports/verify',
        json={'snapshot':history,'expected_sha256':sha(history)},
        headers={'Idempotency-Key':str(uuid.uuid4())})
    reject(response)


@pytest.mark.parametrize('liability', ['1000.00', '1100.00'])
def test_month_chain_zero_or_negative_nav_stays_unknown(client, liability):
    account = post(client, '/accounts', {'name':'非正净值边界','initial_cash':'1000.00'})['id']
    dates = ['2026-01-30','2026-02-02','2026-03-02']
    write(client, account, 'lifecycle-protocol', {
        'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR',
        'session_dates':dates,'calendar_label':'独立合成边界日历','synthetic':True})
    write(client, account, 'liabilities', {'liability_key':'known-expense',
        'amount_cny':liability,'source_evidence_sha256':EVIDENCE,'reason':'确认合成费用'})
    previous = None
    for day in dates[:2]:
        previous = write(client, account, 'monthly-reports', {
            'month':day[:7],'as_of':day,'valuations':[],
            'source_evidence_sha256':EVIDENCE,'synthetic':True,
            'previous_report_id':previous['id'] if previous else None})
    expected_nav = '0.00' if liability == '1000.00' else '-100.00'
    assert previous['snapshot']['valuation']['qualified_net_asset_value_cny'] == expected_nav
    period = previous['snapshot']['period']
    assert period['monthly_return'] is None
    assert period['return_status'] == 'UNKNOWN'
    assert 'NONPOSITIVE_NAV' in period['unknown_reasons']


def test_report_chain_accepts_depth32_and_rejects33_without_truncation(client):
    from datetime import date, timedelta
    dates=[];day=date(2026,1,5)
    while len(dates)<33:
        if day.weekday()<5:dates.append(day.isoformat())
        day += timedelta(days=1)
    account = post(client, '/accounts', {'name':'三十二层报告边界','initial_cash':'1000.00'})['id']
    write(client, account, 'lifecycle-protocol', {
        'cost_method':'FIFO_CENTS_V1','transport':'LOCAL_ASYNC_SIMULATOR',
        'session_dates':dates,'calendar_label':'独立33会话合成日历','synthetic':True})
    previous=None
    for index, day in enumerate(dates):
        result = write(client, account, 'monthly-reports', {
            'month':day[:7],'as_of':day,'valuations':[],
            'source_evidence_sha256':EVIDENCE,'synthetic':True,
            'previous_report_id':previous['id'] if previous else None},
            **({'status':409} if index==32 else {}))
        if index==32:
            assert result['error']['code']=='LEDGER_REPORT_CHAIN_LIMIT'
        else:
            previous=result
    reports = get(client,f'/accounts/{account}/monthly-reports')['items']
    assert len(reports)==32
    retained = get(client,f"/accounts/{account}/monthly-reports/{previous['id']}")
    assert retained['expected_sha256']==previous['expected_sha256']
