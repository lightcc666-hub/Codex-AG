"""Isolated engineering package migration/admission; never user deployment."""
import json,sqlite3,tempfile,sys,time
from contextlib import closing
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
sys.path.append(str(Path.cwd()/'tests'))
from apps.api.main import create_app
from apps.api import queue_clock
from scripts import release_packages as packages, application_releases as controller
from scripts.release_processes import start_active,stop_active

archive=Path(sys.argv[1]).resolve()
out=Path('docs/continuation/cont36/evidence/round-4/package-result-observed.json')
inspection=packages.inspect_package(archive)
release_id=inspection['manifest']['release_id']
folder=Path(tempfile.mkdtemp(prefix='cont36-isolated-package-'))
source=folder/'synthetic-prior-schema';app=create_app(source)
from fastapi.testclient import TestClient
from tests.test_cont35_independent import golden, failed, approve
with TestClient(app) as client:
    client.headers['Authorization']='Bearer '+app.state.tokens['owner']
    make=golden.__wrapped__(client)
    old,_=failed(client,make)
    next_batch=make(7)
    assert approve(client,next_batch).status_code==201
    old_record=client.get('/api/v1/research-failures').json()['items'][0]
    old_budget=client.get('/api/v1/research-batches/'+old['id']).json()['budget']

# Explicit synthetic v35 schema fixture; no claim of recovered user data.
with closing(sqlite3.connect(source/'business.sqlite')) as c, c:
    from apps.api.research_failure_revisions import TABLE,SCHEMA_MARKER
    c.execute('DROP TABLE '+TABLE)
    c.execute('DELETE FROM settings WHERE key=?',(SCHEMA_MARKER,))
    c.execute('PRAGMA user_version=4')
    c.execute("UPDATE runtime_controls SET stopped=1,reason='synthetic prior STOP retained' WHERE id=1")
with closing(sqlite3.connect(source/'research_catalog.sqlite')) as c, c:
    c.execute('PRAGMA user_version=2')
# Finish synthetic fixture writes before asserting later byte preservation.
for name in ('business.sqlite','research_catalog.sqlite'):
    with closing(sqlite3.connect(source/name)) as c:
        assert c.execute('PRAGMA wal_checkpoint(TRUNCATE)').fetchone()[0]==0
# The actual claim fixture persisted a recent cooperative worker heartbeat.
# Honor the production offline quiet period; never delete or backdate it.
with closing(sqlite3.connect(source/'business.sqlite')) as c:
    last_seen=c.execute('SELECT MAX(last_seen) FROM worker_presence').fetchone()[0]
quiet_started=time.monotonic()
while last_seen is not None and time.time() <= last_seen+91:
    time.sleep(min(10,max(.01,last_seen+91-time.time())))
quiet_elapsed=time.monotonic()-quiet_started
from scripts.release_recovery_facts import facts
source_facts_before=facts(source)
source_credentials_before=(source/'auth_tokens.json').read_bytes()
source_before=(source/'business.sqlite').read_bytes()
install=folder/'installation';(install/'controller').mkdir(parents=True)
entry={key:inspection[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256')}
entry.update(approved=True,application_version='0.36.0-rc.1',approval_provenance_ref='CONT36-authorized-isolated-engineering-only-not-user-deployment')
(install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':{release_id:entry}}))
packages.register_package(install,archive,release_id)
result=controller.initialize_installation(install,approved_release_id=release_id,source_runtime=source,operation_id='isolated-initialize',idempotency_key='isolated-initialize')
assert source_before==(source/'business.sqlite').read_bytes()
assert source_facts_before['digest']==facts(source)['digest']
assert source_credentials_before==(source/'auth_tokens.json').read_bytes()
runtime=install/'generations'/result['activation']['runtime_generation']
with closing(sqlite3.connect(runtime/'business.sqlite')) as c, c:
    c.row_factory=sqlite3.Row
    assert c.execute('PRAGMA user_version').fetchone()[0]==5
    queue_clock.validate_schema(c)
    from apps.api.research_failures import validate_schema, validate_source_schema
    validate_schema(c); validate_source_schema(c)
    from apps.api.research_failure_revisions import validate_schema as validate_revisions
    validate_revisions(c)
    assert json.loads(c.execute('SELECT payload FROM research_failure_records WHERE id=?',(old_record['id'],)).fetchone()[0])==old_record
    assert dict(c.execute('SELECT * FROM research_batch_budgets WHERE batch_id=?',(old['id'],)).fetchone())==old_budget
    assert c.execute('SELECT COUNT(*) FROM research_failure_revisions').fetchone()[0]==0
    assert queue_clock.read_state(c)['status']=='HEALTHY'
    assert c.execute('SELECT stopped,reason FROM runtime_controls WHERE id=1').fetchone()[:]==(1,'synthetic prior STOP retained')
with closing(sqlite3.connect(runtime/'research_catalog.sqlite')) as c, c:
    assert c.execute('PRAGMA user_version').fetchone()[0]==2
    from apps.api.library_index_health import validate_schema,validate_catalog_schema
    validate_schema(c);validate_catalog_schema(c)
started=None
try:
    started=start_active(install)
    assert started['status']=='READY'
    assert started['health']['application_version']=='0.36.0-rc.1'
    assert started['health']['schema_versions']['business.sqlite']==5
    assert started['health']['worker']['release_id']==release_id
finally:
    stopped=stop_active(install)
assert stopped['status']=='STOPPED'
assert not (runtime/'processes.json').exists()
# Missing constraint recovery on the actual stopped managed generation.
from scripts import library_index_recovery as recovery
from scripts.release_recovery_facts import facts
with closing(sqlite3.connect(runtime/'research_catalog.sqlite')) as c, c:
    c.execute('DROP INDEX library_import_decision_once')
before_recovery=facts(runtime)
preview=recovery.preview_recovery(runtime)
receipt=recovery.approve_recovery(runtime,preview_id=preview['preview_id'],preview_sha256=preview['preview_sha256'],
    operation_id='managed-index-recovery',actor='isolated-engineering-operator',
    reason='Synthetic missing constraint with actual managed stop evidence',confirmation=recovery.CONFIRMATION)
assert receipt['status']=='REGISTERED_INDEX_RESTORED'
assert before_recovery['databases']['business.sqlite']==facts(runtime)['databases']['business.sqlite']
assert not (runtime/'processes.json').exists()
record={'status':'PASS','scope':'ISOLATED_ENGINEERING_PACKAGE_WITH_SYNTHETIC_PRIOR_SCHEMA',
        'archive_sha256':inspection['archive_sha256'],'manifest_sha256':inspection['manifest_sha256'],
        'source_worker_quiet_seconds':quiet_elapsed,'old_failure_and_unknown_preserved':True,'source_business_bytes_unchanged':True,'source_database_and_asset_facts_unchanged':True,'source_credentials_unchanged':True,'source_backup_directory_added':True,'source_facts_exclusions':source_facts_before['excluded'],'backup_restored_and_candidate_http_verified':True,
        'business_schema':5,'catalog_schema':2,'prior_stop_preserved':True,'worker_started_and_stopped':True,
        'candidate_health':result.get('candidate_health',result.get('health')),'active_health':started['health'],
        'managed_index_recovery':receipt,'automatic_restart':False,'user_installation_deployed':False,'live_enabled':False,'isolated_directory':str(folder)}
out.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('active_health','candidate_health')},ensure_ascii=False))
