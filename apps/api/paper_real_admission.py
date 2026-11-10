"""Stored-evidence real-paper eligibility and creation-before-write boundary.

No trusted review issuer or real-material ledger path exists yet. This module
actually checks the inputs but cannot issue permission, create a session, or
call an execution gateway. Local declarations and tests are not authorization.
"""
from datetime import date
from pathlib import Path
import sqlite3
from typing import Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, HTTPException, Query, Request, Response
from pydantic import Field, ValidationError, field_validator

from . import data, data_continuity as paging, paper_daily, paper_forward as paper
from . import paper_license_review as licensing, raw_inputs, raw_normalization, paper_review_contract as review_contract
from .admission import coordinated_mutation
from .core import database, digest
from .portfolio_research import read_object
from .portfolio_engine import RuleSet
from .raw_preview import EXPLICIT_FIELDS

router = APIRouter()
TZ = ZoneInfo('Asia/Shanghai')
BLOCKERS = ['TRUSTED_LICENSE_REVIEW_UNAVAILABLE', 'REFERENCE_RULE_ACTION_AUTHORITY_UNVERIFIED',
            'REAL_PAPER_LEDGER_NOT_CONNECTED']


class Candidate(paper.Strict):
    run_id: str = Field(pattern=r'^pagerun_[a-f0-9]{32}$')
    business_date: date
    review_id: str | None = Field(default=None, pattern=r'^pp_license_review_[a-f0-9]{24}$')
    requested_use: Literal['LOCAL_PAPER_DAILY'] = 'LOCAL_PAPER_DAILY'

    @field_validator('business_date', mode='before')
    @classmethod
    def explicit_business_day(cls, value):
        raw_normalization.business_date(value)
        return value


class SessionRequest(Candidate):
    expected_readiness_sha256: str = Field(pattern=r'^[a-f0-9]{64}$')


def temporal_checks(stamps, cutoff, checked_at, business_date):
    """Pure checks of exact stored timestamps; no truth/permission is inferred."""
    end = raw_normalization.timestamp(cutoff, 'cutoff')
    observed = raw_normalization.timestamp(checked_at, 'checked_at')
    issues = []
    if observed < end: issues.append('DECISION_CUTOFF_NOT_REACHED')
    if observed.astimezone(TZ).date().isoformat() != business_date:
        issues.append('HISTORICAL_CHECK_NOT_FORWARD')
    checks = []
    for kind, value in sorted(stamps.items()):
        try:
            parsed = raw_normalization.timestamp(value, kind)
            late = parsed > end
            checks.append({'kind': kind, 'at': parsed.isoformat(), 'status': 'FAIL' if late else 'PASS'})
            if late: issues.append(kind.split(':')[0] + '_AFTER_CUTOFF')
        except HTTPException:
            checks.append({'kind': kind, 'at': None, 'status': 'FAIL'})
            issues.append(kind.split(':')[0] + '_TIME_MISSING_OR_INVALID')
    return {'status': 'BLOCKED' if issues else 'PASS', 'decision_cutoff': end.isoformat(),
            'checks': checks, 'issues': sorted(set(issues)),
            'meaning': 'LOCAL_RECEIPT_OR_DECLARED_TIME_NOT_PROVIDER_FIRST_AVAILABILITY',
            'provider_first_availability_verified': False}


def identity():
    names = ['paper_real_admission.py', 'paper_license_review.py', 'raw_preview.py', 'portfolio_research.py', 'paper_review_contract.py']
    return digest({'preparation_engine': paper.engine_identity(),
                   'admission_code': {n: digest(Path(__file__).with_name(n).read_bytes()) for n in names}})


def rule_checks(content, symbols, business_date, cutoff):
    """Coverage/availability only, deliberately separate from rule authority."""
    rules = RuleSet.model_validate(content); day = date.fromisoformat(business_date)
    checks = []; issues = []
    for symbol in symbols:
        matching = [r for r in rules.rules if symbol in r.symbols and r.effective_from <= day < r.effective_to]
        code = None
        if len(matching) != 1: code = 'RULE_COVERAGE_MISSING_OR_AMBIGUOUS'
        elif data.aware(matching[0].available_at) > data.aware(cutoff): code = 'RULE_DECLARED_AFTER_CUTOFF'
        if code: issues.append(code)
        checks.append({'symbol': symbol, 'matching_rules': len(matching), 'status': 'FAIL' if code else 'PASS',
                       'rule_sha256': digest(matching[0].model_dump(mode='json')) if len(matching) == 1 else None,
                       'declared_available_at': matching[0].available_at.isoformat() if len(matching) == 1 else None})
    return {'checks': checks, 'issues': sorted(set(issues)), 'authority': 'UNVERIFIED'}


def explicit_inputs(var, daily):
    evidence = []
    for receipt in daily.get('receipts', []):
        raw = raw_inputs.read_record(var, 'raw_files', receipt['raw_file_id'])
        if raw['size_bytes'] > paper_daily.MAX_DAILY_RAW_BYTES:
            paper.fail('PAPER_DAILY_RAW_BUDGET', '原件超过逐日检查预算')
        content = raw_inputs.read_blob(var, raw['raw_sha256'], paper_daily.MAX_DAILY_RAW_BYTES)
        if len(content) != raw['size_bytes'] or raw['raw_sha256'] != receipt['raw_sha256']:
            paper.fail('RAW_INTEGRITY', '原件与每日回执不一致')
        rows = []
        for row in raw_normalization.read_rows(content, raw['format']):
            if len(rows) >= 2 or not isinstance(row, dict):
                paper.fail('PAPER_DAILY_SCOPE_LIMIT', '每日仅允许两证券原始行')
            if any(k not in row or row[k] in (None, '') for k in EXPLICIT_FIELDS):
                paper.fail('EXPLICIT_DAILY_FIELDS_REQUIRED', '实际日线须明确状态、复权、公司行为与事件时间，不能使用默认事实')
            rows.append(row)
        evidence.append({'raw_file_id': raw['id'], 'raw_sha256': digest(content),
                         'row_count': len(rows), 'explicit_fields': sorted(EXPLICIT_FIELDS)})
    return evidence


def assess(var, plan, candidate, checked_at):
    """Re-resolve stored facts. Returned digest is a comparison, never a grant."""
    spec = plan['content']['spec']; day = candidate['business_date']
    cutoff = day + 'T' + spec['signal_time'] + ':00+08:00'
    issues = []; evidence = {'plan_id': plan['id'], 'plan_sha256': plan['sha256']}
    stamps = {key: None for key in ['SOURCE_REGISTERED', 'REFERENCE_RECEIVED', 'RULES_REGISTERED', 'REVIEW_RECORDED', 'WARMUP_RECEIVED']}
    stamps['PLAN_REGISTERED'] = plan['created_at']
    for symbol in spec['symbols']:
        for prefix in ['MARKET_DECLARED', 'MARKET_RECEIVED', 'REFERENCE_DECLARED', 'BOUND_REFERENCE_RECEIVED']:
            stamps[prefix + ':' + symbol] = None
    daily = None; material_state = 'UNKNOWN'
    try:
        source, state = paging.source_state(var, spec['source_version_id'])
        evidence['source'] = {'id': source['id'], 'sha256': digest(source), 'governance': state,
                              'license_packet': source.get('license_evidence_receipt'), 'expires_at': source['spec']['expires_at']}
        stamps['SOURCE_REGISTERED'] = source['created_at']
        material_state = 'SYNTHETIC_TEST_MATERIAL' if source['spec']['synthetic'] else 'UNVERIFIED_NON_SYNTHETIC_DECLARATION'
        if source['spec']['synthetic']: issues.append('SYNTHETIC_MATERIAL_NOT_REAL')
        if not candidate.get('review_id'):
            issues.append('LICENSE_REVIEW_REQUIRED')
        else:
            with database(var) as c:
                record = paper.read(c, candidate['review_id'], 'LICENSE_REVIEW')
                if record['content']['plan_id'] != plan['id']:
                    paper.fail('LICENSE_REVIEW_PLAN_MISMATCH', '审阅不属于此准备单')
                revoked = licensing.withdrawal(c, plan['id'], record['id'])
            current = licensing.current_view(var, plan, record, revoked, candidate['requested_use'])['current']
            issues.extend(current['issues'])
            evidence['review'] = {'id': record['id'], 'sha256': record['sha256'],
                                  'withdrawal_sha256': revoked['sha256'] if revoked else None,
                                  'bindings': record['content']['bindings'],
                                  'valid_from': record['content']['request']['valid_from'],
                                  'valid_until': record['content']['request']['valid_until'],
                                  'document_state': current['document_state'], 'issues': current['issues'],
                                  'authorization_status': 'UNVERIFIED', 'is_admission_token': False}
            request = record['content']['request']; stamps['REVIEW_RECORDED'] = record['content']['reviewed_at']
            if not data.aware(request['valid_from']) <= data.aware(cutoff) < data.aware(request['valid_until']):
                issues.append('REVIEW_DOES_NOT_COVER_DECISION')
        materials = paper.bound_materials(var, plan)
        reference = materials['reference']
        rules = read_object(var, spec['rules_id'], 'rules')
        evidence['reference'] = {'id': reference['id'], 'sha256': reference['content_sha256'],
                                 'registered_at': reference['created_at'], 'provider_verified': False}
        evidence['rules'] = {'id': rules['id'], 'sha256': rules['content_sha256'], 'registered_at': rules['created_at'],
                             'authority': 'UNVERIFIED', 'provenance': rules['content']['provenance']}
        evidence['rule_coverage'] = rule_checks(rules['content'], spec['symbols'], day, cutoff)
        issues.extend(evidence['rule_coverage']['issues'])
        evidence['preparation_bindings'] = materials['bindings']
        stamps['REFERENCE_RECEIVED'] = reference.get('created_at')
        stamps['RULES_REGISTERED'] = rules.get('created_at')
        stamps['WARMUP_RECEIVED'] = max(data.aware(r['received_at']) for r in materials['receipts']).isoformat()
        for index, receipt in enumerate(materials['receipts']):
            stamps['WARMUP_RECEIVED:' + str(index)] = receipt['received_at']
        daily, rows = paper_daily.review_daily_materials(var, plan,
            {'run_id': candidate['run_id'], 'business_date': day, 'purpose': 'DAILY_REVIEW'}, checked_at)
        issues.extend(daily['issues'])
        if daily['material_checks'] != 'ENGINEERING_CHECKS_PASSED': issues.append('DAILY_MATERIAL_CHECK_FAILED')
        if not daily.get('run') or daily['run']['status'] != 'PUBLISHED': issues.append('PUBLISHED_DAY_REQUIRED')
        evidence['daily'] = daily
        evidence['explicit_originals'] = explicit_inputs(var, daily)
        for row in rows:
            symbol = row['symbol']
            for prefix, key in [('MARKET_DECLARED', 'available_at'), ('MARKET_RECEIVED', 'ingested_at'),
                                ('REFERENCE_DECLARED', 'reference_available_at'), ('BOUND_REFERENCE_RECEIVED', 'reference_ingested_at')]:
                stamps[prefix + ':' + symbol] = row.get(key)
    except HTTPException as exc:
        issues.append(exc.detail.get('code', 'ADMISSION_MATERIAL_UNAVAILABLE') if isinstance(exc.detail, dict) else 'ADMISSION_MATERIAL_UNAVAILABLE')
    except (ValueError, TypeError, KeyError, OSError, sqlite3.Error, ValidationError):
        issues.append('ADMISSION_MATERIAL_INVALID')
    temporal = temporal_checks(stamps, cutoff, checked_at, day); issues.extend(temporal['issues'])
    issues = sorted(set(issues))
    resolution = review_contract.resolve_current_review(
        review_contract.server_snapshot(plan, candidate, evidence, temporal), checked_at)
    bindings = {'schema': 'real-paper-admission-review-v1', 'candidate': candidate,
                'evidence': evidence, 'temporal': temporal, 'engineering_issues': issues,
                'review_resolution': resolution, 'blockers': BLOCKERS, 'code_identity': identity()}
    return {'schema': bindings['schema'], 'status': 'BLOCKED', 'checked_at': checked_at,
            'plan_id': plan['id'], 'candidate': candidate, 'material_classification': material_state,
            'engineering_checks': 'BLOCKED' if issues else 'PASS', 'engineering_issues': issues,
            'blockers': list(BLOCKERS), 'evidence': evidence, 'temporal': temporal,
            'readiness_sha256': digest(bindings), 'authorization_status': 'UNVERIFIED',
            'trusted_review': resolution,
            'ledger': {'status': 'NOT_CONNECTED', 'account_environment': 'shadow', 'virtual_cash_only': True,
                       'existing_synthetic_guard_unchanged': True, 'broker_order_interface': False},
            'retry_semantics': 'SAME_KEY_MAY_REPLAY_HISTORICAL_DENIAL_GET_RECHECKS_CURRENT_FACTS',
            **paper.BOUNDARIES}


@router.get('/paper-forward-plans/{plan_id}/real-paper-readiness')
@coordinated_mutation
def readiness(plan_id: str, request: Request, response: Response,
              run_id: str = Query(pattern=r'^pagerun_[a-f0-9]{32}$'), business_date: str = Query(pattern=r'^[0-9]{4}-[0-9]{2}-[0-9]{2}$'),
              review_id: str | None = Query(default=None, pattern=r'^pp_license_review_[a-f0-9]{24}$')):
    response.headers['Cache-Control'] = 'no-store'
    if set(request.query_params) - {'run_id', 'business_date', 'review_id'} or any(
            len(request.query_params.getlist(k)) != 1 for k in request.query_params):
        paper.fail('REAL_PAPER_QUERY_INVALID', '只接受已登记材料标识与业务日，禁止提交认证标记或自报接收时间', 422)
    with database(request.app.state.var_dir) as c: plan = paper.read(c, plan_id, 'PLAN')
    candidate = Candidate(run_id=run_id, business_date=business_date, review_id=review_id).model_dump(mode='json')
    return assess(request.app.state.var_dir, plan, candidate, paper.clock())


def _fault(stage):
    """Only interruption testing; cannot grant authorization or enable a branch."""


@router.post('/paper-forward-plans/{plan_id}/real-paper-sessions')
@coordinated_mutation
def create_session(plan_id: str, body: SessionRequest, request: Request):
    paper.owner(request); var = request.app.state.var_dir
    candidate = body.model_dump(mode='json', exclude={'expected_readiness_sha256'})
    with database(var) as c: plan = paper.read(c, plan_id, 'PLAN')
    initial = assess(var, plan, candidate, paper.clock())
    _fault('after_check')
    # Existing admission coordinator orders source/review withdrawal against this
    # request. Re-read in the transaction; no account or ledger write precedes it.
    with database(var) as c:
        fresh = assess(var, paper.read(c, plan_id, 'PLAN'), candidate, paper.clock())
        if fresh['readiness_sha256'] != initial['readiness_sha256'] or fresh['readiness_sha256'] != body.expected_readiness_sha256:
            paper.fail('REAL_PAPER_ADMISSION_CHANGED', '材料、时点或治理状态已变化，请重新只读核查；未创建账户或会话')
        _fault('before_rejection')
        # No trusted approval provider or real-material engine/ledger contract is
        # implemented. No HTTP field, local finding or test stub can open this.
        raise HTTPException(409, {'code': 'REAL_PAPER_ADMISSION_BLOCKED',
            'message': '真实纸面准入未完成；未创建账户、订单、会话或日账本',
            'readiness_sha256': fresh['readiness_sha256'], 'engineering_issues': fresh['engineering_issues'],
            'blockers': fresh['blockers'], **paper.BOUNDARIES})
