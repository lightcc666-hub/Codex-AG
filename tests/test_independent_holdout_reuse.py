"""Independent retained-exposure checks with synthetic API fixtures only."""
from apps.api.research_access import _read
from tests.test_walkforward_research import prepare_plan,development,selection
from tests.test_portfolio_research import post,ok


def test_final_requires_frozen_selection_and_repeat_cancel_retains_one_reservation(client,app):
    plan,body,data,dates=prepare_plan(client,app)
    path='/walk-forward-plans/'+plan['id']
    denied=post(client,path+'/final-evaluations',{'selection_id':'unfrozen'})
    assert denied.status_code==409
    assert not any(e['kind']=='FINAL_ACCESS_RESERVED' for e in _read(app.state.var_dir)[1])
    report,_=development(client,app,plan)
    frozen=selection(client,plan,report)
    repeated_selection=post(client,path+'/selections',{'expected_development_report_sha256':report['content_sha256'],'reason':'try selecting again'})
    assert repeated_selection.status_code==409
    first=ok(client,path+'/final-evaluations',{'selection_id':frozen['id']})
    ok(client,'/jobs/'+first['id']+'/cancel',{})
    second=ok(client,path+'/final-evaluations',{'selection_id':frozen['id']})
    assert second['id']==first['id'] and second['status']=='CANCELLED'
    events=_read(app.state.var_dir)[1]
    assert len([e for e in events if e['kind']=='FINAL_ACCESS_RESERVED' and e['plan_id']==plan['id']])==1
    detail=client.get('/api/v1'+path).json()
    assert detail['access_state']['fresh_unbiased_evidence'] is False
    assert detail['access_state']['blind_test'] is False


def test_cancelled_other_snapshot_reservation_updates_old_model_without_rewriting_report(client,app):
    import json
    from apps.api import models
    from apps.api.core import database
    from apps.api.data import demo_payload
    from tests.test_models import train_model,post as mp
    ds=mp(client,'/datasets/demo',{}).json()
    first=train_model(client,app,{'dataset_id':ds['id']}).json()
    assert first['holdout']['test_reused'] is False
    assert first['current_holdout_exposure']['current_reuse_detected'] is False
    frozen=models._detail(app.state.var_dir,first['id'])
    raw=demo_payload().model_dump(mode='json');raw['source']='same-period-different-source'
    other=mp(client,'/datasets/import',raw).json();assert other['id']!=ds['id']
    second=mp(client,'/model-experiments',{'dataset_id':other['id']}).json()
    job=mp(client,'/model-experiments/'+second['id']+'/runs',{}).json()
    cancelled=mp(client,'/jobs/'+job['id']+'/cancel',{});assert cancelled.status_code==200
    again=client.get('/api/v1/model-experiments/'+first['id']).json()
    overlay=again['current_holdout_exposure']
    assert overlay['current_reuse_detected'] is True and overlay['other_model_reservations']==1
    assert overlay['other_model_accesses'][0]['experiment_id']==second['id']
    assert overlay['blind_test'] is False and overlay['fresh_unbiased_evidence'] is False
    assert again['holdout']==first['holdout'] and again['result_sha256']==first['result_sha256']
    assert models._detail(app.state.var_dir,first['id'])==frozen


def test_missing_own_is_unknown_and_corrupt_chain_never_clean(app):
    import json
    import pytest
    from fastapi import HTTPException
    from apps.api.core import database
    from apps.api.research_access import model_exposure,record_event
    unknown=model_exposure(app.state.var_dir,'nonexistent','missing')
    assert unknown['status']=='HISTORY_UNAVAILABLE' and unknown['current_reuse_detected'] is None
    assert unknown['blind_test'] is False
    record_event(app.state.var_dir,'DATA_READ',dataset_id='synthetic',start_date='2025-01-01',end_date='2025-02-01')
    with database(app.state.var_dir) as c:
        c.execute('DROP TRIGGER research_access_update')
        c.execute("UPDATE research_access_events SET sha256=?",('0'*64,))
    with pytest.raises(HTTPException) as exc:model_exposure(app.state.var_dir,'nonexistent','missing')
    assert exc.value.status_code==409 and exc.value.detail['code']=='RESEARCH_ACCESS_HISTORY_INTEGRITY'


def test_walkforward_overlap_counts_but_disjoint_reservation_does_not(app):
    from apps.api.core import database
    from apps.api.research_access import model_exposure,record_event
    with database(app.state.var_dir) as c:
        c.execute('INSERT INTO model_holdout_access VALUES(?,?,?,?,?,?,?,?,?)',('own','exp','ds','sha','2025-01-01','2025-01-31','2025-02-01',-1,'reserved_before_worker_read'))
    record_event(app.state.var_dir,'FINAL_ACCESS_RESERVED',plan_id='unrelated',start_date='2025-02-01',end_date='2025-03-01')
    assert model_exposure(app.state.var_dir,'exp','own')['current_reuse_detected'] is False
    record_event(app.state.var_dir,'DEVELOPMENT_ACCESS_RESERVED',plan_id='overlap',start_date='2024-12-01',end_date='2025-01-01')
    current=model_exposure(app.state.var_dir,'exp','own')
    assert current['walkforward_reservations']==1 and current['current_reuse_detected'] is True
    assert current['other_model_reservations']==0


def test_deleted_chain_bound_legacy_row_cannot_hide_reuse(app):
    import pytest
    from fastapi import HTTPException
    from apps.api.core import database
    from apps.api.research_access import model_exposure,record_event
    with database(app.state.var_dir) as c:
        for identifier in ('a','b'):
            c.execute('INSERT INTO model_holdout_access VALUES(?,?,?,?,?,?,?,?,?)',(identifier,'exp-'+identifier,'ds-'+identifier,'sha','2025-01-01','2025-01-31','2025-02-01',-1,'reserved_before_worker_read'))
    for identifier in ('a','b'):
        record_event(app.state.var_dir,'LEGACY_MODEL_ACCESS_RESERVED',dataset_id='ds-'+identifier,start_date='2025-01-01',end_date='2025-01-31',details={'experiment_id':'exp-'+identifier,'legacy_access_id':identifier})
    assert model_exposure(app.state.var_dir,'exp-a','a')['current_reuse_detected'] is True
    with database(app.state.var_dir) as c:c.execute("DELETE FROM model_holdout_access WHERE id='b'")
    with pytest.raises(HTTPException) as exc:model_exposure(app.state.var_dir,'exp-a','a')
    assert exc.value.status_code==409
