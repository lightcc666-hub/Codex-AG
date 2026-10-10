"""Actual archived v29 source -> current v30 package, real stopped-process upgrade.
Run explicitly with --old-source; not a claim about any user's installation.
"""
import argparse,json,os,subprocess,sys,tempfile,time,sqlite3,shutil,hashlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4];sys.path.insert(0,str(ROOT))
from scripts import release_packages as packages,application_releases as controller
from scripts.release_processes import start_active,stop_active
import httpx
p=argparse.ArgumentParser();p.add_argument('--old-source',required=True);p.add_argument('--output',required=True);args=p.parse_args()
old=Path(args.old_source).resolve();assert (old/'VERSION').read_text().strip()=='0.29.0-rc.1'
frozen=json.loads((old/'docs/continuation/cont29/planning/final-source.json').read_text())
assert all(hashlib.sha256((old/n).read_bytes()).hexdigest()==h for n,h in frozen['files'].items())
with tempfile.TemporaryDirectory(prefix='cont30-real-v30-upgrade-') as td:
 base=Path(td);runtime=base/'v29-runtime';install=base/'installation';(install/'controller').mkdir(parents=True)
 env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(runtime),PYTHONPATH=str(old),PYTHONDONTWRITEBYTECODE='1')
 proc=subprocess.run([sys.executable,'-c','from apps.api.main import app; print("actual-v29-runtime-initialized")'],cwd=old,env=env,text=True,capture_output=True)
 assert proc.returncode==0,proc.stderr
 with sqlite3.connect(runtime/'business.sqlite') as c:
  assert c.execute('PRAGMA user_version').fetchone()[0]==0
  assert c.execute("SELECT name FROM sqlite_master WHERE name='minute_snapshots'").fetchall()
 entries={};packages_out=[]
 for label,source,version in [('old',old,'0.29.0-rc.1'),('new',ROOT,'0.30.0-rc.1')]:
  # Fresh source tree with only package-selected files avoids all historical evidence.
  tree=base/(label+'-source');tree.mkdir()
  for dirname in packages.TREE_ROOTS:
   if (source/dirname).exists():shutil.copytree(source/dirname,tree/dirname,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
  for name in packages.ROOT_FILES|packages.WEB_FILES:
   if (source/name).is_file():
    target=tree/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source/name,target)
  (tree/'VERSION').write_text(version+'\n');(tree/'RELEASE.json').write_text(json.dumps({'version':version,'scope':'ISOLATED_ACTUAL_V29_RECOVERY_ENGINEERING'}))
  schema=[{'database':db,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0],'write_version':0} for db in sorted(packages.DATABASES)]
  migrations=[]
  if label=='old':
   next(x for x in schema if x['database']=='business.sqlite').update(read_versions=[0,2],write_version=2)
   migrations=[{'registered_id':'offline-minute-metadata-v1','database':'business.sqlite','from_version':0,'to_version':2,'reversible':True}]
  else:
   next(x for x in schema if x['database']=='business.sqlite').update(read_versions=[2],write_version=2)
  result=packages.build_package(tree,base/(label+'.zip'),release_id=label,application_version=version,schema_contract=schema,config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=migrations)
  entries[label]={**{k:result[k] for k in ('archive_sha256','manifest_sha256','source_identity_sha256')},'approved':True,'application_version':version,'approval_provenance_ref':'CONT30-isolated-reviewed-engineering-only'}
  (install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':entries}))
  packages.register_package(install,base/(label+'.zip'),label);packages_out.append({'label':label,**{k:result[k] for k in ('archive_sha256','source_identity_sha256')}})
 initial=controller.initialize_installation(install,approved_release_id='old',source_runtime=runtime,operation_id='initialize-v29',idempotency_key='initialize-v29')
 creds=json.loads((install/'controller/auth_tokens.json').read_text());first=start_active(install)
 try:assert first['health']['application_version']=='0.29.0-rc.1'
 finally:stop_active(install)
 check=controller.precheck(install,release_id='new');changed=controller.activate(install,release_id='new',precheck_id=check['precheck_id'],operation_id='upgrade-v30',idempotency_key='upgrade-v30',expected_generation=1)
 second=start_active(install)
 try:
  assert second['health']['application_version']=='0.30.0-rc.1' and second['health']['schema_versions']['business.sqlite']==2
  with httpx.Client(base_url=f"http://127.0.0.1:{second['port']}",headers={'Authorization':'Bearer '+creds['owner']},trust_env=False,timeout=45) as client:
   def post(path,body,key):
    r=client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key});assert r.status_code in (200,201,202),r.text;return r.json()
   template=client.get('/api/v1/minute-research/template').json();snap=post('/minute-snapshots',template['tape'],'snapshot')
   manifest=post('/minute-replays',{'name':'v29真实源码升级回滚恢复工程验证','snapshot_id':snap['id'],'config':template['config'],'account':template['account']},'manifest')
   job=post('/minute-replays/'+manifest['id']+'/runs',{},'run');deadline=time.monotonic()+45
   while time.monotonic()<deadline:
    value=client.get('/api/v1/jobs/'+job['id']).json()
    if value['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
    time.sleep(.2)
   assert value['status']=='SUCCEEDED',value
   report=client.get('/api/v1/minute-replays/'+manifest['id']+'/report');assert report.status_code==200,report.text
   report_hash=report.json()['content_sha256']
 finally:stop_active(install)
 plan=controller.plan_rollback(install,target_activation_id='upgrade-v30')
 rollback=controller.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback-v29',idempotency_key='rollback-v29',expected_generation=2)
 assert rollback['state']=='RECOVERY_REQUIRED'
 retained=Path(rollback['retained_branch']['restored_copy'])
 with sqlite3.connect(retained/'business.sqlite') as c:assert c.execute('SELECT COUNT(*) FROM minute_reports').fetchone()[0]==1
 restored=controller._runtime(install,rollback['activation'])
 with sqlite3.connect(restored/'business.sqlite') as c:
  assert c.execute('PRAGMA user_version').fetchone()[0]==2
  assert c.execute('SELECT COUNT(*) FROM minute_reports').fetchone()[0]==0
 from scripts import release_recovery as recovery
 recovery_checks=[];recovery_wait_started=time.monotonic();recovery_deadline=recovery_wait_started+95
 while True:
  try:
   preview=recovery.preview_recovery(install,release_id='new');break
  except controller.ReleaseError as exc:
   if exc.code!='RECENT_WORKER' or time.monotonic()>=recovery_deadline:raise
   recovery_checks.append({'code':exc.code,'elapsed_seconds':round(time.monotonic()-recovery_wait_started,3)})
   time.sleep(5)
 recovery_wait_seconds=round(time.monotonic()-recovery_wait_started,3)
 assert preview['status']=='READY_FOR_EXPLICIT_APPROVAL',preview
 recovered=recovery.approve_recovery(install,preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],expected_generation=3,operation_id='recover-v30',idempotency_key='recover-v30',actor='isolated-engineering-owner',reason='Review retained real minute job and keep stopped',confirmation=recovery.CONFIRMATION)
 assert recovered['state']=='ACTIVE_RESEARCH'
 third=start_active(install)
 try:
  with httpx.Client(base_url=f"http://127.0.0.1:{third['port']}",headers={'Authorization':'Bearer '+creds['owner']},trust_env=False,timeout=45) as client:
   report=client.get('/api/v1/minute-replays/'+manifest['id']+'/report');assert report.status_code==200,report.text
   assert report.json()['content_sha256']==report_hash
   assert client.get('/api/v1/runtime-controls').json()['stopped'] is True
 finally:stop_active(install)
 record={'status':'PASS','old_source_sha256':frozen['source_sha256'],'old_version':'0.29.0-rc.1','new_version':'0.30.0-rc.1','actual_old_code_initialized_runtime':True,'actual_api_worker_minute_job':True,'schema_from':2,'schema_to':2,'rollback_state':rollback['state'],'later_minute_report_retained':True,'minute_report_sha256':report_hash,'recovered_state':recovered['state'],'business_stopped':True,'actual_recovered_report_readable':True,'inherited_heartbeat_checks':recovery_checks,'quiet_period_wait_seconds':recovery_wait_seconds,'packages':packages_out,'scope':'LOCAL_ISOLATED_ENGINEERING_NOT_USER_DEVICE_OR_DEPLOYMENT'}
 Path(args.output).write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n');print(json.dumps(record,ensure_ascii=False))
