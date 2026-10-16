"""Append-only, API-owned research trial accounting; never a significance test.

SQLite triggers protect ordinary application mutations, not an administrator who
can replace the database. Prior screening counts are declarations, not verified
reconstructions of experiments performed outside this service.
"""
from __future__ import annotations

import json
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from .core import database, digest, now

TERMINAL = {'SUCCEEDED', 'FAILED', 'INTERRUPTED', 'ABANDONED', 'SCREENED_OUT'}


class GovernanceSpec(BaseModel):
    model_config = ConfigDict(extra='forbid')
    candidate_ids: list[str] = Field(min_length=1, max_length=100)
    primary_metric: str = Field(min_length=1, max_length=200)
    search_budget: int = Field(strict=True, ge=1, le=10000)
    prior_screening_attempts: int = Field(strict=True, ge=0, le=10000)
    correction_method: Literal['NO_SIGNIFICANCE_CLAIM']
    rationale: str = Field(min_length=1, max_length=2000)

    @field_validator('candidate_ids')
    @classmethod
    def candidates(cls, values):
        if any(not value.strip() or len(value) > 200 for value in values) or len(set(values)) != len(values):
            raise ValueError('candidate identities must be nonempty, bounded and unique')
        return values

    @model_validator(mode='after')
    def budget(self):
        if self.prior_screening_attempts >= self.search_budget:
            raise ValueError('budget must retain capacity for registered attempts')
        return self


def fail(code, message):
    raise HTTPException(409, {'code': code, 'message': message})


def init_db(var):
    with database(var) as c:
        c.executescript('''
        CREATE TABLE IF NOT EXISTS research_governance_protocols(
          owner_id TEXT PRIMARY KEY,payload TEXT NOT NULL,sha256 TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS research_governance_events(
          owner_id TEXT NOT NULL,sequence INTEGER NOT NULL,idempotency_key TEXT NOT NULL,
          request_sha256 TEXT NOT NULL,payload TEXT NOT NULL,sha256 TEXT NOT NULL,
          PRIMARY KEY(owner_id,sequence),UNIQUE(owner_id,idempotency_key),
          FOREIGN KEY(owner_id) REFERENCES research_governance_protocols(owner_id));
        CREATE TRIGGER IF NOT EXISTS governance_protocol_update BEFORE UPDATE ON research_governance_protocols BEGIN SELECT RAISE(ABORT,'governance protocol immutable'); END;
        CREATE TRIGGER IF NOT EXISTS governance_protocol_delete BEFORE DELETE ON research_governance_protocols BEGIN SELECT RAISE(ABORT,'governance protocol retained'); END;
        CREATE TRIGGER IF NOT EXISTS governance_event_update BEFORE UPDATE ON research_governance_events BEGIN SELECT RAISE(ABORT,'governance event immutable'); END;
        CREATE TRIGGER IF NOT EXISTS governance_event_delete BEFORE DELETE ON research_governance_events BEGIN SELECT RAISE(ABORT,'governance event retained'); END;
        ''')


def register_protocol(var, owner_id, spec):
    spec = GovernanceSpec.model_validate(spec).model_dump(mode='json')
    if not isinstance(owner_id, str) or not owner_id.strip() or len(owner_id) > 200:
        raise ValueError('invalid owner identity')
    with database(var) as c:
        row = c.execute('SELECT * FROM research_governance_protocols WHERE owner_id=?', (owner_id,)).fetchone()
        if row:
            protocol, _ = _read(c, owner_id)
            if protocol['spec'] != spec:
                fail('GOVERNANCE_PROTOCOL_FROZEN', '研究家族、指标及预算已冻结')
            return protocol
        value = {'owner_id': owner_id, 'spec': spec, 'registered_at': now()}
        c.execute('INSERT INTO research_governance_protocols VALUES(?,?,?)',
                  (owner_id, json.dumps(value, ensure_ascii=False), digest(value)))
        return {**value, 'sha256': digest(value)}


def _read(c, owner_id):
    row = c.execute('SELECT * FROM research_governance_protocols WHERE owner_id=?', (owner_id,)).fetchone()
    if not row:
        fail('GOVERNANCE_PROTOCOL_MISSING', '缺少事前研究协议')
    value = json.loads(row['payload'])
    if digest(value) != row['sha256'] or value['owner_id'] != owner_id:
        fail('GOVERNANCE_INTEGRITY', '协议摘要不一致')
    events, previous = [], row['sha256']
    for number, item in enumerate(c.execute('SELECT * FROM research_governance_events WHERE owner_id=? ORDER BY sequence', (owner_id,)), 1):
        event = json.loads(item['payload'])
        if (item['sequence'] != number or event['sequence'] != number or event['owner_id'] != owner_id
                or event['previous_sha256'] != previous or digest(event) != item['sha256']
                or digest(event['request']) != item['request_sha256']
                or event['idempotency_key'] != item['idempotency_key']):
            fail('GOVERNANCE_INTEGRITY', '尝试账本序号、内容或前序摘要不一致')
        events.append({**event, 'sha256': item['sha256']})
        previous = item['sha256']
    return {**value, 'sha256': row['sha256']}, events


def _append(c, protocol, events, request, key):
    if not isinstance(key, str) or not key.strip() or len(key) > 200:
        raise ValueError('invalid idempotency key')
    for event in events:
        if event['idempotency_key'] == key:
            if event['request'] != request:
                fail('GOVERNANCE_IDEMPOTENCY_CONFLICT', '同幂等键对应不同请求')
            return event
    event = {'owner_id': protocol['owner_id'], 'sequence': len(events) + 1,
             'previous_sha256': events[-1]['sha256'] if events else protocol['sha256'],
             'idempotency_key': key, 'request': request, 'recorded_at': now()}
    c.execute('INSERT INTO research_governance_events VALUES(?,?,?,?,?,?)',
              (protocol['owner_id'], event['sequence'], key, digest(request),
               json.dumps(event, ensure_ascii=False, allow_nan=False), digest(event)))
    return {**event, 'sha256': digest(event)}


def record_attempt(var, owner_id, attempt_id, candidate_id, stage, status, details, idempotency_key):
    """Trusted API lifecycle hook. Worker retries use the same logical attempt ID.

    New parameter searches need distinct attempt IDs; prior screening declarations
    also consume budget. Details must be JSON and may hold errors/negative results.
    """
    if not isinstance(attempt_id, str) or not attempt_id.strip() or len(attempt_id) > 200:
        raise ValueError('invalid attempt identity')
    if stage not in {'SCREENING', 'DEVELOPMENT', 'FINAL'} or status not in TERMINAL | {'REGISTERED', 'RUNNING'}:
        raise ValueError('invalid attempt stage or status')
    details = json.loads(json.dumps(details, allow_nan=False))
    if not isinstance(details, dict):
        raise ValueError('details must be an object')
    request = {'kind': 'ATTEMPT', 'attempt_id': attempt_id, 'candidate_id': candidate_id,
               'stage': stage, 'status': status, 'details': details}
    with database(var) as c:
        protocol, events = _read(c, owner_id)
        if any(e['idempotency_key'] == idempotency_key for e in events):
            return _append(c, protocol, events, request, idempotency_key)
        if candidate_id not in protocol['spec']['candidate_ids']:
            fail('GOVERNANCE_CANDIDATE_UNKNOWN', '候选不属于事前登记家族')
        attempts = {e['request']['attempt_id']: e['request'] for e in events if e['request']['kind'] == 'ATTEMPT'}
        old = attempts.get(attempt_id)
        if old:
            if old['candidate_id'] != candidate_id or old['stage'] != stage:
                fail('GOVERNANCE_ATTEMPT_IDENTITY', '尝试身份不能更换候选或阶段')
            allowed = {'RUNNING'} | TERMINAL if old['status'] == 'REGISTERED' else TERMINAL if old['status'] == 'RUNNING' else set()
            if status not in allowed and request != old:
                fail('GOVERNANCE_TRANSITION', '尝试状态不允许回退或改写终态')
        else:
            if status != 'REGISTERED':
                fail('GOVERNANCE_REGISTRATION_REQUIRED', '尝试必须先登记再执行')
            if len(attempts) + protocol['spec']['prior_screening_attempts'] >= protocol['spec']['search_budget']:
                fail('GOVERNANCE_BUDGET_EXHAUSTED', '已达到包含前期筛选的搜索预算')
        return _append(c, protocol, events, request, idempotency_key)


def record_report_scope(var, owner_id, reported_candidate_ids, idempotency_key):
    """Persist attempted report filtering, including shrunken comparison families."""
    if (not isinstance(reported_candidate_ids, list) or any(not isinstance(v, str) for v in reported_candidate_ids)
            or len(set(reported_candidate_ids)) != len(reported_candidate_ids)):
        raise ValueError('report scope must contain unique candidate identities')
    with database(var) as c:
        protocol, events = _read(c, owner_id)
        return _append(c, protocol, events, {'kind': 'REPORT_SCOPE', 'reported_candidate_ids': reported_candidate_ids}, idempotency_key)


def summarize(var, owner_id, reported_candidate_ids=None):
    with database(var) as c:
        protocol, events = _read(c, owner_id)
    spec = protocol['spec']
    attempts = {e['request']['attempt_id']: e['request'] for e in events if e['request']['kind'] == 'ATTEMPT'}
    candidates = set(spec['candidate_ids'])
    scope_events = [e for e in events if e['request']['kind'] == 'REPORT_SCOPE']
    reported = set(spec['candidate_ids'] if reported_candidate_ids is None else reported_candidate_ids)
    missing, unknown = sorted(candidates - reported), sorted(reported - candidates)
    absent = sorted(candidates - {a['candidate_id'] for a in attempts.values()})
    reasons = ['NO_VALIDATED_FAMILYWISE_SIGNIFICANCE_TEST', 'FORWARD_AND_REAL_DATA_EFFECTIVENESS_NOT_ESTABLISHED']
    if missing or unknown:
        reasons.append('COMPARISON_FAMILY_CHANGED')
    if absent:
        reasons.append('CANDIDATES_WITHOUT_REGISTERED_ATTEMPTS')
    if any(a['status'] not in TERMINAL for a in attempts.values()):
        reasons.append('ATTEMPTS_UNFINISHED')
    if spec['prior_screening_attempts']:
        reasons.append('PRIOR_SCREENING_COUNT_DECLARED_WITHOUT_ITEMIZED_EVIDENCE')
    return {'protocol': protocol, 'events': events, 'attempts': list(attempts.values()),
            'registered_attempt_count': len(attempts), 'prior_screening_attempts': spec['prior_screening_attempts'],
            'total_trial_count': len(attempts) + spec['prior_screening_attempts'],
            'budget_remaining': spec['search_budget'] - len(attempts) - spec['prior_screening_attempts'],
            'missing_report_candidates': missing, 'unknown_report_candidates': unknown,
            'candidates_without_attempts': absent,
            'historical_scope_changes': [e for e in scope_events if set(e['request']['reported_candidate_ids']) != candidates],
            'event_head_sha256': events[-1]['sha256'] if events else protocol['sha256'],
            'decision': 'INCONCLUSIVE', 'reason_codes': reasons, 'live_authorized': False}
