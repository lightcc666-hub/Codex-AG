"""Independent exclusion, ancestry, eligibility and immutable-history probes."""
import json
import uuid
import pytest
from pathlib import Path
from apps.api.core import database,digest


def post(client,path,body=None):
    return client.post('/api/v1'+path,json=body or {},headers={'Idempotency-Key':str(uuid.uuid4())})


@pytest.mark.parametrize('whole_market',[True,False])
def test_excluded_day_cannot_compress_feature_or_label_session_axis(whole_market):
    from apps.api.data import demo_payload
    from apps.api.models import ModelExperiment,feature_rows,labelled_splits
    rows=demo_payload().model_dump(mode='json')['rows'];axis=sorted({r['date'] for r in rows})
    symbol=sorted({r['symbol'] for r in rows})[0];gap=axis[20]
    selected=[r for r in rows if not(r['date']==gap and(whole_market or r['symbol']==symbol))]
    config=ModelExperiment(dataset_id='ds_'+'a'*24,lookback=2,horizon=1)
    records,dates,observed,_=feature_rows(selected,config,session_dates=axis)
    assert dates==axis
    affected={r['symbol'] for r in rows} if whole_market else {symbol}
    assert not [r for r in records if r['symbol'] in affected and r['date'] in axis[20:23]]
    if not whole_market:assert any(r['date']==gap and r['symbol']!=symbol for r in records)
    splits,_=labelled_splits(records,dates,observed,config)
    samples=[r for group in splits.values() for r in group]
    assert not [r for r in samples if r['symbol'] in affected and r['entry_date']==gap]
    for sample in samples:
        i=axis.index(sample['date'])
        assert sample['entry_date']==axis[i+1]
        assert sample['label_end']==axis[i+1+config.horizon]


def selector(rows,*,day=None,symbol=None,reason='MANUAL_REVIEW',fields=None):
    day=day or sorted({r['date'] for r in rows})[20]
    return {'symbols':[symbol or rows[0]['symbol']],'start_date':day,'end_date':day,'fields':fields or ['volume'],'reason_code':reason,'reason':'Independent synthetic exclusion; not automatic truth'}


def derive(client,parent,selectors):
    draft=post(client,'/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':selectors})
    assert draft.status_code==201,draft.text
    checked=post(client,f"/data/quarantine-drafts/{draft.json()['id']}/validate",{'expected_revision':1})
    assert checked.status_code==200,checked.text
    value=checked.json();assert value['status']=='PASS_WITH_EXCLUSIONS',value
    published=post(client,f"/data/snapshots/{value['id']}/publish",{'expected_revision':1,'validation_hash':value['validation_hash']})
    assert published.status_code==201,published.text
    return published.json(),value


def revoke(client,ds,event=None):
    body={'expected_sha256':ds['sha256'],'reason':'Independent repeated withdrawal'}
    if event:body['expected_event_id']=event
    result=post(client,f"/data/snapshots/{ds['id']}/withdraw",body);assert result.status_code==201,result.text
    return result.json()


def restore(client,ds,event):
    result=post(client,f"/data/snapshots/{ds['id']}/restore",{'expected_sha256':ds['sha256'],'expected_event_id':event,'reason':'Independent integrity-checked restoration'})
    assert result.status_code==201,result.text
    return result.json()


def test_overlapping_field_reasons_count_whole_bars_once_and_preserve_original(client,app):
    from apps.api.data import load_rows
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id'])
    original=(Path(app.state.var_dir)/parent['path']).read_bytes()
    child,draft=derive(client,parent,[selector(rows),selector(rows,reason='UNIT_ANOMALY',fields=['close'])])
    assert child['id']!=parent['id'] and child['row_count']==len(rows)
    assert child['eligible_row_count']==len(rows)-1 and child['excluded_row_count']==1
    assert child['quarantine_summary']['propagation']=='WHOLE_BAR'
    assert len(child['excluded_ranges'])==2 and all(x['classification_basis']=='USER_ASSERTED_PENDING_REVIEW' for x in child['excluded_ranges'])
    assert load_rows(app.state.var_dir,child['id'],include_excluded=True)==rows
    eligible=load_rows(app.state.var_dir,child['id']);assert len(eligible)==len(rows)-1
    assert all('close' in r and 'volume' in r for r in eligible)
    assert (Path(app.state.var_dir)/child['path']).read_bytes()==original
    assert (Path(app.state.var_dir)/parent['path']).read_bytes()==original
    repeat=post(client,f"/data/snapshots/{draft['id']}/publish",{'expected_revision':1,'validation_hash':draft['validation_hash']})
    assert repeat.status_code==201 and repeat.json()['id']==child['id'] and repeat.json()['duplicate']


def test_parent_restore_reenables_descendant_but_never_clears_review_history(client,app):
    from apps.api.data import load_rows
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id'])
    child,_=derive(client,parent,[selector(rows)])
    grandchild,_=derive(client,child,[selector(rows,day=sorted({r['date'] for r in rows})[22])])
    withdrawn=revoke(client,parent)
    blocked=post(client,'/model-experiments',{'name':'Blocked descendant','dataset_id':grandchild['id']});assert blocked.status_code==409,blocked.text
    restored=restore(client,parent,withdrawn['id'])
    comparison=client.get(f"/api/v1/data/snapshots/{grandchild['id']}/comparison");assert comparison.status_code==200,comparison.text
    state=comparison.json()['reassessment'];assert state['current_eligibility']=='ELIGIBLE' and state['status']=='REASSESSMENT_REQUIRED'
    assert parent['id'] in state['historically_withdrawn_dataset_ids']
    assert post(client,'/model-experiments',{'name':'Allowed new reviewed descendant','dataset_id':grandchild['id']}).status_code==201
    impact=client.get(f"/api/v1/data/snapshots/{parent['id']}/withdrawal-impact").json()
    assert impact['impact']['status']=='REASSESSMENT_REQUIRED'


def test_old_withdrawal_intent_after_restore_and_second_revoke_is_stale(client):
    parent=post(client,'/datasets/demo').json();first=revoke(client,parent);restored=restore(client,parent,first['id']);second=revoke(client,parent,restored['id'])
    old=post(client,f"/data/snapshots/{parent['id']}/withdraw",{'expected_sha256':parent['sha256'],'reason':first['reason']})
    assert old.status_code==409,old.text
    stale=post(client,f"/data/snapshots/{parent['id']}/restore",{'expected_sha256':parent['sha256'],'expected_event_id':first['id'],'reason':'Independent integrity-checked restoration'})
    assert stale.status_code==409,stale.text
    state=client.get(f"/api/v1/data/snapshots/{parent['id']}/withdrawal-impact").json()
    assert state['latest_event_id']==second['id'] and len(state['events'])==3


def test_parent_pointer_tamper_cannot_bypass_revoked_ancestor(client,app):
    from apps.api.data import load_rows,get_dataset_manifest
    from fastapi import HTTPException
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id']);child,_=derive(client,parent,[selector(rows)])
    revoke(client,parent)
    with database(app.state.var_dir) as conn:
        value=json.loads(conn.execute('SELECT metadata FROM datasets WHERE id=?',(child['id'],)).fetchone()[0]);value.pop('parent_dataset_id')
        conn.execute('UPDATE datasets SET metadata=? WHERE id=?',(json.dumps(value),child['id']))
    with pytest.raises(HTTPException):get_dataset_manifest(app.state.var_dir,child['id'])


@pytest.mark.parametrize('invalid',['all_rows','unknown_symbol','duplicate'])
def test_invalid_exclusions_never_publish_usable_snapshot(client,app,invalid):
    from apps.api.data import load_rows
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id']);one=selector(rows)
    selections=[one]
    if invalid=='all_rows':selections=[{**one,'symbols':sorted({r['symbol'] for r in rows}),'start_date':min(r['date'] for r in rows),'end_date':max(r['date'] for r in rows)}]
    if invalid=='unknown_symbol':selections=[{**one,'symbols':['SH.999999']}]
    if invalid=='duplicate':selections=[one,one]
    created=post(client,'/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':selections})
    if invalid=='duplicate':assert created.status_code==422,created.text
    else:
        assert created.status_code==201,created.text
        checked=post(client,f"/data/quarantine-drafts/{created.json()['id']}/validate",{'expected_revision':1})
        assert checked.status_code==200 and checked.json()['status']=='BLOCKED' and checked.json()['validation_hash'] is None
        refused=post(client,f"/data/snapshots/{created.json()['id']}/publish",{'expected_revision':1,'validation_hash':'0'*64})
        assert refused.status_code==409,refused.text
    with database(app.state.var_dir) as conn:assert conn.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==1


def test_parent_withdrawal_between_validate_and_publish_rejects_child(client,app):
    from apps.api.data import load_rows
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id'])
    draft=post(client,'/data/quarantine-drafts',{'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':[selector(rows)]}).json()
    checked=post(client,f"/data/quarantine-drafts/{draft['id']}/validate",{'expected_revision':1}).json();revoke(client,parent)
    rejected=post(client,f"/data/snapshots/{draft['id']}/publish",{'expected_revision':1,'validation_hash':checked['validation_hash']})
    assert rejected.status_code==409,rejected.text
    with database(app.state.var_dir) as conn:assert conn.execute('SELECT COUNT(*) FROM datasets').fetchone()[0]==1


def test_excluding_bad_return_never_erases_rows_or_renews_holdout_independence(client,app):
    from apps.api.data import load_rows
    from tests.test_models import train_model
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id'])
    first=train_model(client,app,{'dataset_id':parent['id'],'name':'Prior heldout observation'}).json();assert first['status']=='COMPLETED'
    dates=sorted({r['date'] for r in rows});symbol=rows[0]['symbol'];series=sorted([r for r in rows if r['symbol']==symbol],key=lambda r:r['date'])
    bad=min(range(len(dates)-15,len(dates)-3),key=lambda i:float(series[i]['close'])/float(series[i-1]['close']))
    child,_=derive(client,parent,[selector(rows,day=dates[bad],symbol=symbol)])
    second=train_model(client,app,{'dataset_id':child['id'],'name':'Posthoc exclusion must remain exploratory'}).json();assert second['status']=='COMPLETED',second
    assert second['holdout']['test_reused'] and second['holdout']['previous_overlapping_accesses']>=1
    assert second['holdout']['independent_evaluator'] is False
    assert second['evidence']['decision']!='PASS'
    assert child['session_dates']==dates and child['start_date']==parent['start_date'] and child['end_date']==parent['end_date']
    assert load_rows(app.state.var_dir,child['id'],include_excluded=True)==rows
    assert next(r for r in rows if r['symbol']==symbol and r['date']==dates[bad]) in load_rows(app.state.var_dir,child['id'],include_excluded=True)
    old=client.get('/api/v1/model-experiments/'+first['id']);assert old.status_code==200
    assert old.json()['result_sha256']==first['result_sha256']


def test_restore_rejects_corrupt_original_and_backup_preserves_event_history(client,app,tmp_path):
    from apps.api.data import load_rows
    from apps.api.platform import restore_backup
    from apps.api.data_withdrawals import withdrawal_status,impact_overlay
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id']);child,_=derive(client,parent,[selector(rows)])
    first=revoke(client,parent);restored=restore(client,parent,first['id']);second=revoke(client,parent,restored['id'])
    backup=post(client,'/backups');assert backup.status_code==201,backup.text
    target=tmp_path/'restored';restore_backup(Path(app.state.var_dir)/'backups'/backup.json()['id'],target)
    state=withdrawal_status(target,parent['id']);assert len(state['events'])==3 and state['latest_event_id']==second['id'] and state['withdrawn']
    assert impact_overlay(target,{},[child['id']])['reassessment']['current_eligibility']=='BLOCKED'
    original=Path(app.state.var_dir)/parent['path'];before=original.read_bytes();original.write_bytes(before+b'CORRUPT')
    response=post(client,f"/data/snapshots/{parent['id']}/restore",{'expected_sha256':parent['sha256'],'expected_event_id':second['id'],'reason':'Cannot bypass actual original checksum'})
    assert response.status_code==409,response.text
    assert len(withdrawal_status(app.state.var_dir,parent['id'])['events'])==3


@pytest.mark.parametrize('role',['researcher','research_worker','viewer'])
def test_quarantine_and_restore_are_owner_only_on_direct_api(client,app,role):
    from apps.api.data import load_rows
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id'])
    body={'parent_dataset_id':parent['id'],'expected_parent_sha256':parent['sha256'],'excluded_ranges':[selector(rows)]}
    draft=post(client,'/data/quarantine-drafts',body).json();checked=post(client,f"/data/quarantine-drafts/{draft['id']}/validate",{'expected_revision':1}).json()
    withdrawal=revoke(client,parent)
    client.headers['Authorization']='Bearer '+app.state.tokens[role]
    assert post(client,'/data/quarantine-drafts',body).status_code==403
    assert post(client,f"/data/quarantine-drafts/{draft['id']}/validate",{'expected_revision':1}).status_code==403
    assert post(client,f"/data/snapshots/{draft['id']}/publish",{'expected_revision':1,'validation_hash':checked['validation_hash']}).status_code==403
    assert post(client,f"/data/snapshots/{parent['id']}/restore",{'expected_sha256':parent['sha256'],'expected_event_id':withdrawal['id'],'reason':'No permission'}).status_code==403


@pytest.mark.parametrize('container,field,value',[('quarantine_summary','eligible_row_count',240),('quality_report','status','PASS')])
def test_tampered_display_quality_cannot_claim_unexcluded_trust(client,app,container,field,value):
    from apps.api.data import load_rows,get_dataset_manifest
    from fastapi import HTTPException
    parent=post(client,'/datasets/demo').json();rows=load_rows(app.state.var_dir,parent['id']);child,_=derive(client,parent,[selector(rows)])
    with database(app.state.var_dir) as conn:
        meta=json.loads(conn.execute('SELECT metadata FROM datasets WHERE id=?',(child['id'],)).fetchone()[0]);meta[container][field]=value
        conn.execute('UPDATE datasets SET metadata=? WHERE id=?',(json.dumps(meta),child['id']))
    with pytest.raises(HTTPException):get_dataset_manifest(app.state.var_dir,child['id'])
