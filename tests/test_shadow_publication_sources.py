"""Concurrent governance changes must cover reused, independently received rows.

Self-authored synthetic sources only; actual API registration/withdrawal and
scheduler computation, with no real-forward credit or external connections.
"""
import copy
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from threading import Event

import pytest
from fastapi import HTTPException

from apps.api import shadow_engine, shadow_runtime as runtime
from apps.api.core import database
from apps.api.data import aware, get_dataset_manifest
from tests.test_shadow_receipt_cutoff import (
    advance, observe_published, prepare_received, raw_rows,
)
from test_cont50_data_continuity import accept_all, ok, plan_run, post


def independent_observations(client, app, monkeypatch):
    f, _, old_source, _, _, old_snapshot, _ = prepare_received(
        client, app, monkeypatch, offset=0)
    first = ok(advance(client, f))
    assert first['status'] == 'COMPLETED'
    with database(app.state.var_dir) as c:
        prior = runtime.strategy(c, f['strategy']['id'])['state']
    source = ok(post(client, '/data/source-versions', {
        **{k: old_source['spec'][k] for k in (
            'version', 'mode', 'source', 'license', 'synthetic',
            'reference_version_id', 'units', 'expires_at')},
        'source_id': 'independent-second-synthetic-source',
    }))
    cutoff = aware(f['dates'][63] + 'T16:00:00+08:00')
    f['clock'][0] = cutoff
    run, contents, _ = plan_run(client, source,
        [raw_rows(app, f, f['dates'][0], f['dates'][63])],
        scope_id='independent-second-history')
    assert run['spec']['run_kind'] == 'INITIAL'
    assert run['spec'].get('parent_dataset_id') is None
    accept_all(client, run, contents)
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    observe_published(client, f, published, cutoff)
    assert published['dataset_id'] != old_snapshot['dataset_id']
    return f, old_source, old_snapshot, published, copy.deepcopy(prior)


@pytest.mark.parametrize('change,expected', [
    ('dataset', 'DATASET_REVOKED'),
    ('source', 'SOURCE_UNAVAILABLE'),
    ('source_restore', 'SOURCE_VERSION_CHANGED'),
])
def test_reused_independent_source_revoked_during_compute_blocks_commit(
        client, app, monkeypatch, change, expected):
    f, source, old, current, prior = independent_observations(client, app, monkeypatch)
    entered, release = Event(), Event()
    original = shadow_engine.advance_shadow
    def delayed(**payload):
        entered.set()
        assert release.wait(15)
        return original(**payload)
    monkeypatch.setattr(shadow_engine, 'advance_shadow', delayed)
    # The real scheduler calls advance directly, outside HTTP mutation locking.
    with ThreadPoolExecutor(max_workers=1) as pool:
        future = pool.submit(runtime.advance, app.state.var_dir,
                             f['strategy']['id'], f['dates'][63])
        try:
            assert entered.wait(15)
            if change == 'dataset':
                meta = get_dataset_manifest(app.state.var_dir, old['dataset_id'])
                ok(post(client, f'/data/snapshots/{old["dataset_id"]}/withdraw', {
                    'expected_sha256': meta['sha256'], 'expected_event_id': None,
                    'reason': 'synthetic prior observation withdrawn during compute'}))
            else:
                revoked = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {
                    'expected_event_id': None, 'reason': 'synthetic old source withdrawn'}))
                if change == 'source_restore':
                    ok(post(client, f'/data/source-versions/{source["id"]}/restore', {
                        'expected_event_id': revoked['id'], 'reason': 'cannot reauthorize old receipts'}))
            # Current input remains independently admissible: checking only it
            # cannot detect invalidation of the retained prior prefix.
            assert runtime.admit_snapshot(app.state.var_dir, current['dataset_id'])
            result = client.get('/api/v1/daily-runs', params={
                'strategy_version': f['strategy']['id']}).json()['items']
            assert [r for r in result if r['trade_date'] == f['dates'][63]][0]['status'] == 'RUNNING'
        finally:
            release.set()
        with pytest.raises(HTTPException) as rejected:
            future.result(timeout=20)
    assert rejected.value.detail['code'] == expected
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] == prior
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 1
    runs = client.get('/api/v1/daily-runs', params={
        'strategy_version': f['strategy']['id']}).json()['items']
    failed = next(r for r in runs if r['trade_date'] == f['dates'][63])
    assert failed['status'] == 'FAILED' and failed['blocked_reason'] == expected
    assert failed.get('result') is None and failed.get('actual_decision_at') is None
    retry = advance(client, f, 63)
    assert retry.status_code == 409 and retry.json()['error']['code'] == expected
    assert prior['engine_result']['effective_forward_days'] == 0


def test_independent_reimport_preserves_accepted_receipts_and_once_only_commit(client, app, monkeypatch):
    f, _, _, current, prior = independent_observations(client, app, monkeypatch)
    second = ok(advance(client, f, 63))
    assert second['status'] == 'COMPLETED' and second['snapshot_id'] == current['dataset_id']
    assert second['result']['canonical_fills']
    assert second['reconciliation']['status'] == 'EXACT'
    assert ok(advance(client, f, 63)) == second
    with database(app.state.var_dir) as c:
        state = runtime.strategy(c, f['strategy']['id'])['state']
        assert [r for r in state['accepted_rows'] if r['date'] <= f['dates'][62]] == prior['accepted_rows']
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 2
    report = ok(post(client, '/shadow-reports', {'strategy_version': f['strategy']['id'],
                    'period': 'DAILY', 'period_date': f['dates'][63]}))
    assert client.get('/api/v1/shadow-reports/' + report['id']).json() == report
    review = ok(post(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']}))
    assert review['content']['effective_real_observation_days'] == 0
    assert second['result']['effective_forward_days'] == 0
    assert second['result']['live_authorized'] is False


def test_governance_after_final_check_waits_for_atomic_commit(client, app, monkeypatch):
    from apps.api import security
    f, source, _, _, _ = independent_observations(client, app, monkeypatch)
    computed, checked, release = Event(), Event(), Event()
    attempted, acquired = Event(), Event()
    engine, active, api_database = (shadow_engine.advance_shadow,
                                   runtime._active_sources, security.database)
    def compute(**payload):
        result = engine(**payload)
        computed.set()
        return result
    def final_check(c, var, strategy):
        active(c, var, strategy)
        if computed.is_set():
            checked.set()
            assert release.wait(15)
    @contextmanager
    def observed_database(*args, **kwargs):
        # HTTP idempotency reaches the business DB before the route's
        # account_coordinator. Observe the first actual admission boundary.
        attempted.set()
        with api_database(*args, **kwargs) as c:
            acquired.set()
            yield c
    monkeypatch.setattr(shadow_engine, 'advance_shadow', compute)
    monkeypatch.setattr(runtime, '_active_sources', final_check)
    monkeypatch.setattr(security, 'database', observed_database)
    with ThreadPoolExecutor(max_workers=2) as pool:
        run = pool.submit(runtime.advance, app.state.var_dir,
                          f['strategy']['id'], f['dates'][63])
        try:
            assert checked.wait(15)
            withdrawal = pool.submit(post, client, f'/data/source-versions/{source["id"]}/withdraw', {
                'expected_event_id': None, 'reason': 'after final check must wait for commit'})
            assert attempted.wait(15)
            assert not acquired.is_set() and not withdrawal.done()
            # Independent SQLite connection also cannot acquire a write txn.
            # No SQL data mutations are attempted; rollback/close in all cases.
            probe = sqlite3.connect(app.state.var_dir / 'business.sqlite', timeout=0)
            try:
                with pytest.raises(sqlite3.OperationalError, match='locked'):
                    probe.execute('BEGIN IMMEDIATE')
            finally:
                probe.rollback()
                probe.close()
        finally:
            release.set()
        completed = run.result(timeout=20)
        assert completed['status'] == 'COMPLETED'
        ok(withdrawal.result(timeout=20))
    assert acquired.is_set()
    assert completed['result']['effective_forward_days'] == 0
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM shadow_events WHERE account_id=? AND kind='DAILY_RUN_COMMITTED'",
                         (f['account']['id'],)).fetchone()[0] == 2
    blocked = advance(client, f, 63)
    assert blocked.status_code == 409 and blocked.json()['error']['code'] == 'SOURCE_UNAVAILABLE'
