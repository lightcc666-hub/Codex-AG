import sys,pathlib,json,copy
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import shadow_engine,shadow_runtime as runtime
from apps.api.core import database,digest
from tests.test_shadow_runtime import prepare_shadow,daily
from tests.test_evidence_paper_e2e import prepare_chain,bind_and_publish
from test_cont50_data_continuity import post,ok

@pytest.fixture
def local(tmp_path):
 app=create_app(tmp_path/'runtime')
 with TestClient(app) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner'];yield app,c

def commit_count(app,f,kind):
 with database(app.state.var_dir) as conn:return conn.execute('SELECT count(*) FROM shadow_events WHERE account_id=? AND kind=?',(f['account']['id'],kind)).fetchone()[0]

@pytest.mark.parametrize('value',[0.0,False,'0',None])
def test_strict_zero_result_cannot_commit(local,monkeypatch,value):
 app,c=local;f=prepare_shadow(c,app,monkeypatch);real=shadow_engine.advance_shadow
 def forged(*a,**kw):
  r=real(*a,**kw);r['effective_forward_days']=value;r['state_sha256']=digest({k:v for k,v in r.items() if k!='state_sha256'});return r
 monkeypatch.setattr(shadow_engine,'advance_shadow',forged);response=daily(c,f,62);assert response.status_code==409,response.text;assert commit_count(app,f,'DAILY_RUN_COMMITTED')==0

def test_account_flag_changed_during_compute_blocks_commit(local,monkeypatch):
 app,c=local;f=prepare_shadow(c,app,monkeypatch);real=shadow_engine.advance_shadow
 def changed(*a,**kw):
  r=real(*a,**kw)
  with database(app.state.var_dir) as conn:
   content=runtime.account(conn,f['account']['id'])['content'];content['live_enabled']=True;conn.execute('UPDATE shadow_accounts SET content=? WHERE id=?',(json.dumps(content),f['account']['id']))
  return r
 monkeypatch.setattr(shadow_engine,'advance_shadow',changed);response=daily(c,f,62);assert response.status_code==409,response.text;assert commit_count(app,f,'DAILY_RUN_COMMITTED')==0

def test_recovery_forged_credit_never_replaces_prior_state(local,monkeypatch):
 app,c=local;f=prepare_shadow(c,app,monkeypatch);assert daily(c,f,62).status_code==200
 with database(app.state.var_dir) as conn:before=runtime.strategy(conn,f['strategy']['id'])['state']
 real=shadow_engine.recover_missing_session
 def forged(*a,**kw):
  r=real(*a,**kw);r['effective_forward_days']=1;r['state_sha256']=digest({k:v for k,v in r.items() if k!='state_sha256'});return r
 monkeypatch.setattr(shadow_engine,'recover_missing_session',forged)
 with pytest.raises(HTTPException) as rejected:runtime.recover_gap_day(app.state.var_dir,f['strategy']['id'],f['dates'][63],'TEST','synthetic recovery')
 assert rejected.value.detail['code']=='SHADOW_REAL_CREDIT_FORBIDDEN';assert commit_count(app,f,'GAP_RECOVERY_COMMITTED')==0
 with database(app.state.var_dir) as conn:assert runtime.strategy(conn,f['strategy']['id'])['state']==before

def test_committed_older_public_result_cannot_claim_real_credit(local,monkeypatch):
 app,c=local;f=prepare_shadow(c,app,monkeypatch);first=daily(c,f,62).json();assert daily(c,f,63).status_code==200
 with database(app.state.var_dir) as conn:
  row=conn.execute('SELECT content FROM shadow_daily_runs WHERE id=?',(first['id'],)).fetchone();content=json.loads(row[0]);content['result']['synthetic']=False;content['result']['effective_forward_days']=1;conn.execute('UPDATE shadow_daily_runs SET content=? WHERE id=?',(json.dumps(content),first['id']))
 with database(app.state.var_dir) as conn:
  with pytest.raises(HTTPException):runtime.check_history(conn,f['account']['id'])

def test_source_revoke_restore_during_recovery_blocks_commit(local,monkeypatch):
 app,c=local;p=prepare_chain(c,app,monkeypatch);f=p[0];bind_and_publish(c,app,p);assert daily(c,f,62).status_code==200;real=shadow_engine.recover_missing_session
 def changed(*a,**kw):
  r=real(*a,**kw);rev=ok(post(c,f'/data/source-versions/{p[1]["id"]}/withdraw',{'expected_event_id':None,'reason':'during recovery'}));ok(post(c,f'/data/source-versions/{p[1]["id"]}/restore',{'expected_event_id':rev['id'],'reason':'not restored permission'}));return r
 monkeypatch.setattr(shadow_engine,'recover_missing_session',changed)
 with pytest.raises(HTTPException) as rejected:runtime.recover_gap_day(app.state.var_dir,f['strategy']['id'],f['dates'][63],'TEST','synthetic recovery')
 assert rejected.value.detail['code']=='SOURCE_VERSION_CHANGED';assert commit_count(app,f,'GAP_RECOVERY_COMMITTED')==0

@pytest.mark.parametrize('mutation',['delete','status'])
def test_committed_history_record_cannot_disappear(local,monkeypatch,mutation):
 app,c=local;f=prepare_shadow(c,app,monkeypatch);first=daily(c,f,62).json();assert daily(c,f,63).status_code==200
 with database(app.state.var_dir) as conn:
  if mutation=='delete':conn.execute('DELETE FROM shadow_daily_runs WHERE id=?',(first['id'],))
  else:conn.execute("UPDATE shadow_daily_runs SET status='DEFERRED' WHERE id=?",(first['id'],))
 with database(app.state.var_dir) as conn:
  with pytest.raises(HTTPException) as rejected:runtime.check_history(conn,f['account']['id'])
  assert rejected.value.detail['code']=='SHADOW_DAILY_COMMIT_INTEGRITY'

def test_existing_synthetic_current_day_still_works_without_real_credit(local,monkeypatch):
 from tests.test_shadow_runtime import prepare_live,live_observe
 app,c=local;f=prepare_live(c,app,monkeypatch);live_observe(c,app,f,62);response=daily(c,f,62);assert response.status_code==200,response.text
 value=response.json();assert value['status']=='COMPLETED';assert value['result']['effective_forward_days']==0 and value['result']['synthetic'] is True and value['result']['live_authorized'] is False

def test_admission_dependencies_participate_in_identity(monkeypatch):
 original=pathlib.Path.read_bytes;before=runtime.identity()
 for filename in ['shadow_admission.py','data_continuity.py','raw_inputs.py','raw_normalization.py','data_withdrawals.py']:
  with monkeypatch.context() as patch:
   def changed(path,chosen=filename):return original(path)+(b'\nINDEPENDENT_IDENTITY_PROBE' if path.name==chosen else b'')
   patch.setattr(pathlib.Path,'read_bytes',changed);assert runtime.identity()!=before,filename
