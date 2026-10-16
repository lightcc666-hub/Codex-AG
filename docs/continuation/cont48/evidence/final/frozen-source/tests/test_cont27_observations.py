"""Engineering observations use actual local queue and restore; no real provider claim."""
import json
import sqlite3
from pathlib import Path
from types import SimpleNamespace
from uuid import uuid4
import pytest
from apps.api.core import database
from apps.api.jobs import enqueue, register_handler
from apps.api.operational_observations import collect_engineering
from apps.api.platform import create_backup


def post(c, path, body, key=None, role='owner'):
    return c.post('/api/v1'+path, json=body, headers={'Idempotency-Key':key or str(uuid4()),
        'Authorization':'Bearer '+c.app.state.tokens[role]})


def finish(c, failed):
    register_handler('cont27_local_probe', lambda payload,var:{'scope':'SYNTHETIC_TEST'})
    j=enqueue(SimpleNamespace(app=c.app),'cont27_local_probe',{'scope':'SYNTHETIC_TEST'})
    claim=post(c,'/internal/jobs/claim',{'worker_id':'probe'},role='research_worker').json()['job']
    assert claim['id']==j['id']
    body={'worker_id':'probe','fence':claim['fence'],'error':'synthetic deliberate failure'} if failed else {'worker_id':'probe','fence':claim['fence'],'result':{'scope':'SYNTHETIC_TEST'}}
    r=post(c,'/internal/jobs/'+j['id']+'/complete',body,role='research_worker')
    assert r.status_code==200,r.text
    return r.json()


def test_actual_failed_job_triage_resolution_retains_history(client,app,tmp_path):
    failed=finish(client,True)
    body={'job_id':failed['id'],'severity':'S1','reason':'Synthetic failure reviewed for lifecycle verification'}
    key=str(uuid4());r=post(client,'/engineering/defects',body,key);assert r.status_code==201,r.text
    defect=r.json();assert post(client,'/engineering/defects',body,key).json()==defect
    assert post(client,'/engineering/defects',body).status_code==409
    before=collect_engineering(app.state.var_dir,tmp_path)['severe_defects']['objects'];assert before[0]['outcome']=='FAILURE'
    success=finish(client,False)
    r=post(client,'/engineering/defects/'+defect['id']+'/resolutions',{'verification_job_id':success['id'],'reason':'Synthetic follow-up same-kind job actually succeeded'})
    assert r.status_code==201,r.text
    after=collect_engineering(app.state.var_dir,tmp_path)['severe_defects']['objects'];assert after[0]['outcome']=='SUCCESS'
    assert after[0]['facts']['resolution']['facts']['job']['id']==success['id']
    assert client.get('/api/v1/engineering/observations/'+defect['id']).json()==defect
    with pytest.raises(sqlite3.IntegrityError),database(app.state.var_dir) as c:
        c.execute('DELETE FROM engineering_observations')


def test_nonfailed_job_cannot_be_registered_as_defect(client):
    done=finish(client,False)
    assert post(client,'/engineering/defects',{'job_id':done['id'],'severity':'S0','reason':'Cannot fabricate failure from success'}).status_code==409


def test_actual_backup_drill_success_then_corrupt_failure_retained(client,app,tmp_path):
    m=create_backup(app.state.var_dir)
    key=str(uuid4());r=post(client,'/engineering/backup-drills',{'backup_id':m['id']},key)
    assert r.status_code==201,r.text
    receipt=r.json();assert receipt['outcome']=='SUCCESS'
    assert receipt['facts']['database_integrity']=='PASS'
    assert post(client,'/engineering/backup-drills',{'backup_id':m['id']},key).json()==receipt
    (app.state.var_dir/'backups'/m['id']/'business.sqlite').write_bytes(b'corrupted local test backup')
    r=post(client,'/engineering/backup-drills',{'backup_id':m['id']})
    assert r.status_code==201 and r.json()['outcome']=='FAILURE'
    observed=collect_engineering(app.state.var_dir,tmp_path)['backup_drills']['objects']
    assert {x['outcome'] for x in observed}=={'SUCCESS','FAILURE'}
    assert client.get('/api/v1/engineering/observations/'+receipt['id']).json()==receipt
    with database(app.state.var_dir) as c:assert c.execute('PRAGMA integrity_check').fetchone()[0]=='ok'


@pytest.mark.parametrize('role',['researcher','viewer','research_worker','library_worker','evaluator'])
def test_engineering_mutations_owner_only(client,role):
    r=post(client,'/engineering/backup-drills',{'backup_id':'backup_'+'a'*32},role=role)
    assert r.status_code==403


def test_backup_path_and_symlink_not_accepted(client,app,tmp_path):
    assert post(client,'/engineering/backup-drills',{'backup_id':'../../auth_tokens.json'}).status_code==422
    m=create_backup(app.state.var_dir)
    (app.state.var_dir/'backups'/m['id']/'outside').symlink_to(tmp_path/'unrelated')
    assert post(client,'/engineering/backup-drills',{'backup_id':m['id']}).json()['outcome']=='FAILURE'


def test_missing_registry_and_index_are_unavailable_not_zero(tmp_path):
    result=collect_engineering(tmp_path,tmp_path)
    assert all(v['availability']=='UNAVAILABLE' and v['objects']==[] for v in result.values())
