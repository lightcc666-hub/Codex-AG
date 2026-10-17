"""Independent identity/reparse goldens; synthetic role decisions, no real sample claim."""
import json
from uuid import uuid4
import pytest
from apps.api.core import database
from apps.api.library import CATALOG
from tests.test_library import item,version
from tests.test_library_governance import as_role,adoption_fixture,submit,decide
from tests.test_document_jobs import write,claim,complete,docs


def post(c,p,b,key=None):return c.post('/api/v1'+p,json=b,headers={'Idempotency-Key':key or str(uuid4())})
def original(c,title='Same synthetic title'):
    return item(c,title=title,external_id=None,source_url='https://example.com/'+str(uuid4()),license='SELF-AUTHORED')
def identity(c,a):
    r=c.get('/api/v1/research-items/'+a['id']+'/identity');assert r.status_code==200,r.text
    return r.json()
def relation_body(c,a,b,v=0,kind='SAME_WORK'):
    ids=[x['source_record_id'] for obj in (a,b) for x in identity(c,obj)['fields']['title']['candidates']]
    return {'other_item_id':b['id'],'kind':kind,'evidence_source_record_ids':ids,'reason':'Independent synthetic role decision','expected_version':v}
def merge(c,a,b,v=0,kind='SAME_WORK'):
    r=post(c,f"/research-items/{a['id']}/identity-relations",relation_body(c,a,b,v,kind));assert r.status_code==201,r.text
    return r.json()
def parses(c,app,v):
    result=[]
    for _ in range(2):
        assert write(c,'/document-jobs/parse',{'version_id':v['id']}).status_code==202
        j=claim(c);p=docs.execute_parse(j['payload'],app.state.var_dir);complete(c,j,p);result.append(p)
    return result
def mapping_body(p):return {'old_parse_id':p[0]['id'],'new_parse_id':p[1]['id'],'reason':'Independent actual local reparse','expected_version':0}


def test_independent_equal_titles_stay_distinct_and_real_group_undo_preserves_originals(client,app):
    a=original(client);b=original(client);assert a['id']!=b['id']
    va=version(client,a['id'],content='First immutable source.');vb=version(client,b['id'],content='Second immutable source.')
    assert identity(client,a)['group'] is None
    with database(app.state.var_dir,CATALOG) as c:
        before={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in ['research_item','research_version','source_record','external_identifier']}
    r=merge(client,a,b)
    ga=identity(client,a)['group'];gb=identity(client,b)['group'];assert ga==gb
    assert ga['display_item_id']==a['id'] and set(ga['member_item_ids'])=={a['id'],b['id']}
    assert {v for m in ga['members'] for v in m['version_ids']}=={va['id'],vb['id']}
    assert ga['rights_inherited'] is False and ga['approvals_inherited'] is False
    key=str(uuid4());body={'reason':'Undo actual group projection','expected_version':1}
    u=post(client,f"/identity-relations/{r['id']}/undo",body,key);assert u.status_code==201,u.text
    assert post(client,f"/identity-relations/{r['id']}/undo",body,key).json()==u.json()
    assert post(client,f"/identity-relations/{r['id']}/undo",body).status_code==409
    assert identity(client,a)['group'] is None and identity(client,b)['group'] is None
    with database(app.state.var_dir,CATALOG) as c:
        assert before=={t:[tuple(r) for r in c.execute('SELECT * FROM '+t)] for t in before}


@pytest.mark.parametrize('role',['researcher','viewer','library_worker','research_worker','evaluator'])
def test_independent_owner_only_merge_and_undo_api(client,app,role):
    a=original(client);b=original(client);body=relation_body(client,a,b)
    as_role(client,app,role)
    assert post(client,f"/research-items/{a['id']}/identity-relations",body).status_code==403
    assert post(client,'/identity-relations/missing/undo',{'reason':'denied','expected_version':0}).status_code==403


def test_independent_no_unilateral_evidence_no_transitive_group_no_typed_notice_merge(client,app):
    a,b,c=[original(client) for _ in range(3)]
    bad=relation_body(client,a,b);bad['evidence_source_record_ids']=bad['evidence_source_record_ids'][:1]
    assert post(client,f"/research-items/{a['id']}/identity-relations",bad).status_code==409
    r=merge(client,a,b)
    assert post(client,f"/research-items/{b['id']}/identity-relations",relation_body(client,b,c,1)).status_code==409
    assert post(client,f"/research-items/{a['id']}/identity-relations",relation_body(client,a,b,1,'RETRACTS')).status_code==409
    assert identity(client,c)['group'] is None


def test_independent_merge_undo_does_not_launder_source_retraction_or_break_fixed_adoption(client,app,adoption_fixture):
    from tests.test_cont24_independent import notice,confirm
    a,card,_,_,manifest=adoption_fixture
    application=submit(client,app,adoption_fixture);assert application.status_code==201
    assert decide(client,app,application.json()['id']).status_code==201
    b=original(client);version(client,b['id'],content='Unrelated clean source.')
    report='/api/v1/portfolio-comparisons/'+manifest['id']+'/report';before=client.get(report).json()
    r=merge(client,a,b)
    change=notice(client,app,a,card['version_id']);assert confirm(client,app,change).status_code==201
    g=identity(client,b)['group'];members={m['item_id']:m for m in g['members']}
    assert members[a['id']]['current_eligibility']['eligible'] is False
    assert members[b['id']]['current_eligibility']['eligible'] is True
    assert post(client,f"/identity-relations/{r['id']}/undo",{'reason':'Undo cannot erase retraction','expected_version':1}).status_code==201
    assert client.get('/api/v1/research-adoptions/'+application.json()['id']).json()['current_eligibility']['eligible'] is False
    assert post(client,f"/portfolio-comparisons/{manifest['id']}/reproduce",{}).status_code==409
    after=client.get(report).json();assert after['content']==before['content'] and after['content_sha256']==before['content_sha256']


@pytest.mark.parametrize('old,new',[
    (['A'],['A','A']),(['A B','A'],['A','B']),(['A B'],['A','B','A','B']),(['a b','a','b'],['a b']),(['a b'],['a b','a','b'])])
def test_independent_ambiguous_reparse_never_first_match(old,new):
    from apps.api.library_parse_mapping import difference
    row=lambda i,t:{'id':str(i),'original':t,'anchor':str(i),'page':1}
    result=difference([row('o'+str(i),t) for i,t in enumerate(old)],[row('n'+str(i),t) for i,t in enumerate(new)])
    assert result and all(r['status']=='AMBIGUOUS' for r in result)


def test_independent_mapping_unmatched_denominator_and_changed_numbers_not_guessed():
    from apps.api.library_parse_mapping import difference
    old=[{'id':'a','original':'Return 10% after costs.'},{'id':'b','original':'Missing paragraph.'}]
    new=[{'id':'z','original':'Return 20% before costs.'}]
    result=difference(old,new)
    assert all(r['status']=='UNMAPPED' for r in result)
    assert {i for r in result for i in r['old_segment_ids']}=={'a','b'}


def test_independent_mapping_actual_publication_cas_and_original_parse_unchanged(client,app):
    a=original(client);v=version(client,a['id'],content='Fixed original.\n\nAnother paragraph.');p=parses(client,app,v)
    before=client.get('/api/v1/document-jobs/parses/'+p[0]['id']).json()
    path=f"/research-versions/{v['id']}/parse-mappings";key=str(uuid4());body=mapping_body(p)
    r=post(client,path,body,key);assert r.status_code==201,r.text
    assert post(client,path,body,key).json()==r.json()
    assert post(client,path,{**body,'reason':'changed'},key).status_code==409
    assert post(client,path,body).status_code==409
    assert r.json()['automatic_rebinding'] is False
    assert client.get('/api/v1/document-jobs/parses/'+p[0]['id']).json()==before
    with database(app.state.var_dir,CATALOG) as c:
        stored=json.loads(c.execute('SELECT data FROM library_parse_mappings WHERE id=?',(r.json()['id'],)).fetchone()[0])
        assert set(stored)=={'id','version_id','publication_ref'}


def test_independent_mapping_postcommit_failure_hidden_recovers_single_artifact(client,app,monkeypatch):
    from apps.api import artifact_publication as ap
    a=original(client);v=version(client,a['id'],content='Fixed source.');p=parses(client,app,v)
    path=f"/research-versions/{v['id']}/parse-mappings";prior=ap._publish_committed
    def broken(*args,**kwargs):raise OSError('independent mapping publication fault')
    monkeypatch.setattr(ap,'_publish_committed',broken)
    r=post(client,path,mapping_body(p));assert r.status_code>=500,r.text
    assert client.get('/api/v1'+path).status_code==409
    monkeypatch.setattr(ap,'_publish_committed',prior);ap.recover_publications(app.state.var_dir)
    restored=client.get('/api/v1'+path).json();assert len(restored['items'])==1 and restored['version']==1
    target=app.state.var_dir/restored['items'][0]['publication_ref']['path'];target.chmod(0o600);target.write_text('{}')
    assert client.get('/api/v1/parse-mappings/'+restored['items'][0]['id']).status_code==409
    assert client.get('/api/v1/document-jobs/parses/'+p[0]['id']).status_code==200


def test_independent_concurrent_global_cas_has_one_winner_no_partial_group(client,app):
    from concurrent.futures import ThreadPoolExecutor
    a,b,c,d=[original(client) for _ in range(4)]
    requests=[(f"/research-items/{x['id']}/identity-relations",relation_body(client,x,y)) for x,y in [(a,b),(c,d)]]
    with ThreadPoolExecutor(max_workers=2) as pool:
        result=list(pool.map(lambda pair:post(client,*pair),requests))
    assert sorted(r.status_code for r in result)==[201,409],[r.text for r in result]
    assert sum(identity(client,x)['group'] is not None for x in (a,b,c,d))==2
    assert identity(client,a)['relation_version']==1


def test_independent_catalog_commit_failure_rolls_back_relation_and_version(client,app,monkeypatch):
    import sqlite3
    from apps.api import core
    a,b=original(client),original(client);body=relation_body(client,a,b);prior=core.connect
    class FailCommit:
        def __init__(self,c):self.c=c
        def __getattr__(self,n):return getattr(self.c,n)
        def commit(self):raise sqlite3.OperationalError('independent catalog commit fault')
    monkeypatch.setattr(core,'connect',lambda p:FailCommit(prior(p)) if p.name==CATALOG else prior(p))
    result=post(client,f"/research-items/{a['id']}/identity-relations",body);assert result.status_code>=500,result.text
    monkeypatch.setattr(core,'connect',prior)
    state=identity(client,a);assert state['group'] is None and state['relations']==[] and state['relation_version']==0
    assert post(client,f"/research-items/{a['id']}/identity-relations",body).status_code==201


def test_independent_field_selection_rejects_foreign_candidate_and_arbitrary_value(client,app):
    a,b=original(client,'Paper A'),original(client,'Paper B')
    foreign=identity(client,b)['fields']['title']['candidates'][0]['candidate_id']
    path=f"/research-items/{a['id']}/field-decisions"
    payload={'field':'title','candidate_id':foreign,'reason':'Cannot borrow unrelated metadata','expected_version':0}
    assert post(client,path,payload).status_code==409
    assert post(client,path,{**payload,'candidate_id':None,'value':'Invented title'}).status_code==422
    assert identity(client,a)['version']==0
    r=post(client,path,{**payload,'candidate_id':None});assert r.status_code==201,r.text
    assert identity(client,a)['fields']['title']['selected'] is None
    assert client.get('/api/v1/research-items/'+a['id']).json()['title']=='Paper A'


def test_independent_reparse_mapping_cannot_cross_source_version(client,app):
    a=original(client);va=version(client,a['id'],content='Same literal source.')
    b=original(client);vb=version(client,b['id'],content='Same literal source.')
    pa=parses(client,app,va);pb=parses(client,app,vb)
    r=post(client,f"/research-versions/{va['id']}/parse-mappings",{**mapping_body(pa),'new_parse_id':pb[0]['id']})
    assert r.status_code==409,r.text
    assert client.get(f"/api/v1/research-versions/{va['id']}/parse-mappings").json()['items']==[]


def test_independent_reparse_does_not_rebind_existing_translation_or_review(client,app):
    a=original(client);v=version(client,a['id'],content='The result is not guaranteed.');p=parses(client,app,v)
    as_role(client,app,'researcher')
    r=post(client,f"/research-versions/{v['id']}/translation-editions",{'parse_id':p[0]['id'],'origin':'ASSISTANT_DRAFT',
        'segments':[{'source_segment_id':p[0]['segments'][0]['anchor'],'translation':'结果不保证。'}],
        'terminology_version':'independent','reason':'Synthetic original parse binding','change_kind':'INITIAL','expected_version':0})
    assert r.status_code==201,r.text
    edition=r.json();as_role(client,app,'owner')
    review=post(client,f"/translation-editions/{edition['id']}/reviews",{'decision':'ACCEPT','reason':'Role fixture, not human golden','expected_version':0})
    assert review.status_code==201,review.text
    before=client.get('/api/v1/translation-editions/'+edition['id']).json()
    m=post(client,f"/research-versions/{v['id']}/parse-mappings",mapping_body(p));assert m.status_code==201,m.text
    assert client.get('/api/v1/translation-editions/'+edition['id']).json()==before
    assert before['parse_id']==p[0]['id'] and before['accepted_review']['id']==review.json()['id']


def test_independent_real_published_conflict_cannot_choose_outside_candidate_or_worker_adjudicate(client,app,monkeypatch):
    from tests.test_cont24_retrieval import published,select
    from tests.test_connectors import atom
    a=item(client,title='DOI synthetic work',external_id='doi:10.1234/fixture',source_url='https://example.com/doi',license='SELF-AUTHORED')
    b=item(client,title='arXiv synthetic work',external_id='arxiv:2401.12345',source_url='https://example.com/arxiv',license='SELF-AUTHORED')
    other=original(client)
    selected=published(client,app,monkeypatch,'arxiv',atom());imported=select(client,selected)
    assert imported.status_code==200,imported.text
    receipt=imported.json()['items'][0];assert set(receipt['candidate_item_ids'])=={a['id'],b['id']}
    path=f"/research-import-conflicts/{receipt['id']}/decisions"
    body={'target_item_id':other['id'],'reason':'Outside candidate attack','expected_version':0}
    assert post(client,path,body).status_code==409
    as_role(client,app,'researcher');assert post(client,path,{**body,'target_item_id':a['id']}).status_code==403
    as_role(client,app,'owner')
    with database(app.state.var_dir,CATALOG) as c:
        old=c.execute('SELECT data FROM library_search_imports WHERE id=?',(receipt['id'],)).fetchone()[0]
        aliases=[tuple(r) for r in c.execute('SELECT * FROM external_identifier')]
    key=str(uuid4());body={**body,'target_item_id':a['id']}
    from apps.api import library_identity as module
    import sqlite3
    with database(app.state.var_dir,CATALOG) as c:
        before_sources=[tuple(r) for r in c.execute('SELECT * FROM source_record')]
    prior=module.store
    def fail_after_source(*args,**kwargs):raise sqlite3.OperationalError('independent post-source decision failure')
    monkeypatch.setattr(module,'store',fail_after_source)
    failed=post(client,path,body);assert failed.status_code>=500,failed.text
    monkeypatch.setattr(module,'store',prior)
    with database(app.state.var_dir,CATALOG) as c:
        assert before_sources==[tuple(r) for r in c.execute('SELECT * FROM source_record')]
    assert client.get('/api/v1/research-import-conflicts/'+receipt['id']).json()['decision'] is None
    decided=post(client,path,body,key);assert decided.status_code==201,decided.text
    assert post(client,path,body,key).json()==decided.json()
    assert post(client,path,{**body,'target_item_id':b['id']},key).status_code==409
    assert post(client,path,body).status_code==409
    with database(app.state.var_dir,CATALOG) as c:
        assert c.execute('SELECT COUNT(*) FROM source_record').fetchone()[0]==len(before_sources)+1
    replay=select(client,selected).json()['items'][0]
    assert replay['status']=='CONFLICT_REVIEW' and replay['adjudication']['current_status']=='ADJUDICATED'
    with database(app.state.var_dir,CATALOG) as c:
        assert old==c.execute('SELECT data FROM library_search_imports WHERE id=?',(receipt['id'],)).fetchone()[0]
        assert aliases==[tuple(r) for r in c.execute('SELECT * FROM external_identifier')]
