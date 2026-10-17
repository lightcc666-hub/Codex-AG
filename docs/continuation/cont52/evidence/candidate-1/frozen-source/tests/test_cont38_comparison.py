"""Author goldens: actual deterministic reports and no-process paired reevaluation."""
from copy import deepcopy
import json
import pytest
from fastapi import HTTPException
from apps.api import quant
from apps.api.core import database
from tests.test_document_jobs import write


@pytest.fixture
def pair(client):
    data=write(client,'/datasets/demo');assert data.status_code==201,data.text
    def create(name,**kwargs):
        response=write(client,'/experiments',{'name':name,'dataset_id':data.json()['id'],**kwargs})
        assert response.status_code==201,response.text
        return response.json()
    return create('baseline',strategy='cash'),create('candidate',strategy='momentum',commission_rate='0.002',initial_cash='20000.00')


def preview(client,pair):
    response=client.get('/api/v1/experiments/reevaluation-preview',params={'baseline_id':pair[0]['id'],'candidate_id':pair[1]['id']})
    assert response.status_code==200,response.text
    return response.json()


def body(p):return {key:p[key] for key in ('baseline_id','candidate_id','baseline_manifest_hash','candidate_manifest_hash','preview_hash')}


def compare(client,pair):
    response=client.get('/api/v1/experiments/compare',params={'ids':','.join(e['id'] for e in pair)})
    assert response.status_code==200,response.text
    return response.json()


def publish(client,e):
    payload={'experiment_id':e['id']}
    result=quant.execute_backtest(payload,client.app.state.var_dir)
    return quant.publish_backtest(payload,result,client.app.state.var_dir)


def test_drafts_preserved_unknown_axes_and_costs_different(client,pair):
    result=compare(client,pair)
    assert len(result['items'])==2 and all(i['metrics'] is None and i['report_state']=='NOT_AVAILABLE' for i in result['items'])
    fields={f['field']:f for f in result['comparison_fields']}
    assert fields['effective_dates']['status']=='UNKNOWN' and fields['reference_version_id']['status']=='UNKNOWN'
    assert fields['commission_rate']['status']=='DIFFERENT' and fields['initial_cash']['status']=='DIFFERENT'
    assert result['comparable'] is False and result['conclusion']=='INCONCLUSIVE'
    assert next(f for f in result['method_differences'] if f['field']=='strategy')['status']=='DIFFERENT'


def test_actual_report_and_failed_job_both_retained(client,pair):
    report=publish(client,pair[0])
    queued=write(client,'/experiments/'+pair[1]['id']+'/runs');assert queued.status_code==202
    with database(client.app.state.var_dir) as c:
        c.execute("UPDATE jobs SET status='FAILED',error='synthetic research failure' WHERE id=?",(queued.json()['id'],))
    result=compare(client,pair)
    assert result['items'][0]['report_state']=='READY' and result['items'][0]['metrics']==report['metrics']
    assert result['items'][1]['status']=='FAILED' and result['items'][1]['metrics'] is None
    assert result['items'][1]['manifest_hash']==pair[1]['manifest_hash']


def test_invalid_report_is_not_trusted_or_hides_other_column(client,pair):
    publish(client,pair[0]);publish(client,pair[1])
    with database(client.app.state.var_dir) as c:
        c.execute('UPDATE experiments SET result=? WHERE id=?',('{broken json',pair[0]['id']))
    result=compare(client,pair)
    assert result['items'][0]['report_state']=='INVALID' and result['items'][0]['metrics'] is None
    assert result['items'][1]['report_state']=='READY' and len(result['items'])==2


def test_preview_creates_pair_explicitly_no_jobs_preserves_old_report(client,pair):
    old=publish(client,pair[0]);p=preview(client,pair)
    assert 'experiment_comparison.py' in pair[0]['manifest']['code_modules']
    assert p['candidate']['effective_config']['commission_rate']==pair[0]['config']['commission_rate']
    assert p['candidate']['effective_config']['strategy']==pair[1]['config']['strategy']
    with database(client.app.state.var_dir) as c:before=c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]
    response=write(client,'/experiments/reevaluations',body(p));assert response.status_code==201,response.text
    created=response.json()
    for role in ('baseline','candidate'):
        assert created[role]['status']=='DRAFT' and created[role]['id'] not in [e['id'] for e in pair]
        assert created[role]['manifest']['reevaluation_lineage']=={**created['lineage'],'role':role.upper()}
        assert created[role]['manifest']['evaluator_version']==quant.EVALUATOR_VERSION
    with database(client.app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==before
        assert json.loads(c.execute('SELECT result FROM experiments WHERE id=?',(pair[0]['id'],)).fetchone()[0])==old
        assert c.execute('SELECT COUNT(*) FROM experiments').fetchone()[0]==4
    new_comparison=compare(client,[created['baseline'],created['candidate']])
    assert not new_comparison['comparable']


def test_preview_code_identity_change_rejects_without_pair(client,pair,monkeypatch):
    p=preview(client,pair);original=quant._source_identity
    monkeypatch.setattr(quant,'_source_identity',lambda:{**original(),'code_sha256':'f'*64})
    response=write(client,'/experiments/reevaluations',body(p))
    assert response.status_code==409 and response.json()['error']['code']=='REEVALUATION_PREVIEW_CHANGED'
    with database(client.app.state.var_dir) as c:assert c.execute('SELECT COUNT(*) FROM experiments').fetchone()[0]==2


def test_second_insert_failure_rolls_back_first(client,pair,monkeypatch):
    p=preview(client,pair);original=quant._create_experiment;calls=[]
    def injected(*args,**kwargs):
        result=original(*args,**kwargs);calls.append(result['id'])
        if len(calls)==2:raise HTTPException(409,{'code':'SYNTHETIC_PAIR_WRITE_FAILURE'})
        return result
    monkeypatch.setattr(quant,'_create_experiment',injected)
    response=write(client,'/experiments/reevaluations',body(p));assert response.status_code==409
    assert len(calls)==2
    with database(client.app.state.var_dir) as c:
        assert c.execute('SELECT COUNT(*) FROM experiments').fetchone()[0]==2
        assert c.execute('SELECT COUNT(*) FROM jobs').fetchone()[0]==0


def test_unknown_fields_and_same_identity_rejected(client,pair):
    p=preview(client,pair)
    response=write(client,'/experiments/reevaluations',{**body(p),'metrics':{'total_return':'99'}})
    assert response.status_code==422
    response=client.get('/api/v1/experiments/reevaluation-preview',params={'baseline_id':pair[0]['id'],'candidate_id':pair[0]['id']})
    assert response.status_code==422
