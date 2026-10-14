from tests.queue_clock_fixtures import expire_lease
"""Real API checkpoint transactions over synthetic local documents; no providers."""
import json
import sqlite3
from copy import deepcopy
from types import SimpleNamespace
import pytest
from fastapi import HTTPException
from apps.api import document_checkpoints as cp
from apps.api import document_jobs as docs
from apps.api.core import database, digest
from apps.api.library import CATALOG
from tests.test_document_jobs import source, write, claim


def queued(client):
    version = source(client, content='First paragraph.\n\nSecond paragraph.')
    response = write(client, '/document-jobs/parse', {'version_id': version['id']})
    assert response.status_code == 202, response.text
    return claim(client)


def lease(job):
    return {'worker_id': 'document-test-worker', 'attempt': job['attempt'], 'fence': job['fence']}


def read(client, job, **changes):
    return write(client, '/internal/jobs/' + job['id'] + '/document-checkpoints/read', {**lease(job), **changes}, role='research_worker')


def store(client, job, binding, key, data, **changes):
    return write(client, '/internal/jobs/' + job['id'] + '/document-checkpoints/write',
        {**lease(job), 'binding_sha256': binding, 'unit_key': key, 'data': data, **changes}, role='research_worker')


def manifest(client, job):
    response = read(client, job)
    assert response.status_code == 200, response.text
    binding = response.json()['binding_sha256']
    response = store(client, job, binding, 'parse:manifest', {'source_type': 'text/plain', 'segment_count': 2})
    assert response.status_code == 200, response.text
    return binding


def test_catalog_only_persistence_prefix_restart_and_same_unit_idempotence(client):
    job = queued(client); binding = manifest(client, job)
    data = {'segment': docs._segments('First paragraph.', 1)[0]}
    first = store(client, job, binding, 'segment:1', data)
    repeated = store(client, job, binding, 'segment:1', data)
    assert first.status_code == repeated.status_code == 200
    assert first.json()['sha256'] == repeated.json()['sha256'] and repeated.json()['duplicate']
    # Fresh request/SQLite connections reload a committed prefix.
    assert read(client, job).json()['entries']['segment:1'] == data
    with sqlite3.connect(client.app.state.var_dir / 'business.sqlite') as c:
        assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name='document_checkpoints'").fetchone()[0] == 0
    with sqlite3.connect(client.app.state.var_dir / CATALOG) as c:
        assert c.execute('SELECT COUNT(*) FROM document_checkpoints').fetchone()[0] == 2
        with pytest.raises(sqlite3.IntegrityError): c.execute('DELETE FROM document_checkpoints')


@pytest.mark.parametrize('change', [{'attempt': 2}, {'fence': 100}, {'worker_id': 'old-worker'}])
def test_old_worker_cannot_read_or_write(client, change):
    job = queued(client); binding = manifest(client, job)
    assert read(client, job, **change).status_code == 409
    response = store(client, job, binding, 'segment:1', {'segment': docs._segments('First paragraph.', 1)[0]}, **change)
    assert response.status_code == 409


@pytest.mark.parametrize('key', ['segment:2', 'page:1', 'segment:0', 'segment:5001'])
def test_gap_wrong_kind_and_out_of_bounds_units_blocked(client, key):
    job = queued(client); binding = manifest(client, job)
    response = store(client, job, binding, key, {'segment': docs._segment('Second paragraph.', 1, 1)})
    assert response.status_code in (409, 422), response.text
    assert set(read(client, job).json()['entries']) == {'parse:manifest'}


def test_changed_payload_conflicts_and_wrong_binding_rejected(client):
    job = queued(client); binding = manifest(client, job)
    one = {'segment': docs._segment('First paragraph.', 1, 0)}
    assert store(client, job, binding, 'segment:1', one).status_code == 200
    assert store(client, job, binding, 'segment:1', {'segment': docs._segment('Changed paragraph.', 1, 0)}).status_code == 409
    assert store(client, job, '0'*64, 'segment:2', {'segment': docs._segment('Second paragraph.', 1, 1)}).status_code == 409


@pytest.mark.parametrize('field,value', [('sha256','0'*64), ('anchor','page:1:paragraph:99'), ('order',99), ('quality_status','VERIFIED'), ('formula_uncertain',True), ('page',True), ('order',False)])
def test_invalid_segment_content_or_semantics_cannot_be_persisted(client, field, value):
    job = queued(client); binding = manifest(client, job)
    segment = docs._segment('First paragraph.', 1, 0); segment[field] = value
    assert store(client, job, binding, 'segment:1', {'segment': segment}).status_code == 422


def test_cancel_blocks_worker_but_owner_can_review_without_resume(client):
    job = queued(client); binding = manifest(client, job)
    assert write(client, '/jobs/' + job['id'] + '/cancel').status_code == 200
    assert read(client, job).status_code == 409
    assert store(client, job, binding, 'segment:1', {'segment': docs._segment('First paragraph.', 1, 0)}).status_code == 409
    summary = cp.inspect_checkpoints(client.app.state.var_dir, job['id'])
    assert summary['cancel_requested'] and summary['unit_keys'] == ['parse:manifest']
    assert 'First paragraph' not in json.dumps(summary) and 'entries' not in summary
    assert not summary['can_resume']  # Cancellation has not reached a safe terminal point yet.


@pytest.mark.parametrize('mutation', ['source', 'task'])
def test_source_or_task_revision_prevents_prefix_reuse(client, mutation):
    job = queued(client); manifest(client, job)
    task = docs.read_catalog(client.app.state.var_dir, 'document_task', job['payload']['task_id'])
    if mutation == 'source':
        (client.app.state.var_dir / task['source']['path']).write_text('Changed original')
    else:
        task['max_pages'] += 1
        with database(client.app.state.var_dir, CATALOG) as c:
            c.execute('UPDATE document_task SET data=? WHERE id=?', (json.dumps(task), task['id']))
    assert read(client, job).status_code == 409


def test_checkpoint_corruption_is_not_treated_as_empty_prefix(client):
    job = queued(client); manifest(client, job)
    with database(client.app.state.var_dir, CATALOG) as c:
        c.execute('DROP TRIGGER document_checkpoints_no_update')
        c.execute("UPDATE document_checkpoints SET payload='{}'")
        cp.apply_schema(c)
    assert read(client, job).status_code == 409


def test_sqlite_full_before_catalog_commit_rolls_back_unit(client, monkeypatch):
    job = queued(client); binding = manifest(client, job)
    def disk_full(*args, **kwargs): raise sqlite3.OperationalError('database or disk is full')
    monkeypatch.setattr('apps.api.jobs.event', disk_full)
    response = store(client, job, binding, 'segment:1', {'segment': docs._segment('First paragraph.', 1, 0)})
    assert response.status_code == 507, response.text
    assert 'STORAGE_FULL' in response.text
    assert set(read(client, job).json()['entries']) == {'parse:manifest'}


def test_expired_lease_is_rejected_even_if_attempt_and_worker_match(client):
    job = queued(client); manifest(client, job)
    with database(client.app.state.var_dir) as c:
        expire_lease(c,job['id'])
    assert read(client, job).status_code == 409


def test_schema_creation_participates_in_caller_transaction(tmp_path):
    with sqlite3.connect(tmp_path / 'catalog.sqlite') as c:
        c.execute('BEGIN IMMEDIATE'); cp.apply_schema(c); c.rollback()
        assert c.execute("SELECT COUNT(*) FROM sqlite_master WHERE name LIKE 'document_checkpoint%'").fetchone()[0] == 0
        c.execute('BEGIN IMMEDIATE'); cp.apply_schema(c); c.commit()
        assert cp.validate_schema(c)['validated']
        c.execute('DROP TRIGGER document_checkpoints_no_update')
        with pytest.raises(HTTPException): cp.validate_schema(c)


def test_missing_managed_schema_blocks_explicitly(client):
    job = queued(client)
    with database(client.app.state.var_dir, CATALOG) as c:
        c.execute('DROP TABLE document_checkpoints'); c.execute('DROP TABLE document_checkpoint_manifests')
    response = read(client, job)
    assert response.status_code == 503 and 'MIGRATION_REQUIRED' in response.text


def test_resume_keeps_attempt_budget_and_rejects_unknown_translation(client, monkeypatch):
    job = queued(client); manifest(client, job)
    with database(client.app.state.var_dir) as c:
        c.execute("UPDATE jobs SET status='FAILED',lease_until=NULL WHERE id=?", (job['id'],))
        current = dict(c.execute('SELECT * FROM jobs WHERE id=?', (job['id'],)).fetchone())
    result = cp.validate_resume(client.app.state.var_dir, current)
    assert result['attempts_preserved'] == 1 and result['new_paid_call_allowed'] is False
    with pytest.raises(HTTPException): cp.validate_resume(client.app.state.var_dir, {**current, 'attempt': 3})
    monkeypatch.setattr(cp, '_inspect_job', lambda *a: {'units': ['translation:started']})
    with pytest.raises(HTTPException) as error:
        cp.validate_resume(client.app.state.var_dir, {**current, 'kind': 'document_translate'})
    assert error.value.detail['code'] == 'DOCUMENT_CHECKPOINT_PAID_RETRY_BLOCKED'


def test_new_attempt_reuses_verified_prefix_but_old_attempt_cannot_append(client):
    job = queued(client); binding = manifest(client, job)
    with database(client.app.state.var_dir) as c:
        c.execute("UPDATE jobs SET attempt=2,fence=3 WHERE id=?", (job['id'],))
        from apps.api.queue_clock import register_lease
        register_lease(c,c.execute("SELECT * FROM jobs WHERE id=?",(job['id'],)).fetchone())
    fresh = {**job, 'attempt': 2, 'fence': 3}
    assert read(client, fresh).json()['entries']['parse:manifest']['segment_count'] == 2
    one = {'segment': docs._segment('First paragraph.', 1, 0)}
    assert store(client, job, binding, 'segment:1', one).status_code == 409
    assert store(client, fresh, binding, 'segment:1', one).status_code == 200


def test_missing_runtime_trigger_blocks_read_write_and_inspect(client):
    job = queued(client); binding = manifest(client, job)
    with database(client.app.state.var_dir, CATALOG) as c:
        c.execute('DROP TRIGGER document_checkpoints_no_update')
    response = read(client, job)
    assert response.status_code == 503 and 'SCHEMA_INVALID' in response.text
    response = store(client, job, binding, 'segment:1', {'segment': docs._segment('First paragraph.', 1, 0)})
    assert response.status_code == 503
    with pytest.raises(HTTPException) as error: cp.inspect_checkpoints(client.app.state.var_dir, job['id'])
    assert error.value.detail['code'] == 'DOCUMENT_CHECKPOINT_SCHEMA_INVALID'
