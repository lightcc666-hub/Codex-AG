"""Generate current-source 15 semantic inputs and append 2 final-browser anchors.
Default PLAN only. Explicit root execution is required; five isolated TestClient
runtimes produce actual published facts, not copied old source identity fields.
Retains the CONT46 exporter flow and strict assertions; no production edits.
"""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,os,sys,shutil
R=Path('/workspace/Codex-AG')
ROOT=Path('/workspace/c47exports-resumed-2')
OUT=R/'docs/continuation/cont47/evidence/candidate-2-resumed-package2/round-4/reconstruction-inputs'
BROWSER=R/'docs/continuation/cont47/evidence/candidate-2-resumed/round-4/browser'
FREEZE=R/'docs/continuation/cont47/planning/final-source-candidate2-resumed.json'
EXPECTED_SOURCE='bc602d601c2a64cce75c6223e2f0d949d2077caf5a4d07c5c310581a7cd27121'
ORIGINAL_EXPORTER_SHA='7f939ab6928e553c56cf430103379b7f9a6c5a9501dfec2f401c69e97dd7bf41'

def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save_new(path,value):
    with path.open('x',encoding='utf-8') as stream:
        json.dump(value,stream,ensure_ascii=False,indent=2);stream.write('\n')
def source_check():
    frozen=json.loads(FREEZE.read_text())
    files={str(p.relative_to(R)):sha(p) for base in ('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts') for p in sorted((R/base).rglob('*')) if p.is_file() and '__pycache__' not in str(p) and p.suffix in {'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}}
    assert files==frozen['files'] and hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()==EXPECTED_SOURCE==frozen['source_sha256'], 'Current source differs from resumed freeze'
    for name,value in {**frozen.get('root_payload',{}),**frozen.get('additional_data_inputs',{})}.items():assert sha(R/name)==value,name
    return files

def browser_cases():
    rounddir=BROWSER.parent
    coord=json.loads((rounddir/'final-browser-coordinator.json').read_text());run=json.loads((rounddir/'final-browser.json').read_text())
    assert coord['status']=='PASS' and coord['exit_code']==run['exit_code']==0 and coord.get('finished_at') and run.get('finished_at')
    assert coord['source_sha256']==run['source_sha256']==EXPECTED_SOURCE
    assert run['log_sha256']==sha(rounddir/'final-browser.log')
    assert all(coord.get(k) is True for k in ('source_unchanged','payload_unchanged','historical_unchanged'))
    summary=json.loads((BROWSER/'cont47-browser-summary.json').read_text())
    assert summary['status']=='PASS' and summary['actual_backend'] is True and summary['synthetic'] is True
    result=[]
    for name,kind,download,anchorfile in [('account-history','ACCOUNT','cont47-account-history.json','cont47-account-external-anchor.json'),('monthly-history','MONTH_HISTORY','cont47-monthly-history.json','cont47-monthly-history-external-anchor.json')]:
        path=BROWSER/download;anchor_path=BROWSER/anchorfile
        anchor=json.loads(anchor_path.read_text());value=json.loads(path.read_text());snapshot=value['snapshot']
        assert anchor['origin']=='AUTHENTICATED_EXPORT_RESPONSE'
        canonical=json.dumps(snapshot,ensure_ascii=False,sort_keys=True,separators=(',',':'))
        assert canonical==value['canonical_snapshot_json'] and hashlib.sha256(canonical.encode()).hexdigest()==anchor['sha256']==value['expected_sha256']
        assert (snapshot['account']['id'] if kind=='ACCOUNT' else snapshot['account_id'])==summary['account_id']
        if kind=='MONTH_HISTORY':assert snapshot['format_version']=='local-account-month-history-v1' and snapshot['reports'] and snapshot['observations']
        result.append({'name':name,'kind':kind,'path':str(path),'expected_sha256':anchor['sha256'],'anchor_path':str(anchor_path),'anchor_origin':'CANDIDATE_2_RESUMED_FINAL_BROWSER_AUTHENTICATED_EXPORT_RESPONSE'})
    return result

def generate():
    sys.path[:0]=[str(R),str(R/'tests')]
    os.environ['ASHARE_VAR_DIR']=str(ROOT/'import-runtime')
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    from test_portfolio_research import ok
    import pytest
    import test_cont45_evaluation as suite
    cases=[]
    original=suite.checked

    def checked(client,family,identifier,monkeypatch):
        response=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle')
        assert response.status_code==200,response.text
        envelope=response.json();name=family.lower();path=OUT/(name+'-unified.json');save_new(path,envelope)
        cases.append({'name':name+'-unified','kind':'UNIFIED','family':family,'path':str(path),'expected_sha256':envelope['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
        v=original(client,family,identifier,monkeypatch)
        body={'family':family,'source_id':identifier,'evaluation_cutoff':'2025-12-31T16:00:00+08:00','metrics_spec':suite.METRICS,'prediction_spec':suite.PREDICTION}
        exported=ok(client,'/research-evaluations/bundle',body);path=OUT/(name+'-evaluation.json');save_new(path,exported)
        cases.append({'name':name+'-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':exported['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
        if family=='RULE_BASELINE':
            preview=ok(client,'/research-strategy-versions/preview',{'family':family,'source_id':identifier})
            registered=ok(client,'/research-strategy-versions',{'family':family,'source_id':identifier,'expected_source_sha256':preview['source_sha256']})
            first=ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'REQUESTED','reason':'isolated package fixture explicit request'})
            ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'RESEARCH_USE_APPROVED','expected_head_sha256':first['head_sha256'],'reason':'isolated package synthetic research only'})
            exported=client.get('/api/v1/research-strategy-versions/'+registered['id']+'/history/export').json();path=OUT/'strategy-history.json';save_new(path,exported)
            cases.append({'name':'strategy-history','kind':'STRATEGY','path':str(path),'expected_sha256':exported['sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_HISTORY_EXPORT_RESPONSE'})
            governed=ok(client,'/research-evaluations/bundle',{**body,'strategy_version_id':registered['id']});path=OUT/'governed-rule-evaluation.json';save_new(path,governed)
            cases.append({'name':'governed-rule-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':governed['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
        return v
    suite.checked=checked
    for index,fn in enumerate((suite.test_rule_published_unknowns_preserve_legacy,suite.test_model_and_portfolio_shared_views,suite.test_comparison_control_same_source_not_market,suite.test_walkforward_and_period_registered_cutoff_and_axis)):
        app=create_app(ROOT/str(index))
        with TestClient(app) as client,pytest.MonkeyPatch.context() as patch:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner'];fn(client,app,patch)
        print(fn.__name__+' exported',flush=True)
    # Fifth independent runtime: real development publication plus fixed missing member.
    from test_research_campaign import setup_campaign, bind
    from test_walkforward_research import development
    app=create_app(ROOT/'4')
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        campaign, body, legacy, spec=setup_campaign(client,app,count=2,limit=2)
        first=bind(client,campaign,body,'m0');second=bind(client,campaign,body,'m1')
        report,result=development(client,app,first)
        response=client.get('/api/v1/research-campaigns/'+campaign['id']+'/bundle')
        assert response.status_code==200,response.text
        exported=response.json();summary=exported['snapshot']['summary']
        assert summary['hypothesis_count']==2 and summary['used']['logical_runs']==1
        assert len(exported['snapshot']['reports'])==1
        assert exported['snapshot']['reports'][0]['report']['id']==report['id']
        assert exported['snapshot']['comparison']['family_status']=='INCOMPLETE'
        assert next(m for m in summary['members'] if m['member_id']=='m1')['attempts']==[]
        path=OUT/'campaign-history.json';save_new(path,exported)
        cases.append({'name':'campaign-history','kind':'CAMPAIGN','path':str(path),'expected_sha256':exported['expected_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
    print('actual campaign DEVELOPMENT and missing fixed member exported',flush=True)
    assert len(cases)==15 and len({c['name'] for c in cases})==15
    expected={family.lower()+'-'+suffix:(kind,family) for family in ('RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT') for suffix,kind in [('unified','UNIFIED'),('evaluation','EVALUATION')]}
    expected.update({'strategy-history':('STRATEGY',None),'governed-rule-evaluation':('EVALUATION','RULE_BASELINE'),'campaign-history':('CAMPAIGN',None)})
    assert {c['name']:(c['kind'],c.get('family')) for c in cases}==expected
    for case in cases:
        value=json.loads(Path(case['path']).read_text());key='bundle' if 'bundle' in value else 'snapshot'
        canonical=json.dumps(value[key],ensure_ascii=False,sort_keys=True,separators=(',',':'))
        assert canonical==value['canonical_'+key+'_json'] and hashlib.sha256(canonical.encode()).hexdigest()==case['expected_sha256']
    cases.extend(browser_cases());assert len(cases)==17
    source_check()
    save_new(OUT/'trusted-inputs.json',{'status':'CURRENT_INPUTS_GENERATED_NOT_PACKAGE_VERIFIED','source_sha256':EXPECTED_SOURCE,'cases':cases,
        'runtime_root':str(ROOT),'original_exporter_sha256':ORIGINAL_EXPORTER_SHA,
        'anchor_semantics':'Independent authenticated export-response digest of canonical bundle/snapshot; not entire file hash',
        'input_file_sha256':{c['name']:sha(Path(c['path'])) for c in cases}})
    print('EXPORTS '+str(len(cases)),flush=True)

def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','runtime':str(ROOT),'output':str(OUT),'expected_cases':17}));return
    with open('/workspace/c47-verify.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Another coordinator active; do not duplicate')
        import psutil
        for process in psutil.process_iter(['cmdline']):
            words=process.info['cmdline'] or []
            if process.pid!=os.getpid() and ({Path(w).name for w in words[:4]} & {'pytest','uvicorn','services.worker.main','validate-release.py'}):
                raise SystemExit('Active test/service pid='+str(process.pid))
        assert not ROOT.exists() and not ROOT.is_symlink() and not OUT.exists() and not OUT.is_symlink(), 'Preserve existing runtime/output; never overwrite'
        source_check();browser_cases()
        assert shutil.disk_usage('/workspace').free>=0.5*1024**3, 'Less than 0.5GiB free; no generation started'
        ROOT.mkdir(exist_ok=False);OUT.mkdir(parents=True,exist_ok=False)
        record={'status':'FAIL','started_at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'source_sha256':EXPECTED_SOURCE,'runtime':str(ROOT),'service_started':False,'scope':'FIVE_REAL_TESTCLIENT_FIXTURE_RUNTIMES_AND_CURRENT_BROWSER_EXPORTS'}
        try:
            generate();record['status']='GENERATED_NOT_PACKAGE_VERIFIED'
        except BaseException as exc:
            record.update(error_type=type(exc).__name__,error=str(exc)[:2000]);raise
        finally:
            record['finished_at']=datetime.datetime.now(datetime.timezone.utc).isoformat()
            save_new(OUT/'generation-result.json',record)

if __name__=='__main__':main()
