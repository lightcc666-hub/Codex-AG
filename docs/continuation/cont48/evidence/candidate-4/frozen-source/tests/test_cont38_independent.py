"""Independent comparison policy assertions; local API and evaluator, no services."""
from copy import deepcopy
import json
from uuid import uuid4
import pytest
from apps.api import quant
from apps.api.core import database,digest
from tests.test_document_jobs import write,claim,complete


@pytest.fixture
def experiments(client):
    r=write(client,'/datasets/demo');assert r.status_code==201,r.text
    dataset=r.json()['id']
    def make(**changes):
        r=write(client,'/experiments',{'name':'Independent comparison','dataset_id':dataset,'strategy':'cash',**changes})
        assert r.status_code==201,r.text
        return r.json()
    return make


def compare(client,*items):
    r=client.get('/api/v1/experiments/compare',params={'ids':','.join(e['id'] for e in items)})
    assert r.status_code==200,r.text
    return r.json()
def run_report(client,item):
    r=write(client,'/experiments/'+item['id']+'/runs');assert r.status_code==202,r.text
    job=claim(client);result=quant.execute_backtest(job['payload'],client.app.state.var_dir)
    complete(client,job,result)
    return client.get('/api/v1/experiments/'+item['id']+'/report').json()
def preview(client,baseline,candidate):
    return client.get('/api/v1/experiments/reevaluation-preview',params={'baseline_id':baseline['id'],'candidate_id':candidate['id']})
def facts(client):
    with database(client.app.state.var_dir) as c:
        return {t:[tuple(r) for r in c.execute('SELECT * FROM '+t+' ORDER BY rowid')] for t in ('experiments','jobs','job_events')}


@pytest.mark.parametrize('change',[{'commission_rate':'0.001'},{'minimum_commission':'20.00'},{'stamp_tax':'0.002'},{'slippage_bps':'20'},{'annualization_days':250},{'max_participation':'0.02'}])
def test_independent_different_cost_or_execution_condition_not_same_condition(client,experiments,change):
    one=experiments();two=experiments(**change)
    run_report(client,one);run_report(client,two)
    view=compare(client,one,two)
    assert view['comparable'] is False and view['differences']
    assert len(view['items'])==2 and 'ranking' not in view


def test_independent_draft_and_failed_columns_remain_without_invented_metrics(client,experiments):
    ready=experiments();draft=experiments();failed=experiments()
    run_report(client,ready)
    with database(client.app.state.var_dir) as c:c.execute("UPDATE experiments SET status='FAILED' WHERE id=?",(failed['id'],))
    before=facts(client);view=compare(client,ready,draft,failed)
    assert len(view['items'])==3 and view['comparable'] is False
    for item in view['items']:
        if item['id'] in (draft['id'],failed['id']):
            assert item['report_state']!='AVAILABLE' and not item.get('metrics')
    assert facts(client)==before


def test_independent_absent_reference_is_unknown_not_equal_known(client,experiments):
    one=experiments();two=experiments();run_report(client,one);run_report(client,two)
    view=compare(client,one,two)
    assert 'UNKNOWN' in json.dumps(view) and view['comparable'] is False


def body_from(p):
    return {k:p[k] for k in ('baseline_id','candidate_id','baseline_manifest_hash','candidate_manifest_hash','preview_hash')}
def pair(client,p,key=None,role='owner',**changes):
    return client.post('/api/v1/experiments/reevaluations',json={**body_from(p),**changes},headers={
        'Authorization':'Bearer '+client.app.state.tokens[role],'Idempotency-Key':key or str(uuid4())})


def test_independent_pair_drafts_preserve_methods_old_reports_and_no_jobs(client,experiments):
    a=experiments(strategy='cash',commission_rate='0.001',lookback=3)
    b=experiments(strategy='momentum',lookback=9,top_n=1,holding_days=8,stop_loss='0.04')
    run_report(client,a);before=facts(client)
    r=preview(client,a,b);assert r.status_code==200,r.text;p=r.json();assert facts(client)==before
    made=pair(client,p);assert made.status_code==201,made.text
    data=made.json();assert data['baseline']['id']!=a['id'] and data['candidate']['id']!=b['id']
    for role,old in [('baseline',a),('candidate',b)]:
        current=data[role];assert current['status']=='DRAFT'
        for field in ('strategy','lookback','top_n','holding_days','stop_loss'):assert current['config'][field]==old['config'][field]
        for field in ('dataset_id','initial_cash','train_ratio','commission_rate','minimum_commission','stamp_tax','slippage_bps','max_participation','annualization_days'):assert current['config'][field]==a['config'][field]
        assert p['preview_hash'] in json.dumps(current['manifest'])
    after=facts(client);assert after['jobs']==before['jobs'] and after['job_events']==before['job_events']
    assert all(row in after['experiments'] for row in before['experiments']) and len(after['experiments'])==len(before['experiments'])+2
    assert compare(client,data['baseline'],data['candidate'])['comparable'] is False


def test_independent_pair_idempotency_and_stale_preview_no_half_pair(client,experiments):
    a,b=experiments(),experiments();p=preview(client,a,b).json();before=facts(client)
    invalid=pair(client,p,preview_hash='0'*64);assert invalid.status_code==409 and facts(client)==before
    key=str(uuid4());one=pair(client,p,key);assert one.status_code==201,one.text
    two=pair(client,p,key);assert two.status_code==201 and two.json()==one.json()
    changed=pair(client,p,key,baseline_manifest_hash='0'*64);assert changed.status_code==409
    assert len(facts(client)['experiments'])==len(before['experiments'])+2


def test_independent_second_create_failure_rolls_back_pair(client,experiments,monkeypatch):
    a,b=experiments(),experiments();p=preview(client,a,b).json();before=facts(client);original=quant._create_experiment;calls=[]
    def refuse_second(*args,**kwargs):
        calls.append(1)
        if len(calls)==2:
            import sqlite3
            raise sqlite3.OperationalError('independent second draft storage refusal')
        return original(*args,**kwargs)
    monkeypatch.setattr(quant,'_create_experiment',refuse_second)
    r=pair(client,p);assert r.status_code==503,r.text
    assert len(calls)==2 and facts(client)==before


def test_independent_code_identity_change_rejects_previous_preview(client,experiments,monkeypatch):
    a,b=experiments(),experiments();p=preview(client,a,b).json();before=facts(client);identity=quant._source_identity()
    monkeypatch.setattr(quant,'_source_identity',lambda:{**identity,'code_sha256':'f'*64})
    r=pair(client,p);assert r.status_code==409 and facts(client)==before


@pytest.mark.parametrize('role',['viewer','evaluator','research_worker','library_worker'])
def test_independent_read_role_cannot_create_pair(client,experiments,role):
    a,b=experiments(),experiments();p=preview(client,a,b).json();before=facts(client)
    r=pair(client,p,role=role);assert r.status_code==403,r.text
    assert facts(client)==before


def test_independent_invalid_single_report_does_not_hide_valid_column(client,experiments):
    a,b=experiments(),experiments();run_report(client,a);run_report(client,b)
    with database(client.app.state.var_dir) as c:c.execute('UPDATE experiments SET result=? WHERE id=?',('{broken',b['id']))
    v=compare(client,a,b);rows={r['id']:r for r in v['items']}
    assert rows[a['id']]['report_state']=='READY' and rows[a['id']]['metrics']
    assert rows[b['id']]['report_state']=='INVALID' and rows[b['id']]['metrics'] is None
    assert v['comparable'] is False


def test_independent_same_experiment_and_unknown_identity_preview_rejected(client,experiments):
    a=experiments();before=facts(client)
    assert preview(client,a,a).status_code in (409,422)
    assert preview(client,a,{'id':'missing'}).status_code==404
    assert facts(client)==before


@pytest.mark.parametrize('field,value',[('evaluator_version','old-historical-evaluator'),('reference_version_id','another-reference-version'),('frequency','weekly')])
def test_independent_historical_manifest_condition_difference_visible(client,experiments,field,value):
    a,b=experiments(),experiments()
    # Deliberate persisted historical fixture, not a product route to edit manifests.
    with database(client.app.state.var_dir) as c:
        trigger=c.execute("SELECT sql FROM sqlite_master WHERE name='experiment_config_immutable'").fetchone()[0]
        c.execute('DROP TRIGGER experiment_config_immutable')
        m=deepcopy(b['manifest']);m[field]=value
        c.execute('UPDATE experiments SET manifest=?,manifest_hash=? WHERE id=?',(json.dumps(m),digest(m),b['id']))
        c.execute(trigger)
    v=compare(client,a,b);f=next(x for x in v['comparison_fields'] if x['field']==field)
    assert f['status'] in ('DIFFERENT','UNKNOWN') and v['comparable'] is False
    assert next(x for x in f['values'] if x['experiment_id']==b['id'])['value']==value


def test_independent_actual_report_date_axis_difference_is_explicit(client,experiments):
    a,b=experiments(),experiments();run_report(client,a);r=run_report(client,b)
    # Fixed alternative historical report shape, checksummed consistently; no performance claim.
    r['equity_curve']=r['equity_curve'][1:]
    r['result_hash']=digest({k:v for k,v in r.items() if k not in ('result_hash','run_id','generated_at')})
    with database(client.app.state.var_dir) as c:
        c.execute('UPDATE experiments SET result=? WHERE id=?',(json.dumps(r),b['id']))
        c.execute('UPDATE experiment_runs SET result=?,result_hash=? WHERE id=?',(json.dumps(r),r['result_hash'],r['run_id']))
    v=compare(client,a,b)
    assert [x['report_state'] for x in v['items']]==['READY','READY']
    assert next(x for x in v['comparison_fields'] if x['field']=='effective_dates')['status']=='DIFFERENT'
    assert v['comparable'] is False


def test_independent_withdrawal_after_preview_rejects_pair_without_touching_history(client,experiments):
    a,b=experiments(),experiments();p=preview(client,a,b).json()
    withdrawn=write(client,'/data/snapshots/'+a['dataset_id']+'/withdraw',{'reason':'Independent removal of authorization','expected_sha256':a['manifest']['data_hash']})
    assert withdrawn.status_code==201,withdrawn.text
    before=facts(client);r=pair(client,p);assert r.status_code==409 and facts(client)==before


def test_independent_known_same_conditions_allow_inspection_but_not_rank_or_adoption(client):
    from apps.api.data import demo_payload
    from tests.test_reference_data import reference_payload
    data=demo_payload().model_dump(mode="json");ref=write(client,'/data/reference-versions',reference_payload(data));assert ref.status_code==201,ref.text
    data['reference_version_id']=ref.json()['id'];ds=write(client,'/datasets/import',data);assert ds.status_code==201,ds.text
    made=[]
    for strategy in ('cash','momentum'):
        r=write(client,'/experiments',{'name':'Known controlled '+strategy,'dataset_id':ds.json()['id'],'strategy':strategy})
        assert r.status_code==201,r.text
        made.append(r.json());run_report(client,made[-1])
    v=compare(client,*made)
    assert v['comparable'] is True,v
    assert all(f['status']=='MATCH' for f in v['comparison_fields'])
    assert next(f for f in v['method_differences'] if f['field']=='strategy')['status']=='DIFFERENT'
    assert v['conclusion']=='INCONCLUSIVE' and 'ranking' not in v


def test_independent_comparison_policy_source_change_invalidates_preview(client,experiments,monkeypatch):
    from pathlib import Path
    a,b=experiments(),experiments();p=preview(client,a,b).json();before=facts(client)
    original=Path.read_bytes
    def changed_source(path):
        value=original(path)
        return value+b'\n# independent policy revision observation\n' if path.name=='experiment_comparison.py' else value
    monkeypatch.setattr(Path,'read_bytes',changed_source)
    r=pair(client,p);assert r.status_code==409,r.text
    assert facts(client)==before
