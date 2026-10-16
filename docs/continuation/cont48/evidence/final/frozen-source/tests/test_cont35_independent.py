"""Independent synthetic 5→7 date reevaluation, real API/SQLite/executor, no worker process."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import date,timedelta
import json
import sqlite3

import pytest
from apps.api import research_batches as batches,research_failures as failures
from apps.api.core import database
from tests.test_document_jobs import write,claim
from tests.test_reference_data import reference_payload


@pytest.fixture
def golden(client):
    rows=[];day=date(2025,3,3)
    while len(rows)<7:
        if day.weekday()<5:
            rows.append({'symbol':'SH.600000','date':day.isoformat(),'open':'10.00','high':'10.00','low':'10.00','close':'10.00',
                         'volume':1000000,'available_at':day.isoformat()+'T16:00:00+08:00'})
        day+=timedelta(days=1)
    ref=write(client,'/data/reference-versions',reference_payload({'rows':rows}))
    assert ref.status_code==201,ref.text
    assert len(reference_payload({'rows':rows})['calendar'])==18
    def make(count,source='independent-owned-synthetic',**overrides):
        dataset=write(client,'/datasets/import',{'name':'Independent fixed evidence','source':source,'license':'SELF-AUTHORED',
             'synthetic':True,'reference_version_id':ref.json()['id'],'rows':deepcopy(rows[:count])})
        assert dataset.status_code==201,dataset.text
        experiment=write(client,'/experiments',{'name':'Independent cash baseline','dataset_id':dataset.json()['id'],
             'strategy':'cash','lookback':2,'holding_days':3,'initial_cash':'10000.00','train_ratio':0.6})
        assert experiment.status_code==201,experiment.text
        batch=write(client,'/research-batches',{'name':'Independent two candidates','experiment_id':experiment.json()['id'],
             'holding_days':[3,5],'stop_losses':['0.05'],'max_candidates':2,**overrides})
        assert batch.status_code==201,batch.text
        return batch.json()
    return make


def run(client,batch):return write(client,'/research-batches/'+batch['id']+'/runs')
def review(client,batch):
    result=client.get('/api/v1/research-batches/'+batch['id']+'/failure-review')
    assert result.status_code==200,result.text
    return result.json()
def approve(client,batch,role='owner'):
    return write(client,'/research-batches/'+batch['id']+'/failure-review/approve',
                 {'reason':'Independent changed sample evidence review','confirmation':failures.CONFIRMATION},role=role)
def finish(client,job,**result):
    response=write(client,'/internal/jobs/'+job['id']+'/complete',
                   {'worker_id':'document-test-worker','fence':job['fence'],**result},role='research_worker')
    assert response.status_code==200,response.text
    return response.json()
def failed(client,make):
    old=make(5);assert run(client,old).status_code==202
    job=claim(client)
    with pytest.raises(ValueError,match='RESEARCH_SAMPLE_INSUFFICIENT') as error:
        batches.execute_batch(job['payload'],client.app.state.var_dir)
    finish(client,job,error=type(error.value).__name__+': '+str(error.value))
    return old,job

def snapshot(client,batch):
    with database(client.app.state.var_dir) as db:
        return dict(db.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?',(batch['id'],)).fetchone())


def test_qa_actual_condition_new_dates_approval_new_result_keep_old_unknown(client,golden):
    old,oldjob=failed(client,golden);before=snapshot(client,old)
    assert before['reserved_attempts']==2 and before['actual_attempts'] is None and before['status']=='RESERVED'
    new=golden(7);view=review(client,new)
    assert view['eligible'] and view['family_budget']['used']==2
    record=view['related_failures'][0]
    assert record['evidence']['prefix_count']==3 and record['evidence']['minimum']==4
    assert record['authority']=='API_VERIFIED_LOCAL_INPUT_PRECONDITION_NOT_STRATEGY_FAILURE'
    assert run(client,new).status_code==409
    decision=approve(client,new);assert decision.status_code==201,decision.text
    assert decision.json()['actor']=='owner'
    assert snapshot(client,new)['reserved_attempts']==0
    assert run(client,new).status_code==202
    job=claim(client);result=batches.execute_batch(job['payload'],client.app.state.var_dir)
    assert result['research_conclusion']=='INCONCLUSIVE' and result['budget']['actual_attempts']==2
    finish(client,job,result=result)
    assert snapshot(client,old)==before
    assert snapshot(client,new)['actual_attempts']==2
    assert client.get('/api/v1/jobs/'+oldjob['id']).json()['status']=='FAILED'
    assert review(client,new)['related_failures'][0]==record


def test_qa_direct_legacy_runs_with_changed_source_label_does_not_evade_failure(client,golden):
    old,_=failed(client,golden)
    new=golden(5,source='another-legal-source-label')
    with database(client.app.state.var_dir) as db:jobs_before=db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    # No preceding failure-list or review GET creates the admission fact.
    response=run(client,new);assert response.status_code==409,response.text
    assert snapshot(client,new)['reserved_attempts']==0 and snapshot(client,old)['actual_attempts'] is None
    with database(client.app.state.var_dir) as db:assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==jobs_before


def test_qa_error_string_alone_does_not_certify_sample_failure(client,golden):
    old=golden(7);assert run(client,old).status_code==202;job=claim(client)
    finish(client,job,error='ValueError: RESEARCH_SAMPLE_INSUFFICIENT forged selector only')
    records=client.get('/api/v1/research-failures').json()['items']
    assert len(records)==1 and records[0]['authority']=='UNVERIFIED' and records[0]['evidence'] is None
    assert run(client,golden(7,source='new-label')).status_code==409


@pytest.mark.parametrize('role',['researcher','viewer','research_worker','library_worker','evaluator'])
def test_qa_only_owner_can_approve_reevaluation(client,golden,role):
    failed(client,golden);new=golden(7)
    response=approve(client,new,role);assert response.status_code==403,response.text
    with database(client.app.state.var_dir) as db:assert db.execute('SELECT COUNT(*) FROM research_failure_approvals').fetchone()[0]==0


def test_qa_consumption_failure_rolls_back_job_budget_and_binding(client,golden,monkeypatch):
    failed(client,golden);new=golden(7);assert approve(client,new).status_code==201
    before=snapshot(client,new)
    with database(client.app.state.var_dir) as db:count=db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    original=failures.consume
    def fail_after(*args):
        original(*args)
        raise sqlite3.OperationalError('independent injected commit-boundary failure')
    monkeypatch.setattr(failures,'consume',fail_after)
    response=run(client,new);assert response.status_code==503,response.text
    assert snapshot(client,new)==before
    with database(client.app.state.var_dir) as db:
        assert db.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==count
        assert db.execute('SELECT COUNT(*) FROM research_failure_consumptions').fetchone()[0]==0
        assert db.execute('SELECT job_id FROM research_batches WHERE id=?',(new['id'],)).fetchone()[0] is None


def test_qa_concurrent_runs_consume_one_approval_once(client,golden):
    failed(client,golden);new=golden(7);assert approve(client,new).status_code==201
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:run(client,new),range(2)))
    assert all(r.status_code==202 for r in results),[r.text for r in results]
    assert len({r.json()['id'] for r in results})==1
    with database(client.app.state.var_dir) as db:
        assert db.execute('SELECT COUNT(*) FROM research_failure_consumptions WHERE batch_id=?',(new['id'],)).fetchone()[0]==1
    assert snapshot(client,new)['reserved_attempts']==2


@pytest.mark.parametrize('exposed',[False,True])
def test_qa_permanent_holdout_blocks_even_after_final_exposure(client,golden,exposed):
    from apps.api import research_access
    failed(client,golden);new=golden(7)
    with database(client.app.state.var_dir) as db:
        db.execute('INSERT INTO walkforward_registrations VALUES(?,?,?,?,?,?,?,?)',
                   ('qa-permanent','other-dataset','a'*64,'2025-03-03','2025-03-07','2025-03-10','2025-03-11','synthetic'))
    if exposed:
        research_access.record_event(client.app.state.var_dir,'FINAL_ACCESS_RESERVED',plan_id='qa-permanent',
            dataset_id='other-dataset',start_date='2025-03-10',end_date='2025-03-11')
    response=client.get('/api/v1/research-batches/'+new['id']+'/failure-review')
    assert response.status_code==200,response.text
    assert response.json()['blocked_reason']=='RESEARCH_FAILURE_PROTECTED_DATA'
    assert response.json()['current_evidence'] is None and response.json()['eligible'] is False
    assert approve(client,new).status_code==409
    assert run(client,new).status_code==409
    assert snapshot(client,new)['reserved_attempts']==0
    with database(client.app.state.var_dir) as db:assert db.execute('SELECT COUNT(*) FROM walkforward_registrations').fetchone()[0]==1


def test_qa_family_budget_counts_unknown_reservations_without_approval_increasing_limit(client,golden):
    old,_=failed(client,golden);new=golden(7)
    # Explicit ledger-capacity fixture: old unknown occupies fixed family limit;
    # not evidence that 32 candidates actually executed.
    with database(client.app.state.var_dir) as db:
        db.execute('UPDATE research_batch_budgets SET limit_attempts=32,reserved_attempts=32 WHERE batch_id=?',(old['id'],))
    before=snapshot(client,old)
    response=approve(client,new)
    assert response.status_code==409 and response.json()['error']['code']=='RESEARCH_FAILURE_FAMILY_BUDGET'
    assert run(client,new).status_code==409
    assert snapshot(client,old)==before and snapshot(client,new)['reserved_attempts']==0


def test_qa_approval_becomes_stale_when_another_same_family_run_reserves(client,golden):
    failed(client,golden);one=golden(7);two=golden(7,source='second-new-identity')
    assert approve(client,one).status_code==201 and approve(client,two).status_code==201
    assert run(client,one).status_code==202
    response=run(client,two)
    assert response.status_code==409 and snapshot(client,two)['reserved_attempts']==0


def test_qa_business4_missing_audit_table_is_not_recreated(app):
    from fastapi import HTTPException
    root=app.state.var_dir
    with database(root) as db:
        db.execute('PRAGMA user_version=4')
        db.execute('DROP TABLE research_failure_consumptions')
    with pytest.raises(HTTPException):failures.init_db(root)
    with database(root) as db:
        assert db.execute("SELECT name FROM sqlite_master WHERE name='research_failure_consumptions'").fetchone() is None


def test_qa_migration_rejects_incomplete_prior_clock_without_creating_new_history(app):
    from scripts import application_releases as releases
    from apps.api.queue_clock import ClockFault
    root=app.state.var_dir
    with database(root) as db:
        for name in failures.TABLES:db.execute('DROP TABLE '+name)
        db.execute('DROP TABLE queue_lease_proofs')
        db.execute('PRAGMA user_version=3')
        before=[tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]
    package={'manifest':{'migrations':[{'registered_id':'research-failure-review-v1','database':'business.sqlite',
               'from_version':3,'to_version':4,'reversible':True}]}}
    with pytest.raises(ClockFault):releases._migration(package,root,{})
    with database(root) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
        assert [tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]==before


def test_qa_legacy_terminal_without_record_cannot_bypass_direct_runs(client,golden,monkeypatch):
    with monkeypatch.context() as patch:
        patch.setattr(failures,'record_terminal',lambda *a:None)
        old,_=failed(client,golden)
    with database(client.app.state.var_dir) as db:assert db.execute('SELECT COUNT(*) FROM research_failure_records').fetchone()[0]==0
    new=golden(5,source='legacy-new-source')
    assert run(client,new).status_code==409
    assert snapshot(client,new)['reserved_attempts']==0
    # Explicit review may persist discovery; rejected admission may roll it back.
    records=review(client,new)['related_failures']
    assert len(records)==1 and records[0]['batch_id']==old['id']


def test_qa_grid_micro_change_does_not_escape_family_or_count_as_new_evidence(client,golden):
    old,_=failed(client,golden)
    new=golden(7,holding_days=[4,5])
    oldview=review(client,old);view=review(client,new)
    assert view['family']==oldview['family'] and view['eligible'] is False
    assert view['evidence_delta'][0]['same_protocol'] is False
    assert approve(client,new).status_code==409 and run(client,new).status_code==409
    assert snapshot(client,new)['reserved_attempts']==0


def test_qa_new_failure_after_approval_invalidates_failure_set_without_budget_change(client,golden):
    first=golden(5);second=golden(5)
    assert run(client,first).status_code==202 and run(client,second).status_code==202
    job1=claim(client)
    claimed=write(client,'/internal/jobs/claim',{'worker_id':'independent-second-worker'},role='research_worker')
    assert claimed.status_code==200,claimed.text
    job2=claimed.json()['job'];assert job2['id']!=job1['id']
    with pytest.raises(ValueError,match='RESEARCH_SAMPLE_INSUFFICIENT') as first_error:
        batches.execute_batch(job1['payload'],client.app.state.var_dir)
    finish(client,job1,error=type(first_error.value).__name__+': '+str(first_error.value))
    new=golden(7)
    # Pick new evidence that preserves both datasets' same economic rows.
    decision=approve(client,new);assert decision.status_code==201,decision.text
    before=review(client,new)
    with pytest.raises(ValueError,match='RESEARCH_SAMPLE_INSUFFICIENT') as second_error:
        batches.execute_batch(job2['payload'],client.app.state.var_dir)
    completed=write(client,'/internal/jobs/'+job2['id']+'/complete',
        {'worker_id':'independent-second-worker','fence':job2['fence'],'error':type(second_error.value).__name__+': '+str(second_error.value)},role='research_worker')
    assert completed.status_code==200,completed.text
    after=review(client,new)
    assert after['family_budget']['used']==before['family_budget']['used']==4
    assert len(after['related_failures'])==2 and after['approval'] is None
    assert run(client,new).status_code==409 and snapshot(client,new)['reserved_attempts']==0


def _audit(client):
    with database(client.app.state.var_dir) as db:
        return [tuple(r) for r in db.execute('SELECT * FROM research_access_events ORDER BY sequence')]


def test_qa_repeated_review_deduplicates_verified_dataset_read_audit(client,golden):
    failed(client,golden);new=golden(7);review(client,new);before=_audit(client)
    for _ in range(3):review(client,new)
    assert _audit(client)==before
    values=[json.loads(r[1]) for r in before]
    specific=[v for v in values if v['kind']=='DATA_READ' and v.get('details',{}).get('scope')=='LOCAL_BATCH_FAILURE_EVIDENCE_REVIEW']
    assert len(specific)==2
    assert len({(v['dataset_id'],v['details']['data_sha256']) for v in specific})==2


def test_qa_rejected_runs_rolls_back_evidence_read_audit_with_budget(client,golden):
    failed(client,golden);new=golden(7);before=_audit(client);budget=snapshot(client,new)
    assert run(client,new).status_code==409
    assert _audit(client)==before and snapshot(client,new)==budget


def test_qa_migration_missing_prior_batch_budget_does_not_invent_history(app):
    from scripts import application_releases as releases
    from fastapi import HTTPException
    root=app.state.var_dir
    with database(root) as db:
        for name in failures.TABLES:db.execute('DROP TABLE '+name)
        db.execute('DROP TABLE research_batch_budgets')
        db.execute('PRAGMA user_version=3')
        before=[tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]
    package={'manifest':{'migrations':[{'registered_id':'research-failure-review-v1','database':'business.sqlite',
               'from_version':3,'to_version':4,'reversible':True}]}}
    with pytest.raises(HTTPException) as raised:releases._migration(package,root,{})
    assert raised.value.detail['code']=='RESEARCH_FAILURE_SOURCE_SCHEMA'
    with database(root) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==3
        assert [tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]==before


def test_qa_legacy_checkout_loss_of_all_failure_audit_tables_cannot_bootstrap_empty_history(app):
    from apps.api.main import create_app
    from fastapi import HTTPException
    root=app.state.var_dir
    with database(root) as db:
        assert db.execute('PRAGMA user_version').fetchone()[0]==0
        for name in failures.TABLES:db.execute('DROP TABLE '+name)
        before=[tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]
    with pytest.raises(HTTPException) as raised:create_app(root)
    assert raised.value.detail['code']=='RESEARCH_FAILURE_SCHEMA'
    with database(root) as db:
        for name in failures.TABLES:assert db.execute('SELECT name FROM sqlite_master WHERE name=?',(name,)).fetchone() is None
        assert [tuple(r) for r in db.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]==before
