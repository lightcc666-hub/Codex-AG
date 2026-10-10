"""Author operating-metric goldens over actual synthetic API objects."""
from datetime import datetime,timedelta,timezone
import json
from uuid import uuid4
import pytest
from apps.api import operational_metrics as om
from tests.test_data import payload,post as data_post
from tests.test_library import item,version
from tests.test_document_jobs import write,claim,complete
from apps.api import document_jobs as docs


def window():
    return {'window_start':'2020-01-01T00:00:00Z','window_end':datetime.now(timezone.utc).isoformat()}
def report(client):
    response=client.post('/api/v1/operational-metrics/reports',json=window(),headers={'Idempotency-Key':str(uuid4())})
    assert response.status_code==201,response.text
    return response.json()
def metric(value,name):return next(m for m in value['metrics'] if m['id']==name)


def populate_ingestion(client):
    assert data_post(client,'/datasets/import',payload()).status_code==201
    assert data_post(client,'/datasets/import',payload(close='10.75')).status_code==201
    assert data_post(client,'/datasets/import',payload(close='12')).status_code==422
    assert data_post(client,'/datasets/import',payload()).status_code==201


def test_real_ingestion_journey_two_success_one_failure_one_duplicate_excluded(client):
    populate_ingestion(client);value=report(client);m=metric(value,'journey_completion')
    assert m['numerator']==2 and m['denominator']==3 and len(m['excluded_object_keys'])==1
    assert m['value']=='0.6666666666666666666666666667'
    assert m['provenance_breakdown']['SYNTHETIC']['denominator']==2
    assert m['provenance_breakdown']['UNKNOWN']['denominator']==1
    anomaly=metric(value,'data_anomaly_locatability');assert anomaly['value']=='1' and anomaly['denominator']>0
    assert value['objects'][anomaly['success_object_keys'][0]]['facts']['row'] is not None


def test_frozen_export_history_and_tampering(client,app):
    populate_ingestion(client);value=report(client);base='/api/v1/operational-metrics/reports/'+value['id']
    first=client.get(base+'/download');assert first.json()==value
    data_post(client,'/datasets/import',payload(close='11'))
    assert client.get(base+'/download').content==first.content
    newer=report(client);assert metric(newer,'journey_completion')['denominator']==4
    path=app.state.var_dir/value['publication_ref']['path'];path.chmod(0o600);path.write_text('{}')
    assert client.get(base).status_code==409


def test_source_failure_invalidates_dependent_aggregate_preserves_known_objects(client,monkeypatch):
    populate_ingestion(client);real=om.read_rows
    def broken(c,table):
        if table=='comparison_runs':raise __import__('sqlite3').OperationalError('synthetic read failure')
        return real(c,table)
    monkeypatch.setattr(om,'read_rows',broken)
    value=report(client);m=metric(value,'journey_completion')
    assert m['value'] is None and m['source_availability']=='UNAVAILABLE'
    assert m['numerator']==2 and m['denominator']==3
    assert any(x['source']=='business:comparison_runs' and x['availability']=='UNAVAILABLE' for x in value['source_inventory'])
    assert metric(value,'data_anomaly_locatability')['value']=='1'


def test_original_parse_journey_is_artifact_backed_not_zero_provider_cost(client,app):
    source=item(client,title='CONT27 self-authored synthetic material',external_id=None,source_url='https://example.com/cont27',license='SELF-AUTHORED')
    original=version(client,source['id'],content='This is a self-authored software fixture.')
    response=write(client,'/document-jobs/parse',{'version_id':original['id']});assert response.status_code==202
    job=claim(client);parsed=docs.execute_parse(job['payload'],app.state.var_dir);complete(client,job,parsed)
    value=report(client)
    assert metric(value,'parse_quality')['value']=='1'
    assert metric(value,'journey_completion')['value']=='1'
    assert metric(value,'unit_document_cost')['value'] is None
    assert metric(value,'fulltext_availability')['value']=='1'
    assert metric(value,'experiment_reproducibility')['value'] is None


def test_scan_budget_refuses_partial_publication(client,monkeypatch):
    monkeypatch.setattr(om,'LIMIT',0)
    data_post(client,'/datasets/import',payload())
    response=client.post('/api/v1/operational-metrics/reports',json=window(),headers={'Idempotency-Key':str(uuid4())})
    assert response.status_code==422
    assert client.get('/api/v1/operational-metrics/reports').json()['items']==[]


def test_malformed_source_json_is_visible_missing_not_server_error_or_zero(client,app):
    from apps.api.core import database
    populate_ingestion(client);old=report(client)
    with database(app.state.var_dir) as c:
        identifier=c.execute('SELECT id FROM data_ingestion_runs ORDER BY rowid LIMIT 1').fetchone()[0]
        c.execute('UPDATE data_ingestion_runs SET details=? WHERE id=?',('{invalid source JSON',identifier))
    new=report(client)
    inventory=next(s for s in new['source_inventory'] if s['source']=='business:data_ingestion_runs')
    assert inventory['availability']=='UNAVAILABLE' and identifier in inventory['invalid_row_ids']
    for name in ('journey_completion','data_anomaly_locatability'):
        m=metric(new,name)
        assert m['value'] is None and m['source_availability']=='UNAVAILABLE'
        assert any(new['objects'][key]['kind']=='unavailable_source' for key in m['excluded_object_keys'])
    assert client.get('/api/v1/operational-metrics/reports/'+old['id']).json()==old


def test_blocked_source_before_job_creation_is_not_hidden_as_zero_failure(client):
    response=client.post('/api/v1/retrieval-runs',json={'source_ids':['arxiv'],'query':'self-authored synthetic metrics test'},headers={'Idempotency-Key':str(uuid4())})
    assert response.status_code==202,response.text
    run=response.json();assert run['searches'][0]['status']=='BLOCKED' and run['searches'][0]['job_id'] is None
    value=report(client);failures=metric(value,'source_failures')
    assert failures['value'] is None and failures['denominator']==0
    assert failures['distribution']['BLOCKED']==1
    obj=value['objects'][failures['excluded_object_keys'][0]]
    assert obj['facts']['job_created'] is False and obj['facts']['retrieval_run_id']==run['id']
    assert metric(value,'acquisition_backlog')['value']=='1'
