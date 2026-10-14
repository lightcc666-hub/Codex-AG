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
BASE=ROOT/'docs/continuation/cont42'
EV=BASE/'evidence/round-4'
sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda p:json.loads(p.read_text())


def main():
    freeze=read(BASE/'planning/final-source.json')
    assert source_files(ROOT)==freeze['files'],'current source differs from freeze'
    assert len(freeze['files'])==347 and freeze['source_sha256']=='c55ca90e54b1f379ae89b417cc090b106f20076d8b7bc660ee3b3515b762271a'
    assert sha(json.dumps(freeze['files'],sort_keys=True).encode())==freeze['source_sha256']
    refreeze=read(BASE/'planning/fixture-isolation-refreeze.json')
    old_dir=BASE/'planning/attempt1-retained'; old_freeze=read(old_dir/'final-source.json')
    assert refreeze['previous_source_sha256']==old_freeze['source_sha256']
    middle_dir=BASE/'planning/attempt2-retained'; middle=read(middle_dir/'final-source.json')
    assert refreeze['current_source_sha256']==middle['source_sha256']
    assert sha(json.dumps(middle['files'],sort_keys=True).encode())==middle['source_sha256']
    assert sha(json.dumps(old_freeze['files'],sort_keys=True).encode())==old_freeze['source_sha256']
    assert set(old_freeze['files'])==set(middle['files'])==set(freeze['files'])
    changed=[name for name in old_freeze['files'] if old_freeze['files'][name]!=middle['files'][name]]
    assert changed==refreeze['changed_files']==['scripts/browser-cont42-research-reports.cjs']
    assert refreeze['backend_was_started'] is False
    old_ev=BASE/'evidence/round-4-attempt1-retained'
    old_pkg=read(old_ev/'package-inspection.json'); old_zip=Path(refreeze['prior_archive_retained'])
    assert sha(old_zip.read_bytes())==old_pkg['archive_sha256']
    old_payload=read(old_dir/'final-payload-inputs.json')
    assert sha((old_dir/'RELEASE.json').read_bytes())==old_payload['RELEASE.json']
    with zipfile.ZipFile(old_zip) as archive:
        for item in old_pkg['manifest']['file_manifest']:
            raw=archive.read(item['path']); assert sha(raw)==item['sha256'] and len(raw)==item['size']
            if item['path'] in old_freeze['files']:assert sha(raw)==old_freeze['files'][item['path']]
        for name,expected_hash in old_payload.items():assert sha(archive.read(name))==expected_hash
        assert archive.read('RELEASE.json')==(old_dir/'RELEASE.json').read_bytes()
        previous_script=archive.read(changed[0]).decode()
    expected_script=(previous_script.replace('browser-owned-synthetic-fixture','cont42-self-authored-report-fixture')
        .replace("source_version:'cont02-v1'","source_version:'cont42-report-v1'")
        .replace('fixture://browser-reference','fixture://cont42-report-reference')
        .replace('滚动研究合成完整日历','CONT42自著报告合成完整日历'))
    assert expected_script==(ROOT/changed[0]).read_text(),'fixture fix changed more than declared identity'
    prior_browser=read(old_ev/'final-browser.json')
    assert prior_browser['exit_code']==1 and prior_browser['source_sha256']==old_freeze['source_sha256']
    assert sha((old_ev/prior_browser['log']).read_bytes())==prior_browser['log_sha256']
    assert 'DATASET_REVOKED' in (old_ev/prior_browser['log']).read_text()
    assert not (old_ev/'final-backend.json').exists()
    pair_path=BASE/'evidence/round-3/isolated-fixture-browser-pair.json'; paired=read(pair_path)
    assert paired['exit_code']==0 and paired['source_sha256']==middle['source_sha256'] and paired['files']==middle['files']
    assert sha((pair_path.parent/paired['log']).read_bytes())==paired['log_sha256']
    last_changes=[name for name in middle['files'] if middle['files'][name]!=freeze['files'][name]]
    assert last_changes==['tests/test_cont17_release_independent.py']
    old_test=subprocess.check_output(['git','show','d2f32b269c5d6f53b9400e9e4b77de824e91b6a3:'+last_changes[0]],cwd=ROOT)
    assert sha(old_test)==middle['files'][last_changes[0]]
    needle="                'browser-walkforward-portfolio-test.cjs',\n"
    assert old_test.decode().replace(needle,needle+"                'browser-cont42-research-reports.cjs',\n")== (ROOT/last_changes[0]).read_text()
    middle_ev=BASE/'evidence/round-4-attempt2-retained'
    failed_backend=read(middle_ev/'final-backend.json')
    assert failed_backend['exit_code']==1 and failed_backend['source_sha256']==middle['source_sha256']
    assert sha((middle_ev/failed_backend['log']).read_bytes())==failed_backend['log_sha256']
    failed_xml=ET.parse(middle_ev/'final-backend.xml'); failed_cases=failed_xml.findall('.//testcase')
    failures=[v for v in failed_cases if v.find('failure') is not None]
    assert len(failed_cases)==2496 and len(failures)==1 and not failed_xml.findall('.//error') and not failed_xml.findall('.//skipped')
    assert failures[0].attrib['name']=='test_success_checks_all_browser_scripts_and_redacts_token'
    middle_pkg=read(middle_ev/'package-inspection.json'); middle_archive=Path(read(middle_ev/'final-package.json')['command'][-1])
    assert sha(middle_archive.read_bytes())==middle_pkg['archive_sha256']
    middle_payload=read(middle_dir/'final-payload-inputs.json')
    with zipfile.ZipFile(middle_archive) as archive:
        for item in middle_pkg['manifest']['file_manifest']:
            raw=archive.read(item['path']); assert sha(raw)==item['sha256'] and len(raw)==item['size']
            if item['path'] in middle['files']:assert sha(raw)==middle['files'][item['path']]
        for name,expected_hash in middle_payload.items():assert sha(archive.read(name))==expected_hash
        assert archive.read('RELEASE.json')==(middle_dir/'RELEASE.json').read_bytes()

    disk_dir=BASE/'evidence/round-4-attempt3-disk-full-retained'
    disk_record=read(disk_dir/'final-backend.json'); diagnosis=read(disk_dir/'diagnosis.json')
    assert disk_record['exit_code']==1 and disk_record['source_sha256']==freeze['source_sha256']==diagnosis['source_sha256']
    assert sha((disk_dir/disk_record['log']).read_bytes())==disk_record['log_sha256']
    disk_xml=ET.parse(disk_dir/'final-backend.xml'); disk_cases=disk_xml.findall('.//testcase')
    disk_bad=[(kind,node) for case in disk_cases for kind in ('failure','error') if (node:=case.find(kind)) is not None]
    assert len(disk_cases)==2496 and len(disk_bad)==181
    assert sum(kind=='failure' for kind,node in disk_bad)==diagnosis['failed']==4
    assert sum(kind=='error' for kind,node in disk_bad)==diagnosis['errors']==177
    assert not disk_xml.findall('.//skipped') and diagnosis['passed']==2315 and diagnosis['source_changes'] is False
    assert all('disk is full' in node.attrib.get('message','') or 'Errno 28' in node.attrib.get('message','') for kind,node in disk_bad)
    retention=read(disk_dir/'temp-directory-retention.json'); retained_root=Path(retention['retained'])
    assert retention['status']=='BYTE_EXACT_RELOCATED_NOT_DELETED' and retained_root.is_dir()
    retained_files=retained_bytes=retained_links=0
    for name,details in retention['files'].items():
        relative=Path(name);assert not relative.is_absolute() and '..' not in relative.parts
        actual=retained_root/relative
        if 'link' in details:
            assert actual.is_symlink() and str(actual.readlink())==details['link'];retained_links+=1
        else:
            assert actual.is_file() and actual.stat().st_size==details['bytes'] and sha(actual.read_bytes())==details['sha256']
            retained_files+=1;retained_bytes+=details['bytes']
    disk_evidence={'counts':{'passed':2315,'failures':4,'errors':177},'all_error_messages_report_enospc':True,
        'retention_manifest_sha256':sha((disk_dir/'temp-directory-retention.json').read_bytes()),
        'retained_directory':str(retained_root),'verified_files':retained_files,'verified_links':retained_links,'verified_bytes':retained_bytes,
        'source_unchanged':True,'retry_requires_complete_fresh_2496_not_stitched':True}
    whitespace=read(BASE/'review/whitespace-check.json')
    assert whitespace['non_exception_exit_code']==0
    assert len(whitespace['exception_paths'])==9
    expected_exceptions={
        'docs/continuation/cont42/evidence/round-2/independent-governance-envelope-corrected.log',
        'docs/continuation/cont42/evidence/round-2/independent-governance-envelope-corrected.xml',
        'docs/continuation/cont42/evidence/round-4-attempt1-retained/browser-final/raw-original-download.csv',
        'docs/continuation/cont42/evidence/round-4/browser-final/raw-original-download.csv'}
    actual_exceptions=set(whitespace['exception_paths'])
    extra_csv='docs/continuation/cont42/evidence/round-4-attempt2-retained/browser-final/raw-original-download.csv'
    expected_exceptions|={extra_csv,
        'docs/continuation/cont42/evidence/round-4-attempt2-retained/final-backend.log',
        'docs/continuation/cont42/evidence/round-4-attempt2-retained/final-backend.xml'}
    expected_exceptions|={'docs/continuation/cont42/evidence/round-4-attempt3-disk-full-retained/final-backend.log',
        'docs/continuation/cont42/evidence/round-4-attempt3-disk-full-retained/final-backend.xml'}
    assert actual_exceptions==expected_exceptions
    for name,expected_hash in whitespace['exception_paths'].items():assert sha((ROOT/name).read_bytes())==expected_hash
    refreeze_evidence={'source_changes':changed,'production_source_unchanged':True,'old_archive_sha256':old_pkg['archive_sha256'],
        'attempt2_failed_backend':{'passed':2495,'failed':1,'archive_sha256':middle_pkg['archive_sha256'],'final_source_change_only':last_changes},'old_root_payload_hashes':old_payload,'old_browser_failure_preserved':True,'prior_backend_not_started':True,
        'pair_verification':paired,'raw_evidence_whitespace_exceptions':whitespace}
    checks={}
    for name in ('final-backend','final-browser','final-build','final-frontend','final-package','final-isolated-reconstruction'):
        p=EV/(name+'.json');record=read(p);checked=check_record(p,ROOT)
        assert checked['status']=='PASS' and record['source_sha256']==freeze['source_sha256'],name
        checks[name]={**checked,'source_sha256':record['source_sha256'],'elapsed_seconds':record['elapsed_seconds'],'command':record['command']}
    payload=read(BASE/'planning/final-payload-inputs.json')
    assert all(sha((ROOT/k).read_bytes())==v for k,v in payload.items())
    release=read(ROOT/'RELEASE.json');prior_path=BASE/'planning/RELEASE-v41-before-update.json';prior=read(prior_path)
    parent='d2f32b269c5d6f53b9400e9e4b77de824e91b6a3'
    assert prior_path.read_bytes()==subprocess.check_output(['git','show',parent+':RELEASE.json'],cwd=ROOT)
    original='docs/releases/original-delivered-RELEASE.json'
    assert (ROOT/original).read_bytes()==subprocess.check_output(['git','show',parent+':'+original],cwd=ROOT)
    assert release['parent_git_commit']==parent
    assert release['version']==(ROOT/'VERSION').read_text().strip()=='0.42.0-rc.1'
    assert release['version'] in (ROOT/'README.md').read_text().splitlines()[0]
    assert release['checks']['backend_evidence']==['docs/continuation/cont42/evidence/round-4/final-backend.json']
    assert release['whole_prd_complete'] is False and release['live_enabled'] is False
    assert release['verification_status']=='SEE_FINAL_ACCEPTANCE_EVIDENCE'
    # Requirement count changes require separate R41 semantic review; do not demand parent equality.
    metadata={'previous_release_bytes_match_fixed_parent':True,'original_delivered_bytes_preserved':True,
              'prior_version':prior['version'],'current_version':release['version'],
              'changed_keys':sorted(k for k in release.keys()|prior.keys() if release.get(k)!=prior.get(k)),
              'requirements_before':prior['requirements'],'requirements_current':release['requirements'],
              'meaning':'Current release pointer; historical metadata retained. Acceptance is established by final evidence, not a candidate status field.'}
    backend=read(EV/'final-backend.json')
    assert all(backend['data_inputs'].get(k)==payload[k] for k in ('VERSION','RELEASE.json'))
    retry='docs/continuation/cont42/evidence/retry-backend-after-temp-capacity.py'
    assert backend['data_inputs'][retry]==sha((ROOT/retry).read_bytes())
    assert '--basetemp=/workspace/cont42-final-backend-temp/pytest' in backend['command']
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
    independent=[c for c in cases if 'test_cont42_independent' in c.attrib['classname']]
    assert len(independent)==expected['independent_new']>0
    assert sum('test_cont42_report_governance' in c.attrib['classname'] for c in cases)==expected['author_new']
    names=[(c.attrib['classname'],c.attrib['name']) for c in cases];assert len(names)==len(set(names))
    history={}
    assert len(read(BASE/'planning/retained-development-failures.json'))==7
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
    for flag in ('research_report_and_disabled_policy_history_preserved',
                 'source_business_bytes_unchanged','source_database_and_asset_facts_unchanged','source_credentials_unchanged',
                 'backup_restored_and_candidate_http_verified','prior_stop_preserved','worker_started_and_stopped'):
        assert result[flag],flag
    for flag in ('automatic_restart','user_installation_deployed','live_enabled'):assert result[flag] is False,flag
    browser_dir=EV/'browser-final';summaries={p.name:read(p) for p in sorted(browser_dir.glob('*summary.json'))}
    assert len(summaries)==38 and all(v['status']=='PASS' for v in summaries.values())
    flows=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in summaries.values())
    lifecycle=read(browser_dir/'lifecycle-managed.json')
    assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
    assert flows==193
    comparison=summaries['cont42-research-reports-browser-summary.json']
    assert comparison['actual_backend'] and comparison['synthetic']
    assert not comparison['page_errors'] and not comparison['final_reads']
    assert len(comparison['flows'])==8
    assert {'disabled-period-immutable-history','viewer-write-denied','refresh-read-without-final',
            'self-contained-training-report-download','exact-ledger-amount-attribution'}<=set(comparison['flows'])
    folder=EV/'isolated-reconstruction'
    isolated=read(folder/'result.json'); isolation=read(folder/'isolation.json'); reconstruction=read(folder/'reconstruction.json')
    assert isolated['status']=='PASS' and isolated['source_sha256']==freeze['source_sha256']
    assert isolated['original_database_used'] is False and isolated['fresh_locked_venv'] and isolated['training_report_reconstructed']
    assert len(isolated['commands'])==3 and all(v['exit_code']==0 for v in isolated['commands'])
    assert isolation['all_sqlite_connections_denied'] and isolation['fresh_venv'] and not isolation['origin_access_attempts']
    assert str(ROOT) in isolation['origin_paths_denied'] and any(v.endswith('/export-origin') for v in isolation['origin_paths_denied'])
    assert reconstruction['status']=='EXACT' and not reconstruction['whole_experiment_reconstructed'] and not reconstruction['live_authorized']
    assert all(v['status']=='MATCH' for v in reconstruction['checks'].values())
    training=reconstruction['training_replay']; assert training['status']=='EXACT' and training['development_training_reconstructed']
    assert training['checks']['folds']==training['checks']['fitted_folds']==2
    assert training['checks']['forecast_batches']==18 and set(training['checks']['arms'])=={'candidate','equal_weight','cash'}
    envelope=read(folder/'report-bundle.json')
    from apps.api.core import digest
    assert digest(envelope['bundle'])==envelope['bundle_sha256']==isolated['external_anchor_sha256']==(folder/'trusted-bundle.sha256').read_text().strip()
    isolation_evidence={p.name:sha(p.read_bytes()) for p in folder.iterdir() if p.is_file()}
    prelaunch=read(EV/'prelaunch-path-error.json')
    assert prelaunch['isolated_test_started'] is False and prelaunch['backend_started'] is False and prelaunch['product_source_changed'] is False
    output={'status':'PASS','reviewer':'/root/independent_qa','scope':'CONT42 frozen software evidence; DEVELOPMENT report-governance/accounting/fresh-reconstruction scope and S1 boundary in acceptance.md',
            'source_sha256':freeze['source_sha256'],'fixture_refreeze_verification':refreeze_evidence,'disk_capacity_retry_verification':disk_evidence,'source_files':len(freeze['files']),'records':checks,
            'backend':{'testcases':len(cases),'independent_cont42':len(independent),'failures':0,'errors':0,'skipped':0},
            'metadata_semantics':metadata,'audit_changes_allowed':read(BASE/'review/audit-scope.json')['allowed_scope_changes'],'isolated_reconstruction':{'result':isolated,'isolation':isolation,'reconstruction':reconstruction,'evidence_hashes':isolation_evidence},'current_csv_verification':csv_verification,'nodeid_timestamp_exception':nodeid_exception,'retained_package_input_binding':binding,'payload_root_hashes':payload,'retained_history':history,
            'package':{'archive_sha256':sha(archive_bytes),'manifest_sha256':pkg['manifest_sha256'],'bytes':len(archive_bytes),
                       'payload_count':len(payload_paths),'all_match_workspace':True,'trusted':pkg['trusted'],'exercise':result},
            'browser':{'scripts':len(summaries),'flows':flows,'cleanup_confirmed':True,'comparison':comparison},
            'limitations':['Synthetic cents/share ledger, not market authority or actual strategy profitability',
                           'No external paid calls, Windows verification, forward trading or live permission',
                           'Frozen browser executed preservation assertions; do not infer independently rehashed originals unless saved']}
    (BASE/'review/final-evidence-verification.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:output[k] for k in ('status','source_sha256','backend')},indent=2))


if __name__=='__main__':main()
