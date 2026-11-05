import sys,json,base64,uuid
sys.path[:0]=['/workspace/Codex-AG-action-pit','/workspace/Codex-AG-action-pit/tests']
import pytest
from fastapi.testclient import TestClient
from fastapi import HTTPException
from apps.api.main import create_app
from apps.api.core import database,digest
from apps.api import checked_sample_import as target
from test_checked_sample_import import payload
@pytest.fixture
def local(tmp_path):
 a=create_app(tmp_path/'fresh')
 with TestClient(a) as c:
  c.headers['Authorization']='Bearer '+a.state.tokens['owner'];yield a,c

def post(c,b,key=None):return c.post('/api/v1/data/checked-sample-imports',json=b,headers={'Idempotency-Key':key or str(uuid.uuid4())})

def test_same_key_exact_replay_and_conflict(local):
 a,c=local;b=payload();k=str(uuid.uuid4());x=post(c,b,k);assert x.status_code==201,x.text
 assert post(c,b,k).json()==x.json()
 assert post(c,{**b,'name':'different'},k).status_code==409

def test_partial_failure_reuses_original_on_explicit_new_attempt(local,monkeypatch):
 a,c=local;b=payload();real=target.raw_inputs.normalize
 def fail(*a,**kw):raise HTTPException(409,{'code':'INDEPENDENT_INJECTED_NORMALIZE_FAILURE'})
 monkeypatch.setattr(target.raw_inputs,'normalize',fail);r=post(c,b);assert r.status_code==409
 with database(a.state.var_dir) as conn:
  assert conn.execute('select count(*) from raw_files').fetchone()[0]==1
  assert conn.execute('select count(*) from datasets').fetchone()[0]==0
 monkeypatch.setattr(target.raw_inputs,'normalize',real);r=post(c,b);assert r.status_code==201,r.text
 with database(a.state.var_dir) as conn:assert conn.execute('select count(*) from raw_files').fetchone()[0]==1

def test_reference_original_retained(local):
 a,c=local;b=payload();r=post(c,b);assert r.status_code==201,r.text
 ref=base64.b64decode(b['reference_base64']);p=a.state.var_dir/'raw_inputs'/(digest(ref)+'.bin')
 assert p.exists() and p.read_bytes()==ref

@pytest.mark.parametrize('role',['viewer','research_worker','evaluator'])
def test_restricted_roles_cannot_publish(local,role):
 a,c=local;c.headers['Authorization']='Bearer '+a.state.tokens[role]
 assert post(c,payload()).status_code==403

def test_false_research_permission_rejected(local):
 a,c=local;b=payload();b['research_permission']='USER_DECLARED_SAMPLE_CHECK_PERMISSION'
 assert post(c,b).status_code==422

def test_changed_units_cannot_reuse_checked_permission(local):
 from apps.api.shadow_admission import admit_snapshot
 a,c=local;b=payload();first=post(c,b);assert first.status_code==201,first.text;v=first.json()
 normalized=c.post('/api/v1/data/normalization-runs',json={'raw_file_id':v['raw_file_id'],'name':'changed units','reference_version_id':v['reference_version_id'],'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'}},headers={'Idempotency-Key':str(uuid.uuid4())})
 assert normalized.status_code==201,normalized.text
 with pytest.raises(HTTPException):admit_snapshot(a.state.var_dir,normalized.json()['dataset_id'])

def test_retained_reference_loss_blocks_admission(local):
 from apps.api.shadow_admission import admit_snapshot
 a,c=local;b=payload();r=post(c,b);assert r.status_code==201
 (a.state.var_dir/'raw_inputs'/(b['declaration']['reference_sha256']+'.bin')).unlink()
 with pytest.raises(HTTPException) as e:admit_snapshot(a.state.var_dir,r.json()['dataset_id'])
 assert e.value.status_code==409

def test_permission_expiry_blocks_admission(local,monkeypatch):
 from apps.api.shadow_admission import admit_snapshot
 from datetime import datetime,timezone
 a,c=local;b=payload();r=post(c,b);assert r.status_code==201
 class Later(datetime):
  @classmethod
  def now(cls,tz=None):return datetime(2100,1,1,tzinfo=timezone.utc)
 monkeypatch.setattr(target.inspection,'datetime',Later)
 with pytest.raises(HTTPException):admit_snapshot(a.state.var_dir,r.json()['dataset_id'])

def test_other_reference_cannot_reuse_checked_permission(local):
 from apps.api.shadow_admission import admit_snapshot
 a,c=local;b=payload();r=post(c,b);assert r.status_code==201;v=r.json()
 ref=json.loads(base64.b64decode(b['reference_base64']));ref['license']='different synthetic reference declaration'
 changed=c.post('/api/v1/data/reference-versions',json=ref,headers={'Idempotency-Key':str(uuid.uuid4())});assert changed.status_code==201,changed.text
 normalized=c.post('/api/v1/data/normalization-runs',json={'raw_file_id':v['raw_file_id'],'name':'changed reference','reference_version_id':changed.json()['id'],'units':b['declaration']['units']},headers={'Idempotency-Key':str(uuid.uuid4())})
 assert normalized.status_code==201,normalized.text
 with pytest.raises(HTTPException):admit_snapshot(a.state.var_dir,normalized.json()['dataset_id'])
