"""Actual HTTP import -> model worker -> synthetic account -> paper/report chain."""
import base64
import copy
import json
from decimal import Decimal
import pytest
from apps.api.core import digest, database
from apps.api.data import load_rows
from test_sample_inspection import fixture
from test_portfolio_research import ok, post


def payload(values=None):
    sample, reference, license_bytes, declaration = values or fixture()
    return {'name':'checked synthetic research','sample_base64':base64.b64encode(sample).decode(),
        'reference_base64':base64.b64encode(reference).decode(),
        'license_evidence_base64':base64.b64encode(license_bytes).decode(),
        'declaration':declaration,'research_permission':'SELF_AUTHORED_SYNTHETIC_RESEARCH'}


@pytest.mark.parametrize('fault',['permission','source','blank_source','unknown','corrupt','real','viewer'])
def test_rejected_before_publication(client,app,fault):
    body=payload()
    if fault=='permission':body.pop('research_permission')
    if fault=='source':body['declaration']['source_id']=''
    if fault=='blank_source':body['declaration']['source_id']='   '
    if fault=='unknown':body['declaration']['permission_assertion']='UNKNOWN'
    if fault=='corrupt':body['sample_base64']=base64.b64encode(b'corrupt').decode()
    if fault=='real':body['declaration'].update(synthetic=False,permission_assertion='USER_DECLARED_SAMPLE_CHECK_PERMISSION')
    if fault=='viewer':client.headers['Authorization']='Bearer '+app.state.tokens['viewer']
    r=post(client,'/data/checked-sample-imports',body)
    assert r.status_code in (403,409,422),r.text
    with database(app.state.var_dir) as c:
        assert c.execute('SELECT count(*) FROM raw_files').fetchone()[0]==0
        assert c.execute('SELECT count(*) FROM normalization_runs').fetchone()[0]==0
    assert client.get('/api/v1/shadow-accounts').json()['items']==[]


def test_import_is_idempotent_and_binds_original_evidence(client,app):
    body=payload();a=ok(client,'/data/checked-sample-imports',body);b=ok(client,'/data/checked-sample-imports',body)
    assert a['dataset_id']==b['dataset_id'] and b['duplicate']
    assert a['license_authorized'] is False and a['effective_day_increment']==0
    from apps.api.raw_inputs import raw_content
    raw,content=raw_content(app.state.var_dir,a['raw_file_id'])
    assert digest(content)==body['declaration']['sample_sha256']
    assert a['evidence_sha256'] in raw['license']


def test_checked_import_to_actual_paper_run_and_report(client,app,tmp_path):
    from test_walkforward_portfolio_research import prepare_portfolio_plan
    from test_models import train_model
    from test_reference_data import reference_payload
    from apps.api.data import demo_payload
    _,plan,template,dates=prepare_portfolio_plan(client,app,register=False)
    original=demo_payload().model_dump(mode='json',exclude_none=True)
    # Same declared limits as the portfolio fixture, actual uploaded bytes.
    for r in original['rows']:
        r['limit_up_price']=str((Decimal(r['high'])*Decimal('1.2')).quantize(Decimal('.01')))
        r['limit_down_price']=str((Decimal(r['low'])*Decimal('.8')).quantize(Decimal('.01')))
        r['amount']=str(Decimal(r['close'])*r['volume'])
    ref=json.dumps(reference_payload(original),ensure_ascii=False).encode()
    license_bytes=b'Self authored synthetic data; offline inspection and synthetic paper research permitted.'
    def imported(rows,name):
        sample=json.dumps(rows).encode();spec=fixture()[3]
        spec.update(source_id='self-authored-paper-journey',sample_sha256=digest(sample),reference_sha256=digest(ref),
            license_evidence_sha256=digest(license_bytes),units={'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'})
        body=payload((sample,ref,license_bytes,spec));body['name']=name
        return ok(client,'/data/checked-sample-imports',body)
    training=imported([r for r in original['rows'] if r['date']<=dates[29]],'past training')
    observation=imported(original['rows'],'paper observations')
    trained=train_model(client,app,{'name':'checked sample model','dataset_id':training['dataset_id'],
        'factors':['momentum'],'lookback':2,'horizon':1,'candidate_alphas':[.1,1.]})
    assert trained.status_code==200 and trained.json()['status']=='COMPLETED',trained.text
    account=ok(client,'/shadow-accounts',{'name':'checked sample paper','mode':'BACKFILL','initial_cash':'100000'})
    policy=ok(client,'/report-policies',{'enabled_periods':['DAILY'],'timezone':'Asia/Shanghai','week_boundary':'MONDAY',
        'month_boundary':'CALENDAR_MONTH','valuation_cutoff':'16:00:00','fee_basis':'AFTER_COST','cashflow_method':'SEGMENTED_TWR','delivery_scope':'IN_APP'})
    pf=plan['portfolio']
    strategy=ok(client,'/shadow-strategies',{'name':'checked sample strategy','account_id':account['id'],
        'model_experiment_id':trained.json()['id'],**{k:pf[k] for k in ('policy_id','rules_id','action_version_id','flow_version_id')},
        'reference_version_id':observation['reference_version_id'],'report_policy_id':policy['id'],
        'daily_schedule':{'start_date':dates[62],'end_date':dates[67],'scheduled_time':'16:00','latest_decision_time':'18:00',
            'late_policy':'DEFER','max_data_age_seconds':7200,'max_sessions':6},'schedule_policy':pf['schedule'],'exit_policy':pf['exit_policy']})
    ok(client,'/shadow-observations',{'strategy_version':strategy['id'],'snapshot_id':observation['dataset_id']})
    for day in dates[62:64]:
        result=ok(client,'/shadow-runs',{'strategy_version':strategy['id'],'trade_date':day})
        assert result['status']=='COMPLETED',result
    assert result['result']['canonical_fills']
    repeat=ok(client,'/shadow-runs',{'strategy_version':strategy['id'],'trade_date':dates[63]})
    assert repeat==result
    runs=client.get('/api/v1/daily-runs',params={'strategy_version':strategy['id']}).json()['items'];assert len(runs)==2
    report=ok(client,'/reports',{'strategy_version':strategy['id'],'period':'DAILY','period_date':dates[63]})
    assert client.get('/api/v1/shadow-reports/'+report['id']).json()==report
    review=ok(client,'/shadow-reviews',{'strategy_version':strategy['id']})
    assert review['content']['effective_real_observation_days']==0
    (tmp_path/'journey-receipt.json').write_text(json.dumps({'training_dataset_id':training['dataset_id'],
        'observation_dataset_id':observation['dataset_id'],'model_status':trained.json()['status'],
        'account_id':account['id'],'mode':'BACKFILL','daily_runs':len(runs),
        'fill_count':len(result['result']['canonical_fills']),'report_id':report['id'],
        'duplicate_run_unchanged':repeat==result,'effective_real_days':0,'live_authorized':False},indent=2))


@pytest.mark.parametrize('fault',['missing','corrupt'])
def test_runtime_rejects_lost_checked_evidence(client,app,fault):
    from apps.api.shadow_admission import admit_snapshot
    from fastapi import HTTPException
    value=ok(client,'/data/checked-sample-imports',payload())
    assert admit_snapshot(app.state.var_dir,value['dataset_id'])['synthetic']
    evidence=app.state.var_dir/'raw_inputs'/(value['evidence_sha256']+'.bin')
    if fault=='missing':evidence.unlink()
    else:evidence.write_bytes(b'corrupt synthetic fixture')
    with pytest.raises(HTTPException) as exc:admit_snapshot(app.state.var_dir,value['dataset_id'])
    assert exc.value.status_code==409


def test_changed_units_cannot_reuse_checked_permission(client,app):
    from apps.api.shadow_admission import admit_snapshot
    from fastapi import HTTPException
    a=ok(client,'/data/checked-sample-imports',payload())
    b=ok(client,'/data/normalization-runs',{'name':'wrong units','raw_file_id':a['raw_file_id'],
        'reference_version_id':a['reference_version_id'],'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'}})
    with pytest.raises(HTTPException) as e:admit_snapshot(app.state.var_dir,b['dataset_id'])
    assert e.value.status_code==409
