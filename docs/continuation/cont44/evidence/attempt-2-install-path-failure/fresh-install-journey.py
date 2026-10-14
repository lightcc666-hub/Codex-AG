"""Seventh release gate: fresh locked install, real UI journey, offline backup/restore.

Run only under the root agent's serial lifecycle gate. Never reuse dependencies,
credentials, runtime databases or prebuilt dist; never delete previous attempts.
"""
from __future__ import annotations
import argparse, datetime, hashlib, json, os, platform, re, shutil, signal, socket, subprocess, sys, tempfile, threading, time
from pathlib import Path

ROOT=Path(__file__).resolve().parents[4]
def now():return datetime.datetime.now(datetime.timezone.utc).isoformat()
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def dump(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def free_port():
    with socket.socket() as s:s.bind(('127.0.0.1',0));return s.getsockname()[1]
def closed(port):
    with socket.socket() as s:s.settimeout(.3);return s.connect_ex(('127.0.0.1',port))!=0

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir',type=Path,default=ROOT/'docs/continuation/cont44/evidence/final-first-trial-install')
    parser.add_argument('--workspace-parent',type=Path,default=Path('/workspace/cont44-final-temp-attempt-2'))
    args=parser.parse_args();out=args.output_dir.resolve()
    if out.exists() and any(out.iterdir()):raise SystemExit('Evidence output must be empty; preserve the previous attempt')
    out.mkdir(parents=True,exist_ok=True)
    parent=args.workspace_parent.resolve()
    if not parent.is_relative_to(Path('/workspace')):raise SystemExit('Fresh installation must stay under /workspace')
    parent.mkdir(parents=True,exist_ok=True)
    disk=shutil.disk_usage(parent)
    result={'status':'RUNNING','started_at':now(),'source_root':str(ROOT),'platform':platform.platform(),'commands':[],
            'capacity_before':{'free':disk.free,'total':disk.total},'synthetic_only':True,'windows_verified':False,
            'strategy_effect_verified':False,'live_authorized':False,'cleanup':[],
            'host_prerequisites':'Existing Python3.12/Node/corepack/system Chromium; all app Python/node dependencies installed freshly'}
    dump(out/'result.json',result)
    if disk.free<4*1024**3:
        result.update(status='BLOCKED',reason='FRESH_INSTALL_NEEDS_AT_LEAST_4_GIB_FREE',finished_at=now());dump(out/'result.json',result);return 1
    fresh=Path(tempfile.mkdtemp(prefix='cont44-fresh-',dir=parent));app=fresh/'application';app.mkdir()
    original=fresh/'original-runtime';restored=fresh/'restored-runtime';caches=fresh/'cache'
    result.update(fresh_root=str(fresh),application=str(app),original_runtime=str(original),restored_runtime=str(restored))
    env=os.environ.copy()
    # Inherited application paths/tokens must never connect this gate to another runtime.
    for key in list(env):
        if key.startswith('ASHARE_') or key in ('VIRTUAL_ENV','PYTHONPATH','PYTHONHOME'):env.pop(key)
    env.update(COREPACK_HOME=str(caches/'corepack'),PNPM_HOME=str(caches/'pnpm-home'),XDG_CACHE_HOME=str(caches/'xdg'),
               npm_config_cache=str(caches/'npm'),PIP_CACHE_DIR=str(caches/'pip'),TMPDIR=str(fresh/'tmp'),
               COREPACK_ENABLE_DOWNLOAD_PROMPT='0')
    Path(env['TMPDIR']).mkdir();active=[];managed=[]
    def redact(line):
        line=re.sub(r'(登录令牌[：:]\s*)\S+',r'\1[REDACTED]',line)
        line=re.sub(r'(https?://)[^/@\s]+:[^/@\s]+@',r'\1[REDACTED]@',line)
        for runtime in (original,restored):
            p=runtime/'auth_tokens.json'
            if p.exists():
                for token in json.loads(p.read_text()).values():
                    if isinstance(token,str) and token:line=line.replace(token,'[REDACTED]')
        return line
    def command(label,argv,extra=None,timeout=1800,check=True):
        record={'label':label,'command':argv,'started_at':now()};start=time.monotonic();log=out/(label+'.log')
        command_env={**env,**(extra or {})}
        proc=subprocess.Popen(argv,cwd=app,env=command_env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT,text=True,errors='replace',start_new_session=True)
        timed_out=threading.Event()
        def kill():
            timed_out.set()
            try:os.killpg(proc.pid,signal.SIGKILL)
            except ProcessLookupError:pass
        timer=threading.Timer(timeout,kill);timer.start()
        try:
            with log.open('w',encoding='utf-8') as stream:
                for line in proc.stdout:stream.write(redact(line));stream.flush()
            code=proc.wait()
        finally:timer.cancel()
        record.update(exit_code=code,timed_out=timed_out.is_set(),finished_at=now(),elapsed_seconds=round(time.monotonic()-start,3),log=log.name,log_sha256=sha(log))
        result['commands'].append(record);dump(out/'result.json',result)
        if check and (code or timed_out.is_set()):raise RuntimeError(label+' failed; see preserved '+log.name)
        return code
    def start(runtime,label):
        port=free_port();extra={'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port)}
        active.append((runtime,port,label))
        command(label+'-start',['bash','scripts/start.sh'],extra,180)
        state=json.loads((runtime/'processes.json').read_text());managed.append({'runtime':str(runtime),'port':port,'state':state})
        command(label+'-diagnose',[str(app/'.venv/bin/python'),'scripts/manage.py','diagnose'],extra,60)
        return port,extra
    def stop(runtime,port,label):
        code=command(label+'-stop',['bash','scripts/stop.sh'],{'ASHARE_VAR_DIR':str(runtime),'ASHARE_PORT':str(port)},90,False)
        deadline=time.monotonic()+10
        while not closed(port) and time.monotonic()<deadline:time.sleep(.1)
        item={'runtime':str(runtime),'port':port,'stop_exit':code,'port_closed':closed(port),'process_record_removed':not (runtime/'processes.json').exists()}
        result['cleanup'].append(item)
        if code or not item['port_closed'] or not item['process_record_removed']:raise RuntimeError('Lifecycle cleanup failed: '+label)
        active.remove((runtime,port,label))
    try:
        excluded={'.git','.venv','node_modules','var','dist','__pycache__','.cache','.pytest_cache','.smoke','test-results','playwright-report'}
        copied={}
        for folder in ('apps','services','packages','scripts'):
            for source in sorted((ROOT/folder).rglob('*')):
                rel=source.relative_to(ROOT)
                if any(x in excluded for x in rel.parts) or source.suffix in ('.pyc','.tsbuildinfo') or source.name.startswith('.env'):continue
                if source.is_symlink():raise RuntimeError('Unexpected source symlink: '+str(rel))
                if source.is_file():
                    target=app/rel;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(source,target);copied[str(rel)]=sha(source)
        for name in ('requirements.lock','README.md','VERSION','RELEASE.json','Plan.md','PRD.md','AGENTS.md'):
            source=ROOT/name
            if not source.is_file():raise RuntimeError('Required source file missing: '+name)
            shutil.copy2(source,app/name);copied[name]=sha(source)
        (app/'docs').mkdir(exist_ok=True);shutil.copy2(ROOT/'docs/operations.md',app/'docs/operations.md')
        copied['docs/operations.md']=sha(ROOT/'docs/operations.md');dump(out/'source-copy-manifest.json',copied)
        result['independence_before_install']={name:not (app/name).exists() for name in ('.venv','apps/web/node_modules','var','apps/web/dist')}
        if not all(result['independence_before_install'].values()):raise RuntimeError('Fresh installation inherited generated state')
        command('locked-original-install',['bash','scripts/install.sh'],timeout=2400)
        if not (app/'.venv/bin/python').exists() or not (app/'apps/web/node_modules').exists() or not (app/'apps/web/dist/index.html').exists():raise RuntimeError('Original install did not create independent dependencies and build')
        result['installed']={'fresh_venv':str(app/'.venv'),'fresh_node_modules':str(app/'apps/web/node_modules'),'dist_index_sha256':sha(app/'apps/web/dist/index.html'),
                             'lock_sha256':{p:sha(app/p) for p in ('requirements.lock','apps/web/pnpm-lock.yaml')}}
        for p in ('requirements.lock','apps/web/pnpm-lock.yaml'):
            if sha(app/p)!=copied[p]:raise RuntimeError('Locked installation mutated '+p)
        port,extra=start(original,'original')
        browser_out=out/'browser-first';browser_out.mkdir()
        browser_env={**extra,'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(original),'ASHARE_EVIDENCE_DIR':str(browser_out)}
        command('first-trial-browser',['node','scripts/browser-cont44-first-trial.cjs'],browser_env,600)
        summary=json.loads((browser_out/'cont44-first-trial-browser-summary.json').read_text())
        if summary['status']!='PASS':raise RuntimeError('First ordinary UI journey failed')
        trial_id=summary['trial']['id'];report_id=summary['report_id']
        # Authenticated reads and explicit persistent STOP before offline backup.
        capture=app/'scripts/cont44-capture-before-backup.cjs'
        capture.write_text(CAPTURE,encoding='utf-8')
        expected=out/'original-business-state.json'
        command('capture-original-and-stop',['node',str(capture),trial_id,report_id,str(expected)],browser_env,90)
        stop(original,port,'original')
        command('offline-create-backup',[str(app/'.venv/bin/python'),'scripts/manage.py','backup'],{'ASHARE_VAR_DIR':str(original)},180)
        manifests=list((original/'backups').glob('*/manifest.json'))
        if len(manifests)!=1:raise RuntimeError('Expected exactly one backup from fresh runtime')
        manifest=json.loads(manifests[0].read_text());dump(out/'backup-manifest.json',manifest)
        if manifest['credentials_included'] is not False:raise RuntimeError('Backup unexpectedly includes credentials')
        command('offline-restore-backup',[str(app/'.venv/bin/python'),'scripts/manage.py','restore','--source',str(manifests[0].parent),'--target',str(restored)],{'ASHARE_VAR_DIR':str(original)},180)
        if (restored/'auth_tokens.json').exists():raise RuntimeError('Credentials must not be copied through backup')
        port,extra=start(restored,'restored')
        readback=app/'scripts/cont44-restored-readonly.cjs';readback.write_text(READBACK,encoding='utf-8')
        restored_out=out/'browser-restored';restored_out.mkdir()
        command('restored-original-object-browser',['node',str(readback),str(expected)],{**extra,'ASHARE_BROWSER_URL':f'http://127.0.0.1:{port}','ASHARE_BROWSER_VAR':str(restored),'ASHARE_EVIDENCE_DIR':str(restored_out)},180)
        read_result=json.loads((restored_out/'restored-readback.json').read_text())
        if read_result['status']!='PASS' or read_result['posts']:raise RuntimeError('Restored UI wrote or changed original business state')
        result['restored_readback']=read_result
        stop(restored,port,'restored')
        # Check original PID identities as well as ports, without signalling unrelated processes.
        check=app/'scripts/cont44-cleanup-check.py'
        check.write_text("import json,sys,psutil\nrecords=json.load(open(sys.argv[1]));alive=[]\nfor r in records:\n for name in ('api','worker'):\n  p=r['state'].get(name)\n  if not p:continue\n  try:\n   process=psutil.Process(p['pid'])\n   if abs(process.create_time()-p['created'])<.01 and process.is_running() and process.status()!=psutil.STATUS_ZOMBIE:alive.append({'name':name,'pid':p['pid']})\n  except psutil.NoSuchProcess:pass\nprint(json.dumps({'alive_original_identities':alive}));sys.exit(bool(alive))\n")
        dump(out/'managed-process-identities.json',managed)
        command('verify-process-identities-ended',[str(app/'.venv/bin/python'),str(check),str(out/'managed-process-identities.json')],timeout=30)
        result.update(status='PASS',first_trial_id=trial_id,report_id=report_id,installation_independent=True,original_objects_restored=True,persistent_stop_restored=True)
    except Exception as exc:result.update(status='FAIL',error=str(exc))
    finally:
        for runtime,port,label in list(reversed(active)):
            try:stop(runtime,port,label)
            except Exception as exc:result.setdefault('cleanup_errors',[]).append(str(exc));result['status']='FAIL'
        result.update(finished_at=now(),capacity_after={'free':shutil.disk_usage(parent).free},fresh_directory_preserved=True)
        dump(out/'result.json',result)
        print(json.dumps({'status':result['status'],'evidence':str(out),'fresh_root':str(fresh),'cleanup':result['cleanup']},ensure_ascii=False))
    return 0 if result['status']=='PASS' else 1

CAPTURE=r'''
const fs=require('fs'),crypto=require('crypto');
(async()=>{
 const base=process.env.ASHARE_BROWSER_URL,token=JSON.parse(fs.readFileSync(process.env.ASHARE_BROWSER_VAR+'/auth_tokens.json')).owner;
 async function req(path,body){const r=await fetch(base+'/api/v1'+path,{method:body?'POST':'GET',headers:{Authorization:'Bearer '+token,...(body?{'Content-Type':'application/json','Idempotency-Key':crypto.randomUUID()}: {})},...(body?{body:JSON.stringify(body)}:{})});if(!r.ok)throw Error(path+' status '+r.status);return r.json();}
 const trialId=process.argv[2],reportId=process.argv[3];
 await req('/runtime-controls/stop',{reason:'CONT44首次安装恢复验收：保留持久停止事实'});
 const data={trial:await req('/first-trial/'+trialId),report:await req('/research-reports/'+reportId),controls:await req('/runtime-controls'),jobs:await req('/jobs?summary=true')};
 if(data.controls.stopped!==true)throw Error('STOP not persisted');fs.writeFileSync(process.argv[4],JSON.stringify(data,null,2));console.log('Captured original trial/report/jobs and persistent STOP without credentials');
})().catch(e=>{console.error(e);process.exit(1)});
'''
READBACK=r'''
const fs=require('fs'),path=require('path'),{isDeepStrictEqual:equal}=require('util');
const {chromium,expect}=require('../apps/web/node_modules/@playwright/test');
(async()=>{
 const original=JSON.parse(fs.readFileSync(process.argv[2])),base=process.env.ASHARE_BROWSER_URL,out=process.env.ASHARE_EVIDENCE_DIR;
 const token=JSON.parse(fs.readFileSync(process.env.ASHARE_BROWSER_VAR+'/auth_tokens.json')).owner;
 const browser=await chromium.launch({headless:true,executablePath:process.env.CHROMIUM_PATH||'/usr/bin/chromium',args:['--no-sandbox']});const page=await browser.newPage({viewport:{width:1500,height:1000}}),posts=[],errors=[],forbiddenReads=[];
 page.on('pageerror',e=>errors.push(e.message));page.on('request',r=>{if(r.method()==='POST')posts.push(r.url());if(/final-report|scope=FULL/.test(r.url()))forbiddenReads.push(r.url());});
 async function get(p){const r=await page.request.get(base+'/api/v1'+p,{headers:{Authorization:'Bearer '+token}});if(!r.ok())throw Error(p+' status '+r.status());return r.json();}
 try{
 await page.goto(base);await page.getByPlaceholder('粘贴本地访问令牌').fill(token);await page.getByRole('button',{name:'连接工作台',exact:true}).click();
 await page.getByRole('link',{name:'首次合成试用',exact:true}).click();await page.getByLabel('已登记首次试用',{exact:true}).selectOption(original.trial.id);
 await expect(page.getByLabel('已有首次试用 ID',{exact:true})).toHaveValue(original.trial.id);await expect(page.getByRole('button',{name:'明确运行首次开发期研究',exact:true})).toBeDisabled();
 await page.getByRole('button',{name:'读取报告 '+original.report.id,exact:true}).click();await expect(page.getByRole('region',{name:'已保存研究报告'})).toContainText(original.report.id);
 const actual={trial:await get('/first-trial/'+original.trial.id),report:await get('/research-reports/'+original.report.id),controls:await get('/runtime-controls'),jobs:await get('/jobs?summary=true')};
 for(const key of ['trial','report','controls','jobs'])if(!equal(original[key],actual[key]))throw Error('Restored original '+key+' differs');
 if(actual.controls.stopped!==true||posts.length||errors.length||forbiddenReads.length)throw Error('Restore readback changed business state or read FINAL');
 await page.screenshot({path:path.join(out,'restored-original-report.png'),fullPage:true});fs.writeFileSync(path.join(out,'restored-readback.json'),JSON.stringify({status:'PASS',trial_id:original.trial.id,report_id:original.report.id,original_objects_equal:true,stop_preserved:true,posts,page_errors:errors,forbidden_reads:forbiddenReads},null,2));console.log('PASS restored original trial/report/job/STOP; no writes');
 }catch(e){await page.screenshot({path:path.join(out,'restore-failure.png'),fullPage:true});throw e;}finally{await browser.close();}
})().catch(e=>{console.error(e);process.exit(1)});
'''
if __name__=='__main__':raise SystemExit(main())
