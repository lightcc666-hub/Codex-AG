"""Independent adversarial acceptance tests, authored by a non-implementer.

Scope is software behavior on synthetic fixtures, never market effectiveness.
"""
from __future__ import annotations

import copy
import json
import sqlite3
import time
import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api.core import database, digest, now, uid
from apps.api.main import create_app
from apps.api.platform import create_backup, restore_backup


def write(client, path, payload=None, *, role='owner', key=None, method='post'):
    headers = {'Authorization': 'Bearer '+client.app.state.tokens[role],
               'Idempotency-Key': key or str(uuid.uuid4())}
    return getattr(client, method)('/api/v1'+path, json=payload or {}, headers=headers)


def test_researcher_cannot_raise_project_budget(client):
    assert write(client, '/budgets', {'category': 'experiment', 'limit': '10.00'}, method='put').status_code == 200
    denied = write(client, '/budgets', {'category': 'experiment', 'limit': '999999.00'}, method='put', role='researcher')
    assert denied.status_code == 403
    budget = client.get('/api/v1/budgets').json()['items'][0]
    assert budget['limit'] == '10.00'


def test_uncertain_mutation_survives_restart_without_duplicate_side_effect(tmp_path):
    """Crash after a durable business effect must never cause blind replay."""
    def attach(app):
        @app.post('/api/v1/fault-after-commit')
        def fault():
            with database(app.state.var_dir) as c:
                c.execute('INSERT INTO research_proposals VALUES(?,?,?,?,?,?)',
                          (uid('proposal'), 'committed before response failure', 'exit', '0', 'DRAFT', now()))
            raise RuntimeError('injected crash after domain commit')

    app = create_app(tmp_path/'uncertain')
    attach(app)
    key = str(uuid.uuid4())
    with TestClient(app, raise_server_exceptions=False) as c:
        first = write(c, '/fault-after-commit', key=key)
        assert first.status_code >= 500
    resumed = create_app(app.state.var_dir)
    attach(resumed)
    with TestClient(resumed, raise_server_exceptions=False) as c:
        repeated = write(c, '/fault-after-commit', key=key)
        assert repeated.status_code == 409
        assert repeated.json()['error']['code'] == 'REQUEST_OUTCOME_UNKNOWN'
        status = c.get('/api/v1/request-status/'+key, headers={'Authorization': 'Bearer '+resumed.state.tokens['owner']})
        assert status.status_code == 200
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM research_proposals').fetchone()[0] == 1


def test_real_publisher_and_job_completion_are_one_transaction(client, monkeypatch):
    """A failed queue commit must not expose a completed research report."""
    from apps.api import jobs, quant
    dataset = write(client, '/datasets/demo').json()
    exp = write(client, '/experiments', {'name': 'publish crash', 'dataset_id': dataset['id'], 'strategy': 'cash'}).json()
    queued = write(client, '/experiments/'+exp['id']+'/runs').json()
    claimed = write(client, '/internal/jobs/claim', {'worker_id': 'qa-worker'}, role='research_worker').json()['job']
    assert claimed['id'] == queued['id']
    result = quant.execute_backtest(claimed['payload'], client.app.state.var_dir)
    original_event = jobs.event

    def crash_event(c, jid, action, detail=None):
        if action == 'SUCCEEDED':
            raise sqlite3.OperationalError('injected completion commit failure')
        return original_event(c, jid, action, detail)

    monkeypatch.setattr(jobs, 'event', crash_event)
    response = write(client, '/internal/jobs/'+claimed['id']+'/complete',
                     {'worker_id': 'qa-worker', 'fence': claimed['fence'], 'result': result}, role='research_worker')
    assert response.status_code == 503
    assert client.get('/api/v1/experiments/'+exp['id']+'/report').status_code == 409
    assert client.get('/api/v1/jobs/'+claimed['id']).json()['status'] == 'RUNNING'


def test_expired_worker_cannot_publish_after_restart(client):
    from apps.api import jobs
    jobs.register_handler('qa-fenced', lambda payload, var_dir: {})
    class Request:
        app = client.app
    job = jobs.enqueue(Request(), 'qa-fenced', {})
    claim = write(client, '/internal/jobs/claim', {'worker_id': 'stale-worker'}, role='research_worker').json()['job']
    with database(client.app.state.var_dir) as c:
        c.execute('UPDATE jobs SET lease_until=? WHERE id=?', (time.time()-1, job['id']))
    restarted = create_app(client.app.state.var_dir)
    with TestClient(restarted) as c:
        new = write(c, '/internal/jobs/claim', {'worker_id': 'replacement'}, role='research_worker').json()['job']
        assert new['fence'] > claim['fence']
        stale = write(c, '/internal/jobs/'+job['id']+'/complete',
                      {'worker_id': 'stale-worker', 'fence': claim['fence'], 'result': {'wrong': True}}, role='research_worker')
        assert stale.status_code == 409


def test_partial_buy_cancel_t1_sell_and_replay_have_exact_cash(client):
    account = write(client, '/accounts', {'name': 'golden ledger', 'initial_cash': '10000.00'}).json()
    aid = account['id']
    def order(side, qty, price, day):
        return write(client, '/accounts/'+aid+'/orders', {'symbol': 'SH.600000' if side == 'BUY' else '600000.SH', 'side': side,
                     'quantity': qty, 'price': price, 'trade_date': day})
    buy = order('BUY', 300, '10.00', '2025-01-02').json()
    fill = {'execution_id': 'independent-buy', 'quantity': 100, 'price': '9.90', 'trade_date': '2025-01-02'}
    first = write(client, '/orders/'+buy['id']+'/fills', fill)
    assert first.status_code == 201
    for _ in range(3):
        assert write(client, '/orders/'+buy['id']+'/fills', fill).json()['duplicate'] is True
    state = client.get('/api/v1/accounts/'+aid).json()
    assert state['cash'] == '9005.00' and state['frozen_cash'] == '2000.00'
    assert len(state['positions']) == 1 and state['positions'][0]['symbol'] == 'SH.600000'
    assert order('SELL', 100, '11.00', '2025-01-02').status_code == 409
    assert write(client, '/orders/'+buy['id']+'/cancel').status_code == 200
    state = client.get('/api/v1/accounts/'+aid).json()
    assert state['available_cash'] == '9005.00' and state['frozen_cash'] == '0.00'
    sell = order('SELL', 100, '11.00', '2025-01-03').json()
    assert order('SELL', 100, '11.00', '2025-01-03').status_code == 409
    sold = write(client, '/orders/'+sell['id']+'/fills', {'execution_id': 'independent-sell', 'quantity': 100, 'price': '11.00', 'trade_date': '2025-01-03'})
    assert sold.status_code == 201
    assert sold.json()['fill']['realized_pnl'] == '99.45'
    state = client.get('/api/v1/accounts/'+aid).json()
    assert state['cash'] == '10099.45' and state['positions'] == []
    replay = client.get('/api/v1/accounts/'+aid+'/replay').json()
    assert replay['status'] == 'MATCH' and replay['cash'] == '10099.45'


def test_stop_still_accepts_existing_fill_and_persists_reconciliation_restriction(client):
    aid = write(client, '/accounts', {'name': 'stop semantics', 'initial_cash': '2000.00'}).json()['id']
    body = {'symbol': '600000.SH', 'side': 'BUY', 'quantity': 100, 'price': '10.00', 'trade_date': '2025-01-02'}
    order = write(client, '/accounts/'+aid+'/orders', body).json()
    assert write(client, '/runtime-controls/stop', {'reason': 'independent stop'}).status_code == 200
    assert write(client, '/accounts/'+aid+'/orders', body).status_code == 409
    assert write(client, '/orders/'+order['id']+'/fills', {'execution_id': 'after-stop', 'quantity': 100, 'price': '10.00', 'trade_date': '2025-01-02'}).status_code == 201
    assert write(client, '/accounts/'+aid+'/reconciliations', {'cash': '996.00', 'positions': [{'symbol': '600000.SH', 'quantity': 100}]}).json()['status'] == 'MISMATCH'
    assert write(client, '/runtime-controls/resume', {'reason': 'must remain blocked'}).status_code == 409


def test_backup_restores_dataset_references_without_credentials(client, tmp_path):
    dataset = write(client, '/datasets/demo').json()
    aid = write(client, '/accounts', {'name': 'backup fixture', 'initial_cash': '1234.56'}).json()['id']
    manifest = create_backup(client.app.state.var_dir)
    target = tmp_path/'restored-reference-tree'
    restore_backup(client.app.state.var_dir/'backups'/manifest['id'], target)
    assert not (target/'auth_tokens.json').exists()
    restored = create_app(target)
    with TestClient(restored) as c:
        c.headers['Authorization'] = 'Bearer '+restored.state.tokens['owner']
        rows = c.get('/api/v1/datasets/'+dataset['id']+'/rows')
        assert rows.status_code == 200 and rows.json()['total'] == dataset['row_count']
        assert c.get('/api/v1/accounts/'+aid).json()['cash'] == '1234.56'


def test_point_in_time_revision_and_runtime_reception_are_distinct(client):
    base = {'symbol': 'SH.600000', 'date': '2025-01-02', 'open': '10', 'high': '20', 'low': '9',
            'close': '10', 'volume': 100000, 'available_at': '2025-01-02T15:05:00+08:00',
            'ingested_at': '2025-01-06T16:00:00+08:00'}
    revised = {**base, 'revision': 2, 'close': '20', 'available_at': '2025-01-03T16:00:00+08:00'}
    ds = write(client, '/datasets/import', {'name': 'PIT adversary', 'source': 'synthetic independent fixture',
               'license': 'synthetic', 'synthetic': True, 'rows': [base, revised]}).json()
    def query(mode, cutoff):
        return write(client, '/data/as-of-query', {'snapshot_id': ds['id'], 'decision_time': cutoff, 'knowledge_mode': mode}).json()['items']
    before_revision = query('historical', '2025-01-02T18:00:00+08:00')
    assert len(before_revision) == 1 and before_revision[0]['revision'] == 1
    assert query('historical', '2025-01-03T18:00:00+08:00')[0]['revision'] == 2
    assert query('replay', '2025-01-03T18:00:00+08:00') == []


def test_backtest_executes_next_open_and_future_revision_cannot_change_past():
    from apps.api.quant import ExperimentInput, simulate
    cfg = ExperimentInput(name='independent', dataset_id='synthetic', strategy='equal_weight', initial_cash='10000.00',
                          commission_rate='0', minimum_commission='0', stamp_tax='0', slippage_bps='0', holding_days=50).model_dump()
    rows = [{'symbol': 'SH.600000', 'date': day, 'open': opening, 'high': '40', 'low': '1', 'close': close,
             'volume': 1000000, 'available_at': day+'T15:05:00+08:00', 'revision': 1} for day, opening, close in
            [('2025-01-02', '9', '10'), ('2025-01-03', '20', '20'), ('2025-01-06', '20', '20')]]
    a = simulate(rows, cfg)
    assert a['trades'][0]['date'] == '2025-01-03'
    assert a['trades'][0]['decision_date'] == '2025-01-02'
    assert a['trades'][0]['price'] == '20.00'
    future = {**rows[0], 'close': '30', 'revision': 2, 'available_at': '2025-01-07T16:00:00+08:00'}
    b = simulate(rows+[future], cfg)
    assert a == b


def test_adverse_exit_cost_cannot_create_negative_cash_or_erase_holding():
    from decimal import Decimal
    from apps.api.quant import ExperimentInput, simulate
    cfg = ExperimentInput(name='cost insolvency', dataset_id='synthetic', strategy='equal_weight', initial_cash='1005.00',
                          commission_rate='0', minimum_commission='5', stamp_tax='0', slippage_bps='0', holding_days=1).model_dump()
    rows = [{'symbol': 'SH.600000', 'date': day, 'open': opening, 'high': '10', 'low': '0.01', 'close': close,
             'volume': 1000000, 'available_at': day+'T15:05:00+08:00'} for day, opening, close in
            [('2025-01-02', '10', '10'), ('2025-01-03', '10', '0.01'), ('2025-01-06', '0.01', '0.01')]]
    result = simulate(rows, cfg)
    assert all(Decimal(point['cash']) >= 0 for point in result['equity_curve'])
    assert result['equity_curve'][-1]['positions'][0]['quantity'] == 100
    assert result['blocked_events']
    assert result['pending_intents'][0]['side'] == 'SELL'


def manual_text(client):
    item = write(client, '/research-items/imports', {'title': 'Independent evidence anchor fixture',
                  'source_url': 'https://arxiv.org/abs/2009.11189', 'license': 'SELF-AUTHORED'}).json()
    version = write(client, '/research-items/'+item['id']+'/versions', {'version': 'qa-v1',
                   'content': 'First paragraph: 5 observations.\n\nSecond paragraph: no significant improvement.',
                   'license': 'SELF-AUTHORED'}).json()
    return item, version


def test_translation_cannot_publish_nonexistent_source_anchor(client):
    item, version = manual_text(client)
    response = write(client, '/research-versions/'+version['id']+'/translations',
                     {'segments': [{'anchor': 'paragraph:999', 'original': 'First paragraph: 5 observations.',
                                    'translation': '第一段：5个观察。'}]})
    assert response.status_code in (409, 422)


def test_evidence_anchor_must_locate_its_quote(client):
    item, version = manual_text(client)
    for anchor in ('paragraph:999', 'paragraph:2'):
        response = write(client, '/research-items/'+item['id']+'/evidence',
                         {'version_id': version['id'], 'anchor': anchor, 'quote': '5 observations', 'claim': 'five observations'})
        assert response.status_code in (409, 422)


def test_explicit_local_parse_denial_cannot_produce_parsed_segments(client):
    item = write(client, '/research-items/imports', {'title': 'Rights restricted fixture',
                 'source_url': 'https://example.org/restricted', 'license': 'UNKNOWN'}).json()
    response = write(client, '/research-items/'+item['id']+'/versions',
                     {'version': 'qa-denied', 'content': 'Do not parse this restricted source.', 'license': 'UNKNOWN',
                      'rights': {'save_metadata': 'ALLOW', 'local_parse': 'DENY'}, 'rights_evidence': 'Independent test: parsing is explicitly prohibited'})
    if response.status_code == 201:
        assert response.json()['parse_status'] != 'TEXT_SEGMENTED'
        assert not response.json().get('segments')
    else:
        assert response.status_code in (409, 422)


def test_backup_contains_registered_model_artifact(client, tmp_path):
    """Train/publish a real local model, then recover every referenced byte."""
    from apps.api.models import execute_model, load_model
    dataset = write(client, '/datasets/demo').json()
    experiment = write(client, '/model-experiments', {'dataset_id': dataset['id']}).json()
    queued = write(client, '/model-experiments/'+experiment['id']+'/runs')
    assert queued.status_code == 202
    claimed = write(client, '/internal/jobs/claim', {'worker_id': 'model-backup-qa'}, role='research_worker').json()['job']
    assert claimed['kind'] == 'model_train'
    result = execute_model(claimed['payload'], client.app.state.var_dir)
    completed = write(client, '/internal/jobs/'+claimed['id']+'/complete',
                      {'worker_id': 'model-backup-qa', 'fence': claimed['fence'], 'result': result}, role='research_worker')
    assert completed.status_code == 200 and completed.json()['status'] == 'SUCCEEDED'
    registered = client.get('/api/v1/model-experiments/'+experiment['id']).json()
    artifact = registered['artifact']
    original = load_model(client.app.state.var_dir, artifact)
    manifest = create_backup(client.app.state.var_dir)
    target = tmp_path/'restore-model-reference'
    restore_backup(client.app.state.var_dir/'backups'/manifest['id'], target)
    restored = load_model(target, artifact)
    assert restored == original
    reloaded = create_app(target)
    with TestClient(reloaded) as c:
        response = write(c, '/model-experiments/'+experiment['id']+'/predict', {'dataset_id': dataset['id']})
        assert response.status_code == 200 and response.json()['rows']


def test_model_cannot_predict_before_its_training_and_selection_information(client):
    from apps.api.models import execute_model
    dataset = write(client, '/datasets/demo').json()
    experiment = write(client, '/model-experiments', {'dataset_id': dataset['id']}).json()
    assert write(client, '/model-experiments/'+experiment['id']+'/runs').status_code == 202
    claimed = write(client, '/internal/jobs/claim', {'worker_id': 'pit-model-qa'}, role='research_worker').json()['job']
    result = execute_model(claimed['payload'], client.app.state.var_dir)
    assert write(client, '/internal/jobs/'+claimed['id']+'/complete',
                 {'worker_id': 'pit-model-qa', 'fence': claimed['fence'], 'result': result}, role='research_worker').status_code == 200
    rows = client.get('/api/v1/datasets/'+dataset['id']+'/rows').json()['items']
    dates = sorted({row['date'] for row in rows})
    # Session 30 precedes fitting labels; session 55 precedes validation selection labels.
    # Hyperparameter selection is model information too, even when fitting is finished.
    for session in (29, 54):
        response = write(client, '/model-experiments/'+experiment['id']+'/predict',
                         {'dataset_id': dataset['id'], 'as_of': dates[session]+'T23:59:59+08:00'})
        assert response.status_code in (409, 422), (session+1, response.json())


@pytest.mark.parametrize('kind', ['model_train', 'research_batch'])
def test_new_publishers_rollback_when_job_commit_fails(client, monkeypatch, kind):
    from apps.api import jobs, models, research_batches
    dataset = write(client, '/datasets/demo').json()
    if kind == 'model_train':
        obj = write(client, '/model-experiments', {'dataset_id': dataset['id']}).json()
        prefix = '/model-experiments/'+obj['id']
        execute = models.execute_model
        report = prefix+'/artifact'
    else:
        baseline = write(client, '/experiments', {'name': 'batch atomicity', 'dataset_id': dataset['id']}).json()
        obj = write(client, '/research-batches', {'name': 'batch atomicity', 'experiment_id': baseline['id'],
                    'holding_days': [3], 'stop_losses': ['0.08'], 'max_candidates': 1}).json()
        prefix = '/research-batches/'+obj['id']
        execute = research_batches.execute_batch
        report = prefix+'/report'
    assert write(client, prefix+'/runs').status_code == 202
    claimed = write(client, '/internal/jobs/claim', {'worker_id': 'publish-qa'}, role='research_worker').json()['job']
    assert claimed['kind'] == kind
    result = execute(claimed['payload'], client.app.state.var_dir)
    original = jobs.event

    def failed_job_event(c, jid, action, detail=None):
        if action == 'SUCCEEDED':
            raise sqlite3.OperationalError('independent failure after publisher statements')
        return original(c, jid, action, detail)

    monkeypatch.setattr(jobs, 'event', failed_job_event)
    response = write(client, '/internal/jobs/'+claimed['id']+'/complete',
                     {'worker_id': 'publish-qa', 'fence': claimed['fence'], 'result': result}, role='research_worker')
    assert response.status_code == 503
    assert client.get('/api/v1'+report).status_code == 409
    assert client.get('/api/v1/jobs/'+claimed['id']).json()['status'] == 'RUNNING'
    with database(client.app.state.var_dir) as c:
        if kind == 'model_train':
            purpose = c.execute('SELECT purpose FROM model_holdout_access WHERE experiment_id=?', (obj['id'],)).fetchone()[0]
            assert purpose == 'reserved_before_worker_read'
        else:
            budget = c.execute('SELECT status,actual_attempts FROM research_batch_budgets WHERE batch_id=?', (obj['id'],)).fetchone()
            assert budget['status'] == 'RESERVED' and budget['actual_attempts'] is None


def test_paid_translation_lease_loss_never_automatically_repeats_external_call(client):
    from apps.api import jobs
    class Request:
        app = client.app
    job = jobs.enqueue(Request(), 'document_translate', {'task_id': 'independent-uncertain-paid-task'})
    first = write(client, '/internal/jobs/claim', {'worker_id': 'paid-worker-before-crash'}, role='research_worker').json()['job']
    assert first['id'] == job['id']
    # The worker may already have sent the chargeable request when it disappears.
    with database(client.app.state.var_dir) as c:
        c.execute('UPDATE jobs SET lease_until=? WHERE id=?', (time.time()-1, job['id']))
    next_job = write(client, '/internal/jobs/claim', {'worker_id': 'replacement-worker'}, role='research_worker').json()['job']
    assert next_job is None, 'A chargeable task with unknown outcome must not be automatically resent'
    recovered = client.get('/api/v1/jobs/'+job['id']).json()
    assert recovered['attempt'] == 1 and recovered['status'] in ('FAILED', 'WAITING_INPUT')


def test_translation_transport_uses_checked_ip_and_original_tls_identity(monkeypatch):
    """Mock the wire after DNS validation: the actual URL must be pinned to the checked IP."""
    import socket
    import httpx
    from apps.api.document_jobs import TranslatorConfig, translate_segments
    monkeypatch.setenv('ASHARE_TRANSLATION_KEY_INDEPENDENT', 'fake-independent-key')
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))])
    config = TranslatorConfig(enabled=True, endpoint='https://api.example.org/v1/chat/completions', model='fixed-test-model',
                              credential_ref='ASHARE_TRANSLATION_KEY_INDEPENDENT', input_cost_per_million='1', output_cost_per_million='1')
    original = 'No improvement in 5 observations.'
    segment = {'id': 'p1', 'anchor': 'p1', 'original': original, 'sha256': digest(original.encode())}
    requests = []

    def wire(request):
        requests.append(request)
        assert request.url.host == '8.8.8.8', 'Sending to hostname re-resolves DNS after the safety check'
        assert request.headers['host'] == 'api.example.org'
        assert request.extensions['sni_hostname'] in ('api.example.org', b'api.example.org')
        message = {'segments': [{'id': 'p1', 'source_sha256': segment['sha256'], 'translation': '5个观察中没有提升。'}]}
        return httpx.Response(200, json={'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps(message)}}],
                                         'usage': {'prompt_tokens': 50, 'completion_tokens': 20}})

    transport = httpx.MockTransport(wire)
    client_type = httpx.Client
    def factory(*args, **kwargs):
        kwargs['transport'] = transport
        return client_type(*args, **kwargs)
    monkeypatch.setattr(httpx, 'Client', factory)
    result = translate_segments([segment], config, 128)
    assert requests and result['status'] == 'NEEDS_REVIEW'


def test_connector_redirect_private_address_is_rejected_before_second_request():
    import httpx
    from apps.api.connectors import SafeHTTP, Budget, ConnectorError
    requests = []
    def responder(request):
        requests.append(request)
        return httpx.Response(302, headers={'location': 'https://export.arxiv.org/private'})
    resolver = lambda host: ['8.8.8.8'] if host == 'arxiv.org' else ['127.0.0.1']
    transport = httpx.MockTransport(responder)
    with pytest.raises(ConnectorError) as error:
        SafeHTTP(transport=transport, resolver=resolver).get('https://arxiv.org/pdf/2009.11189',
            allowed_hosts={'arxiv.org', 'export.arxiv.org'}, headers={}, budget=Budget(5, 10))
    assert error.value.code == 'UNSAFE_ADDRESS' and len(requests) == 1


def test_translation_reservation_cannot_be_released_while_chargeable_job_active(client):
    from apps.api import jobs
    assert write(client, '/budgets', {'category': 'translation', 'limit': '10.00'}, method='put').status_code == 200
    reservation = write(client, '/budget-reservations', {'category': 'translation', 'estimate': '10.00'}).json()
    class Request:
        app = client.app
    jobs.enqueue(Request(), 'document_translate', {'task_id': 'qa-paid-active', 'budget_reservation_id': reservation['id']})
    release = write(client, '/budget-reservations/'+reservation['id']+'/settle', {'actual': '0.00'})
    assert release.status_code == 409
    assert client.get('/api/v1/budgets').json()['items'][0]['reserved'] == '10.00'


def test_cross_database_document_stage_is_hidden_until_job_commit(client, monkeypatch):
    from apps.api import jobs, document_jobs
    _, version = manual_text(client)
    queued = write(client, '/document-jobs/parse', {'version_id': version['id']})
    assert queued.status_code == 202
    claimed = write(client, '/internal/jobs/claim', {'worker_id': 'document-publish-qa'}, role='research_worker').json()['job']
    result = document_jobs.execute_parse(claimed['payload'], client.app.state.var_dir)
    original = jobs.event
    def fail_after_staging(c, jid, action, detail=None):
        if action == 'SUCCEEDED':
            raise sqlite3.OperationalError('independent cross-database staging fault')
        return original(c, jid, action, detail)
    monkeypatch.setattr(jobs, 'event', fail_after_staging)
    body = {'worker_id': 'document-publish-qa', 'fence': claimed['fence'], 'result': result}
    assert write(client, '/internal/jobs/'+claimed['id']+'/complete', body, role='research_worker').status_code == 503
    get_path = '/api/v1/document-jobs/parses/'+result['id']
    assert client.get(get_path).status_code == 409
    assert client.get('/api/v1/jobs/'+claimed['id']).json()['status'] == 'RUNNING'
    monkeypatch.setattr(jobs, 'event', original)
    assert write(client, '/internal/jobs/'+claimed['id']+'/complete', body, role='research_worker').status_code == 200
    published = client.get(get_path)
    assert published.status_code == 200 and published.json()['publication_status'] == 'PUBLISHED'


def queued_translation(client, monkeypatch):
    """Use the public queueing chain; no synthetic job payload or external request."""
    import socket
    from apps.api import document_jobs
    monkeypatch.setenv('ASHARE_TRANSLATION_ENABLED', 'true')
    monkeypatch.setenv('ASHARE_TRANSLATION_MODEL', 'independent-offline-provider')
    monkeypatch.setenv('ASHARE_TRANSLATION_API_KEY_REF', 'ASHARE_TRANSLATION_KEY_INDEPENDENT')
    monkeypatch.setenv('ASHARE_TRANSLATION_KEY_INDEPENDENT', 'fake-independent-key')
    monkeypatch.setenv('ASHARE_TRANSLATION_INPUT_CNY_PER_MILLION', '1')
    monkeypatch.setenv('ASHARE_TRANSLATION_OUTPUT_CNY_PER_MILLION', '1')
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **kw: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))])
    _, version = manual_text(client)
    assert write(client, '/document-jobs/parse', {'version_id': version['id']}).status_code == 202
    claim = write(client, '/internal/jobs/claim', {'worker_id': 'real-queue-qa'}, role='research_worker').json()['job']
    parsed = document_jobs.execute_parse(claim['payload'], client.app.state.var_dir)
    assert write(client, '/internal/jobs/'+claim['id']+'/complete',
                 {'worker_id': 'real-queue-qa', 'fence': claim['fence'], 'result': parsed}, role='research_worker').status_code == 200
    assert write(client, '/budgets', {'category': 'translation', 'limit': '1.00'}, method='put').status_code == 200
    queued = write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '1.00'})
    assert queued.status_code == 202, queued.text
    return queued.json()


def test_public_translation_queue_binds_reservation_until_terminal_state(client, monkeypatch):
    from apps.api import document_jobs
    job = queued_translation(client, monkeypatch)
    task = document_jobs.read_catalog(client.app.state.var_dir, 'document_task', job['document_task_id'])
    release = write(client, '/budget-reservations/'+task['budget_reservation_id']+'/settle', {'actual': '0.00'})
    assert release.status_code == 409, 'A public queued paid task must prevent releasing the money it can consume'
    budget = client.get('/api/v1/budgets').json()['items'][0]
    assert budget['reserved'] == '1.00' and budget['available'] == '0.00'


def test_orphan_translation_task_cannot_call_external_provider(client, monkeypatch):
    from apps.api import document_jobs
    from fastapi import HTTPException
    job = queued_translation(client, monkeypatch)
    claim = write(client, '/internal/jobs/claim', {'worker_id': 'real-queue-qa'}, role='research_worker').json()['job']
    assert claim['id'] == job['id']
    # Crash between business enqueue and the separate catalog linking transaction.
    with database(client.app.state.var_dir, 'research_catalog.sqlite') as conn:
        task = json.loads(conn.execute('SELECT data FROM document_task WHERE id=?', (job['document_task_id'],)).fetchone()[0])
        task['job_id'] = None
        conn.execute('UPDATE document_task SET job_id=NULL,data=? WHERE id=?', (json.dumps(task), task['id']))
    called = []
    def unexpected_call(*args, **kwargs):
        called.append(True)
        pytest.fail('Unlinked task reached a chargeable provider')
    monkeypatch.setattr(document_jobs, 'translate_segments', unexpected_call)
    with pytest.raises((ValueError, HTTPException)):
        document_jobs.execute_translation(claim['payload'], client.app.state.var_dir)
    assert called == []
