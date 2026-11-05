import sys,pathlib,copy
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import shadow_engine,shadow_runtime
from apps.api.core import database
from apps.api.data import load_rows
import test_evidence_paper_e2e as harness
from tests.test_shadow_runtime import daily

@pytest.fixture
def prepared(tmp_path,monkeypatch):
 app=create_app(tmp_path/'runtime')
 with TestClient(app) as client:
  client.headers['Authorization']='Bearer '+app.state.tokens['owner'];p=harness.prepare_chain(client,app,monkeypatch);yield app,client,p

def test_engine_consumes_exact_published_snapshot_prefix(prepared,monkeypatch):
 app,c,p=prepared;flow,published,snapshot=harness.bind_and_publish(c,app,p);f=p[0];captured=[];original=shadow_engine.advance_shadow
 def observe(*args,**kw):
  captured.append(copy.deepcopy(kw['new_rows']));return original(*args,**kw)
 monkeypatch.setattr(shadow_engine,'advance_shadow',observe)
 response=daily(c,f,62);assert response.status_code==200,response.text;assert len(captured)==1
 expected=[r for r in load_rows(app.state.var_dir,published['dataset_id']) if r['date']<=f['dates'][62]]
 assert captured[0]==expected
 with database(app.state.var_dir) as conn:
  saved=shadow_runtime.strategy(conn,f['strategy']['id'])['state']
 assert saved['accepted_rows']==sorted(expected,key=lambda r:(r['date'],r['symbol']))
 assert max(r['date'] for r in saved['accepted_rows'])==f['dates'][62]
 assert response.json()['snapshot_id']==published['dataset_id']!=f['data']['id']
 assert flow['effective_real_observation_days']==0

def test_unverified_normalized_row_substitution_is_detected(prepared,monkeypatch):
 app,c,p=prepared;original=harness.run_synthetic_flow
 def altered(*args,**kw):
  flow=original(*args,**kw)
  flow['daily_evidence'][0]['market_bindings'][0]['receipt_binding']['normalized_row_sha256']='0'*64
  return flow
 monkeypatch.setattr(harness,'run_synthetic_flow',altered)
 with pytest.raises(AssertionError):harness.bind_and_publish(c,app,p)
 assert c.get('/api/v1/daily-runs',params={'strategy_version':p[0]['strategy']['id']}).json()['items']==[]
