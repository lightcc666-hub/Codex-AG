import sys,json,uuid
from concurrent.futures import ThreadPoolExecutor
sys.path[:0]=['/workspace/Codex-AG-action-pit','/workspace/Codex-AG-action-pit/tests']
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.core import database
from apps.api.shadow_admission import admit_snapshot
from test_checked_sample_import import payload
@pytest.fixture
def local(tmp_path):
 app=create_app(tmp_path/'fresh')
 with TestClient(app) as client:
  client.headers['Authorization']='Bearer '+app.state.tokens['owner'];yield app,client

def post(client,body,key=None,token=None):
 h={'Idempotency-Key':key or str(uuid.uuid4())}
 if token:h['Authorization']='Bearer '+token
 return client.post('/api/v1/data/checked-sample-imports',json=body,headers=h)

def test_concurrent_same_key_exactly_one_publication(local):
 app,c=local;b=payload();key=str(uuid.uuid4())
 with ThreadPoolExecutor(2) as pool:r=list(pool.map(lambda _:post(c,b,key),range(2)))
 assert [x.status_code for x in r]==[201,201]
 assert r[0].json()==r[1].json()
 with database(app.state.var_dir) as db:
  assert db.execute('select count(*) from normalization_runs').fetchone()[0]==1
  assert db.execute('select count(*) from datasets').fetchone()[0]==1

def test_pathlike_source_and_name_are_metadata_only(local):
 app,c=local;b=payload();b['name']='../../outside';b['declaration']['source_id']='../../outside'
 r=post(c,b);assert r.status_code==201,r.text
 assert not (app.state.var_dir.parent/'outside').exists()
 assert all(p.name.endswith('.bin') and len(p.stem)==64 for p in (app.state.var_dir/'raw_inputs').iterdir())

def test_invalid_base64_does_not_echo_secret(local):
 app,c=local;b=payload();b['sample_base64']='INDEPENDENT_SECRET_DO_NOT_ECHO!'
 r=post(c,b);assert r.status_code==422
 assert 'INDEPENDENT_SECRET_DO_NOT_ECHO' not in r.text

def test_role_scope_is_shared_not_user_tenant(local):
 app,c=local;b=payload();key=str(uuid.uuid4());owner=post(c,b,key);assert owner.status_code==201
 researcher=post(c,b,key,app.state.tokens['researcher']);assert researcher.status_code==201
 assert owner.json()['dataset_id']==researcher.json()['dataset_id']
 account=c.post('/api/v1/shadow-accounts',json={'name':'synthetic account','mode':'BACKFILL','initial_cash':'10000'},headers={'Idempotency-Key':str(uuid.uuid4())});assert account.status_code==201
 viewed=c.get('/api/v1/shadow-accounts',headers={'Authorization':'Bearer '+app.state.tokens['viewer']});assert viewed.status_code==200
 assert account.json()['id'] in [x['id'] for x in viewed.json()['items']]
 denied=c.post('/api/v1/shadow-accounts',json={'name':'not allowed','mode':'BACKFILL','initial_cash':'10000'},headers={'Idempotency-Key':str(uuid.uuid4()),'Authorization':'Bearer '+app.state.tokens['researcher']});assert denied.status_code==403

def test_successful_import_evidence_fits_own_admission_limit(local):
 app,c=local;b=payload();b['declaration']['valid_until']='2099-01-01T00:00:00.'+'0'*2200000+'Z'
 r=post(c,b)
 assert r.status_code in (201,413,422),r.text
 if r.status_code==201:assert admit_snapshot(app.state.var_dir,r.json()['dataset_id'])['synthetic'] is True

def test_concurrent_same_key_different_bodies_conflict(local):
 app,c=local;b=payload();key=str(uuid.uuid4())
 with ThreadPoolExecutor(2) as pool:r=list(pool.map(lambda name:post(c,{**b,'name':name},key),['a','b']))
 assert sorted(x.status_code for x in r)==[201,409]
 with database(app.state.var_dir) as db:assert db.execute('select count(*) from datasets').fetchone()[0]==1
