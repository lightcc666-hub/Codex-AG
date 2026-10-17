"""Independent cross-family anchoring and full-history/no-authority reconstruction."""
from copy import deepcopy
import sqlite3
import pytest
from apps.api.core import database,digest
from apps.api.governance_reconstruction import export_governance,verify_governance,_inventory
from apps.api import unified_replay as replay
from test_portfolio_research import ok
from test_cont44_independent_trial import proposal


def test_governance_capture_is_global_and_cancelled_attempt_survives_offline(client,app,monkeypatch):
    first=ok(client,'/first-trial/register',proposal(client))
    config={'name':'second family same market exposure','cash_cny':'200000.00','max_holding_sessions':3}
    p=ok(client,'/first-trial/preview',config)
    second=ok(client,'/first-trial/register',{**config,'expected_preview_sha256':p['preview_sha256']})
    job=ok(client,'/walk-forward-plans/'+first['plan_id']+'/development-runs',{})
    ok(client,'/jobs/'+job['id']+'/cancel',{})
    with database(app.state.var_dir) as c:
        before={table:c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in ('jobs','research_access_events','research_governance_events')}
        global_events=c.execute('SELECT COUNT(*) FROM research_access_events').fetchone()[0]
    snapshot=export_governance(app.state.var_dir,'WALKFORWARD',first['plan_id'])
    assert len(snapshot['access']['events'])==global_events
    assert any(e.get('plan_id')==second['plan_id'] for e in snapshot['access']['events'])
    assert any(j['id']==job['id'] and j['status']=='CANCELLED' for j in snapshot['facts']['jobs'])
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('offline governance accessed SQLite')))
        checked=verify_governance(snapshot)
    assert checked['status']=='VERIFIED' and checked['promotion_authorized'] is False and checked['live_authorized'] is False
    assert checked['whole_governance_reconstructed'] is False and checked['derived']['access']['fresh_unbiased_evidence'] is False
    broken=deepcopy(snapshot);broken['access']['events']=[e for e in broken['access']['events'] if e.get('plan_id')==first['plan_id']]
    broken['inventory']=_inventory(broken)
    assert verify_governance(broken)['status']=='REJECTED'
    with database(app.state.var_dir) as c:
        assert before=={table:c.execute('SELECT COUNT(*) FROM '+table).fetchone()[0] for table in before}
        assert c.execute("SELECT COUNT(*) FROM research_access_events WHERE payload LIKE '%FINAL_ACCESS_RESERVED%'").fetchone()[0]==0


def published_rule(client,app):
    from apps.api.quant import execute_backtest
    data=ok(client,'/datasets/demo',{})
    exp=ok(client,'/experiments',{'name':'QA rule original identity','dataset_id':data['id']})
    ok(client,'/experiments/'+exp['id']+'/runs',{})
    job=ok(client,'/internal/jobs/claim',{'worker_id':'qa-rule'},app,'research_worker')['job']
    result=execute_backtest(job['payload'],app.state.var_dir)
    ok(client,'/internal/jobs/'+job['id']+'/complete',{'worker_id':'qa-rule','fence':job['fence'],'result':result},app,'research_worker')
    r=client.get('/api/v1/reconstruction/RULE_BASELINE/'+exp['id']+'/bundle')
    assert r.status_code==200,r.text
    return r.json()


def test_unregistered_trial_count_unknown_and_no_sqlite_numerical_replay(client,app,monkeypatch):
    envelope=published_rule(client,app)
    with monkeypatch.context() as patch:
        patch.setattr(sqlite3,'connect',lambda *a,**k: (_ for _ in ()).throw(AssertionError('numerical replay accessed SQLite')))
        result=replay.verify(envelope,envelope['bundle_sha256'])
    assert result['status']=='EXACT',result
    assert result['governance']['derived']['trial_accounting']['total_trial_count'] is None
    assert not result['governance']['promotion_authorized'] and not result['live_authorized']


@pytest.mark.parametrize('mutation',['external_anchor','input_bytes','expected_bytes','governance_bytes','scope'])
def test_original_external_anchor_rejects_changed_sections(client,app,mutation):
    original=published_rule(client,app);changed=deepcopy(original);anchor=original['bundle_sha256']
    if mutation=='external_anchor':anchor='0'*64
    if mutation=='input_bytes':changed['bundle']['inputs']['rows'][0]['close']='123.45'
    if mutation=='expected_bytes':changed['bundle']['expected']['cash']['metrics']['qa_forgery']='0'
    if mutation=='governance_bytes':changed['bundle']['governance_snapshot']['subject']['identifier']='other'
    if mutation=='scope':changed['bundle']['scope']='FULL'
    changed['bundle_sha256']=digest(changed['bundle'])
    result=replay.verify(changed,anchor)
    assert result['status']=='REJECTED' and result['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    assert result['numerical']['status']=='NOT_RUN'


@pytest.mark.parametrize('mutation,expected_category',[('environment','RESOURCE_OR_ENVIRONMENT_DIFFERENCE'),('data','DATA_REVISION_DIFFERENCE'),('cash_cent','SUBSTANTIVE_LOGIC_DIFFERENCE')])
def test_differences_remain_distinct_and_never_exact(client,app,mutation,expected_category):
    envelope=published_rule(client,app);value=envelope['bundle']
    if mutation=='environment':value['environment']['python']='unavailable-version'
    elif mutation=='data':value['inputs']['rows'][0]['close']='123.45'
    else:
        # Trusted expected result disagrees with independently rerun cash baseline.
        value['expected']['cash']['metrics']['total_return']=.01
        value['expected_sha256']=digest(value['expected'])
    envelope['bundle_sha256']=digest(value)
    # Deliberately signed test snapshot reaches section/difference checks after transport authentication.
    import json
    envelope['canonical_bundle_json']=json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False)
    result=replay.verify(envelope,envelope['bundle_sha256'])
    assert result['difference_category']==expected_category,result
    assert result['status']!='EXACT' and result['live_authorized'] is False
