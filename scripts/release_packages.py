"""Closed-schema application ZIPs. Integrity inspection never confers execution approval.

No package code is imported, dependencies installed, or migrations executed here.
Only the controller-owned pre-existing catalog authorizes registration.
"""
from __future__ import annotations
import hashlib
import importlib.metadata
import io
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import stat
import tempfile
import unicodedata
import zipfile
from html.parser import HTMLParser

FORMAT_VERSION = 1
CONTROLLER_VERSION = '1'
MAX_FILES = 10000
MAX_FILE_BYTES = 16 * 1024 * 1024
MAX_TOTAL_BYTES = 128 * 1024 * 1024
MAX_ARCHIVE_BYTES = 128 * 1024 * 1024
MAX_RATIO = 200
DATABASES = {'business.sqlite', 'research_catalog.sqlite', 'ledger_shadow.sqlite', 'artifact_publication.sqlite'}
LOCK_PATHS = ('requirements.lock', 'apps/web/pnpm-lock.yaml')
MANIFEST_NAME = 'release-manifest.json'
ROOT_FILES = {'apps/__init__.py','VERSION','RELEASE.json','requirements.txt','requirements.lock','README.md','AGENTS.md','PRD.md','Plan.md','.env.example'}
TREE_ROOTS = ('apps/api','apps/web/src','apps/web/dist','services','packages','scripts','config')
WEB_FILES = {'apps/web/package.json','apps/web/pnpm-lock.yaml','apps/web/index.html','apps/web/tsconfig.json','apps/web/tsconfig.app.json','apps/web/tsconfig.node.json','apps/web/vite.config.ts'}
REQUIRED = {'VERSION','RELEASE.json','requirements.txt','requirements.lock','apps/api/main.py','services/worker/main.py','scripts/manage.py','apps/web/dist/index.html','apps/web/package.json','apps/web/pnpm-lock.yaml','config/research_sources.yaml','config/research_queries.yaml'}
MANIFEST_KEYS = {'format_version','release_id','application_version','source_identity_sha256','file_manifest','dependency_locks','environment_contract','frontend_entry','schema_contract','config_contract','migrations','compatible_controller_versions'}


class PackageError(ValueError):
    def __init__(self, code, message):
        self.code = code
        super().__init__(f'{code}: {message}')


def fail(code, message):
    raise PackageError(code, message)


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')


def _json(raw):
    def pairs(entries):
        result = {}
        for key, value in entries:
            if key in result: fail('DUPLICATE_JSON_KEY', '重复 JSON 字段')
            result[key] = value
        return result
    try: return json.loads(raw, object_pairs_hook=pairs, parse_constant=lambda _: fail('INVALID_JSON', '非有限数值'))
    except (ValueError, UnicodeError) as exc:
        if isinstance(exc, PackageError): raise
        fail('INVALID_JSON', 'JSON 不可解析')


def _keys(value, keys):
    if not isinstance(value, dict) or set(value) != set(keys): fail('MANIFEST_SCHEMA', '字段缺失或存在未知字段')


def _sha(value):
    if not isinstance(value, str) or not re.fullmatch('[0-9a-f]{64}', value): fail('MANIFEST_SCHEMA', '摘要格式错误')


def _id(value):
    if not isinstance(value, str) or not re.fullmatch('[A-Za-z0-9][A-Za-z0-9._-]{0,79}', value) or value.endswith('.'): fail('INVALID_RELEASE_ID', '版本标识不可用')
    return value


def _path(name):
    if not isinstance(name,str) or not name or len(name)>240 or '\\' in name or '\x00' in name or name != unicodedata.normalize('NFC',name): fail('UNSAFE_PATH','非规范路径')
    parts=name.split('/')
    for part in parts:
        if part in {'','.','..'} or part[-1:] in {' ','.'} or ':' in part or any(ord(c)<32 for c in part) or re.match(r'(?i)^(CON|PRN|AUX|NUL|COM[0-9]|LPT[0-9])(?:\.|$)',part): fail('UNSAFE_PATH','跨平台不安全路径')
    if str(PurePosixPath(name)) != name or PurePosixPath(name).is_absolute(): fail('UNSAFE_PATH','绝对或非规范路径')
    return name


def _allowed(name):
    if any(part.startswith('.') for part in name.split('/')) and name != '.env.example': return False
    if any(part.lower() in {'auth_tokens.json','credentials.json','secrets.json'} for part in name.split('/')) or name.lower().endswith(('.pem','.key','.sqlite','.sqlite3','.db','.parquet')): return False
    return name in ROOT_FILES or name in WEB_FILES or any(name.startswith(prefix+'/') for prefix in TREE_ROOTS)


def _no_symlinks(path):
    path=Path(path).absolute()
    for p in (path,*path.parents):
        if p.is_symlink(): fail('SYMLINK_PATH','路径包含符号链接')
    return path


def _locked(raw):
    try: lines=raw.decode('utf-8').splitlines()
    except UnicodeError: fail('LOCK_INVALID','依赖锁不是 UTF-8')
    dependencies={}
    for line in lines:
        if not line.strip() or line.lstrip().startswith('#'): continue
        match=re.fullmatch(r'([A-Za-z0-9][A-Za-z0-9._-]*)==([A-Za-z0-9][A-Za-z0-9.!+_-]*)',line.strip())
        if not match: fail('LOCK_INVALID','仅接受精确锁定依赖版本')
        key=re.sub(r'[-_.]+','-',match[1]).lower()
        if key in dependencies: fail('LOCK_INVALID','重复依赖')
        dependencies[key]=match[2]
    if not dependencies: fail('LOCK_INVALID','空依赖锁')
    return dict(sorted(dependencies.items()))


def environment_contract(lock_bytes):
    locked=_locked(lock_bytes)
    for name, version in locked.items():
        try: actual=importlib.metadata.version(name)
        except importlib.metadata.PackageNotFoundError: fail('ENVIRONMENT_MISMATCH','缺少锁定依赖 '+name)
        if actual != version: fail('ENVIRONMENT_MISMATCH','锁定依赖版本不匹配 '+name)
    value={'python':platform.python_version(),'platform':platform.system(),'machine':platform.machine(),'locked_dependencies':locked}
    return {**value,'dependency_fingerprint':digest(canonical(value))}


def _manifest(value):
    _keys(value,MANIFEST_KEYS)
    if value['format_version'] != 1 or isinstance(value['format_version'],bool): fail('MANIFEST_SCHEMA','未知清单版本')
    _id(value['release_id']);_id(value['application_version']);_sha(value['source_identity_sha256'])
    files=value['file_manifest']
    if not isinstance(files,list) or not 1<=len(files)<=MAX_FILES: fail('PACKAGE_LIMIT','文件数量超限')
    names=set();folded=set();total=0
    for row in files:
        _keys(row,{'path','size','sha256'});name=_path(row['path']);_sha(row['sha256'])
        if not _allowed(name) or name==MANIFEST_NAME: fail('UNKNOWN_PACKAGE_PATH','清单含非应用路径')
        if name in names or name.casefold() in folded: fail('PATH_COLLISION','重复或大小写冲突')
        if type(row['size']) is not int or not 0<=row['size']<=MAX_FILE_BYTES: fail('PACKAGE_LIMIT','文件大小超限')
        names.add(name);folded.add(name.casefold());total+=row['size']
    if total>MAX_TOTAL_BYTES or not REQUIRED<=names: fail('INCOMPLETE_PACKAGE','缺少完整应用必需文件或总大小超限')
    if files != sorted(files,key=lambda r:r['path']): fail('MANIFEST_SCHEMA','清单须按路径排序')
    if value['source_identity_sha256'] != digest(canonical(files)): fail('SOURCE_DIGEST_MISMATCH','源文件清单摘要不符')
    locks=value['dependency_locks']
    if not isinstance(locks,list) or len(locks)!=len(LOCK_PATHS): fail('LOCK_INVALID','依赖锁缺失')
    expected={r['path']:r['sha256'] for r in files}
    for lock in locks:
        _keys(lock,{'path','sha256'})
        if not isinstance(lock['path'],str) or lock['path'] not in LOCK_PATHS or lock['sha256']!=expected[lock['path']]: fail('LOCK_INVALID','依赖锁摘要不符')
    if {r['path'] for r in locks}!=set(LOCK_PATHS): fail('LOCK_INVALID','重复依赖锁')
    env=value['environment_contract'];_keys(env,{'python','platform','machine','locked_dependencies','dependency_fingerprint'})
    if any(not isinstance(env[k],str) or not env[k] for k in ('python','platform','machine')) or not isinstance(env['locked_dependencies'],dict): fail('MANIFEST_SCHEMA','环境字段错误')
    _sha(env['dependency_fingerprint'])
    if env['dependency_fingerprint']!=digest(canonical({k:v for k,v in env.items() if k!='dependency_fingerprint'})): fail('ENVIRONMENT_MISMATCH','环境摘要错误')
    if value['frontend_entry']!='apps/web/dist/index.html': fail('MANIFEST_SCHEMA','前端入口错误')
    schemas=value['schema_contract']
    if not isinstance(schemas,list) or len(schemas)!=len(DATABASES): fail('MANIFEST_SCHEMA','数据库契约不完整')
    seen=set()
    for row in schemas:
        _keys(row,{'database','version_basis','read_versions','write_version'})
        if not isinstance(row['database'],str) or row['database'] not in DATABASES or row['database'] in seen or row['version_basis']!='SQLITE_PRAGMA_USER_VERSION': fail('MANIFEST_SCHEMA','数据库版本口径错误')
        reads=row['read_versions']
        if not isinstance(reads,list) or not reads or any(type(v)is not int or v<0 for v in reads) or len(set(reads))!=len(reads) or type(row['write_version'])is not int or row['write_version'] not in reads: fail('MANIFEST_SCHEMA','数据库读写版本错误')
        seen.add(row['database'])
    config=value['config_contract'];_keys(config,{'format_version','required_keys','forbidden_keys'})
    if type(config['format_version'])is not int or config['format_version']!=1: fail('MANIFEST_SCHEMA','配置版本错误')
    for key in ('required_keys','forbidden_keys'):
        if not isinstance(config[key],list) or any(not isinstance(k,str) or not re.fullmatch('[A-Za-z][A-Za-z0-9_]{0,99}',k) for k in config[key]) or len(set(config[key]))!=len(config[key]): fail('MANIFEST_SCHEMA','配置键错误')
    if set(config['required_keys'])&set(config['forbidden_keys']): fail('MANIFEST_SCHEMA','配置要求冲突')
    if not isinstance(value['migrations'],list): fail('MANIFEST_SCHEMA','迁移清单错误')
    migration_ids=set()
    for row in value['migrations']:
        _keys(row,{'registered_id','database','from_version','to_version','reversible'});_id(row['registered_id'])
        if row['registered_id'] in migration_ids or not isinstance(row['database'],str) or row['database'] not in DATABASES or type(row['reversible'])is not bool or any(type(row[k])is not int or row[k]<0 for k in ('from_version','to_version')) or row['from_version']==row['to_version']: fail('MANIFEST_SCHEMA','迁移声明错误')
        migration_ids.add(row['registered_id'])
    if value['compatible_controller_versions'] != [CONTROLLER_VERSION]: fail('CONTROLLER_INCOMPATIBLE','控制器兼容范围不支持')
    return value


class _Frontend(HTMLParser):
    def __init__(self): super().__init__();self.refs=[]
    def handle_starttag(self,tag,attrs):
        data=dict(attrs)
        if tag=='script' and data.get('src'): self.refs.append(data['src'])
        if tag=='link' and data.get('rel')=='stylesheet' and data.get('href'): self.refs.append(data['href'])


def _content(manifest,files):
    try: version=files['VERSION'].decode().strip();release=_json(files['RELEASE.json']);frontend=files[manifest['frontend_entry']].decode('utf-8')
    except UnicodeError: fail('INVALID_TEXT','版本或前端入口不可读')
    if not isinstance(release,dict) or version!=manifest['application_version'] or release.get('version')!=version: fail('VERSION_MISMATCH','VERSION、RELEASE 与清单版本不一致')
    if _locked(files['requirements.lock'])!=manifest['environment_contract']['locked_dependencies']: fail('LOCK_INVALID','环境依赖与锁不一致')
    parser=_Frontend();parser.feed(frontend)
    if not parser.refs or not any(ref.endswith('.js') for ref in parser.refs): fail('INCOMPLETE_FRONTEND','没有已构建前端脚本')
    for ref in parser.refs:
        if ref.startswith('//') or '://' in ref or '?' in ref or '#' in ref: fail('INCOMPLETE_FRONTEND','不支持外部前端依赖')
        name='apps/web/dist/'+ref.lstrip('/')
        _path(name)
        if name not in files: fail('INCOMPLETE_FRONTEND','缺少入口引用资源')


def _archive_bytes(path):
    path=_no_symlinks(path)
    if not path.is_file() or path.stat().st_size>MAX_ARCHIVE_BYTES: fail('PACKAGE_LIMIT','包不存在或过大')
    with path.open('rb') as stream: raw=stream.read(MAX_ARCHIVE_BYTES+1)
    if len(raw)>MAX_ARCHIVE_BYTES: fail('PACKAGE_LIMIT','包大小超限')
    return raw


def _inspect(raw):
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            if archive.comment: fail('UNSAFE_ZIP_ENTRY','不支持额外 ZIP 注释')
            infos=archive.infolist()
            if not 1<len(infos)<=MAX_FILES+1: fail('PACKAGE_LIMIT','文件数量超限')
            names=set();folded=set();total=0
            for entry in infos:
                name=_path(entry.filename);mode=entry.external_attr>>16
                if entry.extra or entry.comment: fail('UNSAFE_ZIP_ENTRY','不支持未知 ZIP 扩展或注释')
                if name in names or name.casefold() in folded: fail('PATH_COLLISION','重复或大小写冲突')
                if entry.is_dir() or stat.S_IFMT(mode) not in {0,stat.S_IFREG} or entry.flag_bits&1: fail('UNSAFE_ZIP_ENTRY','目录、链接、特殊文件或加密条目不支持')
                if entry.compress_type not in {zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED}: fail('UNSAFE_ZIP_ENTRY','压缩方法不支持')
                if entry.file_size>MAX_FILE_BYTES or entry.file_size/max(entry.compress_size,1)>MAX_RATIO: fail('PACKAGE_LIMIT','大小或压缩比超限')
                total+=entry.file_size;names.add(name);folded.add(name.casefold())
            if total>MAX_TOTAL_BYTES or MANIFEST_NAME not in names: fail('INCOMPLETE_PACKAGE','清单缺失或大小超限')
            manifest_raw=archive.read(MANIFEST_NAME);manifest=_manifest(_json(manifest_raw));expected={r['path']:r for r in manifest['file_manifest']}
            if names!=set(expected)|{MANIFEST_NAME}: fail('FILE_SET_MISMATCH','额外或缺失文件')
            files={}
            for name,row in expected.items():
                data=archive.read(name)
                if len(data)!=row['size'] or digest(data)!=row['sha256']: fail('FILE_DIGEST_MISMATCH','文件长度或摘要不符')
                files[name]=data
            _content(manifest,files)
            return {'archive_sha256':digest(raw),'manifest_sha256':digest(manifest_raw),'source_identity_sha256':manifest['source_identity_sha256'],'manifest':manifest,'trusted':False},files,manifest_raw
    except (zipfile.BadZipFile,RuntimeError,EOFError) as exc: fail('INVALID_ZIP','ZIP 损坏或不可读')


def inspect_package(archive_path):
    return _inspect(_archive_bytes(archive_path))[0]


def build_package(source_root,archive_path,*,release_id,application_version,schema_contract,config_contract,migrations=None,web_dist_root=None):
    source=_no_symlinks(source_root);target=_no_symlinks(archive_path)
    if target.exists(): fail('OUTPUT_EXISTS','不覆盖已有包')
    explicit_web=_no_symlinks(web_dist_root) if web_dist_root is not None else None
    if explicit_web is not None and (not explicit_web.is_absolute() or not (explicit_web/'index.html').is_file()):
        fail('INVALID_WEB_BUILD','显式前端构建目录缺少入口；不能回退旧dist')
    files={}
    total=0
    def load(path,name):
        nonlocal total
        size=path.stat().st_size
        if not path.is_file() or path.stat().st_nlink != 1 or size>MAX_FILE_BYTES or total+size>MAX_TOTAL_BYTES or len(files)>=MAX_FILES: fail('PACKAGE_LIMIT','构建文件不是独立普通文件或超过预算')
        with path.open('rb') as stream: data=stream.read(MAX_FILE_BYTES+1)
        if len(data)!=size: fail('SOURCE_CHANGED','构建读取期间源文件变化')
        total+=len(data);files[name]=data
    for name in sorted(ROOT_FILES|WEB_FILES):
        path=source/name
        _no_symlinks(path)
        if path.exists():
            if not path.is_file(): fail('UNSAFE_PATH','文件路径不是普通文件')
            load(path,name)
    for prefix in TREE_ROOTS:
        tree=explicit_web if prefix=='apps/web/dist' and explicit_web is not None else source/prefix
        if not tree.exists(): continue
        _no_symlinks(tree)
        for directory,subdirs,filenames in os.walk(tree,followlinks=False):
            for child in subdirs+filenames:
                if (Path(directory)/child).is_symlink(): fail('SYMLINK_PATH','构建输入含符号链接')
            subdirs[:]=[d for d in subdirs if d not in {'__pycache__','node_modules','.git','.pytest_cache'}]
            for filename in filenames:
                if filename.endswith(('.pyc','.pyo','.tsbuildinfo')): continue
                path=Path(directory)/filename
                name=(prefix+'/'+path.relative_to(tree).as_posix()) if prefix=='apps/web/dist' and explicit_web is not None else path.relative_to(source).as_posix()
                _path(name)
                if not path.is_file() or path.stat().st_size>MAX_FILE_BYTES: fail('PACKAGE_LIMIT','输入文件过大或非普通文件')
                load(path,name)
    if not REQUIRED<=set(files): fail('INCOMPLETE_PACKAGE','构建目录缺少完整应用文件')
    rows=[{'path':name,'size':len(data),'sha256':digest(data)} for name,data in sorted(files.items())]
    manifest={'format_version':1,'release_id':release_id,'application_version':application_version,'source_identity_sha256':digest(canonical(rows)),
        'file_manifest':rows,'dependency_locks':[{'path':name,'sha256':digest(files[name])} for name in LOCK_PATHS],
        'environment_contract':environment_contract(files['requirements.lock']),'frontend_entry':'apps/web/dist/index.html',
        'schema_contract':schema_contract,'config_contract':config_contract,'migrations':migrations or [],'compatible_controller_versions':[CONTROLLER_VERSION]}
    _manifest(manifest);_content(manifest,files)
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',compression=zipfile.ZIP_DEFLATED,compresslevel=6) as archive:
        for name,data in sorted({**files,MANIFEST_NAME:canonical(manifest)}.items()):
            info=zipfile.ZipInfo(name,date_time=(1980,1,1,0,0,0));info.create_system=3;info.external_attr=(stat.S_IFREG|0o644)<<16;info.compress_type=zipfile.ZIP_DEFLATED
            archive.writestr(info,data)
    raw=buffer.getvalue();result,_,_=_inspect(raw)
    target.parent.mkdir(parents=True,exist_ok=True)
    with target.open('xb') as stream: stream.write(raw);stream.flush();os.fsync(stream.fileno())
    return result


def _approval(root,release_id,inspection):
    path=_no_symlinks(root/'controller'/'approved-builds.json')
    if not path.is_file(): fail('BUILD_NOT_APPROVED','缺少控制器批准目录')
    if path.stat().st_size>1024*1024: fail('CATALOG_INVALID','批准目录过大')
    catalog=_json(path.read_bytes());_keys(catalog,{'format_version','entries'})
    if catalog['format_version']!=1 or not isinstance(catalog['entries'],dict): fail('CATALOG_INVALID','批准目录格式错误')
    row=catalog['entries'].get(release_id)
    if row is None: fail('BUILD_NOT_APPROVED','版本不在既存批准目录')
    _keys(row,{'approved','application_version','archive_sha256','manifest_sha256','source_identity_sha256','approval_provenance_ref'})
    if row['approved'] is not True or not isinstance(row['approval_provenance_ref'],str) or not row['approval_provenance_ref'].strip(): fail('BUILD_NOT_APPROVED','缺少内部批准证据')
    for key in ('archive_sha256','manifest_sha256','source_identity_sha256'):
        _sha(row[key])
        if row[key]!=inspection[key]: fail('APPROVAL_DIGEST_MISMATCH','包不匹配批准构建')
    if inspection['manifest']['release_id']!=release_id or row['application_version']!=inspection['manifest']['application_version']: fail('APPROVAL_DIGEST_MISMATCH','批准版本不匹配')
    return row


def _verify_slot(slot,inspection,files,manifest_raw):
    _no_symlinks(slot)
    actual={}
    expected_dirs={str(parent) for name in files for parent in PurePosixPath(name).parents if str(parent)!='.'}
    for directory,dirs,names in os.walk(slot,followlinks=False):
        for name in dirs:
            if (Path(directory)/name).relative_to(slot).as_posix() not in expected_dirs: fail('SLOT_MODIFIED','版本槽出现额外目录')
        for name in dirs+names:
            path=Path(directory)/name
            if path.is_symlink(): fail('SLOT_MODIFIED','版本槽包含符号链接')
        for name in names:
            path=Path(directory)/name
            if not path.is_file() or path.stat().st_nlink != 1 or path.stat().st_size>MAX_FILE_BYTES: fail('SLOT_MODIFIED','版本槽文件异常')
            actual[path.relative_to(slot).as_posix()]=path.read_bytes()
    if actual!={**files,MANIFEST_NAME:manifest_raw}: fail('SLOT_MODIFIED','版本槽与批准包不一致')


def verify_registered_release(install_root,release_id):
    root=_no_symlinks(install_root);_id(release_id)
    inspection,files,manifest_raw=_inspect(_archive_bytes(root/'packages'/f'{release_id}.zip'))
    _approval(root,release_id,inspection)
    slot=root/'releases'/release_id
    if not slot.is_dir(): fail('RELEASE_NOT_REGISTERED','版本槽不存在')
    _verify_slot(slot,inspection,files,manifest_raw)
    env=environment_contract(files['requirements.lock'])
    if env!=inspection['manifest']['environment_contract']: fail('ENVIRONMENT_MISMATCH','当前解释器环境与批准包不一致')
    return {**inspection,'trusted':True,'release_id':release_id,'slot_path':str(slot),'environment_fingerprint':env['dependency_fingerprint']}


def register_package(install_root,archive_path,release_id):
    root=_no_symlinks(install_root);_id(release_id)
    inspection,files,manifest_raw=_inspect(_archive_bytes(archive_path));_approval(root,release_id,inspection)
    if environment_contract(files['requirements.lock'])!=inspection['manifest']['environment_contract']: fail('ENVIRONMENT_MISMATCH','预置环境不匹配，禁止自动安装依赖')
    releases=_no_symlinks(root/'releases');packages=_no_symlinks(root/'packages');releases.mkdir(parents=True,exist_ok=True);packages.mkdir(parents=True,exist_ok=True)
    lock=_no_symlinks(root/'controller'/'package-registration.lock')
    try: fd=os.open(lock,os.O_CREAT|os.O_EXCL|os.O_WRONLY,0o600)
    except FileExistsError: fail('REGISTRATION_BUSY','另一个登记或未恢复登记锁存在')
    stage=None
    try:
        os.close(fd)
        slot=releases/release_id
        if slot.exists(): return verify_registered_release(root,release_id)
        stage=Path(tempfile.mkdtemp(prefix='.staging-',dir=releases))
        for name,data in {**files,MANIFEST_NAME:manifest_raw}.items():
            path=stage/name;path.parent.mkdir(parents=True,exist_ok=True)
            with path.open('xb') as stream: stream.write(data);stream.flush();os.fsync(stream.fileno())
        _verify_slot(stage,inspection,files,manifest_raw)
        raw=_archive_bytes(archive_path)
        if digest(raw)!=inspection['archive_sha256']: fail('PACKAGE_CHANGED','校验后原包已变化')
        saved=_no_symlinks(packages/f'{release_id}.zip')
        if saved.exists():
            if digest(_archive_bytes(saved))!=inspection['archive_sha256']: fail('PACKAGE_CHANGED','已保存包不匹配')
        else:
            with saved.open('xb') as stream: stream.write(raw);stream.flush();os.fsync(stream.fileno())
        _approval(root,release_id,inspection)
        os.rename(stage,slot);stage=None
        return verify_registered_release(root,release_id)
    finally:
        if stage is not None: shutil.rmtree(stage)
        lock.unlink(missing_ok=True)
