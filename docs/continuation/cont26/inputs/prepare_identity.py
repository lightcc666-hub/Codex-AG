"""Actual fenced queue/publisher with explicit synthetic arXiv HTTP metadata.
Run only in a NEW dedicated runtime before starting service/worker processes.
"""
import os,json
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from apps.api.main import create_app
from tests.test_cont24_retrieval import published,post,select
runtime=Path(os.environ['ASHARE_CONT26_PREPARE_VAR']);runtime.mkdir(parents=True,exist_ok=False)
output=Path(os.environ['ASHARE_CONT26_PREPARE_IDS'])
app=create_app(runtime)
with TestClient(app) as client,pytest.MonkeyPatch.context() as monkeypatch:
 client.headers['Authorization']='Bearer '+app.state.tokens['owner'];items=[]
 for external,url,title in [('doi:10.1234/FIXTURE','https://doi.org/10.1234/FIXTURE','CONT26 synthetic DOI work'),('arxiv:2401.12345v1','https://arxiv.org/abs/2401.12345v1','CONT26 separate synthetic arXiv work')]:
  response=post(client,'/research-items/imports',{'external_id':external,'source_url':url,'title':title,'license':'UNKNOWN'})
  assert response.status_code==201,response.text;items.append(response.json()['id'])
 search=published(client,app,monkeypatch,source='arxiv')
 response=select(client,search);assert response.status_code==200,response.text
 receipt=response.json()['items'][0];assert receipt['status']=='CONFLICT_REVIEW' and set(receipt['candidate_item_ids'])==set(items)
 result={'runtime':str(runtime),'item_id':items[0],'other_item_id':items[1],'conflict_receipt_id':receipt['id'],'conflict_candidate_item_ids':receipt['candidate_item_ids'],'search_id':search['search_id'],'source':'SELF_AUTHORED_SYNTHETIC_METADATA_AND_HTTP','actual_queue_and_publisher':True,'external_requests':0,'live_enabled':False,'status':'PASS'}
 output.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
