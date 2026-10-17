"""Explicitly executed current-source API exports; default PLAN. No deletions.
15 research cases regenerated through existing real API fixtures, not identity rewrites.
Root schedules execution alone. Remaining9 cases come from final browser downloads.
"""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,os,shutil,signal,sys
from common import ROOT as R,verify_freeze,check_free
ROOT=R
WORK=None
OUTPUT=None
FREEZE=None
SCOPE=('apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts')
EXT={'.py','.ts','.tsx','.css','.cjs','.mjs','.json'}
def require(value,message):
    if not value:raise RuntimeError(message)
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def write_new(path,value):
    raw=(json.dumps(value,ensure_ascii=False,indent=2)+'\n').encode()
    require(len(raw)<=32*1024**2,'Export exceeds individual byte limit')
    existing=sum(p.stat().st_size for p in OUTPUT.rglob('*') if p.is_file()) if OUTPUT.exists() else 0
    require(existing+len(raw)<=64*1024**2,'Workspace output budget reached; partial retained')
    require(shutil.disk_usage('/workspace').free-len(raw)>=2*1024**3,'Workspace reserve')
    with path.open('xb') as f:f.write(raw)
def guard():return verify_freeze(FREEZE)['source_sha256']
def check_budget():
    amount=sum(p.stat().st_size for p in WORK.rglob('*') if p.is_file())
    output=sum(p.stat().st_size for p in OUTPUT.rglob('*') if p.is_file())
    require(amount<=256*1024**2 and output<=64*1024**2,'Bounded export budget exceeded; keep all files')
    check_free()
    return {'runtime_bytes':amount,'output_bytes':output}
def main():
    global ROOT,WORK,OUTPUT,FREEZE
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--execute',action='store_true');p.add_argument('--freeze',type=Path,required=True);p.add_argument('--final-round',type=Path,required=True);p.add_argument('--runtime',type=Path,required=True);a=p.parse_args()
    FREEZE=a.freeze.resolve();WORK=a.runtime.resolve();OUTPUT=a.final_round.resolve()/'current-reconstruction-inputs'
    require(WORK.is_relative_to(Path('/workspace')) and OUTPUT.is_relative_to(R/'docs/continuation/cont52/evidence'),'Dedicated persistent CONT52 paths required')
    if not a.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','runtime':str(WORK),'output':str(OUTPUT),'runtime_limit_bytes':256*1024**2,'output_limit_bytes':64*1024**2,'cases':15}));return
    require(__debug__ and not os.environ.get('PYTHONOPTIMIZE'),'Optimized Python forbidden')
    with open('/workspace/cont52-package-export.lock','a+') as lock:
        fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        require(not WORK.exists() and not OUTPUT.exists(),'Existing attempt retained; choose reviewed new attempt')
        check_free()
        require(shutil.disk_usage('/workspace').free>=2*1024**3+320*1024**2,'Need320MiB export budget plus2GiB reserve')
        source_hash=guard();freeze_sha=sha(FREEZE);helper_sha=sha(Path(__file__))
        import psutil
        for proc in psutil.process_iter(['pid','cmdline']):
            args=proc.info['cmdline'] or []
            require(proc.pid==os.getpid() or not any(Path(x).name in {'pytest','validate-release.py','uvicorn'} for x in args[:4]),'Other verification process active')
        WORK.mkdir(mode=0o700,parents=True);ROOT=WORK
        OUTPUT.mkdir(parents=True,exist_ok=False)
        os.environ.update(ASHARE_VAR_DIR=str(WORK/'import-runtime'),TMPDIR=str(WORK),TEMP=str(WORK),TMP=str(WORK),PYTHONDONTWRITEBYTECODE='1')
        import tempfile
        tempfile.tempdir=str(WORK)
        sys.dont_write_bytecode=True;sys.path[:0]=[str(R),str(R/'tests')]
        record={'status':'RUNNING','started_at':stamp(),'source_sha256':source_hash,'helper_sha256':helper_sha,'freeze_sha256':freeze_sha,'runtime':str(WORK),'deleted':False}
        def deadline(*_):raise TimeoutError('600second export budget; partial retained')
        signal.signal(signal.SIGALRM,deadline);signal.alarm(600)
        try:
            from apps.api.main import create_app
            from fastapi.testclient import TestClient
            from test_portfolio_research import ok
            import pytest
            import test_cont45_evaluation as suite
            OUT=OUTPUT
            cases=[]
            original=suite.checked

            def checked(client,family,identifier,monkeypatch):
                response=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle')
                assert response.status_code==200,response.text
                envelope=response.json();name=family.lower();path=OUT/(name+'-unified.json');write_new(path,envelope)
                cases.append({'name':name+'-unified','kind':'UNIFIED','family':family,'path':str(path),'expected_sha256':envelope['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
                v=original(client,family,identifier,monkeypatch)
                body={'family':family,'source_id':identifier,'evaluation_cutoff':'2025-12-31T16:00:00+08:00','metrics_spec':suite.METRICS,'prediction_spec':suite.PREDICTION}
                exported=ok(client,'/research-evaluations/bundle',body);path=OUT/(name+'-evaluation.json');write_new(path,exported)
                cases.append({'name':name+'-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':exported['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
                if family=='RULE_BASELINE':
                    preview=ok(client,'/research-strategy-versions/preview',{'family':family,'source_id':identifier})
                    registered=ok(client,'/research-strategy-versions',{'family':family,'source_id':identifier,'expected_source_sha256':preview['source_sha256']})
                    first=ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'REQUESTED','reason':'isolated package fixture explicit request'})
                    ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'RESEARCH_USE_APPROVED','expected_head_sha256':first['head_sha256'],'reason':'isolated package synthetic research only'})
                    exported=client.get('/api/v1/research-strategy-versions/'+registered['id']+'/history/export').json();path=OUT/'strategy-history.json';write_new(path,exported)
                    cases.append({'name':'strategy-history','kind':'STRATEGY','path':str(path),'expected_sha256':exported['sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_HISTORY_EXPORT_RESPONSE'})
                    governed=ok(client,'/research-evaluations/bundle',{**body,'strategy_version_id':registered['id']});path=OUT/'governed-rule-evaluation.json';write_new(path,governed)
                    cases.append({'name':'governed-rule-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':governed['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
                return v
            suite.checked=checked
            for index,fn in enumerate((suite.test_rule_published_unknowns_preserve_legacy,suite.test_model_and_portfolio_shared_views,suite.test_comparison_control_same_source_not_market,suite.test_walkforward_and_period_registered_cutoff_and_axis)):
                app=create_app(ROOT/str(index))
                with TestClient(app) as client,pytest.MonkeyPatch.context() as patch:
                    client.headers['Authorization']='Bearer '+app.state.tokens['owner'];fn(client,app,patch)
                check_budget();guard();print(fn.__name__+' exported',flush=True)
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
                path=OUT/'campaign-history.json';write_new(path,exported)
                cases.append({'name':'campaign-history','kind':'CAMPAIGN','path':str(path),'expected_sha256':exported['expected_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
            print('actual campaign DEVELOPMENT and missing fixed member exported',flush=True)
            require(len(cases)==15 and len({c['name'] for c in cases})==15,'Require exact15 exports')
            for case in cases:
                case['input_scope']='CURRENT_FROZEN_SOURCE_AUTHENTICATED_API_EXPORT'
                case['input_file_sha256']=sha(Path(case['path']))
                anchor=OUT/(case['name']+'-anchor.json')
                write_new(anchor,{'sha256':case['expected_sha256'],'origin':case['anchor_origin'],'source_sha256':source_hash})
                case['anchor_path']=str(anchor)
            write_new(OUT/'trusted-inputs.json',{'cases':cases,'source_sha256':source_hash})
            print('EXPORTS '+str(len(cases)))

            require(guard()==source_hash and sha(FREEZE)==freeze_sha and sha(Path(__file__))==helper_sha,'Freeze/helper changed')
            record.update(status='PASS',source_sha256_after=guard(),helper_sha256_after=sha(Path(__file__)),frozen_file_count=json.loads(FREEZE.read_text())['source_files'],**check_budget())
        except BaseException as exc:
            record.update(status='FAIL',error_type=type(exc).__name__,error=str(exc)[:1500]);raise
        finally:
            signal.alarm(0);record['finished_at']=stamp()
            if OUTPUT.exists():write_new(OUTPUT/'export-receipt.json',record)
if __name__=='__main__':main()
