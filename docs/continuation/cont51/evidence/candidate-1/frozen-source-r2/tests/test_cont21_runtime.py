"""Persistent missing-session reconciliation; no invented historical decisions."""
import json
from datetime import timedelta

import pytest

from apps.api import shadow_runtime as runtime
from apps.api.core import database
from tests.test_portfolio_research import ok, post
from tests.test_shadow_runtime import (prepare_shadow, daily, prepare_live,
                                       live_observe, set_live_day)


def recover(client, fixture, index, reason='reconcile missed bookkeeping only'):
    return post(client, '/shadow-strategies/' + fixture['strategy']['id'] + '/recover',
                {'reason': reason, 'through_date': fixture['dates'][index]})


def runs(client, fixture):
    response = client.get('/api/v1/daily-runs', params={'strategy_version': fixture['strategy']['id']})
    assert response.status_code == 200, response.text
    return response.json()['items']


def persisted(app, fixture):
    with database(app.state.var_dir) as c:
        return json.loads(c.execute('SELECT state FROM shadow_strategies WHERE id=?',
                                   (fixture['strategy']['id'],)).fetchone()[0])


def paused(client, fixture):
    response = client.get('/api/v1/shadow-accounts/' + fixture['account']['id'] + '/health')
    assert response.status_code == 200, response.text
    return response.json()


def test_auto_recovery_preserves_same_account_prefix_and_missing_day_no_decision(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    first = daily(client, f, 62)
    assert first.status_code == 200, first.text
    second = daily(client, f, 64)
    assert second.status_code == 200, second.text
    assert second.json()['status'] == 'COMPLETED'
    history = runs(client, f)
    missed = next(r for r in history if r['trade_date'] == f['dates'][63])
    assert missed['status'] == 'RECONCILED_MISSING'
    assert missed.get('actual_decision_at') is None and missed.get('decision_id') is None
    assert missed.get('recovered_at')
    assert all(fill['date'] != f['dates'][63] for fill in second.json()['result']['report']['fills'])
    original = first.json()['result']['canonical_ledger']
    assert second.json()['result']['canonical_ledger'][:len(original)] == original
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM shadow_accounts').fetchone()[0] == 1
        assert c.execute('SELECT COUNT(*) FROM shadow_strategies').fetchone()[0] == 1
    assert len(history) == 3


def test_explicit_paused_recovery_duplicate_and_restart_do_not_repeat_economic_effects(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'operator investigates missed session'})
    response = recover(client, f, 63)
    assert response.status_code == 200, response.text
    before = persisted(app, f)
    recorded = runs(client, f)
    assert next(r for r in recorded if r['trade_date'] == f['dates'][63])['status'] == 'RECONCILED_MISSING'
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT paused FROM shadow_accounts WHERE id=?', (f['account']['id'],)).fetchone()[0] == 1
    repeated = recover(client, f, 63)
    assert repeated.status_code == 200, repeated.text
    runtime.init_db(app.state.var_dir)
    restarted = recover(client, f, 63)
    assert restarted.status_code == 200, restarted.text
    assert persisted(app, f) == before
    assert runs(client, f) == recorded
    blocked = daily(client, f, 64)
    assert blocked.json()['status'] == 'PAUSED'
    ok(client, '/runtime/resume', {'account_id': f['account']['id'], 'reason': 'ledger checked, resume same version'})
    continued = daily(client, f, 64)
    assert continued.status_code == 200 and continued.json()['status'] == 'COMPLETED', continued.text


def test_synthetic_recovery_rejects_current_future_and_later_accepts_strictly_past(client, app, monkeypatch):
    f = prepare_live(client, app, monkeypatch)
    live_observe(client, app, f, 62)
    assert daily(client, f, 62).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'simulate stopped process'})
    set_live_day(f, 63)
    before = persisted(app, f)
    assert recover(client, f, 63).status_code == 409
    assert recover(client, f, 64).status_code == 409
    assert persisted(app, f) == before
    set_live_day(f, 64)
    response = recover(client, f, 63)
    assert response.status_code == 200, response.text
    recovered = next(r for r in runs(client, f) if r['trade_date'] == f['dates'][63])
    assert recovered['status'] == 'RECONCILED_MISSING' and recovered.get('decision_id') is None


def test_recovery_clock_regression_does_not_change_ledger(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'check clock'})
    state = persisted(app, f)
    old_runs = runs(client, f)
    f['clock'][0] -= timedelta(days=1)
    response = recover(client, f, 63)
    assert response.status_code == 409, response.text
    assert persisted(app, f) == state and runs(client, f) == old_runs


def test_closed_dates_are_not_fabricated_reconciled_trading_sessions(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'calendar gap'})
    response = recover(client, f, 67)
    assert response.status_code == 200, response.text
    history = runs(client, f)
    reconciled = [r for r in history if r['status'] == 'RECONCILED_MISSING']
    assert {r['trade_date'] for r in reconciled} == set(f['dates'][63:68])
    assert all(r.get('actual_decision_at') is None and r.get('decision_id') is None for r in reconciled)


def test_old_quote_late_arrival_never_invents_fill_on_recovered_day(client, app, monkeypatch):
    f = prepare_live(client, app, monkeypatch)
    live_observe(client, app, f, 62)
    assert daily(client, f, 62).status_code == 200
    accepted_before = persisted(app, f)['accepted_rows']
    assert accepted_before and all('ingested_at' in row for row in accepted_before)
    set_live_day(f, 64)
    # This snapshot contains old quotes for the missed day, but was received now.
    live_observe(client, app, f, 64)
    response = daily(client, f, 64)
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'COMPLETED'
    result = response.json()['result']
    accepted_after = {(row['symbol'], row['date']): row for row in persisted(app, f)['accepted_rows']}
    assert all(accepted_after[(row['symbol'], row['date'])] == row for row in accepted_before)
    assert all(fill['date'] != f['dates'][63] for fill in result['report']['fills'])
    missed = next(r for r in runs(client, f) if r['trade_date'] == f['dates'][63])
    assert missed['status'] == 'RECONCILED_MISSING' and missed.get('actual_decision_at') is None


def test_withdrawn_observation_blocks_recovery_without_state_changes(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'withdrawal review'})
    state, before = persisted(app, f), runs(client, f)
    ok(client, '/data/snapshots/' + f['data']['id'] + '/withdraw',
       {'expected_sha256': f['data']['sha256'], 'reason': 'source no longer authorized'})
    response = recover(client, f, 63)
    assert response.status_code == 409, response.text
    assert persisted(app, f) == state and runs(client, f) == before


def test_recovered_day_report_and_review_never_claim_actual_decision_or_real_day(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    response = daily(client, f, 64)
    assert response.status_code == 200 and response.json()['status'] == 'COMPLETED', response.text
    report = ok(client, '/shadow-reports', {'strategy_version': f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][63]})
    assert report['content']['total_return'] is None
    review = ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})
    assert review['content']['effective_real_observation_days'] == 0
    original = next(r for r in runs(client, f) if r['trade_date'] == f['dates'][63])
    linked = next(r for r in review['content']['daily_records'] if r['run_id'] == original['id'])
    assert linked['actual_decision_at'] is None
    assert linked['observation_exclusion_reasons'] and not linked['effective_real_observation_day']


def test_only_owner_can_reconcile_missing_sessions(client, app, monkeypatch):
    f = prepare_shadow(client, app, monkeypatch)
    assert daily(client, f, 62).status_code == 200
    for role in ('researcher', 'viewer', 'research_worker', 'library_worker', 'evaluator'):
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens[role]
        response = recover(client, f, 63)
        assert response.status_code == 403, (role, response.text)
    client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']


def test_backfill_recovery_cannot_advance_past_actual_server_day(client, app, monkeypatch):
    # Build the trained inputs without a future recorded arrival, then register
    # a distinct BACKFILL account at the actual synthetic server date.
    f = prepare_shadow(client, app, monkeypatch, mode='SYNTHETIC_SHADOW')
    set_live_day(f, 64)
    f['account'] = ok(client, '/shadow-accounts', {'name': 'bounded backfill', 'mode': 'BACKFILL', 'initial_cash': '100000'})
    f['strategy'] = ok(client, '/shadow-strategies', {**f['config'], 'account_id': f['account']['id']})
    ok(client, '/shadow-observations', {'strategy_version': f['strategy']['id'], 'snapshot_id': f['data']['id']})
    first = daily(client, f, 62)
    assert first.status_code == 200, first.text
    ok(client, '/shadow-accounts/' + f['account']['id'] + '/pause', {'reason': 'bound historical bookkeeping'})
    before = persisted(app, f)
    response = recover(client, f, 65)
    assert response.status_code == 409, response.text
    assert persisted(app, f) == before
    allowed = recover(client, f, 64)
    assert allowed.status_code == 200, allowed.text


def test_genuine_old_market_revision_remains_rejected_after_gap_reconciliation(client, app, monkeypatch):
    from decimal import Decimal
    f = prepare_live(client, app, monkeypatch)
    live_observe(client, app, f, 62)
    first = daily(client, f, 62)
    assert first.status_code == 200, first.text
    prefix = first.json()['result']['canonical_ledger']
    set_live_day(f, 64)
    def alter(rows):
        old = next(row for row in rows if row['date'] == f['dates'][62])
        for field in ('open', 'high', 'low', 'close'):
            old[field] = str(Decimal(str(old[field])) * Decimal('1.01'))
    live_observe(client, app, f, 64, alter=alter)
    response = daily(client, f, 64)
    assert response.status_code == 409, response.text
    assert response.json()['error']['code'] == 'SHADOW_HISTORY_REVISION'
    assert persisted(app, f)['engine_result']['canonical_ledger'][:len(prefix)] == prefix
