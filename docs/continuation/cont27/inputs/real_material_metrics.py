"""Observe retained real README bytes through local, explicitly synthetic research runs."""
import os,json,runpy,tempfile,sys
from pathlib import Path
from datetime import datetime,timezone
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
sys.path.insert(0,str(ROOT/"tests"))
parent=Path(tempfile.mkdtemp(prefix='cont27-real-material-'))
runtime=parent/'runtime';ids=parent/'ids.json'
os.environ.update(ASHARE_VAR_DIR=str(parent/'bootstrap'),ASHARE_CONT26_REAL_VAR=str(runtime),ASHARE_CONT26_REAL_IDS=str(ids))
runpy.run_path(str(ROOT/'docs/continuation/cont26/inputs/real_material_reparse.py'))
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.core import digest
from tests.test_document_jobs import write
app=create_app(runtime)
values=json.loads(ids.read_text())
with TestClient(app) as c:
 c.headers['Authorization']='Bearer '+app.state.tokens['owner']
 before=c.get('/api/v1/portfolio-comparisons/'+values['comparison_id']+'/report').json()
 body={'window_start':'2000-01-01T00:00:00+00:00','window_end':datetime.now(timezone.utc).isoformat()}
 response=write(c,'/operational-metrics/reports',body);assert response.status_code==201,response.text
 report=response.json();assert len(report['metrics'])==26 and report['live_permission'] is False
 downloaded=c.get('/api/v1/operational-metrics/reports/'+report['id']+'/download');assert downloaded.json()==report
 migration=next(x for x in report['metrics'] if x['id']=='a_share_migration')
 assert any(report['objects'][key]['facts'].get('verified_comparison_ids') for key in migration['success_object_keys'])
 assert all(not report['objects'][key]['facts']['migration_acceptance_verified'] for key in migration['success_object_keys'])
 after=c.get('/api/v1/portfolio-comparisons/'+values['comparison_id']+'/report').json()
 assert before['content_sha256']==after['content_sha256']
 out=ROOT/'docs/continuation/cont27/evidence/round-4/real-material-summary.json'
 out.parent.mkdir(parents=True,exist_ok=True)
 summary={'status':'PASS','source_material':values,'metrics_report_id':report['id'],'metrics_content_sha256':report['content_sha256'],
 'metrics':[{'id':m['id'],'value':m['value'],'status':m['status'],'provenance_breakdown':m['provenance_breakdown']} for m in report['metrics']],
 'download_equals_get':True,'historical_comparison_unchanged':True,
 'scope':'Retained authorized real MIT README bytes; local parser. Research market/HTTP fixtures synthetic; assistant draft not human semantic acceptance; no new external calls.',
 'runtime':str(runtime)}
 out.write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
 print(json.dumps({'status':'PASS','report':report['id'],'metrics':26,'report_sha256':report['content_sha256'],'scope':summary['scope']},ensure_ascii=False))
