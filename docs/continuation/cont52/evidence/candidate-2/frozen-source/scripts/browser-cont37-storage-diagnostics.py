"""Disposable real SQLite ceiling + actual worker/UI; never accepts a user runtime."""
from __future__ import annotations
import json
import os
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import httpx
import uvicorn
from apps.api import core,document_checkpoints


def main():
    out=Path(os.environ.get('ASHARE_EVIDENCE_DIR',ROOT/'docs/continuation/cont37/evidence/browser-storage')).resolve()
    out.mkdir(parents=True,exist_ok=True)
    var=Path(tempfile.mkdtemp(prefix='cont37-storage-browser-'))/'runtime'
    # main.py initializes its module-level app; constrain that initialization
    # before importing it so an inherited/default user runtime is never touched.
    previous_var=os.environ.get('ASHARE_VAR_DIR')
    os.environ['ASHARE_VAR_DIR']=str(var)
    try:
        from apps.api.main import app
    finally:
        if previous_var is None:os.environ.pop('ASHARE_VAR_DIR',None)
        else:os.environ['ASHARE_VAR_DIR']=previous_var
    assert app.state.var_dir==var.resolve()
    listener=socket.socket();listener.bind(('127.0.0.1',0));port=listener.getsockname()[1]
    base=f'http://127.0.0.1:{port}'
    app.state.allowed_origins.add(base)
    server=uvicorn.Server(uvicorn.Config(app,log_level='error',lifespan='on'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[listener]},daemon=True)
    workers=[];logs=[];limits=[];native=[];enabled=True;job_id=None
    original_connect=core.connect;original_classify=document_checkpoints._storage_error
    lifecycle={'scope':'DISPOSABLE_SYNTHETIC_RUNTIME_ONLY','runtime':str(var),'port':port,'status':'RUNNING'}
    def limited(path):
        c=original_connect(path)
        if Path(path).resolve()==(var/'research_catalog.sqlite').resolve() and job_id:
            count=c.execute('SELECT COUNT(*) FROM document_checkpoints WHERE job_id=?',(job_id,)).fetchone()[0]
            if enabled and count>=2:
                pages=c.execute('PRAGMA page_count').fetchone()[0]
                cap=c.execute('PRAGMA max_page_count='+str(pages)).fetchone()[0]
                limits.append({'page_count':pages,'max_page_count':cap,'freelist_count':c.execute('PRAGMA freelist_count').fetchone()[0]})
                assert pages==cap
            elif not enabled:c.execute('PRAGMA max_page_count=1073741823')
        return c
    def observed(exc):
        native.append(getattr(exc,'sqlite_errorcode',None));return original_classify(exc)
    def prefix():
        with sqlite3.connect(var/'research_catalog.sqlite') as c:
            return c.execute('SELECT unit_key,payload,sha256 FROM document_checkpoints WHERE job_id=? ORDER BY unit_index',(job_id,)).fetchall()
    env={**os.environ,'ASHARE_VAR_DIR':str(var),'ASHARE_API_URL':base,'ASHARE_WORKER_TOKEN':app.state.tokens['research_worker'],
         'ASHARE_WORKER_ID':'cont37-storage-browser-worker','ASHARE_TRANSLATION_ENABLED':'false'}
    def worker(once=False):
        log=open(out/('cont37-worker-once.log' if once else 'cont37-worker-resume.log'),'w')
        logs.append(log)
        proc=subprocess.Popen([sys.executable,'-m','services.worker.main',*(['--once'] if once else [])],cwd=ROOT,env=env,stdout=log,stderr=subprocess.STDOUT)
        workers.append(proc);return proc
    try:
        thread.start();deadline=time.monotonic()+15
        while not server.started and thread.is_alive() and time.monotonic()<deadline:time.sleep(.02)
        assert server.started,'disposable API did not start'
        with httpx.Client(base_url=base+'/api/v1',headers={'Authorization':'Bearer '+app.state.tokens['owner']},timeout=20,trust_env=False) as client:
            def mutate(path,body,method='POST'):
                response=client.request(method,path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
                assert response.status_code<300, f'fixture request rejected: {path} status={response.status_code}'
                return response.json()
            mutate('/budgets',{'category':'translation','limit':'1.00'},'PUT')
            reservation=mutate('/budget-reservations',{'category':'translation','estimate':'0.37'})
            mutate('/budget-reservations/'+reservation['id']+'/settle',{'actual':'0.11'})
            unknown=mutate('/budget-reservations',{'category':'translation','estimate':'0.20'})
            mutate('/runtime-controls/stop',{'reason':'CONT37 synthetic storage recovery preserves STOP and unknown reservation'})
            budgets=client.get('/budgets').json();controls=client.get('/runtime-controls').json()
            item=mutate('/research-items/imports',{'title':'CONT37合成存储故障与恢复','kind':'paper','source_url':'https://example.org/cont37-browser','external_id':'cont37-browser','license':'CC-BY-4.0'})
            version=mutate('/research-items/'+item['id']+'/versions',{'version':'cont37-synthetic-v1','content':'Durable first paragraph.\n\n'+('Synthetic capacity fixture, no market evidence. '*1700),'license':'CC-BY-4.0'})
            job_id=mutate('/document-jobs/parse',{'version_id':version['id']})['job_id']
            core.connect=limited;document_checkpoints._storage_error=observed
            first=worker(True);assert first.wait(timeout=45)==0,'first worker failed outside document completion'
            failed=client.get('/jobs/'+job_id).json()
            assert failed['status']=='FAILED' and failed['attempt']==1
            history=client.get('/jobs/'+job_id+'/document-diagnostics').json()['items'];old=prefix()
            assert limits and sqlite3.SQLITE_FULL in native
            assert [r[0] for r in old]==['parse:manifest','segment:1']
            assert len(history)==1 and history[0]['diagnostic']['code']=='DOCUMENT_CHECKPOINT_STORAGE_FULL'
            assert history[0]['diagnostic']['unit_key']=='segment:2' and history[0]['diagnostic']['outcome']=='UNKNOWN'
            enabled=False
            fixture={'job_id':job_id,'item_id':item['id'],'version_id':version['id'],'version_label':version['version'],
                     'failed_attempt':failed['attempt'],'failed_fence':failed['fence'],'history':history,'budgets':budgets,'controls':controls}
            fixture_path=out/'cont37-browser-input.json';fixture_path.write_text(json.dumps(fixture,ensure_ascii=False,indent=2))
            worker()
            browser_env={**os.environ,'ASHARE_BROWSER_URL':base,'ASHARE_BROWSER_VAR':str(var),'ASHARE_EVIDENCE_DIR':str(out),'CONT37_BROWSER_INPUT':str(fixture_path)}
            run=subprocess.run(['node','scripts/browser-cont37-storage-diagnostics.cjs'],cwd=ROOT,env=browser_env,timeout=100,check=False)
            assert run.returncode==0,'CONT37 browser assertions failed; see retained screenshot/log'
            final=client.get('/jobs/'+job_id).json();current=prefix()
            assert final['status']=='SUCCEEDED' and final['attempt']==2
            assert current[:2]==old and len(current)==3 and json.loads(current[-1][1])['attempt']==2
            assert client.get('/jobs/'+job_id+'/document-diagnostics').json()['items']==history
            assert client.get('/budgets').json()==budgets and client.get('/runtime-controls').json()==controls
            with sqlite3.connect(var/'business.sqlite') as c:
                # Fixed reservation stays unresolved; do not translate UNKNOWN to zero.
                budget_row=c.execute('SELECT * FROM budget_reservations WHERE id=?',(unknown['id'],)).fetchone()
                columns=[r[1] for r in c.execute('PRAGMA table_info(budget_reservations)')]
                budget_fact=dict(zip(columns,budget_row))
                assert budget_fact['actual_cents'] is None and budget_fact['estimate_cents']==20
            evidence={'status':'PASS','scope':'REAL_SQLITE_API_CONNECTION_PAGE_CEILING_NOT_HOST_DISK_FULL',
                      'limits':limits,'native_sqlite_errorcodes':native,'old_prefix_sha256':[r[2] for r in old],
                      'prefix_preserved':True,'diagnostic_preserved':True,'final_attempt':final['attempt'],
                      'stop_and_budget_preserved':True,'unknown_reservation':budget_fact}
            (out/'cont37-storage-native-evidence.json').write_text(json.dumps(evidence,ensure_ascii=False,indent=2))
            lifecycle['status']='PASS'
    finally:
        enabled=False
        for proc in workers:
            if proc.poll() is None:
                proc.terminate()
                try:proc.wait(timeout=10)
                except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=10)
        server.should_exit=True
        if thread.ident:thread.join(timeout=15)
        listener.close()
        core.connect=original_connect;document_checkpoints._storage_error=original_classify
        for log in logs:log.close()
        with socket.socket() as probe:closed=probe.connect_ex(('127.0.0.1',port))!=0
        lifecycle.update(api_thread_exited=not thread.is_alive(),worker_exitcodes=[p.returncode for p in workers],workers_reaped=all(p.poll() is not None for p in workers),port_closed=closed)
        (out/'cont37-storage-lifecycle.json').write_text(json.dumps(lifecycle,indent=2))
        assert not thread.is_alive() and closed and lifecycle['workers_reaped'],'owned storage harness processes did not stop'
    print('PASS CONT37 isolated native SQLite capacity, actual UI resume, retained history and safety')


if __name__=='__main__':main()
