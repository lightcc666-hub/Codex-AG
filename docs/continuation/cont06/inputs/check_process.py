"""Consistency checks for actual process artifacts; not proof of historical chronology."""
from pathlib import Path
import hashlib,json
root=Path(__file__).resolve().parents[4]
def read(name):return json.loads((root/name).read_text())
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
contracts=read('docs/continuation/cont06/planning/task-contracts-current.json')['contracts']
required=set(read('agents/task_contract.schema.json')['required'])
assert len(contracts)==5
assert {c['owner'] for c in contracts}=={'/root','/root/reference_ui','/root/diagnostics','/root/baseline_review'}
for c in contracts:
    assert required.issubset(c)
    assert c['owner']!=c['reviewer']
    assert c['allowed_paths'] and c['acceptance'] and c['stop_conditions']
ownership=read('docs/continuation/cont06/source-ownership.json')
for item in ownership['files']:
    assert sha(root/item['path'])==item['sha256'],item['path']
original=root/'docs/continuation/cont05/inputs/original-delivered.zip'
assert sha(original)==ownership['original_sha256']=='e0f5aeb5821051bc9a2ad3e7f2602b86a56b862698ae852b858d949cf53dfa1e'
print(json.dumps({'status':'PASS','contracts':len(contracts),'changed_source_files':len(ownership['files']),
 'checks':['CONT06-PROCESS-CONTRACTS','CONT06-OBSERVED-CAPABILITIES','CONT06-OWNERSHIP-AND-ORIGINAL'],
 'limits':['File consistency does not prove initial project chronology or OS isolation. Actual independent review separately checks collaboration and authorization.']},ensure_ascii=False,indent=2))
