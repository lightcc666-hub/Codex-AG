"""Immutable source governance and derived views, through actual API publication."""
import copy
import uuid
import pytest
from fastapi import HTTPException
from apps.api.data import demo_payload,load_rows
from apps.api.core import digest
from apps.api.research_views import load_view_context,source_status
from test_portfolio_research import ok,post
from test_reference_data import reference_payload


def view_fixture(client,*,marker=True):
    raw=demo_payload().model_dump(mode='json');dates=sorted({r['date'] for r in raw['rows']})
    symbol='SH.600000'
    if marker:
        for row in raw['rows']:
            if row['symbol']==symbol and row['date']==dates[30]:row['company_action']='DIVIDEND'
    ref=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=ref['id']
    dataset=ok(client,'/datasets/import',raw)
    stamp=dates[0]+'T09:00:00+08:00'
    source=ok(client,'/portfolio-actions',{'id':'research-actions','version':1,'source_version':'declared-synthetic-v1','synthetic':True,
        'available_at':stamp,'coverage':[{'symbol':s,'coverage_start':dates[0],'coverage_end':dates[-1],'status':'COMPLETE'} for s in dataset['symbols']],
        'actions':[{'action_id':'fixture-dividend','instrument_id':'ins_SH_600000','symbol':symbol,'action_type':'CASH_DIVIDEND',
                    'announcement_time':stamp,'available_at':stamp,'record_date':dates[29],'ex_date':dates[30],'pay_date':dates[32],
                    'cash_per_share':'0.50','share_ratio':'0','withholding_rate':'0','source_version':'declared-synthetic-v1'}]})
    action=source['content']['actions'][0]
    body={'id':'research-view','version':1,'synthetic':True,'method':'CAUSAL_TOTAL_RETURN_V1','dataset_id':dataset['id'],
          'coverage_available_at':stamp,'coverage':source['content']['coverage'],
          'action_versions':[{'version_id':source['id'],'version_sha256':source['content_sha256']}],
          'factors':[{'action_id':action['action_id'],'revision':1,'known_at':stamp,'action_version_id':source['id'],
                      'action_sha256':digest(action),'supersedes_revision':None,'share_multiplier':'1','cash_per_old_share':'0.50'}]}
    return dataset,dates,source,body


def test_research_view_roundtrip_preserves_raw_rows_and_source_hashes(client,app):
    ds,_,source,body=view_fixture(client)
    before=load_rows(app.state.var_dir,ds['id']);view=ok(client,'/research-adjustment-versions',body)
    assert ok(client,'/research-adjustment-versions',body)['id']==view['id']
    loaded=load_view_context(app.state.var_dir,view['id'],ds['id'])
    assert loaded['snapshot']['execution_price_basis']=='RAW'
    assert loaded['snapshot']['action_versions']==body['action_versions']
    assert load_rows(app.state.var_dir,ds['id'])==before
    sources=client.get('/api/v1/research-adjustment-sources').json()['items']
    assert sources[0]['action_hashes']['fixture-dividend']==body['factors'][0]['action_sha256']
    assert sources[0]['source_review']['version']==0
    other=copy.deepcopy(body);other['factors'][0]['cash_per_old_share']='0.60'
    assert post(client,'/research-adjustment-versions',other).status_code==422


def test_research_source_withdraw_restore_replay_and_backup_keeps_history(client,app,tmp_path):
    from apps.api.platform import create_backup,restore_backup
    ds,_,source,body=view_fixture(client);view=ok(client,'/research-adjustment-versions',body)
    decision={'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'synthetic source review'}
    key=str(uuid.uuid4());path='/api/v1/portfolio-actions/'+source['id']+'/withdraw'
    first=client.post(path,json=decision,headers={'Idempotency-Key':key});assert first.status_code==200,first.text
    with pytest.raises(HTTPException,match=''):load_view_context(app.state.var_dir,view['id'],ds['id'])
    assert load_view_context(app.state.var_dir,view['id'],ds['id'],allow_withdrawn=True)['snapshot']['id']==view['id']
    historical=client.get('/api/v1/research-adjustment-versions/'+view['id']).json()
    assert historical['content']==view['content'] and historical['source_review'][source['id']]['status']=='WITHDRAWN'
    restore={**decision,'expected_version':1}
    assert ok(client,'/portfolio-actions/'+source['id']+'/restore',restore)['source_review']['version']==2
    replay=client.post(path,json=decision,headers={'Idempotency-Key':key});assert replay.status_code==200
    assert source_status(app.state.var_dir,source['id'])['status']=='ACTIVE'
    assert post(client,'/portfolio-actions/'+source['id']+'/withdraw',decision).status_code==409
    assert load_view_context(app.state.var_dir,view['id'],ds['id'])['snapshot']['id']==view['id']
    backup=create_backup(app.state.var_dir);restored=tmp_path/'restored-view'
    restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert source_status(restored,source['id'])==source_status(app.state.var_dir,source['id'])
    assert load_view_context(restored,view['id'],ds['id'])['snapshot']==load_view_context(app.state.var_dir,view['id'],ds['id'])['snapshot']


@pytest.mark.parametrize('role',['researcher','viewer','research_worker','evaluator','library_worker'])
def test_only_owner_can_publish_or_change_action_source_eligibility(client,app,role):
    assert post(client,'/research-adjustment-versions',{},app,role).status_code==403
    assert post(client,'/portfolio-actions/missing/withdraw',{},app,role).status_code==403
    assert post(client,'/portfolio-actions/missing/restore',{},app,role).status_code==403


def test_missing_factor_cannot_fall_back_to_raw_returns(client,app):
    from apps.api.research_adjustments import adjusted_window
    ds,dates,_,body=view_fixture(client);body['factors']=[]
    view=ok(client,'/research-adjustment-versions',body);loaded=load_view_context(app.state.var_dir,view['id'],ds['id'])
    rows=[r for r in load_rows(app.state.var_dir,ds['id']) if r['symbol']=='SH.600000' and dates[29]<=r['date']<=dates[31]]
    with pytest.raises(HTTPException) as caught:
        adjusted_window(rows,loaded['context'],{},decision_time=dates[31]+'T23:59:59+08:00',session_dates=loaded['session_dates'])
    assert caught.value.detail['code']=='ADJUSTMENT_FACTOR_UNAVAILABLE'


def test_withdrawn_action_blocks_legacy_portfolio_publish_but_preserves_target(client,app):
    from test_portfolio_actions_api import versioned_target
    from test_portfolio_research import claim_run
    from apps.api.portfolio_research import execute_portfolio
    response,_,dates,_,source,_,_=versioned_target(client,app);target=response.json()
    job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    ok(client,'/portfolio-actions/'+source['id']+'/withdraw',{'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'late source withdrawal test'})
    rejection=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert rejection.status_code==409 and 'RESEARCH_ACTION_SOURCE_WITHDRAWN' in rejection.text
    historical=client.get('/api/v1/portfolios/targets/'+target['id']).json()
    assert historical['content']==target['content'] and not historical['action_source_review']['new_runs_allowed']


def test_view_binding_rejects_other_dataset_and_transform_code_change(client,app,monkeypatch):
    from apps.api import research_views
    ds,_,_,body=view_fixture(client);view=ok(client,'/research-adjustment-versions',body)
    with pytest.raises(HTTPException) as wrong:
        load_view_context(app.state.var_dir,view['id'],'ds_'+'0'*24)
    assert wrong.value.detail['code']=='RESEARCH_VIEW_DATASET_MISMATCH'
    monkeypatch.setattr(research_views,'transform_identity',lambda:'f'*64)
    with pytest.raises(HTTPException) as changed:
        load_view_context(app.state.var_dir,view['id'],ds['id'])
    assert changed.value.detail['code']=='RESEARCH_VIEW_CODE_CHANGED'
    assert client.get('/api/v1/research-adjustment-versions/'+view['id']).json()['content']==view['content']
