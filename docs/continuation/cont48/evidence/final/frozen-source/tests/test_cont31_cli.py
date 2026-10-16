"""Cost CLI input and disclosure boundary; stubbed controller, no process claims."""
import importlib.util
import json
from pathlib import Path
import sys
import types

import pytest


@pytest.fixture
def cli(monkeypatch):
    spec = importlib.util.spec_from_file_location('cont31_cli', Path(__file__).resolve().parents[1] / 'scripts/release-manager.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    import scripts
    backend = types.ModuleType('scripts.release_training_cost')
    monkeypatch.setitem(sys.modules, 'scripts.release_training_cost', backend)
    monkeypatch.setattr(scripts, 'release_training_cost', backend, raising=False)
    return module, backend


def invoke(cli, monkeypatch, capsys, *args):
    monkeypatch.setattr(sys, 'argv', ['release-manager.py', '--installation', '/tmp/isolated-cli-stub', *args])
    code = cli[0].main()
    return code, json.loads(capsys.readouterr().out)


def payload():
    return {'context': {'job_id': 'job-one', 'attempt': 2, 'fence': 3, 'snapshot_sha256': 'a' * 64,
                        'cost_scope': 'ALL_HISTORICAL_ATTEMPTS'},
            'source_binding': {'source_facts_sha256': 'b' * 64, 'runtime_generation': 'old-generation',
                               'credential_binding': 'PRIVATE-CREDENTIAL', 'build_approval_binding': 'PRIVATE-APPROVAL'},
            'declaration': {'total_cost_cny': '0.30', 'components_cny': {'local_compute': '0.10', 'energy': '0.20', 'other': '0.00'},
                            'evidence_sha256': 'c' * 64, 'evidence': 'PRIVATE-ACCOUNTING'},
            'total_cost_status': 'KNOWN_DECLARED'}


def test_cost_preview_filters_private_bindings(cli, monkeypatch, capsys):
    calls = []
    cli[1].preview_training_cost = lambda root, **kw: (calls.append(kw) or {
        'context': payload()['context'], 'private': payload()['source_binding'], 'preview_id': 'cost-preview', 'preview_sha256': 'd' * 64,
        'created_at': 'fixture-time', 'required_components': ['local_compute', 'energy', 'other'],
        'confirmation': 'DECLARE_ALL_HISTORICAL_TRAINING_COSTS', 'cost_status': 'UNKNOWN_UNTIL_EXPLICIT_DECLARATION'})
    code, result = invoke(cli, monkeypatch, capsys, 'training-cost-preview', '--release-id', 'v31', '--job-id', 'job-one')
    assert code == 0 and calls == [{'release_id': 'v31', 'job_id': 'job-one'}]
    assert result['attempt'] == 2 and result['provider_invoice_verified'] is False
    assert 'PRIVATE' not in json.dumps(result) and result['cost_status'].startswith('UNKNOWN')


def settle_args(path):
    return ['settle-training-cost', '--preview-id', 'cost-preview', '--preview-sha256', 'd' * 64,
            '--request-json', str(path), '--actor', 'local-owner', '--reason', 'Reviewed all historical costs',
            '--confirmation', 'DECLARE_ALL_HISTORICAL_TRAINING_COSTS']


def test_settlement_forwards_document_and_returns_only_safe_totals(cli, monkeypatch, capsys, tmp_path):
    request = {'components': {'local_compute': '0.10', 'energy': '0.20', 'other': '0.00'},
               'evidence': {key: 'private local accounting evidence' for key in ('local_compute', 'energy', 'other')}}
    path = tmp_path / 'cost.json'; path.write_text(json.dumps(request))
    calls = []
    cli[1].settle_training_cost = lambda root, **kw: (calls.append(kw) or {**payload(), 'receipt_sha256': 'e' * 64})
    code, result = invoke(cli, monkeypatch, capsys, *settle_args(path))
    assert code == 0 and calls[0]['components'] == request['components'] and calls[0]['evidence'] == request['evidence']
    assert result['total_cost_cny'] == '0.30' and result['historical_snapshots_modified'] is False
    assert result['automatic_business_resume'] is False and 'PRIVATE' not in json.dumps(result)
    assert 'evidence' not in result and '重新运行 recovery-preview' in result['next_action']


@pytest.mark.parametrize('raw', ['{"components":{},"components":{},"evidence":{}}', '{"components":{},"evidence":{},"extra":true}', '[]', 'x' * 65537])
def test_invalid_document_never_calls_settlement(cli, monkeypatch, capsys, tmp_path, raw):
    path = tmp_path / 'invalid.json'; path.write_text(raw)
    cli[1].settle_training_cost = lambda *a, **kw: pytest.fail('Invalid request reached mutation')
    code, result = invoke(cli, monkeypatch, capsys, *settle_args(path))
    assert code == 1 and result['status'] == 'BLOCKED'


def test_settlement_errors_do_not_disclose_evidence(cli, monkeypatch, capsys, tmp_path):
    path = tmp_path / 'cost.json'; path.write_text('{"components":{},"evidence":{}}')
    def fail(*a, **kw):
        exc = ValueError('PRIVATE accounting and credentials'); exc.code = 'TRAINING_COST_STALE_PREVIEW'; raise exc
    cli[1].settle_training_cost = fail
    code, result = invoke(cli, monkeypatch, capsys, *settle_args(path))
    assert code == 1 and '不能覆盖' in result['message'] and 'PRIVATE' not in json.dumps(result)
