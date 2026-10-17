"""Independent API admission, immutable history and no-database reconstruction checks."""
from copy import deepcopy
import sqlite3
import pytest
from apps.api.core import digest
from apps.api.research_report_governance import identity
from apps.api.research_report_replay import replay_report_bundle
from test_cont42_report_governance import prepared,POLICY
from test_portfolio_research import ok,post


@pytest.mark.parametrize('role',['viewer','research_worker','library_worker','evaluator'])
def test_report_policy_write_has_no_role_expansion(client,app,role):
    response=post(client,'/research-report-policies',POLICY,app,role)
    assert response.status_code==403


def test_stale_binding_and_preview_cannot_overwrite_history(client,app):
    plan,policy,binding,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    first=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    disabled=ok(client,'/research-report-policies',{**POLICY,'enabled_periods':['DAILY']})
    stale=post(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':disabled['id'],'expected_head_sha256':None,'reason':'stale writer'})
    assert stale.status_code==409 and stale.json()['error']['code']=='REPORT_POLICY_CHANGED'
    current=ok(client,'/walk-forward-plans/'+plan['id']+'/report-policy',{'policy_id':disabled['id'],'expected_head_sha256':binding['head_sha256'],'reason':'disable weekly retaining original'})
    assert all(current['items'][0][k]==binding['items'][0][k] for k in ('id','content','content_sha256'))
    rejected=post(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    assert rejected.status_code==409 and rejected.json()['error']['code']=='REPORT_SOURCE_CHANGED'
    stopped=ok(client,'/research-reports/preview',body)
    assert stopped['status']=='DISABLED'
    assert ok(client,'/research-reports',{**body,'expected_preview_sha256':stopped['preview_sha256']})=={'status':'DISABLED','new_report_generated':False}
    retained=client.get('/api/v1/research-reports/'+first['id']).json()
    assert all(retained[k]==first[k] for k in ('id','content','content_sha256'))
    rows=client.get('/api/v1/research-reports').json()
    assert first['id'] in str(rows)


def test_external_sha_and_no_database_fresh_training(client,app,monkeypatch):
    import apps.api.research_training_replay as training
    _,_,_,body=prepared(client,app)
    preview=ok(client,'/research-reports/preview',body)
    report=ok(client,'/research-reports',{**body,'expected_preview_sha256':preview['preview_sha256']})
    response=client.get('/api/v1/research-reports/'+report['id']+'/bundle');assert response.status_code==200,response.text
    envelope=response.json(); before=deepcopy(envelope); frozen=envelope['bundle']['training_envelope']['bundle']
    kwargs=dict(expected_sha256=envelope['bundle_sha256'],current_identity={'report':identity(),'training':frozen['code_identity']},current_environment=frozen['environment'])
    tampered=deepcopy(envelope);tampered['bundle']['report']['content']['total_return']='123'
    tampered['bundle']['report']['content_sha256']=digest(tampered['bundle']['report']['content'])
    tampered['bundle_sha256']=digest(tampered['bundle'])
    assert replay_report_bundle(tampered,**kwargs)['difference_category']=='BUNDLE_INTEGRITY_ERROR'
    # Even with a newly supplied outer SHA, cross-source policy bindings cannot be fabricated.
    wrong=deepcopy(envelope);wrong['bundle']['source']['plan_id']='../../original.sqlite'
    wrong['bundle_sha256']=digest(wrong['bundle'])
    assert replay_report_bundle(wrong,**{**kwargs,'expected_sha256':wrong['bundle_sha256']})['difference_category']=='REPORT_SOURCE_BINDING_ERROR'
    calls=[];original=training.run_walkforward
    def refit(*args,**kw):calls.append(True);return original(*args,**kw)
    def forbidden_database(*args,**kw):raise AssertionError('Reconstruction attempted original or new SQLite database')
    with monkeypatch.context() as patch:
        patch.setattr(training,'run_walkforward',refit);patch.setattr(sqlite3,'connect',forbidden_database)
        reconstructed=replay_report_bundle(envelope,**kwargs)
        fabricated=replay_report_bundle(tampered,**{**kwargs,'expected_sha256':tampered['bundle_sha256']})
    assert fabricated['status']=='DIFFERENT' and fabricated['difference_category']=='SUBSTANTIVE_LOGIC_DIFFERENCE'
    assert len(calls)==2 and reconstructed['status']=='EXACT',reconstructed
    assert reconstructed['development_training_reconstructed'] is True
    assert reconstructed['whole_experiment_reconstructed'] is False
    assert reconstructed['live_authorized'] is False
    assert {'FINAL','GOVERNANCE_HISTORY','RESEARCH_ADMISSION'}<=set(reconstructed['not_reconstructed'])
    assert all(v['status']=='MATCH' for v in reconstructed['checks'].values())
    assert envelope==before
