"""Actual managed API -> existing daily page -> creation -> worker -> retry UI.

Only fresh synthetic data, local pipes, no network or browser. Tokens are never
stored in the retained bridge request evidence.
"""
import json
import select
import subprocess
import time
from datetime import timedelta
from pathlib import Path
import pytest
from apps.api.core import database
from apps.api.workbench_writer import RuntimeWriter,WriterUnavailable
from tests.test_shadow_explicit_retry import managed,failing_worker


def test_compute_options_are_read_only_and_do_not_grant_retry(client,app):
    before=(app.state.var_dir/'business.sqlite').read_bytes()
    value=client.get('/api/v1/shadow-compute-options').json()
    assert value['blocked_reasons']==['MANAGED_WRITER_REQUIRED']
    assert value['unique_input']['selectable'] is False
    assert value['unique_input']['contract']=='FROZEN_UNIQUE_V1'
    assert not value['session_synthetic_selectable'] and not value['retry_eligibility_granted']
    assert value['real_forward_days_increment']==0 and not value['live_enabled']
    assert (app.state.var_dir/'business.sqlite').read_bytes()==before
    assert 'token' not in json.dumps(value) and str(app.state.var_dir) not in json.dumps(value)
    assert client.get('/api/v1/shadow-compute-options',headers={'Authorization':'Bearer invalid-synthetic'}).status_code==401


def test_compute_options_respect_managed_owner_and_unknown_evidence(tmp_path,monkeypatch):
    from apps.api import workbench_writer,platform
    from apps.api.main import create_app
    from fastapi.testclient import TestClient
    from types import SimpleNamespace
    import sys
    with RuntimeWriter(tmp_path/'fresh-managed'):
      app=create_app(tmp_path/'fresh-managed')
      with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        value=client.get('/api/v1/shadow-compute-options').json();assert value['session_synthetic_selectable']
        assert value['unique_input']=={'contract':'FROZEN_UNIQUE_V1','selectable':True,'compute_modes':['IN_PROCESS','SESSION_SYNTHETIC'],'fresh_account_required':True,'max_document_bytes':2097152,'shared_max_bindings':64,'shared_max_content_bytes':16777216,'unknown_recovery_allowed':False,'cross_restart_recovery_allowed':False}
        for role in ('viewer','researcher'):
            r=client.get('/api/v1/shadow-compute-options',headers={'Authorization':'Bearer '+app.state.tokens[role]})
            assert r.status_code==200 and r.json()['blocked_reasons']==['OWNER_REQUIRED']
            assert r.json()['unique_input']['selectable'] is False
        with monkeypatch.context() as m:
            m.setattr(sys,'platform','win32')
            native_substitute=platform.shadow_compute_options(SimpleNamespace(app=app,state=SimpleNamespace(actor='owner')))
            assert native_substitute['blocked_reasons']==['PLATFORM_NOT_VALIDATED']
            assert native_substitute['unique_input']['selectable'] is False
        # Unknown ownership is reported without disclosing the underlying path.
        monkeypatch.setattr(workbench_writer,'owner_session',lambda _:(_ for _ in ()).throw(WriterUnavailable('private-path-must-not-leak')))
        value=client.get('/api/v1/shadow-compute-options').json()
        assert value['blocked_reasons']==['OWNERSHIP_UNVERIFIED'] and 'private-path' not in json.dumps(value)


@pytest.mark.parametrize('scenario',['success','default','invalid','denied','guide_retry','guide_hold','guide_drawdown','unique_default','unique_success','unique_budget','unique_denied'])
def test_actual_creation_component_api_and_worker(managed,monkeypatch,tmp_path,scenario):
    unique=scenario.startswith('unique_');scenario=scenario.removeprefix('unique_')
    client,app,f=managed;root=Path(__file__).resolve().parents[1]
    paths=['/shadow-accounts','/model-experiments','/portfolio-policies','/portfolio-rules','/portfolio-actions','/portfolio-flows','/data/reference-versions','/report-policies']
    resources={p:client.get('/api/v1'+p).json() for p in paths}
    account=next(a for a in resources['/shadow-accounts']['items'] if a['id']==f['account']['id'])
    original_tokens=app.state.tokens.copy();requests=[];done=None
    with (tmp_path/'bridge-stderr.log').open('w') as err:
        child=subprocess.Popen(['node','tests/shadowStrategyBridge.mjs'],cwd=root/'apps/web',stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=err,text=True,bufsize=1)
        try:
            child.stdin.write(json.dumps({'token':app.state.tokens['owner'],'account':account,'resources':resources,'config':f['config'],'scenario':('unique_' if unique else '')+scenario,'snapshot':f['data']['id'],'trade_date':f['dates'][62],'next_date':f['dates'][63],'html':str(tmp_path/'ui-result.html')})+'\n');child.stdin.flush()
            deadline=time.monotonic()+60
            while child.poll() is None and time.monotonic()<deadline:
                if not select.select([child.stdout],[],[],1)[0]:continue
                line=child.stdout.readline()
                if not line:break
                message=json.loads(line)
                if message['op']=='done':done=message;break
                assert message['op']=='request'
                path=message['url'];method=message['method']
                assert path.startswith('/api/v1/shadow-')
                assert message['headers']['Authorization']=='Bearer '+original_tokens['owner']
                body=json.loads(message['body']) if message.get('body') else None
                if path=='/api/v1/shadow-strategies' and method=='POST':
                    assert sum(r['path']==path and r['method']=='POST' for r in requests)<(2 if scenario=='guide_retry' else 1)
                    assert body.get('compute_mode','IN_PROCESS')==('IN_PROCESS' if scenario=='default' else 'SESSION_SYNTHETIC')
                    if unique:assert body['input_capture']=='FROZEN_UNIQUE_V1' and body['compute_transport']=='JSON_V1' and body['input_lineage']=='OFF' and body['packed_archive_check']=='OFF'
                    else:assert 'input_capture' not in body
                    if scenario=='denied': # revoke owner between preflight and actual creation
                        app.state.tokens['owner']='revoked-synthetic-owner';app.state.tokens['viewer']=original_tokens['owner']
                if path=='/api/v1/shadow-runs' and method=='POST':
                    # prepare_shadow freezes the synthetic clock. Like daily(),
                    # each explicit new day must simulate time passing; otherwise
                    # the real monotonic observation guard correctly rejects it.
                    f['clock'][0]+=timedelta(seconds=1)
                if path=='/api/v1/shadow-runs' and method=='POST' and scenario=='success':
                    with failing_worker(monkeypatch,tmp_path):response=client.request(method,path,content=message.get('body'),headers=message['headers'])
                elif unique and scenario=='budget' and path=='/api/v1/shadow-strategies' and method=='POST':
                    from apps.api import shadow_unique_inputs
                    with monkeypatch.context() as m:
                        m.setattr(shadow_unique_inputs,'MAX_BINDINGS',1)
                        response=client.request(method,path,content=message.get('body'),headers=message['headers'])
                else:response=client.request(method,path,content=message.get('body'),headers=message['headers'])
                requests.append({'path':path,'method':method,'status':response.status_code,'body':body})
                child.stdin.write(json.dumps({'seq':message['seq'],'status':response.status_code,'body':response.json()})+'\n');child.stdin.flush()
            child.wait(timeout=5)
        finally:
            app.state.tokens=original_tokens
            if child.poll() is None:child.kill();child.wait(timeout=5)
            child.stdin.close();child.stdout.close()
    assert child.returncode==0,(tmp_path/'bridge-stderr.log').read_text()
    assert done is not None
    creation_statuses=[r['status'] for r in requests if r['path']=='/api/v1/shadow-strategies' and r['method']=='POST']
    assert creation_statuses==({'budget':[409],'invalid':[422],'denied':[403],'guide_retry':[409,201]}.get(scenario,[201]))
    with database(app.state.var_dir) as c:
        # prepare_session created two immutable baseline strategies; UI adds at most one.
        count=c.execute('SELECT COUNT(*) FROM shadow_strategies').fetchone()[0]
        commits=c.execute("SELECT COUNT(*) FROM shadow_events WHERE kind='DAILY_RUN_COMMITTED'").fetchone()[0]
        assert count==(2 if scenario in ('invalid','denied','budget') else 3)
        assert commits==(0 if scenario in ('invalid','denied','budget') else 2 if scenario in ('guide_hold','guide_drawdown') else 1)
        if commits:
            row=c.execute('SELECT * FROM shadow_daily_runs').fetchone();value=json.loads(row['content'])
            assert row['status']=='COMPLETED' and row['fence']==(2 if scenario=='success' else 1)
            assert not value['valid_forward_observation'] and not value['real_forward_verified']
        if unique and commits:
            from apps.api import shadow_inputs,shadow_unique_inputs,shadow_runtime
            s=shadow_runtime.strategy(c,done['strategy_id']);shadow_inputs.verify_existing(c,s,row)
            assert value['decision_input_ref'].startswith(shadow_unique_inputs.RETRY_PREFIX if scenario=='success' else shadow_unique_inputs.PREFIX)
            assert c.execute('SELECT COUNT(*) FROM '+shadow_unique_inputs.BINDINGS).fetchone()[0]==(2 if scenario=='success' else 1)
            assert c.execute('SELECT COUNT(*) FROM '+shadow_unique_inputs.COMMITS).fetchone()[0]==1
        if unique and not commits:
            assert not c.execute('SELECT 1 FROM sqlite_master WHERE name=?',('shadow_unique_documents_v1',)).fetchone(), 'failed create must roll back archive schema'
    html=(tmp_path/'ui-result.html').read_text()
    if unique:
        for phrase in ('2 MiB','64 次','16 MiB','Linux','不确定状态','真实观察日增量为 0'):
            assert phrase in html
        if commits:assert '三种主档共用额度' in html and 'FROZEN_UNIQUE_V1' in html
    assert all(token not in html for token in original_tokens.values())
    (tmp_path/'journey.json').write_text(json.dumps({'scenario':scenario,'unique':unique,'requests':requests,'outcome':done,'strategies':count,'commits':commits,'real_days':0,'browser_used':False,'windows_native':False},ensure_ascii=False,indent=2))
