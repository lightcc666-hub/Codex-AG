"""Controller goldens: real SQLite/backup/packages; candidate HTTP separately integrated by root.

The explicitly labelled probe stub never constitutes candidate runtime validation.
"""
import json
from pathlib import Path
import sqlite3
import pytest
from scripts import application_releases as c, release_packages as p
from tests.test_cont28_packages import fixture_tree, schema


def fixture(tmp_path, monkeypatch):
    source = tmp_path / 'runtime'; source.mkdir()
    for db in sorted(p.DATABASES):
        with sqlite3.connect(source/db) as conn:
            conn.execute('CREATE TABLE preserved(value TEXT)')
            conn.execute("INSERT INTO preserved VALUES('original')")
            if db == 'business.sqlite':
                conn.execute('CREATE TABLE settings(key TEXT PRIMARY KEY,value TEXT)')
                conn.execute("INSERT INTO settings VALUES('live_enabled','false')")
    tokens={role:'synthetic-'+role for role in ('owner','researcher','viewer','library_worker','research_worker','evaluator')}
    (source/'auth_tokens.json').write_text(json.dumps(tokens))
    install=tmp_path/'install'; (install/'controller').mkdir(parents=True)
    tree=fixture_tree(tmp_path/'source')
    entries={}
    for release in ('a','b'):
        contract=schema(); migrations=[]
        if release=='b':
            for item in contract:
                if item['database']=='business.sqlite':item.update(read_versions=[0,1],write_version=1)
            migrations=[{'registered_id':'application-release-history-v1','database':'business.sqlite','from_version':0,'to_version':1,'reversible':True}]
        archive=tmp_path/(release+'.zip')
        result=p.build_package(tree,archive,release_id=release,application_version='1.0.0',schema_contract=contract,config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=migrations)
        entries[release]={**{k:result[k] for k in ('archive_sha256','manifest_sha256','source_identity_sha256')},'approved':True,'application_version':'1.0.0','approval_provenance_ref':'synthetic-controller-golden'}
        (install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':entries}))
        p.register_package(install,archive,release)
    monkeypatch.setattr(c,'_candidate',lambda *args:{'scope':'CONTROLLER_UNIT_PROBE_STUB_NOT_HTTP_VALIDATION'})
    initial=c.initialize_installation(install,approved_release_id='a',source_runtime=source,operation_id='init',idempotency_key='init')
    return install,source,initial


def upgrade(install):
    check=c.precheck(install,release_id='b')
    return c.activate(install,release_id='b',precheck_id=check['precheck_id'],operation_id='upgrade',idempotency_key='upgrade',expected_generation=1)


def test_real_migration_postwrite_backup_rollback_preserves_branch_and_original(tmp_path,monkeypatch):
    install,source,initial=fixture(tmp_path,monkeypatch)
    before=(source/'business.sqlite').read_bytes(); credentials=(source/'auth_tokens.json').read_bytes()
    result=upgrade(install); runtime=c._runtime(install,result['activation'])
    with sqlite3.connect(runtime/'business.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==1
        row=conn.execute('SELECT release_id,runtime_generation FROM application_release_history').fetchone()
        assert row==('b',result['activation']['runtime_generation'])
        conn.execute("INSERT INTO preserved VALUES('later-write')")
    plan=c.plan_rollback(install,target_activation_id='upgrade')
    restored=c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rollback',idempotency_key='rollback',expected_generation=2)
    target=c._runtime(install,restored['activation'])
    assert restored['state']=='RECOVERY_REQUIRED'
    assert restored['recovery_gate']['research_writes_allowed'] is False
    with sqlite3.connect(target/'business.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==0
        assert conn.execute('SELECT value FROM preserved').fetchall()==[('original',)]
    with sqlite3.connect(Path(restored['retained_branch']['restored_copy'])/'business.sqlite') as conn:
        assert conn.execute('SELECT value FROM preserved').fetchall()==[('original',),('later-write',)]
    assert (source/'business.sqlite').read_bytes()==before
    assert (source/'auth_tokens.json').read_bytes()==credentials
    assert c._tokens(install)==json.loads(credentials)


def test_failed_after_actual_migration_keeps_old_pointer_and_records_failure(tmp_path,monkeypatch):
    install,source,initial=fixture(tmp_path,monkeypatch)
    def fail(*args):raise RuntimeError('probe failed after migration')
    monkeypatch.setattr(c,'_candidate',fail)
    with pytest.raises(RuntimeError):upgrade(install)
    assert c.status(install)['activation']==initial['activation']
    assert c.list_operations(install)[-1]['result']['state']=='FAILED_OLD_INTACT'
    assert any(sqlite3.connect(path).execute('PRAGMA user_version').fetchone()[0]==1 for path in install.glob('generations/*/business.sqlite'))


def test_configuration_drift_invalidates_precheck_and_samekey_different_request(tmp_path,monkeypatch):
    install,_,initial=fixture(tmp_path,monkeypatch); check=c.precheck(install,release_id='b')
    with sqlite3.connect(c._runtime(install,initial['activation'])/'business.sqlite') as conn:conn.execute("INSERT INTO settings VALUES('changed','yes')")
    args=dict(release_id='b',precheck_id=check['precheck_id'],operation_id='change',idempotency_key='change',expected_generation=1)
    with pytest.raises(c.ReleaseError,match='Precheck'):c.activate(install,**args)
    assert c.activate(install,**args)['state']=='FAILED_OLD_INTACT'
    with pytest.raises(c.ReleaseError) as exc:c.activate(install,**{**args,'release_id':'a'})
    assert exc.value.code=='IDEMPOTENCY_CONFLICT'


def test_rollback_confirmation_rejects_later_branch_changes(tmp_path,monkeypatch):
    install,_,_=fixture(tmp_path,monkeypatch); result=upgrade(install)
    plan=c.plan_rollback(install,target_activation_id='upgrade')
    with sqlite3.connect(c._runtime(install,result['activation'])/'business.sqlite') as conn:conn.execute("INSERT INTO preserved VALUES('after-plan')")
    with pytest.raises(c.ReleaseError) as exc:c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='rb',idempotency_key='rb',expected_generation=2)
    assert exc.value.code=='STALE_PLAN'
    assert c.status(install)['activation']==result['activation']


def test_missing_credentials_blocks_without_regeneration(tmp_path,monkeypatch):
    install,_,_=fixture(tmp_path,monkeypatch)
    path=install/'controller/auth_tokens.json'; path.unlink()
    with pytest.raises(c.ReleaseError) as exc:c.precheck(install,release_id='b')
    assert exc.value.code=='CREDENTIALS_MISSING' and not path.exists()


def test_writer_lock_blocks_controller_from_other_process(tmp_path,monkeypatch):
    import subprocess,sys
    install,_,_=fixture(tmp_path,monkeypatch)
    script="from apps.api.release_runtime import _file_lock; import sys; h=_file_lock(__import__('pathlib').Path(sys.argv[1])/'writers.lock',shared=True); print('locked',flush=True); sys.stdin.read()"
    proc=subprocess.Popen([sys.executable,'-c',script,str(install)],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
    try:
        assert proc.stdout.readline().strip()=='locked'
        with pytest.raises(Exception,match='RELEASE_RUNNING_OR_BUSY'):c.precheck(install,release_id='b')
    finally:
        proc.communicate('',timeout=10)


def test_unknown_and_irreversible_migration_rejected_before_candidate_writes(tmp_path,monkeypatch):
    install,_,initial=fixture(tmp_path,monkeypatch)
    package=p.verify_registered_release(install,'b')
    for patch in ({'registered_id':'arbitrary-module'}, {'reversible':False}):
        changed=json.loads(json.dumps(package))
        changed['manifest']['migrations'][0].update(patch)
        with pytest.raises(c.ReleaseError) as exc:c._compatibility(changed,c._runtime(install,initial['activation']))
        assert exc.value.code=='BLOCKED_REQUIRES_DECISION'
    assert c.status(install)['activation']==initial['activation']


def test_corrupt_snapshot_cannot_rollback_and_pointer_is_retained(tmp_path,monkeypatch):
    install,_,_=fixture(tmp_path,monkeypatch); result=upgrade(install)
    plan=c.plan_rollback(install,target_activation_id='upgrade')
    source=Path(plan['snapshot']['backup']['source'])
    (source/'business.sqlite').write_bytes(b'broken')
    with pytest.raises(c.ReleaseError) as exc:c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='corrupt',idempotency_key='corrupt',expected_generation=2)
    assert exc.value.code=='BACKUP_INVALID'
    assert c.status(install)['activation']==result['activation']


def test_epoch_binding_and_config_digest_are_actual_runtime_values(tmp_path,monkeypatch):
    install,_,initial=fixture(tmp_path,monkeypatch)
    activation=initial['activation']; package=p.verify_registered_release(install,'a')
    binding=c._binding(install,package,activation)
    from apps.api.release_runtime import runtime_config_sha256
    assert binding['fencing_epoch']==activation['fencing_epoch']
    assert binding['config_sha256']==runtime_config_sha256(c._runtime(install,activation))
    assert binding['config_sha256']!=c._sha(package['manifest']['config_contract'])


def test_actual_candidate_http_migration_and_restricted_rollback(tmp_path):
    """Real copied application variants; no provider, broker, or worker execution."""
    import shutil
    from apps.api.main import create_app
    source=tmp_path/'actual-runtime'; create_app(source)
    with sqlite3.connect(source/'ledger_shadow.sqlite') as conn:
        assert conn.execute('PRAGMA user_version').fetchone()[0]==4
    install=tmp_path/'actual-install'; (install/'controller').mkdir(parents=True)
    checkout=Path(__file__).resolve().parents[1]
    version=(checkout/'VERSION').read_text().strip()
    entries={}
    for name in ('actual-a','actual-b'):
        contract=schema(); migrations=[]
        # This fixture packages the current checkout, whose fresh ledger is v4.
        # Keep schema() and the synthetic legacy controller fixtures at v0.
        for entry in contract:
            if entry['database']=='ledger_shadow.sqlite':entry.update(read_versions=[4],write_version=4)
        package_version=version
        tree=checkout
        if name=='actual-b':
            tree=tmp_path/'actual-b-source'
            shutil.copytree(install/'releases/actual-a',tree)
            package_version='0.28.0-synthetic'
            (tree/'VERSION').write_text(package_version+'\n')
            release_meta=json.loads((tree/'RELEASE.json').read_text()); release_meta['version']=package_version
            (tree/'RELEASE.json').write_text(json.dumps(release_meta))
            # Explicit synthetic code/content variants exercise actual bytes, not a version string alone.
            for rel in ('apps/api/main.py','services/worker/main.py'):
                with (tree/rel).open('a') as stream:stream.write('\n# CONT28 synthetic release B identity fixture\n')
            with (tree/'apps/web/dist/index.html').open('a') as stream:stream.write('\n<!-- CONT28 synthetic release B identity fixture -->\n')
            for entry in contract:
                if entry['database']=='business.sqlite':entry.update(read_versions=[0,1],write_version=1)
            migrations=[{'registered_id':'application-release-history-v1','database':'business.sqlite','from_version':0,'to_version':1,'reversible':True}]
        archive=tmp_path/(name+'.zip')
        result=p.build_package(tree,archive,release_id=name,application_version=package_version,schema_contract=contract,config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=migrations)
        entries[name]={**{k:result[k] for k in ('archive_sha256','manifest_sha256','source_identity_sha256')},'approved':True,'application_version':package_version,'approval_provenance_ref':'local-synthetic-application-rehearsal-not-production'}
        (install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':entries}))
        p.register_package(install,archive,name)
    initial=c.initialize_installation(install,approved_release_id='actual-a',source_runtime=source,operation_id='actual-init',idempotency_key='actual-init')
    assert initial['candidate_health']['probe']=='ACTUAL_LOCAL_HTTP'
    check=c.precheck(install,release_id='actual-b')
    changed=c.activate(install,release_id='actual-b',precheck_id=check['precheck_id'],operation_id='actual-upgrade',idempotency_key='actual-upgrade',expected_generation=1)
    health=changed['candidate_health']
    assert health['api_module_sha256']!=initial['candidate_health']['api_module_sha256']
    assert health['frontend_sha256']['index.html']!=initial['candidate_health']['frontend_sha256']['index.html']
    assert health['candidate_database_bytes_unchanged'] and health['worker_started'] is False
    plan=c.plan_rollback(install,target_activation_id='actual-upgrade')
    restored=c.rollback(install,plan_id=plan['plan_id'],plan_sha256=plan['plan_sha256'],operation_id='actual-rollback',idempotency_key='actual-rollback',expected_generation=2)
    assert restored['activation']['mode']=='RECOVERY_REQUIRED'
    assert restored['candidate_health']['api_module_sha256']==initial['candidate_health']['api_module_sha256']


def test_recover_initialization_interruption_without_pointer_closes_journal(tmp_path,monkeypatch):
    install,_,_=fixture(tmp_path,monkeypatch)
    # Model an interrupted first initialization with durable request, no active pointer.
    (install/'activation.json').unlink()
    c._begin(install,'interrupted-init','interrupted-init',{'kind':'INITIALIZE'})
    result=c.recover(install)
    assert result['activation'] is None and result['state']=='RECOVERY_REQUIRED'
    assert result['automatic_resume'] is False
    receipt=json.loads((install/'operations/interrupted-init/result.json').read_text())
    assert receipt['state']=='RECOVERY_REQUIRED'
    assert c.recover(install)['incomplete_operations']==[]


def test_new_precheck_blocked_by_other_incomplete_operation(tmp_path,monkeypatch):
    install,_,_=fixture(tmp_path,monkeypatch)
    c._begin(install,'interrupted','interrupted',{'kind':'ACTIVATE'})
    with pytest.raises(c.ReleaseError) as exc:c.precheck(install,release_id='b')
    assert exc.value.code=='RECOVERY_REQUIRED'
    recovered=c.recover(install)
    assert recovered['activation']['mode']=='RECOVERY_REQUIRED'
    with pytest.raises(c.ReleaseError):c.precheck(install,release_id='b')
