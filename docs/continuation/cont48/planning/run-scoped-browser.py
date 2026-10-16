"""Bounded CONT48 browser acceptance with exclusive persistent runtime."""
import json,os,socket,subprocess,sys,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[4]
attempt=sys.argv[1] if len(sys.argv)>1 else 'browser-round4'
assert attempt.replace('-','').isalnum()
out=root/'docs/continuation/cont48/evidence'/attempt;runtime=Path('/workspace/cont48-retained')/attempt
free={p:shutil.disk_usage(p).free for p in ['/workspace','/tmp']}
assert sum(free.values())>=6*1024**3 and min(free.values())>=512*1024**2
out.mkdir(exist_ok=False);runtime.mkdir(exist_ok=False);(out/'capacity.json').write_text(json.dumps(free))
with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
env=dict(os.environ,ASHARE_VAR_DIR=str(runtime),ASHARE_PORT=str(port),ASHARE_BROWSER_URL=f'http://127.0.0.1:{port}',ASHARE_BROWSER_VAR=str(runtime),ASHARE_EVIDENCE_DIR=str(out))
records=[]
def lifecycle(action):
    result=subprocess.run([str(root/'.venv/bin/python'),'scripts/manage.py',action],cwd=root,env=env,text=True,capture_output=True)
    records.append({'action':action,'exit':result.returncode,'stdout':'\n'.join('[TOKEN REDACTED]' if '登录令牌' in line else line for line in result.stdout.splitlines()),'stderr':result.stderr})
    return result.returncode
code=lifecycle('start')
try:
    if not code:
        with (out/'browser.log').open('w') as log:code=subprocess.call(['node','scripts/cont48-browser.cjs'],cwd=root,env=env,stdout=log,stderr=subprocess.STDOUT)
finally:
    code=code or 0;stopped=lifecycle('stop');code=code or stopped
    diagnosis=lifecycle('diagnose')
    with socket.socket() as sock:closed=sock.connect_ex(('127.0.0.1',port))!=0
    if diagnosis!=1 or not closed or (runtime/'processes.json').exists():code=1
    (out/'result.json').write_text(json.dumps({'exit':code,'port_closed':closed,'runtime':str(runtime),'lifecycle':records},ensure_ascii=False,indent=2))
print(json.dumps({'exit':code,'evidence':str(out)}));sys.exit(code)
