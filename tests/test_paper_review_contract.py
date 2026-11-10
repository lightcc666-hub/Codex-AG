"""Self-authored review structures are never authenticated permissions.

The order/fee examples describe project logical orders under frozen synthetic
rules. They do not verify any broker's cross-day order or commission policy.
"""
import copy
import json
from datetime import datetime
from decimal import Decimal

import pytest

from apps.api import paper_review_contract as review_contract
from apps.api import data_continuity as paging
from apps.api.core import digest
from apps.api.portfolio_engine import RuleSet, _fee_state, _fees
from test_cont50_data_continuity import ok, post
from test_portfolio_engine import fixture as portfolio_fixture
import test_paper_ledger_commit as ledger_cases
import test_paper_virtual as virtual_cases
import test_paper_real_admission as real_cases


CHECKED = '2025-01-07T18:03:00+08:00'


def illustrative_contract():
    """Hash-bound test assertions, without an authenticated issuer or identity."""
    scope = review_contract.Scope(plan_id='pp_plan_' + 'a' * 24, source_version_id='srcv_' + 'b' * 24,
        run_id='pagerun_' + 'c' * 32, review_id='pp_license_review_' + 'd' * 24,
        symbols=['SH.600000', 'SZ.000001'])
    hashes = {name: digest({'self_authored_binding': name}) for name in review_contract.Bindings.model_fields}
    hashes['review_withdrawal_sha256'] = None
    times = {key: '2025-01-06T17:00:00+08:00' for key in (
        'SOURCE_REGISTERED', 'PLAN_REGISTERED', 'REFERENCE_RECEIVED', 'RULES_REGISTERED', 'REVIEW_RECORDED', 'WARMUP_RECEIVED')}
    for symbol in scope.symbols:
        times.update({
            'MARKET_DECLARED:' + symbol: '2025-01-07T15:05:00+08:00',
            'MARKET_RECEIVED:' + symbol: '2025-01-07T15:06:00+08:00',
            'REFERENCE_DECLARED:' + symbol: '2025-01-01T00:00:00+08:00',
            'BOUND_REFERENCE_RECEIVED:' + symbol: '2025-01-06T17:00:00+08:00'})
    snapshot = review_contract.Snapshot(scope=scope, bindings=review_contract.Bindings(**hashes),
        business_date='2025-01-07', decision_cutoff='2025-01-07T18:00:00+08:00',
        source_expires_at='2025-01-20T00:00:00+08:00',
        material_review_valid_from='2025-01-06T18:00:00+08:00',
        material_review_valid_until='2025-01-10T18:00:00+08:00', receipt_times=times).model_dump(mode='json')
    responsibility = review_contract.Responsibility(subject_id='self-authored-test-reviewer',
        authority_id='self-authored-no-trusted-authority', authority_basis_sha256=digest('illustrative basis'),
        policy_sha256=digest('illustrative policy')).model_dump(mode='json')
    decision = review_contract.Decision(decision_id='self-authored-decision', revision=1,
        previous_decision_sha256=None, snapshot_sha256=digest(snapshot), scope=scope,
        responsible_subject=responsibility['subject_id'], authority_id=responsibility['authority_id'],
        authority_basis_sha256=responsibility['authority_basis_sha256'], policy_sha256=responsibility['policy_sha256'],
        valid_from='2025-01-06T18:00:00+08:00', valid_until='2025-01-07T19:00:00+08:00',
        recorded_at='2025-01-07T17:00:00+08:00', revocation_revision=1).model_dump(mode='json')
    current = review_contract.CurrentReview(decision_id=decision['decision_id'], revision=1,
        decision_sha256=digest(decision), revocation_revision=1, revoked=False,
        source_governance_sha256=hashes['source_governance_sha256'], checked_at=CHECKED).model_dump(mode='json')
    return {'decision': decision, 'current': current, 'snapshot': snapshot, 'responsibility': responsibility}


def validate(value):
    result = review_contract.validate_review(value['decision'], value['current'], value['snapshot'],
                                             value['responsibility'], CHECKED)
    assert result['authorized'] is False and result['authority_verified'] is False and result['is_admission_token'] is False
    return result


def rebind(value, *, snapshot=False):
    # Recompute ordinary hashes so counterexamples test scope/time semantics,
    # not merely stale hashes. This is not signing or authenticating a decision.
    if snapshot:
        value['decision']['snapshot_sha256'] = digest(review_contract.Snapshot.model_validate(value['snapshot']).model_dump(mode='json'))
    value['current']['decision_sha256'] = digest(review_contract.Decision.model_validate(value['decision']).model_dump(mode='json'))


def test_complete_self_authored_structure_matches_but_never_authorizes():
    value = illustrative_contract(); original = copy.deepcopy(value)
    result = validate(value)
    assert result['status'] == 'MATCH_UNAUTHENTICATED' and result['issues'] == []
    assert result['snapshot_sha256'] == digest(value['snapshot'])
    assert value == original


@pytest.mark.parametrize('defect,issue', [
    ('snapshot', 'REVIEW_SNAPSHOT_MISMATCH'), ('scope', 'REVIEW_SCOPE_MISMATCH'),
    ('subject', 'REVIEW_RESPONSIBILITY_MISMATCH'), ('policy', 'REVIEW_RESPONSIBILITY_MISMATCH'),
    ('basis', 'REVIEW_RESPONSIBILITY_MISMATCH'), ('revoked', 'REVIEW_WITHDRAWN'),
    ('revocation_generation', 'REVIEW_REVOCATION_VERSION_MISMATCH'), ('revision_parent', 'REVIEW_REVISION_PARENT_INVALID'),
    ('source_generation', 'REVIEW_SOURCE_GENERATION_MISMATCH'), ('expired', 'REVIEW_OUTSIDE_VALIDITY'),
    ('late_reference', 'EVIDENCE_AFTER_CUTOFF:REFERENCE_RECEIVED'), ('old_current', 'CURRENT_REVIEW_NOT_RECHECKED'),
    ('missing_receipt', 'REVIEW_CONTRACT_INVALID'), ('forged_permission', 'REVIEW_CONTRACT_INVALID'),
    ('source_window', 'REVIEW_EXCEEDS_REGISTERED_WINDOW'), ('material_review_window', 'REVIEW_EXCEEDS_REGISTERED_WINDOW'),
    ('bytes_subject', 'REVIEW_CONTRACT_INVALID'),
])
def test_contract_counterexamples_remain_unauthorized(defect, issue):
    value = illustrative_contract(); needs_rebind = False; snapshot_rebind = False
    if defect == 'snapshot': value['decision']['snapshot_sha256'] = '0' * 64; needs_rebind = True
    elif defect == 'scope': value['decision']['scope']['symbols'] = ['SH.600036', 'SZ.000001']; needs_rebind = True
    elif defect == 'subject': value['responsibility']['subject_id'] = 'another-self-authored-subject'
    elif defect == 'policy': value['responsibility']['policy_sha256'] = digest('another policy')
    elif defect == 'basis': value['responsibility']['authority_basis_sha256'] = digest('another basis')
    elif defect == 'revoked': value['current']['revoked'] = True
    elif defect == 'revocation_generation': value['current']['revocation_revision'] = 2
    elif defect == 'revision_parent':
        value['decision']['revision'] = value['current']['revision'] = 2; needs_rebind = True
    elif defect == 'source_generation':
        value['snapshot']['bindings']['source_governance_sha256'] = digest('later source generation')
        needs_rebind = snapshot_rebind = True
    elif defect == 'expired': value['decision']['valid_until'] = CHECKED; needs_rebind = True
    elif defect == 'late_reference':
        value['snapshot']['receipt_times']['REFERENCE_RECEIVED'] = '2025-01-07T18:00:01+08:00'
        needs_rebind = snapshot_rebind = True
    elif defect == 'old_current': value['current']['checked_at'] = '2025-01-07T18:02:59+08:00'
    elif defect == 'missing_receipt': value['snapshot']['receipt_times'].pop('REFERENCE_RECEIVED')
    elif defect == 'forged_permission': value['decision']['authorized'] = True
    elif defect == 'source_window': value['decision']['valid_until'] = '2025-01-21T00:00:00+08:00'; needs_rebind = True
    elif defect == 'material_review_window': value['decision']['valid_until'] = '2025-01-11T00:00:00+08:00'; needs_rebind = True
    elif defect == 'bytes_subject': value['responsibility']['subject_id'] = b'self-authored-test-reviewer'
    if needs_rebind: rebind(value, snapshot=snapshot_rebind)
    result = validate(value)
    assert result['status'] == 'MISMATCH' and issue in result['issues']


def test_production_resolver_has_no_configured_authority_even_for_a_valid_snapshot():
    snapshot = illustrative_contract()['snapshot']
    for supplied in (snapshot, None, {'authorized': True}):
        result = review_contract.resolve_current_review(supplied, CHECKED)
        assert result['status'] == 'UNAVAILABLE' and result['issuer_configured'] is False
        assert result['authorized'] is False and result['is_admission_token'] is False
        assert {'TRUSTED_REVIEW_ADAPTER', 'RESPONSIBLE_AUTHORITY_AND_POLICY'} <= set(result['missing_mechanisms'])
        assert result['contract_check']['authorized'] is False
        if supplied is snapshot:
            assert result['snapshot'] == snapshot and result['snapshot_sha256'] == digest(snapshot)
        else:
            assert result['snapshot'] is None and result['snapshot_sha256'] is None


def test_api_snapshot_binds_actual_stored_material_and_stays_formally_blocked(client, app, monkeypatch):
    case = real_cases.candidate(client, monkeypatch)
    before = real_cases.counts(app, transport=True)
    result = real_cases.readiness(client, case)
    assert result['engineering_checks'] == 'PASS'
    resolved = result['trusted_review']; snapshot = resolved['snapshot']
    assert resolved['status'] == 'UNAVAILABLE' and resolved['issuer_configured'] is False
    assert resolved['authorized'] is False and resolved['is_admission_token'] is False
    assert snapshot is not None and review_contract.Snapshot.model_validate(snapshot)
    assert resolved['snapshot_sha256'] == digest(snapshot)
    assert snapshot['scope']['plan_id'] == case['plan']['id']
    assert snapshot['scope']['source_version_id'] == case['source']['id']
    assert snapshot['scope']['run_id'] == case['run']['id']
    assert snapshot['scope']['review_id'] == case['review']['id']
    assert snapshot['scope']['symbols'] == case['spec']['symbols']
    source, governance = paging.source_state(app.state.var_dir, case['source']['id'])
    bindings = snapshot['bindings']; evidence = result['evidence']; daily = evidence['daily']
    assert bindings == {
        'plan_sha256': case['plan']['sha256'], 'source_sha256': digest(source),
        'source_governance_sha256': digest(governance),
        'license_packet_sha256': source['license_evidence_receipt']['packet_sha256'],
        'license_text_sha256': source['license_evidence_receipt']['text_sha256'],
        'review_sha256': case['review']['sha256'], 'review_withdrawal_sha256': None,
        'preparation_sha256': digest(case['plan']['content']['bindings']),
        'reference_sha256': source['spec']['reference_sha256'], 'rules_sha256': evidence['rules']['sha256'],
        'run_sha256': digest(paging.get_run(app.state.var_dir, case['run']['id'])),
        'daily_sha256': digest(daily), 'receipts_sha256': digest(daily['receipts']),
        'normalized_rows_sha256': daily['normalized_rows_sha256'], 'originals_sha256': digest(evidence['explicit_originals'])}
    assert {item['raw_sha256'] for item in evidence['explicit_originals']} == {item['raw_sha256'] for item in case['receipts']}
    assert snapshot['source_expires_at'] == source['spec']['expires_at']
    assert snapshot['material_review_valid_from'] == case['review']['content']['request']['valid_from']
    assert snapshot['material_review_valid_until'] == case['review']['content']['request']['valid_until']
    assert snapshot['receipt_times']['REFERENCE_RECEIVED'] == real_cases.BEFORE
    for symbol in ('SH.600000', 'SZ.000001'):
        key = 'MARKET_RECEIVED:' + symbol
        assert datetime.fromisoformat(snapshot['receipt_times'][key]) == datetime.fromisoformat(real_cases.RECEIVED)
        assert snapshot['receipt_times'][key] == next(item['at'] for item in result['temporal']['checks'] if item['kind'] == key)
    assert real_cases.counts(app, transport=True) == before
    denied = real_cases.start(client, case, real_cases.command(case, result))
    assert denied.status_code == 409 and real_cases.error_code(denied) == 'REAL_PAPER_ADMISSION_BLOCKED'
    assert real_cases.counts(app) == real_cases.counts_without_transport(before)
    real_cases.assert_no_execution(app)


def test_http_cannot_supply_decision_responsibility_or_authorized_flags(client, app, monkeypatch):
    case = real_cases.candidate(client, monkeypatch); result = real_cases.readiness(client, case)
    body = real_cases.command(case, result); before = real_cases.counts(app); illustration = illustrative_contract()
    for name, value in [('decision', illustration['decision']), ('current_review', illustration['current']),
                        ('responsibility', illustration['responsibility']), ('authorized', True)]:
        denied = real_cases.start(client, case, {**body, name: value})
        assert denied.status_code == 422
        get = client.get('/api/v1/paper-forward-plans/' + case['plan']['id'] + '/real-paper-readiness',
                         params={'run_id': case['run']['id'], 'business_date': real_cases.DAY,
                                 'review_id': case['review']['id'], name: json.dumps(value)})
        assert get.status_code == 422
    assert real_cases.counts(app) == before
    real_cases.assert_no_execution(app)


def test_one_500_share_logical_order_remains_300_plus_200_with_one_minimum_fee(client, app, monkeypatch):
    case = ledger_cases.seed(client, monkeypatch)
    initial = ledger_cases.history(client, case)['latest']
    original_orders = {o['symbol']: o['order_id'] for o in initial['content']['report']['orders']}
    assert set(original_orders) == {'SH.600000', 'SZ.000001'}
    assert [o['quantity'] for o in initial['content']['report']['orders']] == [500, 500]
    second = ok(ledger_cases.advance(client, case))
    third = ok(ledger_cases.advance(client, case, ledger_cases.third_body(client, case, monkeypatch, second)))
    body = virtual_cases.day_input(client, monkeypatch, case['source'], case['bars'], '2025-01-10')
    body['expected_previous_id'] = third['id']
    fourth = ok(ledger_cases.advance(client, case, body))
    days = [initial, second, third, fourth]
    assert [day['content']['reconciliation']['cash_cents'] for day in days] == [1001000, 400000, 0, 0]
    assert [day['content']['report']['metrics']['total_fees_cny'] for day in days] == ['0.00', '10.00', '10.00', '10.00']
    new_charges = []
    for day in days:
        report = day['content']['report']
        assert {o['symbol']: o['order_id'] for o in report['orders']} == original_orders
        assert [o['quantity'] for o in report['orders']] == [500, 500]
        new_charges.append(sum(sum(e['fee_components_cents'].values()) for e in report['ledger']
                               if e['date'] == day['content']['business_date']))
    assert new_charges == [0, 1000, 0, 0]
    final = fourth['content']['report']
    for symbol, order_id in original_orders.items():
        fills = [fill for fill in final['fills'] if fill['symbol'] == symbol]
        assert [(f['date'], f['quantity'], f['fee_cny']) for f in fills] == [
            ('2025-01-08', 300, '5.00'), ('2025-01-09', 200, '0.00')]
        assert {f['order_id'] for f in fills} == {order_id}
    assert [o['fee_cny'] for o in final['orders']] == ['5.00', '5.00']
    assert [o['remaining_quantity'] for o in final['orders']] == [0, 0]
    assert len(ledger_cases.history(client, case)['days']) == 4
    ledger_cases.no_manual_ledger(app)
    print(json.dumps({'label': 'synthetic_fee_identity', 'broker_policy_verified': False,
        'symbols': [{'symbol': symbol, 'order_id': order_id, 'original_quantity': 500,
                     'days': [{'date': day['content']['business_date'],
                               'fill_quantity': sum(f['quantity'] for f in final['fills'] if f['symbol'] == symbol and f['date'] == day['content']['business_date']),
                               'commission_cny': format(sum((Decimal(f['fee_components']['commission']) for f in final['fills']
                                   if f['symbol'] == symbol and f['date'] == day['content']['business_date']), Decimal(0)), '.2f')}
                              for day in days]}
                    for symbol, order_id in original_orders.items()]}, sort_keys=True))


def test_two_new_logical_order_states_each_pay_the_declared_minimum():
    # Pure arithmetic over existing assumed rates, not two real broker orders.
    rule = RuleSet.model_validate(portfolio_fixture()[5]).rules[0]
    first, cumulative = _fees(300000, rule, 'BUY', _fee_state())
    continued, cumulative = _fees(200000, rule, 'BUY', cumulative)
    independent, separate = _fees(200000, rule, 'BUY', _fee_state())
    assert first == independent == {'commission': 500, 'stamp': 0, 'transfer': 0}
    assert continued == {'commission': 0, 'stamp': 0, 'transfer': 0}
    assert cumulative['commission_accrual'] == Decimal('150')
    assert cumulative['commission_paid'] == separate['commission_paid'] == 500
    assert first['commission'] + continued['commission'] == 500
    assert first['commission'] + independent['commission'] == 1000
