"""Derived reports may advance only their own audit append, never ledger state."""
from concurrent.futures import ThreadPoolExecutor
import json
import sqlite3
import uuid

import pytest

from apps.api import shadow_sessions, shadow_runtime, workbench_writer
from apps.api.core import database
from tests.test_shadow_explicit_retry import managed, fail_day
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post
from tests.test_shadow_exit_acceptance import bounded_run


def report_body(f, identifier=None):
    return {'strategy_version': identifier or f['strategy']['id'], 'period': 'DAILY', 'period_date': f['dates'][62]}


def audit_count(app):
    with database(app.state.var_dir) as c:
        return c.execute("SELECT count(*) FROM shadow_events WHERE kind='REPORT_CREATED'").fetchone()[0]


def test_account_anchor_handles_old_version_concurrency_and_response_loss(managed):
    client, app, f = managed
    first = daily(client, f, 62).json()
    session = shadow_sessions.get(app.state.var_dir, first['id'])
    unchanged = session.anchor.copy()
    future = post(client, '/shadow-reports', {**report_body(f), 'period_date': '2026-10-11'})
    assert future.status_code == 422 and future.json()['error']['code'] == 'SHADOW_REPORT_PERIOD_NOT_ELAPSED'
    assert session.state == 'CHECKPOINTED' and session.anchor == unchanged and audit_count(app) == 0
    old = next(s['id'] for s in client.get('/api/v1/shadow-strategies').json()['items'] if s['id'] != f['strategy']['id'])
    # Old IN_PROCESS report appends to the same account as the active SESSION.
    ok(client, '/shadow-reports', report_body(f, old))
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies = list(pool.map(lambda _: post(client, '/shadow-reports', report_body(f)), range(2)))
    assert [r.status_code for r in replies] == [201, 201]
    assert replies[0].json()['id'] == replies[1].json()['id']
    headers = {'Idempotency-Key': str(uuid.uuid4())}
    response = client.post('/api/v1/shadow-reports', json=report_body(f), headers=headers)
    assert response.status_code == 201
    count = audit_count(app)
    # Simulate a caller that did not receive the successful response, same key.
    again = client.post('/api/v1/shadow-reports', json=report_body(f), headers=headers)
    assert again.json() == response.json() and again.headers['X-Idempotent-Replay'] == 'true'
    assert audit_count(app) == count == 4
    ok(client, '/shadow-reviews', {'strategy_version': f['strategy']['id']})
    assert client.get('/api/v1/shadow-runs/' + first['id'] + '/supervisor').status_code == 200
    second = daily(client, f, 63)
    assert second.status_code == 200, second.text
    assert second.json()['result']['canonical_ledger'][:len(first['result']['canonical_ledger'])] == first['result']['canonical_ledger']
    assert second.json()['result']['effective_forward_days'] == 0


def test_disabled_report_is_an_anchor_preserving_noop(managed):
    client, app, f = managed
    disabled = ok(client, '/report-policies', {**f['report_policy']['content'], 'enabled_periods': []})
    ok(client, '/shadow-strategies/' + f['strategy']['id'] + '/report-policy',
       {'report_policy_id': disabled['id'], 'reason': 'explicit synthetic no-report policy before first run'})
    first = daily(client, f, 62).json()
    session = shadow_sessions.get(app.state.var_dir, first['id'])
    before = session.anchor.copy()
    result = ok(client, '/shadow-reports', report_body(f))
    assert result['status'] == 'DISABLED'
    assert session.anchor == before and session.state == 'CHECKPOINTED' and audit_count(app) == 0
    assert daily(client, f, 63).status_code == 200


@pytest.mark.parametrize('fault,durable', [
    ('prior_tamper', False), ('financial_mutation', False), ('wrong_audit', False),
    ('prepare_ack_lost', False), ('commit_ack_lost', True),
    ('supervisor_dies_prepared', True), ('commit_fails', False),
])
def test_report_cannot_adopt_unknown_state_or_uncertain_commit(managed, monkeypatch, tmp_path, fault, durable):
    client, app, f = managed
    first = daily(client, f, 62).json()
    session = shadow_sessions.get(app.state.var_dir, first['id'])
    anchor = session.anchor.copy()
    store = shadow_runtime._store_report
    event = shadow_runtime.event
    rpc = shadow_sessions.Session.rpc
    commit = workbench_writer.OwnerConnection.commit
    prepare = shadow_sessions.Session.prepare_report
    target = []
    if fault == 'prior_tamper':
        with database(app.state.var_dir) as c:
            c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?', ('synthetic unacknowledged change', f['account']['id']))

    def changed(c, kind, content):
        result = store(c, kind, content)
        if fault == 'financial_mutation':
            c.execute('UPDATE shadow_accounts SET reason=? WHERE id=?', ('forbidden control change', f['account']['id']))
        return result

    def wrong(c, account, kind, data):
        return event(c, account, 'UNRELATED_MUTATION' if fault == 'wrong_audit' and kind == 'REPORT_CREATED' else kind, data)

    def interrupted(self, op, **fields):
        reply = rpc(self, op, **fields)
        if fault == 'prepare_ack_lost' and op == 'REPORT_PREPARE' or fault == 'commit_ack_lost' and op == 'COMMIT':
            raise OSError('synthetic report acknowledgment lost')
        if fault == 'supervisor_dies_prepared' and op == 'REPORT_PREPARE':
            self.child.kill(); self.child.wait(timeout=3)
        return reply

    def prepared(self, c, *args):
        changed = prepare(self, c, *args)
        if fault == 'commit_fails': target.append(c)
        return changed

    def rejected(self):
        if target and self is target[0]:
            target.clear()
            raise sqlite3.OperationalError('synthetic report commit rejection')
        return commit(self)

    with monkeypatch.context() as m:
        m.setattr(shadow_runtime, '_store_report', changed)
        m.setattr(shadow_runtime, 'event', wrong)
        m.setattr(shadow_sessions.Session, 'rpc', interrupted)
        m.setattr(shadow_sessions.Session, 'prepare_report', prepared)
        m.setattr(workbench_writer.OwnerConnection, 'commit', rejected)
        response = post(client, '/shadow-reports', report_body(f))
    assert response.status_code >= 400, response.text
    assert session.state == 'UNKNOWN' and session.anchor == anchor
    assert audit_count(app) == int(durable)
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT count(*) FROM shadow_report_objects WHERE kind='REPORT'").fetchone()[0] == int(durable)
        saved = json.loads(c.execute('SELECT content FROM shadow_daily_runs WHERE id=?', (first['id'],)).fetchone()[0])
        assert saved['result'] == first['result']
    assert daily(client, f, 63).status_code == 409
    preview = client.get('/api/v1/shadow-runs/' + first['id'] + '/recovery-preview').json()
    assert preview['recovery_allowed'] is False
    (tmp_path / 'report-fault-evidence.json').write_text(json.dumps(
        {'fault': fault, 'response_status': response.status_code, 'response': response.json(),
         'report_durable': durable, 'supervisor_state': session.state, 'recovery_allowed': False}, indent=2))


def test_failed_task_report_rejected_without_poisoning_explicit_retry(managed, monkeypatch, tmp_path):
    client, app, f = managed
    run, session = fail_day(managed, monkeypatch, tmp_path)
    response = post(client, '/shadow-reports', report_body(f))
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_SESSION_REPORT_BUSY'
    assert session.state == 'FAILURE_CHECKPOINTED' and audit_count(app) == 0
    preview = client.get('/api/v1/shadow-runs/' + run + '/recovery-preview')
    assert preview.status_code == 200 and preview.json()['recovery_allowed']
