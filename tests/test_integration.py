"""System path through real HTTP and a separate trusted worker process."""
import json,os,socket,subprocess,sys,threading,time,uuid
from pathlib import Path
import httpx,pytest,uvicorn

@pytest.fixture
def running_system(tmp_path, monkeypatch):
    # Shared helpers may import this module without requesting a live fixture.
    runtime=tmp_path/'runtime'
    monkeypatch.setenv('ASHARE_VAR_DIR',str(runtime))
    from apps.api.main import create_app
    app=create_app(runtime)
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    for _ in range(100):
        if server.started:break
        time.sleep(.02)
    assert server.started
    with httpx.Client(base_url=f'http://127.0.0.1:{port}/api/v1',headers={'Authorization':'Bearer '+app.state.tokens['owner']},trust_env=False,timeout=20) as client:
        yield app,client,port
    server.should_exit=True;thread.join(timeout=10)

def post(c,path,body,key=None):
    r=c.post(path,json=body,headers={'Idempotency-Key':key or str(uuid.uuid4())})
    assert r.status_code<300,r.text
    return r.json()

def test_real_http_worker_baseline_report(running_system):
    app,c,port=running_system
    ds=post(c,'/datasets/demo',{})
    assert ds['synthetic'] is True and ds['status']=='PASS'
    exp=post(c,'/experiments',{'name':'跨进程基线验证','dataset_id':ds['id'],'strategy':'momentum'})
    job=post(c,'/experiments/'+exp['id']+'/runs',{})
    jid=job.get('id') or job.get('job_id') or job['job']['id']
    env=os.environ.copy();env['ASHARE_VAR_DIR']=str(app.state.var_dir);env['ASHARE_WORKER_TOKEN']=app.state.tokens['research_worker'];env['ASHARE_API_URL']=f'http://127.0.0.1:{port}'
    run=subprocess.run([sys.executable,'-m','services.worker.main','--once'],env=env,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=40)
    assert run.returncode==0,run.stderr
    final=c.get('/jobs/'+jid).json()
    assert final['status']=='SUCCEEDED',final
    report=c.get('/experiments/'+exp['id']+'/report').json()
    assert report['synthetic'] is True and report['research_conclusion']=='INCONCLUSIVE'
    assert len(report['equity_curve'])>=20
    assert report['manifest']['data_hash']==ds['sha256']
    events=c.get('/jobs/'+jid+'/events').json()['items']
    assert [e['event'] for e in events]==['QUEUED','CLAIMED','SUCCEEDED']
    assert c.get('/overview').json()['experiments']==1

def test_library_to_evidence_no_fake_provider(client):
    def req(path,body):
        r=client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
        assert r.status_code<300,r.text
        return r.json()
    item=req('/research-items/imports',{'title':'测试资料：退出规则','kind':'paper','source_url':'https://arxiv.org/abs/2301.00001','external_id':'arxiv:2301.00001','abstract':'Test sample; does not prove strategy efficacy.','license':'unknown'})
    assert client.get('/api/v1/overview').json()['library_items']==1
    detail=client.get('/api/v1/research-items/'+item['id']).json()
    assert detail['id']==item['id']
    readiness=client.get('/api/v1/readiness').json()
    assert next(m for m in readiness['modules'] if m['name']=='llm')['status']=='NOT_CONFIGURED'


def test_real_http_model_and_bounded_batch_workers(running_system):
    app,c,port=running_system
    ds=post(c,'/datasets/demo',{})
    env=os.environ.copy();env['ASHARE_VAR_DIR']=str(app.state.var_dir);env['ASHARE_WORKER_TOKEN']=app.state.tokens['research_worker'];env['ASHARE_API_URL']=f'http://127.0.0.1:{port}'
    def process_one(job):
        jid=job.get('id') or job.get('job_id') or job['job']['id']
        run=subprocess.run([sys.executable,'-m','services.worker.main','--once'],env=env,cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=40)
        assert run.returncode==0,run.stderr
        final=c.get('/jobs/'+jid).json();assert final['status']=='SUCCEEDED',final
    model=post(c,'/model-experiments',{'name':'跨进程模型训练','dataset_id':ds['id']})
    process_one(post(c,'/model-experiments/'+model['id']+'/runs',{}))
    model_result=c.get('/model-experiments/'+model['id']).json()
    assert model_result['status']=='COMPLETED' and model_result['artifact']
    baseline=post(c,'/experiments',{'name':'退出批次固定基线','dataset_id':ds['id']})
    batch=post(c,'/research-batches',{'name':'跨进程受限退出研究','experiment_id':baseline['id'],'holding_days':[3,5],'stop_losses':['0.05'],'max_candidates':2})
    process_one(post(c,'/research-batches/'+batch['id']+'/runs',{}))
    report=c.get('/research-batches/'+batch['id']+'/report').json()
    assert report['status']=='COMPLETED' and len(report['candidates'])==2
    assert all(x['status']=='SUCCEEDED' for x in report['candidates'])
