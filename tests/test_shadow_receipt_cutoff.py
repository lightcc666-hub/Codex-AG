"""Actual synthetic paged reception -> publication -> daily API cutoff.

All clocks and market/reference records are self-authored test fixtures. These
tests neither obtain upstream authority nor earn real forward observation days.
"""
from datetime import date, timedelta
from decimal import Decimal
import pytest

from apps.api import data_continuity as paging, reference_data, shadow_runtime as runtime
from apps.api.core import database
from apps.api.data import DailyBar, aware, demo_payload, load_rows
from tests.test_shadow_runtime import prepare_shadow
from test_cont50_data_continuity import accept_all, ok, plan_run, post


def raw_rows(app, f, start, end):
    raw = []
    for row in load_rows(app.state.var_dir, f['data']['id']):
        if start <= row['date'] <= end:
            item = {k: v for k, v in row.items() if k in DailyBar.model_fields
                    and v is not None and k != 'amount_cny'}
            item['amount'] = str(Decimal(row['close']) * row['volume'])
            # This client-supplied value must NEVER replace server reception.
            item['ingested_at'] = '2001-01-01T00:00:00+08:00'
            raw.append(item)
    return raw


def prepare_received(client, app, monkeypatch, *, offset=1, mode='SYNTHETIC_SHADOW', reference_late=False):
    # Reference receipt is test-controlled before the synthetic market dates.
    reference_time = '2024-01-01T00:00:00+08:00'
    if reference_late:
        days = sorted({r.date.isoformat() for r in demo_payload().rows})
        reference_time = days[62] + 'T16:00:01+08:00'
    monkeypatch.setattr(reference_data, 'now', lambda: reference_time)
    f = prepare_shadow(client, app, monkeypatch, mode=mode)
    original_clock = f['clock'][0]
    cutoff = aware(f['dates'][62] + 'T16:00:00+08:00')
    f['clock'][0] = cutoff + timedelta(seconds=offset)
    monkeypatch.setattr(paging, 'now', lambda: f['clock'][0].isoformat())
    source = ok(post(client, '/data/source-versions', {
        'source_id': 'receipt-cutoff-self-authored', 'version': '1',
        'mode': 'SYNTHETIC_PAGED', 'source': 'synthetic-only',
        'license': 'synthetic-engineering-only', 'synthetic': True,
        'reference_version_id': f['config']['reference_version_id'],
        'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'},
        'expires_at': '2099-01-01T00:00:00Z'}))
    raw = raw_rows(app, f, f['dates'][0], f['dates'][62])
    run, contents, _ = plan_run(client, source, [raw])
    receipt = accept_all(client, run, contents)[0]
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    f['clock'][0] = cutoff + timedelta(minutes=1)
    if mode == 'BACKFILL':
        f['clock'][0] = max(f['clock'][0], original_clock + timedelta(minutes=1))
    observation = ok(post(client, '/shadow-observations', {
        'strategy_version': f['strategy']['id'], 'snapshot_id': published['dataset_id']}))
    return f, cutoff, source, run, receipt, published, observation


def advance(client, f, index=62):
    return post(client, '/shadow-runs', {'strategy_version': f['strategy']['id'],
                                        'trade_date': f['dates'][index]})


def observe_published(client, f, published, cutoff):
    f['clock'][0] = cutoff + timedelta(minutes=1)
    return ok(post(client, '/shadow-observations', {
        'strategy_version': f['strategy']['id'], 'snapshot_id': published['dataset_id']}))


def test_declared_early_but_received_after_cutoff_cannot_decide(client, app, monkeypatch):
    f, cutoff, _, _, receipt, published, observation = prepare_received(client, app, monkeypatch)
    rows = load_rows(app.state.var_dir, published['dataset_id'])
    assert all(aware(r['available_at']) < cutoff for r in rows)
    assert all(aware(r['ingested_at']) == aware(receipt['received_at']) > cutoff for r in rows)
    assert aware(observation['received_at']) > aware(receipt['received_at'])
    value = ok(post(client, '/shadow-runs', {'strategy_version': f['strategy']['id']}))
    assert value['status'] == 'WAITING_DATA', value
    assert value['blocked_reason'] == 'RECEIPT_NOT_READY_AT_CUTOFF'
    assert value.get('actual_decision_at') is None and value.get('decision_id') is None
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] is None
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 0


@pytest.mark.parametrize('offset', [-1, 0])
def test_timely_pages_actual_daily_extension_report_and_duplicate(client, app, monkeypatch, offset):
    f, cutoff, source, _, receipt, published, _ = prepare_received(client, app, monkeypatch, offset=offset)
    first = ok(advance(client, f))
    assert first['status'] == 'COMPLETED'
    with database(app.state.var_dir) as c:
        before = runtime.strategy(c, f['strategy']['id'])['state']['accepted_rows']
    assert all(aware(r['ingested_at']) == aware(receipt['received_at']) <= cutoff for r in before)
    next_cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    f['clock'][0] = next_cutoff
    run, contents, _ = plan_run(client, source, [raw_rows(app, f, f['dates'][63], f['dates'][63])],
        run_kind='EXTEND', parent_dataset_id=published['dataset_id'],
        start_date=(date.fromisoformat(f['dates'][62]) + timedelta(days=1)).isoformat())
    next_receipt = accept_all(client, run, contents)[0]
    next_snapshot = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    observe_published(client, f, next_snapshot, next_cutoff)
    second = ok(advance(client, f, 63))
    assert second['status'] == 'COMPLETED'
    assert second['result']['canonical_fills']
    assert second['reconciliation']['status'] == 'EXACT'
    assert second['result']['effective_forward_days'] == 0
    assert second['valid_forward_observation'] is False
    with database(app.state.var_dir) as c:
        after = runtime.strategy(c, f['strategy']['id'])['state']['accepted_rows']
        assert [r for r in after if r['date'] <= f['dates'][62]] == before
        assert all(aware(r['ingested_at']) == aware(next_receipt['received_at'])
                   for r in after if r['date'] == f['dates'][63])
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 2
    assert ok(advance(client, f, 63)) == second
    report = ok(post(client, '/shadow-reports', {'strategy_version': f['strategy']['id'],
                    'period': 'DAILY', 'period_date': f['dates'][63]}))
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    review = ok(post(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']}))
    assert review['content']['effective_real_observation_days'] == 0


def test_reference_received_after_cutoff_also_blocks(client, app, monkeypatch):
    f, cutoff, _, _, receipt, published, _ = prepare_received(client, app, monkeypatch,
                                                               offset=0, reference_late=True)
    rows = load_rows(app.state.var_dir, published['dataset_id'])
    assert aware(receipt['received_at']) == cutoff
    assert all(aware(r['reference_ingested_at']) > cutoff for r in rows)
    value = ok(advance(client, f))
    assert value['status'] == 'WAITING_DATA'
    assert value['blocked_reason'] == 'RECEIPT_NOT_READY_AT_CUTOFF'


def test_partial_timely_universe_cannot_make_partial_decision(client, app, monkeypatch):
    f, _, source, _, _, _, _ = prepare_received(client, app, monkeypatch, offset=0)
    assert ok(advance(client, f))['status'] == 'COMPLETED'
    cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    rows = raw_rows(app, f, f['dates'][0], f['dates'][63])
    late_symbol = rows[-1]['symbol']
    late = [r for r in rows if r['date'] == f['dates'][63] and r['symbol'] == late_symbol]
    timely = [r for r in rows if r not in late]
    f['clock'][0] = cutoff
    run, contents, _ = plan_run(client, source, [timely, late], scope_id='partial-timely')
    from test_cont50_data_continuity import page_body
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    f['clock'][0] = cutoff + timedelta(seconds=1)
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1)))
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    observe_published(client, f, published, cutoff)
    value = ok(advance(client, f, 63))
    assert value['status'] == 'WAITING_DATA'
    assert value['blocked_reason'] == 'RECEIPT_NOT_READY_AT_CUTOFF'
    assert value.get('actual_decision_at') is None
    with database(app.state.var_dir) as c:
        state = runtime.strategy(c, f['strategy']['id'])['state']
        assert state['session_date'] == f['dates'][62]
        assert not state['engine_result']['canonical_fills']


@pytest.mark.parametrize('alter_history', [False, True])
def test_later_reimport_preserves_original_prefix_and_cannot_hide_revision(client, app, monkeypatch, alter_history):
    f, _, source, _, _, _, _ = prepare_received(client, app, monkeypatch, offset=0)
    assert ok(advance(client, f))['status'] == 'COMPLETED'
    with database(app.state.var_dir) as c:
        before = runtime.strategy(c, f['strategy']['id'])['state']['accepted_rows']
    cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    current = raw_rows(app, f, f['dates'][63], f['dates'][63])
    history = raw_rows(app, f, f['dates'][0], f['dates'][62])
    if alter_history:
        history[0]['volume'] += 100
        history[0]['amount'] = str(Decimal(history[0]['close']) * history[0]['volume'])
    f['clock'][0] = cutoff
    run, contents, _ = plan_run(client, source, [current, history], scope_id='repeated-history')
    from test_cont50_data_continuity import page_body
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    f['clock'][0] = cutoff + timedelta(seconds=1)
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1)))
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    observe_published(client, f, published, cutoff)
    value = advance(client, f, 63)
    if alter_history:
        assert value.status_code == 409 and value.json()['error']['code'] == 'SHADOW_HISTORY_REVISION', value.text
    else:
        assert ok(value)['status'] == 'COMPLETED'
    with database(app.state.var_dir) as c:
        after = runtime.strategy(c, f['strategy']['id'])['state']['accepted_rows']
        assert [r for r in after if r['date'] <= f['dates'][62]] == before


def test_explicit_backfill_retains_historical_semantics_and_zero_real_credit(client, app, monkeypatch):
    f, _, _, _, _, published, _ = prepare_received(client, app, monkeypatch, mode='BACKFILL')
    result = ok(advance(client, f))
    assert result['snapshot_id'] == published['dataset_id']
    assert result['mode'] == 'BACKFILL' and result['status'] == 'COMPLETED'
    assert result['result']['effective_forward_days'] == 0
    assert result['real_forward_verified'] is False
