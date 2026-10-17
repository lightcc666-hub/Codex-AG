from types import SimpleNamespace
import pytest
from apps.api.models import feature_rows,labelled_splits

def row(symbol,date,close):
    return {'symbol':symbol,'date':date,'open':str(close),'high':str(close),'low':str(close),'close':str(close),'volume':1000,'available_at':date+'T15:00:00+08:00','trade_status':'TRADING'}

def test_quarantine_empty_market_day_does_not_compress_feature_axis():
    dates=['2025-01-02','2025-01-03','2025-01-06','2025-01-07','2025-01-08']
    rows=[row(s,d,i+10) for s in ['SH.600000','SZ.000001'] for i,d in enumerate(dates) if i!=2]
    config=SimpleNamespace(lookback=2,horizon=1,factors=['momentum'])
    compressed=feature_rows(rows,config)[0]
    assert compressed # This demonstrates the old observed-date behavior would bridge the missing session.
    records,actual,observed,excluded=feature_rows(rows,config,session_dates=dates)
    assert actual==dates and records==[] and excluded['window_missing']==8
    assert all((s,dates[2]) not in observed for s in ['SH.600000','SZ.000001'])

def test_single_instrument_gap_does_not_delete_other_instrument_session():
    dates=['2025-01-02','2025-01-03','2025-01-06','2025-01-07','2025-01-08']
    rows=[row(s,d,i+10) for s in ['SH.600000','SZ.000001'] for i,d in enumerate(dates) if not(s=='SH.600000' and i==2)]
    records,actual,observed,excluded=feature_rows(rows,SimpleNamespace(lookback=2,factors=['momentum']),session_dates=dates)
    assert actual==dates and len(records)==3 and {r['symbol'] for r in records}=={'SZ.000001'}
    assert all(r['x'][0]>0 for r in records) and excluded['window_missing']==6

def test_labels_use_original_session_axis_and_drop_missing_execution_prices():
    dates=[f'2025-01-{i:02d}' for i in range(1,21)]
    rows=[row('SH.600000',d,i+10) for i,d in enumerate(dates) if i!=5]
    config=SimpleNamespace(lookback=2,horizon=1,factors=['momentum'])
    records,axis,observed,_=feature_rows(rows,config,session_dates=dates)
    splits,protocol=labelled_splits(records,axis,observed,config)
    assert not any(r['date'] in (dates[3],dates[4]) for r in splits['train'])
    assert all(axis.index(r['label_end'])-axis.index(r['date'])==2 for bucket in splits.values() for r in bucket)

@pytest.mark.parametrize('axis',[['2025-01-03','2025-01-02'],['2025-01-02','2025-01-02'],['2025-01-03']])
def test_invalid_axis_rejected(axis):
    with pytest.raises(Exception) as exc:feature_rows([row('SH.600000','2025-01-02',10)],SimpleNamespace(lookback=2,factors=['momentum']),session_dates=axis)
    assert 'MODEL_SESSION_AXIS' in str(exc.value)

def test_published_child_worker_preserves_parent_axis_and_report(client,app):
    import uuid
    from apps.api import models
    def post(path,body,token=None):
        headers={'Idempotency-Key':str(uuid.uuid4())}
        if token:headers['Authorization']='Bearer '+token
        return client.post('/api/v1'+path,json=body,headers=headers)
    def train(identifier):
        model=post('/model-experiments',{'dataset_id':identifier}).json();queued=post('/model-experiments/'+model['id']+'/runs',{});assert queued.status_code==202,queued.text
        token=app.state.tokens['research_worker'];job=post('/internal/jobs/claim',{'worker_id':'cont10-model'},token).json()['job'];computed=models.execute_model(job['payload'],app.state.var_dir)
        r=post('/internal/jobs/'+job['id']+'/complete',{'worker_id':'cont10-model','fence':job['fence'],'result':computed},token);assert r.status_code==200,r.text
        return client.get('/api/v1/model-experiments/'+model['id']).json()
    parent=post('/datasets/demo',{}).json();before=train(parent['id']);artifact=(app.state.var_dir/before['artifact']['path']).read_bytes()
    dates=sorted({r['date'] for r in models.load_rows(app.state.var_dir,parent['id'])})
    draft=post('/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':[{'symbols':parent['symbols'],'start_date':dates[10],'end_date':dates[10],'fields':['close'],'reason_code':'UNIT_ANOMALY','reason':'合成单位核查'}]});assert draft.status_code==201,draft.text;draft=draft.json()
    checked=post('/data/quarantine-drafts/'+draft['id']+'/validate',{'expected_revision':draft['revision']});assert checked.status_code==200,checked.text;checked=checked.json()
    published=post('/data/snapshots/'+draft['id']+'/publish',{'expected_revision':draft['revision'],'validation_hash':checked['validation_hash']});assert published.status_code<300,published.text;child=published.json()
    assert child['session_dates']==dates and child['row_count']==parent['row_count'] and child['eligible_row_count']==parent['row_count']-len(parent['symbols'])
    after=train(child['id'])
    assert after['training']['count']<before['training']['count'] and after['holdout']['test_reused'] is True
    assert after['split_protocol']['partitions']['train']['end_date']==before['split_protocol']['partitions']['train']['end_date']
    assert (app.state.var_dir/before['artifact']['path']).read_bytes()==artifact
    assert client.get('/api/v1/model-experiments/'+before['id']).json()['result_sha256']==before['result_sha256']
