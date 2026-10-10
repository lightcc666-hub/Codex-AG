"""Build final research package without approving, registering or executing it."""
from pathlib import Path
import json,hashlib,sys
root=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(root))
from scripts.release_packages import build_package,inspect_package,DATABASES
version=(root/'VERSION').read_text().strip()
assert version=='0.28.0-rc.1'
output=Path('/workspace/deliverables/cont28')/f'ashare-v{version}-linux-research.zip'
result=build_package(root,output,release_id='v0.28.0-rc.1',application_version=version,
 schema_contract=[{'database':name,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0],'write_version':0} for name in sorted(DATABASES)],
 config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=[])
checked=inspect_package(output)
assert checked['manifest_sha256']==result['manifest_sha256']
summary={'status':'PASS','version':version,'archive':str(output),'bytes':output.stat().st_size,
 'archive_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'manifest_sha256':result['manifest_sha256'],
 'package_source_identity_sha256':result['source_identity_sha256'],'complete_package_files':len(checked['manifest']['file_manifest']),
 'schema_versions':{name:0 for name in sorted(DATABASES)},'migrations':[],
 'registered_or_executed':False,'trust_approval_created':False,'production_deployment':False,
 'scope':'actual final v0.28 package integrity; A/B migration runtime behavior is separately tested; not historical v27 binary upgrade'}
(root/'docs/continuation/cont28/release-package.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2))
