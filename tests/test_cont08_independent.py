from tests.queue_clock_fixtures import expire_lease
"""Independent offline budget conservation and immutable configuration checks."""
import uuid
from concurrent.futures import ThreadPoolExecutor
import pytest


def write(client,path,body,method='post',key=None):
    return getattr(client,method)('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid.uuid4())})


def balance(client,category='experiment'):
    return next(x for x in client.get('/api/v1/budgets').json()['items'] if x['category']==category)


def test_concurrent_reservations_share_one_balance_and_never_oversubscribe(client):
    assert write(client,'/budgets',{'category':'experiment','limit':'10.00'},'put').status_code==200
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses=list(pool.map(lambda _:write(client,'/budget-reservations',{'category':'experiment','estimate':'7.00'}),range(2)))
    assert sorted(x.status_code for x in responses)==[201,409],[x.text for x in responses]
    actual=balance(client);assert actual['reserved']=='7.00' and actual['spent']=='0.00' and actual['available']=='3.00'


def test_unknown_cost_and_over_estimate_never_release_or_zero_obligation(client):
    assert write(client,'/budgets',{'category':'experiment','limit':'10.00'},'put').status_code==200
    reservation=write(client,'/budget-reservations',{'category':'experiment','estimate':'7.00'}).json()
    path='/budget-reservations/'+reservation['id']+'/settle'
    unknown=write(client,path,{'actual':None});assert unknown.status_code==200 and unknown.json()['actual'] is None
    too_high=write(client,path,{'actual':'7.01'});assert too_high.status_code==409,too_high.text
    actual=balance(client);assert actual['reserved']=='7.00' and actual['spent']=='0.00' and actual['available']=='3.00'
    current=actual['version']; lowered=write(client,'/budgets',{'category':'experiment','limit':'6.99','expected_version':current},'put')
    assert lowered.status_code==409 and balance(client)['limit']=='10.00'


def test_concurrent_identical_settlement_charges_once_and_conflict_cannot_rewrite(client):
    assert write(client,'/budgets',{'category':'experiment','limit':'10.00'},'put').status_code==200
    reservation=write(client,'/budget-reservations',{'category':'experiment','estimate':'7.00'}).json();path='/budget-reservations/'+reservation['id']+'/settle'
    with ThreadPoolExecutor(max_workers=2) as pool:responses=list(pool.map(lambda _:write(client,path,{'actual':'4.25'}),range(2)))
    assert all(x.status_code==200 for x in responses),[x.text for x in responses]
    actual=balance(client);assert actual['spent']=='4.25' and actual['reserved']=='0.00' and actual['available']=='5.75'
    assert write(client,path,{'actual':'0.00'}).status_code==409
    assert balance(client)['spent']=='4.25'


@pytest.mark.parametrize('role',['researcher','research_worker','library_worker'])
def test_agent_roles_cannot_raise_budget_or_release_unknown_obligations(client,app,role):
    assert write(client,'/budgets',{'category':'experiment','limit':'10.00'},'put').status_code==200
    reservation=write(client,'/budget-reservations',{'category':'experiment','estimate':'7.00'}).json()
    current=balance(client)['version'];client.headers['Authorization']='Bearer '+app.state.tokens[role]
    assert write(client,'/budgets',{'category':'experiment','limit':'999.00','expected_version':current},'put').status_code==403
    assert write(client,'/budget-reservations/'+reservation['id']+'/settle',{'actual':'0.00'}).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    assert balance(client)['reserved']=='7.00' and balance(client)['limit']=='10.00'


def test_translation_selection_references_published_parse_without_copying_original_text(client,app,monkeypatch):
    import json
    from apps.api import document_jobs as docs
    from apps.api.core import database
    from tests.test_document_jobs import parsed_source
    content='Independent published source paragraph 141421 must not duplicate in task SQL.'
    _,parsed=parsed_source(client,content=content)
    fixture=docs.TranslatorConfig(enabled=True,model='offline-selection-fixture',input_cost_per_million='1',output_cost_per_million='2')
    monkeypatch.setattr(docs,'translator_config',lambda:fixture)
    monkeypatch.setattr(docs,'validate_translator',lambda config:None)
    assert write(client,'/budgets',{'category':'translation','limit':'1.00'},'put').status_code==200
    queued=write(client,'/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20'})
    assert queued.status_code==202,queued.text
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        rows=list(conn.execute("SELECT data FROM document_task WHERE kind='document_translate'"))
    assert len(rows)==1
    stored=json.loads(rows[0][0]);assert 'segments' not in stored
    assert content not in rows[0][0]
    assert docs.translation_selection(app.state.var_dir,stored)[0]['original']==content
    from copy import deepcopy
    from fastapi import HTTPException
    corrupt=deepcopy(stored);corrupt['segment_selection']['parse_result_sha256']='0'*64
    with pytest.raises(HTTPException) as error:docs.translation_selection(app.state.var_dir,corrupt)
    assert error.value.status_code==409
    # This is queue/selection-only: no translator transport or paid provider call.


def model_raw():
    return {'factors':'momentum,volatility','lookback':'5','horizon':'1','candidate_alphas':'0.1,1,10','max_rows':'1000','max_seconds':'10'}


def publish_model_config(client,raw=None,base=None):
    body={'name':'Independent model parameters','raw_input':raw or model_raw()}
    if base is not None:body['base_version_id']=base
    draft=write(client,'/model-configs/drafts',body);assert draft.status_code==201,draft.text
    path='/model-configs/drafts/'+draft.json()['id'];preview=client.get('/api/v1'+path+'/preview').json()
    version=write(client,path+'/publish',{'expected_version':preview['draft']['version'],'preview_sha256':preview['preview_sha256']})
    assert version.status_code==201,version.text
    return version.json()


def test_model_published_snapshot_does_not_follow_new_defaults_and_rejects_conflicting_inline(client,app):
    from apps.api.models import training_limits
    old=publish_model_config(client);dataset=write(client,'/datasets/demo',{}).json()
    response=write(client,'/model-experiments',{'name':'Pinned prior configuration','dataset_id':dataset['id'],'configuration_version_id':old['id']})
    assert response.status_code==201,response.text
    first=response.json();snapshot=first['configuration_snapshot']
    assert snapshot['version_id']==old['id'] and snapshot['raw_input']==old['raw_input']
    assert snapshot['effective_parameters']==old['parsed']
    limits=training_limits(first);assert limits['max_rows']==1000 and limits['max_seconds']==10
    changed=model_raw();changed.update(max_rows='500',candidate_alphas='1,10')
    new=publish_model_config(client,changed,old['id'])
    after=client.get('/api/v1/model-experiments/'+first['id']).json()
    assert after['configuration_snapshot']==snapshot and after['configuration_snapshot_sha256']==first['configuration_snapshot_sha256']
    assert training_limits(after)==limits
    conflict=write(client,'/model-experiments',{'name':'Conflicting inline limit','dataset_id':dataset['id'],'configuration_version_id':old['id'],'max_rows':500})
    assert conflict.status_code==409,conflict.text
    fresh=write(client,'/model-experiments',{'name':'Explicit new configuration','dataset_id':dataset['id'],'configuration_version_id':new['id']})
    assert fresh.status_code==201 and fresh.json()['configuration_snapshot']['effective_parameters']['max_rows']==500
    assert client.get('/api/v1/model-configs/versions/'+old['id']).json()==old


@pytest.mark.parametrize('field,value',[('factors','momentum,momentum'),('candidate_alphas','NaN'),('lookback',''),('horizon','0'),('max_rows','20001'),('max_seconds','31')])
def test_model_configuration_invalid_inputs_do_not_create_draft(client,field,value):
    raw=model_raw();raw[field]=value
    response=write(client,'/model-configs/drafts',{'name':'Invalid model fixture','raw_input':raw})
    assert response.status_code==422,response.text
    assert client.get('/api/v1/model-configs/drafts').json()['items']==[]


def budget_draft(client,limit='10.00',base=None):
    body={'name':'Independent money policy','kind':'money','category':'experiment','raw_input':{'limit':limit,'soft_threshold_percent':'80'}}
    if base:body['base_version_id']=base
    r=write(client,'/budgets/drafts',body);assert r.status_code==201,r.text
    return r.json()


def budget_preview(client,draft):
    r=client.get('/api/v1/budgets/drafts/'+draft['id']+'/preview');assert r.status_code==200,r.text
    return r.json()


def budget_publish(client,draft,preview=None):
    p=preview or budget_preview(client,draft)
    return write(client,'/budgets/drafts/'+draft['id']+'/publish',{'expected_version':p['draft']['version'],'expected_effective_version':p['effective_version'],'preview_sha256':p['preview_sha256']})


def test_budget_publish_rechecks_reservations_added_after_preview(client):
    first=budget_publish(client,budget_draft(client));assert first.status_code==201,first.text
    lower=budget_draft(client,'5.00');before=budget_preview(client,lower)
    reservation=write(client,'/budget-reservations',{'category':'experiment','estimate':'7.00'});assert reservation.status_code==201
    rejected=budget_publish(client,lower,before);assert rejected.status_code==409,rejected.text
    fresh_rejected=budget_publish(client,lower);assert fresh_rejected.status_code==409,fresh_rejected.text
    assert balance(client)['limit']=='10.00' and balance(client)['reserved']=='7.00'


def test_budget_rollback_new_version_preserves_spent_and_pending_obligations(client):
    first=budget_publish(client,budget_draft(client));assert first.status_code==201,first.text
    reservation=write(client,'/budget-reservations',{'category':'experiment','estimate':'4.00'}).json()
    assert write(client,'/budget-reservations/'+reservation['id']+'/settle',{'actual':'3.25'}).status_code==200
    assert write(client,'/budget-reservations',{'category':'experiment','estimate':'2.00'}).status_code==201
    second=budget_publish(client,budget_draft(client,'20.00',first.json()['id']));assert second.status_code==201,second.text
    rolled=budget_publish(client,budget_draft(client,'10.00',first.json()['id']));assert rolled.status_code==201,rolled.text
    assert rolled.json()['id'] not in {first.json()['id'],second.json()['id']}
    current=balance(client);assert current['spent']=='3.25' and current['reserved']=='2.00' and current['available']=='4.75'
    assert client.get('/api/v1/budgets/versions/'+first.json()['id']).json()==first.json()


def test_budget_unknown_schema_with_consistent_hash_cannot_be_effective(client,app):
    import json
    from apps.api.core import database,digest
    version=budget_publish(client,budget_draft(client));assert version.status_code==201,version.text
    with database(app.state.var_dir) as conn:
        conn.execute('DROP TRIGGER budget_policy_versions_no_update')
        value=dict(version.json());value.pop('sha256');value['schema_version']='unsupported-budget-v999'
        conn.execute('UPDATE budget_policy_versions SET payload=?,sha256=? WHERE id=?',(json.dumps(value),digest(value),value['id']))
    blocked=write(client,'/budget-reservations',{'category':'experiment','estimate':'1.00'})
    assert blocked.status_code==409,blocked.text
    assert client.get('/api/v1/budgets').status_code==409
    with database(app.state.var_dir) as conn:
        assert conn.execute("SELECT reserved_cents FROM budgets WHERE category='experiment'").fetchone()[0]==0


def training_policy(client,attempts='2',concurrent='1'):
    r=write(client,'/budgets/drafts',{'name':'Independent resource ceiling','kind':'training_resources','raw_input':{'max_total_attempts':attempts,'max_concurrent':concurrent,'max_rows':'20000','max_seconds':'30','max_candidates':'8'}})
    assert r.status_code==201,r.text
    published=budget_publish(client,r.json());assert published.status_code==201,published.text
    return published.json()


def new_model(client,name):
    dataset=write(client,'/datasets/demo',{}).json()
    response=write(client,'/model-experiments',{'name':name,'dataset_id':dataset['id']});assert response.status_code==201,response.text
    return response.json()


def test_split_model_jobs_cannot_exceed_project_reservation_and_unstarted_cancel_releases(client,app):
    training_policy(client)
    first=new_model(client,'one');second=new_model(client,'two')
    a=write(client,'/model-experiments/'+first['id']+'/runs',{});assert a.status_code==202,a.text
    blocked=write(client,'/model-experiments/'+second['id']+'/runs',{});assert blocked.status_code==409,blocked.text
    jid=a.json()['job_id'] if 'job_id' in a.json() else a.json()['id']
    cancel=write(client,'/jobs/'+jid+'/cancel',{});assert cancel.status_code==200 and cancel.json()['status']=='CANCELLED',cancel.text
    next_run=write(client,'/model-experiments/'+second['id']+'/runs',{});assert next_run.status_code==202,next_run.text
    usage=client.get('/api/v1/budgets/training').json()['usage'];assert usage['attempts_used']==0 and usage['active_reserved']==1


@pytest.mark.parametrize('cancel_requested',[False,True])
def test_expired_model_attempt_retains_unknown_resource_and_rejects_retry(client,app,cancel_requested):
    from apps.api.core import database
    training_policy(client)
    model=new_model(client,'unknown-oldworker');response=write(client,'/model-experiments/'+model['id']+'/runs',{});assert response.status_code==202,response.text
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    job=write(client,'/internal/jobs/claim',{'worker_id':'independent-resource-worker'}).json()['job'];assert job['kind']=='model_train'
    if cancel_requested:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        cancellation=write(client,'/jobs/'+job['id']+'/cancel',{});assert cancellation.status_code==200 and cancellation.json()['status']=='CANCEL_REQUESTED'
        client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    with database(app.state.var_dir) as conn:expire_lease(conn,job['id'])
    again=write(client,'/internal/jobs/claim',{'worker_id':'new-worker'});assert again.status_code==200 and again.json()['job'] is None,again.text
    with database(app.state.var_dir) as conn:
        budget=conn.execute('SELECT status FROM training_reservations WHERE job_id=?',(job['id'],)).fetchone()[0];assert budget=='OUTCOME_UNKNOWN'
        row=conn.execute('SELECT status,attempt FROM jobs WHERE id=?',(job['id'],)).fetchone();assert row['status']=='FAILED' and row['attempt']==1
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    second=new_model(client,'cannot-bypass-unknown')
    assert write(client,'/model-experiments/'+second['id']+'/runs',{}).status_code==409
    assert client.get('/api/v1/budgets/training').json()['usage']['active_reserved']==1


def test_old_queued_model_without_resource_reservation_cannot_start(client,app):
    from apps.api.core import database
    import json
    from apps.api.core import now,uid
    model=new_model(client,'legacy-no-reservation');jid=uid('job');stamp=now()
    # Seed the old queue schema directly: do not weaken new no-delete protections.
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(jid,'model_train',json.dumps({'experiment_id':model['id']}),'QUEUED',stamp,stamp))
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    response=write(client,'/internal/jobs/claim',{'worker_id':'cannot-start-unbudgeted'})
    # CONT09 isolates an unbudgeted legacy queue item instead of blocking all claims.
    assert response.status_code==200 and response.json()['job'] is None,response.text
    with database(app.state.var_dir) as conn:
        row=conn.execute('SELECT status,attempt,error FROM jobs WHERE id=?',(jid,)).fetchone();assert row['status']=='BUDGET_BLOCKED' and row['attempt']==0 and row['error']


def test_legacy_translation_selection_migration_preserves_job_and_unknown_fee(client,app,monkeypatch):
    import json
    from apps.api import document_jobs as docs
    from apps.api.core import database
    from apps.api.platform import create_backup
    from apps.api.artifact_migrations import migrate_artifacts,migration_status,rollback_artifact_migration
    from tests.test_document_jobs import parsed_source
    content='Legacy selection original 173205, conservative fee remains unknown.'
    _,parsed=parsed_source(client,content=content)
    fixture=docs.TranslatorConfig(enabled=True,model='offline-selection-migration',input_cost_per_million='1',output_cost_per_million='2')
    monkeypatch.setattr(docs,'translator_config',lambda:fixture);monkeypatch.setattr(docs,'validate_translator',lambda config:None)
    assert write(client,'/budgets',{'category':'translation','limit':'1.00'},'put').status_code==200
    queued=write(client,'/document-jobs/translate',{'parse_id':parsed['id'],'max_cost':'0.20'});assert queued.status_code==202,queued.text
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        row=conn.execute("SELECT id,job_id,data FROM document_task WHERE kind='document_translate'").fetchone()
        original=json.loads(row['data']);original['segments']=docs.translation_selection(app.state.var_dir,original);original.pop('segment_selection')
        legacy=json.dumps(original,ensure_ascii=False);task_id=row['id'];job_id=row['job_id'];reservation_id=original['budget_reservation_id']
        conn.execute('UPDATE document_task SET data=? WHERE id=?',(legacy,task_id))
    backup=create_backup(app.state.var_dir);report=migrate_artifacts(app.state.var_dir,backup_id=backup['id']);assert not report['failed'],report
    record=next(x for x in migration_status(app.state.var_dir)['items'] if x['owner_kind']=='document_selection' and x['owner_id']==task_id)
    assert record['publication_id'] is None
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        migrated=json.loads(conn.execute('SELECT data FROM document_task WHERE id=?',(task_id,)).fetchone()[0])
    assert 'segments' not in migrated and migrated['budget_reservation_id']==reservation_id and migrated['job_id']==job_id
    assert docs.translation_selection(app.state.var_dir,migrated)==original['segments']
    with database(app.state.var_dir) as conn:
        reservation=dict(conn.execute('SELECT * FROM budget_reservations WHERE id=?',(reservation_id,)).fetchone())
        assert reservation['actual_cents'] is None and reservation['status']=='RESERVED' and reservation['estimate_cents']==20
        assert conn.execute('SELECT status FROM jobs WHERE id=?',(job_id,)).fetchone()[0]=='QUEUED'
    assert rollback_artifact_migration(app.state.var_dir,record['id'])['status']=='ROLLED_BACK'
    with database(app.state.var_dir,'research_catalog.sqlite') as conn:
        assert conn.execute('SELECT data FROM document_task WHERE id=?',(task_id,)).fetchone()[0]==legacy
    forward=migrate_artifacts(app.state.var_dir,backup_id=backup['id']);assert not forward['failed'] and forward['completed'],forward
    assert balance(client,'translation')['reserved']=='0.20' and balance(client,'translation')['spent']=='0.00'
