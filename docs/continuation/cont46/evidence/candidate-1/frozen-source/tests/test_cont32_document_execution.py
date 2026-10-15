"""Executor checks with synthetic documents/providers; checkpoint store is an adapter fixture."""
from copy import deepcopy

import httpx
import pytest
from fastapi import HTTPException

from apps.api import document_jobs as docs
from apps.api.core import database
from tests.test_document_jobs import source, write, claim, complete, parsed_source, upload_pdf, pdf_bytes, provider, provider_payload


class Checkpoints:
    """In-memory adapter for executor-only tests; durable API tested independently."""
    def __init__(self, fail_after=None, fail_before=None):
        self.entries = {}
        self.fail_after = fail_after
        self.fail_before = fail_before

    def load(self):
        return deepcopy(self.entries)

    def save(self, key, payload):
        if key == self.fail_before:
            raise OSError('injected checkpoint commit failure')
        if key in self.entries:
            assert self.entries[key] == payload
        self.entries[key] = deepcopy(payload)
        if key == self.fail_after:
            raise OSError('injected process interruption after checkpoint')


def parse_job(client, *, pdf=False):
    original = source(client)
    body = {'version_id': original['id']}
    if pdf:
        asset = upload_pdf(client, original['id'], pdf_bytes(pages=3)).json()
        body['asset_id'] = asset['id']
    assert write(client, '/document-jobs/parse', body).status_code == 202
    return original, claim(client)


def test_real_pdf_resumes_only_missing_pages_and_matches_full_parse(client, monkeypatch):
    original, job = parse_job(client, pdf=True)
    checkpoint = Checkpoints(fail_after='page:1')
    calls = []
    unit = docs._pdf_unit
    def record(*args):
        calls.append(args[2])
        return unit(*args)
    monkeypatch.setattr(docs, '_pdf_unit', record)
    with pytest.raises(OSError):
        docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    assert calls == [0, 1]
    checkpoint.fail_after = None
    result = docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    assert calls == [0, 1, 2, 3]
    assert result == docs.execute_parse(job['payload'], client.app.state.var_dir)
    complete(client, job, result)


def test_text_segments_reuse_fixed_old_version_when_new_version_arrives(client, monkeypatch):
    original, job = parse_job(client)
    checkpoint = Checkpoints(fail_after='segment:1')
    with pytest.raises(OSError):
        docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    assert write(client, '/research-items/' + original['item_id'] + '/versions',
                 {'version': 'v2', 'content': 'Changed paper source.', 'license': 'CC-BY-4.0'}).status_code == 201
    calls = []
    segment = docs._segment
    def record(paragraph, page, index):
        calls.append(index)
        return segment(paragraph, page, index)
    monkeypatch.setattr(docs, '_segment', record)
    checkpoint.fail_after = None
    result = docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    assert calls == [1]
    assert result['version_id'] == original['id']
    assert result['source_sha256'] == original['sha256']
    assert result['segments'][0]['original'] == 'Returns are not 10% before costs.'


def test_corrupt_text_checkpoint_is_rejected_without_silent_recompute(client, monkeypatch):
    _, job = parse_job(client)
    checkpoint = Checkpoints(fail_after='segment:1')
    with pytest.raises(OSError):
        docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    checkpoint.entries['segment:1']['segment']['original'] = 'different original'
    monkeypatch.setattr(docs, '_segment', lambda *a: pytest.fail('corrupt committed unit must not be silently regenerated'))
    with pytest.raises(ValueError, match='DOCUMENT_CHECKPOINT_INTEGRITY'):
        docs.execute_parse(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)


def translation_job(client):
    _, parsed = parsed_source(client)
    assert write(client, '/budgets', {'category': 'translation', 'limit': '1.00'}, method='PUT').status_code == 200
    assert write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.20'}).status_code == 202
    return claim(client)


def test_durable_returned_translation_replays_offline_after_restart_without_charge(client, provider, monkeypatch):
    job = translation_job(client)
    checkpoint = Checkpoints(fail_after='translation:result')
    calls = []
    def handler(request):
        assert 'translation:started' in checkpoint.entries
        calls.append(request)
        return httpx.Response(200, json=provider_payload())
    with pytest.raises(OSError):
        docs.execute_translation(job['payload'], client.app.state.var_dir, checkpoint=checkpoint, transport=httpx.MockTransport(handler))
    with database(client.app.state.var_dir) as db:
        db.execute('UPDATE jobs SET attempt=2,fence=fence+1 WHERE id=?', (job['id'],))
        from apps.api.queue_clock import register_lease
        fresh=db.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone()
        register_lease(db,fresh)
        job={**job,'attempt':fresh['attempt'],'fence':fresh['fence']}
    monkeypatch.setenv('ASHARE_TRANSLATION_ENABLED', 'false')
    monkeypatch.delenv('ASHARE_TRANSLATION_KEY_TEST')
    checkpoint.fail_after = None
    result = docs.execute_translation(job['payload'], client.app.state.var_dir, checkpoint=checkpoint)
    assert result == checkpoint.entries['translation:result']
    assert len(calls) == 1 and result['actual_cost'] is None
    complete(client, job, result)
    assert client.get('/api/v1/budgets').json()['items'][0]['reserved'] == '0.20'


@pytest.mark.parametrize('point', ['request_timeout', 'result_commit_failure'])
def test_unknown_translation_never_reissues_same_attempt_or_later(client, provider, point):
    job = translation_job(client)
    checkpoint = Checkpoints(fail_before='translation:result' if point == 'result_commit_failure' else None)
    calls = []
    def handler(request):
        calls.append(request)
        if point == 'request_timeout':
            raise httpx.ReadTimeout('synthetic timeout', request=request)
        return httpx.Response(200, json=provider_payload())
    with pytest.raises((ValueError, OSError)):
        docs.execute_translation(job['payload'], client.app.state.var_dir, checkpoint=checkpoint, transport=httpx.MockTransport(handler))
    assert list(checkpoint.entries) == ['translation:started']
    for attempt in (1, 2):
        with database(client.app.state.var_dir) as db:
            db.execute('UPDATE jobs SET attempt=? WHERE id=?', (attempt, job['id']))
        with pytest.raises(HTTPException) as error:
            docs.execute_translation(job['payload'], client.app.state.var_dir, checkpoint=checkpoint, transport=httpx.MockTransport(handler))
        assert error.value.detail['code'] == 'PAID_RETRY_BLOCKED'
    assert len(calls) == 1
    assert client.get('/api/v1/budgets').json()['items'][0]['reserved'] == '0.20'


def test_intent_commit_failure_prevents_external_call(client, provider):
    job = translation_job(client)
    checkpoint = Checkpoints(fail_before='translation:started')
    with pytest.raises(OSError):
        docs.execute_translation(job['payload'], client.app.state.var_dir, checkpoint=checkpoint,
            transport=httpx.MockTransport(lambda request: pytest.fail('unrecorded call forbidden')))
