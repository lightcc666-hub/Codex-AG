"""Isolated engineering package migration/admission; never user deployment."""
import json,sqlite3,tempfile,sys
from pathlib import Path
sys.path.insert(0,str(Path.cwd()))
from apps.api.main import create_app
from apps.api import queue_clock
from scripts import release_packages as packages, application_releases as controller
from scripts.release_processes import start_active,stop_active

archive=Path(sys.argv[1]).resolve()
out=Path('docs/continuation/cont33/evidence/round-4/package-migration-result.json')
inspection=packages.inspect_package(archive)
release_id=inspection['manifest']['release_id']
folder=Path(tempfile.mkdtemp(prefix='cont33-isolated-package-'))
source=folder/'synthetic-prior-schema';create_app(source)
# Explicit old-schema fixture: not a claim of recovered user files or live data.
with sqlite3.connect(source/'business.sqlite') as c:
    for name in ('queue_clock_state','queue_clock_events','queue_lease_proofs','queue_clock_recovery_receipts'):
        c.execute('DROP TABLE '+name)
    c.execute("UPDATE runtime_controls SET stopped=1,reason='synthetic prior STOP retained' WHERE id=1")
source_before=(source/'business.sqlite').read_bytes()
install=folder/'installation';(install/'controller').mkdir(parents=True)
entry={key:inspection[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256')}
entry.update(approved=True,application_version='0.33.0-rc.1',approval_provenance_ref='CONT33-authorized-isolated-engineering-only-not-user-deployment')
(install/'controller/approved-builds.json').write_text(json.dumps({'format_version':1,'entries':{release_id:entry}}))
packages.register_package(install,archive,release_id)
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
    assert c.execute('PRAGMA user_version').fetchone()[0]==1
started=None
try:
    started=start_active(install)
    assert started['status']=='READY'
    assert started['health']['application_version']=='0.33.0-rc.1'
    assert started['health']['schema_versions']['business.sqlite']==3
    assert started['health']['worker']['release_id']==release_id
finally:
    stopped=stop_active(install)
assert stopped['status']=='STOPPED'
assert not (runtime/'processes.json').exists()
record={'status':'PASS','scope':'ISOLATED_ENGINEERING_PACKAGE_WITH_SYNTHETIC_PRIOR_SCHEMA',
        'archive_sha256':inspection['archive_sha256'],'manifest_sha256':inspection['manifest_sha256'],
        'source_runtime_unchanged':True,'backup_restored_and_candidate_http_verified':True,
        'business_schema':3,'catalog_schema':1,'prior_stop_preserved':True,'worker_started_and_stopped':True,
        'candidate_health':result.get('candidate_health',result.get('health')),'active_health':started['health'],
        'user_installation_deployed':False,'live_enabled':False,'isolated_directory':str(folder)}
out.write_text(json.dumps(record,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in record.items() if k not in ('active_health','candidate_health')},ensure_ascii=False))
