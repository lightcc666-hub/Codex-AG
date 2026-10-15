"""Author integration: published inputs, shared semantics, and offline recomputation."""
from copy import deepcopy
import json
import sqlite3
from apps.api.core import digest
from apps.api.research_evaluation import verify_value
from test_portfolio_research import ok

METRICS={'frequency':'DAILY_SESSION','periods_per_year':244,'annualization_method':'GEOMETRIC_PERIOD_COUNT','volatility_scaling':'SQRT_PERIODS','minimum_observations':2}
PREDICTION={'version':'prediction-diagnostics-v1','group_count':2,'score_direction':'HIGHER_IS_BETTER','minimum_cross_section':3,'minimum_group_size':1,'windows':[]}

def checked(client,family,identifier,monkeypatch):
    body={'family':family,'source_id':identifier,'evaluation_cutoff':'2025-12-31T16:00:00+08:00','metrics_spec':METRICS,'prediction_spec':PREDICTION}
    view=ok(client,'/research-evaluations/preview',body)
    exported=ok(client,'/research-evaluations/bundle',body)
    assert exported['bundle']['result']==view
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline DB access')))
        result=verify_value(exported,exported['bundle_sha256'])
    assert result['status']=='EXACT',result
    assert result['governance']['status']=='VERIFIED' and not result['live_authorized']
    assert verify_value(exported,'0'*64)['status']=='REJECTED'
    attack=deepcopy(exported);attack['bundle']['result']['identity']['source_id']='other'
    attack['canonical_bundle_json']=json.dumps(attack['bundle'],ensure_ascii=False,sort_keys=True,separators=(',',':'))
    attack['bundle_sha256']=digest(attack['bundle'])
    assert verify_value(attack,attack['bundle_sha256'])['status']=='DIFFERENT'
    assert any(x['id']==identifier for x in client.get('/api/v1/research-evaluations/sources?family='+family).json()['items'])
    return view


def test_rule_published_unknowns_preserve_legacy(client,app,monkeypatch):
    from test_cont44_independent_replay import published_rule
    envelope=published_rule(client,app)
    v=checked(client,'RULE_BASELINE',envelope['bundle']['identifier'],monkeypatch)
    assert len(v['metric_views'])==3
    assert v['prediction_diagnostics']['status']=='UNKNOWN'
    assert v['metric_views'][0]['declared_metrics']['value'] is None


def test_model_and_portfolio_shared_views(client,app,monkeypatch):
    from test_portfolio_research import prepare,claim_run
    from apps.api.portfolio_research import execute_portfolio
    from apps.api.core import database
    target,data,dates,_=prepare(client,app)
    with database(app.state.var_dir) as c: model=c.execute('SELECT id FROM model_experiments').fetchone()['id']
    model_view=checked(client,'MODEL',model,monkeypatch)
    assert model_view['metric_views'][0]['layer']=='HELD_OUT_PREDICTION'
    job=claim_run(client,app,target,dates)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':execute_portfolio(job['payload'],app.state.var_dir)},app,'research_worker')
    v=checked(client,'PORTFOLIO',target['id'],monkeypatch)
    # This historical target fixture intentionally has no action/flow contract.
    assert v['metric_views'][0]['trading']['status']=='UNKNOWN'
    assert v['metric_views'][0]['return']['total_return'] is None


def test_comparison_control_same_source_not_market(client,app,monkeypatch):
    from test_comparison_research import prepare_comparison,claim,complete
    from apps.api.comparison_research import execute_comparison
    obj,_,_=prepare_comparison(client,app);job=claim(client,app,obj)
    assert complete(client,app,job,execute_comparison(job['payload'],app.state.var_dir)).status_code==200
    v=checked(client,'COMPARISON',obj['id'],monkeypatch)
    assert len(v['metric_views'])==5
    assert v['metric_views'][0]['trading']['definitions']['turnover'].endswith('NO_HALF_FACTOR')
    assert all(a['benchmark']['status']=='SAME_SOURCE_CONTROL' and a['benchmark']['market_qualification']=='UNKNOWN' for a in v['metric_views'])


def test_walkforward_and_period_registered_cutoff_and_axis(client,app,monkeypatch):
    from test_cont42_report_governance import prepared
    plan,_,_,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    wf=checked(client,'WALKFORWARD',plan['id'],monkeypatch)
    period=checked(client,'PERIOD_REPORT',report['id'],monkeypatch)
    assert len(wf['metric_views'])==3 and len(period['metric_views'])==1
    assert period['effective_prediction_cutoff'][:10]==report['content']['interval_end']
    assert period['prediction_population']['definition'].startswith('PUBLISHED_LABELLED')


def test_offline_request_wire_limits_are_scoped_and_bounded(client):
    from test_portfolio_research import post
    # A 10+ MiB syntactically valid request reaches the bounded verifier, whose
    # rejected content must not be confused with middleware refusing its size.
    envelope={'bundle':{},'canonical_bundle_json':'x'*(10*1024*1024),'bundle_sha256':'0'*64}
    body={'envelope':envelope,'expected_sha256':'0'*64}
    for route in ('/reconstruction/verify','/research-evaluations/verify'):
        response=post(client,route,body)
        assert response.status_code==200 and response.json()['status']=='REJECTED'
    response=post(client,'/research-strategy-versions/verify',{'snapshot':{'padding':'x'*(10*1024*1024)},'expected_sha256':'0'*64})
    assert response.status_code==200 and response.json()['status']=='REJECTED'
    assert post(client,'/research-evaluations/preview',body).status_code==413
    body['envelope']['canonical_bundle_json']='x'*(16*1024*1024)
    assert post(client,'/research-evaluations/verify',body).status_code==413
