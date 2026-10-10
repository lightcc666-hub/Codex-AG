"""Real licensed README bytes + assistant excerpt draft + actual local synthetic experiment.
Transport and role actions are test fixtures, never LIVE or human semantic acceptance.
"""
import json,os,runpy
from pathlib import Path
from fastapi.testclient import TestClient
from apps.api.main import create_app
from tests.test_library_governance import as_role,post,card_body
ROOT=Path(__file__).resolve().parents[4]
runtime=Path(os.environ['ASHARE_CONT25_REAL_VAR'])
ids=Path(os.environ.get('ASHARE_CONT25_REAL_IDS','/tmp/cont25-real-material-ids.json'))
os.environ['ASHARE_CONT24_PREPARE_VAR']=str(runtime)
os.environ['ASHARE_CONT24_PREPARE_IDS']=str(ids)
runpy.run_path(str(ROOT/'docs/continuation/cont24/inputs/prepare_journey.py'))
values=json.loads(ids.read_text());app=create_app(runtime)
def ok(response,status=201):
 assert response.status_code==status,response.text
 return response.json()
with TestClient(app) as client:
 as_role(client,app,'researcher')
 parsed=ok(client.get('/api/v1/document-jobs/parses/'+values['parse_id']),200)
 segment=next(s for s in parsed['segments'] if s['original'].startswith('Qlib is an open-source, AI-oriented'))
 translated='Qlib 是一个开源、面向人工智能的量化投资平台，旨在利用人工智能技术在量化投资中发掘潜力、赋能研究并创造价值，覆盖从探索想法到生产落地。Qlib 支持多种机器学习建模范式，包括监督学习、市场动态建模和强化学习。'
 edition=ok(post(client,f"/research-versions/{values['version_id']}/translation-editions",{'parse_id':values['parse_id'],'origin':'ASSISTANT_DRAFT','segments':[{'source_segment_id':segment['anchor'],'translation':translated}],'terminology_version':'assistant-excerpt-v1','reason':'助手对真实MIT README介绍段起草，未调用外部模型、未真人审校','change_kind':'INITIAL','expected_version':0}))
 assert edition['origin']=='ASSISTANT_DRAFT' and edition['human_semantic_goldens_verified'] is False
 assert edition['coverage']['source_segments']==125 and edition['coverage']['translated_segments']==1
 as_role(client,app,'owner')
 review=ok(post(client,f"/translation-editions/{edition['id']}/reviews",{'decision':'ACCEPT','reason':'仅测试角色声明流程，不是真人语义验收，不认可策略或原论文复现','expected_version':0}))
 assert review['human_semantic_goldens_verified'] is False
 as_role(client,app,'researcher')
 evidence=ok(post(client,f"/research-items/{values['item_id']}/evidence",{'version_id':values['version_id'],'parse_id':values['parse_id'],'anchor':segment['anchor'],'quote':segment['original'],'claim':'Qlib README对平台目标的自述；仅证明资料链，可用方法与收益未知','claim_type':'AUTHOR_CLAIM','translation_edition_id':edition['id'],'translation_segment_id':segment['anchor'],'translated_quote':translated,'limitations':'助手草稿、角色测试、未真人语义核验'}))
 body=card_body({'id':values['version_id']},evidence,values['model_id'])
 body.update(input_data='explicit synthetic daily fixture',original_method='README platform introduction only, not an executable strategy',adaptation_hypotheses='Local ridge pipeline illustrates traceability; no Qlib code execution or original method reproduction',expected_effect='traceability only; profitability not evaluated')
 card=ok(post(client,f"/research-items/{values['item_id']}/integration-cards",body))
 link=ok(post(client,f"/research-items/{values['item_id']}/experiment-links",{'integration_card_id':card['id'],'comparison_id':values['comparison_id'],'track':'A_SHARE_TRANSFER','expected_version':0}))
 detail=ok(client.get('/api/v1/research-items/'+values['item_id']),200)
 adoption=ok(post(client,f"/research-items/{values['item_id']}/adoptions",{'integration_card_id':card['id'],'comparison_id':values['comparison_id'],'strategy_version':values['strategy_version'],'requested_scope':'RESEARCH','evidence_level':detail['evidence_level'],'result_status':'INCONCLUSIVE','resource_cost':'Actual local synthetic run; no external model or paid request','compatibility':'locked current Linux executor','risks':'Post-hoc README introduction is not Qlib method reproduction or profit proof; assistant excerpt unverified by human','rollback_target':'prior registered model','expected_version':0}))
 as_role(client,app,'owner')
 blocked=post(client,f"/research-adoptions/{adoption['id']}/decisions",{'decision':'APPROVE','reason':'Probe must reject inconclusive application; not real human semantic acceptance','expected_version':0})
 assert blocked.status_code==409 and 'LIBRARY_ADOPTION_BLOCKED' in blocked.text
 ok(post(client,f"/research-adoptions/{adoption['id']}/decisions",{'decision':'REJECT','reason':'Actual comparison INCONCLUSIVE, README introduction and unreviewed assistant excerpt do not establish method validity','expected_version':0}))
 before=ok(client.get(f"/api/v1/portfolio-comparisons/{values['comparison_id']}/report"),200)
 ok(post(client,f"/translation-editions/{edition['id']}/withdrawals",{'reason':'Synthetic withdrawal of this assistant draft for impact testing; NOT a Qlib source retraction','expected_version':1}))
 impact=ok(client.get('/api/v1/translation-editions/'+edition['id']+'/impact'),200)
 after=ok(client.get(f"/api/v1/portfolio-comparisons/{values['comparison_id']}/report"),200)
 assert before['content_sha256']==after['content_sha256'] and before['content']==after['content']
 assert values['comparison_id'] in impact['affected']['comparisons'] and not impact['current_eligibility']['eligible']
 assert post(client,f"/portfolio-comparisons/{values['comparison_id']}/reproduce",{}).status_code==409
 result={**values,'edition_id':edition['id'],'edition_sha256':edition['content_sha256'],'source_anchor':segment['anchor'],'translation_origin':'ASSISTANT_DRAFT','coverage':edition['coverage'],'review_id':review['id'],'review_scope':review['review_scope'],'evidence_id':evidence['id'],'frozen_translation_snapshot':evidence['translation_snapshot'],'integration_card_id':card['id'],'experiment_link_id':link['id'],'adoption_id':adoption['id'],'comparison_report_sha256':before['content_sha256'],'historical_report_unchanged':True,'translation_withdrawal_blocks_reproduce':True,'affected':impact['affected'],'human_semantic_goldens_verified':False,'adoption_outcome':'REJECTED','approval_probe':'409 LIBRARY_ADOPTION_BLOCKED for INCONCLUSIVE','status':'PASS'}
 ids.write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n');print(json.dumps(result,ensure_ascii=False))
