"""Explicit single CONT50 UI preflight, own services, no installation/cleanup."""
from pathlib import Path
import datetime,fcntl,hashlib,json,os,shutil,socket,subprocess,time,tarfile
ROOT=Path('/workspace/Codex-AG');OUT=ROOT/'docs/continuation/cont50/evidence/waiting-ui-attempt1';TMP=Path('/tmp/cont50-waiting-ui-attempt1');PY=ROOT/'.venv/bin/python'
def hashes():return {str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for scope in ('apps/api','apps/web/src','apps/web/tests','scripts') for p in sorted((ROOT/scope).rglob('*')) if p.is_file() and p.suffix in {'.py','.ts','.tsx','.css','.mjs','.cjs'} and '__pycache__' not in str(p)}
def used(path):return sum(os.lstat(Path(r)/f).st_blocks*512 for r,ds,fs in os.walk(path) for f in fs)
with open('/workspace/c48-verify.lock','a') as lock:
 fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
 if OUT.exists() or TMP.exists():raise SystemExit('retain prior attempt')
 if shutil.disk_usage('/workspace').free<536870912+33554432 or shutil.disk_usage('/tmp').free<536870912+268435456:raise SystemExit('capacity')
 OUT.mkdir();TMP.mkdir();runtime=TMP/'runtime';before=hashes();records=[]
 with tarfile.open(OUT/'source.tar.gz','w:gz') as archive:
  for name in before:archive.add(ROOT/name,arcname=name,recursive=False)
 assert before==hashes(),'source changed while preserving UI snapshot'
 with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
 env={**os.environ,'TMPDIR':str(TMP),'PYTHONDONTWRITEBYTECODE':'1','ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(runtime),'ASHARE_EVIDENCE_DIR':str(OUT)}
 def run(label,cmd):
  start=datetime.datetime.now(datetime.timezone.utc).isoformat()
  r=subprocess.run(cmd,cwd=ROOT,env=env,text=True,capture_output=True,timeout=180)
  output='\n'.join('[REDACTED LOCAL TOKEN]' if '登录令牌：' in line else line for line in (r.stdout+'\n'+r.stderr).splitlines())
  (OUT/(label+'.log')).write_text(output)
  records.append({'label':label,'command':cmd,'started_at':start,'exit_code':r.returncode})
  return r.returncode
 code=run('build',['npm','--prefix','apps/web','run','build'])
 try:
  if not code:code=run('start',[str(PY),'scripts/manage.py','start'])
  if not code:code=run('cont50-browser',['node','scripts/cont50-browser.mjs'])
 finally:
  if runtime.exists():
   stopped=run('stop',[str(PY),'scripts/manage.py','stop']);code=code or stopped
   diagnosed=run('diagnose',[str(PY),'scripts/manage.py','diagnose']);code=code or (0 if diagnosed==1 else 1)
  record={'scope':'NEW_UI_PREFLIGHT_NOT_FINAL_ALL_BROWSER','runs':records,'exit_code':code,'source_before':before,'source_unchanged':before==hashes(),'retained_allocated_bytes':used(TMP)+used(OUT),'free_after':{p:shutil.disk_usage(p).free for p in ['/workspace','/tmp']}}
  (OUT/'result.json').write_text(json.dumps(record,indent=2))
 print(json.dumps({k:v for k,v in record.items() if k!='source_before'}))

 raise SystemExit(code)
