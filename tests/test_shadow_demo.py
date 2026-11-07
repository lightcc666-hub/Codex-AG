"""New isolated self-authored demo; all production guards remain in force."""
import json
import shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest
from apps.api.core import database
from apps.api.models import execute_model
from tests.test_portfolio_research import post, ok
from apps.api.workbench_writer import RuntimeWriter
from apps.api.main import create_app
from fastapi.testclient import TestClient

@pytest.fixture
def app(tmp_path):
    with RuntimeWriter(tmp_path/'managed'):
        yield create_app(tmp_path/'managed')

CONFIG = {'name': '自编合成逐日入门', 'cash_cny': '100000.00', 'max_holding_sessions': 3}


def prepare(client):
    preview = ok(client, '/shadow-demos/preview', CONFIG)
    body = {**CONFIG, 'expected_preview_sha256': preview['preview_sha256'], 'confirm_synthetic': True}
    return body, ok(client, '/shadow-demos/register', body)


def train(client, app, demo):
    model_id = demo['content']['model_id']
    job = ok(client, '/model-experiments/' + model_id + '/runs', {})
    headers = {'Authorization': 'Bearer ' + app.state.tokens['research_worker']}
    claimed = client.post('/api/v1/internal/jobs/claim', json={'worker_id': 'synthetic-demo-worker'}, headers={**headers, 'Idempotency-Key': 'demo-claim'}).json()['job']
    assert claimed['id'] == job['id']
    result = execute_model(claimed['payload'], app.state.var_dir)
    response = client.post('/api/v1/internal/jobs/' + job['id'] + '/complete', json={'worker_id': 'synthetic-demo-worker', 'fence': claimed['fence'], 'result': result}, headers={**headers, 'Idempotency-Key': 'demo-complete'})
    assert response.status_code == 200, response.text
    return client.get('/api/v1/shadow-demos/' + demo['id']).json()


def counts(app):
    with database(app.state.var_dir) as c:
        return {table: c.execute('SELECT COUNT(*) FROM ' + table).fetchone()[0] for table in ('model_experiments','jobs','shadow_accounts','shadow_strategies','shadow_observations','shadow_daily_runs','shadow_demo_receipts')}


def test_preview_prepare_and_atomic_bind(client, app, monkeypatch):
    assert shutil.disk_usage(app.state.var_dir).free > 1024**3
    before = counts(app)
    preview = ok(client, '/shadow-demos/preview', CONFIG)
    assert counts(app) == before
    body, demo = prepare(client)
    assert demo['model']['status'] == 'DRAFT' and demo['binding'] is None
    assert counts(app)['jobs'] == counts(app)['shadow_accounts'] == 0
    assert ok(client, '/shadow-demos/register', body)['id'] == demo['id']
    path = '/shadow-demos/' + demo['id'] + '/bind'
    assert post(client, path, body).json()['error']['code'] == 'SHADOW_MODEL_NOT_READY'
    assert counts(app)['shadow_accounts'] == 0
    train(client, app, demo)
    from apps.api import shadow_runtime
    observe = shadow_runtime.observe
    def failed(*args, **kwargs):
        raise RuntimeError('injected bind after strategy, before observation')
    monkeypatch.setattr(shadow_runtime, 'observe', failed)
    response = post(client, path, body)
    assert response.status_code == 500, response.text
    assert 'injected bind' not in response.text
    assert counts(app)['shadow_accounts'] == counts(app)['shadow_strategies'] == counts(app)['shadow_observations'] == 0
    monkeypatch.setattr(shadow_runtime, 'observe', observe)
    bound = ok(client, path, body)
    assert bound['binding']['real_forward_days'] == 0
    assert counts(app)['shadow_accounts'] == counts(app)['shadow_strategies'] == counts(app)['shadow_observations'] == 1
    assert counts(app)['shadow_daily_runs'] == 0
    assert ok(client, path, body)['binding'] == bound['binding']
    with ThreadPoolExecutor(max_workers=2) as pool:
        copies=list(pool.map(lambda _: ok(client,path,body),range(2)))
    assert all(v['binding']==bound['binding'] for v in copies)
    assert counts(app)['shadow_accounts']==1


@pytest.mark.parametrize('source', ['training_dataset_id', 'observation_dataset_id'])
def test_permission_confirmation_stop_and_source_retraction(client, app, source):
    body, demo = prepare(client)
    path = '/shadow-demos/' + demo['id'] + '/bind'
    for role in ('viewer', 'researcher', 'research_worker'):
        for route, payload in [('/shadow-demos/preview',CONFIG),('/shadow-demos/register',body),(path,body)]:
            response=client.post('/api/v1'+route,json=payload,headers={'Authorization':'Bearer '+app.state.tokens[role], 'Idempotency-Key':role+route})
            assert response.status_code==403
    assert post(client,'/shadow-demos/register',{**body,'confirm_synthetic':False}).status_code==422
    assert post(client,'/shadow-demos/register',{**body,'confirm_synthetic':1}).status_code==422
    assert post(client,'/shadow-demos/register',{**body,'expected_preview_sha256':'0'*64}).json()['error']['code']=='SHADOW_DEMO_PREVIEW_CHANGED'
    assert post(client,path,{**body,'name':'更换输入'}).json()['error']['code']=='SHADOW_DEMO_CONFIRMATION_MISMATCH'
    with database(app.state.var_dir) as c:c.execute('UPDATE runtime_controls SET stopped=1')
    assert post(client,path,body).json()['error']['code']=='RUNTIME_STOPPED'
    assert post(client,'/shadow-demos/register',body).json()['error']['code']=='RUNTIME_STOPPED'
    with database(app.state.var_dir) as c:c.execute('UPDATE runtime_controls SET stopped=0')
    dataset=demo['content'][source]
    ok(client,'/data/snapshots/'+dataset+'/withdraw',{'reason':'合成撤回测试','expected_sha256':client.get('/api/v1/datasets/'+dataset).json()['sha256']})
    assert client.get('/api/v1/shadow-demos/'+demo['id']).json()['source_block']
    assert post(client,path,body).status_code==409
    repeat=ok(client,'/shadow-demos/register',body)
    assert repeat['id']==demo['id'] and repeat['source_block']
    assert counts(app)['shadow_accounts']==0 and counts(app)['model_experiments']==1


def test_concurrent_registration_deduplicates_random_model_ids(client, app):
    preview=ok(client,'/shadow-demos/preview',CONFIG)
    body={**CONFIG,'expected_preview_sha256':preview['preview_sha256'],'confirm_synthetic':True}
    with ThreadPoolExecutor(max_workers=2) as pool:
        demos=list(pool.map(lambda _:ok(client,'/shadow-demos/register',body),range(2)))
    assert demos[0]['id']==demos[1]['id']
    assert counts(app)['model_experiments']==1 and counts(app)['jobs']==0


def test_preparation_failure_rolls_back_new_model_and_receipt(client, app, monkeypatch):
    from apps.api import shadow_demo
    original=shadow_demo.store_object
    def fail_receipt(var,kind,content,*args,**kwargs):
        if kind=='shadow_demo':raise RuntimeError('injected before receipt')
        return original(var,kind,content,*args,**kwargs)
    monkeypatch.setattr(shadow_demo,'store_object',fail_receipt)
    preview=ok(client,'/shadow-demos/preview',CONFIG)
    response=post(client,'/shadow-demos/register',{**CONFIG,'expected_preview_sha256':preview['preview_sha256'],'confirm_synthetic':True})
    assert response.status_code==500 and 'injected before receipt' not in response.text
    assert counts(app)['model_experiments']==counts(app)['jobs']==counts(app)['shadow_demo_receipts']==0
    assert len(client.get('/api/v1/datasets').json()['items'])==2  # Immutable prepared dependencies are preserved.


def test_unmanaged_bind_rejected_before_account_creation(tmp_path):
    app=create_app(tmp_path/'unmanaged')
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        body,demo=prepare(client)
        response=post(client,'/shadow-demos/'+demo['id']+'/bind',body)
        assert response.json()['error']['code']=='SHADOW_DEMO_MANAGED_REQUIRED'
        assert counts(app)['shadow_accounts']==0


@pytest.mark.parametrize('scenario',['success','register_lost','bind_lost'])
def test_actual_component_http_worker_paper_report(app,tmp_path,scenario):
    import os,select,socket,subprocess,sys,threading,time
    import httpx,uvicorn
    assert shutil.disk_usage(tmp_path).free>1024**3
    sock=socket.socket();sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    server=uvicorn.Server(uvicorn.Config(app,log_level='error'))
    thread=threading.Thread(target=server.run,kwargs={'sockets':[sock]},daemon=True);thread.start()
    root=Path(__file__).resolve().parents[1]
    for _ in range(100):
        if server.started:break
        time.sleep(.02)
    assert server.started
    child=None;calls=[];outcome=None;lost=False
    try:
      with httpx.Client(base_url=f'http://127.0.0.1:{port}',trust_env=False,timeout=30) as client,(tmp_path/'bridge.log').open('x') as err:
        child=subprocess.Popen(['node','tests/shadowDemoBridge.mjs'],cwd=root/'apps/web',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1)
        child.stdin.write(json.dumps({'token':app.state.tokens['owner'],'scenario':scenario,'html':str(tmp_path/'ui-result.html')})+'\n');child.stdin.flush()
        deadline=time.monotonic()+90
        while child.poll() is None and time.monotonic()<deadline:
            if not select.select([child.stdout],[],[],1)[0]:continue
            line=child.stdout.readline()
            if not line:break
            value=json.loads(line)
            if value.get('done'):outcome=value;break
            assert value['url'].startswith('/api/v1/') and value['headers']['Authorization']=='Bearer '+app.state.tokens['owner']
            response=client.request(value['method'],value['url'],content=value.get('body'),headers=value['headers'])
            calls.append({'path':value['url'],'method':value['method'],'status':response.status_code,'body':json.loads(value['body']) if value.get('body') else None,'key':value['headers'].get('Idempotency-Key')})
            if value['method']=='POST' and value['url'].startswith('/api/v1/model-experiments/') and value['url'].endswith('/runs') and response.status_code==202:
                env={**os.environ,'ASHARE_VAR_DIR':str(app.state.var_dir),'ASHARE_WORKER_TOKEN':app.state.tokens['research_worker'],'ASHARE_API_URL':f'http://127.0.0.1:{port}','PYTHONDONTWRITEBYTECODE':'1'}
                worker=subprocess.run([sys.executable,'-B','-m','services.worker.main','--once'],cwd=root,env=env,capture_output=True,text=True,timeout=35)
                (tmp_path/'worker.log').write_text(worker.stdout+worker.stderr)
                assert worker.returncode==0,worker.stderr
            reply={'seq':value['seq'],'status':response.status_code,'body':response.json()}
            if not lost and response.status_code==201 and ((scenario=='register_lost' and value['url']=='/api/v1/shadow-demos/register') or (scenario=='bind_lost' and value['url'].endswith('/bind'))):
                reply={'seq':value['seq'],'lost':True};lost=True
            child.stdin.write(json.dumps(reply)+'\n');child.stdin.flush()
        child.wait(timeout=5)
        assert child.returncode==0,(tmp_path/'bridge.log').read_text()
        assert outcome
        for endpoint in ('register','bind'):
            writes=[c for c in calls if c['method']=='POST' and c['path'].endswith('/'+endpoint)]
            if scenario==endpoint+'_lost':assert writes[0]['key']==writes[1]['key'] and writes[0]['body']==writes[1]['body']
        assert counts(app)['model_experiments']==counts(app)['jobs']==counts(app)['shadow_accounts']==1
        assert counts(app)['shadow_daily_runs']==3
        (tmp_path/'journey.json').write_text(json.dumps({'outcome':outcome,'requests':calls,'worker_process':True,'browser':False,'windows_native':False},ensure_ascii=False,indent=2))
    finally:
        if child:
            if child.poll() is None:child.kill();child.wait(timeout=5)
            child.stdin.close();child.stdout.close()
        server.should_exit=True;thread.join(timeout=10)
    assert not thread.is_alive()
    assert shutil.disk_usage(tmp_path).free>1024**3
