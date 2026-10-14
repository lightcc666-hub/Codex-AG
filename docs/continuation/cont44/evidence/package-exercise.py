"""Isolated engineering package migration/admission; never user deployment."""
import json,sqlite3,tempfile,sys,time,os,shutil,subprocess
assert shutil.disk_usage('/workspace').free>=8*1024**3, 'Insufficient capacity; retain earlier evidence'
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.append(str(Path.cwd()/'tests'))
temporary=Path('/workspace/cont44-final-temp-attempt-2/tmp');assert temporary.is_dir(), 'Run only under final-gates owned temporary workspace'
os.environ['TMPDIR']=str(temporary);tempfile.tempdir=str(temporary)
_import_runtime=tempfile.mkdtemp(prefix='cont44-package-import-',dir=temporary)
os.environ['ASHARE_VAR_DIR']=_import_runtime
from apps.api.main import create_app
from apps.api import queue_clock
from scripts import release_packages as packages, application_releases as controller
from scripts.release_processes import start_active,stop_active

archive=Path(sys.argv[1]).resolve()
out=Path('docs/continuation/cont44/evidence/round-4/package-result.json')
inspection=packages.inspect_package(archive)
release_id=inspection['manifest']['release_id']
folder=Path(tempfile.mkdtemp(prefix='cont44-isolated-package-',dir=temporary))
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
    literature=write(client,'/research-items/imports',{'title':'CONT44包验收自著合成资料','kind':'paper','source_url':'https://example.com/cont44-package','external_id':'cont44-package','license':'SELF-AUTHORED'}).json()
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

    from tests.test_portfolio_actions_api import versioned_target
    from tests.test_portfolio_research import claim_run,ok
    from apps.api.portfolio_research import execute_portfolio
    target_response,_,portfolio_dates,*_=versioned_target(client,app)
    assert target_response.status_code==201,target_response.text
    fixed_target=target_response.json()
    portfolio_job=claim_run(client,app,fixed_target,portfolio_dates)
    portfolio_result=execute_portfolio(portfolio_job['payload'],app.state.var_dir)
    tx=portfolio_result['report']['transaction_metrics']
    assert tx['status']=='AVAILABLE' and tx['metrics']['fill_count']>0
    assert tx['metrics']['round_trip_count'] is None and tx['metrics']['win_rate'] is None
    completed_portfolio=ok(client,'/internal/jobs/'+portfolio_job['id']+'/complete',{'worker_id':'portfolio-runner','fence':portfolio_job['fence'],'result':portfolio_result},app,'research_worker')
    assert completed_portfolio['status']=='SUCCEEDED'
    fixed_portfolio_report=client.get('/api/v1/portfolios/targets/'+fixed_target['id']+'/report').json()
    assert fixed_portfolio_report['content']==portfolio_result

    from tests.test_portfolio_exits import policies
    from tests.test_comparison_research import claim,complete
    from apps.api.comparison_research import execute_comparison
    fixed_comparison=ok(client,'/portfolio-comparisons',{
        'name':'S1包恢复固定协议','hypothesis':'自著合成软件验收，不是策略有效性',
        'target_id':fixed_target['id'],'end_date':portfolio_dates[70],
        'primary_metric':'TOTAL_RETURN_DIFFERENCE_VS_TRADABLE_EQUAL_WEIGHT',
        'method_known_at':'2024-01-01T00:00:00+08:00','historical_claim':'POST_HOC_TRANSFER',
        'exit_policies':policies(),'uncertainty':{'method':'PAIRED_CIRCULAR_MOVING_BLOCK','block_length':2,'repetitions':50,'seed':7,'confidence':'0.95','minimum_sessions':20},
        'metrics':{'frequency':'DAILY_SESSION','periods_per_year':250,'annualization_method':'GEOMETRIC_PERIOD_COUNT','volatility_scaling':'SQRT_PERIODS','minimum_observations':20}})
    comparison_job=claim(client,app,fixed_comparison)
    comparison_result=execute_comparison(comparison_job['payload'],source)
    assert complete(client,app,comparison_job,comparison_result).status_code==200
    fixed_comparison_bundle=client.get('/api/v1/portfolio-comparisons/'+fixed_comparison['id']+'/bundle').json()
    assert len(fixed_comparison_bundle['report']['content']['comparison']['metrics_by_arm'])==5

    from tests.test_cont42_report_governance import prepared, POLICY
    from tests.test_cont44_first_trial import register_trial
    from tests.test_walkforward_research import development
    from apps.api.portfolio_research import read_object
    first_trial,_,_=register_trial(client)
    research_plan=read_object(source,first_trial['plan_id'],'wf_plan')
    development(client,app,research_plan)
    research_binding=client.get('/api/v1/walk-forward-plans/'+research_plan['id']+'/report-policy').json()
    research_input={'plan_id':research_plan['id'],'arm':'candidate','period':'MONTHLY','period_date':first_trial['period_date']}
    enhanced_research_policy=ok(client,'/research-report-policies',{**POLICY,'fee_basis':'BEFORE_FEES_DIAGNOSTIC','benchmark_mode':'EQUAL_WEIGHT'})
    research_binding=ok(client,'/walk-forward-plans/'+research_plan['id']+'/report-policy',{'policy_id':enhanced_research_policy['id'],'expected_head_sha256':research_binding['head_sha256'],'reason':'CONT44 fixed monthly diagnostic policy'})
    research_input={**research_input,'period':'MONTHLY'}
    research_preview=ok(client,'/research-reports/preview',research_input)
    saved_research=ok(client,'/research-reports',{**research_input,'expected_preview_sha256':research_preview['preview_sha256']})
    fixed_research=client.get('/api/v1/research-reports/'+saved_research['id']).json()
    assert fixed_research['content']['period']=='MONTHLY'
    assert fixed_research['content']['policy']['fee_basis']=='BEFORE_FEES_DIAGNOSTIC'
    assert fixed_research['content']['policy']['benchmark_mode']=='EQUAL_WEIGHT'
    assert fixed_research['content']['official_evaluation_fee_basis']=='AFTER_COST'
    assert fixed_research['content']['analysis']['positions']['schema_version']=='position-cycles-v1'
    review_body={'expected_head_sha256':None,'assessment':'OBSERVATION_ONLY','findings':'Synthetic monthly cost and position-cycle observations','next_actions':'Continue independent research without promotion','reason':'Preserve initial monthly governance evidence'}
    review_head=ok(client,'/research-reports/'+saved_research['id']+'/monthly-reviews',review_body)
    review_head=ok(client,'/research-reports/'+saved_research['id']+'/monthly-reviews',{**review_body,'expected_head_sha256':review_head['head_sha256'],'assessment':'NEEDS_INVESTIGATION','reason':'Append follow-up while retaining initial observation'})
    fixed_monthly_reviews=client.get('/api/v1/research-reports/'+saved_research['id']+'/monthly-reviews').json()
    assert len(fixed_monthly_reviews['items'])==2 and fixed_monthly_reviews['promotion_authorized'] is False
    disabled_policy=ok(client,'/research-report-policies',{**POLICY,'enabled_periods':[]})
    ok(client,'/walk-forward-plans/'+research_plan['id']+'/report-policy',{'policy_id':disabled_policy['id'],'expected_head_sha256':research_binding['head_sha256'],'reason':'Package preserve disabled new reports and history'})
    fixed_research_binding=client.get('/api/v1/walk-forward-plans/'+research_plan['id']+'/report-policy').json()
    fixed_first_trial=client.get('/api/v1/first-trial/'+first_trial['id']).json()
    assert fixed_first_trial['job']['status']=='SUCCEEDED'
    assert saved_research['id'] in fixed_first_trial['report_ids']
    assert any(e.get('actual_fills') for e in fixed_research['content']['analysis']['positions']['exit_explanations'])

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
entry.update(approved=True,application_version='0.44.0-rc.1',approval_provenance_ref='CONT44-authorized-isolated-engineering-only-not-user-deployment')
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
    assert started['health']['application_version']=='0.44.0-rc.1'
    assert started['health']['schema_versions']['business.sqlite']==5
    assert started['health']['worker']['release_id']==release_id
    import httpx
    token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
    with httpx.Client(base_url='http://127.0.0.1:'+str(started['port'])+'/api/v1',headers={'Authorization':'Bearer '+token},trust_env=False) as client:
        assert client.get('/jobs/'+doc_job['id']+'/document-diagnostics').json()==doc_history
        assert client.get('/jobs/'+doc_job['id']+'/document-checkpoints').json()==doc_prefix
        response=client.get('/jobs?summary=true');assert response.status_code==200
        assert response.json()['projection']=='summary' and all('result' not in r and 'payload' not in r for r in response.json()['items'])
        restored_cards=client.get('/research-items/'+literature['id']+'/comparability-cards')
        assert restored_cards.status_code==200 and restored_cards.json()==fixed_cards
        restored_comparison=client.get('/research-comparability',params={'ids':first['id']+','+second['id']})
        assert restored_comparison.status_code==200 and restored_comparison.json()==fixed_literature_comparison
        restored_portfolio=client.get('/portfolios/targets/'+fixed_target['id']+'/report')
        assert restored_portfolio.status_code==200 and restored_portfolio.json()==fixed_portfolio_report
        restored_bundle=client.get('/portfolio-comparisons/'+fixed_comparison['id']+'/bundle')
        assert restored_bundle.status_code==200 and restored_bundle.json()==fixed_comparison_bundle
        before_jobs=client.get('/jobs?summary=true').json()
        assert client.get('/first-trial/'+first_trial['id']).json()==fixed_first_trial
        caps=client.get('/reconstruction/capabilities');assert caps.status_code==200 and len(caps.json()['families'])==6
        exported_unified=client.get('/reconstruction/PERIOD_REPORT/'+saved_research['id']+'/bundle')
        assert exported_unified.status_code==200,exported_unified.text
        restored_unified=exported_unified.json()
        assert client.get('/jobs?summary=true').json()==before_jobs
        assert client.get('/research-reports/'+saved_research['id']).json()==fixed_research
        assert client.get('/research-reports/'+saved_research['id']+'/monthly-reviews').json()==fixed_monthly_reviews
        assert client.get('/walk-forward-plans/'+research_plan['id']+'/report-policy').json()==fixed_research_binding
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
with closing(sqlite3.connect(runtime/'business.sqlite')) as c:
    assert c.execute('SELECT stopped,reason FROM runtime_controls WHERE id=1').fetchone()==(1,'synthetic prior STOP retained')
unified_path=out.parent/'package-unified-bundle.json';unified_path.write_text(json.dumps(restored_unified,ensure_ascii=False,indent=2)+'\n')
(out.parent/'package-unified-trusted.sha256').write_text(restored_unified['bundle_sha256']+'\n')
unified_result_path=out.parent/'package-unified-result.json';assert not unified_result_path.exists()
installed_code=install/'releases'/release_id
with (out.parent/'package-unified-cli.log').open('w') as stream:
    replayed=subprocess.run([sys.executable,str(installed_code/'scripts/replay-experiment-bundle.py'),str(unified_path.resolve()),'--expected-sha256',restored_unified['bundle_sha256'],'--output',str(unified_result_path.resolve())],cwd=installed_code,stdout=stream,stderr=subprocess.STDOUT,env=dict(os.environ,PYTHONPATH=''))
assert replayed.returncode==0,'Installed unified CLI failed; retained log'
unified_result=json.loads(unified_result_path.read_text())
assert unified_result['status']=='EXACT' and unified_result['governance']['status']=='VERIFIED' and unified_result['numerical']['status']=='EXACT'
assert unified_result['whole_experiment_reconstructed'] is False and unified_result['live_authorized'] is False
record={'status':'PASS','scope':'ISOLATED_ENGINEERING_PACKAGE_WITH_SYNTHETIC_SCHEMA5_DIAGNOSTIC_NO_MIGRATION',
        'archive_sha256':inspection['archive_sha256'],'manifest_sha256':inspection['manifest_sha256'],
        'source_worker_quiet_seconds':quiet_elapsed,'old_failure_and_unknown_preserved':True,'source_business_bytes_unchanged':True,'source_database_and_asset_facts_unchanged':True,'source_credentials_unchanged':True,'source_backup_directory_added':True,'source_facts_exclusions':source_facts_before['excluded'],'backup_restored_and_candidate_http_verified':True,
        'business_schema':5,'catalog_schema':2,'prior_stop_preserved':True,'worker_started_and_stopped':True,
        'candidate_health':result.get('candidate_health',result.get('health')),'active_health':started['health'],
        'first_trial_actual_development_and_monthly_report_restored':True,'first_trial_id':first_trial['id'],'first_trial_report_id':saved_research['id'],'unified_capability_family_count':6,'unified_export_and_installed_cli_reconstruction':'EXACT','no_jobs_started_by_restored_reads_or_export':True,'monthly_review_append_history_preserved':True,'monthly_policy_cost_position_and_equal_weight_preserved':True,'research_report_and_disabled_policy_history_preserved':True,'document_diagnostic_and_prefix_preserved':True,'summary_route_verified_on_installed_package':True,'registered_comparison_protocol_report_and_research_chain_preserved':True,'portfolio_transaction_metrics_and_source_preserved':True,'literature_cards_evidence_history_unknown_and_negative_preserved':True,'paired_draft_lineage_and_originals_preserved':True,'comparison_unknown_and_drafts_preserved':True,'no_backtest_automatically_started':True,'schema_migrations_applied':[],'automatic_restart':False,'user_installation_deployed':False,'live_enabled':False,'isolated_directory':str(folder)}
out.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('active_health','candidate_health')},ensure_ascii=False))
