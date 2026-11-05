import sys,pathlib,copy,json
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.paper_recovery_bundle import export_bundle,replay_bundle
from apps.api.core import digest,database
from test_paper_recovery_bundle import prepare

@pytest.fixture
def prepared(tmp_path,monkeypatch):
 app=create_app(tmp_path/'runtime')
 with TestClient(app) as client:
  client.headers['Authorization']='Bearer '+app.state.tokens['owner'];f=prepare(client,app,monkeypatch);packet=export_bundle(app.state.var_dir,f['strategy']['id']);yield app,f,packet

def rehash_replay(packet):
 packet['bundle_sha256']=digest(packet['bundle']);return replay_bundle(packet,expected_sha256=packet['bundle_sha256'])

def test_honest_replay_and_original_anchor_rejects_edit(prepared):
 app,f,p=prepared;r=replay_bundle(p,expected_sha256=p['bundle_sha256']);assert r['status']=='EXACT';assert len(r['verified_steps'])==4;assert not r['resume_authorized'];assert not r['live_permission'];assert r['effective_real_observation_days']==0
 old=p['bundle_sha256'];p['bundle']['steps'][-1]['expected']['account_state']['cash_cents']+=1;p['bundle_sha256']=digest(p['bundle'])
 with pytest.raises(ValueError,match='EXTERNAL_ANCHOR_MISMATCH'):replay_bundle(p,expected_sha256=old)

def test_duplicate_run_identifiers_rejected(prepared):
 app,f,p=prepared;p['bundle']['steps'][1]['run_id']=p['bundle']['steps'][0]['run_id']
 with pytest.raises(ValueError):rehash_replay(p)

def test_account_identifier_bound_to_frozen_account(prepared):
 app,f,p=prepared;p['bundle']['account_id']='another-account'
 with pytest.raises(ValueError):rehash_replay(p)

def test_export_rejects_omitted_committed_day(prepared):
 app,f,p=prepared
 with database(app.state.var_dir) as c:
  row=c.execute('SELECT id FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date LIMIT 1',(f['strategy']['id'],)).fetchone()
  c.execute("UPDATE shadow_daily_runs SET status='DEFERRED' WHERE id=?",(row['id'],))
 with pytest.raises(ValueError):export_bundle(app.state.var_dir,f['strategy']['id'])

def test_export_rejects_deleted_committed_day(prepared):
 app,f,p=prepared
 with database(app.state.var_dir) as c:
  row=c.execute('SELECT id FROM shadow_daily_runs WHERE strategy_id=? ORDER BY trade_date LIMIT 1',(f['strategy']['id'],)).fetchone();c.execute('DELETE FROM shadow_daily_runs WHERE id=?',(row['id'],))
 with pytest.raises(ValueError):export_bundle(app.state.var_dir,f['strategy']['id'])

@pytest.mark.parametrize('field',['canonical_ledger','canonical_fills','valuation_checkpoints','risk_observations'])
def test_rehashed_economic_sequences_cannot_be_removed(prepared,field):
 app,f,p=prepared
 p['bundle']['steps'][-1]['expected'][field].append({'forged_entry': True})
 with pytest.raises(ValueError,match='PAPER_NUMERICAL_REPLAY_MISMATCH'):rehash_replay(p)

def test_new_process_replay_without_database_credentials(prepared,tmp_path):
 import subprocess,os
 app,f,p=prepared;work=tmp_path/'empty';work.mkdir();source=tmp_path/'bundle.json';source.write_text(json.dumps(p));target=tmp_path/'result.json'
 env={k:v for k,v in os.environ.items() if not k.startswith('ASHARE_')};env['ASHARE_VAR_DIR']=str(tmp_path/'must-not-create')
 cmd=[sys.executable,str(ROOT/'scripts/paper-recovery-bundle.py'),'replay','--input',str(source),'--expected-sha256',p['bundle_sha256'],'--output',str(target)]
 result=subprocess.run(cmd,cwd=work,env=env,capture_output=True,text=True,timeout=30);assert result.returncode==0,result.stdout+result.stderr
 assert not (tmp_path/'must-not-create').exists() and not list(work.iterdir());assert not json.loads(target.read_text())['database_restored']
 old=target.read_bytes();result=subprocess.run(cmd,cwd=work,env=env,capture_output=True,text=True,timeout=30);assert result.returncode==2 and target.read_bytes()==old
