"""Single new user journey before freeze; outer targeted runner owns capacity/lock."""
import json,os,socket,subprocess,sys
from pathlib import Path
root=Path('/workspace/Codex-AG');temp=Path(os.environ['TMPDIR']).parent
runtime=temp/'browser-runtime';out=temp/'browser-evidence';out.mkdir()
assert not runtime.exists()
with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(runtime),'ASHARE_EVIDENCE_DIR':str(out)}
def lifecycle(action):
 p=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=root,env=env,text=True,capture_output=True)
 text='\n'.join('登录令牌：[REDACTED]' if '登录令牌：' in line else line for line in p.stdout.splitlines())
 print(json.dumps({'action':action,'code':p.returncode,'stdout':text,'stderr':p.stderr},ensure_ascii=False),flush=True)
 return p.returncode
code=1
try:
 code=lifecycle('start')
 if not code:code=lifecycle('diagnose')
 if not code:code=subprocess.call(['node','scripts/browser-cont51-protocol.cjs'],cwd=root,env=env)
finally:
 stop=lifecycle('stop');diagnosis=lifecycle('diagnose')
 if stop:code=stop
raise SystemExit(code)
