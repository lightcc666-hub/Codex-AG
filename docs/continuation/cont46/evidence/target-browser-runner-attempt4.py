"""Targeted CONT46 actual browser journey. --execute required; no deletion or retry.
Run through scripts/verify.py to retain command/source/exit evidence. Owns only its new runtime.
"""
from pathlib import Path
import argparse, datetime, fcntl, json, os, re, shutil, signal, socket, subprocess, sys
import psutil
ROOT=Path('/workspace/Codex-AG')
RUNTIME=Path('/workspace/c46-browser-r3-attempt4')
OUT=ROOT/'docs/continuation/cont46/evidence/round-3/browser-attempt4'

def stamp(): return datetime.datetime.now(datetime.timezone.utc).isoformat()
def main():
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--execute',action='store_true');args=parser.parse_args()
    if not args.execute:
        print(json.dumps({'status':'PLAN_NOT_RUN','runtime':str(RUNTIME),'evidence':str(OUT),'script':'scripts/cont46-browser.mjs'}));return
    with open('/workspace/c46-verify.lock','a+') as lock:
        try:fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:raise SystemExit('Existing CONT46 validation; do not duplicate')
        ancestors={p.pid for p in psutil.Process().parents()}|{os.getpid()}
        for proc in psutil.process_iter(['cmdline']):
            cmd=proc.info['cmdline'] or []
            if proc.pid not in ancestors and (cmd[1:3]==['-m','pytest'] or any(Path(x).name in {'validate-release.py','cont46-target-browser.py','cont46-target-browser-attempt2.py','cont46-target-browser-attempt3.py','cont46-target-browser-attempt4.py'} for x in cmd[1:3])):
                raise SystemExit(f'Existing real verification pid={proc.pid}; inspect it, no browser started')
        if RUNTIME.exists() or RUNTIME.is_symlink() or OUT.exists():raise SystemExit('Prior evidence/runtime exists; never reuse or delete it')
        if shutil.disk_usage('/workspace').free<.5*1024**3:raise SystemExit('Targeted browser requires 0.5 GiB storage reserve')
        RUNTIME.mkdir();OUT.mkdir(parents=True)
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
        env={**os.environ,'ASHARE_VAR_DIR':str(RUNTIME),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(RUNTIME),'ASHARE_EVIDENCE_DIR':str(OUT)}
        records=[];code=1
        def redact(value):
            auth=RUNTIME/'auth_tokens.json'
            if auth.is_file():
                for token in json.loads(auth.read_text()).values():
                    if isinstance(token,str) and token:value=value.replace(token,'[REDACTED]')
            value=re.sub(r'Bearer\s+[A-Za-z0-9._~+/-]+','Bearer [REDACTED]',value)
            return '\n'.join('登录令牌：[REDACTED]' if '登录令牌：' in line else line for line in value.splitlines())
        def lifecycle(action):
            result=subprocess.run([sys.executable,'scripts/manage.py',action],cwd=ROOT,env=env,text=True,capture_output=True,timeout=90)
            record={'action':action,'at':stamp(),'port':port,'exit_code':result.returncode,'stdout':redact(result.stdout),'stderr':redact(result.stderr)}
            records.append(record);print(json.dumps(record,ensure_ascii=False),flush=True);return result.returncode
        try:
            code=lifecycle('start')
            if not code:code=lifecycle('diagnose')
            if not code:
                child=subprocess.Popen(['node','scripts/cont46-browser.mjs'],cwd=ROOT,env=env,text=True,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,start_new_session=True)
                timed_out=False
                try:raw,_=child.communicate(timeout=300)
                except subprocess.TimeoutExpired:
                    timed_out=True
                    # Stop only this new browser process group; retain its partial output.
                    os.killpg(child.pid,signal.SIGTERM)
                    try:raw,_=child.communicate(timeout=15)
                    except subprocess.TimeoutExpired:
                        os.killpg(child.pid,signal.SIGKILL);raw,_=child.communicate(timeout=15)
                code=124 if timed_out else child.returncode
                text=redact(raw or '')
                with (OUT/'browser.log').open('x') as log:log.write(text+'\n')
                records.append({'action':'cont46-browser','at':stamp(),'exit_code':code,'stdout_stderr_redacted':True})
                print(text,flush=True)
        except BaseException as exc:
            code=1;records.append({'action':'exception','at':stamp(),'type':type(exc).__name__,'message':redact(str(exc))[:2000]});raise
        finally:
            try:stopped=lifecycle('stop');code=code or stopped
            except BaseException as exc:code=1;records.append({'action':'stop-exception','type':type(exc).__name__,'message':redact(str(exc))[:2000]})
            try:
                diagnosis=lifecycle('diagnose')
                if diagnosis!=1:code=1
            except BaseException as exc:code=1;records.append({'action':'diagnose-exception','type':type(exc).__name__})
            with socket.socket() as sock:port_closed=sock.connect_ex(('127.0.0.1',port))!=0
            removed=not (RUNTIME/'processes.json').exists()
            if not removed or not port_closed:code=1
            records.append({'at':stamp(),'process_record_removed':removed,'api_port_closed':port_closed,'exit_code':code,'status':'PASS' if code==0 else 'FAIL','free_workspace_bytes':shutil.disk_usage('/workspace').free})
            with (OUT/'lifecycle-managed.json').open('x') as output:json.dump(records,output,ensure_ascii=False,indent=2);output.write('\n')
        raise SystemExit(code)
if __name__=='__main__':main()
