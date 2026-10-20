"""P060 real source resolution, immutable history and bounded explicit revalidation."""
import copy
import uuid
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api import research_strategy_governance as governance
from apps.api import change_control as changes
from test_portfolio_research import ok, post


def register_source(app, family, identifier):
    body = governance.SourceInput(family=family, source_id=identifier)
    preview = governance.preview_value(app.state.var_dir, body)
    return governance.register_version(app.state.var_dir, governance.RegisterInput(**body.model_dump(), expected_source_sha256=preview['source_sha256']), str(uuid.uuid4()), 'owner')


def register_change(client, command):
    preview = ok(client, '/change-controls/preview', command)
    change = ok(client, '/change-controls', {**command, 'expected_preview_sha256': preview['preview_sha256']})
    return change


def revalidate_change(client, change):
    history = client.get('/api/v1/change-controls/' + change['id']).json()
    return ok(client, '/change-controls/' + change['id'] + '/revalidate',
              {'expected_head_sha256': history['head_sha256'], 'expected_plan_sha256': change['content']['preview']['plan']['sha256']})


def decision(client, identifier, action):
    history = client.get('/api/v1/change-controls/' + identifier).json()
    return ok(client, '/change-controls/' + identifier + '/decisions',
              {'expected_head_sha256': history['head_sha256'], 'action': action, 'reason': '明确限定研究范围，保留历史'})


def prepare_decision(client, app, *, revalidate=True):
    """Two actual MODEL worker publications; no stress matrix needed for MODEL."""
    from test_models import train_model
    dataset = ok(client, '/datasets/demo', {})
    before = train_model(client, app, {'dataset_id': dataset['id'], 'name': '变更前模型'}).json()
    after = train_model(client, app, {'dataset_id': dataset['id'], 'name': '变更后模型', 'horizon': 2}).json()
    assert before['status'] == after['status'] == 'COMPLETED'
    version = register_source(app, 'MODEL', before['id'])
    change = register_change(client, {'before_strategy_version_id': version['id'],
        'candidate': {'family': 'MODEL', 'source_id': after['id']}, 'reason': '标签跨度变化后重新研究核验'})
    evidence = revalidate_change(client, change) if revalidate else None
    return version, after, change, evidence


def prepare_report(client, app):
    from test_cont42_report_governance import prepared
    _, _, _, report_input = prepared(client, app)
    preview = ok(client, '/research-reports/preview', report_input)
    report = ok(client, '/research-reports', {**report_input, 'expected_preview_sha256': preview['preview_sha256']})
    return report, register_source(app, 'PERIOD_REPORT', report['id'])


def test_display_revision_preserves_economics_and_does_not_require_revalidation(client, app):
    from test_models import train_model
    dataset = ok(client, '/datasets/demo', {})
    model = train_model(client, app, {'dataset_id': dataset['id']}).json()
    version = register_source(app, 'MODEL', model['id'])
    original = copy.deepcopy(governance.history_value(app.state.var_dir, version['id']))
    change = register_change(client, {'before_strategy_version_id': version['id'], 'display_patch': {'title': '更准确的显示标题'}, 'reason': '仅更正展示文案'})
    assert change['content']['preview']['classification']['categories'] == ['COSMETIC']
    result = decision(client, change['id'], 'APPLY_DISPLAY')
    assert result['history']['status'] == 'DISPLAY_APPLIED'
    assert governance.history_value(app.state.var_dir, version['id']) == original
    assert client.get('/api/v1/model-experiments/' + model['id']).json() == model
    bundle = client.get('/api/v1/change-controls/' + change['id'] + '/bundle').json()
    checked = changes.verify_change_bundle(bundle['snapshot'], bundle['expected_sha256'], bundle['canonical_snapshot_json'])
    assert checked['status'] == 'VERIFIED'
    assert 'NO_NUMERICAL_EXECUTION_CLAIMED' in checked['checks']
    assert decision(client, change['id'], 'SUSPEND')['history']['status'] == 'SUSPENDED'


def test_report_fee_basis_recomputes_actual_fixed_ledger_and_retains_report(client, app):
    report, version = prepare_report(client, app)
    change = register_change(client, {'before_strategy_version_id': version['id'], 'report_fee_basis': 'BEFORE_FEES_DIAGNOSTIC', 'reason': '明确修正报告所选择的费用显示口径'})
    assert change['content']['preview']['classification']['categories'] == ['CALCULATION']
    result = revalidate_change(client, change)
    assert result['status'] == 'SUCCEEDED'
    evidence = result['evidence']['content']['result']
    assert evidence['before_report']['content'] == report['content']
    assert evidence['after_report']['content']['official_evaluation_fee_basis'] == 'AFTER_COST'
    assert evidence['before_report']['content']['selected_return_view'] != evidence['after_report']['content']['selected_return_view']
    assert client.get('/api/v1/research-reports/' + report['id']).json()['content'] == report['content']
    assert decision(client, change['id'], 'APPROVE_DEVELOPMENT')['history']['status'] == 'REPORT_CORRECTION_APPLIED'
    bundle = client.get('/api/v1/change-controls/' + change['id'] + '/bundle').json()
    assert changes.verify_change_bundle(bundle['snapshot'], bundle['expected_sha256'])['status'] == 'VERIFIED'
    forged = copy.deepcopy(bundle['snapshot']); forged['evidence'][0]['content']['result']['after_report']['content']['selected_return_view'] = {}
    assert changes.verify_change_bundle(forged, digest(forged))['status'] == 'REJECTED'


def test_model_decision_has_one_governance_authority_and_pause(client, app):
    version, after, change, result = prepare_decision(client, app)
    assert result['status'] == 'SUCCEEDED'
    applied = decision(client, change['id'], 'APPROVE_DEVELOPMENT')
    event = applied['event']['content']; child = event['data']['strategy_version_id']
    assert governance.history_value(app.state.var_dir, child)['historical_state'] == 'RESEARCH_USE_APPROVED'
    with pytest.raises(HTTPException): governance.require_usage_eligible(app.state.var_dir, child)
    scope = event['data']['scope']; target = scope['objects_actions'][0]
    assert governance.require_usage_eligible(app.state.var_dir, child, object_ref=target['object'], action=target['action'])['status'] == 'APPROVED_CURRENT'
    bundle = client.get('/api/v1/change-controls/' + change['id'] + '/bundle').json()
    assert changes.verify_change_bundle(bundle['snapshot'], bundle['expected_sha256'])['status'] == 'VERIFIED'
    # Only the catalog timestamp may differ; publication references remain bound.
    altered = copy.deepcopy(bundle['snapshot']); last = altered['events'][-1]
    last['content']['data']['governance_event']['publication_ref']['sha256'] = '0' * 64
    last['content_sha256'] = digest(last['content'])
    last['id'] = 'pf_change_event_' + last['content_sha256'][:24]
    altered['head_sha256'] = last['content_sha256']
    assert changes.verify_change_bundle(altered, digest(altered))['status'] == 'REJECTED'
    assert decision(client, change['id'], 'SUSPEND')['history']['status'] == 'SUSPENDED'
    assert governance.usage_eligibility(app.state.var_dir, child)['status'] == 'BLOCKED'
    with pytest.raises(HTTPException): changes.validate_governance_scope(app.state.var_dir, child, scope)


def test_failed_revalidation_is_durable_and_old_attempt_is_not_repeated(client, app, monkeypatch):
    from apps.api import replay_exports
    _, _, change, _ = prepare_decision(client, app, revalidate=False)
    current = client.get('/api/v1/change-controls/' + change['id']).json()
    body = {'expected_head_sha256': current['head_sha256'], 'expected_plan_sha256': change['content']['preview']['plan']['sha256']}
    def fail_export(*args, **kwargs): raise RuntimeError('bounded synthetic failure')
    monkeypatch.setattr(replay_exports, 'export', fail_export)
    key = str(uuid.uuid4())
    first = client.post('/api/v1/change-controls/' + change['id'] + '/revalidate', json=body, headers={'Idempotency-Key': key})
    assert first.status_code == 409
    history = client.get('/api/v1/change-controls/' + change['id']).json()
    assert [value['content']['action'] for value in history['events']] == ['REVALIDATION_STARTED', 'REVALIDATION_FAILED']
    second = client.post('/api/v1/change-controls/' + change['id'] + '/revalidate', json=body, headers={'Idempotency-Key': key})
    assert second.status_code == 409
    assert len(client.get('/api/v1/change-controls/' + change['id']).json()['events']) == 2
    denied = post(client, '/change-controls/' + change['id'] + '/decisions', {'expected_head_sha256': history['head_sha256'], 'action': 'APPROVE_DEVELOPMENT', 'reason': '失败不可假装通过'})
    assert denied.status_code == 409 and denied.json()['error']['code'] == 'CHANGE_EVIDENCE_REQUIRED'


def test_withdrawn_source_is_saved_but_cannot_apply_display(client, app):
    dataset = ok(client, '/datasets/demo', {})
    source = ok(client, '/experiments', {'name': '撤回后保持原经济定义的现金基线', 'dataset_id': dataset['id'], 'strategy': 'cash'})
    version = register_source(app, 'RULE_BASELINE', source['id'])
    ok(client, '/data/snapshots/' + dataset['id'] + '/withdraw', {'expected_sha256': dataset['sha256'], 'reason': '独立夹具撤回，验证当前资格阻断'})
    change = register_change(client, {'before_strategy_version_id': version['id'], 'display_patch': {'title': '展示不能洗白已撤回来源'}, 'reason': '来源已撤回必须阻断'})
    assert change['content']['preview']['classification']['categories'] == ['COSMETIC']
    assert 'INCOMPLETE_COVERAGE' in change['content']['preview']['impact']['blockers']
    assert change['content']['preview']['plan']['status'] == 'BLOCKED'
    history = client.get('/api/v1/change-controls/' + change['id']).json()
    response = post(client, '/change-controls/' + change['id'] + '/decisions', {'expected_head_sha256': history['head_sha256'], 'action': 'APPLY_DISPLAY', 'reason': '撤回不能豁免'})
    assert response.status_code == 409


def test_owner_required_and_client_classification_rejected(client, app):
    payload = {'before_strategy_version_id': 'does-not-exist', 'display_patch': {'title': '展示标题'}, 'reason': '权限测试'}
    response = post(client, '/change-controls/preview', {**payload, 'classification': 'COSMETIC'})
    assert response.status_code == 422
    response = post(client, '/change-controls', {**payload, 'expected_preview_sha256': 'a'*64}, app, 'researcher')
    assert response.status_code == 403


def test_event_semantics_rejects_unknown_actor_and_false_approval():
    preview = {'journey': 'DISPLAY_REVISION', 'classification': {'categories': ['COSMETIC']},
               'plan': {'status': 'READY', 'sha256': 'a' * 64}}
    event = {'content': {'action': 'DISPLAY_APPLIED', 'actor': 'owner', 'data': {},
                        'live_authorized': False, 'promotion_authorized': False}}
    assert changes._event_semantics([event], preview) == 'DISPLAY_APPLIED'
    for field, value in [('action', 'UNREGISTERED_AUTHORITY'), ('actor', 'researcher'), ('live_authorized', True)]:
        bad = copy.deepcopy(event); bad['content'][field] = value
        with pytest.raises(ValueError): changes._event_semantics([bad], preview)
    bad = copy.deepcopy(event); bad['content']['action'] = 'DEVELOPMENT_APPROVED'
    with pytest.raises(ValueError): changes._event_semantics([bad], preview)


def test_normalized_snapshot_uses_strict_core_digest():
    value = {'type': 'MODEL', 'id': 'model-snapshot', 'components': {'features': {'status': 'RESOLVED', 'value': [1.0, True, '价量']}}}
    sealed = changes._seal(value)
    assert sealed['sha256'] == changes.core.canonical_digest(value)
    assert sealed['sha256'] == digest(value)
    assert 'sha256' not in value
    assert changes._seal(sealed) == sealed
    with pytest.raises(changes.core.ImpactError):
        changes._seal({'non_json': object()})
