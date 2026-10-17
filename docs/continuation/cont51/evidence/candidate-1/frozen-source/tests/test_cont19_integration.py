"""Published frozen training inputs reconstruct model, forecasts and exact ledgers."""
import json
import os
from pathlib import Path
import subprocess
import sys
from apps.api.walkforward_research import execute_final,code_identity,environment
from apps.api.research_training_replay import replay_training_bundle
from test_cont18_integration import configure
from test_research_gate import SPEC
from test_walkforward_portfolio_research import prepare_portfolio_plan
from test_walkforward_research import development,claim,complete
from test_portfolio_research import ok


def settings(body):
    configure(body)
    body['research_gate']={**SPEC,'max_drawdown':'1','min_after_cost_return':'-1','min_stress_return':'-1','max_unfilled_order_fraction':'1'}


def test_actual_dev_and_final_retraining_export_without_database(client,app,tmp_path):
    plan,*_=prepare_portfolio_plan(client,app,change=settings)
    envelope,result=development(client,app,plan)
    gate=result['portfolio']['research_gate']
    assert gate['research_decision']!='PASS'
    assert gate['strategy_evidence_decision']=='INCONCLUSIVE'
    assert gate['promotion_authorized'] is False
    url='/api/v1/walk-forward-plans/'+plan['id']+'/training-replay-bundle'
    response=client.get(url);assert response.status_code==200,response.text
    packet=response.json()
    replay=replay_training_bundle(packet,expected_sha256=packet['bundle_sha256'],current_identity=code_identity(),current_environment=environment())
    assert replay['status']=='EXACT',replay
    assert max(r['date'] for r in packet['bundle']['inputs']['rows'])<plan['content']['config']['plan']['final_holdout']['start']
    selection=ok(client,'/walk-forward-plans/'+plan['id']+'/selections',{'expected_development_report_sha256':envelope['content_sha256'],'reason':'Fixed preregistered final model'})
    job=claim(client,app,plan,'FINAL',selection);final=execute_final(job['payload'],app.state.var_dir)
    response=complete(client,app,job,final);assert response.status_code==200,response.text
    assert response.json()['result']['heldout_metrics']=='EXPLICIT_FINAL_REPORT_REQUIRED'
    response=client.get(url+'?scope=FULL');assert response.status_code==200,response.text
    packet=response.json();file=tmp_path/'training.json';file.write_text(json.dumps(packet));out=tmp_path/'replay.json'
    root=Path(__file__).resolve().parents[1]
    proc=subprocess.run([sys.executable,str(root/'scripts/replay-training-bundle.py'),str(file),'--expected-sha256',packet['bundle_sha256'],'--output',str(out)],cwd=tmp_path,env={**os.environ,'ASHARE_VAR_DIR':str(tmp_path/'no-runtime')},capture_output=True,text=True,timeout=120)
    assert proc.returncode==0,proc.stdout+proc.stderr
    actual=json.loads(out.read_text());assert actual['status']=='EXACT',actual
    assert actual['final_from_retrained_model_reconstructed'] is True
    assert actual['whole_experiment_reconstructed'] is False
    assert not (tmp_path/'no-runtime').exists()
