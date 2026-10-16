"""Prepare 15 current API cases and five actual final CONT49 browser exports.
Plan by default. Does not run services, tests, CLIs or delete anything.
"""
from pathlib import Path
import argparse,datetime,hashlib,json,re
ROOT=Path(__file__).resolve().parents[4]
OLD=ROOT/"docs/continuation/cont48/evidence/candidate-5/round-4/trusted-package-inputs-repair1.json"
RETAINED_BYTES={'docs/continuation/cont48/evidence/candidate-5/round-4/trusted-package-inputs-repair1.json': 'ce01326386d4fe0318ff5d7969400d09f0bbc69639493e391dd9d63035c5d691', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/campaign-history.json': '1180504188061dbd7ff1b6289edc75798a2aa8d036f1966aaf6bf556e010e4d3', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-evaluation.json': 'b5eca309d3cbad54189efe19926faad8ff8ad54ac21202979dc6dfeaca84d909', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-unified.json': '993333a1aa561ebeb0fb214c9e7afcac9d9c83f33f95293707a5131fa6f0838d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/governed-rule-evaluation.json': '1057aeda9ccbfb34b862fc2ee631ce70888ff90569ce94ee0cd3c9a86551bba0', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-evaluation.json': '01c22dcb8cc50ce04da3cf46d669ae07f7ec4d4b2d1bd97a38797c36e7f533c1', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-unified.json': 'cc84d7a038d1f10ac4155f3b77bdbeea513ffc37a84dc80d099b13bdb0b09def', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-evaluation.json': '9db271b9369110476af842c9e8862cf6d2e811bbcfd960d1c5b2497e78bc2d15', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-unified.json': 'ce8b255861057b167c6d9b7d08e089e491ef5c51db319ae16b8916e27419408e', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-evaluation.json': 'd6bd2f4527b3b7a9e9884842c5d538af4d1aea8b7e09a882470b12dddbc443cf', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-unified.json': '7f4de8c7779919bea3a486e66dbb9dcabe30390da959155623b5ecc64ee779b4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-evaluation.json': '71c8b29ad0492b939a4d996d2259818a3b119331543a4aabfb3e42713d40e57a', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-unified.json': 'c157d0a73df86f006731388c89e3fb7044460655b5325e66b65ab96a2a5f0dc4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/strategy-history.json': '4b1053026bd34c76e321c6ce50726d521293219847a14c0922212ca76fd7481d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-evaluation.json': '09bb66b2ba8f97f51b04bc301cf74e79a1fc083d6c4093e4ee5f13445344042b', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-unified.json': '50a0f9357e9e74ac33778577cf0c9fdd25983b92ef279fb33b79f653ecfd7f34', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-account-external-anchor.json': 'b1ff06e4492484a67f4e5da57c0eb55b2d8284b77633ccaae2d36ecbe50841d6', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-account-history.json': 'dc6b5d122552d9619cb770607c7910e2e48298b2b02a8db48acd8bcf0dbcdeff', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-browser-summary.json': '48a3df36516f4e2f363b2e1ff345f25cb3f87bbabe331aec940df72379bdfa23', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-monthly-history-external-anchor.json': '74f2e1b22520b2f5f352d67c2a62af9e532f204ce63b48b886bad6248402c454', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-monthly-history.json': 'c37751fe6abcfe6a36fef6f86d73290a61112054c57b4b483c1b25ac2b7ccc30', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/trusted-package-inputs.json': '2da22b64c1f0d651bdd655d55f23d65e620ac20de00f231fd67042dd0b0a5a95', 'docs/continuation/cont48/planning/final-source.json': 'd3ddf8cbf683b7fef249bcdd3c675e8acdca5e95a3269759242adf831252b47d', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont48-integration-history.json': '4bfee10bfe808b29b849dddea72b8774baa5711d2e5a5c67b51766a857e118c7', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont48-independent-anchor.json': 'd62580e67d9d485c1a49f19cf28c54b125bd62a79cc50c393ddc4d9b04ec9929', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont48-browser-summary.json': '8bef08de67c07d6e4cf8a256081a030f30add4463b9c8733a2ee19332914ffce', 'docs/continuation/cont48/evidence/candidate-5/round-4/final-browser-coordinator.json': '2d18b36b8da19fb3397dc7888c29e5615028fac078097ff41bc226d76685c96f', 'docs/continuation/cont48/evidence/candidate-5/round-4/final-browser.json': '4fd1a8a98cc1782cb9a1b802c744310df191c43b374e914a6c5193ae3dbc6a16', 'docs/continuation/cont48/evidence/candidate-5/round-4/final-browser.log': '6c5ce0b3f0aa6f775dcfb7800dcb7426d06642acd08966c4f0d1157ca5774f7d', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/portfolio-unified.json': 'b5b6c5247862a509c3c078f6da64b23b62d8c1f3f5ef56ce5563e7dbcb95563f', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/rule_baseline-unified.json': '5092c7f3d0f62d733c91fb3fa1ce0a46ca6ea6a2a5ae494e687876b90bde054e', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/campaign-history.json': 'e68a9c245ff8f62cece735cf49616c87b0000bddbba3343b87e36ebcab5d939d', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/portfolio-evaluation.json': '2d1a0db52cbbbca3c218c08ffe957023d63edaa916458a17ecc105190d2f88e3', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/model-evaluation.json': '5dc80d90aa09f3c5c22ebf2af6f3c155e0eace353b521a2c4b33a20a8884f131', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/governed-rule-evaluation.json': '8f0ff205f970c79cdb623a1d157af7c472dc829b159eb13287e975a4840c2618', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/period_report-evaluation.json': '18b53bbe8034cbeb7d4459fd5c90867494746953e777995147a59d162358af95', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/rule_baseline-evaluation.json': '734bc7a8ad50b3865e615f0b3fb290d56b6a0e32db9a7650f4749e0ba8677b4f', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/walkforward-unified.json': 'd59b25536f9a997f15d38614d8596a146365864a70a9d344d1f51f8d0c419459', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/comparison-evaluation.json': '63db8db38330724f20347fe2d5c3d7cd1c32b77a9fc64e67aa3a9a7785a7b192', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/model-unified.json': '222971e738533dcc05c85d0f938b7d8212d1dbb8d90c03a48885cebd998a59db', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/trusted-inputs.json': 'e80ba97bea85f222a7afbbe5705f5853c15e7e89fee5e10cfb754f42fc55492d', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/comparison-unified.json': 'c30d26430c7ba5856ba1dbd7b56da90206bbb535555059d05e7a103964b4f959', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/period_report-unified.json': 'deb1ff8c599fc3b0fc83b7b77dedca9d16d4b89348624035cdb2e12484b30833', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/strategy-history.json': '17ba3256113e50acb950daafb18a270111a81f876c6e4085d9d7f1515740e7df', 'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs/walkforward-evaluation.json': '0c73f87f7c4ca94d57999976fe2a8cab707a8d16e7229194c6fd05e037fb825c', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont47-account-history.json': '2a7c0a9c1d737f9b3f19f3634d8b675598f4b788575eca777a51efca5c4b4b11', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont47-monthly-history.json': 'a0c85fcf174eb65c41c4c1a91e4e3af8549eb69b786e5f685c92ca845e9e25f7', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont47-account-external-anchor.json': '61d74ed0a9fe0c6e4667eb4457fc3797d0bc9e9f7ae83d3ac8f9686989f349f8', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont47-monthly-history-external-anchor.json': 'dc4111324c97df1a033a6af2a5a89753b844ec5f42ecc859b453b8153a5d9a8f', 'docs/continuation/cont48/evidence/candidate-5/round-4/browser/cont47-browser-summary.json': '75ed64266e9acdca096ef3a80471aa30cf74023a43ef02e2203c613e448c5321', 'docs/continuation/cont48/evidence/export-current-package-inputs.py': '37df338fcc90b49cdde8606a0bbcfbaed4c4f33b7f027e8b2d6cf92afd45388b'}
RETAINED_BYTES.update({'docs/continuation/cont49/evidence/candidate-1/round-4/final-package.log': '4c2fe6449c67b999ac16864a8d1147fd42c8ff69b1d08dd3026751a5af60315f', 'docs/continuation/cont49/evidence/candidate-1/round-4/package/rule_baseline-unified-result.json': '9fa0ece3fcab6dd0c90fdaea0f358af817a893a25b7a303f0a7602e3ba772ce1', 'docs/continuation/cont49/evidence/candidate-1/round-4/package/package-result.json': '26b91eb99f239fde943261f003323540cd63dc7b9b46a869437770e582d00307'})
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def check(condition,message):
    if not condition:raise SystemExit(message)
def read(path,limit=32*1024**2):
    check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT),'Missing or unsafe evidence: '+str(path))
    check(path.stat().st_size<=limit,'Oversize evidence: '+str(path))
    return json.loads(path.read_text(encoding='utf-8'))
FREEZE=ROOT/'docs/continuation/cont49/planning/final-source.json'
SOURCE_SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
SOURCE_EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
def frozen_source_identity():
    # Exact final-runner scope: enumerate current files to detect additions/deletions too.
    freeze=json.loads(FREEZE.read_text(encoding='utf-8'))
    current={str(p.relative_to(ROOT)):sha(p) for base in SOURCE_SCOPE
             for p in sorted((ROOT/base).rglob('*'))
             if p.is_file() and '__pycache__' not in str(p) and p.suffix in SOURCE_EXT}
    if current!=freeze['files']:raise SystemExit('Current source file map differs from CONT49 final freeze')
    digest=hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
    if digest!=freeze['source_sha256']:raise SystemExit('CONT49 final freeze source digest invalid')
    return digest,sha(FREEZE)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--final-round',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true');a=p.parse_args()
    final=a.final_round.resolve();output=a.output.resolve();browser=final/'browser'
    check(final.is_relative_to(ROOT/'docs/continuation/cont49/evidence'),'Final round must be CONT49 evidence')
    check(output.is_relative_to(ROOT/'docs/continuation/cont49/evidence'),'Output must be CONT49 evidence')
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','cases':20,'output':str(output)}));return
    check(not output.exists() and not output.is_symlink(),'Output exists; preserve it')
    check((ROOT/'VERSION').read_text().strip()=='0.49.0-rc.1','CONT49 metadata not frozen')
    for name,expected in RETAINED_BYTES.items():
        path=ROOT/name
        check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT),'Unsafe retained input')
        check(sha(path)==expected,'Retained evidence changed: '+name)
    source_hash,freeze_sha=frozen_source_identity()
    fresh=ROOT/'docs/continuation/cont49/evidence/candidate-1/round-4/current-reconstruction-inputs-repair1'
    receipt=read(fresh/'export-receipt.json');exported=read(fresh/'trusted-inputs.json')
    check(receipt['status']=='PASS' and receipt['source_sha256']==exported['source_sha256']==source_hash,'Current export did not complete against final source')
    exporter=ROOT/'docs/continuation/cont49/evidence/export-current-package-inputs.py'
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
    check(all(coordinator.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged')),'Freeze checks incomplete')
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
        cases.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT49_FINAL_BROWSER_AUTHENTICATED_EXPORT','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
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
        cases.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT49_FINAL_BROWSER_AUTHENTICATED_EXPORT_UI','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
        evidence.extend([path,anchor_path])
    history=snapshots['PERIOD_HISTORY'];report=snapshots['PERIOD_REPORT']
    matches=[r for r in history['reports'] if r['id']==summary['report_id']]
    check(len(matches)==1 and matches[0]['snapshot']==report and matches[0]['expected_sha256']==cases[-2]['expected_sha256'],'Report is not in downloaded full history')
    check(history['manifest']==[{'id':r['id'],'expected_sha256':r['expected_sha256']} for r in history['reports']],'History inventory differs')
    observed={str(path.relative_to(ROOT)):sha(path) for path in evidence}
    value={'schema_version':1,'status':'INPUTS_PREPARED_NOT_PACKAGE_EXECUTED','prepared_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),
           'cases':cases,'source_sha256':source_hash,'legacy_manifest_sha256':sha(OLD),'retained_file_bytes':RETAINED_BYTES,'final_browser_evidence_bytes':observed,
           'coverage':'15 current frozen-source API exports plus5 current final browser downloads; prior historical inputs and failed attempt retained separately',
           'anchor_semantics':'Independent UI semantic anchors differ from file preservation hashes','migration_scope':'Declared ledger2 to4 only; preparation executes no migration'}
    check(all(sha(ROOT/n)==h for n,h in {**RETAINED_BYTES,**observed}.items()),'Evidence changed')
    check(frozen_source_identity()==(source_hash,freeze_sha),'Source changed')
    with output.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'status':value['status'],'cases':20,'output':str(output),'sha256':sha(output)}))
if __name__=='__main__':main()
