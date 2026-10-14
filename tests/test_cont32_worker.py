"""Real loopback API and separate worker; local synthetic documents, no providers."""
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid

import httpx
import pytest
import uvicorn

from apps.api import document_jobs
from apps.api.main import create_app
from services.worker.document_checkpoints import DocumentCheckpoints, CheckpointFailure

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture
def document_system(tmp_path):
    app = create_app(tmp_path/'runtime')
    listener = socket.socket()
    listener.bind(('127.0.0.1', 0))
    port = listener.getsockname()[1]
    server = uvicorn.Server(uvicorn.Config(app, log_level='error', lifespan='on'))
    thread = threading.Thread(target=server.run, kwargs={'sockets': [listener]}, daemon=True)
    thread.start()
    try:
        deadline = time.monotonic() + 10
        while not server.started and thread.is_alive() and time.monotonic() < deadline:
            time.sleep(.02)
        assert server.started, 'local API failed to start'
        with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1', timeout=20, trust_env=False,
                          headers={'Authorization': 'Bearer ' + app.state.tokens['owner']}) as client:
            yield app, client, port
    finally:
        server.should_exit = True
        thread.join(timeout=10)
        listener.close()
        assert not thread.is_alive(), 'local API did not shut down'


def mutation(client, path, body, *, token=None, method='POST'):
    headers = {'Idempotency-Key': str(uuid.uuid4())}
    if token:
        headers['Authorization'] = 'Bearer ' + token
    response = client.request(method, path, json=body, headers=headers)
    assert response.status_code < 300, response.text
    return response.json()


def queue_document(client):
    item = mutation(client, '/research-items/imports', {'title': 'CONT32 合成跨进程资料', 'kind': 'paper',
        'source_url': 'https://arxiv.org/abs/2312.15235v1', 'external_id': 'arxiv:2312.15235v1', 'license': 'CC-BY-4.0'})
    version = mutation(client, '/research-items/' + item['id'] + '/versions', {'version': 'v1',
        'content': 'Synthetic first paragraph.\n\nSynthetic second paragraph $x=-2$.', 'license': 'CC-BY-4.0'})
    job = mutation(client, '/document-jobs/parse', {'version_id': version['id']})
    return version, job['job_id']


def safety_state(client):
    mutation(client, '/budgets', {'category': 'translation', 'limit': '1.00'}, method='PUT')
    settled = mutation(client, '/budget-reservations', {'category': 'translation', 'estimate': '0.37'})
    mutation(client, '/budget-reservations/' + settled['id'] + '/settle', {'actual': '0.11'})
    mutation(client, '/budget-reservations', {'category': 'translation', 'estimate': '0.20'})
    mutation(client, '/runtime-controls/stop', {'reason': 'CONT32 preserve existing STOP and independent unknown expense'})
    return client.get('/budgets').json(), client.get('/runtime-controls').json()


def worker_once(app, port):
    # subprocess.run owns/reaps this exact child, including timeout cleanup.
    # No manage.py, process scanning, release controller or cross-test process kill.
    env = {**os.environ, 'ASHARE_VAR_DIR': str(app.state.var_dir),
           'ASHARE_API_URL': f'http://127.0.0.1:{port}',
           'ASHARE_WORKER_TOKEN': app.state.tokens['research_worker'],
           'ASHARE_WORKER_ID': 'cont32-process-' + uuid.uuid4().hex,
           'ASHARE_TRANSLATION_ENABLED': 'false'}
    process = subprocess.run([sys.executable, '-m', 'services.worker.main', '--once'],
                             cwd=ROOT, env=env, capture_output=True, text=True, timeout=40)
    assert process.returncode == 0, process.stderr


@pytest.mark.parametrize('resume', [False, True], ids=['new-job', 'retained-prefix'])
def test_real_worker_writes_api_checkpoints_and_publishes_without_resetting_safety(document_system, resume):
    app, client, port = document_system
    budget_before, stop_before = safety_state(client)
    version, job_id = queue_document(client)
    original_prefix = None
    if resume:
        token = app.state.tokens['research_worker']
        old_worker = 'cont32-interrupted-worker'
        claimed = mutation(client, '/internal/jobs/claim', {'worker_id': old_worker}, token=token)['job']
        assert claimed['id'] == job_id
        checkpoint = DocumentCheckpoints(lambda path, payload: mutation(client, path, payload, token=token),
                                         claimed, old_worker, lambda: False)
        assert checkpoint.load() == {}
        checkpoint.save('parse:manifest', {'source_type': 'text/plain', 'segment_count': 2})
        checkpoint.save('segment:1', {'segment': document_jobs._segments('Synthetic first paragraph.', 1)[0]})
        with sqlite3.connect(app.state.var_dir/'research_catalog.sqlite') as db:
            original_prefix = db.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index', (job_id,)).fetchall()
        # A recorded failed first attempt; source bytes and saved prefix remain intact.
        failed = mutation(client, '/internal/jobs/' + job_id + '/complete',
            {'worker_id': old_worker, 'fence': claimed['fence'], 'error': 'SYNTHETIC interruption after first durable segment'}, token=token)
        assert failed['status'] == 'FAILED'
        resumed = mutation(client, '/jobs/' + job_id + '/resume-document',
            {'expected_attempt': claimed['attempt'], 'expected_fence': claimed['fence'], 'reason': 'Continue the same frozen synthetic document prefix'})
        assert resumed['status'] == 'QUEUED' and resumed['attempt'] == 1
        assert resumed['fence'] > claimed['fence']
    worker_once(app, port)
    final = client.get('/jobs/' + job_id).json()
    assert final['status'] == 'SUCCEEDED', final
    assert final['attempt'] == (2 if resume else 1)
    task_id = final['payload']['task_id']
    published = client.get('/document-jobs/parses/dp_' + task_id)
    assert published.status_code == 200, published.text
    parsed = published.json()
    assert parsed['publication_status'] == 'PUBLISHED' and parsed['version_id'] == version['id']
    assert parsed['source_sha256'] == version['sha256']
    assert [s['original'] for s in parsed['segments']] == ['Synthetic first paragraph.', 'Synthetic second paragraph $x=-2$.']
    with sqlite3.connect(app.state.var_dir/'research_catalog.sqlite') as db:
        rows = db.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index', (job_id,)).fetchall()
        assert [r[0] for r in rows] == ['parse:manifest', 'segment:1', 'segment:2']
        assert db.execute('SELECT COUNT(*) FROM document_parse WHERE job_id=?', (job_id,)).fetchone() == (1,)
        if resume:
            assert rows[:2] == original_prefix
            assert [json.loads(r[1])['attempt'] for r in rows] == [1, 1, 2]
    events = client.get('/jobs/' + job_id + '/events').json()['items']
    assert sum(e['event'] == 'DOCUMENT_CHECKPOINT_COMMITTED' for e in events) == 3
    assert sum(e['event'] == 'DOCUMENT_RESUME_APPROVED' for e in events) == int(resume)
    assert client.get('/budgets').json() == budget_before
    assert client.get('/runtime-controls').json() == stop_before
    assert stop_before['stopped'] is True and stop_before['live_enabled'] is False
    assert budget_before['items'][0]['spent'] == '0.11' and budget_before['items'][0]['reserved'] == '0.20'


def adapter(post, cancelled=lambda: False):
    return DocumentCheckpoints(post, {'id': 'job-fixture', 'attempt': 2, 'fence': 7}, 'worker-fixture', cancelled)


def test_checkpoint_transport_binds_every_write_to_read_receipt_and_current_lease():
    calls = []
    def post(path, payload):
        calls.append((path, payload))
        return {'binding_sha256': 'a'*64, 'entries': {}} if path.endswith('/read') else {'duplicate': False}
    checkpoint = adapter(post)
    assert checkpoint.load() == {}
    assert checkpoint.save('parse:manifest', {'source_type': 'text/plain', 'segment_count': 1}) == {'duplicate': False}
    assert calls[0] == ('/internal/jobs/job-fixture/document-checkpoints/read', {'worker_id': 'worker-fixture', 'attempt': 2, 'fence': 7})
    assert calls[1][1] == {'worker_id': 'worker-fixture', 'attempt': 2, 'fence': 7, 'binding_sha256': 'a'*64,
                         'unit_key': 'parse:manifest', 'data': {'source_type': 'text/plain', 'segment_count': 1}}


def test_checkpoint_transport_never_writes_without_verified_read():
    checkpoint = adapter(lambda *a: pytest.fail('transport must not be called'))
    with pytest.raises(RuntimeError, match='DOCUMENT_CHECKPOINT_NOT_INITIALIZED'):
        checkpoint.save('translation:started', {'started_at': 'fixture'})


def test_checkpoint_transport_cancelled_or_uncertain_lease_stops_read_and_write():
    checkpoint = adapter(lambda *a: pytest.fail('transport must not be called'), cancelled=lambda: True)
    for operation in (checkpoint.load, lambda: checkpoint.save('translation:started', {'started_at': 'fixture'})):
        with pytest.raises(RuntimeError, match='DOCUMENT_CHECKPOINT_CANCELLED'):
            operation()


def test_checkpoint_transport_ambiguous_write_does_not_blindly_retry():
    calls = []
    def post(path, payload):
        calls.append(path)
        if path.endswith('/read'):
            return {'binding_sha256': 'a'*64, 'entries': {}}
        raise httpx.ReadTimeout('Synthetic response lost after durable write')
    checkpoint = adapter(post)
    checkpoint.load()
    with pytest.raises(CheckpointFailure) as error:
        checkpoint.save('translation:started', {'started_at': 'fixture'})
    assert error.value.diagnostic.code == 'CHECKPOINT_TRANSPORT_UNKNOWN'
    assert error.value.diagnostic.outcome == 'UNKNOWN'
    assert len(calls) == 2
