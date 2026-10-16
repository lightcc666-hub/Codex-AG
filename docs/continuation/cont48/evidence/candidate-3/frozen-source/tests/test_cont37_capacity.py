"""Real SQLite page ceilings in disposable fixtures, never host disk exhaustion."""
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import pytest

from apps.api import core, document_checkpoints, document_jobs, jobs
from tests.test_cont32_worker import document_system, mutation, safety_state, worker_once
from tests.test_cont32_checkpoints import queued


def checkpoint_rows(root, job_id):
    with sqlite3.connect(root/'research_catalog.sqlite') as c:
        return c.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index',(job_id,)).fetchall()


def test_actual_catalog_page_ceiling_worker_diagnostic_and_explicit_resume(document_system, monkeypatch):
    app,client,port=document_system
    budget,stop=safety_state(client)
    original='Durable first paragraph.\n\n'+('Synthetic capacity fixture, no market evidence. '*1700)
    item=mutation(client,'/research-items/imports',{'title':'CONT37 synthetic storage ceiling','kind':'paper','source_url':'https://example.org/cont37-capacity','external_id':'cont37-capacity','license':'CC-BY-4.0'})
    version=mutation(client,'/research-items/'+item['id']+'/versions',{'version':'fixture-v1','content':original,'license':'CC-BY-4.0'})
    jid=mutation(client,'/document-jobs/parse',{'version_id':version['id']})['job_id']
    enabled=True;limits=[];native=[]
    connect=core.connect;classify=document_checkpoints._storage_error
    def limited(path):
        c=connect(path)
        if Path(path).name=='research_catalog.sqlite':
            prefix=c.execute('SELECT COUNT(*) FROM document_checkpoints WHERE job_id=?',(jid,)).fetchone()[0]
            if enabled and prefix>=2:
                pages=c.execute('PRAGMA page_count').fetchone()[0]
                actual=c.execute('PRAGMA max_page_count='+str(pages)).fetchone()[0]
                free=c.execute('PRAGMA freelist_count').fetchone()[0]
                limits.append({'pages':pages,'ceiling':actual,'free_pages':free})
                assert actual==pages
            elif not enabled:
                c.execute('PRAGMA max_page_count=1073741823')
        return c
    def observed(exc):
        native.append(getattr(exc,'sqlite_errorcode',None))
        return classify(exc)
    monkeypatch.setattr(core,'connect',limited)
    monkeypatch.setattr(document_checkpoints,'_storage_error',observed)
    worker_once(app,port)
    failed=client.get('/jobs/'+jid).json()
    assert failed['status']=='FAILED' and failed['attempt']==1,failed
    assert limits and sqlite3.SQLITE_FULL in native,(limits,native)
    history=client.get('/jobs/'+jid+'/document-diagnostics').json()['items']
    assert len(history)==1
    diag=history[0]['diagnostic']
    assert (diag['code'],diag['stage'],diag['unit_key'],diag['outcome'])==('DOCUMENT_CHECKPOINT_STORAGE_FULL','CHECKPOINT_WRITE','segment:2','UNKNOWN')
    assert 'Synthetic capacity fixture' not in failed['error']
    prefix=checkpoint_rows(app.state.var_dir,jid)
    assert [r[0] for r in prefix]==['parse:manifest','segment:1']
    summary=client.get('/jobs/'+jid+'/document-checkpoints').json()
    assert summary['unit_count']==2 and summary['can_resume']
    assert client.get('/budgets').json()==budget and client.get('/runtime-controls').json()==stop
    enabled=False
    resumed=mutation(client,'/jobs/'+jid+'/resume-document',{'expected_attempt':failed['attempt'],'expected_fence':failed['fence'],'reason':'Synthetic SQLite limit explicitly removed; original prefix checked'})
    assert resumed['attempt']==1 and resumed['fence']>failed['fence'] and resumed['status']=='QUEUED'
    worker_once(app,port)
    final=client.get('/jobs/'+jid).json()
    assert final['status']=='SUCCEEDED' and final['attempt']==2,final
    rows=checkpoint_rows(app.state.var_dir,jid)
    assert rows[:2]==prefix and [r[0] for r in rows]==['parse:manifest','segment:1','segment:2']
    assert json.loads(rows[2][1])['attempt']==2
    assert client.get('/jobs/'+jid+'/document-diagnostics').json()['items']==history
    parse=client.get('/document-jobs/parses/dp_'+final['payload']['task_id']).json()
    assert parse['source_sha256']==hashlib.sha256(original.encode()).hexdigest()==version['sha256']
    assert '\n\n'.join(s['original'] for s in parse['segments'])==original.strip()
    assert client.get('/budgets').json()==budget and client.get('/runtime-controls').json()==stop
    print(json.dumps({'scope':'REAL_SQLITE_CEILING_ON_API_CONNECTION_NOT_HOST_DISK_FULL','limits':limits,'native_errorcodes':native,'diagnostic':diag,'old_prefix_preserved':True,'old_diagnostic_preserved':True,'final_attempt':2,'stop_and_budget_preserved':True}))


def test_actual_business_full_cannot_claim_terminal_or_durable_diagnostic(client,monkeypatch):
    job=queued(client);root=client.app.state.var_dir
    # Test-only trigger creates actual allocation pressure in the completion TX.
    # It is not a production schema, disk probe or arbitrary SQL product endpoint.
    with core.database(root) as c:
        c.execute('CREATE TABLE cont37_synthetic_pressure(bytes BLOB)')
        c.execute("CREATE TRIGGER cont37_pressure AFTER INSERT ON job_events WHEN NEW.event='DOCUMENT_STORAGE_DIAGNOSTIC' BEGIN INSERT INTO cont37_synthetic_pressure VALUES(zeroblob(1000000)); END")
        before=dict(c.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())
        events=[tuple(r) for r in c.execute('SELECT * FROM job_events WHERE job_id=? ORDER BY seq',(job['id'],))]
    connect=core.connect;observed=[]
    def capped(path):
        c=connect(path)
        if Path(path).name=='business.sqlite':
            pages=c.execute('PRAGMA page_count').fetchone()[0]
            ceiling=c.execute('PRAGMA max_page_count='+str(pages)).fetchone()[0]
            observed.append((pages,ceiling));assert pages==ceiling
        return c
    monkeypatch.setattr(core,'connect',capped)
    diagnostic={'stage':'CHECKPOINT_WRITE','unit_key':'segment:1','code':'DOCUMENT_CHECKPOINT_STORAGE_FULL','outcome':'UNKNOWN'}
    body=jobs.Completion(worker_id='document-test-worker',fence=job['fence'],error='Safe storage observation',document_diagnostic=diagnostic)
    with pytest.raises(sqlite3.OperationalError) as error:
        jobs.complete(job['id'],body,SimpleNamespace(app=client.app))
    assert error.value.sqlite_errorcode==sqlite3.SQLITE_FULL
    with sqlite3.connect(root/'business.sqlite') as c:
        c.row_factory=sqlite3.Row
        assert dict(c.execute('SELECT * FROM jobs WHERE id=?',(job['id'],)).fetchone())==before
        assert [tuple(r) for r in c.execute('SELECT * FROM job_events WHERE job_id=? ORDER BY seq',(job['id'],))]==events
        assert c.execute('SELECT COUNT(*) FROM cont37_synthetic_pressure').fetchone()[0]==0
    assert before['status']=='RUNNING'
    assert client.get('/api/v1/jobs/'+job['id']+'/document-diagnostics').json()['items']==[]
    print(json.dumps({'scope':'API_COMPLETION_HANDLER_TX_WITH_TEST_ONLY_ALLOCATION_TRIGGER','sqlite_errorcode':error.value.sqlite_errorcode,'ceilings':observed,'state_retained':'RUNNING','terminal_and_diagnostic_not_persisted':True,'not_a_host_disk_exhaustion_claim':True}))
