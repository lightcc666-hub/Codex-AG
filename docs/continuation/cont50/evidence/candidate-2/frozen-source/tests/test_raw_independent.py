"""Independent manual-file normalization probes; all inputs synthetic and local."""
import base64
import json
import uuid
from decimal import Decimal
import pytest


def post(client,path,payload):
    return client.post('/api/v1'+path,json=payload,headers={'Idempotency-Key':str(uuid.uuid4())})


@pytest.fixture
def raw_reference(client):
    history={'effective_from':'2020-01-01','effective_to':None,'available_at':'2020-01-01T00:00:00+08:00'}
    payload={'name':'Raw test reference','source':'independent-fixture','source_version':'raw-v1','license':'Synthetic tests only',
        'synthetic':True,'provenance':'synthetic_fixture','source_document':'local:raw-fixture',
        'coverage_start':'2025-01-02','coverage_end':'2025-01-02',
        'instruments':[{'instrument_id':'ins_raw_1','exchange':'SH','local_code':'600000','listed_at':'2020-01-01',
            'name_history':[dict(history,name='Synthetic security')],'status_history':[dict(history,status='TRADING')]}],
        'calendar':[{'exchange':market,'date':'2025-01-02','is_open':True,'available_at':'2024-12-01T00:00:00+08:00'} for market in ['SH','SZ']]}
    response=post(client,'/data/reference-versions',payload)
    assert response.status_code==201,response.text
    return response.json()['id']


def row(**updates):
    return {'symbol':'SH.600000','date':'2025-01-02','open':'12','high':'13','low':'11','close':'12.3',
        'volume':'1000','amount':'12345.67','available_at':'2025-01-02T15:05:00+08:00',**updates}


def upload(client,content,format='json',source='independent-raw-fixture'):
    if isinstance(content,str):content=content.encode()
    response=post(client,'/data/raw-files',{'file_name':'fixture.'+format,'format':format,
        'content_base64':base64.b64encode(content).decode(),'source':source,'license':'Synthetic tests only','synthetic':True})
    assert response.status_code==201,response.text
    return response.json()


def spec(raw_id,reference,**updates):
    return {'raw_file_id':raw_id,'name':'Independent normalization','reference_version_id':reference,
        'units':{'volume':'shares','amount':'CNY','price':'CNY_PER_SHARE'},**updates}


def normalize(client,payload):
    response=post(client,'/data/normalization-runs',payload)
    assert response.status_code==201,response.text
    return response.json()


def records(client,normalization):
    response=client.get('/api/v1/datasets/'+normalization['dataset_id']+'/rows')
    assert response.status_code==200,response.text
    return response.json()['items']


def test_two_declared_sources_convert_100x_volume_1000x_amount_identically(client,raw_reference):
    first=upload(client,json.dumps([row()]),source='shares-CNY-fixture')
    second=upload(client,json.dumps([row(volume='10',amount='12.34567')]),source='lots-thousands-fixture')
    standard=normalize(client,spec(first['id'],raw_reference))
    converted=normalize(client,spec(second['id'],raw_reference,units={'volume':'lots','shares_per_lot':100,'amount':'THOUSAND_CNY','price':'CNY_PER_SHARE'}))
    a,b=records(client,standard)[0],records(client,converted)[0]
    assert a['volume']==b['volume']==1000
    assert Decimal(a['amount_cny'])==Decimal(b['amount_cny'])==Decimal('12345.67')
    for field in ['symbol','instrument_id','date','open','high','low','close']:
        assert a[field]==b[field]
    assert standard['dataset_id']!=converted['dataset_id'], 'Equivalent normalized prices must retain distinct source lineage'


@pytest.mark.parametrize('units',[
    {},{'volume':'shares','amount':'CNY'},
    {'volume':'lots','amount':'CNY','price':'CNY_PER_SHARE'},
    {'volume':'shares','shares_per_lot':100,'amount':'CNY','price':'CNY_PER_SHARE'},
    {'volume':'shares','amount':'USD','price':'CNY_PER_SHARE'},
    {'volume':'shares','amount':'CNY','price':'USD_PER_SHARE'},
    {'volume':'hands','amount':'CNY','price':'CNY_PER_SHARE'},
])
def test_missing_unknown_or_ambiguous_unit_contract_cannot_publish(client,raw_reference,units):
    raw=upload(client,json.dumps([row()]))
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference,units=units))
    assert response.status_code==422,response.text
    assert client.get('/api/v1/datasets').json()['items']==[]


@pytest.mark.parametrize('field,value',[
    ('volume','-1'),('volume','1.5'),('volume','NaN'),('volume','Infinity'),('volume','1e100'),
    ('amount','-0.01'),('amount','NaN'),('amount','Infinity'),('amount','1e100'),
    ('open','NaN'),('close','Infinity')])
def test_invalid_numeric_values_never_publish(client,raw_reference,field,value):
    raw=upload(client,json.dumps([row(**{field:value})]))
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==422,response.text
    assert client.get('/api/v1/datasets').json()['items']==[]


@pytest.mark.parametrize('missing',['volume','amount'])
def test_required_source_quantities_cannot_default_to_zero(client,raw_reference,missing):
    raw_row=row();del raw_row[missing]
    raw=upload(client,json.dumps([raw_row]))
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==422,response.text


def test_raw_unit_declaration_conflict_is_not_silently_reinterpreted(client,raw_reference):
    raw=upload(client,json.dumps([row(volume_unit='lots')]))
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==422,response.text


@pytest.mark.parametrize('content,format',[
    ('[{"symbol":"SH.600000","symbol":"SZ.000001"}]','json'),
    ('symbol,symbol,date\nSH.600000,SZ.000001,2025-01-02\n','csv'),
    ('symbol,date\nSH.600000,2025-01-02,EXTRA\n','csv'),
    ('symbol,date\nSH.600000\n','csv'),
])
def test_ambiguous_keys_or_ragged_records_rejected(client,raw_reference,content,format):
    raw=upload(client,content,format=format)
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==422,response.text


@pytest.mark.parametrize('conflicting',[False,True])
def test_duplicate_revision_keys_cannot_publish(client,raw_reference,conflicting):
    duplicate=row(close='12.4') if conflicting else row()
    raw=upload(client,json.dumps([row(),duplicate]))
    response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==422,response.text


def test_original_bytes_bom_and_newline_preserved_and_new_key_repeat_is_stable(client,raw_reference):
    content=b'\xef\xbb\xbf'+json.dumps([row()],indent=2).encode()+b'\r\n'
    raw=upload(client,content)
    downloaded=client.get('/api/v1/data/raw-files/'+raw['id']+'/content')
    assert downloaded.status_code==200,downloaded.text
    assert downloaded.content==content
    repeated=upload(client,content)
    assert repeated['id']==raw['id']
    body=spec(raw['id'],raw_reference)
    first=normalize(client,body);second=normalize(client,body)
    assert first['id']==second['id'] and first['dataset_id']==second['dataset_id']
    assert second['duplicate'] is True
    replay=post(client,'/data/normalization-runs/'+first['id']+'/replay',{})
    assert replay.status_code==200,replay.text
    assert len(client.get('/api/v1/datasets').json()['items'])==1


def test_backdated_claimed_receipt_cannot_rewrite_actual_runtime_history(client,raw_reference):
    raw=upload(client,json.dumps([row(ingested_at='2025-01-02T15:06:00+08:00')]))
    normalized=normalize(client,spec(raw['id'],raw_reference))
    normalized_row=records(client,normalized)[0]
    from datetime import datetime
    assert datetime.fromisoformat(normalized_row['ingested_at'])==datetime.fromisoformat(raw['received_at']), 'Normalized ingestion must equal the actual server raw-file receipt'
    response=client.get('/api/v1/datasets/'+normalized['dataset_id']+'/rows',params={'as_of':'2025-01-03T00:00:00+08:00','knowledge_mode':'replay'})
    assert response.status_code==200,response.text
    assert response.json()['items']==[]


def test_fractional_lot_measurement_is_allowed_only_for_integral_normalized_shares(client,raw_reference):
    units={'volume':'lots','shares_per_lot':100,'amount':'CNY','price':'CNY_PER_SHARE'}
    exact=upload(client,json.dumps([row(volume='0.5')]))
    normalized=normalize(client,spec(exact['id'],raw_reference,units=units))
    assert records(client,normalized)[0]['volume']==50
    fractional=upload(client,json.dumps([row(volume='0.001')]))
    response=post(client,'/data/normalization-runs',spec(fractional['id'],raw_reference,units=units))
    assert response.status_code==422,response.text


def test_original_tamper_blocks_read_normalize_and_replay_without_overwrite(client,app,raw_reference):
    import hashlib
    content=json.dumps([row()]).encode()
    raw=upload(client,content)
    normalized=normalize(client,spec(raw['id'],raw_reference))
    path=app.state.var_dir/'raw_inputs'/(hashlib.sha256(content).hexdigest()+'.bin')
    assert path.read_bytes()==content
    corrupted=b'original storage corrupted'
    path.write_bytes(corrupted)
    assert client.get('/api/v1/data/raw-files/'+raw['id']+'/content').status_code==409
    assert client.get('/api/v1/datasets/'+normalized['dataset_id']).status_code==409
    assert client.get('/api/v1/datasets/'+normalized['dataset_id']+'/rows').status_code==409
    assert post(client,'/data/normalization-runs/'+normalized['id']+'/replay',{}).status_code==409
    listing=client.get('/api/v1/datasets').json()['items']
    assert len(listing)==1 and listing[0]['status']=='BLOCKED' and listing[0]['published_status']=='PASS'
    repeated=post(client,'/data/raw-files',{'file_name':'fixture.json','format':'json','content_base64':base64.b64encode(content).decode(),
        'source':'independent-raw-fixture','license':'Synthetic tests only','synthetic':True})
    assert repeated.status_code==409,repeated.text
    assert path.read_bytes()==corrupted, 'Reimport must not silently repair/overwrite an immutable retained original'


def test_new_key_reimport_records_same_bytes_different_provenance_separately(client):
    content=json.dumps([row()]).encode()
    first=upload(client,content,source='declared-source-A')
    second=upload(client,content,source='declared-source-B')
    assert first['id']!=second['id']
    assert client.get('/api/v1/data/raw-files/'+first['id']+'/content').content==content
    assert client.get('/api/v1/data/raw-files/'+second['id']+'/content').content==content


def test_csv_normalizes_exact_amount_and_keeps_original_line_endings(client,raw_reference):
    source=row(volume='10',amount='12.34567')
    content=('\ufeff'+','.join(source)+'\r\n'+','.join(source.values())+'\r\n').encode('utf-8')
    raw=upload(client,content,format='csv')
    normalized=normalize(client,spec(raw['id'],raw_reference,units={'volume':'lots','shares_per_lot':100,'amount':'THOUSAND_CNY','price':'CNY_PER_SHARE'}))
    actual=records(client,normalized)[0]
    assert actual['volume']==1000
    assert Decimal(actual['amount_cny'])==Decimal('12345.67')
    assert client.get('/api/v1/data/raw-files/'+raw['id']+'/content').content==content


def test_publication_failure_rolls_back_dataset_and_preserves_retryable_attempt(client,app,raw_reference,monkeypatch):
    import sqlite3
    from apps.api import raw_inputs
    raw=upload(client,json.dumps([row()]))
    original=raw_inputs.insert_record
    def fail_after_dataset(conn,table,metadata):
        if table=='normalization_runs':
            raise sqlite3.OperationalError('injected normalization publish failure')
        return original(conn,table,metadata)
    with monkeypatch.context() as patch:
        patch.setattr(raw_inputs,'insert_record',fail_after_dataset)
        response=post(client,'/data/normalization-runs',spec(raw['id'],raw_reference))
    assert response.status_code==503,response.text
    assert client.get('/api/v1/datasets').json()['items']==[], 'An orphan Parquet file must not become a published snapshot'
    orphan_paths=list((app.state.var_dir/'datasets').glob('*.parquet'))
    assert len(orphan_paths)==1, 'Fault must occur after writing the dataset artifact, not before the tested failure boundary'
    orphan_id=orphan_paths[0].stem
    assert client.get('/api/v1/datasets/'+orphan_id).status_code==404
    attempts=client.get('/api/v1/data/normalization-attempts').json()['items']
    assert len(attempts)==1 and attempts[0]['status']=='FAILED'
    # The failed transaction and absent snapshot have now been checked. A new,
    # deliberate attempt may recover that unpublished identity without duplicates.
    recovered=normalize(client,spec(raw['id'],raw_reference))
    assert recovered['dataset_id']==orphan_id
    repeated=normalize(client,spec(raw['id'],raw_reference))
    assert repeated['id']==recovered['id'] and repeated['duplicate'] is True
    assert len(client.get('/api/v1/datasets').json()['items'])==1
    attempts=client.get('/api/v1/data/normalization-attempts').json()['items']
    assert {attempt['status'] for attempt in attempts}=={'FAILED','COMPLETED','DUPLICATE'}
    assert {attempt['normalization_id'] for attempt in attempts}=={recovered['id']}


@pytest.mark.parametrize('table',['raw_files','normalization_runs'])
def test_immutable_metadata_rejects_update_and_detects_offline_corruption(client,app,raw_reference,table):
    import sqlite3
    raw=upload(client,json.dumps([row()]))
    normalized=normalize(client,spec(raw['id'],raw_reference))
    identifier=raw['id'] if table=='raw_files' else normalized['id']
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(f'UPDATE {table} SET metadata=? WHERE id=?',('{}',identifier))
    # Simulate external storage damage in this fixture only; do not update the
    # saved metadata hash. Normal API paths cannot perform this mutation.
    with sqlite3.connect(app.state.var_dir/'business.sqlite') as conn:
        conn.execute(f'DROP TRIGGER {table}_no_update')
        metadata=json.loads(conn.execute(f'SELECT metadata FROM {table} WHERE id=?',(identifier,)).fetchone()[0])
        metadata['created_at']='1900-01-01T00:00:00+00:00'
        conn.execute(f'UPDATE {table} SET metadata=? WHERE id=?',(json.dumps(metadata),identifier))
    endpoint='/data/raw-files/' if table=='raw_files' else '/data/normalization-runs/'
    assert client.get('/api/v1'+endpoint+identifier).status_code==409
    assert client.get('/api/v1/datasets/'+normalized['dataset_id']).status_code==409
    assert client.get('/api/v1/datasets/'+normalized['dataset_id']+'/rows').status_code==409


def test_append_revision_preserves_original_value_at_earlier_decision(client,raw_reference):
    raw=upload(client,json.dumps([row(revision=1),row(revision=2,close='12.4',available_at='2025-01-03T15:05:00+08:00')]))
    normalized=normalize(client,spec(raw['id'],raw_reference))
    path='/api/v1/datasets/'+normalized['dataset_id']+'/rows'
    early=client.get(path,params={'as_of':'2025-01-02T18:00:00+08:00'}).json()['items']
    later=client.get(path,params={'as_of':'2025-01-03T18:00:00+08:00'}).json()['items']
    assert len(early)==len(later)==1
    assert early[0]['revision']==1 and Decimal(early[0]['close'])==Decimal('12.3')
    assert later[0]['revision']==2 and Decimal(later[0]['close'])==Decimal('12.4')


def test_normalization_same_key_replays_response_and_rejects_changed_units(client,raw_reference):
    raw=upload(client,json.dumps([row()]))
    body=spec(raw['id'],raw_reference)
    headers={'Idempotency-Key':str(uuid.uuid4())}
    first=client.post('/api/v1/data/normalization-runs',json=body,headers=headers)
    assert first.status_code==201,first.text
    replay=client.post('/api/v1/data/normalization-runs',json=body,headers=headers)
    assert replay.status_code==201 and replay.json()==first.json()
    assert replay.headers.get('X-Idempotent-Replay')=='true'
    changed={**body,'units':{'volume':'lots','shares_per_lot':100,'amount':'CNY','price':'CNY_PER_SHARE'}}
    conflicting=client.post('/api/v1/data/normalization-runs',json=changed,headers=headers)
    assert conflicting.status_code==409,conflicting.text
    assert len(client.get('/api/v1/datasets').json()['items'])==1
    assert len(client.get('/api/v1/data/normalization-attempts').json()['items'])==1
