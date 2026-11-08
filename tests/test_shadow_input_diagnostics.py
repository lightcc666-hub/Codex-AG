"""Fixed numeric diagnostics without weakening frozen input or public boundaries."""
import importlib.util
import json
from pathlib import Path
import uuid

import pytest
from fastapi import HTTPException

from apps.api import shadow_inputs as inputs, shadow_compute, shadow_packed_inputs as packed
from apps.api.core import database
from tests.test_portfolio_research import ok


def detail(exc, kind):
    assert exc.status_code == 409 and exc.detail['code'] == 'SHADOW_INPUT_BUDGET'
    assert exc.detail['message'] == ('合成冻结输入证据缺失、冲突或超过限额；保持阻断。仅合成输入；'
                                     '冻结记录本身不授权接管未决任务或真实交易')
    assert len(exc.detail['details']) == 1
    item = exc.detail['details'][0]
    assert item['code'] == 'FROZEN_INPUT_' + kind + '_LIMIT'
    return item


def test_exact_byte_boundary_and_no_private_values():
    exact = 'x' * (inputs.MAX_BYTES - 2)
    assert len(inputs.encode(exact)) == inputs.MAX_BYTES
    with pytest.raises(HTTPException) as caught:
        inputs.encode(exact + 'x')
    item = detail(caught.value, 'BYTES')
    assert item['field'] == 'frozen_input.canonical_bytes'
    assert str(inputs.MAX_BYTES + 1) in item['message'] and str(inputs.MAX_BYTES) in item['message']
    private_key = 'Authorization Bearer PRIVATE_FIXTURE_CREDENTIAL /private/source.csv'
    with pytest.raises(HTTPException) as caught:
        inputs.encode({private_key: 'PRIVATE_PAYLOAD' + 'x' * inputs.MAX_BYTES})
    public = json.dumps(caught.value.detail, ensure_ascii=False)
    assert all(x not in public for x in ('PRIVATE_FIXTURE', 'PRIVATE_PAYLOAD', 'source.csv', 'Authorization'))


@pytest.mark.parametrize('kind', ['nodes', 'depth'])
def test_structural_limit_stops_before_json_serialization(monkeypatch, kind):
    if kind == 'nodes':
        value = [None] * inputs.MAX_NODES
    else:
        value = {}; cursor = value
        for _ in range(inputs.MAX_DEPTH + 1):
            cursor['private-name'] = {}; cursor = cursor['private-name']
    with monkeypatch.context() as patch:
        patch.setattr(inputs.json, 'dumps', lambda *a, **k: pytest.fail('must stop before serialization'))
        with pytest.raises(HTTPException) as caught:
            inputs.encode(value)
    item = detail(caught.value, kind.upper())
    assert '提前停止' in item['message'] and 'private-name' not in item['message']
    assert str((inputs.MAX_NODES if kind == 'nodes' else inputs.MAX_DEPTH) + 1) in item['message']


def test_valid_bytes_and_other_budget_errors_keep_original_contract():
    value = {'中文': '合成', 'values': [1, 1.25, False, None, {'a': '\n'}]}
    expected = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()
    assert inputs.encode(value) == expected and inputs.decode(expected) == value
    with pytest.raises(HTTPException) as caught:
        inputs.reject('BUDGET')  # aggregate storage limits must not become input-size errors
    assert 'details' not in caught.value.detail
    with pytest.raises(HTTPException) as caught:
        inputs.encode({'value': float('nan')})
    assert caught.value.detail['code'] == 'SHADOW_INPUT_JSON_TYPE' and 'details' not in caught.value.detail


def test_real_api_large_synthetic_first_day_blocks_before_compute_and_storage(tmp_path, monkeypatch):
    path = Path(__file__).resolve().parents[1] / 'docs/continuation/packed-input-scale-20261108/measure_scale.py'
    spec = importlib.util.spec_from_file_location('input_scale_measurement', path)
    module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)
    out = tmp_path / 'actual-api'; out.mkdir(mode=0o700)
    captured = []
    original = inputs.freeze
    def inspect(*args, **kwargs):
        captured.append(len(module.canonical(args[-1])))
        return original(*args, **kwargs)
    monkeypatch.setattr(inputs, 'freeze', inspect)
    monkeypatch.setattr(shadow_compute, 'execute', lambda *a, **k: pytest.fail('oversize input must not reach worker'))
    def probe(client, app, fixture, config, strategy, frozen, rows):
        ok(client, '/shadow-observations', {'strategy_version': strategy['id'], 'snapshot_id': fixture['data']['id']})
        body = {'strategy_version': strategy['id'], 'trade_date': config['daily_schedule']['start_date']}
        headers = {'Idempotency-Key': str(uuid.uuid4())}
        response = client.post('/api/v1/shadow-runs', json=body, headers=headers)
        assert response.status_code == 409, response.text
        error = response.json()['error']
        assert error['code'] == 'SHADOW_INPUT_BUDGET'
        item = error['details'][0]
        assert item['field'] == 'frozen_input.canonical_bytes' and item['code'] == 'FROZEN_INPUT_BYTES_LIMIT'
        assert str(captured[-1]) in item['message'] and captured[-1] > inputs.MAX_BYTES
        assert set(item) == {'field', 'code', 'message'}
        again = client.post('/api/v1/shadow-runs', json=body, headers=headers)
        assert again.status_code == 409 and again.json()['error']['details'] == error['details']
        before = len(captured)
        denied = client.post('/api/v1/shadow-runs', json=body,
                             headers={'Authorization': 'Bearer invalid-synthetic-test-token', 'Idempotency-Key': str(uuid.uuid4())})
        assert denied.status_code == 401 and len(captured) == before
        with database(app.state.var_dir) as c:
            cap = packed.shared_capacity(c)
            assert cap['used_bindings'] == 0 and cap['packed_v2']['committed_runs'] == 0
            assert cap['real_forward_days'] == 0 and cap['live_enabled'] is False
            assert c.execute("SELECT count(*) FROM shadow_daily_runs WHERE status IN ('RUNNING','COMPLETED','RECONCILED_MISSING')").fetchone()[0] == 0
        (out / 'api-diagnostic.json').write_text(json.dumps({'http': response.status_code, 'error': error,
            'observed_bytes': captured, 'used_bindings': 0, 'committed_runs': 0, 'real_forward_days': 0,
            'duplicate_http': again.status_code, 'unauthorized_http': denied.status_code}, ensure_ascii=False, indent=2) + '\n')
    module.prepare(out, (12, 252, True), probe=probe)
