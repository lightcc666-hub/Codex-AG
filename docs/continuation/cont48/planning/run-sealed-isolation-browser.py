"""Run production lifecycle + real browser with one supervising process; redact login tokens."""
import datetime,json,os,socket,subprocess,sys,tempfile
from pathlib import Path
ROOT=Path('/workspace/Codex-AG')
import fcntl,shutil
lock=open('/workspace/c48-verify.lock','a+')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
if shutil.disk_usage('/workspace').free<.75*1024**3 or shutil.disk_usage('/tmp').free<1.25*1024**3:raise SystemExit('Directed browser .25GiB evidence/.75GiB runtime plus .5GiB per-mount reserve unavailable')
OUT=Path(os.environ.get('ASHARE_EVIDENCE_DIR') or ROOT/'docs/evidence/round-5').resolve()
OUT.mkdir(parents=True,exist_ok=True)
with socket.socket() as sock:
    sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
if os.environ.get('ASHARE_RELEASE_VAR'):
    runtime=Path(os.environ['ASHARE_RELEASE_VAR']).resolve()
    try:
        # Atomic ownership claim: never start or stop services in an existing directory.
        runtime.mkdir(parents=True,exist_ok=False)
    except FileExistsError:
        print('发布验证需要不存在的专用运行目录；拒绝操作已有运行目录。',file=sys.stderr)
        raise SystemExit(2)
else:
    runtime=Path(tempfile.mkdtemp(prefix='ashare-release-'))
env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(runtime),ASHARE_PORT=str(port),ASHARE_BROWSER_URL=f'http://127.0.0.1:{port}',ASHARE_BROWSER_VAR=str(runtime),ASHARE_EVIDENCE_DIR=str(OUT))
records=[]
def lifecycle(action):
    result=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=ROOT,env=env,text=True,capture_output=True)
    lines=[('登录令牌：[REDACTED]' if '登录令牌：' in line else line) for line in result.stdout.splitlines()]
    record={'action':action,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'port':port,'exit_code':result.returncode,'stdout':'\n'.join(lines),'stderr':result.stderr}
    records.append(record);print(json.dumps(record,ensure_ascii=False),flush=True);return result.returncode
code=lifecycle('start')
try:
    if not code:code=lifecycle('diagnose')
    # First trial intentionally seals a fresh global holdout; run after legacy raw-data journeys.
    if not code:code=subprocess.call(['node','scripts/browser-cont44-first-trial.cjs'],cwd=ROOT,env=env)
    if not code:code=subprocess.call(['node','scripts/cont48-browser.cjs'],cwd=ROOT,env=env)
finally:
    stopped=lifecycle('stop');code=code or stopped
    diagnosis=lifecycle('diagnose')
    if diagnosis!=1:code=1
    with socket.socket() as sock:
        port_closed=sock.connect_ex(('127.0.0.1',port))!=0
    records.append({'process_record_removed':not (runtime/'processes.json').exists(),'api_port_closed':port_closed})
    if not port_closed or (runtime/'processes.json').exists():code=1
    (OUT/'lifecycle-managed.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
raise SystemExit(code)
