"""Durable artifact publication, separate from domain database transactions."""
from __future__ import annotations
import hashlib
import json
import os
import shutil
import sqlite3
from pathlib import Path
from typing import Callable

from fastapi import HTTPException
from .core import after_commit, database, now, uid

JOURNAL = 'artifact_publication.sqlite'
ARTIFACT_SCAN_LIMIT = 10000
OWNERS: dict[str, Callable] = {}


def fail(code, message):
    raise HTTPException(409, {'code': code, 'message': message})


def register_owner(kind, resolver):
    OWNERS[kind] = resolver


def init_artifacts(var_dir):
    with database(var_dir, JOURNAL) as conn:
        conn.execute('CREATE TABLE IF NOT EXISTS artifact_schema(version INTEGER PRIMARY KEY)')
        versions = [r[0] for r in conn.execute('SELECT version FROM artifact_schema')]
        if versions and versions != [1]:
            raise ValueError('unsupported artifact journal schema')
        conn.execute('INSERT OR IGNORE INTO artifact_schema VALUES(1)')
        conn.execute('''CREATE TABLE IF NOT EXISTS artifact_publications(
            id TEXT PRIMARY KEY,owner_kind TEXT NOT NULL,owner_id TEXT NOT NULL,task_id TEXT NOT NULL,
            state TEXT NOT NULL CHECK(state IN ('STAGING','VERIFIED','PUBLISHED','QUARANTINED')),
            created_at TEXT NOT NULL,updated_at TEXT NOT NULL,manifest TEXT,manifest_sha256 TEXT,reason TEXT)''')
        conn.execute('CREATE TABLE IF NOT EXISTS artifact_recovery_cursor(id INTEGER PRIMARY KEY CHECK(id=1),cursor TEXT)')
        conn.execute('''CREATE TABLE IF NOT EXISTS artifact_events(
            seq INTEGER PRIMARY KEY AUTOINCREMENT,publication_id TEXT NOT NULL,at TEXT NOT NULL,state TEXT NOT NULL,reason TEXT)''')


def _path(root, relative):
    if not isinstance(relative, str) or not relative or '\\' in relative or ':' in relative or any(p in ('', '.', '..') for p in relative.split('/')):
        fail('ARTIFACT_PATH_INVALID', '产物相对路径无效')
    path = root / relative
    if not path.resolve().is_relative_to(root.resolve()) or path.is_symlink():
        fail('ARTIFACT_PATH_INVALID', '产物路径超出允许范围')
    return path


def _bytes(obj):
    return json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode()


def _sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _records_read(var_dir, query, parameters=()):
    path = Path(var_dir).resolve() / JOURNAL
    if not path.is_file(): return []
    try:
        with sqlite3.connect(path.as_uri() + '?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            return [dict(row) for row in conn.execute(query, parameters)]
    except sqlite3.Error:
        fail('ARTIFACT_JOURNAL_INVALID', '产物发布记录不可读')


def _record(var_dir, identifier):
    rows = _records_read(var_dir, 'SELECT * FROM artifact_publications WHERE id=?', (identifier,))
    if not rows:
        fail('ARTIFACT_PUBLICATION_MISSING', '产物发布记录不存在')
    return rows[0]


def verify_registered_path(var_dir, relative, checksum):
    # Content-addressed model identity stays stable across experiment attempts.
    # Publication authority comes from actual domain records, never directory scans.
    business = Path(var_dir).resolve() / 'business.sqlite'
    failed = None
    if business.is_file():
        try:
            with sqlite3.connect(business.as_uri() + '?mode=ro', uri=True) as conn:
                for (payload,) in conn.execute("SELECT metadata FROM model_experiments WHERE status='COMPLETED'"):
                    obj = json.loads(payload)
                    artifact = obj.get('artifact') or {}
                    if artifact.get('path') != relative or artifact.get('sha256') != checksum: continue
                    job = conn.execute('SELECT status FROM jobs WHERE id=?', (obj.get('job_id'),)).fetchone()
                    if not job or job[0] != 'SUCCEEDED': continue
                    pending_guard(obj)
                    if obj.get('publication_ref'):
                        try:
                            verify_publication(var_dir, obj['publication_ref'])
                            return True
                        except HTTPException as exc:
                            failed = exc
                    else:
                        return False  # Genuine committed legacy model still gets hash/environment validation.
        except (sqlite3.Error, ValueError, TypeError):
            fail('ARTIFACT_JOURNAL_INVALID', '模型域记录不可核验')
    if failed: raise failed
    fail('ARTIFACT_OWNER_NOT_COMMITTED', '模型没有可核验的已提交域引用')


def _transition(var_dir, identifier, state, reason=None, manifest=None):
    with database(var_dir, JOURNAL) as conn:
        old = conn.execute('SELECT * FROM artifact_publications WHERE id=?', (identifier,)).fetchone()
        if not old:
            raise ValueError('unknown publication')
        allowed = {'STAGING': {'VERIFIED', 'QUARANTINED'}, 'VERIFIED': {'PUBLISHED', 'QUARANTINED'}, 'PUBLISHED': {'PUBLISHED', 'QUARANTINED'}, 'QUARANTINED': {'QUARANTINED'}}
        if state not in allowed.get(old['state'], set()):
            fail('ARTIFACT_QUARANTINED', '已隔离产物不能原位重新发布')
        if manifest is not None:
            if old['manifest'] is not None and old['manifest'] != _bytes(manifest).decode():
                fail('ARTIFACT_MANIFEST_IMMUTABLE', '产物清单禁止覆盖')
            conn.execute('UPDATE artifact_publications SET manifest=?,manifest_sha256=? WHERE id=?',
                         (_bytes(manifest).decode(), hashlib.sha256(_bytes(manifest)).hexdigest(), identifier))
        conn.execute('UPDATE artifact_publications SET state=?,updated_at=?,reason=? WHERE id=?', (state, now(), reason, identifier))
        conn.execute('INSERT INTO artifact_events(publication_id,at,state,reason) VALUES(?,?,?,?)', (identifier, now(), state, reason))


def _owner_state(var_dir, record):
    resolver = OWNERS.get(record['owner_kind'])
    if resolver is None:
        return 'UNKNOWN'
    try:
        result = resolver(var_dir, record)
    except (sqlite3.Error, ValueError, KeyError, TypeError, HTTPException):
        return 'UNKNOWN'
    return result if result in {'COMMITTED', 'ACTIVE', 'ORPHAN', 'UNKNOWN'} else 'UNKNOWN'


def _manifest(var_dir, record):
    if not record.get('manifest'):
        fail('ARTIFACT_MANIFEST_MISSING', '产物清单尚未验证')
    manifest = json.loads(record['manifest'])
    raw = _bytes(manifest)
    if any(manifest.get(key) != record[column] for key, column in [('publication_id','id'),('owner_kind','owner_kind'),('owner_id','owner_id'),('task_id','task_id')]):
        fail('ARTIFACT_MANIFEST_INTEGRITY', '产物清单与登记身份不符')
    if hashlib.sha256(raw).hexdigest() != record['manifest_sha256']:
        fail('ARTIFACT_MANIFEST_INTEGRITY', '产物清单摘要异常')
    path = _path(Path(var_dir), manifest['manifest_path'])
    if not path.is_file() or path.read_bytes() != raw:
        fail('ARTIFACT_MANIFEST_INTEGRITY', '产物清单文件缺失或损坏')
    artifact = _path(Path(var_dir), manifest['path'])
    if not artifact.is_file() or _sha(artifact) != manifest['sha256']:
        fail('ARTIFACT_CONTENT_INTEGRITY', '产物文件缺失或摘要不符')
    return manifest


def _referenced(var_dir, relative, excluding=None):
    with database(var_dir, JOURNAL) as conn:
        records = [dict(x) for x in conn.execute('SELECT * FROM artifact_publications WHERE manifest IS NOT NULL')]
    for record in records:
        if record['id'] == excluding:
            continue
        try:
            manifest = json.loads(record['manifest'])
            if manifest['path'] == relative and _owner_state(var_dir, record) in {'COMMITTED', 'ACTIVE', 'UNKNOWN'}:
                return True
        except (ValueError, KeyError, TypeError):
            return True  # Ambiguous journal evidence must not permit destructive cleanup.
    return False


def _quarantine(var_dir, record, reason, move_final=True):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    root = Path(var_dir)
    destination = _path(root, 'artifact_quarantine/' + record['id'])
    destination.mkdir(parents=True, exist_ok=True)
    staging = _path(root, 'artifact_staging/' + record['id'])
    if staging.exists():
        target = destination / 'staging'
        if not target.exists():
            shutil.move(str(staging), target)
    if move_final and record.get('manifest'):
        try:
            manifest = json.loads(record['manifest'])
            relative = manifest['path']
            if manifest.get('provenance', {}).get('kind') == 'LEGACY_ADOPTION':
                _transition(var_dir, record['id'], 'QUARANTINED', reason)
                return  # Adoption never owns pre-existing legacy bytes.
            _path(root, relative)
        except (ValueError, KeyError, TypeError, HTTPException):
            _transition(var_dir, record['id'], 'QUARANTINED', reason)
            return
        if not _referenced(var_dir, relative, record['id']):
            final = _path(root, manifest['path'])
            if final.is_file() and not (destination / 'orphan.bin').exists():
                os.rename(final, destination / 'orphan.bin')
    _transition(var_dir, record['id'], 'QUARANTINED', reason)


def _install(var_dir, source, relative, identifier):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    root = Path(var_dir)
    target = _path(root, relative)
    target.parent.mkdir(parents=True, exist_ok=True)
    if target.exists():
        if target.read_bytes() == source.read_bytes():
            return
        with database(var_dir, JOURNAL) as conn:
            records = [dict(x) for x in conn.execute('SELECT * FROM artifact_publications WHERE manifest IS NOT NULL')]
        matched = False
        for record in records:
            if record['id'] == identifier: continue
            manifest = json.loads(record['manifest'])
            if manifest['path'] == relative:
                if _owner_state(var_dir, record) != 'ORPHAN' or _referenced(var_dir, relative, record['id']):
                    fail('ARTIFACT_IMMUTABLE_CONFLICT', '已有产物不可覆盖')
                _quarantine(var_dir, record, 'REPLACED_UNCOMMITTED_ATTEMPT')
                matched = True
        if not matched or target.exists():
            fail('ARTIFACT_IMMUTABLE_CONFLICT', '未知来源已有文件不可覆盖')
    # Atomic no-replace installation. Existing published bytes are never truncated.
    try:
        os.link(source, target)
    except FileExistsError:
        if target.read_bytes() != source.read_bytes():
            fail('ARTIFACT_IMMUTABLE_CONFLICT', '并发产物冲突，未覆盖已有文件')


def stage_file(var_dir, owner_kind, owner_id, task_id, writer, validator, final_relative=None, provenance=None):
    init_artifacts(var_dir)
    identifier = uid('pub')
    root = Path(var_dir)
    with database(var_dir, JOURNAL) as conn:
        conn.execute('INSERT INTO artifact_publications VALUES(?,?,?,?,?,?,?,?,?,?)',
                     (identifier, owner_kind, owner_id, task_id, 'STAGING', now(), now(), None, None, None))
        conn.execute('INSERT INTO artifact_events(publication_id,at,state) VALUES(?,?,?)', (identifier, now(), 'STAGING'))
    folder = _path(root, 'artifact_staging/' + identifier)
    folder.mkdir(parents=True)
    temporary = folder / 'payload'
    writer(temporary)
    if not temporary.is_file() or temporary.is_symlink():
        fail('ARTIFACT_STRUCTURE_INVALID', '暂存产物无效')
    validator(temporary)
    with temporary.open('rb') as stream:
        os.fsync(stream.fileno())
    checksum = _sha(temporary)
    relative = final_relative or f'artifact_objects/{identifier}/payload.json'
    manifest_path = f'artifact_manifests/{identifier}.json'
    manifest = {'schema_version': 1, 'publication_id': identifier, 'owner_kind': owner_kind, 'owner_id': owner_id,
                'task_id': task_id, 'path': relative, 'sha256': checksum, 'size_bytes': temporary.stat().st_size,
                'manifest_path': manifest_path, 'structure_verified': True, 'created_at': now(), 'immutable': True}
    if provenance is not None: manifest['provenance'] = provenance
    # Preserve verified intent before any final-path installation for restart diagnostics.
    _transition(var_dir, identifier, 'VERIFIED', manifest=manifest)
    _install(var_dir, temporary, relative, identifier)
    staged_manifest = folder / 'manifest.json'
    staged_manifest.write_bytes(_bytes(manifest))
    with staged_manifest.open('rb') as stream:
        os.fsync(stream.fileno())
    _install(var_dir, staged_manifest, manifest_path, identifier)
    return {'publication_id': identifier, 'path': relative, 'sha256': checksum, 'manifest_path': manifest_path,
            'manifest_sha256': hashlib.sha256(_bytes(manifest)).hexdigest()}


def stage_json(var_dir, owner_kind, owner_id, task_id, content, validator=None, provenance=None):
    if not isinstance(content, dict):
        raise ValueError('artifact JSON must be an object')
    raw = _bytes(content)
    def validate(path):
        def invalid(_): raise ValueError('nonfinite artifact JSON')
        obj = json.loads(path.read_text(), parse_constant=invalid)
        if not isinstance(obj, dict): raise ValueError('artifact JSON must be an object')
        if validator: validator(obj)
    return stage_file(var_dir, owner_kind, owner_id, task_id, lambda p: p.write_bytes(raw), validate, provenance=provenance)


TARGET_KEYS = {'api_response': 'scope'}
DOMAIN_TARGETS = {
    'minute_snapshot': ('business.sqlite','minute_snapshots','data'),
    'operational_metrics_report': ('business.sqlite','operational_metrics_reports','data'),
    'portfolio_object': ('business.sqlite','portfolio_objects','data'),
    'prediction': ('business.sqlite','prediction_batches','data'),
    'dataset': ('business.sqlite', 'datasets', 'metadata'),
    'model': ('business.sqlite', 'model_experiments', 'metadata'),
    'manual_parse': ('research_catalog.sqlite', 'research_version', 'data'),
    'manual_translation': ('research_catalog.sqlite', 'translation_job', 'data'),
    'library_translation_edition': ('research_catalog.sqlite', 'library_translation_editions', 'data'),
    'library_parse_mapping': ('research_catalog.sqlite', 'library_parse_mappings', 'data'),
    'document_parse': ('research_catalog.sqlite', 'document_parse', 'data'),
    'document_translation': ('research_catalog.sqlite', 'document_translation', 'data'),
    'document_asset': ('research_catalog.sqlite', 'document_asset', 'data'),
    'job_result': ('business.sqlite', 'jobs', 'result'),
    'api_response': ('business.sqlite', 'api_idempotency', 'response'),
}


def _canonical_job_dependency(var_dir, job_id):
    path=Path(var_dir).resolve()/'business.sqlite'
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        job=conn.execute('SELECT kind,payload FROM jobs WHERE id=?',(job_id,)).fetchone()
        if not job:return False
        kind,payload=job[0],json.loads(job[1])
        if kind=='model_train':
            row=conn.execute('SELECT metadata FROM model_experiments WHERE id=?',(payload.get('experiment_id'),)).fetchone()
            if not row:return False
            domain=json.loads(row[0])
            if domain.get('job_id')!=job_id:return False
            if domain.get('status')=='INSUFFICIENT_EVIDENCE' and not domain.get('artifact'):return True
            if domain.get('status')!='COMPLETED' or not domain.get('artifact'):return False
        elif kind=='portfolio_simulation':
            row=conn.execute('SELECT o.data FROM portfolio_runs r JOIN portfolio_objects o ON r.report_id=o.id WHERE r.job_id=? AND r.target_id=?',(job_id,payload.get('target_id'))).fetchone()
            if not row:return False
            domain=json.loads(row[0])
        elif kind not in ('document_parse','document_translate','document_download'):return True
    if kind=='document_download':
        path=Path(var_dir).resolve()/'research_catalog.sqlite'
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
            row=conn.execute("SELECT data FROM document_asset WHERE json_extract(data,'$.job_id')=? AND json_extract(data,'$.task_id')=?",(job_id,payload.get('task_id'))).fetchone()
        if not row:return False
        domain=json.loads(row[0])
    if kind in ('document_parse','document_translate'):
        table='document_parse' if kind=='document_parse' else 'document_translation'
        path=Path(var_dir).resolve()/'research_catalog.sqlite'
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
            row=conn.execute(f'SELECT data FROM {table} WHERE job_id=? AND task_id=?',(job_id,payload.get('task_id'))).fetchone()
        if not row:return False
        domain=json.loads(row[0])
    if domain.get('publication_intent') or not domain.get('publication_ref'):return False
    verify_publication(var_dir,domain['publication_ref'])
    return True


def _response_owner(var_dir, record):
    kind = record['owner_kind']
    name, table, column = DOMAIN_TARGETS[kind]
    key = TARGET_KEYS.get(kind, 'id')
    path = Path(var_dir).resolve()/name
    with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as conn:
        row=conn.execute(f'SELECT status,{column} FROM {table} WHERE {key}=?',(record['owner_id'],)).fetchone()
    if not row: return 'ORPHAN'
    value=json.loads(row[1]) if row[1] is not None else None
    if not isinstance(value,dict) or owner_reference(value).get('publication_id')!=record['id']: return 'ORPHAN'
    if kind=='api_response': return 'COMMITTED' if row[0]!=0 else 'UNKNOWN'
    if row[0] not in ('SUCCEEDED','FAILED'): return 'ACTIVE' if row[0] in ('RUNNING','CANCEL_REQUESTED') else 'ORPHAN'
    try:
        if not _canonical_job_dependency(var_dir,record['owner_id']): return 'UNKNOWN'
    except (HTTPException,ValueError,OSError,KeyError,TypeError,sqlite3.Error):return 'UNKNOWN'
    for dependency in _records_read(var_dir, "SELECT * FROM artifact_publications WHERE task_id=? AND owner_kind NOT IN ('job_result','api_response')",(record['owner_id'],)):
        owner=_owner_state(var_dir,dependency)
        if owner=='ORPHAN': continue
        if dependency['state']!='PUBLISHED' or owner!='COMMITTED': return 'UNKNOWN'
        try:_manifest(var_dir,dependency)
        except (HTTPException,ValueError,OSError,KeyError,TypeError):return 'UNKNOWN'
    return 'COMMITTED'


register_owner('api_response', _response_owner)
register_owner('job_result', _response_owner)


def owner_reference(value):
    return value.get('publication_ref') or {'publication_id': value.get('publication_intent')}


def publication_info(var_dir, identifier):
    record = _record(var_dir, identifier)
    manifest = _manifest(var_dir, record)
    return {key:manifest[key] for key in ('publication_id','path','sha256','manifest_path')} | {'manifest_sha256':record['manifest_sha256']}


def pending_guard(value):
    if value.get('publication_intent'):
        fail('ARTIFACT_NOT_PUBLISHED', '产物发布意图尚未完成，禁止读取')


def pending_value(value):
    value = dict(value)
    reference = value.pop('publication_ref')
    value['publication_intent'] = reference['publication_id']
    value.pop('publication_status', None)
    return value


def _activate(var_dir, record, manifest):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    target = DOMAIN_TARGETS.get(record['owner_kind'])
    if not target: return
    name, table, column = target
    key = TARGET_KEYS.get(record['owner_kind'], 'id')
    with database(var_dir, name) as conn:
        row = conn.execute(f'SELECT {column} FROM {table} WHERE {key}=?', (record['owner_id'],)).fetchone()
        if not row: fail('ARTIFACT_OWNER_NOT_COMMITTED', '产物所属对象不存在')
        value = json.loads(row[0])
        if value.get('publication_intent') != record['id']: return
        value.pop('publication_intent')
        value['publication_ref'] = {key: manifest[key] for key in ('publication_id','path','sha256','manifest_path')}
        value['publication_ref']['manifest_sha256'] = record['manifest_sha256']
        if record['owner_kind'] == 'dataset': value['publication_status'] = 'PUBLISHED'
        conn.execute(f'UPDATE {table} SET {column}=? WHERE {key}=? AND {column}=?',
                     (json.dumps(value, ensure_ascii=False), record['owner_id'], row[0]))


def _publish_committed(var_dir, identifier):
    from .workbench_writer import require_owner
    require_owner(var_dir)
    record = _record(var_dir, identifier)
    if _owner_state(var_dir, record) != 'COMMITTED':
        fail('ARTIFACT_OWNER_NOT_COMMITTED', '产物域对象或任务尚未提交，禁止发布')
    manifest = _manifest(var_dir, record)
    if record['state'] != 'PUBLISHED':
        _transition(var_dir, identifier, 'PUBLISHED')
    _activate(var_dir, record, manifest)
    folder = _path(Path(var_dir), 'artifact_staging/' + identifier)
    if folder.exists(): shutil.rmtree(folder)


def bind_after_commit(var_dir, publication_id, db_name='business.sqlite'):
    after_commit(var_dir, lambda: _publish_committed(var_dir, publication_id), name=db_name)


def verify_publication(var_dir, publication_info):
    record = _record(var_dir, publication_info['publication_id'])
    if record['state'] != 'PUBLISHED' or _owner_state(var_dir, record) != 'COMMITTED':
        fail('ARTIFACT_NOT_PUBLISHED', '产物尚未通过已提交发布门禁')
    manifest = _manifest(var_dir, record)
    for key in ('publication_id', 'path', 'sha256', 'manifest_path'):
        if publication_info.get(key) != manifest[key]:
            fail('ARTIFACT_REFERENCE_INTEGRITY', '产物引用与不可变清单不符')
    if publication_info.get('manifest_sha256') != record['manifest_sha256']:
        fail('ARTIFACT_REFERENCE_INTEGRITY', '产物引用清单摘要不符')
    return manifest


def recover_publications(var_dir):
    init_artifacts(var_dir)
    limit = max(1, min(10000, ARTIFACT_SCAN_LIMIT))
    report = {'published': [], 'quarantined': [], 'deferred': [], 'checked': 0, 'scan_limit': limit, 'truncated': False, 'has_more': False, 'next_cursor': None}
    records = []
    # Same order as business job -> catalog publisher. Cross-process SQLite write
    # locks prevent observing an in-flight writer as an uncommitted orphan.
    try:
        with database(var_dir), database(var_dir, 'research_catalog.sqlite'):
            with database(var_dir, JOURNAL) as conn:
                cursor_row = conn.execute('SELECT cursor FROM artifact_recovery_cursor WHERE id=1').fetchone()
                cursor = json.loads(cursor_row[0]) if cursor_row and cursor_row[0] else [-1, '', '']
                if not isinstance(cursor, list) or len(cursor) != 3 or type(cursor[0]) is not int or not all(isinstance(x, str) for x in cursor[1:]):
                    cursor = [-1, '', '']
                records = [dict(x) for x in conn.execute(
                    "SELECT * FROM artifact_publications WHERE state!='QUARANTINED' AND "
                    "(CASE state WHEN 'PUBLISHED' THEN 1 ELSE 0 END,created_at,id)>(?,?,?) "
                    "ORDER BY CASE state WHEN 'PUBLISHED' THEN 1 ELSE 0 END,created_at,id LIMIT ?", (*cursor, limit + 1))]
                report['truncated'] = report['has_more'] = len(records) > limit
                records = records[:limit]
                if report['has_more']:
                    last = records[-1]
                    report['next_cursor'] = [1 if last['state'] == 'PUBLISHED' else 0, last['created_at'], last['id']]
            for record in records:
                report['checked'] += 1
                if record['state'] == 'QUARANTINED': continue
                state = _owner_state(var_dir, record)
                if state in {'ACTIVE', 'UNKNOWN'}:
                    report['deferred'].append(record['id']);continue
                if state == 'COMMITTED':
                    try:
                        _publish_committed(var_dir, record['id'])
                        report['published'].append(record['id'])
                    except (HTTPException, OSError, ValueError, KeyError, TypeError):
                        _quarantine(var_dir, record, 'COMMITTED_INTEGRITY_FAILURE', move_final=False)
                        report['quarantined'].append(record['id'])
                else:
                    _quarantine(var_dir, record, 'UNCOMMITTED_ORPHAN')
                    report['quarantined'].append(record['id'])
            with database(var_dir, JOURNAL) as conn:
                conn.execute('INSERT INTO artifact_recovery_cursor VALUES(1,?) ON CONFLICT(id) DO UPDATE SET cursor=excluded.cursor',
                             (json.dumps(report['next_cursor']) if report['has_more'] else None,))
    except sqlite3.OperationalError:
        report['deferred'].append('BUSY_DATABASE')
    # A canonical artifact may have become PUBLISHED before its domain pointer
    # was activated. job_result owners use independent read-only connections:
    # they cannot see the pointer updates until the scan transaction commits.
    # Recheck only responses already encountered in this bounded scan, once,
    # after that commit. Do not rescan, advance the cursor or weaken ownership.
    pending_responses = [r['id'] for r in records
                         if r['owner_kind'] == 'job_result' and r['id'] in report['deferred']]
    report['dependency_rechecks'] = 0
    if pending_responses and 'BUSY_DATABASE' not in report['deferred']:
        resolved = []
        try:
            with database(var_dir), database(var_dir, 'research_catalog.sqlite'):
                for identifier in pending_responses[:limit]:
                    report['dependency_rechecks'] += 1
                    record = _record(var_dir, identifier)
                    if record['state'] == 'QUARANTINED': continue
                    if _owner_state(var_dir, record) != 'COMMITTED': continue
                    try:
                        _publish_committed(var_dir, identifier)
                        resolved.append(('published', identifier))
                    except (HTTPException, OSError, ValueError, KeyError, TypeError):
                        _quarantine(var_dir, record, 'COMMITTED_INTEGRITY_FAILURE', move_final=False)
                        resolved.append(('quarantined', identifier))
            for outcome, identifier in resolved:
                report[outcome].append(identifier)
                report['deferred'].remove(identifier)
        except sqlite3.OperationalError:
            report['deferred'].append('BUSY_DEPENDENCY_RECHECK')
    return report
