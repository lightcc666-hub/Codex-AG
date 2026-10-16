"""Independent causal action goldens and adversarial source/revision boundaries."""
import copy
from decimal import Decimal
import pytest
from fastapi import HTTPException
from apps.api.core import digest
from apps.api.research_adjustments import adjusted_window, adjusted_label
from tests.test_research_adjustments import fixture


def window(args, cutoff='2025-01-07T23:59:59+08:00'):
    rows, view, sources, axis = args
    return adjusted_window(rows, view, sources, decision_time=cutoff, session_dates=axis)


def test_neutral_dividend_bonus_chain_preserves_raw_values_and_registered_volume_units():
    args = fixture(); original = copy.deepcopy(args[0]); result = window(args)
    assert list(map(Decimal,result['research_closes'])) == [1,1,1]
    assert list(map(Decimal,result['step_gross_returns'])) == [1,1]
    assert list(map(Decimal,result['volumes_current_share_units'])) == [125000,125000,100000]
    assert args[0] == original
    assert result['purpose'] == 'RESEARCH_FEATURE_ONLY'


def test_cash_retained_label_is_not_reinvested_feature_and_ex_open_gets_no_old_dividend():
    rows,view,sources,axis = fixture();key=next(iter(sources))
    sources[key]['actions']=sources[key]['actions'][:1];view['factors']=view['factors'][:1]
    view['action_versions'][0]['version_sha256']=digest(sources[key])
    rows[-1].update(open='11',close='11',high='12',low='10')
    features=window((rows,view,sources,axis))
    label=adjusted_label(rows,view,sources,label_available_at='2025-01-07T23:59:59+08:00',session_dates=axis)
    assert Decimal(features['research_closes'][-1])-1 == Decimal('.1')
    assert abs(Decimal(label['gross_return'])-Decimal(1)/12)<Decimal('1e-27')
    ex_entry=adjusted_label(rows[1:],view,sources,label_available_at='2025-01-07T23:59:59+08:00',session_dates=axis)
    assert Decimal(ex_entry['gross_return'])==Decimal('.1')
    assert Decimal(ex_entry['gross_cash_entitlement'])==0


@pytest.mark.parametrize('problem',['missing_factor','late_factor','wrong_purpose','wrong_cash','missing_marker_event'])
def test_missing_or_inconsistent_adjustment_cannot_default_to_one(problem):
    rows,view,sources,axis=fixture();key=next(iter(sources))
    if problem=='missing_factor':view['factors']=view['factors'][1:]
    elif problem=='late_factor':view['factors'][0]['known_at']='2025-01-08T00:00:00+08:00'
    elif problem=='wrong_purpose':rows[0]['price_type']='forward_adjusted'
    elif problem=='wrong_cash':view['factors'][0]['cash_per_old_share']='0'
    else:
        sources[key]['actions']=[];view['factors']=[];view['action_versions'][0]['version_sha256']=digest(sources[key]);rows[1]['company_action']='DIVIDEND'
    with pytest.raises(HTTPException):window((rows,view,sources,axis))


def test_future_revision_does_not_change_old_feature_identity_or_raw_rows():
    args=fixture();base=window(args);rows,view,sources,axis=args;old=next(iter(sources))
    newer=copy.deepcopy(sources[old]);newer['id']='later';newer['version']=2
    action=newer['actions'][0];action.update(cash_per_share='3',available_at='2025-01-08T12:00:00+08:00')
    sources['later']=newer;view['action_versions'].append({'version_id':'later','version_sha256':digest(newer)})
    view['factors'].append({**view['factors'][0],'revision':2,'supersedes_revision':1,'known_at':'2025-01-08T12:00:00+08:00','action_version_id':'later','action_sha256':digest(action),'cash_per_old_share':'3'})
    assert window(args)==base
    assert window(args,'2025-01-08T23:59:59+08:00')['effective_sha256']!=base['effective_sha256']


def test_earlier_empty_coverage_cannot_launder_a_future_source_version_factor():
    rows,view,sources,axis=fixture();key=next(iter(sources))
    early=copy.deepcopy(sources[key]);early['id']='earlier-coverage';early['actions']=[]
    sources['earlier-coverage']=early
    view['action_versions'].append({'version_id':'earlier-coverage','version_sha256':digest(early)})
    # Even though individual event timestamps are early, this source version is unavailable.
    sources[key]['available_at']='2025-01-08T12:00:00+08:00'
    view['action_versions'][0]['version_sha256']=digest(sources[key])
    with pytest.raises(HTTPException):window((rows,view,sources,axis))


def source_fixture(client):
    from tests.test_portfolio_research import ok
    _,_,versions,_=fixture()
    return ok(client,'/portfolio-actions',next(iter(versions.values())))


def test_source_restore_preserves_history_and_stale_withdrawal_cannot_start_new_cycle(client,app):
    from tests.test_portfolio_research import post,ok
    from apps.api.research_views import source_status
    source=source_fixture(client);sid=source['id'];original=copy.deepcopy(source['content'])
    body={'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'independent synthetic source review'}
    withdrawn=ok(client,f'/portfolio-actions/{sid}/withdraw',body)
    assert withdrawn['source_review']['status']=='WITHDRAWN'
    restored=ok(client,f'/portfolio-actions/{sid}/restore',{**body,'expected_version':1})
    assert restored['source_review']['status']=='ACTIVE' and restored['source_review']['ever_withdrawn']
    assert len(restored['source_review']['events'])==2
    assert post(client,f'/portfolio-actions/{sid}/withdraw',body).status_code==409
    assert source_status(app.state.var_dir,sid)['version']==2
    assert client.get(f'/api/v1/portfolio-actions/{sid}').json()['content']==original


@pytest.mark.parametrize('role',['researcher','research_worker','viewer'])
def test_source_governance_is_server_owner_only(client,app,role):
    from tests.test_portfolio_research import post
    source=source_fixture(client)
    body={'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'unauthorized fixture'}
    assert post(client,f"/portfolio-actions/{source['id']}/withdraw",body,app,role).status_code==403
    assert post(client,'/research-adjustment-versions',{},app,role).status_code==403


def test_source_event_payload_corruption_is_detected_without_changing_historical_action(client,app):
    import json
    from apps.api.core import database
    from apps.api.research_views import source_status
    from tests.test_portfolio_research import ok
    source=source_fixture(client);sid=source['id']
    ok(client,f'/portfolio-actions/{sid}/withdraw',{'expected_sha256':source['content_sha256'],'expected_version':0,'reason':'original reason'})
    with database(app.state.var_dir) as conn:
        conn.execute('DROP TRIGGER research_source_event_update')
        row=conn.execute('SELECT payload FROM research_action_source_events WHERE source_id=?',(sid,)).fetchone()
        payload=json.loads(row[0]);payload['reason']='tampered reason'
        conn.execute('UPDATE research_action_source_events SET payload=? WHERE source_id=?',(json.dumps(payload),sid))
    with pytest.raises(HTTPException) as error:source_status(app.state.var_dir,sid)
    assert error.value.detail['code']=='RESEARCH_SOURCE_HISTORY_INTEGRITY'
    assert client.get(f'/api/v1/portfolio-actions/{sid}').json()['content']==source['content']


@pytest.mark.parametrize('day',['2025-01-04','2025-01-06'])
def test_open_and_closed_calendar_facts_must_be_known_at_sample_cutoff(day):
    from apps.api.research_adjustments import build_adjustment_context
    from tests.test_portfolio_actions import setup
    rows,view,sources,axis=fixture();ref=setup()[0][4]
    next(e for e in ref['calendar'] if e['exchange']=='SH' and e['date']==day)['available_at']='2025-01-08T12:00:00+08:00'
    context=build_adjustment_context(view,sources,ref)
    with pytest.raises(HTTPException) as error:window((rows,context,{},axis))
    assert error.value.detail['code']=='ADJUSTMENT_CALENDAR_PIT'


def test_feature_availability_includes_used_no_event_source_coverage_declaration():
    from datetime import datetime
    rows,view,sources,axis=fixture();key=next(iter(sources))
    sources[key]['actions']=[];view['factors']=[]
    sources[key]['available_at']='2025-01-07T18:00:00+08:00'
    view['action_versions'][0]['version_sha256']=digest(sources[key])
    result=window((rows,view,sources,axis))
    assert datetime.fromisoformat(result['available_at'])>=datetime.fromisoformat(sources[key]['available_at'])


def test_actual_two_model_jobs_future_action_revision_preserves_fitted_parameters(client,app):
    from tests.test_adjusted_models import adjusted_fixture
    from tests.test_models import train_model
    from tests.test_portfolio_research import ok
    dataset,source,view,dates,spec=adjusted_fixture(client)
    first=train_model(client,app,{'dataset_id':dataset['id'],'research_view_id':view['id']}).json()
    assert first['status']=='COMPLETED'
    old=client.get('/api/v1/model-experiments/'+first['id']+'/artifact').json()
    future=copy.deepcopy(source['content']);future.update(id='future-authoritative-correction',version=2,available_at='2030-01-01T12:00:00+08:00')
    future['actions'][0].update(cash_per_share='100',available_at='2030-01-01T12:00:00+08:00')
    later=ok(client,'/portfolio-actions',future);new=copy.deepcopy(spec);new.update(id='future-comparison-view',version=2)
    new['action_versions'].append({'version_id':later['id'],'version_sha256':later['content_sha256']})
    new['factors'].append({**new['factors'][0],'revision':2,'supersedes_revision':1,'known_at':'2030-01-01T12:00:00+08:00','action_version_id':later['id'],'action_sha256':digest(later['content']['actions'][0]),'cash_per_old_share':'100'})
    secondview=ok(client,'/research-adjustment-versions',{**new,'dataset_id':dataset['id']})
    second=train_model(client,app,{'dataset_id':dataset['id'],'research_view_id':secondview['id']}).json()
    assert second['status']=='COMPLETED'
    actual=client.get('/api/v1/model-experiments/'+second['id']+'/artifact').json()
    assert actual['parameters']==old['parameters']
    assert client.get('/api/v1/model-experiments/'+first['id']+'/artifact').json()==old
    assert actual['research_view_snapshot']['id']!=old['research_view_snapshot']['id']


def test_missing_factor_blocks_actual_model_job_and_artifact_publication(client,app):
    from tests.test_adjusted_models import adjusted_fixture
    from tests.test_models import train_model
    from tests.test_portfolio_research import ok
    dataset,source,view,dates,spec=adjusted_fixture(client)
    invalid=copy.deepcopy(spec);invalid.update(id='missing-factor-view',factors=[])
    bad=ok(client,'/research-adjustment-versions',{**invalid,'dataset_id':dataset['id']})
    result=train_model(client,app,{'dataset_id':dataset['id'],'research_view_id':bad['id']}).json()
    assert result['status']=='FAILED'
    response=client.get('/api/v1/model-experiments/'+result['id']+'/artifact')
    assert response.status_code==409


def test_prediction_cannot_rehash_away_wrong_factor_dependency(client,app):
    from tests.test_adjusted_models import adjusted_fixture
    from tests.test_models import train_model
    from tests.test_portfolio_research import ok
    from apps.api.prediction_lineage import read_prediction,_validate
    dataset,source,view,dates,spec=adjusted_fixture(client)
    # Put the event in a legal prediction window after training/selection labels.
    changed=copy.deepcopy(source['content']);changed['id']='prediction-window-action'
    changed['actions'][0].update(record_date=dates[64],ex_date=dates[65],pay_date=dates[66])
    source=ok(client,'/portfolio-actions',changed)
    spec['id']='prediction-window-view'
    spec['action_versions']=[{'version_id':source['id'],'version_sha256':source['content_sha256']}]
    spec['factors'][0].update(action_version_id=source['id'],action_sha256=digest(source['content']['actions'][0]))
    view=ok(client,'/research-adjustment-versions',{**spec,'dataset_id':dataset['id']})
    trained=train_model(client,app,{'dataset_id':dataset['id'],'research_view_id':view['id']}).json()
    batch=ok(client,f"/model-experiments/{trained['id']}/predict",{'dataset_id':dataset['id'],'research_view_id':view['id'],'as_of':dates[68]+'T23:59:59+08:00'})
    payload,_=read_prediction(app.state.var_dir,batch['batch_id']);lineage=copy.deepcopy(payload['lineage'])
    f=next(f for f in lineage['features'] if f['research_adjustment']['selected_factors'])
    f['research_adjustment']['selected_factors'][0]['cash_per_old_share']='999'
    fake=f['research_adjustment'];fake['effective_sha256']=digest({k:v for k,v in fake.items() if k!='effective_sha256'})
    f['feature_sha256']=digest({'feature_order':f['feature_order'],'values':f['raw_values'],'inputs':f['feature_inputs'],'rows':f['row_references'],'research_adjustment':fake})
    with pytest.raises(HTTPException) as error:_validate(app.state.var_dir,payload['batch'],lineage)
    assert error.value.status_code==409
    assert client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage').status_code==200
