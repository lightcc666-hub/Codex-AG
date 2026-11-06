"""Registered candidate -> actual child computation -> publication -> human roles."""
import json
import os
import subprocess
import sys
from tests.test_library_governance import evidence_fixture,card_body,post,as_role,decide
from tests.test_comparison_research import prepare_comparison,claim,complete
from apps.api.comparison_research import _current
from apps.api.library import WEIGHTS


def candidate(client,app):
    source,original,evidence=evidence_fixture(client)
    manifest,_,_=prepare_comparison(client,app)
    _,_,resolved=_current(app.state.var_dir,manifest['id'])
    as_role(client,app,'researcher')
    card=post(client,f"/research-items/{source['id']}/integration-cards",card_body(original,evidence,resolved[-2]['id']))
    assert card.status_code==201,card.text
    link=post(client,f"/research-items/{source['id']}/experiment-links",{
        'integration_card_id':card.json()['id'],'comparison_id':manifest['id'],
        'track':'A_SHARE_TRANSFER','expected_version':0})
    assert link.status_code==201,link.text
    assert link.json()['registration_timing']=='BEFORE_COMPARISON_RUN'
    return source,manifest,link.json()


def test_candidate_actual_worker_evaluation_and_manual_roles(client,app):
    source,manifest,link=candidate(client,app)
    job=claim(client,app,manifest)
    script='from apps.api.comparison_research import execute_comparison; import sys,json; print(json.dumps(execute_comparison(json.loads(sys.argv[1]),sys.argv[2])))'
    proc=subprocess.run([sys.executable,'-c',script,json.dumps(job['payload']),str(app.state.var_dir)],
        capture_output=True,text=True,timeout=90,env={**os.environ,'ASHARE_VAR_DIR':str(app.state.var_dir)})
    assert proc.returncode==0,proc.stderr
    result=json.loads(proc.stdout)
    done=complete(client,app,job,result)
    assert done.status_code==200 and done.json()['status']=='SUCCEEDED',done.text
    report=client.get(f"/api/v1/portfolio-comparisons/{manifest['id']}/report").json()['content']
    assert report['comparison_id']==link['comparison_id']
    assert report['manifest_hash']==link['comparison_manifest_sha256']
    assert len(report['arms'])==5
    assert report['comparison']['decision']=='INCONCLUSIVE'
    as_role(client,app,'researcher')
    body={'integration_card_id':link['integration_card_id'],'comparison_id':link['comparison_id'],
        'strategy_version':link['strategy_version'],'requested_scope':'RESEARCH','evidence_level':source['evidence_level'],
        'result_status':'RESEARCH_ONLY','resource_cost':'actual local child process; no paid calls',
        'compatibility':'Linux synthetic only','risks':'inconclusive synthetic adaptation; not original method reproduction',
        'rollback_target':'prior model','expected_version':0}
    request=post(client,f"/research-items/{source['id']}/adoptions",body)
    assert request.status_code==201,request.text
    identifier=request.json()['id']
    assert post(client,f'/research-adoptions/{identifier}/decisions',{'decision':'APPROVE','reason':'self approval attempt','expected_version':0}).status_code==403
    assert decide(client,app,identifier).status_code==201
    approved=client.get('/api/v1/research-adoptions/'+identifier).json()
    assert approved['effective_status']=='APPROVED_RESEARCH_ONLY'
    assert approved['comparison_snapshot']['actual_decision']=='INCONCLUSIVE'
    assert not approved['live_permission'] and not approved['shadow_permission']
    frozen=client.get(f'/api/v1/research-adoptions/{identifier}/experiment-config')
    assert frozen.status_code==200,frozen.text
    assert frozen.json()['experiment_links'][0]['id']==link['id']


def test_source_rejection_blocks_linked_candidate_before_worker(client,app):
    source,manifest,_=candidate(client,app)
    as_role(client,app,'owner')
    rejected=post(client,f"/research-items/{source['id']}/reviews",{'decision':'REJECT','notes':'synthetic counterevidence',
        'score_missing_reasons':{k:'not scored; rejection only' for k in WEIGHTS}})
    assert rejected.status_code==201,rejected.text
    response=post(client,f"/portfolio-comparisons/{manifest['id']}/runs",{})
    assert response.status_code==409 and 'LIBRARY_SOURCE_REVIEW_REQUIRED' in response.text
