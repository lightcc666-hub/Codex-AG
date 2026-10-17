"""Actual fixed model predictions, API publication, queue and restore integration."""
import copy,uuid
from decimal import Decimal
from datetime import date,timedelta
import pytest
from apps.api.data import demo_payload
from test_reference_data import reference_payload

def post(client,path,body,app=None,role=None):
    headers={'Idempotency-Key':str(uuid.uuid4())}
    if role:headers['Authorization']='Bearer '+app.state.tokens[role]
    return client.post('/api/v1'+path,json=body,headers=headers)
def ok(client,path,body,app=None,role=None):
    r=post(client,path,body,app,role);assert r.status_code<300,r.text;return r.json()

def prepare(client,app):
    from apps.api.models import execute_model
    raw=demo_payload().model_dump(mode='json')
    # Explicit fictional limit prices for software execution tests, not exchange rules.
    for row in raw['rows']:
        row['limit_up_price']=format((Decimal(row['high'])*Decimal('1.2')).quantize(Decimal('.01')),'f')
        row['limit_down_price']=format((Decimal(row['low'])*Decimal('.8')).quantize(Decimal('.01')),'f')
    reference=ok(client,'/data/reference-versions',reference_payload(raw));raw['reference_version_id']=reference['id']
    dataset=ok(client,'/datasets/import',raw);dates=sorted({r['date'] for r in raw['rows']});symbols=sorted({r['symbol'] for r in raw['rows']})
    model=ok(client,'/model-experiments',{'dataset_id':dataset['id']});ok(client,'/model-experiments/'+model['id']+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'portfolio-fixture'},app,'research_worker')['job']
    computed=execute_model(job['payload'],app.state.var_dir)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-fixture','fence':job['fence'],'result':computed},app,'research_worker')
    batch=ok(client,'/model-experiments/'+model['id']+'/predict',{'dataset_id':dataset['id'],'as_of':dates[65]+'T23:59:59+08:00'})
    policy={'id':'fixture-policy','version':1,'strategy_version':'fixed-ridge-equal-v1','top_n':3,'allowed_symbols':symbols,'max_weight':'0.4','cash_buffer':'0.05','max_participation':'0.01','slippage_bps':'5','valid_until':dates[-1]+'T23:59:59+08:00','session_close_time':'15:00','data_cutoff_time':'16:00'}
    account={'id':'fixture-account','version':1,'as_of':batch['decision_time'],'cash_cny':'100000.00','frozen_cash_cny':'0.00','lots':[]}
    rule={'rule_id':'fictional-supplied-v1','symbols':symbols,'board':'MAINBOARD','effective_from':dates[0],'effective_to':(date.fromisoformat(dates[-1])+timedelta(days=1)).isoformat(),'available_at':'2024-01-01T00:00:00+08:00','tplus_sessions':1,'buy_lot_size':100,'sell_lot_size':100,'allow_odd_lot_full_exit':True,'tick_size':'0.01','commission_rate_buy':'0.0003','commission_rate_sell':'0.0003','min_commission_cny_buy':'5.00','min_commission_cny_sell':'5.00','stamp_rate_buy':'0','stamp_rate_sell':'0.0005','transfer_rate_buy':'0','transfer_rate_sell':'0','account_agreement':'合成样例约定；并非真实券商或交易所费率'}
    policy=ok(client,'/portfolio-policies',policy);account=ok(client,'/research-account-snapshots',account);rules=ok(client,'/portfolio-rules',{'id':'fixture-rules','version':1,'provenance':'SYNTHETIC_ASSUMPTION','rules':[rule]})
    body={'prediction_batch_id':batch['batch_id'],'policy_id':policy['id'],'account_snapshot_id':account['id'],'rules_id':rules['id']}
    target=ok(client,'/portfolios/targets',body)
    return target,dataset,dates,body

def claim_run(client,app,target,dates):
    job=ok(client,'/portfolios/targets/'+target['id']+'/runs',{'end_date':dates[70]})
    claimed=ok(client,'/internal/jobs/claim',{'worker_id':'portfolio-runner'},app,'research_worker')['job'];assert claimed['id']==job['id']
    return claimed

def test_fixed_prediction_target_worker_ledger_and_clean_database_restore(client,app,tmp_path):
    from apps.api.portfolio_research import execute_portfolio,read_object
    from apps.api.platform import create_backup,restore_backup
    target,dataset,dates,body=prepare(client,app)
    repeat=ok(client,'/portfolios/targets',body);assert repeat['id']==target['id']
    assert target['content']['inputs']['dataset_id']==dataset['id']
    job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    completed=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker');assert completed['status']=='SUCCEEDED'
    report=client.get('/api/v1/portfolios/targets/'+target['id']+'/report');assert report.status_code==200,report.text
    assert report.json()['content']==result and result['evidence_decision']=='INSUFFICIENT_EVIDENCE'
    assert result['report']['fills'], 'Explicit synthetic limit prices should allow actual simulated fills'
    again=ok(client,'/portfolios/targets/'+target['id']+'/runs',{'end_date':dates[70]});assert again['id']==job['id']
    backup=create_backup(app.state.var_dir);restored=tmp_path/'restore';restore_backup(app.state.var_dir/'backups'/backup['id'],restored)
    assert read_object(restored,target['id'])['content']==target['content']
    assert read_object(restored,report.json()['id'])['content']==result

def test_fabricated_worker_result_rejected_without_report(client,app):
    from apps.api.portfolio_research import execute_portfolio
    target,_,dates,_=prepare(client,app);job=claim_run(client,app,target,dates)
    result=execute_portfolio(job['payload'],app.state.var_dir);result['evidence_decision']='PASS'
    r=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert r.status_code==409 and 'PORTFOLIO_RESULT_MISMATCH' in r.text
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409

def test_withdraw_between_compute_and_publish_preserves_target_but_blocks_report(client,app):
    from apps.api.portfolio_research import execute_portfolio
    target,data,dates,_=prepare(client,app);job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    withdrawn=ok(client,'/data/snapshots/'+data['id']+'/withdraw',{'expected_sha256':data['sha256'],'reason':'合成撤回竞态'})
    assert target['id'] in withdrawn['impact_at_withdrawal']['portfolio_target_ids']
    completed=ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert completed['status']=='FAILED'
    assert client.get('/api/v1/portfolios/targets/'+target['id']).json()['reassessment']['current_eligibility']=='BLOCKED'
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409

@pytest.mark.parametrize('path',['/portfolio-policies','/portfolio-rules','/research-account-snapshots'])
def test_researcher_cannot_rewrite_policy_rule_or_account_inputs(client,app,path):
    assert post(client,path,{},app,'researcher').status_code==403

def test_report_publication_rolls_back_with_job_and_recovery_cannot_resurrect_it(client,app,monkeypatch):
    import sqlite3
    from apps.api import jobs,artifact_publication
    from apps.api.core import database
    from apps.api.portfolio_research import execute_portfolio
    target,_,dates,_=prepare(client,app);job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    original=jobs.event
    def inject(c,jid,action,detail=None):
        if action=='SUCCEEDED':raise sqlite3.OperationalError('synthetic failure after report statements')
        return original(c,jid,action,detail)
    monkeypatch.setattr(jobs,'event',inject)
    r=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    assert r.status_code==503,r.text
    with database(app.state.var_dir) as c:
        assert c.execute("SELECT COUNT(*) FROM portfolio_objects WHERE kind='report'").fetchone()[0]==0
        assert c.execute('SELECT COUNT(*) FROM portfolio_runs').fetchone()[0]==0
    artifact_publication.recover_publications(app.state.var_dir)
    assert client.get('/api/v1/portfolios/targets/'+target['id']+'/report').status_code==409
    assert client.get('/api/v1/jobs/'+job['id']).json()['status']=='RUNNING'
