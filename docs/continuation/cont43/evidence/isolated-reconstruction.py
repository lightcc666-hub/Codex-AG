"""Fresh locked Python environment, no origin DB access, actual baseline rebuild."""
import json,hashlib,os,shutil,subprocess,sys,tempfile,time
from pathlib import Path
ROOT=Path.cwd().resolve();sys.path.insert(0,str(ROOT));sys.path.insert(0,str(ROOT/'tests'))
OUT=ROOT/'docs/continuation/cont43/evidence/round-4/isolated-reconstruction'
OUT.mkdir(parents=True,exist_ok=False)
from scripts.check_evidence import source_files
frozen=json.loads((ROOT/'docs/continuation/cont43/planning/final-source.json').read_text())
assert source_files(ROOT)==frozen['files']
workspace=Path(tempfile.mkdtemp(prefix='cont43-isolated-reconstruction-',dir='/workspace'))
temporary=Path('/workspace/cont43-final-temp/tmp');temporary.mkdir(parents=True,exist_ok=True)
os.environ['TMPDIR']=str(temporary);tempfile.tempdir=str(temporary)
origin=workspace/'export-origin';checkout=workspace/'checkout';checkout.mkdir()
os.environ['ASHARE_VAR_DIR']=str(origin)
from apps.api.main import create_app
from fastapi.testclient import TestClient
from tests.test_cont42_report_governance import prepared, POLICY
from test_portfolio_research import ok
app=create_app(origin)
with TestClient(app) as client:
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    plan,policy,binding,body=prepared(client,app)
    enhanced_policy=ok(client,'/research-report-policies',{**POLICY,'fee_basis':'BEFORE_FEES_DIAGNOSTIC','benchmark_mode':'EQUAL_WEIGHT'})
    ok(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':enhanced_policy['id'],'expected_head_sha256':binding['head_sha256'],'reason':'Freeze CONT43 monthly cost and equal-weight diagnostics'})
    body={**body,'period':'MONTHLY'}
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    assert report['content']['period']=='MONTHLY'
    assert report['content']['policy']['fee_basis']=='BEFORE_FEES_DIAGNOSTIC'
    assert report['content']['policy']['benchmark_mode']=='EQUAL_WEIGHT'
    assert report['content']['official_evaluation_fee_basis']=='AFTER_COST'
    assert report['content']['analysis']['positions']['schema_version']=='position-cycles-v1'
    response=client.get('/api/v1/research-reports/'+report['id']+'/bundle');assert response.status_code==200,response.text
    bundle=response.json()
# Freeze the portable input and separately retained provenance anchor.
(OUT/'report-bundle.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2)+'\n')
(OUT/'trusted-bundle.sha256').write_text(bundle['bundle_sha256']+'\n')
files=set(frozen['files'])|{'requirements.lock','requirements.txt','apps/web/pnpm-lock.yaml','VERSION','RELEASE.json'}
for name in sorted(files):
    dst=checkout/name;dst.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(ROOT/name,dst)
shutil.copyfile(OUT/'report-bundle.json',checkout/'report-bundle.json')
assert not (checkout/'var').exists() and not (checkout/'.venv').exists()
commands=[]
def run(label,args,env=None):
    start=time.monotonic()
    with (OUT/(label+'.log')).open('w') as stream:
        p=subprocess.run(args,cwd=checkout,env=env,stdout=stream,stderr=subprocess.STDOUT)
    commands.append({'label':label,'args':args,'cwd':str(checkout),'exit_code':p.returncode,'elapsed_seconds':time.monotonic()-start})
    (OUT/'commands.json').write_text(json.dumps(commands,indent=2)+'\n')
    assert p.returncode==0,label+' failed; logs retained'
run('create-venv',[sys.executable,'-m','venv',str(checkout/'.venv')])
python=str(checkout/'.venv/bin/python')
run('install-locked',[python,'-m','pip','install','--disable-pip-version-check','-r','requirements.lock'])
assert 'include-system-site-packages = false' in (checkout/'.venv/pyvenv.cfg').read_text()
# Audit-hook denial covers attempted file reads, even if caught by product code.
# SQLite connection denial proves reconstruction cannot silently use any DB.
runner=workspace/'guarded-replay.py'
runner.write_text('''import json,os,runpy,sqlite3,sys\nfrom pathlib import Path\ncheckout=Path(sys.argv[1]).resolve();forbidden=[Path(p).resolve() for p in sys.argv[2:4]];anchor=sys.argv[4]\nattempts=[]\ndef audit(event,args):\n if event=='open' and args and isinstance(args[0],(str,bytes,os.PathLike)):\n  path=Path(os.fsdecode(args[0])).resolve()\n  if any(path==p or path.is_relative_to(p) for p in forbidden):\n   attempts.append(str(path));raise PermissionError('origin access denied')\ndef deny(*a,**kw):\n attempts.append('sqlite3.connect');raise PermissionError('all SQLite access denied')\nsys.addaudithook(audit);sqlite3.connect=deny\nsys.argv=['replay-report-bundle.py','report-bundle.json','--expected-sha256',anchor,'--output','reconstruction.json']\ntry:runpy.run_path(str(checkout/'scripts/replay-report-bundle.py'),run_name='__main__')\nexcept SystemExit as e:\n if e.code:raise\nassert not attempts,attempts\nr=json.loads((checkout/'reconstruction.json').read_text());assert r['status']=='EXACT' and r['development_training_reconstructed'] is True and r['whole_experiment_reconstructed'] is False\nassert all(c['status']=='MATCH' for c in r['checks'].values())\n(checkout/'isolation.json').write_text(json.dumps({'origin_access_attempts':attempts,'all_sqlite_connections_denied':True,'origin_paths_denied':[str(p) for p in forbidden],'python_prefix':sys.prefix,'python_executable':sys.executable,'fresh_venv':sys.prefix!=sys.base_prefix}))\n''')
env=dict(os.environ,ASHARE_VAR_DIR=str(workspace/'forbidden-new-runtime'),PYTHONPATH='')
run('actual-reconstruction',[python,'-I',str(runner),str(checkout),str(ROOT),str(origin),bundle['bundle_sha256']],env)
for name in ['reconstruction.json','isolation.json']:shutil.copyfile(checkout/name,OUT/name)
assert source_files(ROOT)==frozen['files']
assert all(hashlib.sha256((checkout/p).read_bytes()).hexdigest()==v for p,v in frozen['files'].items())
result={'status':'PASS','source_sha256':frozen['source_sha256'],'workspace':str(workspace),'original_database_used':False,
        'fresh_locked_venv':True,'training_report_reconstructed':True,'monthly_before_fees_equal_weight_report_reconstructed':True,'position_cycles_bound':True,'external_anchor_sha256':bundle['bundle_sha256'],
        'report_id':report['id'],'plan_id':plan['id'],'commands':commands,
        'boundary':'Linux synthetic DEVELOPMENT baseline plus fixed period report. No FINAL/governance/admission/Windows/real market claim.'}
(OUT/'result.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(result,ensure_ascii=False))
