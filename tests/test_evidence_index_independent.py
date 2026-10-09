"""Independent index tests. All reviewer/run records here are labelled synthetic fixtures."""
import copy
import hashlib
import json
from pathlib import Path
import pytest

SCOPE=['apps/api','apps/web/src','apps/web/tests','services','packages','tests','scripts']
EXTENSIONS=['.py','.ts','.tsx','.css','.cjs','.mjs','.json']


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def evidence_module():
    from apps.api import evidence_index
    return evidence_index


@pytest.fixture
def indexed_fixture(tmp_path):
    root=tmp_path/'project';root.mkdir()
    paths={'fixtures/input.json':'{"synthetic":true,"sample":[1,2]}\n','apps/api/fixture.py':'pass\n','requirements.lock':'fixture python lock\n','apps/web/pnpm-lock.yaml':'fixture web lock\n',
        'tests/test_fixture.py':'# Synthetic named-test source fixture.\n',
        'tests/test_sample.py':'# Synthetic named-test source fixture.\n',
        'docs/review.md':'Synthetic reviewer fixture; not a real independent endorsement.\n',
        'docs/runs/result.log':'Synthetic unit-test run artifact; no external market evidence.\n'}
    for name,text in paths.items():
        path=root/name;path.parent.mkdir(parents=True,exist_ok=True);path.write_text(text)
    audit=root/'docs/requirements-audit.json'
    audit.write_text(json.dumps({'requirements':[{'requirement_id':'RQ-E063','status':'implemented'}, {'requirement_id':'RQ-E019','status':'partial'}]}))
    files={name:sha(root/name) for name in paths if name.endswith('.py')}
    source_sha=hashlib.sha256(json.dumps(files,sort_keys=True).encode()).hexdigest()
    data_inputs={'fixtures/input.json':sha(root/'fixtures/input.json')}
    data_version='repo-input-v1:'+hashlib.sha256(json.dumps({'source_defined_fixtures':files,'explicit_files':data_inputs},sort_keys=True).encode()).hexdigest()
    environment={'os':'synthetic-test-environment','python':'fixture-python'}
    started='2026-01-02T03:04:05+00:00'
    command=['synthetic-fixture-command']
    run={'schema_version':2,'source_scope':SCOPE,'source_extensions':EXTENSIONS,'files':files,'source_sha256':source_sha,
        'dependency_locks':{name:sha(root/name) for name in ['requirements.lock','apps/web/pnpm-lock.yaml']},
        'log':'result.log','log_sha256':sha(root/'docs/runs/result.log'),'exit_code':0,
        'environment':environment,'started_at':started,'finished_at':'2026-01-02T03:04:06+00:00',
        'command':command,'data_scope':'synthetic fixture only','data_version':data_version,'data_inputs':data_inputs}
    run_path=root/'docs/runs/result.json';run_path.write_text(json.dumps(run))
    entry={'evidence_id':'ev_independent_fixture','requirement_ids':['RQ-E063'],'case_ids':['synthetic-case-A'],
        'code_version':source_sha,'environment':environment,'data_version':data_version,'command':command,
        'started_at':started,'result':'PASS','artifacts':[{'path':'docs/runs/result.log','sha256':sha(root/'docs/runs/result.log')}],
        'reviewer':{'identity':'synthetic-independent-reviewer','kind':'independent','artifact':{'path':'docs/review.md','sha256':sha(root/'docs/review.md')}},
        'limitations':['This fixture verifies software validation; the recorded reviewer/run are synthetic.'],
        'run_record':{'path':'docs/runs/result.json','sha256':sha(run_path)}}
    return root,entry


def issue_codes(report):
    return {item['code'] for item in report['issues']}


def test_current_complete_record_and_independent_review_cover_declared_completed_row(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='PASS',report
    assert report['summary']['valid_evidence']==1
    assert report['summary']['completed_requirements']==1
    assert (root/'docs/engineering/evidence_index.jsonl').is_file()
    assert (root/'docs/engineering/evidence_index.manifest.json').is_file()


def test_missing_index_flags_completed_requirement_without_evidence(indexed_fixture,evidence_module):
    root,_=indexed_fixture
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


@pytest.mark.parametrize('kind',['author','unreviewed'])
def test_author_or_unreviewed_evidence_cannot_clear_completed_coverage(indexed_fixture,evidence_module,kind):
    root,entry=indexed_fixture
    entry['reviewer']['kind']=kind
    if kind=='unreviewed':entry['reviewer']['artifact']=None
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


@pytest.mark.parametrize('path',['apps/api/fixture.py','requirements.lock','docs/runs/result.log','docs/review.md','docs/runs/result.json'])
def test_changed_source_dependency_output_review_or_run_cannot_remain_valid(indexed_fixture,evidence_module,path):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    target=root/path;target.write_text(target.read_text()+'changed after evidence publication\n')
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


def test_new_unrecorded_source_invalidates_current_code_claim(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    (root/'apps/api/unexecuted.py').write_text('pass\n')
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


@pytest.mark.parametrize('field,value',[
    ('code_version','0'*64),('started_at','2026-01-03T03:04:05+00:00'),
    ('environment',{'os':'different-environment'}),('command',['different-command']),
    ('data_version','claimed-real-provider-data-instead-of-synthetic'),
])
def test_index_cannot_relabel_run_time_environment_command_or_code(indexed_fixture,evidence_module,field,value):
    root,entry=indexed_fixture
    entry[field]=value
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


def test_failed_command_cannot_be_relabelled_pass(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    path=root/'docs/runs/result.json';run=json.loads(path.read_text());run['exit_code']=1;path.write_text(json.dumps(run))
    entry['run_record']['sha256']=sha(path)
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


@pytest.mark.parametrize('mutation',['unknown_requirement','duplicate_id','missing_field','unsafe_path','missing_artifact'])
def test_invalid_publication_preserves_previous_index(indexed_fixture,evidence_module,mutation):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    path=root/'docs/engineering/evidence_index.jsonl';before=path.read_bytes()
    changed=copy.deepcopy(entry);entries=[changed]
    if mutation=='unknown_requirement':changed['requirement_ids']=['RQ-NOT-REAL']
    if mutation=='duplicate_id':entries.append(copy.deepcopy(changed))
    if mutation=='missing_field':del changed['environment']
    if mutation=='unsafe_path':changed['artifacts'][0]['path']='../escape'
    if mutation=='missing_artifact':changed['artifacts'][0]['path']='docs/not-present.log'
    with pytest.raises(ValueError):
        evidence_module.publish_index(root,entries)
    assert path.read_bytes()==before
    assert evidence_module.inspect_index(root)['status']=='PASS'


def test_index_byte_tamper_fails_closed_and_known_history_recovers(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    path=root/'docs/engineering/evidence_index.jsonl';original=path.read_bytes();checksum=hashlib.sha256(original).hexdigest()
    path.write_bytes(original+b'\n')
    assert evidence_module.inspect_index(root)['status']=='FAIL'
    evidence_module.recover_index(root,checksum)
    assert path.read_bytes()==original
    assert evidence_module.inspect_index(root)['status']=='PASS'


def test_tampered_history_cannot_replace_active_index(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    path=root/'docs/engineering/evidence_index.jsonl';original=path.read_bytes();checksum=hashlib.sha256(original).hexdigest()
    history=root/'docs/engineering/evidence_history'/(checksum+'.jsonl')
    history.write_bytes(original+b'\n')
    with pytest.raises(ValueError):
        evidence_module.recover_index(root,checksum)
    assert path.read_bytes()==original


def test_nonobject_manifest_reports_invalid_instead_of_crashing(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    (root/'docs/engineering/evidence_index.manifest.json').write_text('[]')
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'INDEX_INTEGRITY_INVALID' in issue_codes(report)


def test_nonobject_run_record_reports_invalid_instead_of_crashing(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    path=root/'docs/runs/result.json';path.write_text('[]')
    entry['run_record']['sha256']=sha(path)
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


def test_interrupted_two_file_publication_fails_closed_and_history_recovers(indexed_fixture,evidence_module,monkeypatch):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    index=root/'docs/engineering/evidence_index.jsonl';original=index.read_bytes();old_sha=hashlib.sha256(original).hexdigest()
    replacement=copy.deepcopy(entry);replacement['evidence_id']='ev_replacement'
    writer=evidence_module.atomic_write
    def fail_manifest(path,content):
        if path.name=='evidence_index.manifest.json':raise OSError('injected manifest publication interruption')
        return writer(path,content)
    with monkeypatch.context() as patch:
        patch.setattr(evidence_module,'atomic_write',fail_manifest)
        with pytest.raises(OSError):evidence_module.publish_index(root,[replacement])
    assert index.read_bytes()!=original, 'Fault must occur after canonical replacement'
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL' and 'INDEX_INTEGRITY_INVALID' in issue_codes(report)
    evidence_module.recover_index(root,old_sha)
    assert index.read_bytes()==original
    assert evidence_module.inspect_index(root)['status']=='PASS'


@pytest.mark.parametrize('state',['failure','error','skipped','absent'])
def test_named_test_must_have_actual_passing_junit_case(indexed_fixture,evidence_module,state):
    root,entry=indexed_fixture
    path=root/'docs/runs/cases.xml'
    case='<testcase classname="tests.test_fixture" name="test_case">'+('' if state=='absent' else '<'+state+'/>')+'</testcase>'
    if state=='absent':case='<testcase classname="tests.test_fixture" name="some_other_case"/>'
    path.write_text('<testsuites><testsuite>'+case+'</testsuite></testsuites>')
    entry['case_ids']=['tests/test_fixture.py::test_case']
    entry['artifacts'].append({'path':'docs/runs/cases.xml','sha256':sha(path)})
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'CASE_NOT_PASSED' in issue_codes(report)


def test_passing_junit_case_supports_exact_named_test(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    path=root/'docs/runs/cases.xml';path.write_text('<testsuites><testsuite><testcase classname="tests.test_fixture" name="test_case"/></testsuite></testsuites>')
    entry['case_ids']=['tests/test_fixture.py::test_case']
    entry['artifacts'].append({'path':'docs/runs/cases.xml','sha256':sha(path)})
    evidence_module.publish_index(root,[entry])
    assert evidence_module.inspect_index(root)['status']=='PASS'


def test_nonfinite_publication_cannot_corrupt_previous_index(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    index=root/'docs/engineering/evidence_index.jsonl';before=index.read_bytes()
    entry['environment']['nan']=float('nan')
    with pytest.raises(ValueError):evidence_module.publish_index(root,[entry])
    assert index.read_bytes()==before


def test_deeply_nested_manifest_is_invalid_not_unhandled_recursion(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    (root/'docs/engineering/evidence_index.manifest.json').write_text('['*2000+'0'+']'*2000)
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'INDEX_INTEGRITY_INVALID' in issue_codes(report)


def test_duplicate_json_keys_cannot_replace_valid_index(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    path=root/'docs/engineering/evidence_index.jsonl';before=path.read_bytes()
    content=json.dumps(entry)
    content='{"evidence_id":"malicious-duplicate",'+content[1:]+'\n'
    with pytest.raises(ValueError):evidence_module.publish_bytes(root,content.encode())
    assert path.read_bytes()==before


def test_deleted_artifact_is_reported_with_exact_safe_path(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    (root/'docs/runs/result.log').unlink()
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert any(issue['code']=='ARTIFACT_MISSING' and issue.get('path')=='docs/runs/result.log' for issue in report['issues'])


def test_hash_valid_but_schema_invalid_history_cannot_be_recovered(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    index=root/'docs/engineering/evidence_index.jsonl';before=index.read_bytes()
    invalid=b'{}\n';checksum=hashlib.sha256(invalid).hexdigest()
    (root/'docs/engineering/evidence_history'/(checksum+'.jsonl')).write_bytes(invalid)
    with pytest.raises(ValueError):evidence_module.recover_index(root,checksum)
    assert index.read_bytes()==before


def test_authenticated_report_download_matches_live_checks_without_mutating_index(indexed_fixture,evidence_module,app,client):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry]);app.state.project_root=root
    index=root/'docs/engineering/evidence_index.jsonl';before=index.read_bytes()
    response=client.get('/api/v1/engineering/evidence/report')
    assert response.status_code==200,response.text
    assert response.json()['status']=='PASS'
    download=client.get('/api/v1/engineering/evidence/report/download')
    assert download.status_code==200
    assert 'attachment' in download.headers['content-disposition']
    assert download.headers['cache-control']=='no-store'
    assert 'ev_independent_fixture' in download.text and 'RQ-E063' in download.text
    assert '不等于全项目验收通过' in download.text
    assert index.read_bytes()==before
    del client.headers['Authorization']
    assert client.get('/api/v1/engineering/evidence/report').status_code==401


@pytest.mark.parametrize('mutation',['changed','missing'])
def test_versioned_explicit_input_mutation_invalidates_completed_evidence(indexed_fixture,evidence_module,mutation):
    root,entry=indexed_fixture
    evidence_module.publish_index(root,[entry])
    path=root/'fixtures/input.json'
    if mutation=='changed':path.write_text('{"synthetic":true,"sample":[999]}')
    else:path.unlink()
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


def test_matching_entry_and_run_cannot_forge_concrete_input_version(indexed_fixture,evidence_module):
    root,entry=indexed_fixture
    path=root/'docs/runs/result.json';run=json.loads(path.read_text())
    run['data_version']='repo-input-v1:'+'0'*64
    path.write_text(json.dumps(run));entry['data_version']=run['data_version'];entry['run_record']['sha256']=sha(path)
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)


@pytest.mark.parametrize('missing',['data_version','data_inputs','both'])
def test_legacy_generic_data_scope_cannot_clear_completed_requirement(indexed_fixture,evidence_module,missing):
    root,entry=indexed_fixture
    path=root/'docs/runs/result.json';run=json.loads(path.read_text())
    for key in (['data_version','data_inputs'] if missing=='both' else [missing]):run.pop(key)
    path.write_text(json.dumps(run));entry['run_record']['sha256']=sha(path)
    entry['data_version']=run.get('data_version',run['data_scope'])
    evidence_module.publish_index(root,[entry])
    report=evidence_module.inspect_index(root)
    assert report['status']=='FAIL',report
    assert 'DATA_VERSION_UNVERIFIABLE' in issue_codes(report)
    assert 'COMPLETED_WITHOUT_VALID_EVIDENCE' in issue_codes(report)
