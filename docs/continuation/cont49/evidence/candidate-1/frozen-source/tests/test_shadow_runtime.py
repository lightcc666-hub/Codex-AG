"""Persistent synthetic workflow using a genuinely trained and published ridge model."""
import copy
from datetime import datetime,timedelta,timezone
import json
import pytest
from apps.api import shadow_runtime as runtime
from apps.api.core import database,digest
from tests.test_walkforward_portfolio_research import prepare_portfolio_plan
from tests.test_models import train_model
from tests.test_portfolio_research import ok,post


def prepare_shadow(client,app,monkeypatch,*,mode='BACKFILL'):
    now=[datetime(2026,10,10,8,0,tzinfo=timezone.utc)]
    monkeypatch.setattr(runtime,'clock',lambda:now[0])
    _,body,data,dates=prepare_portfolio_plan(client,app,register=False)
    if mode=='SYNTHETIC_SHADOW':now[0]=datetime.fromisoformat(dates[62]+'T08:00:00+00:00')
    from apps.api.data import load_rows,get_dataset_manifest
    manifest=get_dataset_manifest(app.state.var_dir,data['id'])
    allrows=load_rows(app.state.var_dir,data['id'])
    allowed={'symbol','date','open','high','low','close','volume','available_at','event_time','revision','trade_status','limit_up_price','limit_down_price','price_type','currency','volume_unit','company_action'}
    training=[{k:v for k,v in row.items() if k in allowed} for row in allrows if row['date']<=dates[29]]
    source=ok(client,'/datasets/import',{'name':'shadow training only past synthetic rows','source':'shadow-runtime-fixture','license':'SELF_AUTHORED','synthetic':True,'reference_version_id':manifest['reference_version_id'],'rows':training})
    trained=train_model(client,app,{'name':'Frozen shadow ridge','dataset_id':source['id'],'factors':['momentum'],'lookback':2,'horizon':1,'candidate_alphas':[.1,1.]})
    assert trained.status_code==200,trained.text
    assert trained.json()['status']=='COMPLETED',trained.text
    account=ok(client,'/shadow-accounts',{'name':'explicit synthetic subledger','mode':mode,'initial_cash':'100000'})
    rp=ok(client,'/report-policies',{'enabled_periods':['DAILY','WEEKLY','MONTHLY'],'timezone':'Asia/Shanghai','week_boundary':'MONDAY','month_boundary':'CALENDAR_MONTH','valuation_cutoff':'16:00:00','fee_basis':'AFTER_COST','cashflow_method':'SEGMENTED_TWR','delivery_scope':'IN_APP'})
    config={'account_id':account['id'],'name':'fixed shadow version','model_experiment_id':trained.json()['id'],
        **{k:body['portfolio'][k] for k in ('policy_id','rules_id','action_version_id','flow_version_id')},
        'reference_version_id':manifest['reference_version_id'],'report_policy_id':rp['id'],
        'daily_schedule':{'start_date':dates[62],'end_date':dates[67],'scheduled_time':'16:00','latest_decision_time':'18:00','late_policy':'DEFER','max_data_age_seconds':7200,'max_sessions':6},
        'schedule_policy':body['portfolio']['schedule'],'exit_policy':body['portfolio']['exit_policy']}
    strategy=ok(client,'/shadow-strategies',config)
    observation=ok(client,'/shadow-observations',{'strategy_version':strategy['id'],'snapshot_id':data['id']}) if mode=='BACKFILL' else None
    return {'account':account,'strategy':strategy,'config':config,'data':data,'dates':dates,'clock':now,'report_policy':rp,'observation':observation}


def daily(client,fixture,index):
    fixture['clock'][0]+=timedelta(seconds=1)
    return post(client,'/shadow-runs',{'strategy_version':fixture['strategy']['id'],'trade_date':fixture['dates'][index]})


def test_actual_training_daily_chain_idempotence_reports_and_review(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    first=daily(client,f,62);assert first.status_code==200,first.text
    assert first.json()['result']['status']=='AWAIT_NEXT_SESSION'
    second=daily(client,f,63);assert second.status_code==200,second.text
    value=second.json();assert value['result']['evaluation']['status']=='EXACT'
    assert value['result']['report']['fills']
    repeat=daily(client,f,63);assert repeat.json()['id']==value['id'] and repeat.json()['fence']==1
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items'];assert len(runs)==2
    report=ok(client,'/reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    f['clock'][0]+=timedelta(minutes=1)
    assert ok(client,'/reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})==report
    review=ok(client,'/shadow-reviews',{'strategy_version':f['strategy']['id']})
    assert review['content']['effective_real_observation_days']==0
    health=client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health');assert health.status_code==200,health.text
    assert health.json()['integrity']['status']=='VERIFIED'


def test_pause_resume_preserves_state_and_new_policy_does_not_rewrite_reports(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);first=daily(client,f,62).json()
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'inspect ledger'})
    paused=daily(client,f,63).json();assert paused['status']=='PAUSED'
    ok(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'verified original account'})
    second=daily(client,f,63);assert second.status_code==200,second.text
    assert second.json()['result']['canonical_ledger'][0]==first['result']['canonical_ledger'][0]
    saved=ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})
    disabled=ok(client,'/report-policies',{**f['report_policy']['content'],'enabled_periods':[]})
    ok(client,'/shadow-strategies/'+f['strategy']['id']+'/report-policy',{'report_policy_id':disabled['id'],'reason':'disable future reporting'})
    assert ok(client,'/shadow-reports',{'strategy_version':f['strategy']['id'],'period':'DAILY','period_date':f['dates'][63]})['status']=='DISABLED'
    assert client.get('/api/v1/shadow-reports/'+saved['id']).json()==saved


def test_missing_session_is_recorded_and_cannot_be_silently_backfilled(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    response=daily(client,f,64);assert response.status_code==200,response.text
    value=response.json();assert value['status']=='COMPLETED'
    rows=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    missed=next(r for r in rows if r['trade_date']==f['dates'][63])
    assert missed['status']=='RECONCILED_MISSING'
    assert missed.get('actual_decision_at') is None and missed.get('decision_id') is None
    assert missed.get('recovered_at')
    assert not any(fill['date']==f['dates'][63] for fill in value['result']['report']['fills'])


def test_clock_rollback_and_disk_pause_are_persistent(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    f['clock'][0]-=timedelta(days=1)
    result=daily(client,f,63).json();assert result['blocked_reason']=='CLOCK_REGRESSION'
    assert post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'clock still wrong'}).status_code==409
    f['clock'][0]+=timedelta(days=2)
    ok(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'clock restored'})
    from collections import namedtuple
    Usage=namedtuple('Usage','total used free');monkeypatch.setattr(runtime.shutil,'disk_usage',lambda _:Usage(100,99,1))
    result=daily(client,f,63).json();assert result['blocked_reason']=='INSUFFICIENT_DISK'
    assert post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'disk still full'}).status_code==409


def test_failed_engine_retry_keeps_logical_decision_and_increments_fence(client,app,monkeypatch):
    from apps.api import shadow_engine
    f=prepare_shadow(client,app,monkeypatch);original=shadow_engine.advance_shadow
    monkeypatch.setattr(shadow_engine,'advance_shadow',lambda *a,**k:(_ for _ in ()).throw(ValueError('injected failure')))
    failed=daily(client,f,62);assert failed.status_code==500
    before=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items'][0]
    assert before['status']=='FAILED'
    monkeypatch.setattr(shadow_engine,'advance_shadow',original)
    result=daily(client,f,62);assert result.status_code==200,result.text
    assert result.json()['id']==before['id'] and result.json()['decision_id']==before['decision_id'] and result.json()['fence']==2


def test_tampered_stored_state_blocks_health_and_resume(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch);assert daily(client,f,62).status_code==200
    with database(app.state.var_dir) as c:
        state=json.loads(c.execute('SELECT state FROM shadow_strategies WHERE id=?',(f['strategy']['id'],)).fetchone()[0]);state['engine_result']['reconciliation']['cash_cents']+=1
        c.execute('UPDATE shadow_strategies SET state=? WHERE id=?',(json.dumps(state),f['strategy']['id']))
    assert client.get('/api/v1/shadow-accounts/'+f['account']['id']+'/health').status_code==409
    assert post(client,'/runtime/resume',{'account_id':f['account']['id'],'reason':'cannot override'}).status_code==409


def set_live_day(f,index,hour=8,minute=0):
    f['clock'][0]=datetime.fromisoformat(f['dates'][index]+'T00:00:00+00:00')+timedelta(hours=hour,minutes=minute)


def prepare_live(client,app,monkeypatch):
    # Register/observe at the first actual synthetic business date. Server time is
    # test controlled; forward credit nevertheless remains zero.
    f=prepare_shadow(client,app,monkeypatch,mode='SYNTHETIC_SHADOW')
    set_live_day(f,62)
    # Existing future-dated observations from preparation are not backdated.
    # Create a distinct current prefix snapshot with server-owned current arrival.
    from apps.api.data import load_rows,get_dataset_manifest
    rows=load_rows(app.state.var_dir,f['data']['id'])
    allowed={'symbol','date','open','high','low','close','volume','available_at','event_time','revision','trade_status','limit_up_price','limit_down_price','price_type','currency','volume_unit','company_action'}
    f['all_rows']=rows;f['allowed']=allowed
    return f


def live_observe(client,app,f,index,*,missing=None,alter=None):
    rows=[{k:v for k,v in r.items() if k in f['allowed']} for r in f['all_rows'] if r['date']<=f['dates'][index]]
    if alter:alter(rows)
    body={'name':'live prefix '+str(index)+str(missing),'source':'owned-prefix-'+str(index)+str(missing),'license':'SELF_AUTHORED','synthetic':True,'reference_version_id':f['config']['reference_version_id'],'rows':rows}
    data=ok(client,'/datasets/import',body)
    return ok(client,'/shadow-observations',{'strategy_version':f['strategy']['id'],'snapshot_id':data['id'],'unavailable_fields':missing or []})


def test_actual_server_day_and_scheduler_duplicate_pause(client,app,monkeypatch):
    f=prepare_live(client,app,monkeypatch);live_observe(client,app,f,62)
    assert post(client,'/shadow-runs',{'strategy_version':f['strategy']['id'],'trade_date':f['dates'][63]}).status_code==409
    ok(client,'/shadow-accounts/'+f['account']['id']+'/schedule',{'enabled':True,'reason':'explicit synthetic schedule'})
    runtime.scheduler_tick(app.state.var_dir)
    runtime.scheduler_tick(app.state.var_dir)
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items']
    assert len(runs)==1 and runs[0]['fence']==1 and runs[0]['status']=='COMPLETED'
    assert runs[0]['actual_decision_at'].startswith(f['dates'][62])
    assert runs[0]['result']['effective_forward_days']==0
    ok(client,'/shadow-accounts/'+f['account']['id']+'/pause',{'reason':'stop scheduled work'})
    set_live_day(f,63);live_observe(client,app,f,63);runtime.scheduler_tick(app.state.var_dir)
    assert len(client.get('/api/v1/daily-runs',params={'strategy_version':f['strategy']['id']}).json()['items'])==1


@pytest.mark.parametrize('late_policy,status',[('SKIP','SKIPPED_LATE'),('DEFER','DEFERRED')])
def test_late_rule_persisted_without_creating_old_decision(client,app,monkeypatch,late_policy,status):
    f=prepare_live(client,app,monkeypatch)
    if late_policy!='DEFER':
        config=copy.deepcopy(f['config']);config['daily_schedule']['late_policy']=late_policy
        f['strategy']=ok(client,'/shadow-strategies',config)
    set_live_day(f,62,hour=11)
    response=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id']});assert response.status_code==200,response.text
    result=response.json();assert result['status']==status and result.get('actual_decision_at') is None
    assert post(client,'/shadow-runs',{'strategy_version':f['strategy']['id']}).json()['id']==result['id']


def test_closed_day_is_explicit_calendar_skip(client,app,monkeypatch):
    f=prepare_shadow(client,app,monkeypatch)
    start=datetime.fromisoformat(f['dates'][62]);closed=next((start+timedelta(days=i)).date().isoformat() for i in range(10) if (start+timedelta(days=i)).weekday()==5)
    response=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id'],'trade_date':closed})
    assert response.status_code==200,response.text
    assert response.json()['status']=='SKIPPED_CLOSED'


def test_unrelated_missing_amount_does_not_block_but_execution_volume_does(client,app,monkeypatch):
    f=prepare_live(client,app,monkeypatch);live_observe(client,app,f,62,missing=['amount'])
    first=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id']});assert first.status_code==200,first.text
    assert first.json()['status']=='COMPLETED'
    set_live_day(f,63);live_observe(client,app,f,63,missing=['volume'])
    second=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id']}).json()
    assert second['status']=='WAITING_FIELDS' and second['missing_fields']==['volume']


def test_oldest_required_quote_not_freshest_controls_staleness(client,app,monkeypatch):
    f=prepare_live(client,app,monkeypatch);set_live_day(f,62,hour=9,minute=30)
    def alter(rows):
        current=[r for r in rows if r['date']==f['dates'][62]]
        current[0]['available_at']=f['dates'][62]+'T07:05:00+00:00'
        for row in current[1:]:row['available_at']=f['dates'][62]+'T09:29:00+00:00'
    live_observe(client,app,f,62,alter=alter)
    result=post(client,'/shadow-runs',{'strategy_version':f['strategy']['id']}).json()
    assert result['status']=='WAITING_DATA' and result['blocked_reason']=='STALE_DATA'
