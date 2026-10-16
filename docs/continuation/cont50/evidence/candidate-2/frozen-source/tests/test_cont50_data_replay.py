"""Complete paged originals -> fixed snapshot/PIT -> published rule report offline."""
import base64
from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import sqlite3
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from apps.api import data_continuity_replay as replay
from apps.api.core import digest
from apps.api.data import demo_payload
from test_reference_data import reference_payload
from test_portfolio_research import ok, post


def publish_pages(client, source_id, rows, *, parent=None):
    chunks = [rows[:len(rows)//2], rows[len(rows)//2:]] if len(rows) > 1 else [rows]
    raw = [json.dumps(chunk).encode() for chunk in chunks]
    plans = [{'sequence': i, 'input_cursor': f'page-{i}', 'next_cursor': f'page-{i+1}' if i + 1 < len(raw) else None,
              'raw_sha256': digest(value), 'declared_rows': len(chunks[i]), 'format': 'json', 'is_last': i + 1 == len(raw)} for i, value in enumerate(raw)]
    run = ok(client, '/data/paged-runs', {'source_version_id': source_id, 'name': '离线核验合成分页', 'scope_id': 'replay-fixture',
             'start_date': min(row['date'] for row in rows), 'end_date': max(row['date'] for row in rows), 'pages': plans,
             'run_kind': 'CORRECTION' if parent else 'INITIAL', 'parent_dataset_id': parent})
    for i, value in enumerate(raw):
        ok(client, f"/data/paged-runs/{run['id']}/pages/{i}", {'input_cursor': f'page-{i}', 'format': 'json', 'content_base64': base64.b64encode(value).decode()})
    publication = ok(client, f"/data/paged-runs/{run['id']}/publish", {})
    return run, publication


def prepare(client, app, *, correction=False, research=False):
    payload = demo_payload().model_dump(mode='json')
    reference = ok(client, '/data/reference-versions', reference_payload(payload))
    source = ok(client, '/data/source-versions', {'source_id': 'offline-fixture', 'version': 'v1', 'mode': 'SYNTHETIC_PAGED',
        'source': 'generated-only', 'license': 'owned synthetic fixture', 'synthetic': True,
        'reference_version_id': reference['id'], 'units': {'volume': 'shares', 'amount': 'CNY', 'price': 'CNY_PER_SHARE'},
        'expires_at': (datetime.now(timezone.utc) + timedelta(days=2)).isoformat()})
    rows = [{**{key: value for key, value in row.items() if key not in {'amount_cny', 'ingested_at'}}, 'amount': '10000000'} for row in payload['rows']]
    run, publication = publish_pages(client, source['id'], rows)
    if correction:
        corrected = {**rows[0], 'revision': 2, 'available_at': '2025-01-03T15:06:00+08:00', 'close': '10.01'}
        run, publication = publish_pages(client, source['id'], [corrected], parent=publication['dataset_id'])
    experiment = None
    if research:
        from apps.api.quant import execute_backtest
        experiment = ok(client, '/experiments', {'name': '固定规则及更正离线核验', 'dataset_id': publication['dataset_id']})
        ok(client, '/experiments/' + experiment['id'] + '/runs', {})
        job = ok(client, '/internal/jobs/claim', {'worker_id': 'continuity-replay'}, app, 'research_worker')['job']
        value = execute_backtest(job['payload'], app.state.var_dir)
        ok(client, '/internal/jobs/' + job['id'] + '/complete', {'worker_id': 'continuity-replay', 'fence': job['fence'], 'result': value}, app, 'research_worker')
    envelope = replay.export_bundle(SimpleNamespace(app=app), run['id'], cutoffs=['2025-01-02T23:59:59+08:00', '2025-01-06T23:59:59+08:00'], experiment_id=experiment['id'] if experiment else None)
    return envelope


def reseal(envelope):
    envelope['bundle_sha256'] = digest(envelope['bundle'])
    envelope['canonical_bundle_json'] = json.dumps(envelope['bundle'], ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


@pytest.mark.parametrize('correction', [False, True])
def test_complete_originals_pit_and_existing_rule_report_without_database(client, app, monkeypatch, correction):
    envelope = prepare(client, app, correction=correction, research=True)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3, 'connect', lambda *a, **kw: (_ for _ in ()).throw(AssertionError('offline verifier opened database')))
        outcome = replay.verify(envelope, envelope['bundle_sha256'])
    assert outcome['status'] == 'EXACT', outcome
    assert outcome['research']['status'] == 'EXACT'
    assert outcome['qualification'] == 'UNKNOWN' and outcome['live_authorized'] is False
    queries = envelope['bundle']['pit_queries']
    assert queries[1]['rows'] == [] and queries[3]['rows'] == []  # actual receipt is years later
    target = [row for row in queries[0]['rows'] if row['symbol'] == 'SH.600000' and row['date'] == '2025-01-02'][0]
    assert target['revision'] == 1
    later = [row for row in queries[2]['rows'] if row['symbol'] == 'SH.600000' and row['date'] == '2025-01-02'][0]
    assert later['revision'] == (2 if correction else 1)
    assert replay.verify(envelope, '0' * 64)['status'] == 'REJECTED'


def test_rehashed_missing_page_parent_source_and_publication_attacks(client, app):
    envelope = prepare(client, app, correction=True)
    for mutate in (
        lambda v: v['evidence']['receipts'].clear(),
        lambda v: v['evidence'].__setitem__('parent_evidence', None),
        lambda v: v['evidence']['source']['spec'].__setitem__('source', 'different-provider'),
        lambda v: v['evidence']['publication_receipt'].__setitem__('dataset_id', 'ds_fake'),
        lambda v: v['evidence']['run']['publication_intent'].__setitem__('dataset_id', 'ds_other'),
        lambda v: v['pit_queries'][0].__setitem__('rows', []),
        lambda v: v['evidence']['snapshot']['rows'][0].__setitem__('reference_ingested_at', '2000-01-01T00:00:00+00:00'),
        lambda v: v['evidence']['snapshot']['rows'][0].__setitem__('reference_available_at', '2000-01-01T00:00:00+00:00'),
        lambda v: v['evidence']['snapshot']['rows'][0].__setitem__('instrument_id', 'ins_FORGED'),
    ):
        changed = deepcopy(envelope)
        mutate(changed['bundle'])
        reseal(changed)
        assert replay.verify(changed, changed['bundle_sha256'])['status'] == 'REJECTED'
        assert replay.verify(changed, envelope['bundle_sha256'])['reason'] == 'EXTERNAL_ANCHOR_MISMATCH'


def test_bounded_package_and_environment_mismatch(client, app, monkeypatch):
    envelope = prepare(client, app)
    monkeypatch.setattr(replay, 'MAX_ROWS', 1)
    assert replay.verify(envelope, envelope['bundle_sha256'])['reason'] == 'TOTAL_ROW_LIMIT'
    changed = deepcopy(envelope)
    changed['bundle']['identity'] = {}
    reseal(changed)
    assert replay.verify(changed, changed['bundle_sha256'])['status'] == 'NOT_RUN'


def test_download_api_cli_and_no_overwrite(client, app, tmp_path):
    envelope = prepare(client, app)
    run_id = envelope['bundle']['evidence']['run']['id']
    response = client.get('/api/v1/data/paged-runs/' + run_id + '/bundle', params={'cutoff': '2025-01-06T23:59:59+08:00'})
    assert response.status_code == 200, response.text
    assert response.headers['content-disposition'].startswith('attachment;')
    downloaded = response.json()
    response = post(client, '/data/continuity-replay/verify', {'envelope': downloaded, 'expected_sha256': downloaded['bundle_sha256']})
    assert response.status_code == 200 and response.json()['status'] == 'EXACT', response.text
    path = tmp_path / 'bundle.json'
    output = tmp_path / 'verification.json'
    path.write_text(json.dumps(downloaded), encoding='utf-8')
    command = [sys.executable, str(Path(__file__).resolve().parents[1] / 'scripts/replay-data-continuity.py'), str(path), '--expected-sha256', downloaded['bundle_sha256'], '--output', str(output)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stdout + done.stderr
    original = output.read_bytes()
    again = subprocess.run(command, capture_output=True, text=True, timeout=60)
    assert again.returncode != 0 and output.read_bytes() == original


def test_rehashed_rule_subject_and_expected_results_rejected(client, app):
    envelope = prepare(client, app, correction=True, research=True)
    changed = deepcopy(envelope)
    changed['bundle']['research']['identifier'] = 'exp_forged'
    reseal(changed)
    assert replay.verify(changed, changed['bundle_sha256'])['reason'] == 'REPORT_SUBJECT'
    changed = deepcopy(envelope)
    changed['bundle']['research']['expected']['cash']['equity_curve'][0]['equity'] = '1.00'
    reseal(changed)
    assert replay.verify(changed, changed['bundle_sha256'])['reason'] == 'REPORT_NUMERICAL_DIFFERENCE'


def test_withdrawn_source_historical_audit_export_does_not_restore_execution(client, app):
    envelope = prepare(client, app)
    evidence = envelope['bundle']['evidence']
    ok(client, '/data/source-versions/' + evidence['source']['id'] + '/withdraw', {'reason': '停止后仅保留历史审计'})
    exported = replay.export_bundle(SimpleNamespace(app=app), evidence['run']['id'], cutoffs=['2025-01-06T23:59:59+08:00'])
    assert exported['bundle']['evidence']['source_events'][-1]['state'] == 'REVOKED'
    result = replay.verify(exported, exported['bundle_sha256'])
    assert result['status'] == 'EXACT', result
    assert result['qualification'] == 'UNKNOWN' and result['live_authorized'] is False
    assert 'AUDIT_EXPORT_DOES_NOT_GRANT_CURRENT_ELIGIBILITY' in result['limitations']
    response = post(client, '/experiments', {'name': '不允许恢复执行', 'dataset_id': evidence['snapshot']['metadata']['id']})
    assert response.status_code == 409, response.text
    assert response.json()['error']['code'] == 'SOURCE_UNAVAILABLE'


def test_offline_rule_manifest_identity_mismatch_even_after_rehash(client, app):
    envelope = prepare(client, app, research=True)
    changed = deepcopy(envelope)
    changed['bundle']['research']['manifest']['code_sha256'] = '0' * 64
    changed['bundle']['research']['manifest_sha256'] = digest(changed['bundle']['research']['manifest'])
    reseal(changed)
    assert replay.verify(changed, changed['bundle_sha256'])['reason'] == 'REPORT_ENVIRONMENT_CHANGED'
