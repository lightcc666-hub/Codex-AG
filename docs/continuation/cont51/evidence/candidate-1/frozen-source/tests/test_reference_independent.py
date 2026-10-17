"""Independent CONT-02 checks: handcrafted local declarations, never market evidence."""
import uuid


def post(client, path, payload):
    return client.post('/api/v1' + path, json=payload, headers={'Idempotency-Key':str(uuid.uuid4())})


def bundle():
    return {
        'name':'Independent declared reference', 'source':'independent-local-fixture',
        'source_version':'v1', 'license':'Test fixture only', 'synthetic':True,
        'provenance':'synthetic_fixture', 'source_document':'local:test-reference',
        'coverage_start':'2025-01-02', 'coverage_end':'2025-01-03',
        'instruments':[{'instrument_id':'ins_independent_1', 'exchange':'SH', 'local_code':'600000',
            'security_type':'STOCK', 'board':'MAINBOARD', 'currency':'CNY',
            'listed_at':'2020-01-01', 'delisted_at':None,
            'name_history':[{'name':'Fixture security', 'effective_from':'2020-01-01', 'effective_to':None, 'available_at':'2020-01-01T00:00:00+08:00'}],
            'status_history':[{'status':'TRADING', 'effective_from':'2020-01-01', 'effective_to':None, 'available_at':'2020-01-01T00:00:00+08:00'}]}],
        'calendar':[{'exchange':exchange,'date':day,'is_open':True,'available_at':'2024-12-01T00:00:00+08:00','reason':'Synthetic civil-day calendar'}
            for exchange in ['SH','SZ'] for day in ['2025-01-02','2025-01-03']]}


def reference(client, payload=None):
    response=post(client,'/data/reference-versions',payload or bundle())
    assert response.status_code==201,response.text
    return response.json()


def bars(reference_id, days=('2025-01-02','2025-01-03'), symbol='SH.600000'):
    return {'name':'Independent bound bars','source':'independent-local-fixture','license':'Test fixture only','synthetic':True,
        'reference_version_id':reference_id,
        'rows':[{'symbol':symbol,'date':day,'open':'10','high':'11','low':'9','close':'10','volume':1000,
                 'available_at':day+'T15:05:00+08:00','ingested_at':day+'T15:06:00+08:00'} for day in days]}


def test_calendar_requires_explicit_each_exchange_civil_date(client):
    payload=bundle();payload['calendar'].pop()
    response=post(client,'/data/reference-versions',payload)
    assert response.status_code==422,response.text


def test_unknown_symbol_and_closed_day_cannot_publish_bound_snapshot(client):
    known=reference(client)
    response=post(client,'/datasets/import',bars(known['id'],symbol='SH.600999'))
    assert response.status_code==422,response.text
    closed=bundle();closed['source_version']='closed-v2';closed['calendar'][0]['is_open']=False
    closed_ref=reference(client,closed)
    response=post(client,'/datasets/import',bars(closed_ref['id']))
    assert response.status_code==422,response.text
    assert client.get('/api/v1/datasets').json()['items']==[]


def test_reference_status_not_known_at_bar_time_cannot_publish(client):
    payload=bundle()
    payload['instruments'][0]['status_history'][0]['available_at']='2025-01-03T18:00:00+08:00'
    ref=reference(client,payload)
    response=post(client,'/datasets/import',bars(ref['id']))
    assert response.status_code==422,response.text


def test_reference_calendar_not_known_at_bar_time_cannot_publish(client):
    payload=bundle();payload['calendar'][0]['available_at']='2025-01-03T18:00:00+08:00'
    ref=reference(client,payload)
    response=post(client,'/datasets/import',bars(ref['id']))
    assert response.status_code==422,response.text


def test_missing_open_day_inside_observed_range_cannot_publish(client):
    payload=bundle();payload['coverage_end']='2025-01-06'
    for day,is_open in [('2025-01-04',False),('2025-01-05',False),('2025-01-06',True)]:
        for exchange in ['SH','SZ']:
            payload['calendar'].append({'exchange':exchange,'date':day,'is_open':is_open,'available_at':'2024-12-01T00:00:00+08:00','reason':'Synthetic calendar'})
    ref=reference(client,payload)
    response=post(client,'/datasets/import',bars(ref['id'],days=('2025-01-02','2025-01-06')))
    assert response.status_code==422,response.text


def test_permanent_id_and_reference_receipt_gate_replay(client):
    ref=reference(client)
    response=post(client,'/datasets/import',bars(ref['id']))
    assert response.status_code==201,response.text
    dataset=response.json()
    history=client.get('/api/v1/datasets/'+dataset['id']+'/rows',params={'as_of':'2025-01-03T23:00:00+08:00'}).json()
    assert len(history['items'])==2
    assert {row['instrument_id'] for row in history['items']}=={'ins_independent_1'}
    replay=client.get('/api/v1/datasets/'+dataset['id']+'/rows',params={'as_of':'2025-01-03T23:00:00+08:00','knowledge_mode':'replay'}).json()
    assert replay['items']==[], 'A reference bundle imported now was not present in the historical runtime'


def test_reference_revision_is_new_identity_and_old_binding_unchanged(client):
    first=reference(client)
    data1=post(client,'/datasets/import',bars(first['id']));assert data1.status_code==201,data1.text
    revised=bundle();revised['source_version']='v2';revised['instruments'][0]['name_history'][0]['name']='Corrected fixture label'
    second=reference(client,revised)
    assert first['id']!=second['id']
    data2=post(client,'/datasets/import',bars(second['id']));assert data2.status_code==201,data2.text
    assert data1.json()['id']!=data2.json()['id']
    old=client.get('/api/v1/datasets/'+data1.json()['id']).json()
    assert old=={k:v for k,v in data1.json().items() if k not in ['duplicate','ingestion_run_id']}


def test_instrument_identity_cannot_be_reassigned_between_versions(client):
    reference(client)
    changed=bundle();changed['source_version']='v2';changed['instruments'][0]['local_code']='600036'
    response=post(client,'/data/reference-versions',changed)
    assert response.status_code in (409,422),response.text


def test_synthetic_provenance_cannot_masquerade_as_real_reference(client):
    payload=bundle();payload['synthetic']=False
    response=post(client,'/data/reference-versions',payload)
    assert response.status_code==422,response.text


def test_overlapping_effective_history_is_rejected(client):
    payload=bundle()
    payload['instruments'][0]['status_history'].append({'status':'SUSPENDED','effective_from':'2025-01-02','effective_to':None,'available_at':'2025-01-01T00:00:00+08:00'})
    response=post(client,'/data/reference-versions',payload)
    assert response.status_code==422,response.text


def test_status_switch_rejects_false_trading_bar_then_preserves_risk_warning(client):
    payload=bundle()
    history=payload['instruments'][0]['status_history']
    history[0]['effective_to']='2025-01-03'
    history.append({'status':'RISK_WARNING','effective_from':'2025-01-03','effective_to':None,'available_at':'2025-01-02T18:00:00+08:00'})
    ref=reference(client,payload)
    data=bars(ref['id'])
    wrong=post(client,'/datasets/import',data)
    assert wrong.status_code==422,wrong.text
    data['rows'][1]['trade_status']='RISK_WARNING'
    correct=post(client,'/datasets/import',data)
    assert correct.status_code==201,correct.text
    rows=client.get('/api/v1/datasets/'+correct.json()['id']+'/rows').json()['items']
    assert [row['trade_status'] for row in rows]==['TRADING','RISK_WARNING']


def test_sqlite_reference_snapshot_rejects_mutation_and_detects_storage_corruption(client,app):
    import json
    import sqlite3
    ref=reference(client)
    imported=post(client,'/datasets/import',bars(ref['id']))
    assert imported.status_code==201,imported.text
    database=app.state.var_dir/'business.sqlite'
    with sqlite3.connect(database) as conn:
        try:
            conn.execute('UPDATE reference_versions SET created_at=? WHERE id=?',('2020-01-01T00:00:00+00:00',ref['id']))
        except sqlite3.IntegrityError:
            pass
        else:
            raise AssertionError('Published reference rows must be immutable')
    # Offline fixture simulates corrupted storage after bypassing the DB trigger;
    # API must detect payload hash mismatch instead of trusting stored summaries.
    with sqlite3.connect(database) as conn:
        conn.execute('DROP TRIGGER reference_versions_no_update')
        raw=conn.execute('SELECT payload FROM reference_versions WHERE id=?',(ref['id'],)).fetchone()[0]
        payload=json.loads(raw);payload['instruments'][0]['name_history'][0]['name']='Tampered storage'
        conn.execute('UPDATE reference_versions SET payload=? WHERE id=?',(json.dumps(payload),ref['id']))
    assert client.get('/api/v1/data/reference-versions/'+ref['id']).status_code==409
    assert client.get('/api/v1/datasets/'+imported.json()['id']+'/rows').status_code==409


def test_bound_as_of_query_accepts_permanent_identity(client):
    ref=reference(client)
    imported=post(client,'/datasets/import',bars(ref['id']))
    assert imported.status_code==201,imported.text
    response=post(client,'/data/as-of-query',{'snapshot_id':imported.json()['id'],'instrument_ids':['ins_independent_1'],
        'fields':['historical_name','reference_version_id'],'decision_time':'2025-01-03T23:00:00+08:00'})
    assert response.status_code==200,response.text
    records=response.json()['items']
    assert len(records)==2
    assert all(row['reference_version_id']==ref['id'] for row in records)
    assert all(row['instrument_id']=='ins_independent_1' for row in records)
