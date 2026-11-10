"""Bounded internal input adaptation over self-authored data, never permission."""
import copy
import json
import uuid
from decimal import Decimal

from fastapi import HTTPException
import pytest

from apps.api import paper_engine_input as inputs, paper_forward as paper, paper_virtual as virtual
from apps.api import paper_daily, data_continuity as paging, paper_ledger_commit as commit
from apps.api.core import account_coordinator, database, digest
from apps.api.data import aware
from test_cont50_data_continuity import ok, post, plan_run, accept_all
import test_paper_virtual as scenarios
import test_paper_ledger_commit as ledger_cases
import test_paper_real_admission as real_cases


def encoded(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False).encode('utf-8')


def prepared(client, app, monkeypatch, *, suspended=False):
    if not suspended:
        case = ledger_cases.seed(client, monkeypatch)
    else:
        plan, source, bars = scenarios.setup(client, monkeypatch, suspension=True)
        session = ok(scenarios.session(client, plan))
        first_body = scenarios.day_input(client, monkeypatch, source, bars, '2025-01-07')
        first = ok(scenarios.advance(client, plan, session, first_body))
        body = scenarios.day_input(client, monkeypatch, source, bars, '2025-01-08', volume=300, suspend=True)
        body['expected_previous_id'] = first['id']
        case = {'plan': plan, 'session': session, 'source': source, 'bars': bars, 'first': first, 'second_body': body}
    return case, arguments(app, case)


def arguments(app, case):
    var = app.state.var_dir; observed = paper.clock()
    with account_coordinator(var), database(var) as connection:
        plan = paper.read(connection, case['plan']['id'], 'PLAN')
        session, records = virtual.history(connection, plan['id'], case['session']['id'])
        requests = [r['content']['request'] for r in records] + [case['second_body']]
        reviewed = virtual.material_prefix(var, plan, requests, observed)
    return {'session': session, 'plan': plan, 'reviewed': reviewed, 'records': records, 'observed_at': observed}


def rejected(call, code=None, *, status=409):
    with pytest.raises(HTTPException) as error:
        call()
    assert error.value.status_code == status
    actual = error.value.detail['code']
    assert actual == code if code else actual.startswith('PAPER_ENGINE_INPUT_')


def repack(value):
    content = inputs.encode(value)
    return inputs.FrozenInput(content, digest(content))


@pytest.mark.parametrize('suspended', [False, True])
def test_adapter_preserves_original_compute_result_and_exact_report_bytes(client, app, monkeypatch, suspended):
    case, args = prepared(client, app, monkeypatch, suspended=suspended)
    baseline = virtual._compute(**copy.deepcopy(args))
    frozen = inputs.freeze(**args); decoded = inputs.decode(frozen)
    assert virtual._compute(**decoded) == baseline
    result = virtual.compute(**args)
    assert result['engine_input_binding'] == inputs.binding(frozen)
    old_fields = {k: v for k, v in result.items() if k != 'engine_input_binding'}
    assert old_fields == baseline and encoded(old_fields) == encoded(baseline)
    assert encoded(decoded['reviewed'][0][0]['reference']) == encoded(args['reviewed'][0][0]['reference'])
    assert encoded(decoded['reviewed'][-1][1]) == encoded(args['reviewed'][-1][1])
    assert any(not day['is_open'] for day in decoded['reviewed'][0][0]['reference']['calendar'])
    if suspended:
        row = next(r for r in decoded['reviewed'][-1][1] if r['symbol'] == 'SH.600000')
        assert row['trade_status'] == 'SUSPENDED' and row['volume'] == 0
        assert [f['symbol'] for f in baseline['report']['fills']] == ['SZ.000001']
    ledger_cases.no_manual_ledger(app)


def test_freeze_is_immutable_detached_bounded_and_preserves_receipt_evidence(client, app, monkeypatch):
    _, args = prepared(client, app, monkeypatch)
    frozen = inputs.freeze(**args); view = inputs.decode(frozen); before = encoded(view)
    assert type(frozen.data) is bytes and frozen.sha256 == digest(frozen.data)
    assert inputs.freeze(**copy.deepcopy(args)) == frozen
    assert inputs.binding(frozen) == {
        'schema': inputs.SCHEMA, 'sha256': frozen.sha256, 'bytes': len(frozen.data),
        'authorization': 'NOT_ESTABLISHED', 'real_forward_day_credit': 0}
    material = view['reviewed'][-1][0]; row = view['reviewed'][-1][1][0]
    assert material['source']['spec']['synthetic'] is True and material['reference']['synthetic'] is True
    assert material['source']['spec']['units'] == args['reviewed'][-1][0]['source']['spec']['units']
    assert material['reference']['created_at'] == args['reviewed'][0][0]['reference']['created_at']
    assert material['rules_received_at'] == args['reviewed'][0][0]['rules_received_at']
    assert inputs.EXPLICIT <= set(material['daily_check']['receipts'][0]['explicit_fields'])
    assert any(aware(r['received_at']) == aware(row['ingested_at']) for r in material['daily_check']['receipts'])
    # Mutating caller objects or one decoded view cannot change frozen bytes or another decode.
    args['reviewed'][-1][1][0]['close'] = '999.00'
    args['reviewed'][0][0]['source']['spec']['units']['volume'] = 'lots'
    args['records'][0]['content']['report']['metrics']['final_nav_cny'] = '0.00'
    view['reviewed'][0][0]['reference']['calendar'].clear()
    view['reviewed'][-1][1][0]['volume'] = 999999
    assert encoded(inputs.decode(frozen)) == before and digest(frozen.data) == frozen.sha256
    # A reduced test-only memory ceiling must reject before producing an input packet.
    with monkeypatch.context() as changed:
        changed.setattr(inputs, 'MAX_BYTES', len(frozen.data) - 1)
        rejected(lambda: inputs.decode(frozen), 'PAPER_ENGINE_INPUT_INTEGRITY')


def test_frozen_hash_encoding_identity_and_required_material_reject_tampering(client, app, monkeypatch):
    _, args = prepared(client, app, monkeypatch); frozen = inputs.freeze(**args)
    rejected(lambda: inputs.decode(inputs.FrozenInput(frozen.data, '0' * 64)), 'PAPER_ENGINE_INPUT_INTEGRITY')
    rejected(lambda: inputs.decode(inputs.FrozenInput(b'!' + frozen.data[1:], frozen.sha256)), 'PAPER_ENGINE_INPUT_INTEGRITY')
    rejected(lambda: inputs.decode(inputs.FrozenInput(bytearray(frozen.data), frozen.sha256)), 'PAPER_ENGINE_INPUT_INTEGRITY')
    value = json.loads(frozen.data)
    spaced = json.dumps(value, ensure_ascii=False, indent=1).encode('utf-8')
    rejected(lambda: inputs.decode(inputs.FrozenInput(spaced, digest(spaced))), 'PAPER_ENGINE_INPUT_CANONICAL_ENCODING')
    version = copy.deepcopy(value); version['schema'] = 'unknown'
    rejected(lambda: inputs.decode(repack(version)), 'PAPER_ENGINE_INPUT_VERSION')
    identity = copy.deepcopy(value); identity['session']['content']['plan_id'] = 'other-plan'
    identity['session']['sha256'] = digest(identity['session']['content'])
    rejected(lambda: inputs.decode(repack(identity)), 'PAPER_ENGINE_INPUT_IDENTITY')
    missing = copy.deepcopy(value); missing['materials'].pop('rules_received_at')
    rejected(lambda: inputs.decode(repack(missing)), 'PAPER_ENGINE_INPUT_INVALID')
    units = copy.deepcopy(value); units['days'][-1]['rows'][0]['volume_unit'] = 'lots'
    units['days'][-1]['check']['normalized_rows_sha256'] = digest(units['days'][-1]['rows'])
    rejected(lambda: inputs.decode(repack(units)), 'PAPER_ENGINE_INPUT_UNITS')


def test_rehashed_semantic_counterexamples_cannot_pass_as_standard_material(client, app, monkeypatch):
    _, args = prepared(client, app, monkeypatch); baseline = json.loads(inputs.freeze(**args).data)
    for defect, code in [
        ('explicit', 'EXPLICIT_FACTS_REQUIRED'), ('rules_time', 'REFERENCE_RECEIVED_LATE'),
        ('source_hash', 'MATERIAL_BINDING'), ('duplicate', 'UNIVERSE'),
        ('conflicting_row', 'UNIVERSE'), ('ingested_time', 'ROW_TIME'), ('symbol', 'UNIVERSE')]:
        value = copy.deepcopy(baseline); item = value['days'][-1]
        if defect == 'explicit': item['check']['receipts'][0]['explicit_fields'].remove('company_action')
        elif defect == 'rules_time': value['materials']['rules_received_at'] = '2025-01-07T18:00:01+08:00'
        elif defect == 'source_hash': value['materials']['source']['spec']['source'] = 'different self-authored source'
        elif defect == 'duplicate': item['rows'][1] = copy.deepcopy(item['rows'][0])
        elif defect == 'conflicting_row':
            item['rows'][1] = copy.deepcopy(item['rows'][0]); item['rows'][1]['close'] = '10.01'
        elif defect == 'ingested_time': item['rows'][0]['ingested_at'] = '2025-01-08T18:00:01+08:00'
        elif defect == 'symbol': item['rows'][0]['symbol'] = 'SH.600036'
        if defect in ('duplicate', 'conflicting_row', 'ingested_time', 'symbol'):
            item['check']['normalized_rows_sha256'] = digest(item['rows'])
        rejected(lambda: inputs.decode(repack(value)), 'PAPER_ENGINE_INPUT_' + code)


@pytest.mark.parametrize('defect,code', [('range', 'PAPER_ENGINE_INPUT_RANGE'), ('cutoff', 'PAPER_ENGINE_INPUT_CLOCK'),
                                       ('late_reference', 'PAPER_ENGINE_INPUT_REFERENCE_RECEIVED_LATE')])
def test_input_range_and_actual_reference_clock_are_not_inferred(client, app, monkeypatch, defect, code):
    _, args = prepared(client, app, monkeypatch)
    if defect == 'range': args['reviewed'] = args['reviewed'] * 11
    elif defect == 'cutoff': args['observed_at'] = '2025-01-08T17:59:59+08:00'
    else:
        # created_at is an actual registration fact, not part of the declared reference hash.
        for material, _ in args['reviewed']: material['reference']['created_at'] = '2025-01-07T18:00:01+08:00'
    rejected(lambda: inputs.freeze(**args), code)
    ledger_cases.no_manual_ledger(app)


def test_lots_and_thousand_cny_are_normalized_once_before_freezing(client, app, monkeypatch):
    base_plan, source, bars = scenarios.setup(client, monkeypatch)
    body = copy.deepcopy(source['spec']); body.pop('reference_sha256'); body.pop('converter_version')
    body.update(source_id='self-authored-lots-thousand', version=str(uuid.uuid4()),
                units={'volume': 'lots', 'shares_per_lot': 100, 'amount': 'THOUSAND_CNY', 'price': 'CNY_PER_SHARE'})
    converted_source = ok(post(client, '/data/source-versions', body))
    def receive_rows(rows, scope):
        run, contents, _ = plan_run(client, converted_source, [rows], scope_id=scope)
        accept_all(client, run, contents); published = ok(post(client, f'/data/paged-runs/{run["id"]}/publish'))
        return run, published
    def raw_rows(day=None, quantity=None):
        rows = copy.deepcopy([r for r in bars if r['date'] == day] if day else [r for r in bars if r['date'] <= '2025-01-06'])
        for row in rows:
            shares = quantity if quantity is not None else row['volume']
            assert shares % 100 == 0
            row['volume'] = shares // 100
            row['amount'] = str(Decimal(row['close']) * shares / 1000)
        return rows
    _, warmup = receive_rows(raw_rows(), 'units-warmup')
    spec = copy.deepcopy(base_plan['content']['spec'])
    spec.update(name='自制手与千元单位等价', source_version_id=converted_source['id'], warmup_dataset_id=warmup['dataset_id'])
    plan = ok(post(client, '/paper-forward-plans', spec))['plan']; session = ok(scenarios.session(client, plan))
    monkeypatch.setattr(paging, 'now', lambda: '2025-01-07T15:06:00+08:00')
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-07T18:03:00+08:00')
    first_run, _ = receive_rows(raw_rows('2025-01-07'), 'units-first-day')
    first = ok(scenarios.advance(client, plan, session, {'run_id': first_run['id'], 'business_date': '2025-01-07', 'purpose': 'DAILY_REVIEW', 'expected_previous_id': None}))
    monkeypatch.setattr(paging, 'now', lambda: '2025-01-08T15:06:00+08:00')
    monkeypatch.setattr(paper, 'clock', lambda: '2025-01-08T18:03:00+08:00')
    second_run, _ = receive_rows(raw_rows('2025-01-08', 300), 'units-second-day')
    case = {'plan': plan, 'session': session, 'second_body': {'run_id': second_run['id'], 'business_date': '2025-01-08', 'purpose': 'DAILY_REVIEW', 'expected_previous_id': first['id']}}
    args = arguments(app, case); frozen = inputs.freeze(**args); decoded = inputs.decode(frozen)
    assert decoded['reviewed'][0][0]['source']['spec']['units'] == body['units']
    assert [r['volume'] for r in decoded['reviewed'][-1][1]] == [300, 300]
    assert all(Decimal(r['amount_cny']) == Decimal('3000') and r['volume_unit'] == 'shares' for r in decoded['reviewed'][-1][1])
    baseline = virtual._compute(**args); wrapped = virtual.compute(**args)
    assert {k: v for k, v in wrapped.items() if k != 'engine_input_binding'} == baseline
    committed = ok(scenarios.advance(client, plan, session, case['second_body']))
    assert committed['content']['engine_input_binding'] == inputs.binding(frozen)
    assert [f['quantity'] for f in committed['content']['report']['fills']] == [300, 300]
    assert committed['content']['reconciliation']['cash_cents'] == 400000
    ledger_cases.no_manual_ledger(app)


def test_actual_false_declarations_survive_pure_parse_but_never_enter_compute(client, app, monkeypatch):
    case = real_cases.candidate(client, monkeypatch)
    var = app.state.var_dir; plan = case['plan']; observed = paper.clock()
    materials = paper.bound_materials(var, plan)
    check, rows = paper_daily.review_daily_materials(var, plan, {'run_id': case['run']['id'], 'business_date': real_cases.DAY, 'purpose': 'DAILY_REVIEW'}, observed)
    assert check['material_checks'] == 'ENGINEERING_CHECKS_PASSED'
    # An in-memory illustrative session is never stored or admitted by an API.
    content = {'plan_id': plan['id'], 'request': {'assertion': 'SELF_AUTHORED_SYNTHETIC_VIRTUAL_FUNDS_ONLY', 'end_date': '2025-01-08'},
               'sessions': ['2025-01-07', '2025-01-08'], 'code_sha256': virtual.identity(), 'bindings': materials['bindings'],
               'strategy': 'FIXED_EQUAL_WEIGHT_ENTRY_THEN_HOLD_V1', 'no_rebalance_or_exit_or_external_flows': True, **virtual.LIMITS}
    session = {'id': 'pvs_' + digest(content)[:24], 'kind': 'SESSION', 'sha256': digest(content), 'content': content}
    args = {'session': session, 'plan': plan, 'reviewed': [({**materials, 'daily_check': check}, rows)], 'records': [], 'observed_at': observed}
    frozen = inputs.freeze(**args); decoded = inputs.decode(frozen)
    assert decoded['reviewed'][0][0]['source']['spec']['synthetic'] is False
    assert decoded['reviewed'][0][0]['reference']['synthetic'] is False
    assert inputs.binding(frozen)['authorization'] == 'NOT_ESTABLISHED'
    calls = []
    def forbidden(*a, **k): calls.append(True); raise AssertionError('false declaration reached the original engine')
    with monkeypatch.context() as changed:
        changed.setattr(virtual, 'build_target', forbidden)
        rejected(lambda: virtual._compute(**decoded), 'PAPER_VIRTUAL_SYNTHETIC_ONLY', status=403)
        rejected(lambda: virtual.compute(**args), 'PAPER_VIRTUAL_SYNTHETIC_ONLY', status=403)
    assert calls == []
    real_cases.assert_no_execution(app)


def test_actual_api_persists_the_same_frozen_binding_and_duplicate_never_recomputes(client, app, monkeypatch):
    case, args = prepared(client, app, monkeypatch); predicted = inputs.binding(inputs.freeze(**args)); key = str(uuid.uuid4())
    day = ok(ledger_cases.advance(client, case, key=key))
    assert day['content']['engine_input_binding'] == predicted
    def forbidden(*a, **k): raise AssertionError('duplicate request recomputed an existing day')
    with monkeypatch.context() as changed:
        changed.setattr(virtual, 'compute', forbidden)
        same = ok(ledger_cases.advance(client, case, key=key)); fresh = ok(ledger_cases.advance(client, case))
    assert day['id'] == same['id'] == fresh['id']
    assert same['content']['engine_input_binding'] == fresh['content']['engine_input_binding'] == predicted
    ledger_cases.assert_second_day(client, case); ledger_cases.no_manual_ledger(app)


def test_binding_or_observed_time_mismatch_is_rejected_before_persistent_day_publication(client, app, monkeypatch):
    case, _ = prepared(client, app, monkeypatch); original = virtual.compute; original_append = commit.append_day
    def altered(*a, **k):
        result = original(*a, **k); result['engine_input_binding'] = {**result['engine_input_binding'], 'sha256': '0' * 64}; return result
    def altered_time(c, var, plan, session, records, requests, evidence, content, checked_at):
        wrong = copy.deepcopy(content); wrong['observed_at'] = '2025-01-08T18:04:00+08:00'
        return original_append(c, var, plan, session, records, requests, evidence, wrong, checked_at)
    for defect, expected in [('binding', 'PAPER_ENGINE_INPUT_COMMIT_CHANGED'), ('time', 'PAPER_LEDGER_COMMIT_BINDING')]:
        with monkeypatch.context() as changed:
            if defect == 'binding': changed.setattr(virtual, 'compute', altered)
            else: changed.setattr(commit, 'append_day', altered_time)
            response = ledger_cases.advance(client, case)
        assert response.status_code == 409 and ledger_cases.error_code(response) == expected
        assert len(ledger_cases.history(client, case)['days']) == 1
    ok(ledger_cases.advance(client, case)); ledger_cases.assert_second_day(client, case)
    ledger_cases.no_manual_ledger(app)


def test_before_commit_failure_rolls_back_day_and_binding_together(client, app, monkeypatch):
    case, args = prepared(client, app, monkeypatch); predicted = inputs.binding(inputs.freeze(**args)); key = str(uuid.uuid4())
    def fail(stage):
        if stage == 'before_commit': raise RuntimeError('self-authored frozen input transaction fault')
    with monkeypatch.context() as changed:
        changed.setattr(virtual, '_fault', fail)
        response = ledger_cases.advance(client, case, key=key)
    assert response.status_code == 500
    assert len(ledger_cases.history(client, case)['days']) == 1
    pending = ledger_cases.advance(client, case, key=key)
    assert pending.status_code == 409 and ledger_cases.error_code(pending) == 'REQUEST_OUTCOME_UNKNOWN'
    day = ok(ledger_cases.advance(client, case))
    assert day['content']['engine_input_binding'] == predicted
    ledger_cases.assert_second_day(client, case); ledger_cases.no_manual_ledger(app)
