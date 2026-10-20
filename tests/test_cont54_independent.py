"""Independent CONT54 regression contracts; root runs under the approved budget.

No backup, restore or network provider is invoked; lifecycle uses synthetic MODEL jobs.
"""
import copy
import uuid

import pytest
from fastapi import HTTPException
from apps.api import research_strategy_governance as governance
from apps.api.core import digest


def post(client, path, body):
    response = client.post('/api/v1' + path, json=body,
                          headers={'Idempotency-Key': str(uuid.uuid4())})
    assert response.status_code < 300, response.text
    return response.json()


def register(var, family, identifier, resolution=2):
    source = governance.SourceInput(family=family, source_id=identifier)
    preview = governance.preview_value(var, source, resolution_version=resolution)
    request = governance.RegisterInput(**source.model_dump(), expected_source_sha256=preview['source_sha256'])
    return governance.register_version(var, request, str(uuid.uuid4()), 'owner', resolution_version=resolution)


def test_old_event_request_null_and_omission_preserve_identity(client, app):
    dataset = post(client, '/datasets/demo', {})
    experiment = post(client, '/experiments', {'name': 'Independent legacy shape', 'dataset_id': dataset['id'], 'strategy': 'cash'})
    version = register(app.state.var_dir, 'RULE_BASELINE', experiment['id'])
    reason = 'Independent old request shape regression'
    omitted = governance.EventInput(action='REQUESTED', reason=reason)
    explicit = governance.EventInput(action='REQUESTED', reason=reason, change_control_scope=None)
    key = str(uuid.uuid4())
    first = governance.append_event(app.state.var_dir, version['id'], omitted, key, 'owner')
    repeated = governance.append_event(app.state.var_dir, version['id'], explicit, key, 'owner')
    request = first['event']['content']['request']
    assert request == {'action': 'REQUESTED', 'expected_head_sha256': None, 'reason': reason}
    # store_object returns publication identity; read_object additionally exposes
    # the catalog row timestamp. Preserve every immutable field, including the
    # event's own content.created_at and publication_ref.
    assert {k: v for k, v in repeated['event'].items() if k != 'created_at'} == first['event']
    assert repeated['idempotent_replay'] is True
    exported = governance.export_strategy_history(app.state.var_dir, version['id'])
    assert governance.verify_strategy_history(exported['snapshot'], exported['sha256'])['status'] == 'VERIFIED'


@pytest.mark.parametrize('withdraw_definition', [False, True])
def test_feature_set_v3_active_then_withdrawn_without_rewriting_v2(client, app, withdraw_definition):
    dataset = post(client, '/datasets/demo', {})
    definition = {'name': 'independent price ratio', 'hypothesis': 'Synthetic identity and withdrawal only',
                  'expression': 'close / lag(close, 1) - 1'}
    preview = post(client, '/research/features/preview', definition)
    feature = post(client, '/research/features', {**definition, 'preview_sha256': preview['preview_sha256']})
    body = {'feature_version_ids': [feature['id']]}
    preview = post(client, '/research/feature-sets/preview', body)
    features = post(client, '/research/feature-sets', {**body, 'preview_sha256': preview['preview_sha256']})
    model = post(client, '/model-experiments', {'dataset_id': dataset['id'], 'feature_set_version_id': features['id']})
    var = app.state.var_dir
    old = register(var, 'MODEL', model['id'], 2)
    original = copy.deepcopy(governance.export_strategy_history(var, old['id']))
    current = register(var, 'MODEL', model['id'], 3)
    manifest = current['content']['manifest']
    assert manifest['source']['content']['feature_set_snapshot']['version_id'] == features['id']
    assert governance.source_eligibility(var, manifest)['status'] == 'RESOLVED_LOCAL_INPUTS'
    path = '/research/features/' + feature['id'] if withdraw_definition else '/research/feature-sets/' + features['id']
    post(client, path + '/withdraw', {})
    assert governance.source_eligibility(var, manifest)['status'] != 'RESOLVED_LOCAL_INPUTS'
    assert governance.export_strategy_history(var, old['id']) == original
    assert governance.verify_strategy_history(original['snapshot'], original['sha256'])['status'] == 'VERIFIED'


def test_scoped_consumer_requires_exact_object_and_action(monkeypatch):
    """Exercise the consumer guard, independent of a future API's approval UI."""
    target = {'type': 'MODEL', 'id': 'model-scoped', 'sha256': 'a' * 64}
    scope = {'change_id': 'change-scoped', 'plan_sha256': 'b' * 64,
             'objects_actions': [{'object': target, 'action': 'DEVELOPMENT_RESEARCH_USE'}]}
    monkeypatch.setattr(governance, 'usage_eligibility', lambda *args: {
        'status': 'APPROVED_CURRENT', 'change_control_scope': copy.deepcopy(scope)})
    for ref, action in [(None, None), (target, None), (target, 'LOCAL_SIM'),
                        ({**target, 'sha256': 'c' * 64}, 'DEVELOPMENT_RESEARCH_USE'),
                        ({**target, 'type': 'COMPARISON'}, 'DEVELOPMENT_RESEARCH_USE')]:
        with pytest.raises(HTTPException):
            governance.require_usage_eligible(None, 'version', object_ref=ref, action=action)
    accepted = governance.require_usage_eligible(None, 'version', object_ref=target,
                                                 action='DEVELOPMENT_RESEARCH_USE')
    assert digest(accepted['change_control_scope']) == digest(scope)


def test_bound_scope_cannot_escape_by_old_event_endpoint_or_self_rehash(client, app):
    from test_change_control import prepare_decision, decision
    _, _, change, _ = prepare_decision(client, app)
    approved = decision(client, change['id'], 'APPROVE_DEVELOPMENT')
    child = approved['event']['content']['data']['strategy_version_id']
    var = app.state.var_dir
    exported = governance.export_strategy_history(var, child)
    original = copy.deepcopy(exported)
    scope = exported['snapshot']['version']['content']['change_control_binding']
    with pytest.raises(HTTPException):
        governance.require_usage_eligible(var, child)
    allowed = scope['objects_actions'][0]
    governance.require_usage_eligible(var, child, object_ref=allowed['object'], action=allowed['action'])
    # Recompute all local object IDs and chain hashes: rejection must be semantic,
    # not merely a stale outer digest or stale event chain.
    for mutation in ('wrong-sha', 'wrong-type', 'remove-approval-scope'):
        forged = copy.deepcopy(original['snapshot'])
        version = forged['version']
        if mutation != 'remove-approval-scope':
            key = 'sha256' if mutation == 'wrong-sha' else 'type'
            value = 'f' * 64 if mutation == 'wrong-sha' else 'SHADOW'
            version['content']['change_control_binding']['objects_actions'][0]['object'][key] = value
        version['content_sha256'] = digest(version['content'])
        version['id'] = 'pf_research_strategy_version_' + version['content_sha256'][:24]
        previous = None
        for event in forged['events']:
            content = event['content']
            content.update(version_id=version['id'], version_sha256=version['content_sha256'], previous_sha256=previous)
            content['request']['expected_head_sha256'] = previous
            if content['state'] == 'RESEARCH_USE_APPROVED':
                if mutation == 'remove-approval-scope':
                    content['request'].pop('change_control_scope', None)
                    content.pop('change_scope_validation', None)
                else:
                    content['request']['change_control_scope'] = copy.deepcopy(version['content']['change_control_binding'])
                    content['change_scope_validation'].update(copy.deepcopy(version['content']['change_control_binding']))
            event['content_sha256'] = digest(content)
            event['id'] = 'pf_research_strategy_event_' + event['content_sha256'][:24]
            previous = event['content_sha256']
        forged['head_sha256'] = previous
        assert governance.verify_strategy_history(forged, digest(forged))['status'] == 'REJECTED', mutation
    decision(client, change['id'], 'SUSPEND')
    head = governance.history_value(var, child)['head_sha256']
    requested = governance.append_event(var, child, governance.EventInput(
        action='REQUESTED', expected_head_sha256=head, reason='Independent resume cannot widen scope'),
        str(uuid.uuid4()), 'owner')
    for kwargs in ({}, {'change_control_scope': scope}):
        with pytest.raises(HTTPException):
            governance.append_event(var, child, governance.EventInput(action='RESEARCH_USE_APPROVED',
                expected_head_sha256=requested['head_sha256'], reason='Suspended change cannot be reused', **kwargs),
                str(uuid.uuid4()), 'owner')
    assert governance.history_value(var, child)['historical_state'] == 'REQUESTED'
    assert governance.verify_strategy_history(original['snapshot'], original['sha256'])['status'] == 'VERIFIED'


def test_report_fee_basis_independent_fixed_ledger_golden():
    """B: real reporting calculations over synthetic cents, no training or DB.

    Start CNY1000; pay CNY10, then deposit CNY1000; next day pay CNY10.
    Official TWR=(990/1000)*(1980/1990)-1=-298/19900=-149/9950.
    Fixed-path fee addback restores 1000 then 2000: diagnostic TWR=0.
    Deposit must not become profit; changing display basis cannot change official TWR.
    """
    from decimal import Decimal as D, localcontext
    from fractions import Fraction
    from apps.api.portfolio_evaluation import evaluate_portfolio
    from apps.api.research_report_governance import ResearchReportPolicy, build_research_report
    from test_cont43_independent_positions import ledger_fixture
    from test_cont42_report_governance import POLICY
    report, flows = ledger_fixture([(1, 1000, 1000, 1000), (-1, 1000, 1000, 1000)],
                                   initial_cash=100000, deposit=100000)
    # Verify the fixture's economic path independently of reporting builders.
    assert [p['nav_cents'] for p in report['valuation_checkpoints']] == [
        100000, 99000, 199000, 199000, 198000, 198000]
    assert [e['cash_delta_cents'] for e in report['ledger']] == [100000, -2000, 100000, 0]
    for row in report['nav']:
        row.update(valuation_status='CURRENT', stale_symbols=[])
    arms = {'candidate': {'report': report, 'evaluation': evaluate_portfolio(report, flow_version=flows)}}
    policy = ResearchReportPolicy(**POLICY).model_dump(mode='json')
    body = {'arm': 'candidate', 'plan_id': 'golden-plan', 'period': 'MONTHLY', 'period_date': '2024-01-03'}
    source = {'development_report_id': 'golden-development', 'synthetic': True,
              'expected_sessions': ['2024-01-02', '2024-01-03'], 'plan_id': 'golden-plan',
              'plan_sha256': 'a' * 64, 'development_report_sha256': 'b' * 64,
              'policy_id': 'golden-policy', 'policy_head_sha256': 'c' * 64}
    original = copy.deepcopy((arms, policy, body, source, flows))
    after = build_research_report(arms, policy, body, source, flows)['content']
    before = build_research_report(arms, {**policy, 'fee_basis': 'BEFORE_FEES_DIAGNOSTIC'}, body, source, flows)['content']
    with localcontext() as context:
        context.prec = 60
        # Integer arithmetic: 990*1980 - 1000*1990 = -29800.
        assert 990 * 1980 - 1000 * 1990 == -29800
        rational = Fraction(990, 1000) * Fraction(1980, 1990) - 1
        assert rational == Fraction(-298, 19900) == Fraction(-149, 9950)
        golden = D(rational.numerator) / D(rational.denominator)
        for content in (after, before):
            assert abs(D(content['total_return']) - golden) < D('1e-10')
            assert abs(D(content['analysis']['return_views']['after_cost']['total_return']) - golden) < D('1e-26')
            assert content['official_evaluation_fee_basis'] == 'AFTER_COST'
            assert content['analysis']['monthly_governance']['promotion_authorized'] is False
        assert abs(D(after['selected_return_view']['total_return']) - golden) < D('1e-26')
    assert after['selected_return_view']['fee_basis'] == 'AFTER_COST'
    assert before['selected_return_view']['fee_basis'] == 'BEFORE_FEES_DIAGNOSTIC'
    assert D(before['selected_return_view']['total_return']) == 0
    assert D(before['selected_return_view']['daily'][-1]['confirmed_fee_tax_addback_cny']) == 20
    assert before['analysis']['return_views']['after_cost'] == after['analysis']['return_views']['after_cost']
    assert (arms, policy, body, source, flows) == original


def test_suspended_report_revalidation_rejected_without_history_mutation(client, app):
    """B has unchanged source/governance inventory: stale checks cannot mask this guard."""
    from test_change_control import prepare_report, register_change, revalidate_change, decision
    _, version = prepare_report(client, app)
    change = register_change(client, {'before_strategy_version_id': version['id'],
        'report_fee_basis': 'BEFORE_FEES_DIAGNOSTIC', 'reason': 'Independent suspension lifecycle'})
    assert revalidate_change(client, change)['status'] == 'SUCCEEDED'
    decision(client, change['id'], 'APPROVE_DEVELOPMENT')
    decision(client, change['id'], 'SUSPEND')
    path = '/api/v1/change-controls/' + change['id']
    before_response = client.get(path + '/bundle')
    assert before_response.status_code == 200, before_response.text
    original = before_response.json()
    assert original['snapshot']['status'] == 'SUSPENDED'
    rejected = client.post(path + '/revalidate', json={
        'expected_head_sha256': original['snapshot']['head_sha256'],
        'expected_plan_sha256': change['content']['preview']['plan']['sha256']},
        headers={'Idempotency-Key': str(uuid.uuid4())})
    assert rejected.status_code == 409, rejected.text
    assert rejected.json()['error']['code'] == 'CHANGE_SUSPENDED'
    actual = client.get(path + '/bundle')
    assert actual.status_code == 200, actual.text
    assert actual.json() == original  # No STARTED/FAILED event, evidence or head mutation.


def test_suspension_offline_governance_receipt_cannot_be_retargeted(client, app):
    from apps.api.change_control import verify_change_bundle
    from test_change_control import prepare_decision, decision
    _, _, change, _ = prepare_decision(client, app)
    decision(client, change['id'], 'APPROVE_DEVELOPMENT')
    decision(client, change['id'], 'SUSPEND')
    response = client.get('/api/v1/change-controls/' + change['id'] + '/bundle')
    assert response.status_code == 200, response.text
    envelope = response.json()
    assert verify_change_bundle(envelope['snapshot'], envelope['expected_sha256'])['status'] == 'VERIFIED'
    for mutation in ('wrong-version', 'wrong-scope'):
        forged = copy.deepcopy(envelope['snapshot'])
        terminal = forged['events'][-1]
        assert terminal['content']['action'] == 'SUSPENDED'
        data = terminal['content']['data']
        if mutation == 'wrong-version':
            # Rehash the outer event/bundle: reject the contradictory named child,
            # even though the embedded history itself remains fully valid.
            data['strategy_version_id'] = 'pf_research_strategy_version_' + 'f' * 24
        else:
            history = data['governance_history']
            last = history['snapshot']['events'][-1]
            assert last['content']['state'] == 'SUSPENDED'
            last['content']['request']['change_control_scope']['objects_actions'][0]['object']['sha256'] = 'f' * 64
            last['content_sha256'] = digest(last['content'])
            last['id'] = 'pf_research_strategy_event_' + last['content_sha256'][:24]
            history['snapshot']['head_sha256'] = last['content_sha256']
            history['sha256'] = digest(history['snapshot'])
            data['governance_event'] = copy.deepcopy(last)
        terminal['content_sha256'] = digest(terminal['content'])
        # Derive prefix from the actual kind to avoid testing a stale identity format.
        terminal['id'] = 'pf_' + terminal['kind'] + '_' + terminal['content_sha256'][:24]
        forged['head_sha256'] = terminal['content_sha256']
        assert verify_change_bundle(forged, digest(forged))['status'] == 'REJECTED', mutation
