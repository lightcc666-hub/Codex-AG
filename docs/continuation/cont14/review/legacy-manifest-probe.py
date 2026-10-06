"""Read current API contract through isolated synthetic creation; no product mutation."""
import json,tempfile,uuid
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from apps.api.data import demo_payload
with tempfile.TemporaryDirectory(prefix='cont14-manifest-probe-') as tmp:
    app=create_app(Path(tmp))
    with TestClient(app) as client:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        def post(route,body):
            r=client.post('/api/v1'+route,json=body,headers={'Idempotency-Key':str(uuid.uuid4())})
            assert r.status_code in (200,201),r.text
            return r.json()
        ds=post('/datasets/import',demo_payload().model_dump(mode='json'))
        mid=post('/model-experiments',{'dataset_id':ds['id']})
        daily=post('/experiments',{'name':'Q15 legacy protocol probe','dataset_id':ds['id']})
        out={'model_experiment_created':True,'model_top_level_fields':sorted(mid),
             'model_manifest_present':'manifest' in mid,'model_pre_run_split_protocol_present':'split_protocol' in mid,
             'model_pre_run_research_question_present':'question' in mid,'model_pre_run_hypothesis_present':'hypothesis' in mid,
             'model_method_known_at_present':'method_known_at' in mid,'model_controls_present':'controls' in mid,
             'daily_manifest_fields':sorted(daily['manifest']),'daily_controls':daily['manifest']['controls'],
             'daily_research_source_link_present':any(k in daily['manifest'] for k in ('research_source_id','research_sources','source_version','paper_id')),
             'synthetic':True,'meaning':'Existing creation contract evidence only; no claim training result equals portfolio performance.'}
        print(json.dumps(out,indent=2,ensure_ascii=False))
