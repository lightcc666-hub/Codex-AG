"""Retained real MIT bytes, assistant draft and two actual published local parses.
Metadata/HTTP/market inputs and role attestations remain explicitly synthetic.
"""
import os,json,runpy
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api import document_jobs as docs
from tests.test_document_jobs import write,claim,complete
from tests.test_library_governance import as_role
ROOT=Path(__file__).resolve().parents[4]
runtime=Path(os.environ['ASHARE_CONT26_REAL_VAR'])
ids=Path(os.environ.get('ASHARE_CONT26_REAL_IDS','/tmp/cont26-real-material-ids.json'))
os.environ['ASHARE_CONT25_REAL_VAR']=str(runtime)
os.environ['ASHARE_CONT25_REAL_IDS']=str(ids)
runpy.run_path(str(ROOT/'docs/continuation/cont25/inputs/real_material_replay.py'))
values=json.loads(ids.read_text());app=create_app(runtime)
def ok(response,status=200):
 assert response.status_code==status,response.text
 return response.json()
with TestClient(app) as client:
 as_role(client,app,'owner')
 old=ok(client.get('/api/v1/document-jobs/parses/'+values['parse_id']))
 edition=ok(client.get('/api/v1/translation-editions/'+values['edition_id']))
 old_evidence=ok(client.get('/api/v1/research-items/'+values['item_id']))['evidence']
 old_report=ok(client.get('/api/v1/portfolio-comparisons/'+values['comparison_id']+'/report'))
 queued=ok(write(client,'/document-jobs/parse',{'version_id':values['version_id'],'asset_id':values['asset_id']}),202)
 job=claim(client);assert job['id']==queued['id']
 result=docs.execute_parse(job['payload'],app.state.var_dir);complete(client,job,result)
 new=ok(client.get('/api/v1/document-jobs/parses/'+result['id']))
 existing=ok(client.get('/api/v1/research-versions/'+values['version_id']+'/parse-mappings'))
 mapping=ok(write(client,'/research-versions/'+values['version_id']+'/parse-mappings',{'old_parse_id':old['id'],'new_parse_id':new['id'],'reason':'Same immutable real MIT README parsed twice locally; no source change or semantic approval','expected_version':existing['version']}),201)
 read=ok(client.get('/api/v1/parse-mappings/'+mapping['id']))
 assert read['automatic_rebinding'] is False
 assert ok(client.get('/api/v1/document-jobs/parses/'+old['id']))==old
 assert ok(client.get('/api/v1/translation-editions/'+values['edition_id']))==edition
 assert ok(client.get('/api/v1/research-items/'+values['item_id']))['evidence']==old_evidence
 report=ok(client.get('/api/v1/portfolio-comparisons/'+values['comparison_id']+'/report'))
 assert report['content_sha256']==old_report['content_sha256'] and report['content']==old_report['content']
 assert write(client,'/portfolio-comparisons/'+values['comparison_id']+'/reproduce',{}).status_code==409
 output={**values,'old_parse_id':old['id'],'new_parse_id':new['id'],'old_segments':len(old['segments']),'new_segments':len(new['segments']),'mapping_id':mapping['id'],'mapping_counts':read['counts'],'old_parse_and_translation_unchanged':True,'old_evidence_and_experiment_unchanged':True,'withdrawn_draft_still_blocks_new_execution':True,'reparse_scope':'SAME_REAL_IMMUTABLE_BYTES_LOCAL_PARSER_REPLAY','status':'PASS'}
 ids.write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n');print(json.dumps(output,ensure_ascii=False))
