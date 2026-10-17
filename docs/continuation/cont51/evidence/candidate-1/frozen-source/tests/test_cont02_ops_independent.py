"""Independent local probes for lifecycle diagnostics/evidence integrity."""
import json
from unittest.mock import patch
from scripts import manage, check_evidence


def test_failed_cleanup_cannot_be_reported_as_healthy(tmp_path):
    record={'status':'CLEANUP_REQUIRED','api':{'pid':1,'created':1},'worker':{'pid':2,'created':2},'worker_id':'known','port':8000}
    (tmp_path/'processes.json').write_text(json.dumps(record))
    with patch.object(manage,'inspect_process',return_value={'status':'RUNNING'}), patch.object(manage,'inspect_api',return_value={'status':'HEALTHY'}), patch.object(manage,'inspect_worker',return_value={'status':'FRESH'}):
        report=manage.diagnose_services(tmp_path)
    assert report['status']=='DEGRADED'


def test_missing_runtime_diagnostic_does_not_create_files(tmp_path):
    missing=tmp_path/'does-not-exist'
    report=manage.diagnose_services(missing)
    assert report['status']=='DEGRADED'
    assert not missing.exists()


def _evidence(root):
    import hashlib
    source=root/'apps/api/minimal.py';source.parent.mkdir(parents=True);source.write_text('pass\n')
    for name in ('requirements.lock','apps/web/pnpm-lock.yaml'):
        target=root/name;target.parent.mkdir(parents=True,exist_ok=True);target.write_text('fixture lock')
    log=root/'run.log';log.write_text('fixture execution result')
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    files={'apps/api/minimal.py':sha(source)}
    report={'schema_version':2,'source_scope':check_evidence.SOURCE_SCOPE,'source_extensions':check_evidence.SOURCE_EXTENSIONS,
        'files':files,'source_sha256':hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest(),
        'dependency_locks':{p:sha(root/p) for p in ('requirements.lock','apps/web/pnpm-lock.yaml')},
        'log':'run.log','log_sha256':sha(log),'exit_code':0}
    path=root/'record.json';path.write_text(json.dumps(report))
    return path,source,log


def test_record_passes_only_while_recorded_source_and_log_match(tmp_path):
    path,source,log=_evidence(tmp_path)
    assert check_evidence.check_record(path,tmp_path)['status']=='PASS'
    source.write_text('raise RuntimeError("changed after test")\n')
    assert check_evidence.check_record(path,tmp_path)['status']=='FAIL'
    source.write_text('pass\n');log.write_text('fabricated replacement log')
    assert check_evidence.check_record(path,tmp_path)['status']=='FAIL'


def test_added_unexecuted_source_invalidates_previous_evidence(tmp_path):
    path,source,_=_evidence(tmp_path)
    source.with_name('new_module.py').write_text('pass\n')
    report=check_evidence.check_record(path,tmp_path)
    assert report['status']=='FAIL'
    assert 'files:source_inventory_mismatch' in report['errors']


def test_verification_records_dependency_lock_present_at_command_start(tmp_path,monkeypatch):
    import hashlib
    import sys
    from scripts import verify
    (tmp_path/'apps/api').mkdir(parents=True)
    (tmp_path/'apps/api/example.py').write_text('pass\n')
    (tmp_path/'apps/web').mkdir(parents=True)
    initial='dependencies-before-run'
    (tmp_path/'requirements.lock').write_text(initial)
    (tmp_path/'apps/web/pnpm-lock.yaml').write_text(initial)
    monkeypatch.setattr(verify,'ROOT',tmp_path)
    code='from pathlib import Path; Path("requirements.lock").write_text("changed-during-command")'
    monkeypatch.setattr(sys,'argv',['verify.py','--round','1','--label','dependency-change','--',sys.executable,'-c',code])
    try:
        verify.main()
    except SystemExit as error:
        assert error.code==0
    report=json.loads((tmp_path/'docs/evidence/round-1/dependency-change.json').read_text())
    assert report['dependency_locks']['requirements.lock']==hashlib.sha256(initial.encode()).hexdigest(), 'Evidence must not attribute a dependency lock first written after execution to the tested input state'
