"""Development-only new UI journey on a private copy of a stopped test runtime."""
from pathlib import Path
import os,sys,json,subprocess,socket,shutil,datetime
ROOT=Path.cwd();source=Path('/tmp/c45exports2/3');runtime=Path('/tmp/c45target3')
assert source.is_dir() and not runtime.exists()
shutil.copytree(source,runtime)
OUT=ROOT/'docs/continuation/cont45/evidence/round-3/targeted-browser';OUT.mkdir(parents=True,exist_ok=False)
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'ASHARE_BROWSER_VAR':str(runtime),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_EVIDENCE_DIR':str(OUT),'TMPDIR':'/tmp','TEMP':'/tmp','TMP':'/tmp'}
records=[]
def lifecycle(action):
    r=subprocess.run([sys.executable,'scripts/manage.py',action],env=env,cwd=ROOT,text=True,capture_output=True)
    text='\n'.join('登录令牌：[REDACTED]' if '登录令牌：' in s else s for s in r.stdout.splitlines())
    records.append({'action':action,'at':datetime.datetime.now(datetime.timezone.utc).isoformat(),'exit_code':r.returncode,'stdout':text,'stderr':r.stderr});return r.returncode
code=lifecycle('start')
try:
    if not code:code=subprocess.call(['node','scripts/cont45-browser.mjs'],cwd=ROOT,env=env)
finally:
    stop=lifecycle('stop')
    with socket.socket() as sock:closed=sock.connect_ex(('127.0.0.1',port))!=0
    (OUT/'lifecycle.json').write_text(json.dumps({'records':records,'stop_exit':stop,'port_closed':closed,'status':'PASS' if code==0 and stop==0 and closed else 'FAIL'},ensure_ascii=False,indent=2)+'\n')
raise SystemExit(code or stop or (0 if closed else 1))
