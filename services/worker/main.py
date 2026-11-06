"""Trusted local research worker. No arbitrary code evaluation or network tools."""
import argparse, json, os, threading, time, uuid
from pathlib import Path
import httpx

def main():
    from apps.api.runtime_admission import require_workbench_platform
    require_workbench_platform()
    from apps.api.process_start_gate import await_start
    await_start('worker')
    parser=argparse.ArgumentParser();parser.add_argument('--once',action='store_true');args=parser.parse_args()
    root=Path(os.getenv('ASHARE_VAR_DIR','var')).resolve()
    from apps.api.release_runtime import open_runtime,atomic_json
    release_context=open_runtime(root,role='worker',code_root=Path(__file__).resolve().parents[2])
    token=os.getenv('ASHARE_WORKER_TOKEN')
    if not token:
        raise SystemExit('缺少 ASHARE_WORKER_TOKEN；请用 scripts/manage.py start 启动，worker 不读取所有者令牌文件')
    endpoint=os.getenv('ASHARE_API_URL','http://127.0.0.1:8000')+'/api/v1'
    worker=os.getenv('ASHARE_WORKER_ID') or 'trusted-'+uuid.uuid4().hex
    client=httpx.Client(base_url=endpoint,headers={'Authorization':'Bearer '+token},timeout=20,trust_env=False)
    def post(path,payload,*,timeout=20):
        if release_context is not None:release_context.check(writing=True)
        resp=client.post(path,json=payload,timeout=timeout,headers={'Idempotency-Key':str(uuid.uuid4())});resp.raise_for_status();return resp.json()
    if release_context is not None:
        # The controller must persist this worker's record before registration.
        # Waiting is read-only; do not publish identity or claim work first.
        import psutil
        from apps.api.release_runtime import read_json
        deadline=time.monotonic()+10
        while True:
            release_context.check(writing=True)
            record=read_json(root/'processes.json')
            current=record.get('worker',{})
            if record.get('worker_id')==worker and current.get('pid')==os.getpid() and current.get('created')==psutil.Process().create_time():break
            if time.monotonic()>=deadline:raise RuntimeError('RELEASE_WORKER_RECORD_NOT_READY')
            time.sleep(.05)
        identity_body={'launch_id':release_context.launch_id}
        identity_key='release-worker-'+release_context.launch_id
        for attempt in range(3):
            try:
                response=client.post('/internal/release-worker/register',json=identity_body,
                    headers={'Idempotency-Key':identity_key},timeout=10)
                response.raise_for_status()
                break
            except httpx.TransportError:
                if attempt==2:raise
                time.sleep(.1)
    from apps.api.quant import execute_backtest
    from apps.api.models import execute_model
    from apps.api.research_batches import execute_batch
    from apps.api.comparison_research import execute_comparison
    from apps.api.walkforward_research import execute_development,execute_final
    from apps.api.connectors import execute_search
    from apps.api.document_jobs import execute_parse,execute_translation
    from apps.api.portfolio_research import execute_portfolio
    from apps.api.minute_research import execute_minute
    handlers={'minute_replay':execute_minute,'backtest':execute_backtest,'model_train':execute_model,'research_batch':execute_batch,'literature_search':execute_search,'document_parse':execute_parse,'document_translate':execute_translation,'portfolio_simulation':execute_portfolio,'portfolio_comparison':execute_comparison,'walkforward_development':execute_development,'walkforward_final':execute_final}
    while True:
        try:
            if release_context is not None:release_context.check(writing=True)
            job=post('/internal/jobs/claim',{'worker_id':worker})['job']
            if not job:
                if args.once:return
                time.sleep(1);continue
            stop=threading.Event();cancel_requested=threading.Event()
            def beat():
                while not stop.wait(10):
                    try:
                        state=post('/internal/jobs/'+job['id']+'/heartbeat',{'worker_id':worker,'fence':job['fence']})
                        if state.get('cancel_requested'):cancel_requested.set()
                    except httpx.HTTPError:
                        cancel_requested.set();return
            thread=threading.Thread(target=beat,daemon=True);thread.start()
            body={'worker_id':worker,'fence':job['fence']}
            execution_started=time.monotonic()
            try:
                if job['kind']=='literature_search':body['result']=handlers[job['kind']](job['payload'],root,cancelled=cancel_requested.is_set)
                elif job['kind']=='portfolio_comparison':
                    def progress_transport(snapshot):
                        return post('/internal/jobs/'+job['id']+'/comparison-progress',
                                    {'worker_id':worker,'fence':job['fence'],'snapshot':snapshot})
                    body['result']=handlers[job['kind']](job['payload'],root,progress_transport=progress_transport)
                elif job['kind'] in ('document_parse','document_translate'):
                    from services.worker.document_checkpoints import DocumentCheckpoints
                    checkpoint=DocumentCheckpoints(post,job,worker,cancel_requested.is_set)
                    body['result']=handlers[job['kind']](job['payload'],root,checkpoint=checkpoint)
                else:body['result']=handlers[job['kind']](job['payload'],root)
            except Exception as exc:
                from services.worker.document_checkpoints import CheckpointFailure
                if job['kind'] in ('document_parse','document_translate') and isinstance(exc,CheckpointFailure):
                    body['document_diagnostic']=exc.diagnostic.model_dump()
                    body['error']=str(exc)
                else:
                    body['error']=type(exc).__name__+': '+str(exc)[:1000]
            finally:
                if job['kind']=='model_train':body['actual_wall_seconds']=time.monotonic()-execution_started
                stop.set();thread.join(timeout=1)
            # Comparison publication independently replays its bounded calculation (up to 120s).
            post('/internal/jobs/'+job['id']+'/complete',body,timeout=135 if job['kind'] in ('minute_replay','portfolio_comparison','walkforward_development','walkforward_final') else 20)
            if args.once:return
        except httpx.HTTPError:
            if args.once:raise
            time.sleep(2)

if __name__=='__main__':main()
