import sys,pathlib,copy,datetime
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.synthetic_evidence_flow import run_synthetic_flow
from apps.api.shadow_action_readiness import version_sha256
from test_synthetic_evidence_flow import scenario,execute
from test_cont50_data_continuity import post,ok

@pytest.fixture
def prepared(tmp_path):
 app=create_app(tmp_path/'runtime')
 with TestClient(app) as client:
  client.headers['Authorization']='Bearer '+app.state.tokens['owner'];yield app,client,scenario(client)

def test_historical_receipts_not_forward(prepared):
 app,c,s=prepared;before=copy.deepcopy(s);r=execute(app,s);assert r['flow_completed'],r;assert r['window']['hypothetical_qualifying_days']==0;assert s==before
 assert all('MARKET_EVIDENCE_AFTER_DECISION' in d['errors'] for d in r['daily_evidence'])

def test_action_available_after_asof_never_selected_for_future_decision(prepared):
 app,c,s=prepared;cutoff=datetime.datetime.fromisoformat(s[3]);future=(cutoff+datetime.timedelta(hours=3)).isoformat()
 prior=s[-2]['versions'][0];rev={**prior,'revision':2,'previous_sha256':version_sha256(prior),'status':'CANCELLED','available_at':(cutoff+datetime.timedelta(hours=1)).isoformat(),'received_at':(cutoff+datetime.timedelta(hours=2)).isoformat()};s[-2]['versions'].append(rev)
 for row in s[-1]['records']:row.update(decision_at=future,recorded_at=future,finalized_at=future)
 r=execute(app,s);assert not r['flow_completed'];assert r['daily_evidence']==[] and r['window'] is None

def test_datetime_overflow_fails_closed(prepared):
 app,c,s=prepared;s[-1]['records'][0]['decision_at']='9999-12-31T23:59:59-12:00';r=execute(app,s);assert not r['flow_completed'] and r['window'] is None

def test_source_restore_cannot_reactivate_existing_receipts(prepared):
 app,c,s=prepared;source=s[0];rev=ok(post(c,f'/data/source-versions/{source["id"]}/withdraw',{'expected_event_id':None,'reason':'review'}));ok(post(c,f'/data/source-versions/{source["id"]}/restore',{'expected_event_id':rev['id'],'reason':'review'}));r=execute(app,s);assert not r['flow_completed'] and r['window'] is None

def test_caller_fake_receipt_and_real_flags_not_credited(prepared):
 app,c,s=prepared
 for row in s[-1]['records']:row.update(receipt_sha256='f'*64,received_at=row['business_date']+'T15:00:00+08:00')
 r=execute(app,s);assert r['flow_completed'];assert r['window']['hypothetical_qualifying_days']==0
 s[-1]['records'][0]['synthetic']=False;r=execute(app,s);assert not r['flow_completed']

def test_cancellation_revision_uses_each_decision(prepared):
 app,c,s=prepared;prior=s[-2]['versions'][0];when=s[-1]['records'][1]['decision_at'];s[-2]['versions'].append({**prior,'revision':2,'previous_sha256':version_sha256(prior),'status':'CANCELLED','available_at':when,'received_at':when})
 r=execute(app,s);assert r['flow_completed'];assert [d['action_selection']['selected_versions'][0]['revision'] for d in r['daily_evidence']]==[1,2,2]

def test_published_input_rejected(prepared):
 app,c,s=prepared;ok(post(c,f'/data/paged-runs/{s[1]["id"]}/publish'));r=execute(app,s);assert not r['flow_completed'] and r['daily_evidence']==[]

@pytest.mark.parametrize('case',['missing','valid','extra_open'])
def test_universe_exchange_cannot_be_missing_from_window_calendar(tmp_path,case):
 from zoneinfo import ZoneInfo
 from test_shadow_receipt_readiness import prepared as ingest
 from test_shadow_window_readiness import fixture as window_fixture
 from test_shadow_action_readiness import fixture as action_fixture
 from apps.api.data import aware
 app=create_app(tmp_path/'scope-runtime')
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  today=datetime.datetime.now(ZoneInfo('Asia/Shanghai')).date().isoformat()
  def mutate(rows):
   row=rows[0];row['date']=today;row['available_at']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=5)).isoformat();row['event_time']=(datetime.datetime.now(datetime.timezone.utc)-datetime.timedelta(seconds=10)).isoformat();rows[:]=[row]
  source,run,receipt,cutoff,_=ingest(c,mutate=mutate)
  symbol='SH.600000';frozen=(datetime.date.fromisoformat(today)-datetime.timedelta(days=1)).isoformat()+'T12:00:00+08:00'
  exchanges=['SZ'] if case=='missing' else ['SH'] if case=='valid' else ['SH','SZ']
  w=window_fixture(1);w['protocol'].update(start_date=today,frozen_at=frozen,exchanges=exchanges)
  w['calendar'].update(coverage_start=today,coverage_end=today,sessions=[{'exchange':ex,'date':today,'is_open':not(case=='extra_open' and ex=='SH'),'available_at':frozen} for ex in exchanges])
  r=w['records'][0];r.update(business_date=today,received_at=cutoff,recorded_at=cutoff,decision_at=cutoff,finalized_at=cutoff)
  a=action_fixture();a['symbols']=['SH600000'];a['versions'][0].update(symbol='SH600000',effective_date=today,available_at=frozen,received_at=frozen)
  result=run_synthetic_flow(app.state.var_dir,run['id'],symbols=[symbol],actions=a,window=w,as_of=cutoff)
  if case=='valid':
   assert result['flow_completed'] and result['window']['hypothetical_qualifying_days']==1,result
   assert result['effective_real_observation_days']==0 and result['effective_day_increment']==0 and not result['live_permission']
  else:
   assert not result['flow_completed'] or result['window']['hypothetical_qualifying_days']==0, result

def test_cli_cold_process_and_exclusive_output(prepared,tmp_path):
 import subprocess,os,json,stat
 app,c,s=prepared;source=tmp_path/'input.json';target=tmp_path/'result.json';empty=tmp_path/'empty';empty.mkdir()
 source.write_text(json.dumps({'run_id':s[1]['id'],'symbols':[s[4]],'actions':s[-2],'window':s[-1],'as_of':s[3]}))
 env={k:v for k,v in os.environ.items() if not k.startswith('ASHARE_')};env['ASHARE_VAR_DIR']=str(tmp_path/'must-not-create')
 cmd=[sys.executable,str(ROOT/'scripts/synthetic-evidence-flow.py'),'--var-dir',str(app.state.var_dir),'--input',str(source),'--output',str(target)]
 result=subprocess.run(cmd,cwd=empty,env=env,capture_output=True,text=True,timeout=20);assert result.returncode==0,result.stdout+result.stderr
 value=json.loads(target.read_text());assert value['flow_completed'] and value['window']['hypothetical_qualifying_days']==0;assert stat.S_IMODE(target.stat().st_mode)==0o600;assert not (tmp_path/'must-not-create').exists();assert not list(empty.iterdir());assert all(token not in target.read_text()+result.stdout+result.stderr for token in app.state.tokens.values())
 before=target.read_bytes();result=subprocess.run(cmd,cwd=empty,env=env,capture_output=True,text=True,timeout=20);assert result.returncode==2 and target.read_bytes()==before

def test_cli_ambiguous_json_no_store_initialization(tmp_path):
 import subprocess,os
 source=tmp_path/'bad.json';source.write_text('{"run_id":"a","run_id":"b"}');target=tmp_path/'output.json';store=tmp_path/'no-store'
 result=subprocess.run([sys.executable,str(ROOT/'scripts/synthetic-evidence-flow.py'),'--var-dir',str(store),'--input',str(source),'--output',str(target)],cwd=tmp_path,capture_output=True,text=True,timeout=20)
 assert result.returncode==2 and not target.exists() and not store.exists()
