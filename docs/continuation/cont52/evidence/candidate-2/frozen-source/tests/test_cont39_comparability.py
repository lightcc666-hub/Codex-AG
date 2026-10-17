"""Author source-bound cards, historical conditions and two-purpose comparison."""
from copy import deepcopy
from pathlib import Path
import json
import pytest
from pydantic import ValidationError
from apps.api import library_comparability as m
from apps.api.core import database
from apps.api.library import CATALOG
from tests.test_library import item,version,post


@pytest.fixture
def source(client):
    i=item(client,external_id='doi:10.1000/cont39-author',source_url='https://example.org/cont39-author')
    text='Author reports China daily stocks; IC 0.01 to 0.02 and net return 0.10 to 0.09 over 2020. Engineering parser success improves from 0.8 to 0.9.'
    v=version(client,i['id'],content=text)
    response=post(client,'/research-items/'+i['id']+'/evidence',{'version_id':v['id'],'anchor':v['segments'][0]['anchor'],'quote':text,'claim':'Bound source conditions and outcomes','claim_type':'AUTHOR_CLAIM'})
    assert response.status_code==201,response.text
    return i,v,response.json()


def body(source,known=False):
    _,v,e=source
    return {'version_id':v['id'],'expected_version':0,'predecessor_id':None,'purpose':'INVESTMENT_RESEARCH',
            'fields':{key:{'status':'REPORTED' if known else 'UNKNOWN','value':'Author-declared fixed condition' if known else None,
                'missing_reason':None if known else 'Not reported in available source','evidence_ids':[e['id']] if known else [],'authority':'SOURCE_REPORTED'} for key in m.FIELDS},
            'reported_metrics':[],'observation':'Source declarations only; no project execution','reason':'Record all known and missing conditions'}


def metric(e,kind,left,right,window='2020'):
    return {'metric':kind,'baseline_value':left,'candidate_value':right,'unit':'ratio','evaluation_window':window,
            'definition':'Source-declared '+kind,'evidence_ids':[e['id']]}


def save(client,source,data):
    response=post(client,'/research-items/'+source[0]['id']+'/comparability-cards',data)
    assert response.status_code==201,response.text
    return response.json()


def test_unknown_stays_null_and_append_preserves_original(client,source):
    first=save(client,source,body(source))
    assert first['fields']['fees']['value'] is None and first['fields']['fees']['status']=='UNKNOWN'
    new=body(source,True);new.update(expected_version=1,predecessor_id=first['id'])
    second=save(client,source,new)
    result=client.get('/api/v1/research-items/'+source[0]['id']+'/comparability-cards').json()
    assert result['head_version']==2 and result['items'][0]==first and result['items'][1]==second
    comparison=client.get('/api/v1/research-comparability',params={'ids':first['id']+','+second['id']}).json()
    assert all(f['status']=='UNKNOWN' for f in comparison['comparison_fields'])
    assert not comparison['ranking_allowed'] and comparison['conclusion']=='INCONCLUSIVE'


def test_negative_source_observation_not_project_success(client,source):
    data=body(source,True);e=source[2]
    data['reported_metrics']=[metric(e,'IC','0.01','0.02'),metric(e,'NET_RETURN','0.10','0.09')]
    first=save(client,source,data)
    assert first['source_reported_observations']==['IC_UP_NET_NOT_IMPROVED']
    assert first['metric_authority']=='SOURCE_REPORTED_NOT_PROJECT_MEASUREMENT'
    data.update(expected_version=1,predecessor_id=first['id'])
    data['reported_metrics'][1]['evaluation_window']='2022'
    second=save(client,source,data)
    assert second['source_reported_observations']==[]
    response=client.get('/api/v1/research-comparability',params={'ids':first['id']+','+second['id']}).json()
    assert next(v for v in response['metric_comparison'] if v['metric']=='NET_RETURN')['status']=='DIFFERENT'


def test_engineering_uses_applicable_metrics_without_investment_return(client,source):
    data=body(source,True);data['purpose']='ENGINEERING_TOOL'
    for key in m.INVESTMENT_FIELDS:data['fields'][key]={'status':'NOT_APPLICABLE','value':None,'missing_reason':'Engineering parser measurement','evidence_ids':[],'authority':'REVIEWER_INTERPRETATION'}
    data['reported_metrics']=[metric(source[2],'PARSE_SUCCESS_RATE','0.8','0.9')]
    card=save(client,source,data)
    assert card['current_eligibility']['eligible'] and card['reported_metrics'][0]['metric']=='PARSE_SUCCESS_RATE'
    assert card['source_reported_observations']==[]


def test_unavailable_original_preserves_history_and_all_unknown_can_record_gap(client,source):
    first=save(client,source,body(source,True))
    (Path(client.app.state.var_dir)/source[1]['path']).write_text('changed synthetic original')
    history=client.get('/api/v1/research-items/'+source[0]['id']+'/comparability-cards')
    assert history.status_code==200 and history.json()['items'][0]['current_eligibility']['status']=='NEEDS_REVIEW'
    data=body(source);data.update(expected_version=1,predecessor_id=first['id'])
    unknown=save(client,source,data)
    assert unknown['source_version_sha256'] is None and not unknown['current_eligibility']['eligible']
    data=body(source,True);data.update(expected_version=2,predecessor_id=unknown['id'])
    failed=post(client,'/research-items/'+source[0]['id']+'/comparability-cards',data)
    assert failed.status_code==409


def test_stale_head_and_cross_version_evidence_never_append(client,source):
    first=save(client,source,body(source))
    stale=post(client,'/research-items/'+source[0]['id']+'/comparability-cards',body(source))
    assert stale.status_code==409
    v2=version(client,source[0]['id'],version='v2',content='New version has different conditions.')
    data=body(source,True);data.update(version_id=v2['id'],expected_version=1,predecessor_id=first['id'])
    bad=post(client,'/research-items/'+source[0]['id']+'/comparability-cards',data)
    assert bad.status_code==409
    with database(client.app.state.var_dir,CATALOG) as c:
        assert c.execute("SELECT COUNT(*) FROM review WHERE json_extract(data,'$.kind')=?",(m.KIND,)).fetchone()[0]==1


@pytest.mark.parametrize('change',['missing','unknown_value','investment_na','nonfinite','wrong_metric'])
def test_strict_model_rejects_ambiguous_or_wrong_track(source,change):
    data=body(source)
    if change=='missing':data['fields'].pop('out_of_sample')
    if change=='unknown_value':data['fields']['fees']['value']='0'
    if change=='investment_na':data['fields']['fees']['status']='NOT_APPLICABLE'
    if change in ('nonfinite','wrong_metric'):data['reported_metrics']=[metric(source[2],'IC' if change=='nonfinite' else 'PARSE_SECONDS','0','NaN' if change=='nonfinite' else '1')]
    with pytest.raises(ValidationError):m.CardInput.model_validate(data)
