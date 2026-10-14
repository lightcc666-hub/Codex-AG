"""Seven actual unified CLI reconstructions in fresh locked venv; no origin/SQLite."""
import json,hashlib,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path.cwd().resolve();sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
assert shutil.disk_usage('/workspace').free>=8*1024**3,'Insufficient capacity; retain prior work'
OUT=ROOT/'docs/continuation/cont44/evidence/round-4/isolated-reconstruction';OUT.mkdir(parents=True,exist_ok=False)
from scripts.check_evidence import source_files
frozen=json.loads((ROOT/'docs/continuation/cont44/planning/final-source.json').read_text());assert source_files(ROOT)==frozen['files']
temporary=Path('/workspace/cont44-final-temp-attempt-2/tmp');assert temporary.is_dir()
os.environ['TMPDIR']=str(temporary);tempfile.tempdir=str(temporary)
workspace=Path(tempfile.mkdtemp(prefix='isolated-reconstruction-',dir=temporary));checkout=workspace/'checkout';checkout.mkdir()
os.environ['ASHARE_VAR_DIR']=str(workspace/'import-origin')
from apps.api.main import create_app
from fastapi.testclient import TestClient
from test_portfolio_research import ok
origins=[workspace/'import-origin'];cases=[]
def exported(client,family,identifier,scope='DEVELOPMENT'):
    r=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle',params={'scope':scope});assert r.status_code==200,r.text
    v=r.json();assert v['bundle']['family']==family and v['bundle']['identifier']==identifier and v['bundle']['scope']==scope
    label=family.lower()+'-'+scope.lower();anchor=v['bundle_sha256']
    (OUT/(label+'-bundle.json')).write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n')
    (OUT/(label+'-trusted.sha256')).write_text(anchor+'\n')
    cases.append({'label':label,'family':family,'identifier':identifier,'scope':scope,'anchor':anchor})
for stage in ('rule','model-portfolio','comparison','walkforward','report'):
    origin=workspace/('origin-'+stage);origins.append(origin);app=create_app(origin)
    with TestClient(app) as c:
        c.headers['Authorization']='Bearer '+app.state.tokens['owner']
        if stage=='rule':
            from apps.api.quant import execute_backtest
            data=ok(c,'/datasets/demo',{});exp=ok(c,'/experiments',{'name':'isolated synthetic baseline','dataset_id':data['id']})
            ok(c,'/experiments/'+exp['id']+'/runs',{})
            j=ok(c,'/internal/jobs/claim',{'worker_id':'isolated-rule'},app,'research_worker')['job']
            result=execute_backtest(j['payload'],origin)
            ok(c,'/internal/jobs/'+j['id']+'/complete',{'worker_id':'isolated-rule','fence':j['fence'],'result':result},app,'research_worker')
            exported(c,'RULE_BASELINE',exp['id'])
        elif stage=='model-portfolio':
            from test_portfolio_research import prepare,claim_run
            from apps.api.portfolio_research import execute_portfolio
            from apps.api.core import database
            target,data,dates,_=prepare(c,app)
            with database(origin) as conn:model=conn.execute('SELECT id FROM model_experiments').fetchone()['id']
            exported(c,'MODEL',model)
            j=claim_run(c,app,target,dates);result=execute_portfolio(j['payload'],origin)
            ok(c,'/internal/jobs/'+j['id']+'/complete',{'worker_id':'portfolio-runner','fence':j['fence'],'result':result},app,'research_worker')
            exported(c,'PORTFOLIO',target['id'])
        elif stage=='comparison':
            from test_comparison_research import prepare_comparison,claim,complete
            from apps.api.comparison_research import execute_comparison
            obj,_,_=prepare_comparison(c,app);j=claim(c,app,obj)
            assert complete(c,app,j,execute_comparison(j['payload'],origin)).status_code==200
            exported(c,'COMPARISON',obj['id'])
        elif stage=='walkforward':
            from test_walkforward_portfolio_research import prepare_portfolio_plan
            from test_walkforward_research import development,selection,claim,complete
            from apps.api.walkforward_research import execute_final
            plan,*_=prepare_portfolio_plan(c,app);report,result=development(c,app,plan)
            exported(c,'WALKFORWARD',plan['id'])
            chosen=selection(c,plan,report);j=claim(c,app,plan,'FINAL',chosen)
            final=execute_final(j['payload'],origin);reply=complete(c,app,j,final)
            assert reply.status_code==200 and reply.json()['status']=='SUCCEEDED',reply.text
            exported(c,'WALKFORWARD',plan['id'],'FULL')
        else:
            from test_cont44_first_trial import register_trial
            from test_walkforward_research import development
            from apps.api.portfolio_research import read_object
            trial,_,_=register_trial(c);plan=read_object(origin,trial['plan_id'],'wf_plan');development(c,app,plan)
            body={'plan_id':plan['id'],'arm':'candidate','period':'MONTHLY','period_date':trial['period_date']}
            preview=ok(c,'/research-reports/preview',body);report=ok(c,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
            ok(c,'/research-reports/'+report['id']+'/monthly-reviews',{'expected_head_sha256':None,'assessment':'OBSERVATION_ONLY','findings':'Synthetic isolation review','next_actions':'No promotion; retain facts','reason':'Freeze governance reconstruction'})
            exported(c,'PERIOD_REPORT',report['id'])
assert len(cases)==7 and len({x['family'] for x in cases})==6
(OUT/'cases.json').write_text(json.dumps(cases,indent=2)+'\n')
for name in sorted(set(frozen['files'])|{'requirements.lock','requirements.txt','apps/web/pnpm-lock.yaml','VERSION','RELEASE.json'}):
    dst=checkout/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dst)
for case in cases:shutil.copyfile(OUT/(case['label']+'-bundle.json'),checkout/(case['label']+'-bundle.json'))
assert not (checkout/'var').exists() and not (checkout/'.venv').exists()
commands=[]
def run(label,args,env=None):
    start=time.monotonic()
    with (OUT/(label+'.log')).open('w') as stream:p=subprocess.run(args,cwd=checkout,env=env,stdout=stream,stderr=subprocess.STDOUT)
    commands.append({'label':label,'args':args,'cwd':str(checkout),'exit_code':p.returncode,'elapsed_seconds':time.monotonic()-start})
    (OUT/'commands.json').write_text(json.dumps(commands,indent=2)+'\n');assert p.returncode==0,label+' failed; logs retained'
run('create-venv',[sys.executable,'-m','venv',str(checkout/'.venv')]);python=str(checkout/'.venv/bin/python')
run('install-locked',[python,'-m','pip','install','--disable-pip-version-check','-r','requirements.lock'])
assert 'include-system-site-packages = false' in (checkout/'.venv/pyvenv.cfg').read_text()
runner=workspace/'guarded-replay.py'
runner.write_text('''import json,os,runpy,sqlite3,sys
from pathlib import Path
checkout=Path(sys.argv[1]).resolve();forbidden=[Path(p).resolve() for p in json.loads(sys.argv[2])];label=sys.argv[3];anchor=sys.argv[4];attempts=[]
def audit(event,args):
 if event.startswith('sqlite3.connect'):
  attempts.append(event);raise PermissionError('all SQLite access denied')
 if event=='open' and args and isinstance(args[0],(str,bytes,os.PathLike)):
  path=Path(os.fsdecode(args[0])).resolve()
  if any(path==p or path.is_relative_to(p) for p in forbidden):
   attempts.append(str(path));raise PermissionError('origin access denied')
def deny(*a,**kw):
 attempts.append('sqlite3.connect');raise PermissionError('all SQLite access denied')
sys.addaudithook(audit);sqlite3.connect=deny
sys.argv=['replay-experiment-bundle.py',label+'-bundle.json','--expected-sha256',anchor,'--output',label+'-result.json']
try:runpy.run_path(str(checkout/'scripts/replay-experiment-bundle.py'),run_name='__main__')
except SystemExit as e:
 if e.code:raise
assert not attempts,attempts
r=json.loads((checkout/(label+'-result.json')).read_text());assert r['status']=='EXACT' and r['numerical']['status']=='EXACT' and r['governance']['status']=='VERIFIED' and r['whole_experiment_reconstructed'] is False and r['live_authorized'] is False
if label=='walkforward-full':assert r['numerical']['final_from_retrained_model_reconstructed'] is True
(checkout/(label+'-isolation.json')).write_text(json.dumps({'origin_access_attempts':attempts,'all_sqlite_connections_denied':True,'origin_paths_denied':[str(p) for p in forbidden],'python_prefix':sys.prefix,'python_executable':sys.executable,'fresh_venv':sys.prefix!=sys.base_prefix}))
''')
env=dict(os.environ,ASHARE_VAR_DIR=str(workspace/'forbidden-new-runtime'),PYTHONPATH='')
for case in cases:
    run('actual-'+case['label'],[python,'-I',str(runner),str(checkout),json.dumps([str(ROOT),*[str(p) for p in origins]]),case['label'],case['anchor']],env)
    for suffix in ('-result.json','-isolation.json'):shutil.copyfile(checkout/(case['label']+suffix),OUT/(case['label']+suffix))
assert source_files(ROOT)==frozen['files']
assert all(hashlib.sha256((checkout/p).read_bytes()).hexdigest()==v for p,v in frozen['files'].items())
result={'status':'PASS','source_sha256':frozen['source_sha256'],'workspace':str(workspace),'original_database_used':False,'fresh_locked_venv':True,'six_families':True,'actual_reconstructions':7,'walkforward_full_actually_completed_and_retrained':True,'cases':cases,'commands':commands,'boundary':'Synthetic numerical reconstruction and captured governance verification; not whole experiment, fresh approvals, Windows or market qualification.'}
(OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
