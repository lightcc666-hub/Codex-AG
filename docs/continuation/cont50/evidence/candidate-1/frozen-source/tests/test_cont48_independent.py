"""Independent CONT48 counterexamples. Root schedules execution; no reducer oracle."""
from copy import deepcopy
import hashlib
import json
import uuid

import pytest
from apps.api.core import database
from test_cont48_bindings import bound_input, register
from test_portfolio_research import ok, post


def sha(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     separators=(',', ':'), allow_nan=False).encode()).hexdigest()


def capture(client, aid, identifier):
    r = client.get(f'/api/v1/accounts/{aid}/research-bindings/{identifier}/bundle')
    assert r.status_code == 200, r.text
    value = r.json()['snapshot']
    good = verify(client, value)
    assert good.status_code == 200, good.text
    return deepcopy(value)


def verify(client, value):
    return post(client, '/research-bindings/verify',
                {'snapshot': value, 'expected_sha256': sha(value)})


def rebind(value):
    wrapped = value['binding']
    wrapped['binding_sha256'] = sha(wrapped['binding'])
    wrapped['binding_id'] = 'sim_binding_' + wrapped['binding_sha256'][:32]


def application(binding):
    return {'target_item_id': binding['binding']['items'][0]['target_item_id'],
            'business_key': str(uuid.uuid4()),
            'expected_head_sha256': binding['binding']['account_head_sha256'],
            'approval_confirmed': True}


@pytest.mark.parametrize('field,replacement', [('quantity', 1000000),
                                               ('reference_price_cny', '0.01')])
def test_rehashed_binding_cannot_override_original_target(client, bound_input, field, replacement):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    value = capture(client, aid, binding['binding_id'])
    item = value['binding']['binding']['items'][0]
    assert item[field] != replacement
    item[field] = replacement
    rebind(value)
    r = verify(client, value)
    assert r.status_code == 409, r.text


def test_rehashed_source_run_cannot_be_spliced(client, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    value = capture(client, aid, binding['binding_id'])
    value['binding']['binding']['source']['run_id'] = 'different-valid-looking-run'
    rebind(value)
    r = verify(client, value)
    assert r.status_code == 409, r.text


def test_duplicate_consumption_in_rehashed_bundle_is_rejected(client, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    ok(client, path, application(binding))
    value = capture(client, aid, binding['binding_id'])
    assert len(value['applications']) == 1
    value['applications'].append(deepcopy(value['applications'][0]))
    r = verify(client, value)
    assert r.status_code == 409, r.text


@pytest.mark.parametrize('role', ['viewer', 'researcher', 'research_worker'])
def test_non_owner_cannot_consume_valid_target(client, app, bound_input, role):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    r = post(client, path, application(binding), app, role)
    assert r.status_code == 403, r.text
    with database(app.state.var_dir, 'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM orders WHERE account_id=?', (aid,)).fetchone()[0] == 0


def test_extra_quantity_is_rejected_before_consumption(client, app, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    r = post(client, path, {**application(binding), 'quantity': 100})
    assert r.status_code == 422, r.text
    with database(app.state.var_dir, 'ledger_shadow.sqlite') as c:
        assert c.execute('SELECT COUNT(*) FROM research_simulation_applications').fetchone()[0] == 0


def test_committed_retry_survives_withdrawal_but_new_key_cannot_consume(client, bound_input):
    aid, body, dataset = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    request = application(binding)
    original = ok(client, path, request)
    ok(client, '/data/snapshots/' + dataset['id'] + '/withdraw',
       {'expected_sha256': dataset['sha256'], 'reason': 'Independent withdrawal after committed application'})
    assert ok(client, path, request) == original
    r = post(client, path, {**request, 'business_key': str(uuid.uuid4())})
    assert r.status_code == 409, r.text
    value = capture(client, aid, binding['binding_id'])
    assert len(value['applications']) == 1


def test_mutated_schema_guard_refuses_binding_preview(client, app, bound_input):
    aid, body, _ = bound_input
    good = post(client, f'/accounts/{aid}/research-bindings/preview', body)
    assert good.status_code == 200, good.text
    with database(app.state.var_dir, 'ledger_shadow.sqlite') as c:
        c.execute('DROP TRIGGER research_simulation_bindings_update')
        c.execute('CREATE TRIGGER research_simulation_bindings_update BEFORE UPDATE ON research_simulation_bindings BEGIN SELECT 1; END')
    r = post(client, f'/accounts/{aid}/research-bindings/preview', body)
    assert r.status_code == 409, r.text


def test_rehashed_application_request_identity_is_not_unchecked_metadata(client, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    ok(client, path, application(binding))
    value = capture(client, aid, binding['binding_id'])
    row = value['applications'][0]
    assert row['request_sha256'] != '0' * 64
    row['request_sha256'] = '0' * 64
    r = verify(client, value)
    assert r.status_code == 409, r.text


def test_application_key_conflict_cannot_reuse_committed_response(client, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    request = application(binding)
    result = ok(client, path, request)
    changed = {**request, 'expected_head_sha256': result['account_head_sha256']}
    assert changed != request
    r = post(client, path, changed)
    assert r.status_code == 409 and 'SIMULATION_BUSINESS_KEY_CONFLICT' in r.text
    assert ok(client, path, request) == result


def test_other_account_cannot_replay_committed_application(client, bound_input):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    request = application(binding)
    path = f"/accounts/{aid}/research-bindings/{binding['binding_id']}/applications"
    result = ok(client, path, request)
    other = ok(client, '/accounts', {'name': 'independent separate account',
                                     'initial_cash': '100000.00'})
    r = post(client, f"/accounts/{other['id']}/research-bindings/{binding['binding_id']}/applications", request)
    assert r.status_code == 404, r.text
    assert ok(client, path, request) == result


@pytest.mark.parametrize('mutation', ['report_kind', 'account_identity', 'campaign_applicability'])
def test_integration_rehash_does_not_hide_cross_package_identity(client, bound_input, mutation):
    aid, body, _ = bound_input
    binding, _ = register(client, aid, body)
    r = client.get(f"/api/v1/accounts/{aid}/research-bindings/{binding['binding_id']}/integration-bundle")
    assert r.status_code == 200, r.text
    value = deepcopy(r.json()['snapshot'])
    path = '/research-bindings/integration-verify'
    good = post(client, path, {'snapshot': value, 'expected_sha256': sha(value)})
    assert good.status_code == 200, good.text
    if mutation == 'report_kind':
        assert value['reports'][0]['report_kind'] == 'RESEARCH'
        value['reports'][0]['report_kind'] = 'ACCOUNT_MONTHLY'
    elif mutation == 'account_identity':
        value['account_id'] = 'unrelated-account'
    else:
        assert value['campaign']['applicability'] == 'NOT_APPLICABLE'
        value['campaign']['applicability'] = 'REQUIRED_BY_SOURCE_MANIFEST'
    bad = post(client, path, {'snapshot': value, 'expected_sha256': sha(value)})
    assert bad.status_code == 409, bad.text
