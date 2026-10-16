"""Preregistered independent metrics checks; populated producer goldens added after API lands."""
from datetime import datetime,timedelta,timezone
from decimal import Decimal
from uuid import uuid4
import pytest
from tests.test_library_governance import as_role


def window():
    end=datetime.now(timezone.utc)-timedelta(seconds=1)
    return {'window_start':(end-timedelta(days=7)).isoformat(),'window_end':end.isoformat()}

def post(client,body,key=None):
    return client.post('/api/v1/operational-metrics/reports',json=body,headers={'Idempotency-Key':key or str(uuid4())})

def create(client):
    r=post(client,window());assert r.status_code==201,r.text
    return r.json()


def test_independent_empty_rates_unknown_not_perfect_or_zero_return(client):
    report=create(client)
    assert report['window']['basis']=='CREATED_COHORT_CURRENT_STATE'
    assert report['definition_version'] and report['live_permission'] is False
    byid={m['id']:m for m in report['metrics']}
    for identifier in ['journey_completion','data_anomaly_locatability','experiment_reproducibility','research_evidence_completeness']:
        m=byid[identifier]
        assert m['value'] is None and m['denominator'] in (0,None)
        assert m['status'] in ('INSUFFICIENT_EVIDENCE','NOT_INSTRUMENTED')
        assert m['missing_reason'] and m['required_next_evidence']
    for m in report['metrics']:
        assert m['unit'] and m['definition'] and m['denominator_scope']
        if m['unit']=='FRACTION' and not m['denominator']:assert m['value'] is None


@pytest.mark.parametrize('body',[
 {'window_start':'2026-01-01T00:00:00','window_end':'2026-01-02T00:00:00'},
 {'window_start':'2026-01-02T00:00:00Z','window_end':'2026-01-01T00:00:00Z'},
 {'window_start':'2098-01-01T00:00:00Z','window_end':'2099-01-01T00:00:00Z'},
 {'window_start':'bad','window_end':'2026-01-01T00:00:00Z'},
])
def test_independent_invalid_window_rejected(client,body):
    assert post(client,body).status_code==422


@pytest.mark.parametrize('role',['viewer','library_worker','research_worker','evaluator'])
def test_independent_report_creation_role_boundary(client,app,role):
    as_role(client,app,role)
    assert post(client,window()).status_code==403


def test_independent_report_key_replay_and_changed_body_conflict(client):
    body=window();key=str(uuid4());first=post(client,body,key);assert first.status_code==201,first.text
    assert post(client,body,key).json()==first.json()
    assert post(client,{**body,'window_start':'2020-01-01T00:00:00Z'},key).status_code==409


def test_independent_download_same_frozen_payload_and_every_drilldown_key_resolves(client):
    report=create(client);base='/api/v1/operational-metrics/reports/'+report['id']
    fetched=client.get(base);assert fetched.status_code==200,fetched.text
    export=client.get(base+'/download');assert export.status_code==200,export.text
    assert export.json()==fetched.json()
    for metric in fetched.json()['metrics']:
        categories=[metric[k] for k in ('success_object_keys','failure_object_keys','excluded_object_keys')]
        keys=[k for group in categories for k in group]
        assert len(keys)==len(set(keys))
        for key in keys:
            detail=client.get(base+'/objects/'+key);assert detail.status_code==200,detail.text
            assert detail.json()==fetched.json()['objects'][key]


def engineering_post(client,path,body,key=None):
    return client.post('/api/v1'+path,json=body,headers={'Idempotency-Key':key or str(uuid4())})


def test_independent_real_backup_drill_valid_restore_and_unknown_schema_failure(client,app):
    import json
    made=engineering_post(client,'/backups',{});assert made.status_code==201,made.text
    backup=made.json();identifier=backup['id']
    valid=engineering_post(client,'/engineering/backup-drills',{'backup_id':identifier})
    assert valid.status_code==201,valid.text
    assert valid.json()['outcome']=='SUCCESS' and valid.json()['facts']['database_integrity']=='PASS'
    manifest=app.state.var_dir/'backups'/identifier/'manifest.json'
    value=json.loads(manifest.read_text());value['schema_version']=999;manifest.write_text(json.dumps(value))
    invalid=engineering_post(client,'/engineering/backup-drills',{'backup_id':identifier})
    assert invalid.status_code==201,invalid.text
    assert invalid.json()['outcome']=='FAILURE'
    assert invalid.json()['facts']['failure_code']=='BACKUP_RESTORE_VERIFICATION_FAILED'
    assert client.get('/api/v1/engineering/observations/'+valid.json()['id']).json()['outcome']=='SUCCESS'


@pytest.mark.parametrize('role',['researcher','viewer','library_worker','research_worker','evaluator'])
def test_independent_observation_writes_owner_only(client,app,role):
    as_role(client,app,role)
    for path,body in [('/engineering/backup-drills',{'backup_id':'backup_'+'a'*32}),
                      ('/engineering/defects',{'job_id':'job_'+'b'*32,'severity':'S0','reason':'Synthetic unauthorized triage'})]:
        assert engineering_post(client,path,body).status_code==403


def test_independent_backup_symlink_failure_not_success_and_no_sensitive_error(client,app):
    made=engineering_post(client,'/backups',{});assert made.status_code==201,made.text
    identifier=made.json()['id'];root=app.state.var_dir/'backups'/identifier
    sensitive=app.state.var_dir/'independent-private-data';sensitive.write_text('INDEPENDENT_MUST_NOT_EXPORT')
    (root/'untrusted-link').symlink_to(sensitive)
    response=engineering_post(client,'/engineering/backup-drills',{'backup_id':identifier})
    assert response.status_code==201,response.text
    assert response.json()['outcome']=='FAILURE'
    assert 'INDEPENDENT_MUST_NOT_EXPORT' not in response.text and str(sensitive) not in response.text


def test_independent_valid_integrity_failed_compatibility_run_is_not_success(app,monkeypatch):
    from types import SimpleNamespace
    from apps.api import evidence_index as index
    from apps.api.operational_observations import collect_engineering
    class Record(SimpleNamespace):
        def model_dump(self,**kwargs):return {'evidence_id':'independent-failed-contract','result':'FAIL'}
    entry=Record(evidence_id='independent-failed-contract',case_ids=['tests/test_contract.py::test_reject'],
        started_at='2026-01-01T00:00:00Z',result='FAIL',code_version='frozen-fixture',run_record=Record())
    monkeypatch.setattr(index,'inspect_index',lambda root:{'entries':[{'evidence_id':entry.evidence_id,'integrity_status':'PASS'}]})
    monkeypatch.setattr(index,'read_bounded',lambda path:b'fixture; no real run claim')
    monkeypatch.setattr(index,'decode',lambda raw:[entry])
    result=collect_engineering(app.state.var_dir,app.state.var_dir)
    observation=result['interface_compatibility']['objects'][0]
    assert observation['provenance']=='ENGINEERING_TEST'
    assert observation['outcome']=='FAILURE'


def test_independent_observation_digest_and_append_only_guards(client,app):
    import sqlite3
    from apps.api.core import database
    backup=engineering_post(client,'/backups',{});assert backup.status_code==201,backup.text
    run=engineering_post(client,'/engineering/backup-drills',{'backup_id':backup.json()['id']});assert run.status_code==201,run.text
    identifier=run.json()['id']
    with database(app.state.var_dir) as c:
        with pytest.raises(sqlite3.IntegrityError):c.execute('DELETE FROM engineering_observations WHERE id=?',(identifier,))
        with pytest.raises(sqlite3.IntegrityError):c.execute("UPDATE engineering_observations SET data='{}' WHERE id=?",(identifier,))
    assert client.get('/api/v1/engineering/observations/'+identifier).json()==run.json()


from tests.test_evidence_index_independent import indexed_fixture


def test_independent_actual_failed_contract_run_retained_then_stale_source_becomes_unknown(app,monkeypatch,indexed_fixture):
    import json,sys,hashlib
    from scripts import verify
    from apps.api.evidence_index import publish_index,inspect_index
    from apps.api.operational_observations import collect_engineering
    root,entry=indexed_fixture
    contract=root/'tests/test_contract.py';contract.write_text('def test_actual_failure():\n    assert 2 + 2 == 5, "deliberate independent failure fixture"\n')
    xml=root/'docs/runs/actual-failed.xml'
    monkeypatch.setattr(verify,'ROOT',root)
    monkeypatch.setattr(sys,'argv',['verify.py','--round','1','--label','actual-failed-contract','--output-dir','docs/actual-run','--',sys.executable,'-m','pytest',str(contract),'-q','--junitxml='+str(xml)])
    with pytest.raises(SystemExit) as result:verify.main()
    assert result.value.code!=0
    record_path=root/'docs/actual-run/round-1/actual-failed-contract.json'
    record=json.loads(record_path.read_text())
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    entry.update({k:record[k] for k in ('environment','data_version','command','started_at')})
    entry.update(code_version=record['source_sha256'],result='FAIL',case_ids=['tests/test_contract.py::test_actual_failure'],
        run_record={'path':str(record_path.relative_to(root)),'sha256':sha(record_path)},
        artifacts=[{'path':str(xml.relative_to(root)),'sha256':sha(xml)}])
    publish_index(root,[entry]);assert inspect_index(root)['status']=='FAIL'
    values=collect_engineering(app.state.var_dir,root)['interface_compatibility']['objects']
    assert len(values)==1 and values[0]['outcome']=='FAILURE' and values[0]['provenance']=='ENGINEERING_TEST'
    contract.write_text(contract.read_text()+'# changed after verification\n')
    stale=collect_engineering(app.state.var_dir,root)['interface_compatibility']['objects']
    assert stale[0]['outcome']=='UNKNOWN'


def test_independent_hand_counted_ratio_boundaries_and_provenance():
    from apps.api.operational_metrics import Collector,ReportInput
    collector=Collector(ReportInput(window_start='2026-01-01T00:00:00Z',window_end='2026-02-01T00:00:00Z'),'2026-02-02T00:00:00Z')
    rows=[('one','2026-01-01T00:00:00Z','SUCCESS','SYNTHETIC'),
          ('two','2026-01-15T00:00:00Z','SUCCESS','UNKNOWN'),
          ('three','2026-01-15T00:00:00Z','FAILURE','SYNTHETIC'),
          ('four','2026-01-15T00:00:00Z','EXCLUDED','ENGINEERING_TEST'),
          ('end','2026-02-01T00:00:00Z','SUCCESS','UNKNOWN')]
    for identifier,time,status,provenance in rows:
        collector.add('journey_completion','fixture',identifier,time,status,{'fixture':True},provenance=provenance)
    m=next(x for x in collector.metrics() if x['id']=='journey_completion')
    assert m['numerator']==2 and m['denominator']==3 and m['excluded']==2
    assert abs(Decimal(m['value'])-Decimal(2)/3)<Decimal('1e-27')
    assert len(m['success_object_keys'])==2 and len(m['failure_object_keys'])==1 and len(m['excluded_object_keys'])==2
    end=next(o for o in collector.objects.values() if o['id']=='end')
    assert end['classification']=='EXCLUDED' and 'OUTSIDE_CREATED_COHORT' in end['reason_codes']
    assert 'NON_SYNTHETIC_RECORDED' not in m['provenance_breakdown']


def current_window():
    end=datetime.now(timezone.utc)
    return {'window_start':(end-timedelta(days=1)).isoformat(),'window_end':end.isoformat()}


def test_independent_actual_drill_ratio_frozen_export_and_failed_source_retry(client,app,monkeypatch):
    import json,sqlite3
    from apps.api import operational_metrics as metrics
    backup=engineering_post(client,'/backups',{});assert backup.status_code==201,backup.text
    identifier=backup.json()['id']
    successes=[engineering_post(client,'/engineering/backup-drills',{'backup_id':identifier}) for _ in range(2)]
    assert all(r.status_code==201 and r.json()['outcome']=='SUCCESS' for r in successes)
    manifest=app.state.var_dir/'backups'/identifier/'manifest.json';m=json.loads(manifest.read_text());m['schema_version']=999;manifest.write_text(json.dumps(m))
    failed=engineering_post(client,'/engineering/backup-drills',{'backup_id':identifier});assert failed.json()['outcome']=='FAILURE'
    report=post(client,current_window());assert report.status_code==201,report.text
    frozen=report.json();metric=next(m for m in frozen['metrics'] if m['id']=='backup_drills')
    assert (metric['numerator'],metric['denominator'])==(2,3)
    assert abs(Decimal(metric['value'])-Decimal(2)/3)<Decimal('1e-27')
    assert {frozen['objects'][k]['id'] for k in metric['failure_object_keys']}=={failed.json()['id']}
    first_path='/api/v1/operational-metrics/reports/'+frozen['id']
    original=client.get(first_path+'/download').content
    prior=metrics.read_rows
    def unavailable(c,table):
        if table=='budgets':raise sqlite3.OperationalError('independent missing source; SECRET_NOT_EXPORTED')
        return prior(c,table)
    monkeypatch.setattr(metrics,'read_rows',unavailable)
    partial=post(client,current_window());assert partial.status_code==201,partial.text
    data=partial.json();budget=next(m for m in data['metrics'] if m['id']=='budgets')
    assert budget['value'] is None and budget['missing_reason']
    assert any(i['source']=='business:budgets' and i['availability']=='UNAVAILABLE' for i in data['source_inventory'])
    assert next(m for m in data['metrics'] if m['id']=='backup_drills')['denominator']==3
    assert 'SECRET_NOT_EXPORTED' not in partial.text
    monkeypatch.setattr(metrics,'read_rows',prior)
    retried=post(client,current_window());assert retried.status_code==201,retried.text
    assert all(i['availability']=='AVAILABLE' for i in retried.json()['source_inventory'] if i['source']=='business:budgets')
    assert client.get(first_path+'/download').content==original


def test_independent_actual_data_import_success_failure_and_duplicate_not_lost(client):
    from tests.test_data import payload,post as data_post
    good=data_post(client,'/datasets/import',payload());assert good.status_code==201,good.text
    duplicate=data_post(client,'/datasets/import',payload());assert duplicate.status_code==201 and duplicate.json()['duplicate'] is True
    bad=data_post(client,'/datasets/import',payload(close='12'));assert bad.status_code==422,bad.text
    runs=client.get('/api/v1/data/ingestion-runs').json()['items']
    bystatus={r['status']:r['id'] for r in runs}
    assert set(bystatus)=={'COMPLETED','DUPLICATE','FAILED'}
    response=post(client,current_window());assert response.status_code==201,response.text
    report=response.json();m=next(v for v in report['metrics'] if v['id']=='journey_completion')
    objects=[o for o in report['objects'].values() if o['metric_id']=='journey_completion' and o['kind']=='data_ingestion']
    indexed={o['id']:o for o in objects}
    assert indexed[bystatus['COMPLETED']]['classification']=='SUCCESS'
    assert indexed[bystatus['FAILED']]['classification']=='FAILURE'
    assert indexed[bystatus['DUPLICATE']]['classification']=='EXCLUDED'
    assert (m['numerator'],m['denominator'])==(1,2) and Decimal(m['value'])==Decimal('0.5')
    assert indexed[bystatus['COMPLETED']]['provenance']=='SYNTHETIC'
    quality=next(v for v in report['metrics'] if v['id']=='data_anomaly_locatability')
    assert quality['denominator']>=1
    assert quality['numerator']==quality['denominator']


from tests.test_library_governance import adoption_fixture


def test_independent_actual_comparison_replay_not_confused_with_first_execution(client,app,adoption_fixture):
    from tests.test_comparison_research import claim,complete
    from apps.api.comparison_research import execute_comparison
    _,_,_,_,manifest=adoption_fixture
    first=post(client,current_window());assert first.status_code==201,first.text
    before=next(m for m in first.json()['metrics'] if m['id']=='experiment_reproducibility')
    assert before['value'] is None and before['denominator']==0
    job=claim(client,app,manifest,'reproduce')
    actual=execute_comparison(job['payload'],app.state.var_dir)
    finished=complete(client,app,job,actual);assert finished.status_code==200,finished.text
    as_role(client,app,'owner')
    second=post(client,current_window());assert second.status_code==201,second.text
    report=second.json();after=next(m for m in report['metrics'] if m['id']=='experiment_reproducibility')
    assert (after['numerator'],after['denominator'])==(1,1) and Decimal(after['value'])==1
    linked=[report['objects'][k] for k in after['success_object_keys']]
    assert len(linked)==1 and linked[0]['id']==job['id']
    assert linked[0]['provenance']=='SYNTHETIC'
    evaluation=next(m for m in report['metrics'] if m['id']=='independent_evaluation')
    assert evaluation['numerator']>=1
    dossier=next(m for m in report['metrics'] if m['id']=='research_evidence_completeness')
    assert dossier['numerator']>=1
    from tests.test_cont24_independent import notice,confirm
    source,card,*_=adoption_fixture
    change=notice(client,app,source,card['version_id']);assert confirm(client,app,change).status_code==201
    fresh=post(client,current_window());assert fresh.status_code==201,fresh.text
    current=next(m for m in fresh.json()['metrics'] if m['id']=='research_evidence_completeness')
    assert current['numerator']==0 and len(current['failure_object_keys'])>=1
    assert next(m for m in client.get('/api/v1/operational-metrics/reports/'+report['id']).json()['metrics'] if m['id']=='research_evidence_completeness')['numerator']==dossier['numerator']


def test_independent_out_of_window_unknown_cost_does_not_erase_known_cohort_mean():
    from apps.api.operational_metrics import Collector,ReportInput
    c=Collector(ReportInput(window_start='2026-01-01T00:00:00Z',window_end='2026-02-01T00:00:00Z'),'2026-02-02T00:00:00Z')
    c.add('unit_document_cost','fixture','known','2026-01-15T00:00:00Z','SUCCESS',{},facts={'actual_cost_unknown':False,'actual_cny':'5.00'})
    c.add('unit_document_cost','fixture','prior-unknown','2025-12-01T00:00:00Z','EXCLUDED',{},facts={'actual_cost_unknown':True,'actual_cny':None})
    m=next(x for x in c.metrics() if x['id']=='unit_document_cost')
    assert m['denominator']==1 and Decimal(m['value'])==Decimal('5.00')
    assert len(m['excluded_object_keys'])==1


def test_independent_actual_account_reconciliation_difference_then_match_preserves_history(client):
    account=engineering_post(client,'/accounts',{'name':'Independent shadow fixture','initial_cash':'100000.00'})
    assert account.status_code==201,account.text
    path='/accounts/'+account.json()['id']+'/reconciliations'
    bad=engineering_post(client,path,{'cash':'99999.99','positions':[]});assert bad.status_code==201,bad.text
    first=post(client,current_window());assert first.status_code==201,first.text
    m=next(v for v in first.json()['metrics'] if v['id']=='unexplained_accounting_differences')
    assert Decimal(m['value'])==1
    fixed=engineering_post(client,path,{'cash':'100000.00','positions':[]});assert fixed.status_code==201,fixed.text
    second=post(client,current_window());assert second.status_code==201,second.text
    n=next(v for v in second.json()['metrics'] if v['id']=='unexplained_accounting_differences')
    assert Decimal(n['value'])==0 and n['denominator']==1
    assert len(n['excluded_object_keys'])==1
    frozen=client.get('/api/v1/operational-metrics/reports/'+first.json()['id']).json()
    assert next(v for v in frozen['metrics'] if v['id']=='unexplained_accounting_differences')['value']==m['value']


def test_independent_metrics_pending_publication_hidden_recovery_and_tamper(client,app,monkeypatch):
    import json
    from apps.api import artifact_publication as ap
    from apps.api.core import database
    prior=ap._publish_committed
    def broken(*args,**kwargs):raise OSError('independent metrics publication fault')
    monkeypatch.setattr(ap,'_publish_committed',broken)
    response=post(client,current_window());assert response.status_code>=500,response.text
    with database(app.state.var_dir) as c:
        rows=c.execute('SELECT id,data FROM operational_metrics_reports').fetchall();assert len(rows)==1
        identifier=rows[0]['id'];pending=json.loads(rows[0]['data'])
        assert 'publication_intent' in pending and 'metrics' not in pending
    assert client.get('/api/v1/operational-metrics/reports/'+identifier).status_code==409
    monkeypatch.setattr(ap,'_publish_committed',prior);ap.recover_publications(app.state.var_dir)
    ready=client.get('/api/v1/operational-metrics/reports/'+identifier);assert ready.status_code==200,ready.text
    path=app.state.var_dir/ready.json()['publication_ref']['path'];path.chmod(0o600);path.write_bytes(path.read_bytes()+b' ')
    assert client.get('/api/v1/operational-metrics/reports/'+identifier).status_code==409
    assert client.get('/api/v1/operational-metrics/reports/'+identifier+'/download').status_code==409
