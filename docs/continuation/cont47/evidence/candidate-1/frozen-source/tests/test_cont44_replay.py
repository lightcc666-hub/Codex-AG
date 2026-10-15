"""Published six-family reconstruction; offline calls must never open SQLite."""
from copy import deepcopy
import sqlite3,json,subprocess
from apps.api import unified_replay as replay
from apps.api.core import digest
from test_portfolio_research import ok,post


def reseal(envelope):
    envelope['bundle_sha256']=digest(envelope['bundle'])
    if 'canonical_bundle_json' in envelope:
        envelope['canonical_bundle_json']=json.dumps(envelope['bundle'],ensure_ascii=False,sort_keys=True,separators=(',', ':'),allow_nan=False)


def exported(client,family,identifier):
    r=client.get('/api/v1/reconstruction/'+family+'/'+identifier+'/bundle')
    assert r.status_code==200,r.text
    return r.json()


def exact(envelope,monkeypatch):
    with monkeypatch.context() as m:
        m.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline reconstruction opened SQLite')))
        result=replay.verify(envelope,envelope['bundle_sha256'])
    assert result['status']=='EXACT',result
    assert result['governance']['status']=='VERIFIED'
    assert result['whole_experiment_reconstructed'] is False and result['live_authorized'] is False


def test_rule_published_rebuild_and_rehashed_subject_attack(client,app,monkeypatch):
    from apps.api.quant import execute_backtest
    data=ok(client,'/datasets/demo',{})
    exp=ok(client,'/experiments',{'name':'Synthetic fixed rule','dataset_id':data['id']})
    ok(client,'/experiments/'+exp['id']+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'unified-author'},app,'research_worker')['job']
    result=execute_backtest(job['payload'],app.state.var_dir)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'unified-author','fence':job['fence'],'result':result},app,'research_worker')
    envelope=exported(client,'RULE_BASELINE',exp['id']);exact(envelope,monkeypatch)
    assert replay.verify(envelope,'0'*64)['status']=='REJECTED'
    changed=deepcopy(envelope);changed['bundle']['identifier']='another-experiment';reseal(changed)
    assert replay.verify(changed,changed['bundle_sha256'])['difference_category']=='GOVERNANCE_NUMERICAL_SUBJECT_MISMATCH'
    changed=deepcopy(envelope);changed['bundle']['identity']={};reseal(changed)
    assert replay.verify(changed,changed['bundle_sha256'])['status']=='NOT_RUN'


def test_model_and_portfolio_rebuild_from_complete_frozen_inputs(client,app,monkeypatch):
    from test_portfolio_research import prepare,claim_run
    from apps.api.portfolio_research import execute_portfolio
    from apps.api.core import database
    target,data,dates,_=prepare(client,app)
    with database(app.state.var_dir) as c:model=c.execute('SELECT id FROM model_experiments').fetchone()['id']
    model_envelope=exported(client,'MODEL',model);exact(model_envelope,monkeypatch)
    # Execute the browser's actual lossy JSON transport, not a Python approximation.
    transport=subprocess.run(['node','-e',"let s='';process.stdin.on('data',d=>s+=d);process.stdin.on('end',()=>process.stdout.write(JSON.stringify(JSON.parse(s))))"],input=json.dumps(model_envelope),text=True,capture_output=True,check=True,timeout=10)
    browser_envelope=json.loads(transport.stdout);exact(browser_envelope,monkeypatch)
    assert digest(browser_envelope['bundle'])!=browser_envelope['bundle_sha256'], 'fixture must exercise actual browser numeric-token loss'
    legacy=deepcopy(model_envelope);legacy.pop('canonical_bundle_json');exact(legacy,monkeypatch)
    corrupt=deepcopy(browser_envelope);corrupt['canonical_bundle_json']+=' '
    assert replay.verify(corrupt,corrupt['bundle_sha256'])['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    corrupt=deepcopy(browser_envelope);corrupt['bundle']['synthetic']=1
    assert replay.verify(corrupt,corrupt['bundle_sha256'])['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    corrupt=deepcopy(browser_envelope);corrupt['bundle']['expected']['parameters']['intercept']+=.1
    assert replay.verify(corrupt,corrupt['bundle_sha256'])['difference_category']=='BUNDLE_INTEGRITY_ERROR'

    for delta,category in [(1e-12,'NUMERICAL_DIFFERENCE'),(1.,'SUBSTANTIVE_LOGIC_DIFFERENCE')]:
        changed=deepcopy(model_envelope);changed['bundle']['expected']['parameters']['intercept']+=delta
        changed['bundle']['expected_sha256']=digest(changed['bundle']['expected']);reseal(changed)
        outcome=replay.verify(changed,changed['bundle_sha256'])
        assert outcome['status']=='DIFFERENT' and outcome['difference_category']==category,outcome
    changed=deepcopy(model_envelope);changed['bundle']['inputs']['rows'][0]['close']='123.45';reseal(changed)
    assert replay.verify(changed,changed['bundle_sha256'])['difference_category']=='DATA_REVISION_DIFFERENCE'
    changed=deepcopy(model_envelope);changed['bundle']['inputs']['config']['lookback']+=1
    changed['bundle']['inputs_sha256']=digest(changed['bundle']['inputs']);reseal(changed)
    assert replay.verify(changed,changed['bundle_sha256'])['difference_category']=='GOVERNANCE_NUMERICAL_SUBJECT_MISMATCH'
    pending=client.get('/api/v1/reconstruction/PORTFOLIO/'+target['id']+'/bundle');assert pending.status_code==409,pending.text
    job=claim_run(client,app,target,dates);result=execute_portfolio(job['payload'],app.state.var_dir)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'portfolio-runner','fence':job['fence'],'result':result},app,'research_worker')
    exact(exported(client,'PORTFOLIO',target['id']),monkeypatch)


def test_five_arm_comparison_rebuild(client,app,monkeypatch):
    from test_comparison_research import prepare_comparison,claim,complete
    from apps.api.comparison_research import execute_comparison
    obj,_,_=prepare_comparison(client,app);job=claim(client,app,obj)
    assert complete(client,app,job,execute_comparison(job['payload'],app.state.var_dir)).status_code==200
    exact(exported(client,'COMPARISON',obj['id']),monkeypatch)


def test_development_and_period_report_actual_training_no_database(client,app,monkeypatch):
    from test_cont42_report_governance import prepared
    plan,_,_,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    for family,obj in [('WALKFORWARD',plan),('PERIOD_REPORT',report)]:exact(exported(client,family,obj['id']),monkeypatch)
    full=client.get('/api/v1/reconstruction/WALKFORWARD/'+plan['id']+'/bundle?scope=FULL')
    assert full.status_code==409,full.text
    from test_walkforward_research import selection,claim,complete
    from apps.api.walkforward_research import execute_final
    from apps.api.core import database
    dev=client.get('/api/v1/walk-forward-plans/'+plan['id']+'/development-report').json()
    chosen=selection(client,plan,dev);job=claim(client,app,plan,'FINAL',chosen)
    assert complete(client,app,job,execute_final(job['payload'],app.state.var_dir)).status_code==200
    def durable_state():
        with database(app.state.var_dir) as c:
            tables=[r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='table'")]
            selected=[t for t in tables if t in ('jobs','walkforward_runs','walkforward_selections') or 'budget' in t or 'reservation' in t]
            return {t:[dict(r) for r in c.execute('SELECT * FROM "'+t+'" ORDER BY rowid')] for t in selected}
    before=durable_state()
    full=client.get('/api/v1/reconstruction/WALKFORWARD/'+plan['id']+'/bundle?scope=FULL')
    assert full.status_code==200,full.text
    envelope=full.json();exact(envelope,monkeypatch)
    assert durable_state()==before
    changed=deepcopy(envelope);changed['bundle']['expected']['expected_sha256']='0'*64
    changed['bundle']['expected_sha256']=digest(changed['bundle']['expected']);reseal(changed)
    assert replay.verify(changed,changed['bundle_sha256'])['difference_category']=='GOVERNANCE_NUMERICAL_SUBJECT_MISMATCH'


def test_unknown_family_and_resource_guard(client):
    assert len(client.get('/api/v1/reconstruction/capabilities').json()['families'])==6
    assert client.get('/api/v1/reconstruction/NEW/x/bundle').status_code==422
    assert replay.verify({'huge':'x'*(replay.LIMIT+1)},'0'*64)['status']=='REJECTED'


def test_numerical_classification_never_relaxes_money_or_share_counts():
    assert replay.difference_category('MODEL',{'training':{'count':1}},{'training':{'count':2}})=='SUBSTANTIVE_LOGIC_DIFFERENCE'
    assert replay.difference_category('MODEL',{'training':{'mse':'0.000001'}},{'training':{'mse':'0.000002'}})=='SUBSTANTIVE_LOGIC_DIFFERENCE'
    assert replay.difference_category('PORTFOLIO',{'cash_cny':'1.00'},{'cash_cny':'1.01'})=='SUBSTANTIVE_LOGIC_DIFFERENCE'
