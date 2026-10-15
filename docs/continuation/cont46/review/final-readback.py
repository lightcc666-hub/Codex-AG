"""Read completed CONT46 evidence only. Never run tests, services or reconstruction."""
import collections
import csv
import difflib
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
BASE=ROOT/'docs/continuation/cont46'
PRIOR=ROOT/'docs/continuation/cont45'
EV=BASE/'evidence/candidate-2/round-4'
BROWSER_EV=EV
sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda p:json.loads(p.read_text())
PARENT='63b9734f79ed0f108b152bd88b83ad9139fe3298'
FAMILIES={'RULE_BASELINE','MODEL','PORTFOLIO','COMPARISON','WALKFORWARD','PERIOD_REPORT'}


def main():
    freeze=read(BASE/'planning/final-source.json')
    assert source_files(ROOT)==freeze['files']
    assert sha(json.dumps(freeze['files'],sort_keys=True).encode())==freeze['source_sha256']
    checks={};records={}
    for name in ('final-build','final-frontend','final-browser','final-backend','final-package','frozen-reconstruction-inputs'):
        p=(BROWSER_EV if name=='final-browser' else EV)/(name+'.json');r=read(p);checked=check_record(p,ROOT)
        assert checked['status']=='PASS' and r['exit_code']==0 and r['source_sha256']==freeze['source_sha256'],name
        for key in ('VERSION','RELEASE.json','README.md','Plan.md'):
            assert r['data_inputs'][key]==sha((ROOT/key).read_bytes()),(name,key)
        records[name]=r;checks[name]={**checked,'elapsed_seconds':r['elapsed_seconds'],'command':r['command']}
    frontend_log=(EV/records['final-frontend']['log']).read_text()
    assert 'tests 33' in frontend_log and 'pass 33' in frontend_log and 'fail 0' in frontend_log
    payload=read(BASE/'planning/final-payload-inputs.json')
    assert all(sha((ROOT/n).read_bytes())==h for n,h in payload.items())
    interrupted=read(BASE/'review/interrupted-final-browser-preservation.json')
    for name,expected_hash in interrupted['files'].items():assert sha((ROOT/name).read_bytes())==expected_hash,name
    assert read(BASE/'evidence/final/round-4/final-browser.json')['exit_code']!=0
    candidate1=read(BASE/'planning/candidate-1-preservation.json')
    for name,expected_hash in candidate1['files'].items():assert sha((ROOT/name).read_bytes())==expected_hash,name
    assert read(BASE/'evidence/resumed/round-4/final-browser.json')['exit_code']!=0
    assert not (BASE/'evidence/final/round-4/final-backend.json').exists(), 'Candidate1 did not run backend'
    assert not (BASE/'evidence/final/round-4/final-package.json').exists(), 'Candidate1 did not run package'
    release=read(ROOT/'RELEASE.json');prior_path=BASE/'planning/RELEASE-v45-before-update.json';prior=read(prior_path)
    assert prior_path.read_bytes()==subprocess.check_output(['git','show',PARENT+':RELEASE.json'],cwd=ROOT)
    original='docs/releases/original-delivered-RELEASE.json'
    assert (ROOT/original).read_bytes()==subprocess.check_output(['git','show',PARENT+':'+original],cwd=ROOT)
    meta=read(BASE/'planning/metadata-history-audit.json')
    assert {k for k in prior if release.get(k)!=prior[k]}==set(meta['changed_current_fields'])
    assert set(release)-set(prior)==set(meta['added_scope_fields'])
    assert sha(prior_path.read_bytes())==meta['prior_metadata_sha256']
    assert release['parent_git_commit']==PARENT and release['version']==(ROOT/'VERSION').read_text().strip()=='0.46.0-rc.1'
    assert release['source_sha256']==freeze['source_sha256'] and release['source_files']==len(freeze['files'])
    assert release['verification_status']=='SEE_FINAL_ACCEPTANCE_EVIDENCE' and not release['whole_prd_complete'] and not release['live_enabled']
    assert 'historical' in release['checks']['note'].lower(), 'Current release must distinguish prior dependency installation evidence'
    audit=read(ROOT/'docs/requirements-audit.json');assert audit==read(BASE/'planning/requirements-before.json')
    assert audit==json.loads(subprocess.check_output(['git','show',PARENT+':docs/requirements-audit.json'],cwd=ROOT))
    rows={r['requirement_id']:r for r in audit['requirements']};assert len(rows)==len(audit['requirements'])==234
    assert dict(collections.Counter(r['status'] for r in rows.values()))==release['requirements']
    with (ROOT/'docs/requirements-audit.csv').open(encoding='utf-8-sig',newline='') as f: csvrows=list(csv.DictReader(f))
    assert len(csvrows)==234 and {r['需求ID'] for r in csvrows}==set(rows)
    for r in csvrows:assert r['状态代码']==rows[r['需求ID']]['status'] and r['已实现子集']==rows[r['需求ID']]['implemented_scope']
    history=read(BASE/'planning/retained-historical-evidence.json')
    for name,value in history.items():assert sha((ROOT/name).read_bytes())==value,name
    retained_candidates={}
    for attempt in (1,2,3):
        manifest_path=PRIOR/('planning/attempt-'+str(attempt)+'-preservation.json')
        preserved=read(manifest_path)
        for name,expected_hash in preserved['files'].items():
            assert sha((ROOT/name).read_bytes())==expected_hash,name
        old_dir=PRIOR/('evidence/attempt-'+str(attempt))
        old_freeze=read(PRIOR/('planning/final-source-attempt-'+str(attempt)+'.json'))
        assert sha(json.dumps(old_freeze['files'],sort_keys=True).encode())==old_freeze['source_sha256']
        old_release=read(old_dir/'frozen-source/RELEASE.json')
        assert old_release['source_sha256']==old_freeze['source_sha256']
        old_browser=read(old_dir/'round-4/final-browser.json')
        assert old_browser['source_sha256']==old_freeze['source_sha256']
        if attempt in (1,2):
            assert not (old_dir/'round-4/final-backend.json').exists(),'Old candidate never reached full backend'
            assert old_browser['exit_code']!=0
        else:
            assert old_browser['exit_code']==0
            failed_backend=read(old_dir/'round-4/final-backend.json')
            assert failed_backend['exit_code']!=0 and failed_backend['source_sha256']==old_freeze['source_sha256']
            assert sha((old_dir/'round-4'/failed_backend['log']).read_bytes())==failed_backend['log_sha256']
            failed_xml=ET.parse(old_dir/'round-4/final-backend.xml')
            failed_cases=failed_xml.findall('.//testcase')
            assert len(failed_cases)==2669 and len(failed_xml.findall('.//failure'))==1
            assert not failed_xml.findall('.//error') and not failed_xml.findall('.//skipped')
            failed_case=next(c for c in failed_cases if c.find('failure') is not None)
            assert failed_case.attrib['name']=='test_success_checks_all_browser_scripts_and_redacts_token'
            assert 'test_cont17_release_independent' in failed_case.attrib['classname']
        assert sha((old_dir/'round-4'/old_browser['log']).read_bytes())==old_browser['log_sha256']
        archived_package=None
        if 'archive' in preserved:
            old_archive=Path(preserved['archive']);old_inspection=read(old_dir/'round-4/package/package-inspection.json')
            assert sha(old_archive.read_bytes())==preserved['archive_sha256']==old_inspection['archive_sha256']
            with zipfile.ZipFile(old_archive) as z:
                payload=old_inspection['manifest']['file_manifest']
                assert len(payload)==len({f['path'] for f in payload})
                for f in payload:
                    path=Path(f['path']);assert not path.is_absolute() and '..' not in path.parts
                    raw=z.read(f['path']);assert sha(raw)==f['sha256'] and len(raw)==f['size']
                    if f['path'] in old_freeze['files']:assert f['sha256']==old_freeze['files'][f['path']]
                assert z.read('RELEASE.json')==(old_dir/'frozen-source/RELEASE.json').read_bytes()
            archived_package={'path':str(old_archive),'sha256':preserved['archive_sha256'],'payload_count':len(payload)}
        retained_candidates[str(attempt)]={'manifest_sha256':sha(manifest_path.read_bytes()),
            'preserved_files':len(preserved['files']),'source_sha256':old_freeze['source_sha256'],
            'browser_failed_backend_not_started':attempt in (1,2),
            'browser_pass_backend_2668_pass_1_fail':attempt==3,'archive':archived_package}
    early=BASE/'evidence/round-3/user-journey.json'
    early_record=read(early)
    assert early_record['exit_code']!=0, 'Retain original failed browser label candidate'
    assert sha((early.parent/early_record['log']).read_bytes())==early_record['log_sha256']
    assert (BASE/'evidence/target-browser-runner.py').is_file()
    for attempt_path in sorted((BASE/'planning').glob('attempt-*-preservation.json')):
        kept=read(attempt_path)
        for name,expected_hash in kept['files'].items():assert sha((ROOT/name).read_bytes())==expected_hash,name
        if 'archive' in kept:assert sha(Path(kept['archive']).read_bytes())==kept['archive_sha256']
    backend=records['final-backend'];cmd=backend['command']
    assert 'tests' in cmd and '-q' in cmd and '-k' not in cmd and '-m' in cmd
    assert '-p' in cmd and cmd[cmd.index('-p')+1]=='cont46_temp_plugin'
    assert len([a for a in cmd if a.startswith('--basetemp=')])==1
    assert all(not a.startswith(('-k','--deselect','--ignore')) for a in cmd)
    coordinator=read(EV/'final-backend-coordinator.json')
    assert coordinator['status']=='PASS' and coordinator['helper_unchanged']
    assert coordinator['source_unchanged'] and coordinator['payload_unchanged'] and coordinator['historical_unchanged']
    assert coordinator['capacity_floor_gib']>=6.0
    assert coordinator['helper_sha256']==sha((BASE/'evidence/cont46_temp_plugin.py').read_bytes())
    allocations=[json.loads(line) for line in (EV/'backend-temp-allocations.jsonl').read_text().splitlines()]
    assert allocations and {a['root_index'] for a in allocations}=={0,1}
    stable={}
    for a in allocations:
        assert stable.setdefault(a['basename'],a['root_index'])==a['root_index']
        assert Path(a['path']).is_dir(), 'Final verification directories must remain retained'
    assert len({a['path'] for a in allocations})==len(allocations)

    expected=read(BASE/'planning/candidate-2-expected-test-count.json')
    tree=ET.parse(EV/'final-backend.xml');cases=tree.findall('.//testcase')
    assert all(not tree.findall('.//'+tag) for tag in ('failure','error','skipped'))
    collected_path=BASE/'review/candidate-2-collected-nodeids.txt';binding=read(BASE/'review/candidate-2-collection-binding.json')
    assert binding['source_sha256']==freeze['source_sha256']
    assert sha(collected_path.read_bytes())==binding['nodeids_sha256']
    collection_path=ROOT/binding['collection_log']
    assert sha(collection_path.read_bytes())==binding['collection_log_sha256']
    assert sha(collection_path.with_suffix('.json').read_bytes())==binding['collection_record_sha256']
    assert check_record(collection_path.with_suffix('.json'),ROOT)['status']=='PASS'
    collected=collected_path.read_text().splitlines()
    assert len(cases)==len(collected)==expected['total']
    actual={junit_node_id(c.attrib['classname'],c.attrib['name'],ROOT) for c in cases}
    assert len(actual)==len(cases)==len(set(collected))
    actual_only=actual-set(collected);collected_only=set(collected)-actual;exception=None
    if actual_only or collected_only:
        import codecs
        assert len(actual_only)==len(collected_only)==1
        a=next(iter(actual_only));b=next(iter(collected_only))
        prefix='tests/test_connectors.py::test_pdf_type_magic_caps_and_encoding_fail_without_published_artifact['
        suffix='-headers4-1024-UNSAFE_ENCODING]'
        def decode(n):
            assert n.startswith(prefix) and n.endswith(suffix)
            return codecs.decode(n[len(prefix):-len(suffix)],'unicode_escape').encode('latin1')
        aa,bb=decode(a),decode(b)
        assert aa[:4]==bb[:4]==bytes.fromhex('1f8b0800') and aa[8:]==bb[8:]
        exception={'reason':'Only existing gzip import-time mtime bytes [4:8] differ','actual':a,'collected':b}
    independent_count=sum('test_cont46_independent' in c.attrib['classname'] for c in cases)
    assert independent_count==expected['independent_new']
    pkgdir=EV/'package';inspection=read(pkgdir/'package-inspection.json');result=read(pkgdir/'package-result.json')
    archive=Path('/workspace/Codex-AG-artifacts/v0.46.0-rc.1.zip')
    assert sha(archive.read_bytes())==inspection['archive_sha256']==result['archive_sha256']
    with zipfile.ZipFile(archive) as z:
        files=inspection['manifest']['file_manifest'];assert len(files)==len({f['path'] for f in files})==result['payload_count']
        for f in files:
            p=Path(f['path']);assert not p.is_absolute() and '..' not in p.parts
            raw=z.read(f['path']);assert raw==(ROOT/p).read_bytes() and sha(raw)==f['sha256'] and len(raw)==f['size']
    assert result['status']=='PASS' and result['six_family_verified'] and result['derived_evaluation_verified'] and result['strategy_snapshot_verified'] and result['campaign_history_verified']
    for flag in ('fresh_dependencies_installed','independent_virtualenv','api_worker_started','backup_restore_tested','live_enabled'):assert result[flag] is False,flag
    inputs_path=EV/'reconstruction-inputs/trusted-inputs.json';inputs=read(inputs_path)
    assert result['input_manifest_sha256']==sha(inputs_path.read_bytes())
    assert len(inputs['cases'])==len(result['cases'])==15
    assert collections.Counter(c['kind'] for c in inputs['cases'])=={'UNIFIED':6,'EVALUATION':7,'STRATEGY':1,'CAMPAIGN':1}
    assert {c['family'] for c in inputs['cases'] if c['kind']=='UNIFIED'}==FAMILIES
    index={c['name']:c for c in result['cases']}
    for case in inputs['cases']:
        record=index[case['name']];p=Path(case['path']);rebuilt=pkgdir/(case['name']+'-result.json');value=read(rebuilt)
        assert record['input_file_sha256']==sha(p.read_bytes()) and record['result_sha256']==sha(rebuilt.read_bytes())
        assert record['expected_sha256']==case['expected_sha256'] and record['anchor_origin']==case['anchor_origin']
        source=read(p);anchored=source.get('snapshot',source) if case['kind'] in ('STRATEGY','CAMPAIGN') else source['bundle']
        assert sha(json.dumps(anchored,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode())==case['expected_sha256']
        assert value['status']==('VERIFIED' if case['kind']=='STRATEGY' else 'VERIFIED_HISTORICAL_ACCOUNTING' if case['kind']=='CAMPAIGN' else 'EXACT') and not value['live_authorized']
    lifecycle_paths=list(BROWSER_EV.rglob('lifecycle-managed.json'))
    assert len(lifecycle_paths)==1,'Require one complete final managed browser evidence directory'
    browser_dir=lifecycle_paths[0].parent
    summaries={p.name:read(p) for p in browser_dir.glob('*summary.json')}
    assert len(summaries)==expected['browser_scripts'] and all(v['status']=='PASS' for v in summaries.values())
    assert len(summaries)==42
    new=summaries['cont46-browser-summary.json']
    assert new['actual_backend'] and new['synthetic'] and not new['final_reads'] and not new['page_errors']
    assert len(new['flows'])==10 and 'authentic-list-insertion-preserves-plan-DOM-identity' in new['flows']
    dom=new['dom_identity']
    assert dom['passed'] and dom['before']['connected']
    assert dom['before']['text']==dom['authentic_list']['a_id']
    assert not dom['after']['connected'] or dom['after']['text']==dom['authentic_list']['a_id']
    assert dom['authentic_list']['ids'].index(dom['authentic_list']['b_id'])<dom['authentic_list']['ids'].index(dom['authentic_list']['a_id'])
    correction=BASE/'evidence/final-correction'
    red=read(correction/'red/browser/cont46-list-dom-identity.json')
    green=read(correction/'green/browser/cont46-list-dom-identity.json')
    assert red['passed'] is False and red['before']['text']==red['authentic_list']['a_id']
    assert red['after']['connected'] and red['after']['text']==red['authentic_list']['b_id']
    assert green['passed'] is True and not green['after']['connected']
    assert green['after']['text']==green['authentic_list']['a_id']
    old_ui=BASE/'evidence/candidate-1/frozen-source/apps/web/src/WalkForwardResearch.tsx'
    current_ui=ROOT/'apps/web/src/WalkForwardResearch.tsx'
    old_text=old_ui.read_text();current_text=current_ui.read_text()
    changes=[(tag,old_text[i:j],current_text[a:b]) for tag,i,j,a,b in difflib.SequenceMatcher(None,old_text,current_text,autojunk=False).get_opcodes() if tag!='equal']
    assert changes==[('insert','',' key={v.id}')]
    for color,label,expected_exit in [('red','list-identity-old-red',1),('green','list-identity-new-green',0)]:
        record=read(correction/color/'round-3'/(label+'.json'))
        assert record['exit_code']==expected_exit
        assert sha((correction/color/'round-3'/record['log']).read_bytes())==record['log_sha256']
        assert record['files']['apps/web/src/WalkForwardResearch.tsx']==sha((old_ui if color=='red' else current_ui).read_bytes())
        cleanup=read(correction/color/'browser/lifecycle-managed.json')[-1]
        assert cleanup['process_record_removed'] and cleanup['api_port_closed']
    assert read(correction/'red/snapshot-timing-note.json')['no_test_result_changed'] is True
    assert new['detail']['summary']['hypothesis_count']==2
    assert new['detail']['summary']['used']['logical_runs']==1
    assert new['detail']['summary']['used']['candidate_fits']==4
    assert new['detail']['summary']['decision']=='INCONCLUSIVE'
    assert new['verified']['status']=='VERIFIED_HISTORICAL_ACCOUNTING'
    assert new['verified']['current_authority_restored'] is False and new['verified']['live_authorized'] is False
    assert 'ONLY_WF_UI_FAMILY_IN_THIS_SCRIPT' in new['limitations']
    assert summaries['cont45-browser-summary.json']['status']=='PASS'
    life=read(browser_dir/'lifecycle-managed.json');assert life[-1]['process_record_removed'] and life[-1]['api_port_closed']
    legacy_flows=sum(len(v['flows']) if isinstance(v.get('flows'),list) else v.get('flows',0) for v in summaries.values())
    proof={'status':'PASS','scope':'CONT46_BOUNDED_ENGINEERING_NOT_FULL_S1','source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),
           'checks':checks,'backend_tests':len(cases),'independent_tests':independent_count,'nodeid_exception':exception,'browser_scripts':len(summaries),
           'legacy_reported_flows':legacy_flows,'new_browser_summary':new,'browser_cleanup':life[-1],'package_payloads':len(files),
           'package_bytes':archive.stat().st_size,'package_sha256':sha(archive.read_bytes()),'package_cases':result['cases'],
           'fresh_dependencies_installed':False,'requirements_234_exact_unchanged':True,'requirements':release['requirements'],
           'historical_evidence':history,'retained_candidates':retained_candidates,'candidate1_preserved_files':len(candidate1['files']),'csv_sha256':sha((ROOT/'docs/requirements-audit.csv').read_bytes()),'metadata_history_preserved':True}
    (BASE/'review/final-evidence-verification.json').write_text(json.dumps(proof,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({'status':'PASS','tests':len(cases),'browser_scripts':len(summaries),'package_payloads':len(files)},ensure_ascii=False))

if __name__=='__main__':main()
