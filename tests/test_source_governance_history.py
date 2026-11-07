"""Actual local API, synthetic sources only; no provider or forward permission."""
import json
import os
from pathlib import Path
import sqlite3
import subprocess
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.workbench_writer import RuntimeWriter
from apps.api import data_continuity as paging
from apps.api.core import digest
from test_cont50_data_continuity import setup_source,post,ok,plan_run,page_body
from test_shadow_receipt_readiness import store_hashes


@pytest.fixture
def managed(tmp_path):
    var=tmp_path/'managed'
    with RuntimeWriter(var) as owner:
        app=create_app(var)
        with TestClient(app) as client:
            client.headers['Authorization']='Bearer '+app.state.tokens['owner']
            source,rows=setup_source(client)
            yield app,client,owner,source,rows


def path(source):return '/api/v1/data/source-versions/'+source['id']+'/events'


def closed(value):
    assert value['real_data_authorization']=='UNVERIFIED' and value['real_shadow_start']=='BLOCKED'
    assert value['effective_day_increment']==0 and value['live_permission'] is False


def test_actual_withdraw_restore_history_and_old_run_remains_blocked(managed,tmp_path):
    app,client,_,source,rows=managed
    url=path(source)
    before=store_hashes(app.state.var_dir)
    response=client.get(url);assert response.status_code==200,response.text
    initial=response.json();closed(initial)
    assert initial['items']==[] and initial['governance']['event_id'] is None
    assert store_hashes(app.state.var_dir)==before
    run,content,_=plan_run(client,source,[rows])
    withdrawn=ok(post(client,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'人工许可材料待补充 <script>禁止执行</script>'}))
    revoked=client.get(url).json();closed(revoked)
    restored=ok(post(client,f'/data/source-versions/{source["id"]}/restore',{'expected_event_id':withdrawn['id'],'reason':'人工恢复声明；不恢复旧运行或认定许可'}))
    before=store_hashes(app.state.var_dir)
    final=client.get(url).json();closed(final)
    assert final['items']==[{k:v for k,v in item.items() if k!='duplicate'} for item in (withdrawn,restored)]
    assert final['events_sha256']==digest(final['items'])
    assert final['governance']['state']=='ACTIVE' and final['governance']['event_id']==restored['id']
    assert final['source_sha256']==digest({k:v for k,v in source.items() if k!='duplicate'}) and final['total_events']==2 and not final['truncated']
    assert store_hashes(app.state.var_dir)==before
    rejected=post(client,f'/data/paged-runs/{run["id"]}/pages/0',page_body(content[0],0))
    assert rejected.status_code==409 and rejected.json()['error']['code']=='SOURCE_VERSION_CHANGED'
    fixture=tmp_path/'responses.json';fixture.write_text(json.dumps({'source_id':source['id'],'initial':initial,'revoked':revoked,'restored':final}))
    web=Path(__file__).resolve().parents[1]/'apps/web'
    result=subprocess.run(['node','--test','tests/sourceGovernanceHistory.test.mjs'],cwd=web,
        env={**os.environ,'SOURCE_HISTORY_FIXTURE':str(fixture),'SOURCE_HISTORY_HTML':str(tmp_path/'中文来源历史.html')},capture_output=True,text=True,timeout=30)
    (tmp_path/'component.log').write_text(result.stdout+result.stderr)
    assert result.returncode==0,result.stdout+result.stderr


@pytest.mark.parametrize('role,status',[('owner',200),('researcher',200),('viewer',200),('research_worker',403),('library_worker',403),('evaluator',403),('forged',401)])
def test_existing_read_permissions(managed,role,status):
    app,client,_,source,_=managed;before=store_hashes(app.state.var_dir)
    response=client.get(path(source),headers={'Authorization':'Bearer '+app.state.tokens.get(role,'forged')})
    assert response.status_code==status
    if status==200:closed(response.json())
    assert store_hashes(app.state.var_dir)==before


@pytest.mark.parametrize('fault',['tamper','owner','mid_read_owner','missing','query'])
def test_invalid_history_never_returns_partial_records(managed,monkeypatch,fault):
    app,client,owner,source,_=managed;url=path(source)
    event=ok(post(client,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'人工测试撤回'}))
    if fault=='tamper':
        with sqlite3.connect(app.state.var_dir/'business.sqlite') as c:
            c.execute('DROP TRIGGER page_source_events_no_update')
            c.execute('UPDATE page_source_events SET sha256=? WHERE id=?',('0'*64,event['id']))
    if fault=='owner':owner.close()
    if fault=='mid_read_owner':
        original=paging.source_state
        def lose(*args):
            result=original(*args);owner.close();return result
        monkeypatch.setattr(paging,'source_state',lose)
    if fault=='missing':url='/api/v1/data/source-versions/srcv_'+'0'*24+'/events'
    if fault=='query':url+='?authorized=true&var_dir=/tmp/other'
    response=client.get(url)
    assert response.status_code in (404,409,422),response.text
    assert 'items' not in response.json() and event['reason'] not in response.text


def test_read_and_revocation_are_coherent(managed):
    app,client,_,source,_=managed
    with ThreadPoolExecutor(max_workers=2) as pool:
        reading=pool.submit(client.get,path(source))
        changing=pool.submit(post,client,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'人工并发测试'})
        response=reading.result();assert response.status_code==200
        assert changing.result().status_code==200
    value=response.json();closed(value)
    if value['items']:
        assert value['governance']['event_id']==value['items'][-1]['id']
        assert value['governance']['state']==value['items'][-1]['state']=='REVOKED'
    else:assert value['governance']['event_id'] is None and value['governance']['state']=='ACTIVE'


def test_response_is_bounded_and_expiry_is_not_fabricated_event(managed,monkeypatch):
    _,client,_,source,_=managed
    previous=None
    for index in range(52):
        action='withdraw' if index%2==0 else 'restore'
        event=ok(post(client,f'/data/source-versions/{source["id"]}/{action}',{'expected_event_id':previous,'reason':'人工长链 '+str(index)}))
        previous=event['id']
    monkeypatch.setattr(paging,'now',lambda:'2099-01-01T00:00:00+00:00')
    value=client.get(path(source)).json();closed(value)
    assert value['total_events']==52 and value['truncated'] and len(value['items'])==50
    assert value['items'][0]['reason']=='人工长链 2'
    assert value['governance']['expired'] is True and value['governance']['state']=='ACTIVE'
    assert value['items'][-1]['id']==previous
