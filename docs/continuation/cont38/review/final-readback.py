"""Read-only final artifact verification; never starts tests or services."""
import hashlib,json,sys,zipfile,subprocess,xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT/'scripts'))
from check_evidence import check_record,source_files
base=ROOT/'docs/continuation/cont38'; evidence=base/'evidence/round-4'
labels=['final-backend','final-browser','final-build','final-frontend','final-package']
freeze=json.loads((base/'planning/final-source.json').read_text()); checks={}
for name in labels:
 p=evidence/(name+'.json');d=json.loads(p.read_text());checks[name]={**check_record(p,ROOT),'source_sha256':d['source_sha256'],'elapsed_seconds':d['elapsed_seconds'],'command':d['command']}
 assert checks[name]['status']=='PASS' and d['source_sha256']==freeze['source_sha256'],name
assert source_files(ROOT)==freeze['files']
payload=json.loads((base/'planning/final-payload-inputs.json').read_text())
assert all(hashlib.sha256((ROOT/k).read_bytes()).hexdigest()==v for k,v in payload.items())
release=json.loads((ROOT/'RELEASE.json').read_text())
prior=json.loads((base/'planning/RELEASE-v37-before-update.json').read_text())
parent=release['parent_git_commit']
assert prior==json.loads(subprocess.check_output(['git','show',parent+':RELEASE.json'],cwd=ROOT))
original=ROOT/'docs/releases/original-delivered-RELEASE.json'
assert original.read_bytes()==subprocess.check_output(['git','show',parent+':docs/releases/original-delivered-RELEASE.json'],cwd=ROOT)
assert release['version']==(ROOT/'VERSION').read_text().strip()=='0.38.0-rc.1'
assert '0.38.0-rc.1' in (ROOT/'README.md').read_text().splitlines()[0]
for key in ('requirements','newly_completed','whole_prd_complete','external_model_calls','windows_verified','windows_controller_enabled','real_forward_days','live_enabled','automatic_business_resume','verification_status_semantics','requirements_semantics','schema_package_scope'):
 assert release[key]==prior[key],key
assert release['checks']['backend_evidence']==['docs/continuation/cont38/evidence/round-4/final-backend.json']
metadata_semantics={'previous_release_matches_parent':True,'original_delivered_bytes_preserved':True,'prior_release_version':prior['version'],'current_release_version':release['version'],'changed_keys':sorted(key for key in release.keys()|prior.keys() if release.get(key)!=prior.get(key)),'meaning':'Current candidate pointer advances; previous and original delivered metadata retained; validation truth is final evidence, not immutable candidate status.'}
backend=json.loads((evidence/(labels[0]+'.json')).read_text())
assert all(backend['data_inputs'].get(k)==payload[k] for k in ('VERSION','RELEASE.json'))
x=ET.parse(evidence/(labels[0]+'.xml')); cases=x.findall('.//testcase'); suites=x.findall('.//testsuite')
assert len(cases)==2359 and not x.findall('.//failure') and not x.findall('.//error') and not x.findall('.//skipped')
independent=sum('test_cont38_independent' in c.attrib['classname'] for c in cases)
crash=sum('test_cont37_capacity' in c.attrib['classname'] for c in cases)
assert independent==25 and crash==2
history={}
def retained(label, parent, hashes):
 verified={}
 for name,expected in hashes.items():
  path=(parent/name).resolve()
  assert path.is_relative_to(ROOT),name
  actual=hashlib.sha256(path.read_bytes()).hexdigest()
  assert actual==expected,('retained history changed',name)
  verified[str(path.relative_to(ROOT))]=actual
 history[label]={'file_count':len(verified),'files':verified}
retained('cont38_development',base,json.loads((base/'planning/retained-development-failures.json').read_text()))
pkg=json.loads((evidence/'package-inspection.json').read_text());archive=Path(json.loads((evidence/'final-package.json').read_text())['command'][-1])
assert hashlib.sha256(archive.read_bytes()).hexdigest()==pkg['archive_sha256']
with zipfile.ZipFile(archive) as z:
 for f in pkg['manifest']['file_manifest']:
  b=z.read(f['path']);assert b==(ROOT/f['path']).read_bytes() and hashlib.sha256(b).hexdigest()==f['sha256'] and len(b)==f['size']
browser_files=sorted((evidence/'browser-final').glob('*summary.json'))
browser=[json.loads(p.read_text()) for p in browser_files]
assert len(browser)==36 and all(v['status']=='PASS' for v in browser)
flow_count=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in browser)
assert flow_count==166
lifecycle=json.loads((evidence/'browser-final/lifecycle-managed.json').read_text())
assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
browser_dir=evidence/'browser-final'
storage_lifecycle=json.loads((browser_dir/'cont37-storage-lifecycle.json').read_text())
assert storage_lifecycle['status']=='PASS' and storage_lifecycle['api_thread_exited'] and storage_lifecycle['workers_reaped'] and storage_lifecycle['port_closed']
assert len(storage_lifecycle['worker_exitcodes'])==2 and all(v is not None for v in storage_lifecycle['worker_exitcodes'])
storage=json.loads((browser_dir/'cont37-storage-native-evidence.json').read_text())
assert storage['status']=='PASS' and 13 in storage['native_sqlite_errorcodes']
assert storage['limits'] and all(v['page_count']==v['max_page_count'] for v in storage['limits'])
assert storage['prefix_preserved'] and storage['diagnostic_preserved'] and storage['stop_and_budget_preserved'] and storage['final_attempt']==2
assert len(storage['old_prefix_sha256'])==2
assert storage['unknown_reservation']['actual_cents'] is None and storage['unknown_reservation']['status']=='RESERVED'
storage_ui=json.loads((browser_dir/'cont37-storage-browser-summary.json').read_text())
assert storage_ui['status']=='PASS' and storage_ui['final_attempt']==2 and not storage_ui['page_errors']
assert len(storage_ui['history'])==1
observed=storage_ui['history'][0]['diagnostic']
assert observed['stage']=='CHECKPOINT_WRITE' and observed['unit_key']=='segment:2' and observed['code']=='DOCUMENT_CHECKPOINT_STORAGE_FULL' and observed['outcome']=='UNKNOWN'
package_result=json.loads((evidence/'package-result.json').read_text())
assert package_result['status']=='PASS' and package_result['archive_sha256']==pkg['archive_sha256'] and package_result['manifest_sha256']==pkg['manifest_sha256']
assert package_result['schema_migrations_applied']==[] and pkg['manifest']['migrations']==[]
assert package_result['business_schema']==5 and package_result['catalog_schema']==2
for flag in ('old_failure_and_unknown_preserved','source_business_bytes_unchanged','source_database_and_asset_facts_unchanged','source_credentials_unchanged','backup_restored_and_candidate_http_verified','prior_stop_preserved','worker_started_and_stopped','document_diagnostic_and_prefix_preserved','summary_route_verified_on_installed_package','paired_draft_lineage_and_originals_preserved','comparison_unknown_and_drafts_preserved','no_backtest_automatically_started'):
 assert package_result[flag],flag
for flag in ('automatic_restart','user_installation_deployed','live_enabled'):
 assert package_result[flag] is False,flag
job_details=json.loads((browser_dir/'cont37-job-details-browser-summary.json').read_text())
assert job_details['status']=='PASS' and not job_details['page_errors']
measured=job_details['measurements']; selected=measured['selected_job']
assert len(selected['canonical_sha256'])==64 and all(c in '0123456789abcdef' for c in selected['canonical_sha256'])
assert measured['closed']['job_json_nodes']==measured['reclosed']['job_json_nodes']==0 and measured['open']['job_json_nodes']==1
assert measured['oracle_full_list_bytes']>measured['summary_list_bytes'] and selected['full_json_characters']>0
assert {'explicit-open-fetches-complete-single-job-with-equal-canonical-hash','close-unmounts-complete-json','reopen-refetches-full-detail-without-truncation'}<=set(job_details['flows'])
network=json.loads((browser_dir/'cont37-job-details-network.json').read_text())
assert sum(v['path']=='/api/v1/jobs/'+selected['id'] for v in network)==2
assert sum(v['path']=='/api/v1/jobs?summary=true' for v in network)>=2
assert all(v['method']=='GET' and v['path'] in ('/api/v1/jobs?summary=true','/api/v1/jobs/'+selected['id']) for v in network)
# Full job body is deliberately not duplicated as a huge evidence artifact.
# The frozen executed browser script compares deep equality and SHA at each open;
# its recorded selected digest + successful assertions are the retained evidence.
comparison=json.loads((browser_dir/'cont38-experiment-comparison-browser-summary.json').read_text())
assert comparison['status']=='PASS' and not comparison['page_errors'] and len(comparison['flows'])==11
expected_flows={
 'actual-worker-completed-synthetic-baseline-and-negative-cost-candidate',
 'different-fees-not-comparable-and-real-failed-column-retained',
 'draft-column-retained-without-invented-metrics',
 'complete-effective-config-preview-with-explicit-unchecked-confirmation',
 'changing-pair-or-reloading-discards-preview-and-confirmation',
 'viewer-cannot-create-paired-reevaluation',
 'explicit-confirmation-creates-two-drafts-no-jobs-or-original-mutation',
 'each-new-draft-explicitly-started-through-original-ui-and-real-worker',
 'completed-pair-control-fields-match-method-differences-and-negative-result-remain-no-winner',
 'original-configs-manifests-reports-and-failure-preserved','STOP-and-live-unchanged'}
assert set(comparison['flows'])==expected_flows
observations=comparison['evidence']; compared=observations['final_comparison']
assert len(observations['original_ids'])==4 and len(observations['original_jobs'])==3
assert len(observations['pair_ids'])==2 and len(observations['new_jobs'])==2
assert not set(observations['original_ids']) & set(observations['pair_ids'])
for checksum in [observations['original_facts_sha256'],observations['preview_hash'],*observations['original_report_sha256']]:
 assert len(checksum)==64 and all(char in '0123456789abcdef' for char in checksum)
assert compared['comparable'] is True and compared['conclusion']=='INCONCLUSIVE' and 'ranking' not in compared
assert {item['id'] for item in compared['items']}==set(observations['pair_ids'])
assert all(item['report_state']=='READY' and item['status']=='COMPLETED' for item in compared['items'])
assert all(field['status']=='MATCH' for field in compared['comparison_fields'])
assert next(field for field in compared['method_differences'] if field['field']=='strategy')['status']=='DIFFERENT'
from decimal import Decimal
assert any(Decimal(item['metrics']['total_return'])<0 for item in compared['items'])
additional={'storage_lifecycle':storage_lifecycle,'native_capacity':storage,'storage_diagnostic':observed,
 'package_preservation':package_result,'job_details':job_details,'job_network_checked':True,
 'job_hash_evidence_scope':'Executed frozen browser deep-equality/hash assertions; full body not independently rehashed from a saved artifact',
 'cont38_comparison':comparison,
 'cont38_original_preservation_evidence_scope':'Executed frozen browser original facts/report equality assertions and recorded SHA256; original full bodies not separately saved for independent rehash'}
result={'browser':{'scripts':len(browser),'flows':flow_count,'cleanup_confirmed':True},'status':'PASS','reviewer':'/root/revision_ui', 'review_separation':{'api_permission_review':'revision_ui (not API author)','ui_review':'root (UI author is revision_ui)','independent_tests':'final_qa authored 25 cases; agent interrupted by model-capacity failures; this script verifies final full-suite inclusion without claiming final_qa signed this readback'},'scope':'Frozen CONT38 bounded engineering acceptance; not whole PRD or live readiness','source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),'records':checks,'backend':{'testcases':len(cases),'failures':0,'errors':0,'skipped':0,'independent_cont38':independent,'actual_capacity_scenarios':crash,'suite_seconds':suites[0].attrib.get('time')},'metadata_semantics':metadata_semantics,'payload_root_hashes':payload,'package':{'archive_sha256':pkg['archive_sha256'],'manifest_sha256':pkg['manifest_sha256'],'payload_count':len(pkg['manifest']['file_manifest']),'all_match_workspace':True,'trusted':pkg['trusted']},'retained_history':history,'specific_acceptance':additional,'acceptance_limits':['P038, Q20 and P036 remain partial; paired reevaluation only, not general clone lineage','Windows and real external interfaces unverified','Synthetic data does not establish strategy efficacy or forward observation','live disabled','Historical v36/v37 queue-clock diagnosis remains linked in ../cont37/CHECKPOINT.md; no new causality claim']}
(base/'review/final-evidence-verification.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({'status':result['status'],'backend':result['backend'],'source_sha256':result['source_sha256']},indent=2))
