"""Human material findings, never license approval or runtime admission."""
from datetime import datetime, timezone
from typing import Literal

from fastapi import APIRouter, HTTPException, Query, Request
from pydantic import Field, field_validator, model_validator

from . import paper_forward as paper, data_continuity as paging
from .admission import coordinated_mutation
from .core import database, digest

router = APIRouter()
TOPICS = {'HOLDER', 'MARKET_READ', 'LOCAL_STORAGE', 'LOCAL_PAPER_USE', 'VALIDITY'}
BOUNDARY = {'authorization_status':'UNVERIFIED', 'material_authenticity':'UNVERIFIED',
    'reviewer_identity_scope':'LOCAL_OWNER_TOKEN_NOT_VERIFIED_HUMAN',
    'is_admission_token':False, 'real_shadow_start':'BLOCKED', **paper.BOUNDARIES}


def require(condition, code, message='材料审阅条件不满足，未授予任何权限', status=409):
    if not condition: paper.fail(code, message, status)


class Anchor(paper.Strict):
    start: int = Field(ge=0, le=65536, strict=True)
    end: int = Field(ge=1, le=65536, strict=True)
    quote: str = Field(min_length=1, max_length=2000)

    @model_validator(mode='after')
    def valid(self):
        if self.end <= self.start or not self.quote.strip(): raise ValueError('原文字符区间或引用无效')
        return self


class Finding(paper.Strict):
    topic: Literal['HOLDER', 'MARKET_READ', 'LOCAL_STORAGE', 'LOCAL_PAPER_USE', 'VALIDITY']
    assessment: Literal['SUPPORTS_REQUESTED_SCOPE', 'UNCLEAR', 'CONTRADICTS_REQUESTED_SCOPE']
    anchor: Anchor | None = None
    note: str = Field(min_length=1, max_length=1000)

    @model_validator(mode='after')
    def valid(self):
        if not self.note.strip() or self.assessment != 'UNCLEAR' and self.anchor is None:
            raise ValueError('说明不能为空；支持或矛盾发现必须有精确原文引用')
        return self


class ReviewInput(paper.Strict):
    assertion: Literal['RECORD_FINDINGS_NOT_AUTHORIZATION']
    expected_packet_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    requested_use: Literal['LOCAL_PAPER_DAILY']
    valid_from: datetime
    valid_until: datetime
    findings: list[Finding] = Field(min_length=5, max_length=5)

    @field_validator('valid_from', 'valid_until', mode='before')
    @classmethod
    def explicit_time_text(cls, value):
        if not isinstance(value, str) or 'T' not in value:
            raise ValueError('期限须为明确带时区的ISO日期时间文本，不接受数字时间戳')
        try: parsed = datetime.fromisoformat(value)
        except ValueError: raise ValueError('期限日期时间文本无效') from None
        if parsed.tzinfo is None or parsed.utcoffset() is None: raise ValueError('期限必须带时区')
        return value

    @field_validator('valid_from', 'valid_until')
    @classmethod
    def aware_time(cls, value):
        if value.tzinfo is None or value.utcoffset() is None: raise ValueError('期限必须带时区')
        return value.astimezone(timezone.utc)

    @model_validator(mode='after')
    def valid(self):
        if self.valid_until <= self.valid_from or {f.topic for f in self.findings} != TOPICS:
            raise ValueError('期限必须起止有序，五项审阅不可重复或缺失')
        return self


class WithdrawInput(paper.Strict):
    expected_review_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')
    reason: str = Field(min_length=1, max_length=1000)

    @field_validator('reason')
    @classmethod
    def reason_text(cls, value):
        if not value.strip(): raise ValueError('撤回原因不能为空白')
        return value


def materials(var, plan):
    source, state = paging.source_state(var, plan['content']['spec']['source_version_id'])
    evidence = source['spec'].get('license_evidence'); receipt = source.get('license_evidence_receipt')
    require(evidence is not None and receipt is not None, 'PAPER_LICENSE_MATERIAL_MISSING')
    packet_sha = digest(evidence); text_sha = digest(evidence['text'].encode('utf-8'))
    require(receipt['packet_sha256'] == packet_sha and receipt['text_sha256'] == text_sha
        and receipt['recorded_at'] == source['created_at'], 'PAPER_LICENSE_MATERIAL_INTEGRITY')
    require(plan['content']['bindings']['source_sha256'] == digest(source), 'PAPER_LICENSE_SOURCE_CHANGED')
    bindings = {'plan_sha256':plan['sha256'], 'source_version_id':source['id'], 'source_sha256':digest(source),
        'source_event_id':state['event_id'], 'packet_sha256':packet_sha, 'text_sha256':text_sha,
        'material_recorded_at':receipt['recorded_at']}
    return source, state, evidence['text'], bindings


def check_anchors(body, text):
    for finding in body.findings:
        anchor = finding.anchor
        if anchor:
            require(anchor.end <= len(text) and text[anchor.start:anchor.end] == anchor.quote,
                'PAPER_LICENSE_ANCHOR_MISMATCH', '引用须等于登记原文的Unicode字符切片，不自动修补或模糊匹配', 422)


def withdrawal(c, plan_id, review_id):
    rows = [paper.read(c, r[0], 'LICENSE_REVIEW_WITHDRAWAL') for r in c.execute(
        "SELECT id FROM paper_forward_preparations WHERE parent_id=? AND kind='LICENSE_REVIEW_WITHDRAWAL'", (plan_id,))]
    found = [r for r in rows if r['content']['review_id'] == review_id]
    require(len(found) <= 1, 'PAPER_LICENSE_REVIEW_INTEGRITY')
    return found[0] if found else None


def current_view(var, plan, record, revoked, requested_use):
    body = ReviewInput.model_validate(record['content']['request']); checked_at = paper.clock(); issues = []
    if revoked: issues.append('REVIEW_WITHDRAWN')
    if requested_use != body.requested_use: issues.append('PURPOSE_OUT_OF_SCOPE')
    now = paging.data.aware(checked_at)
    if now < body.valid_from: issues.append('REVIEW_NOT_YET_EFFECTIVE')
    if now >= body.valid_until: issues.append('REVIEW_EXPIRED')
    assessments = {f.assessment for f in body.findings}
    if 'UNCLEAR' in assessments: issues.append('FINDINGS_NEED_EVIDENCE')
    if 'CONTRADICTS_REQUESTED_SCOPE' in assessments: issues.append('FINDINGS_CONTRADICT_SCOPE')
    try:
        source, state, text, bindings = materials(var, plan)
        check_anchors(body, text)
        if bindings != record['content']['bindings']: issues.append('SOURCE_OR_MATERIAL_CHANGED')
        if state['state'] != 'ACTIVE': issues.append('SOURCE_WITHDRAWN')
        if state['expired']: issues.append('SOURCE_EXPIRED')
        if body.valid_until > paging.data.aware(source['spec']['expires_at']): issues.append('REVIEW_EXCEEDS_SOURCE_EXPIRY')
    except HTTPException as exc:
        issues.append(exc.detail.get('code', 'PAPER_LICENSE_MATERIAL_UNAVAILABLE') if isinstance(exc.detail, dict) else 'PAPER_LICENSE_MATERIAL_UNAVAILABLE')
    return {'record':record, 'withdrawal':revoked,
        'current':{'checked_at':checked_at, 'requested_use':requested_use, 'issues':sorted(set(issues)),
            'document_state':'BLOCKED' if issues else 'READY_FOR_EXTERNAL_VERIFICATION', **BOUNDARY},
        'history_is_not_current_authorization':True,
        'retry_semantics':'SAME_KEY_REPLAYS_HISTORY_GET_RECHECKS_CURRENT_MATERIALS', **BOUNDARY}


@router.post('/paper-forward-plans/{plan_id}/license-reviews', status_code=201)
@coordinated_mutation
def create_review(plan_id: str, body: ReviewInput, request: Request):
    paper.owner(request); var = request.app.state.var_dir
    with database(var) as c: plan = paper.read(c, plan_id, 'PLAN')
    source, state, text, bindings = materials(var, plan)
    require(state['state'] == 'ACTIVE' and not state['expired'], 'PAPER_LICENSE_SOURCE_INACTIVE')
    require(bindings['source_event_id'] == plan['content']['bindings']['source_event_id'], 'PAPER_LICENSE_PLAN_STALE')
    require(body.expected_packet_sha256 == bindings['packet_sha256'], 'PAPER_LICENSE_PACKET_MISMATCH')
    require(body.valid_until <= paging.data.aware(source['spec']['expires_at']), 'PAPER_LICENSE_REVIEW_WINDOW', status=422)
    check_anchors(body, text)
    content = {'schema':'paper-license-findings-v1', 'plan_id':plan_id, 'bindings':bindings,
        'request':body.model_dump(mode='json'), 'reviewed_at':paper.clock(), 'actor_role':request.state.actor,
        'anchor_encoding':'UNICODE_CODE_POINTS_HALF_OPEN_NO_NORMALIZATION',
        'interpretation':'HUMAN_ASSERTION_NOT_SYSTEM_LEGAL_OR_AUTHENTICITY_VERIFICATION',
        'source_is_declared_synthetic':source['spec']['synthetic'],
        'scope':{'requested_use':body.requested_use, 'symbols':plan['content']['spec']['symbols'],
            'frequency':'DAILY', 'execution':'LOCAL_VIRTUAL_CASH_ONLY', 'redistribution':False, 'broker_orders':False}, **BOUNDARY}
    with database(var) as c:
        fresh_plan = paper.read(c, plan_id, 'PLAN')
        _, fresh_state, fresh_text, fresh_bindings = materials(var, fresh_plan)
        require(fresh_bindings == bindings and fresh_state['state'] == 'ACTIVE' and not fresh_state['expired'], 'PAPER_LICENSE_CHANGED_DURING_REVIEW')
        check_anchors(body, fresh_text)
        record = paper.store(c, 'LICENSE_REVIEW', content)
        return current_view(var, plan, record, None, body.requested_use)


@router.get('/paper-forward-plans/{plan_id}/license-reviews')
@coordinated_mutation
def list_reviews(plan_id: str, request: Request, requested_use: str = Query(default='LOCAL_PAPER_DAILY', min_length=1, max_length=80)):
    var = request.app.state.var_dir
    with database(var) as c:
        plan = paper.read(c, plan_id, 'PLAN')
        records = [paper.read(c, r[0], 'LICENSE_REVIEW') for r in c.execute(
            "SELECT id FROM paper_forward_preparations WHERE parent_id=? AND kind='LICENSE_REVIEW' ORDER BY created_at,id", (plan_id,))]
        items = [current_view(var, plan, r, withdrawal(c, plan_id, r['id']), requested_use) for r in records]
    return {'items':items, 'automatic_selection':False, **BOUNDARY}


@router.post('/paper-forward-plans/{plan_id}/license-reviews/{review_id}/withdraw', status_code=201)
@coordinated_mutation
def withdraw_review(plan_id: str, review_id: str, body: WithdrawInput, request: Request):
    paper.owner(request); var = request.app.state.var_dir
    with database(var) as c:
        paper.read(c, plan_id, 'PLAN'); record = paper.read(c, review_id, 'LICENSE_REVIEW')
        require(record['content']['plan_id'] == plan_id, 'PAPER_LICENSE_REVIEW_NOT_FOUND', status=404)
        require(body.expected_review_sha256 == record['sha256'], 'PAPER_LICENSE_REVIEW_CONFLICT')
        old = withdrawal(c, plan_id, review_id)
        if old:
            require(old['content']['request'] == body.model_dump(mode='json'), 'PAPER_LICENSE_REVIEW_ALREADY_WITHDRAWN')
            return {**old, 'duplicate':True, **BOUNDARY}
        return {**paper.store(c, 'LICENSE_REVIEW_WITHDRAWAL', {'plan_id':plan_id, 'review_id':review_id,
            'review_sha256':record['sha256'], 'request':body.model_dump(mode='json'),
            'actor_role':request.state.actor, 'withdrawn_at':paper.clock(), **BOUNDARY}), **BOUNDARY}
