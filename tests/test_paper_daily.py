"""Actual API paths, self-authored rows and explicitly injected test clocks only."""
import copy
import uuid
from decimal import Decimal

import pytest

from apps.api import paper_forward as paper, data_continuity as paging, data
from apps.api.core import database
from test_cont50_data_continuity import post, ok, plan_run, accept_all, page_body
from test_paper_forward import prepare
from test_portfolio_engine import fixture


def setup(client, monkeypatch, *, synthetic=True, material_gap=None):
    # These clocks are test fixtures, not evidence of real historical reception.
    monkeypatch.setattr(paging, 'now', lambda: '2025-01-06T18:01:00+08:00')
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-06T18:01:00+08:00')
    body, source, _ = prepare(client, synthetic=synthetic)
    if material_gap:
        from apps.api.reference_data import ReferenceImport
        ref = client.get('/api/v1/data/reference-versions/' + source['spec']['reference_version_id']).json()
        ref = {k: v for k, v in ref.items() if k in ReferenceImport.model_fields}
        if material_gap == 'calendar':
            ref['coverage_end'] = '2025-01-06'
            ref['calendar'] = [r for r in ref['calendar'] if r['date'] <= '2025-01-06']
        if material_gap == 'status':
            ref['instruments'][0]['status_history'][0]['effective_to'] = '2025-01-07'
        newref = ok(post(client, '/data/reference-versions', ref))
        source_body = copy.deepcopy(source['spec']); source_body.pop('reference_sha256'); source_body.pop('converter_version')
        source_body.update(version=str(uuid.uuid4()), reference_version_id=newref['id'])
        if material_gap == 'license': source_body.pop('license_evidence')
        source = ok(post(client, '/data/source-versions', source_body))
        warmup = [r for r in fixture('10010.00', body['symbols'], ['10.00', '10.00'])[3] if r['date'] <= '2025-01-06']
        for r in warmup: r.update(amount=str(Decimal(r['close']) * r['volume']), price_type='raw')
        warmup_run, contents, _ = plan_run(client, source, [warmup], scope_id='warmup-gap')
        accept_all(client, warmup_run, contents)
        snapshot = ok(post(client, f'/data/paged-runs/{warmup_run["id"]}/publish'))
        body.update(source_version_id=source['id'], warmup_dataset_id=snapshot['dataset_id'])
    body['planned_start_date'] = '2025-01-07'
    plan = ok(post(client, '/paper-forward-plans', body))['plan']
    rows = [r for r in fixture('10010.00', body['symbols'], ['10.00', '10.00'])[3] if r['date'] == '2025-01-07']
    for row in rows:
        row.update(amount=str(Decimal(row['close']) * row['volume']), price_type='raw')
    monkeypatch.setattr(paging, 'now', lambda: '2025-01-07T15:06:00+08:00')
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-07T18:01:00+08:00')
    return plan, source, rows


def receive(client, source, rows, **changes):
    run, contents, _ = plan_run(client, source, [rows], scope_id='daily-' + str(uuid.uuid4()), **changes)
    receipts = accept_all(client, run, contents)
    return run, receipts


def check(client, plan, run, *, purpose='DAILY_REVIEW', key=None):
    return post(client, f'/paper-forward-plans/{plan["id"]}/daily-checks',
        {'run_id': run['id'], 'business_date': '2025-01-07', 'purpose': purpose}, key)


def test_daily_api_receipts_quality_permissions_and_durable_duplicates(client, app, monkeypatch):
    plan, source, rows = setup(client, monkeypatch)
    run, receipts = receive(client, source, rows)
    key = str(uuid.uuid4()); first = ok(check(client, plan, run, key=key)); content = first['content']
    assert content['material_checks'] == 'ENGINEERING_CHECKS_PASSED'
    assert content['quality']['status'] == 'PASS' and content['status'] == 'BLOCKED'
    assert content['source_review']['material_packet_sha256'] == source['license_evidence_receipt']['packet_sha256']
    assert content['source_review']['authorization_status'] == 'UNVERIFIED'
    assert content['receipts'][0]['received_at'] == receipts[0]['received_at']
    assert all(data.aware(r['server_received_at']) == data.aware(receipts[0]['received_at']) for r in content['timing']['rows'])
    assert content['effective_forward_days'] == 0 and not content['real_runtime_enabled']
    assert ok(check(client, plan, run, key=key)) == first
    second = ok(check(client, plan, run))
    assert second['id'] == first['id'] and second['duplicate']
    assert len(client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records']) == 2
    assert client.get('/api/v1/accounts').json()['items'] == []
    path = f'/api/v1/paper-forward-plans/{plan["id"]}/daily-checks'
    for role in ('researcher', 'viewer', 'research_worker'):
        response = client.post(path, json={'run_id': run['id'], 'business_date': '2025-01-07', 'purpose': 'DAILY_REVIEW'},
            headers={'Authorization': 'Bearer ' + app.state.tokens[role], 'Idempotency-Key': str(uuid.uuid4())})
        assert response.status_code == 403
    forged = {'run_id': run['id'], 'business_date': '2025-01-07', 'purpose': 'DAILY_REVIEW',
        'received_at': '2025-01-07T15:06:00+08:00', 'permission_verified': True}
    assert client.post(path, json=forged, headers={'Idempotency-Key': str(uuid.uuid4())}).status_code == 422


def test_missing_page_then_complete_keeps_both_checks(client, monkeypatch):
    plan, source, rows = setup(client, monkeypatch)
    run, contents, _ = plan_run(client, source, [[rows[0]], [rows[1]]], scope_id='missing-daily')
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    first = ok(check(client, plan, run))
    assert first['content']['run']['received_pages'] == 1
    assert len(first['content']['receipts']) == 1
    assert {'PAPER_DAILY_RUN_INCOMPLETE_OR_INACTIVE', 'PAPER_DAILY_TWO_SYMBOLS_REQUIRED'} <= set(first['content']['issues'])
    ok(post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1)))
    second = ok(check(client, plan, run))
    assert second['id'] != first['id'] and second['content']['material_checks'] == 'ENGINEERING_CHECKS_PASSED'
    assert len(client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records']) == 3


@pytest.mark.parametrize('received,declared,issue', [
    ('2025-01-07T18:01:00+08:00', '2025-01-07T15:05:00+08:00', 'SERVER_RECEIPT_AFTER_CUTOFF'),
    ('2025-01-07T18:02:00+08:00', '2025-01-07T18:01:00+08:00', 'DECLARED_AVAILABILITY_AFTER_CUTOFF'),
    ('2025-01-08T09:00:00+08:00', '2025-01-07T15:05:00+08:00', 'HISTORICAL_BACKFILL_NOT_FORWARD')])
def test_late_and_historical_dates_cannot_claim_forward(client, monkeypatch, received, declared, issue):
    plan, source, rows = setup(client, monkeypatch)
    monkeypatch.setattr(paging, 'now', lambda: received)
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-08T18:01:00+08:00')
    for row in rows: row['available_at'] = declared
    run, receipts = receive(client, source, rows)
    result = ok(check(client, plan, run))['content']
    assert issue in result['issues'] and result['material_checks'] == 'BLOCKED'
    assert result['receipts'][0]['received_at'] == receipts[0]['received_at'] == received
    assert result['timing']['real_forward_day_credit'] == 0


def test_explicit_backfill_and_not_yet_cutoff_are_blocked(client, monkeypatch):
    plan, source, rows = setup(client, monkeypatch); run, _ = receive(client, source, rows)
    assert 'HISTORICAL_BACKFILL_NOT_FORWARD' in ok(check(client, plan, run, purpose='HISTORICAL_BACKFILL'))['content']['issues']
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-07T17:59:00+08:00')
    assert 'PAPER_DECISION_CUTOFF_NOT_REACHED' in ok(check(client, plan, run))['content']['issues']


@pytest.mark.parametrize('gap,code', [('license','LICENSE_MATERIAL_MISSING'),
    ('calendar','CALENDAR_CLOSED_OR_MISSING'), ('status','REFERENCE_HISTORY_MISSING')])
def test_missing_review_material_calendar_or_status_is_explicit(client, monkeypatch, gap, code):
    plan, source, rows = setup(client, monkeypatch, material_gap=gap)
    run, _ = receive(client, source, rows)
    result = ok(check(client, plan, run))['content']
    assert code in result['issues'] and result['material_checks'] == 'BLOCKED'
    assert result['status'] == 'BLOCKED' and result['effective_forward_days'] == 0


def test_withdrawal_rechecked_with_new_key_and_original_history_retained(client, monkeypatch):
    plan, source, rows = setup(client, monkeypatch); run, _ = receive(client, source, rows)
    key = str(uuid.uuid4()); first = ok(check(client, plan, run, key=key))
    removed = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id': None, 'reason': 'synthetic daily test'}))
    assert ok(check(client, plan, run, key=key)) == first  # Historical response, not re-admission.
    assert first['retry_semantics'] == 'SAME_KEY_REPLAYS_HISTORY_NEW_KEY_RECHECKS'
    second = ok(check(client, plan, run))
    assert second['id'] != first['id'] and 'PAPER_SOURCE_UNAVAILABLE' in second['content']['issues']
    assert second['content']['source_review']['governance']['event_id'] == removed['id']
    assert first['content']['status'] == second['content']['status'] == 'BLOCKED'
    assert len(client.get('/api/v1/paper-forward-plans/' + plan['id']).json()['records']) == 3


def test_rejected_future_availability_remains_visible_without_receipt(client, monkeypatch):
    plan, source, rows = setup(client, monkeypatch)
    for row in rows: row['available_at'] = '2025-01-07T18:01:00+08:00'
    run, contents, _ = plan_run(client, source, [rows], scope_id='rejected-quality')
    response = post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0))
    assert response.status_code == 422 and 'DATA_QUALITY_FAILED' in response.text
    result = ok(check(client, plan, run))['content']
    assert result['receipts'] == [] and result['run']['received_pages'] == 0
    assert 'DATA_QUALITY_FAILED' in result['run']['recent_error_codes']
    assert 'PAPER_DAILY_RUN_INCOMPLETE_OR_INACTIVE' in result['issues']


@pytest.mark.parametrize('change,code', [('status','STATUS_MISMATCH'), ('action','PAPER_ACTION_OR_ADJUSTMENT_UNSUPPORTED'), ('missing_symbol','PAPER_DAILY_TWO_SYMBOLS_REQUIRED')])
def test_complete_raw_receipts_do_not_prove_daily_quality(client, monkeypatch, change, code):
    plan, source, rows = setup(client, monkeypatch)
    if change == 'status': rows[0]['trade_status'] = 'SUSPENDED'; rows[0]['volume'] = 0; rows[0]['amount'] = '0'
    if change == 'action': rows[0]['company_action'] = 'UNKNOWN'
    if change == 'missing_symbol': rows = rows[:1]
    run, _ = receive(client, source, rows)
    result = ok(check(client, plan, run))['content']
    assert result['run']['status'] == 'READY_TO_PUBLISH' and len(result['receipts']) == 1
    assert code in result['issues'] and result['material_checks'] == 'BLOCKED'


def test_real_label_and_publication_still_not_authorization(client, monkeypatch):
    plan, source, rows = setup(client, monkeypatch, synthetic=False)
    run, _ = receive(client, source, rows)
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    result = ok(check(client, plan, run))['content']
    assert result['run']['publication_dataset_id'] == published['dataset_id']
    assert result['material_checks'] == 'ENGINEERING_CHECKS_PASSED'
    assert result['status'] == 'BLOCKED' and result['source_review']['authorization_status'] == 'UNVERIFIED'
    assert not result['real_runtime_enabled'] and result['effective_forward_days'] == 0


def test_wrong_source_and_raw_corruption_are_not_reviewed_as_valid(client, app, monkeypatch):
    from apps.api import raw_inputs
    plan, source, rows = setup(client, monkeypatch); run, receipts = receive(client, source, rows)
    fake = copy.deepcopy(source['spec']); fake.pop('reference_sha256'); fake.pop('converter_version'); fake['version'] = str(uuid.uuid4())
    other = ok(post(client, '/data/source-versions', fake)); foreign, _ = receive(client, other, rows)
    assert 'PAPER_DAILY_SOURCE_MISMATCH' in ok(check(client, plan, foreign))['content']['issues']
    raw, _ = raw_inputs.raw_content(app.state.var_dir, receipts[0]['raw_file_id'])
    with (raw_inputs.raw_folder(app.state.var_dir) / (raw['raw_sha256'] + '.bin')).open('ab') as stream:
        stream.write(b'new-test-only-corruption')
    result = ok(check(client, plan, run))['content']
    assert 'RAW_INTEGRITY' in result['issues'] and result['material_checks'] == 'BLOCKED'


def test_review_store_fault_rolls_back_and_capacity_keeps_prior_history(client, app, monkeypatch):
    plan, source, rows = setup(client, monkeypatch); run, _ = receive(client, source, rows)
    original = paper.store
    def fail_after_insert(c, kind, content):
        value = original(c, kind, content)
        if kind == 'DAILY_CHECK': raise RuntimeError('test result response before commit')
        return value
    with monkeypatch.context() as m:
        m.setattr(paper, 'store', fail_after_insert)
        assert check(client, plan, run).status_code == 500
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM paper_forward_preparations WHERE kind='DAILY_CHECK'").fetchone()[0] == 0
    first = ok(check(client, plan, run))
    monkeypatch.setattr(paper, 'MAX_RECORD_BYTES', 1)
    assert check(client, plan, run, purpose='HISTORICAL_BACKFILL').status_code == 409
    assert ok(check(client, plan, run))['id'] == first['id']
