"""Independent arithmetic, temporal, immutable identity and authority contracts."""
import copy
import math
import uuid
from datetime import datetime
import pytest
from fastapi import HTTPException
from apps.api import feature_expressions as expr
from apps.api import feature_sets as sets


def rows():
    return [{'date': f'2024-01-0{i+1}', 'symbol': 'SYNTHETIC', 'open': str(p), 'high': str(p),
             'low': str(p), 'close': str(p), 'volume': v, 'available_at': f'2024-01-0{i+1}T16:00:00+08:00'}
            for i, (p, v) in enumerate(zip([10, 12, 9, 15, 18], [100, 200, 0, 300, 600]))]


def value(expression, data):
    return expr.evaluate_expression(expr.analyze_expression(expression), data, data[-1]['date'] + 'T23:59:59+08:00')


@pytest.mark.parametrize('index,expected', [(1, 1/5), (2, -1/4), (3, 2/3), (4, 1/5)])
def test_independent_price_returns(index, expected):
    assert value('close / lag(close, 1) - 1', rows()[:index+1])['value'] == pytest.approx(expected, abs=1e-12, rel=1e-12)


@pytest.mark.parametrize('index,expected', [(2, 31/3), (3, 12), (4, 14)])
def test_fixed_session_mean(index, expected):
    assert value('rolling_mean(close, 3)', rows()[:index+1])['value'] == pytest.approx(expected, abs=1e-12, rel=1e-12)


def test_population_std_and_volume_lag_and_zero_division():
    assert value('rolling_std(close, 3)', rows()[:4])['value'] == pytest.approx(math.sqrt(6), abs=1e-12, rel=1e-12)
    for index, expected in [(2, -1), (3, 2), (4, 3)]:
        assert value('volume / rolling_mean(lag(volume, 1), 2) - 1', rows()[:index+1])['value'] == expected
    result = value('volume / lag(volume, 1)', rows()[:4])
    assert result['value'] is None and result['missing_reason'] == 'division_by_zero'


@pytest.mark.parametrize('expression,code', [
    ('close + volume', 'FEATURE_UNIT_MISMATCH'), ('close + 1', 'FEATURE_UNIT_MISMATCH'),
    ('lag(close,-1)', 'FEATURE_WINDOW'), ('lag(close,0)', 'FEATURE_WINDOW'),
    ('lag(close,1.0)', 'FEATURE_WINDOW'), ('rolling_mean(close,61)', 'FEATURE_WINDOW'),
    ('lag(lag(lag(close,60),60),1)', 'FEATURE_LOOKBACK'),
    ('label_return', 'FEATURE_FIELD_FORBIDDEN'), ('price_safe', 'FEATURE_FIELD_FORBIDDEN'),
    ('__import__("os")', 'FEATURE_SYNTAX_FORBIDDEN'), ('close.real', 'FEATURE_SYNTAX_FORBIDDEN'),
    ('close ** 2', 'FEATURE_SYNTAX_FORBIDDEN'), ('close[0]', 'FEATURE_SYNTAX_FORBIDDEN'),
    ('rolling_mean(close,window=3)', 'FEATURE_OPERATOR_ARGUMENTS'),
    ('close / 1e309', 'FEATURE_CONSTANT'), ('close / 1000000000001', 'FEATURE_CONSTANT'),
    ('close / -0.0', 'FEATURE_NEGATIVE_ZERO'), ('close / True', 'FEATURE_SYNTAX_FORBIDDEN'),
    ('1+2', 'FEATURE_NO_SOURCE'),
])
def test_rejected_expression_is_located(expression, code):
    with pytest.raises(HTTPException) as caught: expr.analyze_expression(expression)
    assert caught.value.detail['code'] == code
    if code != 'FEATURE_NO_SOURCE': assert 'location' in caught.value.detail


def test_missing_sessions_are_not_compressed_and_pit_is_actual_dependency():
    data = rows()
    data[2] = None
    result = expr.evaluate_expression(expr.analyze_expression('rolling_mean(close,3)'), data, '2024-01-05T23:00:00+08:00')
    assert result['missing_reason'] == 'window_missing'
    data = rows()
    data[-1]['available_at'] = '2024-01-06T16:00:00+08:00'
    with pytest.raises(HTTPException, match='') as caught: value('close', data)
    assert caught.value.detail['code'] == 'FEATURE_FUTURE_INPUT'
    # A past-only lag does not consume the later current-row revision.
    assert value('lag(close,1)', data)['value'] == 15
    data[2]['available_at'] = '2024-01-06T16:00:00+08:00'
    with pytest.raises(HTTPException) as caught: value('rolling_mean(close,3)', data)
    assert caught.value.detail['code'] == 'FEATURE_FUTURE_INPUT'


def test_suspension_missing_and_deadline():
    data = rows()
    data[-2]['suspended'] = True
    assert value('rolling_mean(close,3)', data)['missing_reason'] == 'suspended_session'
    with pytest.raises(HTTPException) as caught:
        expr.evaluate_expression(expr.analyze_expression('close'), data, datetime.fromisoformat('2024-01-05T23:00:00+08:00'), deadline=0)
    assert caught.value.detail['code'] == 'FEATURE_DEADLINE'
    def cancelled(): raise RuntimeError('cancelled')
    with pytest.raises(RuntimeError, match='cancelled'):
        expr.evaluate_expression(expr.analyze_expression('close'), data, '2024-01-05T23:00:00+08:00', check=cancelled)


def post(client, path, body, app=None, role=None, key=None):
    headers = {'Idempotency-Key': key or str(uuid.uuid4())}
    if role: headers['Authorization'] = 'Bearer ' + app.state.tokens[role]
    return client.post('/api/v1' + path, json=body, headers=headers)


def publish(client, name='动量', expression='close / lag(close,1) - 1'):
    body = {'name': name, 'hypothesis': '仅为合成研究软件核验', 'expression': expression}
    preview = post(client, '/research/features/preview', body)
    assert preview.status_code == 200, preview.text
    result = post(client, '/research/features', {**body, 'preview_sha256': preview.json()['preview_sha256']})
    assert result.status_code == 201, result.text
    return result.json(), body, preview.json()


def publish_set(client, identifiers):
    body = {'feature_version_ids': identifiers}
    preview = post(client, '/research/feature-sets/preview', body)
    assert preview.status_code == 200, preview.text
    result = post(client, '/research/feature-sets', {**body, 'preview_sha256': preview.json()['preview_sha256']})
    assert result.status_code == 201, result.text
    return result.json()


def test_publication_order_cas_withdrawal_and_historical_snapshot(client, app):
    first, body, preview = publish(client)
    second, _, _ = publish(client, '均价', 'rolling_mean(close,3)')
    configured = publish_set(client, [first['id'], second['id']])
    snapshot = sets.load_snapshot(app.state.var_dir, configured['id'])
    assert snapshot['columns'] == ['动量', '均价']
    assert sets.validate_snapshot(snapshot) == snapshot
    changed = copy.deepcopy(snapshot)
    changed['columns'].reverse()
    with pytest.raises(HTTPException) as caught: sets.validate_snapshot(changed)
    assert caught.value.detail['code'] == 'FEATURE_SCHEMA_CHANGED'
    swapped = publish_set(client, [second['id'], first['id']])
    assert swapped['content']['schema_hash'] != configured['content']['schema_hash']
    bad = post(client, '/research/features', {**body, 'expression': 'close', 'preview_sha256': preview['preview_sha256']})
    assert bad.status_code == 409 and bad.json()['error']['code'] == 'FEATURE_PREVIEW_CHANGED'
    withdrawn = post(client, '/research/features/' + first['id'] + '/withdraw', {})
    assert withdrawn.status_code == 200, withdrawn.text
    with pytest.raises(HTTPException) as caught: sets.load_snapshot(app.state.var_dir, configured['id'])
    assert caught.value.detail['code'] == 'FEATURE_WITHDRAWN'
    assert sets.load_snapshot(app.state.var_dir, configured['id'], allow_withdrawn=True) == snapshot
    overlay = client.get('/api/v1/research/feature-sets/' + configured['id']).json()
    assert overlay['status'] == 'ACTIVE' and overlay['eligible'] is False
    assert overlay['eligibility_reason'] == 'DEFINITION_WITHDRAWN'
    assert client.get('/api/v1/research/features/' + first['id']).json()['content'] == first['content']
    assert post(client, '/research/features', {**body, 'preview_sha256': preview['preview_sha256']}).status_code == 409


def test_canonical_identity_and_limits(client, app):
    a, _, _ = publish(client, expression=' close/lag(close, 1)-1 ')
    b, _, _ = publish(client, expression='close / lag(close,1) - 1.0')
    assert a['id'] == b['id']
    configured = publish_set(client, [a['id']])
    snapshot = sets.load_snapshot(app.state.var_dir, configured['id'])
    sets.check_budget(snapshot, 20_000)
    with pytest.raises(HTTPException): sets.check_budget(snapshot, 20_001)
    result = sets.evaluate_feature_set(snapshot, rows()[-2:], '2024-01-05T23:00:00+08:00')
    assert result['x'] == pytest.approx([.2], abs=1e-12, rel=1e-12)
    assert result['dependencies'][0]['indices'] == [0, 1]
    assert post(client, '/research/feature-sets/preview', {'feature_version_ids': [a['id'], a['id']]}).status_code == 422


@pytest.mark.parametrize('role', ['viewer', 'research_worker', 'evaluator'])
def test_read_roles_cannot_publish(client, app, role):
    response = post(client, '/research/features/preview', {'name': '测试', 'hypothesis': '假设', 'expression': 'close'}, app, role)
    assert response.status_code == 403
    assert client.get('/api/v1/research/features/operators', headers={'Authorization': 'Bearer ' + app.state.tokens[role]}).status_code == 200


def test_researcher_publication_and_request_idempotency(client, app):
    body = {'name': '测试', 'hypothesis': '假设', 'expression': 'close'}
    preview = post(client, '/research/features/preview', body, app, 'researcher')
    assert preview.status_code == 200, preview.text
    request = {**body, 'preview_sha256': preview.json()['preview_sha256']}
    key = str(uuid.uuid4())
    first = post(client, '/research/features', request, app, 'researcher', key)
    second = post(client, '/research/features', request, app, 'researcher', key)
    assert first.status_code == second.status_code == 201
    assert first.json() == second.json()
    assert post(client, '/research/features', {**request, 'name': '冲突'}, app, 'researcher', key).status_code == 409



def _withdraw_feature_in_process(var, identifier, output):
    from functools import partial
    from types import SimpleNamespace
    from apps.api import admission
    from apps.api.core import account_coordinator
    # Shorten only lock acquisition wait, preserving the actual process lock.
    admission.account_coordinator = partial(account_coordinator, timeout=.15)
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(var_dir=var)))
    try:
        result = sets.withdraw_feature(identifier, sets.WithdrawInput(), request)
        output.put(result['status'])
    except HTTPException as error:
        output.put(error.detail['code'])


def test_publication_check_to_commit_excludes_other_process_withdrawal(client, app):
    import multiprocessing
    from types import SimpleNamespace
    from apps.api.core import account_coordinator
    definition, _, _ = publish(client)
    body = {'feature_version_ids': [definition['id']]}
    preview = post(client, '/research/feature-sets/preview', body).json()
    context = multiprocessing.get_context('spawn')
    output = context.Queue()
    request = SimpleNamespace(app=app)
    def attempt(expected):
        child = context.Process(target=_withdraw_feature_in_process, args=(str(app.state.var_dir), definition['id'], output))
        child.start()
        try:
            assert output.get(timeout=15) == expected
            child.join(timeout=10)
            assert child.exitcode == 0
        finally:
            if child.is_alive():
                child.terminate()
                child.join(timeout=5)
    try:
        with account_coordinator(app.state.var_dir):
            # Eligibility has passed, but the immutable set has not yet committed.
            content = sets._set_content(app.state.var_dir, sets.SetInput(**body))
            attempt('ACCOUNT_COORDINATOR_BUSY')
            result = sets.publish_set(sets.SetPublish(**body, preview_sha256=preview['preview_sha256']), request)
            assert result['content'] == content
        attempt('WITHDRAWN')
        # Historical set content survives; every new use is now rejected.
        assert client.get('/api/v1/research/feature-sets/' + result['id']).json()['content'] == content
        denied = post(client, '/research/feature-sets', {**body, 'preview_sha256': preview['preview_sha256']})
        assert denied.status_code == 409 and denied.json()['error']['code'] == 'FEATURE_WITHDRAWN'
        with pytest.raises(HTTPException) as caught:
            sets.load_snapshot(app.state.var_dir, result['id'])
        assert caught.value.detail['code'] == 'FEATURE_WITHDRAWN'
    finally:
        output.close()
