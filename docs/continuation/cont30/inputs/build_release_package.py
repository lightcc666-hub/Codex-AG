"""Build final research package without approving, registering or executing it."""
from pathlib import Path
import json,hashlib,sys
root=Path(__file__).resolve().parents[4]
sys.path.insert(0,str(root))
from scripts.release_packages import build_package,inspect_package,DATABASES
version=(root/'VERSION').read_text().strip()
assert version=='0.30.0-rc.1'
output=Path('/workspace/deliverables/cont30')/f'ashare-v{version}-linux-research.zip'
result=build_package(root,output,release_id='v0.30.0-rc.1',application_version=version,
 schema_contract=[{'database':name,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0,2] if name=='business.sqlite' else [0],'write_version':2 if name=='business.sqlite' else 0} for name in sorted(DATABASES)],
 config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},migrations=[{'registered_id':'offline-minute-metadata-v1','database':'business.sqlite','from_version':0,'to_version':2,'reversible':True}])
checked=inspect_package(output)
assert checked['manifest_sha256']==result['manifest_sha256']
summary={'status':'PASS','version':version,'archive':str(output),'bytes':output.stat().st_size,
 'archive_sha256':hashlib.sha256(output.read_bytes()).hexdigest(),'manifest_sha256':result['manifest_sha256'],
 'package_source_identity_sha256':result['source_identity_sha256'],'complete_package_files':len(checked['manifest']['file_manifest']),
 'schema_versions':{name:(2 if name=='business.sqlite' else 0) for name in sorted(DATABASES)},'migrations':checked['manifest']['migrations'],
 'registered_or_executed':False,'trust_approval_created':False,'production_deployment':False,
 'scope':'actual final v0.30 package integrity; historical v29 source upgrade/rollback/recovery separately verified in isolated runtime; schema1 requires separately declared 1-to-2 package'}
(root/'docs/continuation/cont30/release-package.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n')
print(json.dumps(summary,ensure_ascii=False,indent=2))
