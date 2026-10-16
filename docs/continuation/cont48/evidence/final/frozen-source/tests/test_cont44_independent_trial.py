"""Independent first-use transaction, retry and source-revocation boundaries."""
import uuid
import pytest
from fastapi import HTTPException
from apps.api.core import database
from apps.api.portfolio_research import read_object
from test_portfolio_research import ok,post


def proposal(client):
    body={'name':'QA isolated first use','cash_cny':'100000.00','max_holding_sessions':4}
    preview=ok(client,'/first-trial/preview',body)
    return {**body,'expected_preview_sha256':preview['preview_sha256']}


def counts(app):
    with database(app.state.var_dir) as c:
        return {kind:c.execute('SELECT COUNT(*) FROM portfolio_objects WHERE kind=?',(kind,)).fetchone()[0]
                for kind in ('wf_plan','first_trial','research_report_binding')}


@pytest.mark.parametrize('stage',['research_report_binding','first_trial'])
def test_plan_binding_trial_are_atomic_and_failed_preparation_reusable(client,app,monkeypatch,stage):
    import apps.api.first_trial as module
    payload=proposal(client);original=module.store_object
    def interrupted(var,kind,*args,**kwargs):
        if kind==stage:raise HTTPException(503,{'code':'QA_INJECTED_PREPARATION_FAILURE','message':'independent transaction fault'})
        return original(var,kind,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(module,'store_object',interrupted)
        failed=post(client,'/first-trial/register',payload)
    assert failed.status_code==503
    assert counts(app)=={'wf_plan':0,'first_trial':0,'research_report_binding':0}
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM portfolio_objects WHERE kind='policy'").fetchone()[0]>0
    value=ok(client,'/first-trial/register',payload)
    assert value['next_step']=='RUN_DEVELOPMENT'
    assert counts(app)=={'wf_plan':1,'first_trial':1,'research_report_binding':1}


def test_response_lost_client_recovers_via_status_and_same_key(client,app):
    payload=proposal(client);key=str(uuid.uuid4())
    # Deliberately discard the successful response, as a client with unknown outcome would.
    response=client.post('/api/v1/first-trial/register',json=payload,headers={'Idempotency-Key':key})
    assert response.status_code==201
    listing=client.get('/api/v1/first-trial/status').json()['trials'];assert len(listing)==1
    recovered=client.get('/api/v1/first-trial/'+listing[0]['id']).json()
    retry=client.post('/api/v1/first-trial/register',json=payload,headers={'Idempotency-Key':key})
    assert retry.status_code==201 and retry.json()['id']==recovered['id']
    assert counts(app)=={'wf_plan':1,'first_trial':1,'research_report_binding':1}
    assert recovered['job'] is None
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM research_access_events WHERE payload LIKE '%FINAL_ACCESS_RESERVED%'").fetchone()[0]==0


@pytest.mark.parametrize('role',['viewer','researcher'])
def test_owner_registration_cannot_be_bypassed_by_preview_or_known_trial(client,app,role):
    payload=proposal(client)
    before=counts(app)
    denied=post(client,'/first-trial/register',payload,app,role)
    assert denied.status_code==403 and counts(app)==before
    owned=ok(client,'/first-trial/register',payload)
    assert post(client,'/first-trial/register',payload,app,role).status_code==403
    assert owned['id'] in [v['id'] for v in client.get('/api/v1/first-trial/status').json()['trials']]


def test_stop_blocks_even_existing_preview_reuse_but_retains_history(client,app):
    payload=proposal(client);trial=ok(client,'/first-trial/register',payload)
    before=counts(app);ok(client,'/runtime-controls/stop',{'reason':'QA first-use stopped'})
    assert post(client,'/first-trial/register',payload).status_code==409
    assert counts(app)==before
    status=client.get('/api/v1/first-trial/status').json()
    assert status['stopped'] is True and status['live_enabled'] is False
    assert status['trials'][0]['id']==trial['id']


def test_changed_preview_rejected_before_preparation(client,app,monkeypatch):
    import apps.api.first_trial as module
    payload=proposal(client);original=module.preview_value
    def changed(body):return {**original(body),'preview_sha256':'f'*64}
    monkeypatch.setattr(module,'preview_value',changed)
    response=post(client,'/first-trial/register',payload)
    assert response.status_code==409 and response.json()['error']['code']=='FIRST_TRIAL_PREVIEW_CHANGED'
    assert counts(app)=={'wf_plan':0,'first_trial':0,'research_report_binding':0}


def test_withdrawn_trial_remains_history_but_cannot_offer_ready_execution(client,app):
    payload=proposal(client);trial=ok(client,'/first-trial/register',payload)
    from apps.api.data import get_dataset_manifest
    data=get_dataset_manifest(app.state.var_dir,trial['dataset_id'])
    ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'QA source withdrawn after first-use registration'})
    response=client.get('/api/v1/first-trial/'+trial['id'])
    assert response.status_code==200
    current=response.json()
    assert current['next_step']!='RUN_DEVELOPMENT'
    assert read_object(app.state.var_dir,trial['id'],'first_trial')['content']['plan_id']==trial['plan_id']
    assert post(client,'/walk-forward-plans/'+trial['plan_id']+'/development-runs',{}).status_code>=400


def test_pending_receipt_does_not_repeat_registration_and_history_recovers(client,app):
    from apps.api.core import digest
    payload=proposal(client);key=str(uuid.uuid4());scope=digest({'actor':'owner','key':key})
    response=client.post('/api/v1/first-trial/register',json=payload,headers={'Idempotency-Key':key})
    assert response.status_code==201
    # Explicit crash-window fixture: business commit exists but receipt is still pending.
    with database(app.state.var_dir) as c:c.execute('UPDATE api_idempotency SET status=0 WHERE scope=?',(scope,))
    replay=client.post('/api/v1/first-trial/register',json=payload,headers={'Idempotency-Key':key})
    assert replay.status_code==409 and replay.json()['error']['code']=='REQUEST_OUTCOME_UNKNOWN'
    trials=client.get('/api/v1/first-trial/status').json()['trials']
    assert len(trials)==1 and trials[0]['id']==response.json()['id']
    assert counts(app)=={'wf_plan':1,'first_trial':1,'research_report_binding':1}


def test_cancelled_development_remains_inspectable_and_does_not_restart(client,app):
    trial=ok(client,'/first-trial/register',proposal(client))
    job=ok(client,'/walk-forward-plans/'+trial['plan_id']+'/development-runs',{})
    assert client.get('/api/v1/first-trial/'+trial['id']).json()['next_step']=='WAIT_FOR_JOB'
    ok(client,'/jobs/'+job['id']+'/cancel',{})
    for _ in range(2):
        detail=client.get('/api/v1/first-trial/'+trial['id']).json()
        assert detail['next_step']=='INSPECT_FAILURE' and detail['job']['id']==job['id'] and detail['job']['status']=='CANCELLED'
        assert detail['report_ids']==[]
    with database(app.state.var_dir) as c:assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==1


def test_first_trial_seals_shared_calendar_without_blocking_own_development(client,app):
    from apps.api.data import demo_payload
    from test_walkforward_research import development
    # Different snapshot identity must not bypass the global holdout date boundary.
    demo=ok(client,'/datasets/demo',{})
    trial=ok(client,'/first-trial/register',proposal(client))
    assert demo['id']!=trial['dataset_id']
    plan=read_object(app.state.var_dir,trial['plan_id'],'wf_plan')
    end=plan['content']['config']['plan']['final_holdout']['end']
    assert max(str(r.date) for r in demo_payload().rows)>=end
    denied=client.get('/api/v1/datasets/'+demo['id']+'/rows')
    assert denied.status_code==409 and denied.json()['error']['code']=='SEALED_HOLDOUT_ACCESS'
    # This is actual training + publication through the existing worker API fixture,
    # not changing the access guard or interpreting a blocked raw read as success.
    development(client,app,plan)
    current=client.get('/api/v1/first-trial/'+trial['id']).json()
    assert current['job']['status']=='SUCCEEDED' and current['next_step']=='GENERATE_REPORT'
    again=client.get('/api/v1/datasets/'+demo['id']+'/rows')
    assert again.status_code==409 and again.json()['error']['code']=='SEALED_HOLDOUT_ACCESS'
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM research_access_events WHERE payload LIKE '%FINAL_ACCESS_RESERVED%'").fetchone()[0]==0
        assert c.execute("SELECT COUNT(*) FROM walkforward_runs WHERE phase='FINAL'").fetchone()[0]==0
