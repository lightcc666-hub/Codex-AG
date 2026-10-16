"""Independent CONT36 contract checks; offline TestClient/SQLite, no services."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import json
import sqlite3
from uuid import uuid4

import pytest
from apps.api.core import database
from tests.test_cont35_independent import golden,failed,review,approve,run,snapshot,finish
from tests.test_document_jobs import claim


@pytest.fixture
def scenario(client,golden):
    old,job=failed(client,golden)
    new=golden(7)
    record=review(client,new)['related_failures'][0]
    return old,new,record


def endpoint(record):return '/api/v1/research-failures/'+record['id']+'/revisions'
def get_view(client,record):
    r=client.get(endpoint(record));assert r.status_code==200,r.text
    return r.json()
def body(client,record,batch,**changes):
    with database(client.app.state.var_dir) as c:
        manifest=c.execute('SELECT manifest_hash FROM research_batches WHERE id=?',(batch['id'],)).fetchone()[0]
    return {'expected_head_sha256':get_view(client,record)['head_sha256'],
            'attribution':'Independent operator interpretation, not verified causality',
            'applicability':'Only the referenced local synthetic batch',
            'reason':'Preserve original machine evidence and unknown usage',
            'disposition':'ANNOTATED','evidence_refs':[{'batch_id':batch['id'],'manifest_sha256':manifest}],
            'confirmation':'APPEND_ATTRIBUTION_KEEP_ORIGINAL',**changes}
def post(client,record,value,key=None,role='owner'):
    return client.post(endpoint(record),json=value,headers={'Authorization':'Bearer '+client.app.state.tokens[role],
        'Idempotency-Key':key or str(uuid4())})
def facts(client,old):
    with database(client.app.state.var_dir) as c:
        return {'records':[tuple(r) for r in c.execute('SELECT * FROM research_failure_records ORDER BY id')],
                'budget':snapshot(client,old),'jobs':[tuple(r) for r in c.execute('SELECT * FROM jobs ORDER BY id')]}


def test_independent_annotation_keeps_base_unknown_and_execution_facts(client,scenario):
    old,new,record=scenario;before=facts(client,old);initial=get_view(client,record)
    assert initial['items']==[] and initial['current_revision'] is None
    assert initial['head_sha256']==initial['base_sha256']
    r=post(client,record,body(client,record,old));assert r.status_code==201,r.text
    v=get_view(client,record);assert len(v['items'])==1 and v['head_sha256']!=initial['head_sha256']
    assert 'OPERATOR_DECLARATION' in json.dumps(v) and facts(client,old)==before
    assert review(client,new)['related_failures'][0]==record


@pytest.mark.parametrize('role',['researcher','viewer','evaluator','research_worker','library_worker'])
def test_independent_nonowner_cannot_append(client,scenario,role):
    old,_,record=scenario;r=post(client,record,body(client,record,old),role=role)
    assert r.status_code==403,r.text
    assert get_view(client,record)['items']==[]


def test_independent_cas_race_commits_one_and_replay_returns_old_entity(client,scenario):
    old,_,record=scenario;value=body(client,record,old);key=str(uuid4())
    one=post(client,record,value,key);assert one.status_code==201,one.text
    stale=post(client,record,value);assert stale.status_code==409,stale.text
    newer=body(client,record,old,reason='Later independent annotation')
    assert post(client,record,newer).status_code==201
    repeat=post(client,record,value,key);assert repeat.status_code in (200,201) and repeat.json()==one.json()
    changed=post(client,record,{**value,'reason':'Changed same key request'},key);assert changed.status_code==409
    assert len(get_view(client,record)['items'])==2


def test_independent_concurrent_same_head_only_one_append(client,scenario):
    old,_,record=scenario;value=body(client,record,old)
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:post(client,record,value),range(2)))
    assert sorted(r.status_code for r in results)==[201,409],[r.text for r in results]
    assert len(get_view(client,record)['items'])==1


@pytest.mark.parametrize('field,value',[('attribution','   '),('applicability','   '),('reason','   '),
 ('confirmation','WRONG'),('evidence_refs',[]),('evidence_refs',[{'batch_id':'missing','manifest_sha256':'0'*64}]),
 ('unexpected_path','/etc/passwd')])
def test_independent_invalid_declaration_never_appends(client,scenario,field,value):
    old,_,record=scenario;r=post(client,record,body(client,record,old,**{field:value}))
    assert r.status_code in (409,422),r.text
    assert get_view(client,record)['items']==[]


def test_independent_duplicate_reference_and_wrong_digest_rejected(client,scenario):
    old,_,record=scenario;value=body(client,record,old);ref=value['evidence_refs'][0]
    assert post(client,record,{**value,'evidence_refs':[ref,ref]}).status_code in (409,422)
    assert post(client,record,{**value,'evidence_refs':[{**ref,'manifest_sha256':'0'*64}]}).status_code==409
    assert get_view(client,record)['items']==[]


def test_independent_dispute_pauses_new_runs_annotation_requires_new_approval(client,scenario):
    old,new,record=scenario;assert approve(client,new).status_code==201
    before=snapshot(client,old)
    assert post(client,record,body(client,record,old,disposition='DISPUTED')).status_code==201
    v=review(client,new)
    assert v['eligible'] is False and v['blocked_reason']=='RESEARCH_FAILURE_ATTRIBUTION_DISPUTED'
    assert v['approval'] is None and approve(client,new).status_code==409 and run(client,new).status_code==409
    assert post(client,record,body(client,record,new)).status_code==201
    v=review(client,new);assert v['eligible'] and v['approval'] is None
    assert run(client,new).status_code==409
    assert approve(client,new).status_code==201 and run(client,new).status_code==202
    assert snapshot(client,old)==before


def test_independent_annotation_not_new_data_and_no_read_of_data_rows(client,scenario,golden,monkeypatch):
    from apps.api import research_failures
    old,_,record=scenario;same=golden(5,source='same-economic-data')
    value=body(client,record,old)
    with monkeypatch.context() as m:
        m.setattr(research_failures,'load_rows',lambda *a,**k:pytest.fail('declaration cannot read dataset rows'))
        assert post(client,record,value).status_code==201
        assert len(get_view(client,record)['items'])==1
    assert approve(client,same).status_code==409 and run(client,same).status_code==409


def test_independent_unverified_cannot_be_laundered_by_manual_annotation(client,golden):
    old=golden(7);assert run(client,old).status_code==202;job=claim(client)
    finish(client,job,error='Arbitrary provider failure is not sample evidence')
    new=golden(7,source='new-unverified-family');record=review(client,new)['related_failures'][0]
    assert record['authority']=='UNVERIFIED'
    assert post(client,record,body(client,record,old,attribution='The problem is definitely fixed')).status_code==201
    assert review(client,new)['related_failures'][0]==record
    assert approve(client,new).status_code==409 and run(client,new).status_code==409


def test_independent_append_does_not_cancel_or_change_existing_job(client,scenario):
    old,new,record=scenario;assert approve(client,new).status_code==201
    assert run(client,new).status_code==202;before=facts(client,old)
    assert post(client,record,body(client,record,old,disposition='DISPUTED')).status_code==201
    assert facts(client,old)==before
    again=run(client,new);assert again.status_code==202 and again.json()['existing'] is True


def test_independent_revision_update_delete_triggers(client,scenario):
    old,_,record=scenario;assert post(client,record,body(client,record,old)).status_code==201
    for sql in ['UPDATE research_failure_revisions SET sequence=99','DELETE FROM research_failure_revisions']:
        with pytest.raises(sqlite3.IntegrityError):
            with database(client.app.state.var_dir) as c:c.execute(sql)
    assert len(get_view(client,record)['items'])==1


@pytest.mark.parametrize('column,value',[('sequence',8),('previous_sha256','0'*64),('failure_id','absent'),('request_sha256','0'*64)])
def test_independent_index_chain_tamper_rejected(client,scenario,column,value):
    old,_,record=scenario;assert post(client,record,body(client,record,old)).status_code==201
    with database(client.app.state.var_dir) as c:
        # Keep exact trigger DDL and restore it: test content validation, not only schema rejection.
        triggers=list(c.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND tbl_name='research_failure_revisions'"))
        for r in triggers:c.execute('DROP TRIGGER '+r['name'])
        c.execute('UPDATE research_failure_revisions SET '+column+'=?',(value,))
        for r in triggers:c.execute(r['sql'])
    r=client.get(endpoint(record));assert r.status_code==409,r.text


def test_independent_marker_loss_cannot_bootstrap_empty_revisions(app):
    from apps.api.main import create_app
    from fastapi import HTTPException
    with database(app.state.var_dir) as c:
        c.execute('DROP TABLE research_failure_revisions')
    with pytest.raises(HTTPException):create_app(app.state.var_dir)
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT 1 FROM sqlite_master WHERE name='research_failure_revisions'").fetchone() is None


@pytest.mark.parametrize('missing',['research_failure_records','research_batch_budgets'])
def test_independent_migration_4_to_5_missing_source_does_not_advance(app,missing):
    from scripts import application_releases as releases
    from fastapi import HTTPException
    root=app.state.var_dir
    with database(root) as c:
        c.execute('DROP TABLE research_failure_revisions')
        c.execute('DROP TABLE '+missing)
        c.execute('PRAGMA user_version=4')
        before=[tuple(r) for r in c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]
    package={'manifest':{'migrations':[{'registered_id':'research-failure-revisions-v1','database':'business.sqlite',
        'from_version':4,'to_version':5,'reversible':True}]}}
    with pytest.raises(HTTPException):releases._migration(package,root,{})
    with database(root) as c:
        assert c.execute('PRAGMA user_version').fetchone()[0]==4
        assert [tuple(r) for r in c.execute('SELECT type,name,sql FROM sqlite_master ORDER BY name')]==before


def test_independent_middle_revision_deletion_leaves_detectable_gap(client,scenario):
    old,_,record=scenario
    for reason in ['First annotation','Second annotation','Third annotation']:
        assert post(client,record,body(client,record,old,reason=reason)).status_code==201
    with database(client.app.state.var_dir) as c:
        trigger=c.execute("SELECT name,sql FROM sqlite_master WHERE type='trigger' AND name='research_failure_revisions_delete'").fetchone()
        c.execute('DROP TRIGGER '+trigger['name'])
        c.execute('DELETE FROM research_failure_revisions WHERE sequence=2')
        c.execute(trigger['sql'])
    assert client.get(endpoint(record)).status_code==409


def test_independent_v35_persisted_approval_survives_upgrade_without_revision(client,scenario):
    """Seed old on-disk approval format, not a v36 approve response, then actually run."""
    import hashlib
    def sha(value):
        return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':')).encode()).hexdigest()
    old,new,record=scenario;v=review(client,new)
    with database(client.app.state.var_dir) as c:
        manifest=c.execute('SELECT manifest_hash FROM research_batches WHERE id=?',(new['id'],)).fetchone()[0]
        # Persisted v35 contract has no attribution_heads, even empty ones.
        old_binding={'batch_id':new['id'],'manifest_hash':manifest,'family':v['family'],
                     'failures':{record['id']:sha(record)},'evidence':v['current_evidence'],
                     'family_used':2,'limit':32}
        request={'batch_id':new['id'],'reason':'Saved v35 human approval','confirmation':'APPROVE_ONE_NEW_EVALUATION_KEEP_HISTORY','actor':'owner'}
        key='fixed-legacy-v35-approval'
        value={'id':'reevaluation_'+sha({'key':key,'request':request})[:32],**request,
               'binding_sha256':sha(old_binding),'decision':'APPROVE_BOUNDED_REEVALUATION','created_at':'2026-10-14T00:00:00+00:00'}
        c.execute('INSERT INTO research_failure_approvals VALUES(?,?,?,?,?,?)',
                  (value['id'],new['id'],key,sha(request),json.dumps(value,ensure_ascii=False),sha(value)))
    assert get_view(client,record)['items']==[]
    before=snapshot(client,old)
    launched=run(client,new);assert launched.status_code==202,launched.text
    assert review(client,new)['consumption']['approval_id']==value['id']
    assert snapshot(client,old)==before
