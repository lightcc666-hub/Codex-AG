"""Small real-API regression only; does not replace new frozen full acceptance."""
import os,sys,json,hashlib,socket,subprocess,uuid,fcntl,signal,datetime,shutil,time
from pathlib import Path
import httpx
import selectors,argparse
ROOT=Path(__file__).resolve().parents[4]
WORK=Path('/workspace/cont52-third-runs/preflight-fixture')
OUT=ROOT/'docs/continuation/cont52/evidence/third-preflight-fixture'
PYTHON=Path('/workspace/cont52-venv/bin/python')
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
parser=argparse.ArgumentParser(description=__doc__)
parser.add_argument('--budget',type=Path,required=True)
BUDGET_PATH=parser.parse_args().budget.resolve()
assert BUDGET_PATH==ROOT/'docs/continuation/cont52/planning/third-environment-budget.json','Unexpected budget path'
BUDGET=json.loads(BUDGET_PATH.read_text())
BUDGET_SHA=sha(BUDGET_PATH)
assert BUDGET['status']=='GO','Budget not approved'
def capacity():
 assert sha(BUDGET_PATH)==BUDGET_SHA,'Budget changed during preflight'
 free=shutil.disk_usage('/workspace').free
 assert free>=BUDGET['workspace_reserve_bytes'] and shutil.disk_usage('/tmp').free>=BUDGET['tmp_reserve_bytes'],'Disk reserve breached'
 assert BUDGET['initial_workspace_free_bytes']-free<=BUDGET['total_budget_bytes']-BUDGET['workspace_reserve_bytes'],'Cumulative envelope exceeded'
 assert BUDGET['initial_tmp_free_bytes']-shutil.disk_usage('/tmp').free<=BUDGET['tmp_increment_limit_bytes'],'Tmp envelope exceeded'
 total=0
 def onerror(exc):
  if not isinstance(exc,FileNotFoundError):raise exc
 for root in (WORK,OUT):
  for directory,dirs,names in os.walk(root,onerror=onerror,followlinks=False):
   for path in [Path(directory),*(Path(directory)/n for n in names)]:
    try:total+=path.lstat().st_blocks*512
    except FileNotFoundError:pass  # Live publication may atomically rename a staging file between walk and stat.
 assert total<=100*1024**2,'Targeted 100MiB budget exceeded; preserve partial output'
 return total
capacity()
lock=open('/workspace/cont52-verification.lock','a+');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
WORK.mkdir(parents=True,exist_ok=False);OUT.mkdir(parents=True,exist_ok=False)
(WORK/'tmp').mkdir();runtime=WORK/'runtime'
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(runtime),'ASHARE_EVIDENCE_DIR':str(OUT),'CHROMIUM_PATH':'/usr/bin/chromium','TMPDIR':str(WORK/'tmp'),'PYTHONDONTWRITEBYTECODE':'1'}
script=ROOT/'scripts/browser-cont52-stress.cjs'
record={'status':'RUNNING','scope':'TARGETED_FIXTURE_REGRESSION_NOT_FULL_ACCEPTANCE','started_at':stamp(),'script_sha256':sha(script),'budget_sha256':BUDGET_SHA,'events':[]}
def save(): (OUT/'coordinator.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
def lifecycle(action):
 r=subprocess.run([str(PYTHON),'scripts/manage.py',action],cwd=ROOT,env=env,capture_output=True,text=True,timeout=60)
 clean='\n'.join('登录令牌：[REDACTED]' if '登录令牌：' in line else line for line in r.stdout.splitlines())
 record['events'].append({'action':action,'code':r.returncode,'stdout':clean,'stderr':r.stderr});save();return r.returncode
save();code=1
try:
 assert lifecycle('start')==0
 capacity()
 token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
 with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1',headers={'Authorization':'Bearer '+token},timeout=40) as api:
  def post(path,body):
   r=api.post(path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())});assert r.is_success,(path,r.status_code,r.text);return r.json()
  demo=post('/datasets/demo',{})
  initial=api.get('/datasets/'+demo['id']+'/rows');assert initial.status_code==200
  config={'name':'CONT52 sealed shared demo precondition'}
  preview=post('/first-trial/preview',config)
  trial=post('/first-trial/register',{**config,'expected_preview_sha256':preview['preview_sha256']})
  sealed=api.get('/datasets/'+demo['id']+'/rows');assert sealed.status_code==409,sealed.text
  assert 'SEALED_HOLDOUT_ACCESS' in sealed.text,sealed.text
  record['precondition']={'shared_demo_id':demo['id'],'initial_rows_status':200,'registered_trial_id':trial['id'],'sealed_rows_status':409,'sealed_response':sealed.json()};save()
  with (OUT/'browser.log').open('xb') as log:
   child=subprocess.Popen(['node',str(script)],cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
   selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
   log_bytes=0
   try:
    deadline=time.monotonic()+180
    while child.poll() is None or selector.get_map():
     capacity()
     if time.monotonic()>deadline:raise TimeoutError('Target browser deadline')
     for key,_ in selector.select(timeout=1):
      chunk=os.read(key.fileobj.fileno(),65536)
      if not chunk:selector.unregister(key.fileobj);continue
      if log_bytes+len(chunk)>10*1024**2:raise RuntimeError('Browser log 10MiB cap reached; existing output retained')
      log.write(chunk);log.flush();log_bytes+=len(chunk)
    code=child.returncode;record['allocated_bytes_after_browser']=capacity()
   except Exception:
    if child.poll() is None:
     os.killpg(child.pid,signal.SIGTERM)
     try:child.wait(timeout=10)
     except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL);child.wait()
    raise
   finally:
    selector.close();child.stdout.close()
    record['browser_log_bytes']=log_bytes
  assert code==0,'Target browser failed; retained log'
  after=api.get('/datasets/'+demo['id']+'/rows');assert after.status_code==409 and 'SEALED_HOLDOUT_ACCESS' in after.text
  record['shared_guard_after']={'status':409,'response':after.json()}
  assert sha(script)==record['script_sha256'],'Target script changed'
  summary=json.loads((OUT/'cont52-browser-summary.json').read_text());assert summary['status']=='PASS'
  record['target_summary_sha256']=sha(OUT/'cont52-browser-summary.json');record['allocated_bytes_final']=capacity();record['status']='PASS'
except Exception as exc:
 record['status']='FAIL';record['error_type']=type(exc).__name__;record['error']=str(exc);code=1
finally:
 stop=lifecycle('stop');diagnose=lifecycle('diagnose')
 with socket.socket() as sock:closed=sock.connect_ex(('127.0.0.1',port))!=0
 record.update(finished_at=stamp(),port_closed=closed,process_record_removed=not(runtime/'processes.json').exists())
 if stop!=0 or diagnose!=1 or not closed or not record['process_record_removed']:record['status']='FAIL';code=1
 save()
print(json.dumps({'status':record['status'],'scope':record['scope']}));sys.exit(code)
