"""Internal synthetic success and failure through actual local paper APIs.

All data, clocks and fees come from existing self-authored fixtures. No test
provides real authorization, invokes a broker, or creates a manual account.
"""
import copy
import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from decimal import Decimal

import pytest

from apps.api import paper_forward as paper, paper_virtual as virtual
from apps.api import paper_ledger_commit as commit
from apps.api.core import account_coordinator, after_commit, database, digest
from apps.api.portfolio_engine import cents, money
from test_cont50_data_continuity import ok, post
import test_paper_virtual as scenarios


def seed(client, monkeypatch):
    plan, source, bars = scenarios.setup(client, monkeypatch)
    session = ok(scenarios.session(client, plan))
    first_body = scenarios.day_input(client, monkeypatch, source, bars, '2025-01-07')
    first = ok(scenarios.advance(client, plan, session, first_body))
    second_body = scenarios.day_input(client, monkeypatch, source, bars, '2025-01-08', volume=300)
    second_body['expected_previous_id'] = first['id']
    return {'plan': plan, 'source': source, 'bars': bars, 'session': session,
            'first': first, 'second_body': second_body}


def history(client, case):
    return scenarios.read(client, case['plan'], case['session'])


def advance(client, case, body=None, key=None):
    return scenarios.advance(client, case['plan'], case['session'], body or case['second_body'], key)


def no_manual_ledger(app):
    with database(app.state.var_dir, 'ledger_shadow.sqlite') as connection:
        assert {table: connection.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0]
                for table in ('accounts', 'orders', 'fills', 'ledger_events', 'lots')} == {
                    'accounts': 0, 'orders': 0, 'fills': 0, 'ledger_events': 0, 'lots': 0}


def error_code(response):
    payload = response.json()
    error = payload.get('error', payload.get('detail', {}))
    return error.get('code') if isinstance(error, dict) else None


def contract(day, case, prefix):
    content = day['content']; value = content['ledger_contract']
    assert value['schema'] == 'paper-shadow-ledger-commit-v1'
    assert value['environment'] == 'shadow' and value['synthetic'] is True
    assert value['real_forward_day_credit'] == 0 and value['broker_orders'] is False
    assert value['account_id'] == case['session']['id']
    assert value['plan_sha256'] == case['plan']['sha256']
    assert value['previous_record_sha256'] == (prefix[-2]['sha256'] if len(prefix) > 1 else None)
    assert value['business_date'] == content['business_date']
    assert value['request_sha256'] == digest(content['request'])
    assert value['material_prefix_sha256'] == digest([d['content']['material_proof'] for d in prefix])
    assert value['rules_sha256'] == content['economic_target']['input_hashes']['rules']
    assert value['fee_authority'] == 'BOUND_SYNTHETIC_RULES_NOT_BROKER_VERIFICATION'
    assert value['report_sha256'] == content['report_sha256'] == digest(content['report'])
    assert value['reconciliation_sha256'] == digest(content['reconciliation'])
    assert value['code_sha256'] == content['code_sha256']
    assert day['sha256'] == digest(content) and day['id'] == 'pvd_' + day['sha256'][:24]
    for key, expected in virtual.LIMITS.items():
        assert content[key] == expected and type(content[key]) is type(expected)
    return value


def assert_second_day(client, case):
    result = history(client, case)
    assert len(result['days']) == 2
    day = result['latest']; report = day['content']['report']; value = contract(day, case, result['days'])
    assert day['content']['reconciliation'] == {
        'status': 'EXACT_CENTS_AND_SHARES', 'cash_cents': 400000,
        'quantities': {'SH.600000': 300, 'SZ.000001': 300}, 'nav_cents': 1000000}
    assert [f['quantity'] for f in report['fills']] == [300, 300]
    assert [f['fee_cny'] for f in report['fills']] == ['5.00', '5.00']
    assert value['charged_fee_components_cents'] == {'commission': 1000, 'stamp': 0, 'transfer': 0}
    assert [f['charged_cents'] for f in value['fees_by_fill']] == [
        {'commission': 500, 'stamp': 0, 'transfer': 0}, {'commission': 500, 'stamp': 0, 'transfer': 0}]
    assert report['metrics']['final_nav_cny'] == '10000.00'
    assert report['metrics']['net_pnl_cny'] == '-10.00'
    assert len(report['ledger']) == 3
    return day


def third_body(client, case, monkeypatch, previous):
    body = scenarios.day_input(client, monkeypatch, case['source'], case['bars'], '2025-01-09', volume=200)
    body['expected_previous_id'] = previous['id']
    return body


def test_300_then_200_share_fills_commit_exact_fees_cash_positions_and_contracts(client, app, monkeypatch):
    case = seed(client, monkeypatch)
    initial = history(client, case)
    first_contract = contract(initial['latest'], case, initial['days'])
    assert initial['latest']['content']['report']['fills'] == []
    assert initial['latest']['content']['reconciliation']['cash_cents'] == 1001000
    assert first_contract['charged_fee_components_cents'] == {'commission': 0, 'stamp': 0, 'transfer': 0}
    ok(advance(client, case)); second = assert_second_day(client, case)
    third = ok(advance(client, case, third_body(client, case, monkeypatch, second)))
    result = history(client, case); value = contract(third, case, result['days'])
    report = third['content']['report']
    assert [f['quantity'] for f in report['fills']] == [300, 300, 200, 200]
    assert [f['fee_cny'] for f in report['fills']] == ['5.00', '5.00', '0.00', '0.00']
    assert report['metrics']['total_fees_cny'] == '10.00'
    assert third['content']['reconciliation'] == {
        'status': 'EXACT_CENTS_AND_SHARES', 'cash_cents': 0,
        'quantities': {'SH.600000': 500, 'SZ.000001': 500}, 'nav_cents': 1000000}
    assert [p['sellable_qty'] for p in report['nav'][-1]['positions']] == [300, 300]
    assert [l['reference_cost_cny'] for l in report['account_lots']] == ['3005.00', '3005.00', '2000.00', '2000.00']
    assert value['charged_fee_components_cents'] == {'commission': 1000, 'stamp': 0, 'transfer': 0}
    assert [f['charged_cents']['commission'] for f in value['fees_by_fill']] == [500, 500, 0, 0]
    last = scenarios.day_input(client, monkeypatch, case['source'], case['bars'], '2025-01-10')
    last['expected_previous_id'] = third['id']; fourth = ok(advance(client, case, last))
    final = history(client, case); contract(fourth, case, final['days'])
    assert len(final['days']) == 4 and len(fourth['content']['report']['ledger']) == 5
    assert [p['sellable_qty'] for p in fourth['content']['report']['nav'][-1]['positions']] == [500, 500]
    assert fourth['content']['report']['ledger'] == report['ledger']
    no_manual_ledger(app)


def test_same_key_and_new_key_replay_of_actual_fills_never_deduct_fees_twice(client, app, monkeypatch):
    case = seed(client, monkeypatch); key = str(uuid.uuid4())
    first = ok(advance(client, case, key=key))
    same = ok(advance(client, case, key=key)); fresh = ok(advance(client, case))
    assert first['id'] == same['id'] == fresh['id']
    assert first['content'] == same['content'] == fresh['content']
    assert fresh['duplicate'] is True and fresh['historical_result_not_new_run'] is True
    assert_second_day(client, case)
    third = ok(advance(client, case, third_body(client, case, monkeypatch, first)))
    assert third['content']['report']['metrics']['total_fees_cny'] == '10.00'
    assert third['content']['reconciliation']['cash_cents'] == 0
    no_manual_ledger(app)


def test_bound_self_authored_rates_override_manual_shadow_fixed_fees(client, app, monkeypatch):
    # Deliberate test assumptions only, never official or current broker rates.
    original = scenarios.fixture
    def custom_rules(*args, **kwargs):
        value = original(*args, **kwargs)
        value[5]['rules'][0].update(commission_rate_buy='0.001', min_commission_cny_buy='1.00',
                                    transfer_rate_buy='0.0001', transfer_fee_treatment='separate')
        return value
    monkeypatch.setattr(scenarios, 'fixture', custom_rules)
    case = seed(client, monkeypatch); day = ok(advance(client, case)); result = history(client, case)
    value = contract(day, case, result['days']); report = day['content']['report']
    assert [f['quantity'] for f in report['fills']] == [300, 300]
    assert [f['fee_components'] for f in report['fills']] == [
        {'commission': '3.00', 'stamp': '0.00', 'transfer': '0.30'},
        {'commission': '3.00', 'stamp': '0.00', 'transfer': '0.30'}]
    assert [f['fee_cny'] for f in report['fills']] == ['3.30', '3.30']
    assert report['metrics']['total_fees_cny'] == '6.60'
    assert report['metrics']['net_pnl_cny'] == '-6.60'
    assert day['content']['reconciliation'] == {
        'status': 'EXACT_CENTS_AND_SHARES', 'cash_cents': 400340,
        'quantities': {'SH.600000': 300, 'SZ.000001': 300}, 'nav_cents': 1000340}
    assert [lot['reference_cost_cny'] for lot in report['account_lots']] == ['3003.30', '3003.30']
    assert value['charged_fee_components_cents'] == {'commission': 600, 'stamp': 0, 'transfer': 60}
    assert [f['charged_cents'] for f in value['fees_by_fill']] == [
        {'commission': 300, 'stamp': 0, 'transfer': 30}, {'commission': 300, 'stamp': 0, 'transfer': 30}]
    no_manual_ledger(app)


@pytest.mark.parametrize('changed', ['previous_id', 'run_id'])
def test_same_day_conflicting_request_cannot_replace_a_committed_fill(client, app, monkeypatch, changed):
    case = seed(client, monkeypatch); second = ok(advance(client, case)); body = copy.deepcopy(case['second_body'])
    if changed == 'previous_id': body['expected_previous_id'] = 'pvd_' + '0' * 24
    else: body['run_id'] = 'pagerun_' + '0' * 32
    rejected = advance(client, case, body)
    assert rejected.status_code == 409 and error_code(rejected) == 'PAPER_VIRTUAL_DAY_CONFLICT'
    assert assert_second_day(client, case)['id'] == second['id']
    no_manual_ledger(app)


def test_concurrent_actual_fill_requests_publish_one_day_and_one_cash_deduction(client, app, monkeypatch):
    case = seed(client, monkeypatch)
    with ThreadPoolExecutor(max_workers=2) as pool:
        values = list(pool.map(lambda _: ok(advance(client, case)), range(2)))
    assert values[0]['id'] == values[1]['id'] and sum(bool(v['duplicate']) for v in values) == 1
    assert_second_day(client, case); no_manual_ledger(app)


def withdraw(client, case):
    return ok(post(client, f'/data/source-versions/{case["source"]["id"]}/withdraw',
                   {'expected_event_id': None, 'reason': 'self-authored synthetic commit withdrawal test'}))


def test_withdrawal_before_actual_fill_preserves_initial_cash_and_no_new_day(client, app, monkeypatch):
    case = seed(client, monkeypatch); withdraw(client, case)
    rejected = advance(client, case)
    assert rejected.status_code == 409
    result = history(client, case)
    assert len(result['days']) == 1 and result['latest']['id'] == case['first']['id']
    assert result['latest']['content']['reconciliation']['cash_cents'] == 1001000
    assert result['latest']['content']['report']['fills'] == []
    no_manual_ledger(app)


def test_withdrawal_after_actual_fill_preserves_history_but_denies_fresh_authority(client, app, monkeypatch):
    case = seed(client, monkeypatch); second = ok(advance(client, case)); withdraw(client, case)
    assert advance(client, case).status_code == 409
    result = history(client, case)
    assert len(result['days']) == 2 and result['latest']['id'] == second['id']
    assert result['history_not_current_permission'] is True
    assert result['latest']['content']['reconciliation']['cash_cents'] == 400000
    no_manual_ledger(app)


def adjust_valuation(report, *, cash_delta=0, mark_delta=0):
    """Make a forged one-day valuation internally consistent for negative tests."""
    initial = cents(report['metrics']['initial_nav_cny'])
    for checkpoint in report['valuation_checkpoints']:
        if checkpoint['date'] != '2025-01-08': continue
        shift = cash_delta
        if mark_delta:
            position = next(p for p in checkpoint['positions'] if p['symbol'] == 'SH.600000')
            position['mark_cents'] += mark_delta; shift += position['quantity'] * mark_delta
        checkpoint['cash_cents'] += cash_delta; checkpoint['nav_cents'] += shift
    for point in report['nav']:
        if point['date'] != '2025-01-08': continue
        position = next(p for p in point['positions'] if p['symbol'] == 'SH.600000')
        shift = cash_delta + position['total_qty'] * mark_delta
        point['cash_cny'] = money(cents(point['cash_cny']) + cash_delta)
        point['market_value_cny'] = money(cents(point['market_value_cny']) + position['total_qty'] * mark_delta)
        position['market_value_cny'] = money(cents(position['market_value_cny']) + position['total_qty'] * mark_delta)
        nav = cents(point['nav_cny']) + shift; point['nav_cny'] = money(nav)
        point['unit_nav'] = str(Decimal(nav) / initial); point['daily_return'] = str(Decimal(nav) / initial - 1)
        point['drawdown'] = str(1 - Decimal(nav) / initial)
    final = report['valuation_checkpoints'][-1]['nav_cents']
    report['metrics'].update(final_nav_cny=money(final), net_pnl_cny=money(final - initial),
                             total_return=str(Decimal(final) / initial - 1), max_drawdown=str(1 - Decimal(final) / initial))


def tamper(computed, defect):
    value = copy.deepcopy(computed); report = value['report']
    if defect == 'balanced_fee':
        fill = report['fills'][0]; fill['fee_components']['commission'] = '4.99'; fill['fee_cny'] = '4.99'
        order = next(o for o in report['orders'] if o['order_id'] == fill['order_id']); order['fee_cny'] = '4.99'
        event = next(e for e in report['ledger'] if e['event_id'] == fill['ledger_event_id'])
        event['fee_components_cents']['commission'] = 499; event['cash_delta_cents'] += 1
        event['cash_delta_cny'] = money(event['cash_delta_cents'])
        lot = next(l for l in report['account_lots'] if l['symbol'] == fill['symbol'])
        lot['reference_cost_cny'] = money(cents(lot['reference_cost_cny']) - 1)
        report['metrics']['total_fees_cny'] = money(cents(report['metrics']['total_fees_cny']) - 1)
        adjust_valuation(report, cash_delta=1)
        value['reconciliation']['cash_cents'] += 1; value['reconciliation']['nav_cents'] += 1
    elif defect == 'event':
        report['ledger'][1]['cash_delta_cents'] += 1
        report['ledger'][1]['cash_delta_cny'] = money(report['ledger'][1]['cash_delta_cents'])
    elif defect == 'lot':
        report['account_lots'][0]['reference_cost_cny'] = '3004.99'
    elif defect == 'pnl':
        report['metrics']['net_pnl_cny'] = '-9.99'
    elif defect == 'mark':
        adjust_valuation(report, mark_delta=1); value['reconciliation']['nav_cents'] += 300
    value['report_sha256'] = digest(report)
    return value


@pytest.mark.parametrize('defect,expected', [
    ('balanced_fee', 'PAPER_LEDGER_FEE_MISMATCH'), ('event', 'PAPER_LEDGER_EVENT_MISMATCH'),
    ('lot', 'PAPER_LEDGER_LOT_COST_MISMATCH'), ('pnl', 'PAPER_LEDGER_NAV_MISMATCH'),
    ('mark', 'PAPER_LEDGER_VALUATION_SOURCE')])
def test_forged_server_result_with_recomputed_hash_cannot_commit(client, app, monkeypatch, defect, expected):
    case = seed(client, monkeypatch); original = virtual.compute
    with monkeypatch.context() as changed:
        changed.setattr(virtual, 'compute', lambda *args: tamper(original(*args), defect))
        rejected = advance(client, case)
    assert rejected.status_code == 409 and error_code(rejected) == expected, rejected.text
    result = history(client, case)
    assert len(result['days']) == 1 and result['latest']['id'] == case['first']['id']
    assert result['latest']['content']['reconciliation']['cash_cents'] == 1001000
    assert_second = ok(advance(client, case)); assert assert_second['id'] == assert_second_day(client, case)['id']
    no_manual_ledger(app)


@pytest.mark.parametrize('stage,exit_code', [('before_commit', 72), ('after_commit', 73)])
def test_process_exit_on_actual_fill_day_has_no_partial_or_double_charge(client, app, monkeypatch, stage, exit_code):
    case = seed(client, monkeypatch); key = str(uuid.uuid4())
    failed = scenarios.child(app.state.var_dir, case['plan'], case['session'], case['second_body'], stage, key)
    assert failed.returncode == exit_code, failed.stderr
    current = history(client, case)
    if stage == 'before_commit':
        assert len(current['days']) == 1 and current['latest']['content']['reconciliation']['cash_cents'] == 1001000
    else:
        assert_second_day(client, case)
    # A same-key retry must not execute either the engine or the fault seam.
    retry = scenarios.child(app.state.var_dir, case['plan'], case['session'], case['second_body'], 'before_commit', key)
    assert retry.returncode == 0, retry.stderr
    assert json.loads(retry.stdout) == {'status': 409, 'id': None, 'error': 'REQUEST_OUTCOME_UNKNOWN'}
    status = client.get('/api/v1/request-status/' + key)
    assert status.status_code == 200 and status.json()['state'] == 'OUTCOME_UNKNOWN'
    # After querying the committed head, an explicit fresh request uses domain dedup.
    recovered = scenarios.child(app.state.var_dir, case['plan'], case['session'], case['second_body'])
    assert recovered.returncode == 0, recovered.stderr
    assert json.loads(recovered.stdout)['status'] == 201
    second = assert_second_day(client, case)
    third = ok(advance(client, case, third_body(client, case, monkeypatch, second)))
    assert len(history(client, case)['days']) == 3
    assert third['content']['reconciliation']['cash_cents'] == 0
    assert third['content']['report']['metrics']['total_fees_cny'] == '10.00'
    no_manual_ledger(app)


def prepared_content(app, case):
    var = app.state.var_dir; checked = paper.clock()
    with account_coordinator(var), database(var) as connection:
        plan = paper.read(connection, case['plan']['id'], 'PLAN')
        session, records = virtual.history(connection, plan['id'], case['session']['id'])
        requests = [r['content']['request'] for r in records] + [case['second_body']]
        reviewed = virtual.material_prefix(var, plan, requests, checked); evidence = virtual.proof(reviewed)
        computed = virtual.compute(session, plan, reviewed, records, checked)
        content = {'plan_id': plan['id'], 'session_id': session['id'], 'business_date': '2025-01-08',
                   'previous_id': records[-1]['id'], 'request': case['second_body'], 'observed_at': checked,
                   'material_proof': evidence[-1], 'code_sha256': virtual.identity(), **computed, **virtual.LIMITS}
    return plan, session, records, requests, evidence, content, checked


def test_explicit_append_helper_obeys_outer_transaction_and_after_commit_lifecycle(client, app, monkeypatch):
    case = seed(client, monkeypatch); args = prepared_content(app, case); callbacks = []; var = app.state.var_dir
    with pytest.raises(RuntimeError, match='self-authored outer rollback'):
        with account_coordinator(var), database(var) as outer:
            with database(var) as inner:
                assert inner is outer
                row = commit.append_day(inner, var, *copy.deepcopy(args))
                after_commit(var, lambda: callbacks.append(row['id']))
            assert callbacks == []
            assert outer.execute('SELECT COUNT(*) FROM paper_virtual_records WHERE kind=?', ('DAY',)).fetchone()[0] == 2
            raise RuntimeError('self-authored outer rollback')
    assert callbacks == [] and len(history(client, case)['days']) == 1
    with account_coordinator(var), database(var) as outer:
        with database(var) as inner:
            committed = commit.append_day(inner, var, *copy.deepcopy(args))
            after_commit(var, lambda: callbacks.append(committed['id']))
        assert callbacks == []
    assert callbacks == [committed['id']]
    assert assert_second_day(client, case)['id'] == committed['id']
    no_manual_ledger(app)


def test_new_internal_commit_does_not_open_legacy_real_material_guard(client, app, monkeypatch):
    plan, _, _ = scenarios.setup(client, monkeypatch, synthetic=False)
    rejected = scenarios.session(client, plan)
    assert rejected.status_code == 403 and error_code(rejected) == 'PAPER_VIRTUAL_SYNTHETIC_ONLY'
    with database(app.state.var_dir) as connection:
        assert connection.execute('SELECT COUNT(*) FROM paper_virtual_records').fetchone()[0] == 0
    no_manual_ledger(app)


def test_arithmetic_is_source_independent_deterministic_and_used_by_actual_day_commit(client, app, monkeypatch):
    import sys
    captured = []
    pure = commit.verify_fixed_entry_arithmetic

    def observe(**values):
        result = pure(**values)
        captured.append((copy.deepcopy(values), copy.deepcopy(result)))
        return result

    monkeypatch.setattr(commit, 'verify_fixed_entry_arithmetic', observe)
    case = seed(client, monkeypatch)
    second = ok(advance(client, case))
    third = ok(advance(client, case, third_body(client, case, monkeypatch, second)))
    assert len(captured) == 3  # initial cash and both actual submitted fill days
    expected = [(1001000, 0, 1001000), (400000, 300, 1000000), (0, 500, 1000000)]
    active = False

    def no_io(event, args):
        if active and (event == 'open' or event.startswith(('socket.', 'sqlite3.', 'subprocess.'))):
            raise AssertionError('pure arithmetic attempted I/O: ' + event)

    sys.addaudithook(no_io)
    for (values, result), (cash, quantity, nav) in zip(captured, expected):
        # These are self-authored economic values, not a source/permission object.
        assert not {'source', 'license', 'authorized', 'verified', 'var', 'connection'} & set(values)
        before = copy.deepcopy(values)
        try:
            active = True
            assert pure(**values) == pure(**values) == result
        finally:
            active = False
        assert values == before
        assert result['cash_cents'] == cash and result['nav_cents'] == nav
        assert result['quantities'] == {'SH.600000': quantity, 'SZ.000001': quantity}
        assert set(result) == {'fees_by_fill', 'charged_fee_components_cents', 'cash_cents', 'quantities', 'nav_cents'}
    assert [f['charged_cents']['commission'] for f in captured[-1][1]['fees_by_fill']] == [500, 500, 0, 0]
    assert captured[-1][1]['charged_fee_components_cents'] == third['content']['ledger_contract']['charged_fee_components_cents']
    assert [o['order_id'] for o in captured[1][0]['report']['orders']] == [o['order_id'] for o in captured[2][0]['report']['orders']]
    changed = copy.deepcopy(captured[-1][0]); changed['rules_by_fill'].clear()
    with pytest.raises(commit.CalculationMismatch, match='PAPER_LEDGER_CONTRACT_INVALID'):
        pure(**changed)
    changed = copy.deepcopy(captured[-1][0]); changed['report']['fills'][1]['fill_id'] = changed['report']['fills'][0]['fill_id']
    with pytest.raises(commit.CalculationMismatch, match='PAPER_LEDGER_DUPLICATE_ID'):
        pure(**changed)
    no_manual_ledger(app)
