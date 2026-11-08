"""Logical archive budgets, using self-authored synthetic API fixtures only."""
import json
import os
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor

from apps.api import shadow_inputs as inputs, shadow_runtime as runtime
from apps.api.core import database
from tests.test_shadow_runtime import prepare_shadow, daily
from tests.test_portfolio_research import ok, post
from tests.test_shadow_frozen_session import managed
from tests import test_shadow_explicit_retry as retry


def capacity(client):
    response=client.get('/api/v1/shadow-input-capacity')
    assert response.status_code==200,response.text
    return response.json()


def test_creation_rejects_more_planned_sessions_than_real_binding_limit(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    plan={**f['config'],'input_capture':'FROZEN_V1','daily_schedule':{
        **f['config']['daily_schedule'],'start_date':f['dates'][0],
        'end_date':f['dates'][67],'max_sessions':68}}
    reply=post(client,'/shadow-strategies',plan)
    assert reply.status_code==409,reply.text
    assert reply.json()['error']['code']=='SHADOW_INPUT_PLAN_BINDINGS_BUDGET'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c,f['strategy']['id'])['active']==1
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(inputs.BINDINGS,)).fetchone()


def test_read_does_not_initialize_archive_or_treat_partial_schema_as_empty(client,app):
    value=capacity(client)
    assert value['archive_schema']=='ABSENT' and value['used_bindings']==0
    assert value['remaining_bindings']==64 and value['remaining_content_bytes']==16*1024*1024
    assert value['future_content_bytes'] is None and value['sixty_sessions_verified'] is False
    assert client.get('/api/v1/shadow-input-capacity',headers={'Authorization':'Bearer invalid'}).status_code==401
    for role in ('viewer','researcher'):
        assert client.get('/api/v1/shadow-input-capacity',headers={'Authorization':'Bearer '+app.state.tokens[role]}).json()==value
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(inputs.BLOBS,)).fetchone()
        c.execute(f'CREATE TABLE {inputs.BLOBS}(unrelated TEXT)')
    broken=client.get('/api/v1/shadow-input-capacity')
    assert broken.status_code==409 and broken.json()['error']['code']=='SHADOW_INPUT_SCHEMA'
    with database(app.state.var_dir) as c:
        assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',(inputs.BINDINGS,)).fetchone()


def test_shared_plan_race_replacement_waiting_and_inactive_history(client,app,monkeypatch,tmp_path):
    f=prepare_shadow(client,app,monkeypatch)
    monkeypatch.setattr(inputs,'MAX_BINDINGS',8) # exercise contention with small real fixtures
    frozen={**f['config'],'input_capture':'FROZEN_V1'}
    f['strategy']=ok(client,'/shadow-strategies',frozen)
    before=capacity(client);assert before['pending_first_attempts']==6 and before['unallocated_bindings']==2
    accounts=[ok(client,'/shadow-accounts',{'name':'self-authored synthetic shared budget','mode':'BACKFILL','initial_cash':'100000'}) for _ in range(2)]
    small={**frozen,'daily_schedule':{**frozen['daily_schedule'],'end_date':f['dates'][63]}}
    with ThreadPoolExecutor(max_workers=2) as pool:
        replies=list(pool.map(lambda a:post(client,'/shadow-strategies',{**small,'account_id':a['id']}),accounts))
    assert sorted(r.status_code for r in replies)==[201,409],[r.status_code for r in replies]
    assert capacity(client)['pending_first_attempts']==8
    # Replacement excludes only this account's old unconsumed plan.
    replacement={**frozen,'name':'shorter explicit synthetic plan','daily_schedule':{**frozen['daily_schedule'],'end_date':f['dates'][65]}}
    f['strategy']=ok(client,'/shadow-strategies',replacement)
    assert capacity(client)['pending_first_attempts']==6
    waiting=daily(client,f,62);assert waiting.status_code==200 and waiting.json()['status']=='WAITING_DATA'
    assert capacity(client)['pending_first_attempts']==6 and capacity(client)['used_bindings']==0
    ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':f['data']['id']})
    run=daily(client,f,62);assert run.status_code==200,run.text
    current=capacity(client);assert current['used_bindings']==1 and current['pending_first_attempts']==5
    assert daily(client,f,62).json()['id']==run.json()['id']
    assert capacity(client)==current
    with database(app.state.var_dir) as c:
        raw=c.execute(f'SELECT sum(length(content)) FROM {inputs.BLOBS}').fetchone()[0]
        bindings=c.execute(f'SELECT sum(length(envelope)) FROM {inputs.BINDINGS}').fetchone()[0]
    assert current['used_content_bytes']==raw+bindings==current['blob_content_bytes']+current['binding_content_bytes']
    # Legacy mode replacement releases only unused first attempts, never bytes.
    ok(client,'/shadow-strategies',{**f['config'],'name':'explicit legacy replacement'})
    after=capacity(client)
    assert after['used_content_bytes']==current['used_content_bytes'] and after['used_bindings']==1
    assert after['pending_first_attempts']==2 and after['unallocated_bindings']==5
    (tmp_path/'actual-capacity-response.json').write_text(json.dumps(after,ensure_ascii=False,indent=2))
    if os.environ.get('FROZEN_CAPACITY_FIXTURE'):
        with Path(os.environ['FROZEN_CAPACITY_FIXTURE']).open('x') as out:json.dump(after,out,ensure_ascii=False)


def test_actual_60_session_plan_reports_only_four_unallocated_attempts(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    plan={**f['config'],'input_capture':'FROZEN_V1','daily_schedule':{
        **f['config']['daily_schedule'],'start_date':f['dates'][0],
        'end_date':f['dates'][59],'max_sessions':120}}
    result=ok(client,'/shadow-strategies',plan)
    assert len(result['content']['scheduled_sessions'])==60
    value=capacity(client)
    assert value['used_bindings']==0 and value['pending_first_attempts']==60 and value['unallocated_bindings']==4
    assert value['future_content_bytes'] is None and not value['sixty_sessions_verified']
    # No daily execution or claim of valid economic/historical observation.
    with database(app.state.var_dir) as c:assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==0


def test_failed_attempt_retry_preserves_other_first_attempts_and_deduplicates_bytes(managed,monkeypatch,tmp_path):
    client,app,f=managed
    run,session=retry.fail_day(managed,monkeypatch,tmp_path)
    before=capacity(client)
    assert before['used_bindings']==1 and before['committed_runs']==0 and before['pending_first_attempts']==5
    preview=retry.preview(client,run);payload=retry.body(preview)
    with monkeypatch.context() as m:
        m.setattr(inputs,'MAX_BINDINGS',6)
        denied=post(client,'/shadow-runs/'+run+'/retry',payload)
        assert denied.status_code==409 and denied.json()['error']['code']=='SHADOW_INPUT_PLAN_BINDINGS_BUDGET',denied.text
        assert capacity(client)['used_bindings']==1
    assert session.state=='FAILURE_CHECKPOINTED'
    done=post(client,'/shadow-runs/'+run+'/retry',payload);assert done.status_code==200,done.text
    after=capacity(client)
    assert after['used_bindings']==2 and after['committed_runs']==1 and after['pending_first_attempts']==5
    assert after['blob_content_bytes']==before['blob_content_bytes']
    assert after['used_content_bytes']-before['used_content_bytes']==after['binding_content_bytes']-before['binding_content_bytes']


def test_existing_overcommitted_plans_are_reported_not_rewritten(client,app,monkeypatch):
    from tests.test_shadow_inputs import setup
    f=setup(client,app,monkeypatch)
    monkeypatch.setattr(inputs,'MAX_BINDINGS',5) # emulate an already overcommitted plan
    value=capacity(client)
    assert value['plan_binding_shortfall']==1 and value['pending_first_attempts']==6
    response=daily(client,f,62)
    assert response.status_code==409 and response.json()['error']['code']=='SHADOW_INPUT_PLAN_BINDINGS_BUDGET'
    with database(app.state.var_dir) as c:
        assert runtime.strategy(c,f['strategy']['id'])['active']==1
        assert c.execute(f'SELECT count(*) FROM {inputs.BINDINGS}').fetchone()[0]==0
        assert c.execute('SELECT count(*) FROM shadow_daily_runs').fetchone()[0]==0
