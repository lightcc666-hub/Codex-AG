import os,sys,json,subprocess,socket,time,uuid
from pathlib import Path
import httpx,psutil
root=Path('/workspace/Codex-AG-action-pit');out=Path(__file__).parent;results=[]
def exited(record):
 try:
  p=psutil.Process(record['pid']);return p.create_time()!=record['created'] or p.status()==psutil.STATUS_ZOMBIE
 except psutil.NoSuchProcess:return True
for case in ('cancel','api_exit','supervisor_crash'):
 runtime=out/('runtime-final-'+case);assert not runtime.exists()
 with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
 env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'PYTHONDONTWRITEBYTECODE':'1'}
 state=None
 with (out/(case+'-supervisor-final.log')).open('wb') as err:
  controller=subprocess.Popen([sys.executable,'scripts/manage.py','supervise'],cwd=root,env=env,stdout=subprocess.DEVNULL,stderr=err)
  try:
   deadline=time.monotonic()+30
   while time.monotonic()<deadline:
    assert controller.poll() is None,'controller exited before readiness'
    try:state=json.loads((runtime/'processes.json').read_text())
    except (OSError,ValueError):state=None
    if state and state['status']=='READY':break
    time.sleep(.05)
   assert state and state['status']=='READY'
   assert state['supervisor']['pid']==controller.pid
   receipts=[json.loads(p.read_text()) for p in (runtime.parent/('.'+runtime.name+'-lifecycle')).glob('*.json')]
   assert len(receipts)==2 and all(r['control']['parent_death']=='SIGKILL_DIRECT_ROOT_ONLY' for r in receipts)
   duplicate=subprocess.run([sys.executable,'scripts/manage.py','start'],cwd=root,env=env,capture_output=True,timeout=10)
   assert duplicate.returncode!=0
   entry={'case':case,'duplicate_rejected':True,'parent_death_receipts':True}
   if case=='cancel':
    token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
    with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1',headers={'Authorization':'Bearer '+token},trust_env=False,timeout=20) as client:
     def post(path,body):
      r=client.post(path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())});assert r.is_success;return r.json()
     ds=post('/datasets/demo',{});experiment=post('/experiments',{'name':'持续监督合成研究','dataset_id':ds['id'],'strategy':'momentum'})
     job=post('/experiments/'+experiment['id']+'/runs',{});jid=job.get('id') or job.get('job_id') or job['job']['id']
     deadline=time.monotonic()+60
     while time.monotonic()<deadline:
      final=client.get('/jobs/'+jid).json()
      if final['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
      time.sleep(.1)
     assert final['status']=='SUCCEEDED'
     report=client.get('/experiments/'+experiment['id']+'/report').json();assert report['synthetic'] and len(report['equity_curve'])==80
     entry['actual_worker_research']='SUCCEEDED';entry['equity_points']=80
    request=subprocess.run([sys.executable,'scripts/manage.py','stop'],cwd=root,env=env,capture_output=True,text=True,timeout=35)
    assert request.returncode!=0 and 'TREE_EXIT_UNPROVEN' in request.stderr
   elif case=='api_exit':psutil.Process(state['api']['pid']).terminate()
   else:controller.kill()
   controller.wait(timeout=30);assert controller.returncode!=0
   deadline=time.monotonic()+5
   while time.monotonic()<deadline and not all(exited(state[name]) for name in ('api','worker')):time.sleep(.03)
   assert all(exited(state[name]) for name in ('api','worker'))
   saved=json.loads((runtime/'processes.json').read_text())
   assert saved['tree_exit_proven'] is False
   if case!='supervisor_crash':assert saved['status']=='SUPERVISION_STOPPED_TREE_UNPROVEN' and saved['roots_exited']
   attempt=subprocess.run([sys.executable,'scripts/manage.py','start'],cwd=root,env=env,capture_output=True,timeout=10);assert attempt.returncode!=0
   before=(runtime/'processes.json').read_bytes()
   again=subprocess.run([sys.executable,'scripts/manage.py','stop'],cwd=root,env=env,capture_output=True,timeout=25);assert again.returncode!=0
   assert (runtime/'processes.json').read_bytes()==before
   entry.update(roots_exited=True,record_preserved=True,restart_blocked=True,repeated_stop_preserved_record=True,tree_exit_proven=False,live_enabled=False)
   results.append(entry)
  finally:
   if controller.poll() is None:controller.kill();controller.wait(timeout=5)
   if state:
    for name in ('api','worker'):
     if name in state and not exited(state[name]):psutil.Process(state[name]['pid']).kill()
(out/'journey-final-result.json').write_text(json.dumps(results,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(results,ensure_ascii=False))
