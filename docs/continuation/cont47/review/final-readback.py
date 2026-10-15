"""Read completed frozen CONT47 evidence. Never run tests/services/collection."""
import collections
import csv
import hashlib
import json
import re
import subprocess
import sys
import zipfile
import xml.etree.ElementTree as ET
from pathlib import Path
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
from scripts.check_evidence import check_record,source_files,junit_node_id
BASE=ROOT/'docs/continuation/cont47'
EV=BASE/'evidence/candidate-2-resumed/round-4'
BROWSER_EV=EV
PACKAGE_EV=BASE/'evidence/candidate-2-resumed-package2/round-4'
PARENT='e725e4c0315863080f4aa1983181eb7801f802c3'
SOURCE='bc602d601c2a64cce75c6223e2f0d949d2077caf5a4d07c5c310581a7cd27121'
sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda p:json.loads(p.read_text())

def preserved(mapping):
    for name,value in mapping.items():
        assert sha((ROOT/name).read_bytes())==value,name

def main():
    freeze=read(BASE/'planning/final-source-candidate2-resumed.json')
    assert len(freeze['files'])==410 and freeze['source_sha256']==SOURCE
    assert source_files(ROOT)==freeze['files']
    preserved(freeze['root_payload'])
    assert sha(json.dumps(freeze['files'],sort_keys=True).encode())==SOURCE
    release=read(ROOT/'RELEASE.json')
    assert release['source_sha256']==SOURCE and release['source_files']==410
    assert release['version']==(ROOT/'VERSION').read_text().strip()=='0.47.0-rc.1'
    assert release['parent_git_commit']==PARENT
    assert release['verification_status']=='SEE_FINAL_ACCEPTANCE_EVIDENCE'
    assert not release['whole_prd_complete'] and not release['live_enabled'] and release['real_forward_days']==0
    priorpath=BASE/'planning/RELEASE-v46-before-update.json'
    assert priorpath.read_bytes()==subprocess.check_output(['git','show',PARENT+':RELEASE.json'],cwd=ROOT)
    prior=read(priorpath)
    changed={'version','generated_at','parent_git_commit','source_sha256','source_files','checks','source_inventory','release_notes','schema_package_scope','requirements_semantics','prior_release_metadata'}
    assert {k for k in prior if prior[k]!=release.get(k)}==changed
    assert set(release)-set(prior)=={'account_lifecycle_scope'} and not set(prior)-set(release)
    assert release['schema_package_scope']['ledger']=={'read':[0,1],'write':1,'migration':'ledger-lifecycle-v1'}
    audit=read(ROOT/'docs/requirements-audit.json')
    assert audit==json.loads(subprocess.check_output(['git','show',PARENT+':docs/requirements-audit.json'],cwd=ROOT))
    rows={r['requirement_id']:r for r in audit['requirements']}
    assert len(rows)==len(audit['requirements'])==234
    assert dict(collections.Counter(r['status'] for r in rows.values()))==release['requirements']
    assert sorted(release['requirements'].values())==[4,19,26,185]
    with (ROOT/'docs/requirements-audit.csv').open(encoding='utf-8-sig',newline='') as f:
        csvrows=list(csv.DictReader(f))
    assert len(csvrows)==234 and {r['需求ID'] for r in csvrows}==set(rows)
    assert all(r['状态代码']==rows[r['需求ID']]['status'] for r in csvrows)
    retained=read(BASE/'planning/retained-evidence.json')['files']
    assert len(retained)==1146
    preserved(retained)
    preserved(read(ROOT/'docs/continuation/cont44/planning/retained-historical-evidence.json'))
    for i in (1,2,3):
        preserved(read(ROOT/f'docs/continuation/cont45/planning/attempt-{i}-preservation.json')['files'])
    candidate1=read(BASE/'planning/candidate-1-preservation.json')
    assert len(candidate1['files'])==439
    preserved(candidate1['files'])
    oldfreeze=read(ROOT/candidate1['original_freeze_copy'])
    assert len(oldfreeze['files'])==409 and oldfreeze['source_sha256']=='bcde6049ba9b734072c44bd6146c611dcbe4ff203136b1c4a361f5e77fa42b63'
    oldxml=ET.parse(BASE/'evidence/candidate-1/round-4/final-backend.xml')
    assert len(oldxml.findall('.//testcase'))==2759 and len(oldxml.findall('.//failure'))==2
    assert not oldxml.findall('.//error') and not oldxml.findall('.//skipped')
    preflight=BASE/'evidence/candidate-2-resumed/round-3/release-preflight.json'
    assert check_record(preflight,ROOT)['status']=='PASS'
    gate=read(preflight)
    assert gate['source_sha256']==SOURCE and gate['files']==freeze['files'] and gate['exit_code']==0
    assert gate['command'][1:5]==['-m','pytest','tests/test_cont17_release_independent.py','-q']
    import ast
    expected_gate={n.name for n in ast.walk(ast.parse((ROOT/'tests/test_cont17_release_independent.py').read_text())) if isinstance(n,ast.FunctionDef) and n.name.startswith('test_')}
    gatexml=ET.parse(preflight.with_suffix('.xml'));gatecases=gatexml.findall('.//testcase')
    assert len(gatecases)==len(expected_gate)==4 and {c.attrib['name'] for c in gatecases}==expected_gate
    assert all(not gatexml.findall('.//'+tag) for tag in ('failure','error','skipped'))
    recovery=read(BASE/'review/environment-recovery-20261015.json')
    preserved(recovery['preserved_files'])
    assert recovery['deletion_set']==[] and recovery['browser_partial_summaries']==4
    assert recovery['browser_status']=='INTERRUPTED_NO_FINAL_RESULT_NO_MATCHING_PROCESS'
    interrupted=read(BASE/'review/candidate2-interrupted-preservation.json')
    preserved(interrupted['files'])
    old_record=read(BASE/'evidence/candidate-2/round-4/final-backend.json')
    assert old_record['exit_code']==2 and old_record['source_sha256']==SOURCE
    old_log=(BASE/'evidence/candidate-2/round-4'/old_record['log'])
    assert sha(old_log.read_bytes())==old_record['log_sha256'] and '711 passed' in old_log.read_text()
    interrupted_xml=ET.parse(BASE/'evidence/candidate-2/round-4/final-backend.xml')
    interrupted_cases=interrupted_xml.findall('.//testcase')
    assert len(interrupted_cases)==712 and sum(bool(c.get('name')) for c in interrupted_cases)==711
    assert len([c for c in interrupted_cases if c.get('name') is None])==1
    assert not interrupted_xml.findall('.//failure') and not interrupted_xml.findall('.//error')
    assert release['checks']['backend_evidence']==['docs/continuation/cont47/evidence/candidate-2-resumed/round-4/final-backend.json']
    failed_package=read(BASE/'review/package-attempt1-preservation.json')
    preserved(failed_package['files'])
    assert sha(Path(failed_package['archive']).read_bytes())==failed_package['archive_sha256']
    assert read(EV/'package/package-result.json')['status']=='FAIL'
    assert 'RESOURCE_OR_ENVIRONMENT_DIFFERENCE' in (EV/'package/rule_baseline-unified.log').read_text()
    records={}
    for name in ('build','frontend','backend','browser','package'):
        record_dir=BROWSER_EV if name=='browser' else PACKAGE_EV if name=='package' else EV
        path=record_dir/f'final-{name}.json';r=read(path)
        assert check_record(path,ROOT)['status']=='PASS' and r['exit_code']==0 and r['source_sha256']==SOURCE,name
        for key in ('VERSION','RELEASE.json','README.md','Plan.md','tests/fixtures/cont47-ledger-v0.sql'):
            assert r['data_inputs'][key]==sha((ROOT/key).read_bytes()),(name,key)
        for key,value in r['dependency_locks'].items():assert sha((ROOT/key).read_bytes())==value
        coordinator=read(record_dir/f'final-{name}-coordinator.json')
        assert coordinator['status']=='PASS' and coordinator['exit_code']==0
        assert all(coordinator[k] for k in ('source_unchanged','payload_unchanged','historical_unchanged','helper_unchanged'))
        preserved(coordinator['payload_inputs']);preserved(coordinator['historical_files'])
        records[name]=r
    frontend=(EV/records['frontend']['log']).read_text()
    assert re.search(r'\btests 35\b',frontend) and re.search(r'\bpass 35\b',frontend) and re.search(r'\bfail 0\b',frontend)
    cmd=records['backend']['command']
    assert cmd[1:3]==['-m','pytest'] and 'tests' in cmd and '-q' in cmd
    assert cmd[cmd.index('-p')+1]=='cont47_temp_plugin'
    assert all(not a.startswith(('-k','--deselect','--ignore')) for a in cmd)
    assert len([a for a in cmd if a.startswith('--basetemp=')])==1
    coordinator=read(EV/'final-backend-coordinator.json')
    assert coordinator['capacity_floor_gib']>=6
    assert coordinator['helper_sha256']==sha(Path('/workspace/cont47_temp_plugin.py').read_bytes())
    allocated=[json.loads(line) for line in (EV/'backend-temp-allocations.jsonl').read_text().splitlines()]
    used_temp_roots={a['root_index'] for a in allocated}
    assert allocated and used_temp_roots <= {0,1}
    stable={}
    for a in allocated:
        assert stable.setdefault(a['basename'],a['root_index'])==a['root_index']
        assert Path(a['path']).is_dir()
    assert len({a['path'] for a in allocated})==len(allocated)
    binding=read(BASE/'review/candidate-2-resumed-collection-binding.json')
    expected=read(BASE/'planning/candidate-2-resumed-expected-test-count.json')
    nodespath=BASE/'review/candidate-2-resumed-collected-nodeids.txt';nodes=nodespath.read_text().splitlines()
    assert sha(nodespath.read_bytes())==binding['nodeids_sha256'] and binding['source_sha256']==SOURCE
    collection=ROOT/binding['collection_log']
    assert sha(collection.read_bytes())==binding['collection_log_sha256']
    assert sha(collection.with_suffix('.json').read_bytes())==binding['collection_record_sha256']
    assert check_record(collection.with_suffix('.json'),ROOT)['status']=='PASS'
    tree=ET.parse(EV/'final-backend.xml');cases=tree.findall('.//testcase')
    assert all(not tree.findall('.//'+tag) for tag in ('failure','error','skipped'))
    actual={junit_node_id(c.attrib['classname'],c.attrib['name'],ROOT) for c in cases}
    assert len(cases)==len(actual)==len(nodes)==len(set(nodes))==expected['total']
    extra=actual-set(nodes);missing=set(nodes)-actual;exception=None
    if extra or missing:
        # Existing gzip fixture embeds import-time mtime; only those four bytes may differ.
        import codecs
        assert len(extra)==len(missing)==1
        prefix='tests/test_connectors.py::test_pdf_type_magic_caps_and_encoding_fail_without_published_artifact['
        suffix='-headers4-1024-UNSAFE_ENCODING]'
        def decode(n):
            assert n.startswith(prefix) and n.endswith(suffix)
            return codecs.decode(n[len(prefix):-len(suffix)],'unicode_escape').encode('latin1')
        a,b=decode(next(iter(extra))),decode(next(iter(missing)))
        assert a[:4]==b[:4]==bytes.fromhex('1f8b0800') and a[8:]==b[8:]
        exception={'reason':'existing gzip import-time mtime only','actual':sorted(extra),'collected':sorted(missing)}
    assert sum('test_cont47_independent' in c.attrib['classname'] for c in cases)==expected['independent_new']==17
    lifecycle=list((BROWSER_EV/'browser').rglob('lifecycle-managed.json'))
    assert len(lifecycle)==1
    browserdir=lifecycle[0].parent
    summaries={p.name:read(p) for p in browserdir.glob('*summary.json')}
    assert len(summaries)==43 and all(v['status']=='PASS' for v in summaries.values())
    current=summaries['cont47-browser-summary.json']
    assert current['actual_backend'] and current['synthetic'] and len(current['flows'])==15
    assert not current.get('page_errors',[])
    lifecycle_data=read(lifecycle[0]);actions=[r for r in lifecycle_data if 'action' in r]
    assert [r['action'] for r in actions]==['start','diagnose','stop','diagnose']
    assert [r['exit_code'] for r in actions]==[0,0,0,1]
    assert lifecycle_data[-1]['process_record_removed'] and lifecycle_data[-1]['api_port_closed']
    pkg=PACKAGE_EV/'package';result=read(pkg/'package-result.json');inspection=read(pkg/'package-inspection.json')
    archive=Path('/workspace/Codex-AG-artifacts/v0.47.0-rc.1-package-attempt-2.zip')
    assert result['status']=='PASS' and sha(archive.read_bytes())==result['archive_sha256']==inspection['archive_sha256']
    assert len(result['cases'])==17 and len({c['name'] for c in result['cases']})==17
    assert collections.Counter(c['kind'] for c in result['cases'])=={'UNIFIED':6,'EVALUATION':7,'STRATEGY':1,'CAMPAIGN':1,'ACCOUNT':1,'MONTH_HISTORY':1}
    assert all(result[k] for k in ('six_family_verified','derived_evaluation_verified','strategy_snapshot_verified','campaign_history_verified','account_history_verified','monthly_history_verified','original_15_cases_preserved'))
    assert all(result[k] is False for k in ('fresh_dependencies_installed','independent_virtualenv','api_worker_started','backup_restore_tested','live_enabled'))
    with zipfile.ZipFile(archive) as z:
        files=inspection['manifest']['file_manifest']
        assert len(files)==result['payload_count']==len({r['path'] for r in files})
        for row in files:
            path=Path(row['path']);assert not path.is_absolute() and '..' not in path.parts
            raw=z.read(row['path']);assert raw==(ROOT/path).read_bytes() and sha(raw)==row['sha256'] and len(raw)==row['size']
    for case in result['cases']:
        output=pkg/(case['name']+'-result.json');value=read(output)
        assert sha(output.read_bytes())==case['result_sha256'] and not value['live_authorized']
        assert value['status']==case['status']
        if case['kind'] in {'ACCOUNT','MONTH_HISTORY'}:assert not value['current_authority_restored']
    inputs=read(pkg/'inputs.json')
    for case in inputs['cases']:
        assert sha(Path(case['path']).read_bytes())==case['frozen_input_file_sha256']
        if case['kind'] in {'ACCOUNT','MONTH_HISTORY'}:
            assert sha(Path(case['anchor_path']).read_bytes())==case['anchor_file_sha256']
            assert sha(Path(case['browser_summary_path']).read_bytes())==case['browser_summary_sha256']
    result_summary={'status':'PASS','source_sha256':SOURCE,'source_files':410,'backend':len(cases),'independent':17,
        'frontend':35,'browser':43,'new_browser_flows':15,'package_cases':17,'package_payload':result['payload_count'],
        'candidate1_preserved_files':439,'release_preflight_tests':4,'retained_files':len(retained),'requirements':release['requirements'],'collection_exception':exception,
        'actual_temp_root_indices':sorted(used_temp_roots),
        'historical_runtime_archive':{'path':recovery['missing_archive'],'currently_available':Path(recovery['missing_archive']).is_file(),'prior_verified_archive_unavailable_after_environment_reinitialization':True,'full_raw_runtime_recovery_claimed':False},
        'recovery_deletion_set':[],'interrupted_browser_summaries_preserved':4,
        'real_forward_days':0,'live_enabled':False,'scope':'LOCAL_SIM_ENGINEERING_NOT_WHOLE_S1'}
    destination=BASE/'review/final-evidence-verification.json'
    with destination.open('x') as f:json.dump(result_summary,f,ensure_ascii=False,indent=2);f.write('\n')
    print(json.dumps(result_summary,ensure_ascii=False))

if __name__=='__main__':main()
