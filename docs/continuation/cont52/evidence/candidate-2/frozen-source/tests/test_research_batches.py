"""Independent bounded-grid tests; fixtures are synthetic, with no external calls."""
from copy import deepcopy
from datetime import date, timedelta
from decimal import Decimal
import json
import sqlite3
import uuid

import pytest
from fastapi.testclient import TestClient

from apps.api import research_batches as batches
from apps.api import quant
from apps.api.core import database, digest
from apps.api.jobs import register_handler
from apps.api.main import create_app


@pytest.fixture
def batch_client(tmp_path):
    app = create_app(tmp_path)
    if not any(getattr(route, 'path', '') == '/api/v1/research-batches' for route in app.routes):
        batches.init_db(tmp_path)
        app.include_router(batches.router, prefix='/api/v1')
    register_handler('research_batch', batches.execute_batch, batches.publish_batch)
    with TestClient(app) as client:
        client.headers['Authorization'] = 'Bearer ' + app.state.tokens['owner']
        yield client


def post(client, path, body, worker=False):
    headers = {'Idempotency-Key': str(uuid.uuid4())}
    if worker:
        headers['Authorization'] = 'Bearer ' + client.app.state.tokens['research_worker']
    return client.post('/api/v1' + path, json=body, headers=headers)


def create_baseline(client):
    rows = []
    day = date(2025, 2, 3)
    while len(rows) < 60:
        if day.weekday() < 5:
            price = format(Decimal('10.00') - Decimal('0.10') * len(rows), '.2f')
            rows.append({'symbol': 'SH.600000', 'date': day.isoformat(), 'open': price, 'high': price,
                         'low': price, 'close': price, 'volume': 1000000,
                         'available_at': day.isoformat() + 'T16:00:00+08:00'})
        day += timedelta(days=1)
    source = post(client, '/datasets/import', {'name': '下跌市场独立合成夹具', 'source': 'synthetic-test-only',
                    'license': 'SELF-AUTHORED', 'synthetic': True, 'rows': rows})
    assert source.status_code == 201, source.text
    data = source.json()
    response = post(client, '/experiments', {'name': '冻结组合基线', 'dataset_id': data['id'],
                     'strategy': 'equal_weight', 'lookback': 1, 'holding_days': 5,
                     'initial_cash': '10000.00', 'train_ratio': 0.6})
    assert response.status_code == 201, response.text
    return response.json(), data


def create_batch(client, **overrides):
    baseline, data = create_baseline(client)
    response = post(client, '/research-batches', {'name': '退出网格', 'experiment_id': baseline['id'],
                    'holding_days': [3, 5, 10], 'stop_losses': ['0.05', '0.08'], 'max_candidates': 8, **overrides})
    assert response.status_code == 201, response.text
    return response.json(), baseline, data


def run(client, batch):
    response = post(client, '/research-batches/' + batch['id'] + '/runs', {})
    assert response.status_code == 202, response.text
    return response.json()


def test_grid_is_bounded_deterministic_preserves_negative_results_and_tail(batch_client):
    batch, baseline, _ = create_batch(batch_client)
    assert batch['status'] == 'DRAFT'
    assert batch['method'] == 'DETERMINISTIC_PARAMETER_GRID'
    job = run(batch_client, batch)
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    assert result == batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    assert len(result['candidates']) == 6
    assert result['counts']['SUCCEEDED'] == 6
    assert result['budget']['actual_attempts'] == 6
    assert result['budget']['reserved_attempts'] == 8
    assert result['budget']['external_calls'] == 0
    assert any(Decimal(candidate['metrics']['total_return']) < 0 for candidate in result['candidates'])
    assert result['comparison_method'] == 'full_portfolio'
    assert not result['fixed_entry_attribution']
    assert result['research_conclusion'] == 'INCONCLUSIVE'
    assert not result['promotion_allowed'] and not result['llm_used']
    assert result['selection_window']['dates'] == 36
    assert result['excluded_tail']['dates'] == 24
    for candidate in result['candidates']:
        assert max(point['date'] for point in candidate['result']['equity_curve']) < result['excluded_tail']['start']
        assert 'max_drawdown' in candidate['comparison']
    assert result['baseline']['config']['commission_rate'] == baseline['config']['commission_rate']
    batches.publish_batch(job['payload'], result, batch_client.app.state.var_dir)
    detail = batch_client.get('/api/v1/research-batches/' + batch['id']).json()
    assert detail['budget']['status'] == 'SETTLED'
    assert detail['budget']['actual_attempts'] == 6
    report = batch_client.get('/api/v1/research-batches/' + batch['id'] + '/report')
    assert report.status_code == 200
    assert report.json()['result_hash'] == result['result_hash']


@pytest.mark.parametrize('override', [
    {'component': 'arbitrary_python'}, {'code': 'import os; os.system("whoami")'},
    {'max_candidates': 9}, {'max_candidates': 0}, {'holding_days': [True]},
    {'holding_days': [3, 3]}, {'stop_losses': ['NaN']}, {'stop_losses': ['Infinity']},
    {'stop_losses': ['0.1', '0.10']}, {'holding_days': [1, 2, 3, 4, 5], 'stop_losses': ['0.05', '0.08']},
    {'stop_losses': [-0.1]}, {'commission_rate': '0'},
])
def test_candidate_whitelist_rejects_unknown_code_costs_and_invalid_grid(batch_client, override):
    baseline, _ = create_baseline(batch_client)
    response = post(batch_client, '/research-batches', {'name': '非法网格', 'experiment_id': baseline['id'], **override})
    assert response.status_code == 422, response.text


def test_persistent_reservation_exhaustion_prevents_enqueue(batch_client):
    batch, _, _ = create_batch(batch_client)
    with database(batch_client.app.state.var_dir) as c:
        c.execute('UPDATE research_batch_budgets SET limit_attempts=2 WHERE batch_id=?', (batch['id'],))
    response = post(batch_client, '/research-batches/' + batch['id'] + '/runs', {})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'RESEARCH_BUDGET_EXHAUSTED'
    with database(batch_client.app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0
        assert c.execute('SELECT reserved_attempts FROM research_batch_budgets').fetchone()[0] == 0


def test_one_batch_run_cannot_bypass_budget_with_new_idempotency_key(batch_client):
    batch, _, _ = create_batch(batch_client)
    first = run(batch_client, batch)
    second = run(batch_client, batch)
    assert first['job_id'] == second['job_id']
    assert second['existing']
    with database(batch_client.app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 1
        assert c.execute('SELECT reserved_attempts FROM research_batch_budgets').fetchone()[0] == 8


def test_unreserved_execution_fails_before_computing(batch_client, monkeypatch):
    batch, _, _ = create_batch(batch_client)
    monkeypatch.setattr(quant, 'simulate', lambda *args: pytest.fail('computation must not begin'))
    with pytest.raises(ValueError, match='RESEARCH_BUDGET_EXHAUSTED'):
        batches.execute_batch({'batch_id': batch['id']}, batch_client.app.state.var_dir)


def test_engine_identity_change_blocks_start_and_worker(batch_client, monkeypatch):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    identity = batches._engine_identity()
    changed = deepcopy(identity)
    changed['quant_identity']['code_sha256'] = 'altered'
    monkeypatch.setattr(batches, '_engine_identity', lambda: changed)
    with pytest.raises(ValueError, match='RESEARCH_ENVIRONMENT_CHANGED'):
        batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    baseline, _ = create_baseline(batch_client)
    denied = post(batch_client, '/research-batches', {'name': '改变评价器', 'experiment_id': baseline['id']})
    assert denied.status_code == 409
    assert denied.json()['error']['code'] == 'BASELINE_ENVIRONMENT_CHANGED'


def test_tampered_dataset_never_runs_candidates(batch_client, monkeypatch):
    batch, _, dataset = create_batch(batch_client)
    job = run(batch_client, batch)
    path = batch_client.app.state.var_dir / dataset['path']
    path.write_bytes(b'invalid-parquet-tampered-fixture')
    monkeypatch.setattr(quant, 'simulate', lambda *args: pytest.fail('tampered data reached simulation'))
    with pytest.raises(Exception, match='HASH|摘要|完整|校验'):
        batches.execute_batch(job['payload'], batch_client.app.state.var_dir)


def test_individual_failure_is_recorded_with_all_other_candidates(batch_client, monkeypatch):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    original = quant.simulate
    def flaky(rows, config, synthetic):
        if config['holding_days'] == 3:
            raise ValueError('injected synthetic candidate failure')
        return original(rows, config, synthetic)
    monkeypatch.setattr(quant, 'simulate', flaky)
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    assert result['status'] == 'COMPLETED_WITH_FAILURES'
    assert len(result['candidates']) == 6
    assert result['counts']['FAILED'] == 2 and result['counts']['SUCCEEDED'] == 4
    assert result['budget']['actual_attempts'] == 6
    assert all(candidate['error']['code'] == 'ValueError' for candidate in result['candidates'] if candidate['status'] == 'FAILED')
    batches.publish_batch(job['payload'], result, batch_client.app.state.var_dir)
    report = batch_client.get('/api/v1/research-batches/' + batch['id'] + '/report').json()
    assert report['counts']['FAILED'] == 2


def test_time_budget_stops_new_candidates_without_omitting_them(batch_client, monkeypatch):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    moments = iter([0, 31, 32, 33, 34, 35, 36])
    from types import SimpleNamespace
    # Keep the standard-library clock intact for the TestClient event loop and
    # other subsystems; only this batch's seven boundary reads use the fixture.
    monkeypatch.setattr(batches, 'time', SimpleNamespace(monotonic=lambda: next(moments)))
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    assert result['counts']['BUDGET_EXHAUSTED'] == 6
    assert result['budget']['actual_attempts'] == 0
    assert len(result['candidates']) == 6


def test_cancelled_job_never_publishes_or_refunds_unknown_attempts(batch_client):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    claimed = post(batch_client, '/internal/jobs/claim', {'worker_id': 'test-worker'}, worker=True).json()['job']
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    cancelled = post(batch_client, '/jobs/' + job['job_id'] + '/cancel', {})
    assert cancelled.status_code == 200
    completion = post(batch_client, '/internal/jobs/' + job['job_id'] + '/complete', {
        'worker_id': 'test-worker', 'fence': claimed['fence'], 'result': result}, worker=True)
    assert completion.status_code == 200
    assert completion.json()['status'] == 'CANCELLED'
    with pytest.raises(ValueError, match='取消'):
        batches.publish_batch(job['payload'], result, batch_client.app.state.var_dir)
    detail = batch_client.get('/api/v1/research-batches/' + batch['id']).json()
    assert detail['status'] == 'CANCELLED'
    assert detail['budget']['actual_attempts'] is None
    assert detail['budget']['reserved_attempts'] == 8
    assert batch_client.get('/api/v1/research-batches/' + batch['id'] + '/report').status_code == 409
    assert run(batch_client, batch)['job_id'] == job['job_id']


def test_safe_point_cancel_preserves_attempted_and_unstarted_candidates(batch_client, monkeypatch):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    decisions = iter([False, True, True, True, True, True])
    monkeypatch.setattr(batches, '_cancelled', lambda *args: next(decisions))
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    assert result['counts']['SUCCEEDED'] == 1
    assert result['counts']['CANCELLED'] == 5
    assert result['budget']['actual_attempts'] == 1
    assert len(result['candidates']) == 6


def test_publication_rejects_omitted_candidates_hash_mismatch_and_promotion(batch_client):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    for change in ('omit', 'promote', 'corrupt'):
        altered = deepcopy(result)
        if change == 'omit':
            altered['candidates'].pop()
        elif change == 'promote':
            altered['promotion_allowed'] = True
        else:
            altered['result_hash'] = 'wrong'
        if change != 'corrupt':
            altered['result_hash'] = digest({key: value for key, value in altered.items() if key != 'result_hash'})
        with pytest.raises(ValueError):
            batches.publish_batch(job['payload'], altered, batch_client.app.state.var_dir)
    with database(batch_client.app.state.var_dir) as c:
        assert c.execute('SELECT result FROM research_batches').fetchone()[0] is None
        assert c.execute('SELECT status FROM research_batch_budgets').fetchone()[0] == 'RESERVED'


def test_success_publishes_via_fenced_worker_completion_atomically(batch_client):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    claim = post(batch_client, '/internal/jobs/claim', {'worker_id': 'worker'}, worker=True)
    assert claim.status_code == 200, claim.text
    claimed = claim.json()['job']
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    completed = post(batch_client, '/internal/jobs/' + job['job_id'] + '/complete', {
        'worker_id': 'worker', 'fence': claimed['fence'], 'result': result}, worker=True)
    assert completed.status_code == 200, completed.text
    assert completed.json()['status'] == 'SUCCEEDED'
    detail = batch_client.get('/api/v1/research-batches/' + batch['id']).json()
    assert detail['budget']['status'] == 'SETTLED'
    assert detail['status'] == 'COMPLETED'
    assert batch_client.get('/api/v1/research-batches/' + batch['id'] + '/report').status_code == 200


def test_retry_cannot_repeat_unknown_attempts_and_immutable_json(batch_client):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    with database(batch_client.app.state.var_dir) as c:
        c.execute('UPDATE jobs SET attempt=2 WHERE id=?', (job['id'],))
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE research_batches SET manifest='{}' WHERE id=?", (batch['id'],))
    with pytest.raises(ValueError, match='RESEARCH_RETRY_BLOCKED'):
        batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    detail = batch_client.get('/api/v1/research-batches/' + batch['id']).json()
    assert detail['budget']['reserved_attempts'] == 8
    assert detail['budget']['actual_attempts'] is None


def test_enqueue_failure_rolls_back_budget_reservation(batch_client, monkeypatch):
    from apps.api import jobs
    batch, _, _ = create_batch(batch_client)
    monkeypatch.delitem(jobs.handlers, 'research_batch')
    response = post(batch_client, '/research-batches/' + batch['id'] + '/runs', {})
    assert response.status_code == 422
    with database(batch_client.app.state.var_dir) as c:
        assert c.execute('SELECT reserved_attempts FROM research_batch_budgets').fetchone()[0] == 0
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0] == 0


def test_published_json_cannot_be_overwritten_in_sql(batch_client):
    batch, _, _ = create_batch(batch_client)
    job = run(batch_client, batch)
    result = batches.execute_batch(job['payload'], batch_client.app.state.var_dir)
    batches.publish_batch(job['payload'], result, batch_client.app.state.var_dir)
    with database(batch_client.app.state.var_dir) as c:
        with pytest.raises(sqlite3.IntegrityError):
            c.execute("UPDATE research_batches SET result='{}' WHERE id=?", (batch['id'],))
    assert batches.publish_batch(job['payload'], result, batch_client.app.state.var_dir)['result_hash'] == result['result_hash']
