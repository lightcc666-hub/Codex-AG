import sys,pathlib,datetime,copy
ROOT=pathlib.Path('/workspace/Codex-AG-action-pit');sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import shadow_receipt_readiness as bridge, data_continuity as paging, raw_normalization
from test_cont50_data_continuity import setup_source,plan_run,accept_all,post,ok

@pytest.fixture
def ready(tmp_path):
 app=create_app(tmp_path/'runtime')
 with TestClient(app) as client:
  client.headers['Authorization']='Bearer '+app.state.tokens['owner']
  source,rows=setup_source(client);run,contents,_=plan_run(client,source,[[row] for row in rows]);receipts=accept_all(client,run,contents)
  yield app,client,source,run,receipts

def inspect(app,run,at=None):
 r=bridge.inspect_synthetic_receipts(app.state.var_dir,run['id'],decision_at=at or (datetime.datetime.now(datetime.timezone.utc)+datetime.timedelta(seconds=2)).isoformat())
 assert r['effective_day_increment']==0 and not r['live_permission'] and r['real_shadow_start']=='BLOCKED'
 return r

def test_historical_raw_availability_does_not_backdate_receipt(ready):
 app,c,s,run,receipts=ready;r=inspect(app,run);assert r['binding_checks_passed'],r;assert len(r['row_bindings'])==3
 for b in r['row_bindings']:
  assert datetime.datetime.fromisoformat(b['effective_available_at'])>=datetime.datetime.fromisoformat(b['server_received_at'])
 assert not inspect(app,run,'2024-01-01T00:00:00+00:00')['binding_checks_passed']

def test_published_never_normalizes(ready,monkeypatch):
 app,c,s,run,_=ready;ok(post(c,f'/data/paged-runs/{run["id"]}/publish'))
 def forbidden(*a,**k):raise AssertionError('published data parsed')
 monkeypatch.setattr(raw_normalization,'normalize_bytes',forbidden);r=inspect(app,run);assert not r['binding_checks_passed'] and r['row_bindings']==[]

def test_revoke_restore_does_not_revive_old_run(ready):
 app,c,s,run,_=ready;rev=ok(post(c,f'/data/source-versions/{s["id"]}/withdraw',{'expected_event_id':None,'reason':'independent review'}));assert not inspect(app,run)['binding_checks_passed'];ok(post(c,f'/data/source-versions/{s["id"]}/restore',{'expected_event_id':rev['id'],'reason':'independent review'}));r=inspect(app,run);assert not r['binding_checks_passed'] and 'SOURCE_VERSION_CHANGED' in r['binding_errors']

def test_raw_byte_tampering_fails_closed(ready):
 app,c,s,run,receipts=ready;path=app.state.var_dir/'raw_inputs'/(receipts[0]['raw_sha256']+'.bin');path.write_bytes(b'changed');r=inspect(app,run);assert not r['binding_checks_passed'] and not r['row_bindings']

def test_concurrent_governance_waits_until_read_finishes(ready,monkeypatch):
 import threading
 app,c,s,run,_=ready;normalize=raw_normalization.normalize_bytes;started=threading.Event();done=threading.Event();results=[];threads=[]
 def writer():
  started.set()
  try:results.append(post(c,f'/data/source-versions/{s["id"]}/withdraw',{'expected_event_id':None,'reason':'concurrent independent review'}))
  finally:done.set()
 def observe(*a,**kw):
  if not threads:
   th=threading.Thread(target=writer,daemon=True);threads.append(th);th.start();assert started.wait(1)
  assert not done.wait(.1),'writer completed while receipt diagnostic held coordinator'
  return normalize(*a,**kw)
 monkeypatch.setattr(raw_normalization,'normalize_bytes',observe)
 r=inspect(app,run)
 threads[0].join(5);assert done.is_set();assert results and results[0].status_code in (200,201),results
 assert r['binding_checks_passed'],r
 assert not inspect(app,run)['binding_checks_passed']

def test_no_published_row_decoding_during_publication_race(ready,monkeypatch):
 import threading
 app,c,s,run,_=ready;normalize=raw_normalization.normalize_bytes;started=threading.Event();done=threading.Event();results=[];threads=[];statuses=[]
 def writer():
  started.set()
  try:results.append(post(c,f'/data/paged-runs/{run["id"]}/publish'))
  finally:done.set()
 def observe(*a,**kw):
  if not threads:
   th=threading.Thread(target=writer,daemon=True);threads.append(th);th.start();assert started.wait(1)
  assert not done.wait(.1),'publish completed while receipt diagnostic held coordinator'
  statuses.append(paging.get_run(app.state.var_dir,run['id'])['status'])
  return normalize(*a,**kw)
 monkeypatch.setattr(raw_normalization,'normalize_bytes',observe)
 r=inspect(app,run)
 threads[0].join(5);assert done.is_set();assert results and results[0].status_code in (200,201),results
 assert r['binding_checks_passed'],r
 assert statuses==['READY_TO_PUBLISH']*3,statuses
 assert paging.get_run(app.state.var_dir,run['id'])['status']=='PUBLISHED'
 assert not inspect(app,run)['binding_checks_passed']
