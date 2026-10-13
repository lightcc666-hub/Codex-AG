import hashlib,json,sys,tempfile
from pathlib import Path
root=Path('/workspace/Codex-AG');sys.path.insert(0,str(root))
from scripts import release_packages as p
out=root/'docs/continuation/cont31/evidence/round-4'
out.mkdir(parents=True,exist_ok=True)
artifacts=Path('/workspace/Codex-AG-artifacts');artifacts.mkdir(exist_ok=True)
version=(root/'VERSION').read_text().strip()
schema=[{'database':name,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0],'write_version':0} for name in sorted(p.DATABASES)]
archive=artifacts/(version+'-engineering-schema0.zip')
result=p.build_package(root,archive,release_id='cont31-engineering-schema0',application_version=version,schema_contract=schema,config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})
readback=p.inspect_package(archive)
assert result['archive_sha256']==readback['archive_sha256'] and readback['trusted'] is False
report={key:readback[key] for key in ('archive_sha256','manifest_sha256','source_identity_sha256','trusted')}
report.update(status='PASS',artifact=str(archive),file_count=len(readback['manifest']['file_manifest']),scope='complete Linux engineering package inspection only; schema0; not approved or deployed to user installation',migration_scope='none; no schema upgrade claimed',dependency_contract=readback['manifest']['environment_contract'],bytes=archive.stat().st_size)
(out/'package-inspection.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
print(json.dumps({k:v for k,v in report.items() if k!='dependency_contract'},ensure_ascii=False,indent=2))
