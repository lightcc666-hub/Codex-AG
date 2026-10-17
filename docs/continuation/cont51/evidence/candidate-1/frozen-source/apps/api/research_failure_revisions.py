"""Append-only operator attribution; never changes machine failure or execution facts."""
from __future__ import annotations
import json
import re
from typing import Literal
from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator
from .core import database, db, digest, now
from . import research_failures as failures

router = APIRouter()
CONFIRMATION = 'APPEND_ATTRIBUTION_KEEP_ORIGINAL'
TABLE = 'research_failure_revisions'
COLUMNS = ('id TEXT PRIMARY KEY,failure_id TEXT NOT NULL,sequence INTEGER NOT NULL,'
           'previous_sha256 TEXT NOT NULL,request_key TEXT NOT NULL UNIQUE,request_sha256 TEXT NOT NULL,'
           'payload TEXT NOT NULL,sha256 TEXT NOT NULL,UNIQUE(failure_id,sequence)')
SCHEMA_MARKER = 'research_failure_revisions_schema_initialized'
SCHEMA_MARKER_VALUE = 'research-failure-revisions-v1'
SCOPE = 'OPERATOR_DECLARATION_NOT_MACHINE_VERIFICATION_OR_RETRY_APPROVAL'


def fail(code, message):
    raise HTTPException(409, {'code': code, 'message': message})


def _normalized(sql):
    parts = re.split(r"('(?:''|[^'])*')", sql.strip().rstrip(';'))
    return ''.join(part if i % 2 else re.sub(r'\s+', '', re.sub(r'\bIF\s+NOT\s+EXISTS\b', '', part, flags=re.I)).lower()
                   for i, part in enumerate(parts))


def _objects():
    return {TABLE: f'CREATE TABLE {TABLE}({COLUMNS})', **{
        TABLE+'_'+verb.lower(): f"CREATE TRIGGER {TABLE}_{verb.lower()} BEFORE {verb} ON {TABLE} BEGIN SELECT RAISE(ABORT,'research failure revisions immutable'); END"
        for verb in ('UPDATE', 'DELETE')}}


def validate_schema(c):
    for name, sql in _objects().items():
        row = c.execute('SELECT sql FROM sqlite_master WHERE name=?', (name,)).fetchone()
        if not row or not row[0] or _normalized(row[0]) != _normalized(sql):
            fail('RESEARCH_FAILURE_REVISION_SCHEMA', '修订结构或不可变触发器不匹配')
    triggers = {row[0] for row in c.execute("SELECT name FROM sqlite_master WHERE type='trigger' AND tbl_name=?", (TABLE,))}
    if triggers != {TABLE+'_update', TABLE+'_delete'}:
        fail('RESEARCH_FAILURE_REVISION_SCHEMA', '修订表存在未登记触发器')
    return {'status': 'VALID'}


def apply_schema(c):
    names = {row[0] for row in c.execute('SELECT name FROM sqlite_master')}
    if names.intersection(_objects()):
        return validate_schema(c)
    # A persisted marker means history was already initialized, not a fresh install.
    if 'settings' in names and c.execute('SELECT 1 FROM settings WHERE key=?', (SCHEMA_MARKER,)).fetchone():
        fail('RESEARCH_FAILURE_REVISION_SCHEMA', '已初始化修订历史缺失，禁止补空')
    for sql in _objects().values():
        c.execute(sql)
    return validate_schema(c)


def init_db(var):
    with database(var) as c:
        version = c.execute('PRAGMA user_version').fetchone()[0]
        marker = c.execute('SELECT value FROM settings WHERE key=?', (SCHEMA_MARKER,)).fetchone()
        if marker and marker[0] != SCHEMA_MARKER_VALUE:
            fail('RESEARCH_FAILURE_REVISION_SCHEMA', '修订初始化标记不匹配')
        if version != 0 or marker:
            validate_schema(c)
        else:
            apply_schema(c)
            c.execute('INSERT INTO settings(key,value) VALUES(?,?)', (SCHEMA_MARKER, SCHEMA_MARKER_VALUE))


class EvidenceRef(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    batch_id: str = Field(min_length=1, max_length=200)
    manifest_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')


class RevisionInput(BaseModel):
    model_config = ConfigDict(extra='forbid', strict=True)
    expected_head_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    attribution: str = Field(min_length=3, max_length=2000)
    applicability: str = Field(min_length=3, max_length=2000)
    reason: str = Field(min_length=3, max_length=1000)
    disposition: Literal['ANNOTATED', 'DISPUTED']
    evidence_refs: list[EvidenceRef] = Field(min_length=1, max_length=8)
    confirmation: Literal['APPEND_ATTRIBUTION_KEEP_ORIGINAL']

    @field_validator('attribution', 'applicability', 'reason')
    @classmethod
    def nonblank(cls, value):
        if len(value.strip()) < 3:
            raise ValueError('说明至少需要三个非边缘空白字符')
        return value

    @field_validator('evidence_refs')
    @classmethod
    def unique_refs(cls, refs):
        if len({ref.batch_id for ref in refs}) != len(refs):
            raise ValueError('固定批次引用不可重复')
        return refs


# Identity validation of fixed artifacts only. Never reads dataset rows, checks
# strategy effectiveness, or upgrades the operator statement's authority.
MANIFEST_FIELDS = {'version', 'component', 'baseline_experiment_id', 'baseline_manifest',
    'baseline_manifest_hash', 'baseline_config', 'dataset_id', 'data_hash', 'synthetic',
    'engine_identity', 'candidates', 'evaluation_scope', 'selection_fraction',
    'comparison_method', 'fixed_entry_attribution', 'protected_holdout',
    'final_tail_used_for_candidate_evaluation', 'budgets', 'candidate_parameters',
    'llm_used', 'promotion_allowed', 'created_at'}


def _validate_refs(c, refs):
    for ref in refs:
        row = c.execute('SELECT * FROM research_batches WHERE id=?', (ref['batch_id'],)).fetchone()
        try:
            manifest = json.loads(row['manifest']) if row else None
            valid = (isinstance(manifest, dict) and MANIFEST_FIELDS <= manifest.keys()
                     and digest(manifest) == row['manifest_hash'] == ref['manifest_sha256']
                     and isinstance(manifest['baseline_manifest'], dict)
                     and digest(manifest['baseline_manifest']) == manifest['baseline_manifest_hash']
                     and manifest['baseline_experiment_id'] == row['experiment_id']
                     and isinstance(manifest['baseline_config'], dict)
                     and isinstance(manifest['engine_identity'], dict)
                     and isinstance(manifest['budgets'], dict)
                     and isinstance(manifest['candidates'], list) and bool(manifest['candidates']))
        except (ValueError, TypeError, KeyError, AttributeError):
            valid = False
        if not valid:
            fail('RESEARCH_FAILURE_REVISION_EVIDENCE', '只能引用现有完整且摘要匹配的固定批次清单')


def _base(c, failure_id):
    failures.validate_schema(c)
    row = c.execute('SELECT * FROM research_failure_records WHERE id=?', (failure_id,)).fetchone()
    if not row:
        raise HTTPException(404, {'code': 'RESEARCH_FAILURE_NOT_FOUND', 'message': '失败记录不存在'})
    try:
        payload = json.loads(row['payload'])
        valid = (isinstance(payload, dict) and digest(payload) == row['sha256']
                 and all(payload.get(k) == row[k] for k in ('id', 'batch_id', 'family')))
    except (ValueError, TypeError):
        valid = False
    if not valid:
        fail('RESEARCH_FAILURE_REVISION_INTEGRITY', '原失败摘要或身份不一致')
    return row['sha256']


def view(c, failure_id):
    validate_schema(c)
    base = _base(c, failure_id)
    # A corrupt routing index must not hide a revision from its original chain.
    if c.execute('SELECT COUNT(*) FROM research_failure_revisions').fetchone()[0] > 10000:
        fail('RESEARCH_FAILURE_REVISION_REVIEW_LIMIT', '修订历史超过本轮审查容量')
    if c.execute('SELECT 1 FROM research_failure_revisions r LEFT JOIN research_failure_records f ON f.id=r.failure_id WHERE f.id IS NULL LIMIT 1').fetchone():
        fail('RESEARCH_FAILURE_REVISION_INTEGRITY', '修订引用不存在的原失败')
    for indexed in c.execute('SELECT failure_id,payload FROM research_failure_revisions'):
        try:
            routed = json.loads(indexed['payload'])
            matches = isinstance(routed, dict) and routed.get('failure_id') == indexed['failure_id']
        except (ValueError, TypeError):
            matches = False
        if not matches:
            fail('RESEARCH_FAILURE_REVISION_INTEGRITY', '修订失败身份索引异常')
    head = base
    items = []
    for sequence, row in enumerate(c.execute('SELECT * FROM research_failure_revisions WHERE failure_id=? ORDER BY sequence', (failure_id,)), 1):
        try:
            payload = json.loads(row['payload'])
            req = payload['request']
            body = RevisionInput.model_validate({k: v for k, v in req.items() if k not in ('failure_id', 'actor')})
            expected_keys = {'id', 'failure_id', 'sequence', 'previous_sha256', 'request_key', 'request_sha256',
                             'request', 'base_sha256', 'authority', 'created_at'} | set(body.model_dump())
            valid = (set(payload) == expected_keys and digest(payload) == row['sha256']
                     and all(payload[k] == row[k] for k in ('id', 'failure_id', 'sequence', 'previous_sha256', 'request_key', 'request_sha256'))
                     and payload['failure_id'] == req['failure_id'] == failure_id
                     and type(payload['sequence']) is int and payload['sequence'] == sequence
                     and payload['previous_sha256'] == body.expected_head_sha256 == head
                     and payload['base_sha256'] == base and payload['authority'] == 'OPERATOR_DECLARATION'
                     and isinstance(req['actor'], str) and bool(req['actor'].strip())
                     and isinstance(payload['created_at'], str) and bool(payload['created_at'])
                     and isinstance(payload['request_key'], str) and 0 < len(payload['request_key']) <= 200
                     and bool(payload['request_key'].strip())
                     and digest(req) == payload['request_sha256']
                     and payload['id'] == 'failure_revision_'+digest({'key': payload['request_key'], 'request': req})[:32]
                     and all(payload[k] == v for k, v in body.model_dump().items()))
        except (ValueError, TypeError, KeyError, AttributeError):
            valid = False
        if not valid:
            fail('RESEARCH_FAILURE_REVISION_INTEGRITY', '修订链、摘要或索引字段异常')
        _validate_refs(c, payload['evidence_refs'])
        head = row['sha256']
        items.append({**payload, 'sha256': head})
    return {'failure_id': failure_id, 'base_sha256': base, 'head_sha256': head,
            'current_revision': items[-1] if items else None, 'items': items, 'scope': SCOPE}


def family_reviews(c, records):
    views = {record['id']: view(c, record['id']) for record in records}
    return {'views': views, 'heads': {key: item['head_sha256'] for key, item in views.items()},
            'disputed': any(item['current_revision'] and item['current_revision']['disposition'] == 'DISPUTED'
                            for item in views.values())}


def append_revision(c, failure_id, body: RevisionInput, key, actor):
    """Caller must own BEGIN IMMEDIATE; routes use the shared db coordinator."""
    if not c.in_transaction:
        raise RuntimeError('revision append requires caller transaction')
    if not isinstance(key, str) or not key.strip() or len(key) > 200:
        fail('RESEARCH_FAILURE_REVISION_IDEMPOTENCY_REQUIRED', '需要有界幂等键')
    if not isinstance(actor, str) or not actor.strip():
        fail('RESEARCH_FAILURE_REVISION_ACTOR_REQUIRED', '缺少已认证操作人')
    req = {'failure_id': failure_id, **body.model_dump(), 'actor': actor}
    current = view(c, failure_id)
    prior = c.execute('SELECT * FROM research_failure_revisions WHERE request_key=?', (key,)).fetchone()
    if prior:
        # Validate the original chain even when this key belongs to another failure.
        previous = view(c, prior['failure_id'])
        if prior['request_sha256'] != digest(req):
            fail('IDEMPOTENCY_CONFLICT', '同键不同修订请求')
        return next(item for item in previous['items'] if item['id'] == prior['id'])
    if body.expected_head_sha256 != current['head_sha256']:
        fail('RESEARCH_FAILURE_REVISION_HEAD_CONFLICT', '修订头已变化，请重新读取并确认')
    _validate_refs(c, body.model_dump()['evidence_refs'])
    payload = {'id': 'failure_revision_'+digest({'key': key, 'request': req})[:32],
               'failure_id': failure_id, 'sequence': len(current['items'])+1,
               'previous_sha256': current['head_sha256'], 'request_key': key, 'request_sha256': digest(req),
               'request': req, 'base_sha256': current['base_sha256'], 'authority': 'OPERATOR_DECLARATION',
               'created_at': now(), **body.model_dump()}
    sha = digest(payload)
    c.execute('INSERT INTO research_failure_revisions VALUES(?,?,?,?,?,?,?,?)',
              (payload['id'], failure_id, payload['sequence'], payload['previous_sha256'], key,
               digest(req), json.dumps(payload, ensure_ascii=False), sha))
    return {**payload, 'sha256': sha}


@router.get('/research-failures/{failure_id}/revisions')
def get_revisions(failure_id: str, request: Request):
    with db(request) as c:
        return view(c, failure_id)


@router.post('/research-failures/{failure_id}/revisions', status_code=201)
def revise(failure_id: str, body: RevisionInput, request: Request):
    with db(request) as c:
        return append_revision(c, failure_id, body, request.headers.get('Idempotency-Key'),
                               getattr(request.state, 'actor', None))
