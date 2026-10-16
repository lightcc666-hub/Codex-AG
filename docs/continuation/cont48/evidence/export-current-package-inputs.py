from pathlib import Path
import os,json,sys,tempfile
R=Path('/workspace/Codex-AG');sys.path[:0]=[str(R),str(R/'tests')]
import fcntl,shutil
lock=open('/workspace/c48-verify.lock','a+')
fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
assert __debug__ and shutil.disk_usage('/workspace').free >= 768*1024**2
ROOT=Path('/workspace/cont48-retained/candidate5-current-exports');ROOT.mkdir(exist_ok=False)
os.environ['ASHARE_VAR_DIR']=str(ROOT/'import-runtime')
from apps.api.main import create_app
from fastapi.testclient import TestClient
from test_portfolio_research import ok
import pytest
import test_cont45_evaluation as suite
OUT=R/'docs/continuation/cont48/evidence/candidate-5/round-4/current-reconstruction-inputs';OUT.mkdir(parents=True,exist_ok=False)
cases=[]
original=suite.checked

def checked(client,family,identifier,monkeypatch):
    response=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle')
    assert response.status_code==200,response.text
    envelope=response.json();name=family.lower();path=OUT/(name+'-unified.json');path.write_text(json.dumps(envelope,ensure_ascii=False))
    cases.append({'name':name+'-unified','kind':'UNIFIED','family':family,'path':str(path),'expected_sha256':envelope['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
    v=original(client,family,identifier,monkeypatch)
    body={'family':family,'source_id':identifier,'evaluation_cutoff':'2025-12-31T16:00:00+08:00','metrics_spec':suite.METRICS,'prediction_spec':suite.PREDICTION}
    exported=ok(client,'/research-evaluations/bundle',body);path=OUT/(name+'-evaluation.json');path.write_text(json.dumps(exported,ensure_ascii=False))
    cases.append({'name':name+'-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':exported['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
    if family=='RULE_BASELINE':
        preview=ok(client,'/research-strategy-versions/preview',{'family':family,'source_id':identifier})
        registered=ok(client,'/research-strategy-versions',{'family':family,'source_id':identifier,'expected_source_sha256':preview['source_sha256']})
        first=ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'REQUESTED','reason':'isolated package fixture explicit request'})
        ok(client,'/research-strategy-versions/'+registered['id']+'/events',{'action':'RESEARCH_USE_APPROVED','expected_head_sha256':first['head_sha256'],'reason':'isolated package synthetic research only'})
        exported=client.get('/api/v1/research-strategy-versions/'+registered['id']+'/history/export').json();path=OUT/'strategy-history.json';path.write_text(json.dumps(exported,ensure_ascii=False))
        cases.append({'name':'strategy-history','kind':'STRATEGY','path':str(path),'expected_sha256':exported['sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_HISTORY_EXPORT_RESPONSE'})
        governed=ok(client,'/research-evaluations/bundle',{**body,'strategy_version_id':registered['id']});path=OUT/'governed-rule-evaluation.json';path.write_text(json.dumps(governed,ensure_ascii=False))
        cases.append({'name':'governed-rule-evaluation','kind':'EVALUATION','family':family,'path':str(path),'expected_sha256':governed['bundle_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
    return v
suite.checked=checked
for index,fn in enumerate((suite.test_rule_published_unknowns_preserve_legacy,suite.test_model_and_portfolio_shared_views,suite.test_comparison_control_same_source_not_market,suite.test_walkforward_and_period_registered_cutoff_and_axis)):
    app=create_app(ROOT/str(index))
    with TestClient(app) as client,pytest.MonkeyPatch.context() as patch:
        client.headers['Authorization']='Bearer '+app.state.tokens['owner'];fn(client,app,patch)
    print(fn.__name__+' exported',flush=True)
# Fifth independent runtime: real development publication plus fixed missing member.
from test_research_campaign import setup_campaign, bind
from test_walkforward_research import development
app=create_app(ROOT/'4')
with TestClient(app) as client:
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    campaign, body, legacy, spec=setup_campaign(client,app,count=2,limit=2)
    first=bind(client,campaign,body,'m0');second=bind(client,campaign,body,'m1')
    report,result=development(client,app,first)
    response=client.get('/api/v1/research-campaigns/'+campaign['id']+'/bundle')
    assert response.status_code==200,response.text
    exported=response.json();summary=exported['snapshot']['summary']
    assert summary['hypothesis_count']==2 and summary['used']['logical_runs']==1
    assert len(exported['snapshot']['reports'])==1
    assert exported['snapshot']['reports'][0]['report']['id']==report['id']
    assert exported['snapshot']['comparison']['family_status']=='INCOMPLETE'
    assert next(m for m in summary['members'] if m['member_id']=='m1')['attempts']==[]
    path=OUT/'campaign-history.json';path.write_text(json.dumps(exported,ensure_ascii=False))
    cases.append({'name':'campaign-history','kind':'CAMPAIGN','path':str(path),'expected_sha256':exported['expected_sha256'],'anchor_origin':'SEPARATE_AUTHENTICATED_EXPORT_RESPONSE_CURRENT_SOURCE'})
print('actual campaign DEVELOPMENT and missing fixed member exported',flush=True)
(OUT/'trusted-inputs.json').write_text(json.dumps({'cases':cases},indent=2))
print('EXPORTS '+str(len(cases)))
