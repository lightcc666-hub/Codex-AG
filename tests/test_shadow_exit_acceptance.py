"""Hand-calculated synthetic exit acceptance; no market data or account access.

Fees, limits and weekday calendars below are explicit fictional assumptions, not
certification of exchange/broker rules. Real API cases train a tiny ridge model,
use the actual Chinese guide's builder, and launch the supervised Linux worker.
"""
import copy
import json
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest

from tests.test_shadow_engine import fixture, step

SYMBOL = 'SH.600000'
DAYS = ['2025-01-06', '2025-01-07', '2025-01-08', '2025-01-09']


def disk_guard(path):
    assert shutil.disk_usage(path).free >= 1024 ** 3, 'STOP: preserve at least 1 GiB; do not delete evidence'


@pytest.fixture(autouse=True)
def bounded_run(tmp_path):
    disk_guard(tmp_path)
    yield
    disk_guard(tmp_path)


def exit_spec(kind='MAX_HOLDING_SESSIONS', **threshold):
    return {'id': 'explicit-synthetic-exit', 'version': 1, 'kind': kind,
            'signal_time': 'SESSION_END_AFTER_FLOWS',
            'execution': 'NEXT_DECLARED_SESSION_DAILY_CLOSE', 'reentry': 'FORBIDDEN', **threshold}


def prepared(policy=None, *, zero_fees=False):
    frozen, rows = fixture()
    frozen['exit_policy'] = policy or exit_spec(max_holding_sessions=1)
    # Declare fees explicitly rather than inherit an unrelated fixture's values.
    for rule in frozen['rules']['rules']:
        rule.update(commission_rate_buy='0.0003', commission_rate_sell='0.0003',
                    min_commission_cny_buy='5', min_commission_cny_sell='5',
                    stamp_rate_buy='0', stamp_rate_sell='0.0005',
                    transfer_rate_buy='0', transfer_rate_sell='0')
        if zero_fees:
            for key in ('commission_rate_buy', 'commission_rate_sell', 'min_commission_cny_buy',
                        'min_commission_cny_sell', 'stamp_rate_sell'):
                rule[key] = '0'
    if zero_fees:
        frozen['account']['cash_cny'] = '10000'
        for row in rows:
            row['volume'] = 1000
    return frozen, rows


def chain(frozen, rows, tmp_path):
    result = None
    states = []
    for day in DAYS:
        disk_guard(tmp_path)
        previous = result
        result = step(frozen, rows, day, result)
        assert result['effective_forward_days'] == 0
        assert result['reconciliation']['status'] == 'EXACT'
        if previous:
            assert result['canonical_ledger'][:len(previous['canonical_ledger'])] == previous['canonical_ledger']
            assert result['canonical_fills'][:len(previous['canonical_fills'])] == previous['canonical_fills']
        states.append(result)
    (tmp_path / 'synthetic-states.json').write_text(json.dumps(states, ensure_ascii=False, indent=2))
    return states


def balance(state, cash, qty, nav, fees):
    assert state['reconciliation']['cash_cents'] == int(Decimal(cash) * 100)
    assert state['reconciliation']['quantities'] == {SYMBOL: qty}
    report = state['report']
    assert report['nav'][-1]['cash_cny'] == cash
    assert report['nav'][-1]['nav_cny'] == nav
    assert report['metrics']['total_fees_cny'] == fees
    assert state['evaluation']['final_nav_cny'] == nav
    assert sum(e['cash_delta_cents'] for e in state['canonical_ledger']) == int(Decimal(cash) * 100)
    assert sum(e['quantity_delta'] for e in state['canonical_ledger'] if e['symbol'] == SYMBOL) == qty
    assert 'DAILY_CLOSE_CAPACITY_NOT_OPENING_FILL_EVIDENCE' in report['warnings']


@pytest.mark.parametrize('kind,holding', [('NONE', None), ('MAX_HOLDING_SESSIONS', 60)])
def test_no_exit_and_unreached_holding_threshold(tmp_path, kind, holding):
    frozen, rows = prepared(exit_spec(kind, **({'max_holding_sessions': holding} if holding else {})))
    states = chain(frozen, rows, tmp_path)
    balance(states[-1], '0.00', 1000, '10000.00', '5.00')
    assert states[-1]['report']['exit_state']['status'] == 'NOT_TRIGGERED'
    assert [f['side'] for f in states[-1]['canonical_fills']] == ['BUY', 'BUY']


def test_holding_one_tplus_one_cancels_unfilled_entry_and_never_reenters(tmp_path):
    frozen, rows = prepared()
    _, bought, sold, after = chain(frozen, rows, tmp_path)
    balance(bought, '5000.00', 500, '10000.00', '5.00')
    signal = bought['report']['exit_signals'][-1]
    assert signal['status'] == 'TRIGGERED' and signal['holding_sessions'] == 1
    assert signal['positions'][0]['eligible_qty'] == 0
    assert signal['positions'][0]['blocked_qty'] == 500
    assert signal['positions'][0]['earliest_session'] == DAYS[2]
    assert [(f['date'], f['side'], f['quantity']) for f in bought['canonical_fills']] == [(DAYS[1], 'BUY', 500)]
    assert bought['report']['orders'][0]['cancelled_quantity'] == 500
    balance(sold, '9992.50', 0, '9992.50', '12.50')
    assert sold['report']['exit_state']['status'] == 'COMPLETED'
    assert after['canonical_fills'] == sold['canonical_fills']
    balance(after, '9992.50', 0, '9992.50', '12.50')


def test_holding_two_partial_sell_and_per_order_minimum(tmp_path):
    frozen, rows = prepared(exit_spec(max_holding_sessions=2))
    _, first, triggered, partial = chain(frozen, rows, tmp_path)
    assert first['report']['exit_state']['status'] == 'NOT_TRIGGERED'
    balance(triggered, '0.00', 1000, '10000.00', '5.00')
    assert [f['fee_cny'] for f in triggered['canonical_fills']] == ['5.00', '0.00']
    signal = triggered['report']['exit_signals'][-1]
    assert signal['positions'][0]['eligible_qty'] == 500 and signal['positions'][0]['blocked_qty'] == 500
    balance(partial, '4992.50', 500, '9992.50', '12.50')
    assert partial['report']['exit_state']['status'] == 'PENDING'


@pytest.mark.parametrize('block,reason', [
    ('suspension', 'SUSPENDED_OR_UNAVAILABLE'), ('limit_down', 'LIMIT_DOWN_SELL_BLOCKED'),
    ('late_quote', 'MISSING_OR_LATE_DAILY_DATA'), ('zero_volume', 'TPLUS_OR_VOLUME_OR_CASH_CONSTRAINT'),
])
def test_exit_waits_for_legal_capacity_without_extra_fees(tmp_path, block, reason):
    frozen, rows = prepared()
    row = next(r for r in rows if r['date'] == DAYS[2])
    if block == 'suspension': row.update(trade_status='SUSPENDED', volume=0)
    elif block == 'limit_down': row.update(limit_down_price='10', low='10')
    elif block == 'late_quote': row['available_at'] = DAYS[2] + 'T16:30:00+08:00'
    else: row['volume'] = 0
    _, bought, blocked, sold = chain(frozen, rows, tmp_path)
    assert blocked['canonical_fills'] == bought['canonical_fills']
    balance(blocked, '5000.00', 500, '10000.00', '5.00')
    assert blocked['report']['exit_state']['status'] == 'PENDING'
    assert any(b['reason_code'] == reason for o in blocked['report']['orders'] for b in o['blocks'])
    balance(sold, '9992.50', 0, '9992.50', '12.50')
    assert sold['report']['exit_state']['status'] == 'COMPLETED'


def test_limit_up_blocks_buy_holding_clock_starts_on_actual_first_fill(tmp_path):
    frozen, rows = prepared()
    next(r for r in rows if r['date'] == DAYS[1]).update(limit_up_price='10', high='10')
    _, blocked, bought, sold = chain(frozen, rows, tmp_path)
    balance(blocked, '10005.00', 0, '10005.00', '0.00')
    assert blocked['report']['exit_state']['status'] == 'NOT_TRIGGERED'
    assert blocked['report']['exit_signals'][-1]['holding_sessions'] == 0
    assert any(b['reason_code'] == 'LIMIT_UP_BUY_BLOCKED' for o in blocked['report']['orders'] for b in o['blocks'])
    assert bought['report']['exit_signals'][-1]['holding_sessions'] == 1
    balance(sold, '9992.50', 0, '9992.50', '12.50')


def test_limit_up_does_not_block_sell(tmp_path):
    frozen, rows = prepared()
    next(r for r in rows if r['date'] == DAYS[2]).update(open='12', close='12', high='12', low='11')
    _, _, sold, after = chain(frozen, rows, tmp_path)
    # 5000 remaining cash + 500*12 proceeds - 5 commission - 3 stamp.
    balance(sold, '10992.00', 0, '10992.00', '13.00')
    assert sold['canonical_fills'][-1]['price_cny'] == '12.00'
    assert after['canonical_fills'] == sold['canonical_fills']


@pytest.mark.parametrize('price,triggered', [('9.01', False), ('9', True)])
def test_exact_drawdown_boundary_and_next_session_only(tmp_path, price, triggered):
    frozen, rows = prepared(exit_spec('UNIT_NAV_DRAWDOWN', drawdown_threshold='0.1'), zero_fees=True)
    for row in rows:
        if row['date'] >= DAYS[2]: row.update(open=price, close=price)
    _, bought, signal, final = chain(frozen, rows, tmp_path)
    balance(bought, '0.00', 1000, '10000.00', '0.00')
    assert signal['report']['exit_signals'][-1]['status'] == ('TRIGGERED' if triggered else 'OBSERVED')
    assert signal['canonical_fills'] == bought['canonical_fills']
    assert Decimal(signal['report']['exit_signals'][-1]['drawdown']) == (Decimal('.1') if triggered else Decimal('.099'))
    balance(final, '9000.00' if triggered else '0.00', 0 if triggered else 1000,
            '9000.00' if triggered else '9010.00', '0.00')


@pytest.mark.parametrize('threshold,triggered', [('0.0004', True), ('0.0005', False)])
def test_drawdown_is_after_fees_not_just_stock_price(tmp_path, threshold, triggered):
    frozen, rows = prepared(exit_spec('UNIT_NAV_DRAWDOWN', drawdown_threshold=threshold))
    _, bought, _, final = chain(frozen, rows, tmp_path)
    assert bought['report']['exit_signals'][-1]['status'] == ('TRIGGERED' if triggered else 'OBSERVED')
    # Flat price still costs 5/10005 = 0.049975... percent; zero initial holdings
    # cannot trigger an exit before the first actual fill.
    balance(final, '9992.50' if triggered else '0.00', 0 if triggered else 1000,
            '9992.50' if triggered else '10000.00', '12.50' if triggered else '5.00')


def test_drawdown_threshold_is_not_a_guaranteed_loss_limit(tmp_path):
    frozen, rows = prepared(exit_spec('UNIT_NAV_DRAWDOWN', drawdown_threshold='0.1'), zero_fees=True)
    next(r for r in rows if r['date'] == DAYS[2]).update(open='9', close='9')
    next(r for r in rows if r['date'] == DAYS[3]).update(open='7.5', close='7.5', low='7', limit_down_price='7')
    _, bought, triggered, sold = chain(frozen, rows, tmp_path)
    assert triggered['report']['exit_signals'][-1]['status'] == 'TRIGGERED'
    assert triggered['canonical_fills'] == bought['canonical_fills']
    # Exit signalled at 10% drawdown, but next-session reference has fallen again.
    balance(sold, '7500.00', 0, '7500.00', '0.00')
    assert Decimal(sold['evaluation']['total_return']) == Decimal('-.25')


def guide_protocols(draft):
    root = Path(__file__).resolve().parents[1]
    script = "import {protocolGuide} from './tests/shadowRetryHarness.mjs';import fs from 'node:fs';console.log(JSON.stringify(protocolGuide.buildSyntheticProtocols(JSON.parse(fs.readFileSync(0,'utf8')))));"
    value = subprocess.run(['node', '--input-type=module', '-e', script], input=json.dumps(draft),
                           text=True, capture_output=True, timeout=15, cwd=root / 'apps/web')
    assert value.returncode == 0, value.stderr
    return json.loads(value.stdout)


@pytest.mark.skipif(sys.platform != 'linux', reason='Managed SESSION_SYNTHETIC only Linux validated')
@pytest.mark.parametrize('scenario', ['holding_suspension', 'drawdown_exact'])
def test_guide_actual_api_supervised_matching_report_and_repeat(tmp_path, monkeypatch, scenario):
    from fastapi.testclient import TestClient
    from apps.api.main import create_app
    from apps.api.workbench_writer import RuntimeWriter
    from apps.api import shadow_runtime
    from apps.api.data import demo_payload
    from tests.test_reference_data import reference_payload
    from tests.test_models import train_model
    from tests.test_portfolio_research import ok

    now = [datetime(2026, 10, 10, 8, 0, tzinfo=timezone.utc)]
    monkeypatch.setattr(shadow_runtime, 'clock', lambda: now[0])
    zero = scenario == 'drawdown_exact'
    raw = demo_payload().model_dump(mode='json')
    raw['rows'] = [r for r in raw['rows'] if r['symbol'] == SYMBOL]
    dates = sorted({r['date'] for r in raw['rows']})
    for row in raw['rows']:
        price = '9' if zero and row['date'] >= dates[64] else '10'
        row.update(open=price, close=price, high='11', low='8', volume=1000 if zero else 500,
                   limit_down_price='7', limit_up_price='12', trade_status='TRADING')
        if not zero and row['date'] == dates[64]: row.update(trade_status='SUSPENDED', volume=0)
    with RuntimeWriter(tmp_path / 'fresh-runtime'):
      app = create_app(tmp_path / 'fresh-runtime')
      with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        reference = reference_payload(raw)
        if not zero:
            reference['instruments'][0]['status_history'][0]['effective_to'] = dates[64]
            reference['instruments'][0]['status_history'].extend([
                {'effective_from': dates[64], 'effective_to': dates[65], 'available_at': '2024-01-01T00:00:00+08:00', 'status': 'SUSPENDED'},
                {'effective_from': dates[65], 'available_at': '2024-01-01T00:00:00+08:00', 'status': 'TRADING'},
            ])
        ref = ok(client, '/data/reference-versions', reference)
        raw['reference_version_id'] = ref['id']
        data = ok(client, '/datasets/import', raw)
        training = copy.deepcopy(raw)
        training.update(name='past-only flat synthetic training', source='owned-synthetic-exit-test')
        training['rows'] = [r for r in raw['rows'] if r['date'] <= dates[49]]
        training = ok(client, '/datasets/import', training)
        model = train_model(client, app, {'dataset_id': training['id'], 'factors': ['momentum'],
                                        'lookback': 2, 'horizon': 1, 'candidate_alphas': [1.0]}).json()
        assert model['status'] == 'COMPLETED', model
        frozen, _ = prepared(zero_fees=zero)
        policy = frozen['policy']
        policy.update(valid_until=dates[-1] + 'T23:59:00+08:00')
        policy = ok(client, '/portfolio-policies', policy)
        rules = frozen['rules']
        for rule in rules['rules']:
            rule.update(effective_from=dates[0], effective_to=(date.fromisoformat(dates[-1]) + timedelta(days=1)).isoformat(),
                        available_at='2024-01-01T00:00:00+08:00')
        rules = ok(client, '/portfolio-rules', rules)
        actions = frozen['action_version']
        actions.update(available_at='2024-01-01T00:00:00+08:00')
        for coverage in actions['coverage']: coverage.update(coverage_start=dates[0], coverage_end=dates[-1])
        actions = ok(client, '/portfolio-actions', actions)
        flows = frozen['flow_version']
        flows.update(coverage_start=dates[0], coverage_end=dates[-1])
        flows = ok(client, '/portfolio-flows', flows)
        account = ok(client, '/shadow-accounts', {'name': '合成退出手算验收', 'mode': 'BACKFILL',
                                                 'initial_cash': '10000' if zero else '10005'})
        rp = ok(client, '/report-policies', {'enabled_periods': ['DAILY'], 'timezone': 'Asia/Shanghai',
                  'week_boundary': 'MONDAY', 'month_boundary': 'CALENDAR_MONTH', 'valuation_cutoff': '16:00:00',
                  'fee_basis': 'AFTER_COST', 'cashflow_method': 'SEGMENTED_TWR', 'delivery_scope': 'IN_APP'})
        draft = {'start': dates[62], 'end': dates[66], 'scheduled': '16:00', 'latest': '18:00',
                 'late': 'DEFER', 'age': '7200', 'budget': '5', 'scheduleId': '合成每日', 'scheduleVersion': '1',
                 'frequency': '1', 'exitId': '手算退出', 'exitVersion': '1',
                 'kind': 'UNIT_NAV_DRAWDOWN' if zero else 'MAX_HOLDING_SESSIONS', 'percent': '10', 'holding': '1'}
        protocols = guide_protocols(draft)
        config = {'name': '向导实际退出验收', 'account_id': account['id'], 'model_experiment_id': model['id'],
                  'policy_id': policy['id'], 'rules_id': rules['id'], 'action_version_id': actions['id'],
                  'flow_version_id': flows['id'], 'reference_version_id': ref['id'], 'report_policy_id': rp['id'],
                  'compute_mode': 'SESSION_SYNTHETIC', **protocols}
        strategy = ok(client, '/shadow-strategies', config)
        ok(client, '/shadow-observations', {'strategy_version': strategy['id'], 'snapshot_id': data['id']})
        runs, reports = [], []
        for day in dates[62:67]:
            disk_guard(tmp_path)
            now[0] += timedelta(seconds=1)
            run = ok(client, '/shadow-runs', {'strategy_version': strategy['id'], 'trade_date': day})
            assert run['status'] == 'COMPLETED' and run['result']['effective_forward_days'] == 0
            assert run['compute_process']['persistent_session'] is True
            assert run['compute_process']['process_scope']['local_descendants_empty'] is True
            repeat = ok(client, '/shadow-runs', {'strategy_version': strategy['id'], 'trade_date': day})
            assert repeat == run
            if runs:
                prefix = runs[-1]['result']['canonical_ledger']
                assert run['result']['canonical_ledger'][:len(prefix)] == prefix
            runs.append(run)
            report = ok(client, '/shadow-reports', {'strategy_version': strategy['id'], 'period': 'DAILY', 'period_date': day})
            assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
            reports.append(report)
        first, bought, signal, sold, after = [r['result'] for r in runs]
        assert first['report'] is None
        balance(bought, '0.00' if zero else '5000.00', 1000 if zero else 500, '10000.00', '0.00' if zero else '5.00')
        assert signal['canonical_fills'] == bought['canonical_fills']
        balance(sold, '9000.00' if zero else '9992.50', 0, '9000.00' if zero else '9992.50', '0.00' if zero else '12.50')
        assert sold['report']['exit_state']['status'] == 'COMPLETED'
        assert after['canonical_fills'] == sold['canonical_fills']
        final_daily = reports[3]['content']['daily_records'][0]
        assert final_daily['fills'][0]['side'] == 'SELL'
        assert final_daily['nav']['cash_cny'] == ('9000.00' if zero else '9992.50')
        assert Decimal(reports[3]['content']['fees_cny']) == (Decimal(0) if zero else Decimal('7.5'))
        assert not reports[3]['content']['live_permission']
        review = ok(client, '/shadow-reviews', {'strategy_version': strategy['id']})
        assert review['content']['effective_real_observation_days'] == 0
        supervisor = client.get('/api/v1/shadow-runs/' + runs[-1]['id'] + '/supervisor')
        assert supervisor.status_code == 200, supervisor.text
        health = client.get('/api/v1/shadow-accounts/' + account['id'] + '/health')
        assert health.status_code == 200 and health.json()['integrity']['status'] == 'VERIFIED'
        listed = client.get('/api/v1/daily-runs', params={'strategy_version': strategy['id']}).json()['items']
        assert len(listed) == 5 and all(r['fence'] == 1 for r in listed)
        (tmp_path / 'actual-guide-api-evidence.json').write_text(json.dumps(
            {'synthetic_only': True, 'draft': draft, 'protocols': protocols, 'runs': runs,
             'daily_reports': reports, 'review': review, 'health': health.json()}, ensure_ascii=False, indent=2))
