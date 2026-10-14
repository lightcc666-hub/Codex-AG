"""API-owned durable document prefixes, fenced by the current job lease.

Workers submit bounded units over the internal API. They never write catalogue
or checkpoint tables. Completed prefixes are reusable only for identical frozen
inputs; a translation intent is not evidence of a returned provider result.
"""
from __future__ import annotations

import hashlib
import errno
import importlib.metadata
import json
import re
import sqlite3
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .core import database, db, digest, now, storage_coordinator
from .library import CATALOG

router = APIRouter()
MAX_UNITS = 5002
MAX_UNIT_BYTES = 8 * 1024 * 1024
MAX_TOTAL_BYTES = 16 * 1024 * 1024


def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


def _encoded(value):
    try:
        return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    except (ValueError, TypeError, RecursionError):
        fail('DOCUMENT_CHECKPOINT_INVALID', '检查点必须是有限、可编码的JSON对象', 422)


SCHEMA_STATEMENTS = {
    'document_checkpoint_manifests': """CREATE TABLE IF NOT EXISTS document_checkpoint_manifests(
        job_id TEXT PRIMARY KEY,binding TEXT NOT NULL,sha256 TEXT NOT NULL,created_at TEXT NOT NULL)""",
    'document_checkpoints': """CREATE TABLE IF NOT EXISTS document_checkpoints(
        job_id TEXT NOT NULL,unit_index INTEGER NOT NULL,unit_key TEXT NOT NULL,
        payload TEXT NOT NULL,sha256 TEXT NOT NULL,
        PRIMARY KEY(job_id,unit_index),UNIQUE(job_id,unit_key))""",
}
for _table in tuple(SCHEMA_STATEMENTS):
    for _verb in ('UPDATE', 'DELETE'):
        _name = f'{_table}_no_{_verb.lower()}'
        SCHEMA_STATEMENTS[_name] = f"CREATE TRIGGER IF NOT EXISTS {_name} BEFORE {_verb} ON {_table} BEGIN SELECT RAISE(ABORT,'immutable document checkpoint'); END"


def validate_schema(conn):
    """Exact local checkpoint tables/triggers; unrelated catalogue objects allowed."""
    def normalized(sql):
        return re.sub(r'\s+', '', sql.lower().replace('if not exists ', '')).rstrip(';')
    for name, sql in SCHEMA_STATEMENTS.items():
        row = conn.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if row is None and name in ('document_checkpoint_manifests', 'document_checkpoints'):
            fail('DOCUMENT_CHECKPOINT_MIGRATION_REQUIRED', '资料库缺少检查点schema；需要显式版本迁移，禁止worker自行建表', 503)
        if row is None or not row[0] or normalized(row[0]) != normalized(sql):
            fail('DOCUMENT_CHECKPOINT_SCHEMA_INVALID', '检查点表或不可变触发器缺失或不兼容；须显式迁移/核验', 503)
    return {'schema': 'offline-document-checkpoints-v1', 'validated': True}


def apply_schema(conn):
    """No executescript/autocommit: caller owns the migration transaction."""
    for sql in SCHEMA_STATEMENTS.values():
        conn.execute(sql)
    return validate_schema(conn)


def init_db(var_dir):
    with database(var_dir, CATALOG) as conn:
        apply_schema(conn)


class CheckpointLease(BaseModel):
    model_config = ConfigDict(extra='forbid')
    worker_id: str = Field(min_length=1, max_length=120)
    attempt: int = Field(ge=1, strict=True)
    fence: int = Field(ge=1, strict=True)


class CheckpointWrite(CheckpointLease):
    binding_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    unit_key: str = Field(min_length=1, max_length=100)
    data: dict[str, Any]


def _lease(conn, job_id, body):
    from .jobs import validate_lease
    row = validate_lease(conn, job_id, body)
    if row['attempt'] != body.attempt:
        fail('STALE_LEASE', '任务尝试已变化，拒绝旧worker检查点')
    if row['kind'] not in ('document_parse', 'document_translate'):
        fail('DOCUMENT_CHECKPOINT_KIND', '该任务不支持文档检查点')
    if row['cancel_requested'] or row['status'] != 'RUNNING':
        fail('DOCUMENT_CHECKPOINT_CANCELLED', '任务已请求取消；保留检查点，不继续处理')
    return row


def _binding(var_dir, job):
    from . import document_jobs as documents
    task_id = json.loads(job['payload']).get('task_id')
    task = documents.read_catalog(var_dir, 'document_task', task_id)
    if task.get('id') != task_id or task.get('job_id') != job['id'] or task.get('kind') != job['kind']:
        fail('DOCUMENT_CHECKPOINT_BINDING', '文档任务与队列身份不一致')
    version = documents.read_catalog(var_dir, 'research_version', task['version_id'])
    documents.require_rights(version, 'local_parse', *(['translate', 'third_party'] if job['kind'] == 'document_translate' else []))
    documents.source_bytes(var_dir, task['source'])
    if job['kind'] == 'document_translate':
        if digest(task['provider_config']) != task['provider_config_hash']:
            fail('DOCUMENT_CHECKPOINT_BINDING', '供应商配置快照摘要不一致')
        documents.translation_selection(var_dir, task)
    binding = {'format_version': 1, 'job_id': job['id'], 'task_id': task_id, 'kind': job['kind'],
               'task_sha256': digest(task), 'source_sha256': task['source']['sha256'],
               'source_type': task['source']['content_type'], 'version_id': task['version_id'],
               'version_sha256': digest(version),
               'processor_sha256': hashlib.sha256(Path(documents.__file__).read_bytes()).hexdigest(),
               'pypdf_version': importlib.metadata.version('pypdf') if task['source']['content_type'] == 'application/pdf' else None}
    return binding, task


def _manifest(conn, var_dir, job, *, create=False):
    validate_schema(conn)
    binding, task = _binding(var_dir, job)
    row = conn.execute('SELECT * FROM document_checkpoint_manifests WHERE job_id=?', (job['id'],)).fetchone()
    if row is None:
        if conn.execute('SELECT 1 FROM document_checkpoints WHERE job_id=? LIMIT 1', (job['id'],)).fetchone():
            fail('DOCUMENT_CHECKPOINT_INTEGRITY', '存在单元却缺少不可变清单，禁止重建绑定掩盖损坏')
        if not create:
            fail('DOCUMENT_CHECKPOINT_NOT_INITIALIZED', '先读取并核验检查点上下文')
        conn.execute('INSERT INTO document_checkpoint_manifests VALUES(?,?,?,?)', (job['id'], _encoded(binding), digest(binding), now()))
    else:
        try:
            stored = json.loads(row['binding'])
        except (ValueError, TypeError):
            fail('DOCUMENT_CHECKPOINT_INTEGRITY', '检查点绑定损坏，禁止从头重跑掩盖损坏')
        if digest(stored) != row['sha256'] or stored != binding:
            fail('DOCUMENT_CHECKPOINT_STALE', '检查点原文、资料版本、任务配置或处理器已变化；保留旧证据')
    return binding, task


def _unit_index(task, key):
    if task['kind'] == 'document_translate':
        if key not in ('translation:started', 'translation:result'):
            fail('DOCUMENT_CHECKPOINT_UNIT', '翻译仅支持调用意图与已返回结果检查点', 422)
        return 0 if key == 'translation:started' else 1
    if key == 'parse:manifest':
        return 0
    prefix = 'page' if task['source']['content_type'] == 'application/pdf' else 'segment'
    match = re.fullmatch(prefix + r':([1-9][0-9]{0,3})', key)
    if not match:
        fail('DOCUMENT_CHECKPOINT_UNIT', '解析检查点单位与原文类型不符', 422)
    index = int(match[1])
    if index > (task['max_pages'] if prefix == 'page' else 5000):
        fail('DOCUMENT_CHECKPOINT_LIMIT', '解析检查点超出固定任务容量', 422)
    return index


def _validate_unit(task, key, value, entries, var_dir):
    if not isinstance(value, dict) or len(_encoded(value).encode()) > MAX_UNIT_BYTES:
        fail('DOCUMENT_CHECKPOINT_LIMIT', '单检查点数据无效或超限', 422)
    index = _unit_index(task, key)
    if task['kind'] == 'document_translate':
        if key == 'translation:started':
            if set(value) != {'started_at'} or not isinstance(value['started_at'], str) or not 1 <= len(value['started_at']) <= 100:
                fail('DOCUMENT_CHECKPOINT_INVALID', '翻译调用意图必须保留开始时间', 422)
        else:
            unsigned = {k: v for k, v in value.items() if k != 'result_sha256'}
            if (not entries.get('translation:started') or value.get('task_id') != task['id']
                    or value.get('source_sha256') != task['source']['sha256']
                    or value.get('result_sha256') != digest(unsigned)):
                fail('DOCUMENT_CHECKPOINT_INVALID', '翻译结果摘要或固定任务绑定无效', 422)
            from .document_jobs import _validate_translation_result
            try:
                _validate_translation_result({'task_id': task['id']}, value, var_dir)
                if value.get('started_at') != entries['translation:started']['started_at']:
                    raise ValueError('Started intent mismatch')
            except (ValueError, KeyError, TypeError):
                fail('DOCUMENT_CHECKPOINT_INVALID', '翻译已返回结果未通过完整质量与来源绑定核验', 422)
        return index
    if key == 'parse:manifest':
        field = 'page_count' if task['source']['content_type'] == 'application/pdf' else 'segment_count'
        limit = task['max_pages'] if field == 'page_count' else 5000
        if (set(value) != {'source_type', field} or value['source_type'] != task['source']['content_type']
                or type(value[field]) is not int or not 0 <= value[field] <= limit):
            fail('DOCUMENT_CHECKPOINT_INVALID', '解析清单须声明固定原文类型和有界单元数', 422)
        return index
    manifest = entries.get('parse:manifest')
    if not manifest:
        fail('DOCUMENT_CHECKPOINT_PREFIX', '解析单元缺少清单前缀')
    if key.startswith('page:'):
        if (set(value) != {'page', 'page_count', 'segments', 'empty', 'text_bytes'}
                or type(value.get('page')) is not int or type(value.get('page_count')) is not int
                or value.get('page') != index or value.get('page_count') != manifest['page_count']
                or index > manifest['page_count'] or type(value.get('empty')) is not bool
                or type(value.get('text_bytes')) is not int or not 0 <= value['text_bytes'] <= 2 * 1024 * 1024
                or not isinstance(value.get('segments'), list)):
            fail('DOCUMENT_CHECKPOINT_INVALID', '页检查点结构或页序无效', 422)
        segments = value['segments']
    else:
        if set(value) != {'segment'} or index > manifest['segment_count']:
            fail('DOCUMENT_CHECKPOINT_INVALID', '段落检查点结构或顺序无效', 422)
        segments = [value['segment']]
    if len(segments) > 5000:
        fail('DOCUMENT_CHECKPOINT_LIMIT', '单页段落超限', 422)
    seen = set()
    from .document_jobs import _segment
    for offset, segment in enumerate(segments):
        if (not isinstance(segment, dict) or not isinstance(segment.get('original'), str)
                or not isinstance(segment.get('id'), str) or segment['id'] in seen
                or type(segment.get('page')) is not int or type(segment.get('order')) is not int
                or type(segment.get('formula_uncertain')) is not bool
                or segment.get('sha256') != hashlib.sha256(segment['original'].encode()).hexdigest()
                or len(segment['original'].encode()) > 100000):
            fail('DOCUMENT_CHECKPOINT_INVALID', '段落身份、长度或内容摘要无效', 422)
        expected = _segment(segment['original'], index if key.startswith('page:') else 1,
                            offset if key.startswith('page:') else index - 1)
        if segment != expected:
            fail('DOCUMENT_CHECKPOINT_INVALID', '检查点锚点、顺序或质量标识被更改', 422)
        seen.add(segment['id'])
    if key.startswith('page:'):
        if value['empty'] != (not bool(segments)) or value['text_bytes'] < sum(len(s['original'].encode()) for s in segments):
            fail('DOCUMENT_CHECKPOINT_INVALID', '页检查点空页状态或文本字节数不一致', 422)
        previous_pages = [v for k, v in entries.items() if k.startswith('page:') and k != key]
        if (value['text_bytes'] + sum(p['text_bytes'] for p in previous_pages) > 2 * 1024 * 1024
                or len(segments) + sum(len(p['segments']) for p in previous_pages) > 5000):
            fail('DOCUMENT_CHECKPOINT_LIMIT', '文档累计提取字节或段落数量超限', 422)
    return index


def _entries(conn, job, task, binding, var_dir):
    bounds = conn.execute('SELECT COUNT(*),COALESCE(SUM(LENGTH(CAST(payload AS BLOB))),0) FROM document_checkpoints WHERE job_id=?', (job['id'],)).fetchone()
    if bounds[0] > MAX_UNITS or bounds[1] > MAX_TOTAL_BYTES:
        fail('DOCUMENT_CHECKPOINT_LIMIT', '持久检查点集合超出审查容量')
    entries, previous = {}, None
    rows = conn.execute('SELECT * FROM document_checkpoints WHERE job_id=? ORDER BY unit_index', (job['id'],)).fetchall()
    for expected, row in enumerate(rows):
        try:
            payload = json.loads(row['payload'])
            if (len(row['payload'].encode()) > MAX_UNIT_BYTES + 4096 or digest(payload) != row['sha256']
                    or payload['job_id'] != job['id'] or payload['binding_sha256'] != digest(binding)
                    or row['unit_index'] != expected or payload['unit_index'] != expected
                    or payload['unit_key'] != row['unit_key'] or payload['previous_sha256'] != previous
                    or type(payload['attempt']) is not int or not 1 <= payload['attempt'] <= job['attempt']
                    or type(payload['fence']) is not int or not 1 <= payload['fence'] <= job['fence']
                    or not isinstance(payload['worker_id'], str) or not payload['worker_id']):
                raise ValueError('checkpoint chain mismatch')
            if _validate_unit(task, row['unit_key'], payload['data'], entries, var_dir) != expected:
                raise ValueError('checkpoint unit sequence mismatch')
        except (ValueError, KeyError, TypeError):
            fail('DOCUMENT_CHECKPOINT_INTEGRITY', '已保存检查点摘要或连续前缀损坏；禁止静默丢弃重跑')
        entries[row['unit_key']] = payload['data']
        previous = row['sha256']
    return entries, previous, bounds[1]


def _storage_error(exc):
    if isinstance(exc, sqlite3.Error):
        code = getattr(exc, 'sqlite_errorcode', None)
        primary = code & 255 if isinstance(code, int) else None
        if 'no such table: document_checkpoint' in str(exc).lower():
            fail('DOCUMENT_CHECKPOINT_MIGRATION_REQUIRED', '资料库缺少检查点schema；需要显式版本迁移，禁止worker自行建表', 503)
        if primary == sqlite3.SQLITE_FULL or (primary is None and str(exc).lower() == 'database or disk is full'):
            fail('DOCUMENT_CHECKPOINT_STORAGE_FULL', 'SQLite报告容量不足；目标单元提交结果需读回核对，停止后续处理', 507)
        if primary in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            fail('DOCUMENT_CHECKPOINT_STORAGE_LOCKED', '数据库占用或锁等待受限；请核对写入者，提交结果需读回', 503)
        if primary == sqlite3.SQLITE_READONLY:
            fail('DOCUMENT_CHECKPOINT_STORAGE_READ_ONLY', '数据库报告只读；请核对存储权限，提交结果需读回', 503)
    if isinstance(exc, OSError):
        if exc.errno == errno.ENOSPC:
            fail('DOCUMENT_CHECKPOINT_STORAGE_FULL', '存储报告空间不足；目标单元提交结果需读回核对，停止后续处理', 507)
        if exc.errno == errno.EDQUOT:
            fail('DOCUMENT_CHECKPOINT_STORAGE_QUOTA', '存储配额不足；请核对资源限制，提交结果需读回', 507)
        if exc.errno in (errno.EACCES, errno.EPERM):
            fail('DOCUMENT_CHECKPOINT_STORAGE_PERMISSION', '存储权限拒绝；请核对授权配置，提交结果需读回', 503)
    fail('DOCUMENT_CHECKPOINT_STORAGE_UNAVAILABLE', '检查点存储不可用；保留原证据并停止处理', 503)


@router.post('/internal/jobs/{job_id}/document-checkpoints/read')
def read_checkpoints(job_id: str, body: CheckpointLease, request: Request):
    try:
        with db(request) as business:
            job = _lease(business, job_id, body)
            with database(request.app.state.var_dir, CATALOG) as conn:
                binding, task = _manifest(conn, request.app.state.var_dir, job, create=True)
                entries, _, _ = _entries(conn, job, task, binding, request.app.state.var_dir)
                return {'job_id': job_id, 'binding_sha256': digest(binding), 'entries': entries,
                        'status': 'PROVIDER_OUTCOME_UNKNOWN' if 'translation:started' in entries and 'translation:result' not in entries else 'VERIFIED_PREFIX'}
    except (sqlite3.Error, OSError) as exc:
        _storage_error(exc)
    except (ValueError, KeyError, TypeError, RecursionError):
        fail('DOCUMENT_CHECKPOINT_INTEGRITY', '检查点或原文任务记录损坏；保留证据并阻断继续')


@router.post('/internal/jobs/{job_id}/document-checkpoints/write')
def write_checkpoint(job_id: str, body: CheckpointWrite, request: Request):
    try:
        with db(request) as business:
            job = _lease(business, job_id, body)
            # The API writer coordinator and business lease transaction stay held
            # until the catalogue commit. A crash after that commit can omit the
            # business event, but never expose a partially persisted checkpoint.
            with database(request.app.state.var_dir, CATALOG) as conn:
                binding, task = _manifest(conn, request.app.state.var_dir, job)
                if body.binding_sha256 != digest(binding):
                    fail('DOCUMENT_CHECKPOINT_STALE', 'worker检查点绑定已过期')
                entries, previous, size = _entries(conn, job, task, binding, request.app.state.var_dir)
                index = _validate_unit(task, body.unit_key, body.data, entries, request.app.state.var_dir)
                if body.unit_key in entries:
                    if entries[body.unit_key] != body.data:
                        fail('DOCUMENT_CHECKPOINT_CONFLICT', '相同单元检查点不可改写')
                    row = conn.execute('SELECT sha256 FROM document_checkpoints WHERE job_id=? AND unit_key=?', (job_id, body.unit_key)).fetchone()
                    return {'job_id': job_id, 'unit_key': body.unit_key, 'sha256': row['sha256'], 'duplicate': True}
                if index != len(entries):
                    fail('DOCUMENT_CHECKPOINT_PREFIX', '检查点必须按连续页或段落前缀提交')
                payload = {'job_id': job_id, 'unit_index': index, 'unit_key': body.unit_key, 'binding_sha256': digest(binding),
                           'previous_sha256': previous, 'attempt': body.attempt, 'fence': body.fence,
                           'worker_id': body.worker_id, 'at': now(), 'data': body.data}
                encoded = _encoded(payload)
                if size + len(encoded.encode()) > MAX_TOTAL_BYTES:
                    fail('DOCUMENT_CHECKPOINT_LIMIT', '检查点累计数据超限', 422)
                conn.execute('INSERT INTO document_checkpoints VALUES(?,?,?,?,?)', (job_id, index, body.unit_key, encoded, digest(payload)))
                from .jobs import event
                event(business, job_id, 'DOCUMENT_CHECKPOINT_COMMITTED', {'unit_key': body.unit_key, 'sha256': digest(payload), 'attempt': body.attempt, 'fence': body.fence})
                return {'job_id': job_id, 'unit_key': body.unit_key, 'sha256': digest(payload), 'duplicate': False}
    except (sqlite3.Error, OSError) as exc:
        _storage_error(exc)
    except (ValueError, KeyError, TypeError, RecursionError):
        fail('DOCUMENT_CHECKPOINT_INTEGRITY', '检查点或原文任务记录损坏；保留证据并阻断继续')


def _inspect_job(var_dir, job):
    with sqlite3.connect((Path(var_dir).resolve() / CATALOG).as_uri() + '?mode=ro', uri=True) as conn:
        conn.row_factory = sqlite3.Row
        conn.execute('BEGIN')
        validate_schema(conn)
        manifest = conn.execute('SELECT * FROM document_checkpoint_manifests WHERE job_id=?', (job['id'],)).fetchone()
        if manifest is None:
            # Even an unstarted retry must verify the original task and source.
            _binding(var_dir, job)
            return {'job_id': job['id'], 'status': 'NOT_STARTED', 'unit_count': 0, 'units': [], 'cancel_requested': bool(job['cancel_requested'])}
        binding, task = _manifest(conn, var_dir, job)
        entries, _, size = _entries(conn, job, task, binding, var_dir)
        return {'job_id': job['id'], 'binding_sha256': digest(binding), 'unit_count': len(entries), 'units': list(entries),
                'stored_bytes': size, 'cancel_requested': bool(job['cancel_requested']),
                'status': 'PROVIDER_OUTCOME_UNKNOWN' if 'translation:started' in entries and 'translation:result' not in entries else 'VERIFIED_PREFIX',
                'automatic_paid_retry': False, 'published': job['status'] == 'SUCCEEDED'}


def inspect_checkpoints(var_dir, job_id):
    """Read-only owner/research UI summary; never resumes cancelled work."""
    try:
        with storage_coordinator(var_dir), sqlite3.connect((Path(var_dir).resolve() / 'business.sqlite').as_uri() + '?mode=ro', uri=True) as conn:
            conn.row_factory = sqlite3.Row
            conn.execute('BEGIN')
            job = conn.execute('SELECT * FROM jobs WHERE id=?', (job_id,)).fetchone()
            if job is None or job['kind'] not in ('document_parse', 'document_translate'):
                fail('DOCUMENT_CHECKPOINT_NOT_FOUND', '文档任务不存在', 404)
            summary = _inspect_job(var_dir, job)
            allowed = (job['status'] in ('FAILED', 'CANCELLED') and job['attempt'] < 3
                       and (job['kind'] == 'document_parse' or 'translation:result' in summary['units']))
            return {**summary, 'unit_keys': summary['units'], 'can_resume': allowed,
                    'blocked_reason': None if allowed else 'TASK_STATE_ATTEMPT_LIMIT_OR_UNRETURNED_PROVIDER_RESULT'}
    except (sqlite3.Error, OSError) as exc:
        _storage_error(exc)
    except (ValueError, KeyError, TypeError, RecursionError):
        fail('DOCUMENT_CHECKPOINT_INTEGRITY', '检查点或原文任务记录损坏；保留证据并阻断继续')


def validate_resume(var_dir, job, *, max_attempts=3):
    """Call under API writer lock/business transaction; this helper never requeues.

    Owner explicitly chooses the same job. The caller increments its fence,
    clears cancellation, and keeps the attempt counter; paid calls cannot retry.
    """
    if job['kind'] not in ('document_parse', 'document_translate') or job['status'] not in ('FAILED', 'CANCELLED'):
        fail('DOCUMENT_CHECKPOINT_RESUME_STATE', '仅明确失败或已取消的文档任务可申请继续')
    if type(max_attempts) is not int or max_attempts < 1 or job['attempt'] >= max_attempts:
        fail('DOCUMENT_CHECKPOINT_ATTEMPTS_EXHAUSTED', '历史尝试额度已耗尽，不重置尝试计数')
    try:
        summary = _inspect_job(var_dir, job)
    except (sqlite3.Error, OSError) as exc:
        _storage_error(exc)
    except (ValueError, KeyError, TypeError, RecursionError):
        fail('DOCUMENT_CHECKPOINT_INTEGRITY', '检查点或原文任务记录损坏；保留证据并阻断继续')
    if job['kind'] == 'document_translate' and 'translation:result' not in summary['units']:
        fail('DOCUMENT_CHECKPOINT_PAID_RETRY_BLOCKED', '翻译仅允许复用已持久返回结果；未知或尚未开始的付费调用不可通过恢复重发')
    return {**summary, 'resume_scope': 'EXISTING_DURABLE_RESULT_ONLY' if job['kind'] == 'document_translate' else 'VERIFIED_LOCAL_PARSE_PREFIX',
            'attempts_preserved': job['attempt'], 'new_paid_call_allowed': False}
