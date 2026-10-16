"""Prepare 17 retained semantic cases plus the completed final CONT48 browser download.
Default is plan only. No service, CLI, test, install, or deletion. Root supplies the
final round directory explicitly; an incomplete/older browser cannot be substituted.
"""
from pathlib import Path
import argparse,datetime,hashlib,json,re
ROOT=Path(__file__).resolve().parents[4]
OLD=ROOT/'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/trusted-package-inputs.json'
# Pinned during authoring; these are preservation hashes, not semantic anchors.
RETAINED_BYTES={'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/campaign-history.json': '1180504188061dbd7ff1b6289edc75798a2aa8d036f1966aaf6bf556e010e4d3', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-evaluation.json': 'b5eca309d3cbad54189efe19926faad8ff8ad54ac21202979dc6dfeaca84d909', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/comparison-unified.json': '993333a1aa561ebeb0fb214c9e7afcac9d9c83f33f95293707a5131fa6f0838d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/governed-rule-evaluation.json': '1057aeda9ccbfb34b862fc2ee631ce70888ff90569ce94ee0cd3c9a86551bba0', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-evaluation.json': '01c22dcb8cc50ce04da3cf46d669ae07f7ec4d4b2d1bd97a38797c36e7f533c1', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/model-unified.json': 'cc84d7a038d1f10ac4155f3b77bdbeea513ffc37a84dc80d099b13bdb0b09def', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-evaluation.json': '9db271b9369110476af842c9e8862cf6d2e811bbcfd960d1c5b2497e78bc2d15', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/period_report-unified.json': 'ce8b255861057b167c6d9b7d08e089e491ef5c51db319ae16b8916e27419408e', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-evaluation.json': 'd6bd2f4527b3b7a9e9884842c5d538af4d1aea8b7e09a882470b12dddbc443cf', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/portfolio-unified.json': '7f4de8c7779919bea3a486e66dbb9dcabe30390da959155623b5ecc64ee779b4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-evaluation.json': '71c8b29ad0492b939a4d996d2259818a3b119331543a4aabfb3e42713d40e57a', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/rule_baseline-unified.json': 'c157d0a73df86f006731388c89e3fb7044460655b5325e66b65ab96a2a5f0dc4', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/strategy-history.json': '4b1053026bd34c76e321c6ce50726d521293219847a14c0922212ca76fd7481d', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-evaluation.json': '09bb66b2ba8f97f51b04bc301cf74e79a1fc083d6c4093e4ee5f13445344042b', 'docs/continuation/cont46/evidence/final/round-4/reconstruction-inputs/walkforward-unified.json': '50a0f9357e9e74ac33778577cf0c9fdd25983b92ef279fb33b79f653ecfd7f34', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-account-external-anchor.json': 'b1ff06e4492484a67f4e5da57c0eb55b2d8284b77633ccaae2d36ecbe50841d6', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-account-history.json': 'dc6b5d122552d9619cb770607c7910e2e48298b2b02a8db48acd8bcf0dbcdeff', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-browser-summary.json': '48a3df36516f4e2f363b2e1ff345f25cb3f87bbabe331aec940df72379bdfa23', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-monthly-history-external-anchor.json': '74f2e1b22520b2f5f352d67c2a62af9e532f204ce63b48b886bad6248402c454', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser/cont47-monthly-history.json': 'c37751fe6abcfe6a36fef6f86d73290a61112054c57b4b483c1b25ac2b7ccc30', 'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/trusted-package-inputs.json': '2da22b64c1f0d651bdd655d55f23d65e620ac20de00f231fd67042dd0b0a5a95'}
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def check(condition,message):
    if not condition:raise SystemExit(message)
def read(path,limit=32*1024**2):
    check(path.is_file() and not path.is_symlink() and path.resolve().is_relative_to(ROOT),'Missing or unsafe evidence: '+str(path))
    check(path.stat().st_size<=limit,'Oversize evidence: '+str(path))
    return json.loads(path.read_text(encoding='utf-8'))
FREEZE=ROOT/'docs/continuation/cont48/planning/final-source.json'
SOURCE_SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
SOURCE_EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
def frozen_source_identity():
    # Exact final-runner scope: enumerate current files to detect additions/deletions too.
    freeze=json.loads(FREEZE.read_text(encoding='utf-8'))
    current={str(p.relative_to(ROOT)):sha(p) for base in SOURCE_SCOPE
             for p in sorted((ROOT/base).rglob('*'))
             if p.is_file() and '__pycache__' not in str(p) and p.suffix in SOURCE_EXT}
    if current!=freeze['files']:raise SystemExit('Current source file map differs from CONT48 final freeze')
    digest=hashlib.sha256(json.dumps(current,sort_keys=True).encode()).hexdigest()
    if digest!=freeze['source_sha256']:raise SystemExit('CONT48 final freeze source digest invalid')
    return digest,sha(FREEZE)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--final-round',type=Path,required=True)
    p.add_argument('--output',type=Path,required=True)
    p.add_argument('--execute',action='store_true');a=p.parse_args()
    final=a.final_round.resolve();output=a.output.resolve();browser=final/'browser'
    check(final.is_relative_to(ROOT/'docs/continuation/cont48/evidence'),'Final round must be CONT48 evidence')
    check(output.is_relative_to(ROOT/'docs/continuation/cont48/evidence'),'Output must be CONT48 evidence')
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','retained_manifest':str(OLD),'required_final_round':str(final),'output':str(output),'cases':18}));return
    check(not output.exists() and not output.is_symlink(),'Output exists; preserve it and choose a new attempt')
    check((ROOT/'VERSION').read_text().strip()=='0.48.0-rc.1','CONT48 metadata not frozen')
    for name,expected in RETAINED_BYTES.items():
        path=ROOT/name;read(path);check(sha(path)==expected,'Retained bytes changed: '+name)
    source_hash,freeze_file_sha256=frozen_source_identity()
    original=read(OLD,1024**2);cases=original['cases']
    check(len(cases)==17 and len({c['name'] for c in cases})==17,'Require all 17 unique retained cases')
    for case in cases:
        path=Path(case['path']);read(path)
        case['retained_input_file_sha256']=sha(path)
        case['input_scope']='RETAINED_HISTORICAL_INPUT_REVERIFIED_BY_CONT48_PACKAGE_NOT_CURRENT_GENERATION'
    coordinator=read(final/'final-browser-coordinator.json');execution=read(final/'final-browser.json')
    check(coordinator.get('status')=='PASS' and coordinator.get('exit_code')==0 and coordinator.get('finished_at'),'Final browser coordinator has not completed PASS')
    check(execution.get('exit_code')==0 and execution.get('finished_at'),'Final browser execution incomplete')
    check(execution['source_sha256']==coordinator['source_sha256']==source_hash,'Final browser source must equal current CONT48 final freeze')
    check(execution['log_sha256']==sha(final/'final-browser.log'),'Final browser log changed')
    check(all(coordinator.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged')),'Final freeze checks incomplete')
    summary=read(browser/'cont48-browser-summary.json')
    check(summary.get('status')=='PASS' and summary.get('actual_backend') is True and summary.get('mode')=='LOCAL_SIM','Require completed actual LOCAL_SIM browser journey')
    anchor_path=browser/'cont48-independent-anchor.json';path=browser/'cont48-integration-history.json'
    anchor=read(anchor_path,65536);value=read(path,16*1024**2);expected=anchor['sha256']
    check(anchor.get('origin')=='AUTHENTICATED_EXPORT_UI' and isinstance(expected,str) and re.fullmatch('[a-f0-9]{64}',expected),'Require independently captured authenticated UI anchor')
    canonical=value['canonical_snapshot_json'];snapshot=json.loads(canonical)
    check(snapshot==value['snapshot'],'Canonical and transport snapshot differ')
    check(hashlib.sha256(canonical.encode()).hexdigest()==expected==value['expected_sha256'],'Canonical bytes do not match external anchor')
    check(snapshot['schema_version']=='research-simulation-integration-v1','Require full integration package')
    check(snapshot['account_id']==summary['account_id'] and snapshot['binding_id']==summary['binding_id'],'Download does not belong to final browser journey')
    check(snapshot['current_authority_restored'] is False,'Historical package cannot restore authority')
    check(all(k in snapshot for k in ('binding_bundle','monthly_history','campaign','reports','inventory')),'Incomplete integration inventory')
    verified=summary['verified']
    check(verified['status']=='VERIFIED_HISTORICAL_INTEGRATION' and verified['current_authority_restored'] is False and verified['live_enabled'] is False and verified['external_qualification']=='UNKNOWN','Browser semantic verification scope mismatch')
    cases.append({'name':'research-integration','kind':'INTEGRATION','path':str(path),'expected_sha256':expected,'anchor_path':str(anchor_path),'anchor_origin':'CONT48_FINAL_BROWSER_AUTHENTICATED_EXPORT_UI','input_scope':'CURRENT_FINAL_BROWSER_ACTUAL_DOWNLOAD'})
    evidence=[FREEZE,path,anchor_path,browser/'cont48-browser-summary.json',final/'final-browser-coordinator.json',final/'final-browser.json',final/'final-browser.log']
    observed={str(p.relative_to(ROOT)):sha(p) for p in evidence}
    value={'schema_version':1,'status':'INPUTS_PREPARED_NOT_PACKAGE_EXECUTED','prepared_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'cases':cases,'source_sha256':execution['source_sha256'],'legacy_manifest_sha256':sha(OLD),'retained_file_bytes':RETAINED_BYTES,'final_browser_evidence_bytes':observed,'coverage':'17 retained historical cases plus current final CONT48 complete integration download; all require isolated current-package CLI execution','anchor_semantics':'Semantic anchors remain separate from JSON file preservation digests','migration_scope':'Ledger contract v1 to v2; input preparation does not execute migration or v0 package upgrade'}
    check(all(sha(ROOT/n)==h for n,h in {**RETAINED_BYTES,**observed}.items()),'Evidence changed during preparation')
    check(frozen_source_identity()==(source_hash,freeze_file_sha256),'Source/freeze changed during input preparation')
    with output.open('x',encoding='utf-8') as f:json.dump(value,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps({'status':value['status'],'cases':18,'output':str(output),'sha256':sha(output)}))
if __name__=='__main__':main()
