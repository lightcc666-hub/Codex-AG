"""Author checks for actual fixed-family shared-budget transactions and offline history."""
import copy
import json
import pytest
from test_portfolio_research import ok, post
from test_walkforward_research import prepare_plan, development
from apps.api.core import database, digest
from apps.api.research_campaign import verify_snapshot
from apps.api.research_campaign_statistics import nominal_interval


def setup_campaign(client, app, count=2, limit=1):
    legacy, plan_body, data, _ = prepare_plan(client, app)
    body = {'name': 'Shared synthetic research', 'question': 'Two frozen plans compete for one slot',
            'dataset_id': data['id'], 'horizon': 1,
            'members': [{'member_id': f'm{i}', 'name': f'Plan {i}', 'family': 'WALKFORWARD'} for i in range(count)],
            'budget': {'logical_runs': limit, 'candidate_fits': 4*limit, 'comparison_arms': 0, 'reproductions': 0}}
    preview = ok(client, '/research-campaigns/preview', body)
    campaign = ok(client, '/research-campaigns', {**body, 'expected_preview_sha256': preview['preview_sha256']})
    return campaign, plan_body, legacy, body


def bind(client, campaign, body, member_id):
    binding = {'campaign_id': campaign['id'], 'campaign_sha256': campaign['protocol']['sha256'], 'member_id': member_id}
    return ok(client, '/walk-forward-plans', {**body, 'name': member_id, 'campaign': binding})


def test_all_bound_before_run_and_shared_failed_cancelled_budget(client, app):
    campaign, body, legacy, _ = setup_campaign(client, app)
    a = bind(client, campaign, body, 'm0')
    assert post(client, '/walk-forward-plans/'+a['id']+'/development-runs', {}).status_code == 409
    b = bind(client, campaign, body, 'm1')
    job = ok(client, '/walk-forward-plans/'+a['id']+'/development-runs', {})
    same = ok(client, '/walk-forward-plans/'+a['id']+'/development-runs', {})
    assert same['id'] == job['id']
    ok(client, '/jobs/'+job['id']+'/cancel', {})
    blocked = post(client, '/walk-forward-plans/'+b['id']+'/development-runs', {})
    assert blocked.status_code == 409 and 'CAMPAIGN_BUDGET_EXHAUSTED' in blocked.text
    assert post(client, '/walk-forward-plans/'+legacy['id']+'/development-runs', {}).status_code == 409
    detail = client.get('/api/v1/research-campaigns/'+campaign['id']).json()
    assert detail['summary']['used']['candidate_fits'] == 4
    assert detail['summary']['members'][0]['attempts'][0]['status'] == 'CANCELLED'
    assert detail['summary']['hypothesis_count'] == 2
    assert len(detail['comparison']['rows']) == 2
    assert detail['comparison']['family_status'] == 'INCOMPLETE'


def test_no_name_reset_and_preview_change_and_member_replacement(client, app):
    campaign, body, _, input_body = setup_campaign(client, app, count=1)
    assert post(client, '/research-campaigns', {**input_body, 'name': 'renamed', 'expected_preview_sha256': '0'*64}).status_code == 409
    a = bind(client, campaign, body, 'm0')
    altered = {**body, 'name': 'different', 'campaign': a['content']['config']['campaign']}
    assert post(client, '/walk-forward-plans', altered).status_code == 409
    assert post(client, '/walk-forward-plans', body).status_code == 409


def test_enqueue_failure_rolls_back_budget_and_access(client, app, monkeypatch):
    campaign, body, _, _ = setup_campaign(client, app, count=1)
    plan = bind(client, campaign, body, 'm0')
    import apps.api.jobs as jobs
    original = jobs.enqueue
    def broken(*args, **kwargs):
        original(*args, **kwargs)
        raise RuntimeError('injected after enqueue before commit')
    with monkeypatch.context() as patch:
        patch.setattr(jobs, 'enqueue', broken)
        failed = post(client, '/walk-forward-plans/'+plan['id']+'/development-runs', {})
        assert failed.status_code == 500, failed.text
    detail = client.get('/api/v1/research-campaigns/'+campaign['id']).json()
    assert detail['summary']['used']['logical_runs'] == 0
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM walkforward_runs WHERE plan_id=?', (plan['id'],)).fetchone()[0] == 0
    assert post(client, '/walk-forward-plans/'+plan['id']+'/development-runs', {}).status_code == 202


def test_actual_development_report_offline_bundle_and_tamper(client, app):
    campaign, body, _, _ = setup_campaign(client, app, count=1)
    plan = bind(client, campaign, body, 'm0')
    report, result = development(client, app, plan)
    response = client.get('/api/v1/research-campaigns/'+campaign['id']+'/bundle')
    assert response.status_code == 200, response.text
    bundle = response.json(); verified = verify_snapshot(bundle['snapshot'], bundle['expected_sha256'])
    assert verified['status'] == 'VERIFIED_HISTORICAL_ACCOUNTING'
    assert verified['summary']['physical_attempts_since_registration'] == 1
    assert bundle['snapshot']['reports'][0]['report']['id'] == report['id']
    assert bundle['snapshot']['comparison']['rows'][0]['status'] == 'INSUFFICIENT_SAMPLE'
    for mutation in ('remove', 'wrong_plan', 'wrong_kind', 'drop_fold', 'duplicate_fold', 'drop_prediction'):
        value = copy.deepcopy(bundle['snapshot'])
        if mutation == 'remove': value['reports'] = []
        else:
            obj = value['reports'][0]['report']
            if mutation == 'wrong_plan': obj['content']['plan_id'] = 'other'
            elif mutation == 'wrong_kind': obj['kind'] = 'comparison_report'
            elif mutation == 'drop_fold': obj['content']['folds'].pop()
            elif mutation == 'duplicate_fold': obj['content']['folds'][1] = copy.deepcopy(obj['content']['folds'][0])
            else: obj['content']['folds'][0]['predictions'].pop()
            obj['content_sha256'] = digest(obj['content']); obj['id'] = 'pf_'+obj['kind']+'_'+obj['content_sha256'][:24]
        from apps.api.research_campaign_statistics import evaluate
        value['comparison'] = evaluate(value['protocol'], value['summary'], value['reports'])
        from fastapi import HTTPException
        with pytest.raises(HTTPException): verify_snapshot(value, digest(value))


def test_historical_completed_attempt_cost_and_active_registration(client, app):
    plan, body, data, _ = prepare_plan(client, app)
    queued = ok(client, '/walk-forward-plans/'+plan['id']+'/development-runs', {})
    spec = {'name': 'History', 'question': 'Do not refund old failed work', 'dataset_id': data['id'], 'horizon': 1,
            'members': [{'member_id': 'new', 'name': 'new', 'family': 'WALKFORWARD'}],
            'budget': {'logical_runs': 2, 'candidate_fits': 8, 'comparison_arms': 0, 'reproductions': 0}}
    preview = ok(client, '/research-campaigns/preview', spec)
    blocked = post(client, '/research-campaigns', {**spec, 'expected_preview_sha256': preview['preview_sha256']})
    assert blocked.status_code == 409 and 'CAMPAIGN_LEGACY_ACTIVE' in blocked.text
    ok(client, '/jobs/'+queued['id']+'/cancel', {})
    stale = post(client, '/research-campaigns', {**spec, 'expected_preview_sha256': preview['preview_sha256']})
    assert stale.status_code == 409 and 'CAMPAIGN_PREVIEW_CHANGED' in stale.text
    preview = ok(client, '/research-campaigns/preview', spec)
    campaign = ok(client, '/research-campaigns', {**spec, 'expected_preview_sha256': preview['preview_sha256']})
    assert campaign['summary']['used']['logical_runs'] == 1
    assert campaign['summary']['used']['candidate_fits'] == 4
    assert campaign['summary']['external_search_history'] == 'UNKNOWN'


def test_nominal_fixed_four_denominator_golden():
    interval = nominal_interval(list(range(-4, 5)), 4)
    assert float(interval['lower']) == pytest.approx(-3.95)
    assert float(interval['upper']) == pytest.approx(3.95)


def test_comparison_actual_primary_and_reproduce_keep_fixed_three(client, app):
    from test_comparison_research import prepare_comparison, claim, complete
    from apps.api.comparison_research import execute_comparison
    legacy, body, data = prepare_comparison(client, app)
    horizon = legacy['content']['common_conditions']['label_definition']['horizon']
    spec = {'name': 'Five arms', 'question': 'Three fixed candidate versus equal weight hypotheses',
            'dataset_id': data['id'], 'horizon': horizon,
            'members': [{'member_id': 'cmp', 'name': 'Five arms', 'family': 'COMPARISON'}],
            'budget': {'logical_runs': 2, 'candidate_fits': 0, 'comparison_arms': 10, 'reproductions': 1}}
    preview = ok(client, '/research-campaigns/preview', spec)
    campaign = ok(client, '/research-campaigns', {**spec, 'expected_preview_sha256': preview['preview_sha256']})
    body = {**body, 'campaign': {'campaign_id': campaign['id'], 'campaign_sha256': campaign['protocol']['sha256'], 'member_id': 'cmp'}}
    manifest = ok(client, '/portfolio-comparisons', body)
    primary_report = None
    for suffix in ('runs', 'reproduce'):
        job = claim(client, app, manifest, suffix)
        result = execute_comparison(job['payload'], app.state.var_dir)
        response = complete(client, app, job, result)
        assert response.status_code == 200, response.text
        if suffix == 'runs': primary_report = client.get('/api/v1/portfolio-comparisons/'+manifest['id']+'/report').json()['id']
    bundle = client.get('/api/v1/research-campaigns/'+campaign['id']+'/bundle').json()
    verified = verify_snapshot(bundle['snapshot'], bundle['expected_sha256'])
    assert verified['summary']['used'] == {'logical_runs': 2, 'candidate_fits': 0, 'comparison_arms': 10, 'reproductions': 1}
    assert verified['summary']['hypothesis_count'] == 3
    assert len(bundle['snapshot']['comparison']['rows']) == 3
    assert all(row['report_id'] == primary_report for row in bundle['snapshot']['comparison']['rows'])

    for mutation in ('drop_arm', 'duplicate_arm'):
        value = copy.deepcopy(bundle['snapshot'])
        obj = value['reports'][0]['report']
        if mutation == 'drop_arm': obj['content']['arms'].pop()
        else: obj['content']['arms'][1] = copy.deepcopy(obj['content']['arms'][0])
        obj['content_sha256'] = digest(obj['content'])
        obj['id'] = 'pf_' + obj['kind'] + '_' + obj['content_sha256'][:24]
        from apps.api.research_campaign_statistics import evaluate
        value['comparison'] = evaluate(value['protocol'], value['summary'], value['reports'])
        from fastapi import HTTPException
        with pytest.raises(HTTPException): verify_snapshot(value, digest(value))


def test_detail_uses_one_atomic_historical_snapshot(client, app, monkeypatch):
    from apps.api import research_campaign as module
    campaign, body, _, _ = setup_campaign(client, app, count=1)
    plan = bind(client, campaign, body, 'm0')
    job = ok(client, '/walk-forward-plans/'+plan['id']+'/development-runs', {})
    original = module._snapshot
    def interleaved(var, identifier):
        with database(var) as c:
            c.execute("UPDATE jobs SET status='CANCELLED' WHERE id=?", (job['id'],))
            module.record_job_state(c, var, job['id'])
        return original(var, identifier)
    monkeypatch.setattr(module, '_snapshot', interleaved)
    detail = client.get('/api/v1/research-campaigns/'+campaign['id']).json()
    assert detail['events'][-1]['request']['kind'] == 'STATE'
    assert detail['events'][-1]['sha256'] == detail['summary']['event_head_sha256']
    assert detail['summary']['members'][0]['attempts'][0]['status'] == 'CANCELLED'
