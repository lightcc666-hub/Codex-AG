"""Bounded manual/synthetic daily ingestion with durable page and publication receipts."""
from __future__ import annotations

import base64
import binascii
import json
import re
import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from . import data, raw_inputs, raw_normalization
from .admission import coordinated_mutation
from .artifact_publication import recover_publications, verify_publication
from .core import account_coordinator, database, digest, now, uid
from .data_withdrawals import assert_dataset_active
from .reference_data import get_reference

router = APIRouter()
MAX_RAW = 32 * 1024 * 1024
SHA = r'^[a-f0-9]{64}$'
IMMUTABLE = ('page_sources', 'page_source_events', 'page_receipts', 'page_publication_receipts', 'page_controls')


def fail(code, message, status=409):
    raise HTTPException(status, {'code': code, 'message': message})


TABLES = IMMUTABLE + ('page_runs', 'page_attempts', 'page_heads', 'page_schema')


SCHEMA_MARKER = 'daily_page_ingestion_schema_initialized'
SCHEMA_MARKER_VALUE = 'daily-page-ingestion-v1'


def _normalized(sql):
    parts = re.split(r"('(?:''|[^'])*')", sql.strip().rstrip(';'))
    return ''.join(part if i % 2 else re.sub(r'\s+', '', re.sub(r'\bIF\s+NOT\s+EXISTS\b', '', part, flags=re.I)).lower() for i, part in enumerate(parts))


def _objects():
    result = {table: f'CREATE TABLE {table}(id TEXT PRIMARY KEY, metadata TEXT NOT NULL, sha256 TEXT NOT NULL)' for table in IMMUTABLE + ('page_heads',)}
    result.update(page_runs='CREATE TABLE page_runs(id TEXT PRIMARY KEY, request_key TEXT NOT NULL UNIQUE, metadata TEXT NOT NULL, sha256 TEXT NOT NULL)', page_attempts='CREATE TABLE page_attempts(id TEXT PRIMARY KEY, run_id TEXT NOT NULL, metadata TEXT NOT NULL, sha256 TEXT NOT NULL)', page_schema='CREATE TABLE page_schema(version INTEGER PRIMARY KEY)')
    for table in IMMUTABLE:
        for op in ('UPDATE', 'DELETE'):
            result[f'{table}_no_{op.lower()}'] = f"CREATE TRIGGER {table}_no_{op.lower()} BEFORE {op} ON {table} BEGIN SELECT RAISE(ABORT,'immutable page evidence'); END"
    return result


def validate_schema(c):
    for name, sql in _objects().items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if not row or not row[0] or _normalized(row[0]) != _normalized(sql):
            raise ValueError('incomplete or modified daily-page-ingestion schema: ' + name)
    for table in TABLES:
        expected = {f'{table}_no_update', f'{table}_no_delete'} if table in IMMUTABLE else set()
        actual = {r[0] for r in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (table,))}
        if actual != expected:
            raise ValueError('unexpected daily page triggers: ' + table)
    if [r[0] for r in c.execute('SELECT version FROM page_schema')] != [1]:
        raise ValueError('unsupported page schema version')
    return {'status': 'VALID'}


def create_schema(c):
    existing = {r[0] for r in c.execute("SELECT name FROM sqlite_master")}
    if existing.intersection(_objects()):
        validate_schema(c)
        return
    if 'settings' in existing and c.execute('SELECT 1 FROM settings WHERE key=?', (SCHEMA_MARKER,)).fetchone():
        raise ValueError('initialized page evidence missing; refusing empty recreation')
    for sql in _objects().values():
        c.execute(sql)
    c.execute('INSERT INTO page_schema VALUES(1)')
    if 'settings' in existing:
        c.execute('INSERT INTO settings(key,value) VALUES(?,?)', (SCHEMA_MARKER, SCHEMA_MARKER_VALUE))
    validate_schema(c)


def init_storage(var_dir):
    with database(var_dir) as c:
        version = c.execute('PRAGMA user_version').fetchone()[0]
        marker = c.execute('SELECT value FROM settings WHERE key=?', (SCHEMA_MARKER,)).fetchone()
        if marker and marker[0] != SCHEMA_MARKER_VALUE:
            raise ValueError('daily page schema marker mismatch')
        if version != 0 or marker:
            validate_schema(c)
        else:
            create_schema(c)


def put(c, table, value, *, update=False):
    raw = json.dumps(value, ensure_ascii=False)
    if update:
        old = c.execute(f'SELECT sha256 FROM {table} WHERE id=?', (value['id'],)).fetchone()
        if not old:
            fail('PAGE_RECORD_MISSING', '持久记录缺失')
        c.execute(f'UPDATE {table} SET metadata=?,sha256=? WHERE id=? AND sha256=?', (raw, digest(value), value['id'], old[0]))
    else:
        c.execute(f'INSERT INTO {table}(id,metadata,sha256) VALUES(?,?,?)', (value['id'], raw, digest(value)))


def _read(c, table, identifier, *, optional=False):
    row = c.execute(f'SELECT metadata,sha256 FROM {table} WHERE id=?', (identifier,)).fetchone()
    if not row:
        if optional:
            return None
        fail('PAGE_RECORD_NOT_FOUND', '来源、运行或收据不存在', 404)
    value = json.loads(row[0])
    if digest(value) != row[1] or value.get('id') != identifier:
        fail('PAGE_INTEGRITY', '持久记录摘要或身份不符')
    return value


def read(var, table, identifier, *, optional=False):
    with closing(sqlite3.connect((Path(var).resolve() / 'business.sqlite').as_uri() + '?mode=ro', uri=True)) as c:
        return _read(c, table, identifier, optional=optional)


def _records(c, table):
    ids = [r[0] for r in c.execute(f'SELECT id FROM {table} ORDER BY rowid').fetchall()]
    return [_read(c, table, identifier) for identifier in ids]


def records(var, table):
    with closing(sqlite3.connect((Path(var).resolve() / 'business.sqlite').as_uri() + '?mode=ro', uri=True)) as c:
        ids = [r[0] for r in c.execute(f'SELECT id FROM {table} ORDER BY rowid')]
    return [read(var, table, identifier) for identifier in ids]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid')


class LicenseEvidence(Strict):
    title: str = Field(min_length=1, max_length=200)
    source_reference: str = Field(min_length=1, max_length=1000)
    declared_holder: str = Field(min_length=1, max_length=300)
    declared_uses: str = Field(min_length=1, max_length=2000)
    text: str = Field(min_length=1, max_length=65536)
    retention_assertion: Literal['USER_DECLARES_RIGHT_TO_STORE_FOR_REVIEW']

    @model_validator(mode='after')
    def valid(self):
        if any(not getattr(self, name).strip() for name in
               ('title', 'source_reference', 'declared_holder', 'declared_uses', 'text')):
            raise ValueError('许可材料字段不得为空白')
        if len(self.text.encode('utf-8')) > 65536:
            raise ValueError('许可文本最多 64 KiB UTF-8')
        return self


class SourceVersion(Strict):
    source_id: str = Field(min_length=1, max_length=120)
    version: str = Field(min_length=1, max_length=80)
    mode: Literal['SYNTHETIC_PAGED', 'MANUAL_FILE']
    source: str = Field(min_length=1, max_length=300)
    license: str = Field(min_length=1, max_length=1000)
    synthetic: bool = Field(strict=True)
    reference_version_id: str = Field(pattern=r'^ref_[a-f0-9]{24}$')
    units: raw_normalization.Units
    purpose: Literal['LOCAL_RESEARCH'] = 'LOCAL_RESEARCH'
    expires_at: datetime
    historical_retention: Literal['RETAIN_FOR_AUDIT'] = 'RETAIN_FOR_AUDIT'
    license_evidence: LicenseEvidence | None = None

    @model_validator(mode='after')
    def valid(self):
        if self.expires_at.tzinfo is None or self.expires_at.utcoffset() is None:
            raise ValueError('expires_at必须带时区')
        if self.mode == 'SYNTHETIC_PAGED' and not self.synthetic:
            raise ValueError('合成分页必须明确synthetic=true')
        return self


class SourceEvent(Strict):
    expected_event_id: str | None = None
    reason: str = Field(min_length=1, max_length=1000)


def _source_state(c, identifier):
    source = _read(c, 'page_sources', identifier)
    if 'srcv_' + digest(source['spec'])[:24] != identifier:
        fail('PAGE_INTEGRITY', '来源版本身份不符')
    events = [x for x in _records(c, 'page_source_events') if x['source_version_id'] == identifier]
    previous = None
    state = 'ACTIVE'
    for event in events:
        if event['previous_event_id'] != previous or event['state'] == state:
            fail('PAGE_INTEGRITY', '来源治理链断裂')
        state, previous = event['state'], event['id']
    return source, {'state': state, 'event_id': previous, 'expired': data.aware(source['spec']['expires_at']) <= data.aware(now()), 'qualification': 'UNKNOWN'}


def source_state(var, identifier):
    from .data_withdrawals import _governance_connection
    with _governance_connection(var) as c:
        return _source_state(c, identifier)


def eligible(var, run):
    source, state = source_state(var, run['spec']['source_version_id'])
    if digest(source) != run['source_sha256']:
        fail('PAGE_INTEGRITY', '运行绑定来源摘要不符')
    if state['state'] != 'ACTIVE' or state['expired']:
        fail('SOURCE_UNAVAILABLE', '来源已撤回或声明到期，禁止新接收与发布')
    if state['event_id'] != run['source_event_id']:
        fail('SOURCE_VERSION_CHANGED', '来源治理已变化，不自动恢复旧运行')
    if run['spec'].get('parent_dataset_id'):
        assert_dataset_active(var, run['spec']['parent_dataset_id'])
    return source


@router.post('/data/source-versions', status_code=201)
@coordinated_mutation
def create_source(body: SourceVersion, request: Request):
    var = request.app.state.var_dir
    spec = body.model_dump(mode='json', exclude_none=True)
    reference = get_reference(var, body.reference_version_id)
    if reference['synthetic'] and not body.synthetic:
        fail('REFERENCE_SYNTHETIC_CONFLICT', '真实声明不得绑定合成主数据', 422)
    spec['reference_sha256'] = reference['content_sha256']
    spec['converter_version'] = raw_normalization.CONVERTER_VERSION
    identifier = 'srcv_' + digest(spec)[:24]
    with database(var) as c:
        existing = read(var, 'page_sources', identifier, optional=True)
        if existing:
            return {**existing, 'duplicate': True}
        for item in records(var, 'page_sources'):
            if (item['spec']['source_id'], item['spec']['version']) == (body.source_id, body.version):
                fail('SOURCE_VERSION_CONFLICT', '同来源版本不能改写声明')
        if data.aware(body.expires_at) <= data.aware(now()):
            fail('SOURCE_EXPIRED', '来源声明已到期', 422)
        value = {'id': identifier, 'spec': spec, 'created_at': now(), 'qualification': 'UNKNOWN', 'provider_verified': False}
        if body.license_evidence is not None:
            value['license_evidence_receipt'] = {
                'text_sha256': digest(body.license_evidence.text.encode('utf-8')),
                'packet_sha256': digest(spec['license_evidence']),
                'recorded_at': value['created_at'],
                'review_status': 'NOT_REVIEWED', 'authorization_status': 'UNVERIFIED',
                'real_shadow_start': 'BLOCKED', 'effective_day_increment': 0}
        put(c, 'page_sources', value)
    return {**value, 'duplicate': False}


@router.get('/data/source-versions')
def list_sources(request: Request):
    var = request.app.state.var_dir
    return {'items': [{**x, 'governance': source_state(var, x['id'])[1]} for x in records(var, 'page_sources')]}


@router.get('/data/source-versions/{source_id}')
def get_source(source_id: str, request: Request):
    source, state = source_state(request.app.state.var_dir, source_id)
    return {**source, 'governance': state}


@router.get('/data/source-versions/{source_id}/events')
def source_event_history(source_id: str, request: Request):
    """Existing local governance only; no license decision or forward grant."""
    from .workbench_writer import WriterUnavailable, require_owner
    if not re.fullmatch(r'srcv_[a-f0-9]{24}',source_id) or request.query_params:
        fail('SOURCE_HISTORY_REQUEST_INVALID','仅接受已登记来源版本 ID，不接受路径、时间或许可参数',422)
    var=Path(request.app.state.var_dir)
    try:
        if not (var/'business.sqlite').is_file() or not (var/'.account-write.lock').is_file():
            fail('SOURCE_HISTORY_STORE_REQUIRED','既有来源库或协调锁缺失；不初始化新库')
        with account_coordinator(var):
            with sqlite3.connect((var.resolve()/'business.sqlite').as_uri()+'?mode=ro',uri=True) as c:
                validate_schema(c)
            source,state=source_state(var,source_id)
            events=[event for event in records(var,'page_source_events') if event['source_version_id']==source_id]
            # Preserve persisted chain order. Never invent expiry/review events.
            recent=events[-50:]
            result={'schema_version':'source-governance-history-v1','source_version_id':source_id,
                'source_sha256':digest(source),'checked_at':now(),'governance':state,
                'items':recent,'total_events':len(events),'truncated':len(events)>50,
                'events_sha256':digest(recent),'history_scope':'CURRENT_LOCAL_STORE_CHAIN',
                'real_data_authorization':'UNVERIFIED','real_shadow_start':'BLOCKED',
                'effective_day_increment':0,'live_permission':False}
            require_owner(var)
            return result
    except WriterUnavailable:
        fail('SOURCE_HISTORY_OWNER_UNAVAILABLE','应用所有权不可核验；不返回历史，不要清除锁')
    except (ValueError,KeyError,TypeError,OSError,sqlite3.Error):
        fail('SOURCE_HISTORY_INVALID','来源治理链或存储无效；不返回部分历史')


def change_source(var, source_id, body, state):
    with database(var) as c:
        _, current = source_state(var, source_id)
        for old in records(var, 'page_source_events'):
            if old['source_version_id'] == source_id and old['state'] == state and old['previous_event_id'] == body.expected_event_id and old['reason'] == body.reason:
                return {**old, 'duplicate': True}
        if current['state'] == state or current['event_id'] != body.expected_event_id:
            fail('SOURCE_VERSION_CONFLICT', '来源治理版本冲突')
        event = {'id': uid('srcevent'), 'source_version_id': source_id, 'state': state, 'previous_event_id': current['event_id'], 'reason': body.reason, 'created_at': now(), 'automatic_resume': False}
        put(c, 'page_source_events', event)
    return event


@router.post('/data/source-versions/{source_id}/withdraw')
@coordinated_mutation
def withdraw_source(source_id: str, body: SourceEvent, request: Request):
    return change_source(request.app.state.var_dir, source_id, body, 'REVOKED')


@router.post('/data/source-versions/{source_id}/restore')
@coordinated_mutation
def restore_source(source_id: str, body: SourceEvent, request: Request):
    return change_source(request.app.state.var_dir, source_id, body, 'ACTIVE')


class PagePlan(Strict):
    sequence: int = Field(ge=0, le=63, strict=True)
    input_cursor: str = Field(min_length=1, max_length=128)
    next_cursor: str | None = Field(default=None, min_length=1, max_length=128)
    raw_sha256: str = Field(pattern=SHA)
    declared_rows: int = Field(ge=1, le=data.MAX_ROWS, strict=True)
    format: Literal['csv', 'json', 'parquet']
    is_last: bool = Field(strict=True)


class RunCreate(Strict):
    source_version_id: str
    name: str = Field(min_length=1, max_length=120)
    scope_id: str = Field(min_length=1, max_length=120)
    start_date: date
    end_date: date
    run_kind: Literal['INITIAL', 'EXTEND', 'CORRECTION'] = 'INITIAL'
    parent_dataset_id: str | None = None
    pages: list[PagePlan] = Field(min_length=1, max_length=64)
    max_raw_bytes: int = Field(default=MAX_RAW, ge=1, le=MAX_RAW, strict=True)
    max_attempts: int | None = Field(default=None, ge=1, le=196, strict=True)

    @model_validator(mode='after')
    def chain(self):
        if self.start_date > self.end_date:
            raise ValueError('范围倒退')
        if self.run_kind != 'INITIAL' and not self.parent_dataset_id:
            raise ValueError('延伸或更正必须绑定父快照')
        if self.run_kind == 'INITIAL' and self.parent_dataset_id:
            raise ValueError('首次运行不允许父快照')
        if sum(p.declared_rows for p in self.pages) > data.MAX_ROWS:
            raise ValueError('总行数超限')
        seen = set()
        for i, page in enumerate(self.pages):
            last = i == len(self.pages) - 1
            if page.sequence != i or page.input_cursor in seen or page.is_last != last or (page.next_cursor is None) != last:
                raise ValueError('页序号、游标或末页不一致')
            if i and self.pages[i - 1].next_cursor != page.input_cursor:
                raise ValueError('游标链断裂')
            seen.add(page.input_cursor)
        if self.max_attempts is not None and self.max_attempts > 3 * len(self.pages) + 4:
            raise ValueError('请求预算超过固定上限')
        return self


def get_run(var, identifier):
    run = read(var, 'page_runs', identifier)
    if digest(run['spec']) != run['request_hash'] or digest(run['spec']['pages']) != run['plan_sha256']:
        fail('PAGE_INTEGRITY', '固定运行计划摘要不符')
    return run


def head_id(spec):
    return 'head_' + digest([spec['source_version_id'], spec['scope_id']])[:24]


def public_run(var, run):
    _, state = source_state(var, run['spec']['source_version_id'])
    return {**run, 'run_sha256': digest(run), 'source_governance': state, 'qualification': 'UNKNOWN', 'current_eligibility': 'ELIGIBLE_FOR_LOCAL_RESEARCH' if state['state'] == 'ACTIVE' and not state['expired'] and state['event_id'] == run['source_event_id'] else 'BLOCKED'}


@router.post('/data/paged-runs', status_code=201)
@coordinated_mutation
def create_run(body: RunCreate, request: Request, idempotency_key: str = Header(min_length=1, max_length=128)):
    var = request.app.state.var_dir
    spec = body.model_dump(mode='json')
    spec['max_attempts'] = body.max_attempts or 3 * len(body.pages) + 4
    checksum = digest(spec)
    actor_key = digest([getattr(request.state, 'actor', 'unknown'), idempotency_key])
    with database(var) as c:
        existing = c.execute('SELECT id FROM page_runs WHERE request_key=?', (actor_key,)).fetchone()
        if existing:
            run = get_run(var, existing[0])
            if run['request_hash'] != checksum:
                fail('IDEMPOTENCY_CONFLICT', '同幂等键请求不同')
            return {**public_run(var, run), 'duplicate': True}
        source, state = source_state(var, body.source_version_id)
        reference = get_reference(var, source['spec']['reference_version_id'])
        if reference['content_sha256'] != source['spec']['reference_sha256']:
            fail('PAGE_INTEGRITY', '来源绑定主数据摘要不同')
        parent_sha = None
        if body.parent_dataset_id:
            parent = data.get_dataset_manifest(var, body.parent_dataset_id)
            lineage = parent.get('paged_ingestion_lineage', {})
            if lineage.get('source_version_id') != body.source_version_id or lineage.get('scope_id') != body.scope_id:
                fail('PAGE_PARENT_CONFLICT', '父快照必须来自同来源版本和范围')
            parent_sha = parent['content_sha256']
        head = read(var, 'page_heads', head_id(spec), optional=True)
        if (head or {}).get('dataset_id') != body.parent_dataset_id:
            fail('PAGE_PARENT_CONFLICT', '父快照不是当前固定范围头')
        validate_range(spec, head)
        run = {'id': uid('pagerun'), 'spec': spec, 'request_hash': checksum, 'plan_sha256': digest(spec['pages']), 'source_sha256': digest(source), 'source_event_id': state['event_id'], 'parent_sha256': parent_sha, 'converter_sha256': raw_inputs.converter_hash(), 'status': 'RECEIVING', 'next_sequence': 0, 'confirmed_cursor': body.pages[0].input_cursor, 'accepted_rows': 0, 'accepted_bytes': 0, 'processing_attempts': 0, 'created_at': now(), 'finished_at': None, 'error_code': None, 'publication_intent': None, 'external_cost_status': 'NOT_APPLICABLE'}
        eligible(var, run)
        c.execute('INSERT INTO page_runs VALUES(?,?,?,?)', (run['id'], actor_key, json.dumps(run, ensure_ascii=False), digest(run)))
    return public_run(var, run)


@router.get('/data/paged-runs')
def list_runs(request: Request):
    var = request.app.state.var_dir
    return {'items': [public_run(var, get_run(var, x['id'])) for x in records(var, 'page_runs')]}


@router.get('/data/paged-runs/{run_id}')
def run_detail(run_id: str, request: Request):
    var = request.app.state.var_dir
    run = get_run(var, run_id)
    return {**public_run(var, run), 'receipts': [x for x in records(var, 'page_receipts') if x['run_id'] == run_id], 'attempts': [x for x in records(var, 'page_attempts') if x['run_id'] == run_id], 'publication_receipt': read(var, 'page_publication_receipts', run_id, optional=True)}


@router.get('/data/paged-runs/{run_id}/receipt-audit')
def audit_manual_receipts(run_id: str, request: Request):
    """Read-only diagnostic in the existing API owner, never forward admission."""
    if not re.fullmatch(r'pagerun_[a-f0-9]{32}', run_id) or request.query_params:
        fail('RECEIPT_AUDIT_REQUEST_INVALID', '仅接受既有运行 ID；审计截止时间由服务端确定', 422)
    from .shadow_receipt_readiness import inspect_manual_receipts
    checked_at = now()
    result = inspect_manual_receipts(request.app.state.var_dir, run_id, decision_at=checked_at)
    return {**result, 'checked_at': checked_at,
            'message': '仅核验本地接收绑定，不证明许可或真实前向；有效日增量为零'}


class PageInput(Strict):
    input_cursor: str = Field(min_length=1, max_length=128)
    format: Literal['csv', 'json', 'parquet']
    content_base64: str = Field(min_length=1, max_length=4 * ((raw_inputs.MAX_BYTES + 2) // 3))


def page_id(run_id, sequence):
    return f'{run_id}_{sequence}'


def blob(var, checksum):
    path = Path(var) / 'raw_inputs' / (checksum + '.bin')
    if path.is_symlink() or not path.is_file():
        fail('PAGE_INTEGRITY', '页字节缺失或路径异常')
    content = path.read_bytes()
    if digest(content) != checksum:
        fail('PAGE_INTEGRITY', '页字节摘要不符')
    return content


def receipt(var, run_id, sequence, *, optional=False):
    value = read(var, 'page_receipts', page_id(run_id, sequence), optional=optional)
    if value:
        if value['run_id'] != run_id or value['sequence'] != sequence:
            fail('PAGE_INTEGRITY', '页收据归属不符')
        raw, _ = raw_inputs.raw_content(var, value['raw_file_id'])
        if raw['raw_sha256'] != value['raw_sha256'] or raw['received_at'] != value['received_at'] or raw['size_bytes'] != value['raw_bytes']:
            fail('PAGE_INTEGRITY', '页收据与原件接收事实不符')
        normalized = blob(var, value['normalized_blob_sha256'])
        if len(normalized) != value['normalized_bytes']:
            fail('PAGE_INTEGRITY', '规范化页字节计数不符')
    return value


@router.get('/data/paged-runs/{run_id}/pages/{sequence}')
def page_detail(run_id: str, sequence: int, request: Request):
    return receipt(request.app.state.var_dir, run_id, sequence)


def _fault(stage):
    """In-process test seam; never exposed as request/environment configuration."""


def record_attempt(c, value, *, update=False):
    if update:
        put(c, 'page_attempts', value, update=True)
    else:
        c.execute('INSERT INTO page_attempts VALUES(?,?,?,?)', (value['id'], value['run_id'], json.dumps(value, ensure_ascii=False), digest(value)))


@router.post('/data/paged-runs/{run_id}/pages/{sequence}', status_code=201)
@coordinated_mutation
def accept_page(run_id: str, sequence: int, body: PageInput, request: Request):
    var = request.app.state.var_dir
    try:
        content = base64.b64decode(body.content_base64, validate=True)
    except (ValueError, binascii.Error):
        fail('INVALID_BASE64', '原件编码无效', 422)
    if not 1 <= len(content) <= raw_inputs.MAX_BYTES:
        fail('RAW_SIZE_LIMIT', '页文件超限', 422)
    raw_sha = digest(content)
    request_hash = digest({'run_id': run_id, 'sequence': sequence, 'input_cursor': body.input_cursor, 'format': body.format, 'raw_sha256': raw_sha})
    old = receipt(var, run_id, sequence, optional=True)
    if old:
        if old['request_hash'] != request_hash:
            fail('IDEMPOTENCY_CONFLICT', '同页请求内容不同')
        with database(var) as c:
            record_attempt(c, {'id': uid('pageattempt'), 'run_id': run_id, 'sequence': sequence, 'request_hash': request_hash, 'status': 'REPLAYED', 'created_at': now(), 'finished_at': now(), 'error_code': None})
        return {**old, 'duplicate': True}
    attempt = {'id': uid('pageattempt'), 'run_id': run_id, 'sequence': sequence, 'request_hash': request_hash, 'status': 'STARTED', 'created_at': now(), 'finished_at': None, 'error_code': None}
    with database(var) as c:
        run = get_run(var, run_id)
        for abandoned in records(var, 'page_attempts'):
            if abandoned['run_id'] == run_id and abandoned['status'] == 'STARTED':
                abandoned.update(status='INTERRUPTED', finished_at=now(), error_code='PROCESS_INTERRUPTED')
                record_attempt(c, abandoned, update=True)
        source = eligible(var, run)
        if run['status'] not in ('RECEIVING',):
            fail('PAGE_RUN_NOT_RECEIVING', '运行不能继续接收')
        if run['processing_attempts'] >= run['spec']['max_attempts']:
            run.update(status='WAITING', error_code='PAGE_ATTEMPT_BUDGET')
            put(c, 'page_runs', run, update=True)
            exhausted = True
        else:
            exhausted = False
            run['processing_attempts'] += 1
            put(c, 'page_runs', run, update=True)
            record_attempt(c, attempt)
    if exhausted:
        fail('PAGE_ATTEMPT_BUDGET', '处理尝试预算耗尽；历史收据仍可查询')
    try:
        plan = run['spec']['pages']
        if sequence != run['next_sequence'] or not 0 <= sequence < len(plan):
            fail('PAGE_OUT_OF_ORDER', '页序号不等于已确认前缀下一页')
        expected = plan[sequence]
        if any(expected[k] != v for k, v in {'input_cursor': body.input_cursor, 'format': body.format, 'raw_sha256': raw_sha}.items()):
            fail('PAGE_PLAN_CONFLICT', '页字节或游标不符合冻结清单')
        if run['accepted_bytes'] + len(content) > run['spec']['max_raw_bytes']:
            fail('PAGE_RAW_BUDGET', '原件总字节预算不足')
        received = now()
        declaration = {'file_name': f'{run_id}-{sequence}.{body.format}', 'format': body.format, 'source': source['spec']['source'], 'license': source['spec']['license'], 'synthetic': source['spec']['synthetic'], 'raw_sha256': raw_sha}
        raw_id = 'raw_' + digest(declaration)[:24]
        raw_inputs.retain_bytes(var, raw_sha, content)
        with database(var) as c:
            existing_raw = c.execute('SELECT id FROM raw_files WHERE id=?', (raw_id,)).fetchone()
            if not existing_raw:
                raw_inputs.insert_record(c, 'raw_files', {**declaration, 'id': raw_id, 'declaration': declaration, 'received_at': received, 'size_bytes': len(content), 'immutable': True, 'provider_verified': False, 'provenance': 'synthetic_fixture' if source['spec']['synthetic'] else 'manual_declaration'})
        # Reuse the first durably retained reception fact after a pre-receipt crash.
        # Attempt timestamps preserve each retry separately.
        retained_raw, _ = raw_inputs.raw_content(var, raw_id)
        received = retained_raw['received_at']
        rows = raw_normalization.normalize_bytes(content, body.format, raw_normalization.Units.model_validate(source['spec']['units']), received)
        if len(rows) != expected['declared_rows']:
            fail('PAGE_ROW_COUNT', '页行数不同于冻结清单', 422)
        if any(not run['spec']['start_date'] <= row['date'] <= run['spec']['end_date'] for row in rows):
            fail('PAGE_RANGE', '页数据超出冻结区间', 422)
        _, quality = data.canonical_rows([data.DailyBar.model_validate(row) for row in rows], received)
        if quality['status'] != 'PASS':
            fail('DATA_QUALITY_FAILED', '页数据质量失败', 422)
        normalized = json.dumps(rows, sort_keys=True, ensure_ascii=False, separators=(',', ':')).encode()
        if len(normalized) > MAX_RAW:
            fail('PAGE_DECODE_BUDGET', '规范化结果超过预算', 422)
        normalized_sha = digest(normalized)
        raw_inputs.retain_bytes(var, normalized_sha, normalized)
        value = {'id': page_id(run_id, sequence), 'run_id': run_id, 'sequence': sequence, 'request_hash': request_hash, 'plan_sha256': run['plan_sha256'], 'input_cursor': body.input_cursor, 'next_cursor': expected['next_cursor'], 'is_last': expected['is_last'], 'raw_file_id': raw_id, 'raw_sha256': raw_sha, 'raw_bytes': len(content), 'received_at': received, 'accepted_rows': len(rows), 'normalized_blob_sha256': normalized_sha, 'normalized_bytes': len(normalized)}
        _fault('before_page_commit')
        with database(var) as c:
            current = get_run(var, run_id)
            eligible(var, current)
            if current['status'] != 'RECEIVING' or current['next_sequence'] != sequence:
                fail('PAGE_VERSION_CONFLICT', '接收状态已变化')
            previous = [receipt(var, run_id, i) for i in range(sequence)]
            if sum(x['normalized_bytes'] for x in previous) + len(normalized) > MAX_RAW:
                fail('PAGE_DECODE_BUDGET', '运行规范化总字节超过预算')
            put(c, 'page_receipts', value)
            current.update(next_sequence=sequence + 1, confirmed_cursor=expected['next_cursor'], accepted_rows=current['accepted_rows'] + len(rows), accepted_bytes=current['accepted_bytes'] + len(content), status='READY_TO_PUBLISH' if expected['is_last'] else 'RECEIVING')
            put(c, 'page_runs', current, update=True)
            attempt.update(status='ACCEPTED', finished_at=now())
            record_attempt(c, attempt, update=True)
        _fault('after_page_commit')
        return {**value, 'duplicate': False}
    except Exception as exc:
        code = exc.detail.get('code', 'PAGE_FAILURE') if isinstance(exc, HTTPException) and isinstance(exc.detail, dict) else 'PAGE_PROCESS_FAILURE'
        with database(var) as c:
            # An exception after commit cannot relabel a durable accepted receipt as rejected.
            if not receipt(var, run_id, sequence, optional=True):
                attempt.update(status='REJECTED', finished_at=now(), error_code=code)
                record_attempt(c, attempt, update=True)
                # Only the decoder's observed, killed/reaped child timeout is
                # a known local transient. Never retry integrity/format errors.
                current = get_run(var, run_id)
                if (body.format == 'parquet' and code == 'PARQUET_TIMEOUT' and
                        current['status'] == 'RECEIVING' and current['next_sequence'] == sequence and
                        current['processing_attempts'] < current['spec']['max_attempts']):
                    current.update(status='WAITING', error_code='PARQUET_TIMEOUT')
                    put(c, 'page_runs', current, update=True)
        raise


def validate_range(spec, head):
    kind = spec['run_kind']
    if kind == 'INITIAL':
        if head is not None or spec['parent_dataset_id'] is not None:
            fail('PAGE_RANGE_CONFLICT', '首次覆盖要求无父快照和既有覆盖')
        return
    if not head or head['dataset_id'] != spec['parent_dataset_id']:
        fail('PAGE_PARENT_CONFLICT', '父快照不再是范围头')
    coverage = head['coverage']
    if kind == 'EXTEND':
        expected = (date.fromisoformat(coverage['end_date']) + timedelta(days=1)).isoformat()
        if spec['start_date'] != expected:
            fail('PAGE_RANGE_CONFLICT', '延伸须从原完整自然日范围后一日开始')
    elif not coverage['start_date'] <= spec['start_date'] <= spec['end_date'] <= coverage['end_date']:
        fail('PAGE_RANGE_CONFLICT', '更正范围必须完全位于已发布覆盖中')


def facts_hash(rows):
    return raw_inputs.normalized_rows_hash(rows)


def content_rows_hash(rows):
    return facts_hash([{k: v for k, v in row.items() if k != 'ingested_at'} for row in rows])


def build_rows(source, reference, run, page_normalized, parent_rows):
    """Pure merge/reference validation shared with independent export checks."""
    from .reference_data import bind_rows
    if reference['content_sha256'] != source['spec']['reference_sha256']:
        fail('PAGE_INTEGRITY', '来源主数据摘要不符')
    merged = [dict(row) for row in parent_rows]
    existing = {(r['symbol'], r['date'], r['revision']): r for r in merged}
    previous = {}
    for row in merged:
        key = row['symbol'], row['date']
        if key not in previous or row['revision'] > previous[key]['revision']:
            previous[key] = row
    incoming = [row for page in page_normalized for row in page]
    incoming.sort(key=lambda row: (row['date'], row['symbol'], row['revision']))
    seen_input = set()
    for item in incoming:
        row = dict(item)
        key = row['symbol'], row['date']
        revision_key = (*key, row['revision'])
        if revision_key in seen_input:
            fail('PAGE_DUPLICATE_KEY', '不同页面存在重复业务修订', 422)
        seen_input.add(revision_key)
        if revision_key in existing:
            # Ignore derived reference and default session fields in business comparison.
            left = data.DailyBar.model_validate({k: v for k, v in existing[revision_key].items() if k in data.DailyBar.model_fields})
            right = data.DailyBar.model_validate({k: v for k, v in row.items() if k in data.DailyBar.model_fields})
            left_rows, _ = data.canonical_rows([left], run['created_at'])
            right_rows, _ = data.canonical_rows([right], run['created_at'])
            if content_rows_hash(left_rows) != content_rows_hash(right_rows):
                fail('PAGE_REVISION_CONFLICT', '同业务修订号内容冲突，未覆盖旧行', 422)
            continue
        prior = previous.get(key)
        if run['spec']['run_kind'] == 'CORRECTION' and prior is None:
            fail('PAGE_CORRECTION_NEW_KEY', '更正不得增加原覆盖不存在的业务键', 422)
        if row['revision'] != (prior['revision'] + 1 if prior else 1):
            fail('PAGE_REVISION_SEQUENCE', '修订必须从1开始并连续递增', 422)
        if prior and data.aware(row['available_at']) <= data.aware(prior['available_at']):
            fail('PAGE_REVISION_TIME', '修订可用时刻必须严格后移', 422)
        previous[key] = row
        existing[revision_key] = row
        merged.append(row)
    if not 1 <= len(merged) <= data.MAX_ROWS:
        fail('PAGE_ROW_LIMIT', '合并完整修订后行数超限', 422)
    bars = [data.DailyBar.model_validate({k: v for k, v in row.items() if k in data.DailyBar.model_fields}) for row in merged]
    rows, quality = data.canonical_rows(bars, run['created_at'])
    rows, quality = bind_rows(rows, quality, reference, source['spec']['synthetic'])
    if quality['status'] != 'PASS':
        fail('DATA_QUALITY_FAILED', '合并后数据或主数据契约不满足', 422)
    return rows


def collect_receipts(var, run):
    """Validate fixed identities and byte hashes without parsing market rows."""
    pages = []
    if run['next_sequence'] != len(run['spec']['pages']) or run['confirmed_cursor'] is not None:
        fail('PAGE_INCOMPLETE', '固定页清单尚未完整确认')
    for sequence, plan in enumerate(run['spec']['pages']):
        value = receipt(var, run['id'], sequence)
        if (value['plan_sha256'] != run['plan_sha256'] or value['raw_sha256'] != plan['raw_sha256'] or
                value['input_cursor'] != plan['input_cursor'] or value['next_cursor'] != plan['next_cursor'] or
                value['is_last'] != plan['is_last'] or value['accepted_rows'] != plan['declared_rows']):
            fail('PAGE_INTEGRITY', '页收据与冻结计划不一致')
        pages.append(value)
    if sum(p['accepted_rows'] for p in pages) != run['accepted_rows'] or sum(p['raw_bytes'] for p in pages) != run['accepted_bytes']:
        fail('PAGE_INTEGRITY', '已接受计数与收据不一致')
    return pages


def collect_pages(var, run):
    # Publication/merge only. Metadata reads must not decode held-out market rows
    # before data.load_rows has applied the research_access.read_bounds gate.
    pages = collect_receipts(var, run)
    normalized = []
    for value in pages:
        rows = json.loads(blob(var, value['normalized_blob_sha256']))
        if len(rows) != value['accepted_rows'] or any(data.aware(row['ingested_at']) != data.aware(value['received_at']) for row in rows):
            fail('PAGE_INTEGRITY', '规范化页与接收事实不一致')
        normalized.append(rows)
    return pages, normalized


def make_lineage(source, run, pages, rows):
    value = {'schema_version': 1, 'run_id': run['id'], 'source_version_id': run['spec']['source_version_id'], 'scope_id': run['spec']['scope_id'], 'run_kind': run['spec']['run_kind'], 'source_sha256': run['source_sha256'], 'plan_sha256': run['plan_sha256'], 'receipts_sha256': digest(pages), 'parent_dataset_id': run['spec']['parent_dataset_id'], 'parent_sha256': run['parent_sha256'], 'normalized_rows_sha256': facts_hash(rows), 'business_rows_sha256': content_rows_hash(rows), 'reference_sha256': source['spec']['reference_sha256'], 'converter_sha256': run['converter_sha256'], 'qualification': 'UNKNOWN'}
    value['publish_identity'] = digest(value)
    return value


def verify_dataset_lineage(var_dir, dataset):
    lineage = dataset['paged_ingestion_lineage']
    run = get_run(var_dir, lineage['run_id'])
    source = read(var_dir, 'page_sources', run['spec']['source_version_id'])
    pages = collect_receipts(var_dir, run)
    intent = run.get('publication_intent')
    if (not intent or intent['dataset_id'] != dataset['id'] or intent['lineage'] != lineage or
            dataset['manifest'].get('paged_ingestion_lineage') != lineage or
            lineage['source_sha256'] != digest(source) or lineage['receipts_sha256'] != digest(pages) or
            lineage['plan_sha256'] != run['plan_sha256'] or lineage['parent_sha256'] != run['parent_sha256'] or
            lineage['source_version_id'] != run['spec']['source_version_id'] or
            lineage['publish_identity'] != digest({k: v for k, v in lineage.items() if k != 'publish_identity'})):
        fail('PAGE_INTEGRITY', '分页运行到快照的固定血缘不符')
    if dataset.get('publication_ref') != intent['publication_ref']:
        fail('PAGE_INTEGRITY', '分页发布引用与固定意图不同')
    return lineage


def verify_dataset_rows(var_dir, dataset, rows):
    lineage = verify_dataset_lineage(var_dir, dataset)
    if facts_hash(rows) != lineage['normalized_rows_sha256'] or content_rows_hash(rows) != lineage['business_rows_sha256']:
        fail('PAGE_INTEGRITY', '完整快照行与固定分页事实不符')


def finish_publication(var, run):
    intent = run['publication_intent']
    if not intent:
        fail('PAGE_PUBLICATION_MISSING', '尚无已提交发布意图')
    existing = read(var, 'page_publication_receipts', run['id'], optional=True)
    if existing:
        if existing['publish_identity'] != intent['lineage']['publish_identity'] or existing['dataset_id'] != intent['dataset_id']:
            fail('PAGE_INTEGRITY', '成功收据与意图不一致')
        metadata = data.get_dataset_manifest(var, existing['dataset_id'], allow_withdrawn=True)
        verify_dataset_lineage(var, metadata)
        verify_publication(var, existing['publication_ref'])
        return {**existing, 'duplicate': True}
    recover_publications(var)
    metadata = data.get_dataset_manifest(var, intent['dataset_id'], allow_withdrawn=True)
    verify_dataset_lineage(var, metadata)
    verify_publication(var, intent['publication_ref'])
    with database(var) as c:
        current = get_run(var, run['id'])
        if current['publication_intent'] != intent:
            fail('PAGE_INTEGRITY', '发布恢复意图变化')
        head = read(var, 'page_heads', head_id(run['spec']), optional=True)
        # Serialized publish refuses later new heads until this intent is receipted.
        if head and head.get('pending_run_id') not in (None, run['id']):
            fail('PAGE_HEAD_CONFLICT', '其他运行占据范围头')
        coverage = intent['coverage']
        result = {'id': run['id'], 'run_id': run['id'], 'publish_identity': intent['lineage']['publish_identity'], 'dataset_id': intent['dataset_id'], 'publication_ref': intent['publication_ref'], 'created_at': now(), 'coverage': coverage, 'correction_seq': intent['correction_seq'], 'qualification': 'UNKNOWN', 'coverage_semantics': 'DECLARED_CONTIGUOUS_CALENDAR_RANGE_NOT_VERIFIED_MARKET_COVERAGE'}
        put(c, 'page_publication_receipts', result)
        current.update(status='PUBLISHED', finished_at=now(), error_code=None)
        put(c, 'page_runs', current, update=True)
        new_head = {'id': head_id(run['spec']), 'dataset_id': intent['dataset_id'], 'run_id': run['id'], 'coverage': coverage, 'correction_seq': intent['correction_seq'], 'pending_run_id': None}
        put(c, 'page_heads', new_head, update=head is not None)
    _fault('after_publication_receipt')
    return {**result, 'duplicate': False}


@router.post('/data/paged-runs/{run_id}/publish', status_code=201)
@coordinated_mutation
def publish_run(run_id: str, request: Request):
    var = request.app.state.var_dir
    run = get_run(var, run_id)
    if run['publication_intent']:
        return finish_publication(var, run)
    source = eligible(var, run)
    if run['status'] != 'READY_TO_PUBLISH':
        fail('PAGE_NOT_READY', '只有完整确认的运行可以发布')
    if run['converter_sha256'] != raw_inputs.converter_hash():
        fail('PAGE_CONVERTER_CHANGED', '规范化代码已改变，不能在旧运行上继续发布')
    pages, normalized = collect_pages(var, run)
    parent_rows = []
    if run['spec']['parent_dataset_id']:
        parent = data.get_dataset_manifest(var, run['spec']['parent_dataset_id'])
        if parent['content_sha256'] != run['parent_sha256']:
            fail('PAGE_PARENT_CONFLICT', '父快照摘要变化')
        parent_rows = data.load_rows(var, parent['id'], include_revisions=True, include_excluded=True)
    reference = get_reference(var, source['spec']['reference_version_id'])
    rows = build_rows(source, reference, run, normalized, parent_rows)
    lineage = make_lineage(source, run, pages, rows)
    with database(var) as c:
        current = get_run(var, run_id)
        eligible(var, current)
        if current['status'] != 'READY_TO_PUBLISH' or current['publication_intent']:
            fail('PAGE_VERSION_CONFLICT', '发布运行状态已改变')
        head = read(var, 'page_heads', head_id(run['spec']), optional=True)
        if head and head.get('pending_run_id'):
            fail('PAGE_PUBLICATION_PENDING', '父范围存在待恢复发布，请先完成原运行')
        validate_range(run['spec'], head)
        coverage = {'start_date': run['spec']['start_date'], 'end_date': run['spec']['end_date']}
        correction_seq = 0 if not head else head['correction_seq']
        if head:
            coverage['start_date'] = head['coverage']['start_date']
            if run['spec']['run_kind'] == 'CORRECTION':
                coverage = head['coverage']
                correction_seq += 1
        snapshot = data.publish_dataset(request, data.DatasetImport(name=run['spec']['name'], source=source['spec']['source'], license=source['spec']['license'], synthetic=source['spec']['synthetic'], reference_version_id=source['spec']['reference_version_id'], rows=[data.DailyBar.model_validate({k: v for k, v in row.items() if k in data.DailyBar.model_fields}) for row in rows]), paged_ingestion_lineage=lineage)
        current.update(status='PUBLISHING', publication_intent={'dataset_id': snapshot['id'], 'publication_ref': snapshot['publication_ref'], 'lineage': lineage, 'coverage': coverage, 'correction_seq': correction_seq})
        put(c, 'page_runs', current, update=True)
        pending_head = {**(head or {'id': head_id(run['spec']), 'dataset_id': None, 'coverage': None, 'correction_seq': 0}), 'pending_run_id': run_id}
        put(c, 'page_heads', pending_head, update=head is not None)
        _fault('before_publication_commit')
    _fault('after_publication_commit')
    return finish_publication(var, get_run(var, run_id))


class RunControl(Strict):
    expected_state: str
    expected_sha256: str = Field(pattern=SHA)
    reason: str = Field(min_length=1, max_length=1000)


def control(var, run_id, body, action):
    identity = {'run_id': run_id, 'action': action, **body.model_dump()}
    identifier = 'pagecontrol_' + digest(identity)[:24]
    existing = read(var, 'page_controls', identifier, optional=True)
    if existing:
        return {**existing, 'duplicate': True}
    with database(var) as c:
        run = get_run(var, run_id)
        if digest(run) != body.expected_sha256 or run['status'] != body.expected_state:
            fail('PAGE_VERSION_CONFLICT', '控制请求版本不符')
        if action == 'cancel':
            if run['status'] in ('PUBLISHED', 'PUBLISHING', 'CANCELLED', 'FAILED'):
                fail('PAGE_CONTROL_CONFLICT', '当前状态不能取消')
            run.update(status='CANCELLED', finished_at=now())
        elif action == 'pause':
            if run['status'] != 'RECEIVING' or run['processing_attempts'] >= run['spec']['max_attempts']:
                fail('PAGE_CONTROL_CONFLICT', '只有仍有处理预算的接收中运行可以主动暂停')
            run.update(status='WAITING', error_code='PAGE_OPERATOR_PAUSED')
        elif action == 'resume':
            eligible(var, run)
            if (run['status'] != 'WAITING' or run.get('error_code') not in ('PAGE_OPERATOR_PAUSED', 'PARQUET_TIMEOUT') or
                    run['processing_attempts'] >= run['spec']['max_attempts'] or
                    run['accepted_bytes'] >= run['spec']['max_raw_bytes'] or
                    run['next_sequence'] >= len(run['spec']['pages'])):
                fail('PAGE_CONTROL_CONFLICT', '只能恢复主动暂停或已知解码超时且仍有原预算的运行；不能恢复终态或重置额度')
            run.update(status='RECEIVING', error_code=None)
        else:
            fail('PAGE_CONTROL_CONFLICT', '未知运行控制动作')
        put(c, 'page_runs', run, update=True)
        result = {'id': identifier, 'identity': identity, 'run_id': run_id, 'status': run['status'], 'run_sha256': digest(run), 'created_at': now(), 'automatic_resume': False}
        put(c, 'page_controls', result)
    return result


@router.post('/data/paged-runs/{run_id}/cancel')
@coordinated_mutation
def cancel_run(run_id: str, body: RunControl, request: Request):
    return control(request.app.state.var_dir, run_id, body, 'cancel')


@router.post('/data/paged-runs/{run_id}/resume')
@coordinated_mutation
def resume_run(run_id: str, body: RunControl, request: Request):
    return control(request.app.state.var_dir, run_id, body, 'resume')


@router.post('/data/paged-runs/{run_id}/pause')
@coordinated_mutation
def pause_run(run_id: str, body: RunControl, request: Request):
    return control(request.app.state.var_dir, run_id, body, 'pause')
