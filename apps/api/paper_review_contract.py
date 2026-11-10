"""Internal review consistency, never a permission issuer.

Production has no trusted review adapter. Only test assembly may construct
illustrative decisions for the pure validator; even MATCH is unauthenticated.
No request field, environment variable, credential or callback enables trust.
"""
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, StrictBool, StrictInt, ValidationError, field_validator, model_validator

from .core import digest
from .raw_normalization import business_date, timestamp

SHA = Annotated[str, Field(pattern=r'^[a-f0-9]{64}$')]
Text = Annotated[str, Field(min_length=1, max_length=100)]
Time = Annotated[str, Field(min_length=1, max_length=64)]


class Strict(BaseModel):
    model_config = ConfigDict(extra='forbid', frozen=True, strict=True)


class Scope(Strict):
    plan_id: Text
    source_version_id: Text
    run_id: Text
    review_id: Text
    symbols: list[str] = Field(min_length=2, max_length=2)
    requested_use: Literal['LOCAL_PAPER_DAILY'] = 'LOCAL_PAPER_DAILY'
    frequency: Literal['DAILY'] = 'DAILY'
    execution: Literal['LOCAL_VIRTUAL_CASH_ONLY'] = 'LOCAL_VIRTUAL_CASH_ONLY'
    redistribution: StrictBool = False
    broker_orders: StrictBool = False

    @model_validator(mode='after')
    def bounded(self):
        import re
        if self.redistribution or self.broker_orders or self.symbols != sorted(set(self.symbols)) or {s[:2] for s in self.symbols} != {'SH', 'SZ'} or any(
                not re.fullmatch(r'(?:SH\.(?:600|601|603|605)|SZ\.(?:000|001|002|003))[0-9]{3}', s) for s in self.symbols):
            raise ValueError('scope is limited to the fixed two-symbol local paper use')
        return self


class Bindings(Strict):
    plan_sha256: SHA
    source_sha256: SHA
    source_governance_sha256: SHA
    license_packet_sha256: SHA
    license_text_sha256: SHA
    review_sha256: SHA
    review_withdrawal_sha256: SHA | None
    preparation_sha256: SHA
    reference_sha256: SHA
    rules_sha256: SHA
    run_sha256: SHA
    daily_sha256: SHA
    receipts_sha256: SHA
    normalized_rows_sha256: SHA
    originals_sha256: SHA


class Snapshot(Strict):
    schema_version: Literal['paper-review-snapshot-v1'] = 'paper-review-snapshot-v1'
    scope: Scope
    bindings: Bindings
    business_date: str
    decision_cutoff: Time
    source_expires_at: Time
    material_review_valid_from: Time
    material_review_valid_until: Time
    receipt_times: dict[str, Time] = Field(min_length=1, max_length=64)

    @model_validator(mode='after')
    def dates(self):
        business_date(self.business_date)
        cutoff = timestamp(self.decision_cutoff, 'decision_cutoff')
        for key in ('source_expires_at', 'material_review_valid_from', 'material_review_valid_until'):
            timestamp(getattr(self, key), key)
        if cutoff.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat() != self.business_date:
            raise ValueError('cutoff must belong to the business day')
        required = {'SOURCE_REGISTERED', 'PLAN_REGISTERED', 'REFERENCE_RECEIVED', 'RULES_REGISTERED', 'REVIEW_RECORDED', 'WARMUP_RECEIVED'}
        required |= {p + ':' + s for s in self.scope.symbols for p in
                     ('MARKET_DECLARED', 'MARKET_RECEIVED', 'REFERENCE_DECLARED', 'BOUND_REFERENCE_RECEIVED')}
        if not required <= self.receipt_times.keys(): raise ValueError('missing required evidence time')
        for key, value in self.receipt_times.items(): timestamp(value, key)
        return self


class Responsibility(Strict):
    subject_id: Text
    authority_id: Text
    authority_basis_sha256: SHA
    policy_sha256: SHA


class Decision(Strict):
    decision_id: Text
    revision: StrictInt = Field(ge=1)
    previous_decision_sha256: SHA | None
    snapshot_sha256: SHA
    scope: Scope
    responsible_subject: Text
    authority_id: Text
    authority_basis_sha256: SHA
    policy_sha256: SHA
    valid_from: Time
    valid_until: Time
    recorded_at: Time
    revocation_revision: StrictInt = Field(ge=1)

    @field_validator('valid_from', 'valid_until', 'recorded_at')
    @classmethod
    def zoned(cls, value):
        timestamp(value, 'review_time'); return value


class CurrentReview(Strict):
    decision_id: Text
    revision: StrictInt = Field(ge=1)
    decision_sha256: SHA
    revocation_revision: StrictInt = Field(ge=1)
    revoked: StrictBool
    source_governance_sha256: SHA
    checked_at: Time


def validate_review(decision, current, snapshot, responsibility, checked_at):
    """Check supplied facts, not their authenticity; this never grants access."""
    issues = []
    for key, value in [('DECISION', decision), ('CURRENT_REVIEW', current), ('SNAPSHOT', snapshot), ('RESPONSIBILITY', responsibility)]:
        if value is None: issues.append(key + '_UNAVAILABLE')
    snapshot_sha = None
    if not issues:
        try:
            s = Snapshot.model_validate(snapshot); d = Decision.model_validate(decision)
            c = CurrentReview.model_validate(current); r = Responsibility.model_validate(responsibility)
            now = timestamp(checked_at, 'checked_at'); cutoff = timestamp(s.decision_cutoff, 'cutoff')
            snapshot_sha = digest(s.model_dump(mode='json'))
            if d.snapshot_sha256 != snapshot_sha: issues.append('REVIEW_SNAPSHOT_MISMATCH')
            if d.scope != s.scope: issues.append('REVIEW_SCOPE_MISMATCH')
            if (d.responsible_subject, d.authority_id, d.authority_basis_sha256, d.policy_sha256) != (
                    r.subject_id, r.authority_id, r.authority_basis_sha256, r.policy_sha256): issues.append('REVIEW_RESPONSIBILITY_MISMATCH')
            if d.revision == 1 and d.previous_decision_sha256 is not None or d.revision > 1 and d.previous_decision_sha256 is None:
                issues.append('REVIEW_REVISION_PARENT_INVALID')
            if c.decision_id != d.decision_id or c.revision != d.revision or c.decision_sha256 != digest(d.model_dump(mode='json')):
                issues.append('CURRENT_DECISION_MISMATCH')
            if c.revocation_revision != d.revocation_revision: issues.append('REVIEW_REVOCATION_VERSION_MISMATCH')
            if c.revoked or s.bindings.review_withdrawal_sha256 is not None: issues.append('REVIEW_WITHDRAWN')
            if c.source_governance_sha256 != s.bindings.source_governance_sha256: issues.append('REVIEW_SOURCE_GENERATION_MISMATCH')
            if timestamp(c.checked_at, 'current_checked_at') != now: issues.append('CURRENT_REVIEW_NOT_RECHECKED')
            start = timestamp(d.valid_from, 'valid_from'); end = timestamp(d.valid_until, 'valid_until')
            if not start <= cutoff <= now < end: issues.append('REVIEW_OUTSIDE_VALIDITY')
            # These are registered/declarative limits, not verified provider rights.
            if not timestamp(s.material_review_valid_from, 'material_review_valid_from') <= start < end <= min(
                    timestamp(s.material_review_valid_until, 'material_review_valid_until'),
                    timestamp(s.source_expires_at, 'source_expires_at')):
                issues.append('REVIEW_EXCEEDS_REGISTERED_WINDOW')
            if timestamp(d.recorded_at, 'recorded_at') > cutoff: issues.append('REVIEW_RECORDED_AFTER_CUTOFF')
            if now.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat() != s.business_date:
                issues.append('HISTORICAL_CHECK_NOT_FORWARD')
            for key, value in s.receipt_times.items():
                if timestamp(value, key) > cutoff: issues.append('EVIDENCE_AFTER_CUTOFF:' + key)
        except (ValidationError, HTTPException, TypeError, ValueError):
            issues.append('REVIEW_CONTRACT_INVALID')
    return {'status': 'MISMATCH' if issues else 'MATCH_UNAUTHENTICATED', 'issues': sorted(set(issues)),
            'snapshot_sha256': snapshot_sha, 'authorized': False, 'authority_verified': False,
            'is_admission_token': False}


def server_snapshot(plan, candidate, evidence, temporal):
    """Only called with server-resolved material evidence, never request proofs."""
    try:
        source = evidence['source']; review = evidence['review']; daily = evidence['daily']
        return Snapshot(scope=Scope(plan_id=plan['id'], source_version_id=source['id'],
            run_id=daily['run']['id'], review_id=review['id'], symbols=plan['content']['spec']['symbols'],
            requested_use=candidate['requested_use']), bindings=Bindings(
            plan_sha256=plan['sha256'], source_sha256=source['sha256'],
            source_governance_sha256=digest(source['governance']),
            license_packet_sha256=source['license_packet']['packet_sha256'],
            license_text_sha256=source['license_packet']['text_sha256'], review_sha256=review['sha256'],
            review_withdrawal_sha256=review['withdrawal_sha256'],
            preparation_sha256=digest(evidence['preparation_bindings']), reference_sha256=evidence['reference']['sha256'],
            rules_sha256=evidence['rules']['sha256'], run_sha256=daily['run']['sha256'], daily_sha256=digest(daily),
            receipts_sha256=digest(daily['receipts']), normalized_rows_sha256=daily['normalized_rows_sha256'],
            originals_sha256=digest(evidence['explicit_originals'])), business_date=candidate['business_date'],
            decision_cutoff=temporal['decision_cutoff'],
            source_expires_at=source['expires_at'], material_review_valid_from=review['valid_from'],
            material_review_valid_until=review['valid_until'],
            receipt_times={item['kind']: item['at'] for item in temporal['checks']}).model_dump(mode='json')
    except (KeyError, TypeError, ValueError, HTTPException):
        return None


def resolve_current_review(snapshot, checked_at):
    """Production adapter is deliberately unavailable, with no injectable switch."""
    try:
        checked = Snapshot.model_validate(snapshot).model_dump(mode='json')
        timestamp(checked_at, 'checked_at')
    except (ValidationError, TypeError, ValueError, HTTPException):
        checked = None
    result = validate_review(None, None, checked, None, checked_at)
    return {'status': 'UNAVAILABLE', 'issuer_configured': False, 'is_admission_token': False,
            'authorized': False, 'snapshot': checked, 'snapshot_sha256': digest(checked) if checked else None,
            'contract_check': result,
            'missing_mechanisms': ['TRUSTED_REVIEW_ADAPTER', 'RESPONSIBLE_AUTHORITY_AND_POLICY'],
            'meaning': 'STRUCTURAL_CONSISTENCY_NEVER_PROVES_PROVIDER_PERMISSION'}
