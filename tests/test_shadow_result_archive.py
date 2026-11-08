"""Real managed API/ledger tests using only self-authored synthetic data."""
from concurrent.futures import ThreadPoolExecutor
import json
import sys
import uuid
import zlib

import pytest
from fastapi import HTTPException
from apps.api import shadow_result_archive as audit, shadow_inputs as inputs
from apps.api import shadow_unique_packed as packed_unique, shadow_packed_inputs as packed
from apps.api import shadow_runtime as runtime, shadow_engine as engine
from apps.api.core import database, digest
from tests.test_shadow_compute_wire import managed as base
from tests.test_shadow_unique_packed import opt
from tests.test_shadow_runtime import daily
from tests.test_portfolio_research import ok, post

pytestmark = pytest.mark.skipif(sys.platform != 'linux', reason='managed Linux synthetic only')


@pytest.fixture
def managed(base):
    client, app, f = base
    f['config']['result_archive_check'] = audit.CONTRACT
    opt(client, f)
    return base


def counts(app):
    with database(app.state.var_dir) as c:
        return tuple(c.execute(f'SELECT count(*) FROM {t}').fetchone()[0] for t in
                     (packed_unique.BINDINGS, packed_unique.COMMITS, audit.RECORDS, audit.BLOCKS))


def test_real_api_gap_concurrency_exact_bytes_reports_export_and_response_loss(managed, monkeypatch, tmp_path):
    client, app, f = managed; originals = {}; old = audit.store
    def capture(c, s, row, result):
        originals[row['id']] = inputs.encode(result); old(c, s, row, result)
        assert audit.verify(c, s, row, result=result) == originals[row['id']]
    monkeypatch.setattr(audit, 'store', capture)
    first = daily(client, f, 62); assert first.status_code == 200, first.text
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: daily(client, f, 64), range(2)))
    assert all(r.status_code == 200 for r in responses), [r.text for r in responses]
    assert responses[0].json() == responses[1].json() and counts(app)[:3] == (3, 3, 3)
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id'])
        rows = c.execute('SELECT * FROM shadow_daily_runs ORDER BY trade_date').fetchall()
        assert [r['status'] for r in rows] == ['COMPLETED', 'RECONCILED_MISSING', 'COMPLETED']
        for row in rows: assert audit.verify(c, s, row) == originals[row['id']]
        q = packed.shared_capacity(c)
        assert q['used_bindings'] == 3 and q['result_audit']['records'] == 3
        assert q['charged_content_bytes'] == q['unique_packed_v1']['charged_content_bytes'] + q['result_audit']['charged_content_bytes']
        assert q['result_audit']['charged_content_bytes'] < sum(map(len, originals.values()))
        runtime.check_history(c, s['account_id'])
    for endpoint, body in [('/shadow-reports', {'strategy_version':s['id'],'period':'DAILY','period_date':f['dates'][64]}),
                           ('/shadow-reviews', {'strategy_version':s['id']})]:
        key = {'Idempotency-Key':str(uuid.uuid4())}
        response = client.post('/api/v1'+endpoint, json=body, headers=key)
        assert response.status_code == 201, response.text
        assert response.json()['content']['result_archive_contract'] == audit.CONTRACT
        assert client.post('/api/v1'+endpoint, json=body, headers=key).json() == response.json()
        assert client.get('/api/v1'+endpoint+'/'+response.json()['id']).json() == response.json()
    assert response.json()['content']['effective_real_observation_days'] == 0
    # Actual commit succeeds, caller loses the response. Query/replay must read
    # the committed audit, with neither an extra binding nor an extra trade.
    checkpoint = runtime.checkpoint_session
    monkeypatch.setattr(runtime, 'checkpoint_session', lambda *a: (_ for _ in ()).throw(HTTPException(503, 'injected response loss')))
    lost = daily(client, f, 65); assert lost.status_code == 503
    before = counts(app); assert before[:3] == (4, 4, 4)
    monkeypatch.setattr(runtime, 'checkpoint_session', checkpoint)
    assert daily(client, f, 65).status_code == 200 and counts(app) == before
    from apps.api.paper_recovery_bundle import export_bundle, replay_bundle
    ok(client, '/shadow-accounts/'+f['account']['id']+'/pause', {'reason':'synthetic audit export'})
    bundle = export_bundle(app.state.var_dir, s['id'])
    replay = replay_bundle(bundle, expected_sha256=bundle['bundle_sha256'])
    assert replay['status'] == 'EXACT' and replay['effective_real_observation_days'] == 0
    (tmp_path/'journey.json').write_text(json.dumps({'capacity_after_three':q,'commits':4,'real_days':0,'export':'EXACT'}, indent=2))


@pytest.mark.parametrize('phase', ['after_archive', 'after_state'])
def test_atomic_failure_rolls_back_copy_receipt_state_and_ledger(managed, monkeypatch, phase):
    client, app, f = managed
    if phase == 'after_archive':
        old = audit.store
        def fail(*a, **kw): old(*a, **kw); raise HTTPException(409, 'injected publication failure')
        monkeypatch.setattr(audit, 'store', fail)
    else:
        old = runtime.save_run
        def fail(c, row, data, status, **kw):
            if status == 'COMPLETED': raise HTTPException(409, 'injected after state/event before run')
            return old(c, row, data, status, **kw)
        monkeypatch.setattr(runtime, 'save_run', fail)
    response = daily(client, f, 62); assert response.status_code == 409, response.text
    assert counts(app) == (1, 0, 0, 0)  # failed input reservation retained, never erased
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c, f['strategy']['id'])['state'] is None
        assert c.execute("SELECT count(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0] == 0
        assert c.execute('SELECT status FROM shadow_daily_runs').fetchone()[0] == 'FAILED'


@pytest.mark.parametrize('fault', ['block', 'binding', 'missing', 'scope', 'manifest'])
def test_ancestor_damage_blocks_reads_cache_next_day_and_export(managed, fault):
    client, app, f = managed
    key = {'Idempotency-Key':str(uuid.uuid4())}
    body = {'strategy_version':f['strategy']['id'],'trade_date':f['dates'][62]}
    response = client.post('/api/v1/shadow-runs', json=body, headers=key); assert response.status_code == 200
    assert daily(client, f, 63).status_code == 200
    rb = {'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]}
    rk = {'Idempotency-Key':str(uuid.uuid4())}
    report = client.post('/api/v1/shadow-reports', json=rb, headers=rk); assert report.status_code == 201
    ok(client, '/shadow-accounts/'+f['account']['id']+'/pause', {'reason':'before synthetic integrity fault'})
    with database(app.state.var_dir) as c:
        run = response.json()['id']; table = audit.BLOCKS if fault == 'block' else audit.RECORDS
        op = 'delete' if fault == 'missing' else 'update'; trigger = table+'_no_'+op
        c.execute('DROP TRIGGER '+trigger)
        if fault == 'missing': c.execute(f'DELETE FROM {table} WHERE run_id=?', (run,))
        elif fault == 'scope': c.execute(f'UPDATE {table} SET account=? WHERE run_id=?', ('foreign-account',run))
        elif fault == 'block': c.execute(f'UPDATE {table} SET packed=?', (b'broken',))
        else: c.execute(f'UPDATE {table} SET {fault}=? WHERE run_id=?', (b'{}',run))
        c.execute(audit.DDL[trigger])
    before = counts(app)
    for endpoint in ('/daily-runs', '/daily-runs/'+response.json()['id'], '/shadow-reports', '/shadow-reports/'+report.json()['id']):
        assert client.get('/api/v1'+endpoint).status_code == 409, endpoint
    assert client.post('/api/v1/shadow-runs', json=body, headers=key).status_code == 409
    assert client.post('/api/v1/shadow-reports', json=rb, headers=rk).status_code == 409
    assert daily(client, f, 64).status_code == 409 and counts(app) == before
    from apps.api.paper_recovery_bundle import export_bundle
    with pytest.raises(HTTPException): export_bundle(app.state.var_dir, f['strategy']['id'])


def test_modes_permissions_no_unknown_takeover_and_binding(managed, monkeypatch):
    client, app, f = managed
    for role in ('viewer', 'researcher', 'research_worker'):
        assert post(client, '/shadow-strategies', f['config'], app, role).status_code == 403
        assert post(client, '/shadow-runs', {'strategy_version':f['strategy']['id'],'trade_date':f['dates'][62]}, app, role).status_code == 403
    for update in ({'compute_mode':'SESSION_SYNTHETIC'}, {'input_capture':'FROZEN_V1'}, {'result_archive_check':'UNKNOWN'}):
        assert post(client, '/shadow-strategies', {**f['config'],**update}).status_code == 422
    assert daily(client, f, 62).status_code == 200
    with database(app.state.var_dir) as c:
        s = runtime.strategy(c, f['strategy']['id']); row = dict(c.execute('SELECT * FROM shadow_daily_runs').fetchone())
        for field in ('fence', 'account_id', 'strategy_id', 'trade_date'):
            bad = {**row, field:2 if field == 'fence' else 'foreign'}
            with pytest.raises(HTTPException): audit.verify(c, s, bad)
    assert post(client, '/shadow-strategies', {**f['config'],'result_archive_check':'OFF'}).status_code == 409
    from apps.api.shadow_compute import ComputeUnresolved
    monkeypatch.setattr(runtime, 'compute_for_run', lambda *a, **kw: (_ for _ in ()).throw(ComputeUnresolved({'failure_kind':'injected_unknown'})))
    assert daily(client, f, 63).status_code == 409
    before = counts(app)
    unresolved = daily(client, f, 63)
    assert unresolved.status_code == 200 and unresolved.json()['status'] == 'RUNNING'
    assert unresolved.json()['fence'] == 1 and counts(app) == before and before[:3] == (2, 1, 1)


def test_live_shared_bytes_seen_by_all_old_writers_and_quota_rollback(managed, monkeypatch):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    with database(app.state.var_dir) as c:
        q = packed.shared_capacity(c); cost = q['result_audit']['charged_content_bytes']; assert cost > 0
        with monkeypatch.context() as p:
            p.setattr(packed, 'MAX_STORED_BYTES', q['charged_content_bytes'])
            for contract in ('FROZEN_V1', 'FROZEN_PACKED_V2', 'FROZEN_UNIQUE_V1', 'FROZEN_UNIQUE_PACKED_V1'):
                with pytest.raises(HTTPException): packed.require_capacity(c, adding_bytes=1, proposed_contract=contract)
    before = counts(app)
    monkeypatch.setattr(audit, 'MAX_BYTES', cost)
    response = daily(client, f, 63); assert response.status_code == 409, response.text
    assert counts(app)[1:] == before[1:] and counts(app)[0] == before[0]+1


def test_actual_four_legacy_writers_cannot_consume_audit_bytes(managed, monkeypatch):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    versions = []
    for contract in ('FROZEN_V1', 'FROZEN_PACKED_V2', 'FROZEN_UNIQUE_V1', 'FROZEN_UNIQUE_PACKED_V1'):
        account = ok(client, '/shadow-accounts', {'name':'self authored other mode','mode':'BACKFILL','initial_cash':'100000'})
        cfg = {**f['config'], 'account_id':account['id'], 'input_capture':contract, 'result_archive_check':'OFF'}
        s = ok(client, '/shadow-strategies', cfg); versions.append(s['id'])
        ok(client, '/shadow-observations', {'strategy_version':s['id'],'snapshot_id':f['data']['id']})
    with database(app.state.var_dir) as c: q = packed.shared_capacity(c)
    monkeypatch.setattr(packed, 'MAX_STORED_BYTES', q['charged_content_bytes'])
    before = counts(app)
    with ThreadPoolExecutor(max_workers=4) as pool:
        responses = list(pool.map(lambda sid:post(client, '/shadow-runs', {'strategy_version':sid,'trade_date':f['dates'][62]}), versions))
    assert all(r.status_code == 409 and r.json()['error']['code'] == 'SHADOW_INPUT_V2_SHARED_BYTE_BUDGET' for r in responses), [r.text for r in responses]
    assert counts(app) == before


def test_legacy_none_reports_reviews_lists_and_cache_keep_old_semantics(base):
    client, app, f = base
    f['config'].update(name='distinct legacy compatibility version', input_capture='NONE', compute_mode='IN_PROCESS', compute_transport='JSON_V1')
    f['strategy'] = ok(client, '/shadow-strategies', f['config'])
    ok(client, '/shadow-observations', {'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    assert daily(client, f, 62).status_code == 200
    for endpoint, body in [('/shadow-reports', {'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][62]}),
                           ('/shadow-reviews', {'strategy_version':f['strategy']['id']})]:
        key = {'Idempotency-Key':str(uuid.uuid4())}
        response = client.post('/api/v1'+endpoint, json=body, headers=key); assert response.status_code == 201
        assert 'result_archive_contract' not in response.json()['content']
        assert client.get('/api/v1'+endpoint+'/'+response.json()['id']).json() == response.json()
        assert client.get('/api/v1'+endpoint).json()['items'] == [response.json()]
        assert client.post('/api/v1'+endpoint, json=body, headers=key).json() == response.json()
    with database(app.state.var_dir) as c: assert audit.capacity(c)['archive_schema'] == 'ABSENT'


def test_source_revocation_between_compute_and_publication_still_refuses(managed, monkeypatch):
    client, app, f = managed
    assert daily(client, f, 62).status_code == 200
    old = engine.advance_shadow
    def withdraw(**kw):
        result = old(**kw)
        from types import SimpleNamespace
        from apps.api.data import get_dataset_manifest
        from apps.api.data_withdrawals import withdraw as revoke, Withdrawal
        meta = get_dataset_manifest(app.state.var_dir, f['data']['id'])
        revoke(f['data']['id'], Withdrawal(expected_sha256=meta['sha256'],reason='self authored revoke'),
               SimpleNamespace(app=app,state=SimpleNamespace(actor='owner')))
        return result
    monkeypatch.setattr(engine, 'advance_shadow', withdraw)
    before = counts(app)
    assert daily(client, f, 63).status_code == 409
    assert counts(app)[0] == 2 and counts(app)[1:] == before[1:]


def test_fence_changed_during_compute_cannot_create_result_copy(managed, monkeypatch):
    client, app, f = managed; old = engine.advance_shadow
    def changed(**kw):
        result = old(**kw)
        with database(app.state.var_dir) as c:
            c.execute('UPDATE shadow_daily_runs SET fence=fence+1 WHERE strategy_id=?', (f['strategy']['id'],))
        return result
    monkeypatch.setattr(engine, 'advance_shadow', changed)
    assert daily(client, f, 62).status_code == 409 and counts(app) == (1, 0, 0, 0)


@pytest.mark.parametrize('abrupt', [False, True])
def test_new_process_continuation_and_unresolved_crash_remain_distinct(managed, tmp_path, abrupt):
    # Reuse the actual subprocess lifecycle harness; check_history in its new
    # process now necessarily verifies the opt-in result copies as well.
    from tests.test_shadow_unique_packed import test_process_restart_or_unknown_remains_blocked
    test_process_restart_or_unknown_remains_blocked(managed, tmp_path, abrupt)


def test_additive_schema_rolls_back_if_new_plan_rejected(base, monkeypatch):
    client, app, f = base
    cfg = {**f['config'], 'input_capture':packed_unique.CONTRACT, 'compute_mode':'IN_PROCESS',
           'compute_transport':'JSON_V1', 'result_archive_check':audit.CONTRACT}
    monkeypatch.setattr(packed, 'MAX_BINDINGS', 0)
    response = post(client, '/shadow-strategies', cfg)
    assert response.status_code == 409 and response.json()['error']['code'] == 'SHADOW_INPUT_SHARED_PLAN_BUDGET'
    with database(app.state.var_dir) as c: assert audit.capacity(c)['archive_schema'] == 'ABSENT'


@pytest.mark.parametrize('fault', ['trailing', 'bomb', 'wrong_account', 'wrong_sha'])
def test_bounded_decoder_rejects_stream_or_scope_confusion(fault):
    raw = b'self authored' * 100; key = digest(raw); packed_bytes = zlib.compress(raw)
    meta = {'contract':audit.CONTRACT,'account':'self','sha256':key,'raw_bytes':len(raw),'stored_bytes':len(packed_bytes),'codec':'zlib'}
    if fault == 'trailing': packed_bytes += b'tail'
    if fault == 'bomb': packed_bytes = zlib.compress(b'x' * (audit.BLOCK * 2))
    if fault == 'wrong_account': meta['account'] = 'foreign'
    if fault == 'wrong_sha': meta['sha256'] = '0' * 64
    meta['stored_bytes'] = len(packed_bytes)
    with pytest.raises(HTTPException): audit.unpack('self', key, inputs.encode(meta), packed_bytes)


def test_valid_audit_copy_is_not_inline_authority_fallback(managed, tmp_path):
    client, app, f = managed
    run = daily(client, f, 62); assert run.status_code == 200, run.text
    from apps.api import shadow_runtime as runtime
    with database(app.state.var_dir) as c:
        row = c.execute('SELECT * FROM shadow_daily_runs WHERE id=?',(run.json()['id'],)).fetchone()
        s = runtime.strategy(c, f['strategy']['id'])
        assert audit.verify(c, s, row) is not None
        value = json.loads(row['content']); value.pop('result')
        # This intentional fault affects only this newly generated synthetic DB.
        # The valid audit copy remains intact; no repair or migration is attempted.
        value['result_reference'] = {'contract':audit.CONTRACT,'run_id':row['id']}
        c.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(value),row['id']))
    replies = []
    for path, error in (('/daily-runs/'+run.json()['id'],'SHADOW_INPUT_UNIQUE_RESULT_TYPE'),
                        ('/daily-runs','SHADOW_INPUT_UNIQUE_RESULT_TYPE'),
                        ('/shadow-accounts/'+f['account']['id']+'/health','SHADOW_DAILY_COMMIT_INTEGRITY')):
        reply = client.get('/api/v1'+path)
        replies.append({'path':path,'status':reply.status_code,'error':reply.json()['error']['code']})
        (tmp_path/'no_fallback.json').write_text(json.dumps(replies,indent=2))
        assert reply.status_code == 409 and reply.json()['error']['code'] == error, reply.text
    next_day = daily(client, f, 63)
    assert next_day.status_code == 409 and next_day.json()['error']['code'] == 'SHADOW_DAILY_COMMIT_INTEGRITY'
    replies.append({'path':'next_day','status':next_day.status_code,'error':next_day.json()['error']['code']})
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0] == 1
        assert audit.capacity(c)['records'] == 1
    (tmp_path/'no_fallback.json').write_text(json.dumps(replies,indent=2))
