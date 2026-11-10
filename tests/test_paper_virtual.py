"""Actual isolated APIs, self-authored rows, injected clocks; never a provider."""
import copy
from datetime import date, timedelta
import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
import uuid

import pytest

from apps.api import paper_forward as paper, paper_virtual as virtual, data_continuity as paging
from apps.api.core import database
from test_cont50_data_continuity import post, ok, plan_run, accept_all
from test_portfolio_engine import fixture


def setup(client, monkeypatch, *, synthetic=True, suspension=False, rule_end='2025-01-11'):
    _, _, _, bars, reference, rules = fixture('10010.00', ['SH.600000','SZ.000001'], ['10.00','10.00'])
    for d in ('2025-01-09','2025-01-10'):
        for row in [r for r in bars if r['date']=='2025-01-07']:
            bars.append({**row,'date':d,'available_at':d+'T15:05:00+08:00'})
        for e in ('SH','SZ'):
            reference['calendar'].append({'exchange':e,'date':d,'is_open':True,'available_at':'2025-01-01T00:00:00+08:00','reason':'self-authored'})
    reference['coverage_end']='2025-01-10'; rules['rules'][0]['effective_to']=rule_end
    if suspension:
        initial = reference['instruments'][0]['status_history'][0]
        reference['instruments'][0]['status_history']=[{**initial,'effective_to':'2025-01-08'},
            {**initial,'effective_from':'2025-01-08','effective_to':'2025-01-09','status':'SUSPENDED'},
            {**initial,'effective_from':'2025-01-09','effective_to':None}]
    if not synthetic:
        reference.update(synthetic=False,provenance='manual_declaration');rules['provenance']='USER_DECLARED_UNVERIFIED'
    for row in bars:
        row.update(amount=str(int(float(row['close']))*row['volume']),price_type='raw')
    monkeypatch.setattr(paging,'now',lambda:'2025-01-06T18:01:00+08:00')
    monkeypatch.setattr(paper,'clock',lambda:'2025-01-06T18:01:00+08:00')
    # All self-authored input registrations belong to this test clock, too.
    # Do not turn a 2026 real registration into purported 2025 PIT evidence.
    from apps.api import reference_data, portfolio_research
    monkeypatch.setattr(reference_data,'now',lambda:'2025-01-06T18:01:00+08:00')
    monkeypatch.setattr(portfolio_research,'now',lambda:'2025-01-06T18:01:00+08:00')
    ref=ok(post(client,'/data/reference-versions',reference))
    source=ok(post(client,'/data/source-versions',{'source_id':'paper-ledger-test','version':str(uuid.uuid4()),
        'mode':'SYNTHETIC_PAGED' if synthetic else 'MANUAL_FILE','source':'self-authored-no-provider',
        'license':'synthetic-engineering-only','synthetic':synthetic,'reference_version_id':ref['id'],
        'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'},'expires_at':'2099-01-01T00:00:00Z',
        'license_evidence':{'title':'自制测试材料','source_reference':'fixture://no-real-provider',
            'declared_holder':'self-authored-test','declared_uses':'engineering-test-only','text':'No real provider rights asserted.',
            'retention_assertion':'USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW'}}))
    warmup=[r for r in bars if r['date']<='2025-01-06']
    run, content, _=plan_run(client,source,[warmup],scope_id='warmup');accept_all(client,run,content)
    snap=ok(post(client,f'/data/paged-runs/{run["id"]}/publish'))
    rule=ok(post(client,'/portfolio-rules',rules))
    plan=ok(post(client,'/paper-forward-plans',{'name':'自制逐日虚拟资金测试','source_version_id':source['id'],
        'warmup_dataset_id':snap['dataset_id'],'rules_id':rule['id'],'symbols':['SH.600000','SZ.000001'],
        'initial_cash':'10010.00','planned_start_date':'2025-01-07','cash_buffer':'0','max_participation':'1','slippage_bps':'0'}))['plan']
    return plan,source,bars


def session(client, plan):
    return post(client,f'/paper-forward-plans/{plan["id"]}/simulations',{
        'assertion':'SELF_AUTHORED_SYNTHETIC_VIRTUAL_FUNDS_ONLY','end_date':'2025-01-10'})


def day_input(client, monkeypatch, source, bars, day, *, volume=None, action=None, missing=False, late=False, suspend=False):
    monkeypatch.setattr(paging,'now',lambda:day+('T18:02:00+08:00' if late else 'T15:06:00+08:00'))
    monkeypatch.setattr(paper,'clock',lambda:day+'T18:03:00+08:00')
    rows=copy.deepcopy([r for r in bars if r['date']==day])
    if missing:rows=rows[:1]
    for row in rows:
        if volume is not None:row['volume']=volume;row['amount']=str(volume*10)
        if action:row['company_action']=action
        if suspend and row['symbol']=='SH.600000':row.update(trade_status='SUSPENDED',volume=0,amount='0')
    run, contents, _=plan_run(client,source,[rows],scope_id='day-'+str(uuid.uuid4()))
    accept_all(client,run,contents)
    ok(post(client,f'/data/paged-runs/{run["id"]}/publish'))
    return {'run_id':run['id'],'business_date':day,'purpose':'DAILY_REVIEW','expected_previous_id':None}


def advance(client, plan, s, body, key=None):
    return post(client,f'/paper-forward-plans/{plan["id"]}/simulations/{s["id"]}/days',body,key)


def read(client, plan, s):
    response=client.get(f'/api/v1/paper-forward-plans/{plan["id"]}/simulations/{s["id"]}')
    assert response.status_code==200,response.text
    return response.json()


def test_cross_day_partial_minimum_fee_tplus_costs_and_stable_prefix(client, monkeypatch):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan));previous=None;out=[]
    for day,volume in [('2025-01-07',100000),('2025-01-08',300),('2025-01-09',200),('2025-01-10',100000)]:
        body=day_input(client,monkeypatch,source,bars,day,volume=volume);body['expected_previous_id']=previous
        result=ok(advance(client,plan,s,body));out.append(result['content']);previous=result['id']
        assert result['content']['effective_forward_days']==0
    assert out[0]['report']['fills']==[] and out[0]['reconciliation']['cash_cents']==1001000
    assert [x['quantity'] for x in out[1]['report']['fills']]==[300,300]
    assert [x['fee_cny'] for x in out[2]['report']['fills']]==['5.00','5.00','0.00','0.00']
    assert [o['remaining_quantity'] for o in out[1]['report']['orders']]==[200,200]
    assert [o['remaining_quantity'] for o in out[2]['report']['orders']]==[0,0]
    assert [p['sellable_qty'] for p in out[1]['report']['nav'][-1]['positions']]==[0,0]
    assert [p['sellable_qty'] for p in out[2]['report']['nav'][-1]['positions']]==[300,300]
    assert [p['sellable_qty'] for p in out[3]['report']['nav'][-1]['positions']]==[500,500]
    assert [l['reference_cost_cny'] for l in out[2]['report']['account_lots']]==['3005.00','3005.00','2000.00','2000.00']
    assert out[-1]['report']['metrics']['final_nav_cny']=='10000.00'
    assert out[-1]['reconciliation']=={'status':'EXACT_CENTS_AND_SHARES','cash_cents':0,'quantities':{'SH.600000':500,'SZ.000001':500},'nav_cents':1000000}
    assert out[0]['economic_target']==out[3]['economic_target']
    assert out[0]['report']['ledger']==out[3]['report']['ledger'][:1]
    assert [o['order_id'] for o in out[0]['report']['orders']]==[o['order_id'] for o in out[3]['report']['orders']]
    assert len(read(client,plan,s)['days'])==4
    assert client.get('/api/v1/accounts/'+s['id']).status_code==404
    assert post(client,'/accounts/'+s['id']+'/orders',{'symbol':'SH.600000','side':'BUY','quantity':100,'price':'10.00','trade_date':'2025-01-08'}).status_code==404


@pytest.mark.parametrize('case', ['missing','late','unknown_action'])
def test_bad_next_day_never_mutates_committed_head(client, monkeypatch, case):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan))
    first=ok(advance(client,plan,s,day_input(client,monkeypatch,source,bars,'2025-01-07')))
    body=day_input(client,monkeypatch,source,bars,'2025-01-08',missing=case=='missing',late=case=='late',action='UNKNOWN' if case=='unknown_action' else None)
    body['expected_previous_id']=first['id']
    response=advance(client,plan,s,body)
    assert response.status_code==409 and 'PAPER_VIRTUAL_DAILY_BLOCKED' in response.text
    assert read(client,plan,s)['latest']['id']==first['id']
    skipped=day_input(client,monkeypatch,source,bars,'2025-01-09');skipped['expected_previous_id']=first['id']
    assert 'PAPER_VIRTUAL_MISSING_OR_OUT_OF_ORDER_DAY' in advance(client,plan,s,skipped).text


def test_suspension_blocks_fill_without_guessing_tradability(client,monkeypatch):
    plan,source,bars=setup(client,monkeypatch,suspension=True);s=ok(session(client,plan))
    first=ok(advance(client,plan,s,day_input(client,monkeypatch,source,bars,'2025-01-07')))
    body=day_input(client,monkeypatch,source,bars,'2025-01-08',suspend=True);body['expected_previous_id']=first['id']
    result=ok(advance(client,plan,s,body))['content']['report']
    assert len(result['fills'])==1 and result['fills'][0]['symbol']=='SZ.000001'
    assert result['orders'][0]['blocks'][0]['reason_code']=='SUSPENDED_OR_UNAVAILABLE'


def test_same_day_concurrency_duplicate_conflict_and_withdrawal(client,monkeypatch):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan));body=day_input(client,monkeypatch,source,bars,'2025-01-07')
    with ThreadPoolExecutor(max_workers=2) as pool:
        values=list(pool.map(lambda _:ok(advance(client,plan,s,body)),range(2)))
    assert values[0]['id']==values[1]['id'] and len(read(client,plan,s)['days'])==1
    assert sum(bool(x.get('duplicate')) for x in values)==1
    changed={**body,'expected_previous_id':'wrong'}
    assert 'PAPER_VIRTUAL_DAY_CONFLICT' in advance(client,plan,s,changed).text
    ok(post(client,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'self-authored test'}))
    assert advance(client,plan,s,body).status_code==409
    assert len(read(client,plan,s)['days'])==1  # Read is history, not a new authorization.


def test_no_network_required_and_real_materials_rejected(client,monkeypatch):
    plan,source,bars=setup(client,monkeypatch,synthetic=False)
    assert session(client,plan).status_code==403


def test_missing_future_fee_rule_blocks_session_creation(client,app,monkeypatch):
    plan,_,_=setup(client,monkeypatch,rule_end='2025-01-10')
    response=session(client,plan)
    assert response.status_code==422 and 'RULE_COVERAGE_MISSING' in response.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM paper_virtual_records').fetchone()[0]==0


def test_isolated_network_unavailable_does_not_send_any_order(client,monkeypatch):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan));body=day_input(client,monkeypatch,source,bars,'2025-01-07')
    attempts=[]
    def denied(*a,**kw):attempts.append(True);raise OSError('synthetic disconnected network')
    monkeypatch.setattr(socket,'create_connection',denied);monkeypatch.setattr(socket.socket,'connect',denied)
    result=ok(advance(client,plan,s,body))
    assert attempts==[] and result['broker_calls']==0 and not result['live_enabled']


def test_transaction_failure_unknown_response_and_shared_quota(client,monkeypatch):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan));body=day_input(client,monkeypatch,source,bars,'2025-01-07')
    with monkeypatch.context() as m:
        def crash(stage):
            if stage=='before_commit':raise RuntimeError('self-authored transaction fault')
        m.setattr(virtual,'_fault',crash)
        assert advance(client,plan,s,body).status_code==500
    assert read(client,plan,s)['days']==[]
    with monkeypatch.context() as m:
        def lost(stage):
            if stage=='after_commit':raise RuntimeError('self-authored lost response')
        m.setattr(virtual,'_fault',lost)
        assert advance(client,plan,s,body).status_code==500
    committed=read(client,plan,s)['latest'];assert ok(advance(client,plan,s,body))['id']==committed['id']
    nextday=day_input(client,monkeypatch,source,bars,'2025-01-08');nextday['expected_previous_id']=committed['id']
    monkeypatch.setattr(paper,'MAX_RECORDS',4)  # plan + check + session + first day
    response=advance(client,plan,s,nextday)
    assert response.status_code==409 and 'PAPER_PREPARATION_CAPACITY' in response.text
    assert read(client,plan,s)['latest']['id']==committed['id']
    assert post(client,f'/paper-forward-plans/{plan["id"]}/checks').status_code==409


def child(var,plan,s,body,stage=None,key=None):
    script='''
import json,os,sys
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import paper_forward as paper,paper_virtual as virtual
x=json.load(sys.stdin);paper.clock=lambda:x['body']['business_date']+'T18:03:00+08:00'
if x['stage']:
 def fault(stage):
  if stage==x['stage']:os._exit(72 if stage=='before_commit' else 73)
 virtual._fault=fault
app=create_app(x['var'])
with TestClient(app) as c:
 c.headers['Authorization']='Bearer '+app.state.tokens['owner']
 r=c.post('/api/v1/paper-forward-plans/'+x['plan']+'/simulations/'+x['session']+'/days',json=x['body'],headers={'Idempotency-Key':x['key']})
 print(json.dumps({'status':r.status_code,'id':r.json().get('id'),'error':r.json().get('error',{}).get('code')}))
'''
    env={**os.environ,'ASHARE_VAR_DIR':str(var),'PYTHONDONTWRITEBYTECODE':'1'}
    return subprocess.run([sys.executable,'-B','-c',script],input=json.dumps({'var':str(var),'plan':plan['id'],
        'session':s['id'],'body':body,'stage':stage,'key':key or str(uuid.uuid4())}),text=True,capture_output=True,env=env,timeout=25)


def test_actual_process_exit_before_after_commit_and_next_process_day(client,app,monkeypatch):
    plan,source,bars=setup(client,monkeypatch);s=ok(session(client,plan));first=day_input(client,monkeypatch,source,bars,'2025-01-07')
    before_key=str(uuid.uuid4());after_key=str(uuid.uuid4())
    before=child(app.state.var_dir,plan,s,first,'before_commit',before_key);assert before.returncode==72,before.stderr
    assert read(client,plan,s)['days']==[]
    # If a same-key retry incorrectly runs compute, this process would exit 72.
    unknown_before=child(app.state.var_dir,plan,s,first,'before_commit',before_key)
    assert unknown_before.returncode==0,unknown_before.stderr
    assert json.loads(unknown_before.stdout)=={'status':409,'id':None,'error':'REQUEST_OUTCOME_UNKNOWN'}
    assert read(client,plan,s)['days']==[]
    assert client.get('/api/v1/request-status/'+before_key).json()['state']=='OUTCOME_UNKNOWN'
    after=child(app.state.var_dir,plan,s,first,'after_commit',after_key);assert after.returncode==73,after.stderr
    committed=read(client,plan,s)['latest'];assert committed and len(read(client,plan,s)['days'])==1
    unknown_after=child(app.state.var_dir,plan,s,first,'before_commit',after_key)
    assert unknown_after.returncode==0,unknown_after.stderr
    assert json.loads(unknown_after.stdout)=={'status':409,'id':None,'error':'REQUEST_OUTCOME_UNKNOWN'}
    assert read(client,plan,s)['latest']['id']==committed['id']
    assert client.get('/api/v1/request-status/'+after_key).json()['state']=='OUTCOME_UNKNOWN'
    replay=child(app.state.var_dir,plan,s,first);assert replay.returncode==0,replay.stderr
    assert json.loads(replay.stdout)['id']==committed['id']
    second=day_input(client,monkeypatch,source,bars,'2025-01-08');second['expected_previous_id']=committed['id']
    restarted=child(app.state.var_dir,plan,s,second);assert restarted.returncode==0,restarted.stderr
    assert json.loads(restarted.stdout)['status']==201,restarted.stdout
    report=read(client,plan,s)
    assert len(report['days'])==2 and len(report['latest']['content']['report']['fills'])==2
