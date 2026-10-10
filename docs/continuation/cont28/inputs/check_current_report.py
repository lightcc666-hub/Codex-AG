"""Actual current-index browser smoke; supervised fresh runtime, redacted output."""
import os,subprocess,sys,socket,tempfile,json
from pathlib import Path
root=Path(__file__).resolve().parents[4]
var=Path(tempfile.mkdtemp(prefix='cont28-current-report-'));out=root/'docs/continuation/cont28/evidence/round-4/current-report-browser';out.mkdir(parents=True,exist_ok=True)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
env={**os.environ,'ASHARE_VAR_DIR':str(var),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(var),'ASHARE_EVIDENCE_DIR':str(out)}
def manage(action):
 p=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=root,env=env,capture_output=True,text=True)
 print(json.dumps({'action':action,'exit':p.returncode,'output':'\n'.join('[REDACTED]' if '登录令牌：' in line else line for line in p.stdout.splitlines()),'stderr':p.stderr},ensure_ascii=False));return p.returncode
code=1
try:
 code=manage('start')
 if not code:code=subprocess.call(['node','scripts/browser-evidence-test.cjs'],cwd=root,env=env)
 if not code:
  report=json.loads((out/'evidence-browser-summary.json').read_text())
  assert report['status']=='PASS'
finally:
 code=code or 0;stop=manage('stop');code=code or stop
 with socket.socket() as s:closed=s.connect_ex(('127.0.0.1',port))!=0
 assert closed and not (var/'processes.json').exists()
raise SystemExit(code)
