"""Prepare 15 current API cases and nine actual final CONT53 browser exports.
Plan by default. Does not run services, tests, CLIs or delete anything.
"""
from pathlib import Path
import argparse,datetime,hashlib,json,re
from package_common import ROOT,verify_freeze,walk
from feature_inputs import feature_cases
from change_inputs import change_cases
FREEZE=None
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def check(condition,message):
    if not condition:raise SystemExit(message)
def read(path,limit=32*1024**2):
    check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT),'Missing or unsafe evidence: '+str(path))
    check(path.stat().st_size<=limit,'Oversize evidence: '+str(path))
    return json.loads(path.read_text(encoding='utf-8'))
def frozen_source_identity():
    f=verify_freeze(FREEZE)
    return f['source_sha256'],sha(FREEZE)
def main():
    global FREEZE
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--final-round',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--freeze',type=Path,required=True);p.add_argument('--execute',action='store_true');a=p.parse_args();FREEZE=a.freeze.resolve()
    final=a.final_round.resolve();output=a.output.resolve();browser=final/'browser'
    check(final.is_relative_to(ROOT/'docs/continuation/cont54/evidence'),'Final round must be CONT53 evidence')
    check(output.is_relative_to(ROOT/'docs/continuation/cont54/evidence'),'Output must be CONT53 evidence')
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','cases':29,'output':str(output)}));return
    check(not output.exists() and not output.is_symlink(),'Output exists; preserve it')
    source_hash,freeze_sha=frozen_source_identity()
    fresh=final/'current-reconstruction-inputs'
    receipt=read(fresh/'export-receipt.json');exported=read(fresh/'trusted-inputs.json')
    check(receipt['status']=='PASS' and receipt['source_sha256']==exported['source_sha256']==source_hash,'Current export did not complete against final source')
    exporter=Path(__file__).parent/'export-current-package-inputs.py'
    check(receipt['helper_sha256']==sha(exporter) and receipt['freeze_sha256']==sha(FREEZE),'Exporter/freeze identity changed')
    cases=exported['cases'];check(len(cases)==15 and len({c['name'] for c in cases})==15,'Require15 actual new research cases')
    fresh_evidence=[fresh/'export-receipt.json',fresh/'trusted-inputs.json',exporter,Path(__file__)]
    for case in cases:
        path=Path(case['path']);anchor_path=Path(case['anchor_path']);read(path);anchor=read(anchor_path)
        check(path.parent==fresh and anchor_path.parent==fresh,'Current exports must use dedicated runtime evidence')
        check(sha(path)==case['input_file_sha256'] and anchor['sha256']==case['expected_sha256'] and anchor['source_sha256']==source_hash,'Current export anchor mismatch')
        check(case['input_scope']=='CURRENT_FROZEN_SOURCE_AUTHENTICATED_API_EXPORT','Current input scope required')
        fresh_evidence.extend([path,anchor_path])
    coordinator=read(final/'final-browser-coordinator.json');execution=read(final/'final-browser.json')
    check(coordinator.get('status')=='PASS' and coordinator.get('exit_code')==0 and coordinator.get('finished_at'),'Final browser coordinator not complete')
    check(execution.get('exit_code')==0 and execution.get('finished_at'),'Final browser not complete')
    check(execution['source_sha256']==coordinator['source_sha256']==source_hash,'Browser not current final source')
    check(execution['log_sha256']==sha(final/'final-browser.log'),'Browser log changed')
    check(coordinator.get('inputs_unchanged') is True and execution.get('inputs_unchanged') is True,'Freeze checks incomplete')
    check(coordinator['freeze_sha256']==execution['freeze_sha256']==sha(FREEZE),'Browser freeze differs')
    built=read(final/'final-dist.json')
    check(built['source_sha256']==source_hash and built['freeze_sha256']==sha(FREEZE),'Final build identity differs')
    check(built['files']=={str(p.relative_to(ROOT)):sha(p) for p in walk(ROOT/'apps/web/dist')},'Final dist changed')
    summary_path=browser/'cont49-browser-summary.json';summary=read(summary_path)
    check(summary.get('status')=='PASS' and summary.get('actual_backend') is True and summary.get('mode')=='LOCAL_SIM','Actual final browser required')
    evidence=fresh_evidence+[FREEZE,summary_path,final/'final-browser-coordinator.json',final/'final-browser.json',final/'final-browser.log']
    for name,kind,filename,anchorname,summaryname in (
        ('account-history','ACCOUNT','cont47-account-history.json','cont47-account-external-anchor.json','cont47-browser-summary.json'),
        ('monthly-history','MONTH_HISTORY','cont47-monthly-history.json','cont47-monthly-history-external-anchor.json','cont47-browser-summary.json'),
        ('research-integration','INTEGRATION','cont48-integration-history.json','cont48-independent-anchor.json','cont48-browser-summary.json')):
        path=browser/filename;anchor_path=browser/anchorname;sp=browser/summaryname
        value=read(path,16*1024**2);anchor=read(anchor_path,65536);bs=read(sp);snapshot=value['snapshot']
        check(bs['status']=='PASS' and bs['actual_backend'] is True,'Current browser journey not successful')
        expected=anchor['sha256'];canonical=value['canonical_snapshot_json']
        check(json.loads(canonical)==snapshot and hashlib.sha256(canonical.encode()).hexdigest()==expected==value['expected_sha256'],'Current browser anchor mismatch')
        check(anchor['origin']==('AUTHENTICATED_EXPORT_UI' if kind=='INTEGRATION' else 'AUTHENTICATED_EXPORT_RESPONSE'),'Wrong browser anchor source')
        if kind=='ACCOUNT':check(snapshot['account']['id']==bs['account_id'],'Wrong account download')
        else:check(snapshot['account_id']==bs['account_id'],'Wrong history download')
        if kind=='INTEGRATION':check(snapshot['binding_id']==bs['binding_id'],'Wrong binding download')
        cases.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
        evidence.extend([path,anchor_path,sp])
    snapshots={}
    for name,kind,fmt,status,key in (
        ('period-report','PERIOD_REPORT','local-account-period-v1','VERIFIED_HISTORICAL_PERIOD_REPORT','verified_report'),
        ('period-history','PERIOD_HISTORY','local-account-period-history-v1','VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY','verified_history')):
        path=browser/('cont49-'+name+'.json');anchor_path=browser/('cont49-'+name+'-anchor.json')
        value=read(path,16*1024**2);anchor=read(anchor_path,65536);expected=anchor['sha256']
        check(anchor.get('origin')=='AUTHENTICATED_EXPORT_UI' and isinstance(expected,str) and re.fullmatch('[a-f0-9]{64}',expected),'Independent UI anchor required')
        canonical=value['canonical_snapshot_json'];snapshot=json.loads(canonical)
        check(snapshot==value['snapshot'],'Canonical/transport mismatch')
        check(hashlib.sha256(canonical.encode()).hexdigest()==expected==value['expected_sha256'],'External anchor mismatch')
        check(snapshot['format_version']==fmt and snapshot['account_id']==summary['account_id'],'Wrong final browser download identity')
        check(snapshot['authority']['current_authority_restored'] is False and snapshot['authority']['live_authorized'] is False and snapshot['authority']['promotion_approved'] is False,'Authority escalation')
        verified=summary[key]
        check(verified['status']==status and verified['expected_sha256']==expected and verified['current_authority_restored'] is False,'Browser verification does not match downloaded evidence')
        if kind=='PERIOD_HISTORY':
            check(verified['supersedes_reference_verified'] is True and verified['report_count']>=1,'History reference verification required')
        snapshots[kind]=snapshot
        cases.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT_UI','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
        evidence.extend([path,anchor_path])
    history=snapshots['PERIOD_HISTORY'];report=snapshots['PERIOD_REPORT']
    matches=[r for r in history['reports'] if r['id']==summary['report_id']]
    check(len(matches)==1 and matches[0]['snapshot']==report and matches[0]['expected_sha256']==cases[-2]['expected_sha256'],'Report is not in downloaded full history')
    check(history['manifest']==[{'id':r['id'],'expected_sha256':r['expected_sha256']} for r in history['reports']],'History inventory differs')
    page_path=browser/'cont50-continuity-bundle.json';page_anchor_path=browser/'cont50-continuity-anchor.json';page_summary_path=browser/'cont50-ui-summary.json'
    page=read(page_path,16*1024**2);anchor=read(page_anchor_path,65536);bs=read(page_summary_path)
    expected=anchor['sha256'];canonical=page['canonical_bundle_json']
    check(anchor['origin']=='AUTHENTICATED_EXPORT_UI' and re.fullmatch('[0-9a-f]{64}',expected),'Independent data continuity anchor required')
    check(json.loads(canonical)==page['bundle'] and hashlib.sha256(canonical.encode()).hexdigest()==expected==page['bundle_sha256'],'Data continuity canonical/anchor mismatch')
    check(bs['status']=='PASS' and bs['actual_backend'] is True and bs['mode']=='SYNTHETIC_PAGED','Current synthetic browser journey required')
    check(bs['bundle_sha256']==expected and bs['report_status']=='COMPLETED' and bs['report_replay_status']=='EXACT','Complete browser research replay required')
    cases.append({'name':'data-continuity','kind':'DATA_CONTINUITY','path':str(page_path),'expected_sha256':expected,'anchor_path':str(page_anchor_path),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT_UI','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
    evidence.extend([page_path,page_anchor_path,page_summary_path])
    check(len(cases)==21 and len({c['name'] for c in cases})==21,'Exact21 cases required')
    protocol_summary_path=browser/'cont51-browser-summary.json';protocol_summary=read(protocol_summary_path)
    check(protocol_summary['status']=='PASS' and protocol_summary['actual_backend'] is True and protocol_summary['synthetic'] is True and protocol_summary['live_enabled'] is False,'Current real synthetic protocol browser required')
    check(protocol_summary['blind_status']=='NOT_ESTABLISHED','Must not imply blind preregistration')
    results=protocol_summary['results']
    check(len(results)==2 and {r['family'] for r in results}=={'MODEL','WALKFORWARD'},'Require both current protocol families')
    evidence.append(protocol_summary_path)
    for result in results:
        family=result['family'];name='prerun-'+family.lower()
        path=browser/('cont51-'+family.lower()+'-bundle.json');anchor_path=browser/('cont51-'+family.lower()+'-anchor.json')
        check(Path(result['file']).resolve()==path.resolve(),'Protocol browser download path mismatch')
        value=read(path,16*1024**2);anchor=read(anchor_path,65536);expected=anchor['sha256']
        check(re.fullmatch('[0-9a-f]{64}',expected) and anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']==family and anchor['id']==result['id'],'Independent authenticated export anchor required')
        check(expected==result['anchor']==value['bundle_sha256'],'Protocol download anchor mismatch')
        canonical=value['canonical_bundle_json'];bundle=json.loads(canonical)
        check(hashlib.sha256(canonical.encode()).hexdigest()==expected,'Protocol canonical digest mismatch')
        check(bundle['family']==family and bundle['scope']=='DEVELOPMENT' and bundle['identifier']==result['id'],'Unexpected protocol reconstruction scope')
        inner=bundle if family=='MODEL' else bundle['inputs']['envelope']['bundle']
        protocol=inner['inputs']['prediction_protocol'];evaluation=inner['expected']['prediction_evaluation']
        check(protocol['version']=='pre-run-prediction-protocol-v1' and protocol['semantics']=='PRE_RUN_FROZEN_NOT_HISTORICAL_BLIND' and protocol['blind_status']=='NOT_ESTABLISHED','Wrong preregistration semantics')
        check(protocol['family']==family and protocol['scope']==('TEST' if family=='MODEL' else 'DEVELOPMENT_OOS'),'Protocol subject scope mismatch')
        check(evaluation['subject_id']==result['id'],'Evaluation subject mismatch')
        check(evaluation['version']=='frozen-prediction-evaluation-v1' and evaluation['status']=='COMPUTED' and evaluation['protocol_sha256']==protocol['protocol_sha256'],'Missing frozen prediction computation')
        check(evaluation['research_decision']=='INCONCLUSIVE' and evaluation['live_authorized'] is False,'Prediction computation must not authorize trading')
        check(result['verification']['status']=='EXACT' and result['verification']['live_authorized'] is False and result['wrong_anchor']['status']=='REJECTED','Protocol browser must verify correct anchor and reject wrong anchor')
        cases.append({'name':name,'kind':'PREDICTION_UNIFIED','family':family,'path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD','protocol_sha256':protocol['protocol_sha256']})
        evidence.extend([path,anchor_path])
    check(len(cases)==23 and len({c['name'] for c in cases})==23,'Original21 plus both distinct current protocol cases required')
    path=browser/'cont52-comparison-bundle.json';anchor_path=browser/'cont52-comparison-anchor.json';sp=browser/'cont52-browser-summary.json'
    value=read(path,16*1024**2);anchor=read(anchor_path,65536);bs=read(sp);expected=anchor['sha256']
    canonical=value['canonical_bundle_json'];bundle=json.loads(canonical)
    check(anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE' and anchor['family']=='COMPARISON','Stress authenticated anchor required')
    check(hashlib.sha256(canonical.encode()).hexdigest()==expected==value['bundle_sha256']==bs['bundle_sha256'],'Stress independent digest mismatch')
    check(bs['status']=='PASS' and bs['actual_backend'] is True and bs['synthetic'] is True and bs['live_enabled'] is False,'Stress current browser required')
    check(anchor['id']==bs['id']==bundle['identifier'] and bundle['family']=='COMPARISON','Stress subject differs')
    check(bundle['inputs']['config']['execution_stress']['schema_version']=='comparison-execution-stress-v1','Stress protocol missing')
    matrix=bundle['expected']['execution_stress']
    check(len(matrix['cases'])==7 and all(len(c['arms'])==5 for c in matrix['cases']),'Stress coverage missing')
    check(matrix['research_decision']=='INCONCLUSIVE' and matrix['live_permission'] is False,'Stress authority escalation')
    cases.append({'name':'comparison-stress','kind':'STRESS_UNIFIED','family':'COMPARISON','path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT53_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
    evidence.extend([path,anchor_path,sp,final/'final-dist.json'])
    check(len(cases)==24 and len({c['name'] for c in cases})==24,'All23 original cases plus stress required')
    new_cases,new_evidence=feature_cases(browser,read)
    cases.extend(new_cases);evidence.extend(new_evidence)
    check(len(cases)==26 and len({c['name'] for c in cases})==26,'Require24 legacy and2 FeatureSet whole-chain cases')
    change,change_evidence=change_cases(browser,read)
    cases.extend(change);evidence.extend(change_evidence)
    check(len(cases)==29 and len({c['name'] for c in cases})==29,'Require26 legacy plus3 actual change-control cases')
    observed={str(path.resolve()):sha(path) for path in evidence}
    value={'schema_version':1,'status':'INPUTS_PREPARED_NOT_PACKAGE_EXECUTED','prepared_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'cases':cases,'source_sha256':source_hash,'freeze_sha256':freeze_sha,'final_dist':str(final/'final-dist.json'),'retained_file_bytes':{},'final_browser_evidence_bytes':observed,
           'coverage':'15 current frozen-source API exports plus14 current final browser downloads (including MODEL/WF frozen protocols); prior historical inputs and failed attempt retained separately',
           'anchor_semantics':'Independent UI semantic anchors differ from file preservation hashes','migration_scope':'Declared business6 to7 (comparison-execution-progress-v1) and ledger2 to4; preparation executes no migration'}
    check(all(sha(ROOT/n)==h for n,h in observed.items()),'Evidence changed')
    check(frozen_source_identity()==(source_hash,freeze_sha),'Source changed')
    with output.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'status':value['status'],'cases':29,'output':str(output),'sha256':sha(output)}))
if __name__=='__main__':main()
