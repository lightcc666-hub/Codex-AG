"""Independent CONT52 arithmetic and contract checks, authored before observing outputs.

Execution is owned by the coordinating runner. Synthetic five-session inputs do
not establish market performance or satisfy the twenty-session bootstrap rule.
"""
import copy
from decimal import Decimal

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from apps.api.comparison_engine import ARM_IDS, compare_targets
from apps.api.comparison_evaluation import BootstrapSpec, evaluate_comparison
from apps.api.comparison_stress import (
    ComparisonThresholdSpec, evaluate_comparison_thresholds, run_comparison_stress,
)
from apps.api.portfolio_engine import build_target
from apps.api.research_stress import CASES
from tests.test_portfolio_engine import fixture, SYMBOLS
from tests.test_portfolio_exits import golden, policies


def qa_protocol():
    return {
        'schema_version': 'comparison-execution-stress-v1',
        'stress': {
            'fee_multiplier': '2', 'slippage_add_bps': '10',
            'execution_delay_sessions': 1, 'participation_multiplier': '0.5',
            'missing_session_offset': 1, 'missing_session_count': 1,
            'concentration_top_n': 1, 'concentration_max_weight': '1',
            'limit_down_session_offset': 1, 'limit_down_session_count': 2,
            'limit_down_daily_fraction': '0.1',
        },
        'thresholds': {
            'scope': 'SOFTWARE_RESEARCH_SCREEN', 'min_observations': 2,
            'max_drawdown': '1', 'min_after_cost_return': '-1',
            'min_stress_return': '-1', 'minimum_executed_stress_scenarios': 1,
            'minimum_observable_stress_scenarios': 0,
            'max_unfilled_order_fraction': '1',
        },
    }


def qa_inputs():
    args = list(fixture('10005.00', [SYMBOLS[0]], ['10.00']))
    _, actions, flows = golden()
    actions['actions'] = []
    flows['flows'] = []
    target = build_target(*args, action_version=actions, flow_version=flows)
    uncertainty = BootstrapSpec(method='PAIRED_CIRCULAR_MOVING_BLOCK',
        block_length=2, repetitions=50, seed=7, confidence='0.95', minimum_sessions=20)
    return args, actions, flows, target, uncertainty


def qa_run(*, on_progress=None, checkpoint=None):
    args, actions, flows, target, uncertainty = qa_inputs()
    result = run_comparison_stress(target, args[0], args[3], args[4], args[5],
        '2025-01-08', policies(), action_version=actions, flow_version=flows,
        uncertainty=uncertainty, spec=qa_protocol(), on_progress=on_progress,
        checkpoint=checkpoint)
    return result


@pytest.fixture(scope='module')
def independent_matrix():
    return qa_run()


def test_qa_hand_calculated_costs_and_cash(independent_matrix):
    cases = {c['case']: c for c in independent_matrix['cases']}
    baseline = cases['BASELINE']['arms'][0]['report']
    costs = cases['COSTS']['arms'][0]['report']
    # Before implementation: 10005 - 1000*10 - 5 = 0 cash, NAV 10000.
    assert [(f['quantity'], f['price_cny'], f['fee_cny']) for f in baseline['fills']] == [(1000, '10.00', '5.00')]
    assert baseline['nav'][-1]['cash_cny'] == '0.00'
    assert baseline['metrics']['final_nav_cny'] == '10000.00'
    # Lot/cash bound reduces to 900: 10005 - 900*10.01 - 10 = 986.
    assert [(f['quantity'], f['price_cny'], f['fee_cny']) for f in costs['fills']] == [(900, '10.01', '10.00')]
    assert costs['nav'][-1]['cash_cny'] == '986.00'
    assert costs['metrics']['final_nav_cny'] == '9986.00'
    for case in (cases['BASELINE'], cases['COSTS']):
        cash = case['arms'][4]['report']
        assert cash['fills'] == [] and cash['metrics']['final_nav_cny'] == '10005.00'
        assert case['order_execution_evidence_by_arm']['cash']['status'] == 'NOT_APPLICABLE'


def test_qa_delay_is_observable_without_nav_difference(independent_matrix):
    base, delayed = independent_matrix['cases'][0], independent_matrix['cases'][2]
    assert base['arms'][0]['report']['fills'][0]['date'] == '2025-01-03'
    assert delayed['arms'][0]['report']['fills'][0]['date'] == '2025-01-06'
    assert delayed['arms'][0]['report']['metrics']['final_nav_cny'] == '10000.00'
    assert delayed['effect_by_arm']['candidate_none'] == 'OBSERVED_CHANGE'


def test_qa_original_baseline_exact_and_short_sample(independent_matrix):
    args, actions, flows, target, uncertainty = qa_inputs()
    original = compare_targets(target,args[0],args[3],args[4],args[5],
        '2025-01-08',policies(),action_version=actions,flow_version=flows)
    arms, comparison = evaluate_comparison(original,args[3],flows,uncertainty)
    assert independent_matrix['cases'][0]['arms'] == arms
    assert independent_matrix['cases'][0]['comparison'] == comparison
    assert all(row['status'] == 'INSUFFICIENT_SAMPLE' for row in comparison['uncertainty'])
    assert [c['case'] for c in independent_matrix['cases']] == list(CASES)
    assert all([a['arm_id'] for a in c['arms']] == list(ARM_IDS) for c in independent_matrix['cases'])
    concentrated = independent_matrix['cases'][5]
    assert concentrated['status'] == 'NOT_APPLICABLE'  # one stock already at full concentration
    assert independent_matrix['threshold_screen']['overall'] != 'PASS'
    assert independent_matrix['research_decision'] == 'INCONCLUSIVE'


def synthetic_cases(orders=None):
    """Independent screen fixture: exact 10% return / 20% drawdown / two dates."""
    orders = orders if orders is not None else [
        {'quantity': 100, 'filled_quantity': 50, 'status': 'CANCELLED_EXIT'},
        {'quantity': 900, 'filled_quantity': 900, 'status': 'FILLED'},
    ]
    return [{'case': case, 'status': 'COMPLETED',
        'effect_by_arm': {arm:'OBSERVED_CHANGE' for arm in ARM_IDS},
        'arms': [{'arm_id': arm, 'status': 'COMPLETED',
            'metrics': {'evaluation': {'status': 'EXACT', 'strict_drawdown_eligible': True,
                'total_return': '0.1', 'max_drawdown': '0.2',
                'unit_nav_points': [{'date':'2025-01-02'}, {'date':'2025-01-03'}]}},
            'report': {'orders':copy.deepcopy(orders)}} for arm in ARM_IDS]}
        for case in CASES]


def test_qa_exact_threshold_boundary_and_order_count_denominator():
    spec = {**qa_protocol()['thresholds'], 'max_unfilled_order_fraction': '0.5',
        'max_drawdown':'0.2', 'min_after_cost_return':'0.1','min_stress_return':'0.1'}
    result = evaluate_comparison_thresholds(synthetic_cases(), spec)
    assert result['overall'] == 'PASS'
    evidence = [c for c in result['by_arm'][ARM_IDS[0]]['checks'] if c['name']=='unfilled_order_fraction']
    assert all(c['observed']['numerator']==1 and c['observed']['denominator']==2 for c in evidence)
    assert result['research_decision'] == 'INCONCLUSIVE'
    assert result['external_history'] == 'UNKNOWN' and result['live_permission'] is False
    for key, value in [('max_unfilled_order_fraction','0.499999999999999999'),
                       ('max_drawdown','0.199999999999999999'),
                       ('min_after_cost_return','0.100000000000000001')]:
        assert evaluate_comparison_thresholds(synthetic_cases(),{**spec,key:value})['overall']=='FAIL'


def test_qa_unknown_never_erases_fail_or_becomes_pass():
    spec = qa_protocol()['thresholds']
    assert evaluate_comparison_thresholds(synthetic_cases([]),spec)['overall']=='INCONCLUSIVE'
    cases = synthetic_cases()
    cases[1]['arms'][0]['status']='NOT_EXECUTED'
    assert evaluate_comparison_thresholds(cases,spec)['overall']=='INCONCLUSIVE'
    cases[0]['arms'][1]['metrics']['evaluation']['total_return']='-0.5'
    spec={**spec,'min_after_cost_return':'0'}
    assert evaluate_comparison_thresholds(cases,spec)['overall']=='FAIL'
    assert evaluate_comparison_thresholds(synthetic_cases(),{**spec,'min_observations':3})['overall']=='INCONCLUSIVE'


@pytest.mark.parametrize('value',['1e-999999999','1e999999999','NaN','Infinity',' 0.1','0.1 ','1_000','0x1','1000000000000.1'])
def test_qa_resource_bounded_decimal_thresholds(value):
    with pytest.raises(ValidationError):
        ComparisonThresholdSpec.model_validate({**qa_protocol()['thresholds'],'min_stress_return':value})


def test_qa_interrupt_retains_running_unknown_and_all_remaining_slots():
    snapshots=[]
    class Interrupted(Exception): pass
    def record(snapshot):
        snapshots.append(copy.deepcopy(snapshot))
        if any(s['status']=='RUNNING_UNKNOWN' for s in snapshot['slots']):
            raise Interrupted('independent deterministic interruption before arm starts')
    with pytest.raises(Interrupted):qa_run(on_progress=record)
    assert len(snapshots[0]['slots'])==35
    assert all(s['status']=='NOT_EXECUTED' for s in snapshots[0]['slots'])
    assert snapshots[-1]['slots'][0]['status']=='RUNNING_UNKNOWN'
    assert all(s['status']=='NOT_EXECUTED' for s in snapshots[-1]['slots'][1:])
    assert snapshots[-1]['complete'] is False


def test_qa_progress_endpoint_role_boundary():
    from apps.api.security import permitted
    path='/internal/jobs/job-independent/comparison-progress'
    assert permitted('research_worker','POST',path)
    for role in ('viewer','researcher','owner','evaluator'):
        assert not permitted(role,'POST',path)


def qa_progress_session(client, app):
    from test_comparison_research import prepare_comparison, claim
    from test_portfolio_research import ok
    _, body, _ = prepare_comparison(client, app)
    body['execution_stress'] = qa_protocol()
    manifest = ok(client, '/portfolio-comparisons', body)
    job = claim(client, app, manifest)
    initial = {'schema_version':'comparison-execution-progress-v1','complete':False,
        'slots':[{'case':case,'arm_id':arm,'status':'NOT_EXECUTED','arm':None,'error':None}
                 for case in CASES for arm in ARM_IDS]}
    return manifest, job, initial


def qa_send_progress(client, app, job, snapshot, *, role='research_worker', fence=None):
    from test_portfolio_research import post
    return post(client, '/internal/jobs/'+job['id']+'/comparison-progress',
        {'worker_id':'comparison-runner', 'fence':job['fence'] if fence is None else fence,
         'snapshot':snapshot}, app, role)


def test_qa_progress_idempotency_fence_and_monotone_facts(client, app):
    from apps.api.comparison_progress import read_progress
    manifest, job, initial = qa_progress_session(client, app)
    assert qa_send_progress(client,app,job,initial).status_code == 200
    replay = qa_send_progress(client,app,job,initial)
    assert replay.status_code == 200 and replay.json()['replayed'] is True
    assert qa_send_progress(client,app,job,initial,fence=job['fence']-1).status_code == 409
    running=copy.deepcopy(initial);running['slots'][0]['status']='RUNNING_UNKNOWN'
    assert qa_send_progress(client,app,job,running).status_code == 200
    rollback=qa_send_progress(client,app,job,initial)
    assert rollback.status_code == 409 and 'PROGRESS_REGRESSION' in rollback.text
    sessions=read_progress(app.state.var_dir,manifest['id'])['sessions']
    assert len(sessions)==1 and sessions[0]['sequence']==2
    assert sessions[0]['snapshot']==running
    assert sessions[0]['diagnostic_only'] is True
    assert sessions[0]['whole_experiment_reconstructed'] is False


@pytest.mark.parametrize('tamper',['historical_blob','historical_payload_hash'])
def test_qa_every_progress_snapshot_is_checked_not_only_latest(client, app, tamper):
    from apps.api.core import database
    from apps.api.comparison_progress import read_progress
    manifest,job,initial=qa_progress_session(client,app)
    assert qa_send_progress(client,app,job,initial).status_code==200
    running=copy.deepcopy(initial);running['slots'][0]['status']='RUNNING_UNKNOWN'
    assert qa_send_progress(client,app,job,running).status_code==200
    # This intentionally corrupts only this test's disposable local database.
    # Product update/delete triggers are removed solely to simulate disk tampering.
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER comparison_progress_update')
        if tamper=='historical_blob':
            import zlib
            c.execute('UPDATE comparison_execution_progress SET snapshot=? WHERE job_id=? AND sequence=1',
                (zlib.compress(b'{}'),job['id']))
        else:
            c.execute('UPDATE comparison_execution_progress SET payload_sha256=? WHERE job_id=? AND sequence=1',
                ('0'*64,job['id']))
    with pytest.raises(HTTPException) as caught:read_progress(app.state.var_dir,manifest['id'])
    assert caught.value.status_code==409
    assert caught.value.detail['code'] in {'COMPARISON_PROGRESS_INTEGRITY','COMPARISON_PROGRESS_CHAIN'}


def test_qa_progress_cancel_prevents_more_writes(client, app):
    from apps.api.comparison_progress import read_progress
    from test_portfolio_research import post
    manifest,job,initial=qa_progress_session(client,app)
    assert qa_send_progress(client,app,job,initial).status_code==200
    cancelled=post(client,'/jobs/'+job['id']+'/cancel',{},app,'owner')
    assert cancelled.status_code==200,cancelled.text
    running=copy.deepcopy(initial);running['slots'][0]['status']='RUNNING_UNKNOWN'
    rejected=qa_send_progress(client,app,job,running)
    assert rejected.status_code==409
    assert read_progress(app.state.var_dir,manifest['id'])['sessions'][0]['sequence']==1


def test_qa_readonly_publication_checkpoint_checks_cancel_without_writing(client, app):
    import time
    from apps.api.comparison_progress import readonly_checkpoint, read_progress
    from test_portfolio_research import post
    manifest,job,_=qa_progress_session(client,app)
    check=readonly_checkpoint(app.state.var_dir,job['payload'],job['id'],time.monotonic()+30)
    check()
    assert read_progress(app.state.var_dir,manifest['id'])['sessions']==[]
    assert post(client,'/jobs/'+job['id']+'/cancel',{},app,'owner').status_code==200
    with pytest.raises(HTTPException) as caught:check()
    assert caught.value.detail['code']=='COMPARISON_EXECUTION_CANCELLED'
    assert read_progress(app.state.var_dir,manifest['id'])['sessions']==[]


def test_qa_progress_http_permissions_and_request_fingerprint(client, app):
    from apps.api.comparison_progress import read_progress
    manifest,job,initial=qa_progress_session(client,app)
    path='/api/v1/internal/jobs/'+job['id']+'/comparison-progress'
    body={'worker_id':'comparison-runner','fence':job['fence'],'snapshot':initial}
    for role in ('owner','researcher','viewer','library_worker','evaluator'):
        denied=client.post(path,json=body,headers={
            'Authorization':'Bearer '+app.state.tokens[role],
            'Idempotency-Key':'independent-role-'+role})
        assert denied.status_code==403,denied.text
    assert read_progress(app.state.var_dir,manifest['id'])['sessions']==[]
    headers={'Authorization':'Bearer '+app.state.tokens['research_worker'],
             'Idempotency-Key':'independent-progress-stable-request'}
    first=client.post(path,json=body,headers=headers)
    assert first.status_code==200,first.text
    same=client.post(path,json=body,headers=headers)
    assert same.status_code==200 and same.json()==first.json()
    changed=copy.deepcopy(body)
    changed['snapshot']['slots'][0]['status']='RUNNING_UNKNOWN'
    conflict=client.post(path,json=changed,headers=headers)
    assert conflict.status_code==409 and 'IDEMPOTENCY_CONFLICT' in conflict.text
    assert read_progress(app.state.var_dir,manifest['id'])['sessions'][0]['sequence']==1


def test_qa_bootstrap_progress_loss_must_not_recreate_empty_history(client, app):
    from apps.api.core import database
    from apps.api.comparison_progress import init_db
    _,job,initial=qa_progress_session(client,app)
    assert qa_send_progress(client,app,job,initial).status_code==200
    with database(app.state.var_dir) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM comparison_execution_progress').fetchone()[0]==1
        # Simulate complete schema loss in this disposable fixture, including
        # triggers SQLite removes with their table. Never touch real history.
        c.execute('DROP TABLE comparison_execution_progress')
    with pytest.raises(ValueError):init_db(app.state.var_dir)
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT name FROM sqlite_master WHERE name='comparison_execution_progress'").fetchone() is None
