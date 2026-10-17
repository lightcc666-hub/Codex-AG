"""Actual complete local release fixtures; synthetic versions, no external services."""
import hashlib
import json
from pathlib import Path
import shutil
import sqlite3
import httpx
import pytest
from apps.api.main import create_app
from scripts import application_releases as controller, release_packages as packages
from scripts.release_processes import start_active, stop_active


def make_install(tmp_path):
    """Mechanical full-source preparation reusable by independent assertions."""
    root=Path(__file__).resolve().parents[1]
    source=tmp_path/'source-runtime';create_app(source)
    with sqlite3.connect(source/'ledger_shadow.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==4
    install=tmp_path/'installation';(install/'controller').mkdir(parents=True)
    tree=tmp_path/'release-source-a';tree.mkdir()
    for directory in packages.TREE_ROOTS:
        if (root/directory).exists():
            shutil.copytree(root/directory,tree/directory,ignore=shutil.ignore_patterns('__pycache__','*.pyc'))
    for name in packages.ROOT_FILES|packages.WEB_FILES:
        if (root/name).is_file():
            target=tree/name;target.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(root/name,target)
    entries={}
    for release_id in ('fixture-a','fixture-b'):
        if release_id=='fixture-b':
            previous=tree;tree=tmp_path/'release-source-b';shutil.copytree(previous,tree)
            for name in ('apps/api/main.py','services/worker/main.py'):
                with (tree/name).open('a') as handle:handle.write('\n# Synthetic CONT28 B release identity, local engineering rehearsal only.\n')
            with (tree/'apps/web/dist/index.html').open('a') as handle:handle.write('\n<!-- Synthetic CONT28 B release identity. -->\n')
        version='0.28.0-test-'+release_id[-1]
        (tree/'VERSION').write_text(version+'\n')
        (tree/'RELEASE.json').write_text(json.dumps({'version':version,'scope':'SYNTHETIC_LOCAL_COMPLETE_APPLICATION_RELEASE_REHEARSAL','production_deployment':False}))
        schema=[{'database':db,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0],'write_version':0} for db in sorted(packages.DATABASES)]
        # This fixture packages the current checkout, not archived CONT28 code.
        # Its fresh account schema is v4; the tested business 0 -> 1 migration
        # and retained original-generation assertions remain unchanged.
        next(row for row in schema if row['database']=='ledger_shadow.sqlite').update(read_versions=[4],write_version=4)
        migrations=[]
        if release_id=='fixture-b':
            next(row for row in schema if row['database']=='business.sqlite').update(read_versions=[0,1],write_version=1)
            migrations=[{'registered_id':'application-release-history-v1','database':'business.sqlite','from_version':0,'to_version':1,'reversible':True}]
        archive=tmp_path/(release_id+'.zip')
        result=packages.build_package(tree,archive,release_id=release_id,application_version=version,schema_contract=schema,
                                      config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=migrations)
        entries[release_id]={**{key:result[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256')},
                             'approved':True,'application_version':version,'approval_provenance_ref':'CONT28-authorized-isolated-engineering-fixture-not-production'}
        (install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':entries}))
        packages.register_package(install,archive,release_id)
    initial=controller.initialize_installation(install,approved_release_id='fixture-a',source_runtime=source,operation_id='initialize',idempotency_key='initialize')
    return install,source,initial


def test_actual_two_application_versions_workers_offline_guard_and_rollback(tmp_path):
    install,source,initial=make_install(tmp_path)
    credentials=json.loads((install/'controller/auth_tokens.json').read_text())
    before=(source/'business.sqlite').read_bytes()
    first=start_active(install)
    try:
        assert first['health']['application_version']=='0.28.0-test-a'
        assert first['health']['worker']['release_id']=='fixture-a'
        with pytest.raises(Exception,match='RELEASE_RUNNING_OR_BUSY'):
            controller.precheck(install,release_id='fixture-b')
    finally:stop_active(install)
    check=controller.precheck(install,release_id='fixture-b')
    changed=controller.activate(install,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='upgrade',idempotency_key='upgrade',expected_generation=1)
    second=start_active(install)
    try:
        assert second['health']['application_version']=='0.28.0-test-b'
        assert second['health']['worker']['worker_module_sha256']!=first['health']['worker']['worker_module_sha256']
        assert second['health']['api_module_sha256']!=first['health']['api_module_sha256']
        assert second['health']['frontend_sha256']['index.html']!=first['health']['frontend_sha256']['index.html']
        assert second['health']['schema_versions']['business.sqlite']==1
        with httpx.Client(base_url=f"http://127.0.0.1:{second['port']}",headers={'Authorization':'Bearer '+credentials['owner']},trust_env=False) as client:
            assert client.post('/api/v1/runtime-controls/stop',json={'reason':'synthetic later stop retained across rollback'},headers={'Idempotency-Key':'later-stop'}).status_code==200
    finally:stop_active(install)
    branch=install/'generations'/changed['activation']['runtime_generation']
    plan=controller.plan_rollback(install,target_activation_id='upgrade')
    result=controller.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback',idempotency_key='rollback',expected_generation=2)
    assert result['activation']['mode']=='RECOVERY_REQUIRED'
    restricted=start_active(install)
    try:
        assert 'worker' not in restricted['health']
        assert restricted['health']['application_version']=='0.28.0-test-a'
        assert restricted['health']['schema_versions']['business.sqlite']==0
        with httpx.Client(base_url=f"http://127.0.0.1:{restricted['port']}",headers={'Authorization':'Bearer '+credentials['owner']},trust_env=False) as client:
            for path in ('/api/v1/runtime-controls/resume','/api/v1/internal/jobs/claim','/api/v1/runtime/resume'):
                assert client.post(path,json={'reason':'cannot bypass release recovery'},headers={'Idempotency-Key':'blocked-'+path}).status_code==503
    finally:stop_active(install)
    with sqlite3.connect(branch/'business.sqlite') as conn:
        assert conn.execute('SELECT stopped FROM runtime_controls').fetchone()[0]==1
        assert conn.execute("SELECT count(*) FROM audit_events WHERE action='POST'").fetchone()[0]>0
    assert (source/'business.sqlite').read_bytes()==before
    assert json.loads((install/'controller/auth_tokens.json').read_text())==credentials


def test_candidate_and_transaction_gates_are_before_business_initialization(tmp_path,monkeypatch):
    install,source,initial=make_install(tmp_path)
    runtime=install/'generations'/initial['activation']['runtime_generation']
    before=hashlib.sha256((runtime/'business.sqlite').read_bytes()).hexdigest()
    from apps.api.core import database
    with pytest.raises(Exception,match='RELEASE_BOOTSTRAP_REQUIRED'):
        with database(runtime) as conn:conn.execute("DELETE FROM settings")
    with pytest.raises(Exception,match='RELEASE_BOOTSTRAP_REQUIRED'):create_app(runtime)
    assert hashlib.sha256((runtime/'business.sqlite').read_bytes()).hexdigest()==before


def test_real_research_task_report_and_assets_survive_upgrade(tmp_path):
    import time
    install,source,initial=make_install(tmp_path)
    token=json.loads((install/'controller/auth_tokens.json').read_text())['owner']
    def client(state):return httpx.Client(base_url=f"http://127.0.0.1:{state['port']}",headers={'Authorization':'Bearer '+token},trust_env=False,timeout=30)
    first=start_active(install)
    try:
        with client(first) as c:
            response=c.post('/api/v1/datasets/demo',json={},headers={'Idempotency-Key':'retention-data'});assert response.status_code==201,response.text
            dataset=response.json()['id']
            response=c.post('/api/v1/experiments',json={'name':'CONT28 synthetic artifact retention','dataset_id':dataset,'strategy':'equal_weight','initial_cash':'10000.00','holding_days':1},headers={'Idempotency-Key':'retention-experiment'});assert response.status_code==201,response.text
            experiment=response.json()['id']
            response=c.post(f'/api/v1/experiments/{experiment}/runs',headers={'Idempotency-Key':'retention-run'});assert response.status_code==202,response.text
            job=response.json()['job_id'];deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                state=c.get('/api/v1/jobs/'+job).json()
                if state['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
                time.sleep(.1)
            assert state['status']=='SUCCEEDED',state
            response=c.get(f'/api/v1/experiments/{experiment}/report');assert response.status_code==200,response.text
            report=response.json()
    finally:stop_active(install)
    original=install/'generations'/initial['activation']['runtime_generation']
    assets={str(p.relative_to(original)):hashlib.sha256(p.read_bytes()).hexdigest() for p in original.rglob('*.parquet')}
    assert assets
    check=controller.precheck(install,release_id='fixture-b')
    upgraded=controller.activate(install,release_id='fixture-b',precheck_id=check['precheck_id'],operation_id='research-upgrade',idempotency_key='research-upgrade',expected_generation=1)
    target=install/'generations'/upgraded['activation']['runtime_generation']
    assert all(hashlib.sha256((target/name).read_bytes()).hexdigest()==sha for name,sha in assets.items())
    second=start_active(install)
    try:
        with client(second) as c:
            response=c.get(f'/api/v1/experiments/{experiment}/report');assert response.status_code==200,response.text
            assert response.json()==report
            assert c.get('/api/v1/jobs/'+job).json()['status']=='SUCCEEDED'
            response=c.post(f'/api/v1/experiments/{experiment}/runs',headers={'Idempotency-Key':'retention-rerun'});assert response.status_code==202,response.text
            rerun=response.json()['job_id'];deadline=time.monotonic()+60
            while time.monotonic()<deadline:
                state=c.get('/api/v1/jobs/'+rerun).json()
                if state['status'] in ('SUCCEEDED','FAILED','CANCELLED'):break
                time.sleep(.1)
            assert state['status']=='SUCCEEDED',state
    finally:stop_active(install)
    plan=controller.plan_rollback(install,target_activation_id='research-upgrade')
    result=controller.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='research-rollback',idempotency_key='research-rollback',expected_generation=2)
    restored=install/'generations'/result['activation']['runtime_generation']
    assert all(hashlib.sha256((restored/name).read_bytes()).hexdigest()==sha for name,sha in assets.items())
    from scripts.release_audit import audit_generations
    audit=audit_generations(install)
    by_id={row['runtime_generation']:row for row in audit['generations']}
    assert any(row['id']==job and row['status']=='SUCCEEDED' for row in by_id[restored.name]['facts']['jobs']['rows'])
    assert any(row['id']==rerun and row['status']=='SUCCEEDED' for row in by_id[target.name]['facts']['jobs']['rows'])
    assert not any(row['id']==rerun for row in by_id[restored.name]['facts']['jobs']['rows'])
    import subprocess,sys
    cli=subprocess.run([sys.executable,'scripts/release-manager.py','--installation',str(install),'audit'],capture_output=True,text=True,timeout=20)
    assert cli.returncode==0,cli.stdout
    assert json.loads(cli.stdout)['unknown_actual_cost']=='NULL_NOT_ZERO'
    assert token not in cli.stdout+cli.stderr
