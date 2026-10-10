"""Final prepared identity journey using fresh runtime and actual publisher/browser."""
import os,subprocess,sys,socket,tempfile,json
from pathlib import Path
root=Path(__file__).resolve().parents[4];parent=Path(tempfile.mkdtemp(prefix='cont26-prepared-'));var=parent/'runtime';ids=parent/'fixture.json'
out=root/'docs/continuation/cont26/evidence/round-4/prepared-browser';out.mkdir(parents=True,exist_ok=True)
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
env={**os.environ,'PYTHONPATH':'.:tests','ASHARE_CONT26_PREPARE_VAR':str(var),'ASHARE_CONT26_PREPARE_IDS':str(ids),'ASHARE_VAR_DIR':str(var),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(var),'ASHARE_EVIDENCE_DIR':str(out),'ASHARE_CONT26_FIXTURE':str(ids)}
prep=subprocess.run([sys.executable,'docs/continuation/cont26/inputs/prepare_identity.py'],cwd=root,env={**env,'ASHARE_VAR_DIR':str(parent/'bootstrap')},capture_output=True,text=True)
print(json.dumps({'prepare_exit':prep.returncode,'output':prep.stdout,'stderr':prep.stderr},ensure_ascii=False));assert prep.returncode==0
(out/'prepared-fixture.json').write_text(ids.read_text())
def manage(action):
 p=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=root,env=env,capture_output=True,text=True)
 print(json.dumps({'action':action,'exit':p.returncode,'output':'\n'.join('[REDACTED]' if '登录令牌：' in line else line for line in p.stdout.splitlines()),'stderr':p.stderr},ensure_ascii=False));return p.returncode
code=1
try:
 code=manage('start')
 if not code:code=subprocess.call(['node','scripts/browser-cont26-identity.cjs'],cwd=root,env=env)
 if not code:
  report=json.loads((out/'cont26-identity-summary.json').read_text());assert report['status']=='PASS' and len(report['flows'])==4
finally:
 stop=manage('stop');code=code or stop
 with socket.socket() as s:closed=s.connect_ex(('127.0.0.1',port))!=0
 assert closed and not (var/'processes.json').exists()
raise SystemExit(code)
