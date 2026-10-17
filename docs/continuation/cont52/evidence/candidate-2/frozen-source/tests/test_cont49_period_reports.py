"""Synthetic report API goldens; no services or real market calls in these cases."""
import copy
import pytest
from apps.api.core import digest
from test_portfolio_research import ok, post
from test_ledger_lifecycle import command, DAYS


@pytest.fixture
def report_input(client):
    aid = ok(client, '/accounts', {'name': 'period golden', 'initial_cash': '1000.00'})['id']
    command(client, aid, '/accounts/'+aid+'/lifecycle-protocol', {
        'cost_method': 'FIFO_CENTS_V1', 'transport': 'LOCAL_ASYNC_SIMULATOR',
        'session_dates': DAYS, 'calendar_label': 'synthetic', 'synthetic': True})
    initial = client.get('/api/v1/accounts/'+aid+'/lifecycle').json()['event_head_sha256']
    flow = ok(client, '/accounts/'+aid+'/cash-flows', {
        'business_key': 'deposit', 'expected_head_sha256': initial, 'direction': 'DEPOSIT',
        'amount_cny': '50.00', 'session': DAYS[1], 'business_time': DAYS[1]+'T10:00:00+08:00',
        'source_key': 'capital-1', 'source_evidence_sha256': 'a'*64,
        'reason': 'explicit synthetic capital', 'synthetic': True})
    points = [
        {'kind': 'INITIAL', 'session': DAYS[0], 'business_time': DAYS[0]+'T15:00:00+08:00',
         'event_head_sha256': initial, 'flow_event_id': None, 'valuations': []},
        {'kind': 'FLOW', 'session': DAYS[1], 'business_time': DAYS[1]+'T10:00:00+08:00',
         'event_head_sha256': None, 'flow_event_id': flow['event_id'], 'valuations': []},
        {'kind': 'SESSION_END', 'session': DAYS[1], 'business_time': DAYS[1]+'T15:00:00+08:00',
         'event_head_sha256': flow['event_head_sha256'], 'flow_event_id': None, 'valuations': []},
    ]
    policy = ok(client, '/accounts/'+aid+'/period-report-policies', {
        'business_key': 'initial-policy', 'expected_head_sha256': flow['event_head_sha256'],
        'expected_policy_id': None, 'enabled_periods': ['DAILY', 'WEEKLY', 'MONTHLY'],
        'approximation_policy': 'NONE', 'effective_after_session': DAYS[1],
        'source_evidence_sha256': 'd'*64, 'synthetic': True})
    return aid, {'policy_id': policy['id'], 'business_key': 'report-1', 'expected_head_sha256': flow['event_head_sha256'],
                 'source_evidence_sha256': 'b'*64, 'synthetic': True, 'approximation_policy': 'NONE',
                 'enabled_periods': ['DAILY', 'WEEKLY', 'MONTHLY'], 'points': points}


def create(client, aid, body):
    return post(client, '/accounts/'+aid+'/period-reports', body)


def test_cash_flow_has_zero_return_and_flat_export_verifies(client, report_input):
    aid, body = report_input
    response = create(client, aid, body)
    assert response.status_code == 201, response.text
    data = response.json(); calc = data['snapshot']['output']['calculation']
    assert calc['total_return'] == '0.000000000000'
    assert calc['maximum_drawdown'] == '0.000000000000'
    assert set(data['snapshot']['visible_periods']) == {'DAILY', 'WEEKLY', 'MONTHLY'}
    exported = client.get('/api/v1/accounts/'+aid+'/period-reports/'+data['id']+'/export')
    assert exported.status_code == 200, exported.text
    value = exported.json()
    verified = post(client, '/accounts/period-reports/verify', {'snapshot': value['snapshot'], 'expected_sha256': value['expected_sha256']})
    assert verified.status_code == 200, verified.text
    assert verified.json()['current_authority_restored'] is False


def test_missing_known_flow_not_reported_as_nav_growth(client, report_input):
    aid, body = report_input
    body['points'] = [body['points'][0], body['points'][2]]
    response = create(client, aid, body)
    assert response.status_code == 201, response.text
    calc = response.json()['snapshot']['output']['calculation']
    assert calc['calculation_status'] == 'UNAVAILABLE' and calc['total_return'] is None


def test_same_command_idempotent_and_changed_selection_conflicts(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    assert create(client, aid, body).json() == first.json()
    assert create(client, aid, dict(body, enabled_periods=['DAILY'])).status_code == 409
    assert len(client.get('/api/v1/accounts/'+aid+'/period-reports').json()['items']) == 1


def test_selection_only_changes_visible_periods(client, report_input):
    aid, body = report_input
    all_result = create(client, aid, body)
    assert all_result.status_code == 201, all_result.text
    policy = change_policy(client, aid, body, ['DAILY'])
    daily = create(client, aid, dict(body, policy_id=policy['id'], business_key='daily-only', enabled_periods=['DAILY']))
    assert daily.status_code == 201, daily.text
    assert daily.json()['snapshot']['output']['calculation']['total_return'] == all_result.json()['snapshot']['output']['calculation']['total_return']
    assert daily.json()['snapshot']['output']['calculation']['periods'] == {}
    assert set(daily.json()['snapshot']['visible_periods']) == {'DAILY'}


def test_correction_keeps_prior_report(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    old = first.json()
    corrected = create(client, aid, dict(body, business_key='correction', supersedes_report_id=old['id'],
                                        correction_reason='explicit revised declaration', source_evidence_sha256='c'*64))
    assert corrected.status_code == 201, corrected.text
    assert corrected.json()['snapshot']['supersedes']['sha256'] == old['expected_sha256']
    assert client.get('/api/v1/accounts/'+aid+'/period-reports/'+old['id']).json() == old
    assert len(client.get('/api/v1/accounts/'+aid+'/period-reports').json()['items']) == 2


def test_forged_output_rejected_even_with_recomputed_digest(client, report_input):
    aid, body = report_input
    response = create(client, aid, body)
    assert response.status_code == 201, response.text
    value = copy.deepcopy(response.json()['snapshot'])
    value['output']['calculation']['total_return'] = '1.000000000000'
    result = post(client, '/accounts/period-reports/verify', {'snapshot': value, 'expected_sha256': digest(value)})
    assert result.status_code == 409 and 'PERIOD_REPORT_CALCULATION_MISMATCH' in result.text


def test_external_digest_detects_source_and_selection_tampering(client, report_input):
    aid, body = report_input
    response = create(client, aid, body)
    assert response.status_code == 201, response.text
    original = response.json()
    for key, replacement in [('source_evidence_sha256', 'c'*64), ('enabled_periods', ['DAILY'])]:
        value = copy.deepcopy(original['snapshot']); value[key] = replacement
        result = post(client, '/accounts/period-reports/verify', {'snapshot': value, 'expected_sha256': original['expected_sha256']})
        assert result.status_code == 409 and 'PERIOD_REPORT_HASH_MISMATCH' in result.text


def test_stop_allows_report_but_never_restores_authority(client, report_input):
    aid, body = report_input
    ok(client, '/runtime-controls/stop', {'reason': 'historical analysis while stopped'})
    response = create(client, aid, body)
    assert response.status_code == 201, response.text
    assert response.json()['snapshot']['authority']['live_authorized'] is False
    assert response.json()['snapshot']['authority']['benchmark_qualification'] == 'UNKNOWN'


def test_viewer_cannot_create_report(client, app, report_input):
    aid, body = report_input
    client.headers['Authorization'] = 'Bearer '+app.state.tokens['viewer']
    assert create(client, aid, body).status_code == 403


def test_invalid_policy_and_unreasoned_correction_rejected(client, report_input):
    aid, body = report_input
    for changes in ({'enabled_periods': ['DAILY', 'DAILY']},
                    {'synthetic': 1}, {'supersedes_report_id': 'missing'}, {'correction_reason': 'orphan reason'}):
        assert create(client, aid, dict(body, **changes)).status_code == 422


def change_policy(client, aid, body, enabled, approximation='NONE'):
    return ok(client, '/accounts/'+aid+'/period-report-policies', {
        'business_key': 'change-'+str(len(client.get('/api/v1/accounts/'+aid+'/period-report-policies').json()['items'])),
        'expected_head_sha256': body['expected_head_sha256'], 'expected_policy_id': body['policy_id'],
        'enabled_periods': enabled, 'approximation_policy': approximation,
        'effective_after_session': DAYS[1], 'source_evidence_sha256': 'e'*64, 'synthetic': True})


def test_same_content_new_business_key_reuses_identity(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    second = create(client, aid, dict(body, business_key='second-command'))
    assert second.status_code == 201, second.text
    assert second.json() == first.json()
    assert len(client.get('/api/v1/accounts/'+aid+'/period-reports').json()['items']) == 1


def test_all_periods_disabled_retains_historical_output(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    policy = change_policy(client, aid, body, [])
    disabled = create(client, aid, dict(body, business_key='disabled', policy_id=policy['id'], enabled_periods=[]))
    assert disabled.status_code == 201, disabled.text
    snapshot = disabled.json()['snapshot']
    assert snapshot['visible_periods'] == {} and snapshot['output']['calculation']['periods'] == {}
    assert 'daily' not in snapshot['output']['calculation']
    assert client.get('/api/v1/accounts/'+aid+'/period-reports/'+first.json()['id']).json() == first.json()


def test_old_policy_cannot_create_new_report(client, report_input):
    aid, body = report_input
    change_policy(client, aid, body, [])
    response = create(client, aid, body)
    assert response.status_code == 409 and 'PERIOD_REPORT_CURRENT_POLICY_REQUIRED' in response.text


def test_correction_history_flat_export_and_canonical_validation(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    correction = create(client, aid, dict(body, business_key='corrected', supersedes_report_id=first.json()['id'], correction_reason='source revised'))
    assert correction.status_code == 201, correction.text
    exported = client.get('/api/v1/accounts/'+aid+'/period-report-history/export')
    assert exported.status_code == 200, exported.text
    value = exported.json()
    verified = post(client, '/accounts/period-reports/verify', value)
    assert verified.status_code == 200, verified.text
    assert verified.json()['supersedes_reference_verified'] is True
    assert verified.json()['report_count'] == 2
    value['canonical_snapshot_json'] += ' '
    assert post(client, '/accounts/period-reports/verify', value).status_code == 409


def test_false_current_old_mark_cannot_bypass_registration_boundary(client, report_input):
    aid, body = report_input
    policy = change_policy(client, aid, body, ['DAILY'], 'APPROXIMATE_PREVIOUS_CLOSE')
    forged = copy.deepcopy(body)
    forged.update(policy_id=policy['id'], enabled_periods=['DAILY'], approximation_policy='APPROXIMATE_PREVIOUS_CLOSE')
    forged['points'][1]['valuations'] = [{'symbol': 'SH.600000', 'price_cny': '10.00',
        'valuation_time': DAYS[0]+'T15:00:00+08:00', 'available_at': DAYS[0]+'T15:00:00+08:00',
        'status': 'DECLARED_CURRENT', 'source_evidence_sha256': 'f'*64}]
    response = create(client, aid, forged)
    assert response.status_code == 409 and 'PERIOD_APPROXIMATION_NOT_PREDECLARED' in response.text


def test_rehashed_false_policy_prefix_is_not_valid_history(client, report_input):
    aid, body = report_input
    first = create(client, aid, body)
    assert first.status_code == 201, first.text
    value = first.json()['snapshot']
    value['policy']['snapshot']['registered_head'] = 'f'*64
    value['policy']['expected_sha256'] = digest(value['policy']['snapshot'])
    value['policy']['id'] = 'app_'+value['policy']['expected_sha256'][:32]
    response = post(client, '/accounts/period-reports/verify', {'snapshot': value, 'expected_sha256': digest(value)})
    assert response.status_code == 409 and 'PERIOD_POLICY_REGISTERED_PREFIX_MISSING' in response.text


def test_policy_versions_without_reports_are_exported_and_receipts_verified(client, report_input):
    aid, body = report_input
    change_policy(client, aid, body, [])
    exported = client.get('/api/v1/accounts/'+aid+'/period-report-history/export')
    assert exported.status_code == 200, exported.text
    value = exported.json()
    assert len(value['snapshot']['policies']) == 2 and value['snapshot']['reports'] == []
    assert len(value['snapshot']['policy_commands']) == 2
    assert post(client, '/accounts/period-reports/verify', value).status_code == 200
    broken = copy.deepcopy(value['snapshot'])
    broken['policy_commands'][0]['request_sha256'] = 'f'*64
    result = post(client, '/accounts/period-reports/verify', {'snapshot': broken, 'expected_sha256': digest(broken)})
    assert result.status_code == 409 and 'PERIOD_POLICY_COMMAND_INTEGRITY' in result.text


def test_policy_command_idempotency_and_policy_cas(client, report_input):
    aid, body = report_input
    command_body = {'business_key': 'policy-idempotency', 'expected_head_sha256': body['expected_head_sha256'],
                    'expected_policy_id': body['policy_id'], 'enabled_periods': [], 'approximation_policy': 'NONE',
                    'effective_after_session': DAYS[1], 'source_evidence_sha256': 'e'*64, 'synthetic': True}
    path = '/accounts/'+aid+'/period-report-policies'
    first = post(client, path, command_body)
    assert first.status_code == 201, first.text
    assert post(client, path, command_body).json() == first.json()
    assert post(client, path, dict(command_body, enabled_periods=['DAILY'])).status_code == 409
    stale = post(client, path, dict(command_body, business_key='stale-policy'))
    assert stale.status_code == 409 and 'PERIOD_POLICY_CHANGED' in stale.text


def test_individually_valid_fork_cannot_be_joined_into_report_history(client, report_input):
    import json
    from apps.api.ledger_lifecycle_replay import verify_lifecycle_bundle
    from apps.api.ledger_period_reports import canonical
    aid, body = report_input
    ok(client, '/accounts/'+aid+'/reconciliations', {'cash': '1050.00', 'positions': [], 'notes': 'synthetic matching reconciliation'})
    head = client.get('/api/v1/accounts/'+aid+'/lifecycle').json()['event_head_sha256']
    body['expected_head_sha256'] = head
    body['points'][-1]['event_head_sha256'] = head
    report = create(client, aid, body)
    assert report.status_code == 201, report.text
    response = client.get('/api/v1/accounts/'+aid+'/period-report-history/export')
    assert response.status_code == 200, response.text
    history = response.json()['snapshot']
    # Keep the report's branch intact. Forge a different, individually valid
    # final reconciliation identity in the top-level branch, with identical
    # balances. The archive must not conflate these two account histories.
    top = history['ledger_bundle']; snapshot = top['snapshot']
    event = snapshot['ledger_events'][-1]
    assert event['event_type'] == 'RECONCILIATION'
    event['id'] += '_fork'
    event_body = {k: v for k, v in event.items() if k not in ('sequence', 'event_hash')}
    event_body['details'] = json.loads(event_body['details'])
    event['event_hash'] = digest(event_body)
    snapshot['event_head_sha256'] = event['event_hash']
    snapshot['account']['event_head_sha256'] = event['event_hash']
    top['expected_sha256'] = digest(snapshot)
    top['canonical_snapshot_json'] = canonical(snapshot)
    assert verify_lifecycle_bundle(snapshot, top['expected_sha256'])['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    result = post(client, '/accounts/period-reports/verify', {'snapshot': history, 'expected_sha256': digest(history)})
    assert result.status_code == 409 and 'PERIOD_REPORT_HISTORY_LEDGER_PREFIX' in result.text


def test_old_report_remains_valid_prefix_after_later_cash_event(client, report_input):
    aid, body = report_input
    report = create(client, aid, body)
    assert report.status_code == 201, report.text
    ok(client, '/accounts/'+aid+'/cash-flows', {
        'business_key': 'later-deposit', 'expected_head_sha256': body['expected_head_sha256'],
        'direction': 'DEPOSIT', 'amount_cny': '1.00', 'session': DAYS[2],
        'business_time': DAYS[2]+'T10:00:00+08:00', 'source_key': 'later-capital',
        'source_evidence_sha256': 'f'*64, 'reason': 'later synthetic capital', 'synthetic': True})
    exported = client.get('/api/v1/accounts/'+aid+'/period-report-history/export')
    assert exported.status_code == 200, exported.text
    value = exported.json()
    assert value['snapshot']['reports'][0]['snapshot']['ledger_bundle']['snapshot']['account']['cash'] == '1050.00'
    assert value['snapshot']['ledger_bundle']['snapshot']['account']['cash'] == '1051.00'
    result = post(client, '/accounts/period-reports/verify', value)
    assert result.status_code == 200, result.text
