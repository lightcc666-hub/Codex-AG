"""Isolated engineering package migration/admission; never user deployment."""
import json,sqlite3,tempfile,sys,time,os
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.append(str(Path.cwd()/'tests'))
_import_runtime=tempfile.mkdtemp(prefix='cont39-package-import-')
os.environ['ASHARE_VAR_DIR']=_import_runtime
from apps.api.main import create_app
from apps.api import queue_clock
from scripts import release_packages as packages, application_releases as controller
from scripts.release_processes import start_active,stop_active

archive=Path(sys.argv[1]).resolve()
out=Path('docs/continuation/cont39/evidence/round-4/package-result.json')
inspection=packages.inspect_package(archive)
release_id=inspection['manifest']['release_id']
folder=Path(tempfile.mkdtemp(prefix='cont39-isolated-package-'))
source=folder/'synthetic-prior-schema';app=create_app(source)
from fastapi.testclient import TestClient
from tests.test_cont35_independent import golden, failed, approve
with TestClient(app) as client:
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    make=golden.__wrapped__(client)
    old,_=failed(client,make)
    next_batch=make(7)
    assert approve(client,next_batch).status_code==201
    old_record=client.get('/api/v1/research-failures').json()['items'][0]
    old_budget=client.get('/api/v1/research-batches/'+old['id']).json()['budget']
    from tests.test_cont32_checkpoints import queued,manifest
    from tests.test_document_jobs import write
    doc_job=queued(client);binding=manifest(client,doc_job)
    response=write(client,'/internal/jobs/'+doc_job['id']+'/complete',{
        'worker_id':'document-test-worker','fence':doc_job['fence'],
        'error':'SYNTHETIC_PACKAGE_FIXTURE: no disk failure induced by this package exercise',
        'document_diagnostic':{'stage':'CHECKPOINT_WRITE','unit_key':'segment:1',
         'binding_sha256':binding,'code':'CHECKPOINT_TRANSPORT_UNKNOWN'}},role='research_worker')
    assert response.status_code==200 and response.json()['status']=='FAILED'
    doc_history=client.get('/api/v1/jobs/'+doc_job['id']+'/document-diagnostics').json()
    doc_prefix=client.get('/api/v1/jobs/'+doc_job['id']+'/document-checkpoints').json()
    ds=write(client,'/datasets/demo').json()
    old_baseline=write(client,'/experiments',{'name':'包验收原基线','dataset_id':ds['id'],'strategy':'cash'}).json()
    old_candidate=write(client,'/experiments',{'name':'包验收原候选','dataset_id':ds['id'],'strategy':'equal_weight','commission_rate':'0.002'}).json()
    preview_response=client.get('/api/v1/experiments/reevaluation-preview',params={'baseline_id':old_baseline['id'],'candidate_id':old_candidate['id']})
    assert preview_response.status_code==200,preview_response.text
    preview=preview_response.json()
    pair_response=write(client,'/experiments/reevaluations',{k:preview[k] for k in ('baseline_id','candidate_id','baseline_manifest_hash','candidate_manifest_hash','preview_hash')})
    assert pair_response.status_code==201,pair_response.text
    pair=pair_response.json()
    fixed_experiments={e['id']:client.get('/api/v1/experiments/'+e['id']).json() for e in (old_baseline,old_candidate,pair['baseline'],pair['candidate'])}
    assert all(e['status']=='DRAFT' for e in fixed_experiments.values())
    comparison=client.get('/api/v1/experiments/compare',params={'ids':','.join(fixed_experiments)}).json()
    assert comparison['comparable'] is False and len(comparison['items'])==4
    literature=write(client,'/research-items/imports',{'title':'CONT39包验收自著合成资料','kind':'paper','source_url':'https://example.com/cont39-package','external_id':'cont39-package','license':'SELF-AUTHORED'}).json()
    version=write(client,'/research-items/'+literature['id']+'/versions',{'version':'v1','content':'Self-authored synthetic fixture. Fees reported 0.001. IC rises 0.01 to 0.03; net return falls 0.02 to 0.01. Not real market evidence.','license':'SELF-AUTHORED'}).json()
    evidence=write(client,'/research-items/'+literature['id']+'/evidence',{'version_id':version['id'],'anchor':version['segments'][0]['anchor'],'quote':version['segments'][0]['original'],'claim':'合成来源报告，不是本项目实测','claim_type':'AUTHOR_CLAIM'}).json()
    keys=('market','universe','delisted_samples','frequency','label','prediction_time','adjustment','split','fees','slippage','capital_constraints','benchmark','data_period','out_of_sample')
    fields={key:{'status':'UNKNOWN','value':None,'missing_reason':'合成原文未报告此条件','evidence_ids':[],'authority':'SOURCE_REPORTED'} for key in keys}
    card_body={'version_id':version['id'],'expected_version':0,'predecessor_id':None,'purpose':'INVESTMENT_RESEARCH','fields':fields,'reported_metrics':[],'observation':'未知条件不补零','reason':'包升级前原始审查'}
    first_response=write(client,'/research-items/'+literature['id']+'/comparability-cards',card_body)
    assert first_response.status_code==201,first_response.text
    first=first_response.json()
    fields['fees']={'status':'REPORTED','value':'0.001','missing_reason':None,'evidence_ids':[evidence['id']],'authority':'SOURCE_REPORTED'}
    metrics=[{'metric':key,'baseline_value':baseline,'candidate_value':candidate,'unit':'fraction','evaluation_window':'synthetic illustration only','definition':definition,'evidence_ids':[evidence['id']]} for key,baseline,candidate,definition in [('IC','0.01','0.03','source reported IC'),('NET_RETURN','0.02','0.01','source reported return after costs')]]
    second_response=write(client,'/research-items/'+literature['id']+'/comparability-cards',{**card_body,'expected_version':1,'predecessor_id':first['id'],'reported_metrics':metrics,'reason':'补充原文明确报告的条件和负面观察'})
    assert second_response.status_code==201,second_response.text
    second=second_response.json()
    fixed_cards=client.get('/api/v1/research-items/'+literature['id']+'/comparability-cards').json()
    assert len(fixed_cards['items'])==2 and second['source_reported_observations']==['IC_UP_NET_NOT_IMPROVED']
    fixed_literature_comparison=client.get('/api/v1/research-comparability',params={'ids':first['id']+','+second['id']}).json()
    assert fixed_literature_comparison['ranking_allowed'] is False


    import uuid
    def literature_post(path,body):
        r=client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
        assert r.status_code==201,r.text
        return r.json()
    literature_item=literature_post('/research-items/imports',{'title':'CONT39包安装自著合成来源','kind':'paper','source_url':'https://example.com/cont39-package','external_id':'cont39-package','license':'SELF-AUTHORED'})
    literature_version=literature_post('/research-items/'+literature_item['id']+'/versions',{'version':'v1','content':'SELF-AUTHORED synthetic: fees 0.001; IC baseline 0.01 candidate 0.03; net return baseline 0.02 candidate 0.01. No investment evidence.','license':'SELF-AUTHORED'})
    literature_evidence=literature_post('/research-items/'+literature_item['id']+'/evidence',{'version_id':literature_version['id'],'anchor':literature_version['segments'][0]['anchor'],'quote':literature_version['segments'][0]['original'],'claim':'合成原文声明，不证明真实策略有效','claim_type':'AUTHOR_CLAIM'})
    fields={key:{'status':'UNKNOWN','value':None,'missing_reason':'自著夹具未报告，不补默认值','evidence_ids':[],'authority':'SOURCE_REPORTED'} for key in ('market','universe','delisted_samples','frequency','label','prediction_time','adjustment','split','fees','slippage','capital_constraints','benchmark','data_period','out_of_sample')}
    body={'version_id':literature_version['id'],'expected_version':0,'predecessor_id':None,'purpose':'INVESTMENT_RESEARCH','fields':fields,'reported_metrics':[],'observation':'保留未知及原文，不作排名','reason':'isolated synthetic package exercise'}
    first_card=literature_post('/research-items/'+literature_item['id']+'/comparability-cards',body)
    fields['fees']={'status':'REPORTED','value':'0.001','missing_reason':None,'evidence_ids':[literature_evidence['id']],'authority':'SOURCE_REPORTED'}
    body.update(expected_version=1,predecessor_id=first_card['id'])
    body['reported_metrics']=[{'metric':metric,'baseline_value':a,'candidate_value':b,'unit':'ratio','evaluation_window':'self-authored synthetic sample only','definition':metric+' synthetic declared values','evidence_ids':[literature_evidence['id']]} for metric,a,b in [('IC','0.01','0.03'),('NET_RETURN','0.02','0.01')]]
    second_card=literature_post('/research-items/'+literature_item['id']+'/comparability-cards',body)
    fixed_literature=client.get('/api/v1/research-items/'+literature_item['id']+'/comparability-cards').json()
    assert len(fixed_literature['items'])==2 and second_card['source_reported_observations']==['IC_UP_NET_NOT_IMPROVED']



# Explicit synthetic schema5 fixture; no migration or recovered user data claim.
with closing(sqlite3.connect(source/'business.sqlite')) as c, c:
    c.execute('PRAGMA user_version=5')
    c.execute("UPDATE runtime_controls SET stopped=1,reason='synthetic prior STOP retained' WHERE id=1")
with closing(sqlite3.connect(source/'research_catalog.sqlite')) as c, c:
    c.execute('PRAGMA user_version=2')
# Finish synthetic fixture writes before asserting later byte preservation.
for name in ('business.sqlite','research_catalog.sqlite'):
    with closing(sqlite3.connect(source/name)) as c:
        assert c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]==0
# The actual claim fixture persisted a recent cooperative worker heartbeat.
# Honor the production offline quiet period; never delete or backdate it.
with closing(sqlite3.connect(source/'business.sqlite')) as c:
    last_seen=c.execute('SELECT MAX(last_seen) FROM worker_presence').fetchone()[0]
quiet_started=time.monotonic()
while last_seen is not None and time.time() <= last_seen+91:
    time.sleep(min(10,max(.01,last_seen+91-time.time())))
quiet_elapsed=time.monotonic()-quiet_started
from scripts.release_recovery_facts import facts
source_facts_before=facts(source)
source_credentials_before=(source/'auth_tokens.json').read_bytes()
source_before=(source/'business.sqlite').read_bytes()
install=folder/'installation';(install/'controller').mkdir(parents=True)
entry={key:inspection[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256')}
entry.update(approved=True,application_version='0.39.0-rc.1',approval_provenance_ref='CONT39-authorized-isolated-engineering-only-not-user-deployment')
(install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':{release_id:entry}}))
packages.register_package(install,archive,release_id)
result=controller.initialize_installation(install,approved_release_id=release_id,source_runtime=source,operation_id='isolated-initialize',idempotency_key='isolated-initialize')
assert source_before==(source/'business.sqlite').read_bytes()
assert source_facts_before['digest']==facts(source)['digest']
assert source_credentials_before==(source/'auth_tokens.json').read_bytes()
runtime=install/'generations'/result['activation']['runtime_generation']
with closing(sqlite3.connect(runtime/'business.sqlite')) as c, c:
    c.row_factory=sqlite3.Row
    assert c.execute('PRAGMA user_version').fetchone()[0]==5
    queue_clock.validate_schema(c)
    from apps.api.research_failures import validate_schema, validate_source_schema
    validate_schema(c); validate_source_schema(c)
    from apps.api.research_failure_revisions import validate_schema as validate_revisions
    validate_revisions(c)
    assert json.loads(c.execute('SELECT payload FROM research_failure_records WHERE id=?',(old_record['id'],)).fetchone()[0])==old_record
    assert dict(c.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?',(old['id'],)).fetchone())==old_budget
    assert c.execute('SELECT COUNT(*) FROM research_failure_revisions').fetchone()[0]==0
    assert queue_clock.read_state(c)['status']=='HEALTHY'
    assert c.execute('SELECT stopped,reason FROM runtime_controls WHERE id=1').fetchone()[:]==(1,'synthetic prior STOP retained')
with closing(sqlite3.connect(runtime/'research_catalog.sqlite')) as c, c:
    assert c.execute('PRAGMA user_version').fetchone()[0]==2
    from apps.api.library_index_health import validate_schema,validate_catalog_schema
    validate_schema(c);validate_catalog_schema(c)
started=None
try:
    started=start_active(install)
    assert started['status']=='READY'
    assert started['health']['application_version']=='0.39.0-rc.1'
    assert started['health']['schema_versions']['business.sqlite']==5
    assert started['health']['worker']['release_id']==release_id
    import httpx
    token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
    with httpx.Client(base_url='http://127.0.0.1:'+str(started['port'])+'/api/v1',headers={'Authorization':'Bearer '+token},trust_env=False) as client:
        assert client.get('/jobs/'+doc_job['id']+'/document-diagnostics').json()==doc_history
        assert client.get('/jobs/'+doc_job['id']+'/document-checkpoints').json()==doc_prefix
        response=client.get('/jobs?summary=true');assert response.status_code==200
        assert response.json()['projection']=='summary' and all('result' not in r and 'payload' not in r for r in response.json()['items'])
        observed=client.get('/research-items/'+literature_item['id']+'/comparability-cards')
        assert observed.status_code==200 and observed.json()==fixed_literature
        observed=client.get('/research-comparability',params={'ids':first_card['id']+','+second_card['id']})
        assert observed.status_code==200 and observed.json()['ranking_allowed'] is False
        assert any(field['field']=='fees' and field['status']=='UNKNOWN' for field in observed.json()['comparison_fields'])
        restored_cards=client.get('/research-items/'+literature['id']+'/comparability-cards')
        assert restored_cards.status_code==200 and restored_cards.json()==fixed_cards
        restored_comparison=client.get('/research-comparability',params={'ids':first['id']+','+second['id']})
        assert restored_comparison.status_code==200 and restored_comparison.json()==fixed_literature_comparison
        for identifier,original in fixed_experiments.items():
            observed=client.get('/experiments/'+identifier)
            assert observed.status_code==200 and observed.json()==original
        observed=client.get('/experiments/compare',params={'ids':','.join(fixed_experiments)})
        assert observed.status_code==200 and observed.json()==comparison
        assert all(row['kind']!='backtest' for row in response.json()['items'])


finally:
    stopped=stop_active(install)
assert stopped['status']=='STOPPED'
assert not (runtime/'processes.json').exists()
record={'status':'PASS','scope':'ISOLATED_ENGINEERING_PACKAGE_WITH_SYNTHETIC_SCHEMA5_DIAGNOSTIC_NO_MIGRATION',
        'archive_sha256':inspection['archive_sha256'],'manifest_sha256':inspection['manifest_sha256'],
        'source_worker_quiet_seconds':quiet_elapsed,'old_failure_and_unknown_preserved':True,'source_business_bytes_unchanged':True,'source_database_and_asset_facts_unchanged':True,'source_credentials_unchanged':True,'source_backup_directory_added':True,'source_facts_exclusions':source_facts_before['excluded'],'backup_restored_and_candidate_http_verified':True,
        'business_schema':5,'catalog_schema':2,'prior_stop_preserved':True,'worker_started_and_stopped':True,
        'candidate_health':result.get('candidate_health',result.get('health')),'active_health':started['health'],
        'document_diagnostic_and_prefix_preserved':True,'summary_route_verified_on_installed_package':True,'literature_cards_evidence_history_unknown_and_negative_preserved':True,'paired_draft_lineage_and_originals_preserved':True,'comparison_unknown_and_drafts_preserved':True,'no_backtest_automatically_started':True,'literature_cards_evidence_history_and_negative_observation_preserved':True,'schema_migrations_applied':[],'automatic_restart':False,'user_installation_deployed':False,'live_enabled':False,'isolated_directory':str(folder)}
out.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('active_health','candidate_health')},ensure_ascii=False))
