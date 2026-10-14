from tests.queue_clock_fixtures import expire_lease
"""Independent prediction lineage and conservative resource recovery probes."""
import json
import uuid
import types
from apps.api.core import database,now


def post(client,path,body=None):
    return client.post('/api/v1'+path,json=body or {},headers={'Idempotency-Key':str(uuid.uuid4())})


def test_unbudgeted_legacy_queue_head_does_not_block_unrelated_runnable_job(client,app,monkeypatch):
    from apps.api import jobs
    legacy='job_independent_legacy_head'
    with database(app.state.var_dir) as conn:
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(legacy,'model_train',json.dumps({'experiment_id':'legacy-unbudgeted'}),'QUEUED','2025-01-01T00:00:00+00:00',now()))
    monkeypatch.setitem(jobs.handlers,'independent_healthy',lambda payload:payload)
    good=jobs.enqueue(types.SimpleNamespace(app=app),'independent_healthy',{'synthetic':True})
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    response=post(client,'/internal/jobs/claim',{'worker_id':'independent-queue-worker'})
    assert response.status_code==200,response.text
    assert response.json()['job']['id']==good['id']
    with database(app.state.var_dir) as conn:
        old=conn.execute('SELECT status,attempt,error FROM jobs WHERE id=?',(legacy,)).fetchone()
        assert old['attempt']==0 and old['status']!='RUNNING'
        assert old['error'], 'The skipped legacy object must retain a visible reason.'


def test_prediction_feature_lineage_uses_exact_symbol_windows_and_train_scaler():
    import pytest
    from apps.api.models import ModelExperiment,feature_rows,prediction_feature_lineage,digest
    config=ModelExperiment(dataset_id='ds_'+'a'*24,lookback=2,factors=['momentum','volatility','volume_ratio'])
    rows=[]
    for symbol,prices,volumes in [('SH.600000',[10,20,40],[100,200,600]),('SZ.000001',[40,20,10],[400,200,150])]:
        for i,(price,volume) in enumerate(zip(prices,volumes)):
            rows.append({'symbol':symbol,'instrument_id':'ins_'+symbol,'date':f'2025-01-0{i+6}','open':str(price),'high':str(price+1),'low':str(price-1),'close':str(price),'volume':volume,'available_at':f'2025-01-0{i+6}T15:05:00+08:00','revision':1})
    records,dates,observed,_=feature_rows(rows,config)
    model={'parameters':{'mean':[1,0,1],'scale':[2,1,2]}}
    lineage=prediction_feature_lineage(records,dates,observed,config,model);assert len(lineage)==2
    expected={'SH.600000':([3,0,3],[1,0,1]),'SZ.000001':([-.75,0,-.5],[-.875,0,-.75])}
    for item in lineage:
        assert item['raw_values']==pytest.approx(expected[item['symbol']][0],abs=1e-12)
        assert item['transformed_values']==pytest.approx(expected[item['symbol']][1],abs=1e-12)
        refs=item['row_references'];assert all(x['symbol']==item['symbol'] for x in refs)
        for ref in refs:assert ref['row_sha256']==digest(observed[(ref['symbol'],ref['date'])])
        actual=lambda factor:[refs[i]['date'] for i in item['feature_inputs'][factor]['row_reference_indices']]
        assert actual('momentum')==['2025-01-06','2025-01-08']
        assert actual('volatility')==['2025-01-06','2025-01-07','2025-01-08']
        assert actual('volume_ratio')==['2025-01-06','2025-01-07','2025-01-08']


def test_owner_statement_cannot_release_live_managed_attempt_but_verified_exit_can(client,app):
    import os,sys,subprocess
    from pathlib import Path
    import psutil
    env={**os.environ,'ASHARE_VAR_DIR':str(app.state.var_dir),'ASHARE_API_URL':'http://127.0.0.1:9','ASHARE_WORKER_TOKEN':'SYNTHETIC_LOCAL_TEST_TOKEN','ASHARE_WORKER_ID':'independent-managed-child'}
    child=subprocess.Popen([sys.executable,'-m','services.worker.main'],cwd=Path(__file__).resolve().parents[1],env=env,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    try:
        identity={'worker_id':'independent-managed-child','worker':{'pid':child.pid,'created':psutil.Process(child.pid).create_time()},'status':'READY'}
        (Path(app.state.var_dir)/'processes.json').write_text(json.dumps(identity))
        dataset=post(client,'/datasets/demo').json()
        model=post(client,'/model-experiments',{'name':'Managed unknown fixture','dataset_id':dataset['id']}).json()
        run=post(client,'/model-experiments/'+model['id']+'/runs');assert run.status_code==202,run.text
        client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
        claim=post(client,'/internal/jobs/claim',{'worker_id':identity['worker_id']});assert claim.status_code==200,claim.text
        job=claim.json()['job']
        with database(app.state.var_dir) as conn:expire_lease(conn,job['id'])
        assert post(client,'/internal/jobs/claim',{'worker_id':'independent-new-worker'}).status_code==200
        client.headers['Authorization']='Bearer '+app.state.tokens['owner']
        body={'expected_attempt':job['attempt'],'expected_fence':job['fence'],'reason':'Owner statement is not process-stop evidence'}
        denied=post(client,'/budgets/training/'+job['id']+'/reconcile',body);assert denied.status_code==409,denied.text
        assert child.poll() is None
        with database(app.state.var_dir) as conn:
            assert conn.execute('SELECT status FROM training_reservations WHERE job_id=?',(job['id'],)).fetchone()[0]=='OUTCOME_UNKNOWN'
            assert conn.execute('SELECT COUNT(*) FROM training_attempts WHERE job_id=?',(job['id'],)).fetchone()[0]==1
        child.terminate();child.wait(timeout=10)
        approved=post(client,'/budgets/training/'+job['id']+'/reconcile',body);assert approved.status_code==200,approved.text
        receipt=approved.json();assert receipt['released']=='CONCURRENCY_ONLY' and receipt['attempts_refunded']==0 and receipt['total_cost_status']=='UNKNOWN' and receipt['actual_wall_seconds'] is None
        repeat=post(client,'/budgets/training/'+job['id']+'/reconcile',body);assert repeat.status_code==200 and repeat.json()==receipt
        with database(app.state.var_dir) as conn:
            assert conn.execute('SELECT COUNT(*) FROM training_attempts WHERE job_id=?',(job['id'],)).fetchone()[0]==1
            assert conn.execute('SELECT actual_wall_seconds FROM training_reservations WHERE job_id=?',(job['id'],)).fetchone()[0] is None
    finally:
        if child.poll() is None:child.terminate();child.wait(timeout=10)


def test_recovery_probe_rejects_paused_permission_and_foreign_execution_domain(monkeypatch):
    from apps.api import training_recovery as recovery
    from scripts import manage
    domain=recovery.execution_domain();assert domain
    binding={'status':'CAPTURED_MANAGED_PROCESS','domain':domain,'process':{'pid':123456,'created':1.0}}
    for status in ['RUNNING','STOPPED','ACCESS_DENIED','INVALID_RECORD','UNKNOWN']:
        monkeypatch.setattr(manage,'inspect_process',lambda record,s=status:{'status':s})
        assert recovery.probe_process(binding)['stopped_confirmed'] is False
    monkeypatch.setattr(manage,'inspect_process',lambda record:{'status':'PID_REUSED'})
    assert recovery.probe_process(binding)['stopped_confirmed'] is True
    foreign={**binding,'domain':{**domain,'boot_id':'different-boot'}}
    assert recovery.probe_process(foreign)['stopped_confirmed'] is False
    assert recovery.probe_process({**binding,'status':'UNVERIFIABLE'})['stopped_confirmed'] is False


def _trained_prediction(client,app):
    from tests.test_models import train_model
    ds=post(client,'/datasets/demo').json()
    trained=train_model(client,app,{'name':'Independent lineage fixture','dataset_id':ds['id']})
    assert trained.status_code==200,trained.text
    model=trained.json();assert model['status']=='COMPLETED'
    prediction=post(client,f"/model-experiments/{model['id']}/predict",{'dataset_id':ds['id']})
    assert prediction.status_code==200,prediction.text
    return ds,model,prediction.json()


def test_withdrawal_preserves_history_blocks_new_prediction_and_is_owner_only(client,app):
    from pathlib import Path
    ds,model,batch=_trained_prediction(client,app)
    lineage=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage')
    assert lineage.status_code==200,lineage.text
    assert lineage.json()['lineage']['dataset_branches']['prediction']['provider_request']['status']=='UNAVAILABLE'
    path=Path(app.state.var_dir)/batch['publication_ref']['path'];before=path.read_bytes()
    body={'reason':'Independent synthetic quality withdrawal','expected_sha256':ds['sha256']}
    client.headers['Authorization']='Bearer '+app.state.tokens['researcher']
    assert post(client,f"/data/snapshots/{ds['id']}/withdraw",body).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    bad=post(client,f"/data/snapshots/{ds['id']}/withdraw",{**body,'expected_sha256':'0'*64})
    assert bad.status_code==409,bad.text
    withdrawn=post(client,f"/data/snapshots/{ds['id']}/withdraw",body)
    assert withdrawn.status_code==201,withdrawn.text
    old=client.get('/api/v1/predictions/'+batch['batch_id'])
    assert old.status_code==200,old.text
    assert old.json()['reassessment']['status']=='REASSESSMENT_REQUIRED'
    assert path.read_bytes()==before
    assert post(client,f"/model-experiments/{model['id']}/predict",{'dataset_id':ds['id']}).status_code==409
    assert client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage').status_code==200
    with database(app.state.var_dir) as conn:
        assert conn.execute('SELECT COUNT(*) FROM dataset_withdrawals').fetchone()[0]==1


def test_lineage_validator_rejects_wrong_factor_window_not_just_row_membership(client,app):
    import copy,pytest
    from fastapi import HTTPException
    from apps.api.prediction_lineage import read_prediction,_validate
    ds,model,batch=_trained_prediction(client,app)
    payload,_=read_prediction(app.state.var_dir,batch['batch_id'])
    forged=copy.deepcopy(payload['lineage'])
    momentum=forged['features'][0]['feature_inputs']['momentum']
    momentum['row_reference_indices']=momentum['row_reference_indices'][-1:]
    with pytest.raises(HTTPException):
        _validate(app.state.var_dir,payload['batch'],forged)


def _legacy_unstarted(client,app):
    ds=post(client,'/datasets/demo').json()
    model=post(client,'/model-experiments',{'name':'Legacy adoption fixture','dataset_id':ds['id']}).json()
    job={'id':'job_legacy_'+uuid.uuid4().hex,'payload':{'experiment_id':model['id']}}
    # Old-format fixture has a real holdout reservation and no new budget row.
    with database(app.state.var_dir) as conn:
        metadata=json.loads(conn.execute('SELECT metadata FROM model_experiments WHERE id=?',(model['id'],)).fetchone()[0])
        access='holdout_'+uuid.uuid4().hex
        conn.execute('INSERT INTO model_holdout_access VALUES(?,?,?,?,?,?,?,?,?)',(access,model['id'],ds['id'],ds['content_sha256'],ds['start_date'],ds['end_date'],now(),-1,'reserved_before_worker_read'))
        metadata.update(job_id=job['id'],status='QUEUED',holdout={'access_id':access})
        conn.execute('INSERT INTO jobs(id,kind,payload,status,created_at,updated_at) VALUES(?,?,?,?,?,?)',(job['id'],'model_train',json.dumps(job['payload']),'BUDGET_BLOCKED',now(),now()))
        conn.execute('UPDATE model_experiments SET metadata=?,status=? WHERE id=?',(json.dumps(metadata),'QUEUED',model['id']))
    return ds,model,job


def test_compatible_never_started_adoption_preserves_holdout_and_uses_current_budget(client,app):
    ds,model,job=_legacy_unstarted(client,app)
    with database(app.state.var_dir) as conn:before=[tuple(x) for x in conn.execute('SELECT * FROM model_holdout_access')]
    body={'expected_attempt':0,'expected_fence':0,'reason':'Explicit synthetic legacy adoption'}
    for role in ('researcher','research_worker'):
        client.headers['Authorization']='Bearer '+app.state.tokens[role]
        for action in ('adopt','reconcile'):
            assert post(client,f"/budgets/training/{job['id']}/{action}",body).status_code==403
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    adopted=post(client,f"/budgets/training/{job['id']}/adopt",body)
    assert adopted.status_code==200,adopted.text
    assert adopted.json()['adoption_is_current_not_historical'] is True
    with database(app.state.var_dir) as conn:
        assert [tuple(x) for x in conn.execute('SELECT * FROM model_holdout_access')]==before
        assert conn.execute('SELECT attempt FROM jobs WHERE id=?',(job['id'],)).fetchone()[0]==0
        assert conn.execute('SELECT COUNT(*) FROM training_reservations WHERE job_id=?',(job['id'],)).fetchone()[0]==1
    assert post(client,f"/budgets/training/{job['id']}/adopt",body).status_code==409


def test_incompatible_or_started_legacy_cannot_adopt_or_erase_unknown_resource(client,app):
    from apps.api.budget_policy import resource_counts
    ds,model,job=_legacy_unstarted(client,app)
    with database(app.state.var_dir) as conn:
        metadata=json.loads(conn.execute('SELECT metadata FROM model_experiments WHERE id=?',(model['id'],)).fetchone()[0]);metadata['environment']={'source_sha256':'incompatible'}
        conn.execute('UPDATE model_experiments SET metadata=? WHERE id=?',(json.dumps(metadata),model['id']))
    body={'expected_attempt':0,'expected_fence':0,'reason':'Must not pretend compatibility'}
    denied=post(client,f"/budgets/training/{job['id']}/adopt",body);assert denied.status_code==409,denied.text
    with database(app.state.var_dir) as conn:
        conn.execute("UPDATE jobs SET attempt=3,fence=3,status='FAILED' WHERE id=?",(job['id'],))
        counts=resource_counts(conn);assert counts['attempts_used']==3 and counts['active_reserved']==1
    body.update(expected_attempt=3,expected_fence=3)
    assert post(client,f"/budgets/training/{job['id']}/adopt",body).status_code==409
    assert post(client,f"/budgets/training/{job['id']}/reconcile",body).status_code==409
    with database(app.state.var_dir) as conn:assert resource_counts(conn)['active_reserved']==1


def test_withdrawal_between_model_compute_and_publish_fails_without_refunding_attempt(client,app):
    from apps.api import models
    ds=post(client,'/datasets/demo').json()
    model=post(client,'/model-experiments',{'name':'Withdrawal publish race','dataset_id':ds['id']}).json()
    run=post(client,f"/model-experiments/{model['id']}/runs");assert run.status_code==202,run.text
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    claimed=post(client,'/internal/jobs/claim',{'worker_id':'race-worker'});assert claimed.status_code==200,claimed.text
    job=claimed.json()['job'];result=models.execute_model(job['payload'],app.state.var_dir)
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    withdrawn=post(client,f"/data/snapshots/{ds['id']}/withdraw",{'expected_sha256':ds['sha256'],'reason':'Synthetic withdrawal while compute completed'})
    assert withdrawn.status_code==201,withdrawn.text
    client.headers['Authorization']='Bearer '+app.state.tokens['research_worker']
    finished=post(client,f"/internal/jobs/{job['id']}/complete",{'worker_id':'race-worker','fence':job['fence'],'result':result,'actual_wall_seconds':.125})
    assert finished.status_code==200,finished.text
    assert finished.json()['status']=='FAILED' and 'DATASET_REVOKED' in finished.json()['error']
    with database(app.state.var_dir) as conn:
        reservation=conn.execute('SELECT actual_wall_seconds FROM training_reservations WHERE job_id=?',(job['id'],)).fetchone()
        assert reservation[0]==.125
        assert conn.execute('SELECT COUNT(*) FROM training_attempts WHERE job_id=?',(job['id'],)).fetchone()[0]==1
        metadata=json.loads(conn.execute('SELECT metadata FROM model_experiments WHERE id=?',(model['id'],)).fetchone()[0])
        assert not metadata.get('publication_ref') and not metadata.get('artifact')


def test_raw_lineage_backup_restore_and_raw_corruption_block_trusted_reproduction(client,app,tmp_path):
    from pathlib import Path
    from tests.test_raw_inputs import prepared
    from tests.test_models import train_model
    from apps.api.platform import restore_backup
    from apps.api.prediction_lineage import read_prediction
    from apps.api.data_withdrawals import withdrawal_status
    from fastapi import HTTPException
    import pytest
    original,raw,spec=prepared(client,'/api/v1')
    normalized=post(client,'/data/normalization-runs',spec);assert normalized.status_code==201,normalized.text
    dataset_id=normalized.json()['dataset_id']
    model=train_model(client,app,{'name':'Retained original lineage fixture','dataset_id':dataset_id}).json()
    response=post(client,f"/model-experiments/{model['id']}/predict",{'dataset_id':dataset_id});assert response.status_code==200,response.text
    batch=response.json();payload,_=read_prediction(app.state.var_dir,batch['batch_id'])
    branch=payload['lineage']['dataset_branches']['prediction']
    assert branch['raw_file']['id']==raw['id'] and branch['raw_file']['status']=='VERIFIED'
    assert branch['normalization']['id']==normalized.json()['id']
    assert branch['provider_request']['request_id'] is None
    snapshot=client.get('/api/v1/datasets/'+dataset_id).json()
    revoked=post(client,f'/data/snapshots/{dataset_id}/withdraw',{'reason':'Independent retained raw withdrawal','expected_sha256':snapshot['sha256']});assert revoked.status_code==201,revoked.text
    backup=post(client,'/backups');assert backup.status_code==201,backup.text
    restored=tmp_path/'restored-independent'
    restore_backup(Path(app.state.var_dir)/'backups'/backup.json()['id'],restored)
    assert withdrawal_status(restored,dataset_id)['withdrawn'] is True
    historical,_=read_prediction(restored,batch['batch_id']);assert historical==payload
    raw_path=restored/'raw_inputs'/(raw['raw_sha256']+'.bin')
    assert raw_path.read_bytes()==original
    raw_path.write_bytes(original+b'CORRUPT')
    with pytest.raises(HTTPException):read_prediction(restored,batch['batch_id'])


def test_old_unknown_attempts_block_new_reservation_and_policy_reduction(client,app):
    import pytest
    from fastapi import HTTPException
    from apps.api.budgets import reserve_training
    from apps.api.budget_policy import resource_counts
    from tests.test_cont08_budgets import draft,publish
    with database(app.state.var_dir) as conn:
        for number in range(2):
            conn.execute('INSERT INTO jobs(id,kind,payload,status,attempt,fence,created_at,updated_at) VALUES(?,?,?,?,?,?,?,?)',(f'legacy-unknown-{number}','model_train','{}','FAILED',3,3,now(),now()))
        assert resource_counts(conn)['attempts_used']==6
        assert resource_counts(conn)['active_reserved']==2
        with pytest.raises(HTTPException) as denied:
            reserve_training(conn,'new-attempt','new-model',{'max_rows':100,'max_seconds':5,'max_candidates':2,'configuration_version_id':None,'configuration_sha256':None})
        assert denied.value.detail['code']=='TRAINING_BUDGET_EXHAUSTED'
    proposed=draft(client,kind='training_resources',raw_input={'max_total_attempts':'5','max_concurrent':'1','max_seconds':'30','max_rows':'20000','max_candidates':'8'})
    lowered=publish(client,proposed);assert lowered.status_code==409,lowered.text
    with database(app.state.var_dir) as conn:
        assert resource_counts(conn)['attempts_used']==6 and resource_counts(conn)['active_reserved']==2
        assert conn.execute('SELECT COUNT(*) FROM training_reservations').fetchone()[0]==0


def test_changed_model_report_content_cannot_keep_prediction_verified_by_old_hash(client,app):
    ds,model,batch=_trained_prediction(client,app)
    with database(app.state.var_dir) as conn:
        stored=json.loads(conn.execute('SELECT metadata FROM model_experiments WHERE id=?',(model['id'],)).fetchone()[0])
        old_hash=stored['result_sha256'];stored['evidence']['decision']='FORGED_UNSUPPORTED_PROFITABILITY'
        assert stored['result_sha256']==old_hash
        conn.execute('UPDATE model_experiments SET metadata=? WHERE id=?',(json.dumps(stored),model['id']))
    response=client.get('/api/v1/predictions/'+batch['batch_id']+'/lineage')
    assert response.status_code==409,response.text
    listed=client.get('/api/v1/predictions').json()['items']
    assert listed[0]['integrity_status']=='BLOCKED'
