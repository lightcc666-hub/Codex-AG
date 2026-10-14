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
BASE=ROOT/'docs/continuation/cont39'
EV=BASE/'evidence/round-4'
sha=lambda b:hashlib.sha256(b).hexdigest()
read=lambda p:json.loads(p.read_text())


def main():
    freeze=read(BASE/'planning/final-source.json')
    assert source_files(ROOT)==freeze['files'],'current source differs from freeze'
    checks={}
    for name in ('final-backend','final-browser','final-build','final-frontend','final-package'):
        p=EV/(name+'.json');record=read(p);checked=check_record(p,ROOT)
        assert checked['status']=='PASS' and record['source_sha256']==freeze['source_sha256'],name
        checks[name]={**checked,'source_sha256':record['source_sha256'],'elapsed_seconds':record['elapsed_seconds'],'command':record['command']}
    payload=read(BASE/'planning/final-payload-inputs.json')
    assert all(sha((ROOT/k).read_bytes())==v for k,v in payload.items())
    release=read(ROOT/'RELEASE.json');prior_path=BASE/'planning/RELEASE-v38-before-update.json';prior=read(prior_path)
    parent='acfa5314e1892849fa5a244db44ab1e6533726b3'
    assert prior_path.read_bytes()==subprocess.check_output(['git','show',parent+':RELEASE.json'],cwd=ROOT)
    original='docs/releases/original-delivered-RELEASE.json'
    assert (ROOT/original).read_bytes()==subprocess.check_output(['git','show',parent+':'+original],cwd=ROOT)
    assert release['parent_git_commit']==parent
    assert release['version']==(ROOT/'VERSION').read_text().strip()=='0.39.0-rc.1'
    assert release['version'] in (ROOT/'README.md').read_text().splitlines()[0]
    assert release['checks']['backend_evidence']==['docs/continuation/cont39/evidence/round-4/final-backend.json']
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
    expected=read(BASE/'planning/expected-test-count.json')
    x=ET.parse(EV/'final-backend.xml');cases=x.findall('.//testcase')
    collected_path=BASE/'planning/collected-nodeids.txt'
    assert sha(collected_path.read_bytes())==expected['nodeids_sha256']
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
    independent=[c for c in cases if 'test_cont39_independent' in c.attrib['classname']]
    assert len(independent)==expected['independent_cont39']>0
    assert sum('test_cont39_comparability' in c.attrib['classname'] for c in cases)==expected['author_cont39']
    names=[(c.attrib['classname'],c.attrib['name']) for c in cases];assert len(names)==len(set(names))
    history={}
    for name,expected_sha in read(BASE/'planning/retained-development-failures.json').items():
        p=(BASE/name).resolve();assert p.is_relative_to(ROOT)
        assert sha(p.read_bytes())==expected_sha,name
        history[str(p.relative_to(ROOT))]=expected_sha
    binding=read(BASE/'planning/retained-package-input-binding.json')
    initial=read(BASE/binding['failure_record'])
    assert sha((BASE/binding['preserved_input']).read_bytes())==binding['input_sha256']==initial['data_inputs'][binding['recorded_input']]
    prior_audit=json.loads(subprocess.check_output(['git','show',parent+':docs/requirements-audit.json'],cwd=ROOT))
    audit=read(ROOT/'docs/requirements-audit.json')
    old_rows={v['requirement_id']:v for v in prior_audit['requirements']};new_rows={v['requirement_id']:v for v in audit['requirements']}
    assert set(old_rows)==set(new_rows) and len(new_rows)==234
    assert [k for k in old_rows if old_rows[k]!=new_rows[k]]==['RQ-R41']
    assert old_rows['RQ-R41']['status']=='not_implemented' and new_rows['RQ-R41']['status']=='implemented'
    from collections import Counter
    assert dict(Counter(v['status'] for v in new_rows.values()))==release['requirements']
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
    for flag in ('literature_cards_evidence_history_unknown_and_negative_preserved',
                 'source_business_bytes_unchanged','source_database_and_asset_facts_unchanged','source_credentials_unchanged',
                 'backup_restored_and_candidate_http_verified','prior_stop_preserved','worker_started_and_stopped'):
        assert result[flag],flag
    for flag in ('automatic_restart','user_installation_deployed','live_enabled'):assert result[flag] is False,flag
    browser_dir=EV/'browser-final';summaries={p.name:read(p) for p in sorted(browser_dir.glob('*summary.json'))}
    assert len(summaries)==37 and all(v['status']=='PASS' for v in summaries.values())
    flows=sum(len(v['flows']) if isinstance(v['flows'],list) else v['flows'] for v in summaries.values())
    lifecycle=read(browser_dir/'lifecycle-managed.json')
    assert lifecycle[-1]['process_record_removed'] and lifecycle[-1]['api_port_closed']
    current={k:v for k,v in summaries.items() if 'cont39' in k}
    assert len(current)==1 and all(not v.get('page_errors',[]) for v in current.values())
    cont39=next(iter(current.values()))
    expected_flows={
        'all-fourteen-unknown-fields-saved-with-reasons-not-zero-cost',
        'source-reported-IC-up-net-not-improved-retained-as-negative-observation',
        'fixed-evidence-anchor-and-exact-original-quote-readable',
        'cross-market-and-frequency-cards-compared-with-blockers-no-ranking',
        'engineering-tool-card-uses-engineering-metric-without-investment-return',
        'four-append-only-revisions-preserve-original-hashes-fields-and-metrics',
        'viewer-can-read-history-but-write-is-rejected',
        'reload-restores-history-without-changing-original-review-or-queue','STOP-and-live-unchanged'}
    assert set(cont39['flows'])==expected_flows
    assert len(cont39['card_ids'])==len(set(cont39['card_ids']))==4
    assert len(cont39['card_hashes'])==4 and len(cont39['evidence_ids'])>=1
    for checksum in [cont39['source_sha256'],cont39['legacy_review_sha256'],*cont39['card_hashes']]:
        assert len(checksum)==64 and all(c in '0123456789abcdef' for c in checksum)
    compared=cont39['comparison']
    assert compared['ranking_allowed'] is False and compared['conclusion']=='INCONCLUSIVE'
    assert len(compared['items'])==2 and len(compared['comparison_fields'])==14
    assert {'MARKET_DIFFERENT','FREQUENCY_DIFFERENT'} <= {v['code'] for v in compared['blockers']}
    output={'status':'PASS','reviewer':'/root/independent_qa','scope':'CONT39 frozen software evidence; semantic R41 decision in acceptance.md',
            'source_sha256':freeze['source_sha256'],'source_files':len(freeze['files']),'records':checks,
            'backend':{'testcases':len(cases),'independent_cont39':len(independent),'failures':0,'errors':0,'skipped':0},
            'metadata_semantics':metadata,'audit_only_changed_requirement':'RQ-R41','nodeid_timestamp_exception':nodeid_exception,'retained_package_input_binding':binding,'payload_root_hashes':payload,'retained_history':history,
            'package':{'archive_sha256':sha(archive_bytes),'manifest_sha256':pkg['manifest_sha256'],'bytes':len(archive_bytes),
                       'payload_count':len(payload_paths),'all_match_workspace':True,'trusted':pkg['trusted'],'exercise':result},
            'browser':{'scripts':len(summaries),'flows':flows,'cleanup_confirmed':True,'cont39':current},
            'limitations':['Synthetic sources and declared metrics, not verified paper or market outcomes',
                           'No external paid calls, Windows verification, forward trading or live permission',
                           'Frozen browser executed preservation assertions; do not infer independently rehashed originals unless saved']}
    (BASE/'review/final-evidence-verification.json').write_text(json.dumps(output,ensure_ascii=False,indent=2)+'\n')
    print(json.dumps({k:output[k] for k in ('status','source_sha256','backend')},indent=2))


if __name__=='__main__':main()
