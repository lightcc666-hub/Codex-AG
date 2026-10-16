"""Package bytes are fixtures; package Python is deliberately never executed."""
import importlib.metadata
import io
import json
from pathlib import Path
import stat
import zipfile
import pytest
from scripts import release_packages as p


def schema():
    return [{'database':d,'version_basis':'SQLITE_PRAGMA_USER_VERSION','read_versions':[0],'write_version':0} for d in sorted(p.DATABASES)]


def fixture_tree(root):
    for name in p.REQUIRED:
        file=root/name;file.parent.mkdir(parents=True,exist_ok=True);file.write_text('# synthetic complete-shape fixture\n')
    (root/'VERSION').write_text('1.0.0\n');(root/'RELEASE.json').write_text('{"version":"1.0.0"}')
    (root/'requirements.lock').write_text('pytest=='+importlib.metadata.version('pytest')+'\n')
    (root/'apps/web/dist/index.html').write_text('<script src="/assets/app.js"></script>')
    (root/'apps/web/dist/assets').mkdir();(root/'apps/web/dist/assets/app.js').write_text('console.log("synthetic fixture");')
    (root/'apps/api/main.py').write_text('raise RuntimeError("PACKAGE CODE MUST NEVER EXECUTE")')
    return root


def build(tmp_path,**kw):
    root=fixture_tree(tmp_path/'source');archive=tmp_path/'package.zip'
    result=p.build_package(root,archive,release_id='release-a',application_version='1.0.0',schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]},**kw)
    return root,archive,result


def approve(root,result):
    # Trusted test-controller action; production package module intentionally has no approval API.
    target=root/'controller';target.mkdir(parents=True,exist_ok=True)
    entry={k:result[k] for k in ('archive_sha256','manifest_sha256','source_identity_sha256')}
    entry.update(approved=True,application_version='1.0.0',approval_provenance_ref='synthetic-independent-test-controller-review')
    (target/'approved-builds.json').write_text(json.dumps({'format_version':1,'entries':{'release-a':entry}}))


def rewrite(archive,mutate):
    with zipfile.ZipFile(archive) as z: entries=[(i,z.read(i)) for i in z.infolist()]
    entries=mutate(entries)
    with zipfile.ZipFile(archive,'w') as z:
        for info,data in entries:z.writestr(info,data)


def change_manifest(archive,change):
    def modify(entries):
        output=[]
        for info,data in entries:
            if info.filename==p.MANIFEST_NAME:
                value=json.loads(data);change(value);data=p.canonical(value)
            output.append((info,data))
        return output
    rewrite(archive,modify)


def test_approved_exact_package_register_and_verify_without_execution(tmp_path):
    source,archive,result=build(tmp_path);install=tmp_path/'install';approve(install,result)
    assert p.inspect_package(archive)['trusted'] is False
    verified=p.register_package(install,archive,'release-a')
    assert verified['trusted'] is True
    assert verified['environment_fingerprint']==result['manifest']['environment_contract']['dependency_fingerprint']
    assert p.verify_registered_release(install,'release-a')==verified
    assert p.register_package(install,archive,'release-a')==verified
    assert (Path(verified['slot_path'])/'apps/api/main.py').read_bytes()==(source/'apps/api/main.py').read_bytes()


def test_no_catalog_no_self_approval(tmp_path):
    _,archive,result=build(tmp_path)
    with pytest.raises(p.PackageError,match='BUILD_NOT_APPROVED'):p.register_package(tmp_path/'install',archive,'release-a')
    assert not (tmp_path/'install/releases').exists()
    assert 'approve' not in dir(p)


def test_approval_requires_all_three_digests_and_provenance(tmp_path):
    _,archive,result=build(tmp_path);root=tmp_path/'install';approve(root,result);catalog=root/'controller/approved-builds.json'
    original=json.loads(catalog.read_text())
    for key in ('archive_sha256','manifest_sha256','source_identity_sha256','approval_provenance_ref'):
        value=json.loads(json.dumps(original));value['entries']['release-a'][key]='0'*64 if key!='approval_provenance_ref' else ''
        catalog.write_text(json.dumps(value))
        with pytest.raises(p.PackageError):p.register_package(root,archive,'release-a')
        assert not (root/'releases/release-a').exists()


@pytest.mark.parametrize('name',['../escape','/absolute','a\\b','a/../b','AUX.txt','a:stream','a./b','a//b','a/','a\x00b'])
def test_unsafe_archive_names_rejected(tmp_path,name):
    _,archive,_=build(tmp_path)
    if '\x00' in name:
        with pytest.raises(p.PackageError):p._path(name)
        return
    rewrite(archive,lambda rows:rows+[(zipfile.ZipInfo(name),b'x')])
    with pytest.raises(p.PackageError):p.inspect_package(archive)
    assert not (tmp_path/'escape').exists()


@pytest.mark.parametrize('kind',['duplicate','case','symlink','fifo','extra','missing','digest','unknown_manifest','schema_unknown','config_unknown','version','frontend','lock','duplicate_json'])
def test_invalid_zip_or_manifest_is_rejected(tmp_path,kind):
    _,archive,_=build(tmp_path)
    if kind=='duplicate':rewrite(archive,lambda rows:rows+[rows[0]])
    elif kind=='case':rewrite(archive,lambda rows:rows+[(zipfile.ZipInfo('version'),b'1.0.0')])
    elif kind in {'symlink','fifo'}:
        info=zipfile.ZipInfo('scripts/evil');info.create_system=3;info.external_attr=((stat.S_IFLNK if kind=='symlink' else stat.S_IFIFO)|0o777)<<16
        rewrite(archive,lambda rows:rows+[(info,b'/tmp/target')])
    elif kind=='extra':rewrite(archive,lambda rows:rows+[(zipfile.ZipInfo('scripts/extra.py'),b'pass')])
    elif kind=='missing':rewrite(archive,lambda rows:[r for r in rows if r[0].filename!='VERSION'])
    elif kind=='digest':rewrite(archive,lambda rows:[(i,b'bad' if i.filename=='VERSION' else d) for i,d in rows])
    elif kind=='unknown_manifest':change_manifest(archive,lambda m:m.update(unknown=True))
    elif kind=='schema_unknown':change_manifest(archive,lambda m:m['schema_contract'][0].update(untrusted=True))
    elif kind=='config_unknown':change_manifest(archive,lambda m:m['config_contract'].update(script='execute'))
    elif kind=='version':change_manifest(archive,lambda m:m.update(application_version='2.0.0'))
    elif kind=='frontend':change_manifest(archive,lambda m:m.update(frontend_entry='https://example.com/app.js'))
    elif kind=='lock':change_manifest(archive,lambda m:m['dependency_locks'][0].update(sha256='0'*64))
    elif kind=='duplicate_json':rewrite(archive,lambda rows:[(i,b'{"format_version":1,"format_version":1}' if i.filename==p.MANIFEST_NAME else d) for i,d in rows])
    with pytest.raises(p.PackageError):p.inspect_package(archive)


def test_limits_checked_before_extract(tmp_path,monkeypatch):
    _,archive,_=build(tmp_path)
    monkeypatch.setattr(p,'MAX_FILES',1)
    with pytest.raises(p.PackageError,match='PACKAGE_LIMIT'):p.inspect_package(archive)
    monkeypatch.setattr(p,'MAX_FILES',10000);monkeypatch.setattr(p,'MAX_FILE_BYTES',10)
    with pytest.raises(p.PackageError,match='PACKAGE_LIMIT'):p.inspect_package(archive)


def test_zip_bomb_ratio_rejected(tmp_path):
    _,archive,_=build(tmp_path)
    info=zipfile.ZipInfo('scripts/huge.txt');info.compress_type=zipfile.ZIP_DEFLATED
    rewrite(archive,lambda rows:rows+[(info,b'0'*1000000)])
    with pytest.raises(p.PackageError,match='PACKAGE_LIMIT'):p.inspect_package(archive)


def test_slot_tampering_extras_and_links_rejected(tmp_path):
    _,archive,result=build(tmp_path);root=tmp_path/'install';approve(root,result);slot=Path(p.register_package(root,archive,'release-a')['slot_path'])
    extra=slot/'scripts/extra.py';extra.write_text('pass')
    with pytest.raises(p.PackageError,match='SLOT_MODIFIED'):p.verify_registered_release(root,'release-a')
    extra.unlink();file=slot/'VERSION';original=file.read_bytes();file.write_text('tampered')
    with pytest.raises(p.PackageError,match='SLOT_MODIFIED'):p.verify_registered_release(root,'release-a')
    file.write_bytes(original);extra.symlink_to(file)
    with pytest.raises(p.PackageError,match='SLOT_MODIFIED'):p.verify_registered_release(root,'release-a')


def test_environment_mismatch_refuses_without_install(tmp_path,monkeypatch):
    _,archive,result=build(tmp_path);root=tmp_path/'install';approve(root,result)
    monkeypatch.setattr(p.platform,'python_version',lambda:'0.0.0')
    with pytest.raises(p.PackageError,match='ENVIRONMENT_MISMATCH'):p.register_package(root,archive,'release-a')
    assert not (root/'releases/release-a').exists()


def test_build_deterministic_and_refuses_source_symlink_version_drift(tmp_path):
    source,archive,result=build(tmp_path)
    second=p.build_package(source,tmp_path/'second.zip',release_id='release-a',application_version='1.0.0',schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})
    assert second==result
    (source/'VERSION').write_text('2.0.0')
    with pytest.raises(p.PackageError,match='VERSION_MISMATCH'):p.build_package(source,tmp_path/'bad.zip',release_id='release-a',application_version='1.0.0',schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})
    (source/'scripts/link.py').symlink_to(source/'VERSION')
    with pytest.raises(p.PackageError,match='SYMLINK_PATH'):p.build_package(source,tmp_path/'bad.zip',release_id='release-a',application_version='1.0.0',schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})


def test_unknown_irreversible_migration_declaration_never_executes(tmp_path):
    migration={'registered_id':'unknown-migration','database':'business.sqlite','from_version':0,'to_version':1,'reversible':False}
    _,archive,result=build(tmp_path,migrations=[migration]);assert p.inspect_package(archive)['manifest']['migrations']==[migration]
    root=tmp_path/'install';approve(root,result);p.register_package(root,archive,'release-a')
    assert not (root/'business.sqlite').exists()


def test_extra_zip_metadata_and_empty_slot_directory_rejected(tmp_path):
    _,archive,result=build(tmp_path);root=tmp_path/'install';approve(root,result);slot=Path(p.register_package(root,archive,'release-a')['slot_path'])
    (slot/'unlisted-empty').mkdir()
    with pytest.raises(p.PackageError,match='SLOT_MODIFIED'):p.verify_registered_release(root,'release-a')
    with zipfile.ZipFile(archive,'a') as z:z.comment=b'unregistered archive metadata'
    with pytest.raises(p.PackageError,match='UNSAFE_ZIP_ENTRY'):p.inspect_package(archive)


def test_builder_secret_path_and_hardlink_rejected(tmp_path):
    source,_,_=build(tmp_path)
    kwargs=dict(release_id='release-a',application_version='1.0.0',schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})
    (source/'config/auth_tokens.json').write_text('{"fixture":"not-a-real-token"}')
    with pytest.raises(p.PackageError,match='UNKNOWN_PACKAGE_PATH'):p.build_package(source,tmp_path/'secret.zip',**kwargs)
    (source/'config/auth_tokens.json').unlink()
    import os
    os.link(source/'VERSION',source/'scripts/hardlink')
    with pytest.raises(p.PackageError,match='PACKAGE_LIMIT'):p.build_package(source,tmp_path/'link.zip',**kwargs)


def test_declared_sizes_and_total_budget_are_enforced(tmp_path,monkeypatch):
    _,archive,_=build(tmp_path)
    change_manifest(archive,lambda m:m['file_manifest'][0].update(size=16*1024*1024+1))
    with pytest.raises(p.PackageError,match='PACKAGE_LIMIT'):p.inspect_package(archive)
    monkeypatch.setattr(p,'MAX_TOTAL_BYTES',16)
    with pytest.raises(p.PackageError):p.inspect_package(archive)


def test_actual_checkout_complete_runtime_package_build_and_inspect(tmp_path):
    root=Path(__file__).resolve().parents[1]
    version=(root/'VERSION').read_text().strip()
    result=p.build_package(root,tmp_path/'checkout.zip',release_id='synthetic-checkout-build',application_version=version,schema_contract=schema(),config_contract={'format_version':1,'required_keys':[],'forbidden_keys':[]})
    inspected=p.inspect_package(tmp_path/'checkout.zip');assert inspected==result
    names={r['path'] for r in result['manifest']['file_manifest']}
    assert 'apps/api/main.py' in names and 'services/worker/main.py' in names
    assert any(n.startswith('apps/web/dist/assets/') for n in names)
    assert not any(n.startswith(('var/','.venv/','node_modules/','docs/')) for n in names)
