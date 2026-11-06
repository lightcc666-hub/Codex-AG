"""Hand-authored fixtures through actual ingestion API, never vendor data."""
import json
import subprocess
import sys
from datetime import timedelta
from pathlib import Path
import pytest
from apps.api.core import digest
from apps.api.data import aware, demo_payload
from apps.api.shadow_receipt_readiness import inspect_manual_receipts, inspect_synthetic_receipts
from test_cont50_data_continuity import setup_source, plan_run, accept_all, post, ok, page_body
from test_reference_data import reference_payload, send
from test_shadow_receipt_readiness import store_hashes


def prepared(client, synthetic=True):
    original, rows = setup_source(client)
    body = {k:v for k,v in original['spec'].items()
            if k not in ('reference_sha256','converter_version')}
    body.update(source_id='artificial-manual-fixture', mode='MANUAL_FILE', synthetic=synthetic,
                source='Hand-authored test bytes, not vendor data', license='Artificial declaration only')
    if not synthetic:
        reference = reference_payload(demo_payload().model_dump(mode='json'))
        reference.update(synthetic=False, provenance='manual_declaration', license='Artificial declaration only')
        body['reference_version_id'] = send(client, '/api/v1/data/reference-versions', reference)['id']
    source = ok(post(client, '/data/source-versions', body))
    for row in rows: row['ingested_at'] = row['available_at']
    run, contents, _ = plan_run(client, source, [rows])
    receipt = accept_all(client, run, contents)[0]
    return source, run, receipt, contents


def inspect(app, run, cutoff):
    result = inspect_manual_receipts(app.state.var_dir, run['id'], decision_at=cutoff)
    assert result['real_shadow_start'] == 'BLOCKED'
    assert result['effective_day_increment'] == 0 and result['live_permission'] is False
    assert result['real_data_authorization'] == 'UNVERIFIED'
    return result


@pytest.mark.parametrize('synthetic', [True, False])
def test_actual_manual_api_receipts_and_cli_remain_unverified(client, app, synthetic):
    source, run, receipt, contents = prepared(client, synthetic)
    before = store_hashes(app.state.var_dir)
    result = inspect(app, run, receipt['received_at'])
    assert result['binding_checks_passed'], result
    assert len(result['row_bindings']) == 3
    assert all(aware(r['effective_available_at']) == aware(receipt['received_at']) for r in result['row_bindings'])
    assert before == store_hashes(app.state.var_dir)
    assert not inspect_synthetic_receipts(app.state.var_dir, run['id'], decision_at=receipt['received_at'])['binding_checks_passed']
    script = Path(__file__).resolve().parents[1]/'scripts/audit-manual-receipts.py'
    p = subprocess.run([sys.executable,str(script),'--var-dir',str(app.state.var_dir),'--run-id',run['id'],
                        '--decision-at',receipt['received_at']], capture_output=True,text=True,timeout=30)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout) == result
    assert before == store_hashes(app.state.var_dir)
    replay = ok(post(client, f'/data/paged-runs/{run["id"]}/pages/0',page_body(contents[0],0)))
    assert replay['received_at'] == receipt['received_at'] and replay['duplicate']
    assert inspect(app, run, receipt['received_at']) == result


@pytest.mark.parametrize('fault', ['early','revoke','restore','raw','published','request'])
def test_manual_negative_evidence_never_returns_rows(client, app, monkeypatch, fault):
    source, run, receipt, _ = prepared(client)
    cutoff = receipt['received_at']
    if fault == 'early': cutoff = (aware(cutoff)-timedelta(microseconds=1)).isoformat()
    if fault in ('revoke','restore'):
        revoked = ok(post(client,f'/data/source-versions/{source["id"]}/withdraw',{'reason':'artificial revoke'}))
        if fault == 'restore': ok(post(client,f'/data/source-versions/{source["id"]}/restore',{'reason':'artificial restore','expected_event_id':revoked['id']}))
    if fault == 'raw': (app.state.var_dir/'raw_inputs'/(receipt['raw_sha256']+'.bin')).write_bytes(b'corrupt artificial bytes')
    if fault == 'published': ok(post(client,f'/data/paged-runs/{run["id"]}/publish'))
    if fault == 'request':
        from apps.api import data_continuity as paging
        original = paging.collect_receipts
        def altered(*args):
            records = original(*args); records[0]['request_hash'] = digest('forged'); return records
        monkeypatch.setattr(paging,'collect_receipts',altered)
    result = inspect(app, run, cutoff)
    assert not result['binding_checks_passed']
    assert result['row_bindings'] == [] and result['bindings_sha256'] is None


def test_missing_store_is_not_initialized(tmp_path):
    missing = tmp_path/'never-created'
    result = inspect_manual_receipts(missing,'unknown',decision_at='2026-11-06T18:00:00+08:00')
    assert result['binding_errors'] == ['EXISTING_INGESTION_STORE_REQUIRED']
    assert not missing.exists()


def test_managed_store_cli_cannot_bypass_owner(tmp_path):
    from apps.api.workbench_writer import RuntimeWriter
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    var = tmp_path/'fresh-managed'
    script = Path(__file__).resolve().parents[1]/'scripts/audit-manual-receipts.py'
    with RuntimeWriter(var):
        app = create_app(var)
        with TestClient(app) as client:
            client.headers['Authorization'] = 'Bearer '+app.state.tokens['owner']
            _, run, receipt, _ = prepared(client)
            p = subprocess.run([sys.executable,str(script),'--var-dir',str(var),'--run-id',run['id'],
                                '--decision-at',receipt['received_at']],capture_output=True,text=True,timeout=30)
            assert p.returncode == 2 and 'Traceback' not in p.stderr
            result = json.loads(p.stdout)
            assert result['binding_errors'] == ['INGESTION_OWNER_UNAVAILABLE']
            assert result['row_bindings'] == [] and result['effective_day_increment'] == 0
