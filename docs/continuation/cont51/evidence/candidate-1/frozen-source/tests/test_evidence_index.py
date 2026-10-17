"""RQ-E063 current report/API/download and recoverable CLI publication."""
import copy
import json
import subprocess
import sys
from pathlib import Path
import pytest
from apps.api.evidence_index import inspect_index,publish_index,recover_index,sha
from test_evidence_index_independent import indexed_fixture

ROOT=Path(__file__).resolve().parents[1]


def cli(root,*args):
    return subprocess.run([sys.executable,str(ROOT/'scripts/evidence-index.py'),*args,'--root',str(root)],capture_output=True,text=True,timeout=15)


def test_RQE063_actual_api_download_rechecks_changed_artifact(client,app,indexed_fixture):
    root,entry=indexed_fixture;app.state.project_root=root;publish_index(root,[entry])
    first=client.get('/api/v1/engineering/evidence/report')
    assert first.status_code==200 and first.json()['status']=='PASS'
    download=client.get('/api/v1/engineering/evidence/report/download')
    assert download.status_code==200 and 'attachment' in download.headers['content-disposition']
    assert '# 项目证据核验报告' in download.text and '状态：PASS' in download.text
    (root/'docs/runs/result.log').write_text('corrupted')
    fresh=client.get('/api/v1/engineering/evidence/report')
    assert fresh.json()['status']=='FAIL'
    changed=client.get('/api/v1/engineering/evidence/report/download')
    assert 'ARTIFACT_HASH_MISMATCH' in changed.text and '状态：FAIL' in changed.text
    assert changed.headers['cache-control']=='no-store'
    unauthorized=client.get('/api/v1/engineering/evidence/report',headers={'Authorization':'Bearer invalid'})
    assert unauthorized.status_code==401


def test_RQE063_cli_build_check_failure_restore_and_report(indexed_fixture):
    root,entry=indexed_fixture
    plan=[{key:entry[key] for key in ('evidence_id','requirement_ids','case_ids','data_version','limitations')} | {
        'run_record':entry['run_record']['path'],'artifacts':[item['path'] for item in entry['artifacts']],
        'reviewer':{**entry['reviewer'],'artifact':entry['reviewer']['artifact']['path']}}]
    planfile=root/'docs/plan.json';planfile.write_text(json.dumps(plan))
    built=cli(root,'build','--plan',str(planfile));assert built.returncode==0,built.stdout+built.stderr
    manifest=json.loads(built.stdout);index=root/'docs/engineering/evidence_index.jsonl';original=index.read_bytes()
    output=root/'docs/report.md'
    checked=cli(root,'check','--report',str(output));assert checked.returncode==0,checked.stdout
    assert '状态：PASS' in output.read_text()
    index.write_bytes(original+b'bad append')
    failed=cli(root,'check');assert failed.returncode==1 and 'INDEX_INTEGRITY_INVALID' in failed.stdout
    repaired=cli(root,'recover','--sha',manifest['sha256']);assert repaired.returncode==0,repaired.stdout
    assert index.read_bytes()==original and cli(root,'check').returncode==0


def test_RQE063_junit_links_only_actually_passed_named_cases(indexed_fixture):
    root,entry=indexed_fixture
    xml=root/'docs/runs/results.xml'
    xml.write_text('<testsuite><testcase classname="tests.test_sample" name="test_pass"/><testcase classname="tests.test_sample" name="test_skip"><skipped/></testcase><testcase classname="tests.test_sample" name="test_fail"><failure/></testcase></testsuite>')
    entry['artifacts'].append({'path':'docs/runs/results.xml','sha256':sha(xml)})
    entry['case_ids']=['tests/test_sample.py::test_pass']
    publish_index(root,[entry]);assert inspect_index(root)['status']=='PASS'
    for case in ['test_skip','test_fail','test_never_run']:
        candidate=copy.deepcopy(entry);candidate['case_ids']=['tests/test_sample.py::'+case]
        publish_index(root,[candidate]);report=inspect_index(root)
        assert report['status']=='FAIL' and any(item['code']=='CASE_NOT_PASSED' for item in report['issues'])


def test_RQE063_empty_index_and_partial_matrix_never_show_success(indexed_fixture):
    root,_=indexed_fixture
    path=root/'docs/requirements-audit.json';value=json.loads(path.read_text());value['requirements'][0]['status']='partial';path.write_text(json.dumps(value))
    assert inspect_index(root)['status']=='UNVERIFIABLE'
    publish_index(root,[])
    assert inspect_index(root)['status']=='UNVERIFIABLE'


def test_RQE063_publish_symlink_cannot_overwrite_internal_artifact(indexed_fixture):
    root,entry=indexed_fixture
    directory=root/'docs/engineering';directory.mkdir()
    target=root/'docs/review.md';prior=target.read_bytes()
    (directory/'evidence_index.jsonl').symlink_to(target)
    with pytest.raises(ValueError):publish_index(root,[entry])
    assert target.read_bytes()==prior


def test_RQE063_actual_input_version_is_captured_before_command(indexed_fixture,monkeypatch):
    import hashlib
    from scripts import verify,check_evidence
    root,_=indexed_fixture
    original=(root/'fixtures/input.json').read_bytes()
    monkeypatch.setattr(verify,'ROOT',root)
    command='from pathlib import Path; Path("fixtures/input.json").write_text("changed during execution")'
    monkeypatch.setattr(sys,'argv',['verify.py','--round','1','--label','data-change','--data-input','fixtures/input.json','--',sys.executable,'-c',command])
    with pytest.raises(SystemExit) as finished:verify.main()
    assert finished.value.code==0
    record_path=root/'docs/evidence/round-1/data-change.json';record=json.loads(record_path.read_text())
    assert record['data_inputs']=={'fixtures/input.json':hashlib.sha256(original).hexdigest()}
    expected='repo-input-v1:'+hashlib.sha256(json.dumps({'source_defined_fixtures':record['files'],'explicit_files':record['data_inputs']},sort_keys=True).encode()).hexdigest()
    assert record['data_version']==expected
    checked=check_evidence.check_record(record_path,root)
    assert checked['status']=='FAIL' and 'data_inputs:hash_mismatch:fixtures/input.json' in checked['errors']
