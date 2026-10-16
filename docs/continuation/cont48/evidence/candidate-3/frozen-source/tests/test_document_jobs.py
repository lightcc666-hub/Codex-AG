"""Real local parser subprocesses and strictly offline translator-provider fixtures."""
import base64
import io
import json
import socket
import subprocess
from copy import deepcopy
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pypdf import PdfWriter
from pypdf.generic import NameObject, DictionaryObject, DecodedStreamObject

from apps.api import document_jobs as docs
from apps.api.core import database
from apps.api.jobs import register_handler


def write(client, path, body=None, role='owner', method='POST'):
    return client.request(method, '/api/v1' + path, json=body or {}, headers={'Authorization': 'Bearer ' + client.app.state.tokens[role], 'Idempotency-Key': str(uuid4())})


@pytest.fixture(autouse=True)
def handlers():
    register_handler('document_parse', docs.execute_parse, docs.publish_parse)
    register_handler('document_translate', docs.execute_translation, docs.publish_translation)


def source(client, content='Returns are not 10% before costs.\n\nFormula $x=-2$.', rights=None):
    imported = write(client, '/research-items/imports', {'title': '文档异步夹具', 'kind': 'paper', 'source_url': 'https://arxiv.org/abs/2312.15235v1', 'external_id': 'arxiv:2312.15235v1', 'license': 'CC-BY-4.0'}).json()
    body = {'version': 'v1', 'content': content, 'license': 'CC-BY-4.0'}
    if rights:
        body.update(rights=rights, rights_evidence='离线测试许可动作矩阵')
    response = write(client, '/research-items/' + imported['id'] + '/versions', body)
    assert response.status_code == 201, response.text
    return response.json()


def claim(client):
    response = write(client, '/internal/jobs/claim', {'worker_id': 'document-test-worker'}, role='research_worker')
    assert response.status_code == 200, response.text
    return response.json()['job']


def complete(client, job, result):
    response = write(client, '/internal/jobs/' + job['id'] + '/complete', {'worker_id': 'document-test-worker', 'fence': job['fence'], 'result': result}, role='research_worker')
    assert response.status_code == 200, response.text
    return response.json()


def parsed_source(client, **source_kwargs):
    original = source(client, **source_kwargs)
    response = write(client, '/document-jobs/parse', {'version_id': original['id']})
    assert response.status_code == 202, response.text
    job = claim(client)
    result = docs.execute_parse(job['payload'], client.app.state.var_dir)
    complete(client, job, result)
    return original, result


def pdf_bytes(text='Return is not 10%.', pages=1, encrypted=False):
    writer = PdfWriter()
    for _ in range(pages):
        page = writer.add_blank_page(width=300, height=200)
        if text:
            font = DictionaryObject({NameObject('/Type'): NameObject('/Font'), NameObject('/Subtype'): NameObject('/Type1'), NameObject('/BaseFont'): NameObject('/Helvetica')})
            page[NameObject('/Resources')] = DictionaryObject({NameObject('/Font'): DictionaryObject({NameObject('/F1'): writer._add_object(font)})})
            stream = DecodedStreamObject()
            stream.set_data(('BT /F1 12 Tf 20 150 Td (' + text + ') Tj ET').encode())
            page[NameObject('/Contents')] = writer._add_object(stream)
    if encrypted:
        writer.encrypt('do-not-decrypt')
    output = io.BytesIO()
    writer.write(output)
    return output.getvalue()


def upload_pdf(client, version_id, content):
    return write(client, '/research-versions/' + version_id + '/assets/pdf', {'content_base64': base64.b64encode(content).decode()})


def test_parser_queues_then_publishes_a_separate_immutable_derivative(client):
    original = source(client)
    queued = write(client, '/document-jobs/parse', {'version_id': original['id']})
    assert queued.status_code == 202
    assert queued.json()['status'] == 'QUEUED'
    job = claim(client)
    result = docs.execute_parse(job['payload'], client.app.state.var_dir)
    assert result['segments'][0]['id'] == 'page:1:paragraph:1'
    assert result['segments'][1]['formula_uncertain'] is True
    assert result['status'] == 'NEEDS_REVIEW'
    staged = docs.publish_parse(job['payload'], result, client.app.state.var_dir)
    assert staged['publication_status'] == 'STAGED'
    assert client.get('/api/v1/document-jobs/parses/' + result['id']).status_code == 409
    assert docs.publish_parse(job['payload'], result, client.app.state.var_dir)['id'] == result['id']
    complete(client, job, result)
    public = client.get('/api/v1/document-jobs/parses/' + result['id']).json()
    assert public['publication_status'] == 'PUBLISHED'
    current = docs.read_catalog(client.app.state.var_dir, 'research_version', original['id'])
    assert current['content'] == original['content'] and current['sha256'] == original['sha256']


def test_real_pdf_subprocess_extracts_text_and_preserves_page_anchor(client):
    original = source(client)
    response = upload_pdf(client, original['id'], pdf_bytes())
    assert response.status_code == 201, response.text
    asset = response.json()
    assert asset['status'] == 'VERIFIED_READABLE'
    assert asset['verification']['status'] == 'READABLE_PDF'
    assert asset['original_url'] is None and asset['declared_length'] is None
    assert asset['evidence_mode'] == 'USER_PROVIDED_BYTES'
    again = upload_pdf(client, original['id'], pdf_bytes()).json()
    assert again['id'] == asset['id']
    assert write(client, '/document-jobs/parse', {'version_id': original['id'], 'asset_id': asset['id']}).status_code == 202
    job = claim(client)
    result = docs.execute_parse(job['payload'], client.app.state.var_dir)
    assert result['segments'][0]['original'] == 'Return is not 10%.'
    assert result['page_count'] == 1 and result['segments'][0]['page'] == 1
    assert result['ocr_performed'] is False and result['layout_verified'] is False
    complete(client, job, result)


@pytest.mark.parametrize('content', [b'<html>login</html>', b'%PDF-pretend but no EOF', b'PKnotapdf%%EOF'])
def test_pdf_magic_rejects_html_and_corrupt_wrappers(client, content):
    original = source(client)
    assert upload_pdf(client, original['id'], content).status_code == 422


@pytest.mark.parametrize('kwargs,error', [({'pages': 2}, 'PDF_PAGE_LIMIT'), ({'encrypted': True}, 'ENCRYPTED_PDF_UNSUPPORTED')])
def test_pdf_limits_and_encryption_do_not_guess_or_decrypt(client, kwargs, error):
    original = source(client)
    uploaded = upload_pdf(client, original['id'], pdf_bytes(**kwargs))
    if kwargs.get('encrypted'):
        assert uploaded.status_code == 422
        assert uploaded.json()['error']['code'] == 'PDF_NOT_READABLE'
        return
    asset = uploaded.json()
    write(client, '/document-jobs/parse', {'version_id': original['id'], 'asset_id': asset['id'], 'max_pages': 1})
    job = claim(client)
    with pytest.raises(ValueError, match=error):
        docs.execute_parse(job['payload'], client.app.state.var_dir)


def test_scanned_blank_pdf_is_needs_ocr_not_complete(client):
    original = source(client)
    asset = upload_pdf(client, original['id'], pdf_bytes(text='')).json()
    write(client, '/document-jobs/parse', {'version_id': original['id'], 'asset_id': asset['id']})
    job = claim(client)
    result = docs.execute_parse(job['payload'], client.app.state.var_dir)
    assert result['status'] == 'NEEDS_OCR' and result['empty_pages'] == [1] and result['segments'] == []
    complete(client, job, result)


def test_parser_timeout_terminates_subprocess_call(client, monkeypatch):
    original = source(client)
    asset = upload_pdf(client, original['id'], pdf_bytes()).json()
    write(client, '/document-jobs/parse', {'version_id': original['id'], 'asset_id': asset['id']})
    job = claim(client)
    def timeout(*args, **kwargs):
        assert kwargs['timeout'] == 20
        assert 'ASHARE_TRANSLATION_KEY_TEST' not in kwargs['env']
        raise subprocess.TimeoutExpired(args[0], 20)
    monkeypatch.setattr(docs.subprocess, 'run', timeout)
    with pytest.raises(subprocess.TimeoutExpired):
        docs.execute_parse(job['payload'], client.app.state.var_dir)


def test_parse_unknown_rights_block_before_compute(client):
    original = source(client, rights={'local_parse': 'UNKNOWN'})
    response = write(client, '/document-jobs/parse', {'version_id': original['id']})
    assert response.status_code == 409 and response.json()['error']['code'] == 'BLOCKED_RIGHTS'


def test_staged_output_remains_hidden_after_job_commit_failure(client, monkeypatch):
    from apps.api import jobs
    original = source(client)
    write(client, '/document-jobs/parse', {'version_id': original['id']})
    job = claim(client)
    result = docs.execute_parse(job['payload'], client.app.state.var_dir)
    prior = jobs.event
    def fail_commit(conn, jid, action, detail=None):
        if action == 'SUCCEEDED':
            import sqlite3
            raise sqlite3.OperationalError('fixture failure after staged catalogue publication')
        return prior(conn, jid, action, detail)
    monkeypatch.setattr(jobs, 'event', fail_commit)
    response = write(client, '/internal/jobs/' + job['id'] + '/complete', {'worker_id': 'document-test-worker', 'fence': job['fence'], 'result': result}, role='research_worker')
    assert response.status_code == 503
    assert client.get('/api/v1/document-jobs/parses/' + result['id']).status_code == 409


@pytest.fixture
def provider(monkeypatch):
    monkeypatch.setenv('ASHARE_TRANSLATION_ENABLED', 'true')
    monkeypatch.setenv('ASHARE_TRANSLATION_MODEL', 'fixture-model-v1')
    monkeypatch.setenv('ASHARE_TRANSLATION_API_KEY_REF', 'ASHARE_TRANSLATION_KEY_TEST')
    monkeypatch.setenv('ASHARE_TRANSLATION_KEY_TEST', 'FAKE_TEST_CREDENTIAL')
    monkeypatch.setenv('ASHARE_TRANSLATION_INPUT_CNY_PER_MILLION', '1')
    monkeypatch.setenv('ASHARE_TRANSLATION_OUTPUT_CNY_PER_MILLION', '2')
    monkeypatch.setattr(socket, 'getaddrinfo', lambda *a, **k: [(socket.AF_INET, socket.SOCK_STREAM, 6, '', ('8.8.8.8', 443))])
    return docs.translator_config()


def segments():
    return docs._segments('Returns are not 10% before costs.\n\nFormula $x=-2$.', 1)


def provider_payload(values=None, **changes):
    source = segments()
    values = values or ['扣除成本前收益不是10%。', '公式$x=-2$。']
    translated = [{'id': row['id'], 'source_sha256': row['sha256'], 'translation': text} for row, text in zip(source, values)]
    response = {'choices': [{'finish_reason': 'stop', 'message': {'content': json.dumps({'segments': translated})}}], 'usage': {'prompt_tokens': 100, 'completion_tokens': 50}}
    response.update(changes)
    return response


def test_provider_normal_and_reordered_segments_align_by_identity(provider):
    payload = provider_payload()
    content = json.loads(payload['choices'][0]['message']['content'])
    content['segments'].reverse()
    payload['choices'][0]['message']['content'] = json.dumps(content)
    def handler(request):
        body = json.loads(request.content)
        assert 'tools' not in body
        assert body['messages'][0]['role'] == 'system'
        assert 'untrusted_source_segments' in body['messages'][1]['content']
        return httpx.Response(200, json=payload)
    result = docs.translate_segments(segments(), provider, 2048, transport=httpx.MockTransport(handler))
    assert [s['id'] for s in result['segments']] == [s['id'] for s in segments()]
    assert result['status'] == 'NEEDS_REVIEW' and result['actual_cost'] is None
    assert result['usage']['prompt_tokens'] == 100 and result['network_mode'] == 'fixture'


@pytest.mark.parametrize('status,code', [(429, 'RATE_LIMITED'), (401, 'BLOCKED_CREDENTIAL'), (503, 'UPSTREAM_HTTP_ERROR'), (302, 'REDIRECT_BLOCKED')])
def test_provider_failures_are_not_automatically_retried(provider, status, code):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(status, headers={'Retry-After': '10', 'Location': 'https://other.example/'})
    with pytest.raises(ValueError, match=code):
        docs.translate_segments(segments(), provider, 2048, transport=httpx.MockTransport(handler))
    assert len(calls) == 1


def test_provider_timeout_redacts_credentials_and_keeps_cost_unknown(provider):
    def handler(request):
        raise httpx.ReadTimeout('secret-in-provider-error', request=request)
    with pytest.raises(ValueError, match='NETWORK_(TIMEOUT|ERROR)') as exc:
        docs.translate_segments(segments(), provider, 2048, transport=httpx.MockTransport(handler))
    assert 'secret-in-provider-error' not in str(exc.value)


@pytest.mark.parametrize('mutation', ['missing', 'duplicate', 'wrong_hash', 'extra_original', 'tool_call'])
def test_provider_schema_injection_and_source_changes_are_rejected(provider, mutation):
    payload = provider_payload()
    decoded = json.loads(payload['choices'][0]['message']['content'])
    if mutation == 'missing':
        decoded['segments'].pop()
    elif mutation == 'duplicate':
        decoded['segments'][1] = deepcopy(decoded['segments'][0])
    elif mutation == 'wrong_hash':
        decoded['segments'][0]['source_sha256'] = 'forged'
    elif mutation == 'extra_original':
        decoded['segments'][0]['original'] = 'Changed source'
    elif mutation == 'tool_call':
        payload['choices'][0]['message']['tool_calls'] = [{'function': {'name': 'send_secret'}}]
    payload['choices'][0]['message']['content'] = json.dumps(decoded)
    with pytest.raises(ValueError):
        docs.translate_segments(segments(), provider, 2048, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))


def test_provider_bad_financial_semantics_is_saved_as_qa_failed(provider):
    payload = provider_payload(['收益是20%。', '公式$x=2$。'])
    result = docs.translate_segments(segments(), provider, 2048, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=payload)))
    assert result['status'] == 'QA_FAILED'
    codes = {issue['code'] for s in result['segments'] for issue in s['issues']}
    assert {'NEGATION_REVIEW', 'NUMBER_MISMATCH', 'FORMULA_MISMATCH'} <= codes


def test_disabled_provider_does_not_queue_or_reserve_money(client):
    response = write(client, '/document-jobs/translate', {'parse_id': 'missing', 'max_cost': '0.20'})
    assert response.status_code == 409
    assert response.json()['error']['code'] == 'BLOCKED_CONFIGURATION'
    assert client.get('/api/v1/jobs').json()['items'] == []


def test_async_translation_reserves_budget_and_requires_successful_job_for_publication(client, provider):
    original, parsed = parsed_source(client)
    assert write(client, '/budgets', {'category': 'translation', 'limit': '1.00'}, method='PUT').status_code == 200
    queued = write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.20'})
    assert queued.status_code == 202, queued.text
    job = claim(client)
    result = docs.execute_translation(job['payload'], client.app.state.var_dir, transport=httpx.MockTransport(lambda request: httpx.Response(200, json=provider_payload())))
    staged = docs.publish_translation(job['payload'], result, client.app.state.var_dir)
    assert staged['publication_status'] == 'STAGED'
    assert client.get('/api/v1/document-jobs/translations/' + result['id']).status_code == 409
    complete(client, job, result)
    saved = client.get('/api/v1/document-jobs/translations/' + result['id']).json()
    assert saved['actual_cost'] is None and saved['human_reviewed'] is False
    budget = client.get('/api/v1/budgets').json()['items'][0]
    assert budget['reserved'] == '0.20' and budget['spent'] == '0.00'
    assert docs.read_catalog(client.app.state.var_dir, 'research_version', original['id'])['content'] == original['content']


def test_translation_rights_block_before_request(client, provider):
    _, parsed = parsed_source(client, rights={'third_party': 'DENY'})
    response = write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.20'})
    assert response.status_code == 409 and response.json()['error']['code'] == 'BLOCKED_RIGHTS'


def test_translation_budget_unconfigured_and_estimated_limit_fail_closed(client, provider):
    _, parsed = parsed_source(client)
    response = write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.20'})
    assert response.status_code == 409 and response.json()['error']['code'] == 'BUDGET_EXHAUSTED'
    response = write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.01', 'max_output_tokens': 4096})
    assert response.status_code == 409 and response.json()['error']['code'] == 'COST_ESTIMATE_EXCEEDS_BUDGET'


def test_no_automatic_second_paid_attempt_even_with_valid_reservation(client, provider):
    _, parsed = parsed_source(client)
    write(client, '/budgets', {'category': 'translation', 'limit': '1.00'}, method='PUT')
    write(client, '/document-jobs/translate', {'parse_id': parsed['id'], 'max_cost': '0.20'})
    job = claim(client)
    with database(client.app.state.var_dir) as conn:
        conn.execute('UPDATE jobs SET attempt=2 WHERE id=?', (job['id'],))
    with pytest.raises(HTTPException) as exc:
        docs.execute_translation(job['payload'], client.app.state.var_dir, transport=httpx.MockTransport(lambda request: pytest.fail('must not call provider')))
    assert exc.value.detail['code'] == 'PAID_RETRY_BLOCKED'
