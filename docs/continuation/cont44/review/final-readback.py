"""Read existing frozen evidence only; never launch tests, services or migration."""
import hashlib
import json
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
from scripts.check_evidence import check_record,source_files,junit_node_id
BASE=ROOT/'docs/continuation/cont44'
EV=BASE/'evidence/round-4'
sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda p:json.loads(p.read_text())


def main():
    freeze=read(BASE/'planning/final-source.json')
    assert source_files(ROOT)==freeze['files'],'current source differs from freeze'
    assert sha(json.dumps(freeze['files'],sort_keys=True).encode())==freeze['source_sha256']
    assert freeze['file_count']==len(freeze['files'])
    # Same frozen candidate resumed only after a retained Chromium socket-path failure.
    path_failure=BASE/'evidence/attempt-2-install-path-failure'
    failed=read(path_failure/'final-first-trial-install.json')
    assert failed['exit_code']!=0 and failed['source_sha256']==freeze['source_sha256']
    assert sha((path_failure/failed['log']).read_bytes())==failed['log_sha256']
    preserved_harness=path_failure/'fresh-install-journey.py'
    assert sha(preserved_harness.read_bytes())==failed['data_inputs']['docs/continuation/cont44/evidence/fresh-install-journey.py']
    assert preserved_harness.read_text().replace('/workspace/cont44-final-temp-attempt-2','/workspace/c44-install-3')==(BASE/'evidence/fresh-install-journey.py').read_text()
    failed_install=read(path_failure/'final-first-trial-install/result.json')
    assert failed_install['status']=='FAIL' and all(c['stop_exit']==0 and c['port_closed'] and c['process_record_removed'] for c in failed_install['cleanup'])
    assert 'Socket path too long' in (path_failure/'final-first-trial-install/first-trial-browser.log').read_text()
    assert not (path_failure/'final-backend.json').exists()
    retained_attempt=read(BASE/'planning/attempt-1-preservation.json')
    for name,expected_hash in retained_attempt['files'].items():assert sha((ROOT/name).read_bytes())==expected_hash,name
    old_freeze=read(BASE/'planning/final-source-attempt-1.json')
    assert sha(json.dumps(old_freeze['files'],sort_keys=True).encode())==old_freeze['source_sha256']
    old_ev=BASE/'evidence/attempt-1/round-4';old_pkg=read(old_ev/'package-inspection.json')
    old_archive=Path(read(old_ev/'final-package.json')['command'][-1]);assert sha(old_archive.read_bytes())==old_pkg['archive_sha256']
    with zipfile.ZipFile(old_archive) as z:
        for item in old_pkg['manifest']['file_manifest']:
            raw=z.read(item['path']);assert sha(raw)==item['sha256'] and len(raw)==item['size']
        for name,expected_hash in read(BASE/'planning/final-payload-inputs-attempt-1.json').items():assert sha(z.read(name))==expected_hash
    assert read(old_ev/'final-browser.json')['exit_code']!=0 and not (old_ev/'final-backend.json').exists()
    checks={}
    for name in ('final-backend','final-browser','final-build','final-frontend','final-package','final-isolated-reconstruction','final-first-trial-install'):
        p=EV/(name+'.json');record=read(p);checked=check_record(p,ROOT)
        assert checked['status']=='PASS' and record['source_sha256']==freeze['source_sha256'],name
        checks[name]={**checked,'source_sha256':record['source_sha256'],'elapsed_seconds':record['elapsed_seconds'],'command':record['command']}
    payload=read(BASE/'planning/final-payload-inputs.json')
    assert all(sha((ROOT/k).read_bytes())==v for k,v in payload.items())
    release=read(ROOT/'RELEASE.json');prior_path=BASE/'planning/RELEASE-v43-before-update.json';prior=read(prior_path)
    parent='6e60fc3aef82fc89830a5fcdb03ccd36dc905290'
    assert prior_path.read_bytes()==subprocess.check_output(['git','show',parent+':RELEASE.json'],cwd=ROOT)
    original='docs/releases/original-delivered-RELEASE.json'
    assert (ROOT/original).read_bytes()==subprocess.check_output(['git','show',parent+':'+original],cwd=ROOT)
    assert release['parent_git_commit']==parent
    assert release['version']==(ROOT/'VERSION').read_text().strip()=='0.44.0-rc.1'
    assert release['version'] in (ROOT/'README.md').read_text().splitlines()[0]
    assert release['checks']['backend_evidence']==['docs/continuation/cont44/evidence/round-4/final-backend.json']
    assert release['whole_prd_complete'] is False and release['live_enabled'] is False
    assert release['verification_status']=='SEE_FINAL_ACCEPTANCE_EVIDENCE'
    # This work package changes implemented scope only; no requirement status upgrades.
    metadata={'previous_release_bytes_match_fixed_parent':True,'original_delivered_bytes_preserved':True,
              'prior_version':prior['version'],'current_version':release['version'],
              'changed_keys':sorted(k for k in release.keys()|prior.keys() if release.get(k)!=prior.get(k)),
              'requirements_before':prior['requirements'],'requirements_current':release['requirements'],
              'meaning':'Current release pointer; historical metadata retained. Acceptance is established by final evidence, not a candidate status field.'}
    backend=read(EV/'final-backend.json')
    assert all(backend['data_inputs'].get(k)==payload[k] for k in ('VERSION','RELEASE.json'))
    assert any(v.startswith('--basetemp=/workspace/') for v in backend['command'])
    assert 'tests' in backend['command'] and '-k' not in backend['command']
    expected=read(BASE/'planning/expected-test-count.json')
    x=ET.parse(EV/'final-backend.xml');cases=x.findall('.//testcase')
    collected_path=BASE/'review/collected-nodeids.txt'
    collection_binding=read(BASE/'review/collection-binding.json')
    assert sha(collected_path.read_bytes())==collection_binding['nodeids_sha256']
    assert sha((BASE/'evidence/round-3/final-collection.log').read_bytes())==collection_binding['collection_log_sha256']
    collected=collected_path.read_text().splitlines()
    assert len(cases)==len(collected)==expected['total']
    actual_nodes={junit_node_id(c.attrib['classname'],c.attrib['name'],ROOT) for c in cases}
    actual_only=actual_nodes-set(collected); collected_only=set(collected)-actual_nodes
    nodeid_exception=None
    if actual_only or collected_only:
        # Existing gzip.compress(PDF) fixture uses current mtime during import.
        # Only accept its four header timestamp bytes changing, no other parameter.
        import codecs
        assert len(actual_only)==len(collected_only)==1
        actual_node=next(iter(actual_only)); collected_node=next(iter(collected_only))
        prefix='tests/test_connectors.py::test_pdf_type_magic_caps_and_encoding_fail_without_published_artifact['
        suffix='-headers4-1024-UNSAFE_ENCODING]'
        def payload_bytes(node):
            assert node.startswith(prefix) and node.endswith(suffix)
            return codecs.decode(node[len(prefix):-len(suffix)],'unicode_escape').encode('latin1')
        actual_bytes=payload_bytes(actual_node); collected_bytes=payload_bytes(collected_node)
        assert actual_bytes[:4]==collected_bytes[:4]==bytes.fromhex('1f8b0800')
        assert actual_bytes[8:]==collected_bytes[8:]
        nodeid_exception={'reason':'Existing gzip fixture import-time mtime only; payload and remaining parameters identical',
                          'actual_node':actual_node,'collected_node':collected_node,
                          'actual_mtime_header_hex':actual_bytes[4:8].hex(),'collected_mtime_header_hex':collected_bytes[4:8].hex()}
    assert len(actual_nodes & set(collected))==len(cases)-(1 if nodeid_exception else 0)
    assert all(not x.findall('.//'+tag) for tag in ('failure','error','skipped'))
    independent=[c for c in cases if 'test_cont44_independent' in c.attrib['classname']]
    assert len(independent)==expected['independent_new']>0
    assert sum(any(name in c.attrib['classname'] for name in ('test_cont44_first_trial','test_cont44_replay','test_cont44_governance')) for c in cases)==expected['author_new']
    names=[(c.attrib['classname'],c.attrib['name']) for c in cases];assert len(names)==len(set(names))
    history={}
    for retained in read(BASE/'planning/retained-development-failures.json'):
        for key,hashkey in (('path','sha256'),('log','log_sha256')):
            assert sha((ROOT/retained[key]).read_bytes())==retained[hashkey]
            history[retained[key]]=retained[hashkey]
    for name,expected_sha in read(BASE/'planning/retained-historical-evidence.json').items():
        assert sha((ROOT/name).read_bytes())==expected_sha,name
        history[name]=expected_sha
    binding=None
    if (BASE/'planning/retained-package-input-binding.json').exists():
        binding=read(BASE/'planning/retained-package-input-binding.json')
        initial=read(BASE/binding['failure_record'])
        assert sha((BASE/binding['preserved_input']).read_bytes())==binding['input_sha256']==initial['data_inputs'][binding['recorded_input']]
    prior_audit=json.loads(subprocess.check_output(['git','show',parent+':docs/requirements-audit.json'],cwd=ROOT))
    audit=read(ROOT/'docs/requirements-audit.json')
    old_rows={v['requirement_id']:v for v in prior_audit['requirements']};new_rows={v['requirement_id']:v for v in audit['requirements']}
    assert set(old_rows)==set(new_rows) and len(new_rows)==234
    assert set(k for k in old_rows if old_rows[k]!=new_rows[k])<=set(read(BASE/'review/audit-scope.json')['allowed_scope_changes'])
    assert all(old_rows[k]['status']==new_rows[k]['status'] for k in old_rows)
    assert old_rows['RQ-P018']==new_rows['RQ-P018']
    assert old_rows['RQ-R41']==new_rows['RQ-R41']
    assert old_rows['RQ-Q22']==new_rows['RQ-Q22']
    assert old_rows['RQ-Q19']['status']==new_rows['RQ-Q19']['status']=='partial'
    from collections import Counter
    assert dict(Counter(v['status'] for v in new_rows.values()))==release['requirements']
    import csv
    with (ROOT/'docs/requirements-audit.csv').open(encoding='utf-8-sig',newline='') as stream:
        csv_rows=list(csv.DictReader(stream))
    assert len(csv_rows)==234 and len({v['需求ID'] for v in csv_rows})==234
    assert {v['需求ID'] for v in csv_rows}==set(new_rows)
    for row in csv_rows:
        expected_row=new_rows[row['需求ID']]
        assert row['状态代码']==expected_row['status'] and row['已实现子集']==expected_row['implemented_scope'],row['需求ID']
    csv_verification={'rows':234,'id_status_scope_match_json':True,'current_csv_sha256':sha((ROOT/'docs/requirements-audit.csv').read_bytes())}

    pkg=read(EV/'package-inspection.json');archive=Path(read(EV/'final-package.json')['command'][-1]);archive_bytes=archive.read_bytes()
    assert sha(archive_bytes)==pkg['archive_sha256']
    with zipfile.ZipFile(archive) as z:
        payload_paths=[]
        for f in pkg['manifest']['file_manifest']:
            p=Path(f['path']);assert not p.is_absolute() and '..' not in p.parts
            b=z.read(f['path']);assert b==(ROOT/p).read_bytes() and sha(b)==f['sha256'] and len(b)==f['size']
            payload_paths.append(f['path'])
        assert len(payload_paths)==len(set(payload_paths))
    result=read(EV/'package-result.json')
    assert result['status']=='PASS' and result['archive_sha256']==pkg['archive_sha256'] and result['manifest_sha256']==pkg['manifest_sha256']
    assert result['business_schema']==5 and result['catalog_schema']==2
    assert result['schema_migrations_applied']==[] and pkg['manifest']['migrations']==[]
    for flag in ('monthly_review_append_history_preserved','monthly_policy_cost_position_and_equal_weight_preserved','research_report_and_disabled_policy_history_preserved',
                 'source_business_bytes_unchanged','source_database_and_asset_facts_unchanged','source_credentials_unchanged',
                 'backup_restored_and_candidate_http_verified','prior_stop_preserved','worker_started_and_stopped'):
        assert result[flag],flag
    for flag in ('automatic_restart','user_installation_deployed','live_enabled'):assert result[flag] is False,flag
    browser_dir=EV/'browser-final';summaries={p.name:read(p) for p in sorted(browser_dir.glob('*summary.json'))}
    assert len(summaries)==40 and all(v['status']=='PASS' for v in summaries.values())
    flows=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in summaries.values())
    lifecycle=read(browser_dir/'lifecycle-managed.json')
    assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
    assert flows==208
    comparison=summaries['cont44-first-trial-browser-summary.json']
    assert comparison['actual_backend'] and comparison['synthetic']
    assert not comparison['page_errors'] and not comparison['final_reads']
    assert len(comparison['flows'])==7
    assert {'ordinary-preview-register-no-run','explicit-real-worker','fixed-monthly-position-exit-report','refresh-restores-no-write','explicit-development-export','external-SHA-upload-and-actual-reconstruction','wrong-SHA-rejected'}==set(comparison['flows'])
    folder=EV/'isolated-reconstruction';isolated=read(folder/'result.json')
    assert isolated['status']=='PASS' and isolated['source_sha256']==freeze['source_sha256']
    assert isolated['original_database_used'] is False and isolated['fresh_locked_venv']
    assert isolated['six_families'] and isolated['actual_reconstructions']==7 and isolated['walkforward_full_actually_completed_and_retrained']
    assert len(isolated['commands'])==9 and all(v['exit_code']==0 for v in isolated['commands'])
    reconstruction_cases=read(folder/'cases.json');assert reconstruction_cases==isolated['cases']
    assert {(c['family'],c['scope']) for c in reconstruction_cases}=={(f,'DEVELOPMENT') for f in ('RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT')}|{('WALKFORWARD','FULL')}
    from apps.api.core import digest
    isolated_details={}
    for case in reconstruction_cases:
        label=case['label'];env=read(folder/(label+'-bundle.json'));guard=read(folder/(label+'-isolation.json'));rebuilt=read(folder/(label+'-result.json'))
        assert digest(env['bundle'])==env['bundle_sha256']==case['anchor']==(folder/(label+'-trusted.sha256')).read_text().strip()
        assert guard['all_sqlite_connections_denied'] and guard['fresh_venv'] and not guard['origin_access_attempts']
        assert str(ROOT) in guard['origin_paths_denied'] and any('/origin-' in n for n in guard['origin_paths_denied'])
        assert rebuilt['status']==rebuilt['numerical']['status']=='EXACT' and rebuilt['governance']['status']=='VERIFIED'
        assert not rebuilt['whole_experiment_reconstructed'] and not rebuilt['live_authorized'] and not rebuilt['governance']['promotion_authorized']
        if case['scope']=='FULL':assert rebuilt['numerical']['final_from_retrained_model_reconstructed']
        isolated_details[label]={'case':case,'isolation':guard,'result':rebuilt}
    isolation_evidence={p.name:sha(p.read_bytes()) for p in folder.iterdir() if p.is_file()}
    fresh_dir=BASE/'evidence/final-first-trial-install';fresh=read(fresh_dir/'result.json')
    assert fresh['status']=='PASS' and fresh['installation_independent'] and fresh['original_objects_restored'] and fresh['persistent_stop_restored']
    assert fresh['synthetic_only'] and not fresh['windows_verified'] and not fresh['strategy_effect_verified'] and not fresh['live_authorized']
    assert all(fresh['independence_before_install'].values()) and fresh['fresh_directory_preserved']
    assert len(fresh['cleanup'])==2 and all(v['stop_exit']==0 and v['port_closed'] and v['process_record_removed'] for v in fresh['cleanup'])
    assert all(c['exit_code']==0 and not c['timed_out'] for c in fresh['commands'])
    for command in fresh['commands']:assert sha((fresh_dir/command['log']).read_bytes())==command['log_sha256']
    copied=read(fresh_dir/'source-copy-manifest.json')
    for name,expected_hash in copied.items():assert sha((ROOT/name).read_bytes())==expected_hash
    for name,expected_hash in fresh['installed']['lock_sha256'].items():assert copied[name]==expected_hash
    restored=read(fresh_dir/'browser-restored/restored-readback.json')
    assert restored==fresh['restored_readback'] and restored['original_objects_equal'] and restored['stop_preserved']
    assert not restored['posts'] and not restored['page_errors'] and not restored['forbidden_reads']
    assert read(fresh_dir/'backup-manifest.json')['credentials_included'] is False
    assert result['first_trial_actual_development_and_monthly_report_restored'] and result['unified_capability_family_count']==6
    assert result['unified_export_and_installed_cli_reconstruction']=='EXACT' and result['no_jobs_started_by_restored_reads_or_export']
    output={'status':'PASS','reviewer':'/root/independent_qa','scope':'CONT44 frozen software evidence; DEVELOPMENT report-governance/accounting/fresh-reconstruction scope and S1 boundary in acceptance.md',
            'source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),'records':checks,
            'backend':{'testcases':len(cases),'independent_cont44':len(independent),'failures':0,'errors':0,'skipped':0},
            'metadata_semantics':metadata,'audit_changes_allowed':read(BASE/'review/audit-scope.json')['allowed_scope_changes'],'isolated_reconstruction':{'result':isolated,'cases':isolated_details,'evidence_hashes':isolation_evidence},'fresh_installation':fresh,'current_csv_verification':csv_verification,'nodeid_timestamp_exception':nodeid_exception,'retained_package_input_binding':binding,'payload_root_hashes':payload,'retained_history':history,'attempt1_preservation':{'verified_files':len(retained_attempt['files']),'old_archive_sha256':old_pkg['archive_sha256'],'old_source_sha256':old_freeze['source_sha256']},
            'package':{'archive_sha256':sha(archive_bytes),'manifest_sha256':pkg['manifest_sha256'],'bytes':len(archive_bytes),
                       'payload_count':len(payload_paths),'all_match_workspace':True,'trusted':pkg['trusted'],'exercise':result},
            'browser':{'scripts':len(summaries),'flows':flows,'cleanup_confirmed':True,'comparison':comparison},
            'limitations':['Synthetic cents/share ledger, not market authority or actual strategy profitability',
                           'No external paid calls, Windows verification, forward trading or live permission',
                           'Frozen browser executed preservation assertions; do not infer independently rehashed originals unless saved']}
    (BASE/'review/final-evidence-verification.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:output[k] for k in ('status','source_sha256','backend')},indent=2))


if __name__=='__main__':main()
