"""Independent read-only consistency check, not semantic approval by itself."""
from pathlib import Path
import hashlib,json,sys,xml.etree.ElementTree as ET
ROOT=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(ROOT))
from scripts.check_evidence import source_files,check_record
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
read=lambda name:json.loads((ROOT/name).read_text())
old=read('docs/continuation/cont04/evidence/round-4/full-backend.json')['files'];current=source_files(ROOT)
ownership=read('docs/continuation/cont05/source-ownership.json')
changed={k for k in set(old)|set(current) if old.get(k)!=current.get(k)}
assert changed=={r['path'] for r in ownership['files']}
for row in ownership['files']:
    assert row['before_sha256']==old.get(row['path']) and row['sha256']==current.get(row['path'])
assert not (ROOT/'.git').exists()
archive=Path('/workspace/attachments/00fdfdcd-b21c-4669-969e-25095332f0a0/A股量化交易Agent系统-研究版.zip')
assert sha(archive)==ownership['original_sha256']=='e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e'
contracts=read('docs/continuation/cont05/planning/task-contracts.json')['contracts']
assert {r['owner'] for r in contracts}=={'/root','/root/baseline_review','/root/diagnostics','/root/reference_ui'}
required=read('agents/task_contract.schema.json')['required']
for row in contracts:
    assert set(required).issubset(row) and row['status'] in ('TODO','IN_PROGRESS','BLOCKED','REVIEW','DONE')
    assert row['allowed_paths'] and row['dependencies'] and row['acceptance']
records=['full-backend','frontend-tests','frontend-build','legacy-compatibility','engineering-records']
checked={name:check_record(ROOT/f'docs/continuation/cont05/evidence/round-4/{name}.json',ROOT) for name in records}
assert all(r['status']=='PASS' for r in checked.values()),checked
run=read('docs/continuation/cont05/evidence/round-4/full-backend.json')
xml=next(arg.split('=',1)[1] for arg in run['command'] if arg.startswith('--junitxml='))
cases={c.attrib['classname'].replace('.','/')+'.py::'+c.attrib['name']:not any(c.find(t) is not None for t in ('failure','error','skipped')) for c in ET.parse(ROOT/xml).iter('testcase')}
gates=['tests/test_quant.py::test_published_manifest_is_immutable_reproducible_and_rejects_tampering','tests/test_models.py::test_full_api_reproducibility_reload_latest_prediction_and_holdout_ledger','tests/test_platform.py::test_untrusted_instruction_is_data_and_origin_block']
assert all(cases.get(n) for n in gates),{n:cases.get(n) for n in gates}
regression=read('docs/continuation/cont05/final-regression-evidence.json')
assert regression['status']=='PASS' and all(r['status']=='PASS' for r in regression['regression_records'])
print(json.dumps({'status':'PASS','reviewer':'/root/baseline_review','source_sha256':run['source_sha256'],'changed_source_files':sorted(changed),'source_ownership_count':len(changed),'actual_contract_owners':[r['owner'] for r in contracts],'current_record_checks':checked,'E041_actual_passed_cases':gates,'regression_records':len(regression['regression_records']),'original_zip_sha256':sha(archive),'limits':['machine consistency does not prove original instruction creation chronology','ownership is observed collaboration discipline, not OS sandbox','original archive outside repository input inventory; hash explicitly checked here','semantic independent approval is separate review document']},ensure_ascii=False,indent=2))
