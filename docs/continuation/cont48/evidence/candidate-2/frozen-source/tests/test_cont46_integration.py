"""Cross-family real API integration and fixed paired-statistic goldens."""
import copy
from concurrent.futures import ThreadPoolExecutor
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.core import database
from apps.api.comparison_research import execute_comparison
from apps.api.research_campaign_statistics import _interval
from apps.api.comparison_evaluation import BootstrapSpec
from test_portfolio_research import ok, post
from test_comparison_research import prepare_comparison, claim, complete
from test_walkforward_research import prepare_plan


def comparison_campaign(client, app, count=1):
    old, body, data = prepare_comparison(client, app)
    horizon = old['content']['common_conditions']['label_definition']['horizon']
    proposal = {'name': 'Actual fixed model controls', 'question': 'Preserve all attempts and fixed hypotheses',
                'dataset_id': data['id'], 'horizon': horizon,
                'members': [{'member_id': str(i), 'name': 'Controls '+str(i), 'family': 'COMPARISON'} for i in range(count)],
                'budget': {'logical_runs': 2, 'candidate_fits': 0, 'comparison_arms': 10, 'reproductions': 1}}
    preview = ok(client, '/research-campaigns/preview', proposal)
    campaign = ok(client, '/research-campaigns', {**proposal, 'expected_preview_sha256': preview['preview_sha256']})
    plans = [ok(client, '/portfolio-comparisons', {**body, 'name': 'Bound controls '+str(i),
             'campaign': {'campaign_id': campaign['id'], 'campaign_sha256': campaign['protocol']['sha256'], 'member_id': str(i)}}) for i in range(count)]
    return campaign, plans, old, body


def test_actual_comparison_primary_reproduction_fixed_hypotheses_and_budget(client, app):
    campaign, plans, old, body = comparison_campaign(client, app)
    plan = plans[0]
    first = claim(client, app, plan)
    result = execute_comparison(first['payload'], app.state.var_dir)
    assert complete(client, app, first, result).json()['status'] == 'SUCCEEDED'
    replay = claim(client, app, plan, 'reproduce')
    again = execute_comparison(replay['payload'], app.state.var_dir)
    assert complete(client, app, replay, again).json()['status'] == 'SUCCEEDED'
    assert post(client, '/portfolio-comparisons/'+plan['id']+'/reproduce', {}).status_code == 409
    assert post(client, '/portfolio-comparisons/'+old['id']+'/runs', {}).status_code == 409
    value = client.get('/api/v1/research-campaigns/'+campaign['id']).json()
    assert value['summary']['used'] == {'logical_runs': 2, 'candidate_fits': 0, 'comparison_arms': 10, 'reproductions': 1}
    assert value['summary']['hypothesis_count'] == 3
    assert len(value['comparison']['rows']) == 3
    original_report = client.get('/api/v1/portfolio-comparisons/'+plan['id']+'/bundle').json()['report']
    # All diagnostics choose primary; reproduction never becomes a new hypothesis or best result.
    with database(app.state.var_dir) as c:
        primary_id = c.execute('SELECT report_id FROM comparison_reports WHERE job_id=?', (first['id'],)).fetchone()[0]
    assert all(row['report_id'] == primary_id for row in value['comparison']['rows'])
    assert original_report['id'] != primary_id
    bundle = client.get('/api/v1/research-campaigns/'+campaign['id']+'/bundle').json()
    checked = ok(client, '/research-campaigns/verify', bundle)
    assert checked['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    assert not checked['live_authorized']


def test_two_real_api_instances_compete_for_last_shared_slot(client, app):
    _, body, data, _ = prepare_plan(client, app)
    proposal = {'name': 'One slot across API instances', 'question': 'Only one transaction reserves',
                'dataset_id': data['id'], 'horizon': 1,
                'members': [{'member_id': str(i), 'name': 'Plan '+str(i), 'family': 'WALKFORWARD'} for i in range(2)],
                'budget': {'logical_runs': 1, 'candidate_fits': 4, 'comparison_arms': 0, 'reproductions': 0}}
    preview = ok(client, '/research-campaigns/preview', proposal)
    campaign = ok(client, '/research-campaigns', {**proposal, 'expected_preview_sha256': preview['preview_sha256']})
    plans = [ok(client, '/walk-forward-plans', {**body, 'name': 'Concurrent '+str(i),
              'campaign': {'campaign_id': campaign['id'], 'campaign_sha256': campaign['protocol']['sha256'], 'member_id': str(i)}}) for i in range(2)]
    other_app = create_app(app.state.var_dir)
    other = TestClient(other_app)
    other.headers['Authorization'] = 'Bearer '+other_app.state.tokens['owner']
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(post, who, '/walk-forward-plans/'+plan['id']+'/development-runs', {})
                       for who, plan in zip((client, other), plans)]
            results = [f.result(timeout=20) for f in futures]
        assert sorted(r.status_code for r in results) == [202, 409]
        assert 'CAMPAIGN_BUDGET_EXHAUSTED' in next(r.text for r in results if r.status_code == 409)
        value = client.get('/api/v1/research-campaigns/'+campaign['id']).json()
        assert value['summary']['used']['logical_runs'] == 1
    finally:
        other.close()


def test_paired_compound_return_and_no_p_value_golden():
    spec = BootstrapSpec(method='PAIRED_CIRCULAR_MOVING_BLOCK', block_length=2, repetitions=50, seed=7, confidence='0.95', minimum_sessions=20)
    values = [.1, -.1] + [0.] * 18
    result = _interval(values, [0.]*20, spec, 4, 'COMPOUND_RETURN_DIFFERENCE')
    assert abs(float(result['point_estimate']) + .01) < 1e-12
    paired = _interval(values, values, spec, 4, 'COMPOUND_RETURN_DIFFERENCE')
    assert float(paired['interval']['lower']) == float(paired['interval']['upper']) == 0
