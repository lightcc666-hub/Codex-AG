from tests.queue_clock_fixtures import expire_lease
"""Actual API plans, fenced jobs, stress outputs and retained search failures."""
import copy
import json
from pathlib import Path
import subprocess
import sys
import pytest
from apps.api.core import digest,database
from apps.api.walkforward_research import execute_development,code_identity,environment
from apps.api.research_replay import replay_bundle
from test_walkforward_portfolio_research import prepare_portfolio_plan
from test_walkforward_research import development,claim,complete
from test_portfolio_research import post,ok
from test_research_stress import stress_spec


def configure(body):
    body['stress']=stress_spec()
    body['governance']={'candidate_ids':[f['fold_id']+':alpha:'+format(a,'.17g') for f in body['plan']['folds'] for a in body['model']['candidate_alphas']],
        'primary_metric':'validation_mse','search_budget':6,'prior_screening_attempts':2,'correction_method':'NO_SIGNIFICANCE_CLAIM','rationale':'Freeze all fold/alpha fits; no statistical significance claim'}


def test_integrated_stress_governance_and_offline_replay(client,app,tmp_path):
    plan,*_=prepare_portfolio_plan(client,app,change=configure)
    _,result=development(client,app,plan)
    stress=result['portfolio']['stress'];assert len(stress['cases'])==7
    assert result['research_decision']=='INCONCLUSIVE' and result['trading_authorized'] is False
    detail=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()
    ledger=detail['governance'];assert ledger['total_trial_count']==6 and ledger['budget_remaining']==0
    assert len(ledger['attempts'])==4 and all(a['status']=='SUCCEEDED' for a in ledger['attempts'])
    assert ledger['decision']=='INCONCLUSIVE'
    response=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/ledger-replay-bundle');assert response.status_code==200,response.text
    packet=response.json()
    assert packet['bundle']['provenance']['real_market_data_exported'] is False
    assert max(r['date'] for r in packet['bundle']['inputs']['rows'])<plan['content']['config']['plan']['final_holdout']['start']
    replay=replay_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())
    assert replay['status']=='EXACT',replay
    # Separate process in an empty cwd; original app database is not supplied.
    file=tmp_path/'frozen.json';file.write_text(json.dumps(packet));out=tmp_path/'result.json'
    root=Path(__file__).resolve().parents[1]
    import os
    env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'must-not-be-created')}
    proc=subprocess.run([sys.executable,str(root/'scripts/replay-research-bundle.py'),str(file),'--expected-sha256',packet['bundle_sha256'],'--output',str(out)],cwd=tmp_path,env=env,capture_output=True,text=True,timeout=120)
    assert proc.returncode==0,proc.stdout+proc.stderr
    assert json.loads(out.read_text())['status']=='EXACT'
    assert not (tmp_path/'must-not-be-created').exists()

@pytest.mark.parametrize('termination',['cancel','failure','lease'])
def test_failed_abandoned_and_interrupted_jobs_retained(client,app,termination):
    plan,*_=prepare_portfolio_plan(client,app,change=configure)
    if termination=='cancel':
        job=ok(client,'/walk-forward-plans/'+plan['id']+'/development-runs',{})
        ok(client,'/jobs/'+job['job_id']+'/cancel',{})
        expected='ABANDONED'
    else:
        job=claim(client,app,plan)
        if termination=='failure':
            response=post(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':job['worker'],'fence':job['fence'],'error':'deliberate synthetic failure'},app,'research_worker')
            assert response.status_code==200,response.text
        else:
            with database(app.state.var_dir) as c:expire_lease(c,job['id'],attempt=3)
            response=post(client,'/internal/jobs/claim',{'worker_id':'recovery'},app,'research_worker');assert response.status_code==200,response.text
        expected='FAILED'
    ledger=client.get('/api/v1/walk-forward-plans/'+plan['id']).json()['governance']
    assert len(ledger['attempts'])==4 and all(a['status']==expected for a in ledger['attempts'])
    assert ledger['total_trial_count']==6

@pytest.mark.parametrize('mutation',['family','budget','late'])
def test_governance_and_stress_cannot_be_injected_after_registration(client,app,mutation):
    _,body,*_=prepare_portfolio_plan(client,app,change=configure,register=False)
    if mutation=='family':body['governance']['candidate_ids'].pop()
    if mutation=='budget':body['governance']['search_budget']=3
    if mutation=='late':
        plan=ok(client,'/walk-forward-plans',body)
        assert post(client,'/walk-forward-plans/'+plan['id']+'/development-runs',{'stress':stress_spec()}).status_code==422
    else:assert post(client,'/walk-forward-plans',body).status_code==422


def test_forged_stress_rehashed_result_cannot_publish(client,app):
    plan,*_=prepare_portfolio_plan(client,app,change=configure)
    job=claim(client,app,plan);result=execute_development(job['payload'],app.state.var_dir)
    expected_digest=result['economic_or_model_sha256']
    result['portfolio']['stress']['cases'].pop()
    # Correct envelope key set, so rejection proves authoritative replay, not a stale digest.
    keys={'plan_id','run_id','phase','manifest_hash','data_hash','evaluator_version','generated_at','access_reservation','method_timing','budget','research_decision','blind_test','fresh_unbiased_evidence','warnings','economic_or_model_sha256','mode','trading_authorized'}
    result['economic_or_model_sha256']=digest({k:v for k,v in result.items() if k not in keys})
    assert result['economic_or_model_sha256']!=expected_digest
    response=complete(client,app,job,result)
    assert response.status_code==409 and 'WALKFORWARD_RESULT_MISMATCH' in response.text
