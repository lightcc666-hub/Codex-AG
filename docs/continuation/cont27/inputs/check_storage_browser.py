import datetime,json,os,socket,subprocess,tempfile
from pathlib import Path
root=Path(__file__).resolve().parents[4]
out=root/'docs/continuation/cont27/evidence/round-4/storage-browser';out.mkdir(parents=True,exist_ok=True)
with socket.socket() as sock:
 sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
runtime=Path(tempfile.mkdtemp(prefix='cont27-ui-runtime-'))
env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(runtime),ASHARE_PORT=str(port),ASHARE_BROWSER_URL=f'http://127.0.0.1:{port}',ASHARE_BROWSER_VAR=str(runtime),ASHARE_EVIDENCE_DIR=str(out))
import uuid
nonce=str(uuid.uuid4())
(runtime/'cont27-storage-fault-owner.json').write_text(json.dumps({'runtime':str(runtime.resolve()),'nonce':nonce,'purpose':'FRESH_OWNED_CONT27_STORAGE_FAULT_RUNTIME'}))
env.update(ASHARE_CONT27_STORAGE_FAULT='1',ASHARE_CONT27_STORAGE_OWNER=nonce)
records=[]
def run(args):
 start=datetime.datetime.now(datetime.timezone.utc).isoformat()
 r=subprocess.run(args,cwd=root,env=env,text=True,capture_output=True)
 text='\n'.join('[REDACTED LOGIN TOKEN]' if '登录令牌：' in l else l for l in r.stdout.splitlines())
 record=dict(command=args,started_at=start,exit_code=r.returncode,stdout=text,stderr=r.stderr);records.append(record);print(json.dumps(record,ensure_ascii=False),flush=True);return r.returncode
python=str(root/'.venv/bin/python')
code=run([python,'scripts/manage.py','start'])
try:
 if not code:code=run(['node','scripts/browser-cont27-operational-metrics.cjs'])
finally:
 stop=run([python,'scripts/manage.py','stop']);code=code or stop
 run([python,'scripts/manage.py','diagnose'])
 with socket.socket() as check:
  closed=check.connect_ex(('127.0.0.1',port))!=0
 records.append({'stopped_port':port,'port_closed':closed})
 if not closed:code=1
 (out/'browser-run.json').write_text(json.dumps(records,ensure_ascii=False,indent=2))
raise SystemExit(code)
