"""Isolated engineering package migration/admission; never user deployment."""
import json,sqlite3,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from apps.api.main import create_app
from apps.api import queue_clock
from scripts import release_packages as packages, application_releases as controller
from scripts.release_processes import start_active,stop_active

archive=Path(sys.argv[1]).resolve()
out=Path('docs/continuation/cont34/evidence/round-4/package-migration-result.json')
inspection=packages.inspect_package(archive)
release_id=inspection['manifest']['release_id']
folder=Path(tempfile.mkdtemp(prefix='cont34-isolated-package-'))
source=folder/'synthetic-prior-schema';create_app(source)
# Explicit synthetic v33 schema fixture; no claim of recovered user data.
with sqlite3.connect(source/'business.sqlite') as c:
    c.execute('PRAGMA user_version=3')
    c.execute("UPDATE runtime_controls SET stopped=1,reason='synthetic prior STOP retained' WHERE id=1")
with sqlite3.connect(source/'research_catalog.sqlite') as c:
    c.execute('DROP TABLE library_index_recovery_receipts')
    c.execute('PRAGMA user_version=1')
source_before=(source/'business.sqlite').read_bytes()
install=folder/'installation';(install/'controller').mkdir(parents=True)
entry={key:inspection[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256')}
entry.update(approved=True,application_version='0.34.0-rc.1',approval_provenance_ref='CONT34-authorized-isolated-engineering-only-not-user-deployment')
(install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':{release_id:entry}}))
packages.register_package(install,archive,release_id)
original_candidate=controller._candidate
snapshots={}
def observed_candidate(root,package,activation,target):
    import hashlib
    from scripts.release_recovery_facts import facts
    before=facts(target)
    def snapshot(label):
        dest=folder/label;dest.mkdir()
        data={}
        for p in target.glob('*.sqlite*'):
            raw=p.read_bytes();(dest/p.name).write_bytes(raw);data[p.name]={'bytes':len(raw),'sha256':hashlib.sha256(raw).hexdigest()}
        return data
    snapshots['before']=snapshot('candidate-before')
    try:return original_candidate(root,package,activation,target)
    finally:
        snapshots['after']=snapshot('candidate-after')
        after=facts(target)
        snapshots['logical_changed_databases']=[n for n,v in before['databases'].items() if after['databases'][n]!=v]
        snapshots['isolated_directory']=str(folder)
        Path('docs/continuation/cont34/evidence/round-4/package-candidate-diagnostic.json').write_text(json.dumps(snapshots,indent=2))
controller._candidate=observed_candidate
result=controller.initialize_installation(install,approved_release_id=release_id,source_runtime=source,operation_id='isolated-initialize',idempotency_key='isolated-initialize')
assert source_before==(source/'business.sqlite').read_bytes()
runtime=install/'generations'/result['activation']['runtime_generation']
with sqlite3.connect(runtime/'business.sqlite') as c:
    c.row_factory=sqlite3.Row
    assert c.execute('PRAGMA user_version').fetchone()[0]==3
    queue_clock.validate_schema(c)
    assert queue_clock.read_state(c)['status']=='HEALTHY'
    assert c.execute('SELECT stopped,reason FROM runtime_controls WHERE id=1').fetchone()[:]==(1,'synthetic prior STOP retained')
with sqlite3.connect(runtime/'research_catalog.sqlite') as c:
    assert c.execute('PRAGMA user_version').fetchone()[0]==2
    from apps.api.library_index_health import validate_schema,validate_catalog_schema
    validate_schema(c);validate_catalog_schema(c)
started=None
try:
    started=start_active(install)
    assert started['status']=='READY'
    assert started['health']['application_version']=='0.34.0-rc.1'
    assert started['health']['schema_versions']['business.sqlite']==3
    assert started['health']['worker']['release_id']==release_id
finally:
    stopped=stop_active(install)
assert stopped['status']=='STOPPED'
assert not (runtime/'processes.json').exists()
# Missing constraint recovery on the actual stopped managed generation.
from scripts import library_index_recovery as recovery
from scripts.release_recovery_facts import facts
with sqlite3.connect(runtime/'research_catalog.sqlite') as c:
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
        'source_runtime_unchanged':True,'backup_restored_and_candidate_http_verified':True,
        'business_schema':3,'catalog_schema':2,'prior_stop_preserved':True,'worker_started_and_stopped':True,
        'candidate_health':result.get('candidate_health',result.get('health')),'active_health':started['health'],
        'managed_index_recovery':receipt,'automatic_restart':False,'user_installation_deployed':False,'live_enabled':False,'isolated_directory':str(folder)}
out.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('active_health','candidate_health')},ensure_ascii=False))
