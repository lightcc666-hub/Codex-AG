"""Reproduce known catalog-boundary error with a synthetic response, not network."""
from tempfile import TemporaryDirectory
from fastapi.testclient import TestClient
from apps.api.main import create_app
from tests.test_cont24_retrieval import published,select
from pytest import MonkeyPatch
payload={'total_count':1,'incomplete_results':False,'items':[{'id':123,'full_name':'x'*1200,'default_branch':'main'}]}
with TemporaryDirectory() as d,MonkeyPatch.context() as m:
 app=create_app(d)
 with TestClient(app,raise_server_exceptions=False) as c:
  c.headers['Authorization']='Bearer '+app.state.tokens['owner']
  value=published(c,app,m,payload=payload);response=select(c,value)
  print({'case':'normalized-title-exceeds-catalog-bound','status_code':response.status_code,'error_code':response.json().get('error',{}).get('code')})
  assert response.status_code==422,'Expected bounded metadata validation, not unknown outcome'
