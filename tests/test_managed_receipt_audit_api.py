"""Managed owner + actual HTTP routes, exclusively hand-authored synthetic data."""
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from apps.api import raw_inputs
from test_manual_receipt_audit import prepared
from test_shadow_receipt_readiness import store_hashes


@pytest.fixture
def managed(tmp_path):
    var = tmp_path/'managed'
    with RuntimeWriter(var) as owner:
        app = create_app(var)
        with TestClient(app) as client:
            client.headers['Authorization'] = 'Bearer '+app.state.tokens['owner']
            _, run, receipt, _ = prepared(client)
            yield app, client, owner, f'/api/v1/data/paged-runs/{run["id"]}/receipt-audit', receipt


def assert_closed(value):
    assert value['real_shadow_start'] == 'BLOCKED'
    assert value['effective_day_increment'] == 0
    assert value['live_permission'] is False and value['real_data_authorization'] == 'UNVERIFIED'


@pytest.mark.parametrize('role', ['owner','researcher','viewer'])
def test_authorized_read_is_immutable_and_never_permission(managed, role):
    app, client, _, url, receipt = managed
    before = store_hashes(app.state.var_dir)
    response = client.get(url, headers={'Authorization':'Bearer '+app.state.tokens[role]})
    assert response.status_code == 200, response.text
    result = response.json(); assert_closed(result)
    assert result['binding_checks_passed'] and len(result['row_bindings']) == 3
    assert all(r['server_received_at'] == receipt['received_at'] for r in result['row_bindings'])
    assert store_hashes(app.state.var_dir) == before


@pytest.mark.parametrize('role,status', [('forged',401),('research_worker',403),('library_worker',403),('evaluator',403)])
def test_denied_identity_never_reads_bytes(managed, monkeypatch, role, status):
    app, client, _, url, _ = managed
    monkeypatch.setattr(raw_inputs,'raw_content',lambda *a:pytest.fail('denied request read evidence'))
    response = client.get(url,headers={'Authorization':'Bearer '+app.state.tokens.get(role,'forged')})
    assert response.status_code == status


@pytest.mark.parametrize('query', ['?decision_at=2099-01-01T00:00:00Z','?verified=true','?var_dir=/tmp/other','?effective_day_increment=60'])
def test_caller_cannot_forge_context(managed, query):
    _, client, _, url, _ = managed
    response = client.get(url+query)
    assert response.status_code == 422
    assert response.json()['error']['code'] == 'RECEIPT_AUDIT_REQUEST_INVALID'


@pytest.mark.parametrize('fault', ['raw','owner','mid_read_owner','missing'])
def test_faults_fail_closed(managed, monkeypatch, fault):
    app, client, owner, url, receipt = managed
    if fault == 'raw': (app.state.var_dir/'raw_inputs'/(receipt['raw_sha256']+'.bin')).write_bytes(b'corrupt artificial bytes')
    if fault == 'owner': owner.close()
    if fault == 'mid_read_owner':
        from apps.api import shadow_receipt_readiness as bridge
        original = bridge.raw_normalization.normalize_bytes
        def lose(*args):
            result = original(*args); owner.close(); return result
        monkeypatch.setattr(bridge.raw_normalization,'normalize_bytes',lose)
    if fault == 'missing': url = '/api/v1/data/paged-runs/pagerun_'+'0'*32+'/receipt-audit'
    response = client.get(url)
    assert response.status_code == 200, response.text
    result = response.json(); assert_closed(result)
    assert not result['binding_checks_passed'] and result['row_bindings'] == []
    if 'owner' in fault: assert 'INGESTION_OWNER_UNAVAILABLE' in result['binding_errors']


@pytest.mark.parametrize('parent_linked', [False, True])
def test_api_rejects_published_or_parent_linked_before_decode(managed, monkeypatch, parent_linked):
    import json
    from apps.api import data_continuity as paging
    from test_cont50_data_continuity import post, ok, plan_run, accept_all
    app, client, _, url, receipt = managed
    run_id = url.split('/')[-2]
    run = paging.get_run(app.state.var_dir, run_id)
    source = paging.eligible(app.state.var_dir, run)
    _, raw = raw_inputs.raw_content(app.state.var_dir, receipt['raw_file_id'])
    rows = json.loads(raw)
    published = ok(post(client, f'/data/paged-runs/{run_id}/publish'))
    if parent_linked:
        change = {**rows[0], 'revision': 2, 'available_at': rows[1]['available_at']}
        child, contents, _ = plan_run(client, source, [[change]], run_kind='CORRECTION',
                                     parent_dataset_id=published['dataset_id'])
        accept_all(client, child, contents)
        url = f'/api/v1/data/paged-runs/{child["id"]}/receipt-audit'
    monkeypatch.setattr(raw_inputs, 'raw_content', lambda *a:pytest.fail('protected scope read raw bytes'))
    response = client.get(url)
    assert response.status_code == 200
    result = response.json(); assert_closed(result)
    assert result['binding_errors'] == ['UNPUBLISHED_INITIAL_RUN_REQUIRED']
    assert result['row_bindings'] == []
