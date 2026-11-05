"""Loopback HTTP + real TS request client, no browser or Windows claim."""
import base64
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
import pytest
import httpx
from apps.api.core import database
import test_checked_sample_import as journey

ROOT=Path(__file__).resolve().parents[1]
pytestmark=pytest.mark.skipif(os.name=='nt',reason='POSIX loopback socket runner; Windows remains unverified')

@pytest.fixture
def local_server(app,tmp_path):
    sock=socket.socket();sock.bind(('127.0.0.1',0));sock.listen(128);sock.set_inheritable(True)
    env=os.environ.copy();env.update(ASHARE_VAR_DIR=str(app.state.var_dir),PYTHONDONTWRITEBYTECODE='1')
    log=(tmp_path/'server.log').open('w')
    proc=subprocess.Popen([sys.executable,'-m','uvicorn','apps.api.main:create_app','--factory','--fd',str(sock.fileno()),'--log-level','warning'],cwd=ROOT,env=env,pass_fds=(sock.fileno(),),stdout=log,stderr=subprocess.STDOUT)
    url='http://127.0.0.1:'+str(sock.getsockname()[1])
    try:
        with httpx.Client(trust_env=False,timeout=1) as c:
            for _ in range(100):
                if proc.poll() is not None:pytest.fail('Synthetic local server exited; see isolated server.log')
                try:
                    if c.get(url+'/api/v1/datasets',headers={'Authorization':'Bearer '+app.state.tokens['owner']}).status_code==200:break
                except httpx.HTTPError:pass
                time.sleep(.05)
            else:pytest.fail('Local server startup timed out')
        yield url
    finally:
        proc.terminate()
        try:proc.wait(timeout=10)
        except subprocess.TimeoutExpired:proc.kill();proc.wait(timeout=5)
        sock.close();log.close()


def browserless_import(app,url,tmp_path,body,mode='success'):
    folder=tmp_path/('ui-'+str(len(list(tmp_path.glob('ui-*')))));folder.mkdir()
    files=[]
    for key in ('sample_base64','reference_base64','license_evidence_base64'):
        p=folder/key;p.write_bytes(base64.b64decode(body[key]));files.append(str(p))
    p=folder/'declaration.json';p.write_text(json.dumps(body['declaration']));files.append(str(p))
    corrected=folder/'corrected-declaration.json';corrected.write_text(json.dumps({**body['declaration'],'valid_until':'2099-01-01T00:00:00Z'}))
    cfg={'corrected_declaration':str(corrected),'base_url':url,'token':app.state.tokens['owner'],'other_token':app.state.tokens['researcher'],'files':files,'name':body['name'],'mode':mode}
    env=os.environ.copy()
    # Linked validation worktree reuses the already locked dependency tree.
    if not (ROOT/'apps/web/node_modules').exists():env['CHECKED_UI_NODE_PACKAGE']='/workspace/Codex-AG/apps/web/package.json'
    result=subprocess.run(['node',str(ROOT/'tests/support/checked_ui_api.cjs')],input=json.dumps(cfg),capture_output=True,text=True,env=env,cwd=ROOT,timeout=45)
    (folder/'node.log').write_text(result.stdout+result.stderr)
    assert result.returncode==0,result.stderr
    return json.loads(result.stdout)


def test_ui_actual_api_lost_response_then_paper_and_report(client,app,tmp_path,monkeypatch,local_server):
    original=journey.ok;receipts=[]
    def imported(c,path,body,*args,**kwargs):
        if path!='/data/checked-sample-imports':return original(c,path,body,*args,**kwargs)
        r=browserless_import(app,local_server,tmp_path,body);receipts.append(r);return r['value']
    monkeypatch.setattr(journey,'ok',imported)
    journey.test_checked_import_to_actual_paper_run_and_report(client,app,tmp_path)
    assert len(receipts)==2 and all(x['same_key'] and x['same_body'] for x in receipts)
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==2
    (tmp_path/'ui-receipts.json').write_text(json.dumps(receipts,indent=2))


def test_ui_pending_cannot_switch_request_identity(app,tmp_path,local_server):
    receipt=browserless_import(app,local_server,tmp_path,journey.payload(),mode='identity')
    assert receipt['identity_switch_blocked']


def test_ui_displays_actual_backend_expiry_rejection(app,tmp_path,local_server):
    body=journey.payload();body['declaration']['valid_until']='2001-01-01T00:00:00Z'
    r=browserless_import(app,local_server,tmp_path,body,mode='reject')
    assert r['rejected'] and 'CHECKED_SAMPLE_REJECTED' in r['alert']
    with database(app.state.var_dir) as c:assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==0


def test_ui_error_correction_requires_renewed_consent_then_publishes(app,tmp_path,local_server):
    body=journey.payload();body['declaration']['valid_until']='2001-01-01T00:00:00Z'
    r=browserless_import(app,local_server,tmp_path,body,mode='reject_then_fix')
    assert r['rejected'] and r['corrected_and_published']
    with database(app.state.var_dir) as c:assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==1
