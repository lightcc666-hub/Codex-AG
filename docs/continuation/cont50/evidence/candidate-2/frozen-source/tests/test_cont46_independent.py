"""Independent adversarial campaign acceptance; synthetic engineering facts only.

These tests use actual plan/queue APIs. No economic success, blind research,
real-market observations or calibrated significance is inferred from passing.
"""
import copy

import pytest
from fastapi import HTTPException

from apps.api.core import after_commit, database, digest
from apps.api import research_campaign as campaign
from test_portfolio_research import ok, post
from test_walkforward_research import prepare_plan


def setup_campaign(client, app, *, count=2, logical_runs=4):
    old, plan_body, data, _ = prepare_plan(client, app)
    body = {
        'name': 'Independent shared family', 'question': 'Keep failed searches visible',
        'dataset_id': data['id'], 'horizon': 1,
        'members': [{'member_id': str(i), 'name': 'Fixed member ' + str(i),
                     'family': 'WALKFORWARD'} for i in range(count)],
        'budget': {'logical_runs': logical_runs, 'candidate_fits': 24,
                   'comparison_arms': 0, 'reproductions': 0},
    }
    preview = ok(client, '/research-campaigns/preview', body)
    registered = ok(client, '/research-campaigns',
                    {**body, 'expected_preview_sha256': preview['preview_sha256']})
    return old, plan_body, body, registered


def bind(client, plan_body, registered, index):
    body = copy.deepcopy(plan_body)
    body['name'] = 'Bound actual plan ' + str(index)
    body['campaign'] = {'campaign_id': registered['id'],
                        'campaign_sha256': registered['protocol']['sha256'],
                        'member_id': str(index)}
    return ok(client, '/walk-forward-plans', body)


def run(client, plan):
    return post(client, '/walk-forward-plans/' + plan['id'] + '/development-runs', {})


def detail(client, registered):
    response = client.get('/api/v1/research-campaigns/' + registered['id'])
    assert response.status_code == 200, response.text
    return response.json()


def snapshot(client, registered):
    response = client.get('/api/v1/research-campaigns/' + registered['id'] + '/bundle')
    assert response.status_code == 200, response.text
    return response.json()['snapshot']


def append_forged_event(value, request):
    events = value['events']
    event = {'owner_id': value['protocol']['owner_id'], 'sequence': len(events) + 1,
             'previous_sha256': events[-1]['sha256'] if events else value['protocol']['sha256'],
             'idempotency_key': 'independent-forged-' + str(len(events)),
             'request': request, 'recorded_at': '2026-10-15T00:00:00+00:00'}
    events.append({**event, 'sha256': digest(event)})


def verify_rehashed(value):
    # Intentionally repair every internal checksum and summary. Rejection must
    # come from semantic constraints, not an obsolete copied hash.
    value['summary'] = campaign._derive(value['protocol'], value['events'])
    return campaign.verify_snapshot(value, digest(value))


def test_old_entry_and_partial_binding_cannot_bypass_fixed_family(client, app):
    old, body, _, registered = setup_campaign(client, app)
    blocked = run(client, old)
    assert blocked.status_code == 409 and 'CAMPAIGN_BINDING_REQUIRED' in blocked.text
    renamed = copy.deepcopy(body); renamed['name'] = 'Try an unbound clone'
    blocked = post(client, '/walk-forward-plans', renamed)
    assert blocked.status_code == 409 and 'CAMPAIGN_BINDING_REQUIRED' in blocked.text
    first = bind(client, body, registered, 0)
    blocked = run(client, first)
    assert blocked.status_code == 409 and 'CAMPAIGN_MEMBERS_UNBOUND' in blocked.text
    assert detail(client, registered)['summary']['used']['logical_runs'] == 0
    second = bind(client, body, registered, 1)
    assert second['id'] != first['id']
    queued = run(client, first)
    assert queued.status_code == 202, queued.text
    summary = detail(client, registered)['summary']
    assert summary['hypothesis_count'] == 2 and summary['all_members_bound']
    assert summary['used']['logical_runs'] == 1
    assert summary['used']['candidate_fits'] == 4
    assert summary['completed_candidate_fits'] is None
    assert summary['historical_claim'] == 'POST_HOC_TRANSFER'


def test_scope_rename_new_question_and_member_changes_do_not_reset_budget(client, app):
    _, _, body, registered = setup_campaign(client, app)
    changed = copy.deepcopy(body)
    changed.update(name='Fresh title', question='Another story')
    changed['members'] = [{'member_id': 'new', 'name': 'Replacement', 'family': 'WALKFORWARD'}]
    preview = ok(client, '/research-campaigns/preview', changed)
    assert preview['existing_campaign_id'] == registered['id']
    response = post(client, '/research-campaigns',
                    {**changed, 'expected_preview_sha256': preview['preview_sha256']})
    assert response.status_code == 409 and 'CAMPAIGN_SCOPE_ALREADY_REGISTERED' in response.text


def test_cancelled_history_is_charged_not_relabelled_zero(client, app):
    old, body, data, _ = prepare_plan(client, app)
    job = run(client, old).json()
    ok(client, '/jobs/' + job['id'] + '/cancel', {})
    spec = {'name': 'After failure', 'question': 'Retain known prior execution',
            'dataset_id': data['id'], 'horizon': 1,
            'members': [{'member_id': 'a', 'name': 'A', 'family': 'WALKFORWARD'}],
            'budget': {'logical_runs': 2, 'candidate_fits': 8, 'comparison_arms': 0, 'reproductions': 0}}
    preview = ok(client, '/research-campaigns/preview', spec)
    assert preview['initial_usage']['logical_runs'] == 1
    assert preview['initial_usage']['candidate_fits'] == 4
    assert preview['legacy_attempts'][0]['status'] == 'CANCELLED'
    registered = ok(client, '/research-campaigns', {**spec, 'expected_preview_sha256': preview['preview_sha256']})
    assert registered['summary']['remaining']['logical_runs'] == 1
    assert registered['summary']['external_search_history'] == 'UNKNOWN'


def test_running_legacy_and_stale_preview_cannot_be_adopted_as_fresh(client, app):
    old, _, data, _ = prepare_plan(client, app)
    body = {'name': 'Race', 'question': 'Preview is not a lock', 'dataset_id': data['id'], 'horizon': 1,
            'members': [{'member_id': 'a', 'name': 'A', 'family': 'WALKFORWARD'}],
            'budget': {'logical_runs': 3, 'candidate_fits': 12, 'comparison_arms': 0, 'reproductions': 0}}
    preview = ok(client, '/research-campaigns/preview', body)
    job = run(client, old)
    assert job.status_code == 202, job.text
    stale = post(client, '/research-campaigns', {**body, 'expected_preview_sha256': preview['preview_sha256']})
    assert stale.status_code == 409 and 'CAMPAIGN_PREVIEW_CHANGED' in stale.text
    refreshed = ok(client, '/research-campaigns/preview', body)
    active = post(client, '/research-campaigns', {**body, 'expected_preview_sha256': refreshed['preview_sha256']})
    assert active.status_code == 409 and 'CAMPAIGN_LEGACY_ACTIVE' in active.text


@pytest.mark.parametrize('boundary', ['enqueue', 'after_reservation'])
def test_precommit_fault_rolls_back_job_run_access_and_reservation(client, app, monkeypatch, boundary):
    import apps.api.jobs as jobs
    _, body, _, registered = setup_campaign(client, app, count=1)
    plan = bind(client, body, registered, 0)
    with database(app.state.var_dir) as c:
        tables = ['jobs', 'walkforward_runs', 'research_access_events', 'research_governance_events']
        before = {t: c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0] for t in tables}
    original = campaign.commit_run

    def fail_after(*args, **kwargs):
        original(*args, **kwargs)
        raise HTTPException(503, 'independent injected post-reservation/precommit failure')

    def fail_enqueue(*args, **kwargs):
        raise HTTPException(503, 'independent injected enqueue failure')

    with monkeypatch.context() as patch:
        patch.setattr(jobs, 'enqueue', fail_enqueue) if boundary == 'enqueue' else patch.setattr(campaign, 'commit_run', fail_after)
        response = run(client, plan)
    assert response.status_code == 503, response.text
    with database(app.state.var_dir) as c:
        after = {t: c.execute('SELECT COUNT(*) FROM ' + t).fetchone()[0] for t in tables}
    assert after == before
    assert detail(client, registered)['summary']['used']['logical_runs'] == 0


def test_aftercommit_unknown_outcome_preserves_one_reservation(client, app, monkeypatch):
    _, body, _, registered = setup_campaign(client, app, count=1)
    plan = bind(client, body, registered, 0)
    original = campaign.commit_run

    def injected(c, var, token, job_id):
        result = original(c, var, token, job_id)
        def failure():
            raise HTTPException(503, 'independent injected commit receipt loss')
        after_commit(var, failure)
        return result

    with monkeypatch.context() as patch:
        patch.setattr(campaign, 'commit_run', injected)
        uncertain = run(client, plan)
    assert uncertain.status_code == 503, uncertain.text
    before = detail(client, registered)
    assert before['summary']['used']['logical_runs'] == 1
    first_job = before['summary']['members'][0]['attempts'][0]['job_id']
    retry = run(client, plan)
    assert retry.status_code == 202 and retry.json()['id'] == first_job
    assert detail(client, registered)['events'] == before['events']


def test_physical_lease_retry_and_cancel_keep_one_logical_charge(client, app, monkeypatch):
    from apps.api import queue_clock
    _, body, _, registered = setup_campaign(client, app, count=1)
    plan = bind(client, body, registered, 0)
    queued = run(client, plan).json()
    first = ok(client, '/internal/jobs/claim', {'worker_id': 'independent-a'}, app, 'research_worker')['job']
    assert first['id'] == queued['id'] and first['attempt'] == 1
    # Controlled lease-expiry input; real jobs.claim recovery/claim transactions
    # and campaign hooks execute unchanged, without wall-clock sleeps.
    def expired(c):
        return c.execute("SELECT * FROM jobs WHERE id=? AND status='RUNNING'", (queued['id'],)).fetchall()
    with monkeypatch.context() as patch:
        patch.setattr(queue_clock, 'expired_jobs', expired)
        second = ok(client, '/internal/jobs/claim', {'worker_id': 'independent-b'}, app, 'research_worker')['job']
    assert second['id'] == first['id'] and second['attempt'] == 2 and second['fence'] == first['fence'] + 1
    ok(client, '/jobs/' + second['id'] + '/cancel', {})
    requested = detail(client, registered)['summary']
    assert requested['members'][0]['attempts'][0]['status'] == 'CANCEL_REQUESTED'
    done = ok(client, '/internal/jobs/' + second['id'] + '/complete',
              {'worker_id': 'independent-b', 'fence': second['fence'], 'error': 'cancelled'}, app, 'research_worker')
    assert done['status'] == 'CANCELLED'
    summary = detail(client, registered)['summary']
    assert summary['physical_attempts_since_registration'] == 2
    assert summary['used']['logical_runs'] == 1 and summary['used']['candidate_fits'] == 4
    assert summary['members'][0]['attempts'][0]['status'] == 'CANCELLED'


def test_backup_restore_retains_budget_chain_without_claiming_current_authority(client, app, tmp_path):
    from apps.api.platform import create_backup, restore_backup
    _, body, _, registered = setup_campaign(client, app, count=1, logical_runs=1)
    plan = bind(client, body, registered, 0)
    job = run(client, plan).json()
    ok(client, '/jobs/' + job['id'] + '/cancel', {})
    original = snapshot(client, registered)
    backup = create_backup(app.state.var_dir)
    restored = tmp_path / 'independent-restored-campaign'
    restore_backup(app.state.var_dir / 'backups' / backup['id'], restored)
    with database(restored) as c:
        protocol, events = campaign._read(c, registered['id'])
    assert protocol == original['protocol'] and events == original['events']
    verified = campaign.verify_snapshot(original, digest(original))
    assert verified['summary']['remaining']['logical_runs'] == 0
    assert verified['current_authority_restored'] is False and verified['live_authorized'] is False


@pytest.mark.parametrize('mutation', ['unclaimed_success', 'skip_attempt', 'duplicate_primary', 'nonreport_object'])
def test_offline_rehashed_semantic_forgery_is_rejected(client, app, mutation):
    _, body, _, registered = setup_campaign(client, app, count=1)
    plan = bind(client, body, registered, 0)
    job = run(client, plan).json()
    value = snapshot(client, registered)
    if mutation in {'unclaimed_success', 'skip_attempt'}:
        append_forged_event(value, {'kind': 'STATE', 'job_id': job['id'], 'state': {
            'status': 'SUCCEEDED' if mutation == 'unclaimed_success' else 'RUNNING',
            'attempt': 0 if mutation == 'unclaimed_success' else 9,
            'fence': 0 if mutation == 'unclaimed_success' else 9, 'error': None}})
    elif mutation == 'duplicate_primary':
        reservation = copy.deepcopy(next(e['request'] for e in value['events'] if e['request']['kind'] == 'RESERVE'))
        reservation['job_id'] = 'job_independent_second_primary'
        reservation['token']['head_sha256'] = value['events'][-1]['sha256']
        append_forged_event(value, reservation)
    else:
        value['reports'] = [{'member_id': '0', 'job_id': job['id'],
                             'report': {key: plan[key] for key in ('id', 'kind', 'content_sha256', 'content')}}]
    with pytest.raises(HTTPException):
        verify_rehashed(value)


@pytest.mark.parametrize('role', ['viewer', 'researcher', 'research_worker'])
def test_nonowner_cannot_register_budget_or_forge_worker_campaign_events(client, app, role):
    _, _, body, registered = setup_campaign(client, app, count=1)
    before = detail(client, registered)
    preview = ok(client, '/research-campaigns/preview', body)
    blocked = post(client, '/research-campaigns',
                   {**body, 'expected_preview_sha256': preview['preview_sha256']}, app, role)
    assert blocked.status_code == 403, blocked.text
    forged = post(client, '/research-campaigns/' + registered['id'] + '/events',
                  {'kind': 'RESERVE', 'charge': {'logical_runs': 0}}, app, role)
    assert forged.status_code in {403, 404, 405}, forged.text
    assert detail(client, registered) == before


def test_global_stop_blocks_new_campaign_execution_without_hiding_history(client, app):
    _, body, _, registered = setup_campaign(client, app, count=1)
    plan = bind(client, body, registered, 0)
    before = snapshot(client, registered)
    ok(client, '/runtime-controls/stop', {'reason': 'Independent campaign STOP acceptance'})
    blocked = run(client, plan)
    assert blocked.status_code == 409, blocked.text
    assert detail(client, registered)['summary']['used']['logical_runs'] == 0
    after = snapshot(client, registered)
    assert after == before
    assert campaign.verify_snapshot(after, digest(after))['current_authority_restored'] is False
    assert client.get('/api/v1/runtime-controls').json()['stopped'] is True


def test_withdrawn_dataset_blocks_new_run_but_preserves_budget_and_offline_history(client, app):
    from apps.api.data import get_dataset_manifest
    _, body, spec, registered = setup_campaign(client, app, count=2)
    first = bind(client, body, registered, 0)
    second = bind(client, body, registered, 1)
    queued = run(client, first).json()
    ok(client, '/jobs/' + queued['id'] + '/cancel', {})
    before = snapshot(client, registered)
    meta = get_dataset_manifest(app.state.var_dir, spec['dataset_id'])
    ok(client, '/data/snapshots/' + spec['dataset_id'] + '/withdraw',
       {'expected_sha256': meta['sha256'], 'reason': 'Independent source eligibility withdrawal'})
    blocked = run(client, second)
    assert blocked.status_code == 409 and 'DATASET_REVOKED' in blocked.text
    current = detail(client, registered)
    assert current['reassessment']['current_eligibility'] == 'BLOCKED'
    assert current['summary']['used']['logical_runs'] == 1
    assert current['summary']['members'][0]['attempts'][0]['status'] == 'CANCELLED'
    after = snapshot(client, registered)
    assert before == after
    verified = campaign.verify_snapshot(after, digest(after))
    assert verified['current_authority_restored'] is False
    assert verified['decision'] == 'INCONCLUSIVE' and verified['live_authorized'] is False
