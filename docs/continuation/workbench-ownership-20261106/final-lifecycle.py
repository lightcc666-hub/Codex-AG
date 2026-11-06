import os,sys,json,subprocess,socket,time,uuid,hashlib
from pathlib import Path
import httpx
root=Path('/workspace/Codex-AG-action-pit');out=Path(__file__).parent;runtime=out/'final-managed-runtime'
assert not runtime.exists(),'Must use a fresh synthetic runtime'
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
env=dict(os.environ,ASHARE_VAR_DIR=str(runtime),ASHARE_PORT=str(port),PYTHONDONTWRITEBYTECODE='1')
record={'synthetic':True,'real_observation_days':0,'live_enabled':False,'steps':[]}
def command(action):
 r=subprocess.run([str(root/'.venv/bin/python'),'scripts/manage.py',action],cwd=root,env=env,capture_output=True,text=True,timeout=45)
 record['steps'].append({'action':action,'exit_code':r.returncode})
 # start output contains a generated fixture credential: never retain it.
 if action=='diagnose' and r.returncode==0:record['steps'][-1]['status']=json.loads(r.stdout)['status']
 assert r.returncode==0,f'{action} failed; inspect isolated logs locally'
def post(c,path,body,key=None):
 r=c.post(path,json=body,headers={'Idempotency-Key':key or str(uuid.uuid4())});assert r.status_code<300,(path,r.status_code);return r.json()
try:
 command('start');command('diagnose')
 first_processes=json.loads((runtime/'processes.json').read_text())
 token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
 with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=20) as c:
  ds=post(c,'/datasets/demo',{});assert ds['synthetic'] is True
  exp=post(c,'/experiments',{'name':'恢复后当前版本合成研究','dataset_id':ds['id'],'strategy':'momentum'})
  request_key=str(uuid.uuid4())
  job=post(c,'/experiments/'+exp['id']+'/runs',{},request_key)
  assert post(c,'/experiments/'+exp['id']+'/runs',{},request_key)==job
  record['same_request_key_same_job']=True
  jid=job.get('id') or job.get('job_id') or job['job']['id']
  deadline=time.monotonic()+90
  while time.monotonic()<deadline:
   final=c.get('/jobs/'+jid).json()
   if final['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
   time.sleep(.2)
  assert final['status']=='SUCCEEDED',final['status']
  report=c.get('/experiments/'+exp['id']+'/report').json();assert report['synthetic'] is True and len(report['equity_curve'])>=20
  assert final['worker']==first_processes['worker_id']
  record.update(job_id=jid,worker_matches_managed_process=True,job_fence=final['fence'])
  jobs_before=c.get('/jobs').json()
  report_hash=hashlib.sha256(json.dumps(report,sort_keys=True).encode()).hexdigest()
  record.update(dataset_id=ds['id'],experiment_id=exp['id'],job_status=final['status'],equity_points=len(report['equity_curve']),report_sha256=report_hash)
  model=post(c,'/model-experiments',{'name':'受管所有权模型训练','dataset_id':ds['id']})
  mj=post(c,'/model-experiments/'+model['id']+'/runs',{})
  mid=mj.get('id') or mj.get('job_id') or mj['job']['id']
  deadline=time.monotonic()+90
  while time.monotonic()<deadline:
   mf=c.get('/jobs/'+mid).json()
   if mf['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
   time.sleep(.2)
  assert mf['status']=='SUCCEEDED',mf.get('error')
  assert c.get('/model-experiments/'+model['id']).json()['status']=='COMPLETED'
  record['actual_model_worker_succeeded']=True
  jobs_before=c.get('/jobs').json()
 command('stop');assert not (runtime/'processes.json').exists()
 import psutil
 for name in ('api','worker'):
  proc=first_processes[name]
  assert not psutil.pid_exists(proc['pid']) or psutil.Process(proc['pid']).create_time()!=proc['created'] or psutil.Process(proc['pid']).status()==psutil.STATUS_ZOMBIE
 with socket.socket() as probe:assert probe.connect_ex(('127.0.0.1',port))!=0
 record['first_stop_processes_ended_and_port_released']=True
 command('start');command('diagnose')
 with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=20) as c:
  restored=c.get('/experiments/'+exp['id']+'/report');assert restored.status_code==200
  assert hashlib.sha256(json.dumps(restored.json(),sort_keys=True).encode()).hexdigest()==report_hash
  record['restart_report_exact']=True
  assert c.get('/jobs').json()==jobs_before
  record['restart_jobs_unchanged']=True
finally:
 if (runtime/'processes.json').exists():command('stop')
 record['managed_process_record_removed']=not (runtime/'processes.json').exists()
 (out/'lifecycle-result.json').write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(record,ensure_ascii=False))
