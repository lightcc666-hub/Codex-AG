"""Preflight only: real first-trial seal, then CONT54's independent 2015 journey.
No backup, installation, cleanup of evidence, or replacement of full validate-release.
"""
import json,os,re,selectors,signal,socket,subprocess,sys,time
from pathlib import Path
import httpx,psutil
from common import ROOT,PY,sha,stamp,write_new,check_free

LOG_LIMIT=1024**2
TOTAL_LOG_LIMIT=4*1024**2
SERVICE_LOG_LIMIT=4*1024**2

def main():
    if sys.argv[1:]!=['--execute']:
        if sys.argv[1:]:raise SystemExit('Only --execute is supported')
        print(json.dumps({'status':'PLAN_NOT_RUN','journeys':['browser-cont44-first-trial.cjs','browser-cont54-change-control.cjs'],'scope':'PREFLIGHT_NOT_FINAL_ACCEPTANCE'}));return
    tmp=Path(os.environ['TMPDIR'])
    if tmp.is_symlink() or not tmp.resolve().is_relative_to('/workspace/cont54-runs') or not tmp.is_dir():raise ValueError('Runner-owned fresh workspace TMPDIR required')
    work=tmp.resolve().parent
    if work.name!='preflight':raise ValueError('Only supervised preflight phase permitted')
    runtime=work/'managed-runtime'
    out=Path(os.environ['ASHARE_EVIDENCE_DIR']).resolve()
    if not out.is_relative_to(ROOT/'docs/continuation/cont54/evidence') or out.parent.name!='preflight':raise ValueError('Dedicated preflight evidence path required')
    if runtime.exists() or out.exists():raise ValueError('Existing runtime/evidence must be retained; choose a new attempt')
    if not (ROOT/'apps/web/dist/index.html').is_file() or not Path('/usr/bin/chromium').is_file():raise ValueError('Existing build and system Chromium required; no install')
    if Path(sys.executable).resolve()!=PY.resolve():raise ValueError('Use existing locked Python')
    runtime.mkdir();out.mkdir()
    with socket.socket() as probe:
        probe.bind(('127.0.0.1',0));port=probe.getsockname()[1]
    env={**os.environ,'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port),'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}',
         'ASHARE_BROWSER_VAR':str(runtime),'ASHARE_EVIDENCE_DIR':str(out),'CHROMIUM_PATH':'/usr/bin/chromium','PYTHONDONTWRITEBYTECODE':'1'}
    records=[];total_bytes=0;started=stamp();failure=None;shutdown={}
    def redact(value):
        text=str(value)
        tokens=runtime/'auth_tokens.json'
        if tokens.exists():
            try:
                for secret in json.loads(tokens.read_text()).values():
                    if isinstance(secret,str) and secret:text=text.replace(secret,'[REDACTED]')
            except (OSError,ValueError):pass
        text=re.sub(r'登录令牌：[^\r\n]*','登录令牌：[REDACTED]',text)
        text=re.sub(r'Bearer\s+[^\s\"\x27]+','Bearer [REDACTED]',text)
        return text
    def service_limits():
        check_free()
        logs=runtime/'logs'
        if logs.exists():
            for path in logs.glob('*.log'):
                if path.stat().st_size>SERVICE_LOG_LIMIT:raise RuntimeError('Service log limit exceeded; original retained')
    def stop_owned(child):
        try:members=psutil.Process(child.pid).children(recursive=True)
        except psutil.NoSuchProcess:members=[]
        # psutil Process identity includes creation time: no broad PID/name kills.
        if child.poll() is None:child.terminate()
        for proc in members:
            try:proc.terminate()
            except psutil.NoSuchProcess:pass
        try:child.wait(timeout=3)
        except subprocess.TimeoutExpired:child.kill();child.wait(timeout=3)
        _,alive=psutil.wait_procs(members,timeout=2)
        for proc in alive:
            try:proc.kill()
            except psutil.NoSuchProcess:pass
        _,alive=psutil.wait_procs(alive,timeout=2)
        if alive:raise RuntimeError('Owned browser descendants still running')
    def run(label,command,timeout,expected=0,cleanup=False):
        nonlocal total_bytes
        raw=bytearray();start=time.monotonic();error=None
        child=subprocess.Popen(command,cwd=ROOT,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        selector=selectors.DefaultSelector();selector.register(child.stdout,selectors.EVENT_READ)
        try:
            while selector.get_map() or child.poll() is None:
                if time.monotonic()-start>timeout:raise TimeoutError(label+' timeout')
                if not cleanup:service_limits()
                for key,_ in selector.select(timeout=.2):
                    chunk=os.read(key.fileobj.fileno(),65536)
                    if not chunk:selector.unregister(key.fileobj);continue
                    remaining=min(LOG_LIMIT-len(raw),TOTAL_LOG_LIMIT-total_bytes) if not cleanup else LOG_LIMIT-len(raw)
                    raw.extend(chunk[:remaining])
                    if not cleanup:total_bytes+=min(remaining,len(chunk))
                    if len(chunk)>remaining:raise RuntimeError(label+' output limit; bounded prefix retained')
            child.wait()
            if child.returncode!=expected:raise RuntimeError(label+' exit '+str(child.returncode)+', expected '+str(expected))
        except BaseException as exc:
            error=exc
            try:stop_owned(child)
            except BaseException as stop_error:error=RuntimeError(str(exc)+'; '+str(stop_error))
        finally:
            selector.close();child.stdout.close()
            clean=redact(raw.decode('utf-8',errors='replace'))
            with (out/(label+'.log')).open('x') as stream:stream.write(clean)
            record={'action':label,'started_monotonic':start,'elapsed_seconds':round(time.monotonic()-start,3),'exit_code':child.returncode,'expected_exit_code':expected,
                    'status':'FAIL' if error else 'PASS','log':label+'.log','log_sha256':sha(out/(label+'.log')),'error':redact(error) if error else None}
            records.append(record);print(json.dumps(record,ensure_ascii=False),flush=True)
        if error:raise error
    def seal_check(label,trial):
        token=json.loads((runtime/'auth_tokens.json').read_text())['owner']
        with httpx.Client(base_url=env['ASHARE_BROWSER_URL'],headers={'Authorization':'Bearer '+token},trust_env=False,timeout=10) as client:
            with client.stream('GET','/api/v1/datasets/'+trial['dataset_id']+'/rows') as response:
                raw=b''
                for chunk in response.iter_bytes():
                    if len(raw)+len(chunk)>65536:raise RuntimeError('Seal check response too large')
                    raw+=chunk
                body=json.loads(raw)
                if response.status_code!=409 or body.get('error',{}).get('code')!='SEALED_HOLDOUT_ACCESS':raise RuntimeError('Real sealed holdout access protection not observed')
        record={'status':'PASS','dataset_id':trial['dataset_id'],'plan_id':trial['plan_id'],'http_status':409,'error_code':'SEALED_HOLDOUT_ACCESS','at':stamp()}
        write_new(out/(label+'.json'),record);return record
    def signal_failure(signum,frame):raise RuntimeError('Preflight signal '+str(signum))
    for sig in (signal.SIGTERM,signal.SIGHUP):signal.signal(sig,signal_failure)
    try:
        run('start',[str(PY),'scripts/manage.py','start'],60)
        run('diagnose-running',[str(PY),'scripts/manage.py','diagnose'],30)
        run('first-trial',['node','scripts/browser-cont44-first-trial.cjs'],300)
        first=json.loads((out/'cont44-first-trial-browser-summary.json').read_text())
        if first['status']!='PASS' or first['actual_backend'] is not True:raise RuntimeError('First trial did not pass')
        seal_check('sealed-before-cont54',first['trial'])
        run('cont54-change-control',['node','scripts/browser-cont54-change-control.cjs'],360)
        current=json.loads((out/'cont54-browser-summary.json').read_text())
        if current['status']!='PASS' or current['actual_backend'] is not True or current['fixture']['sessions']!=80 or not current['fixture']['start'].startswith('2015-'):raise RuntimeError('Independent 2015 Change-control journey did not pass')
        seal_check('sealed-after-cont54',first['trial'])
    except BaseException as exc:
        failure=redact(exc)
    finally:
        # Cleanup must still run after startup/browser/log/capacity errors. Do not copy or remove any runtime files.
        for sig in (signal.SIGTERM,signal.SIGHUP):signal.signal(sig,signal.SIG_IGN)
        for label,action,expected in [('stop','stop',0),('diagnose-stopped','diagnose',1)]:
            try:run(label,[str(PY),'scripts/manage.py',action],45,expected=expected,cleanup=True)
            except BaseException as exc:failure=(failure+'; ' if failure else '')+redact(exc)
        with socket.socket() as probe:
            probe.settimeout(1);closed=probe.connect_ex(('127.0.0.1',port))!=0
        shutdown={'api_port_closed':closed,'process_record_removed':not (runtime/'processes.json').exists()}
        if not all(shutdown.values()):failure=(failure+'; ' if failure else '')+'Managed shutdown not confirmed'
        write_new(out/'preflight-lifecycle.json',{'status':'FAIL' if failure else 'PASS','scope':'PREFLIGHT_ONLY_NOT_FULL_BROWSER_ACCEPTANCE','started_at':started,'finished_at':stamp(),
            'runtime':str(runtime),'port':port,'actions':records,'shutdown':shutdown,'error':failure,'backups_created':False,'runtime_deleted':False,
            'limits':{'command_log_bytes':LOG_LIMIT,'main_command_log_bytes':TOTAL_LOG_LIMIT,'cleanup_command_log_bytes':2*LOG_LIMIT,'service_log_observed_bytes':SERVICE_LOG_LIMIT,'monitor':'BEST_EFFORT_NOT_FILESYSTEM_QUOTA'}})
    print(json.dumps({'status':'FAIL' if failure else 'PASS','scope':'PREFLIGHT_ONLY','evidence':str(out),'shutdown':shutdown}),flush=True)
    raise SystemExit(1 if failure else 0)
if __name__=='__main__':main()
