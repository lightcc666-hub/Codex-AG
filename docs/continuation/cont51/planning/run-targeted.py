"""One explicit validation invocation. Retain every attempt; no cleanup or retry."""
from pathlib import Path
import argparse,datetime,fcntl,hashlib,json,os,shutil,signal,subprocess,sys,time
ROOT=Path('/workspace/Codex-AG');BASE=ROOT/'docs/continuation/cont51/evidence'
MIB=1024**2;FINAL_TMP=7*1024**3;FINAL_WORK=1280*MIB
ROUND_LIMITS={1:256*MIB,2:256*MIB,3:512*MIB}
if sys.flags.optimize:raise SystemExit('Optimized guards forbidden')
p=argparse.ArgumentParser();p.add_argument('--round',type=int,choices=[1,2,3],required=True);p.add_argument('--label',required=True);p.add_argument('--execute',action='store_true');p.add_argument('command',nargs=argparse.REMAINDER);a=p.parse_args()
assert a.label.replace('-','').replace('_','').isalnum() and len(a.label)<80
cmd=a.command[1:] if a.command[:1]==['--'] else a.command
assert cmd and cmd[0] in (str(ROOT/'.venv/bin/python'),'node','npm')
roundtmp=Path('/tmp')/f'cont51-round{a.round}';tmp=roundtmp/a.label;out=BASE/f'round-{a.round}'/a.label

def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def allocated(root):
 seen=set();total=0
 if not root.exists():return 0
 for d,dirs,files in os.walk(root,followlinks=False):
  for f in [Path(d),*[Path(d)/n for n in dirs+files]]:
   try:s=f.lstat()
   except FileNotFoundError:continue
   key=(s.st_dev,s.st_ino)
   if key not in seen:seen.add(key);total+=s.st_blocks*512
 return total

def free():return {s:shutil.disk_usage(s).free for s in ['/workspace','/tmp']}
def source():
 files={}
 for d in ['apps/api','apps/web/src','apps/web/tests','tests','scripts','packages','services']:
  for f in sorted((ROOT/d).rglob('*')):
   if f.is_file() and f.suffix in ('.py','.mjs','.cjs','.ts','.tsx','.css','.json') and '__pycache__' not in f.parts:files[str(f.relative_to(ROOT))]=hashlib.sha256(f.read_bytes()).hexdigest()
 for n in ['VERSION','RELEASE.json','requirements.lock','apps/web/pnpm-lock.yaml']:
  files[n]=hashlib.sha256((ROOT/n).read_bytes()).hexdigest()
 return files
if not a.execute:
 print(json.dumps({'status':'PLAN_NOT_RUN','round':a.round,'out':str(out),'tmp':str(tmp),'round_cumulative_limit':ROUND_LIMITS[a.round],'command':cmd}));raise SystemExit()
with open('/workspace/c48-verify.lock','a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 assert not out.exists() and not tmp.exists(),'retain previous attempts'
 limit=ROUND_LIMITS[a.round];future=sum(v for k,v in ROUND_LIMITS.items() if k>a.round)
 prior=allocated(roundtmp);assert prior<limit
 beforefree=free();assert beforefree['/workspace']>=FINAL_WORK and beforefree['/tmp']>=FINAL_TMP+future+limit-prior,'Full final acceptance reservation unavailable'
 out.mkdir(parents=True);tmp.mkdir(parents=True);(tmp/'temp').mkdir()
 if cmd[0].endswith('/python') and '-m' in cmd and 'pytest' in cmd:
  cmd += ['-p','no:cacheprovider','--basetemp',str(tmp/'pytest')]
 env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUNBUFFERED':'1','TMPDIR':str(tmp/'temp'),'TEMP':str(tmp/'temp'),'TMP':str(tmp/'temp'),'ASHARE_VAR_DIR':str(tmp/'bootstrap')}
 before=source();record={'started_at':stamp(),'round':a.round,'round_cumulative_limit':limit,'command':cmd,'source_files':before,'free_before':beforefree,'round_prior_bytes':prior,'temp':str(tmp),'status':'RUNNING'}
 (out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
 reason=None;peak=prior;started=time.monotonic()
 with (out/'output.log').open('x') as log:
  child=subprocess.Popen(cmd,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True)
  record['pid']=child.pid;(out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
  while child.poll() is None:
   used=allocated(roundtmp);peak=max(peak,used);f=free()
   if used>limit or time.monotonic()-started>600 or f['/tmp']<FINAL_TMP+future or f['/workspace']<FINAL_WORK or allocated(out)>16*MIB:
    reason='CAPACITY_OR_TIME_ENVELOPE';os.killpg(child.pid,signal.SIGTERM)
    try:child.wait(timeout=10)
    except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL)
    break
   try:child.wait(timeout=1)
   except subprocess.TimeoutExpired:pass
  child.wait()
 after=source();record.update(finished_at=stamp(),exit_code=child.returncode,termination_reason=reason,source_unchanged=before==after,round_retained_bytes=allocated(roundtmp),peak_observed_bytes=peak,free_after=free())
 record['elapsed_seconds']=time.monotonic()-started
 record['output_allocated_bytes']=allocated(out)
 record['terminal_record_reserve_bytes']=65536
 record['terminal_budget_ok']=(record['round_retained_bytes']<=limit and record['elapsed_seconds']<=600 and record['output_allocated_bytes']+65536<=16*MIB and record['free_after']['/workspace']>=FINAL_WORK+65536 and record['free_after']['/tmp']>=FINAL_TMP+future)
 record['status']='PASS' if child.returncode==0 and reason is None and before==after and record['terminal_budget_ok'] else 'FAIL'
 (out/'record.json').write_text(json.dumps(record,indent=2)+'\n')
 print(json.dumps({k:v for k,v in record.items() if k!='source_files'}));raise SystemExit(0 if record['status']=='PASS' else 1)
