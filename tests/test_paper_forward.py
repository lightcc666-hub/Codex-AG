"""Actual API journeys with self-authored material, never a supplier or real grant."""
import copy
import uuid
from decimal import Decimal

import pytest

from apps.api import paper_forward as paper
from apps.api.core import database
from test_cont50_data_continuity import post, ok, plan_run, accept_all
from test_portfolio_engine import fixture


def prepare(client, *, synthetic=True, changed=None):
    _, _, _, rows, reference, rules = fixture('10010.00', ['SH.600000', 'SZ.000001'], ['10.00', '10.00'])
    rows = [r for r in rows if r['date'] <= '2025-01-06']
    for row in rows:
        row.update(amount=str(Decimal(row['close']) * row['volume']), price_type='raw')
    if changed:
        changed(rows)
    if not synthetic:
        # Deliberately false declarations test rejection; these bytes remain self-authored.
        reference.update(synthetic=False, provenance='manual_declaration')
        rules['provenance'] = 'USER_DECLARED_UNVERIFIED'
    ref = ok(post(client, '/data/reference-versions', reference))
    source = ok(post(client, '/data/source-versions', {
        'source_id': 'self-authored-paper-test', 'version': str(uuid.uuid4()),
        'mode': 'SYNTHETIC_PAGED' if synthetic else 'MANUAL_FILE',
        'source': 'self-authored-fixture-not-provider', 'license': 'synthetic-engineering-only',
        'synthetic': synthetic, 'reference_version_id': ref['id'],
        'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'},
        'expires_at': '2099-01-01T00:00:00Z',
        'license_evidence': {'title': '自制测试声明，不是供应商授权', 'source_reference': 'fixture://self-authored',
            'declared_holder': 'synthetic test', 'declared_uses': 'software test only',
            'text': 'Self-authored test materials. No real provider rights asserted.',
            'retention_assertion': 'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'}}))
    run, contents, _ = plan_run(client, source, [rows])
    receipts = accept_all(client, run, contents)
    snapshot = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    rule = ok(post(client, '/portfolio-rules', rules))
    body = {'name': '两证券纸面准备测试', 'source_version_id': source['id'],
        'warmup_dataset_id': snapshot['dataset_id'], 'rules_id': rule['id'],
        'symbols': ['SH.600000', 'SZ.000001'], 'initial_cash': '10010.00',
        'planned_start_date': '2098-01-02', 'cash_buffer': '0', 'max_participation': '1', 'slippage_bps': '0'}
    return body, source, receipts


def run_body():
    return {'assertion': 'SELF_AUTHORED_SYNTHETIC_REHEARSAL_ONLY',
            'signal_date': '2025-01-02', 'end_date': '2025-01-03'}


def test_actual_api_preparation_rehearsal_receipts_hand_cash_and_retry(client):
    body, source, receipts = prepare(client)
    created = ok(post(client, '/paper-forward-plans', body)); plan = created['plan']; check = created['check']['content']
    assert check['status'] == 'BLOCKED' and check['broker_execution_account_required'] is False
    assert check['model_contract']['kind'] == 'FIXED_RULE_NO_TRAINING'
    assert check['warmup']['first_received_at'] == receipts[0]['received_at']
    assert check['warmup']['forward_day_credit'] == 0
    assert check['warmup']['first_received_at'][:10] > '2025-01-06'
    again = ok(post(client, '/paper-forward-plans', body))
    assert again['plan']['duplicate'] and again['plan']['id'] == plan['id']
    path = f'/paper-forward-plans/{plan["id"]}/rehearsals'
    key = str(uuid.uuid4()); result = ok(post(client, path, run_body(), key))
    assert ok(post(client, path, run_body(), key)) == result
    repeated = ok(post(client, path, run_body()))
    assert repeated['duplicate'] and repeated['id'] == result['id']
    content = result['content']; report = content['report']
    assert [x['quantity'] for x in content['target']['orders']] == [500, 500]
    assert all(x['date'] == '2025-01-03' for x in report['fills'])
    assert [x['fee_cny'] for x in report['fills']] == ['5.00', '5.00']
    assert report['metrics']['final_nav_cny'] == '10000.00'
    assert sum(x['cash_delta_cents'] for x in report['ledger']) == 0
    assert content['effective_forward_days'] == 0 and not content['real_runtime_enabled']
    assert client.get('/api/v1/accounts').json()['items'] == []
    assert client.get('/api/v1/shadow-accounts').json()['items'] == []
    assert client.get('/api/v1/accounts/' + plan['id']).status_code == 404
    assert post(client, '/accounts/' + plan['id'] + '/orders', {
        'symbol': 'SH.600000', 'side': 'BUY', 'quantity': 100, 'price': '10.00',
        'trade_date': '2025-01-03'}).status_code == 404
    assert client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records_are_historical_not_current_permission']


def test_real_label_never_obtains_permission_or_rehearsal(client):
    body, _, _ = prepare(client, synthetic=False)
    result = ok(post(client, '/paper-forward-plans', body))
    check = result['check']['content']
    assert check['material_kind'] == 'USER_MATERIALS_UNVERIFIED'
    assert {'MARKET_PERMISSION_UNVERIFIED', 'LICENSE_REVIEW_NOT_CONNECTED',
            'REFERENCE_AND_RULE_AUTHORITY_UNVERIFIED'} <= {i['code'] for i in check['issues']}
    response = post(client, '/paper-forward-plans/' + result['plan']['id'] + '/rehearsals', run_body())
    assert response.status_code == 403 and 'PAPER_TEST_MATERIALS_REQUIRED' in response.text
    forged = {**body, 'permission_verified': True, 'model_experiment_id': 'pretend-model'}
    assert post(client, '/paper-forward-plans', forged).status_code == 422


def test_withdrawal_restore_cannot_revive_plan_and_checks_are_retained(client):
    body, source, _ = prepare(client); plan = ok(post(client, '/paper-forward-plans', body))['plan']
    removed = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw',
                      {'expected_event_id': None, 'reason': 'self-authored withdrawal test'}))
    checked = ok(post(client, f'/paper-forward-plans/{plan["id"]}/checks'))
    assert checked['content']['issues'][0]['code'] == 'PAPER_SOURCE_UNAVAILABLE'
    assert post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body()).status_code == 409
    ok(post(client, f'/data/source-versions/{source["id"]}/restore',
            {'expected_event_id': removed['id'], 'reason': 'test restore cannot reset identity'}))
    response = post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body())
    assert response.status_code == 409  # Source run/plan retains the original event.
    detail = client.get('/api/v1/paper-forward-plans/' + plan['id']).json()
    assert len(detail['records']) == 2 and not detail['real_runtime_enabled']


def test_owner_permissions_and_no_optional_auto_execution(client, app):
    body, _, _ = prepare(client)
    for role in ('researcher', 'viewer', 'research_worker'):
        response = client.post('/api/v1/paper-forward-plans', json=body,
            headers={'Authorization': 'Bearer ' + app.state.tokens[role], 'Idempotency-Key': str(uuid.uuid4())})
        assert response.status_code == 403
    plan = ok(post(client, '/paper-forward-plans', body))['plan']
    assert not any(getattr(r, 'path', '') == '/api/v1/paper-forward-plans/{identifier}/start' for r in app.routes)
    assert post(client, '/paper-forward-plans/' + plan['id'] + '/start').status_code == 405
    assert post(client, '/shadow-accounts', {'name': 'fake real mode', 'mode': 'REAL_PAPER', 'initial_cash': '10010.00'}).status_code == 422
    assert post(client, '/promotion-decisions', {'strategy_id': plan['id'], 'target': 'live', 'evidence': ['test'], 'reason': 'must refuse'}).status_code in (403, 422)


def test_plan_and_check_commit_together_on_failure(client, app, monkeypatch):
    body, _, _ = prepare(client); original = paper.store
    def broken(c, kind, value):
        if kind == 'CHECK':
            raise RuntimeError('injected check publication failure')
        return original(c, kind, value)
    monkeypatch.setattr(paper, 'store', broken)
    assert post(client, '/paper-forward-plans', body).status_code == 500
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM paper_forward_preparations').fetchone()[0] == 0


def test_governance_change_during_computation_prevents_result(client, monkeypatch):
    body, _, _ = prepare(client); plan = ok(post(client, '/paper-forward-plans', body))['plan']
    original = paper.bound_materials; calls = 0
    def changed(var, obj):
        nonlocal calls
        calls += 1
        value = original(var, obj)
        if calls == 2:
            value = copy.deepcopy(value); value['bindings']['source_event_id'] = 'changed-after-compute'
        return value
    monkeypatch.setattr(paper, 'bound_materials', changed)
    response = post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body())
    assert response.status_code == 409 and 'PAPER_MATERIALS_CHANGED' in response.text
    assert len(client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records']) == 1


@pytest.mark.parametrize('field,value', [
    ('symbols', ['SH.600000', 'SH.600036']), ('symbols', ['SH.688001', 'SZ.000001']),
    ('cash_buffer', 'NaN'), ('initial_cash', '0.00'), ('execution', 'BROKER_MARKET_ORDER')])
def test_contract_rejects_invalid_first_use_scope(client, field, value):
    body, _, _ = prepare(client); body[field] = value
    assert post(client, '/paper-forward-plans', body).status_code == 422


def test_unsupported_company_action_never_generates_intents(client):
    body, _, _ = prepare(client, changed=lambda rows: rows[0].update(company_action='DIVIDEND'))
    response = post(client, '/paper-forward-plans', body)
    assert response.status_code == 409 and 'PAPER_ACTION_OR_ADJUSTMENT_UNSUPPORTED' in response.text
    assert client.get('/api/v1/paper-forward-plans').json()['items'] == []


def test_unicode_symbol_rejected_before_any_material_read(client, monkeypatch):
    def unexpected(*args):
        raise AssertionError('must not read material')
    monkeypatch.setattr(paper, 'resolve', unexpected)
    body = {'name': 'unicode fixture', 'source_version_id': 'srcv_' + '0' * 24,
        'warmup_dataset_id': 'absent', 'rules_id': 'pf_rules_' + '0' * 24,
        'symbols': ['SH.600０００', 'SZ.000001'], 'initial_cash': '10000.00',
        'planned_start_date': '2098-01-02', 'cash_buffer': '0', 'max_participation': '1', 'slippage_bps': '0'}
    assert post(client, '/paper-forward-plans', body).status_code == 422


def test_engine_change_and_raw_corruption_refuse_new_result(client, app, monkeypatch):
    from apps.api import raw_inputs
    body, _, receipts = prepare(client); plan = ok(post(client, '/paper-forward-plans', body))['plan']
    with monkeypatch.context() as m:
        m.setattr(paper, 'engine_identity', lambda: '0' * 64)
        response = post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body())
        assert response.status_code == 409 and 'PAPER_PREPARATION_STALE' in response.text
    meta, _ = raw_inputs.raw_content(app.state.var_dir, receipts[0]['raw_file_id'])
    # Append only to this test's new self-authored raw object; preserve corruption.
    with (raw_inputs.raw_folder(app.state.var_dir) / (meta['raw_sha256'] + '.bin')).open('ab') as f:
        f.write(b'corrupt-test-only')
    response = post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body())
    assert response.status_code == 409 and 'RAW_INTEGRITY' in response.text
    assert len(client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records']) == 1


def test_capacity_rejection_preserves_all_prior_records(client, app, monkeypatch):
    body, _, _ = prepare(client); plan = ok(post(client, '/paper-forward-plans', body))['plan']
    with database(app.state.var_dir) as c:
        before = [tuple(r) for r in c.execute('SELECT * FROM paper_forward_preparations ORDER BY id')]
    monkeypatch.setattr(paper, 'MAX_RECORD_BYTES', 1)
    response = post(client, f'/paper-forward-plans/{plan["id"]}/rehearsals', run_body())
    assert response.status_code == 409 and 'PAPER_PREPARATION_CAPACITY' in response.text
    with database(app.state.var_dir) as c:
        assert [tuple(r) for r in c.execute('SELECT * FROM paper_forward_preparations ORDER BY id')] == before


def test_missing_schema_and_triggers_and_damaged_record_refuse():
    import sqlite3
    from fastapi import HTTPException
    with sqlite3.connect(':memory:') as c:
        c.row_factory = sqlite3.Row
        with pytest.raises(HTTPException, match='PAPER_SCHEMA_NOT_PREPARED'):
            paper.prepared_store(c)
        c.execute(paper.SCHEMA['paper_forward_preparations'])
        with pytest.raises(HTTPException, match='PAPER_SCHEMA_INVALID'):
            paper.prepared_store(c)
        for name, ddl in paper.SCHEMA.items():
            if name != 'paper_forward_preparations': c.execute(ddl)
        c.execute('INSERT INTO paper_forward_preparations VALUES(?,?,?,?,?,?)',
                  ('pp_plan_corrupt', 'PLAN', None, 'test', '0' * 64, '{broken'))
        with pytest.raises(HTTPException, match='PAPER_PREPARATION_INTEGRITY'):
            paper.read(c, 'pp_plan_corrupt', 'PLAN')
