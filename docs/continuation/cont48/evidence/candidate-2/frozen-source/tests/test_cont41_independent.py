"""Independent CONT41 goldens: fixed small calendar, no production statistic oracle."""
from copy import deepcopy
from decimal import Decimal as D
import pytest
from apps.api.comparison_evaluation import registered_metrics
from apps.api.comparison_research import reproduction_checks, research_chain, execute_comparison
from test_comparison_research import prepare_comparison, claim, complete
from test_portfolio_research import ok

SPEC = dict(frequency='DAILY_SESSION', periods_per_year=3,
            annualization_method='GEOMETRIC_PERIOD_COUNT', volatility_scaling='SQRT_PERIODS', minimum_observations=3)


def arm(name, returns=('0.10', '-0.10', '0.00')):
    return {'arm_id': name, 'status': 'COMPLETED', 'metrics': {'evaluation': {
        'status': 'EXACT', 'strict_drawdown_eligible': True,
        'unit_nav_points': [{'date': day, 'daily_return': value} for day, value in
                            zip(('2024-01-05', '2024-01-08', '2024-01-09'), returns)]}}}


def pair():
    return [arm('candidate_none'), arm('universe_equal_weight_none', ('0', '0.10', '-0.10'))]


def test_three_session_golden_not_calendar_days_or_252():
    result = registered_metrics(pair(), SPEC)['candidate_none']
    m = result['metrics']
    assert D(m['annualized_return']['value']) == D('-0.01')
    assert D(m['sample_volatility']['value']) == D('0.1')
    assert abs(D(m['annualized_volatility']['value']) - D('0.03').sqrt()) < D('1e-27')
    # Active returns .1,-.2,.1: mean 0 and sample variance .03.
    assert D(m['active_return_mean']['value']) == 0
    assert abs(D(m['tracking_error']['value']) - D('0.03').sqrt()) < D('1e-27')
    assert D(m['information_ratio']['value']) == 0
    assert D(m['excess_return_difference']['value']) == 0
    assert D(m['excess_return_ratio']['value']) == 0
    assert result['decision'] == 'INCONCLUSIVE'
    assert result['market_index_information_ratio'] is None


@pytest.mark.parametrize('change,reason', [('none','NOT_REGISTERED'), ('approx','NONEXACT_LEDGER_EVALUATION'),
    ('eligibility','NONEXACT_LEDGER_EVALUATION'), ('short','INSUFFICIENT_SAMPLE'), ('failed','ARM_FAILED')])
def test_unknown_never_zero_or_default(change, reason):
    arms = pair(); spec = deepcopy(SPEC)
    if change == 'none': spec = None
    if change == 'approx': arms[0]['metrics']['evaluation']['status'] = 'APPROXIMATE'
    if change == 'eligibility': arms[0]['metrics']['evaluation']['strict_drawdown_eligible'] = False
    if change == 'short': spec['minimum_observations'] = 4
    if change == 'failed': arms[0]['status'] = 'FAILED'
    before = deepcopy(arms)
    item = registered_metrics(arms, spec)['candidate_none']
    assert all(v['value'] is None and v['reason'] == reason for v in item['metrics'].values())
    assert arms == before
    if spec is None: assert item['config'] is None and item['source']['metrics_spec_sha256'] is None


@pytest.mark.parametrize('failure', ['failed_with_residual', 'missing', 'approximate'])
def test_unusable_equal_weight_preserves_own_stats_only(failure):
    arms = pair()
    if failure == 'failed_with_residual': arms[1]['status'] = 'FAILED'
    if failure == 'missing': arms.pop()
    if failure == 'approximate': arms[1]['metrics']['evaluation']['status'] = 'APPROXIMATE'
    item = registered_metrics(arms, SPEC)['candidate_none']
    assert D(item['metrics']['annualized_return']['value']) == D('-.01')
    assert item['metrics']['information_ratio']['value'] is None
    assert item['metrics']['information_ratio']['reason'] == 'BENCHMARK_MISSING'
    assert item['source']['benchmark_points_sha256'] is None


def test_equal_count_wrong_session_axis_is_not_alignment():
    arms = pair(); arms[1]['metrics']['evaluation']['unit_nav_points'][0]['date'] = '2024-01-04'
    item = registered_metrics(arms, SPEC)['candidate_none']['metrics']
    assert item['annualized_return']['value'] is not None
    assert item['information_ratio']['reason'] == 'SESSION_AXES_DIFFER'
    assert item['excess_return_difference']['value'] is None


def test_zero_tracking_error_unknown_ir_even_positive_constant_active():
    arms = [arm('candidate_none', ('.01','.01','.01')), arm('universe_equal_weight_none', ('0','0','0'))]
    item = registered_metrics(arms, SPEC)['candidate_none']['metrics']
    assert D(item['active_return_mean']['value']) == D('.01')
    assert D(item['tracking_error']['value']) == 0
    assert item['information_ratio']['value'] is None
    assert item['information_ratio']['reason'] == 'ZERO_DENOMINATOR'


def test_missing_reproduction_inputs_are_not_equal_facts():
    report = {'arms': [{'arm_id': 'x', 'status': 'FAILED', 'report': None}], 'comparison': {}}
    checks = reproduction_checks(report, report)['x']
    assert set(checks) == {'ledger','unit_nav','spec','stats'}
    assert all(v['status'] == 'UNKNOWN' for v in checks.values())


def test_fixed_reference_index_does_not_invent_model_digest():
    manifest = {'id':'cmp','content_sha256':'c'*64,'content':{'target_bindings': {'dataset_id':'d'},
        'input_hashes': {'dataset_content':'d'*64,'target':'t'*64}, 'model_diagnostics':{'model_id':'m'},
        'config':{'target_id':'t'},'method_timing':{'blind_test':False}}}
    index = research_chain(manifest, {'id':'r','content_sha256':'r'*64})
    items = {v['kind']:v for v in index['items']}
    assert len(items) == 10 and not index['self_contained'] and not index['raw_data_exported']
    assert items['dataset_id']['sha256'] == 'd'*64
    assert items['model']['id'] == 'm' and items['model']['status'] == 'UNKNOWN'
    assert items['training_dataset_id']['sha256'] is None


def test_actual_publisher_rejects_forged_spec_hash_and_old_manifest_stays_unregistered(client, app):
    _, body, _ = prepare_comparison(client, app)
    old = ok(client, '/portfolio-comparisons', body)
    assert old['content']['config'].get('metrics') is None
    body['metrics'] = SPEC
    new = ok(client, '/portfolio-comparisons', body)
    assert new['content_sha256'] != old['content_sha256']
    job = claim(client, app, new)
    result = execute_comparison(job['payload'], app.state.var_dir)
    forged = deepcopy(result)
    forged['comparison']['metrics_by_arm']['candidate_none']['source']['metrics_spec_sha256'] = '0'*64
    assert complete(client, app, job, forged).status_code == 409
    assert complete(client, app, job, result).status_code == 200
    reread = client.get('/api/v1/portfolio-comparisons/'+old['id']).json()
    assert reread['content'] == old['content']


@pytest.mark.parametrize('flow', [500000, -500000])
def test_real_replayed_cashflow_does_not_become_registered_return(flow):
    from test_cont40_independent import three_sessions
    from apps.api.portfolio_evaluation import evaluate_portfolio
    report, _, _, flows = three_sessions(empty=True, external_flow=flow)
    evaluated = evaluate_portfolio(report, flow_version=flows)
    a = arm('candidate_none'); a['metrics']['evaluation'] = evaluated
    b = deepcopy(a); b['arm_id'] = 'universe_equal_weight_none'
    metrics = registered_metrics([a,b], SPEC)['candidate_none']['metrics']
    assert D(metrics['annualized_return']['value']) == 0
    assert D(metrics['sample_volatility']['value']) == 0
    assert metrics['information_ratio']['reason'] == 'ZERO_DENOMINATOR'
    assert report['metrics']['total_return'] == '999' # untrusted precomputed figure is ignored
