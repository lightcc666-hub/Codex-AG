"""One owned runtime; actual worker/browser. No operation on user runtime."""
import json,os,socket,subprocess,sys,tempfile,shutil
from pathlib import Path
root=Path.cwd();out=Path(os.environ['ASHARE_EVIDENCE_DIR']);out.mkdir(parents=True,exist_ok=True)
var=Path(tempfile.mkdtemp(prefix='cont37-clock-postfix-'))
source=Path('/tmp/ashare-release-gqdwub3i')
assert not (source/'processes.json').exists()
shutil.copytree(source,var,dirs_exist_ok=True)
sys.path.insert(0,str(root))
from scripts import queue_clock_recovery as recovery
preview=recovery.preview_recovery(var)
receipt=recovery.approve_recovery(var,preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],operation_id='synthetic-copy-clock-diagnostic-cont37',actor='engineering-diagnostic',reason='Offline copy of owned synthetic failed browser runtime; prepare healthy baseline for observing original twelve-second UI assertion',confirmation=recovery.CONFIRMATION)
(out/'offline-copy-recovery.json').write_text(json.dumps(receipt,indent=2)+'\n')
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
env={**os.environ,'ASHARE_VAR_DIR':str(var),'ASHARE_BROWSER_VAR':str(var),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}'}
records=[]
import hashlib,time
started=time.time()
paths=['apps/api/jobs.py','apps/web/src/JobDetails.tsx','apps/web/src/api.ts','apps/web/src/QueueClock.tsx','apps/web/src/Operations.tsx','scripts/browser-cont33-queue-clock.cjs','apps/api/queue_clock.py','apps/web/dist/assets/index-CsYf7xCT.js']
(out/'inputs.json').write_text(json.dumps({'commit':subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip(),'scenario':'unchanged v36 synthetic stopped runtime copy; natural timing; no delay injection','hashes':{p:hashlib.sha256((root/p).read_bytes()).hexdigest() for p in paths}},indent=2)+'\n')
def manage(action):
    r=subprocess.run([sys.executable,'scripts/manage.py',action],env=env,capture_output=True,text=True)
    records.append({'action':action,'exit_code':r.returncode,'stdout':'\n'.join('[REDACTED TOKEN]' if '登录令牌' in line else line for line in r.stdout.splitlines()),'stderr':r.stderr})
    return r.returncode
code=manage('start')
try:
    if not code:code=subprocess.call(['node','scripts/browser-cont37-job-details.cjs'],env=env)
    if not code:code=subprocess.call(['node','scripts/browser-cont33-queue-clock.cjs'],env=env)
finally:
    stopped=manage('stop');code=code or stopped
    records.append({'runtime':str(var),'process_record_removed':not(var/'processes.json').exists()})
    records.append({'elapsed_seconds':time.time()-started,'exit_code':code})
    for name in ['api.log','worker.log']:
        p=var/'logs'/name
        if p.exists():shutil.copyfile(p,out/name)
    (out/'lifecycle.json').write_text(json.dumps(records,ensure_ascii=False,indent=2)+'\n')
raise SystemExit(code)
