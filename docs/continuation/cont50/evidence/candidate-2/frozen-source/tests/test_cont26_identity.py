"""Bounded identity and reparse software tests using self-authored synthetic sources."""
import json
from uuid import uuid4
import pytest
from apps.api.core import database
from apps.api.library import CATALOG,normalize_identity
from apps.api.library_parse_mapping import difference
from apps.api import document_jobs as docs
from tests.test_library import item,version
from tests.test_library_governance import as_role
from tests.test_document_jobs import write,claim,complete


def post(client,path,body,key=None):return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})
def original(client,name):return item(client,title=name,source_url='https://example.com/'+name,external_id=None,license='SELF-AUTHORED')
def identity(client,item_id):
    r=client.get('/api/v1/research-items/'+item_id+'/identity');assert r.status_code==200,r.text
    return r.json()
def source_ids(client,item_id):return [r['source_record_id'] for r in identity(client,item_id)['fields']['title']['candidates']]


def test_fields_adjudicate_retained_candidates_without_mutating_original(client,app):
    a=original(client,'synthetic-method')
    imported=post(client,'/research-items/imports',{'title':'Conflicting synthetic title','kind':'paper','source_url':a['source_url'],'authors':['Other author'],'license':'UNKNOWN'})
    assert imported.status_code==201 and imported.json()['metadata_conflict']
    view=identity(client,a['id']);candidate=view['fields']['title']['candidates'][-1]
    as_role(client,app,'researcher')
    body={'field':'title','candidate_id':candidate['candidate_id'],'reason':'Explicit source review fixture','expected_version':0}
    key=str(uuid4());r=post(client,f"/research-items/{a['id']}/field-decisions",body,key);assert r.status_code==201,r.text
    assert post(client,f"/research-items/{a['id']}/field-decisions",body,key).json()==r.json()
    assert post(client,f"/research-items/{a['id']}/field-decisions",body).status_code==409
    assert identity(client,a['id'])['fields']['title']['selected']['value']=='Conflicting synthetic title'
    assert client.get('/api/v1/research-items/'+a['id']).json()['title']==a['title']
    assert post(client,f"/research-items/{a['id']}/field-decisions",{**body,'expected_version':1,'candidate_id':None}).status_code==201
    assert identity(client,a['id'])['fields']['title']['selected'] is None


def test_pair_group_undo_keeps_all_source_version_evidence_rows(client,app):
    a=original(client,'synthetic-a');b=original(client,'synthetic-b')
    version(client,a['id'],content='Unchanged original synthetic evidence.')
    ids=source_ids(client,a['id'])+source_ids(client,b['id'])
    with database(app.state.var_dir,CATALOG) as c:
        before={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in ('research_item','research_version','source_record','external_identifier')}
    body={'other_item_id':b['id'],'kind':'SAME_WORK','evidence_source_record_ids':ids,'reason':'Role grouping test, not verified identity','expected_version':0}
    r=post(client,f"/research-items/{a['id']}/identity-relations",body);assert r.status_code==201,r.text
    relation=r.json();assert relation['status']=='ACTIVE' and not relation['approval_transfer_allowed']
    grouped=identity(client,b['id'])
    assert grouped['relations'][0]['id']==relation['id']
    assert set(grouped['group']['member_item_ids'])=={a['id'],b['id']}
    assert grouped['group']['display_item_id']==a['id']
    assert sum(len(m['version_ids']) for m in grouped['group']['members'])==1
    assert grouped['group']['rights_inherited'] is False
    undone=post(client,f"/identity-relations/{relation['id']}/undo",{'reason':'Reversible fixture','expected_version':1});assert undone.status_code==201,undone.text
    assert client.get('/api/v1/identity-relations/'+relation['id']).json()['status']=='UNDONE'
    assert identity(client,a['id'])['group'] is None and identity(client,b['id'])['group'] is None
    with database(app.state.var_dir,CATALOG) as c:
        assert before=={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in before}


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_identity_write_permissions(client,app,role):
    as_role(client,app,role)
    assert post(client,'/research-items/missing/field-decisions',{'field':'title','candidate_id':None,'reason':'test','expected_version':0}).status_code==403
    assert post(client,'/research-versions/missing/parse-mappings',{'old_parse_id':'a','new_parse_id':'b','reason':'test','expected_version':0}).status_code==403


def segment(identifier,text):return {'id':identifier,'anchor':identifier,'original':text,'page':1,'order':0,'bbox':None}
@pytest.mark.parametrize('old,new,status',[
    (['A'],['A'],'UNCHANGED'),(['A B'],['A','B'],'SPLIT'),(['A','B'],['A B'],'MERGE'),
    (['A'],['A','A'],'AMBIGUOUS'),(['A B'],['A','B','A','B'],'AMBIGUOUS'),(['A'],['Z'],'UNMAPPED')])
def test_mapping_exact_golden_and_repeated_ambiguity(old,new,status):
    result=difference([segment('o'+str(i),s) for i,s in enumerate(old)],[segment('n'+str(i),s) for i,s in enumerate(new)])
    assert result and {r['status'] for r in result}=={status}


def test_actual_two_published_parses_map_and_tampering_fails(client,app):
    a=original(client,'mapping-fixture');v=version(client,a['id'],content='Original paragraph.\n\nSecond paragraph.')
    parses=[]
    for _ in range(2):
        queued=write(client,'/document-jobs/parse',{'version_id':v['id']});assert queued.status_code==202
        job=claim(client);parsed=docs.execute_parse(job['payload'],app.state.var_dir);complete(client,job,parsed);parses.append(parsed)
    r=post(client,f"/research-versions/{v['id']}/parse-mappings",{'old_parse_id':parses[0]['id'],'new_parse_id':parses[1]['id'],'reason':'Actual synthetic source reparse','expected_version':0})
    assert r.status_code==201,r.text
    mapping=r.json();assert mapping['counts']=={'UNCHANGED':2} and mapping['automatic_rebinding'] is False
    assert client.get('/api/v1/parse-mappings/'+mapping['id']).status_code==200
    with database(app.state.var_dir,CATALOG) as c:
        saved=json.loads(c.execute('SELECT data FROM library_parse_mappings WHERE id=?',(mapping['id'],)).fetchone()[0])
        assert set(saved)=={'id','version_id','publication_ref'}
    path=app.state.var_dir/mapping['publication_ref']['path'];path.chmod(0o600);path.write_text('{}')
    assert client.get('/api/v1/parse-mappings/'+mapping['id']).status_code==409
    assert client.get('/api/v1/document-jobs/parses/'+parses[0]['id']).status_code==200


def test_doi_whitespace_normalization_retains_original_import(client):
    raw=' DOI: 10.1234/ Test '
    assert normalize_identity(raw,'https://example.com')[0]=='doi:10.1234/test'
    value=item(client,title='Synthetic DOI normalization fixture',external_id=raw,source_url='https://example.com/doi',license='SELF-AUTHORED')
    assert value['external_id']==raw


def test_exact_candidate_competing_with_split_is_ambiguous():
    rows=difference([segment('o1','A B'),segment('o2','A')],[segment('n1','A'),segment('n2','B')])
    assert {r['status'] for r in rows}=={'AMBIGUOUS'}


def test_published_multi_identifier_conflict_decision_never_reassigns_aliases(client,app,monkeypatch):
    from tests.test_cont24_retrieval import published,select
    from tests.test_connectors import atom
    a=item(client,title='Synthetic DOI work',external_id='doi:10.1234/fixture',source_url='https://example.com/doi-work',license='SELF-AUTHORED')
    b=item(client,title='Synthetic arxiv work',external_id='arxiv:2401.12345',source_url='https://example.com/arxiv-work',license='SELF-AUTHORED')
    selected=published(client,app,monkeypatch,'arxiv',atom())
    imported=select(client,selected);assert imported.status_code==200,imported.text
    receipt=imported.json()['items'][0];assert set(receipt['candidate_item_ids'])=={a['id'],b['id']}
    with database(app.state.var_dir,CATALOG) as c:
        aliases=[tuple(r) for r in c.execute('SELECT * FROM external_identifier')]
        stored=c.execute('SELECT data FROM library_search_imports WHERE id=?',(receipt['id'],)).fetchone()[0]
    body={'target_item_id':a['id'],'reason':'Synthetic role adjudication, both aliases remain distinct','expected_version':0}
    decision=post(client,f"/research-import-conflicts/{receipt['id']}/decisions",body)
    assert decision.status_code==201,decision.text
    assert decision.json()['alias_ownership_changed'] is False
    replay=select(client,selected).json()['items'][0]
    assert replay['status']=='CONFLICT_REVIEW' and replay['adjudication']['current_status']=='ADJUDICATED'
    with database(app.state.var_dir,CATALOG) as c:
        assert aliases==[tuple(r) for r in c.execute('SELECT * FROM external_identifier')]
        assert stored==c.execute('SELECT data FROM library_search_imports WHERE id=?',(receipt['id'],)).fetchone()[0]
        record=json.loads(c.execute('SELECT data FROM source_record WHERE id=?',(decision.json()['source_record_id'],)).fetchone()[0])
        assert record['connector_record']['identifiers']['doi']=='10.1234/fixture'
        assert record['connector_record']['identifiers']['arxiv'].startswith('2401.12345')


def test_relation_event_failure_rolls_back_ledger_and_cas(client,app,monkeypatch):
    from apps.api import library_identity as identity_module
    a=original(client,'rollback-a');b=original(client,'rollback-b')
    ids=source_ids(client,a['id'])+source_ids(client,b['id'])
    def broken(*args,**kwargs):raise __import__('sqlite3').OperationalError('synthetic event failure')
    monkeypatch.setattr(identity_module,'event',broken)
    body={'other_item_id':b['id'],'kind':'SAME_WORK','evidence_source_record_ids':ids,'reason':'Atomicity fixture','expected_version':0}
    r=post(client,f"/research-items/{a['id']}/identity-relations",body);assert r.status_code==503,r.text
    value=identity(client,a['id']);assert value['relations']==[] and value['relation_version']==0
