"""Independent hand-checkable page, publication, revision and governance journeys."""
import base64
import json
import uuid
from decimal import Decimal

import pytest
from apps.api import data_continuity as paging
from apps.api.core import digest
from apps.api.data import demo_payload, load_rows
from test_reference_data import reference_payload, send

PREFIX = '/api/v1'


def post(client, path, body=None, key=None):
    return client.post(PREFIX + path, json=body if body is not None else {}, headers={'Idempotency-Key': key or str(uuid.uuid4())})


def ok(response):
    assert response.status_code in (200, 201), response.text
    return response.json()


def setup_source(client):
    fixture = demo_payload().model_dump(mode='json')
    reference = send(client, PREFIX + '/data/reference-versions', reference_payload(fixture))
    source = ok(post(client, '/data/source-versions', {'source_id': 'synthetic-cont50', 'version': '1', 'mode': 'SYNTHETIC_PAGED', 'source': 'self-authored-fixture', 'license': 'synthetic-engineering-only', 'synthetic': True, 'reference_version_id': reference['id'], 'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'}, 'expires_at': '2099-01-01T00:00:00Z'}))
    rows = []
    # Three dates of one security; manually calculable amount = volume * close.
    symbol = fixture['rows'][0]['symbol']
    for row in fixture['rows']:
        if row['symbol'] == symbol:
            item = {k: v for k, v in row.items() if v is not None and k != 'amount_cny'}
            item['amount'] = str(Decimal(item['volume']) * Decimal(item['close']))
            rows.append(item)
            if len(rows) == 3:
                break
    return source, rows


def plan_run(client, source, chunks, **changes):
    contents = [json.dumps(chunk, sort_keys=True).encode() for chunk in chunks]
    pages = [{'sequence': i, 'input_cursor': f'c{i}', 'next_cursor': None if i == len(chunks)-1 else f'c{i+1}', 'raw_sha256': digest(content), 'declared_rows': len(chunks[i]), 'format': 'json', 'is_last': i == len(chunks)-1} for i, content in enumerate(contents)]
    dates = [r['date'] for chunk in chunks for r in chunk]
    body = {'source_version_id': source['id'], 'name': '合成日线接续', 'scope_id': 'one-symbol', 'start_date': min(dates), 'end_date': max(dates), 'pages': pages, **changes}
    run = ok(post(client, '/data/paged-runs', body))
    return run, contents, body


def page_body(content, sequence):
    return {'input_cursor': f'c{sequence}', 'format': 'json', 'content_base64': base64.b64encode(content).decode()}


def accept_all(client, run, contents):
    return [ok(post(client, f'/data/paged-runs/{run["id"]}/pages/{i}', page_body(content, i))) for i, content in enumerate(contents)]


def test_pages_resume_receipts_and_exact_publication(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [[r] for r in rows])
    late = post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1))
    assert late.status_code == 409
    first = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    replay = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    assert replay['duplicate'] and replay['received_at'] == first['received_at']
    wrong = page_body(contents[0] + b' ', 0)
    assert post(client, f'/data/paged-runs/{run["id"]}/pages/0', wrong).status_code == 409
    for i in (1, 2):
        ok(post(client, f'/data/paged-runs/{run["id"]}/pages/{i}', page_body(contents[i], i)))
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    again = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    assert again['duplicate'] and again['dataset_id'] == published['dataset_id']
    actual = load_rows(app.state.var_dir, published['dataset_id'])
    assert len(actual) == 3
    assert Decimal(actual[0]['amount_cny']) == Decimal(rows[0]['close']) * rows[0]['volume']
    detail = client.get(PREFIX + f'/data/paged-runs/{run["id"]}').json()
    assert detail['accepted_rows'] == 3 and detail['processing_attempts'] == 4
    assert detail['confirmed_cursor'] is None and detail['status'] == 'PUBLISHED'
    assert 'REPLAYED' in {a['status'] for a in detail['attempts']}
    assert published['qualification'] == 'UNKNOWN'


def test_withdrawn_receipt_is_history_not_permission(client):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [[rows[0]], [rows[1]]])
    first = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    revoked = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id': None, 'reason': 'test withdrawal'}))
    replay = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    assert replay['id'] == first['id']
    assert post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1)).status_code == 409
    ok(post(client, f'/data/source-versions/{source["id"]}/restore', {'expected_event_id': revoked['id'], 'reason': 'explicit local restore'}))
    historical = ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id': None, 'reason': 'test withdrawal'}))
    assert historical['id'] == revoked['id'] and historical['duplicate']
    assert post(client, f'/data/paged-runs/{run["id"]}/pages/1', page_body(contents[1], 1)).status_code == 409


def test_correction_keeps_old_snapshot_and_separates_coverage(client, app):
    source, rows = setup_source(client)
    initial, contents, _ = plan_run(client, source, [rows])
    accept_all(client, initial, contents)
    published = ok(post(client, f'/data/paged-runs/{initial["id"]}/publish'))
    old_rows = load_rows(app.state.var_dir, published['dataset_id'], include_revisions=True)
    change = {**rows[0], 'revision': 2, 'available_at': rows[1]['available_at']}
    change['volume'] += 100
    change['amount'] = str(Decimal(change['close']) * change['volume'])
    correction, content, _ = plan_run(client, source, [[change]], run_kind='CORRECTION', parent_dataset_id=published['dataset_id'])
    accept_all(client, correction, content)
    corrected = ok(post(client, f'/data/paged-runs/{correction["id"]}/publish'))
    assert corrected['coverage'] == published['coverage'] and corrected['correction_seq'] == 1
    assert load_rows(app.state.var_dir, published['dataset_id'], include_revisions=True) == old_rows
    historical = load_rows(app.state.var_dir, corrected['dataset_id'], as_of=rows[0]['available_at'])
    assert len(historical) == 1 and historical[0]['revision'] == 1
    later = load_rows(app.state.var_dir, corrected['dataset_id'], as_of=rows[1]['available_at'])
    assert later[0]['revision'] == 2
    # No source row was actually received back in the synthetic historical year.
    assert load_rows(app.state.var_dir, corrected['dataset_id'], as_of=rows[1]['available_at'], knowledge_mode='replay') == []


def test_publish_receipt_crash_recovers_without_new_publication(client, app, monkeypatch):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    def crash(stage):
        if stage == 'after_publication_commit':
            raise RuntimeError('simulated lost response after committed publication')
    monkeypatch.setattr(paging, '_fault', crash)
    failed = post(client, f'/data/paged-runs/{run["id"]}/publish')
    assert failed.status_code == 500
    intent = paging.get_run(app.state.var_dir, run['id'])['publication_intent']
    assert intent and paging.read(app.state.var_dir, 'page_publication_receipts', run['id'], optional=True) is None
    monkeypatch.setattr(paging, '_fault', lambda stage: None)
    result = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    assert result['publication_ref'] == intent['publication_ref']
    assert result['dataset_id'] == intent['dataset_id']


def test_budget_cannot_reset_and_cancel_receipt_replays(client):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows], max_attempts=1)
    wrong = page_body(contents[0] + b' ', 0)
    assert post(client, f'/data/paged-runs/{run["id"]}/pages/0', wrong).status_code == 409
    assert post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)).status_code == 409
    state = client.get(PREFIX + f'/data/paged-runs/{run["id"]}').json()
    control = {'expected_state': state['status'], 'expected_sha256': state['run_sha256'], 'reason': 'stop failed plan'}
    assert post(client, f'/data/paged-runs/{run["id"]}/resume', control).status_code == 409
    cancelled = ok(post(client, f'/data/paged-runs/{run["id"]}/cancel', control))
    replay = ok(post(client, f'/data/paged-runs/{run["id"]}/cancel', control))
    assert replay['id'] == cancelled['id'] and replay['duplicate']
    assert client.get(PREFIX + f'/data/paged-runs/{run["id"]}').json()['processing_attempts'] == 1


def test_fixed_plan_and_schema_reject_partial(client):
    source, rows = setup_source(client)
    run, _, body = plan_run(client, source, [rows])
    altered = {**body, 'pages': [{**body['pages'][0], 'next_cursor': 'bad'}]}
    assert post(client, '/data/paged-runs', altered).status_code == 422
    import sqlite3
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE page_sources(id TEXT PRIMARY KEY)')
    with pytest.raises(ValueError, match='incomplete'):
        paging.create_schema(c)


def crash_process(var, run_id, stage, body=None):
    import subprocess
    import sys
    script = '''
import json,os,sys
from types import SimpleNamespace
from apps.api import data_continuity as p
item=json.load(sys.stdin)
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=item['var'])))
def crash(stage):
    if stage==item['stage']: os._exit(71)
p._fault=crash
if item['body'] is not None:
    p.accept_page(item['run_id'],0,p.PageInput.model_validate(item['body']),request)
else:
    p.publish_run(item['run_id'],request)
raise SystemExit(3)
'''
    result = subprocess.run([sys.executable, '-c', script], input=json.dumps({'var': str(var), 'run_id': run_id, 'stage': stage, 'body': body}), text=True, capture_output=True, timeout=30)
    assert result.returncode == 71, result.stdout + result.stderr


def test_real_process_page_commit_loss_retains_raw_first_reception(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    body = page_body(contents[0], 0)
    crash_process(app.state.var_dir, run['id'], 'before_page_commit', body)
    before = paging.get_run(app.state.var_dir, run['id'])
    assert before['next_sequence'] == 0 and before['processing_attempts'] == 1
    import sqlite3
    from apps.api.raw_inputs import read_record
    with sqlite3.connect(app.state.var_dir / 'business.sqlite') as connection:
        raw_ids = [row[0] for row in connection.execute('SELECT id FROM raw_files')]
    retained = [read_record(app.state.var_dir, 'raw_files', identifier) for identifier in raw_ids]
    assert len(retained) == 1
    accepted = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', body))
    assert accepted['received_at'] == retained[0]['received_at']
    attempts = [a for a in paging.records(app.state.var_dir, 'page_attempts') if a['run_id'] == run['id']]
    assert sorted(a['status'] for a in attempts) == ['ACCEPTED', 'INTERRUPTED']
    ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))


def test_real_process_publish_commit_loss_reconciles_after_source_withdrawal(client, app):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    crash_process(app.state.var_dir, run['id'], 'after_publication_commit')
    intent = paging.get_run(app.state.var_dir, run['id'])['publication_intent']
    assert intent is not None
    ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id': None, 'reason': 'withdraw after committed publication'}))
    restored = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    assert restored['publication_ref'] == intent['publication_ref']
    assert restored['dataset_id'] == intent['dataset_id']
    assert client.get(PREFIX + f'/data/paged-runs/{run["id"]}').json()['current_eligibility'] == 'BLOCKED'


def test_schema_same_named_noop_trigger_and_erased_marker_refuse(client, app):
    import sqlite3
    with sqlite3.connect(app.state.var_dir / 'business.sqlite') as c:
        c.execute('DROP TRIGGER page_receipts_no_update')
        c.execute('CREATE TRIGGER page_receipts_no_update BEFORE UPDATE ON page_receipts BEGIN SELECT 1; END')
        with pytest.raises(ValueError, match='modified'):
            paging.validate_schema(c)
    c = sqlite3.connect(':memory:')
    c.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)')
    c.execute('INSERT INTO settings VALUES(?,?)', (paging.SCHEMA_MARKER, paging.SCHEMA_MARKER_VALUE))
    with pytest.raises(ValueError, match='refusing'):
        paging.create_schema(c)


def test_sealed_read_guard_precedes_any_normalized_page_semantic_decode(client, app, monkeypatch):
    from fastapi import HTTPException
    from apps.api import data, research_access
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [rows])
    accept_all(client, run, contents)
    published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
    original_loads = json.loads
    attempted_arrays = []
    def no_market_array(value, *args, **kwargs):
        text = value.decode() if isinstance(value, (bytes, bytearray)) else value
        if isinstance(text, str) and text.lstrip().startswith('['):
            attempted_arrays.append(True)
            raise AssertionError('sealed market rows decoded before access gate')
        return original_loads(value, *args, **kwargs)
    # Intercept the parser, not merely the helper under repair. All metadata
    # records remain JSON objects; normalized market pages are JSON arrays.
    monkeypatch.setattr(paging.json, 'loads', no_market_array)
    assert data.get_dataset_manifest(app.state.var_dir, published['dataset_id'])['id'] == published['dataset_id']
    monkeypatch.setattr(research_access, 'read_bounds', lambda *args, **kwargs: {'start': rows[0]['date'], 'end': rows[0]['date']})
    with pytest.raises(HTTPException) as denied:
        data.load_rows(app.state.var_dir, published['dataset_id'])
    assert denied.value.status_code == 409
    assert denied.value.detail['code'] == 'WALKFORWARD_NORMALIZED_INPUT_UNSUPPORTED'
    assert attempted_arrays == []



def test_operator_pause_resume_preserves_committed_prefix_and_budget(client):
    source, rows = setup_source(client)
    run, contents, _ = plan_run(client, source, [[rows[0]], rows[1:]])
    first = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0', page_body(contents[0], 0)))
    path = f'/data/paged-runs/{run["id"]}'
    before = client.get(PREFIX + path).json()
    fixed = ('spec', 'request_hash', 'plan_sha256', 'confirmed_cursor', 'next_sequence', 'accepted_rows', 'accepted_bytes', 'processing_attempts')
    command = {'expected_state': before['status'], 'expected_sha256': before['run_sha256'], 'reason': 'operator needs a bounded break'}
    paused = ok(post(client, path + '/pause', command))
    waiting = client.get(PREFIX + path).json()
    assert waiting['status'] == 'WAITING' and waiting['error_code'] == 'PAGE_OPERATOR_PAUSED'
    assert {k: waiting[k] for k in fixed} == {k: before[k] for k in fixed}
    assert post(client, path + '/pages/1', page_body(contents[1], 1)).status_code == 409
    assert ok(post(client, path + '/pages/0', page_body(contents[0], 0)))['id'] == first['id']
    resume = {'expected_state': waiting['status'], 'expected_sha256': waiting['run_sha256'], 'reason': 'explicitly continue original plan'}
    resumed = ok(post(client, path + '/resume', resume))
    current = client.get(PREFIX + path).json()
    assert current['status'] == 'RECEIVING'
    assert {k: current[k] for k in fixed} == {k: before[k] for k in fixed}
    assert ok(post(client, path + '/resume', resume))['id'] == resumed['id']
    assert ok(post(client, path + '/pause', command))['id'] == paused['id']
    assert client.get(PREFIX + path).json()['status'] == 'RECEIVING'  # old receipt never re-pauses
    ok(post(client, path + '/pages/1', page_body(contents[1], 1)))
    ok(post(client, path + '/publish'))


def test_pause_resume_roles_cas_withdrawal_and_terminal_states(client, app):
    source, rows = setup_source(client)
    run, _, _ = plan_run(client, source, [rows])
    path = f'/data/paged-runs/{run["id"]}'
    command = {'expected_state': run['status'], 'expected_sha256': run['run_sha256'], 'reason': 'explicit pause'}
    denied = client.post(PREFIX + path + '/pause', json=command, headers={'Authorization': 'Bearer ' + app.state.tokens['researcher'], 'Idempotency-Key': str(uuid.uuid4())})
    assert denied.status_code == 403
    ok(post(client, path + '/pause', command))
    assert post(client, path + '/pause', {**command, 'reason': 'stale new command'}).status_code == 409
    waiting = client.get(PREFIX + path).json()
    resume = {'expected_state': waiting['status'], 'expected_sha256': waiting['run_sha256'], 'reason': 'resume after revoke must fail'}
    ok(post(client, f'/data/source-versions/{source["id"]}/withdraw', {'expected_event_id': None, 'reason': 'stop source'}))
    assert post(client, path + '/resume', resume).status_code == 409
    ok(post(client, path + '/cancel', resume))
    cancelled = client.get(PREFIX + path).json()
    assert cancelled['status'] == 'CANCELLED'
    assert post(client, path + '/resume', {'expected_state': cancelled['status'], 'expected_sha256': cancelled['run_sha256'], 'reason': 'no terminal resurrection'}).status_code == 409



def test_real_parquet_timeout_waiting_survives_new_process_and_bounded_resume(client, app, monkeypatch):
    import io
    import subprocess
    import sys
    import pyarrow as pa
    import pyarrow.parquet as pq
    from apps.api import raw_parquet
    source, rows = setup_source(client)
    output = io.BytesIO()
    pq.write_table(pa.Table.from_pylist(rows), output)
    raw = output.getvalue()
    spec = {'source_version_id': source['id'], 'name': 'bounded decoder timeout', 'scope_id': 'timeout-scope', 'start_date': min(r['date'] for r in rows), 'end_date': max(r['date'] for r in rows), 'max_attempts': 2, 'pages': [{'sequence': 0, 'input_cursor': 'c0', 'next_cursor': None, 'raw_sha256': digest(raw), 'declared_rows': len(rows), 'format': 'parquet', 'is_last': True}]}
    run = ok(post(client, '/data/paged-runs', spec))
    path = f'/data/paged-runs/{run["id"]}'
    payload = {'input_cursor': 'c0', 'format': 'parquet', 'content_base64': base64.b64encode(raw).decode()}
    real_run, real_popen = subprocess.run, subprocess.Popen
    children = []
    def track(*args, **kwargs):
        child = real_popen(*args, **kwargs)
        children.append(child)
        return child
    def bounded_timeout(command, **kwargs):
        assert command[0] == sys.executable and command[1] == '-I' and command[-1] == '--decode'
        assert kwargs['timeout'] == 15
        kwargs['timeout'] = 0.25
        return real_run([sys.executable, '-I', '-c', 'import time;time.sleep(30)'], **kwargs)
    with monkeypatch.context() as patcher:
        patcher.setattr(raw_parquet.subprocess, 'Popen', track)
        patcher.setattr(raw_parquet.subprocess, 'run', bounded_timeout)
        failed = post(client, path + '/pages/0', payload)
    assert failed.status_code == 422 and failed.json()['error']['code'] == 'PARQUET_TIMEOUT'
    assert children and all(child.poll() is not None for child in children)
    waiting = client.get(PREFIX + path).json()
    assert waiting['status'] == 'WAITING' and waiting['error_code'] == 'PARQUET_TIMEOUT'
    assert waiting['processing_attempts'] == 1 and waiting['next_sequence'] == 0 and waiting['accepted_rows'] == 0
    assert waiting['receipts'] == [] and waiting['publication_intent'] is None
    assert waiting['attempts'][0]['status'] == 'REJECTED'
    assert waiting['attempts'][0]['error_code'] == 'PARQUET_TIMEOUT'
    # A genuinely new process reopens durable state, sees WAITING and issues the
    # same domain control used by the authenticated HTTP route. No DB injection.
    script = """
import json,sys
from types import SimpleNamespace
from apps.api import data_continuity as p
from apps.api.core import digest
item=json.load(sys.stdin)
run=p.get_run(item['var'],item['run_id'])
assert run['status']=='WAITING' and run['error_code']=='PARQUET_TIMEOUT'
assert run['processing_attempts']==1 and run['next_sequence']==0
request=SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=item['var'])))
p.resume_run(run['id'],p.RunControl(expected_state='WAITING',expected_sha256=digest(run),reason='explicit bounded restart continuation'),request)
print('NEW_PROCESS_WAITING_AND_RESUME_CONFIRMED')
"""
    child = real_run([sys.executable, '-c', script], input=json.dumps({'var': str(app.state.var_dir), 'run_id': run['id']}), text=True, capture_output=True, timeout=30)
    assert child.returncode == 0 and 'NEW_PROCESS_WAITING_AND_RESUME_CONFIRMED' in child.stdout, child.stderr
    resumed = client.get(PREFIX + path).json()
    assert resumed['status'] == 'RECEIVING' and resumed['processing_attempts'] == 1
    assert resumed['spec'] == waiting['spec'] and resumed['confirmed_cursor'] == waiting['confirmed_cursor']
    ok(post(client, path + '/pages/0', payload))  # real protected decoder, no timeout substitution
    completed = client.get(PREFIX + path).json()
    assert completed['processing_attempts'] == 2 and completed['accepted_rows'] == len(rows)
    ok(post(client, path + '/publish'))
