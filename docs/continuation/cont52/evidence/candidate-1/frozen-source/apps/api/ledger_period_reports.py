"""Flat, immutable LOCAL_SIM report evidence; never restores execution authority."""
import json
from datetime import datetime
from typing import Literal
from fastapi import APIRouter, Request
from pydantic import ConfigDict, Field, field_validator, model_validator
from .core import account_coordinator, db, digest, now
from .ledger import Input, DB_NAME
from . import ledger_lifecycle as lc
from .ledger_period_schema import validate_schema

router = APIRouter()
MAX_BYTES = 16 * 1024 * 1024
VERSION = 'local-account-period-v1'
AUTHORITY = {'current_authority_restored': False, 'live_authorized': False,
             'promotion_approved': False, 'benchmark_qualification': 'UNKNOWN',
             'market_permission': 'UNKNOWN', 'source_authority': 'USER_DECLARED_SYNTHETIC'}


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)


def bounded(value):
    if len(canonical(value).encode()) > MAX_BYTES:
        lc.fail('PERIOD_REPORT_SIZE_LIMIT', status=413)


class PeriodInput(Input):
    business_key: str = Field(min_length=1, max_length=128)
    expected_head_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    source_evidence_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    synthetic: Literal[True]
    approximation_policy: Literal['NONE', 'APPROXIMATE_PREVIOUS_CLOSE'] = 'NONE'
    enabled_periods: list[Literal['DAILY', 'WEEKLY', 'MONTHLY']] = Field(max_length=3)
    policy_id: str = Field(min_length=1, max_length=128)
    points: list[dict] = Field(min_length=1, max_length=4096)
    supersedes_report_id: str | None = Field(default=None, min_length=1, max_length=128)
    correction_reason: str | None = Field(default=None, max_length=2000)

    @field_validator('synthetic', mode='before')
    @classmethod
    def explicit_synthetic(cls, value):
        if value is not True:
            raise ValueError('explicit synthetic boolean required')
        return value

    @model_validator(mode='after')
    def validate_policy(self):
        if not self.business_key.strip() or len(set(self.enabled_periods)) != len(self.enabled_periods):
            raise ValueError('unique periods and nonblank command required')
        if self.synthetic is not True:
            raise ValueError('explicit synthetic required')
        if self.supersedes_report_id:
            if not self.correction_reason or len(self.correction_reason.strip()) < 3:
                raise ValueError('correction reason required')
        elif self.correction_reason is not None:
            raise ValueError('correction must reference retained report')
        return self


class VerifyInput(Input):
    # Canonical evidence must retain its exact wire string, including whitespace.
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=False)
    snapshot: dict
    expected_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    canonical_snapshot_json: str | None = None
    id: str | None = None
    account_id: str | None = None
    simulation: Literal[True] | None = None
    current_authority_restored: Literal[False] | None = None


def visible(output, enabled):
    calc = output['calculation']
    return {period: calc['daily'] if period == 'DAILY' else calc['periods'][period.lower()]
            for period in enabled}


def verify_period_report(payload, expected_sha256):
    from .ledger_account_valuation import derive_period_report
    bounded(payload)
    if digest(payload) != expected_sha256:
        lc.fail('PERIOD_REPORT_HASH_MISMATCH')
    fields = {'format_version', 'account_id', 'ledger_bundle', 'points', 'approximation_policy',
              'enabled_periods', 'source_evidence_sha256', 'synthetic', 'output', 'visible_periods',
              'supersedes', 'correction_reason', 'created_at', 'created_by', 'authority', 'policy'}
    if set(payload) != fields or payload['format_version'] != VERSION:
        lc.fail('PERIOD_REPORT_SCHEMA_INVALID')
    bundle = payload['ledger_bundle']; snapshot = bundle['snapshot']
    if bundle['canonical_snapshot_json'] != canonical(snapshot) or payload['account_id'] != snapshot['account']['id']:
        lc.fail('PERIOD_REPORT_ACCOUNT_IDENTITY')
    supersedes = payload['supersedes']
    if supersedes is not None:
        if (set(supersedes) != {'report_id', 'sha256', 'account_id'}
                or supersedes['account_id'] != payload['account_id']
                or not supersedes['report_id'].startswith('apr_')
                or len(supersedes['sha256']) != 64
                or any(x not in '0123456789abcdef' for x in supersedes['sha256'])):
            lc.fail('PERIOD_REPORT_SUPERSEDES_IDENTITY')
    parsed = PeriodInput.model_validate({
        'business_key': 'offline-verification', 'expected_head_sha256': snapshot['event_head_sha256'],
        **{k: payload[k] for k in ('points', 'approximation_policy', 'enabled_periods', 'source_evidence_sha256', 'synthetic', 'correction_reason')},
        'supersedes_report_id': supersedes['report_id'] if supersedes else None, 'policy_id': payload['policy']['id']})
    if (payload['created_by'] != 'owner' or payload['authority'] != AUTHORITY
            or datetime.fromisoformat(payload['created_at']).tzinfo is None):
        lc.fail('PERIOD_REPORT_AUTHORITY_INVALID')
    derived = derive_period_report(bundle, parsed.points, parsed.approximation_policy)
    validate_policy_evidence(payload['policy'], bundle, parsed)
    output = selected_output(derived, parsed.enabled_periods)
    output['policy_timing'] = policy_timing(payload['policy'], parsed.points)
    if canonical(output) != canonical(payload['output']) or canonical(visible(output, parsed.enabled_periods)) != canonical(payload['visible_periods']):
        lc.fail('PERIOD_REPORT_CALCULATION_MISMATCH')
    return {'status': 'VERIFIED_HISTORICAL_PERIOD_REPORT', 'expected_sha256': expected_sha256,
            'supersedes_reference_verified': False, **AUTHORITY}


def load_report(c, account_id, report_id):
    row = c.execute('SELECT * FROM ledger_period_reports WHERE id=? AND account_id=?', (report_id, account_id)).fetchone()
    if not row:
        lc.fail('PERIOD_REPORT_NOT_FOUND', status=404)
    payload = json.loads(row['payload_json'])
    verify_period_report(payload, row['sha256'])
    if (report_id != 'apr_'+content_hash(payload)[:32] or row['content_sha256'] != content_hash(payload) or payload['account_id'] != account_id
            or payload['created_at'] != row['created_at']):
        lc.fail('PERIOD_REPORT_STORED_IDENTITY')
    return {'id': report_id, 'account_id': account_id, 'snapshot': payload,
            'expected_sha256': row['sha256'], 'simulation': True, 'current_authority_restored': False}


@router.post('/accounts/period-reports/verify')
def verify_input(body: VerifyInput):
    bounded(body.model_dump())
    try:
        if body.canonical_snapshot_json is not None and body.canonical_snapshot_json != canonical(body.snapshot):
            lc.fail('PERIOD_REPORT_CANONICAL_MISMATCH')
        if body.snapshot.get('format_version') == 'local-account-period-history-v1':
            return verify_period_history(body.snapshot, body.expected_sha256)
        if body.id is not None and body.id != 'apr_'+content_hash(body.snapshot)[:32]:
            lc.fail('PERIOD_REPORT_STORED_IDENTITY')
        if body.account_id is not None and body.account_id != body.snapshot['account_id']:
            lc.fail('PERIOD_REPORT_ACCOUNT_IDENTITY')
        return verify_period_report(body.snapshot, body.expected_sha256)
    except (KeyError, TypeError, ValueError, OverflowError):
        lc.fail('PERIOD_REPORT_SCHEMA_INVALID', status=422)


@router.post('/accounts/{account_id}/period-reports', status_code=201)
def create_report(account_id: str, body: PeriodInput, request: Request):
    from .ledger_lifecycle_replay import build_lifecycle_bundle
    from .ledger_account_valuation import derive_period_report
    if getattr(request.state, 'actor', None) != 'owner':
        lc.fail('PERIOD_REPORT_OWNER_REQUIRED', status=403)
    value = body.model_dump(); bounded(value); request_sha = digest(value)
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        validate_schema(c)
        old = c.execute('SELECT * FROM ledger_period_report_commands WHERE account_id=? AND business_key=?', (account_id, body.business_key)).fetchone()
        if old:
            if old['request_sha256'] != request_sha:
                lc.fail('PERIOD_REPORT_IDEMPOTENCY_CONFLICT')
            retained = load_report(c, account_id, old['report_id'])
            if json.loads(old['response_json']) != {'id': retained['id'], 'expected_sha256': retained['expected_sha256']}:
                lc.fail('PERIOD_REPORT_COMMAND_INTEGRITY')
            return retained
        lc.protocol(c, account_id, True)
        if lc.head(c, account_id) != body.expected_head_sha256:
            lc.fail('LIFECYCLE_HEAD_CHANGED')
        validate_policy_history(c, account_id)
        policy = current_policy(c, account_id)
        if policy is None or policy['id'] != body.policy_id:
            lc.fail('PERIOD_REPORT_CURRENT_POLICY_REQUIRED')
        supersedes = None
        if body.supersedes_report_id:
            previous = load_report(c, account_id, body.supersedes_report_id)
            supersedes = {'report_id': previous['id'], 'sha256': previous['expected_sha256'], 'account_id': account_id}
        bundle = build_lifecycle_bundle(c, account_id)
        derived = derive_period_report(bundle, body.points, body.approximation_policy)
        validate_policy_evidence(policy, bundle, body)
        output = selected_output(derived, body.enabled_periods)
        output['policy_timing'] = policy_timing(policy, body.points)
        payload = {'format_version': VERSION, 'account_id': account_id, 'ledger_bundle': bundle,
                   **{k: value[k] for k in ('points', 'approximation_policy', 'enabled_periods', 'source_evidence_sha256', 'synthetic', 'correction_reason')},
                   'policy': policy, 'output': output, 'visible_periods': visible(output, body.enabled_periods), 'supersedes': supersedes,
                   'created_at': now(), 'created_by': 'owner', 'authority': dict(AUTHORITY)}
        sha = digest(payload); verify_period_report(payload, sha); content = content_hash(payload)
        report_id = 'apr_'+content[:32]
        retained = c.execute('SELECT id FROM ledger_period_reports WHERE content_sha256=?', (content,)).fetchone()
        if retained:
            response = load_report(c, account_id, retained['id'])
            c.execute('INSERT INTO ledger_period_report_commands VALUES(?,?,?,?,?)',
                      (account_id, body.business_key, request_sha, canonical({'id': response['id'], 'expected_sha256': response['expected_sha256']}), response['id']))
            return response
        response = {'id': report_id, 'account_id': account_id, 'snapshot': payload,
                    'expected_sha256': sha, 'simulation': True, 'current_authority_restored': False}
        bounded({**response, 'canonical_snapshot_json': canonical(payload)})
        c.execute('INSERT INTO ledger_period_reports VALUES(?,?,?,?,?,?)', (report_id, account_id, sha, canonical(payload), payload['created_at'], content))
        # Receipt only stores the immutable report identity, not a second full bundle.
        c.execute('INSERT INTO ledger_period_report_commands VALUES(?,?,?,?,?)',
                  (account_id, body.business_key, request_sha, canonical({'id': report_id, 'expected_sha256': sha}), report_id))
        return response


@router.get('/accounts/{account_id}/period-reports')
def list_reports(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        validate_schema(c)
        rows = c.execute('SELECT id,sha256,created_at FROM ledger_period_reports WHERE account_id=? ORDER BY created_at,id', (account_id,)).fetchall()
        result = {'items': [dict(r) for r in rows], 'simulation': True, 'current_authority_restored': False}
        bounded(result)
        return result


@router.get('/accounts/{account_id}/period-reports/{report_id}')
def detail(account_id: str, report_id: str, request: Request):
    with db(request, DB_NAME) as c:
        validate_schema(c)
        result = load_report(c, account_id, report_id); bounded(result)
        return result


@router.get('/accounts/{account_id}/period-reports/{report_id}/export')
def export(account_id: str, report_id: str, request: Request):
    result = detail(account_id, report_id, request)
    result['canonical_snapshot_json'] = canonical(result['snapshot'])
    bounded(result)
    return result


def content_hash(payload):
    return digest({k: v for k, v in payload.items() if k not in ('created_at', 'created_by')})


def selected_output(output, enabled):
    value = json.loads(canonical(output))
    if 'DAILY' not in enabled:
        value['calculation'].pop('daily', None)
    value['calculation']['periods'] = {k: v for k, v in value['calculation']['periods'].items()
                                      if k.upper() in enabled}
    return value


class PolicyInput(Input):
    business_key: str = Field(min_length=1, max_length=128)
    expected_head_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    expected_policy_id: str | None
    enabled_periods: list[Literal['DAILY', 'WEEKLY', 'MONTHLY']] = Field(max_length=3)
    approximation_policy: Literal['NONE', 'APPROXIMATE_PREVIOUS_CLOSE']
    effective_after_session: str = Field(pattern=r'^\d{4}-\d{2}-\d{2}$')
    source_evidence_sha256: str = Field(pattern=r'^[0-9a-f]{64}$')
    synthetic: Literal[True]

    @model_validator(mode='before')
    @classmethod
    def explicit(cls, value):
        if value.get('synthetic') is not True:
            raise ValueError('explicit synthetic required')
        return value

    @model_validator(mode='after')
    def unique(self):
        if len(set(self.enabled_periods)) != len(self.enabled_periods) or not self.business_key.strip():
            raise ValueError('unique periods and nonblank command required')
        return self


def policy_from_row(row):
    p = json.loads(row['payload_json'])
    if digest(p) != row['sha256'] or row['id'] != 'app_'+row['sha256'][:32] or p['account_id'] != row['account_id']:
        lc.fail('PERIOD_POLICY_INTEGRITY')
    return {'id': row['id'], 'expected_sha256': row['sha256'], 'snapshot': p}


def current_policy(c, account_id):
    row = c.execute('SELECT * FROM ledger_period_policies WHERE account_id=? ORDER BY sequence DESC LIMIT 1', (account_id,)).fetchone()
    return policy_from_row(row) if row else None


def validate_policy_evidence(policy, bundle, body):
    from .ledger_lifecycle_replay import verify_lifecycle_bundle
    verify_lifecycle_bundle(bundle['snapshot'], bundle['expected_sha256'])
    p = policy['snapshot']; snap = bundle['snapshot']
    fields = {'account_id', 'registered_head', 'registered_max_session', 'effective_after_session',
              'enabled_periods', 'approximation_policy', 'source_evidence_sha256', 'synthetic',
              'previous_policy_id', 'registered_at', 'registered_by', 'authority'}
    if (set(p) != fields or digest(p) != policy['expected_sha256']
            or policy['id'] != 'app_'+policy['expected_sha256'][:32]
            or body.policy_id != policy['id'] or p['account_id'] != snap['account']['id']
            or p['registered_by'] != 'owner'
            or p['authority'] != 'LOCAL_SIM_EVENT_ORDER_ONLY_REAL_TIME_QUALIFICATION_UNKNOWN'
            or datetime.fromisoformat(p['registered_at']).tzinfo is None):
        lc.fail('PERIOD_POLICY_INTEGRITY')
    PolicyInput.model_validate({'business_key': 'offline-policy', 'expected_head_sha256': p['registered_head'],
                               'expected_policy_id': p['previous_policy_id'],
                               **{k: p[k] for k in ('enabled_periods', 'approximation_policy', 'effective_after_session', 'source_evidence_sha256', 'synthetic')}})
    events = snap['ledger_events']; prefix = []
    for event in events:
        prefix.append(event)
        if event['event_hash'] == p['registered_head']:
            break
    if not prefix or prefix[-1]['event_hash'] != p['registered_head']:
        lc.fail('PERIOD_POLICY_REGISTERED_PREFIX_MISSING')
    maximum = max((e['trade_date'] for e in prefix if e['trade_date']), default=snap['protocol']['session_dates'][0])
    if (maximum != p['registered_max_session'] or maximum is None
            or p['effective_after_session'] < maximum
            or p['effective_after_session'] not in snap['protocol']['session_dates']):
        lc.fail('PERIOD_POLICY_BOUNDARY_INVALID')
    if body.enabled_periods != p['enabled_periods'] or body.approximation_policy != p['approximation_policy']:
        lc.fail('PERIOD_REPORT_POLICY_MISMATCH')
    # Exact historical valuation remains POST_HOC analysis. Approximation is
    # admitted only beyond the declared immutable ledger registration boundary.
    if body.approximation_policy != 'NONE':
        prefix_heads = {e['event_hash'] for e in prefix}; prefix_ids = {e['id'] for e in prefix}
        for point in body.points:
            try:
                checkpoint_time = datetime.fromisoformat(point['business_time'].replace('Z', '+00:00'))
                stale = any(mark.get('status') == 'STALE' or datetime.fromisoformat(mark['valuation_time'].replace('Z', '+00:00')) != checkpoint_time for mark in point.get('valuations', []))
            except (KeyError, ValueError, TypeError, AttributeError):
                lc.fail('PERIOD_MARK_FIELDS', status=422)
            if stale:
                if (point['session'] <= p['effective_after_session']
                        or point.get('event_head_sha256') in prefix_heads
                        or point.get('flow_event_id') in prefix_ids):
                    lc.fail('PERIOD_APPROXIMATION_NOT_PREDECLARED')


@router.post('/accounts/{account_id}/period-report-policies', status_code=201)
def register_policy(account_id: str, body: PolicyInput, request: Request):
    if getattr(request.state, 'actor', None) != 'owner':
        lc.fail('PERIOD_REPORT_OWNER_REQUIRED', status=403)
    value = body.model_dump(); bounded(value); checksum = digest(value)
    with account_coordinator(request.app.state.var_dir), db(request, DB_NAME) as c:
        validate_schema(c)
        old = c.execute('SELECT * FROM ledger_period_policy_commands WHERE account_id=? AND business_key=?', (account_id, body.business_key)).fetchone()
        if old:
            if old['request_sha256'] != checksum:
                lc.fail('PERIOD_POLICY_IDEMPOTENCY_CONFLICT')
            return policy_from_row(c.execute('SELECT * FROM ledger_period_policies WHERE id=?', (old['policy_id'],)).fetchone())
        protocol = lc.protocol(c, account_id, True)
        validate_policy_history(c, account_id)
        if lc.head(c, account_id) != body.expected_head_sha256:
            lc.fail('LIFECYCLE_HEAD_CHANGED')
        current = current_policy(c, account_id)
        if body.expected_policy_id != (current['id'] if current else None):
            lc.fail('PERIOD_POLICY_CHANGED')
        maximum = c.execute('SELECT MAX(trade_date) FROM ledger_events WHERE account_id=?', (account_id,)).fetchone()[0] or protocol['session_dates'][0]
        if maximum is None or body.effective_after_session < maximum or body.effective_after_session not in protocol['session_dates']:
            lc.fail('PERIOD_POLICY_BOUNDARY_INVALID')
        p = {'account_id': account_id, 'registered_head': body.expected_head_sha256,
             'registered_max_session': maximum, 'previous_policy_id': body.expected_policy_id,
             **{k: value[k] for k in ('enabled_periods', 'approximation_policy', 'effective_after_session', 'source_evidence_sha256', 'synthetic')},
             'registered_at': now(), 'registered_by': 'owner',
             'authority': 'LOCAL_SIM_EVENT_ORDER_ONLY_REAL_TIME_QUALIFICATION_UNKNOWN'}
        sha = digest(p); identifier = 'app_'+sha[:32]
        c.execute('INSERT INTO ledger_period_policies(id,account_id,sha256,payload_json) VALUES(?,?,?,?)', (identifier, account_id, sha, canonical(p)))
        c.execute('INSERT INTO ledger_period_policy_commands VALUES(?,?,?,?)', (account_id, body.business_key, checksum, identifier))
        return {'id': identifier, 'expected_sha256': sha, 'snapshot': p}


@router.get('/accounts/{account_id}/period-report-policies')
def list_policies(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        validate_schema(c)
        items = [policy_from_row(r) for r in c.execute('SELECT * FROM ledger_period_policies WHERE account_id=? ORDER BY sequence', (account_id,))]
        result = {'items': items, 'current_policy_id': items[-1]['id'] if items else None}
        bounded(result)
        return result


def policy_timing(policy, points):
    boundary = policy['snapshot']['effective_after_session']
    return {'exact_historical_analysis': 'POST_HOC',
            'approximation_scope': 'LOCAL_SIM_EVENT_ORDER_BOUNDARY_ONLY',
            'real_time_preregistration_qualification': 'UNKNOWN',
            'contains_points_at_or_before_registration_session': any(p['session'] <= boundary for p in points)}


def verify_period_history(payload, expected_sha256):
    bounded(payload)
    if digest(payload) != expected_sha256:
        lc.fail('PERIOD_REPORT_HASH_MISMATCH')
    if set(payload) != {'format_version', 'account_id', 'reports', 'manifest', 'authority', 'policies', 'policy_commands', 'ledger_bundle'} or payload['format_version'] != 'local-account-period-history-v1' or payload['authority'] != AUTHORITY:
        lc.fail('PERIOD_REPORT_SCHEMA_INVALID')
    if not isinstance(payload['reports'], list) or len(payload['reports']) > 1024:
        lc.fail('PERIOD_REPORT_HISTORY_LIMIT')
    validate_policy_archive(payload['policies'], payload['policy_commands'], payload['ledger_bundle'], payload['account_id'])
    policy_map = {p['id']: p for p in payload['policies']}
    reports = {}; edges = {}
    for item in payload['reports']:
        if set(item) != {'id', 'snapshot', 'expected_sha256'}:
            lc.fail('PERIOD_REPORT_SCHEMA_INVALID')
        verify_period_report(item['snapshot'], item['expected_sha256'])
        report_ledger = item['snapshot']['ledger_bundle']['snapshot']
        history_ledger = payload['ledger_bundle']['snapshot']
        report_events = report_ledger['ledger_events']
        if (canonical(report_ledger['protocol']) != canonical(history_ledger['protocol'])
                or len(report_events) > len(history_ledger['ledger_events'])
                or canonical(report_events) != canonical(history_ledger['ledger_events'][:len(report_events)])):
            lc.fail('PERIOD_REPORT_HISTORY_LEDGER_PREFIX')
        retained_policy = item['snapshot']['policy']
        if policy_map.get(retained_policy['id']) != retained_policy:
            lc.fail('PERIOD_REPORT_HISTORY_POLICY_COVERAGE')
        identifier = item['id']
        if identifier in reports or identifier != 'apr_'+content_hash(item['snapshot'])[:32] or item['snapshot']['account_id'] != payload['account_id']:
            lc.fail('PERIOD_REPORT_HISTORY_IDENTITY')
        reports[identifier] = item
        edges[identifier] = item['snapshot']['supersedes']
    expected_manifest = [{'id': item['id'], 'expected_sha256': item['expected_sha256']} for item in payload['reports']]
    if payload['manifest'] != expected_manifest:
        lc.fail('PERIOD_REPORT_HISTORY_MANIFEST')
    for identifier, reference in edges.items():
        if reference is not None:
            previous = reports.get(reference['report_id'])
            if previous is None or previous['expected_sha256'] != reference['sha256'] or reference['account_id'] != payload['account_id']:
                lc.fail('PERIOD_REPORT_HISTORY_REFERENCE')
        seen = set(); cursor = identifier
        while cursor is not None:
            if cursor in seen:
                lc.fail('PERIOD_REPORT_HISTORY_CYCLE')
            seen.add(cursor)
            cursor = edges[cursor]['report_id'] if edges[cursor] is not None else None
    return {'status': 'VERIFIED_HISTORICAL_PERIOD_REPORT_HISTORY', 'expected_sha256': expected_sha256,
            'report_count': len(reports), 'supersedes_reference_verified': True, **AUTHORITY}


@router.get('/accounts/{account_id}/period-report-history/export')
def export_history(account_id: str, request: Request):
    with db(request, DB_NAME) as c:
        validate_schema(c)
        rows = c.execute('SELECT id FROM ledger_period_reports WHERE account_id=? ORDER BY created_at,id', (account_id,)).fetchall()
        if len(rows) > 1024:
            lc.fail('PERIOD_REPORT_HISTORY_LIMIT')
        reports = []
        for row in rows:
            item = load_report(c, account_id, row['id'])
            reports.append({k: item[k] for k in ('id', 'snapshot', 'expected_sha256')})
        archive = validate_policy_history(c, account_id)
        payload = {'format_version': 'local-account-period-history-v1', 'account_id': account_id, **archive,
                   'reports': reports, 'manifest': [{'id': r['id'], 'expected_sha256': r['expected_sha256']} for r in reports],
                   'authority': dict(AUTHORITY)}
        sha = digest(payload); verify_period_history(payload, sha)
        result = {'snapshot': payload, 'expected_sha256': sha, 'canonical_snapshot_json': canonical(payload)}
        bounded(result)
        return result


def validate_policy_archive(policies, commands, bundle, account_id):
    from types import SimpleNamespace
    from .ledger_lifecycle_replay import verify_lifecycle_bundle
    verify_lifecycle_bundle(bundle['snapshot'], bundle['expected_sha256'])
    if bundle['snapshot']['account']['id'] != account_id or bundle['canonical_snapshot_json'] != canonical(bundle['snapshot']):
        lc.fail('PERIOD_POLICY_HISTORY_ACCOUNT')
    by_id = {}; previous = None; last_prefix = -1
    event_positions = {e['event_hash']: n for n, e in enumerate(bundle['snapshot']['ledger_events'])}
    for policy in policies:
        p = policy['snapshot']
        if policy['id'] in by_id or p['previous_policy_id'] != previous or p['account_id'] != account_id:
            lc.fail('PERIOD_POLICY_HISTORY_CHAIN')
        validate_policy_evidence(policy, bundle, SimpleNamespace(policy_id=policy['id'], enabled_periods=p['enabled_periods'],
                                  approximation_policy=p['approximation_policy'], points=[]))
        position = event_positions[p['registered_head']]
        if position < last_prefix:
            lc.fail('PERIOD_POLICY_HISTORY_ORDER')
        last_prefix = position
        by_id[policy['id']] = policy; previous = policy['id']
    covered = set(); keys = set()
    for command in commands:
        if set(command) != {'account_id', 'business_key', 'request_sha256', 'policy_id'} or command['account_id'] != account_id or command['business_key'] in keys:
            lc.fail('PERIOD_POLICY_COMMAND_INTEGRITY')
        policy = by_id.get(command['policy_id'])
        if policy is None:
            lc.fail('PERIOD_POLICY_COMMAND_INTEGRITY')
        p = policy['snapshot']
        value = PolicyInput.model_validate({'business_key': command['business_key'], 'expected_head_sha256': p['registered_head'],
                  'expected_policy_id': p['previous_policy_id'], **{k: p[k] for k in ('enabled_periods', 'approximation_policy', 'effective_after_session', 'source_evidence_sha256', 'synthetic')}}).model_dump()
        if digest(value) != command['request_sha256'] or command['policy_id'] in covered:
            lc.fail('PERIOD_POLICY_COMMAND_INTEGRITY')
        covered.add(command['policy_id']); keys.add(command['business_key'])
    if covered != set(by_id):
        lc.fail('PERIOD_POLICY_COMMAND_COVERAGE')
    return {'validated': True, 'policy_count': len(policies)}


def validate_policy_history(c, account_id):
    from .ledger_lifecycle_replay import build_lifecycle_bundle
    policies = [policy_from_row(r) for r in c.execute('SELECT * FROM ledger_period_policies WHERE account_id=? ORDER BY sequence', (account_id,))]
    commands = [dict(r) for r in c.execute('SELECT * FROM ledger_period_policy_commands WHERE account_id=? ORDER BY business_key', (account_id,))]
    bundle = build_lifecycle_bundle(c, account_id)
    validate_policy_archive(policies, commands, bundle, account_id)
    return {'policies': policies, 'policy_commands': commands, 'ledger_bundle': bundle}
