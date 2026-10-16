"""Explicit one-shot targeted validation; no cleanup, installs or automatic retry."""
from pathlib import Path
import datetime,fcntl,hashlib,json,os,shutil,subprocess,sys,time,signal,tarfile
ROOT=Path('/workspace/Codex-AG');label=sys.argv[1];tests=sys.argv[2:]
assert label.replace('-','').isalnum() and tests and tests == ['docs/continuation/cont50/planning/finite-journey-verification.py']
OUT=ROOT/'docs/continuation/cont50/evidence'/label;TMP=Path('/tmp')/('cont50-'+label)
def stamp():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def hashes():return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for base in ['apps/api','tests','scripts'] for p in sorted((ROOT/base).rglob('*.py')) if '__pycache__' not in str(p)}
def used(path):
 total=0
 for root,dirs,files in os.walk(path):
  for n in files:
   try:total+=os.lstat(os.path.join(root,n)).st_blocks*512
   except FileNotFoundError:pass
 return total
with open('/workspace/c48-verify.lock','a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 import psutil
 for p in psutil.process_iter(['pid','cmdline']):
  args=p.info['cmdline'] or []
  if p.pid!=os.getpid() and ('-m' in args and 'pytest' in args or any(Path(x).name in ['validate-release.py','verify.py'] for x in args[1:3])):raise SystemExit('existing test coordinator '+str(p.pid))
 assert not OUT.exists() and not TMP.exists(),'retain prior attempt'
 free={p:shutil.disk_usage(p).free for p in ['/workspace','/tmp']}
 assert free['/workspace']>=536870912+2097152 and free['/tmp']>=536870912+268435456
 before=hashes();before.update({n:hashlib.sha256((ROOT/n).read_bytes()).hexdigest() for n in [*tests, str(Path(__file__).resolve().relative_to(ROOT))]});OUT.mkdir();TMP.mkdir()
 with tarfile.open(OUT/'source.tar.gz','w:gz') as archive:
  for name in before:archive.add(ROOT/name,arcname=name,recursive=False)
 assert all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in before.items()),'source changed while preserving snapshot'
 command=[str(ROOT/'.venv/bin/python'),'-m','pytest',*tests,'-q','-p','no:cacheprovider','--basetemp='+str(TMP/'py'),'--junitxml='+str(OUT/'result.xml')]
 record={'started_at':stamp(),'command':command,'files':before,'free_before':free,'scope':'SUPPLEMENTAL_FROZEN_CANDIDATE_JOURNEYS_NOT_FINAL_FULL_SUITE','tmp_budget':268435456,'workspace_budget':2097152,'wall_limit':600}
 (OUT/'started.json').write_text(json.dumps(record,indent=2))
 env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','TMPDIR':str(TMP),'ASHARE_VAR_DIR':str(TMP/'bootstrap')}
 reason=None;peak={'tmp':0,'workspace':0}
 with (OUT/'pytest.log').open('xb') as log:
  child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT,start_new_session=True);start=time.monotonic()
  while child.poll() is None:
   alloc={'tmp':used(TMP),'workspace':used(OUT)};peak={k:max(peak[k],alloc[k]) for k in peak}
   if alloc['tmp']>268435456 or alloc['workspace']>2097152 or time.monotonic()-start>600 or any(shutil.disk_usage(p).free<536870912 for p in free):
    reason='TARGETED_BUDGET_EXCEEDED';os.killpg(child.pid,signal.SIGTERM)
    try:child.wait(timeout=10)
    except subprocess.TimeoutExpired:os.killpg(child.pid,signal.SIGKILL)
    break
   try:child.wait(timeout=.5)
   except subprocess.TimeoutExpired:pass
  child.wait()
 record.update(finished_at=stamp(),exit_code=child.returncode,termination_reason=reason,peak_observed=peak,retained_bytes={'tmp':used(TMP),'workspace':used(OUT)},source_unchanged=all(hashlib.sha256((ROOT/n).read_bytes()).hexdigest()==h for n,h in before.items()),free_after={p:shutil.disk_usage(p).free for p in free})
 record['status']='PASS' if record['exit_code']==0 and record['termination_reason'] is None and record['source_unchanged'] and record['retained_bytes']['tmp']<=268435456 and record['retained_bytes']['workspace']<=2097152 and min(record['free_after'].values())>=536870912 else 'FAIL'
 (OUT/'result.json').write_text(json.dumps(record,indent=2));print(json.dumps({k:v for k,v in record.items() if k!='files'}));sys.exit(0 if record['status']=='PASS' else 1)
